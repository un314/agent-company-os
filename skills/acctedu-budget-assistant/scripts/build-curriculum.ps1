param(
    [string]$Json = "C:\Users\王瑜\.trae-cn\skills\acctedu-budget-assistant\assets\course\curriculum_blueprint.json",
    [string]$Out  = "C:\Users\王瑜\Desktop\TRAE\智慧云作业助手\预算管理内容架构与分值配置_R2.md"
)

$ErrorActionPreference = 'Stop'
$data = Get-Content -LiteralPath $Json -Raw -Encoding UTF8 | ConvertFrom-Json
$errors = New-Object System.Collections.ArrayList
$warnings = New-Object System.Collections.ArrayList

# ---------- 1. 分值合计 ----------
$moduleSum = ($data.modules | Measure-Object -Property points -Sum).Sum
if ($moduleSum -ne $data.meta.total_points) {
    [void]$errors.Add("模块分值合计 $moduleSum ≠ 总分 $($data.meta.total_points)")
}

foreach ($m in $data.modules) {
    $subSum = ($m.submodules | Measure-Object -Property points -Sum).Sum
    if ($subSum -ne $m.points) {
        [void]$errors.Add("$($m.id) $($m.name)：子模块合计 $subSum ≠ 模块分值 $($m.points)")
    }
    foreach ($s in $m.submodules) {
        if ($s.points -le 0) { [void]$errors.Add("$($s.id) 分值必须为正数") }
        if (($s.knowledge_points | Measure-Object).Count -lt 4) {
            [void]$errors.Add("$($s.id) $($s.name)：知识点不足 4 条，颗粒度不达标")
        }
    }
}

# ---------- 2. 权重结构 ----------
$corePoints = ($data.modules | Where-Object { $_.role -eq '核心' } | Measure-Object -Property points -Sum).Sum
if ($corePoints -lt 60) {
    [void]$errors.Add("核心模块合计 $corePoints 分，低于 60% 要求")
}
$coreShare = [math]::Round($corePoints / $data.meta.total_points * 100, 2)
$execModule  = $data.modules | Where-Object { $_.name -eq '预算执行' }
$assessModule = $data.modules | Where-Object { $_.name -eq '预算考核' }
if (-not $execModule)  { [void]$errors.Add("缺少预算执行模块") }
if (-not $assessModule) { [void]$errors.Add("缺少预算考核模块") }
if ($execModule.points -lt 30)  { [void]$errors.Add("预算执行分值 $($execModule.points) 偏低（要求 ≥30）") }
if ($assessModule.points -lt 30) { [void]$errors.Add("预算考核分值 $($assessModule.points) 偏低（要求 ≥30）") }

# ---------- 3. 要素覆盖 ----------
foreach ($prop in $data.coverage_requirements.PSObject.Properties) {
    $moduleName = $prop.Name
    $required = $prop.Value
    $mod = $data.modules | Where-Object { $_.name -eq $moduleName }
    if (-not $mod) { [void]$errors.Add("覆盖校验：找不到模块 $moduleName"); continue }
    $tags = @($mod.tags) + @($mod.submodules | ForEach-Object { $_.tags } | Where-Object { $_ })
    foreach ($req in $required) {
        if (-not ($tags -contains $req)) {
            [void]$errors.Add("覆盖校验：$moduleName 缺少必备要素「$req」")
        }
    }
}

# ---------- 4. ID 唯一性 ----------
$ids = @()
foreach ($m in $data.modules) {
    $ids += $m.id
    foreach ($s in $m.submodules) { $ids += $s.id }
}
$dup = $ids | Group-Object | Where-Object { $_.Count -gt 1 }
foreach ($d in $dup) { [void]$errors.Add("重复 ID：$($d.Name)") }

# ---------- 5. 指标权重与等级映射 ----------
$kpiSum = ($data.kpi_library | Measure-Object -Property weight -Sum).Sum
if ($kpiSum -ne 100) { [void]$errors.Add("KPI 指标权重合计 $kpiSum ≠ 100") }

