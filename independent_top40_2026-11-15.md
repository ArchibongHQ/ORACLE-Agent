# Independent top 40 - Sunday 15 November 2026

Built from raw data only. No ORACLE engine code, calibration map, gate or parameter was used; the method below is self-contained and was written for this analysis.

| Input | Value |
|---|---|
| Fixtures acquired for 15 Nov | 553 |
| Already kicked off or starting before 14:25 local (13:25 UTC) | 247 |
| Dropped: stats attached to the wrong team (name mismatch) | 26 |
| Dropped: fewer than 10 past matches for a side | 12 |
| Fully analysed | 266 fixtures, 2124 priced markets |
| Prices | SportyBet, pulled 06:40 local this morning. A live re-pull was refused by the site (HTTP 403), so every price must be rechecked before staking |
| football-data.co.uk | 74,103 historic matches used to test the method; only 4 of today's fixtures are matched to leagues it covers (top European leagues are on international break). Two of those were still to kick off (Granada v Las Palmas, Eibar v Cadiz); both were analysed with its match counts and Elo ratings, and neither reached the top 40 |

## Read this first

- These are the 40 fixtures where the most evidence lines agree on one market. They are **high-likelihood picks, not proven value bets**: the average expected return at this morning's prices is -1.4% per bet, i.e. roughly break-even before any price movement.
- Estimated win chance per pick runs from 62% to 81%. Expect about 28 of 40 to win. The chance that all 40 win together is about 1 in 949,129 - do not stake them as one accumulator.
- **Break-even price** is the price at which the bet exactly pays for itself on my estimate. **Edge at price** is the expected return per unit staked at this morning's price: 13 of the 40 are at or above zero, the rest are up to 5% below. If the live price has dropped under the break-even price, the pick is no longer worth taking.
- Nothing here checks team news or line-ups published after the morning data pull.

## How each pick was tested

1. **Team history** - for both teams, how often the bet would have won in their last 20-25 matches, in their last 10, and at today's venue (home side at home, away side away).
2. **Head-to-head** - the same count over meetings in the last five years, when there are at least three.
3. **League base rate** - how often the outcome happens across the whole competition this season.
4. **Goals model** - expected goals for each side from goals scored and conceded, turned into a probability with a standard Poisson (goal-count) calculation.
5. **football-data.co.uk** - the same counts from its match files, plus its Elo strength ratings, where the league is covered.
6. **Bookmaker price** - the price converted to a probability with the bookmaker's margin removed. My final estimate is half my own number, half the bookmaker's, because prices carry information my data does not.
7. **Backtest haircut** - the estimate was replayed on 35,644 football-data.co.uk matches since 2021. It was accurate between 60% and 80% (72.5% predicted, 72.8% actual) but too optimistic above 80% and about 3 points too high on hand-picked strong patterns, so every estimate was cut accordingly.

An evidence line "clears the price" when its hit rate is above the break-even rate the price needs (for example 1.40 needs 71%).

## The 40 at a glance

| # | KO (local) | Fixture | League | Bet | Price | Win chance | Break-even price | Edge at price | Evidence | Tier |
|---:|---|---|---|---|---:|---:|---:|---:|---|---|
| 1 | 14:30 | Potenza Calcio v Scafatese Calcio 1922 | Serie C, Group C | Away team over 0.5 goals | 1.44 | 72% | 1.39 | +3% | 7/7 | A |
| 2 | 00:00 Mon | CD Inca v CD Aguila San Miguel | Primera Division | Home team over 0.5 goals | 1.51 | 67% | 1.50 | +1% | 7/7 | A |
| 3 | 21:00 | Central SC PE v Ypiranga PE | Pernambucano | Under 3.5 goals | 1.24 | 80% | 1.25 | -1% | 7/8 | B |
| 4 | 20:45 | Croatia v Czechia | UEFA Nations League | Over 1.5 goals | 1.21 | 81% | 1.23 | -2% | 7/8 | B |
| 5 | 18:00 | ASC Jaraaf v Teungueth FC | Ligue 1 | Under 2.5 goals | 1.27 | 78% | 1.28 | 0% | 8/9 | B |
| 6 | 19:00 | Ceara SC CE v Vila Real FC CE | Taca Fares Lopes | Under 3.5 goals | 1.29 | 75% | 1.33 | -3% | 7/7 | B |
| 7 | 15:00 | Wolverhampton Wanderers WFC v Durham LFC | Super League 2, Women | Over 2.5 goals | 1.33 | 76% | 1.32 | +1% | 7/8 | B |
| 8 | 16:00 | Santiago Wanderers v Deportes Copiapo | Primera B | 1st half over 0.5 goals | 1.38 | 71% | 1.41 | -2% | 7/7 | B |
| 9 | 16:30 | Pontevedra CF B v CA Arteixo | Tercera Federacion, Group 1 | Away team over 0.5 goals | 1.43 | 72% | 1.38 | +4% | 6/7 | B |
| 10 | 15:00 | Portimonense SC v Academica de Coimbra | Liga Portugal 2 | Away team over 0.5 goals | 1.40 | 71% | 1.40 | 0% | 6/7 | B |
| 11 | 16:00 | Calavera CF v Marbella FC | U19 Division de Honor Juvenil | Over 2.5 goals | 1.38 | 72% | 1.38 | 0% | 7/8 | B |
| 12 | 15:00 | Le Mans FC v Grenoble Foot 38 | Seconde Ligue, Women | Under 3.5 goals | 1.42 | 69% | 1.46 | -2% | 7/8 | B |
| 13 | 16:30 | CD Lugo v CD Mirandes | Primera Federacion | 1st half over 0.5 goals | 1.43 | 69% | 1.45 | -1% | 6/7 | B |
| 14 | 17:00 | Partick Thistle LFC v Spartans Wfc | Premier League, Women | Over 1.5 goals | 1.26 | 76% | 1.31 | -4% | 8/9 | B |
| 15 | 21:00 | Aguilas de la Universidad de Panama v Veraguas United FC B | Liga Prom | Away team over 0.5 goals | 1.48 | 66% | 1.51 | -2% | 8/8 | B |
| 16 | 15:00 | GKS Tychy v Rekord Bielsko Biala | II Liga | 1st half under 1.5 goals | 1.52 | 65% | 1.54 | -1% | 7/7 | B |
| 17 | 17:30 | AS Pikine v US Ouakam | Ligue 1 | Away win or draw | 1.44 | 68% | 1.46 | -2% | 7/8 | B |
| 18 | 19:00 | Comerciantes Unidos v Sport Boys Association | Liga 1 | 1st half under 1.5 goals | 1.46 | 66% | 1.51 | -3% | 6/7 | B |
| 19 | 17:00 | L'Entregu CF v Andes CF | Tercera Federacion, Group 2 | Under 3.5 goals | 1.47 | 68% | 1.47 | +0% | 7/8 | B |
| 20 | 20:00 | Alianza FC v CD Fas | Primera Division, Reserves | Over 2.5 goals | 1.50 | 67% | 1.50 | +0% | 8/9 | B |
| 21 | 16:00 | 1. FC Nuremberg v 1 FC Cologne | Women Bundesliga | Over 2.5 goals | 1.52 | 64% | 1.56 | -3% | 9/9 | B |
| 22 | 19:00 | Club Cipolletti v Juventud Antoniana | Torneo Federal A | Both teams to score - No | 1.57 | 64% | 1.56 | +1% | 7/8 | B |
| 23 | 00:05 Mon | Tigres FC v Real Cundinamarca | Torneo DIMAYOR | Away win or draw | 1.57 | 62% | 1.61 | -3% | 7/8 | B |
| 24 | 16:00 | Enyimba v Ikorodu City | Premier League | Away team over 0.5 goals | 1.72 | 62% | 1.61 | +7% | 7/8 | B |
| 25 | 14:30 | Union Ksour Essef v Stade Gabesien | Ligue 2 | Away team over 0.5 goals | 1.57 | 64% | 1.57 | 0% | 6/7 | B |
| 26 | 18:30 | Club Deportivo Eldense v CE Sabadell FC | LaLiga 2 | Over 1.5 goals | 1.53 | 64% | 1.56 | -2% | 8/9 | B |
| 27 | 16:30 | CD Villacanas v CD Tarancon | Tercera Federacion, Group 18 | Away team over 0.5 goals | 1.57 | 62% | 1.61 | -2% | 7/8 | B |
| 28 | 21:50 | Envigado FC v Union Magdalena | Torneo DIMAYOR | Under 3.5 goals | 1.22 | 80% | 1.25 | -3% | 7/9 | C |
| 29 | 17:00 | UD Sanse v Rayo Ciudad Alcobendas | Tercera Federacion, Group 7 | Over 1.5 goals | 1.20 | 80% | 1.24 | -4% | 6/8 | C |
| 30 | 00:05 Mon | CD Suchitepequez v Antigua GFC | Liga Nacional | Over 1.5 goals | 1.28 | 77% | 1.30 | -1% | 6/8 | C |
| 31 | 19:30 | ZKS Stal Stalowa Wola v Olimpia Grudziadz | II Liga | Home team over 0.5 goals | 1.25 | 76% | 1.31 | -5% | 7/8 | C |
| 32 | 19:00 | Leixoes SC v GD Chaves | Liga Portugal 2 | Home team over 0.5 goals | 1.22 | 79% | 1.26 | -3% | 6/8 | C |
| 33 | 16:30 | CD Guadiana v CD Gevora | Tercera Federacion, Group 14 | Over 1.5 goals | 1.26 | 76% | 1.32 | -5% | 6/8 | C |
| 34 | 15:00 | Cyprus v Montenegro | UEFA Nations League | Over 1.5 goals | 1.28 | 76% | 1.31 | -2% | 6/8 | C |
| 35 | 19:00 | CSDC Espanol v Club Estrella Del Sur (Alejandro Korn) | Primera C | Home win or draw | 1.35 | 72% | 1.38 | -2% | 5/7 | C |
| 36 | 17:30 | Juventus Next Gen v Treviso FBC 1993 | Serie C, Group A | 1st half under 1.5 goals | 1.38 | 70% | 1.43 | -4% | 5/7 | C |
| 37 | 14:30 | Salernitana v Catania FC | Serie C, Group C | Under 3.5 goals | 1.35 | 70% | 1.42 | -5% | 6/8 | C |
| 38 | 22:00 | Union San Felipe v Union Espanola | Primera B | Under 3.5 goals | 1.41 | 72% | 1.40 | +1% | 6/8 | C |
| 39 | 14:30 | Guidonia Montecelio 1937 FC v AS Ostiamare | Serie C, Group B | Under 3.5 goals | 1.35 | 73% | 1.37 | -2% | 6/8 | C |
| 40 | 22:00 | Deportivo San Pedro v CD Marquense | Liga Nacional | 1st half under 1.5 goals | 1.39 | 68% | 1.46 | -5% | 5/7 | C |

