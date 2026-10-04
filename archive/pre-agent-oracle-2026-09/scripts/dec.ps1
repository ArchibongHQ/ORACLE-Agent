$ErrorActionPreference='Stop'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$pdir=Join-Path $out 'scans'
$ddir=Join-Path $out 'dec'
New-Item -ItemType Directory -Force -Path $ddir | Out-Null
$ids=Get-ChildItem $pdir -Filter 'prices_*.txt' | ForEach-Object {[System.IO.Path]::GetFileNameWithoutExtension($_.Name) -replace '^prices_',''}
foreach($id in $ids){
  $pf=Join-Path $pdir ("prices_{0}.txt" -f $id)
  $lines=[System.IO.File]::ReadAllLines($pf)
  $sel=@()
  foreach($l in $lines){
    if($l -match '(?i)Over/Under|GG/NG|Both Teams to Score|Double Chance|Draw No Bet|Asian Handicap|Win Either Half|Corners - Over|Corner Handicap|Excluded Number|Home Team to Win Either|Away Team to Win Either|or Over 2.5|Home or Over|Away or Over'){
      if($l -match '(?i)Early Goals|1X2 &amp;|minsnr|Both Teams to Score in Both Halves|GG/NG 2\+|1st/2nd Half GG') { continue }
      if($l -match '(?i)asian handicap' -and $l -notmatch '(?i)\[Main\]'){ continue }
      $sel+=$l
    }
  }
  [System.IO.File]::WriteAllLines((Join-Path $ddir ("dec_{0}.txt" -f $id)),$sel,[System.Text.UTF8Encoding]::new($false))
}
"dec2 done"