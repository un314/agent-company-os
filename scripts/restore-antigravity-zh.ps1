<#
.SYNOPSIS
    一键恢复 Antigravity 2.0 简体中文汉化补丁并自动重启（支持自动检测代理与云端版本校验）。
.DESCRIPTION
    当 Antigravity 官方静默更新覆盖 app.asar 导致界面变回英文时，运行本脚本可自动调用
    antigravity-cn-community/Antigravity-Chinese-Localization 的 --auto-restore --fetch-remote
    安全恢复对应版本汉化（不匹配时自动拦截防白屏），并重新启动 Antigravity。
#>
param(
    [string]$PatchRepoDir = (Join-Path $env:LOCALAPPDATA 'antigravity-chinese'),
    [int]$DelaySec = 0,
    [string]$ProxyUrl = '',
    [string]$LogFile = (Join-Path $env:TEMP 'antigravity_zh_restore.log')
)

$ErrorActionPreference = 'Continue'
function Write-Log([string]$Message) {
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $Message"
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
    Write-Output $line
}

Write-Log '=== 开始执行 Antigravity 一键恢复汉化 ==='
if ($DelaySec -gt 0) {
    Write-Log "等待 $DelaySec 秒..."
    Start-Sleep -Seconds $DelaySec
}

# 自动继承系统代理（若未显式传入 -ProxyUrl）
if (-not $ProxyUrl) {
    $ieProxy = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' -ErrorAction SilentlyContinue).ProxyServer
    if ($ieProxy) {
        $ProxyUrl = if ($ieProxy -match '^https?://') { $ieProxy } else { "http://$ieProxy" }
    }
}
if ($ProxyUrl) {
    $env:HTTP_PROXY = $ProxyUrl
    $env:HTTPS_PROXY = $ProxyUrl
    Write-Log "已启用代理: $ProxyUrl"
}

$localizeJs = Join-Path $PatchRepoDir 'localize.js'
if (-not (Test-Path $localizeJs)) {
    Write-Log "未找到本地汉化仓库 ($PatchRepoDir)，正在自动克隆..."
    git -c http.sslBackend=openssl clone --depth 1 https://github.com/antigravity-cn-community/Antigravity-Chinese-Localization.git $PatchRepoDir 2>&1 | ForEach-Object { Write-Log "  $_" }
}

$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (-not $nodeCmd) {
    Write-Log '[ERROR] 未检测到 Node.js，无法运行 localize.js'
    exit 1
}

Write-Log "运行汉化恢复: $($nodeCmd.Source) $localizeJs --auto-restore --fetch-remote"
& $nodeCmd.Source $localizeJs --auto-restore --fetch-remote 2>&1 | ForEach-Object { Write-Log "  $_" }
$exitCode = $LASTEXITCODE
Write-Log "localize.js 退出码: $exitCode"

Start-Sleep -Seconds 2
$vbsLauncher = Join-Path $env:LOCALAPPDATA 'AntigravityLauncher\launch-with-proxy.vbs'
$agyExe = Join-Path $env:LOCALAPPDATA 'Programs\Antigravity\Antigravity.exe'
if (Test-Path $vbsLauncher) {
    Write-Log "通过代理启动器重启 Antigravity"
    Start-Process -FilePath 'wscript.exe' -ArgumentList "`"$vbsLauncher`""
} elseif (Test-Path $agyExe) {
    Write-Log "重启 Antigravity"
    Start-Process -FilePath $agyExe
}

Write-Log '=== 汉化恢复流程结束 ==='
exit $exitCode