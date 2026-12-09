<div align="center">

# Agent Company & Plugin Vault

**English** | [简体中文](README.zh-CN.md)

Modular Personal Multi-Agent Orchestration Framework & Open-Source Skill Vault (v0.4.2)

Built on a decoupled **Brains / Hands / Channels** three-pool architecture unifying multi-model collaboration, zero-token script operations, and a standardized skill library.

[![Version](https://img.shields.io/badge/version-v0.4.2-blue.svg)](https://github.com/un314/plugin-vault)
[![Self-Test](https://img.shields.io/badge/self--test-13%2F13%20PASS-brightgreen.svg)](#5-quick-start)
[![Zero Dependencies](https://img.shields.io/badge/Python-stdlib%20only-informational.svg)](#4-repository-structure-and-core-modules)
[![License](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange.svg)](#8-license-and-commercial-authorization)

</div>

---

## 1. Overview

When working across multiple AI tools (Google Antigravity / Gemini, Claude, ChatGPT, DeepSeek, ByteDance Trae, Tencent WorkBuddy, local Ollama, etc.), four recurring engineering bottlenecks emerge:

1. **Compute Mismatch**: Routing deterministic tasks (search, environment health checks, inbox patrols, formatting) to expensive flagship reasoning models.
2. **Vendor & Path Coupling**: Workflows hardcoded to a single model or machine-local paths break when switching primary models or migrating machines.
3. **Cross-Device Fragmentation**: Mobile dispatch (e.g., Feishu) and local automated execution lack a unified task ledger and permission gate.
4. **Lost Operational Know-How**: Proven multi-step procedures stay trapped in chat history instead of becoming repeatable, deterministic scripts.

This repository provides a portable, zero-external-Python-dependency **Three-Pool Decoupled** orchestration base, paired with a structured open-source project manifest (`manifest.json`, currently indexing **89** projects) and a standardized skill vault (`skills/`, currently containing **46** skill packages) to dispatch work across models and local scripts by cost tier.

---

## 2. Core Architecture: Three-Pool Decoupling (Brains × Hands × Channels)

```mermaid
flowchart TD
    User["User (Mobile Feishu / Local Terminal)"] --> Channel["Channels Pool<br/>Feishu Command Group · Local Exchange · GitHub Ledger · Reserved WeCom/ClawChat/Slack"]
    Channel --> Brain["Brains Pool (Swappable / Extensible / min_active_brains >= 1)<br/>single · dual_review · council<br/>Supports Google Gemini / Claude / ChatGPT / DeepSeek-R1 / Grok"]

    Brain -->|"Pre-Task Search-First"| Scout["4-Source Scout (github_scout.py)<br/>manifest index + skills vault + local scripts + live GitHub search"]
    Scout -->|"Task Breakdown + Acceptance Checklist"| Hands{"Lowest-Cost-Tier Dispatch (Hands Pool)"}

    Hands -->|"Deterministic Scripts (Tier 0)"| H1["Local Scripts (Doctor / Patrol / Ledger / Card Push)"]
    Hands -->|"Local Pre-Compression"| H2["Local Ollama (Log Condensation / Triage)"]
    Hands -->|"ByteDance Ecosystem"| H3["Trae CN (Feishu I/O / Batch Execution)"]
    Hands -->|"Lightweight Models"| H4["Fast Models (Flash / Hydrogen)"]
    Hands -->|"Plugin Pipeline"| H5["DSH Workbench (Extension Plugins / Headless Pipelines)"]
    Hands -->|"Tencent Ecosystem"| H6["Tencent WorkBuddy (WeChat & Office, toggleable anytime)"]

    H1 & H2 & H3 & H4 & H5 & H6 --> Gate["G3 Acceptance Gate + 13 Automated Self-Tests<br/>Zero-Plaintext-Secret Check · Disabled-Hand Hard Block"]
    Gate -->|"Delivery Notice"| Channel
    Gate -->|"Passes Rule-of-Three Reuse Gate"| Vault["Codification (codify_to_vault.py)<br/>Auto-Sanitize → Package SKILL.md → Push to GitHub"]
```

---

## 3. Core Capabilities

* **Swappable Multi-Brain Pool (`brains`)**: Vendor-agnostic. Ships with `google_gemini`, `claude_brain`, `openai_codex`, `deepseek_r1`, and `grok_brain`, plus custom extensions; enforces `min_active_brains >= 1` at the core and supports instant primary-brain switching or switching between `single`, `dual_review`, and `council` collaboration modes.
* **Hard Hand Switches & Dispatch Gates (`hands`)**: Unified management for local scripts, Ollama, Trae, Tencent WorkBuddy, DSH Workbench, and lightweight models. Once any hand is disabled, dispatch scripts and the task ledger enforce hard blocks against accidental dispatch; supports natural-language toggle commands.
* **Zero-Token Local Ops Suite (Tier 0)**:
  * `company_doctor.ps1`: Runs a 6-point environment health check in ~0.4s (config baseline, proxy/client/Ollama liveness, three-pool summary, pending inbox queue, and Git/plugin mirror hash consistency).
  * `watch_inbox.ps1` + hidden Windows Scheduled Task: Exits silently on empty queues with zero model token usage; deduplicates new tickets and pushes Feishu alerts when work arrives.
* **Feishu Bidirectional Loop (`channels`)**: Outbound interactive cards signed with HMAC-SHA256 for Feishu group custom bots; inbound allowlist-verified task dispatch, three-pool switching, and health checks.
* **v0.4.3 Transparent Closed-Loop Bus & Bidirectional Bridge** (see **[docs/CLOSED_LOOP_ARCHITECTURE.md](docs/CLOSED_LOOP_ARCHITECTURE.md)** for the zero-black-box audit spec):
  * `closed_loop_bus.py` + `closed_loop_sweep.ps1` / `安装闭环总线任务.ps1`: Deterministic dispatch gates (`hand_switch` + `--pkg` file check + forced `accepted` ACK) and a 2-minute hidden sweep tracking exchange receipts (`bus_seen.json` idempotency), review tickets, `delivered` cards, and 20-minute SLA stall alerts (60m cooldown) with zero AI tokens.
  * `feishu_bridge.py` + `feishu_bridge_ctl.ps1`: Long-connection bidirectional Feishu bridge (`im.message.receive_v1`) with strict `allowed_feishu_open_ids` enforcement, immediate slow-route ACK, 4-route dispatch (`ping` / `Task` / `Quant` / `Doctor` / Chat), and automatic local Ollama fallback.
  * `deepseek_worker.py`: Pure-stdlib DeepSeek `/chat/completions` worker gated by `hands.deepseek_api.enabled` with automatic secret redaction and `--dry-run`.
* **Search-to-Codification Loop**: `github_scout.py` (4-source search) and `codify_to_vault.py` (with regex guards for secrets and webhooks) turn workflows passing the Rule-of-Three reuse gate into parameterized scripts and `SKILL.md` packages.
* **Cross-Machine Portability & Clean-Room Verification**: Zero hardcoded usernames or drive letters; verified via clean-room testing in an empty directory (Test 13)—clone anywhere, initialize, and select your primary brain.

### Related Project: Standalone Affective Memory & Relationship Kernel

* **[un314/relationship-memory](https://github.com/un314/relationship-memory)** — A zero-dependency Affective Memory and Relationship State system built on Node.js 24 built-in SQLite, integrating cognitive psychology, memory neuroscience, and a spiking neuron skeleton (see its [SCIENTIFIC_FOUNDATIONS.md](https://github.com/un314/relationship-memory/blob/main/SCIENTIFIC_FOUNDATIONS.md)), featuring multi-agent isolation, FTS5 working memory, cross-session handoffs, and an MCP server.
* **Repo Separation & Coupling Principles**: Natural conversation, questions, and collaboration drive relationship evolution organically—the system **explicitly rejects gamified "affection bars" or dedicated affinity-grinding channels**. Workflow orchestration and affective memory are deliberately kept in separate repositories so high-frequency engineering logs do not pollute the multi-factor affective model and cause **overfitting or noise distortion**.
* **Bridge Protocol**: The single-source-of-truth boundary between workflow tickets (`05_工单`) and memory handoffs (`handoffs`), along with the 3 standard MCP hook points, is documented in **[docs/MEMORY_BRIDGE.md](docs/MEMORY_BRIDGE.md)**.
* **Absorbed Patterns & Provenance**: Overnight watchdog anti-livelock, multi-brain adversarial final review with `KILL` circuit breaking, accessibility-tree desktop automation (`agent-desktop`), Android device control (`artemis`), and anti-AI-slop prompt standards are documented in **[docs/ABSORBED_PATTERNS.md](docs/ABSORBED_PATTERNS.md)**.

---

## 4. Repository Structure and Core Modules

### 4.1 Top-Level Layout

| Path | Type | Description |
| :--- | :--- | :--- |
| `manifest.json` | Index Data | Structured manifest of **89** open-source projects (upstream repo, type, category, local storage policy, runtime mode) |
| `PROJECTS.md` | Master Index | Human-readable catalog of all indexed projects with upstream and profile links |
| `projects/<name>/README.md` | Project Profiles | Per-project profile (purpose, fetch commands, and caveats) |
| `categories/` | Category Indexes | Domain views: `ai.md` (AI frameworks & agents), `resources.md` (tools & resources), `life-tech.md` (life & tech), `browsers.md` (browser engines) |
| `skills/` | Skill Vault | **46** standardized AI skill packages (`SKILL.md` + `scripts/`), compatible with Antigravity and Trae |
| `scripts/` | Repo Ops | `fetch-project.ps1` (shallow clone to `%TEMP%` on demand, `-Clean` to purge), `fetch-skill.ps1`, `sync-skills.ps1`, `push-api.ps1` |
| `bootstrap.ps1` / `verify.ps1` | Recovery | Directory restoration and usability verification scripts after OS reinstall or machine migration |
| `STATUS.md` | Status Log | Repository maintenance and component deployment snapshot |

### 4.2 Core Skill Package `skills/agent-company-v03/scripts/`

| File | Runtime Dependency | Responsibility |
| :--- | :--- | :--- |
| `init_company.py` / `一键初始化公司.ps1` | Python stdlib | Initializes directory skeleton, detects local tool paths, supports `--brain` primary selection, and generates sanitized local config & dashboard |
| `paths_util.py` | Python stdlib | Dynamic path resolution (`AGENT_COMPANY_HOME` → script-relative → `Path.home()` fallback; zero hardcoded paths) |
| `hand_switch.py` / `切换手开关.ps1` | Python stdlib | Manages CRUD across `brains` / `hands` / `channels`, primary-brain swaps, collaboration mode switching, dispatch gating, and dashboard rendering |
| `task_ledger.py` | Python stdlib | Single-source-of-truth task ledger (`_同步/tasks_v03.json`), blocks disabled hands, and renders the task board |
| `feishu_notify.py` | Python stdlib | Feishu interactive card notifier supporting intake / approval / delivery / summary events, HMAC-SHA256 signing, and `--dry-run` |
| `closed_loop_bus.py` / `closed_loop_sweep.ps1` / `安装闭环总线任务.ps1` | Python stdlib + PS 5.1 | v0.4.3 deterministic closed-loop bus: gated dispatch (`accepted` ACK), 2-min hidden sweep for receipts (`delivered` card + review ticket), and 20-min SLA stall alerts |
| `feishu_bridge.py` / `feishu_bridge_ctl.ps1` | Python stdlib + `lark-cli` | v0.4.3 bidirectional Feishu WebSocket bridge: allowlist enforcement, immediate ACK, 4-route dispatch, DeepSeek chat with Ollama fallback, and start/stop/status wrapper |
| `deepseek_worker.py` | Python stdlib | v0.4.3 DeepSeek direct API worker gated by `hands.deepseek_api.enabled` with secret redaction and `--dry-run` |
| `start_antigravity_task.ps1` | PowerShell 5.1 | Feishu inbound intake: allowlist check → proxy/client probe → ticket creation → direct dispatch or pending queue → card reply |
| `company_doctor.ps1` | PowerShell 5.1 | Local environment doctor: checks config baseline, process liveness, three-pool state, queue backlog, and mirror hashes; supports `-FixMirror` and `-Full` |
| `watch_inbox.ps1` / `安装待接单巡检任务.ps1` | PowerShell 5.1 | Silent background inbox patrol with deduplicated alerts and Windows hidden Scheduled Task registration/removal |
| `ollama_compress.py` | Python stdlib | Calls local Ollama to pre-compress long logs and documents, reducing flagship model token usage |
| `github_scout.py` | Python stdlib + `gh` | 4-source search (local manifest + skill vault + local scripts + live GitHub search) |
| `codify_to_vault.py` | Python stdlib | Packages and pushes skills to the vault with regex blocking for `.local.json` / PATs / webhooks and auto-updates indexes |
| `run_self_test.ps1` | PowerShell 5.1 | **13** end-to-end automated self-tests (secret-leak guard, min-brain guard, disabled-hand block, empty-dir clean-room test) |
| `company_config.template.json` | JSON Template | Relative-path, zero-credential config template (local runtime `company_config.local.json` is gitignored) |

> Also included: `skills/feishu-task-dispatch/SKILL.md`, a 3-route Feishu command-group skill template (task dispatch, three-pool switching, and health check).

---

## 5. Quick Start

**Prerequisites**: Python 3.11+ (`py` launcher on Windows), Git, PowerShell 5.1+ (optional: GitHub CLI `gh`, local Ollama).

### 1. Clone the Repository

```powershell
git clone https://github.com/un314/plugin-vault.git E:\my-agent-vault
```

### 2. Initialize Your Workspace (Optional Primary Brain)

Copy `skills/agent-company-v03/scripts/` to your target workspace directory (e.g., `E:\MyCompany\08_机房\工具\v0.3\`, with the config template under `08_机房\配置\`), then initialize:

```powershell
# Initialize with default Google Gemini primary brain
powershell -ExecutionPolicy Bypass -File .\一键初始化公司.ps1

# Or specify Claude / ChatGPT / DeepSeek as primary brain
py .\init_company.py --brain claude_brain
```

### 3. Run Doctor & All 13 Self-Tests

```powershell
powershell -ExecutionPolicy Bypass -File .\company_doctor.ps1 -Full
```

Outputting `RESULT: ALL 13 TESTS PASSED` confirms the environment is ready. To connect mobile Feishu, add your Feishu bot webhook and allowlisted `open_id` values in the generated `company_config.local.json`.

---

## 6. Roadmap

* **More Brains & Protocol Adapters**: Native MCP integration for OpenAI Codex / Claude Code / DeepSeek-R1; richer `council` cross-review and arbitration workflows.
* **More Collaboration Channels**: Complete adapters for WeCom (`wechat_work`), ClawChat / OpenClaw (`clawchat`), and Slack / Discord / Telegram.
* **Cross-Platform & Observability**: Add `launchd` (macOS) and `systemd` (Linux) patrol/doctor scripts, plus a lightweight local web dashboard for three-pool status and task flow.
* **Skill Vault Expansion**: Continuously codify parameterized, self-tested deterministic skill packages that pass the Rule-of-Three reuse gate.

---

## 7. Contributing

Contributions from developers interested in multi-agent orchestration, low-cost automation workflows, and skill engineering are welcome:

1. **Open an Issue**: Report cross-platform issues, request new channel/hand adapters, or propose multi-brain orchestration patterns.
2. **Submit a Pull Request**:
   * Add new channel adapters (e.g., WeCom, Discord, Telegram) or hand drivers;
   * Contribute parameterized `SKILL.md` packages and deterministic scripts with self-test cases;
   * Improve macOS / Linux compatibility scripts or bilingual documentation.
3. **Security & Testing Requirements**: Never commit real API keys, tokens, webhook URLs, or `.local.json` local configs; new scripts must include test coverage and pass all checks in `run_self_test.ps1`.

---

## 8. License and Commercial Authorization

This project is licensed under **PolyForm Noncommercial 1.0.0** — see [LICENSE](LICENSE) in the repository root:

* **Free for Noncommercial Use**: Free for personal learning, academic research, personal nonprofit productivity, and open-source community collaboration (forks, PRs, and derivative improvements under the same license).
* **No Unauthorized Commercial Use**: Any commercial use is not free, including but not limited to enterprise production deployment, commercial software / SaaS integration, paid training courses, commercial consulting delivery, or packaged resale.
* **Commercial Licensing**: For commercial use or enterprise collaboration, please contact the author in advance via `dizeyunshuang@outlook.com` (or GitHub `@un314` / repository Issues) to obtain written authorization.
