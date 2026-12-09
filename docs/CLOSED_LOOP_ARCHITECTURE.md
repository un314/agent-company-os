# 零黑盒闭环总线与飞书双向桥架构规范（Zero-Black-Box Closed-Loop Architecture）

> 本文档完整披露 **`un314/agent-company-os`（v0.5.0）** 中**统一总入口 `company.py`**、**移动端飞书双向遥控桥**、**确定性闭环派单与回执总线**以及 **DeepSeek 直连执行手**的触发路径、输入输出、状态文件、审计日志、门禁校验与失败兜底机制——**没有任何隐藏逻辑或隐式 AI 轮询（Zero Black Boxes）**。

---

## 1. 全链路闭环流程图（End-to-End Closed-Loop Flow）

```mermaid
flowchart TD
    CLI["本地终端 / Agent 调度<br/>py company.py map [--query ...]"] --> Bus["closed_loop_bus.py / hand_switch.py / task_ledger.py"]
    Phone["手机端飞书（Private / Group Chat）"] -->|"WebSocket 长连接 im.message.receive_v1"| Bridge["feishu_bridge.py<br/>（start/stop/restart/status 原生自管理）<br/>1) sender_type == 'user' 防回环<br/>2) allowed_feishu_open_ids 强白名单<br/>3) message_id 幂等去重<br/>4) 长耗时路由即时回发 ACK"]

    Bridge -->|"ping / 自测"| R_Ping["直接返回进程 PID 与在线时间戳"]
    Bridge -->|"任务：正文 [风险:L1-L3]"| R_Task["start_antigravity_task.ps1<br/>白名单校验 -> 探活 -> 建单 -> 派发队列/直连"]
    Bridge -->|"含 量化 / 行情 / 日报"| R_Quant["QUANT_SYSTEM_DIR / quant_project_dir<br/>调用 cli.py report --sector cn_etf --json"]
    Bridge -->|"含 体检 / 检测一下 / 检查状态"| R_Doc["company_doctor.ps1<br/>6 项环境与镜像哈希健康检查"]
    Bridge -->|"其它自然语言轻问答"| R_Chat["deepseek_worker.py (--json)<br/>失败/禁用/超时 -> 本机 Ollama /api/generate 兜底"]

    MainBrain["主脑 / 调度终端"] -->|"py company.py dispatch"| Dispatch["closed_loop_bus.py dispatch<br/>1) hand_switch.py check (禁用手 exit 3)<br/>2) 校验 --pkg 工单文件存在 (缺失 exit 2)<br/>3) task_ledger.py create (--status queued)<br/>4) 强制触发 feishu_notify.py --event accepted"]

    R_Task --> Ledger["_同步/tasks_v03.json + 04_工作面/v0.3_任务总看板.md"]
    Dispatch --> Ledger
    Dispatch -->|"工单落地"| Hands["Hands 执行手池<br/>Trae-工程 / DSH-运营 / WorkBuddy-办公 / Antigravity-待接单"]

    Hands -->|"写入回执/交付文件"| Exchange["_交换区/*回执*.md · *交付说明*.md · REPORT-*.md"]
    Cron["Windows 隐藏计划任务 AgentCompany_ClosedLoopBus_v04<br/>由 closed_loop_bus.py install-task 注册<br/>每 2 分钟经 wscript + run_hidden.vbs 运行 py closed_loop_bus.py sweep<br/>（0 弹窗 · 0 AI 算力）"] --> Sweep["closed_loop_bus.py sweep"]

    Exchange --> Sweep
    Ledger --> Sweep

    Sweep -->|"mtime_ns + size 比对 _同步/bus_seen.json 幂等判重"| Decision{"检测结果"}
    Decision -->|"新回执 / 文件变更"| ReceiptFlow["1) task_ledger.py update -> status=review<br/>2) 生成 _交换区/Antigravity-待验收/REVIEW-*.md<br/>3) feishu_notify.py --event delivered 推交付卡<br/>4) 持久化 _同步/bus_seen.json"]
    Decision -->|"新待接单 TASK-*.md"| InboxFlow["feishu_notify.py --event accepted 推接单卡<br/>持久化 _同步/bus_seen.json"]
    Decision -->|"queued / in_progress 静默 >= 20 分钟<br/>且距上次告警 >= 60 分钟"| StallFlow["feishu_notify.py --event approval 推超时告警卡<br/>写入 stale_alerts 60m 冷却计时器"]
```

