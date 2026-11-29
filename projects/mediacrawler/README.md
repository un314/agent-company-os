# mediacrawler

- 上游：https://github.com/NanmiCoder/MediaCrawler
- 分类：生活与科技 ｜ 类型：python
- 存放：按需（未下载）
- 用途：多平台内容爬虫：小红书/抖音/快手/B站/微博/贴吧/知乎的笔记、视频与评论（与 douyin-downloader 互补，后者只做下载）
- 运行：pip install -r requirements.txt；先填 config 里的 cookie，再 python main.py
- 按需拉取：`powershell -ExecutionPolicy Bypass -File scripts\fetch-project.ps1 -Name mediacrawler`（默认临时目录，跑完 -Clean）
- 要转常驻：同上加 `-Keep`，落到 `D:\github专用仓库\plugins\MediaCrawler`
- 详细说明：暂无（见下方用途与运行）
- 返回总索引：[PROJECTS.md](../../PROJECTS.md)

---

存放规则：基础能力、高频或大用量才常驻 D 盘；其余按需拉取，用完清理。