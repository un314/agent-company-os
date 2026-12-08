<div align="center">

# Agent Company & Plugin Vault

**可插拔的个人多智能体公司编排框架（v0.4.2）× 精选 AI 项目与技能总库**

*大脑可替换、执行手可增减、渠道可扩展、机械活零算力脚本化 —— 把多个 AI 变成一家按成本阶梯自动运转的个人数字公司*

[![Version](https://img.shields.io/badge/version-v0.4.2-blue.svg)](https://github.com/un314/plugin-vault)
[![Self-Test](https://img.shields.io/badge/self--test-13%2F13%20PASS-brightgreen.svg)](#五3-步极速上手克隆即用)
[![Zero Dependencies](https://img.shields.io/badge/Python-stdlib%20only%20(0%20pip%20deps)-informational.svg)](#四核心模块与数据文件全览)
[![License](https://img.shields.io/badge/license-Non--Commercial%20(商用需授权)-orange.svg)](#八开源许可与商业授权声明)

</div>

---

## 一、项目简介：为什么做这个项目？

很多人在同时使用多个 AI 工具（Google Antigravity / Gemini、Claude、ChatGPT、DeepSeek、字节 Trae、腾讯 WorkBuddy、本地 Ollama 等）时，都会遇到四个痛点：
1. **算力浪费**：把搜索、体检、巡检、格式化等纯机械活也丢给最贵的旗舰模型去思考，额度很快见底；
2. **厂商绑定**：工作流写死在单一模型或单一电脑路径上，换个主脑或换台电脑就跑不起来；
3. **跨软件割裂**：想在手机飞书下达任务、电脑自动干活并回传结果，却缺乏统一账本与门禁；
4. **经验无法复用**：跑通的复杂操作每次都要重新让大模型思考，没有沉淀成 0 算力的确定性程序。

**本项目提供一套完整、零外部依赖、克隆即用的「三池热插拔」个人智能体公司底座**，并内置 **74 个精选开源项目索引**与 **44+ 个即用技能库**，让你用最低的算力成本，把多个 AI 编排成一家分工明确、带质量验收门的自动化数字公司。

---

## 二、核心架构：大脑 × 执行手 × 渠道（三池热插拔）

```mermaid
flowchart TD
    User["老板 / 使用者（手机飞书 或 电脑终端）"] --> Channel["渠道池 Channels<br/>飞书指挥群 · 本地交换区 · GitHub 台账 · 预留企微/ClawChat/Slack"]
    Channel --> Brain["主大脑池 Brains（可替换 / 可增减 / 至少保留 1 脑）<br/>1 脑 single · 2 脑 dual_review · 3+ 脑 council 议会<br/>支持 Google Gemini / Claude / ChatGPT / DeepSeek-R1 / Grok"]

    Brain -->|"开工前必检索（Search-First）"| Scout["四源侦察（github_scout.py）<br/>74 索引项目 + 44 技能 + 本地脚本 + GitHub 实时检索"]
    Scout -->|"拆解图纸 + 验收清单"| Hands{"按 Outcome-Driven 最低成本派活（Hands 执行手池）"}

    Hands -->|"0 元机械活"| H1["本地确定性脚本（体检/巡检/账本/推卡）"]
    Hands -->|"0 元预压缩"| H2["本机 Ollama（日志浓缩/初筛）"]
    Hands -->|"字节生态"| H3["字节 Trae CN（飞书收发室/批量施工）"]
    Hands -->|"秒级碎片"| H4["轻量快速模型（Flash/Hydrogen）"]
    Hands -->|"插件特种"| H5["DSH 特种工作台（扩展插件/无头管线）"]
    Hands -->|"腾讯生态"| H6["腾讯 WorkBuddy（微信/腾讯办公，随时一键开关）"]

    H1 & H2 & H3 & H4 & H5 & H6 --> Gate["G3 验收门 + 13 项自动自检<br/>零明文密钥校验 · 禁用手硬拦截"]
    Gate -->|"交付通知"| Channel
    Gate -->|"三次复用门槛通过"| Vault["经验固化沉淀（codify_to_vault.py）<br/>自动脱敏 → 打包为 SKILL.md → 永久备份 GitHub"]
```

---

## 三、现已支持的能力（开箱即用）

* **可替换多脑池（`brains`）**：不绑定任何单一厂商。支持 `google_gemini`、`claude_brain`、`openai_codex`、`deepseek_r1`、`grok_brain` 及任意自定义新增大脑；全局强制 **`min_active_brains >= 1`**，随时无缝换脑顶班或开启 **2 脑互审 / 3+ 脑议会**。
* **多生态执行手硬开关（`hands`）**：涵盖本地确定性脚本、Ollama、字节 Trae、腾讯 WorkBuddy、DSH 工作台、内部轻骑手等。任何手一键关闭后，派单工具与任务账本底层直接拦截，杜绝误派；支持口语化自然语言自动开关（无需用户手敲命令）。
* **零算力本地运维套件（Tier 0）**：
  * `company_doctor.ps1`：约 0.4 秒一键完成 6 项全套体检（配置基线、代理/客户端/Ollama 在线、三池摘要、待接单队列、Git 与插件镜像哈希一致性）。
  * `watch_inbox.ps1` + Windows 后台隐藏计划任务：空队列 0 输出秒退、0 AI 算力；发现新工单自动去重并推飞书提醒。

---

### 🔗 关联项目：独立的情感记忆与关系状态内核

* **[un314/relationship-memory](https://github.com/un314/relationship-memory)** — 零第三方依赖（Node.js 24 内置 SQLite）的跨学科情感记忆与关系状态系统（融合心理学、脑科学与脉冲神经元骨架，详见其 [SCIENTIFIC_FOUNDATIONS.md](https://github.com/un314/relationship-memory/blob/main/SCIENTIFIC_FOUNDATIONS.md)），内置多主体隔离、FTS5 工作记忆、跨对话交接与 MCP 服务。
* **两者的关系（为何分仓又联动）**：任何一次自然的对话、提问或并肩协作都会自然推动关系演化（**明确反对游戏化“刷好感度条”或固定刷分渠道**）；架构上刻意保持两个独立仓库，避免高频琐碎的工程日志直接灌入多因子情感模型造成**过拟合与噪音失真**。
* **桥接协议**：工作流与记忆内核的唯一事实源边界（`05_工单` vs `handoffs`）及 3 个标准 MCP 挂接点详见 **[docs/MEMORY_BRIDGE.md](docs/MEMORY_BRIDGE.md)**。
* **飞书上下行闭环（`channels`）**：支持飞书群自定义机器人 HMAC-SHA256 加签交互卡片推送（下行），以及白名单校验的任务派单、口语切开关、一键体检（上行）。
* **开工前检索 + 完工后沉淀闭环**：内置 `github_scout.py`（四源检索）与 `codify_to_vault.py`（内置密钥/Webhook 防泄密拦截器），让重复经验自动固化为永久可复用的 0 算力脚本技能。
* **全机可移植 & 一键开局**：无硬编码用户名或盘符，通过**陌生空目录洁净室测试（Test 13）**，克隆到任意电脑一行命令即可初始化并自选主脑。

---

## 四、核心模块与数据文件全览

### 4.1 仓库顶层结构

| 路径 | 类型 | 具体说明 |
| :--- | :--- | :--- |
| `manifest.json` | 索引数据 | 74 个精选开源项目的结构化清单（上游仓库、类型、分类、本地存放策略与运行方式） |
| `PROJECTS.md` | 总索引页 | 全部已收录项目的可读目录，直达上游仓库与说明页 |
| `projects/<name>/README.md` | 项目档案 | 每个收录项目的独立档案卡（用途、拉取命令、注意事项） |
| `categories/` | 分类索引 | 按领域划分：`ai.md`（AI 框架与智能体）、`resources.md`（工具资源）、`life-tech.md`（生活与科技）、`browsers.md`（浏览器引擎） |
| `skills/` | 技能宝库 | 44+ 个标准化 AI 技能包（`SKILL.md` + `scripts/`），支持 Antigravity 与 Trae 共用 |
| `scripts/` | 仓库运维 | `fetch-project.ps1`（按需浅克隆开源项目至 `%TEMP%`，用完 `-Clean` 不占硬盘）、`fetch-skill.ps1`、`sync-skills.ps1`、`push-api.ps1` |
| `bootstrap.ps1` / `verify.ps1` | 换机恢复 | 换电脑或重装系统后的一键恢复与可用性校验脚本 |
| `STATUS.md` | 状态快照 | 当前仓库维护与组件部署状态记录 |

### 4.2 核心技能包 `skills/agent-company-v03/scripts/` 逐文件说明

| 文件 | 运行依赖 | 具体职责 |
| :--- | :--- | :--- |
| `init_company.py` / `一键初始化公司.ps1` | Python 标准库 | **新手克隆一键开局**：自动建目录骨架、探测本机软件路径、支持 `--brain` 自选主脑、生成脱敏本地配置与初始看板 |
| `paths_util.py` | Python 标准库 | 统一动态路径解析（优先 `AGENT_COMPANY_HOME` / 脚本相对路径 / `Path.home()`，零个人硬编码） |
| `hand_switch.py` / `切换手开关.ps1` | Python 标准库 | **三池总控开关**：管理 `brains` / `hands` / `channels` 的增删改查、主脑替换、协作模式切换、派单硬门禁与双看板自动渲染 |
| `task_ledger.py` | Python 标准库 | 唯一真相任务账本（读写 `_同步/tasks_v03.json`），强制拦截已关闭的执行手，自动渲染任务总看板 |
| `feishu_notify.py` | Python 标准库 | 零依赖飞书交互卡片推送器（支持接单、审批、交付、汇总 4 类事件与 HMAC-SHA256 加签、`--dry-run` 演练） |
| `start_antigravity_task.ps1` | PowerShell 5.1 | 飞书上行接单脚本：白名单校验 → 检查代理与客户端 → 建单记账 → 直连或落盘待接单队列 → 回发接单卡片 |
| `company_doctor.ps1` | PowerShell 5.1 | **0 算力一键体检**：半秒检测配置基线、进程在线、三池状态、队列积压、镜像哈希；支持 `-FixMirror` 与 `-Full` |
| `watch_inbox.ps1` / `安装待接单巡检任务.ps1` | PowerShell 5.1 | **0 算力后台巡检**：静默监测待接单目录，去重提醒防刷屏，支持一键注册/卸载 Windows 隐藏计划任务 |
| `ollama_compress.py` | Python 标准库 | 调用本机 Ollama 免费预压缩超长日志与文档，降低主力大模型 Token 消耗 |
| `github_scout.py` | Python 标准库 + `gh` | 开工前四源一键检索（本地清单 + 技能库 + 工具集 + 实时 GitHub 高星仓库） |
| `codify_to_vault.py` | Python 标准库 | 完工后一键沉淀技能到仓库（内置正则防泄密拦截 `.local.json` / PAT / Webhook，自动重建索引并推送） |
| `run_self_test.ps1` | PowerShell 5.1 | **13 项端到端自动化自检套件**（含防密钥泄露、主脑防断脑、禁用手拦截、陌生空目录洁净室测试） |
| `company_config.template.json` | JSON 模板 | 全相对路径、零凭据的通用配置模板（本地运行配置为 `company_config.local.json`，严禁入库） |

> 另附：`skills/feishu-task-dispatch/SKILL.md` 为飞书指挥群三路由技能模板（任务派单 + 口语切三池开关 + 一键体检）。

---

## 五、3 步极速上手（克隆即用）

**前置环境**：Python 3.11+（Windows 使用 `py` 启动器）、Git、PowerShell 5.1+（可选：GitHub CLI `gh`、本机 Ollama）。

### 第 1 步：克隆仓库到任意目录
```powershell
git clone https://github.com/un314/plugin-vault.git E:\my-agent-vault
```

### 第 2 步：一键初始化你的个人智能体公司（可自选主脑）
将 `skills/agent-company-v03/scripts/` 复制到你希望建立公司的目录（如 `E:\MyCompany\08_机房\工具\v0.3\`，配置模板放到 `08_机房\配置\`），运行一行初始化：
```powershell
# 默认以 Google Gemini 主脑开局
powershell -ExecutionPolicy Bypass -File .\一键初始化公司.ps1

# 或者直接以 Claude / ChatGPT / DeepSeek 作为主脑开局
py .\init_company.py --brain claude_brain
```

### 第 3 步：跑一键体检与 13 项全量自检
```powershell
powershell -ExecutionPolicy Bypass -File .\company_doctor.ps1 -Full
```
看到 `RESULT: ALL 13 TESTS PASSED` 即代表你的个人智能体公司已就绪！按需在生成的 `company_config.local.json` 中填入你自己的飞书机器人 Webhook 与白名单 `open_id` 即可打通手机端。

---

## 六、后续可扩展路线图（Roadmap）

本项目保持模块化演进，后续规划与开放接入方向包括：
* **更多主大脑与协议接入**：原生 MCP 适配 OpenAI Codex / Claude Code / DeepSeek-R1 直连 API；完善多脑议会（`council`）自动交叉评议与裁决流水线。
* **更多通信与协同渠道**：完善企业微信（`wechat_work`）、ClawChat / OpenClaw（`clawchat`）、Slack / Discord / Telegram 渠道适配器，实现跨国与国内多端无缝通知。
* **跨平台与可视化升级**：补充 macOS (`launchd`) / Linux (`systemd`) 的零算力巡检与体检脚本；提供轻量级本地 Web 仪表盘实时查看三池状态与任务流转。
* **社区垂直技能库**：沉淀更多经实战验证、符合「三次复用门槛」的 0 算力自动化技能包。

---

## 七、欢迎共同建设（Contributing）

我们非常欢迎对 **多智能体编排、低成本自动化工作流、MCP / 技能工程化** 感兴趣的开发者一起共建这个项目！

你可以通过以下方式参与贡献：
1. **提交 Issue**：反馈跨平台 Bug、提出新渠道/新执行手接入需求，或分享你的多脑协作编排思路；
2. **提交 Pull Request**：
   * 新增某个渠道适配器（如企微、Discord、Telegram）或新执行手驱动；
   * 贡献可参数化、已通过自检的通用 `SKILL.md` + 确定性脚本；
   * 完善 macOS / Linux 兼容脚本或中英文文档。
3. **贡献红线**：严禁在任何提交中包含真实 API Key、Token、Webhook 地址或 `.local.json` 本地隐私配置；新增脚本需附带对应自检用例并确保 `run_self_test.ps1` 全部通过。

---

## 八、开源许可与商业授权声明

本项目采用 **非商业开源许可（PolyForm Noncommercial 1.0.0）**，详情见根目录 [LICENSE](LICENSE) 文件：

* **✅ 允许免费使用**：个人学习、学术研究、个人非营利效率提升、以及在遵守相同许可的前提下参与开源社区共建（Fork / PR / 二次改进）。
* **🚫 禁止未经授权的商业使用**：**任何形式的商业用途均不免费**——包括但不限于：将本项目或其核心编排脚本、技能体系用于企业生产环境、商业软件/SaaS 集成、收费培训课程、商业咨询交付、或打包转售。
* **📩 获取商业授权与联系作者**：如需商业使用、企业级定制合作或社区共建交流，**请事先通过邮箱 `dizeyunshuang@outlook.com`（或 GitHub `@un314` / 仓库 Issue）联系作者并取得书面授权**。

---

<div align="center">

如果这套「低算力、三池热插拔」的个人智能体公司思路对你有启发，欢迎点个 ⭐ **Star** 支持并一起共建！

</div>