---

## 2. 零黑盒组件透明矩阵（Component Transparency Matrix）

> 以下矩阵与 `skills/agent-company-v03/scripts/` 实际源码及 `py company.py map` 一一对应，所有路径默认基于 `AGENT_COMPANY_HOME`（未设置时由 `paths_util.py` 从脚本目录向上三级自动解析）。

| 脚本 / 组件 | 精确触发方式 | 输入与配置依赖 | 输出与状态文件 | 审计日志 / 可观测位置 | 安全与门禁校验 | 显式失败 / 降级兜底行为 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`company.py`** | `py company.py map [--query <kw>] [--json]` 或 `py company.py <init\|switch\|ledger\|dispatch\|sweep\|bus\|feishu\|notify\|deepseek\|ollama\|scout\|codify\|doctor\|self-test>` | CLI 参数、`skills/agent-company-v03/scripts/` 核心模块 | 终端检索表 / JSON，或原样透传子命令 stdout/stderr 与退出码 | stdout / stderr | 无隐藏副作用；`self-test` 默认运行全量 `py_compile` + `closed_loop_bus.py --self-test` | 子进程可执行文件缺失返回 `127`，其余严格透传底层脚本退出码 |
| **`feishu_bridge.py`** | `py company.py feishu start\|stop\|restart\|status\|run\|self-test`（`start` 经 `pythonw.exe` / `run_hidden.vbs` 无窗口后台拉起；主循环调用 `lark-cli event consume im.message.receive_v1 --as bot`；也兼容 `--status` / `--stop` / `--self-test` / `--simulate` / `--dry-run`） | `08_机房/配置/company_config.local.json`（`allowed_feishu_open_ids`、`ollama_endpoint`、`ollama_model`、`quant_project_dir`、`feishu_bridge_system_prompt`）、环境变量 `LARK_CLI` / `QUANT_SYSTEM_DIR`、飞书上行事件 JSON | `lark-cli im +messages-send --as bot` 回发原会话；状态文件：`_同步/feishu_bridge.pid`、`_同步/feishu_bridge_seen.json`（保留最近 500 条 `message_id`）、`_同步/feishu_bridge_heartbeat.json`（每 60s 刷新） | `08_机房/日志/feishu_bridge.log`（所有写入均经 `sanitize()` 自动脱敏 `ou_***`、`app_secret`、`webhook`、`api_key`、`token`） | 1. 仅处理 `sender_type == "user"`，防止机器人自回环；<br/>2. `allowed_feishu_open_ids` 强制白名单（空白名单或非白名单发件人直接拒绝）；<br/>3. `message_id` 幂等去重；<br/>4. 长耗时路由先发即时 ACK（幂等键 `{message_id}-ack`） | 1. `lark-cli` 断线后按指数退避重连（`2s -> 4s -> ... -> 60s`）；<br/>2. 轻问答调用 `deepseek_worker.py` 失败或空回复时自动降级到本机 Ollama `/api/generate`；<br/>3. 量化目录未配置时返回明确配置提示；<br/>4. 命令超时返回 `124` 并将截断脱敏提示回发，单条异常不崩溃守护进程 |
| **`closed_loop_bus.py`** | 1. 派单：`py company.py dispatch --hand <id> --title <t> --pkg <path> [--risk L1\|L2\|L3]`；<br/>2. 巡检：`py company.py sweep`（或计划任务 `AgentCompany_ClosedLoopBus_v04` 每 2 分钟经 `wscript.exe //B //Nologo run_hidden.vbs py closed_loop_bus.py sweep` 静默执行）；<br/>3. 任务管理：`py company.py bus install-task [--dry-run] [--uninstall]` / `py company.py bus status`；<br/>4. 自检：`py closed_loop_bus.py --self-test` | `company_config.local.json`、`_同步/tasks_v03.json`、`_交换区/` 扫描规则（`Trae-工程/*回执*.md\|*交付说明*.md`、`DSH-运营/_发件/REPORT-*.md\|*回执*.md`、`WorkBuddy-办公/*回执*.md`、`Antigravity-待接单/TASK-*.md`）、`--pkg` 文件、`--stale-minutes`（默认 `20.0`） | 原子写入 `_同步/bus_seen.json`（记录 `mtime_ns + size` 与 `stale_alerts`）；调用 `task_ledger.py` 更新 `_同步/tasks_v03.json` 与 `04_工作面/v0.3_任务总看板.md`（回执将 `queued/in_progress` 推进为 `review`）；生成 `_交换区/Antigravity-待验收/REVIEW-*.md`；调用 `feishu_notify.py` 推卡 | CLI stdout/stderr（`--json` 输出 `scanned_files`、`skipped_files`、`new_receipts`、`new_inbox_tasks`、`stale_tasks`、`errors`、`elapsed_ms`）；状态持久于 `_同步/bus_seen.json` 与任务 `history[]` | 1. `dispatch` 必先经 `hand_switch.py check <hand> --pool hands --json`（禁用手 exit `3`）；<br/>2. 强制检查 `--pkg` 文件存在于磁盘（缺失 exit `2`）；<br/>3. 仅在账本落库 `queued` 后强制发送 `accepted` 卡片；<br/>4. `install-task` 首次建档自动运行 `--init-baseline` 防旧回执重复推送；<br/>5. 超时告警设 `3600s`（60 分钟）冷却并在任务闭环后自动清理计时器 | 1. 禁用手或缺失工单包直接拦截并返回非零退出码，不写入账本；<br/>2. 推卡或账本更新失败会记入 `errors[]` 并返回 exit `1`，同时**不更新** `bus_seen.json`，确保下次巡检自动重试；<br/>3. `--dry-run` 不修改账本、状态文件、计划任务或飞书 |
| **`deepseek_worker.py`** | `py company.py deepseek --prompt "..." [--task-file <path>] [--context-files ...] [--json]`（或由 `feishu_bridge.py` 轻问答路由调用） | `DEEPSEEK_API_KEY` 环境变量（优先）或配置 `deepseek.api_key` / `base_url` / `default_model`、`hands.deepseek_api.enabled`、`--prompt` / `--task-file` / `--context-files`（默认上下文上限 `60000` 字符） | stdout 纯文本或 JSON（`{ok, model, content, reasoning_content, usage, elapsed_sec, out_path}`）；指定 `--out` 时以 UTF-8 写入文件；不写本地状态文件 | stderr 错误输出与 stdout `--json` 元数据；`redact_secrets()` 自动把密钥、`Bearer ...`、`sk-...` 替换为 `[REDACTED]` | 1. 校验 `hands.deepseek_api.enabled`（显式为 `false` 且未传 `--force` 返回 exit `3`）；<br/>2. 校验 `api_key` 非空（缺失 exit `1`）；<br/>3. 校验参数边界（`--max-tokens` / `--timeout` / `--max-context-chars` 非法返回 exit `2`）；<br/>4. `deepseek-reasoner` 自动跳过 `temperature`；<br/>5. `--dry-run` 仅校验不发网络请求 | HTTP 错误、网络异常、超时或响应格式异常统一脱敏输出至 stderr/`--json` 并返回 exit `1`；在 `feishu_bridge.py` 中触发本机 Ollama 兜底 |
| **`task_ledger.py`** | `py company.py ledger <create\|update\|list\|show\|digest\|delete\|render>`（被 `start_antigravity_task.ps1`、`closed_loop_bus.py`、`hand_switch.py` 调用） | `_同步/tasks_v03.json`、`company_config.local.json`（`hands` / `brains` / `channels` 摘要）、任务标题/风险（`L1\|L2\|L3`）/状态/检查项 | 读写唯一真相源 `_同步/tasks_v03.json`；每次写入自动重新渲染 `04_工作面/v0.3_任务总看板.md` | `_同步/tasks_v03.json` 内每条任务的 `history[]` 审计记录与 CLI `--json` 输出 | `check_hand_allowed()` 在 `create`/`update` 前校验 `owner` 与 `hand`：若对应执行手在配置中 `enabled=false`，硬拦截并返回 exit `3`（仅 `--force-disabled-hand` 可显式覆盖） | 账本缺失或为空时自动初始化空结构；JSON 损坏抛出 `ValueError`；禁用手被拒返回 exit `3` 且不落盘 |
| **`hand_switch.py`** | `py company.py switch <status\|enable\|disable\|toggle\|check\|dispatch\|set-primary\|set-mode\|add\|remove>` | `company_config.local.json`（或模板）、`--pool auto\|brains\|hands\|channels`、成员 ID（自动兼容 `antigravity_brain -> brains.google_gemini`） | 原子写入 `company_config.local.json`；自动渲染 `03_手/当前手开关状态看板.md` 与 `02_主脑/当前大脑与渠道状态看板.md`；`dispatch` 联动调用 `task_ledger.py` | CLI `--json` / 文本输出，以及两张自动渲染看板 Markdown | 1. **主脑防断脑铁律**：`min_active_brains >= 1`，禁止禁用/移除最后一个启用大脑（exit `2`）；<br/>2. `locked=true` 成员禁止禁用（exit `2`）；<br/>3. `check` / `dispatch` 遇到禁用手返回 exit `3`，未知 ID 返回 exit `2`；<br/>4. 切换 `claude_auto` 同步更新 `claude_auto_enabled` | 任何门禁违规或参数校验失败立即返回 exit `2`/`3`，原子写机制确保配置文件与看板绝不处于半写入状态 |
| **`feishu_notify.py`** | `py company.py notify --event <accepted\|approval\|delivered\|digest> ...`（被 `closed_loop_bus.py`、`start_antigravity_task.ps1` 调用） | `company_config.local.json`（`feishu_webhook_url`、`feishu_secret`）或 `--webhook` / `--secret` 覆盖、事件类型、任务字段 | 向飞书群自定义机器人 Webhook `POST` 交互式卡片 JSON（`L3` 审批自动切 `red` 模板）；无持久化状态文件 | stdout 发送回执（`SENT event=... task_id=... response=...`）或 `--dry-run` 完整 JSON；stderr 记录错误 | 配置 `feishu_secret` 时自动计算 `timestamp + "\n" + secret` 的 HMAC-SHA256 Base64 签名；卡片页脚强制标明 `Claude 自动消耗=OFF`；密钥不入日志/仓库 | `feishu_webhook_url` 为空且非 `--dry-run` 时返回 exit `2`；HTTP/网络/API 非零错误返回 exit `1`；支持 `--dry-run` 离线验签 |

