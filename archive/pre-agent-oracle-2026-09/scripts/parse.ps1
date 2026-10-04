$ErrorActionPreference='Stop'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$fxdir=Join-Path $out 'fx'
$sdir=Join-Path $out 'sum'
$pdir=Join-Path $out 'scans'
New-Item -ItemType Directory -Force -Path $sdir,$pdir | Out-Null
$ids=Get-ChildItem $fxdir -Filter *.html | ForEach-Object {[System.IO.Path]::GetFileNameWithoutExtension($_.Name)}
$idx=Join-Path $out 'index.txt'
"id | tier | KO | status | markets | BLEN" | Out-File $idx -Encoding utf8
$fail=@()
foreach($id in $ids){
  try{
  $b=[System.IO.File]::ReadAllText((Join-Path $fxdir ($id+'.html')))
  $title=([regex]::Match($b,'<summary>([\s\S]{5,150}?)<span class="fr-tier"')).Groups[1].Value -replace '<[^>]+>','' -replace '\s+',' '
  $tier=([regex]::Match($b,'<span class="fr-tier">([^<]+)')).Groups[1].Value
  $kos=([regex]::Matches($b,'<span class="fr-meta">(\d{4}-\d{2}-\d{2} \d{2}:\d{2})</span>'))
  $ko=''; if($kos.Count -gt 0){$ko=$kos[0].Groups[1].Value}
  $mkt=([regex]::Match($b,'<span class="fr-meta">([\d,]+) markets</span>')).Groups[1].Value
  $status=([regex]::Match($b,'<span class="fr-status">([^<]+)')).Groups[1].Value
  "$id | $tier | $ko | $status | $mkt | $($b.Length)" | Out-File $idx -Append -Encoding utf8
  # sum file
  $sf=Join-Path $sdir ($id+'.txt')
  "TITLE: $title" | Out-File $sf -Encoding utf8
  "TIER: $tier" | Out-File $sf -Append -Encoding utf8
  "KO: $ko" | Out-File $sf -Append -Encoding utf8
  "STATUS: $status" | Out-File $sf -Append -Encoding utf8
  "MARKETS: $mkt" | Out-File $sf -Append -Encoding utf8
  foreach($m in [regex]::Matches($b,'<div class="fr-rawstats-row"><span>([^<]+)</span>([\s\S]*?)</div>')){
    $lab=$m.Groups[1].Value; $val=$m.Groups[2].Value -replace '<[^>]+>',' ' -replace '&#x27;',"'"
    $val=$val -replace '\s+',' '
    "$lab|$val" | Out-File $sf -Append -Encoding utf8
  }
  foreach($m in [regex]::Matches($b,'<div class="fr-gap[^"]*"[^>]*>([\s\S]{0,400}?)</div>')){
    ("GAP: " + (($m.Groups[1].Value -replace '<[^>]+>',' ') -replace '\s+',' ').Trim()) | Out-File $sf -Append -Encoding utf8
  }
  foreach($m in [regex]::Matches($b,'<div class="fr-insufficient[^"]*"[^>]*>([\s\S]{0,120}?)</div>')){
    ("INSUFF: " + (($m.Groups[1].Value -replace '<[^>]+>',' ') -replace '\s+',' ').Trim()) | Out-File $sf -Append -Encoding utf8
  }
  # prices
  $pf=Join-Path $pdir ("prices_{0}.txt" -f $id)
  $rows=@()
  foreach($m in [regex]::Matches($b,'<div class="fr-market-row">([\s\S]*?)</div>')){
    $t=$m.Groups[1].Value -replace '<[^>]+>',' ' -replace '&quot;','"' -replace '&#x27;',"'"
    $t=$t -replace '\s+',' '
    $rows+=$t.Trim()
  }
  [System.IO.File]::WriteAllLines($pf,$rows,[System.Text.UTF8Encoding]::new($false))
  } catch { $fail += "$id : $($_.Exception.Message)" }
}
if($fail.Count -gt 0){$fail | Out-File (Join-Path $out 'parse_fail.txt') -Encoding utf8}else{"no parse failures" | Out-File (Join-Path $out 'parse_fail.txt') -Encoding utf8}
"DONE $($ids.Count)"