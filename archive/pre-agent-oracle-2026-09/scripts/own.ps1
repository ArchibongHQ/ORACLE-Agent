$ErrorActionPreference='Stop'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$of=Join-Path $out 'owner_prices.txt'
$lines=@()
foreach($x in @(
@('fxr-pec-zwolle-v-feyenoord','Feyenoord Over/Under \[Goals\]'),
@('fxr-mantova-1911-v-sampdoria-genoa','^Over/Under \[Main\] \(total=2\)'),
@('fxr-us-avellino-v-palermo-fc','^Over/Under \[Main\] \(total=2\)'),
@('fxr-gremio-novorizontino-sp-v-cuiaba-ec-mt','Home Team to Win Either Half'),
@('fxr-hamkam-v-molde','Away Team to Win Either Half'),
@('fxr-nordsjaelland-v-agf-aarhus','Home Team to Win Either Half'),
@('fxr-hnk-hajduk-split-v-nk-slaven-belupo','Corners - Over/Under \[Corners\] \(total=(9\.5|10\.5)\)')
)){
  $id=$x[0]; $pat=$x[1]
  $pf=Join-Path $out ("scans\prices_{0}.txt" -f $id)
  $lines+="==== $id ===="
  if(Test-Path $pf){ $lines+=(Select-String -Path $pf -Pattern $pat).Line } else {$lines+='NO FILE'}
}
$lines+='==== SLATE-ABSENCE GREP ===='
$idx=Join-Path $out 'index.txt'
foreach($name in @('sturm','lask','zira','qarabag','pacific','cavalry','kalamata','volos','panathinaikos','panaitolikos','reykjavik','akranes','stjarnan','ibv','petah','beer','legia','widzew','fk-bor','borac','frankfurt','hoffenheim','freiburg','mainz','inter-toronto','langley')){
  $hit=(Select-String -Path $idx -Pattern $name -SimpleMatch)
  if($hit){$lines+=("$name => FOUND: "+$hit.Line)}else{$lines+=("$name => NOT FOUND on slate")}
}
[System.IO.File]::WriteAllLines($of,$lines,[System.Text.UTF8Encoding]::new($false))
"done"