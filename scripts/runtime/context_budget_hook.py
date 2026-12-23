#!/usr/bin/env python3
"""
Antigravity PreInvocation 会话日志体积阈值检测 Hook（纯 Python 标准库，零第三方依赖）。

功能说明：
1. 从 stdin 读取 camelCase JSON payload（关键字段：conversationId、transcriptPath、
   artifactDirectoryPath）。
2. 检查 transcriptPath 与同目录 transcript_full.jsonl 的字节数，取较大值与阈值
   （默认 1.0 MiB，可通过环境变量 AGY_CONTEXT_THRESHOLD_MB 覆盖）比较。
3. 未达阈值时输出 `{}`；达到或超过阈值时，通过防重复标记文件
   `<artifactDirectoryPath>/.context_handoff_warned.json`（缺失时回退至 transcriptPath
   同目录）控制提醒频次：首次超阈值或距上次提醒体积再增至少 0.5 MiB（524288 字节）时
   注入 `systemMessage` 提示调用 `conv_handoff.py` 执行会话交接，其余情况输出 `{}`。
4. 任何异常或诊断信息仅写入 stderr；stdout 始终输出合法单行 JSON，退出码恒为 0。
5. 支持 `--selftest` 参数执行 5 项内置自检测试。
"""

from __future__ import annotations

import datetime
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

BYTES_PER_MIB = 1024 * 1024
DEFAULT_THRESHOLD_MB = 1.0
REWARN_STEP_BYTES = 524288  # 0.5 MiB
THRESHOLD_ENV_VAR = "AGY_CONTEXT_THRESHOLD_MB"
MARKER_FILENAME = ".context_handoff_warned.json"
SIBLING_FULL_FILENAME = "transcript_full.jsonl"
CONV_HANDOFF_SCRIPT = r"D:\智能体公司\08_机房\工具\v0.3\conv_handoff.py"


