$ErrorActionPreference='Stop'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$of=Join-Path $out 'prices_sel2.txt'
$lines=@()
foreach($x in @(
@('fxr-fk-krasnodar-v-fk-akron-tolyatti','^Over/Under \[Main\] \(total=(2\.5|3\.5)\)|^GG/NG \[Main\]'),
@('fxr-fk-spartak-moscow-v-fk-rostov','^Over/Under \[Main\] \(total=(2\.5|3\.5)\)|^GG/NG \[Main\]'),
@('fxr-us-avellino-v-palermo-fc','^Over/Under \[Main\] \(total=(2\.5|3\.5)\)|^1st Half - Over/Under \[Half\] \(total=0\.5\)|^GG/NG \[Main\]'),
@('fxr-randers-fc-v-odense-boldklub','^Over/Under \[Main\] \(total=(2\.5|3\.5)\)|^Asian Handicap (-1|-1\.5) \[Main\]'),
@('fxr-ca-independiente-avellaneda-v-ca-san-lorenzo-de-almagro','^Over/Under \[Main\] \(total=(2\.5|3\.5)\)|^Asian Handicap (-1|-1\.5) \[Main\]|^1st Half - Over/Under \[Half\] \(total=0\.5\)'),
@('fxr-deportivo-pereira-fc-sa-v-ca-bucaramanga','^Over/Under \[Main\] \(total=(2\.5|3\.5)\)|^Asian Handicap (-1|-1\.5) \[Main\]'),
@('fxr-ec-juventude-rs-v-athletic-club-sjdr-mg','^Over/Under \[Main\] \(total=(2\.5|3\.5)\)|^Asian Handicap (-1|-1\.5) \[Main\]'),
@('fxr-viktoria-plzen-v-sk-sigma-olomouc','^Over/Under \[Main\] \(total=2\.5\)'),
@('fxr-fc-zurich-v-fc-vaduz','^Over/Under \[Main\] \(total=2\.5\)'),
@('fxr-psv-eindhoven-v-sparta-rotterdam','^Over/Under \[Main\] \(total=2\.5\)'),
@('fxr-mantova-1911-v-sampdoria-genoa','^Over/Under \[Main\] \(total=2\.5\)'),
@('fxr-nk-istra-1961-v-nk-rudes-zagreb','^Over/Under \[Main\] \(total=2\.5\)'),
@('fxr-pec-zwolle-v-feyenoord','^Over/Under \[Main\] \(total=2\.5\)'),
@('fxr-hammarby-if-v-if-brommapojkarna','^Over/Under \[Main\] \(total=2\.5\)'),
@('fxr-hnk-hajduk-split-v-nk-slaven-belupo','^Over/Under \[Main\] \(total=2\.5\)')
)){
  $id=$x[0]; $pat=$x[1]
  $pf=Join-Path $out ("scans\prices_{0}.txt" -f $id)
  $lines+="==== $id ===="
  if(Test-Path $pf){ $lines+=(Select-String -Path $pf -Pattern $pat).Line }
  else{$lines+='NO FILE'}
}
[System.IO.File]::WriteAllLines($of,$lines,[System.Text.UTF8Encoding]::new($false))
"done"