$gradeNames = @($data.grading_levels | ForEach-Object { $_.level })
$rewardNames = @($data.reward_penalty_rules | ForEach-Object { $_.level })
foreach ($g in $gradeNames) {
    if ($rewardNames -notcontains $g) { [void]$errors.Add("奖惩规则未覆盖评价档位「$g」") }
}
if (($gradeNames | Measure-Object).Count -ne 5) {
    [void]$warnings.Add("评价档位数为 $(($gradeNames | Measure-Object).Count)，行业惯例为 5 档")
}

# ---------- 6. 闭环完整性 ----------
if (($data.closed_loop | Measure-Object).Count -lt 6) {
    [void]$errors.Add("闭环环节不足 6 个，无法形成完整管理闭环")
}

# ---------- 渲染 Markdown ----------
$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("# $($data.meta.title)（$($data.meta.version) · $($data.meta.revision)）")
[void]$sb.AppendLine()
[void]$sb.AppendLine("> 数据源：``$Json``　总分：$($data.meta.total_points) 分　口径：$($data.meta.score_scale)")
[void]$sb.AppendLine()
[void]$sb.AppendLine("## 一、权重调整结论")
[void]$sb.AppendLine()
[void]$sb.AppendLine("| 模块组 | 原分值 | 调整后 | 变化 |")
[void]$sb.AppendLine("|---|---|---|---|")
[void]$sb.AppendLine("| 预算编制类 | $($data.meta.weight_policy.before.'预算编制类') | $($data.meta.weight_policy.after.'预算编制类') | 回归基础支撑定位 |")
[void]$sb.AppendLine("| 预算执行 | $($data.meta.weight_policy.before.'预算执行') | $($data.meta.weight_policy.after.'预算执行') | +$($data.meta.weight_policy.after.'预算执行' - $data.meta.weight_policy.before.'预算执行') |")
[void]$sb.AppendLine("| 预算考核 | $($data.meta.weight_policy.before.'预算考核') | $($data.meta.weight_policy.after.'预算考核') | +$($data.meta.weight_policy.after.'预算考核' - $data.meta.weight_policy.before.'预算考核') |")
[void]$sb.AppendLine("| 预算调整 | — | $($data.meta.weight_policy.after.'预算调整') | 新增独立模块 |")
[void]$sb.AppendLine()
[void]$sb.AppendLine($data.meta.weight_policy.change_note)
[void]$sb.AppendLine()
[void]$sb.AppendLine("## 二、模块分值总表")
[void]$sb.AppendLine()
[void]$sb.AppendLine("| 模块 | 定位 | 分值 | 占比 | 子模块数 |")
[void]$sb.AppendLine("|---|---|---|---|---|")
foreach ($m in $data.modules) {
    $pct = [math]::Round($m.points / $data.meta.total_points * 100, 1)
    [void]$sb.AppendLine("| $($m.name) | $($m.role) | $($m.points) | $pct% | $(($m.submodules | Measure-Object).Count) |")
}
[void]$sb.AppendLine("| **合计** | | **$moduleSum** | **100%** | |")
[void]$sb.AppendLine()
[void]$sb.AppendLine("## 三、内容架构明细")
[void]$sb.AppendLine()
foreach ($m in $data.modules) {
    [void]$sb.AppendLine("### $($m.id) $($m.name)（$($m.points) 分 · $($m.role)）")
    [void]$sb.AppendLine()
    [void]$sb.AppendLine("目标：$($m.objective)")
    [void]$sb.AppendLine()
    foreach ($s in $m.submodules) {
        [void]$sb.AppendLine("#### $($s.id) $($s.name)（$($s.points) 分 / 建议 $($s.hours) 学时）")
        [void]$sb.AppendLine()
        [void]$sb.AppendLine("| # | 知识点 |")
        [void]$sb.AppendLine("|---|---|")
        $i = 0
        foreach ($k in $s.knowledge_points) {
            $i++
            [void]$sb.AppendLine("| $i | $k |")
        }
        [void]$sb.AppendLine()
        [void]$sb.AppendLine("- 考核方式：$($s.assessment -join '；')")
        [void]$sb.AppendLine("- 交付物：$($s.deliverable)")
        [void]$sb.AppendLine()
    }
}
[void]$sb.AppendLine("## 四、配套标准与规则库")
[void]$sb.AppendLine()
[void]$sb.AppendLine("### 4.1 考核指标库（权重合计 $kpiSum%）")
[void]$sb.AppendLine()
[void]$sb.AppendLine("| 指标 | 维度 | 权重 | 计算口径 | 数据来源 | 目标 |")
[void]$sb.AppendLine("|---|---|---|---|---|---|")
foreach ($k in $data.kpi_library) { [void]$sb.AppendLine("| $($k.name) | $($k.dimension) | $($k.weight) | $($k.formula) | $($k.source) | $($k.target) |") }
[void]$sb.AppendLine()
[void]$sb.AppendLine("### 4.2 分级评价标准")
[void]$sb.AppendLine()
[void]$sb.AppendLine("| 档位 | 10 分制 | 百分制 | 比例指引 | 判定说明 |")
[void]$sb.AppendLine("|---|---|---|---|---|")
foreach ($g in $data.grading_levels) { [void]$sb.AppendLine("| $($g.level) | $($g.score_10) | $($g.score_100) | $($g.ratio_guide) | $($g.description) |") }
[void]$sb.AppendLine()
[void]$sb.AppendLine("### 4.3 偏差分级与处置")
[void]$sb.AppendLine()
[void]$sb.AppendLine("| 等级 | 区间 | 处置路径 | 时限 |")
[void]$sb.AppendLine("|---|---|---|---|")
foreach ($d in $data.deviation_levels) { [void]$sb.AppendLine("| $($d.level) | $($d.range) | $($d.handling) | $($d.time_limit) |") }
[void]$sb.AppendLine()
[void]$sb.AppendLine("### 4.4 预警阈值")
[void]$sb.AppendLine()
[void]$sb.AppendLine("| 等级 | 预算使用率 | 动作 |")
[void]$sb.AppendLine("|---|---|---|")
foreach ($w in $data.warning_thresholds) { [void]$sb.AppendLine("| $($w.level) | $($w.usage_rate) | $($w.action) |") }
[void]$sb.AppendLine()
[void]$sb.AppendLine("### 4.5 奖惩挂钩规则")
[void]$sb.AppendLine()
[void]$sb.AppendLine("| 档位 | 奖金系数 | 兑现节奏 | 说明 |")
[void]$sb.AppendLine("|---|---|---|---|")
foreach ($r in $data.reward_penalty_rules) { [void]$sb.AppendLine("| $($r.level) | $($r.bonus_coefficient) | $($r.payout) | $($r.note) |") }
[void]$sb.AppendLine()
[void]$sb.AppendLine("## 五、闭环管理路径")
[void]$sb.AppendLine()
$n = 0
foreach ($c in $data.closed_loop) { $n++; [void]$sb.AppendLine("$n. $c") }
[void]$sb.AppendLine()

$dir = Split-Path -Parent $Out
if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
Set-Content -LiteralPath $Out -Value $sb.ToString() -Encoding UTF8

# ---------- 校验报告 ----------
Write-Output "=== 校验报告 ==="
Write-Output ("模块分值和: {0}/{1}  核心占比: {2}%  预算执行: {3}  预算考核: {4}" -f $moduleSum, $data.meta.total_points, $coreShare, $execModule.points, $assessModule.points)
if ($errors.Count -eq 0) { Write-Output "RESULT: PASS（0 错误）" } else { Write-Output "RESULT: FAIL（$($errors.Count) 错误）"; $errors | ForEach-Object { Write-Output " - $_" } }
if ($warnings.Count -gt 0) { $warnings | ForEach-Object { Write-Output " warn: $_" } }
Write-Output "OUTPUT: $Out"
