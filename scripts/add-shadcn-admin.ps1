#requires -Version 5.1
$ErrorActionPreference = 'Stop'
$mp = 'D:\github专用仓库\plugin-vault\manifest.json'
$Utf8 = New-Object System.Text.UTF8Encoding($false)
$m = Get-Content $mp -Raw -Encoding UTF8 | ConvertFrom-Json
if (@($m.plugins | Where-Object { $_.name -eq 'shadcn-admin' }).Count -eq 0) {
    $m.plugins += [pscustomobject]@{
        name = 'shadcn-admin'; dir = 'shadcn-admin'; upstream = 'satnaing/shadcn-admin'; fork = $null; commit = ''
        type = 'app'; cat = '资源'
        desc = '开箱即用的后台管理模板：Shadcn + Vite + Tailwind，含表格、表单、鉴权与主题切换（MIT，17k★）'
        run = 'pnpm install && pnpm dev；按需拉取，本机不常驻'
        local = '仅登记'; storage = 'ondemand'
    }
}
$m.generatedAt = (Get-Date -Format 'yyyy-MM-dd')
[System.IO.File]::WriteAllText($mp, ($m | ConvertTo-Json -Depth 6), $Utf8)
"总数 $($m.plugins.Count)；资源 $(@($m.plugins | Where-Object cat -eq '资源').Count)"
