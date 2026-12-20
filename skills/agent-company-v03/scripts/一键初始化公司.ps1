param(
    [string]$HomePath = "",
    [ValidateSet("google_gemini", "claude_brain", "openai_codex", "deepseek_r1", "grok_brain")]
    [string]$Brain = "",
    [string]$Vault = "",
    [switch]$Force,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$InitScript = Join-Path $PSScriptRoot "init_company.py"
if (-not (Test-Path -LiteralPath $InitScript)) {
    Write-Error "未找到 init_company.py：$InitScript"
    exit 1
}

$PyArgs = @($InitScript)
if (-not [string]::IsNullOrWhiteSpace($HomePath)) { $PyArgs += @("--home", $HomePath) }
if (-not [string]::IsNullOrWhiteSpace($Brain)) { $PyArgs += @("--brain", $Brain) }
if (-not [string]::IsNullOrWhiteSpace($Vault)) { $PyArgs += @("--vault", $Vault) }
if ($Force) { $PyArgs += "--force" }
if ($Rest) { $PyArgs += $Rest }

& py @PyArgs
exit $LASTEXITCODE
