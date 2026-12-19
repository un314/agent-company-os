param(
  [int]$DelaySec = 0,
  [switch]$Relaunch
)

$ErrorActionPreference = 'Continue'
$nodeExe = 'C:\Users\dizey\AppData\Local\Programs\nodejs\node.exe'
$zhDir   = 'D:\智能体公司\08_机房\工具\antigravity-chinese'
$locJs   = Join-Path $zhDir 'localize.js'
$logFile = 'D:\智能体公司\09_杂物\工作记录_可随时清理\01_巡检与运行日志\antigravity_auto_zh.log'
$launcherVbs = 'C:\Users\dizey\AppData\Local\AntigravityLauncher\launch-with-proxy.vbs'

$logDir = Split-Path $logFile -Parent
if (!(Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }

function Write-Log($msg) {
  $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
  Add-Content -Path $logFile -Encoding UTF8 -Value "[$ts] $msg"
}

if (!(Test-Path $nodeExe) -or !(Test-Path $locJs)) {
  Write-Log "缺少 node 或 localize.js，退出"
  exit 1
}

$env:HTTP_PROXY  = 'http://127.0.0.1:7897'
$env:HTTPS_PROXY = 'http://127.0.0.1:7897'
$env:NO_PROXY    = 'localhost,127.0.0.1'

if ($DelaySec -gt 0) {
  Write-Log "延迟 ${DelaySec}s 后开始自动恢复汉化..."
  Start-Sleep -Seconds $DelaySec
}

Set-Location $zhDir
$raw = (& $nodeExe $locJs --check-status 2>&1 | Out-String)
Write-Log ("check-status 返回长度=" + $raw.Length)

if ($raw -match '"isLocalized"\s*:\s*true') {
  Write-Log "当前已是汉化状态，直接跳过"
  exit 0
}

if ($Relaunch) {
  Write-Log "先结束 Antigravity 进程以解除 app.asar 文件锁..."
  Get-Process -Name 'Antigravity','language_server*' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 2
}

Write-Log "执行 node localize.js --auto-restore --fetch-remote ..."
$out = (& $nodeExe $locJs --auto-restore --fetch-remote 2>&1 | Out-String)
$code = $LASTEXITCODE
Write-Log ("auto-restore 退出码=$code")
if ($out) {
  $trimmed = $out.Trim()
  if ($trimmed.Length -gt 600) { $trimmed = $trimmed.Substring(0, 600) }
  Write-Log ("输出摘要: " + ($trimmed -replace "`r?`n", " | "))
}

if ($Relaunch -and (Test-Path $launcherVbs)) {
  Write-Log "通过 launch-with-proxy.vbs 重新拉起全中文 Antigravity..."
  Start-Process -FilePath 'wscript.exe' -ArgumentList "//B //Nologo `"$launcherVbs`"" -WindowStyle Hidden
}