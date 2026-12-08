# 部署状态（2026-11-25）

## 仓库结构

| 项 | 说明 |
|---|---|
| 唯一仓库 | `plugin-vault`（不再为单个项目新建仓库） |
| 分类索引 | `categories/` 4 类：AI 38、资源 18、生活与科技 15、浏览器引擎 3 |
| 技能备份 | `skills/` 46 个（`my-skills` 内容已并入；本机目录是指向此处的 junction） |
| 清点总数 | 89 个项目，全部登记在 `manifest.json` |

## 2026-11 批次（开源项目与技能仓库盘点）

新增 25 条登记，详见 `docs/batch-2026-11.md`。其中两个技能已落地可用：

| 技能 | 来源 | 状态 |
|---|---|---|
| `nuwa-skill` | alchaincyf/nuwa-skill | ✅ 已就位，可直接触发 |
| `darwin-skill` | alchaincyf/darwin-skill | ✅ 已就位，可直接触发 |

其余（dify / open-webui / ollama / ARIS / scientific-agent-skills 等）仅登记上游与运行方式，未镜像代码：ARIS 38MB、科学技能库 471MB、Dify 与 Open WebUI 均为数百 MB，整包进仓库会让备份失去意义。

## 2026-11-26 三项收尾

| 事项 | 结果 | 文档 |
|---|---|---|
| 设计技能择优 | 只留 `impeccable`（4.11.0，实测引擎可跑）；taste-skill / frontend-design / frontend-skill / web-design-guidelines 已停用并删除文件（git 历史可恢复） | `docs/design-skills.md` |
| 大技能包按需取 | 新增 `scripts/fetch-skill.ps1`：稀疏克隆单个技能到 `%TEMP%`，用完 `-Clean`；ARIS 91 个、科学库 177 个均不常驻 | `docs/on-demand-skills.md` |
| 组件盘点 | Node/Python/Git/ffmpeg/Ollama 已就绪；Docker、Go、Rust 未装，且 C 盘仅剩 4.1GB，不新装，容器类项目留云端 | `docs/component-audit.md` |
| 存放分级 | 41 个常驻、23 个按需、3 个归档；按需项目不下载，`scripts/fetch-project.ps1` 临时取用 | `README.md` 第 4 条 |
| 项目目录 | 67 个项目各建 `projects/<名字>/README.md`，总索引 `PROJECTS.md`，均可一键跳上游 | `PROJECTS.md` |
| Ollama 迁移 | `OLLAMA_MODELS=D:\ollama-models`；1.8GB 模型搬家，C 盘 4.11→5.9GB，模型与服务均正常 | `docs/component-audit.md` |
| 新增登记 | `Agent-S`（此前已登记）、`MediaCrawler`（71.8k★，多平台爬虫）、`ai-money-maker-handbook`（7.9k★，AI 副业案例）；三者均按需，本机不落地 | `PROJECTS.md` |
| 新增登记 3 | `shadcn-admin`（17k★，Shadcn 后台模板）；按需，本机不落地 | `PROJECTS.md` |
| 装小豆提醒 | `FizzEat/xiaodou-invite-watch` 装到 `D:\workbench\apps`；补 Windows Toast 与文件锁；实测上游 363 条、15 分钟窗口 0 候选 | `PROJECTS.md` |
| 本机工作台 | `D:\workbench`：一键菜单 `wb.cmd`，常驻应用 4 个、本地模型实测可用；所有缓存/临时目录改到 D 盘，C 盘 pip 缓存 540MB 已迁走 | `docs/local-workbench.md` |
| 新增登记 2 | `laya`（35.9k★，非自回归决策引擎）、`WCMigrate`（iOS 微信记录迁移）、`jev`（闭源托管决策模型，只登记 SDK 与周边）；均按需 | `PROJECTS.md` |

## 本轮 7 个项目的部署结果

| 项目 | 本地 | 云端 | 可运行性 |
|---|---|---|---|
| awesome-design-md | ✅ 174 文件 | ✅ fork | 文档类，直接阅读 |
| build-your-own-x | ✅ 5 文件 | ✅ fork | 文档类，直接阅读 |
| awesome-selfhosted | ✅ 7 文件 | ✅ fork | 文档类，直接阅读 |
| awesome-llm-apps | ✅ 1993 文件 | ✅ fork | 子应用需各自装依赖 |
| ai-job-search | ✅ 318 文件 | ✅ fork | 需 Claude Code + 配置 |
| BettaFish | ✅ 294 文件 | ✅ fork | ⚠️ 需 Docker（本机未装） |
| MiroFish | ✅ 127 文件 | ✅ fork | ⚠️ 需 Docker（本机未装） |
| MoneyPrinterTurbo | ✅ 489 文件 + venv | ✅ fork | ✅ 依赖已装（streamlit/moviepy/edge_tts 导入通过） |
| lingbot-touch | ✅ 170 文件 | — （未新建仓库） | ⚠️ 需 `pip install -e .` 与模型权重 |

## 环境事实

- 无 Docker → BettaFish / MiroFish 无法用 docker-compose 启动
- ffmpeg 已装；Python 3.12（Astral）可用；Node 24 可用
- GitHub 直连仍不通；`codeload` 与 `api` 可通，git 协议需代理

## 云端运行时说明

本轮所有项目**只有代码托管**，没有公网访问地址。原因：这些项目（Python 服务、多智能体系统）需要一台云主机 + 域名 + 密钥，当前环境没有可用的云平台凭据。文档类项目可开 GitHub Pages，但仓库本身不是站点。

如需真正的云端访问地址，需要你提供其一：云服务器 SSH、Vercel/Cloudflare 账号授权、或 Docker 部署目标。