## Rationale for each pick

### 1. Potenza Calcio v Scafatese Calcio 1922 - Away team over 0.5 goals @ 1.44

Serie C, Group C · kick-off 14:30 local · tier A - every evidence line clears the price, and my estimate beats the price

- **Potenza Calcio:** they conceded at least once in 20 of their last 25 (80%); 9 of the last 10 (90%); 9 of 12 home games (75%). They average 2.24 scored and 1.44 conceded per match.
- **Scafatese Calcio 1922:** they scored at least once in 23 of their last 25 (92%); 9 of the last 10 (90%); 16 of 16 away games (100%). They average 1.92 scored and 1.24 conceded per match.
- **Goals model:** expects about 2.14 goals for Potenza Calcio and 1.62 for Scafatese Calcio 1922 (league average 2.77 per match), which gives this bet a 80% chance.
- **Form and standing:** Potenza Calcio are 1 of 20 in the table, last five WWWDW; Scafatese Calcio 1922 are 4 of 20 in the table, last five WDLWD.
- **Streaks on record:** Potenza's home record this season: 6-0-0. Scafatese's away record this season: 1-5-1. Luca Petrungaro is Potenza's top scorer with 6 goals. Michele Emmausso has scored 5 times for Scafatese.
- **Price check:** 1.44 needs a 69% win rate to break even; the bookmaker's price implies 64% once its margin is removed; my own estimate after the backtest haircut is 79%; blended final estimate **72%**. Break-even price 1.39, so the edge at this morning's price is +3%.
- **Weak point:** none in the data - all 7 evidence lines clear the 69% break-even; the weakest sits at 75%.

### 2. CD Inca v CD Aguila San Miguel - Home team over 0.5 goals @ 1.51

Primera Division · kick-off 00:00 Mon local · tier A - every evidence line clears the price, and my estimate beats the price

- **CD Inca:** they scored at least once in 18 of their last 25 (72%); 7 of the last 10 (70%); 10 of 13 home games (77%). They average 1.2 scored and 1.72 conceded per match.
- **CD Aguila San Miguel:** they conceded at least once in 20 of their last 25 (80%); 8 of the last 10 (80%); 8 of 12 away games (67%). They average 1.96 scored and 1.56 conceded per match.
- **Goals model:** expects about 1.46 goals for CD Inca and 2.07 for CD Aguila San Miguel (league average 2.69 per match), which gives this bet a 77% chance.
- **Form and standing:** CD Inca are 12 of 12 in the table, last five LDLLL; CD Aguila San Miguel are 4 of 12 in the table, last five DLWWD.
- **Price check:** 1.51 needs a 66% win rate to break even; the bookmaker's price implies 60% once its margin is removed; my own estimate after the backtest haircut is 73%; blended final estimate **67%**. Break-even price 1.50, so the edge at this morning's price is +1%.
- **Weak point:** none in the data - all 7 evidence lines clear the 66% break-even; the weakest sits at 67%.

### 3. Central SC PE v Ypiranga PE - Under 3.5 goals @ 1.24

Pernambucano · kick-off 21:00 local · tier B - at most one evidence line falls short of the price

- **Central SC PE:** had 3 or fewer goals in 24 of their last 25 (96%); 10 of the last 10 (100%); 13 of 13 home games (100%). They average 1.0 scored and 0.76 conceded per match.
- **Ypiranga PE:** had 3 or fewer goals in 22 of their last 24 (92%); 10 of the last 10 (100%); 12 of 13 away games (92%). They average 0.75 scored and 0.88 conceded per match.
- **League base rate:** this outcome lands in 79% of 70 matches in this competition this season.
- **Goals model:** expects about 0.99 goals for Central SC PE and 0.56 for Ypiranga PE (league average 2.44 per match), which gives this bet a 93% chance.
- **Form and standing:** Central SC PE are 1 of 6 in the table, last five WWLWW; Ypiranga PE are 2 of 6 in the table, last five WWDLW.
- **Streaks on record:** When playing at home, Central have not lost to Ypiranga in their last 5 encounters. Central haven't lost in any of their last 7 home matches. Ypiranga haven't won any of their last 9 away matches.
- **Price check:** 1.24 needs a 81% win rate to break even; the bookmaker's price implies 74% once its margin is removed; my own estimate after the backtest haircut is 86%; blended final estimate **80%**. Break-even price 1.25, so the edge at this morning's price is -1%.
- **Weak point:** 7 of 8 evidence lines clear the 81% break-even. Short: league base rate (79%).

### 4. Croatia v Czechia - Over 1.5 goals @ 1.21

UEFA Nations League · kick-off 20:45 local · tier B - at most one evidence line falls short of the price

- **Croatia:** had 2 or more goals in 21 of their last 25 (84%); 9 of the last 10 (90%); 12 of 12 home games (100%). They average 1.96 scored and 1.72 conceded per match.
- **Czechia:** had 2 or more goals in 22 of their last 25 (88%); 10 of the last 10 (100%); 8 of 9 away games (89%). They average 1.72 scored and 1.56 conceded per match.
- **Head-to-head:** had 2 or more goals in 2 of the last 3 meetings (67%).
- **League base rate:** this outcome lands in 73% of 130 matches in this competition this season.
- **Goals model:** expects about 2.38 goals for Croatia and 1.85 for Czechia (league average 2.52 per match), which gives this bet a 92% chance.
- **Form and standing:** Croatia are 3 of 4 in the table, last five LLLLW; Czechia are 4 of 4 in the table, last five LLLLL.
- **Streaks on record:** Czechia haven't won in their last 8 games. Czechia have lost 3 away matches in a row. Croatia have lost 4 matches in a row.
- **Price check:** 1.21 needs a 83% win rate to break even; the bookmaker's price implies 79% once its margin is removed; my own estimate after the backtest haircut is 83%; blended final estimate **81%**. Break-even price 1.23, so the edge at this morning's price is -2%.
- **Weak point:** 7 of 8 evidence lines clear the 83% break-even. Short: league base rate (73%).

### 5. ASC Jaraaf v Teungueth FC - Under 2.5 goals @ 1.27

Ligue 1 · kick-off 18:00 local · tier B - at most one evidence line falls short of the price

