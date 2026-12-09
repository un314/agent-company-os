param(
    [switch]$Uninstall,
    [switch]$Status,
    [int]$IntervalMinutes = 2
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$TaskName = "AgentCompany_ClosedLoopBus_v04"
$VbsScript = Join-Path $PSScriptRoot "run_hidden.vbs"
$SweepWrapper = Join-Path $PSScriptRoot "closed_loop_sweep.ps1"
$BusScript = Join-Path $PSScriptRoot "closed_loop_bus.py"
$CompanyRoot = if ($env:AGENT_COMPANY_HOME) { $env:AGENT_COMPANY_HOME } else { (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path }
$SeenStatePath = Join-Path $CompanyRoot "_同步\bus_seen.json"

function Get-BusTask {
    return Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
}

if ($Uninstall) {
    $task = Get-BusTask
    if (-not $task) {
        Write-Output "[INFO] 计划任务 $TaskName 未安装，无需卸载。"
        exit 0
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Output "[OK] 已卸载计划任务：$TaskName"
    exit 0
}

if ($Status) {
    $task = Get-BusTask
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
if (-not (Test-Path -LiteralPath $VbsScript)) {
    Write-Error "未找到 run_hidden.vbs：$VbsScript"
    exit 1
}
if (-not (Test-Path -LiteralPath $SweepWrapper)) {
    Write-Error "未找到 closed_loop_sweep.ps1：$SweepWrapper"
    exit 1
}
if (-not (Test-Path -LiteralPath $BusScript)) {
    Write-Error "未找到 closed_loop_bus.py：$BusScript"
    exit 1
}
if ($IntervalMinutes -lt 1) {
    Write-Error "-IntervalMinutes 必须 >= 1"
    exit 1
}

# 首次安装先做历史基线建档，避免把昨天/历史回执重复推送到飞书
if (-not (Test-Path -LiteralPath $SeenStatePath)) {
    & py $BusScript sweep --init-baseline
    if ($LASTEXITCODE -ne 0) {
        Write-Error "初始化基线失败（exit=$LASTEXITCODE）"
        exit $LASTEXITCODE
    }
}

$argument = '//B //Nologo "' + $VbsScript + '" "' + $SweepWrapper + '"'
$action = New-ScheduledTaskAction -Execute "wscript.exe" -Argument $argument
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description "智能体公司 v0.4 闭环回执与超时检测总线（每 $IntervalMinutes 分钟经 wscript + run_hidden.vbs 静默运行 closed_loop_bus.py sweep，0 AI 算力）" -Force | Out-Null

Write-Output "[OK] 已安装计划任务：$TaskName（每 $IntervalMinutes 分钟，wscript + run_hidden.vbs 零弹窗，0 AI 算力）"
Write-Output "总线脚本：$BusScript"
Write-Output "基线状态：$SeenStatePath"
Write-Output "可用 -Status 查询，-Uninstall 卸载。"
exit 0
