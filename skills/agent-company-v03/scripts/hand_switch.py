#!/usr/bin/env python3
"""
v0.4 Personal Agent Company Pool Switch & Dispatcher (zero external dependencies).

Manages three pluggable pools in company_config.local.json (or template):
  - brains   : replaceable main brains (>=1 must stay enabled; auto single/dual_review/council)
  - hands    : execution hands (dispatch hard gate on disabled hands)
  - channels : command/notification channels (feishu first, multi-channel ready)

100% backwards compatible with v0.3 commands:
  hand_switch.py disable workbuddy / status / dispatch ... / check ...
Legacy id 'antigravity_brain' is auto-mapped to brains.google_gemini.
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

import paths_util

TOOL_DIR = paths_util.TOOL_DIR


def resolve_company_path(raw_path: str | None) -> Path:
    """Resolve a config path value (relative -> company home, absolute kept)."""
    return paths_util.resolve_company_path(raw_path)


DEFAULT_LOCAL_CONFIG = paths_util.LOCAL_CONFIG_PATH
DEFAULT_TEMPLATE_CONFIG = paths_util.TEMPLATE_CONFIG_PATH
DEFAULT_BOARD_PATH = paths_util.HAND_BOARD_PATH
DEFAULT_BRAIN_BOARD_PATH = paths_util.BRAIN_BOARD_PATH
DEFAULT_LEDGER_PATH = paths_util.LEDGER_PATH
TASK_LEDGER_SCRIPT = TOOL_DIR / "task_ledger.py"

POOLS = ("brains", "hands", "channels")
BRAIN_MODES = ("auto", "single", "dual_review", "council")
LEGACY_ALIASES = {"antigravity_brain": ("brains", "google_gemini")}
SEAT_NAMES = ("B1", "B2", "B3", "B4", "B5", "B6")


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
    if not any(isinstance(data.get(pool), dict) for pool in POOLS):
        raise ValueError(f"Missing 'brains' / 'hands' / 'channels' pools in {path}")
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


# ---------------------------------------------------------------------------
# Brain/channel helpers
# ---------------------------------------------------------------------------
def active_brain_ids(config: dict[str, Any]) -> list[str]:
    brains = config.get("brains", {})
    return [bid for bid, meta in brains.items() if isinstance(meta, dict) and meta.get("enabled")]


def primary_brain_id(config: dict[str, Any]) -> str | None:
    brains = config.get("brains", {})
    for bid, meta in brains.items():
        if isinstance(meta, dict) and meta.get("enabled") and meta.get("primary"):
            return bid
    enabled = active_brain_ids(config)
    return enabled[0] if enabled else None


def compute_effective_brain_mode(config: dict[str, Any]) -> str:
    """Resolve the effective collaboration mode from enabled brain count."""
    configured = str(config.get("brain_mode", "auto") or "auto")
    if configured in ("single", "dual_review", "council"):
        return configured
    count = len(active_brain_ids(config))
    if count <= 1:
        return "single"
    if count == 2:
        return "dual_review"
    return "council"


def seat_mapping(config: dict[str, Any]) -> list[tuple[str, str]]:
    """Return [(seat, brain_id)] with primary first, then remaining enabled brains."""
    enabled = active_brain_ids(config)
    primary = primary_brain_id(config)
    ordered: list[str] = []
    if primary and primary in enabled:
        ordered.append(primary)
    ordered.extend(bid for bid in enabled if bid != primary)
    return [(SEAT_NAMES[i] if i < len(SEAT_NAMES) else f"B{i + 1}", bid) for i, bid in enumerate(ordered)]


def active_channel_ids(config: dict[str, Any]) -> list[str]:
    channels = config.get("channels", {})
    return [cid for cid, meta in channels.items() if isinstance(meta, dict) and meta.get("enabled")]


# ---------------------------------------------------------------------------
# Pool resolution (auto / explicit + legacy alias)
# ---------------------------------------------------------------------------
def resolve_member(config: dict[str, Any], raw_id: str, pool: str = "auto") -> tuple[str, str]:
    key = (raw_id or "").strip()
    if not key:
        raise KeyError(raw_id)
    if pool not in ("auto",) + POOLS:
        raise ValueError(f"Invalid --pool '{pool}'. Choose from auto|brains|hands|channels.")
    if key in LEGACY_ALIASES:
        alias_pool, alias_id = LEGACY_ALIASES[key]
        if pool in ("auto", alias_pool) and alias_id in config.get(alias_pool, {}):
            return alias_pool, alias_id
    if pool == "auto":
        for name in POOLS:
            if key in config.get(name, {}):
                return name, key
        raise KeyError(key)
    if key in config.get(pool, {}):
        return pool, key
    raise KeyError(key)


# ---------------------------------------------------------------------------
# Board rendering
# ---------------------------------------------------------------------------
def hand_location_text(meta: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("exchange_dir", "path", "endpoint", "exe"):
        val = meta.get(key)
        if val:
            parts.append(f"{key}: `{val}`")
    return " / ".join(parts) if parts else "-"


HAND_TABLE_HEADER = (
    "| Hand ID | 状态 | 名称 | 生态定位 | 职责摘要 | 路径 / 交换区 |",
    "|---|---|---|---|---|---|",
)


def _hand_state_text(meta: dict[str, Any]) -> str:
    state = "✅ 开启" if meta.get("enabled") else "⏸️ 关闭"
    if meta.get("locked"):
        state += " (🔒锁定)"
    return state


def _hand_table_row(hid: str, meta: dict[str, Any]) -> str:
    return "| `{hid}` | {state} | {label} | {eco} | {role} | {loc} |".format(
        hid=escape_md(hid),
        state=escape_md(_hand_state_text(meta)),
        label=escape_md(meta.get("label", hid)),
        eco=escape_md(meta.get("ecosystem", "-")),
        role=escape_md(meta.get("role", "-")),
        loc=hand_location_text(meta),
    )


def render_board(config: dict[str, Any], config_path: Path, board_path: Path) -> None:
    hands: dict[str, dict[str, Any]] = config.get("hands", {})
    total = len(hands)
    enabled_ids = [hid for hid, m in hands.items() if m.get("enabled")]
    disabled_ids = [hid for hid, m in hands.items() if not m.get("enabled")]
    ts = now_iso()
    hand_script = TOOL_DIR / "hand_switch.py"
    wrapper_script = TOOL_DIR / "切换手开关.ps1"

    lines: list[str] = [
        "# v0.4 当前手开关状态看板（自动渲染，请勿手工修改）",
        "",
        f"> 配置文件：`{config_path}`  ",
        f"> 最近渲染：`{ts}`  ",
        f"> 总计：`{total}` ｜ ✅ 已开启：`{len(enabled_ids)}` ｜ ⏸️ 已关闭：`{len(disabled_ids)}` ｜ `claude_auto_enabled`: `{str(bool(config.get('claude_auto_enabled', False))).lower()}`",
        "> 主脑已统一由 `brains` 池管理，见 `02_主脑\\当前大脑与渠道状态看板.md`；`antigravity_brain` 仅为向后兼容镜像。",
        "",
        "---",
        "",
        "## 一、当前在岗执行手（已开启）",
        "",
    ]

    if enabled_ids:
        lines.extend(HAND_TABLE_HEADER)
        for hid in enabled_ids:
            lines.append(_hand_table_row(hid, hands[hid]))
    else:
        lines.append("_当前没有已开启的执行手。_")
    lines.append("")

    lines.extend(
        [
            "## 二、备选与已关闭插槽（折叠）",
            "",
            f"<details><summary>展开查看未启用槽位（{len(disabled_ids)} 个）</summary>",
            "",
        ]
    )
    if disabled_ids:
        lines.extend(HAND_TABLE_HEADER)
        for hid in disabled_ids:
            lines.append(_hand_table_row(hid, hands[hid]))
    else:
        lines.append("_没有已关闭的槽位。_")
    lines.extend(["", "</details>", ""])

    lines.extend(
        [
            "## 三、一键切换命令（复制即用）",
            "",
            "```powershell",
            "# 查看当前全部手状态",
            f"py {hand_script} status",
            f"powershell -ExecutionPolicy Bypass -File {wrapper_script}",
            "",
        ]
    )

    for hid, meta in hands.items():
        if meta.get("enabled"):
            lines.append(f"py {hand_script} disable {hid}   # 关闭 {meta.get('label', hid)}")
            lines.append(f"powershell -ExecutionPolicy Bypass -File {wrapper_script} -Off {hid}")
        else:
            lines.append(f"py {hand_script} enable {hid}    # 开启 {meta.get('label', hid)}")
            lines.append(f"powershell -ExecutionPolicy Bypass -File {wrapper_script} -On {hid}")

    lines.append("```")
    lines.append("")
    atomic_write_text(board_path, "\n".join(lines))


BRAIN_TABLE_HEADER = (
    "| Brain ID | 席位 | 状态 | 主脑 | 名称 | 提供方 / 模型 | 职责 |",
    "|---|---|---|---|---|---|---|",
)
CHANNEL_TABLE_HEADER = (
    "| Channel ID | 状态 | 名称 | 方向 | 职责 / 说明 |",
    "|---|---|---|---|---|",
)


def _brain_table_row(bid: str, meta: dict[str, Any], seat: str) -> str:
    enabled = bool(meta.get("enabled"))
    state_str = "✅ 开启" if enabled else "⏸️ 关闭"
    primary_str = "⭐ 是" if (enabled and meta.get("primary")) else "-"
    provider_model = f"{meta.get('provider', '-')} / {meta.get('model', '-')}"
    return "| `{bid}` | {seat} | {state} | {primary} | {label} | {pm} | {role} |".format(
        bid=escape_md(bid),
        seat=escape_md(seat),
        state=escape_md(state_str),
        primary=escape_md(primary_str),
        label=escape_md(meta.get("label", bid)),
        pm=escape_md(provider_model),
        role=escape_md(meta.get("role", "-")),
    )


def _channel_table_row(cid: str, meta: dict[str, Any]) -> str:
    state_str = "✅ 开启" if meta.get("enabled") else "⏸️ 关闭"
    direction = meta.get("direction", "-")
    extra = meta.get("path") or meta.get("repo") or ""
    role = meta.get("role", "-")
    role_text = f"{role}（`{extra}`）" if extra else role
    return "| `{cid}` | {state} | {label} | {direction} | {role} |".format(
        cid=escape_md(cid),
        state=escape_md(state_str),
        label=escape_md(meta.get("label", cid)),
        direction=escape_md(direction),
        role=escape_md(role_text),
    )


def render_brain_board(config: dict[str, Any], config_path: Path, board_path: Path) -> None:
    brains: dict[str, dict[str, Any]] = config.get("brains", {})
    channels: dict[str, dict[str, Any]] = config.get("channels", {})
    mode = compute_effective_brain_mode(config)
    configured = str(config.get("brain_mode", "auto") or "auto")
    primary = primary_brain_id(config)
    seats = seat_mapping(config)
    ts = now_iso()
    active_brains = active_brain_ids(config)
    active_channels = active_channel_ids(config)
    disabled_brains = [bid for bid, m in brains.items() if not m.get("enabled")]
    disabled_channels = [cid for cid, m in channels.items() if not m.get("enabled")]
    hand_script = TOOL_DIR / "hand_switch.py"

    mode_notes = {
        "single": "单脑模式：唯一开启大脑全权拆解/调度/自检（省成本默认）",
        "dual_review": "双脑互审：B1 值班规划 + B2 跨模型独立主裁",
        "council": "多脑议会：B1 值班 / B2 主裁 / B3+ 附议，平行提案与交叉质疑",
    }

    lines: list[str] = [
        "# v0.4 当前大脑与渠道状态看板（自动渲染，请勿手工修改）",
        "",
        f"> 配置文件：`{config_path}`  ",
        f"> 最近渲染：`{ts}`  ",
        f"> 主脑模式：`{mode}`（配置 `brain_mode`: `{configured}`）  ",
        f"> 当前主脑：`{primary or '无'}` ｜ ✅ 已开启大脑：`{len(active_brains)}` ｜ ✅ 已启渠道：`{len(active_channels)}`",
        f"> 模式说明：{mode_notes.get(mode, '-')}",
        "",
        "---",
        "",
        "## 一、主大脑池 — 当前在岗（已开启）",
        "",
    ]

    seat_of = {bid: seat for seat, bid in seats}
    if active_brains:
        lines.extend(BRAIN_TABLE_HEADER)
        for bid in active_brains:
            lines.append(_brain_table_row(bid, brains[bid], seat_of.get(bid, "-")))
    else:
        lines.append("_当前没有已开启的主大脑（需至少保留 1 个）。_")
    lines.append("")

    lines.extend(
        [
            "### 备选与已关闭大脑（折叠）",
            "",
            f"<details><summary>展开查看未启用备选大脑（{len(disabled_brains)} 个）</summary>",
            "",
        ]
    )
    if disabled_brains:
        lines.extend(BRAIN_TABLE_HEADER)
        for bid in disabled_brains:
            lines.append(_brain_table_row(bid, brains[bid], "-"))
    else:
        lines.append("_没有已关闭的备选大脑。_")
    lines.extend(["", "</details>", ""])

    lines.extend(
        [
            "## 二、渠道开关池 — 当前在岗（已开启）",
            "",
        ]
    )
    if active_channels:
        lines.extend(CHANNEL_TABLE_HEADER)
        for cid in active_channels:
            lines.append(_channel_table_row(cid, channels[cid]))
    else:
        lines.append("_当前没有已开启的渠道。_")
    lines.append("")

    lines.extend(
        [
            "### 预留 / 已关闭渠道（折叠）",
            "",
            f"<details><summary>展开查看预留 / 已关闭渠道（{len(disabled_channels)} 个）</summary>",
            "",
        ]
    )
    if disabled_channels:
        lines.extend(CHANNEL_TABLE_HEADER)
        for cid in disabled_channels:
            lines.append(_channel_table_row(cid, channels[cid]))
    else:
        lines.append("_没有已关闭的渠道。_")
    lines.extend(["", "</details>", ""])

    lines.extend(
        [
            "## 三、一键命令（复制即用）",
            "",
            "```powershell",
            "# 查看三池状态（只手 + 大脑 + 渠道）",
            f"py {hand_script} status",
            "",
            "# 换脑 / 增减脑",
            f"py {hand_script} enable claude_brain",
            f"py {hand_script} set-primary claude_brain",
            f"py {hand_script} disable google_gemini",
            f"py {hand_script} set-mode auto",
            f'py {hand_script} add --pool brains --id qwen_max --label "Qwen 本地主脑" --enabled',
            f"py {hand_script} remove --pool brains --id qwen_max",
            "",
            "# 渠道开关",
            f"py {hand_script} disable feishu --pool channels",
            f'py {hand_script} add --pool channels --id wechat_work --label "企业微信" --enabled',
            "```",
            "",
        ]
    )

    atomic_write_text(board_path, "\n".join(lines))


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------
def build_status_payload(
    config: dict[str, Any], config_path: Path, board_path: Path, brain_board_path: Path
) -> dict[str, Any]:
    hands = config.get("hands", {})
    brains = config.get("brains", {})
    channels = config.get("channels", {})
    return {
        "config_path": str(config_path),
        "board_path": str(board_path),
        "brain_board_path": str(brain_board_path),
        "claude_auto_enabled": bool(config.get("claude_auto_enabled", False)),
        "brain_mode": str(config.get("brain_mode", "auto") or "auto"),
        "effective_brain_mode": compute_effective_brain_mode(config),
        "primary_brain": primary_brain_id(config),
        "active_brains": active_brain_ids(config),
        "disabled_brains": [b for b in brains if b not in active_brain_ids(config)],
        "active_channels": active_channel_ids(config),
        "active_hands": [hid for hid, m in hands.items() if m.get("enabled")],
        "disabled_hands": [hid for hid, m in hands.items() if not m.get("enabled")],
        "brains": brains,
        "channels": channels,
        "hands": hands,
    }


def print_status_table(config: dict[str, Any], config_path: Path, board_path: Path, brain_board_path: Path) -> None:
    brains = config.get("brains", {})
    hands = config.get("hands", {})
    channels = config.get("channels", {})
    mode = compute_effective_brain_mode(config)
    print(f"=== 智能体公司 v0.4 三池状态 (模式 {mode}) ===")
    print(f"Config      : {config_path}")
    print(f"Hand Board  : {board_path}")
    print(f"Brain Board : {brain_board_path}")

    print(f"-- 主大脑池 ({len(active_brain_ids(config))}/{len(brains)} 开启, 主脑={primary_brain_id(config) or '无'}) --")
    for bid, meta in brains.items():
        flag = "ON " if meta.get("enabled") else "OFF"
        star = " *PRIMARY*" if meta.get("enabled") and meta.get("primary") else ""
        print(f"  [{flag}] {bid:<16} | {meta.get('label', bid)} ({meta.get('provider', '-')}){star}")

    print(f"-- 执行手池 ({sum(1 for m in hands.values() if m.get('enabled'))}/{len(hands)} 开启) --")
    for hid, meta in hands.items():
        flag = "ON " if meta.get("enabled") else "OFF"
        lock = " [LOCKED]" if meta.get("locked") else ""
        print(f"  [{flag}]{lock:<9} {hid:<18} | {meta.get('label', hid)} ({meta.get('ecosystem', '-')})")

    print(f"-- 渠道池 ({len(active_channel_ids(config))}/{len(channels)} 开启) --")
    for cid, meta in channels.items():
        flag = "ON " if meta.get("enabled") else "OFF"
        print(f"  [{flag}] {cid:<16} | {meta.get('label', cid)} ({meta.get('direction', '-')})")


def cmd_status(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    render_board(config, args.config, args.board_out)
    render_brain_board(config, args.config, args.brain_board_out)
    if args.json:
        print(
            json.dumps(
                build_status_payload(config, args.config, args.board_out, args.brain_board_out),
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print_status_table(config, args.config, args.board_out, args.brain_board_out)
    return 0


# ---------------------------------------------------------------------------
# Brain mutation with min_active_brains >= 1 guard
# ---------------------------------------------------------------------------
def promote_primary_if_missing(config: dict[str, Any]) -> None:
    brains = config.get("brains", {})
    enabled = active_brain_ids(config)
    if not enabled:
        return
    if not any(brains[b].get("primary") for b in enabled):
        brains[enabled[0]]["primary"] = True


def set_brain_enabled(config: dict[str, Any], brain_id: str, target: bool) -> int:
    brains = config.get("brains", {})
    entry = brains[brain_id]
    current = bool(entry.get("enabled"))
    if not target and current:
        enabled = active_brain_ids(config)
        if len(enabled) <= 1:
            print(
                "ERROR: 至少保留 1 个开启的主大脑，请先开启替代大脑"
                "（如 claude_brain / openai_codex）后再关闭当前大脑",
                file=sys.stderr,
            )
            return 2

    entry["enabled"] = target
    if target:
        entry.setdefault("primary", False)
        promote_primary_if_missing(config)
        return 0

    if entry.get("primary"):
        entry["primary"] = False
        promote_primary_if_missing(config)
    return 0


def cmd_set_primary(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    brains = config.get("brains", {})
    bid = args.brain_id.strip()
    if bid in LEGACY_ALIASES:
        bid = LEGACY_ALIASES[bid][1]
    if bid not in brains:
        print(f"ERROR: unknown brain_id '{bid}'. Valid IDs: {', '.join(brains.keys())}", file=sys.stderr)
        return 2

    for other, meta in brains.items():
        meta["primary"] = False
    brains[bid]["enabled"] = True
    brains[bid]["primary"] = True

    save_config_atomic(args.config, config)
    render_board(config, args.config, args.board_out)
    render_brain_board(config, args.config, args.brain_board_out)

    payload = {
        "action": "set-primary",
        "brain_id": bid,
        "primary_brain": primary_brain_id(config),
        "effective_brain_mode": compute_effective_brain_mode(config),
        "active_brains": active_brain_ids(config),
        "brain_board_path": str(args.brain_board_out),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else f"[OK] primary brain -> {bid}")
    return 0


def cmd_set_mode(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    if args.mode not in BRAIN_MODES:
        print(f"ERROR: invalid mode '{args.mode}'. Choose from {', '.join(BRAIN_MODES)}", file=sys.stderr)
        return 2
    config["brain_mode"] = args.mode
    save_config_atomic(args.config, config)
    render_board(config, args.config, args.board_out)
    render_brain_board(config, args.config, args.brain_board_out)
    payload = {
        "action": "set-mode",
        "brain_mode": args.mode,
        "effective_brain_mode": compute_effective_brain_mode(config),
        "active_brains": active_brain_ids(config),
        "brain_board_path": str(args.brain_board_out),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else f"[OK] brain_mode -> {args.mode} (effective: {compute_effective_brain_mode(config)})")
    return 0


# ---------------------------------------------------------------------------
# Add / remove members
# ---------------------------------------------------------------------------
def cmd_add(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    pool = args.pool
    member_id = args.id.strip()
    if not member_id:
        print("ERROR: --id must not be empty.", file=sys.stderr)
        return 2
    pool_data = config.setdefault(pool, {})
    if member_id in pool_data:
        print(f"ERROR: '{member_id}' already exists in pool '{pool}'.", file=sys.stderr)
        return 2

    entry: dict[str, Any] = {
        "enabled": bool(args.enabled),
        "label": args.label.strip(),
        "role": args.role.strip(),
    }
    if args.ecosystem.strip():
        entry["ecosystem"] = args.ecosystem.strip()
    if pool == "brains":
        entry["primary"] = False
    if pool == "channels":
        entry["direction"] = args.ecosystem.strip() or "bidirectional"

    pool_data[member_id] = entry
    if pool == "brains" and args.enabled:
        promote_primary_if_missing(config)

    save_config_atomic(args.config, config)
    render_board(config, args.config, args.board_out)
    render_brain_board(config, args.config, args.brain_board_out)
    payload = {
        "action": "add",
        "pool": pool,
        "id": member_id,
        "enabled": bool(args.enabled),
        "effective_brain_mode": compute_effective_brain_mode(config),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else f"[OK] added {pool}/{member_id} (enabled={bool(args.enabled)})")
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    pool = args.pool
    member_id = args.id.strip()
    pool_data = config.get(pool, {})
    if member_id not in pool_data:
        print(f"ERROR: '{member_id}' not found in pool '{pool}'.", file=sys.stderr)
        return 2

    if pool == "brains" and pool_data[member_id].get("enabled"):
        enabled = active_brain_ids(config)
        if len(enabled) <= 1:
            print(
                "ERROR: 至少保留 1 个开启的主大脑，请先开启替代大脑"
                "（如 claude_brain / openai_codex）后再删除当前大脑",
                file=sys.stderr,
            )
            return 2

    was_primary = bool(pool_data[member_id].get("primary"))
    del pool_data[member_id]
    if pool == "brains" and was_primary:
        promote_primary_if_missing(config)

    save_config_atomic(args.config, config)
    render_board(config, args.config, args.board_out)
    render_brain_board(config, args.config, args.brain_board_out)
    payload = {
        "action": "remove",
        "pool": pool,
        "id": member_id,
        "effective_brain_mode": compute_effective_brain_mode(config),
        "active_brains": active_brain_ids(config),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else f"[OK] removed {pool}/{member_id}")
    return 0


# ---------------------------------------------------------------------------
# Enable / disable / toggle / check
# ---------------------------------------------------------------------------
def cmd_switch(args: argparse.Namespace, mode: str) -> int:
    config = load_config(args.config)
    try:
        pool, member_id = resolve_member(config, args.hand_id, getattr(args, "pool", "auto"))
    except KeyError:
        valid: list[str] = []
        for name in POOLS:
            valid.extend(config.get(name, {}).keys())
        print(f"ERROR: unknown id '{args.hand_id}'. Valid IDs: {', '.join(valid)}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    pool_data = config.get(pool, {})
    entry = pool_data[member_id]
    current = bool(entry.get("enabled", False))
    if mode == "enable":
        target = True
    elif mode == "disable":
        target = False
    else:
        target = not current

    if pool == "brains":
        rc = set_brain_enabled(config, member_id, target)
        if rc != 0:
            return rc
    else:
        if entry.get("locked") and not target:
            print(f"ERROR: member '{member_id}' is locked=true and cannot be disabled.", file=sys.stderr)
            return 2
        entry["enabled"] = target
        if pool == "hands" and member_id == "claude_auto":
            config["claude_auto_enabled"] = target

    save_config_atomic(args.config, config)
    render_board(config, args.config, args.board_out)
    render_brain_board(config, args.config, args.brain_board_out)

    if args.json:
        payload = {
            "action": mode,
            "pool": pool,
            "id": member_id,
            "previous": current,
            "enabled": target,
            "claude_auto_enabled": bool(config.get("claude_auto_enabled", False)),
            "effective_brain_mode": compute_effective_brain_mode(config),
            "active_brains": active_brain_ids(config),
            "primary_brain": primary_brain_id(config),
            "board_path": str(args.board_out),
            "brain_board_path": str(args.brain_board_out),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        state_word = "ON" if target else "OFF"
        print(f"[OK] {pool}/{member_id}: {'ON' if current else 'OFF'} -> {state_word}")
        print_status_table(config, args.config, args.board_out, args.brain_board_out)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    try:
        pool, member_id = resolve_member(config, args.hand_id, getattr(args, "pool", "auto"))
    except KeyError:
        valid: list[str] = []
        for name in POOLS:
            valid.extend(config.get(name, {}).keys())
        print(f"ERROR: unknown id '{args.hand_id}'. Valid IDs: {', '.join(valid)}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    entry = config.get(pool, {})[member_id]
    enabled = bool(entry.get("enabled", False))
    if args.json:
        print(
            json.dumps(
                {
                    "id": member_id,
                    "pool": pool,
                    "enabled": enabled,
                    "locked": bool(entry.get("locked", False)),
                    "primary": bool(entry.get("primary", False)),
                },
                ensure_ascii=False,
            )
        )
    else:
        print(f"{pool}/{member_id}: {'ENABLED' if enabled else 'DISABLED'}")
    return 0 if enabled else 3


# ---------------------------------------------------------------------------
# Dispatch (hands only, unchanged gate semantics)
# ---------------------------------------------------------------------------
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
        pkg_path = resolve_company_path(exchange_dir_raw) / f"PKG-{task_id}_to_{hand_id}.md"

    ledger_exists = task_exists_in_ledger(args.ledger, task_id)
    exe_raw = str(entry.get("exe", "") or "").strip()
    exe_path = str(resolve_company_path(exe_raw)) if exe_raw else ""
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


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    # Shared parent allows --config / board paths either before or after the subcommand.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--config", type=Path, default=argparse.SUPPRESS, help="Path to company config JSON")
    shared.add_argument("--board-out", type=Path, default=argparse.SUPPRESS, help="Path to render hand status board markdown")
    shared.add_argument(
        "--brain-board-out",
        type=Path,
        default=argparse.SUPPRESS,
        help="Path to render brain/channel status board markdown",
    )

    parser = argparse.ArgumentParser(description="v0.4 Brain/Hand/Channel Pool Switch & Dispatcher CLI")
    parser.add_argument("--config", type=Path, default=resolve_default_config(), help="Path to company config JSON")
    parser.add_argument("--board-out", type=Path, default=DEFAULT_BOARD_PATH, help="Path to render hand status board markdown")
    parser.add_argument(
        "--brain-board-out",
        type=Path,
        default=DEFAULT_BRAIN_BOARD_PATH,
        help="Path to render brain/channel status board markdown",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", parents=[shared], help="Show brains/hands/channels status and render boards")
    p_status.add_argument("--json", action="store_true", help="Output JSON")
    p_status.set_defaults(func=cmd_status)

    for name, mode, desc in (
        ("enable", "enable", "Enable a brain/hand/channel"),
        ("disable", "disable", "Disable a brain/hand/channel"),
        ("toggle", "toggle", "Toggle a brain/hand/channel"),
    ):
        p = sub.add_parser(name, parents=[shared], help=desc)
        p.add_argument("hand_id", help="Member identifier (auto-resolved across pools)")
        p.add_argument("--pool", default="auto", choices=("auto",) + POOLS, help="Target pool (default auto)")
        p.add_argument("--json", action="store_true", help="Output JSON")
        p.set_defaults(func=lambda a, m=mode: cmd_switch(a, m))

    p_check = sub.add_parser("check", parents=[shared], help="Check if a member is enabled (0=on, 3=off, 2=unknown)")
    p_check.add_argument("hand_id", help="Member identifier (auto-resolved across pools)")
    p_check.add_argument("--pool", default="auto", choices=("auto",) + POOLS, help="Target pool (default auto)")
    p_check.add_argument("--json", action="store_true", help="Output JSON")
    p_check.set_defaults(func=cmd_check)

    p_primary = sub.add_parser("set-primary", parents=[shared], help="Set a brain as primary (auto-enables it)")
    p_primary.add_argument("brain_id", help="Brain identifier")
    p_primary.add_argument("--json", action="store_true", help="Output JSON")
    p_primary.set_defaults(func=cmd_set_primary)

    p_mode = sub.add_parser("set-mode", parents=[shared], help="Set brain_mode (auto|single|dual_review|council)")
    p_mode.add_argument("mode", choices=BRAIN_MODES, help="Collaboration mode")
    p_mode.add_argument("--json", action="store_true", help="Output JSON")
    p_mode.set_defaults(func=cmd_set_mode)

    p_add = sub.add_parser("add", parents=[shared], help="Add a new member to a pool")
    p_add.add_argument("--pool", required=True, choices=POOLS, help="Target pool")
    p_add.add_argument("--id", required=True, help="New member ID (kebab_or_snake)")
    p_add.add_argument("--label", required=True, help="Display name")
    p_add.add_argument("--ecosystem", default="", help="Ecosystem/provider (channels: direction)")
    p_add.add_argument("--role", default="", help="Responsibility summary")
    p_add.add_argument("--enabled", action="store_true", help="Enable immediately (default off)")
    p_add.add_argument("--json", action="store_true", help="Output JSON")
    p_add.set_defaults(func=cmd_add)

    p_remove = sub.add_parser("remove", parents=[shared], help="Remove a member from a pool")
    p_remove.add_argument("--pool", required=True, choices=POOLS, help="Target pool")
    p_remove.add_argument("--id", required=True, help="Member ID to remove")
    p_remove.add_argument("--json", action="store_true", help="Output JSON")
    p_remove.set_defaults(func=cmd_remove)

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