- **ASC Jaraaf:** had 2 or fewer goals in 22 of their last 25 (88%); 8 of the last 10 (80%); 10 of 12 home games (83%). They average 0.72 scored and 0.48 conceded per match.
- **Teungueth FC:** had 2 or fewer goals in 23 of their last 25 (92%); 9 of the last 10 (90%); 12 of 12 away games (100%). They average 0.8 scored and 0.4 conceded per match.
- **Head-to-head:** had 2 or fewer goals in 8 of the last 10 meetings (80%).
- **League base rate:** this outcome lands in 75% of 36 matches in this competition this season.
- **Goals model:** expects about 0.56 goals for ASC Jaraaf and 0.48 for Teungueth FC (league average 1.61 per match), which gives this bet a 91% chance.
- **Form and standing:** ASC Jaraaf are 5 of 16 in the table, last five DWWDW; Teungueth FC are 10 of 16 in the table, last five LWDLL.
- **Price check:** 1.27 needs a 79% win rate to break even; the bookmaker's price implies 72% once its margin is removed; my own estimate after the backtest haircut is 84%; blended final estimate **78%**. Break-even price 1.28, so the edge at this morning's price is 0%.
- **Weak point:** 8 of 9 evidence lines clear the 79% break-even. Short: league base rate (75%).

### 6. Ceara SC CE v Vila Real FC CE - Under 3.5 goals @ 1.29

Taca Fares Lopes · kick-off 19:00 local · tier B - at most one evidence line falls short of the price

- **Ceara SC CE:** had 3 or fewer goals in 21 of their last 25 (84%); 9 of the last 10 (90%); 10 of 12 home games (83%). They average 1.08 scored and 1.28 conceded per match.
- **Vila Real FC CE:** had 3 or fewer goals in 17 of their last 21 (81%); 8 of the last 10 (80%); 9 of 11 away games (82%). They average 1.19 scored and 1.05 conceded per match.
- **Goals model:** expects about 1.0 goals for Ceara SC CE and 1.05 for Vila Real FC CE (league average 3.0 per match), which gives this bet a 85% chance.
- **Form and standing:** Ceara SC CE are 2 of 3 in the table, last five DWLLL; Vila Real FC CE are 1 of 3 in the table, last five WWLWD.
- **Price check:** 1.29 needs a 78% win rate to break even; the bookmaker's price implies 71% once its margin is removed; my own estimate after the backtest haircut is 80%; blended final estimate **75%**. Break-even price 1.33, so the edge at this morning's price is -3%.
- **Weak point:** none in the data - all 7 evidence lines clear the 78% break-even; the weakest sits at 80%.

### 7. Wolverhampton Wanderers WFC v Durham LFC - Over 2.5 goals @ 1.33

Super League 2, Women · kick-off 15:00 local · tier B - at most one evidence line falls short of the price

- **Wolverhampton Wanderers WFC:** had 3 or more goals in 21 of their last 25 (84%); 9 of the last 10 (90%); 15 of 17 home games (88%). They average 3.48 scored and 2.0 conceded per match.
- **Durham LFC:** had 3 or more goals in 21 of their last 25 (84%); 10 of the last 10 (100%); 10 of 11 away games (91%). They average 1.04 scored and 2.88 conceded per match.
- **League base rate:** this outcome lands in 72% of 43 matches in this competition this season.
- **Goals model:** expects about 5.51 goals for Wolverhampton Wanderers WFC and 1.31 for Durham LFC (league average 3.35 per match), which gives this bet a 94% chance.
- **Form and standing:** Wolverhampton Wanderers WFC are 8 of 12 in the table, last five LWLLW; Durham LFC are 12 of 12 in the table, last five LLLLL.
- **Price check:** 1.33 needs a 75% win rate to break even; the bookmaker's price implies 69% once its margin is removed; my own estimate after the backtest haircut is 83%; blended final estimate **76%**. Break-even price 1.32, so the edge at this morning's price is +1%.
- **Weak point:** 7 of 8 evidence lines clear the 75% break-even. Short: league base rate (72%).

### 8. Santiago Wanderers v Deportes Copiapo - 1st half over 0.5 goals @ 1.38

Primera B · kick-off 16:00 local · tier B - at most one evidence line falls short of the price

- **Santiago Wanderers:** had a goal before half-time in 21 of their last 25 (84%); 8 of the last 10 (80%); 10 of 12 home games (83%). They average 1.48 scored and 1.48 conceded per match.
- **Deportes Copiapo:** had a goal before half-time in 20 of their last 25 (80%); 9 of the last 10 (90%); 10 of 12 away games (83%). They average 1.36 scored and 1.6 conceded per match.
- **Goals model:** expects about 1.79 goals for Santiago Wanderers and 1.34 for Deportes Copiapo (league average 2.64 per match), which gives this bet a 76% chance.
- **Form and standing:** Santiago Wanderers are 3 of 16 in the table, last five WWLLL; Deportes Copiapo are 8 of 16 in the table, last five DLWWW.
- **Streaks on record:** Last season's matches: 1-0 (Santiago Wanderers at home) and 3-0 (Copiapo at home).
- **Price check:** 1.38 needs a 72% win rate to break even; the bookmaker's price implies 66% once its margin is removed; my own estimate after the backtest haircut is 76%; blended final estimate **71%**. Break-even price 1.41, so the edge at this morning's price is -2%.
- **Weak point:** none in the data - all 7 evidence lines clear the 72% break-even; the weakest sits at 76%.

### 9. Pontevedra CF B v CA Arteixo - Away team over 0.5 goals @ 1.43

Tercera Federacion, Group 1 · kick-off 16:30 local · tier B - at most one evidence line falls short of the price

- **Pontevedra CF B:** they conceded at least once in 21 of their last 25 (84%); 8 of the last 10 (80%); 8 of 12 home games (67%). They average 1.04 scored and 1.8 conceded per match.
- **CA Arteixo:** they scored at least once in 23 of their last 25 (92%); 9 of the last 10 (90%); 10 of 12 away games (83%). They average 1.8 scored and 1.4 conceded per match.
- **Goals model:** expects about 1.41 goals for Pontevedra CF B and 1.92 for CA Arteixo (league average 2.48 per match), which gives this bet a 85% chance.
- **Form and standing:** Pontevedra CF B are 11 of 18 in the table, last five LWWLL; CA Arteixo are 6 of 18 in the table, last five WDWWD.
- **Price check:** 1.43 needs a 70% win rate to break even; the bookmaker's price implies 63% once its margin is removed; my own estimate after the backtest haircut is 82%; blended final estimate **72%**. Break-even price 1.38, so the edge at this morning's price is +4%.
- **Weak point:** 6 of 7 evidence lines clear the 70% break-even. Short: Pontevedra CF B at home (67%).

### 10. Portimonense SC v Academica de Coimbra - Away team over 0.5 goals @ 1.40

Liga Portugal 2 · kick-off 15:00 local · tier B - at most one evidence line falls short of the price

- **Portimonense SC:** they conceded at least once in 19 of their last 25 (76%); 7 of the last 10 (70%); 8 of 11 home games (73%). They average 1.0 scored and 1.16 conceded per match.
- **Academica de Coimbra:** they scored at least once in 22 of their last 25 (88%); 8 of the last 10 (80%); 12 of 13 away games (92%). They average 1.88 scored and 1.16 conceded per match.
- **Goals model:** expects about 1.1 goals for Portimonense SC and 1.45 for Academica de Coimbra (league average 2.52 per match), which gives this bet a 77% chance.
- **Form and standing:** Portimonense SC are 10 of 18 in the table, last five WDLWW; Academica de Coimbra are 6 of 18 in the table, last five DLWWW.
- **Streaks on record:** When playing at home, Portimonense SAD have not lost to Coimbra in their last 5 encounters. A year ago, Portimonense SAD were number 14 in the table with 11 points. Now they are number 10 with 14 points. During the last 5 meetings with Portimonense SAD playing at home, Portimonense SAD have won 2 times, there have been 3 draws while Coimbra have won 0 times. The goal difference is 6-3 in favour of Portimonense SAD.
- **Price check:** 1.40 needs a 71% win rate to break even; the bookmaker's price implies 66% once its margin is removed; my own estimate after the backtest haircut is 76%; blended final estimate **71%**. Break-even price 1.40, so the edge at this morning's price is 0%.
- **Weak point:** 6 of 7 evidence lines clear the 71% break-even. Short: Portimonense SC last 10 (70%).

### 11. Calavera CF v Marbella FC - Over 2.5 goals @ 1.38

U19 Division de Honor Juvenil · kick-off 16:00 local · tier B - at most one evidence line falls short of the price

- **Calavera CF:** had 3 or more goals in 20 of their last 25 (80%); 8 of the last 10 (80%); 11 of 12 home games (92%). They average 2.0 scored and 2.12 conceded per match.
- **Marbella FC:** had 3 or more goals in 9 of their last 11 (82%); 8 of the last 10 (80%); 5 of 6 away games (83%). They average 2.64 scored and 1.55 conceded per match.
- **League base rate:** this outcome lands in 66% of 521 matches in this competition this season.
- **Goals model:** expects about 1.84 goals for Calavera CF and 2.66 for Marbella FC (league average 3.46 per match), which gives this bet a 83% chance.
- **Form and standing:** Calavera CF are 13 of 18 in the table, last five DLLWW; Marbella FC are 4 of 18 in the table, last five WWDWW.
- **Price check:** 1.38 needs a 72% win rate to break even; the bookmaker's price implies 67% once its margin is removed; my own estimate after the backtest haircut is 78%; blended final estimate **72%**. Break-even price 1.38, so the edge at this morning's price is 0%.
- **Weak point:** 7 of 8 evidence lines clear the 72% break-even. Short: league base rate (66%).

