---
name: agent-company-v03
description: "Personal agent company v0.4 three-pool toolkit with portable paths_util resolution, hand/brain/channel switch, task ledger, Feishu cards, Ollama compressor, GitHub scout, vault codifier, folded status boards, one-shot company doctor, zero-AI inbox watcher, and 12-test self check."
---

# 智能体公司 v0.4 个人主力生产工具集 (`agent-company-v03`)

本技能封装了「个人智能体公司 v0.4」的 **Tier 0 确定性脚本底座**：在 v0.3 的 `hands` 单池基础上，升级为 **`brains` × `hands` × `channels` 三池可插拔架构**，同时 100% 向后兼容全部 v0.3 命令。所有状态流转、主脑替换、渠道开关、看板渲染、飞书推卡、本地预压缩与知识沉淀，均以 Python (`py`) / PowerShell 5.1 零边际成本执行，并保持 `claude_auto_enabled: false`。

自本版起，全部脚本通过 `paths_util.py` 动态解析路径，**可在任意目录移植运行**，无需修改源码。

## 一、脚本与配置清单（`scripts/`）

| 文件 | 用途 |
|---|---|
| `paths_util.py` | 公共路径解析模块（纯标准库，UTF-8 无 BOM）：公司根目录优先 `AGENT_COMPANY_HOME`，否则按脚本位置上推三级；用户目录统一 `Path.home()`；`plugin-vault` 依次读取 `PLUGIN_VAULT_HOME`、配置项 `plugin_vault_dir`、默认常量 |
| `task_ledger.py` | 读写唯一真相账本 `<公司根>\_同步\tasks_v03.json`，强制校验 `hands` 开关（禁用手拒绝记账并返回 exit `3`），看板头部显示当前主脑模式/主脑/启用大脑/渠道，自动渲染 `<公司根>\04_工作面\v0.3_任务总看板.md` |
| `hand_switch.py` | 三池统一开关与派单入口：`status` / `enable` / `disable` / `toggle` / `check` / `dispatch` / `set-primary` / `set-mode` / `add` / `remove`，支持 `--pool auto\|brains\|hands\|channels`；`antigravity_brain` 自动映射到 `brains.google_gemini`；对 `brains` 池执行关闭/删除时强制 `min_active_brains >= 1`（exit `2`），关闭 `primary` 后自动在剩余开启大脑中提升新主脑；看板采用「在岗精简表 + 折叠备选区」两段式渲染 |
| `切换手开关.ps1` | PowerShell 5.1 一键开关包装脚本（`-On` / `-Off` / `-Toggle` / `-Check` / `-Json` / `-Pool` / `-SetPrimary` / `-SetMode`），通过 `$PSScriptRoot` 自动定位同目录脚本 |
| `feishu_notify.py` | 零依赖发送飞书交互卡片（支持 `accepted` / `approval` / `delivered` / `digest`、HMAC-SHA256 加签与 `--dry-run`） |
| `start_antigravity_task.ps1` | 上行接单脚本：通过 `$PSScriptRoot` 推算公司根目录，校验发件人白名单、检查/拉起 Clash Verge 与 Antigravity、登记账本、直连或落盘兜底队列并回执飞书 |
| `ollama_compress.py` | 调用本地 Ollama（默认 `qwen2.5:3b`）预压缩长日志/长文档，支持 `--check` 健康检查 |
| `github_scout.py` | 开工前四源检索（`plugin-vault/manifest.json`、`plugin-vault/skills/*/SKILL.md`、`08_机房/工具/v0.3/`、实时 `gh search repos`） |
| `codify_to_vault.py` | 完工后技能沉淀：安全扫描拦截敏感信息 -> 生成 `SKILL.md` 与 `scripts/` -> 重建 `skills/README.md` -> 提交并推送 `un314/plugin-vault`；镜像目录使用 `Path.home()` 动态拼接 |
| `run_self_test.ps1` | 12 项端到端自检（含 v0.4 三池、换脑、`min_active_brains`、渠道开关、生产密钥完整性、`paths_util.py` 动态解析、`.py` 硬编码用户路径扫描，以及待接单巡检与一键体检） |
| `company_doctor.ps1` | 一键全套体检（约 0.5 秒）：配置与安全基线、Clash/Antigravity/Ollama 在线状态、三池摘要、待接单积压、`plugin-vault` 与双镜像 SHA256 一致性；支持 `-Full`（串联自检）、`-FixMirror`（自动同步镜像）、`-Json`；**绝不回显密钥明文** |
| `watch_inbox.ps1` | 零算力待接单巡检：空队列立即静默 `exit 0`；发现新 `TASK-*.md` 时经 `_同步\inbox_notified.json` 去重，确保 Clash/Antigravity 在线后推一条飞书汇总卡并写 `08_机房\日志\watch_inbox.log` |
| `安装待接单巡检任务.ps1` | 后台隐藏计划任务 `AgentCompany_WatchInbox_v04` 的安装/查询/卸载（`-Status` / `-Uninstall` / `-IntervalMinutes`），0 弹窗、0 AI 算力；安装前须用户确认 |
| `company_config.template.json` | 无敏感信息配置模板（含 `brain_mode`、5 个 `brains`、6 个 `channels`、10 项 `hands`；实际部署需复制为 `company_config.local.json` 留存本机，严禁入库） |

## 二、三池架构与自动协作模式

