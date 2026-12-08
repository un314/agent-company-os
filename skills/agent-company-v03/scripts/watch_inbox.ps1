param(
    [switch]$DryRun,
    [string]$QueueDir = ""
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$CompanyRoot = if ($env:AGENT_COMPANY_HOME) { $env:AGENT_COMPANY_HOME } else { (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path }
$ConfigPath = Join-Path $CompanyRoot "08_机房\配置\company_config.local.json"
$ToolDir = Join-Path $CompanyRoot "08_机房\工具\v0.3"
$NotifyScript = Join-Path $ToolDir "feishu_notify.py"
$LogDir = Join-Path $CompanyRoot "08_机房\日志"
$LogPath = Join-Path $LogDir "watch_inbox.log"

if ([string]::IsNullOrWhiteSpace($QueueDir)) {
    $QueueDir = Join-Path $CompanyRoot "_交换区\Antigravity-待接单"
    $StatePath = Join-Path $CompanyRoot "_同步\inbox_notified.json"
} else {
    # 自定义队列（自检/临时）把去重状态放在队列目录内，绝不污染生产 _同步
    $StatePath = Join-Path $QueueDir ".inbox_notified.json"
}

# 0. 空队列：立即静默退出，不调 AI、不发飞书、不写日志
$tickets = @()
if (Test-Path -LiteralPath $QueueDir) {
    $tickets = @(Get-ChildItem -Path $QueueDir -Filter "TASK-*.md" -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime, Name)
}
if ($tickets.Count -eq 0) { exit 0 }

# 1. 去重状态
$notified = @()
if (Test-Path -LiteralPath $StatePath) {
    try {
        $stateObj = [System.IO.File]::ReadAllText($StatePath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
        $notified = @($stateObj.notified | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) })
    } catch {
        $notified = @()
    }
}

$newTickets = @($tickets | Where-Object { $notified -notcontains $_.Name })
if ($newTickets.Count -eq 0) { exit 0 }

if ($DryRun) {
    $dryNames = ($newTickets | ForEach-Object { $_.Name }) -join ", "
    Write-Output "[DRY-RUN] new_tickets=$($newTickets.Count): $dryNames"
    exit 0
}

# 2. 读取配置（仅内存使用，不回显密钥）
$config = $null
try {
    if (Test-Path -LiteralPath $ConfigPath) {
        $config = [System.IO.File]::ReadAllText($ConfigPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    }
} catch {
    $config = $null
}

function Start-IfMissing {
    param([string]$ProcessName, [string]$ExePath)
    if (@(Get-Process -Name $ProcessName -ErrorAction SilentlyContinue).Count -gt 0) { return $true }
    if (-not [string]::IsNullOrWhiteSpace($ExePath) -and (Test-Path -LiteralPath $ExePath)) {
        Start-Process -FilePath $ExePath | Out-Null
        return $true
    }
    return $false
}

$clashExe = ""
$antigravityExe = ""
$webhook = ""
if ($config) {
    $clashExe = [string]$config.clash_exe
    $antigravityExe = [string]$config.antigravity_exe
    $webhook = [string]$config.feishu_webhook_url
}

$clashReady = Start-IfMissing -ProcessName "clash-verge" -ExePath $clashExe
$agReady = Start-IfMissing -ProcessName "Antigravity" -ExePath $antigravityExe

# 3. 飞书提醒（一条汇总卡片）
$newNames = @($newTickets | ForEach-Object { $_.Name })
$notifyStatus = "skipped"
if ([string]::IsNullOrWhiteSpace($webhook)) {
    $notifyStatus = "no_webhook"
} else {
    $summary = "新增待接单工单 $($newTickets.Count) 张：`n$($newNames -join "`n")`n`nClash=$clashReady, Antigravity=$agReady"
    $notifyArgs = @(
        $NotifyScript,
        "--event", "digest",
        "--task-id", "INBOX-$((Get-Date).ToString('yyyyMMdd-HHmm'))",
        "--title", "待接单队列有新工单",
        "--risk", "L1",
        "--status", "pending",
        "--summary", $summary
    )
    $null = @(& py @notifyArgs 2>&1)
    $notifyExit = $LASTEXITCODE
    if ($notifyExit -eq 0) { $notifyStatus = "sent" } else { $notifyStatus = "failed($notifyExit)" }
}

# 4. 记一行日志
$logLine = "{0} new={1} [{2}] clash={3} antigravity={4} notify={5}" -f (Get-Date).ToString("yyyy-MM-dd HH:mm:ss"), $newTickets.Count, ($newNames -join ","), $clashReady, $agReady, $notifyStatus
try {
    if (-not (Test-Path -LiteralPath $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
    [System.IO.File]::AppendAllText($LogPath, $logLine + "`r`n", (New-Object System.Text.UTF8Encoding($false)))
} catch {
}

# 5. 持久化去重状态（只保留当前仍在队列中的工单）
$statePayload = [PSCustomObject]@{
    updated_at = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    notified   = @($tickets | ForEach-Object { $_.Name })
}
$stateDir = Split-Path -Path $StatePath -Parent
if (-not (Test-Path -LiteralPath $stateDir)) { New-Item -ItemType Directory -Path $stateDir -Force | Out-Null }
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($StatePath, ($statePayload | ConvertTo-Json -Depth 4), $utf8NoBom)

Write-Output "[OK] watch_inbox new=$($newTickets.Count) notify=$notifyStatus"
exit 0
