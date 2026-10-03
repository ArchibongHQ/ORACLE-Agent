$ErrorActionPreference='Stop'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$sdir=Join-Path $out 'sum'
$idx=Join-Path $out 'tally.txt'
"id | KO | tier | mkts | G | H | C | Gdetail | Supp | Hdetail | Cdetail | flags" | Out-File $idx -Encoding utf8
function Get-Rate($row,$label){
  if($row -match ([regex]::Escape($label))+'\s+([\d.]+)'){ [double]$Matches[1] } else { $null }
}
$files=Get-ChildItem $sdir -Filter *.txt
foreach($f in $files){
  $id=[System.IO.Path]::GetFileNameWithoutExtension($f.Name)
  $s=[System.IO.File]::ReadAllLines($f.FullName)
  $map=@{}
  foreach($l in $s){ $i=$l.IndexOf('|'); if($i -gt 0){ $k=$l.Substring(0,$i).TrimEnd(':'); $v=$l.Substring($i+1).Trim(); if(-not $map.ContainsKey($k)){$map[$k]=$v} } }
  $tier=$map['TIER']; $ko=$map['KO']; $mkts=($map['MARKETS'] -replace ',','')
  $flags=@()
  $gd=@(); $G=0
  # ---- G1 season / table fallback ----
  $sg=$map['Season goals scored/conceded']
  $sgparts=@()
  if($sg -and $sg -notmatch '^\s*—'){
    $parts=$sg -split '/'
    if($parts.Count -ge 4 -and $parts[0..3] -notcontains '—' -and $parts[0..3] -notcontains ''){
      $ok=$true
      foreach($p in $parts[0..3]){ if($p.Trim() -notmatch '^[\d.]+$'){$ok=$false} }
      if($ok){
        $mu=([double]$parts[0]+[double]$parts[1]+[double]$parts[2]+[double]$parts[3])/2
        if($mu -ge 2.6){$G++;$gd+="G1=season($mu)"}else{$gd+="G1=season($mu)NO"}
      } else {$gd+="G1=malformed";$flags+='G1-MF'}
    } else {$gd+="G1=emdash";$flags+='G1-NA'}
  } else {
    $st=$map['Standings']
    $sm=[regex]::Matches($st,'W/D/L (\d+)/(\d+)/(\d+), GF/GA (\d+)/(\d+)')
    if($sm.Count -ge 2){
      $mus=@()
      foreach($m in $sm){ $p=[int]$m.Groups[1].Value+[int]$m.Groups[2].Value+[int]$m.Groups[3].Value; if($p -gt 0){$mus+=(([int]$m.Groups[4].Value+[int]$m.Groups[5].Value)/$p)} }
      if($mus.Count -ge 2){ $mu=($mus[0]+$mus[1])/2; if($mu -ge 2.6){$G++;$gd+="G1=table($mu)"}else{$gd+="G1=table($mu)NO"} }
      else {$gd+="G1=NA"; $flags+='G1-NA'}
    } else { $gd+="G1=NA"; $flags+='G1-NA' }
  }
  # ---- G2 recent scored ----
  $rg=$map['Recent goals']
  $rgh=[regex]::Match($rg,"'home':\s*\{[^}]*'scored_avg':\s*([\d.]+)[^}]*'conceded_avg':\s*([\d.]+)[^}]*'n':\s*(\d+)")
  $rga=[regex]::Match($rg,"'away':\s*\{[^}]*'scored_avg':\s*([\d.]+)[^}]*'conceded_avg':\s*([\d.]+)[^}]*'n':\s*(\d+)")
  $g2h=$null;$g2a=$null;$g2n=0
  if($rgh.Success){$g2h=[double]$rgh.Groups[1].Value;$g2n=[int]$rgh.Groups[3].Value}
  if($rga.Success){$g2a=[double]$rga.Groups[1].Value}
  if($g2h -ne $null -and $g2a -ne $null){
    $g2v=$g2h+$g2a
    if($g2n -le 1){ $flags+='G2-n1'; $gd+="G2=n1(0)" }
    elseif($g2v -ge 2.6){$G++;$gd+="G2=recent($g2v)"}else{$gd+="G2=recent($g2v)NO"}
  } else { $gd+="G2=NA"; $flags+='G2-NA' }
  # ---- O/U rates ----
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
  # ---- G5 BTTS ----
  $sc=$map['Scoring/conceding']
  $scm=[regex]::Matches($sc,'(\d+)\s+matches:\s*scored (\d+), conceded (\d+), BTTS (\d+), failed-to-score (\d+), 1H scoring (\d+), 1H goals (\d+), clean-sheet (\d+)')
  if($scm.Count -ge 2){
    $bH=[int]$scm[0].Groups[1].Value; $btH=[int]$scm[0].Groups[4].Value
    $bA=[int]$scm[1].Groups[1].Value; $btA=[int]$scm[1].Groups[4].Value
    if($bH -gt 0 -and $bA -gt 0){
      $rH=$btH/$bH; $rA=$btA/$bA
      if($rH -ge 0.60 -and $rA -ge 0.60){$G++;$gd+="G5(btts $rH/$rA)"}else{$gd+="G5($rH/$rA)NO"}
    } else {$gd+="G5=NA";$flags+='G5-NA'}
  } else {$gd+="G5=NA";$flags+='G5-NA'}
  # ---- G6 xG ----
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
  # ---- HT ----
  $H=0;$hd=@()
  if($hht -ne $null -and $aht -ne $null){ if($hht -ge 0.75 -and $aht -ge 0.75){$H++;$hd+="H1($hht/$aht)"}else{$hd+="H1($hht/$aht)NO"} } else {$hd+="H1-INEL"}
  if($scm.Count -ge 2){
    $m1=[int]$scm[0].Groups[1].Value; $hg1=[int]$scm[0].Groups[7].Value
    $m2=[int]$scm[1].Groups[1].Value; $hg2=[int]$scm[1].Groups[7].Value
    if($m1 -gt 0 -and $m2 -gt 0){
      $r1=$hg1/$m1; $r2=$hg2/$m2
      if($r1 -ge 0.75 -and $r2 -ge 0.75){$H++;$hd+="H2($r1/$r2)"}else{$hd+="H2($r1/$r2)NO"}
    } else {$hd+="H2-NA"}
    if($m1 -gt 0 -and $m2 -gt 0){
      $r1=[int]$scm[0].Groups[6].Value/$m1; $r2=[int]$scm[1].Groups[6].Value/$m2
      if($r1 -ge 0.5 -and $r2 -ge 0.5){$H++;$hd+="H3($r1/$r2)"}else{$hd+="H3($r1/$r2)NO"}
    } else {$hd+="H3-NA"}
  }
  # ---- Corners ----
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
  $vol=$pv -replace "'home':","" -replace "'away':",""
  $tot=0.0
  foreach($m in [regex]::Matches($vol,'(?:shots_on_target_avg|shots_off_target_avg|shots_blocked_avg).{0,4}([\d.]+)')){$tot+=[double]$m.Groups[1].Value}
  $h2h=$map['H2H']
  $hasH2Hcorners = $h2h -match 'corner'
  if($tot -ge 15 -or $hasH2Hcorners){$C++; if($tot -ge 15){$cd+="C3(shots$tot)"}else{$cd+="C3(h2h-corners)"} } else {$cd+="C3(shots$tot)NO"}
  # ---- Suppression ----
  $supp=@(); $nSupp=0
  if($h25 -ne $null -and $a25 -ne $null -and $h25 -le 0.45 -and $a25 -le 0.45){$nSupp++;$supp+='bothO25<=0.45'}
  if($h35 -ne $null -and $a35 -ne $null -and $h35 -le 0.35 -and $a35 -le 0.35){$nSupp++;$supp+='bothO35<=0.35'}
  if($scm.Count -ge 2){
    $m1=[int]$scm[0].Groups[1].Value;$fts1=[int]$scm[0].Groups[5].Value
    $m2=[int]$scm[1].Groups[1].Value;$fts2=[int]$scm[1].Groups[5].Value
    if($m1 -gt 0 -and $m2 -gt 0){
      $cf=($fts1/$m1)+($fts2/$m2)
      if($cf -ge 1.0){$nSupp++;$supp+="FTS$([math]::Round($cf,2))"}
    }
  }
  # ---- output ----
  "$id | $ko | $tier | $mkts | $G | $H | $C | $($gd -join ' ') | ${nSupp}:$(($supp -join ',')) | $($hd -join ' ') | $($cd -join ' ') | $(($flags -join ','))" | Out-File $idx -Append -Encoding utf8
}
"DONE"