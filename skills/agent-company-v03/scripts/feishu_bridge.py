#!/usr/bin/env python3
"""feishu_bridge.py — 手机飞书 <-> 本机智能体公司 双向桥（v0.4）

实现方式（方案 A，零新增密钥）：
  - 复用本机已授权的 lark-cli 机器人身份（长连接 WebSocket 事件总线），
    消费 ``im.message.receive_v1`` 实时接收白名单用户发来的私聊/群聊文本；
  - 按三条路由分流：
      1) ``任务：...``           -> start_antigravity_task.ps1 派单
      2) 含 量化/行情/日报       -> 个人量化系统 cli.py report --sector cn_etf
      3) 含 体检/检测一下/检查状态 -> company_doctor.ps1
      4) 其它                    -> deepseek_worker.py 轻问答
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
import subprocess
import sys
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

EVENT_KEY = "im.message.receive_v1"
DEFAULT_SYSTEM_PROMPT = (
    "你是个人智能体公司的值班助理。回答简洁、中文、可直接执行；"
    "不要输出任何密钥、令牌或内部配置；涉及高风险操作先给出确认建议。"
)
MAX_REPLY_CHARS = 3500
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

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
    text = re.sub(r"(?i)(app_secret|webhook|api_key|token)\s*[=:]\s*\S+", r"\1=***", text)
    text = re.sub(r"(?i)api key:\s*\S+", "api key: ***", text)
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


def run_cmd(args: list[str], timeout: int, cwd: Path | None = None) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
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
    except Exception as exc:  # noqa: BLE001 - 守护进程需吞掉异常并记录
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


def handle_task(body: str, sender: str, *, dry_run: bool = False) -> str:
    risk = _extract(r"(?:风险|risk)\s*[:：]\s*(L[1-3])", body).upper() or "L1"
    checklist = _extract(r"检查项\s*[:：]\s*(.+)", body)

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
        return truncate("[DRY-RUN] 派单链路校验通过（未写入正式台账）：\n" + combined[-1200:])
    if code == 0 and task_id:
        mode = "Antigravity 本地直连" if "antigravity-api" in combined else "本地待接单队列"
        return truncate(
            f"已派单\n任务号：{task_id}\n风险：{risk}\n派发：{mode}\n"
            f"发件人校验：通过\n\n本机主脑已接手，进度会以卡片/回执形式同步。"
        )
    log(f"[ERROR] 派单失败 code={code} out={combined[:300]}")
    return truncate(f"派单失败（exit={code}）\n{combined[-1200:] or '无输出'}")


def resolve_system_prompt(cfg: dict[str, Any] | None = None) -> str:
    data = cfg if cfg is not None else load_config()
    custom = str(data.get("feishu_bridge_system_prompt") or "").strip()
    return custom or DEFAULT_SYSTEM_PROMPT


def resolve_quant_dir(cfg: dict[str, Any] | None = None) -> Path | None:
    env_dir = os.environ.get("QUANT_SYSTEM_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    data = cfg if cfg is not None else load_config()
    configured = str(data.get("quant_project_dir") or "").strip()
    if not configured:
        return None
    return paths_util.resolve_company_path(configured)


def handle_quant() -> str:
    quant_dir = resolve_quant_dir()
    if quant_dir is None:
        return (
            "量化系统未配置：请在 company_config.local.json 中设置 quant_project_dir"
            "（或环境变量 QUANT_SYSTEM_DIR），目录下需包含 cli.py。"
        )
    cli = quant_dir / "cli.py"
    if not cli.exists():
        return f"量化系统未找到：{cli}"
    code, out, err = run_cmd(
        [resolve_py(), str(cli), "report", "--sector", "cn_etf", "--json"],
        timeout=600,
        cwd=quant_dir,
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


def _ollama_chat(prompt: str) -> str:
    """DeepSeek 不可用时的本机兜底：调用 Ollama /api/generate。"""
    cfg = load_config()
    endpoint = str(cfg.get("ollama_endpoint") or "http://127.0.0.1:11434").rstrip("/")
    model = str(cfg.get("ollama_model") or "qwen2.5:3b")
    system_prompt = resolve_system_prompt(cfg)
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
    """后台预热本机模型，避免手机端第一条消息苦苦等待冷加载。"""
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


def handle_chat(text: str) -> str:
    worker = TOOL_DIR / "deepseek_worker.py"
    system_prompt = resolve_system_prompt()
    code, out, err = run_cmd(
        [
            resolve_py(),
            str(worker),
            "--prompt",
            text,
            "--system",
            system_prompt,
            "--json",
        ],
        timeout=300,
    )
    content = ""
    if code == 0:
        try:
            payload = json.loads(out)
            if payload.get("ok"):
                content = str(payload.get("content") or "").strip()
        except json.JSONDecodeError:
            content = ""
    if content:
        return truncate(content)

    # DeepSeek 直连不可用（欠费/密钥失效/超时）时，退回本机 Ollama，保证手机侧始终有回应
    log(f"[WARN] DeepSeek 轻问答不可用 code={code}，尝试本机 Ollama 兜底")
    try:
        fallback = _ollama_chat(text)
        if fallback:
            return truncate(f"（DeepSeek 暂不可用，已由本机 Ollama 回答）\n{fallback}")
    except Exception as exc:  # noqa: BLE001
        log(f"[ERROR] Ollama 兜底失败 {exc}")

    detail = (err or out)[-500:] if code != 0 else "DeepSeek 与 Ollama 均无有效回复"
    return truncate(f"本机大脑暂时不可用：{detail}")


def slow_route_ack(text: str) -> str | None:
    """长耗时路由（任务/体检/量化）触发前先回 1 行即时确认，避免手机端干等。"""
    stripped = text.strip()
    if stripped.startswith(("任务：", "任务:")):
        body = stripped.split("：", 1)[1] if "：" in stripped else stripped.split(":", 1)[1]
        if body.strip():
            return "已收到任务指令，正在校验并派单处理…"
        return None
    if any(key in stripped for key in ("体检", "检测一下", "系统体检", "检查状态")):
        return "已收到体检指令，正在运行本机健康检查…"
    if any(key in stripped for key in ("量化", "行情", "日报")):
        return "已收到量化指令，正在生成最新日报…"
    return None


def route_message(text: str, sender: str, *, dry_run: bool = False) -> str:
    stripped = text.strip()
    lowered = stripped.lower()

    if lowered in {"ping", "/ping"} or stripped in {"自测", "桥接自测"}:
        return (
            f"pong · 飞书双向桥在线\n进程：{os.getpid()}\n时间：{now_text()}\n"
            "模式：手机飞书 <-> 本机智能体公司（长连接）"
        )
    if stripped.startswith(("任务：", "任务:")):
        body = stripped.split("：", 1)[1] if "：" in stripped else stripped.split(":", 1)[1]
        if not body.strip():
            return "任务正文为空。格式：任务：<正文> [风险：L1] [检查项：A;B]"
        return handle_task(body.strip(), sender, dry_run=dry_run)
    if any(key in stripped for key in ("体检", "检测一下", "系统体检", "检查状态")):
        return handle_doctor()
    if any(key in stripped for key in ("量化", "行情", "日报")):
        return handle_quant()
    return handle_chat(stripped)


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
    text = str(event.get("content") or "").strip()
    if not chat_id or not text:
        return

    whitelist = allowed_open_ids(cfg)
    if not whitelist or sender not in whitelist:
        log(f"[DENY] 非白名单或空白名单发件人已拒绝 chat={chat_id[:10]}…")
        feishu_send(chat_id, "未授权发件人，已拒绝执行。", dry_run=dry_run)
        return

    preview = text.replace("\n", " ")[:60]
    log(f"[RECV] chat={chat_id[:10]}… len={len(text)} text={preview}")
    ack_text = slow_route_ack(text)
    if ack_text:
        ack_idem = f"{message_id}-ack" if message_id else ""
        ack_ok, _ = feishu_send(chat_id, ack_text, dry_run=dry_run, idem=ack_idem)
        log(f"[ACK] chat={chat_id[:10]}… ok={ack_ok}")
    try:
        reply = route_message(text, sender, dry_run=dry_run)
    except Exception as exc:  # noqa: BLE001 - 单条消息失败不影响守护进程
        log(f"[ERROR] 路由异常 {exc}")
        reply = f"本机处理异常：{exc}"

    ok, _ = feishu_send(chat_id, reply, dry_run=dry_run, idem=message_id)
    log(f"[SENT] chat={chat_id[:10]}… ok={ok} chars={len(reply)}")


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
def _read_heartbeat() -> dict[str, Any] | None:
    if not HEARTBEAT_PATH.exists():
        return None
    try:
        data = json.loads(HEARTBEAT_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def cmd_status(*, as_json: bool = False) -> int:
    pid = read_pid()
    alive = pid_alive(pid)
    hb = _read_heartbeat()
    if as_json:
        payload = {
            "running": alive,
            "pid": pid,
            "pid_path": str(PID_PATH),
            "heartbeat_path": str(HEARTBEAT_PATH),
            "log_path": str(LOG_PATH),
            "heartbeat": hb,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if alive else 1

    print(f"running={alive} pid={pid} log={LOG_PATH}")
    if hb:
        print(
            f"heartbeat: started={hb.get('started_at')} updated={hb.get('updated_at')} "
            f"events={hb.get('events_total')} last_event={hb.get('last_event_at')} "
            f"last_error={hb.get('last_error')}"
        )
    return 0 if alive else 1


def _resolve_pythonw() -> Path | None:
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    if candidate.exists():
        return candidate
    return None


def cmd_start(*, dry_run: bool = False) -> int:
    pid = read_pid()
    if pid and pid_alive(pid):
        print(f"[OK] 飞书桥已在运行 (pid={pid})")
        return cmd_status()

    bridge_path = Path(__file__).resolve()
    extra_args = ["--dry-run"] if dry_run else []

    if os.name == "nt":
        pythonw = _resolve_pythonw()
        vbs_path = TOOL_DIR / "run_hidden.vbs"
        detached_flags = CREATE_NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        if pythonw is not None:
            subprocess.Popen(
                [str(pythonw), str(bridge_path), *extra_args],
                cwd=str(TOOL_DIR),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=detached_flags,
                close_fds=True,
            )
        elif vbs_path.exists():
            subprocess.Popen(
                ["wscript.exe", "//B", "//Nologo", str(vbs_path), sys.executable, str(bridge_path), *extra_args],
                cwd=str(TOOL_DIR),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=detached_flags,
                close_fds=True,
            )
        else:
            subprocess.Popen(
                [sys.executable, str(bridge_path), *extra_args],
                cwd=str(TOOL_DIR),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=detached_flags,
                close_fds=True,
            )
    else:
        subprocess.Popen(
            [sys.executable, str(bridge_path), *extra_args],
            cwd=str(TOOL_DIR),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )

    for _ in range(20):
        time.sleep(0.5)
        new_pid = read_pid()
        if new_pid and pid_alive(new_pid):
            print("[OK] 飞书桥已启动（后台无窗口）")
            return cmd_status()

    print(f"[FAIL] 飞书桥启动超时，请查看 {LOG_PATH}", file=sys.stderr)
    return 1


def cmd_restart(*, dry_run: bool = False) -> int:
    cmd_stop()
    time.sleep(1.0)
    return cmd_start(dry_run=dry_run)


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
    reply = route_message(text, sender, dry_run=dry_run)
    print("---- reply ----")
    print(reply)
    if chat_id:
        ok, detail = feishu_send(chat_id, reply, dry_run=dry_run, idem=f"sim-{int(time.time())}")
        print(f"---- send ok={ok} detail={detail} ----")
    return 0


def build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS, help="只处理不真正回发飞书")
    shared.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")

    parser = argparse.ArgumentParser(description="飞书 <-> 本机 双向桥")
    parser.add_argument("--dry-run", action="store_true", help="只处理不真正回发飞书")
    parser.add_argument("--json", action="store_true", help="JSON 格式输出（用于 status）")
    parser.add_argument("--status", action="store_true", help="查看运行状态")
    parser.add_argument("--stop", action="store_true", help="停止守护进程")
    parser.add_argument("--self-test", action="store_true", help="只读自检（配置/鉴权/事件预检）")
    parser.add_argument("--simulate", default="", help="模拟一条上行消息文本")
    parser.add_argument("--sender", default="", help="模拟发件人 open_id（默认白名单首个）")
    parser.add_argument("--chat-id", default="", help="模拟回发目标会话")

    sub = parser.add_subparsers(dest="command", required=False)
    sub.add_parser("start", parents=[shared], help="后台无窗口启动飞书双向桥")
    sub.add_parser("stop", help="停止飞书双向桥守护进程")
    sub.add_parser("restart", parents=[shared], help="重启飞书双向桥守护进程")
    sub.add_parser("status", parents=[shared], help="查看运行状态与心跳 JSON")
    sub.add_parser("run", parents=[shared], help="前台运行飞书双向桥主循环（默认行为）")
    sub.add_parser("self-test", help="只读自检（配置/鉴权/事件预检）")
    return parser


def main() -> int:
    configure_stdio()
    args = build_parser().parse_args()
    as_json = bool(getattr(args, "json", False))
    dry_run = bool(getattr(args, "dry_run", False))
    cmd = getattr(args, "command", None)

    if args.status or cmd == "status":
        return cmd_status(as_json=as_json)
    if args.stop or cmd == "stop":
        return cmd_stop()
    if cmd == "start":
        return cmd_start(dry_run=dry_run)
    if cmd == "restart":
        return cmd_restart(dry_run=dry_run)
    if args.self_test or cmd == "self-test":
        return cmd_self_test()
    if args.simulate:
        return cmd_simulate(args.simulate, args.sender, args.chat_id, dry_run)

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

    log(f"[START] feishu_bridge pid={os.getpid()} company={COMPANY_HOME} dry_run={dry_run}")
    try:
        return consume_loop(cfg, dry_run=dry_run)
    finally:
        if read_pid() == os.getpid():
            try:
                PID_PATH.unlink()
            except OSError:
                pass
        log("[EXIT] feishu_bridge 已退出")


if __name__ == "__main__":
    raise SystemExit(main())
