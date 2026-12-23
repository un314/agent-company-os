#!/usr/bin/env python3
"""feishu_bridge.py — 手机飞书 <-> 本机智能体公司 双向桥（v0.4）

实现方式（方案 A，零新增密钥）：
  - 复用本机已授权的 lark-cli 机器人身份（长连接 WebSocket 事件总线），
    消费 ``im.message.receive_v1`` 实时接收白名单用户发来的私聊/群聊文本；
  - 按四条路由分流：
      1) ``任务：...`` 或自然语言工程任务指令 -> start_antigravity_task.ps1 任务分派
      2) 含 量化/行情/日报                   -> 个人量化系统 cli.py report --sector cn_etf
      3) 含 体检/检测一下/检查状态             -> company_doctor.ps1
      4) 其它                                -> deepseek_worker.py 轻问答
  - 所有已授权对话追加写入 ``_同步/feishu_chat_inbox.jsonl``，供本机 Antigravity 共享上下文；
  - 处理结果通过机器人回发到原会话，完成双向对话。

安全：
  - 只接受 ``allowed_feishu_open_ids`` 白名单内的发件人；
  - 日志不记录任何 webhook / secret / api_key，也不打印白名单内容；
  - 纯标准库，无第三方依赖。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import paths_util

TOOL_DIR = Path(__file__).resolve().parent
COMPANY_HOME = paths_util.COMPANY_HOME
CONFIG_PATH = paths_util.LOCAL_CONFIG_PATH
LOG_DIR = COMPANY_HOME / "08_机房" / "日志"
LOG_PATH = LOG_DIR / "feishu_bridge.log"
STATE_DIR = COMPANY_HOME / "_同步"
SEEN_PATH = STATE_DIR / "feishu_bridge_seen.json"
PID_PATH = STATE_DIR / "feishu_bridge.pid"
HEARTBEAT_PATH = STATE_DIR / "feishu_bridge_heartbeat.json"
CHAT_INBOX_PATH = STATE_DIR / "feishu_chat_inbox.jsonl"
GEMINI_USAGE_PATH = STATE_DIR / "gemini_daily_usage.json"

PING_COMMANDS = {"ping", "/ping", "自测", "桥接自测"}
DOCTOR_KEYWORDS = ("体检", "检测一下", "系统体检", "检查状态")
QUANT_KEYWORDS = ("量化", "行情", "日报")
TASK_ESCALATION_KEYWORDS = (
    "转交主控",
    "派给主控",
    "交给主控",
    "帮我改",
    "修改代码",
    "推到github",
    "推上github",
    "推到 github",
    "推上 github",
    "帮我写",
    "操作电脑",
    "部署",
    "拉起服务",
    "立项",
    "建目录",
    "建文件夹",
    "新建文件夹",
    "商业计划书",
    "落盘",
    "工作区文件",
    "反重力",
    "派给",
    "交给",
    "blender",
)

# 自然语言任务意图识别（无需手动添加「任务：」前缀即可自动转交主控调度器执行）
_NATURAL_TASK_INTENT_RE = re.compile(
    r"(?:"
    r"(?:给你|发你|安排|下达|派个|发个)\s*(?:一个)?\s*任务"
    r"|(?:继续|直接|立刻|马上|现在|抓紧|照这个|按这个|按你说的).{0,10}(?:推进|执行|做完|完成|处理|落地|修复|升级|整理|清理|解决|跑完|走完)"
    r"|(?:帮我|给我|替我|请|麻烦).{0,12}(?:修复|排查|升级|安装|卸载|清理|整理|删除|新建|创建|修改|改一下|写一个|运行|执行|查一下|检查|部署|重启|同步|解决|推进|做完|搞定|处理)"
    r"|把(?:整个|这个|上面|这些|所有).{0,14}(?:推进|走完|做完|完成|清理|整理|修复|解决|升级|搞定|删掉|扔掉)"
    r")",
    re.I,
)

HAND_EXCHANGE_SUBDIRS = {
    "dsh": "DSH-运营",
    "trae": "Trae-工程",
    "workbuddy": "WorkBuddy-办公",
    "scripts": "Scripts-脚本",
}

EVENT_KEY = "im.message.receive_v1"
SYSTEM_PROMPT = (
    "你是本地智能体系统（Antigravity / 飞书消息桥）的纯文本问答与路由说明模块。回答必须简洁、准确、基于事实，使用简体中文；"
    "不要输出任何密钥、令牌或内部配置；涉及高风险操作先给出风险提示与确认建议。\n"
    "【语言与行为规范】\n"
    "1. 严禁使用比喻、类比、拟人、文学化、游戏化及任何非正式称呼，一律使用严格、平实、标准的计算机工程、科学与学术语言。\n"
    "2. 严禁要求用户使用固定前缀或特定格式（如要求增加 `任务:` / `交给dsh:` / `立项:` 前缀重发），用户直接发送自然语言即可。\n"
    "3. 当前纯文本对话分支仅用于回答概念性问答与系统说明，严禁虚构已修改文件、已分派任务或已执行本机命令。"
)

INTENT_CLASSIFIER_PROMPT = (
    "你是飞书消息语义意图路由器。请结合最近对话上下文，判断用户最新一条自然语言消息属于「需要调用工具执行的任务(task)」还是「纯文本问答(chat)」，"
    "并识别用户是否明确指定了特定执行器。\n"
    "严格只输出一行合法 JSON，不要 markdown 代码块，不要任何多余解释：\n"
    '{"route":"task"|"chat","hand":"antigravity_brain"|"dsh"|"trae"|"workbuddy"|"scripts","reason":"10字以内理由"}\n'
    "【判定规则】\n"
    "1. 只要消息需要查看/检查/分析本机电脑、仓库、文件夹、代码、日志、进程、GitHub 状态，或需要修改/清理/整理/安装/运行/部署/推进前文任务/调用本地算力或执行器（即使使用疑问句询问“我们仓库里有没有冗余文件？”“请检查当前系统状态”），一律判为 route=\"task\"。\n"
    "2. 仅当消息属于简单问候、确认系统机制/模型标识（例如“当前使用哪个模型？”“是否会转交主控调度器？”）、或完全无需读取本机任何真实文件/状态的纯概念性问答时，才判为 route=\"chat\"。\n"
    "3. hand 字段：若用户明确提到 DSH/运营台 -> \"dsh\"；提到 Trae/字节 -> \"trae\"；提到 WorkBuddy/腾讯/企微 -> \"workbuddy\"；提到脚本 -> \"scripts\"；其余默认 \"antigravity_brain\"。"
)
QUANT_DIR = Path(r"D:\工作区文件\个人量化趋势研究系统")
DEFAULT_RELATIONSHIP_MEMORY_DIR = Path(r"D:\工作区文件\5-情感记忆与关系状态系统")
MEMORY_AGENT_ID = "hakimi"
MEMORY_USER_ID = "boss"
MEMORY_PROJECT = "global"
RECENT_CHAT_TURNS = 6
MAX_REPLY_CHARS = 3500
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
GEMINI_PRO_KEYWORDS = (
    "规划",
    "方案",
    "商业计划",
    "架构",
    "分析",
    "策略",
    "复盘",
    "取舍",
    "定位",
    "对比",
    "评估",
)
DEFAULT_GEMINI_CONFIG: dict[str, Any] = {
    "enabled": True,
    "api_key": "",
    "flash_model": "gemini-2.5-flash",
    "pro_model": "gemini-2.5-pro",
    "daily_call_limit": 200,
    "use_clash_proxy": True,
    "timeout_sec": 35,
}
_gemini_usage_lock = threading.Lock()
_ledger_lock = threading.Lock()
SDK_WORKER_TIMEOUT_SEC = 180
_HIGH_RISK_TASK_RE = re.compile(
    r"(?:rm\s+-rf|Remove-Item\b.*-Recurse|format\s+[a-z]:|格式化(?:磁盘|硬盘|C盘|D盘)|"
    r"del\s+/[sqf]|rd\s+/s|git\s+push\s+(?:--force|-f)|推送密钥|泄露密钥|"
    r"转账|付款|支付|真实下单|真实买入|删库|清空目录)",
    re.I,
)

_MEMORY_MCP_BRIDGE_JS = """
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
const root = payload.memoryDir;
const { Store, loadConfig } = await import(pathToFileURL(path.join(root, 'src', 'index.js')).href);
const { createMcpHandler } = await import(pathToFileURL(path.join(root, 'src', 'mcp', 'server.js')).href);

