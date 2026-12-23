#!/usr/bin/env python3
"""Local ticket watcher for Antigravity background-task wakeups (pure stdlib).

Monitors ``<COMPANY_HOME>/_交换区/Antigravity-待接单`` for top-level
``TASK-*.md`` files. Once a new ticket is detected and stable, it prints the
ticket metadata and full UTF-8 content and exits with code 0 so the host
background-task notification wakes the desktop agent without idle polling cost.

Sub-modes:
  - Default: block until the earliest ``TASK-*.md`` appears, print, exit 0.
  - ``--ignore-existing``: ignore ticket filenames present at startup.
  - ``--max-wait <sec>``: timeout with exit code 124 (0 = wait indefinitely).
  - ``--done <file_or_path>``: atomically archive a processed ticket into
    ``<queue_dir>/已处理/`` (adding a timestamp suffix on name collision).
  - ``--selftest``: run isolated temporary-directory self-tests.
"""

from __future__ import annotations

import argparse
import datetime as dt
import errno
import fnmatch
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import paths_util

TICKET_PATTERN = "TASK-*.md"
DONE_SUBDIR_NAME = "已处理"
DEFAULT_QUEUE_DIR = paths_util.COMPANY_HOME / "_交换区" / "Antigravity-待接单"
DEFAULT_POLL_SEC = 3.0
STABILITY_WAIT_SEC = 0.3
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_TIMEOUT = 124
EXIT_INTERRUPTED = 130


