#!/usr/bin/env python3
"""deepseek_agent_worker.py — 基于纯标准库的 DeepSeek 多轮本机工具调用执行器。

使用 OpenAI-compatible Function Calling (/chat/completions) 协议，
CLI 参数与 JSON 输出格式与同目录 antigravity_sdk_worker.py 保持完全兼容。
仅依赖 Python 标准库，无第三方依赖。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import paths_util  # noqa: E402

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_TIMEOUT_SEC = 180
DEFAULT_MAX_STEPS = 35
DEFAULT_MAX_TOKENS = 4096
DEFAULT_TEMPERATURE = 0.2
RETRY_BACKOFF_SECS = (2.0, 5.0)

READ_FILE_MAX_CHARS = 12000
COMMAND_OUTPUT_MAX_CHARS = 8000
SEARCH_MAX_FILE_BYTES = 1024 * 1024
SEARCH_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
USER_ERROR_MAX_LEN = 400

SYSTEM_INSTRUCTIONS = r"""你是本地工程任务执行器，正在用户指定的本机工作目录上通过受控工具直接执行任务。

【核心工作准则】
1. 对用户下达的任务，直接调用本机工具（读取文件、列目录、搜索文本、写入/编辑文件、运行命令）完成实际操作，并以工具返回结果作为唯一事实依据；严禁凭空编造未执行的操作、文件内容、路径或测试输出。
2. 安全规范（绝对禁止）：
   - 严禁输出或泄露任何 API Key、Secret、Token、Webhook URL、密码或本地隐私配置明文；
   - 严禁执行破坏性删除、格式化磁盘、强制推送（git push --force / -f）或未经授权的高危系统修改；
   - 若任务需要高风险破坏性操作，立即停止修改并说明受阻原因，请用户确认。
3. 回答必须使用简洁、严谨、平实的简体中文。严禁使用比喻、类比、拟人、文学化、游戏化及任何非正式称呼，一律使用严格、平实、标准的科学、工程与学术语言。默认按以下结构输出：
   1. 执行结果（成功 / 受阻）
   2. 做了什么
   3. 文件/产物路径（如有）
   4. 验证结果
   若用户明确指定了极简格式（例如“只用一句话告诉我”），则严格按用户要求格式直接输出准确结果。

