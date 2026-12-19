<#
.SYNOPSIS
  Antigravity 汉化自动检测与更新自愈脚本（零黑框静默版）
.DESCRIPTION
  - 默认模式（由 launch-with-proxy.vbs 启动前同步调用）：
    若当前版本已汉化，直接退出（不拖慢启动）；
    若检测到官方自动更新覆盖了汉化（isLocalized=false），自动走本地代理拉取匹配补丁并应用。
  - -DelaySec N -Relaunch 模式（用于当前正在运行时的延迟一键恢复）：
    等待 N 秒后自动应用汉化并通过 launch-with-proxy.vbs 重新拉起全中文客户端。
#>
param(
  [int]$DelaySec = 0,
  [switch]$Relaunch
)

$ErrorActionPreference = 'SilentlyContinue'
$nodeExe = 'C:\Users\dizey\AppData\Local\Programs\nodejs\node.exe'
$locJs   = 'D:\智能体公司\08_机房\工具\antigravity-chinese\localize.js'
$logFile = 'D:\智能体公司\09_杂物\工作记录_可随时清理\01_巡检与运行日志\antigravity_auto_zh.log'
$launcherVbs = 'C:\Users\dizey\AppData\Local\AntigravityLauncher\launch-with-proxy.vbs'

$logDir = Split-Path $logFile -Parent
if (!(Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }

function Write-Log($msg) {
  $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
  Add-Content -Path $logFile -Encoding UTF8 -Value "[$ts] $msg"
}

if (!(Test-Path $nodeExe) -or !(Test-Path $locJs)) { exit 0 }

$env:HTTP_PROXY  = 'http://127.0.0.1:7897'
$env:HTTPS_PROXY = 'http://127.0.0.1:7897'
$env:NO_PROXY    = 'localhost,127.0.0.1'

if ($DelaySec -gt 0) {
  Write-Log "延迟 ${DelaySec}s 后开始自动恢复汉化..."
  Start-Sleep -Seconds $DelaySec
}

$raw = & $nodeExe $locJs --check-status 2>$null | Out-String
if (!$raw) { exit 0 }

try {
  $st = $raw | ConvertFrom-Json
} catch {
  exit 0
}

if ($st.status.isLocalized -eq $true) {
  # 已汉化，毫秒级跳过
  exit 0
}

Write-Log ("检测到未汉化/更新覆盖 (当前版本: {0})，开始静默恢复..." -f $st.status.appVersion)
$out = & $nodeExe $locJs --auto-restore --fetch-remote 2>&1 | Out-String
Write-Log ("auto-restore 退出码={0}" -f $LASTEXITCODE)

if ($Relaunch -and (Test-Path $launcherVbs)) {
  Write-Log "通过 launch-with-proxy.vbs 自动重启全中文 Antigravity"
  Start-Process -FilePath 'wscript.exe' -ArgumentList "//B //Nologo `"$launcherVbs`"" -WindowStyle Hidden
}
