#!/usr/bin/env python3
"""v0.4 Deterministic Closed-Loop ACK & Receipt Bus (pure Python stdlib).

Eliminates the 3 broken links in local multi-agent orchestration:
1. Missing ACK on dispatch (`dispatch` validates hand + pkg -> ledger queued -> Feishu accepted ACK)
2. Silent hand deliveries (`sweep` detects receipts -> updates ledger to review -> writes review ticket -> Feishu delivered card)
3. Silently stalled tasks (`sweep` SLA stall detector -> Feishu approval/alert card with 60m cooldown)

Zero AI tokens / zero third-party dependencies.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import paths_util

TOOL_DIR = Path(__file__).resolve().parent
COMPANY_HOME = paths_util.COMPANY_HOME
DEFAULT_CONFIG_PATH = paths_util.resolve_default_config()
DEFAULT_LEDGER_PATH = paths_util.LEDGER_PATH
DEFAULT_BOARD_PATH = paths_util.TASK_BOARD_PATH
DEFAULT_EXCHANGE_DIR = paths_util.EXCHANGE_DIR
DEFAULT_STATE_PATH = COMPANY_HOME / "_同步" / "bus_seen.json"

TASK_LEDGER_SCRIPT = TOOL_DIR / "task_ledger.py"
FEISHU_NOTIFY_SCRIPT = TOOL_DIR / "feishu_notify.py"
HAND_SWITCH_SCRIPT = TOOL_DIR / "hand_switch.py"
RUN_HIDDEN_VBS = TOOL_DIR / "run_hidden.vbs"
SCHEDULED_TASK_NAME = "AgentCompany_ClosedLoopBus_v04"

STALL_ALERT_TEXT = "⚠️ 已完成本机活性自检：目标手超时且未检测到活跃思考/执行信号"
ACTIVE_PROBE_WINDOW_SECONDS = 300  # 5分钟内有对话写入/进程活动即视为正在思考或工作中
STALL_COOLDOWN_SECONDS = 3600
STALL_MAX_ALERTS = 1

# (relative_dir_parts, globs, hand_id, kind)
SCAN_RULES: tuple[tuple[tuple[str, ...], tuple[str, ...], str, str], ...] = (
    (("Trae-工程",), ("*回执*.md", "*交付说明*.md"), "trae", "receipt"),
    (("DSH-运营", "_发件"), ("REPORT-*.md", "*回执*.md"), "dsh", "receipt"),
    (("WorkBuddy-办公",), ("*回执*.md",), "workbuddy", "receipt"),
    (("Antigravity-待接单",), ("TASK-*.md",), "antigravity_brain", "inbox_task"),
)

TASK_ID_RE = re.compile(r"(?<![0-9A-Za-z])TASK-(\d{8}-\d{2,})(?!\d)", re.IGNORECASE)
PKG_ID_RE = re.compile(r"(?<![0-9A-Za-z])PKG-(\d{8}-\d{2,})(?!\d)", re.IGNORECASE)
REPORT_ID_RE = re.compile(r"(?<![0-9A-Za-z])REPORT-(\d{8}-\d{2,})(?!\d)", re.IGNORECASE)


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def now_dt() -> dt.datetime:
    return dt.datetime.now().astimezone()


def now_iso() -> str:
    return now_dt().replace(microsecond=0).isoformat()


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def load_seen_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": "0.4", "updated_at": "", "files": {}, "stale_alerts": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema_version": "0.4", "updated_at": "", "files": {}, "stale_alerts": {}}
    if not isinstance(data, dict):
        return {"schema_version": "0.4", "updated_at": "", "files": {}, "stale_alerts": {}}
    files = data.get("files")
    stale_alerts = data.get("stale_alerts")
    return {
        "schema_version": str(data.get("schema_version") or "0.4"),
        "updated_at": str(data.get("updated_at") or ""),
        "files": files if isinstance(files, dict) else {},
        "stale_alerts": stale_alerts if isinstance(stale_alerts, dict) else {},
    }


def load_ledger_tasks(ledger_path: Path) -> list[dict[str, Any]]:
    if not ledger_path.exists():
        return []
    try:
        raw = ledger_path.read_text(encoding="utf-8")
        if not raw.strip():
            return []
        data = json.loads(raw)
        tasks = data.get("tasks") if isinstance(data, dict) else None
        return tasks if isinstance(tasks, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def run_py(script: Path, args: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def safe_filename_part(value: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", value.strip())
    return cleaned.strip(" ._") or "item"


def extract_summary_lines(path: Path, max_lines: int = 3) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("```") or line.startswith("<!--"):
            continue
        if set(line) <= {"-", "=", "*", "_", " "}:
            continue
        lines.append(line[:180])
        if len(lines) >= max_lines:
            break
    return lines


def match_task_id(path: Path, tasks_by_id: dict[str, dict[str, Any]], tasks: list[dict[str, Any]]) -> str | None:
    name = path.name
    for regex in (TASK_ID_RE, PKG_ID_RE):
        m = regex.search(name)
        if m:
            return f"TASK-{m.group(1)}"

    try:
        snippet = path.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        snippet = ""

    for regex in (TASK_ID_RE, PKG_ID_RE):
        m = regex.search(snippet)
        if m:
            return f"TASK-{m.group(1)}"

    m_rep = REPORT_ID_RE.search(name) or REPORT_ID_RE.search(snippet)
    if m_rep:
        candidate = f"TASK-{m_rep.group(1)}"
        if candidate in tasks_by_id:
            return candidate
        pkg_token = f"PKG-{m_rep.group(1)}"
        for task in tasks:
            for entry in task.get("history", []):
                if pkg_token in str(entry.get("note", "")):
                    return str(task.get("id"))
    return None


def _probe_live_activity(hand_name: str, window_sec: int = ACTIVE_PROBE_WINDOW_SECONDS) -> dict[str, Any]:
    """发超时告警前强制执行本机真实活性探针（0 AI 算力）：
    检查 Antigravity 对话库/脑目录最新写入时间、SDK worker 活跃进程、以及交换区最新写入。
    只要确认目标手仍在深度思考或忙碌工作中，就严禁发误报告警把老板叫过来看电脑。
    """
    now_ts = time.time()
    evidence: list[str] = []
    is_active = False

    # 1. 检查 Antigravity 对话库与日志最新写入（判断是否正在思考/流式输出/调工具）
    user_home = Path.home()
    probe_dirs = [
        user_home / ".gemini" / "antigravity" / "conversations",
        user_home / ".gemini" / "antigravity" / "brain",
    ]
    newest_age: float | None = None
    newest_name = ""
    for pdir in probe_dirs:
        if not pdir.exists():
            continue
        try:
            for item in pdir.iterdir():
                try:
                    mtime = item.stat().st_mtime
                    age = max(0.0, now_ts - mtime)
                    if newest_age is None or age < newest_age:
                        newest_age = age
                        newest_name = item.name
                except OSError:
                    continue
        except OSError:
            continue

    if newest_age is not None and newest_age <= window_sec:
        is_active = True
        evidence.append(f"Antigravity 会话/大脑 {int(newest_age)} 秒前仍有写入（正在思考或执行工具）")
    elif newest_age is not None:
        evidence.append(f"Antigravity 最近写入距今 {int(newest_age // 60)} 分钟")
    else:
        evidence.append("未找到 Antigravity 本地会话文件")

    # 2. 检查是否正在运行 antigravity_sdk_worker 或目标手活跃进程（Windows）
    if os.name == "nt":
        try:
            ps_cmd = (
                "$p = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
                "Where-Object { $_.CommandLine -match 'antigravity_sdk_worker|claude_auto|deepseek_worker' -or $_.Name -match '^(Antigravity|language_server|ollama)' }; "
                "$sdk = @($p | Where-Object { $_.CommandLine -match 'antigravity_sdk_worker|deepseek_worker' }).Count; "
                "$agy = @($p | Where-Object { $_.Name -match '^Antigravity(\\.exe)?$' }).Count; "
                "$ls  = @($p | Where-Object { $_.Name -match '^language_server' }).Count; "
                "Write-Output \"$sdk,$agy,$ls\""
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            parts = (res.stdout or "").strip().split(",")
            if len(parts) == 3:
                sdk_cnt, agy_cnt, ls_cnt = int(parts[0] or 0), int(parts[1] or 0), int(parts[2] or 0)
                if sdk_cnt > 0:
                    is_active = True
                    evidence.append(f"后台仍有 {sdk_cnt} 个 SDK/Worker 进程正在执行")
                evidence.append(f"Antigravity 进程={agy_cnt}，language_server={ls_cnt}")
        except Exception:  # noqa: BLE001
            pass

    # 3. 检查交换区近 5 分钟是否有新产出
    ex_dir = COMPANY_HOME / "_交换区"
    if ex_dir.exists():
        ex_newest: float | None = None
        for f in ex_dir.rglob("*.md"):
            try:
                age = max(0.0, now_ts - f.stat().st_mtime)
                if ex_newest is None or age < ex_newest:
                    ex_newest = age
            except OSError:
                continue
        if ex_newest is not None and ex_newest <= window_sec:
            is_active = True
            evidence.append(f"交换区 {int(ex_newest)} 秒前有新回执写入")

    return {
        "is_active": is_active,
        "hand": hand_name,
        "window_sec": window_sec,
        "evidence": evidence,
    }


def invoke_feishu_notify(
    *,
    config_path: Path,
    event: str,
    task_id: str,
    title: str,
    risk: str,
    status: str,
    owner: str,
    hand: str,
    summary: str,
    dry_run: bool,
) -> tuple[bool, dict[str, Any] | str]:
    cmd = [
        "--config",
        str(config_path),
        "--event",
        event,
        "--task-id",
        task_id,
        "--title",
        title,
        "--risk",
        risk or "L1",
        "--status",
        status,
        "--owner",
        owner,
        "--hand",
        hand,
        "--summary",
        summary,
    ]
    if dry_run:
        cmd.append("--dry-run")
    res = run_py(FEISHU_NOTIFY_SCRIPT, cmd, timeout=20)
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip()
    if dry_run:
        try:
            return True, json.loads(res.stdout)
        except json.JSONDecodeError:
            return True, res.stdout.strip()
    return True, res.stdout.strip()


def update_task_to_review(
    *,
    ledger_path: Path,
    board_path: Path,
    config_path: Path,
    task_id: str,
    note: str,
) -> tuple[bool, str]:
    res = run_py(
        TASK_LEDGER_SCRIPT,
        [
            "--ledger",
            str(ledger_path),
            "--board",
            str(board_path),
            "--config",
            str(config_path),
            "update",
            "--id",
            task_id,
            "--status",
            "review",
            "--note",
            note,
            "--force-disabled-hand",
            "--json",
        ],
        timeout=20,
    )
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip()
    return True, "review"


def write_review_ticket(
    *,
    review_dir: Path,
    receipt_path: Path,
    hand: str,
    task_id: str | None,
    ledger_status: str,
    summary_lines: list[str],
) -> Path:
    review_dir.mkdir(parents=True, exist_ok=True)
    stem_part = safe_filename_part(receipt_path.stem)
    if task_id and task_id.lower() not in stem_part.lower():
        filename = f"REVIEW-{safe_filename_part(task_id)}_{stem_part}.md"
    else:
        filename = f"REVIEW-{stem_part}.md"
    ticket_path = review_dir / filename
    summary_block = "\n".join(f"- {line}" for line in summary_lines) if summary_lines else "- （回执文件为空）"
    content = "\n".join(
        [
            f"# 待验收工单：{task_id or receipt_path.name}",
            "",
            f"- **任务编号**：`{task_id or '未匹配'}`",
            f"- **交付手**：`{hand}`",
            f"- **回执文件**：`{receipt_path}`",
            f"- **台账状态**：`{ledger_status or '未变更'}`",
            f"- **落单时间**：`{now_iso()}`",
            "",
            "## 交付摘要（前 3 行有效内容）",
            summary_block,
            "",
        ]
    )
    atomic_write_text(ticket_path, content)
    return ticket_path


def parse_iso_dt(raw: str | None, fallback_tz: dt.tzinfo | None) -> dt.datetime | None:
    if not raw or not str(raw).strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(raw).strip())
    except ValueError:
        return None
    if parsed.tzinfo is None and fallback_tz is not None:
        parsed = parsed.replace(tzinfo=fallback_tz)
    return parsed


def scan_candidate_files(exchange_dir: Path) -> list[tuple[Path, str, str]]:
    found: dict[Path, tuple[str, str]] = {}
    for rel_parts, patterns, hand_id, kind in SCAN_RULES:
        target_dir = exchange_dir.joinpath(*rel_parts)
        if not target_dir.exists() or not target_dir.is_dir():
            continue
        for pattern in patterns:
            for item in sorted(target_dir.glob(pattern)):
                if item.is_file():
                    resolved = item.resolve()
                    found.setdefault(resolved, (hand_id, kind))
    return [(path, meta[0], meta[1]) for path, meta in sorted(found.items(), key=lambda kv: str(kv[0]))]


def run_sweep(
    *,
    exchange_dir: Path,
    ledger_path: Path,
    board_path: Path,
    config_path: Path,
    state_path: Path,
    review_dir: Path,
    stale_minutes: float,
    dry_run: bool = False,
    init_baseline: bool = False,
    notify_dry_run: bool = False,
) -> tuple[int, dict[str, Any]]:
    state = load_seen_state(state_path)
    seen_files: dict[str, Any] = state["files"]
    stale_alerts: dict[str, Any] = state["stale_alerts"]

    tasks = load_ledger_tasks(ledger_path)
    tasks_by_id = {str(t.get("id")): t for t in tasks if t.get("id")}

    candidates = scan_candidate_files(exchange_dir)
    new_receipts: list[dict[str, Any]] = []
    new_inbox_tasks: list[dict[str, Any]] = []
    stale_detections: list[dict[str, Any]] = []
    errors: list[str] = []
    skipped_files = 0
    state_dirty = False

    for path, hand_id, kind in candidates:
        try:
            st = path.stat()
        except OSError as exc:
            errors.append(f"stat failed for {path}: {exc}")
            continue

        key = str(path)
        prev = seen_files.get(key)
        if (
            isinstance(prev, dict)
            and prev.get("mtime_ns") == st.st_mtime_ns
            and prev.get("size") == st.st_size
        ):
            skipped_files += 1
            continue

        matched_tid = match_task_id(path, tasks_by_id, tasks)
        summary_lines = extract_summary_lines(path, max_lines=3)

        if init_baseline:
            seen_files[key] = {
                "mtime_ns": st.st_mtime_ns,
                "size": st.st_size,
                "kind": kind,
                "hand": hand_id,
                "task_id": matched_tid or "",
                "seen_at": now_iso(),
                "baseline": True,
            }
            state_dirty = True
            if kind == "receipt":
                new_receipts.append({"path": key, "hand": hand_id, "task_id": matched_tid, "baseline": True})
            else:
                new_inbox_tasks.append({"path": key, "hand": hand_id, "task_id": matched_tid, "baseline": True})
            continue

        if kind == "receipt":
            task_obj = tasks_by_id.get(matched_tid or "")
            old_status = str(task_obj.get("status", "")) if task_obj else ""
            new_status = old_status
            task_title = str(task_obj.get("title") or path.stem) if task_obj else path.stem
            task_risk = str(task_obj.get("risk") or "L1") if task_obj else "L1"
            summary_text = (
                f"执行手：{hand_id}\n"
                f"回执文件：{path.name}\n"
                + ("\n".join(f"- {ln}" for ln in summary_lines) if summary_lines else "- （无摘要正文）")
            )

            review_ticket_path: str | None = None
            notify_ok = True
            notify_detail: Any = "dry-run"

            if not dry_run:
                if task_obj and old_status in ("queued", "in_progress"):
                    upd_ok, upd_res = update_task_to_review(
                        ledger_path=ledger_path,
                        board_path=board_path,
                        config_path=config_path,
                        task_id=str(matched_tid),
                        note=f"闭环总线收到 {hand_id} 交付回执：{path.name}",
                    )
                    if upd_ok:
                        new_status = "review"
                        task_obj["status"] = "review"
                    else:
                        errors.append(f"ledger update failed for {matched_tid}: {upd_res}")

                ticket = write_review_ticket(
                    review_dir=review_dir,
                    receipt_path=path,
                    hand=hand_id,
                    task_id=matched_tid,
                    ledger_status=new_status or "untracked",
                    summary_lines=summary_lines,
                )
                review_ticket_path = str(ticket)

                notify_ok, notify_detail = invoke_feishu_notify(
                    config_path=config_path,
                    event="delivered",
                    task_id=matched_tid or path.stem,
                    title=task_title,
                    risk=task_risk,
                    status=new_status or "review",
                    owner="Gemini4Neon",
                    hand=hand_id,
                    summary=summary_text,
                    dry_run=notify_dry_run,
                )
                if not notify_ok:
                    errors.append(f"feishu delivered notify failed for {path.name}: {notify_detail}")

                seen_files[key] = {
                    "mtime_ns": st.st_mtime_ns,
                    "size": st.st_size,
                    "kind": kind,
                    "hand": hand_id,
                    "task_id": matched_tid or "",
                    "review_ticket": review_ticket_path,
                    "notify_ok": notify_ok,
                    "seen_at": now_iso(),
                }
                state_dirty = True

            new_receipts.append(
                {
                    "path": key,
                    "filename": path.name,
                    "hand": hand_id,
                    "task_id": matched_tid,
                    "previous_status": old_status or None,
                    "target_status": "review" if old_status in ("queued", "in_progress") else (old_status or None),
                    "summary_lines": summary_lines,
                    "review_ticket": review_ticket_path,
                    "notify_ok": notify_ok,
                }
            )

        elif kind == "inbox_task":
            task_id = matched_tid or path.stem
            task_obj = tasks_by_id.get(task_id)
            task_title = str(task_obj.get("title") or (summary_lines[0].lstrip("# ") if summary_lines else path.stem)) if task_obj else (
                summary_lines[0].lstrip("# ") if summary_lines else path.stem
            )
            task_risk = str(task_obj.get("risk") or "L1") if task_obj else "L1"
            summary_text = (
                f"待接单工单：{path.name}\n"
                + ("\n".join(f"- {ln}" for ln in summary_lines) if summary_lines else "- （待接单）")
            )

            notify_ok = True
            notify_detail = "dry-run"
            if not dry_run:
                notify_ok, notify_detail = invoke_feishu_notify(
                    config_path=config_path,
                    event="accepted",
                    task_id=task_id,
                    title=task_title,
                    risk=task_risk,
                    status="queued",
                    owner="Gemini4Neon",
                    hand=hand_id,
                    summary=summary_text,
                    dry_run=notify_dry_run,
                )
                if not notify_ok:
                    errors.append(f"feishu accepted notify failed for {path.name}: {notify_detail}")

                seen_files[key] = {
                    "mtime_ns": st.st_mtime_ns,
                    "size": st.st_size,
                    "kind": kind,
                    "hand": hand_id,
                    "task_id": task_id,
                    "notify_ok": notify_ok,
                    "seen_at": now_iso(),
                }
                state_dirty = True

            new_inbox_tasks.append(
                {
                    "path": key,
                    "filename": path.name,
                    "task_id": task_id,
                    "title": task_title,
                    "summary_lines": summary_lines,
                    "notify_ok": notify_ok,
                }
            )

    # SLA Stall Detector
    current_dt = now_dt()
    current_epoch = time.time()
    active_stall_candidates: set[str] = set()

    for task in tasks:
        tid = str(task.get("id") or "")
        status = str(task.get("status") or "")
        if not tid or status not in ("queued", "in_progress"):
            continue
        active_stall_candidates.add(tid)

        ref_ts = task.get("updated_at") or task.get("created_at")
        parsed = parse_iso_dt(ref_ts, current_dt.tzinfo)
        if parsed is None:
            continue

        elapsed_min = (current_dt - parsed).total_seconds() / 60.0
        if elapsed_min < stale_minutes:
            continue

        prev_alert = stale_alerts.get(tid)
        prev_count = 0
        if isinstance(prev_alert, dict):
            prev_ref_ts = str(prev_alert.get("ref_ts") or "")
            if not prev_ref_ts or prev_ref_ts == str(ref_ts):
                prev_count = int(prev_alert.get("alert_count") or 1)
                if prev_count >= STALL_MAX_ALERTS:
                    continue
                last_epoch = float(prev_alert.get("last_alert_epoch") or 0.0)
                if (current_epoch - last_epoch) < STALL_COOLDOWN_SECONDS:
                    continue

        if init_baseline:
            stale_alerts[tid] = {
                "last_alert_epoch": current_epoch,
                "last_alert_at": now_iso(),
                "ref_ts": str(ref_ts),
                "alert_count": STALL_MAX_ALERTS,
                "status": status,
                "elapsed_minutes": round(elapsed_min, 1),
                "baseline": True,
            }
            state_dirty = True
            continue

        hand_name = str(task.get("hand") or "-")
        task_title = str(task.get("title") or tid)
        task_risk = str(task.get("risk") or "L1")

        # 发超时告警前强制执行本机真实活性探针：正在思考/执行中则抑制误报，严禁骚扰老板亲自查看
        probe = _probe_live_activity(hand_name)
        probe_line = "；".join(probe.get("evidence") or ["无探针数据"])
        if probe.get("is_active"):
            stale_detections.append(
                {
                    "task_id": tid,
                    "title": task_title,
                    "hand": hand_name,
                    "status": status,
                    "elapsed_minutes": round(elapsed_min, 1),
                    "suppressed_active": True,
                    "probe_evidence": probe_line,
                    "notify_ok": False,
                }
            )
            continue

        summary_text = (
            f"{STALL_ALERT_TEXT}\n"
            f"本机探针核查：{probe_line}\n"
            f"已静默时长：{int(elapsed_min)} 分钟（SLA 阈值：{stale_minutes:g} 分钟）\n"
            f"最后更新：{ref_ts}\n"
            f"（本任务仅提醒 {STALL_MAX_ALERTS} 次，不再重复刷屏；若已结束请将台账改为 delivered/cancelled）"
        )

        notify_ok = True
        notify_detail: Any = "dry-run"
        if not dry_run:
            notify_ok, notify_detail = invoke_feishu_notify(
                config_path=config_path,
                event="stale",
                task_id=tid,
                title=task_title,
                risk=task_risk,
                status=status,
                owner=str(task.get("owner") or "Gemini4Neon"),
                hand=hand_name,
                summary=summary_text,
                dry_run=notify_dry_run,
            )
            if notify_ok:
                stale_alerts[tid] = {
                    "last_alert_epoch": current_epoch,
                    "last_alert_at": now_iso(),
                    "ref_ts": str(ref_ts),
                    "alert_count": prev_count + 1,
                    "status": status,
                    "elapsed_minutes": round(elapsed_min, 1),
                }
                state_dirty = True
            else:
                errors.append(f"feishu stall alert failed for {tid}: {notify_detail}")

        stale_detections.append(
            {
                "task_id": tid,
                "title": task_title,
                "hand": hand_name,
                "status": status,
                "elapsed_minutes": round(elapsed_min, 1),
                "warning": STALL_ALERT_TEXT,
                "notify_ok": notify_ok,
            }
        )

    # Prune resolved tasks from stale_alerts so rework gets a fresh SLA timer
    if not dry_run:
        stale_keys = [k for k in stale_alerts if k not in active_stall_candidates]
        for k in stale_keys:
            del stale_alerts[k]
            state_dirty = True

    if not dry_run and (state_dirty or init_baseline or not state_path.exists()):
        state["updated_at"] = now_iso()
        atomic_write_json(state_path, state)

    result = {
        "mode": "init_baseline" if init_baseline else ("dry_run" if dry_run else "sweep"),
        "scanned_files": len(candidates),
        "skipped_files": skipped_files,
        "new_receipts": new_receipts,
        "new_inbox_tasks": new_inbox_tasks,
        "stale_tasks": stale_detections,
        "errors": errors,
    }
    exit_code = 1 if errors else 0
    return exit_code, result


def cmd_sweep(args: argparse.Namespace) -> int:
    t0 = time.perf_counter()
    code, result = run_sweep(
        exchange_dir=args.exchange_dir,
        ledger_path=args.ledger,
        board_path=args.board,
        config_path=args.config,
        state_path=args.state,
        review_dir=args.review_dir,
        stale_minutes=args.stale_minutes,
        dry_run=args.dry_run,
        init_baseline=args.init_baseline,
        notify_dry_run=args.dry_run_notify,
    )
    result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"[{result['mode'].upper()}] scanned={result['scanned_files']} "
            f"skipped={result['skipped_files']} receipts={len(result['new_receipts'])} "
            f"inbox={len(result['new_inbox_tasks'])} stale={len(result['stale_tasks'])} "
            f"elapsed={result['elapsed_ms']}ms"
        )
        for item in result["new_receipts"]:
            print(f"  + RECEIPT [{item['hand']}] {item.get('filename') or item['path']} -> task={item.get('task_id') or '-'}")
        for item in result["new_inbox_tasks"]:
            print(f"  + INBOX   {item.get('filename') or item['path']} -> task={item.get('task_id') or '-'}")
        for item in result["stale_tasks"]:
            print(f"  ! STALE   {item['task_id']} ({item['hand']}, {item['elapsed_minutes']}m): {item['warning']}")
        for err in result["errors"]:
            print(f"  [ERROR] {err}", file=sys.stderr)
    return code


def run_dispatch(
    *,
    hand: str,
    title: str,
    pkg_path: Path,
    risk: str,
    config_path: Path,
    ledger_path: Path,
    board_path: Path,
    dry_run: bool,
    notify_dry_run: bool = False,
) -> tuple[int, dict[str, Any]]:
    # 1. Verify hand is enabled via hand_switch.py check <hand>
    chk = run_py(
        HAND_SWITCH_SCRIPT,
        ["--config", str(config_path), "check", hand, "--pool", "hands", "--json"],
        timeout=15,
    )
    if chk.returncode != 0:
        detail = (chk.stderr or chk.stdout).strip()
        return chk.returncode, {
            "dispatched": False,
            "reason": "hand_check_failed",
            "hand": hand,
            "detail": detail,
        }

    # 2. Verify --pkg file exists on disk
    resolved_pkg = pkg_path.expanduser().resolve()
    if not resolved_pkg.exists() or not resolved_pkg.is_file():
        return 2, {
            "dispatched": False,
            "reason": "pkg_missing",
            "hand": hand,
            "pkg": str(resolved_pkg),
            "detail": f"Package file does not exist: {resolved_pkg}",
        }

    summary_text = f"派单目标：{hand}\n工单包：{resolved_pkg}"

    if dry_run:
        ok, ack_payload = invoke_feishu_notify(
            config_path=config_path,
            event="accepted",
            task_id="TASK-DRYRUN-00",
            title=title,
            risk=risk,
            status="queued",
            owner=hand,
            hand=hand,
            summary=summary_text,
            dry_run=True,
        )
        if not ok:
            return 1, {
                "dispatched": False,
                "reason": "ack_preview_failed",
                "detail": ack_payload,
            }
        return 0, {
            "dry_run": True,
            "dispatched": True,
            "hand": hand,
            "title": title,
            "risk": risk,
            "status": "queued",
            "pkg": str(resolved_pkg),
            "ack_payload": ack_payload,
        }

    # 3. Create task in task_ledger.py (--status queued)
    create_res = run_py(
        TASK_LEDGER_SCRIPT,
        [
            "--ledger",
            str(ledger_path),
            "--board",
            str(board_path),
            "--config",
            str(config_path),
            "create",
            "--title",
            title,
            "--risk",
            risk,
            "--owner",
            hand,
            "--hand",
            hand,
            "--status",
            "queued",
            "--source",
            "closed-loop-bus",
            "--note",
            f"工单包: {resolved_pkg}",
            "--json",
        ],
        timeout=20,
    )
    if create_res.returncode != 0:
        return create_res.returncode, {
            "dispatched": False,
            "reason": "ledger_create_failed",
            "detail": (create_res.stderr or create_res.stdout).strip(),
        }

    task_obj = json.loads(create_res.stdout)
    task_id = str(task_obj["id"])

    # 4. Immediately fire feishu_notify.py --event accepted
    notify_ok, notify_detail = invoke_feishu_notify(
        config_path=config_path,
        event="accepted",
        task_id=task_id,
        title=title,
        risk=risk,
        status="queued",
        owner=hand,
        hand=hand,
        summary=summary_text,
        dry_run=notify_dry_run,
    )
    payload = {
        "dry_run": False,
        "dispatched": True,
        "task_id": task_id,
        "hand": hand,
        "title": title,
        "risk": risk,
        "status": "queued",
        "pkg": str(resolved_pkg),
        "ack_sent": notify_ok,
        "ack_detail": notify_detail,
    }
    return (0 if notify_ok else 1), payload


def cmd_dispatch(args: argparse.Namespace) -> int:
    code, payload = run_dispatch(
        hand=args.hand.strip(),
        title=args.title.strip(),
        pkg_path=args.pkg,
        risk=args.risk,
        config_path=args.config,
        ledger_path=args.ledger,
        board_path=args.board,
        dry_run=args.dry_run,
        notify_dry_run=args.dry_run_notify,
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if code == 0 and payload.get("dispatched"):
            prefix = "[DRY-RUN]" if payload.get("dry_run") else "[OK]"
            tid = payload.get("task_id", "TASK-DRYRUN-00")
            print(f"{prefix} Dispatched {tid} -> {payload['hand']} | pkg={payload['pkg']} | ack=accepted")
        else:
            print(f"ERROR: {payload.get('detail') or payload}", file=sys.stderr)
    return code


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _run_ps_command(script: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def query_scheduled_task(task_name: str = SCHEDULED_TASK_NAME) -> dict[str, Any]:
    if os.name != "nt":
        return {"supported": False, "installed": False, "task_name": task_name, "reason": "Windows only"}
    ps_script = f"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$t = Get-ScheduledTask -TaskName {_ps_quote(task_name)} -ErrorAction SilentlyContinue
if (-not $t) {{
    @{{ supported = $true; installed = $false; task_name = {_ps_quote(task_name)} }} | ConvertTo-Json -Compress
    exit 0
}}
$info = Get-ScheduledTaskInfo -TaskName {_ps_quote(task_name)}
$act = $t.Actions | Select-Object -First 1
@{{
    supported   = $true
    installed   = $true
    task_name   = $t.TaskName
    state       = [string]$t.State
    last_run    = if ($info.LastRunTime -and $info.LastRunTime.Year -gt 1900) {{ $info.LastRunTime.ToString('s') }} else {{ '' }}
    last_result = [int]$info.LastTaskResult
    next_run    = if ($info.NextRunTime -and $info.NextRunTime.Year -gt 1900) {{ $info.NextRunTime.ToString('s') }} else {{ '' }}
    execute     = if ($act) {{ [string]$act.Execute }} else {{ '' }}
    arguments   = if ($act) {{ [string]$act.Arguments }} else {{ '' }}
}} | ConvertTo-Json -Compress
"""
    res = _run_ps_command(ps_script, timeout=20)
    if res.returncode != 0:
        return {
            "supported": True,
            "installed": False,
            "task_name": task_name,
            "error": (res.stderr or res.stdout).strip(),
        }
    try:
        data = json.loads(res.stdout.strip() or "{}")
        return data if isinstance(data, dict) else {"supported": True, "installed": False, "task_name": task_name}
    except json.JSONDecodeError:
        return {
            "supported": True,
            "installed": False,
            "task_name": task_name,
            "error": res.stdout.strip(),
        }