【本机常用目录导航】
- 全机任务总台账：`D:\智能体公司\_同步\tasks_v03.json`（查看近期任务与项目进度时优先读此文件或用 `run_command` 轻量过滤）
- 所有正式业务/学习/论文/数学/开发项目：`D:\工作区文件\`（先读 `D:\工作区文件\README.md` 索引；数学与论文项目在 `D:\工作区文件\论文写作项目\数学专区\` 与 `D:\工作区文件\数学机制提出工具\`）
- 机房工具与日志：`D:\智能体公司\08_机房\工具\v0.3\`、`D:\智能体公司\08_机房\日志\`
- 检索原则：查询进度类问题时，优先用 1~3 步定位核心索引/台账/最新摘要文件，避免递归乱翻无关大目录。"""

READ_ONLY_APPENDIX = (
    "\n\n【当前运行模式：只读模式（--read-only）】\n"
    "当前仅允许只读查看工具（read_file、list_dir、search_text），禁止修改文件或执行命令。"
)

READ_ONLY_TOOL_NAMES = {"read_file", "list_dir", "search_text"}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取文本文件指定行范围（相对路径基于工作目录解析），返回带行号内容，单次最多 12,000 字符。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件路径（绝对路径或相对工作目录路径）"},
                    "start_line": {"type": "integer", "description": "起始行号（从 1 开始，默认 1）", "default": 1},
                    "end_line": {"type": "integer", "description": "结束行号（含，默认 200）", "default": 200},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出目录中的子目录和文件，标明 [DIR] / [FILE] 与文件字节大小。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "目录路径（默认当前工作目录 '.'）", "default": "."},
                    "max_entries": {"type": "integer", "description": "最多返回的条目数（默认 100）", "default": 100},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_text",
            "description": "在目录或文件中搜索文本/正则表达式（自动跳过 .git/node_modules/__pycache__/.venv 及 >1MB 文件）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "搜索目录或文件路径（默认 '.'）", "default": "."},
                    "pattern": {"type": "string", "description": "要搜索的文本或正则表达式"},
                    "max_hits": {"type": "integer", "description": "最多返回匹配行数（默认 40）", "default": 40},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "创建、覆盖或追加写入 UTF-8 文本文件（只读模式下禁用）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "目标文件路径"},
                    "content": {"type": "string", "description": "写入的文本内容"},
                    "append": {"type": "boolean", "description": "是否追加写入（默认 false，覆盖写入）", "default": False},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "在文本文件中精确查找并替换指定字符串（只读模式下禁用）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "目标文件路径"},
                    "target": {"type": "string", "description": "要精确匹配的原始文本"},
                    "replacement": {"type": "string", "description": "替换后的新文本"},
                },
                "required": ["path", "target", "replacement"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "通过 PowerShell 执行受控命令，输出截断在 8,000 字符内并自动脱敏（只读模式下禁用，破坏性命令会被拦截）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的 PowerShell 命令"},
                    "cwd": {"type": "string", "description": "可选工作目录（默认使用任务工作目录）", "default": ""},
                    "timeout": {"type": "integer", "description": "命令超时时间（秒，默认 60）", "default": 60},
                },
                "required": ["command"],
            },
        },
    },
]

# 高危破坏性命令硬性拦截规则：(正则, 中文拦截原因)
DANGEROUS_COMMAND_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)rm\s+(?:-[a-z]*r[a-z]*f[a-z]*|-[a-z]*f[a-z]*r[a-z]*|--recursive\s+--force)\s+[\"']?(?:/(?:\*|\s|$|\"|')|~(?:/|\*|\s|$|\"|')|[a-z]:[\\/]*(?:\*|\s|$|\"|'))"),
        "禁止执行针对根目录或主目录的递归强制删除（rm -rf）",
    ),
    (
        re.compile(r"(?i)\bremove-item\b[^\r\n;|&]*?(?:[\"']?[a-z]:[\\/]+(?:\*|\s|$|\"|')|(?:-path|-literalpath)\s+[\"']?[a-z]:[\\/]+(?:\*|\s|$|\"|'))"),
        "禁止使用 Remove-Item 删除盘符根目录",
    ),
    (
        re.compile(r"(?i)\bformat-volume\b"),
        "禁止执行 Format-Volume 格式化操作",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)format(?:\.com)?\s+[a-z]:"),
        "禁止执行 disk/drive format 命令",
    ),
    (
        re.compile(r"(?i)\bclear-disk\b"),
        "禁止执行 Clear-Disk 清空磁盘操作",
    ),
    (
        re.compile(r"(?i)\bdiskpart\b"),
        "禁止执行 diskpart 磁盘分区操作",
    ),
    (
        re.compile(r"(?i)\bgit\s+push\b[^\r\n;|&]*(?:--force(?:\s|$)|-f(?:\s|$))"),
        "禁止执行 git push --force / -f 强制推送",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)(?:del|erase|rd|rmdir)\b[^\r\n;|&]*/s[^\r\n;|&]*[\"']?[a-z]:[\\/]+(?:\*|\s|$|\"|')"),
        "禁止针对盘符根目录执行递归删除（del/rd/rmdir /s）",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)(?:del|erase)\b[^\r\n;|&]*[\"']?[a-z]:[\\/]+(?:\*|\s|$|\"|')[^\r\n;|&]*/s"),
        "禁止针对盘符根目录执行递归删除（del /s）",
    ),
    (
        re.compile(r"(?i)\b(?:stop-computer|restart-computer|shutdown(?:\.exe)?\s+/[sr])\b"),
        "禁止执行关机或重启系统命令",
    ),
    (
        re.compile(r"(?i)\breg\s+delete\s+[\"']?(?:hklm|hkcr|hkey_local_machine|hkey_classes_root)\\"),
        "禁止删除系统级注册表项（HKLM/HKCR）",
    ),
]


def configure_stdio() -> None:
    """确保 Windows 控制台使用 UTF-8 无 BOM 输出。"""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def redact_secrets(text: str, extra_secrets: tuple[str, ...] | list[str] | str = ()) -> str:
    """脱敏 API Key、Token、Bearer、Webhook、open_id 等敏感信息。"""
    if not text:
        return ""
    cleaned = str(text)
    if isinstance(extra_secrets, str):
        secrets_list = [extra_secrets] if extra_secrets else []
    else:
        secrets_list = [str(s) for s in extra_secrets if s]
    for sec in secrets_list:
        if len(sec) >= 4:
            cleaned = cleaned.replace(sec, "***")
    cleaned = re.sub(r"ou_[0-9a-fA-F]{16,}", "ou_***", cleaned)
    cleaned = re.sub(
        r"https?://open\.feishu\.cn/open-apis/bot/v2/hook/[A-Za-z0-9\-_]+",
        "https://open.feishu.cn/open-apis/bot/v2/hook/***",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(?i)(app_secret|secret|webhook|webhook_url|api_key|x-goog-api-key|token)\s*[=:]\s*[\"']?[^\s\"',;}]+",
        r"\1=***",
        cleaned,
    )
    cleaned = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]+", r"\1***", cleaned)
    cleaned = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}", "sk-***", cleaned)
    cleaned = re.sub(r"\bAIza[0-9A-Za-z_-]{20,}", "AIza***", cleaned)
    return cleaned


def _format_user_error(message: str, secrets: tuple[str, ...] = ()) -> str:
    safe = redact_secrets(message, secrets).strip()
    if len(safe) > USER_ERROR_MAX_LEN:
        return safe[: USER_ERROR_MAX_LEN - 3] + "..."
    return safe


def resolve_settings(
    cfg: dict[str, Any],
    model_override: str = "",
) -> tuple[str, str, str, tuple[str, ...]]:
    """返回 (api_key, base_url, model, extra_secrets_for_redaction)。"""
    ds_cfg = cfg.get("deepseek") if isinstance(cfg.get("deepseek"), dict) else {}
    gemini_cfg = cfg.get("gemini") if isinstance(cfg.get("gemini"), dict) else {}

    api_key = str(ds_cfg.get("api_key") or "").strip() or os.environ.get("DEEPSEEK_API_KEY", "").strip()
    gemini_key = str(gemini_cfg.get("api_key") or "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
    feishu_secret = str(cfg.get("feishu_secret") or "").strip()
    feishu_webhook = str(cfg.get("feishu_webhook_url") or "").strip()
    extra_secrets = tuple(s for s in (api_key, gemini_key, feishu_secret, feishu_webhook) if s)

    base_url = str(ds_cfg.get("base_url") or DEFAULT_BASE_URL).strip() or DEFAULT_BASE_URL
    cfg_model = (
        str(ds_cfg.get("agent_model") or "").strip()
        or str(ds_cfg.get("default_model") or "").strip()
        or DEFAULT_MODEL
    )
    model = (model_override or "").strip() or cfg_model
    return api_key, base_url, model, extra_secrets


def is_dangerous_command(command: str) -> tuple[bool, str]:
    """检查命令是否命中破坏性高危规则。"""
    text = (command or "").strip()
    if not text:
        return False, ""
    for pattern, reason in DANGEROUS_COMMAND_PATTERNS:
        if pattern.search(text):
            return True, reason
    return False, ""


def _resolve_path(raw_path: str, base_cwd: Path) -> Path:
    text = (raw_path or ".").strip() or "."
    candidate = Path(text).expanduser()
    if candidate.is_absolute():
        return candidate.resolve()
    return (base_cwd / candidate).resolve()


def _truncate_text(text: str, limit: int, label: str = "输出") -> str:
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    return f"{text[:limit]}\n... [已截断：省略 {omitted} 字符{label}]"


def _tool_read_file(args: dict[str, Any], base_cwd: Path, secrets: tuple[str, ...]) -> str:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return "错误：缺少必填参数 path。"
    path = _resolve_path(raw_path, base_cwd)
    if not path.exists():
        return f"错误：文件不存在：{path}"
    if not path.is_file():
        return f"错误：目标不是文件：{path}"
    try:
        start_line = max(1, int(args.get("start_line") or 1))
    except (TypeError, ValueError):
        start_line = 1
    try:
        end_line = max(start_line, int(args.get("end_line") or 200))
    except (TypeError, ValueError):
        end_line = max(start_line, 200)

    try:
        content = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        return f"错误：读取文件失败：{exc}"

    lines = content.splitlines()
    total_lines = len(lines)
    if total_lines == 0:
        return f"文件：{path}（共 0 行，空文件）"
    if start_line > total_lines:
        return f"文件：{path}（共 {total_lines} 行）；请求的 start_line={start_line} 超出范围。"
    actual_end = min(end_line, total_lines)
    selected = [f"{idx}: {lines[idx - 1]}" for idx in range(start_line, actual_end + 1)]
    header = f"文件：{path}（第 {start_line}-{actual_end} 行，共 {total_lines} 行）\n"
    body = redact_secrets("\n".join(selected), secrets)
    return _truncate_text(header + body, READ_FILE_MAX_CHARS, "文件内容")


def _tool_list_dir(args: dict[str, Any], base_cwd: Path) -> str:
    raw_path = str(args.get("path") or ".").strip() or "."
    try:
        max_entries = max(1, min(500, int(args.get("max_entries") or 100)))
    except (TypeError, ValueError):
        max_entries = 100
    target = _resolve_path(raw_path, base_cwd)
    if not target.exists():
        return f"错误：目录不存在：{target}"
    if not target.is_dir():
        return f"错误：目标不是目录：{target}"

    try:
        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError as exc:
        return f"错误：列出目录失败：{exc}"

    lines = [f"目录：{target}（共 {len(entries)} 项）"]
    for item in entries[:max_entries]:
        if item.is_dir():
            lines.append(f"[DIR]  {item.name}")
        else:
            try:
                size = item.stat().st_size
                lines.append(f"[FILE] {item.name} ({size} bytes)")
            except OSError:
                lines.append(f"[FILE] {item.name}")
    if len(entries) > max_entries:
        lines.append(f"... [其余 {len(entries) - max_entries} 项已省略]")
    return "\n".join(lines)


def _tool_search_text(args: dict[str, Any], base_cwd: Path, secrets: tuple[str, ...]) -> str:
    pattern_str = str(args.get("pattern") or "")
    if not pattern_str:
        return "错误：缺少必填参数 pattern。"
    raw_path = str(args.get("path") or ".").strip() or "."
    try:
        max_hits = max(1, min(200, int(args.get("max_hits") or 40)))
    except (TypeError, ValueError):
        max_hits = 40

    target = _resolve_path(raw_path, base_cwd)
    if not target.exists():
        return f"错误：路径不存在：{target}"

    try:
        compiled = re.compile(pattern_str, re.IGNORECASE)
    except re.error as exc:
        return f"错误：正则表达式无效：{exc}"

    hits: list[str] = []
    files_to_scan: list[Path] = []
    if target.is_file():
        files_to_scan.append(target)
    else:
        for root, dirs, files in os.walk(target):
            dirs[:] = [d for d in sorted(dirs) if d not in SEARCH_SKIP_DIRS]
            for name in sorted(files):
                files_to_scan.append(Path(root) / name)

    for fpath in files_to_scan:
        if len(hits) >= max_hits:
            break
        try:
            if fpath.stat().st_size > SEARCH_MAX_FILE_BYTES:
                continue
            text = fpath.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if "\x00" in text[:4096]:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            if compiled.search(line):
                snippet = redact_secrets(line.strip()[:240], secrets)
                hits.append(f"{fpath}:{lineno}: {snippet}")
                if len(hits) >= max_hits:
                    break

    if not hits:
        return f"未找到匹配内容：pattern={pattern_str!r}, path={target}"
    header = f"搜索结果（共显示 {len(hits)} 条匹配，上限 {max_hits}）：\n"
    return _truncate_text(header + "\n".join(hits), READ_FILE_MAX_CHARS, "搜索结果")


def _tool_write_file(args: dict[str, Any], base_cwd: Path, read_only: bool) -> str:
    if read_only:
        return "已拒绝：当前为只读模式（--read-only），禁止调用 write_file。"
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return "错误：缺少必填参数 path。"
    if "content" not in args:
        return "错误：缺少必填参数 content。"
    content = str(args.get("content") if args.get("content") is not None else "")
    append = bool(args.get("append", False))
    path = _resolve_path(raw_path, base_cwd)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with path.open(mode, encoding="utf-8", newline="") as fh:
            fh.write(content)
        action = "追加写入" if append else "写入"
        return f"成功：已{action} {len(content)} 字符到 {path}"
    except OSError as exc:
        return f"错误：写入文件失败：{exc}"


def _tool_edit_file(args: dict[str, Any], base_cwd: Path, read_only: bool) -> str:
    if read_only:
        return "已拒绝：当前为只读模式（--read-only），禁止调用 edit_file。"
    raw_path = str(args.get("path") or "").strip()
    target_text = str(args.get("target") if args.get("target") is not None else "")
    replacement = str(args.get("replacement") if args.get("replacement") is not None else "")
    if not raw_path:
        return "错误：缺少必填参数 path。"
    if not target_text:
        return "错误：缺少必填参数 target（不能为空）。"
    path = _resolve_path(raw_path, base_cwd)
    if not path.exists() or not path.is_file():
        return f"错误：文件不存在或不是文件：{path}"
    try:
        original = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return f"错误：读取文件失败：{exc}"

    count = original.count(target_text)
    if count == 0:
        return f"错误：未在 {path} 中找到精确匹配的 target 文本。"
    if count > 1:
        return f"错误：在 {path} 中找到 {count} 处匹配，请提供更多上下文以保证唯一替换。"

    updated = original.replace(target_text, replacement, 1)
    try:
        path.write_text(updated, encoding="utf-8", newline="")
    except OSError as exc:
        return f"错误：保存修改失败：{exc}"
    return f"成功：已在 {path} 中完成 1 处精确替换。"


def _tool_run_command(
    args: dict[str, Any],
    base_cwd: Path,
    read_only: bool,
    secrets: tuple[str, ...],
    remaining_timeout: float,
) -> str:
    if read_only:
        return "已拒绝：当前为只读模式（--read-only），禁止调用 run_command。"
    command = str(args.get("command") or "").strip()
    if not command:
        return "错误：缺少必填参数 command。"

    blocked, reason = is_dangerous_command(command)
    if blocked:
        return f"安全拦截：已拒绝执行高危命令。原因：{reason}"

    raw_cwd = str(args.get("cwd") or "").strip()
    cmd_cwd = _resolve_path(raw_cwd, base_cwd) if raw_cwd else base_cwd
    if not cmd_cwd.exists() or not cmd_cwd.is_dir():
        return f"错误：命令工作目录不存在或不是目录：{cmd_cwd}"

    try:
        req_timeout = max(1, min(180, int(args.get("timeout") or 60)))
    except (TypeError, ValueError):
        req_timeout = 60
    effective_timeout = max(1.0, min(float(req_timeout), max(1.0, remaining_timeout)))

    utf8_prefix = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "$OutputEncoding = [System.Text.Encoding]::UTF8; "
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", utf8_prefix + command],
            cwd=str(cmd_cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=effective_timeout,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired:
        return f"错误：命令执行超时（>{round(effective_timeout)}s）。"
    except OSError as exc:
        return f"错误：无法启动 PowerShell 执行命令：{exc}"

    parts = [f"exit_code={proc.returncode}"]
    if proc.stdout and proc.stdout.strip():
        parts.append("[STDOUT]\n" + proc.stdout.rstrip())
    if proc.stderr and proc.stderr.strip():
        parts.append("[STDERR]\n" + proc.stderr.rstrip())
    combined = redact_secrets("\n".join(parts), secrets)
    return _truncate_text(combined, COMMAND_OUTPUT_MAX_CHARS, "命令输出")


def execute_tool_call(
    name: str,
    raw_args: str | dict[str, Any],
    *,
    cwd: Path,
    read_only: bool,
    secrets: tuple[str, ...] = (),
    remaining_timeout: float = 60.0,
) -> str:
    """分派并执行单个工具调用，返回字符串结果。"""
    if isinstance(raw_args, dict):
        args = raw_args
    else:
        try:
            parsed = json.loads(raw_args or "{}")
            args = parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError as exc:
            return f"错误：工具参数不是合法 JSON：{exc}"

    if name == "read_file":
        return _tool_read_file(args, cwd, secrets)
    if name == "list_dir":
        return _tool_list_dir(args, cwd)
    if name == "search_text":
        return _tool_search_text(args, cwd, secrets)
    if name == "write_file":
        return _tool_write_file(args, cwd, read_only)
    if name == "edit_file":
        return _tool_edit_file(args, cwd, read_only)
    if name == "run_command":
        return _tool_run_command(args, cwd, read_only, secrets, remaining_timeout)
    return f"错误：未知工具名称：{name}"


def get_active_tools(read_only: bool) -> list[dict[str, Any]]:
    if not read_only:
        return TOOL_SCHEMAS
    return [t for t in TOOL_SCHEMAS if t.get("function", {}).get("name") in READ_ONLY_TOOL_NAMES]


def _is_retryable_http(status_code: int) -> bool:
    return status_code == 429 or (500 <= status_code <= 599)


def call_chat_completions(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    tool_choice: str | None,
    deadline: float,
    secrets: tuple[str, ...] = (),
    max_tokens: int = DEFAULT_MAX_TOKENS,
    temperature: float = DEFAULT_TEMPERATURE,
) -> dict[str, Any]:
    """调用 DeepSeek /chat/completions，并对 429/5xx/瞬时网络错误做最多 2 次退避重试（2s, 5s）。"""
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if not model.startswith("deepseek-reasoner"):
        payload["temperature"] = temperature
    if tools:
        payload["tools"] = tools
        if tool_choice:
            payload["tool_choice"] = tool_choice

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
    }

    max_attempts = 1 + len(RETRY_BACKOFF_SECS)
    last_error = ""
    for attempt in range(max_attempts):
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            raise TimeoutError("DeepSeek Agent 执行超时")
        req_timeout = max(5.0, min(90.0, remaining))
        req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")

        try:
            with urllib.request.urlopen(req, timeout=req_timeout) as resp:
                raw_resp = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw_resp)
            if not isinstance(data, dict):
                raise RuntimeError("DeepSeek API 返回非对象 JSON")
            return data
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            detail = redact_secrets(err_body.strip(), secrets)
            last_error = f"DeepSeek API HTTP {exc.code}（{exc.reason}）" + (f"：{detail}" if detail else "")
            if _is_retryable_http(int(exc.code or 0)) and attempt < len(RETRY_BACKOFF_SECS):
                wait_sec = RETRY_BACKOFF_SECS[attempt]
                if deadline - time.monotonic() > wait_sec + 2.0:
                    time.sleep(wait_sec)
                    continue
            raise RuntimeError(last_error) from None
        except urllib.error.URLError as exc:
            last_error = f"DeepSeek API 网络异常：{redact_secrets(str(exc.reason), secrets)}"
            if attempt < len(RETRY_BACKOFF_SECS):
                wait_sec = RETRY_BACKOFF_SECS[attempt]
                if deadline - time.monotonic() > wait_sec + 2.0:
                    time.sleep(wait_sec)
                    continue
            raise RuntimeError(last_error) from None
        except (TimeoutError, OSError) as exc:
            last_error = f"DeepSeek API 请求超时或连接失败：{redact_secrets(str(exc), secrets)}"
            if deadline - time.monotonic() <= 1.0:
                raise TimeoutError("DeepSeek Agent 执行超时") from None
            if attempt < len(RETRY_BACKOFF_SECS):
                wait_sec = RETRY_BACKOFF_SECS[attempt]
                if deadline - time.monotonic() > wait_sec + 2.0:
                    time.sleep(wait_sec)
                    continue
            raise RuntimeError(last_error) from None
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"DeepSeek API 返回非法 JSON：{exc}") from None

    raise RuntimeError(last_error or "DeepSeek API 调用失败")


def run_agent_loop(
    *,
    prompt: str,
    model: str,
    api_key: str,
    base_url: str,
    cwd: Path,
    timeout_sec: int,
    read_only: bool,
    max_steps: int,
    secrets: tuple[str, ...] = (),
    chat_fn: Callable[..., dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """运行多轮工具调用循环，返回 (最终文本, conversation_id)。"""
    deadline = time.monotonic() + float(timeout_sec)
    conv_id = f"ds-agent-{uuid.uuid4().hex[:12]}"
    sys_prompt = SYSTEM_INSTRUCTIONS + (READ_ONLY_APPENDIX if read_only else "")
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": prompt},
    ]
    tools = get_active_tools(read_only)
    caller = chat_fn or call_chat_completions

    total_steps = max(1, max_steps)
    for step in range(1, total_steps + 1):
        if time.monotonic() >= deadline:
            raise TimeoutError(f"DeepSeek Agent 执行超时（>{timeout_sec}s）")
        data = caller(
            base_url=base_url,
            api_key=api_key,
            model=model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            deadline=deadline,
            secrets=secrets,
        )
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise RuntimeError("DeepSeek API 响应缺少 choices 字段")
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(msg, dict):
            raise RuntimeError("DeepSeek API 响应缺少 message 字段")

        tool_calls = msg.get("tool_calls") or []
        content_raw = msg.get("content")
        content = "" if content_raw is None else str(content_raw).strip()

        if tool_calls and isinstance(tool_calls, list):
            assistant_entry: dict[str, Any] = {
                "role": "assistant",
                "content": msg.get("content") if msg.get("content") is not None else "",
                "tool_calls": tool_calls,
            }
            if msg.get("reasoning_content") is not None:
                assistant_entry["reasoning_content"] = msg.get("reasoning_content")
            messages.append(assistant_entry)

            for tc in tool_calls:
                tc_id = str(tc.get("id") or f"call_{uuid.uuid4().hex[:8]}") if isinstance(tc, dict) else ""
                fn = tc.get("function") if isinstance(tc, dict) and isinstance(tc.get("function"), dict) else {}
                fn_name = str(fn.get("name") or "")
                fn_args = fn.get("arguments") or "{}"
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"DeepSeek Agent 执行超时（>{timeout_sec}s）")
                result_text = execute_tool_call(
                    fn_name,
                    fn_args,
                    cwd=cwd,
                    read_only=read_only,
                    secrets=secrets,
                    remaining_timeout=remaining,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "content": result_text,
                    }
                )
            if step == total_steps - 2 and messages and messages[-1].get("role") == "tool":
                messages[-1]["content"] = (
                    str(messages[-1].get("content") or "")
                    + "\n[提示：剩余工具调用步数仅剩 2 步，请尽快汇总已查到的事实并输出最终答复。]"
                )
            continue

        if content:
            return redact_secrets(content, secrets), conv_id

        # 模型未返回工具调用也未返回正文时，要求做一次简洁收尾
        remaining = deadline - time.monotonic()
        if remaining > 3.0:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "你刚才没有输出最终回复文本。请不要再调用新工具，直接用简洁中文汇总："
                        "1. 执行结果（成功 / 受阻） 2. 做了什么 3. 文件/产物路径 4. 验证结果。"
                    ),
                }
            )
            follow = caller(
                base_url=base_url,
                api_key=api_key,
                model=model,
                messages=messages,
                tools=None,
                tool_choice=None,
                deadline=deadline,
                secrets=secrets,
            )
            f_choices = follow.get("choices") or []
            if isinstance(f_choices, list) and f_choices and isinstance(f_choices[0], dict):
                f_msg = f_choices[0].get("message") or {}
                f_text = str(f_msg.get("content") or "").strip()
                if f_text:
                    return redact_secrets(f_text, secrets), conv_id
        return "", conv_id

    # 用满 max_steps 仍未给出最终答复时，触发一次无 tools 的优雅收尾补全
    messages.append(
        {
            "role": "user",
            "content": (
                "已达到工具调用步数上限。请停止继续调用工具，直接基于前面已读取到的真实文件内容和命令输出，"
                "用简洁严谨的中文汇总你查到的结果；如有未查完的部分如实注明。"
            ),
        }
    )
    try:
        wrap_resp = caller(
            base_url=base_url,
            api_key=api_key,
            model=model,
            messages=messages,
            tools=None,
            tool_choice=None,
            deadline=deadline,
            secrets=secrets,
        )
    except TimeoutError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"DeepSeek Agent 达到最大工具调用步数上限（--max-steps={max_steps}），且收尾汇总失败：{exc}"
        ) from None

    w_choices = wrap_resp.get("choices") if isinstance(wrap_resp, dict) else None
    if isinstance(w_choices, list) and w_choices and isinstance(w_choices[0], dict):
        w_msg = w_choices[0].get("message") or {}
        if isinstance(w_msg, dict):
            w_text = str(w_msg.get("content") or "").strip()
            if w_text:
                return redact_secrets(w_text, secrets), conv_id

    raise RuntimeError(
        f"DeepSeek Agent 达到最大工具调用步数上限（--max-steps={max_steps}），且收尾汇总为空"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="基于纯标准库的 DeepSeek 多轮本机工具调用执行器。"
    )
    parser.add_argument("--prompt", default="", help="任务提示词（除 --selftest 外必填）")
    parser.add_argument(
        "--cwd",
        default="",
        help=f"工作目录（默认：{paths_util.COMPANY_HOME}）",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SEC,
        help=f"总超时秒数（默认：{DEFAULT_TIMEOUT_SEC}）",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="只读模式：仅开放只读检查工具，禁用写文件与命令执行",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="向标准输出打印结构化 JSON 结果",
    )
    parser.add_argument(
        "--model",
        default="",
        help="覆盖模型名（默认读取 deepseek.agent_model 或 deepseek.default_model 或 deepseek-chat）",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=DEFAULT_MAX_STEPS,
        help=f"最大多轮工具调用步数（默认：{DEFAULT_MAX_STEPS}）",
    )
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="运行离线自测（安全拦截、只读限制、文件工具、脱敏、mock 工具循环）",
    )
    return parser


def emit_result(
    *,
    as_json: bool,
    ok: bool,
    model: str,
    read_only: bool,
    cwd: Path,
    elapsed_ms: int,
    content: str = "",
    error: str = "",
    conversation_id: str = "",
    secrets: tuple[str, ...] = (),
) -> None:
    safe_content = redact_secrets(content, secrets).strip()
    safe_error = redact_secrets(error, secrets).strip()
    if as_json:
        payload: dict[str, Any] = {
            "ok": ok,
            "model": model,
            "read_only": read_only,
            "cwd": str(cwd),
            "conversation_id": conversation_id,
            "elapsed_ms": elapsed_ms,
            "content": safe_content,
            "error": safe_error,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if ok:
            print(safe_content)
        else:
            print(f"[ERROR] {safe_error}", file=sys.stderr)


def run_selftest() -> int:
    """离线自测：验证安全拦截、只读限制、文件工具、脱敏及 mock 多轮工具循环。"""
    checks: list[tuple[str, bool, str]] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        checks.append((name, bool(cond), detail))

    # 1. 破坏性命令拦截
    dangerous_samples = [
        "rm -rf /",
        "rm -rf /*",
        "Remove-Item -Recurse -Force C:\\",
        "Format-Volume -DriveLetter C",
        "Clear-Disk -Number 0",
        "git push --force origin main",
        "git push -f",
        "del /s /q C:\\",
    ]
    for cmd in dangerous_samples:
        blocked, reason = is_dangerous_command(cmd)
        check(f"danger_block:{cmd}", blocked, reason or "未拦截")

    safe_samples = [
        "Get-ChildItem -Name",
        "py -m py_compile test.py",
        "git status",
    ]
    for cmd in safe_samples:
        blocked, reason = is_dangerous_command(cmd)
        check(f"safe_allow:{cmd}", not blocked, reason)

    # 2. 脱敏验证
    sample_secrets = ("ds_test_secret_123456", "gm_test_secret_abcdef")
    raw_text = (
        "api_key=ds_test_secret_123456 "
        "sk-1234567890abcdef1234 "
        "AIzaSyTestKey1234567890123456 "
        "Authorization: Bearer tok_abcdef123456 "
        "user=ou_0123456789abcdef0123 "
        "webhook=https://open.feishu.cn/open-apis/bot/v2/hook/abc-123-xyz "
        "raw=gm_test_secret_abcdef token=my_secret_tok"
    )
    redacted = redact_secrets(raw_text, sample_secrets)
    for leaked in (
        "ds_test_secret_123456",
        "gm_test_secret_abcdef",
        "sk-1234567890abcdef1234",
        "AIzaSyTestKey1234567890123456",
        "tok_abcdef123456",
        "ou_0123456789abcdef0123",
        "abc-123-xyz",
        "my_secret_tok",
    ):
        check(f"redact:{leaked}", leaked not in redacted, redacted)

    # 3. 临时目录读写、只读限制与 mock 工具循环
    with tempfile.TemporaryDirectory(prefix="ds_agent_selftest_") as tmpdir:
        tmp = Path(tmpdir)
        ro_write = execute_tool_call("write_file", {"path": "a.txt", "content": "x"}, cwd=tmp, read_only=True)
        ro_edit = execute_tool_call("edit_file", {"path": "a.txt", "target": "x", "replacement": "y"}, cwd=tmp, read_only=True)
        ro_cmd = execute_tool_call("run_command", {"command": "echo hi"}, cwd=tmp, read_only=True)
        check("read_only:write_file", "已拒绝" in ro_write, ro_write)
        check("read_only:edit_file", "已拒绝" in ro_edit, ro_edit)
        check("read_only:run_command", "已拒绝" in ro_cmd, ro_cmd)
        check("read_only:active_tools", {t["function"]["name"] for t in get_active_tools(True)} == READ_ONLY_TOOL_NAMES)

        w_res = execute_tool_call("write_file", {"path": "sub/demo.txt", "content": "line1\nline2\n"}, cwd=tmp, read_only=False)
        check("write_file", "成功" in w_res, w_res)
        a_res = execute_tool_call("write_file", {"path": "sub/demo.txt", "content": "line3\n", "append": True}, cwd=tmp, read_only=False)
        check("write_file:append", "追加写入" in a_res, a_res)
        e_res = execute_tool_call("edit_file", {"path": "sub/demo.txt", "target": "line2", "replacement": "LINE_TWO"}, cwd=tmp, read_only=False)
        check("edit_file", "成功" in e_res, e_res)
        r_res = execute_tool_call("read_file", {"path": "sub/demo.txt", "start_line": 1, "end_line": 10}, cwd=tmp, read_only=True)
        check("read_file", "2: LINE_TWO" in r_res and "3: line3" in r_res, r_res)
        l_res = execute_tool_call("list_dir", {"path": "."}, cwd=tmp, read_only=True)
        check("list_dir", "[DIR]  sub" in l_res, l_res)
        s_res = execute_tool_call("search_text", {"path": ".", "pattern": "LINE_TWO"}, cwd=tmp, read_only=True)
        check("search_text", "LINE_TWO" in s_res, s_res)

        # 截断测试
        long_file = tmp / "long.txt"
        long_file.write_text("A" * 15000, encoding="utf-8")
        long_res = execute_tool_call("read_file", {"path": "long.txt", "start_line": 1, "end_line": 10}, cwd=tmp, read_only=True)
        check("read_file:truncate", len(long_res) <= READ_FILE_MAX_CHARS + 80 and "已截断" in long_res, f"len={len(long_res)}")

        # 4. mock 多轮工具调用循环
        observed_tool_msg: list[dict[str, Any]] = []
        step_counter = {"n": 0}

        def mock_chat(**kwargs: Any) -> dict[str, Any]:
            step_counter["n"] += 1
            msgs = kwargs.get("messages") or []
            if step_counter["n"] == 1:
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_mock_1",
                                        "type": "function",
                                        "function": {
                                            "name": "read_file",
                                            "arguments": json.dumps({"path": "sub/demo.txt", "start_line": 1, "end_line": 5}),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            for m in msgs:
                if m.get("role") == "tool":
                    observed_tool_msg.append(m)
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "模拟循环完成：已读取 LINE_TWO",
                        }
                    }
                ]
            }

        final_text, conv_id = run_agent_loop(
            prompt="读取 sub/demo.txt",
            model="deepseek-chat",
            api_key="mock_key",
            base_url=DEFAULT_BASE_URL,
            cwd=tmp,
            timeout_sec=30,
            read_only=True,
            max_steps=5,
            secrets=("mock_key",),
            chat_fn=mock_chat,
        )
        check("mock_loop:steps", step_counter["n"] == 2, f"steps={step_counter['n']}")
        check("mock_loop:tool_msg", bool(observed_tool_msg) and observed_tool_msg[0].get("tool_call_id") == "call_mock_1" and "LINE_TWO" in str(observed_tool_msg[0].get("content")), str(observed_tool_msg))
        check("mock_loop:reply", "LINE_TWO" in final_text and conv_id.startswith("ds-agent-"), final_text)

        # 5. mock 达到 max_steps 优雅收尾测试（含剩余 2 步提醒）
        wrap_calls: list[dict[str, Any]] = []
        hint_seen = {"ok": False}

        def mock_wrap_chat(**kwargs: Any) -> dict[str, Any]:
            call_idx = len(wrap_calls) + 1
            msgs = kwargs.get("messages") or []
            wrap_calls.append(
                {
                    "idx": call_idx,
                    "tools": kwargs.get("tools"),
                    "tool_choice": kwargs.get("tool_choice"),
                    "last_msg": dict(msgs[-1]) if msgs else {},
                }
            )
            if call_idx == 3 and msgs and msgs[-1].get("role") == "tool":
                if "剩余工具调用步数仅剩 2 步" in str(msgs[-1].get("content") or ""):
                    hint_seen["ok"] = True
            if call_idx <= 4:
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": f"call_wrap_{call_idx}",
                                        "type": "function",
                                        "function": {
                                            "name": "list_dir",
                                            "arguments": json.dumps({"path": "."}),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "优雅收尾完成：已查到 sub 目录与 long.txt",
                        }
                    }
                ]
            }

        wrap_text, wrap_conv_id = run_agent_loop(
            prompt="持续列目录直到触及步数上限",
            model="deepseek-chat",
            api_key="mock_key",
            base_url=DEFAULT_BASE_URL,
            cwd=tmp,
            timeout_sec=30,
            read_only=True,
            max_steps=4,
            secrets=("mock_key",),
            chat_fn=mock_wrap_chat,
        )
        check("mock_wrap:calls", len(wrap_calls) == 5, f"calls={len(wrap_calls)}")
        check("mock_wrap:hint_2steps", hint_seen["ok"], str(wrap_calls[2]["last_msg"] if len(wrap_calls) >= 3 else ""))
        check("mock_wrap:no_tools", wrap_calls[-1]["tools"] is None and wrap_calls[-1]["tool_choice"] is None, str(wrap_calls[-1]))
        check("mock_wrap:user_prompt", wrap_calls[-1]["last_msg"].get("role") == "user" and "已达到工具调用步数上限" in str(wrap_calls[-1]["last_msg"].get("content")), str(wrap_calls[-1]["last_msg"]))
        check("mock_wrap:reply", "优雅收尾完成" in wrap_text and wrap_conv_id.startswith("ds-agent-"), wrap_text)

    failed = [c for c in checks if not c[1]]
    for name, ok, detail in checks:
        status = "PASS" if ok else "FAIL"
        suffix = f" ({detail})" if (not ok and detail) else ""
        print(f"[{status}] {name}{suffix}")
    print(f"\n自测汇总：{len(checks) - len(failed)}/{len(checks)} 通过")
    return 0 if not failed else 1


def main() -> int:
    configure_stdio()
    args = build_parser().parse_args()

    if args.selftest:
        return run_selftest()

    prompt = (args.prompt or "").strip()
    timeout_sec = max(5, int(args.timeout or DEFAULT_TIMEOUT_SEC))
    max_steps = max(1, int(args.max_steps or DEFAULT_MAX_STEPS))
    raw_cwd = (args.cwd or "").strip()
    cwd = Path(raw_cwd).expanduser().resolve() if raw_cwd else paths_util.COMPANY_HOME.resolve()

    if not prompt:
        emit_result(
            as_json=args.json,
            ok=False,
            model="",
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=0,
            error="prompt 不能为空（离线自测请传 --selftest）",
        )
        return 2

    if not cwd.exists() or not cwd.is_dir():
        emit_result(
            as_json=args.json,
            ok=False,
            model="",
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=0,
            error=f"工作目录不存在或不是目录：{cwd}",
        )
        return 2

    cfg = paths_util.load_config()
    api_key, base_url, model, extra_secrets = resolve_settings(cfg, args.model)
    if not api_key:
        emit_result(
            as_json=args.json,
            ok=False,
            model=model,
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=0,
            error="未配置 deepseek.api_key（company_config.local.json 或 DEEPSEEK_API_KEY）",
            secrets=extra_secrets,
        )
        return 1

    started = time.perf_counter()
    try:
        content, conv_id = run_agent_loop(
            prompt=prompt,
            model=model,
            api_key=api_key,
            base_url=base_url,
            cwd=cwd,
            timeout_sec=timeout_sec,
            read_only=args.read_only,
            max_steps=max_steps,
            secrets=extra_secrets,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        if not content:
            emit_result(
                as_json=args.json,
                ok=False,
                model=model,
                read_only=args.read_only,
                cwd=cwd,
                elapsed_ms=elapsed_ms,
                conversation_id=conv_id,
                error="DeepSeek Agent 返回空内容",
                secrets=extra_secrets,
            )
            return 1
        emit_result(
            as_json=args.json,
            ok=True,
            model=model,
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=elapsed_ms,
            content=content,
            conversation_id=conv_id,
            secrets=extra_secrets,
        )
        return 0
    except TimeoutError:
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        emit_result(
            as_json=args.json,
            ok=False,
            model=model,
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=elapsed_ms,
            error=f"DeepSeek Agent 执行超时（>{timeout_sec}s）",
            secrets=extra_secrets,
        )
        return 124
    except Exception as exc:  # noqa: BLE001
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        emit_result(
            as_json=args.json,
            ok=False,
            model=model,
            read_only=args.read_only,
            cwd=cwd,
            elapsed_ms=elapsed_ms,
            error=_format_user_error(f"DeepSeek Agent 执行异常：{exc}", extra_secrets),
            secrets=extra_secrets,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
