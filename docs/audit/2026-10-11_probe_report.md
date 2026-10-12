# ORACLE settlement + 2026-10-11 performance probe

Snapshot of scores: **2026-10-11T18:24:23Z** (factsCenter fetch). Everything below is re-runnable:
`bash .tmp/probe_2026-10-11/refresh.sh` then `python .tmp/probe_2026-10-11/final_tables.py`, `analyze6.py`, `build_results_json.py` (the `findings_ranked` / `fixes` / `verification` keys of results.json were added by hand afterwards; the script regenerates only the numbers).
Machine-readable numbers: `.tmp/probe_2026-10-11/results.json`. No git, no deploy, no Telegram, live checkout read-only.

Plain-English glosses used below: **fair** = the bookmaker's own price with the margin (vig) removed, i.e. what the market thinks the chance is.
**p** = the probability ORACLE's engine ships (after its recalibration). **p_raw** = the engine's probability before recalibration.
**Brier** = mean squared error of a probability forecast (lower is better); **Brier skill** = 1 - Brier(ORACLE)/Brier(market), negative means the market was the better forecaster.
**Push** = stake returned (e.g. Asian Handicap lands exactly on the line). **CLV** = price taken / closing price - 1 (positive = beat the closing line).

## 0. Bottom line

1. **No grading or mapping bug explains today.** Every pick's booked selection (`book_as`) was re-graded with an independent grader keyed on the booked market/selection/line for 8,070 finished-fixture candidate rows (3,580 on 10-11, 4,490 on the 10-09 replay): it agrees with the repo grader on every row after one fix; before it the only disagreements were in one family (`Draw Or Over X.5 - No`, an unshippable market; 10 of the 23 such rows on the first 10-11 pass), which exposed a real grading bug, now fixed. Scores were cross-checked FT+HT against Sportradar gismo for 199/199 events carrying a pick or slip leg: 0 disagreements. Home/away names: 0 swaps in 2,223 events. Bound SportyBet market/outcome == `bookAs` for 125/125 booking legs (123 are the fixture's own pick; 2 are the GOALS slip's alternative candidate for that fixture, by design). Odds are not stale: booked live price vs engine price +0.9% on average, pick CLV vs the pre-kickoff capture is -0.45% mean (n=69).
2. **The singles were roughly a coin-flip, exactly as the market priced them, not as ORACLE priced them.** At the snapshot 24W-21L-5P settled (decisive hit rate 53.3%); ORACLE's own probabilities promised 60.9% while the market-fair expectation was 49.3%. The gap between "promised" and "fair" (+11.6 pts, the engine's claimed edge) did not materialise on 10-09 (replay: -0.4 pts) or 10-11 so far (+4.0 pts, standard error 7.4 pts).
3. **All five 10-11 slips are already dead** (by about 16:00Z; BANKERS lost at AE Kifisia's 2H Draw-or-Away, kickoff 14:00Z). They were 21-39-leg accumulators whose joint hit chance at the market's own fair prices is 8e-8 (GOALRICH) down to 2e-13 (FULL) (ORACLE's own p-product said 1e-5..1e-9); the owner's perception of "performed badly" is dominated by this, not by the singles.
4. **Root cause is a METHOD problem, high confidence, not a code bug**: across every scored candidate of 305 finished fixtures on two independent days, the model adds no information beyond the market (logit weight on p_raw -0.01, 95% CI [-0.35, +0.28]; weight on the market price +0.98). The picks are the candidates where the model most disagrees with the market, so they are noise-selected and realise at the market's rate (flat ROI -5.2% on 117 graded picks, vs -6.8% for ALL candidates = the book margin).
5. **Three concrete method defects measured** (details section 3): Asian-Handicap "plus-line" side systematically over-rated; recalibration shrinks toward 0.5 instead of toward the market (class R: +6 to +7 pts too high below fair 0.5, -6 pts too low above 0.6); the "most green groups first" ranking key selects the worst bucket (3 green groups: -3.1 pts vs fair, ROI -15.9%).
6. **Two real bugs found and fixed outside the method** (grading draw-or-over; Both-Halves-Under-1.5-No wrongly dropped from every booked slip as an "Under leg") plus one latent crash (results fallback scraper could not even import).

## 1. Settlement tables

### 1a. 2026-10-09

| Population | Rows | W / L / push | Notes |
|---|---|---|---|
| **Old engine, live board (3 board + 36 supported rows)** | 39 | 31 / 6 / 1 (+1 ungraded) | hit 83.8% vs shipped p 77.3% / fair 77.1%; Brier 0.1506 vs market 0.1511 (it claimed ~no edge: supported tier). Ungraded: Belgium v Poland "Match Result" (grader has no `match_result` rule, score 1-0). CLV (TS ledger) -0.57% on 33 matched. |
| Old engine booked tickets | | | **Full Board / Goals Only (R8HEV6, 2 legs @2.40): WON 2/2.** **Supported (RR16M3, 14 of 21 legs booked @16.0): LOST** 9W/4L/1P (Kapfenberger 0-1, Braunschweig 1-0, Arsenal Dzerzhinsk 0-1, Rostov 1-0 all failed Over 1.5/2; Moreirense Over 1 pushed 0-1). |
| Directive-session codes (`my_codes.json`, 65 distinct legs) | 65 | 33 / 29 / 3 | hit 53.2% decisive. **BANKERS Q24CQ2 (6): 3W-3L LOST. GOALS Q8V7TY (16): 9W-6L-1V LOST. GOALRICH LCW646 (14): 7-7 LOST. ACCA39 WT6KZ9 (39): 20W-17L-2V LOST. FULL TCQK8S (65): 33W-29L-3V LOST.** Settled with the independent grader on book_as-equivalent names (cat/side). |
| New method (replay `e16_norm`, not delivered) | 76 picks | 34 / 38 / 4 | hit 47.2%; Brier 0.2646 vs market 0.2435 (skill -0.087, n=72); claimed edge +11.7 pts, realised -0.4 pts; flat ROI -7.2%. Board-39 subset: Brier 0.2867 vs 0.2540, ROI -13.2%. Slips (pre-booking membership, **not booked**): BANKERS 2W-4L, GOALS 17-22, GOALRICH 15-17-2V, ACCA39 16-22-1V, FULL 30-30-4V; all lost. No closing odds existed on 10-09 so CLV n/a. |

### 1b. 2026-10-10

No `method_2026-10-10.json` exists anywhere on disk: the new engine did not run on 10-10. Only the old engine's board (all 39 rows are the zero-stake "supported" tier, 33 of them Over 1.5/2.0 goals).

| Population | Rows | W / L / void | Notes |
|---|---|---|---|
| Old engine live board | 39 | 27 / 11 / 1 | hit 71.1% vs shipped p 75.8% / fair 75.7%; Brier 0.2087 vs market 0.2071. **Rayo Vallecano v Athletic Bilbao was ABANDONED at 31:20 (void).** Paderborn v Stuttgart corners graded from gismo (7+5 = 12 > 7.5: W). CLV (TS ledger) -0.33% on 35 matched. |
| Booked ticket | | | **Supported (VKZZ8T), 21 of 23 legs @168.8: LOST** 14W/5L/1V. Losing legs: Union Berlin 1-0 (Over 2), Middlesbrough 1-0, Preston 0-1, Kyoto 0-1, Alanyaspor 0-0 (all Over 1.5). |
| Ad-hoc codes | | | `booking_{manual,manual2,manual3,f39,low40,q39,q39b,top50,u160,eve39,eve39b}_2026-10-10.json` are interactive owner/agent codes, not ORACLE board output; not settled. |

### 1c. 2026-10-11 (partial: 2026-10-11T18:24:23Z)

Picks: 91 (STRONG 91, SUPPORTED 0). Settled 50: **24W / 21L / 5 push**; 41 open (14 in play, 27 not yet played/ended-without-score). Board-39: 14W / 9L / 2P (hit 60.9%, flat ROI +18.5%, n=23: pure noise at this n).
All picks: decisive hit 53.3% (24/45) vs model p 60.9% vs fair 49.3%; expected wins under model 27.4 (P(<=24) = 0.18), under fair 22.2 (P(<=24) = 0.76).
Brier 0.2383 vs market 0.2332: **Brier skill -0.022** (market better). Claimed edge +11.6 pts, realised +4.0 pts (SE 7.4). Flat-stake ROI -1.4% (graded picks). CLV (Python pre-kickoff capture, n=69 picks): mean -0.45%, median 0, 35% beat the close.
**The TS `clv_ledger_2026-10-11.json` (+10.74% mean, 10 matched of 33) is unusable**: its closing quotes contradict the pre-kickoff capture (Egersunds Away O/U 1.5: ledger 1.13 vs capture 2.55; Sandnes Away O/U 2.5: 1.35 vs 2.20; Cajamarca BH-U1.5-No: 4.10 vs 1.40) and 23 of 33 markets are "unresolvable" (every AH, 2H DC, Goal Bounds). Not touched (TS, out of scope), flagged below.

**Slips as booked** (`booking_2026-10-11.json`):

| Slip | Code | Legs | Odds | W / L / void / open | Joint hit chance: ORACLE p-product / market fair | Status |
|---|---|---|---|---|---|---|
| BANKERS | KQPE6F | 5 | 6.98 | 2 / 1 / 0 / 2 | 28.8% / 10.4% | **LOST** (AE Kifisia 2-0, 2H Draw-or-Away) |
| GOALS | RYDYQA | 28 | 6.9e8 | 11 / 7 / 0 / 10 | 1.3e-7 / 2.1e-10 | **LOST** |
| GOALRICH | PRRQDE | 21 | 3.4e6 | 8 / 5 / 2 / 6 | 1.0e-5 / 8.0e-8 | **LOST** |
| ACCA39 | L4540T | 32 | 4.1e9 | 12 / 7 / 2 / 11 | 5.3e-8 / 3.1e-11 | **LOST** |
| FULL | X4MY53 | 39 | 4.3e11 | 12 / 9 / 2 / 16 | 1.4e-9 / 1.8e-13 | **LOST** |

The ticket JSON prints `hitProbModel` 0.0 and "EV" of +1.03 (BANKERS) / +37x to +7,612x (long four): products of the overconfident p across 21-39 legs; they mean nothing.

**Settled picks** (kickoff UTC, fixture, selection, odds, p, fair, FT score, result):

| KO | Fixture | Pick | Odds | p | fair | Score | Res |
|---|---|---|---|---|---|---|---|
| 13:40 | Al-Fayha FC v Al-Riyadh SC | Home O/U Over 1.5 | 2.1 | 0.55 | 0.44 | 1-1 | L |
| 14:00 | El Qanah FC v Al Masry Club | 2nd Half - Double Chance Home or Draw | 1.58 | 0.71 | 0.58 | 1-1 | L |
| 14:00 | AE Kifisia FC v Panaitolikos Agrinio | 2nd Half - Double Chance Draw or Away | 1.55 | 0.74 | 0.59 | 2-0 | L |
| 14:00 | POT Iraklis v APO Levadiakos FC | 2nd Half - Double Chance Home or Draw | 1.3 | 0.88 | 0.73 | 2-0 | W |
| 14:00 | Patro Eisden Maasmechele v Jong KRC Genk | Over/Under Over 3.5 | 2.4 | 0.51 | 0.38 | 1-0 | L |
| 14:00 | Hammarby Talang FF v Enkopings SK | AH Away (+1.5) | 1.88 | 0.63 | 0.50 | 0-1 | W |
| 14:00 | Nd Slovan v NK Bistrica Slovenska Bi | AH Home (+0.5) | 1.7 | 0.65 | 0.54 | 1-1 | W |
| 14:00 | SV Babelsberg v 1. FC Lokomotive Leipzig | Draw No Bet Home | 2.15 | 0.52 | 0.42 | 0-0 | P |
| 14:00 | FC Differdange 03 v Residence Walferdange | AH Away (+2.5) | 1.57 | 0.74 | 0.60 | 6-0 | L |
| 14:00 | RFC Union Luxembourg v Atert Bissen | Home O/U Over 1.5 | 1.92 | 0.58 | 0.48 | 2-2 | W |
| 14:00 | Skala IF v NSI Runavik | AH Home (+0.5) | 2.45 | 0.51 | 0.37 | 1-2 | L |
| 14:00 | Svitavy v Vysoke Myto | Over/Under Over 3.5 | 2.1 | 0.57 | 0.43 | 3-5 | W |
| 14:00 | FK Brodarac v Mladost Lucani | Over/Under Over 2.5 | 1.48 | 0.77 | 0.63 | 4-6 | W |
| 14:15 | Real Sociedad v RC Deportivo de A Coruna | AH Away (+1) | 1.79 | 0.68 | 0.54 | 3-2 | P |
| 14:30 | BK Hacken v Orgryte IS | AH Away (+1.5) | 2.05 | 0.54 | 0.46 | 3-0 | L |
| 14:30 | FC St. Gallen 1879 v Lausanne-Sport | AH Away (+1) | 2.2 | 0.53 | 0.42 | 1-0 | P |
| 14:30 | Pontevedra CF v Merida AD | Both Halves Under 1.5 No | 1.6 | 0.70 | 0.58 | 1-2 | W |
| 14:30 | Alemannia Aachen v FC Viktoria Cologne | Draw No Bet Away | 2.1 | 0.56 | 0.44 | 2-5 | W |
| 14:30 | Safa v Turan Tovuz | AH Home (+1) | 1.99 | 0.61 | 0.47 | 0-1 | P |
| 14:30 | 1º de Maio de Benguela v FC Bravos do Maquis | AH Away (+0.5) | 1.55 | 0.69 | 0.60 | 2-2 | W |
| 14:30 | FC Luanda v Recreativo Do Libolo | Home O/U Over 1.5 | 2.35 | 0.51 | 0.37 | 1-2 | L |
| 14:45 | Excelsior Rotterdam v FC Groningen | Over/Under Over 3.5 | 2.35 | 0.50 | 0.41 | 1-5 | W |
| 15:00 | IK Start v HamKam | Over/Under Over 3 | 2.0 | 0.58 | 0.48 | 2-4 | W |
| 15:00 | Abia Warriors FC v Rivers United FC | AH Away (+0.5) | 1.64 | 0.66 | 0.57 | 0-0 | W |
| 15:00 | Barau FC v Enugu Rangers Internatio | Away O/U Over 0.5 | 1.75 | 0.64 | 0.53 | 2-2 | W |
| 15:00 | Plateau United v Kano Pillars FC | Away O/U Over 0.5 | 2.03 | 0.55 | 0.45 | 4-0 | L |
| 15:00 | Sporting Lagos FC v Bendel Insurance FC | Over/Under Over 2.5 | 2.31 | 0.52 | 0.39 | 2-1 | W |
| 15:00 | AFK Csikszereda Miercure v CS Universitatea Craiova | Both Halves Under 1.5 No | 1.41 | 0.78 | 0.68 | 0-1 | L |
| 15:00 | Egersunds IK v Hoedd IL | Away O/U Over 1.5 | 2.5 | 0.51 | 0.36 | 3-1 | L |
| 15:00 | Sandnes Ulf v FK Haugesund | Away O/U Over 2.5 | 2.15 | 0.50 | 0.43 | 1-1 | L |
| 15:00 | FK Partizan Belgrade v FK Novi Pazar | AH Away (+0.5) | 2.45 | 0.52 | 0.38 | 1-0 | L |
| 15:00 | Racing Club Villalbes v CD Estradense | Over/Under Over 2.5 | 2.2 | 0.51 | 0.42 | 1-2 | W |
| 15:00 | Palencia CF v Salamanca CF Uds B | Home O/U Over 1.5 | 1.92 | 0.58 | 0.47 | 5-1 | W |
| 15:00 | Karela United FC v Dreams FC | Away O/U Over 0.5 | 1.94 | 0.56 | 0.48 | 1-0 | L |
| 15:00 | Medeama SC v Heart of Lions | Away O/U Over 0.5 | 2.16 | 0.56 | 0.42 | 3-1 | W |
| 15:00 | Young Apostles FC v Aduana FC | Away O/U Over 0.5 | 1.62 | 0.68 | 0.58 | 1-0 | L |
| 15:00 | Atletico San Luis v Santos Laguna U21 | AH Home (-0.5) | 2.25 | 0.52 | 0.39 | 2-2 | L |
| 15:00 | Universidad Nacional v Cruz Azul | Over/Under Over 1.5 | 1.27 | 0.85 | 0.75 | 2-1 | W |
| 15:15 | Rennes v AJ Auxerre | AH Away (+1) | 2.25 | 0.57 | 0.42 | 4-1 | L |
| 15:30 | CF Jaraiz v CD Cabeza Del Buey | Draw No Bet Away | 2.3 | 0.51 | 0.38 | 0-0 | P |
| 15:30 | NK Brinje Grosuplje v NK Maribor | AH Home (+0.5) | 2.15 | 0.52 | 0.43 | 1-2 | L |
| 16:00 | Sassuolo v AC Milan | Over/Under Over 3 | 2.05 | 0.56 | 0.47 | 1-1 | L |
| 16:00 | Besiktas Istanbul v Kocaelispor | AH Away (+2.5) | 1.49 | 0.79 | 0.65 | 2-1 | W |
| 16:00 | Sparta Prague v FK Pardubice | AH Away (+1) | 2.3 | 0.51 | 0.40 | 2-0 | L |
| 16:00 | CD Toledo Sad v CD Huracan de Balazote | Away O/U Over 0.5 | 2.35 | 0.51 | 0.39 | 3-1 | W |
| 16:00 | CF Motril v Atletico Porcuna CF | Away O/U Over 0.5 | 2.03 | 0.57 | 0.45 | 1-1 | W |
| 16:00 | FC Chertanovo Moscow v Baltika-Bfu Kaliningrad | AH Home (-0.5) | 1.99 | 0.58 | 0.46 | 1-0 | W |
| 16:00 | FC Prishtina v KF Dukagjini | AH Home (-0.5) | 1.82 | 0.62 | 0.50 | 0-0 | L |
| 16:15 | Tofta Itrottarfelag B68 v Vikingur Gota | AH Home (+1.5) | 1.68 | 0.67 | 0.56 | 1-2 | W |
| 16:30 | Vllaznia Shkoder v FC Dinamo City | Home Team Or Over Home or Over 2.5 | 1.62 | 0.66 | 0.57 | 1-0 | W |

Atletico San Luis v Santos Laguna U21 went to penalties: graded on the 90-minute 2-2 (AH Home -0.5 lost). NK Gosk Gabela v NK Jedinstvo Bihac (Away Over 0.5) is "Ended" in both the SportyBet and Sportradar feeds but neither publishes a score yet; `tools/scrape_match_results.py` (fixed, see section 4) found no consensus either. Left open.

**Hit rate by group** (settled picks only; "open" = not yet decided; sample sizes are tiny, read as direction not proof):

### by market type
| group | picks | W/L/push | hit W/(W+L) | mean p | mean fair | open |
|---|---|---|---|---|---|---|
| Asian Handicap | 36 | 7/9/3 | 0.44 (n=16) | 0.607 | 0.488 | 17 |
| Match Over/Under | 11 | 3/2/0 | 0.60 (n=5) | 0.542 | 0.433 | 6 |
| Team Over 0.5 (Goal Bounds 1-3+) | 10 | 4/3/0 | 0.57 (n=7) | 0.582 | 0.472 | 3 |
| Team total Over 1.5/2.5 | 7 | 2/4/0 | 0.33 (n=6) | 0.541 | 0.425 | 1 |
| Match Over 1.5/2.5 (Goal Bounds) | 7 | 4/0/0 | 1.00 (n=4) | 0.661 | 0.548 | 3 |
| 2H Double Chance | 6 | 1/2/0 | 0.33 (n=3) | 0.775 | 0.634 | 3 |
| Draw No Bet | 5 | 1/0/2 | 1.00 (n=1) | 0.563 | 0.444 | 2 |
| Both Halves U1.5 No | 4 | 1/1/0 | 0.50 (n=2) | 0.738 | 0.628 | 2 |
| 2H 1X2 Draw | 2 | 0/0/0 | n/a | n/a | n/a | 2 |
| 1X2 | 1 | 0/0/0 | n/a | n/a | n/a | 1 |
| Home or Over 2.5 | 1 | 1/0/0 | 1.00 (n=1) | 0.662 | 0.571 | 0 |
| Double Chance | 1 | 0/0/0 | n/a | n/a | n/a | 1 |

### senior vs thin
| group | picks | W/L/push | hit W/(W+L) | mean p | mean fair | open |
|---|---|---|---|---|---|---|
| senior | 85 | 21/19/5 | 0.53 (n=40) | 0.605 | 0.489 | 40 |
| thin/non-senior | 6 | 3/2/0 | 0.60 (n=5) | 0.644 | 0.524 | 1 |

### goal-rich label
| group | picks | W/L/push | hit W/(W+L) | mean p | mean fair | open |
|---|---|---|---|---|---|---|
| not goal-rich | 66 | 14/15/2 | 0.48 (n=29) | 0.620 | 0.504 | 35 |
| goal-rich | 25 | 10/6/3 | 0.62 (n=16) | 0.589 | 0.474 | 6 |

### pivot vs direct
| group | picks | W/L/push | hit W/(W+L) | mean p | mean fair | open |
|---|---|---|---|---|---|---|
| direct | 82 | 23/19/4 | 0.55 (n=42) | 0.609 | 0.493 | 36 |
| pivot | 9 | 1/2/1 | 0.33 (n=3) | 0.608 | 0.500 | 5 |

### by green groups
| group | picks | W/L/push | hit W/(W+L) | mean p | mean fair | open |
|---|---|---|---|---|---|---|
| 3 green groups | 53 | 16/14/2 | 0.53 (n=30) | 0.587 | 0.470 | 21 |
| 2 green groups | 36 | 8/7/3 | 0.53 (n=15) | 0.655 | 0.539 | 18 |
| 4 green groups | 2 | 0/0/0 | n/a | n/a | n/a | 2 |

### by odds band
| group | picks | W/L/push | hit W/(W+L) | mean p | mean fair | open |
|---|---|---|---|---|---|---|
| 2.0-2.29 | 36 | 6/8/2 | 0.43 (n=14) | 0.547 | 0.438 | 20 |
| 1.6-1.99 | 28 | 10/3/2 | 0.77 (n=13) | 0.632 | 0.524 | 13 |
| <1.6 | 15 | 5/4/0 | 0.56 (n=9) | 0.771 | 0.645 | 6 |
| >=2.3 | 12 | 3/6/1 | 0.33 (n=9) | 0.512 | 0.383 | 2 |

### board membership
| group | picks | W/L/push | hit W/(W+L) | mean p | mean fair | open |
|---|---|---|---|---|---|---|
| off board | 52 | 10/12/3 | 0.45 (n=22) | 0.626 | 0.511 | 27 |
| on board (39) | 39 | 14/9/2 | 0.61 (n=23) | 0.593 | 0.477 | 14 |

### kickoff status
| group | picks | W/L/push | hit W/(W+L) | mean p | mean fair | open |
|---|---|---|---|---|---|---|
| finished | 50 | 24/20/5 | 0.55 (n=44) | 0.611 | 0.496 | 1 |
| not started | 26 | 0/0/0 | n/a | n/a | n/a | 26 |
| in play | 14 | 0/0/0 | n/a | n/a | n/a | 14 |
| finished (pens) | 1 | 0/1/0 | 0.00 (n=1) | 0.517 | 0.389 | 0 |

### recalibration class
| group | picks | W/L/push | hit W/(W+L) | mean p | mean fair | open |
|---|---|---|---|---|---|---|
| R | 43 | 8/9/5 | 0.47 (n=17) | 0.605 | 0.486 | 21 |
| G | 36 | 14/9/0 | 0.61 (n=23) | 0.580 | 0.469 | 13 |
| H | 12 | 2/3/0 | 0.40 (n=5) | 0.760 | 0.631 | 7 |

Reading: AH is 36 of 91 picks (30 of them receive a PLUS line) and is 7W-9L-3P; the best-looking bucket (odds 1.6-1.99, 10W-3L) and the worst (>= 2.3, 3W-6L) are what a model that over-rates long prices and a market that does not would produce, but n is 9-13 per cell. Senior-vs-thin, pivot-vs-direct and goal-rich cells have n<20 each: no inference.

## 2. Grading-rule spot checks (hand-verified against real scores)

Two implementations were compared over full grids: the repo grader (`tools/settlement/grading.py::grade_leg`, market-type vocabulary) and an independent grader keyed on SportyBet market/specifier/selection (`.tmp/probe_2026-10-11/indep_grade.py`). AH lines +-0.25..3.5 (both sides, 0-6 x 0-6 goals) = 1,960 cells and totals lines 0.5..4.5 incl. quarter lines = 1,176 cells: **0 disagreements**. Then the same comparison on every real candidate that has a result: 8,070 rows (3,580 on 10-11 + 4,490 on the 10-09 replay), all families, **0 disagreements after the fix** (before it: 10 disagreements in 23 `Draw Or Over X.5 - No` rows, none elsewhere).

```
AH grid: cells 1960 disagreements 0 []
Totals grid: cells 1176 disagreements 0 []
  over225            1-1 -> half-loss | Over 2.25 at exactly 2 goals -> half-loss (the 2.0 half pushes, the 2.5 half loses)
  over275            2-1 -> half-win  | Over 2.75 at 3 goals -> half-win
  under225           1-1 -> half-win  | Under 2.25 at 2 goals -> half-win
  ah_home_minus025   0-0 -> half-loss | Home -0.25 at 0-0 -> half-loss
  ah_home_minus075   1-0 -> half-win  | Home -0.75 won by 1 -> half-win
  ah_away_plus075    1-0 -> half-loss | Away +0.75 lost by 1 -> half-loss
  ah_away_plus1      3-2 -> push      | Real Sociedad 3-2 Depor: Away +1 -> push (the pick settled P)
  ah_away_plus15     0-1 -> win       | Hammarby 0-1 Enkopings: Away +1.5 -> win
  ah_home_minus05    2-2 -> loss      | Atletico San Luis regulation 2-2 (pens ignored): Home -0.5 -> loss
  ah_home_plus05     1-1 -> win       | Nd Slovan 1-1: Home +0.5 -> win
--- WEH / BH / GB / 2H markets on real scores ---
  bh_under15_no      -> win       | Pontevedra-Merida 1-2 (HT 0-1): 2H had 2 goals -> BH U1.5 No wins
  bh_under15_no      -> loss      | Csikszereda-Craiova 0-1 (HT 0-0): 1H 0, 2H 1 -> both under 1.5 -> No loses
  gb_match_3_5       -> win       | Brodarac-Lucani 4-6 (10 goals): Goal Bounds 3-5+ is open ended -> win
  gb_match_3_5       -> loss      | Goal Bounds 3-5+ at 2 goals -> loss
  gb_away_1_3        -> loss      | Plateau-Kano 4-0: Goal Bounds Away 1-3+ (away >=1) -> loss
  gb_away_1_3        -> win       | Barau-Enugu 2-2: Goal Bounds Away 1-3+ -> win
  sh_dc_x2           -> loss      | AE Kifisia 2-0 (HT 1-0): 2H 1-0 -> 2H Draw-or-Away loses
  sh_dc_1x           -> loss      | El Qanah 1-1 (HT 1-0): 2H 0-1 -> 2H Home-or-Draw loses
  sh_dc_1x           -> win       | POT Iraklis 2-0 (HT 0-0): 2H 2-0 -> 2H Home-or-Draw wins
  sh_draw            -> loss      | Sochaux 1-1 (HT 1-0): 2H 0-1 -> 2H Draw loses
  weh_home           -> win       | Turkiye-Slovenia 3-3 (HT 2-0): home led the 1H -> Win Either Half (home) wins
  weh_away           -> loss      | IFK Goteborg-Vasteraas 1-0 (HT 1-0): away never led a half -> Win Either Half (away) loses
  weh_away           -> win       | synthetic: away led the 1H 0-1 although home won the 2H 2-0 -> Win Either Half (away) wins
```

Real-score examples done by hand (all match the grader): Win Either Half (home) = Turkiye 3-3 (HT 2-0, home led the 1H) W; Both Halves Under 1.5 **No** = at least one half has 2+ goals: Pontevedra 1-2 (HT 0-1, 2H had 2) W, Csikszereda 0-1 (HT 0-0) L; Goal Bounds `3-5+` is open-ended: Brodarac 4-6 (10 goals) W (the SportyBet price 1.82 vs Over 2.5 1.86 confirms it is the Over 2.5 complement of `0-2`); Goal Bounds-Away `1-3+` = away scored >= 1: Plateau 4-0 L, Barau 2-2 W; AH: Real Sociedad 3-2 Depor, Away +1 -> push; Hammarby 0-1 Enkopings Away +1.5 W; Skala 1-2 Home +0.5 L; 2H Double Chance: El Qanah 1-1 (2H 0-1) Home-or-Draw L, POT Iraklis 2-0 (2H 2-0) Home-or-Draw W, AE Kifisia 2-0 (2H 1-0) Draw-or-Away L; 2H Draw: Sochaux 1-1 (HT 1-0, 2H 0-1) L. (In the grid above the Win-Either-Half rows use the contract names `weh_home` / `weh_away`.) A legacy-vocabulary note: `grade_leg("home_either_half")` still means "led at HT or won" (legacy), the directive path maps Win Either Half to `weh_home/weh_away` first, so no live row is affected.

## 3. Root-cause findings, ranked by evidence

Confidence = how sure I am that the item is real AND explains the gap. One day is small; items 1-4 rest on the learning-loop pooling of two independent days (10-09 replay + 10-11): 305 fixtures, 7,753 graded candidate rows, bootstrap resampled by fixture so the within-fixture correlation is respected.

**F1. The model has no measurable information beyond the market; picks are selected on that noise (METHOD; confidence high).**
- Logistic regression over all candidates: logit(y) = a + b1*logit(p_raw) + b2*logit(fair): b1 = -0.013 (95% CI -0.35..+0.28), b2 = +0.978. By day: 10-09 b1 = -0.05 [-0.49, +0.37], 10-11 b1 = +0.04 [-0.46, +0.51]. The engine's effective weight on the model inside the gate is 0.5 x 0.66 = 0.33 (Benter alpha 0.5, class-R recalibration b 0.66), which sits at the very top of the interval.
- Candidates binned by (p - fair): the bin the picks live in (+8..+15 pts, 111 of 117 graded picks) realises y = 0.427 vs fair 0.406 vs p 0.515 (n=1,096); the bin of candidates where the model is BELOW the market realises y = 0.628-0.636 vs fair 0.605-0.646. Realised follows fair, not p, in every bin.
- Brier: p 0.2362, p_raw 0.2393, market 0.2294: skill -0.030. Flat ROI of ALL candidates -6.8% (cluster CI -7.8..-5.8%) = the book margin.
- Picks: 117 graded (10-09 replay 72 + 10-11 45): hit 49.6% vs p 59.9% vs fair 48.3%; flat ROI -5.2%.
- Bad luck vs bug: observed 24 wins in 45 decisive picks is a 1-sigma-ish shortfall against the model (P(X<=24) = 0.18) and exactly on target for the market (0.76). It is "no edge", not "unlucky", and not a bug.

**F2. Asian-Handicap plus-lines are systematically over-rated by the model (METHOD; confidence medium-high).** For the side RECEIVING a handicap the model is above the market on every rung (p_raw - fair: +0.5 line +1.8 pts, +1.0 line +4.7, +1.5 line +5.3; pooled +3.6 pts, CI [+2.5, +4.7], excludes 0). Realised y - fair is negative (+0.5: -1.6, +1.0: -8.3, +1.5: -4.6; pooled -3.5 pts, CI [-8.4, +1.1]); flat ROI -12.1% (n=665). The mirror side (giving -x) has p_raw - fair -4.2 pts and realised +3.2 pts. The two sides are the same bets seen from opposite ends, so this is ONE finding, not two; the direction is consistent on both days but only the model-bias half is statistically firm. It matters because AH is 36/91 (40%) of today's picks and 30 of those receive a plus line (pivoted Unders land here by design). Picks so far: AH 7W-9L-3P today; AH plus-line picks 14W-18L (10-09 replay 8-11, today 6-7 with 3 pushes and 14 open).

**F3. Recalibration shrinks toward 0.5, not toward the market (METHOD; confidence medium-high).** `recalibration` is logit(p) = b*logit(p_raw), a = 0, b = 0.66 (R), 0.68 (G), 0.84 (H). A market price of 0.30 with zero model information maps to p = 0.364 (+6 pts); 0.70 maps to 0.636 (-6 pts). Measured vs outcomes, p - y by market-fair band (cluster 95% CI): class R fair<0.4 **+6.7 pts** [+3.3, +9.9] (n=861), 0.4-0.5 **+5.6** [+2.1, +9.0] (n=636), >=0.6 **-6.3** [-8.4, -4.1] (n=1,460); in the same bands the market's own fair is off by -0.5, +2.7 and -0.4 pts, and un-recalibrated p_raw by +2.1, +3.6, -2.1 pts. So for class R the recalibration made calibration worse. Class G shows the same shape smaller (+3.3, +3.5, -4.2). It inflates long-odds candidates (e.g. the 2nd-Half-1X2-Draw family: p 0.408 vs fair 0.337 vs realised 0.373, n=217). Share of today's 91-pick mean gap that is pure artifact is only 5.6% (0.65 of 11.7 pts; 2.8 pts for the 37 picks with fair<0.45), so it is a bias to fix, not the main driver.

**F4. The "most green groups first" ranking key picks the worst bucket (METHOD; confidence medium).** Candidates (selectable, unrestricted): 0 green groups y-fair -0.8 pts, 1: +0.8, 2: +0.1, **3: -3.1 pts [-9.6, +2.6], ROI -15.9% [-30.2, -2.4] (n=663)** vs all-candidates ROI -6.8%. The families (Season, Recent5, Table, H2H) are all functions of the same goal tallies, so "3 agree" is mostly one signal counted three times, and by construction it is the signal most opposed to the market. 53 of 91 picks sit in this bucket. Today 3-green picks: 16W-14L-2P, hit 53%; confidence interval for the effect includes zero.

**F5. Long accumulators cannot pay (PRODUCT; confidence high).** BANKERS 5 legs: market-fair hit 10.4% (model said 28.8%). GOALS/GOALRICH/ACCA39/FULL: 21-39 legs, joint market-fair chance 2e-10 / 8e-8 / 3e-11 / 2e-13 (model p-product 1e-7 / 1e-5 / 5e-8 / 1e-9). All five were dead by about 16:00Z. The printed slip "EV" (+37x..+7,612x) is a product of overconfident p's and should not be shown.

**F6. Booking drops a valid Over-type pick from every slip (CODE BUG, found and fixed; confidence high).** `packages/runtime/src/slipPolicy.ts` tested `isUnderDesc(market + " " + marketType)`; `isUnderDesc`'s exemption for "Both Halves Under 1.5 - No" (an "at least one half has 2+ goals" bet; the engine's own `gate_under_ban` exempts it) only matches when the WHOLE string is that label, so the concatenation defeated it. Result on 10-11: 13 `Under leg (owner rule 2)` drops (BANKERS 1, GOALS 4, GOALRICH 1, ACCA39 3, FULL 4); the method's own picks Pontevedra (W), Csikszereda (L), Cajamarca (open), Estudiantes (open) never reached a booked slip. Cost: slips differ from the method's membership; it did not cause losses.

**F7. Learning-loop grading bug (CODE BUG, fixed).** `grade_leg("draw_or_over25")` graded as `away_or_over25` (side picked with `startswith("home") else "away"`), so all `Draw Or Over X.5 - No` rows (81 of 8,088 outcome rows over the two days, all class G) carried the wrong outcome. No outcomes dataset had been written yet (`.tmp/learning` absent), so nothing to rebuild.

**F8. Smaller observations, not causes.** (i) 2 of 91 picks kicked off 15-30 min earlier than the sidecar said (Brodarac 14:00 -> 13:45, 1 de Maio 14:30 -> 14:00), both still after booking (13:10Z). (ii) Booked slips are smaller than the method's lists (GOALS 28 of 39, FULL 39 of 67) because of 13 Under-leg drops + 7 reprice drops (5 LIVE_VALUE_GONE, 2 ODDS_DRIFT); there is no refill. (iii) Settlement caption says "Yesterday:" for a same-day run. (iv) `tools/scrape_match_results.py` could not import (see section 4).

Things I checked and ruled out (with the numbers): AH sign / home-away swap (book_as hcp is the HOME line, "Away (+1.0)" at hcp=-1 is correct; model p vs side direction OK; Brier of the sign-flipped p is 0.27-0.32 vs 0.22-0.26, i.e. flipped is far worse in every family); 2H vs FT confusion (2H families calibrate: 2H DC p 0.613 vs y 0.615); team-total side; Over vs Under; stale odds (booked live price +0.9% vs engine; CLV -0.45%); name mismatch (0/2,223); correlated same-league failures (12 Premier League picks is the only cluster >3, they are mostly unsettled yet); model-market correlation 0.6-0.85 in every family (the model is sane, just not better than the market).

## 4. Fixes made (worktree `C:\Users\HP PC\Documents\ORACLE\wt-method`, branch feature/directive-method; LF for new files, existing line endings preserved)

| # | File : symbol | Change | Test |
|---|---|---|---|
| 1 | `tools/settlement/grading.py` : `grade_side_or_total`, `_grade_full` | `draw` side added; `draw_or_over<N>` no longer falls through to `away` | new `tools/settlement/test_grading_draw_or_over.py` (10 tests incl. the learning-row path; fails on old code) |
| 2 | `packages/runtime/src/slipPolicy.ts` : `buildMethodSlipCodes` | `isUnderDesc(leg.market) \|\| isUnderDesc(leg.marketType)` instead of the concatenated string | new vitest case in `packages/runtime/test/slipPolicy.test.ts` ("Both Halves Under 1.5 No ... stays on the slips; 2.5 stays Under"); verified red on old code, green on new; `directiveBookingCodes`, `directiveSlateParity`, `bookingSafety`, `slipPolicy` suites 143/143 pass |
| 3 | `tools/scrape_match_results.py` : `ConsensusResult` | defaulted half-time fields moved after the required ones (module raised `TypeError` at import since [B1 2026-08-27]; `resolveFixtures.ts` and `resolveYesterday.ts` shell out to it, so the results fallback was dead) | new `tools/test_scrape_match_results_import.py` (2 tests) |

No change under `tools/oracle_engine/**`, so `SOURCE_MANIFEST.md` hashes are untouched; `tools/oracle_verify` untouched. The vitest run regenerated `packages/runtime/scripts/engine_stats_consumption.json` as a side effect; it is byte-identical to the live copy.

Not fixed (out of scope / TS side / needs the owner): the TS CLV ledger (wrong closing quotes, unresolvable AH/2H/Goal-Bounds keys), the slip "EV" display, the `Yesterday:` caption label.

Verification: `python -m pytest tools/settlement tools/oracle_engine tools/oracle_verify tools/test_ci_lock_20261009.py` -> **3175 passed, 1 skipped, 1 xfailed** (697 s), run after fix 1 and the TS edit (fix 3 is outside those paths; its own test file passed separately, 2 passed). vitest: `slipPolicy` 44 passed, plus `directiveBookingCodes`, `directiveSlateParity`, `bookingSafety` (143 total across the four files). I did not run the full TS/turbo pipeline.

## 5. Method-level proposals for the owner (NOT implemented)

P1. **Make the market the prior; let the model earn its weight.** Replace the recalibration with a shrink toward the market: logit(p) = logit(fair) + w*(logit(p_raw) - logit(fair)), and fit `w` (and Benter alpha/beta) from the learning loop's logistic fit. Current estimate w = -0.01 +- 0.3. Cap w at 0.15 until the fit's CI excludes 0: the CI half-width shrinks like 1/sqrt(n), it is +-0.33 at 305 fixtures, so +-0.10 needs about 3,300 fixtures (roughly 3 weeks of nightly learning runs at ~150 finished fixtures/day). Expected effect (retrospective on the same 7,753 rows, eligible candidates with >= 2 green groups): at w = 0.33 (today's effective weight) 540 candidates pass the EV gate at flat ROI -10.4%; at w = 0.10 only 20 pass (2.3%); at w = 0 none. Expected: the daily board shrinks from ~91 to roughly 0-10 picks, the expected loss per stake moves from about -7% (book margin plus selection loss) toward ~0 by not betting; it does NOT create profit.
P2. **Stop the AH plus-line over-rating**: add a market-anchored AH calibration (fit intercept + slope on the line-signed gap, or drop the model's AH deviation entirely and price AH from the market's 1X2/total via the engine's own grid). Expected: removes the 30-of-36 plus-line skew; AH-plus candidates currently ROI -12%.
P3. **Demote "green groups" from the ranking key** (use fair-vs-model gap only after P1 shrinkage, or probability-weighted by the fitted w). The top bucket currently loses 15.9% flat.
P4. **Slips**: cap booked accumulators at the length where the market-fair joint chance is >= ~5% (about 4-6 legs at these odds) and print the market-fair joint chance, never a model-p product or "EV" multiple. Keep BANKERS honest: its 5 legs have a 10% fair hit chance, not 29%.
P5. **Keep the Supported/short-price product separate and honest**: the old engine's zero-stake supported rows hit 83.8% (10-09) and 71.1% (10-10) at shipped p 77.3% / 75.8% (no edge claimed, Brier skill ~0). Its failure mode is only multiplying 21-23 legs (RR16M3, VKZZ8T both lost on 4-5 legs).
P6. **Operational**: persist the pre-kickoff closing-odds capture as the only CLV source (the TS ledger is wrong today); run `settle_daily.py --learning` nightly so P1's fit accrues; rerun `tools/scrape_match_results.py` as the results fallback now that it imports.

## 6. Still in play / unsettled (as of 2026-10-11T18:24:23Z)

14 picks in play:

| KO | Fixture | Pick | Live |
|---|---|---|---|
| 16:30 | Mallorca v Las Palmas | Asian Handicap Away (+1) | 3:1 (H2) |
| 16:30 | KVC Westerlo v Royal Antwerp FC | Over/Under Over 3 | 4:1 (H2) |
| 16:30 | NK Celik Zenica v FK Sarajevo | Asian Handicap Home (+0.5) | 0:0 (H2) |
| 16:30 | Partizani Tirana v KF Tirana | Over/Under Over 2.5 | 1:3 (H2) |
| 17:00 | Benfica v Vitoria SC Guimaraes | Asian Handicap Away (+1.5) | 1:0 (H2) |
| 17:00 | CD Estepona v Club Atletico Central | Over/Under Over 2.5 | 2:1 (H2) |
| 17:15 | Yellow-Red KV Mechelen v St. Truidense VV | Asian Handicap Away (-0.5) | 3:1 (H2) |
| 17:15 | Hapoel Ramat Gan Givatayim FC v Beitar Jerusalem FC | 2nd Half - Double Chance Home or Draw | 0:2 (H2) |
| 17:30 | Modena FC v Hellas Verona | Over/Under Over 2.5 | 1:2 (HT) |
| 18:00 | UTC de Cajamarca v Sporting Cristal | Both Halves Under 1.5 No | 0:1 (H1) |
| 18:00 | Veranopolis RS v Uniao Frederiquense de Futebol RS | 2nd Half - 1X2 Draw | 0:0 (H1) |
| 18:00 | FC Rio de Janeiro RJ v Campos AA RJ | Asian Handicap Home (-0.5) | 0:0 (H1) |
| 18:00 | SE Belford Roxo RJ v Serra Macaense FC RJ | Over/Under Over 2.5 | 0:0 (H1) |
| 18:00 | SE Buzios RJ v Friburguense AC RJ | Home O/U Over 0.5 | 0:0 (H1) |

27 picks not yet decided: 25 kick off 18:30Z-23:15Z; the two oddities are CD Lalin v Silva (listed 16:00Z, feed still "not started", probably postponed or delayed) and NK Gosk Gabela v NK Jedinstvo Bihac (ended, no score published):

```
15:30 NK Gosk Gabela v NK Jedinstvo Bihac - Away O/U Over 0.5
16:00 CD Lalin v Silva SD - 1X2 Home
18:30 CA Defensores de Belgrano v CA Acassuso - Asian Handicap Away (+0.5)
18:30 CA Estudiantes v Deportivo Moron - Both Halves Under 1.5 No
18:30 Goiania EC GO v Mineiros GO - 2nd Half - Double Chance Draw or Away
18:30 Montevideo Wanderers v Canadian - Away O/U Over 0.5
18:45 Cagliari v Juventus - Asian Handicap Home (+1.5)
19:00 Racing Santander v Valencia - Over/Under Over 3
19:00 Cadiz v Sporting Gijon - Over/Under Over 2.5
19:00 Atletico Mineiro MG v Santos FC SP - Home O/U Over 1.5
19:00 EC Juventude RS v Sao Bernardo FC - Asian Handicap Away (+0.5)
19:00 Gimnasia y Esgrima de Concepcion del Uruguay v CA 9 de Julio Rafaela - Asian Handicap Away (+0.5)
19:00 Morrinhos FC GO v Gremio Anapolis GO - Draw No Bet Home
20:00 CA Central Norte Salta v Ferro Carril Oeste - 2nd Half - 1X2 Draw
20:30 CR Flamengo RJ v Fluminense FC RJ - Asian Handicap Away (+1)
20:30 Gremio FB Porto Alegrense RS v SC Internacional RS - Draw No Bet Home
20:30 Sport Boys Association v Alianza Atletico - 2nd Half - Double Chance Draw or Away
21:05 Jaguares de Cordoba v CD Tolima - Asian Handicap Home (+0.5)
21:15 Club Aurora v CA Nacional Potosi - Asian Handicap Away (+0.5)
21:30 Caracas FC v Zamora FC - Asian Handicap Away (+0.5)
22:00 Huracan FC v CA Fenix Montevideo - Over/Under Over 2.5
22:30 Club Ciudad de Bolivar v CA San Telmo - Asian Handicap Away (+0.5)
23:00 CSD Municipal v CD Marquense - Asian Handicap Away (+1.5)
23:00 San Marcos FC v HYH Sebaco FC - Double Chance Home or Draw
23:10 Boyaca Chico FC v Cucuta Deportivo FC - Over/Under Over 2.5
23:10 CF Pachuca v Club Necaxa - Asian Handicap Home (-1)
23:15 Olancho FC v CA Independiente Siguatepeque - Asian Handicap Away (+0.5)
```

Re-run `bash .tmp/probe_2026-10-11/refresh.sh` after ~01:30Z for the final settlement; `final_tables.py` + `build_results_json.py` then rewrite this file's numbers.

## 7. Caveats

- 10-11 is partial (50 of 91 picks settled) and the early-kickoff picks are not a random sample. The two-day pooled candidate-level results (7,753 rows) are the strong evidence; the 10-11 pick tables alone are not.
- The 10-09 "new method" numbers are a replay on the frozen pre-kickoff sidecar (no look-ahead in p, fair), not a delivered board.
- Candidate rows within a fixture are correlated; every CI quoted resamples whole fixtures (500 / 200 bootstrap draws).
- Settlement of obscure fixtures depends on the SportyBet/Sportradar feeds; FT/HT were cross-checked for all fixtures that carry a pick or slip leg, not for the ~1,900 others (those only feed candidate-level statistics, where a wrong score would add noise, not bias).
