#!/usr/bin/env python3
"""One-shot company initializer (clone-and-run, any drive or directory).

Creates the full company skeleton, auto-detects local software paths, writes a
portable company_config.local.json from the template, optionally selects the
primary brain, initializes the empty task ledger and renders the status boards.

Standard library only. Safe by default: an existing company_config.local.json
is never overwritten unless --force is passed, so real Feishu secrets and
whitelists stay untouched.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

TOOL_DIR = Path(__file__).resolve().parent
DEFAULT_HOME = TOOL_DIR.parents[2]

BRAIN_CHOICES = (
    "google_gemini",
    "claude_brain",
    "openai_codex",
    "deepseek_r1",
    "grok_brain",
)

SKELETON_DIRS = (
    "02_主脑",
    "03_手",
    "04_工作面",
    "05_工单",
    "08_机房/配置",
    "08_机房/日志",
    "_同步",
    "_交换区/Antigravity-待接单",
    "_交换区/Trae-工程",
    "_交换区/DSH-运营",
    "_交换区/WorkBuddy-办公",
    "_交换区/Grok-顾问",
    "_交换区/_已回执",
)


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Config root must be a JSON object: {path}")
    return data


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def detect_software() -> dict[str, str]:
    """Best-effort detection of locally installed tools; blanks when absent."""
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", "")

    def first_existing(candidates: list[Path]) -> str:
        for candidate in candidates:
            try:
                if candidate and candidate.is_file():
                    return str(candidate)
            except OSError:
                continue
        return ""

    antigravity = first_existing(
        [Path(local_appdata) / "Programs" / "Antigravity" / "Antigravity.exe"]
        if local_appdata
        else []
    )
    clash = first_existing(
        [
            Path(program_files) / "Clash Verge" / "clash-verge.exe",
            Path(program_files_x86) / "Clash Verge" / "clash-verge.exe",
        ]
    )
    workbuddy = first_existing(
        [
            Path(program_files) / "WorkBuddy" / "WorkBuddy.exe",
            Path(program_files_x86) / "WorkBuddy" / "WorkBuddy.exe",
        ]
    )
    return {
        "antigravity_exe": antigravity,
        "clash_exe": clash,
        "workbuddy_exe": workbuddy,
        "ollama_path": shutil.which("ollama") or "",
    }


def apply_brain_choice(config: dict[str, Any], brain: str) -> None:
    """Enable exactly one brain as primary and sync the legacy mirror hand."""
    brains = config.get("brains")
    if not isinstance(brains, dict):
        return
    for brain_id, meta in brains.items():
        if not isinstance(meta, dict):
            continue
        meta["enabled"] = brain_id == brain
        meta["primary"] = brain_id == brain
    hands = config.get("hands")
    if isinstance(hands, dict) and isinstance(hands.get("antigravity_brain"), dict):
        hands["antigravity_brain"]["enabled"] = brain == "google_gemini"


def fill_detected_paths(config: dict[str, Any], detected: dict[str, str]) -> bool:
    """Fill empty software path fields in place; never overwrite a set value."""
    changed = False
    if not str(config.get("antigravity_exe", "") or "").strip() and detected["antigravity_exe"]:
        config["antigravity_exe"] = detected["antigravity_exe"]
        changed = True
    if not str(config.get("clash_exe", "") or "").strip() and detected["clash_exe"]:
        config["clash_exe"] = detected["clash_exe"]
        changed = True
    hands = config.get("hands")
    if isinstance(hands, dict) and isinstance(hands.get("workbuddy"), dict):
        if not str(hands["workbuddy"].get("exe", "") or "").strip() and detected["workbuddy_exe"]:
            hands["workbuddy"]["exe"] = detected["workbuddy_exe"]
            changed = True
    return changed


def resolve_vault(raw: str | None, home: Path) -> str:
    if not raw:
        return ""
    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        return str(candidate)
    return str((home / candidate).resolve())


def init_ledger(home: Path) -> Path:
    ledger_path = home / "_同步" / "tasks_v03.json"
    if not ledger_path.exists():
        write_json(
            ledger_path,
            {
                "schema_version": "0.3",
                "updated_at": dt.datetime.now().astimezone().replace(microsecond=0).isoformat(),
                "tasks": [],
            },
        )
    return ledger_path


def render_boards(home: Path) -> list[str]:
    """Render the three status boards via the sibling scripts."""
    env = os.environ.copy()
    env["AGENT_COMPANY_HOME"] = str(home)
    results: list[str] = []
    commands = (
        ("hand_switch", [sys.executable, str(TOOL_DIR / "hand_switch.py"), "status"]),
        ("task_ledger", [sys.executable, str(TOOL_DIR / "task_ledger.py"), "render"]),
    )
    for label, cmd in commands:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        status = "ok" if proc.returncode == 0 else f"exit={proc.returncode}"
        results.append(f"{label}: {status}")
    return results


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Initialize a portable personal agent company in any directory."
    )
    parser.add_argument("--home", default=str(DEFAULT_HOME), help="Target company root directory")
    parser.add_argument(
        "--brain",
        choices=BRAIN_CHOICES,
        default=None,
        help="Primary brain to enable (default: google_gemini for new installs)",
    )
    parser.add_argument("--vault", default=None, help="Optional plugin-vault path")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing local config")
    return parser


def main() -> int:
    configure_stdio()
    args = build_parser().parse_args()

    home = Path(args.home).expanduser().resolve()
    config_dir = home / "08_机房" / "配置"
    local_path = config_dir / "company_config.local.json"
    template_path = config_dir / "company_config.template.json"
    if not template_path.exists():
        template_path = TOOL_DIR / "company_config.template.json"
    if not template_path.exists():
        print(f"ERROR: 未找到配置模板 company_config.template.json（{template_path}）", file=sys.stderr)
        return 2

    for rel in SKELETON_DIRS:
        (home / rel).mkdir(parents=True, exist_ok=True)

    detected = detect_software()
    vault_value = resolve_vault(args.vault, home)

    existing = local_path.exists()
    if existing and not args.force:
        config = load_json(local_path)
        changed = False
        for key, default in (("plugin_vault_dir", ""), ("extra_plugin_mirrors", [])):
            if key not in config:
                config[key] = default
                changed = True
        if vault_value:
            config["plugin_vault_dir"] = vault_value
            changed = True
        if fill_detected_paths(config, detected):
            changed = True
        if args.brain:
            apply_brain_choice(config, args.brain)
            changed = True
        if changed:
            write_json(local_path, config)
        mode = "kept-existing" if not changed else "updated-existing"
    else:
        config = load_json(template_path)
        fill_detected_paths(config, detected)
        if vault_value:
            config["plugin_vault_dir"] = vault_value
        apply_brain_choice(config, args.brain or "google_gemini")
        write_json(local_path, config)
        mode = "created"

    ledger_path = init_ledger(home)
    render_results = render_boards(home)

    print("==============================================")
    print("  智能体公司 一键初始化完成")
    print("==============================================")
    print(f"  公司根目录 : {home}")
    print(f"  本地配置   : {local_path} ({mode})")
    print(f"  任务账本   : {ledger_path}")
    print(f"  主脑选择   : {args.brain or '（沿用配置）'}")
    print(f"  软件探测   : antigravity={'OK' if detected['antigravity_exe'] else '-'}, "
          f"clash={'OK' if detected['clash_exe'] else '-'}, "
          f"workbuddy={'OK' if detected['workbuddy_exe'] else '-'}, "
          f"ollama={'OK' if detected['ollama_path'] else '-'}")
    print(f"  看板渲染   : {', '.join(render_results)}")
    print("")
    print("  下一步：py 08_机房/工具/v0.3/hand_switch.py status")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
