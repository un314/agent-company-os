# 在新电脑/新会话使用

## 1. 安装技能（让新会话知道流程）

`.skill` 文件实际是 ZIP。把它复制到新电脑后：

```powershell
Copy-Item .\智慧云作业助手.skill .\智慧云作业助手.zip
Expand-Archive .\智慧云作业助手.zip -DestinationPath $env:TEMP\acctedu-skill -Force
Copy-Item $env:TEMP\acctedu-skill\acctedu-budget-assistant $env:USERPROFILE\.trae-cn\skills\ -Recurse -Force
```

如果该电脑使用的是国际版 Trae，把 `.trae-cn` 换成 `.trae`。完成后新会话即可按技能说明接管。

## 2. 安装浏览器书签

1. 完全关闭 Edge（任务栏和后台都不能有 msedge.exe）。
2. 运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\acctedu-budget-assistant\scripts\install-bookmark.ps1 -Launch
```

脚本会先备份 Edge 的 `Bookmarks` 文件，再写入或更新名为 `智慧云作业助手 V3` 的书签。不会改动其他收藏。

3. 打开 Edge，登录 cloud.acctedu.com，收藏栏应出现 `智慧云作业助手 V3`。

## 3. 每道题的操作

1. 打开题目，点「业务处理」；
2. 点一下 `智慧云作业助手 V3` 书签；
3. 对 AI 说「已打开」，由 AI 接管填写与提交。

## 4. 不能跨电脑自动带过去的东西

- 平台的登录状态（Cookie）不会随技能复制，新电脑需要手动登录；
- 已填写/已完成的题目状态保存在平台服务器；
- 浏览器书签在每个新页面都需要点一次，这是浏览器安全限制。

## 5. 依赖

- Windows + Microsoft Edge；
- 目标页面为 cloud.acctedu.com 的 SpreadJS 表格；
- 本技能不需要 Python/Node，书签本身即可运行。
