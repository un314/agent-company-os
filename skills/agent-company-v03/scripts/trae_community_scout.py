#!/usr/bin/env python3
"""trae_community_scout.py — TRAE 官方中文社区 (forum.trae.cn) 雷达与检索工具（Tier-0）。

零外部依赖（仅 Python 标准库），UTF-8 编码，对接 Discourse 公开 JSON 接口：
  1. --top           高信噪比精华雷达（top.json + latest.json，高价值版块+负向词过滤）
  2. --query         社区实战帖关键词检索（search.json）
  3. --read          智能阅读指定帖子正文（HTML->Markdown）与前 3 条高赞评论
  4. --radar-append  按 topic_id 幂等去重追加写入统一 AI 雷达账本 ai_radar_ledger.md

退出码：
  0  成功
  2  参数错误
  3  网络/HTTP/接口解析失败
  4  本地账本或状态文件读写失败
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

BASE_URL = "https://forum.trae.cn"
USER_AGENT = "Mozilla/5.0 (compatible; AgentCompanyRadar/1.0)"
DEFAULT_TIMEOUT = 12.0

DEFAULT_LOG_DIR = Path(r"D:\智能体公司\08_机房\日志")
DEFAULT_LEDGER_PATH = DEFAULT_LOG_DIR / "ai_radar_ledger.md"
DEFAULT_STATE_PATH = DEFAULT_LOG_DIR / "trae_radar_state.json"

# 高价值版块白名单
HIGH_VALUE_CATEGORIES: dict[int, str] = {
    9: "技巧分享",
    10: "案例与作品",
    43: "Agent模式专区",
    31: "本周精选",
    29: "福利活动",
    36: "AI充电站",
}

# 已知全量版块名称兜底映射（实测自 categories.json）
KNOWN_CATEGORIES: dict[int, str] = {
    **HIGH_VALUE_CATEGORIES,
    4: "官方公告",
    5: "新手入门",
    6: "官方活动",
    7: "问题求助",
    8: "产品建议",
    11: "互动交流",
    22: "插件/MCP反馈",
    23: "工具交流",
    33: "社区伙伴",
    35: "SOLO挑战赛专区",
    37: "SOLO技能创作赛",
    38: "TRAE AI 创造力大赛",
    44: "官方训练营",
    45: "TRAE 大学生创造力大赛专区",
}

# 高价值版块轻度信噪比权重
CATEGORY_WEIGHTS: dict[int, float] = {
    31: 1.25,  # 本周精选
    9: 1.20,   # 技巧分享
    43: 1.15,  # Agent模式专区
    36: 1.10,  # AI充电站
    10: 1.05,  # 案例与作品
    29: 0.90,  # 福利活动
}

# 负向标题词：过滤求助/维权/投诉/吐槽/拼车灌水帖
NEGATIVE_TITLE_KEYWORDS: tuple[str, ...] = (
    "维权",
    "12315",
    "黑猫",
    "投诉",
    "退款",
    "退费",
    "傲慢",
    "骗子",
    "吃相",
    "垃圾",
    "坑人",
    "封号",
    "注销",
    "恢复账号",
    "求助",
    "求救",
    "请问",
    "帮帮",
    "用不了",
    "死活",
    "打不开",
    "登不上",
    "连接不上",
    "连不上",
    "接入失败",
    "报错",
    "崩溃",
    "崩了",
    "卡死",
    "太慢了",
    "bug反馈",
    "bug 反馈",
    "吐槽",
    "太差了",
    "拼车",
    "上车",
    "挤下来",
    "白嫖党",
)

NEGATIVE_TITLE_RE = re.compile(
    "|".join(re.escape(k) for k in NEGATIVE_TITLE_KEYWORDS),
    re.IGNORECASE,
)

# 轻微求助句式（仅针对 --top 模式）
QUESTION_TITLE_RE = re.compile(
    r"(怎么解决|为啥.{0,8}(不行|失败|没反应|不能|报错)|如何解决|求大佬|在线等|有没有人遇到)",
    re.IGNORECASE,
)

VALID_PERIODS = ("daily", "weekly", "monthly")


def configure_stdio() -> None:
    """确保 Windows PowerShell 5.1 下标准输出/错误流使用 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def build_topic_url(topic_id: int) -> str:
    return f"{BASE_URL}/t/{topic_id}"


