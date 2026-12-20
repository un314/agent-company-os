# 飞书双向遥控桥 启停控制（v0.4）
# 用法：powershell -ExecutionPolicy Bypass -File feishu_bridge_ctl.ps1 -Action start|stop|restart|status
param(
    [ValidateSet("start", "stop", "restart", "status")]
    [string]$Action = "status"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$ToolDir = $PSScriptRoot
$Bridge = Join-Path $ToolDir "feishu_bridge.py"
$PyLauncher = (Get-Command py -ErrorAction SilentlyContinue).Source
if (-not $PyLauncher) { $PyLauncher = (Get-Command python -ErrorAction SilentlyContinue).Source }
if (-not $PyLauncher) { throw "未找到 Python 启动器（py/python）" }

function Get-PythonExe {
    $exe = & $PyLauncher -c "import sys;print(sys.executable)" 2>$null
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($exe)) { return $PyLauncher }
    return $exe.Trim()
}

function Get-PythonwExe {
    $exe = Get-PythonExe
    $candidate = Join-Path (Split-Path $exe -Parent) "pythonw.exe"
    if (Test-Path -LiteralPath $candidate) { return $candidate }
    return $exe
}

function Test-Running {
    & $PyLauncher $Bridge --status | Out-Null
    return ($LASTEXITCODE -eq 0)
}

switch ($Action) {
    "status" {
        & $PyLauncher $Bridge --status
        exit $LASTEXITCODE
    }
    "stop" {
        & $PyLauncher $Bridge --stop
        exit $LASTEXITCODE
    }
    "restart" {
        & $PyLauncher $Bridge --stop | Out-Null
        Start-Sleep -Seconds 1
        $Action = "start"
    }
}

if ($Action -eq "start") {
    if (Test-Running) {
        Write-Output "[OK] 飞书桥已在运行"
        & $PyLauncher $Bridge --status
        exit 0
    }
    $pythonw = Get-PythonwExe
    Start-Process -FilePath $pythonw -ArgumentList @($Bridge) -WorkingDirectory $ToolDir -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-Running) {
            Write-Output "[OK] 飞书桥已启动（后台无窗口）"
            & $PyLauncher $Bridge --status
            exit 0
        }
    }
    Write-Output "[FAIL] 飞书桥启动超时，请查看 08_机房\日志\feishu_bridge.log"
    exit 1
}
