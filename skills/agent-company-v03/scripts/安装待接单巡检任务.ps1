param(
    [switch]$Uninstall,
    [switch]$Status,
    [int]$IntervalMinutes = 2
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$TaskName = "AgentCompany_WatchInbox_v04"
$WatchScript = Join-Path $PSScriptRoot "watch_inbox.ps1"

function Get-WatchTask {
    return Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
}

if ($Uninstall) {
    $task = Get-WatchTask
    if (-not $task) {
        Write-Output "[INFO] 计划任务 $TaskName 未安装，无需卸载。"
        exit 0
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Output "[OK] 已卸载计划任务：$TaskName"
    exit 0
}

if ($Status) {
    $task = Get-WatchTask
    if (-not $task) {
        Write-Output "[INFO] 计划任务 $TaskName 未安装。"
        exit 0
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Output "任务名称：$TaskName"
    Write-Output "状态：$($task.State)"
    Write-Output "上次运行：$($info.LastRunTime)"
    Write-Output "上次结果：$($info.LastTaskResult)"
    Write-Output "下次运行：$($info.NextRunTime)"
    exit 0
}

# ---------- 安装 ----------
if (-not (Test-Path -LiteralPath $WatchScript)) {
    Write-Error "未找到 watch_inbox.ps1：$WatchScript"
    exit 1
}
if ($IntervalMinutes -lt 1) {
    Write-Error "-IntervalMinutes 必须 >= 1"
    exit 1
}

$argument = '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $WatchScript + '"'
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argument
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description "智能体公司 v0.4 待接单队列零算力巡检（每 $IntervalMinutes 分钟静默运行 watch_inbox.ps1）" -Force | Out-Null

Write-Output "[OK] 已安装计划任务：$TaskName（每 $IntervalMinutes 分钟，后台隐藏窗口，0 AI 算力）"
Write-Output "脚本：$WatchScript"
Write-Output "可用 -Status 查询，-Uninstall 卸载。"
exit 0
