<div align="center">

# Agent Company OS

**English** | [简体中文](README.zh-CN.md)

Personal Multi-Agent Company Orchestration System (`un314/agent-company-os`, **v0.5.0**)

Built on a decoupled **Brains / Hands / Channels** three-pool architecture with a unified zero-black-box CLI (`company.py`), deterministic closed-loop task bus, bidirectional Feishu bridge, and 100% Python stdlib core modules.

[![Version](https://img.shields.io/badge/version-v0.5.0-blue.svg)](https://github.com/un314/agent-company-os)
[![Self-Test](https://img.shields.io/badge/self--test-13%2F13%20PASS-brightgreen.svg)](#5-quick-start)
[![Zero Dependencies](https://img.shields.io/badge/Python-stdlib%20only-informational.svg)](#4-repository-structure-and-core-modules)
[![License](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange.svg)](#8-license-and-commercial-authorization)

</div>

---

## 1. Overview

When working across multiple AI tools (Google Antigravity / Gemini, Claude, ChatGPT, DeepSeek, ByteDance Trae, Tencent WorkBuddy, local Ollama, etc.), four recurring engineering bottlenecks emerge:

1. **Compute Mismatch**: Routing deterministic tasks (search, environment health checks, inbox patrols, formatting) to expensive flagship reasoning models.
2. **Vendor & Path Coupling**: Workflows hardcoded to a single model or machine-local paths break when switching primary models or migrating machines.
3. **Cross-Device Fragmentation**: Mobile dispatch (e.g., Feishu) and local automated execution lack a unified task ledger, ACK/delivery loop, and permission gate.
4. **Hidden Wrapper & Black-Box Creep**: Thin wrapper scripts and scattered triggers obscure what runs where, what files are mutated, and where logs live.

**Agent Company OS (`v0.5.0`)** eliminates redundant wrappers and black-box orchestration into a **zero-redundancy 16-file core toolkit** (plus config template) under `skills/agent-company-v03/scripts/`, unified behind a single searchable entry CLI (`py company.py map`).

> **Companion Archive — Reusable Skills & Open-Source Project Catalog**:  
> All 42 general-purpose reusable skills and the 89-project open-source catalog (`catalog/manifest.json`) live in the sibling repository **[un314/agent-projects-library](https://github.com/un314/agent-projects-library)**. `github_scout.py` automatically detects and searches both `agent-company-os` (4 core company skills) and sibling `agent-projects-library` (42 skills + 89 projects) during Search-First checks.

---

## 2. Core Architecture: Three-Pool Decoupling (Brains × Hands × Channels)

```mermaid
flowchart TD
    User["User (Mobile Feishu / Local Terminal)"] --> Channel["Channels Pool<br/>Feishu Command Group · Local Exchange · GitHub Ledger · Reserved WeCom/ClawChat/Slack"]
    Channel --> Brain["Brains Pool (Swappable / Extensible / min_active_brains >= 1)<br/>single · dual_review · council<br/>Supports Google Gemini / Claude / ChatGPT / DeepSeek-R1 / Grok"]

    Brain -->|"Pre-Task Search-First"| Scout["4-Source Scout (py company.py scout)<br/>agent-projects-library (89 projects + 42 skills) + agent-company-os (4 skills) + local scripts + live GitHub"]
    Scout -->|"Task Breakdown + Acceptance Checklist"| Hands{"Lowest-Cost-Tier Dispatch (Hands Pool)"}

    Hands -->|"Deterministic Scripts (Tier 0)"| H1["Local Scripts (company.py / Bus / Ledger / Doctor / Card Push)"]
    Hands -->|"Local Pre-Compression (Tier 1)"| H2["Local Ollama (Log Condensation / Triage / Fallback Chat)"]
    Hands -->|"ByteDance Ecosystem"| H3["Trae CN (Feishu I/O / Batch Execution)"]
    Hands -->|"Lightweight Models"| H4["Fast Models (Flash / Hydrogen)"]
    Hands -->|"Plugin Pipeline / Direct API"| H5["DSH Workbench & DeepSeek API Worker"]
    Hands -->|"Tencent Ecosystem"| H6["Tencent WorkBuddy (WeChat & Office, toggleable anytime)"]

    H1 & H2 & H3 & H4 & H5 & H6 --> Gate["G3 Acceptance Gate + 13 Automated Self-Tests<br/>Zero-Plaintext-Secret Check · Disabled-Hand Hard Block"]
    Gate -->|"Delivery Notice"| Channel
    Gate -->|"Passes Rule-of-Three Reuse Gate"| Vault["Codification (py company.py codify)<br/>Auto-Sanitize → Package SKILL.md → Push to GitHub"]
```

---

## 3. Core Capabilities

* **Unified Searchable Entry CLI (`company.py`)**:
  * `py company.py map [--query <keyword>] [--json]` prints a complete, searchable transparency table of every module in `agent-company-os` (command, purpose, inputs, outputs/state files, log path, and cost tier).
  * Clean pass-through subcommands: `init`, `switch`, `ledger`, `dispatch`, `sweep`, `bus`, `feishu`, `notify`, `deepseek`, `ollama`, `scout`, `codify`, `doctor`, and `self-test`.
* **Swappable Multi-Brain Pool (`brains`)**: Vendor-agnostic. Ships with `google_gemini`, `claude_brain`, `openai_codex`, `deepseek_r1`, and `grok_brain`, plus custom extensions; enforces `min_active_brains >= 1` at the core and supports instant primary-brain switching or switching between `single`, `dual_review`, and `council` collaboration modes.
* **Hard Hand Switches & Dispatch Gates (`hands`)**: Unified management for local scripts, Ollama, Trae, Tencent WorkBuddy, DSH Workbench, DeepSeek API, and lightweight models. Disabled hands are blocked deterministically by `hand_switch.py`, `task_ledger.py`, and `closed_loop_bus.py`.
* **Self-Managing Closed-Loop Bus (`closed_loop_bus.py`)** (see **[docs/CLOSED_LOOP_ARCHITECTURE.md](docs/CLOSED_LOOP_ARCHITECTURE.md)**):
  * `dispatch`: validates hand switch + `--pkg` file presence -> creates `queued` ledger record -> sends forced `accepted` Feishu ACK card.
  * `sweep`: idempotent exchange-folder scan (`bus_seen.json` via `mtime_ns + size`) -> updates ledger to `review` -> generates `REVIEW-*.md` -> pushes `delivered` card -> triggers 20-minute SLA stall alerts (60m cooldown).
  * `install-task` & `status`: natively registers/uninstalls the hidden Windows Scheduled Task `AgentCompany_ClosedLoopBus_v04` (every 2 minutes via `wscript.exe //B //Nologo run_hidden.vbs py closed_loop_bus.py sweep`, with `--dry-run`) and queries task + `bus_seen.json` status without external wrapper scripts.
* **Self-Managing Bidirectional Feishu Bridge (`feishu_bridge.py`)**:
  * Long-connection `im.message.receive_v1` event loop with strict `allowed_feishu_open_ids` enforcement, immediate slow-route ACK, 4-route dispatch (`ping` / Task / Quant / Doctor / Chat), and automatic local Ollama fallback.
  * Native `start` / `stop` / `restart` / `status` / `run` / `self-test` subcommands (detaches via `pythonw.exe` / `run_hidden.vbs` and tracks `_同步/feishu_bridge.pid` + `_同步/feishu_bridge_heartbeat.json`).
* **Search-to-Codification Loop**: `github_scout.py` searches sibling `agent-projects-library` (`catalog/manifest.json` + 42 `skills/`) alongside `agent-company-os` (4 core `skills/`), local tools, and live GitHub; `codify_to_vault.py` enforces regex guards against secrets/webhooks and packages repeatable workflows into `SKILL.md`.
* **Cross-Machine Portability & Clean-Room Verification**: Zero hardcoded usernames or drive letters; verified via clean-room testing in an empty directory (Test 13).

### Related Repositories & Core Docs

* **[un314/agent-projects-library](https://github.com/un314/agent-projects-library)** — Sibling archive holding the **89 open-source project catalog (`catalog/manifest.json`)**, **42 reusable skills (`skills/`)**, and **18 hands-on agent playbooks**.
* **[un314/relationship-memory](https://github.com/un314/relationship-memory)** — Standalone zero-dependency Affective Memory and Relationship State kernel on Node.js 24 SQLite (kept separate so high-frequency engineering logs never overfit affective state).
* **[docs/CLOSED_LOOP_ARCHITECTURE.md](docs/CLOSED_LOOP_ARCHITECTURE.md)** — Zero-black-box trigger, I/O, state, log, and fallback matrix.
* **[docs/MEMORY_BRIDGE.md](docs/MEMORY_BRIDGE.md)** — Single-source-of-truth boundary between workflow tickets (`05_工单`) and memory handoffs (`handoffs`).
* **[docs/ABSORBED_PATTERNS.md](docs/ABSORBED_PATTERNS.md)** — Provenance and engineering standards for watchdog anti-livelock, adversarial final review, desktop/Android automation, and anti-slop rules.

---

## 4. Repository Structure and Core Modules

### 4.1 Top-Level Layout

| Path | Type | Description |
| :--- | :--- | :--- |
| `skills/agent-company-v03/` | Core Engine | Portable Agent Company OS toolkit (`company.py` + 15 zero-redundancy core modules + config template) |
| `skills/overnight-watchdog/` | Core Skill | Overnight batch watchdog, anti-livelock loop probe, intervention cap & `KILL` circuit breaker |
| `skills/tier0-ops-suite/` | Core Skill | Tier-0 deterministic ops suite (G2/G3 quality gates, multi-repo Git fleet status, exchange archiver) |
| `skills/feishu-task-dispatch/` | Core Skill | 3-route Feishu command-group skill template (task dispatch, natural-language pool switching, doctor) |
| `docs/` | Architecture | `CLOSED_LOOP_ARCHITECTURE.md`, `MEMORY_BRIDGE.md`, `ABSORBED_PATTERNS.md` |
| `scripts/` | Repo Utilities | `fetch-project.ps1`, `fetch-skill.ps1`, `sync-skills.ps1`, etc. |

### 4.2 Zero-Redundancy Core Layout (`skills/agent-company-v03/scripts/`)

`company.py` serves as the unified CLI over the 16 core operational files (plus `company_config.template.json`):

| File | Subcommand / Role | Runtime | Responsibility |
| :--- | :--- | :--- | :--- |
| `company.py` | `map` / all pass-throughs | Python stdlib | Unified zero-black-box CLI & searchable module map (`py company.py map [--query ...]`) |
| `init_company.py` | `py company.py init` | Python stdlib | Initializes directory skeleton, detects local software, writes sanitized `company_config.local.json`, renders boards |
| `paths_util.py` | Shared library | Python stdlib | Dynamic path resolution (`AGENT_COMPANY_HOME` -> script-relative -> `Path.home()`; zero hardcoded paths) |
| `hand_switch.py` | `py company.py switch` | Python stdlib | Manages `brains` / `hands` / `channels` pools, primary-brain swaps (`min_active_brains >= 1`), gates & boards |
| `task_ledger.py` | `py company.py ledger` | Python stdlib | Single-source-of-truth task ledger (`_同步/tasks_v03.json`), blocks disabled hands, renders task board |
| `closed_loop_bus.py` | `dispatch` / `sweep` / `bus` | Python stdlib | Deterministic closed-loop bus (`dispatch`, `sweep`, `install-task`, `status`, `--self-test`) |
| `feishu_bridge.py` | `py company.py feishu` | Python stdlib + `lark-cli` | Self-managing Feishu WebSocket bridge (`start`, `stop`, `restart`, `status`, `run`, `self-test`, `--simulate`) |
| `feishu_notify.py` | `py company.py notify` | Python stdlib | Feishu interactive card notifier (`accepted` / `approval` / `delivered` / `digest`, HMAC-SHA256, `--dry-run`) |
| `deepseek_worker.py` | `py company.py deepseek` | Python stdlib | DeepSeek `/chat/completions` worker gated by `hands.deepseek_api.enabled` with secret redaction |
| `ollama_compress.py` | `py company.py ollama` | Python stdlib | Local Ollama log/document pre-compressor (`qwen2.5:3b`, zero cloud token cost) |
| `github_scout.py` | `py company.py scout` | Python stdlib + `gh` | 4-source search (sibling `agent-projects-library` 89 projects + 42 skills, `agent-company-os` 4 skills, local tools, GitHub) |
| `codify_to_vault.py` | `py company.py codify` | Python stdlib | Packages verified skills into `skills/<name>/` with secret regex guards and AGY mirror sync |
| `company_doctor.ps1` | `py company.py doctor` | PowerShell 5.1 | 6-point environment doctor (config baseline, process liveness, pools, inbox backlog, mirror hashes, `-Full`) |
| `run_self_test.ps1` | `py company.py self-test --full` | PowerShell 5.1 | 13 end-to-end automated self-tests (secret-leak guard, brain lock, disabled-hand block, clean-room test) |
| `start_antigravity_task.ps1` | Feishu task intake | PowerShell 5.1 | Allowlist validation -> proxy/client probe -> ledger registration -> API/queue dispatch -> card ACK |
| `run_hidden.vbs` | Windowless launcher | WSH / VBScript | Zero-popup hidden launcher (`SW_HIDE=0`) supporting `.ps1`, `.py`, and CLI commands for scheduled tasks |
| `company_config.template.json` | Config template | JSON | Zero-credential, relative-path three-pool template (`claude_auto_enabled: false`) |

---

## 5. Quick Start

**Prerequisites**: Python 3.11+ (`py` launcher on Windows), Git, PowerShell 5.1+ (optional: GitHub CLI `gh`, local Ollama, sibling `un314/agent-projects-library`).

### 1. Clone Repositories

```powershell
git clone https://github.com/un314/agent-company-os.git E:\agent-workspace\agent-company-os
# Optional: clone sibling reusable skills & 89-project catalog for Search-First
git clone https://github.com/un314/agent-projects-library.git E:\agent-workspace\agent-projects-library
```

### 2. Inspect the Module Map & Initialize Your Workspace

```powershell
cd E:\MyCompany\08_机房\工具\v0.3

# Search all modules, inputs, outputs, logs, and cost tiers
py .\company.py map
py .\company.py map --query feishu

# Initialize with default Google Gemini primary brain (or --brain claude_brain)
py .\company.py init
py .\company.py init --brain claude_brain
```

### 3. Run Self-Tests & Environment Doctor

```powershell
# Fast Python compile + closed-loop bus self-test (7/7 PASS)
py .\company.py self-test

# Full 6-point doctor + 13-test clean-room verification
py .\company.py doctor -Full
```

---

## 6. Roadmap

* **More Brains & Protocol Adapters**: Native MCP integration for OpenAI Codex / Claude Code / DeepSeek-R1; richer `council` cross-review and arbitration workflows.
* **More Collaboration Channels**: Complete adapters for WeCom (`wechat_work`), ClawChat / OpenClaw (`clawchat`), and Slack / Discord / Telegram.
* **Cross-Platform & Observability**: Add `launchd` (macOS) and `systemd` (Linux) patrol/doctor scripts, plus a lightweight local web dashboard for three-pool status and task flow.

---

## 7. Contributing

1. **Open an Issue**: Report cross-platform issues, request new channel/hand adapters, or propose multi-brain orchestration patterns.
2. **Submit a Pull Request**: Keep zero-black-box transparency (`company.py map` updated), zero external Python dependencies, and full self-test coverage.
3. **Security & Testing Requirements**: Never commit real API keys, tokens, webhook URLs, or `.local.json` local configs; `py company.py self-test --full` must pass.

---

## 8. License and Commercial Authorization

This project is licensed under **PolyForm Noncommercial 1.0.0** — see [LICENSE](LICENSE) in the repository root:

* **Free for Noncommercial Use**: Free for personal learning, academic research, personal nonprofit productivity, and open-source community collaboration (forks, PRs, and derivative improvements under the same license).
* **No Unauthorized Commercial Use**: Any commercial use is not free, including but not limited to enterprise production deployment, commercial software / SaaS integration, paid training courses, commercial consulting delivery, or packaged resale.
* **Commercial Licensing**: For commercial use or enterprise collaboration, please contact the author in advance via `dizeyunshuang@outlook.com` (or GitHub `@un314` / repository Issues) to obtain written authorization.
