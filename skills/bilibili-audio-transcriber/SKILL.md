---
name: bilibili-audio-transcriber
description: "Bilibili single video or UGC season audio downloader (WBI + official CDN mirror failover + lossless m4a remux) and anti-truncation Gemini multi-model verbatim Chinese ASR pipeline with chars-per-minute gate."
---

# Bilibili Audio Downloader & Verbatim Gemini ASR

零 Cookie 并发抓取 B 站单视频或 UGC 合集纯音频（WBI 签名 + 过滤 `mcdn` PCDN + `upos` 官方镜像切换 + `ffmpeg` 无损转封装 `.m4a`），并对接 Gemini 多模型配额池轮换与防截断切片逐字转录流水线（内置 `chars/min` 完整性门禁自愈）。

## 适用场景
- 批量归档 B 站 UP 主合集或单视频纯音频，生成标准可拖拽 `.m4a`。
- 在无 B 站登录态（无法直接获取 AI 字幕）或高语速长视频场景下，全自动产出一比一逐字简体中文稿件。

## 依赖准备
- Python 3.10+，安装 `requests` 与 `google-genai`（如 `pip install requests google-genai`）。
- 系统 `PATH` 可调用 `ffmpeg` 与 `ffprobe`（或通过 `--ffmpeg` / `--ffprobe` 指定路径）。
- 通过环境变量 `GEMINI_API_KEY`（或 `GOOGLE_API_KEY`）提供密钥，或传入 `--config-json <path>`。

## 常用命令示例

```bash
# 1. 离线自检（零网络、零密钥）
python scripts/bili_audio_asr.py --self-test

# 2. 抓取整个 B 站合集并完成逐字转录
export GEMINI_API_KEY="your-key-here"
python scripts/bili_audio_asr.py \
  --season-id 6250672 \
  --out-dir ./output_collection \
  --concurrency 4 \
  --min-cpm 200

# 3. 仅从单个 BV 号展开其所属合集并只下载音频
python scripts/bili_audio_asr.py \
  --bvid BV1RvYqzfEHo \
  --expand-season \
  --out-dir ./output_collection \
  --download-only

# 4. 仅对已下载音频目录执行转录（支持断点续传与独立 JSON 配置）
python scripts/bili_audio_asr.py \
  --out-dir ./output_collection \
  --transcribe-only \
  --config-json /path/to/gemini_config.json \
  --asr-concurrency 2
```

## 核心工程避坑与门禁机制

1. **B 站 WBI 签名与 CDN 容错**：
   - 启动时从 `/x/web-interface/nav` 实时提取 `wbi_img` 并派生 32 位 `mixin_key`，对 `/x/player/wbi/playurl` 做 MD5 签名请求 DASH 音频（默认优先 `30232` 103kbps AAC，回退 `30216` / `30280`）。
   - 自动过滤易触发 `SSLEOFError` 的 `*.mcdn.bilivideo.cn` PCDN 节点，优先路由 `upos-*` 官方镜像并校验 `Content-Length` 与 `ffprobe` 时长（若外层合集缓存时长陈旧则以 `playurl.timelength` 为准）。
   - 使用 `ffmpeg -c copy -movflags +faststart` 无损转封装为标准 `.m4a` 后自动清理临时 `.m4s`。

2. **Gemini 多模型 RPD 配额池与防截断门禁**：
   - **内联直传免上传崩溃**：`< 19 MB` 且 `<= 23 分钟` 的音频直接走 `types.Part.from_bytes` 内联发送，避开 `Files API` 上传非 ASCII 文件名编码问题。
   - **超长集无损分段**：超过 `23 分钟` 或 `>= 19 MB` 自动用 `ffmpeg -f segment -c copy` 切分为 `16 分钟`（`--chunk-sec 960`）分片逐段转录再合并。
   - **PerDay 配额瞬切**：遇到单模型免费层 `PerDay` `429` 限流时，按 `--models` 链（默认 `gemini-3.5-flash` → `gemini-3.8-flash` → `gemini-4-hydrogen` → `gemini-3.7-flash` → `gemini-3.1-flash-lite`）立即标记并切换下一模型，遇 `503`/断连则指数退避重试。
   - **`chars/min` 完整性门禁自愈**：每段与整集自动计算非空白字数速率，若低于 `--min-cpm`（默认 `200` 字/分钟）或出现 `...` / `……` 截断结尾，自动按 `--fallback-chunk-sec 600`（10 分钟分片）重跑补全。
