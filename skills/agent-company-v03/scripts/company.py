#!/usr/bin/env python3
"""Unified Zero-Black-Box Entry CLI for Agent Company OS (v0.5.0).

Pure Python standard library only.
Provides:
  1. `py company.py map [--query <keyword>] [--json]`
     Searchable, transparent catalog of every module in agent-company-os
     (name, command, purpose, inputs, outputs/state files, log path, cost tier).
  2. Clean pass-through subcommands forwarding directly to the core scripts:
     init, switch, ledger, dispatch, sweep, bus, feishu, notify,
     deepseek, ollama, scout, codify, doctor, self-test.
"""

from __future__ import annotations

import argparse
import json
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

TOOL_DIR = Path(__file__).resolve().parent

MODULE_MAP: list[dict[str, str]] = [
    {
        "name": "company.py",
        "command": "py company.py <map|init|switch|ledger|dispatch|sweep|bus|feishu|notify|deepseek|ollama|scout|codify|doctor|self-test>",
        "purpose": "统一零黑盒总入口与全局模块检索地图（支持 --query 关键词检索和子命令直通）",
        "inputs": "CLI 参数、各核心脚本目录",
        "outputs": "stdout 检索表 / JSON，或透传子命令退出码",
        "log_path": "stdout / stderr",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "entry cli map search transparent 入口 总控 地图 检索",
    },
    {
        "name": "init_company.py",
        "command": "py company.py init [--home PATH] [--brain ID] [--vault PATH] [--force]",
        "purpose": "一键初始化公司目录骨架、探测本机软件路径、生成脱敏本地配置、选定主脑并渲染三张看板",
        "inputs": "08_机房/配置/company_config.template.json、环境变量、本机软件路径",
        "outputs": "08_机房/配置/company_config.local.json、_同步/tasks_v03.json、三张状态看板",
        "log_path": "stdout / stderr",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "init setup bootstrap skeleton 初始化 建库 主脑",
    },
    {
        "name": "paths_util.py",
        "command": "import paths_util (共享库)",
        "purpose": "纯标准库动态路径解析（AGENT_COMPANY_HOME -> 脚本上推三级；Path.home()；自动识别 agent-company-os / plugin-vault）",
        "inputs": "AGENT_COMPANY_HOME、PLUGIN_VAULT_HOME、company_config.local.json",
        "outputs": "COMPANY_HOME、EXCHANGE_DIR、LEDGER_PATH、PLUGIN_VAULT_HOME 等路径常量",
        "log_path": "无（纯导入库）",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "path portable env home config 路径 可移植",
    },
    {
        "name": "hand_switch.py",
        "command": "py company.py switch <status|enable|disable|toggle|check|dispatch|set-primary|set-mode|add|remove>",
        "purpose": "brains/hands/channels 三池硬开关管理、主脑先开后关替换（min_active_brains>=1）、派单门禁与双看板渲染",
        "inputs": "08_机房/配置/company_config.local.json、--pool、成员 ID",
        "outputs": "原子写入 company_config.local.json、02_主脑/当前大脑与渠道状态看板.md、03_手/当前手开关状态看板.md",
        "log_path": "stdout / stderr（禁用手返回 exit 3，违反主脑铁律返回 exit 2）",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "switch brains hands channels gate primary mode 开关 三池 主脑 执行手 渠道",
    },
    {
        "name": "task_ledger.py",
        "command": "py company.py ledger <create|update|list|show|digest|delete|render>",
        "purpose": "唯一事实源任务账本（校验执行手开关，写入工单生命周期并自动重绘任务总看板）",
        "inputs": "_同步/tasks_v03.json、company_config.local.json、任务参数",
        "outputs": "_同步/tasks_v03.json、04_工作面/v0.3_任务总看板.md",
        "log_path": "stdout / stderr + _同步/tasks_v03.json history[]",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "ledger task board checklist history 账本 工单 看板",
    },
    {
        "name": "closed_loop_bus.py",
        "command": "py company.py <dispatch|sweep|bus install-task|bus status|bus --self-test>",
        "purpose": "确定性闭环总线：派单门禁+强制accepted卡、交换区回执幂等扫描转review+推delivered卡、20m SLA超时告警、计划任务自管理",
        "inputs": "_同步/tasks_v03.json、_同步/bus_seen.json、_交换区/*回执*.md / TASK-*.md、--pkg",
        "outputs": "_同步/bus_seen.json、_交换区/Antigravity-待验收/REVIEW-*.md、Windows 计划任务 AgentCompany_ClosedLoopBus_v04",
        "log_path": "stdout / stderr (--json) + tasks_v03.json history[]",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "bus dispatch sweep ack receipt sla cron install-task status 闭环 总线 派单 回执 巡检 计划任务",
    },
    {
        "name": "feishu_bridge.py",
        "command": "py company.py feishu <start|stop|restart|status|run|self-test|--simulate TEXT>",
        "purpose": "手机飞书长连接双向遥控桥（lark-cli WebSocket）：强白名单门禁、即时ACK、四路由分流（ping/任务/量化/体检/问答）与自管理启停",
        "inputs": "company_config.local.json (allowed_feishu_open_ids)、lark-cli im.message.receive_v1",
        "outputs": "飞书会话回复、_同步/feishu_bridge.pid、_同步/feishu_bridge_seen.json、_同步/feishu_bridge_heartbeat.json",
        "log_path": "08_机房/日志/feishu_bridge.log（自动脱敏）",
        "cost_tier": "Tier-0 路由 + Tier-1/2 问答兜底",
        "keywords": "feishu bridge websocket start stop restart status heartbeat lark 飞书 双向桥 长连接",
    },
    {
        "name": "feishu_notify.py",
        "command": "py company.py notify --event <accepted|approval|delivered|digest> --task-id ID --title TITLE ...",
        "purpose": "飞书群自定义机器人交互式卡片推送器（HMAC-SHA256 加签、L3 红色审批模板、--dry-run 离线验签）",
        "inputs": "company_config.local.json (feishu_webhook_url, feishu_secret) 或 CLI 参数",
        "outputs": "HTTP POST 至飞书 Webhook，或 stdout --dry-run 卡片 JSON",
        "log_path": "stdout / stderr",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "feishu notify card webhook hmac signature 飞书 卡片 推送 通知",
    },
    {
        "name": "deepseek_worker.py",
        "command": "py company.py deepseek --prompt '...' [--task-file PATH] [--context-files ...] [--dry-run] [--json]",
        "purpose": "DeepSeek 官方 API 直连执行手（受 hands.deepseek_api.enabled 门禁约束，自动密钥脱敏，支持 --dry-run）",
        "inputs": "DEEPSEEK_API_KEY 或 company_config.local.json deepseek.*、prompt/任务/上下文文件",
        "outputs": "stdout 文本/JSON 或 --out 指定文件",
        "log_path": "stdout / stderr（redact_secrets 脱敏）",
        "cost_tier": "Tier-2 (DeepSeek API)",
        "keywords": "deepseek api worker llm chat reasoner 执行手 问答",
    },
    {
        "name": "ollama_compress.py",
        "command": "py company.py ollama <--check | --file PATH | --text TEXT>",
        "purpose": "调用本机 Ollama（默认 qwen2.5:3b）预压缩长日志与文档，零云端额度消耗",
        "inputs": "company_config.local.json (ollama_endpoint, ollama_model)、长文本或日志文件",
        "outputs": "stdout 压缩摘要或服务健康 JSON",
        "log_path": "stdout / stderr",
        "cost_tier": "Tier-1 (Local Ollama, 0 cloud token)",
        "keywords": "ollama compress local llm qwen precompress 本地模型 压缩",
    },
    {
        "name": "github_scout.py",
        "command": "py company.py scout --query '...' [--limit N] [--json]",
        "purpose": "开工前四源检索（自动探测同级 agent-projects-library 的 89 项目清单与 42 技能 + agent-company-os 4 核心技能 + 本地工具 + gh search repos）",
        "inputs": "agent-projects-library/catalog/manifest.json、双仓 skills/*/SKILL.md、本地 v0.3、GitHub CLI",
        "outputs": "stdout 四源检索报告或 JSON",
        "log_path": "stdout / stderr",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "scout search github manifest skills library 检索 查重 搜索",
    },
    {
        "name": "codify_to_vault.py",
        "command": "py company.py codify --name KEBAB --description '...' --body-file PATH [--files ...] [--install-agy] [--commit] [--push]",
        "purpose": "完工后技能沉淀器：密钥/Webhook 正则拦截 -> 生成 SKILL.md 与 scripts/ -> 镜像同步 -> Git 提交推送",
        "inputs": "--name、--description、--body-file、--files",
        "outputs": "skills/<name>/SKILL.md、skills/README.md、~/.gemini 插件镜像、Git commit/push",
        "log_path": "stdout / stderr",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "codify skill package vault mirror git push 沉淀 打包 归档",
    },
    {
        "name": "company_doctor.ps1",
        "command": "py company.py doctor [-Full] [-FixMirror] [-Json]",
        "purpose": "6 项环境健康体检（配置安全基线、Clash/Antigravity/Ollama 在线状态、三池摘要、待接单队列、Git 与镜像哈希一致性、可选全量自检）",
        "inputs": "company_config.local.json、本地进程/端口、_交换区/Antigravity-待接单、镜像目录",
        "outputs": "stdout 体检简报或 JSON（不回显密钥明文）",
        "log_path": "stdout / stderr",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "doctor health check mirror clash ollama 体检 检测 诊断",
    },
    {
        "name": "run_self_test.ps1",
        "command": "py company.py self-test [--full]",
        "purpose": "默认运行 py_compile + closed_loop_bus --self-test；传 --full 运行 13 项隔离自检（含洁净室安装测试）",
        "inputs": "company_config.template.json、company_config.local.json、全量核心脚本",
        "outputs": "stdout PASS/FAIL 汇总（所有写操作均在临时目录隔离执行）",
        "log_path": "stdout / stderr",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "self-test test verify compile clean-room 自检 测试 校验",
    },
    {
        "name": "start_antigravity_task.ps1",
        "command": "powershell -NoProfile -ExecutionPolicy Bypass -File start_antigravity_task.ps1 -TaskText '...' [-Risk L1|L2|L3] [-SenderId ID] [-DryRun]",
        "purpose": "飞书上行任务接单器：白名单校验 -> 探活 Clash/Antigravity -> 登记账本 -> 直连 API 或写入待接单队列 -> 推 accepted 卡片",
        "inputs": "company_config.local.json、TaskText、Risk、SenderId、Checklist",
        "outputs": "_同步/tasks_v03.json、_交换区/Antigravity-待接单/TASK-*.md、飞书 accepted 卡片",
        "log_path": "stdout / stderr",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "feishu intake antigravity task queue dispatch 接单 上行 待接单",
    },
    {
        "name": "run_hidden.vbs",
        "command": "wscript.exe //B //Nologo run_hidden.vbs <script.ps1|script.py|cmd> [args...]",
        "purpose": "Windows 无弹窗后台隐藏启动器（SW_HIDE=0），供计划任务与守护进程静默拉起脚本",
        "inputs": "目标脚本路径与参数",
        "outputs": "零弹窗后台子进程",
        "log_path": "无",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "vbs hidden windowless background wscript 隐藏 无弹窗 后台",
    },
    {
        "name": "company_config.template.json",
        "command": "（配置文件模板 -> 初始化生成 08_机房/配置/company_config.local.json）",
        "purpose": "零凭据、全相对路径的三池默认配置模板（固化 claude_auto_enabled=false）",
        "inputs": "随仓库分发",
        "outputs": "供 init_company.py 生成本地 company_config.local.json",
        "log_path": "无",
        "cost_tier": "Config Template",
        "keywords": "config template json brains hands channels 配置 模板",
    },
    {
        "name": "overnight-watchdog (skill)",
        "command": "skills/overnight-watchdog/SKILL.md",
        "purpose": "过夜批处理看门狗与防活锁套件（Tier-0 进度/死循环探针、干预上限、KILL 熔断、清单缺项审计）",
        "inputs": "任务清单、执行日志、看门狗状态目录",
        "outputs": "看门狗心跳、断点续跑决策与 KILL 熔断状态",
        "log_path": "skills/overnight-watchdog/scripts/",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "watchdog overnight livelock kill manifest 看门狗 过夜 熔断",
    },
    {
        "name": "tier0-ops-suite (skill)",
        "command": "skills/tier0-ops-suite/SKILL.md",
        "purpose": "Tier-0 确定性运维套件（G2/G3 质量门禁预检、多仓 Git 状态巡检、交换区归档与超时检测）",
        "inputs": "本地 Git 仓库群、_交换区 目录",
        "outputs": "G2/G3 检查结果、多仓状态表、归档/超时报告",
        "log_path": "skills/tier0-ops-suite/scripts/",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "tier0 ops g2 g3 git fleet archiver 运维 门禁 归档",
    },
    {
        "name": "feishu-task-dispatch (skill)",
        "command": "skills/feishu-task-dispatch/SKILL.md",
        "purpose": "飞书指挥群三路由技能规范（任务派单、口语化三池开关切换、一键环境体检）",
        "inputs": "飞书指挥群白名单消息",
        "outputs": "调用 start_antigravity_task.ps1 / hand_switch.py / company_doctor.ps1",
        "log_path": "技能模板（无状态）",
        "cost_tier": "Tier-0 (0 token)",
        "keywords": "feishu dispatch skill routing alias 飞书 路由 口语化",
    },
]

