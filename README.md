# Outcome-Driven Autonomous Work System (ODAWS v1.0)

**English** | [简体中文](README.zh-CN.md)

Minimalist, high-autonomy agent execution rules, runtime utilities, and domain skills focused strictly on **output quality (effectiveness)** and **end-to-end speed (efficiency)**.

All legacy administrative workflow components (role-based company metaphors, task ledgers, Kanban boards, work orders, static G0–G4 checklists, and Feishu dispatch pipelines) have been removed.

## Architecture Overview

1. **Engine 1 — Problem Reframing & Verifier-First Execution**: Reframe raw user goals into high-ceiling target states and establish executable objective verifiers before solving.
2. **Engine 2 — Dynamic Routing & Competitive Parallel Solving**: Execute deterministic tasks with code; keep tightly coupled design and reasoning continuous on the strongest model; use parallel multi-strategy competition on high-difficulty open problems and parallel execution on independent subtasks.
3. **Engine 3 — Empirical Verification & Independent Adversarial Critique**: Require real execution evidence before delivery, perform an unbiased defect review, and switch architectures after 2 consecutive failures on the same approach.
4. **Engine 4 — Decision-First Delivery & Lightweight Evolution**: Deliver concise decision packages and persist only executable scripts plus a single-page user preferences file (`rules/PREFERENCES.md`).

## Repository Structure

| Path | Description |
| :--- | :--- |
| `rules/AGENTS.md` | Core ODAWS v1.0 global execution specification (`always_on`). |
| `rules/PREFERENCES.md` | Single-page user preferences and review boundaries (`always_on`). |
| `hooks.json` | Context budget pre-invocation hook configuration. |
| `scripts/runtime/` | Standalone deterministic runtime utilities (silent task launcher, health guard, context budget hook, conversation handoff, static security audit, optional DeepSeek/Ollama runners). |
| `scripts/` | Repository maintenance utilities. |
| `skills/` | Standalone domain skills (see [skills/README.md](skills/README.md)). |

## Anti-Overhead Principles

- **Zero Administrative Overhead**: No boards, ledgers, tickets, or formal retrospective templates that do not directly improve deliverable quality or future execution speed.
- **Artifact as Truth**: Working code, verified data, and final deliverables are the single source of truth.
- **Zero-Secret Baseline**: Never commit `*.local.json`, `.env*`, API keys, tokens, or webhook URLs.
