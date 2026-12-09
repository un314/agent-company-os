---
name: agent-company-v03
description: "Personal agent company v0.4.2 portable toolkit: one-shot init, three-pool switch, task ledger, Feishu cards, Ollama compressor, GitHub scout, vault codifier, doctor and 13-test clean-room self check."
---

# 智能体公司 v0.4.2 个人主力生产工具集 (`agent-company-v03`)

本技能封装了「个人智能体公司」的 **Tier 0 确定性脚本底座**：`brains` × `hands` × `channels` 三池可插拔架构，100% 向后兼容 v0.3 命令。所有状态流转、主脑替换、渠道开关、看板渲染、飞书推卡、本地预压缩与知识沉淀，均以 Python (`py`) / PowerShell 5.1 零边际成本执行，并保持 `claude_auto_enabled: false`。

自 v0.4.2 起，全部脚本与模板**不含任何个人用户名、盘符或仓库名硬编码**，并新增 `init_company.py` / `一键初始化公司.ps1`，任何人把代码下载到**任意电脑、任意目录**都能一行命令开局。

## 零、新手 3 步上手（克隆即用）

```powershell
# 第 1 步：把本仓库/技能包放到任意目录（不必是 D 盘，也不必叫 智能体公司）
# 第 2 步：一键初始化（默认 Google 主脑；只有 Claude 就传 claude_brain）
powershell -ExecutionPolicy Bypass -File "08_机房\工具\v0.3\一键初始化公司.ps1" -Brain claude_brain
# 第 3 步：查看三池状态（三张看板已自动生成）
py "08_机房\工具\v0.3\hand_switch.py" status
```

`一键初始化公司.ps1` 会自动：创建完整公司目录骨架、探测本机 Antigravity / Clash Verge / WorkBuddy / Ollama 路径、从模板生成 `company_config.local.json`、按 `-Brain` 选定主脑、初始化空账本并渲染三张看板。

- 想换目录：加 `-HomePath "E:\my_company"`。
- 已存在本地配置时**默认不覆盖**，只补齐缺失键；确需重建才加 `-Force`。
- 有 plugin-vault 时加 `-Vault "D:\path\to\plugin-vault"`。

## 一、脚本与配置清单（`scripts/`）

