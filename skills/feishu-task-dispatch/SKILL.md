---
name: feishu-task-dispatch
description: "飞书指挥群双路由规则（线路 B）：收到白名单用户的「任务：…」消息时自动调用 start_antigravity_task.ps1 上行派单；收到口语化手开关指令（如「把腾讯关了」「开启 WorkBuddy」「看看开了哪些手」）时自动调用 hand_switch.py 代点开关并推送飞书确认卡片，严禁让用户手敲命令。"
---

# 飞书接单与口语化手开关（线路 B）

## 触发前置条件（所有分支共用）
- 会话：`智能体公司指挥群`（chat_id `oc_bdbebe401ba93579cb22aa21cc0fc9bd`）。
- 发件人 `open_id` 必须在 `D:\智能体公司\08_机房\配置\company_config.local.json` 的 `allowed_feishu_open_ids` 白名单内。
- 发件人不在白名单或格式不符：不调用任何脚本，直接回复提示。

---

## 分支一：任务派单（消息匹配 `任务：<正文>`）
不要自己思考、拆解或执行任务；只做参数解析，然后调用现成脚本：

```powershell
powershell -ExecutionPolicy Bypass -File "D:\智能体公司\08_机房\工具\v0.3\start_antigravity_task.ps1" -TaskText "<任务正文>" -Risk "<L1|L2|L3>" -SenderId "<发件人open_id>" -Checklist "<检查项>"
```

规则：
- `-Risk` 缺省 `L1`，只接受 `L1`/`L2`/`L3`。
- `-TaskText` 取「任务：」后的全部原文，不概括、不改写。
- `-SenderId` 必须使用消息事件里的发送者 `open_id`，不要猜。
- `-Checklist` 仅在消息提供「检查项：」时传入，分号分隔。
- 不修改、不重写 `D:\智能体公司\08_机房\工具\v0.3\` 下的任何脚本；不追加其它命令。
- 脚本调用完只回报退出码与一行结果；不要替脚本重复发送飞书卡片。

---

## 分支二：口语化一键手开关（自动代点，严禁让用户自己敲命令）
当白名单用户发出类似「把腾讯关了」「开启 WorkBuddy」「关掉 DSH」「打开 Grok」「看看开了哪些手」等自然语言控制指令时，**你必须立刻在本机执行对应命令**，绝不允许只回复一段命令让用户自己去运行：

### 1. 口语别名 → `hand_id` 映射表
- `腾讯` / `workbuddy` / `微信手` / `企微` → `workbuddy`
- `字节` / `trae` / `豆包` / `飞书手` → `trae`
- `dsh` / `运营台` / `harness` / `lens` → `dsh`
- `ollama` / `本地模型` → `ollama`
- `轻骑手` / `flash` / `hydrogen` → `gemini_flash`
- `脚本` / `确定性脚本` → `scripts`
- `grok` / `grok免费版` → `grok_free`
- `deepseek` / `deepseek直连` → `deepseek_api`
- `claude` / `claude自动` → `claude_auto`
- `主脑` / `反重力` → `antigravity_brain`（常驻锁定，不可关闭）

### 2. 自动执行动作
- **查询状态**（「看看开了哪些手」「手开关状态」）：
  ```powershell
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" status
  ```
  在群里简明回复当前已开启与已关闭的手清单。
- **开启 / 关闭某只手**（「把腾讯关了」「开启腾讯」「关掉 DSH」等）：
  ```powershell
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" <enable|disable> <hand_id>
  py "D:\智能体公司\08_机房\工具\v0.3\feishu_notify.py" --event delivered --task-id "SWITCH-<hand_id>" --title "手开关已执行：<hand_id>" --risk L1 --status "<enabled|disabled>" --summary "已按指令自动切换 <hand_id> 开关并更新总看板"
  ```
  若脚本返回退出码 `2`（如尝试关闭锁定的 `antigravity_brain`），直接回复说明主大脑常驻锁定不可关闭。

---

## 安全红线
- 不在群消息、日志或技能文件中回显 Webhook、Secret 或其它凭据。
- `claude_auto_enabled` 永远保持 `false`。
