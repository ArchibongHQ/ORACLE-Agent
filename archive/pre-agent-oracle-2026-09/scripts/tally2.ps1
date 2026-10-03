$ErrorActionPreference='Stop'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$sdir=Join-Path $out 'sum'
$idx=Join-Path $out 'tally2.txt'
"id | KO | mkts | G | H | C | Gdetail | Supp | Hdetail | Cdetail | C3dbg | flags" | Out-File $idx -Encoding utf8
function Get-Rate($row,$label){
  if($row -match ([regex]::Escape($label))+'\s+([\d.]+)'){ [double]$Matches[1] } else { $null }
}
function Parse-Sc($sc){
  $out=@()
  foreach($half in ($sc -split ' / ')){
    $m=[regex]::Match($half,'([\d.]+)\s+matches:\s*scored ([\d.]+), conceded ([\d.]+), BTTS ([\d.]+), failed-to-score ([\d.]+), 1H scoring ([\d.]+), 1H goals ([\d.]+), clean-sheet ([\d.]+)')
    if(-not $m.Success){$out+=$null;continue}
    $n=[double]$m.Groups[1].Value
    $vals=@{}
    $names=@('scored','conceded','btts','fts','h1sc','h1g','cs')
    for($i=2;$i -le 8;$i++){ $vals[$names[$i-2]]=[double]$m.Groups[$i].Value }
    $isCount = ($vals['scored'] -eq [math]::Floor($vals['scored'])) -and ($vals['conceded'] -eq [math]::Floor($vals['conceded']))
    if($isCount -and $n -gt 0 -and $vals['scored'] -gt $n){
      foreach($k in $names){$vals[$k]=$vals[$k]/$n}
    }
    $out+=$vals
  }
  return $out
}
foreach($f in (Get-ChildItem $sdir -Filter '*.txt')){
  $id=[System.IO.Path]::GetFileNameWithoutExtension($f.Name)
  $s=[System.IO.File]::ReadAllLines($f.FullName)
  $map=@{}
  foreach($l in $s){ $i=$l.IndexOf('|'); if($i -gt 0){ $k=$l.Substring(0,$i).TrimEnd(':'); $v=$l.Substring($i+1).Trim(); if(-not $map.ContainsKey($k)){$map[$k]=$v} } }
  $ko=$map['KO']; $mkts=($map['MARKETS'] -replace ',','')
  $flags=@(); $gd=@(); $G=0
  $sg=$map['Season goals scored/conceded']
  $scv=Parse-Sc $map['Scoring/conceding']
  $scH=$null; $scA=$null
  if($scv -and $scv.Count -ge 2){$scH=$scv[0];$scA=$scv[1]}
  if($sg -and $sg -notmatch '^—'){
    $parts=$sg -split '/'
    if($parts.Count -ge 4 -and $parts[0..3] -notcontains '—'){
      $ok=$true; foreach($p in $parts[0..3]){ if($p.Trim() -notmatch '^[\d.]+$'){$ok=$false} }
      if($ok){
        $mu=([double]$parts[0]+[double]$parts[1]+[double]$parts[2]+[double]$parts[3])/2
        if($mu -ge 2.6){$G++;$gd+="G1=season($mu)"}else{$gd+="G1=season($mu)NO"}
      } else {$gd+="G1=MF";$flags+='G1-NA'}
    } else {$gd+="G1=NA";$flags+='G1-NA'}
  } else {
    $st=$map['Standings']
    $sm=[regex]::Matches($st,'W/D/L (\d+)/(\d+)/(\d+), GF/GA (\d+)/(\d+)')
    if($sm.Count -ge 2){
      $mus=@()
      foreach($m in $sm){ $p=[int]$m.Groups[1].Value+[int]$m.Groups[2].Value+[int]$m.Groups[3].Value; if($p -gt 0){$mus+=(([int]$m.Groups[4].Value+[int]$m.Groups[5].Value)/$p)} }
      if($mus.Count -ge 2){ $mu=($mus[0]+$mus[1])/2; if($mu -ge 2.6){$G++;$gd+="G1=table($mu)"}else{$gd+="G1=table($mu)NO"} }
      else {$gd+="G1=NA";$flags+='G1-NA'}
    } else {$gd+="G1=NA";$flags+='G1-NA'}
  }
  $rg=$map['Recent goals']
  $rgh=[regex]::Match($rg,"'home':\s*\{[^}]*'scored_avg':\s*([\d.]+)[^}]*'conceded_avg':\s*([\d.]+)[^}]*'n':\s*(\d+)")
  $rga=[regex]::Match($rg,"'away':\s*\{[^}]*'scored_avg':\s*([\d.]+)[^}]*'conceded_avg':\s*([\d.]+)")
  $g2h=$null;$g2a=$null;$g2n=0
  if($rgh.Success){$g2h=[double]$rgh.Groups[1].Value;$g2n=[int]$rgh.Groups[3].Value}
  if($rga.Success){$g2a=[double]$rga.Groups[1].Value}
  if($g2h -ne $null -and $g2a -ne $null){
    $g2v=$g2h+$g2a
    if($g2n -le 1){$flags+='G2-n1';$gd+="G2=n1(0)"}
    elseif($g2v -ge 2.6){$G++;$gd+="G2=recent($g2v)"}else{$gd+="G2=recent($g2v)NO"}
  } else {$gd+="G2=NA";$flags+='G2-NA'}
  $ou=$map['O/U hit-rate']
  $halves=@(); if($ou){$halves=$ou -split ' / '}
  $ouH=$halves[0]; $ouA=if($halves.Count -gt 1){$halves[1]}else{''}
  $h25=Get-Rate $ouH 'O2.5'; $a25=Get-Rate $ouA 'O2.5'
  $h15=Get-Rate $ouH 'O1.5'; $a15=Get-Rate $ouA 'O1.5'
  $h35=Get-Rate $ouH 'O3.5'; $a35=Get-Rate $ouA 'O3.5'
  $hht=Get-Rate $ouH 'HT O0.5'; $aht=Get-Rate $ouA 'HT O0.5'
  if($h25 -ne $null -and $a25 -ne $null){
    if($h25 -ge 0.55 -and $a25 -ge 0.55){$G++;$gd+="G3(h$h25/a$a25)"}elseif($h25 -ge 0.50 -and $a25 -ge 0.50){$G+=0.5;$gd+="G3(h$h25/a$a25)HALF"}else{$gd+="G3(h$h25/a$a25)NO"}
  } else {$gd+="G3=NA";$flags+='G3-NA'}
  if($h15 -ne $null -and $a15 -ne $null){
    if($h15 -ge 0.75 -and $a15 -ge 0.75){$G++;$gd+="G4(h$h15/a$a15)"}
    elseif($h15 -ge 0.70 -and $a15 -ge 0.70){$G+=0.5;$gd+="G4(h$h15/a$a15)HALF"}
    else{$gd+="G4(h$h15/a$a15)NO"}
  } else {$gd+="G4=NA";$flags+='G4-NA'}
  if($scH -and $scA){
    if($scH['btts'] -ge 0.60 -and $scA['btts'] -ge 0.60){$G++;$gd+="G5(btts $($scH['btts'])/$($scA['btts']))"}else{$gd+="G5($($scH['btts'])/$($scA['btts']))NO"}
  } else {$gd+="G5=NA";$flags+='G5-NA'}
  $xg=$map['xG']
  $xgs=[regex]::Matches($xg,'xGF ([\d.]+), xGA ([\d.]+)')
  $g6val=$null
  if($xgs.Count -ge 2){
    $mu=0.0; foreach($m in $xgs){$mu+=([double]$m.Groups[1].Value+[double]$m.Groups[2].Value)}
    $mu=$mu/(2*$xgs.Count)
    if($mu -ge 2.8){$G++;$gd+="G6=xG($mu)";$g6val=$mu}else{$gd+="G6=xG($mu)NO"}
  }
  if($g6val -eq $null -and $g2h -ne $null -and $g2a -ne $null){
    $rgh2=[regex]::Match($rg,"'home':\s*\{[^}]*'scored_avg':\s*([\d.]+)[^}]*'conceded_avg':\s*([\d.]+)")
    $rga2=[regex]::Match($rg,"'away':\s*\{[^}]*'scored_avg':\s*([\d.]+)[^}]*'conceded_avg':\s*([\d.]+)")
    if($rgh2.Success -and $rga2.Success){
      $mu=([double]$rgh2.Groups[1].Value+[double]$rgh2.Groups[2].Value+[double]$rga2.Groups[1].Value+[double]$rga2.Groups[2].Value)/2
      if($mu -ge 2.8){$G++;$gd+="G6=recent($mu)"}
    }
  }
  $H=0;$hd=@()
  if($hht -ne $null -and $aht -ne $null){ if($hht -ge 0.75 -and $aht -ge 0.75){$H++;$hd+="H1($hht/$aht)"}else{$hd+="H1($hht/$aht)NO"} } else {$hd+="H1-INEL"}
  if($scH -and $scA){
    if($scH['h1g'] -ge 0.75 -and $scA['h1g'] -ge 0.75){$H++;$hd+="H2($($scH['h1g'])/$($scA['h1g']))"}else{$hd+="H2($($scH['h1g'])/$($scA['h1g']))NO"}
    if($scH['h1sc'] -ge 0.5 -and $scA['h1sc'] -ge 0.5){$H++;$hd+="H3($($scH['h1sc'])/$($scA['h1sc']))"}else{$hd+="H3($($scH['h1sc'])/$($scA['h1sc']))NO"}
  }
  $C=0;$cd=@()
  $rc=$map['Recent corners']
  $rch=[regex]::Match($rc,"'home':\s*([\d.]+)"); $rca=[regex]::Match($rc,"'away':\s*([\d.]+)")
  if($rch.Success -and $rca.Success){
    $ch=[double]$rch.Groups[1].Value; $ca=[double]$rca.Groups[1].Value
    if($ch -ge 4.5 -and $ca -ge 4.5){$C++;$cd+="C1($ch/$ca)"}else{$cd+="C1($ch/$ca)NO"}
  } else {$cd+="C1-NA"}
  $pv=$map['Possession value']
  $pvh=[regex]::Match($pv,"'home':\s*\{[^}]*'corners_avg':\s*([\d.]+)"); $pva=[regex]::Match($pv,"'away':\s*\{[^}]*'corners_avg':\s*([\d.]+)")
  if($pvh.Success -and $pva.Success){
    $ch=[double]$pvh.Groups[1].Value; $ca=[double]$pva.Groups[1].Value
    if($ch -ge 4.5 -and $ca -ge 4.5){$C++;$cd+="C2($ch/$ca)"}else{$cd+="C2($ch/$ca)NO"}
  } else {$cd+="C2-NA"}
  $tot=0.0
  foreach($m in [regex]::Matches($pv,"'shots_(?:on|off)_target_avg':\s*([\d.]+)")){$tot+=[double]$m.Groups[1].Value}
  foreach($m in [regex]::Matches($pv,"'shots_blocked_avg':\s*([\d.]+)")){$tot+=[double]$m.Groups[1].Value}
  $dbg="tot=$tot"
  $h2h=$map['H2H']
  if($tot -ge 15){$C++;$cd+="C3(shots$([math]::Round($tot,1)))"} elseif($h2h -match 'corner'){$C++;$cd+="C3(h2h)"} else {$cd+="C3($tot)NO"}
  $supp=@(); $nSupp=0
  if($h25 -ne $null -and $a25 -ne $null -and $h25 -le 0.45 -and $a25 -le 0.45){$nSupp++;$supp+='bothO25<=0.45'}
  if($h35 -ne $null -and $a35 -ne $null -and $h35 -le 0.35 -and $a35 -le 0.35){$nSupp++;$supp+='bothO35<=0.35'}
  if($scH -and $scA -and (($scH['fts']+$scA['fts']) -ge 1.0)){$nSupp++;$supp+="FTS$([math]::Round($scH['fts']+$scA['fts'],2))"}
  if($scH -and $scA -and $scH['h1g'] -le 0.3 -and $scA['h1g'] -le 0.3){$nSupp++;$supp+='1H<=0.3'}
  "$id | $ko | $mkts | $G | $H | $C | $($gd -join ' ') | ${nSupp}:$(($supp -join ',')) | $($hd -join ' ') | $($cd -join ' ') | $dbg | $(($flags -join ','))" | Out-File $idx -Append -Encoding utf8
}
"DONE"