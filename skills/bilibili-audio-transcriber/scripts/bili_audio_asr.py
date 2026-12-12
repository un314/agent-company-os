#!/usr/bin/env python3
"""
Bilibili Audio Downloader & Gemini Multi-Model Verbatim Chinese ASR CLI.

Features:
  1. Zero-cookie Bilibili single-video or UGC season audio fetching:
     - WBI request signing + dynamic mixin key
     - Automatic filtering of unstable `mcdn.bilivideo` PCDN nodes
     - Official `upos-*` CDN mirror failover + Content-Length verification
     - Lossless `ffmpeg -c copy -movflags +faststart` remux to `.m4a`
     - `ffprobe` duration verification (with `playurl.timelength` fallback)
  2. High-throughput anti-truncation Gemini ASR pipeline:
     - Multi-model RPD quota failover chain (`PerDay` 429 instant switch)
     - Multi-key round-robin support (env `GEMINI_API_KEY` or `--config-json`)
     - Direct inline bytes (`< 19 MB` and `<= 23 min`) to bypass Files API limits
     - Lossless `ffmpeg -f segment` chunking for long episodes + 10-min retry gate
     - Verbatim completeness gate (`chars/min >= --min-cpm` + ending check)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

DEFAULT_MODELS = [
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
    "gemini-3.7-flash",
    "gemini-3.1-flash-lite",
]

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
}

MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]

BASE_ASR_PROMPT = (
    "请将这段中文视频音频完整、逐字逐句转录为简体中文书面自然段。\n"
    "严格要求：\n"
    "1. 保留口播的全部事实、数字、时间、人名、地名、机构名、案例与所有细节，"
    "严禁摘要、严禁删减、严禁概括、严禁跳过任何片段。\n"
    "2. 自动修正明显的同音错别字，统一输出规范简体中文。\n"
    "3. 按语义自然分段，使用规范中文标点。\n"
    "4. 只输出逐字稿正文，绝不要输出任何开场白、说明、标题或结尾总结。"
)


def configure_stdio() -> None:
    """Ensure UTF-8 stdout/stderr on Windows terminals."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def sanitize_filename(name: str, max_len: int = 100) -> str:
    """Sanitize a title for cross-platform safe filenames."""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().rstrip(".")
    return (cleaned or "untitled")[:max_len]


def count_non_ws(text: str) -> int:
    """Count non-whitespace characters for CPM gating."""
    return len(re.sub(r"\s+", "", text))


def format_mmss(sec: float) -> str:
    """Format seconds as MM:SS."""
    total = max(0, int(round(sec)))
    m, s = divmod(total, 60)
    return f"{m:02d}:{s:02d}"


def resolve_binary(explicit: str | None, tool_name: str) -> str:
    """Locate ffmpeg/ffprobe binary from explicit arg or PATH."""
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return str(p)
        raise FileNotFoundError(f"Specified {tool_name} not found: {explicit}")
    found = shutil.which(tool_name)
    if not found:
        raise FileNotFoundError(
            f"'{tool_name}' not found on PATH. Install FFmpeg or pass --{tool_name} <path>."
        )
    return found


def derive_mixin_key(img_key: str, sub_key: str) -> str:
    """Derive 32-char Bilibili WBI mixin key from nav img/sub keys."""
    raw = img_key + sub_key
    return "".join(raw[i] for i in MIXIN_KEY_ENC_TAB if i < len(raw))[:32]


