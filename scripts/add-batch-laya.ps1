#requires -Version 5.1
$ErrorActionPreference = 'Stop'
$mp = 'D:\github专用仓库\plugin-vault\manifest.json'
$Utf8 = New-Object System.Text.UTF8Encoding($false)
$m = Get-Content $mp -Raw -Encoding UTF8 | ConvertFrom-Json

$new = @(
    @{ name='laya'; dir='laya'; upstream='NandhaKishorM/laya'; type='python'; cat='AI';
       desc='非自回归决策引擎：一次前向给出选择/打分/是非判断，支持 100+ 语言，自带按请求选检查点的路由器（Apache-2.0，35.9k★）';
       run='按 README 装推理依赖；本地跑需下载对应 checkpoint，显存要求高，建议按需' },
    @{ name='jev'; dir='jev'; upstream='BillionsBobby/JevRouter'; type='sdk'; cat='AI';
       desc='Jev 闭源托管决策模型：核心不开源，只登记官方路由 SDK 与周边（如 JevRouter，让 LLM 理解任务、Jev 做带概率的路由决策）';
       run='核心模型走托管接口；SDK 见 JevRouter，按需拉取' },
    @{ name='wcmigrate'; dir='WCMigrate'; upstream='yangokok886/WCMigrate'; type='tool'; cat='生活与科技';
       desc='iOS 26–27.2 微信聊天记录迁移工具，利用 worse_query 迁移应用数据（GPL-3.0）';
       run='按 README 在对应 iOS 版本环境使用；不常驻，按需取' }
)

$added = @()
foreach ($n in $new) {
    if (@($m.plugins | Where-Object { $_.name -eq $n.name }).Count -gt 0) { continue }
    $m.plugins += [pscustomobject]@{
        name = $n.name; dir = $n.dir; upstream = $n.upstream; fork = $null; commit = ''
        type = $n.type; desc = $n.desc; run = $n.run; cat = $n.cat; local = '仅登记'; storage = 'ondemand'
    }
    $added += $n.name
}
$m.generatedAt = (Get-Date -Format 'yyyy-MM-dd')
[System.IO.File]::WriteAllText($mp, ($m | ConvertTo-Json -Depth 6), $Utf8)
"新增: $($added -join ', ')；总数 $($m.plugins.Count)"
"分类: " + (($m.plugins | Group-Object cat | ForEach-Object { "$($_.Name)=$($_.Count)" }) -join ' ')
