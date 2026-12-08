#!/usr/bin/env python3
"""
plugin-vault Universal Project Registrar & Count Auto-Sync (zero external deps).

Subcommands:
  register     Register or update a project in manifest.json and projects/<name>/README.md.
  sync-counts  Recount manifest.json projects and skills/*/SKILL.md, syncing README.md & STATUS.md.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PROXY_URL = "http://127.0.0.1:7897"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

STORAGE_META: dict[str, tuple[str, str]] = {
    "resident": ("resident", "已就位"),
    "on-demand": ("on-demand", "按需拉取"),
    "archive": ("archived", "已停用"),
}

# Targeted regexes for README.md and STATUS.md so unrelated prose/numbers are never touched.
README_PROJECT_RE = re.compile(
    r"(`manifest\.json`[^\r\n]*?(?:收录|共)\s*)(\d+)(\s*个(?:开源)?项目)"
)
README_SKILL_RE = re.compile(
    r"(`skills/`[^\r\n]*?(?:包含|共有|共|\||（|\()\s*)(\d+)(\s*个(?:标准化(?:\s*AI)?\s*)?技能包?)"
)
STATUS_SKILL_RE = re.compile(
    r"(`skills/`\s*)(\d+)(\s*个(?:(?:标准化(?:\s*AI)?\s*)?技能包?)?)"
)
STATUS_PROJECT_RE = re.compile(
    r"((?:清点总数|项目总数)\s*[|｜:：]\s*)(\d+)(\s*个(?:开源)?项目)"
)
STATUS_PROJECT_MANIFEST_RE = re.compile(
    r"((?:清点总数|项目总数|收录|共有|共)\s*[|｜:：]?\s*)(\d+)(\s*个(?:开源)?项目[^\r\n]*`manifest\.json`)"
)


def configure_stdio() -> None:
    """Ensure UTF-8 output on Windows PowerShell 5.1."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def find_vault_root(vault_arg: str | None) -> Path:
    """Resolve vault root from --vault or by searching upwards for manifest.json."""
    if vault_arg:
        candidate = Path(vault_arg).expanduser().resolve()
        if not (candidate / "manifest.json").is_file():
            raise FileNotFoundError(
                f"manifest.json not found in specified --vault directory: {candidate}"
            )
        return candidate

    search_roots = [Path.cwd().resolve(), Path(__file__).resolve().parent]
    seen: set[Path] = set()
    for base in search_roots:
        for directory in (base, *base.parents):
            if directory in seen:
                continue
            seen.add(directory)
            if (directory / "manifest.json").is_file():
                return directory

    raise FileNotFoundError(
        "Could not auto-detect plugin-vault root (manifest.json not found upwards). "
        "Pass --vault <dir> explicitly."
    )


def validate_repo(repo: str) -> str:
    """Validate and normalize owner/repo identifier."""
    cleaned = repo.strip()
    if cleaned.startswith("https://github.com/"):
        cleaned = cleaned[len("https://github.com/") :]
    elif cleaned.startswith("http://github.com/"):
        cleaned = cleaned[len("http://github.com/") :]
    cleaned = cleaned.rstrip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    if not REPO_RE.match(cleaned):
        raise ValueError(f"Invalid --repo {repo!r}: expected 'owner/repo' format.")
    return cleaned


