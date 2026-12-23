#!/usr/bin/env python3
"""
会话上下文日志阈值检测与自动交接工具（纯 Python 标准库，零第三方依赖）。

功能说明：
1. check: 检测指定会话 transcript.jsonl 与 transcript_full.jsonl 的字节大小及行数，
   与 MB 阈值（默认 1.0 MiB）比较并输出结果。
2. handoff: 当会话超过阈值（或指定 --force）时，从外置状态文件或旧会话
   transcript.jsonl 末尾最近一条有效 PLANNER_RESPONSE（长度 > 100 字符）
   提取交接上下文，通过官方 Connect HTTP+JSON 接口调用
   ConversationService/CreateConversation 创建新会话；仅在返回有效新会话 ID
   且指定 --archive-old 时，再调用 UpdateConversation 将旧会话标记为已归档。
3. --selftest: 运行内置临时目录与本地模拟 HTTP 服务的自检测试集。
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator

BYTES_PER_MIB = 1024 * 1024
DEFAULT_BRAIN_ROOT = Path.home() / ".gemini" / "antigravity" / "brain"
DEFAULT_THRESHOLD_MB = 1.0
DEFAULT_MODEL = "pro"
DEFAULT_HTTP_TIMEOUT = 30.0
MIN_PLANNER_RESPONSE_CHARS = 100
MAX_SUMMARY_CHARS = 4000
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE_ERROR = 2
EXIT_EXCEEDED = 10
REVERSE_READ_CHUNK_BYTES = 65536


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def validate_conv_id(conv_id: str) -> str:
    cleaned = conv_id.strip()
    if not cleaned:
        raise ValueError("会话 ID 不能为空；请显式传参或设置环境变量 ANTIGRAVITY_CONVERSATION_ID。")
    if any(sep in cleaned for sep in ("/", "\\")) or cleaned in (".", "..") or ".." in cleaned:
        raise ValueError(f"会话 ID 包含非法路径字符：{cleaned}")
    return cleaned


def get_logs_dir(brain_root: Path, conv_id: str) -> Path:
    safe_id = validate_conv_id(conv_id)
    return brain_root / safe_id / ".system_generated" / "logs"


def count_file_lines(path: Path) -> int:
    count = 0
    last_byte = b""
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(REVERSE_READ_CHUNK_BYTES)
            if not chunk:
                break
            count += chunk.count(b"\n")
            last_byte = chunk[-1:]
    if last_byte and last_byte != b"\n":
        count += 1
    return count


def inspect_conversation_logs(
    brain_root: Path,
    conv_id: str,
    threshold_mb: float,
    *,
    allow_missing: bool = False,
) -> dict[str, Any]:
    if threshold_mb <= 0:
        raise ValueError("threshold_mb 必须大于 0。")
    safe_id = validate_conv_id(conv_id)
    logs_dir = get_logs_dir(brain_root, safe_id)
    transcript_path = logs_dir / "transcript.jsonl"
    transcript_full_path = logs_dir / "transcript_full.jsonl"

    transcript_exists = transcript_path.is_file()
    transcript_full_exists = transcript_full_path.is_file()

    if not transcript_exists and not transcript_full_exists:
        if not allow_missing:
            raise FileNotFoundError(
                f"未找到会话日志文件：{transcript_path} 或 {transcript_full_path}"
            )
        return {
            "conv_id": safe_id,
            "transcript_bytes": 0,
            "transcript_full_bytes": 0,
            "max_mb": 0.0,
            "threshold_mb": threshold_mb,
            "exceeded": False,
            "lines": 0,
        }

    transcript_bytes = transcript_path.stat().st_size if transcript_exists else 0
    transcript_full_bytes = transcript_full_path.stat().st_size if transcript_full_exists else 0
    max_bytes = max(transcript_bytes, transcript_full_bytes)
    threshold_bytes = threshold_mb * BYTES_PER_MIB
    max_mb = round(max_bytes / BYTES_PER_MIB, 4)

    line_source = transcript_path if transcript_exists else transcript_full_path
    lines = count_file_lines(line_source)

    return {
        "conv_id": safe_id,
        "transcript_bytes": transcript_bytes,
        "transcript_full_bytes": transcript_full_bytes,
        "max_mb": max_mb,
        "threshold_mb": threshold_mb,
        "exceeded": max_bytes > threshold_bytes,
        "lines": lines,
    }


def iter_lines_reverse(path: Path, chunk_size: int = REVERSE_READ_CHUNK_BYTES) -> Iterator[bytes]:
    """按字节换行符逆序读取文件行，避免将大体积 JSONL 全量载入内存。"""
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        position = fh.tell()
        buffer = b""
        while position > 0:
            read_size = min(chunk_size, position)
            position -= read_size
            fh.seek(position)
            chunk = fh.read(read_size)
            buffer = chunk + buffer
            parts = buffer.split(b"\n")
            buffer = parts[0]
            for line in reversed(parts[1:]):
                if line:
                    yield line.rstrip(b"\r")
        if buffer:
            yield buffer.rstrip(b"\r")


def extract_last_planner_response(
    transcript_path: Path,
    *,
    min_chars: int = MIN_PLANNER_RESPONSE_CHARS,
    max_chars: int = MAX_SUMMARY_CHARS,
) -> str:
    """逆序提取最后一条长度大于 min_chars 的有效 PLANNER_RESPONSE content 文本。"""
    if not transcript_path.is_file():
        return ""
    for raw_line in iter_lines_reverse(transcript_path):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get("type") != "PLANNER_RESPONSE":
            continue
        content = record.get("content")
        if not isinstance(content, str):
            continue
        text = content.strip()
        if len(text) <= min_chars:
            continue
        if len(text) > max_chars:
            return text[:max_chars]
        return text
    return ""


def parse_tags(raw_tags: str | None) -> list[str]:
    if not raw_tags:
        return []
    return [item.strip() for item in raw_tags.split(",") if item.strip()]


def build_handoff_prompt(
    *,
    old_conv_id: str,
    old_max_mb: float,
    context_source: str,
    context_body: str,
    extra_prompt: str | None,
) -> str:
    sections = [
        "【自动会话交接上下文】",
        f"- 来源会话 ID: {old_conv_id}",
        f"- 来源日志峰值体积: {old_max_mb:.4f} MiB",
        f"- 上下文来源: {context_source}",
    ]
    if context_body:
        sections.append("")
        sections.append("## 交接状态与摘要")
        sections.append(context_body)
    else:
        sections.append("")
        sections.append("## 交接状态与摘要")
        sections.append("未在旧会话日志中检测到长度超过 100 字符的有效 PLANNER_RESPONSE。")

    if extra_prompt and extra_prompt.strip():
        sections.append("")
        sections.append("## 后续执行指令")
        sections.append(extra_prompt.strip())

    return "\n".join(sections)


def normalize_base_url(ls_address: str) -> str:
    cleaned = ls_address.strip().rstrip("/")
    if not cleaned:
        raise ValueError("缺少环境变量 ANTIGRAVITY_LS_ADDRESS。")
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    return f"http://{cleaned}"


def call_conversation_service(
    *,
    base_url: str,
    csrf_token: str,
    method: str,
    payload: dict[str, Any],
    timeout: float = DEFAULT_HTTP_TIMEOUT,
) -> dict[str, Any]:
    token = csrf_token.strip()
    if not token:
        raise ValueError("缺少环境变量 ANTIGRAVITY_CSRF_TOKEN。")
    url = f"{base_url}/product.v1.ConversationService/{method}"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": token,
        },
        method="POST",
    )
    # 回环地址请求绕过系统代理设置，避免本机 Connect 接口被代理拦截。
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            status = resp.status
    except urllib.error.HTTPError as exc:
        try:
            err_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        finally:
            exc.close()
        raise RuntimeError(
            f"{method} HTTP 错误 {exc.code}: {err_body[:500]}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{method} 网络连接失败: {exc.reason}") from exc

    if status < 200 or status >= 300:
        raise RuntimeError(f"{method} 返回异常状态码 {status}: {raw[:500]}")

    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{method} 响应不是合法 JSON: {raw[:500]}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"{method} 响应根节点不是 JSON 对象。")
    return data


def format_check_text(info: dict[str, Any]) -> str:
    state = "EXCEEDED" if info["exceeded"] else "OK"
    return (
        f"[{state}] conv_id={info['conv_id']} "
        f"max_mb={info['max_mb']:.4f}/{info['threshold_mb']} "
        f"transcript_bytes={info['transcript_bytes']} "
        f"transcript_full_bytes={info['transcript_full_bytes']} "
        f"lines={info['lines']}"
    )


def format_handoff_text(result: dict[str, Any]) -> str:
    if result.get("skipped"):
        return (
            f"[SKIPPED] 会话 {result['old_conversation_id']} 未超过阈值 "
            f"({result['old_max_mb']:.4f} MiB <= {result['threshold_mb']} MiB)，未创建新会话。"
        )
    if result.get("dry_run"):
        return json.dumps(result, ensure_ascii=False, indent=2)
    text = (
        f"[HANDOFF_OK] old={result['old_conversation_id']} "
        f"new={result['new_conversation_id']} "
        f"old_archived={result['old_archived']} "
        f"old_max_mb={result['old_max_mb']:.4f} "
        f"run_state={result['run_state']}"
    )
    if result.get("archive_error"):
        text += f" archive_error={result['archive_error']}"
    return text


def run_check(args: argparse.Namespace) -> int:
    conv_id = args.conv_id or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "")
    info = inspect_conversation_logs(
        Path(args.brain_root),
        conv_id,
        args.threshold_mb,
    )
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print(format_check_text(info))
    if args.exit_on_exceed and info["exceeded"]:
        return EXIT_EXCEEDED
    return EXIT_OK


def execute_handoff(
    *,
    from_id: str,
    brain_root: Path,
    title: str | None,
    model: str,
    state_file: Path | None,
    extra_prompt: str | None,
    tags: list[str],
    threshold_mb: float,
    force: bool,
    archive_old: bool,
    dry_run: bool,
    project_id: str | None,
    ls_address: str,
    csrf_token: str,
    timeout: float,
) -> dict[str, Any]:
    info = inspect_conversation_logs(
        brain_root,
        from_id,
        threshold_mb,
        allow_missing=force and state_file is not None,
    )
    if not force and not info["exceeded"]:
        return {
            "skipped": True,
            "new_conversation_id": None,
            "old_conversation_id": info["conv_id"],
            "old_archived": False,
            "old_max_mb": info["max_mb"],
            "threshold_mb": info["threshold_mb"],
            "run_state": "",
        }

    if state_file is not None:
        if not state_file.is_file():
            raise FileNotFoundError(f"未找到指定的状态文件：{state_file}")
        context_body = state_file.read_text(encoding="utf-8", errors="replace").strip()
        context_source = f"外置状态文件: {state_file}"
    else:
        transcript_path = get_logs_dir(brain_root, info["conv_id"]) / "transcript.jsonl"
        context_body = extract_last_planner_response(
            transcript_path,
            min_chars=MIN_PLANNER_RESPONSE_CHARS,
            max_chars=MAX_SUMMARY_CHARS,
        )
        context_source = "旧会话 transcript.jsonl 最近一条有效 PLANNER_RESPONSE 摘要"

    final_title = title.strip() if title and title.strip() else f"会话交接续推 ({info['conv_id'][:8]})"
    prompt_text = build_handoff_prompt(
        old_conv_id=info["conv_id"],
        old_max_mb=info["max_mb"],
        context_source=context_source,
        context_body=context_body,
        extra_prompt=extra_prompt,
    )

    create_payload: dict[str, Any] = {
        "title": final_title,
        "model": model,
        "prompt": [{"text": prompt_text}],
    }
    if tags:
        create_payload["tags"] = tags
    if project_id and project_id.strip():
        create_payload["projectId"] = project_id.strip()

    archive_payload: dict[str, Any] | None = None
    if archive_old:
        archive_payload = {
            "conversationId": info["conv_id"],
            "annotations": {"archived": True},
        }

    if dry_run:
        return {
            "dry_run": True,
            "old_conversation_id": info["conv_id"],
            "old_max_mb": info["max_mb"],
            "threshold_mb": info["threshold_mb"],
            "create_request": create_payload,
            "archive_request": archive_payload,
        }

    base_url = normalize_base_url(ls_address)
    create_resp = call_conversation_service(
        base_url=base_url,
        csrf_token=csrf_token,
        method="CreateConversation",
        payload=create_payload,
        timeout=timeout,
    )
    conv_obj = create_resp.get("conversation")
    new_conv_id = conv_obj.get("id") if isinstance(conv_obj, dict) else None
    if not isinstance(new_conv_id, str) or not new_conv_id.strip():
        raise RuntimeError(
            f"CreateConversation 未返回有效的 conversation.id，已取消旧会话归档。响应：{create_resp}"
        )
    new_conv_id = new_conv_id.strip()
    state_obj = conv_obj.get("state") if isinstance(conv_obj, dict) else None
    run_state = state_obj.get("runState", "") if isinstance(state_obj, dict) else ""

    old_archived = False
    archive_error: str | None = None
    if archive_old and archive_payload is not None:
        try:
            call_conversation_service(
                base_url=base_url,
                csrf_token=csrf_token,
                method="UpdateConversation",
                payload=archive_payload,
                timeout=timeout,
            )
            old_archived = True
        except Exception as exc:  # noqa: BLE001
            archive_error = str(exc)

    result: dict[str, Any] = {
        "new_conversation_id": new_conv_id,
        "old_conversation_id": info["conv_id"],
        "old_archived": old_archived,
        "old_max_mb": info["max_mb"],
        "run_state": str(run_state),
    }
    if archive_error:
        result["archive_error"] = archive_error
    return result


def run_handoff(args: argparse.Namespace) -> int:
    from_id = args.from_id or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "")
    project_id = args.project_id if args.project_id is not None else os.environ.get("ANTIGRAVITY_PROJECT_ID")
    state_file = Path(args.state_file) if args.state_file else None
    result = execute_handoff(
        from_id=from_id,
        brain_root=Path(args.brain_root),
        title=args.title,
        model=args.model,
        state_file=state_file,
        extra_prompt=args.extra_prompt,
        tags=parse_tags(args.tags),
        threshold_mb=args.threshold_mb,
        force=args.force,
        archive_old=args.archive_old,
        dry_run=args.dry_run,
        project_id=project_id,
        ls_address=os.environ.get("ANTIGRAVITY_LS_ADDRESS", ""),
        csrf_token=os.environ.get("ANTIGRAVITY_CSRF_TOKEN", ""),
        timeout=args.timeout,
    )
    if result.get("archive_error"):
        print(f"警告: 新会话已创建，但归档旧会话失败：{result['archive_error']}", file=sys.stderr)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_handoff_text(result))
    return EXIT_OK


def _write_transcript(
    brain_root: Path,
    conv_id: str,
    records: list[dict[str, Any]],
    *,
    full_bytes_padding: int = 0,
) -> Path:
    logs_dir = get_logs_dir(brain_root, conv_id)
    logs_dir.mkdir(parents=True, exist_ok=True)
    transcript_path = logs_dir / "transcript.jsonl"
    lines = [json.dumps(r, ensure_ascii=False) for r in records]
    transcript_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    if full_bytes_padding > 0:
        full_path = logs_dir / "transcript_full.jsonl"
        with full_path.open("wb") as fh:
            fh.write(transcript_path.read_bytes())
            fh.write(b" " * full_bytes_padding)
    return transcript_path


def run_selftest() -> int:
    """运行纯本地临时目录与模拟 HTTP 服务的自检测试集。"""
    results: list[str] = []

    class MockState:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.create_mode = "ok"
            self.expected_token = "test-csrf-token-123"

    state = MockState()

    class MockHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8")
            parsed = json.loads(raw_body) if raw_body else {}
            state.calls.append(
                {
                    "path": self.path,
                    "content_type": self.headers.get("Content-Type", ""),
                    "protocol": self.headers.get("Connect-Protocol-Version", ""),
                    "csrf": self.headers.get("x-antigravity-csrf-token", ""),
                    "body": parsed,
                }
            )
            if self.path == "/product.v1.ConversationService/CreateConversation":
                if state.create_mode == "http_error":
                    resp = json.dumps({"message": "internal error"}).encode("utf-8")
                    self.send_response(500)
                elif state.create_mode == "missing_id":
                    resp = json.dumps({"conversation": {}}).encode("utf-8")
                    self.send_response(200)
                else:
                    resp = json.dumps(
                        {
                            "conversation": {
                                "id": "new-conv-001",
                                "state": {"runState": "RUN_STATE_RUNNING"},
                            }
                        }
                    ).encode("utf-8")
                    self.send_response(200)
            elif self.path == "/product.v1.ConversationService/UpdateConversation":
                resp = json.dumps(
                    {
                        "conversation": {
                            "id": parsed.get("conversationId", ""),
                            "annotations": parsed.get("annotations", {}),
                        }
                    }
                ).encode("utf-8")
                self.send_response(200)
            else:
                resp = b"{}"
                self.send_response(404)

            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    ls_address = f"127.0.0.1:{port}"

    try:
        with tempfile.TemporaryDirectory(prefix="conv_handoff_selftest_") as tmp:
            brain_root = Path(tmp)

            # 测试 1：小于 1 MiB 不触发阈值且不发起 HTTP 请求。
            small_id = "conv-small-001"
            _write_transcript(
                brain_root,
                small_id,
                [
                    {"type": "USER_INPUT", "content": "开始测试"},
                    {"type": "PLANNER_RESPONSE", "content": "简短响应内容。"},
                ],
            )
            small_info = inspect_conversation_logs(brain_root, small_id, 1.0)
            assert small_info["exceeded"] is False, small_info
            assert small_info["lines"] == 2, small_info
            skipped = execute_handoff(
                from_id=small_id,
                brain_root=brain_root,
                title=None,
                model="pro",
                state_file=None,
                extra_prompt=None,
                tags=[],
                threshold_mb=1.0,
                force=False,
                archive_old=True,
                dry_run=False,
                project_id=None,
                ls_address=ls_address,
                csrf_token=state.expected_token,
                timeout=10.0,
            )
            assert skipped.get("skipped") is True, skipped
            assert len(state.calls) == 0, state.calls
            results.append("PASS 1: 小于 1 MiB 未触发阈值且未创建新会话")

            # 测试 2：大于 1 MiB（由 transcript_full.jsonl 决定）触发阈值，check --exit-on-exceed 返回 10。
            large_id = "conv-large-001"
            valid_summary = "有效规划输出：" + ("模块验证完成并记录指标。" * 15) + "\u2028末尾标记"
            assert len(valid_summary) > MIN_PLANNER_RESPONSE_CHARS
            _write_transcript(
                brain_root,
                large_id,
                [
                    {"type": "USER_INPUT", "content": "执行任务"},
                    {"type": "PLANNER_RESPONSE", "content": "短文本"},
                    {"type": "PLANNER_RESPONSE", "content": valid_summary},
                    {"type": "PLANNER_RESPONSE", "thinking": "仅工具调用", "tool_calls": [{}]},
                    {"type": "ERROR_MESSAGE", "content": "最后一条错误记录，应当被忽略。" * 10},
                ],
                full_bytes_padding=BYTES_PER_MIB + 1024,
            )
            large_info = inspect_conversation_logs(brain_root, large_id, 1.0)
            assert large_info["exceeded"] is True, large_info
            assert large_info["transcript_full_bytes"] > BYTES_PER_MIB, large_info
            assert large_info["lines"] == 5, large_info
            check_args = argparse.Namespace(
                conv_id=large_id,
                brain_root=str(brain_root),
                threshold_mb=1.0,
                json=True,
                exit_on_exceed=True,
            )
            # 捕获标准输出，避免污染自检汇总。
            saved_stdout = sys.stdout
            try:
                sys.stdout = open(os.devnull, "w", encoding="utf-8")
                rc = run_check(check_args)
            finally:
                sys.stdout.close()
                sys.stdout = saved_stdout
            assert rc == EXIT_EXCEEDED, rc
            results.append("PASS 2: 大于 1 MiB 触发阈值且 --exit-on-exceed 返回 10")

            # 测试 3：自动提取最后一条有效 PLANNER_RESPONSE，忽略末尾 ERROR_MESSAGE，并验证 4000 字符截断。
            extracted = extract_last_planner_response(
                get_logs_dir(brain_root, large_id) / "transcript.jsonl"
            )
            assert extracted == valid_summary, f"extracted mismatch: {extracted[:80]}"
            assert "错误记录" not in extracted

            trunc_id = "conv-trunc-001"
            oversized_text = "A" * 5200
            _write_transcript(
                brain_root,
                trunc_id,
                [{"type": "PLANNER_RESPONSE", "content": oversized_text}],
            )
            truncated = extract_last_planner_response(
                get_logs_dir(brain_root, trunc_id) / "transcript.jsonl"
            )
            assert len(truncated) == MAX_SUMMARY_CHARS, len(truncated)
            results.append("PASS 3: 自动提取有效 PLANNER_RESPONSE、忽略 ERROR_MESSAGE 并按 4000 字符截断")

            # 测试 4：mock CreateConversation 成功后才触发 UpdateConversation 归档，校验请求头与顺序。
            state.calls.clear()
            state.create_mode = "ok"
            handoff_res = execute_handoff(
                from_id=large_id,
                brain_root=brain_root,
                title="续推任务",
                model="pro",
                state_file=None,
                extra_prompt="继续执行下一步验证。",
                tags=["handoff", "selftest"],
                threshold_mb=1.0,
                force=False,
                archive_old=True,
                dry_run=False,
                project_id="proj-123",
                ls_address=ls_address,
                csrf_token=state.expected_token,
                timeout=10.0,
            )
            assert handoff_res["new_conversation_id"] == "new-conv-001", handoff_res
            assert handoff_res["old_conversation_id"] == large_id, handoff_res
            assert handoff_res["old_archived"] is True, handoff_res
            assert handoff_res["old_max_mb"] > 1.0, handoff_res
            assert handoff_res["run_state"] == "RUN_STATE_RUNNING", handoff_res
            assert len(state.calls) == 2, state.calls
            assert state.calls[0]["path"] == "/product.v1.ConversationService/CreateConversation"
            assert state.calls[1]["path"] == "/product.v1.ConversationService/UpdateConversation"
            for call in state.calls:
                assert call["content_type"] == "application/json; charset=utf-8", call
                assert call["protocol"] == "1", call
                assert call["csrf"] == state.expected_token, call
            create_body = state.calls[0]["body"]
            assert create_body["title"] == "续推任务"
            assert create_body["model"] == "pro"
            assert create_body["tags"] == ["handoff", "selftest"]
            assert create_body["projectId"] == "proj-123"
            assert valid_summary in create_body["prompt"][0]["text"]
            assert "继续执行下一步验证。" in create_body["prompt"][0]["text"]
            archive_body = state.calls[1]["body"]
            assert archive_body == {
                "conversationId": large_id,
                "annotations": {"archived": True},
            }, archive_body
            results.append("PASS 4: CreateConversation 成功后按序调用 UpdateConversation 归档旧会话")

            # 测试 5：CreateConversation 失败（HTTP 500 或缺失 conversation.id）时不归档旧会话。
            for failure_mode in ("http_error", "missing_id"):
                state.calls.clear()
                state.create_mode = failure_mode
                failed = False
                try:
                    execute_handoff(
                        from_id=large_id,
                        brain_root=brain_root,
                        title="失败用例",
                        model="pro",
                        state_file=None,
                        extra_prompt=None,
                        tags=[],
                        threshold_mb=1.0,
                        force=True,
                        archive_old=True,
                        dry_run=False,
                        project_id=None,
                        ls_address=ls_address,
                        csrf_token=state.expected_token,
                        timeout=10.0,
                    )
                except RuntimeError:
                    failed = True
                assert failed is True, f"expected failure for mode={failure_mode}"
                assert len(state.calls) == 1, state.calls
                assert state.calls[0]["path"] == "/product.v1.ConversationService/CreateConversation"
            results.append("PASS 5: CreateConversation 失败（HTTP 500 / 缺失 ID）时未调用 UpdateConversation")

            # 测试 6：--state-file 与 --dry-run 行为校验。
            state.calls.clear()
            state_file = brain_root / "CURRENT_STATE.md"
            state_file.write_text("外置状态内容：已完成阶段 A，待执行阶段 B。", encoding="utf-8")
            dry_res = execute_handoff(
                from_id=small_id,
                brain_root=brain_root,
                title="演练交接",
                model="pro",
                state_file=state_file,
                extra_prompt=None,
                tags=[],
                threshold_mb=1.0,
                force=True,
                archive_old=True,
                dry_run=True,
                project_id=None,
                ls_address="",
                csrf_token="",
                timeout=10.0,
            )
            assert dry_res["dry_run"] is True, dry_res
            assert "外置状态内容：已完成阶段 A，待执行阶段 B。" in dry_res["create_request"]["prompt"][0]["text"]
            assert dry_res["archive_request"] == {
                "conversationId": small_id,
                "annotations": {"archived": True},
            }
            assert len(state.calls) == 0, state.calls
            results.append("PASS 6: --state-file 优先注入且 --dry-run 不发起 HTTP 请求")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    for line in results:
        print(line)
    print(f"SELFTEST_PASSED: {len(results)}/{len(results)}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="会话上下文日志阈值检测与自动交接工具（纯标准库）。"
    )
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="运行内置临时目录与模拟 HTTP 服务自检。",
    )
    subparsers = parser.add_subparsers(dest="command", required=False)

    check_parser = subparsers.add_parser("check", help="检测会话日志文件体积与行数。")
    check_parser.add_argument(
        "--conv-id",
        default=None,
        help="目标会话 ID；缺省取环境变量 ANTIGRAVITY_CONVERSATION_ID。",
    )
    check_parser.add_argument(
        "--brain-root",
        default=str(DEFAULT_BRAIN_ROOT),
        help=f"brain 根目录路径（默认：{DEFAULT_BRAIN_ROOT}）。",
    )
    check_parser.add_argument(
        "--threshold-mb",
        type=float,
        default=DEFAULT_THRESHOLD_MB,
        help=f"体积阈值（MiB，默认：{DEFAULT_THRESHOLD_MB}）。",
    )
    check_parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出结果。",
    )
    check_parser.add_argument(
        "--exit-on-exceed",
        action="store_true",
        help=f"超过阈值时返回退出码 {EXIT_EXCEEDED}。",
    )

    handoff_parser = subparsers.add_parser(
        "handoff", help="超过阈值或强制模式下创建新会话并可选归档旧会话。"
    )
    handoff_parser.add_argument(
        "--from-id",
        default=None,
        help="旧会话 ID；缺省取环境变量 ANTIGRAVITY_CONVERSATION_ID。",
    )
    handoff_parser.add_argument(
        "--brain-root",
        default=str(DEFAULT_BRAIN_ROOT),
        help=f"brain 根目录路径（默认：{DEFAULT_BRAIN_ROOT}）。",
    )
    handoff_parser.add_argument(
        "--title",
        default=None,
        help="新会话标题。",
    )
    handoff_parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"新会话模型别名或 ID（默认：{DEFAULT_MODEL}）。",
    )
    handoff_parser.add_argument(
        "--state-file",
        default=None,
        help="可选外置状态文件路径（例如 CURRENT_STATE.md），其内容作为核心交接上下文。",
    )
    handoff_parser.add_argument(
        "--extra-prompt",
        default=None,
        help="可选附加续推指令。",
    )
    handoff_parser.add_argument(
        "--tags",
        default=None,
        help="逗号分隔的新会话标签列表。",
    )
    handoff_parser.add_argument(
        "--project-id",
        default=None,
        help="可选项目 ID；缺省取环境变量 ANTIGRAVITY_PROJECT_ID。",
    )
    handoff_parser.add_argument(
        "--threshold-mb",
        type=float,
        default=DEFAULT_THRESHOLD_MB,
        help=f"体积阈值（MiB，默认：{DEFAULT_THRESHOLD_MB}）。",
    )
    handoff_parser.add_argument(
        "--force",
        action="store_true",
        help="忽略体积阈值强制执行交接。",
    )
    handoff_parser.add_argument(
        "--archive-old",
        action="store_true",
        help="新会话创建成功后将旧会话 annotations.archived 置为 true。",
    )
    handoff_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅输出构造的请求体，不实际发送 HTTP 请求。",
    )
    handoff_parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出结果。",
    )
    handoff_parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_HTTP_TIMEOUT,
        help=f"HTTP 请求超时秒数（默认：{DEFAULT_HTTP_TIMEOUT}）。",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()
    if args.command == "check":
        try:
            return run_check(args)
        except (ValueError, FileNotFoundError) as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return EXIT_USAGE_ERROR
    if args.command == "handoff":
        try:
            return run_handoff(args)
        except (ValueError, FileNotFoundError) as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return EXIT_USAGE_ERROR
        except RuntimeError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return EXIT_ERROR

    parser.print_help(sys.stderr)
    return EXIT_USAGE_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