const cfg = loadConfig();
if (payload.dbPath) {
  cfg.storage.dbPath = path.resolve(payload.dbPath);
}
const store = new Store(cfg.storage.dbPath);
try {
  const handle = createMcpHandler({ store, cfg });
  const resp = await handle({
    jsonrpc: '2.0',
    id: 1,
    method: 'tools/call',
    params: { name: payload.tool, arguments: payload.args || {} },
  });
  process.stdout.write(JSON.stringify(resp?.result ?? {}));
} finally {
  store.close();
}
""".strip()

_stop = threading.Event()
_child_lock = threading.Lock()
_child: subprocess.Popen[str] | None = None


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def log(message: str) -> None:
    line = f"{now_text()} {sanitize(message)}"
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except Exception:
            pass


def sanitize(text: str) -> str:
    """脱敏：open_id、常见密钥形态一律不明文外发/落盘。"""
    text = re.sub(r"ou_[0-9a-fA-F]{16,}", "ou_***", text)
    text = re.sub(r"(?i)(app_secret|secret|webhook|api_key|x-goog-api-key|token)\s*[=:]\s*\S+", r"\1=***", text)
    text = re.sub(r"(?i)api key:\s*\S+", "api key: ***", text)
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{16,}", "sk-***", text)
    text = re.sub(r"\bAIza[0-9A-Za-z_-]{20,}", "AIza***", text)
    return text


def truncate(text: str, limit: int = MAX_REPLY_CHARS) -> str:
    text = sanitize(text).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 20] + "\n…（内容过长已截断）"


def load_config() -> dict[str, Any]:
    return paths_util.load_config(CONFIG_PATH)


def allowed_open_ids(cfg: dict[str, Any]) -> set[str]:
    raw = cfg.get("allowed_feishu_open_ids") or []
    if isinstance(raw, str):
        raw = [raw]
    return {str(item).strip() for item in raw if str(item).strip()}


def resolve_lark_cli() -> str:
    env = os.environ.get("LARK_CLI", "").strip()
    if env and Path(env).exists():
        return env
    found = shutil.which("lark-cli")
    if found:
        return found
    candidates: list[Path] = []
    for root in (Path.home() / ".trae-cn" / "plugins", Path.home() / ".trae" / "plugins"):
        if root.exists():
            candidates.extend(root.glob("*/lark/*/bin/lark-cli.exe"))
    if candidates:
        return str(sorted(candidates)[-1])
    return "lark-cli"


def resolve_py() -> str:
    return shutil.which("py") or shutil.which("python") or "python"


def resolve_powershell() -> str:
    return shutil.which("powershell") or "powershell"


def resolve_node() -> str | None:
    env = os.environ.get("NODE_EXE", "").strip()
    if env and Path(env).exists():
        return env
    found = shutil.which("node")
    if found:
        return found
    candidates = [
        Path.home() / "AppData" / "Local" / "Programs" / "nodejs" / "node.exe",
        Path(r"C:\Program Files\nodejs\node.exe"),
        Path(r"C:\Program Files (x86)\nodejs\node.exe"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def run_cmd(
    args: list[str],
    timeout: int,
    cwd: Path | None = None,
    *,
    input_text: str | None = None,
) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", f"命令超时（>{timeout}s）"
    except Exception as exc:  # noqa: BLE001 - 守护进程需捕获异常并记录
        return 127, "", str(exc)


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_pid() -> int:
    try:
        return int(PID_PATH.read_text(encoding="utf-8").strip() or "0")
    except (OSError, ValueError):
        return 0


def write_json(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# 去重与心跳
# --------------------------------------------------------------------------- #
def load_seen() -> list[str]:
    try:
        data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
        items = data.get("message_ids") if isinstance(data, dict) else data
        return [str(x) for x in (items or [])][-500:]
    except (OSError, json.JSONDecodeError):
        return []


def save_seen(seen: list[str]) -> None:
    write_json(SEEN_PATH, {"updated_at": now_text(), "message_ids": seen[-500:]})


def append_chat_inbox(sync_dir: Path | str, record: dict[str, Any]) -> Path:
    """追加写入一条已脱敏的飞书结构化对话记录（UTF-8 JSONL）。"""
    target = Path(sync_dir) / "feishu_chat_inbox.jsonl"
    payload = {
        "ts": sanitize(str(record.get("ts") or now_text())),
        "message_id": sanitize(str(record.get("message_id") or "")),
        "chat_id": sanitize(str(record.get("chat_id") or "")),
        "route": sanitize(str(record.get("route") or "")),
        "user_text": sanitize(str(record.get("user_text") or "")),
        "reply_text": sanitize(str(record.get("reply_text") or "")),
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except OSError as exc:
        log(f"[WARN] 写入对话收件箱失败：{exc}")
    return target


# --------------------------------------------------------------------------- #
# 情感记忆与关系状态联动（relationship-memory）
# --------------------------------------------------------------------------- #
def resolve_memory_paths(config: dict[str, Any] | None = None) -> tuple[Path | None, Path | None]:
    """解析 relationship-memory 目录与 SQLite 库路径；不存在则返回 (None, None)。"""
    cfg = config if isinstance(config, dict) else {}
    raw_dir = os.environ.get("RELATIONSHIP_MEMORY_DIR", "").strip() or str(
        cfg.get("relationship_memory_dir") or ""
    ).strip()

    memory_dir: Path | None = None
    if raw_dir:
        cand = Path(raw_dir).expanduser()
        resolved = cand.resolve() if cand.is_absolute() else paths_util.resolve_company_path(raw_dir)
        if resolved.is_dir() and (resolved / "src" / "mcp" / "server.js").exists():
            memory_dir = resolved
    elif DEFAULT_RELATIONSHIP_MEMORY_DIR.is_dir() and (
        DEFAULT_RELATIONSHIP_MEMORY_DIR / "src" / "mcp" / "server.js"
    ).exists():
        memory_dir = DEFAULT_RELATIONSHIP_MEMORY_DIR

    if memory_dir is None:
        return None, None

    raw_db = os.environ.get("RELATIONSHIP_MEMORY_DB", "").strip() or str(
        cfg.get("relationship_memory_db") or ""
    ).strip()
    if raw_db:
        db_cand = Path(raw_db).expanduser()
        if db_cand.is_absolute():
            memory_db = db_cand
        elif (memory_dir / db_cand).exists():
            memory_db = (memory_dir / db_cand).resolve()
        else:
            memory_db = paths_util.resolve_company_path(raw_db)
    else:
        memory_db = memory_dir / "data" / "relationship-memory.db"

    return memory_dir, memory_db


def _invoke_memory_tool(
    memory_dir: Path,
    memory_db: Path,
    tool_name: str,
    arguments: dict[str, Any],
    timeout: int,
) -> tuple[bool, str]:
    node_exe = resolve_node()
    if not node_exe:
        return False, "node 可执行文件未找到"

    payload = json.dumps(
        {
            "memoryDir": str(memory_dir),
            "dbPath": str(memory_db),
            "tool": tool_name,
            "args": arguments,
        },
        ensure_ascii=False,
    )
    code, out, err = run_cmd(
        [node_exe, "--input-type=module", "-e", _MEMORY_MCP_BRIDGE_JS],
        timeout=timeout,
        cwd=memory_dir,
        input_text=payload,
    )
    if code != 0:
        detail = (err or out).strip()[:240]
        return False, f"exit={code} {detail}"

    try:
        result = json.loads(out)
    except json.JSONDecodeError as exc:
        return False, f"JSON 解析失败: {exc}"

    content = result.get("content") or []
    text = "\n".join(
        str(item.get("text") or "")
        for item in content
        if isinstance(item, dict) and item.get("text")
    ).strip()
    if result.get("isError"):
        return False, text[:240] or "tool returned isError"
    return True, text


def _read_recent_chat_turns(inbox_path: Path, limit: int = RECENT_CHAT_TURNS) -> str:
    if limit <= 0 or not inbox_path.exists():
        return ""
    try:
        size = inbox_path.stat().st_size
        with inbox_path.open("rb") as fh:
            if size > 262_144:
                fh.seek(-262_144, os.SEEK_END)
                raw_bytes = fh.read()
                nl = raw_bytes.find(b"\n")
                if nl >= 0:
                    raw_bytes = raw_bytes[nl + 1 :]
            else:
                raw_bytes = fh.read()
        lines = raw_bytes.decode("utf-8", errors="replace").splitlines()
    except OSError:
        return ""

    turns: list[dict[str, str]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        if str(item.get("route") or "") == "ping":
            continue
        user_text = sanitize(str(item.get("user_text") or "")).replace("\n", " ").strip()
        reply_text = sanitize(str(item.get("reply_text") or "")).replace("\n", " ").strip()
        if not user_text and not reply_text:
            continue
        if len(user_text) > 180:
            user_text = user_text[:179] + "…"
        if len(reply_text) > 240:
            reply_text = reply_text[:239] + "…"
        turns.append(
            {
                "ts": sanitize(str(item.get("ts") or "")).strip(),
                "user": user_text,
                "reply": reply_text,
            }
        )

    recent = turns[-limit:]
    if not recent:
        return ""
    formatted = [f"【近期飞书对话（最近 {len(recent)} 轮）】"]
    for t in recent:
        prefix = f"[{t['ts']}] " if t["ts"] else ""
        formatted.append(f"- {prefix}用户：{t['user']}｜系统：{t['reply']}")
    return "\n".join(formatted)


def _normalize_recall_query(query: str) -> str:
    cleaned = sanitize(query or "").strip()
    if not cleaned:
        return ""
    tokens = [part.strip() for part in re.split(r"[，。！？、；：“”‘’（）()\[\]{}\s]+", cleaned) if part.strip()]
    if not tokens:
        return cleaned[:80]
    joined = " ".join(tokens)
    return joined[:120]


def recall_work_memories(
    config: dict[str, Any] | None = None,
    query: str = "",
    *,
    limit: int = 3,
    timeout: int = 6,
) -> str:
    """只读召回与当前消息相关的跨项目工作记忆；不可用或无匹配时降级为空字符串。"""
    norm_query = _normalize_recall_query(query)
    if not norm_query:
        return ""
    try:
        memory_dir, memory_db = resolve_memory_paths(config)
        if memory_dir is None or memory_db is None or not memory_db.exists():
            return ""
        ok, text = _invoke_memory_tool(
            memory_dir,
            memory_db,
            "memory_recall",
            {
                "query": norm_query,
                "agentId": MEMORY_AGENT_ID,
                "userId": MEMORY_USER_ID,
                "limit": max(1, int(limit)),
            },
            timeout=timeout,
        )
        if not ok:
            log(f"[WARN] 召回 relationship-memory 工作记忆失败：{text}")
            return ""
        cleaned = (text or "").strip()
        if not cleaned or cleaned == "No matching work memories found.":
            return ""
        return cleaned
    except Exception as exc:  # noqa: BLE001
        log(f"[WARN] 召回 relationship-memory 工作记忆异常：{exc}")
        return ""


def record_work_memory(
    config: dict[str, Any] | None,
    kind: str,
    title: str,
    content: str,
    project: str = MEMORY_PROJECT,
    tags: list[str] | None = None,
    importance: float = 0.7,
    timeout: int = 6,
) -> bool:
    """向 relationship-memory 写入一条工作记忆（失败静默告警，不阻塞回复）。"""
    clean_title = sanitize(title or "").strip()[:120]
    clean_content = sanitize(content or "").strip()[:2000]
    if not clean_title or not clean_content:
        return False
    try:
        memory_dir, memory_db = resolve_memory_paths(config)
        if memory_dir is None or memory_db is None or not memory_db.exists():
            return False
        args: dict[str, Any] = {
            "mode": "work",
            "agentId": MEMORY_AGENT_ID,
            "userId": MEMORY_USER_ID,
            "project": sanitize(project or MEMORY_PROJECT).strip() or MEMORY_PROJECT,
            "kind": kind,
            "title": clean_title,
            "content": clean_content,
            "importance": float(importance),
        }
        if tags:
            clean_tags = [sanitize(str(t)).strip() for t in tags if str(t).strip()]
            if clean_tags:
                args["tags"] = clean_tags
        ok, detail = _invoke_memory_tool(
            memory_dir,
            memory_db,
            "memory_record",
            args,
            timeout=timeout,
        )
        if not ok:
            log(f"[WARN] 写入 relationship-memory 工作记忆失败：{detail}")
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        log(f"[WARN] 写入 relationship-memory 工作记忆异常：{exc}")
        return False


def load_memory_boot_card(
    config: dict[str, Any] | None = None,
    timeout: int = 6,
    *,
    query: str = "",
) -> str:
    """加载跨会话记忆启动卡 + 按需工作记忆召回 + 最近 6 轮飞书对话；不可用或超时时降级返回空字符串。"""
    blocks: list[str] = []
    try:
        memory_dir, memory_db = resolve_memory_paths(config)
        if memory_dir is not None and memory_db is not None and memory_db.exists():
            ok, boot_text = _invoke_memory_tool(
                memory_dir,
                memory_db,
                "employee_boot",
                {
                    "agentId": MEMORY_AGENT_ID,
                    "userId": MEMORY_USER_ID,
                    "project": MEMORY_PROJECT,
                },
                timeout=timeout,
            )
            if ok and boot_text:
                blocks.append(boot_text)
            elif not ok:
                log(f"[WARN] 读取 relationship-memory 启动卡失败：{boot_text}")
    except Exception as exc:  # noqa: BLE001
        log(f"[WARN] 读取 relationship-memory 启动卡异常：{exc}")

    if query.strip():
        recalled = recall_work_memories(config, query, limit=3, timeout=timeout)
        if recalled:
            blocks.append(f"【按需召回的跨项目工作记忆】\n{recalled}")

    try:
        recent_block = _read_recent_chat_turns(CHAT_INBOX_PATH, limit=RECENT_CHAT_TURNS)
        if recent_block:
            blocks.append(recent_block)
    except Exception as exc:  # noqa: BLE001
        log(f"[WARN] 读取近期飞书对话失败：{exc}")

    return "\n\n".join(blocks).strip()


def record_memory_interaction(
    config: dict[str, Any] | None,
    user_text: str,
    timeout: int = 6,
    *,
    assistant_text: str = "",
) -> bool:
    """将已授权的飞书对话轮次写入 relationship-memory（失败静默告警，不影响飞书回复）。"""
    cleaned = (user_text or "").strip()
    if not cleaned or _is_ping(cleaned):
        return False
    try:
        memory_dir, memory_db = resolve_memory_paths(config)
        if memory_dir is None or memory_db is None or not memory_db.exists():
            return False
        args: dict[str, Any] = {
            "mode": "interaction",
            "agentId": MEMORY_AGENT_ID,
            "userId": MEMORY_USER_ID,
            "project": MEMORY_PROJECT,
            "userText": sanitize(cleaned),
        }
        cleaned_reply = sanitize(assistant_text or "").strip()
        if cleaned_reply:
            args["assistantText"] = cleaned_reply[:1200]
        ok, detail = _invoke_memory_tool(
            memory_dir,
            memory_db,
            "memory_record",
            args,
            timeout=timeout,
        )
        if not ok:
            log(f"[WARN] 写入 relationship-memory 交互记录失败：{detail}")
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        log(f"[WARN] 写入 relationship-memory 交互记录异常：{exc}")
        return False


class Heartbeat:
    def __init__(self) -> None:
        self.started_at = now_text()
        self.last_event_at = ""
        self.events_total = 0
        self.last_error = ""
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        self.write()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(60):
            self.write()

    def write(self) -> None:
        write_json(
            HEARTBEAT_PATH,
            {
                "pid": os.getpid(),
                "started_at": self.started_at,
                "updated_at": now_text(),
                "last_event_at": self.last_event_at,
                "events_total": self.events_total,
                "last_error": self.last_error,
            },
        )


# --------------------------------------------------------------------------- #
# 飞书回发
# --------------------------------------------------------------------------- #
def feishu_send(chat_id: str, text: str, *, dry_run: bool, idem: str = "") -> tuple[bool, str]:
    text = truncate(text)
    if dry_run:
        log(f"[DRY-RUN] reply chat={chat_id[:12]}… chars={len(text)}")
        return True, "dry-run"

    cmd = [
        resolve_lark_cli(),
        "im",
        "+messages-send",
        "--chat-id",
        chat_id,
        "--as",
        "bot",
        "--text",
        text,
        "--format",
        "json",
    ]
    if idem:
        cmd.extend(["--idempotency-key", idem[:50]])

    code, out, err = run_cmd(cmd, timeout=60)
    if code != 0:
        log(f"[ERROR] 回发失败 code={code} err={(err or out)[:200]}")
        return False, (err or out)[:200]
    try:
        payload = json.loads(out)
        if payload.get("ok"):
            return True, "sent"
        log(f"[ERROR] 回发被拒 {json.dumps(payload.get('error', {}), ensure_ascii=False)[:200]}")
        return False, "api-error"
    except json.JSONDecodeError:
        return True, "sent"


# --------------------------------------------------------------------------- #
# 三条路由
# --------------------------------------------------------------------------- #
def _extract(pattern: str, text: str) -> str:
    match = re.search(pattern, text, re.I)
    return match.group(1).strip() if match else ""


_TASK_PREFIX_PATTERNS: tuple[tuple[re.Pattern[str], str, bool], ...] = (
    (re.compile(r"^(?:交给|派给)?\s*dsh\s*[:：]\s*(.*)$", re.I | re.S), "dsh", False),
    (re.compile(r"^(?:交给|派给)?\s*trae\s*[:：]\s*(.*)$", re.I | re.S), "trae", False),
    (re.compile(r"^(?:交给|派给)?\s*workbuddy\s*[:：]\s*(.*)$", re.I | re.S), "workbuddy", False),
    (re.compile(r"^(?:交给|派给)?\s*(?:脚本|scripts)\s*[:：]\s*(.*)$", re.I | re.S), "scripts", False),
    (re.compile(r"^(?:交给反重力|转交反重力|派给反重力|反重力|任务|执行|直接做)\s*[:：]\s*(.*)$", re.I | re.S), "antigravity_brain", False),
    (re.compile(r"^(立项)\s*[:：]\s*(.*)$", re.I | re.S), "antigravity_brain", True),
)
_MEMORY_PREFIX_RE = re.compile(r"^(?:记住|记一下)\s*[:：]\s*(.*)$", re.I | re.S)


def split_task_target(text: str) -> tuple[str, str, bool]:
    """解析任务前缀与目标执行器，返回 (target_hand, cleaned_body, has_explicit_prefix)。"""
    stripped = (text or "").strip()
    for pattern, hand, keep_tag in _TASK_PREFIX_PATTERNS:
        m = pattern.match(stripped)
        if not m:
            continue
        if keep_tag:
            tag = m.group(1).strip()
            rest = m.group(2).strip()
            return hand, (f"{tag}：{rest}" if rest else ""), True
        return hand, m.group(1).strip(), True
    return "antigravity_brain", stripped, False


def parse_target_hand(text: str) -> str:
    """解析飞书指令对应的目标执行器 ID。"""
    hand, _, _ = split_task_target(text)
    return hand


def _has_explicit_memory_prefix(stripped: str) -> tuple[bool, str]:
    m = _MEMORY_PREFIX_RE.match(stripped)
    if not m:
        return False, ""
    return True, m.group(1).strip()


def _short_title(text: str, max_len: int = 24) -> str:
    cleaned = re.sub(r"(?:风险|risk)\s*[:：]\s*L[1-3]", "", text or "", flags=re.I)
    cleaned = re.sub(r"检查项\s*[:：]\s*.+", "", cleaned)
    first_line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), "")
    compact = re.sub(r"\s+", " ", first_line).strip(" ：:，,。.!！?？")
    if not compact:
        return "飞书分派任务"
    return compact[:max_len] if len(compact) > max_len else compact


def _safe_filename_part(value: str, max_len: int = 24) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", (value or "").strip())
    cleaned = cleaned.strip("._-")
    if not cleaned:
        return "task"
    return cleaned[:max_len].rstrip("._-") or "task"


def _resolve_hand_pkg_dir(hand: str, cfg: dict[str, Any]) -> Path:
    hands_cfg = cfg.get("hands") if isinstance(cfg, dict) else {}
    hand_meta = hands_cfg.get(hand) if isinstance(hands_cfg, dict) else {}
    raw_dir = str(hand_meta.get("exchange_dir") or "").strip() if isinstance(hand_meta, dict) else ""
    if raw_dir:
        base_dir = paths_util.resolve_company_path(raw_dir)
    else:
        subdir = HAND_EXCHANGE_SUBDIRS.get(hand, hand)
        base_dir = COMPANY_HOME / "_交换区" / subdir
    if hand == "dsh" and base_dir.name == "DSH-运营":
        return base_dir / "_收件"
    return base_dir


def _build_pkg_markdown(
    *,
    hand: str,
    title: str,
    risk: str,
    sender: str,
    body: str,
    checklist: str,
) -> str:
    if checklist:
        items = [part.strip() for part in checklist.split(";") if part.strip()]
        checklist_block = "\n".join(f"- [ ] {item}" for item in items) if items else "- [ ] 按任务要求完成并自检"
    else:
        checklist_block = "- [ ] 按任务要求完成并自检"
    return (
        f"# 飞书任务工单包：{title}\n\n"
        f"- **目标执行器**：`{hand}`\n"
        f"- **风险等级**：`{risk}`\n"
        f"- **发件人**：`{sanitize(sender) or '未指定'}`\n"
        f"- **创建时间**：`{now_text()}`\n"
        f"- **任务来源**：`feishu_bridge`\n\n"
        f"## 任务内容\n{sanitize(body)}\n\n"
        f"## 检查项（Checklist）\n{checklist_block}\n"
    )


def _dispatch_hand_pkg(
    *,
    hand: str,
    body: str,
    risk: str,
    checklist: str,
    sender: str,
    dry_run: bool,
    cfg: dict[str, Any],
) -> str:
    title = _short_title(body)
    ts = time.strftime("%Y%m%d-%H%M%S")
    pkg_name = f"PKG-{ts}_{_safe_filename_part(title)}.md"
    pkg_content = _build_pkg_markdown(
        hand=hand,
        title=title,
        risk=risk,
        sender=sender,
        body=body,
        checklist=checklist,
    )
    bus_script = TOOL_DIR / "closed_loop_bus.py"

    if dry_run:
        with tempfile.TemporaryDirectory(prefix="feishu_pkg_dryrun_") as tmp_dir:
            pkg_path = Path(tmp_dir) / pkg_name
            pkg_path.write_text(pkg_content, encoding="utf-8")
            cmd = [
                resolve_py(),
                str(bus_script),
                "dispatch",
                "--hand",
                hand,
                "--title",
                title,
                "--pkg",
                str(pkg_path),
                "--risk",
                risk,
                "--dry-run",
                "--json",
            ]
            code, out, err = run_cmd(cmd, timeout=60)
        combined = (out + "\n" + err).strip()
        if code == 0:
            return truncate(
                f"[DRY-RUN] 多执行器任务分派链路校验通过（未写入正式台账）：\n"
                f"目标执行器：{hand}\n标题：{title}\n风险：{risk}\n"
                + combined[-800:]
            )
        log(f"[ERROR] 多执行器模拟分派失败 hand={hand} code={code} out={combined[:300]}")
        return truncate(f"任务分派校验失败（目标执行器={hand}，exit={code}）\n{combined[-1000:] or '无输出'}")

    pkg_dir = _resolve_hand_pkg_dir(hand, cfg)
    pkg_dir.mkdir(parents=True, exist_ok=True)
    pkg_path = pkg_dir / pkg_name
    pkg_path.write_text(pkg_content, encoding="utf-8")

    cmd = [
        resolve_py(),
        str(bus_script),
        "dispatch",
        "--hand",
        hand,
        "--title",
        title,
        "--pkg",
        str(pkg_path),
        "--risk",
        risk,
        "--json",
    ]
    code, out, err = run_cmd(cmd, timeout=60)
    payload: dict[str, Any] = {}
    try:
        parsed = json.loads(out) if out.strip() else {}
        if isinstance(parsed, dict):
            payload = parsed
    except json.JSONDecodeError:
        payload = {}

    if payload.get("dispatched"):
        task_id = str(payload.get("task_id") or "-")
        ack_sent = bool(payload.get("ack_sent"))
        record_work_memory(
            cfg,
            kind="decision",
            title=f"飞书任务分派 {task_id} -> {hand}: {title}",
            content=(
                f"目标执行器：{hand}\n"
                f"工单号：{task_id}\n"
                f"工单包：{pkg_path}\n"
                f"风险等级：{risk}\n"
                f"用户需求摘要：{body[:500]}"
            ),
            tags=["飞书任务分派", hand],
            importance=0.8,
        )
        ack_note = "已推送飞书任务接收回执卡片" if ack_sent else "台账已登记（飞书任务接收回执卡片推送失败，已记日志）"
        return truncate(
            f"任务已分派\n"
            f"工单号：{task_id}\n"
            f"目标执行器：{hand}\n"
            f"风险：{risk}\n"
            f"工单包：{pkg_path}\n"
            f"回执状态：{ack_note}\n"
            "已同步写入工作记忆。"
        )

    reason = str(payload.get("reason") or "")
    detail = str(payload.get("detail") or (err or out)).strip()
    if reason in ("hand_check_failed", "pkg_missing") or code != 0:
        try:
            pkg_path.unlink()
        except OSError:
            pass
    log(f"[ERROR] 多执行器任务分派失败 hand={hand} code={code} reason={reason} detail={detail[:300]}")
    return truncate(f"任务分派失败（目标执行器={hand}，exit={code}）\n{detail[-1000:] or '无输出'}")


def _dispatch_antigravity_task(
    *,
    body: str,
    risk: str,
    checklist: str,
    sender: str,
    dry_run: bool,
    cfg: dict[str, Any],
) -> str:
    script = TOOL_DIR / "start_antigravity_task.ps1"
    args = [
        resolve_powershell(),
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-TaskText",
        body,
        "-Risk",
        risk,
        "-SenderId",
        sender,
    ]
    if checklist:
        args.extend(["-Checklist", checklist])
    if dry_run:
        args.append("-DryRun")

    code, out, err = run_cmd(args, timeout=300)
    combined = (out + "\n" + err).strip()
    task_id = _extract(r"Task registered:\s*(\S+)", combined)
    if dry_run and code == 0:
        return truncate("[DRY-RUN] 任务分派链路校验通过（未写入正式台账）：\n" + combined[-1200:])
    if code == 0 and task_id:
        is_direct = "Dispatched to Antigravity Local Server" in combined
        conv_id = _extract(r"conversation_id=([^\s\)]+)", combined)
        title = _short_title(body)
        if is_direct:
            ticket_desc = f"Antigravity Local Server 直连会话（conversation_id={conv_id or '-'}）"
        else:
            ticket_desc = str(COMPANY_HOME / "_交换区" / "Antigravity-待接单" / f"{task_id}.md")

        record_work_memory(
            cfg,
            kind="decision",
            title=f"飞书任务分派 {task_id} -> antigravity_brain: {title}",
            content=(
                f"目标执行器：antigravity_brain\n"
                f"工单号：{task_id}\n"
                f"工单落点：{ticket_desc}\n"
                f"风险等级：{risk}\n"
                f"用户需求摘要：{body[:500]}"
            ),
            tags=["飞书任务分派", "antigravity_brain"],
            importance=0.8,
        )
        if is_direct:
            conv_line = f"对话 ID：{conv_id}" if conv_id else "对话 ID：（本地服务未返回 ID）"
            return truncate(
                f"已直连分派至 Antigravity 主控调度器\n"
                f"任务号：{task_id}\n"
                f"{conv_line}\n"
                f"风险：{risk}\n"
                "已同步写入工作记忆，发件人校验：通过。"
            )
        return truncate(
            f"已生成待处理工单 `{task_id}.md` 写入 `_交换区\\Antigravity-待接单\\`，"
            "并已同步写入工作记忆，等待本机 Antigravity 会话处理"
            "（如需由后台自动化执行器立即处理，可发送 `交给dsh: <任务>`）\n"
            f"风险：{risk}"
        )
    log(f"[ERROR] 任务分派失败 code={code} out={combined[:300]}")
    return truncate(f"任务分派失败（exit={code}）\n{combined[-1200:] or '无输出'}")


def _infer_task_risk(task_body: str) -> str:
    explicit = _extract(r"(?:风险|risk)\s*[:：]\s*(L[1-3])", task_body).upper()
    if _HIGH_RISK_TASK_RE.search(task_body or ""):
        return "L3" if explicit == "L3" else "L2"
    return explicit or "L1"


_READONLY_DENY_RE = re.compile(
    r"(?:修改|改动|改一下|编辑|写入|写进|记录进|创建|新建|删除|移除|清空|清理|运行|执行脚本|执行命令|跑一下|跑脚本|安装|卸载|提交|推送|commit|push|重启|关闭|开启|切换|修复|修一下|推进|继续推|证明|写代码|生成|打包|发送|发给|配置|同步|更新|整理|重构|下载|克隆|帮我改|帮我写|帮我推|改代码|写文件|删掉|建目录|建文件夹)",
    re.I,
)
_READONLY_ALLOW_RE = re.compile(
    r"(?:查看|看看|查一下|查查|读一下|读取|进度|进展|状态|记录|报告|日志|结果|摘要|汇总|目录|文件|推到哪|做到哪|进行到哪|怎么样了|现状)",
    re.I,
)


def _is_readonly_query(text: str) -> bool:
    """严格保守的只读查询判定：命中任何写/执行/变更关键词一律返回 False。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    if _READONLY_DENY_RE.search(cleaned):
        return False
    return bool(_READONLY_ALLOW_RE.search(cleaned))


