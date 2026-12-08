#!/usr/bin/env python3
"""
Deterministic G2/G3 Quality Gate Pre-Check (Python 3.11+, stdlib only).

Verifies target files/directories before commit, publish, or handoff:
1. Target existence & non-zero file size.
2. Encoding compliance:
   - .py, .json, .md must be valid UTF-8 WITHOUT BOM.
   - .ps1 containing non-ASCII / Chinese characters must be UTF-8 WITH BOM.
3. Secret & redline scan (.local.json, .env*, *secret*, *token*, GitHub PATs,
   real Feishu webhook URLs; skipping obvious placeholders).
4. Hardcoded personal path check (user-profile or D-drive paths in code/templates,
   unless --allow-personal-paths is passed).
5. Optional --test-cmd execution check (exit code == 0).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

UTF8_BOM = b"\xef\xbb\xbf"
NO_BOM_EXTS = {".py", ".json", ".md"}
CODE_TEMPLATE_EXTS = {".py", ".ps1", ".json"}
TEXT_SCAN_EXTS = {
    ".py",
    ".ps1",
    ".json",
    ".md",
    ".txt",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".sh",
    ".bat",
    ".cmd",
    ".env",
}
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules"}

_GITHUB_PAT_RE = re.compile(
    r"\b(?:ghp|gho)_[A-Za-z0-9_]{6,}\b|\bgithub_pat_[A-Za-z0-9_]{6,}\b"
)
_FEISHU_WEBHOOK_RE = re.compile(
    r"https?://open\.feishu\.cn/open-apis/bot/v2/hook/([^\s\"'<>`]+)",
    re.IGNORECASE,
)
_PERSONAL_USER_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[/\\]{1,2}Users[/\\]{1,2}([^\s/\\'\"]+)[/\\]?)",
    re.IGNORECASE,
)
_D_DRIVE_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])D:[/\\]{1,2}([A-Za-z0-9_\-\u4e00-\u9fff][^\s'\"`)]*)",
    re.IGNORECASE,
)


def configure_stdio() -> None:
    """Configure UTF-8 output safely on Windows PowerShell 5.1."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def is_placeholder(value: str) -> bool:
    """Return True if a matched secret/path snippet is an obvious placeholder."""
    low = value.lower()
    if "xxxx" in low or "****" in value or "placeholder" in low:
        return True
    if value.startswith("<") and value.endswith(">"):
        return True
    return False


def has_cjk_or_non_ascii(text: str) -> bool:
    """Return True if text contains non-ASCII characters (including Chinese)."""
    return any(ord(ch) > 127 for ch in text)


def collect_target_files(targets: list[str]) -> tuple[list[Path], list[dict[str, Any]]]:
    """Expand targets into files and record missing/empty directory findings."""
    files: list[Path] = []
    findings: list[dict[str, Any]] = []
    seen: set[Path] = set()

    for raw_target in targets:
        p = Path(raw_target)
        if not p.exists():
            findings.append(
                {
                    "check": "target_exists",
                    "severity": "FAIL",
                    "path": str(p),
                    "line": None,
                    "message": f"Target does not exist: {p}",
                }
            )
            continue

        if p.is_file():
            resolved = p.resolve()
            if resolved not in seen:
                seen.add(resolved)
                files.append(p)
            continue

        if p.is_dir():
            dir_files: list[Path] = []
            for root, dirnames, filenames in os.walk(p):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                for fname in sorted(filenames):
                    fpath = Path(root) / fname
                    resolved = fpath.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        dir_files.append(fpath)
            if not dir_files:
                findings.append(
                    {
                        "check": "target_non_empty",
                        "severity": "FAIL",
                        "path": str(p),
                        "line": None,
                        "message": f"Target directory contains no files: {p}",
                    }
                )
            else:
                files.extend(dir_files)

    return files, findings


