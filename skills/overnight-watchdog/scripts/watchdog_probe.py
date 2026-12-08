#!/usr/bin/env python3
"""
Overnight Watchdog Probe & Audit CLI (Python 3.11+, stdlib only).

Deterministic Tier-0 helper for long-running overnight batch tasks:
- `probe`: inspect task-dir & optional log-file, detect stalls or repetitive
  log loops, enforce anti-livelock intervention caps and KILL switches.
- `record-intervention`: log a watchdog restart/kill intervention and reset the
  stall window for the newly spawned worker.
- `audit`: compare task-dir against an expected manifest and export missing/empty
  items for a clean final patch pass.
- `prompt`: generate ready-to-paste Chinese Worker & Watchdog prompts.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_STATE_FILENAME = ".watchdog_state.json"
DEFAULT_KILL_FILENAME = "KILL"
MIN_LOOP_TAIL_LINES = 10
LOOP_DUPLICATE_RATIO_THRESHOLD = 0.65
LOOP_TOP_COUNT_MIN = 4

_ISO_TS_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?"
)
_TIME_RE = re.compile(r"\b\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\b")
_RETRY_RE = re.compile(
    r"\b(?:attempt|retry|retrying|try|iteration|iter)\s*[#:=]?\s*\d+\b",
    re.IGNORECASE,
)
_PID_RE = re.compile(r"\bpid\s*[=:]\s*\d+\b", re.IGNORECASE)
_DURATION_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:ms|s|sec|secs|seconds|m|min|mins)\b",
    re.IGNORECASE,
)
_HEX_RE = re.compile(r"\b0x[0-9a-f]+\b", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")


def configure_stdio() -> None:
    """Configure UTF-8 output safely on Windows PowerShell 5.1."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write_text(target: Path, content: str) -> None:
    """Write UTF-8 text (no BOM) atomically via a temp file + os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = f".watchdog_tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"
    tmp_path = target.parent / tmp_name
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    """Serialize JSON with UTF-8 indentation and persist atomically."""
    atomic_write_text(target, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def load_state(state_path: Path) -> dict[str, Any] | None:
    """Load state JSON if it exists, otherwise return None."""
    if not state_path.exists():
        return None
    raw = state_path.read_text(encoding="utf-8-sig")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid state file format (expected JSON object): {state_path}")
    return data


def _default_state(task_dir: Path | None = None) -> dict[str, Any]:
    now = utc_now_iso()
    return {
        "version": 1,
        "task_dir": str(task_dir) if task_dir is not None else None,
        "created_at": now,
        "updated_at": now,
        "probe_count": 0,
        "consecutive_stalls": 0,
        "interventions": 0,
        "intervention_history": [],
        "last_snapshot": None,
        "last_verdict": None,
    }


def normalize_log_line(line: str) -> str:
    """Normalize volatile timestamps, retry counts, PIDs, and durations."""
    text = line.strip()
    text = _ISO_TS_RE.sub("<TS>", text)
    text = _TIME_RE.sub("<TIME>", text)
    text = _RETRY_RE.sub("<RETRY>", text)
    text = _PID_RE.sub("pid=<N>", text)
    text = _DURATION_RE.sub("<DUR>", text)
    text = _HEX_RE.sub("<HEX>", text)
    text = _WHITESPACE_RE.sub(" ", text).strip().lower()
    return text


def inspect_log_file(log_path: Path | None, tail_lines: int) -> dict[str, Any]:
    """Read line count, byte size, tail lines, and detect repetitive tail loops."""
    if log_path is None or not log_path.exists() or not log_path.is_file():
        return {
            "exists": False,
            "path": str(log_path) if log_path is not None else None,
            "bytes": 0,
            "lines": 0,
            "tail": [],
            "repetitive_loop": False,
            "loop_details": None,
        }

    byte_size = log_path.stat().st_size
    content = log_path.read_text(encoding="utf-8", errors="replace")
    all_lines = content.splitlines()
    line_count = len(all_lines)
    tail_window = all_lines[-max(tail_lines, 1) :] if all_lines else []

    non_empty_tail = [ln for ln in tail_window if ln.strip()]
    normalized = [normalize_log_line(ln) for ln in non_empty_tail]

    repetitive_loop = False
    loop_details: dict[str, Any] | None = None

    if len(normalized) >= MIN_LOOP_TAIL_LINES:
        counts = Counter(normalized)
        most_common_line, top_count = counts.most_common(1)[0]
        unique_count = len(counts)
        total_tail = len(normalized)
        duplicate_ratio = (total_tail - unique_count) / total_tail

        if duplicate_ratio >= LOOP_DUPLICATE_RATIO_THRESHOLD and top_count >= LOOP_TOP_COUNT_MIN:
            repetitive_loop = True
            loop_details = {
                "inspected_non_empty_tail": total_tail,
                "unique_normalized_lines": unique_count,
                "duplicate_ratio": round(duplicate_ratio, 3),
                "top_pattern": most_common_line,
                "top_pattern_count": top_count,
            }

    return {
        "exists": True,
        "path": str(log_path),
        "bytes": byte_size,
        "lines": line_count,
        "tail": tail_window,
        "repetitive_loop": repetitive_loop,
        "loop_details": loop_details,
    }


def scan_task_dir(task_dir: Path, state_path: Path) -> dict[str, Any]:
    """Recursively count non-empty files, empty files, total bytes, and latest mtime."""
    resolved_state = state_path.resolve()
    non_empty_files = 0
    empty_files = 0
    total_bytes = 0
    latest_mtime: float | None = None

    for root, dirs, files in os.walk(task_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".watchdog")]
        root_path = Path(root)
        for fname in files:
            if fname.startswith(".watchdog"):
                continue
            fpath = root_path / fname
            try:
                if fpath.resolve() == resolved_state:
                    continue
                stat = fpath.stat()
            except OSError:
                continue

            size = stat.st_size
            total_bytes += size
            if size > 0:
                non_empty_files += 1
            else:
                empty_files += 1

            if latest_mtime is None or stat.st_mtime > latest_mtime:
                latest_mtime = stat.st_mtime

    latest_mtime_utc = (
        datetime.fromtimestamp(latest_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if latest_mtime is not None
        else None
    )

    return {
        "non_empty_files": non_empty_files,
        "empty_files": empty_files,
        "total_bytes": total_bytes,
        "latest_mtime": latest_mtime,
        "latest_mtime_utc": latest_mtime_utc,
    }


def run_probe(args: argparse.Namespace) -> dict[str, Any]:
    """Execute the `probe` subcommand and return structured verdict data."""
    task_dir = Path(args.task_dir)
    if not task_dir.exists() or not task_dir.is_dir():
        raise FileNotFoundError(f"--task-dir does not exist or is not a directory: {task_dir}")

    state_path = Path(args.state) if args.state else (task_dir / DEFAULT_STATE_FILENAME)
    kill_path = Path(args.kill_file) if args.kill_file else (task_dir / DEFAULT_KILL_FILENAME)
    log_path = Path(args.log_file) if args.log_file else None

    existing_state = load_state(state_path)
    interventions = int(existing_state.get("interventions", 0)) if existing_state else 0
    consecutive_stalls = int(existing_state.get("consecutive_stalls", 0)) if existing_state else 0

    if kill_path.exists():
        return {
            "verdict": "KILL_SWITCH_ACTIVE",
            "reason": f"Kill switch file detected at {kill_path}. Stop immediately and do not restart worker.",
            "task_dir": str(task_dir),
            "state_file": str(state_path),
            "kill_file": str(kill_path),
            "kill_switch_active": True,
            "interventions": interventions,
            "max_interventions": args.max_interventions,
            "consecutive_stalls": consecutive_stalls,
            "stall_threshold": args.stall_threshold,
        }

    dir_metrics = scan_task_dir(task_dir, state_path)
    log_info = inspect_log_file(log_path, args.tail_lines)
    repetitive_loop = bool(log_info["repetitive_loop"])

    current_snapshot = {
        "non_empty_files": dir_metrics["non_empty_files"],
        "empty_files": dir_metrics["empty_files"],
        "total_bytes": dir_metrics["total_bytes"],
        "latest_mtime": dir_metrics["latest_mtime"],
        "latest_mtime_utc": dir_metrics["latest_mtime_utc"],
        "log_file": str(log_path) if log_path is not None else None,
        "log_lines": log_info["lines"],
        "log_bytes": log_info["bytes"],
    }

    state = existing_state if existing_state is not None else _default_state(task_dir)
    prev_snapshot = state.get("last_snapshot")
    is_baseline = prev_snapshot is None

    progress_reasons: list[str] = []
    progress = False

    if is_baseline:
        if repetitive_loop:
            consecutive_stalls += 1
        else:
            consecutive_stalls = 0
    else:
        prev_non_empty = int(prev_snapshot.get("non_empty_files", 0))
        prev_bytes = int(prev_snapshot.get("total_bytes", 0))
        prev_log_lines = int(prev_snapshot.get("log_lines", 0))

        if current_snapshot["non_empty_files"] > prev_non_empty:
            progress_reasons.append(
                f"non_empty_files increased ({prev_non_empty} -> {current_snapshot['non_empty_files']})"
            )
        if current_snapshot["total_bytes"] > prev_bytes:
            progress_reasons.append(
                f"total_bytes increased ({prev_bytes} -> {current_snapshot['total_bytes']})"
            )
        if current_snapshot["log_lines"] > prev_log_lines and not repetitive_loop:
            progress_reasons.append(
                f"log_lines increased ({prev_log_lines} -> {current_snapshot['log_lines']})"
            )

        progress = bool(progress_reasons) and (not repetitive_loop)
        if progress:
            consecutive_stalls = 0
        else:
            consecutive_stalls += 1

    if is_baseline and not repetitive_loop:
        verdict = "BASELINE_CREATED"
        reason = "Initial baseline snapshot recorded."
    elif progress:
        verdict = "PROGRESSING"
        reason = "; ".join(progress_reasons)
    elif consecutive_stalls >= args.stall_threshold or repetitive_loop:
        if interventions >= args.max_interventions:
            verdict = "YIELD_ANTI_LIVELOCK"
            reason = (
                f"Anti-livelock limit reached (interventions={interventions} >= "
                f"max_interventions={args.max_interventions}). Inspect new process health; "
                "if harmless, let it run instead of killing/restarting repeatedly."
            )
        else:
            verdict = "INTERVENE_SUGGESTED"
            if repetitive_loop:
                reason = (
                    "Repetitive log loop detected in log tail. Diagnose root cause, "
                    "stop/restart worker if stuck, and call `record-intervention`."
                )
            else:
                reason = (
                    f"No progress for {consecutive_stalls} consecutive probes "
                    f"(threshold={args.stall_threshold}). Diagnose worker process, "
                    "restart if deadlocked, and call `record-intervention`."
                )
    else:
        verdict = "RETRYING_OBSERVE"
        reason = (
            f"No measurable output change yet (consecutive_stalls={consecutive_stalls}/"
            f"{args.stall_threshold}). Likely normal retry or slow download; do not interrupt yet."
        )

    state["task_dir"] = str(task_dir)
    state["updated_at"] = utc_now_iso()
    state["probe_count"] = int(state.get("probe_count", 0)) + 1
    state["consecutive_stalls"] = consecutive_stalls
    state["interventions"] = interventions
    state["last_snapshot"] = current_snapshot
    state["last_verdict"] = verdict
    atomic_write_json(state_path, state)

    return {
        "verdict": verdict,
        "reason": reason,
        "task_dir": str(task_dir),
        "state_file": str(state_path),
        "kill_file": str(kill_path),
        "kill_switch_active": False,
        "is_baseline": is_baseline,
        "progress": progress,
        "repetitive_loop": repetitive_loop,
        "consecutive_stalls": consecutive_stalls,
        "stall_threshold": args.stall_threshold,
        "interventions": interventions,
        "max_interventions": args.max_interventions,
        "snapshot": current_snapshot,
        "log": {
            "exists": log_info["exists"],
            "lines": log_info["lines"],
            "bytes": log_info["bytes"],
            "repetitive_loop": repetitive_loop,
            "loop_details": log_info["loop_details"],
            "tail": log_info["tail"],
        },
    }


def run_record_intervention(args: argparse.Namespace) -> dict[str, Any]:
    """Execute `record-intervention` to increment interventions and reset stall counter."""
    state_path = Path(args.state)
    state = load_state(state_path)
    if state is None:
        state = _default_state()

    interventions = int(state.get("interventions", 0)) + 1
    history = state.get("intervention_history")
    if not isinstance(history, list):
        history = []

    entry = {
        "timestamp": utc_now_iso(),
        "reason": args.reason,
        "killed_pid": args.killed_pid,
    }
    history.append(entry)

    state["interventions"] = interventions
    state["intervention_history"] = history
    state["consecutive_stalls"] = 0
    state["updated_at"] = entry["timestamp"]
    atomic_write_json(state_path, state)

    return {
        "status": "RECORDED",
        "state_file": str(state_path),
        "interventions": interventions,
        "consecutive_stalls": 0,
        "entry": entry,
    }


def parse_manifest(manifest_path: Path) -> list[str]:
    """Parse manifest file, ignoring blank lines and `#` comments, preserving order."""
    if not manifest_path.exists() or not manifest_path.is_file():
        raise FileNotFoundError(f"--manifest file not found: {manifest_path}")

    items: list[str] = []
    seen: set[str] = set()
    for raw_line in manifest_path.read_text(encoding="utf-8-sig").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        normalized = stripped.replace("\\", "/")
        if normalized not in seen:
            seen.add(normalized)
            items.append(normalized)
    return items


def run_audit(args: argparse.Namespace) -> dict[str, Any]:
    """Execute `audit` to classify manifest items as present, empty, or missing."""
    task_dir = Path(args.task_dir)
    if not task_dir.exists() or not task_dir.is_dir():
        raise FileNotFoundError(f"--task-dir does not exist or is not a directory: {task_dir}")

    manifest_path = Path(args.manifest)
    expected_items = parse_manifest(manifest_path)

    present: list[str] = []
    empty: list[str] = []
    missing: list[str] = []

    for rel in expected_items:
        rel_parts = [p for p in rel.split("/") if p and p != "."]
        if not rel_parts or any(p == ".." for p in rel_parts):
            missing.append(rel)
            continue
        target = task_dir.joinpath(*rel_parts)
        if target.exists() and target.is_file():
            if target.stat().st_size > 0:
                present.append(rel)
            else:
                empty.append(rel)
        else:
            missing.append(rel)

    total = len(expected_items)
    completion_pct = round((len(present) / total * 100.0), 2) if total > 0 else 100.0

    out_path_str: str | None = None
    if args.out:
        out_path = Path(args.out)
        lines: list[str] = []
        if missing or empty:
            lines.append("# Incomplete items from overnight watchdog audit")
            if missing:
                lines.append("# [missing]")
                lines.extend(missing)
            if empty:
                lines.append("# [empty 0-byte]")
                lines.extend(empty)
        else:
            lines.append("# All manifest items are present and non-empty (100%).")
        atomic_write_text(out_path, "\n".join(lines) + "\n")
        out_path_str = str(out_path)

    return {
        "task_dir": str(task_dir),
        "manifest": str(manifest_path),
        "total": total,
        "present_count": len(present),
        "empty_count": len(empty),
        "missing_count": len(missing),
        "completion_pct": completion_pct,
        "present": present,
        "empty": empty,
        "missing": missing,
        "out_file": out_path_str,
    }


def render_prompts(args: argparse.Namespace) -> str:
    """Render ready-to-paste Worker & Watchdog Chinese prompts."""
    worker = args.worker
    watchdog = args.watchdog
    task = args.task
    checks = args.checks
    interval_min = args.interval_min
    task_dir = args.task_dir

    worker_prompt = f"""【角色：{worker} 过夜批处理执行手】
