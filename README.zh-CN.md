<div align="center">

# Agent Company OS

[English](README.md) | **简体中文**

个人多智能体公司编排系统（`un314/agent-company-os`，**v0.5.0**）

基于「大脑 / 执行手 / 渠道」三池解耦架构，提供零黑盒统一总入口（`company.py`）、确定性闭环总线、手机飞书双向桥与 100% Python 标准库核心底座。

[![Version](https://img.shields.io/badge/version-v0.5.0-blue.svg)](https://github.com/un314/agent-company-os)
[![Self-Test](https://img.shields.io/badge/self--test-13%2F13%20PASS-brightgreen.svg)](#五快速上手)
[![Zero Dependencies](https://img.shields.io/badge/Python-stdlib%20only-informational.svg)](#四仓库结构与核心模块)
[![License](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange.svg)](#八开源许可与商业授权)

</div>

---

## 一、项目简介

同时使用多个 AI 工具（Google Antigravity / Gemini、Claude、ChatGPT、DeepSeek、字节 Trae、腾讯 WorkBuddy、本地 Ollama 等）时，常见四类工程痛点：

1. **算力错配**：将检索、环境体检、回执巡检、格式化等确定性任务交给高成本旗舰模型处理。
2. **厂商与路径耦合**：工作流强绑定单一模型或本机硬编码路径，更换主力模型或迁移设备后难以复用。
3. **跨端协同割裂**：移动端（如飞书）下发任务与本机自动执行之间缺少统一的任务账本、回执闭环与权限门禁。
4. **薄封装与黑盒膨胀**：重复的薄包装脚本分散在各处，导致触发链条、状态文件与审计日志不够直观。

**Agent Company OS（v0.5.0）** 已将原有 7 个冗余薄封装脚本彻底折叠进核心 Python 模块，精简为 `skills/agent-company-v03/scripts/` 下的 **16 个零冗余核心模块**（另附配置模板），并通过单一总入口 **`py company.py map`** 实现全链路 100% 可检索、零黑盒透明运行。

> **姊妹仓库 —— 通用技能与开源项目资产库**：  
> 原 42 个通用可复用技能与 89 个开源项目索引清单（`catalog/manifest.json`）已迁出至姊妹仓库 **[un314/agent-projects-library](https://github.com/un314/agent-projects-library)**。`github_scout.py` 会自动探测同级 `agent-projects-library` 与本仓 `agent-company-os`（4 个核心公司技能），在开工前无缝完成四源检索。

---

## 二、核心架构：三池解耦（Brains × Hands × Channels）

```mermaid
flowchart TD
    User["使用者（移动端飞书 / 本地终端）"] --> Channel["渠道池 Channels<br/>飞书指挥群 · 本地交换区 · GitHub 台账 · 预留企微/ClawChat/Slack"]
    Channel --> Brain["主大脑池 Brains（可替换 / 可增减 / min_active_brains >= 1）<br/>single 单脑 · dual_review 双脑互审 · council 多脑议会<br/>支持 Google Gemini / Claude / ChatGPT / DeepSeek-R1 / Grok"]

    Brain -->|"开工前检索（Search-First）"| Scout["四源检索（py company.py scout）<br/>agent-projects-library（89 项目 + 42 技能）+ agent-company-os（4 技能）+ 本地脚本 + GitHub"]
    Scout -->|"任务拆解 + 验收清单"| Hands{"按最低成本阶梯派发（Hands 执行手池）"}

    Hands -->|"确定性脚本（Tier 0）"| H1["本地脚本（company.py / 总线 / 账本 / 体检 / 推卡）"]
    Hands -->|"本地预压缩（Tier 1）"| H2["本机 Ollama（日志浓缩 / 初筛 / 问答兜底）"]
    Hands -->|"字节生态"| H3["字节 Trae CN（飞书收发 / 批量执行）"]
    Hands -->|"轻量模型"| H4["快速模型（Flash / Hydrogen）"]
    Hands -->|"插件管线 / 直连 API"| H5["DSH 工作台与 DeepSeek API 执行手"]
    Hands -->|"腾讯生态"| H6["腾讯 WorkBuddy（微信与腾讯办公，可随时开关）"]

    H1 & H2 & H3 & H4 & H5 & H6 --> Gate["G3 验收门 + 13 项自动自检<br/>零明文密钥校验 · 禁用手硬拦截"]
    Gate -->|"交付通知"| Channel
    Gate -->|"通过三次复用门槛"| Vault["经验沉淀（py company.py codify）<br/>自动脱敏 → 打包为 SKILL.md → 归档至 GitHub"]
```

---

## 三、核心能力

* **零黑盒统一总入口（`company.py`）**：
  * `py company.py map [--query <关键词>] [--json]`：按名称、命令、用途、输入、输出/状态文件、日志路径与成本阶梯，检索系统内全部模块。
  * 子命令直通透传：`init`、`switch`、`ledger`、`dispatch`、`sweep`、`bus`、`feishu`、`notify`、`deepseek`、`ollama`、`scout`、`codify`、`doctor`、`self-test`。
* **可替换多脑池（`brains`）**：不绑定单一厂商。内置 `google_gemini`、`claude_brain`、`openai_codex`、`deepseek_r1`、`grok_brain` 并支持自定义扩展；底层强制 `min_active_brains >= 1`，支持随时切换主脑，或在 `single`、`dual_review`（双脑互审）、`council`（多脑议会）模式间切换。
* **执行手硬开关与派单门禁（`hands`）**：统一纳管本地脚本、Ollama、字节 Trae、腾讯 WorkBuddy、DSH 工作台、DeepSeek API 与轻量模型。任一执行手关闭后，`hand_switch.py`、`task_ledger.py` 与 `closed_loop_bus.py` 在底层硬拦截（exit `3`）。
* **自管理闭环总线（`closed_loop_bus.py`）**（详见 **[docs/CLOSED_LOOP_ARCHITECTURE.md](docs/CLOSED_LOOP_ARCHITECTURE.md)**）：
  * `dispatch`：校验禁用手与 `--pkg` 工单文件存在 -> 写入 `queued` 账本 -> 强制发送 `accepted` 飞书接单卡。
  * `sweep`：基于 `bus_seen.json`（`mtime_ns + size`）幂等扫描交换区回执 -> 自动推进账本至 `review` -> 生成 `REVIEW-*.md` 并推 `delivered` 交付卡 -> 20 分钟 SLA 超时告警（60 分钟冷却）。
  * `install-task` 与 `status`：直接注册/卸载隐藏 Windows 计划任务 `AgentCompany_ClosedLoopBus_v04`（每 2 分钟经 `wscript.exe //B //Nologo run_hidden.vbs py closed_loop_bus.py sweep` 静默运行，支持 `--dry-run`），并查询任务与 `bus_seen.json` 状态。
* **自管理手机飞书双向桥（`feishu_bridge.py`）**：
  * 基于 `lark-cli` 长连接（`im.message.receive_v1`），强制 `allowed_feishu_open_ids` 白名单、长耗时即时 ACK、四路由分流（`ping` / 任务 / 量化 / 体检 / DeepSeek 问答 + 本机 Ollama 兜底）。
  * 原生内置 `start` / `stop` / `restart` / `status` / `run` / `self-test` 子命令（通过 `pythonw.exe` / `run_hidden.vbs` 无窗口后台驻留，维护 `_同步/feishu_bridge.pid` 与心跳 JSON）。
* **检索—沉淀闭环**：`github_scout.py` 自动联动检索同级 `agent-projects-library`（89 个项目 + 42 个技能）与本仓 `agent-company-os`（4 个核心技能）、本地工具和 GitHub；`codify_to_vault.py` 内置密钥/Webhook 正则拦截并同步至技能库。
* **跨机可移植与洁净室校验**：无硬编码用户名或盘符，已通过空目录洁净室测试（Test 13）。

### 关联仓库与核心文档

* **[un314/agent-projects-library](https://github.com/un314/agent-projects-library)** — 姊妹资产仓库，独立沉淀 **89 个开源项目索引（`catalog/manifest.json`）**、**42 个通用技能（`skills/`）** 与 **18 份实战案例精读**。
* **[un314/relationship-memory](https://github.com/un314/relationship-memory)** — 基于 Node.js 24 内置 SQLite 的独立情感记忆与关系状态内核（刻意分仓，避免高频工程日志导致情感模型过拟合）。
* **[docs/CLOSED_LOOP_ARCHITECTURE.md](docs/CLOSED_LOOP_ARCHITECTURE.md)** — 零黑盒组件触发、输入输出、状态、审计日志与兜底矩阵。
* **[docs/MEMORY_BRIDGE.md](docs/MEMORY_BRIDGE.md)** — 工作流工单（`05_工单`）与记忆交接（`handoffs`）的唯一事实源边界协议。
* **[docs/ABSORBED_PATTERNS.md](docs/ABSORBED_PATTERNS.md)** — 吸收的过夜看门狗防活锁、多脑对抗终审、`KILL` 熔断及桌面/安卓操控规范与出处。

---

## 四、仓库结构与核心模块

### 4.1 仓库顶层结构

| 路径 | 类型 | 说明 |
| :--- | :--- | :--- |
| `skills/agent-company-v03/` | 核心底座 | 个人智能体公司 OS 底座（`company.py` + 15 个零冗余核心模块 + 配置模板） |
| `skills/overnight-watchdog/` | 核心技能 | 过夜批处理看门狗与防活锁套件（进度探针、干预上限、`KILL` 熔断） |
| `skills/tier0-ops-suite/` | 核心技能 | Tier-0 确定性运维套件（G2/G3 质量门禁、多仓 Git 状态、交换区归档巡检） |
| `skills/feishu-task-dispatch/` | 核心技能 | 飞书指挥群三路由技能模板（任务派单、口语化三池切换、环境体检） |
| `docs/` | 架构文档 | `CLOSED_LOOP_ARCHITECTURE.md`、`MEMORY_BRIDGE.md`、`ABSORBED_PATTERNS.md` |
| `scripts/` | 仓库运维 | `fetch-project.ps1`、`fetch-skill.ps1`、`sync-skills.ps1` 等按需拉取工具 |

### 4.2 零冗余核心模块清单（`skills/agent-company-v03/scripts/`）

通过 `company.py` 统一纳管以下 16 个核心模块（另附配置模板 `company_config.template.json`）：

| 文件 | 入口命令 | 运行依赖 | 职责 |
| :--- | :--- | :--- | :--- |
| `company.py` | `py company.py map` | Python 标准库 | 统一零黑盒总入口与全模块可检索地图（支持 `--query` / `--json` 及子命令透传） |
| `init_company.py` | `py company.py init` | Python 标准库 | 初始化目录骨架、探测本机软件路径、生成脱敏本地配置、指定主脑并渲染看板 |
| `paths_util.py` | 共享模块 | Python 标准库 | 动态路径解析（`AGENT_COMPANY_HOME` -> 脚本上推三级 -> `Path.home()`，无硬编码） |
| `hand_switch.py` | `py company.py switch` | Python 标准库 | 管理 `brains` / `hands` / `channels` 三池开关、主脑替换（`min_active_brains >= 1`）、门禁与看板 |
| `task_ledger.py` | `py company.py ledger` | Python 标准库 | 唯一事实源任务账本（`_同步/tasks_v03.json`），拦截禁用手并重绘任务总看板 |
| `closed_loop_bus.py` | `dispatch` / `sweep` / `bus` | Python 标准库 | 确定性闭环总线（`dispatch`、`sweep`、`install-task`、`status`、`--self-test`） |
| `feishu_bridge.py` | `py company.py feishu` | Python 标准库 + `lark-cli` | 自管理飞书长连接双向桥（`start` / `stop` / `restart` / `status` / `run` / `self-test` / `--simulate`） |
| `feishu_notify.py` | `py company.py notify` | Python 标准库 | 飞书交互卡片推送器（`accepted` / `approval` / `delivered` / `digest`、HMAC-SHA256 加签、`--dry-run`） |
| `deepseek_worker.py` | `py company.py deepseek` | Python 标准库 | DeepSeek 直连执行手，受 `hands.deepseek_api.enabled` 门禁约束，内置密钥脱敏 |
| `ollama_compress.py` | `py company.py ollama` | Python 标准库 | 调用本机 Ollama（`qwen2.5:3b`）预压缩长日志与文档，零云端额度消耗 |
| `github_scout.py` | `py company.py scout` | Python 标准库 + `gh` | 四源检索（同级 `agent-projects-library` 89 项目 + 42 技能、本仓 4 核心技能、本地工具、GitHub） |
| `codify_to_vault.py` | `py company.py codify` | Python 标准库 | 打包并推送技能至技能库，内置密钥/Webhook 正则拦截与镜像同步 |
| `company_doctor.ps1` | `py company.py doctor` | PowerShell 5.1 | 6 项环境健康体检（配置基线、进程在线、三池状态、队列积压、镜像哈希、支持 `-Full`） |
| `run_self_test.ps1` | `py company.py self-test --full` | PowerShell 5.1 | 13 项端到端自动化自检（防密钥泄露、防断脑、禁用手拦截、空目录洁净室测试） |
| `start_antigravity_task.ps1` | 飞书上行接单 | PowerShell 5.1 | 白名单校验 -> 探活代理与客户端 -> 登记账本 -> 直连或写待接单队列 -> 推接单卡片 |
| `run_hidden.vbs` | 后台隐藏启动器 | WSH / VBScript | 零弹窗后台启动器（`SW_HIDE=0`），支持 `.ps1`、`.py` 及通用命令参数 |
| `company_config.template.json` | 配置模板 | JSON | 全相对路径、零凭据配置模板（固化 `claude_auto_enabled: false`） |

---

## 五、快速上手

**前置环境**：Python 3.11+（Windows 使用 `py` 启动器）、Git、PowerShell 5.1+（可选：GitHub CLI `gh`、本机 Ollama、同级 `un314/agent-projects-library`）。

### 1. 克隆仓库

```powershell
git clone https://github.com/un314/agent-company-os.git E:\agent-workspace\agent-company-os
# 可选：克隆姊妹技能与项目索引库以启用完整四源检索
git clone https://github.com/un314/agent-projects-library.git E:\agent-workspace\agent-projects-library
```

### 2. 查看模块地图并初始化工作区

```powershell
cd E:\MyCompany\08_机房\工具\v0.3

# 检索系统内全部模块、输入输出、日志路径与成本阶梯
py .\company.py map
py .\company.py map --query feishu

# 默认以 Google Gemini 主脑初始化（或传 --brain claude_brain）
py .\company.py init
py .\company.py init --brain claude_brain
```

### 3. 运行自检与全量体检

```powershell
# 快速编译校验 + 闭环总线 7/7 隔离自检
py .\company.py self-test

# 6 项环境体检 + 13 项全量隔离自检
py .\company.py doctor -Full
```

---

## 六、路线图（Roadmap）

* **更多主脑与协议适配**：补充 OpenAI Codex / Claude Code / DeepSeek-R1 的原生 MCP 接入；完善多脑议会（`council`）交叉评议与裁决流程。
* **更多协同渠道**：补齐企业微信（`wechat_work`）、ClawChat / OpenClaw（`clawchat`）、Slack / Discord / Telegram 渠道适配器。
* **跨平台与可观测性**：补充 macOS（`launchd`）与 Linux（`systemd`）的巡检与体检脚本；提供轻量级本地 Web 仪表盘。

---

## 七、参与贡献（Contributing）

1. **提交 Issue**：反馈跨平台问题、提出新渠道 / 执行手适配需求，或讨论多脑协作编排方案。
2. **提交 Pull Request**：保持 `company.py map` 零黑盒透明性、零外部 Python 依赖与完整自检覆盖。
3. **安全与测试要求**：严禁在任何提交中包含真实 API Key、Token、Webhook 地址或 `.local.json` 本地配置；确保 `py company.py self-test --full` 全部通过。

---

## 八、开源许可与商业授权

本项目采用 **PolyForm Noncommercial 1.0.0** 非商业开源许可，详情见根目录 [LICENSE](LICENSE)：

* **允许免费使用**：个人学习、学术研究、个人非营利效率提升，以及在遵守相同许可前提下参与开源社区共建（Fork / PR / 二次改进）。
* **禁止未经授权的商业使用**：任何形式的商业用途均不免费，包括但不限于用于企业生产环境、商业软件 / SaaS 集成、收费培训课程、商业咨询交付或打包转售。
* **获取商业授权**：如需商业使用或企业级合作，请事先通过邮箱 `dizeyunshuang@outlook.com`（或 GitHub `@un314` / 仓库 Issue）联系作者并取得书面授权。
