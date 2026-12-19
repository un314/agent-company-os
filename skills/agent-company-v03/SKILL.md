---
name: agent-company-v03
description: "Agent Company OS (v0.5.0) portable toolkit: unified company.py entry & module map, one-shot init, three-pool switch, task ledger, self-managing closed-loop bus & Feishu bridge, Ollama compressor, sibling library scout, vault codifier, doctor and 13-test clean-room self check."
---

# Agent Company OS v0.5.0 个人主力生产工具集 (`agent-company-v03`)

本技能封装了 **`un314/agent-company-os`（v0.5.0）** 的 **Tier 0 确定性脚本底座**：`brains` × `hands` × `channels` 三池可插拔架构，通过 **`company.py`** 提供零黑盒、零冗余的 16 模块统一入口。所有状态流转、主脑替换、渠道开关、闭环派单/巡检、飞书双向桥、看板渲染、本地预压缩与知识沉淀均以 Python (`py`) / PowerShell 5.1 零边际成本执行，并保持 `claude_auto_enabled: false`。

全部脚本与模板**不含任何个人用户名、盘符或仓库名硬编码**，任何人把代码下载到**任意电脑、任意目录**都能一行命令开局。

## 零、新手 3 步上手（克隆即用）

```powershell
# 第 1 步：查看全系统零黑盒模块地图
py "08_机房\工具\v0.3\company.py" map

# 第 2 步：一键初始化（默认 Google 主脑；只有 Claude 就传 claude_brain）
py "08_机房\工具\v0.3\company.py" init --brain claude_brain

# 第 3 步：查看三池状态并运行自检
py "08_机房\工具\v0.3\company.py" switch status
py "08_机房\工具\v0.3\company.py" self-test
```

`init_company.py` 会自动：创建完整公司目录骨架、探测本机 Antigravity / Clash Verge / WorkBuddy / Ollama 路径、从模板生成 `company_config.local.json`、按 `--brain` 选定主脑、初始化空账本并渲染三张看板。

- 想换目录：加 `--home "E:\my_company"`。
- 已存在本地配置时**默认不覆盖**，只补齐缺失键；确需重建才加 `--force`。
- 有本地技能/OS 仓库时加 `--vault "D:\path\to\agent-company-os"`。

## 一、零冗余核心模块清单（`scripts/`，16 模块 + 1 模板）

| 文件 | `company.py` 入口 | 用途 |
|---|---|---|
| `company.py` | `py company.py map` | 统一零黑盒总入口：支持 `map [--query <kw>] [--json]` 检索全系统模块及输入/输出/日志/成本阶梯，并透传全部子命令 |
| `init_company.py` | `py company.py init` | 一键初始化：建目录、探测软件、生成 portable 本地配置、选主脑、初始化账本、渲染看板；已有配置默认保护不覆盖 |
| `paths_util.py` | 共享库 | 公共路径解析（纯标准库）：公司根优先 `AGENT_COMPANY_HOME`，否则按脚本位置上推三级；自动识别 `agent-company-os` / `plugin-vault` |
| `task_ledger.py` | `py company.py ledger` | 读写唯一真相账本 `<公司根>\_同步\tasks_v03.json`，强制校验 `hands` 开关（禁用手拒绝记账并返回 exit `3`），自动渲染任务总看板 |
| `hand_switch.py` | `py company.py switch` | 三池统一开关与派单入口：`status` / `enable` / `disable` / `toggle` / `check` / `dispatch` / `set-primary` / `set-mode` / `add` / `remove`，支持 `--pool auto\|brains\|hands\|channels`；强制至少保留 1 个开启大脑（exit `2`） |
| `feishu_notify.py` | `py company.py notify` | 零依赖发送飞书交互卡片（`accepted` / `approval` / `delivered` / `digest`、HMAC-SHA256 加签、`--dry-run`） |
| `closed_loop_bus.py` | `dispatch` / `sweep` / `bus` | 确定性闭环派单与回执总线：`dispatch`（校验手开关与 `--pkg` 后落账并强制发 `accepted` ACK）、`sweep`（`bus_seen.json` 幂等扫回执、生成 `REVIEW-*.md`、推 `delivered` 卡、20m SLA 告警）、`install-task`（经 `wscript + run_hidden.vbs` 注册每 2 分钟隐藏计划任务，支持 `--dry-run` / `--uninstall`）、`status` 与 `--self-test` |
| `feishu_bridge.py` | `py company.py feishu` | 手机飞书双向遥控桥：复用 `lark-cli` 长连接，强制 `allowed_feishu_open_ids` 白名单、即时 ACK、四路由（`ping` / 任务 / 量化 / 体检 / DeepSeek->Ollama 兜底），原生内置 `start` / `stop` / `restart` / `status` / `run` / `self-test` |
| `deepseek_worker.py` | `py company.py deepseek` | 纯标准库 DeepSeek 直连执行手：读取 `DEEPSEEK_API_KEY` 或 `deepseek.*` 配置，受 `hands.deepseek_api.enabled` 门禁约束，内置密钥脱敏与 `--dry-run` |
| `start_antigravity_task.ps1` | 上行接单调用 | 校验白名单、检查/拉起 Clash Verge 与 Antigravity、登记账本、落盘兜底队列并回执飞书 |
| `ollama_compress.py` | `py company.py ollama` | 调用本地 Ollama（默认 `qwen2.5:3b`）预压缩长日志，支持 `--check` |
| `github_scout.py` | `py company.py scout` | 开工前四源检索：自动探测同级 `agent-projects-library`（`catalog/manifest.json` 89 项目 + `skills/` 42 技能）与本仓 `agent-company-os`（4 核心技能）、本地脚本及实时 `gh search repos` |
| `codify_to_vault.py` | `py company.py codify` | 完工后技能沉淀：安全扫描 -> 生成 `SKILL.md` 与 `scripts/` -> 重建 `skills/README.md` -> 镜像同步 -> 提交并推送 |
| `company_doctor.ps1` | `py company.py doctor` | 一键体检：配置安全基线、Clash/Antigravity/Ollama 在线状态、三池摘要、队列积压、仓库与镜像 SHA256 一致性；支持 `-Full` / `-FixMirror` / `-Json`；**绝不回显密钥明文** |
| `run_self_test.ps1` | `py company.py self-test --full` | **13 项**端到端自检（含全新空目录洁净室 Test 13） |
| `run_hidden.vbs` | 无弹窗启动器 | Windows 隐藏启动器（`SW_HIDE=0`），支持 `.ps1`、`.py` 及通用命令参数 |
| `company_config.template.json` | JSON 配置模板 | 无敏感信息配置模板：路径一律相对，本机软件路径与仓库名留空，由初始化脚本探测填写 |

