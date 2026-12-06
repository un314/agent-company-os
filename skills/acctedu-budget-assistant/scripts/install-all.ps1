param(
    [switch]$InstallBookmark
)

$ErrorActionPreference = 'Stop'
$src = Split-Path $PSScriptRoot -Parent
$root = Join-Path $env:USERPROFILE '.trae-cn\skills'
$dst = Join-Path $root 'acctedu-budget-assistant'
if (!(Test-Path $root)) { New-Item -ItemType Directory -Force -Path $root | Out-Null }
if (!(Test-Path $dst)) {
    Copy-Item $src $dst -Recurse -Force
    Write-Output ("Skill installed: " + $dst)
} else {
    $srcPath = (Resolve-Path $src).Path
    $dstPath = (Resolve-Path $dst).Path
    if ($srcPath -ne $dstPath) {
        Copy-Item $src $dst -Recurse -Force
        Write-Output ("Skill updated: " + $dst)
    } else {
        Write-Output ("Skill already in place: " + $dst)
    }
}
if ($InstallBookmark) {
    & (Join-Path $dst 'scripts\install-bookmark.ps1') -Launch
}
