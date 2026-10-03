$ErrorActionPreference='Stop'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$pdir=Join-Path $out 'scans'
$of=Join-Path $out 'prices_sel.txt'
$ids=@('fxr-hnk-hajduk-split-v-nk-slaven-belupo','fxr-man-utd-v-man-city','fxr-nk-istra-1961-v-nk-rudes-zagreb',
'fxr-pec-zwolle-v-feyenoord','fxr-psv-eindhoven-v-sparta-rotterdam','fxr-viktoria-plzen-v-sk-sigma-olomouc',
'fxr-fc-zurich-v-fc-vaduz','fxr-mantova-1911-v-sampdoria-genoa','fxr-viking-fk-v-kristiansund-bk',
'fxr-kfum-oslo-v-aalesunds-fk','fxr-rb-leipzig-v-hamburger-sv','fxr-chicago-fire-v-new-england-revolution',
'fxr-real-sociedad-v-atletico-madrid','fxr-sc-heerenveen-v-sc-telstar','fxr-fk-krasnodar-v-fk-akron-tolyatti',
'fxr-fk-spartak-moscow-v-fk-rostov','fxr-us-avellino-v-palermo-fc','fxr-sv-zulte-waregem-v-royal-charleroi-sc',
'fxr-le-mans-fc-v-lens','fxr-levante-v-barcelona','fxr-sv-07-elversberg-v-bayern-munich','fxr-amed-sportif-faaliyetler-v-istanbul-bb',
'fxr-vancouver-whitecaps-fc-v-austin-fc','fxr-sassuolo-v-juventus','fxr-ac-goianiense-go-v-criciuma-ec-sc',
'fxr-celta-v-malaga-cf','fxr-valladolid-v-real-oviedo','fxr-napoli-v-bologna','fxr-mallorca-v-ce-sabadell-fc',
'fxr-tenerife-cd-v-leganes','fxr-fortaleza-ec-ce-v-ceara-sc-ce','fxr-galatasaray-istanbul-v-kocaelispor',
'fxr-fc-famalicao-v-sporting','fxr-benfica-v-gil-vicente-barcelos','fxr-cr-flamengo-rj-v-sc-corinthians-sp',
'fxr-rivers-united-fc-v-fc-san-pedro','fxr-pyramids-fc-v-gor-mahia-fc','fxr-nordsjaelland-v-agf-aarhus',
'fxr-fredrikstad-fk-v-sarpsborg-08','fxr-randers-fc-v-odense-boldklub','fxr-mirassol-fc-sp-v-ec-vitoria-ba',
'fxr-gremio-novorizontino-sp-v-cuiaba-ec-mt','fxr-getafe-v-rc-deportivo-de-a-coruna','fxr-lecce-v-monza','fxr-coventry-city-v-brighton','fxr-ik-start-v-sk-brann')
$lines=@()
foreach($id in ($ids | Select-Object -Unique)){
  $pf=Join-Path $pdir ("prices_{0}.txt" -f $id)
  if(-not (Test-Path $pf)){$lines+="==== $id ===="; $lines+="NO PRICE FILE"; continue}
  $all=[System.IO.File]::ReadAllLines($pf)
  $lines+="==== $id ===="
  foreach($l in $all){
    if($l -match '(?i)^Over/Under \[Main\] \(total=(1\.5|2|2\.5|3|3\.5|4)\)'){$lines+=$l}
    elseif($l -match '(?i)^GG/NG \[Main\]'){$lines+=$l}
    elseif($l -match '(?i)^Draw No Bet \[Main\]'){$lines+=$l}
    elseif($l -match '(?i)^Double Chance \[Main\]'){$lines+=$l}
    elseif($l -match '(?i)^Asian Handicap (0|-0\.5|-1|-1\.5|-2|0\.5|1|1\.5|2|2\.5|3) \[Main\]'){$lines+=$l}
    elseif($l -match '(?i)^Corners - Over/Under \[Corners\] \(total=(7\.5|8\.5|9\.5|10\.5|11\.5|12\.5|13\.5)\)'){$lines+=$l}
    elseif($l -match '(?i)^1st Half - Over/Under \[Half\] \(total=(0\.5|1\.5)\)'){$lines+=$l}
    elseif($l -match '(?i)(Home|Away) Team to Win Either Half'){$lines+=$l}
    elseif($l -match '(?i)Over/Under \[Goals\] \(total=(1\.5|2\.5)\)' -and $l -notmatch '(?i)^(1st|2nd)'){$lines+=$l}
    elseif($l -match '(?i)^Excluded Number of Goals'){$lines+=$l}
    elseif($l -match '(?i)^Both Halves Under 1\.5|^Both Halves Over 1\.5'){$lines+=$l}
  }
}
[System.IO.File]::WriteAllLines($of,$lines,[System.Text.UTF8Encoding]::new($false))
"done $($lines.Count)"