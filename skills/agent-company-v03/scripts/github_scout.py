#!/usr/bin/env python3
"""
v0.5 GitHub, Agent-Company-OS, Agent-Projects-Library & TRAE Community Scout (zero external dependencies).

Searches 5 sources before building any new tool or workflow:
1. <agent-projects-library>/catalog/manifest.json (fallback: <vault>/manifest.json)
2. <agent-company-os>/skills/*/SKILL.md + <agent-projects-library>/skills/*/SKILL.md
3. 08_机房/工具/v0.3/* (resolved dynamically via paths_util)
4. Live GitHub repositories via `gh search repos` (with 127.0.0.1:7897 proxy fallback)
5. TRAE 中文社区 (forum.trae.cn, 5s timeout, silent degradation on failure)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import paths_util

DEFAULT_VAULT_ROOT = paths_util.PLUGIN_VAULT_HOME
DEFAULT_V03_DIR = paths_util.TOOL_DIR
PROXY_URL = "http://127.0.0.1:7897"


def resolve_library_root(
    vault_root: Path | None,
    override: Path | None = None,
) -> Path | None:
    """Resolve sibling agent-projects-library root: override -> env -> config -> sibling -> None."""
    if override is not None:
        return override.expanduser().resolve()
    env = os.environ.get("AGENT_PROJECTS_LIBRARY_HOME", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    configured = str(paths_util.load_config().get("agent_projects_library_dir", "") or "").strip()
    if configured:
        return paths_util.resolve_company_path(configured)
    if vault_root is not None:
        sibling = vault_root.expanduser().resolve().parent / "agent-projects-library"
        if sibling.is_dir():
            return sibling
    # Fallback: check parent of repo if script lives inside agent-company-os / plugin-vault
    here = Path(__file__).resolve()
    for parent in here.parents:
        if parent.name.lower() in ("agent-company-os", "plugin-vault"):
            sibling = parent.parent / "agent-projects-library"
            if sibling.is_dir():
                return sibling
    return None


def resolve_fetch_script(vault_root: Path | None, library_root: Path | None) -> Path | None:
    """Locate fetch-project.ps1 in library_root or vault_root if present."""
    candidates: list[Path] = []
    if library_root is not None:
        candidates.append(library_root / "scripts" / "fetch-project.ps1")
    if vault_root is not None:
        candidates.append(vault_root / "scripts" / "fetch-project.ps1")
    for cand in candidates:
        if cand.is_file():
            return cand
    return vault_root / "scripts" / "fetch-project.ps1" if vault_root else None


FETCH_SCRIPT_PATH = resolve_fetch_script(DEFAULT_VAULT_ROOT, resolve_library_root(DEFAULT_VAULT_ROOT))


def configure_stdio() -> None:
    """Ensure UTF-8 stdout/stderr on Windows PowerShell 5.1."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def tokenize_query(query: str) -> list[str]:
    """Split query on whitespace into unique lowercased tokens while preserving order."""
    seen: set[str] = set()
    tokens: list[str] = []
    for raw in query.split():
        tok = raw.strip().lower()
        if tok and tok not in seen:
            seen.add(tok)
            tokens.append(tok)
    return tokens


def score_tokens(tokens: list[str], *fields: str) -> int:
    """Count how many query tokens appear case-insensitively across the provided fields."""
    if not tokens:
        return 0
    combined = " ".join(f for f in fields if f).lower()
    if not combined:
        return 0
    return sum(1 for tok in tokens if tok in combined)