### 12. Le Mans FC v Grenoble Foot 38 - Under 3.5 goals @ 1.42

Seconde Ligue, Women · kick-off 15:00 local · tier B - at most one evidence line falls short of the price

- **Le Mans FC:** had 3 or fewer goals in 19 of their last 25 (76%); 8 of the last 10 (80%); 8 of 10 home games (80%). They average 1.6 scored and 1.04 conceded per match.
- **Grenoble Foot 38:** had 3 or fewer goals in 20 of their last 25 (80%); 7 of the last 10 (70%); 10 of 12 away games (83%). They average 1.2 scored and 1.16 conceded per match.
- **League base rate:** this outcome lands in 76% of 41 matches in this competition this season.
- **Goals model:** expects about 1.77 goals for Le Mans FC and 0.85 for Grenoble Foot 38 (league average 2.39 per match), which gives this bet a 73% chance.
- **Form and standing:** Le Mans FC are 2 of 11 in the table, last five WWDDW; Grenoble Foot 38 are 7 of 11 in the table, last five LDWWD.
- **Price check:** 1.42 needs a 70% win rate to break even; the bookmaker's price implies 65% once its margin is removed; my own estimate after the backtest haircut is 73%; blended final estimate **69%**. Break-even price 1.46, so the edge at this morning's price is -2%.
- **Weak point:** 7 of 8 evidence lines clear the 70% break-even. Short: Grenoble Foot 38 last 10 (70%).

### 13. CD Lugo v CD Mirandes - 1st half over 0.5 goals @ 1.43

Primera Federacion · kick-off 16:30 local · tier B - at most one evidence line falls short of the price

- **CD Lugo:** had a goal before half-time in 19 of their last 25 (76%); 8 of the last 10 (80%); 8 of 12 home games (67%). They average 1.32 scored and 0.96 conceded per match.
- **CD Mirandes:** had a goal before half-time in 22 of their last 25 (88%); 8 of the last 10 (80%); 11 of 14 away games (79%). They average 1.56 scored and 1.56 conceded per match.
- **Goals model:** expects about 1.77 goals for CD Lugo and 1.07 for CD Mirandes (league average 2.62 per match), which gives this bet a 72% chance.
- **Form and standing:** CD Lugo are 1 of 20 in the table, last five WWLWW; CD Mirandes are 8 of 20 in the table, last five LWWWL.
- **Price check:** 1.43 needs a 70% win rate to break even; the bookmaker's price implies 64% once its margin is removed; my own estimate after the backtest haircut is 74%; blended final estimate **69%**. Break-even price 1.45, so the edge at this morning's price is -1%.
- **Weak point:** 6 of 7 evidence lines clear the 70% break-even. Short: CD Lugo at home (67%).

### 14. Partick Thistle LFC v Spartans Wfc - Over 1.5 goals @ 1.26

Premier League, Women · kick-off 17:00 local · tier B - at most one evidence line falls short of the price

- **Partick Thistle LFC:** had 2 or more goals in 22 of their last 25 (88%); 9 of the last 10 (90%); 10 of 11 home games (91%). They average 1.08 scored and 2.36 conceded per match.
- **Spartans Wfc:** had 2 or more goals in 22 of their last 25 (88%); 8 of the last 10 (80%); 12 of 13 away games (92%). They average 1.48 scored and 1.72 conceded per match.
- **Head-to-head:** had 2 or more goals in 5 of the last 10 meetings (50%).
- **League base rate:** this outcome lands in 89% of 55 matches in this competition this season.
- **Goals model:** expects about 1.49 goals for Partick Thistle LFC and 1.5 for Spartans Wfc (league average 4.02 per match), which gives this bet a 80% chance.
- **Form and standing:** Partick Thistle LFC are 9 of 10 in the table, last five LLDLL; Spartans Wfc are 8 of 10 in the table, last five LDLLL.
- **Price check:** 1.26 needs a 79% win rate to break even; the bookmaker's price implies 73% once its margin is removed; my own estimate after the backtest haircut is 80%; blended final estimate **76%**. Break-even price 1.31, so the edge at this morning's price is -4%.
- **Weak point:** 8 of 9 evidence lines clear the 79% break-even. Short: head-to-head (50%).

### 15. Aguilas de la Universidad de Panama v Veraguas United FC B - Away team over 0.5 goals @ 1.48

Liga Prom · kick-off 21:00 local · tier B - at most one evidence line falls short of the price

- **Aguilas de la Universidad de Panama:** they conceded at least once in 17 of their last 24 (71%); 9 of the last 10 (90%); 8 of 10 home games (80%). They average 2.58 scored and 0.88 conceded per match.
- **Veraguas United FC B:** they scored at least once in 20 of their last 25 (80%); 7 of the last 10 (70%); 10 of 12 away games (83%). They average 2.2 scored and 1.72 conceded per match.
- **Head-to-head:** Veraguas United FC B scored at least once in 4 of the last 5 meetings (80%).
- **Goals model:** expects about 2.69 goals for Aguilas de la Universidad de Panama and 1.25 for Veraguas United FC B (league average 3.45 per match), which gives this bet a 71% chance.
- **Form and standing:** Aguilas de la Universidad de Panama: last five DWDWW; Veraguas United FC B: last five DWWWW.
- **Price check:** 1.48 needs a 68% win rate to break even; the bookmaker's price implies 62% once its margin is removed; my own estimate after the backtest haircut is 70%; blended final estimate **66%**. Break-even price 1.51, so the edge at this morning's price is -2%.
- **Weak point:** none in the data - all 8 evidence lines clear the 68% break-even; the weakest sits at 70%.

### 16. GKS Tychy v Rekord Bielsko Biala - 1st half under 1.5 goals @ 1.52

II Liga · kick-off 15:00 local · tier B - at most one evidence line falls short of the price

- **GKS Tychy:** had 0 or 1 goals before half-time in 17 of their last 25 (68%); 8 of the last 10 (80%); 10 of 14 home games (71%). They average 1.44 scored and 1.08 conceded per match.
- **Rekord Bielsko Biala:** had 0 or 1 goals before half-time in 18 of their last 24 (75%); 9 of the last 10 (90%); 9 of 13 away games (69%). They average 1.24 scored and 1.16 conceded per match.
- **Goals model:** expects about 1.34 goals for GKS Tychy and 0.83 for Rekord Bielsko Biala (league average 3.04 per match), which gives this bet a 74% chance.
- **Form and standing:** GKS Tychy are 3 of 18 in the table, last five LWDWW; Rekord Bielsko Biala are 15 of 18 in the table, last five LLDLD.
- **Price check:** 1.52 needs a 66% win rate to break even; the bookmaker's price implies 60% once its margin is removed; my own estimate after the backtest haircut is 70%; blended final estimate **65%**. Break-even price 1.54, so the edge at this morning's price is -1%.
- **Weak point:** none in the data - all 7 evidence lines clear the 66% break-even; the weakest sits at 68%.

### 17. AS Pikine v US Ouakam - Away win or draw @ 1.44

Ligue 1 · kick-off 17:30 local · tier B - at most one evidence line falls short of the price

- **AS Pikine:** they failed to win in 20 of their last 25 (80%); 10 of the last 10 (100%); 10 of 12 home games (83%). They average 0.72 scored and 0.92 conceded per match.
- **US Ouakam:** they avoided defeat in 20 of their last 25 (80%); 6 of the last 10 (60%); 10 of 13 away games (77%). They average 0.8 scored and 0.64 conceded per match.
- **Head-to-head:** US Ouakam avoided defeat in 5 of the last 6 meetings (83%).
- **Goals model:** expects about 0.73 goals for AS Pikine and 0.85 for US Ouakam (league average 1.61 per match), which gives this bet a 71% chance.
- **Form and standing:** AS Pikine are 13 of 16 in the table, last five DDDLL; US Ouakam are 15 of 16 in the table, last five WLLLW.
- **Price check:** 1.44 needs a 69% win rate to break even; the bookmaker's price implies 64% once its margin is removed; my own estimate after the backtest haircut is 73%; blended final estimate **68%**. Break-even price 1.46, so the edge at this morning's price is -2%.
- **Weak point:** 7 of 8 evidence lines clear the 69% break-even. Short: US Ouakam last 10 (60%).

### 18. Comerciantes Unidos v Sport Boys Association - 1st half under 1.5 goals @ 1.46