def _resolve_task_backend(cfg: dict[str, Any] | None = None) -> str:
    config = cfg if isinstance(cfg, dict) else {}
    raw = str(config.get("feishu_task_backend") or "relay_readonly").strip().lower()
    return raw if raw in ("relay_readonly", "relay", "deepseek", "antigravity_sdk") else "relay_readonly"


def _resolve_chat_backend(cfg: dict[str, Any] | None = None) -> str:
    config = cfg if isinstance(cfg, dict) else {}
    raw = str(config.get("feishu_chat_backend") or "deepseek").strip().lower()
    return raw if raw in ("deepseek", "gemini") else "deepseek"


def _backend_display_name(backend: str) -> str:
    if backend == "relay_readonly":
        return "只读查询/纯传话"
    if backend == "relay":
        return "纯转发分派（桌面客户端处理）"
    return "DeepSeek Agent" if backend == "deepseek" else "Antigravity SDK"


def _resolve_deepseek_api_key(cfg: dict[str, Any] | None = None) -> str:
    config = cfg if isinstance(cfg, dict) else {}
    ds_cfg = config.get("deepseek") if isinstance(config.get("deepseek"), dict) else {}
    return str(ds_cfg.get("api_key") or "").strip() or os.environ.get("DEEPSEEK_API_KEY", "").strip()


