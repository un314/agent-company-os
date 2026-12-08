# Workflow ↔ Memory Bridge Protocol

> 本文档定义 **多智能体公司工作流（`plugin-vault`）** 与 **情感记忆与关系状态内核（`relationship-memory` MCP）** 之间的松耦合桥接协议。

---

## 1. 核心设计原则

1. **单一自然入口，后台静默派活**
   - 老板（使用者）永远只面对**一个自然对话入口**，不需要切换不同“模式”或手动指定任务频道。
   - 当对话中出现具体工程/调研/运维任务时，主智能体在**后台静默拆解并派发子智能体（`hands` 执行手池）**执行，完成后把结果自然汇回主对话；琐碎的构建日志、命令输出与中间工单流转**不灌入**情感记忆模型，避免多因子过拟合。
2. **反游戏化原则（Anti-Gamification）**
   - **任何一次自然的对话、提问、吐槽或协作都会自然推动关系演化**；系统不设“固定几条刷好感渠道”，明确拒绝游戏化的好感度条与水词刷分。
3. **松耦合标准协议**
   - 两个仓库完全独立运行，零硬编码交叉依赖；仅通过 `relationship-memory` 暴露的标准 stdio MCP 协议（`node bin/mcp.js`）按需联动。

---

## 2. 唯一事实源边界（Source-of-Truth Boundary：文档跟项目走，记忆跟人走）

为避免双写冲突与状态漂移，两个系统的数据所有权按「**文档跟项目走，记忆跟人走**」原则严格切分：

| 数据域 | 唯一事实源（Owner） | 存储位置 / 载体 | 职责边界 |
| :--- | :--- | :--- | :--- |
| **项目文档与工程交接产物** | **对应工作区项目文件夹** | 各项目目录（需求 / 架构 / 代码 / 项目进度文档） | 所有面向项目的正式文档与成果跟项目走、跟 Git 走 |
| **任务工单与全量台账** | `plugin-vault` | `05_工单/` + `_同步/tasks_v03.json` | 工单生命周期（创建、派发、验收门禁、完成归档）、三池硬开关拦截、飞书卡片回执 |
| **轻量会话断点路标** | `relationship-memory` | SQLite `handoffs` 表 | **仅存极轻量的会话恢复路标**（指向当前项目目录与下一步），每次写入自动关闭上一条 open handoff，**绝不替代项目文件夹文档与工单台账** |
| **智能体个人经验与交互记忆** | `relationship-memory` | SQLite `work_memories`（FTS5） | 智能体在相处与协作中沉淀下来的个人复盘感悟、老板偏好、踩坑记忆（支持 `active / superseded` 时序替代链） |
| **情感状态、画像与关系账本** | `relationship-memory` | SQLite `asm_state` / `impressions` / `relation` / `events` | 只吸收真实自然互动中的语义线索，与高频工程日志隔离 |

```mermaid
flowchart LR
    Boss["老板 / 使用者<br/>（单一自然对话入口）"] --> Main["主对话智能体"]

    Main -->|"后台静默派活"| PV["plugin-vault<br/>05_工单 & tasks_v03.json<br/>（任务台账唯一事实源）"]
    PV -->|"执行手池：脚本 / Ollama / Trae / WorkBuddy"| Main

    Main -->|"1. 会话启动：employee_boot(tier='auto')"| RM["relationship-memory MCP"]
    Main -->|"2. 轮次沉淀：memory_record(userText, assistantText, perceived?)"| RM
    Main -->|"3. 会话结束：handoff_save + sleep_consolidate"| RM
```

---

## 3. 三个标准 MCP 挂接点（Exact 3 Hook Points）

整个桥接链路只要求在以下 **3 个时机**调用 `relationship-memory` MCP 工具：

### Hook 1 — 会话启动（Session Start）
在开场或切换项目上下文时，调用 `employee_boot` 拉取限预算启动卡：

```json
{
  "tool": "employee_boot",
  "arguments": {
    "agentId": "hakimi",
    "userId": "boss",
    "project": "plugin-vault",
    "tier": "auto",
    "tokenBudget": 600
  }
}
```

- `tier: "auto"`：由记忆内核根据时间间隔（如长时间静默）、未结冲突、活跃交接快照自动决定加载深度，兼顾省 Token 与上下文连贯性。
- 返回结果只作为内部上下文注入，不直接向用户暴露原始卡片或数值。

### Hook 2 — 对话轮次中 / 轮次后（During / After Turn）
在有实质内容的自然对话轮次完成后（跳过纯水词如“嗯/好的/收到”），双向调用 `memory_record`：

```json
{
  "tool": "memory_record",
  "arguments": {
    "mode": "interaction",
    "agentId": "hakimi",
    "userId": "boss",
    "project": "plugin-vault",
    "userText": "这破 bug 折腾半天终于修好了，谢谢你帮我兜底",
    "assistantText": "根因锁住了就踏实了，回归测试我也顺手跑过了，全绿。",
    "perceived": {
      "target": "task",
      "intent": "gratitude_after_collab"
    }
  }
}
```

- **双向记录**：同时传入 `userText` 与 `assistantText`，让关系记忆完整保留“对方说了什么 + 助手如何回应”。
- **可选 `perceived`**：主对话模型可直接透传已理解的结构化感知线索（如情绪指向对象、语境意图），避免离线规则词典误判（例如把“吐槽 Bug”误判为“攻击助手”）；未提供时自动回退本地确定性规则。
- 若本轮同时产生了可跨会话复用的关键工作结论，可将 `mode` 设为 `"both"` 并附带 `kind / title / content`（或单独以 `mode: "work"` 记录）。

### Hook 3 — 会话结束（Session End）
在阶段性收尾或即将关闭长对话时，依次执行断点交接与离线睡眠整理：

1. **保存活跃会话恢复快照**（`handoff_save`）：
   ```json
   {
     "tool": "handoff_save",
     "arguments": {
       "agentId": "hakimi",
       "userId": "boss",
       "project": "plugin-vault",
       "goal": "完成 v0.3 真实感评测与桥接协议文档",
       "completed": ["新增 16 场景基准集", "补齐桥接协议文档"],
       "decisions": ["05_工单 归 plugin-vault，handoffs 仅存会话恢复快照"],
       "touchedFiles": ["docs/MEMORY_BRIDGE.md", "README.md"],
       "openIssues": ["等待 Wave 2 引擎升级后跑 REALISM_STRICT=1"],
       "nextStep": "执行 Wave 2 情感冷却与目标消歧改造"
     }
   }
   ```
2. **触发离线睡眠巩固**（`sleep_consolidate`，0 云端 Token）：
   ```json
   {
     "tool": "sleep_consolidate",
     "arguments": {
       "agentId": "hakimi",
       "userId": "boss",
       "force": false
     }
   }
   ```
   - `force: false` 按巩固债务自动决定是否执行重放、episode 压缩与记忆强度调整；需要强制整理时设为 `true`。

---

## 4. 安全与防噪音红线

- **绝不把工单全量 JSON、长终端日志、密钥/Token/Webhook 写入 `relationship-memory`**。
- **不在 `handoffs` 中维护历史工单列表**；历史工单的查询与审计统一回到 `plugin-vault` 的 `05_工单/` 与 `task_ledger.py`。
- 两个仓库各自独立测试与演进，MCP 协议层保持向后兼容。