- **`brains`（主大脑池，1~N）**：`google_gemini`（默认 `primary` 开启）、`claude_brain`、`openai_codex`、`deepseek_r1`、`grok_brain` 及任意新增脑。`brain_mode: auto` 时按开启数量自动切换：
  - 1 脑 -> `single`（单脑全权）
  - 2 脑 -> `dual_review`（B1 值班 + B2 跨模型主裁）
  - 3+ 脑 -> `council`（B1 值班 / B2 主裁 / B3 附议）
- **`hands`（执行手池）**：`scripts` / `ollama` / `trae` / `gemini_flash` / `dsh` / `workbuddy` / `grok_free` / `deepseek_api` / `claude_auto`；禁用手的派单与记账一律返回 exit `3`。
- **`channels`（渠道池）**：`feishu`（开启）、`local_exchange`（开启）、`github_mailbox`（开启）、`wechat_work` / `clawchat` / `slack_discord`（预留，默认关闭）。
- **换脑铁律（先开后关）**：至少保留 1 个开启大脑；最后一个开启的大脑禁止直接 `disable` / `remove`（exit `2`）。

## 三、常用命令（Windows PowerShell 5.1 + `py`）

```powershell
# 0. 设定工具目录（默认可直接使用环境变量；未设置时按实际部署路径替换）
$V03 = if ($env:AGENT_COMPANY_HOME) { Join-Path $env:AGENT_COMPANY_HOME '08_机房\工具\v0.3' } else { Join-Path (Get-Location) '08_机房\工具\v0.3' }

# 1. 三池状态与看板刷新
py "$V03\hand_switch.py" status
py "$V03\hand_switch.py" status --json

# 2. 手 / 渠道开关（自动定位池，兼容旧命令）
py "$V03\hand_switch.py" disable workbuddy
py "$V03\hand_switch.py" enable grok_free
py "$V03\hand_switch.py" disable feishu --pool channels
powershell -ExecutionPolicy Bypass -File "$V03\切换手开关.ps1" -Off workbuddy
powershell -ExecutionPolicy Bypass -File "$V03\切换手开关.ps1" -Check workbuddy
powershell -ExecutionPolicy Bypass -File "$V03\切换手开关.ps1" -SetPrimary claude_brain
powershell -ExecutionPolicy Bypass -File "$V03\切换手开关.ps1" -SetMode auto

# 3. 换脑 / 多脑协同
py "$V03\hand_switch.py" enable claude_brain
py "$V03\hand_switch.py" set-primary claude_brain
py "$V03\hand_switch.py" disable google_gemini
py "$V03\hand_switch.py" set-mode council

# 4. 动态增删成员
py "$V03\hand_switch.py" add --pool brains --id qwen_max --label "Qwen 本地主脑" --enabled
py "$V03\hand_switch.py" add --pool hands --id jianying --label "剪映手" --enabled
py "$V03\hand_switch.py" add --pool channels --id wechat_work --label "企业微信" --enabled
py "$V03\hand_switch.py" remove --pool hands --id jianying

# 5. 任务账本
py "$V03\task_ledger.py" create --title "任务标题" --risk L1 --checklist "步骤一;步骤二" --json
py "$V03\task_ledger.py" update --id TASK-20261208-01 --status in_progress --check-index 1 --note "开始执行"
py "$V03\task_ledger.py" digest --json

# 6. 派单与飞书推卡
py "$V03\hand_switch.py" dispatch --hand workbuddy --task-id TASK-20261208-01 --title "示例" --instructions "执行步骤" --dry-run
py "$V03\feishu_notify.py" --event accepted --task-id TASK-20261208-01 --title "示例" --risk L1 --status queued --dry-run

# 7. 端到端自检（12 项）
powershell -NoProfile -ExecutionPolicy Bypass -File "$V03\run_self_test.ps1"

# 8. 一键体检与待接单巡检（0 AI 算力）
powershell -NoProfile -ExecutionPolicy Bypass -File "$V03\company_doctor.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "$V03\company_doctor.ps1" -Json -Full
powershell -NoProfile -ExecutionPolicy Bypass -File "$V03\watch_inbox.ps1" -DryRun
```

## 四、兼容性约定（v0.3 -> v0.4）

- 旧命令 `hand_switch.py disable workbuddy` / `status` / `check` / `dispatch ...` 与 `切换手开关.ps1 -On/-Off/-Toggle/-Check/-Json` 参数、退出码约定完全不变。
- 旧 ID `antigravity_brain` 自动映射为 `brains.google_gemini`；原「谷歌锁定」改为「任意时刻至少保留 1 个开启大脑」，`google_gemini` 可被替换。
- `company_config.local.json` 中的 `feishu_webhook_url`、`feishu_secret`、`allowed_feishu_open_ids` 永不进入本技能包。
- 路径解析：`AGENT_COMPANY_HOME` / `PLUGIN_VAULT_HOME` 可覆盖默认位置；未设置时按脚本自身位置与 `Path.home()` 自动推算，无硬编码用户名。

## 五、安全红线

1. **严禁自动消耗 Claude**：生产配置必须固化 `"claude_auto_enabled": false` 且 `"hands.claude_auto.enabled": false`。
2. **严禁密钥入库**：`company_config.local.json`、`.env*`、`*secret*`、`*token*`、真实飞书 Webhook URL 与 GitHub PAT 仅保存在本地机房，禁止传入任何仓库或技能包。
3. **编码规范**：Windows 下 Python 脚本、JSON 与 Markdown 统一使用 **UTF-8 无 BOM**（PowerShell `.ps1` 含中文时使用 UTF-8 with BOM），Python 一律通过 `py` 调用。