def is_port_open(host: str = "127.0.0.1", port: int = 7897, timeout: float = 0.5) -> bool:
    """Check quickly whether local proxy port is listening."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def fetch_command_for(repo: str, fetch_script: Path | None = None) -> str:
    """Build exact PowerShell fetch-project command for an owner/repo."""
    script = fetch_script or FETCH_SCRIPT_PATH
    if script is None:
        return f"git clone --depth 1 https://github.com/{repo}.git"
    return (
        f"powershell -ExecutionPolicy Bypass -File {script} "
        f"-Repo {repo}"
    )


def clean_command(fetch_script: Path | None = None) -> str:
    """Build exact PowerShell cleanup command for temporary fetched projects."""
    script = fetch_script or FETCH_SCRIPT_PATH
    if script is None:
        return "（未配置 fetch-project.ps1）"
    return f"powershell -ExecutionPolicy Bypass -File {script} -Clean"


def find_manifest_paths(vault_root: Path | None, library_root: Path | None) -> list[Path]:
    """Return existing manifest.json paths across agent-projects-library and vault."""
    candidates: list[Path] = []
    if library_root is not None:
        candidates.append(library_root / "catalog" / "manifest.json")
        candidates.append(library_root / "manifest.json")
    if vault_root is not None:
        candidates.append(vault_root / "manifest.json")
    seen: set[Path] = set()
    existing: list[Path] = []
    for cand in candidates:
        resolved = cand.expanduser().resolve()
        if resolved not in seen and resolved.is_file():
            seen.add(resolved)
            existing.append(resolved)
    return existing


def search_manifest(
    manifest_paths: Path | list[Path],
    tokens: list[str],
    limit: int,
    fetch_script: Path | None = None,
) -> list[dict[str, Any]]:
    """Search manifest.json entries across one or more manifest files."""
    paths = [manifest_paths] if isinstance(manifest_paths, Path) else list(manifest_paths)
    hits: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    seen_keys: set[tuple[str, str]] = set()

    for manifest_path in paths:
        if not manifest_path.exists():
            continue
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue

        plugins = data.get("plugins", [])
        if not isinstance(plugins, list):
            continue

        for entry in plugins:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name", "")).strip()
            upstream = str(entry.get("upstream", "")).strip()
            dedup_key = (name.lower(), upstream.lower())
            if dedup_key in seen_keys:
                continue

            category = str(entry.get("category") or entry.get("cat") or "").strip()
            desc = str(
                entry.get("desc")
                or entry.get("notes")
                or entry.get("description")
                or ""
            ).strip()

            score = score_tokens(tokens, name, upstream, category, desc)
            if score <= 0:
                continue
            seen_keys.add(dedup_key)

            name_hits = score_tokens(tokens, name)
            item: dict[str, Any] = {
                "source": "manifest",
                "manifest": str(manifest_path),
                "name": name,
                "upstream": upstream,
                "category": category,
                "desc": desc,
                "local": str(entry.get("local", "")).strip(),
                "score": score,
            }
            if upstream:
                item["fetch_command"] = fetch_command_for(upstream, fetch_script=fetch_script)
            hits.append(((score, name_hits, name.lower()), item))

    hits.sort(key=lambda pair: (-pair[0][0], -pair[0][1], pair[0][2]))
    return [item for _, item in hits[:limit]]


def parse_skill_frontmatter(skill_md: Path) -> tuple[str, str]:
    """Extract YAML frontmatter name and description from a SKILL.md file."""
    try:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", ""

    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return "", ""

    fm_lines: list[str] = []
    for line in lines[1:80]:
        if line.strip() == "---":
            break
        fm_lines.append(line)

    name = ""
    desc = ""
    i = 0
    while i < len(fm_lines):
        line = fm_lines[i]
        m_name = re.match(r"^\s*name:\s*(.+?)\s*$", line)
        if m_name and not name:
            name = m_name.group(1).strip().strip('"').strip("'")
            i += 1
            continue

        m_desc = re.match(r"^\s*description:\s*(.*?)\s*$", line)
        if m_desc and not desc:
            raw_val = m_desc.group(1).strip()
            if raw_val in (">-", ">", "|-", "|"):
                block_parts: list[str] = []
                i += 1
                while i < len(fm_lines):
                    nxt = fm_lines[i]
                    if nxt.startswith((" ", "\t")) or not nxt.strip():
                        if nxt.strip():
                            block_parts.append(nxt.strip())
                        i += 1
                    else:
                        break
                desc = " ".join(block_parts)
                continue
            desc = raw_val.strip('"').strip("'")
        i += 1

    return name, desc


def search_vault_skills(
    skills_sources: Path | list[tuple[str, Path]],
    tokens: list[str],
    limit: int,
) -> list[dict[str, Any]]:
    """Search skills/*/SKILL.md across agent-company-os and agent-projects-library."""
    if isinstance(skills_sources, Path):
        sources = [("vault", skills_sources)]
    else:
        sources = list(skills_sources)

    hits: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    seen_dirs: set[str] = set()

    for repo_label, skills_dir in sources:
        if not skills_dir.exists():
            continue
        for child in sorted(skills_dir.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            key = child.name.lower()
            if key in seen_dirs:
                continue
            skill_md = child / "SKILL.md"
            if not skill_md.exists():
                continue

            fm_name, fm_desc = parse_skill_frontmatter(skill_md)
            score = score_tokens(tokens, child.name, fm_name, fm_desc)
            if score <= 0:
                continue
            seen_dirs.add(key)

            dir_hits = score_tokens(tokens, child.name, fm_name)
            hits.append(
                (
                    (score, dir_hits, key),
                    {
                        "source": "vault_skill",
                        "repo": repo_label,
                        "dir_name": child.name,
                        "name": fm_name or child.name,
                        "description": fm_desc,
                        "path": str(skill_md),
                        "score": score,
                    },
                )
            )

    hits.sort(key=lambda pair: (-pair[0][0], -pair[0][1], pair[0][2]))
    return [item for _, item in hits[:limit]]


def extract_top_doc(file_path: Path, max_lines: int = 40) -> str:
    """Read leading docstring/comment summary from a script file."""
    try:
        lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()[:max_lines]
    except OSError:
        return ""
    snippet_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#!"):
            continue
        snippet_lines.append(stripped)
    return " ".join(snippet_lines)[:500]


def search_local_v03(
    v03_dir: Path,
    tokens: list[str],
    limit: int,
) -> list[dict[str, Any]]:
    """Search local v0.3 tools by filename and top docstring/comments."""
    if not v03_dir.exists():
        return []

    hits: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    for child in sorted(v03_dir.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_file() or child.suffix.lower() in {".pyc", ".pyo"}:
            continue
        top_doc = extract_top_doc(child)
        score = score_tokens(tokens, child.name, top_doc)
        if score <= 0:
            continue
        name_hits = score_tokens(tokens, child.name)
        hits.append(
            (
                (score, name_hits, child.name.lower()),
                {
                    "source": "local_v03",
                    "filename": child.name,
                    "path": str(child),
                    "summary": top_doc[:200],
                    "score": score,
                },
            )
        )

    hits.sort(key=lambda pair: (-pair[0][0], -pair[0][1], pair[0][2]))
    return [item for _, item in hits[:limit]]


def run_gh_search(query: str, limit: int, timeout: int = 20) -> tuple[list[dict[str, Any]], str, str]:
    """Query live GitHub repos via `gh search repos`, falling back to 127.0.0.1:7897 if needed."""
    cmd = [
        "gh",
        "search",
        "repos",
        query,
        "--sort",
        "stars",
        "--limit",
        str(limit),
        "--json",
        "fullName,description,stargazersCount,url,updatedAt",
    ]

    def _invoke(env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )

    last_err = ""
    try:
        res = _invoke()
        if res.returncode == 0:
            raw = json.loads(res.stdout or "[]")
            return _format_gh_repos(raw), "ok", ""
        last_err = (res.stderr or res.stdout or f"gh exited {res.returncode}").strip()
    except FileNotFoundError:
        return [], "error", "gh CLI not found in PATH"
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
        last_err = str(exc)

    if is_port_open("127.0.0.1", 7897):
        proxy_env = os.environ.copy()
        if (
            proxy_env.get("HTTP_PROXY") != PROXY_URL
            or proxy_env.get("HTTPS_PROXY") != PROXY_URL
        ):
            proxy_env["HTTP_PROXY"] = PROXY_URL
            proxy_env["HTTPS_PROXY"] = PROXY_URL
            try:
                res = _invoke(env=proxy_env)
                if res.returncode == 0:
                    raw = json.loads(res.stdout or "[]")
                    return _format_gh_repos(raw), "ok_via_proxy", ""
                last_err = (res.stderr or res.stdout or f"gh exited {res.returncode}").strip()
            except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
                last_err = str(exc)

    return [], "error", last_err or "GitHub search failed"


def _format_gh_repos(raw: Any) -> list[dict[str, Any]]:
    """Normalize `gh search repos` JSON items and attach fetch commands."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for repo in raw:
        if not isinstance(repo, dict):
            continue
        full_name = str(repo.get("fullName", "")).strip()
        item: dict[str, Any] = {
            "source": "github",
            "fullName": full_name,
            "description": str(repo.get("description") or "").strip(),
            "stargazersCount": int(repo.get("stargazersCount") or 0),
            "url": str(repo.get("url") or "").strip(),
            "updatedAt": str(repo.get("updatedAt") or "").strip(),
        }
        if full_name:
            item["fetch_command"] = fetch_command_for(full_name)
        out.append(item)
    return out


def run_trae_search(
    query: str,
    limit: int,
    timeout: float = 5.0,
) -> tuple[list[dict[str, Any]], str, str]:
    """Search forum.trae.cn via trae_community_scout with 5s timeout and silent fallback."""
    try:
        import trae_community_scout  # type: ignore[import-not-found]
    except Exception as exc:
        return [], "error", f"trae_community_scout 不可用: {exc}"

    try:
        res = trae_community_scout.search_community(query, limit=limit, timeout=timeout)
        items = res.get("items") or []
        return list(items), "ok", ""
    except Exception as exc:
        return [], "error", str(exc)


def format_text_report(payload: dict[str, Any]) -> str:
    """Render concise human-readable scout output."""
    lines: list[str] = [
        f"=== Agent Company OS & Projects Library Scout: query={payload['query']!r} (limit={payload['limit']}) ==="
    ]
    sources = payload["sources"]

    manifest_hits = sources["manifest"]
    lines.append(f"\n[1] catalog/manifest.json ({len(manifest_hits)} hit(s))")
    if not manifest_hits:
        lines.append("  (none)")
    for item in manifest_hits:
        lines.append(
            f"  - {item['name']} (score={item['score']}, cat={item['category'] or '-'}, "
            f"local={item['local'] or '-'}): {item['desc']}"
        )
        if item.get("fetch_command"):
            lines.append(f"    拉取: {item['fetch_command']}")

    skill_hits = sources["vault_skills"]
    lines.append(f"\n[2] skills/*/SKILL.md [agent-company-os + agent-projects-library] ({len(skill_hits)} hit(s))")
    if not skill_hits:
        lines.append("  (none)")
    for item in skill_hits:
        desc_short = item["description"][:140] + ("..." if len(item["description"]) > 140 else "")
        repo_tag = item.get("repo") or "vault"
        lines.append(f"  - [{repo_tag}] {item['dir_name']} (score={item['score']}): {desc_short}")

    local_hits = sources["local_v03"]
    lines.append(f"\n[3] 08_机房/工具/v0.3/ ({len(local_hits)} hit(s))")
    if not local_hits:
        lines.append("  (none)")
    for item in local_hits:
        lines.append(f"  - {item['filename']} (score={item['score']}): {item['path']}")

    gh_hits = sources["github"]
    lines.append(
        f"\n[4] Live GitHub (`gh search repos`, status={payload['github_status']}) ({len(gh_hits)} hit(s))"
    )
    if payload.get("github_error"):
        lines.append(f"  [WARN] {payload['github_error']}")
    if not gh_hits:
        lines.append("  (none)")
    for item in gh_hits:
        desc_short = item["description"][:120] + ("..." if len(item["description"]) > 120 else "")
        lines.append(
            f"  - {item['fullName']} (★{item['stargazersCount']}): {desc_short}"
        )
        if item.get("fetch_command"):
            lines.append(f"    拉取: {item['fetch_command']}")

    if payload.get("with_trae"):
        trae_hits = sources.get("trae_community") or []
        trae_status = payload.get("trae_status", "skipped")
        lines.append(
            f"\n[5] TRAE 中文社区 (forum.trae.cn, status={trae_status}) ({len(trae_hits)} hit(s))"
        )
        if payload.get("trae_error"):
            lines.append(f"  [WARN] {payload['trae_error']}")
        if not trae_hits:
            lines.append("  (none)")
        for item in trae_hits:
            noise_tag = " [求助/反馈]" if item.get("is_noise") else ""
            lines.append(
                f"  - [#{item['id']}] [{item['category']}]{noise_tag} "
                f"(赞{item['likes']}/回复{item['replies']}): {item['title']}"
            )
            lines.append(f"    链接: {item['url']}")

    lines.append(f"\n[清理临时仓库] {payload['clean_command']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Search agent-company-os, sibling agent-projects-library, local v0.3 tools, and live GitHub before building."
    )
    parser.add_argument("--query", required=True, help="Search keywords (whitespace-separated)")
    parser.add_argument("--limit", type=int, default=5, help="Max results per source (default: 5)")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    parser.add_argument(
        "--vault-root",
        type=Path,
        default=DEFAULT_VAULT_ROOT,
        help="Override agent-company-os / plugin-vault root directory",
    )
    parser.add_argument(
        "--library-root",
        type=Path,
        default=None,
        help="Override sibling agent-projects-library root directory",
    )
    parser.add_argument(
        "--v03-dir",
        type=Path,
        default=DEFAULT_V03_DIR,
        help="Override local v0.3 tools directory",
    )
    parser.add_argument(
        "--with-trae",
        dest="with_trae",
        action="store_true",
        default=True,
        help="Include TRAE Chinese community (forum.trae.cn) search (default: enabled, 5s timeout)",
    )
    parser.add_argument(
        "--no-trae",
        dest="with_trae",
        action="store_false",
        help="Disable TRAE Chinese community search",
    )
    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()

    query = args.query.strip()
    if not query:
        print("ERROR: --query must not be empty.", file=sys.stderr)
        return 2
    if args.limit < 1:
        print("ERROR: --limit must be >= 1.", file=sys.stderr)
        return 2

    tokens = tokenize_query(query)
    vault_root = args.vault_root
    library_root = resolve_library_root(vault_root, args.library_root)
    fetch_script = resolve_fetch_script(vault_root, library_root)

    manifest_paths = find_manifest_paths(vault_root, library_root)
    manifest_hits = search_manifest(manifest_paths, tokens, args.limit, fetch_script=fetch_script)

    skill_sources: list[tuple[str, Path]] = []
    if vault_root is not None:
        skill_sources.append(("agent-company-os", vault_root / "skills"))
    if library_root is not None:
        skill_sources.append(("agent-projects-library", library_root / "skills"))
    skill_hits = search_vault_skills(skill_sources, tokens, args.limit) if skill_sources else []

    local_hits = search_local_v03(args.v03_dir, tokens, args.limit)
    gh_hits, gh_status, gh_err = run_gh_search(query, args.limit)
    if args.with_trae:
        trae_hits, trae_status, trae_err = run_trae_search(query, args.limit, timeout=5.0)
    else:
        trae_hits, trae_status, trae_err = [], "disabled", ""

    payload: dict[str, Any] = {
        "query": query,
        "limit": args.limit,
        "tokens": tokens,
        "vault_root": str(vault_root) if vault_root else None,
        "library_root": str(library_root) if library_root else None,
        "with_trae": args.with_trae,
        "sources": {
            "manifest": manifest_hits,
            "vault_skills": skill_hits,
            "local_v03": local_hits,
            "github": gh_hits,
            "trae_community": trae_hits,
        },
        "github_status": gh_status,
        "github_error": gh_err,
        "trae_status": trae_status,
        "trae_error": trae_err,
        "clean_command": clean_command(fetch_script),
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_text_report(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