def check_forbidden_filename(path: Path) -> dict[str, Any] | None:
    """Reject redline filenames (.local.json, .env*, *secret*, *token*)."""
    name_low = path.name.lower()
    reason: str | None = None
    if name_low.endswith(".local.json"):
        reason = "Forbidden local config filename (*.local.json)"
    elif name_low.startswith(".env"):
        reason = "Forbidden environment secret filename (.env*)"
    elif "secret" in name_low:
        reason = "Forbidden secret filename (*secret*)"
    elif "token" in name_low:
        reason = "Forbidden token filename (*token*)"

    if reason is None:
        return None
    return {
        "check": "secret_filename",
        "severity": "FAIL",
        "path": str(path),
        "line": None,
        "message": f"{reason}: {path.name}",
    }


def scan_file(path: Path, allow_personal_paths: bool) -> list[dict[str, Any]]:
    """Run all file-level gate checks on a single file."""
    findings: list[dict[str, Any]] = []

    fname_finding = check_forbidden_filename(path)
    if fname_finding is not None:
        findings.append(fname_finding)

    try:
        raw = path.read_bytes()
    except OSError as exc:
        findings.append(
            {
                "check": "file_readable",
                "severity": "FAIL",
                "path": str(path),
                "line": None,
                "message": f"Cannot read file: {exc}",
            }
        )
        return findings

    if len(raw) == 0:
        findings.append(
            {
                "check": "non_zero_size",
                "severity": "FAIL",
                "path": str(path),
                "line": None,
                "message": "File is 0 bytes",
            }
        )
        return findings

    ext = path.suffix.lower()
    has_bom = raw.startswith(UTF8_BOM)
    decoded_text: str | None = None

    if ext in NO_BOM_EXTS:
        if has_bom:
            findings.append(
                {
                    "check": "encoding_utf8_no_bom",
                    "severity": "FAIL",
                    "path": str(path),
                    "line": 1,
                    "message": f"{ext} file must be UTF-8 WITHOUT BOM",
                }
            )
        try:
            decoded_text = raw.decode("utf-8-sig" if has_bom else "utf-8")
        except UnicodeDecodeError as exc:
            findings.append(
                {
                    "check": "encoding_utf8_valid",
                    "severity": "FAIL",
                    "path": str(path),
                    "line": None,
                    "message": f"{ext} file is not valid UTF-8: {exc}",
                }
            )
            return findings
    elif ext == ".ps1":
        try:
            decoded_text = raw.decode("utf-8-sig" if has_bom else "utf-8")
        except UnicodeDecodeError as exc:
            findings.append(
                {
                    "check": "encoding_utf8_valid",
                    "severity": "FAIL",
                    "path": str(path),
                    "line": None,
                    "message": f".ps1 file is not valid UTF-8: {exc}",
                }
            )
            return findings
        if has_cjk_or_non_ascii(decoded_text) and not has_bom:
            findings.append(
                {
                    "check": "encoding_ps1_bom",
                    "severity": "FAIL",
                    "path": str(path),
                    "line": 1,
                    "message": ".ps1 with Chinese/non-ASCII characters must be UTF-8 WITH BOM",
                }
            )
    elif ext in TEXT_SCAN_EXTS or path.name.lower().startswith(".env"):
        try:
            decoded_text = raw.decode("utf-8-sig" if has_bom else "utf-8")
        except UnicodeDecodeError:
            # Best-effort text scan for non-UTF8 generic text files
            decoded_text = raw.decode("utf-8", errors="ignore")

    if decoded_text is None:
        return findings

    lines = decoded_text.splitlines()
    for lineno, line in enumerate(lines, start=1):
        for match in _GITHUB_PAT_RE.finditer(line):
            token_val = match.group(0)
            if not is_placeholder(token_val):
                findings.append(
                    {
                        "check": "secret_github_pat",
                        "severity": "FAIL",
                        "path": str(path),
                        "line": lineno,
                        "message": "Potential GitHub PAT detected",
                    }
                )

        for match in _FEISHU_WEBHOOK_RE.finditer(line):
            hook_id = match.group(1)
            if not is_placeholder(hook_id) and not is_placeholder(match.group(0)):
                findings.append(
                    {
                        "check": "secret_feishu_webhook",
                        "severity": "FAIL",
                        "path": str(path),
                        "line": lineno,
                        "message": "Real Feishu webhook URL detected",
                    }
                )

        if not allow_personal_paths and ext in CODE_TEMPLATE_EXTS:
            for match in _PERSONAL_USER_PATH_RE.finditer(line):
                username = match.group(1)
                if not is_placeholder(username):
                    findings.append(
                        {
                            "check": "hardcoded_personal_path",
                            "severity": "FAIL",
                            "path": str(path),
                            "line": lineno,
                            "message": f"Hardcoded personal user path detected ({match.group(0)})",
                        }
                    )
            for match in _D_DRIVE_PATH_RE.finditer(line):
                tail = match.group(1)
                if not is_placeholder(tail):
                    findings.append(
                        {
                            "check": "hardcoded_personal_path",
                            "severity": "FAIL",
                            "path": str(path),
                            "line": lineno,
                            "message": f"Hardcoded D: drive path detected ({match.group(0)})",
                        }
                    )

    return findings