def sign_wbi(params: dict[str, Any], mixin_key: str, wts: int | None = None) -> dict[str, Any]:
    """Sign Bilibili API parameters using WBI MD5 signature."""
    p = dict(params)
    p["wts"] = int(time.time()) if wts is None else int(wts)
    p = dict(sorted(p.items()))
    p = {k: "".join(c for c in str(v) if c not in "!'()*") for k, v in p.items()}
    query = urllib.parse.urlencode(p)
    p["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return p


def filter_cdn_urls(base_url: str | None, backup_urls: list[str] | None) -> list[str]:
    """Prioritize official bilivideo upos mirrors and demote unstable mcdn nodes."""
    raw = [u for u in ([base_url] + list(backup_urls or [])) if u]
    non_mcdn = [u for u in raw if "mcdn.bilivideo" not in u]
    upos_first = sorted(non_mcdn, key=lambda u: (0 if "bilivideo.com" in u else 1))
    mcdn = [u for u in raw if "mcdn.bilivideo" in u]
    return upos_first + mcdn


def check_transcript_gate(
    body: str, dur_sec: float, min_cpm: float = 200.0
) -> tuple[bool, int, float]:
    """Validate transcript completeness via chars/min and non-ellipsis ending."""
    chars = count_non_ws(body)
    if dur_sec <= 0:
        return False, chars, 0.0
    cpm = round(chars / (dur_sec / 60.0), 1)
    stripped = body.strip()
    if not stripped:
        return False, chars, cpm
    if stripped.endswith("...") or stripped.endswith("……"):
        return False, chars, cpm
    if dur_sec >= 30.0 and cpm < min_cpm:
        return False, chars, cpm
    return True, chars, cpm


def load_api_keys(config_json: Path | None) -> list[str]:
    """Load deduplicated Gemini API keys from env vars and/or explicit config JSON."""
    keys: list[str] = []

    def add(val: Any) -> None:
        if isinstance(val, str):
            s = val.strip()
            if s and s not in keys:
                keys.append(s)
        elif isinstance(val, list):
            for item in val:
                add(item)

    if config_json is not None:
        if not config_json.exists():
            raise FileNotFoundError(f"--config-json not found: {config_json}")
        data = json.loads(config_json.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            add(data.get("api_key"))
            add(data.get("api_keys"))
            add(data.get("gemini_api_key"))
            for section in ("gemini_api", "gemini"):
                sub = data.get(section)
                if isinstance(sub, dict):
                    add(sub.get("api_key"))
                    add(sub.get("api_keys"))

    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        add(os.environ.get(env_name))

    return keys


def get_probe_duration(ffprobe_bin: str, path: Path) -> float | None:
    """Return media duration in seconds via ffprobe, or None if invalid."""
    if not path.exists() or path.stat().st_size == 0:
        return None
    r = subprocess.run(
        [
            ffprobe_bin, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "csv=p=0", str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode != 0:
        return None
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def remux_m4s_to_m4a(ffmpeg_bin: str, m4s_path: Path, m4a_path: Path) -> bool:
    """Losslessly remux DASH .m4s audio into seekable .m4a container."""
    tmp_m4a = m4a_path.with_suffix(".tmp.m4a")
    r = subprocess.run(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(m4s_path), "-c", "copy", "-movflags", "+faststart", str(tmp_m4a),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode != 0 or not tmp_m4a.exists() or tmp_m4a.stat().st_size == 0:
        tmp_m4a.unlink(missing_ok=True)
        return False
    m4a_path.unlink(missing_ok=True)
    tmp_m4a.replace(m4a_path)
    return True


def split_audio_lossless(
    ffmpeg_bin: str, ffprobe_bin: str, src: Path, seg_sec: int, out_dir: Path
) -> list[Path]:
    """Losslessly segment audio into fixed-duration .m4a chunks."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.m4a"):
        old.unlink()
    pattern = str(out_dir / "part_%03d.m4a")
    subprocess.run(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src), "-f", "segment", "-segment_time", str(seg_sec),
            "-reset_timestamps", "1", "-c", "copy", pattern,
        ],
        check=True,
    )
    valid: list[Path] = []
    for p in sorted(out_dir.glob("part_*.m4a")):
        dur = get_probe_duration(ffprobe_bin, p)
        if p.stat().st_size > 1024 and dur is not None and dur >= 2.0:
            valid.append(p)
        else:
            p.unlink(missing_ok=True)
    return valid


def init_bilibili_session() -> tuple[str, dict[str, str]]:
    """Initialize unauthenticated Bilibili session cookies and WBI mixin key."""
    import requests

    s = requests.Session()
    s.headers.update(DEFAULT_HEADERS)
    s.get("https://www.bilibili.com/", timeout=15)
    nav = s.get("https://api.bilibili.com/x/web-interface/nav", timeout=15).json()
    wbi_img = (nav.get("data") or {}).get("wbi_img") or {}
    img_key = wbi_img.get("img_url", "").rsplit("/", 1)[-1].split(".")[0]
    sub_key = wbi_img.get("sub_url", "").rsplit("/", 1)[-1].split(".")[0]
    return derive_mixin_key(img_key, sub_key), s.cookies.get_dict()


def resolve_episodes(
    bvids: list[str],
    season_id: int | None,
    mid: int,
    expand_season: bool,
    cookies: dict[str, str],
) -> list[dict[str, Any]]:
    """Resolve target episodes from BVids and/or Bilibili UGC season ID."""
    import requests

    s = requests.Session()
    s.headers.update(DEFAULT_HEADERS)
    s.cookies.update(cookies)
    episodes: list[dict[str, Any]] = []
    seen_bvids: set[str] = set()

    def add_ep(ep: dict[str, Any]) -> None:
        bv = ep["bvid"]
        if bv not in seen_bvids:
            seen_bvids.add(bv)
            ep["index"] = len(episodes) + 1
            episodes.append(ep)

    def fetch_view_data(bvid: str) -> dict[str, Any]:
        r = s.get("https://api.bilibili.com/x/web-interface/view", params={"bvid": bvid}, timeout=15)
        data = r.json()
        if data.get("code") != 0:
            raise RuntimeError(f"view API failed for {bvid}: {data.get('message')}")
        return data["data"]

    if season_id is not None:
        page_num = 1
        page_size = 30
        season_bvids: list[dict[str, Any]] = []
        while True:
            r = s.get(
                "https://api.bilibili.com/x/polymer/web-space/seasons_archives_list",
                params={"mid": mid, "season_id": season_id, "page_num": page_num, "page_size": page_size},
                timeout=15,
            )
            payload = r.json()
            if payload.get("code") != 0:
                raise RuntimeError(f"seasons_archives_list failed: {payload.get('message')}")
            d = payload.get("data") or {}
            archives = d.get("archives") or []
            season_bvids.extend(archives)
            total = (d.get("page") or {}).get("total") or len(season_bvids)
            if len(season_bvids) >= total or not archives:
                break
            page_num += 1

        if not season_bvids:
            raise RuntimeError(f"No episodes found for season_id={season_id}")

        # Try full ugc_season metadata from first episode's view API
        first_vd = fetch_view_data(season_bvids[0]["bvid"])
        ugc = first_vd.get("ugc_season") or {}
        if ugc.get("id") == season_id and ugc.get("sections"):
            for sec in ugc["sections"]:
                for ep in sec.get("episodes") or []:
                    arc = ep.get("arc") or {}
                    page = ep.get("page") or {}
                    add_ep({
                        "bvid": ep["bvid"],
                        "aid": ep.get("aid"),
                        "cid": ep.get("cid"),
                        "title": ep.get("title") or arc.get("title") or ep["bvid"],
                        "duration_sec": float(arc.get("duration") or page.get("duration") or 0),
                    })
        else:
            for item in season_bvids:
                vd = fetch_view_data(item["bvid"])
                pages = vd.get("pages") or [{}]
                add_ep({
                    "bvid": item["bvid"],
                    "aid": vd.get("aid"),
                    "cid": vd.get("cid") or pages[0].get("cid"),
                    "title": vd.get("title") or item.get("title") or item["bvid"],
                    "duration_sec": float(pages[0].get("duration") or vd.get("duration") or 0),
                })

    for bvid in bvids:
        vd = fetch_view_data(bvid)
        ugc = vd.get("ugc_season")
        if expand_season and ugc and ugc.get("sections"):
            for sec in ugc["sections"]:
                for ep in sec.get("episodes") or []:
                    arc = ep.get("arc") or {}
                    page = ep.get("page") or {}
                    add_ep({
                        "bvid": ep["bvid"],
                        "aid": ep.get("aid"),
                        "cid": ep.get("cid"),
                        "title": ep.get("title") or arc.get("title") or ep["bvid"],
                        "duration_sec": float(arc.get("duration") or page.get("duration") or 0),
                    })
        else:
            pages = vd.get("pages") or [{}]
            add_ep({
                "bvid": bvid,
                "aid": vd.get("aid"),
                "cid": vd.get("cid") or pages[0].get("cid"),
                "title": vd.get("title") or bvid,
                "duration_sec": float(pages[0].get("duration") or vd.get("duration") or 0),
            })

    return episodes


def download_episode(
    ep: dict[str, Any],
    out_audio_dir: Path,
    tmp_dir: Path,
    mixin_key: str,
    cookies: dict[str, str],
    stream_pref: list[int],
    ffmpeg_bin: str,
    ffprobe_bin: str,
) -> dict[str, Any]:
    """Download DASH audio via official CDN failover and remux to .m4a."""
    import requests

    idx = ep["index"]
    bvid = ep["bvid"]
    cid = ep["cid"]
    expected_dur = float(ep["duration_sec"])
    safe_title = sanitize_filename(ep["title"])
    m4a_path = out_audio_dir / f"{idx:02d}_{safe_title}_{bvid}.m4a"
    m4s_path = tmp_dir / f"{idx:02d}_{bvid}.m4s"

    existing_dur = get_probe_duration(ffprobe_bin, m4a_path)
    if existing_dur is not None and (expected_dur <= 0 or abs(existing_dur - expected_dur) <= 5.0):
        return {
            "index": idx,
            "bvid": bvid,
            "title": ep["title"],
            "file": str(m4a_path),
            "size_bytes": m4a_path.stat().st_size,
            "expected_duration_sec": expected_dur,
            "actual_duration_sec": round(existing_dur, 2),
            "status": "skipped_existing",
        }

    sess = requests.Session()
    sess.headers.update(DEFAULT_HEADERS)
    sess.cookies.update(cookies)
    last_err = ""

    for attempt in range(3):
        try:
            r_play = sess.get(
                "https://api.bilibili.com/x/player/wbi/playurl",
                params=sign_wbi({"bvid": bvid, "cid": cid, "fnval": 16, "fourk": 0}, mixin_key),
                timeout=15,
            )
            pdata = r_play.json()
            if pdata.get("code") != 0:
                raise RuntimeError(f"playurl error {pdata.get('code')}: {pdata.get('message')}")
            inner = pdata.get("data") or {}
            tl_ms = inner.get("timelength")
            playurl_dur = (float(tl_ms) / 1000.0) if tl_ms else expected_dur
            audios = (inner.get("dash") or {}).get("audio") or []
            if not audios:
                raise RuntimeError("No DASH audio streams found")

            by_id = {a.get("id"): a for a in audios}
            chosen = next((by_id[sid] for sid in stream_pref if sid in by_id), None) or audios[0]
            candidates = filter_cdn_urls(chosen.get("baseUrl"), chosen.get("backupUrl"))

            ok_dl = False
            cdn_host = ""
            for url in candidates:
                host = urllib.parse.urlparse(url).netloc
                tmp_part = m4s_path.with_suffix(".part")
                tmp_part.unlink(missing_ok=True)
                try:
                    resp = sess.get(url, timeout=30, stream=True)
                    if resp.status_code != 200:
                        last_err = f"HTTP {resp.status_code} from {host}"
                        continue
                    clen = resp.headers.get("Content-Length")
                    with open(tmp_part, "wb") as f:
                        for chunk in resp.iter_content(chunk_size=256 * 1024):
                            if chunk:
                                f.write(chunk)
                    if clen and tmp_part.stat().st_size != int(clen):
                        last_err = f"Truncated ({tmp_part.stat().st_size}/{clen}) from {host}"
                        tmp_part.unlink(missing_ok=True)
                        continue
                    tmp_part.replace(m4s_path)
                    dur_m4s = get_probe_duration(ffprobe_bin, m4s_path)
                    ref_dur = playurl_dur if (expected_dur <= 0 or abs((dur_m4s or 0) - expected_dur) > 5.0) else expected_dur
                    if dur_m4s is None or (ref_dur > 0 and abs(dur_m4s - ref_dur) > 5.0):
                        last_err = f"Duration mismatch ({dur_m4s} vs {ref_dur}) from {host}"
                        m4s_path.unlink(missing_ok=True)
                        continue
                    ok_dl = True
                    cdn_host = host
                    break
                except Exception as exc:
                    last_err = f"{host}: {exc}"
                    tmp_part.unlink(missing_ok=True)

            if not ok_dl:
                raise RuntimeError(f"All CDNs failed: {last_err}")
            if not remux_m4s_to_m4a(ffmpeg_bin, m4s_path, m4a_path):
                raise RuntimeError("ffmpeg remux failed")

            actual_dur = get_probe_duration(ffprobe_bin, m4a_path)
            m4s_path.unlink(missing_ok=True)
            if actual_dur is None:
                raise RuntimeError("ffprobe failed on output .m4a")
            return {
                "index": idx,
                "bvid": bvid,
                "title": ep["title"],
                "file": str(m4a_path),
                "size_bytes": m4a_path.stat().st_size,
                "expected_duration_sec": expected_dur,
                "playurl_duration_sec": round(playurl_dur, 2),
                "actual_duration_sec": round(actual_dur, 2),
                "stream_id": chosen.get("id"),
                "cdn_host": cdn_host,
                "status": "ok",
            }
        except Exception as exc:
            last_err = str(exc)
            time.sleep(1.5 * (attempt + 1))

    return {
        "index": idx,
        "bvid": bvid,
        "title": ep["title"],
        "file": str(m4a_path),
        "expected_duration_sec": expected_dur,
        "status": "failed",
        "error": last_err,
    }


class GeminiQuotaRouter:
    """Thread-safe multi-key and multi-model quota failover router."""

    def __init__(self, api_keys: list[str], models: list[str]) -> None:
        self.api_keys = api_keys
        self.models = models
        self._lock = threading.Lock()
        self._exhausted: set[tuple[int, str]] = set()
        self._rr = 0

    def next_pair(self) -> tuple[int, str, str] | None:
        with self._lock:
            n_keys = len(self.api_keys)
            for offset in range(n_keys):
                ki = (self._rr + offset) % n_keys
                for model in self.models:
                    if (ki, model) not in self._exhausted:
                        self._rr = (ki + 1) % n_keys
                        return ki, self.api_keys[ki], model
        return None

    def mark_exhausted(self, key_idx: int, model: str) -> None:
        with self._lock:
            self._exhausted.add((key_idx, model))


def transcribe_audio_file(
    router: GeminiQuotaRouter,
    audio_path: Path,
    dur_sec: float,
    prompt: str,
) -> tuple[str, dict[str, Any]]:
    """Transcribe a single audio file/chunk inline via Gemini API with retries."""
    from google import genai
    from google.genai import types

    data = audio_path.read_bytes()
    ext = audio_path.suffix.lower()
    mime = "audio/wav" if ext == ".wav" else ("audio/mpeg" if ext == ".mp3" else "audio/mp4")

    last_err = ""
    for attempt in range(8):
        pair = router.next_pair()
        if pair is None:
            raise RuntimeError("All (API key, model) pairs exhausted daily quota.")
        key_idx, api_key, model_name = pair
        try:
            client = genai.Client(api_key=api_key)
            cfg_kwargs: dict[str, Any] = {
                "temperature": 0.1,
                "max_output_tokens": 65536,
            }
            if any(tag in model_name for tag in ("3.5-flash", "3.6-flash", "3.7-flash", "3.8-flash")):
                cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)

            t0 = time.time()
            resp = client.models.generate_content(
                model=model_name,
                contents=[types.Part.from_bytes(data=data, mime_type=mime), prompt],
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            dt = time.time() - t0
            text = (resp.text or "").strip()
            if not text:
                raise RuntimeError("Empty transcript returned")
            um = resp.usage_metadata
            return text, {
                "model": model_name,
                "dur_sec": round(dur_sec, 2),
                "elapsed_sec": round(dt, 2),
                "prompt_tokens": getattr(um, "prompt_token_count", None) if um else None,
                "candidates_tokens": getattr(um, "candidates_token_count", None) if um else None,
            }
        except Exception as exc:
            last_err = str(exc)
            if "PerDay" in last_err or "requests per day" in last_err.lower():
                router.mark_exhausted(key_idx, model_name)
                print(f"    [quota] key#{key_idx} {model_name} RPD exhausted; switching...", flush=True)
                continue
            wait = min(90.0, (6.0 * (1.7 ** attempt)) + random.uniform(1.0, 3.0))
            print(f"    [retry {attempt + 1}/8] ({model_name}) {audio_path.name}: {last_err[:120]} -> {wait:.1f}s", flush=True)
            time.sleep(wait)

    raise RuntimeError(f"Failed after 8 attempts on {audio_path.name}: {last_err}")


def transcribe_episode_item(
    item: dict[str, Any],
    out_txt_dir: Path,
    seg_tmp_root: Path,
    router: GeminiQuotaRouter,
    ffmpeg_bin: str,
    ffprobe_bin: str,
    min_cpm: float,
    chunk_sec: int,
    fallback_chunk_sec: int,
    prompt_extra: str,
) -> dict[str, Any]:
    """Transcribe one audio file with automatic segmentation and CPM self-healing."""
    idx = item["index"]
    bvid = item.get("bvid") or f"item{idx:02d}"
    title = item.get("title") or Path(item["file"]).stem
    audio_path = Path(item["file"])
    dur_sec = float(item["actual_duration_sec"])
    size_bytes = audio_path.stat().st_size
    out_txt = out_txt_dir / f"{audio_path.stem}.txt"

    if out_txt.exists() and out_txt.stat().st_size >= 300:
        raw = out_txt.read_text(encoding="utf-8", errors="replace")
        sep = "========================================"
        if sep in raw:
            body = raw.split(sep, 1)[1].strip()
            ok, chars, cpm = check_transcript_gate(body, dur_sec, min_cpm)
            if ok:
                return {
                    "index": idx, "bvid": bvid, "title": title, "file": str(out_txt),
                    "duration_sec": round(dur_sec, 2), "chars": chars, "chars_per_min": cpm,
                    "segments": 0, "status": "skipped_existing", "gate_passed": True,
                }

    base_prompt = BASE_ASR_PROMPT + (f"\n补充专有名词参考：{prompt_extra}" if prompt_extra else "")

    def run_pass(seg_len: int | None) -> tuple[str, list[dict[str, Any]], bool]:
        if seg_len is None and size_bytes < 19 * 1024 * 1024 and dur_sec <= 23 * 60:
            txt, meta = transcribe_audio_file(router, audio_path, dur_sec, base_prompt)
            ok, chars, cpm = check_transcript_gate(txt, dur_sec, min_cpm)
            meta.update({"part": 1, "chars": chars, "chars_per_min": cpm, "gate_ok": ok})
            return txt, [meta], ok

        actual_seg = seg_len or chunk_sec
        ep_seg_dir = seg_tmp_root / f"ep{idx:02d}_s{actual_seg}"
        parts = split_audio_lossless(ffmpeg_bin, ffprobe_bin, audio_path, actual_seg, ep_seg_dir)
        texts: list[str] = []
        details: list[dict[str, Any]] = []
        all_ok = True
        try:
            for pi, p in enumerate(parts, 1):
                p_dur = get_probe_duration(ffprobe_bin, p) or 0.0
                p_prompt = f"（长音频第 {pi}/{len(parts)} 段，请从头至尾完整逐字转录）\n" + base_prompt
                t_seg, meta = transcribe_audio_file(router, p, p_dur, p_prompt)
                seg_ok, chars, cpm = check_transcript_gate(t_seg, p_dur, min_cpm)
                if not seg_ok:
                    all_ok = False
                meta.update({"part": pi, "chars": chars, "chars_per_min": cpm, "gate_ok": seg_ok})
                details.append(meta)
                texts.append(t_seg)
        finally:
            shutil.rmtree(ep_seg_dir, ignore_errors=True)

        merged = "\n\n".join(texts).strip()
        whole_ok, _, _ = check_transcript_gate(merged, dur_sec, min_cpm)
        return merged, details, (all_ok and whole_ok)

    try:
        mode = "inline" if (size_bytes < 19 * 1024 * 1024 and dur_sec <= 23 * 60) else f"segment_{chunk_sec}s"
        body, seg_details, gate_ok = run_pass(None)
        if not gate_ok:
            print(f"  [Ep {idx:02d}] Gate failed ({mode}), retrying with {fallback_chunk_sec}s segments...", flush=True)
            mode = f"fallback_{fallback_chunk_sec}s"
            body2, details2, ok2 = run_pass(fallback_chunk_sec)
            if count_non_ws(body2) >= count_non_ws(body) or ok2:
                body, seg_details, gate_ok = body2, details2, ok2

        _, chars, cpm = check_transcript_gate(body, dur_sec, min_cpm)
        header = (
            f"标题：{title}\n"
            f"BV号：{bvid}\n"
            f"音频时长：{format_mmss(dur_sec)}（{dur_sec:.2f}秒）\n"
            f"字数：{chars}\n"
            f"========================================\n\n"
        )
        tmp_txt = out_txt.with_suffix(".tmp.txt")
        tmp_txt.write_text(header + body + "\n", encoding="utf-8")
        tmp_txt.replace(out_txt)
        models_used = sorted({d.get("model", "") for d in seg_details if d.get("model")})
        return {
            "index": idx, "bvid": bvid, "title": title, "file": str(out_txt),
            "duration_sec": round(dur_sec, 2), "chars": chars, "chars_per_min": cpm,
            "mode": mode, "segments": len(seg_details), "model_used": ",".join(models_used),
            "segment_details": seg_details, "status": "ok", "gate_passed": gate_ok,
        }
    except Exception as exc:
        return {
            "index": idx, "bvid": bvid, "title": title, "file": str(out_txt),
            "duration_sec": round(dur_sec, 2), "chars": 0, "chars_per_min": 0.0,
            "status": "failed", "error": str(exc), "gate_passed": False,
        }


def run_self_test() -> int:
    """Run deterministic offline unit tests covering core helpers and CLI parsing."""
    assert sanitize_filename('a/b:c*d?"<>|\n  test...') == "a_b_c_d_ test"
    assert format_mmss(818.13) == "13:38"
    assert count_non_ws("你好，世界！\n  123 ") == 9

    # WBI test vector determinism
    mk = derive_mixin_key("7cd084941338484aae1ad9425b84077c", "4932caff0ff746eab6f01bf08b70ac45")
    assert len(mk) == 32
    signed = sign_wbi({"bvid": "BV1xx411c7mD", "cid": 12345}, mk, wts=1700000000)
    assert len(signed["w_rid"]) == 32 and str(signed["wts"]) == "1700000000"

    # CDN filtering test
    cdns = filter_cdn_urls(
        "https://xy1.mcdn.bilivideo.cn:8082/a.m4s",
        ["https://svx.edge.example.cn/a.m4s", "https://upos-sz-mirrorhw.bilivideo.com/a.m4s"],
    )
    assert "bilivideo.com" in cdns[0] and "mcdn.bilivideo" in cdns[-1]

    # Gate checks
    ok1, c1, cpm1 = check_transcript_gate("这是一段完整的中文测试文本。" * 25, 60.0, min_cpm=200.0)
    assert ok1 and c1 == 350 and cpm1 == 350.0
    ok2, _, _ = check_transcript_gate("半截文本……", 60.0, min_cpm=200.0)
    assert not ok2
    ok3, _, _ = check_transcript_gate("太短了。", 120.0, min_cpm=200.0)
    assert not ok3

    # Config JSON & env loading test using temporary directory
    with tempfile.TemporaryDirectory() as td:
        cfg_p = Path(td) / "cfg.json"
        cfg_p.write_text(json.dumps({"gemini_api": {"api_key": "test_dummy_1"}, "gemini": {"api_key": "test_dummy_2"}}))
        keys = load_api_keys(cfg_p)
        assert "test_dummy_1" in keys and "test_dummy_2" in keys

    # Quota router failover test
    router = GeminiQuotaRouter(["k1"], ["m1", "m2"])
    _, _, m_first = router.next_pair()  # type: ignore[misc]
    assert m_first == "m1"
    router.mark_exhausted(0, "m1")
    _, _, m_second = router.next_pair()  # type: ignore[misc]
    assert m_second == "m2"
    router.mark_exhausted(0, "m2")
    assert router.next_pair() is None

    # Parser test
    parser = build_parser()
    ns = parser.parse_args(["--season-id", "6250672", "--out-dir", "./out", "--download-only", "--concurrency", "4"])
    assert ns.season_id == 6250672 and ns.download_only and ns.concurrency == 4

    ff_ok = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
    print(f"[SELF-TEST] ALL CHECKS PASSED (ffmpeg/ffprobe on PATH: {ff_ok})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bilibili zero-cookie audio downloader & anti-truncation Gemini verbatim Chinese ASR CLI."
    )
    parser.add_argument("--season-id", type=int, default=None, help="Bilibili UGC season ID")
    parser.add_argument("--mid", type=int, default=0, help="Optional UP mid for --season-id (default 0)")
    parser.add_argument("--bvid", nargs="*", default=[], help="One or more Bilibili BVids")
    parser.add_argument("--expand-season", action="store_true", help="Expand full ugc_season when passing --bvid")
    parser.add_argument("--out-dir", type=Path, help="Output root directory")
    parser.add_argument("--audio-subdir", default="01_audio", help="Audio subfolder under --out-dir")
    parser.add_argument("--transcript-subdir", default="02_transcripts", help="Transcript subfolder under --out-dir")
    parser.add_argument("--download-only", action="store_true", help="Only download and verify audio files")
    parser.add_argument("--transcribe-only", action="store_true", help="Only transcribe existing audio files in --out-dir")
    parser.add_argument("--min-cpm", type=float, default=200.0, help="Minimum chars/min gate threshold (default 200)")
    parser.add_argument("--concurrency", type=int, default=4, help="Download concurrency (default 4)")
    parser.add_argument("--asr-concurrency", type=int, default=2, help="ASR concurrency (default 2)")
    parser.add_argument("--config-json", type=Path, default=None, help="Optional JSON config containing Gemini API key(s)")
    parser.add_argument("--models", default=",".join(DEFAULT_MODELS), help="Comma-separated Gemini model failover chain")
    parser.add_argument("--stream-preference", default="30232,30216,30280", help="Comma-separated DASH audio stream IDs")
    parser.add_argument("--chunk-sec", type=int, default=960, help="Segment duration in seconds for long audio (default 960)")
    parser.add_argument("--fallback-chunk-sec", type=int, default=600, help="Retry segment duration if CPM gate fails (default 600)")
    parser.add_argument("--prompt-extra", default="", help="Optional proper nouns hint for ASR")
    parser.add_argument("--ffmpeg", default=None, help="Optional explicit path to ffmpeg binary")
    parser.add_argument("--ffprobe", default=None, help="Optional explicit path to ffprobe binary")
    parser.add_argument("--self-test", action="store_true", help="Run deterministic offline self-tests and exit")
    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()

    if not args.out_dir:
        parser.error("--out-dir is required unless --self-test is specified.")

    if not args.transcribe_only and args.season_id is None and not args.bvid:
        parser.error("Specify --season-id or --bvid (or use --transcribe-only).")

    ffmpeg_bin = resolve_binary(args.ffmpeg, "ffmpeg")
    ffprobe_bin = resolve_binary(args.ffprobe, "ffprobe")

    out_dir = args.out_dir.resolve()
    audio_dir = out_dir / args.audio_subdir
    transcript_dir = out_dir / args.transcript_subdir
    work_dir = out_dir / "_work"
    audio_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    dl_manifest_path = work_dir / "download_manifest.json"
    dl_items: list[dict[str, Any]] = []

    if not args.transcribe_only:
        mixin_key, cookies = init_bilibili_session()
        episodes = resolve_episodes(list(args.bvid), args.season_id, args.mid, args.expand_season, cookies)
        stream_pref = [int(x.strip()) for x in args.stream_preference.split(",") if x.strip()]
        m4s_tmp = work_dir / "m4s_tmp"
        m4s_tmp.mkdir(parents=True, exist_ok=True)

        t0 = time.time()
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
            futs = [
                pool.submit(download_episode, ep, audio_dir, m4s_tmp, mixin_key, cookies, stream_pref, ffmpeg_bin, ffprobe_bin)
                for ep in episodes
            ]
            for fut in concurrent.futures.as_completed(futs):
                res = fut.result()
                dl_items.append(res)
                print(f"[DL {res['index']:02d}/{len(episodes)}] {res['status']} | {res['bvid']} | {res.get('actual_duration_sec')}s", flush=True)

        dl_items.sort(key=lambda x: x["index"])
        shutil.rmtree(m4s_tmp, ignore_errors=True)
        ok_dl = sum(1 for x in dl_items if x["status"] in ("ok", "skipped_existing"))
        dl_manifest_path.write_text(
            json.dumps({"total": len(dl_items), "verified_ok": ok_dl, "elapsed_sec": round(time.time() - t0, 2), "items": dl_items}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"Download complete: {ok_dl}/{len(dl_items)} verified -> {dl_manifest_path}", flush=True)
        if args.download_only:
            return 0 if ok_dl == len(dl_items) else 1
    else:
        if dl_manifest_path.exists():
            dl_items = [
                x for x in json.loads(dl_manifest_path.read_text(encoding="utf-8")).get("items", [])
                if x.get("status") in ("ok", "skipped_existing")
            ]
        else:
            audio_files = sorted(
                p for p in audio_dir.iterdir()
                if p.is_file() and p.suffix.lower() in (".m4a", ".mp3", ".wav", ".mp4")
            )
            for idx, p in enumerate(audio_files, 1):
                dur = get_probe_duration(ffprobe_bin, p) or 0.0
                m_bv = re.search(r"(BV[0-9A-Za-z]+)", p.stem)
                dl_items.append({
                    "index": idx,
                    "bvid": m_bv.group(1) if m_bv else "",
                    "title": p.stem,
                    "file": str(p),
                    "actual_duration_sec": dur,
                    "status": "ok",
                })

    api_keys = load_api_keys(args.config_json)
    if not api_keys:
        print("ERROR: No Gemini API key found (set GEMINI_API_KEY or pass --config-json).", file=sys.stderr)
        return 2

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    router = GeminiQuotaRouter(api_keys, models)
    transcript_dir.mkdir(parents=True, exist_ok=True)
    seg_tmp_root = work_dir / "seg_tmp"
    seg_tmp_root.mkdir(parents=True, exist_ok=True)

    valid_dl = [x for x in dl_items if x.get("status") in ("ok", "skipped_existing")]
    asr_items: list[dict[str, Any]] = []
    t1 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.asr_concurrency)) as pool:
        futs = [
            pool.submit(
                transcribe_episode_item,
                item, transcript_dir, seg_tmp_root, router,
                ffmpeg_bin, ffprobe_bin, args.min_cpm,
                args.chunk_sec, args.fallback_chunk_sec, args.prompt_extra,
            )
            for item in valid_dl
        ]
        for fut in concurrent.futures.as_completed(futs):
            res = fut.result()
            asr_items.append(res)
            print(
                f"[ASR {res['index']:02d}/{len(valid_dl)}] {res['status']} | gate={res['gate_passed']} | "
                f"{res['chars']} chars ({res['chars_per_min']} cpm) | {res['bvid']}",
                flush=True,
            )

    asr_items.sort(key=lambda x: x["index"])
    shutil.rmtree(seg_tmp_root, ignore_errors=True)
    passed = sum(1 for x in asr_items if x["gate_passed"])
    total_chars = sum(x["chars"] for x in asr_items)
    asr_manifest_path = work_dir / "transcript_manifest.json"
    asr_manifest_path.write_text(
        json.dumps({
            "total": len(asr_items),
            "gate_passed": passed,
            "total_chars": total_chars,
            "elapsed_sec": round(time.time() - t1, 2),
            "items": asr_items,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Transcription complete: {passed}/{len(asr_items)} gate passed ({total_chars} chars) -> {asr_manifest_path}", flush=True)
    return 0 if passed == len(asr_items) else 1


if __name__ == "__main__":
    raise SystemExit(main())
