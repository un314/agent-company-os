#requires -Version 5.1
# 代理不可用时的 API 提交（内容与本地一致）
$ErrorActionPreference = 'Stop'
$Repo = 'un314/plugin-vault'
$Root = 'D:\github专用仓库\plugin-vault'
$files = @(
  'manifest.json','categories/resources.md','README.md','STATUS.md','PROJECTS.md',
  'projects/shadcn-admin/README.md','scripts/add-shadcn-admin.ps1'
)
$msg = '运维: D 盘工作台、缓存重定向、一键启动'
$t = (& gh auth token).Trim()
$H = @{ 'User-Agent'='trae'; 'Authorization'="Bearer $t"; 'Accept'='application/vnd.github+json' }
$api = "https://api.github.com/repos/$Repo"

$ref = Invoke-RestMethod "$api/git/ref/heads/main" -Headers $H
$baseSha = $ref.object.sha
$baseCommit = Invoke-RestMethod "$api/git/commits/$baseSha" -Headers $H
$treeItems = @()
foreach ($f in $files) {
  $full = Join-Path $Root ($f -replace '/', '\')
  if (-not (Test-Path $full)) { "跳过：$f"; continue }
  $content = [System.IO.File]::ReadAllText($full, [System.Text.Encoding]::UTF8)
  $blob = Invoke-RestMethod "$api/git/blobs" -Method Post -Headers $H -Body (@{ content = $content; encoding = 'utf-8' } | ConvertTo-Json) -ContentType 'application/json'
  $treeItems += @{ path = $f; mode = '100644'; type = 'blob'; sha = $blob.sha }
}
$tree = Invoke-RestMethod "$api/git/trees" -Method Post -Headers $H -Body (@{ base_tree = $baseCommit.tree.sha; tree = $treeItems } | ConvertTo-Json -Depth 5) -ContentType 'application/json'
$commit = Invoke-RestMethod "$api/git/commits" -Method Post -Headers $H -Body (@{ message = $msg; tree = $tree.sha; parents = @($baseSha) } | ConvertTo-Json -Depth 4) -ContentType 'application/json'
$a = Invoke-RestMethod "$api/git/refs/heads/main" -Method Patch -Headers $H -Body (@{ sha = $commit.sha; force = $false } | ConvertTo-Json) -ContentType 'application/json'
"远端 main -> $($a.object.sha)"
