#!/usr/bin/env python3
"""
v0.3 Skill Codification & Vault Publisher (zero external dependencies).

Packages verified scripts and workflows into:
  <plugin-vault>/skills/<name>/
with built-in secret guardrails, README regeneration, Antigravity mirror
installation, and Git commit/push (with proxy + GitHub Git Data API fallback).
"""

from __future__ import annotations

import argparse
import base64
import fnmatch
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import paths_util

DEFAULT_VAULT_ROOT = paths_util.PLUGIN_VAULT_HOME


def _load_mirror_dirs() -> tuple[Path, ...]:
    """Gemini plugin mirror + optional extra_plugin_mirrors from config."""
    gemini_mirror = (
        paths_util.USER_HOME / ".gemini" / "config" / "plugins" / "agent-company-vault" / "skills"
    )
    mirrors: list[Path] = [gemini_mirror]
    extras = paths_util.load_config().get("extra_plugin_mirrors") or []
    if isinstance(extras, list):
        for item in extras:
            text = str(item or "").strip()
            if not text:
                continue
            resolved = paths_util.resolve_company_path(text)
            if resolved not in mirrors:
                mirrors.append(resolved)
    return tuple(mirrors)


AGY_MIRROR_DIRS = _load_mirror_dirs()
PROXY_URL = "http://127.0.0.1:7897"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

BLOCKED_BASENAME_PATTERNS = (
    "*.local.json",
    ".env*",
    "*secret*",
    "*token*",
)

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GitHub classic PAT", re.compile(r"ghp_([A-Za-z0-9_]+)")),
    ("GitHub OAuth token", re.compile(r"gho_([A-Za-z0-9_]+)")),
    ("GitHub fine-grained PAT", re.compile(r"github_pat_([A-Za-z0-9_]+)")),
    (
        "Feishu webhook URL",
        re.compile(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/([a-zA-Z0-9-]{16,})"),
    ),
)


