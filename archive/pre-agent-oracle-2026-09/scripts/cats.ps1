$ErrorActionPreference='Stop'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
$pdir=Join-Path $out 'scans'
$cdir=Join-Path $out 'cats'
New-Item -ItemType Directory -Force -Path $cdir | Out-Null
$ids=@(
'fxr-brest-v-psg','fxr-fk-teplice-v-slavia-prague','fxr-genk-v-gent','fxr-hamkam-v-molde',
'fxr-hammarby-if-v-if-brommapojkarna','fxr-hnk-hajduk-split-v-nk-slaven-belupo','fxr-man-utd-v-man-city',
'fxr-nk-istra-1961-v-nk-rudes-zagreb','fxr-pec-zwolle-v-feyenoord','fxr-psv-eindhoven-v-sparta-rotterdam',
'fxr-viktoria-plzen-v-sk-sigma-olomouc','fxr-fc-zurich-v-fc-vaduz','fxr-mantova-1911-v-sampdoria-genoa',
'fxr-viking-fk-v-kristiansund-bk','fxr-kfum-oslo-v-aalesunds-fk','fxr-rb-leipzig-v-hamburger-sv',
'fxr-fc-luzern-v-basel','fxr-chicago-fire-v-new-england-revolution','fxr-real-sociedad-v-atletico-madrid',
'fxr-sc-heerenveen-v-sc-telstar','fxr-fk-krasnodar-v-fk-akron-tolyatti','fxr-fk-spartak-moscow-v-fk-rostov',
'fxr-us-avellino-v-palermo-fc','fxr-sv-zulte-waregem-v-royal-charleroi-sc','fxr-le-mans-fc-v-lens',
'fxr-levante-v-barcelona','fxr-amed-sportif-faaliyetler-v-istanbul-bb','fxr-sv-07-elversberg-v-bayern-munich',
'fxr-vancouver-whitecaps-fc-v-austin-fc','fxr-raal-la-louviere-v-kv-kortrijk','fxr-galatasaray-istanbul-v-kocaelispor',
'fxr-lille-v-troyes','fxr-lyngby-bk-v-sonderjyske','fxr-coventry-city-v-brighton','fxr-club-brugge-v-royal-antwerp-fc',
'fxr-heidenheim-v-holstein-kiel','fxr-karlsruher-sc-v-energie-cottbus','fxr-vfl-1899-osnabruck-v-hertha',
'fxr-rfk-akhmat-grozny-v-fc-dynamo-makhachkala','fxr-sassuolo-v-juventus','fxr-benfica-v-gil-vicente-barcelos',
'fxr-fc-famalicao-v-sporting','fxr-cr-flamengo-rj-v-sc-corinthians-sp','fxr-napoli-v-bologna','fxr-nordsjaelland-v-agf-aarhus',
'fxr-valladolid-v-real-oviedo','fxr-celta-v-malaga-cf','fxr-mallorca-v-ce-sabadell-fc','fxr-tenerife-cd-v-leganes',
'fxr-fortaleza-ec-ce-v-ceara-sc-ce','fxr-ac-goianiense-go-v-criciuma-ec-sc','fxr-ec-juventude-rs-v-athletic-club-sjdr-mg',
'fxr-niger-tornadoes-fc-v-plateau-united','fxr-fredrikstad-fk-v-sarpsborg-08','fxr-fc-arouca-v-santa-clara-azores',
'fxr-rivers-united-fc-v-fc-san-pedro','fxr-pyramids-fc-v-gor-mahia-fc','fxr-atletico-nacional-v-aguilas-doradas-rionegro',
'fxr-getafe-v-rc-deportivo-de-a-coruna','fxr-mirassol-fc-sp-v-ec-vitoria-ba','fxr-gremio-novorizontino-sp-v-cuiaba-ec-mt',
'fxr-lausanne-sport-v-servette-geneva','fxr-malmo-v-orgryte-is','fxr-if-elfsborg-v-kalmar-ff','fxr-silkeborg-if-v-viborg-ff',
'fxr-randers-fc-v-odense-boldklub','fxr-genclerbirligi-sk-v-kasimpasa-istanbul','fxr-lecce-v-monza','fxr-fc-zlin-v-fc-hradec-kralove',
'fxr-fsc-bukovyna-chernivtsi-v-fc-zorya-luhansk','fxr-fc-polissya-zhytomyr-v-fc-livyi-bereh-kyiv','fxr-hnk-hajduk-split-v-nk-slaven-belupo',
'fxr-sporting-gijon-v-club-deportivo-eldense','fxr-deportivo-pereira-fc-sa-v-ca-bucaramanga','fxr-argentinos-juniors-v-gimnasia-y-esgrima-la-plata',
'fxr-ca-sarmiento-junin-v-ca-belgrano-de-cordoba','fxr-ca-tigre-v-ca-rosario-central','fxr-caracas-fc-v-monagas-sc',
'fxr-cd-once-caldas-v-deportivo-cali','fxr-deportivo-rayo-zuliano-v-portuguesa-fc','fxr-zamora-fc-v-trujillanos-fc',
'fxr-club-s-hammam-lif-v-esperance-sportive-de-tunis','fxr-simba-sc-v-mighty-wanderers-fc','fxr-stade-malien-de-bamako-v-colombe-sportive-du-dja-et-lobo',
'fxr-teungueth-fc-v-fc-canchungo','fxr-unam-fc-windhoek-v-kabuscorp-scp','fxr-inter-lagos-fc-v-sporting-lagos-fc','fxr-barau-fc-v-ranchers-bees',
'fxr-cs-sfaxien-v-shooting-stars','fxr-nations-fc-v-fc-diarra','fxr-hnk-hajduk-split-v-nk-slaven-belupo'
)
$pat='(?i)^(.*(1X2|Double Chance|Draw No Bet|Asian Handicap|Over/Under|O/U|GG|BTTS|Both Teams|Win Either Half|Half|Corner|Corners|Team Total|to Win|to Score|Total Goals|Goal|Handicap).*)$'
foreach($id in ($ids | Select-Object -Unique)){
  $pf=Join-Path $pdir ("prices_{0}.txt" -f $id)
  if(-not (Test-Path $pf)){continue}
  $lines=[System.IO.File]::ReadAllLines($pf)
  $sel=@()
  foreach($l in $lines){
    if($l -match '(?i)1x2|double chance|draw no bet|asian handicap|over/under|gg/ng|btts|both teams to score|win either half|corners? -|corner|team total|total goals|to win either|first half|second half|2nd half|1st half|handicap|over 0|over 1|over 2|over 3|under 0|under 1|under 2|under 3|exact goals|goal lines?|odd/even|race to|number of goals'){
      $sel+=$l
    }
  }
  [System.IO.File]::WriteAllLines((Join-Path $cdir ("cat_{0}.txt" -f $id)),$sel,[System.Text.UTF8Encoding]::new($false))
}
"cats done"