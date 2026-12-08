#!/usr/bin/env python3
"""
v0.3 Personal Agent Company Hand Feature-Flag Switch & Dispatcher (zero external dependencies).

Manages the "hands" registry in company_config.local.json (or template),
renders D:\\智能体公司\\03_手\\当前手开关状态看板.md, gates dispatch, and
optionally writes exchange-zone task packages and updates task_ledger.py.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

TOOL_DIR = Path(r"D:\智能体公司\08_机房\工具\v0.3")
DEFAULT_LOCAL_CONFIG = Path(r"D:\智能体公司\08_机房\配置\company_config.local.json")
DEFAULT_TEMPLATE_CONFIG = Path(r"D:\智能体公司\08_机房\配置\company_config.template.json")
DEFAULT_BOARD_PATH = Path(r"D:\智能体公司\03_手\当前手开关状态看板.md")
DEFAULT_LEDGER_PATH = Path(r"D:\智能体公司\_同步\tasks_v03.json")
TASK_LEDGER_SCRIPT = TOOL_DIR / "task_ledger.py"


def configure_stdio() -> None:
    """Ensure UTF-8 stdout/stderr on Windows PowerShell 5.1."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def now_iso() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def resolve_default_config() -> Path:
    if DEFAULT_LOCAL_CONFIG.exists():
        return DEFAULT_LOCAL_CONFIG
    return DEFAULT_TEMPLATE_CONFIG


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid config JSON object in {path}")
    hands = data.get("hands")
    if not isinstance(hands, dict):
        raise ValueError(f"Missing 'hands' registry in {path}")
    return data


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 without BOM using a temp file in the target directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def save_config_atomic(path: Path, data: dict[str, Any]) -> None:
    serialized = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(path, serialized)


def escape_md(value: Any) -> str:
    text = str(value if value is not None else "")
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def hand_location_text(meta: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("exchange_dir", "path", "endpoint", "exe"):
        val = meta.get(key)
        if val:
            parts.append(f"{key}: `{val}`")
    return " / ".join(parts) if parts else "-"


def render_board(config: dict[str, Any], config_path: Path, board_path: Path) -> None:
    hands: dict[str, dict[str, Any]] = config.get("hands", {})
    total = len(hands)
    enabled_ids = [hid for hid, m in hands.items() if m.get("enabled")]
    disabled_ids = [hid for hid, m in hands.items() if not m.get("enabled")]
    ts = now_iso()

    lines: list[str] = [
        "# v0.3 当前手开关状态看板（自动渲染，请勿手工修改）",
        "",
        f"> 配置文件：`{config_path}`  ",
        f"> 最近渲染：`{ts}`  ",
        f"> 总计：`{total}` ｜ ✅ 已开启：`{len(enabled_ids)}` ｜ ⏸️ 已关闭：`{len(disabled_ids)}` ｜ `claude_auto_enabled`: `{str(bool(config.get('claude_auto_enabled', False))).lower()}`",
        "",
        "---",
        "",
        "## 一、全部执行手开关状态",
        "",
        "| Hand ID | 状态 | 名称 | 生态定位 | 职责摘要 | 路径 / 交换区 |",
        "|---|---|---|---|---|---|",
    ]

    for hid, meta in hands.items():
        enabled = bool(meta.get("enabled"))
        locked = bool(meta.get("locked"))
        state_str = "✅ 开启" if enabled else "⏸️ 关闭"
        if locked:
            state_str += " (🔒锁定)"
        lines.append(
            "| `{hid}` | {state} | {label} | {eco} | {role} | {loc} |".format(
                hid=escape_md(hid),
                state=escape_md(state_str),
                label=escape_md(meta.get("label", hid)),
                eco=escape_md(meta.get("ecosystem", "-")),
                role=escape_md(meta.get("role", "-")),
                loc=hand_location_text(meta),
            )
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 二、一键切换命令（复制即用）",
            "",
            "```powershell",
            "# 查看当前全部手状态",
            r"py D:\智能体公司\08_机房\工具\v0.3\hand_switch.py status",
            r"powershell -ExecutionPolicy Bypass -File D:\智能体公司\08_机房\工具\v0.3\切换手开关.ps1",
            "",
        ]
    )

    for hid, meta in hands.items():
        if meta.get("locked"):
            lines.append(f"# {hid}: 主大脑常驻锁定（不可关闭）")
            continue
        if meta.get("enabled"):
            lines.append(
                rf"py D:\智能体公司\08_机房\工具\v0.3\hand_switch.py disable {hid}   # 关闭 {meta.get('label', hid)}"
            )
            lines.append(
                rf"powershell -ExecutionPolicy Bypass -File D:\智能体公司\08_机房\工具\v0.3\切换手开关.ps1 -Off {hid}"
            )
        else:
            lines.append(
                rf"py D:\智能体公司\08_机房\工具\v0.3\hand_switch.py enable {hid}    # 开启 {meta.get('label', hid)}"
            )
            lines.append(
                rf"powershell -ExecutionPolicy Bypass -File D:\智能体公司\08_机房\工具\v0.3\切换手开关.ps1 -On {hid}"
            )

    lines.append("```")
    lines.append("")
    atomic_write_text(board_path, "\n".join(lines))


