#!/usr/bin/env python3
"""
v0.3 Feishu Custom Bot Interactive Card Notifier (zero external dependencies).

Supports optional HMAC-SHA256 signing when feishu_secret is configured.
Events: accepted, approval, delivered, digest.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import paths_util

DEFAULT_CONFIG_PATH = paths_util.LOCAL_CONFIG_PATH

EVENT_META: dict[str, tuple[str, str]] = {
    "accepted": ("接单回执", "blue"),
    "approval": ("L2/L3 卡点审批", "orange"),
    "stale": ("任务超时提醒", "yellow"),
    "delivered": ("交付验收", "green"),
    "digest": ("每日汇总", "indigo"),
}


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


def compute_sign(timestamp: str, secret: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}".encode("utf-8")
    digest = hmac.new(string_to_sign, digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def build_payload(args: argparse.Namespace, secret: str) -> dict[str, Any]:
    label, template = EVENT_META[args.event]
    if args.event == "approval" and args.risk == "L3":
        template = "red"

    ts_human = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    header_title = f"[{label}] {args.task_id}" if args.task_id else f"[{label}] 智能体公司 v0.3"

    body_lines: list[str] = []
    if args.title:
        body_lines.append(f"**任务**：{args.title}")
    if args.task_id:
        body_lines.append(f"**编号**：`{args.task_id}`")
    if args.risk:
        body_lines.append(f"**风险等级**：`{args.risk}`")
    if args.status:
        body_lines.append(f"**当前状态**：`{args.status}`")
    if args.owner:
        body_lines.append(f"**负责人**：{args.owner}")
    if args.hand:
        body_lines.append(f"**执行手**：{args.hand}")
    if args.summary:
        body_lines.append("")
        body_lines.append(args.summary)

    if args.event == "approval":
        body_lines.append("")
        body_lines.append("> 请在「智能体公司指挥群」回复 `确认放行` 或 `取消` 后继续执行。")

    card: dict[str, Any] = {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": header_title},
            "template": template,
        },
        "elements": [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": "\n".join(body_lines) if body_lines else "（无正文内容）",
                },
            },
            {"tag": "hr"},
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": f"智能体公司 v0.3 · {ts_human} · Claude 自动消耗=OFF",
                    }
                ],
            },
        ],
    }

    payload: dict[str, Any] = {
        "msg_type": "interactive",
        "card": card,
    }

    if secret:
        timestamp = str(int(time.time()))
        payload["timestamp"] = timestamp
        payload["sign"] = compute_sign(timestamp, secret)

    return payload


def _clean_summary_for_dm(summary: str, max_lines: int = 3) -> str:
    if not summary:
        return ""
    out: list[str] = []
    for raw in summary.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(("执行手：", "回执文件：", "最后更新：", "（本任务仅提醒", "⚠️ 任务超时未回执")):
            continue
        out.append(line.lstrip("- ").strip()[:160])
        if len(out) >= max_lines:
            break
    return "\n".join(out)


def build_plain_dm(args: argparse.Namespace) -> str:
    """Build concise, human-friendly plain Chinese DM text (no jargon/IDs)."""
    title = (args.title or "").strip() or (args.task_id or "当前任务")
    summary = _clean_summary_for_dm(args.summary or "", max_lines=3)
    if args.event == "delivered":
        return f"✅ 搞定了：{title}\n{summary}" if summary else f"✅ 搞定了：{title}"
    if args.event == "stale":
        return f"⏸️ 有个活停住了：{title}\n很久没动静了（已自动静默，不再重复提醒）。需要继续或取消直接跟我说就行。"
    if args.event == "approval":
        base = f"✋ 需要你拍板：{title}"
        if summary:
            base += f"\n{summary}"
        return base + "\n直接回复「同意」或「取消」就行。"
    if args.event == "digest":
        raw_sum = (args.summary or "").strip()
        return f"📰 今日简报\n{raw_sum}" if raw_sum else f"📰 {title}"
    return f"📌 {title}\n{summary}" if summary else f"📌 {title}"


def resolve_lark_cli() -> str:
    env = os.environ.get("LARK_CLI", "").strip()
    if env and Path(env).exists():
        return env
    found = shutil.which("lark-cli")
    if found:
        return found
    candidates: list[Path] = []
    for root in (Path.home() / ".trae-cn" / "plugins", Path.home() / ".trae" / "plugins"):
        if root.exists():
            candidates.extend(root.glob("*/lark/*/bin/lark-cli.exe"))
    if candidates:
        return str(sorted(candidates)[-1])
    return "lark-cli"


def send_dm(chat_id: str, text: str, timeout: int = 30) -> tuple[bool, str]:
    cmd = [
        resolve_lark_cli(),
        "im",
        "+messages-send",
        "--chat-id",
        chat_id,
        "--as",
        "bot",
        "--text",
        text,
        "--format",
        "json",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip()[:200]
    try:
        data = json.loads(res.stdout)
        if data.get("ok"):
            return True, "sent"
        return False, json.dumps(data.get("error", data), ensure_ascii=False)[:200]
    except json.JSONDecodeError:
        return True, "sent"


def send_webhook(webhook_url: str, payload: dict[str, Any], timeout: int = 10) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {"status": resp.status}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="v0.3 Feishu Interactive Card Notifier")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="Config JSON path")
    parser.add_argument("--event", choices=tuple(EVENT_META.keys()), required=True, help="Card event type")
    parser.add_argument("--task-id", default="", help="Task ID")
    parser.add_argument("--title", default="", help="Task title")
    parser.add_argument("--risk", default="L1", help="Risk level (L1/L2/L3)")
    parser.add_argument("--status", default="", help="Task status")
    parser.add_argument("--owner", default="Gemini4Neon", help="Owner")
    parser.add_argument("--hand", default="H5-Gemini4Neon", help="Hand")
    parser.add_argument("--summary", default="", help="Markdown summary body")
    parser.add_argument("--webhook", default=None, help="Webhook URL override")
    parser.add_argument("--secret", default=None, help="Signing secret override")
    parser.add_argument("--dry-run", action="store_true", help="Print payload without sending HTTP")
    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()

    cfg = load_config(args.config)
    webhook = args.webhook if args.webhook is not None else str(cfg.get("feishu_webhook_url", "")).strip()
    secret = args.secret if args.secret is not None else str(cfg.get("feishu_secret", "")).strip()

    payload = build_payload(args, secret)

    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    muted_events = cfg.get("feishu_muted_events") or []
    if args.webhook is None and isinstance(muted_events, list) and args.event in muted_events:
        print(f"MUTED event={args.event} task_id={args.task_id or '-'}")
        return 0

    notify_mode = str(cfg.get("feishu_notify_mode") or "webhook").strip().lower()
    dm_chat_id = str(cfg.get("feishu_dm_chat_id") or "").strip()
    if args.webhook is None and notify_mode == "dm":
        if not dm_chat_id:
            print("ERROR: feishu_dm_chat_id is empty for dm mode.", file=sys.stderr)
            return 2
        dm_text = build_plain_dm(args)
        ok, detail = send_dm(dm_chat_id, dm_text)
        if not ok:
            print(f"ERROR: Feishu DM failed: {detail}", file=sys.stderr)
            return 1
        print(f"SENT_DM event={args.event} task_id={args.task_id or '-'}")
        return 0

    if not webhook:
        print(
            "ERROR: feishu_webhook_url is empty. Configure company_config.local.json or use --dry-run.",
            file=sys.stderr,
        )
        return 2

    try:
        result = send_webhook(webhook, payload)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"ERROR: Feishu HTTP {exc.code}: {detail}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"ERROR: Feishu network error: {exc.reason}", file=sys.stderr)
        return 1

    code = result.get("code", result.get("StatusCode", 0))
    if code not in (0, None):
        print(f"ERROR: Feishu API returned error: {json.dumps(result, ensure_ascii=False)}", file=sys.stderr)
        return 1

    print(f"SENT event={args.event} task_id={args.task_id or '-'} response={json.dumps(result, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
