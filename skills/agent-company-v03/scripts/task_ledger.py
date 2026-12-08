#!/usr/bin/env python3
"""
v0.3 Personal Agent Company Task Ledger (zero external dependencies).

Single source of truth: <company root>/_同步/tasks_v03.json
Auto-rendered dashboard: <company root>/04_工作面/v0.3_任务总看板.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

import paths_util

DEFAULT_LEDGER_PATH = paths_util.LEDGER_PATH


def resolve_company_path(raw_path: str | None) -> Path:
    """Resolve a config path value (relative -> company home, absolute kept)."""
    return paths_util.resolve_company_path(raw_path)


DEFAULT_BOARD_PATH = paths_util.TASK_BOARD_PATH
DEFAULT_LOCAL_CONFIG = paths_util.LOCAL_CONFIG_PATH
DEFAULT_TEMPLATE_CONFIG = paths_util.TEMPLATE_CONFIG_PATH

VALID_RISKS = ("L1", "L2", "L3")
VALID_STATUSES = (
    "queued",
    "pending_approval",
    "in_progress",
    "review",
    "delivered",
    "blocked",
    "cancelled",
)

STATUS_LABELS = {
    "queued": "待执行",
    "pending_approval": "待人工审批",
    "in_progress": "执行中",
    "review": "待验收",
    "delivered": "已交付",
    "blocked": "阻塞/待接管",
    "cancelled": "已取消",
}


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def now_iso() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def today_compact() -> str:
    return dt.datetime.now().strftime("%Y%m%d")


def today_iso() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d")


def empty_ledger() -> dict[str, Any]:
    return {
        "schema_version": "0.3",
        "updated_at": now_iso(),
        "tasks": [],
    }


def load_ledger(path: Path) -> dict[str, Any]:
    if not path.exists():
        return empty_ledger()
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return empty_ledger()
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise ValueError(f"Invalid ledger format in {path}")
    return data


def resolve_config_path(config_path: Path | None = None) -> Path | None:
    if config_path is not None:
        return config_path
    if DEFAULT_LOCAL_CONFIG.exists():
        return DEFAULT_LOCAL_CONFIG
    if DEFAULT_TEMPLATE_CONFIG.exists():
        return DEFAULT_TEMPLATE_CONFIG
    return None


def load_hands_registry(config_path: Path | None = None) -> dict[str, dict[str, Any]]:
    return load_company_config(config_path).get("hands") or {}


def load_company_config(config_path: Path | None = None) -> dict[str, Any]:
    resolved = resolve_config_path(config_path)
    if resolved is None or not resolved.exists():
        return {}
    try:
        data = json.loads(resolved.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def format_brain_summary_line(config: dict[str, Any]) -> str:
    brains = config.get("brains") if isinstance(config.get("brains"), dict) else {}
    channels = config.get("channels") if isinstance(config.get("channels"), dict) else {}
    if not brains and not channels:
        return "> 主脑模式：_未加载 brains 配置_"
    active_brains = [bid for bid, m in brains.items() if m.get("enabled")]
    configured_mode = str(config.get("brain_mode", "auto") or "auto")
    if configured_mode in ("single", "dual_review", "council"):
        mode = configured_mode
    elif len(active_brains) <= 1:
        mode = "single"
    elif len(active_brains) == 2:
        mode = "dual_review"
    else:
        mode = "council"
    primary = next((bid for bid in active_brains if brains[bid].get("primary")), None)
    if primary is None and active_brains:
        primary = active_brains[0]
    active_channels = [cid for cid, m in channels.items() if m.get("enabled")]
    return (
        f"> 主脑模式：`{mode}`｜当前主脑：`{primary or '无'}`｜"
        f"启用大脑：{', '.join(f'`{b}`' for b in active_brains) if active_brains else '无'}｜"
        f"已启渠道：{', '.join(f'`{c}`' for c in active_channels) if active_channels else '无'}"
    )


def format_hands_summary_line(hands: dict[str, dict[str, Any]]) -> str:
    if not hands:
        return "> 活跃手开关：_未加载 hands 配置_"
    enabled_ids = [hid for hid, m in hands.items() if m.get("enabled")]
    disabled_ids = [hid for hid, m in hands.items() if not m.get("enabled")]
    on_str = ", ".join(f"`{h}`" for h in enabled_ids) if enabled_ids else "无"
    off_str = ", ".join(f"`{h}`" for h in disabled_ids) if disabled_ids else "无"
    return f"> 活跃手开关（`{len(enabled_ids)}/{len(hands)}` 在岗）：✅ {on_str} ｜ ⏸️ 关闭：{off_str}"


def check_hand_allowed(
    candidates: tuple[tuple[str, str | None], ...],
    config_path: Path | None,
    force: bool,
) -> str | None:
    if force:
        return None
    hands = load_hands_registry(config_path)
    if not hands:
        return None
    active_ids = [hid for hid, m in hands.items() if m.get("enabled")]
    for field_name, raw_val in candidates:
        if not raw_val:
            continue
        key = raw_val.strip()
        if key in hands and not hands[key].get("enabled", False):
            label = hands[key].get("label", key)
            return (
                f"ERROR: {field_name}='{key}' ({label}) is DISABLED in hands registry "
                f"(exit 3). Active hands: {', '.join(active_ids) if active_ids else '(none)'}. "
                f"Use --force-disabled-hand to override."
            )
    return None


def save_ledger(
    data: dict[str, Any],
    ledger_path: Path,
    board_path: Path,
    config_path: Path | None = None,
) -> None:
    data["updated_at"] = now_iso()
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    render_board(data, board_path, config_path=config_path, ledger_path=ledger_path)


def next_task_id(tasks: list[dict[str, Any]], date_str: str | None = None) -> str:
    prefix = f"TASK-{date_str or today_compact()}-"
    max_seq = 0
    for task in tasks:
        tid = str(task.get("id", ""))
        if tid.startswith(prefix):
            suffix = tid[len(prefix) :]
            if suffix.isdigit():
                max_seq = max(max_seq, int(suffix))
    return f"{prefix}{max_seq + 1:02d}"


def escape_md(value: Any) -> str:
    text = str(value if value is not None else "")
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def format_checklist_progress(checklist: list[dict[str, Any]]) -> str:
    if not checklist:
        return "-"
    done = sum(1 for item in checklist if item.get("done"))
    return f"{done}/{len(checklist)}"


def render_board(
    data: dict[str, Any],
    board_path: Path,
    config_path: Path | None = None,
    ledger_path: Path | None = None,
) -> None:
    tasks: list[dict[str, Any]] = data.get("tasks", [])
    updated_at = data.get("updated_at", now_iso())
    ledger_display = ledger_path or DEFAULT_LEDGER_PATH
    company_config = load_company_config(config_path)
    hands_line = format_hands_summary_line(company_config.get("hands") or {})
    brain_line = format_brain_summary_line(company_config)

    counts = {s: 0 for s in VALID_STATUSES}
    for task in tasks:
        st = task.get("status", "queued")
        counts[st] = counts.get(st, 0) + 1

    active_statuses = {"queued", "pending_approval", "in_progress", "review", "blocked"}
    active_tasks = [t for t in tasks if t.get("status") in active_statuses]
    closed_tasks = [t for t in tasks if t.get("status") not in active_statuses]

    lines: list[str] = [
        "# v0.3 任务总看板（自动渲染，请勿手工修改）",
        "",
        f"> 数据源：`{ledger_display}`  ",
        f"> 最近更新：`{updated_at}`  ",
        f"> 总计：`{len(tasks)}` ｜ 执行中：`{counts['in_progress']}` ｜ 待审批：`{counts['pending_approval']}` ｜ 待执行：`{counts['queued']}` ｜ 阻塞：`{counts['blocked']}` ｜ 已交付：`{counts['delivered']}`  ",
        hands_line,
        brain_line,
        "",
        "---",
        "",
        "## 一、进行中与待处理任务",
        "",
    ]

    if not active_tasks:
        lines.append("_当前无进行中或待处理任务。_")
        lines.append("")
    else:
        lines.extend(
            [
                "| 任务编号 | 标题 | 风险 | 状态 | 负责人 | 当前执行手 | 检查项 | 更新时间 |",
                "|---|---|---|---|---|---|---|---|",
            ]
        )
        for task in active_tasks:
            st = task.get("status", "queued")
            st_label = f"{STATUS_LABELS.get(st, st)} (`{st}`)"
            lines.append(
                "| {id} | {title} | {risk} | {status} | {owner} | {hand} | {chk} | {upd} |".format(
                    id=escape_md(task.get("id")),
                    title=escape_md(task.get("title")),
                    risk=escape_md(task.get("risk")),
                    status=escape_md(st_label),
                    owner=escape_md(task.get("owner") or "-"),
                    hand=escape_md(task.get("hand") or "-"),
                    chk=escape_md(format_checklist_progress(task.get("checklist", []))),
                    upd=escape_md(task.get("updated_at") or "-"),
                )
            )
        lines.append("")

    lines.extend(
        [
            "## 二、已交付与归档任务",
            "",
        ]
    )

    if not closed_tasks:
        lines.append("_暂无已交付或已取消任务。_")
        lines.append("")
    else:
        lines.extend(
            [
                "| 任务编号 | 标题 | 风险 | 状态 | 负责人 | 执行手 | 返工次数 | 更新时间 |",
                "|---|---|---|---|---|---|---|---|",
            ]
        )
        for task in closed_tasks[-20:][::-1]:
            st = task.get("status", "delivered")
            st_label = f"{STATUS_LABELS.get(st, st)} (`{st}`)"
            lines.append(
                "| {id} | {title} | {risk} | {status} | {owner} | {hand} | {rework} | {upd} |".format(
                    id=escape_md(task.get("id")),
                    title=escape_md(task.get("title")),
                    risk=escape_md(task.get("risk")),
                    status=escape_md(st_label),
                    owner=escape_md(task.get("owner") or "-"),
                    hand=escape_md(task.get("hand") or "-"),
                    rework=escape_md(task.get("rework_rounds", 0)),
                    upd=escape_md(task.get("updated_at") or "-"),
                )
            )
        lines.append("")

    board_path.parent.mkdir(parents=True, exist_ok=True)
    board_path.write_text("\n".join(lines), encoding="utf-8")


def find_task(data: dict[str, Any], task_id: str) -> dict[str, Any] | None:
    for task in data.get("tasks", []):
        if task.get("id") == task_id:
            return task
    return None


def cmd_create(args: argparse.Namespace) -> int:
    err = check_hand_allowed(
        (("owner", args.owner), ("hand", args.hand)),
        args.config,
        args.force_disabled_hand,
    )
    if err:
        print(err, file=sys.stderr)
        return 3

    data = load_ledger(args.ledger)
    tid = next_task_id(data["tasks"])
    ts = now_iso()

    checklist_items: list[dict[str, Any]] = []
    if args.checklist:
        for raw_item in args.checklist.split(";"):
            text = raw_item.strip()
            if text:
                checklist_items.append({"text": text, "done": False})

    initial_status = args.status
    if not initial_status:
        initial_status = "pending_approval" if args.risk in ("L2", "L3") else "queued"

    task: dict[str, Any] = {
        "id": tid,
        "title": args.title.strip(),
        "risk": args.risk,
        "status": initial_status,
        "owner": args.owner.strip(),
        "hand": args.hand.strip() if args.hand else "H5-Gemini4Neon",
        "sender_id": args.sender.strip() if args.sender else "",
        "source": args.source.strip() if args.source else "cli",
        "rework_rounds": 0,
        "checklist": checklist_items,
        "created_at": ts,
        "updated_at": ts,
        "history": [
            {
                "at": ts,
                "action": "created",
                "status": initial_status,
                "hand": args.hand.strip() if args.hand else "H5-Gemini4Neon",
                "note": args.note.strip() if args.note else "任务建档",
            }
        ],
    }

    data["tasks"].append(task)
    save_ledger(data, args.ledger, args.board, config_path=args.config)

    if args.json:
        print(json.dumps(task, ensure_ascii=False, indent=2))
    else:
        print(f"CREATED {tid} | risk={task['risk']} | status={task['status']} | owner={task['owner']}")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    err = check_hand_allowed(
        (("hand", args.hand), ("owner", args.owner)),
        args.config,
        args.force_disabled_hand,
    )
    if err:
        print(err, file=sys.stderr)
        return 3

    data = load_ledger(args.ledger)
    task = find_task(data, args.id)
    if not task:
        print(f"ERROR: task not found: {args.id}", file=sys.stderr)
        return 1

    ts = now_iso()
    if args.status:
        task["status"] = args.status
    if args.hand:
        task["hand"] = args.hand.strip()
    if args.owner:
        task["owner"] = args.owner.strip()
    if args.rework_delta:
        task["rework_rounds"] = max(0, int(task.get("rework_rounds", 0)) + args.rework_delta)
    if args.check_index is not None:
        idx = args.check_index - 1
        chk = task.get("checklist", [])
        if 0 <= idx < len(chk):
            chk[idx]["done"] = True
        else:
            print(f"ERROR: checklist index out of range: {args.check_index}", file=sys.stderr)
            return 1

    task["updated_at"] = ts
    task.setdefault("history", []).append(
        {
            "at": ts,
            "action": "updated",
            "status": task["status"],
            "hand": task.get("hand", ""),
            "note": args.note.strip() if args.note else "",
        }
    )

    save_ledger(data, args.ledger, args.board, config_path=args.config)

    if args.json:
        print(json.dumps(task, ensure_ascii=False, indent=2))
    else:
        print(f"UPDATED {task['id']} | status={task['status']} | hand={task['hand']}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    data = load_ledger(args.ledger)
    tasks = data.get("tasks", [])
    if args.status:
        tasks = [t for t in tasks if t.get("status") == args.status]
    if args.risk:
        tasks = [t for t in tasks if t.get("risk") == args.risk]

    if args.json:
        print(json.dumps(tasks, ensure_ascii=False, indent=2))
        return 0

    if not tasks:
        print("No tasks found.")
        return 0

    for t in tasks:
        print(
            f"{t['id']} | {t['risk']} | {t['status']:<16} | {t.get('owner', '-')} | "
            f"{t.get('hand', '-')} | {t['title']}"
        )
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    data = load_ledger(args.ledger)
    task = find_task(data, args.id)
    if not task:
        print(f"ERROR: task not found: {args.id}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(task, ensure_ascii=False, indent=2))
        return 0

    print(f"ID       : {task['id']}")
    print(f"Title    : {task['title']}")
    print(f"Risk     : {task['risk']}")
    print(f"Status   : {task['status']} ({STATUS_LABELS.get(task['status'], task['status'])})")
    print(f"Owner    : {task.get('owner', '-')}")
    print(f"Hand     : {task.get('hand', '-')}")
    print(f"Rework   : {task.get('rework_rounds', 0)}")
    print(f"Created  : {task.get('created_at', '-')}")
    print(f"Updated  : {task.get('updated_at', '-')}")
    checklist = task.get("checklist", [])
    if checklist:
        print("Checklist:")
        for idx, item in enumerate(checklist, start=1):
            mark = "x" if item.get("done") else " "
            print(f"  {idx}. [{mark}] {item.get('text', '')}")
    history = task.get("history", [])
    if history:
        print("History:")
        for entry in history:
            print(
                f"  - {entry.get('at')} [{entry.get('action')}] "
                f"status={entry.get('status')} hand={entry.get('hand')} note={entry.get('note')}"
            )
    return 0


def cmd_digest(args: argparse.Namespace) -> int:
    data = load_ledger(args.ledger)
    target_date = args.date or today_iso()
    tasks = data.get("tasks", [])

    by_status = {s: 0 for s in VALID_STATUSES}
    by_risk = {r: 0 for r in VALID_RISKS}
    delivered_today = []
    attention_needed = []

    for t in tasks:
        st = t.get("status", "queued")
        rk = t.get("risk", "L1")
        by_status[st] = by_status.get(st, 0) + 1
        by_risk[rk] = by_risk.get(rk, 0) + 1
        if st == "delivered" and str(t.get("updated_at", "")).startswith(target_date):
            delivered_today.append(t)
        if st in ("pending_approval", "blocked"):
            attention_needed.append(t)

    summary = {
        "date": target_date,
        "total": len(tasks),
        "by_status": by_status,
        "by_risk": by_risk,
        "delivered_today": [t["id"] for t in delivered_today],
        "attention_needed": [{"id": t["id"], "status": t["status"], "title": t["title"]} for t in attention_needed],
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print(f"=== 智能体公司 v0.3 每日账本汇总 ({target_date}) ===")
    print(
        f"总任务: {summary['total']} | 执行中: {by_status['in_progress']} | "
        f"待审批: {by_status['pending_approval']} | 待执行: {by_status['queued']} | "
        f"阻塞: {by_status['blocked']} | 已交付: {by_status['delivered']}"
    )
    print(f"风险分布: L1={by_risk['L1']}, L2={by_risk['L2']}, L3={by_risk['L3']}")
    print(f"今日交付: {len(delivered_today)}")
    for t in delivered_today:
        print(f"  - {t['id']} {t['title']}")
    print(f"待人工处理(待审批/阻塞): {len(attention_needed)}")
    for t in attention_needed:
        print(f"  - [{t['status']}] {t['id']} {t['title']}")
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    data = load_ledger(args.ledger)
    before = len(data["tasks"])
    data["tasks"] = [t for t in data["tasks"] if t.get("id") != args.id]
    if len(data["tasks"]) == before:
        print(f"ERROR: task not found: {args.id}", file=sys.stderr)
        return 1
    save_ledger(data, args.ledger, args.board, config_path=args.config)
    print(f"DELETED {args.id}")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    data = load_ledger(args.ledger)
    save_ledger(data, args.ledger, args.board, config_path=args.config)
    print(f"RENDERED {args.board}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--config", type=Path, default=argparse.SUPPRESS, help="Path to company_config JSON for hands registry")

    parser = argparse.ArgumentParser(description="v0.3 Task Ledger CLI")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER_PATH, help="Path to tasks_v03.json")
    parser.add_argument("--board", type=Path, default=DEFAULT_BOARD_PATH, help="Path to v0.3_任务总看板.md")
    parser.add_argument("--config", type=Path, default=None, help="Path to company_config JSON for hands registry")

    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", parents=[shared], help="Create a new task")
    p_create.add_argument("--title", required=True, help="Task title")
    p_create.add_argument("--risk", choices=VALID_RISKS, default="L1", help="Risk level")
    p_create.add_argument("--owner", default="Gemini4Neon", help="Task owner")
    p_create.add_argument("--hand", default="H5-Gemini4Neon", help="Assigned hand")
    p_create.add_argument("--checklist", default="", help="Semicolon-separated checklist items")
    p_create.add_argument("--sender", default="", help="Feishu sender open_id")
    p_create.add_argument("--source", default="cli", help="Intake source")
    p_create.add_argument("--status", choices=VALID_STATUSES, default=None, help="Initial status override")
    p_create.add_argument("--note", default="", help="Initial note")
    p_create.add_argument("--force-disabled-hand", action="store_true", help="Allow disabled hand/owner")
    p_create.add_argument("--json", action="store_true", help="Output JSON")
    p_create.set_defaults(func=cmd_create)

    p_update = sub.add_parser("update", parents=[shared], help="Update an existing task")
    p_update.add_argument("--id", required=True, help="Task ID (TASK-YYYYMMDD-XX)")
    p_update.add_argument("--status", choices=VALID_STATUSES, default=None, help="New status")
    p_update.add_argument("--note", default="", help="Update note")
    p_update.add_argument("--hand", default=None, help="Current hand")
    p_update.add_argument("--owner", default=None, help="Owner override")
    p_update.add_argument("--rework-delta", type=int, default=0, help="Increment rework counter")
    p_update.add_argument("--check-index", type=int, default=None, help="1-based checklist item to mark done")
    p_update.add_argument("--force-disabled-hand", action="store_true", help="Allow disabled hand/owner")
    p_update.add_argument("--json", action="store_true", help="Output JSON")
    p_update.set_defaults(func=cmd_update)

    p_list = sub.add_parser("list", help="List tasks")
    p_list.add_argument("--status", choices=VALID_STATUSES, default=None, help="Filter by status")
    p_list.add_argument("--risk", choices=VALID_RISKS, default=None, help="Filter by risk")
    p_list.add_argument("--json", action="store_true", help="Output JSON")
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="Show task detail")
    p_show.add_argument("--id", required=True, help="Task ID")
    p_show.add_argument("--json", action="store_true", help="Output JSON")
    p_show.set_defaults(func=cmd_show)

    p_digest = sub.add_parser("digest", help="Daily summary digest")
    p_digest.add_argument("--date", default=None, help="Target date YYYY-MM-DD (default today)")
    p_digest.add_argument("--json", action="store_true", help="Output JSON")
    p_digest.set_defaults(func=cmd_digest)

    p_delete = sub.add_parser("delete", help="Delete a task by ID")
    p_delete.add_argument("--id", required=True, help="Task ID to delete")
    p_delete.set_defaults(func=cmd_delete)

    p_render = sub.add_parser("render", parents=[shared], help="Initialize/re-render ledger and board")
    p_render.set_defaults(func=cmd_render)

    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
