param(
    [switch]$Full,
    [switch]$FixMirror,
    [switch]$Json
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$StartedAt = Get-Date

$CompanyRoot = if ($env:AGENT_COMPANY_HOME) { $env:AGENT_COMPANY_HOME } else { (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path }
$ConfigDir = Join-Path $CompanyRoot "08_机房\配置"
$LocalConfigPath = Join-Path $ConfigDir "company_config.local.json"
$ToolDir = Join-Path $CompanyRoot "08_机房\工具\v0.3"
$SelfTestScript = Join-Path $ToolDir "run_self_test.ps1"
$QueueDir = Join-Path $CompanyRoot "_交换区\Antigravity-待接单"

function Test-TcpPortFast {
    param(
        [string]$HostName = "127.0.0.1",
        [int]$Port = 7897,
        [int]$TimeoutMs = 300
    )
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($HostName, $Port, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if (-not $connected) { return $false }
        $client.EndConnect($iar)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Get-Sha256Hex {
    param([string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path)) { return "" }
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
}

$Checks = New-Object System.Collections.ArrayList
function Add-Check {
    param(
        [string]$Id,
        [string]$Name,
        [string]$Status,
        [string]$Detail
    )
    [void]$Checks.Add([PSCustomObject]@{
        id     = $Id
        name   = $Name
        status = $Status
        detail = $Detail
    })
}

# ---------- 载入配置（只读，绝不输出密钥明文） ----------
$config = $null
$configError = ""
try {
    if (-not (Test-Path -LiteralPath $LocalConfigPath)) { throw "未找到 company_config.local.json" }
    $config = [System.IO.File]::ReadAllText($LocalConfigPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
} catch {
    $configError = $_.Exception.Message
}

$VaultRoot = if ($env:PLUGIN_VAULT_HOME) { $env:PLUGIN_VAULT_HOME } else { "" }
if ([string]::IsNullOrWhiteSpace($VaultRoot)) {
    if ($config -and -not [string]::IsNullOrWhiteSpace([string]$config.plugin_vault_dir)) {
        $VaultRoot = [string]$config.plugin_vault_dir
    } else {
        # Auto-detect when this script lives inside an agent-company-os / plugin-vault tree.
        $probe = $PSScriptRoot
        while (-not [string]::IsNullOrWhiteSpace($probe)) {
            $leaf = Split-Path -Path $probe -Leaf
            if ($leaf -in @("agent-company-os", "plugin-vault")) { $VaultRoot = $probe; break }
            $parent = Split-Path -Path $probe -Parent
            if ([string]::IsNullOrWhiteSpace($parent) -or $parent -eq $probe) { break }
            $probe = $parent
        }
    }
}
if (-not [string]::IsNullOrWhiteSpace($VaultRoot) -and -not [System.IO.Path]::IsPathRooted($VaultRoot)) {
    $VaultRoot = Join-Path $CompanyRoot $VaultRoot
}

# ---------- 1. 配置与安全基线 ----------
if (-not $config) {
    Add-Check "1" "配置与安全基线" "FAIL" "配置不可用：$configError"
} else {
    $webhookLen = 0
    if ($config.feishu_webhook_url) { $webhookLen = ([string]$config.feishu_webhook_url).Length }
    $secretLen = 0
    if ($config.feishu_secret) { $secretLen = ([string]$config.feishu_secret).Length }
    $allowedCount = @($config.allowed_feishu_open_ids | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) }).Count
    $claudeAuto = $config.claude_auto_enabled -eq $true
    $handClaudeAuto = $false
    if ($config.hands -and $config.hands.claude_auto) {
        $handClaudeAuto = $config.hands.claude_auto.enabled -eq $true
    }

    $feishuEnabled = $false
    if ($config.channels -and $config.channels.feishu) {
        $feishuEnabled = $config.channels.feishu.enabled -eq $true
    }

    $status1 = "PASS"
    if ($claudeAuto -or $handClaudeAuto) {
        $status1 = "FAIL"
    } elseif ($feishuEnabled -and (($webhookLen -lt 20) -or ($secretLen -lt 8) -or ($allowedCount -lt 1))) {
        $status1 = "WARN"
    }
    $detail1 = "config=OK, feishu_enabled=$feishuEnabled, webhook_len=$webhookLen, secret_len=$secretLen, allowed=$allowedCount, claude_auto=$($config.claude_auto_enabled), hands.claude_auto=$handClaudeAuto"
    Add-Check "1" "配置与安全基线" $status1 $detail1
}

# ---------- 2. 运行环境在线检查 ----------
$clashPort = 7897
$ollamaEndpoint = "http://127.0.0.1:11434"
$clashExe = ""
$antigravityExe = ""
if ($config) {
    if ($config.clash_port) { $clashPort = [int]$config.clash_port }
    if (-not [string]::IsNullOrWhiteSpace([string]$config.ollama_endpoint)) {
        $ollamaEndpoint = ([string]$config.ollama_endpoint).TrimEnd('/')
    }
    $clashExe = [string]$config.clash_exe
    $antigravityExe = [string]$config.antigravity_exe
}
$clashProc = @(Get-Process -Name "clash-verge" -ErrorAction SilentlyContinue).Count -gt 0
$portOpen = Test-TcpPortFast -HostName "127.0.0.1" -Port $clashPort
$agProc = @(Get-Process -Name "Antigravity" -ErrorAction SilentlyContinue).Count -gt 0
$ollamaOk = $false
$ollamaModels = 0
try {
    $tags = Invoke-RestMethod -Uri "$ollamaEndpoint/api/tags" -TimeoutSec 1 -ErrorAction Stop
    $ollamaOk = $true
    $ollamaModels = @($tags.models).Count
} catch {
    $ollamaOk = $false
}
$status2 = "PASS"
if (-not ($clashProc -or $portOpen) -or (-not $agProc)) { $status2 = "WARN" }
$ollamaState = if ($ollamaOk) { "True(models=$ollamaModels)" } else { "False(optional)" }
$detail2 = "clash_proc=$clashProc, port_$clashPort=$portOpen, antigravity=$agProc, ollama=$ollamaState"
Add-Check "2" "运行环境在线检查" $status2 $detail2

# ---------- 3. 算力池与通道状态摘要 ----------
if (-not $config) {
    Add-Check "3" "算力池与通道状态摘要" "FAIL" "配置不可用"
} else {
    $brainMode = [string]$config.brain_mode
    $enabledBrains = @($config.brains.PSObject.Properties | Where-Object { $_.Value.enabled -eq $true })
    $primaryBrain = "-"
    $primaryProps = @($config.brains.PSObject.Properties | Where-Object { $_.Value.primary -eq $true })
    if ($primaryProps.Count -gt 0) { $primaryBrain = $primaryProps[0].Name }
    $enabledHands = @($config.hands.PSObject.Properties | Where-Object { $_.Value.enabled -eq $true })
    $enabledChannels = @($config.channels.PSObject.Properties | Where-Object { $_.Value.enabled -eq $true })

    $effective = $brainMode
    if ($brainMode -eq "auto") {
        if ($enabledBrains.Count -ge 3) { $effective = "council" }
        elseif ($enabledBrains.Count -eq 2) { $effective = "dual_review" }
        else { $effective = "single" }
    }

    $status3 = "PASS"
    if ($enabledBrains.Count -eq 0) { $status3 = "FAIL" }
    $detail3 = "brain_mode=$brainMode(effective=$effective), primary=$primaryBrain, brains=$($enabledBrains.Count), hands=$($enabledHands.Count), channels=$($enabledChannels.Count)"
    Add-Check "3" "算力池与通道状态摘要" $status3 $detail3
}

# ---------- 4. 待接单队列检查 ----------
$tickets = @(Get-ChildItem -Path $QueueDir -Filter "TASK-*.md" -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime)
$queueCount = $tickets.Count
$feishuEnabled4 = $false
if ($config -and $config.channels -and $config.channels.feishu) {
    $feishuEnabled4 = $config.channels.feishu.enabled -eq $true
}
if (-not $feishuEnabled4) {
    Add-Check "4" "待接单队列检查" "SKIP" "飞书上行通道已停用，跳过队列积压告警（历史残留=$queueCount）"
} else {
    $status4 = "PASS"
    $detail4 = "积压=0"
    if ($queueCount -gt 0) {
        $status4 = "WARN"
        $detail4 = "积压=$queueCount, 最老=$($tickets[0].Name)"
    }
    Add-Check "4" "待接单队列检查" $status4 $detail4
}

# ---------- 5. Git 仓库与插件镜像一致性 ----------
$srcSkillDir = ""
$srcFile = ""
$srcHash = ""
if (-not [string]::IsNullOrWhiteSpace($VaultRoot)) {
    $srcSkillDir = Join-Path $VaultRoot "skills\agent-company-v03"
    $srcFile = Join-Path $srcSkillDir "scripts\hand_switch.py"
    $srcHash = Get-Sha256Hex $srcFile
}
$mirrorRoots = @(
    (Join-Path $env:USERPROFILE ".gemini\config\plugins\agent-company-vault\skills")
)
if ($config -and $config.extra_plugin_mirrors) {
    foreach ($em in @($config.extra_plugin_mirrors)) {
        $rawMirror = [string]$em
        if ([string]::IsNullOrWhiteSpace($rawMirror)) { continue }
        if (-not [System.IO.Path]::IsPathRooted($rawMirror)) {
            $rawMirror = Join-Path $CompanyRoot $rawMirror
        }
        if ($mirrorRoots -notcontains $rawMirror) { $mirrorRoots += $rawMirror }
    }
}

function Get-MirrorStatus {
    param([string]$SourceHash, [string[]]$Roots)
    $items = @()
    foreach ($mr in $Roots) {
        $mf = Join-Path (Join-Path $mr "agent-company-v03") "scripts\hand_switch.py"
        $h = Get-Sha256Hex $mf
        $match = ($h -ne "") -and ($h -eq $SourceHash)
        $items += [PSCustomObject]@{
            Root   = $mr
            Match  = $match
            Exists = (Test-Path -LiteralPath $mf)
        }
    }
    return $items
}

$mirrorTargets = Get-MirrorStatus -SourceHash $srcHash -Roots $mirrorRoots
$mirrorMismatch = @($mirrorTargets | Where-Object { -not $_.Match }).Count -gt 0

$fixNote = ""
if ($FixMirror -and $mirrorMismatch -and -not [string]::IsNullOrWhiteSpace($srcHash)) {
    foreach ($mr in $mirrorRoots) {
        $parent = Split-Path -Path $mr -Parent
        if (-not (Test-Path -LiteralPath $parent)) { continue }
        $dst = Join-Path $mr "agent-company-v03"
        if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
        New-Item -ItemType Directory -Path $mr -Force | Out-Null
        Copy-Item -LiteralPath $srcSkillDir -Destination $dst -Recurse -Force
        $fixNote += "已同步 $mr；"
    }
    $mirrorTargets = Get-MirrorStatus -SourceHash $srcHash -Roots $mirrorRoots
    $mirrorMismatch = @($mirrorTargets | Where-Object { -not $_.Match }).Count -gt 0
}

$gitOk = $false
$gitDirty = -1
if (-not [string]::IsNullOrWhiteSpace($VaultRoot) -and (Test-Path -LiteralPath $VaultRoot)) {
    try {
        $gitOut = @(& git -C $VaultRoot status --porcelain 2>$null)
        if ($LASTEXITCODE -eq 0) {
            $gitOk = $true
            $gitDirty = @($gitOut | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) }).Count
        }
    } catch {
        $gitOk = $false
    }
}

$hashBrief = if ($srcHash) { $srcHash.Substring(0, 12) } else { "missing" }
$mirrorBrief = ($mirrorTargets | ForEach-Object {
    $label = $_.Root
    if ($label -match '\.gemini') { $label = "gemini-mirror" } else { $label = "custom-mirror" }
    "$label=$($_.Match)"
}) -join ", "

$status5 = "PASS"
if (-not $gitOk) { $status5 = "WARN" }
if (($gitDirty -ne 0) -or $mirrorMismatch) { $status5 = "WARN" }
$gitBrief = if ($gitOk) { "clean=$($gitDirty -eq 0), dirty=$gitDirty" } else { "unavailable" }
$detail5 = "vault_git=$gitBrief, src_sha=$hashBrief, mirrors=[$mirrorBrief]"
if ($fixNote) { $detail5 += ", $fixNote" }
Add-Check "5" "Git 仓库与插件镜像一致性" $status5 $detail5

# ---------- 6. 可选全量自检 ----------
if (-not $Full) {
    Add-Check "6" "全量自检（-Full）" "SKIP" "未传 -Full，跳过 run_self_test.ps1"
} else {
    $stOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $SelfTestScript 2>&1)
    $stExit = $LASTEXITCODE
    $resultLine = ""
    $matched = @($stOut | Where-Object { ([string]$_).Contains("RESULT:") })
    if ($matched.Count -gt 0) { $resultLine = ([string]$matched[$matched.Count - 1]).Trim() }
    if (-not $resultLine) { $resultLine = "未捕获 RESULT 行" }
    $status6 = "PASS"
    if ($stExit -ne 0) { $status6 = "FAIL" }
    Add-Check "6" "全量自检（-Full）" $status6 "exit=$stExit; $resultLine"
}