def _redact_dual_secrets(text: str, cfg: dict[str, Any] | None = None) -> str:
    cleaned = text or ""
    gemini_key = _resolve_gemini_config(cfg).get("api_key", "")
    deepseek_key = _resolve_deepseek_api_key(cfg)
    for sec in (deepseek_key, gemini_key):
        if sec:
            cleaned = cleaned.replace(sec, "***")
    return sanitize(cleaned)


def _sdk_worker_available(cfg: dict[str, Any] | None = None) -> bool:
    config = cfg if cfg is not None else load_config()
    backend = _resolve_task_backend(config)
    if backend == "relay":
        return False
    if backend in ("deepseek", "relay_readonly"):
        return (TOOL_DIR / "deepseek_agent_worker.py").is_file() and bool(_resolve_deepseek_api_key(config))
    return (TOOL_DIR / "antigravity_sdk_worker.py").is_file()


def _should_run_antigravity_sdk(text: str) -> tuple[bool, str, str, str]:
    """Return (should_run, task_body, risk, checklist) for L1 Antigravity SDK tasks."""
    if not _sdk_worker_available():
        return False, "", "", ""
    stripped = (text or "").strip()
    if not is_task_route(stripped):
        return False, "", "", ""
    target_hand, parsed_body, has_prefix = split_task_target(stripped)
    if target_hand != "antigravity_brain":
        return False, "", "", ""
    task_body = parsed_body if has_prefix else stripped
    if not task_body:
        return False, "", "", ""
    risk = _infer_task_risk(task_body)
    if risk != "L1":
        return False, "", "", ""
    checklist = _extract(r"检查项\s*[:：]\s*(.+)", task_body)
    return True, task_body, risk, checklist


def _create_sdk_ledger_task(
    task_body: str,
    risk: str,
    checklist: str,
    sender: str,
    cfg: dict[str, Any] | None = None,
) -> str:
    config = cfg if cfg is not None else load_config()
    backend = _resolve_task_backend(config)
    backend_name = _backend_display_name(backend)
    owner = "DeepSeekAgent" if backend in ("deepseek", "relay_readonly") else "Gemini4Neon"
    ledger_script = TOOL_DIR / "task_ledger.py"
    compact_title = re.sub(r"\s+", " ", task_body).strip()[:80] or "飞书 SDK 任务"
    args = [
        resolve_py(),
        str(ledger_script),
        "create",
        "--title",
        compact_title,
        "--risk",
        risk,
        "--owner",
        owner,
        "--hand",
        "antigravity_brain",
        "--source",
        "feishu-sdk",
        "--status",
        "in_progress",
        "--note",
        f"飞书收到 L1 任务，任务已接收并启动 {backend_name} 执行",
        "--json",
    ]
    if sender:
        args.extend(["--sender", sender])
    if checklist:
        args.extend(["--checklist", checklist])
    with _ledger_lock:
        code, out, err = run_cmd(args, timeout=30)
    if code != 0:
        log(f"[ERROR] task_ledger create 失败 code={code} err={(err or out)[:200]}")
        return ""
    try:
        payload = json.loads(out)
        return str(payload.get("id") or "")
    except json.JSONDecodeError:
        log(f"[WARN] task_ledger create 输出非 JSON：{out[:160]}")
        return ""


def _update_sdk_ledger_task(task_id: str, status: str, note: str) -> None:
    if not task_id:
        return
    ledger_script = TOOL_DIR / "task_ledger.py"
    clean_note = sanitize(re.sub(r"\s+", " ", note or "").strip())[:240]
    args = [
        resolve_py(),
        str(ledger_script),
        "update",
        "--id",
        task_id,
        "--status",
        status,
        "--note",
        clean_note,
        "--json",
    ]
    with _ledger_lock:
        code, out, err = run_cmd(args, timeout=30)
    if code != 0:
        log(f"[ERROR] task_ledger update 失败 task={task_id} code={code} err={(err or out)[:200]}")


def _execute_antigravity_sdk_worker(
    task_id: str,
    task_body: str,
    checklist: str,
    cfg: dict[str, Any],
    read_only: bool = False,
) -> tuple[bool, str, str]:
    backend = _resolve_task_backend(cfg)
    backend_name = _backend_display_name(backend)
    force_read_only = backend == "relay_readonly"
    effective_read_only = bool(read_only or force_read_only)
    if backend in ("deepseek", "relay_readonly"):
        worker_name = "deepseek_agent_worker.py"
    else:
        worker_name = "antigravity_sdk_worker.py"
    worker = TOOL_DIR / worker_name
    timeout_sec = min(SDK_WORKER_TIMEOUT_SEC, 120) if force_read_only else SDK_WORKER_TIMEOUT_SEC
    recent_ctx = _read_recent_chat_turns(STATE_DIR / "chat_inbox.jsonl", limit=6)
    prompt_lines = [
        f"任务号：{task_id or 'feishu-sdk'}",
        f"任务内容：{task_body}",
    ]
    if checklist:
        prompt_lines.append(f"检查项：{checklist}")
    if recent_ctx:
        prompt_lines.append("")
        prompt_lines.append("【供参考的最近飞书对话上下文（用于理解代词“这个/上面/继续推进”等）】")
        prompt_lines.append(recent_ctx)
    worker_prompt = "\n".join(prompt_lines)

    cmd = [
        resolve_py(),
        str(worker),
        "--prompt",
        worker_prompt,
        "--timeout",
        str(timeout_sec),
        "--json",
    ]
    if effective_read_only and worker_name == "deepseek_agent_worker.py":
        cmd.append("--read-only")

    code, out, err = run_cmd(cmd, timeout=timeout_sec + 20)
    payload: dict[str, Any] = {}
    try:
        parsed = json.loads(out) if out.strip() else {}
        if isinstance(parsed, dict):
            payload = parsed
    except json.JSONDecodeError:
        payload = {}

    if code == 0 and payload.get("ok") and str(payload.get("content") or "").strip():
        content = _redact_dual_secrets(str(payload.get("content") or "").strip(), cfg)
        elapsed_ms = payload.get("elapsed_ms", 0)
        return True, content, f"backend={backend_name}, read_only={effective_read_only}, elapsed_ms={elapsed_ms}"

    err_msg = str(payload.get("error") or (err or out).strip() or f"exit={code}")
    return False, _redact_dual_secrets(err_msg, cfg), f"backend={backend_name}, read_only={effective_read_only}, exit={code}"


