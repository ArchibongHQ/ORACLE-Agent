# HFPTS engine validation - 29 Nov 2026 slate

Independent validation run (owner order 2026-11-29). Branch `chore/validate-2026-11-29`. Nothing in the live checkout was edited, nothing was sent to Telegram, no service was restarted.

## 1. Summary

| Item | Value |
|---|---|
| Events in the 29 Nov scrape | 623 |
| Analysed by the engine | 623 (clock pinned before the first kickoff, see 2.2) |
| Given a selection | **505** |
| No selection | 118: 94 youth / women / reserve (correctly excluded), 14 too little data, 10 no marketable story |
| Selections whose market follows from the numbers shown ("data-backed logic", no flag in section 5) | **441 of 505 (87.3%)** |
| Selections with a logic flag | 64 (pivot on a near-level fixture 25, Under / BTTS-No kept because no handicap was priced 29, thin side edge against the price 23, Over above the expected total 3, Elo against the side 3; some fixtures carry two flags) |
| Under / BTTS-No pivoted to an Asian handicap | 32 |
| Graded (final score found) | **480** (386 confirmed by two sources, 39 SportyBet/Sportradar only, 55 BetExplorer only); 25 not graded (no score found) |
| Hit rate, all graded (refunds counted as neither) | **65.1%** (287 won, 39 refunded, 154 lost) |
| Flat return, 1 unit per selection | **-2.0%** (mean odds 1.57; the prices implied 66.6% before margin) |
| Result & handicap family | 67.5% hit, +0.3% |
| Goals family | 61.5% hit, -3.4% |
| Halves family (mostly Both Halves Under 1.5 - No) | 65.0% hit, -7.4% |
| BTTS family | 58.1% hit, -1.4% |
| Corners | 4 of 7 |
| Top 20 standing slip | **Lost** (12 won, 5 refunded, 2 lost, 1 ungraded) |
| Fixes that changed the outcome | The football-data Elo blend + scraped-data wiring (run B) changed 93 of 505 selections; on the 86 of those that finished, the new choice hit 74.4% (+9.3%) against 64.9% (-2.1%) for the old one |

**Bottom line in plain English.** The engine does what it says: for 87% of fixtures the market it picks follows from its own expected-goals numbers (for example, a home side expected to outscore the visitors by 0.8 goals gets "home Draw No Bet", not an unrelated market). On one day of 480 settled bets it won 65% and lost 2% of stake flat, which is roughly what backing the bookmaker's own favourite would have done (Draw No Bet on the price favourite: 73.4% hit, -0.1%). One day is too few games to claim an edge in either direction. The clearest weaknesses are (a) where the engine's numbers disagree with the price, the price was right more often (section 5.1), (b) the Under-to-handicap pivot on evenly matched games lost more than it won (5.3), and (c) the "lean" fallback picks for fixtures with no clear story lost money (5.4). Each is turned into an owner decision in section 6.

## 2. How the run was done

### 2.1 Code

Integration branch `chore/validate-2026-11-29` = `origin/feature/standing-slips-agreement-shadow` (PR #275, which contains PR #276) merged with:

| Run | Branches | Used for |
|---|---|---|
| A (first pass) | #275 (+#276), `fix/market-pool-coverage` (#274), `feature/sportybet-data-wiring` (#273) | baseline; kept for the A-vs-B comparison (section 7) |
| **B (final, all numbers in this report unless marked A)** | A + `fix/football-data-daily-catchup` (#277) + `feature/fd-elo-weight` (#278) + `feature/wire-scraped-data` (#279) | everything below |

All merges were clean except `feature/wire-scraped-data`, which conflicted with `feature/fd-elo-weight` in `tools/hfpts_story_market.py` (docstring, helper block, key-data lines) and `tools/stats_sidecar_features.py` (referee row). Both sides were kept: the Elo blend runs after the scraped-data adjustments inside `central()`, and the sidecar row carries both the empirical referee factor and the gismo extras. Tests run one file at a time after the merge, all green: test_wire_scraped_data_2026_11_29 (16), test_fd_elo_weight_2026_11_29 (8), test_fd_catchup_2026_11_29 (3), test_hfpts_flags (33), test_story_fixes_2026_11_29b (16), test_story_extension_2026_11_29 (11), test_hfpts_routing (35), test_hfpts_coverage_floor (25 + 1 skipped), test_hfpts_push (30), test_market_coverage_2026_11_29 (5), test_gismo_extra (25). The branch heads did not move after the merge (checked 30 Nov 00:40 UTC).

### 2.2 Inputs and switches

- Scrape: a copy of the live `.tmp/fixtures/sportybet_today.json` (623 events). **Its odds were scraped at 08:50 UTC** (`scraped_at`), not 13:56 - 13:56 local is when the stats backfill rewrote the file. So prices are pre-kickoff for every fixture except three 08:30 UTC kickoffs (Hong Kong FC v Rangers, Persita v Persib, Arema v Persebaya), whose 08:50 prices were in play; all three got "Both Halves Under 1.5 - No" and should be read with that in mind.
- Engine inputs: copy of the live `inputs_2026-11-29.json` (news, platform data) with `sidecarPath` pointed at the copy; copies of `cs_model.json`, `hfpts_model_v7.json`, `learning/calibration_maps.json`, `oracle_engine/rho_by_league_fit.json`.
- Football-data: a copy of the live `.tmp/football_data_uk` (refreshed 29 Nov 21:08) read through `HFPTS_FD_DATA_ROOT` / `HFPTS_FD_FEATURES`. 88 fixtures matched (football-data covers mainly European leagues; 522 refused as "league not covered"). Run B warned "local DB is stale: no fetch stamp (last_run.json missing)" - the copied folder has no `last_run.json`, and neither does the live one, so the catch-up branch's freshness check will warn in production too (worth a look by its owner).
- Command (one engine process at a time; live lock files checked first, none held):
  `HFPTS_RANK=v6 ORACLE_ENGINE=hfpts HFPTS_VERIFIER=off python -m tools.hfpts_selection_engine run --date 2026-11-29 --inputs .tmp/val/inputs_2026-11-29.json --sidecar .tmp/fixtures/sportybet_today.json --now 2026-11-29T08:00:00Z --out .tmp/val/runB --analyst off`
- **How kicked-off fixtures were analysed:** `--now 2026-11-29T08:00:00Z` pins the engine clock 30 minutes before the first kickoff, so its 25-minute kickoff exclusion removed nothing (census: 623 analysed, 0 betting closed).
- The Sonnet web verifier and the analyst were off. (A first attempt had `HFPTS_VERIFIER=dry`, which starts web searches; it was stopped after a few minutes because dry mode changes nothing and searching finished matches would leak results.)

### 2.3 Results

1. `tools/fetch_results.py --snapshot` (SportyBet's gismo / Sportradar feed, matched by event id, never by name) resolved 517 of 618 fixtures, last run 30 Nov 00:40 UTC; 14 lookups errored.
2. Cross-check: BetExplorer's day-results pages (`tools/scrape_match_results.py` parser, one request per day, loose team-name matching). 440 agreed exactly, 5 disagreed: 3 were wrong BetExplorer matches (a women's fixture, a reserve side, a garbled row) and are ignored; **2 are real disputes** (Eyupspor v Basaksehir: 2-2 vs 1-5; OFI v Levadiakos: 2-2 vs 1-0). Neither fixture is in the selections; web searches found no third source.
3. Fixtures gismo did not resolve were filled from BetExplorer when the team match was exact (67 fixtures, single source, marked "BE" in the tables).
4. Grading: `tools/settlement/book_as_grade.grade_book_as` (the production settlement rules: whole-line handicap and Draw No Bet refund on a level result, quarter lines split). An independent re-grade of 359 legs by plain rules (handicap margin, DNB, 1X2, totals, BTTS, both halves) found **0 mismatches**.


## 3. Per-fixture proof (all selections, by kickoff)

Source letters (data the selection actually cites or that fed its expected goals): O odds, F form / last games, T league table, H head to head, X xG block (real or proxy), V venue splits, D football-data rates, E football-data Elo, C congestion / rest, I injuries / availability, K corners specials, Y bookings / discipline, R referee, W weather. "Unused" = present in the scrape for this fixture but neither cited by the selection nor moving its expected goals. Result source: 2 src = SportyBet/Sportradar and BetExplorer agree; SR = SportyBet/Sportradar only; BE = BetExplorer only. Check: OK = the selection follows from the numbers shown; FLAG = see section 5.

| KO | League | Match | Selection @odds | Story (strength pct) | xG H+A | Model / price | Used | Unused | Check | Result |
|---|---|---|---|---|---|---|---|---|---|---|
| 08:30 | Super League | Arema FC v Persebaya Surabaya | Both Halves Under 1.5 - No @1.41 | A half with 2+ goals (38) | 1.56+1.27 | 66%/66% | HYFOTWX | CKIV | OK: 2.83 goals expected, so one half should have 2+ | 1-0 (BE) **LOSS** |
| 08:30 | Premier League | Hong Kong FC v Hong Kong Rangers | Both Halves Under 1.5 - No @1.32 | A half with 2+ goals (80) | 1.68+1.73 | 70%/71% | HYFOTWX | CKIV | OK: 3.40 goals expected, so one half should have 2+ | 1-1 (BE) **WIN** |
| 08:30 | Super League | Persita Tangerang v Persib Bandung | Both Halves Under 1.5 - No @1.48 | A half with 2+ goals (72) | 1.55+1.71 | 64%/63% | HYCFOTWX | KIV | OK: 3.25 goals expected, so one half should have 2+ | 2-1 (BE) **WIN** |
| 09:00 | Srpska Liga | FK Kabel Novi Sad v FK Hajduk Divos | FK Kabel Novi Sad to win @1.5 | Model lean: result (6) | 1.44+1.18 | 58%/61% | YFOTWX | CKIV | OK: goal difference +0.26 backs FK Kabel Novi Sad (win/draw/lose 43%/26%/31%) | 5-0 (2 src) **WIN** |
| 09:00 | Superliga | FK Termez Surkhon v Lokomotiv Tashkent | Lokomotiv Tashkent Draw No Bet @2.15 | Away favourite, draw covered (20) | 0.93+1.20 | 45%/42% | HYFOTWX | CKIV | FLAG: thin edge: gd -0.27 and the price favours home / goal difference -0.27 backs Lokomotiv Tashkent (win/draw/lose 28%/29%/42%) | 0-2 (2 src) **WIN** |
| 09:00 | National League | Hantharwady United v Myawady FC | Hantharwady United to win @1.54 | Home side dominant (45) | 2.00+0.86 | 57%/61% | HYFOTWX | CKIV | OK: goal difference +1.14 backs Hantharwady United (win/draw/lose 64%/21%/15%) | 2-1 (2 src) **WIN** |
| 09:00 | National League | Ispe FC v Chinland FC | BTTS - Yes @1.22 | Both teams to score (99) | 2.05+2.07 | 73%/74% | HYFOTWX | CKIV | OK: each side expected 2.05 / 2.07 goals | 2-1 (2 src) **WIN** |
| 09:30 | 1. Division | Central & Western v Sham Shui Po SA | Sham Shui Po SA +1.5 @1.57 | Away side stays close (54) | 2.04+1.48 | 62%/58% | HYFOTX | CKI | OK: Central & Western favoured by 0.56 goals; the other side only needs the handicap | 1-0 (SR) **WIN** |
| 09:30 | National League | Dagon Star United FC v Yangon United | BTTS - Yes @1.46 | Model lean: both teams to score (27) | 1.53+1.53 | 61%/62% | HYFOTX | CKI | OK: each side expected 1.53 / 1.53 goals | 0-4 (2 src) **LOSS** |
| 09:30 | 2. Liga | FC Hertha Wels v FAC Wien | Both Halves Under 1.5 - No @1.5 | A half with 2+ goals (75) | 1.56+1.74 | 65%/62% | HYFORTWX | CKIV | OK: 3.30 goals expected, so one half should have 2+ | 0-2 (SR) **LOSS** |
| 09:30 | Erovnuli Liga | FC Meshakhte Tkibuli v FC Dinamo Tbilisi | FC Meshakhte Tkibuli +1.5 @2.0 | Home side stays close (90) | 1.07+1.59 | 51%/46% | HYFOTWX | CKIV | OK: FC Dinamo Tbilisi favoured by 0.52 goals; the other side only needs the handicap | 3-0 (2 src) **WIN** |
| 09:45 | Oberliga Hamburg | USC Paloma Hamburg v Ht 16 Hamburg | Over 2.5 Goals @1.19 | High-scoring game (100) | 2.17+2.29 | 76%/77% | HFOTWX | CIV | OK: 4.45 goals expected, selection needs goals | 1-3 (2 src) **WIN** |
| 10:00 | 2. Lig | 12 Bingol Spor v Ankara Demirspor | BTTS - No @2.15 | Model lean: both teams to score (19) | 0.95+1.10 | 45%/42% | YFOTWX | CKIV | FLAG: BTTS No survived the AH pivot / each side expected 0.95 / 1.10 goals | 1-5 (2 src) **LOSS** |
| 10:00 | 3. Lig | 1922 Aksehir Spor Kulubu v Ayvalikgucu Belediyespor | Over 2.5 Goals @1.55 | High-scoring game (56) | 1.30+1.93 | 58%/59% | YFOTVX | CKI | OK: 3.23 goals expected, selection needs goals | 1-0 (2 src) **LOSS** |
| 10:00 | 2. Lig | Adana 1954 FK v Belediye Kutahyaspor | Adana 1954 FK Draw No Bet @1.44 | Home favourite, draw covered (50) | 1.45+1.03 | 64%/63% | HYFOTX | CKI | OK: goal difference +0.42 backs Adana 1954 FK (win/draw/lose 47%/26%/27%) | 2-3 (2 src) **LOSS** |
| 10:00 | Premier League | Birzebbuga St. Peters FC v Gzira United FC | Birzebbuga St. Peters FC Draw No Bet @1.65 | Home favourite, draw covered (50) | 1.57+1.17 | 56%/55% | HYFOTWX | CKIV | OK: goal difference +0.40 backs Birzebbuga St. Peters FC (win/draw/lose 47%/25%/28%) | 2-0 (2 src) **WIN** |
| 10:00 | Segunda Federacion | CD Guadalajara v CD Atletico Paso | CD Guadalajara Draw No Bet @1.2 | Home favourite, draw covered (29) | 1.84+1.47 | 71%/75% | HYFOTWX | CKIV | OK: goal difference +0.37 backs CD Guadalajara (win/draw/lose 46%/23%/31%) | 2-2 (2 src) **PUSH** |
| 10:00 | Tercera Federacion, Group 9 | CR Granada v Atletico Mancha Real | Under 2.5 Goals @1.78 | Low-scoring game (50) | 1.36+0.63 | 50%/51% | HYFOTWX | CKIV | FLAG: Under selection survived the AH pivot / only 1.98 goals expected, selection is the Under | 0-0 (2 src) **WIN** |
| 10:00 | 3. Lig | Diyarbekirspor AS v Kirsehir Belediye Spor | Over 3.5 Goals @2.2 | High-scoring game (50) | 1.63+1.57 | 40%/42% | HFOTWX | CIV | FLAG: Over 3.5 selected with expected total 3.20 below the line / 3.20 goals expected, selection needs goals | 3-1 (2 src) **WIN** |
| 10:00 | V-League 1 | Dong A Thanh Hoa v Binh Phuoc | Binh Phuoc +1 @1.56 | Away side stays close (91) | 1.37+0.86 | 64%/60% | HYFOTWX | CKIV | OK: Dong A Thanh Hoa favoured by 0.51 goals; the other side only needs the handicap | 1-0 (SR) **PUSH** |
| 10:00 | 2. Lig | Elazigspor v 68 Aksaray Belediyespor | Both Halves Under 1.5 - No @1.33 | A half with 2+ goals (43) | 1.58+1.29 | 67%/69% | HYFOTWX | CKIV | OK: 2.87 goals expected, so one half should have 2+ | 5-1 (2 src) **WIN** |
| 10:00 | 2. Lig | Erbaaspor v Menemenspor AS | Erbaaspor Draw No Bet @1.21 | Home favourite, draw covered (38) | 1.18+0.87 | 73%/75% | HYFOTWX | CKIV | OK: goal difference +0.31 backs Erbaaspor (win/draw/lose 43%/30%/27%) | 2-1 (2 src) **WIN** |
| 10:00 | 3. Lig | Etimesgut Belediyespor v Eskisehir Anadolu Spor Faaliyetleri AS | Etimesgut Belediyespor to win @1.56 | Model lean: result (21) | 1.58+0.90 | 55%/60% | YFOTWX | CKIV | OK: goal difference +0.68 backs Etimesgut Belediyespor (win/draw/lose 53%/25%/22%) | 3-0 (2 src) **WIN** |
| 10:00 | Vysshaya Liga | FC Neman Grodno v FC Gomel | Both Halves Under 1.5 - No @1.47 | A half with 2+ goals (57) | 1.50+1.53 | 64%/64% | HYFOTWX | CKIV | OK: 3.03 goals expected, so one half should have 2+ | 2-3 (2 src) **WIN** |
| 10:00 | Premier League | FC Orenburg v Rodina Moscow | FC Orenburg Draw No Bet @1.47 | Home favourite, draw covered (70) | 1.32+0.85 | 65%/64% | HYDFORTWX | CKEIV | OK: goal difference +0.47 backs FC Orenburg (win/draw/lose 48%/28%/24%) | 1-2 (2 src) **LOSS** |
| 10:00 | Vysshaya Liga | FC Torpedo Belaz Zhodino v FC Baranovichi | FC Torpedo Belaz Zhodino +0.5 @1.33 | Handicap on the home side the data backs (90) | 1.45+1.10 | 70%/71% | HYFOTWX | CKIV | OK: pivot from Under/BTTS-No to FC Torpedo Belaz Zhodino handicap, goal difference +0.35 | 1-2 (2 src) **LOSS** |
| 10:00 | 3. Lig | Fatsa Belediyespor v Beykoz Ishakli Spor Faaliyetleri AS | Fatsa Belediyespor to win @1.33 | Model lean: result (16) | 1.51+0.94 | 68%/71% | HYFOTWX | CKIV | OK: goal difference +0.57 backs Fatsa Belediyespor (win/draw/lose 51%/26%/23%) | 3-1 (SR) **WIN** |
| 10:00 | 2. Lig | Hekimoglu Trabzon v Kirklarelispor | Hekimoglu Trabzon Draw No Bet @1.4 | Home favourite, draw covered (8) | 1.27+1.03 | 62%/65% | HYFOTWX | CKIV | OK: goal difference +0.24 backs Hekimoglu Trabzon (win/draw/lose 42%/28%/30%) | 2-0 (2 src) **WIN** |
| 10:00 | 3. Lig | Karadeniz Eregli Belediye Spor v Duzcespor | Duzcespor to win @1.68 | Model lean: result (22) | 0.89+1.60 | 52%/56% | HYFOTX | CKI | OK: goal difference -0.71 backs Duzcespor (win/draw/lose 21%/25%/54%) | 1-1 (2 src) **LOSS** |
| 10:00 | 3. Lig | Mazidagi Fosfat Spor v Karakopru Belediye SK | Over 2.5 Goals @1.76 | High-scoring game (26) | 1.73+1.30 | 54%/52% | HYFOTX | CKI | OK: 3.03 goals expected, selection needs goals | 2-0 (2 src) **LOSS** |
| 10:00 | 3. Lig | Osmaniyespor FK v Silifke Belediyespor | Over 3.5 Goals @2.1 | High-scoring game (72) | 2.20+1.27 | 44%/44% | HFOTWX | YCKIV | FLAG: Over 3.5 selected with expected total 3.47 below the line / 3.47 goals expected, selection needs goals | 3-2 (2 src) **WIN** |
| 10:00 | Primavera 2 | Pro Vercelli 1892 v AS Cittadella | Pro Vercelli 1892 Draw No Bet @1.62 | Home favourite, draw covered (13) | 1.43+1.19 | 56%/56% | HYFOTWX | CKIV | OK: goal difference +0.24 backs Pro Vercelli 1892 (win/draw/lose 43%/26%/31%) | 1-1 (2 src) **PUSH** |
| 10:00 | Primera Divisio | SC Escaldes v CE Carroi | SC Escaldes Draw No Bet @1.17 | Home favourite, draw covered (54) | 1.57+1.16 | 79%/77% | HYFOTX | CKI | OK: goal difference +0.41 backs SC Escaldes (win/draw/lose 47%/25%/28%) | 2-1 (2 src) **WIN** |
| 10:00 | Persha Liga | SC Poltava v FSK Mariupol | Draw or FSK Mariupol (X2) @1.29 | Model lean: result (5) | 1.31+1.52 | 71%/70% | HYFOTWX | CKIV | OK: goal difference -0.21 backs FSK Mariupol (win/draw/lose 33%/25%/42%) | 0-0 (2 src) **WIN** |
| 10:00 | Vysshaya Liga | Slavia Mozyr v FC Brest | Both Halves Under 1.5 - No @1.4 | A half with 2+ goals (68) | 1.56+1.65 | 67%/67% | HYCFOTWX | KIV | OK: 3.20 goals expected, so one half should have 2+ | 0-1 (2 src) **LOSS** |
| 10:00 | 3. Lig | Talasgucu Belediyespor v Yaz Sigorta Adaletgucu Spor | Over 2.5 Goals @1.36 | High-scoring game (96) | 2.79+1.39 | 68%/67% | FOTVX | YCKI | OK: 4.18 goals expected, selection needs goals | 3-0 (SR) **WIN** |
| 10:30 | Tercera Federacion, Group 15 | CD Subiza v UD Mutilvera | UD Mutilvera Draw No Bet @1.55 | Away favourite, draw covered (30) | 1.28+1.63 | 51%/58% | HYFOTWX | CKIV | OK: goal difference -0.35 backs UD Mutilvera (win/draw/lose 30%/24%/46%) | 1-1 (2 src) **PUSH** |
| 10:30 | Tercera Federacion, Group 16 | Casalarreina CF v Comillas CF | Over 1.5 Goals @1.2 | Model lean: goals (30) | 1.79+1.73 | 77%/76% | HYFOTWX | CKIV | OK: 3.52 goals expected, selection needs goals | 1-0 (2 src) **LOSS** |
| 10:30 | Segunda Federacion | Club Deportiva Minera v Valencia CF Mestalla | Club Deportiva Minera Draw No Bet @1.44 | Home favourite, draw covered (86) | 1.55+0.92 | 64%/62% | YFOTWX | CKIV | OK: goal difference +0.63 backs Club Deportiva Minera (win/draw/lose 52%/26%/23%) | 1-1 (2 src) **PUSH** |
| 10:30 | Super Lig | Corum FK v Kocaelispor | Kocaelispor Draw No Bet @2.55 | Away favourite, draw covered (58) | 1.23+1.65 | 38%/38% | HYEDFOTWX | CKIV | FLAG: Elo (1506 v 1489, +60 home) backs home, selection backs away / goal difference -0.42 backs Kocaelispor (win/draw/lose 29%/24%/47%) | 0-1 (2 src) **WIN** |
| 10:30 | Tercera Federacion, Group 7 | Cp Parla Escuela v Las Rozas CF | BTTS - Yes @1.68 | Both teams to score (58) | 1.53+1.54 | 54%/53% | YFOTX | CKI | OK: each side expected 1.53 / 1.54 goals | 3-1 (2 src) **WIN** |
| 10:30 | Super League 2 | Hellas Syrou v AE Larissa FC | BTTS - No @1.85 | One side may not score (68) | 0.95+1.17 | 48%/49% | YFOTX | CKI | FLAG: BTTS No survived the AH pivot / each side expected 0.95 / 1.17 goals | 3-0 (2 src) **WIN** |
| 10:30 | 1. Lig | Pendikspor v Igdir FK | Igdir FK Draw No Bet @1.78 | Away favourite, draw covered (66) | 0.89+1.32 | 53%/52% | HYCFOTWX | KIV | OK: goal difference -0.43 backs Igdir FK (win/draw/lose 25%/28%/46%) | 3-0 (2 src) **LOSS** |
| 10:30 | Tercera Federacion, Group 6 | SC Torrevieja CF v FC Jove Espanol San Vicente | BTTS - No @1.76 | Model lean: both teams to score (4) | 1.26+1.15 | 50%/51% | YFOTX | CKI | FLAG: BTTS No survived the AH pivot / each side expected 1.26 / 1.15 goals | 3-1 (2 src) **LOSS** |
| 10:30 | Premier League | Shabana FC v Ulinzi Stars FC | Ulinzi Stars FC +0.5 @1.55 | Handicap on the away side the data backs (36) | 0.97+1.09 | 62%/60% | HYFOTX | CKI | FLAG: thin edge: gd -0.12 and the price favours home; pivot to a side market on a near-level fixture (gd -0.12): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Ulinzi Stars FC handicap, goal difference -0.12 | 2-1 (2 src) **LOSS** |
| 10:30 | Premier League | Shamakhi FK v Gabala FK | Both Halves Under 1.5 - No @1.63 | A half with 2+ goals (38) | 1.39+1.44 | 58%/57% | HYFOTWX | CKIV | OK: 2.83 goals expected, so one half should have 2+ | 2-0 (2 src) **LOSS** |
| 10:45 | Tercera Federacion, Group 7 | CD Mostoles URJC v UD Sanse | CD Mostoles URJC -1.5 @1.9 | Home side dominant (88) | 2.62+0.84 | 44%/48% | HYFOTWX | CKIV | OK: goal difference +1.78 backs CD Mostoles URJC (win/draw/lose 75%/15%/10%) | 2-1 (SR) **LOSS** |
| 10:45 | Segunda Federacion | UD Castellonense v Elche Ilicitano CF | Over 3.5 Goals @2.2 | High-scoring game (70) | 1.95+1.50 | 41%/42% | HYFOTX | CKI | FLAG: Over 3.5 selected with expected total 3.45 below the line / 3.45 goals expected, selection needs goals | 1-0 (2 src) **LOSS** |
| 11:00 | Tercera Federacion, Group 7 | AD Union Adarve v AD Cala Pozuelo | AD Union Adarve Draw No Bet @1.41 | Home favourite, draw covered (5) | 1.50+1.26 | 64%/64% | YFOTWX | CKIV | OK: goal difference +0.24 backs AD Union Adarve (win/draw/lose 43%/25%/32%) | 1-0 (2 src) **WIN** |
| 11:00 | Cambodian Premier League | Angkor Tiger FC v Nagaworld FC | Angkor Tiger FC Draw No Bet @1.7 | Home favourite, draw covered (3) | 1.61+1.38 | 56%/53% | HYFOTWX | CKIV | OK: goal difference +0.23 backs Angkor Tiger FC (win/draw/lose 43%/24%/33%) | 2-1 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 2 | Aviles Stadium CF v UD Gijon Industrial | BTTS - Yes @1.86 | Model lean: both teams to score (12) | 1.35+1.42 | 50%/48% | HYFOTWX | CKIV | OK: each side expected 1.35 / 1.42 goals | 0-2 (2 src) **LOSS** |
| 11:00 | Tercera Federacion, Group 13 | CA Pulpileno v Olimpico Totana | BTTS - Yes @1.84 | Both teams to score (21) | 1.25+1.36 | 49%/49% | HYFOTWX | CKIV | OK: each side expected 1.25 / 1.36 goals | 4-1 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 1 | CD Arenteiro v Viveiro CF | CD Arenteiro Draw No Bet @1.43 | Home favourite, draw covered (10) | 1.32+1.10 | 61%/64% | YFOTWX | CKIV | OK: goal difference +0.22 backs CD Arenteiro (win/draw/lose 42%/27%/31%) | 3-0 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 11 | CD Ibiza Islas Pitiusas v CD Llosetense | BTTS - No @1.64 | One side may not score (98) | 0.87+0.68 | 55%/55% | HYFOTWX | CKIV | FLAG: BTTS No survived the AH pivot / each side expected 0.87 / 0.68 goals | 0-0 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 2 | CD Lealtad de Villaviciosa v Condal Club | CD Lealtad de Villaviciosa Draw No Bet @1.26 | Home favourite, draw covered (76) | 1.51+0.98 | 70%/72% | HYFOTWX | CKIV | OK: goal difference +0.53 backs CD Lealtad de Villaviciosa (win/draw/lose 50%/26%/25%) | 0-0 (2 src) **PUSH** |
| 11:00 | Tercera Federacion, Group 8 | CD Virgen Del Camino v Palencia CF | CD Virgen Del Camino Draw No Bet @1.78 | Home favourite, draw covered (89) | 1.45+0.83 | 55%/51% | HYFOTWX | CKIV | OK: goal difference +0.62 backs CD Virgen Del Camino (win/draw/lose 52%/27%/22%) | 1-2 (2 src) **LOSS** |
| 11:00 | Tercera Federacion, Group 5 | CE L'Hospitalet v FC Martinenc | CE L'Hospitalet Draw No Bet @1.27 | Home favourite, draw covered (32) | 1.50+1.14 | 72%/72% | HYFOTWX | CKIV | OK: goal difference +0.36 backs CE L'Hospitalet (win/draw/lose 45%/26%/29%) | 1-0 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 7 | CF Fuenlabrada v CD Galapagar | CF Fuenlabrada Draw No Bet @1.23 | Home favourite, draw covered (4) | 1.73+1.50 | 69%/74% | YFOTWX | CKIV | OK: goal difference +0.23 backs CF Fuenlabrada (win/draw/lose 43%/23%/33%) | 2-0 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 5 | CF Pobla de Mafumet v FE Grama | Under 3.5 Goals @1.24 | Low-scoring game (24) | 0.95+1.19 | 75%/74% | HYFOTWX | CKIV | FLAG: Under selection survived the AH pivot / only 2.14 goals expected, selection is the Under | 1-1 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 7 | CF Pozuelo de Alarcon v Real Aranjuez CF | BTTS - Yes @1.68 | Both teams to score (82) | 1.57+1.43 | 54%/54% | HYFOTWX | CKIV | OK: each side expected 1.57 / 1.43 goals | 1-1 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 14 | CF Villanovense v EF Puebla de la Calzada | CF Villanovense Draw No Bet @1.15 | Home favourite, draw covered (19) | 1.30+1.02 | 77%/79% | HYFOTWX | CKIV | OK: goal difference +0.28 backs CF Villanovense (win/draw/lose 43%/28%/29%) | 4-1 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 5 | Cerdanyola del Valles v UE Tona | Cerdanyola del Valles Draw No Bet @1.62 | Home favourite, draw covered (44) | 1.10+0.78 | 56%/56% | HYFOTWX | CKIV | OK: goal difference +0.32 backs Cerdanyola del Valles (win/draw/lose 43%/31%/26%) | 3-1 (2 src) **WIN** |
| 11:00 | Tercera Federacion, Group 10 | Conil CF v CD Egabrense | CD Egabrense Draw No Bet @2.05 | Away favourite, draw covered (65) | 1.06+1.49 | 44%/44% | YFOTWX | CKIV | OK: goal difference -0.43 backs CD Egabrense (win/draw/lose 27%/26%/47%) | 1-0 (2 src) **LOSS** |
| 11:00 | Tercera Federacion, Group 10 | Dos Hermanas CF 1971 v Chiclana CF | Dos Hermanas CF 1971 to win @1.31 | Home side dominant (40) | 2.45+1.32 | 68%/72% | HYFOTX | CKI | OK: goal difference +1.13 backs Dos Hermanas CF 1971 (win/draw/lose 62%/18%/19%) | 1-1 (2 src) **LOSS** |
| 11:00 | Superliga | FC Andijon v FC Bunyodkor | Both Halves Under 1.5 - No @1.47 | A half with 2+ goals (49) | 1.52+1.41 | 64%/62% | HYFOTWX | CKIV | OK: 2.93 goals expected, so one half should have 2+ | 3-1 (2 src) **WIN** |
| 11:00 | Premier League | FC Epitsentr Kamianets-Podilskyi v LNZ Cherkasy | LNZ Cherkasy +0.5 @1.22 | Handicap on the away side the data backs (69) | 0.84+1.11 | 74%/77% | HYFORTWX | CKIV | OK: pivot from Under/BTTS-No to LNZ Cherkasy handicap, goal difference -0.27 | 0-2 (2 src) **WIN** |
| 11:00 | Premier League | FC Kryvbas Kriviy Rih v Veres Rivne | Veres Rivne +0.5 @1.62 | Handicap on the away side the data backs (57) | 1.25+1.27 | 60%/58% | HYORTX | CKFIV | FLAG: thin edge: gd -0.02 and the price favours home; pivot to a side market on a near-level fixture (gd -0.02): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Veres Rivne handicap, goal difference -0.02 | 2-0 (2 src) **LOSS** |
| 11:00 | 1. Liga | FK Veles Moscow v FK Ufa | FK Veles Moscow +0.5 @1.27 | Handicap on the home side the data backs (33) | 1.17+1.07 | 73%/73% | HYFOTWX | CKIV | FLAG: pivot to a side market on a near-level fixture (gd +0.10): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to FK Veles Moscow handicap, goal difference +0.10 | 4-1 (2 src) **WIN** |
| 11:00 | V-League 1 | Hai Phong FC v The Cong - Viettel FC | Hai Phong FC Draw No Bet @2.25 | Home favourite, draw covered (43) | 1.52+1.15 | 45%/41% | HYCFOTX | KI | OK: goal difference +0.37 backs Hai Phong FC (win/draw/lose 46%/25%/29%) | 3-2 (2 src) **WIN** |
| 11:00 | III Liga, Group 4 | JKS 1909 Jaroslaw v KS Wisloka Debica | Both Halves Under 1.5 - No @1.3 | A half with 2+ goals (91) | 2.03+1.62 | 72%/70% | HYFOTX | CKI | OK: 3.66 goals expected, so one half should have 2+ | 2-2 (2 src) **WIN** |
| 11:00 | II Liga | KS Hutnik Krakow SSA v Sandecja Nowy Sacz | BTTS - Yes @1.54 | Both teams to score (58) | 1.29+1.32 | 58%/59% | HYFOTWX | CKIV | OK: each side expected 1.29 / 1.32 goals | 0-1 (2 src) **LOSS** |
| 11:00 | 1. Liga | Leningradets v FC Volga Ulyanovsk | Both Halves Under 1.5 - No @1.61 | A half with 2+ goals (53) | 1.44+1.54 | 61%/58% | HYFOTWX | CKIV | OK: 2.98 goals expected, so one half should have 2+ | 2-3 (2 src) **WIN** |
| 11:00 | Liga Portugal 3 | Louletano DC v UD Oliveirense | Under 2.5 Goals @1.59 | Model lean: goals (15) | 1.24+1.15 | 57%/57% | HYFOTWX | CKIV | FLAG: Under selection survived the AH pivot / 2.39 goals expected, selection needs goals | 0-1 (2 src) **WIN** |
| 11:00 | Segunda Federacion | Marbella FC v RC Recreativo de Huelva | RC Recreativo de Huelva Draw No Bet @1.45 | Away favourite, draw covered (84) | 0.86+1.42 | 60%/62% | HYFOTWX | CKIV | OK: goal difference -0.56 backs RC Recreativo de Huelva (win/draw/lose 23%/27%/50%) | 1-1 (2 src) **PUSH** |
| 11:00 | Philippines Footb. League | Mendiola FC v Philippine Army | Mendiola FC to win @1.18 | Home side dominant (93) | 3.73+1.31 | 76%/80% | HYFOTWX | CKIV | OK: goal difference +2.42 backs Mendiola FC (win/draw/lose 81%/11%/9%) | 7-1 (2 src) **WIN** |
| 11:00 | Thai League 2 | Nakhon Ratchasima FC v Uttaradit Saksiam FC | Nakhon Ratchasima FC Draw No Bet @1.41 | Home favourite, draw covered (18) | 1.64+1.35 | 65%/64% | YCFOTWX | KIV | OK: goal difference +0.29 backs Nakhon Ratchasima FC (win/draw/lose 44%/24%/32%) | 3-1 (2 src) **WIN** |
| 11:00 | Superliga | PFC Nasaf v AGMK FC | PFC Nasaf Draw No Bet @1.34 | Home favourite, draw covered (73) | 1.60+1.07 | 66%/68% | HYFOTWX | CKIV | OK: goal difference +0.53 backs PFC Nasaf (win/draw/lose 50%/25%/25%) | 3-0 (SR) **WIN** |
| 11:00 | Thai League 2 | Phrae United v Mahasarakham United FC | Phrae United Draw No Bet @1.43 | Home favourite, draw covered (60) | 1.78+1.31 | 65%/64% | HYFOTWX | CKIV | OK: goal difference +0.47 backs Phrae United (win/draw/lose 48%/23%/28%) | 2-1 (2 src) **WIN** |
| 11:00 | Primera Federacion | Racing Club de Ferrol v Merida AD | Merida AD Draw No Bet @2.35 | Away favourite, draw covered (32) | 1.01+1.33 | 39%/39% | HYFOTWX | CKIV | OK: goal difference -0.32 backs Merida AD (win/draw/lose 28%/28%/44%) | 1-1 (2 src) **PUSH** |
| 11:00 | Tercera Federacion, Group 10 | Real Balompedica Linense v Bollullos CF | Real Balompedica Linense Draw No Bet @1.25 | Home favourite, draw covered (75) | 1.25+0.78 | 73%/73% | HYFOTWX | CKIV | OK: goal difference +0.47 backs Real Balompedica Linense (win/draw/lose 47%/29%/23%) | 1-0 (2 src) **WIN** |
| 11:00 | Segunda Federacion | Real Valladolid Promesas v UB Conquense | Real Valladolid Promesas Draw No Bet @1.98 | Home favourite, draw covered (61) | 2.12+1.60 | 50%/45% | YFOTWX | CKIV | OK: goal difference +0.52 backs Real Valladolid Promesas (win/draw/lose 50%/21%/29%) | 2-2 (2 src) **PUSH** |
| 11:00 | Tercera Federacion, Group 2 | Sporting Atletico v Andes CF | Sporting Atletico to win @1.01 | Home win without conceding (69) | 2.24+0.71 | 89%/94% | YFOTVWX | CKI | OK: goal difference +1.53 backs Sporting Atletico (win/draw/lose 72%/18%/10%) | 2-1 (SR) **WIN** |
| 11:00 | Thai League 1 | Sukhothai FC v Bangkok United FC | Both Halves Under 1.5 - No @1.38 | A half with 2+ goals (5) | 1.20+1.36 | 65%/68% | HYFOTWX | CKIV | OK: 2.56 goals expected, so one half should have 2+ | 0-0 (2 src) **LOSS** |
| 11:00 | Segunda Federacion | UD Barbastro v SD Logrones | UD Barbastro Draw No Bet @1.35 | Home favourite, draw covered (25) | 1.34+1.05 | 67%/67% | HYFOTWX | CKIV | OK: goal difference +0.29 backs UD Barbastro (win/draw/lose 43%/27%/29%) | 0-0 (2 src) **PUSH** |
| 11:00 | Segunda Federacion | UD Las Palmas Atletico v CD Estepona | CD Estepona Draw No Bet @1.45 | Away favourite, draw covered (36) | 1.54+1.92 | 60%/62% | YFOTWX | CKIV | OK: goal difference -0.38 backs CD Estepona (win/draw/lose 31%/22%/47%) | 1-2 (2 src) **WIN** |
| 11:00 | Segunda Federacion | UD Tamaraceite v CD Ciudad de Lucena | Draw or CD Ciudad de Lucena (X2) @1.32 | Model lean: result (26) | 1.13+1.95 | 67%/69% | YFOTWX | CKIV | OK: goal difference -0.82 backs CD Ciudad de Lucena (win/draw/lose 22%/22%/56%) | 1-2 (2 src) **WIN** |
| 11:15 | Eredivisie | ADO Den Haag v FC Utrecht | Over 3 Goals @1.9 | High-scoring game (94) | 2.08+1.97 | 54%/51% | HYEDFORTWX | CKIV | OK: 4.05 goals expected, selection needs goals | 3-4 (2 src) **WIN** |
| 11:15 | Tercera Federacion, Group 11 | CE Andratx v UD Arenal | UD Arenal +1.5 @1.92 | Away side stays close (39) | 2.05+1.24 | 51%/48% | YFOTWX | CKIV | OK: CE Andratx favoured by 0.81 goals; the other side only needs the handicap | 5-2 (2 src) **LOSS** |
| 11:15 | Superliga | PFC Sogdiana v Navbahor | Navbahor Draw No Bet @1.24 | Away favourite, draw covered (95) | 1.15+1.89 | 71%/73% | HYFOTWX | CKIV | OK: goal difference -0.74 backs Navbahor (win/draw/lose 23%/22%/55%) | 2-1 (2 src) **LOSS** |
| 11:30 | Thai League 1 | Ayutthaya United FC v Rayong FC | Ayutthaya United FC Draw No Bet @1.66 | Home favourite, draw covered (94) | 1.83+1.12 | 57%/56% | HYFOTWX | CKIV | OK: goal difference +0.71 backs Ayutthaya United FC (win/draw/lose 54%/23%/23%) | 2-2 (2 src) **PUSH** |
| 11:30 | Premier League | BG Tampines Rovers v Albirex Niigata Singapore FC | Both Halves Under 1.5 - No @1.29 | A half with 2+ goals (80) | 1.79+1.62 | 71%/71% | HYFOTWX | CKIV | OK: 3.41 goals expected, so one half should have 2+ | 1-0 (SR) **LOSS** |
| 11:30 | Tercera Federacion, Group 4 | Deportivo Alaves C v SCD Durango | Deportivo Alaves C Draw No Bet @1.43 | Home favourite, draw covered (2) | 1.64+1.39 | 65%/64% | HYFOTX | CKI | OK: goal difference +0.25 backs Deportivo Alaves C (win/draw/lose 43%/24%/33%) | 0-1 (2 src) **LOSS** |
| 11:30 | Parva Liga | FC Arda Kardzhali v FC CSKA 1948 | FC CSKA 1948 Draw No Bet @1.89 | Away favourite, draw covered (54) | 1.14+1.55 | 48%/49% | HYFOTWX | CKIV | OK: goal difference -0.41 backs FC CSKA 1948 (win/draw/lose 28%/25%/47%) | 2-1 (2 src) **LOSS** |
| 11:30 | Serie C, Group A | FC Arzignano Valchiampo v AC Trento | Both Halves Under 1.5 - No @1.47 | A half with 2+ goals (52) | 1.38+1.59 | 65%/62% | HYFORTWX | CKIV | OK: 2.97 goals expected, so one half should have 2+ | 1-0 (2 src) **LOSS** |
| 11:30 | Indian Super League | FC Goa v Kerala Blasters FC | BTTS - Yes @1.64 | Both teams to score (58) | 1.39+1.27 | 54%/56% | HYFOTWX | CKIV | OK: each side expected 1.39 / 1.27 goals | 2-3 (2 src) **WIN** |
| 11:30 | Tercera Federacion, Group 14 | Jerez CF v AD Llerenense | AD Llerenense Draw No Bet @1.79 | Away favourite, draw covered (63) | 0.98+1.38 | 49%/51% | HYFOTWX | CKIV | OK: goal difference -0.40 backs AD Llerenense (win/draw/lose 26%/27%/46%) | 1-4 (2 src) **WIN** |
| 11:30 | Thai League 2 | Muang Loei United FC v Satun United FC | BTTS - Yes @1.6 | Model lean: both teams to score (21) | 1.52+1.46 | 58%/56% | YCFOTX | KI | OK: each side expected 1.52 / 1.46 goals | 1-1 (2 src) **WIN** |
| 11:30 | Tercera Federacion, Group 3 | SD Solares Medio Cudeyo v SD Torina | SD Torina Draw No Bet @1.47 | Away favourite, draw covered (51) | 0.72+1.04 | 60%/62% | HYFOTWX | CKIV | OK: goal difference -0.32 backs SD Torina (win/draw/lose 25%/33%/43%) | 2-1 (2 src) **LOSS** |
| 11:30 | Serie C, Group B | Spezia Calcio v ASD Pineto Calcio | Spezia Calcio to Win Either Half - Yes @1.23 | Home side to win a half (50) | 1.76+0.90 | 73%/73% | YFORTWX | CKIV | OK: goal difference +0.86 backs Spezia Calcio (win/draw/lose 58%/23%/19%) | 2-1 (2 src) **WIN** |
| 11:30 | Serie A | Udinese v Fiorentina | Both Halves Under 1.5 - No @1.52 | A half with 2+ goals (81) | 1.48+1.95 | 64%/63% | HYEDFIORTWX | CKV | OK: 3.42 goals expected, so one half should have 2+ | 1-0 (2 src) **LOSS** |
| 11:30 | Premier League | Young Lions FC v Lion City Sailors FC | Lion City Sailors FC to win @1.03 | Away win without conceding (93) | 0.71+3.61 | 88%/93% | HYFOTWX | CKIV | OK: goal difference -2.90 backs Lion City Sailors FC (win/draw/lose 4%/8%/89%) | 1-2 (2 src) **WIN** |
| 11:45 | Prva NL | HNK Cibalia Vinkovci v NK Opatija | NK Opatija +0.5 @1.79 | Handicap on the away side the data backs (40) | 1.07+1.10 | 53%/51% | HYFOTWX | CKIV | FLAG: thin edge: gd -0.03 and the price favours home; pivot to a side market on a near-level fixture (gd -0.03): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to NK Opatija handicap, goal difference -0.03 | 1-1 (2 src) **WIN** |
| 12:00 | Premier League | Adama City FC v Hawassa Kenema SC | BTTS - No @1.52 | Model lean: both teams to score (8) | 1.15+1.14 | 58%/59% | HYFOTWX | CKIV | FLAG: BTTS No survived the AH pivot / each side expected 1.15 / 1.14 goals | 2-0 (2 src) **WIN** |
| 12:00 | 3. Lig | Altay Izmir v Kepez Spor Futbol AS | Kepez Spor Futbol AS Draw No Bet @1.83 | Away favourite, draw covered (79) | 0.89+1.39 | 48%/50% | HYFOTWX | CKIV | OK: goal difference -0.50 backs Kepez Spor Futbol AS (win/draw/lose 24%/27%/49%) | 0-1 (2 src) **WIN** |
| 12:00 | 2. Lig | Arnavutkoy Belediyesi Genclik Ve Spor v Mus 1984 Musspor | Both Halves Under 1.5 - No @1.25 | A half with 2+ goals (85) | 1.26+2.28 | 73%/74% | HYFOTWX | CKIV | OK: 3.54 goals expected, so one half should have 2+ | 1-3 (2 src) **WIN** |
| 12:00 | 2. Lig | Belediye Derincespor v Adana Demirspor | Over 3.5 Goals @1.55 | High-scoring game (94) | 2.78+1.13 | 54%/59% | YFOTVWX | CKI | OK: 3.91 goals expected, selection needs goals | 7-2 (SR) **WIN** |
| 12:00 | Segunda Federacion | Betis Deportivo Balompie v Club Atletico Central | Betis Deportivo Balompie Draw No Bet @1.13 | Home favourite, draw covered (46) | 1.42+1.02 | 76%/80% | YFOTWX | CKIV | OK: goal difference +0.40 backs Betis Deportivo Balompie (win/draw/lose 46%/27%/27%) | 2-0 (2 src) **WIN** |
| 12:00 | Super League | Borneo Samarinda v Persik Kediri | Both Halves Under 1.5 - No @1.4 | A half with 2+ goals (1) | 1.26+1.25 | 65%/65% | HYFOTWX | CKIV | OK: 2.51 goals expected, so one half should have 2+ | 3-2 (2 src) **WIN** |
| 12:00 | Tercera Federacion, Group 12 | CD Marino v CD San Miguel | CD San Miguel +0.5 @1.5 | Handicap on the away side the data backs (12) | 1.17+1.28 | 62%/61% | HYFOTWX | CKIV | FLAG: thin edge: gd -0.11 and the price favours home; pivot to a side market on a near-level fixture (gd -0.11): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to CD San Miguel handicap, goal difference -0.11 | 2-1 (2 src) **LOSS** |
| 12:00 | Premier League | Everton v Liverpool | Liverpool Draw No Bet @1.33 | Away favourite, draw covered (52) | 1.15+1.53 | 67%/71% | HYEDFORTWX | CKIV | OK: goal difference -0.38 backs Liverpool (win/draw/lose 28%/25%/46%) | 1-1 (2 src) **PUSH** |
| 12:00 | 1. Liga | FC Neftekhimik Nizhnekamsk v FC Nizhny Novgorod | FC Nizhny Novgorod to Win Either Half - Yes @1.29 | Away side to win a half (50) | 0.69+1.55 | 68%/70% | HYCFOTWX | KIV | OK: goal difference -0.86 backs FC Nizhny Novgorod (win/draw/lose 17%/25%/58%) | 0-0 (SR) **LOSS** |
| 12:00 | Persha Liga | FC Niva Ternopil v FC Ucsa Tarasivka | FC Niva Ternopil Draw No Bet @1.24 | Home favourite, draw covered (72) | 1.67+1.12 | 71%/73% | HYFOTWX | CKIV | OK: goal difference +0.55 backs FC Niva Ternopil (win/draw/lose 50%/24%/26%) | 1-0 (2 src) **WIN** |
| 12:00 | 1. CFL | FK Arsenal Tivat v OFK Petrovac | OFK Petrovac win to nil - Yes @2.2 | Away win without conceding (50) | 0.58+1.68 | 38%/42% | HYFOTWX | CKIV | OK: goal difference -1.10 backs OFK Petrovac (win/draw/lose 12%/23%/64%) | 1-1 (2 src) **LOSS** |
| 12:00 | Prva Liga | FK Borac Cacak v Gfk Dubocica | FK Borac Cacak Draw No Bet @1.19 | Home favourite, draw covered (95) | 1.43+0.79 | 73%/76% | HYFOTWX | CKIV | OK: goal difference +0.64 backs FK Borac Cacak (win/draw/lose 52%/27%/21%) | not finished / unresolved |
| 12:00 | 2. CFL | FK Jedinstvo Bijelo Polje v FK Berane | FK Berane +1.5 @1.77 | Away side stays close (6) | 1.96+0.99 | 53%/52% | HYFOTWX | CKIV | OK: FK Jedinstvo Bijelo Polje favoured by 0.97 goals; the other side only needs the handicap | not finished / unresolved |
| 12:00 | 2. CFL | FK Kom Podgorica v FK Budva | FK Kom Podgorica Draw No Bet @1.37 | Home favourite, draw covered (42) | 1.75+1.36 | 63%/66% | HYFOTX | CKIV | OK: goal difference +0.39 backs FK Kom Podgorica (win/draw/lose 47%/23%/30%) | 2-0 (2 src) **WIN** |
| 12:00 | 2. CFL | FK Rudar Pljevlja v FK Iskra Danilovgrad | FK Rudar Pljevlja to win @2.25 | Home side dominant (12) | 1.83+0.83 | 44%/41% | HFOTWX | YCIV | OK: goal difference +1.00 backs FK Rudar Pljevlja (win/draw/lose 61%/22%/16%) | 1-1 (2 src) **LOSS** |
| 12:00 | 2. Lig | Fethiyespor v Iskenderun FK | Fethiyespor Draw No Bet @1.06 | Home favourite, draw covered (88) | 1.75+1.08 | 83%/85% | HYFOTWX | CKIV | OK: goal difference +0.67 backs Fethiyespor (win/draw/lose 53%/24%/23%) | 5-0 (2 src) **WIN** |
| 12:00 | Superliga | KF Feronikeli v FC Prishtina | BTTS - No @1.78 | One side may not score (68) | 1.00+1.18 | 49%/51% | HYFOTWX | CKIV | FLAG: BTTS No survived the AH pivot / each side expected 1.00 / 1.18 goals | not finished / unresolved |
| 12:00 | NB II | Karcag SE v FC Nagykanizsai | Both Halves Under 1.5 - No @1.47 | A half with 2+ goals (35) | 1.38+1.44 | 64%/62% | YFOTX | CKI | OK: 2.82 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 12:00 | Premier League | Kenya Commercial Bank v Bandari FC | Kenya Commercial Bank Draw No Bet @1.35 | Home favourite, draw covered (85) | 1.16+0.60 | 66%/69% | HYCFOTWX | KIV | OK: goal difference +0.56 backs Kenya Commercial Bank (win/draw/lose 49%/31%/19%) | 1-0 (SR) **WIN** |
| 12:00 | Thai League 2 | Pattaya Dolphins United v Nongbua Pitchaya FC | Nongbua Pitchaya FC Draw No Bet @1.55 | Away favourite, draw covered (87) | 1.25+1.94 | 55%/59% | HYCFOTWX | KIV | OK: goal difference -0.69 backs Nongbua Pitchaya FC (win/draw/lose 25%/22%/53%) | 3-1 (2 src) **LOSS** |
| 12:00 | Thai League 1 | Port FC v Prachuap FC | Both Halves Under 1.5 - No @1.41 | A half with 2+ goals (41) | 1.33+1.52 | 66%/65% | HYFOTWX | CKIV | OK: 2.85 goals expected, so one half should have 2+ | 1-1 (2 src) **LOSS** |
| 12:00 | Premier League | Posta Rangers FC v Nairobi United FC | Nairobi United FC Draw No Bet @1.44 | Away favourite, draw covered (47) | 1.05+1.42 | 63%/64% | HYFOTWX | CKIV | OK: goal difference -0.37 backs Nairobi United FC (win/draw/lose 28%/27%/46%) | 0-0 (2 src) **PUSH** |
| 12:00 | 1. Liga | SK Rotor Volgograd v FC Kamaz Naberezhnye Chelny | SK Rotor Volgograd Draw No Bet @1.46 | Home favourite, draw covered (14) | 1.44+1.17 | 63%/64% | HYFOTWX | CKIV | OK: goal difference +0.27 backs SK Rotor Volgograd (win/draw/lose 43%/26%/31%) | 1-0 (2 src) **WIN** |
| 12:00 | 1. Liga | Slavia Prague v FC Banik Ostrava | Slavia Prague or Over 2.5 - Yes @1.09 | Home side or goals (74) | 2.05+0.99 | 82%/84% | HYFOTWX | CKIV | OK: 3.03 goals expected, selection needs goals | 3-2 (2 src) **WIN** |
| 12:00 | Championship | Swansea City v Cardiff City | Cardiff City +1 @1.39 | Away side stays close (65) | 1.88+1.33 | 68%/68% | HYEDFORTWX | CKIV | OK: Swansea City favoured by 0.55 goals; the other side only needs the handicap | 3-0 (2 src) **LOSS** |
| 12:00 | 3. Lig | Usakspor v Karsiyaka | Karsiyaka to win @1.66 | Away win without conceding (36) | 0.66+1.69 | 54%/56% | HYFOTWX | CKIV | OK: goal difference -1.03 backs Karsiyaka (win/draw/lose 14%/24%/62%) | 0-2 (2 src) **WIN** |
| 12:00 | 3. Lig | Yalova FK 77 Spor Kulubu v Zonguldak Komurspor | Both Halves Under 1.5 - No @1.46 | A half with 2+ goals (12) | 1.38+1.23 | 63%/63% | YFOTX | CKI | OK: 2.61 goals expected, so one half should have 2+ | 1-1 (2 src) **LOSS** |
| 12:15 | Premier League | FK Rostov v FK Krasnodar | Both Halves Under 1.5 - No @1.82 | A half with 2+ goals (22) | 1.37+1.33 | 53%/52% | HYEDFORTWX | CKIV | OK: 2.70 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 12:15 | Premier League | Nejmeh SC v Al Hikma | Nejmeh SC Draw No Bet @1.08 | Home favourite, draw covered (96) | 1.29+0.67 | 82%/84% | HYFOTWX | CKIV | OK: goal difference +0.62 backs Nejmeh SC (win/draw/lose 52%/29%/19%) | 1-1 (2 src) **PUSH** |
| 12:15 | Premier League | Reyady Abaseya v Shabab AL Sahel | Reyady Abaseya Draw No Bet @2.3 | Home favourite, draw covered (16) | 1.03+0.78 | 44%/40% | HYFOTX | CKI | FLAG: thin edge: gd +0.25 and the price favours away / goal difference +0.25 backs Reyady Abaseya (win/draw/lose 41%/32%/27%) | 1-1 (SR) **PUSH** |
| 12:30 | 2. Bundesliga | 1. FC Magdeburg v Energie Cottbus | 1. FC Magdeburg or Over 2.5 - Yes @1.16 | Home side or goals (84) | 2.09+1.17 | 80%/81% | HYEDFORTWX | CKIV | OK: 3.26 goals expected, selection needs goals | 2-1 (2 src) **WIN** |
| 12:30 | Division 1 | Damac FC v AL Jeel | Both Halves Under 1.5 - No @1.53 | A half with 2+ goals (37) | 1.84+0.99 | 61%/60% | HYFOTWX | CKIV | OK: 2.83 goals expected, so one half should have 2+ | 2-2 (2 src) **WIN** |
| 12:30 | 2nd Division | Doxa Katokopias v Digenis Akritas Morphou FC | Doxa Katokopias Draw No Bet @1.24 | Home favourite, draw covered (78) | 1.61+1.05 | 68%/73% | HYFOTWX | CKIV | OK: goal difference +0.56 backs Doxa Katokopias (win/draw/lose 50%/25%/25%) | 1-0 (2 src) **WIN** |
| 12:30 | 2. Bundesliga | Eintracht Braunschweig v Wolfsburg | Both Halves Under 1.5 - No @1.27 | A half with 2+ goals (40) | 1.31+1.54 | 74%/75% | HYEDFIORTWX | CKV | OK: 2.84 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 12:30 | 3. Liga | FC Viktoria Cologne v Fortuna Cologne | FC Viktoria Cologne or Over 2.5 - Yes @1.21 | Home side or goals (96) | 2.50+1.07 | 77%/76% | HYFORTWX | CKIV | OK: 3.58 goals expected, selection needs goals | 4-1 (2 src) **WIN** |
| 12:30 | 2. Bundesliga | Greuther Furth v Arminia Bielefeld | Both Halves Under 1.5 - No @1.51 | A half with 2+ goals (17) | 1.46+1.21 | 65%/63% | HYEDFORTWX | CKIV | OK: 2.67 goals expected, so one half should have 2+ | 0-0 (2 src) **LOSS** |
| 12:30 | Super League | Kamuzu Barracks FC v Dedza Dynamos FC | Kamuzu Barracks FC Draw No Bet @1.42 | Home favourite, draw covered (33) | 1.03+0.74 | 64%/64% | HYFOTX | CKI | OK: goal difference +0.29 backs Kamuzu Barracks FC (win/draw/lose 42%/33%/26%) | 2-0 (2 src) **WIN** |
| 12:30 | Premier League | Leopards SC v Tusker Football Club | Leopards SC +0.5 @1.37 | Handicap on the home side the data backs (83) | 0.96+0.66 | 70%/68% | HYFOTWX | CKIV | OK: pivot from Under/BTTS-No to Leopards SC handicap, goal difference +0.30 | 1-1 (2 src) **WIN** |
| 12:30 | 2. Lig | MKE Ankaragucu v Halide Edip Adivarspor | Halide Edip Adivarspor Draw No Bet @2.05 | Away favourite, draw covered (68) | 1.37+1.87 | 45%/44% | HYFOTWX | CKIV | OK: goal difference -0.50 backs Halide Edip Adivarspor (win/draw/lose 28%/23%/49%) | 2-5 (SR) **WIN** |
| 12:30 | Super League | Moyale Barracks v Big Bullets | Big Bullets Draw No Bet @1.31 | Away favourite, draw covered (99) | 0.73+1.44 | 66%/70% | HYFOTX | CKI | OK: goal difference -0.71 backs Big Bullets (win/draw/lose 19%/27%/54%) | 1-1 (2 src) **PUSH** |
| 12:30 | Prva NL | NK Croatia Zmijavci v NK Jadran LP | BTTS - Yes @1.73 | Model lean: both teams to score (11) | 1.42+1.34 | 54%/52% | YFOTWX | CKIV | OK: each side expected 1.42 / 1.34 goals | 2-1 (2 src) **WIN** |
| 12:30 | Vtora Liga | PFC Spartak Pleven v FC Yantra Gabrovo | PFC Spartak Pleven Draw No Bet @2.0 | Home favourite, draw covered (54) | 1.60+1.18 | 47%/45% | HYFOTWX | CKIV | OK: goal difference +0.42 backs PFC Spartak Pleven (win/draw/lose 47%/25%/28%) | not finished / unresolved |
| 12:30 | Vtora Liga | SFC Etar Veliko Tarnovo v OFC Nesebar | SFC Etar Veliko Tarnovo Draw No Bet @1.24 | Home favourite, draw covered (65) | 1.66+1.19 | 70%/73% | HYFOTWX | CKIV | OK: goal difference +0.47 backs SFC Etar Veliko Tarnovo (win/draw/lose 49%/24%/27%) | not finished / unresolved |
| 12:30 | Premier League | Saint George SC v Wolaita Dicha SC | Both Halves Under 1.5 - No @1.99 | A half with 2+ goals (3) | 1.17+1.38 | 46%/46% | HYFOTWX | CKIV | OK: 2.55 goals expected, so one half should have 2+ | 0-0 (2 src) **LOSS** |
| 12:30 | Pro League | St. Truidense VV v Genk | Both Halves Under 1.5 - No @1.36 | A half with 2+ goals (57) | 1.65+1.38 | 69%/70% | HYEDFORTWX | CKIV | OK: 3.03 goals expected, so one half should have 2+ | 3-3 (2 src) **WIN** |
| 12:40 | First Division | Al Urooba (UAE) v AL Bataeh (UAE) | Al Urooba (UAE) Draw No Bet @1.35 | Home favourite, draw covered (68) | 1.59+1.11 | 66%/67% | HYFOTWX | CKIV | OK: goal difference +0.48 backs Al Urooba (UAE) (win/draw/lose 48%/25%/27%) | 2-1 (2 src) **WIN** |
| 12:40 | First Division | Dibba Al Fujairah v Forte Virtus FC | BTTS - Yes @1.56 | Model lean: both teams to score (29) | 1.92+1.70 | 59%/58% | HYFOTWX | CKIV | OK: each side expected 1.92 / 1.70 goals | 0-1 (2 src) **LOSS** |
| 12:40 | Sultan Cup | Samail SC v Al Nahda | Samail SC Draw No Bet @3.4 | Home favourite, draw covered (58) | 1.74+1.29 | 31%/27% | HFOX | CKI | OK: goal difference +0.45 backs Samail SC (win/draw/lose 48%/23%/28%) | 0-2 (2 src) **LOSS** |
| 13:00 | Regionalliga North | 1. FC Phonix Lubeck v Kickers Emden | Both Halves Under 1.5 - No @1.21 | A half with 2+ goals (76) | 1.81+1.50 | 78%/76% | HFOTWX | CKIV | OK: 3.31 goals expected, so one half should have 2+ | not finished / unresolved |
| 13:00 | Premier League | AS Kigali v Sunrise FC | AS Kigali Draw No Bet @1.35 | Home favourite, draw covered (59) | 1.18+0.81 | 68%/67% | HYFOTWX | CKIV | OK: goal difference +0.37 backs AS Kigali (win/draw/lose 44%/30%/25%) | 1-1 (2 src) **PUSH** |
| 13:00 | Superliga | ASC Otelul Galati v FC Uta Arad | Both Halves Under 1.5 - No @1.63 | A half with 2+ goals (49) | 1.54+1.40 | 58%/57% | HYEDFORTWX | CKIV | OK: 2.94 goals expected, so one half should have 2+ | 1-0 (2 src) **LOSS** |
| 13:00 | Stars League | Al-Shamal v Al Rayyan SC | Over 3.5 Goals @2.1 | High-scoring game (96) | 1.93+2.24 | 45%/45% | HYFOTWX | CKIV | OK: 4.17 goals expected, selection needs goals | 2-2 (2 src) **WIN** |
| 13:00 | 1. Lig | Antalyaspor v Fatih Karagumruk Istanbul | Antalyaspor +1.5 @1.13 | Home side stays close (63) | 1.06+1.65 | 83%/83% | HYCFOTWX | KIV | OK: Fatih Karagumruk Istanbul favoured by 0.59 goals; the other side only needs the handicap | 3-0 (2 src) **WIN** |
| 13:00 | Super League 2 | Apollon Kalamarias v Panthrakikos FC Komotini | Apollon Kalamarias +0.5 @1.62 | Handicap on the home side the data backs (57) | 1.05+1.04 | 61%/56% | HYFOTX | CKI | FLAG: thin edge: gd +0.01 and the price favours away; pivot to a side market on a near-level fixture (gd +0.01): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Apollon Kalamarias handicap, goal difference +0.01 | 2-3 (2 src) **LOSS** |
| 13:00 | 1. Lig | Boluspor v Esenler Erokspor | Esenler Erokspor or Over 2.5 - Yes @1.14 | Away side or goals (81) | 0.99+2.05 | 78%/80% | HYCFOTWX | KIV | OK: 3.03 goals expected, selection needs goals | 0-2 (2 src) **WIN** |
| 13:00 | Ligue 2 | CO Medenine v ES Bouchamma | BTTS - Yes @1.73 | Model lean: both teams to score (26) | 1.56+1.48 | 52%/52% | FOTWX | YCKIV | OK: each side expected 1.56 / 1.48 goals | 0-0 (2 src) **LOSS** |
| 13:00 | Ligue 2 | CS Korba v AS Ariana | CS Korba or Draw (1X) @1.22 | Model lean: result (6) | 1.26+1.06 | 77%/75% | HYFOTWX | CKIV | OK: goal difference +0.20 backs CS Korba (win/draw/lose 41%/28%/31%) | 2-2 (2 src) **WIN** |
| 13:00 | Ligue 1 | Club S Hammam-Lif v Olympique de Beja | Olympique de Beja +0.5 @1.61 | Handicap on the away side the data backs (79) | 0.91+1.00 | 56%/57% | HYFOTWX | CKIV | FLAG: thin edge: gd -0.09 and the price favours home; pivot to a side market on a near-level fixture (gd -0.09): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Olympique de Beja handicap, goal difference -0.09 | 2-1 (2 src) **LOSS** |
| 13:00 | Derde Divisie | EVV Echt v Blauw Geel 38 | Blauw Geel 38 Draw No Bet @1.31 | Away favourite, draw covered (85) | 1.20+1.82 | 64%/69% | YFOTX | CKI | OK: goal difference -0.62 backs Blauw Geel 38 (win/draw/lose 25%/23%/52%) | 0-1 (2 src) **WIN** |
| 13:00 | Super Lig | Eyupspor v Istanbul BB | Istanbul BB Draw No Bet @1.15 | Away favourite, draw covered (88) | 1.00+1.62 | 75%/83% | HYOTWX | CKFIV | OK: goal difference -0.62 backs Istanbul BB (win/draw/lose 23%/25%/52%) | 1-5 (SR) **WIN** |
| 13:00 | Super League | FC Luzern v Lugano | Over 2.5 Goals @1.48 | High-scoring game (80) | 1.73+1.85 | 65%/64% | HYEDFORTWX | CKIV | OK: 3.58 goals expected, selection needs goals | 2-2 (2 src) **WIN** |
| 13:00 | Primera Divisio | FC Penya d`Andorra v Atletic Club d'Escaldes | Atletic Club d'Escaldes Draw No Bet @1.27 | Away favourite, draw covered (3) | 1.12+1.34 | 67%/72% | HYFOTWX | CKIV | OK: goal difference -0.22 backs Atletic Club d'Escaldes (win/draw/lose 31%/27%/42%) | 1-0 (2 src) **LOSS** |
| 13:00 | LaLiga 2 | Granada v AD Ceuta | AD Ceuta +1 @1.7 | Away side stays close (20) | 1.89+0.97 | 57%/55% | HYEDFORTWX | CKIV | OK: Granada favoured by 0.92 goals; the other side only needs the handicap | 3-1 (2 src) **LOSS** |
| 13:00 | 1. Division | Hobro IK v FC Fredericia | FC Fredericia Draw No Bet @1.11 | Away favourite, draw covered (37) | 1.14+1.48 | 80%/84% | HYFOTWX | CKIV | OK: goal difference -0.34 backs FC Fredericia (win/draw/lose 29%/26%/45%) | 0-5 (2 src) **WIN** |
| 13:00 | Ligue 1 | JS Omrane v US Monastir | JS Omrane +0.5 @1.56 | Handicap on the home side the data backs (10) | 0.88+0.84 | 62%/59% | HYFOTX | CKI | FLAG: thin edge: gd +0.04 and the price favours away; pivot to a side market on a near-level fixture (gd +0.04): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to JS Omrane handicap, goal difference +0.04 | 0-2 (2 src) **LOSS** |
| 13:00 | Mocambola | Liga Desportiva De Sofala v Ferroviario Da Beira | Ferroviario Da Beira Draw No Bet @1.83 | Away favourite, draw covered (25) | 0.73+0.98 | 51%/49% | HYFOTX | CKI | FLAG: thin edge: gd -0.25 and the price favours home / goal difference -0.25 backs Ferroviario Da Beira (win/draw/lose 26%/33%/40%) | 0-2 (2 src) **WIN** |
| 13:00 | Superliga | Lyngby BK v Viborg FF | Viborg FF Draw No Bet @1.47 | Away favourite, draw covered (43) | 1.09+1.46 | 61%/64% | HYEDFORTWX | CKIV | OK: goal difference -0.37 backs Viborg FF (win/draw/lose 29%/25%/46%) | 2-4 (2 src) **WIN** |
| 13:00 | Super League | Malawi Armed Forces College FC v Silver Strikers | BTTS - No @1.5 | One side may not score (94) | 0.67+1.06 | 60%/60% | HYFOTX | CKI | FLAG: BTTS No survived the AH pivot / each side expected 0.67 / 1.06 goals | 2-2 (SR) **LOSS** |
| 13:00 | CAF Confederations Cup | Maniema Union v Singida Black Stars FC | Maniema Union Draw No Bet @1.23 | Home favourite, draw covered (83) | 1.73+1.07 | 73%/76% | YFOTX | CKI | OK: goal difference +0.66 backs Maniema Union (win/draw/lose 53%/24%/23%) | 2-0 (2 src) **WIN** |
| 13:00 | Premier League | Marines FC Gisenyi v Etoile de Lest | Marines FC Gisenyi to win @1.57 | Home win without conceding (6) | 1.68+0.71 | 57%/59% | HYFOTWX | CKIV | OK: goal difference +0.97 backs Marines FC Gisenyi (win/draw/lose 61%/24%/16%) | 1-1 (2 src) **LOSS** |
| 13:00 | Super League | Masters FC v Ekhaya FC | Masters FC Draw No Bet @1.55 | Home favourite, draw covered (37) | 1.15+0.82 | 61%/59% | HYFOTX | CKI | OK: goal difference +0.33 backs Masters FC (win/draw/lose 43%/31%/26%) | 1-2 (2 src) **LOSS** |
| 13:00 | Super League | Mighty Wanderers FC v Chitipa United | Mighty Wanderers FC to win @1.35 | Home win without conceding (56) | 1.46+0.47 | 68%/70% | HYFOTX | CKI | OK: goal difference +0.99 backs Mighty Wanderers FC (win/draw/lose 62%/26%/12%) | 0-0 (2 src) **LOSS** |
| 13:00 | Premier League | Mukura VS v Gorilla FC | Mukura VS Draw No Bet @1.44 | Home favourite, draw covered (91) | 1.28+0.70 | 61%/62% | HYFOTWX | CKIV | OK: goal difference +0.58 backs Mukura VS (win/draw/lose 51%/29%/20%) | 0-0 (2 src) **PUSH** |
| 13:00 | Super League 2 | Panionios Athens v Nestos Chrysoupoli FC | Nestos Chrysoupoli FC +1.5 @1.65 | Away side stays close (76) | 1.39+0.85 | 59%/55% | YFOTWX | CKIV | OK: Panionios Athens favoured by 0.54 goals; the other side only needs the handicap | 2-1 (SR) **WIN** |
| 13:00 | Super Liga | Petrocub Hincesti v FC Politehnica Chisinau | Both Halves Under 1.5 - No @1.36 | A half with 2+ goals (79) | 2.19+1.21 | 70%/67% | HYFOTWX | CKIV | OK: 3.40 goals expected, so one half should have 2+ | 2-0 (2 src) **LOSS** |
| 13:00 | Challenge League | Pieta Hotspurs FC v Gudja United | Gudja United +1.5 @1.61 | Away side stays close (13) | 1.91+0.95 | 62%/57% | HYFOTWX | CKIV | OK: Pieta Hotspurs FC favoured by 0.96 goals; the other side only needs the handicap | 3-1 (2 src) **LOSS** |
| 13:00 | Super League | Power Dynamos v Konkola Blades | Konkola Blades +0.5 @2.05 | Handicap on the away side the data backs (45) | 1.01+1.04 | 48%/45% | HYCFOTWX | KIV | FLAG: thin edge: gd -0.03 and the price favours home; pivot to a side market on a near-level fixture (gd -0.03): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Konkola Blades handicap, goal difference -0.03 | 1-0 (2 src) **LOSS** |
| 13:00 | Premier League | Qarabag v Sumgayit FK | Both Halves Under 1.5 - No @1.28 | A half with 2+ goals (55) | 1.49+1.51 | 73%/72% | HYFOTWX | CKIV | OK: 3.00 goals expected, so one half should have 2+ | 4-2 (SR) **WIN** |
| 13:00 | Derde Divisie | RBC Roosendaal v VV Una | Both Halves Under 1.5 - No @1.17 | A half with 2+ goals (83) | 1.84+1.69 | 79%/79% | HOTX | YCKFI | OK: 3.52 goals expected, so one half should have 2+ | 2-0 (2 src) **LOSS** |
| 13:00 | Superliga | Randers FC v AC Horsens | AC Horsens Draw No Bet @2.15 | Away favourite, draw covered (41) | 1.30+1.68 | 45%/44% | HYEDFORTWX | CKIV | FLAG: Elo (1452 v 1427, +60 home) backs home, selection backs away / goal difference -0.38 backs AC Horsens (win/draw/lose 30%/23%/47%) | 1-0 (2 src) **LOSS** |
| 13:00 | Super League | Red Arrows v Mutondo Stars | Mutondo Stars +1.5 @1.73 | Away side stays close (94) | 1.59+1.07 | 57%/53% | HYCFOTWX | KIV | OK: Red Arrows favoured by 0.52 goals; the other side only needs the handicap | 1-0 (2 src) **WIN** |
| 13:00 | Coupe de France | Saint-Die Kellermann v Sochaux-Montbeliard | Saint-Die Kellermann or Over 2.5 - Yes @1.5 | Home side or goals (69) | 1.92+1.00 | 64%/62% | OX | CKFI | OK: 2.93 goals expected, selection needs goals | 0-0 (SR) **LOSS** |
| 13:00 | IFL | Shillong Lajong FC v Rajasthan United | Both Halves Under 1.5 - No @1.4 | A half with 2+ goals (64) | 1.53+1.57 | 68%/65% | HYFOTWX | CKIV | OK: 3.10 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 13:00 | CAF Champions League | Simba SC v Orlando Pirates FC | Both Halves Under 1.5 - No @2.05 | A half with 2+ goals (65) | 1.73+1.38 | 47%/45% | HFOTWX | YCKIV | OK: 3.11 goals expected, so one half should have 2+ | 2-2 (2 src) **WIN** |
| 13:00 | Challenge League | Sirens FC v Victoria Hotspurs FC | Both Halves Under 1.5 - No @1.32 | A half with 2+ goals (77) | 1.78+1.57 | 71%/69% | YFOTWX | CKIV | OK: 3.35 goals expected, so one half should have 2+ | 1-3 (2 src) **WIN** |
| 13:00 | Super League | Star City FC v Kuala Lumpur City FC | Both Halves Under 1.5 - No @1.4 | A half with 2+ goals (91) | 2.16+1.51 | 66%/66% | HYFOTX | CKI | OK: 3.67 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 13:00 | Derde Divisie | USV Hercules v Hzvv Hoogeveen | Both Halves Under 1.5 - No @1.17 | A half with 2+ goals (93) | 1.72+2.00 | 78%/78% | HFOTX | YCKI | OK: 3.72 goals expected, so one half should have 2+ | 0-3 (2 src) **WIN** |
| 13:00 | LaLiga | Valencia v Osasuna | Valencia +0.5 @1.32 | Handicap on the home side the data backs (63) | 1.50+1.31 | 71%/72% | HYEDFORTWX | CKIV | FLAG: pivot to a side market on a near-level fixture (gd +0.19): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Valencia handicap, goal difference +0.19 | 1-1 (2 src) **WIN** |
| 13:00 | Wiener Stadtliga | Vienna Amateure v TWL Elektra | TWL Elektra Draw No Bet @1.8 | Away favourite, draw covered (92) | 1.41+2.16 | 48%/50% | YFOTX | CKI | OK: goal difference -0.75 backs TWL Elektra (win/draw/lose 25%/21%/55%) | not finished / unresolved |
| 13:00 | Super League | Zesco United v Kabwe Warriors | Zesco United Draw No Bet @1.24 | Home favourite, draw covered (81) | 1.13+0.63 | 72%/73% | HYCFOTWX | KIV | OK: goal difference +0.50 backs Zesco United (win/draw/lose 48%/32%/20%) | 1-0 (2 src) **WIN** |
| 13:15 | NB I | Ferencvarosi Budapest v Zalaegerszeg TE | Ferencvarosi Budapest Draw No Bet @1.12 | Home favourite, draw covered (84) | 1.67+1.03 | 81%/83% | HYFOTWX | CKIV | OK: goal difference +0.64 backs Ferencvarosi Budapest (win/draw/lose 52%/24%/23%) | 1-0 (2 src) **WIN** |
| 13:30 | Serie D, Group A | AC Bra v Valenzana Mado | Over 2.5 Goals @1.86 | High-scoring game (44) | 1.53+1.60 | 50%/49% | FOTVWX | YCKI | OK: 3.12 goals expected, selection needs goals | 0-3 (BE) **WIN** |
| 13:30 | Serie D, Group B | AC Chievo Verona v Asd Calcio Brusaporto | AC Chievo Verona to win @1.25 | Model lean: result (29) | 1.82+0.92 | 70%/76% | HYFOTWX | CKIV | OK: goal difference +0.90 backs AC Chievo Verona (win/draw/lose 59%/23%/19%) | 3-1 (2 src) **WIN** |
| 13:30 | Serie D, Group C | AC Este v Legnago Salus | Under 2.5 Goals @1.55 | Low-scoring game (82) | 0.69+1.09 | 59%/59% | HFOTWX | YCKIV | FLAG: Under selection survived the AH pivot / only 1.79 goals expected, selection is the Under | 0-0 (BE) **WIN** |
| 13:30 | Serie D, Group F | AC Foligno 1928 v Teramo Calcio | Over 2.5 Goals @1.94 | High-scoring game (46) | 1.83+1.32 | 49%/47% | HYFOTWX | CKIV | OK: 3.15 goals expected, selection needs goals | 0-1 (BE) **LOSS** |
| 13:30 | Serie D, Group B | AC Leon v US Fiorenzuola | Over 2.5 Goals @1.88 | High-scoring game (22) | 1.45+1.56 | 50%/49% | YFOTVX | CKI | OK: 3.01 goals expected, selection needs goals | 2-3 (BE) **WIN** |
| 13:30 | Serie D, Group A | AC Saluzzo Calcio v Asd Millesimo | Under 2.5 Goals @1.66 | Low-scoring game (76) | 0.98+0.85 | 55%/55% | YFOTVWX | CKI | FLAG: Under selection survived the AH pivot / only 1.84 goals expected, selection is the Under | 0-1 (BE) **WIN** |
| 13:30 | Serie D, Group C | AC Virtus Bolzano v US Triestina Calcio 1918 | US Triestina Calcio 1918 to win @1.8 | Model lean: result (10) | 1.15+1.50 | 47%/52% | YFOTWX | CKIV | OK: goal difference -0.35 backs US Triestina Calcio 1918 (win/draw/lose 29%/26%/45%) | 2-1 (BE) **LOSS** |
| 13:30 | Serie C, Group A | AS Cittadella v Pro Vercelli 1892 | Pro Vercelli 1892 +1.5 @1.67 | Away side stays close (72) | 1.47+0.93 | 57%/54% | HYFORTWX | CKIV | OK: AS Cittadella favoured by 0.54 goals; the other side only needs the handicap | 0-0 (2 src) **WIN** |
| 13:30 | Serie D, Group I | ASD Castrumfavara v AS Sambiase | Over 2.5 Goals @1.9 | High-scoring game (2) | 1.22+1.71 | 48%/48% | HFOTX | YCKI | OK: 2.92 goals expected, selection needs goals | 1-2 (BE) **WIN** |
| 13:30 | Serie D, Group E | ASD Flaminia Civita Castellana v Siena 1904 | Over 2.5 Goals @1.83 | High-scoring game (60) | 1.34+1.95 | 54%/50% | HYFOTWX | CKIV | OK: 3.28 goals expected, selection needs goals | 0-0 (BE) **LOSS** |
| 13:30 | Serie D, Group H | ASD Gladiator 1924 v SSD Ischia Calcio | ASD Gladiator 1924 to win @1.71 | Model lean: result (18) | 1.76+1.10 | 55%/54% | HYFOTWX | CKIV | OK: goal difference +0.66 backs ASD Gladiator 1924 (win/draw/lose 53%/23%/24%) | 1-0 (BE) **WIN** |
| 13:30 | Serie D, Group H | ASD Real Normanna v FC Francavilla 1931 | Under 2.5 Goals @1.83 | Low-scoring game (71) | 1.31+0.55 | 53%/50% | HYCFOTWX | KIV | FLAG: Under selection survived the AH pivot / only 1.86 goals expected, selection is the Under | 2-0 (BE) **WIN** |
| 13:30 | Serie D, Group E | ASD San Donato Tavarnelle v Ternana Calcio | Under 2.5 Goals @1.65 | Low-scoring game (13) | 0.66+1.49 | 56%/55% | YFOTVWX | CKI | FLAG: Under selection survived the AH pivot / only 2.15 goals expected, selection is the Under | 0-1 (BE) **WIN** |
| 13:30 | Serie D, Group D | ASD Sant'Angelo v Asd Solbiatese Calcio 1911 | Under 2.5 Goals @1.67 | Low-scoring game (34) | 0.93+1.13 | 55%/55% | YFOTVWX | CKI | FLAG: Under selection survived the AH pivot / only 2.06 goals expected, selection is the Under | 1-0 (BE) **WIN** |
| 13:30 | Serie D, Group E | ASD Terranuova Traiana v Rondinella Marzocco Ssd | ASD Terranuova Traiana to win @1.99 | Model lean: result (16) | 1.39+0.90 | 47%/47% | FOTWX | YCKIV | OK: goal difference +0.49 backs ASD Terranuova Traiana (win/draw/lose 48%/27%/24%) | 1-0 (BE) **WIN** |
| 13:30 | Serie D, Group D | ASD Varesina Calcio v AC Crema 1908 | Under 2.5 Goals @1.86 | Model lean: goals (24) | 1.19+1.07 | 53%/49% | HYFOTWX | CKIV | FLAG: Under selection survived the AH pivot / 2.27 goals expected, selection needs goals | 1-1 (2 src) **WIN** |
| 13:30 | Serie D, Group F | Angelana 1930 v SC Trestina | Under 2.5 Goals @1.6 | Low-scoring game (97) | 0.80+0.77 | 59%/57% | YCFOTVX | KI | FLAG: Under selection survived the AH pivot / only 1.58 goals expected, selection is the Under | 1-0 (BE) **WIN** |
| 13:30 | Serie D, Group E | Asd Sasso Marconi 1924 v Asd Grassina | Asd Sasso Marconi 1924 to win @2.0 | Model lean: result (17) | 1.50+0.91 | 48%/46% | YFOTWX | CKIV | OK: goal difference +0.59 backs Asd Sasso Marconi 1924 (win/draw/lose 51%/26%/23%) | 1-1 (BE) **LOSS** |
| 13:30 | Serie D, Group G | Budoni Calcio v Unipomezia 1938 | Over 2.5 Goals @1.59 | High-scoring game (62) | 1.60+1.70 | 56%/57% | FOTVX | YCKI | OK: 3.31 goals expected, selection needs goals | 1-0 (BE) **LOSS** |
| 13:30 | Serie D, Group B | Calcio Pavonese v Villa Dalme Valle Brembana | Over 2.5 Goals @2.05 | Model lean: goals (26) | 1.56+1.29 | 45%/45% | YFOTX | CKI | OK: 2.85 goals expected, selection needs goals | 2-2 (BE) **WIN** |
| 13:30 | Serie D, Group C | Calcio Schio v A.C. Mestre | A.C. Mestre to win @1.86 | Model lean: result (10) | 1.05+1.40 | 46%/50% | HYFOTX | CKI | OK: goal difference -0.35 backs A.C. Mestre (win/draw/lose 28%/27%/45%) | 1-1 (BE) **LOSS** |
| 13:30 | Serie D, Group A | Chisola Calcio v ASD Imperia 1923 | Over 2.5 Goals @1.94 | High-scoring game (14) | 1.62+1.36 | 49%/47% | HYFOTWX | CKIV | OK: 2.98 goals expected, selection needs goals | 1-0 (2 src) **LOSS** |
| 13:30 | Serie D, Group G | Citta Di Anagni v Atletico Lodigiani | Over 2.5 Goals @1.77 | High-scoring game (24) | 1.79+1.24 | 52%/52% | YFOTVX | CKI | OK: 3.03 goals expected, selection needs goals | 1-1 (BE) **LOSS** |
| 13:30 | Serie D, Group B | Club Milano SSD v Piacenza Calcio 1919 | Piacenza Calcio 1919 to win @1.43 | Away win without conceding (7) | 0.77+1.88 | 62%/66% | HYFOTX | CKI | OK: goal difference -1.11 backs Piacenza Calcio 1919 (win/draw/lose 15%/22%/64%) | 1-2 (2 src) **WIN** |
| 13:30 | Serie D, Group D | Correggese Calcio 1948 v Oltrepo FBC | Over 2.5 Goals @1.89 | High-scoring game (66) | 2.24+1.14 | 51%/49% | YFOTVWX | CKI | OK: 3.39 goals expected, selection needs goals | 2-1 (BE) **WIN** |
| 13:30 | Serie D, Group H | FBC Gravina v AS Melfi 1929 | Over 2.5 Goals @1.81 | High-scoring game (82) | 1.88+1.77 | 52%/51% | YFOTVX | CKI | OK: 3.65 goals expected, selection needs goals | 1-1 (BE) **LOSS** |
| 13:30 | Serie D, Group C | FC Calvi Noale v ACD Campodarsego Calcio | Over 2.5 Goals @1.9 | Model lean: goals (25) | 1.38+1.47 | 48%/48% | HFOTWX | CIV | OK: 2.84 goals expected, selection needs goals | 1-2 (BE) **WIN** |
| 13:30 | Eredivisie | Feyenoord v Ajax | Over 3 Goals @1.59 | High-scoring game (86) | 1.69+2.05 | 61%/61% | HYEDFORTWX | CKIV | OK: 3.73 goals expected, selection needs goals | 1-1 (2 src) **LOSS** |
| 13:30 | Eredivisie | Fortuna Sittard v SC Heerenveen | Fortuna Sittard +1 @1.52 | Home side stays close (97) | 1.48+1.99 | 64%/63% | HYEDFORTWX | CKIV | OK: SC Heerenveen favoured by 0.51 goals; the other side only needs the handicap | 1-2 (2 src) **PUSH** |
| 13:30 | Eliteserien | Fredrikstad FK v Aalesunds FK | Over 3 Goals @1.71 | High-scoring game (88) | 1.92+1.85 | 55%/56% | HYEDFORTWX | CKIV | OK: 3.77 goals expected, selection needs goals | 4-3 (2 src) **WIN** |
| 13:30 | Serie D, Group E | Gsd Ghivizzano Borgoamozzano v ASD Seravezza Pozzi Calcio | Under 2.5 Goals @1.84 | Low-scoring game (18) | 0.94+1.21 | 52%/50% | HYFOTWX | CKIV | FLAG: Under selection survived the AH pivot / only 2.15 goals expected, selection is the Under | not finished / unresolved |
| 13:30 | Serie D, Group A | HSL Derthona v Borgosesia Calcio | Over 2.5 Goals @1.95 | Model lean: goals (25) | 1.37+1.47 | 48%/47% | HFOTWX | YCKIV | OK: 2.84 goals expected, selection needs goals | 1-0 (BE) **LOSS** |
| 13:30 | Serie D, Group F | K-Sport Montecchio Gallo v Termoli | Under 2.5 Goals @1.61 | Low-scoring game (55) | 1.19+0.76 | 58%/57% | FOTVX | YCKI | FLAG: Under selection survived the AH pivot / only 1.95 goals expected, selection is the Under | 2-2 (BE) **LOSS** |
| 13:30 | 1. Liga | LKS Lodz v KS Lechia Gdansk | LKS Lodz Draw No Bet @1.54 | Home favourite, draw covered (45) | 1.31+0.95 | 60%/60% | HYFOTWX | CKIV | OK: goal difference +0.36 backs LKS Lodz (win/draw/lose 45%/28%/27%) | 2-1 (2 src) **WIN** |
| 13:30 | Serie D, Group C | Luparense FC v Obermais | Luparense FC to win @1.57 | Model lean: result (19) | 1.44+0.83 | 57%/60% | HYFOTWX | CKIV | OK: goal difference +0.61 backs Luparense FC (win/draw/lose 52%/27%/22%) | 2-0 (BE) **WIN** |
| 13:30 | Serie D, Group F | L’Aquila Calcio 1927 v Giulianova Calcio | L’Aquila Calcio 1927 to win @1.63 | Model lean: result (9) | 1.46+1.14 | 56%/57% | HYFOTWX | CKIV | OK: goal difference +0.32 backs L’Aquila Calcio 1927 (win/draw/lose 45%/26%/29%) | not finished / unresolved |
| 13:30 | Premiership | Marumo Gallants FC v Richards Bay FC | Richards Bay FC +1.5 @1.22 | Away side stays close (80) | 1.68+1.15 | 77%/77% | HYFOTWX | CKIV | OK: Marumo Gallants FC favoured by 0.53 goals; the other side only needs the handicap | 0-1 (2 src) **WIN** |
| 13:30 | Serie D, Group E | Mezzolara Calcio v Lucchese Calcio | Over 2.5 Goals @1.8 | High-scoring game (36) | 1.36+1.70 | 53%/51% | HYFOTWX | CKIV | OK: 3.06 goals expected, selection needs goals | 3-0 (2 src) **WIN** |
| 13:30 | Serie D, Group F | Notaresco Calcio v Forsempronese 1949 SD ARL | Under 2.5 Goals @1.73 | Low-scoring game (45) | 1.02+0.96 | 52%/53% | HFOTWX | YCKIV | FLAG: Under selection survived the AH pivot / only 1.98 goals expected, selection is the Under | 1-0 (SR) **WIN** |
| 13:30 | Serie D, Group G | Paganese Calcio v Asd Aranova | Over 2.5 Goals @1.8 | High-scoring game (18) | 1.80+1.19 | 56%/51% | YFOTVWX | CKI | OK: 2.99 goals expected, selection needs goals | 1-0 (BE) **LOSS** |
| 13:30 | Serie D, Group D | Pavia Calcio 1911 v Varese FC | Over 2.5 Goals @2.05 | High-scoring game (16) | 1.70+1.28 | 46%/45% | YFOTVWX | CKI | OK: 2.99 goals expected, selection needs goals | 0-0 (BE) **LOSS** |
| 13:30 | Serie C, Group B | Perugia Calcio Spa v US Livorno 1915 | US Livorno 1915 +0.5 @1.8 | Handicap on the away side the data backs (21) | 1.19+1.25 | 55%/52% | HYFORTWX | CKIV | FLAG: thin edge: gd -0.06 and the price favours home; pivot to a side market on a near-level fixture (gd -0.06): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to US Livorno 1915 handicap, goal difference -0.06 | 1-0 (2 src) **LOSS** |
| 13:30 | Serie D, Group D | Pistoiese FC v Lentigione Calcio | Pistoiese FC to win @1.94 | Model lean: result (12) | 1.53+1.09 | 50%/48% | HYFOTWX | CKIV | OK: goal difference +0.44 backs Pistoiese FC (win/draw/lose 48%/26%/27%) | 1-1 (2 src) **LOSS** |
| 13:30 | Serie D, Group F | Polisportiva Pietralunghese v US Ancona 1905 | US Ancona 1905 to win @1.66 | Model lean: result (18) | 0.80+1.40 | 56%/56% | YFOTX | HCKI | OK: goal difference -0.60 backs US Ancona 1905 (win/draw/lose 21%/27%/51%) | not finished / unresolved |
| 13:30 | Serie C, Group C | Potenza Calcio v Audace Cerignola | Potenza Calcio or Over 2.5 - Yes @1.23 | Home side or goals (91) | 2.32+1.17 | 76%/75% | HYFORTWX | CKIV | OK: 3.49 goals expected, selection needs goals | 3-2 (2 src) **WIN** |
| 13:30 | Serie D, Group D | Pro Patria Busto Arsizio v Tropical Coriano | Pro Patria Busto Arsizio to win @1.38 | Model lean: result (14) | 1.43+0.95 | 65%/68% | YFOTWX | CKIV | OK: goal difference +0.48 backs Pro Patria Busto Arsizio (win/draw/lose 48%/27%/25%) | 1-1 (BE) **LOSS** |
| 13:30 | Serie D, Group I | Ragusa Calcio v Enna Calcio SCSD | Ragusa Calcio to win @1.94 | Model lean: result (8) | 1.37+1.10 | 49%/48% | HYFOTWX | CKIV | OK: goal difference +0.27 backs Ragusa Calcio (win/draw/lose 43%/27%/30%) | 3-1 (BE) **WIN** |
| 13:30 | Serie C, Group B | Ravenna FC 1913 v SEF Torres Sassari | Ravenna FC 1913 Draw No Bet @1.14 | Home favourite, draw covered (47) | 1.47+1.06 | 81%/81% | HYFORTWX | CKIV | OK: goal difference +0.41 backs Ravenna FC 1913 (win/draw/lose 47%/26%/27%) | 3-1 (2 src) **WIN** |
| 13:30 | Serie D, Group H | Real Forio 2014 v ASC Ebolitana 1925 | Real Forio 2014 to win @2.25 | Model lean: result (12) | 1.44+1.00 | 43%/41% | YFOTX | CKI | OK: goal difference +0.44 backs Real Forio 2014 (win/draw/lose 47%/27%/26%) | 2-0 (BE) **WIN** |
| 13:30 | Serie D, Group I | Reggina 1914 v Siracusa Calcio | Over 2.5 Goals @1.79 | High-scoring game (24) | 1.83+1.18 | 54%/51% | HFOTWX | YCIV | OK: 3.02 goals expected, selection needs goals | 0-0 (BE) **LOSS** |
| 13:30 | Serie D, Group B | Rovato Vertovese v Nibbiano And Valtidone | Over 2.5 Goals @1.95 | Model lean: goals (13) | 1.25+1.41 | 49%/47% | YFOTX | CKI | OK: 2.66 goals expected, selection needs goals | 0-0 (2 src) **LOSS** |
| 13:30 | Serie C, Group C | S.S.D. Casarano Calcio v Catania FC | Catania FC +0.5 @1.27 | Handicap on the away side the data backs (21) | 1.04+1.25 | 71%/74% | HYFORTWX | CKIV | FLAG: pivot to a side market on a near-level fixture (gd -0.21): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Catania FC handicap, goal difference -0.21 | 1-1 (2 src) **WIN** |
| 13:30 | Serie D, Group B | S.S.D. Virtus Ciseranobergamo v Caldiero Terme | Caldiero Terme to win @1.65 | Model lean: result (14) | 1.04+1.51 | 53%/57% | HYFOTWX | CKIV | OK: goal difference -0.47 backs Caldiero Terme (win/draw/lose 26%/26%/48%) | 0-0 (SR) **LOSS** |
| 13:30 | Serie D, Group H | SS Manfredonia Calcio v ASD Martina Calcio 1947 | Over 2.5 Goals @1.94 | Model lean: goals (19) | 1.42+1.32 | 49%/47% | HYFOTWX | CKIV | OK: 2.74 goals expected, selection needs goals | 0-2 (BE) **LOSS** |
| 13:30 | Serie D, Group I | SSD Nissa FC v Ssd Athletic Club Palermo | SSD Nissa FC to win @1.85 | Model lean: result (15) | 1.59+1.08 | 52%/50% | HYFOTX | CKI | OK: goal difference +0.51 backs SSD Nissa FC (win/draw/lose 49%/25%/26%) | 5-2 (BE) **WIN** |
| 13:30 | Bundesliga | SV Ried v TSV Hartberg | Over 2.5 Goals @1.59 | High-scoring game (78) | 1.61+1.96 | 60%/60% | HYEDFORTWX | CKIV | OK: 3.57 goals expected, selection needs goals | 0-0 (2 src) **LOSS** |
| 13:30 | Serie D, Group F | Santegidiese Calcio v Lanciano FC | Lanciano FC to win @2.35 | Model lean: result (2) | 1.21+1.39 | 39%/39% | HYFOTX | CKI | OK: goal difference -0.18 backs Lanciano FC (win/draw/lose 33%/26%/41%) | 0-1 (BE) **WIN** |
| 13:30 | Serie D, Group E | Scandicci v Tau Calcio Altopascio | Scandicci to win @2.15 | Model lean: result (26) | 1.65+0.91 | 45%/43% | HYFOTWX | CKIV | OK: goal difference +0.74 backs Scandicci (win/draw/lose 55%/24%/21%) | 1-1 (2 src) **LOSS** |
| 13:30 | Serie D, Group C | Ssd Calcio San Dona v ASD Cjarlins Muzane | ASD Cjarlins Muzane to win @2.05 | Model lean: result (22) | 0.82+1.47 | 45%/45% | HYFOTX | CKI | OK: goal difference -0.65 backs ASD Cjarlins Muzane (win/draw/lose 21%/26%/53%) | not finished / unresolved |
| 13:30 | Eliteserien | Stabaek IF v Odds BK | Stabaek IF Draw No Bet @1.43 | Home favourite, draw covered (62) | 1.82+1.33 | 64%/65% | HYFOWX | CKIV | OK: goal difference +0.49 backs Stabaek IF (win/draw/lose 49%/23%/28%) | 2-1 (SR) **WIN** |
| 13:30 | Bundesliga | Sturm Graz v WSG Tirol | Both Halves Under 1.5 - No @1.32 | A half with 2+ goals (76) | 1.87+1.44 | 72%/71% | HYEDFORTWX | CKIV | OK: 3.32 goals expected, so one half should have 2+ | 1-2 (2 src) **WIN** |
| 13:30 | Serie D, Group I | Trapani Calcio v Gela | Under 2.5 Goals @1.59 | Model lean: goals (19) | 1.08+1.26 | 56%/57% | HYFOTWX | CKIV | FLAG: Under selection survived the AH pivot / 2.34 goals expected, selection needs goals | 2-0 (BE) **WIN** |
| 13:30 | Serie D, Group E | US Follonica Gavorrano v SCD Progresso | US Follonica Gavorrano to win @1.32 | Home side dominant (26) | 1.91+0.85 | 69%/71% | YFOTVWX | CKI | OK: goal difference +1.06 backs US Follonica Gavorrano (win/draw/lose 62%/22%/16%) | 4-0 (BE) **WIN** |
| 13:30 | Serie D, Group F | US Recanatese v Atletico Ascoli | Atletico Ascoli to win @1.97 | Model lean: result (8) | 1.10+1.40 | 43%/47% | HYFOTWX | CKIV | OK: goal difference -0.30 backs Atletico Ascoli (win/draw/lose 29%/27%/44%) | 0-4 (BE) **WIN** |
| 13:30 | Serie D, Group G | US Venafro v Asd Anzio Calcio 1924 | Under 2.5 Goals @1.66 | Low-scoring game (29) | 1.27+0.82 | 56%/55% | FOTVX | YCKI | FLAG: Under selection survived the AH pivot / only 2.09 goals expected, selection is the Under | 3-2 (BE) **LOSS** |
| 13:30 | Serie D, Group I | US Vibonese Calcio v Licata 1931 | US Vibonese Calcio to win @1.38 | Home win without conceding (44) | 2.23+0.78 | 67%/68% | HFOTWX | YCKIV | OK: goal difference +1.45 backs US Vibonese Calcio (win/draw/lose 70%/18%/12%) | 1-0 (2 src) **WIN** |
| 13:30 | Serie D, Group D | USD Casatese Merate v US Citta Di Pontedera | Over 2.5 Goals @1.69 | High-scoring game (20) | 1.80+1.19 | 57%/54% | YFOTVWX | CKI | OK: 2.99 goals expected, selection needs goals | 3-3 (BE) **WIN** |
| 13:30 | Serie D, Group D | USD Castellanzese 1921 v Pro Sesto | USD Castellanzese 1921 to win @2.55 | Model lean: result (11) | 1.47+1.11 | 38%/36% | HYFOTWX | CKIV | OK: goal difference +0.36 backs USD Castellanzese 1921 (win/draw/lose 46%/26%/28%) | 2-2 (BE) **LOSS** |
| 13:30 | Serie D, Group C | Union Clodiense Chioggia SSD v Fcd Conegliano 1907 | Under 2.5 Goals @1.75 | Model lean: goals (4) | 1.24+1.25 | 53%/52% | HFOTWX | YCKIV | FLAG: Under selection survived the AH pivot / 2.50 goals expected, selection needs goals | 2-3 (BE) **LOSS** |
| 13:30 | Serie D, Group I | Vigor Lamezia v ASD Polisportiva Modica Calcio | Over 2.5 Goals @1.95 | High-scoring game (4) | 1.51+1.42 | 51%/47% | YFOTVWX | CKI | OK: 2.93 goals expected, selection needs goals | 0-0 (BE) **LOSS** |
| 13:30 | Serie D, Group B | Virtus Verona v Pro Palazzolo | Over 2.5 Goals @2.05 | Model lean: goals (16) | 1.43+1.28 | 46%/45% | YFOTWX | CKIV | OK: 2.71 goals expected, selection needs goals | 1-1 (BE) **LOSS** |
| 13:45 | Ekstraklasa | KKS Lech Poznan v Pogon Szczecin | KKS Lech Poznan or Over 2.5 - Yes @1.18 | Home side or goals (79) | 1.96+1.14 | 76%/78% | HYEDFORTWX | CKIV | OK: 3.09 goals expected, selection needs goals | 0-3 (2 src) **WIN** |
| 13:55 | Sultan Cup | Ibri v Al Shabab | Al Shabab Draw No Bet @1.27 | Away favourite, draw covered (97) | 0.97+1.70 | 70%/72% | HYFOX | CKI | OK: goal difference -0.73 backs Al Shabab (win/draw/lose 21%/24%/55%) | 1-2 (2 src) **WIN** |
| 14:00 | Campionato Sammarinese | AC Libertas v FC Domagnano | FC Domagnano Draw No Bet @1.54 | Away favourite, draw covered (42) | 1.11+1.46 | 60%/58% | HYOTWX | CKFIV | OK: goal difference -0.35 backs FC Domagnano (win/draw/lose 29%/26%/45%) | 1-2 (2 src) **WIN** |
| 14:00 | Ligue 1 | AJ Auxerre v Marseille | Marseille Draw No Bet @1.48 | Away favourite, draw covered (45) | 1.19+1.56 | 62%/64% | HYEDFIORTWX | CKV | OK: goal difference -0.37 backs Marseille (win/draw/lose 29%/25%/46%) | 0-2 (2 src) **WIN** |
| 14:00 | Stars League | AL Julan v Erbil SC | Both Halves Under 1.5 - No @1.56 | A half with 2+ goals (20) | 1.43+1.25 | 60%/59% | YFOTX | CKI | OK: 2.68 goals expected, so one half should have 2+ | 1-1 (SR) **LOSS** |
| 14:00 | Stars League | AL Karkh v Al Zawraa | Both Halves Under 1.5 - No @1.57 | A half with 2+ goals (23) | 1.43+1.27 | 59%/58% | HYFOTX | CKI | OK: 2.70 goals expected, so one half should have 2+ | 0-1 (2 src) **LOSS** |
| 14:00 | Serie D, Group G | ASD Trastevere Calcio v Sassari Calcio Latte Dolce | Over 2.5 Goals @1.73 | High-scoring game (12) | 1.34+1.63 | 52%/53% | HYCFOTWX | KIV | OK: 2.97 goals expected, selection needs goals | 2-3 (2 src) **WIN** |
| 14:00 | NB II | Aqvital FC Csakvar v Diosgyori VTK | Diosgyori VTK or Over 2.5 - Yes @1.16 | Away side or goals (88) | 1.27+2.06 | 77%/79% | HYFOTWX | CKIV | OK: 3.34 goals expected, selection needs goals | 0-3 (SR) **WIN** |
| 14:00 | Serie D, Group A | Biellese v US Fezzanese 1930 | Biellese to win @1.57 | Model lean: result (23) | 1.76+1.01 | 61%/60% | YFOTX | CKIV | OK: goal difference +0.75 backs Biellese (win/draw/lose 55%/23%/22%) | 1-0 (BE) **WIN** |
| 14:00 | Coupe de France | Biesheim ASC v Racing Besancon | Racing Besancon Draw No Bet @2.1 | Away favourite, draw covered (93) | 1.07+1.79 | 46%/45% | FOX | CI | OK: goal difference -0.72 backs Racing Besancon (win/draw/lose 23%/23%/54%) | 0-0 (SR) **PUSH** |
| 14:00 | Serie D, Group H | Brindisi FC v US Palmese 1914 | Over 2.5 Goals @1.89 | High-scoring game (40) | 1.61+1.49 | 50%/49% | HYFOTWX | CKIV | OK: 3.10 goals expected, selection needs goals | 0-2 (2 src) **LOSS** |
| 14:00 | Serie D, Group I | Calcio Avola 1949 v SS Milazzo | Calcio Avola 1949 to win @2.1 | Model lean: result (20) | 1.79+1.08 | 46%/44% | HFOTX | YCKI | OK: goal difference +0.71 backs Calcio Avola 1949 (win/draw/lose 54%/23%/23%) | 1-0 (BE) **WIN** |
| 14:00 | Nationale 1 VV | Cercle Brugge v Belisia Bilzen SV | Belisia Bilzen SV Draw No Bet @1.56 | Away favourite, draw covered (73) | 1.46+2.00 | 60%/58% | HYFOTX | CKI | OK: goal difference -0.54 backs Belisia Bilzen SV (win/draw/lose 28%/22%/50%) | 2-1 (2 src) **LOSS** |
| 14:00 | Allsvenskan | Degerfors IF v Orgryte IS | Both Halves Under 1.5 - No @1.48 | A half with 2+ goals (58) | 1.48+1.55 | 64%/65% | HYEDFORTWX | CKIV | OK: 3.03 goals expected, so one half should have 2+ | 0-2 (2 src) **WIN** |
| 14:00 | Allsvenskan | Djurgardens IF v BK Hacken | Both Halves Under 1.5 - No @1.35 | A half with 2+ goals (63) | 1.50+1.59 | 71%/71% | HYEDFORTWX | CKIV | OK: 3.09 goals expected, so one half should have 2+ | 1-0 (2 src) **LOSS** |
| 14:00 | Indian Super League | East Bengal FC v Mohun Bagan Super Giant | East Bengal FC +1.5 @1.24 | Home side stays close (50) | 0.80+1.55 | 78%/75% | HYFOTWX | CKIV | OK: Mohun Bagan Super Giant favoured by 0.75 goals; the other side only needs the handicap | 0-1 (2 src) **WIN** |
| 14:00 | Coupe de France | FC Limonest Dardilly Saint-Didier v FC Hauts Lyonnais | Both Halves Under 1.5 - No @1.62 | A half with 2+ goals (51) | 1.48+1.47 | 61%/59% | FOX | CI | OK: 2.96 goals expected, so one half should have 2+ | 2-1 (2 src) **WIN** |
| 14:00 | Serie B | FC Sudtirol Bolzano v Mantova 1911 | FC Sudtirol Bolzano +0.5 @1.56 | Handicap on the home side the data backs (33) | 1.24+1.19 | 62%/60% | HYEDFORTWX | CKIV | FLAG: thin edge: gd +0.05 and the price favours away; pivot to a side market on a near-level fixture (gd +0.05): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to FC Sudtirol Bolzano handicap, goal difference +0.05 | 0-2 (2 src) **LOSS** |
| 14:00 | 1. Liga | FC Zbrojovka Brno v Viktoria Plzen | Viktoria Plzen or Over 2.5 - Yes @1.3 | Away side or goals (78) | 1.01+2.02 | 71%/70% | HYFOTWX | CKIV | OK: 3.03 goals expected, selection needs goals | 0-0 (2 src) **LOSS** |
| 14:00 | 1. Liga | FK Jablonec v FK Pardubice | FK Pardubice Draw No Bet @2.1 | Away favourite, draw covered (69) | 1.10+1.56 | 48%/45% | HYFOTWX | CKIV | OK: goal difference -0.46 backs FK Pardubice (win/draw/lose 27%/25%/48%) | 1-0 (2 src) **LOSS** |
| 14:00 | Parva Liga | FK Septemvri Sofia v PFC Levski Sofia | FK Septemvri Sofia +1.5 @1.7 | Home side stays close (17) | 0.93+1.74 | 59%/55% | HYFOTWX | CKIV | OK: PFC Levski Sofia favoured by 0.81 goals; the other side only needs the handicap | not finished / unresolved |
| 14:00 | HNL | HNK Gorica v GNK Dinamo Zagreb | GNK Dinamo Zagreb Draw No Bet @1.08 | Away favourite, draw covered (82) | 1.33+1.97 | 82%/86% | HYFORTWX | CKIV | OK: goal difference -0.64 backs GNK Dinamo Zagreb (win/draw/lose 26%/22%/52%) | 0-3 (2 src) **WIN** |
| 14:00 | Allsvenskan | Halmstads BK v Mjallby AIF | Corners Over 8.5 @1.37 | Corner-heavy game (49) | 1.07+1.34 | 67%/68% | HYKEDFORTWX | CIV | OK: corner averages above the line | 2-1 (2 src) **LOSS** |
| 14:00 | Allsvenskan | IF Elfsborg v GAIS | Both Halves Under 1.5 - No @1.34 | A half with 2+ goals (24) | 1.36+1.34 | 69%/71% | HYEDFORTWX | CKIV | OK: 2.71 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 14:00 | Serie D, Group I | Igea Virtus Barcellona v Asd Digiesse Praiatortora | Over 2.5 Goals @1.73 | High-scoring game (28) | 1.56+1.47 | 57%/53% | YFOTVX | CKI | OK: 3.03 goals expected, selection needs goals | 3-1 (BE) **WIN** |
| 14:00 | Nationale 1 VV | KRC Harelbeke v KVC Houtvenne | Draw or KVC Houtvenne (X2) @1.23 | Model lean: result (1) | 1.37+1.57 | 73%/74% | YFOTX | CKI | OK: goal difference -0.20 backs KVC Houtvenne (win/draw/lose 33%/24%/42%) | 0-1 (2 src) **WIN** |
| 14:00 | Nationale 1 VV | KVV Zelzate v KFC Dessel Sport | KFC Dessel Sport Draw No Bet @1.59 | Away favourite, draw covered (53) | 1.54+2.00 | 56%/56% | HYFOTX | CKI | OK: goal difference -0.46 backs KFC Dessel Sport (win/draw/lose 30%/22%/49%) | 2-2 (2 src) **PUSH** |
| 14:00 | Allsvenskan | Kalmar FF v AIK | AIK Draw No Bet @2.7 | Away favourite, draw covered (70) | 0.98+1.42 | 40%/35% | HYEDFORTWX | CKIV | OK: goal difference -0.44 backs AIK (win/draw/lose 26%/26%/47%) | 5-0 (2 src) **LOSS** |
| 14:00 | Serie D, Group F | Maceratese v FC Vigor Senigallia | Over 2.5 Goals @1.83 | High-scoring game (34) | 1.72+1.33 | 55%/50% | HYFOTWX | CKIV | OK: 3.05 goals expected, selection needs goals | 2-2 (BE) **WIN** |
| 14:00 | Allsvenskan | Malmo v IF Brommapojkarna | Corners Over 9.5 @1.53 | Corner-heavy game (83) | 1.60+1.15 | 61%/61% | HYKEDFORTWX | CIV | OK: corner averages above the line | 1-1 (2 src) **WIN** |
| 14:00 | Serie B | Modena FC v Calcio Padova | Modena FC Draw No Bet @1.14 | Home favourite, draw covered (92) | 1.41+0.79 | 81%/82% | HYEDFORTWX | CKIV | OK: goal difference +0.62 backs Modena FC (win/draw/lose 52%/26%/22%) | 3-0 (2 src) **WIN** |
| 14:00 | PrvaLiga | NK Brinje Grosuplje v Olimpija Ljubljana | Olimpija Ljubljana +0.5 @1.26 | Handicap on the away side the data backs (83) | 0.88+0.99 | 73%/74% | HYFORTWX | CKIV | FLAG: pivot to a side market on a near-level fixture (gd -0.11): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Olimpija Ljubljana handicap, goal difference -0.11 | 0-1 (2 src) **WIN** |
| 14:00 | Serie D, Group G | Polisportiva Ossese v Sarrabus Ogliastra | Over 2.5 Goals @1.87 | High-scoring game (40) | 1.86+1.24 | 50%/49% | YFOTVX | CKI | OK: 3.10 goals expected, selection needs goals | 2-0 (BE) **LOSS** |
| 14:00 | Nationale 1 VV | Royal Knokke FC v Hoogstraten VV | Hoogstraten VV Draw No Bet @2.15 | Away favourite, draw covered (76) | 1.29+1.84 | 43%/42% | HYFOTWX | CKIV | OK: goal difference -0.55 backs Hoogstraten VV (win/draw/lose 27%/23%/50%) | 1-2 (2 src) **WIN** |
| 14:00 | Campionato Sammarinese | SP La Fiorita v SP Tre Penne | SP Tre Penne Draw No Bet @1.8 | Away favourite, draw covered (14) | 1.31+1.59 | 50%/50% | HYFOTWX | CKIV | OK: goal difference -0.28 backs SP Tre Penne (win/draw/lose 31%/24%/44%) | 1-1 (2 src) **PUSH** |
| 14:00 | Campionato Sammarinese | SS Virtus v SP Cailungo | SS Virtus or Draw (1X) @1.03 | Model lean: result (24) | 1.97+1.16 | 87%/88% | HYFOTWX | CKIV | OK: goal difference +0.81 backs SS Virtus (win/draw/lose 56%/22%/22%) | 2-1 (2 src) **WIN** |
| 14:00 | Serie D, Group A | SSD Sanremese Calcio v Gsd Lascaris | Over 2.5 Goals @1.97 | High-scoring game (48) | 1.72+1.44 | 47%/47% | YFOTVWX | CKI | OK: 3.16 goals expected, selection needs goals | 4-0 (2 src) **WIN** |
| 14:00 | Serie A | Sassuolo v Napoli | Over 2.5 Goals @1.61 | High-scoring game (76) | 1.37+2.16 | 59%/60% | HYEDFIORTWX | CKV | OK: 3.52 goals expected, selection needs goals | 0-0 (2 src) **LOSS** |
| 14:00 | 1. Liga | Spartak Kostroma v FC Chelyabinsk | FC Chelyabinsk Draw No Bet @2.25 | Away favourite, draw covered (81) | 1.28+1.90 | 42%/41% | HYFOTWX | CKIV | OK: goal difference -0.62 backs FC Chelyabinsk (win/draw/lose 26%/22%/52%) | 0-2 (2 src) **WIN** |
| 14:00 | Serie D, Group H | Turris Calcio v ASD Nocerina 1910 | Turris Calcio to win @1.76 | Home win without conceding (19) | 1.62+0.68 | 52%/53% | HYFOTWX | CKIV | OK: goal difference +0.94 backs Turris Calcio (win/draw/lose 60%/25%/15%) | 2-2 (BE) **LOSS** |
| 14:00 | Premier League | Valletta FC v Hibernians FC Paola | Both Halves Under 1.5 - No @1.54 | A half with 2+ goals (33) | 1.28+1.53 | 62%/59% | HYFOTX | CKI | OK: 2.81 goals expected, so one half should have 2+ | 4-1 (2 src) **WIN** |
| 14:00 | Allsvenskan | Vasteraas SK v Hammarby IF | Vasteraas SK +1 @3.0 | Home side stays close (37) | 0.89+1.68 | 40%/31% | HYEDFORTWX | CKIV | OK: Hammarby IF favoured by 0.79 goals; the other side only needs the handicap | 1-0 (2 src) **WIN** |
| 14:05 | Premier League | Brighton v Newcastle | Newcastle +1 @1.97 | Away side stays close (35) | 1.84+1.02 | 51%/48% | HYEDFORTWX | CKIV | OK: Brighton favoured by 0.82 goals; the other side only needs the handicap | 0-1 (2 src) **WIN** |
| 14:05 | Premier League | Crystal Palace v Hull City | Both Halves Under 1.5 - No @1.43 | A half with 2+ goals (45) | 1.28+1.61 | 67%/67% | HYEDFORTWX | CKIV | OK: 2.89 goals expected, so one half should have 2+ | 2-3 (2 src) **WIN** |
| 14:05 | Premier League | Fulham v Bournemouth | Bournemouth Draw No Bet @1.8 | Away favourite, draw covered (38) | 1.28+1.64 | 52%/53% | HYEDFORTWX | CKIV | OK: goal difference -0.36 backs Bournemouth (win/draw/lose 30%/24%/46%) | 1-2 (2 src) **WIN** |
| 14:05 | Premier League | Sunderland AFC v Tottenham | Tottenham Draw No Bet @1.43 | Away favourite, draw covered (77) | 0.81+1.29 | 63%/67% | HYEDFIORTWX | CKV | FLAG: Elo (1454 v 1465, +60 home) backs home, selection backs away / goal difference -0.48 backs Tottenham (win/draw/lose 24%/27%/48%) | 0-2 (2 src) **WIN** |
| 14:20 | Premier League | Al Sahel v Al Shabab Kuwait | Al Sahel +1 @1.18 | Home side stays close (83) | 1.09+1.62 | 79%/79% | HYFOTWX | CKIV | OK: Al Shabab Kuwait favoured by 0.53 goals; the other side only needs the handicap | 1-1 (2 src) **WIN** |
| 14:30 | II Liga | CWKS Resovia v MKS Znicz Pruszkow | MKS Znicz Pruszkow Draw No Bet @1.53 | Away favourite, draw covered (9) | 1.07+1.31 | 61%/61% | HYFOTWX | CKIV | OK: goal difference -0.24 backs MKS Znicz Pruszkow (win/draw/lose 30%/28%/42%) | 0-1 (SR) **WIN** |
| 14:30 | Girabola | FC Luanda v CD Lunda Sul | CD Lunda Sul +0.5 @1.58 | Handicap on the away side the data backs (88) | 0.88+0.94 | 59%/58% | YFOTVX | CKI | FLAG: thin edge: gd -0.06 and the price favours home; pivot to a side market on a near-level fixture (gd -0.06): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to CD Lunda Sul handicap, goal difference -0.06 | 0-1 (2 src) **WIN** |
| 14:30 | Superliga | FK Novi Pazar v Crvena Zvezda | Both Halves Under 1.5 - No @1.31 | A half with 2+ goals (70) | 1.44+1.79 | 70%/70% | HYCFOTWX | KIV | OK: 3.23 goals expected, so one half should have 2+ | 0-3 (2 src) **WIN** |
| 14:30 | Bundesliga | Freiburg v RB Leipzig | Over 2.5 Goals @1.48 | High-scoring game (78) | 1.85+1.73 | 66%/65% | HYEDFIORTWX | CKV | OK: 3.58 goals expected, selection needs goals | 2-2 (2 src) **WIN** |
| 14:30 | Superliga | MFK Skalica v MFK Zemplin Michalovce | Both Halves Under 1.5 - No @1.46 | A half with 2+ goals (50) | 1.63+1.31 | 64%/63% | HYFORTWX | CKIV | OK: 2.95 goals expected, so one half should have 2+ | 0-0 (2 src) **LOSS** |
| 14:30 | Premier League | PFK Krylia Sovetov Samara v FK Dinamo Moscow | FK Dinamo Moscow Draw No Bet @1.48 | Away favourite, draw covered (91) | 1.29+1.99 | 63%/64% | HYFORTWX | CKIV | OK: goal difference -0.70 backs FK Dinamo Moscow (win/draw/lose 24%/22%/54%) | 0-0 (2 src) **PUSH** |
| 14:30 | Tercera Federacion, Group 17 | Robres CD v Andorra CF | Robres CD Draw No Bet @1.7 | Home favourite, draw covered (74) | 1.65+1.10 | 55%/54% | HYFOTWX | CKIV | OK: goal difference +0.55 backs Robres CD (win/draw/lose 50%/24%/25%) | 1-0 (2 src) **WIN** |
| 14:50 | Division 1 | AL Saqer FC v Al-Orobah | Both Halves Under 1.5 - No @1.53 | A half with 2+ goals (30) | 1.50+1.28 | 61%/60% | YFOTX | CKI | OK: 2.78 goals expected, so one half should have 2+ | 0-1 (SR) **LOSS** |
| 15:00 | Campeonato de Portugal | AD Ponte Da Barca v CD Celoricense | BTTS - Yes @1.76 | Model lean: both teams to score (14) | 1.40+1.43 | 53%/51% | YFOTX | CKI | OK: each side expected 1.40 / 1.43 goals | 2-1 (2 src) **WIN** |
| 15:00 | Division Nationale | AS La Jeunesse D Esch/Alzette v F91 Dudelange | Both Halves Under 1.5 - No @1.33 | A half with 2+ goals (78) | 1.45+1.93 | 68%/69% | HFOTWX | YCKIV | OK: 3.37 goals expected, so one half should have 2+ | 3-3 (2 src) **WIN** |
| 15:00 | Premier League | Al Hidd v AL-Khaldiya SC | Al Hidd +1 @1.79 | Home side stays close (77) | 1.01+1.57 | 57%/52% | HYFOTWX | CKIV | OK: AL-Khaldiya SC favoured by 0.56 goals; the other side only needs the handicap | 1-6 (2 src) **LOSS** |
| 15:00 | Premier League | Al-Najma Manama v Al-Muharraq SC | Both Halves Under 1.5 - No @1.28 | A half with 2+ goals (67) | 1.48+1.69 | 72%/72% | HYFOTWX | CKIV | OK: 3.17 goals expected, so one half should have 2+ | 1-3 (2 src) **WIN** |
| 15:00 | Division Nationale | Atert Bissen v FC Differdange 03 | Over 3.5 Goals @2.3 | High-scoring game (98) | 2.25+2.14 | 42%/41% | HYFOTWX | CKIV | OK: 4.39 goals expected, selection needs goals | not finished / unresolved |
| 15:00 | Liga Portugal 3 | Atletico Clube de Portugal v Lusitano GC | Atletico Clube de Portugal or Draw (1X) @1.19 | Model lean: result (27) | 1.49+0.71 | 77%/77% | HYFOTWX | CKIV | OK: goal difference +0.78 backs Atletico Clube de Portugal (win/draw/lose 56%/26%/18%) | 0-1 (SR) **LOSS** |
| 15:00 | Tercera Federacion, Group 10 | Atletico Onubense v UD Tomares | UD Tomares Draw No Bet @1.62 | Away favourite, draw covered (96) | 0.90+1.62 | 56%/56% | HYFOTX | CKI | OK: goal difference -0.72 backs UD Tomares (win/draw/lose 21%/25%/54%) | 1-4 (2 src) **WIN** |
| 15:00 | Super League | Atromitos Athinon v Panathinaikos | Panathinaikos Draw No Bet @1.15 | Away favourite, draw covered (34) | 1.01+1.33 | 78%/82% | HYEDFORTWX | CKIV | OK: goal difference -0.32 backs Panathinaikos (win/draw/lose 29%/27%/44%) | 0-4 (2 src) **WIN** |
| 15:00 | Campeonato de Portugal | Brito SC v FC Vinhais | Brito SC to win @1.35 | Home side dominant (50) | 2.67+1.52 | 68%/70% | YFOTVX | CKI | OK: goal difference +1.15 backs Brito SC (win/draw/lose 62%/18%/20%) | 2-0 (2 src) **WIN** |
| 15:00 | Liga Portugal 3 | Caldas SC v CF Os Belenenses | CF Os Belenenses Draw No Bet @1.27 | Away favourite, draw covered (18) | 1.20+1.48 | 69%/72% | HYFOTWX | CKIV | OK: goal difference -0.28 backs CF Os Belenenses (win/draw/lose 31%/26%/44%) | 1-2 (2 src) **WIN** |
| 15:00 | Superliga | Copenhagen v FC Midtjylland | Both Halves Under 1.5 - No @1.54 | A half with 2+ goals (25) | 1.29+1.43 | 63%/62% | HYEDFORTWX | CKIV | OK: 2.72 goals expected, so one half should have 2+ | 0-0 (2 src) **LOSS** |
| 15:00 | Premier League | Enyimba v Barau FC | Barau FC +0.5 @2.05 | Handicap on the away side the data backs (93) | 0.78+0.99 | 46%/45% | HYFOTWX | CKIV | FLAG: thin edge: gd -0.21 and the price favours home; pivot to a side market on a near-level fixture (gd -0.21): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Barau FC handicap, goal difference -0.21 | 1-1 (2 src) **WIN** |
| 15:00 | Division Nationale | FC Progres Niederkorn v FC Victoria Rosport | Over 2.5 Goals @1.43 | High-scoring game (86) | 2.18+1.55 | 67%/65% | HFOTWX | YCKIV | OK: 3.73 goals expected, selection needs goals | 6-0 (2 src) **WIN** |
| 15:00 | Premier League | FC Pyunik Yerevan v Ararat Yerevan FC | FC Pyunik Yerevan or Over 2.5 - Yes @1.13 | Home side or goals (89) | 2.37+0.95 | 81%/81% | HYFOTWX | CKIV | OK: 3.33 goals expected, selection needs goals | 1-0 (2 src) **WIN** |
| 15:00 | Division Nationale | FC Una Strassen v Swift Hesperange | FC Una Strassen to win @1.03 | Home side dominant (98) | 2.87+0.39 | 88%/93% | HYFOTWX | CKIV | OK: goal difference +2.48 backs FC Una Strassen (win/draw/lose 88%/9%/3%) | 2-1 (2 src) **WIN** |
| 15:00 | Liga Portugal 3 | GD Vitoria Sernache v CD Mafra | BTTS - Yes @1.77 | Model lean: both teams to score (1) | 1.20+1.26 | 50%/51% | HYFOTWX | CKIV | OK: each side expected 1.20 / 1.26 goals | 1-0 (2 src) **LOSS** |
| 15:00 | Primera Federacion | Gimnastic de Tarragona v CD Teruel | Gimnastic de Tarragona Draw No Bet @1.43 | Home favourite, draw covered (98) | 1.52+0.82 | 66%/64% | HYFOTWX | CKIV | OK: goal difference +0.70 backs Gimnastic de Tarragona (win/draw/lose 54%/26%/20%) | 0-0 (2 src) **PUSH** |
| 15:00 | Premiership | Heart of Midlothian FC v Celtic | Over 3 Goals @1.79 | High-scoring game (90) | 1.80+2.01 | 53%/53% | HYEDFOTWX | CKIV | OK: 3.81 goals expected, selection needs goals | 3-1 (2 src) **WIN** |
| 15:00 | Botola Pro D2 | JS Massira v Chabab Ben Guerir | Chabab Ben Guerir +0.5 @1.69 | Handicap on the away side the data backs (57) | 1.13+1.18 | 54%/54% | HFOTWX | YCKIV | FLAG: thin edge: gd -0.05 and the price favours home; pivot to a side market on a near-level fixture (gd -0.05): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Chabab Ben Guerir handicap, goal difference -0.05 | 3-2 (2 src) **LOSS** |
| 15:00 | Botola Pro D2 | Jeunesse Sportive Soualem v Chabab Mohammedia | Jeunesse Sportive Soualem or Draw (1X) @1.22 | Model lean: result (28) | 1.51+0.72 | 77%/75% | HYFOTWX | CKIV | OK: goal difference +0.79 backs Jeunesse Sportive Soualem (win/draw/lose 56%/26%/18%) | 1-2 (2 src) **LOSS** |
| 15:00 | Coupe de France | Nantes v F C Nueillaubiers | Both Halves Under 1.5 - No @1.13 | A half with 2+ goals (7) | 1.21+1.37 | 80%/84% | OWX | CKFIV | OK: 2.58 goals expected, so one half should have 2+ | 3-1 (2 src) **WIN** |
| 15:00 | Premier League | Nasarawa United v Sporting Lagos FC | Nasarawa United Draw No Bet @1.15 | Home favourite, draw covered (69) | 1.63+1.14 | 79%/80% | YFOTWX | CKIV | OK: goal difference +0.49 backs Nasarawa United (win/draw/lose 49%/25%/27%) | 3-3 (2 src) **PUSH** |
| 15:00 | Premier League | Negelle Arsi v Sidama Bunna SC | Negelle Arsi to win @2.7 | Home win without conceding (81) | 1.37+0.35 | 34%/34% | HYFOTX | CKI | OK: goal difference +1.02 backs Negelle Arsi (win/draw/lose 63%/28%/9%) | 0-2 (2 src) **LOSS** |
| 15:00 | Premier League | Niger Tornadoes FC v Kwara United | Niger Tornadoes FC Under 3.5 Goals @1.04 | Home side held low (50) | 1.06+0.95 | 90%/88% | HYFOTWX | CKIV | OK: 2.01 goals expected | 1-1 (2 src) **WIN** |
| 15:00 | Division Nationale | Residence Walferdange v RFC Union Luxembourg | RFC Union Luxembourg or Over 2.5 - Yes @1.15 | Away side or goals (91) | 1.35+2.24 | 78%/80% | YFOTX | CKI | OK: 3.59 goals expected, selection needs goals | 4-1 (2 src) **WIN** |
| 15:00 | Pro League | Royal Antwerp FC v RSC Anderlecht | Both Halves Under 1.5 - No @1.38 | A half with 2+ goals (50) | 1.43+1.51 | 69%/69% | HYEDFORTWX | CKIV | OK: 2.94 goals expected, so one half should have 2+ | 0-1 (2 src) **LOSS** |
| 15:00 | Challenger Pro League | Royal Excelsior Virton v FCV Dender EH | Both Halves Under 1.5 - No @1.35 | A half with 2+ goals (54) | 1.39+1.59 | 67%/68% | HYFOTWX | CKIV | OK: 2.99 goals expected, so one half should have 2+ | 0-2 (2 src) **LOSS** |
| 15:00 | Superliga | SC Gjilani v FC Drita | FC Drita Draw No Bet @1.71 | Away favourite, draw covered (19) | 1.10+1.37 | 53%/53% | HYFOTWX | CKIV | OK: goal difference -0.27 backs FC Drita (win/draw/lose 30%/27%/43%) | 0-0 (2 src) **PUSH** |
| 15:00 | Liga Portugal 3 | SC Sao Joao de Ver v Leca FC | Leca FC Draw No Bet @1.39 | Away favourite, draw covered (4) | 1.06+1.27 | 62%/65% | HYFOTWX | CKIV | OK: goal difference -0.21 backs Leca FC (win/draw/lose 31%/28%/41%) | 0-2 (2 src) **WIN** |
| 15:00 | Liga Portugal 3 | SC Vianense v AD Fafe | BTTS - No @1.85 | Model lean: both teams to score (9) | 1.10+1.17 | 48%/49% | HYFOTWX | CKIV | FLAG: BTTS No survived the AH pivot / each side expected 1.10 / 1.17 goals | 1-1 (2 src) **LOSS** |
| 15:00 | Campeonato de Portugal | UD Sousense v Florgrade FC | Over 1.5 Goals @1.29 | Model lean: goals (21) | 1.49+1.31 | 71%/71% | YFOTX | CKI | OK: 2.80 goals expected, selection needs goals | 2-2 (2 src) **WIN** |
| 15:00 | Division Nationale | US Mondorf-Les-Bains v FC Etzella Ettelbruck | US Mondorf-Les-Bains Draw No Bet @1.16 | Home favourite, draw covered (90) | 2.19+1.43 | 79%/80% | HYFOTWX | CKIV | OK: goal difference +0.76 backs US Mondorf-Les-Bains (win/draw/lose 55%/20%/25%) | 3-0 (2 src) **WIN** |
| 15:00 | Division Nationale | US Rumelange v Un Kaerjeng 97 | Over 2.5 Goals @1.25 | High-scoring game (90) | 1.63+2.23 | 74%/75% | HYFOTWX | CKIV | OK: 3.86 goals expected, selection needs goals | 2-5 (2 src) **WIN** |
| 15:00 | Botola Pro D2 | US Yacoub Mansour v Ittihad Khemisset | Ittihad Khemisset +0.5 @1.81 | Handicap on the away side the data backs (5) | 0.98+1.17 | 51%/51% | YFOTX | CKI | FLAG: thin edge: gd -0.19 and the price favours home; pivot to a side market on a near-level fixture (gd -0.19): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Ittihad Khemisset handicap, goal difference -0.19 | 1-2 (2 src) **WIN** |
| 15:00 | Wiener Stadtliga | Union Mauer v SV Post Vienna | Union Mauer Draw No Bet @1.12 | Home favourite, draw covered (83) | 2.14+1.40 | 79%/81% | YFOTX | CKI | OK: goal difference +0.74 backs Union Mauer (win/draw/lose 54%/21%/25%) | 3-1 (2 src) **WIN** |
| 15:00 | Serie D, Group H | Virtus Francavilla Calcio v AC Nardo | Virtus Francavilla Calcio to win @1.32 | Model lean: result (20) | 1.59+0.93 | 68%/72% | HYFOTWX | CKIV | OK: goal difference +0.66 backs Virtus Francavilla Calcio (win/draw/lose 53%/25%/22%) | 1-1 (2 src) **LOSS** |
| 15:15 | LaLiga 2 | Mallorca v CD Castellon | CD Castellon Draw No Bet @1.92 | Away favourite, draw covered (75) | 1.10+1.60 | 49%/49% | HYEDFORTWX | CKIV | OK: goal difference -0.50 backs CD Castellon (win/draw/lose 26%/25%/49%) | 0-0 (2 src) **PUSH** |
| 15:15 | LaLiga | RC Deportivo de A Coruna v Barcelona | Barcelona or Over 2.5 - Yes @1.08 | Away side or goals (95) | 1.09+2.31 | 85%/86% | EDFIO | X | OK: 3.40 goals expected, selection needs goals | 1-5 (2 src) **WIN** |
| 15:15 | Tercera Federacion, Group 3 | Selaya FC v CD Bezana | CD Bezana Draw No Bet @1.52 | Away favourite, draw covered (74) | 1.12+1.62 | 60%/60% | HYFOTWX | CKIV | OK: goal difference -0.50 backs CD Bezana (win/draw/lose 26%/25%/49%) | 2-1 (2 src) **LOSS** |
| 15:30 | Super Cup | Al Ain FC v Shabab Al Ahli Dubai | Al Ain FC to win @2.0 | Home side dominant (64) | 2.04+0.77 | 46%/47% | HYFOWX | CKIV | OK: goal difference +1.27 backs Al Ain FC (win/draw/lose 67%/20%/13%) | 2-1 (2 src) **WIN** |
| 15:30 | Tercera Federacion, Group 1 | Antela FC v Atletico Coruna Montaneros CF | Antela FC Draw No Bet @1.9 | Home favourite, draw covered (75) | 1.38+0.88 | 50%/48% | YFOTX | CKI | OK: goal difference +0.50 backs Antela FC (win/draw/lose 49%/27%/24%) | 0-1 (2 src) **LOSS** |
| 15:30 | Challenge League | Attard FC v Mgarr United FC | Mgarr United FC Draw No Bet @1.45 | Away favourite, draw covered (59) | 0.93+1.35 | 64%/63% | YFOTWX | CKIV | OK: goal difference -0.42 backs Mgarr United FC (win/draw/lose 26%/28%/46%) | 1-0 (2 src) **LOSS** |
| 15:30 | Tercera Federacion, Group 17 | CD Caspe v CDJ Tamarite | CD Caspe to win @1.51 | Home side dominant (60) | 2.11+0.86 | 61%/62% | HFOTWX | YCIV | OK: goal difference +1.25 backs CD Caspe (win/draw/lose 66%/20%/14%) | 2-0 (2 src) **WIN** |
| 15:30 | Tercera Federacion, Group 8 | CD Guijuelo v Jupiter Leones | Jupiter Leones +0.5 @1.58 | Handicap on the away side the data backs (31) | 1.18+1.21 | 57%/58% | HYFOTWX | CKIV | FLAG: thin edge: gd -0.03 and the price favours home; pivot to a side market on a near-level fixture (gd -0.03): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Jupiter Leones handicap, goal difference -0.03 | 2-0 (2 src) **LOSS** |
| 15:30 | Super League | FC Sion v Young Boys Bern | Over 3 Goals @1.59 | High-scoring game (84) | 1.96+1.76 | 60%/59% | HYEDFORTWX | CKIV | OK: 3.71 goals expected, selection needs goals | 0-1 (2 src) **LOSS** |
| 15:30 | Super League | FC Thun v FC St. Gallen 1879 | Over 3 Goals @1.57 | High-scoring game (92) | 1.75+2.12 | 60%/60% | HYEDFORTWX | CKIV | OK: 3.86 goals expected, selection needs goals | 2-0 (2 src) **LOSS** |
| 15:30 | Challenge League | Naxxar Lions FC v Swieqi United FC | Both Halves Under 1.5 - No @1.39 | A half with 2+ goals (73) | 1.80+1.47 | 66%/66% | HYFOTX | CKI | OK: 3.26 goals expected, so one half should have 2+ | 1-5 (2 src) **WIN** |
| 15:30 | Super League | OFI Crete v APO Levadiakos FC | OFI Crete +0.5 @1.34 | Handicap on the home side the data backs (73) | 1.21+0.89 | 72%/70% | HYEDFORTWX | CKIV | OK: pivot from Under/BTTS-No to OFI Crete handicap, goal difference +0.32 | 1-0 (2 src) **WIN** |
| 15:30 | NB I | Paksi FC v Puskas Akademia FC Felcsut | Both Halves Under 1.5 - No @1.26 | A half with 2+ goals (43) | 1.54+1.33 | 73%/73% | HYFOTWX | CKIV | OK: 2.88 goals expected, so one half should have 2+ | 3-3 (2 src) **WIN** |
| 15:30 | Stars League | Qatar SC v Al Shahaniya | Over 3 Goals @1.78 | High-scoring game (82) | 2.17+1.48 | 53%/53% | HYFOTWX | CKIV | OK: 3.64 goals expected, selection needs goals | 2-2 (2 src) **WIN** |
| 15:30 | 3. Liga | SV Wehen Wiesbaden v SV Meppen 1912 | SV Wehen Wiesbaden or Over 2.5 - Yes @1.22 | Home side or goals (76) | 1.95+1.13 | 74%/75% | HYFORTWX | CKIV | OK: 3.08 goals expected, selection needs goals | 1-1 (2 src) **LOSS** |
| 15:30 | Ligue 1 | Stella Club D'Adjame v Club Omnisports de Korhogo | Stella Club D'Adjame Draw No Bet @1.47 | Home favourite, draw covered (100) | 1.31+0.59 | 61%/62% | HFOTWX | YCKIV | OK: goal difference +0.72 backs Stella Club D'Adjame (win/draw/lose 54%/29%/17%) | 2-1 (2 src) **WIN** |
| 15:40 | Sultan Cup | Al-Seeb v Saham | BTTS - No @1.66 | One side may not score (94) | 1.52+1.01 | 54%/54% | HFOWX | CKIV | FLAG: BTTS No survived the AH pivot / each side expected 1.52 / 1.01 goals | 2-1 (2 src) **LOSS** |
| 15:45 | Eredivisie | PEC Zwolle v Alkmaar | Over 2.5 Goals @1.49 | High-scoring game (76) | 1.52+2.01 | 65%/64% | HYEDFORTWX | CKIV | OK: 3.53 goals expected, selection needs goals | 1-1 (2 src) **LOSS** |
| 15:45 | Eerste Divisie | Roda JC Kerkrade v De Graafschap | Both Halves Under 1.5 - No @1.37 | A half with 2+ goals (21) | 1.36+1.33 | 68%/68% | HYFOTWX | CKIV | OK: 2.69 goals expected, so one half should have 2+ | 1-2 (2 src) **WIN** |
| 16:00 | CAF Confederations Cup | AL Ahly SC (EGY) v Primeiro de Agosto | AL Ahly SC (EGY) to Win Either Half - Yes @1.06 | Home side to win a half (50) | 1.59+0.70 | 80%/85% | YFOTWX | CKIV | OK: goal difference +0.89 backs AL Ahly SC (EGY) (win/draw/lose 59%/25%/16%) | 4-0 (2 src) **WIN** |
| 16:00 | Tercera Federacion, Group 4 | Amurrio Club v CD Lagun Onak | Draw or CD Lagun Onak (X2) @1.22 | Model lean: result (30) | 0.69+1.58 | 73%/75% | HYFOTX | CKI | OK: goal difference -0.89 backs CD Lagun Onak (win/draw/lose 16%/25%/59%) | 3-4 (2 src) **WIN** |
| 16:00 | 1. Lig | Ankara Keciorengucu v Kayserispor | Both Halves Under 1.5 - No @1.32 | A half with 2+ goals (71) | 1.45+1.79 | 69%/69% | HYCFOTWX | KIV | OK: 3.24 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 16:00 | CAF Champions League | Atletico Petroleos de Luanda v FC Nouadhibou | Atletico Petroleos de Luanda Draw No Bet @1.08 | Home favourite, draw covered (99) | 1.37+0.69 | 84%/86% | YFOTWX | CKIV | OK: goal difference +0.68 backs Atletico Petroleos de Luanda (win/draw/lose 53%/28%/19%) | 0-0 (2 src) **PUSH** |
| 16:00 | Tercera Federacion, Group 6 | Atletico Saguntino v UD Vall de Uxo | BTTS - Yes @1.99 | Both teams to score (58) | 1.38+1.20 | 46%/45% | HYFOTWX | CKIV | OK: each side expected 1.38 / 1.20 goals | 1-1 (2 src) **WIN** |
| 16:00 | Tercera Federacion, Group 16 | CA Vianes v CD Varea | CA Vianes +0.5 @2.1 | Handicap on the home side the data backs (10) | 1.66+1.66 | 46%/44% | HYFOTWX | CKIV | FLAG: thin edge: gd +0.00 and the price favours away; pivot to a side market on a near-level fixture (gd +0.00): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to CA Vianes handicap, goal difference +0.00 | 0-2 (2 src) **LOSS** |
| 16:00 | Tercera Federacion, Group 6 | CD Bunol v CD Soneja | CD Bunol Draw No Bet @1.45 | Home favourite, draw covered (96) | 1.43+0.77 | 63%/63% | HYFOTX | CKI | OK: goal difference +0.66 backs CD Bunol (win/draw/lose 53%/27%/20%) | 2-2 (2 src) **PUSH** |
| 16:00 | Tercera Federacion, Group 15 | CD Izarra v Doneztebe Ft | Doneztebe Ft +1.5 @1.81 | Away side stays close (17) | 2.04+1.10 | 54%/51% | FOTWX | YCKIV | OK: CD Izarra favoured by 0.94 goals; the other side only needs the handicap | 5-1 (2 src) **LOSS** |
| 16:00 | Tercera Federacion, Group 18 | CD Marchamalo v CD Noblejas | BTTS - Yes @1.6 | Both teams to score (21) | 1.83+1.66 | 58%/56% | HYFOTWX | CKIV | OK: each side expected 1.83 / 1.66 goals | 3-2 (2 src) **WIN** |
| 16:00 | Segunda Federacion | CD Tudelano v Utebo FC | Utebo FC Draw No Bet @2.3 | Away favourite, draw covered (35) | 1.24+1.59 | 42%/39% | HYFOTWX | CKIV | OK: goal difference -0.35 backs Utebo FC (win/draw/lose 30%/25%/45%) | 0-1 (2 src) **WIN** |
| 16:00 | Tercera Federacion, Group 3 | Castro FC v UD Samano | UD Samano to win @2.35 | Away win without conceding (21) | 0.67+1.70 | 38%/39% | HFOTWX | YCKIV | OK: goal difference -1.03 backs UD Samano (win/draw/lose 14%/23%/62%) | 0-4 (2 src) **WIN** |
| 16:00 | Elite One | Colombe Sportive Du Dja Et Lobo v Canon Sportif Yaounde | BTTS - No @1.71 | Model lean: both teams to score (17) | 1.12+0.97 | 53%/53% | HYFOTWX | CKIV | FLAG: BTTS No survived the AH pivot / each side expected 1.12 / 0.97 goals | not finished / unresolved |
| 16:00 | Tercera Federacion, Group 13 | Cotillas CD v CF Santomera | CF Santomera Draw No Bet @1.25 | Away favourite, draw covered (98) | 0.94+1.68 | 68%/73% | YFOTX | CKI | OK: goal difference -0.74 backs CF Santomera (win/draw/lose 21%/24%/55%) | 0-0 (2 src) **PUSH** |
| 16:00 | Ligue 1 | Djoliba AC v Usfas Bamako | Djoliba AC to win @1.6 | Home win without conceding (31) | 1.64+0.68 | 57%/59% | HYFOTWX | CKIV | OK: goal difference +0.96 backs Djoliba AC (win/draw/lose 61%/24%/15%) | 3-1 (2 src) **WIN** |
| 16:00 | Primera Divisio | FC Ordino v FC Santa Coloma | FC Santa Coloma to win @1.1 | Away win without conceding (64) | 0.70+2.27 | 78%/86% | HYFOTWX | CKIV | OK: goal difference -1.57 backs FC Santa Coloma (win/draw/lose 10%/17%/73%) | 1-3 (2 src) **WIN** |
| 16:00 | 1. CFL | FK Decic Tuzi v FK Sutjeska Niksic | FK Decic Tuzi Draw No Bet @1.66 | Home favourite, draw covered (66) | 1.53+1.06 | 56%/56% | HYFOTWX | CKIV | OK: goal difference +0.47 backs FK Decic Tuzi (win/draw/lose 48%/26%/26%) | 0-0 (2 src) **PUSH** |
| 16:00 | Superliga | FK Zeleznicar Pancevo v OFK Beograd | FK Zeleznicar Pancevo or Over 2.5 - Yes @1.23 | Home side or goals (66) | 1.99+0.92 | 74%/75% | HYCFOTWX | KIV | OK: 2.91 goals expected, selection needs goals | 2-0 (2 src) **WIN** |
| 16:00 | Super Lig | Fenerbahce Istanbul v Erzurumspor FK | Fenerbahce Istanbul or Over 2.5 - Yes @1.13 | Home side or goals (81) | 2.10+1.14 | 82%/83% | HYCEDFOTWX | KIV | OK: 3.24 goals expected, selection needs goals | 3-0 (2 src) **WIN** |
| 16:00 | Serie D, Group H | Fidelis Andria v AS Bisceglie | Fidelis Andria to win @1.99 | Model lean: result (25) | 1.60+0.87 | 48%/47% | HYFOTWX | CKIV | OK: goal difference +0.73 backs Fidelis Andria (win/draw/lose 55%/25%/20%) | 1-1 (BE) **LOSS** |
| 16:00 | Eliteserien | IK Start v Sarpsborg 08 | Corners Over 10.5 @1.73 | Corner-heavy game (97) | 1.54+1.52 | 56%/54% | HYKEDFORTWX | CIV | OK: corner averages above the line | 2-1 (2 src) **LOSS** |
| 16:00 | Premier League | Karpaty Lviv v FC Polissya Zhytomyr | Both Halves Under 1.5 - No @1.59 | A half with 2+ goals (7) | 1.37+1.20 | 60%/58% | HYORTWX | CKFIV | OK: 2.58 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 16:00 | Prva NL | NK Karlovac 1919 v NK Kustosija Zagreb | NK Kustosija Zagreb Draw No Bet @1.91 | Away favourite, draw covered (86) | 1.03+1.63 | 49%/48% | HYFOTWX | CKIV | OK: goal difference -0.60 backs NK Kustosija Zagreb (win/draw/lose 24%/25%/51%) | 1-0 (2 src) **LOSS** |
| 16:00 | 1. Liga | Puszcza Niepolomice v FKS Stal Mielec | Puszcza Niepolomice Draw No Bet @1.62 | Home favourite, draw covered (87) | 1.63+0.98 | 59%/57% | HYFOTWX | CKIV | OK: goal difference +0.65 backs Puszcza Niepolomice (win/draw/lose 53%/25%/23%) | 2-3 (2 src) **LOSS** |
| 16:00 | Campeonato de Portugal | SC Maria da Fonte v FC Tirsense | FC Tirsense Draw No Bet @1.33 | Away favourite, draw covered (46) | 1.54+1.97 | 67%/68% | HYFOTWX | CKIV | OK: goal difference -0.43 backs FC Tirsense (win/draw/lose 30%/22%/48%) | 0-3 (2 src) **WIN** |
| 16:00 | Tercera Federacion, Group 1 | SD Sarriana v CA Arteixo | BTTS - Yes @1.77 | Both teams to score (82) | 1.72+1.52 | 54%/51% | HYFOTX | CKI | OK: each side expected 1.72 / 1.52 goals | 2-2 (2 src) **WIN** |
| 16:00 | Eliteserien | SK Brann v Kristiansund BK | Over 3.5 Goals @1.8 | High-scoring game (98) | 2.36+1.88 | 53%/53% | HYEDFORTWX | CKIV | OK: 4.24 goals expected, selection needs goals | 2-0 (2 src) **LOSS** |
| 16:00 | Bundesliga | Salzburg v LASK Linz | Over 3 Goals @1.68 | High-scoring game (84) | 2.06+1.66 | 55%/56% | HYEDFORTWX | CKIV | OK: 3.72 goals expected, selection needs goals | 1-1 (2 src) **LOSS** |
| 16:00 | Eliteserien | Sandefjord Fotball v Tromsoe IL | Both Halves Under 1.5 - No @1.34 | A half with 2+ goals (81) | 1.92+1.50 | 73%/71% | HYEDFORTWX | CKIV | OK: 3.42 goals expected, so one half should have 2+ | 2-2 (2 src) **WIN** |
| 16:00 | Premiership | Sekhukhune United v Siwelele FC | Sekhukhune United Draw No Bet @1.37 | Home favourite, draw covered (97) | 1.74+1.00 | 68%/68% | HYFOTWX | CKIV | OK: goal difference +0.74 backs Sekhukhune United (win/draw/lose 55%/24%/21%) | 0-0 (2 src) **PUSH** |
| 16:00 | Liga Portugal 3 | UD Santarem v SC Covilha | UD Santarem Draw No Bet @1.37 | Home favourite, draw covered (92) | 1.47+0.84 | 65%/66% | HYFOTWX | CKIV | OK: goal difference +0.63 backs UD Santarem (win/draw/lose 52%/27%/22%) | 3-2 (2 src) **WIN** |
| 16:00 | Tercera Federacion, Group 13 | Union Molinense CF 2020 v UD Los Garres | Union Molinense CF 2020 Draw No Bet @1.12 | Home favourite, draw covered (51) | 1.46+1.04 | 79%/81% | YFOTWX | CKIV | OK: goal difference +0.42 backs Union Molinense CF 2020 (win/draw/lose 47%/26%/27%) | 2-0 (2 src) **WIN** |
| 16:15 | Tercera Federacion, Group 1 | CD BARCO v CD Estradense | CD BARCO to win @2.15 | Home side dominant (7) | 2.02+1.05 | 44%/43% | HYFOTWX | CKIV | OK: goal difference +0.97 backs CD BARCO (win/draw/lose 60%/21%/19%) | 1-2 (2 src) **LOSS** |
| 16:15 | Serie B | Sampdoria Genoa v US Cremonese | Sampdoria Genoa +0.5 @1.52 | Handicap on the home side the data backs (33) | 1.30+1.18 | 64%/62% | HYEDFORTWX | CKIV | FLAG: thin edge: gd +0.12 and the price favours away; pivot to a side market on a near-level fixture (gd +0.12): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Sampdoria Genoa handicap, goal difference +0.12 | 1-2 (2 src) **LOSS** |
| 16:15 | Ligue 1 | Toulouse v Rennes | Toulouse Draw No Bet @1.69 | Home favourite, draw covered (67) | 1.76+1.26 | 55%/57% | HYEDFORTWX | CKIV | OK: goal difference +0.50 backs Toulouse (win/draw/lose 49%/24%/27%) | 3-2 (2 src) **WIN** |
| 16:30 | Serie C, Group A | AC Renate v US Folgore Caratese | Both Halves Under 1.5 - No @1.5 | A half with 2+ goals (61) | 1.68+1.37 | 62%/61% | HYFORTX | CKI | OK: 3.04 goals expected, so one half should have 2+ | 1-0 (2 src) **LOSS** |
| 16:30 | Stars League | AL Naft Maysan v Al Shorta SC | Draw or Al Shorta SC (X2) @1.18 | Model lean: result (28) | 0.74+1.56 | 78%/78% | HYFOTX | CKI | OK: goal difference -0.82 backs Al Shorta SC (win/draw/lose 18%/25%/57%) | 0-0 (2 src) **WIN** |
| 16:30 | Premier League | Arsenal v Man City | Both Halves Under 1.5 - No @1.4 | A half with 2+ goals (52) | 1.61+1.35 | 67%/68% | EDFIORX | - | OK: 2.96 goals expected, so one half should have 2+ | 2-2 (SR) **WIN** |
| 16:30 | Tercera Federacion, Group 18 | CP Villarrobledo v CD Illescas | CP Villarrobledo Draw No Bet @1.71 | Home favourite, draw covered (56) | 1.22+0.85 | 54%/53% | HYFOTWX | CKIV | OK: goal difference +0.37 backs CP Villarrobledo (win/draw/lose 45%/30%/26%) | 1-2 (2 src) **LOSS** |
| 16:30 | Tercera Federacion, Group 2 | Caudal Deportivo v El San Martin Ra | BTTS - Yes @2.05 | Model lean: both teams to score (2) | 1.28+1.19 | 45%/44% | HYFOTWX | CKIV | OK: each side expected 1.28 / 1.19 goals | 4-3 (2 src) **WIN** |
| 16:30 | Stars League | Duhok FC v Diyala FC | Duhok FC Draw No Bet @1.29 | Home favourite, draw covered (67) | 1.44+0.97 | 69%/71% | HYFOTX | CKI | OK: goal difference +0.47 backs Duhok FC (win/draw/lose 48%/27%/25%) | 4-1 (2 src) **WIN** |
| 16:30 | Serie C, Group C | FC Crotone v AZ Picerno | AZ Picerno Draw No Bet @2.85 | Away favourite, draw covered (29) | 1.24+1.55 | 36%/32% | HYFORTWX | CKIV | OK: goal difference -0.31 backs AZ Picerno (win/draw/lose 30%/25%/45%) | 2-2 (2 src) **PUSH** |
| 16:30 | PrvaLiga | FC Koper v NK Celje | Both Halves Under 1.5 - No @1.36 | A half with 2+ goals (19) | 1.48+1.20 | 67%/68% | HYFORTWX | CKIV | OK: 2.68 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 16:30 | Premijer Liga | FK Borac Banja Luka v FK Sarajevo | FK Sarajevo +1 @1.71 | Away side stays close (98) | 1.49+0.98 | 57%/55% | HYFOTWX | CKIV | OK: FK Borac Banja Luka favoured by 0.51 goals; the other side only needs the handicap | 3-2 (2 src) **PUSH** |
| 16:30 | Bundesliga | Hoffenheim v Augsburg | BTTS - Yes @1.33 | Both teams to score (93) | 1.92+1.55 | 72%/71% | HYEDFIORTWX | CKV | OK: each side expected 1.92 / 1.55 goals | 0-4 (2 src) **LOSS** |
| 16:30 | Ekstraklasa | Legia Warszawa v Wieczysta Krakow | Legia Warszawa Draw No Bet @1.29 | Home favourite, draw covered (79) | 1.74+1.10 | 73%/72% | YEDFORTWX | CKIV | OK: goal difference +0.64 backs Legia Warszawa (win/draw/lose 52%/23%/25%) | 2-0 (2 src) **WIN** |
| 16:30 | Premier League | Marsaxlokk FC v Sliema Wanderers | Both Halves Under 1.5 - No @1.46 | A half with 2+ goals (9) | 1.28+1.31 | 64%/63% | HYFOTX | CKI | OK: 2.59 goals expected, so one half should have 2+ | 1-0 (2 src) **LOSS** |
| 16:30 | Serie C, Group C | SSC Bari v AC Savoia 1908 | Both Halves Under 1.5 - No @1.45 | A half with 2+ goals (30) | 1.54+1.22 | 63%/63% | YFORTWX | CKIV | OK: 2.76 goals expected, so one half should have 2+ | 3-1 (2 src) **WIN** |
| 16:30 | Serie C, Group A | US Albinoleffe v Treviso FBC 1993 | US Albinoleffe Draw No Bet @1.98 | Home favourite, draw covered (22) | 1.40+1.11 | 49%/47% | HYFORTWX | CKIV | FLAG: thin edge: gd +0.29 and the price favours away / goal difference +0.29 backs US Albinoleffe (win/draw/lose 44%/27%/30%) | 3-3 (2 src) **PUSH** |
| 16:30 | Serie C, Group B | Vis Pesaro 1898 v US Sambenedettese | Both Halves Under 1.5 - No @1.4 | A half with 2+ goals (72) | 1.76+1.48 | 69%/65% | HYFORTWX | CKIV | OK: 3.25 goals expected, so one half should have 2+ | 0-1 (2 src) **LOSS** |
| 16:35 | Premier League | Al-Nasr SC v Al Jahra | Both Halves Under 1.5 - No @1.46 | A half with 2+ goals (29) | 1.40+1.35 | 64%/63% | HYFOTWX | CKIV | OK: 2.76 goals expected, so one half should have 2+ | 3-0 (SR) **WIN** |
| 16:45 | Premier League | Lokomotiv Moscow v FC Dynamo-Makhachkala | Both Halves Under 1.5 - No @1.58 | A half with 2+ goals (8) | 1.34+1.24 | 62%/60% | HYEDFORTWX | CKIV | OK: 2.59 goals expected, so one half should have 2+ | 2-1 (2 src) **WIN** |
| 17:00 | Liga de Ascenso | Adr Jicaral v Pitbulls Santa Barbara FC | Adr Jicaral Draw No Bet @1.15 | Home favourite, draw covered (93) | 1.65+0.97 | 78%/81% | HYFOWX | CKITV | OK: goal difference +0.68 backs Adr Jicaral (win/draw/lose 53%/24%/22%) | 6-0 (2 src) **WIN** |
| 17:00 | Super League | Aris Thessaloniki v Olympiacos | Both Halves Under 1.5 - No @1.64 | A half with 2+ goals (45) | 1.34+1.55 | 59%/58% | HYCEDFORTWX | KIV | OK: 2.89 goals expected, so one half should have 2+ | 0-2 (2 src) **WIN** |
| 17:00 | Tercera Federacion, Group 9 | Atletico Porcuna CF v UD Torre Del Mar | Under 3.5 Goals @1.21 | Model lean: goals (16) | 1.13+1.26 | 77%/76% | HYFOTWX | CKIV | FLAG: Under selection survived the AH pivot / 2.38 goals expected, selection needs goals | 0-0 (2 src) **WIN** |
| 17:00 | Tercera Federacion, Group 13 | CD Bala Azul v Bullas Deportivo | CD Bala Azul to win @1.39 | Home win without conceding (94) | 1.66+0.40 | 65%/68% | YFOTVX | CKI | OK: goal difference +1.26 backs CD Bala Azul (win/draw/lose 69%/23%/8%) | 0-0 (2 src) **LOSS** |
| 17:00 | Segunda Federacion | CD Xerez v CD Linares | CD Xerez Draw No Bet @1.22 | Home favourite, draw covered (41) | 1.43+1.08 | 68%/74% | HYFOTWX | CKIV | OK: goal difference +0.35 backs CD Xerez (win/draw/lose 45%/26%/28%) | 1-0 (2 src) **WIN** |
| 17:00 | 1. Liga | FC Zlin v Sparta Prague | Sparta Prague Draw No Bet @1.16 | Away favourite, draw covered (55) | 1.01+1.41 | 79%/81% | HYCFOTWX | KIV | OK: goal difference -0.40 backs Sparta Prague (win/draw/lose 27%/27%/46%) | 0-3 (2 src) **WIN** |
| 17:00 | HNL | HNK Hajduk Split v NK Rudes Zagreb | HNK Hajduk Split Draw No Bet @1.08 | Home favourite, draw covered (49) | 1.46+1.06 | 83%/86% | HYCFORTWX | KIV | OK: goal difference +0.40 backs HNK Hajduk Split (win/draw/lose 46%/26%/27%) | 4-1 (2 src) **WIN** |
| 17:00 | 1st Division | Pafos FC v Aris Limassol | Both Halves Under 1.5 - No @1.43 | A half with 2+ goals (63) | 1.45+1.63 | 65%/64% | HYFORTWX | CKIV | OK: 3.08 goals expected, so one half should have 2+ | 0-1 (2 src) **LOSS** |
| 17:00 | Serie A | Roma v Monza | Roma or Over 2.5 - Yes @1.08 | Home side or goals (94) | 2.36+1.25 | 86%/86% | HYEDFIORTWX | CKV | OK: 3.61 goals expected, selection needs goals | 4-0 (2 src) **WIN** |
| 17:00 | Superliga | Silkeborg IF v AGF Aarhus | AGF Aarhus Draw No Bet @1.36 | Away favourite, draw covered (40) | 1.15+1.51 | 66%/70% | HYCEDFORTWX | KIV | OK: goal difference -0.36 backs AGF Aarhus (win/draw/lose 29%/25%/46%) | 0-3 (2 src) **WIN** |
| 17:00 | Superliga | Spartak Trnava v AS Trencin | Spartak Trnava Draw No Bet @1.21 | Home favourite, draw covered (64) | 1.86+1.37 | 72%/77% | HYFORTWX | CKIV | OK: goal difference +0.49 backs Spartak Trnava (win/draw/lose 49%/23%/28%) | 1-0 (2 src) **WIN** |
| 17:15 | Tercera Federacion, Group 6 | Crevillente Deportivo v Atzeneta UE | Crevillente Deportivo Draw No Bet @1.5 | Home favourite, draw covered (58) | 1.61+1.19 | 60%/61% | HYFOTWX | CKIV | OK: goal difference +0.42 backs Crevillente Deportivo (win/draw/lose 47%/25%/28%) | 0-0 (2 src) **PUSH** |
| 17:15 | Primera Federacion | Real Aviles CF v CD Mirandes | Both Halves Under 1.5 - No @1.4 | A half with 2+ goals (89) | 2.02+1.61 | 69%/66% | YFOTWX | CKIV | OK: 3.62 goals expected, so one half should have 2+ | 0-3 (2 src) **WIN** |
| 17:30 | LaLiga 2 | Cadiz v Cordoba CF | Over 3 Goals @2.05 | High-scoring game (88) | 2.04+1.77 | 43%/46% | HYCEDFORTWX | KIV | OK: 3.80 goals expected, selection needs goals | 1-3 (2 src) **WIN** |
| 17:30 | LaLiga | Celta v Villarreal | Both Halves Under 1.5 - No @1.46 | A half with 2+ goals (63) | 1.64+1.45 | 65%/65% | HYEDFIORTWX | CKV | OK: 3.09 goals expected, so one half should have 2+ | 1-2 (2 src) **WIN** |
| 17:30 | Kategoria Superiore | KF Egnatia Rrogozhine v Af Elbasani | KF Egnatia Rrogozhine Draw No Bet @1.26 | Home favourite, draw covered (82) | 1.68+1.05 | 73%/74% | HYFOTWX | CKIV | OK: goal difference +0.63 backs KF Egnatia Rrogozhine (win/draw/lose 52%/24%/24%) | 2-1 (2 src) **WIN** |
| 17:30 | Pro League | Standard Liege v Club Brugge | Standard Liege +1 @2.0 | Home side stays close (70) | 1.23+1.81 | 51%/47% | HYEDFORTWX | CKIV | OK: Club Brugge favoured by 0.58 goals; the other side only needs the handicap | 3-1 (2 src) **WIN** |
| 18:00 | Liga Portugal | Gil Vicente Barcelos v Estoril Praia | Gil Vicente Barcelos Draw No Bet @1.31 | Home favourite, draw covered (88) | 1.74+1.06 | 72%/73% | HYEDFORTWX | CKIV | OK: goal difference +0.68 backs Gil Vicente Barcelos (win/draw/lose 53%/23%/23%) | 4-1 (2 src) **WIN** |
| 18:00 | Copa Santa Catarina | Joinville EC SC v CN Marcilio Dias SC | Joinville EC SC or Draw (1X) @1.36 | Model lean: result (2) | 1.79+1.58 | 68%/67% | HYFOTWX | CKIV | OK: goal difference +0.21 backs Joinville EC SC (win/draw/lose 43%/23%/34%) | 0-1 (SR) **LOSS** |
| 18:00 | Premier League | Jwaaya FC v Safa SC | BTTS - No @1.75 | One side may not score (68) | 1.31+1.11 | 51%/52% | HYFOTX | CKI | FLAG: BTTS No survived the AH pivot / each side expected 1.31 / 1.11 goals | 2-4 (SR) **LOSS** |
| 18:00 | Botola Pro D2 | Mouloudia Club of Oujda v Olympique Club de Safi | Mouloudia Club of Oujda to win @2.85 | Model lean: result (13) | 1.52+1.05 | 34%/32% | HFOTWX | YCKIV | OK: goal difference +0.47 backs Mouloudia Club of Oujda (win/draw/lose 48%/26%/26%) | 1-2 (2 src) **LOSS** |
| 18:00 | Superliga | Rapid Bucuresti 1923 v FC Botosani | FC Botosani +1 @1.87 | Away side stays close (43) | 1.62+0.84 | 52%/50% | HYCEDFORTWX | KIV | OK: Rapid Bucuresti 1923 favoured by 0.78 goals; the other side only needs the handicap | 5-0 (2 src) **LOSS** |
| 18:00 | Carioca, Serie B2 | Serra Macaense FC RJ v SE Belford Roxo RJ | Serra Macaense FC RJ or Draw (1X) @1.31 | Model lean: result (24) | 1.82+1.05 | 70%/69% | HYFOTWX | CKIV | OK: goal difference +0.77 backs Serra Macaense FC RJ (win/draw/lose 55%/23%/22%) | 2-2 (2 src) **WIN** |
| 18:00 | Challenge League | St Andrews FC v Vittoriosa Stars | Vittoriosa Stars Draw No Bet @1.75 | Away favourite, draw covered (62) | 1.16+1.63 | 54%/52% | HYFOTWX | CKIV | OK: goal difference -0.47 backs Vittoriosa Stars (win/draw/lose 27%/25%/48%) | 1-1 (2 src) **PUSH** |
| 18:15 | Sergipano, Serie A2 | AD Frei Paulistano SE v CS Maruinense SE | Both Halves Under 1.5 - No @1.37 | A half with 2+ goals (67) | 1.78+1.38 | 67%/67% | HYFOTWX | CKIV | OK: 3.16 goals expected, so one half should have 2+ | 0-1 (2 src) **LOSS** |
| 18:15 | Challenger Pro League | Sporting Hasselt v RFC Liege | RFC Liege +1 @1.66 | Away side stays close (87) | 1.87+1.36 | 58%/56% | YFOTX | CKI | OK: Sporting Hasselt favoured by 0.51 goals; the other side only needs the handicap | 5-1 (2 src) **LOSS** |
| 18:15 | Pro League | Union Gilloise v Gent | Union Gilloise to Win Either Half - Yes @1.27 | Home side to win a half (50) | 1.73+0.88 | 73%/73% | HYEDFORTWX | CKIV | OK: goal difference +0.85 backs Union Gilloise (win/draw/lose 58%/23%/19%) | 3-1 (2 src) **WIN** |
| 18:15 | Eliteserien | Viking FK v Vaalerenga IF | Viking FK or Over 2.5 - Yes @1.07 | Home side or goals (99) | 2.47+1.15 | 88%/87% | HYEDFORTX | CKIV | OK: 3.62 goals expected, selection needs goals | 7-2 (SR) **WIN** |
| 18:30 | Bundesliga | Borussia Dortmund v Bayer Leverkusen | Corners Over 8.5 @1.53 | Corner-heavy game (76) | 1.75+1.37 | 62%/62% | HYCKEDFIORTWX | V | OK: corner averages above the line | 1-2 (2 src) **LOSS** |
| 18:30 | 3. Liga | FC Ingolstadt 04 v Jahn Regensburg | Both Halves Under 1.5 - No @1.33 | A half with 2+ goals (59) | 1.52+1.52 | 73%/71% | HYFORTWX | CKIV | OK: 3.04 goals expected, so one half should have 2+ | 1-1 (2 src) **WIN** |
| 18:30 | Serie B | SS Arezzo v SC Pisa | SC Pisa Draw No Bet @1.4 | Away favourite, draw covered (48) | 0.95+1.29 | 66%/67% | HYEDFORTWX | CKIV | OK: goal difference -0.34 backs SC Pisa (win/draw/lose 27%/28%/45%) | 1-0 (2 src) **LOSS** |
| 19:00 | Super League | AEK Athens v PAOK | Both Halves Under 1.5 - No @1.55 | A half with 2+ goals (47) | 1.53+1.39 | 65%/62% | HYCEDFORTWX | KIV | OK: 2.92 goals expected, so one half should have 2+ | 3-2 (2 src) **WIN** |
| 19:00 | Premier League | AL Ansar SC v Tripoli AC | BTTS - Yes @2.05 | Model lean: both teams to score (16) | 1.53+1.34 | 46%/44% | HYFOTWX | CKIV | OK: each side expected 1.53 / 1.34 goals | 5-1 (2 src) **WIN** |
| 19:00 | CAF Champions League | AL Hilal (SDN) v Horoya AC | Horoya AC +0.5 @3.0 | Handicap on the away side the data backs (57) | 1.00+1.04 | 34%/31% | YFOTWX | CKIV | FLAG: thin edge: gd -0.04 and the price favours home; pivot to a side market on a near-level fixture (gd -0.04): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Horoya AC handicap, goal difference -0.04 | 0-0 (2 src) **WIN** |
| 19:00 | Division Profesional | Club Aurora v The Strongest | Both Halves Under 1.5 - No @1.32 | A half with 2+ goals (34) | 1.52+1.29 | 69%/69% | HYFOTWX | CKIV | OK: 2.81 goals expected, so one half should have 2+ | 2-1 (2 src) **WIN** |
| 19:00 | Brasileiro Serie A | Coritiba FC PR v CR Flamengo RJ | Coritiba FC PR +1 @1.72 | Home side stays close (43) | 1.06+1.83 | 58%/55% | HYEDFORTWX | CKIV | OK: CR Flamengo RJ favoured by 0.77 goals; the other side only needs the handicap | 2-2 (2 src) **WIN** |
| 19:00 | Brasileiro Serie A | EC Vitoria BA v Santos FC SP | Corners Over 8.5 @1.4 | Corner-heavy game (74) | 1.43+1.48 | 67%/66% | HYKEDFORTWX | CIV | OK: corner averages above the line | 2-3 (2 src) **WIN** |
| 19:00 | Pernambucano | Ibis PE v America PE | Both Halves Under 1.5 - No @1.45 | A half with 2+ goals (66) | 1.35+1.78 | 66%/63% | HYFOTWX | CKIV | OK: 3.13 goals expected, so one half should have 2+ | 2-1 (SR) **WIN** |
| 19:00 | Primera Divisio | Inter Club de Escaldes v CE Casa de Portugal | Inter Club de Escaldes Draw No Bet @1.07 | Home favourite, draw covered (6) | 1.85+1.58 | 79%/85% | HYFOTWX | CKIV | OK: goal difference +0.27 backs Inter Club de Escaldes (win/draw/lose 44%/22%/33%) | 1-1 (2 src) **PUSH** |
| 19:00 | Eredivisie | NEC Nijmegen v FC Twente Enschede | Over 3 Goals @1.57 | High-scoring game (92) | 1.39+2.48 | 62%/61% | HYEDFORTWX | CKIV | OK: 3.88 goals expected, selection needs goals | 0-1 (2 src) **LOSS** |
| 19:00 | CAF Confederations Cup | USM Alger v AS Real Bamako | BTTS - No @1.31 | One side may not score (68) | 1.27+1.22 | 66%/70% | YFOTWX | CKIV | FLAG: BTTS No survived the AH pivot / each side expected 1.27 / 1.22 goals | 1-0 (2 src) **WIN** |
| 19:15 | Ekstraklasa | Jagiellonia Bialystok v RKS Radomiak Radom | Jagiellonia Bialystok Draw No Bet @1.25 | Home favourite, draw covered (46) | 1.69+1.26 | 74%/75% | HYEDFORTWX | CKIV | OK: goal difference +0.43 backs Jagiellonia Bialystok (win/draw/lose 48%/23%/29%) | 2-1 (2 src) **WIN** |
| 19:30 | Primera Federacion | Real Murcia CF v UE Sant Andreu | Both Halves Under 1.5 - No @1.6 | A half with 2+ goals (9) | 1.24+1.35 | 58%/57% | HYCFOTWX | KIV | OK: 2.59 goals expected, so one half should have 2+ | 0-2 (2 src) **WIN** |
| 19:45 | Serie A | Como 1907 v Juventus | Both Halves Under 1.5 - No @1.49 | A half with 2+ goals (36) | 1.57+1.25 | 62%/64% | HYEDFORTWX | CKIV | OK: 2.82 goals expected, so one half should have 2+ | 3-0 (2 src) **WIN** |
| 19:45 | Ligue 1 | Lyon v Monaco | Lyon Draw No Bet @1.7 | Home favourite, draw covered (63) | 1.54+1.10 | 57%/56% | HYEDFORTWX | CKIV | OK: goal difference +0.44 backs Lyon (win/draw/lose 48%/25%/27%) | 1-3 (2 src) **LOSS** |
| 20:00 | Primera C | AD Berazategui v CS Barracas | AD Berazategui Draw No Bet @1.43 | Home favourite, draw covered (52) | 1.67+1.25 | 62%/63% | HYFOWX | CKITV | OK: goal difference +0.42 backs AD Berazategui (win/draw/lose 47%/24%/29%) | 2-1 (2 src) **WIN** |
| 20:00 | LaLiga 2 | Almeria v Sporting Gijon | Sporting Gijon +1 @1.84 | Away side stays close (83) | 1.60+1.08 | 53%/51% | HYCEDFORTWX | KIV | OK: Almeria favoured by 0.52 goals; the other side only needs the handicap | 1-0 (2 src) **PUSH** |
| 20:00 | Primera LPF | CA Rosario Central v CA Barracas Central | CA Barracas Central +1.5 @1.56 | Away side stays close (61) | 1.53+0.98 | 63%/60% | HYEDFORTWX | CKIV | OK: CA Rosario Central favoured by 0.55 goals; the other side only needs the handicap | 2-2 (SR) **WIN** |
| 20:00 | Primera B | CD Armenio v Arsenal de Sarandi | Arsenal de Sarandi +0.5 @1.36 | Handicap on the away side the data backs (74) | 0.92+1.01 | 67%/68% | HYFOTWX | CKIV | FLAG: pivot to a side market on a near-level fixture (gd -0.09): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Arsenal de Sarandi handicap, goal difference -0.09 | 0-0 (2 src) **WIN** |
| 20:00 | Primera C | Canuelas FC v Club Estrella Del Sur (Alejandro Korn) | Canuelas FC Draw No Bet @1.46 | Home favourite, draw covered (35) | 1.90+1.51 | 62%/62% | HYFOWX | CKITV | OK: goal difference +0.39 backs Canuelas FC (win/draw/lose 47%/22%/31%) | 1-0 (SR) **WIN** |
| 20:00 | Liga 2 | Club Ada Jaen v CDU San Martin | Club Ada Jaen Draw No Bet @1.32 | Home favourite, draw covered (71) | 1.30+0.81 | 68%/68% | HYFOTX | CKI | OK: goal difference +0.49 backs Club Ada Jaen (win/draw/lose 48%/29%/23%) | 1-0 (2 src) **WIN** |
| 20:00 | Torneo Federal A | Club Cipolletti v CA Sarmiento de la Banda | Club Cipolletti +0 @1.19 | Handicap on the home side the data backs (97) | 1.53+0.68 | 80%/79% | HYFOWX | CKIV | OK: pivot from Under/BTTS-No to Club Cipolletti handicap, goal difference +0.85 | 4-0 (2 src) **WIN** |
| 20:00 | Primera B | Deportivo Camioneros v CA Talleres de Remedios | Deportivo Camioneros Draw No Bet @1.71 | Home favourite, draw covered (48) | 1.70+1.29 | 57%/55% | HYFOTWX | CKIV | OK: goal difference +0.41 backs Deportivo Camioneros (win/draw/lose 47%/24%/29%) | 1-0 (2 src) **WIN** |
| 20:00 | Premier League | Dunbeholden FC v Racing United FC | Racing United FC +0.5 @1.34 | Handicap on the away side the data backs (57) | 1.05+1.31 | 69%/70% | HYFOTWX | CKIV | OK: pivot from Under/BTTS-No to Racing United FC handicap, goal difference -0.26 | 2-2 (2 src) **WIN** |
| 20:00 | Premier League | Humble Lions FC v Montego Bay United | Montego Bay United win to nil - Yes @1.75 | Away win without conceding (79) | 0.56+2.19 | 47%/52% | HYFOTWX | CKIV | OK: goal difference -1.63 backs Montego Bay United (win/draw/lose 8%/17%/75%) | 1-5 (2 src) **LOSS** |
| 20:00 | Taca Fares Lopes | Icasa CE v Ceara SC CE | Icasa CE Draw No Bet @1.12 | Home favourite, draw covered (79) | 2.11+1.42 | 79%/81% | HFOWX | YCKITV | OK: goal difference +0.69 backs Icasa CE (win/draw/lose 54%/21%/26%) | 1-0 (BE) **WIN** |
| 20:00 | LaLiga | Real Sociedad v Sevilla | BTTS - Yes @1.64 | Both teams to score (58) | 1.43+1.26 | 57%/58% | HYEDFORTWX | CKIV | OK: each side expected 1.43 / 1.26 goals | 2-4 (2 src) **WIN** |
| 20:00 | Liga 1 | Sport Huancayo v Universitario de Deportes | Universitario de Deportes +1.5 @1.32 | Away side stays close (69) | 1.96+1.42 | 70%/71% | HYFOTWX | CKIV | OK: Sport Huancayo favoured by 0.54 goals; the other side only needs the handicap | 0-0 (2 src) **WIN** |
| 20:00 | Botola Pro D1 | Union Touarga v Kawkab Athletic Club of Marrakech | Kawkab Athletic Club of Marrakech +0.5 @1.49 | Handicap on the away side the data backs (98) | 0.46+1.28 | 62%/63% | HYFOTWX | CKIV | OK: pivot from Under/BTTS-No to Kawkab Athletic Club of Marrakech handicap, goal difference -0.82 | 2-0 (2 src) **LOSS** |
| 20:30 | Division de Honor | Cerro Porteno v Club Guarani Asuncion | Club Guarani Asuncion Draw No Bet @2.95 | Away favourite, draw covered (80) | 0.97+1.51 | 36%/31% | HYFORTWX | CKIV | OK: goal difference -0.54 backs Club Guarani Asuncion (win/draw/lose 24%/26%/50%) | 0-2 (2 src) **WIN** |
| 20:30 | Liga Portugal | Porto v Sporting | Both Halves Under 1.5 - No @1.52 | A half with 2+ goals (36) | 1.54+1.29 | 62%/63% | HYEDFORTWX | CKIV | OK: 2.82 goals expected, so one half should have 2+ | 2-0 (SR) **WIN** |
| 21:00 | Primera Division | CD Universidad Catolica v Huachipato | CD Universidad Catolica Draw No Bet @1.17 | Home favourite, draw covered (28) | 1.32+1.02 | 75%/79% | HYFORTWX | CKIV | OK: goal difference +0.30 backs CD Universidad Catolica (win/draw/lose 44%/28%/29%) | 2-1 (2 src) **WIN** |
| 21:00 | Primera Division | Deportes Concepcion v Universidad de Chile | Universidad de Chile Draw No Bet @1.38 | Away favourite, draw covered (90) | 0.91+1.53 | 62%/67% | HYFORTWX | CKIV | OK: goal difference -0.62 backs Universidad de Chile (win/draw/lose 23%/26%/52%) | 1-5 (2 src) **WIN** |
| 21:15 | Division Profesional | Club Bolivar v Always Ready | Both Halves Under 1.5 - No @1.32 | A half with 2+ goals (54) | 1.34+1.64 | 71%/69% | HYFOTWX | CKIV | OK: 2.99 goals expected, so one half should have 2+ | 2-2 (2 src) **WIN** |
| 21:30 | Brasileiro Serie A | Mirassol FC SP v CA Paranaense PR | Over 2.5 Goals @2.05 | High-scoring game (74) | 1.70+1.82 | 51%/46% | HYFORTWX | CKIV | OK: 3.52 goals expected, selection needs goals | 3-0 (SR) **WIN** |
| 21:30 | Brasileiro Serie A | SC Corinthians SP v Gremio FB Porto Alegrense RS | SC Corinthians SP Draw No Bet @1.26 | Home favourite, draw covered (55) | 1.49+1.07 | 73%/75% | HYEDFORTWX | CKIV | OK: goal difference +0.42 backs SC Corinthians SP (win/draw/lose 47%/26%/27%) | 3-1 (2 src) **WIN** |
| 21:30 | Brasileiro Serie A | SC Internacional RS v Red Bull Bragantino SP | Corners Over 10.5 @1.49 | Corner-heavy game (97) | 1.54+1.31 | 62%/62% | HYKEDFORTWX | CIV | OK: corner averages above the line | 1-0 (2 src) **WIN** |
| 22:00 | Liga de Ascenso | Municipal Grecia v AD Sarchi | BTTS - Yes @1.62 | Both teams to score (21) | 1.52+1.33 | 56%/56% | HYFOTWX | CKIV | OK: each side expected 1.52 / 1.33 goals | not finished / unresolved |
| 22:30 | Brasileiro Serie A | Atletico Mineiro MG v CR Vasco da Gama RJ | Corners Over 9.5 @1.57 | Corner-heavy game (93) | 1.12+1.34 | 60%/59% | HYKEDFORTWX | CIV | OK: corner averages above the line | 0-2 (SR) **WIN** |
| 22:30 | Primera Division | Deportivo Tachira v Carabobo FC | Deportivo Tachira or Draw (1X) @1.26 | Model lean: result (4) | 1.86+1.64 | 71%/72% | HYCFOTWX | KIV | OK: goal difference +0.22 backs Deportivo Tachira (win/draw/lose 43%/22%/34%) | 2-1 (BE) **WIN** |
| 23:00 | Torneo Federal A | Club Olimpo v Douglas Haig | Douglas Haig +0.5 @1.84 | Handicap on the away side the data backs (21) | 1.03+1.16 | 54%/51% | HYFOWX | CKITV | FLAG: thin edge: gd -0.13 and the price favours home; pivot to a side market on a near-level fixture (gd -0.13): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Douglas Haig handicap, goal difference -0.13 | not finished / unresolved |
| 23:00 | Division de Honor | Libertad Asuncion v CS 2 de Mayo | CS 2 de Mayo +1 @1.72 | Away side stays close (57) | 1.39+0.83 | 58%/54% | HYFORTWX | CKIV | OK: Libertad Asuncion favoured by 0.56 goals; the other side only needs the handicap | not finished / unresolved |
| 23:00 | Division de Honor | Sportivo San Lorenzo v Sportivo Ameliano | Sportivo San Lorenzo Draw No Bet @2.6 | Home favourite, draw covered (57) | 1.48+1.07 | 39%/36% | HYFORTWX | CKIV | OK: goal difference +0.41 backs Sportivo San Lorenzo (win/draw/lose 46%/26%/27%) | not finished / unresolved |
| 23:30 | Primera Division | Audax Italiano v CD Palestino | Audax Italiano +0.5 @1.43 | Handicap on the home side the data backs (50) | 1.13+0.99 | 67%/65% | HYFORTWX | CKIV | FLAG: pivot to a side market on a near-level fixture (gd +0.14): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Audax Italiano handicap, goal difference +0.14 | not finished / unresolved |
| 23:30 | Division Profesional | Blooming Santa Cruz v San Antonio Bulo Bulo | Blooming Santa Cruz Draw No Bet @1.22 | Home favourite, draw covered (62) | 1.70+1.22 | 74%/76% | HYFOTWX | CKIV | OK: goal difference +0.48 backs Blooming Santa Cruz (win/draw/lose 49%/24%/27%) | not finished / unresolved |
| 23:30 | Primera LPF | Boca Juniors v Gimnasia y Esgrima La Plata | Boca Juniors Draw No Bet @1.13 | Home favourite, draw covered (26) | 1.46+1.14 | 78%/82% | HYCEDFORWX | KITV | OK: goal difference +0.32 backs Boca Juniors (win/draw/lose 45%/25%/30%) | not finished / unresolved |
| 23:30 | Primera Division | CD Everton Vina del Mar v CD O'Higgins | Both Halves Under 1.5 - No @1.41 | A half with 2+ goals (35) | 1.50+1.32 | 66%/65% | HYCFORTWX | KIV | OK: 2.82 goals expected, so one half should have 2+ | not finished / unresolved |
| 23:30 | Primera Division | Deportes Union La Calera v Universidad de Concepcion | Universidad de Concepcion +1.5 @1.34 | Away side stays close (46) | 1.77+0.99 | 69%/70% | HYFORTWX | CKIV | OK: Deportes Union La Calera favoured by 0.78 goals; the other side only needs the handicap | not finished / unresolved |
| 23:30 | Liga DIMAYOR | Independiente Medellin v CD Once Caldas | Independiente Medellin Draw No Bet @1.55 | Home favourite, draw covered (21) | 1.49+1.21 | 59%/60% | HYFOTWX | CKIV | OK: goal difference +0.28 backs Independiente Medellin (win/draw/lose 44%/26%/31%) | not finished / unresolved |
| 23:30 | Primera Division | Nublense v Cobresal | Both Halves Under 1.5 - No @1.35 | A half with 2+ goals (61) | 1.42+1.63 | 67%/68% | HYFORTWX | CKIV | OK: 3.05 goals expected, so one half should have 2+ | not finished / unresolved |

### 3.1 Full evidence trail for the Top 20 standing slip and every flagged selection

**FK Termez Surkhon v Lokomotiv Tashkent** (Superliga, 09:00 UTC) - Lokomotiv Tashkent Draw No Bet @2.15 - story AWAY_DNB (Away favourite, draw covered), strength 20 pct, band Lean
- Rationale (engine): FK Termez Surkhon v Lokomotiv Tashkent: Lokomotiv Tashkent Draw No Bet (2.15). Away favourite, draw covered. Lokomotiv Tashkent win chance 42% against 28% for FK Termez Surkhon, with a 29% draw risk the stake is refunded on. FK Termez Surkhon: 11th in the table (20 scored, 29 conceded in 28), last five DDDDD, at home 0.71 scored and 1 conceded per game, 6 clean sheets in 14. Lokomotiv Tashkent: 5th in the table (46 scored, 35 conceded in 28), last five WWWLD, away 1.64 scored and 1.5 conceded per game, 4 clean sheets in 24. Head to head averages 2.4 goals, FK Termez Surkhon winning 25% of meetings. Head to head: 8 meetings averaging 2.38 goals pull the total 2.02 -> 2.12. Form direction favours Lokomotiv Tashkent (last-5 points 10 v 5). Our blended chance is 45% against 42% implied by the price.
- Key data: Expected goals: 0.93 + 1.2 = 2.12; Win / draw / lose: 28% / 29% / 42%; First-half share: 46%; Recent games over 2.5: 30%; Both scored (recent): 40%; Corners per game: 9.2 (weaker side 8.7); Head to head goals: 2.38 per game; Bookings per game: 3.8 expected (league 3.5); Weather: rain 0 mm, wind 5 km/h, 19 C; Adjusted for: Head to head: 8 meetings averaging 2.38 goals pull the total 2.02 -> 2.12
- Caveats: altitude 384.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/google_ai; no football-data match
- Check: FLAG: thin edge: gd -0.27 and the price favours home / goal difference -0.27 backs Lokomotiv Tashkent (win/draw/lose 28%/29%/42%)
- Runner-up story market: none; result: 0-2 (2 src) **WIN**

**Ispe FC v Chinland FC** (National League, 09:00 UTC) - BTTS - Yes @1.22 - story BTTS_YES (Both teams to score), strength 99 pct, band Strong - **Top 20 leg**
- Rationale (engine): Ispe FC v Chinland FC: BTTS - Yes (1.22). Both teams to score. Both teams scored in 95% of last games. Ispe FC: 7th in the table (13 scored, 15 conceded in 6), last five LWWDL, at home 2 scored and 2.33 conceded per game, 0 clean sheets in 4. Chinland FC: 11th in the table (11 scored, 15 conceded in 7), last five LLWLD, away 0.5 scored and 1 conceded per game, 0 clean sheets in 6. Head to head averages 4.2 goals, Ispe FC winning 50% of meetings. Head to head: 4 meetings averaging 4.25 goals pull the total 4.09 -> 4.12. Our blended chance is 73% against 74% implied by the price.
- Key data: Expected goals: 2.05 + 2.07 = 4.12; Win / draw / lose: 39% / 20% / 40%; First-half share: 45%; Recent games over 2.5: 90%; Both scored (recent): 95%; Corners per game: 12.4 (weaker side 12.2); Head to head goals: 4.25 per game; Bookings per game: 2.7 expected (league 2.6); Weather: rain 0 mm, wind 10 km/h, 32 C; Adjusted for: Head to head: 4 meetings averaging 4.25 goals pull the total 4.09 -> 4.12
- Caveats: altitude 12.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: OK: each side expected 2.05 / 2.07 goals
- Runner-up story market: none; result: 2-1 (2 src) **WIN**

**USC Paloma Hamburg v Ht 16 Hamburg** (Oberliga Hamburg, 09:45 UTC) - Over 2.5 Goals @1.19 - story GOALS_HIGH (High-scoring game), strength 100 pct, band Strong - **Top 20 leg**
- Rationale (engine): USC Paloma Hamburg v Ht 16 Hamburg: Over 2.5 Goals (1.19). High-scoring game. Expected goals USC Paloma Hamburg 2.17 + Ht 16 Hamburg 2.29 = 4.45. USC Paloma Hamburg: 1st in the table (48 scored, 27 conceded in 17), last five WWWWW, at home 2.5 scored and 2 conceded per game. Ht 16 Hamburg: 3rd in the table (45 scored, 25 conceded in 17), last five WWWLW, away 2.22 scored and 1.44 conceded per game. Head to head averages 2.3 goals, USC Paloma Hamburg winning 33% of meetings. Last games clearing 2.5 goals: 85%. League over 2.5 rate 82%. Head to head averages 2.33 goals. Our blended chance is 76% against 77% implied by the price.
- Key data: Expected goals: 2.17 + 2.29 = 4.45; Win / draw / lose: 38% / 20% / 42%; First-half share: 44%; Recent games over 2.5: 85%; Both scored (recent): 75%; Head to head goals: 2.33 per game; Weather: rain 0 mm, wind 17 km/h, -2 C
- Caveats: altitude 8.0 m
- Sources used: H2H, form/last-N, odds, standings, weather, xG; present but unused: congestion, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: OK: 4.45 goals expected, selection needs goals
- Runner-up story market: none; result: 1-3 (2 src) **WIN**

**12 Bingol Spor v Ankara Demirspor** (2. Lig, 10:00 UTC) - BTTS - No @2.15 - story LEAN_BTTS (Model lean: both teams to score), strength 19 pct, band Lean
- Rationale (engine): 12 Bingol Spor v Ankara Demirspor: BTTS - No (2.15). Model lean: both teams to score. Expected goals 12 Bingol Spor 0.95 + Ankara Demirspor 1.10 = 2.05. 12 Bingol Spor: 11th in the table (13 scored, 15 conceded in 13), last five WLLLW, at home 0.67 scored and 1 conceded per game, 1 clean sheets in 2. Ankara Demirspor: 7th in the table (29 scored, 18 conceded in 12), last five LWLDL, away 1.67 scored and 1.17 conceded per game, 2 clean sheets in 8. Weather: rain 4.8 mm forecast, expected goals x0.97. Goal model gives both sides scoring a 41% chance. Our blended chance is 45% against 42% implied by the price.
- Key data: Expected goals: 0.95 + 1.1 = 2.05; Win / draw / lose: 31% / 30% / 39%; First-half share: 49%; Recent games over 2.5: 50%; Both scored (recent): 50%; Corners per game: 9.4 (weaker side 8.8); Bookings per game: 3.4 expected (league 4.8); Weather: rain 4.8 mm, wind 4 km/h, 7 C; Adjusted for: Weather: rain 4.8 mm forecast, expected goals x0.97
- Caveats: altitude 1135.0 m; bad weather forecast (rain 4.8 mm)
- Sources used: cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/google_ai; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 0.95 / 1.10 goals
- Runner-up story market: none; result: 1-5 (2 src) **LOSS**

**CR Granada v Atletico Mancha Real** (Tercera Federacion, Group 9, 10:00 UTC) - Under 2.5 Goals @1.78 - story GOALS_LOW (Low-scoring game), strength 50 pct, band Medium
- Rationale (engine): CR Granada v Atletico Mancha Real: Under 2.5 Goals (1.78). Low-scoring game. Expected goals CR Granada 1.36 + Atletico Mancha Real 0.63 = 1.98. CR Granada: 11th in the table (12 scored, 9 conceded in 12), last five LWDDD, at home 1.67 scored and 0.5 conceded per game, 1 clean sheets in 4. Atletico Mancha Real: 15th in the table (8 scored, 18 conceded in 12), last five LDDLD, away 0.33 scored and 1.33 conceded per game, 1 clean sheets in 3. Head to head averages 2.5 goals, CR Granada winning 50% of meetings. Head to head: 8 meetings averaging 2.50 goals pull the total 1.78 -> 1.98. Last games clearing 2.5 goals: 35%. League over 2.5 rate 43%. Head to head averages 2.50 goals. Our blended chance is 50% against 51% implied by the price.
- Key data: Expected goals: 1.36 + 0.63 = 1.98; Win / draw / lose: 55% / 28% / 17%; First-half share: 45%; Recent games over 2.5: 35%; Both scored (recent): 40%; Corners per game: 8 (weaker side 6); Head to head goals: 2.5 per game; Bookings per game: 3 expected (league 5.6); Weather: rain 0 mm, wind 3 km/h, 8 C; Adjusted for: Head to head: 8 meetings averaging 2.50 goals pull the total 1.78 -> 1.98
- Caveats: altitude 739.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 1.98 goals expected, selection is the Under
- Runner-up story market: none; result: 0-0 (2 src) **WIN**

**Diyarbekirspor AS v Kirsehir Belediye Spor** (3. Lig, 10:00 UTC) - Over 3.5 Goals @2.2 - story GOALS_HIGH (High-scoring game), strength 50 pct, band Medium
- Rationale (engine): Diyarbekirspor AS v Kirsehir Belediye Spor: Over 3.5 Goals (2.20). High-scoring game. Expected goals Diyarbekirspor AS 1.63 + Kirsehir Belediye Spor 1.57 = 3.20. Diyarbekirspor AS: 11th in the table (15 scored, 18 conceded in 13), last five WWWLW, at home 1.83 scored and 1 conceded per game. Kirsehir Belediye Spor: 9th in the table (34 scored, 18 conceded in 13), last five WLLWD, away 2.67 scored and 1.5 conceded per game. Head to head averages 2 goals, Diyarbekirspor AS winning 17% of meetings. Weather: rain 8.5 mm forecast, expected goals x0.97. Head to head: 6 meetings averaging 2.00 goals pull the total 3.56 -> 3.20. Last games clearing 2.5 goals: 70%. League over 2.5 rate 58%. Head to head averages 2.00 goals. Our blended chance is 40% against 42% implied by the price.
- Key data: Expected goals: 1.63 + 1.57 = 3.2; Win / draw / lose: 40% / 23% / 37%; First-half share: 42%; Recent games over 2.5: 70%; Both scored (recent): 65%; Corners per game: 9 (weaker side 9); Head to head goals: 2 per game; Weather: rain 8.5 mm, wind 3 km/h, 8 C; Adjusted for: Weather: rain 8.5 mm forecast, expected goals x0.97; Head to head: 6 meetings averaging 2.00 goals pull the total 3.56 -> 3.20
- Caveats: altitude 765.0 m; bad weather forecast (rain 8.5 mm)
- Sources used: H2H, form/last-N, odds, standings, weather, xG; present but unused: congestion, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Over 3.5 selected with expected total 3.20 below the line / 3.20 goals expected, selection needs goals
- Runner-up story market: none; result: 3-1 (2 src) **WIN**

**Osmaniyespor FK v Silifke Belediyespor** (3. Lig, 10:00 UTC) - Over 3.5 Goals @2.1 - story GOALS_HIGH (High-scoring game), strength 72 pct, band Medium
- Rationale (engine): Osmaniyespor FK v Silifke Belediyespor: Over 3.5 Goals (2.10). High-scoring game. Expected goals Osmaniyespor FK 2.20 + Silifke Belediyespor 1.27 = 3.47. Osmaniyespor FK: 10th in the table (22 scored, 24 conceded in 13), last five WLWDW, at home 2.17 scored and 1.17 conceded per game. Silifke Belediyespor: 15th in the table (13 scored, 26 conceded in 13), last five WWDLL, away 1 scored and 2.83 conceded per game, 0 clean sheets in 5. Head to head averages 1 goals, Osmaniyespor FK winning 0% of meetings. Last games clearing 2.5 goals: 70%. League over 2.5 rate 58%. Head to head averages 1.00 goals. Our blended chance is 44% against 44% implied by the price.
- Key data: Expected goals: 2.2 + 1.27 = 3.47; Win / draw / lose: 58% / 20% / 21%; First-half share: 40%; Recent games over 2.5: 70%; Both scored (recent): 50%; Corners per game: 9 (weaker side 9); Head to head goals: 1 per game; Weather: rain 0 mm, wind 15 km/h, 18 C
- Caveats: altitude 121.0 m
- Sources used: H2H, form/last-N, odds, standings, weather, xG; present but unused: cards/discipline, congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Over 3.5 selected with expected total 3.47 below the line / 3.47 goals expected, selection needs goals
- Runner-up story market: Osmaniyespor FK to win; result: 3-2 (2 src) **WIN**

**Corum FK v Kocaelispor** (Super Lig, 10:30 UTC) - Kocaelispor Draw No Bet @2.55 - story AWAY_DNB (Away favourite, draw covered), strength 58 pct, band Medium
- Rationale (engine): Corum FK v Kocaelispor: Kocaelispor Draw No Bet (2.55). Away favourite, draw covered. Kocaelispor win chance 47% against 29% for Corum FK, with a 24% draw risk the stake is refunded on. Corum FK: 11th in the table (23 scored, 25 conceded in 12), last five LLWLW, at home 1.2 scored and 1.8 conceded per game, 2 clean sheets in 12. Kocaelispor: 8th in the table (15 scored, 11 conceded in 12), last five DWDWW, away 1.17 scored and 1.17 conceded per game, 5 clean sheets in 12. Head to head averages 2.4 goals, Corum FK winning 25% of meetings. Head to head: 8 meetings averaging 2.38 goals pull the total 3.09 -> 2.88. Form direction favours Kocaelispor (last-5 points 11 v 6). Elo ratings (football-data): home 1506 v away 1489, implied win 48% / draw 25% / loss 27% (weight 14%; goal difference +0.46 from Elo, -0.56 from the goal models). Our blended chance is 38% against 38% implied by the price.
- Key data: Expected goals: 1.23 + 1.65 = 2.88; Win / draw / lose: 29% / 24% / 47%; First-half share: 42%; Recent games over 2.5: 70%; Both scored (recent): 50%; Corners per game: 9.1 (weaker side 8.6); Head to head goals: 2.38 per game; Elo ratings (football-data): home 1506 v away 1489, implied win 48% / draw 25% / loss 27% (weight 14%; goal difference +0.46 from Elo, -0.56 from the goal models); Bookings per game: 3.8 expected (league 4.2); Weather: rain 0 mm, wind 15 km/h, 10 C; Adjusted for: Head to head: 8 meetings averaging 2.38 goals pull the total 3.09 -> 2.88
- Caveats: altitude 756.0 m
- Sources used: H2H, cards/discipline, football-data Elo, football-data rates, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; football-data Elo 1506.3 v 1488.6
- Check: FLAG: Elo (1506 v 1489, +60 home) backs home, selection backs away / goal difference -0.42 backs Kocaelispor (win/draw/lose 29%/24%/47%)
- Runner-up story market: Both Halves Under 1.5 - No; result: 0-1 (2 src) **WIN**

**Hellas Syrou v AE Larissa FC** (Super League 2, 10:30 UTC) - BTTS - No @1.85 - story BTTS_NO (One side may not score), strength 68 pct, band Medium
- Rationale (engine): Hellas Syrou v AE Larissa FC: BTTS - No (1.85). One side may not score. Both teams scored in 35% of last games. Hellas Syrou: 7th in the table (18 scored, 11 conceded in 12), last five LWWWL, at home 1.33 scored and 0.5 conceded per game, 6 clean sheets in 10. AE Larissa FC: 2nd in the table (17 scored, 7 conceded in 12), last five WDWWW, away 2 scored and 0.8 conceded per game, 6 clean sheets in 12. Our blended chance is 48% against 49% implied by the price.
- Key data: Expected goals: 0.95 + 1.17 = 2.12; Win / draw / lose: 30% / 30% / 41%; First-half share: 40%; Recent games over 2.5: 35%; Both scored (recent): 35%; Corners per game: 7.3 (weaker side 5.8); Bookings per game: 5.1 expected (league 4.9)
- Sources used: cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/google_ai; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 0.95 / 1.17 goals
- Runner-up story market: AE Larissa FC Draw No Bet; result: 3-0 (2 src) **WIN**

**SC Torrevieja CF v FC Jove Espanol San Vicente** (Tercera Federacion, Group 6, 10:30 UTC) - BTTS - No @1.76 - story LEAN_BTTS (Model lean: both teams to score), strength 4 pct, band Lean
- Rationale (engine): SC Torrevieja CF v FC Jove Espanol San Vicente: BTTS - No (1.76). Model lean: both teams to score. Expected goals SC Torrevieja CF 1.26 + FC Jove Espanol San Vicente 1.15 = 2.41. SC Torrevieja CF: 17th in the table (10 scored, 18 conceded in 12), last five DDLLD, at home 1 scored and 1.17 conceded per game, 4 clean sheets in 11. FC Jove Espanol San Vicente: 15th in the table (13 scored, 20 conceded in 12), last five DLLWD, away 1.17 scored and 2.17 conceded per game, 0 clean sheets in 8. Goal model gives both sides scoring a 49% chance. Our blended chance is 50% against 51% implied by the price.
- Key data: Expected goals: 1.26 + 1.15 = 2.41; Win / draw / lose: 39% / 28% / 33%; First-half share: 45%; Recent games over 2.5: 45%; Both scored (recent): 60%; Corners per game: 7.2 (weaker side 6); Bookings per game: 7.9 expected (league 6.8)
- Sources used: cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 1.26 / 1.15 goals
- Runner-up story market: none; result: 3-1 (2 src) **LOSS**

**Shabana FC v Ulinzi Stars FC** (Premier League, 10:30 UTC) - Ulinzi Stars FC +0.5 @1.55 - story AWAY_AH (Handicap on the away side the data backs), strength 36 pct, band Lean
- Rationale (engine): Shabana FC v Ulinzi Stars FC: Ulinzi Stars FC +0.5 (1.55). Handicap on the away side the data backs. Expected goals Shabana FC 0.97 + Ulinzi Stars FC 1.09 = 2.05. Shabana FC: 11th in the table (7 scored, 8 conceded in 8), last five LLWLD, at home 0.25 scored and 0.75 conceded per game, 3 clean sheets in 8. Ulinzi Stars FC: 12th in the table (7 scored, 9 conceded in 9), last five DDDDW, away 1 scored and 1.25 conceded per game, 2 clean sheets in 9. Head to head averages 2 goals, Shabana FC winning 17% of meetings. Head to head: 6 meetings averaging 2.00 goals pull the total 2.07 -> 2.05. Last games clearing 2.5 goals: 25%. League over 2.5 rate 39%. Head to head averages 2.00 goals. Our blended chance is 62% against 60% implied by the price.
- Key data: Expected goals: 0.97 + 1.09 = 2.05; Win / draw / lose: 32% / 30% / 38%; First-half share: 45%; Recent games over 2.5: 25%; Both scored (recent): 50%; Corners per game: 9.6 (weaker side 9.5); Head to head goals: 2 per game; Bookings per game: 3.1 expected (league 3.2); Adjusted for: Head to head: 6 meetings averaging 2.00 goals pull the total 2.07 -> 2.05
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.12 and the price favours home; pivot to a side market on a near-level fixture (gd -0.12): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Ulinzi Stars FC handicap, goal difference -0.12
- Runner-up story market: none; result: 2-1 (2 src) **LOSS**

**UD Castellonense v Elche Ilicitano CF** (Segunda Federacion, 10:45 UTC) - Over 3.5 Goals @2.2 - story GOALS_HIGH (High-scoring game), strength 70 pct, band Medium
- Rationale (engine): UD Castellonense v Elche Ilicitano CF: Over 3.5 Goals (2.20). High-scoring game. Expected goals UD Castellonense 1.95 + Elche Ilicitano CF 1.50 = 3.45. UD Castellonense: 7th in the table (20 scored, 15 conceded in 12), last five DDDLD, at home 1.83 scored and 1.17 conceded per game, 4 clean sheets in 10. Elche Ilicitano CF: 15th in the table (15 scored, 25 conceded in 12), last five DLWDL, away 0.83 scored and 1.67 conceded per game, 1 clean sheets in 11. Head to head averages 4.5 goals, UD Castellonense winning 50% of meetings. Last games clearing 2.5 goals: 70%. League over 2.5 rate 51%. Head to head averages 4.50 goals. Our blended chance is 41% against 42% implied by the price.
- Key data: Expected goals: 1.95 + 1.5 = 3.45; Win / draw / lose: 48% / 22% / 30%; First-half share: 40%; Recent games over 2.5: 70%; Both scored (recent): 65%; Corners per game: 8.2 (weaker side 7.6); Head to head goals: 4.5 per game; Bookings per game: 6.9 expected (league 6)
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/google_ai; no football-data match
- Check: FLAG: Over 3.5 selected with expected total 3.45 below the line / 3.45 goals expected, selection needs goals
- Runner-up story market: UD Castellonense Draw No Bet; result: 1-0 (2 src) **LOSS**

**CD Ibiza Islas Pitiusas v CD Llosetense** (Tercera Federacion, Group 11, 11:00 UTC) - BTTS - No @1.64 - story BTTS_NO (One side may not score), strength 98 pct, band Strong - **Top 20 leg**
- Rationale (engine): CD Ibiza Islas Pitiusas v CD Llosetense: BTTS - No (1.64). One side may not score. Both teams scored in 15% of last games. CD Ibiza Islas Pitiusas: 3rd in the table (17 scored, 4 conceded in 12), last five LDWWD, at home 1.33 scored and 0.33 conceded per game, 0 clean sheets in 1. CD Llosetense: 9th in the table (12 scored, 12 conceded in 12), last five WLWWL, away 0.67 scored and 1.33 conceded per game, 3 clean sheets in 5. Head to head averages 1.7 goals, CD Ibiza Islas Pitiusas winning 67% of meetings. Head to head: 6 meetings averaging 1.67 goals pull the total 1.51 -> 1.55. Our blended chance is 55% against 55% implied by the price.
- Key data: Expected goals: 0.87 + 0.68 = 1.55; Win / draw / lose: 38% / 36% / 27%; First-half share: 45%; Recent games over 2.5: 30%; Both scored (recent): 15%; Corners per game: 6.5 (weaker side 3); Head to head goals: 1.67 per game; Bookings per game: 1 expected (league 5.7); Weather: rain 0 mm, wind 7 km/h, 17 C; Adjusted for: Head to head: 6 meetings averaging 1.67 goals pull the total 1.51 -> 1.55
- Caveats: altitude 31.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 0.87 / 0.68 goals
- Runner-up story market: none; result: 0-0 (2 src) **WIN**

**CF Pobla de Mafumet v FE Grama** (Tercera Federacion, Group 5, 11:00 UTC) - Under 3.5 Goals @1.24 - story GOALS_LOW (Low-scoring game), strength 24 pct, band Lean
- Rationale (engine): CF Pobla de Mafumet v FE Grama: Under 3.5 Goals (1.24). Low-scoring game. Expected goals CF Pobla de Mafumet 0.95 + FE Grama 1.19 = 2.14. CF Pobla de Mafumet: 5th in the table (18 scored, 15 conceded in 12), last five WWLLW, at home 1.5 scored and 1 conceded per game, 2 clean sheets in 8. FE Grama: 6th in the table (16 scored, 6 conceded in 12), last five WWDDL, away 1.83 scored and 0.5 conceded per game, 5 clean sheets in 11. Head to head averages 1.9 goals, CF Pobla de Mafumet winning 50% of meetings. Head to head: 8 meetings averaging 1.88 goals pull the total 2.25 -> 2.14. Last games clearing 2.5 goals: 45%. League over 2.5 rate 47%. Head to head averages 1.88 goals. Our blended chance is 75% against 74% implied by the price.
- Key data: Expected goals: 0.95 + 1.19 = 2.14; Win / draw / lose: 29% / 29% / 41%; First-half share: 45%; Recent games over 2.5: 45%; Both scored (recent): 40%; Corners per game: 7.9 (weaker side 7.8); Head to head goals: 1.88 per game; Bookings per game: 6.8 expected (league 6.2); Weather: rain 0 mm, wind 6 km/h, 15 C; Adjusted for: Head to head: 8 meetings averaging 1.88 goals pull the total 2.25 -> 2.14
- Caveats: altitude 98.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 2.14 goals expected, selection is the Under
- Runner-up story market: FE Grama Draw No Bet; result: 1-1 (2 src) **WIN**

**FC Kryvbas Kriviy Rih v Veres Rivne** (Premier League, 11:00 UTC) - Veres Rivne +0.5 @1.62 - story AWAY_AH (Handicap on the away side the data backs), strength 57 pct, band Medium
- Rationale (engine): FC Kryvbas Kriviy Rih v Veres Rivne: Veres Rivne +0.5 (1.62). Handicap on the away side the data backs. Both teams scored in 35% of last games. FC Kryvbas Kriviy Rih: 16th in the table (8 scored, 18 conceded in 11), last five LDDLW, at home 0.67 scored and 2.33 conceded per game, 1 clean sheets in 11. Veres Rivne: 14th in the table (8 scored, 21 conceded in 13), last five LLLWL, away 0.33 scored and 1 conceded per game, 2 clean sheets in 13. Head to head averages 2.8 goals, FC Kryvbas Kriviy Rih winning 62% of meetings. Head to head: 8 meetings averaging 2.75 goals pull the total 2.43 -> 2.52. Veres Rivne are the side the data backs: expected goals 1.25 v 1.27 (difference +0.02); handicap +0.5 still clears by 0.52. Our blended chance is 60% against 58% implied by the price.
- Key data: Expected goals: 1.25 + 1.27 = 2.52; Win / draw / lose: 36% / 27% / 37%; First-half share: 50%; Recent games over 2.5: 35%; Both scored (recent): 35%; Corners per game: 10 (weaker side 9.1); Head to head goals: 2.75 per game; Bookings per game: 4 expected (league 4.4); Referee: Dmitry Osaulenko (no card record on file); Adjusted for: Head to head: 8 meetings averaging 2.75 goals pull the total 2.43 -> 2.52
- Sources used: H2H, cards/discipline, odds, referee, standings, xG; present but unused: congestion, corners/cards specials, form/last-N, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.02 and the price favours home; pivot to a side market on a near-level fixture (gd -0.02): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Veres Rivne handicap, goal difference -0.02
- Runner-up story market: Both Halves Under 1.5 - No; result: 2-0 (2 src) **LOSS**

**FK Veles Moscow v FK Ufa** (1. Liga, 11:00 UTC) - FK Veles Moscow +0.5 @1.27 - story HOME_AH (Handicap on the home side the data backs), strength 33 pct, band Lean
- Rationale (engine): FK Veles Moscow v FK Ufa: FK Veles Moscow +0.5 (1.27). Handicap on the home side the data backs. FK Ufa expected only 1.07 goals from the combined data. FK Veles Moscow: 5th in the table (27 scored, 27 conceded in 20), last five DLWDL, at home 1.6 scored and 1.1 conceded per game, 4 clean sheets in 18. FK Ufa: 10th in the table (22 scored, 22 conceded in 19), last five LDLDL, away 0.75 scored and 1.38 conceded per game, 5 clean sheets in 18. Head to head averages 1.9 goals, FK Veles Moscow winning 0% of meetings. Head to head: 7 meetings averaging 1.86 goals pull the total 2.37 -> 2.24. FK Veles Moscow are the side the data backs: expected goals 1.17 v 1.07 (difference +0.10); handicap +0.5 still clears by 0.60. Our blended chance is 73% against 73% implied by the price.
- Key data: Expected goals: 1.17 + 1.07 = 2.24; Win / draw / lose: 38% / 29% / 33%; First-half share: 40%; Recent games over 2.5: 50%; Both scored (recent): 65%; Corners per game: 9.2 (weaker side 9.1); Head to head goals: 1.86 per game; Bookings per game: 4 expected (league 3.7); Weather: rain 0 mm, wind 6 km/h, -2 C; Adjusted for: Head to head: 7 meetings averaging 1.86 goals pull the total 2.37 -> 2.24
- Caveats: altitude 141.0 m; long trip (1162 km)
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: pivot to a side market on a near-level fixture (gd +0.10): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to FK Veles Moscow handicap, goal difference +0.10
- Runner-up story market: none; result: 4-1 (2 src) **WIN**

**Louletano DC v UD Oliveirense** (Liga Portugal 3, 11:00 UTC) - Under 2.5 Goals @1.59 - story LEAN_GOALS (Model lean: goals), strength 15 pct, band Lean
- Rationale (engine): Louletano DC v UD Oliveirense: Under 2.5 Goals (1.59). Model lean: goals. Expected goals Louletano DC 1.24 + UD Oliveirense 1.15 = 2.39. Louletano DC: 6th in the table (12 scored, 12 conceded in 9), last five WLDLL, at home 1.4 scored and 1.4 conceded per game, 3 clean sheets in 9. UD Oliveirense: 3rd in the table (11 scored, 11 conceded in 9), last five WLDDL, away 1 scored and 1.2 conceded per game, 3 clean sheets in 9. Head to head averages 0 goals, Louletano DC winning 0% of meetings. No total is clearly high or low, so this is the side of the goals line the data leans to. Our blended chance is 57% against 57% implied by the price.
- Key data: Expected goals: 1.24 + 1.15 = 2.39; Win / draw / lose: 38% / 28% / 34%; First-half share: 40%; Recent games over 2.5: 60%; Both scored (recent): 60%; Corners per game: 8.6 (weaker side 8); Head to head goals: 0 per game; Bookings per game: 5.2 expected (league 4.8); Weather: rain 0 mm, wind 7 km/h, 17 C
- Caveats: altitude 47.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / 2.39 goals expected, selection needs goals
- Runner-up story market: none; result: 0-1 (2 src) **WIN**

**HNK Cibalia Vinkovci v NK Opatija** (Prva NL, 11:45 UTC) - NK Opatija +0.5 @1.79 - story AWAY_AH (Handicap on the away side the data backs), strength 40 pct, band Medium
- Rationale (engine): HNK Cibalia Vinkovci v NK Opatija: NK Opatija +0.5 (1.79). Handicap on the away side the data backs. Expected goals HNK Cibalia Vinkovci 1.07 + NK Opatija 1.10 = 2.17. HNK Cibalia Vinkovci: 6th in the table (13 scored, 13 conceded in 13), last five LLWWL, at home 0.86 scored and 0.86 conceded per game, 5 clean sheets in 12. NK Opatija: 13th in the table (14 scored, 17 conceded in 13), last five LWLWW, away 1.17 scored and 1.33 conceded per game, 4 clean sheets in 12. Head to head averages 2.2 goals, HNK Cibalia Vinkovci winning 38% of meetings. Head to head: 8 meetings averaging 2.25 goals pull the total 2.14 -> 2.17. Goal model gives both sides scoring a 44% chance. NK Opatija are the side the data backs: expected goals 1.07 v 1.10 (difference +0.03); handicap +0.5 still clears by 0.53. Our blended chance is 53% against 51% implied by the price.
- Key data: Expected goals: 1.07 + 1.1 = 2.17; Win / draw / lose: 35% / 29% / 36%; First-half share: 45%; Recent games over 2.5: 45%; Both scored (recent): 45%; Corners per game: 8.8 (weaker side 7.7); Head to head goals: 2.25 per game; Bookings per game: 4.9 expected (league 5.1); Weather: rain 0 mm, wind 15 km/h, 2 C; Adjusted for: Head to head: 8 meetings averaging 2.25 goals pull the total 2.14 -> 2.17
- Caveats: altitude 84.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.03 and the price favours home; pivot to a side market on a near-level fixture (gd -0.03): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to NK Opatija handicap, goal difference -0.03
- Runner-up story market: none; result: 1-1 (2 src) **WIN**

**Adama City FC v Hawassa Kenema SC** (Premier League, 12:00 UTC) - BTTS - No @1.52 - story LEAN_BTTS (Model lean: both teams to score), strength 8 pct, band Lean
- Rationale (engine): Adama City FC v Hawassa Kenema SC: BTTS - No (1.52). Model lean: both teams to score. Expected goals Adama City FC 1.15 + Hawassa Kenema SC 1.14 = 2.29. Adama City FC: 12th in the table (3 scored, 4 conceded in 6), last five LDLDD, at home 0.5 scored and 1 conceded per game, 2 clean sheets in 5. Hawassa Kenema SC: 13th in the table (5 scored, 6 conceded in 5), last five LWDDL, away 1 scored and 2 conceded per game, 0 clean sheets in 5. Head to head averages 3.1 goals, Adama City FC winning 62% of meetings. Head to head: 8 meetings averaging 3.12 goals pull the total 1.96 -> 2.29. Goal model gives both sides scoring a 46% chance. Our blended chance is 58% against 59% implied by the price.
- Key data: Expected goals: 1.15 + 1.14 = 2.29; Win / draw / lose: 36% / 28% / 35%; First-half share: 40%; Recent games over 2.5: 35%; Both scored (recent): 55%; Corners per game: 8.4 (weaker side 8.4); Head to head goals: 3.12 per game; Bookings per game: 4.3 expected (league 4.8); Weather: rain 0 mm, wind 16 km/h, 28 C; Adjusted for: Head to head: 8 meetings averaging 3.12 goals pull the total 1.96 -> 2.29
- Caveats: altitude 1610.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 1.15 / 1.14 goals
- Runner-up story market: none; result: 2-0 (2 src) **WIN**

**CD Marino v CD San Miguel** (Tercera Federacion, Group 12, 12:00 UTC) - CD San Miguel +0.5 @1.5 - story AWAY_AH (Handicap on the away side the data backs), strength 12 pct, band Lean
- Rationale (engine): CD Marino v CD San Miguel: CD San Miguel +0.5 (1.50). Handicap on the away side the data backs. Expected goals CD Marino 1.17 + CD San Miguel 1.28 = 2.45. CD Marino: 9th in the table (20 scored, 15 conceded in 12), last five LDDDL, at home 2 scored and 0.83 conceded per game, 2 clean sheets in 8. CD San Miguel: 4th in the table (25 scored, 10 conceded in 12), last five WDWWW, away 0.83 scored and 1 conceded per game, 3 clean sheets in 5. Head to head averages 2.4 goals, CD Marino winning 40% of meetings. Head to head: 5 meetings averaging 2.40 goals pull the total 2.46 -> 2.45. Goal model gives both sides scoring a 50% chance. CD San Miguel are the side the data backs: expected goals 1.17 v 1.28 (difference +0.11); handicap +0.5 still clears by 0.61. Our blended chance is 62% against 61% implied by the price.
- Key data: Expected goals: 1.17 + 1.28 = 2.45; Win / draw / lose: 34% / 27% / 39%; First-half share: 45%; Recent games over 2.5: 50%; Both scored (recent): 50%; Corners per game: 9.3 (weaker side 6); Head to head goals: 2.4 per game; Bookings per game: 5.8 expected (league 6.1); Weather: rain 0 mm, wind 8 km/h, 23 C; Adjusted for: Head to head: 5 meetings averaging 2.40 goals pull the total 2.46 -> 2.45
- Caveats: altitude 30.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/google_ai; no football-data match
- Check: FLAG: thin edge: gd -0.11 and the price favours home; pivot to a side market on a near-level fixture (gd -0.11): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to CD San Miguel handicap, goal difference -0.11
- Runner-up story market: none; result: 2-1 (2 src) **LOSS**

**KF Feronikeli v FC Prishtina** (Superliga, 12:00 UTC) - BTTS - No @1.78 - story BTTS_NO (One side may not score), strength 68 pct, band Medium
- Rationale (engine): KF Feronikeli v FC Prishtina: BTTS - No (1.78). One side may not score. Both teams scored in 35% of last games. KF Feronikeli: 7th in the table (14 scored, 20 conceded in 14), last five LWDWL, at home 1.29 scored and 1 conceded per game, 1 clean sheets in 5. FC Prishtina: 1st in the table (28 scored, 10 conceded in 14), last five WWWWL, away 1.86 scored and 0.71 conceded per game, 4 clean sheets in 10. Head to head averages 1.5 goals, KF Feronikeli winning 12% of meetings. Head to head: 8 meetings averaging 1.50 goals pull the total 2.45 -> 2.18. Our blended chance is 49% against 51% implied by the price.
- Key data: Expected goals: 1 + 1.18 = 2.18; Win / draw / lose: 31% / 29% / 40%; First-half share: 45%; Recent games over 2.5: 55%; Both scored (recent): 35%; Corners per game: 8.2 (weaker side 6.7); Head to head goals: 1.5 per game; Bookings per game: 5.5 expected (league 5.8); Weather: rain 0 mm, wind 23 km/h, -2 C; Adjusted for: Head to head: 8 meetings averaging 1.50 goals pull the total 2.45 -> 2.18
- Caveats: altitude 572.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/google_ai; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 1.00 / 1.18 goals
- Runner-up story market: none; result: not finished / unresolved

**Reyady Abaseya v Shabab AL Sahel** (Premier League, 12:15 UTC) - Reyady Abaseya Draw No Bet @2.3 - story HOME_DNB (Home favourite, draw covered), strength 16 pct, band Lean
- Rationale (engine): Reyady Abaseya v Shabab AL Sahel: Reyady Abaseya Draw No Bet (2.30). Home favourite, draw covered. Reyady Abaseya win chance 41% against 27% for Shabab AL Sahel, with a 32% draw risk the stake is refunded on. Reyady Abaseya: 12th in the table (3 scored, 6 conceded in 6), last five DDDLL, at home 0.5 scored and 1 conceded per game, 2 clean sheets in 6. Shabab AL Sahel: 10th in the table (2 scored, 8 conceded in 7), last five LDWDL, away 0.67 scored and 1 conceded per game, 2 clean sheets in 7. Head to head averages 3.1 goals, Reyady Abaseya winning 29% of meetings. Head to head: 7 meetings averaging 3.14 goals pull the total 1.34 -> 1.81. Form direction is against Reyady Abaseya (table places over 5 rounds -4 v +0). Our blended chance is 44% against 40% implied by the price.
- Key data: Expected goals: 1.03 + 0.78 = 1.81; Win / draw / lose: 41% / 32% / 27%; First-half share: 45%; Recent games over 2.5: 35%; Both scored (recent): 40%; Corners per game: 8.7 (weaker side 8.6); Head to head goals: 3.14 per game; Bookings per game: 3.5 expected (league 3.7); Adjusted for: Head to head: 7 meetings averaging 3.14 goals pull the total 1.34 -> 1.81
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd +0.25 and the price favours away / goal difference +0.25 backs Reyady Abaseya (win/draw/lose 41%/32%/27%)
- Runner-up story market: none; result: 1-1 (SR) **PUSH**

**Moyale Barracks v Big Bullets** (Super League, 12:30 UTC) - Big Bullets Draw No Bet @1.31 - story AWAY_DNB (Away favourite, draw covered), strength 99 pct, band Strong - **Top 20 leg**
- Rationale (engine): Moyale Barracks v Big Bullets: Big Bullets Draw No Bet (1.31). Away favourite, draw covered. Big Bullets win chance 54% against 19% for Moyale Barracks, with a 27% draw risk the stake is refunded on. Moyale Barracks: 10th in the table (21 scored, 24 conceded in 21), last five LWDLL, at home 1.4 scored and 1 conceded per game, 5 clean sheets in 19. Big Bullets: 1st in the table (30 scored, 9 conceded in 20), last five WWWWW, away 1.3 scored and 0.7 conceded per game, 11 clean sheets in 17. Head to head averages 2.3 goals, Moyale Barracks winning 33% of meetings. Form direction favours Big Bullets (table places over 5 rounds +1 v -3; last-5 points 15 v 4). Our blended chance is 66% against 70% implied by the price.
- Key data: Expected goals: 0.73 + 1.44 = 2.17; Win / draw / lose: 19% / 27% / 54%; First-half share: 44%; Recent games over 2.5: 40%; Both scored (recent): 45%; Corners per game: 7.9 (weaker side 7); Head to head goals: 2.33 per game; Bookings per game: 2.7 expected (league 2.9)
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: OK: goal difference -0.71 backs Big Bullets (win/draw/lose 19%/27%/54%)
- Runner-up story market: Under 3.5 Goals; result: 1-1 (2 src) **PUSH**

**Apollon Kalamarias v Panthrakikos FC Komotini** (Super League 2, 13:00 UTC) - Apollon Kalamarias +0.5 @1.62 - story HOME_AH (Handicap on the home side the data backs), strength 57 pct, band Medium
- Rationale (engine): Apollon Kalamarias v Panthrakikos FC Komotini: Apollon Kalamarias +0.5 (1.62). Handicap on the home side the data backs. Expected goals Apollon Kalamarias 1.05 + Panthrakikos FC Komotini 1.04 = 2.09. Apollon Kalamarias: 13th in the table (9 scored, 15 conceded in 12), last five DDLLL, at home 0.75 scored and 0.75 conceded per game, 2 clean sheets in 12. Panthrakikos FC Komotini: 9th in the table (12 scored, 14 conceded in 12), last five DLLWD, away 1 scored and 1.5 conceded per game, 4 clean sheets in 11. Head to head averages 1.8 goals, Apollon Kalamarias winning 25% of meetings. Head to head: 4 meetings averaging 1.75 goals pull the total 2.16 -> 2.09. Goal model gives both sides scoring a 42% chance. Apollon Kalamarias are the side the data backs: expected goals 1.05 v 1.04 (difference +0.01); handicap +0.5 still clears by 0.51. Our blended chance is 61% against 56% implied by the price.
- Key data: Expected goals: 1.05 + 1.04 = 2.09; Win / draw / lose: 35% / 30% / 35%; First-half share: 40%; Recent games over 2.5: 35%; Both scored (recent): 50%; Corners per game: 8.7 (weaker side 7.8); Head to head goals: 1.75 per game; Bookings per game: 4.5 expected (league 4.9); Adjusted for: Head to head: 4 meetings averaging 1.75 goals pull the total 2.16 -> 2.09
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd +0.01 and the price favours away; pivot to a side market on a near-level fixture (gd +0.01): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Apollon Kalamarias handicap, goal difference +0.01
- Runner-up story market: none; result: 2-3 (2 src) **LOSS**

**Club S Hammam-Lif v Olympique de Beja** (Ligue 1, 13:00 UTC) - Olympique de Beja +0.5 @1.61 - story AWAY_AH (Handicap on the away side the data backs), strength 79 pct, band Strong
- Rationale (engine): Club S Hammam-Lif v Olympique de Beja: Olympique de Beja +0.5 (1.61). Handicap on the away side the data backs. Expected goals Club S Hammam-Lif 0.91 + Olympique de Beja 1.00 = 1.91. Club S Hammam-Lif: 14th in the table (3 scored, 9 conceded in 8), last five LDDWL, at home 0.25 scored and 1.5 conceded per game, 1 clean sheets in 6. Olympique de Beja: 15th in the table (6 scored, 11 conceded in 8), last five DDLLD, away 0.5 scored and 1.25 conceded per game, 0 clean sheets in 6. Head to head averages 2 goals, Club S Hammam-Lif winning 50% of meetings. Head to head: 6 meetings averaging 2.00 goals pull the total 1.89 -> 1.91. Goal model gives both sides scoring a 38% chance. Olympique de Beja are the side the data backs: expected goals 0.91 v 1.00 (difference +0.09); handicap +0.5 still clears by 0.59. Our blended chance is 56% against 57% implied by the price.
- Key data: Expected goals: 0.91 + 1 = 1.91; Win / draw / lose: 32% / 32% / 36%; First-half share: 50%; Recent games over 2.5: 30%; Both scored (recent): 50%; Corners per game: 9.4 (weaker side 8); Head to head goals: 2 per game; Bookings per game: 4.4 expected (league 3); Weather: rain 0 mm, wind 17 km/h, 18 C; Adjusted for: Head to head: 6 meetings averaging 2.00 goals pull the total 1.89 -> 1.91
- Caveats: altitude 2.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.09 and the price favours home; pivot to a side market on a near-level fixture (gd -0.09): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Olympique de Beja handicap, goal difference -0.09
- Runner-up story market: none; result: 2-1 (2 src) **LOSS**

**JS Omrane v US Monastir** (Ligue 1, 13:00 UTC) - JS Omrane +0.5 @1.56 - story HOME_AH (Handicap on the home side the data backs), strength 10 pct, band Lean
- Rationale (engine): JS Omrane v US Monastir: JS Omrane +0.5 (1.56). Handicap on the home side the data backs. Both teams scored in 40% of last games. JS Omrane: 9th in the table (7 scored, 7 conceded in 8), last five LDDDW, at home 1 scored and 0.25 conceded per game, 2 clean sheets in 7. US Monastir: 4th in the table (10 scored, 6 conceded in 8), last five WLWDW, away 0.5 scored and 0.5 conceded per game, 4 clean sheets in 8. Head to head averages 3.2 goals, JS Omrane winning 0% of meetings. Head to head: 5 meetings averaging 3.20 goals pull the total 1.35 -> 1.72. JS Omrane are the side the data backs: expected goals 0.88 v 0.84 (difference +0.04); handicap +0.5 still clears by 0.54. Our blended chance is 62% against 59% implied by the price.
- Key data: Expected goals: 0.88 + 0.84 = 1.72; Win / draw / lose: 34% / 34% / 32%; First-half share: 50%; Recent games over 2.5: 35%; Both scored (recent): 40%; Corners per game: 8.7 (weaker side 7.4); Head to head goals: 3.2 per game; Bookings per game: 4.6 expected (league 3); Adjusted for: Head to head: 5 meetings averaging 3.20 goals pull the total 1.35 -> 1.72
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd +0.04 and the price favours away; pivot to a side market on a near-level fixture (gd +0.04): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to JS Omrane handicap, goal difference +0.04
- Runner-up story market: none; result: 0-2 (2 src) **LOSS**

**Liga Desportiva De Sofala v Ferroviario Da Beira** (Mocambola, 13:00 UTC) - Ferroviario Da Beira Draw No Bet @1.83 - story AWAY_DNB (Away favourite, draw covered), strength 25 pct, band Lean
- Rationale (engine): Liga Desportiva De Sofala v Ferroviario Da Beira: Ferroviario Da Beira Draw No Bet (1.83). Away favourite, draw covered. Ferroviario Da Beira win chance 40% against 26% for Liga Desportiva De Sofala, with a 33% draw risk the stake is refunded on. Liga Desportiva De Sofala: 12th in the table (12 scored, 27 conceded in 24), last five LLWDL, at home 0.58 scored and 0.75 conceded per game, 4 clean sheets in 12. Ferroviario Da Beira: 3rd in the table (27 scored, 15 conceded in 24), last five WWWWL, away 0.91 scored and 0.82 conceded per game, 7 clean sheets in 11. Head to head averages 0 goals, Liga Desportiva De Sofala winning 0% of meetings. Form direction favours Ferroviario Da Beira (last-5 points 12 v 4). Our blended chance is 51% against 49% implied by the price.
- Key data: Expected goals: 0.73 + 0.98 = 1.71; Win / draw / lose: 26% / 33% / 40%; First-half share: 40%; Recent games over 2.5: 20%; Both scored (recent): 15%; Corners per game: 9 (weaker side 7); Head to head goals: 0 per game; Bookings per game: 2.1 expected (league 3.2)
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.25 and the price favours home / goal difference -0.25 backs Ferroviario Da Beira (win/draw/lose 26%/33%/40%)
- Runner-up story market: none; result: 0-2 (2 src) **WIN**

**Malawi Armed Forces College FC v Silver Strikers** (Super League, 13:00 UTC) - BTTS - No @1.5 - story BTTS_NO (One side may not score), strength 94 pct, band Strong
- Rationale (engine): Malawi Armed Forces College FC v Silver Strikers: BTTS - No (1.50). One side may not score. Both teams scored in 25% of last games. Malawi Armed Forces College FC: 14th in the table (14 scored, 24 conceded in 20), last five WWLLL, at home 1.1 scored and 0.8 conceded per game, 4 clean sheets in 15. Silver Strikers: 3rd in the table (28 scored, 13 conceded in 20), last five WWDWL, away 0.7 scored and 0.8 conceded per game, 11 clean sheets in 19. Head to head averages 0.8 goals, Malawi Armed Forces College FC winning 0% of meetings. Head to head: 4 meetings averaging 0.75 goals pull the total 1.92 -> 1.72. Our blended chance is 60% against 60% implied by the price.
- Key data: Expected goals: 0.67 + 1.06 = 1.72; Win / draw / lose: 23% / 33% / 44%; First-half share: 48%; Recent games over 2.5: 30%; Both scored (recent): 25%; Corners per game: 7.9 (weaker side 6.6); Head to head goals: 0.75 per game; Bookings per game: 3.1 expected (league 2.9); Adjusted for: Head to head: 4 meetings averaging 0.75 goals pull the total 1.92 -> 1.72
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 0.67 / 1.06 goals
- Runner-up story market: Silver Strikers Draw No Bet; result: 2-2 (SR) **LOSS**

**Power Dynamos v Konkola Blades** (Super League, 13:00 UTC) - Konkola Blades +0.5 @2.05 - story AWAY_AH (Handicap on the away side the data backs), strength 45 pct, band Medium
- Rationale (engine): Power Dynamos v Konkola Blades: Konkola Blades +0.5 (2.05). Handicap on the away side the data backs. Expected goals Power Dynamos 1.01 + Konkola Blades 1.04 = 2.05. Power Dynamos: 5th in the table (8 scored, 7 conceded in 8), last five LWWDL, at home 1.25 scored and 0.5 conceded per game, 2 clean sheets in 3. Konkola Blades: 3rd in the table (14 scored, 10 conceded in 8), last five DLWWW, away 1.5 scored and 1.25 conceded per game, 1 clean sheets in 4. Head to head averages 1.8 goals, Power Dynamos winning 38% of meetings. Weather: rain 3.1 mm forecast, expected goals x0.97. Head to head: 8 meetings averaging 1.75 goals pull the total 2.17 -> 2.05. Last games clearing 2.5 goals: 50%. League over 2.5 rate 37%. Head to head averages 1.75 goals. Our blended chance is 48% against 45% implied by the price.
- Key data: Expected goals: 1.01 + 1.04 = 2.05; Win / draw / lose: 34% / 30% / 36%; First-half share: 50%; Recent games over 2.5: 50%; Both scored (recent): 55%; Corners per game: 9.7 (weaker side 9); Head to head goals: 1.75 per game; Bookings per game: 4.1 expected (league 4.8); Weather: rain 3.1 mm, wind 7 km/h, 23 C; Adjusted for: Weather: rain 3.1 mm forecast, expected goals x0.97; Head to head: 8 meetings averaging 1.75 goals pull the total 2.17 -> 2.05
- Caveats: Power Dynamos on 3 days' rest; altitude 1234.0 m; bad weather forecast (rain 3.1 mm)
- Sources used: H2H, cards/discipline, congestion, form/last-N, odds, standings, weather, xG; present but unused: corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.03 and the price favours home; pivot to a side market on a near-level fixture (gd -0.03): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Konkola Blades handicap, goal difference -0.03
- Runner-up story market: none; result: 1-0 (2 src) **LOSS**

**Randers FC v AC Horsens** (Superliga, 13:00 UTC) - AC Horsens Draw No Bet @2.15 - story AWAY_DNB (Away favourite, draw covered), strength 41 pct, band Medium
- Rationale (engine): Randers FC v AC Horsens: AC Horsens Draw No Bet (2.15). Away favourite, draw covered. AC Horsens win chance 47% against 30% for Randers FC, with a 23% draw risk the stake is refunded on. Randers FC: 10th in the table (14 scored, 27 conceded in 15), last five DLLLL, at home 1 scored and 2.38 conceded per game, 4 clean sheets in 15. AC Horsens: 7th in the table (26 scored, 24 conceded in 15), last five WLLLW, away 1.57 scored and 1.86 conceded per game, 1 clean sheets in 15. Head to head averages 2.6 goals, Randers FC winning 38% of meetings. Head to head: 8 meetings averaging 2.62 goals pull the total 3.12 -> 2.98. Form direction favours AC Horsens (last-5 points 6 v 1). Elo ratings (football-data): home 1452 v away 1427, implied win 49% / draw 24% / loss 27% (weight 24%; goal difference +0.51 from Elo, -0.67 from the goal models). Our blended chance is 45% against 44% implied by the price.
- Key data: Expected goals: 1.3 + 1.68 = 2.98; Win / draw / lose: 30% / 23% / 47%; First-half share: 40%; Recent games over 2.5: 55%; Both scored (recent): 55%; Corners per game: 8.2 (weaker side 7.9); Head to head goals: 2.62 per game; Elo ratings (football-data): home 1452 v away 1427, implied win 49% / draw 24% / loss 27% (weight 24%; goal difference +0.51 from Elo, -0.67 from the goal models); Bookings per game: 3.4 expected (league 3.8); Referee: Jakob Kehlet (no card record on file); Weather: rain 0.4 mm, wind 17 km/h, 2 C; Adjusted for: Head to head: 8 meetings averaging 2.62 goals pull the total 3.12 -> 2.98
- Caveats: altitude 21.0 m
- Sources used: H2H, cards/discipline, football-data Elo, football-data rates, form/last-N, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/google_ai; football-data Elo 1452.1 v 1427.4
- Check: FLAG: Elo (1452 v 1427, +60 home) backs home, selection backs away / goal difference -0.38 backs AC Horsens (win/draw/lose 30%/23%/47%)
- Runner-up story market: Both Halves Under 1.5 - No; result: 1-0 (2 src) **LOSS**

**Valencia v Osasuna** (LaLiga, 13:00 UTC) - Valencia +0.5 @1.32 - story HOME_AH (Handicap on the home side the data backs), strength 63 pct, band Medium
- Rationale (engine): Valencia v Osasuna: Valencia +0.5 (1.32). Handicap on the home side the data backs. Both teams scored in 35% of last games. Valencia: 17th in the table (9 scored, 20 conceded in 13), last five WWLWL, at home 0.43 scored and 2 conceded per game, 5 clean sheets in 13. Osasuna: 14th in the table (13 scored, 23 conceded in 13), last five WDLWL, away 1.17 scored and 3.17 conceded per game, 4 clean sheets in 13. Head to head averages 2 goals, Valencia winning 50% of meetings. Head to head: 8 meetings averaging 2.00 goals pull the total 3.14 -> 2.81. Valencia are the side the data backs: expected goals 1.50 v 1.31 (difference +0.18); handicap +0.5 still clears by 0.68. Elo ratings (football-data): home 1471 v away 1425, implied win 52% / draw 24% / loss 24% (weight 21%; goal difference +0.62 from Elo, +0.07 from the goal models). Our blended chance is 71% against 72% implied by the price.
- Key data: Expected goals: 1.5 + 1.31 = 2.81; Win / draw / lose: 42% / 25% / 33%; First-half share: 40%; Recent games over 2.5: 45%; Both scored (recent): 35%; Corners per game: 9.3 (weaker side 8.9); Head to head goals: 2 per game; Elo ratings (football-data): home 1471 v away 1425, implied win 52% / draw 24% / loss 24% (weight 21%; goal difference +0.62 from Elo, +0.07 from the goal models); Bookings per game: 4.9 expected (league 5.1); Referee: Javier Alberola Rojas (no card record on file); Weather: rain 0 mm, wind 4 km/h, 16 C; Adjusted for: Head to head: 8 meetings averaging 2.00 goals pull the total 3.14 -> 2.81
- Caveats: altitude 20.0 m
- Sources used: H2H, cards/discipline, football-data Elo, football-data rates, form/last-N, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source understat/understat; football-data Elo 1471.4 v 1425.4
- Check: FLAG: pivot to a side market on a near-level fixture (gd +0.19): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Valencia handicap, goal difference +0.19
- Runner-up story market: Both Halves Under 1.5 - No; result: 1-1 (2 src) **WIN**

**AC Este v Legnago Salus** (Serie D, Group C, 13:30 UTC) - Under 2.5 Goals @1.55 - story GOALS_LOW (Low-scoring game), strength 82 pct, band Strong
- Rationale (engine): AC Este v Legnago Salus: Under 2.5 Goals (1.55). Low-scoring game. Expected goals AC Este 0.69 + Legnago Salus 1.09 = 1.79. AC Este: 7th in the table (9 scored, 8 conceded in 13), last five DDWLW, at home 0.67 scored and 0.83 conceded per game, 1 clean sheets in 4. Legnago Salus: 10th in the table (17 scored, 16 conceded in 13), last five LDDDD, away 1.83 scored and 1.17 conceded per game. Head to head averages 2.4 goals, AC Este winning 38% of meetings. Head to head: 8 meetings averaging 2.38 goals pull the total 1.55 -> 1.79. Last games clearing 2.5 goals: 20%. League over 2.5 rate 44%. Head to head averages 2.38 goals. Our blended chance is 59% against 59% implied by the price.
- Key data: Expected goals: 0.69 + 1.09 = 1.79; Win / draw / lose: 23% / 32% / 45%; First-half share: 45%; Recent games over 2.5: 20%; Both scored (recent): 35%; Corners per game: 8.1 (weaker side 6.8); Head to head goals: 2.38 per game; Weather: rain 0 mm, wind 11 km/h, 10 C; Adjusted for: Head to head: 8 meetings averaging 2.38 goals pull the total 1.55 -> 1.79
- Caveats: altitude 8.0 m
- Sources used: H2H, form/last-N, odds, standings, weather, xG; present but unused: cards/discipline, congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 1.79 goals expected, selection is the Under
- Runner-up story market: none; result: 0-0 (BE) **WIN**

**AC Saluzzo Calcio v Asd Millesimo** (Serie D, Group A, 13:30 UTC) - Under 2.5 Goals @1.66 - story GOALS_LOW (Low-scoring game), strength 76 pct, band Strong
- Rationale (engine): AC Saluzzo Calcio v Asd Millesimo: Under 2.5 Goals (1.66). Low-scoring game. Expected goals AC Saluzzo Calcio 0.98 + Asd Millesimo 0.85 = 1.84. AC Saluzzo Calcio: 14th in the table (11 scored, 13 conceded in 13), last five LLWDD, at home 0.67 scored and 1 conceded per game, 1 clean sheets in 2. Asd Millesimo: 8th in the table (18 scored, 15 conceded in 13), last five LLDLD, away 0.83 scored and 1.67 conceded per game, 2 clean sheets in 3. Last games clearing 2.5 goals: 40%. League over 2.5 rate 47%. AC Saluzzo Calcio: last 5 LLWDD (5 pts), 14th, 11/13, home split 4/6 in 6, 1 clean sheets in 2. Our blended chance is 55% against 55% implied by the price.
- Key data: Expected goals: 0.98 + 0.85 = 1.84; Win / draw / lose: 37% / 32% / 30%; First-half share: 45%; Recent games over 2.5: 40%; Both scored (recent): 35%; Corners per game: 9 (weaker side 9); Bookings per game: 0 expected (league 4.7); Weather: rain 0 mm, wind 5 km/h, 6 C
- Caveats: altitude 322.0 m
- Sources used: cards/discipline, form/last-N, odds, standings, venue splits, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 1.84 goals expected, selection is the Under
- Runner-up story market: none; result: 0-1 (BE) **WIN**

**ASD Real Normanna v FC Francavilla 1931** (Serie D, Group H, 13:30 UTC) - Under 2.5 Goals @1.83 - story GOALS_LOW (Low-scoring game), strength 71 pct, band Medium
- Rationale (engine): ASD Real Normanna v FC Francavilla 1931: Under 2.5 Goals (1.83). Low-scoring game. Expected goals ASD Real Normanna 1.31 + FC Francavilla 1931 0.55 = 1.86. ASD Real Normanna: 9th in the table (19 scored, 17 conceded in 13), last five WWDDW, at home 0.83 scored and 0.67 conceded per game, 1 clean sheets in 4. FC Francavilla 1931: 17th in the table (9 scored, 17 conceded in 13), last five LLLLW, away 0.5 scored and 1.5 conceded per game, 0 clean sheets in 2. Head to head averages 2.3 goals, ASD Real Normanna winning 17% of meetings. Head to head: 6 meetings averaging 2.33 goals pull the total 1.72 -> 1.86. Last games clearing 2.5 goals: 40%. League over 2.5 rate 54%. Head to head averages 2.33 goals. Our blended chance is 53% against 50% implied by the price.
- Key data: Expected goals: 1.31 + 0.55 = 1.86; Win / draw / lose: 55% / 29% / 16%; First-half share: 45%; Recent games over 2.5: 40%; Both scored (recent): 50%; Corners per game: 7 (weaker side 1); Head to head goals: 2.33 per game; Bookings per game: 4.8 expected (league 4.1); Weather: rain 0 mm, wind 6 km/h, 14 C; Adjusted for: Head to head: 6 meetings averaging 2.33 goals pull the total 1.72 -> 1.86
- Caveats: ASD Real Normanna may rotate (congested schedule); altitude 34.0 m
- Sources used: H2H, cards/discipline, congestion, form/last-N, odds, standings, weather, xG; present but unused: corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 1.86 goals expected, selection is the Under
- Runner-up story market: none; result: 2-0 (BE) **WIN**

**ASD San Donato Tavarnelle v Ternana Calcio** (Serie D, Group E, 13:30 UTC) - Under 2.5 Goals @1.65 - story GOALS_LOW (Low-scoring game), strength 13 pct, band Lean
- Rationale (engine): ASD San Donato Tavarnelle v Ternana Calcio: Under 2.5 Goals (1.65). Low-scoring game. Expected goals ASD San Donato Tavarnelle 0.66 + Ternana Calcio 1.49 = 2.15. ASD San Donato Tavarnelle: 11th in the table (12 scored, 13 conceded in 13), last five DWLWL, at home 1 scored and 0.67 conceded per game, 0 clean sheets in 3. Ternana Calcio: 2nd in the table (25 scored, 9 conceded in 13), last five WWWWW, away 1.43 scored and 0.86 conceded per game, 3 clean sheets in 4. Last games clearing 2.5 goals: 50%. League over 2.5 rate 48%. ASD San Donato Tavarnelle: last 5 DWLWL (7 pts), 11th, 12/13, home split 6/4 in 6, 0 clean sheets in 3. Our blended chance is 56% against 55% implied by the price.
- Key data: Expected goals: 0.66 + 1.49 = 2.15; Win / draw / lose: 16% / 26% / 57%; First-half share: 45%; Recent games over 2.5: 50%; Both scored (recent): 45%; Corners per game: 12 (weaker side 9); Bookings per game: 2 expected (league 4.5); Weather: rain 0 mm, wind 24 km/h, 9 C
- Caveats: altitude 350.0 m
- Sources used: cards/discipline, form/last-N, odds, standings, venue splits, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 2.15 goals expected, selection is the Under
- Runner-up story market: none; result: 0-1 (BE) **WIN**

**ASD Sant'Angelo v Asd Solbiatese Calcio 1911** (Serie D, Group D, 13:30 UTC) - Under 2.5 Goals @1.67 - story GOALS_LOW (Low-scoring game), strength 34 pct, band Lean
- Rationale (engine): ASD Sant'Angelo v Asd Solbiatese Calcio 1911: Under 2.5 Goals (1.67). Low-scoring game. Expected goals ASD Sant'Angelo 0.93 + Asd Solbiatese Calcio 1911 1.13 = 2.06. ASD Sant'Angelo: 8th in the table (18 scored, 14 conceded in 13), last five DWDLL, at home 1.33 scored and 0.83 conceded per game, 0 clean sheets in 3. Asd Solbiatese Calcio 1911: 9th in the table (13 scored, 11 conceded in 13), last five DDWWD, away 0.43 scored and 0.43 conceded per game, 4 clean sheets in 6. Last games clearing 2.5 goals: 45%. League over 2.5 rate 50%. ASD Sant'Angelo: last 5 DWDLL (5 pts), 8th, 18/14, home split 8/5 in 6, 0 clean sheets in 3. Our blended chance is 55% against 55% implied by the price.
- Key data: Expected goals: 0.93 + 1.13 = 2.06; Win / draw / lose: 30% / 30% / 40%; First-half share: 45%; Recent games over 2.5: 45%; Both scored (recent): 50%; Corners per game: 7.5 (weaker side 7.5); Bookings per game: 3.9 expected (league 4.3); Weather: rain 0 mm, wind 3 km/h, 6 C
- Caveats: altitude 74.0 m
- Sources used: cards/discipline, form/last-N, odds, standings, venue splits, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source google_ai/google_ai; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 2.06 goals expected, selection is the Under
- Runner-up story market: none; result: 1-0 (BE) **WIN**

**ASD Varesina Calcio v AC Crema 1908** (Serie D, Group D, 13:30 UTC) - Under 2.5 Goals @1.86 - story LEAN_GOALS (Model lean: goals), strength 24 pct, band Lean
- Rationale (engine): ASD Varesina Calcio v AC Crema 1908: Under 2.5 Goals (1.86). Model lean: goals. Expected goals ASD Varesina Calcio 1.19 + AC Crema 1908 1.07 = 2.27. ASD Varesina Calcio: 14th in the table (19 scored, 20 conceded in 13), last five LWLWD, at home 1.5 scored and 0.83 conceded per game, 1 clean sheets in 6. AC Crema 1908: 7th in the table (15 scored, 17 conceded in 13), last five DWWWD, away 0.71 scored and 1 conceded per game, 2 clean sheets in 5. Head to head averages 3.5 goals, ASD Varesina Calcio winning 75% of meetings. Head to head: 4 meetings averaging 3.50 goals pull the total 2.02 -> 2.27. No total is clearly high or low, so this is the side of the goals line the data leans to. Our blended chance is 53% against 49% implied by the price.
- Key data: Expected goals: 1.19 + 1.07 = 2.27; Win / draw / lose: 39% / 29% / 33%; First-half share: 45%; Recent games over 2.5: 60%; Both scored (recent): 55%; Corners per game: 12 (weaker side 8); Head to head goals: 3.5 per game; Bookings per game: 3.9 expected (league 4.3); Weather: rain 0 mm, wind 3 km/h, 7 C; Adjusted for: Head to head: 4 meetings averaging 3.50 goals pull the total 2.02 -> 2.27
- Caveats: altitude 333.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/google_ai; no football-data match
- Check: FLAG: Under selection survived the AH pivot / 2.27 goals expected, selection needs goals
- Runner-up story market: none; result: 1-1 (2 src) **WIN**

**Angelana 1930 v SC Trestina** (Serie D, Group F, 13:30 UTC) - Under 2.5 Goals @1.6 - story GOALS_LOW (Low-scoring game), strength 97 pct, band Strong
- Rationale (engine): Angelana 1930 v SC Trestina: Under 2.5 Goals (1.60). Low-scoring game. Expected goals Angelana 1930 0.80 + SC Trestina 0.77 = 1.58. Angelana 1930: 18th in the table (7 scored, 17 conceded in 13), last five DLWLL, at home 0.86 scored and 1.14 conceded per game, 1 clean sheets in 2. SC Trestina: 14th in the table (9 scored, 17 conceded in 13), last five DLDWW, away 0.17 scored and 1 conceded per game, 1 clean sheets in 2. Last games clearing 2.5 goals: 15%. League over 2.5 rate 44%. Angelana 1930: last 5 DLWLL (4 pts), 18th, 7/17, home split 6/8 in 7, 1 clean sheets in 2. Our blended chance is 59% against 57% implied by the price.
- Key data: Expected goals: 0.8 + 0.77 = 1.58; Win / draw / lose: 33% / 36% / 31%; First-half share: 45%; Recent games over 2.5: 15%; Both scored (recent): 25%; Corners per game: 10 (weaker side 8); Bookings per game: 5 expected (league 4.2)
- Sources used: cards/discipline, congestion, form/last-N, odds, standings, venue splits, xG; present but unused: corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 1.58 goals expected, selection is the Under
- Runner-up story market: none; result: 1-0 (BE) **WIN**

**Gsd Ghivizzano Borgoamozzano v ASD Seravezza Pozzi Calcio** (Serie D, Group E, 13:30 UTC) - Under 2.5 Goals @1.84 - story GOALS_LOW (Low-scoring game), strength 18 pct, band Lean
- Rationale (engine): Gsd Ghivizzano Borgoamozzano v ASD Seravezza Pozzi Calcio: Under 2.5 Goals (1.84). Low-scoring game. Expected goals Gsd Ghivizzano Borgoamozzano 0.94 + ASD Seravezza Pozzi Calcio 1.21 = 2.15. Gsd Ghivizzano Borgoamozzano: 18th in the table (10 scored, 27 conceded in 13), last five WLLLD, at home 0.5 scored and 2.5 conceded per game, 1 clean sheets in 3. ASD Seravezza Pozzi Calcio: 7th in the table (19 scored, 13 conceded in 13), last five WDLLD, away 1 scored and 1.33 conceded per game, 4 clean sheets in 9. Head to head averages 1.8 goals, Gsd Ghivizzano Borgoamozzano winning 25% of meetings. Head to head: 8 meetings averaging 1.75 goals pull the total 2.31 -> 2.15. Last games clearing 2.5 goals: 55%. League over 2.5 rate 48%. Head to head averages 1.75 goals. Our blended chance is 52% against 50% implied by the price.
- Key data: Expected goals: 0.94 + 1.21 = 2.15; Win / draw / lose: 28% / 29% / 42%; First-half share: 45%; Recent games over 2.5: 55%; Both scored (recent): 55%; Corners per game: 11.5 (weaker side 10); Head to head goals: 1.75 per game; Bookings per game: 4.1 expected (league 4.5); Weather: rain 0 mm, wind 5 km/h, 13 C; Adjusted for: Head to head: 8 meetings averaging 1.75 goals pull the total 2.31 -> 2.15
- Caveats: altitude 122.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/google_ai; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 2.15 goals expected, selection is the Under
- Runner-up story market: none; result: not finished / unresolved

**K-Sport Montecchio Gallo v Termoli** (Serie D, Group F, 13:30 UTC) - Under 2.5 Goals @1.61 - story GOALS_LOW (Low-scoring game), strength 55 pct, band Medium
- Rationale (engine): K-Sport Montecchio Gallo v Termoli: Under 2.5 Goals (1.61). Low-scoring game. Expected goals K-Sport Montecchio Gallo 1.19 + Termoli 0.76 = 1.95. K-Sport Montecchio Gallo: 9th in the table (16 scored, 14 conceded in 13), last five DLDWD, at home 1.57 scored and 1.14 conceded per game, 1 clean sheets in 5. Termoli: 11th in the table (9 scored, 10 conceded in 13), last five WLDDD, away 0.29 scored and 0.86 conceded per game. Last games clearing 2.5 goals: 35%. League over 2.5 rate 44%. K-Sport Montecchio Gallo: last 5 DLDWD (6 pts), 9th, 16/14, home split 11/8 in 7, 1 clean sheets in 5. Our blended chance is 58% against 57% implied by the price.
- Key data: Expected goals: 1.19 + 0.76 = 1.95; Win / draw / lose: 46% / 30% / 23%; First-half share: 45%; Recent games over 2.5: 35%; Both scored (recent): 55%; Corners per game: 10.5 (weaker side 6)
- Sources used: form/last-N, odds, standings, venue splits, xG; present but unused: cards/discipline, congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 1.95 goals expected, selection is the Under
- Runner-up story market: none; result: 2-2 (BE) **LOSS**

**Notaresco Calcio v Forsempronese 1949 SD ARL** (Serie D, Group F, 13:30 UTC) - Under 2.5 Goals @1.73 - story GOALS_LOW (Low-scoring game), strength 45 pct, band Medium
- Rationale (engine): Notaresco Calcio v Forsempronese 1949 SD ARL: Under 2.5 Goals (1.73). Low-scoring game. Expected goals Notaresco Calcio 1.02 + Forsempronese 1949 SD ARL 0.96 = 1.98. Notaresco Calcio: 8th in the table (16 scored, 13 conceded in 13), last five DWLDD, at home 1.57 scored and 0.86 conceded per game, 2 clean sheets in 5. Forsempronese 1949 SD ARL: 6th in the table (18 scored, 19 conceded in 13), last five WDWDL, away 1.14 scored and 0.57 conceded per game. Head to head averages 1.3 goals, Notaresco Calcio winning 33% of meetings. Head to head: 6 meetings averaging 1.33 goals pull the total 2.18 -> 1.98. Last games clearing 2.5 goals: 40%. League over 2.5 rate 44%. Head to head averages 1.33 goals. Our blended chance is 52% against 53% implied by the price.
- Key data: Expected goals: 1.02 + 0.96 = 1.98; Win / draw / lose: 36% / 31% / 33%; First-half share: 45%; Recent games over 2.5: 40%; Both scored (recent): 50%; Corners per game: 11 (weaker side 11); Head to head goals: 1.33 per game; Weather: rain 0 mm, wind 18 km/h, 11 C; Adjusted for: Head to head: 6 meetings averaging 1.33 goals pull the total 2.18 -> 1.98
- Caveats: altitude 182.0 m
- Sources used: H2H, form/last-N, odds, standings, weather, xG; present but unused: cards/discipline, congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 1.98 goals expected, selection is the Under
- Runner-up story market: none; result: 1-0 (SR) **WIN**

**Perugia Calcio Spa v US Livorno 1915** (Serie C, Group B, 13:30 UTC) - US Livorno 1915 +0.5 @1.8 - story AWAY_AH (Handicap on the away side the data backs), strength 21 pct, band Lean
- Rationale (engine): Perugia Calcio Spa v US Livorno 1915: US Livorno 1915 +0.5 (1.80). Handicap on the away side the data backs. Perugia Calcio Spa expected only 1.19 goals from the combined data. Perugia Calcio Spa: 10th in the table (22 scored, 23 conceded in 15), last five WLLDL, at home 0.71 scored and 1.29 conceded per game, 2 clean sheets in 15. US Livorno 1915: 9th in the table (19 scored, 19 conceded in 15), last five LDDWL, away 0.57 scored and 1 conceded per game, 4 clean sheets in 15. Head to head averages 2.9 goals, Perugia Calcio Spa winning 88% of meetings. Head to head: 8 meetings averaging 2.88 goals pull the total 2.26 -> 2.44. US Livorno 1915 are the side the data backs: expected goals 1.19 v 1.25 (difference +0.05); handicap +0.5 still clears by 0.55. Our blended chance is 55% against 52% implied by the price.
- Key data: Expected goals: 1.19 + 1.25 = 2.44; Win / draw / lose: 35% / 27% / 38%; First-half share: 41%; Recent games over 2.5: 50%; Both scored (recent): 65%; Corners per game: 11.8 (weaker side 11.4); Head to head goals: 2.88 per game; Bookings per game: 5.1 expected (league 4.3); Referee: Gianluca Renzi (no card record on file); Weather: rain 0 mm, wind 22 km/h, 10 C; Adjusted for: Head to head: 8 meetings averaging 2.88 goals pull the total 2.26 -> 2.44
- Caveats: altitude 269.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.06 and the price favours home; pivot to a side market on a near-level fixture (gd -0.06): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to US Livorno 1915 handicap, goal difference -0.06
- Runner-up story market: none; result: 1-0 (2 src) **LOSS**

**S.S.D. Casarano Calcio v Catania FC** (Serie C, Group C, 13:30 UTC) - Catania FC +0.5 @1.27 - story AWAY_AH (Handicap on the away side the data backs), strength 21 pct, band Lean
- Rationale (engine): S.S.D. Casarano Calcio v Catania FC: Catania FC +0.5 (1.27). Handicap on the away side the data backs. S.S.D. Casarano Calcio expected only 1.04 goals from the combined data. S.S.D. Casarano Calcio: 15th in the table (19 scored, 23 conceded in 15), last five DWLDW, at home 1.86 scored and 1.14 conceded per game, 3 clean sheets in 15. Catania FC: 8th in the table (26 scored, 14 conceded in 15), last five DLWLW, away 1.43 scored and 1.29 conceded per game, 6 clean sheets in 15. Head to head averages 1.5 goals, S.S.D. Casarano Calcio winning 50% of meetings. Catania FC are the side the data backs: expected goals 1.04 v 1.25 (difference +0.21); handicap +0.5 still clears by 0.71. Our blended chance is 71% against 74% implied by the price.
- Key data: Expected goals: 1.04 + 1.25 = 2.29; Win / draw / lose: 31% / 28% / 41%; First-half share: 46%; Recent games over 2.5: 40%; Both scored (recent): 40%; Corners per game: 8.1 (weaker side 7.5); Head to head goals: 1.5 per game; Bookings per game: 4.3 expected (league 4.2); Referee: Edoardo Gianquinto (no card record on file); Weather: rain 0 mm, wind 20 km/h, 14 C
- Caveats: altitude 105.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: pivot to a side market on a near-level fixture (gd -0.21): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Catania FC handicap, goal difference -0.21
- Runner-up story market: none; result: 1-1 (2 src) **WIN**

**Trapani Calcio v Gela** (Serie D, Group I, 13:30 UTC) - Under 2.5 Goals @1.59 - story LEAN_GOALS (Model lean: goals), strength 19 pct, band Lean
- Rationale (engine): Trapani Calcio v Gela: Under 2.5 Goals (1.59). Model lean: goals. Expected goals Trapani Calcio 1.08 + Gela 1.26 = 2.34. Trapani Calcio: 13th in the table (13 scored, 18 conceded in 13), last five DDWDD, at home 1.33 scored and 2 conceded per game, 0 clean sheets in 1. Gela: 11th in the table (14 scored, 10 conceded in 13), last five DDWWW, away 0.67 scored and 1 conceded per game, 0 clean sheets in 2. Head to head averages 3 goals, Trapani Calcio winning 0% of meetings. No total is clearly high or low, so this is the side of the goals line the data leans to. Our blended chance is 56% against 57% implied by the price.
- Key data: Expected goals: 1.08 + 1.26 = 2.34; Win / draw / lose: 32% / 28% / 40%; First-half share: 45%; Recent games over 2.5: 25%; Both scored (recent): 45%; Corners per game: 9.7 (weaker side 8.3); Head to head goals: 3 per game; Bookings per game: 2 expected (league 4.8); Weather: rain 0 mm, wind 26 km/h, 15 C
- Caveats: altitude 14.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / 2.34 goals expected, selection needs goals
- Runner-up story market: Gela to win; result: 2-0 (BE) **WIN**

**US Venafro v Asd Anzio Calcio 1924** (Serie D, Group G, 13:30 UTC) - Under 2.5 Goals @1.66 - story GOALS_LOW (Low-scoring game), strength 29 pct, band Lean
- Rationale (engine): US Venafro v Asd Anzio Calcio 1924: Under 2.5 Goals (1.66). Low-scoring game. Expected goals US Venafro 1.27 + Asd Anzio Calcio 1924 0.82 = 2.09. US Venafro: 12th in the table (12 scored, 15 conceded in 13), last five LWWDD, at home 1 scored and 1 conceded per game, 1 clean sheets in 2. Asd Anzio Calcio 1924: 10th in the table (11 scored, 11 conceded in 13), last five LLWLD, away 0.67 scored and 1.17 conceded per game. Last games clearing 2.5 goals: 25%. League over 2.5 rate 53%. US Venafro: last 5 LWWDD (8 pts), 12th, 12/15, home split 6/6 in 6, 1 clean sheets in 2. Our blended chance is 56% against 55% implied by the price.
- Key data: Expected goals: 1.27 + 0.82 = 2.09; Win / draw / lose: 47% / 29% / 24%; First-half share: 45%; Recent games over 2.5: 25%; Both scored (recent): 40%; Corners per game: 3 (weaker side 3)
- Sources used: form/last-N, odds, standings, venue splits, xG; present but unused: cards/discipline, congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / only 2.09 goals expected, selection is the Under
- Runner-up story market: none; result: 3-2 (BE) **LOSS**

**Union Clodiense Chioggia SSD v Fcd Conegliano 1907** (Serie D, Group C, 13:30 UTC) - Under 2.5 Goals @1.75 - story LEAN_GOALS (Model lean: goals), strength 4 pct, band Lean
- Rationale (engine): Union Clodiense Chioggia SSD v Fcd Conegliano 1907: Under 2.5 Goals (1.75). Model lean: goals. Expected goals Union Clodiense Chioggia SSD 1.24 + Fcd Conegliano 1907 1.25 = 2.50. Union Clodiense Chioggia SSD: 3rd in the table (19 scored, 16 conceded in 13), last five LLWDD, at home 1.5 scored and 0.83 conceded per game. Fcd Conegliano 1907: 9th in the table (11 scored, 15 conceded in 13), last five LWDDW, away 0.83 scored and 1.33 conceded per game, 0 clean sheets in 1. Head to head averages 3.5 goals, Union Clodiense Chioggia SSD winning 0% of meetings. No total is clearly high or low, so this is the side of the goals line the data leans to. Our blended chance is 53% against 52% implied by the price.
- Key data: Expected goals: 1.24 + 1.25 = 2.5; Win / draw / lose: 36% / 27% / 37%; First-half share: 45%; Recent games over 2.5: 50%; Both scored (recent): 55%; Corners per game: 9.2 (weaker side 8); Head to head goals: 3.5 per game; Weather: rain 0 mm, wind 24 km/h, 10 C
- Caveats: altitude 2.0 m
- Sources used: H2H, form/last-N, odds, standings, weather, xG; present but unused: cards/discipline, congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / 2.50 goals expected, selection needs goals
- Runner-up story market: none; result: 2-3 (BE) **LOSS**

**FC Sudtirol Bolzano v Mantova 1911** (Serie B, 14:00 UTC) - FC Sudtirol Bolzano +0.5 @1.56 - story HOME_AH (Handicap on the home side the data backs), strength 33 pct, band Lean
- Rationale (engine): FC Sudtirol Bolzano v Mantova 1911: FC Sudtirol Bolzano +0.5 (1.56). Handicap on the home side the data backs. Mantova 1911 expected only 1.19 goals from the combined data. FC Sudtirol Bolzano: 10th in the table (15 scored, 16 conceded in 13), last five LWDDL, at home 1 scored and 0.43 conceded per game, 4 clean sheets in 13. Mantova 1911: 6th in the table (19 scored, 15 conceded in 13), last five WLDDL, away 1.5 scored and 1.33 conceded per game, 4 clean sheets in 13. Head to head averages 2.2 goals, FC Sudtirol Bolzano winning 38% of meetings. Head to head: 8 meetings averaging 2.25 goals pull the total 2.50 -> 2.43. FC Sudtirol Bolzano are the side the data backs: expected goals 1.24 v 1.19 (difference +0.06); handicap +0.5 still clears by 0.56. Elo ratings (football-data): home 1469 v away 1498, implied win 41% / draw 26% / loss 33% (weight 21%; goal difference +0.17 from Elo, +0.02 from the goal models). Our blended chance is 62% against 60% implied by the price.
- Key data: Expected goals: 1.24 + 1.19 = 2.43; Win / draw / lose: 38% / 27% / 35%; First-half share: 43%; Recent games over 2.5: 40%; Both scored (recent): 45%; Corners per game: 8.6 (weaker side 8.3); Head to head goals: 2.25 per game; Elo ratings (football-data): home 1469 v away 1498, implied win 41% / draw 26% / loss 33% (weight 21%; goal difference +0.17 from Elo, +0.02 from the goal models); Bookings per game: 4.8 expected (league 4.4); Referee: Dario Madonia (no card record on file); Weather: rain 0 mm, wind 2 km/h, 6 C; Adjusted for: Head to head: 8 meetings averaging 2.25 goals pull the total 2.50 -> 2.43
- Caveats: altitude 294.0 m
- Sources used: H2H, cards/discipline, football-data Elo, football-data rates, form/last-N, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; football-data Elo 1468.9 v 1498.1
- Check: FLAG: thin edge: gd +0.05 and the price favours away; pivot to a side market on a near-level fixture (gd +0.05): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to FC Sudtirol Bolzano handicap, goal difference +0.05
- Runner-up story market: none; result: 0-2 (2 src) **LOSS**

**NK Brinje Grosuplje v Olimpija Ljubljana** (PrvaLiga, 14:00 UTC) - Olimpija Ljubljana +0.5 @1.26 - story AWAY_AH (Handicap on the away side the data backs), strength 83 pct, band Strong
- Rationale (engine): NK Brinje Grosuplje v Olimpija Ljubljana: Olimpija Ljubljana +0.5 (1.26). Handicap on the away side the data backs. Expected goals NK Brinje Grosuplje 0.88 + Olimpija Ljubljana 0.99 = 1.87. NK Brinje Grosuplje: 8th in the table (16 scored, 27 conceded in 16), last five LWWDD, at home 1.38 scored and 1.12 conceded per game, 4 clean sheets in 16. Olimpija Ljubljana: 5th in the table (18 scored, 13 conceded in 16), last five WDWDW, away 0.88 scored and 0.75 conceded per game, 7 clean sheets in 16. Head to head averages 2 goals, NK Brinje Grosuplje winning 50% of meetings. Last games clearing 2.5 goals: 50%. League over 2.5 rate 48%. Head to head averages 2.00 goals. Our blended chance is 73% against 74% implied by the price.
- Key data: Expected goals: 0.88 + 0.99 = 1.87; Win / draw / lose: 31% / 32% / 37%; First-half share: 40%; Recent games over 2.5: 50%; Both scored (recent): 50%; Corners per game: 8.6 (weaker side 8.3); Head to head goals: 2 per game; Bookings per game: 4.9 expected (league 4.8); Referee: Jazbec Zan (no card record on file); Weather: rain 0 mm, wind 10 km/h, 2 C
- Caveats: altitude 336.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: pivot to a side market on a near-level fixture (gd -0.11): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Olimpija Ljubljana handicap, goal difference -0.11
- Runner-up story market: none; result: 0-1 (2 src) **WIN**

**Sunderland AFC v Tottenham** (Premier League, 14:05 UTC) - Tottenham Draw No Bet @1.43 - story AWAY_DNB (Away favourite, draw covered), strength 77 pct, band Strong
- Rationale (engine): Sunderland AFC v Tottenham: Tottenham Draw No Bet (1.43). Away favourite, draw covered. Tottenham win chance 48% against 24% for Sunderland AFC, with a 27% draw risk the stake is refunded on. Sunderland AFC: 18th in the table (8 scored, 17 conceded in 11), last five DDWLL, at home 0.4 scored and 0.8 conceded per game, 4 clean sheets in 11. Tottenham: 10th in the table (12 scored, 11 conceded in 11), last five WLWWW, away 0.6 scored and 1 conceded per game, 5 clean sheets in 11. Head to head averages 2.1 goals, Sunderland AFC winning 12% of meetings. Availability: expected goals Sunderland AFC x0.98, Tottenham x1.01 (Sunderland AFC 2 usual starter(s) out; Tottenham 1 usual starter(s) out). Head to head: 8 meetings averaging 2.12 goals pull the total 2.09 -> 2.10. Form direction favours Tottenham (table places over 5 rounds +9 v -1; last-5 points 12 v 5). Elo ratings (football-data): home 1454 v away 1465, implied win 44% / draw 25% / loss 31% (weight 21%; goal difference +0.25 from Elo, -0.67 from the goal models). Our blended chance is 63% against 67% implied by the price.
- Key data: Expected goals: 0.81 + 1.29 = 2.1; Win / draw / lose: 24% / 27% / 48%; First-half share: 40%; Recent games over 2.5: 30%; Both scored (recent): 45%; Corners per game: 10 (weaker side 8.2); Head to head goals: 2.12 per game; Elo ratings (football-data): home 1454 v away 1465, implied win 44% / draw 25% / loss 31% (weight 21%; goal difference +0.25 from Elo, -0.67 from the goal models); Bookings per game: 4.7 expected (league 4.4); Referee: Peter Bankes (no card record on file); Weather: rain 0.4 mm, wind 18 km/h, 8 C; Adjusted for: Availability: expected goals Sunderland AFC x0.98, Tottenham x1.01 (Sunderland AFC 2 usual starter(s) out; Tottenham 1 usual starter(s) out); Head to head: 8 meetings averaging 2.12 goals pull the total 2.09 -> 2.10
- Caveats: altitude 34.0 m
- Sources used: H2H, cards/discipline, football-data Elo, football-data rates, form/last-N, injuries/availability, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, venue splits; xG source understat/understat; football-data Elo 1453.7 v 1465.2
- Check: FLAG: Elo (1454 v 1465, +60 home) backs home, selection backs away / goal difference -0.48 backs Tottenham (win/draw/lose 24%/27%/48%)
- Runner-up story market: none; result: 0-2 (2 src) **WIN**

**FC Luanda v CD Lunda Sul** (Girabola, 14:30 UTC) - CD Lunda Sul +0.5 @1.58 - story AWAY_AH (Handicap on the away side the data backs), strength 88 pct, band Strong
- Rationale (engine): FC Luanda v CD Lunda Sul: CD Lunda Sul +0.5 (1.58). Handicap on the away side the data backs. Expected goals FC Luanda 0.88 + CD Lunda Sul 0.94 = 1.82. FC Luanda: 14th in the table (10 scored, 16 conceded in 11), last five DWLDL, at home 0.8 scored and 1 conceded per game, 2 clean sheets in 10. CD Lunda Sul: 10th in the table (9 scored, 9 conceded in 11), last five WLLWD, away 0.25 scored and 0.75 conceded per game, 0 clean sheets in 2. Last games clearing 2.5 goals: 45%. League over 2.5 rate 40%. FC Luanda: last 5 DWLDL (5 pts), 14th, 10/16, home split 4/5 in 5, 2 clean sheets in 10. Our blended chance is 59% against 58% implied by the price.
- Key data: Expected goals: 0.88 + 0.94 = 1.82; Win / draw / lose: 32% / 33% / 35%; First-half share: 45%; Recent games over 2.5: 45%; Both scored (recent): 60%; Corners per game: 12.3 (weaker side 12.3); Bookings per game: 4.6 expected (league 4.4)
- Sources used: cards/discipline, form/last-N, odds, standings, venue splits, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.06 and the price favours home; pivot to a side market on a near-level fixture (gd -0.06): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to CD Lunda Sul handicap, goal difference -0.06
- Runner-up story market: none; result: 0-1 (2 src) **WIN**

**Enyimba v Barau FC** (Premier League, 15:00 UTC) - Barau FC +0.5 @2.05 - story AWAY_AH (Handicap on the away side the data backs), strength 93 pct, band Strong
- Rationale (engine): Enyimba v Barau FC: Barau FC +0.5 (2.05). Handicap on the away side the data backs. Both teams scored in 30% of last games. Enyimba: 18th in the table (12 scored, 17 conceded in 14), last five DLLWL, at home 1.29 scored and 1 conceded per game, 1 clean sheets in 10. Barau FC: 4th in the table (19 scored, 10 conceded in 14), last five WDWDD, away 0.29 scored and 0.71 conceded per game, 4 clean sheets in 9. Head to head averages 0 goals, Enyimba winning 0% of meetings. Barau FC are the side the data backs: expected goals 0.78 v 0.99 (difference +0.21); handicap +0.5 still clears by 0.71. Our blended chance is 46% against 45% implied by the price.
- Key data: Expected goals: 0.78 + 0.99 = 1.77; Win / draw / lose: 28% / 33% / 39%; First-half share: 45%; Recent games over 2.5: 25%; Both scored (recent): 30%; Corners per game: 8.8 (weaker side 8.2); Head to head goals: 0 per game; Bookings per game: 2.7 expected (league 3.7); Weather: rain 0.2 mm, wind 12 km/h, 30 C
- Caveats: altitude 59.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/google_ai; no football-data match
- Check: FLAG: thin edge: gd -0.21 and the price favours home; pivot to a side market on a near-level fixture (gd -0.21): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Barau FC handicap, goal difference -0.21
- Runner-up story market: none; result: 1-1 (2 src) **WIN**

**FC Una Strassen v Swift Hesperange** (Division Nationale, 15:00 UTC) - FC Una Strassen to win @1.03 - story HOME_DOMINANT (Home side dominant), strength 98 pct, band Strong - **Top 20 leg**
- Rationale (engine): FC Una Strassen v Swift Hesperange: FC Una Strassen to win (1.03). Home side dominant. Expected goals FC Una Strassen 2.87 + Swift Hesperange 0.39 = 3.26. FC Una Strassen: 1st in the table (26 scored, 4 conceded in 13), last five WLWWD, at home 2 scored and 0.5 conceded per game, 3 clean sheets in 6. Swift Hesperange: 16th in the table (2 scored, 48 conceded in 13), last five LLLLL, away 0 scored and 3.83 conceded per game, 0 clean sheets in 7. Head to head averages 3.4 goals, FC Una Strassen winning 25% of meetings. Head to head: 8 meetings averaging 3.38 goals pull the total 3.22 -> 3.26. Last games clearing 2.5 goals: 70%. League over 2.5 rate 71%. Head to head averages 3.38 goals. Our blended chance is 88% against 93% implied by the price.
- Key data: Expected goals: 2.87 + 0.39 = 3.26; Win / draw / lose: 88% / 9% / 3%; First-half share: 48%; Recent games over 2.5: 70%; Both scored (recent): 20%; Corners per game: 9.5 (weaker side 7); Head to head goals: 3.38 per game; Bookings per game: 3.1 expected (league 5.5); Weather: rain 1.1 mm, wind 7 km/h, -0 C; Adjusted for: Head to head: 8 meetings averaging 3.38 goals pull the total 3.22 -> 3.26
- Caveats: altitude 304.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: OK: goal difference +2.48 backs FC Una Strassen (win/draw/lose 88%/9%/3%)
- Runner-up story market: FC Una Strassen or Over 2.5 - Yes; result: 2-1 (2 src) **WIN**

**Gimnastic de Tarragona v CD Teruel** (Primera Federacion, 15:00 UTC) - Gimnastic de Tarragona Draw No Bet @1.43 - story HOME_DNB (Home favourite, draw covered), strength 98 pct, band Strong - **Top 20 leg**
- Rationale (engine): Gimnastic de Tarragona v CD Teruel: Gimnastic de Tarragona Draw No Bet (1.43). Home favourite, draw covered. Gimnastic de Tarragona win chance 54% against 20% for CD Teruel, with a 26% draw risk the stake is refunded on. Gimnastic de Tarragona: 15th in the table (18 scored, 20 conceded in 13), last five DLDLW, at home 2.17 scored and 1.33 conceded per game, 2 clean sheets in 11. CD Teruel: 20th in the table (5 scored, 20 conceded in 13), last five LLDLD, away 0.17 scored and 2.5 conceded per game, 1 clean sheets in 9. Head to head averages 1.2 goals, Gimnastic de Tarragona winning 25% of meetings. Head to head: 4 meetings averaging 1.25 goals pull the total 2.56 -> 2.34. Our blended chance is 66% against 64% implied by the price.
- Key data: Expected goals: 1.52 + 0.82 = 2.34; Win / draw / lose: 54% / 26% / 20%; First-half share: 46%; Recent games over 2.5: 35%; Both scored (recent): 50%; Corners per game: 9.7 (weaker side 9.7); Head to head goals: 1.25 per game; Bookings per game: 5.9 expected (league 5.7); Weather: rain 0 mm, wind 4 km/h, 15 C; Adjusted for: Head to head: 4 meetings averaging 1.25 goals pull the total 2.56 -> 2.34
- Caveats: altitude 36.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: OK: goal difference +0.70 backs Gimnastic de Tarragona (win/draw/lose 54%/26%/20%)
- Runner-up story market: none; result: 0-0 (2 src) **PUSH**

**JS Massira v Chabab Ben Guerir** (Botola Pro D2, 15:00 UTC) - Chabab Ben Guerir +0.5 @1.69 - story AWAY_AH (Handicap on the away side the data backs), strength 57 pct, band Medium
- Rationale (engine): JS Massira v Chabab Ben Guerir: Chabab Ben Guerir +0.5 (1.69). Handicap on the away side the data backs. Both teams scored in 35% of last games. JS Massira: 12th in the table (7 scored, 13 conceded in 9), last five LLLLW, at home 1.5 scored and 1.25 conceded per game, 0 clean sheets in 2. Chabab Ben Guerir: 11th in the table (10 scored, 9 conceded in 9), last five WLLLW, away 0.75 scored and 1.75 conceded per game. Head to head averages 2 goals, JS Massira winning 38% of meetings. Head to head: 8 meetings averaging 2.00 goals pull the total 2.44 -> 2.31. Chabab Ben Guerir are the side the data backs: expected goals 1.13 v 1.18 (difference +0.05); handicap +0.5 still clears by 0.55. Our blended chance is 54% against 54% implied by the price.
- Key data: Expected goals: 1.13 + 1.18 = 2.31; Win / draw / lose: 35% / 28% / 37%; First-half share: 45%; Recent games over 2.5: 45%; Both scored (recent): 35%; Corners per game: 11 (weaker side 11); Head to head goals: 2 per game; Weather: rain 0 mm, wind 15 km/h, 23 C; Adjusted for: Head to head: 8 meetings averaging 2.00 goals pull the total 2.44 -> 2.31
- Caveats: altitude 69.0 m
- Sources used: H2H, form/last-N, odds, standings, weather, xG; present but unused: cards/discipline, congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.05 and the price favours home; pivot to a side market on a near-level fixture (gd -0.05): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Chabab Ben Guerir handicap, goal difference -0.05
- Runner-up story market: none; result: 3-2 (2 src) **LOSS**

**SC Vianense v AD Fafe** (Liga Portugal 3, 15:00 UTC) - BTTS - No @1.85 - story LEAN_BTTS (Model lean: both teams to score), strength 9 pct, band Lean
- Rationale (engine): SC Vianense v AD Fafe: BTTS - No (1.85). Model lean: both teams to score. Expected goals SC Vianense 1.10 + AD Fafe 1.17 = 2.26. SC Vianense: 8th in the table (12 scored, 13 conceded in 9), last five WDDLW, at home 1.6 scored and 1.6 conceded per game, 3 clean sheets in 9. AD Fafe: 4th in the table (13 scored, 9 conceded in 9), last five LWDLD, away 1.4 scored and 1 conceded per game, 3 clean sheets in 9. Head to head averages 1.2 goals, SC Vianense winning 20% of meetings. Head to head: 5 meetings averaging 1.20 goals pull the total 2.53 -> 2.26. Goal model gives both sides scoring a 46% chance. Our blended chance is 48% against 49% implied by the price.
- Key data: Expected goals: 1.1 + 1.17 = 2.26; Win / draw / lose: 34% / 29% / 37%; First-half share: 40%; Recent games over 2.5: 60%; Both scored (recent): 50%; Corners per game: 9.7 (weaker side 9.4); Head to head goals: 1.2 per game; Bookings per game: 5 expected (league 4.8); Weather: rain 0 mm, wind 8 km/h, 16 C; Adjusted for: Head to head: 5 meetings averaging 1.20 goals pull the total 2.53 -> 2.26
- Caveats: altitude 36.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/google_ai; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 1.10 / 1.17 goals
- Runner-up story market: none; result: 1-1 (2 src) **LOSS**

**US Yacoub Mansour v Ittihad Khemisset** (Botola Pro D2, 15:00 UTC) - Ittihad Khemisset +0.5 @1.81 - story AWAY_AH (Handicap on the away side the data backs), strength 5 pct, band Lean
- Rationale (engine): US Yacoub Mansour v Ittihad Khemisset: Ittihad Khemisset +0.5 (1.81). Handicap on the away side the data backs. Both teams scored in 40% of last games. US Yacoub Mansour: 4th in the table (10 scored, 8 conceded in 9), last five LWLWD, at home 1.6 scored and 0.6 conceded per game, 4 clean sheets in 5. Ittihad Khemisset: 3rd in the table (14 scored, 6 conceded in 9), last five WDWDW, away 0.8 scored and 0.6 conceded per game, 2 clean sheets in 2. Ittihad Khemisset are the side the data backs: expected goals 0.98 v 1.17 (difference +0.19); handicap +0.5 still clears by 0.69. Our blended chance is 51% against 51% implied by the price.
- Key data: Expected goals: 0.98 + 1.17 = 2.14; Win / draw / lose: 31% / 29% / 40%; First-half share: 45%; Recent games over 2.5: 40%; Both scored (recent): 40%; Corners per game: 7.2 (weaker side 7); Bookings per game: 5.2 expected (league 6.4)
- Sources used: cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.19 and the price favours home; pivot to a side market on a near-level fixture (gd -0.19): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Ittihad Khemisset handicap, goal difference -0.19
- Runner-up story market: none; result: 1-2 (2 src) **WIN**

**CD Guijuelo v Jupiter Leones** (Tercera Federacion, Group 8, 15:30 UTC) - Jupiter Leones +0.5 @1.58 - story AWAY_AH (Handicap on the away side the data backs), strength 31 pct, band Lean
- Rationale (engine): CD Guijuelo v Jupiter Leones: Jupiter Leones +0.5 (1.58). Handicap on the away side the data backs. Expected goals CD Guijuelo 1.18 + Jupiter Leones 1.21 = 2.39. CD Guijuelo: 9th in the table (20 scored, 15 conceded in 12), last five LLWLD, at home 3 scored and 1.5 conceded per game, 2 clean sheets in 4. Jupiter Leones: 7th in the table (14 scored, 7 conceded in 11), last five LDDWW, away 1 scored and 0.6 conceded per game, 4 clean sheets in 6. Head to head averages 3 goals, CD Guijuelo winning 75% of meetings. Head to head: 4 meetings averaging 3.00 goals pull the total 2.26 -> 2.39. No total is clearly high or low, so this is the side of the goals line the data leans to. Jupiter Leones are the side the data backs: expected goals 1.18 v 1.21 (difference +0.03); handicap +0.5 still clears by 0.53. Our blended chance is 57% against 58% implied by the price.
- Key data: Expected goals: 1.18 + 1.21 = 2.39; Win / draw / lose: 35% / 28% / 37%; First-half share: 45%; Recent games over 2.5: 45%; Both scored (recent): 50%; Corners per game: 8.3 (weaker side 6.7); Head to head goals: 3 per game; Bookings per game: 3.8 expected (league 4.8); Weather: rain 0 mm, wind 10 km/h, 11 C; Adjusted for: Head to head: 4 meetings averaging 3.00 goals pull the total 2.26 -> 2.39
- Caveats: altitude 982.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd -0.03 and the price favours home; pivot to a side market on a near-level fixture (gd -0.03): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Jupiter Leones handicap, goal difference -0.03
- Runner-up story market: none; result: 2-0 (2 src) **LOSS**

**Stella Club D'Adjame v Club Omnisports de Korhogo** (Ligue 1, 15:30 UTC) - Stella Club D'Adjame Draw No Bet @1.47 - story HOME_DNB (Home favourite, draw covered), strength 100 pct, band Strong - **Top 20 leg**
- Rationale (engine): Stella Club D'Adjame v Club Omnisports de Korhogo: Stella Club D'Adjame Draw No Bet (1.47). Home favourite, draw covered. Stella Club D'Adjame win chance 54% against 17% for Club Omnisports de Korhogo, with a 29% draw risk the stake is refunded on. Stella Club D'Adjame: 8th in the table (6 scored, 5 conceded in 6), last five WDWDD, at home 1 scored and 0.67 conceded per game, 1 clean sheets in 3. Club Omnisports de Korhogo: 14th in the table (6 scored, 10 conceded in 6), last five WLLLD, away 0.33 scored and 1.67 conceded per game. Head to head averages 1.9 goals, Stella Club D'Adjame winning 50% of meetings. Head to head: 8 meetings averaging 1.88 goals pull the total 1.90 -> 1.89. Form direction favours Stella Club D'Adjame (table places over 5 rounds +3 v -1; last-5 points 9 v 4). Our blended chance is 61% against 62% implied by the price.
- Key data: Expected goals: 1.31 + 0.59 = 1.89; Win / draw / lose: 54% / 29% / 17%; First-half share: 45%; Recent games over 2.5: 40%; Both scored (recent): 55%; Corners per game: 10.2 (weaker side 6.5); Head to head goals: 1.88 per game; Weather: rain 0.7 mm, wind 11 km/h, 29 C; Adjusted for: Head to head: 8 meetings averaging 1.88 goals pull the total 1.90 -> 1.89
- Caveats: altitude 6.0 m
- Sources used: H2H, form/last-N, odds, standings, weather, xG; present but unused: cards/discipline, congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: OK: goal difference +0.72 backs Stella Club D'Adjame (win/draw/lose 54%/29%/17%)
- Runner-up story market: Under 3.5 Goals; result: 2-1 (2 src) **WIN**

**Al-Seeb v Saham** (Sultan Cup, 15:40 UTC) - BTTS - No @1.66 - story BTTS_NO (One side may not score), strength 94 pct, band Strong
- Rationale (engine): Al-Seeb v Saham: BTTS - No (1.66). One side may not score. Both teams scored in 25% of last games. Al-Seeb: last five WWDWL. Saham: last five WDWLL. Head to head averages 3.8 goals, Al-Seeb winning 88% of meetings. Head to head: 8 meetings averaging 3.75 goals pull the total 2.04 -> 2.53. Our blended chance is 54% against 54% implied by the price.
- Key data: Expected goals: 1.52 + 1.01 = 2.53; Win / draw / lose: 49% / 26% / 25%; First-half share: 45%; Recent games over 2.5: 25%; Both scored (recent): 25%; Corners per game: 8.9 (weaker side 8); Head to head goals: 3.75 per game; Weather: rain 0 mm, wind 16 km/h, 25 C; Adjusted for: Head to head: 8 meetings averaging 3.75 goals pull the total 2.04 -> 2.53
- Caveats: altitude 21.0 m
- Sources used: H2H, form/last-N, odds, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy-recent5; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 1.52 / 1.01 goals
- Runner-up story market: Al-Seeb Draw No Bet; result: 2-1 (2 src) **LOSS**

**Atletico Petroleos de Luanda v FC Nouadhibou** (CAF Champions League, 16:00 UTC) - Atletico Petroleos de Luanda Draw No Bet @1.08 - story HOME_DNB (Home favourite, draw covered), strength 99 pct, band Strong - **Top 20 leg**
- Rationale (engine): Atletico Petroleos de Luanda v FC Nouadhibou: Atletico Petroleos de Luanda Draw No Bet (1.08). Home favourite, draw covered. Atletico Petroleos de Luanda win chance 53% against 19% for FC Nouadhibou, with a 28% draw risk the stake is refunded on. Atletico Petroleos de Luanda: 2nd in the table, last five WWWWD, 2 clean sheets in 4. FC Nouadhibou: 2nd in the table, last five WLDDL, 1 clean sheets in 2. Form direction favours Atletico Petroleos de Luanda (last-5 points 13 v 5). Our blended chance is 84% against 86% implied by the price.
- Key data: Expected goals: 1.37 + 0.69 = 2.05; Win / draw / lose: 53% / 28% / 19%; First-half share: 38%; Recent games over 2.5: 20%; Both scored (recent): 35%; Corners per game: 11 (weaker side 11); Bookings per game: 4.7 expected (league 3.2); Weather: rain 0 mm, wind 15 km/h, 29 C
- Caveats: altitude 81.0 m; long trip (4692 km)
- Sources used: cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy-recent5; no football-data match
- Check: OK: goal difference +0.68 backs Atletico Petroleos de Luanda (win/draw/lose 53%/28%/19%)
- Runner-up story market: FC Nouadhibou Under 1.5 Goals; result: 0-0 (2 src) **PUSH**

**CA Vianes v CD Varea** (Tercera Federacion, Group 16, 16:00 UTC) - CA Vianes +0.5 @2.1 - story HOME_AH (Handicap on the home side the data backs), strength 10 pct, band Lean
- Rationale (engine): CA Vianes v CD Varea: CA Vianes +0.5 (2.10). Handicap on the home side the data backs. Both teams scored in 40% of last games. CA Vianes: 15th in the table (14 scored, 21 conceded in 12), last five DWLLL, at home 1.5 scored and 1.67 conceded per game, 0 clean sheets in 2. CD Varea: 7th in the table (13 scored, 9 conceded in 12), last five WLWLL, away 1.17 scored and 1.5 conceded per game, 3 clean sheets in 3. Head to head averages 4.5 goals, CA Vianes winning 12% of meetings. Head to head: 8 meetings averaging 4.50 goals pull the total 2.84 -> 3.32. CA Vianes are the side the data backs: expected goals 1.66 v 1.66 (difference +0.00); handicap +0.5 still clears by 0.50. Our blended chance is 46% against 44% implied by the price.
- Key data: Expected goals: 1.66 + 1.66 = 3.32; Win / draw / lose: 39% / 23% / 39%; First-half share: 45%; Recent games over 2.5: 50%; Both scored (recent): 40%; Corners per game: 11 (weaker side 10); Head to head goals: 4.5 per game; Bookings per game: 4 expected (league 5.9); Weather: rain 0.3 mm, wind 11 km/h, 11 C; Adjusted for: Head to head: 8 meetings averaging 4.50 goals pull the total 2.84 -> 3.32
- Caveats: altitude 448.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/google_ai; no football-data match
- Check: FLAG: thin edge: gd +0.00 and the price favours away; pivot to a side market on a near-level fixture (gd +0.00): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to CA Vianes handicap, goal difference +0.00
- Runner-up story market: none; result: 0-2 (2 src) **LOSS**

**Colombe Sportive Du Dja Et Lobo v Canon Sportif Yaounde** (Elite One, 16:00 UTC) - BTTS - No @1.71 - story LEAN_BTTS (Model lean: both teams to score), strength 17 pct, band Lean
- Rationale (engine): Colombe Sportive Du Dja Et Lobo v Canon Sportif Yaounde: BTTS - No (1.71). Model lean: both teams to score. Expected goals Colombe Sportive Du Dja Et Lobo 1.12 + Canon Sportif Yaounde 0.97 = 2.09. Colombe Sportive Du Dja Et Lobo: 5th in the table (6 scored, 3 conceded in 5), last five LDDWD, at home 1.67 scored and 0.67 conceded per game, 2 clean sheets in 4. Canon Sportif Yaounde: 6th in the table (5 scored, 7 conceded in 6), last five LWDDD, away 1.25 scored and 0.75 conceded per game, 2 clean sheets in 5. Head to head averages 2 goals, Colombe Sportive Du Dja Et Lobo winning 38% of meetings. Head to head: 8 meetings averaging 2.00 goals pull the total 2.12 -> 2.09. Goal model gives both sides scoring a 42% chance. Our blended chance is 53% against 53% implied by the price.
- Key data: Expected goals: 1.12 + 0.97 = 2.09; Win / draw / lose: 39% / 30% / 31%; First-half share: 45%; Recent games over 2.5: 40%; Both scored (recent): 45%; Corners per game: 8.7 (weaker side 8.5); Head to head goals: 2 per game; Bookings per game: 3.8 expected (league 3.7); Weather: rain 0.3 mm, wind 7 km/h, 26 C; Adjusted for: Head to head: 8 meetings averaging 2.00 goals pull the total 2.12 -> 2.09
- Caveats: altitude 666.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/google_ai; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 1.12 / 0.97 goals
- Runner-up story market: none; result: not finished / unresolved

**Cotillas CD v CF Santomera** (Tercera Federacion, Group 13, 16:00 UTC) - CF Santomera Draw No Bet @1.25 - story AWAY_DNB (Away favourite, draw covered), strength 98 pct, band Strong - **Top 20 leg**
- Rationale (engine): Cotillas CD v CF Santomera: CF Santomera Draw No Bet (1.25). Away favourite, draw covered. CF Santomera win chance 55% against 21% for Cotillas CD, with a 24% draw risk the stake is refunded on. Cotillas CD: 14th in the table (11 scored, 17 conceded in 12), last five DLLLL, at home 0.83 scored and 1.5 conceded per game, 0 clean sheets in 10. CF Santomera: 1st in the table (27 scored, 12 conceded in 12), last five WDLWW, away 2 scored and 1.83 conceded per game, 5 clean sheets in 9. Form direction favours CF Santomera (last-5 points 10 v 1). Our blended chance is 68% against 73% implied by the price.
- Key data: Expected goals: 0.94 + 1.68 = 2.62; Win / draw / lose: 21% / 24% / 55%; First-half share: 45%; Recent games over 2.5: 55%; Both scored (recent): 40%; Corners per game: 7.6 (weaker side 7.3); Bookings per game: 5.6 expected (league 6.2)
- Sources used: cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: OK: goal difference -0.74 backs CF Santomera (win/draw/lose 21%/24%/55%)
- Runner-up story market: BTTS - No; result: 0-0 (2 src) **PUSH**

**Sampdoria Genoa v US Cremonese** (Serie B, 16:15 UTC) - Sampdoria Genoa +0.5 @1.52 - story HOME_AH (Handicap on the home side the data backs), strength 33 pct, band Lean
- Rationale (engine): Sampdoria Genoa v US Cremonese: Sampdoria Genoa +0.5 (1.52). Handicap on the home side the data backs. US Cremonese expected only 1.18 goals from the combined data. Sampdoria Genoa: 12th in the table (16 scored, 20 conceded in 13), last five WWWWL, at home 1.8 scored and 1.2 conceded per game, 2 clean sheets in 13. US Cremonese: 14th in the table (14 scored, 14 conceded in 13), last five LLWWW, away 1.29 scored and 1.14 conceded per game, 4 clean sheets in 13. Head to head averages 2.2 goals, Sampdoria Genoa winning 25% of meetings. Head to head: 8 meetings averaging 2.25 goals pull the total 2.57 -> 2.48. Sampdoria Genoa are the side the data backs: expected goals 1.30 v 1.18 (difference +0.12); handicap +0.5 still clears by 0.62. Elo ratings (football-data): home 1457 v away 1506, implied win 39% / draw 26% / loss 36% (weight 14%; goal difference +0.06 from Elo, +0.13 from the goal models). Our blended chance is 64% against 62% implied by the price.
- Key data: Expected goals: 1.3 + 1.18 = 2.48; Win / draw / lose: 39% / 27% / 34%; First-half share: 50%; Recent games over 2.5: 40%; Both scored (recent): 45%; Corners per game: 8.2 (weaker side 7.8); Head to head goals: 2.25 per game; Elo ratings (football-data): home 1457 v away 1506, implied win 39% / draw 26% / loss 36% (weight 14%; goal difference +0.06 from Elo, +0.13 from the goal models); Bookings per game: 5.1 expected (league 4.4); Referee: Davide Massa (no card record on file); Weather: rain 0 mm, wind 21 km/h, 8 C; Adjusted for: Head to head: 8 meetings averaging 2.25 goals pull the total 2.57 -> 2.48
- Caveats: altitude 23.0 m
- Sources used: H2H, cards/discipline, football-data Elo, football-data rates, form/last-N, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; football-data Elo 1456.7 v 1505.9
- Check: FLAG: thin edge: gd +0.12 and the price favours away; pivot to a side market on a near-level fixture (gd +0.12): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Sampdoria Genoa handicap, goal difference +0.12
- Runner-up story market: none; result: 1-2 (2 src) **LOSS**

**FK Borac Banja Luka v FK Sarajevo** (Premijer Liga, 16:30 UTC) - FK Sarajevo +1 @1.71 - story AWAY_COVER (Away side stays close), strength 98 pct, band Strong - **Top 20 leg**
- Rationale (engine): FK Borac Banja Luka v FK Sarajevo: FK Sarajevo +1 (1.71). Away side stays close. Expected goal difference +0.51 (FK Borac Banja Luka 1.49, FK Sarajevo 0.98). FK Borac Banja Luka: 2nd in the table (31 scored, 10 conceded in 13), last five LWWLW, at home 2.29 scored and 0.29 conceded per game, 6 clean sheets in 13. FK Sarajevo: 3rd in the table (12 scored, 8 conceded in 14), last five WDDLW, away 0.57 scored and 0.86 conceded per game, 7 clean sheets in 14. Head to head averages 2 goals, FK Borac Banja Luka winning 62% of meetings. Head to head: 8 meetings averaging 2.00 goals pull the total 2.66 -> 2.47. FK Sarajevo only need to lose by one goal or avoid defeat to cover the handicap. Our blended chance is 57% against 55% implied by the price.
- Key data: Expected goals: 1.49 + 0.98 = 2.47; Win / draw / lose: 49% / 26% / 25%; First-half share: 40%; Recent games over 2.5: 40%; Both scored (recent): 40%; Corners per game: 9 (weaker side 7.5); Head to head goals: 2 per game; Bookings per game: 4.4 expected (league 3.8); Weather: rain 0 mm, wind 8 km/h, 1 C; Adjusted for: Head to head: 8 meetings averaging 2.00 goals pull the total 2.66 -> 2.47
- Caveats: altitude 163.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; no football-data match
- Check: OK: FK Borac Banja Luka favoured by 0.51 goals; the other side only needs the handicap
- Runner-up story market: none; result: 3-2 (2 src) **PUSH**

**US Albinoleffe v Treviso FBC 1993** (Serie C, Group A, 16:30 UTC) - US Albinoleffe Draw No Bet @1.98 - story HOME_DNB (Home favourite, draw covered), strength 22 pct, band Lean
- Rationale (engine): US Albinoleffe v Treviso FBC 1993: US Albinoleffe Draw No Bet (1.98). Home favourite, draw covered. US Albinoleffe win chance 44% against 30% for Treviso FBC 1993, with a 27% draw risk the stake is refunded on. US Albinoleffe: 10th in the table (27 scored, 22 conceded in 15), last five WLLWD, at home 1.29 scored and 1.57 conceded per game, 2 clean sheets in 15. Treviso FBC 1993: 5th in the table (15 scored, 12 conceded in 15), last five WLWLW, away 1 scored and 1.29 conceded per game, 7 clean sheets in 15. Head to head averages 2 goals, US Albinoleffe winning 38% of meetings. Head to head: 8 meetings averaging 2.00 goals pull the total 2.72 -> 2.51. Our blended chance is 49% against 47% implied by the price.
- Key data: Expected goals: 1.4 + 1.11 = 2.51; Win / draw / lose: 44% / 27% / 30%; First-half share: 43%; Recent games over 2.5: 50%; Both scored (recent): 50%; Corners per game: 9.1 (weaker side 9); Head to head goals: 2 per game; Bookings per game: 4.5 expected (league 4.3); Referee: Riccardo Dasso (no card record on file); Weather: rain 0 mm, wind 4 km/h, 6 C; Adjusted for: Head to head: 8 meetings averaging 2.00 goals pull the total 2.72 -> 2.51
- Caveats: altitude 198.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: thin edge: gd +0.29 and the price favours away / goal difference +0.29 backs US Albinoleffe (win/draw/lose 44%/27%/30%)
- Runner-up story market: Both Halves Under 1.5 - No; result: 3-3 (2 src) **PUSH**

**Atletico Porcuna CF v UD Torre Del Mar** (Tercera Federacion, Group 9, 17:00 UTC) - Under 3.5 Goals @1.21 - story LEAN_GOALS (Model lean: goals), strength 16 pct, band Lean
- Rationale (engine): Atletico Porcuna CF v UD Torre Del Mar: Under 3.5 Goals (1.21). Model lean: goals. Expected goals Atletico Porcuna CF 1.13 + UD Torre Del Mar 1.26 = 2.38. Atletico Porcuna CF: 14th in the table (13 scored, 23 conceded in 12), last five LLDDD, at home 1.33 scored and 1 conceded per game, 1 clean sheets in 6. UD Torre Del Mar: 13th in the table (10 scored, 12 conceded in 12), last five DLWDD, away 1 scored and 1 conceded per game, 1 clean sheets in 4. Head to head averages 2.9 goals, Atletico Porcuna CF winning 38% of meetings. Head to head: 8 meetings averaging 2.88 goals pull the total 2.19 -> 2.38. No total is clearly high or low, so this is the side of the goals line the data leans to. Our blended chance is 77% against 76% implied by the price.
- Key data: Expected goals: 1.13 + 1.26 = 2.38; Win / draw / lose: 33% / 28% / 39%; First-half share: 45%; Recent games over 2.5: 45%; Both scored (recent): 45%; Corners per game: 11.5 (weaker side 11.5); Head to head goals: 2.88 per game; Bookings per game: 7.1 expected (league 5.6); Weather: rain 0 mm, wind 5 km/h, 12 C; Adjusted for: Head to head: 8 meetings averaging 2.88 goals pull the total 2.19 -> 2.38
- Caveats: altitude 467.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: Under selection survived the AH pivot / 2.38 goals expected, selection needs goals
- Runner-up story market: BTTS - No; result: 0-0 (2 src) **WIN**

**Jwaaya FC v Safa SC** (Premier League, 18:00 UTC) - BTTS - No @1.75 - story BTTS_NO (One side may not score), strength 68 pct, band Medium
- Rationale (engine): Jwaaya FC v Safa SC: BTTS - No (1.75). One side may not score. Both teams scored in 35% of last games. Jwaaya FC: 1st in the table (15 scored, 2 conceded in 7), last five WLDWW, at home 2 scored and 0 conceded per game, 5 clean sheets in 7. Safa SC: 2nd in the table (14 scored, 4 conceded in 7), last five LDWWW, away 2.33 scored and 0.33 conceded per game, 3 clean sheets in 7. Head to head averages 2.7 goals, Jwaaya FC winning 67% of meetings. Our blended chance is 51% against 52% implied by the price.
- Key data: Expected goals: 1.31 + 1.11 = 2.41; Win / draw / lose: 41% / 27% / 31%; First-half share: 45%; Recent games over 2.5: 60%; Both scored (recent): 35%; Corners per game: 7.3 (weaker side 6.8); Head to head goals: 2.67 per game; Bookings per game: 3.2 expected (league 3.7)
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 1.31 / 1.11 goals
- Runner-up story market: none; result: 2-4 (SR) **LOSS**

**Viking FK v Vaalerenga IF** (Eliteserien, 18:15 UTC) - Viking FK or Over 2.5 - Yes @1.07 - story HOME_OR_OVER (Home side or goals), strength 99 pct, band Strong - **Top 20 leg**
- Rationale (engine): Viking FK v Vaalerenga IF: Viking FK or Over 2.5 - Yes (1.07). Home side or goals. Viking FK favoured (Expected goal difference +1.33 (Viking FK 2.47, Vaalerenga IF 1.15)) in a 3.62-goal fixture: the win alone, or 3+ goals, lands it. Viking FK: 2nd in the table (71 scored, 30 conceded in 27), last five LLWWL, at home 3.77 scored and 1.08 conceded per game, 7 clean sheets in 27. Vaalerenga IF: 8th in the table (44 scored, 49 conceded in 27), last five LLWLW, away 1.23 scored and 2.08 conceded per game, 4 clean sheets in 27. Head to head averages 3.4 goals, Viking FK winning 38% of meetings. Head to head: 8 meetings averaging 3.38 goals pull the total 3.72 -> 3.62. Our blended chance is 88% against 87% implied by the price.
- Key data: Expected goals: 2.47 + 1.15 = 3.62; Win / draw / lose: 66% / 17% / 17%; First-half share: 50%; Recent games over 2.5: 70%; Both scored (recent): 70%; Corners per game: 11.8 (weaker side 11.4); Head to head goals: 3.38 per game; Elo ratings (football-data): home 1818 v away 1530, implied win 81% / draw 11% / loss 7% (weight 24%; goal difference +2.13 from Elo, +1.06 from the goal models); Bookings per game: 3.8 expected (league 3.8); Referee: Marius Hansen Grotta (no card record on file); Adjusted for: Head to head: 8 meetings averaging 3.38 goals pull the total 3.72 -> 3.62
- Sources used: H2H, cards/discipline, football-data Elo, football-data rates, form/last-N, odds, referee, standings, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; football-data Elo 1818.0 v 1530.4
- Check: OK: 3.62 goals expected, selection needs goals
- Runner-up story market: Corners Over 9.5; result: 7-2 (SR) **WIN**

**AL Hilal (SDN) v Horoya AC** (CAF Champions League, 19:00 UTC) - Horoya AC +0.5 @3.0 - story AWAY_AH (Handicap on the away side the data backs), strength 57 pct, band Medium
- Rationale (engine): AL Hilal (SDN) v Horoya AC: Horoya AC +0.5 (3.00). Handicap on the away side the data backs. Both teams scored in 35% of last games. AL Hilal (SDN): 2nd in the table, last five WWWDW, 2 clean sheets in 2. Horoya AC: 2nd in the table, last five WWWLL, 1 clean sheets in 3. Horoya AC are the side the data backs: expected goals 1.00 v 1.04 (difference +0.04); handicap +0.5 still clears by 0.54. Our blended chance is 34% against 31% implied by the price.
- Key data: Expected goals: 1 + 1.04 = 2.05; Win / draw / lose: 34% / 30% / 36%; First-half share: 38%; Recent games over 2.5: 35%; Both scored (recent): 35%; Corners per game: 10.6 (weaker side 10.5); Bookings per game: 4.4 expected (league 3.2); Weather: rain 0 mm, wind 13 km/h, 30 C
- Caveats: altitude 389.0 m; long trip (5044 km)
- Sources used: cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy-recent5; no football-data match
- Check: FLAG: thin edge: gd -0.04 and the price favours home; pivot to a side market on a near-level fixture (gd -0.04): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Horoya AC handicap, goal difference -0.04
- Runner-up story market: none; result: 0-0 (2 src) **WIN**

**USM Alger v AS Real Bamako** (CAF Confederations Cup, 19:00 UTC) - BTTS - No @1.31 - story BTTS_NO (One side may not score), strength 68 pct, band Medium
- Rationale (engine): USM Alger v AS Real Bamako: BTTS - No (1.31). One side may not score. Both teams scored in 35% of last games. USM Alger: 1st in the table, last five WLWWD. AS Real Bamako: 1st in the table, last five WWDLD, 0 clean sheets in 1. Our blended chance is 66% against 70% implied by the price.
- Key data: Expected goals: 1.27 + 1.22 = 2.49; Win / draw / lose: 37% / 27% / 35%; First-half share: 50%; Recent games over 2.5: 40%; Both scored (recent): 35%; Corners per game: 10.2 (weaker side 9.8); Bookings per game: 3 expected (league 2.9); Weather: rain 0 mm, wind 4 km/h, 16 C
- Caveats: altitude 20.0 m
- Sources used: cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy-recent5/google_ai; no football-data match
- Check: FLAG: BTTS No survived the AH pivot / each side expected 1.27 / 1.22 goals
- Runner-up story market: none; result: 1-0 (2 src) **WIN**

**CD Armenio v Arsenal de Sarandi** (Primera B, 20:00 UTC) - Arsenal de Sarandi +0.5 @1.36 - story AWAY_AH (Handicap on the away side the data backs), strength 74 pct, band Medium
- Rationale (engine): CD Armenio v Arsenal de Sarandi: Arsenal de Sarandi +0.5 (1.36). Handicap on the away side the data backs. Expected goals CD Armenio 0.92 + Arsenal de Sarandi 1.01 = 1.93. CD Armenio: 8th in the table (43 scored, 40 conceded in 42), last five DWDLD, at home 1.05 scored and 0.71 conceded per game, 19 clean sheets in 43. Arsenal de Sarandi: 2nd in the table (56 scored, 28 conceded in 42), last five WWDWD, away 0.81 scored and 0.57 conceded per game, 20 clean sheets in 44. Head to head averages 1.5 goals, CD Armenio winning 0% of meetings. Last games clearing 2.5 goals: 35%. League over 2.5 rate 33%. Head to head averages 1.50 goals. Our blended chance is 67% against 68% implied by the price.
- Key data: Expected goals: 0.92 + 1.01 = 1.93; Win / draw / lose: 32% / 31% / 36%; First-half share: 46%; Recent games over 2.5: 35%; Both scored (recent): 40%; Corners per game: 8.4 (weaker side 7.8); Head to head goals: 1.5 per game; Bookings per game: 7.4 expected (league 5.5); Weather: rain 0 mm, wind 16 km/h, 33 C
- Caveats: altitude 7.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/google_ai; no football-data match
- Check: FLAG: pivot to a side market on a near-level fixture (gd -0.09): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Arsenal de Sarandi handicap, goal difference -0.09
- Runner-up story market: none; result: 0-0 (2 src) **WIN**

**Union Touarga v Kawkab Athletic Club of Marrakech** (Botola Pro D1, 20:00 UTC) - Kawkab Athletic Club of Marrakech +0.5 @1.49 - story AWAY_AH (Handicap on the away side the data backs), strength 98 pct, band Strong - **Top 20 leg**
- Rationale (engine): Union Touarga v Kawkab Athletic Club of Marrakech: Kawkab Athletic Club of Marrakech +0.5 (1.49). Handicap on the away side the data backs. Union Touarga expected only 0.46 goals from the combined data. Union Touarga: 10th in the table (4 scored, 6 conceded in 7), last five LDLLD, at home 0.5 scored and 1 conceded per game, 2 clean sheets in 7. Kawkab Athletic Club of Marrakech: 2nd in the table (10 scored, 6 conceded in 7), last five WWDWW, away 1 scored and 0 conceded per game, 3 clean sheets in 7. Head to head averages 2.5 goals, Union Touarga winning 0% of meetings. Head to head: 6 meetings averaging 2.50 goals pull the total 1.52 -> 1.75. Kawkab Athletic Club of Marrakech are the side the data backs: expected goals 0.46 v 1.28 (difference +0.82); handicap +0.5 still clears by 1.32. Our blended chance is 62% against 63% implied by the price.
- Key data: Expected goals: 0.46 + 1.28 = 1.75; Win / draw / lose: 13% / 29% / 57%; First-half share: 50%; Recent games over 2.5: 30%; Both scored (recent): 50%; Corners per game: 6.8 (weaker side 6.4); Head to head goals: 2.5 per game; Bookings per game: 5.2 expected (league 4.5); Weather: rain 0 mm, wind 4 km/h, 15 C; Adjusted for: Head to head: 6 meetings averaging 2.50 goals pull the total 1.52 -> 1.75
- Caveats: altitude 32.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source gismo-proxy/gismo-proxy; no football-data match
- Check: OK: pivot from Under/BTTS-No to Kawkab Athletic Club of Marrakech handicap, goal difference -0.82
- Runner-up story market: none; result: 2-0 (2 src) **LOSS**

**Club Olimpo v Douglas Haig** (Torneo Federal A, 23:00 UTC) - Douglas Haig +0.5 @1.84 - story AWAY_AH (Handicap on the away side the data backs), strength 21 pct, band Lean
- Rationale (engine): Club Olimpo v Douglas Haig: Douglas Haig +0.5 (1.84). Handicap on the away side the data backs. Douglas Haig expected only 1.16 goals from the combined data. Club Olimpo: last five DDDWD, 17 clean sheets in 29. Douglas Haig: 1st in the table (22 scored, 15 conceded in 18), last five DDWWL, away 1 scored and 1.11 conceded per game, 14 clean sheets in 28. Head to head averages 2.4 goals, Club Olimpo winning 20% of meetings. Head to head: 5 meetings averaging 2.40 goals pull the total 2.13 -> 2.18. Douglas Haig are the side the data backs: expected goals 1.03 v 1.16 (difference +0.13); handicap +0.5 still clears by 0.63. Our blended chance is 54% against 51% implied by the price.
- Key data: Expected goals: 1.03 + 1.16 = 2.18; Win / draw / lose: 32% / 29% / 39%; First-half share: 40%; Recent games over 2.5: 40%; Both scored (recent): 50%; Corners per game: 8.1 (weaker side 7.9); Head to head goals: 2.4 per game; Bookings per game: 3 expected (league 4.8); Weather: rain 0.9 mm, wind 11 km/h, 27 C; Adjusted for: Head to head: 5 meetings averaging 2.40 goals pull the total 2.13 -> 2.18
- Caveats: altitude 22.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, standings, venue splits; xG source google_ai/gismo-proxy-recent5; no football-data match
- Check: FLAG: thin edge: gd -0.13 and the price favours home; pivot to a side market on a near-level fixture (gd -0.13): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Douglas Haig handicap, goal difference -0.13
- Runner-up story market: none; result: not finished / unresolved

**Audax Italiano v CD Palestino** (Primera Division, 23:30 UTC) - Audax Italiano +0.5 @1.43 - story HOME_AH (Handicap on the home side the data backs), strength 50 pct, band Medium
- Rationale (engine): Audax Italiano v CD Palestino: Audax Italiano +0.5 (1.43). Handicap on the home side the data backs. Expected goals Audax Italiano 1.13 + CD Palestino 0.99 = 2.12. Audax Italiano: 13th in the table (30 scored, 39 conceded in 28), last five LLLDD, at home 1.43 scored and 1.07 conceded per game, 9 clean sheets in 28. CD Palestino: 9th in the table (39 scored, 39 conceded in 28), last five LLLDD, away 0.86 scored and 1.71 conceded per game, 5 clean sheets in 28. Head to head averages 2.5 goals, Audax Italiano winning 50% of meetings. Head to head: 8 meetings averaging 2.50 goals pull the total 1.96 -> 2.12. Last games clearing 2.5 goals: 30%. League over 2.5 rate 54%. Head to head averages 2.50 goals. Our blended chance is 67% against 65% implied by the price.
- Key data: Expected goals: 1.13 + 0.99 = 2.12; Win / draw / lose: 39% / 30% / 31%; First-half share: 48%; Recent games over 2.5: 30%; Both scored (recent): 45%; Corners per game: 10.8 (weaker side 9.8); Head to head goals: 2.5 per game; Bookings per game: 6.2 expected (league 5.6); Referee: Juan Lara (no card record on file); Weather: rain 0 mm, wind 8 km/h, 23 C; Adjusted for: Head to head: 8 meetings averaging 2.50 goals pull the total 1.96 -> 2.12
- Caveats: altitude 630.0 m
- Sources used: H2H, cards/discipline, form/last-N, odds, referee, standings, weather, xG; present but unused: congestion, corners/cards specials, injuries/availability, venue splits; xG source google_ai/gismo-proxy; no football-data match
- Check: FLAG: pivot to a side market on a near-level fixture (gd +0.14): the original Under/BTTS-No was a totals claim / pivot from Under/BTTS-No to Audax Italiano handicap, goal difference +0.14
- Runner-up story market: none; result: not finished / unresolved


### 3.2 Fixtures with no selection

| KO | League | Match | Group | Reason |
|---|---|---|---|---|
| 10:30 | Segunda Federacion | CF Intercity v SCR Pena Deportiva | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (AWAY_TEAM_UNDER: no team total price) |
| 10:30 | Segunda Federacion | Sevilla Atletico v CD Don Benito | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (BH_UNDER_NO: no both-halves-under price; HALVES_HIGH: no first-half line priced) |
| 11:00 | Cambodian Premier League | Life FC v Visakha FC | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (GOALS_HIGH: no totals Over line priced; BH_UNDER_NO: no both-halves-under price) |
| 13:00 | Gamma Ethniki | PAS Giannina v Makedonikos Siatistas | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (BH_UNDER_NO: no both-halves-under price) |
| 13:30 | Serie D, Group A | Celle Varazze v Asti Calcio | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (BTTS_NO: no BTTS price; CORNERS_HIGH: no corners Over line priced) |
| 13:30 | Serie D, Group G | ASD Sarnese 1926 v Cynthia | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (CORNERS_HIGH: no corners Over line priced; BH_UNDER_NO: no both-halves-under price) |
| 14:00 | Premier League | Gaborone United v Mochudi Centre Chiefs | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (AWAY_TEAM_UNDER: no team total price) |
| 14:00 | Nationale 1 VV | Oud-Heverlee Leuven v KFC Mandel United | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (BH_UNDER_NO: no both-halves-under price; GOALS_HIGH: no totals Over line priced) |
| 16:00 | CAF Confederations Cup | CS Sfaxien v Black Bulls FC | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (GOALS_LOW: no totals Under line priced; BTTS_NO: no BTTS price) |
| 20:00 | Liga 2 | Union Comercio v Carlos Mannucci | No marketable story in the combined data | story: the combined data tells no marketable story on this fixture (GOALS_LOW: no totals Under line priced; AWAY_TEAM_UNDER: no team total price) |
| 08:30 | Championship | PSIS Semarang v PSGC Ciamis | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 10:00 | Super League | Kibera Soccer v Soy United FC | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 10:30 | Premier League | Tainan City v New Taipei Hang Yuan | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 11:00 | Premier League | Taichung Rock FC v FC Kaohsiung | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 11:00 | Leinster Senior League, Senior Division | Lucan United FC v Tolka Rovers | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 11:00 | Super League | Kisumu All Stars FC v Nairobi City Stars FC | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 12:00 | Championship | Kendal Tornado FC v Persiba Balikpapan | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 12:00 | Leinster Senior League, Senior Division | Killester Donnycarney F.C v Malahide United | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 12:00 | Super League | Equity FC v MOFA FC | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 12:00 | Super League | Sofapaka FC v Kibera Black Stars | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 14:00 | Allsvenskan | IFK Goteborg v IK Sirius | Too little data | insufficient stats: no expected-goals estimate (no goals model or venue split in the combined data) |
| 19:00 | Liga Mayor | Salcedo FC v Moca FC | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 21:00 | Primera Division | CD Mictlan v Nueva Santa Rosa Cdf | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 22:00 | Segunda Division | Deportes Rengo v CD Provincial Ovalle FC | Too little data | insufficient stats: venue matches home 0, away 0 (need 1) |
| 08:45 | Liga A1 | Negeri Sembilan II v Um Damansara United | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 09:15 | FNL | SK Slavia Prague B v FK Arsenal Ceska Lipa | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 09:30 | U19 Super League | OFI v FC Levadiakos | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U19 European Championship, Women, Qualification | North Macedonia v Azerbaijan | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U19 DFB Nachwuchsliga | Bayern Munich v TSV 1860 Munich | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U19 DFB Nachwuchsliga | Borussia Dortmund v Fortuna Dusseldorf | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U19 DFB Nachwuchsliga | FC Schalke 04 v Rot-Weiss Oberhausen | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U21 Premier Liga 2 | FC Dynamo Kyiv v FC Chernomorets Odessa | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U21 Premier Liga 2 | Obolon-D Kyiv v Zorya Lugansk | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | CLJ | Arka Gdynia v Rakow Czestochowa U19 | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U19 1. Liga | Zemplin Michalovce v Tatran Presov | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U19 National | RC Strasbourg Alsace v Paris FC | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U19 PAF Ligi | Eyupspor v Istanbul Basaksehir FK | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:00 | U19 Super League | POT Iraklis v Panaitolikos | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:30 | Tercera Federacion, Group 7 | AD Torrejon CF v CD Leganes B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:30 | Tercera Federacion, Group 7 | Siello Nuevo Boadilla FC v Rayo Vallecano B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:30 | Primera Division Reserve, Clausura | Sportivo Trinidense v Recoleta FC Reserve | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 10:30 | U19 Division de Honor Juvenil | Villarreal CF v RCD Mallorca | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | U19 European Championship, Women, Qualification | Sweden v Turkiye | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | MFL, Division A | FK Nizhny Novgorod v Kirovets-Voskhozhdeniye Youth | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | Segunda Federacion | Puente Genil FC v CD Tenerife B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | Segunda Federacion | UD Logrones B v Naxara CD | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | Liga Portugal 2 | FC Penafiel v SL Benfica B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | Tercera Federacion, Group 10 | Cordoba CF B v Sevilla FC C | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | Tercera Federacion, Group 8 | Unionistas de Salamanca CF B v CD Colegios Diocesanos | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | Tercera Federacion, Group 9 | UD Almeria B v Arenas Armilla CD | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | III Liga, Group 1 | Lechia Tomaszow Mazowiecki v Wisla Plock II | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | III Liga, Group 1 | Widzew Lodz II v Zabkovia Zabki | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | U19 1. Liga | MFK Ruzomberok v Slovan Bratislava | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | U19 National | AS Saint-Etienne v GFC Ajaccio | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | U19 National | US Colomiers v FC Borgo U19 | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | Primera Federacion, Women | UD Granadilla Tenerife Sur B v Real Sociedad San Sebastian B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | U19 Division de Honor Juvenil | Calavera CF v CD Utrera U19 | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | U19 Division de Honor Juvenil | CD Oberena v FC Barcelona | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | U19 Division de Honor Juvenil | Girona FC v Gimnastic Manresa CF | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | U19 Division de Honor Juvenil | Levante UD v CF Valencia | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:00 | U19 Division de Honor Juvenil | RS Gimnastica de Torrelavega v RC Deportivo De La Coruna | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:30 | Serie C, Group C | Barletta Calcio v Inter Milano U23 | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:30 | U19 Division de Honor Juvenil | CD Marina Youth v Real Aviles CF Sad | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:30 | U19 Division de Honor Juvenil | Las Rozas CF v Real Madrid | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 11:30 | U19 Division de Honor Juvenil | Rayo Vallecano v CF Trival Valderas Alcorcon | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 12:00 | MFL, Division A | Dinamo-Makhachkala Youth v Samara Kryliya Sovetov | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 12:00 | U19 Super League | Aris v Olympiacos Piraeus | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 12:00 | NB III | MTK Budapest II v Majosi SE | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 12:00 | U19 Division de Honor Juvenil | SD Leioa Youth v Real Sociedad | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 12:00 | U19 Division de Honor Juvenil | SD San Jose v CD Union Sur Yaiza | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 12:30 | Vtora Liga | PFC Ludogorets Razgrad II v PFC Rilski Sportist Samokov | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 12:45 | Super League 2 | Anagennisi Karditsas 1904 v Olympiacos Piraeus B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:00 | U19 European Championship, Women, Qualification | Serbia v Montenegro | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:00 | Regionalliga Bavaria | Bayern Munich II v Wacker Burghausen | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:00 | Regionalliga North | SV Drochtersen/Assel v Hamburger SV II | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:00 | Regionalliga Southwest | FSV Mainz II v FC 08 Homburg-Saar | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:00 | FA Cup, Women | Peterborough United Lfc v Rugby Borough Women | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | Serie C, Group A | Juventus Next Gen v Dolomiti Bellunesi | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | Serie D, Group B | Milan Futuro v Ssd Real Calepina FC | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | FNL | FC Banik Ostrava B v SK Kladno | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | U19 National | Amiens SC v US Orleans | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | U19 National | C Chartres Football v Valenciennes FC | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | U19 National | Dijon FCO v Sochaux-Montbeliard | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | U19 National | Paris Saint-Germain FC v FC Rouen U19 | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | U19 National | RC Lens v USL Dunkerque | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | U19 National | Stade Reims v FC Metz | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | U19 National | Union Sportive Cap D Ail U19 v AS Monaco | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 13:30 | U19 National | Versailles 78 FC U19 v US Quevilly-Rouen Metropole | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 14:00 | Liga Portugal 2 | FC Felgueiras 1932 v FC Porto B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 14:00 | U21 Premier League 2 | Manchester United U21 v Crystal Palace U21 | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 14:00 | Campionato Sammarinese | San Marino Academy v SP Tre Fiori | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 14:00 | U19 National | OGC Nice v AS Beziers | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 14:00 | Premier League, Women | Briton Ferry Women v The New Saints Women | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 14:00 | Nationale 1 ACFF | Sporting Charleroi B v Royale Union Tubize-Braine | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 14:30 | Tercera Federacion, Group 8 | CD Mirandes B v CD Calasanz | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 14:30 | U19 National | Montfermeil FC v Olympique Lyon | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:00 | Primera Federacion | CF Rayo Majadahonda v Real Madrid Castilla | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:00 | U21 Premier League 2 | Brighton & Hove Albion U21 v Southampton U21 | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:00 | Liga Portugal 3 | Vitoria Guimaraes B v Uniao SC Paredes | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:00 | U19 Campeonato Nacional | SL Benfica v FC Alverca | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:00 | U19 Division de Honor Juvenil | CF Badalona v CF Atletico de Monzon U19 | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:00 | U19 Division de Honor Juvenil | Marbella FC v Sevilla FC | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:00 | U19 Division de Honor Juvenil | SD Indautxu U19 v UD Logrones Promesas | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:00 | U19 Division de Honor Juvenil | Tomares UD v Real Betis Balompie | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:00 | U21 Liga MX | Deportivo Toluca FC v CF Monterrey U21 | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 15:30 | U19 Division de Honor Juvenil | Real Valladolid CF v SD Eibar | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 16:00 | Int. Friendly Games W | Peru v Dominican Republic | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 16:00 | Tercera Federacion, Group 13 | Aguilas FC B v FC Cartagena B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 16:00 | Tercera Federacion, Group 6 | CF Villarreal C v CD Eldense B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 16:00 | U21 Liga MX | Guadalajara v FC Juarez | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 16:30 | Serie C, Group B | Atalanta BC U23 v Forli FC | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 17:00 | Segunda Federacion | CE Manresa v Girona FC B | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 17:00 | U19 Division de Honor Juvenil | UE Sant Andreu v CA Osasuna | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 17:30 | U19 European Championship, Women, Qualification | Finland v Portugal | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 18:00 | Int. Friendly Games W | Malta v Kosovo | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 18:00 | Primera Division, Reserves | CD Fas v AD Isidro Metapan | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 21:00 | Primera Division, Reserves | CD Inca Aruba U20 v CD Platense | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |
| 23:15 | Int. Friendly Games W | Argentina v Germany | Youth, women's or reserve fixture | non-senior: youth / women / reserve fixture, no story is told |

## 4. Results backtest

Hit rate counts a refund (push) as neither a win nor a loss. "Flat return" = stake 1 unit on every graded leg; a refund returns the stake. "Price chance" = 1 / odds (includes the bookmaker margin).

### 4.1 Overall and by family

| Group | Graded | Won | Refund | Lost | Hit rate (refunds out) | Flat return per 1 unit | Mean odds | Model chance / price chance |
|---|---|---|---|---|---|---|---|---|
| **All selections** | 480 | 287 | 39 | 154 | 65.1% | -2.0% | 1.57 | 61% / 67% |
| RESULT_HANDICAP | 270 | 156 | 39 | 75 | 67.5% | +0.3% | 1.57 | 62% / 67% |
| GOALS | 91 | 56 | 0 | 35 | 61.5% | -3.4% | 1.63 | 60% / 64% |
| HALVES | 80 | 52 | 0 | 28 | 65.0% | -7.4% | 1.44 | 66% / 70% |
| BTTS | 31 | 18 | 0 | 13 | 58.1% | -1.4% | 1.69 | 55% / 60% |
| CORNERS | 7 | 4 | 0 | 3 | 57.1% | -14.4% | 1.52 | 62% / 66% |
| TEAM_GOALS | 1 | 1 | 0 | 0 | 100.0% | +4.0% | 1.04 | 90% / 96% |

### 4.2 By story

| Group | Graded | Won | Refund | Lost | Hit rate (refunds out) | Flat return per 1 unit | Mean odds | Model chance / price chance |
|---|---|---|---|---|---|---|---|---|
| HOME_DNB | 85 | 55 | 20 | 10 | 84.6% | +10.0% | 1.42 | 66% / 73% |
| BH_UNDER_NO | 80 | 52 | 0 | 28 | 65.0% | -7.4% | 1.44 | 66% / 70% |
| AWAY_DNB | 60 | 30 | 15 | 15 | 66.7% | +6.9% | 1.68 | 57% / 63% |
| GOALS_HIGH | 50 | 26 | 0 | 24 | 52.0% | -8.6% | 1.76 | 55% / 58% |
| LEAN_RESULT | 38 | 23 | 0 | 15 | 60.5% | -5.3% | 1.66 | 59% / 64% |
| AWAY_AH | 19 | 10 | 0 | 9 | 52.6% | -12.2% | 1.66 | 59% / 63% |
| AWAY_COVER | 18 | 8 | 3 | 7 | 53.3% | -12.8% | 1.65 | 60% / 61% |
| LEAN_BTTS | 14 | 6 | 0 | 8 | 42.9% | -23.5% | 1.78 | 52% / 57% |
| LEAN_GOALS | 13 | 7 | 0 | 6 | 53.8% | -11.6% | 1.72 | 56% / 60% |
| HOME_OR_OVER | 12 | 10 | 0 | 2 | 83.3% | -4.1% | 1.19 | 78% / 85% |
| HOME_DOMINANT | 11 | 7 | 0 | 4 | 63.6% | -9.7% | 1.59 | 61% / 67% |
| BTTS_YES | 11 | 9 | 0 | 2 | 81.8% | +36.9% | 1.63 | 57% / 62% |
| GOALS_LOW | 11 | 9 | 0 | 2 | 81.8% | +33.7% | 1.63 | 57% / 62% |
| HOME_AH | 11 | 5 | 0 | 6 | 45.5% | -41.0% | 1.47 | 66% / 70% |
| HOME_COVER | 9 | 7 | 1 | 1 | 87.5% | +47.4% | 1.73 | 62% / 63% |
| HOME_TO_NIL | 8 | 3 | 0 | 5 | 37.5% | -50.1% | 1.59 | 61% / 67% |
| AWAY_TO_NIL | 7 | 5 | 0 | 2 | 71.4% | +8.1% | 1.65 | 58% / 66% |
| CORNERS_HIGH | 7 | 4 | 0 | 3 | 57.1% | -14.4% | 1.52 | 62% / 66% |
| BTTS_NO | 6 | 3 | 0 | 3 | 50.0% | -20.0% | 1.62 | 56% / 63% |
| AWAY_OR_OVER | 5 | 4 | 0 | 1 | 80.0% | -9.4% | 1.17 | 78% / 86% |
| HOME_WEH | 3 | 3 | 0 | 0 | 100.0% | +18.7% | 1.19 | 75% / 85% |
| AWAY_WEH | 1 | 0 | 0 | 1 | 0.0% | -100.0% | 1.29 | 68% / 78% |
| HOME_TEAM_UNDER | 1 | 1 | 0 | 0 | 100.0% | +4.0% | 1.04 | 90% / 96% |

### 4.3 By conviction band and by odds bucket

| Group | Graded | Won | Refund | Lost | Hit rate (refunds out) | Flat return per 1 unit | Mean odds | Model chance / price chance |
|---|---|---|---|---|---|---|---|---|
| Band Strong | 141 | 85 | 19 | 37 | 69.7% | -1.3% | 1.47 | 65% / 71% |
| Band Medium | 160 | 102 | 9 | 49 | 67.5% | +1.6% | 1.56 | 62% / 67% |
| Band Lean | 179 | 100 | 11 | 68 | 59.5% | -5.7% | 1.65 | 58% / 63% |
| Odds 1.0-1.2 | 51 | 45 | 4 | 2 | 95.7% | +6.9% | 1.12 | 80% / 89% |
| Odds 1.2-1.4 | 119 | 87 | 8 | 24 | 78.4% | +1.3% | 1.30 | 70% / 77% |
| Odds 1.4-1.6 | 123 | 62 | 12 | 49 | 55.9% | -15.3% | 1.50 | 62% / 67% |
| Odds 1.6-2.0 | 137 | 66 | 11 | 60 | 52.4% | -7.4% | 1.77 | 53% / 57% |
| Odds 2.0-3.0 | 47 | 25 | 4 | 18 | 58.1% | +24.4% | 2.22 | 43% / 45% |
| Odds 3.0-up | 3 | 2 | 0 | 1 | 66.7% | +100.0% | 3.13 | 35% / 32% |

### 4.4 Sub-groups that bear on the owner decisions

| Group | Graded | Won | Refund | Lost | Hit rate (refunds out) | Flat return per 1 unit | Mean odds | Model chance / price chance |
|---|---|---|---|---|---|---|---|---|
| Top 40 (Stats Best board) | 35 | 17 | 9 | 9 | 65.4% | +0.5% | 1.53 | 62% / 67% |
| Under/BTTS-No pivoted to a handicap | 30 | 15 | 0 | 15 | 50.0% | -22.8% | 1.59 | 61% / 65% |
| - pivot on a near-level fixture (goal difference under 0.25) | 23 | 10 | 0 | 13 | 43.5% | -27.3% | 1.67 | 59% / 62% |
| - pivot with a clear side (0.25 or more) | 7 | 5 | 0 | 2 | 71.4% | -7.7% | 1.33 | 71% / 76% |
| Under/BTTS-No kept (no handicap priced) | 26 | 17 | 0 | 9 | 65.4% | +4.9% | 1.65 | 56% / 61% |
| "Lean" fallback picks (no told story) | 65 | 36 | 0 | 29 | 55.4% | -10.5% | 1.69 | 57% / 62% |
| Selections with a logic flag | 59 | 33 | 2 | 24 | 57.9% | -1.3% | 1.73 | 55% / 60% |
| Selections with no flag | 421 | 254 | 37 | 130 | 66.1% | -2.1% | 1.54 | 62% / 68% |
| Home side picks (DNB/AH/1X2/WEH/nil) | 118 | 73 | 20 | 25 | 74.5% | -0.4% | 1.45 | 66% / 72% |
| Away side picks (DNB/AH/1X2/WEH/nil) | 87 | 45 | 15 | 27 | 62.5% | +1.6% | 1.67 | 58% / 63% |
| Fixtures with football-data Elo available | 86 | 53 | 4 | 29 | 64.6% | -2.2% | 1.55 | 63% / 67% |

### 4.5 Simple alternatives on the same fixtures

Each alternative is graded on the same finished fixtures at the 08:50 UTC snapshot price. These are what the same data (or just the price) would have picked with no story logic at all. Small sample: read as direction, not proof.

| Alternative | n | Won | Refund | Lost | Hit rate | Flat return | Mean odds | Engine on the same fixtures (hit / return) |
|---|---|---|---|---|---|---|---|---|
| Draw No Bet on the side the engine's own expected goals favour | 401 | 196 | 112 | 93 | 67.8% | -2.1% | 1.65 | 66.9% / -2.0% |
| Draw No Bet on the price favourite | 401 | 212 | 112 | 77 | 73.4% | -0.1% | 1.42 | 66.9% / -2.0% |
| Draw No Bet on the football-data Elo side (+60 home) | 86 | 42 | 21 | 23 | 64.6% | -2.8% | 1.59 | 64.6% / -2.2% |
| Over/Under 2.5 in the direction of the engine's expected total | 467 | 260 | 0 | 207 | 55.7% | -5.7% | 1.74 | 64.7% / -2.8% |

### 4.6 Calibration: does the model chance match what happened?

| Model chance | Legs (refunds out) | Won | Mean model chance | Mean price chance |
|---|---|---|---|---|
| 0%-50% | 73 | 47.9% | 44.8% | 47.9% |
| 50%-60% | 118 | 58.5% | 55.1% | 59.0% |
| 60%-70% | 145 | 60.7% | 64.7% | 70.1% |
| 70%-80% | 85 | 88.2% | 74.5% | 81.5% |
| 80%-90% | 20 | 100.0% | 83.9% | 92.4% |

### 4.7 Standing slips, leg by leg

**STATS_TOP20** - 20 legs, total odds 173.2; {'win': 12, 'push': 5, 'pending': 1, 'loss': 2}. Slip LOST (at least one leg lost).

| KO (UTC) | Match | Leg | Odds | Score | Result |
|---|---|---|---|---|---|
| 11:00 | Mendiola FC v Philippine Army | Both Halves Under 1.5 - No | 1.09 | 7-1 | WIN |
| 15:30 | Stella Club D'Adjame v Club Omnisports de Korhogo | Stella Club D'Adjame Draw No Bet | 1.47 | 2-1 | WIN |
| 09:45 | USC Paloma Hamburg v Ht 16 Hamburg | Over 2.5 Goals | 1.19 | 1-3 | WIN |
| 12:30 | Moyale Barracks v Big Bullets | Big Bullets Draw No Bet | 1.31 | 1-1 | PUSH |
| 15:00 | Atert Bissen v FC Differdange 03 | Both Halves Under 1.5 - No | 1.31 | - | PENDING |
| 09:00 | Ispe FC v Chinland FC | BTTS - Yes | 1.22 | 2-1 | WIN |
| 19:00 | NEC Nijmegen v FC Twente Enschede | FC Twente Enschede Over 1.5 Goals | 1.5 | 0-1 | LOSS |
| 11:30 | Young Lions FC v Lion City Sailors FC | Both Halves Under 1.5 - No | 1.06 | 1-2 | WIN |
| 16:00 | Atletico Petroleos de Luanda v FC Nouadhibou | Atletico Petroleos de Luanda Draw No Bet | 1.08 | 0-0 | PUSH |
| 18:15 | Viking FK v Vaalerenga IF | Viking FK or Over 2.5 - Yes | 1.07 | 7-2 | WIN |
| 12:30 | FC Viktoria Cologne v Fortuna Cologne | FC Viktoria Cologne Over 1.5 Goals | 1.54 | 4-1 | WIN |
| 11:00 | CD Ibiza Islas Pitiusas v CD Llosetense | BTTS - No | 1.64 | 0-0 | WIN |
| 16:00 | SK Brann v Kristiansund BK | Both Halves Under 1.5 - No | 1.19 | 2-0 | WIN |
| 16:00 | Cotillas CD v CF Santomera | CF Santomera Draw No Bet | 1.25 | 0-0 | PUSH |
| 16:30 | FK Borac Banja Luka v FK Sarajevo | FK Sarajevo +1 | 1.71 | 3-2 | PUSH |
| 15:00 | Gimnastic de Tarragona v CD Teruel | Gimnastic de Tarragona Draw No Bet | 1.43 | 0-0 | PUSH |
| 13:00 | Al-Shamal v Al Rayyan SC | Both Halves Under 1.5 - No | 1.25 | 2-2 | WIN |
| 15:00 | FC Una Strassen v Swift Hesperange | FC Una Strassen to win | 1.03 | 2-1 | WIN |
| 20:00 | Union Touarga v Kawkab Athletic Club of Marrakech | Kawkab Athletic Club of Marrakech +0.5 | 1.49 | 2-0 | LOSS |
| 11:15 | ADO Den Haag v FC Utrecht | Both Halves Under 1.5 - No | 1.34 | 3-4 | WIN |

**STATS_ODDS100** - 19 legs, total odds 129.3; {'win': 11, 'push': 5, 'pending': 1, 'loss': 2}. Slip LOST (at least one leg lost).

| KO (UTC) | Match | Leg | Odds | Score | Result |
|---|---|---|---|---|---|
| 11:00 | Mendiola FC v Philippine Army | Both Halves Under 1.5 - No | 1.09 | 7-1 | WIN |
| 15:30 | Stella Club D'Adjame v Club Omnisports de Korhogo | Stella Club D'Adjame Draw No Bet | 1.47 | 2-1 | WIN |
| 09:45 | USC Paloma Hamburg v Ht 16 Hamburg | Over 2.5 Goals | 1.19 | 1-3 | WIN |
| 12:30 | Moyale Barracks v Big Bullets | Big Bullets Draw No Bet | 1.31 | 1-1 | PUSH |
| 15:00 | Atert Bissen v FC Differdange 03 | Both Halves Under 1.5 - No | 1.31 | - | PENDING |
| 09:00 | Ispe FC v Chinland FC | BTTS - Yes | 1.22 | 2-1 | WIN |
| 19:00 | NEC Nijmegen v FC Twente Enschede | FC Twente Enschede Over 1.5 Goals | 1.5 | 0-1 | LOSS |
| 11:30 | Young Lions FC v Lion City Sailors FC | Both Halves Under 1.5 - No | 1.06 | 1-2 | WIN |
| 16:00 | Atletico Petroleos de Luanda v FC Nouadhibou | Atletico Petroleos de Luanda Draw No Bet | 1.08 | 0-0 | PUSH |
| 18:15 | Viking FK v Vaalerenga IF | Viking FK or Over 2.5 - Yes | 1.07 | 7-2 | WIN |
| 12:30 | FC Viktoria Cologne v Fortuna Cologne | FC Viktoria Cologne Over 1.5 Goals | 1.54 | 4-1 | WIN |
| 11:00 | CD Ibiza Islas Pitiusas v CD Llosetense | BTTS - No | 1.64 | 0-0 | WIN |
| 16:00 | SK Brann v Kristiansund BK | Both Halves Under 1.5 - No | 1.19 | 2-0 | WIN |
| 16:00 | Cotillas CD v CF Santomera | CF Santomera Draw No Bet | 1.25 | 0-0 | PUSH |
| 16:30 | FK Borac Banja Luka v FK Sarajevo | FK Sarajevo +1 | 1.71 | 3-2 | PUSH |
| 15:00 | Gimnastic de Tarragona v CD Teruel | Gimnastic de Tarragona Draw No Bet | 1.43 | 0-0 | PUSH |
| 13:00 | Al-Shamal v Al Rayyan SC | Both Halves Under 1.5 - No | 1.25 | 2-2 | WIN |
| 15:00 | FC Una Strassen v Swift Hesperange | FC Una Strassen to win | 1.03 | 2-1 | WIN |
| 20:00 | Union Touarga v Kawkab Athletic Club of Marrakech | Kawkab Athletic Club of Marrakech +0.5 | 1.49 | 2-0 | LOSS |

**STATS_ODDS1000** - 25 legs, total odds 1,106.0; {'win': 15, 'push': 6, 'pending': 1, 'loss': 3}. Slip LOST (at least one leg lost).

| KO (UTC) | Match | Leg | Odds | Score | Result |
|---|---|---|---|---|---|
| 11:00 | Mendiola FC v Philippine Army | Both Halves Under 1.5 - No | 1.09 | 7-1 | WIN |
| 15:30 | Stella Club D'Adjame v Club Omnisports de Korhogo | Stella Club D'Adjame Draw No Bet | 1.47 | 2-1 | WIN |
| 09:45 | USC Paloma Hamburg v Ht 16 Hamburg | Over 2.5 Goals | 1.19 | 1-3 | WIN |
| 12:30 | Moyale Barracks v Big Bullets | Big Bullets Draw No Bet | 1.31 | 1-1 | PUSH |
| 15:00 | Atert Bissen v FC Differdange 03 | Both Halves Under 1.5 - No | 1.31 | - | PENDING |
| 09:00 | Ispe FC v Chinland FC | BTTS - Yes | 1.22 | 2-1 | WIN |
| 19:00 | NEC Nijmegen v FC Twente Enschede | FC Twente Enschede Over 1.5 Goals | 1.5 | 0-1 | LOSS |
| 11:30 | Young Lions FC v Lion City Sailors FC | Both Halves Under 1.5 - No | 1.06 | 1-2 | WIN |
| 16:00 | Atletico Petroleos de Luanda v FC Nouadhibou | Atletico Petroleos de Luanda Draw No Bet | 1.08 | 0-0 | PUSH |
| 18:15 | Viking FK v Vaalerenga IF | Viking FK or Over 2.5 - Yes | 1.07 | 7-2 | WIN |
| 12:30 | FC Viktoria Cologne v Fortuna Cologne | FC Viktoria Cologne Over 1.5 Goals | 1.54 | 4-1 | WIN |
| 11:00 | CD Ibiza Islas Pitiusas v CD Llosetense | BTTS - No | 1.64 | 0-0 | WIN |
| 16:00 | SK Brann v Kristiansund BK | Both Halves Under 1.5 - No | 1.19 | 2-0 | WIN |
| 16:00 | Cotillas CD v CF Santomera | CF Santomera Draw No Bet | 1.25 | 0-0 | PUSH |
| 16:30 | FK Borac Banja Luka v FK Sarajevo | FK Sarajevo +1 | 1.71 | 3-2 | PUSH |
| 15:00 | Gimnastic de Tarragona v CD Teruel | Gimnastic de Tarragona Draw No Bet | 1.43 | 0-0 | PUSH |
| 13:00 | Al-Shamal v Al Rayyan SC | Both Halves Under 1.5 - No | 1.25 | 2-2 | WIN |
| 15:00 | FC Una Strassen v Swift Hesperange | FC Una Strassen to win | 1.03 | 2-1 | WIN |
| 20:00 | Union Touarga v Kawkab Athletic Club of Marrakech | Kawkab Athletic Club of Marrakech +0.5 | 1.49 | 2-0 | LOSS |
| 11:15 | ADO Den Haag v FC Utrecht | Both Halves Under 1.5 - No | 1.34 | 3-4 | WIN |
| 13:30 | Angelana 1930 v SC Trestina | Under 2.5 Goals | 1.6 | 1-0 | WIN |
| 21:30 | SC Internacional RS v Red Bull Bragantino SP | Corners Over 10.5 | 1.49 | 1-0 | WIN |
| 16:00 | IK Start v Sarpsborg 08 | Corners Over 10.5 | 1.73 | 2-1 | LOSS |
| 16:00 | Sekhukhune United v Siwelele FC | Sekhukhune United Draw No Bet | 1.37 | 0-0 | PUSH |
| 12:00 | Belediye Derincespor v Adana Demirspor | Both Halves Under 1.5 - No | 1.13 | 7-2 | WIN |

**STATS_BEST (Top 40 board)** - 40 legs: {'win': 18, 'push': 9, 'pending': 3, 'loss': 10}.


### 4.8 Every losing selection, with what the same data supported

"Alternatives" columns show how the simple alternatives of 4.5 settled on that fixture (W = won, P = refund, L = lost).

| Match | Selection @odds | Story (band) | Expected goals H+A | Score | Flags | Engine-side DNB | Price-fav DNB | O/U 2.5 by model | Elo-side DNB |
|---|---|---|---|---|---|---|---|---|---|
| Arema FC v Persebaya Surabaya (Super League) | Both Halves Under 1.5 - No @1.41 | BH_UNDER_NO (Lean) | 1.56+1.27 | 1-0 | - | W | L | L | - |
| Dagon Star United FC v Yangon United (National League) | BTTS - Yes @1.46 | LEAN_BTTS (Lean) | 1.53+1.53 | 0-4 | - | L | W | W | - |
| FC Hertha Wels v FAC Wien (2. Liga) | Both Halves Under 1.5 - No @1.5 | BH_UNDER_NO (Strong) | 1.56+1.74 | 0-2 | - | W | W | L | - |
| 12 Bingol Spor v Ankara Demirspor (2. Lig) | BTTS - No @2.15 | LEAN_BTTS (Lean) | 0.95+1.10 | 1-5 | BTTS No survived the AH pivot | W | W | L | - |
| 1922 Aksehir Spor Kulubu v Ayvalikgucu Belediyespor (3. Lig) | Over 2.5 Goals @1.55 | GOALS_HIGH (Medium) | 1.30+1.93 | 1-0 | - | L | L | L | - |
| Adana 1954 FK v Belediye Kutahyaspor (2. Lig) | Adana 1954 FK Draw No Bet @1.44 | HOME_DNB (Medium) | 1.45+1.03 | 2-3 | - | L | L | L | - |
| FC Orenburg v Rodina Moscow (Premier League) | FC Orenburg Draw No Bet @1.47 | HOME_DNB (Medium) | 1.32+0.85 | 1-2 | - | L | L | L | L |
| FC Torpedo Belaz Zhodino v FC Baranovichi (Vysshaya Liga) | FC Torpedo Belaz Zhodino +0.5 @1.33 | HOME_AH (Strong) | 1.45+1.10 | 1-2 | - | L | L | W | - |
| Karadeniz Eregli Belediye Spor v Duzcespor (3. Lig) | Duzcespor to win @1.68 | LEAN_RESULT (Lean) | 0.89+1.60 | 1-1 | - | P | P | W | - |
| Mazidagi Fosfat Spor v Karakopru Belediye SK (3. Lig) | Over 2.5 Goals @1.76 | GOALS_HIGH (Lean) | 1.73+1.30 | 2-0 | - | W | W | L | - |
| Slavia Mozyr v FC Brest (Vysshaya Liga) | Both Halves Under 1.5 - No @1.4 | BH_UNDER_NO (Medium) | 1.56+1.65 | 0-1 | - | W | W | L | - |
| Casalarreina CF v Comillas CF (Tercera Federacion, Group 16) | Over 1.5 Goals @1.2 | LEAN_GOALS (Lean) | 1.79+1.73 | 1-0 | - | W | W | L | - |
| Pendikspor v Igdir FK (1. Lig) | Igdir FK Draw No Bet @1.78 | AWAY_DNB (Medium) | 0.89+1.32 | 3-0 | - | L | L | L | - |
| SC Torrevieja CF v FC Jove Espanol San Vicente (Tercera Federacion, Group 6) | BTTS - No @1.76 | LEAN_BTTS (Lean) | 1.26+1.15 | 3-1 | BTTS No survived the AH pivot | W | W | L | - |
| Shabana FC v Ulinzi Stars FC (Premier League) | Ulinzi Stars FC +0.5 @1.55 | AWAY_AH (Lean) | 0.97+1.09 | 2-1 | thin edge: gd -0.12 and the price favours home; pivot to a side market on a near-level fixture (gd -0.12): the original Under/BTTS-No was a totals claim | L | W | L | - |
| Shamakhi FK v Gabala FK (Premier League) | Both Halves Under 1.5 - No @1.63 | BH_UNDER_NO (Lean) | 1.39+1.44 | 2-0 | - | L | W | L | - |
| CD Mostoles URJC v UD Sanse (Tercera Federacion, Group 7) | CD Mostoles URJC -1.5 @1.9 | HOME_DOMINANT (Strong) | 2.62+0.84 | 2-1 | - | W | W | W | - |
| UD Castellonense v Elche Ilicitano CF (Segunda Federacion) | Over 3.5 Goals @2.2 | GOALS_HIGH (Medium) | 1.95+1.50 | 1-0 | Over 3.5 selected with expected total 3.45 below the line | W | W | L | - |
| Aviles Stadium CF v UD Gijon Industrial (Tercera Federacion, Group 2) | BTTS - Yes @1.86 | LEAN_BTTS (Lean) | 1.35+1.42 | 0-2 | - | W | L | L | - |
| CD Virgen Del Camino v Palencia CF (Tercera Federacion, Group 8) | CD Virgen Del Camino Draw No Bet @1.78 | HOME_DNB (Strong) | 1.45+0.83 | 1-2 | - | L | L | L | - |
| Conil CF v CD Egabrense (Tercera Federacion, Group 10) | CD Egabrense Draw No Bet @2.05 | AWAY_DNB (Medium) | 1.06+1.49 | 1-0 | - | L | W | L | - |
| Dos Hermanas CF 1971 v Chiclana CF (Tercera Federacion, Group 10) | Dos Hermanas CF 1971 to win @1.31 | HOME_DOMINANT (Medium) | 2.45+1.32 | 1-1 | - | P | P | L | - |
| FC Kryvbas Kriviy Rih v Veres Rivne (Premier League) | Veres Rivne +0.5 @1.62 | AWAY_AH (Medium) | 1.25+1.27 | 2-0 | thin edge: gd -0.02 and the price favours home; pivot to a side market on a near-level fixture (gd -0.02): the original Under/BTTS-No was a totals claim | L | W | L | - |
| KS Hutnik Krakow SSA v Sandecja Nowy Sacz (II Liga) | BTTS - Yes @1.54 | BTTS_YES (Medium) | 1.29+1.32 | 0-1 | - | W | W | L | - |
| Sukhothai FC v Bangkok United FC (Thai League 1) | Both Halves Under 1.5 - No @1.38 | BH_UNDER_NO (Lean) | 1.20+1.36 | 0-0 | - | P | P | L | - |
| CE Andratx v UD Arenal (Tercera Federacion, Group 11) | UD Arenal +1.5 @1.92 | AWAY_COVER (Lean) | 2.05+1.24 | 5-2 | - | W | W | W | - |
| PFC Sogdiana v Navbahor (Superliga) | Navbahor Draw No Bet @1.24 | AWAY_DNB (Strong) | 1.15+1.89 | 2-1 | - | L | L | W | - |
| BG Tampines Rovers v Albirex Niigata Singapore FC (Premier League) | Both Halves Under 1.5 - No @1.29 | BH_UNDER_NO (Strong) | 1.79+1.62 | 1-0 | - | W | W | L | - |
| Deportivo Alaves C v SCD Durango (Tercera Federacion, Group 4) | Deportivo Alaves C Draw No Bet @1.43 | HOME_DNB (Lean) | 1.64+1.39 | 0-1 | - | L | L | L | - |
| FC Arda Kardzhali v FC CSKA 1948 (Parva Liga) | FC CSKA 1948 Draw No Bet @1.89 | AWAY_DNB (Medium) | 1.14+1.55 | 2-1 | - | L | W | W | - |
| FC Arzignano Valchiampo v AC Trento (Serie C, Group A) | Both Halves Under 1.5 - No @1.47 | BH_UNDER_NO (Medium) | 1.38+1.59 | 1-0 | - | L | L | L | - |
| SD Solares Medio Cudeyo v SD Torina (Tercera Federacion, Group 3) | SD Torina Draw No Bet @1.47 | AWAY_DNB (Medium) | 0.72+1.04 | 2-1 | - | L | L | L | - |
| Udinese v Fiorentina (Serie A) | Both Halves Under 1.5 - No @1.52 | BH_UNDER_NO (Strong) | 1.48+1.95 | 1-0 | - | L | L | L | W |
| CD Marino v CD San Miguel (Tercera Federacion, Group 12) | CD San Miguel +0.5 @1.5 | AWAY_AH (Lean) | 1.17+1.28 | 2-1 | thin edge: gd -0.11 and the price favours home; pivot to a side market on a near-level fixture (gd -0.11): the original Under/BTTS-No was a totals claim | L | W | L | - |
| FC Neftekhimik Nizhnekamsk v FC Nizhny Novgorod (1. Liga) | FC Nizhny Novgorod to Win Either Half - Yes @1.29 | AWAY_WEH (Medium) | 0.69+1.55 | 0-0 | - | P | P | W | - |
| FK Arsenal Tivat v OFK Petrovac (1. CFL) | OFK Petrovac win to nil - Yes @2.2 | AWAY_TO_NIL (Medium) | 0.58+1.68 | 1-1 | - | P | P | W | - |
| FK Rudar Pljevlja v FK Iskra Danilovgrad (2. CFL) | FK Rudar Pljevlja to win @2.25 | HOME_DOMINANT (Lean) | 1.83+0.83 | 1-1 | - | P | P | L | - |
| Pattaya Dolphins United v Nongbua Pitchaya FC (Thai League 2) | Nongbua Pitchaya FC Draw No Bet @1.55 | AWAY_DNB (Strong) | 1.25+1.94 | 3-1 | - | L | L | W | - |
| Port FC v Prachuap FC (Thai League 1) | Both Halves Under 1.5 - No @1.41 | BH_UNDER_NO (Medium) | 1.33+1.52 | 1-1 | - | P | P | L | - |
| Swansea City v Cardiff City (Championship) | Cardiff City +1 @1.39 | AWAY_COVER (Medium) | 1.88+1.33 | 3-0 | - | W | W | W | W |
| Yalova FK 77 Spor Kulubu v Zonguldak Komurspor (3. Lig) | Both Halves Under 1.5 - No @1.46 | BH_UNDER_NO (Lean) | 1.38+1.23 | 1-1 | - | P | P | L | - |
| Greuther Furth v Arminia Bielefeld (2. Bundesliga) | Both Halves Under 1.5 - No @1.51 | BH_UNDER_NO (Lean) | 1.46+1.21 | 0-0 | - | P | P | L | P |
| Saint George SC v Wolaita Dicha SC (Premier League) | Both Halves Under 1.5 - No @1.99 | BH_UNDER_NO (Lean) | 1.17+1.38 | 0-0 | - | P | P | L | - |
| Dibba Al Fujairah v Forte Virtus FC (First Division) | BTTS - Yes @1.56 | LEAN_BTTS (Lean) | 1.92+1.70 | 0-1 | - | L | L | L | - |
| Samail SC v Al Nahda (Sultan Cup) | Samail SC Draw No Bet @3.4 | HOME_DNB (Medium) | 1.74+1.29 | 0-2 | - | L | W | L | - |
| ASC Otelul Galati v FC Uta Arad (Superliga) | Both Halves Under 1.5 - No @1.63 | BH_UNDER_NO (Medium) | 1.54+1.40 | 1-0 | - | W | W | L | W |
| Apollon Kalamarias v Panthrakikos FC Komotini (Super League 2) | Apollon Kalamarias +0.5 @1.62 | HOME_AH (Medium) | 1.05+1.04 | 2-3 | thin edge: gd +0.01 and the price favours away; pivot to a side market on a near-level fixture (gd +0.01): the original Under/BTTS-No was a totals claim | L | W | L | - |
| CO Medenine v ES Bouchamma (Ligue 2) | BTTS - Yes @1.73 | LEAN_BTTS (Lean) | 1.56+1.48 | 0-0 | - | P | P | L | - |
| Club S Hammam-Lif v Olympique de Beja (Ligue 1) | Olympique de Beja +0.5 @1.61 | AWAY_AH (Strong) | 0.91+1.00 | 2-1 | thin edge: gd -0.09 and the price favours home; pivot to a side market on a near-level fixture (gd -0.09): the original Under/BTTS-No was a totals claim | L | W | L | - |
| FC Penya d`Andorra v Atletic Club d'Escaldes (Primera Divisio) | Atletic Club d'Escaldes Draw No Bet @1.27 | AWAY_DNB (Lean) | 1.12+1.34 | 1-0 | - | L | L | W | - |
| Granada v AD Ceuta (LaLiga 2) | AD Ceuta +1 @1.7 | AWAY_COVER (Lean) | 1.89+0.97 | 3-1 | - | W | W | W | W |
| JS Omrane v US Monastir (Ligue 1) | JS Omrane +0.5 @1.56 | HOME_AH (Lean) | 0.88+0.84 | 0-2 | thin edge: gd +0.04 and the price favours away; pivot to a side market on a near-level fixture (gd +0.04): the original Under/BTTS-No was a totals claim | L | W | W | - |
| Malawi Armed Forces College FC v Silver Strikers (Super League) | BTTS - No @1.5 | BTTS_NO (Strong) | 0.67+1.06 | 2-2 | BTTS No survived the AH pivot | P | P | L | - |
| Marines FC Gisenyi v Etoile de Lest (Premier League) | Marines FC Gisenyi to win @1.57 | HOME_TO_NIL (Lean) | 1.68+0.71 | 1-1 | - | P | P | W | - |
| Masters FC v Ekhaya FC (Super League) | Masters FC Draw No Bet @1.55 | HOME_DNB (Lean) | 1.15+0.82 | 1-2 | - | L | L | L | - |
| Mighty Wanderers FC v Chitipa United (Super League) | Mighty Wanderers FC to win @1.35 | HOME_TO_NIL (Medium) | 1.46+0.47 | 0-0 | - | P | P | W | - |
| Petrocub Hincesti v FC Politehnica Chisinau (Super Liga) | Both Halves Under 1.5 - No @1.36 | BH_UNDER_NO (Strong) | 2.19+1.21 | 2-0 | - | W | W | L | - |
| Pieta Hotspurs FC v Gudja United (Challenge League) | Gudja United +1.5 @1.61 | AWAY_COVER (Lean) | 1.91+0.95 | 3-1 | - | W | W | W | - |
| Power Dynamos v Konkola Blades (Super League) | Konkola Blades +0.5 @2.05 | AWAY_AH (Medium) | 1.01+1.04 | 1-0 | thin edge: gd -0.03 and the price favours home; pivot to a side market on a near-level fixture (gd -0.03): the original Under/BTTS-No was a totals claim | L | W | W | - |
| RBC Roosendaal v VV Una (Derde Divisie) | Both Halves Under 1.5 - No @1.17 | BH_UNDER_NO (Strong) | 1.84+1.69 | 2-0 | - | W | W | L | - |
| Randers FC v AC Horsens (Superliga) | AC Horsens Draw No Bet @2.15 | AWAY_DNB (Medium) | 1.30+1.68 | 1-0 | Elo (1452 v 1427, +60 home) backs home, selection backs away | L | W | L | W |
| Saint-Die Kellermann v Sochaux-Montbeliard (Coupe de France) | Saint-Die Kellermann or Over 2.5 - Yes @1.5 | HOME_OR_OVER (Medium) | 1.92+1.00 | 0-0 | - | P | P | L | - |
| AC Foligno 1928 v Teramo Calcio (Serie D, Group F) | Over 2.5 Goals @1.94 | GOALS_HIGH (Medium) | 1.83+1.32 | 0-1 | - | L | W | L | - |
| AC Virtus Bolzano v US Triestina Calcio 1918 (Serie D, Group C) | US Triestina Calcio 1918 to win @1.8 | LEAN_RESULT (Lean) | 1.15+1.50 | 2-1 | - | L | L | W | - |
| ASD Flaminia Civita Castellana v Siena 1904 (Serie D, Group E) | Over 2.5 Goals @1.83 | GOALS_HIGH (Medium) | 1.34+1.95 | 0-0 | - | P | P | L | - |
| Asd Sasso Marconi 1924 v Asd Grassina (Serie D, Group E) | Asd Sasso Marconi 1924 to win @2.0 | LEAN_RESULT (Lean) | 1.50+0.91 | 1-1 | - | P | P | W | - |
| Budoni Calcio v Unipomezia 1938 (Serie D, Group G) | Over 2.5 Goals @1.59 | GOALS_HIGH (Medium) | 1.60+1.70 | 1-0 | - | L | L | L | - |
| Calcio Schio v A.C. Mestre (Serie D, Group C) | A.C. Mestre to win @1.86 | LEAN_RESULT (Lean) | 1.05+1.40 | 1-1 | - | P | P | W | - |
| Chisola Calcio v ASD Imperia 1923 (Serie D, Group A) | Over 2.5 Goals @1.94 | GOALS_HIGH (Lean) | 1.62+1.36 | 1-0 | - | W | W | L | - |
| Citta Di Anagni v Atletico Lodigiani (Serie D, Group G) | Over 2.5 Goals @1.77 | GOALS_HIGH (Lean) | 1.79+1.24 | 1-1 | - | P | P | L | - |
| FBC Gravina v AS Melfi 1929 (Serie D, Group H) | Over 2.5 Goals @1.81 | GOALS_HIGH (Strong) | 1.88+1.77 | 1-1 | - | P | P | L | - |
| Feyenoord v Ajax (Eredivisie) | Over 3 Goals @1.59 | GOALS_HIGH (Strong) | 1.69+2.05 | 1-1 | - | P | P | L | P |
| HSL Derthona v Borgosesia Calcio (Serie D, Group A) | Over 2.5 Goals @1.95 | LEAN_GOALS (Lean) | 1.37+1.47 | 1-0 | - | L | W | L | - |
| K-Sport Montecchio Gallo v Termoli (Serie D, Group F) | Under 2.5 Goals @1.61 | GOALS_LOW (Medium) | 1.19+0.76 | 2-2 | Under selection survived the AH pivot | P | P | L | - |
| Paganese Calcio v Asd Aranova (Serie D, Group G) | Over 2.5 Goals @1.8 | GOALS_HIGH (Lean) | 1.80+1.19 | 1-0 | - | W | W | L | - |
| Pavia Calcio 1911 v Varese FC (Serie D, Group D) | Over 2.5 Goals @2.05 | GOALS_HIGH (Lean) | 1.70+1.28 | 0-0 | - | P | P | L | - |
| Perugia Calcio Spa v US Livorno 1915 (Serie C, Group B) | US Livorno 1915 +0.5 @1.8 | AWAY_AH (Lean) | 1.19+1.25 | 1-0 | thin edge: gd -0.06 and the price favours home; pivot to a side market on a near-level fixture (gd -0.06): the original Under/BTTS-No was a totals claim | L | W | W | - |
| Pistoiese FC v Lentigione Calcio (Serie D, Group D) | Pistoiese FC to win @1.94 | LEAN_RESULT (Lean) | 1.53+1.09 | 1-1 | - | P | P | L | - |
| Pro Patria Busto Arsizio v Tropical Coriano (Serie D, Group D) | Pro Patria Busto Arsizio to win @1.38 | LEAN_RESULT (Lean) | 1.43+0.95 | 1-1 | - | P | P | W | - |
| Reggina 1914 v Siracusa Calcio (Serie D, Group I) | Over 2.5 Goals @1.79 | GOALS_HIGH (Lean) | 1.83+1.18 | 0-0 | - | P | P | L | - |
| Rovato Vertovese v Nibbiano And Valtidone (Serie D, Group B) | Over 2.5 Goals @1.95 | LEAN_GOALS (Lean) | 1.25+1.41 | 0-0 | - | P | P | L | - |
| S.S.D. Virtus Ciseranobergamo v Caldiero Terme (Serie D, Group B) | Caldiero Terme to win @1.65 | LEAN_RESULT (Lean) | 1.04+1.51 | 0-0 | - | P | P | L | - |
| SS Manfredonia Calcio v ASD Martina Calcio 1947 (Serie D, Group H) | Over 2.5 Goals @1.94 | LEAN_GOALS (Lean) | 1.42+1.32 | 0-2 | - | L | L | L | - |
| SV Ried v TSV Hartberg (Bundesliga) | Over 2.5 Goals @1.59 | GOALS_HIGH (Strong) | 1.61+1.96 | 0-0 | - | P | P | L | P |
| Scandicci v Tau Calcio Altopascio (Serie D, Group E) | Scandicci to win @2.15 | LEAN_RESULT (Lean) | 1.65+0.91 | 1-1 | - | P | P | L | - |
| US Venafro v Asd Anzio Calcio 1924 (Serie D, Group G) | Under 2.5 Goals @1.66 | GOALS_LOW (Lean) | 1.27+0.82 | 3-2 | Under selection survived the AH pivot | W | W | L | - |
| USD Castellanzese 1921 v Pro Sesto (Serie D, Group D) | USD Castellanzese 1921 to win @2.55 | LEAN_RESULT (Lean) | 1.47+1.11 | 2-2 | - | P | P | W | - |
| Union Clodiense Chioggia SSD v Fcd Conegliano 1907 (Serie D, Group C) | Under 2.5 Goals @1.75 | LEAN_GOALS (Lean) | 1.24+1.25 | 2-3 | Under selection survived the AH pivot | W | L | W | - |
| Vigor Lamezia v ASD Polisportiva Modica Calcio (Serie D, Group I) | Over 2.5 Goals @1.95 | GOALS_HIGH (Lean) | 1.51+1.42 | 0-0 | - | P | P | L | - |
| Virtus Verona v Pro Palazzolo (Serie D, Group B) | Over 2.5 Goals @2.05 | LEAN_GOALS (Lean) | 1.43+1.28 | 1-1 | - | P | P | L | - |
| AL Julan v Erbil SC (Stars League) | Both Halves Under 1.5 - No @1.56 | BH_UNDER_NO (Lean) | 1.43+1.25 | 1-1 | - | P | P | L | - |
| AL Karkh v Al Zawraa (Stars League) | Both Halves Under 1.5 - No @1.57 | BH_UNDER_NO (Lean) | 1.43+1.27 | 0-1 | - | L | W | L | - |
| Brindisi FC v US Palmese 1914 (Serie D, Group H) | Over 2.5 Goals @1.89 | GOALS_HIGH (Medium) | 1.61+1.49 | 0-2 | - | L | L | L | - |
| Cercle Brugge v Belisia Bilzen SV (Nationale 1 VV) | Belisia Bilzen SV Draw No Bet @1.56 | AWAY_DNB (Medium) | 1.46+2.00 | 2-1 | - | L | L | W | - |
| Djurgardens IF v BK Hacken (Allsvenskan) | Both Halves Under 1.5 - No @1.35 | BH_UNDER_NO (Medium) | 1.50+1.59 | 1-0 | - | L | W | L | W |
| FC Sudtirol Bolzano v Mantova 1911 (Serie B) | FC Sudtirol Bolzano +0.5 @1.56 | HOME_AH (Lean) | 1.24+1.19 | 0-2 | thin edge: gd +0.05 and the price favours away; pivot to a side market on a near-level fixture (gd +0.05): the original Under/BTTS-No was a totals claim | L | W | W | L |
| FC Zbrojovka Brno v Viktoria Plzen (1. Liga) | Viktoria Plzen or Over 2.5 - Yes @1.3 | AWAY_OR_OVER (Strong) | 1.01+2.02 | 0-0 | - | P | P | L | - |
| FK Jablonec v FK Pardubice (1. Liga) | FK Pardubice Draw No Bet @2.1 | AWAY_DNB (Medium) | 1.10+1.56 | 1-0 | - | L | W | L | - |
| Halmstads BK v Mjallby AIF (Allsvenskan) | Corners Over 8.5 @1.37 | CORNERS_HIGH (Medium) | 1.07+1.34 | 2-1 | - | L | W | L | L |
| Kalmar FF v AIK (Allsvenskan) | AIK Draw No Bet @2.7 | AWAY_DNB (Medium) | 0.98+1.42 | 5-0 | - | L | W | L | L |
| Polisportiva Ossese v Sarrabus Ogliastra (Serie D, Group G) | Over 2.5 Goals @1.87 | GOALS_HIGH (Lean) | 1.86+1.24 | 2-0 | - | W | W | L | - |
| Sassuolo v Napoli (Serie A) | Over 2.5 Goals @1.61 | GOALS_HIGH (Strong) | 1.37+2.16 | 0-0 | - | P | P | L | P |
| Turris Calcio v ASD Nocerina 1910 (Serie D, Group H) | Turris Calcio to win @1.76 | HOME_TO_NIL (Lean) | 1.62+0.68 | 2-2 | - | P | P | L | - |
| MFK Skalica v MFK Zemplin Michalovce (Superliga) | Both Halves Under 1.5 - No @1.46 | BH_UNDER_NO (Medium) | 1.63+1.31 | 0-0 | - | P | P | L | - |
| AL Saqer FC v Al-Orobah (Division 1) | Both Halves Under 1.5 - No @1.53 | BH_UNDER_NO (Lean) | 1.50+1.28 | 0-1 | - | L | L | L | - |
| Al Hidd v AL-Khaldiya SC (Premier League) | Al Hidd +1 @1.79 | HOME_COVER (Strong) | 1.01+1.57 | 1-6 | - | W | W | W | - |
| Atletico Clube de Portugal v Lusitano GC (Liga Portugal 3) | Atletico Clube de Portugal or Draw (1X) @1.19 | LEAN_RESULT (Lean) | 1.49+0.71 | 0-1 | - | L | L | W | - |
| Copenhagen v FC Midtjylland (Superliga) | Both Halves Under 1.5 - No @1.54 | BH_UNDER_NO (Lean) | 1.29+1.43 | 0-0 | - | P | P | L | P |
| GD Vitoria Sernache v CD Mafra (Liga Portugal 3) | BTTS - Yes @1.77 | LEAN_BTTS (Lean) | 1.20+1.26 | 1-0 | - | L | L | W | - |
| JS Massira v Chabab Ben Guerir (Botola Pro D2) | Chabab Ben Guerir +0.5 @1.69 | AWAY_AH (Medium) | 1.13+1.18 | 3-2 | thin edge: gd -0.05 and the price favours home; pivot to a side market on a near-level fixture (gd -0.05): the original Under/BTTS-No was a totals claim | L | W | L | - |
| Jeunesse Sportive Soualem v Chabab Mohammedia (Botola Pro D2) | Jeunesse Sportive Soualem or Draw (1X) @1.22 | LEAN_RESULT (Lean) | 1.51+0.72 | 1-2 | - | L | L | L | - |
| Negelle Arsi v Sidama Bunna SC (Premier League) | Negelle Arsi to win @2.7 | HOME_TO_NIL (Strong) | 1.37+0.35 | 0-2 | - | L | L | W | - |
| Royal Antwerp FC v RSC Anderlecht (Pro League) | Both Halves Under 1.5 - No @1.38 | BH_UNDER_NO (Medium) | 1.43+1.51 | 0-1 | - | W | W | L | W |
| Royal Excelsior Virton v FCV Dender EH (Challenger Pro League) | Both Halves Under 1.5 - No @1.35 | BH_UNDER_NO (Medium) | 1.39+1.59 | 0-2 | - | W | W | L | - |
| SC Vianense v AD Fafe (Liga Portugal 3) | BTTS - No @1.85 | LEAN_BTTS (Lean) | 1.10+1.17 | 1-1 | BTTS No survived the AH pivot | P | P | W | - |
| Virtus Francavilla Calcio v AC Nardo (Serie D, Group H) | Virtus Francavilla Calcio to win @1.32 | LEAN_RESULT (Lean) | 1.59+0.93 | 1-1 | - | P | P | L | - |
| Selaya FC v CD Bezana (Tercera Federacion, Group 3) | CD Bezana Draw No Bet @1.52 | AWAY_DNB (Medium) | 1.12+1.62 | 2-1 | - | L | L | W | - |
| Antela FC v Atletico Coruna Montaneros CF (Tercera Federacion, Group 1) | Antela FC Draw No Bet @1.9 | HOME_DNB (Strong) | 1.38+0.88 | 0-1 | - | L | W | W | - |
| Attard FC v Mgarr United FC (Challenge League) | Mgarr United FC Draw No Bet @1.45 | AWAY_DNB (Medium) | 0.93+1.35 | 1-0 | - | L | L | W | - |
| CD Guijuelo v Jupiter Leones (Tercera Federacion, Group 8) | Jupiter Leones +0.5 @1.58 | AWAY_AH (Lean) | 1.18+1.21 | 2-0 | thin edge: gd -0.03 and the price favours home; pivot to a side market on a near-level fixture (gd -0.03): the original Under/BTTS-No was a totals claim | L | W | W | - |
| FC Sion v Young Boys Bern (Super League) | Over 3 Goals @1.59 | GOALS_HIGH (Strong) | 1.96+1.76 | 0-1 | - | L | L | L | L |
| FC Thun v FC St. Gallen 1879 (Super League) | Over 3 Goals @1.57 | GOALS_HIGH (Strong) | 1.75+2.12 | 2-0 | - | L | L | L | L |
| SV Wehen Wiesbaden v SV Meppen 1912 (3. Liga) | SV Wehen Wiesbaden or Over 2.5 - Yes @1.22 | HOME_OR_OVER (Strong) | 1.95+1.13 | 1-1 | - | P | P | L | - |
| Al-Seeb v Saham (Sultan Cup) | BTTS - No @1.66 | BTTS_NO (Strong) | 1.52+1.01 | 2-1 | BTTS No survived the AH pivot | W | W | W | - |
| PEC Zwolle v Alkmaar (Eredivisie) | Over 2.5 Goals @1.49 | GOALS_HIGH (Strong) | 1.52+2.01 | 1-1 | - | P | P | L | P |
| CA Vianes v CD Varea (Tercera Federacion, Group 16) | CA Vianes +0.5 @2.1 | HOME_AH (Lean) | 1.66+1.66 | 0-2 | thin edge: gd +0.00 and the price favours away; pivot to a side market on a near-level fixture (gd +0.00): the original Under/BTTS-No was a totals claim | L | W | L | - |
| CD Izarra v Doneztebe Ft (Tercera Federacion, Group 15) | Doneztebe Ft +1.5 @1.81 | AWAY_COVER (Lean) | 2.04+1.10 | 5-1 | - | W | W | W | - |
| Fidelis Andria v AS Bisceglie (Serie D, Group H) | Fidelis Andria to win @1.99 | LEAN_RESULT (Lean) | 1.60+0.87 | 1-1 | - | P | P | W | - |
| IK Start v Sarpsborg 08 (Eliteserien) | Corners Over 10.5 @1.73 | CORNERS_HIGH (Strong) | 1.54+1.52 | 2-1 | - | W | L | W | L |
| NK Karlovac 1919 v NK Kustosija Zagreb (Prva NL) | NK Kustosija Zagreb Draw No Bet @1.91 | AWAY_DNB (Strong) | 1.03+1.63 | 1-0 | - | L | W | L | - |
| Puszcza Niepolomice v FKS Stal Mielec (1. Liga) | Puszcza Niepolomice Draw No Bet @1.62 | HOME_DNB (Strong) | 1.63+0.98 | 2-3 | - | L | L | W | - |
| SK Brann v Kristiansund BK (Eliteserien) | Over 3.5 Goals @1.8 | GOALS_HIGH (Strong) | 2.36+1.88 | 2-0 | - | W | W | L | W |
| Salzburg v LASK Linz (Bundesliga) | Over 3 Goals @1.68 | GOALS_HIGH (Strong) | 2.06+1.66 | 1-1 | - | P | P | L | P |
| CD BARCO v CD Estradense (Tercera Federacion, Group 1) | CD BARCO to win @2.15 | HOME_DOMINANT (Lean) | 2.02+1.05 | 1-2 | - | L | L | W | - |
| Sampdoria Genoa v US Cremonese (Serie B) | Sampdoria Genoa +0.5 @1.52 | HOME_AH (Lean) | 1.30+1.18 | 1-2 | thin edge: gd +0.12 and the price favours away; pivot to a side market on a near-level fixture (gd +0.12): the original Under/BTTS-No was a totals claim | L | W | L | L |
| AC Renate v US Folgore Caratese (Serie C, Group A) | Both Halves Under 1.5 - No @1.5 | BH_UNDER_NO (Medium) | 1.68+1.37 | 1-0 | - | W | W | L | - |
| CP Villarrobledo v CD Illescas (Tercera Federacion, Group 18) | CP Villarrobledo Draw No Bet @1.71 | HOME_DNB (Medium) | 1.22+0.85 | 1-2 | - | L | L | L | - |
| Hoffenheim v Augsburg (Bundesliga) | BTTS - Yes @1.33 | BTTS_YES (Strong) | 1.92+1.55 | 0-4 | - | L | L | W | L |
| Marsaxlokk FC v Sliema Wanderers (Premier League) | Both Halves Under 1.5 - No @1.46 | BH_UNDER_NO (Lean) | 1.28+1.31 | 1-0 | - | L | L | L | - |
| Vis Pesaro 1898 v US Sambenedettese (Serie C, Group B) | Both Halves Under 1.5 - No @1.4 | BH_UNDER_NO (Medium) | 1.76+1.48 | 0-1 | - | L | W | L | - |
| CD Bala Azul v Bullas Deportivo (Tercera Federacion, Group 13) | CD Bala Azul to win @1.39 | HOME_TO_NIL (Strong) | 1.66+0.40 | 0-0 | - | P | P | W | - |
| Pafos FC v Aris Limassol (1st Division) | Both Halves Under 1.5 - No @1.43 | BH_UNDER_NO (Medium) | 1.45+1.63 | 0-1 | - | W | L | L | - |
| Joinville EC SC v CN Marcilio Dias SC (Copa Santa Catarina) | Joinville EC SC or Draw (1X) @1.36 | LEAN_RESULT (Lean) | 1.79+1.58 | 0-1 | - | L | L | L | - |
| Jwaaya FC v Safa SC (Premier League) | BTTS - No @1.75 | BTTS_NO (Medium) | 1.31+1.11 | 2-4 | BTTS No survived the AH pivot | L | L | L | - |
| Mouloudia Club of Oujda v Olympique Club de Safi (Botola Pro D2) | Mouloudia Club of Oujda to win @2.85 | LEAN_RESULT (Lean) | 1.52+1.05 | 1-2 | - | L | W | W | - |
| Rapid Bucuresti 1923 v FC Botosani (Superliga) | FC Botosani +1 @1.87 | AWAY_COVER (Medium) | 1.62+0.84 | 5-0 | - | W | W | L | W |
| AD Frei Paulistano SE v CS Maruinense SE (Sergipano, Serie A2) | Both Halves Under 1.5 - No @1.37 | BH_UNDER_NO (Medium) | 1.78+1.38 | 0-1 | - | L | L | L | - |
| Sporting Hasselt v RFC Liege (Challenger Pro League) | RFC Liege +1 @1.66 | AWAY_COVER (Strong) | 1.87+1.36 | 5-1 | - | W | W | W | - |
| Borussia Dortmund v Bayer Leverkusen (Bundesliga) | Corners Over 8.5 @1.53 | CORNERS_HIGH (Strong) | 1.75+1.37 | 1-2 | - | L | L | W | L |
| SS Arezzo v SC Pisa (Serie B) | SC Pisa Draw No Bet @1.4 | AWAY_DNB (Medium) | 0.95+1.29 | 1-0 | - | L | L | W | L |
| NEC Nijmegen v FC Twente Enschede (Eredivisie) | Over 3 Goals @1.57 | GOALS_HIGH (Strong) | 1.39+2.48 | 0-1 | - | W | W | L | W |
| Lyon v Monaco (Ligue 1) | Lyon Draw No Bet @1.7 | HOME_DNB (Medium) | 1.54+1.10 | 1-3 | - | L | L | W | L |
| Humble Lions FC v Montego Bay United (Premier League) | Montego Bay United win to nil - Yes @1.75 | AWAY_TO_NIL (Strong) | 0.56+2.19 | 1-5 | - | W | W | W | - |
| Union Touarga v Kawkab Athletic Club of Marrakech (Botola Pro D1) | Kawkab Athletic Club of Marrakech +0.5 @1.49 | AWAY_AH (Strong) | 0.46+1.28 | 2-0 | - | L | W | W | - |

## 5. Diagnosis: where the engine was wrong, and where the data told a different story

Terms used below. **Expected goals (xG H+A)** = the engine's central estimate of how many goals each side scores, blended from the xG block, recent form goals, venue splits and (run B) Elo, head to head, availability and weather. **Goal difference (gd)** = home expected goals minus away. **Price chance** = what the bookmaker's odds imply after removing its margin ("de-vigged"). **Model chance** = the engine's own blended chance for the selection. **Flat return** = profit per 1-unit stake on every bet.

### 5.1 When the engine's numbers disagree with the price, the price wins

- Selections where the engine rated its pick **at or above** the price chance (the engine "sees value"): 259 graded, **55.3% hit, -7.4%**. Selections where it rated the pick **below** the price chance: 221 graded, **76.5% hit, +4.3%**. In plain English: the bigger the engine's disagreement with the bookmaker, the worse it did. Its claimed edge points the wrong way on this day.
- On the 107 finished fixtures where the engine's favoured side (sign of gd) differs from the price favourite: the price favourite won 45, the engine's side 30, 32 draws.
- Goals totals: the price's implied total was closer to the real total than the engine's (mean absolute error 1.36 v 1.39 goals; Brier score on Over 2.5, lower is better, 0.238 v 0.245). A 50/50 blend of the two was as good as the price alone.
- Calibration (section 4.6): at 70-80% model chance the picks won 88% (price said 82%); at 60-70% they won 61% (price said 70%). The price was the better-calibrated number in both buckets.
- Comparison: Draw No Bet on the price favourite on the same fixtures: 73.4% hit, -0.1%; the engine's selections on those fixtures: lower hit rate and a worse return (section 4.5).

### 5.2 Home advantage is under-counted

- Mean engine goal difference +0.14 against an actual +0.31 home margin over the 480 finished fixtures (roughly 2 standard errors; one day, so treat as a lead, not proof).
- Home Draw No Bet picks: 84.6% hit, +10.0%. Away Draw No Bet: 66.7% hit, +6.9% - a big improvement from run A (51.5%, -14.1%), where the Elo blend was absent. Away handicap covers (AWAY_COVER 53%, AWAY_AH 53%) remain the weakest result stories.
- Pivots on level games mostly backed the away +0.5 because the away side's expected goals were a hair higher (for example Kryvbas v Veres: 1.25 v 1.27, away +0.5 lost 2-0; Guijuelo v Jupiter Leones 1.18 v 1.21, lost 2-0).

### 5.3 Under / BTTS-No to handicap pivot

- 32 pivots, 30 graded: 15 won, 15 lost, **-22.8%**, against 66.2% / -0.6% for every other selection.
- Split by how clearly the data backs a side: near-level fixtures (|gd| under 0.25) **10 won, 13 lost**; clear sides (0.25 or more) 5 won, 2 lost. In plain English: the original selection was a claim about few goals, not about who wins; when neither side is clearly better, the pivot turns a totals story into a coin-flip on a side.
- 29 Under / BTTS-No selections were kept because no handicap market was scraped for the fixture (mostly Serie D, Tercera Federacion, Turkish lower leagues). Those went 17 won, 9 lost. The pivot rule says a selection that cannot be pivoted keeps its market, which is what happened; two of them reached the slips (CD Ibiza v Llosetense BTTS-No in Top 20, won 0-0).

### 5.4 "Lean" picks (no story, the model's own lean)

- 65 graded, 55.4% hit, -10.5%; BTTS leans 6 of 14. The owner rule is "no fixture with a priced pool is left without a selection", so these exist by design - but they are the weakest group on the board.

### 5.5 Goals stories rank on the engine's total alone

- GOALS_HIGH: 50 graded, 52.0% hit, -8.6%. Ten "Strong" Over picks lost, most in top European leagues where the engine expected 3.5-4.2 goals and the price expected about 3: Brann v Kristiansund Over 3.5 (4.24 expected, 2-0), NEC v Twente Over 3 (3.88, 0-1), Thun v St Gallen Over 3 (3.86, 2-0), Feyenoord v Ajax Over 3 (3.73, 1-1), Salzburg v LASK Over 3 (3.72, 1-1), Sion v Young Boys Over 3 (3.71, 0-1), Ried v Hartberg Over 2.5 (3.57, 0-0), Sassuolo v Napoli Over 2.5 (3.52, 0-0).
- Across every goals-up selection the engine expected 3.13 goals, the price 2.94, and 2.74 were scored. Being picked because the total is high makes the chosen totals run high (selection bias); the price did not share it.
- By contrast the few Under stories that were kept (GOALS_LOW) went 9 of 11, +33.7%, and BTTS Yes 9 of 11 - small samples.

### 5.6 Which data was used, shown, or ignored (run B)

| Data block | Selections citing it or moved by it | What it actually does |
|---|---|---|
| Odds | 505 | priced every leg; not part of the expected goals (see 5.1) |
| xG block | 504 | feeds expected goals; only 23 fixtures have a real understat pair, the rest are proxies from goals (gismo-proxy) or Google AI Mode, which the engine weights down |
| Form / last games, league table | 498 / 487 | expected goals and the story evidence |
| Head to head | 412 cited; **325 moved the total** | new in run B (pull toward the meetings' average) |
| Football-data Elo | 86 of the 87 matched fixtures | new in run B; moves side, win chance and the pivot side; only 3 selections still back the side Elo opposes |
| Weather | 409 shown; **22 moved** | new in run B; only rain at least 2 mm or wind at least 30 km/h moves anything |
| Referee | 120 shown | only feeds expected bookings; no cards selection was made |
| Bookings / discipline | 464 shown | an expected-bookings number is computed, but **no cards market was selected on any fixture** (STATS_CARDS 0 legs) |
| Injuries / availability | **6 moved**, 12 cited | present for almost every fixture; it moves expected goals only when a top scorer or usual starters are listed out |
| Congestion / rest days | 34 cited as a caveat | never moves expected goals or the market |
| Corners specials | 7 (corners stories only) | not read by any other story |

So after the two wiring branches every selection reads 5-13 data blocks (median 7, was 4-5 in run A). The blocks still present but unused are congestion/rest, most of the injuries detail, and the bookings estimate (computed, never marketed).

### 5.7 Lucky wins

33 of the 287 wins carried a logic flag (for example a pivot on a level game that landed). They count as wins in the tables; they are not evidence the flagged logic is sound.

## 6. Owner decisions

Each decision: the issue with its evidence, the options with trade-offs, and one recommendation. All are one-day findings (480 settled bets); each recommendation is built to be measured over at least 2 weeks before it is trusted.

### D1. Let the price count as evidence in the expected goals

- **ISSUE.** The engine builds its expected goals from team data only and treats the bookmaker's price purely as a cost. On 29 Nov the price was the better forecaster: when the engine disagreed with it, it lost (55.3% hit, -7.4% where it saw "value" v 76.5%, +4.3% where it did not; price favourite beat the engine's side 45 to 30 on disagreements; price totals and calibration were closer) - section 5.1.
- **OPTIONS.**
  - A. Leave as is. No work; keeps the engine's view independent, but the measured disagreement costs money.
  - B. Blend the de-vigged market (1X2 and Over/Under 2.5 turned into expected goals) into the central estimate at a fixed weight, e.g. 50%, before the story and market are chosen. Stories then fire only where team data still points away from the price after the blend. Moderate work (same pattern as the Elo blend just merged); fewer, firmer stories.
  - C. Use the price only as a veto: drop a side selection (DNB, handicap, 1X2, win either half) when the engine's side is not the price favourite and Elo does not agree either. Small work; does nothing for totals.
- **RECOMMENDATION: B**, shipped in shadow (computed and logged next to the live pick, not used) for 14 days, then switched on if the shadow beats live on hit rate and flat return. It fixes both the side and the totals disagreement with one mechanism, and the shadow period gives the measurement this one-day sample cannot.

### D2. Restore a home advantage in the expected goals

- **ISSUE.** Engine goal difference averaged +0.14 for the home side; the real margin was +0.31 (section 5.2). Away-side stories (handicap covers, away pivots) are the weakest result stories.
- **OPTIONS.**
  - A. Leave as is.
  - B. Add a per-league home advantage (the engine already holds league home/away splits) to every goals model, capped (for example +/-0.25 goals).
  - C. Rely on D1: the market blend carries home advantage automatically.
- **RECOMMENDATION: C, then B if needed.** If D1 is approved, measure the home bias again after 14 days; add B only if the gap is still above 0.10 goals. If D1 is declined, take B.

### D3. Pivot an Under / BTTS-No only when a side is clearly backed

- **ISSUE.** Pivots went 15-15, -22.8%. On near-level fixtures (goal difference under 0.25) 10 won, 13 lost; with a clear side 5 won, 2 lost (section 5.3). On a level game the pivot side is decided by a hundredths-of-a-goal difference.
- **OPTIONS.**
  - A. Keep the pivot for every Under / BTTS-No (current rule).
  - B. Pivot only when |gd| is at least 0.25; below that keep the original Under / BTTS-No selection.
  - C. Below 0.25, drop the fixture's Under / BTTS-No leg entirely (no selection from that story).
- **RECOMMENDATION: B.** It keeps the owner's pivot where the data has a side, and keeps the original, data-backed totals claim where it does not (the kept Unders went 17-9 on the same day). Rollback stays `ORACLE_AH_PIVOT=off`.

### D4. Keep, exclude, or drop the "lean" fallback picks

- **ISSUE.** Fixtures with no told story get the model's own lean so no fixture is empty (owner rule). Leans went 55.4%, -10.5% (BTTS leans 6 of 14) - section 5.4.
- **OPTIONS.**
  - A. Keep them everywhere (current).
  - B. Keep them on the HTML 2 board, labelled "lean", but never put them in the Top 40 or the standing slips.
  - C. Drop them (the fixture shows "no marketable story").
- **RECOMMENDATION: B.** The owner still sees a selection for every priced fixture, and the slips carry only told stories.

### D5. Require the price to agree before a goals story is "Strong"

- **ISSUE.** Over stories are ranked on the engine's total alone; ten "Strong" Overs lost, mostly in top leagues where the engine expected 3.5-4.2 goals and the price about 3 (section 5.5).
- **OPTIONS.**
  - A. Leave as is.
  - B. Cap a goals story at "Medium" when the engine's total is more than 0.5 goals above the price's implied total.
  - C. Fold into D1 (the blend pulls those totals down, so most of these stories would not fire).
- **RECOMMENDATION: C** if D1 is approved; otherwise **B**.

### D6. Use the data that is collected but still ignored

- **ISSUE.** After the wiring branches, the bookings estimate is computed for 464 fixtures but no cards market is ever selected; congestion / rest days only appear as a caveat; injuries move expected goals on 6 fixtures (section 5.6).
- **OPTIONS.**
  - A. Accept: these are display-only.
  - B. Market the cards story (Over bookings when expected bookings and the referee factor clear the line) and let congestion scale the favourite's dominance stories (the wire branch already has `ROTATION_SCALE`).
  - C. Measure first: log each block's would-be effect for 14 days, then decide which to switch on.
- **RECOMMENDATION: C**, then B for whichever block shows an effect. Switching on untested signals is how earlier versions lost accuracy; the logging costs nothing.

### D7. Make results two-source by default

- **ISSUE.** The settlement feed (`tools/fetch_results.py`, SportyBet's gismo) resolved 517 of 618 fixtures, 14 errored, and two scores disagree with BetExplorer (Eyupspor v Basaksehir, OFI v Levadiakos) with no tie-breaker (section 2.3).
- **OPTIONS.**
  - A. Keep gismo only.
  - B. Add BetExplorer's day-results page (one request per day) as a second source inside `fetch_results.py`: fill fixtures gismo misses, and hold any disputed score ungraded until a third source (Google AI Mode via the existing Playwright scraper) settles it.
- **RECOMMENDATION: B.** It added 67 graded fixtures and confirmed 440 in this run at the cost of three HTTP requests.

## 7. Run A v run B (what the last three branches changed)

| | Run A (no Elo, no scraped-data wiring) | Run B (all fixes) |
|---|---|---|
| Graded selections | 480 | 480 |
| Hit rate | 63.4% | 65.1% |
| Flat return | -4.0% | -2.0% |
| Away Draw No Bet | 51.5%, -14.1% | 66.7%, +6.9% |
| Selections changed | - | 93 of 505 |
| On the 86 changed fixtures that finished | 64.9% hit, -2.1% | 74.4% hit, +9.3% |

The Elo blend and the scraped-data wiring improved the day, mainly by moving side selections toward the side Elo backs. One day; the direction is encouraging, not settled.

## 8. What cannot be concluded

- One day, 480 settled bets, many correlated by league and kickoff time. A difference of 5 points of hit rate between groups of 50 is within chance. No claim of a lasting edge (or of no edge) is made.
- Prices are from 08:50 UTC; closing prices (which most edge studies use) were not captured.
- 25 selections have no confirmed score and are excluded; 55 rely on BetExplorer alone and 39 on SportyBet alone.
- "Used" data is detected from the rationale, key-data and evidence lines the board prints; a block could influence the probability layer (v7 model) without being printed.