def cmd_install_task(args: argparse.Namespace) -> int:
    task_name = SCHEDULED_TASK_NAME
    if args.uninstall:
        current = query_scheduled_task(task_name)
        if not current.get("installed"):
            payload = {"action": "uninstall", "task_name": task_name, "installed": False, "dry_run": args.dry_run, "message": f"计划任务 {task_name} 未安装，无需卸载。"}
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(f"[INFO] {payload['message']}")
            return 0
        if args.dry_run:
            payload = {"action": "uninstall", "task_name": task_name, "installed": True, "dry_run": True, "would_unregister": True}
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(f"[DRY-RUN] 将卸载计划任务：{task_name}")
            return 0
        if os.name != "nt":
            print("ERROR: Windows Scheduled Tasks require Windows.", file=sys.stderr)
            return 2
        res = _run_ps_command(f"Unregister-ScheduledTask -TaskName {_ps_quote(task_name)} -Confirm:$false")
        if res.returncode != 0:
            print(f"ERROR: 卸载失败: {(res.stderr or res.stdout).strip()}", file=sys.stderr)
            return 1
        payload = {"action": "uninstall", "task_name": task_name, "uninstalled": True}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"[OK] 已卸载计划任务：{task_name}")
        return 0

    if args.interval_minutes < 1:
        print("ERROR: --interval-minutes must be >= 1", file=sys.stderr)
        return 2

    bus_script = Path(__file__).resolve()
    vbs_path = RUN_HIDDEN_VBS.resolve()
    if not vbs_path.exists():
        print(f"ERROR: 未找到 run_hidden.vbs：{vbs_path}", file=sys.stderr)
        return 1

    wscript_args = f'//B //Nologo "{vbs_path}" py "{bus_script}" sweep'
    needs_baseline = not args.state.exists()

    if args.dry_run:
        payload = {
            "action": "install",
            "dry_run": True,
            "task_name": task_name,
            "interval_minutes": args.interval_minutes,
            "execute": "wscript.exe",
            "arguments": wscript_args,
            "state_path": str(args.state),
            "would_init_baseline": needs_baseline,
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"[DRY-RUN] 将安装计划任务：{task_name}（每 {args.interval_minutes} 分钟，零弹窗）")
            print(f"  Execute   : wscript.exe")
            print(f"  Arguments : {wscript_args}")
            print(f"  基线初始化 : {'是（bus_seen.json 尚不存在）' if needs_baseline else '否（已存在）'}")
        return 0

    if os.name != "nt":
        print("ERROR: Windows Scheduled Tasks require Windows.", file=sys.stderr)
        return 2

    baseline_result: dict[str, Any] | None = None
    if needs_baseline:
        b_code, baseline_result = run_sweep(
            exchange_dir=args.exchange_dir,
            ledger_path=args.ledger,
            board_path=args.board,
            config_path=args.config,
            state_path=args.state,
            review_dir=args.review_dir,
            stale_minutes=args.stale_minutes,
            dry_run=False,
            init_baseline=True,
            notify_dry_run=False,
        )
        if b_code != 0:
            print(f"ERROR: 初始化基线失败：{baseline_result.get('errors')}", file=sys.stderr)
            return b_code

    desc = f"智能体公司闭环回执与超时检测总线（每 {args.interval_minutes} 分钟经 wscript + run_hidden.vbs 静默运行 py closed_loop_bus.py sweep，0 AI 算力）"
    ps_script = f"""
$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument {_ps_quote(wscript_args)}
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes {int(args.interval_minutes)}) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName {_ps_quote(task_name)} -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description {_ps_quote(desc)} -Force | Out-Null
"""
    res = _run_ps_command(ps_script, timeout=30)
    if res.returncode != 0:
        print(f"ERROR: 注册计划任务失败: {(res.stderr or res.stdout).strip()}", file=sys.stderr)
        return 1

    payload = {
        "action": "install",
        "dry_run": False,
        "task_name": task_name,
        "interval_minutes": args.interval_minutes,
        "execute": "wscript.exe",
        "arguments": wscript_args,
        "state_path": str(args.state),
        "baseline_initialized": needs_baseline,
        "baseline_summary": baseline_result,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[OK] 已安装计划任务：{task_name}（每 {args.interval_minutes} 分钟，wscript + run_hidden.vbs 零弹窗，0 AI 算力）")
        print(f"总线脚本：{bus_script}")
        print(f"基线状态：{args.state}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    task_info = query_scheduled_task(SCHEDULED_TASK_NAME)
    state_exists = args.state.exists()
    state = load_seen_state(args.state)
    files_map = state.get("files") if isinstance(state.get("files"), dict) else {}
    stale_map = state.get("stale_alerts") if isinstance(state.get("stale_alerts"), dict) else {}
    payload = {
        "scheduled_task": task_info,
        "bus_seen": {
            "path": str(args.state),
            "exists": state_exists,
            "schema_version": state.get("schema_version", "0.4"),
            "updated_at": state.get("updated_at", ""),
            "tracked_files_count": len(files_map),
            "stale_alerts_count": len(stale_map),
            "stale_task_ids": sorted(stale_map.keys()),
        },
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if task_info.get("installed"):
            print(
                f"计划任务：{task_info.get('task_name')} | 状态：{task_info.get('state')} | "
                f"上次运行：{task_info.get('last_run') or '-'} (result={task_info.get('last_result')}) | "
                f"下次运行：{task_info.get('next_run') or '-'}"
            )
        else:
            print(f"计划任务：{SCHEDULED_TASK_NAME} 未安装")
        print(
            f"bus_seen.json：exists={state_exists} | tracked_files={len(files_map)} | "
            f"stale_alerts={len(stale_map)} | updated_at={state.get('updated_at') or '-'}"
        )
        print(f"状态文件路径：{args.state}")
    return 0


def run_self_test() -> int:
    checks: list[tuple[str, bool, str]] = []

    with tempfile.TemporaryDirectory(prefix="closed_loop_bus_test_") as tmp:
        root = Path(tmp)
        cfg_path = root / "company_config.json"
        ledger_path = root / "_同步" / "tasks_v03.json"
        board_path = root / "04_工作面" / "board.md"
        state_path = root / "_同步" / "bus_seen.json"
        exchange_dir = root / "_交换区"
        review_dir = exchange_dir / "Antigravity-待验收"

        trae_dir = exchange_dir / "Trae-工程"
        dsh_out_dir = exchange_dir / "DSH-运营" / "_发件"
        wb_dir = exchange_dir / "WorkBuddy-办公"
        inbox_dir = exchange_dir / "Antigravity-待接单"
        for d in (trae_dir, dsh_out_dir, wb_dir, inbox_dir, ledger_path.parent, board_path.parent):
            d.mkdir(parents=True, exist_ok=True)

        cfg_data = {
            "feishu_webhook_url": "",
            "feishu_secret": "",
            "hands": {
                "trae": {"enabled": True, "label": "Trae", "exchange_dir": str(trae_dir)},
                "dsh": {"enabled": True, "label": "DSH", "exchange_dir": str(exchange_dir / "DSH-运营")},
                "grok_free": {"enabled": False, "label": "Grok", "exchange_dir": str(exchange_dir / "Grok-顾问")},
            },
        }
        atomic_write_json(cfg_path, cfg_data)

        now = now_dt()
        recent_iso = (now - dt.timedelta(minutes=5)).replace(microsecond=0).isoformat()
        stale_iso = (now - dt.timedelta(minutes=45)).replace(microsecond=0).isoformat()
        old_closed_iso = (now - dt.timedelta(minutes=120)).replace(microsecond=0).isoformat()

        ledger_data = {
            "schema_version": "0.3",
            "updated_at": now_iso(),
            "tasks": [
                {
                    "id": "TASK-20261209-01",
                    "title": "Trae 测试交付任务",
                    "risk": "L1",
                    "status": "in_progress",
                    "owner": "trae",
                    "hand": "trae",
                    "rework_rounds": 0,
                    "checklist": [],
                    "created_at": recent_iso,
                    "updated_at": recent_iso,
                    "history": [],
                },
                {
                    "id": "TASK-20261209-02",
                    "title": "DSH 超时测试任务",
                    "risk": "L2",
                    "status": "queued",
                    "owner": "dsh",
                    "hand": "dsh",
                    "rework_rounds": 0,
                    "checklist": [],
                    "created_at": stale_iso,
                    "updated_at": stale_iso,
                    "history": [],
                },
                {
                    "id": "TASK-20261209-03",
                    "title": "已交付历史任务",
                    "risk": "L1",
                    "status": "delivered",
                    "owner": "trae",
                    "hand": "trae",
                    "rework_rounds": 0,
                    "checklist": [],
                    "created_at": old_closed_iso,
                    "updated_at": old_closed_iso,
                    "history": [],
                },
            ],
        }
        atomic_write_json(ledger_path, ledger_data)

        pkg_file = trae_dir / "PKG-20261209-01_测试派单包.md"
        pkg_file.write_text("# 测试派单包\n执行验证。\n", encoding="utf-8")

        # (a1) dispatch --dry-run valid hand + existing pkg
        d_code, d_res = run_dispatch(
            hand="trae",
            title="闭环派单自测",
            pkg_path=pkg_file,
            risk="L1",
            config_path=cfg_path,
            ledger_path=ledger_path,
            board_path=board_path,
            dry_run=True,
        )
        ack_ok = isinstance(d_res.get("ack_payload"), dict) and d_res["ack_payload"].get("msg_type") == "interactive"
        checks.append(("dispatch_dry_run_ok", d_code == 0 and bool(d_res.get("dispatched")) and ack_ok, f"code={d_code}"))

        # (a2) dispatch --dry-run missing pkg -> rejected
        m_code, m_res = run_dispatch(
            hand="trae",
            title="缺失工单包测试",
            pkg_path=trae_dir / "DOES_NOT_EXIST.md",
            risk="L1",
            config_path=cfg_path,
            ledger_path=ledger_path,
            board_path=board_path,
            dry_run=True,
        )
        checks.append(("dispatch_missing_pkg_rejected", m_code != 0 and m_res.get("reason") == "pkg_missing", f"code={m_code}"))

        # (a3) dispatch --dry-run disabled hand -> rejected
        dis_code, dis_res = run_dispatch(
            hand="grok_free",
            title="禁用手测试",
            pkg_path=pkg_file,
            risk="L1",
            config_path=cfg_path,
            ledger_path=ledger_path,
            board_path=board_path,
            dry_run=True,
        )
        checks.append(("dispatch_disabled_hand_rejected", dis_code == 3, f"code={dis_code}"))

        # (b1) Create synthetic receipt + inbox task
        receipt_file = trae_dir / "PKG-20261209-01_交付回执.md"
        receipt_file.write_text(
            "# 交付回执：TASK-20261209-01\n\n---\n第一行结论：已完成。\n第二行结论：测试全绿。\n第三行结论：请验收。\n",
            encoding="utf-8",
        )
        inbox_file = inbox_dir / "TASK-20261209-04.md"
        inbox_file.write_text("# 新待接单任务\n请处理。\n", encoding="utf-8")

        s1_code, s1_res = run_sweep(
            exchange_dir=exchange_dir,
            ledger_path=ledger_path,
            board_path=board_path,
            config_path=cfg_path,
            state_path=state_path,
            review_dir=review_dir,
            stale_minutes=20.0,
            dry_run=True,
        )
        r_list = s1_res.get("new_receipts", [])
        stale_list = s1_res.get("stale_tasks", [])
        inbox_list = s1_res.get("new_inbox_tasks", [])
        ok_b1 = (
            s1_code == 0
            and len(r_list) == 1
            and r_list[0].get("task_id") == "TASK-20261209-01"
            and len(r_list[0].get("summary_lines", [])) == 3
            and len(inbox_list) == 1
            and len(stale_list) == 1
            and stale_list[0].get("task_id") == "TASK-20261209-02"
            and not state_path.exists()
        )
        checks.append(("sweep_dry_run_detects_all", ok_b1, f"receipts={len(r_list)} inbox={len(inbox_list)} stale={len(stale_list)}"))

        # (b2) Real sweep in isolated temp dir (with notify_dry_run=True) -> updates ledger, writes review ticket, persists bus_seen.json
        s2_code, s2_res = run_sweep(
            exchange_dir=exchange_dir,
            ledger_path=ledger_path,
            board_path=board_path,
            config_path=cfg_path,
            state_path=state_path,
            review_dir=review_dir,
            stale_minutes=20.0,
            dry_run=False,
            init_baseline=False,
            notify_dry_run=True,
        )
        updated_tasks = {t["id"]: t for t in load_ledger_tasks(ledger_path)}
        review_tickets = list(review_dir.glob("REVIEW-*.md")) if review_dir.exists() else []
        ok_b2 = (
            s2_code == 0
            and updated_tasks["TASK-20261209-01"]["status"] == "review"
            and len(review_tickets) == 1
            and state_path.exists()
        )
        checks.append(("sweep_updates_ledger_and_ticket", ok_b2, f"status={updated_tasks['TASK-20261209-01']['status']} tickets={len(review_tickets)}"))

        # (b3) Second sweep respects idempotency (0 receipts, 0 inbox, 0 stale alerts)
        s3_code, s3_res = run_sweep(
            exchange_dir=exchange_dir,
            ledger_path=ledger_path,
            board_path=board_path,
            config_path=cfg_path,
            state_path=state_path,
            review_dir=review_dir,
            stale_minutes=20.0,
            dry_run=True,
        )
        ok_b3 = (
            s3_code == 0
            and len(s3_res.get("new_receipts", [])) == 0
            and len(s3_res.get("new_inbox_tasks", [])) == 0
            and len(s3_res.get("stale_tasks", [])) == 0
            and s3_res.get("skipped_files") == 2
        )
        checks.append(("sweep_second_run_idempotent", ok_b3, f"skipped={s3_res.get('skipped_files')}"))

        # (b4) Modified / re-delivered receipt triggers again
        receipt_file.write_text(
            receipt_file.read_text(encoding="utf-8") + "第四行补充：已重新交付。\n",
            encoding="utf-8",
        )
        s4_code, s4_res = run_sweep(
            exchange_dir=exchange_dir,
            ledger_path=ledger_path,
            board_path=board_path,
            config_path=cfg_path,
            state_path=state_path,
            review_dir=review_dir,
            stale_minutes=20.0,
            dry_run=True,
        )
        ok_b4 = s4_code == 0 and len(s4_res.get("new_receipts", [])) == 1
        checks.append(("sweep_retriggers_on_modified_file", ok_b4, f"receipts={len(s4_res.get('new_receipts', []))}"))

        # (b5) Even after cooldown expires, capped stale task does NOT spam again
        st_data = load_seen_state(state_path)
        if "TASK-20261209-02" in st_data["stale_alerts"]:
            st_data["stale_alerts"]["TASK-20261209-02"]["last_alert_epoch"] = 0.0
            atomic_write_json(state_path, st_data)
        s5_code, s5_res = run_sweep(
            exchange_dir=exchange_dir,
            ledger_path=ledger_path,
            board_path=board_path,
            config_path=cfg_path,
            state_path=state_path,
            review_dir=review_dir,
            stale_minutes=20.0,
            dry_run=True,
        )
        ok_b5 = s5_code == 0 and len(s5_res.get("stale_tasks", [])) == 0
        checks.append(("sweep_stall_alert_capped_no_spam", ok_b5, f"stale={len(s5_res.get('stale_tasks', []))}"))

    all_ok = True
    for name, ok, detail in checks:
        all_ok = all_ok and ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    print("RESULT:", "PASS" if all_ok else "FAIL")
    return 0 if all_ok else 1


def build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--config", type=Path, default=argparse.SUPPRESS, help="Company config JSON path")
    shared.add_argument("--ledger", type=Path, default=argparse.SUPPRESS, help="Task ledger JSON path")
    shared.add_argument("--board", type=Path, default=argparse.SUPPRESS, help="Task board markdown path")

    parser = argparse.ArgumentParser(description="v0.4 Deterministic Closed-Loop ACK & Receipt Bus")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="Company config JSON path")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER_PATH, help="Task ledger JSON path")
    parser.add_argument("--board", type=Path, default=DEFAULT_BOARD_PATH, help="Task board markdown path")
    parser.add_argument("--self-test", action="store_true", help="Run isolated temp-dir end-to-end self-test")

    sub = parser.add_subparsers(dest="command", required=False)

    p_sweep = sub.add_parser("sweep", parents=[shared], help="Scan exchange dirs, emit ACKs/receipts, check SLA stalls")
    p_sweep.add_argument("--exchange-dir", type=Path, default=DEFAULT_EXCHANGE_DIR, help="Root _交换区 directory")
    p_sweep.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH, help="Idempotent state bus_seen.json path")
    p_sweep.add_argument(
        "--review-dir",
        type=Path,
        default=DEFAULT_EXCHANGE_DIR / "Antigravity-待验收",
        help="Output directory for review tickets",
    )
    p_sweep.add_argument("--stale-minutes", type=float, default=20.0, help="SLA stall threshold in minutes")
    p_sweep.add_argument("--init-baseline", action="store_true", help="Seed bus_seen.json with existing historical files")
    p_sweep.add_argument("--dry-run", action="store_true", help="Preview detections without mutating state or notifying")
    p_sweep.add_argument("--dry-run-notify", action="store_true", help="Mutate state locally but dry-run Feishu notifications")
    p_sweep.add_argument("--json", action="store_true", help="Output JSON")
    p_sweep.set_defaults(func=cmd_sweep)

    p_dispatch = sub.add_parser("dispatch", parents=[shared], help="Validate hand + pkg, register queued task, emit ACK")
    p_dispatch.add_argument("--hand", required=True, help="Target hand ID")
    p_dispatch.add_argument("--title", required=True, help="Task title")
    p_dispatch.add_argument("--pkg", type=Path, required=True, help="Path to task package file on disk")
    p_dispatch.add_argument("--risk", choices=("L1", "L2", "L3"), default="L1", help="Risk level")
    p_dispatch.add_argument("--dry-run", action="store_true", help="Validate and preview ACK without mutating ledger")
    p_dispatch.add_argument("--dry-run-notify", action="store_true", help="Register task but dry-run Feishu ACK")
    p_dispatch.add_argument("--json", action="store_true", help="Output JSON")
    p_dispatch.set_defaults(func=cmd_dispatch)

    p_install = sub.add_parser(
        "install-task",
        parents=[shared],
        help="Register/uninstall Windows hidden Scheduled Task via wscript + run_hidden.vbs",
    )
    p_install.add_argument("--interval-minutes", type=int, default=2, help="Sweep interval in minutes (default: 2)")
    p_install.add_argument("--uninstall", action="store_true", help="Unregister the scheduled task")
    p_install.add_argument("--exchange-dir", type=Path, default=DEFAULT_EXCHANGE_DIR, help="Root _交换区 directory")
    p_install.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH, help="Idempotent state bus_seen.json path")
    p_install.add_argument(
        "--review-dir",
        type=Path,
        default=DEFAULT_EXCHANGE_DIR / "Antigravity-待验收",
        help="Output directory for review tickets",
    )
    p_install.add_argument("--stale-minutes", type=float, default=20.0, help="SLA stall threshold in minutes")
    p_install.add_argument("--dry-run", action="store_true", help="Preview scheduled task action without mutating system")
    p_install.add_argument("--json", action="store_true", help="Output JSON")
    p_install.set_defaults(func=cmd_install_task)

    p_status = sub.add_parser("status", help="Query scheduled task status and bus_seen.json summary")
    p_status.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH, help="Idempotent state bus_seen.json path")
    p_status.add_argument("--json", action="store_true", help="Output JSON")
    p_status.set_defaults(func=cmd_status)

    p_test = sub.add_parser("self-test", help="Run isolated temp-dir end-to-end self-test")
    p_test.set_defaults(func=lambda _args: run_self_test())

    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()
    if args.self_test:
        return run_self_test()
    if not getattr(args, "command", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
