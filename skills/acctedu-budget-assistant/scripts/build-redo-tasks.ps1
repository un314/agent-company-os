param(
    [string]$Json = "C:\Users\王瑜\.trae-cn\skills\acctedu-budget-assistant\assets\course\redo_tasks.json",
    [string]$PayloadDir = "C:\Users\王瑜\.trae-cn\skills\acctedu-budget-assistant\assets\payloads",
    [string]$Out = "C:\Users\王瑜\Desktop\TRAE\智慧云作业助手\错题重做任务清单.md"
)

$ErrorActionPreference = 'Stop'
$d = Get-Content -LiteralPath $Json -Raw -Encoding UTF8 | ConvertFrom-Json
$errors = New-Object System.Collections.ArrayList
$warnings = New-Object System.Collections.ArrayList

# 1. 序号唯一且连续
$seqs = @($d.tasks | ForEach-Object { [int]$_.seq })
$dup = $seqs | Group-Object | Where-Object { $_.Count -gt 1 }
foreach ($x in $dup) { [void]$errors.Add("重复序号 $($x.Name)") }
$expected = 19..39
foreach ($s in $expected) { if ($seqs -notcontains $s) { [void]$errors.Add("缺少任务 seq=$s") } }

# 2. 优先级与模块匹配
foreach ($t in $d.tasks) {
    if ($t.priority -eq 'P1' -and $t.module -ne '预算考核') { [void]$errors.Add("seq=$($t.seq) P1 必须属于预算考核") }
    if ($t.priority -eq 'P2' -and $t.module -ne '预算执行') { [void]$errors.Add("seq=$($t.seq) P2 必须属于预算执行") }
    if ([string]::IsNullOrWhiteSpace($t.verify)) { [void]$errors.Add("seq=$($t.seq) 缺少验收标准") }
    if ([string]::IsNullOrWhiteSpace($t.redo_path)) { [void]$errors.Add("seq=$($t.seq) 缺少重做路径") }
}

# 3. payload 完整性
$readyCount = 0; $missingCount = 0
foreach ($t in $d.tasks) {
    if ($t.payload_state -eq 'ready') {
        $readyCount++
        foreach ($p in $t.payload) {
            $full = Join-Path $PayloadDir $p
            if (-not (Test-Path -LiteralPath $full)) {
                [void]$errors.Add("seq=$($t.seq) payload 缺失：$p")
            }
            else {
                $j = Get-Content -LiteralPath $full -Raw -Encoding UTF8 | ConvertFrom-Json
                if (-not $j.sheet) { [void]$errors.Add("seq=$($t.seq) payload $p 缺少 sheet 字段") }
            }
        }
    }
    elseif ($t.payload_state -eq 'missing') {
        $missingCount++
        if ($t.payload.Count -gt 0) { [void]$errors.Add("seq=$($t.seq) 标记 missing 却仍有 payload") }
        [void]$warnings.Add("seq=$($t.seq) $($t.name)：无历史 payload，重做需现场读取基准值")
    }
}

# 4. 模块缺口与判据一致性
$modSum = 0
foreach ($m in $d.meta.platform_scores.modules) {
    if ([math]::Abs($m.rate - ($m.score / $m.total * 100)) -gt 0.05) { [void]$warnings.Add("$($m.module) 得分率与得分不一致，以得分率字段为准") }
    $modSum += $m.gap
}
if ([math]::Abs($modSum - (300 - $d.meta.platform_scores.score)) -gt 0.5) {
    [void]$errors.Add("模块缺口合计 $modSum ≠ 总分缺口 $(300 - $d.meta.platform_scores.score)")
}

# 5. 渲染
$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("# $($d.meta.title)（v$($d.meta.version)）")
[void]$sb.AppendLine()
[void]$sb.AppendLine("> 提取时间：$($d.meta.extracted_at)　方法：$($d.meta.extraction_method)")
[void]$sb.AppendLine()
[void]$sb.AppendLine("## 一、平台成绩基线")
[void]$sb.AppendLine()
[void]$sb.AppendLine("| 模块 | 总分 | 得分 | 得分率 | 失分 |")
[void]$sb.AppendLine("|---|---|---|---|---|")
foreach ($m in $d.meta.platform_scores.modules) {
    [void]$sb.AppendLine("| $($m.module) | $($m.total) | $($m.score) | $($m.rate)% | $($m.gap) |")
}
[void]$sb.AppendLine("| **合计** | **$($d.meta.platform_scores.total)** | **$($d.meta.platform_scores.score)** | **$($d.meta.platform_scores.rate)** | **$(300 - $d.meta.platform_scores.score)** |")
[void]$sb.AppendLine()
[void]$sb.AppendLine("> $($d.meta.caveat)")
[void]$sb.AppendLine()
[void]$sb.AppendLine("优先级规则：$($d.meta.priority_rule)")
[void]$sb.AppendLine()
[void]$sb.AppendLine("## 二、重做任务")
[void]$sb.AppendLine()
foreach ($p in @('P1', 'P2')) {
    $list = $d.tasks | Where-Object { $_.priority -eq $p } | Sort-Object seq
    [void]$sb.AppendLine("### $p（$(($list | Measure-Object).Count) 项）")
    [void]$sb.AppendLine()
    [void]$sb.AppendLine("| 序号 | 任务 | 模块 | 判据 | payload | 重做路径 | 验收标准 |")
    [void]$sb.AppendLine("|---|---|---|---|---|---|---|")
    foreach ($t in $list) {
        $pay = if ($t.payload_state -eq 'ready') { $t.payload -join ' / ' } else { '缺失（现场读取）' }
        [void]$sb.AppendLine("| $($t.seq) | $($t.name) | $($t.module) | $($t.basis) | $pay | $($t.redo_path) | $($t.verify) |")
    }
    [void]$sb.AppendLine()
}
[void]$sb.AppendLine("## 三、执行约束")
[void]$sb.AppendLine()
[void]$sb.AppendLine("1. 严格按 seq 升序重做，前序未保存会阻塞后续任务。")
[void]$sb.AppendLine("2. P1 优先：预算考核得分率 4.77%，是成绩不合格的主因。")
[void]$sb.AppendLine("3. 每项完成后必须读回表格值复核，再提交下一步。")
[void]$sb.AppendLine("4. 无 payload 的 6 项（seq19、35—39）先读取基准值再计算，禁止套用旧值。")
[void]$sb.AppendLine("5. 验收以「模块得分率」变化为唯一口径，单表无逐题反馈。")

$dir = Split-Path -Parent $Out
if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
Set-Content -LiteralPath $Out -Value $sb.ToString() -Encoding UTF8

Write-Output "=== 重做清单校验 ==="
Write-Output ("任务数: {0}  P1: {1}  P2: {2}  payload就绪: {3}  待现场读取: {4}" -f $d.tasks.Count, ($d.tasks | Where-Object { $_.priority -eq 'P1' }).Count, ($d.tasks | Where-Object { $_.priority -eq 'P2' }).Count, $readyCount, $missingCount)
if ($errors.Count -eq 0) { Write-Output "RESULT: PASS（0 错误）" } else { Write-Output "RESULT: FAIL（$($errors.Count) 错误）"; $errors | ForEach-Object { Write-Output " - $_" } }
$warnings | ForEach-Object { Write-Output " warn: $_" }
Write-Output "OUTPUT: $Out"