def configure_stdio() -> None:
    """将 stdout 与 stderr 切换为 UTF-8，避免 Windows 代码页导致中文乱码。"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def log_err(message: str) -> None:
    """将诊断信息写入 stderr，不影响 stdout JSON 契约。"""
    try:
        sys.stderr.write(f"[context_budget_hook] {message}\n")
        sys.stderr.flush()
    except OSError:
        pass


def emit_json(payload: dict[str, Any]) -> None:
    """向 stdout 输出单行合法 JSON。"""
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def parse_threshold_mb(raw_value: str | None = None) -> float:
    """解析 MiB 阈值，非法值记录告警并回退至默认值 1.0。"""
    value = os.environ.get(THRESHOLD_ENV_VAR) if raw_value is None else raw_value
    if value is None or not value.strip():
        return DEFAULT_THRESHOLD_MB
    try:
        parsed = float(value.strip())
    except ValueError:
        log_err(f"环境变量 {THRESHOLD_ENV_VAR} 值无效（{value!r}），回退为 {DEFAULT_THRESHOLD_MB} MiB。")
        return DEFAULT_THRESHOLD_MB
    if not math.isfinite(parsed) or parsed <= 0:
        log_err(f"环境变量 {THRESHOLD_ENV_VAR} 须为正有限数（{value!r}），回退为 {DEFAULT_THRESHOLD_MB} MiB。")
        return DEFAULT_THRESHOLD_MB
    return parsed


def safe_file_size(path: Path) -> int:
    """安全获取文件字节数，文件不存在或不可读时返回 0。"""
    try:
        if path.is_file():
            return path.stat().st_size
    except OSError as exc:
        log_err(f"读取文件体积失败：{path}（{exc}）")
    return 0


def measure_max_transcript_bytes(transcript_path_str: str) -> int:
    """检查 transcriptPath 与同目录 transcript_full.jsonl 的字节数并返回较大值。"""
    if not transcript_path_str:
        return 0
    transcript_path = Path(transcript_path_str)
    size_compact = safe_file_size(transcript_path)
    full_path = transcript_path.parent / SIBLING_FULL_FILENAME
    size_full = size_compact if full_path == transcript_path else safe_file_size(full_path)
    return max(size_compact, size_full)


def resolve_marker_path(artifact_dir_str: str, transcript_path_str: str) -> Path | None:
    """确定防重复标记文件路径。"""
    if artifact_dir_str:
        return Path(artifact_dir_str) / MARKER_FILENAME
    if transcript_path_str:
        return Path(transcript_path_str).parent / MARKER_FILENAME
    return None


def read_marker_state(marker_path: Path) -> dict[str, Any]:
    """读取防重复标记文件；不存在或解析失败时返回空字典。"""
    try:
        if not marker_path.is_file():
            return {}
        raw = marker_path.read_text(encoding="utf-8", errors="replace")
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError) as exc:
        log_err(f"读取标记文件失败（忽略并视为未提醒）：{marker_path}（{exc}）")
    return {}


def write_marker_state(marker_path: Path, last_warned_bytes: int, warn_count: int) -> None:
    """以原子替换方式写入防重复标记文件。"""
    payload = {
        "last_warned_bytes": int(last_warned_bytes),
        "warn_count": int(warn_count),
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = marker_path.with_name(f"{marker_path.name}.tmp.{os.getpid()}")
        tmp_path.write_text(serialized, encoding="utf-8")
        os.replace(tmp_path, marker_path)
    except OSError as exc:
        log_err(f"写入标记文件失败：{marker_path}（{exc}）")


def build_warning_output(max_mb: float, threshold_mb: float, conversation_id: str) -> dict[str, Any]:
    """构造严格符合 PreInvocationHookResult 契约的 injectSteps 输出。"""
    conv_arg = conversation_id.strip() if conversation_id else "<conversationId>"
    message = (
        f"【系统上下文阈值强制门禁】当前会话日志已达 {max_mb:.2f} MB（超过 {threshold_mb:.2f} MB 阈值）。"
        "请立即停止开启新的长推演：1) 先将当前已验证进展写入项目 CURRENT_STATE.md（如无状态文件可省略）；"
        f"2) 随即调用 `py {CONV_HANDOFF_SCRIPT} handoff --from-id {conv_arg} --archive-old` "
        "自动切换至全新干净会话并归档本会话。"
    )
    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": message,
                }
            }
        ]
    }


def evaluate_payload(payload: Any, threshold_mb: float | None = None) -> dict[str, Any]:
    """根据已解析的 stdin payload 执行阈值检查与去重判定，返回待输出字典。"""
    if not isinstance(payload, dict):
        return {}

    conv_id = payload.get("conversationId")
    transcript_path = payload.get("transcriptPath")
    artifact_dir = payload.get("artifactDirectoryPath")

    conv_id_str = conv_id if isinstance(conv_id, str) else ""
    transcript_str = transcript_path.strip() if isinstance(transcript_path, str) else ""
    artifact_str = artifact_dir.strip() if isinstance(artifact_dir, str) else ""

    if not transcript_str:
        return {}

    eff_threshold_mb = parse_threshold_mb() if threshold_mb is None else threshold_mb
    threshold_bytes = int(eff_threshold_mb * BYTES_PER_MIB)
    max_bytes = measure_max_transcript_bytes(transcript_str)

    if max_bytes < threshold_bytes:
        return {}

    marker_path = resolve_marker_path(artifact_str, transcript_str)
    prev_state: dict[str, Any] = read_marker_state(marker_path) if marker_path is not None else {}

    last_warned_raw = prev_state.get("last_warned_bytes")
    last_warned_bytes: int | None = None
    if isinstance(last_warned_raw, int) and not isinstance(last_warned_raw, bool):
        last_warned_bytes = last_warned_raw

    prev_count_raw = prev_state.get("warn_count")
    prev_count = prev_count_raw if isinstance(prev_count_raw, int) and not isinstance(prev_count_raw, bool) else 0

    should_warn = last_warned_bytes is None or (max_bytes - last_warned_bytes) >= REWARN_STEP_BYTES
    if not should_warn:
        return {}

    if marker_path is not None:
        write_marker_state(marker_path, max_bytes, prev_count + 1)

    max_mb = max_bytes / BYTES_PER_MIB
    return build_warning_output(max_mb, eff_threshold_mb, conv_id_str)


def read_stdin_text() -> str:
    """按 UTF-8 安全读取 stdin 全文，兼容 BOM。"""
    if hasattr(sys.stdin, "buffer") and sys.stdin.buffer is not None:
        raw_bytes = sys.stdin.buffer.read()
        return raw_bytes.decode("utf-8-sig", errors="replace")
    return sys.stdin.read().lstrip("\ufeff")


def handle_raw_stdin(raw_text: str) -> dict[str, Any]:
    """解析原始 stdin 字符串并执行评估；空输入或非法 JSON 优雅返回 {}。"""
    stripped = raw_text.strip()
    if not stripped:
        return {}
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError as exc:
        log_err(f"stdin JSON 解析失败：{exc}")
        return {}
    return evaluate_payload(payload)


def _assert_valid_warning(result: dict[str, Any], conv_id: str, label: str) -> None:
    """校验 injectSteps 警告输出结构与关键字段。"""
    if list(result.keys()) != ["injectSteps"]:
        raise AssertionError(f"{label}：顶层键异常：{list(result.keys())}")
    steps = result["injectSteps"]
    if not isinstance(steps, list) or len(steps) != 1:
        raise AssertionError(f"{label}：injectSteps 须为单元素列表")
    msg_obj = steps[0].get("systemMessage")
    if not isinstance(msg_obj, dict):
        raise AssertionError(f"{label}：injectSteps[0].systemMessage 须为对象")
    text = msg_obj.get("systemMessage")
    if not isinstance(text, str) or not text:
        raise AssertionError(f"{label}：systemMessage 文本为空或类型错误")
    if "conv_handoff.py" not in text:
        raise AssertionError(f"{label}：提示文本缺少 conv_handoff.py")
    if conv_id not in text:
        raise AssertionError(f"{label}：提示文本缺少 conversationId ({conv_id})")


def run_selftest() -> int:
    """执行 5 项内置自检测试。"""
    results: list[tuple[str, bool, str]] = []
    conv_id = "test-conv-01234567-89ab-cdef"

    def record(name: str, fn: Any) -> None:
        try:
            detail = fn()
            results.append((name, True, detail))
        except Exception as exc:  # noqa: BLE001
            results.append((name, False, str(exc)))

    with tempfile.TemporaryDirectory(prefix="ctx_hook_selftest_") as tmp_dir:
        base = Path(tmp_dir)
        logs_dir = base / "logs"
        art_dir = base / "artifacts"
        logs_dir.mkdir(parents=True, exist_ok=True)
        art_dir.mkdir(parents=True, exist_ok=True)
        transcript = logs_dir / "transcript.jsonl"
        transcript_full = logs_dir / SIBLING_FULL_FILENAME
        payload = {
            "conversationId": conv_id,
            "transcriptPath": str(transcript),
            "artifactDirectoryPath": str(art_dir),
        }

        def test_1_below_threshold() -> str:
            transcript.write_bytes(b"a" * (BYTES_PER_MIB - 1))
            out = evaluate_payload(payload, threshold_mb=1.0)
            if out != {}:
                raise AssertionError(f"预期 {{}}，实际得到：{out}")
            marker = art_dir / MARKER_FILENAME
            if marker.exists():
                raise AssertionError("未超阈值时不应创建标记文件")
            return f"bytes={BYTES_PER_MIB - 1}, out={{}}"

        def test_2_first_warning() -> str:
            transcript.write_bytes(b"a" * BYTES_PER_MIB)
            out = evaluate_payload(payload, threshold_mb=1.0)
            _assert_valid_warning(out, conv_id, "用例2")
            marker = json.loads((art_dir / MARKER_FILENAME).read_text(encoding="utf-8"))
            if marker.get("last_warned_bytes") != BYTES_PER_MIB or marker.get("warn_count") != 1:
                raise AssertionError(f"标记文件内容异常：{marker}")
            return f"bytes={BYTES_PER_MIB}, warn_count={marker['warn_count']}"

        def test_3_idempotent_silent() -> str:
            out_same = evaluate_payload(payload, threshold_mb=1.0)
            if out_same != {}:
                raise AssertionError(f"同体积二次触发预期 {{}}，实际：{out_same}")
            transcript.write_bytes(b"a" * (BYTES_PER_MIB + REWARN_STEP_BYTES - 1))
            out_small_grow = evaluate_payload(payload, threshold_mb=1.0)
            if out_small_grow != {}:
                raise AssertionError(f"增长不足 0.5 MiB 预期 {{}}，实际：{out_small_grow}")
            return f"同体积及 +{REWARN_STEP_BYTES - 1}B 均返回 {{}}"

        def test_4_rewarn_after_half_mib() -> str:
            # 同时验证取 transcript_full.jsonl 与 transcript.jsonl 中的较大值
            new_size = BYTES_PER_MIB + REWARN_STEP_BYTES
            transcript_full.write_bytes(b"b" * new_size)
            out = evaluate_payload(payload, threshold_mb=1.0)
            _assert_valid_warning(out, conv_id, "用例4")
            marker = json.loads((art_dir / MARKER_FILENAME).read_text(encoding="utf-8"))
            if marker.get("last_warned_bytes") != new_size or marker.get("warn_count") != 2:
                raise AssertionError(f"二次提醒后标记文件内容异常：{marker}")
            return f"full_bytes={new_size}, warn_count={marker['warn_count']}"

        def test_5_invalid_and_empty_stdin() -> str:
            script_path = Path(__file__).resolve()
            for label, stdin_bytes in (("空输入", b""), ("非法JSON", b"{bad json"), ("非对象JSON", b"[1,2,3]")):
                proc = subprocess.run(
                    [sys.executable, str(script_path)],
                    input=stdin_bytes,
                    capture_output=True,
                    check=False,
                    timeout=5,
                )
                if proc.returncode != 0:
                    raise AssertionError(f"{label} 退出码非 0：{proc.returncode}")
                stdout_text = proc.stdout.decode("utf-8", errors="replace").strip()
                if stdout_text != "{}":
                    raise AssertionError(f"{label} stdout 预期 '{{}}'，实际：{stdout_text!r}")
            return "空输入/非法JSON/非对象JSON 均返回 {} 且退出码 0"

        record("1. 低于 1.0 MiB 返回 {}", test_1_below_threshold)
        record("2. 达到 1.0 MiB 首次触发 injectSteps", test_2_first_warning)
        record("3. 同体积/不足 0.5 MiB 增量幂等静默", test_3_idempotent_silent)
        record("4. 再增 +0.5 MiB 后触发二次提醒", test_4_rewarn_after_half_mib)
        record("5. 空输入/非法 stdin 优雅返回 {} 且退出码 0", test_5_invalid_and_empty_stdin)

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    for name, ok, detail in results:
        status = "PASS" if ok else "FAIL"
        sys.stdout.write(f"[{status}] {name} — {detail}\n")
    sys.stdout.write(f"总计：{passed}/{total} 通过\n")
    return 0 if passed == total else 1


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    args = sys.argv[1:] if argv is None else argv
    if "--selftest" in args:
        return run_selftest()
    try:
        raw_text = read_stdin_text()
        result = handle_raw_stdin(raw_text)
        emit_json(result)
    except Exception as exc:  # noqa: BLE001
        log_err(f"未预期异常：{type(exc).__name__}: {exc}")
        try:
            emit_json({})
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