def configure_stdio() -> None:
    """Force UTF-8 output on Windows consoles and redirected pipes."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _format_mtime(mtime_ns: int) -> str:
    ts = mtime_ns / 1_000_000_000
    return dt.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def list_ticket_files(queue_dir: Path) -> list[tuple[int, str, Path]]:
    """Return top-level ``TASK-*.md`` files sorted by mtime ascending, then name."""
    if not queue_dir.is_dir():
        return []
    entries: list[tuple[int, str, Path]] = []
    try:
        with os.scandir(queue_dir) as it:
            for entry in it:
                if not fnmatch.fnmatch(entry.name, TICKET_PATTERN):
                    continue
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    stat = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                entries.append((stat.st_mtime_ns, entry.name, Path(entry.path)))
    except OSError:
        return []
    entries.sort(key=lambda item: (item[0], item[1]))
    return entries


def snapshot_ticket_names(queue_dir: Path) -> set[str]:
    """Capture filenames of existing top-level tickets at watcher startup."""
    return {name for _, name, _ in list_ticket_files(queue_dir)}


def read_ticket(path: Path) -> dict[str, Any]:
    """Read ticket metadata and full UTF-8 content."""
    resolved = path.resolve()
    stat = resolved.stat()
    content = resolved.read_text(encoding="utf-8-sig", errors="replace")
    return {
        "filename": resolved.name,
        "path": str(resolved),
        "mtime": _format_mtime(stat.st_mtime_ns),
        "mtime_epoch": round(stat.st_mtime, 3),
        "size_bytes": stat.st_size,
        "content": content,
    }


def wait_for_ticket(
    queue_dir: Path,
    *,
    poll_sec: float = DEFAULT_POLL_SEC,
    ignore_existing: bool = False,
    max_wait: float = 0.0,
    stability_wait_sec: float = STABILITY_WAIT_SEC,
) -> dict[str, Any] | None:
    """Block until an eligible ticket appears and stabilizes, or return None on timeout."""
    if poll_sec <= 0:
        raise ValueError("--poll-sec 必须大于 0")
    if max_wait < 0:
        raise ValueError("--max-wait 不能为负数")

    ignored_names = snapshot_ticket_names(queue_dir) if ignore_existing else set()
    deadline = (time.monotonic() + max_wait) if max_wait > 0 else None

    while True:
        candidates = list_ticket_files(queue_dir)
        selected: Path | None = None
        for _, name, path in candidates:
            if name in ignored_names:
                continue
            selected = path
            break

        if selected is not None:
            if stability_wait_sec > 0:
                time.sleep(stability_wait_sec)
            try:
                if selected.is_file():
                    return read_ticket(selected)
            except OSError:
                # Ticket was moved or removed during stabilization; continue scanning.
                continue

        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            sleep_for = min(poll_sec, remaining)
        else:
            sleep_for = poll_sec

        time.sleep(sleep_for)


def format_ticket_text(ticket: dict[str, Any]) -> str:
    """Format a detected ticket as structured plain text."""
    lines = [
        f"TICKET_FILENAME: {ticket['filename']}",
        f"TICKET_PATH: {ticket['path']}",
        f"TICKET_MTIME: {ticket['mtime']}",
        f"TICKET_SIZE_BYTES: {ticket['size_bytes']}",
        "--- CONTENT ---",
        ticket["content"],
    ]
    return "\n".join(lines)


def _unique_archive_path(done_dir: Path, filename: str) -> Path:
    dest = done_dir / filename
    if not dest.exists():
        return dest
    src_path = Path(filename)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    candidate = done_dir / f"{src_path.stem}_{stamp}{src_path.suffix}"
    counter = 1
    while candidate.exists():
        candidate = done_dir / f"{src_path.stem}_{stamp}_{counter}{src_path.suffix}"
        counter += 1
    return candidate


def archive_ticket(queue_dir: Path, target_arg: str) -> Path:
    """Atomically move a processed ticket into ``<queue_dir>/已处理/``."""
    raw = target_arg.strip()
    if not raw:
        raise ValueError("--done 参数不能为空")

    candidate = Path(raw).expanduser()
    src = candidate if candidate.is_absolute() else (queue_dir / candidate)
    src = src.resolve()
    if not src.exists():
        raise FileNotFoundError(f"未找到待归档工单：{src}")
    if not src.is_file():
        raise ValueError(f"归档目标不是文件：{src}")

    done_dir = queue_dir / DONE_SUBDIR_NAME
    done_dir.mkdir(parents=True, exist_ok=True)
    dst = _unique_archive_path(done_dir, src.name).resolve()

    try:
        os.replace(src, dst)
    except OSError as exc:
        if exc.errno == errno.EXDEV:
            shutil.move(str(src), str(dst))
        else:
            raise
    return dst


def run_selftest() -> int:
    """Run isolated self-tests in a temporary directory."""
    results: list[tuple[str, bool, str]] = []

    def record(name: str, ok: bool, detail: str) -> None:
        results.append((name, ok, detail))

    # 1. Basic wakeup within 2 seconds with full content check
    try:
        with tempfile.TemporaryDirectory(prefix="wait_ticket_t1_") as td:
            qdir = Path(td)
            holder: dict[str, Any] = {}
            err_holder: list[BaseException] = []

            def worker() -> None:
                try:
                    holder["ticket"] = wait_for_ticket(qdir, poll_sec=0.1, max_wait=3.0)
                except BaseException as exc:
                    err_holder.append(exc)

            start = time.monotonic()
            th = threading.Thread(target=worker, daemon=True)
            th.start()
            time.sleep(0.25)
            ticket_path = qdir / "TASK-TEST-01.md"
            expected_body = "# 测试工单\n\n内容：验证实时唤醒与完整正文读取。\n"
            ticket_path.write_text(expected_body, encoding="utf-8")
            th.join(timeout=2.5)
            elapsed = time.monotonic() - start

            if err_holder:
                raise err_holder[0]
            ticket = holder.get("ticket")
            rendered = format_ticket_text(ticket) if ticket else ""
            ok = (
                not th.is_alive()
                and ticket is not None
                and elapsed < 2.0
                and ticket["filename"] == "TASK-TEST-01.md"
                and Path(ticket["path"]) == ticket_path.resolve()
                and ticket["content"] == expected_body
                and "TASK-TEST-01.md" in rendered
                and expected_body in rendered
            )
            record(
                "basic_wakeup",
                ok,
                f"elapsed={elapsed:.3f}s filename={ticket['filename'] if ticket else None}",
            )
    except Exception as exc:
        record("basic_wakeup", False, repr(exc))

    # 2. --ignore-existing ignores old ticket and wakes on newly created ticket
    try:
        with tempfile.TemporaryDirectory(prefix="wait_ticket_t2_") as td:
            qdir = Path(td)
            old_ticket = qdir / "TASK-OLD-01.md"
            old_ticket.write_text("old ticket content", encoding="utf-8")

            only_old = wait_for_ticket(
                qdir,
                poll_sec=0.1,
                ignore_existing=True,
                max_wait=0.25,
            )

            holder = {}
            err_holder = []

            def worker2() -> None:
                try:
                    holder["ticket"] = wait_for_ticket(
                        qdir,
                        poll_sec=0.1,
                        ignore_existing=True,
                        max_wait=3.0,
                    )
                except BaseException as exc:
                    err_holder.append(exc)

            th2 = threading.Thread(target=worker2, daemon=True)
            th2.start()
            time.sleep(0.2)
            new_ticket = qdir / "TASK-NEW-01.md"
            new_ticket.write_text("new ticket content", encoding="utf-8")
            th2.join(timeout=2.5)

            if err_holder:
                raise err_holder[0]
            ticket2 = holder.get("ticket")
            ok = (
                only_old is None
                and not th2.is_alive()
                and ticket2 is not None
                and ticket2["filename"] == "TASK-NEW-01.md"
                and ticket2["content"] == "new ticket content"
            )
            record(
                "ignore_existing",
                ok,
                f"only_old={only_old} woke_on={ticket2['filename'] if ticket2 else None}",
            )
    except Exception as exc:
        record("ignore_existing", False, repr(exc))

    # 3. --done archives ticket into 已处理\ and handles duplicate names safely
    try:
        with tempfile.TemporaryDirectory(prefix="wait_ticket_t3_") as td:
            qdir = Path(td)
            t_file = qdir / "TASK-ARCHIVE-01.md"
            t_file.write_text("first", encoding="utf-8")
            archived_1 = archive_ticket(qdir, "TASK-ARCHIVE-01.md")

            t_file_dup = qdir / "TASK-ARCHIVE-01.md"
            t_file_dup.write_text("second", encoding="utf-8")
            archived_2 = archive_ticket(qdir, str(t_file_dup))

            # Ensure archived tickets inside 已处理 are never picked up by scanner
            remaining = list_ticket_files(qdir)
            ok = (
                not t_file.exists()
                and archived_1.parent == (qdir / DONE_SUBDIR_NAME).resolve()
                and archived_1.name == "TASK-ARCHIVE-01.md"
                and archived_1.read_text(encoding="utf-8") == "first"
                and archived_2.parent == (qdir / DONE_SUBDIR_NAME).resolve()
                and archived_2 != archived_1
                and archived_2.read_text(encoding="utf-8") == "second"
                and len(remaining) == 0
            )
            record(
                "archive_done",
                ok,
                f"first={archived_1.name} second={archived_2.name} remaining={len(remaining)}",
            )
    except Exception as exc:
        record("archive_done", False, repr(exc))

    # 4. --max-wait 0.3 on empty queue returns timeout (exit code 124)
    try:
        with tempfile.TemporaryDirectory(prefix="wait_ticket_t4_") as td:
            qdir = Path(td)
            exit_code = main(["--queue-dir", str(qdir), "--poll-sec", "0.1", "--max-wait", "0.3"])
            ok = exit_code == EXIT_TIMEOUT
            record("max_wait_timeout", ok, f"exit_code={exit_code}")
    except Exception as exc:
        record("max_wait_timeout", False, repr(exc))

    all_ok = all(item[1] for item in results)
    for name, ok, detail in results:
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {name}: {detail}", flush=True)
    print(f"SELFTEST: {'PASS' if all_ok else 'FAIL'} ({sum(1 for r in results if r[1])}/{len(results)})", flush=True)
    return EXIT_OK if all_ok else EXIT_ERROR


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="监听本地 TASK-*.md 待处理队列，检测到新工单后输出正文并以退出码 0 结束以触发唤醒通知。"
    )
    parser.add_argument(
        "--queue-dir",
        type=Path,
        default=DEFAULT_QUEUE_DIR,
        help=f"工单监控目录（默认：{DEFAULT_QUEUE_DIR}）",
    )
    parser.add_argument(
        "--poll-sec",
        type=float,
        default=DEFAULT_POLL_SEC,
        help=f"轮询间隔秒数（默认：{DEFAULT_POLL_SEC}）",
    )
    parser.add_argument(
        "--ignore-existing",
        action="store_true",
        help="忽略启动时刻已存在的工单文件名，仅唤醒此后新增工单。",
    )
    parser.add_argument(
        "--max-wait",
        type=float,
        default=0.0,
        help="最大等待秒数（默认 0 表示无限等待；超时返回退出码 124）。",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出结果。",
    )
    parser.add_argument(
        "--done",
        type=str,
        default=None,
        help="将指定文件名或绝对路径的已处理工单原子归档到 <queue_dir>/已处理/ 目录。",
    )
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="在临时目录中执行内置自测。",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()

    queue_dir = args.queue_dir.expanduser()

    if args.done is not None:
        try:
            dst = archive_ticket(queue_dir, args.done)
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr, flush=True)
            return EXIT_ERROR
        if args.json:
            print(json.dumps({"archived_to": str(dst)}, ensure_ascii=False, indent=2), flush=True)
        else:
            print(str(dst), flush=True)
        return EXIT_OK

    try:
        ticket = wait_for_ticket(
            queue_dir,
            poll_sec=args.poll_sec,
            ignore_existing=args.ignore_existing,
            max_wait=args.max_wait,
        )
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        return EXIT_ERROR

    if ticket is None:
        return EXIT_TIMEOUT

    if args.json:
        print(json.dumps(ticket, ensure_ascii=False, indent=2), flush=True)
    else:
        print(format_ticket_text(ticket), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
