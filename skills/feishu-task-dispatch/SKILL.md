---
name: feishu-task-dispatch
description: "飞书指挥群三路由规则（线路 B）：收到白名单用户的「任务：…」消息时自动调用 start_antigravity_task.ps1 上行派单；收到口语化开关指令（如「把腾讯关了」「开启 WorkBuddy」「把主脑换成 Claude」「暂停飞书推送」「看看现在开了哪些大脑和手」）时自动调用 hand_switch.py 代点 brains/hands/channels 三池开关并推送飞书确认卡片；收到「检测一下」「体检」「系统体检」「检查状态」时直接运行 company_doctor.ps1 并回报结果。严禁让用户手敲命令。"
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

## 分支二：口语化一键开关（自动代点，严禁让用户自己敲命令）
当白名单用户发出类似「把腾讯关了」「开启 WorkBuddy」「把主脑换成 Claude」「开启 ChatGPT 和 Claude 多脑模式」「暂停飞书推送」「看看现在开了哪些大脑、手和渠道」等自然语言控制指令时，**你必须立刻在本机执行对应命令**，绝不允许只回复一段命令让用户自己去运行：

### 1. 口语别名 → 池 / ID 映射表

**执行手池 `hands`**
- `腾讯` / `workbuddy` / `微信手` / `企微办公` → `workbuddy`
- `字节` / `trae` / `豆包` / `飞书手` → `trae`
- `dsh` / `运营台` / `harness` / `lens` → `dsh`
- `ollama` / `本地模型` → `ollama`
- `轻骑手` / `flash` / `hydrogen` → `gemini_flash`
- `脚本` / `确定性脚本` → `scripts`
- `grok` / `grok免费版` → `grok_free`
- `deepseek` / `deepseek直连` → `deepseek_api`
- `claude` / `claude自动` → `claude_auto`

**主大脑池 `brains`**
- `谷歌主脑` / `gemini` / `反重力` / `主脑` → `google_gemini`（旧 ID `antigravity_brain` 会自动映射到这里）
- `claude主脑` / `Claude 大脑` → `claude_brain`
- `chatgpt` / `codex` / `openai主脑` → `openai_codex`
- `deepseek主脑` / `r1` → `deepseek_r1`
- `grok主脑` / `外脑` → `grok_brain`

**渠道池 `channels`**
- `飞书` / `飞书推送` → `feishu`
- `本地交换区` / `交换区` → `local_exchange`
- `github` / `任务箱` → `github_mailbox`
- `企微通道` / `企业微信通道` → `wechat_work`
- `clawchat` / `openclaw` → `clawchat`
- `slack` / `discord` → `slack_discord`

### 2. 自动执行动作
- **查询状态**（「看看开了哪些手」「现在主脑是什么模式」「三池状态」）：
  ```powershell
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" status
  ```
  在群里简明回复：当前主脑模式（`single` / `dual_review` / `council`）、主脑、已开启大脑、已开启手与渠道。
- **开启 / 关闭普通手或渠道**：
  ```powershell
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" <enable|disable> <id> [--pool hands|channels]
  py "D:\智能体公司\08_机房\工具\v0.3\feishu_notify.py" --event delivered --task-id "SWITCH-<id>" --title "开关已执行：<id>" --risk L1 --status "<enabled|disabled>" --summary "已按指令自动切换 <id> 开关并更新三池看板"
  ```
- **换脑 / 开多脑**（「把主脑换成 Claude」「开启 ChatGPT 和 Claude 多脑」）：
  ```powershell
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" enable claude_brain
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" set-primary claude_brain
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" disable google_gemini
  ```
  换脑必须先开后关；直接关闭/删除最后一个开启的大脑会返回退出码 `2`，此时先开启替代脑（`claude_brain` / `openai_codex` 等）再重试。
- **新增 / 移除成员**（「新增一个本地 DeepSeek 大脑」「加一个剪映手」）：
  ```powershell
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" add --pool brains --id qwen_max --label "Qwen 本地主脑" --enabled
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" add --pool hands --id jianying --label "剪映手" --enabled
  py "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py" remove --pool hands --id jianying
  ```
- 退出码 `2` 表示被安全红线拦截（例如关闭最后一个开启的大脑）；直接回复明确原因，不要绕开。

---

## 分支三：一键检测 / 系统体检（消息匹配「检测一下」「体检」「系统体检」「检查状态」）
**不要自己东拼西凑命令**，直接执行唯一的体检脚本：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\智能体公司\08_机房\工具\v0.3\company_doctor.ps1"
```

规则：
- 把脚本输出的 6 项体检简报（配置安全基线 / 运行环境 / 三池摘要 / 待接单队列 / Git 与插件镜像 / 全量自检）直接简明回复到飞书群，保留 PASS / WARN / FAIL 状态。
- **严禁**在群消息中输出 Webhook、Secret、Token 等任何凭据明文；脚本本身只回报长度与布尔值。
- 用户要求顺带全量自检时追加 `-Full`；要求自动修复插件镜像时追加 `-FixMirror`（先征得用户同意）。
- 不修改、不重写 `08_机房\工具\v0.3\` 下脚本；不追加其它命令。

---

## 安全红线
- 不在群消息、日志或技能文件中回显 Webhook、Secret 或其它凭据。
- `claude_auto_enabled` 永远保持 `false`。