| 文件 | 用途 |
|---|---|
| `init_company.py` | 一键初始化：建目录、探测软件、生成 portable 本地配置、选主脑、初始化账本、渲染看板；已有配置默认保护不覆盖 |
| `paths_util.py` | 公共路径解析（纯标准库）：公司根优先 `AGENT_COMPANY_HOME`，否则按脚本位置上推三级；`resolve_company_path` 支持配置相对路径；`plugin-vault` 依次读取 `PLUGIN_VAULT_HOME`、`plugin_vault_dir`、脚本位置自动上推，未配置返回 `None` 不崩溃 |
| `task_ledger.py` | 读写唯一真相账本 `<公司根>\_同步\tasks_v03.json`，强制校验 `hands` 开关（禁用手拒绝记账并返回 exit `3`），自动渲染任务总看板 |
| `hand_switch.py` | 三池统一开关与派单入口：`status` / `enable` / `disable` / `toggle` / `check` / `dispatch` / `set-primary` / `set-mode` / `add` / `remove`，支持 `--pool auto\|brains\|hands\|channels`；`antigravity_brain` 自动映射 `brains.google_gemini`；强制至少保留 1 个开启大脑（exit `2`） |
| `切换手开关.ps1` | PowerShell 一键开关包装（`-On` / `-Off` / `-Toggle` / `-Check` / `-Json` / `-Pool` / `-SetPrimary` / `-SetMode`） |
| `一键初始化公司.ps1` | PowerShell 薄封装，调用 `py init_company.py` |
| `feishu_notify.py` | 零依赖发送飞书交互卡片（`accepted` / `approval` / `delivered` / `digest`、HMAC-SHA256 加签、`--dry-run`） |
| `closed_loop_bus.py` | v0.4.3 确定性闭环派单与回执总线：`dispatch`（校验手开关与 `--pkg` 后落账并强制发 `accepted` ACK）与 `sweep`（`bus_seen.json` 幂等扫回执、生成 `REVIEW-*.md`、推 `delivered` 卡、20m SLA 超时告警），零黑盒规范见仓库 `docs/CLOSED_LOOP_ARCHITECTURE.md` |
| `closed_loop_sweep.ps1` / `安装闭环总线任务.ps1` / `run_hidden.vbs` | PowerShell 5.1 闭环巡检封装与 Windows 每 2 分钟无弹窗隐藏计划任务安装/状态查询/卸载（首次安装自动 `--init-baseline`） |
| `feishu_bridge.py` / `feishu_bridge_ctl.ps1` | v0.4.3 手机飞书双向遥控桥：复用 `lark-cli` 长连接，强制 `allowed_feishu_open_ids` 白名单、即时 ACK、四路由（`ping` / 任务 / 量化 / 体检 / DeepSeek->Ollama 兜底）及 `pythonw` 后台启停控制 |
| `deepseek_worker.py` | v0.4.3 纯标准库 DeepSeek 直连执行手：读取 `DEEPSEEK_API_KEY` 或 `deepseek.*` 配置，受 `hands.deepseek_api.enabled` 门禁约束，内置密钥脱敏与 `--dry-run` |
| `start_antigravity_task.ps1` | 上行接单：校验白名单、检查/拉起 Clash Verge 与 Antigravity、登记账本、落盘兜底队列并回执飞书 |
| `ollama_compress.py` | 调用本地 Ollama（默认 `qwen2.5:3b`）预压缩长日志，支持 `--check` |
| `github_scout.py` | 开工前四源检索（vault manifest、vault skills、本地 v0.3、实时 `gh search repos`） |
| `codify_to_vault.py` | 完工后技能沉淀：安全扫描 -> 生成 `SKILL.md` 与 `scripts/` -> 重建 `skills/README.md` -> 提交并推送；镜像目录由 `Path.home()` 与配置 `extra_plugin_mirrors` 动态决定 |
| `company_config.template.json` | 无敏感信息配置模板：路径一律相对（`_交换区/Trae-工程` 等），本机软件路径与仓库名留空，由初始化脚本探测填写 |
| `run_self_test.ps1` | **13 项**端到端自检（含全新空目录洁净室 Test 13） |
| `company_doctor.ps1` | 一键体检：配置安全基线、Clash/Antigravity/Ollama 在线状态、三池摘要、队列积压、vault 与镜像 SHA256 一致性；支持 `-Full` / `-FixMirror` / `-Json`；**绝不回显密钥明文** |
| `watch_inbox.ps1` | 零算力待接单巡检：空队列静默 exit 0；新工单去重后推飞书汇总卡 |
| `安装待接单巡检任务.ps1` | 后台隐藏计划任务安装/查询/卸载（0 弹窗、0 AI 算力） |

## 二、三池架构与自动协作模式

- **`brains`（主大脑池，1~N）**：`google_gemini`（默认 primary）、`claude_brain`、`openai_codex`、`deepseek_r1`、`grok_brain` 及任意新增脑。`brain_mode: auto` 按启用数量自动切换 `single` / `dual_review` / `council`。
- **`hands`（执行手池）**：`scripts` / `ollama` / `trae` / `gemini_flash` / `dsh` / `workbuddy` / `grok_free` / `deepseek_api` / `claude_auto`；禁用手的派单与记账返回 exit `3`。
- **`channels`（渠道池）**：`feishu`、`local_exchange`、`github_mailbox` 开启；`wechat_work` / `clawchat` / `slack_discord` 预留。
- **换脑铁律（先开后关）**：至少保留 1 个开启大脑；最后一个开启大脑禁止 `disable` / `remove`（exit `2`）。

## 三、常用命令（Windows PowerShell 5.1 + `py`）