PASSTHROUGH_PY: dict[str, tuple[str, list[str]]] = {
    "init": ("init_company.py", []),
    "switch": ("hand_switch.py", []),
    "ledger": ("task_ledger.py", []),
    "dispatch": ("closed_loop_bus.py", ["dispatch"]),
    "sweep": ("closed_loop_bus.py", ["sweep"]),
    "bus": ("closed_loop_bus.py", []),
    "feishu": ("feishu_bridge.py", []),
    "notify": ("feishu_notify.py", []),
    "deepseek": ("deepseek_worker.py", []),
    "ollama": ("ollama_compress.py", []),
    "scout": ("github_scout.py", []),
    "codify": ("codify_to_vault.py", []),
    "sync-github": ("sync_to_github.py", []),
}


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def filter_modules(query: str) -> list[dict[str, str]]:
    tokens = [tok.strip().lower() for tok in query.split() if tok.strip()]
    if not tokens:
        return list(MODULE_MAP)
    matched: list[dict[str, str]] = []
    for mod in MODULE_MAP:
        haystack = " ".join(mod.values()).lower()
        if all(tok in haystack for tok in tokens):
            matched.append(mod)
    return matched


def cmd_map(query: str, as_json: bool) -> int:
    items = filter_modules(query)
    if as_json:
        payload = {
            "total": len(MODULE_MAP),
            "matched": len(items),
            "query": query,
            "modules": items,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    header = f"Agent Company OS v0.5.0 Module Map ({len(items)}/{len(MODULE_MAP)})"
    if query:
        header += f" | query={query!r}"
    print("=" * 88)
    print(header)
    print("=" * 88)
    if not items:
        print("  (no matching modules)")
        return 0

    for idx, mod in enumerate(items, 1):
        print(f"[{idx:02d}] {mod['name']}  [{mod['cost_tier']}]")
        print(f"     Cmd    : {mod['command']}")
        print(f"     Purpose: {mod['purpose']}")
        print(f"     Inputs : {mod['inputs']}")
        print(f"     Outputs: {mod['outputs']}")
        print(f"     Log    : {mod['log_path']}")
    return 0


def run_subprocess(cmd: list[str]) -> int:
    try:
        proc = subprocess.run(cmd)
        return proc.returncode
    except FileNotFoundError as exc:
        print(f"ERROR: executable not found: {exc}", file=sys.stderr)
        return 127


def run_py_compile_all() -> tuple[bool, list[str]]:
    errors: list[str] = []
    py_files = sorted(TOOL_DIR.glob("*.py"), key=lambda p: p.name.lower())
    for py_file in py_files:
        try:
            py_compile.compile(str(py_file), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"{py_file.name}: {exc}")
    return (len(errors) == 0), errors


def cmd_doctor(rest: list[str]) -> int:
    ps = shutil.which("powershell") or "powershell"
    script = TOOL_DIR / "company_doctor.ps1"
    return run_subprocess([ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *rest])


def cmd_self_test(rest: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="company.py self-test", description="Run Agent Company OS self-tests")
    parser.add_argument("--full", action="store_true", help="Run full 13-test PowerShell suite (run_self_test.ps1)")
    args = parser.parse_args(rest)

    ok_compile, compile_errors = run_py_compile_all()
    py_count = len(list(TOOL_DIR.glob("*.py")))
    if not ok_compile:
        for err in compile_errors:
            print(f"[FAIL] py_compile: {err}", file=sys.stderr)
        return 1
    print(f"[PASS] py_compile: {py_count} Python files compiled cleanly")

    if args.full:
        ps = shutil.which("powershell") or "powershell"
        script = TOOL_DIR / "run_self_test.ps1"
        return run_subprocess([ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)])

    bus_script = TOOL_DIR / "closed_loop_bus.py"
    return run_subprocess([sys.executable, "-B", str(bus_script), "--self-test"])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="company.py",
        description="Agent Company OS v0.5.0 — Unified Zero-Black-Box CLI",
        epilog=(
            "Pass-through subcommands:\n"
            "  init | switch | ledger | dispatch | sweep | bus | feishu |\n"
            "  notify | deepseek | ollama | scout | codify | sync-github | doctor | self-test\n"
            "Example: py company.py map --query feishu"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=False)
    p_map = sub.add_parser("map", help="Searchable table of all modules, inputs, outputs, logs & cost tiers")
    p_map.add_argument("--query", default="", help="Keyword filter across all module metadata")
    p_map.add_argument("--json", action="store_true", help="Output JSON")
    return parser


def main() -> int:
    configure_stdio()
    if len(sys.argv) >= 2:
        cmd_name = sys.argv[1]
        rest = sys.argv[2:]
        if cmd_name in PASSTHROUGH_PY:
            script_name, prefix_args = PASSTHROUGH_PY[cmd_name]
            target = TOOL_DIR / script_name
            return run_subprocess([sys.executable, "-B", str(target), *prefix_args, *rest])
        if cmd_name == "doctor":
            return cmd_doctor(rest)
        if cmd_name == "self-test":
            return cmd_self_test(rest)

    parser = build_parser()
    args = parser.parse_args()
    if args.command == "map":
        return cmd_map(args.query, args.json)

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