def build_status_payload(config: dict[str, Any], config_path: Path, board_path: Path) -> dict[str, Any]:
    hands: dict[str, dict[str, Any]] = config.get("hands", {})
    return {
        "config_path": str(config_path),
        "board_path": str(board_path),
        "claude_auto_enabled": bool(config.get("claude_auto_enabled", False)),
        "active_hands": [hid for hid, m in hands.items() if m.get("enabled")],
        "disabled_hands": [hid for hid, m in hands.items() if not m.get("enabled")],
        "hands": hands,
    }


def print_status_table(config: dict[str, Any], config_path: Path, board_path: Path) -> None:
    hands: dict[str, dict[str, Any]] = config.get("hands", {})
    active = sum(1 for m in hands.values() if m.get("enabled"))
    print(f"=== 智能体公司 v0.3 手开关状态 ({active}/{len(hands)} 在岗) ===")
    print(f"Config: {config_path}")
    print(f"Board : {board_path}")
    for hid, meta in hands.items():
        flag = "ON " if meta.get("enabled") else "OFF"
        lock = " [LOCKED]" if meta.get("locked") else ""
        print(f"  [{flag}]{lock:<9} {hid:<18} | {meta.get('label', hid)} ({meta.get('ecosystem', '-')})")


def cmd_status(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    render_board(config, args.config, args.board_out)
    if args.json:
        print(json.dumps(build_status_payload(config, args.config, args.board_out), ensure_ascii=False, indent=2))
    else:
        print_status_table(config, args.config, args.board_out)
    return 0


def cmd_switch(args: argparse.Namespace, mode: str) -> int:
    config = load_config(args.config)
    hands: dict[str, dict[str, Any]] = config.get("hands", {})
    hand_id = args.hand_id

    if hand_id not in hands:
        print(f"ERROR: unknown hand_id '{hand_id}'. Valid IDs: {', '.join(hands.keys())}", file=sys.stderr)
        return 2

    entry = hands[hand_id]
    current = bool(entry.get("enabled", False))
    if mode == "enable":
        target = True
    elif mode == "disable":
        target = False
    else:
        target = not current

    if entry.get("locked") and not target:
        print(f"ERROR: hand '{hand_id}' is locked=true and cannot be disabled.", file=sys.stderr)
        return 2

    entry["enabled"] = target
    if hand_id == "claude_auto":
        config["claude_auto_enabled"] = target

    save_config_atomic(args.config, config)
    render_board(config, args.config, args.board_out)

    if args.json:
        payload = {
            "action": mode,
            "hand_id": hand_id,
            "previous": current,
            "enabled": target,
            "claude_auto_enabled": bool(config.get("claude_auto_enabled", False)),
            "board_path": str(args.board_out),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        state_word = "ON" if target else "OFF"
        print(f"[OK] {hand_id}: {'ON' if current else 'OFF'} -> {state_word}")
        print_status_table(config, args.config, args.board_out)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    hands: dict[str, dict[str, Any]] = config.get("hands", {})
    hand_id = args.hand_id
    if hand_id not in hands:
        print(f"ERROR: unknown hand_id '{hand_id}'. Valid IDs: {', '.join(hands.keys())}", file=sys.stderr)
        return 2
    enabled = bool(hands[hand_id].get("enabled", False))
    if args.json:
        print(json.dumps({"hand_id": hand_id, "enabled": enabled, "locked": bool(hands[hand_id].get("locked", False))}, ensure_ascii=False))
    else:
        print(f"{hand_id}: {'ENABLED' if enabled else 'DISABLED'}")
    return 0 if enabled else 3


def is_process_running(exe_path: str) -> bool:
    exe_name = Path(exe_path).name
    if not exe_name:
        return False
    res = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/NH", "/FO", "CSV"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        return False
    return f'"{exe_name.lower()}"' in res.stdout.lower()


def launch_exe_detached(exe_path: str) -> bool:
    p = Path(exe_path)
    if not p.exists() or not p.is_file():
        return False
    if is_process_running(exe_path):
        return False
    detached_flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(
        [str(p)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=detached_flags,
        close_fds=True,
    )
    return True


def task_exists_in_ledger(ledger_path: Path, task_id: str) -> bool:
    if not task_id or not ledger_path.exists():
        return False
    try:
        data = json.loads(ledger_path.read_text(encoding="utf-8"))
        return any(str(t.get("id")) == task_id for t in data.get("tasks", []))
    except Exception:
        return False


def cmd_dispatch(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    hands: dict[str, dict[str, Any]] = config.get("hands", {})
    hand_id = args.hand

    if hand_id not in hands:
        print(f"ERROR: unknown hand '{hand_id}'. Valid IDs: {', '.join(hands.keys())}", file=sys.stderr)
        return 2

    entry = hands[hand_id]
    active_alternatives = [hid for hid, m in hands.items() if m.get("enabled") and hid != hand_id]

    if not entry.get("enabled", False):
        msg = (
            f"REJECTED: hand '{hand_id}' ({entry.get('label', hand_id)}) is currently DISABLED. "
            f"Active alternatives: {', '.join(active_alternatives) if active_alternatives else '(none)'}"
        )
        if args.json:
            print(
                json.dumps(
                    {
                        "dispatched": False,
                        "reason": "hand_disabled",
                        "hand": hand_id,
                        "active_alternatives": active_alternatives,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(msg, file=sys.stderr)
        return 3

    if not args.dry_run and (not args.task_id.strip() or not args.title.strip()):
        print("ERROR: --task-id and --title are required when --dry-run is not set.", file=sys.stderr)
        return 2

    task_id = args.task_id.strip() or "DRYRUN-TASK"
    title = args.title.strip() or "(dry-run)"
    instructions = args.instructions.strip()

    exchange_dir_raw = entry.get("exchange_dir")
    pkg_path: Path | None = None
    if exchange_dir_raw:
        pkg_path = Path(exchange_dir_raw) / f"PKG-{task_id}_to_{hand_id}.md"

    ledger_exists = task_exists_in_ledger(args.ledger, task_id)
    exe_path = str(entry.get("exe", "") or "")
    would_launch = bool(args.launch and exe_path and Path(exe_path).exists() and not is_process_running(exe_path))

    if args.dry_run:
        plan = {
            "dry_run": True,
            "dispatched": True,
            "hand": hand_id,
            "task_id": task_id,
            "title": title,
            "package_path": str(pkg_path) if pkg_path else None,
            "ledger_update": ledger_exists,
            "launch_requested": bool(args.launch),
            "exe": exe_path or None,
            "would_launch_process": would_launch,
        }
        if args.json:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            print(
                f"[DRY-RUN] Ready to dispatch {task_id} -> {hand_id} | "
                f"pkg={pkg_path or '(none)'} | ledger_update={ledger_exists} | launch={would_launch}"
            )
        return 0

    if pkg_path is not None:
        pkg_content = "\n".join(
            [
                f"# 任务派单包：{task_id} -> {hand_id}",
                "",
                f"- **任务编号**：`{task_id}`",
                f"- **目标执行手**：`{hand_id}`（{entry.get('label', hand_id)}）",
                f"- **所属生态**：{entry.get('ecosystem', '-')}",
                f"- **任务标题**：{title}",
                f"- **派单时间**：{now_iso()}",
                "",
                "## 执行指令",
                "",
                instructions if instructions else "（无附加指令）",
                "",
            ]
        )
        atomic_write_text(pkg_path, pkg_content)

    ledger_updated = False
    if ledger_exists and TASK_LEDGER_SCRIPT.exists():
        res = subprocess.run(
            [
                sys.executable,
                str(TASK_LEDGER_SCRIPT),
                "--ledger",
                str(args.ledger),
                "--config",
                str(args.config),
                "update",
                "--id",
                task_id,
                "--hand",
                hand_id,
                "--note",
                f"hand_switch dispatch -> {hand_id}",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode != 0:
            print(f"ERROR: task_ledger.py update failed: {res.stderr.strip() or res.stdout.strip()}", file=sys.stderr)
            return res.returncode
        ledger_updated = True

    launched = False
    if args.launch and exe_path:
        launched = launch_exe_detached(exe_path)

    result = {
        "dry_run": False,
        "dispatched": True,
        "hand": hand_id,
        "task_id": task_id,
        "title": title,
        "package_path": str(pkg_path) if pkg_path else None,
        "ledger_updated": ledger_updated,
        "launched": launched,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"[OK] Dispatched {task_id} -> {hand_id} | "
            f"pkg={pkg_path or '(none)'} | ledger_updated={ledger_updated} | launched={launched}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    # Shared parent allows --config and --board-out either before or after the subcommand.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--config", type=Path, default=argparse.SUPPRESS, help="Path to company config JSON")
    shared.add_argument("--board-out", type=Path, default=argparse.SUPPRESS, help="Path to render status board markdown")

    parser = argparse.ArgumentParser(description="v0.3 Hand Feature-Flag Switch & Dispatcher CLI")
    parser.add_argument("--config", type=Path, default=resolve_default_config(), help="Path to company config JSON")
    parser.add_argument("--board-out", type=Path, default=DEFAULT_BOARD_PATH, help="Path to render status board markdown")

    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", parents=[shared], help="Show hand status table and render status board")
    p_status.add_argument("--json", action="store_true", help="Output JSON")
    p_status.set_defaults(func=cmd_status)

    p_enable = sub.add_parser("enable", parents=[shared], help="Enable a hand")
    p_enable.add_argument("hand_id", help="Hand identifier")
    p_enable.add_argument("--json", action="store_true", help="Output JSON")
    p_enable.set_defaults(func=lambda a: cmd_switch(a, "enable"))

    p_disable = sub.add_parser("disable", parents=[shared], help="Disable a hand")
    p_disable.add_argument("hand_id", help="Hand identifier")
    p_disable.add_argument("--json", action="store_true", help="Output JSON")
    p_disable.set_defaults(func=lambda a: cmd_switch(a, "disable"))

    p_toggle = sub.add_parser("toggle", parents=[shared], help="Toggle a hand")
    p_toggle.add_argument("hand_id", help="Hand identifier")
    p_toggle.add_argument("--json", action="store_true", help="Output JSON")
    p_toggle.set_defaults(func=lambda a: cmd_switch(a, "toggle"))

    p_check = sub.add_parser("check", parents=[shared], help="Check if a hand is enabled (0=on, 3=off, 2=unknown)")
    p_check.add_argument("hand_id", help="Hand identifier")
    p_check.add_argument("--json", action="store_true", help="Output JSON")
    p_check.set_defaults(func=cmd_check)

    p_dispatch = sub.add_parser("dispatch", parents=[shared], help="Gate and dispatch task package to an enabled hand")
    p_dispatch.add_argument("--hand", required=True, help="Target hand_id")
    p_dispatch.add_argument("--task-id", default="", help="Task ID (e.g. TASK-20261208-01)")
    p_dispatch.add_argument("--title", default="", help="Task title")
    p_dispatch.add_argument("--instructions", default="", help="Execution instructions")
    p_dispatch.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER_PATH, help="Task ledger JSON path")
    p_dispatch.add_argument("--launch", action="store_true", help="Start hand exe if configured and not running")
    p_dispatch.add_argument("--dry-run", action="store_true", help="Validate and preview without writing or launching")
    p_dispatch.add_argument("--json", action="store_true", help="Output JSON")
    p_dispatch.set_defaults(func=cmd_dispatch)

    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
