#!/usr/bin/env python3
"""
v0.3 Local Ollama Pre-Compressor (zero external dependencies).

Uses local Ollama (default qwen2.5:3b at http://127.0.0.1:11434) to compress
long logs, documents, or transcripts into concise Chinese bullet points before
feeding them into cloud models.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path(r"D:\智能体公司\08_机房\配置\company_config.local.json")
DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:3b"


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def fetch_tags(endpoint: str, timeout: int = 3) -> list[str]:
    url = endpoint.rstrip("/") + "/api/tags"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    models = data.get("models", [])
    return [str(m.get("name", "")) for m in models if isinstance(m, dict)]


def generate_summary(
    endpoint: str,
    model: str,
    text: str,
    max_chars: int,
    timeout: int = 120,
) -> str:
    url = endpoint.rstrip("/") + "/api/generate"
    prompt = (
        f"你是一名工程信息预压缩助手。请将以下内容压缩为简洁的中文要点列表（使用 `- ` 开头），"
        f"保留关键事实、文件路径、错误码、结论与待办，去除冗余废话，总字数严格控制在 {max_chars} 字以内：\n\n"
        f"{text}"
    )
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.2},
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return str(data.get("response", "")).strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="v0.3 Local Ollama Pre-Compressor")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="Config JSON path")
    parser.add_argument("--endpoint", default=None, help="Ollama endpoint override")
    parser.add_argument("--model", default=None, help="Ollama model override")
    parser.add_argument("--input", type=Path, default=None, help="Input text file (default: stdin)")
    parser.add_argument("--max-chars", type=int, default=800, help="Target max characters for summary")
    parser.add_argument("--check", action="store_true", help="Health check Ollama service and model availability")
    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()

    cfg = load_config(args.config)
    endpoint = (args.endpoint or cfg.get("ollama_endpoint") or DEFAULT_ENDPOINT).strip()
    model = (args.model or cfg.get("ollama_model") or DEFAULT_MODEL).strip()

    try:
        available = fetch_tags(endpoint, timeout=3)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"OLLAMA_UNREACHABLE: {endpoint} ({exc})", file=sys.stderr)
        return 2

    model_ready = any(m == model or m.startswith(model + ":") for m in available)

    if args.check:
        status = {
            "ok": model_ready,
            "endpoint": endpoint,
            "configured_model": model,
            "model_installed": model_ready,
            "available_models": available,
        }
        print(json.dumps(status, ensure_ascii=False, indent=2))
        return 0 if model_ready else 3

    if not model_ready:
        print(
            f"ERROR: configured model '{model}' not installed in Ollama. Available: {available}",
            file=sys.stderr,
        )
        return 3

    if args.input:
        if not args.input.exists():
            print(f"ERROR: input file not found: {args.input}", file=sys.stderr)
            return 1
        source_text = args.input.read_text(encoding="utf-8", errors="replace")
    else:
        source_text = sys.stdin.read()

    source_text = source_text.strip()
    if not source_text:
        print("ERROR: empty input text.", file=sys.stderr)
        return 1

    # Cap raw input at 24000 chars so 3b local model stays fast and within context window
    if len(source_text) > 24000:
        source_text = source_text[:24000] + "\n...[内容已截断]"

    try:
        summary = generate_summary(endpoint, model, source_text, max_chars=args.max_chars)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"ERROR: Ollama generation failed: {exc}", file=sys.stderr)
        return 1

    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
