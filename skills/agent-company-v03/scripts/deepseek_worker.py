#!/usr/bin/env python3
"""
v0.3 DeepSeek Direct API Worker (100% pure Python standard library).

Executes focused engineering/reasoning tasks via DeepSeek's OpenAI-compatible
`/chat/completions` endpoint while respecting `hands.deepseek_api.enabled` in
`company_config.local.json` and keeping all secrets redacted.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_SYSTEM_PROMPT = (
    "You are a concise, accurate senior software engineering assistant. "
    "Follow instructions strictly, cite exact file paths and symbols, and avoid fluff."
)
DEFAULT_MAX_CONTEXT_CHARS = 60000
DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_TOKENS = 4096
DEFAULT_TIMEOUT = 120

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INVALID_ARGS = 2
EXIT_HAND_DISABLED = 3


def configure_stdio() -> None:
    """Ensure UTF-8 stdout/stderr on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def default_config_path() -> Path:
    """Resolve company_config.local.json via AGENT_COMPANY_HOME or script location."""
    env_home = os.environ.get("AGENT_COMPANY_HOME", "").strip()
    if env_home:
        company_home = Path(env_home).expanduser().resolve()
    else:
        # 08_机房/工具/v0.3/deepseek_worker.py -> company root
        company_home = Path(__file__).resolve().parents[3]
    return company_home / "08_机房" / "配置" / "company_config.local.json"


def redact_secrets(text: str, api_key: str = "") -> str:
    """Mask API keys and bearer tokens so secrets never appear in output."""
    if not text:
        return text
    masked = text
    if api_key:
        masked = masked.replace(api_key, "[REDACTED]")
    masked = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]+", r"\1[REDACTED]", masked)
    masked = re.sub(r"\bsk-[A-Za-z0-9_\-]{8,}\b", "sk-[REDACTED]", masked)
    return masked


def load_config(config_path: Path, explicit: bool) -> dict[str, Any]:
    """Load JSON config file; fail if explicitly given and missing/invalid."""
    if not config_path.exists():
        if explicit:
            raise FileNotFoundError(f"Config file not found: {config_path}")
        return {}
    try:
        raw = config_path.read_text(encoding="utf-8-sig")
        data = json.loads(raw)
    except OSError as exc:
        raise RuntimeError(f"Failed to read config file {config_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in config file {config_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Config root must be a JSON object: {config_path}")
    return data


def is_hand_enabled(config: dict[str, Any]) -> bool:
    """Return False only if hands.deepseek_api.enabled is explicitly False."""
    hands = config.get("hands")
    if not isinstance(hands, dict):
        return True
    hand_cfg = hands.get("deepseek_api")
    if not isinstance(hand_cfg, dict):
        return True
    if "enabled" in hand_cfg:
        return bool(hand_cfg.get("enabled"))
    return True