Liga 1 · kick-off 19:00 local · tier B - at most one evidence line falls short of the price

- **Comerciantes Unidos:** had 0 or 1 goals before half-time in 18 of their last 25 (72%); 8 of the last 10 (80%); 10 of 12 home games (83%). They average 1.16 scored and 1.36 conceded per match.
- **Sport Boys Association:** had 0 or 1 goals before half-time in 21 of their last 25 (84%); 7 of the last 10 (70%); 11 of 12 away games (92%). They average 1.52 scored and 1.24 conceded per match.
- **Goals model:** expects about 1.37 goals for Comerciantes Unidos and 1.33 for Sport Boys Association (league average 2.78 per match), which gives this bet a 66% chance.
- **Form and standing:** Comerciantes Unidos are 13 of 18 in the table, last five DDDWL; Sport Boys Association are 11 of 18 in the table, last five DDWWL.
- **Streaks on record:** Comerciantes U.'s home record this season: 2-3-2. Matias Sen is Comerciantes U.'s top scorer with 16 goals. Luis Urruti has scored 6 times for Sport Boys. Juan Rodriguez has more yellow cards (21) than any other player at Comerciantes U.. Hansell Riojas has collected 17 for Sport Boys.
- **Price check:** 1.46 needs a 68% win rate to break even; the bookmaker's price implies 63% once its margin is removed; my own estimate after the backtest haircut is 69%; blended final estimate **66%**. Break-even price 1.51, so the edge at this morning's price is -3%.
- **Weak point:** 6 of 7 evidence lines clear the 68% break-even. Short: goals model (66%).

### 19. L'Entregu CF v Andes CF - Under 3.5 goals @ 1.47

Tercera Federacion, Group 2 · kick-off 17:00 local · tier B - at most one evidence line falls short of the price

- **L'Entregu CF:** had 3 or fewer goals in 18 of their last 25 (72%); 7 of the last 10 (70%); 7 of 12 home games (58%). They average 0.88 scored and 1.48 conceded per match.
- **Andes CF:** had 3 or fewer goals in 8 of their last 10 (80%); 8 of the last 10 (80%); 5 of 5 away games (100%). They average 0.8 scored and 2.1 conceded per match.
- **League base rate:** this outcome lands in 73% of 90 matches in this competition this season.
- **Goals model:** expects about 1.41 goals for L'Entregu CF and 0.99 for Andes CF (league average 2.68 per match), which gives this bet a 78% chance.
- **Form and standing:** L'Entregu CF are 17 of 18 in the table, last five LLLDL; Andes CF are 18 of 18 in the table, last five LLDDL.
- **Price check:** 1.47 needs a 68% win rate to break even; the bookmaker's price implies 62% once its margin is removed; my own estimate after the backtest haircut is 74%; blended final estimate **68%**. Break-even price 1.47, so the edge at this morning's price is +0%.
- **Weak point:** 7 of 8 evidence lines clear the 68% break-even. Short: L'Entregu CF at home (58%).

### 20. Alianza FC v CD Fas - Over 2.5 goals @ 1.50

Primera Division, Reserves · kick-off 20:00 local · tier B - at most one evidence line falls short of the price

- **Alianza FC:** had 3 or more goals in 21 of their last 25 (84%); 7 of the last 10 (70%); 10 of 13 home games (77%). They average 3.0 scored and 1.56 conceded per match.
- **CD Fas:** had 3 or more goals in 17 of their last 25 (68%); 6 of the last 10 (60%); 8 of 12 away games (67%). They average 1.92 scored and 1.4 conceded per match.
- **Head-to-head:** had 3 or more goals in 7 of the last 10 meetings (70%).
- **League base rate:** this outcome lands in 67% of 120 matches in this competition this season.
- **Goals model:** expects about 2.38 goals for Alianza FC and 1.51 for CD Fas (league average 3.49 per match), which gives this bet a 74% chance.
- **Form and standing:** Alianza FC are 1 of 12 in the table, last five WWLWW; CD Fas are 3 of 12 in the table, last five WWWWW.
- **Price check:** 1.50 needs a 67% win rate to break even; the bookmaker's price implies 61% once its margin is removed; my own estimate after the backtest haircut is 72%; blended final estimate **67%**. Break-even price 1.50, so the edge at this morning's price is +0%.
- **Weak point:** 8 of 9 evidence lines clear the 67% break-even. Short: CD Fas last 10 (60%), CD Fas away (67%), league base rate (67%).

### 21. 1. FC Nuremberg v 1 FC Cologne - Over 2.5 goals @ 1.52

Women Bundesliga · kick-off 16:00 local · tier B - at most one evidence line falls short of the price

- **1. FC Nuremberg:** had 3 or more goals in 20 of their last 25 (80%); 8 of the last 10 (80%); 8 of 10 home games (80%). They average 1.8 scored and 2.28 conceded per match.
- **1 FC Cologne:** had 3 or more goals in 17 of their last 25 (68%); 7 of the last 10 (70%); 10 of 12 away games (83%). They average 1.48 scored and 1.36 conceded per match.
- **Head-to-head:** had 3 or more goals in 4 of the last 4 meetings (100%).
- **League base rate:** this outcome lands in 69% of 67 matches in this competition this season.
- **Goals model:** expects about 1.72 goals for 1. FC Nuremberg and 1.72 for 1 FC Cologne (league average 3.58 per match), which gives this bet a 67% chance.
- **Form and standing:** 1. FC Nuremberg are 13 of 14 in the table, last five WLWLL; 1 FC Cologne are 6 of 14 in the table, last five WWLWL.
- **Streaks on record:** Fany Proniez is Nuremberg's top scorer with 5 goals. Pauline Bremer has scored 4 times for Cologne. Last season Cologne won both games against Nuremberg (3-0 at home and 2-1 away).
- **Price check:** 1.52 needs a 66% win rate to break even; the bookmaker's price implies 60% once its margin is removed; my own estimate after the backtest haircut is 68%; blended final estimate **64%**. Break-even price 1.56, so the edge at this morning's price is -3%.
- **Weak point:** none in the data - all 9 evidence lines clear the 66% break-even; the weakest sits at 67%.

### 22. Club Cipolletti v Juventud Antoniana - Both teams to score - No @ 1.57

Torneo Federal A · kick-off 19:00 local · tier B - at most one evidence line falls short of the price

- **Club Cipolletti:** ended with at least one side failing to score in 17 of their last 25 (68%); 7 of the last 10 (70%); 7 of 12 home games (58%). They average 1.16 scored and 0.8 conceded per match.
- **Juventud Antoniana:** ended with at least one side failing to score in 23 of their last 25 (92%); 9 of the last 10 (90%); 11 of 12 away games (92%). They average 0.8 scored and 0.92 conceded per match.
- **League base rate:** this outcome lands in 66% of 515 matches in this competition this season.
- **Goals model:** expects about 1.34 goals for Club Cipolletti and 0.63 for Juventud Antoniana (league average 1.92 per match), which gives this bet a 66% chance.
- **Form and standing:** Club Cipolletti are 2 of 9 in the table, last five WLDWW; Juventud Antoniana are 9 of 9 in the table, last five LLWLW.
- **Price check:** 1.57 needs a 64% win rate to break even; the bookmaker's price implies 58% once its margin is removed; my own estimate after the backtest haircut is 70%; blended final estimate **64%**. Break-even price 1.56, so the edge at this morning's price is +1%.
- **Weak point:** 7 of 8 evidence lines clear the 64% break-even. Short: Club Cipolletti at home (58%).

### 23. Tigres FC v Real Cundinamarca - Away win or draw @ 1.57

Torneo DIMAYOR · kick-off 00:05 Mon local · tier B - at most one evidence line falls short of the price

- **Tigres FC:** they failed to win in 18 of their last 25 (72%); 8 of the last 10 (80%); 8 of 12 home games (67%). They average 0.84 scored and 0.8 conceded per match.
- **Real Cundinamarca:** they avoided defeat in 18 of their last 25 (72%); 7 of the last 10 (70%); 7 of 12 away games (58%). They average 1.2 scored and 0.92 conceded per match.
- **Head-to-head:** Real Cundinamarca avoided defeat in 6 of the last 8 meetings (75%).
- **Goals model:** expects about 0.82 goals for Tigres FC and 0.75 for Real Cundinamarca (league average 2.17 per match), which gives this bet a 66% chance.
- **Form and standing:** Tigres FC are 8 of 16 in the table, last five LWDDL; Real Cundinamarca are 13 of 16 in the table, last five DLDLW.
- **Streaks on record:** Real Cundinamarca haven't won in their last 4 games. Tigres haven't lost in any of their last 8 home matches.
- **Price check:** 1.57 needs a 64% win rate to break even; the bookmaker's price implies 58% once its margin is removed; my own estimate after the backtest haircut is 66%; blended final estimate **62%**. Break-even price 1.61, so the edge at this morning's price is -3%.
- **Weak point:** 7 of 8 evidence lines clear the 64% break-even. Short: Real Cundinamarca away (58%).

