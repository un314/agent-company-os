<#
.SYNOPSIS
  Antigravity 防黑屏与防上下文爆炸 Tier-0 守护脚本 (零黑框静默版 v2)
.DESCRIPTION
  默认由计划任务 AgentCompany_AgyHealthGuard 每天凌晨 03:30 零黑框执行（关机错过则下次开机自动补跑）：
  1. -CleanCache     : 清理 Antigravity 5 个安全可重建缓存目录
  2. -CleanOldConvs  : 自动清理超过 ConvMaxDays 天 (默认7天) 未修改的旧对话 (conversations + brain)
  3. -CleanWorkLogs  : 自动清理 D:\智能体工作记录_可随时清理 下超过 WorkLogMaxDays 天 (默认14天) 的过期文件
  4. 巡检日志统一写入 D:\智能体工作记录_可随时清理\01_巡检与运行日志\agy_health_guard.log
#>
param(
  [double]$WarnConvMB = 8.0,
  [int]$ConvMaxDays = 7,
  [int]$WorkLogMaxDays = 14,
  [switch]$CleanCache,
  [switch]$CleanOldConvs,
  [switch]$CleanWorkLogs,
  [switch]$Json
)

$ErrorActionPreference = 'SilentlyContinue'
$now = Get-Date
$nowStr = $now.ToString('yyyy-MM-dd HH:mm:ss')

$convDir  = Join-Path $env:USERPROFILE '.gemini\antigravity\conversations'
$brainDir = Join-Path $env:USERPROFILE '.gemini\antigravity\brain'
$logFile  = Join-Path $env:APPDATA 'Antigravity\logs\main.log'

$workRoot = 'D:\智能体公司\09_杂物\工作记录_可随时清理'
$logDir   = Join-Path $workRoot '01_巡检与运行日志'
$guardLog = Join-Path $logDir 'agy_health_guard.log'
foreach ($d in @($workRoot, $logDir, (Join-Path $workRoot '02_对话交接与草稿'), (Join-Path $workRoot '03_临时脚本与测试垃圾'))) {
  if (!(Test-Path $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
}

# 1. 清理安全缓存
$cleanedCache = 0
if ($CleanCache) {
  $cacheDirs = @(
    (Join-Path $env:APPDATA 'Antigravity\Cache'),
    (Join-Path $env:APPDATA 'Antigravity\GPUCache'),
    (Join-Path $env:APPDATA 'Antigravity\Code Cache'),
    (Join-Path $env:APPDATA 'Antigravity\GrShaderCache'),
    (Join-Path $env:APPDATA 'Antigravity\ShaderCache')
  )
  foreach ($cd in $cacheDirs) {
    if (Test-Path $cd) {
      Get-ChildItem $cd -Recurse -File | ForEach-Object {
        try { Remove-Item $_.FullName -Force -ErrorAction Stop; $cleanedCache++ } catch {}
      }
    }
  }
}

# 2. 清理超过 ConvMaxDays 天未修改的旧对话 (安全保护最近活跃会话)
$cleanedConvs = 0
if ($CleanOldConvs) {
  $cutoff = $now.AddDays(-$ConvMaxDays)
  if (Test-Path $convDir) {
    Get-ChildItem $convDir -File | Where-Object { $_.LastWriteTime -lt $cutoff } | ForEach-Object {
      try { Remove-Item $_.FullName -Force -ErrorAction Stop; $cleanedConvs++ } catch {}
    }
  }
  if (Test-Path $brainDir) {
    Get-ChildItem $brainDir -Directory | Where-Object { $_.LastWriteTime -lt $cutoff } | ForEach-Object {
      try { Remove-Item $_.FullName -Recurse -Force -ErrorAction Stop; $cleanedConvs++ } catch {}
    }
  }
}

# 3. 清理 D 盘统一工作记录目录中超过 WorkLogMaxDays 天的过期文件 (不删自身正在写的 guardLog)
$cleanedWork = 0
if ($CleanWorkLogs -and (Test-Path $workRoot)) {
  $workCutoff = $now.AddDays(-$WorkLogMaxDays)
  Get-ChildItem $workRoot -Recurse -File | Where-Object {
    $_.FullName -ne $guardLog -and $_.Extension -ne '.bat' -and $_.LastWriteTime -lt $workCutoff
  } | ForEach-Object {
    try { Remove-Item $_.FullName -Force -ErrorAction Stop; $cleanedWork++ } catch {}
  }
}

# 4. 采集当前健康指标
$os = Get-CimInstance Win32_OperatingSystem
$memUsedPct = [math]::Round((1 - $os.FreePhysicalMemory / $os.TotalVisibleMemorySize) * 100, 1)
$agyProcs = Get-Process -Name 'Antigravity' -ErrorAction SilentlyContinue
$agyTotalMB = [math]::Round((($agyProcs | Measure-Object WorkingSet64 -Sum).Sum) / 1MB, 1)
$agyMaxMB = [math]::Round((($agyProcs | Measure-Object WorkingSet64 -Maximum).Maximum) / 1MB, 1)

$bloated = @()
if (Test-Path $convDir) {
  Get-ChildItem $convDir -File | ForEach-Object {
    $mb = [math]::Round($_.Length / 1MB, 2)
    if ($mb -ge $WarnConvMB) {
      $bloated += [PSCustomObject]@{ Name = $_.Name; MB = $mb; LastWrite = $_.LastWriteTime.ToString('yyyy-MM-dd HH:mm') }
    }
  }
}

$convTotalMB  = if (Test-Path $convDir)  { [math]::Round(((Get-ChildItem $convDir -File | Measure-Object Length -Sum).Sum) / 1MB, 2) } else { 0 }
$brainTotalMB = if (Test-Path $brainDir) { [math]::Round(((Get-ChildItem $brainDir -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB, 2) } else { 0 }
$workTotalMB  = [math]::Round(((Get-ChildItem $workRoot -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB, 2)

Add-Content -Path $guardLog -Encoding UTF8 -Value ("[{0}] Mem={1}% | AGY={2}MB(max={3}MB) | Conv={4}MB | Brain={5}MB | D盘记录={6}MB | 超{7}MB膨胀={8} | 清缓存={9} 清旧对话={10} 清过期记录={11}" -f $nowStr, $memUsedPct, $agyTotalMB, $agyMaxMB, $convTotalMB, $brainTotalMB, $workTotalMB, $WarnConvMB, $bloated.Count, $cleanedCache, $cleanedConvs, $cleanedWork)

if ($Json) {
  [PSCustomObject]@{
    timestamp       = $nowStr
    mem_used_pct    = $memUsedPct
    agy_total_mb    = $agyTotalMB
    agy_max_proc_mb = $agyMaxMB
    conv_total_mb   = $convTotalMB
    brain_total_mb  = $brainTotalMB
    work_root_mb    = $workTotalMB
    bloated_count   = $bloated.Count
    cleaned_cache   = $cleanedCache
    cleaned_convs   = $cleanedConvs
    cleaned_work    = $cleanedWork
  } | ConvertTo-Json -Depth 4
} else {
  Write-Output ("[{0}] 内存:{1}% | Antigravity:{2}MB(最高{3}MB) | 对话:{4}MB | Brain:{5}MB | D盘记录:{6}MB | 清缓存:{7} 清旧对话:{8} 清过期记录:{9}" -f $nowStr, $memUsedPct, $agyTotalMB, $agyMaxMB, $convTotalMB, $brainTotalMB, $workTotalMB, $cleanedCache, $cleanedConvs, $cleanedWork)
}
