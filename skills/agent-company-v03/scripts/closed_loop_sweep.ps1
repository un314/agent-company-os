$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$BusScript = Join-Path $PSScriptRoot "closed_loop_bus.py"
if (-not (Test-Path -LiteralPath $BusScript)) {
    exit 1
}

$PyCmd = Get-Command py -ErrorAction SilentlyContinue
if (-not $PyCmd) {
    $PyCmd = Get-Command python -ErrorAction SilentlyContinue
}
if (-not $PyCmd) {
    exit 1
}

& $PyCmd.Source $BusScript sweep
exit $LASTEXITCODE
