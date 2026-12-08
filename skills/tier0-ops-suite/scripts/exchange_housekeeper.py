#!/usr/bin/env python3
"""
Exchange Directory Archiver & Stale Ticket Detector (Python 3.11+, stdlib only).

1. Scans sibling hand subdirectories under --exchange-dir (excluding
   --receipt-subdir and hidden/metadata items) and flags files older than
   --stale-hours as stale tickets.
2. Scans --receipt-subdir for files older than --archive-days, groups them by
   YYYY-MM mtime, and in --apply mode packs them into
   <archive-dir>/receipts-YYYY-MM.zip (safely appending if the archive exists),
   verifies zip integrity via ZipFile.testzip() is None, and only then removes
   archived source files. Defaults to dry-run.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


def configure_stdio() -> None:
    """Configure UTF-8 output safely on Windows PowerShell 5.1."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def is_hidden_or_metadata(name: str) -> bool:
    """Return True for dotfiles or underscore-prefixed metadata/system entries."""
    return name.startswith(".") or name.startswith("_")


def resolve_default_archive_dir(exchange_dir: Path) -> Path:
    """Return default <exchange-dir>/../_备份/exchange_archives."""
    return exchange_dir.resolve().parent / "_备份" / "exchange_archives"


def find_stale_tickets(
    exchange_dir: Path,
    receipt_subdir: str,
    stale_hours: float,
    now_ts: float,
) -> list[dict[str, Any]]:
    """Scan sibling hand subdirectories for files older than stale_hours."""
    stale: list[dict[str, Any]] = []
    if not exchange_dir.exists() or not exchange_dir.is_dir():
        return stale

    for entry in sorted(exchange_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        if entry.name == receipt_subdir or is_hidden_or_metadata(entry.name):
            continue

        hand_name = entry.name
        for root, dirnames, filenames in os.walk(entry):
            dirnames[:] = sorted(
                d for d in dirnames if not is_hidden_or_metadata(d)
            )
            for fname in sorted(filenames):
                if is_hidden_or_metadata(fname):
                    continue
                fpath = Path(root) / fname
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                age_hours = (now_ts - st.st_mtime) / 3600.0
                if age_hours > stale_hours:
                    stale.append(
                        {
                            "hand": hand_name,
                            "name": fname,
                            "path": str(fpath),
                            "relative_path": fpath.relative_to(exchange_dir).as_posix(),
                            "age_hours": round(age_hours, 2),
                            "size_bytes": st.st_size,
                            "mtime_iso": datetime.fromtimestamp(st.st_mtime).isoformat(
                                timespec="seconds"
                            ),
                        }
                    )

    stale.sort(key=lambda item: (-item["age_hours"], item["relative_path"]))
    return stale


def find_archive_candidates(
    receipt_dir: Path,
    archive_days: float,
    now_ts: float,
) -> dict[str, list[dict[str, Any]]]:
    """Scan receipt_dir for files older than archive_days, grouped by YYYY-MM."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if not receipt_dir.exists() or not receipt_dir.is_dir():
        return {}

    for root, dirnames, filenames in os.walk(receipt_dir):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            fpath = Path(root) / fname
            try:
                st = fpath.stat()
            except OSError:
                continue
            age_days = (now_ts - st.st_mtime) / 86400.0
            if age_days > archive_days:
                ym = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m")
                groups[ym].append(
                    {
                        "name": fname,
                        "path": str(fpath),
                        "arcname": fpath.relative_to(receipt_dir).as_posix(),
                        "age_days": round(age_days, 2),
                        "size_bytes": st.st_size,
                        "mtime": st.st_mtime,
                        "mtime_iso": datetime.fromtimestamp(st.st_mtime).isoformat(
                            timespec="seconds"
                        ),
                    }
                )

    return {ym: groups[ym] for ym in sorted(groups.keys())}


def make_unique_arcname(arcname: str, used: set[str], mtime: float) -> str:
    """Return a non-colliding archive entry name inside a zip file."""
    if arcname not in used:
        return arcname
    p = Path(arcname)
    stamp = int(mtime)
    candidate = p.with_name(f"{p.stem}__{stamp}{p.suffix}").as_posix()
    idx = 1
    while candidate in used:
        candidate = p.with_name(f"{p.stem}__{stamp}_{idx}{p.suffix}").as_posix()
        idx += 1
    return candidate


def pack_month_archive(
    zip_path: Path,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Create or safely append items to zip_path, verify integrity, then delete originals."""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = zip_path.with_name(f"{zip_path.name}.{os.getpid()}.tmp")
    used_names: set[str] = set()
    added_entries: list[dict[str, str]] = []

    try:
        if tmp_zip.exists():
            tmp_zip.unlink()

        with zipfile.ZipFile(
            tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED
        ) as zf_out:
            if zip_path.exists():
                with zipfile.ZipFile(zip_path, mode="r") as zf_existing:
                    bad = zf_existing.testzip()
                    if bad is not None:
                        raise RuntimeError(
                            f"Existing archive is corrupted at entry {bad}: {zip_path}"
                        )
                    for info in zf_existing.infolist():
                        data = zf_existing.read(info.filename)
                        zf_out.writestr(info, data)
                        used_names.add(info.filename)

            for item in items:
                src = Path(item["path"])
                arcname = make_unique_arcname(
                    item["arcname"], used_names, item["mtime"]
                )
                used_names.add(arcname)
                zf_out.write(src, arcname=arcname)
                added_entries.append({"src": str(src), "arcname": arcname})

        # Verify temp archive integrity before replacing target
        with zipfile.ZipFile(tmp_zip, mode="r") as zf_check:
            bad = zf_check.testzip()
            if bad is not None:
                raise RuntimeError(
                    f"Temporary archive failed integrity check at {bad}: {tmp_zip}"
                )
            names = set(zf_check.namelist())
            for entry in added_entries:
                if entry["arcname"] not in names:
                    raise RuntimeError(
                        f"Missing expected entry {entry['arcname']} in {tmp_zip}"
                    )

        os.replace(tmp_zip, zip_path)

        # Verify final archive integrity before deleting any original files
        with zipfile.ZipFile(zip_path, mode="r") as zf_final:
            bad = zf_final.testzip()
            if bad is not None:
                raise RuntimeError(
                    f"Final archive failed integrity check at {bad}: {zip_path}"
                )

    except Exception:
        if tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except OSError:
                pass
        raise

    removed_count = 0
    for entry in added_entries:
        src = Path(entry["src"])
        if src.exists():
            src.unlink()
            removed_count += 1

    return {
        "zip_path": str(zip_path),
        "archived_count": len(added_entries),
        "removed_originals": removed_count,
        "verified": True,
        "entries": [e["arcname"] for e in added_entries],
    }


def prune_empty_subdirs(receipt_dir: Path) -> None:
    """Remove empty subdirectories left inside receipt_dir without deleting receipt_dir."""
    if not receipt_dir.exists() or not receipt_dir.is_dir():
        return
    for root, dirnames, filenames in os.walk(receipt_dir, topdown=False):
        cur = Path(root)
        if cur == receipt_dir:
            continue
        if cur.name.startswith("."):
            continue
        try:
            if not any(cur.iterdir()):
                cur.rmdir()
        except OSError:
            pass


def run_housekeeper(
    exchange_dir: Path,
    archive_dir: Path | None = None,
    receipt_subdir: str = "_已回执",
    stale_hours: float = 24.0,
    archive_days: float = 14.0,
    apply: bool = False,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Execute stale-ticket scan and receipt archiving (dry-run by default)."""
    if not exchange_dir.exists() or not exchange_dir.is_dir():
        raise FileNotFoundError(f"Exchange directory does not exist: {exchange_dir}")

    current_ts = time.time() if now_ts is None else now_ts
    resolved_archive = (
        archive_dir if archive_dir is not None else resolve_default_archive_dir(exchange_dir)
    )
    receipt_dir = exchange_dir / receipt_subdir

    stale_tickets = find_stale_tickets(
        exchange_dir=exchange_dir,
        receipt_subdir=receipt_subdir,
        stale_hours=stale_hours,
        now_ts=current_ts,
    )
    grouped_candidates = find_archive_candidates(
        receipt_dir=receipt_dir,
        archive_days=archive_days,
        now_ts=current_ts,
    )

    archive_plan: list[dict[str, Any]] = []
    archived_results: list[dict[str, Any]] = []

    for ym, items in grouped_candidates.items():
        zip_path = resolved_archive / f"receipts-{ym}.zip"
        archive_plan.append(
            {
                "month": ym,
                "zip_path": str(zip_path),
                "file_count": len(items),
                "files": items,
            }
        )
        if apply:
            res = pack_month_archive(zip_path=zip_path, items=items)
            res["month"] = ym
            archived_results.append(res)

    if apply and grouped_candidates:
        prune_empty_subdirs(receipt_dir)

    total_candidates = sum(len(items) for items in grouped_candidates.values())
    total_archived = sum(r["archived_count"] for r in archived_results)

    return {
        "mode": "apply" if apply else "dry-run",
        "exchange_dir": str(exchange_dir),
        "receipt_dir": str(receipt_dir),
        "archive_dir": str(resolved_archive),
        "stale_hours": stale_hours,
        "archive_days": archive_days,
        "stale_ticket_count": len(stale_tickets),
        "stale_tickets": stale_tickets,
        "archive_candidate_count": total_candidates,
        "archive_groups": archive_plan,
        "archived_count": total_archived,
        "archived_results": archived_results,
    }


def format_report_text(report: dict[str, Any]) -> str:
    """Format housekeeper report for human-readable terminal display."""
    lines = [
        f"EXCHANGE HOUSEKEEPER ({report['mode'].upper()})",
        f"Exchange dir : {report['exchange_dir']}",
        f"Receipt dir  : {report['receipt_dir']}",
        f"Archive dir  : {report['archive_dir']}",
        f"Stale tickets (> {report['stale_hours']}h): {report['stale_ticket_count']}",
    ]
    for ticket in report["stale_tickets"]:
        lines.append(
            f"  - [{ticket['hand']}] {ticket['relative_path']} "
            f"({ticket['age_hours']}h old)"
        )

    lines.append(
        f"Receipt archive candidates (> {report['archive_days']}d): "
        f"{report['archive_candidate_count']}"
    )
    for grp in report["archive_groups"]:
        lines.append(
            f"  - {grp['month']} -> {grp['zip_path']} ({grp['file_count']} files)"
        )

    if report["mode"] == "apply":
        lines.append(f"Archived & verified: {report['archived_count']} files")
        for res in report["archived_results"]:
            lines.append(
                f"  - {res['zip_path']}: packed={res['archived_count']}, "
                f"removed={res['removed_originals']}, verified={res['verified']}"
            )
    else:
        lines.append("Dry-run only: no files were modified or archived (pass --apply to execute).")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Exchange directory archiver and stale ticket detector."
    )
    parser.add_argument(
        "--exchange-dir",
        required=True,
        help="Path to exchange directory containing hand subdirectories and receipt subdir.",
    )
    parser.add_argument(
        "--archive-dir",
        default=None,
        help="Archive output directory (default: <exchange-dir>/../_备份/exchange_archives).",
    )
    parser.add_argument(
        "--receipt-subdir",
        default="_已回执",
        help="Name of receipt subdirectory inside exchange-dir (default: _已回执).",
    )
    parser.add_argument(
        "--stale-hours",
        type=float,
        default=24.0,
        help="Age threshold in hours for flagging stale hand tickets (default: 24).",
    )
    parser.add_argument(
        "--archive-days",
        type=float,
        default=14.0,
        help="Age threshold in days for archiving receipt files (default: 14).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually pack and remove old receipt files (default is dry-run).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON output.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    exchange_dir = Path(args.exchange_dir)
    archive_dir = Path(args.archive_dir) if args.archive_dir else None
    try:
        report = run_housekeeper(
            exchange_dir=exchange_dir,
            archive_dir=archive_dir,
            receipt_subdir=args.receipt_subdir,
            stale_hours=args.stale_hours,
            archive_days=args.archive_days,
            apply=args.apply,
        )
    except FileNotFoundError as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_report_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
