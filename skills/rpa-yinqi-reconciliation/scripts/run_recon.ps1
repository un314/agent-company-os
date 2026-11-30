# run_recon.ps1 - one command: xlsx -> a1..a8 -> fill & save on the RPA page -> verify
#
# usage:
#   powershell -ExecutionPolicy Bypass -File run_recon.ps1 -EnvUrl "https://cloud.acctedu.com/#/rpaIndex?params=..." -DataDir "C:\path\to\xlsx-folder"
#   powershell -ExecutionPolicy Bypass -File run_recon.ps1 -EnvUrl "..." -ZipPath "C:\path\data.zip"
#   powershell -ExecutionPolicy Bypass -File run_recon.ps1 -EnvUrl "..." -ZipUrl "https://.../data.zip"
#
# options:
#   -WorkDir <dir>     scratch dir (default %TEMP%\rpa_recon_run)
#   -Port 9223         CDP port
#   -Headless          run Edge headless (no window)
#   -KeepBrowser       leave the browser open when done
#   -EdgePath <exe>    explicit msedge.exe
#   -PlanOnly          compute the plan and stop (no browser)
#
# exit: 0 all companies saved + payload verified | 1 failure | 2 setup problem
param(
  [Parameter(Mandatory = $true)][string]$EnvUrl,
  [string]$DataDir,
  [string]$ZipPath,
  [string]$ZipUrl,
  [string]$WorkDir = (Join-Path $env:TEMP 'rpa_recon_run'),
  [int]$Port = 9223,
  [switch]$Headless,
  [switch]$KeepBrowser,
  [switch]$PlanOnly,
  [string]$EdgePath
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$recon = Join-Path $here 'recon.ps1'
$fill = Join-Path $here 'fill_all.js'

function Say($m) { Write-Host $m }

# ---------- 1. locate the xlsx files ----------
$work = $WorkDir
New-Item -ItemType Directory -Force -Path $work | Out-Null

if (-not $DataDir) {
  if ($ZipPath) {
    $ext = Join-Path $work 'data'
    if (Test-Path $ext) { Remove-Item $ext -Recurse -Force }
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $ext -Force
    $DataDir = $ext
  } elseif ($ZipUrl) {
    $zipLocal = Join-Path $work 'data.zip'
    Say "DOWN download $ZipUrl"
    Invoke-WebRequest -Uri $ZipUrl -OutFile $zipLocal -UseBasicParsing
    $ext = Join-Path $work 'data'
    if (Test-Path $ext) { Remove-Item $ext -Recurse -Force }
    Expand-Archive -LiteralPath $zipLocal -DestinationPath $ext -Force
    $DataDir = $ext
  }
}
if (-not $DataDir) { Say 'ERROR: need -DataDir or -ZipPath or -ZipUrl'; exit 2 }

$books = @(Get-ChildItem -LiteralPath $DataDir -Recurse -Filter *.xlsx |
  Where-Object { $_.Name -notlike '~$*' })
if ($books.Count -eq 0) { Say "ERROR: no .xlsx under $DataDir"; exit 2 }
Say "FOUND $($books.Count) xlsx"

# ---------- 2. compute the plan ----------
$planDir = Join-Path $work 'plan'
if (Test-Path $planDir) { Remove-Item $planDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $planDir | Out-Null

$plans = @()
foreach ($b in $books) {
  $jf = Join-Path $planDir ($b.BaseName + '.json')
  & powershell -NoProfile -ExecutionPolicy Bypass -File $recon -Path $b.FullName -JsonFile $jf | ForEach-Object { Say $_ }
  if (-not (Test-Path $jf)) { Say "ERROR: no plan json for $($b.Name)"; exit 2 }
  $o = Get-Content -LiteralPath $jf -Raw -Encoding UTF8 | ConvertFrom-Json
  $plans += $o
  if (-not $o.balanced) { Say "ERROR: $($o.company) is NOT balanced (a4=$($o.a4) a8=$($o.a8))"; exit 2 }
  if (-not $o.code) { Say "WARN: $($o.company) has no check code in the xlsx (a9 would be empty)" }
}

$planFile = Join-Path $work 'plan.json'
$enc = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($planFile, (ConvertTo-Json -InputObject @($plans) -Depth 4 -Compress), $enc)
Say "PLAN  $planFile  ($($plans.Count) companies, all balanced)"
if ($PlanOnly) { exit 0 }

# ---------- 3. preflight: node ----------
$node = (Get-Command node -ErrorAction SilentlyContinue)
if (-not $node) { Say 'ERROR: node not found in PATH (need Node >= 22)'; exit 2 }
$nv = (& node -v).Trim().TrimStart('v')
if ([int]($nv.Split('.')[0]) -lt 22) { Say "ERROR: node $nv is too old (need >= 22 for global WebSocket)"; exit 2 }
Say "NODE  $nv"

# ---------- 4. start Edge with a dedicated profile ----------
if (-not $EdgePath) {
  $cands = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'),
    (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe')
  )
  $EdgePath = $cands | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if (-not $EdgePath) { Say 'ERROR: msedge.exe not found; pass -EdgePath'; exit 2 }

$profileDir = Join-Path $work 'edgeprof'
$args = @(
  "--remote-debugging-port=$Port",
  "--user-data-dir=$profileDir",
  '--no-first-run', '--no-default-browser-check',
  '--remote-allow-origins=*',
  '--window-size=1400,900',
  '--disable-features=msEdgeSidebarV2',
  $EnvUrl
)
if ($Headless) { $args = @('--headless=new') + $args }

Say "EDGE  $EdgePath (port $Port)"
$edge = Start-Process -FilePath $EdgePath -ArgumentList $args -PassThru

$up = $false
for ($i = 0; $i -lt 150; $i++) {
  Start-Sleep -Seconds 1
  try {
    $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/json/version" -UseBasicParsing -TimeoutSec 2
    if ($r.StatusCode -eq 200) { $up = $true; break }
  } catch { }
}
if (-not $up) { Say 'ERROR: CDP port never opened'; exit 2 }
Say "CDP   up after ~$($i)s (page itself can take ~60s to render)"

# ---------- 5. fill + verify ----------
$env:CDP_PORT = "$Port"
$nodeExit = 0
try {
  & node $fill $planFile
  $nodeExit = $LASTEXITCODE
} catch {
  Say "ERROR: $($_.Exception.Message)"
  $nodeExit = 1
}

# ---------- 6. cleanup ----------
$env:CDP_PORT = $null
if (-not $KeepBrowser) {
  Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine.Contains($profileDir) } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Milliseconds 500
  Say 'BROWSER closed'
} else {
  Say "BROWSER kept open (port $Port)"
}

if ($nodeExit -eq 0) { Say 'DONE  all companies saved and verified' } else { Say "DONE  with failures (node exit $nodeExit)" }
exit $nodeExit
