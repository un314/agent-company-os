# Agent Company OS 核心技能库

本仓库收录个人智能体公司编排系统（`un314/agent-company-os`）的 **4 个核心系统技能**；通用可复用技能（42 个）与开源项目索引（89 个）已独立迁至姊妹仓库 `un314/agent-projects-library`。

## 核心技能清单

- `agent-company-v03` — Agent Company OS (v0.5.0) portable toolkit: unified `company.py` entry & module map, one-shot init, three-pool switch, task ledger, self-managing closed-loop bus & Feishu bridge, Ollama compressor, sibling library scout, vault codifier, doctor and 13-test clean-room self check.
- `feishu-task-dispatch` — 飞书指挥群三路由规则（线路 B）：收到白名单用户的「任务：…」消息时自动调用 `start_antigravity_task.ps1` 上行派单；收到口语化开关指令时自动调用 `hand_switch.py` 代点 brains/hands/channels 三池开关并推送飞书确认卡片；收到体检指令时运行 `company_doctor.ps1`。
- `overnight-watchdog` — Overnight batch-task watchdog and anti-livelock toolkit: Tier-0 progress/loop probe, intervention cap, KILL switch, manifest missing-item audit, and Worker/Watchdog prompt generator.
- `tier0-ops-suite` — Agent-company Tier-0 deterministic ops suite: G2/G3 quality gate pre-check, multi-repo Git fleet status, exchange directory archiver/stale detector, and count auto-sync.
