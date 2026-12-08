$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$CompanyRoot = if ($env:AGENT_COMPANY_HOME) { $env:AGENT_COMPANY_HOME } else { (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path }
$ConfigDir = Join-Path $CompanyRoot "08_机房\配置"
$LocalConfigPath = Join-Path $ConfigDir "company_config.local.json"
$TemplateConfigPath = Join-Path $ConfigDir "company_config.template.json"
$ToolDir = Join-Path $CompanyRoot "08_机房\工具\v0.3"
$LedgerScript = Join-Path $ToolDir "task_ledger.py"
$NotifyScript = Join-Path $ToolDir "feishu_notify.py"
$StartScript = Join-Path $ToolDir "start_antigravity_task.ps1"
$OllamaScript = Join-Path $ToolDir "ollama_compress.py"
$ScoutScript = Join-Path $ToolDir "github_scout.py"
$CodifyScript = Join-Path $ToolDir "codify_to_vault.py"
$HandSwitchScript = Join-Path $ToolDir "hand_switch.py"
$InitScript = Join-Path $ToolDir "init_company.py"
$WatchInboxScript = Join-Path $ToolDir "watch_inbox.ps1"
$DoctorScript = Join-Path $ToolDir "company_doctor.ps1"
$ProdLedgerPath = Join-Path $CompanyRoot "_同步\tasks_v03.json"
$ProdBoardPath = Join-Path $CompanyRoot "04_工作面\v0.3_任务总看板.md"
$QueueDir = Join-Path $CompanyRoot "_交换区\Antigravity-待接单"

$Results = New-Object System.Collections.ArrayList

function Add-TestResult {
    param(
        [string]$Name,
        [bool]$Passed,
        [string]$Detail
    )
    $status = if ($Passed) { "PASS" } else { "FAIL" }
    [void]$Results.Add([PSCustomObject]@{
        Test   = $Name
        Status = $status
        Detail = $Detail
    })
    Write-Output "[$status] $Name - $Detail"
}

Write-Output "=============================================="
Write-Output "  智能体公司 v0.3 自动化端到端自检 (Self-Test)"
Write-Output "=============================================="

# Test 1: Config validation & security baseline
try {
    $tpl = [System.IO.File]::ReadAllText($TemplateConfigPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    $loc = [System.IO.File]::ReadAllText($LocalConfigPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    $ok = ($tpl.claude_auto_enabled -eq $false) -and ($loc.claude_auto_enabled -eq $false) -and ($tpl.feishu_webhook_url -eq "") -and ($tpl.feishu_secret -eq "") -and ($loc.ollama_model -eq "qwen2.5:3b")
    Add-TestResult -Name "1. Config & Security Baseline" -Passed $ok -Detail "claude_auto_enabled=false, template clean, ollama_model=$($loc.ollama_model)"
} catch {
    Add-TestResult -Name "1. Config & Security Baseline" -Passed $false -Detail $_.Exception.Message
}

# Test 2: task_ledger.py full lifecycle + cleanup
$createdId = $null
try {
    $createOut = & py $LedgerScript create --title "自检临时任务" --risk L1 --owner "Gemini4Neon" --checklist "步骤一;步骤二" --json
    if ($LASTEXITCODE -ne 0) { throw "create failed ($LASTEXITCODE)" }
    $createdObj = ($createOut -join "`n") | ConvertFrom-Json
    $createdId = $createdObj.id

    $null = & py $LedgerScript update --id $createdId --status in_progress --hand "H4-GeminiFlash" --note "自检推进" --check-index 1
    if ($LASTEXITCODE -ne 0) { throw "update failed ($LASTEXITCODE)" }

    $listOut = & py $LedgerScript list --json
    if ($LASTEXITCODE -ne 0) { throw "list failed ($LASTEXITCODE)" }

    $showOut = & py $LedgerScript show --id $createdId --json
    if ($LASTEXITCODE -ne 0) { throw "show failed ($LASTEXITCODE)" }
    $showObj = ($showOut -join "`n") | ConvertFrom-Json

    $digestOut = & py $LedgerScript digest --json
    if ($LASTEXITCODE -ne 0) { throw "digest failed ($LASTEXITCODE)" }

    $boardExists = Test-Path $ProdBoardPath
    $boardContent = if ($boardExists) { [System.IO.File]::ReadAllText($ProdBoardPath, [System.Text.Encoding]::UTF8) } else { "" }
    $boardHasTask = $boardContent.Contains($createdId)

    # Clean up dummy task so production ledger stays clean
    $null = & py $LedgerScript delete --id $createdId
    if ($LASTEXITCODE -ne 0) { throw "delete cleanup failed ($LASTEXITCODE)" }
    $createdId = $null

    $afterClean = ([System.IO.File]::ReadAllText($ProdLedgerPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json)
    $cleanOk = ($afterClean.tasks.Count -eq 0) -and $boardExists -and $boardHasTask -and ($showObj.status -eq "in_progress")
    Add-TestResult -Name "2. task_ledger.py Lifecycle & Cleanup" -Passed $cleanOk -Detail "create/update/list/show/digest/delete OK; production ledger clean (tasks=$($afterClean.tasks.Count))"
} catch {
    if ($createdId) {
        & py $LedgerScript delete --id $createdId 2>$null | Out-Null
    }
    Add-TestResult -Name "2. task_ledger.py Lifecycle & Cleanup" -Passed $false -Detail $_.Exception.Message
}

# Test 3: feishu_notify.py --dry-run across all 4 event types + HMAC signature check
try {
    $events = @("accepted", "approval", "delivered", "digest")
    $allOk = $true
    foreach ($ev in $events) {
        $out = & py $NotifyScript --event $ev --task-id "TASK-TEST-01" --title "自检卡片-$ev" --risk "L2" --status "pending_approval" --summary "自检摘要" --secret "test_dummy_secret" --dry-run
        if ($LASTEXITCODE -ne 0) { $allOk = $false; break }
        $cardObj = ($out -join "`n") | ConvertFrom-Json
        if (($cardObj.msg_type -ne "interactive") -or [string]::IsNullOrWhiteSpace($cardObj.sign)) {
            $allOk = $false
            break
        }
    }
    Add-TestResult -Name "3. feishu_notify.py Dry-Run & HMAC Sign" -Passed $allOk -Detail "All 4 event types rendered interactive card + HMAC-SHA256 signature"
} catch {
    Add-TestResult -Name "3. feishu_notify.py Dry-Run & HMAC Sign" -Passed $false -Detail $_.Exception.Message
}

# Test 4: start_antigravity_task.ps1 -DryRun
try {
    $queueBefore = @(Get-ChildItem -Path $QueueDir -Filter "TASK-*.md" -ErrorAction SilentlyContinue).Count
    $locCfg4 = [System.IO.File]::ReadAllText($LocalConfigPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    $allowedList4 = @($locCfg4.allowed_feishu_open_ids | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    $startArgs4 = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $StartScript, "-TaskText", "自检上行任务", "-Risk", "L1", "-Checklist", "校验环境;生成回执", "-DryRun")
    if ($allowedList4.Count -gt 0) {
        $startArgs4 += @("-SenderId", [string]$allowedList4[0])
    }
    $startOut = & powershell @startArgs4
    $exitCode = $LASTEXITCODE
    $queueAfter = @(Get-ChildItem -Path $QueueDir -Filter "TASK-*.md" -ErrorAction SilentlyContinue).Count
    $prodAfter = ([System.IO.File]::ReadAllText($ProdLedgerPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json)
    $startOk = ($exitCode -eq 0) -and ($queueAfter -eq $queueBefore) -and ($prodAfter.tasks.Count -eq 0)
    Add-TestResult -Name "4. start_antigravity_task.ps1 -DryRun" -Passed $startOk -Detail "exit=$exitCode, queue unchanged ($queueAfter), prod ledger clean ($($prodAfter.tasks.Count))"
} catch {
    Add-TestResult -Name "4. start_antigravity_task.ps1 -DryRun" -Passed $false -Detail $_.Exception.Message
}

# Test 5: ollama_compress.py --check
try {
    $ollamaOut = & py $OllamaScript --check
    $ollamaCode = $LASTEXITCODE
    if ($ollamaCode -eq 0) {
        $info = ($ollamaOut -join "`n") | ConvertFrom-Json
        Add-TestResult -Name "5. ollama_compress.py --check" -Passed ($info.ok -eq $true) -Detail "Ollama online at $($info.endpoint), model $($info.configured_model) installed"
    } else {
        Add-TestResult -Name "5. ollama_compress.py --check" -Passed $false -Detail "exit=$ollamaCode output=$($ollamaOut -join ' ')"
    }
} catch {
    Add-TestResult -Name "5. ollama_compress.py --check" -Passed $false -Detail $_.Exception.Message
}

# Test 6: github_scout.py query test (text + JSON + local vault hit)
try {
    $scoutText = & py $ScoutScript --query "feishu" --limit 3
    $scoutTextCode = $LASTEXITCODE
    $scoutJsonRaw = & py $ScoutScript --query "feishu" --limit 3 --json
    $scoutJsonCode = $LASTEXITCODE
    $scoutObj = ($scoutJsonRaw -join "`n") | ConvertFrom-Json
    $localHits = @($scoutObj.sources.local_v03 | Where-Object { $_.filename -eq "feishu_notify.py" })
    $textHasHit = ($scoutText -join "`n").Contains("feishu_notify.py")
    $scoutOk = ($scoutTextCode -eq 0) -and ($scoutJsonCode -eq 0) -and ($localHits.Count -ge 1) -and $textHasHit
    Add-TestResult -Name "6. github_scout.py Query & JSON" -Passed $scoutOk -Detail "text=$scoutTextCode, json=$scoutJsonCode, local_hits=$($scoutObj.sources.local_v03.Count), gh_status=$($scoutObj.github_status)"
} catch {
    Add-TestResult -Name "6. github_scout.py Query & JSON" -Passed $false -Detail $_.Exception.Message
}

# Test 7: codify_to_vault.py --dry-run & secret-rejection checks
$tmpBody = $null
$tmpSecretFile = $null
try {
    $guid = [Guid]::NewGuid().ToString("N")
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $tmpBody = Join-Path $env:TEMP "codify_selftest_body_$guid.md"
    $tmpSecretFile = Join-Path $env:TEMP "codify_selftest_leak_$guid.txt"
    [System.IO.File]::WriteAllText($tmpBody, "# Self-Test Skill`n`nClean body for dry-run validation.`n", $utf8NoBom)
    $fakePat = "ghp" + "_AbCdEf1234567890TestToken"
    [System.IO.File]::WriteAllText($tmpSecretFile, "leaky_token=$fakePat`n", $utf8NoBom)

    # 7a) Valid dry-run should succeed (exit 0)
    $dryOut = & py $CodifyScript --name "selftest-skill" --description "Self-test dry-run skill" --body-file $tmpBody --files $TemplateConfigPath --dry-run --json
    $dryCode = $LASTEXITCODE
    $dryObj = ($dryOut -join "`n") | ConvertFrom-Json

    # 7b) *.local.json should be rejected (non-zero)
    $oldEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $localRejectOut = & py $CodifyScript --name "selftest-skill" --description "Self-test local rejection" --body-file $tmpBody --files $LocalConfigPath --dry-run 2>&1
    $localRejectCode = $LASTEXITCODE

    # 7c) ghp_ token in file content should be rejected (non-zero)
    $patRejectOut = & py $CodifyScript --name "selftest-skill" --description "Self-test token rejection" --body-file $tmpBody --files $tmpSecretFile --dry-run 2>&1
    $patRejectCode = $LASTEXITCODE
    $ErrorActionPreference = $oldEap

    $codifyOk = ($dryCode -eq 0) -and ($dryObj.dry_run -eq $true) -and ($localRejectCode -ne 0) -and ($patRejectCode -ne 0)
    Add-TestResult -Name "7. codify_to_vault.py Dry-Run & Secret Guard" -Passed $codifyOk -Detail "valid_dry_run=$dryCode, local_json_exit=$localRejectCode, pat_exit=$patRejectCode"
} catch {
    Add-TestResult -Name "7. codify_to_vault.py Dry-Run & Secret Guard" -Passed $false -Detail $_.Exception.Message
} finally {
    if ($tmpBody -and (Test-Path $tmpBody)) { Remove-Item -Path $tmpBody -Force -ErrorAction SilentlyContinue }
    if ($tmpSecretFile -and (Test-Path $tmpSecretFile)) { Remove-Item -Path $tmpSecretFile -Force -ErrorAction SilentlyContinue }
}

# Test 8: hand_switch.py Toggle, Brain Lock & Disabled-Hand Gate
$tmpCfg = $null
$tmpSwitchBoard = $null
$tmpGateLedger = $null
$tmpGateBoard = $null
try {
    $guid8 = [Guid]::NewGuid().ToString("N")
    $tmpCfg = Join-Path $env:TEMP "company_config_selftest_$guid8.json"
    $tmpSwitchBoard = Join-Path $env:TEMP "hand_board_selftest_$guid8.md"
    $tmpBrainBoard = Join-Path $env:TEMP "brain_board_selftest_$guid8.md"
    $tmpGateLedger = Join-Path $env:TEMP "ledger_gate_selftest_$guid8.json"
    $tmpGateBoard = Join-Path $env:TEMP "board_gate_selftest_$guid8.md"
    Copy-Item -Path $LocalConfigPath -Destination $tmpCfg -Force

    $oldEap8 = $ErrorActionPreference
    $ErrorActionPreference = "Continue"

    # 8a) antigravity_brain maps to brains.google_gemini; last enabled brain cannot be disabled -> exit 2
    $null = & py $HandSwitchScript --config $tmpCfg --board-out $tmpSwitchBoard --brain-board-out $tmpBrainBoard disable antigravity_brain 2>&1
    $lockExit = $LASTEXITCODE

    # 8b) disable workbuddy -> exit 0, check -> exit 3, dispatch --dry-run -> exit 3, ledger create --owner workbuddy -> exit 3
    $null = & py $HandSwitchScript --config $tmpCfg --board-out $tmpSwitchBoard --brain-board-out $tmpBrainBoard disable workbuddy 2>&1
    $disExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg --board-out $tmpSwitchBoard --brain-board-out $tmpBrainBoard check workbuddy 2>&1
    $chkOffExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg --board-out $tmpSwitchBoard --brain-board-out $tmpBrainBoard dispatch --hand workbuddy --dry-run 2>&1
    $dispOffExit = $LASTEXITCODE
    $null = & py $LedgerScript --ledger $tmpGateLedger --board $tmpGateBoard --config $tmpCfg create --title "禁用手拦截测试" --owner workbuddy 2>&1
    $ledgerGateExit = $LASTEXITCODE

    # 8c) enable workbuddy -> exit 0, check -> exit 0, dispatch --dry-run -> exit 0
    $null = & py $HandSwitchScript --config $tmpCfg --board-out $tmpSwitchBoard --brain-board-out $tmpBrainBoard enable workbuddy 2>&1
    $enExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg --board-out $tmpSwitchBoard --brain-board-out $tmpBrainBoard check workbuddy 2>&1
    $chkOnExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg --board-out $tmpSwitchBoard --brain-board-out $tmpBrainBoard dispatch --hand workbuddy --dry-run 2>&1
    $dispOnExit = $LASTEXITCODE

    $ErrorActionPreference = $oldEap8

    $boardGenerated = Test-Path $tmpSwitchBoard
    $brainBoardGenerated = Test-Path $tmpBrainBoard
    $t8Ok = ($lockExit -eq 2) -and ($disExit -eq 0) -and ($chkOffExit -eq 3) -and ($dispOffExit -eq 3) -and ($ledgerGateExit -eq 3) -and ($enExit -eq 0) -and ($chkOnExit -eq 0) -and ($dispOnExit -eq 0) -and $boardGenerated -and $brainBoardGenerated
    Add-TestResult -Name "8. hand_switch.py Toggle, Lock & Gate" -Passed $t8Ok -Detail "lock=$lockExit, off=($disExit,$chkOffExit,$dispOffExit,ledger=$ledgerGateExit), on=($enExit,$chkOnExit,$dispOnExit)"
} catch {
    Add-TestResult -Name "8. hand_switch.py Toggle, Lock & Gate" -Passed $false -Detail $_.Exception.Message
} finally {
    foreach ($p in @($tmpCfg, $tmpSwitchBoard, $tmpBrainBoard, $tmpGateLedger, $tmpGateBoard)) {
        if ($p -and (Test-Path $p)) { Remove-Item -Path $p -Force -ErrorAction SilentlyContinue }
    }
}

# Test 9: v0.4 three-pool brains/hands/channels (temp config only, never touches production)
$tmpCfg9 = $null
$tmpHandBoard9 = $null
$tmpBrainBoard9 = $null
try {
    $guid9 = [Guid]::NewGuid().ToString("N")
    $tmpCfg9 = Join-Path $env:TEMP "company_config_v04_selftest_$guid9.json"
    $tmpHandBoard9 = Join-Path $env:TEMP "hand_board_v04_selftest_$guid9.md"
    $tmpBrainBoard9 = Join-Path $env:TEMP "brain_board_v04_selftest_$guid9.md"
    Copy-Item -Path $LocalConfigPath -Destination $tmpCfg9 -Force

    $oldEap9 = $ErrorActionPreference
    $ErrorActionPreference = "Continue"

    # 9a) only google_gemini enabled -> disable must be blocked (exit 2)
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 disable google_gemini 2>&1
    $onlyBrainExit = $LASTEXITCODE

    # 9b) enable claude_brain + set-primary claude_brain -> disable google_gemini OK -> then last brain blocked
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 enable claude_brain 2>&1
    $enableClaudeExit = $LASTEXITCODE
    $primaryOut = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 set-primary claude_brain --json 2>&1
    $setPrimaryExit = $LASTEXITCODE
    $primaryObj = ($primaryOut -join "`n") | ConvertFrom-Json
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 disable google_gemini 2>&1
    $disableGoogleExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 disable claude_brain 2>&1
    $lastBrainExit = $LASTEXITCODE

    # 9c) 3 brains enabled -> effective mode auto becomes council
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 enable google_gemini 2>&1
    $reEnableGoogleExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 enable openai_codex 2>&1
    $enableCodexExit = $LASTEXITCODE
    $statusOut = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 status --json 2>&1
    $statusExit9 = $LASTEXITCODE
    $statusObj = ($statusOut -join "`n") | ConvertFrom-Json
    $councilOk = ($statusObj.effective_brain_mode -eq "council") -and (@($statusObj.active_brains).Count -eq 3)

    # 9d) hands add/remove + channels add/disable/remove
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 add --pool hands --id test_hand --label "自检临时手" --ecosystem "SelfTest" --role "临时" --enabled 2>&1
    $addHandExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 check test_hand 2>&1
    $checkHandExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 remove --pool hands --id test_hand 2>&1
    $removeHandExit = $LASTEXITCODE

    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 add --pool channels --id test_channel --label "自检临时渠道" --ecosystem "local" --role "临时" --enabled 2>&1
    $addChannelExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 disable test_channel --pool channels 2>&1
    $disableChannelExit = $LASTEXITCODE
    $null = & py $HandSwitchScript --config $tmpCfg9 --board-out $tmpHandBoard9 --brain-board-out $tmpBrainBoard9 remove --pool channels --id test_channel 2>&1
    $removeChannelExit = $LASTEXITCODE

    $ErrorActionPreference = $oldEap9

    # 9e) refresh production boards and verify feishu secrets / cost-saving defaults remain intact
    $statusProdOut = & py $HandSwitchScript status 2>&1
    $statusProdExit = $LASTEXITCODE
    $renderProdOut = & py $LedgerScript render 2>&1
    $renderProdExit = $LASTEXITCODE

    $locAfter = [System.IO.File]::ReadAllText($LocalConfigPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    $webhookOk = -not [string]::IsNullOrWhiteSpace($locAfter.feishu_webhook_url)
    $secretOk = -not [string]::IsNullOrWhiteSpace($locAfter.feishu_secret)
    $allowedOk = @($locAfter.allowed_feishu_open_ids).Count -ge 1
    $googleOnlyOk = (@($locAfter.brains.PSObject.Properties | Where-Object { $_.Value.enabled }).Count -eq 1) -and ($locAfter.brains.google_gemini.enabled -eq $true) -and ($locAfter.channels.feishu.enabled -eq $true)

    $brainBoardPath = Join-Path $CompanyRoot "02_主脑\当前大脑与渠道状态看板.md"
    $handBoardPath = Join-Path $CompanyRoot "03_手\当前手开关状态看板.md"
    $boardsOk = (Test-Path $brainBoardPath) -and (Test-Path $handBoardPath)
    $prodOk = ($statusProdExit -eq 0) -and ($renderProdExit -eq 0) -and $webhookOk -and $secretOk -and $allowedOk -and $googleOnlyOk -and $boardsOk

    $t9Ok = ($onlyBrainExit -eq 2) -and ($enableClaudeExit -eq 0) -and ($setPrimaryExit -eq 0) -and ($primaryObj.primary_brain -eq "claude_brain") -and ($disableGoogleExit -eq 0) -and ($lastBrainExit -eq 2) -and ($reEnableGoogleExit -eq 0) -and ($enableCodexExit -eq 0) -and ($statusExit9 -eq 0) -and $councilOk -and ($addHandExit -eq 0) -and ($checkHandExit -eq 0) -and ($removeHandExit -eq 0) -and ($addChannelExit -eq 0) -and ($disableChannelExit -eq 0) -and ($removeChannelExit -eq 0) -and $prodOk
    Add-TestResult -Name "9. v0.4 Brains/Hands/Channels Pools" -Passed $t9Ok -Detail "only_brain=$onlyBrainExit, replace_brain=($enableClaudeExit,$setPrimaryExit,$disableGoogleExit,$lastBrainExit), council=$($statusObj.effective_brain_mode)/$(@($statusObj.active_brains).Count), hands=($addHandExit,$checkHandExit,$removeHandExit), channels=($addChannelExit,$disableChannelExit,$removeChannelExit), prod=$prodOk(webhook=$webhookOk,secret=$secretOk,allowed=$allowedOk,google_only=$googleOnlyOk,boards=$boardsOk)"
} catch {
    Add-TestResult -Name "9. v0.4 Brains/Hands/Channels Pools" -Passed $false -Detail $_.Exception.Message
} finally {
    foreach ($p in @($tmpCfg9, $tmpHandBoard9, $tmpBrainBoard9)) {
        if ($p -and (Test-Path $p)) { Remove-Item -Path $p -Force -ErrorAction SilentlyContinue }
    }
}

# Test 10: paths_util.py dynamic resolution & no hardcoded user path in *.py
try {
    $pathsUtil = Join-Path $ToolDir "paths_util.py"
    $hasPathsUtil = Test-Path $pathsUtil
    $pathsOut = @()
    $pathsExit = 1
    Push-Location $ToolDir
    try {
        $pathsOut = & py -c "import paths_util as p; print(p.COMPANY_HOME); print(p.TOOL_DIR); print(p.PLUGIN_VAULT_HOME)" 2>&1
        $pathsExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }

    $pyFiles = @(Get-ChildItem -Path $ToolDir -Filter "*.py" -File)
    $hardcoded = @()
    $hardcodedUserToken = "C:\Users\di" + "zey"
    foreach ($f in $pyFiles) {
        $content = [System.IO.File]::ReadAllText($f.FullName, [System.Text.Encoding]::UTF8)
        if ($content.Contains($hardcodedUserToken)) { $hardcoded += $f.Name }
    }

    $companyHomeOut = if ($pathsOut.Count -ge 1) { [string]$pathsOut[0] } else { "" }
    $vaultOut = if ($pathsOut.Count -ge 3) { [string]$pathsOut[2] } else { "" }
    $locCfg10 = [System.IO.File]::ReadAllText($LocalConfigPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    $expectedVault = if ($env:PLUGIN_VAULT_HOME) { $env:PLUGIN_VAULT_HOME } else { [string]$locCfg10.plugin_vault_dir }
    $pathsOk = $hasPathsUtil -and ($pathsExit -eq 0) -and ($companyHomeOut -eq $CompanyRoot) -and ($vaultOut -eq $expectedVault) -and ($hardcoded.Count -eq 0) -and ($pyFiles.Count -ge 7)
    Add-TestResult -Name "10. paths_util.py Portable Paths & No Hardcoded User" -Passed $pathsOk -Detail "paths_util=$hasPathsUtil, company_home=$companyHomeOut, vault=$vaultOut, expected=$expectedVault, py_files=$($pyFiles.Count), hardcoded_user=$($hardcoded.Count)"
} catch {
    Add-TestResult -Name "10. paths_util.py Portable Paths & No Hardcoded User" -Passed $false -Detail $_.Exception.Message
}

# Test 11: watch_inbox.ps1 empty-queue silent exit + dry-run recognition (never touches production queue)
$tmpInboxDir = $null
try {
    $guid11 = [Guid]::NewGuid().ToString("N")
    $tmpInboxDir = Join-Path $env:TEMP "inbox_selftest_$guid11"
    New-Item -ItemType Directory -Path $tmpInboxDir -Force | Out-Null

    $prodQueueBefore = @(Get-ChildItem -Path $QueueDir -Filter "TASK-*.md" -File -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
    $prodStatePath = Join-Path $CompanyRoot "_同步\inbox_notified.json"
    $prodStateBefore = if (Test-Path -LiteralPath $prodStatePath) { (Get-FileHash -LiteralPath $prodStatePath -Algorithm SHA256).Hash } else { "" }

    $sw11 = [System.Diagnostics.Stopwatch]::StartNew()
    $emptyOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $WatchInboxScript -QueueDir $tmpInboxDir 2>&1)
    $emptyExit = $LASTEXITCODE
    $sw11.Stop()
    $silent = (($emptyOut -join "").Trim().Length -eq 0)

    $ticketName = "TASK-SELFTEST-01.md"
    $ticketPath = Join-Path $tmpInboxDir $ticketName
    [System.IO.File]::WriteAllText($ticketPath, "# 自检临时工单`n", (New-Object System.Text.UTF8Encoding($false)))
    $dryOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $WatchInboxScript -QueueDir $tmpInboxDir -DryRun 2>&1)
    $dryExit = $LASTEXITCODE
    $dryText = ($dryOut -join "`n")
    $recognized = $dryText.Contains($ticketName)
    $tempStateCreated = Test-Path -LiteralPath (Join-Path $tmpInboxDir ".inbox_notified.json")

    $prodQueueAfter = @(Get-ChildItem -Path $QueueDir -Filter "TASK-*.md" -File -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
    $prodStateAfter = if (Test-Path -LiteralPath $prodStatePath) { (Get-FileHash -LiteralPath $prodStatePath -Algorithm SHA256).Hash } else { "" }
    $prodUntouched = ((@($prodQueueBefore) -join "|") -eq (@($prodQueueAfter) -join "|")) -and ($prodStateBefore -eq $prodStateAfter)

    $t11Ok = ($emptyExit -eq 0) -and $silent -and ($sw11.ElapsedMilliseconds -lt 5000) -and ($dryExit -eq 0) -and $recognized -and (-not $tempStateCreated) -and $prodUntouched
    Add-TestResult -Name "11. watch_inbox.ps1 Empty-Silent & Dry-Run" -Passed $t11Ok -Detail "empty_exit=$emptyExit, silent=$silent, elapsed_ms=$($sw11.ElapsedMilliseconds), dry_exit=$dryExit, recognized=$recognized, temp_state=$tempStateCreated, prod_untouched=$prodUntouched"
} catch {
    Add-TestResult -Name "11. watch_inbox.ps1 Empty-Silent & Dry-Run" -Passed $false -Detail $_.Exception.Message
} finally {
    if ($tmpInboxDir -and (Test-Path -LiteralPath $tmpInboxDir)) {
        Remove-Item -LiteralPath $tmpInboxDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# Test 12: company_doctor.ps1 -Json exit 0 and zero real secret leakage
try {
    $docOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $DoctorScript -Json 2>&1)
    $docExit = $LASTEXITCODE
    $docText = ($docOut -join "`n")
    $docObj = $docText | ConvertFrom-Json

    $locCfg12 = [System.IO.File]::ReadAllText($LocalConfigPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    $leakDetected = $false
    $webhookVal = [string]$locCfg12.feishu_webhook_url
    $secretVal = [string]$locCfg12.feishu_secret
    if ($webhookVal.Length -gt 16 -and $docText.Contains($webhookVal)) { $leakDetected = $true }
    if ($secretVal.Length -gt 8 -and $docText.Contains($secretVal)) { $leakDetected = $true }

    $doctorCheckCount = @($docObj.checks).Count
    $t12Ok = ($docExit -eq 0) -and ($docObj.overall -eq "PASS") -and ($docObj.summary.fail -eq 0) -and ($doctorCheckCount -ge 5) -and (-not $leakDetected)
    Add-TestResult -Name "12. company_doctor.ps1 -Json & No Secret Leak" -Passed $t12Ok -Detail "exit=$docExit, overall=$($docObj.overall), checks=$doctorCheckCount, fail=$($docObj.summary.fail), leak=$leakDetected"
} catch {
    Add-TestResult -Name "12. company_doctor.ps1 -Json & No Secret Leak" -Passed $false -Detail $_.Exception.Message
}

# Test 13: Clean-Room Stranger Install (empty TEMP dir, no production pollution)
$strangerDir = $null
$oldHomeEnv13 = $env:AGENT_COMPANY_HOME
$oldVaultEnv13 = $env:PLUGIN_VAULT_HOME
try {
    $guid13 = [Guid]::NewGuid().ToString("N")
    $strangerDir = Join-Path $env:TEMP "stranger_pc_test_$guid13"
    $strangerTool = Join-Path $strangerDir "08_机房\工具\v0.3"
    $strangerCfgDir = Join-Path $strangerDir "08_机房\配置"
    New-Item -ItemType Directory -Path $strangerTool -Force | Out-Null
    New-Item -ItemType Directory -Path $strangerCfgDir -Force | Out-Null

    # Only copy the portable toolkit + template into the blank stranger machine.
    Get-ChildItem -LiteralPath $ToolDir -File | Where-Object { $_.Extension -eq ".py" -or $_.Extension -eq ".ps1" } |
        ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $strangerTool $_.Name) -Force }
    Copy-Item -LiteralPath $TemplateConfigPath -Destination (Join-Path $strangerCfgDir "company_config.template.json") -Force

    $env:AGENT_COMPANY_HOME = $strangerDir
    Remove-Item Env:PLUGIN_VAULT_HOME -ErrorAction SilentlyContinue

    $strangerInit = Join-Path $strangerTool "init_company.py"
    $strangerHand = Join-Path $strangerTool "hand_switch.py"
    $strangerLedger = Join-Path $strangerTool "task_ledger.py"
    $strangerDoctor = Join-Path $strangerTool "company_doctor.ps1"

    $initOut = @(& py $strangerInit --brain claude_brain 2>&1)
    $initExit = $LASTEXITCODE

    $statusOut13 = @(& py $strangerHand status --json 2>&1)
    $statusExit13 = $LASTEXITCODE
    $statusObj13 = ($statusOut13 -join "`n") | ConvertFrom-Json
    $primaryOk = ($statusObj13.primary_brain -eq "claude_brain")

    $brainBoard13 = Join-Path $strangerDir "02_主脑\当前大脑与渠道状态看板.md"
    $handBoard13 = Join-Path $strangerDir "03_手\当前手开关状态看板.md"
    $taskBoard13 = Join-Path $strangerDir "04_工作面\v0.3_任务总看板.md"
    $boardsOk13 = (Test-Path -LiteralPath $brainBoard13) -and (Test-Path -LiteralPath $handBoard13) -and (Test-Path -LiteralPath $taskBoard13)

    $createOut13 = @(& py $strangerLedger create --title "陌生电脑首单测试" --risk L1 --json 2>&1)
    $createExit13 = $LASTEXITCODE
    $createdObj13 = ($createOut13 -join "`n") | ConvertFrom-Json
    $ledgerPath13 = Join-Path $strangerDir "_同步\tasks_v03.json"
    $ledgerText13 = if (Test-Path -LiteralPath $ledgerPath13) { [System.IO.File]::ReadAllText($ledgerPath13, [System.Text.Encoding]::UTF8) } else { "" }
    $ledgerOk13 = ($createExit13 -eq 0) -and ($ledgerText13.Contains([string]$createdObj13.id)) -and $ledgerText13.Contains("陌生电脑首单测试")

    $docOut13 = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $strangerDoctor -Json 2>&1)
    $docExit13 = $LASTEXITCODE
    $docObj13 = ($docOut13 -join "`n") | ConvertFrom-Json
    $doctorOk13 = ($docExit13 -eq 0) -and ($docObj13.overall -eq "PASS") -and ($docObj13.summary.fail -eq 0)

    # Banned personal hardcodes must be absent (self-test assertions excluded).
    $bannedTokens = @(("diz" + "ey"), ("un" + "314"), ("D:\" + "智能体公司"), ("D:\" + "反重力专用文件夹组"))
    $scanFiles = @(Get-ChildItem -LiteralPath $strangerTool -File | Where-Object { ($_.Extension -eq ".py" -or $_.Extension -eq ".ps1") -and $_.Name -ne "run_self_test.ps1" })
    $scanFiles += @(Get-Item -LiteralPath (Join-Path $strangerCfgDir "company_config.template.json"))
    $badHits = @()
    foreach ($sf in $scanFiles) {
        $sfText = [System.IO.File]::ReadAllText($sf.FullName, [System.Text.Encoding]::UTF8)
        foreach ($tok in $bannedTokens) {
            if ($sfText.Contains($tok)) { $badHits += "$($sf.Name):$tok" }
        }
    }
    $hardcodeOk13 = ($badHits.Count -eq 0)

    $t13Ok = ($initExit -eq 0) -and ($statusExit13 -eq 0) -and $primaryOk -and $boardsOk13 -and $ledgerOk13 -and $doctorOk13 -and $hardcodeOk13
    Add-TestResult -Name "13. Clean-Room Stranger Install" -Passed $t13Ok -Detail "init=$initExit, status=$statusExit13(primary=$($statusObj13.primary_brain)), boards=$boardsOk13, ledger=$ledgerOk13, doctor=$doctorOk13(overall=$($docObj13.overall),fail=$($docObj13.summary.fail)), hardcodes=$($badHits.Count)"
} catch {
    Add-TestResult -Name "13. Clean-Room Stranger Install" -Passed $false -Detail $_.Exception.Message
} finally {
    if ($null -ne $oldHomeEnv13) { $env:AGENT_COMPANY_HOME = $oldHomeEnv13 } else { Remove-Item Env:AGENT_COMPANY_HOME -ErrorAction SilentlyContinue }
    if ($null -ne $oldVaultEnv13) { $env:PLUGIN_VAULT_HOME = $oldVaultEnv13 } else { Remove-Item Env:PLUGIN_VAULT_HOME -ErrorAction SilentlyContinue }
    if ($strangerDir -and (Test-Path -LiteralPath $strangerDir)) {
        Remove-Item -LiteralPath $strangerDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Output ""
Write-Output "=== Self-Test Summary ==="
$Results | Format-Table -AutoSize

$failed = @($Results | Where-Object { $_.Status -ne "PASS" })
if ($failed.Count -gt 0) {
    Write-Output "RESULT: FAILED ($($failed.Count) test(s) failed)"
    exit 1
}

Write-Output "RESULT: ALL $($Results.Count) TESTS PASSED"
exit 0