## 二、三池架构与自动协作模式

- **`brains`（主大脑池，1~N）**：`google_gemini`（默认 primary）、`claude_brain`、`openai_codex`、`deepseek_r1`、`grok_brain` 及任意新增脑。`brain_mode: auto` 按启用数量自动切换 `single` / `dual_review` / `council`。
- **`hands`（执行手池）**：`scripts` / `ollama` / `trae` / `gemini_helium` / `gemini_flash` / `dsh` / `workbuddy` / `grok_free` / `deepseek_api` / `claude_auto`；禁用手的派单与记账返回 exit `3`。
- **`channels`（渠道池）**：`feishu`、`local_exchange`、`github_mailbox` 开启；`wechat_work` / `clawchat` / `slack_discord` 预留。
- **换脑铁律（先开后关）**：至少保留 1 个开启大脑；最后一个开启大脑禁止 `disable` / `remove`（exit `2`）。

## 三、常用命令（Windows PowerShell 5.1 + `py`）

```powershell
# 0. 设定工具目录（优先环境变量）
$V03 = if ($env:AGENT_COMPANY_HOME) { Join-Path $env:AGENT_COMPANY_HOME '08_机房\工具\v0.3' } else { Join-Path (Get-Location) '08_机房\工具\v0.3' }

# 1. 全局检索地图与初始化
py "$V03\company.py" map
py "$V03\company.py" map --query feishu
py "$V03\company.py" init --brain claude_brain
py "$V03\company.py" switch status --json

# 2. 手 / 渠道开关与换脑
py "$V03\company.py" switch disable workbuddy
py "$V03\company.py" switch disable feishu --pool channels
py "$V03\company.py" switch enable claude_brain
py "$V03\company.py" switch set-primary claude_brain
py "$V03\company.py" switch disable google_gemini
py "$V03\company.py" switch set-mode council

# 3. 任务账本与闭环派单
py "$V03\company.py" ledger create --title "任务标题" --risk L1 --checklist "步骤一;步骤二" --json
py "$V03\company.py" dispatch --hand trae --title "示例派单" --pkg "$V03\closed_loop_bus.py" --dry-run --json
py "$V03\company.py" sweep --dry-run --json
py "$V03\company.py" bus install-task --dry-run
py "$V03\company.py" bus status

# 4. 飞书双向桥自管理与预检
py "$V03\company.py" feishu start
py "$V03\company.py" feishu status
py "$V03\company.py" feishu self-test
py "$V03\company.py" feishu stop

# 5. 四源检索、本地预压缩、体检与自检
py "$V03\company.py" scout --query "feishu" --limit 5
py "$V03\company.py" ollama --check
py "$V03\company.py" doctor
py "$V03\company.py" self-test
py "$V03\company.py" self-test --full
```

## 四、可移植性约定

- 配置中的 `exchange_dir` / `path` / `exe` 支持**相对路径**：相对值自动拼接到公司根，绝对值保持兼容。
- `plugin_vault_dir` / `agent_projects_library_dir` 可为空：为空时自动探测所在 `agent-company-os` 树及同级 `agent-projects-library`，未配置亦不会崩溃。
- 镜像目录：默认 `Path.home()/.gemini/config/plugins/agent-company-vault/skills`，其余从 `extra_plugin_mirrors` 读取（默认 `[]`）。
- 模板 `company_config.template.json` 不含个人路径、用户名或仓库名；本机差异由 `init_company.py` 探测后写入 `company_config.local.json`。

## 五、安全红线

1. **严禁自动消耗 Claude**：生产配置必须固化 `"claude_auto_enabled": false` 且 `"hands.claude_auto.enabled": false`。
2. **严禁密钥入库**：`company_config.local.json`、`.env*`、`*secret*`、`*token*`、真实飞书 Webhook URL 与 GitHub PAT 仅保存在本地机房。
3. **编码规范**：Python/JSON/Markdown 统一 UTF-8 无 BOM；含中文的 PowerShell `.ps1` 使用 UTF-8 with BOM；Python 一律通过 `py` 调用。