### 24. Enyimba v Ikorodu City - Away team over 0.5 goals @ 1.72

Premier League · kick-off 16:00 local · tier B - at most one evidence line falls short of the price

- **Enyimba:** they conceded at least once in 18 of their last 25 (72%); 6 of the last 10 (60%); 7 of 13 home games (54%). They average 1.2 scored and 1.24 conceded per match.
- **Ikorodu City:** they scored at least once in 20 of their last 25 (80%); 7 of the last 10 (70%); 9 of 13 away games (69%). They average 1.44 scored and 1.56 conceded per match.
- **Head-to-head:** Ikorodu City scored at least once in 4 of the last 4 meetings (100%).
- **Goals model:** expects about 1.61 goals for Enyimba and 1.27 for Ikorodu City (league average 2.32 per match), which gives this bet a 72% chance.
- **Form and standing:** Enyimba are 18 of 20 in the table, last five LWLDL; Ikorodu City are 13 of 20 in the table, last five DDDLW.
- **Price check:** 1.72 needs a 58% win rate to break even; the bookmaker's price implies 53% once its margin is removed; my own estimate after the backtest haircut is 71%; blended final estimate **62%**. Break-even price 1.61, so the edge at this morning's price is +7%.
- **Weak point:** 7 of 8 evidence lines clear the 58% break-even. Short: Enyimba at home (54%).

### 25. Union Ksour Essef v Stade Gabesien - Away team over 0.5 goals @ 1.57

Ligue 2 · kick-off 14:30 local · tier B - at most one evidence line falls short of the price

- **Union Ksour Essef:** they conceded at least once in 18 of their last 25 (72%); 5 of the last 10 (50%); 8 of 12 home games (67%). They average 1.4 scored and 1.32 conceded per match.
- **Stade Gabesien:** they scored at least once in 19 of their last 25 (76%); 7 of the last 10 (70%); 10 of 12 away games (83%). They average 1.4 scored and 0.92 conceded per match.
- **Goals model:** expects about 1.39 goals for Union Ksour Essef and 1.27 for Stade Gabesien (league average 2.05 per match), which gives this bet a 72% chance.
- **Form and standing:** Union Ksour Essef are 2 of 14 in the table, last five WWDWW; Stade Gabesien are 9 of 14 in the table, last five DDDWL.
- **Price check:** 1.57 needs a 64% win rate to break even; the bookmaker's price implies 57% once its margin is removed; my own estimate after the backtest haircut is 70%; blended final estimate **64%**. Break-even price 1.57, so the edge at this morning's price is 0%.
- **Weak point:** 6 of 7 evidence lines clear the 64% break-even. Short: Union Ksour Essef last 10 (50%).

### 26. Club Deportivo Eldense v CE Sabadell FC - Over 1.5 goals @ 1.53

LaLiga 2 · kick-off 18:30 local · tier B - at most one evidence line falls short of the price

- **Club Deportivo Eldense:** had 2 or more goals in 19 of their last 25 (76%); 7 of the last 10 (70%); 12 of 13 home games (92%). They average 1.2 scored and 1.52 conceded per match.
- **CE Sabadell FC:** had 2 or more goals in 17 of their last 25 (68%); 7 of the last 10 (70%); 11 of 15 away games (73%). They average 1.28 scored and 1.0 conceded per match.
- **Head-to-head:** had 2 or more goals in 2 of the last 4 meetings (50%).
- **League base rate:** this outcome lands in 76% of 146 matches in this competition this season.
- **Goals model:** expects about 1.1 goals for Club Deportivo Eldense and 1.21 for CE Sabadell FC (league average 2.75 per match), which gives this bet a 67% chance.
- **Form and standing:** Club Deportivo Eldense are 16 of 22 in the table, last five LLWLW; CE Sabadell FC are 13 of 22 in the table, last five DLDLW.
- **Streaks on record:** Sabadell haven't won in their last 4 games. Justin Smith has more yellow cards (6) than any other player at Eldense. Edgar Gonzalez has collected 6 for Sabadell. Eldense have a losing streak of 3 matches in LaLiga 2.
- **Price check:** 1.53 needs a 65% win rate to break even; the bookmaker's price implies 62% once its margin is removed; my own estimate after the backtest haircut is 67%; blended final estimate **64%**. Break-even price 1.56, so the edge at this morning's price is -2%.
- **Weak point:** 8 of 9 evidence lines clear the 65% break-even. Short: head-to-head (50%).

### 27. CD Villacanas v CD Tarancon - Away team over 0.5 goals @ 1.57

Tercera Federacion, Group 18 · kick-off 16:30 local · tier B - at most one evidence line falls short of the price

- **CD Villacanas:** they conceded at least once in 18 of their last 25 (72%); 5 of the last 10 (50%); 9 of 13 home games (69%). They average 1.16 scored and 1.2 conceded per match.
- **CD Tarancon:** they scored at least once in 18 of their last 25 (72%); 8 of the last 10 (80%); 8 of 12 away games (67%). They average 1.44 scored and 0.96 conceded per match.
- **Head-to-head:** CD Tarancon scored at least once in 7 of the last 10 meetings (70%).
- **Goals model:** expects about 1.21 goals for CD Villacanas and 1.16 for CD Tarancon (league average 2.74 per match), which gives this bet a 69% chance.
- **Form and standing:** CD Villacanas are 3 of 18 in the table, last five DWWWD; CD Tarancon are 9 of 18 in the table, last five LLDDW.
- **Price check:** 1.57 needs a 64% win rate to break even; the bookmaker's price implies 57% once its margin is removed; my own estimate after the backtest haircut is 67%; blended final estimate **62%**. Break-even price 1.61, so the edge at this morning's price is -2%.
- **Weak point:** 7 of 8 evidence lines clear the 64% break-even. Short: CD Villacanas last 10 (50%).

### 28. Envigado FC v Union Magdalena - Under 3.5 goals @ 1.22

Torneo DIMAYOR · kick-off 21:50 local · tier C - up to two evidence lines fall short of the price

- **Envigado FC:** had 3 or fewer goals in 22 of their last 25 (88%); 9 of the last 10 (90%); 13 of 13 home games (100%). They average 1.16 scored and 1.0 conceded per match.
- **Union Magdalena:** had 3 or fewer goals in 23 of their last 25 (92%); 8 of the last 10 (80%); 12 of 13 away games (92%). They average 0.96 scored and 0.96 conceded per match.
- **Head-to-head:** had 3 or fewer goals in 7 of the last 9 meetings (78%).
- **League base rate:** this outcome lands in 83% of 282 matches in this competition this season.
- **Goals model:** expects about 1.16 goals for Envigado FC and 0.82 for Union Magdalena (league average 2.17 per match), which gives this bet a 86% chance.
- **Form and standing:** Envigado FC are 4 of 16 in the table, last five WLDWW; Union Magdalena are 2 of 16 in the table, last five DDDDW.
- **Streaks on record:** Magdalena haven't lost in their last 13 games. Envigado haven't lost in any of their last 8 home matches. Magdalena have lost none of their last 6 away matches.
- **Price check:** 1.22 needs a 82% win rate to break even; the bookmaker's price implies 77% once its margin is removed; my own estimate after the backtest haircut is 83%; blended final estimate **80%**. Break-even price 1.25, so the edge at this morning's price is -3%.
- **Weak point:** 7 of 9 evidence lines clear the 82% break-even. Short: Union Magdalena last 10 (80%), head-to-head (78%).

### 29. UD Sanse v Rayo Ciudad Alcobendas - Over 1.5 goals @ 1.20

Tercera Federacion, Group 7 · kick-off 17:00 local · tier C - up to two evidence lines fall short of the price

- **UD Sanse:** had 2 or more goals in 21 of their last 25 (84%); 10 of the last 10 (100%); 9 of 12 home games (75%). They average 1.6 scored and 1.56 conceded per match.
- **Rayo Ciudad Alcobendas:** had 2 or more goals in 10 of their last 10 (100%); 10 of the last 10 (100%); 5 of 5 away games (100%). They average 1.6 scored and 2.3 conceded per match.
- **League base rate:** this outcome lands in 82% of 92 matches in this competition this season.
- **Goals model:** expects about 2.24 goals for UD Sanse and 1.56 for Rayo Ciudad Alcobendas (league average 3.28 per match), which gives this bet a 89% chance.
- **Form and standing:** UD Sanse are 16 of 18 in the table, last five LLDWL; Rayo Ciudad Alcobendas are 14 of 18 in the table, last five DLLLL.
- **Price check:** 1.20 needs a 83% win rate to break even; the bookmaker's price implies 76% once its margin is removed; my own estimate after the backtest haircut is 84%; blended final estimate **80%**. Break-even price 1.24, so the edge at this morning's price is -4%.
- **Weak point:** 6 of 8 evidence lines clear the 83% break-even. Short: UD Sanse at home (75%), league base rate (82%).