def resolve_deepseek_settings(
    config: dict[str, Any],
    model_override: str | None,
) -> tuple[str, str, str, str]:
    """Return (api_key, api_key_source, base_url, model) without exposing key."""
    ds_cfg = config.get("deepseek")
    if not isinstance(ds_cfg, dict):
        ds_cfg = {}

    env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env_key:
        api_key = env_key
        key_source = "env:DEEPSEEK_API_KEY"
    else:
        cfg_key = str(ds_cfg.get("api_key") or "").strip()
        api_key = cfg_key
        key_source = "config:deepseek.api_key" if cfg_key else "missing"

    base_url = str(ds_cfg.get("base_url") or DEFAULT_BASE_URL).strip() or DEFAULT_BASE_URL
    cfg_model = str(ds_cfg.get("default_model") or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    model = (model_override or cfg_model).strip() or DEFAULT_MODEL
    return api_key, key_source, base_url, model


def read_text_file(path: Path, label: str) -> str:
    """Read a UTF-8 text file with clear error reporting."""
    if not path.exists():
        raise FileNotFoundError(f"{label} not found: {path}")
    if not path.is_file():
        raise ValueError(f"{label} is not a file: {path}")
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise RuntimeError(f"Failed to read {label} {path}: {exc}") from exc


def build_context_block(context_paths: list[Path], max_chars: int) -> tuple[str, list[dict[str, Any]]]:
    """Read and cleanly truncate context files within max_chars budget."""
    if not context_paths:
        return "", []

    sections: list[str] = []
    meta: list[dict[str, Any]] = []
    remaining = max(0, max_chars)

    for path in context_paths:
        raw = read_text_file(path, "Context file")
        original_len = len(raw)
        header = f"### Context File: {path}\n```\n"
        footer = "\n```"
        overhead = len(header) + len(footer) + 2

        if remaining <= overhead:
            meta.append({"path": str(path), "chars": original_len, "included_chars": 0, "truncated": True})
            continue

        budget = remaining - overhead
        if original_len > budget:
            marker = f"\n... [truncated: {original_len - budget} chars omitted]"
            cut = max(0, budget - len(marker))
            snippet = raw[:cut]
            last_nl = snippet.rfind("\n")
            if last_nl > cut // 2:
                snippet = snippet[:last_nl]
            body = snippet + marker
            truncated = True
        else:
            body = raw
            truncated = False

        block = f"{header}{body}{footer}"
        sections.append(block)
        remaining = max(0, remaining - len(block) - 2)
        meta.append(
            {
                "path": str(path),
                "chars": original_len,
                "included_chars": len(body),
                "truncated": truncated,
            }
        )

    if not sections:
        return "", meta
    return "## Attached Context\n\n" + "\n\n".join(sections), meta


def build_user_prompt(
    prompt_text: str | None,
    task_file: Path | None,
    context_files: list[Path],
    max_context_chars: int,
) -> tuple[str, list[dict[str, Any]]]:
    """Assemble the final user prompt from --task-file, --prompt, and --context-files."""
    parts: list[str] = []

    if task_file is not None:
        task_body = read_text_file(task_file, "Task file").strip()
        if not task_body:
            raise ValueError(f"Task file is empty: {task_file}")
        parts.append(task_body)

    if prompt_text is not None:
        cleaned = prompt_text.strip()
        if cleaned:
            parts.append(cleaned)

    if not parts:
        raise ValueError("Provide --prompt <text> and/or a non-empty --task-file <path>.")

    context_block, context_meta = build_context_block(context_files, max_context_chars)
    if context_block:
        parts.append(context_block)

    return "\n\n".join(parts), context_meta


def call_chat_completions(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
    timeout: int,
) -> dict[str, Any]:
    """Call DeepSeek /chat/completions and return parsed JSON response."""
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": max_tokens,
        "stream": False,
    }
    if not model.startswith("deepseek-reasoner"):
        payload["temperature"] = temperature

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_resp = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        if len(err_body) > 1000:
            err_body = err_body[:1000] + "... [truncated]"
        detail = redact_secrets(err_body.strip(), api_key)
        raise RuntimeError(
            f"DeepSeek API HTTP {exc.code} ({exc.reason})" + (f": {detail}" if detail else "")
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"DeepSeek API network error: {redact_secrets(str(exc.reason), api_key)}"
        ) from exc
    except (TimeoutError, OSError) as exc:
        raise RuntimeError(
            f"DeepSeek API request failed: {redact_secrets(str(exc), api_key)}"
        ) from exc

    try:
        data = json.loads(raw_resp)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON returned by DeepSeek API: {exc}") from exc

    if not isinstance(data, dict):
        raise RuntimeError("Unexpected non-object JSON returned by DeepSeek API.")
    return data


def extract_choice(data: dict[str, Any]) -> tuple[str, str | None]:
    """Extract assistant content and optional reasoning_content."""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise RuntimeError("DeepSeek API response missing 'choices'.")
    first = choices[0]
    if not isinstance(first, dict):
        raise RuntimeError("DeepSeek API response choice[0] is not an object.")
    message = first.get("message")
    if not isinstance(message, dict):
        raise RuntimeError("DeepSeek API response missing 'message'.")
    content = message.get("content")
    reasoning_content = message.get("reasoning_content")
    content_str = "" if content is None else str(content)
    reasoning_str = None if reasoning_content is None else str(reasoning_content)
    return content_str, reasoning_str


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="v0.3 DeepSeek Direct API Worker (pure Python stdlib)"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to company_config.local.json (default: 08_机房/配置/company_config.local.json)",
    )
    parser.add_argument("--prompt", default=None, help="Direct user prompt text")
    parser.add_argument("--task-file", type=Path, default=None, help="Markdown/text task file path")
    parser.add_argument(
        "--context-files",
        type=Path,
        nargs="+",
        default=[],
        help="Optional context file paths to attach",
    )
    parser.add_argument(
        "--max-context-chars",
        type=int,
        default=DEFAULT_MAX_CONTEXT_CHARS,
        help=f"Maximum total characters for attached context files (default: {DEFAULT_MAX_CONTEXT_CHARS})",
    )
    parser.add_argument(
        "--system",
        default=DEFAULT_SYSTEM_PROMPT,
        help="Optional system prompt",
    )
    parser.add_argument(
        "--model",
        default=None,
        help=f"Model name, e.g. deepseek-chat or deepseek-reasoner (default from config or {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional file path to write the assistant response (UTF-8)",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=DEFAULT_TEMPERATURE,
        help=f"Sampling temperature (default: {DEFAULT_TEMPERATURE}; ignored for deepseek-reasoner)",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help=f"Maximum completion tokens (default: {DEFAULT_MAX_TOKENS})",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help=f"HTTP request timeout in seconds (default: {DEFAULT_TIMEOUT})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass hands.deepseek_api.enabled == False gate",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output structured JSON {ok, model, content, reasoning_content, usage, elapsed_sec, out_path}",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate config, gate, and inputs without making a network request",
    )
    return parser


