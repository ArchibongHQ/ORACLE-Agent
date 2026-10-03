$ErrorActionPreference='Stop'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$sdir=Join-Path $out 'sum'
$of=Join-Path $out 'boarddata.txt'
$f=@()
$keep=@('Form (last 5)','Standings','Season goals scored/conceded','Scoring/conceding','O/U hit-rate','Recent goals','H2H','Recent corners','Possession value','Commentary')
foreach($id in @(
'fxr-fk-teplice-v-slavia-prague','fxr-genk-v-gent','fxr-hamkam-v-molde','fxr-hammarby-if-v-if-brommapojkarna',
'fxr-hnk-hajduk-split-v-nk-slaven-belupo','fxr-man-utd-v-man-city','fxr-nk-istra-1961-v-nk-rudes-zagreb',
'fxr-pec-zwolle-v-feyenoord','fxr-psv-eindhoven-v-sparta-rotterdam','fxr-viktoria-plzen-v-sk-sigma-olomouc',
'fxr-fc-zurich-v-fc-vaduz','fxr-mantova-1911-v-sampdoria-genoa','fxr-viking-fk-v-kristiansund-bk',
'fxr-kfum-oslo-v-aalesunds-fk','fxr-rb-leipzig-v-hamburger-sv','fxr-fc-luzern-v-basel','fxr-chicago-fire-v-new-england-revolution',
'fxr-real-sociedad-v-atletico-madrid','fxr-sc-heerenveen-v-sc-telstar','fxr-fk-krasnodar-v-fk-akron-tolyatti',
'fxr-fk-spartak-moscow-v-fk-rostov','fxr-us-avellino-v-palermo-fc','fxr-sv-zulte-waregem-v-royal-charleroi-sc',
'fxr-le-mans-fc-v-lens','fxr-levante-v-barcelona','fxr-amed-sportif-faaliyetler-v-istanbul-bb','fxr-sv-07-elversberg-v-bayern-munich',
'fxr-vancouver-whitecaps-fc-v-austin-fc','fxr-raal-la-louviere-v-kv-kortrijk','fxr-galatasaray-istanbul-v-kocaelispor',
'fxr-lille-v-troyes','fxr-coventry-city-v-brighton','fxr-ik-start-v-sk-brann','fxr-celta-v-malaga-cf',
'fxr-valladolid-v-real-oviedo','fxr-napoli-v-bologna','fxr-mallorca-v-ce-sabadell-fc','fxr-tenerife-cd-v-leganes',
'fxr-fortaleza-ec-ce-v-ceara-sc-ce','fxr-sassuolo-v-juventus','fxr-niger-tornadoes-fc-v-plateau-united',
'fxr-rivers-united-fc-v-fc-san-pedro','fxr-pyramids-fc-v-gor-mahia-fc','fxr-ac-goianiense-go-v-criciuma-ec-sc',
'fxr-randers-fc-v-odense-boldklub','fxr-fredrikstad-fk-v-sarpsborg-08','fxr-nordsjaelland-v-agf-aarhus','fxr-fc-famalicao-v-sporting',
'fxr-benfica-v-gil-vicente-barcelos','fxr-cr-flamengo-rj-v-sc-corinthians-sp','fxr-gremio-novorizontino-sp-v-cuiaba-ec-mt',
'fxr-mirassol-fc-sp-v-ec-vitoria-ba','fxr-getafe-v-rc-deportivo-de-a-coruna','fxr-lecce-v-monza','fxr-genclerbirligi-sk-v-kasimpasa-istanbul'
)){
  $sf=Join-Path $sdir ($id+'.txt')
  if(-not (Test-Path $sf)){continue}
  $f += "==== $id ===="
  foreach($l in [System.IO.File]::ReadAllLines($sf)){
    $i=$l.IndexOf('|')
    if($i -gt 0){
      $k=$l.Substring(0,$i).TrimEnd(':')
      if($keep -contains $k){ $f += ($l.Substring(0,$i) + '||' + $l.Substring($i+1).Trim()) }
    }
  }
}
[System.IO.File]::WriteAllLines($of,$f,[System.Text.UTF8Encoding]::new($false))
"dump done $($f.Count)"