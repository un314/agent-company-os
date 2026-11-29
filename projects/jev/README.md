# jev

- 上游：https://github.com/BillionsBobby/JevRouter
- 分类：AI ｜ 类型：sdk
- 存放：按需（未下载）
- 用途：Jev 闭源托管决策模型：核心不开源，只登记官方路由 SDK 与周边（如 JevRouter，让 LLM 理解任务、Jev 做带概率的路由决策）
- 运行：核心模型走托管接口；SDK 见 JevRouter，按需拉取
- 按需拉取：`powershell -ExecutionPolicy Bypass -File scripts\fetch-project.ps1 -Name jev`（默认临时目录，跑完 -Clean）
- 要转常驻：同上加 `-Keep`，落到 `D:\github专用仓库\plugins\jev`
- 详细说明：暂无（见下方用途与运行）
- 返回总索引：[PROJECTS.md](../../PROJECTS.md)

---

存放规则：基础能力、高频或大用量才常驻 D 盘；其余按需拉取，用完清理。