def emit_error(
    message: str,
    *,
    as_json: bool,
    model: str | None = None,
    out_path: Path | None = None,
    elapsed_sec: float = 0.0,
    api_key: str = "",
) -> None:
    safe_msg = redact_secrets(message, api_key)
    print(f"ERROR: {safe_msg}", file=sys.stderr)
    if as_json:
        payload = {
            "ok": False,
            "model": model,
            "content": None,
            "reasoning_content": None,
            "usage": None,
            "elapsed_sec": round(elapsed_sec, 3),
            "out_path": str(out_path) if out_path else None,
            "error": safe_msg,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def main() -> int:
    configure_stdio()
    started = time.monotonic()
    parser = build_parser()
    args = parser.parse_args()

    explicit_config = args.config is not None
    config_path = args.config if explicit_config else default_config_path()

    if args.max_tokens <= 0:
        emit_error("--max-tokens must be > 0.", as_json=args.json, model=args.model, out_path=args.out)
        return EXIT_INVALID_ARGS
    if args.timeout <= 0:
        emit_error("--timeout must be > 0.", as_json=args.json, model=args.model, out_path=args.out)
        return EXIT_INVALID_ARGS
    if args.max_context_chars < 0:
        emit_error(
            "--max-context-chars must be >= 0.",
            as_json=args.json,
            model=args.model,
            out_path=args.out,
        )
        return EXIT_INVALID_ARGS

    try:
        config = load_config(config_path, explicit=explicit_config)
    except Exception as exc:
        emit_error(str(exc), as_json=args.json, model=args.model, out_path=args.out)
        return EXIT_ERROR

    api_key, key_source, base_url, model = resolve_deepseek_settings(config, args.model)

    if not args.force and not is_hand_enabled(config):
        emit_error(
            "hands.deepseek_api is disabled in config. Enable it via hand_switch.py or pass --force.",
            as_json=args.json,
            model=model,
            out_path=args.out,
            elapsed_sec=time.monotonic() - started,
            api_key=api_key,
        )
        return EXIT_HAND_DISABLED

    if not api_key:
        emit_error(
            "DeepSeek API key is missing. Set DEEPSEEK_API_KEY or deepseek.api_key in config.",
            as_json=args.json,
            model=model,
            out_path=args.out,
            elapsed_sec=time.monotonic() - started,
        )
        return EXIT_ERROR

    try:
        user_prompt, context_meta = build_user_prompt(
            prompt_text=args.prompt,
            task_file=args.task_file,
            context_files=args.context_files,
            max_context_chars=args.max_context_chars,
        )
    except Exception as exc:
        emit_error(
            str(exc),
            as_json=args.json,
            model=model,
            out_path=args.out,
            elapsed_sec=time.monotonic() - started,
            api_key=api_key,
        )
        return EXIT_INVALID_ARGS

    endpoint = f"{base_url.rstrip('/')}/chat/completions"

    if args.dry_run:
        elapsed = round(time.monotonic() - started, 3)
        if args.json:
            result = {
                "ok": True,
                "dry_run": True,
                "model": model,
                "content": "",
                "reasoning_content": None,
                "usage": None,
                "elapsed_sec": elapsed,
                "out_path": str(args.out) if args.out else None,
                "endpoint": endpoint,
                "api_key_source": key_source,
                "temperature_sent": None if model.startswith("deepseek-reasoner") else args.temperature,
                "max_tokens": args.max_tokens,
                "prompt_chars": len(user_prompt),
                "context_files": context_meta,
            }
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(
                f"DRY-RUN OK | endpoint={endpoint} | model={model} | "
                f"key_source={key_source} | prompt_chars={len(user_prompt)} | "
                f"context_files={len(context_meta)}"
            )
        return EXIT_OK

    try:
        resp_data = call_chat_completions(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=args.system,
            user_prompt=user_prompt,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            timeout=args.timeout,
        )
        content, reasoning_content = extract_choice(resp_data)
    except Exception as exc:
        emit_error(
            str(exc),
            as_json=args.json,
            model=model,
            out_path=args.out,
            elapsed_sec=time.monotonic() - started,
            api_key=api_key,
        )
        return EXIT_ERROR

    out_path_str: str | None = None
    if args.out is not None:
        try:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(content, encoding="utf-8")
            out_path_str = str(args.out)
        except OSError as exc:
            emit_error(
                f"Failed to write output file {args.out}: {exc}",
                as_json=args.json,
                model=model,
                out_path=args.out,
                elapsed_sec=time.monotonic() - started,
                api_key=api_key,
            )
            return EXIT_ERROR

    elapsed = round(time.monotonic() - started, 3)
    usage = resp_data.get("usage")
    resolved_model = str(resp_data.get("model") or model)

    if args.json:
        result = {
            "ok": True,
            "model": resolved_model,
            "content": content,
            "reasoning_content": reasoning_content,
            "usage": usage if isinstance(usage, dict) else None,
            "elapsed_sec": elapsed,
            "out_path": out_path_str,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(content)

    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
