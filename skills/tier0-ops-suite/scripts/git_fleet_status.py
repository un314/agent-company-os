#!/usr/bin/env python3
"""
Multi-Repo Git Fleet Inspector (Python 3.11+, stdlib only).

Discovers Git repositories under one or more --roots (depth 0..2),
optionally runs `git fetch --quiet`, collects branch/dirty/ahead/behind/commit
metadata, and prints an aligned status table or JSON report.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

SKIP_DIR_NAMES = {".git", "node_modules", "__pycache__", ".venv", "venv"}


def configure_stdio() -> None:
    """Configure UTF-8 output safely on Windows PowerShell 5.1."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def run_git(repo_path: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a git subcommand inside repo_path with UTF-8 decoding."""
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def discover_repos(roots: list[str]) -> tuple[list[Path], list[str]]:
    """Discover git repos up to depth 2 under roots, deduplicated and sorted."""
    found: dict[Path, Path] = {}
    warnings: list[str] = []

    for raw_root in roots:
        root = Path(raw_root)
        if not root.exists():
            warnings.append(f"Root does not exist: {raw_root}")
            continue
        if not root.is_dir():
            warnings.append(f"Root is not a directory: {raw_root}")
            continue

        if (root / ".git").exists():
            resolved = root.resolve()
            found.setdefault(resolved, resolved)
            continue

        try:
            level1 = sorted(
                (p for p in root.iterdir() if p.is_dir() and p.name not in SKIP_DIR_NAMES),
                key=lambda p: p.name.lower(),
            )
        except OSError as exc:
            warnings.append(f"Cannot list {root}: {exc}")
            continue

        for d1 in level1:
            if (d1 / ".git").exists():
                resolved = d1.resolve()
                found.setdefault(resolved, resolved)
                continue
            try:
                level2 = sorted(
                    (p for p in d1.iterdir() if p.is_dir() and p.name not in SKIP_DIR_NAMES),
                    key=lambda p: p.name.lower(),
                )
            except OSError:
                continue
            for d2 in level2:
                if (d2 / ".git").exists():
                    resolved = d2.resolve()
                    found.setdefault(resolved, resolved)

    repos = sorted(found.values(), key=lambda p: str(p).lower())
    return repos, warnings


def compute_status_badge(dirty_files: int, ahead: int, behind: int) -> str:
    """Compute canonical fleet status badge."""
    if dirty_files > 0:
        return "DIRTY"
    if ahead > 0 and behind > 0:
        return "DIVERGED"
    if ahead > 0:
        return "AHEAD"
    if behind > 0:
        return "BEHIND"
    return "CLEAN"


def inspect_repo(repo_path: Path, fetch: bool = False) -> dict[str, Any]:
    """Collect Git status and commit metadata for a single repository."""
    fetch_error: str | None = None
    if fetch:
        fetch_proc = run_git(repo_path, ["fetch", "--quiet"])
        if fetch_proc.returncode != 0:
            msg = (fetch_proc.stderr or fetch_proc.stdout).strip()
            fetch_error = msg or f"git fetch exited {fetch_proc.returncode}"

    branch_proc = run_git(repo_path, ["symbolic-ref", "--short", "HEAD"])
    if branch_proc.returncode == 0 and branch_proc.stdout.strip():
        branch = branch_proc.stdout.strip()
    else:
        head_proc = run_git(repo_path, ["rev-parse", "--abbrev-ref", "HEAD"])
        branch = head_proc.stdout.strip() if head_proc.returncode == 0 else "UNKNOWN"

    status_proc = run_git(repo_path, ["status", "--porcelain"])
    dirty_files = 0
    if status_proc.returncode == 0:
        dirty_files = sum(
            1 for line in status_proc.stdout.splitlines() if line.strip()
        )

    ahead = 0
    behind = 0
    ab_proc = run_git(
        repo_path, ["rev-list", "--left-right", "--count", "@{upstream}...HEAD"]
    )
    if ab_proc.returncode == 0:
        parts = ab_proc.stdout.strip().split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            behind = int(parts[0])
            ahead = int(parts[1])

    log_proc = run_git(repo_path, ["log", "-1", "--format=%ci%x1f%s"])
    last_commit_date = ""
    last_commit_subject = ""
    if log_proc.returncode == 0 and log_proc.stdout:
        raw_log = log_proc.stdout.rstrip("\r\n")
        if "\x1f" in raw_log:
            last_commit_date, last_commit_subject = raw_log.split("\x1f", 1)
        else:
            last_commit_date = raw_log

    badge = compute_status_badge(dirty_files=dirty_files, ahead=ahead, behind=behind)

    info: dict[str, Any] = {
        "name": repo_path.name,
        "path": str(repo_path),
        "branch": branch,
        "dirty_files": dirty_files,
        "ahead": ahead,
        "behind": behind,
        "last_commit_date": last_commit_date,
        "last_commit_subject": last_commit_subject,
        "status": badge,
    }
    if fetch_error is not None:
        info["fetch_error"] = fetch_error
    return info