### 30. CD Suchitepequez v Antigua GFC - Over 1.5 goals @ 1.28

Liga Nacional · kick-off 00:05 Mon local · tier C - up to two evidence lines fall short of the price

- **CD Suchitepequez:** had 2 or more goals in 21 of their last 25 (84%); 9 of the last 10 (90%); 8 of 11 home games (73%). They average 1.32 scored and 1.88 conceded per match.
- **Antigua GFC:** had 2 or more goals in 23 of their last 25 (92%); 8 of the last 10 (80%); 11 of 12 away games (92%). They average 1.52 scored and 1.36 conceded per match.
- **League base rate:** this outcome lands in 77% of 117 matches in this competition this season.
- **Goals model:** expects about 1.39 goals for CD Suchitepequez and 1.8 for Antigua GFC (league average 2.65 per match), which gives this bet a 83% chance.
- **Form and standing:** CD Suchitepequez are 12 of 12 in the table, last five LWLDL; Antigua GFC are 1 of 12 in the table, last five WWWLW.
- **Streaks on record:** Suchitepequez's home record this season: 2-6-1. Suchitepequez haven't lost in any of their last 7 home matches. Antigua have a winning streak of 3 matches.
- **Price check:** 1.28 needs a 78% win rate to break even; the bookmaker's price implies 73% once its margin is removed; my own estimate after the backtest haircut is 81%; blended final estimate **77%**. Break-even price 1.30, so the edge at this morning's price is -1%.
- **Weak point:** 6 of 8 evidence lines clear the 78% break-even. Short: CD Suchitepequez at home (73%), league base rate (77%).

### 31. ZKS Stal Stalowa Wola v Olimpia Grudziadz - Home team over 0.5 goals @ 1.25

II Liga · kick-off 19:30 local · tier C - up to two evidence lines fall short of the price

- **ZKS Stal Stalowa Wola:** they scored at least once in 21 of their last 25 (84%); 9 of the last 10 (90%); 10 of 11 home games (91%). They average 1.64 scored and 1.52 conceded per match.
- **Olimpia Grudziadz:** they conceded at least once in 20 of their last 25 (80%); 8 of the last 10 (80%); 14 of 17 away games (82%). They average 1.8 scored and 1.48 conceded per match.
- **Head-to-head:** ZKS Stal Stalowa Wola scored at least once in 3 of the last 4 meetings (75%).
- **Goals model:** expects about 1.71 goals for ZKS Stal Stalowa Wola and 1.56 for Olimpia Grudziadz (league average 3.04 per match), which gives this bet a 82% chance.
- **Form and standing:** ZKS Stal Stalowa Wola are 13 of 18 in the table, last five LLWWW; Olimpia Grudziadz are 10 of 18 in the table, last five LLLWD.
- **Price check:** 1.25 needs a 80% win rate to break even; the bookmaker's price implies 74% once its margin is removed; my own estimate after the backtest haircut is 78%; blended final estimate **76%**. Break-even price 1.31, so the edge at this morning's price is -5%.
- **Weak point:** 7 of 8 evidence lines clear the 80% break-even. Short: head-to-head (75%).

### 32. Leixoes SC v GD Chaves - Home team over 0.5 goals @ 1.22

Liga Portugal 2 · kick-off 19:00 local · tier C - up to two evidence lines fall short of the price

- **Leixoes SC:** they scored at least once in 21 of their last 25 (84%); 7 of the last 10 (70%); 12 of 12 home games (100%). They average 1.76 scored and 1.48 conceded per match.
- **GD Chaves:** they conceded at least once in 21 of their last 25 (84%); 9 of the last 10 (90%); 12 of 13 away games (92%). They average 1.32 scored and 1.8 conceded per match.
- **Head-to-head:** Leixoes SC scored at least once in 4 of the last 6 meetings (67%).
- **Goals model:** expects about 2.44 goals for Leixoes SC and 1.37 for GD Chaves (league average 2.52 per match), which gives this bet a 91% chance.
- **Form and standing:** Leixoes SC are 12 of 18 in the table, last five DLLLL; GD Chaves are 17 of 18 in the table, last five LLWWD.
- **Streaks on record:** Leixoes haven't won in their last 5 games. Chaves's away record this season: 0-1-4. Bryan Rochez is Leixoes's top scorer with 8 goals. Andre Filipe Lopes Teixeira Rodrigues has scored 4 times for Chaves.
- **Price check:** 1.22 needs a 82% win rate to break even; the bookmaker's price implies 76% once its margin is removed; my own estimate after the backtest haircut is 82%; blended final estimate **79%**. Break-even price 1.26, so the edge at this morning's price is -3%.
- **Weak point:** 6 of 8 evidence lines clear the 82% break-even. Short: Leixoes SC last 10 (70%), head-to-head (67%).

### 33. CD Guadiana v CD Gevora - Over 1.5 goals @ 1.26

Tercera Federacion, Group 14 · kick-off 16:30 local · tier C - up to two evidence lines fall short of the price

- **CD Guadiana:** had 2 or more goals in 9 of their last 10 (90%); 9 of the last 10 (90%); 5 of 5 home games (100%). They average 0.3 scored and 2.9 conceded per match.
- **CD Gevora:** had 2 or more goals in 20 of their last 25 (80%); 9 of the last 10 (90%); 11 of 13 away games (85%). They average 1.24 scored and 1.52 conceded per match.
- **League base rate:** this outcome lands in 74% of 90 matches in this competition this season.
- **Goals model:** expects about 0.82 goals for CD Guadiana and 2.11 for CD Gevora (league average 2.62 per match), which gives this bet a 79% chance.
- **Form and standing:** CD Guadiana are 18 of 18 in the table, last five LLLLL; CD Gevora are 13 of 18 in the table, last five DLWLL.
- **Price check:** 1.26 needs a 79% win rate to break even; the bookmaker's price implies 73% once its margin is removed; my own estimate after the backtest haircut is 78%; blended final estimate **76%**. Break-even price 1.32, so the edge at this morning's price is -5%.
- **Weak point:** 6 of 8 evidence lines clear the 79% break-even. Short: league base rate (74%), goals model (79%).

### 34. Cyprus v Montenegro - Over 1.5 goals @ 1.28

UEFA Nations League · kick-off 15:00 local · tier C - up to two evidence lines fall short of the price

- **Cyprus:** had 2 or more goals in 21 of their last 25 (84%); 8 of the last 10 (80%); 11 of 12 home games (92%). They average 1.24 scored and 1.6 conceded per match.
- **Montenegro:** had 2 or more goals in 20 of their last 25 (80%); 8 of the last 10 (80%); 8 of 11 away games (73%). They average 1.28 scored and 1.56 conceded per match.
- **League base rate:** this outcome lands in 73% of 130 matches in this competition this season.
- **Goals model:** expects about 1.64 goals for Cyprus and 1.42 for Montenegro (league average 2.52 per match), which gives this bet a 81% chance.
- **Form and standing:** Cyprus are 2 of 4 in the table, last five DWWDL; Montenegro are 1 of 4 in the table, last five WDWWW.
- **Streaks on record:** Cyprus haven't won any of their last 3 games against Montenegro. Marcus Edwards is Cyprus's top scorer with 2 goals. Nikola Krstovic has scored 3 times for Montenegro. Cyprus haven't lost in their last 4 games.
- **Price check:** 1.28 needs a 78% win rate to break even; the bookmaker's price implies 75% once its margin is removed; my own estimate after the backtest haircut is 78%; blended final estimate **76%**. Break-even price 1.31, so the edge at this morning's price is -2%.
- **Weak point:** 6 of 8 evidence lines clear the 78% break-even. Short: Montenegro away (73%), league base rate (73%).

### 35. CSDC Espanol v Club Estrella Del Sur (Alejandro Korn) - Home win or draw @ 1.35

Primera C · kick-off 19:00 local · tier C - up to two evidence lines fall short of the price

