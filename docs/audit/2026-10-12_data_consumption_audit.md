# Data-consumption audit: Python directive engine vs sidecar + gap-fill (2026-10-12)

Question: does `tools/oracle_engine` (directive method) consume ALL granular stats and ALL gap-fill data?
**Verdict: NO. By design it reads about 12 of ~45 stats fields; the gap-fill layer is mostly empty or broken before it reaches the engine.**
Basis: sidecar 10-09 (371 events, `docs/evidence/directive/2026-10-09/sportybet_sidecar_2026-10-09.json.gz`; note the "frozen copy" is that .gz) and 10-11 (822 events, `ORACLE Agent/.tmp/fixtures/sportybet_today.json`), engine output `.tmp/e17_1011/method_2026-10-11.json`.
Line numbers are from a worktree with uncommitted edits in flight; they may drift by a few lines.

## 0. How data reaches the engine (plain English)
- Python is spawned as `python -m tools.oracle_engine run --date --inputs --sidecar --now --out --analyst` (`packages/runtime/src/engineSlate.ts:468-486`).
- In directive mode (the default) the board is decided ONLY by `directive_select.run_method(raw_events, ...)` (`run.py:486`) from the raw sidecar. The older per-fixture "legacy" analysis (`oracle_indep_*`, `signal_families.py` F1-F10, `candidates.py`) still runs but only feeds fixture cards and the analyst packet (`run.py:470-480` comment). Its inputs do not choose a pick.
- The spec says it outright: "All other fields are ignored by the method" (`docs/method/ORACLE_METHOD.md:60`). So most "IGNORED" below is intentional, not a bug.
- Gap-fill does NOT hand files to Python. It writes tables (`.tmp/xg/`, `.tmp/oracle-store/injuries.json`, ...) that the scraper (`tools/scrape_fixtures.py`) merges INTO the sidecar at scrape time. The engine only ever sees the merged sidecar fields `xg`, `availability`, `weather`, `referee`, `liveInjuries`.
- `--inputs` file (`engineSeam.ts:96-120`) carries newsByTeam, platformByFixture, consensusByEvent, lakeBaselines, calibrationFactor, bannedEventIds, ledgerN, webGateBlocked.
- The e17_1011 run had NO inputs file (`slate_2026-10-11.json` engineMeta.warnings: "inputs file not given - ran with defaults"), so news/lake/bans were all empty in the numbers below. This does not change the pick set (directive ignores news/lake) but note it.

## 1. Sidecar field matrix (populated = non-empty; % of all events)
Key: V = votes in a family/pick, D = display or data-quality only, X = not read by directive method.

