# 我的 Trae 技能库

本仓库备份本机 `C:\Users\dizey\.trae-cn\skills\` 下的全部技能，每个技能一个独立文件夹。

## 技能清单

- `agent-company-v03` — Agent Company OS (v0.5.0) portable toolkit: unified company.py entry & module map, one-shot init, three-pool switch, task ledger, self-managing closed-loop bus & Feishu bridge, Ollama compressor, sibling library scout, vault codifier, doctor and 13-test clean-room self check.
- `bilibili-audio-transcriber` — Bilibili single video or UGC season audio downloader (WBI + official CDN mirror failover + lossless m4a remux) and anti-truncation Gemini multi-model verbatim Chinese ASR pipeline with chars-per-minute gate.
- `feishu-task-dispatch` — 飞书指挥群三路由规则（线路 B）：收到白名单用户的「任务：…」消息时自动调用 start_antigravity_task.ps1 上行派单；收到口语化开关指令（如「把腾讯关了」「开启 WorkBuddy」「把主脑换成 Claude」「暂停飞书推送」「看看现在开了哪些大脑和手」）时自动调用 hand_switch.py 代点 brains/hands/channels 三池开关并推送飞书确认卡片；收到「检测一下」「体检」「系统体检」「检查状态」时直接运行 company_doctor.ps1 并回报结果。严禁让用户手敲命令。
- `jimeng-drama` — 商品剧情带货、品牌植入和商品拟人短剧使用电商流程。创作短剧、漫剧或有角色和台词的剧情视频时，从剧本写作、角色与场景设计、分镜预演到视频生成和成片后期，各环节都优先使用本技能，也可单独完成其中一项。可从创意、已有剧本或小说起步，批量选题、按不同方向分别写剧本、写分集大纲、修改单集或做剧本医生诊断，支持纯文本交付。可生成角色三视图、场景图、道具图和分镜图，拆镜头、写视频提示词、做白模预演，也可按已有分镜试拍、审片、局部重拍、加字幕并合成整集。支持竖屏多集的真人或动漫作品，可在即梦画布（jimeng-novel CLI）上管理分集节点、素材引用和生成任务。
- `oss-distill-synthesize` — 开源项目取其精华去其糟粕、多源融合进化与强制开源出处溯源规范。用于每日雷达筛选、项目评估、Fork二开与多项目融合。
- `overnight-watchdog` — Overnight batch-task watchdog and anti-livelock toolkit: Tier-0 progress/loop probe, intervention cap, KILL switch, manifest missing-item audit, and Worker/Watchdog prompt generator.
- `tier0-ops-suite` — Agent-company Tier-0 deterministic ops suite: G2/G3 quality gate pre-check, multi-repo Git fleet status, exchange directory archiver/stale detector, and plugin-vault project registrar & count auto-sync.
- `trae-agent-team-rules` — 个人智能体公司三号手（TRAE CN AgentTeam 与飞书机器人 trae团队助理）的官方协作规范、分工边界、四条交接铁律、并发控制与飞书汇报协议。每次在 TRAE AgentTeam 启动团队任务、通过飞书派单或与主脑 Antigravity 协同交付时自动遵循。

## 恢复方式（换电脑 / 重装）

把需要的技能文件夹整体复制回 `C:\Users\dizey\.trae-cn\skills\` 即可，无需其他配置。

## 同步机制

- 本机新增技能 -> 自动复制进本仓库对应文件夹 -> 自动提交并推送到 GitHub
- GitHub 上新增的技能文件夹 -> 自动复制回本机技能目录
- 每天定时执行一次
