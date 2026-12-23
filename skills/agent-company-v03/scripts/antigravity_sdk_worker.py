#!/usr/bin/env python3
"""antigravity_sdk_worker.py — Official google-antigravity SDK local runtime worker.

Reads Gemini API key, flash model, and Clash proxy settings from
``company_config.local.json`` via ``paths_util.load_config()``, runs the
official ``google.antigravity.Agent`` with ``LocalAgentConfig`` and
``CapabilitiesConfig``, enforces timeout via ``asyncio.wait_for``, and redacts
any secrets before output.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import socket
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import paths_util  # noqa: E402
from google.antigravity import (  # noqa: E402
    Agent,
    BuiltinTools,
    CapabilitiesConfig,
    LocalAgentConfig,
)
from google.antigravity.hooks import policy  # noqa: E402

DEFAULT_FLASH_MODEL = "gemini-3.5-flash-lite"
DEFAULT_CLASH_PORT = 7897
DEFAULT_TIMEOUT_SEC = 180
MAX_RATE_LIMIT_RETRIES = 2
RATE_LIMIT_RETRY_BUFFER_SEC = 2.0
RATE_LIMIT_MIN_REMAINING_SEC = 20.0
USER_ERROR_MAX_LEN = 400


class _RateLimitFriendlyError(RuntimeError):
    """Rate-limit error already formatted as a concise user-facing message."""


def _is_rate_limit_error(exc_text: str) -> bool:
    """Return True if exception text indicates an API 429 / quota rate limit."""
    if not exc_text:
        return False
    lowered = exc_text.lower()
    if re.search(r"(?<![0-9])429(?![0-9])", lowered):
        return True
    return any(
        marker in lowered
        for marker in (
            "resource_exhausted",
            "exceeded your current quota",
            "rate limit",
        )
    )


def _extract_retry_delay_sec(exc_text: str, default: float = 20.0) -> float:
    """Extract retry delay in seconds from exception text, clamped to [5.0, 65.0]."""
    delay = default
    if exc_text:
        match = re.search(r"retry\s+in\s+(\d+(?:\.\d+)?)s", exc_text, re.IGNORECASE)
        if not match:
            match = re.search(r"retryDelay[:\s'\"]*(\d+(?:\.\d+)?)s", exc_text, re.IGNORECASE)
        if match:
            try:
                delay = float(match.group(1))
            except ValueError:
                delay = default
    return max(5.0, min(65.0, delay))


def _format_user_error(exc: Exception, model: str) -> str:
    """Format an exception as a concise user-facing Chinese error message."""
    if isinstance(exc, _RateLimitFriendlyError):
        return str(exc)
    exc_text = str(exc)
    if _is_rate_limit_error(exc_text):
        wait_sec = round(_extract_retry_delay_sec(exc_text))
        return (
            f"Google Gemini API 免费层触发分钟级限流（Error 429，模型 {model}，免费层约 15 次/分钟）；"
            f"等待约 {wait_sec} 秒后即可自动恢复，飞书通道本身正常。"
        )
    msg = f"Antigravity SDK 执行异常：{exc_text}"
    if len(msg) > USER_ERROR_MAX_LEN:
        return msg[: USER_ERROR_MAX_LEN - 3] + "..."
    return msg

READ_ONLY_TOOLS = [
    BuiltinTools.VIEW_FILE,
    BuiltinTools.LIST_DIR,
    BuiltinTools.SEARCH_DIR,
    BuiltinTools.FIND_FILE,
    BuiltinTools.READ_URL_CONTENT,
    BuiltinTools.FINISH,
]

SYSTEM_INSTRUCTIONS = """你是本地工程任务执行器（基于 google-antigravity SDK 运行时），正在用户本机工作站上通过官方工具链直接执行任务。

【核心工作准则】
1. 对用户下达的 L1 低风险任务，直接调用本机工具（读取/检索/编辑/创建文件、运行命令等）完成实际操作，并以工具返回结果作为唯一事实依据，严禁凭空编造未执行的操作、文件内容、路径或测试输出。
2. 安全红线（绝对禁止）：
   - 严禁输出或泄露任何 API Key、Secret、Token、Webhook URL、本地密码或隐私配置明文；
   - 严禁在未经用户明确二次审批的情况下执行破坏性删除（如 rm -rf、清空目录、格式化磁盘）、强制推送（git push --force）、向外部推送敏感信息或任何资金/支付/下单操作；
   - 若发现任务属于上述高风险或需破坏性操作，立即停止修改并说明受阻原因，请求用户确认。