| Field | 10-09 | 10-11 | Engine use | Where |
|---|---|---|---|---|
| odds.allMarkets (price book) | 100% | 99.9% | V (20 of 316 market names are priced, by design) | market_scorer.py:262 market_book, :389 universe |
| odds.ahLadder | 96% | 88.9% | V (Asian Handicap) | market_scorer.py:364,398 |
| odds.1x2/ou*/btts/dc/dnb/ah/tt_*/half/combo (structured copies) | 86-100% | 36-100% | X (duplicates of allMarkets; harmless) | not referenced |
| stats.standings (played/gf/ga/points) | 82% | 81.1% | V: Season, Table, league mu, goal-rich tier B, DQ | source_families.py:136,164,263; directive_select.py:374,422 |
| stats.overunder over15/25/35_pct | 94% | 98.3% | V (partial): Season O/U rate blend only. ht_over*_pct, btts rate unused | source_families.py:178-183; market_scorer.py:525 |
| stats.form (last5, w, d) | 98% | 99.3% | V: Table only (streak unused) | source_families.py:263-270 |
| stats.recentMatchDetails | 98% | 99.3% | V: Recent5, first-half share, DC-12 screen | source_families.py:196,313; directive_slips.py:127 |
| stats.h2h.matches | 84% | 80.3% | V: H2H; DC-12 screen | source_families.py:233; directive_slips.py:86 |
| xg (real, both sides) | 2.7% | 2.2% | V: xG family. venueXgf/venueXga/n unused | source_families.py:214,224 |
| xg (proxy rows `gismo-proxy*`) | ~92% of sides | ~95% of sides | D: deliberately excluded (double-counts goals) | xg_source.py; dq_of PROXY_XG |
| stats.congestion.rest_days | 96% | 98.9% | D: Context family, display-only, weight 0 (contract display_only_families) | source_families.py:282-296 |
| availability.keyPlayerPresent | 2.7% | 3.8% | D: Context + DQ deduction (-0.05) | source_families.py:290; directive_select.py:437 |
| stats.recentCorners / recentCornersAgainst | 91% | 94.3% | V but only for Corners O/U 7.5 (39 of 564 analysed fixtures got a corner candidate; market exists on ~90 events) | market_scorer.py:459-472 |
| stats.possessionValue.corners_avg | 89.5% | 95.1% | V (corners only). shots on/off/blocked, possession % unused | market_scorer.py:469 |
| stats.scoringConceding (venue split, btts_rate) | 93% | 97.4% | X (used only by legacy `directive_model.py:520-533`, not imported by directive_select) | none in method |
| stats.goals | 84% | 83.8% | X by spec (84% are copies of standings: 1138 of 1370 sides) | ORACLE_METHOD.md:60 |
| stats.recentGoals | 98% | 99.3% | X (duplicate of recentMatchDetails) | legacy only |
| stats.disciplinary (cards) | 89% | 94.2% | X (legacy card model only; "Match Cards" markets exist on 65 events, not in universe) | oracle_indep_model.py:1084 |
| stats.squadAverages (age/height/weight) | 92% | 93.8% | X | legacy ctx only |
| stats.teamProfiles | 98% | 99.4% | X | legacy ctx only |
| stats.venue (stadium/capacity) | 67% | 75.2% | X | none |
| stats.topGoals / topAssists | 23% / 8% | 22% / 11% | X | legacy only |
| stats.commentary (streak sentences) | 38% | 37% | X (legacy +-0.5 nudge only) | oracle_indep_run.py:1242 |
| stats.lineup | 25% | 23% (3 events have players) | X | legacy doctrine only |
| statscoverage (endpoint flags) | 100% | 100% | X | none |
| stats.entityMismatch (+Sides) | 10% | 7.8% (64) | X. NOBODY reads it (grep: scraper only). Scraper docstring claims "engine prices market-only" | scrape_fixtures.py:4023 |
| weather / referee / liveInjuries | 0% | 0% | X (null on every event both days) | legacy only |

