# 我的 Trae 技能库

本仓库备份本机 `C:\Users\dizey\.trae-cn\skills` 下的全部技能，每个技能一个独立文件夹。

## 技能清单

- `acctedu-budget-assistant` — Fill acctedu budget and approval tables through the Smart Cloud Homework Assistant V3 bookmark. Use when the user says 已打开 or 接管, or asks to fill 预算 or 审批 tables. Do not use for unrelated spreadsheets.
- `agency-agents` — 299 个专业角色代理（工程、设计、营销、财务、产品、研究、安全等 19 个部门）。当用户要求以某个专家身份工作，或需要特定领域专家介入时使用。
- `agent-company-v03` — Personal agent company v0.4.2 portable toolkit: one-shot init, three-pool switch, task ledger, Feishu cards, Ollama compressor, GitHub scout, vault codifier, doctor and 13-test clean-room self check.
- `agile-pm-workflow` — Guides novice PMs through a 7-step agile workflow: dialogue-based requirement gathering, drafting PRD skeleton, HTML prototype creation (via frontend-design), mermaid flowcharts, and final PRD with iframe slices.
- `algorithmic-art` — Creating algorithmic art using p5.js with seeded randomness and interactive parameter exploration. Use this when users request creating art using code, generative art, algorithmic art, flow fields, or particle systems. Create original algorithmic art rather than copying existing artists' work to avoid copyright violations.
- `alipay-aipay` — >-
- `archify` — Create validated architecture, workflow, sequence, data-flow, lifecycle/state, ERD, class, tree, timeline, and waterfall diagrams as explorable standalone HTML with dark/light themes, motion and image/SVG/WebM export. Accept requirements or Mermaid; inspect repository evidence for code-backed diagrams. Use when visualizing systems, API calls, pipelines, schemas, histories, timings, or everyday steps, parts, relationships and states. Also turn an answer into a one-page explainer, with the conclusion first, structured panels, native diagrams and charts, when the user asks for a page, an explainer or an answer to share (做成一页, 用页面讲), or proactively when the user's rules opt in with an [archify explainer: ...] line. Not for dashboards.
- `brainstorming` — You MUST use this before any creative work - creating features, building components, adding functionality, modifying behavior, or planning anything new, in software or out of it (a talk, a business, a renovation).
- `brand-guidelines` — Applies Anthropic's official brand colors and typography to any sort of artifact that may benefit from having Anthropic's look-and-feel. Use it when brand colors or style guidelines, visual formatting, or company design standards apply.
- `cet4-sprint` — This skill should be used when the user is preparing for the CET-4 (英语四级) exam and wants a daily, context-based English study session. It builds vocabulary through themed sentences and short passages (not rote memorization) and runs a daily "日课" covering themed vocabulary (with IPA + Chinese), a listening read-aloud passage, a graded reading passage with questions, a writing/translation micro-task, and an English conversation with correction. Always include Chinese translations for all English content. Trigger on mentions of CET-4, 英语四级, 四级冲刺, daily English study, or a request for a study day/lesson.
- `darwin-skill` — 达尔文.skill (Darwin Skill 3.0): evolves and scores SKILL.md files. Use on: 优化skill, skill评分, skill打分, skill体检, 自动优化, 达尔文, darwin, optimize skill. Runs a skill against a bare-model baseline, blind-judges the real outputs, keeps only edits that measurably help and reverts the rest; 9-dim rubric, held-out tests, git rollback, human checkpoints.
- `diagnosing-superpowers` — Use when a superpowers session went wrong and your human partner wants to know why — repeated work, ignored plans, stumbles, poor results, a skill that didn't fire, "it took too long", "why is it so expensive", "what is it doing" — or wants to build a bug report for the superpowers maintainers, for the current session or a past one identified by id or path, on any harness.
- `dispatching-parallel-agents` — Use when facing 2+ independent tasks that can be worked on without shared state or sequential dependencies
- `executing-plans` — Use when executing an implementation plan in the current session as the implementer yourself — your human partner chose inline execution, or no subagent tool is available
- `feishu-task-dispatch` — 飞书指挥群三路由规则（线路 B）：收到白名单用户的「任务：…」消息时自动调用 start_antigravity_task.ps1 上行派单；收到口语化开关指令（如「把腾讯关了」「开启 WorkBuddy」「把主脑换成 Claude」「暂停飞书推送」「看看现在开了哪些大脑和手」）时自动调用 hand_switch.py 代点 brains/hands/channels 三池开关并推送飞书确认卡片；收到「检测一下」「体检」「系统体检」「检查状态」时直接运行 company_doctor.ps1 并回报结果。严禁让用户手敲命令。
- `figma` — Use the Figma MCP server to fetch design context, screenshots, variables, and assets from Figma, and to translate Figma nodes into production code. Trigger when a task involves Figma URLs, node IDs, design-to-code implementation, or Figma MCP setup and troubleshooting.
- `finishing-a-development-branch` — Use when implementation is complete, all tests pass, and you need to decide how to integrate the work
- `gh-cli` — GitHub CLI (gh) comprehensive reference for repositories, issues, pull requests, Actions, projects, releases, gists, codespaces, organizations, extensions, and all GitHub operations from the command line.
- `git-commit` — 'Execute git commit with conventional commit message analysis, intelligent staging, and message generation. Use when user asks to commit changes, create a git commit, or mentions "/commit". Supports: (1) Auto-detecting type and scope from changes, (2) Generating conventional commit messages from diff, (3) Interactive commit with optional type/scope/description overrides, (4) Intelligent file staging for logical grouping'
- `goutoujunshi` — 恋爱军师与情绪支持 skill。用于心动、暧昧、追求、聊天记录或截图分析、约会、关系确认、多人选择、冲突、冷淡、投入失衡、分手、复合、出轨、婚姻或家庭问题；也用于分析关系信号、设计主动推进或退出策略、润色可直接发送的话术，以及把冷读、自然流、Blueprint、Mystery 等经典社交体系转译成真实、互惠、可退出的沟通能力。支持分析ChatLab已有数据和经同意可撤销的长期关系档案，不负责导出聊天软件数据。首次使用时为用户及一个或多个目标对象建立包含 MBTI、主观综合评分和关系背景的档案。
- `iga-pages` — Deploy frontend, full-stack, and AI agent projects to IGA Pages. Use for deployments or IGA Pages development with Pages Functions, logs, @iga-pages/agent, or @iga-pages/blob. Do not use for unrelated backend work.
- `impeccable` — Use when the user wants to design, redesign, shape, critique, audit, polish, simplify, harden, animate, or otherwise improve a frontend interface: websites, landing pages, dashboards, product UI, components, forms, settings, onboarding, empty states, and native iOS or Android screens. Handles UX review, hierarchy, layout, typography, color, motion, UX copy, accessibility, responsive behavior, edge cases, and capturing or documenting design systems (DESIGN.md, tokens). Also for making bland UI bolder, loud UI quieter, or ambitious visual effects. Not for backend-only or non-UI tasks.
- `kingdee-web-autofill` — 金蝶 K3Cloud 与 E云考试平台网页表单自动填写。用于定位同名控件、F7 弹窗选行、三源回读、等待重试、幂等点击、iframe 协作和扩展排障。不用于金蝶 API 或 MCP 对接。
- `mcp-builder` — Guide for creating high-quality MCP (Model Context Protocol) servers that enable LLMs to interact with external services through well-designed tools. Use when building MCP servers to integrate external APIs or services, whether in Python (FastMCP) or Node/TypeScript (MCP SDK).
- `newshub` — >-
- `nuwa-skill` — |
- `overnight-watchdog` — Overnight batch-task watchdog and anti-livelock toolkit: Tier-0 progress/loop probe, intervention cap, KILL switch, manifest missing-item audit, and Worker/Watchdog prompt generator.
- `receiving-code-review` — Use when receiving code review feedback, before implementing suggestions, especially if feedback seems unclear or technically questionable - requires technical rigor and verification, not performative agreement or blind implementation
- `requesting-code-review` — Use when completing tasks, implementing major features, or before merging to verify work meets requirements
- `rpa-yinqi-reconciliation` — 在 cloud.acctedu.com 银企对账实操题中自动填写银行存款余额调节表并保存，并完成 UiPath 工程本地发布。当用户要做银企对账实操题、调节表输入框填不进去、或需要完整复刻本次 RPA 作业时使用。不适用于其他课程任务。
- `scrapling-official` — Scrape web pages using Scrapling with HTTP requests, stealth browsers, JavaScript rendering, browser actions, API response capture, concurrent spiders, and adaptive parsing. Use when asked to scrape, crawl, or extract data from websites; web_fetch fails; the site has anti-bot protections; write Python code to scrape/crawl; or write spiders.
- `shadcn` — Manages shadcn components and projects — adding, searching, fixing, debugging, styling, and composing UI. Provides project context, component docs, and usage examples. Applies when working with shadcn/ui, component registries, presets, --preset codes, or any project with a components.json file. Also triggers for "shadcn init", "create an app with --preset", or "switch to --preset".
- `subagent-driven-development` — Use when executing implementation plans with independent tasks in the current session
- `systematic-debugging` — Use when encountering any bug, test failure, or unexpected behavior, before proposing fixes
- `test-driven-development` — Use when implementing any feature or bugfix, before writing implementation code
- `theme-factory` — Toolkit for styling artifacts with a theme. These artifacts can be slides, docs, reportings, HTML landing pages, etc. There are 10 pre-set themes with colors/fonts that you can apply to any artifact that has been creating, or can generate a new theme on-the-fly.
- `tier0-ops-suite` — Agent-company Tier-0 deterministic ops suite: G2/G3 quality gate pre-check, multi-repo Git fleet status, exchange directory archiver/stale detector, and plugin-vault project registrar & count auto-sync.
- `uipath-exam-env-setup` — 在另一台 Windows 设备复刻本机 UiPath 23.10 考试环境，涵盖安装、账号登录、禁用自动更新、许可与依赖校验、工程迁移、考前自检与回滚。当用户要在机房电脑或新设备配置 UiPath 考试环境时使用，不用于日常流程开发。
- `uipath-studio-automation` — Automate UiPath Studio on Windows through computer-use plus hand-edited XAML. Use when creating, editing, validating, running, or packaging UiPath workflow projects (RPA 财务机器人作业/考试, UiPath Studio 23.10, VB, Windows target, 含经典 Excel 活动). Do not use for web UI automation outside UiPath.
- `using-git-worktrees` — Use when starting feature work that needs isolation from current workspace or before executing implementation plans - ensures an isolated workspace exists via native tools or git worktree fallback
- `using-superpowers` — Use when starting any conversation - establishes how to find and use skills, requiring skill invocation before ANY response including clarifying questions
- `verification-before-completion` — Use when about to claim work is complete, fixed, or passing, before committing or creating PRs - requires running verification commands and confirming output before making any success claims; evidence before assertions always
- `web-artifacts-builder` — Suite of tools for creating elaborate, multi-component claude.ai HTML artifacts using modern frontend web technologies (React, Tailwind CSS, shadcn/ui). Use for complex artifacts requiring state management, routing, or shadcn/ui components - not for simple single-file HTML/JSX artifacts.
- `webapp-testing` — Toolkit for interacting with and testing local web applications using Playwright. Supports verifying frontend functionality, debugging UI behavior, capturing browser screenshots, and viewing browser logs.
- `writing-plans` — Use when you have a spec or requirements for a multi-step task, before touching code
- `writing-skills` — Use when creating new skills, editing existing skills, or verifying skills work before deployment

## 恢复方式（换电脑 / 重装）

把需要的技能文件夹整体复制回 `C:\Users\dizey\.trae-cn\skills` 即可，无需其他配置。

## 同步机制

- 本机新增技能 -> 自动复制进本仓库对应文件夹 -> 自动提交并推送到 GitHub
- GitHub 上新增的技能文件夹 -> 自动复制回本机技能目录
- 每天定时执行一次
