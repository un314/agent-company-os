param(
    [string]$On = "",
    [string]$Off = "",
    [string]$Toggle = "",
    [string]$Check = "",
    [string]$Pool = "auto",
    [string]$SetPrimary = "",
    [string]$SetMode = "",
    [switch]$Json
)

$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$HandSwitchScript = Join-Path $PSScriptRoot "hand_switch.py"

$cliArgs = @($HandSwitchScript)
$selected = @($On, $Off, $Toggle, $Check) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
if ($selected.Count -gt 1) {
    [Console]::Error.WriteLine("ERROR: 请每次只指定一个操作参数（-On / -Off / -Toggle / -Check）。")
    exit 2
}

if (-not [string]::IsNullOrWhiteSpace($SetPrimary)) {
    $cliArgs += @("set-primary", $SetPrimary.Trim())
} elseif (-not [string]::IsNullOrWhiteSpace($SetMode)) {
    $cliArgs += @("set-mode", $SetMode.Trim())
} elseif (-not [string]::IsNullOrWhiteSpace($On)) {
    $cliArgs += @("enable", $On.Trim())
    if ($Pool -and $Pool -ne "auto") { $cliArgs += @("--pool", $Pool) }
} elseif (-not [string]::IsNullOrWhiteSpace($Off)) {
    $cliArgs += @("disable", $Off.Trim())
    if ($Pool -and $Pool -ne "auto") { $cliArgs += @("--pool", $Pool) }
} elseif (-not [string]::IsNullOrWhiteSpace($Toggle)) {
    $cliArgs += @("toggle", $Toggle.Trim())
    if ($Pool -and $Pool -ne "auto") { $cliArgs += @("--pool", $Pool) }
} elseif (-not [string]::IsNullOrWhiteSpace($Check)) {
    $cliArgs += @("check", $Check.Trim())
    if ($Pool -and $Pool -ne "auto") { $cliArgs += @("--pool", $Pool) }
} else {
    $cliArgs += @("status")
}

if ($Json) {
    $cliArgs += "--json"
}

& py @cliArgs
exit $LASTEXITCODE