def inspect_fleet(
    roots: list[str],
    fetch: bool = False,
    only_dirty: bool = False,
) -> dict[str, Any]:
    """Inspect all discovered repos under roots and optionally filter dirty/out-of-sync."""
    repo_paths, warnings = discover_repos(roots)
    all_repos = [inspect_repo(p, fetch=fetch) for p in repo_paths]
    if only_dirty:
        shown_repos = [
            r
            for r in all_repos
            if r["dirty_files"] > 0 or r["ahead"] > 0 or r["behind"] > 0
        ]
    else:
        shown_repos = all_repos

    return {
        "roots": roots,
        "total_repos": len(all_repos),
        "shown_repos": len(shown_repos),
        "only_dirty": only_dirty,
        "warnings": warnings,
        "repos": shown_repos,
    }


def truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


def format_table(report: dict[str, Any]) -> str:
    """Format fleet report as a clean aligned text table."""
    lines: list[str] = []
    for warn in report["warnings"]:
        lines.append(f"[WARN] {warn}")

    repos = report["repos"]
    if not repos:
        lines.append(
            f"No matching repositories found (scanned {report['total_repos']} repos)."
        )
        return "\n".join(lines)

    headers = ["Repo", "Branch", "Status", "Dirty", "A/B", "Last Commit", "Subject"]
    rows: list[list[str]] = []
    for r in repos:
        ab = f"+{r['ahead']}/-{r['behind']}"
        date_short = r["last_commit_date"][:16] if r["last_commit_date"] else "-"
        subj = truncate(r["last_commit_subject"] or "(no commits)", 42)
        rows.append(
            [
                truncate(r["name"], 28),
                truncate(r["branch"], 18),
                r["status"],
                str(r["dirty_files"]),
                ab,
                date_short,
                subj,
            ]
        )

    widths = [len(h) for h in headers]
    for row in rows:
        for idx, val in enumerate(row):
            if len(val) > widths[idx]:
                widths[idx] = len(val)

    def fmt_row(cols: list[str]) -> str:
        return "  ".join(val.ljust(widths[i]) for i, val in enumerate(cols))

    lines.append(fmt_row(headers))
    lines.append("  ".join("-" * w for w in widths))
    for row in rows:
        lines.append(fmt_row(row))

    lines.append("")
    lines.append(
        f"Summary: showing {report['shown_repos']} of {report['total_repos']} repositories."
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Multi-Repo Git Fleet Status Inspector."
    )
    parser.add_argument(
        "--roots",
        nargs="+",
        required=True,
        help="Root directories to scan (root itself + subdirs up to depth 2).",
    )
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Run `git fetch --quiet` in each repository before inspecting.",
    )
    parser.add_argument(
        "--only-dirty",
        action="store_true",
        help="Show only repos with uncommitted changes or ahead/behind > 0.",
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
    report = inspect_fleet(
        roots=args.roots,
        fetch=args.fetch,
        only_dirty=args.only_dirty,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_table(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