3. 语言与输出规范：
   - 严禁使用比喻、类比、拟人、文学化、游戏化及任何非正式称呼，一律使用严格、平实、标准的科学、工程与学术语言，使用简体中文回答。
   - 默认按以下结构输出回执（若用户明确指定了“一句话回答”等极简格式，则优先按用户要求直接给出准确结果）：
     1. **执行结果**（成功 / 受阻）
     2. **已执行操作**
     3. **文件/产物路径**（如有）
     4. **验证结果**"""

READ_ONLY_APPENDIX = (
    "\n\n【当前运行模式：只读模式（--read-only）】\n"
    "当前仅开放只读查看工具，禁止修改文件或执行写操作命令。"
)


def configure_stdio() -> None:
    """Ensure UTF-8 stdout/stderr without BOM on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def redact_secrets(text: str, api_key: str = "") -> str:
    """Redact API keys, tokens, webhooks, and open_ids from text."""
    if not text:
        return ""
    cleaned = text
    if api_key:
        cleaned = cleaned.replace(api_key, "***")
    cleaned = re.sub(r"ou_[0-9a-fA-F]{16,}", "ou_***", cleaned)
    cleaned = re.sub(
        r"(?i)(app_secret|secret|webhook|api_key|x-goog-api-key|token)\s*[=:]\s*\S+",
        r"\1=***",
        cleaned,
    )
    cleaned = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]+", r"\1***", cleaned)
    cleaned = re.sub(r"\bsk-[A-Za-z0-9_-]{16,}", "sk-***", cleaned)
    cleaned = re.sub(r"\bAIza[0-9A-Za-z_-]{20,}", "AIza***", cleaned)
    return cleaned


def detect_clash_proxy(cfg: dict[str, Any]) -> str | None:
    """Return local Clash proxy URL if enabled and TCP port is reachable."""
    gemini_cfg = cfg.get("gemini") if isinstance(cfg.get("gemini"), dict) else {}
    use_proxy = gemini_cfg.get("use_clash_proxy", True)
    if not use_proxy:
        return None

    raw_port = gemini_cfg.get("clash_port") or cfg.get("clash_port") or DEFAULT_CLASH_PORT
    try:
        port = int(raw_port)
    except (TypeError, ValueError):
        port = DEFAULT_CLASH_PORT
    if port <= 0 or port > 65535:
        return None

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.35):
            return f"http://127.0.0.1:{port}"
    except OSError:
        return None


def apply_proxy_env(proxy_url: str | None) -> dict[str, str] | None:
    """Set HTTP_PROXY/HTTPS_PROXY in os.environ and return env dict for harness."""
    if not proxy_url:
        return None
    proxy_vars = {
        "HTTP_PROXY": proxy_url,
        "HTTPS_PROXY": proxy_url,
        "http_proxy": proxy_url,
        "https_proxy": proxy_url,
    }
    os.environ.update(proxy_vars)
    return proxy_vars


def resolve_settings(cfg: dict[str, Any]) -> tuple[str, str, str | None]:
    """Return (api_key, flash_model, proxy_url) from company config."""
    gemini_cfg = cfg.get("gemini") if isinstance(cfg.get("gemini"), dict) else {}
    api_key = str(gemini_cfg.get("api_key") or "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
    flash_model = str(gemini_cfg.get("flash_model") or DEFAULT_FLASH_MODEL).strip() or DEFAULT_FLASH_MODEL
    proxy_url = detect_clash_proxy(cfg)
    return api_key, flash_model, proxy_url


async def _run_agent_once(
    *,
    prompt: str,
    model: str,
    api_key: str,
    cwd: Path,
    read_only: bool,
    proxy_env: dict[str, str] | None,
) -> tuple[str, str | None]:
    """Run one Agent turn inside a managed temporary save_dir."""
    instructions = SYSTEM_INSTRUCTIONS + (READ_ONLY_APPENDIX if read_only else "")
    if read_only:
        capabilities = CapabilitiesConfig(
            enabled_tools=READ_ONLY_TOOLS,
            enable_subagents=False,
        )
    else:
        capabilities = CapabilitiesConfig()

    with tempfile.TemporaryDirectory(prefix="ag_sdk_worker_", ignore_cleanup_errors=True) as save_dir:
        agent_cfg = LocalAgentConfig(
            model=model,
            api_key=api_key,
            system_instructions=instructions,
            capabilities=capabilities,
            policies=[policy.allow_all()],
            workspaces=[str(cwd)],
            save_dir=save_dir,
            env=proxy_env,
        )
        async with Agent(agent_cfg) as agent:
            response = await agent.chat(prompt)
            text = (await response.text() or "").strip()
            if not text:
                follow = await agent.chat(
                    "你刚才没有输出最终回复文本。请不要再调用新工具，直接用简洁中文汇总："
                    "1) 执行结果（成功/受阻） 2) 已完成的操作或原因 3) 关键文件路径与验证结论。"
                )
                text = (await follow.text() or "").strip()
            conv_id = agent.conversation_id
            return text, conv_id


async def execute_task(
    *,
    prompt: str,
    model: str,
    api_key: str,
    cwd: Path,
    timeout_sec: int,
    read_only: bool,
    proxy_env: dict[str, str] | None,
) -> tuple[str, str | None]:
    """Enforce total timeout and auto-retry transient 429 rate-limit errors."""
    deadline = time.monotonic() + float(timeout_sec)
    max_attempts = 1 + MAX_RATE_LIMIT_RETRIES

    for attempt in range(max_attempts):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Antigravity SDK 执行超时（>{timeout_sec}s）")
        try:
            return await asyncio.wait_for(
                _run_agent_once(
                    prompt=prompt,
                    model=model,
                    api_key=api_key,
                    cwd=cwd,
                    read_only=read_only,
                    proxy_env=proxy_env,
                ),
                timeout=remaining,
            )
        except TimeoutError:
            raise
        except Exception as exc:  # noqa: BLE001
            exc_text = str(exc)
            if not _is_rate_limit_error(exc_text):
                raise
            wait_sec = _extract_retry_delay_sec(exc_text) + RATE_LIMIT_RETRY_BUFFER_SEC
            remaining = deadline - time.monotonic()
            if attempt < max_attempts - 1 and remaining - wait_sec >= RATE_LIMIT_MIN_REMAINING_SEC:
                await asyncio.sleep(wait_sec)
                continue
            raise _RateLimitFriendlyError(_format_user_error(exc, model)) from exc

    raise TimeoutError(f"Antigravity SDK 执行超时（>{timeout_sec}s）")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a local task via the official google-antigravity Python SDK."
    )
    parser.add_argument("--prompt", required=True, help="Task prompt for the Antigravity agent")
    parser.add_argument(
        "--cwd",
        default="",
        help=f"Workspace directory (default: {paths_util.COMPANY_HOME})",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SEC,
        help=f"Timeout in seconds (default: {DEFAULT_TIMEOUT_SEC})",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Restrict agent to read-only inspection tools only",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON result to stdout",
    )
    return parser