# ---------- 汇总输出 ----------
$passCount = @($Checks | Where-Object { $_.status -eq "PASS" }).Count
$warnCount = @($Checks | Where-Object { $_.status -eq "WARN" }).Count
$failCount = @($Checks | Where-Object { $_.status -eq "FAIL" }).Count
$skipCount = @($Checks | Where-Object { $_.status -eq "SKIP" }).Count
$overall = if ($failCount -gt 0) { "FAIL" } else { "PASS" }
$durationMs = [int]((Get-Date) - $StartedAt).TotalMilliseconds

if ($Json) {
    $payload = [PSCustomObject]@{
        tool        = "company_doctor"
        version     = "v0.4"
        timestamp   = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
        host        = $env:COMPUTERNAME
        duration_ms = $durationMs
        overall     = $overall
        summary     = [PSCustomObject]@{
            pass = $passCount
            warn = $warnCount
            fail = $failCount
            skip = $skipCount
        }
        checks      = @($Checks)
    }
    $payload | ConvertTo-Json -Depth 6
} else {
    Write-Output "=============================================="
    Write-Output "  智能体公司环境健康检查 (company_doctor)"
    Write-Output "=============================================="
    foreach ($c in $Checks) {
        Write-Output ("[{0}] {1}. {2} - {3}" -f $c.status, $c.id, $c.name, $c.detail)
    }
    Write-Output ""
    Write-Output ("OVERALL: {0}  (PASS={1} WARN={2} FAIL={3} SKIP={4})  耗时 {5} ms" -f $overall, $passCount, $warnCount, $failCount, $skipCount, $durationMs)
}

if ($failCount -gt 0) { exit 1 }
exit 0
