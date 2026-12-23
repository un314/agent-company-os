param(
    [Parameter(Mandatory = $true)]
    [string]$TaskText,

    [ValidateSet("L1", "L2", "L3")]
    [string]$Risk = "L1",

    [string]$SenderId = "",

    [string]$Checklist = "",

    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$CompanyRoot = if ($env:AGENT_COMPANY_HOME) { $env:AGENT_COMPANY_HOME } else { (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path }
$ConfigPath = Join-Path $CompanyRoot "08_机房\配置\company_config.local.json"
$ToolDir = Join-Path $CompanyRoot "08_机房\工具\v0.3"
$LedgerScript = Join-Path $ToolDir "task_ledger.py"
$NotifyScript = Join-Path $ToolDir "feishu_notify.py"
$QueueDir = Join-Path $CompanyRoot "_交换区\Antigravity-待接单"

function Test-TcpPortFast {
    param(
        [string]$HostName = "127.0.0.1",
        [int]$Port = 7897,
        [int]$TimeoutMs = 500
    )
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($HostName, $Port, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if (-not $connected) {
            return $false
        }
        $client.EndConnect($iar)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

if (-not (Test-Path $ConfigPath)) {
    Write-Error "Config file not found: $ConfigPath"
    exit 1
}

$configRaw = [System.IO.File]::ReadAllText($ConfigPath, [System.Text.Encoding]::UTF8)
$config = $configRaw | ConvertFrom-Json

# 1. Sender whitelist validation
$whitelist = @($config.allowed_feishu_open_ids | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
if ($whitelist.Count -gt 0) {
    if ([string]::IsNullOrWhiteSpace($SenderId) -or ($whitelist -notcontains $SenderId)) {
        Write-Error "Access denied: SenderId '$SenderId' is not in allowed_feishu_open_ids."
        exit 1
    }
    Write-Output "[OK] SenderId whitelist check passed: $SenderId"
} else {
    Write-Output "[INFO] allowed_feishu_open_ids is empty; whitelist check skipped."
}

# 2. Check Clash Verge process and proxy port
$clashPort = if ($config.clash_port) { [int]$config.clash_port } else { 7897 }
$clashExe = [string]$config.clash_exe
$clashProc = Get-Process -Name "clash-verge" -ErrorAction SilentlyContinue
$clashPortOpen = Test-TcpPortFast -HostName "127.0.0.1" -Port $clashPort -TimeoutMs 500

if ($clashProc -or $clashPortOpen) {
    Write-Output "[OK] Clash Verge ready (process=$([bool]$clashProc), port_$clashPort=$clashPortOpen)"
} else {
    if ($DryRun) {
        Write-Output "[DRY-RUN] Clash Verge not running (port $clashPort closed); would start: $clashExe"
    } elseif ($clashExe -and (Test-Path $clashExe)) {
        Write-Output "[ACTION] Starting Clash Verge: $clashExe"
        Start-Process -FilePath $clashExe
    } else {
        Write-Warning "Clash Verge executable not found at: $clashExe"
    }
}

# 3. Check Antigravity process
$agExe = [string]$config.antigravity_exe
$agProc = Get-Process -Name "Antigravity" -ErrorAction SilentlyContinue
if ($agProc) {
    Write-Output "[OK] Antigravity process is running (PID=$($agProc[0].Id))"
} else {
    if ($DryRun) {
        Write-Output "[DRY-RUN] Antigravity not running; would start: $agExe"
    } elseif ($agExe -and (Test-Path $agExe)) {
        Write-Output "[ACTION] Starting Antigravity: $agExe"
        Start-Process -FilePath $agExe
    } else {
        Write-Warning "Antigravity executable not found at: $agExe"
    }
}

# 4. Register task in task_ledger.py
$tmpLedger = $null
$tmpBoard = $null
$taskObj = $null

try {
    $ledgerArgs = @($LedgerScript)
    if ($DryRun) {
        $guid = [Guid]::NewGuid().ToString("N")
        $tmpLedger = Join-Path $env:TEMP "tasks_v03_dryrun_$guid.json"
        $tmpBoard = Join-Path $env:TEMP "board_v03_dryrun_$guid.md"
        $ledgerArgs += @("--ledger", $tmpLedger, "--board", $tmpBoard)
    }

    $ledgerArgs += @(
        "create",
        "--title", $TaskText,
        "--risk", $Risk,
        "--owner", "Gemini4Neon",
        "--hand", "antigravity_brain",
        "--source", "feishu-trae",
        "--json"
    )
    if (-not [string]::IsNullOrWhiteSpace($SenderId)) {
        $ledgerArgs += @("--sender", $SenderId)
    }
    if (-not [string]::IsNullOrWhiteSpace($Checklist)) {
        $ledgerArgs += @("--checklist", $Checklist)
    }

    $ledgerOutput = & py @ledgerArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Error "task_ledger.py failed with exit code $LASTEXITCODE"
        exit 1
    }
    $taskObj = ($ledgerOutput -join "`n") | ConvertFrom-Json
    Write-Output "[OK] Task registered: $($taskObj.id) (risk=$($taskObj.risk), status=$($taskObj.status))"

    # 5. Dispatch to Antigravity Local Server or fallback queue
    $dispatchMode = ""
    $approvalNote = if ($Risk -in @("L2", "L3")) { "高/中风险任务：执行落地前必须获得飞书指挥群用户确认。" } else { "L1 低风险任务：可按流程自动推进。" }
    $promptText = @(
        "【智能体公司 v0.3 任务单】",
        "任务编号：$($taskObj.id)",
        "风险等级：$Risk",
        "发件人：$SenderId",
        "任务内容：$TaskText",
        "检查项：$Checklist",
        "风控提示：$approvalNote",
        "约束：Claude 自动消耗已关闭（claude_auto_enabled=false），请以 Gemini 4 Neon 主控调度器编排。"
    ) -join "`n"

    $lsAddr = $env:ANTIGRAVITY_LS_ADDRESS
    $csrfToken = $env:ANTIGRAVITY_CSRF_TOKEN

    if ((-not $DryRun) -and (-not [string]::IsNullOrWhiteSpace($lsAddr)) -and (-not [string]::IsNullOrWhiteSpace($csrfToken))) {
        try {
            $uri = "http://$lsAddr/product.v1.ConversationService/CreateConversation"
            $bodyObj = @{
                model  = "pro"
                prompt = @(@{ text = $promptText })
            }
            $bodyJson = $bodyObj | ConvertTo-Json -Depth 5 -Compress
            $headers = @{
                "X-Codeium-Csrf-Token" = $csrfToken
                "Content-Type"         = "application/json; charset=utf-8"
            }
            $lsResp = Invoke-RestMethod -Uri $uri -Method Post -Headers $headers -Body ([System.Text.Encoding]::UTF8.GetBytes($bodyJson)) -TimeoutSec 10
            $convId = ""
            if ($lsResp) {
                if ($lsResp.conversationId) { $convId = [string]$lsResp.conversationId }
                elseif ($lsResp.conversation_id) { $convId = [string]$lsResp.conversation_id }
                elseif ($lsResp.id) { $convId = [string]$lsResp.id }
            }
            $dispatchMode = "antigravity-api"
            $convSuffix = if ($convId) { " (conversation_id=$convId)" } else { "" }
            Write-Output "[OK] Dispatched to Antigravity Local Server: $uri$convSuffix"
        } catch {
            Write-Warning "Antigravity Local Server call failed ($($_.Exception.Message)); falling back to queue."
            $dispatchMode = "fallback-queue"
        }
    } else {
        $dispatchMode = "fallback-queue"
    }

    if ($dispatchMode -eq "fallback-queue") {
        $ticketPath = Join-Path $QueueDir "$($taskObj.id).md"
        $checklistLines = if ([string]::IsNullOrWhiteSpace($Checklist)) {
            "- [ ] 按任务要求完成并自检"
        } else {
            ($Checklist -split ";" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | ForEach-Object { "- [ ] $($_.Trim())" }) -join "`n"
        }
        $ticketContent = @"
# 任务工单：$($taskObj.id)

- **任务标题**：$TaskText
- **风险等级**：$Risk
- **初始状态**：$($taskObj.status)
- **发件人**：$(if ($SenderId) { $SenderId } else { "未指定" })
- **创建时间**：$($taskObj.created_at)
- **派发方式**：本地队列（Antigravity Local Server 未直连）
- **风控提示**：$approvalNote

## 检查项（Checklist）
$checklistLines
"@
        if ($DryRun) {
            Write-Output "[DRY-RUN] Would write fallback ticket to: $ticketPath"
        } else {
            if (-not (Test-Path $QueueDir)) {
                New-Item -ItemType Directory -Path $QueueDir -Force | Out-Null
            }
            $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
            [System.IO.File]::WriteAllText($ticketPath, $ticketContent, $utf8NoBom)
            Write-Output "[OK] Wrote fallback ticket: $ticketPath"
        }
    }

    # 6. Send Feishu accepted receipt card
    $webhookUrl = [string]$config.feishu_webhook_url
    $useNotifyDryRun = $DryRun -or [string]::IsNullOrWhiteSpace($webhookUrl)
    $summaryText = "派发通道：$dispatchMode`n风控提示：$approvalNote"
    if (-not [string]::IsNullOrWhiteSpace($Checklist)) {
        $summaryText += "`n检查项：$Checklist"
    }

    $notifyArgs = @(
        $NotifyScript,
        "--event", "accepted",
        "--task-id", $taskObj.id,
        "--title", $TaskText,
        "--risk", $Risk,
        "--status", $taskObj.status,
        "--owner", "Gemini4Neon",
        "--hand", "antigravity_brain",
        "--summary", $summaryText
    )
    if ($useNotifyDryRun) {
        $notifyArgs += "--dry-run"
    }

    $notifyOut = & py @notifyArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Error "feishu_notify.py failed with exit code $LASTEXITCODE"
        exit 1
    }
    if ($useNotifyDryRun) {
        Write-Output "[OK] Feishu notify dry-run succeeded."
    } else {
        Write-Output "[OK] Feishu notify sent: $($notifyOut -join ' ')"
    }
} finally {
    if ($tmpLedger -and (Test-Path $tmpLedger)) { Remove-Item -Path $tmpLedger -Force -ErrorAction SilentlyContinue }
    if ($tmpBoard -and (Test-Path $tmpBoard)) { Remove-Item -Path $tmpBoard -Force -ErrorAction SilentlyContinue }
}

Write-Output "[DONE] start_antigravity_task completed for $($taskObj.id)"
exit 0
