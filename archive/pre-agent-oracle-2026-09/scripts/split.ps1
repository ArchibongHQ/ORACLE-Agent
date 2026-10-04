$ErrorActionPreference='Stop'
$src='C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-13.html'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$fxdir=Join-Path $out 'fx'
New-Item -ItemType Directory -Force -Path $fxdir | Out-Null
$raw=[System.IO.File]::ReadAllText($src)
# positions of all real fxr- block starts (not fxr-e-)
$starts=New-Object System.Collections.Generic.List[object]
foreach($m in [regex]::Matches($raw,'id="fxr-(?!e-)')){
  $starts.Add(@{Pos=$m.Index; Id=([regex]::Match($raw.Substring($m.Index,80),'fxr-[A-Za-z0-9_-]+')).Value})
}
"start count: $($starts.Count)" | Out-File (Join-Path $out 'split.txt') -Encoding utf8
for($i=0;$i -lt $starts.Count;$i++){
  $s=$starts[$i].Pos
  $e= if($i -lt $starts.Count-1){$starts[$i+1].Pos}else{$raw.Length}
  $block=$raw.Substring($s,$e-$s)
  $id=$starts[$i].Id
  [System.IO.File]::WriteAllText((Join-Path $fxdir ("{0}.html" -f $id)),$block,[System.Text.UTF8Encoding]::new($false))
}
# index
$idx=Join-Path $out 'index.txt'
"id | tier | KO | status | BLEN" | Out-File $idx -Encoding utf8
foreach($s in $starts){
  $id=$s.Id
  $block=[System.IO.File]::ReadAllText((Join-Path $fxdir ($id+'.html')))
  $title=([regex]::Match($block,'<h[23][^>]*>([\s\S]{5,120}?)</h[23]>')).Groups[1].Value -replace '<[^>]+>','' -replace '\s+',' '
  $tier=([regex]::Match($block,'fr-tier[^>]*>\s*([^<\s]{1,20})')).Groups[1].Value
  $ko=([regex]::Match($block,'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z')).Value
  $status=([regex]::Match($block,'(?i)(status[^<>\n]{0,40})')).Groups[1].Value -replace '\s+',' '
  "$id | $tier | $ko | $status | $($block.Length)" | Out-File $idx -Append -Encoding utf8
}
"DONE" | Out-File (Join-Path $out 'split.txt') -Append -Encoding utf8
# dump first block header sample for structure inspection
$first=$starts[0].Id
$b=[System.IO.File]::ReadAllText((Join-Path $fxdir ($first+'.html')))
$b.Substring(0,[Math]::Min(12000,$b.Length)) | Out-File (Join-Path $out 'sample_first_block.txt') -Encoding utf8
"OK $($starts.Count)"