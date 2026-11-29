# xiaodou-invite-watch

- 上游：https://github.com/FizzEat/xiaodou-invite-watch
- 分类：生活与科技 ｜ 类型：python
- 存放：常驻（D 盘）
- 用途：小豆邀请码候选提醒：读第三方公开 JSON，筛最近 15 分钟、6 位字母数字、标为可能可用的码；已加 Windows Toast 与 Windows 文件锁
- 运行：D:\workbench\bin\xiaodou-watch.cmd（持续）或 xiaodou-check.cmd（单次）
- 按需拉取：`powershell -ExecutionPolicy Bypass -File scripts\fetch-project.ps1 -Name xiaodou-invite-watch`（默认临时目录，跑完 -Clean）
- 要转常驻：同上加 `-Keep`，落到 `D:\github专用仓库\plugins\xiaodou-invite-watch`
- 详细说明：暂无（见下方用途与运行）
- 返回总索引：[PROJECTS.md](../../PROJECTS.md)

---

存放规则：基础能力、高频或大用量才常驻 D 盘；其余按需拉取，用完清理。