# HFPTS no-selection audit, 2026-11-04

Plain English: the 11-04 report said "Analysed matches with no selection: 110". This file traces every one of those
fixtures down to SportyBet's own data, says which ones were our bugs, what was fixed, and which ones are the model's honest
"no edge" verdict. Branch `bugfix/hfpts-no-selection-110` (worktree `wt-nosel`). Nothing was pushed, deployed or booked.

## 1. Method

1. **Waterfall** (`price_fixture` -> gates -> fixture filter -> pattern test -> caps) re-computed for each of the 139 snapshot
   events, with the production statuses of `ORACLE Agent/.tmp/oracle_engine/method_2026-11-04.json` (17 PICK, 110 NO_BET,
   8 INSUFFICIENT_DATA, 3 DATA_ENTITY_MISMATCH, 1 BETTING_CLOSED). Offline engine re-run on the copied snapshot with the
   verifier off reproduces it (20 PICK / 107 NO_BET; the 3-fixture difference is the production Sonnet verifier's removals).
2. **Three-layer live probe** of all 119 non-pick fixtures (GET only, browser User-Agent, 4 threads, 115 s, ~06:10 UTC):
   (1) `https://www.sportybet.com/api/ng/factsCenter/event?eventId=<id>&productId=3` - markets, open/suspended flags, odds,
   mapped onto the allowed keys by an independent mapper (not the engine's parser); (2) Sportradar gismo
   `match_info/{match}`, `stats_team_lastxextended/{uid}` (both teams), `stats_team_versusrecent/{uid}/{uid}` - the source rows;
   (3) the snapshot and the engine's own rows. 119 of 119 SportyBet fetches answered HTTP 200 / bizCode 10000. No endpoint was blocked.

## 2. Root causes of the 110 (production), by bucket

| Bucket | Fixtures | Class | Fixed? |
|---|---|---|---|
| No row passes the gates; every fixture fails "stats beat the price by 2 points" on all rows, most also fail reliability W | 52 | (iv) model sees no edge; W part is (iii) our acquisition | W part fixed (goal rows) |
| Thin-fixture filter read the competition table (UCL / UEL / AFC league phase, Elite One, Zambia Super League: 2-5 games played) although the source holds 25-30 matches per team | 26 | (v) BUG | yes |
| Gated legs exist, but every one fails the pattern test (60% hit, source spread < 0.09, 80% agreement) | 11 | (iv) policy / model | no (owner question Q3) |
| Youth / reserve (UEFA Youth League, Argentine reserves, U20, Lech II) - one is a BUG: "NB II" (Hungary's senior 2nd tier) matched the reserve "II" token | 6 | policy + 1 (v) BUG | NB II fixed |
| Qualified legs not taken: production verifier removals (3) + one-per-fixture / caps (2) | 5 | caps / verifier | n/a |
| Every allowed market priced outside 1.25-2.50 (Philippine Army v Azkals Dev: Over 2.5 @ 1.23; two AFC women's ties) | 3 | (ii) | wording fixed |
| Women's match (fixture filter) | 3 | policy | no (Q4) |
| Youth + thin / women + thin | 4 | policy | no |
| **Total** | **110** | | |

Pre-analysis (not in the 110): 8 "The data for the match is not enough", 3 "can be about a different team", 1 "starts soon" - section 5.

Full per-fixture tables (raw SportyBet numbers, the best row's odds, stats vs fair chance, sources, W vs floor, EV and every
failed test) are in Appendix A.

## 3. The owner's breakdown: what each "main reason" really was

The report's "main reason" was the FIRST failed-gate code of the highest-scoring priced row (`why_rejected` of
`closest_candidate`), not the step that actually removed the fixture. Cross-tab of the production reason vs the real stage:

| Report reason | Fixtures | Real stage |
|---|---|---|
| `RELIABILITY(W<1.8)` | 76 | 46 gates, 13 thin filter (BUG), 6 pattern, 4 youth, 3 women, 2 verifier/caps, 1 caps, 1 women+thin |
| `STATS_NOT_ABOVE_PRICE` | 18 | 7 thin filter (BUG), 5 gates, 3 pattern, 1 verifier, 1 youth, 1 women+thin |
| `NOT_SELECTED` | 8 | 4 thin filter (BUG), 2 pattern, 1 verifier, 1 youth |
| `SOURCES(<4)` | 5 | 2 thin (BUG), 2 youth+thin, 1 gates |
| no market could be scored | 3 | all allowed markets outside 1.25-2.50 |

24 of the 76 "W<1.8" fixtures had legs that PASSED the gates and were stopped later. The label also printed "1.8" for markets
whose floor is 1.4 / 1.5.

### Why W was low (the 76): source vs our acquisition

W = sum over stats sources of weight x n/(n+8). The team-form sources are the last 5 games per team (5/13 = 0.38 each). The
gismo `stats_team_lastxextended` doc the scraper already fetches holds 30 scored matches (with half-time scores) per team, but
`_parse_recent_match_details` kept the newest 5 for goals (matches 6-30 were kept for corners only). A Double Chance / AH /
DNB / Goal Bounds row has no extra season sources, so it peaks near W 1.6-1.9 and mostly fails 1.8.

| Cause, per fixture (Appendix B lists all 76) | Fixtures |
|---|---|
| OURS: the source has >= 10 scored matches for both sides, the snapshot kept 5 | 66 |
| mixed: the source itself has < 10 matches for one side (e.g. Viking youth 11/7, women's sides, Sergipano A2) | 8 |
| source: no lastx doc for a side | 2 |

No team-matching loss was found: `match_info` answered for all 110 analysed fixtures and its team names match the listed teams
(the only name differences are Rennes / "Stade Rennais" and the three youth sides of section 5); the snapshot held 5 goal rows
for 216 of 220 sides (4 / 4 / 1 / 1 for the other four). H2H: the snapshot caps meetings at 10 (engine uses 8); no fixture
had fewer meetings in the snapshot than min(source, 8). **Date filter (by design, not a bug):** the E10 hygiene drops recent
rows older than 120 days and, when fewer than 4 remain, drops that side's form source; it removed 50 rows on 11-04 and
disabled a side on 13 fixtures (both sides on Dynamo de Douala v Gazelle and Victoria United v Coton Sport (Elite One:
new season, the last games are from last season), PSV v Club Brugge youth, Estanciano v Frei Paulistano; one side on
Fenerbahce v Liverpool youth, Viking v Sabah youth, Mendiola v Dynamic Herb Cebu, Bam Khatoon, Kaya v Melbourne City, Lekie v
Sundowns, Maruinense v Socorro).

## 4. SportyBet-level verification (live, ~06:10 UTC)

- **Mapping gaps: 0** on analysed fixtures. On every analysed fixture the allowed outcomes SportyBet offers in 1.25-2.50 equal the
  engine's built rows (live markets fed through the engine give the same keys), except where a 25-row corner history is absent
  (corners need both sides' long rows; data, not mapping). CD Bala Azul v Atletico Santa Cruz returned 0 markets live (market
  closed after the scrape). The 8 no-stats fixtures build no rows by design (no stats block).
- **Stale snapshot**: 15 fixtures moved at the margin (e.g. AEK v Real Madrid `First Goal Away` entered the band, Lens v Como
  `DNB Home` left it). UCL events grew from ~860 to ~1,450 markets after the scrape (added specials; no allowed market added).
- **Suspended allowed outcomes**: 4 (RB Leipzig v Man City Home corners Over 6.5 @ 7.00, out of band anyway; Viking v Sabah youth,
  Bam Khatoon, Kaya v Melbourne City one each).
- **Acquisition gap (source has, snapshot lacks)**: goal rows 6-30 for 110 of 119 fixtures (above). Nothing else systematic.

Eight representative fixtures (live odds vs snapshot odds of every allowed outcome; Appendix C has the full lists):

| Fixture | SportyBet live | What stopped it on 11-04 | Now |
|---|---|---|---|
| Fenerbahce v Liverpool (UCL) | 1,451 markets, 20 allowed outcomes in band, same as snapshot (BTTS Yes 1.50 vs 1.55) | thin filter (table 3/3 games; source 30/30 matches) | PICK BTTS Yes @ 1.55 |
| Dortmund v Betis (UCL) | 1,466 markets, 29 in band = snapshot | thin filter | PICK Betis corners Over 2.5 @ 1.34 |
| RB Leipzig v Man City (UCL) | 1,466 markets, 22 in band = snapshot, 1 suspended (out of band) | thin filter | PICK Over 3 @ 1.45 |
| AEK Athens v Real Madrid (UCL) | 1,449 markets, 16 in band (snapshot 15; First Goal Away newly 1.40) | thin filter | PICK AEK corners Over 2.5 @ 1.50 |
| Al Wahda v AL-Khaldiya (AFC CL2) | 201 markets, identical odds to the snapshot | thin filter | PICK BTTS Yes @ 1.63 |
| Red Arrows v Nkwazi (Zambia) | 26 markets, 10 in band = snapshot | gates: DNB Home @ 1.26 W 0.91, DC 12 @ 1.33 below W floor; stats under price elsewhere | no pick: stats do not beat the price |
| Philippine Army v Azkals Dev (PHI) | at scrape: 10 markets, Over 2.5 @ 1.23 the only allowed line with two prices; live: match ended | all allowed markets outside 1.25-2.50 | report says so with the odds range |
| Hibernian LFC v Celtic LFC (women) | 54 markets, 11 in band = snapshot | women's filter (Over 2.5 @ 1.53 passed the gates) | still filtered (policy Q4) |

## 5. The pre-analysis warnings

Rendered from `no_bet.reason` by `render_directive.py` `NO_BET_PLAIN` (lines 474-476) via `nobet_census` / `render_nobet`;
the engine sets them in `run_pipeline` before pricing.

- **"The data for the match is not enough" (8)**: `INSUFFICIENT_DATA`, the snapshot has no `stats` block. Live gismo
  `match_info` answers `exception: No such match` for all 8 (Sportivo Ameliano v Guarani reserves; FC Real Bengaluru v Stride;
  Kema Aswan v Aswan, Nogoom Masr v Al Badari, Senzo v Al Madina (Egypt 2nd Div B); Al-Nasr Dubai v Qatar SC, Al-Ettifaq v Ajman,
  Erbil v Kazma (Gulf Club CL)). Genuine: Sportradar holds no stats for them. Rule 6 says the Google AI Mode tier should fill
  this; it did not run for fixtures without `match_info` (follow-up, not changed here).
- **"The data for the match can be about a different team" (3)**: `DATA_ENTITY_MISMATCH` from `entity_gate`: FC Porto v SSC
  Napoli U20 (UEFA Youth League), UD Leiria U23 v Estoril Praia, FC Penafiel U23 v FC Famalicao (U23 Liga Next Gen). The live
  probe shows Sportradar gives each youth side its OWN uid (Napoli U20 1177127 vs senior Napoli 2714; Leiria U23 1274228;
  Penafiel U23 1373640) but names it without the level tag. So the stats are very likely the right (youth) team: a false
  positive. NOT changed: the snapshot carries no team uid, so the engine cannot tell this case from a women's / youth side
  that really got the senior club's stats (pinned by `test_e12_real_entity_mismatch` and the frozen 10-28 spot check), and
  a women's fixture can be booked when HFPTS_FIXTURE_FILTER=off. Follow-up (owner question Q6): have the scraper write the
  team uid into `teamProfiles` and let the gate pass a side whose uid is not the senior club's. No pick is lost today either
  way (the 3 are youth / U23 and never booked).
- **"The match starts soon or is in play" (1)**: Bengaluru B v Bangalore Dream United, kick-off inside 25 minutes of the run.

## 6. Fixes (commits on `bugfix/hfpts-no-selection-110`)

1. `thin_fixture` (HFPTS_THIN_BASIS=history default): a table-thin fixture is not thin when both sides hold >= 6 games of data
   (recent rows + history rows). History can only clear the flag.
2. `VOLATILE_LEAGUE_RX`: league names no longer match `II` / `B team` (NB II); team names still do (Lech II).
3. Scraper `stats.recentMatchDetails_goals_long` (matches 6-25 of the same lastx doc as goal rows; additive, ledgered) and engine
   `form_rows` (HFPTS_FORM_ROWS=10 default) appending matches 6-10 to the team-form rows, 120-day hygiene. No effect on a
   sidecar without the block.
4. (`entity_gate` unchanged; see section 5.)
5. Coverage floor (HFPTS_COVERAGE_FLOOR=report default): every analysed no-pick fixture carries its furthest-reaching market
   with odds, chance, stats, fair chance and fair odds, edge, sources, W vs its own floor, EV, the stage and one plain reason;
   exact detail sentences replace "gated legs exist but none survived..." and "no market could be priced from the snapshot".
   `method.coverage_floor` holds the list, the measured policy shadow counts and (slip mode) a labelled tier that is never booked.
6. Renderer: the no-selection table shows the stage as the reason, the numbers, and every failed test in words; a candidate
   without numbers never prints "@ , ".

## 7. Before / after on the 11-04 snapshot (verifier off)

| Run | PICK | NO_BET | Top best 40 |
|---|---|---|---|
| production (verifier on) | 17 | 110 (+12 not analysed) | 17 |
| before (offline reproduction, verifier off) | 20 | 107 (+12) | 19 |
| fixes 1, 2, 5 on the snapshot as scraped | 34 | 93 (+12) | 34 |
| plus goal rows 6-10 (snapshot augmented with the live gismo rows via the new parser) | 40 | 87 (+12) | 40 (full) |

Every one of the 93 carries a numbered best market (or, for the 3 out-of-band fixtures, the odds range in words).

The augmented run is a measurement: the rows were fetched ~1 h after the scrape (index-based skip of 5; a match finished in
between would shift one row). Fixtures newly reaching a slip are listed in Appendix D (against the production board, so 4 of the
"new" ones are fixtures the production verifier had removed).

No-selection stages after the fixes (snapshot as scraped / augmented): stats do not beat the price 36 / 19; pattern test 23 / 32;
reliability 16 / 5; youth 7 / 18 (with 10 goal rows, 11 more youth / reserve fixtures pass the gates and stop at "youth");
women 5 / 5; out of band 3 / 3; thin 2 / 2; slip caps 1 / 3.

## 8. Policy options (measured, NOT applied)

Shadow counts from `method.coverage_floor.policy_shadow` = fixtures (legs) that would pass every OTHER rule, before the slip caps.
Snapshot as scraped / with goal rows 6-10:

| Option | Fixtures (legs) | 
|---|---|
| W floor off | 24 (41) / 12 (17) |
| gap 2 pts -> 0 (stats >= price) | 1 (1) / 0 |
| pattern test off | 24 (57) / 35 (95) |
| women's matches on | 0 / 2 (2) |
| youth / reserve on | 0 / 4 (5) |
| thin filter off | 0 / 0 |
| W + gap + pattern off together | 51 (302) / 44 (245) |

With goal rows 6-10 the Top best 40 is already full (3 qualified fixtures are left out by the slip caps), so any relaxation
mostly reorders the Top best rather than adds to it; the themed slips (Results 16, Halves 17, Corners 12) have room.
`HFPTS_COVERAGE_FLOOR=slip` on the scraped snapshot lists a 25-fixture lower-confidence tier (pattern test or W failures);
every one has a NEGATIVE model expected value (-1.5% to -5.9%), so it is a review list, not a value bet.

### Owner questions (recommendation in bold)

- **Q1 Goal rows 6-10 (HFPTS_FORM_ROWS)** - shipped default 10; effect needs the new scraper block. Measured: Top best 34 -> 40,
  Defence & Results 5 -> 16, reliability failures 16 -> 5 fixtures. Options: (a) **keep 10**; (b) 5 (old); (c) 15-20 (more
  history, older form). Risk: older rows weigh in (120-day hygiene bounds it); settle 2-3 days before judging.
- **Q2 Reliability floor W 1.8 / 1.5 / 1.4** - shadow: 24 fixtures (41 legs) as scraped, 12 (17) with goal rows. Options:
  (a) **keep the floor** (goal rows already lift W honestly); (b) lower to 1.5 for every market; (c) waive it into the
  lower-confidence tier only. Risk: thin data legs.
- **Q3 Pattern test (60% hit, spread < 0.09, 80% agreement)** - the largest remaining stage (23 / 32 fixtures); shadow: 24 (57)
  / 35 (95). Options: (a) **keep**, review the lower-confidence tier for a week; (b) agreement 80% -> 70%; (c) spread 0.09 -> 0.12;
  (d) off. Risk: Top best is already full with goal rows; relaxing mostly reorders it.
- **Q4 Women's matches** - shadow 0 / 2 fixtures. Options: (a) **keep off**; (b) allow in themed slips only.
- **Q5 Lower-confidence tier (HFPTS_COVERAGE_FLOOR=slip)** - 25 fixtures today, all negative model EV. Options: (a) **report
  only (default)**; (b) show the tier on the HTML page; (c) book it as a separate code (needs booking-app work).
- **Q6 Youth sides named without the U20/U23 tag** - 3 fixtures today, none bookable. Options: (a) **scraper writes team uid,
  gate checks it** (small change, next pass); (b) leave as is.

## 9. Owner decisions applied (2026-11-04, later the same day)

| Decision | Change | Commit |
|---|---|---|
| Q2 reliability floor | general floor W 1.8 -> 1.5 (`HFPTS_MIN_W`); markets with a lower own floor (1.4) keep it; the pure skill keeps 1.8; `RELIABILITY(W<x)` and the report show each market's real floor | e0bf266d |
| Q3 pattern test | agreement 80% -> 70% (`HFPTS_PAT_AGREE`); hit 60% and spread 0.09 unchanged; the renderer reads the engine's `method.cfg.pat_agree_min` for its flags check, Elite bar and Elite note (the engine has no separate Elite agreement bar) | e0bf266d |
| Q6 youth entity | scraper writes `teamProfiles.uid / suffix / sex`; `id_proven_entity` clears a "different team" warning only when the Sportradar doc's name + suffix (U20 / U23 ...) or sex matches the listed side; never admits a real mismatch | e0bf266d |
| Q4 women | unchanged (off) | - |
| Q5 lower-confidence tier | first "report only", then changed by the owner to **booked**: slip kind `LOWCONF` ("Lower confidence", 40 max, no Core), engine + renderer + settlement + contract (60947bc6) and TypeScript booking / caption / guard (a5f78444) | 60947bc6, a5f78444 |

One side effect was found and fixed on the way: with W 1.5 and 70% agreement, two long-price / refund legs (Pohang v Gamba DNB
Away @ 1.53, Lucchese v Sestri X2 @ 2.15) qualified with a blended chance under 50%, and the report's own value check turned the
page red. The engine's pattern rule reads the STATS probability (>= 60%; pinned by
`test_pattern_qualifier_reads_the_unclipped_stats_probability`), so the renderer's 50% floor now reads the stats probability too.

### Re-measured on the 11-04 snapshot (verifier off; baseline = the offline reproduction of the 06:36 production run)

| Run | PICK fixtures | NO_BET | of which booked in Lower confidence | Top best 40 | Results | Goals | Halves | Corners | BTTS | Lower confidence |
|---|---|---|---|---|---|---|---|---|---|---|
| before (offline reproduction) | 20 | 107 | - | 19 | 4 | 1 | 9 | 5 | 1 | - |
| all decisions, snapshot as scraped | 44 | 83 | 40 | 40 | 17 | 6 | 17 | 12 | 5 | 40 (43 fixtures qualified, capped at 40) |
| all decisions + goal rows 6-10 and team ids from the live source | 48 | 82 | 39 | 40 | 24 | 8 | 17 | 12 | 3 | 39 (all that qualified) |

In the second run the 3 youth fixtures that had been flagged "different team" are analysed (the team ids clear the warning) and stop
at "youth / reserve match". The Lower confidence code of the scraped run: 40 legs, odds 1.25-2.45, model value -5.9% to +4.0%,
the rules its legs failed: reliability 24, pattern 13, stats-over-price 1, thin 1, slip caps 1. **P(all 40 win) = 8e-10
(combined odds about 23 million): as one accumulator it is a lottery ticket, not a bet.** The production file
`ORACLE Agent/.tmp/oracle_engine/method_2026-11-04.json` was re-written at 16:24 by the deployment of e0bf266d, so the
"production 110" numbers above come from the 06:36 file read earlier in this audit.

### Which fixtures now reach each slip (* = no selection before the fixes)


### snapshot as scraped (* = fixture had no selection before the fixes)

- **Top best 40** (40 legs, 21 *): Venados  FC v Atletico Morelia Goal Bounds - Away 1-3+ @ 1.25; Victoria United Limbe v Coton Sport de Garoua Over/Under Over 1.5 @ 1.34 *; KV Kortrijk v Yellow-Red KV Mechelen Goal Bounds - Away 1-3+ @ 1.29; CD Bala Azul v Atletico Santa Cruz Goal Bounds - Away 1-3+ @ 1.36 *; FC Pohang Steelers v Gamba Osaka Over/Under Over 1.5 @ 1.26 *; Enugu Rangers International FC v Bendel Insurance FC Goal Bounds 2-5+ @ 1.37; Leningradets v FC Ska-Khabarovsk Over/Under Over 1.5 @ 1.38; Al-Taawoun FC v AL Faisaly (Jor) Over/Under Over 1.5 @ 1.25 *; FK Tauras Taurage v FK Minija 2017 Both Halves Under 1.5 No @ 1.32; Libertad Asuncion v Cerro Porteno Goal Bounds - Home 1-3+ @ 1.28; Cucuta Deportivo FC v Independiente Santa Fe Over/Under Over 1.5 @ 1.31; Szeged-Csanad Grosics Akademia v Bvsc-Zuglo Goal Bounds 2-5+ @ 1.4 *; Somaspor v Sebat Genclik Spor Over/Under Over 2.5 @ 1.58; RB Leipzig v Man City Over/Under Over 3 @ 1.45 *; CD Estrella Roja v FC Motagua Tegucigalpa Both Halves Under 1.5 No @ 1.4; Deportes Union La Calera v Coquimbo Unido Over/Under Over 1.5 @ 1.33; Al-Muharraq SC v Al Jazira (UAE) Both Halves Under 1.5 No @ 1.5 *; Olancho FC v Lobos UPNFM Goal Bounds - Away 1-3+ @ 1.41; Al Wahda FC (UAE) v AL-Khaldiya SC Goal Bounds 3-5+ @ 1.56 *; Wrexham AFC v Middlesbrough FC Goal Bounds - Home 1-3+ @ 1.39; Primeiro de Agosto v Wiliete SC Goal Bounds - Away 1-3+ @ 1.5 *; CA Paranaense PR v CR Vasco da Gama RJ Over/Under Over 2 @ 1.36; Melbourne Victory FC v Persib Bandung Goal Bounds - Away 1-3+ @ 1.44 *; Fenerbahce Istanbul v Liverpool GG/NG Yes @ 1.55 *; Rennes v Olympiacos Away Team Or Over 2.5 Yes @ 1.43 *; Royal Francs Borains v FCV Dender EH Double Chance Home or Away @ 1.28 *; Porto v Napoli Home Team Or Over 2.5 Yes @ 1.32 *; Borussia Dortmund v Betis Away Team Total Corners Over 2.5 @ 1.34 *; Viking FK v Sabah Masazir Away Team Total Corners Over 2.5 @ 1.37 *; Oxford United v Reading FC Away Team Total Corners Over 3.5 @ 1.34; AEK Athens v Real Madrid Home Team Total Corners Over 2.5 @ 1.5 *; Liga Desportiva De Sofala v AD Vilankulo Double Chance Home or Away @ 1.35 *; Tallinna FC Flora v Tartu JK Welco 1st Half - Over/Under Over 1.5 @ 1.71; CA Nacional Potosi v Oriente Petrolero Away Team Or Over 2.5 Yes @ 1.38; Cardiff City v West Ham Handicap Home (+1.0) @ 1.49; MFk Dukla Banska Bystrica v AS Trencin Double Chance Home or Draw @ 1.39 *; Lens v Como 1907 Home Team Total Corners Over 3.5 @ 1.45 *; Al Masry Club v Petrojet FC Double Chance Draw or Away @ 1.73 *; Bristol City v Wolves Away Team Total Corners Over 4.5 @ 1.53; CR Flamengo RJ v Gremio FB Porto Alegrense RS Away Team Total Corners Over 2.5 @ 1.7
- **Bankers Core** (1 legs, 1 *): RB Leipzig v Man City Goal Bounds - Home 1-3+ @ 1.3 *
- **Goals** (6 legs, 5 *): Al-Taawoun FC v AL Faisaly (Jor) Over/Under Over 1.5 @ 1.25 *; RB Leipzig v Man City Over/Under Over 3 @ 1.45 *; Al-Muharraq SC v Al Jazira (UAE) Both Halves Under 1.5 No @ 1.5 *; Al Wahda FC (UAE) v AL-Khaldiya SC Goal Bounds 3-5+ @ 1.56 *; Wrexham AFC v Middlesbrough FC Goal Bounds - Home 1-3+ @ 1.39; Al Rayyan SC v Al Nahda Goal Bounds - Away 1-3+ @ 1.58 *
- **BTTS/GG** (5 legs, 2 *): Al Wahda FC (UAE) v AL-Khaldiya SC GG/NG Yes @ 1.63 *; Venados  FC v Atletico Morelia GG/NG Yes @ 1.47; Somaspor v Sebat Genclik Spor GG/NG Yes @ 1.63; Fenerbahce Istanbul v Liverpool GG/NG Yes @ 1.55 *; CA Paranaense PR v CR Vasco da Gama RJ GG/NG Yes @ 1.65
- **Corners** (12 legs, 7 *): Rennes v Olympiacos Corners - Over/Under Over 7.5 @ 1.32 *; Borussia Dortmund v Betis Away Team Total Corners Over 2.5 @ 1.34 *; Fenerbahce Istanbul v Liverpool Home Team Total Corners Over 2.5 @ 1.31 *; Viking FK v Sabah Masazir Away Team Total Corners Over 2.5 @ 1.37 *; Cardiff City v West Ham Home Team Total Corners Over 3.5 @ 1.34; Oxford United v Reading FC Away Team Total Corners Over 3.5 @ 1.34; AEK Athens v Real Madrid Home Team Total Corners Over 2.5 @ 1.5 *; Cucuta Deportivo FC v Independiente Santa Fe Away Team Total Corners Over 3.5 @ 1.39; RB Leipzig v Man City Home Team Total Corners Over 2.5 @ 1.38 *; Bristol City v Wolves Away Team Total Corners Over 4.5 @ 1.53; CR Flamengo RJ v Gremio FB Porto Alegrense RS Away Team Total Corners Over 2.5 @ 1.7; Lens v Como 1907 Corners - Over/Under Over 8.5 @ 1.59 *
- **Halves** (17 legs, 6 *): Somaspor v Sebat Genclik Spor Both Halves Under 1.5 No @ 1.35; FK Tauras Taurage v FK Minija 2017 Both Halves Under 1.5 No @ 1.32; CD Estrella Roja v FC Motagua Tegucigalpa Both Halves Under 1.5 No @ 1.4; Al-Muharraq SC v Al Jazira (UAE) Both Halves Under 1.5 No @ 1.5 *; Libertad Asuncion v Cerro Porteno Both Halves Under 1.5 No @ 1.51; KV Kortrijk v Yellow-Red KV Mechelen 1st Half - Over/Under Over 0.5 @ 1.37; Leningradets v FC Ska-Khabarovsk 2nd Half - Total Over 0.5 @ 1.28; CA Paranaense PR v CR Vasco da Gama RJ 1st Half - Over/Under Over 0.5 @ 1.35; Al Wahda FC (UAE) v AL-Khaldiya SC 1st Half - Over/Under Over 0.5 @ 1.27 *; Deportes Union La Calera v Coquimbo Unido 2nd Half - Total Over 0.5 @ 1.25; Venados  FC v Atletico Morelia 1st Half - Over/Under Over 0.5 @ 1.27; Sportivo Ameliano v Club Guarani Asuncion 2nd Half - Total Over 0.5 @ 1.26; Szeged-Csanad Grosics Akademia v Bvsc-Zuglo 2nd Half - Total Over 0.5 @ 1.29 *; SK Artis Brno v Bohemians Prague 1905 1st Half - Over/Under Over 0.5 @ 1.36 *; Tallinna FC Flora v Tartu JK Welco 1st Half - Over/Under Over 1.5 @ 1.71; AEK Athens v Real Madrid 2nd Half - Total Over 1.5 @ 1.53 *; Fenerbahce Istanbul v Liverpool 2nd Half - Total Over 1.5 @ 1.63 *
- **Defence & Results** (17 legs, 11 *): Lens v Como 1907 Double Chance Home or Away @ 1.28 *; Cucuta Deportivo FC v Independiente Santa Fe Double Chance Home or Away @ 1.32; Rennes v Olympiacos Away Team Or Over 2.5 Yes @ 1.43 *; FC Pohang Steelers v Gamba Osaka Double Chance Draw or Away @ 1.31 *; Royal Francs Borains v FCV Dender EH Double Chance Home or Away @ 1.28 *; Melbourne Victory FC v Persib Bandung Handicap Away (+0.5) @ 1.77 *; KV Kortrijk v Yellow-Red KV Mechelen Double Chance Home or Away @ 1.32; Porto v Napoli Home Team Or Over 2.5 Yes @ 1.32 *; CD Estrella Roja v FC Motagua Tegucigalpa Double Chance Home or Away @ 1.25; CA Nacional Potosi v Oriente Petrolero Away Team Or Over 2.5 Yes @ 1.38; Cardiff City v West Ham Handicap Home (+1.0) @ 1.49; MFk Dukla Banska Bystrica v AS Trencin Double Chance Home or Draw @ 1.39 *; Al Masry Club v Petrojet FC Double Chance Draw or Away @ 1.73 *; Libertad Asuncion v Cerro Porteno Double Chance Draw or Away @ 1.47; Szeged-Csanad Grosics Akademia v Bvsc-Zuglo Double Chance Draw or Away @ 1.58 *; SK Artis Brno v Bohemians Prague 1905 Double Chance Draw or Away @ 1.44 *; Gorilla FC v Gicumbi FC Handicap Away (+0.5) @ 1.6 *
- **Lower confidence** (40 legs, 40 *): Doxa Katokopias v Olympiakos Nicosia Handicap Home (+1.0) @ 1.38 *; Red Arrows v Nkwazi Draw No Bet Home @ 1.26 *; Kuwait SC v PFC Nasaf Double Chance Home or Draw @ 1.45 *; Persikad Depok v Persiku Kudus Both Halves Under 1.5 No @ 1.25 *; Zed FC v Talaea El Gaish 2nd Half - Total Over 0.5 @ 1.37 *; PSS Sleman v PSGC Ciamis Both Halves Under 1.5 No @ 1.42 *; Buriram United v Kashima Antlers Double Chance Home or Away @ 1.26 *; FC Cabinda v Kabuscorp SCP Excluded Goals 1 @ 1.29 *; Etoile de Lest v Musanze FC Excluded Goals 1 @ 1.27 *; Zanaco FC v FC Muza Excluded Goals 1 @ 1.3 *; Nkana FC v Kansanshi Dynamos Excluded Goals 1 @ 1.27 *; Metropolitanos FC v Carabobo FC Both Halves Under 1.5 No @ 1.46 *; FC Yenisey Krasnoyarsk v FC Nizhny Novgorod Over/Under Over 1.5 @ 1.25 *; PSV Eindhoven v Club Brugge Double Chance Draw or Away @ 1.77 *; Ghazl El Mahallah v Al Ittihad Al Sakandary Double Chance Home or Away @ 1.39 *; Bugesera FC v Amagaju Excluded Goals 1 @ 1.27 *; Dynamo de Douala v Gazelle FA de Garoua Over/Under Over 1.5 @ 1.31 *; Portuguesa FC v Deportivo La Guaira Handicap Away (+0.5) @ 1.46 *; Java United FC v FC Adhyaksa Bekasi Goal Bounds - Away 1-3+ @ 1.63 *; FC Schaffhausen v FC Biel-Bienne Double Chance Home or Away @ 1.26 *; Persik Kediri v Persis Solo Goal Bounds - Away 1-3+ @ 1.61 *; RSC Anderlecht Futures v Koninklijke Lierse Sportkring Double Chance Draw or Away @ 1.45 *; Lucchese Calcio v USD Sestri Levante 1919 Double Chance Draw or Away @ 2.15 *; CS Maruinense SE v Socorro SC SE Over/Under Over 2.5 @ 1.8 *; Slavia Prague v Arsenal Home Team Total Corners Over 2.5 @ 1.62 *; AS Far Rabat v Raja Casablanca Athletic Draw No Bet Home @ 1.27 *; Etincelles FC v SC Kiyovu  Draw No Bet Away @ 1.5 *; Mendiola FC v Dynamic Herb Cebu FC Goal Bounds 3-5+ @ 1.3 *; KF Dinamo Ferizaj v KF Vellaznimi Handicap Away (+0.5) @ 1.67 *; TJ Slavoj Boleraz v MFK Skalica GG/NG Yes @ 1.89 *; Kataka FC v URA FC 1X2 - 1UP Away @ 1.37 *; NK Litija v NK Tolmin Draw No Bet Home @ 1.46 *; Alcantarilla FC v SFC Minerva Double Chance Draw or Away @ 1.67 *; Fraijanes FC v Huehuetecos FC Double Chance Draw or Away @ 1.77 *; UD Do Songo v Ferroviario de Lichinga Double Chance Draw or Away @ 2.25 *; Kampala Capital City Authority FC v Maroons FC Goal Bounds - Away 1-3+ @ 1.97 *; AL Shamal Future v Al Mesaimeer Double Chance Home or Draw @ 2.45 *; Arkadag FK v Gol Gohar Sirjan FC Double Chance Draw or Away @ 1.64 *; FC Drita v FC Prishtina Handicap Away (+0.5) @ 1.69 *; FK Majevica Lopare v FK Sutjeska Foca Double Chance Draw or Away @ 2.45 *

### with goal rows 6-10 and team ids (live source) (* = fixture had no selection before the fixes)

- **Top best 40** (40 legs, 24 *): Victoria United Limbe v Coton Sport de Garoua Over/Under Over 1.5 @ 1.34 *; Libertad Asuncion v Cerro Porteno Goal Bounds - Home 1-3+ @ 1.28; Somaspor v Sebat Genclik Spor Both Halves Under 1.5 No @ 1.35; Persikad Depok v Persiku Kudus Both Halves Under 1.5 No @ 1.25 *; Tallinna FC Flora v Tartu JK Welco Over/Under Over 2.5 @ 1.26; Leningradets v FC Ska-Khabarovsk Goal Bounds 2-5+ @ 1.37; Enugu Rangers International FC v Bendel Insurance FC Goal Bounds 2-5+ @ 1.37; Viking FK v Sabah Masazir Over/Under Over 2.5 @ 1.33 *; Al-Taawoun FC v AL Faisaly (Jor) Over/Under Over 1.5 @ 1.25 *; Cucuta Deportivo FC v Independiente Santa Fe Over/Under Over 1.5 @ 1.31; AEK Athens v Real Madrid Goal Bounds 3-5+ @ 1.27 *; Primeiro de Agosto v Wiliete SC Goal Bounds - Away 1-3+ @ 1.5 *; Borussia Dortmund v Betis Goal Bounds - Away 1-3+ @ 1.32 *; Szeged-Csanad Grosics Akademia v Bvsc-Zuglo Goal Bounds 2-5+ @ 1.4 *; RB Leipzig v Man City Over/Under Over 3 @ 1.45 *; Kuwait SC v PFC Nasaf Both Halves Under 1.5 No @ 1.48 *; Al Rayyan SC v Al Nahda Goal Bounds - Away 1-3+ @ 1.58 *; Olancho FC v Lobos UPNFM Goal Bounds - Away 1-3+ @ 1.41; Porto v Napoli Both Halves Under 1.5 No @ 1.45 *; Venados  FC v Atletico Morelia GG/NG Yes @ 1.47; Persik Kediri v Persis Solo Goal Bounds - Away 1-3+ @ 1.61 *; Wrexham AFC v Middlesbrough FC Goal Bounds - Home 1-3+ @ 1.39; CD Bala Azul v Atletico Santa Cruz Goal Bounds - Home 1-3+ @ 1.37 *; Zanaco FC v FC Muza Goal Bounds - Away 1-3+ @ 1.68 *; Kataka FC v URA FC Goal Bounds - Home 1-3+ @ 1.61 *; Doxa Katokopias v Olympiakos Nicosia Double Chance Home or Draw @ 1.65 *; Rennes v Olympiacos Corners - Over/Under Over 7.5 @ 1.32 *; KV Kortrijk v Yellow-Red KV Mechelen Double Chance Home or Away @ 1.32; Fenerbahce Istanbul v Liverpool Home Team Total Corners Over 2.5 @ 1.31 *; Oxford United v Reading FC Away Team Total Corners Over 3.5 @ 1.34; Liga Desportiva De Sofala v AD Vilankulo Double Chance Home or Away @ 1.35 *; CA Paranaense PR v CR Vasco da Gama RJ Double Chance Home or Away @ 1.3; MFk Dukla Banska Bystrica v AS Trencin Double Chance Home or Draw @ 1.39 *; CA Nacional Potosi v Oriente Petrolero Away Team Or Over 2.5 Yes @ 1.38; FC Pohang Steelers v Gamba Osaka Draw No Bet Away @ 1.53 *; Lens v Como 1907 Home Team Total Corners Over 3.5 @ 1.45 *; Bristol City v Wolves Away Team Total Corners Over 4.5 @ 1.53; CR Flamengo RJ v Gremio FB Porto Alegrense RS Away Team Total Corners Over 2.5 @ 1.7; Cardiff City v West Ham Away To Win Either Half Yes @ 1.46; Slavia Prague v Arsenal Home Team Or Over 2.5 Yes @ 1.52 *
- **Bankers Core** (1 legs, 1 *): RB Leipzig v Man City Goal Bounds - Home 1-3+ @ 1.3 *
- **Goals** (8 legs, 7 *): Al-Taawoun FC v AL Faisaly (Jor) Over/Under Over 1.5 @ 1.25 *; AEK Athens v Real Madrid Goal Bounds 3-5+ @ 1.27 *; Borussia Dortmund v Betis Goal Bounds - Away 1-3+ @ 1.32 *; RB Leipzig v Man City Over/Under Over 3 @ 1.45 *; Al Rayyan SC v Al Nahda Goal Bounds - Away 1-3+ @ 1.58 *; Porto v Napoli Both Halves Under 1.5 No @ 1.45 *; Wrexham AFC v Middlesbrough FC Goal Bounds - Home 1-3+ @ 1.39; Lens v Como 1907 Over/Under Over 2.5 @ 1.55 *
- **BTTS/GG** (3 legs, 1 *): Venados  FC v Atletico Morelia GG/NG Yes @ 1.47; Somaspor v Sebat Genclik Spor GG/NG Yes @ 1.63; Al Wahda FC (UAE) v AL-Khaldiya SC GG/NG Yes @ 1.63 *
- **Corners** (12 legs, 7 *): Rennes v Olympiacos Corners - Over/Under Over 7.5 @ 1.32 *; Borussia Dortmund v Betis Away Team Total Corners Over 2.5 @ 1.34 *; Fenerbahce Istanbul v Liverpool Home Team Total Corners Over 2.5 @ 1.31 *; Viking FK v Sabah Masazir Away Team Total Corners Over 2.5 @ 1.37 *; Cardiff City v West Ham Home Team Total Corners Over 3.5 @ 1.34; Oxford United v Reading FC Away Team Total Corners Over 3.5 @ 1.34; AEK Athens v Real Madrid Home Team Total Corners Over 2.5 @ 1.5 *; Cucuta Deportivo FC v Independiente Santa Fe Away Team Total Corners Over 3.5 @ 1.39; RB Leipzig v Man City Home Team Total Corners Over 2.5 @ 1.38 *; Bristol City v Wolves Away Team Total Corners Over 4.5 @ 1.53; CR Flamengo RJ v Gremio FB Porto Alegrense RS Away Team Total Corners Over 2.5 @ 1.7; Lens v Como 1907 Corners - Over/Under Over 8.5 @ 1.59 *
- **Halves** (17 legs, 7 *): Somaspor v Sebat Genclik Spor Both Halves Under 1.5 No @ 1.35; Persikad Depok v Persiku Kudus Both Halves Under 1.5 No @ 1.25 *; Kuwait SC v PFC Nasaf Both Halves Under 1.5 No @ 1.48 *; Porto v Napoli Both Halves Under 1.5 No @ 1.45 *; Libertad Asuncion v Cerro Porteno Both Halves Under 1.5 No @ 1.51; Doxa Katokopias v Olympiakos Nicosia 1st Half - Over/Under Over 0.5 @ 1.3 *; KV Kortrijk v Yellow-Red KV Mechelen 1st Half - Over/Under Over 0.5 @ 1.37; Wrexham AFC v Middlesbrough FC 1st Half - Over/Under Over 0.5 @ 1.31; Leningradets v FC Ska-Khabarovsk 2nd Half - Total Over 0.5 @ 1.28; Venados  FC v Atletico Morelia 1st Half - Over/Under Over 0.5 @ 1.27; CA Paranaense PR v CR Vasco da Gama RJ 1st Half - Over/Under Over 0.5 @ 1.35; Sportivo Ameliano v Club Guarani Asuncion 2nd Half - Total Over 0.5 @ 1.26; Deportes Union La Calera v Coquimbo Unido 2nd Half - Total Over 0.5 @ 1.25; Szeged-Csanad Grosics Akademia v Bvsc-Zuglo 2nd Half - Total Over 0.5 @ 1.29 *; AEK Athens v Real Madrid 2nd Half - Total Over 1.5 @ 1.53 *; Cardiff City v West Ham Away To Win Either Half Yes @ 1.46; Fenerbahce Istanbul v Liverpool 2nd Half - Total Over 1.5 @ 1.63 *
- **Defence & Results** (24 legs, 17 *): Viking FK v Sabah Masazir Away Team Or Over 2.5 Yes @ 1.26 *; Rennes v Olympiacos Away Team Or Over 2.5 Yes @ 1.43 *; Lens v Como 1907 Double Chance Home or Away @ 1.28 *; Cucuta Deportivo FC v Independiente Santa Fe Double Chance Home or Away @ 1.32; Doxa Katokopias v Olympiakos Nicosia Double Chance Home or Draw @ 1.65 *; Bristol City v Wolves Handicap Home (+1.0) @ 1.35; Porto v Napoli Home Team Or Over 2.5 Yes @ 1.32 *; Liga Desportiva De Sofala v AD Vilankulo Double Chance Home or Away @ 1.35 *; Borussia Dortmund v Betis Away Team Or Over 2.5 Yes @ 1.34 *; Fenerbahce Istanbul v Liverpool Home Team Or Over 2.5 Yes @ 1.28 *; CA Paranaense PR v CR Vasco da Gama RJ Double Chance Home or Away @ 1.3; MFk Dukla Banska Bystrica v AS Trencin Double Chance Home or Draw @ 1.39 *; CA Nacional Potosi v Oriente Petrolero Away Team Or Over 2.5 Yes @ 1.38; KV Kortrijk v Yellow-Red KV Mechelen Double Chance Draw or Away @ 1.51; FC Pohang Steelers v Gamba Osaka Draw No Bet Away @ 1.53 *; Leningradets v FC Ska-Khabarovsk Home Team Or Over 2.5 Yes @ 1.51; Cardiff City v West Ham Away To Win Either Half Yes @ 1.46; Slavia Prague v Arsenal Home Team Or Over 2.5 Yes @ 1.52 *; Al Masry Club v Petrojet FC Handicap Away (+0.5) @ 1.78 *; Szeged-Csanad Grosics Akademia v Bvsc-Zuglo Home Team Or Over 2.5 Yes @ 1.52 *; Ghazl El Mahallah v Al Ittihad Al Sakandary Double Chance Home or Away @ 1.39 *; SK Artis Brno v Bohemians Prague 1905 Away Team Or Over 2.5 Yes @ 1.41 *; Lucchese Calcio v USD Sestri Levante 1919 Double Chance Draw or Away @ 2.15 *; RSC Anderlecht Futures v Koninklijke Lierse Sportkring Double Chance Home or Away @ 1.27 *
- **Lower confidence** (39 legs, 37 *): Royal Francs Borains v FCV Dender EH Double Chance Home or Away @ 1.28 *; Zed FC v Talaea El Gaish 2nd Half - Total Over 0.5 @ 1.37 *; Red Arrows v Nkwazi Draw No Bet Home @ 1.26 *; PSS Sleman v PSGC Ciamis Both Halves Under 1.5 No @ 1.42 *; FC Yenisey Krasnoyarsk v FC Nizhny Novgorod Over/Under Over 1.5 @ 1.25 *; Nkana FC v Kansanshi Dynamos Excluded Goals 1 @ 1.27 *; Melbourne Victory FC v Persib Bandung Double Chance Home or Away @ 1.29 *; FK Tauras Taurage v FK Minija 2017 Both Halves Under 1.5 No @ 1.32; Be1 Nfa v FK Atmosfera Both Halves Under 1.5 No @ 1.33 *; FC Schaffhausen v FC Biel-Bienne Double Chance Home or Away @ 1.26 *; FC Cabinda v Kabuscorp SCP Excluded Goals 1 @ 1.29 *; CD Estrella Roja v FC Motagua Tegucigalpa Away Team Or Over 2.5 Yes @ 1.29; Java United FC v FC Adhyaksa Bekasi Goal Bounds - Away 1-3+ @ 1.63 *; Etoile de Lest v Musanze FC Excluded Goals 1 @ 1.27 *; Portuguesa FC v Deportivo La Guaira 1st Half - Over/Under Over 0.5 @ 1.44 *; Dynamo de Douala v Gazelle FA de Garoua Over/Under Over 1.5 @ 1.31 *; Buriram United v Kashima Antlers 1st Half - Over/Under Over 0.5 @ 1.32 *; Bugesera FC v Amagaju Excluded Goals 1 @ 1.27 *; PSV Eindhoven v Club Brugge 1X2 - 1UP Away @ 1.77 *; CS Maruinense SE v Socorro SC SE Over/Under Over 2.5 @ 1.8 *; Etincelles FC v SC Kiyovu  Draw No Bet Away @ 1.5 *; Metropolitanos FC v Carabobo FC Both Halves Under 1.5 No @ 1.46 *; Mendiola FC v Dynamic Herb Cebu FC Goal Bounds 3-5+ @ 1.3 *; AS Far Rabat v Raja Casablanca Athletic Draw No Bet Home @ 1.27 *; TJ Slavoj Boleraz v MFK Skalica GG/NG Yes @ 1.89 *; Arkadag FK v Gol Gohar Sirjan FC Draw No Bet Home @ 1.45 *; Gorilla FC v Gicumbi FC Handicap Away (+0.5) @ 1.6 *; Al-Muharraq SC v Al Jazira (UAE) Goal Bounds - Home 1-3+ @ 1.49 *; Alcantarilla FC v SFC Minerva Double Chance Draw or Away @ 1.67 *; UD Do Songo v Ferroviario de Lichinga Double Chance Draw or Away @ 2.25 *; KF Dinamo Ferizaj v KF Vellaznimi Double Chance Draw or Away @ 1.6 *; Fraijanes FC v Huehuetecos FC Double Chance Draw or Away @ 1.77 *; FC Drita v FC Prishtina Double Chance Draw or Away @ 1.61 *; Kampala Capital City Authority FC v Maroons FC Goal Bounds - Away 1-3+ @ 1.97 *; AL Shamal Future v Al Mesaimeer Double Chance Home or Draw @ 2.45 *; MC Alger v MC Oran Double Chance Draw or Away @ 2.15 *; FK Majevica Lopare v FK Sutjeska Foca Double Chance Draw or Away @ 2.45 *; AL Hilal (SDN) v Rayon Sports FC Double Chance Draw or Away @ 1.91 *; AL Bidda SC v Muaither SC Draw No Bet Home @ 1.97 *

## Appendix A - every production no-selection fixture by bucket

Columns: SportyBet live open markets / allowed outcomes in 1.25-2.50; the snapshot's allowed outcomes in band; engine rows
priced / gated / slip-eligible / pattern-ok; the best row (furthest through the rules): market @ odds, stats vs the price's fair
chance, number of sources, baseline W / its floor, EV, failed gates, failed pattern tests.

| Bucket | Fixtures |
|---|---|
| (iv) gates: no market passes sources / reliability / stats-over-price | 52 |
| (v) BUG thin-fixture filter read the competition table (3 games) instead of the team history | 26 |
| (iv) pattern test (60% hit, spread < 0.09, 80% agreement) fails on every gated leg | 11 |
| (iii) no stats block: Sportradar has no match_info for the fixture | 8 |
| policy: youth / reserve (one is a BUG: NB II is a senior league) | 6 |
| caps / verifier: qualified legs, not taken | 5 |
| (iii) entity mismatch: stats name the senior club for a U20/U23 side | 3 |
| (ii) every allowed market priced outside 1.25-2.50 | 3 |
| policy: women's match | 3 |
| policy: youth (and thin) | 2 |
| policy: women's (and thin) | 2 |
| kick-off within 25 minutes | 1 |
| **total** | **122** |

### (iv) gates: no market passes sources / reliability / stats-over-price (52)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| AEK Athens v Real Madrid | UEFA Youth League | 200 / 10 | 10 | 10 / 0 / 0 / 0 | Result/Goals Combos | AEK Athens or Over 2.5 - Yes @ 1.34, 75% vs 69%, n 4, W 1.15/1.8, EV -5.6%, fails W<floor |
| Viking FK v Sabah Masazir | UEFA Youth League | 215 / 7 | 7 | 7 / 0 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.25, 66% vs 75%, n 8, W 2.09/1.8, EV -10.7%, fails GAP; pattern: sd>=0.09, agree<80%, ev<-6% |
| FC Seoul v The Cong - Viettel FC | AFC Champions League Two | 152 / 6 | 6 | 6 / 0 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.37, 55% vs 69%, n 11, W 2.79/1.8, EV -14.8%, fails GAP; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| Arkadag FK v Gol Gohar Sirjan FC | AFC Champions League Two | 198 / 24 | 24 | 24 / 0 / 0 / 0 | FH/SH Goals | 2nd Half Over 0.5 @ 1.34, 65% vs 69%, n 8, W 2.6/1.8, EV -9.8%, fails GAP; pattern: sd>=0.09, agree<80%, ev<-6% |
| Ghazl El Mahallah v Al Ittihad Al Sakandary | Egypt Cup | 145 / 19 | 19 | 19 / 0 / 0 / 0 | Double Chance | Ghazl El Mahallah or Al Ittihad Al Sakandary (12) @ 1.39, 70% vs 66%, n 7, W 1.57/1.8, EV -5.6%, fails W<floor |
| FC Schaffhausen v FC Biel-Bienne | Promotion League | 72 / 9 | 9 | 9 / 0 / 0 / 0 | Double Chance | FC Schaffhausen or FC Biel-Bienne (12) @ 1.26, 77% vs 74%, n 10, W 1.65/1.8, EV -5.6%, fails W<floor; pattern: sd>=0.09 |
| AS Far Rabat v Raja Casablanca Athletic | Botola Pro D1 | 196 / 20 | 19 | 19 / 0 / 0 / 0 | FH/SH Goals | 2nd Half Over 0.5 @ 1.27, 72% vs 73%, n 8, W 2.65/1.8, EV -8.3%, fails GAP; pattern: ev<-6% |
| Sparta Prague B v FC Viktoria Plzen B | CFL | 84 / 14 | 14 | 14 / 0 / 0 / 0 | Goal Bounds | FC Viktoria Plzen B goals 1-3+ @ 1.27, 77% vs 72%, n 9, W 1.53/1.8, EV -5.6%, fails W<floor |
| Rakow II Czestochowa v MKS Kluczbork | III Liga, Group 3 | 63 / 12 | 12 | 12 / 0 / 0 / 0 | Double Chance | Rakow II Czestochowa or MKS Kluczbork (12) @ 1.26, 78% vs 73%, n 13, W 1.7/1.8, EV -5.1%, fails W<floor |
| MFk Dukla Banska Bystrica v AS Trencin | Slovensky Pohar | 104 / 15 | 15 | 15 / 0 / 0 / 0 | Double Chance | MFk Dukla Banska Bystrica or Draw (1X) @ 1.39, 72% vs 67%, n 7, W 1.57/1.8, EV -4.6%, fails W<floor |
| Doxa Katokopias v Olympiakos Nicosia | Cyprus Cup | 156 / 16 | 19 | 19 / 0 / 0 / 0 | Asian Handicap | Doxa Katokopias +1 @ 1.38, 91% vs 68%, n 7, W 1.45/1.8, EV -2.5%, fails W<floor |
| CA Aldosivi Reserve v CA Barracas Central Reserve | Primera LPF, Reserves | 18 / 9 | 9 | 9 / 0 / 0 / 0 | Asian Handicap | CA Barracas Central Reserve +0.5 @ 1.57, 63% vs 57%, n 12, W 1.76/1.8, EV -5.9%, fails W<floor; pattern: sd>=0.09, agree<80% |
| CA Union Santa Fe Reserve v CD Godoy Cruz | Primera LPF, Reserves | 18 / 8 | 8 | 8 / 0 / 0 / 0 | Asian Handicap | CD Godoy Cruz +0.5 @ 1.77, 56% vs 51%, n 14, W 1.77/1.8, EV -6.0%, fails W<floor; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| Deportivo Riestra Afbc Reserve v CA Quilmes Reserve | Primera LPF, Reserves | 18 / 5 | 5 | 5 / 0 / 0 / 0 | Goal Bounds | Total goals 2-5+ @ 1.31, 72% vs 70%, n 11, W 1.62/1.8, EV -7.4%, fails W<floor; pattern: sd>=0.09, ev<-6% |
| Gimnasia de la Plata Reserve v Gimnasia de Mendoza Reserve | Primera LPF, Reserves | 18 / 9 | 9 | 9 / 0 / 0 / 0 | Asian Handicap | Gimnasia de Mendoza Reserve +0.5 @ 1.5, 75% vs 60%, n 12, W 1.62/1.8, EV -4.5%, fails W<floor; pattern: sd>=0.09 |
| San Martin de San Juan Reserve v CA Central Cordoba SE Reserve | Primera LPF, Reserves | 18 / 7 | 7 | 7 / 0 / 0 / 0 | Double Chance | San Martin de San Juan Reserve or CA Central Cordoba SE Reserve (12) @ 1.27, 80% vs 72%, n 13, W 1.58/1.8, EV -4.3%, fails W<floor |
| FC Drita v FC Prishtina | Superliga | 25 / 13 | 13 | 13 / 0 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.32, 60% vs 69%, n 18, W 4.24/1.8, EV -16.2%, fails GAP; pattern: hit<60%, agree<80%, ev<-6% |
| MC Alger v MC Oran | Ligue 1 | 181 / 16 | 16 | 16 / 0 / 0 / 0 | FH/SH Goals | 2nd Half Over 0.5 @ 1.38, 59% vs 67%, n 14, W 2.92/1.8, EV -14.2%, fails GAP; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| Kampala Capital City Authority FC v Maroons FC | Premier League | 85 / 9 | 9 | 9 / 0 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.29, 64% vs 71%, n 18, W 3.83/1.8, EV -13.4%, fails GAP; pattern: ev<-6% |
| Red Arrows v Nkwazi | Super League | 26 / 10 | 10 | 10 / 0 / 0 / 0 | DNB / No Bet | Red Arrows Draw No Bet @ 1.26, 80% vs 72%, n 7, W 0.89/1.8, EV -4.7%, fails W<floor; pattern: nfreq<2 |
| Liga Desportiva De Sofala v AD Vilankulo | Mocambola | 10 / 9 | 9 | 9 / 0 / 0 / 0 | Double Chance | Liga Desportiva De Sofala or AD Vilankulo (12) @ 1.35, 72% vs 67%, n 13, W 1.78/1.8, EV -5.9%, fails W<floor |
| UD Do Songo v Ferroviario de Lichinga | Mocambola | 10 / 4 | 4 | 4 / 0 / 0 / 0 | Double Chance | Draw or Ferroviario de Lichinga (X2) @ 2.25, 53% vs 40%, n 12, W 1.76/1.8, EV -0.8%, fails W<floor; pattern: hit<60%, agree<80% |
| Gaborone United v Enesia FC | Premier League | 10 / 2 | 2 | 2 / 0 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.71, 48% vs 54%, n 13, W 3.63/1.8, EV -14.4%, fails GAP; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| Bugesera FC v Amagaju | Premier League | 10 / 9 | 9 | 9 / 0 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.52, 60% vs 60%, n 12, W 3.08/1.8, EV -9.0%, fails GAP; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| Etincelles FC v SC Kiyovu  | Premier League | 10 / 8 | 8 | 8 / 0 / 0 / 0 | Double Chance | Etincelles FC or SC Kiyovu  (12) @ 1.33, 72% vs 68%, n 12, W 1.47/1.8, EV -6.7%, fails W<floor; pattern: sd>=0.09, ev<-6% |
| Gorilla FC v Gicumbi FC | Premier League | 10 / 9 | 9 | 9 / 0 / 0 / 0 | Double Chance | Gorilla FC or Draw (1X) @ 1.25, 76% vs 73%, n 13, W 1.6/1.8, EV -7.4%, fails W<floor; pattern: ev<-6% |
| AL Hilal (SDN) v Rayon Sports FC | Premier League | 10 / 6 | 6 | 6 / 0 / 0 / 0 | Double Chance | AL Hilal (SDN) or Rayon Sports FC (12) @ 1.25, 76% vs 73%, n 6, W 1.55/1.8, EV -7.8%, fails W<floor; pattern: sd>=0.09, ev<-6% |
| AL Nasr SC (OMA) v Sur SC | Omani League | 33 / 7 | 7 | 7 / 0 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.25, 70% vs 74%, n 16, W 3.81/1.8, EV -10.9%, fails GAP; pattern: ev<-6% |
| AL Bidda SC v Muaither SC | 2. Division | 54 / 11 | 11 | 11 / 0 / 0 / 0 | BTTS | BTTS - Yes @ 1.52, 53% vs 60%, n 14, W 3.76/1.8, EV -14.9%, fails GAP; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| Etihad AL Gharafa v Umm-Salal SC | 2. Division | 54 / 4 | 4 | 4 / 0 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.41, 50% vs 65%, n 13, W 2.81/1.8, EV -20.4%, fails GAP; pattern: hit<60%, agree<80%, ev<-6% |
| FC Cabinda v Kabuscorp SCP | Girabola | 25 / 11 | 11 | 11 / 0 / 0 / 0 | Double Chance | Draw or Kabuscorp SCP (X2) @ 1.61, 68% vs 57%, n 9, W 1.47/1.8, EV -2.4%, fails W<floor; pattern: sd>=0.09, agree<80% |
| KF Dinamo Ferizaj v KF Vellaznimi | Liga e Pare | 10 / 9 | 9 | 9 / 0 / 0 / 0 | Double Chance | KF Dinamo Ferizaj or KF Vellaznimi (12) @ 1.27, 74% vs 72%, n 10, W 1.77/1.8, EV -7.8%, fails W<floor; pattern: ev<-6% |
| FK Majevica Lopare v FK Sutjeska Foca | Prva Liga, Rep of Srpska | 25 / 5 | 5 | 5 / 0 / 0 / 0 | Double Chance | Draw or FK Sutjeska Foca (X2) @ 2.45, 44% vs 38%, n 8, W 1.53/1.8, EV -0.5%, fails W<floor; pattern: hit<60%, sd>=0.09, agree<80% |
| FC Zbrojovka Brno v FK Teplice | U19 1. Liga | 63 / 6 | 7 | 7 / 0 / 0 / 0 | Double Chance | FC Zbrojovka Brno or Draw (1X) @ 1.3, 74% vs 71%, n 11, W 1.49/1.8, EV -6.2%, fails W<floor; pattern: sd>=0.09, ev<-6% |
| SK Rapid Wien v SKN St. Polten W | Bundesliga, Women | 49 / 4 | 4 | 4 / 0 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.31, 60% vs 70%, n 15, W 3.91/1.8, EV -16.6%, fails GAP; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| NK Litija v NK Tolmin | 3. SNL | 25 / 9 | 9 | 9 / 0 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.48, 61% vs 62%, n 13, W 3.83/1.8, EV -8.9%, fails GAP; pattern: ev<-6% |
| Kaya FC v Melbourne City FC | AFC Women's Champions League | 34 / 1 | 1 | 1 / 0 / 0 / 0 | FH/SH Goals | 1st Half Over 1.5 @ 1.54, 54% vs 59%, n 7, W 1.63/1.8, EV -12.0%, fails W<floor+GAP; pattern: hit<60%, agree<80%, ev<-6% |
| Lekie Filles FC v Mamelodi Sundowns | CAF Champions League, Women | 25 / 7 | 7 | 7 / 0 / 0 / 0 | Double Chance | Lekie Filles FC or Draw (1X) @ 2.45, 61% vs 37%, n 3, W 0.23/1.8, EV -6.9%, fails SRC<4+W<floor; pattern: sd>=0.09, agree<80%, nfreq<2, ev<-6% |
| PSS Sleman v PSGC Ciamis | League Cup | 82 / 8 | 8 | 8 / 0 / 0 / 0 | Halves Specials | Both Halves Under 1.5 - No @ 1.42, 78% vs 65%, n 4, W 1.17/1.4, EV -5.0%, fails W<floor |
| Java United FC v FC Adhyaksa Bekasi | League Cup | 71 / 8 | 8 | 8 / 0 / 0 / 0 | Goal Bounds | FC Adhyaksa Bekasi goals 1-3+ @ 1.63, 66% vs 57%, n 4, W 1.17/1.8, EV -2.6%, fails W<floor |
| Persikad Depok v Persiku Kudus | League Cup | 71 / 7 | 7 | 7 / 0 / 0 / 0 | Halves Specials | Both Halves Under 1.5 - No @ 1.25, 82% vs 73%, n 4, W 1.17/1.4, EV -5.8%, fails W<floor |
| Persik Kediri v Persis Solo | League Cup | 71 / 8 | 8 | 8 / 0 / 0 / 0 | Halves Specials | Both Halves Under 1.5 - No @ 1.34, 74% vs 68%, n 4, W 1.17/1.4, EV -6.2%, fails W<floor; pattern: ev<-6% |
| Zed FC v Talaea El Gaish | League Cup | 104 / 12 | 12 | 12 / 0 / 0 / 0 | FH/SH Goals | 2nd Half Over 0.5 @ 1.37, 78% vs 67%, n 4, W 0.99/1.8, EV -5.5%, fails W<floor; pattern: nfreq<2 |
| Fraijanes FC v Huehuetecos FC | Primera Division | 38 / 7 | 7 | 7 / 0 / 0 / 0 | Double Chance | Draw or Huehuetecos FC (X2) @ 1.77, 62% vs 52%, n 7, W 1.48/1.8, EV -2.7%, fails W<floor; pattern: sd>=0.09, agree<80% |
| CS Maruinense SE v Socorro SC SE | Sergipano, Serie A2 | 63 / 13 | 13 | 13 / 0 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.25, 81% vs 73%, n 6, W 0.8/1.8, EV -6.6%, fails W<floor; pattern: sd>=0.09, nfreq<2, ev<-6% |
| Estanciano SE v AD Frei Paulistano SE | Sergipano, Serie A2 | 63 / 13 | 13 | 13 / 0 / 0 / 0 | FH/SH Goals | 2nd Half Over 1.5 @ 1.87, 54% vs 49%, n 5, W 0.85/1.8, EV -7.0%, fails W<floor; pattern: hit<60%, sd>=0.09, agree<80%, nfreq<2, ev<-6% |
| FK Brodarac v FK Jedinstvo Ub | U19 League | 10 / 6 | 6 | 6 / 0 / 0 / 0 | Goal Bounds | Total goals 3-5+ @ 1.33, 86% vs 62%, n 10, W 1.49/1.8, EV -13.3%, fails W<floor; pattern: ev<-6% |
| FC Cukaricki v Partizan Belgrad | U19 League | 10 / 4 | 6 | 6 / 0 / 0 / 0 | Goal Bounds | Total goals 3-5+ @ 1.38, 70% vs 67%, n 12, W 1.61/1.8, EV -5.3%, fails W<floor; pattern: sd>=0.09 |
| Mladost Lucani v FK IMT | U19 League | 10 / 3 | 3 | 3 / 0 / 0 / 0 | DNB / No Bet | FK IMT Draw No Bet @ 1.37, 74% vs 66%, n 13, W 1.56/1.8, EV -4.0%, fails W<floor; pattern: sd>=0.09 |
| OFK Belgrade v TSC Backa Topola | U19 League | 10 / 5 | 5 | 5 / 0 / 0 / 0 | Goal Bounds | Total goals 3-5+ @ 1.46, 71% vs 60%, n 12, W 1.61/1.8, EV -7.0%, fails W<floor; pattern: sd>=0.09, agree<80%, ev<-6% |
| Usce Novi Beograd v FK Vojvodina Novi Sad | U19 League | 10 / 3 | 3 | 3 / 0 / 0 / 0 | Goal Bounds | Total goals 3-5+ @ 1.33, 83% vs 66%, n 12, W 1.61/1.8, EV -7.3%, fails W<floor; pattern: sd>=0.09, ev<-6% |
| Serrano FC RJ v Olaria AC RJ | U20 Carioca, Serie A2 | 10 / 5 | 5 | 5 / 0 / 0 / 0 | Goal Bounds | Total goals 3-5+ @ 1.5, 60% vs 61%, n 7, W 1.47/1.8, EV -8.7%, fails W<floor+GAP; pattern: ev<-6% |

### (v) BUG thin-fixture filter read the competition table (3 games) instead of the team history (26)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| AEK Athens v Real Madrid | UEFA Champions League | 1411 / 16 | 15 | 15 / 5 / 0 / 0 | Team Corners | AEK Athens Corners Over 2.5 @ 1.5, 76% vs 63%, n 12, W 2.52/1.8, EV +0.9%, fails none |
| Fenerbahce Istanbul v Liverpool | UEFA Champions League | 1418 / 20 | 20 | 20 / 8 / 0 / 0 | Team Corners | Fenerbahce Istanbul Corners Over 2.5 @ 1.31, 81% vs 72%, n 12, W 2.48/1.8, EV -0.2%, fails none |
| Borussia Dortmund v Betis | UEFA Champions League | 859 / 29 | 29 | 29 / 6 / 0 / 0 | Team Corners | Betis Corners Over 2.5 @ 1.34, 81% vs 70%, n 12, W 2.43/1.8, EV +0.2%, fails none |
| Lens v Como 1907 | UEFA Champions League | 837 / 30 | 31 | 31 / 8 / 0 / 0 | Corners Total | Corners Over 7.5 @ 1.34, 78% vs 70%, n 13, W 2.97/1.8, EV +0.6%, fails none |
| Porto v Napoli | UEFA Champions League | 828 / 31 | 31 | 31 / 6 / 0 / 0 | Halves Specials | Both Halves Under 1.5 - No @ 1.45, 69% vs 66%, n 4, W 1.79/1.4, EV -2.8%, fails none; pattern: sd>=0.09, agree<80% |
| PSV Eindhoven v Club Brugge | UEFA Champions League | 1426 / 23 | 23 | 23 / 2 / 0 / 0 | Team Corners | Club Brugge Corners Over 3.5 @ 1.48, 67% vs 64%, n 12, W 2.48/1.8, EV -3.2%, fails none; pattern: sd>=0.09 |
| RB Leipzig v Man City | UEFA Champions League | 1438 / 22 | 22 | 22 / 8 / 0 / 0 | Goal Bounds | RB Leipzig goals 1-3+ @ 1.3, 85% vs 69%, n 8, W 2.05/1.8, EV -5.2%, fails none |
| Slavia Prague v Arsenal | UEFA Champions League | 840 / 20 | 19 | 19 / 5 / 0 / 0 | Team Corners | Slavia Prague Corners Over 2.5 @ 1.62, 75% vs 58%, n 12, W 2.48/1.8, EV +1.1%, fails none; pattern: sd>=0.09 |
| Viking FK v Sabah Masazir | UEFA Champions League | 817 / 19 | 19 | 19 / 8 / 0 / 0 | Team Corners | Sabah Masazir Corners Over 2.5 @ 1.37, 82% vs 69%, n 12, W 2.52/1.8, EV +0.5%, fails none |
| Rennes v Olympiacos | UEFA Europa League | 718 / 32 | 32 | 32 / 12 / 0 / 0 | Corners Total | Corners Over 7.5 @ 1.32, 84% vs 71%, n 13, W 3.05/1.8, EV +0.4%, fails none |
| FC Pohang Steelers v Gamba Osaka | AFC Champions League Elite | 218 / 25 | 26 | 26 / 5 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.26, 82% vs 75%, n 11, W 2.85/1.8, EV -1.6%, fails none |
| Buriram United v Kashima Antlers | AFC Champions League Elite | 220 / 24 | 24 | 24 / 4 / 0 / 0 | Halves Specials | Both Halves Under 1.5 - No @ 1.4, 73% vs 67%, n 4, W 1.43/1.4, EV -3.8%, fails none; pattern: sd>=0.09, agree<80% |
| Melbourne Victory FC v Persib Bandung | AFC Champions League Two | 198 / 24 | 23 | 23 / 1 / 0 / 0 | Win Either Half | Persib Bandung to Win Either Half - Yes @ 2.15, 59% vs 42%, n 4, W 1.43/1.4, EV -4.0%, fails none; pattern: hit<60%, agree<80% |
| Al Rayyan SC v Al Nahda | AFC Champions League Two | 199 / 14 | 14 | 14 / 1 / 0 / 0 | BTTS | BTTS - Yes @ 1.75, 60% vs 52%, n 11, W 2.54/1.8, EV -1.8%, fails none; pattern: sd>=0.09, agree<80% |
| Al Wahda FC (UAE) v AL-Khaldiya SC | AFC Champions League Two | 201 / 17 | 17 | 17 / 4 / 0 / 0 | FH/SH Goals | 1st Half Over 0.5 @ 1.27, 77% vs 73%, n 8, W 2.66/1.8, EV -4.9%, fails none |
| Kuwait SC v PFC Nasaf | AFC Champions League Two | 199 / 26 | 26 | 26 / 2 / 0 / 0 | FH/SH Goals | 1st Half Over 0.5 @ 1.37, 74% vs 68%, n 8, W 2.37/1.8, EV -3.4%, fails none; pattern: sd>=0.09 |
| Al-Muharraq SC v Al Jazira (UAE) | AFC Champions League Two | 200 / 20 | 20 | 20 / 4 / 0 / 0 | Halves Specials | Both Halves Under 1.5 - No @ 1.5, 69% vs 61%, n 4, W 1.43/1.4, EV -4.7%, fails none |
| Al-Taawoun FC v AL Faisaly (Jor) | AFC Champions League Two | 200 / 20 | 20 | 20 / 2 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.25, 80% vs 75%, n 11, W 2.79/1.8, EV -3.2%, fails none |
| TJ Slavoj Boleraz v MFK Skalica | Slovensky Pohar | 104 / 4 | 4 | 4 / 2 / 0 / 0 | BTTS | BTTS - Yes @ 1.89, 65% vs 48%, n 11, W 3.34/1.8, EV -1.2%, fails none; pattern: sd>=0.09 |
| Dynamo de Douala v Gazelle FA de Garoua | Elite One | 25 / 9 | 9 | 9 / 3 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.31, 79% vs 70%, n 10, W 1.82/1.8, EV -4.7%, fails none; pattern: sd>=0.09, agree<80% |
| Victoria United Limbe v Coton Sport de Garoua | Elite One | 30 / 12 | 12 | 12 / 3 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.34, 83% vs 68%, n 10, W 1.84/1.8, EV -4.2%, fails none |
| Nkana FC v Kansanshi Dynamos | Super League | 26 / 9 | 9 | 9 / 1 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.51, 63% vs 61%, n 14, W 3.23/1.8, EV -5.9%, fails none; pattern: sd>=0.09 |
| Zanaco FC v FC Muza | Super League | 26 / 12 | 12 | 12 / 2 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.6, 62% vs 57%, n 14, W 3.23/1.8, EV -4.4%, fails none; pattern: sd>=0.09, agree<80% |
| Mendiola FC v Dynamic Herb Cebu FC | Philippines Footb. League | 92 / 6 | 6 | 6 / 1 / 0 / 0 | FH/SH Goals | 1st Half Over 1.5 @ 1.8, 53% vs 50%, n 7, W 1.94/1.8, EV -7.5%, fails none; pattern: hit<60%, agree<80%, ev<-6% |
| AL Shamal Future v Al Mesaimeer | 2. Division | 54 / 6 | 6 | 6 / 1 / 0 / 0 | FH/SH Goals | 1st Half Over 1.5 @ 2.33, 45% vs 39%, n 8, W 2.84/1.8, EV -1.9%, fails none; pattern: hit<60%, agree<80% |
| Al Masry Club v Petrojet FC | League Cup | 104 / 13 | 13 | 13 / 2 / 0 / 0 | Goals O/U | Over 1.5 Goals @ 1.51, 70% vs 62%, n 8, W 2.13/1.8, EV -1.5%, fails none; pattern: sd>=0.09, agree<80% |

### (iv) pattern test (60% hit, spread < 0.09, 80% agreement) fails on every gated leg (11)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| Metropolitanos FC v Carabobo FC | Primera Division | 74 / 15 | 15 | 15 / 7 / 7 / 0 | Double Chance | Draw or Carabobo FC (X2) @ 1.34, 71% vs 68%, n 14, W 1.95/1.8, EV -6.8%, fails none; pattern: sd>=0.09, ev<-6% |
| FC Yenisey Krasnoyarsk v FC Nizhny Novgorod | Russian Cup | 162 / 12 | 12 | 12 / 4 / 4 / 0 | Goals O/U | Over 1.5 Goals @ 1.25, 80% vs 75%, n 7, W 1.93/1.8, EV -3.8%, fails none; pattern: sd>=0.09 |
| Royal Francs Borains v FCV Dender EH | Challenger Pro League | 174 / 21 | 21 | 21 / 1 / 1 / 0 | Win Either Half | FCV Dender EH to Win Either Half - Yes @ 1.56, 64% vs 58%, n 10, W 1.41/1.4, EV -5.3%, fails none; pattern: sd>=0.09, agree<80% |
| RSC Anderlecht Futures v Koninklijke Lierse Sportkring | Challenger Pro League | 174 / 19 | 20 | 20 / 2 / 2 / 0 | Win Either Half | Koninklijke Lierse Sportkring to Win Either Half - Yes @ 1.66, 59% vs 54%, n 10, W 1.46/1.4, EV -6.3%, fails none; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| CD Bala Azul v Atletico Santa Cruz | Tercera Federacion, Group 13 | 0 / 0 | 12 | 12 / 2 / 2 / 0 | Goals O/U | Over 1.5 Goals @ 1.37, 72% vs 67%, n 17, W 3.75/1.8, EV -3.5%, fails none; pattern: sd>=0.09 |
| Alcantarilla FC v SFC Minerva | Tercera Federacion, Group 13 | 25 / 10 | 10 | 10 / 2 / 2 / 0 | Double Chance | Draw or SFC Minerva (X2) @ 1.67, 62% vs 55%, n 13, W 1.82/1.8, EV -2.7%, fails none; pattern: sd>=0.09, agree<80% |
| Be1 Nfa v FK Atmosfera | 1 Lyga | 71 / 10 | 10 | 10 / 1 / 1 / 0 | Asian Handicap | FK Atmosfera +0.5 @ 1.95, 51% vs 47%, n 13, W 2.09/1.8, EV -4.2%, fails none; pattern: hit<60%, sd>=0.09, agree<80% |
| Kataka FC v URA FC | Premier League | 85 / 11 | 11 | 11 / 4 / 4 / 0 | Halves Specials | Both Halves Under 1.5 - No @ 1.54, 64% vs 59%, n 10, W 1.47/1.4, EV -5.4%, fails none; pattern: sd>=0.09, agree<80% |
| Etoile de Lest v Musanze FC | Premier League | 10 / 8 | 8 | 8 / 1 / 1 / 0 | Goals O/U | Over 1.5 Goals @ 1.52, 63% vs 60%, n 17, W 3.58/1.8, EV -5.7%, fails none; pattern: agree<80% |
| Primeiro de Agosto v Wiliete SC | Girabola | 25 / 14 | 14 | 14 / 1 / 1 / 0 | BTTS | BTTS - Yes @ 2.05, 47% vs 44%, n 19, W 4.36/1.8, EV -6.3%, fails none; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| Lucchese Calcio v USD Sestri Levante 1919 | Coppa Italia Serie D | 25 / 8 | 8 | 8 / 1 / 1 / 0 | BTTS | BTTS - Yes @ 1.89, 51% vs 48%, n 12, W 2.78/1.8, EV -6.6%, fails none; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |

### (iii) no stats block: Sportradar has no match_info for the fixture (8)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| Sportivo Ameliano v Guarani Asuncion | Primera Division Reserve, Clausura | 16 / 7 | 7 | - / - / - / - | - |
| FC Real Bengaluru v Stride Sports FC | Bangalore Super Division | 16 / 7 | 7 | - / - / - / - | - |
| Kema Aswan v Aswan SC | Egypt Second Division B | 16 / 7 | 7 | - / - / - / - | - |
| Nogoom Masr v Al Badari SC | Egypt Second Division B | 16 / 7 | 7 | - / - / - / - | - |
| Senzo SC v Al Madina Al Monawara SC | Egypt Second Division B | 16 / 7 | 7 | - / - / - / - | - |
| Al-Nasr Dubai CSC v Qatar SC | Gulf Club Champions League | 54 / 8 | 8 | - / - / - / - | - |
| Al-Ettifaq v Ajman | Gulf Club Champions League | 54 / 7 | 7 | - / - / - / - | - |
| Erbil SC v Kazma SC | Gulf Club Champions League | 54 / 10 | 11 | - / - / - / - | - |

### policy: youth / reserve (one is a BUG: NB II is a senior league) (6)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| Zks Kluczevia Stargard v Lech II Poznan | III Liga, Group 2 | 63 / 12 | 12 | 12 / 5 / 0 / 0 | Halves Specials | Both Halves Under 1.5 - No @ 1.25, 80% vs 74%, n 9, W 1.54/1.4, EV -4.4%, fails none; pattern: sd>=0.09 |
| Velez Sarsfield Reserve v San Lorenzo de Almagro Res. | Primera LPF, Reserves | 18 / 4 | 4 | 4 / 1 / 0 / 0 | Double Chance | Draw or San Lorenzo de Almagro Res. (X2) @ 2.3, 43% vs 40%, n 14, W 1.82/1.8, EV -5.0%, fails none; pattern: hit<60%, sd>=0.09, agree<80% |
| Defensor Sporting v Torque | Tercera Division, Reserves | 25 / 8 | 8 | 8 / 1 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.61, 59% vs 57%, n 17, W 5.19/1.8, EV -5.7%, fails none; pattern: hit<60%, agree<80% |
| Szeged-Csanad Grosics Akademia v Bvsc-Zuglo | NB II | 141 / 21 | 21 | 21 / 8 / 0 / 0 | FH/SH Goals | 2nd Half Over 0.5 @ 1.29, 79% vs 71%, n 13, W 3.06/1.8, EV -2.4%, fails none |
| Atletico Mineiro MG v Santa Cruz FC PE | U20 Copa do Brasil | 55 / 5 | 5 | 5 / 2 / 0 / 0 | BTTS | BTTS - Yes @ 1.71, 65% vs 53%, n 12, W 3.4/1.8, EV -2.7%, fails none; pattern: sd>=0.09 |
| America FC RJ v Audax Rio EC RJ | U20 Carioca, Serie A2 | 10 / 3 | 3 | 3 / 1 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.57, 64% vs 58%, n 16, W 3.71/1.8, EV -2.8%, fails none; pattern: sd>=0.09, agree<80% |

### caps / verifier: qualified legs, not taken (5)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| SK Artis Brno v Bohemians Prague 1905 | 1. Liga | 387 / 32 | 31 | 31 / 1 / 1 / 1 | FH/SH Goals | 1st Half Over 0.5 @ 1.36, 73% vs 69%, n 13, W 3.7/1.8, EV -3.1%, fails none |
| Tallinna FC Flora v Tartu JK Welco | Cup | None / 0 | 0 | 6 / 4 / 4 / 1 | Goals O/U | Over 2.5 Goals @ 1.26, 83% vs 73%, n 9, W 2.33/1.8, EV -3.7%, fails none; pattern: sd>=0.09 |
| Olancho FC v Lobos UPNFM | Liga Nacional | None / 0 | 0 | 16 / 4 / 4 / 1 | Goal Bounds | Lobos UPNFM goals 1-3+ @ 1.41, 71% vs 65%, n 12, W 1.83/1.8, EV -4.3%, fails none |
| CD Estrella Roja v FC Motagua Tegucigalpa | Liga Nacional | None / 0 | 0 | 17 / 3 / 3 / 1 | Halves Specials | Both Halves Under 1.5 - No @ 1.4, 70% vs 65%, n 10, W 1.49/1.4, EV -5.3%, fails none |
| CA Nacional Potosi v Oriente Petrolero | Copa Bolivia | None / 0 | 0 | 13 / 5 / 5 / 1 | Goal Bounds | Oriente Petrolero goals 1-3+ @ 1.47, 77% vs 63%, n 10, W 2.0/1.8, EV -2.2%, fails none; pattern: sd>=0.09 |

### (iii) entity mismatch: stats name the senior club for a U20/U23 side (3)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| FC Porto v SSC Napoli U20 | UEFA Youth League | 199 / 9 | 9 | - / - / - / - | - |
| UD Leiria U23 v Estoril Praia | U23 Liga Next Gen | 55 / 10 | 10 | - / - / - / - | - |
| FC Penafiel U23 v FC Famalicao | U23 Liga Next Gen | 55 / 11 | 11 | - / - / - / - | - |

### (ii) every allowed market priced outside 1.25-2.50 (3)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| Philippine Army v Azkals Development Team | Philippines Footb. League | 10 / 0 | 0 | 0 / 0 / 0 / 0 | - |
| Bam Khatoon FC v Naegohyang Womens FC | AFC Women's Champions League | 34 / 0 | 0 | 0 / 0 / 0 / 0 | - |
| Ayeyawady FC v INAC Kobe Leonessa | AFC Women's Champions League | 29 / 0 | 0 | 0 / 0 / 0 / 0 | - |

### policy: women's match (3)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| Hibernian LFC v Celtic LFC | Premier League, Women | 54 / 11 | 11 | 11 / 1 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.53, 74% vs 60%, n 16, W 4.01/1.8, EV -0.6%, fails none; pattern: sd>=0.09 |
| Aberdeen LFC v Spartans Wfc | Premier League, Women | 55 / 11 | 11 | 11 / 1 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.63, 59% vs 56%, n 16, W 4.01/1.8, EV -5.3%, fails none; pattern: hit<60%, sd>=0.09, agree<80% |
| SC Internacional RS v Red Bull Bragantino SP | Copa do Brasil, Women | 25 / 11 | 11 | 11 / 1 / 0 / 0 | BTTS | BTTS - Yes @ 1.62, 59% vs 56%, n 12, W 3.38/1.8, EV -7.0%, fails none; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |

### policy: youth (and thin) (2)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| Fenerbahce v Liverpool | UEFA Youth League | 214 / 17 | 17 | 17 / 3 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.4, 75% vs 67%, n 8, W 2.17/1.8, EV -1.2%, fails none |
| PSV Eindhoven v Club Brugge | UEFA Youth League | 201 / 17 | 17 | 17 / 1 / 0 / 0 | BTTS | BTTS - Yes @ 1.32, 72% vs 69%, n 8, W 1.97/1.8, EV -7.0%, fails none; pattern: sd>=0.09, agree<80%, nfreq<2, ev<-6% |

### policy: women's (and thin) (2)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| East Bengal FC v Hwacheon KSPO FC | AFC Women's Champions League | 60 / 4 | 4 | 4 / 1 / 0 / 0 | BTTS | BTTS - Yes @ 2.2, 43% vs 41%, n 9, W 2.31/1.8, EV -8.0%, fails none; pattern: hit<60%, sd>=0.09, agree<80%, ev<-6% |
| PFC Nasaf v Beijing WFC | AFC Women's Champions League | 74 / 7 | 7 | 7 / 1 / 0 / 0 | Goals O/U | Over 2.5 Goals @ 1.46, 70% vs 63%, n 8, W 2.11/1.8, EV -3.9%, fails none; pattern: sd>=0.09 |

### kick-off within 25 minutes (1)

| Fixture | League | SportyBet live: markets open / allowed in band | snapshot allowed in band | priced / gated / slip-eligible / pattern-ok | best row: market @ odds, stats vs fair, n sources, W/floor, EV, fails |
|---|---|---|---|---|---|
| Bengaluru B v Bangalore Dream United | Bangalore Super Division | 0 / 0 | 1 | - / - / - / - | - |

## Appendix B - the 76 RELIABILITY(W<1.8) fixtures and the other report reasons, per fixture

### Report reason `RELIABILITY(W<1.8)`: 76 fixtures

| Fixture | League | Real stage (waterfall) | Source goal rows H/A (gismo lastx) | Snapshot rows H/A | H2H src/snap | Cause | After fixes (snapshot) | After fixes + 10 rows |
|---|---|---|---|---|---|---|---|---|
| Borussia Dortmund v Betis | UEFA Champions League | filter:thin | 30/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | PICK Away Team Total Corners Over 2.5 @ 1.34 | PICK Goal Bounds - Away 1-3+ @ 1.32 |
| Porto v Napoli | UEFA Champions League | filter:thin | 30/30 | 5/5 | 4/4 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | PICK Home Team Or Over 2.5 Yes @ 1.32 |
| Slavia Prague v Arsenal | UEFA Champions League | filter:thin | 30/30 | 5/5 | 5/5 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: pattern test failed |
| Viking FK v Sabah Masazir | UEFA Champions League | filter:thin | 30/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | PICK Away Team Total Corners Over 2.5 @ 1.37 | PICK Over/Under Over 2.5 @ 1.33 |
| Buriram United v Kashima Antlers | AFC Champions League Elite | filter:thin | 30/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: qualified, but the slips took stronger legs |
| AEK Athens v Real Madrid | UEFA Youth League | gates | 30/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| SK Artis Brno v Bohemians Prague 1905 | 1. Liga | caps/one-per-fixture | 30/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | PICK 1st Half - Over/Under Over 0.5 @ 1.36 | PICK 1st Half - Over/Under Over 0.5 @ 1.36 |
| Melbourne Victory FC v Persib Bandung | AFC Champions League Two | filter:thin | 30/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: pattern test failed |
| FC Seoul v The Cong - Viettel FC | AFC Champions League Two | gates | 30/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Arkadag FK v Gol Gohar Sirjan FC | AFC Champions League Two | gates | 21/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Al Rayyan SC v Al Nahda | AFC Champions League Two | filter:thin | 30/30 | 5/5 | 3/3 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: pattern test failed |
| Al Wahda FC (UAE) v AL-Khaldiya SC | AFC Champions League Two | filter:thin | 30/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | PICK GG/NG Yes @ 1.63 | PICK 1st Half - Over/Under Over 0.5 @ 1.27 |
| Royal Francs Borains v FCV Dender EH | Challenger Pro League | pattern(pat_ok) | 30/30 | 5/5 | 2/2 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: pattern test failed |
| RSC Anderlecht Futures v Koninklijke Lierse Sportkring | Challenger Pro League | pattern(pat_ok) | 30/30 | 5/5 | 10/10 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: qualified, but the slips took stronger legs |
| Ghazl El Mahallah v Al Ittihad Al Sakandary | Egypt Cup | gates | 30/30 | 5/5 | 16/10 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | PICK Double Chance Home or Away @ 1.39 |
| FC Schaffhausen v FC Biel-Bienne | Promotion League | gates | 30/30 | 5/5 | 18/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| CD Estrella Roja v FC Motagua Tegucigalpa | Liga Nacional | PICK | None/None | -/- | None/None | source: no lastx doc | PICK Both Halves Under 1.5 No @ 1.4 | NO_BET: pattern test failed |
| CD Bala Azul v Atletico Santa Cruz | Tercera Federacion, Group 13 | pattern(pat_ok) | 30/30 | 5/5 | 2/2 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | PICK Goal Bounds - Home 1-3+ @ 1.37 |
| Sparta Prague B v FC Viktoria Plzen B | CFL | gates | 30/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: youth / reserve match |
| Zks Kluczevia Stargard v Lech II Poznan | III Liga, Group 2 | filter:volatile | 30/30 | 5/5 | 2/2 | ours: scraper kept 5 of the source rows | NO_BET: youth / reserve match | NO_BET: youth / reserve match |
| Rakow II Czestochowa v MKS Kluczbork | III Liga, Group 3 | gates | 30/30 | 5/5 | 4/4 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: youth / reserve match |
| MFk Dukla Banska Bystrica v AS Trencin | Slovensky Pohar | gates | 30/30 | 5/5 | 44/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | PICK Double Chance Home or Draw @ 1.39 |
| Doxa Katokopias v Olympiakos Nicosia | Cyprus Cup | gates | 30/30 | 5/5 | 29/10 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | NO_BET: pattern test failed |
| CA Aldosivi Reserve v CA Barracas Central Reserve | Primera LPF, Reserves | gates | 30/30 | 5/5 | 4/4 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: youth / reserve match |
| CA Union Santa Fe Reserve v CD Godoy Cruz | Primera LPF, Reserves | gates | 30/30 | 5/5 | 6/6 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: youth / reserve match |
| Deportivo Riestra Afbc Reserve v CA Quilmes Reserve | Primera LPF, Reserves | gates | 30/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: youth / reserve match |
| Gimnasia de la Plata Reserve v Gimnasia de Mendoza Reserve | Primera LPF, Reserves | gates | 30/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: youth / reserve match |
| San Martin de San Juan Reserve v CA Central Cordoba SE Reserve | Primera LPF, Reserves | gates | 30/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: youth / reserve match |
| FC Drita v FC Prishtina | Superliga | gates | 30/30 | 5/5 | 42/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| Defensor Sporting v Torque | Tercera Division, Reserves | filter:volatile | 30/30 | 5/5 | 3/3 | ours: scraper kept 5 of the source rows | NO_BET: youth / reserve match | NO_BET: youth / reserve match |
| Szeged-Csanad Grosics Akademia v Bvsc-Zuglo | NB II | filter:volatile | 30/30 | 5/5 | 6/6 | ours: scraper kept 5 of the source rows | PICK Over/Under Over 1.5 @ 1.41 | PICK Goal Bounds 2-5+ @ 1.4 |
| MC Alger v MC Oran | Ligue 1 | gates | 30/30 | 5/5 | 32/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| Kampala Capital City Authority FC v Maroons FC | Premier League | gates | 29/30 | 4/5 | 16/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| Kataka FC v URA FC | Premier League | pattern(pat_ok) | 10/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: pattern test failed |
| Nkana FC v Kansanshi Dynamos | Super League | filter:thin | 30/30 | 5/5 | 10/10 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: pattern test failed |
| Red Arrows v Nkwazi | Super League | gates | 30/30 | 5/5 | 21/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Zanaco FC v FC Muza | Super League | filter:thin | 30/30 | 5/5 | 8/8 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: pattern test failed |
| Liga Desportiva De Sofala v AD Vilankulo | Mocambola | gates | 22/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | PICK Double Chance Home or Away @ 1.35 |
| UD Do Songo v Ferroviario de Lichinga | Mocambola | gates | 30/30 | 5/5 | 3/3 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| Gaborone United v Enesia FC | Premier League | gates | 30/8 | 5/5 | 0/0 | mixed: source has < 10 rows for a side | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Bugesera FC v Amagaju | Premier League | gates | 30/30 | 5/5 | 10/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Etincelles FC v SC Kiyovu  | Premier League | gates | 30/30 | 5/5 | 17/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Etoile de Lest v Musanze FC | Premier League | pattern(pat_ok) | 30/30 | 5/5 | 4/4 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: pattern test failed |
| Gorilla FC v Gicumbi FC | Premier League | gates | 30/30 | 5/5 | 4/4 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| AL Hilal (SDN) v Rayon Sports FC | Premier League | gates | 30/30 | 5/5 | 4/4 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Mendiola FC v Dynamic Herb Cebu FC | Philippines Footb. League | filter:thin | 30/30 | 5/5 | 9/9 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | NO_BET: pattern test failed |
| AL Shamal Future v Al Mesaimeer | 2. Division | filter:thin | 5/30 | 5/5 | 0/0 | mixed: source has < 10 rows for a side | NO_BET: a side with under 6 games of data | NO_BET: a side with under 6 games of data |
| AL Bidda SC v Muaither SC | 2. Division | gates | 30/30 | 5/5 | 5/5 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| FC Cabinda v Kabuscorp SCP | Girabola | gates | 8/30 | 5/5 | 0/0 | mixed: source has < 10 rows for a side | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Primeiro de Agosto v Wiliete SC | Girabola | pattern(pat_ok) | 30/30 | 5/5 | 13/10 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | PICK Goal Bounds - Away 1-3+ @ 1.5 |
| KF Dinamo Ferizaj v KF Vellaznimi | Liga e Pare | gates | 30/30 | 5/5 | 5/5 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| FK Majevica Lopare v FK Sutjeska Foca | Prva Liga, Rep of Srpska | gates | 15/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| FC Zbrojovka Brno v FK Teplice | U19 1. Liga | gates | 30/12 | 5/5 | 16/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Hibernian LFC v Celtic LFC | Premier League, Women | filter:women | 30/30 | 5/5 | 38/10 | ours: scraper kept 5 of the source rows | NO_BET: women's match | NO_BET: women's match |
| Aberdeen LFC v Spartans Wfc | Premier League, Women | filter:women | 30/30 | 5/5 | 26/10 | ours: scraper kept 5 of the source rows | NO_BET: women's match | NO_BET: women's match |
| NK Litija v NK Tolmin | 3. SNL | gates | 12/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Kaya FC v Melbourne City FC | AFC Women's Champions League | gates | 7/30 | 5/5 | 1/1 | mixed: source has < 10 rows for a side | NO_BET: too little stats data (reliability weight) | NO_BET: too little stats data (reliability weight) |
| PFC Nasaf v Beijing WFC | AFC Women's Champions League | filter:women+thin | 16/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: women's match | NO_BET: women's match |
| Lekie Filles FC v Mamelodi Sundowns | CAF Champions League, Women | gates | 1/9 | 1/5 | 0/0 | mixed: source has < 10 rows for a side | NO_BET: too little stats data (reliability weight) | NO_BET: too little stats data (reliability weight) |
| CA Nacional Potosi v Oriente Petrolero | Copa Bolivia | PICK | None/None | -/- | None/None | source: no lastx doc | PICK Away Team Or Over 2.5 Yes @ 1.38 | PICK Away Team Or Over 2.5 Yes @ 1.38 |
| SC Internacional RS v Red Bull Bragantino SP | Copa do Brasil, Women | filter:women | 30/30 | 5/5 | 4/4 | ours: scraper kept 5 of the source rows | NO_BET: women's match | NO_BET: women's match |
| PSS Sleman v PSGC Ciamis | League Cup | gates | 30/8 | 5/5 | 0/0 | mixed: source has < 10 rows for a side | NO_BET: too little stats data (reliability weight) | NO_BET: pattern test failed |
| Java United FC v FC Adhyaksa Bekasi | League Cup | gates | 30/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | NO_BET: stats do not beat the price |
| Persikad Depok v Persiku Kudus | League Cup | gates | 30/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | PICK Both Halves Under 1.5 No @ 1.25 |
| Persik Kediri v Persis Solo | League Cup | gates | 30/30 | 5/5 | 8/8 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | NO_BET: pattern test failed |
| Zed FC v Talaea El Gaish | League Cup | gates | 30/30 | 5/5 | 10/10 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| Al Masry Club v Petrojet FC | League Cup | filter:thin | 30/30 | 5/5 | 18/10 | ours: scraper kept 5 of the source rows | NO_BET: pattern test failed | PICK Handicap Away (+0.5) @ 1.78 |
| Fraijanes FC v Huehuetecos FC | Primera Division | gates | 20/30 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| CS Maruinense SE v Socorro SC SE | Sergipano, Serie A2 | gates | 20/1 | 5/1 | 0/0 | mixed: source has < 10 rows for a side | NO_BET: too little stats data (reliability weight) | NO_BET: too little stats data (reliability weight) |
| FK Brodarac v FK Jedinstvo Ub | U19 League | gates | 12/12 | 5/5 | 0/0 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | NO_BET: youth / reserve match |
| FC Cukaricki v Partizan Belgrad | U19 League | gates | 30/30 | 5/5 | 2/2 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | NO_BET: youth / reserve match |
| Mladost Lucani v FK IMT | U19 League | gates | 30/30 | 5/5 | 2/2 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | NO_BET: youth / reserve match |
| OFK Belgrade v TSC Backa Topola | U19 League | gates | 30/30 | 5/5 | 2/2 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | NO_BET: youth / reserve match |
| Usce Novi Beograd v FK Vojvodina Novi Sad | U19 League | gates | 30/30 | 5/5 | 2/2 | ours: scraper kept 5 of the source rows | NO_BET: too little stats data (reliability weight) | NO_BET: youth / reserve match |
| America FC RJ v Audax Rio EC RJ | U20 Carioca, Serie A2 | filter:volatile | 27/30 | 5/5 | 1/1 | ours: scraper kept 5 of the source rows | NO_BET: youth / reserve match | NO_BET: youth / reserve match |
| Serrano FC RJ v Olaria AC RJ | U20 Carioca, Serie A2 | gates | 9/20 | 5/5 | 0/0 | mixed: source has < 10 rows for a side | NO_BET: too little stats data (reliability weight) | NO_BET: too little stats data (reliability weight) |

### Report reason `STATS_NOT_ABOVE_PRICE`: 18 fixtures

| Fixture | League | Real stage (waterfall) | Source goal rows H/A (gismo lastx) | Snapshot rows H/A | H2H src/snap | Cause | After fixes (snapshot) | After fixes + 10 rows |
|---|---|---|---|---|---|---|---|---|
| Fenerbahce Istanbul v Liverpool | UEFA Champions League | filter:thin | 30/30 | 5/5 | 0/0 |  | PICK GG/NG Yes @ 1.55 | PICK Home Team Total Corners Over 2.5 @ 1.31 |
| Lens v Como 1907 | UEFA Champions League | filter:thin | 30/30 | 5/5 | 0/0 |  | PICK Home Team Total Corners Over 3.5 @ 1.45 | PICK Home Team Total Corners Over 3.5 @ 1.45 |
| PSV Eindhoven v Club Brugge | UEFA Champions League | filter:thin | 30/30 | 5/5 | 1/1 |  | NO_BET: pattern test failed | NO_BET: pattern test failed |
| RB Leipzig v Man City | UEFA Champions League | filter:thin | 30/30 | 5/5 | 6/6 |  | PICK Over/Under Over 3 @ 1.45 | PICK Over/Under Over 3 @ 1.45 |
| Viking FK v Sabah Masazir | UEFA Youth League | gates | 11/7 | 5/5 | 0/0 |  | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Kuwait SC v PFC Nasaf | AFC Champions League Two | filter:thin | 30/30 | 5/5 | 4/4 |  | NO_BET: pattern test failed | PICK Both Halves Under 1.5 No @ 1.48 |
| Al-Muharraq SC v Al Jazira (UAE) | AFC Champions League Two | filter:thin | 30/30 | 5/5 | 1/1 |  | PICK Both Halves Under 1.5 No @ 1.5 | NO_BET: pattern test failed |
| AS Far Rabat v Raja Casablanca Athletic | Botola Pro D1 | gates | 30/30 | 5/5 | 38/10 |  | NO_BET: stats do not beat the price | NO_BET: pattern test failed |
| Olancho FC v Lobos UPNFM | Liga Nacional | PICK | None/None | -/- | None/None |  | PICK Goal Bounds - Away 1-3+ @ 1.41 | PICK Goal Bounds - Away 1-3+ @ 1.41 |
| Alcantarilla FC v SFC Minerva | Tercera Federacion, Group 13 | pattern(pat_ok) | 30/30 | 5/5 | 2/2 |  | NO_BET: pattern test failed | NO_BET: pattern test failed |
| TJ Slavoj Boleraz v MFK Skalica | Slovensky Pohar | filter:thin | 13/30 | 5/5 | 0/0 |  | NO_BET: a side with under 6 games of data | NO_BET: a side with under 6 games of data |
| Velez Sarsfield Reserve v San Lorenzo de Almagro Res. | Primera LPF, Reserves | filter:volatile | 30/30 | 5/5 | 8/8 |  | NO_BET: youth / reserve match | NO_BET: stats do not beat the price |
| Be1 Nfa v FK Atmosfera | 1 Lyga | pattern(pat_ok) | 30/30 | 5/5 | 7/7 |  | NO_BET: pattern test failed | NO_BET: pattern test failed |
| AL Nasr SC (OMA) v Sur SC | Omani League | gates | 30/30 | 5/5 | 18/10 |  | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Etihad AL Gharafa v Umm-Salal SC | 2. Division | gates | 5/30 | 5/5 | 0/0 |  | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| Lucchese Calcio v USD Sestri Levante 1919 | Coppa Italia Serie D | pattern(pat_ok) | 30/30 | 5/5 | 6/6 |  | NO_BET: pattern test failed | NO_BET: pattern test failed |
| SK Rapid Wien v SKN St. Polten W | Bundesliga, Women | gates | 11/30 | 5/5 | 1/1 |  | NO_BET: stats do not beat the price | NO_BET: stats do not beat the price |
| East Bengal FC v Hwacheon KSPO FC | AFC Women's Champions League | filter:women+thin | 9/30 | 5/5 | 0/0 |  | NO_BET: women's match | NO_BET: women's match |

### Report reason `NOT_SELECTED`: 8 fixtures

| Fixture | League | Real stage (waterfall) | Source goal rows H/A (gismo lastx) | Snapshot rows H/A | H2H src/snap | Cause | After fixes (snapshot) | After fixes + 10 rows |
|---|---|---|---|---|---|---|---|---|
| AEK Athens v Real Madrid | UEFA Champions League | filter:thin | 30/30 | 5/5 | 0/0 |  | PICK Home Team Total Corners Over 2.5 @ 1.5 | PICK Home Team Total Corners Over 2.5 @ 1.5 |
| Rennes v Olympiacos | UEFA Europa League | filter:thin | 30/30 | 5/5 | 0/0 |  | PICK Away To Win Either Half Yes @ 1.93 | PICK Corners - Over/Under Over 7.5 @ 1.32 |
| FC Pohang Steelers v Gamba Osaka | AFC Champions League Elite | filter:thin | 30/30 | 5/5 | 4/4 |  | PICK Over/Under Over 1.5 @ 1.26 | PICK Goal Bounds 2-5+ @ 1.25 |
| Metropolitanos FC v Carabobo FC | Primera Division | pattern(pat_ok) | 30/30 | 5/5 | 31/10 |  | NO_BET: pattern test failed | NO_BET: pattern test failed |
| Al-Taawoun FC v AL Faisaly (Jor) | AFC Champions League Two | filter:thin | 30/30 | 5/5 | 1/1 |  | PICK Over/Under Over 1.5 @ 1.25 | PICK Over/Under Over 1.5 @ 1.25 |
| FC Yenisey Krasnoyarsk v FC Nizhny Novgorod | Russian Cup | pattern(pat_ok) | 30/30 | 5/5 | 7/7 |  | NO_BET: pattern test failed | NO_BET: pattern test failed |
| Tallinna FC Flora v Tartu JK Welco | Cup | PICK | None/None | -/- | None/None |  | PICK 1st Half - Over/Under Over 1.5 @ 1.71 | PICK Over/Under Over 2.5 @ 1.26 |
| Atletico Mineiro MG v Santa Cruz FC PE | U20 Copa do Brasil | filter:volatile | 30/30 | 5/5 | 1/1 |  | NO_BET: youth / reserve match | NO_BET: youth / reserve match |

### Report reason `not enough data`: 8 fixtures

| Fixture | League | Real stage (waterfall) | Source goal rows H/A (gismo lastx) | Snapshot rows H/A | H2H src/snap | Cause | After fixes (snapshot) | After fixes + 10 rows |
|---|---|---|---|---|---|---|---|---|
| Sportivo Ameliano v Guarani Asuncion | Primera Division Reserve, Clausura | pre:INSUFFICIENT_DATA | None/None | 0/0 | None/0 |  | INSUFFICIENT_DATA: no stats block in the snapshot | INSUFFICIENT_DATA: no stats block in the snapshot |
| FC Real Bengaluru v Stride Sports FC | Bangalore Super Division | pre:INSUFFICIENT_DATA | None/None | 0/0 | None/0 |  | INSUFFICIENT_DATA: no stats block in the snapshot | INSUFFICIENT_DATA: no stats block in the snapshot |
| Kema Aswan v Aswan SC | Egypt Second Division B | pre:INSUFFICIENT_DATA | None/None | 0/0 | None/0 |  | INSUFFICIENT_DATA: no stats block in the snapshot | INSUFFICIENT_DATA: no stats block in the snapshot |
| Nogoom Masr v Al Badari SC | Egypt Second Division B | pre:INSUFFICIENT_DATA | None/None | 0/0 | None/0 |  | INSUFFICIENT_DATA: no stats block in the snapshot | INSUFFICIENT_DATA: no stats block in the snapshot |
| Senzo SC v Al Madina Al Monawara SC | Egypt Second Division B | pre:INSUFFICIENT_DATA | None/None | 0/0 | None/0 |  | INSUFFICIENT_DATA: no stats block in the snapshot | INSUFFICIENT_DATA: no stats block in the snapshot |
| Al-Nasr Dubai CSC v Qatar SC | Gulf Club Champions League | pre:INSUFFICIENT_DATA | None/None | 0/0 | None/0 |  | INSUFFICIENT_DATA: no stats block in the snapshot | INSUFFICIENT_DATA: no stats block in the snapshot |
| Al-Ettifaq v Ajman | Gulf Club Champions League | pre:INSUFFICIENT_DATA | None/None | 0/0 | None/0 |  | INSUFFICIENT_DATA: no stats block in the snapshot | INSUFFICIENT_DATA: no stats block in the snapshot |
| Erbil SC v Kazma SC | Gulf Club Champions League | pre:INSUFFICIENT_DATA | None/None | 0/0 | None/0 |  | INSUFFICIENT_DATA: no stats block in the snapshot | INSUFFICIENT_DATA: no stats block in the snapshot |

### Report reason `SOURCES(<4)`: 5 fixtures

| Fixture | League | Real stage (waterfall) | Source goal rows H/A (gismo lastx) | Snapshot rows H/A | H2H src/snap | Cause | After fixes (snapshot) | After fixes + 10 rows |
|---|---|---|---|---|---|---|---|---|
| Fenerbahce v Liverpool | UEFA Youth League | filter:volatile+thin | 30/30 | 5/5 | 0/0 |  | NO_BET: youth / reserve match | NO_BET: youth / reserve match |
| PSV Eindhoven v Club Brugge | UEFA Youth League | filter:volatile+thin | 22/30 | 5/5 | 0/0 |  | NO_BET: youth / reserve match | NO_BET: youth / reserve match |
| Dynamo de Douala v Gazelle FA de Garoua | Elite One | filter:thin | 30/29 | 5/5 | 6/6 |  | NO_BET: pattern test failed | NO_BET: pattern test failed |
| Victoria United Limbe v Coton Sport de Garoua | Elite One | filter:thin | 30/30 | 5/5 | 7/7 |  | PICK Over/Under Over 1.5 @ 1.34 | PICK Over/Under Over 1.5 @ 1.34 |
| Estanciano SE v AD Frei Paulistano SE | Sergipano, Serie A2 | gates | 12/30 | 5/5 | 1/1 |  | NO_BET: too little stats data (reliability weight) | NO_BET: too little stats data (reliability weight) |

### Report reason `different team`: 3 fixtures

| Fixture | League | Real stage (waterfall) | Source goal rows H/A (gismo lastx) | Snapshot rows H/A | H2H src/snap | Cause | After fixes (snapshot) | After fixes + 10 rows |
|---|---|---|---|---|---|---|---|---|
| FC Porto v SSC Napoli U20 | UEFA Youth League | pre:DATA_ENTITY_MISMATCH | 30/30 | 5/5 | 0/0 |  | DATA_ENTITY_MISMATCH: entity mismatch: away: listed 'SSC Napoli U20' vs stats 'SSC Napoli' | DATA_ENTITY_MISMATCH: entity mismatch: away: listed 'SSC Napoli U20' vs stats 'SSC Napoli' |
| UD Leiria U23 v Estoril Praia | U23 Liga Next Gen | pre:DATA_ENTITY_MISMATCH | 30/30 | 5/5 | 4/4 |  | DATA_ENTITY_MISMATCH: entity mismatch: home: listed 'UD Leiria U23' vs stats 'UD Leiria' | DATA_ENTITY_MISMATCH: entity mismatch: home: listed 'UD Leiria U23' vs stats 'UD Leiria' |
| FC Penafiel U23 v FC Famalicao | U23 Liga Next Gen | pre:DATA_ENTITY_MISMATCH | 10/30 | 5/5 | 0/0 |  | DATA_ENTITY_MISMATCH: entity mismatch: home: listed 'FC Penafiel U23' vs stats 'FC Penafiel' | DATA_ENTITY_MISMATCH: entity mismatch: home: listed 'FC Penafiel U23' vs stats 'FC Penafiel' |

### Report reason `no market could be scored`: 3 fixtures

| Fixture | League | Real stage (waterfall) | Source goal rows H/A (gismo lastx) | Snapshot rows H/A | H2H src/snap | Cause | After fixes (snapshot) | After fixes + 10 rows |
|---|---|---|---|---|---|---|---|---|
| Philippine Army v Azkals Development Team | Philippines Footb. League | ii:all allowed rows outside 1.25-2.50 | 30/30 | 5/5 | 0/0 |  | NO_BET: odds outside 1.25-2.50 | NO_BET: odds outside 1.25-2.50 |
| Bam Khatoon FC v Naegohyang Womens FC | AFC Women's Champions League | ii:all allowed rows outside 1.25-2.50 | 16/11 | 5/5 | 0/0 |  | NO_BET: odds outside 1.25-2.50 | NO_BET: odds outside 1.25-2.50 |
| Ayeyawady FC v INAC Kobe Leonessa | AFC Women's Champions League | ii:all allowed rows outside 1.25-2.50 | 4/30 | 4/5 | 0/0 |  | NO_BET: odds outside 1.25-2.50 | NO_BET: odds outside 1.25-2.50 |

### Report reason `starts soon`: 1 fixtures

| Fixture | League | Real stage (waterfall) | Source goal rows H/A (gismo lastx) | Snapshot rows H/A | H2H src/snap | Cause | After fixes (snapshot) | After fixes + 10 rows |
|---|---|---|---|---|---|---|---|---|
| Bengaluru B v Bangalore Dream United | Bangalore Super Division | pre:BETTING_CLOSED | None/None | 0/0 | None/0 |  | BETTING_CLOSED: kicks off within 25 min of now or has started | BETTING_CLOSED: kicks off within 25 min of now or has started |

## Appendix C - live SportyBet vs snapshot odds, 8 fixtures

```

## AEK Athens v Real Madrid (UEFA Champions League, sr:match:74165996, KO 2026-11-04T17:45:00Z) http 200  matchStatus Not start markets 1449 (open 1424) snapshot 857
  10|12            live 1.10           snapshot 1.10     out of band
  10|1X            live 3.75           snapshot 3.90     out of band
  10|X2            live 1.07           snapshot 1.06     out of band
  11|away          live 1.08           snapshot 1.07     out of band
  11|home          live 8.00           snapshot 8.50     out of band
  16|home|1        live 3.50           snapshot 3.70     out of band
  166|O|7.5        live 1.31           snapshot 1.32     in band
  166|O|8.5        live 1.53           snapshot 1.55     in band
  166|O|9.5        live 1.86           snapshot 1.90     in band
  18|O|1.5         live 1.07           snapshot 1.08     out of band
  18|O|2           live 1.09           snapshot 1.10     out of band
  18|O|2.5         live 1.27           snapshot 1.28     in band
  18|O|3           live 1.38           snapshot 1.39     in band
  29|Yes           live 1.66           snapshot 1.71     in band
  450001|2-5+      live 1.07           snapshot 1.07     out of band
  450001|3-5+      live 1.26           snapshot 1.27     in band
  450002|1-3+      live 1.55           snapshot 1.59     in band
  450003|1-3+      live 1.02           snapshot 1.02     out of band
  450004|0         live 1.01           snapshot 1.01     out of band
  450004|1         live 1.05           snapshot 1.05     out of band
  50|Yes           live 3.90           snapshot 4.00     out of band
  51|Yes           live 1.11           snapshot 1.10     out of band
  59|1.5|No        live 1.17           snapshot 1.18     out of band
  60200|Away       live 1.11           snapshot 1.10     out of band
  60200|Home       live 3.08           snapshot 3.20     out of band
  68|O|0.5         live 1.17           snapshot 1.17     out of band
  68|O|1.5         live 1.80           snapshot 1.81     in band
  8|1|Away         live 1.24           snapshot 1.23     out of band
  8|1|Home         live 3.40           snapshot 3.50     out of band
  854|2.5|Yes      live 1.23           snapshot 1.23     out of band
  858|2.5|Yes      live 1.08           snapshot 1.07     out of band
  90|O|0.5         live 1.11           snapshot 1.11     out of band
  90|O|1.5         live 1.52           snapshot 1.53     in band
  900300|O|2.5     live 1.46           snapshot 1.50     in band
  900300|O|3.5     live 2.05           snapshot 2.10     in band
  900300|O|4.5     live 3.10           snapshot 3.20     out of band
  900300|O|5.5     live 4.90           snapshot 5.00     out of band
  900301|O|4.5     live 1.33           snapshot 1.34     in band
  900301|O|5.5     live 1.65           snapshot 1.65     in band
  900301|O|6.5     live 2.15           snapshot 2.20     in band
  900301|O|7.5     live 3.05           snapshot 3.15     out of band

## Fenerbahce Istanbul v Liverpool (UEFA Champions League, sr:match:74165998, KO 2026-11-04T17:45:00Z) http 200  matchStatus Not start markets 1451 (open 1422) snapshot 856
  10|12            live 1.18           snapshot 1.18     out of band
  10|1X            live 2.50           snapshot 2.60     in band
  10|X2            live 1.16           snapshot 1.15     out of band
  11|away          live 1.22           snapshot 1.20     out of band
  11|home          live 4.40           snapshot 4.70     out of band
  16|away|0.5      live 1.16           snapshot 1.15     out of band
  16|home|1        live 2.15           snapshot 2.20     in band
  166|O|7.5        live 1.29           snapshot 1.29     in band
  166|O|8.5        live 1.49           snapshot 1.49     in band
  166|O|9.5        live 1.81           snapshot 1.81     in band
  18|O|1.5         live 1.10           snapshot 1.11     out of band
  18|O|2           live 1.13           snapshot 1.14     out of band
  18|O|2.5         live 1.35           snapshot 1.37     in band
  18|O|3           live 1.51           snapshot 1.55     in band
  29|Yes           live 1.50           snapshot 1.55     in band
  450001|2-5+      live 1.09           snapshot 1.10     out of band
  450001|3-5+      live 1.34           snapshot 1.36     in band
  450002|1-3+      live 1.36           snapshot 1.40     in band
  450003|1-3+      live 1.06           snapshot 1.06     out of band
  450004|0         live 1.01           snapshot 1.01     out of band
  450004|1         live 1.06           snapshot 1.07     out of band
  50|Yes           live 2.70           snapshot 2.80     out of band
  51|Yes           live 1.24           snapshot 1.23     out of band
  59|1.5|No        live 1.22           snapshot 1.24     out of band
  60200|Away       live 1.22           snapshot 1.21     out of band
  60200|Home       live 2.35           snapshot 2.45     in band
  68|O|0.5         live 1.21           snapshot 1.22     out of band
  68|O|1.5         live 1.95           snapshot 1.99     in band
  8|1|Away         live 1.40           snapshot 1.38     in band
  8|1|Home         live 2.65           snapshot 2.75     out of band
  854|2.5|Yes      live 1.26           snapshot 1.28     in band
  858|2.5|Yes      live 1.14           snapshot 1.14     out of band
  90|O|0.5         live 1.13           snapshot 1.14     out of band
  90|O|1.5         live 1.60           snapshot 1.63     in band
  900300|O|2.5     live 1.31           snapshot 1.31     in band
  900300|O|3.5     live 1.73           snapshot 1.73     in band
  900300|O|4.5     live 2.45           snapshot 2.45     in band
  900300|O|5.5     live 3.75           snapshot 3.70     out of band
  900300|O|6.5     live 5.75           snapshot 5.75     out of band
  900301|O|3.5     live 1.19           snapshot 1.19     out of band
  900301|O|4.5     live 1.42           snapshot 1.42     in band
  900301|O|5.5     live 1.82           snapshot 1.82     in band
  900301|O|6.5     live 2.50           snapshot 2.50     in band
  900301|O|7.5     live 3.60           snapshot 3.60     out of band

## Borussia Dortmund v Betis (UEFA Champions League, sr:match:74166000, KO 2026-11-04T20:00:00Z) http 200  matchStatus Not start markets 1466 (open 1439) snapshot 874
  10|12            live 1.24           snapshot 1.25     out of band
  10|1X            live 1.22           snapshot 1.24     out of band
  10|X2            live 2.10           snapshot 2.00     in band
  11|away          live 3.33           snapshot 3.20     out of band
  11|home          live 1.33           snapshot 1.36     in band
  16|away|0.5      live 2.20           snapshot 2.10     in band
  16|home|-1       live 2.15           snapshot 2.25     in band
  166|O|7.5        live 1.29           snapshot 1.29     in band
  166|O|8.5        live 1.50           snapshot 1.50     in band
  166|O|9.5        live 1.82           snapshot 1.81     in band
  18|O|1.5         live 1.15           snapshot 1.15     out of band
  18|O|2           live 1.21           snapshot 1.20     out of band
  18|O|2.5         live 1.50           snapshot 1.49     in band
  18|O|3           live 1.77           snapshot 1.75     in band
  29|Yes           live 1.56           snapshot 1.53     in band
  450001|2-5+      live 1.14           snapshot 1.14     out of band
  450001|3-5+      live 1.48           snapshot 1.47     in band
  450002|1-3+      live 1.10           snapshot 1.10     out of band
  450003|1-3+      live 1.35           snapshot 1.32     in band
  450004|0         live 1.02           snapshot 1.02     out of band
  450004|1         live 1.09           snapshot 1.09     out of band
  50|Yes           live 1.35           snapshot 1.37     in band
  51|Yes           live 2.35           snapshot 2.30     in band
  59|1.5|No        live 1.31           snapshot 1.30     in band
  60200|Away       live 2.17           snapshot 2.09     in band
  60200|Home       live 1.32           snapshot 1.34     in band
  68|O|0.5         live 1.27           snapshot 1.27     in band
  68|O|1.5         live 2.20           snapshot 2.20     in band
  8|1|Away         live 2.40           snapshot 2.35     in band
  8|1|Home         live 1.50           snapshot 1.53     in band
  854|2.5|Yes      live 1.21           snapshot 1.22     out of band
  858|2.5|Yes      live 1.35           snapshot 1.34     in band
  90|O|0.5         live 1.17           snapshot 1.16     out of band
  90|O|1.5         live 1.77           snapshot 1.75     in band
  900300|O|3.5     live 1.19           snapshot 1.19     out of band
  900300|O|4.5     live 1.41           snapshot 1.42     in band
  900300|O|5.5     live 1.78           snapshot 1.80     in band
  900300|O|6.5     live 2.37           snapshot 2.37     in band
  900300|O|7.5     live 3.30           snapshot 3.35     out of band
  900301|O|2.5     live 1.32           snapshot 1.34     in band
  900301|O|3.5     live 1.76           snapshot 1.80     in band
  900301|O|4.5     live 2.55           snapshot 2.65     out of band
  900301|O|5.5     live 4.00           snapshot 4.15     out of band
  900301|O|6.5     live 6.50           snapshot absent   out of band

## RB Leipzig v Man City (UEFA Champions League, sr:match:74166006, KO 2026-11-04T20:00:00Z) http 200  matchStatus Not start markets 1466 (open 1447) snapshot 878
  10|12            live 1.19           snapshot 1.19     out of band
  10|1X            live 2.35           snapshot 2.35     in band
  10|X2            live 1.18           snapshot 1.18     out of band
  11|away          live 1.25           snapshot 1.25     in band
  11|home          live 4.00           snapshot 4.00     out of band
  16|away|0.5      live 1.19           snapshot 1.19     out of band
  16|home|1        live 2.05           snapshot 2.00     in band
  166|O|7.5        live 1.28           snapshot 1.28     in band
  166|O|8.5        live 1.48           snapshot 1.48     in band
  166|O|9.5        live 1.78           snapshot 1.78     in band
  18|O|1.5         live 1.08           snapshot 1.09     out of band
  18|O|2           live 1.10           snapshot 1.11     out of band
  18|O|2.5         live 1.30           snapshot 1.32     in band
  18|O|3           live 1.41           snapshot 1.45     in band
  29|Yes           live 1.42           snapshot 1.44     in band
  450001|2-5+      live 1.07           snapshot 1.08     out of band
  450001|3-5+      live 1.28           snapshot 1.30     in band
  450002|1-3+      live 1.29           snapshot 1.30     in band
  450003|1-3+      live 1.05           snapshot 1.05     out of band
  450004|0         live 1.01           snapshot 1.01     out of band
  450004|1         live 1.05           snapshot 1.05     out of band
  50|Yes           live 2.50           snapshot 2.55     in band
  51|Yes           live 1.25           snapshot 1.26     in band
  59|1.5|No        live 1.19           snapshot 1.20     out of band
  60200|Away       live 1.23           snapshot 1.23     out of band
  60200|Home       live 2.19           snapshot 2.21     in band
  68|O|0.5         live 1.19           snapshot 1.19     out of band
  68|O|1.5         live 1.85           snapshot 1.89     in band
  8|1|Away         live 1.43           snapshot 1.43     in band
  8|1|Home         live 2.50           snapshot 2.50     in band
  854|2.5|Yes      live 1.22           snapshot 1.24     out of band
  858|2.5|Yes      live 1.12           snapshot 1.13     out of band
  90|O|0.5         live 1.11           snapshot 1.12     out of band
  90|O|1.5         live 1.53           snapshot 1.56     in band
  900300|O|2.5     live 1.38           snapshot 1.38     in band
  900300|O|3.5     live 1.87           snapshot 1.87     in band
  900300|O|4.5     live 2.85           snapshot 2.80     out of band
  900300|O|5.5     live 4.50           snapshot 4.50     out of band
  900300|O|6.5     live 7.00 SUSPENDED snapshot 7.00     out of band
  900301|O|4.5     live 1.37           snapshot 1.37     in band
  900301|O|5.5     live 1.73           snapshot 1.73     in band
  900301|O|6.5     live 2.30           snapshot 2.30     in band
  900301|O|7.5     live 3.25           snapshot 3.30     out of band

## Al Wahda FC (UAE) v AL-Khaldiya SC (AFC Champions League Two, sr:match:73835164, KO 2026-11-04T16:00:00Z) http 200  matchStatus Not start markets 201 (open 201) snapshot 201
  10|12            live 1.21           snapshot 1.21     out of band
  10|1X            live 1.16           snapshot 1.16     out of band
  10|X2            live 2.15           snapshot 2.15     in band
  11|away          live 3.70           snapshot 3.70     out of band
  11|home          live 1.24           snapshot 1.24     out of band
  16|away|0.5      live 2.35           snapshot 2.35     in band
  18|O|1.5         live 1.18           snapshot 1.18     out of band
  18|O|2           live 1.26           snapshot 1.26     in band
  18|O|2.5         live 1.58           snapshot 1.58     in band
  18|O|3           live 1.93           snapshot 1.93     in band
  29|Yes           live 1.63           snapshot 1.63     in band
  450001|2-5+      live 1.17           snapshot 1.17     out of band
  450001|3-5+      live 1.56           snapshot 1.56     in band
  450002|1-3+      live 1.10           snapshot 1.10     out of band
  450003|1-3+      live 1.46           snapshot 1.46     in band
  450004|0         live 1.02           snapshot 1.02     out of band
  450004|1         live 1.11           snapshot 1.11     out of band
  50|Yes           live 1.28           snapshot 1.28     in band
  51|Yes           live 2.55           snapshot 2.55     out of band
  59|1.5|No        live 1.33           snapshot 1.33     in band
  60200|Away       live 2.42           snapshot 2.42     in band
  60200|Home       live 1.29           snapshot 1.29     in band
  68|O|0.5         live 1.27           snapshot 1.27     in band
  68|O|1.5         live 2.25           snapshot 2.25     in band
  8|1|Away         live 2.70           snapshot 2.70     out of band
  8|1|Home         live 1.46           snapshot 1.46     in band
  854|2.5|Yes      live 1.21           snapshot 1.21     out of band
  858|2.5|Yes      live 1.40           snapshot 1.40     in band
  90|O|0.5         live 1.17           snapshot 1.17     out of band
  90|O|1.5         live 1.80           snapshot 1.80     in band

## Red Arrows v Nkwazi (Super League, sr:match:74201350, KO 2026-11-04T13:00:00Z) http 200  matchStatus Not start markets 26 (open 26) snapshot 26
  10|12            live 1.33           snapshot 1.33     in band
  10|1X            live 1.15           snapshot 1.16     out of band
  10|X2            live 1.79           snapshot 1.78     in band
  11|away          live 3.33           snapshot 3.25     out of band
  11|home          live 1.25           snapshot 1.26     in band
  16|away|0.5      live 1.90           snapshot 1.89     in band
  18|O|1.5         live 1.65           snapshot 1.62     in band
  18|O|2.5         live 2.95           snapshot 2.90     out of band
  29|Yes           live 2.55           snapshot 2.50     out of band
  450001|2-5+      live 1.66           snapshot 1.64     in band
  450001|3-5+      live 3.02           snapshot 2.94     out of band
  450002|1-3+      live 1.32           snapshot 1.32     in band
  450003|1-3+      live 2.02           snapshot 1.97     in band
  450004|0         live 1.14           snapshot 1.14     out of band
  450004|1         live 1.31           snapshot 1.31     in band

## Philippine Army v Azkals Development Team (Philippines Footb. League, sr:match:74515540, KO 2026-11-04T07:00:00Z) http 200  matchStatus Ended markets 0 (open 0) snapshot 10
  18|O|2.5         live absent         snapshot 1.23     out of band

## Hibernian LFC v Celtic LFC (Premier League, Women, sr:match:76201064, KO 2026-11-04T19:30:00Z) http 200  matchStatus Not start markets 54 (open 54) snapshot 54
  10|12            live 1.26           snapshot 1.26     in band
  10|1X            live 1.36           snapshot 1.36     in band
  10|X2            live 1.54           snapshot 1.54     in band
  11|away          live 2.05           snapshot 2.05     in band
  11|home          live 1.64           snapshot 1.64     in band
  16|away|0.5      live 1.60           snapshot 1.60     in band
  18|O|2.5         live 1.53           snapshot 1.53     in band
  29|Yes           live 1.45           snapshot 1.45     in band
  450001|2-5+      live 1.16           snapshot 1.16     out of band
  450001|3-5+      live 1.54           snapshot 1.54     in band
  450002|1-3+      live 1.17           snapshot 1.17     out of band
  450003|1-3+      live 1.23           snapshot 1.23     out of band
  450004|0         live 1.02           snapshot 1.02     out of band
  450004|1         live 1.10           snapshot 1.10     out of band
  60200|Away       live 1.75           snapshot 1.75     in band
  60200|Home       live 1.55           snapshot 1.55     in band
```

## Appendix D - fixtures newly reaching a slip

#### snapshot as scraped (thin + NB II fixes): +18 fixtures picked, -1 dropped

- AEK Athens v Real Madrid (UEFA Champions League): Home Team Total Corners Over 2.5 @ 1.5, slips TOP39, CORNERS_OVER, RANDOM_25, MORNING_KO
- Fenerbahce Istanbul v Liverpool (UEFA Champions League): GG/NG Yes @ 1.55, slips TOP39, BTTS_GG, RANDOM_25, MORNING_KO
- Borussia Dortmund v Betis (UEFA Champions League): Away Team Total Corners Over 2.5 @ 1.34, slips TOP39, CORNERS_OVER, EVENING_KO
- Lens v Como 1907 (UEFA Champions League): Home Team Total Corners Over 3.5 @ 1.45, slips TOP39, RANDOM_25, EVENING_KO
- RB Leipzig v Man City (UEFA Champions League): Over/Under Over 3 @ 1.45, slips TOP39, GOALS_ONLY, RANDOM_25, EVENING_KO
- Viking FK v Sabah Masazir (UEFA Champions League): Away Team Total Corners Over 2.5 @ 1.37, slips TOP39, CORNERS_OVER, EVENING_KO
- Rennes v Olympiacos (UEFA Europa League): Away To Win Either Half Yes @ 1.93, slips TOP39, HALVES, RESULTS, RANDOM_25, MORNING_KO
- FC Pohang Steelers v Gamba Osaka (AFC Champions League Elite): Over/Under Over 1.5 @ 1.26, slips TOP39, MORNING_KO
- SK Artis Brno v Bohemians Prague 1905 (1. Liga): 1st Half - Over/Under Over 0.5 @ 1.36, slips TOP39, HALVES, RANDOM_25, MORNING_KO
- Al Wahda FC (UAE) v AL-Khaldiya SC (AFC Champions League Two): GG/NG Yes @ 1.63, slips TOP39, BTTS_GG, RANDOM_25, MORNING_KO
- Al-Muharraq SC v Al Jazira (UAE) (AFC Champions League Two): Both Halves Under 1.5 No @ 1.5, slips TOP39, GOALS_ONLY, HALVES, RANDOM_25, MORNING_KO
- Al-Taawoun FC v AL Faisaly (Jor) (AFC Champions League Two): Over/Under Over 1.5 @ 1.25, slips TOP39, GOALS_ONLY
- Tallinna FC Flora v Tartu JK Welco (Cup): 1st Half - Over/Under Over 1.5 @ 1.71, slips TOP39, HALVES, RANDOM_25, MORNING_KO
- Olancho FC v Lobos UPNFM (Liga Nacional): Goal Bounds - Away 1-3+ @ 1.41, slips TOP39, RANDOM_25, EVENING_KO
- CD Estrella Roja v FC Motagua Tegucigalpa (Liga Nacional): Both Halves Under 1.5 No @ 1.4, slips TOP39, HALVES, RANDOM_25, EVENING_KO
- Szeged-Csanad Grosics Akademia v Bvsc-Zuglo (NB II): Over/Under Over 1.5 @ 1.41, slips TOP39, RANDOM_25
- Victoria United Limbe v Coton Sport de Garoua (Elite One): Over/Under Over 1.5 @ 1.34, slips TOP39, RANDOM_25, MORNING_KO
- CA Nacional Potosi v Oriente Petrolero (Copa Bolivia): Away Team Or Over 2.5 Yes @ 1.38, slips TOP39, RESULTS, RANDOM_25, EVENING_KO
- DROPPED Portuguesa FC v Deportivo La Guaira (Primera Division): qualified, but the slips took stronger legs - it passed every rule, but each slip it fits was already full of stronger legs (one leg per fixture, 25% line cap, 60% goals-script cap, exposure cap)

#### plus goal rows 6-10 from the live source: +25 fixtures picked, -2 dropped

- AEK Athens v Real Madrid (UEFA Champions League): Home Team Total Corners Over 2.5 @ 1.5, slips TOP39, CORNERS_OVER, MORNING_KO
- Fenerbahce Istanbul v Liverpool (UEFA Champions League): Home Team Total Corners Over 2.5 @ 1.31, slips TOP39, CORNERS_OVER, MORNING_KO
- Borussia Dortmund v Betis (UEFA Champions League): Goal Bounds - Away 1-3+ @ 1.32, slips TOP39, GOALS_ONLY, RANDOM_25, EVENING_KO
- Lens v Como 1907 (UEFA Champions League): Home Team Total Corners Over 3.5 @ 1.45, slips TOP39, RANDOM_25, EVENING_KO
- Porto v Napoli (UEFA Champions League): Home Team Or Over 2.5 Yes @ 1.32, slips TOP39, RESULTS, EVENING_KO
- RB Leipzig v Man City (UEFA Champions League): Over/Under Over 3 @ 1.45, slips TOP39, GOALS_ONLY, EVENING_KO
- Viking FK v Sabah Masazir (UEFA Champions League): Over/Under Over 2.5 @ 1.33, slips TOP39, EVENING_KO
- Rennes v Olympiacos (UEFA Europa League): Corners - Over/Under Over 7.5 @ 1.32, slips TOP39, CORNERS_OVER, RANDOM_25, MORNING_KO
- FC Pohang Steelers v Gamba Osaka (AFC Champions League Elite): Goal Bounds 2-5+ @ 1.25, slips TOP39, RANDOM_25, MORNING_KO
- SK Artis Brno v Bohemians Prague 1905 (1. Liga): 1st Half - Over/Under Over 0.5 @ 1.36, slips TOP39, HALVES, MORNING_KO
- Al Wahda FC (UAE) v AL-Khaldiya SC (AFC Champions League Two): 1st Half - Over/Under Over 0.5 @ 1.27, slips TOP39, RANDOM_25, MORNING_KO
- Kuwait SC v PFC Nasaf (AFC Champions League Two): Both Halves Under 1.5 No @ 1.48, slips TOP39, HALVES, RANDOM_25, MORNING_KO
- Al-Taawoun FC v AL Faisaly (Jor) (AFC Champions League Two): Over/Under Over 1.5 @ 1.25, slips TOP39, GOALS_ONLY, RANDOM_25, MORNING_KO
- Ghazl El Mahallah v Al Ittihad Al Sakandary (Egypt Cup): Double Chance Home or Away @ 1.39, slips TOP39, RANDOM_25, MORNING_KO
- Tallinna FC Flora v Tartu JK Welco (Cup): Over/Under Over 2.5 @ 1.26, slips TOP39, RANDOM_25, MORNING_KO
- Olancho FC v Lobos UPNFM (Liga Nacional): Goal Bounds - Away 1-3+ @ 1.41, slips TOP39, EVENING_KO
- CD Bala Azul v Atletico Santa Cruz (Tercera Federacion, Group 13): Goal Bounds - Home 1-3+ @ 1.37, slips TOP39, RANDOM_25, EVENING_KO
- MFk Dukla Banska Bystrica v AS Trencin (Slovensky Pohar): Double Chance Home or Draw @ 1.39, slips TOP39, RESULTS, MORNING_KO
- Szeged-Csanad Grosics Akademia v Bvsc-Zuglo (NB II): Goal Bounds 2-5+ @ 1.4, slips TOP39, RANDOM_25
- Victoria United Limbe v Coton Sport de Garoua (Elite One): Over/Under Over 1.5 @ 1.34, slips TOP39, RANDOM_25, MORNING_KO
- Liga Desportiva De Sofala v AD Vilankulo (Mocambola): Double Chance Home or Away @ 1.35, slips TOP39, RESULTS, RANDOM_25, MORNING_KO
- Primeiro de Agosto v Wiliete SC (Girabola): Goal Bounds - Away 1-3+ @ 1.5, slips TOP39, RANDOM_25, MORNING_KO
- CA Nacional Potosi v Oriente Petrolero (Copa Bolivia): Away Team Or Over 2.5 Yes @ 1.38, slips TOP39, RESULTS, EVENING_KO
- Persikad Depok v Persiku Kudus (League Cup): Both Halves Under 1.5 No @ 1.25, slips TOP39, HALVES, RANDOM_25, MORNING_KO
- Al Masry Club v Petrojet FC (League Cup): Handicap Away (+0.5) @ 1.78, slips TOP39, RANDOM_25, MORNING_KO
- DROPPED Portuguesa FC v Deportivo La Guaira (Primera Division): qualified, but the slips took stronger legs - it passed every rule, but each slip it fits was already full of stronger legs (one leg per fixture, 25% line cap, 60% goals-script cap, exposure cap)
- DROPPED FK Tauras Taurage v FK Minija 2017 (1 Lyga): pattern test failed - pattern test: the stats sources disagree (spread 0.12, needs under 0.09)
