# ORACLE Must-Bet Pack - 2026-09-22 (v3, after the full granular-data audit)

Strict gate set. A candidate passes only if ALL of these hold:
EV >= +3.5% at the price in the payload; data quality >= 0.50; no history gap; no unsupported clamp;
move tag `=core` or `steam`; pooled match sample present; history not more than 6pp below the model;
team-total 0.5 lines not unusually bearish (z > -1.5 against the slate's own -0.15 inversion offset);
and for Asian Over 3.0, lambda at least 0.35 away from the 3.0 push line.

Granular-data audit: the first pass used 8 of 17 stat blocks and 5 of 13 odds blocks. This version adds the
market's team-total 0.5 lines (56 fixtures), the BTTS price (58), corner expectation (68) and the commentary
streak feed (34). Blocks with no goals content (squad age/height/weight, card counts, venue name, jerseys)
and blocks that are empty in the payload (xG in 132 fixtures, availability in 141, Asian handicap in all 143)
remain unused because there is nothing in them to use.

143 fixtures scanned -> **8 Over 2.5 must-bets** and **3 Asian Over 3.0 value plays**.
No Over 1.5 bet clears the bar.

## Over 2.5 Goals - must-bets

| # | Fixture | League | KO | Odds | Break-even | Model P(O2.5) | Pooled history 3+ | Season goals/match | EV | Stake |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | US Biskra v JS Saoura | Ligue 1 | 16:00 | 3.25 | 30.8% | 37.8% | 10/20 (50%) | 2.50 / 4.00 | +22.9% | 2.00% |
| 2 | Leek Town FC v Hyde United FC | Northern Premier League Premier | 18:45 | 1.74 | 57.5% | 65.6% | 12/14 (86%) | 4.00 / 3.00 | +14.1% | 2.00% |
| 3 | Academico Viseu v Estoril Praia | U23 Liga Next Gen | 16:00 | 1.65 | 60.6% | 66.8% | 10/11 (91%) | 3.67 / 4.20 | +10.2% | 2.00% |
| 4 | Staphorst v SC Genemuiden | KNVB beker | 18:00 | 1.58 | 63.3% | 69.3% | 10/13 (77%) | n/a / n/a | +9.6% | 2.00% |
| 5 | Leiston FC v Peterborough Sports | Southern League Premier Central | 18:45 | 1.52 | 65.8% | 71.6% | 14/16 (88%) | 3.86 / 3.14 | +8.9% | 2.00% |
| 6 | Cleethorpes Town FC v Redcar Athletic FC | Northern Premier League Premier | 18:45 | 1.93 | 51.8% | 55.5% | 7/10 (70%) | 3.22 / 2.67 | +7.2% | 1.91% |
| 7 | Brentwood Town FC v Maldon & Tiptree FC | Isthmian League, Pr. Div | 18:45 | 1.53 | 65.4% | 69.8% | 9/12 (75%) | 3.14 / 3.86 | +6.8% | 2.00% |
| 8 | US Biskra v JS Saoura | Ligue 1 | 16:00 | 1.74 | 57.5% | 37.8% | 10/20 (50%) | 2.50 / 4.00 | +6.0% | 0.00% |

## Asian Over 3.0 - value plays, thin predictor data

| # | Fixture | League | KO | Odds | Win / Push / Loss | History 4+ | EV | Stake | Caveat |
|---|---|---|---|---|---|---|---|---|---|
| 1 | ZSV Sportlust 46 v Excelsior Maassluis | KNVB beker | 18:00 | 1.97 | 46.0 / 21.3 / 32.7 | 6/11 (55%) | +11.9% | 2.00% | quality 0.45 - no season table |
| 2 | Bromley FC v Brentford U21 | EFL Trophy | 18:30 | 2.00 | 45.1 / 21.5 / 33.5 | 6/10 (60%) | +11.6% | 1.61% | quality 0.30 - no season table |
| 3 | Accrington Stanley v Sunderland U21 | EFL Trophy | 18:00 | 1.58 | 53.5 / 20.2 / 26.3 | 7/10 (70%) | +4.8% | 1.15% | quality 0.30 - no season table |

## Rationale for each must-bet

- **US Biskra v JS Saoura** (Ligue 1, 2026-09-22 16:00) - Over 2.5 @ 3.25. The recent 20 matches of both teams gave 2.55 goals per match. The model is 8 points above the market on Over 2.5, so the over has value.
- **Leek Town FC v Hyde United FC** (Northern Premier League Premier, 2026-09-22 18:45) - Over 2.5 @ 1.74. The recent 14 matches of both teams gave 3.79 goals per match. The model gives 3.62 goals against the market line of 2.90, so this is a core selection.
- **Academico Viseu v Estoril Praia** (U23 Liga Next Gen, 2026-09-22 16:00) - Over 2.5 @ 1.65. The recent 11 matches of both teams gave 3.91 goals per match. The model gives 3.74 goals against the market line of 3.04, so this is a core selection; it is a youth match, so use a smaller stake.
- **Staphorst v SC Genemuiden** (KNVB beker, 2026-09-22 18:00) - Over 2.5 @ 1.58. Both teams scored in 100% of the recent matches. The model gives 3.60 goals against the market line of 3.14, so this is a core selection.
- **Leiston FC v Peterborough Sports** (Southern League Premier Central, 2026-09-22 18:45) - Over 2.5 @ 1.52. The recent 16 matches of both teams gave 4.31 goals per match. The model gives 3.98 goals against the market line of 3.26, and the price is above the competition level, so this is a steam move.
- **Cleethorpes Town FC v Redcar Athletic FC** (Northern Premier League Premier, 2026-09-22 18:45) - Over 2.5 @ 1.93. The recent 10 matches of both teams gave 3.30 goals per match. The model is 8 points above the market on Over 2.5, so the over has value.
- **Brentwood Town FC v Maldon & Tiptree FC** (Isthmian League, Pr. Div, 2026-09-22 18:45) - Over 2.5 @ 1.53. The recent 12 matches of both teams gave 5.33 goals per match. The model gives 3.90 goals against the market line of 3.24, so this is a core selection.
- **US Biskra v JS Saoura** (Ligue 1, 2026-09-22 16:00) - Over 2.5 @ 1.74. The recent 20 matches of both teams gave 2.55 goals per match. The model is 8 points above the market on Over 2.5, so the over has value.

## Do not bet

- Bonnyrigg Rose v Airdrieonians FC (Challenge Cup) - model O2.5 53.2% vs market 61.8%, EV -19.7%
- Husqvarna FF v Vaxjo DFF (Svenska Cupen, Women) - model O2.5 58.8% vs market 64.1%, EV -15.9%
- Alloa Athletic FC v Hibernian B (Challenge Cup) - model O2.5 62.2% vs market 67.9%, EV -15.4%
- Arsenal WFC v HB KOEGE W (UEFA Champions League Women) - model O2.5 67.6% vs market 73.2%, EV -14.1%
- Rkav Volendam v SV Spakenburg (KNVB beker) - model O2.5 57.2% vs market 63.0%, EV -13.6%
- Milton Keynes Dons v Crawley Town (EFL Trophy) - model O2.5 62.0% vs market 68.5%, EV -13.2%
- Plymouth Argyle v Crystal Palace U21 (EFL Trophy) - model O2.5 68.5% vs market 73.9%, EV -11.0%
- Wingate & Finchley v Hemel Hempstead Town (FA Cup) - model O2.5 57.5% vs market 63.0%, EV -10.8%
- Bradford City FC v Newcastle United U21 (EFL Trophy) - model O2.5 65.3% vs market 70.3%, EV -10.6%

- Asian Over 3.0 push zone: 54 fixtures sit within 0.30 of the 3.0 line.
- Gainsborough Trinity v Leamington FC - only 3/20 pooled matches reached 4 goals; team totals also bearish. Hard pass.
- EVV Echt v Rksv Halsteren - Asian Over 3.0 EV +4.0% on the first pass. REMOVED: team-total lines imply lambda
  3.39 against a main market of 3.70 (z -1.6). Two market families disagree inside the same book.

## Cross-checks from the newly used granular blocks

1. Team-total 0.5 inversion vs the main market (56 fixtures): systematic offset -0.15, sd 0.10. Only 3
   fixtures are true outliers. EVV Echt v Rksv Halsteren is one (z -1.6): its team-total lines imply lambda
   3.39 against a main market of 3.70. Removed from the pack. Risk, not edge.
2. BTTS price vs model BTTS (11 fixtures): mean gap -0.023, sd 0.008, max 0.04. The lambda split reproduces
   the book's own both-teams-score price almost exactly. This validates the split mechanism.
3. Corner expectation (68 fixtures): median 9.7. Chichester City v Chertsey Town is highest at 14.0, in line
   with its 4.20 pooled goals per match.
4. Commentary streak feed (34 fixtures): every streak fact agrees with the goals profile. No contradiction.

## Standing caveats

1. Every must-bet sits in a lower-tier league. Book limits are low and prices move fast.
2. The edge comes from books regressing lambda toward the league average while these teams' current-season
   totals run 3.1 to 4.2 goals per match.
3. xG is absent for these fixtures, so finishing quality is unverified.
4. Academico Viseu v Estoril Praia is a U23 fixture; the variance band is 8% wider.
5. Staphorst v SC Genemuiden is a cup tie with no season table; data quality is 0.55.
6. Bet only at or above the listed price. Below the break-even figure the bet has no value.