```powershell
# 0. 设定工具目录（优先环境变量）
$V03 = if ($env:AGENT_COMPANY_HOME) { Join-Path $env:AGENT_COMPANY_HOME '08_机房\工具\v0.3' } else { Join-Path (Get-Location) '08_机房\工具\v0.3' }

# 1. 初始化与状态
powershell -ExecutionPolicy Bypass -File "$V03\一键初始化公司.ps1" -Brain claude_brain
py "$V03\hand_switch.py" status
py "$V03\hand_switch.py" status --json

# 2. 手 / 渠道开关
py "$V03\hand_switch.py" disable workbuddy
py "$V03\hand_switch.py" disable feishu --pool channels
powershell -ExecutionPolicy Bypass -File "$V03\切换手开关.ps1" -Off workbuddy
powershell -ExecutionPolicy Bypass -File "$V03\切换手开关.ps1" -SetPrimary claude_brain

# 3. 换脑 / 多脑协同
py "$V03\hand_switch.py" enable claude_brain
py "$V03\hand_switch.py" set-primary claude_brain
py "$V03\hand_switch.py" disable google_gemini
py "$V03\hand_switch.py" set-mode council

# 4. 动态增删成员
py "$V03\hand_switch.py" add --pool brains --id qwen_max --label "Qwen 本地主脑" --enabled
py "$V03\hand_switch.py" remove --pool hands --id jianying

# 5. 任务账本
py "$V03\task_ledger.py" create --title "任务标题" --risk L1 --checklist "步骤一;步骤二" --json
py "$V03\task_ledger.py" update --id TASK-20261208-01 --status in_progress --check-index 1
py "$V03\task_ledger.py" digest --json

# 6. 派单与飞书推卡
py "$V03\hand_switch.py" dispatch --hand workbuddy --task-id TASK-20261208-01 --title "示例" --dry-run
py "$V03\feishu_notify.py" --event accepted --task-id TASK-20261208-01 --title "示例" --risk L1 --status queued --dry-run

# 7. 端到端自检（13 项）
powershell -NoProfile -ExecutionPolicy Bypass -File "$V03\run_self_test.ps1"

# 8. 一键体检与待接单巡检
powershell -NoProfile -ExecutionPolicy Bypass -File "$V03\company_doctor.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "$V03\company_doctor.ps1" -Json -Full
powershell -NoProfile -ExecutionPolicy Bypass -File "$V03\watch_inbox.ps1" -DryRun

# 9. v0.4.3 闭环总线与飞书双向桥自检（架构详情见 ../../docs/CLOSED_LOOP_ARCHITECTURE.md）
py "$V03\closed_loop_bus.py" --self-test
py "$V03\closed_loop_bus.py" sweep --dry-run --json
py "$V03\feishu_bridge.py" --self-test
py "$V03\deepseek_worker.py" --prompt "health check" --dry-run --json
powershell -NoProfile -ExecutionPolicy Bypass -File "$V03\安装闭环总线任务.ps1" -Status
```

## 四、可移植性约定（v0.4.2）

- 配置中的 `exchange_dir` / `path` / `exe` 支持**相对路径**：相对值自动拼接到公司根，绝对值保持兼容。
- `plugin_vault_dir` 可为空：为空时 `plugin-vault` 相关能力自动降级并给出友好提示，不会崩溃。
- 镜像目录：默认 `Path.home()/.gemini/config/plugins/agent-company-vault/skills`，其余从 `extra_plugin_mirrors` 读取（默认 `[]`）。
- 模板 `company_config.template.json` 不含个人路径、用户名或仓库名；本机差异由 `init_company.py` 探测后写入 `company_config.local.json`。

## 五、兼容性约定（v0.3 -> v0.4）

- 旧命令 `hand_switch.py disable workbuddy` / `status` / `check` / `dispatch ...` 与 `切换手开关.ps1 -On/-Off/-Toggle/-Check/-Json` 参数、退出码完全不变。
- 旧 ID `antigravity_brain` 自动映射为 `brains.google_gemini`。
- `company_config.local.json` 中的 `feishu_webhook_url`、`feishu_secret`、`allowed_feishu_open_ids` 永不进入本技能包。

## 六、安全红线

1. **严禁自动消耗 Claude**：生产配置必须固化 `"claude_auto_enabled": false` 且 `"hands.claude_auto.enabled": false`。
2. **严禁密钥入库**：`company_config.local.json`、`.env*`、`*secret*`、`*token*`、真实飞书 Webhook URL 与 GitHub PAT 仅保存在本地机房。
3. **编码规范**：Python/JSON/Markdown 统一 UTF-8 无 BOM；含中文的 PowerShell `.ps1` 使用 UTF-8 with BOM；Python 一律通过 `py` 调用。
