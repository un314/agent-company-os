param(
    [string]$OutDir = (Join-Path ([Environment]::GetFolderPath('Desktop')) 'TRAE')
)

$ErrorActionPreference = 'Stop'
$skillRoot = Split-Path $PSScriptRoot -Parent
if (!(Test-Path $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }
$zip = Join-Path $OutDir 'acctedu-budget-assistant.zip'
$skill = Join-Path $OutDir 'acctedu-budget-assistant.skill'
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path $skillRoot -DestinationPath $zip -CompressionLevel Optimal
Copy-Item $zip $skill -Force
Write-Output ("Package: " + $zip + " (" + (Get-Item $zip).Length + " bytes)")
Write-Output ("Portable: " + $skill + " (" + (Get-Item $skill).Length + " bytes)")