def configure_stdio() -> None:
    """Ensure UTF-8 stdout/stderr on Windows PowerShell 5.1."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def is_obvious_placeholder(suffix: str) -> bool:
    """Allow obvious placeholder values such as xxxxxxxx or ****."""
    cleaned = suffix.lower().replace("-", "").replace("_", "")
    if cleaned and set(cleaned) <= {"x", "*"}:
        return True
    return suffix.lower() in {
        "placeholder",
        "your_token_here",
        "your-token-here",
        "example_token",
    }


def scan_text_for_secrets(text: str, source_label: str) -> list[str]:
    """Return human-readable violation messages for any non-placeholder secret matches."""
    violations: list[str] = []
    for label, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            suffix = match.group(1)
            if is_obvious_placeholder(suffix):
                continue
            violations.append(f"{source_label}: matched {label} pattern")
    return violations


def validate_inputs(
    name: str,
    description: str,
    body_file: Path,
    files: list[Path],
) -> tuple[str, str, list[Path]]:
    """Validate skill name, description, body file, attached files, and security rules."""
    if not NAME_RE.match(name):
        raise ValueError(
            f"Invalid --name {name!r}: must match ^[a-z0-9][a-z0-9-]*$"
        )

    clean_desc = " ".join(description.splitlines()).strip()
    if not clean_desc:
        raise ValueError("--description must not be empty.")

    if not body_file.exists() or not body_file.is_file():
        raise ValueError(f"--body-file not found or not a file: {body_file}")

    body_text = body_file.read_text(encoding="utf-8")

    violations: list[str] = []
    violations.extend(scan_text_for_secrets(clean_desc, "--description"))
    violations.extend(scan_text_for_secrets(body_text, f"--body-file ({body_file})"))

    resolved_files: list[Path] = []
    seen_basenames: dict[str, Path] = {}
    for file_path in files:
        if not file_path.exists() or not file_path.is_file():
            raise ValueError(f"Attached file not found or not a file: {file_path}")

        basename = file_path.name
        lower_name = basename.lower()
        for pat in BLOCKED_BASENAME_PATTERNS:
            if fnmatch.fnmatch(lower_name, pat):
                violations.append(
                    f"Blocked sensitive filename '{basename}' (matches '{pat}'): {file_path}"
                )
                break

        if lower_name in seen_basenames:
            raise ValueError(
                f"Duplicate basename '{basename}' in --files: "
                f"{seen_basenames[lower_name]} vs {file_path}"
            )
        seen_basenames[lower_name] = file_path

        try:
            content = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ValueError(f"Failed to read {file_path}: {exc}") from exc

        violations.extend(scan_text_for_secrets(content, str(file_path)))
        resolved_files.append(file_path)

    if violations:
        raise ValueError("Security guardrail rejected input:\n  - " + "\n  - ".join(violations))

    return clean_desc, body_text, resolved_files


def format_skill_md(name: str, description: str, body_text: str) -> str:
    """Build SKILL.md content with YAML frontmatter and body."""
    escaped_desc = description.replace("\\", "\\\\").replace('"', '\\"')
    body_clean = body_text.lstrip("\r\n").rstrip() + "\n"
    return (
        "---\n"
        f"name: {name}\n"
        f'description: "{escaped_desc}"\n'
        "---\n\n"
        f"{body_clean}"
    )


def extract_skill_description_sync_parity(skill_dir: Path) -> str:
    """Match sync-skills.ps1 Get-SkillDescription logic on SKILL.md."""
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return ""
    lines = skill_md.read_text(encoding="utf-8", errors="replace").splitlines()[:15]
    for line in lines:
        m = re.match(r'^\s*description:\s*"?(.*?)"?\s*$', line)
        if m:
            return m.group(1)
    return ""


def regenerate_skills_readme(skills_root: Path) -> Path:
    """Regenerate skills/README.md using the exact structure and wording of sync-skills.ps1."""
    trae_skills_dir = paths_util.USER_HOME / ".trae-cn" / "skills"
    lines: list[str] = [
        "# 我的 Trae 技能库",
        "",
        f"本仓库备份本机 `{trae_skills_dir}` 下的全部技能，每个技能一个独立文件夹。",
        "",
        "## 技能清单",
        "",
    ]

    skill_dirs = sorted(
        (p for p in skills_root.iterdir() if p.is_dir() and not p.name.startswith(".")),
        key=lambda p: p.name.lower(),
    )
    for skill_dir in skill_dirs:
        desc = extract_skill_description_sync_parity(skill_dir)
        if desc:
            lines.append(f"- `{skill_dir.name}` — {desc}")
        else:
            lines.append(f"- `{skill_dir.name}`")

    lines.extend(
        [
            "",
            "## 恢复方式（换电脑 / 重装）",
            "",
            f"把需要的技能文件夹整体复制回 `{trae_skills_dir}` 即可，无需其他配置。",
            "",
            "## 同步机制",
            "",
            "- 本机新增技能 -> 自动复制进本仓库对应文件夹 -> 自动提交并推送到 GitHub",
            "- GitHub 上新增的技能文件夹 -> 自动复制回本机技能目录",
            "- 每天定时执行一次",
        ]
    )

    readme_path = skills_root / "README.md"
    readme_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return readme_path


def copy_skill_to_mirrors(skill_src: Path, name: str, mirrors: tuple[Path, ...]) -> list[Path]:
    """Physically mirror skills/<name>/ to Antigravity plugin skill directories (no junctions)."""
    installed: list[Path] = []
    for mirror_skills_root in mirrors:
        mirror_skills_root.mkdir(parents=True, exist_ok=True)
        dst = mirror_skills_root / name
        if dst.exists() or dst.is_symlink():
            shutil.rmtree(dst)
        shutil.copytree(skill_src, dst)
        installed.append(dst)
    return installed


def is_port_open(host: str = "127.0.0.1", port: int = 7897, timeout: float = 0.5) -> bool:
    """Check whether local proxy port is reachable."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def run_git(
    repo_dir: Path,
    args: list[str],
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run git -C <repo_dir> with UTF-8 output capture."""
    res = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if check and res.returncode != 0:
        detail = (res.stderr or res.stdout or f"exit={res.returncode}").strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {detail}")
    return res


def commit_skill_changes(vault_root: Path, name: str) -> str:
    """Stage skills/<name> and skills/README.md and commit if staged diff is non-empty."""
    run_git(vault_root, ["add", f"skills/{name}", "skills/README.md"])
    diff_check = run_git(vault_root, ["diff", "--cached", "--quiet"], check=False)
    if diff_check.returncode == 0:
        return "skipped_clean"
    if diff_check.returncode != 1:
        detail = (diff_check.stderr or diff_check.stdout).strip()
        raise RuntimeError(f"git diff --cached --quiet failed: {detail}")
    run_git(vault_root, ["commit", "-m", f"skills: 沉淀技能 {name}"])
    sha = run_git(vault_root, ["rev-parse", "--short", "HEAD"]).stdout.strip()
    return f"committed:{sha}"


def parse_github_owner_repo(remote_url: str) -> str:
    """Extract owner/repo from https or ssh GitHub remote URL."""
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", remote_url.strip())
    if not m:
        raise RuntimeError(f"Unsupported GitHub remote URL: {remote_url}")
    return m.group(1)


def github_api_request(
    method: str,
    url: str,
    token: str,
    payload: dict[str, Any] | None = None,
    use_proxy: bool = False,
) -> dict[str, Any]:
    """Perform authenticated GitHub REST API request via urllib."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "agent-company-v03-codify",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    body: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    handlers: list[urllib.request.BaseHandler] = []
    if use_proxy:
        handlers.append(urllib.request.ProxyHandler({"http": PROXY_URL, "https": PROXY_URL}))
    opener = urllib.request.build_opener(*handlers)
    with opener.open(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def push_via_github_git_data_api(vault_root: Path) -> str:
    """Fallback push using gh auth token + GitHub Git Data API, then align local git."""
    token_res = subprocess.run(
        ["gh", "auth", "token"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if token_res.returncode != 0 or not token_res.stdout.strip():
        raise RuntimeError(f"gh auth token failed: {token_res.stderr.strip()}")
    token = token_res.stdout.strip()

    remote_url = run_git(vault_root, ["remote", "get-url", "origin"]).stdout.strip()
    owner_repo = parse_github_owner_repo(remote_url)
    api_base = f"https://api.github.com/repos/{owner_repo}"

    use_proxy = False
    try:
        ref_data = github_api_request("GET", f"{api_base}/git/ref/heads/main", token, use_proxy=False)
    except (urllib.error.URLError, TimeoutError, OSError):
        if not is_port_open("127.0.0.1", 7897):
            raise
        use_proxy = True
        ref_data = github_api_request("GET", f"{api_base}/git/ref/heads/main", token, use_proxy=True)

    remote_head_sha = str(ref_data["object"]["sha"])
    remote_commit = github_api_request(
        "GET", f"{api_base}/git/commits/{remote_head_sha}", token, use_proxy=use_proxy
    )
    remote_tree_sha = str(remote_commit["tree"]["sha"])

    # Fetch remote base commit if missing locally so we can diff remote_head_sha..HEAD cleanly
    fetch_env = os.environ.copy()
    if use_proxy:
        fetch_env["HTTP_PROXY"] = PROXY_URL
        fetch_env["HTTPS_PROXY"] = PROXY_URL
    run_git(vault_root, ["fetch", "origin", "main"], env=fetch_env, check=False)

    diff_res = run_git(
        vault_root,
        ["diff", "--name-status", "-z", remote_head_sha, "HEAD"],
        check=False,
    )
    if diff_res.returncode != 0:
        raise RuntimeError(
            f"Cannot compute diff between {remote_head_sha} and HEAD: {diff_res.stderr.strip()}"
        )

    parts = [p for p in diff_res.stdout.split("\0") if p != ""]
    tree_entries: list[dict[str, Any]] = []
    idx = 0
    while idx < len(parts):
        status = parts[idx]
        idx += 1
        if status.startswith(("R", "C")):
            old_path = parts[idx]
            new_path = parts[idx + 1]
            idx += 2
            tree_entries.append({"path": old_path, "mode": "100644", "type": "blob", "sha": None})
            target_path = new_path
        else:
            target_path = parts[idx]
            idx += 1
            if status == "D":
                tree_entries.append({"path": target_path, "mode": "100644", "type": "blob", "sha": None})
                continue

        ls_out = run_git(vault_root, ["ls-tree", "HEAD", "--", target_path]).stdout.strip()
        mode = ls_out.split()[0] if ls_out else "100644"
        blob_bytes = subprocess.run(
            ["git", "-C", str(vault_root), "cat-file", "blob", f"HEAD:{target_path}"],
            capture_output=True,
            check=True,
        ).stdout
        blob_resp = github_api_request(
            "POST",
            f"{api_base}/git/blobs",
            token,
            payload={
                "content": base64.b64encode(blob_bytes).decode("ascii"),
                "encoding": "base64",
            },
            use_proxy=use_proxy,
        )
        tree_entries.append(
            {
                "path": target_path,
                "mode": mode,
                "type": "blob",
                "sha": blob_resp["sha"],
            }
        )

    if not tree_entries:
        return f"up_to_date:{remote_head_sha[:7]}"

    new_tree = github_api_request(
        "POST",
        f"{api_base}/git/trees",
        token,
        payload={"base_tree": remote_tree_sha, "tree": tree_entries},
        use_proxy=use_proxy,
    )
    commit_msg = run_git(vault_root, ["log", "-1", "--format=%B", "HEAD"]).stdout.strip()
    new_commit = github_api_request(
        "POST",
        f"{api_base}/git/commits",
        token,
        payload={
            "message": commit_msg,
            "tree": new_tree["sha"],
            "parents": [remote_head_sha],
        },
        use_proxy=use_proxy,
    )
    github_api_request(
        "PATCH",
        f"{api_base}/git/refs/heads/main",
        token,
        payload={"sha": new_commit["sha"]},
        use_proxy=use_proxy,
    )

    run_git(vault_root, ["fetch", "origin", "main"], env=fetch_env)
    run_git(vault_root, ["reset", "--soft", "origin/main"])
    run_git(vault_root, ["reset", "HEAD"], check=False)
    return f"pushed_api:{str(new_commit['sha'])[:7]}"


def push_vault(vault_root: Path) -> str:
    """Push main branch to origin using git push (with proxy retry) then Git Data API fallback."""
    direct = run_git(vault_root, ["push", "origin", "main"], check=False)
    if direct.returncode == 0:
        sha = run_git(vault_root, ["rev-parse", "--short", "HEAD"]).stdout.strip()
        return f"pushed_git:{sha}"

    if is_port_open("127.0.0.1", 7897):
        proxy_env = os.environ.copy()
        proxy_env["HTTP_PROXY"] = PROXY_URL
        proxy_env["HTTPS_PROXY"] = PROXY_URL
        proxied = run_git(vault_root, ["push", "origin", "main"], env=proxy_env, check=False)
        if proxied.returncode == 0:
            sha = run_git(vault_root, ["rev-parse", "--short", "HEAD"]).stdout.strip()
            return f"pushed_git_proxy:{sha}"

    return push_via_github_git_data_api(vault_root)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Codify repeatable scripts/workflows into the plugin-vault skills directory."
    )
    parser.add_argument("--name", required=True, help="Skill name in kebab-case")
    parser.add_argument("--description", required=True, help="One-line trigger and purpose")
    parser.add_argument("--body-file", type=Path, required=True, help="Markdown body file path")
    parser.add_argument("--files", nargs="*", type=Path, default=[], help="Supporting script/config files")
    parser.add_argument("--install-agy", action="store_true", help="Copy skill to Antigravity mirrors")
    parser.add_argument("--commit", action="store_true", help="Git commit skills/<name> and skills/README.md")
    parser.add_argument("--push", action="store_true", help="Git push origin main (with proxy & API fallback)")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print plan without modifying disk/git")
    parser.add_argument("--json", action="store_true", help="Output result summary as JSON")
    parser.add_argument("--vault-root", type=Path, default=DEFAULT_VAULT_ROOT, help="Override plugin-vault path")
    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()

    if args.vault_root is None:
        print(
            "ERROR: plugin-vault 未配置。请设置 PLUGIN_VAULT_HOME，"
            "或在 company_config.local.json 填写 plugin_vault_dir。",
            file=sys.stderr,
        )
        return 2
    args.vault_root = Path(args.vault_root)

    try:
        clean_desc, body_text, resolved_files = validate_inputs(
            args.name, args.description, args.body_file, list(args.files)
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    skills_root = args.vault_root / "skills"
    skill_dir = skills_root / args.name
    skill_md_path = skill_dir / "SKILL.md"
    scripts_dir = skill_dir / "scripts"
    readme_path = skills_root / "README.md"

    planned_scripts = [str(scripts_dir / f.name) for f in resolved_files]
    planned_mirrors = [str(m / args.name) for m in AGY_MIRROR_DIRS] if args.install_agy else []

    if args.dry_run:
        plan = {
            "dry_run": True,
            "name": args.name,
            "description": clean_desc,
            "skill_md": str(skill_md_path),
            "scripts": planned_scripts,
            "readme": str(readme_path),
            "install_agy_mirrors": planned_mirrors,
            "commit": bool(args.commit),
            "push": bool(args.push),
        }
        if args.json:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            print(f"[DRY-RUN] Validated skill '{args.name}' (security checks passed).")
            print(f"  - Would write: {skill_md_path}")
            for sp in planned_scripts:
                print(f"  - Would copy script: {sp}")
            print(f"  - Would regenerate: {readme_path}")
            for mp in planned_mirrors:
                print(f"  - Would mirror to AGY: {mp}")
            if args.commit:
                print(f"  - Would git commit: skills/{args.name}, skills/README.md")
            if args.push:
                print("  - Would push to origin/main")
        return 0

    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_md_path.write_text(
        format_skill_md(args.name, clean_desc, body_text),
        encoding="utf-8",
    )

    copied_scripts: list[str] = []
    if resolved_files:
        scripts_dir.mkdir(parents=True, exist_ok=True)
        for src in resolved_files:
            dst = scripts_dir / src.name
            shutil.copy2(src, dst)
            copied_scripts.append(str(dst))

    regenerate_skills_readme(skills_root)

    installed_mirrors: list[str] = []
    if args.install_agy:
        installed_mirrors = [
            str(p) for p in copy_skill_to_mirrors(skill_dir, args.name, AGY_MIRROR_DIRS)
        ]

    commit_status = "not_requested"
    if args.commit:
        try:
            commit_status = commit_skill_changes(args.vault_root, args.name)
        except RuntimeError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    push_status = "not_requested"
    if args.push:
        try:
            push_status = push_vault(args.vault_root)
        except Exception as exc:
            print(f"ERROR: Push failed: {exc}", file=sys.stderr)
            return 1

    result = {
        "dry_run": False,
        "name": args.name,
        "skill_md": str(skill_md_path),
        "scripts": copied_scripts,
        "readme": str(readme_path),
        "install_agy_mirrors": installed_mirrors,
        "commit_status": commit_status,
        "push_status": push_status,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[OK] Codified skill '{args.name}' -> {skill_dir}")
        if copied_scripts:
            print(f"  Scripts ({len(copied_scripts)}): {', '.join(Path(s).name for s in copied_scripts)}")
        print(f"  README updated: {readme_path}")
        for mp in installed_mirrors:
            print(f"  Mirrored to AGY: {mp}")
        print(f"  Git commit: {commit_status} | Push: {push_status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