def _run_sdk_task_background(
    *,
    task_id: str,
    task_body: str,
    checklist: str,
    raw_text: str,
    chat_id: str,
    message_id: str,
    dry_run: bool,
    cfg: dict[str, Any],
    read_only: bool = False,
) -> None:
    backend = _resolve_task_backend(cfg)
    backend_name = _backend_display_name(backend)
    effective_read_only = bool(read_only or backend == "relay_readonly")
    try:
        ok, content, meta = _execute_antigravity_sdk_worker(
            task_id, task_body, checklist, cfg, read_only=effective_read_only
        )
        if ok:
            status = "delivered"
            note_summary = re.sub(r"\s+", " ", content).strip()[:160]
            ledger_note = f"{backend_name} 执行完成（{meta}）：{note_summary}"
            if effective_read_only:
                final_reply = f"【只读查询回执（未修改本机文件）· {task_id or 'SDK'}】\n{content}"
            else:
                final_reply = f"任务完成回执（{task_id or 'SDK'}）\n{content}"
        else:
            status = "blocked"
            note_summary = re.sub(r"\s+", " ", content).strip()[:160]
            ledger_note = f"{backend_name} 执行受阻（{meta}）：{note_summary}"
            if effective_read_only:
                final_reply = f"【只读查询受阻（未修改本机文件）· {task_id or 'SDK'}】\n原因：{content}"
            else:
                final_reply = f"任务执行受阻（{task_id or 'SDK'}）\n原因：{content}"
    except Exception as exc:  # noqa: BLE001
        ok = False
        status = "blocked"
        safe_exc = _redact_dual_secrets(str(exc), cfg)
        ledger_note = f"{backend_name} 后台线程异常：{safe_exc[:160]}"
        if effective_read_only:
            final_reply = f"【只读查询受阻（未修改本机文件）· {task_id or 'SDK'}】\n原因：后台执行异常：{safe_exc}"
        else:
            final_reply = f"任务执行受阻（{task_id or 'SDK'}）\n原因：后台执行异常：{safe_exc}"
        log(f"[ERROR] {backend_name} 后台任务异常 task={task_id} err={safe_exc}")

    final_reply = truncate(_redact_dual_secrets(final_reply, cfg))
    _update_sdk_ledger_task(task_id, status, ledger_note)

    sent_ok, _ = feishu_send(chat_id, final_reply, dry_run=dry_run, idem=message_id)
    log(
        f"[SENT-SDK] backend={backend_name} task={task_id} status={status} "
        f"chat={chat_id[:10]}… ok={sent_ok} chars={len(final_reply)}"
    )

    append_chat_inbox(
        STATE_DIR,
        {
            "ts": now_text(),
            "message_id": message_id,
            "chat_id": chat_id,
            "route": "task_sdk",
            "user_text": raw_text,
            "reply_text": final_reply,
        },
    )
    if not dry_run:
        record_work_memory(
            cfg,
            kind="decision" if ok else "pitfall",
            title=f"飞书SDK执行 {task_id or 'SDK'}: {_short_title(task_body)}",
            content=(
                f"任务号：{task_id or '-'}\n"
                f"执行状态：{status}\n"
                f"任务需求：{task_body[:400]}\n"
                f"执行回执：{final_reply[:900]}"
            ),
            tags=["飞书SDK执行", status],
            importance=0.8,
        )
        record_memory_interaction(cfg, raw_text, assistant_text=final_reply)


def handle_task(
    body: str,
    sender: str,
    *,
    dry_run: bool = False,
    cfg: dict[str, Any] | None = None,
    target_hand: str | None = None,
) -> str:
    config = cfg if cfg is not None else load_config()
    parsed_hand, parsed_body, has_prefix = split_task_target(body)
    hand = (target_hand or parsed_hand or "antigravity_brain").strip()
    task_body = parsed_body if (target_hand is None and has_prefix) else body.strip()

    risk = _infer_task_risk(task_body)
    checklist = _extract(r"检查项\s*[:：]\s*(.+)", task_body)

    backend = _resolve_task_backend(config)
    is_ro_mode = backend == "relay_readonly"
    if (
        hand == "antigravity_brain"
        and risk == "L1"
        and _sdk_worker_available(config)
        and (not is_ro_mode or _is_readonly_query(task_body))
    ):
        backend_name = _backend_display_name(backend)
        if dry_run:
            if is_ro_mode:
                return truncate(
                    f"[DRY-RUN] 只读查询将启动 {backend_name}（deepseek_agent_worker.py --read-only）"
                    "安全检索本机进度（不修改任何文件）：\n"
                    f"目标执行器：{hand}\n风险：{risk}\n任务：{task_body}"
                )
            return truncate(
                f"[DRY-RUN] L1 任务将直接启动 {backend_name} 执行：\n"
                f"目标执行器：{hand}\n风险：{risk}\n任务：{task_body}"
            )
        task_id = _create_sdk_ledger_task(task_body, risk, checklist, sender, cfg=config)
        ok, content, meta = _execute_antigravity_sdk_worker(
            task_id, task_body, checklist, config, read_only=is_ro_mode
        )
        status = "delivered" if ok else "blocked"
        note_summary = re.sub(r"\s+", " ", content).strip()[:160]
        _update_sdk_ledger_task(
            task_id,
            status,
            f"{backend_name} 执行{'完成' if ok else '受阻'}（{meta}）：{note_summary}",
        )
        record_work_memory(
            config,
            kind="decision" if ok else "pitfall",
            title=f"飞书SDK执行 {task_id or 'SDK'}: {_short_title(task_body)}",
            content=f"任务号：{task_id or '-'}\n执行状态：{status}\n执行回执：{content[:900]}",
            tags=["飞书SDK执行", status],
            importance=0.8,
        )
        if is_ro_mode:
            if ok:
                return truncate(f"【只读查询回执（未修改本机文件）· {task_id or 'SDK'}】\n{content}")
            return truncate(f"【只读查询受阻（未修改本机文件）· {task_id or 'SDK'}】\n原因：{content}")
        prefix = f"任务完成回执（{task_id or 'SDK'}）" if ok else f"任务执行受阻（{task_id or 'SDK'}）\n原因："
        return truncate(f"{prefix}\n{content}" if ok else f"{prefix}{content}")

    if hand in ("dsh", "trae", "workbuddy", "scripts"):
        return _dispatch_hand_pkg(
            hand=hand,
            body=task_body,
            risk=risk,
            checklist=checklist,
            sender=sender,
            dry_run=dry_run,
            cfg=config,
        )
    return _dispatch_antigravity_task(
        body=task_body,
        risk=risk,
        checklist=checklist,
        sender=sender,
        dry_run=dry_run,
        cfg=config,
    )


def handle_memory_note(
    content: str,
    *,
    config: dict[str, Any] | None = None,
    dry_run: bool = False,
) -> str:
    cleaned = (content or "").strip()
    if not cleaned:
        return "请提供要记住的内容。格式：记住：<内容>"
    title = _short_title(cleaned, max_len=28)
    if dry_run:
        return truncate(f"[DRY-RUN] 拟写入跨端通用记忆库（kind=fact）：\n标题：{title}\n内容：{cleaned}")
    cfg = config if config is not None else load_config()
    ok = record_work_memory(
        cfg,
        kind="fact",
        title=title,
        content=cleaned,
        tags=["飞书手动记忆"],
        importance=0.75,
    )
    if ok:
        return truncate(f"已存入跨端通用记忆库（work_memories / fact）：{title}\n本机 Antigravity 与各会话均可按需召回。")
    return "写入跨端通用记忆库失败，请检查 relationship-memory 服务与数据库路径。"


def handle_quant() -> str:
    cli = QUANT_DIR / "cli.py"
    if not cli.exists():
        return f"量化系统未找到：{cli}"
    code, out, err = run_cmd(
        [resolve_py(), str(cli), "report", "--sector", "cn_etf", "--json"],
        timeout=600,
        cwd=QUANT_DIR,
    )
    if code != 0:
        log(f"[ERROR] 量化日报失败 code={code} err={(err or out)[:200]}")
        return truncate(f"量化日报生成失败（exit={code}）\n{(err or out)[-1000:]}")

    start, end = out.find("{"), out.rfind("}")
    if start < 0 or end <= start:
        return truncate("量化日报输出无法解析：\n" + out[-800:])
    try:
        data = json.loads(out[start : end + 1])
    except json.JSONDecodeError:
        return truncate("量化日报 JSON 解析失败：\n" + out[-800:])

    plan = data.get("final_plan") or {}
    crowd = data.get("crowd_simulation") or {}
    stop_loss = plan.get("stop_loss_price")
    lines = [
        f"量化日报 · {plan.get('sector_name', '')}（{data.get('source', '')}）",
        f"数据截止：{plan.get('as_of_date', '-')}",
        f"胜出方案：{plan.get('chosen_strategy_name', '-')}",
        f"明日建议：{plan.get('action_direction', '-')} {plan.get('target_symbol', '')}"
        f"（最新价 {plan.get('latest_price', '-')}）",
        f"参考金额：{plan.get('suggested_amount', '-')}"
        f"（仓位约 {round(float(plan.get('position_pct') or 0) * 100, 1)}%）",
        f"硬止损价：{stop_loss if stop_loss is not None else '无需设置'}",
        f"失效边界：{plan.get('invalidation_condition', '-')}",
    ]
    if crowd.get("crowd_heat"):
        lines.append(f"明日情绪：{crowd.get('crowd_heat')}")
    return truncate("\n".join(lines))


