# laya

- 上游：https://github.com/NandhaKishorM/laya
- 分类：AI ｜ 类型：python
- 存放：按需（未下载）
- 用途：非自回归决策引擎：一次前向给出选择/打分/是非判断，支持 100+ 语言，自带按请求选检查点的路由器（Apache-2.0，35.9k★）
- 运行：按 README 装推理依赖；本地跑需下载对应 checkpoint，显存要求高，建议按需
- 按需拉取：`powershell -ExecutionPolicy Bypass -File scripts\fetch-project.ps1 -Name laya`（默认临时目录，跑完 -Clean）
- 要转常驻：同上加 `-Keep`，落到 `D:\github专用仓库\plugins\laya`
- 详细说明：暂无（见下方用途与运行）
- 返回总索引：[PROJECTS.md](../../PROJECTS.md)

---

存放规则：基础能力、高频或大用量才常驻 D 盘；其余按需拉取，用完清理。