#!/usr/bin/env python3
"""
Zero-LLM-token Scout -> Decision pipeline for self-media & content workflows.
Combines NewsHub public API + local Agent-Reach CLI (Bilibili, V2EX, YouTube)
with deterministic eCPM/relevance scoring for gzh-article-pipeline & video-recap.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import subprocess
import sys
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

USER_AGENT = "newshub-skill/0.4.0"

HIGH_ECPM_RE = re.compile(
    r"(?:办公|文档|表格|PPT|Excel|PDF|Word|会议|效率|工作流|自动化|AI|模型|Claude|Gemini|GPT|DeepSeek|Qwen|Kimi|豆包|"
    r"理财|财报|股市|芯片|算力|教育|学习|工具|实测|免费|平替|开源|手机|电脑|剪辑|视频|设计|副业)",
    re.I,
)
HARD_PENALTY_RE = re.compile(
    r"(?:越狱|破解VIP|外挂|博彩|赌场|色情|内核驱动|汇编|汇编器|eBPF|k8s集群源码)",
    re.I,
)
JARGON_PENALTY_RE = re.compile(
    r"(?:RFC\s*\d+|CVE-\d{4}|ABI|glibc|kernel panic|seccomp|syscalls)",
    re.I,
)


@dataclass
class Candidate:
    source: str
    title: str
    url: str
    summary: str
    score: float
    tags: list[str]


def _fetch_newshub(endpoint: str, source_label: str) -> list[dict[str, Any]]:
    url = f"https://wqu.guru{endpoint}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace"))
    except Exception:
        return []
    items = data.get("items") or data.get("events") or []
    out = []
    for it in items:
        title = str(it.get("title") or "").strip()
        link = str(it.get("url") or it.get("sourceUrl") or "").strip()
        summary = str(it.get("summary") or "").strip()[:240]
        if title:
            out.append({"source": source_label, "title": title, "url": link, "summary": summary, "bonus": 2.0})
    return out


def _run_agent_reach(args: list[str], source_label: str, bonus: float = 1.0) -> list[dict[str, Any]]:
    cmd = [sys.executable, "-m", "agent_reach.cli", *args]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25)
    except Exception:
        return []
    if p.returncode != 0 or not p.stdout.strip():
        return []
    try:
        data = json.loads(p.stdout)
    except Exception:
        return []
    if not data.get("ok"):
        return []
    out = []
    for it in data.get("items") or []:
        title = str(it.get("title") or "").strip()
        link = str(it.get("url") or "").strip()
        text = str(it.get("text") or "").strip().replace("\n", " ")[:240]
        raw = it.get("raw") or {}
        extra_bonus = bonus
        views = 0
        if isinstance(raw, dict):
            stat = raw.get("stat") if isinstance(raw.get("stat"), dict) else {}
            views = int(stat.get("view") or raw.get("view_count") or 0)
        if views >= 500_000:
            extra_bonus += 2.0
        elif views >= 50_000:
            extra_bonus += 1.0
        if title:
            out.append({"source": source_label, "title": title, "url": link, "summary": text, "bonus": extra_bonus})
    return out


def score_item(raw: dict[str, Any], query: str | None = None) -> Candidate:
    title = raw["title"]
    summary = raw["summary"]
    blob = f"{title} {summary}"
    score = 50.0 + float(raw.get("bonus", 0.0)) * 5.0
    tags: list[str] = [raw["source"]]

    ecpm_hits = HIGH_ECPM_RE.findall(blob)
    if ecpm_hits:
        score += min(30.0, len(set(h.lower() for h in ecpm_hits)) * 7.5)
        tags.append("高eCPM命中")

    if query:
        q_tokens = [t for t in re.split(r"\s+", query.strip().lower()) if len(t) >= 2]
        if q_tokens and any(t in blob.lower() for t in q_tokens):
            score += 15.0
            tags.append("定向匹配")

    if HARD_PENALTY_RE.search(blob):
        score -= 40.0
        tags.append("高敏降权")
    if JARGON_PENALTY_RE.search(title):
        score -= 12.0
        tags.append("偏底层术语")

    return Candidate(
        source=raw["source"],
        title=title,
        url=raw["url"],
        summary=summary,
        score=round(max(0.0, min(100.0, score)), 1),
        tags=tags,
    )


def run_pipeline(query: str | None = None, top: int = 8) -> dict[str, Any]:
    tasks: list[tuple[str, Any]] = [
        ("newshub-ai", lambda: _fetch_newshub("/api/public/items?topic=ai&mode=selected&limit=15", "NewsHub-AI")),
        ("newshub-hot", lambda: _fetch_newshub("/api/public/hot?topic=ai&limit=10", "NewsHub-Hot")),
        ("v2ex-hot", lambda: _run_agent_reach(["v2ex", "hot", "--limit", "8"], "V2EX热榜", bonus=1.0)),
        ("bili-hot", lambda: _run_agent_reach(["bilibili", "hot", "--limit", "8"], "B站热门", bonus=1.2)),
    ]
    if query:
        tasks.append(("yt-search", lambda: _run_agent_reach(["youtube", "search", query, "--limit", "6"], "YouTube搜索", bonus=1.5)))
        tasks.append(("bili-search", lambda: _run_agent_reach(["bilibili", "search", query, "--limit", "6"], "B站搜索", bonus=1.5)))

    raw_items: list[dict[str, Any]] = []
    source_counts: dict[str, int] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(tasks)) as ex:
        futs = {ex.submit(fn): name for name, fn in tasks}
        for fut in concurrent.futures.as_completed(futs):
            name = futs[fut]
            try:
                rows = fut.result()
            except Exception:
                rows = []
            source_counts[name] = len(rows)
            raw_items.extend(rows)

    seen_keys: set[str] = set()
    scored: list[Candidate] = []
    for r in raw_items:
        norm_title = re.sub(r"\W+", "", r["title"].lower())[:28]
        key = r["url"] or norm_title
        if key in seen_keys or norm_title in seen_keys:
            continue
        seen_keys.add(key)
        seen_keys.add(norm_title)
        scored.append(score_item(r, query=query))

    scored.sort(key=lambda c: c.score, reverse=True)
    return {
        "query": query,
        "total_collected": len(raw_items),
        "deduped": len(scored),
        "source_counts": source_counts,
        "candidates": [asdict(c) for c in scored[:top]],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Zero-token Scout -> Decision self-media topic pipeline (NewsHub + Agent-Reach)")
    ap.add_argument("--query", "-q", default=None, help="Optional topic keyword to search YouTube/Bilibili and boost")
    ap.add_argument("--top", "-n", type=int, default=8, help="Number of top candidates to return (default: 8)")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    res = run_pipeline(query=args.query, top=max(1, args.top))
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    print(f"# 零 Token 采集初筛候选（收集 {res['total_collected']} 条 -> 去重 {res['deduped']} 条 -> Top {len(res['candidates'])}）")
    print(f"- 来源计数：`{res['source_counts']}`\n")
    print("| # | 分数 | 来源 | 标题 | 标签 | 链接 |")
    print("| :--- | :--- | :--- | :--- | :--- | :--- |")
    for idx, c in enumerate(res["candidates"], 1):
        title = c["title"].replace("|", "｜")
        tags = ", ".join(c["tags"])
        print(f"| {idx} | {c['score']} | {c['source']} | {title} | {tags} | {c['url']} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