- **CSDC Espanol:** they avoided defeat in 23 of their last 25 (92%); 10 of the last 10 (100%); 11 of 12 home games (92%). They average 0.72 scored and 0.28 conceded per match.
- **Club Estrella Del Sur (Alejandro Korn):** they failed to win in 16 of their last 25 (64%); 7 of the last 10 (70%); 10 of 12 away games (83%). They average 1.0 scored and 0.84 conceded per match.
- **Head-to-head:** CSDC Espanol avoided defeat in 3 of the last 3 meetings (100%).
- **Goals model:** expects about 0.84 goals for CSDC Espanol and 0.4 for Club Estrella Del Sur (Alejandro Korn) (league average 1.9 per match), which gives this bet a 84% chance.
- **Form and standing:** CSDC Espanol: last five DDWWD; Club Estrella Del Sur (Alejandro Korn) are 3 of 14 in the table, last five DWDWD.
- **Price check:** 1.35 needs a 74% win rate to break even; the bookmaker's price implies 67% once its margin is removed; my own estimate after the backtest haircut is 77%; blended final estimate **72%**. Break-even price 1.38, so the edge at this morning's price is -2%.
- **Weak point:** 5 of 7 evidence lines clear the 74% break-even. Short: Club Estrella Del Sur (Alejandro Korn) full sample (64%), Club Estrella Del Sur (Alejandro Korn) last 10 (70%).

### 36. Juventus Next Gen v Treviso FBC 1993 - 1st half under 1.5 goals @ 1.38

Serie C, Group A · kick-off 17:30 local · tier C - up to two evidence lines fall short of the price

- **Juventus Next Gen:** had 0 or 1 goals before half-time in 17 of their last 25 (68%); 8 of the last 10 (80%); 8 of 12 home games (67%). They average 1.04 scored and 1.76 conceded per match.
- **Treviso FBC 1993:** had 0 or 1 goals before half-time in 13 of their last 14 (93%); 10 of the last 10 (100%); 6 of 7 away games (86%). They average 1.04 scored and 1.12 conceded per match.
- **Goals model:** expects about 0.97 goals for Juventus Next Gen and 1.27 for Treviso FBC 1993 (league average 2.51 per match), which gives this bet a 73% chance.
- **Form and standing:** Juventus Next Gen are 18 of 20 in the table, last five LLDLD; Treviso FBC 1993 are 6 of 20 in the table, last five WLWWL.
- **Streaks on record:** Juventus Next Gen haven't won in their last 5 games. Federico Macca has more yellow cards (3) than any other player at Juventus Next Gen. Alessio Maestrelli has collected 5 for Treviso.
- **Price check:** 1.38 needs a 72% win rate to break even; the bookmaker's price implies 66% once its margin is removed; my own estimate after the backtest haircut is 74%; blended final estimate **70%**. Break-even price 1.43, so the edge at this morning's price is -4%.
- **Weak point:** 5 of 7 evidence lines clear the 72% break-even. Short: Juventus Next Gen full sample (68%), Juventus Next Gen at home (67%).

### 37. Salernitana v Catania FC - Under 3.5 goals @ 1.35

Serie C, Group C · kick-off 14:30 local · tier C - up to two evidence lines fall short of the price

- **Salernitana:** had 3 or fewer goals in 21 of their last 25 (84%); 8 of the last 10 (80%); 13 of 15 home games (87%). They average 1.4 scored and 1.2 conceded per match.
- **Catania FC:** had 3 or fewer goals in 19 of their last 25 (76%); 8 of the last 10 (80%); 10 of 13 away games (77%). They average 1.6 scored and 1.44 conceded per match.
- **League base rate:** this outcome lands in 67% of 132 matches in this competition this season.
- **Goals model:** expects about 1.48 goals for Salernitana and 1.34 for Catania FC (league average 2.77 per match), which gives this bet a 69% chance.
- **Form and standing:** Salernitana are 15 of 20 in the table, last five LDLDD; Catania FC are 3 of 20 in the table, last five WLWLW.
- **Streaks on record:** Salernitana haven't won in their last 5 games. When playing at home, Salernitana have not lost to Catania in their last 3 encounters. A year ago, Salernitana were number 2 in the table with 27 points. Now they are number 14 with 15 points.
- **Price check:** 1.35 needs a 74% win rate to break even; the bookmaker's price implies 69% once its margin is removed; my own estimate after the backtest haircut is 72%; blended final estimate **70%**. Break-even price 1.42, so the edge at this morning's price is -5%.
- **Weak point:** 6 of 8 evidence lines clear the 74% break-even. Short: league base rate (67%), goals model (69%).

### 38. Union San Felipe v Union Espanola - Under 3.5 goals @ 1.41

Primera B · kick-off 22:00 local · tier C - up to two evidence lines fall short of the price

- **Union San Felipe:** had 3 or fewer goals in 17 of their last 25 (68%); 6 of the last 10 (60%); 10 of 12 home games (83%). They average 0.6 scored and 1.8 conceded per match.
- **Union Espanola:** had 3 or fewer goals in 21 of their last 25 (84%); 10 of the last 10 (100%); 9 of 12 away games (75%). They average 1.08 scored and 1.4 conceded per match.
- **League base rate:** this outcome lands in 72% of 233 matches in this competition this season.
- **Goals model:** expects about 0.83 goals for Union San Felipe and 1.23 for Union Espanola (league average 2.64 per match), which gives this bet a 85% chance.
- **Form and standing:** Union San Felipe are 15 of 16 in the table, last five LDLLL; Union Espanola are 9 of 16 in the table, last five LWLLD.
- **Streaks on record:** San Felipe haven't won in their last 10 games. San Felipe's home record this season: 3-6-5. San Felipe have played 9 home matches in a row without winning.
- **Price check:** 1.41 needs a 71% win rate to break even; the bookmaker's price implies 66% once its margin is removed; my own estimate after the backtest haircut is 77%; blended final estimate **72%**. Break-even price 1.40, so the edge at this morning's price is +1%.
- **Weak point:** 6 of 8 evidence lines clear the 71% break-even. Short: Union San Felipe full sample (68%), Union San Felipe last 10 (60%).

### 39. Guidonia Montecelio 1937 FC v AS Ostiamare - Under 3.5 goals @ 1.35

Serie C, Group B · kick-off 14:30 local · tier C - up to two evidence lines fall short of the price

- **Guidonia Montecelio 1937 FC:** had 3 or fewer goals in 22 of their last 25 (88%); 9 of the last 10 (90%); 10 of 12 home games (83%). They average 1.04 scored and 1.16 conceded per match.
- **AS Ostiamare:** had 3 or fewer goals in 18 of their last 25 (72%); 8 of the last 10 (80%); 8 of 14 away games (57%). They average 1.04 scored and 1.56 conceded per match.
- **League base rate:** this outcome lands in 75% of 134 matches in this competition this season.
- **Goals model:** expects about 1.45 goals for Guidonia Montecelio 1937 FC and 0.86 for AS Ostiamare (league average 2.58 per match), which gives this bet a 80% chance.
- **Form and standing:** Guidonia Montecelio 1937 FC are 8 of 20 in the table, last five WDLWD; AS Ostiamare are 19 of 20 in the table, last five LLLLD.
- **Streaks on record:** Ostiamare haven't won in their last 7 games. Ostiamare haven't won any of their last 3 games against Guidonia Montecelio. When playing at home, Guidonia Montecelio have not lost to Ostiamare in their last 3 encounters.
- **Price check:** 1.35 needs a 74% win rate to break even; the bookmaker's price implies 69% once its margin is removed; my own estimate after the backtest haircut is 77%; blended final estimate **73%**. Break-even price 1.37, so the edge at this morning's price is -2%.
- **Weak point:** 6 of 8 evidence lines clear the 74% break-even. Short: AS Ostiamare full sample (72%), AS Ostiamare away (57%).

### 40. Deportivo San Pedro v CD Marquense - 1st half under 1.5 goals @ 1.39

Liga Nacional · kick-off 22:00 local · tier C - up to two evidence lines fall short of the price

- **Deportivo San Pedro:** had 0 or 1 goals before half-time in 14 of their last 19 (74%); 8 of the last 10 (80%); 6 of 9 home games (67%). They average 1.2 scored and 0.96 conceded per match.
- **CD Marquense:** had 0 or 1 goals before half-time in 18 of their last 25 (72%); 10 of the last 10 (100%); 8 of 12 away games (67%). They average 0.96 scored and 1.4 conceded per match.
- **Goals model:** expects about 1.36 goals for Deportivo San Pedro and 0.77 for CD Marquense (league average 2.65 per match), which gives this bet a 75% chance.
- **Form and standing:** Deportivo San Pedro are 6 of 12 in the table, last five LWLDL; CD Marquense are 10 of 12 in the table, last five LLDLW.
- **Streaks on record:** Marquense haven't won in their last 4 games. Deportivo San Pedro's home record this season: 7-2-0. Deportivo San Pedro haven't lost in any of their last 19 home matches.
- **Price check:** 1.39 needs a 72% win rate to break even; the bookmaker's price implies 66% once its margin is removed; my own estimate after the backtest haircut is 71%; blended final estimate **68%**. Break-even price 1.46, so the edge at this morning's price is -5%.
- **Weak point:** 5 of 7 evidence lines clear the 72% break-even. Short: Deportivo San Pedro at home (67%), CD Marquense away (67%).