def fetch_json(url: str, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    """发起 GET 请求并解析 JSON，失败时抛出 RuntimeError。"""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            if status >= 400:
                raise RuntimeError(f"HTTP {status}: {url}")
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} 请求失败：{url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"网络请求失败（{exc.reason}）：{url}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"请求超时（>{timeout:.1f}s）：{url}") from exc
    except OSError as exc:
        raise RuntimeError(f"网络异常：{exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"JSON 解析失败：{url} ({exc})") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"接口返回非对象 JSON：{url}")
    return data


def category_name(cat_id: int | None, dynamic_map: dict[int, str] | None = None) -> str:
    if cat_id is None:
        return "未分类"
    if dynamic_map and cat_id in dynamic_map:
        return dynamic_map[cat_id]
    return KNOWN_CATEGORIES.get(cat_id, f"版块#{cat_id}")


def is_noise_title(title: str) -> bool:
    t = (title or "").strip()
    if not t:
        return True
    if NEGATIVE_TITLE_RE.search(t):
        return True
    if QUESTION_TITLE_RE.search(t):
        return True
    return False


def compute_heat_score(topic: dict[str, Any]) -> float:
    likes = int(topic.get("like_count") or 0)
    op_likes = int(topic.get("op_like_count") or 0)
    replies = int(topic.get("reply_count") or 0)
    views = int(topic.get("views") or 0)
    cat_id = topic.get("category_id")
    weight = CATEGORY_WEIGHTS.get(int(cat_id) if cat_id is not None else -1, 1.0)
    base = likes * 3.0 + op_likes * 2.0 + replies * 2.0 + min(views, 50000) * 0.05
    return round(base * weight, 2)


def normalize_excerpt(text: str, max_len: int = 160) -> str:
    cleaned = html.unescape(text or "")
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def fetch_top_topics(
    period: str = "weekly",
    limit: int = 10,
    all_categories: bool = False,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """拉取 top.json + latest.json，合并去重、过滤噪音并按实用热度排序。"""
    if period not in VALID_PERIODS:
        raise ValueError(f"不支持的周期：{period}（可选：{', '.join(VALID_PERIODS)}）")

    top_url = f"{BASE_URL}/top.json?period={urllib.parse.quote(period)}"
    latest_url = f"{BASE_URL}/latest.json"

    top_data = fetch_json(top_url, timeout=timeout)
    latest_data: dict[str, Any] = {}
    latest_error = ""
    try:
        latest_data = fetch_json(latest_url, timeout=timeout)
    except RuntimeError as exc:
        latest_error = str(exc)

    merged: dict[int, dict[str, Any]] = {}
    sources_map: dict[int, set[str]] = {}

    def _ingest(payload: dict[str, Any], tag: str) -> None:
        topics = payload.get("topic_list", {}).get("topics", [])
        if not isinstance(topics, list):
            return
        for raw in topics:
            if not isinstance(raw, dict):
                continue
            tid = raw.get("id")
            if not isinstance(tid, int):
                continue
            if raw.get("archetype") == "banner" or not raw.get("visible", True):
                continue
            sources_map.setdefault(tid, set()).add(tag)
            if tid not in merged:
                merged[tid] = dict(raw)
            else:
                cur = merged[tid]
                for num_key in ("like_count", "op_like_count", "views", "reply_count", "posts_count"):
                    if int(raw.get(num_key) or 0) > int(cur.get(num_key) or 0):
                        cur[num_key] = raw.get(num_key)
                if not cur.get("excerpt") and raw.get("excerpt"):
                    cur["excerpt"] = raw.get("excerpt")

    _ingest(top_data, "top")
    if latest_data:
        _ingest(latest_data, "latest")

    raw_total = len(merged)
    filtered_by_cat = 0
    filtered_by_noise = 0
    kept: list[dict[str, Any]] = []

    for tid, raw in merged.items():
        cat_id = raw.get("category_id")
        if not all_categories and cat_id not in HIGH_VALUE_CATEGORIES:
            filtered_by_cat += 1
            continue
        title = str(raw.get("title") or "").strip()
        if is_noise_title(title):
            filtered_by_noise += 1
            continue
        heat = compute_heat_score(raw)
        kept.append(
            {
                "id": tid,
                "category_id": cat_id,
                "category": category_name(cat_id),
                "likes": int(raw.get("like_count") or 0),
                "op_likes": int(raw.get("op_like_count") or 0),
                "views": int(raw.get("views") or 0),
                "replies": int(raw.get("reply_count") or 0),
                "title": title,
                "url": build_topic_url(tid),
                "source": "+".join(sorted(sources_map.get(tid, set()))),
                "heat_score": heat,
                "pinned": bool(raw.get("pinned")),
                "created_at": str(raw.get("created_at") or ""),
                "last_posted_at": str(raw.get("last_posted_at") or ""),
                "excerpt": normalize_excerpt(str(raw.get("excerpt") or ""), 140),
            }
        )

    kept.sort(key=lambda x: (-x["heat_score"], -x["likes"], -x["views"], x["id"]))
    items = kept[:limit]

    return {
        "ok": True,
        "mode": "top",
        "period": period,
        "all_categories": all_categories,
        "total_fetched": raw_total,
        "filtered_by_category": filtered_by_cat,
        "filtered_by_noise": filtered_by_noise,
        "total_matched": len(kept),
        "latest_error": latest_error,
        "items": items,
    }


def search_community(
    query: str,
    limit: int = 8,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """调用 search.json 检索社区实战帖，按相关度、版块权重与赞数排序。"""
    q = query.strip()
    if not q:
        raise ValueError("检索关键词不能为空")

    url = f"{BASE_URL}/search.json?q={urllib.parse.quote(q)}"
    data = fetch_json(url, timeout=timeout)

    raw_topics = data.get("topics") or []
    raw_posts = data.get("posts") or []
    q_tokens = [tok.lower() for tok in q.split() if tok.strip()]

    posts_by_topic: dict[int, list[dict[str, Any]]] = {}
    for post in raw_posts:
        if not isinstance(post, dict):
            continue
        tid = post.get("topic_id")
        if isinstance(tid, int):
            posts_by_topic.setdefault(tid, []).append(post)

    items: list[dict[str, Any]] = []
    for raw in raw_topics:
        if not isinstance(raw, dict):
            continue
        tid = raw.get("id")
        if not isinstance(tid, int):
            continue
        title = str(raw.get("title") or "").strip()
        cat_id = raw.get("category_id")
        t_posts = posts_by_topic.get(tid, [])

        # 按赞数选最具代表性的命中回复/摘要
        best_post: dict[str, Any] | None = None
        max_post_likes = 0
        sum_post_likes = 0
        for p in t_posts:
            p_likes = int(p.get("like_count") or 0)
            sum_post_likes += p_likes
            if best_post is None or p_likes > max_post_likes or (
                p_likes == max_post_likes and int(p.get("post_number") or 999) < int(best_post.get("post_number") or 999)
            ):
                best_post = p
                max_post_likes = p_likes

        blurb = normalize_excerpt(
            str((best_post or {}).get("blurb") or raw.get("excerpt") or ""),
            180,
        )
        title_lower = title.lower()
        blurb_lower = blurb.lower()
        title_hits = sum(1 for tok in q_tokens if tok in title_lower)
        blurb_hits = sum(1 for tok in q_tokens if tok in blurb_lower)
        is_high_val = cat_id in HIGH_VALUE_CATEGORIES
        is_noise = is_noise_title(title)

        score = (
            title_hits * 12.0
            + blurb_hits * 4.0
            + min(sum_post_likes, 50) * 1.5
            + min(int(raw.get("reply_count") or 0), 30) * 0.4
            + (8.0 if is_high_val else 0.0)
            - (10.0 if is_noise else 0.0)
        )

        items.append(
            {
                "id": tid,
                "category_id": cat_id,
                "category": category_name(cat_id),
                "high_value_category": is_high_val,
                "likes": max_post_likes,
                "matched_post_likes_sum": sum_post_likes,
                "replies": int(raw.get("reply_count") or 0),
                "posts_count": int(raw.get("posts_count") or 0),
                "title": title,
                "url": build_topic_url(tid),
                "blurb": blurb,
                "author": str((best_post or {}).get("username") or ""),
                "created_at": str(raw.get("created_at") or ""),
                "last_posted_at": str(raw.get("last_posted_at") or ""),
                "score": round(score, 2),
                "is_noise": is_noise,
            }
        )

    items.sort(key=lambda x: (-x["score"], -x["likes"], -x["replies"], x["id"]))
    return {
        "ok": True,
        "mode": "query",
        "query": q,
        "total_topics": len(raw_topics),
        "total_posts": len(raw_posts),
        "items": items[:limit],
    }


def _abs_url(url: str) -> str:
    u = html.unescape((url or "").strip())
    if not u:
        return ""
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("/"):
        return BASE_URL + u
    return u


def html_to_markdown(cooked: str) -> str:
    """将 Discourse 帖子 HTML (cooked) 清洗为易读的 Markdown/纯文本。"""
    if not cooked:
        return ""
    text = cooked

    # 1. 去除 script / style
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", text, flags=re.IGNORECASE | re.DOTALL)

    # 2. 保护代码块 <pre><code>...</code></pre>
    code_blocks: list[str] = []

    def _replace_pre(match: re.Match[str]) -> str:
        attrs = match.group(1) or ""
        inner = match.group(2) or ""
        lang_m = re.search(r'class=["\'][^"\']*\blang(?:uage)?-([a-zA-Z0-9_+-]+)', attrs, re.IGNORECASE)
        lang = lang_m.group(1) if lang_m else ""
        code_inner = re.sub(r"<[^>]+>", "", inner)
        code_inner = html.unescape(code_inner).strip("\r\n")
        token = f"\x00CODEBLOCK_{len(code_blocks)}\x00"
        code_blocks.append(f"\n```{lang}\n{code_inner}\n```\n")
        return token

    text = re.sub(
        r"<pre\b[^>]*>\s*<code\b([^>]*)>(.*?)</code>\s*</pre>",
        _replace_pre,
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(
        r"<pre\b([^>]*)>(.*?)</pre>",
        _replace_pre,
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )

    # 3. 去掉 Discourse 图片 lightbox 元数据块
    text = re.sub(r'<div\s+class="meta"[^>]*>.*?</div>', "", text, flags=re.IGNORECASE | re.DOTALL)

    # 4. 行内代码
    def _replace_inline_code(match: re.Match[str]) -> str:
        inner = html.unescape(re.sub(r"<[^>]+>", "", match.group(1)))
        return f"`{inner}`"

    text = re.sub(r"<code\b[^>]*>(.*?)</code>", _replace_inline_code, text, flags=re.IGNORECASE | re.DOTALL)

    # 5. 图片（跳过表情 emoji）
    def _replace_img(match: re.Match[str]) -> str:
        tag = match.group(0)
        if re.search(r'class=["\'][^"\']*\bemoji\b', tag, re.IGNORECASE):
            alt_m = re.search(r'alt=["\']([^"\']*)["\']', tag, re.IGNORECASE)
            return alt_m.group(1) if alt_m else ""
        alt_m = re.search(r'alt=["\']([^"\']*)["\']', tag, re.IGNORECASE)
        alt = html.unescape(alt_m.group(1)).strip() if alt_m else ""
        if alt and not re.match(r"^(image|\d+x\d+)", alt, re.IGNORECASE):
            return f"[图片: {alt}]"
        return "[图片]"

    text = re.sub(r"<img\b[^>]*>", _replace_img, text, flags=re.IGNORECASE)

    # 6. 链接 <a href="...">text</a>（先跳过 Discourse 标题锚点）
    text = re.sub(
        r'<a\b[^>]*class=["\'][^"\']*\banchor\b[^"\']*["\'][^>]*>.*?</a>',
        "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )

    def _replace_link(match: re.Match[str]) -> str:
        attrs = match.group(1) or ""
        inner = match.group(2) or ""
        href_m = re.search(r'href=["\']([^"\']+)["\']', attrs, re.IGNORECASE)
        href = _abs_url(href_m.group(1)) if href_m else ""
        label = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        if not href:
            return label
        if not label or label == href:
            return href
        if label.startswith("[图片") and "lightbox" in attrs.lower():
            return f"{label}"
        return f"[{label}]({href})"

    text = re.sub(r"<a\b([^>]*)>(.*?)</a>", _replace_link, text, flags=re.IGNORECASE | re.DOTALL)

    # 7. 标题 h1-h6
    def _replace_heading(match: re.Match[str]) -> str:
        level = int(match.group(1))
        inner = html.unescape(re.sub(r"<[^>]+>", "", match.group(2))).strip()
        return f"\n\n{'#' * level} {inner}\n"

    text = re.sub(r"<h([1-6])\b[^>]*>(.*?)</h\1>", _replace_heading, text, flags=re.IGNORECASE | re.DOTALL)

    # 8. 引用 blockquote
    def _replace_quote(match: re.Match[str]) -> str:
        inner = re.sub(r"<[^>]+>", "", match.group(1))
        inner = html.unescape(inner).strip()
        quoted_lines = [f"> {line}" if line.strip() else ">" for line in inner.splitlines()]
        return "\n" + "\n".join(quoted_lines) + "\n"

    text = re.sub(r"<blockquote\b[^>]*>(.*?)</blockquote>", _replace_quote, text, flags=re.IGNORECASE | re.DOTALL)

    # 9. 列表项与粗/斜体
    text = re.sub(r"<li\b[^>]*>\s*", "\n- ", text, flags=re.IGNORECASE)
    text = re.sub(r"</li>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"</?(ul|ol)\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<(strong|b)\b[^>]*>(.*?)</\1>", r"**\2**", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<(em|i)\b[^>]*>(.*?)</\1>", r"*\2*", text, flags=re.IGNORECASE | re.DOTALL)

    # 10. 表格与段落换行
    text = re.sub(r"<hr\b[^>]*>", "\n---\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|tr)>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(td|th)>", " | ", text, flags=re.IGNORECASE)

    # 11. 清理其余 HTML 标签并反转义
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)

    # 12. 规范空白
    lines = [re.sub(r"[ \t\u00a0]+$", "", ln) for ln in text.splitlines()]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    # 13. 还原代码块
    for idx, block in enumerate(code_blocks):
        text = text.replace(f"\x00CODEBLOCK_{idx}\x00", block.strip("\n"))

    return text


def extract_post_likes(post: dict[str, Any]) -> int:
    """从 Discourse post 对象中提取真实点赞数。"""
    likes = int(post.get("reaction_users_count") or 0)
    actions = post.get("actions_summary")
    if isinstance(actions, list):
        for act in actions:
            if isinstance(act, dict) and act.get("id") == 2:
                likes = max(likes, int(act.get("count") or 0))
    return likes


def read_topic(
    topic_id: int,
    max_chars: int = 3500,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """读取指定帖子正文与前 3 条高赞评论。"""
    if topic_id <= 0:
        raise ValueError("topic_id 必须为正整数")

    url = f"{BASE_URL}/t/{topic_id}.json"
    data = fetch_json(url, timeout=timeout)

    posts = data.get("post_stream", {}).get("posts", [])
    if not isinstance(posts, list) or not posts:
        raise RuntimeError(f"帖子 {topic_id} 未返回有效正文流")

    main_post: dict[str, Any] | None = None
    comment_candidates: list[dict[str, Any]] = []

    for p in posts:
        if not isinstance(p, dict):
            continue
        pnum = int(p.get("post_number") or 0)
        ptype = int(p.get("post_type") or 1)
        if p.get("deleted_at") or p.get("user_deleted"):
            continue
        if pnum == 1 and main_post is None:
            main_post = p
            continue
        if pnum > 1 and ptype == 1:
            md = html_to_markdown(str(p.get("cooked") or ""))
            if not md.strip():
                continue
            comment_candidates.append(
                {
                    "post_number": pnum,
                    "author": str(p.get("display_username") or p.get("username") or "匿名"),
                    "username": str(p.get("username") or ""),
                    "created_at": str(p.get("created_at") or ""),
                    "likes": extract_post_likes(p),
                    "score": round(float(p.get("score") or 0.0), 1),
                    "content": md,
                }
            )

    if main_post is None:
        main_post = posts[0]

    body_md = html_to_markdown(str(main_post.get("cooked") or ""))
    comment_candidates.sort(key=lambda c: (-c["likes"], -c["score"], c["post_number"]))
    top_comments = comment_candidates[:3]

    # 按 max_chars 控制总输出篇幅（主帖优先，评论适度截断）
    budget_body = max(300, int(max_chars * 0.72)) if top_comments else max_chars
    body_truncated = False
    if len(body_md) > budget_body:
        body_md = body_md[:budget_body].rstrip() + "\n…（主帖已按 --max-chars 截断）"
        body_truncated = True

    remaining = max(0, max_chars - len(body_md))
    formatted_comments: list[dict[str, Any]] = []
    if top_comments and remaining > 120:
        per_comment = max(120, remaining // len(top_comments))
        for c in top_comments:
            c_text = c["content"]
            truncated = False
            if len(c_text) > per_comment:
                c_text = c_text[:per_comment].rstrip() + "…"
                truncated = True
            formatted_comments.append({**c, "content": c_text, "truncated": truncated})
    else:
        for c in top_comments:
            c_text = c["content"]
            truncated = len(c_text) > 120
            formatted_comments.append(
                {**c, "content": (c_text[:120].rstrip() + "…" if truncated else c_text), "truncated": truncated}
            )

    raw_tags = data.get("tags") or []
    tags: list[str] = []
    for t in raw_tags:
        if isinstance(t, dict):
            name = str(t.get("name") or t.get("slug") or "").strip()
            if name:
                tags.append(name)
        elif str(t).strip():
            tags.append(str(t).strip())

    cat_id = data.get("category_id")
    return {
        "ok": True,
        "mode": "read",
        "id": int(data.get("id") or topic_id),
        "title": str(data.get("title") or "").strip(),
        "category_id": cat_id,
        "category": category_name(cat_id),
        "url": build_topic_url(int(data.get("id") or topic_id)),
        "author": str(main_post.get("display_username") or main_post.get("username") or "匿名"),
        "created_at": str(data.get("created_at") or ""),
        "likes": int(data.get("like_count") or 0),
        "views": int(data.get("views") or 0),
        "replies": int(data.get("reply_count") or 0),
        "tags": tags,
        "body_truncated": body_truncated,
        "max_chars": max_chars,
        "body": body_md,
        "top_comments": formatted_comments,
        "loaded_posts_count": len(posts),
        "total_posts_count": int(data.get("posts_count") or len(posts)),
    }


def load_radar_state(state_path: Path) -> dict[str, Any]:
    if not state_path.exists():
        return {
            "source": "forum.trae.cn",
            "seen_topic_ids": [],
            "seen_topics": {},
            "last_check_at": "",
            "last_added_count": 0,
            "total_recorded": 0,
        }
    try:
        data = json.loads(state_path.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(data, dict):
            raise ValueError("state root is not dict")
        data.setdefault("seen_topic_ids", [])
        data.setdefault("seen_topics", {})
        return data
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(f"读取去重状态失败：{state_path} ({exc})") from exc


def save_radar_state(state_path: Path, state: dict[str, Any]) -> None:
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise RuntimeError(f"写入去重状态失败：{state_path} ({exc})") from exc


def append_to_radar_ledger(
    items: list[dict[str, Any]],
    period: str = "weekly",
    ledger_path: Path = DEFAULT_LEDGER_PATH,
    state_path: Path = DEFAULT_STATE_PATH,
) -> dict[str, Any]:
    """按 topic_id + 账本 URL 双重幂等去重追加写入统一 AI 雷达账本。"""
    state = load_radar_state(state_path)
    seen_ids = {int(x) for x in state.get("seen_topic_ids", []) if str(x).isdigit()}

    existing_text = ""
    if ledger_path.exists():
        try:
            existing_text = ledger_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise RuntimeError(f"读取雷达账本失败：{ledger_path} ({exc})") from exc

    new_items: list[dict[str, Any]] = []
    skipped_dup = 0
    for item in items:
        tid = int(item["id"])
        url = item["url"]
        if tid in seen_ids or url in existing_text:
            skipped_dup += 1
            seen_ids.add(tid)
            continue
        new_items.append(item)

    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    appended = False

    if new_items:
        lines: list[str] = [
            "",
            "---",
            "",
            f"## {now_str}（TRAE 官方中文社区雷达留痕｜新增 {len(new_items)} 条高价值帖）",
            "",
            f"- **来源**：`{BASE_URL}`（周期：`{period}`，仅高价值版块，自动过滤求助/维权/吐槽贴）",
            "- **新增精选列表**：",
        ]
        for item in new_items:
            lines.append(
                f"  - [{item['category']}] **{item['title']}**"
                f"（赞 {item['likes']} / 浏览 {item['views']} / 回复 {item['replies']}）— {item['url']}"
            )
        block = "\n".join(lines) + "\n"
        try:
            ledger_path.parent.mkdir(parents=True, exist_ok=True)
            prefix = "" if (not existing_text or existing_text.endswith("\n")) else "\n"
            with ledger_path.open("a", encoding="utf-8") as fh:
                fh.write(prefix + block)
            appended = True
        except OSError as exc:
            raise RuntimeError(f"追加写入雷达账本失败：{ledger_path} ({exc})") from exc

        seen_topics = state.setdefault("seen_topics", {})
        for item in new_items:
            tid = int(item["id"])
            seen_ids.add(tid)
            seen_topics[str(tid)] = {
                "title": item["title"],
                "category": item["category"],
                "url": item["url"],
                "recorded_at": now_str,
            }

    state["source"] = "forum.trae.cn"
    state["seen_topic_ids"] = sorted(seen_ids)
    state["last_check_at"] = now_str
    state["last_added_count"] = len(new_items)
    state["total_recorded"] = len(seen_ids)
    save_radar_state(state_path, state)

    return {
        "ok": True,
        "mode": "radar-append",
        "ledger_path": str(ledger_path),
        "state_path": str(state_path),
        "period": period,
        "candidate_count": len(items),
        "added_count": len(new_items),
        "skipped_duplicates": skipped_dup,
        "appended": appended,
        "total_recorded": len(seen_ids),
        "added_items": new_items,
    }


def format_top_text(payload: dict[str, Any]) -> str:
    lines = [
        f"=== TRAE 官方中文社区高信噪比精华雷达 (period={payload['period']}, "
        f"all_categories={payload['all_categories']}) ===",
        f"抓取 {payload['total_fetched']} 条 | 版块过滤 {payload['filtered_by_category']} 条 | "
        f"噪音过滤 {payload['filtered_by_noise']} 条 | 命中 {payload['total_matched']} 条 | "
        f"展示 {len(payload['items'])} 条",
    ]
    if payload.get("latest_error"):
        lines.append(f"[WARN] latest.json 获取失败，已仅使用 top.json：{payload['latest_error']}")
    lines.append("")
    if not payload["items"]:
        lines.append("  (无匹配高价值帖子)")
        return "\n".join(lines)
    for idx, item in enumerate(payload["items"], 1):
        lines.append(
            f"{idx:2d}. [#{item['id']}] [{item['category']}] "
            f"赞:{item['likes']} 浏览:{item['views']} 回复:{item['replies']} 热度:{item['heat_score']}"
        )
        lines.append(f"    {item['title']}")
        lines.append(f"    {item['url']}")
    return "\n".join(lines)


def format_query_text(payload: dict[str, Any]) -> str:
    lines = [
        f"=== TRAE 官方中文社区检索: query={payload['query']!r} "
        f"(topics={payload['total_topics']}, posts={payload['total_posts']}) ===",
        "",
    ]
    if not payload["items"]:
        lines.append("  (无匹配结果)")
        return "\n".join(lines)
    for idx, item in enumerate(payload["items"], 1):
        noise_tag = " [求助/反馈]" if item.get("is_noise") else ""
        lines.append(
            f"{idx:2d}. [#{item['id']}] [{item['category']}]{noise_tag} "
            f"赞:{item['likes']} 回复:{item['replies']} 相关分:{item['score']}"
        )
        lines.append(f"    {item['title']}")
        if item.get("blurb"):
            lines.append(f"    摘要: {item['blurb']}")
        lines.append(f"    {item['url']}")
    return "\n".join(lines)


def format_read_text(payload: dict[str, Any]) -> str:
    lines = [
        f"=== TRAE 帖子精读 [#{payload['id']}] ===",
        f"标题: {payload['title']}",
        f"版块: {payload['category']} | 作者: {payload['author']} | "
        f"赞: {payload['likes']} | 浏览: {payload['views']} | 回复: {payload['replies']}",
        f"链接: {payload['url']}",
    ]
    if payload.get("tags"):
        lines.append(f"标签: {', '.join(payload['tags'])}")
    lines.extend(["", "--- 主帖正文 ---", payload["body"] or "(空)"])
    comments = payload.get("top_comments") or []
    lines.extend(["", f"--- 高赞评论 (Top {len(comments)} / 已加载 {payload['loaded_posts_count']} 楼，全帖 {payload['total_posts_count']} 楼) ---"])
    if not comments:
        lines.append("(暂无有效评论)")
    for idx, c in enumerate(comments, 1):
        lines.append(f"\n[{idx}] #{c['post_number']} {c['author']} (赞 {c['likes']} / score {c['score']})")
        lines.append(c["content"])
    return "\n".join(lines)


def format_radar_text(payload: dict[str, Any]) -> str:
    status = "已追加写入账本" if payload["appended"] else "幂等跳过（无新增高价值帖）"
    lines = [
        f"=== TRAE 雷达账本入库结果: {status} ===",
        f"账本: {payload['ledger_path']}",
        f"状态: {payload['state_path']}",
        f"候选 {payload['candidate_count']} 条 | 新增 {payload['added_count']} 条 | "
        f"去重跳过 {payload['skipped_duplicates']} 条 | 累计收录 {payload['total_recorded']} 条",
    ]
    for item in payload.get("added_items") or []:
        lines.append(f"  + [#{item['id']}] [{item['category']}] {item['title']} — {item['url']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="TRAE 官方中文社区 (forum.trae.cn) 高信噪比雷达、检索与正文精读工具"
    )
    parser.add_argument("--top", action="store_true", help="抓取高信噪比精华帖榜单（top.json + latest.json）")
    parser.add_argument("--period", choices=VALID_PERIODS, default="weekly", help="top 榜单周期（默认 weekly）")
    parser.add_argument("--all-categories", action="store_true", help="关闭高价值版块白名单过滤")
    parser.add_argument("--query", default="", help="按关键词检索社区实战帖")
    parser.add_argument("--read", type=int, default=0, metavar="TOPIC_ID", help="精读指定帖子正文与前 3 条高赞评论")
    parser.add_argument("--max-chars", type=int, default=3500, help="--read 最大输出字符数（默认 3500）")
    parser.add_argument("--radar-append", action="store_true", help="将高价值新帖幂等去重追加写入统一 AI 雷达账本")
    parser.add_argument("--limit", type=int, default=0, help="展示数量上限（--top 默认 10，--query 默认 8，--radar-append 默认 15）")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="HTTP 超时秒数（默认 12）")
    parser.add_argument("--ledger-path", type=Path, default=DEFAULT_LEDGER_PATH, help="覆盖 ai_radar_ledger.md 路径")
    parser.add_argument("--state-path", type=Path, default=DEFAULT_STATE_PATH, help="覆盖 trae_radar_state.json 路径")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    return parser


def emit_error(message: str, as_json: bool, code: int) -> int:
    if as_json:
        print(json.dumps({"ok": False, "error": message, "exit_code": code}, ensure_ascii=False, indent=2))
    else:
        print(f"[ERROR] {message}", file=sys.stderr)
    return code


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()

    selected = sum([bool(args.top), bool(args.query.strip()), bool(args.read > 0), bool(args.radar_append)])
    if selected == 0:
        return emit_error("请至少指定一个操作：--top、--query <词>、--read <ID> 或 --radar-append", args.json, 2)
    if args.max_chars < 200:
        return emit_error("--max-chars 必须 >= 200", args.json, 2)
    if args.timeout <= 0:
        return emit_error("--timeout 必须 > 0", args.json, 2)

    try:
        # 优先处理互斥单模式
        if args.read > 0:
            payload = read_topic(args.read, max_chars=args.max_chars, timeout=args.timeout)
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(format_read_text(payload))
            return 0

        if args.query.strip():
            limit = args.limit if args.limit > 0 else 8
            payload = search_community(args.query, limit=limit, timeout=args.timeout)
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(format_query_text(payload))
            return 0

        # --top 和/或 --radar-append
        if args.radar_append:
            limit = args.limit if args.limit > 0 else 15
            top_payload = fetch_top_topics(
                period=args.period,
                limit=limit,
                all_categories=args.all_categories,
                timeout=args.timeout,
            )
            radar_payload = append_to_radar_ledger(
                top_payload["items"],
                period=args.period,
                ledger_path=args.ledger_path,
                state_path=args.state_path,
            )
            if args.top:
                combined = {"ok": True, "mode": "top+radar-append", "top": top_payload, "radar": radar_payload}
                if args.json:
                    print(json.dumps(combined, ensure_ascii=False, indent=2))
                else:
                    print(format_top_text(top_payload))
                    print()
                    print(format_radar_text(radar_payload))
            else:
                if args.json:
                    print(json.dumps(radar_payload, ensure_ascii=False, indent=2))
                else:
                    print(format_radar_text(radar_payload))
            return 0

        if args.top:
            limit = args.limit if args.limit > 0 else 10
            top_payload = fetch_top_topics(
                period=args.period,
                limit=limit,
                all_categories=args.all_categories,
                timeout=args.timeout,
            )
            if args.json:
                print(json.dumps(top_payload, ensure_ascii=False, indent=2))
            else:
                print(format_top_text(top_payload))
            return 0

    except ValueError as exc:
        return emit_error(str(exc), args.json, 2)
    except RuntimeError as exc:
        msg = str(exc)
        exit_code = 4 if ("账本" in msg or "去重状态" in msg) else 3
        return emit_error(msg, args.json, exit_code)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