def is_port_open(host: str = "127.0.0.1", port: int = 7897, timeout: float = 0.5) -> bool:
    """Check whether local proxy port is reachable."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _run_gh_repo_api(repo: str, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Call gh api repos/<owner/repo> and parse JSON response."""
    res = subprocess.run(
        ["gh", "api", f"repos/{repo}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        env=env,
    )
    if res.returncode != 0:
        detail = (res.stderr or res.stdout or f"exit={res.returncode}").strip()
        raise RuntimeError(detail)
    data = json.loads(res.stdout)
    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected gh api payload type for {repo}")
    return data


def _fetch_urllib_repo_api(repo: str, use_proxy: bool = False) -> dict[str, Any]:
    """Fallback unauthenticated GitHub REST API fetch via urllib."""
    url = f"https://api.github.com/repos/{repo}"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "plugin-vault-register",
        },
    )
    handlers: list[urllib.request.BaseHandler] = []
    if use_proxy:
        handlers.append(urllib.request.ProxyHandler({"http": PROXY_URL, "https": PROXY_URL}))
    opener = urllib.request.build_opener(*handlers)
    with opener.open(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected GitHub API payload type for {repo}")
    return data


def fetch_github_description(repo: str) -> str:
    """Fetch repository description via gh api, retrying with local proxy if needed."""
    errors: list[str] = []

    try:
        data = _run_gh_repo_api(repo)
        desc = str(data.get("description") or "").strip()
        return desc or f"{repo} repository"
    except (OSError, subprocess.SubprocessError, RuntimeError, json.JSONDecodeError) as exc:
        errors.append(f"gh direct: {exc}")

    proxy_available = is_port_open("127.0.0.1", 7897)
    if proxy_available:
        proxy_env = os.environ.copy()
        proxy_env["HTTP_PROXY"] = PROXY_URL
        proxy_env["HTTPS_PROXY"] = PROXY_URL
        try:
            data = _run_gh_repo_api(repo, env=proxy_env)
            desc = str(data.get("description") or "").strip()
            return desc or f"{repo} repository"
        except (OSError, subprocess.SubprocessError, RuntimeError, json.JSONDecodeError) as exc:
            errors.append(f"gh proxy ({PROXY_URL}): {exc}")

        try:
            data = _fetch_urllib_repo_api(repo, use_proxy=True)
            desc = str(data.get("description") or "").strip()
            return desc or f"{repo} repository"
        except (urllib.error.URLError, OSError, RuntimeError, json.JSONDecodeError) as exc:
            errors.append(f"urllib proxy ({PROXY_URL}): {exc}")
    else:
        try:
            data = _fetch_urllib_repo_api(repo, use_proxy=False)
            desc = str(data.get("description") or "").strip()
            return desc or f"{repo} repository"
        except (urllib.error.URLError, OSError, RuntimeError, json.JSONDecodeError) as exc:
            errors.append(f"urllib direct: {exc}")

    raise RuntimeError(
        f"Failed to fetch description for {repo} ({'; '.join(errors)}). "
        "Provide --desc explicitly."
    )


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    """Read and validate manifest.json."""
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
        raise ValueError(f"Invalid manifest.json structure (expected 'plugins' list): {manifest_path}")
    return data


def count_vault_assets(vault_root: Path) -> tuple[int, int]:
    """Return (project_count, skill_count) from manifest.json and skills/*/SKILL.md."""
    manifest = load_manifest(vault_root / "manifest.json")
    project_count = len(manifest["plugins"])

    skills_dir = vault_root / "skills"
    skill_count = 0
    if skills_dir.is_dir():
        for entry in skills_dir.iterdir():
            if not entry.is_dir():
                continue
            if entry.name == ".system":
                continue
            if (entry / "SKILL.md").is_file():
                skill_count += 1

    return project_count, skill_count


def _replace_counts_in_text(
    text: str,
    project_patterns: tuple[re.Pattern[str], ...],
    skill_patterns: tuple[re.Pattern[str], ...],
    project_count: int,
    skill_count: int,
) -> tuple[str, list[int], list[int]]:
    """Apply targeted line-level count replacements and collect previous values."""
    proj_before: list[int] = []
    skill_before: list[int] = []
    out_lines: list[str] = []

    for line in text.splitlines(keepends=True):
        updated = line
        for pat in project_patterns:
            if pat.search(updated):
                def _sub_proj(m: re.Match[str]) -> str:
                    proj_before.append(int(m.group(2)))
                    return f"{m.group(1)}{project_count}{m.group(3)}"

                updated = pat.sub(_sub_proj, updated)
                break

        for pat in skill_patterns:
            if pat.search(updated):
                def _sub_skill(m: re.Match[str]) -> str:
                    skill_before.append(int(m.group(2)))
                    return f"{m.group(1)}{skill_count}{m.group(3)}"

                updated = pat.sub(_sub_skill, updated)
                break

        out_lines.append(updated)

    return "".join(out_lines), proj_before, skill_before


def sync_markdown_counts(
    vault_root: Path,
    project_count: int,
    skill_count: int,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Update project and skill counts in README.md and STATUS.md safely."""
    targets: dict[str, tuple[tuple[re.Pattern[str], ...], tuple[re.Pattern[str], ...]]] = {
        "README.md": ((README_PROJECT_RE,), (README_SKILL_RE,)),
        "STATUS.md": ((STATUS_PROJECT_RE, STATUS_PROJECT_MANIFEST_RE), (STATUS_SKILL_RE,)),
    }

    results: dict[str, Any] = {}
    for filename, (proj_pats, skill_pats) in targets.items():
        file_path = vault_root / filename
        if not file_path.is_file():
            results[filename] = {"exists": False, "changed": False}
            continue

        original = file_path.read_text(encoding="utf-8")
        updated, proj_before, skill_before = _replace_counts_in_text(
            original, proj_pats, skill_pats, project_count, skill_count
        )
        changed = updated != original
        if changed and not dry_run:
            file_path.write_text(updated, encoding="utf-8")

        results[filename] = {
            "exists": True,
            "changed": changed,
            "projects_before": proj_before,
            "projects_after": project_count if proj_before else None,
            "skills_before": skill_before,
            "skills_after": skill_count if skill_before else None,
        }

    return results


def get_storage_label(local_status: str, project_type: str) -> str:
    """Match gen-project-dirs.ps1 Get-Storage label rules."""
    if local_status in ("仅登记", "按需拉取"):
        return "按需（未下载）"
    if local_status == "已停用":
        return "已归档（不加载）"
    if project_type == "skill":
        return "常驻（技能目录）"
    return "常驻（D 盘）"


def default_run_instruction(name: str, storage: str, project_type: str) -> str:
    """Build default run field when --run is omitted."""
    if storage == "on-demand":
        return f"按需使用 scripts/fetch-project.ps1 -Name {name} 拉取"
    if storage == "archive":
        return "已归档，不再加载"
    if project_type == "node":
        return "npm install && npm run dev"
    if project_type == "python":
        return "py -m venv .venv && .venv\\Scripts\\pip install -r requirements.txt"
    return "按项目 README 安装并运行"


def build_project_readme(vault_root: Path, entry: dict[str, Any], plugins_root: str) -> str:
    """Render projects/<name>/README.md following gen-project-dirs.ps1 archive template."""
    name = str(entry["name"])
    dir_name = str(entry.get("dir") or name)
    upstream = str(entry["upstream"])
    cat = str(entry["cat"])
    project_type = str(entry["type"])
    local_status = str(entry["local"])
    desc = str(entry["desc"])
    run_cmd = str(entry["run"])

    storage_label = get_storage_label(local_status, project_type)
    doc_path = vault_root / "docs" / f"{name}.md"
    if doc_path.is_file():
        doc_line = f"- 详细说明：[docs/{name}.md](../../docs/{name}.md)"
    else:
        doc_line = "- 详细说明：暂无（见下方用途与运行）"

    keep_target = f"{plugins_root.rstrip('\\/')}\\{dir_name}" if plugins_root else f"plugins\\{dir_name}"

    lines = [
        f"# {name}",
        "",
        f"- 上游：https://github.com/{upstream}",
        f"- 分类：{cat} ｜ 类型：{project_type}",
        f"- 存放：{storage_label}",
        f"- 用途：{desc}",
        f"- 运行：{run_cmd}",
        f"- 按需拉取：`powershell -ExecutionPolicy Bypass -File scripts\\fetch-project.ps1 -Name {name}`（默认临时目录，跑完 -Clean）",
        f"- 要转常驻：同上加 `-Keep`，落到 `{keep_target}`",
        doc_line,
        "- 返回总索引：[PROJECTS.md](../../PROJECTS.md)",
        "",
        "---",
        "",
        "存放规则：基础能力、高频或大用量才常驻 D 盘；其余按需拉取，用完清理。",
    ]
    return "\n".join(lines) + "\n"


def cmd_register(args: argparse.Namespace) -> dict[str, Any]:
    """Handle the register subcommand."""
    vault_root = find_vault_root(args.vault)
    repo = validate_repo(args.repo)
    repo_name = repo.split("/", 1)[1]
    name = (args.name or repo_name).strip()
    if not name or "/" in name or "\\" in name:
        raise ValueError(f"Invalid --name {name!r}")

    manifest_path = vault_root / "manifest.json"
    manifest = load_manifest(manifest_path)
    plugins: list[dict[str, Any]] = manifest["plugins"]

    match_index: int | None = None
    for idx, item in enumerate(plugins):
        existing_name = str(item.get("name") or "").lower()
        existing_upstream = str(item.get("upstream") or "").lower()
        if existing_name == name.lower() or existing_upstream == repo.lower():
            match_index = idx
            break

    if match_index is not None and not args.update:
        existing = plugins[match_index]
        raise ValueError(
            f"Project already registered (name={existing.get('name')!r}, "
            f"upstream={existing.get('upstream')!r}). Pass --update to overwrite."
        )

    desc = args.desc.strip() if args.desc is not None else ""
    if args.desc is None:
        desc = fetch_github_description(repo)
    if not desc:
        raise ValueError("--desc must not be empty.")

    storage_value, local_label = STORAGE_META[args.storage]
    run_cmd = (
        args.run.strip()
        if args.run is not None and args.run.strip()
        else default_run_instruction(name, args.storage, args.type)
    )

    if match_index is not None:
        entry = dict(plugins[match_index])
        action = "updated"
    else:
        entry = {
            "name": name,
            "dir": name,
            "upstream": repo,
            "fork": None,
            "commit": "",
        }
        action = "created"

    entry.update(
        {
            "name": name,
            "dir": str(entry.get("dir") or name),
            "upstream": repo,
            "type": args.type,
            "desc": desc,
            "run": run_cmd,
            "cat": args.category,
            "local": local_label,
            "storage": storage_value,
        }
    )

    if match_index is not None:
        plugins[match_index] = entry
    else:
        plugins.append(entry)

    manifest["generatedAt"] = datetime.date.today().isoformat()
    plugins_root = str(manifest.get("root") or "plugins")
    readme_path = vault_root / "projects" / name / "README.md"
    readme_content = build_project_readme(vault_root, entry, plugins_root)

    if not args.dry_run:
        manifest_path.write_text(
            json.dumps(manifest, indent=4, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        readme_path.parent.mkdir(parents=True, exist_ok=True)
        readme_path.write_text(readme_content, encoding="utf-8")

    sync_result: dict[str, Any] | None = None
    if args.sync_counts:
        # In dry-run, use the post-register in-memory count so preview matches real run.
        project_count = len(plugins)
        _, skill_count = count_vault_assets(vault_root)
        sync_files = sync_markdown_counts(
            vault_root, project_count, skill_count, dry_run=args.dry_run
        )
        sync_result = {
            "counts": {"projects": project_count, "skills": skill_count},
            "files": sync_files,
        }

    return {
        "ok": True,
        "command": "register",
        "action": action,
        "dry_run": bool(args.dry_run),
        "vault": str(vault_root),
        "project": entry,
        "manifest_path": str(manifest_path),
        "readme_path": str(readme_path),
        "total_projects": len(plugins),
        "sync_counts": sync_result,
    }


def cmd_sync_counts(args: argparse.Namespace) -> dict[str, Any]:
    """Handle the sync-counts subcommand."""
    vault_root = find_vault_root(args.vault)
    project_count, skill_count = count_vault_assets(vault_root)
    files_result = sync_markdown_counts(
        vault_root, project_count, skill_count, dry_run=bool(args.dry_run)
    )
    return {
        "ok": True,
        "command": "sync-counts",
        "dry_run": bool(args.dry_run),
        "vault": str(vault_root),
        "counts": {"projects": project_count, "skills": skill_count},
        "files": files_result,
    }


def _format_sync_human(files_result: dict[str, Any], dry_run: bool) -> list[str]:
    """Format sync-counts per-file summary lines."""
    lines: list[str] = []
    suffix = " (dry-run)" if dry_run else ""
    for fname, info in files_result.items():
        if not info.get("exists"):
            lines.append(f"  {fname}: missing (skipped)")
            continue
        parts: list[str] = []
        if info.get("projects_before"):
            parts.append(f"projects {info['projects_before']} -> {info['projects_after']}")
        if info.get("skills_before"):
            parts.append(f"skills {info['skills_before']} -> {info['skills_after']}")
        status = f"updated{suffix}" if info.get("changed") else "unchanged"
        detail = "; ".join(parts) if parts else "no matching count lines"
        lines.append(f"  {fname}: {detail} [{status}]")
    return lines


def print_human(result: dict[str, Any]) -> None:
    """Print concise human-readable report."""
    cmd = result.get("command")
    dry_note = " [DRY-RUN]" if result.get("dry_run") else ""
    if cmd == "register":
        proj = result["project"]
        print(
            f"[register{dry_note}] {result['action']}: {proj['name']} "
            f"({proj['upstream']}) | cat={proj['cat']} type={proj['type']} storage={proj['storage']}"
        )
        print(f"  manifest: {result['manifest_path']} (total={result['total_projects']})")
        print(f"  archive : {result['readme_path']}")
        if result.get("sync_counts"):
            sc = result["sync_counts"]
            print(
                f"  sync-counts: projects={sc['counts']['projects']}, "
                f"skills={sc['counts']['skills']}"
            )
            for line in _format_sync_human(sc["files"], bool(result.get("dry_run"))):
                print(f"  {line}")
    elif cmd == "sync-counts":
        counts = result["counts"]
        print(f"[sync-counts{dry_note}] vault={result['vault']}")
        print(f"  actual counts: projects={counts['projects']}, skills={counts['skills']}")
        for line in _format_sync_human(result["files"], bool(result.get("dry_run"))):
            print(line)


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="register_project.py",
        description="plugin-vault universal project registrar and count auto-sync.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    reg = sub.add_parser("register", help="Register or update a project in manifest.json.")
    reg.add_argument("--vault", help="Path to plugin-vault root (auto-detects upwards if omitted).")
    reg.add_argument("--repo", required=True, help="GitHub repository in owner/repo format.")
    reg.add_argument("--name", help="Project name (defaults to repo name).")
    reg.add_argument("--category", default="AI", help="Project category (default: AI).")
    reg.add_argument("--type", default="python", help="Project type (default: python).")
    reg.add_argument(
        "--storage",
        default="on-demand",
        choices=("resident", "on-demand", "archive"),
        help="Storage mode (default: on-demand).",
    )
    reg.add_argument("--desc", help="Project description (fetched via gh api if omitted).")
    reg.add_argument("--run", help="Run instruction.")
    reg.add_argument("--update", action="store_true", help="Update existing project if present.")
    reg.add_argument(
        "--sync-counts",
        action="store_true",
        help="Also sync project and skill counts in README.md and STATUS.md.",
    )
    reg.add_argument("--dry-run", action="store_true", help="Preview without modifying files.")
    reg.add_argument("--json", action="store_true", help="Output JSON.")

    sync = sub.add_parser(
        "sync-counts", help="Sync project and skill counts into README.md and STATUS.md."
    )
    sync.add_argument("--vault", help="Path to plugin-vault root (auto-detects upwards if omitted).")
    sync.add_argument("--dry-run", action="store_true", help="Preview without modifying files.")
    sync.add_argument("--json", action="store_true", help="Output JSON.")

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "register":
            result = cmd_register(args)
        elif args.command == "sync-counts":
            result = cmd_sync_counts(args)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except Exception as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print_human(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
