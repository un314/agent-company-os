---
name: agent-company-v03
description: "Personal agent company v0.3 deterministic toolkit: task ledger, hand feature-flag switch, Feishu card notifier, Trae-to-Antigravity launcher, local Ollama compressor, GitHub scout, and vault codifier."
---

# 智能体公司 v0.3 个人主力生产工具集 (`agent-company-v03`)

本技能封装了「个人智能体公司 v0.3」的 **Tier 0 确定性脚本底座**，遵循**三平面解耦架构**与 **0 Claude 自动消耗**（`claude_auto_enabled: false`）原则：凡可通过确定性脚本完成的状态流转、手开关门禁、看板渲染、飞书推卡、本地预压缩与知识沉淀，均以 Python (`py`) / PowerShell 5.1 零边际成本执行。

## 一、脚本与配置清单（`scripts/`）

| 文件 | 用途 |
|---|---|
| `task_ledger.py` | 读写唯一真相账本 `D:\智能体公司\_同步\tasks_v03.json`，强制校验 `hands` 开关（禁用手拒绝记账并返回 exit `3`），自动渲染 `D:\智能体公司\04_工作面\v0.3_任务总看板.md` |
| `hand_switch.py` | 管理 `hands` 开关注册表（`status` / `enable` / `disable` / `toggle` / `check` / `dispatch`），保护 `antigravity_brain` 锁定不可关停，同步 `claude_auto_enabled` 并渲染 `D:\智能体公司\03_手\当前手开关状态看板.md` |
| `切换手开关.ps1` | PowerShell 5.1 一键开关包装脚本（`-On` / `-Off` / `-Toggle` / `-Check` / `-Json`） |
| `feishu_notify.py` | 零依赖发送飞书交互卡片（支持 `accepted` / `approval` / `delivered` / `digest`、HMAC-SHA256 加签与 `--dry-run`） |
| `start_antigravity_task.ps1` | 上行接单脚本：校验发件人白名单、检查/拉起 Clash Verge 与 Antigravity、登记账本、直连或落盘兜底队列并回执飞书 |
| `ollama_compress.py` | 调用本地 Ollama（默认 `qwen2.5:3b`）预压缩长日志/长文档，支持 `--check` 健康检查 |
| `github_scout.py` | 开工前四源检索（`plugin-vault/manifest.json`、`plugin-vault/skills/*/SKILL.md`、`08_机房/工具/v0.3/`、实时 `gh search repos`） |
| `codify_to_vault.py` | 完工后技能沉淀：安全扫描拦截敏感信息 -> 生成 `SKILL.md` 与 `scripts/` -> 重建 `skills/README.md` -> 提交并推送 `un314/plugin-vault` |
| `company_config.template.json` | 无敏感信息配置模板（含 10 项 `hands` 开关注册表；实际部署需复制为 `company_config.local.json` 留存本机，严禁入库） |

## 二、常用命令（Windows PowerShell 5.1 + `py`）

```powershell
# 1. 手开关控制与门禁检查
py D:\智能体公司\08_机房\工具\v0.3\hand_switch.py status
powershell -ExecutionPolicy Bypass -File D:\智能体公司\08_机房\工具\v0.3\切换手开关.ps1 -Off workbuddy
powershell -ExecutionPolicy Bypass -File D:\智能体公司\08_机房\工具\v0.3\切换手开关.ps1 -On grok_free
py D:\智能体公司\08_机房\工具\v0.3\hand_switch.py dispatch --hand workbuddy --task-id TASK-20261208-01 --title "示例" --instructions "执行步骤" --dry-run

# 2. 任务账本：建单、推进与每日汇总
py D:\智能体公司\08_机房\工具\v0.3\task_ledger.py create --title "任务标题" --risk L1 --checklist "步骤一;步骤二" --json
py D:\智能体公司\08_机房\工具\v0.3\task_ledger.py update --id TASK-20261208-01 --status in_progress --check-index 1 --note "开始执行"
py D:\智能体公司\08_机房\工具\v0.3\task_ledger.py digest --json

# 3. 飞书推卡（先 --dry-run 校验载荷，再真实推送）
py D:\智能体公司\08_机房\工具\v0.3\feishu_notify.py --event accepted --task-id TASK-20261208-01 --title "示例" --risk L1 --status queued --dry-run

# 4. 本地 Ollama 健康检查与文本预压缩
py D:\智能体公司\08_机房\工具\v0.3\ollama_compress.py --check
Get-Content .\long_log.txt -Raw | py D:\智能体公司\08_机房\工具\v0.3\ollama_compress.py --max-chars 600

# 5. 开工前四源检索与临时拉取
py D:\智能体公司\08_机房\工具\v0.3\github_scout.py --query "feishu webhook" --limit 5
powershell -ExecutionPolicy Bypass -File D:\github专用仓库\plugin-vault\scripts\fetch-project.ps1 -Repo owner/repo
powershell -ExecutionPolicy Bypass -File D:\github专用仓库\plugin-vault\scripts\fetch-project.ps1 -Clean

# 6. 完工后沉淀技能到 plugin-vault（先 --dry-run）
py D:\智能体公司\08_机房\工具\v0.3\codify_to_vault.py --name my-skill --description "触发词与用途" --body-file .\body.md --files .\tool.py --commit --push --dry-run
```

## 三、安全红线

1. **严禁自动消耗 Claude**：所有生产配置必须固化 `"claude_auto_enabled": false` 且 `"hands.claude_auto.enabled": false`。
2. **严禁密钥入库**：`company_config.local.json`、`.env*`、`*secret*`、`*token*`、真实飞书 Webhook URL 与 GitHub PAT 仅保存在本地机房，禁止传入任何仓库或技能包。
3. **编码规范**：Windows 下 Python 脚本、JSON 与 Markdown 统一使用 **UTF-8 无 BOM**（PowerShell `.ps1` 含中文时使用 UTF-8 with BOM），Python 一律通过 `py` 调用。
