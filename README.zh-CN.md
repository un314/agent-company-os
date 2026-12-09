<div align="center">

# Agent Company & Plugin Vault

[English](README.md) | **简体中文**

模块化个人多智能体编排框架与开源技能资产库（v0.4.2）

基于「大脑 / 执行手 / 渠道」三池解耦架构，将多模型协作、零算力脚本运维与标准化技能库统一在同一底座中。

[![Version](https://img.shields.io/badge/version-v0.4.2-blue.svg)](https://github.com/un314/plugin-vault)
[![Self-Test](https://img.shields.io/badge/self--test-13%2F13%20PASS-brightgreen.svg)](#五快速上手)
[![Zero Dependencies](https://img.shields.io/badge/Python-stdlib%20only-informational.svg)](#四仓库结构与核心模块)
[![License](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange.svg)](#八开源许可与商业授权)

</div>

---

## 一、项目简介

同时使用多个 AI 工具（Google Antigravity / Gemini、Claude、ChatGPT、DeepSeek、字节 Trae、腾讯 WorkBuddy、本地 Ollama 等）时，常见四类工程问题：

1. **算力错配**：将检索、环境体检、目录巡检、格式化等确定性任务交给高成本旗舰模型处理。
2. **厂商与路径耦合**：工作流强绑定单一模型或本机硬编码路径，更换主力模型或迁移设备后难以复用。
3. **跨端协同割裂**：移动端（如飞书）下发任务与本机自动执行之间缺少统一的任务账本与权限门禁。
4. **经验难以沉淀**：已验证的多步骤操作停留在对话上下文中，未转化为可重复执行的确定性脚本。

本项目提供一套零外部 Python 依赖、可移植的「三池解耦」编排底座，并配套结构化开源项目索引（`manifest.json`，当前收录 89 个项目）与标准化技能库（`skills/`，当前包含 46 个技能包），用于按成本阶梯调度多模型与本地脚本。

---

## 二、核心架构：三池解耦（Brains × Hands × Channels）

```mermaid
flowchart TD
    User["使用者（移动端飞书 / 本地终端）"] --> Channel["渠道池 Channels<br/>飞书指挥群 · 本地交换区 · GitHub 台账 · 预留企微/ClawChat/Slack"]
    Channel --> Brain["主大脑池 Brains（可替换 / 可增减 / min_active_brains >= 1）<br/>single 单脑 · dual_review 双脑互审 · council 多脑议会<br/>支持 Google Gemini / Claude / ChatGPT / DeepSeek-R1 / Grok"]

    Brain -->|"开工前检索（Search-First）"| Scout["四源检索（github_scout.py）<br/>manifest 项目索引 + skills 技能库 + 本地脚本 + GitHub 实时检索"]
    Scout -->|"任务拆解 + 验收清单"| Hands{"按最低成本阶梯派发（Hands 执行手池）"}

    Hands -->|"确定性脚本（Tier 0）"| H1["本地脚本（体检 / 巡检 / 账本 / 卡片推送）"]
    Hands -->|"本地预压缩"| H2["本机 Ollama（日志浓缩 / 初筛）"]
    Hands -->|"字节生态"| H3["字节 Trae CN（飞书收发 / 批量执行）"]
    Hands -->|"轻量模型"| H4["快速模型（Flash / Hydrogen）"]
    Hands -->|"插件管线"| H5["DSH 工作台（扩展插件 / 无头管线）"]
    Hands -->|"腾讯生态"| H6["腾讯 WorkBuddy（微信与腾讯办公，可随时开关）"]

    H1 & H2 & H3 & H4 & H5 & H6 --> Gate["G3 验收门 + 13 项自动自检<br/>零明文密钥校验 · 禁用手硬拦截"]
    Gate -->|"交付通知"| Channel
    Gate -->|"通过三次复用门槛"| Vault["经验沉淀（codify_to_vault.py）<br/>自动脱敏 → 打包为 SKILL.md → 归档至 GitHub"]
```

---

## 三、核心能力

* **可替换多脑池（`brains`）**：不绑定单一厂商。内置 `google_gemini`、`claude_brain`、`openai_codex`、`deepseek_r1`、`grok_brain` 并支持自定义扩展；底层强制 `min_active_brains >= 1`，支持随时切换主脑，或在 `single`、`dual_review`（双脑互审）、`council`（多脑议会）模式间切换。
* **执行手硬开关与派单门禁（`hands`）**：统一纳管本地脚本、Ollama、字节 Trae、腾讯 WorkBuddy、DSH 工作台与轻量模型。任一执行手关闭后，派单脚本与任务账本在底层直接拦截，防止误派；支持通过自然语言指令自动切换状态。
* **零算力本地运维套件（Tier 0）**：
  * `company_doctor.ps1`：约 0.4 秒完成 6 项环境体检（配置基线、代理 / 客户端 / Ollama 在线状态、三池摘要、待接单队列、Git 与插件镜像哈希一致性）。
  * `watch_inbox.ps1` + Windows 隐藏计划任务：空队列静默退出且不消耗模型额度；发现新工单时自动去重并推送飞书提醒。
* **飞书上下行闭环（`channels`）**：下行支持飞书群自定义机器人 HMAC-SHA256 加签交互卡片推送；上行支持白名单校验的任务派单、三池开关切换与状态体检。
* **v0.4.3 零黑盒闭环总线与飞书双向桥**（完整触发/输入输出/日志/兜底矩阵见 **[docs/CLOSED_LOOP_ARCHITECTURE.md](docs/CLOSED_LOOP_ARCHITECTURE.md)**）：
  * `closed_loop_bus.py` + `closed_loop_sweep.ps1` / `安装闭环总线任务.ps1`：确定性派单门禁（校验禁用手与 `--pkg` 文件存在后强制发送 `accepted` 回执），并通过每 2 分钟无弹窗隐藏巡检扫描交换区回执（`bus_seen.json` 幂等去重）、自动转 `review` 落单推交付卡及 20 分钟超时告警（60 分钟冷却），全程 0 AI 算力。
  * `feishu_bridge.py` + `feishu_bridge_ctl.ps1`：基于 `lark-cli` 长连接（`im.message.receive_v1`）的手机飞书双向桥，强制白名单门禁、长耗时路由即时 ACK、四路由分流（`ping` / 任务 / 量化 / 体检 / 问答），并在 DeepSeek 不可用时自动降级本机 Ollama。
  * `deepseek_worker.py`：纯标准库 DeepSeek `/chat/completions` 直连执行手，受 `hands.deepseek_api.enabled` 门禁控制，内置密钥脱敏与 `--dry-run` 预检。
* **检索—沉淀闭环**：内置 `github_scout.py`（四源检索）与 `codify_to_vault.py`（含密钥 / Webhook 正则拦截），将通过三次复用门槛的流程固化为参数化脚本与 `SKILL.md`。
* **跨机可移植与洁净室校验**：无硬编码用户名或盘符，已通过陌生空目录洁净室测试（Test 13），克隆至任意目录即可初始化并指定主脑。

### 关联项目：独立的情感记忆与关系状态内核

* **[un314/relationship-memory](https://github.com/un314/relationship-memory)** — 基于 Node.js 24 内置 SQLite、零第三方依赖的情感记忆与关系状态系统，融合认知心理学、记忆神经科学与脉冲神经元骨架（详见其 [SCIENTIFIC_FOUNDATIONS.md](https://github.com/un314/relationship-memory/blob/main/SCIENTIFIC_FOUNDATIONS.md)），内置多主体隔离、FTS5 工作记忆、跨对话交接与 MCP 服务。
* **分仓与联动原则**：任何自然的对话、提问或协作都会推动关系演化，系统**明确反对游戏化“刷好感度条”或固定刷分渠道**；架构上刻意将工作流编排与情感记忆拆分为两个独立仓库，避免高频工程日志直接写入多因子情感模型导致**过拟合与噪音失真**。
* **桥接协议**：工作流工单（`05_工单`）与记忆交接（`handoffs`）的唯一事实源边界，以及 3 个标准 MCP 挂接点详见 **[docs/MEMORY_BRIDGE.md](docs/MEMORY_BRIDGE.md)**。
* **外部精华与出处记录**：从开源项目与社区实战吸收的过夜看门狗防活锁、多脑对抗终审与 `KILL` 熔断、无障碍树桌面操控（`agent-desktop`）、安卓真机操控（`artemis`）及去 AI 味提示词规范详见 **[docs/ABSORBED_PATTERNS.md](docs/ABSORBED_PATTERNS.md)**。

---

## 四、仓库结构与核心模块

### 4.1 仓库顶层结构

| 路径 | 类型 | 说明 |
| :--- | :--- | :--- |
| `manifest.json` | 索引数据 | 收录 89 个开源项目的结构化清单（上游仓库、类型、分类、本地存放策略与运行方式） |
| `PROJECTS.md` | 总索引页 | 全部已收录项目的可读目录，链接至上游仓库与说明页 |
| `projects/<name>/README.md` | 项目档案 | 各收录项目的独立档案（用途、拉取命令与注意事项） |
| `categories/` | 分类索引 | 按领域划分：`ai.md`（AI 框架与智能体）、`resources.md`（工具资源）、`life-tech.md`（生活与科技）、`browsers.md`（浏览器引擎） |
| `skills/` | 技能资产库 | 46 个标准化 AI 技能包（`SKILL.md` + `scripts/`），兼容 Antigravity 与 Trae |
| `scripts/` | 仓库运维 | `fetch-project.ps1`（按需浅克隆至 `%TEMP%`，用完 `-Clean` 清理）、`fetch-skill.ps1`、`sync-skills.ps1`、`push-api.ps1` |
| `bootstrap.ps1` / `verify.ps1` | 环境恢复 | 换机或重装系统后的目录恢复与可用性校验脚本 |
| `STATUS.md` | 状态记录 | 仓库维护与组件部署状态快照 |

### 4.2 核心技能包 `skills/agent-company-v03/scripts/`

| 文件 | 运行依赖 | 职责 |
| :--- | :--- | :--- |
| `init_company.py` / `一键初始化公司.ps1` | Python 标准库 | 初始化目录骨架、探测本机工具路径、支持 `--brain` 指定主脑并生成脱敏本地配置与看板 |
| `paths_util.py` | Python 标准库 | 动态路径解析（按 `AGENT_COMPANY_HOME` → 脚本相对路径 → `Path.home()` 回退，无硬编码路径） |
| `hand_switch.py` / `切换手开关.ps1` | Python 标准库 | 管理 `brains` / `hands` / `channels` 三池增删改查、主脑替换、协作模式切换、派单门禁与看板渲染 |
| `task_ledger.py` | Python 标准库 | 唯一事实源任务账本（读写 `_同步/tasks_v03.json`），拦截已禁用执行手并自动渲染任务看板 |
| `feishu_notify.py` | Python 标准库 | 飞书交互卡片推送器，支持接单 / 审批 / 交付 / 汇总 4 类事件、HMAC-SHA256 加签与 `--dry-run` 演练 |
| `closed_loop_bus.py` / `closed_loop_sweep.ps1` / `安装闭环总线任务.ps1` | Python 标准库 + PS 5.1 | v0.4.3 确定性闭环总线：派单门禁与强制接单 ACK、每 2 分钟无弹窗回执扫描（落单待验收 + 推交付卡）与 20 分钟 SLA 超时告警 |
| `feishu_bridge.py` / `feishu_bridge_ctl.ps1` | Python 标准库 + `lark-cli` | v0.4.3 飞书双向遥控桥：强制白名单、长耗时即时 ACK、四路由分流、DeepSeek 问答与本机 Ollama 兜底，含后台启停封装 |
| `deepseek_worker.py` | Python 标准库 | v0.4.3 DeepSeek 直连 API 执行手，受 `hands.deepseek_api.enabled` 门禁控制，内置密钥脱敏与 `--dry-run` |
| `start_antigravity_task.ps1` | PowerShell 5.1 | 飞书上行接单：白名单校验 → 检查代理与客户端 → 建单记账 → 直连或写入待接单队列 → 回发卡片 |
| `company_doctor.ps1` | PowerShell 5.1 | 本地环境体检：校验配置基线、进程在线、三池状态、队列积压与镜像哈希；支持 `-FixMirror` 与 `-Full` |
| `watch_inbox.ps1` / `安装待接单巡检任务.ps1` | PowerShell 5.1 | 后台静默巡检待接单目录，去重提醒并支持注册 / 卸载 Windows 隐藏计划任务 |
| `ollama_compress.py` | Python 标准库 | 调用本机 Ollama 预压缩长日志与文档，减少主力模型 Token 消耗 |
| `github_scout.py` | Python 标准库 + `gh` | 四源检索（本地清单 + 技能库 + 本地工具 + GitHub 实时搜索） |
| `codify_to_vault.py` | Python 标准库 | 打包并推送技能至仓库，内置正则拦截 `.local.json` / PAT / Webhook，自动更新索引 |
| `run_self_test.ps1` | PowerShell 5.1 | 13 项端到端自动化自检（含防密钥泄露、主脑防断脑、禁用手拦截与空目录洁净室测试） |
| `company_config.template.json` | JSON 模板 | 全相对路径、零凭据配置模板（本地运行配置 `company_config.local.json` 不入库） |

> 另附：`skills/feishu-task-dispatch/SKILL.md` 为飞书指挥群三路由技能模板（任务派单、三池开关切换、环境体检）。

---

## 五、快速上手

**前置环境**：Python 3.11+（Windows 使用 `py` 启动器）、Git、PowerShell 5.1+（可选：GitHub CLI `gh`、本机 Ollama）。

### 1. 克隆仓库

```powershell
git clone https://github.com/un314/plugin-vault.git E:\my-agent-vault
```

### 2. 初始化工作目录（可指定主脑）

将 `skills/agent-company-v03/scripts/` 复制到目标工作目录（如 `E:\MyCompany\08_机房\工具\v0.3\`，配置模板放至 `08_机房\配置\`），运行初始化：

```powershell
# 默认以 Google Gemini 主脑初始化
powershell -ExecutionPolicy Bypass -File .\一键初始化公司.ps1

# 或指定 Claude / ChatGPT / DeepSeek 作为主脑
py .\init_company.py --brain claude_brain
```

### 3. 运行体检与 13 项全量自检

```powershell
powershell -ExecutionPolicy Bypass -File .\company_doctor.ps1 -Full
```

输出 `RESULT: ALL 13 TESTS PASSED` 即表示环境就绪。如需打通移动端飞书，按需在生成的 `company_config.local.json` 中填入飞书机器人 Webhook 与白名单 `open_id`。

---

## 六、路线图（Roadmap）

* **更多主脑与协议适配**：补充 OpenAI Codex / Claude Code / DeepSeek-R1 的原生 MCP 接入；完善多脑议会（`council`）交叉评议与裁决流程。
* **更多协同渠道**：补齐企业微信（`wechat_work`）、ClawChat / OpenClaw（`clawchat`）、Slack / Discord / Telegram 渠道适配器。
* **跨平台与可观测性**：补充 macOS（`launchd`）与 Linux（`systemd`）的巡检与体检脚本；提供轻量级本地 Web 仪表盘查看三池状态与任务流转。
* **通用技能库扩充**：持续沉淀参数化、通过自检且满足三次复用门槛的确定性技能包。

---

## 七、参与贡献（Contributing）

欢迎对多智能体编排、低成本自动化工作流与技能工程化感兴趣的开发者参与共建：

1. **提交 Issue**：反馈跨平台问题、提出新渠道 / 执行手适配需求，或讨论多脑协作编排方案。
2. **提交 Pull Request**：
   * 新增渠道适配器（如企微、Discord、Telegram）或执行手驱动；
   * 贡献参数化、附带自检用例的 `SKILL.md` 与确定性脚本；
   * 完善 macOS / Linux 兼容脚本或中英文文档。
3. **安全与测试要求**：严禁在任何提交中包含真实 API Key、Token、Webhook 地址或 `.local.json` 本地配置；新增脚本需附带测试用例并确保 `run_self_test.ps1` 全部通过。

---

## 八、开源许可与商业授权

本项目采用 **PolyForm Noncommercial 1.0.0** 非商业开源许可，详情见根目录 [LICENSE](LICENSE)：

* **允许免费使用**：个人学习、学术研究、个人非营利效率提升，以及在遵守相同许可前提下参与开源社区共建（Fork / PR / 二次改进）。
* **禁止未经授权的商业使用**：任何形式的商业用途均不免费，包括但不限于用于企业生产环境、商业软件 / SaaS 集成、收费培训课程、商业咨询交付或打包转售。
* **获取商业授权**：如需商业使用或企业级合作，请事先通过邮箱 `dizeyunshuang@outlook.com`（或 GitHub `@un314` / 仓库 Issue）联系作者并取得书面授权。