---

## 3. 审计与自检一键命令（Audit & Verification Commands）

> 在 `08_机房\工具\v0.3`（或已设置 `$env:AGENT_COMPANY_HOME`）下运行以下单行命令，即可核验每条链路的心跳、日志、任务与门禁，无需任何人工猜测：

```powershell
# 1. 检索全系统所有模块、输入输出、日志路径与成本阶梯
py .\company.py map
py .\company.py map --query feishu

# 2. 查看飞书双向桥实时进程、心跳与最近 30 行脱敏日志
py .\company.py feishu status
Get-Content ..\..\_同步\feishu_bridge_heartbeat.json
Get-Content ..\日志\feishu_bridge.log -Tail 30

# 3. 对飞书双向桥做只读预检与离线路由模拟
py .\company.py feishu self-test
py .\company.py feishu --simulate "ping" --dry-run
py .\company.py feishu --simulate "任务：验证闭环链路 风险：L1" --dry-run

# 4. 运行闭环总线隔离沙箱端到端自检（7/7 PASS）
py .\company.py self-test

# 5. 只读预览 _交换区 回执与 SLA 超时状态，并查看计划任务与 bus_seen.json 摘要
py .\company.py sweep --dry-run --json
py .\company.py bus status
py .\company.py bus install-task --dry-run

# 6. 预览闭环派单门禁与 Accepted ACK 卡片（验证禁用手拦截与 --pkg 存在性校验）
py .\company.py dispatch --hand trae --title "只读派单演练" --pkg .\closed_loop_bus.py --dry-run --json

# 7. 校验 DeepSeek Worker 配置、开关门禁与上下文拼装（零网络请求）
py .\company.py deepseek --prompt "health check" --dry-run --json

# 8. 查看三池实时开关状态、任务账本与 13 项全量自检
py .\company.py switch status
py .\company.py ledger list
py .\company.py doctor -Full
```
