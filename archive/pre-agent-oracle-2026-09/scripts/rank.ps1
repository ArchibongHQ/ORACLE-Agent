$out='C:\Users\HP PC\Documents\ORACLE\evid'
$rank=Join-Path $out 'rank.txt'
"KO | mkts | G | H | C | id" | Out-File $rank -Encoding utf8
$tal=@{}
foreach($l in [System.IO.File]::ReadAllLines((Join-Path $out 'tally.txt'))){
  $p=$l -split ' \| '
  if($p.Count -gt 5 -and $p[0] -ne 'id'){ $tal[$p[0]]=@{G=$p[4];H=$p[5];C=$p[6];supp=$p[8];flags=$p[11]} }
}
foreach($l in [System.IO.File]::ReadAllLines((Join-Path $out 'index.txt'))){
  $p=$l -split ' \| '
  if($p.Count -gt 5 -and $p[0] -ne 'id'){
    $id=$p[0]
    $m=$p[4] -replace ',',''
    $t=$tal[$id]
    if($t){ "$($p[2]) | $m | G$($t.G) H$($t.H) C$($t.C) | $($t.supp) | $($t.flags) | $id" | Out-File $rank -Append -Encoding utf8 }
  }
}
"DONE"