def run_test_command(cmd: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Execute optional --test-cmd and return result metadata plus optional failure."""
    proc = subprocess.run(
        cmd,
        shell=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    result = {
        "command": cmd,
        "exit_code": proc.returncode,
        "passed": proc.returncode == 0,
        "stdout_tail": proc.stdout[-1000:] if proc.stdout else "",
        "stderr_tail": proc.stderr[-1000:] if proc.stderr else "",
    }
    if proc.returncode != 0:
        finding = {
            "check": "test_cmd",
            "severity": "FAIL",
            "path": "<test-cmd>",
            "line": None,
            "message": f"Test command failed with exit code {proc.returncode}: {cmd}",
        }
        return result, finding
    return result, None


def run_gate(
    targets: list[str],
    test_cmd: str | None = None,
    allow_personal_paths: bool = False,
) -> dict[str, Any]:
    """Run all gate checks and return structured report dictionary."""
    files, findings = collect_target_files(targets)
    for fpath in files:
        findings.extend(scan_file(fpath, allow_personal_paths=allow_personal_paths))

    test_result: dict[str, Any] | None = None
    if test_cmd:
        test_result, test_finding = run_test_command(test_cmd)
        if test_finding is not None:
            findings.append(test_finding)

    passed = len(findings) == 0
    return {
        "verdict": "PASS" if passed else "FAIL",
        "passed": passed,
        "targets": targets,
        "files_checked": len(files),
        "finding_count": len(findings),
        "findings": findings,
        "test_cmd": test_result,
    }


def format_report_text(report: dict[str, Any]) -> str:
    """Format gate report as readable plain text."""
    lines = [
        f"GATE CHECK: {report['verdict']}",
        f"Files checked: {report['files_checked']}",
        f"Findings: {report['finding_count']}",
    ]
    if report.get("test_cmd"):
        tc = report["test_cmd"]
        status = "PASS" if tc["passed"] else f"FAIL (exit {tc['exit_code']})"
        lines.append(f"Test command: {status} -> {tc['command']}")

    if report["findings"]:
        lines.append("")
        lines.append("Details:")
        for item in report["findings"]:
            loc = item["path"]
            if item["line"] is not None:
                loc = f"{loc}:{item['line']}"
            lines.append(f"  - [{item['check']}] {loc} :: {item['message']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic G2/G3 quality gate pre-check."
    )
    parser.add_argument(
        "--target",
        action="append",
        required=True,
        help="File or directory to check (repeatable).",
    )
    parser.add_argument(
        "--test-cmd",
        default=None,
        help="Optional shell command to run; exit code must be 0.",
    )
    parser.add_argument(
        "--allow-personal-paths",
        action="store_true",
        help="Allow hardcoded user-profile or D-drive paths in code/templates.",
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
    report = run_gate(
        targets=args.target,
        test_cmd=args.test_cmd,
        allow_personal_paths=args.allow_personal_paths,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_report_text(report))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