## 2. Gap-fill / enrichment matrix
| Source | Output | Reaches sidecar? | Engine use | Verdict |
|---|---|---|---|---|
| `fetch_xg.py` -> `.tmp/xg/team_xg_table.json` (Understat, 264 teams) | rebuilt 10-03 (8 days stale) | yes -> `xg` | xG family, top-5 leagues only | PARTLY |
| `fetch_xg_fallback.py` (FotMob + Google AI Mode for residual teams) | `ai_mode_xg.json`, `fotmob_xg.json` last written 09-30 | 11 sides google_ai on 10-11 | same | BROKEN: `gapfill_daily.py:39` calls it with no args; script requires `--teams`/`--teams-file`; rc=2 on every run 10-01..10-12 |
| `fetch_squad_availability.py` | `.tmp/squad-availability/*.csv` (June) | `availability` 3.8% | Context (display) + DQ | BROKEN: needs `.tmp/kaggle/player-scores/games.csv` (missing), failed every day |
| `fetch_live_injuries.py` | `oracle-store/injuries.json` = 1 entry (Xi'an Ronghai, 0 injuries) | `liveInjuries` 0/822 | none in directive | EMPTY (step reports "ok", rc=0) |
| `fetch_referee_assignments.py` | `referee_assignments.json` assignments = [] (EPL-only) | `referee` 0/822 | none in directive | EMPTY ("ok") |
| `fetch_weather.py` | `weather_features.csv` refreshed 10-12 07:00 | `weather` 0/822 | none in directive | EMPTY |
| Cline per-fixture agents (`statsGapFill.ts:149-210`) -> `.tmp/stats/<eventId>.json` | no files exist (cline CLI absent; at 07:00 `loadSportyBetIndex(today)` finds no fixtures: heartbeat `fixtures:0`) | no reader anywhere | none | DEAD CODE PATH |
| Engine gapManifest -> gap-fill | slate `gapManifest` (all analysed show venueSplit, newsIntel missing) | log line only (`statsGapFill.ts:120-145`) | n/a | NOT ACTED ON |
| inputs.newsByTeam | built by TS | n/a | legacy cards + analyst packet; analyst is `off` unless `ORACLE_ANALYST=on` (`top39Pipeline.ts:1669`). Directive greps: zero hits for news | IGNORED for picks |
| inputs.platformByFixture, consensusByEvent | built by TS | n/a | NEVER READ by Python (grep: tests only). `run.py:402` warning "platform/consensus ignored" implies they are normally used; they are not | IGNORED |
| inputs.lakeBaselines | built by TS | n/a | legacy goals votes only (`run.py:306,411`). Directive league mu comes from slate standings, 81 fixtures (9.9%) fall back to the global mean 1.4255 with DQ -0.15 | IGNORED for picks |
| inputs.bannedEventIds | TS | n/a | `run.py:399` | CONSUMED |
| inputs.calibrationFactor, ledgerN | TS | n/a | calibration never multiplied into stakes (engineMeta note); ledgerN only for legacy pivot stake | IGNORED |

## 3. Family applicability on 10-11 (engine output, 822 events)
Gate: Season AND Recent5 required (`directive_select.py:722`), else NO BET INSUFFICIENT_DATA = 258 events (31.4%). Analysed = 564.

| Family | Applicable (of 822) | Applicable (of 564 analysed) | 10-09 (of 236 analysed, same functions) | Reason when not applicable |
|---|---|---|---|---|
| Season | 564 (68.6%) | 100% | 100% | 258: standings missing 155 (139 of those had `leaguetable` advertised), played<5 94 (Premier League 21, Ligue 1 4, Bundesliga 2 ...), one side missing 9 |
| Table | 564 | 100% | 100% | same as Season |
| Recent5 | 810 (98.5%) | 100% | 100% | 12 events with <4 rows |
| H2H | 466 (56.7%) | 352 (62.4%) | 160 (67.8%) | analysed: 90 no h2h block, 122 have rows but <3 meetings in 6y; name-orientation failures = 0 |
| xG(real) | 18 (2.2%) | 16 (2.8%) | 4 (1.7%) | 772 events both sides proxy; 32 one side real; DQ PROXY_XG 798, NO_XG 6 |
| Context (display-only) | 72 (8.8%) | 72 (12.8%) | 38 (16.1%) | no rest gap >=2d / no key-player flag, or signals disagree |

Independent evidence groups per analysed event (SeasonTable, Recent5, H2H, xG): 2 groups = 211, 3 = 338, 4 = 15. STRONG normally needs 3 green flags (`strong_min_flags`), so the 211 two-group events (37%) can only reach STRONG through the spec's 2-group alternative rule (ORACLE_METHOD.md ~line 1078); I did not verify that rule's thresholds.
Outcome 10-11: 1 STRONG pick of 564 (10-09 reference: 71 STRONG of 371). Closest-miss reasons: EV_NEGATIVE 560, P<0.50 514, EDGE<0.03 497 (a pricing-gate result, not a data-loss result; flagged only for context).

## 4. Flags
(i) Fields >=30% populated that the directive ignores: scoringConceding 97%, teamProfiles 99%, recentGoals 99%, possessionValue shots/possession 95%, disciplinary 94%, squadAverages 94%, goals 84% (duplicate), venue 75%, commentary 37%. Half-used: overunder ht_over*, xg venue splits, form streak, congestion next_days.
(ii) Enrichment that never reaches the engine: Cline `.tmp/stats/*.json` (no files, no reader), platformByFixture, consensusByEvent, lakeBaselines (directive), newsByTeam (unless analyst on), liveInjuries/referee/weather (0% populated).
(iii) Silent fallbacks: a field that is absent, null or non-numeric makes a family not applicable with no alarm (`source_families.py:49 num`); unlabelled xG (`src` empty) counts as not real (`xg_side_real`); league without sample prices off global mean (81 events); gap-fill steps report "ok" on rc=0 with empty output; `entityMismatch` computed then unread; missing inputs file only a warning string.
(iv) Granular data existed but engine marked missing:
- 246 of the 258 INSUFFICIENT_DATA events have >=4 recent rows both sides; 252 have form/recentGoals; 244 overunder; 232 scoringConceding; 186 h2h. Only 12 have a season-long `goals` block (`season_goals`, n>=5) and 28 have scoringConceding matches>=5 that could stand in for standings.
- 139 events had `statscoverage.leaguetable=True` yet no standings were captured (scraper hole, 17% of the slate).
- xG name-matching misses in senior top-5 fixtures: Como 1907, AJ Auxerre, RC Deportivo de A Coruna sit in `team_xg_table.json` as `como`/`auxerre`/`la coruna` (understat) but `xg_funnel.find_record` returns None, so they got proxy rows. 3 events on 10-11 lose the xG group. (Other fuzzy hits in the audit were reserve/youth teams, correctly unmatched.)
- H2H name orientation: 0 failures on both days.
- `entityMismatch` 64 events (44 NO_MARKET_PASSES, 20 INSUFFICIENT_DATA): sampled flags (Bochum/Bielefeld, Konyaspor/Basaksehir, Bahia, Brondby) look like name-variant false positives, so a naive gate would drop good fixtures.

## 5. Verdict per data source
| Source | Verdict |
|---|---|
| Market prices (allMarkets, ahLadder) | CONSUMED |
| standings, form, recentMatchDetails, h2h, overunder 1.5/2.5/3.5 | CONSUMED |
| Real xG | PARTLY (consumed when present; present on 2-3%) |
| Corners (recent + season avg) | PARTLY (one market line only) |
| Rest days, key-player flag | PARTLY (display/DQ only, weight 0) |
| scoringConceding, disciplinary, possessionValue shots, squadAverages, topGoals, commentary, lineup, venue, teamProfiles | IGNORED (by spec) |
| weather, referee, liveInjuries, squad availability | IGNORED and ~EMPTY (fetchers broken or empty) |
| News, platform predictions, consensus odds, lake baselines | IGNORED for picks |
| Cline per-fixture gap-fill | IGNORED (never produced, never read) |

## 6. Highest-value ignored or missing data, ranked (effort = rough, one engineer)
1. **Fix real-xG supply** (biggest lever: adds the 4th independent group; 546 of 564 analysed lack it). Pass `--teams-file`/`--residual-from` in `gapfill_daily.py:39`, rebuild `team_xg_table.json` daily, fix the 3 name-matching misses in `xg_funnel.find_record`. 2-4 h for the fix; Google-AI-Mode volume for the residual needs a cap (top ~100 fixtures): +0.5 day.
2. **Recapture missing standings** (139 events advertised but empty = 17% of slate, 143 of them have recent rows). Debug the leaguetable fetch in the scraper. 2-4 h. Alternative engine fallback (Season from scoringConceding matches>=5) rescues only 28; needs a spec amendment + METHOD_VERSION bump: 3-4 h.
3. **Squad availability / injuries / lineups -> a real rule.** Fix the missing Kaggle `games.csv` path (1 h), then owner decision on a veto or tilt (currently Context is display-only, w=0): spec amendment + tests 0.5-1 day.
4. **Use `scoringConceding` venue split in Season** (97% populated, home-at-home / away-away goals). `directive_model.py` already has the tier logic; port + backtest + version bump: 1 day.
5. **Wire `entityMismatch`** safely: first fix false positives in `entity_mismatch()` (`scrape_fixtures.py:1190`), then mark stats families N/A for the flagged side. 2-3 h.
6. **Shots family from `possessionValue` (SOT/shots, 95%)** as a new independent group: 1-1.5 days incl. calibration + backtest; speculative.
7. **Lake baselines as league-mu prior** for the 81 no-sample events: 2-3 h + spec amendment.
8. **Cards markets from `disciplinary`** (65 events carry "Match Cards"): 1 day, low value.
9. **Housekeeping:** make `gapfill_daily.py` report "empty" not "ok" when a fetcher writes no rows (1 h); delete or wire the Cline path (1 h); correct the `run.py:402` webGateBlocked wording and the `entityMismatch` docstring (15 min).

Next 2-minute action: open `tools/gapfill_daily.py:39` and give `xg-fallback` its required `--teams-file` argument (the one-line change that unblocks item 1).
