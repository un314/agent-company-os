#!/usr/bin/env python3
"""sync_to_github.py — 智能体公司核心代码 SHA-256 哈希核对与自动上云同步门禁（Tier-0）。

功能：
  1. 逐文件计算本机核心脚本（v0.3/*.py, *.ps1, *.vbs）与全局规则（AGENTS.md）
     同 GitHub 本地源仓库（D:\\github专用仓库\\plugin-vault -> un314/agent-company-os）的 SHA-256 哈希。
  2. 自动过滤任何敏感/本地文件，并对变更文件执行零密钥明文安全门禁扫描。
  3. 同步拷贝后强制做二次 SHA-256 复验，确认 100% 字节级一致后自动 git commit + push。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

TOOL_DIR = Path(__file__).resolve().parent
REPO_DIR = Path(r"D:\github专用仓库\plugin-vault")
REPO_SCRIPTS_DIR = REPO_DIR / "skills" / "agent-company-v03" / "scripts"
REPO_RULES_FILE = REPO_DIR / "rules" / "AGENTS.md"
LOCAL_RULES_FILE = Path.home() / ".gemini" / "config" / "plugins" / "agent-company-vault" / "rules" / "AGENTS.md"

ALLOWED_EXTS = {".py", ".ps1", ".vbs"}
BLOCKED_NAME_RE = re.compile(r"(\.local\.json$|\.env|secret|credential|private)", re.I)
SECRET_CONTENT_PATTERNS = (
    re.compile(r"\bAIza[0-9A-Za-z_-]{25,}\b"),
    re.compile(r"\bsk-[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[0-9a-fA-F-]{16,}"),
)


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def sha256_file(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return "MISSING"
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def scan_secret_leak(path: Path) -> str | None:
    if BLOCKED_NAME_RE.search(path.name):
        return f"禁止同步敏感文件名：{path.name}"
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:
        return f"读取失败：{exc}"
    for pat in SECRET_CONTENT_PATTERNS:
        if pat.search(text):
            return f"检测到疑似密钥/真实 Webhook 明文（规则：{pat.pattern[:32]}）"
    return None


def build_sync_pairs() -> list[tuple[str, Path, Path]]:
    pairs: list[tuple[str, Path, Path]] = []
    for item in sorted(TOOL_DIR.iterdir()):
        if not item.is_file():
            continue
        if item.suffix.lower() not in ALLOWED_EXTS:
            continue
        if BLOCKED_NAME_RE.search(item.name):
            continue
        pairs.append((item.name, item, REPO_SCRIPTS_DIR / item.name))
    if LOCAL_RULES_FILE.exists():
        pairs.append(("rules/AGENTS.md", LOCAL_RULES_FILE, REPO_RULES_FILE))
    return pairs


def git_env_with_proxy() -> dict[str, str]:
    env = dict(os.environ)
    try:
        with socket.create_connection(("127.0.0.1", 7897), timeout=0.3):
            env.setdefault("HTTP_PROXY", "http://127.0.0.1:7897")
            env.setdefault("HTTPS_PROXY", "http://127.0.0.1:7897")
    except OSError:
        pass
    return env


def run_git(args: list[str], env: dict[str, str]) -> tuple[int, str, str]:
    res = subprocess.run(
        ["git", "-C", str(REPO_DIR), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()


def main() -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(description="智能体公司核心代码 SHA-256 哈希核对与自动上云同步门禁")
    parser.add_argument("--check-only", action="store_true", help="仅做 SHA-256 逐文件核对，不拷贝也不推送")
    parser.add_argument("--no-push", action="store_true", help="仅同步并提交本地仓库，不 push 到远端")
    parser.add_argument("--message", "-m", default="", help="自定义 Git 提交说明")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    args = parser.parse_args()

    if not REPO_DIR.exists():
        print(f"[ERROR] 本地 Git 源仓库不存在：{REPO_DIR}", file=sys.stderr)
        return 1

    pairs = build_sync_pairs()
    records: list[dict[str, Any]] = []
    changed_pairs: list[tuple[str, Path, Path]] = []

    for name, src, dst in pairs:
        h_local = sha256_file(src)
        h_repo = sha256_file(dst)
        same = (h_local == h_repo and h_local != "MISSING")
        records.append({
            "name": name,
            "local_sha256": h_local[:12],
            "repo_sha256": h_repo[:12],
            "synced": same,
        })
        if not same:
            changed_pairs.append((name, src, dst))

    if args.check_only:
        payload = {
            "mode": "check-only",
            "total": len(records),
            "in_sync": len(records) - len(changed_pairs),
            "diff_count": len(changed_pairs),
            "diffs": [r for r in records if not r["synced"]],
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"=== SHA-256 哈希核对完成：共 {payload['total']} 个核心文件 | 已一致 {payload['in_sync']} | 有差异 {payload['diff_count']} ===")
            for r in payload["diffs"]:
                print(f"  [差异] {r['name']} | Local={r['local_sha256']} | Repo={r['repo_sha256']}")
        return 0 if not changed_pairs else 2

    # 1. 零密钥安全门禁扫描
    for name, src, _ in changed_pairs:
        leak = scan_secret_leak(src)
        if leak:
            print(f"[SECURITY BLOCK] 拒绝同步 {name}：{leak}", file=sys.stderr)
            return 3

    # 2. 拷贝并做二次 SHA-256 强一致复核
    synced_names: list[str] = []
    for name, src, dst in changed_pairs:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        h1 = sha256_file(src)
        h2 = sha256_file(dst)
        if h1 != h2:
            print(f"[ERROR] 二次 SHA-256 复核失败：{name} ({h1[:12]} != {h2[:12]})", file=sys.stderr)
            return 4
        synced_names.append(name)

    # 3. Git 提交与推送
    env = git_env_with_proxy()
    commit_hash = ""
    pushed = False
    git_msg = "已是最新，无需提交"

    code_st, st_out, _ = run_git(["status", "--short"], env)
    if code_st == 0 and st_out:
        run_git(["add", "skills/agent-company-v03/scripts", "rules/AGENTS.md"], env)
        code_diff, staged, _ = run_git(["diff", "--cached", "--name-only"], env)
        if code_diff == 0 and staged:
            msg = args.message.strip() or f"chore(sync): SHA-256校验同步 {len(synced_names)} 个核心文件 ({', '.join(synced_names[:4])})"
            c_code, c_out, c_err = run_git(["commit", "-m", msg], env)
            if c_code != 0:
                print(f"[ERROR] git commit 失败：{c_err or c_out}", file=sys.stderr)
                return 5
            _, commit_hash, _ = run_git(["rev-parse", "--short", "HEAD"], env)
            git_msg = f"已提交 {commit_hash}"
            if not args.no_push:
                p_code, p_out, p_err = run_git(["push", "origin", "main"], env)
                if p_code != 0:
                    print(f"[ERROR] git push 失败：{p_err or p_out}", file=sys.stderr)
                    return 6
                pushed = True
                git_msg = f"已提交并推送 GitHub ({commit_hash})"

    result = {
        "ok": True,
        "total_checked": len(records),
        "synced_count": len(synced_names),
        "synced_files": synced_names,
        "verified_sha256": True,
        "commit": commit_hash,
        "pushed": pushed,
        "message": git_msg,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[OK] SHA-256 核对与同步完成 | 检查 {result['total_checked']} 项 | 本次同步 {result['synced_count']} 项 | {git_msg}")
        for name in synced_names:
            h = sha256_file(REPO_RULES_FILE if name == "rules/AGENTS.md" else REPO_SCRIPTS_DIR / name)[:12]
            print(f"  [SHA-256 复验通过] {name} => {h}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
