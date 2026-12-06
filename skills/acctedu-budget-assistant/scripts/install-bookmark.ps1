param(
    [switch]$Launch,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$urlFile = Join-Path $root 'assets\v3_url.txt'
$nameFile = Join-Path $root 'assets\bookmark_name.txt'
if (!(Test-Path $urlFile)) { throw "Missing assets\v3_url.txt" }
if (!(Test-Path $nameFile)) { throw "Missing assets\bookmark_name.txt" }
$url = [IO.File]::ReadAllText($urlFile, [Text.Encoding]::UTF8).Trim()
$name = [IO.File]::ReadAllText($nameFile, [Text.Encoding]::UTF8).Trim()
if ($url.Length -lt 1000) { throw "Bookmark URL looks truncated" }

$profile = Join-Path $env:LOCALAPPDATA 'Microsoft\Edge\User Data\Default'
$bookmarks = Join-Path $profile 'Bookmarks'
if (!(Test-Path $bookmarks)) { throw "Edge Default profile not found at $bookmarks. Open Edge once first." }

if ($DryRun) {
    Write-Output ("OK url=" + $url.Length + " name=" + $name + " profile=" + $profile)
    exit 0
}

if (Get-Process msedge -ErrorAction SilentlyContinue) {
    throw "Close Edge completely before installing the bookmark, then run again."
}

$backup = $bookmarks + '.bak.' + (Get-Date -Format 'yyyyMMdd_HHmmss')
Copy-Item $bookmarks $backup
Write-Output ("Backup: " + $backup)

$json = Get-Content $bookmarks -Raw -Encoding UTF8 | ConvertFrom-Json
$children = @($json.roots.bookmark_bar.children)
$existing = $children | Where-Object { $_.name -eq $name -or ($_.url -and $_.url.Length -eq $url.Length) } | Select-Object -First 1
if ($existing) {
    $existing.name = $name
    $existing.url = $url
    $existing.type = 'url'
} else {
    $id = [guid]::NewGuid().ToString()
    $new = [pscustomobject]@{
        date_added = '13300000000000000'
        guid = $id
        id = $id
        name = $name
        type = 'url'
        url = $url
    }
    $children += $new
    $json.roots.bookmark_bar.children = $children
}
$out = $json | ConvertTo-Json -Depth 100
[IO.File]::WriteAllText($bookmarks, $out, (New-Object Text.UTF8Encoding($false)))
Write-Output ("Bookmark installed: " + $name + " (" + $url.Length + " chars)")

if ($Launch) {
    $edge = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
    if (!(Test-Path $edge)) { $edge = 'C:\Program Files\Microsoft\Edge\Application\msedge.exe' }
    if (Test-Path $edge) {
        Start-Process 'explorer.exe' -ArgumentList ('"' + $edge + '"')
    } else {
        Write-Output "Edge not found; start it manually."
    }
}
