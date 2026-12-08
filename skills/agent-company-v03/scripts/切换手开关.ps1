param(
    [string]$On = "",
    [string]$Off = "",
    [string]$Toggle = "",
    [string]$Check = "",
    [switch]$Json
)

$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$HandSwitchScript = "D:\智能体公司\08_机房\工具\v0.3\hand_switch.py"

$cliArgs = @($HandSwitchScript)
$selected = @($On, $Off, $Toggle, $Check) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
if ($selected.Count -gt 1) {
    [Console]::Error.WriteLine("ERROR: 请每次只指定一个操作参数（-On / -Off / -Toggle / -Check）。")
    exit 2
}

if (-not [string]::IsNullOrWhiteSpace($On)) {
    $cliArgs += @("enable", $On.Trim())
} elseif (-not [string]::IsNullOrWhiteSpace($Off)) {
    $cliArgs += @("disable", $Off.Trim())
} elseif (-not [string]::IsNullOrWhiteSpace($Toggle)) {
    $cliArgs += @("toggle", $Toggle.Trim())
} elseif (-not [string]::IsNullOrWhiteSpace($Check)) {
    $cliArgs += @("check", $Check.Trim())
} else {
    $cliArgs += @("status")
}

if ($Json) {
    $cliArgs += "--json"
}

& py @cliArgs
exit $LASTEXITCODE