你的任务：{task}
工作目录：{task_dir}

请严格遵守以下执行规范：
1. **清单驱动与幂等执行**：
   - 严格按任务清单逐项处理。每处理一项前先检查目标文件是否已存在且大小 > 0 字节；若已存在且非空，直接跳过（Skip），绝不重复下载或覆盖已完成成果。
   - 若生成了 0 字节空文件或临时残缺文件，立即清理后再重试，避免假完成。
2. **日志可见**：
   - 将简洁清晰的行级进度持续写入固定日志文件（例如 `{task_dir}/worker.log`），每条包含当前条目编号/名称、状态（SKIP/OK/FAIL）与简要原因，便于看门狗探针检测。
   - 单条失败最多重试 2-3 次，失败后记录 `[FAIL]` 并继续下一条，严禁死循环刷屏重试卡住整夜进度。
3. **目标设定（90% 过夜原则）**：
   - 目标是在夜间稳妥完成 >= 90% 的主干条目；个别顽固/受限条目记录失败即可，留待次日用缺口清单一次性补齐。
4. **总闸响应**：
   - 若检测到 `{task_dir}/KILL` 文件存在，立即保存当前状态并优雅退出，不再发起新任务。"""

    watchdog_prompt = f"""【角色：{watchdog} 低频定时看门狗（共巡检 {checks} 次，每 {interval_min} 分钟一次）】