def emit_result(
    *,
    as_json: bool,
    ok: bool,
    model: str,
    read_only: bool,
    cwd: Path,
    elapsed_ms: int,
    content: str = "",
    error: str = "",
    conversation_id: str | None = None,
    api_key: str = "",
) -> None:
    safe_content = redact_secrets(content, api_key).strip()
    safe_error = redact_secrets(error, api_key).strip()
    if as_json:
        payload: dict[str, Any] = {
            "ok": ok,
            "model": model,
            "read_only": read_only,
            "cwd": str(cwd),
            "conversation_id": conversation_id or "",
            "elapsed_ms": elapsed_ms,
            "content": safe_content,
            "error": safe_error,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if ok:
            print(safe_content)
        else:
            print(f"[ERROR] {safe_error}", file=sys.stderr)


def main() -> int:
    configure_stdio()
    args = build_parser().parse_args()

    prompt = (args.prompt or "").strip()
    timeout_sec = max(5, int(args.timeout or DEFAULT_TIMEOUT_SEC))
    raw_cwd = (args.cwd or "").strip()
    cwd = Path(raw_cwd).expanduser().resolve() if raw_cwd else paths_util.COMPANY_HOME.resolve()

    if not prompt:
        emit_result(
            as_json=args.json,
            ok=False,
            model="",
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=0,
            error="prompt 不能为空",
        )
        return 2

    if not cwd.exists() or not cwd.is_dir():
        emit_result(
            as_json=args.json,
            ok=False,
            model="",
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=0,
            error=f"工作目录不存在或不是目录：{cwd}",
        )
        return 2

    cfg = paths_util.load_config()
    api_key, model, proxy_url = resolve_settings(cfg)
    if not api_key:
        emit_result(
            as_json=args.json,
            ok=False,
            model=model,
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=0,
            error="未配置 gemini.api_key（company_config.local.json 或 GEMINI_API_KEY）",
        )
        return 1

    proxy_env = apply_proxy_env(proxy_url)
    started = time.perf_counter()

    try:
        content, conv_id = asyncio.run(
            execute_task(
                prompt=prompt,
                model=model,
                api_key=api_key,
                cwd=cwd,
                timeout_sec=timeout_sec,
                read_only=args.read_only,
                proxy_env=proxy_env,
            )
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        if not content:
            emit_result(
                as_json=args.json,
                ok=False,
                model=model,
                read_only=args.read_only,
                cwd=cwd,
                elapsed_ms=elapsed_ms,
                conversation_id=conv_id,
                error="Antigravity SDK 返回空内容",
                api_key=api_key,
            )
            return 1
        emit_result(
            as_json=args.json,
            ok=True,
            model=model,
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=elapsed_ms,
            content=content,
            conversation_id=conv_id,
            api_key=api_key,
        )
        return 0
    except TimeoutError:
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        emit_result(
            as_json=args.json,
            ok=False,
            model=model,
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=elapsed_ms,
            error=f"Antigravity SDK 执行超时（>{timeout_sec}s）",
            api_key=api_key,
        )
        return 124
    except Exception as exc:  # noqa: BLE001
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        emit_result(
            as_json=args.json,
            ok=False,
            model=model,
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=elapsed_ms,
            error=_format_user_error(exc, model),
            api_key=api_key,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
