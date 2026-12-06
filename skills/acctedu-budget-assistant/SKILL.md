---
name: acctedu-budget-assistant
description: Fill acctedu budget and approval tables through the Smart Cloud Homework Assistant V3 bookmark. Use when the user says 已打开 or 接管, or asks to fill 预算 or 审批 tables. Do not use for unrelated spreadsheets.
---

# Acctedu Budget Assistant

Operate an already logged-in Edge page for cloud.acctedu.com. The user does not learn the panel; the agent does the writing and submitting.

## Preconditions

- Edge is logged in to cloud.acctedu.com and a task is open at the 业务处理 table.
- The bookmark `智慧云作业助手 V3` is installed and clicked once on that page.
- The floating `V3 智能填写` button is visible; click it once to open the panel.
- A completed task only offers 查看题目 and is read-only. Use 重做 only when the user explicitly asks.

## Handoff protocol

The user does three things: log in, open the task and click 业务处理, click the V3 bookmark. Then the agent takes over.

## Look up recorded data

Read `assets/task_index.json`. Tasks are keyed by title keyword (JK008, CLF022, FKSP003, 营业收入, 生产成本, 考核 names, YSTZ001, etc.). Each entry has `seq`, `name`, `steps`, and each step has `sheet` and `writes`.

- `writes` entries are `[row, col, value]`, 0-based, matching SpreadJS.
- If a task is absent or values differ, use the V3 panel 读取表格, inspect the grid, then fill manually.
- `assets/payloads/` contains the original per-step JSON files for reference.

## Execute

1. Open 高级设置 in the V3 panel.
2. Paste one step into 单据 JSON: `{"sheet":"发起流程","writes":[[3,2,"值"]]}`.
3. Click 原始写入 and confirm the status `原始写入 N 格（表名）`.
4. Read the grid with 读取表格; confirm labels and totals.
5. Click the platform 提交 at the top right; wait for the next step to load.
6. Repeat for each recorded step. Click 完成工作 on the final step.
7. Verify the task header shows 重做 or 查看题目.

For a full template of the form `{"steps":[{"sheet":"...","writes":[...]}, ...]}`, 原始写入 starts a multi-step runner. Prefer one step at a time when the platform reloads slowly; the runner's 3.2 s interval may race the page.

## Rules

- Never overwrite formula or locked cells; the writer skips them.
- Do not click 重置, 清空, 重做 or 返回上一步 unless the user asks.
- Budget tables: the 18-type rules and account JSON are in `assets/docs/全量表格填写流程与规则.md`; the V3 一键填写 path uses the same rules.
- Approval and analysis tasks need the recorded per-step writes, not blind derivation.
- Keep one source of truth: update `assets/task_index.json` when a payload changes.

## Troubleshooting

- No table found: the task is not at 业务处理, or the iframe is still loading; wait and click 业务处理 again.
- 原始写入 0 格: the sheet name does not match; click 读取表格 to get the exact name.
- 提交 missing: the next step is still loading; wait 2-3 s.
- Completed task: only 查看题目 is available; 重做 restarts it.

## Cross-machine use

See `references/install.md`. Run `scripts/install-bookmark.ps1` with Edge closed; it backs up the Edge bookmark file, inserts the V3 bookmark, and relaunches Edge. The rest of the skill is data and documentation.

## Curriculum archive and redo plan

Two structured data sources; regenerate output instead of editing Markdown.

- `assets/course/curriculum_blueprint.json` — module/submodule points, knowledge points, KPI library, grading levels, deviation levels, warning thresholds, reward rules. Rebuild with `scripts/build-curriculum.ps1`; it fails when module points, core share (<60), coverage tags, KPI weights or reward-level mapping break.
- `assets/course/redo_tasks.json` — wrong-answer redo queue derived from platform module scores. Rebuild with `scripts/build-redo-tasks.ps1`; it fails when seq 19–39 are incomplete, priority and module mismatch, a listed payload file is absent, or gap totals disagree.

Platform scoring only exposes module-level rates (预算编制 130 / 预算执行 110 / 预算考核 60, total 300), never per-question errors, so redo verification uses module rate change, not cell-level feedback.

## References

- `assets/docs/v3_使用说明.md` — panel usage and gestures.
- `assets/docs/全量表格填写流程与规则.md` — 39 task rules and field mapping.
- `assets/docs/错误日志排查指南.md` — local batch tool logs (not required for the bookmark).
- `references/install.md` — new computer setup.
- `assets/v3.html` — installer page; `assets/v3_url.txt` — compressed bookmark URL.