监控目标：{task}
监控目录：{task_dir}
被监控执行手：{worker}

请严格遵守以下看门狗铁律：
1. **严禁亲自下场干活**：
   - 你只负责巡检、诊断、在确认真卡死时有限干预以及最终审计；绝对不要自己去跑批处理业务或替代 {worker} 下载/生成文件。
2. **先探针，后判断（Probe-First）**：
   - 每次巡检第一步必须先运行确定性探针脚本（0 推理开销）：
     `py watchdog_probe.py probe --task-dir "{task_dir}" --log-file "{task_dir}/worker.log" --json`
3. **按探针结论决策（区分正常重试 vs 真死循环）**：
   - `KILL_SWITCH_ACTIVE`：发现 KILL 总闸文件，立即停止本轮及后续全部巡检，严禁重启 {worker}。
   - `BASELINE_CREATED` / `PROGRESSING`：一切正常，记录进度后直接结束本轮巡检。
   - `RETRYING_OBSERVE`：可能是正常重试或慢速大文件下载，**禁止打扰或杀进程**，等待下一轮继续观察。
   - `INTERVENE_SUGGESTED`：确认连续停滞或日志尾部陷入重复死循环（repetitive_loop）。先读取日志尾部和进程状态诊断卡点；仅在确认真卡死时终止卡死进程并重启 {worker}，随后立即执行：
     `py watchdog_probe.py record-intervention --state "{task_dir}/.watchdog_state.json" --reason "<原因>" --killed-pid <PID>`
   - `YIELD_ANTI_LIVELOCK`（防打架让步铁律）：已达到最大干预次数上限，**立即停止杀进程/重启**。只检查新进程是否健康无害；若无害则放手让它继续跑，绝不反复互掐。