def handle_doctor() -> str:
    script = TOOL_DIR / "company_doctor.ps1"
    code, out, err = run_cmd(
        [resolve_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        timeout=600,
    )
    combined = (out + "\n" + err).strip()
    if not combined:
        return f"体检脚本无输出（exit={code}）"
    cleaned = re.sub(r"\n{3,}", "\n\n", combined)
    return truncate(f"系统体检结果（exit={code}）\n\n{cleaned}")


def _ollama_chat(
    prompt: str,
    *,
    system_prompt: str = SYSTEM_PROMPT,
    config: dict[str, Any] | None = None,
) -> str:
    """DeepSeek 不可用时的本地备用路由：调用 Ollama /api/generate。"""
    cfg = config if config is not None else load_config()
    endpoint = str(cfg.get("ollama_endpoint") or "http://127.0.0.1:11434").rstrip("/")
    model = str(cfg.get("ollama_model") or "qwen2.5:3b")
    body = json.dumps(
        {"model": model, "prompt": prompt, "system": system_prompt, "stream": False},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{endpoint}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=300) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return str(data.get("response") or "").strip()


def _warm_ollama() -> None:
    """后台预热本机模型，避免手机端第一条消息长时间等待冷加载。"""
    try:
        cfg = load_config()
        endpoint = str(cfg.get("ollama_endpoint") or "http://127.0.0.1:11434").rstrip("/")
        model = str(cfg.get("ollama_model") or "qwen2.5:3b")
        body = json.dumps({"model": model, "prompt": "", "stream": False, "keep_alive": "24h"}).encode("utf-8")
        request = urllib.request.Request(
            f"{endpoint}/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=600) as resp:
            resp.read()
        log("[WARM] 本机 Ollama 模型已预热（keep_alive=24h）")
    except Exception as exc:  # noqa: BLE001
        log(f"[WARN] Ollama 预热失败（不影响主链路）：{exc}")


def build_chat_system_prompt(
    config: dict[str, Any] | None = None,
    query: str = "",
) -> str:
    memory_context = load_memory_boot_card(config, query=query)
    if not memory_context:
        return SYSTEM_PROMPT
    if len(memory_context) > 5500:
        memory_context = memory_context[:5480] + "\n…（记忆上下文已截断）"
    return (
        f"{SYSTEM_PROMPT}\n\n"
        "以下是本地 relationship-memory 系统中的共享记忆启动卡、按需召回的工作记忆及近期飞书对话，"
        "请严格据此保持项目背景与上下文连续性，统一使用“用户”或客观第三人称表述，严禁使用非正式称呼、拟人化措辞或比喻；"
        "再次说明：当前 chat 路由不具备本机创建目录、写入文件或分派执行任务的权限，严禁虚构已完成落盘或已转交执行：\n\n"
        f"{memory_context}"
    )


def _redact_secret(text: str, secret: str = "") -> str:
    cleaned = text or ""
    if secret:
        cleaned = cleaned.replace(secret, "***")
    return sanitize(cleaned)


def _resolve_gemini_config(config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = config if isinstance(config, dict) else {}
    raw = cfg.get("gemini") if isinstance(cfg.get("gemini"), dict) else {}
    api_key = str(raw.get("api_key") or "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
    flash_model = str(raw.get("flash_model") or DEFAULT_GEMINI_CONFIG["flash_model"]).strip()
    pro_model = str(raw.get("pro_model") or DEFAULT_GEMINI_CONFIG["pro_model"]).strip()
    try:
        daily_call_limit = int(raw.get("daily_call_limit", DEFAULT_GEMINI_CONFIG["daily_call_limit"]))
    except (TypeError, ValueError):
        daily_call_limit = int(DEFAULT_GEMINI_CONFIG["daily_call_limit"])
    try:
        timeout_sec = max(5, int(raw.get("timeout_sec", DEFAULT_GEMINI_CONFIG["timeout_sec"])))
    except (TypeError, ValueError):
        timeout_sec = int(DEFAULT_GEMINI_CONFIG["timeout_sec"])
    return {
        "enabled": bool(raw.get("enabled", DEFAULT_GEMINI_CONFIG["enabled"])),
        "api_key": api_key,
        "flash_model": flash_model or str(DEFAULT_GEMINI_CONFIG["flash_model"]),
        "pro_model": pro_model or str(DEFAULT_GEMINI_CONFIG["pro_model"]),
        "daily_call_limit": daily_call_limit,
        "use_clash_proxy": bool(raw.get("use_clash_proxy", DEFAULT_GEMINI_CONFIG["use_clash_proxy"])),
        "timeout_sec": timeout_sec,
    }


def _select_gemini_model(text: str, gemini_cfg: dict[str, Any] | None = None) -> str:
    """长文本或深度规划词优先走 pro_model，日常对话走 flash_model。"""
    cfg = gemini_cfg if isinstance(gemini_cfg, dict) else {}
    flash_model = str(cfg.get("flash_model") or DEFAULT_GEMINI_CONFIG["flash_model"]).strip()
    pro_model = str(cfg.get("pro_model") or DEFAULT_GEMINI_CONFIG["pro_model"]).strip()
    raw = text or ""
    if len(raw) >= 60 or any(kw in raw for kw in GEMINI_PRO_KEYWORDS):
        return pro_model or str(DEFAULT_GEMINI_CONFIG["pro_model"])
    return flash_model or str(DEFAULT_GEMINI_CONFIG["flash_model"])


def _detect_clash_proxy(cfg: dict[str, Any] | None, gemini_cfg: dict[str, Any]) -> str | None:
    if not gemini_cfg.get("use_clash_proxy"):
        return None
    cfg_dict = cfg if isinstance(cfg, dict) else {}
    raw_port = gemini_cfg.get("clash_port") or cfg_dict.get("clash_port")
    try:
        port = int(raw_port) if raw_port is not None and str(raw_port).strip() != "" else 0
    except (TypeError, ValueError):
        return None
    if port <= 0 or port > 65535:
        return None
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return f"http://127.0.0.1:{port}"
    except OSError:
        return None


def _today_date_str() -> str:
    return time.strftime("%Y-%m-%d")


def _load_gemini_usage(
    usage_path: Path = GEMINI_USAGE_PATH,
    *,
    today: str | None = None,
) -> dict[str, Any]:
    cur_date = today or _today_date_str()
    default_usage: dict[str, Any] = {
        "date": cur_date,
        "calls": 0,
        "flash_calls": 0,
        "pro_calls": 0,
    }
    try:
        data = json.loads(usage_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_usage
    if not isinstance(data, dict) or str(data.get("date") or "") != cur_date:
        return default_usage
    for key in ("calls", "flash_calls", "pro_calls"):
        try:
            default_usage[key] = max(0, int(data.get(key) or 0))
        except (TypeError, ValueError):
            default_usage[key] = 0
    return default_usage


def _can_call_gemini(
    daily_call_limit: int,
    *,
    usage_path: Path = GEMINI_USAGE_PATH,
    today: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    with _gemini_usage_lock:
        usage = _load_gemini_usage(usage_path, today=today)
        if daily_call_limit <= 0 or int(usage.get("calls", 0)) >= daily_call_limit:
            return False, usage
        return True, usage


def _record_gemini_call(
    model: str,
    gemini_cfg: dict[str, Any],
    *,
    usage_path: Path = GEMINI_USAGE_PATH,
    today: str | None = None,
) -> dict[str, Any]:
    pro_model = str(gemini_cfg.get("pro_model") or DEFAULT_GEMINI_CONFIG["pro_model"]).strip()
    flash_model = str(gemini_cfg.get("flash_model") or DEFAULT_GEMINI_CONFIG["flash_model"]).strip()
    with _gemini_usage_lock:
        usage = _load_gemini_usage(usage_path, today=today)
        usage["calls"] = int(usage.get("calls", 0)) + 1
        if model == pro_model or (model != flash_model and "pro" in model.lower()):
            usage["pro_calls"] = int(usage.get("pro_calls", 0)) + 1
        else:
            usage["flash_calls"] = int(usage.get("flash_calls", 0)) + 1
        write_json(usage_path, usage)
        return usage


def _extract_gemini_text(data: dict[str, Any]) -> str:
    candidates = data.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return ""
    first = candidates[0] if isinstance(candidates[0], dict) else {}
    content = first.get("content") if isinstance(first.get("content"), dict) else {}
    parts = content.get("parts")
    if not isinstance(parts, list):
        return ""
    answer_parts = [
        str(part.get("text") or "")
        for part in parts
        if isinstance(part, dict) and part.get("text") and not part.get("thought")
    ]
    if not answer_parts:
        answer_parts = [
            str(part.get("text") or "")
            for part in parts
            if isinstance(part, dict) and part.get("text")
        ]
    return "\n".join(p.strip() for p in answer_parts if p.strip()).strip()


def _call_gemini_once(
    prompt: str,
    *,
    system_prompt: str,
    model: str,
    api_key: str,
    timeout_sec: int,
    proxy_url: str | None = None,
) -> tuple[bool, str, int, bool, str]:
    """执行一次 Gemini generateContent 请求；返回 (ok, text, status_code, is_timeout, redacted_err)。"""
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
    }
    if system_prompt:
        payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    opener = (
        urllib.request.build_opener(
            urllib.request.ProxyHandler({"https": proxy_url, "http": proxy_url})
        )
        if proxy_url
        else urllib.request.build_opener()
    )
    try:
        with opener.open(request, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        reply = _extract_gemini_text(data if isinstance(data, dict) else {})
        if reply:
            return True, reply, 200, False, ""
        return False, "", 200, False, "Gemini 返回内容为空"
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:240]
        except Exception:
            detail = str(exc.reason or "")
        finally:
            try:
                exc.close()
            except Exception:
                pass
        return False, "", int(exc.code or 0), False, _redact_secret(f"HTTP {exc.code}: {detail}", api_key)
    except urllib.error.URLError as exc:
        reason = exc.reason
        is_timeout = isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower()
        return False, "", 0, is_timeout, _redact_secret(f"URLError: {reason}", api_key)
    except (socket.timeout, TimeoutError) as exc:
        return False, "", 0, True, _redact_secret(f"Timeout: {exc}", api_key)
    except Exception as exc:  # noqa: BLE001
        return False, "", 0, False, _redact_secret(str(exc), api_key)


def _gemini_chat(
    prompt: str,
    *,
    system_prompt: str = SYSTEM_PROMPT,
    config: dict[str, Any] | None = None,
    usage_path: Path = GEMINI_USAGE_PATH,
) -> str:
    """尝试通过 Gemini API 回答；未配置/停用/熔断/失败时返回空字符串以便降级。"""
    cfg = config if config is not None else load_config()
    gcfg = _resolve_gemini_config(cfg)
    if not gcfg["enabled"] or not gcfg["api_key"]:
        return ""

    allowed, usage = _can_call_gemini(gcfg["daily_call_limit"], usage_path=usage_path)
    if not allowed:
        log(
            f"[WARN] Gemini 每日调用已达上限（{usage.get('calls', 0)}/{gcfg['daily_call_limit']}），"
            "自动降级到 DeepSeek / Ollama"
        )
        return ""

    model = _select_gemini_model(prompt, gcfg)
    proxy_url = _detect_clash_proxy(cfg, gcfg)
    _record_gemini_call(model, gcfg, usage_path=usage_path)
    ok, reply, status_code, is_timeout, err_msg = _call_gemini_once(
        prompt,
        system_prompt=system_prompt,
        model=model,
        api_key=gcfg["api_key"],
        timeout_sec=gcfg["timeout_sec"],
        proxy_url=proxy_url,
    )
    if ok and reply:
        return reply

    flash_model = gcfg["flash_model"]
    if model == gcfg["pro_model"] and flash_model != model and (status_code in (429, 404) or is_timeout):
        can_retry, retry_usage = _can_call_gemini(gcfg["daily_call_limit"], usage_path=usage_path)
        if not can_retry:
            log(
                f"[WARN] Gemini pro_model 失败后已达每日上限（{retry_usage.get('calls', 0)}/{gcfg['daily_call_limit']}），"
                "降级到 DeepSeek / Ollama"
            )
            return ""
        log(f"[WARN] Gemini pro_model({model}) 不可用（{err_msg}），降级重试 flash_model({flash_model})")
        _record_gemini_call(flash_model, gcfg, usage_path=usage_path)
        ok2, reply2, _, _, err_msg2 = _call_gemini_once(
            prompt,
            system_prompt=system_prompt,
            model=flash_model,
            api_key=gcfg["api_key"],
            timeout_sec=gcfg["timeout_sec"],
            proxy_url=proxy_url,
        )
        if ok2 and reply2:
            return reply2
        log(f"[WARN] Gemini flash_model({flash_model}) 重试仍失败（{err_msg2}），降级到 DeepSeek / Ollama")
        return ""

    log(f"[WARN] Gemini({model}) 调用失败（{err_msg}），降级到 DeepSeek / Ollama")
    return ""


def _deepseek_chat_worker(
    prompt: str,
    *,
    system_prompt: str = SYSTEM_PROMPT,
    timeout_sec: int = 120,
    cfg: dict[str, Any] | None = None,
) -> tuple[bool, str, int, str]:
    """调用 deepseek_worker.py 进行轻问答/意图分类，返回 (ok, content, code, err_detail)。"""
    worker = TOOL_DIR / "deepseek_worker.py"
    if not worker.is_file():
        return False, "", 1, "deepseek_worker.py 不存在"
    code, out, err = run_cmd(
        [
            resolve_py(),
            str(worker),
            "--prompt",
            prompt,
            "--system",
            system_prompt,
            "--timeout",
            str(timeout_sec),
            "--json",
        ],
        timeout=timeout_sec + 15,
    )
    content = ""
    err_detail = ""
    if code == 0:
        try:
            payload = json.loads(out)
            if isinstance(payload, dict) and payload.get("ok"):
                content = str(payload.get("content") or "").strip()
        except json.JSONDecodeError:
            content = ""
    if content:
        return True, _redact_dual_secrets(content, cfg), code, ""
    err_detail = _redact_dual_secrets((err or out)[-500:], cfg)
    return False, "", code, err_detail


def handle_chat(text: str, *, config: dict[str, Any] | None = None) -> str:
    cfg = config if config is not None else load_config()
    system_prompt = build_chat_system_prompt(cfg, query=text)
    chat_backend = _resolve_chat_backend(cfg)

    if chat_backend == "gemini":
        gemini_reply = _gemini_chat(text, system_prompt=system_prompt, config=cfg)
        if gemini_reply:
            return truncate(gemini_reply)

        ds_ok, ds_content, code, err_detail = _deepseek_chat_worker(
            text,
            system_prompt=system_prompt,
            timeout_sec=180,
            cfg=cfg,
        )
        if ds_ok and ds_content:
            return truncate(ds_content)

        log(f"[WARN] DeepSeek 文本问答不可用 code={code}，尝试切换至本地 Ollama 模型")
        try:
            fallback = _ollama_chat(text, system_prompt=system_prompt, config=cfg)
            if fallback:
                return truncate(f"（DeepSeek 暂不可用，已由本机 Ollama 回答）\n{fallback}")
        except Exception as exc:  # noqa: BLE001
            log(f"[ERROR] 本地 Ollama 模型调用失败 {exc}")

        detail = err_detail if code != 0 else "Gemini、DeepSeek 与 Ollama 均无有效回复"
        return truncate(f"本地与云端模型服务暂时不可用：{detail}")

    # 默认优先 DeepSeek（避免消耗 Gemini 免费层），失败后依次降级 Ollama -> Gemini
    ds_ok, ds_content, code, err_detail = _deepseek_chat_worker(
        text,
        system_prompt=system_prompt,
        timeout_sec=180,
        cfg=cfg,
    )
    if ds_ok and ds_content:
        return truncate(ds_content)

    log(f"[WARN] DeepSeek 文本问答不可用 code={code}，尝试切换至本地 Ollama 模型")
    try:
        fallback = _ollama_chat(text, system_prompt=system_prompt, config=cfg)
        if fallback:
            return truncate(f"（DeepSeek 暂不可用，已由本机 Ollama 回答）\n{fallback}")
    except Exception as exc:  # noqa: BLE001
        log(f"[ERROR] 本地 Ollama 模型调用失败 {exc}")

    gemini_reply = _gemini_chat(text, system_prompt=system_prompt, config=cfg)
    if gemini_reply:
        return truncate(f"（DeepSeek 与 Ollama 暂不可用，已降级由 Gemini 回答）\n{gemini_reply}")

    detail = err_detail if code != 0 else "DeepSeek、Ollama 与 Gemini 均无有效回复"
    return truncate(f"本地与云端模型服务暂时不可用：{detail}")


def _is_ping(stripped: str) -> bool:
    return stripped.lower() in PING_COMMANDS or stripped in PING_COMMANDS


def _is_doctor(stripped: str) -> bool:
    return any(key in stripped for key in DOCTOR_KEYWORDS)


def _is_quant(stripped: str) -> bool:
    return any(key in stripped for key in QUANT_KEYWORDS)


def _has_explicit_task_prefix(stripped: str) -> tuple[bool, str]:
    _, body, has_prefix = split_task_target(stripped)
    return has_prefix, body


def is_task_route(text: str) -> bool:
    """判断是否应走任务分派路由（外部执行器或本机 Antigravity）。"""
    stripped = text.strip()
    if not stripped:
        return False
    if _is_ping(stripped):
        return False
    if _has_explicit_memory_prefix(stripped)[0]:
        return False
    _, body, has_prefix = split_task_target(stripped)
    if has_prefix:
        return bool(body)
    lowered = stripped.lower()
    if any(kw in lowered for kw in TASK_ESCALATION_KEYWORDS):
        return True
    if _is_doctor(stripped) or _is_quant(stripped):
        return False
    if _NATURAL_TASK_INTENT_RE.search(stripped):
        return True
    return False


def classify_intent_with_llm(text: str, cfg: dict[str, Any] | None = None) -> tuple[str, str, str]:
    """用极速大模型做自然语言语义意图分类，返回 (route, target_hand, reason)。
    仅在未命中 ping/记忆/显式前缀/体检/量化 时调用；若网络/API失败则自动回退至本地规则匹配。
    """
    stripped = (text or "").strip()
    if not stripped:
        return "chat", "antigravity_brain", "empty"
    if _is_ping(stripped):
        return "ping", "antigravity_brain", "ping"
    if _has_explicit_memory_prefix(stripped)[0]:
        return "memory", "antigravity_brain", "memory_prefix"
    target_hand, parsed_body, has_prefix = split_task_target(stripped)
    if has_prefix:
        return ("task" if parsed_body else "chat"), target_hand, "explicit_prefix"
    if _is_doctor(stripped):
        return "doctor", "antigravity_brain", "doctor"
    if _is_quant(stripped):
        return "quant", "antigravity_brain", "quant"

    # 极短纯寒暄直接跳过 LLM 分类，零延迟走 chat
    if len(stripped) <= 6 and stripped.rstrip("？?！!。.") in ("你好", "在吗", "在不在", "哈喽", "hi", "hello", "好的", "收到", "谢谢", "嗯", "哦"):
        return "chat", "antigravity_brain", "short_greeting"

    config = cfg if cfg is not None else load_config()
    chat_backend = _resolve_chat_backend(config)
    recent_ctx = _read_recent_chat_turns(STATE_DIR / "chat_inbox.jsonl", limit=4)
    user_payload = f"{recent_ctx}\n\n【用户最新消息】\n{stripped}" if recent_ctx else f"【用户最新消息】\n{stripped}"
    try:
        raw = ""
        if chat_backend == "gemini":
            raw = _gemini_chat(user_payload, system_prompt=INTENT_CLASSIFIER_PROMPT, config=config)
            if not raw:
                ds_ok, ds_content, _, _ = _deepseek_chat_worker(
                    user_payload,
                    system_prompt=INTENT_CLASSIFIER_PROMPT,
                    timeout_sec=20,
                    cfg=config,
                )
                if ds_ok:
                    raw = ds_content
        else:
            ds_ok, ds_content, _, _ = _deepseek_chat_worker(
                user_payload,
                system_prompt=INTENT_CLASSIFIER_PROMPT,
                timeout_sec=20,
                cfg=config,
            )
            if ds_ok:
                raw = ds_content
            else:
                raw = _gemini_chat(user_payload, system_prompt=INTENT_CLASSIFIER_PROMPT, config=config)

        if raw:
            m = re.search(r"\{.*\}", raw, re.S)
            if m:
                data = json.loads(m.group(0))
                route = str(data.get("route") or "").strip().lower()
                hand = str(data.get("hand") or "antigravity_brain").strip().lower()
                reason = str(data.get("reason") or "llm").strip()[:40]
                if route in ("task", "chat"):
                    if hand not in ("antigravity_brain", "dsh", "trae", "workbuddy", "scripts"):
                        hand = "antigravity_brain"
                    return route, hand, f"llm:{reason}"
    except Exception as exc:  # noqa: BLE001
        log(f"[WARN] LLM 语义意图分类降级为本地规则匹配：{exc}")

    # 回退至已有正则/关键词规则
    if is_task_route(stripped):
        return "task", "antigravity_brain", "fallback_rule"
    return "chat", "antigravity_brain", "fallback_chat"


def detect_route(text: str) -> str:
    stripped = text.strip()
    if _is_ping(stripped):
        return "ping"
    if _has_explicit_memory_prefix(stripped)[0]:
        return "memory"
    has_prefix, _ = _has_explicit_task_prefix(stripped)
    if has_prefix or is_task_route(stripped):
        return "task"
    if _is_doctor(stripped):
        return "doctor"
    if _is_quant(stripped):
        return "quant"
    return "chat"


def slow_route_ack(text: str) -> str | None:
    """长耗时路由（任务/体检/量化）触发前先回 1 行即时确认，避免手机端干等。"""
    stripped = text.strip()
    if _is_ping(stripped) or _has_explicit_memory_prefix(stripped)[0]:
        return None
    target_hand, body, has_prefix = split_task_target(stripped)
    if has_prefix:
        if body:
            return f"已收到任务分派指令（目标执行器：{target_hand}），正在校验并生成工单…"
        return None
    if is_task_route(stripped):
        return f"已收到任务需求，正在登记台账并分派至 {target_hand}…"
    if _is_doctor(stripped):
        return "已收到体检指令，正在运行本机健康检查…"
    if _is_quant(stripped):
        return "已收到量化指令，正在生成最新日报…"
    return None


def route_message(
    text: str,
    sender: str,
    *,
    dry_run: bool = False,
    cfg: dict[str, Any] | None = None,
) -> str:
    stripped = text.strip()

    if _is_ping(stripped):
        return (
            f"pong · 飞书双向桥在线\n进程：{os.getpid()}\n时间：{now_text()}\n"
            "模式：手机飞书 <-> 本机智能体公司（长连接）"
        )
    has_mem_prefix, mem_body = _has_explicit_memory_prefix(stripped)
    if has_mem_prefix:
        return handle_memory_note(mem_body, config=cfg, dry_run=dry_run)

    target_hand, body, has_prefix = split_task_target(stripped)
    if has_prefix:
        if not body:
            return "任务正文为空。格式：任务：<正文> [风险：L1] [检查项：A;B]，或 交给dsh:/交给trae:/交给workbuddy:/交给脚本:/立项:<正文>"
        return handle_task(body, sender, dry_run=dry_run, cfg=cfg, target_hand=target_hand)
    if is_task_route(stripped):
        return handle_task(stripped, sender, dry_run=dry_run, cfg=cfg, target_hand=target_hand)
    if _is_doctor(stripped):
        return handle_doctor()
    if _is_quant(stripped):
        return handle_quant()
    return handle_chat(stripped, config=cfg)


# --------------------------------------------------------------------------- #
# 事件处理
# --------------------------------------------------------------------------- #
def process_event(event: dict[str, Any], cfg: dict[str, Any], *, dry_run: bool, seen: list[str]) -> None:
    if event.get("type") != EVENT_KEY:
        return
    message_id = str(event.get("message_id") or event.get("id") or "")
    if not message_id or message_id in seen:
        return
    seen.append(message_id)
    save_seen(seen)

    sender = str(event.get("sender_id") or "")
    if str(event.get("sender_type") or "") != "user":
        return  # 忽略机器人自己/其它应用的消息，防回环

    chat_id = str(event.get("chat_id") or "")
    raw_content = str(event.get("content") or "")
    # 自动剥离飞书群聊 @机器人 占位符（如 @_user_1 ），确保私聊与群聊 @ 均能精准识别
    text = re.sub(r"@_user_\d+\s*", "", raw_content).strip()
    if not chat_id or not text:
        return

    whitelist = allowed_open_ids(cfg)
    if whitelist and sender not in whitelist:
        log(f"[DENY] 非白名单发件人已拒绝 chat={chat_id[:10]}…")
        feishu_send(chat_id, "未授权发件人，已拒绝执行。", dry_run=dry_run)
        return

    preview = text.replace("\n", " ")[:60]
    log(f"[RECV] chat={chat_id[:10]}… len={len(text)} text={preview}")
    route, llm_hand, intent_reason = classify_intent_with_llm(text, cfg=cfg)
    log(f"[INTENT] route={route} hand={llm_hand} reason={intent_reason}")

    if route == "task":
        parsed_hand, parsed_body, has_prefix = split_task_target(text)
        effective_hand = parsed_hand if has_prefix else llm_hand
        task_body = parsed_body if has_prefix else text
        risk = _infer_task_risk(task_body)
        checklist = _extract(r"检查项\s*[:：]\s*(.+)", task_body)

        backend = _resolve_task_backend(cfg)
        is_ro_mode = backend == "relay_readonly"
        if (
            effective_hand == "antigravity_brain"
            and risk == "L1"
            and _sdk_worker_available(cfg)
            and not dry_run
            and (not is_ro_mode or _is_readonly_query(task_body))
        ):
            backend_name = _backend_display_name(backend)
            task_id = _create_sdk_ledger_task(task_body, risk, checklist, sender, cfg=cfg)
            if is_ro_mode:
                ack_text = (
                    f"已收到只读查询（任务号：{task_id or 'SDK'}），"
                    "正在安全只读检索本机进度（不修改任何文件），稍后发回结果…"
                )
            else:
                ack_text = (
                    f"任务已接收并启动 {backend_name} 执行（任务号：{task_id or 'SDK'}）\n"
                    f"目标：{_short_title(task_body, max_len=36)}"
                )
            ack_idem = f"{message_id}-ack" if message_id else ""
            ack_ok, _ = feishu_send(chat_id, ack_text, dry_run=dry_run, idem=ack_idem)
            log(f"[ACK-SDK] backend={backend_name} chat={chat_id[:10]}… task={task_id} read_only={is_ro_mode} ok={ack_ok}")
            worker_thread = threading.Thread(
                target=_run_sdk_task_background,
                kwargs={
                    "task_id": task_id,
                    "task_body": task_body,
                    "checklist": checklist,
                    "raw_text": text,
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "dry_run": dry_run,
                    "cfg": cfg,
                    "read_only": is_ro_mode,
                },
                daemon=True,
            )
            worker_thread.start()
            return

        # 非 SDK 直跑（如指定 DSH/Trae/WorkBuddy/Scripts 或 L2/L3 审批任务）直接走 handle_task
        ack_idem = f"{message_id}-ack" if message_id else ""
        ack_ok, _ = feishu_send(chat_id, f"已识别为任务（目标执行器：{effective_hand}），正在处理…", dry_run=dry_run, idem=ack_idem)
        log(f"[ACK] chat={chat_id[:10]}… hand={effective_hand} ok={ack_ok}")
        try:
            reply = handle_task(task_body, sender, dry_run=dry_run, cfg=cfg, target_hand=effective_hand)
        except Exception as exc:  # noqa: BLE001
            log(f"[ERROR] 任务处理异常 {exc}")
            reply = f"本机任务处理异常：{exc}"
        ok, _ = feishu_send(chat_id, reply, dry_run=dry_run, idem=message_id)
        log(f"[SENT] chat={chat_id[:10]}… ok={ok} chars={len(reply)}")
        append_chat_inbox(
            STATE_DIR,
            {
                "ts": now_text(),
                "message_id": message_id,
                "chat_id": chat_id,
                "route": "task",
                "user_text": text,
                "reply_text": reply,
            },
        )
        if not dry_run:
            record_memory_interaction(cfg, text, assistant_text=reply)
        return

    ack_text = slow_route_ack(text) if route in ("doctor", "quant") else None
    if ack_text:
        ack_idem = f"{message_id}-ack" if message_id else ""
        ack_ok, _ = feishu_send(chat_id, ack_text, dry_run=dry_run, idem=ack_idem)
        log(f"[ACK] chat={chat_id[:10]}… ok={ack_ok}")
    try:
        if route == "ping":
            reply = route_message("ping", sender, dry_run=dry_run, cfg=cfg)
        elif route == "memory":
            _, mem_body = _has_explicit_memory_prefix(text)
            reply = handle_memory_note(mem_body, config=cfg, dry_run=dry_run)
        elif route == "doctor":
            reply = handle_doctor()
        elif route == "quant":
            reply = handle_quant()
        else:
            reply = handle_chat(text, config=cfg)
    except Exception as exc:  # noqa: BLE001 - 单条消息失败不影响守护进程
        log(f"[ERROR] 路由异常 {exc}")
        reply = f"本机处理异常：{exc}"

    ok, _ = feishu_send(chat_id, reply, dry_run=dry_run, idem=message_id)
    log(f"[SENT] chat={chat_id[:10]}… ok={ok} chars={len(reply)}")
    append_chat_inbox(
        STATE_DIR,
        {
            "ts": now_text(),
            "message_id": message_id,
            "chat_id": chat_id,
            "route": route,
            "user_text": text,
            "reply_text": reply,
        },
    )
    if not dry_run and route != "ping":
        record_memory_interaction(cfg, text, assistant_text=reply)


# --------------------------------------------------------------------------- #
# 守护主循环
# --------------------------------------------------------------------------- #
def _signal_handler(signum, _frame) -> None:  # noqa: ANN001
    log(f"[STOP] 收到信号 {signum}，准备退出")
    _stop.set()
    with _child_lock:
        if _child and _child.poll() is None:
            try:
                _child.terminate()
            except Exception:
                pass


def consume_loop(cfg: dict[str, Any], *, dry_run: bool) -> int:
    global _child
    lark = resolve_lark_cli()
    cmd = [lark, "event", "consume", EVENT_KEY, "--as", "bot"]
    seen = load_seen()
    heartbeat = Heartbeat()
    heartbeat.start()
    backoff = 2

    try:
        while not _stop.is_set():
            log(f"[BUS] 启动事件总线：{' '.join(cmd)}")
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,  # 必须保持打开：lark-cli 把 stdin EOF 当作退出信号
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=CREATE_NO_WINDOW,
                )
            except Exception as exc:  # noqa: BLE001
                log(f"[ERROR] 无法启动 lark-cli：{exc}")
                heartbeat.last_error = str(exc)
                heartbeat.write()
                return 3

            with _child_lock:
                _child = proc

            pending: list[str] = []
            assert proc.stdout is not None
            for line in proc.stdout:
                if _stop.is_set():
                    break
                raw = line.strip()
                if not raw:
                    continue
                if raw.startswith("{"):
                    pending.append(raw)
                    try:
                        event = json.loads("\n".join(pending))
                    except json.JSONDecodeError:
                        if len(pending) > 300:
                            pending.clear()
                        continue
                    pending.clear()
                    heartbeat.events_total += 1
                    heartbeat.last_event_at = now_text()
                    heartbeat.write()
                    process_event(event, cfg, dry_run=dry_run, seen=seen)
                else:
                    pending.clear()
                    log(f"[BUS] {raw[:300]}")

            code = proc.wait()
            with _child_lock:
                _child = None
            if _stop.is_set():
                break
            log(f"[BUS] 事件总线退出 code={code}，{backoff}s 后重连")
            heartbeat.last_error = f"consumefail={code}"
            heartbeat.write()
            if _stop.wait(backoff):
                break
            backoff = min(backoff * 2, 60)
        return 0
    finally:
        heartbeat.stop()
        heartbeat.write()


# --------------------------------------------------------------------------- #
# 子命令
# --------------------------------------------------------------------------- #
def cmd_status() -> int:
    pid = read_pid()
    alive = pid_alive(pid)
    print(f"running={alive} pid={pid} log={LOG_PATH}")
    if HEARTBEAT_PATH.exists():
        try:
            hb = json.loads(HEARTBEAT_PATH.read_text(encoding="utf-8"))
            print(
                f"heartbeat: started={hb.get('started_at')} updated={hb.get('updated_at')} "
                f"events={hb.get('events_total')} last_event={hb.get('last_event_at')} "
                f"last_error={hb.get('last_error')}"
            )
        except json.JSONDecodeError:
            pass
    return 0 if alive else 1


def cmd_stop() -> int:
    pid = read_pid()
    if not pid_alive(pid):
        print("not running")
        return 0
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
            )
        else:
            os.kill(pid, signal.SIGTERM)
    except Exception as exc:  # noqa: BLE001
        print(f"stop failed: {exc}")
        return 2
    for _ in range(20):
        if not pid_alive(pid):
            break
        time.sleep(0.3)
    print(f"stopped pid={pid}")
    return 0


def cmd_self_test() -> int:
    results: list[tuple[str, bool, str]] = []

    cfg = load_config()
    whitelist = allowed_open_ids(cfg)
    results.append(("config", bool(cfg), f"字段数={len(cfg)}"))

    lark = resolve_lark_cli()
    code, out, err = run_cmd([lark, "--version"], timeout=30)
    results.append(("lark-cli", code == 0, (out or err).strip()[:60]))

    results.append(
        (
            "whitelist",
            len(whitelist) > 0,
            f"白名单人数={len(whitelist)}（内容不显示）",
        )
    )

    code, out, err = run_cmd([lark, "event", "consume", EVENT_KEY, "--as", "bot", "--dry-run"], timeout=60)
    ready = False
    if code == 0:
        try:
            data = json.loads(out)
            decision = (data.get("data") or {}).get("decision") or {}
            ready = decision.get("status") == "ready"
        except json.JSONDecodeError:
            ready = False
    results.append(("event_ready", ready, "im.message.receive_v1 长连接预检"))

    ok_all = True
    for name, ok, detail in results:
        ok_all = ok_all and ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    print("RESULT:", "PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


def cmd_simulate(text: str, sender: str, chat_id: str, dry_run: bool) -> int:
    cfg = load_config()
    if not sender:
        whitelist = allowed_open_ids(cfg)
        sender = next(iter(sorted(whitelist)), "")
    reply = route_message(text, sender, dry_run=dry_run, cfg=cfg)
    print("---- reply ----")
    print(reply)
    if chat_id:
        ok, detail = feishu_send(chat_id, reply, dry_run=dry_run, idem=f"sim-{int(time.time())}")
        print(f"---- send ok={ok} detail={detail} ----")
    return 0


def cmd_test_gemini() -> int:
    cfg = load_config()
    gcfg = _resolve_gemini_config(cfg)
    model = gcfg["flash_model"]
    proxy_url = _detect_clash_proxy(cfg, gcfg)
    proxy_label = f"clash({proxy_url})" if proxy_url else "direct"

    if not gcfg["enabled"]:
        print(f"model={model} proxy={proxy_label} latency_ms=0")
        print("[FAIL] Gemini 已在配置中禁用（gemini.enabled=false）")
        return 1
    if not gcfg["api_key"]:
        print(f"model={model} proxy={proxy_label} latency_ms=0")
        print("[FAIL] 未配置 Gemini API Key（请填写 company_config.local.json -> gemini.api_key 或设置 GEMINI_API_KEY）")
        return 1

    allowed, usage = _can_call_gemini(gcfg["daily_call_limit"])
    if not allowed:
        print(f"model={model} proxy={proxy_label} latency_ms=0")
        print(f"[FAIL] 今日调用次数已达上限（{usage.get('calls', 0)}/{gcfg['daily_call_limit']}）")
        return 1

    started = time.perf_counter()
    _record_gemini_call(model, gcfg)
    ok, reply, _, _, err_msg = _call_gemini_once(
        "请只回复：Gemini 连通正常",
        system_prompt="你是连通性测试接口，仅按指令输出简洁结果。",
        model=model,
        api_key=gcfg["api_key"],
        timeout_sec=gcfg["timeout_sec"],
        proxy_url=proxy_url,
    )
    latency_ms = round((time.perf_counter() - started) * 1000)
    if ok and reply:
        preview = _redact_secret(reply, gcfg["api_key"]).replace("\n", " ").strip()[:30]
        print(f"model={model} proxy={proxy_label} latency_ms={latency_ms}")
        print(f"reply_preview={preview}")
        print("[PASS] Gemini 连通测试成功")
        return 0

    print(f"model={model} proxy={proxy_label} latency_ms={latency_ms}")
    print(f"[FAIL] Gemini 连通测试失败：{err_msg}")
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="飞书 <-> 本机 双向桥")
    parser.add_argument("--dry-run", action="store_true", help="只处理不真正回发飞书")
    parser.add_argument("--status", action="store_true", help="查看运行状态")
    parser.add_argument("--stop", action="store_true", help="停止守护进程")
    parser.add_argument("--self-test", action="store_true", help="只读自检（配置/鉴权/事件预检）")
    parser.add_argument("--test-gemini", action="store_true", help="测试 Gemini API 连通性（不输出密钥）")
    parser.add_argument("--simulate", default="", help="模拟一条上行消息文本")
    parser.add_argument("--sender", default="", help="模拟发件人 open_id（默认白名单首个）")
    parser.add_argument("--chat-id", default="", help="模拟回发目标会话")
    return parser


def main() -> int:
    configure_stdio()
    args = build_parser().parse_args()

    if args.status:
        return cmd_status()
    if args.stop:
        return cmd_stop()
    if args.self_test:
        return cmd_self_test()
    if args.test_gemini:
        return cmd_test_gemini()
    if args.simulate:
        return cmd_simulate(args.simulate, args.sender, args.chat_id, args.dry_run)

    pid = read_pid()
    if pid and pid != os.getpid() and pid_alive(pid):
        log(f"[SKIP] 已有桥进程 pid={pid} 在运行")
        return 0

    cfg = load_config()
    if not allowed_open_ids(cfg):
        log("[WARN] allowed_feishu_open_ids 为空，将拒绝所有发件人")

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    PID_PATH.write_text(str(os.getpid()), encoding="utf-8")

    threading.Thread(target=_warm_ollama, daemon=True).start()

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    log(f"[START] feishu_bridge pid={os.getpid()} company={COMPANY_HOME} dry_run={args.dry_run}")
    try:
        return consume_loop(cfg, dry_run=args.dry_run)
    finally:
        if read_pid() == os.getpid():
            try:
                PID_PATH.unlink()
            except OSError:
                pass
        log("[EXIT] feishu_bridge 已退出")


if __name__ == "__main__":
    raise SystemExit(main())
