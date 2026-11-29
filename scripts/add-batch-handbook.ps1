#requires -Version 5.1
$ErrorActionPreference = 'Stop'
$mp = 'D:\github专用仓库\plugin-vault\manifest.json'
$Utf8 = New-Object System.Text.UTF8Encoding($false)
$m = Get-Content $mp -Raw -Encoding UTF8 | ConvertFrom-Json

$new = @(
    @{ name='mediacrawler'; dir='MediaCrawler'; upstream='NanmiCoder/MediaCrawler'; type='python'; cat='生活与科技';
       desc='多平台内容爬虫：小红书/抖音/快手/B站/微博/贴吧/知乎的笔记、视频与评论（与 douyin-downloader 互补，后者只做下载）';
       run='pip install -r requirements.txt；先填 config 里的 cookie，再 python main.py' },
    @{ name='ai-money-maker-handbook'; dir='ai-money-maker-handbook'; upstream='XiaomingX/ai-money-maker-handbook'; type='docs'; cat='资源';
       desc='AI 副业与变现案例合集，按方向整理的可执行方案清单';
       run='直接阅读 README 与目录' }
)

$added = @()
foreach ($n in $new) {
    if (@($m.plugins | Where-Object { $_.name -eq $n.name }).Count -gt 0) { continue }
    $m.plugins += [pscustomobject]@{
        name     = $n.name
        dir      = $n.dir
        upstream = $n.upstream
        fork     = $null
        commit   = ''
        type     = $n.type
        desc     = $n.desc
        run      = $n.run
        cat      = $n.cat
        local    = '仅登记'
        storage  = 'ondemand'
    }
    $added += $n.name
}

$m.generatedAt = (Get-Date -Format 'yyyy-MM-dd')
[System.IO.File]::WriteAllText($mp, ($m | ConvertTo-Json -Depth 6), $Utf8)
"新增: $($added -join ', ')；总数 $($m.plugins.Count)"
"分类: " + (($m.plugins | Group-Object cat | ForEach-Object { "$($_.Name)=$($_.Count)" }) -join ' ')