4. **最终审计交付（第 {checks} 次收官巡检）**：
   - 在最后一次巡检时运行审计脚本，统计完成率并导出缺口清单供次日一次性补齐剩余 ~10%：
     `py watchdog_probe.py audit --task-dir "{task_dir}" --manifest "<manifest.txt>" --out "{task_dir}/missing.txt" --json`"""

    return f"=== 1. Worker Overnight Prompt ===\n{worker_prompt}\n\n=== 2. Watchdog Scheduled Prompt ===\n{watchdog_prompt}\n"


def _print_probe_human(result: dict[str, Any]) -> None:
    print(f"[{result['verdict']}] {result['reason']}")
    print(
        f"task_dir={result['task_dir']} stalls={result['consecutive_stalls']}/{result['stall_threshold']} "
        f"interventions={result['interventions']}/{result['max_interventions']}"
    )
    snap = result.get("snapshot")
    if snap:
        print(
            f"files: non_empty={snap['non_empty_files']} empty={snap['empty_files']} "
            f"bytes={snap['total_bytes']} log_lines={snap['log_lines']} "
            f"repetitive_loop={result['repetitive_loop']}"
        )


def _print_audit_human(result: dict[str, Any]) -> None:
    print(
        f"Audit: {result['present_count']}/{result['total']} present "
        f"({result['completion_pct']}%), empty={result['empty_count']}, "
        f"missing={result['missing_count']}"
    )
    if result.get("out_file"):
        print(f"Incomplete items written to: {result['out_file']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="watchdog_probe.py",
        description="Deterministic probe, anti-livelock tracker, audit, and prompt generator for overnight batch tasks.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_probe = sub.add_parser("probe", help="Inspect task-dir and log-file for progress, stalls, or loops.")
    p_probe.add_argument("--task-dir", required=True, help="Target workspace/output directory to inspect.")
    p_probe.add_argument("--state", default=None, help="State JSON path (default: <task-dir>/.watchdog_state.json).")
    p_probe.add_argument("--log-file", default=None, help="Optional worker log file path.")
    p_probe.add_argument("--kill-file", default=None, help="Optional KILL switch path (default: <task-dir>/KILL).")
    p_probe.add_argument("--max-interventions", type=int, default=1, help="Max allowed interventions before yielding.")
    p_probe.add_argument("--stall-threshold", type=int, default=2, help="Consecutive no-progress probes before stall.")
    p_probe.add_argument("--tail-lines", type=int, default=20, help="Number of tail log lines to inspect.")
    p_probe.add_argument("--json", action="store_true", help="Output structured JSON.")

    p_rec = sub.add_parser("record-intervention", help="Record an intervention and reset consecutive_stalls.")
    p_rec.add_argument("--state", required=True, help="Path to watchdog state JSON.")
    p_rec.add_argument("--reason", required=True, help="Reason for intervening.")
    p_rec.add_argument("--killed-pid", type=int, default=None, help="Optional PID of the terminated process.")
    p_rec.add_argument("--json", action="store_true", help="Output structured JSON.")

    p_audit = sub.add_parser("audit", help="Compare task-dir against manifest and export missing/empty items.")
    p_audit.add_argument("--task-dir", required=True, help="Target workspace/output directory.")
    p_audit.add_argument("--manifest", required=True, help="Manifest file (one relative path per line).")
    p_audit.add_argument("--out", default=None, help="Optional output file for missing and 0-byte items.")
    p_audit.add_argument("--json", action="store_true", help="Output structured JSON.")

    p_prompt = sub.add_parser("prompt", help="Print ready-to-paste Chinese Worker & Watchdog prompts.")
    p_prompt.add_argument("--worker", default="WorkBuddy", help="Worker agent name.")
    p_prompt.add_argument("--watchdog", default="DeepSeek/DSH", help="Watchdog agent name.")
    p_prompt.add_argument("--task", required=True, help="Task description.")
    p_prompt.add_argument("--checks", type=int, default=4, help="Total scheduled watchdog checks.")
    p_prompt.add_argument("--interval-min", type=int, default=90, help="Minutes between scheduled checks.")
    p_prompt.add_argument("--task-dir", default="./workspace", help="Task workspace directory.")

    return parser


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "probe":
            result = run_probe(args)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                _print_probe_human(result)
            return 0

        if args.command == "record-intervention":
            result = run_record_intervention(args)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(
                    f"[RECORDED] interventions={result['interventions']} "
                    f"consecutive_stalls={result['consecutive_stalls']} state={result['state_file']}"
                )
            return 0

        if args.command == "audit":
            result = run_audit(args)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                _print_audit_human(result)
            return 0

        if args.command == "prompt":
            print(render_prompts(args), end="")
            return 0

    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
