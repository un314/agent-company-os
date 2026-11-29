# 本机工作台（D 盘）

统一入口：`D:\workbench\bin\wb.cmd`（双击即菜单）。

## 布局

| 位置 | 内容 |
|---|---|
| `D:\workbench\bin\` | 启动脚本：`wb.cmd`、`ollama.cmd`、`moneyprinter.cmd`、`mineradio.cmd`、`ziwei.cmd` |
| `D:\workbench\cache\` | pip / npm / HF / torch / uv / playwright / modelscope 缓存 |
| `D:\workbench\temp\` | 各应用临时目录 |
| `D:\github专用仓库\plugins\` | 常驻项目代码 |
| `D:\ollama-models\` | 本地模型（qwen2.5:3b、qwen2.5:0.5b） |
| `D:\github专用仓库\plugin-vault\skills\` | 技能，Trae 通过 junction 加载 |

## 随时可用

- 本地模型：`bin\ollama.cmd`，实测 0.7s 出结果
- 短视频：`bin\moneyprinter.cmd` → 127.0.0.1:8501
- 音乐：`bin\mineradio.cmd`
- 排盘：`bin\ziwei.cmd` → localhost:3000
- 设计：Trae 里说「用 impeccable 审一下这个页面」
- 技能类：agency-agents / superpowers / 女娲 / 达尔文，直接说名字即可
- 按需项目：`bin\wb.cmd` 选 6，或 `scripts\fetch-project.ps1 -Name <项目>`
- 按需技能：`scripts\fetch-skill.ps1 -Preset aris -Path skills/<名字>`

## 缓存重定向（用户环境变量）

`OLLAMA_MODELS`→`D:\ollama-models`；`PIP_CACHE_DIR`、`npm_config_cache`、`HF_HOME`、`TORCH_HOME`、`UV_CACHE_DIR`、`PLAYWRIGHT_BROWSERS_PATH`、`MODELSCOPE_CACHE` 全部指向 `D:\workbench\cache\*`。启动脚本另把 `TEMP`/`TMP` 指到 `D:\workbench\temp`。原 C 盘 pip 缓存 540MB 已整体迁移。

系统级 TEMP 未改，避免影响系统稳定性；只在这些应用进程内重定向。

## 规矩

- 常驻 = 基础能力、高频、大用量；其余只在云端登记，按需取、跑完清。
- 所有项目、模型、缓存只落 D 盘。
