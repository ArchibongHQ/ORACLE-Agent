# HFPTS data-consumption ledger (old `tools/oracle_engine` vs SFPT reference)

Purpose: tell the author of `tools/hfpts_selection_engine.py` what the deprecated engine did with every sidecar/input group, what the SFPT reference (`tools/hfpts_reference/sfpt_reference.py`) already scores, and what to add. Evidence: code read at `tools/oracle_engine/*` (refs `file:line`), frozen 2026-10-28 slate (399 events, `.tmp/census/paths.txt`), frozen inputs file, and probes run on the frozen sidecar (`probe*` numbers below are measured, not estimated). Status: all sections written; "Not traced" list at the end.

Legend. Old-engine status: **Y** consumed, **P** partly, **N** not consumed. Mechanism tags: `FAM` voting family (a goals model with weight), `LAM` lambda input, `SOP` per-market screen, `GATE` hard exclusion, `CTX0` Context signal (vote only, weight 0 = display), `AN` analyst packet only, `LEG` legacy pricer only (runs, but does not choose the directive board: `run.py:603-610`), `RPT` rendered from raw sidecar by `render_top39_html.py::render_raw_json` (engine-independent). Proposed treatment: **(a)** extra SFPT source, **(b)** lambda adjustment, **(c)** gate/penalty, **(d)** verifier-packet-only, **(e)** not used. `E#` = component spec in section 2.

## 0. Headline findings (read first)

1. **SFPT's "xG model" fires on 380/399 fixtures but real xG exists on 15-27.** Of 381 xG blocks, `src` is `gismo-proxy`/`gismo-proxy-recent5` (a fit on the same season goals) on most sides; 255 fixtures are exactly mirrored (home xgf == away xga). Old rule: proxy never enters a lambda, never counts as xG (`xg_source.py:77`, `source_families.py:586`, `evidence_engine.py:557`). Real both-sides pairs: 27 (old `xg_side_pair`), 15 with both sides `understat`. SFPT tier-A (243 fixtures) is therefore inflated and the xG model double-counts goals data. Fix = E9.
2. **The old board's goals signal rests mostly on `stats.standings`** (Season, SeasonVenue, Table families, slate league mu, SLUMP screen). SFPT ignores `standings` completely. 200 fixtures have it (134 with both sides >= 5 played); 176 events say `standings_status=tables_empty` (cups). Fix = E1-E3.
3. **Context data (rest, injuries, weather, referee, lineup, travel, altitude, rotation, manager, trend, streak, dominance, press) was display-only in the directive board** (`families.context_weight = 0.0`, Context in `evidence_groups.display_only_families`; `method_params.json`). Numeric lambda adjustments exist only in the legacy pricer (`directive_model.py:288-520`). Do not claim the old board "used" them.
4. **Old pick eligibility = hard per-market SOP screens + gates** that SFPT lacks (CONSISTENCY, SLUMP, LOW_ENV, TEAM_BLANKS, BTTS_FORM, EMPIRICAL, ...; `market_sop.py:834`), plus `|p-fair| > 0.15` DATA_DISAGREEMENT, stale-row (>120 d) removal, entity-mismatch NO-BET and an H2H 6-year window. See section 3.
5. **Frozen `newsByTeam` is nearly useless to rule-based code:** 394 rows / 296 teams; sources transfermarkt 261 (squad lists), google_ai 104 (bot-check "unusual traffic" pages), rss_news 23 (headline bundles), fotmob 6; **no row has `category`/`polarity`/`verified`**, so every old news rule (`gates_policy.py:451`, `evidence.py:418`, `directive_model.py:333`) is inert on this slate.
6. Frozen `inputs_2026-10-28.json` has no `lakeBaselines` and no `calibrationFactor`; it has extra keys `strongBar`, `platformByFixture`, `consensusByEvent`, `date` (none read by Python). `e.referee`, `e.weather`, `e.liveInjuries` are `None` on all 399 events; `e.intel` does not exist. `lineup.*.count == 0` everywhere (lineups not out at 05:37Z).
7. **The analyst packet silently drops W/D/L:** `analyst.py:build_leg_packet` selects `standings.{won,drawn,lost}` but the sidecar keys are `w,d,l` (census). New packet must use `w,d,l`.
8. SFPT "stats.form" is not scored: `form` is read only for team names (H2H orientation, `sfpt_reference.py:174`). `last5/w/d/l/streak` are unused by SFPT (old: Table family + streak signal).
9. The old league baseline for the directive board is data-driven (`stats.league.goals_ft_avg/2` when `matches >= 20`, else slate estimator); `lakeBaselines` is legacy-only and id-keyed only (never league name). See E19.

## 1. Master table

Coverage = events (of 399) unless "sides". SFPT column notes what the reference already does so nothing is double counted.

### 1a. Inputs file (`inputs_<date>.json`)

| group | old engine mechanism + refs | coverage (frozen) | proposed treatment |
|---|---|---|---|
| inputs.bannedEventIds | Y GATE: id dropped before analysis, NO-BET `BETTING_CLOSED` "banned by owner" (`run.py:519`, `directive_select.py:2341`) | `[]` | (c) exclude pre-pricing; reason `BETTING_CLOSED` |
| inputs.newsByTeam | P LEG+AN: `candidates.news_for` (`:331`) -> `gates_policy.evaluate_news_intel` (`:451`: conflicting neg/pos regex = NO-BET, availability rows older than 48 h = stale, DQS +2/row cap 8, -4 per conflict/stale), `evidence._b_news` (`:428`, result markets only), `directive_model._injury_adjustments` (`:333`). Directive board: only analyst packet `stats.news` (<= 6 rows/side: category, polarity, summary, source, sourceDateUtc; `analyst.py:453+`) | 296 teams, 394 rows; no category/polarity/verified; 104 google_ai rows are bot-check pages | (d) packet only, after dropping rows whose text matches `unusual traffic`/`detected` bot-check and transfermarkt squad dumps (cap 6 rows/side, 300 chars). Injury lambda rule in E8 stays dormant until rows carry category+polarity |
| inputs.webGateBlocked | N: stamped into engineMeta and a warning (`run.py:521,845`); "platform/consensus ignored" but no Python module consumes them | `true` | (e) stamp only |
| inputs.calibrationFactor / ledgerN | N: stamped, `appliedToStakes: False` (`run.py:524-525,842-848`) | absent / 0 | (e) stamp only |
| inputs.lakeBaselines | P LEG: `directive_model.league_gpg_for` (`:206`, `byLeagueId` only) -> mu_team = gpg/2; `run._with_league_mu` (`:339`) stamps `leagueGoalsMu` by league NAME for `evidence.py`. Directive board never read it (no `lake` in `directive_select/market_scorer/source_families`) | absent | (a)/(b) resolver rank 2 in E19 (id-keyed only) |
| inputs.sidecarSha256 / sidecarPath / nowUtc / date / contractVersion | integrity: sha mismatch = warning (`run.py:843`); unknown contractVersion = exit 2 (`:94-110`); `nowUtc` is the only clock | present | keep (SFPT infra); never read wall clock |
| inputs.strongBar / platformByFixture / consensusByEvent | N in Python (`rank_market.py` legacy + TS only) | `{85,.85}` / `{}` / `{}` | (e) unused, reason: no Python consumer |

### 1b. Event-level keys and odds

| group | old engine mechanism + refs | coverage | proposed treatment |
|---|---|---|---|
| identity: eventId, home, away, league, leagueId, kickoff_utc, marketCount | Y GATE/key: kickoff <= now + 25 min or unparseable -> `BETTING_CLOSED` (`kickoff.analysis_min_minutes=25`, booking 10; `directive_select.py:2351`); `leagueId` (never name) keys league mu and goal-rich ids (`source_families.py:162`); league name feeds `is_thin`/`cup` regexes (`:54-75,151`); `marketCount` legacy doctrine only | 399 | (c) cutoff: analysis buffer 25 min (SFPT default 10 is the booking floor); key league data by `leagueId` |
| odds.allMarkets | Y: sole pricing source (`market_scorer.market_book:630`); Shin de-vig, DC fair = sum of two Shin 1X2 fairs (`:645-715`, `devig.method=shin`); `core.devig_shin` for legacy | 399 (~290-500 mkts each) | keep SFPT proportional/coverage de-vig (core maths untouched); (d) add `p_mkt_shin` for 1X2/2-way in packet only |
| odds.ahLadder | Y: AH rungs (`market_scorer.py:1132-1190`) + `ah_sign_proof` (`:733`: label identity and monotonic prices, spec 5.4) | rung 0.5: 245/222; +-1: 117; +-1.5: 129-148 | (c) hygiene: if ladder prices are non-monotone in the handicap, exclude AH picks of that fixture |
| odds structured: 1x2, dc, dnb, ah, ou15, ou25, ou35, btts, tt_home_05, tt_away_05 | N in directive path (read only by `evidence_engine.py:381-403`, `doctrine.py`, `report.py`) | 1x2 397, dc 383, dnb 379, ah 360, btts 334, ou25 373, tt_* 226-244 | (e) unused, reason: duplicates `allMarkets`; pricing uses `allMarkets` only |
| odds.half, odds.combo | N (not read by `market_scorer`/`directive_select`); SFPT uses `half.win_either_half` only as a fallback (`sfpt_reference.py:602`) | half 200-260, combo 220 | (e) unused beyond the existing SFPT WEH fallback |
| e.statscoverage | P: `standings_status=='tables_empty'` + cup regex -> reason "cup has no league table" (`source_families.py:921-989`); explicit-False flags give "data quality" text (`COVERAGE_REASONS:898`) ; `granular.*` report | tables_empty 176, found 204 | (d) packet `data_notes`; use `tables_empty` to skip E1-E3 silently |
| e.availability (event-level) | P: merged per key under `stats.availability` (`source_families.availability_side:712`, gismo wins); legacy `idx < 0.5` modifier -1.5 + cap C on RESULT/HANDICAP (`oracle_indep_run.py:1297`) | dict on 399, side populated 179-193, idx 20-37 | see stats.availability |
| e.referee | P: `count_slip._referee_rate:277` (needs `cardsRate`/`rate` + `matches`/`n`) -> cards lambda blend 0.35 if >= 8 matches (`specials.py:105`); analyst `referee` | 0/399 (None) | (d) packet; E20 only |
| e.weather | AN: forecast fallback `windKph/precipMm/tempC` (`analyst.py:328`) | 0/399 | (d) |
| e.liveInjuries | AN: `{home_count,away_count}` as `injuries_listed` | 0/399 | (d) |
| e.intel | P (inert): `intel_contract.py` reader, `intel_alignment.py` per-market `support`/`contradicted`, `directive_select.py:755-1056` (exclude contradicted market only if another clears support+10, else VETO; support<60 = DOWNGRADE). `method_params.intel.enabled=false, gate=off, rank=off`; never touches p/EV/stake | key absent (0/399) | (e) unused with reason "ships inert, absent from sidecar"; (d) pass `intel.support`/`intel.contradicted` if a block ever appears |

### 1c. `xg.<side>` (event level)

| group | old engine mechanism + refs | coverage | proposed treatment |
|---|---|---|---|
| xg.xgf, xga, n, src | Y FAM `xG(real)`: lam = max(.12, xgf_h*xga_a/mu*1.08), max(.12, xgf_a*xga_h/mu*.93), weight 0.8, n nominal 8 (`source_families.fam_xg:630`, `xg_side_pair:586`, `families.xg_*`); real only (src non-empty, not `gismo-proxy*`/`proxy*`, case-insensitive; `xg_source.py:77`); group "xG" in votes; DQ PROXY_XG -0.075 / NO_XG -0.15 (`directive_select.dq_of:1491`). `evidence_engine` also rejects mirrored blocks and requires src in {understat, fotmob}, n >= 3 for lambda use (`:557-600`) | xgf 380/381 sides; src: understat 15 pairs, proxy/recent5 most; real pair (old rule) 27; mirrored 255 | (c) **E9**: SFPT `xG model` only when both sides real + not mirrored + n >= 3 + src in {understat, fotmob}; else packet-only. Recompute data tier with E9 |
| xg.npxg, npxga (npxgf) | P: preferred over xgf/xga only if BOTH attack and defence exist (`xg_side_pair:586-608`); `shadow_fields.finishing_shadow` (report-only) | 21-26 | (a) inside E9: use (npxg, npxga) pair when both present |
| xg.venueXgf, venueXga, venueN | P LEG: S4 source when venue split used (`oracle_indep_model.py:640-687`, w .30); `evidence_engine.py:1297-1302` (understat only) | 22-36 sides | (a) **E5** venue-xG model (real xG only) |
| xg.ppda, oppda | P CTX0: `press` signal when |ppda_h - ppda_a| >= 2.0, lower PPDA favours (`source_families.py:731-806`); oppda AN | 21-26 | (d) packet + signal tag |
| xg.deep, deep_allowed, xgaSrc | AN only (`analyst._xg_flagged:130`) | 21-26 / 3-4 | (d) |

### 1d. `stats.*` groups (30)

| group | old engine mechanism + refs | coverage | proposed treatment |
|---|---|---|---|
| availability | P CTX0+AN: `key_player` (keyPlayerPresent 0 on exactly one side), `missing_starters` (gap of `missing_usual_starters` >= 2) (`source_families.py:744-753`, w 0); dq KEY_PLAYER_OUT -0.05/side (`dq_of`); `missing/doubtful/missing_top_scorer/formation/confirmed_xi` -> analyst (`analyst.soft_context:328`) | 202 ev (missing/doubtful 107/side; keyPlayerPresent 107-114; missing_usual_starters 66-95; formation 131-177) | (d) packet; (c) dq -0.05 per side with keyPlayerPresent == 0 (11 ev), tie-break only (E16) |
| commentary | AN: first 2 facts, 110 chars; legacy modifiers +0.5 "unbeaten" (result/handicap), -1.0 "clean sheet" (BTTS) (`oracle_indep_run.py:1322-1330`) | 133 | (d) |
| conditions | P CTX0: `travel_km >= 1500` and `altitude_m >= 1500 & away_home_altitude_m < 500` favour home (`source_families.py:769-778`); `wind_kmh >= 40` or code in {heavy rain, snow, storm} -> `conditions_under_vote`, recorded in the Under screen detail, **changes no verdict** (`:807`); temp/precip/referee -> AN | wind/temp/precip 284, altitude 285, travel 256, weather_code 3, referee name 61 | (d) packet + tags. No numeric effect (old had none) |
| congestion | P CTX0+LEG: `rest` signal (gap >= 2 d), `rotation` (rotation_risk -> favours opponent), lambda x1.03/x0.97 and short rest < 3 d x0.97 (`directive_model._rest_adjustments:288`, LEG only); `next_*` -> AN | 365-370 ev; rest_days 306-309 sides, median 12 d, **168/615 values > 30 d** (off-season/cup gaps); rotation_risk True: 52 home / 61 away | (b) **E8** rest with 7-day cap; rotation (d) |
| disciplinary | N for selection: AN (`discipline`), legacy `cards_signals` (`oracle_indep_signals.py:596`), legacy DQS +3 | 260-274 sides | (d); E20 if a Cards family is added |
| entityMismatch, entityMismatchSides | Y GATE: truthy flag AND >= 1 flagged side is a REAL mismatch (`level_or_no_overlap`) -> NO-BET `DATA_ENTITY_MISMATCH` (`directive_select._entity_mismatch:2206`, `source_families.real_entity_mismatch:523`, `data_hygiene.block_entity_mismatch`) | flagged 41; real 6 | (c) **E12** exclude fixture (all markets) |
| form | P: Table family `fp=(w*3+d)/5` needs `last5` (`fam_table:677`, coef 0.35); CTX0 `streak` (|d streak| >= 4); legacy DQS +15 | 381 | SFPT: names only. (a) **E3**; (d) streak tag |
| goals | N live (S3 legacy w .10, own `n`, HFA 1.10: `oracle_indep_model.py:609-638`; `evidence_engine.py:734` weight 0.6); anomaly flag `avg_scored > 5` (`oracle_indep_hygiene.py:124`) | 231-233 sides; n == 1 on 50 of 464 blocks; avg_scored > 5 on 5 | (e) unused, reason: n often 1, same matches as standings/scoringConceding (double count) |
| h2h | Y FAM `H2H`: meetings within 6 y, >= 3, oriented by names (`h2h_orient:121`), lam shrink k=3 toward mu*(1.08,.93), w = 0.35*min(n,6)/6 (`fam_h2h:647`); also SOP EMPIRICAL rows (`market_sop._h2h_oriented:180`); auto-drop if Brier skill <= 0 once n >= 300 (needs `method_state`) | 281 ev (>= 3 meetings 214); 21% of listed meetings (397/1885) older than 6 y | SFPT covers (freq w .6, last 8). (c) **E11** window only |
| league | Y: mu_L direct (`direct_league_mu:166`), `over{}` as Season-rate prior k=4 (`league_rate_prior:297`), `conversion` (E4), `corners_avg` (corner shrink target `corners_slip.py:273`; specials league mean `count_slip._league_mean:232`: /2, 1H /4), cards/offsides/fouls/shots/sot/yellow/red_avg (specials), goals_p1/p2 & btts -> AN | 360-378 (matches >= 20: 318) | SFPT covers over/btts/p1/p2/corners_avg. (a) **E19** mu; **E7** note; E4 conversion |
| lineup | N numeric: AN `managers` fallback; legacy doctrine lineup reliability; RPT | 123 ev, all `count == 0` | (d) manager names only |
| overunder | Y FAM Season: rates over15/25/35 = mean of two sides' totals, shrunk to league over rate k=4, blended 50/50 into the grid p for O/U 1.5/2.5/3.5 (`fam_season:245`, `season_ou_rate_blend`); legacy S8 scale clamp .75-1.35 w .12; `ht_/sh_` RPT | 306-309 (venue 256-269; ht/sh 220) | SFPT covers (`ou_extra`, `half_extra`). none |
| positionHistory | P CTX0: `trend` when |trend_last5 gap| >= 4 favours the improving side (`source_families.py:755`); rest RPT | 201 | (d) tag |
| possessionValue | P: `corners_avg` -> corner SeasonTable group (`corners_slip.corner_groups:194`, w 1.0); `shots_on_target_avg`, `goals_conceded_avg`, `matches` + league conversion -> ShotsProxy (`fam_shots_proxy:382`, w 0.5, only when real xG pair absent); `possession_pct_avg` -> CTX0 `dominance` (gap >= 10); cards/offsides/free kicks -> AN + specials Season group | 271-280 sides; corners both 254; SoT both 254; possession 84-90; SoT > 8 on 44 sides (implausible flag) | (a) **E6** season corners; (a) **E4** shots proxy; (d) dominance tag |
| recentCorners, recentCornersAgainst | Y corner Recent5 group: lam_h = clamp((rc.home + rca.away)/2), lam_a = clamp((rc.away + rca.home)/2), clamp [1.5, 12], w 0.7, group needs `recentGoals.n >= 5` (`corners_slip.py:206-211`); NB var-ratio 1.2 | 347-355 | SFPT covers (`L5 corner avgs` w .8). none |
| recentGoals | N for directive families (Recent5 reads `recentMatchDetails`); legacy S5 only when no venue split (w .16); `corners_slip` sample gate; `evidence_engine` w 1.1 | 381 | SFPT `form-goals model` (w .8) already uses it; correlated with row frequencies. keep, none |
| recentMatchDetails | Y FAM Recent5: last 5 rows/side, rows at today's venue weight 2x, shrink k=3 to mu, lam_mult with hfa (1.04,.965), **w 0.7**, needs >= 4 rows (`fam_recent:545`, `minimums.recent_records_min=4`); `fh_share` prior .44 (weight 25, clamp [.40,.50]) (`:871`); SOP screens and EMPIRICAL rule; hygiene: rows older than 120 d removed first (`drop_stale_recent:436`); legacy: games with gf+ga >= 12 trimmed (`oracle_indep_hygiene.py:50`) | 381 ev (>= 4 rows both sides 373); HT scores on 2759/3777 rows; 29 ev with stale rows; 9 rows >= 12 goals | SFPT covers (rows are freq sources). (c) **E10** stale; optional E18 |
| recentMatchDetails_long | Y corner Recent10 group: rows 6-15, `cf`/`ca`, w 0.7, needs 10 rows both sides (`corners_slip.recent10_rows:252`); stale rows removed too (`drop_stale_recent`) | 357-364 (>= 14 rows both: 211) | SFPT covers. (c) E10 |
| scoringConceding | P: SOP `season_rates` (own-venue sub-block, matches >= 5, scored = 1 - failed_to_score_rate, conceded = 1 - clean_sheet_rate; pooled with recent rows weighted by max(matches-5, 0); can only tighten) (`market_sop.py:96-135`); LEG tier-1 venue-split lambdas (`directive_model._venue_split_lambdas:519`, shrink K=4); legacy S2 w .22; `minutes` unused | sub-blocks 247-282, total 306-309, minutes 112-115; venue matches >= 3 both: 130 | SFPT covers (venue-split model, btts/fts/cs, 1H/2H). Pooling goes into E13; `minutes` (e) unused, reason: 5-match sample |
| seasonHalves | Y: season first-half share when each side matches >= 5 (`season_fh_share:843`); else row estimate | 203-204 (usable 87) | (b) **E7** |
| specialsRecent | P: count pricers Recent5 group (cards, offsides, fouls, shots, sot, corners), gate `n >= 5` both sides (`count_slip.py:138-176`, `market_sop.specials_ready:790`); AN `specials` | 298-316 (n >= 5 both: 93) | SFPT uses corners only. (e) for count markets unless E20 |
| squadAverages | N: AN `squad`; legacy DQS +5 | 297-346 sides | (d) |
| standings | Y FAM Season (`fam_season:245`), SeasonVenue (`:336`), Table via points (`:278`), league mu estimator (`:197`), goal-rich Tier B (`directive_select.py:1443`), dq NO_BASELINE (< 10 played), SLUMP via `season_recent_gap` (`:1038`), motivation (pos/played/tableSize; LEG `directive_model.py:402`), AN | 204-205 sides; both >= 5 played: 134; >= 10: 85; venue >= 3 both: 125; tables_empty 176 | SFPT ignores. (a) **E1, E2, E3**; (b) motivation in E8; gate SLUMP in E13 |
| teamInfo | P CTX0: `manager_days` fallback for `new_manager` | 269-285 | (d) |
| teamProfiles | P: `name` vs listed name drives entity mismatch; `manager`/`manager_days` -> CTX0 `new_manager` (<= 30 d favours opponent) and AN; jerseys/stadium/social RPT | names 382; manager 283-294; stadium 290-315 | (d) packet managers; jerseys (e) unused |
| topAssists, topGoals | AN only; legacy +1.0 modifier when top scorer >= 3 goals on TEAM/TOTAL markets (`oracle_indep_run.py:1303`) | 35-36 / 66 | (d) |
| venue | AN: capacity, pitch "105x68"; RPT coords | 279-290 | (d) |

## 2. Component specs referenced above (all additive; `HFPTS_ENRICH=off` removes every one)

**Integration contract.** `ENRICH = os.environ.get("HFPTS_ENRICH", "on") != "off"`. Hook points in the reference: `build_ctx` (append `Model`s, s1 override, input hygiene before `rows_*` are built), `corner_mu` (append E6), `price_fixture` (after `combine`), `passes` (gates), `select` (dq tie-break). Enrichment sources use the existing dict shape `{name,p,n,w,kind}` plus `enrich: True` and a name prefix `E:` so evidence strings and the verifier packet show provenance. `combine()` stays untouched. Two guard rails (proposals, not tuned on outcomes): (1) **gates read baseline sources only**: compute `core_n_src` / `core_W` from non-enrich sources and use those in `passes()` (CFG `min_src` 4, `min_W` 1.8), so enrichment can never rescue a thin-data pick and ENRICH on/off admit the same pool; (2) **`ENRICH_W_CAP = 1.0`**: if the summed `w*rel(n)` of enrich sources exceeds 1.0, scale them down proportionally (keeps the `3 : W` market weight from drifting). Enrichment `Model`s feed every goal-predicate family the existing `Model`s feed (1X2, DC, DNB, AH, Goals O/U, Team Goals, BTTS, CS/WTN, WEH, halves, combos) unless a tag says otherwise. Old family weights (Season `min(n,15)/15`, SeasonVenue `.45*min(n,7.5)/7.5`, Recent5 .7, xG .8, H2H `.35*min(n,6)/6`, Table .6, ShotsProxy .5; `method_params.json families`) are on a different scale from SFPT's (xG 1.0, form 0.8, venue 0.8, times `rel(n)=n/(n+8)`), so the SFPT `w` below are re-based, not copied.

**Notation.** `shrink(r,n,m,k) = (r*n + m*k)/(n+k)`; for a season total `gf` over `n` games `shrink(gf/n, n, m, k) = (gf + k*m)/(n + k)`; `K = 4` (`SMALL_SAMPLE_K`, `season_shrink_k`); `hfa = (1.08, 0.93)` (`season_hfa`); `floor = 0.12` (`lambda_floor`).

**E19 league mu resolver** (per-team goals/game for a league). Order: (1) `stats.league.goals_ft_avg / 2` when `stats.league.matches >= 20` (`direct_league_mu`, `source_families.py:166`; 318 ev); (2) `inputs.lakeBaselines.byLeagueId[leagueId] / 2`, **id only, never league name** (`directive_model.py:206-235`; absent in the frozen inputs); (3) slate estimator: per team `x=(gf+ga)/(2*played)` for `played >= 4` over events sharing the `leagueId`, `mu_L = (sum x + GMU*4)/(n + 4)` (`league_mu:197-229`, `league_mu_shrink_k=4`, `league_mu_min_played=4`); (4) none -> skip E1-E4, never a silent 1.325 (old `directive_model` fell back to `DEFAULT_LEAGUE_GPG 2.65 / 2`; the live families path returned NaN). Record `muSource`.

**E1 season-table model** (kind `model`, w 0.8, n = `min(played_h, played_a)`). Needs both `standings.<side>.played >= 5` (`minimums.season_games_min=5`; owner flipped 5 -> 1 -> 5, `season_required=false`), gf/ga present, E19 mu. `ah=(gf_h+K*mu)/(n_h+K)`, `dh=(ga_h+K*mu)/(n_h+K)`, `aa`, `da` likewise; `lam_h = max(.12, ah*da/mu*1.08)`, `lam_a = max(.12, aa*dh/mu*0.93)` (`fam_season:245`, `lam_mult:99`). Coverage 134 ev. The league over-rate prior on Season rates (`league_rate_prior`) is NOT added: SFPT already has `league O-rate` (w .6) as a separate source.

**E2 season-venue model** (kind `model`, w 0.5, n = `min(venue played)`, requires both >= 3 = `venue_min_played`; 125 ev). `bh = standings.home.venue.home`, `ba = standings.away.venue.away`; `mh = 1.08*mu`, `ma = 0.93*mu`; `ah=(gf_bh+K*mh)/(n_h+K)`, `dh=(ga_bh+K*ma)/(n_h+K)`, `aa=(gf_ba+K*ma)/(n_a+K)`, `da=(ga_ba+K*mh)/(n_a+K)`; `lam_h = max(.12, ah*da/(1.08*mu))`, `lam_a = max(.12, aa*dh/(0.93*mu))` (no second hfa) (`fam_season_venue:336`). Old rule: shares Season's source so it never counts as an extra independent family (`independent_sources:698`): flag `count_src=False`. Skip E2 when the SFPT venue-split model exists with n >= 5 (same venue split, shorter window).

**E3 table-form model** (kind `model`, results-only: fams `1X2`, `Double Chance`, `DNB / No Bet`, `Asian Handicap`; w 0.6; n = `min(played)`; needs E1). `ppg = points/played`; if both venue blocks >= 3 use home-at-home / away-away PPG and drop the home constant; `fp = (w*3 + d)/5` from `stats.form.<side>` when `last5` exists; `sup = 0.55*(ppg_h - ppg_a) + 0.35*(fp_h - fp_a) + (0 if venue ppg else 0.25)`; `T = E1.lam_h + E1.lam_a`; `lam_h = max(.15, (T+sup)/2)`, `lam_a = max(.15, (T-sup)/2)` (`fam_table:677`, `table_*` params). Old: results-only (`RESULTS_ONLY`, `source_families.py:49`).

**E4 shots-proxy model** (kind `model`, w 0.5, n = `min(possessionValue.matches)` >= 5; 96 ev). Only when E9 finds no real xG pair. `lam_h = max(.12, shrink(SoT_h*conv*(GCA_a/mu)*1.08, n_h, 1.08*mu, K))`, `lam_a` mirrored with 0.93; `SoT = possessionValue.<side>.shots_on_target_avg`, `GCA` = opponent `goals_conceded_avg`, `conv = stats.league.conversion` (`fam_shots_proxy:382`). Never labelled xG. Skip a fixture if either `SoT > 8` (implausible sustained average, `oracle_indep_hygiene.py:124`).

**E5 venue-xG model** (kind `model`, w 0.8, n = `min(venueN)` >= 3; real xG only per E9). `lam_h = (home.venueXgf + away.venueXga)/2`, `lam_a = (away.venueXgf + home.venueXga)/2` (SFPT additive form; old S4 multiplicative `/PER_TEAM_MU`, `oracle_indep_model.py:640`). 22-36 sides.

**E6 season corner source** (append to `corner_mu` tuple shape `(name, mh, ma, n, w)`; w 0.8). `mh = possessionValue.home.corners_avg`, `ma = ...away` (own corners won per game), clamp [1.5, 12] (`corners.lambda_clamp`); `n = min(possessionValue.matches)`; if `n >= 5` full weight; if `2 <= n < 5` shrink each toward `stats.league.corners_avg/2` with K=4 and scale w by `n/5`; `n < 2` skip (`corners_slip.corner_groups:194-250`). 254 ev. Old extra rule: a corner Over needs one season-level group ("SeasonTable required", `corners.slip.require_non_recent_group`) -> (c) penalty 0.03 on corner picks that have neither E6 nor >= 10 long-run rows.

**E7 first-half share override** (b). `s1 = clamp(sum(goals_p1)/(sum(goals_p1)+sum(goals_p2)), 0.40, 0.50)` over both sides when each `seasonHalves.matches >= 5` (`season_fh_share:843`, 87 ev); otherwise keep SFPT's league ratio (`goals_p1_avg/goals_ft_avg`, clip .38-.50). Old code deliberately did not use the league ratio ("describes the league, not these two teams").

**E8 lambda context adjustments** (b; the only numeric context use in the old repo, LEG path `directive_model.py:288-520`, constants `directive.py:78-82`). Applied to every enrichment AND baseline `Model` before the pmf, not to freq sources or corner models. Per-side factor product is clamped to [0.90, 1.10] (`LAMBDA_ADJ_MIN/MAX`), then lambda clamped to [0.15, 4.6]. Items:
- rest: `r = min(rest_days, 7)` (**deviation**: old had no cap; 168/615 values > 30 d); gap `|r_h - r_a| >= 2` -> rested side x1.03, tired side x0.97; any side `r < 3` -> that side x0.97. Fires: 108 side-adjustments (54 ev with gap >= 2 d), 7 short-rest.
- motivation: derby (`gates_policy.detect_high_stakes` reason "rivalry pair", `RIVALRY_PAIRS`) both x0.95; `pos <= 2 and played >= 20` x1.03; `pos >= tableSize - 2 and played >= 20 and tableSize >= 6` x1.03; skip silently if `tableSize` absent. Fires 9 title + 18 relegation sides (southern-hemisphere and similar leagues).
- injuries (news rows with `category in {injury,suspension,availability}`, `polarity == negative`, `verified is not False`, role regex STRIKER `striker|forward|attacker|winger|st\b|cf\b`, DEFENDER `defender|centre-back|center-back|goalkeeper|keeper|cb\b|gk\b` on `position/role/text/title`; no role -> no adjustment): own attack x0.95 per striker row (max 2), opponent attack x1.04 per defender/keeper row (max 2). Dormant on the frozen slate.
- 78 ev carry at least one rest/motivation adjustment (probe). Record each applied factor in `enrich.adjustments` for the packet.

**E9 xG provenance gate** (c). `real(side)`: finite numeric `xgf`/`xga`, `src` non-empty, `src.lower()` not starting with `gismo-proxy` or `proxy`. Pair uses `(npxg|npxgf, npxga)` when both exist else `(xgf, xga)`. Model use additionally needs: not mirrored (`|h.xgf - a.xga| < 1e-9 and |h.xga - a.xgf| < 1e-9` = mirrored, 255 ev), `n >= 3`, `src in {understat, fotmob}` for both sides (`evidence_engine.py:88-95,557`). `google_ai` xG (36 sides) passes `xg_side_pair` but not the evidence-engine model rule: packet-only. Otherwise the SFPT `xG model` is dropped (packet keeps the numbers tagged `kind: proxy`). Data tier A requires a qualifying xG pair.

**[2026-10-28 owner decision] Default `HFPTS_PROXY_XG=reduce`:** the paragraph above is the `drop` mode. Default `reduce` keeps gismo-proxy / non-real xG as a BASELINE 'xG model' source at weight 0.5 (0.25 when mirrored) which counts toward min_src/min_W; real understat/fotmob pairs keep 1.0 and alone qualify for data tier A; a missing `n` on understat/fotmob is accepted. `full` = pure-skill weights. Frozen 10-28: gated pool off 4,559 / reduce 2,788 / drop 2,107 / full 4,281.

**E10 stale-row filter** (c). Remove `recentMatchDetails` and `recentMatchDetails_long` rows whose `date` (`DD/MM/YY`, `DD/MM/YYYY` or ISO) is more than 120 days before `--now`, BEFORE any window/frequency is cut; undated rows kept (`drop_stale_recent:436`, `data_hygiene.recent_max_age_days=120`; 29 ev affected). After filtering, `< 4` rows on a side disables row-frequency sources for that side (`recent_records_min`).

**E11 H2H window** (c). Keep meetings with `uts` within 6 years of `--now`; need >= 3 else drop the H2H source (`fam_h2h:647`, `h2h_max_years=6`, `h2h_min_meetings=3`). SFPT's name orientation is fine (uses 1607/1608 meetings, old `h2h_orient` 1882/1885 raw).

**E12 entity mismatch gate** (c). Applies when `stats.entityMismatch` is truthy. For each side in `entityMismatchSides` (else both) compare listed name with `stats.teamProfiles.<side>.name`: REAL mismatch if team-level markers differ (reserve/`res`, youth/`U-nn`, women) or the normalised names (lower-case, accents stripped, drop affixes `fc fk sk ca jk cd ac sc afc club de the` and level words) share no token of length >= 3 and neither contains the other (`real_entity_mismatch:523`). Any real mismatch -> fixture excluded, reason `DATA_ENTITY_MISMATCH` (41 flagged, 6 real). Missing profile name = no evidence.

**E13 per-market SOP screens** (c, default effect: exclude, as old; `fail` only, `na` passes). Windows are the last 5 `recentMatchDetails` rows per side (post E10); every screen is `na` when either side has < 4 rows. Mapping to SFPT keys in brackets.
- LOW_SCORING [18|O|0.5, 18|O|1.5, 18|O|2, 1H O0.5]: higher scored-rate side >= 0.8 AND other >= 0.4 (`_rule_over_low:261`).
- CONSISTENCY [18|O|2.5, 18|O|3, 18|O|3.5, team O2.5/3.5, CS/WTN]: both sides scored in >= 3/5 AND at least one side conceded in >= 3/5 (`_rule_match_over:282`); team O1.5 home [19|O|1.5]: scored 2+ in >= 3 of last-5 HOME rows (`:410`).
- AWAY_FORM [20|O|1.5]: scored 2+ in >= 3 of last-5 AWAY rows (`:423`) plus vote edge >= 0.05 and odds cap (`team_gates`).
- TEAM_BLANKS [19|O|0.5, 20|O|0.5]: backed scored >= 4/5 AND opponent clean sheets <= 2/5; season block pools in, can only tighten (`:367`).
- BTTS_FORM [29|Yes]: both scored-rate >= 0.6 and both conceded-rate >= 0.6; season pool can only tighten (`:468`). [29|No] mirror: either side blanks on `1-scored >= .6` and opponent keeps clean sheets `1-conceded >= .6` (`:505`).
- SLUMP [18|U|3.5, 18|U|4.5]: pooled season goals/game minus pooled last-5 goals/game > 0.8 -> fail (`:300`, `source_families.season_recent_gap:1038`; needs standings).
- LOW_ENV [18|U|3.5, 18|U|4.5]: fail if de-vigged fair < 0.69 (U3.5) / 0.76 (U4.5), or Season or Recent5 family total (lh+la) > 2.6 / 3.0, or either family missing (`sop.under_env`, `:334`). Needs old family totals: compute from E1 and the SFPT form-goals model; the author must decide the Recent5 stand-in. The file's own caveat: 8 days of evidence, re-check after >= 150 settled Unders.
- ROUTE_WEAK [854|2.5 "Home or Over 2.5", 858|2.5 "Away or Over 2.5"]: side Shin fair >= 0.40 OR Over 2.5 Shin fair >= 0.50 (`:441`).
- EMPIRICAL [all of the above plus BHU-No, BTTS, team O/U, O/U]: `emp = (hits + 4*fair)/(n + 4)`, fail iff `n >= 6` and `emp <= fair - 0.10`; rows = both sides' last 5 plus oriented H2H within 6 y (`_rule_empirical:745`, `empirical_counts:567`; push totals excluded from `n`; BHU-No counts a game as a hit if either half had >= 2 goals).
- GAME_STATE [1X2/DC/DNB/AH, team corner Overs]: fail if the 1X2 Shin fair of either side >= 0.60 (`corners.fav_fair_max`; results screen `:808`; team corners backed side only). Owner-confirmed 2026-10-15.
- SPECIALS_SHORT: `specialsRecent.n >= 5` both sides for any specials/corner-extra market (`:774-806`).

**E14 DATA_DISAGREEMENT** (c). Old: exclude if `|p_vote - fair| > 0.15` (`gates.veto_abs_gap`), also `edge >= 0.03` and `p_vote >= 0.50` (`is_eligible:1087`). SFPT analogue: exclude if `|p_stats - p_mkt| > 0.15`. The threshold is carried verbatim from a different probability construct; re-tune on a backtest.

**E16 data-quality score** (c, display + last tie-break only, as old `directive_select.dq_of:1491`): `dq = 1 - sum(deductions)`: NO_XG 0.15 (no xG record) or PROXY_XG 0.075 (xG exists but proxy/one-sided; both from E9), NO_BASELINE 0.10 (a team `played < 10`), NO_H2H 0.10 (H2H absent after E11), KEY_PLAYER_OUT 0.05 per side (`keyPlayerPresent == 0`), NO_LEAGUE_MU 0.15 (E19 found no sample). `data_quality.py` (`directive_dq`, `leg_dq`) has no non-test caller; do not port it.

**E17 labels** (c). Replace `VOLATILE_RX/WOMEN_RX` with the contract regexes `senior.non_senior_league_pattern` and `non_senior_team_pattern` (`method_params.json`): old flags 67 ev vs SFPT 37 volatile + 26 women; five B-team fixtures slip through SFPT (`FK Pribram B`, `Bengaluru B`, `CA Independiente B`, ...). Keep SFPT effect (women kept, tagged; volatile excluded from accas).

**E18 outlier trim** (optional, low value). Exclude rows with `gf + ga >= 12` from rate sources; flag `>= 8` (`oracle_indep_hygiene.py:50-92`; 9 rows >= 12, 96 rows >= 8 on this slate). Legacy ensemble only.

**E20 count-market family** (optional; only if the engine adds Cards/Offsides/Fouls/Shots/SOT markets; SFPT SKILL section 6 deliberately skips them). `lam_side = shrink(for_side*against_opp/league_mean, n, league_mean, 4)` (`specials.count_lambda:81`), groups Season (`possessionValue` averages, n = `matches`) and Recent5 (`specialsRecent`, n = `.n`), league per-team mean = `stats.league.<stat>_avg / 2` (1H: /4; missing league key = not applicable, `count_slip._league_mean:232`); negative-binomial overdispersion `phi`: cards 1.3, fouls 1.15, offsides 1.25, shots 1.1, sot 1.1 (`specials.phi_default`); cards blend referee rate `0.65*team + 0.35*ref/2` when referee `n >= 8` (none available on this slate). Gate E13 SPECIALS_SHORT.

## 3. Gates and hygiene to port

### 3a. Order in which the old engine decides a fixture/market is analysable (`directive_select.run_method:2266`, `is_eligible:1087`)

| # | rule | refs and numbers | effect | SFPT today | proposal |
|---|---|---|---|---|---|
| 1 | banned event | `inputs.bannedEventIds` (`:2341`) | NO-BET `BETTING_CLOSED` | none | exclude |
| 2 | kickoff unparseable or <= now + 25 min | `kickoff.analysis_min_minutes=25` (`:2351`), booking floor 10 | NO-BET `BETTING_CLOSED` | `--buffer-min 10` | analysis 25, booking 10 |
| 3 | entity mismatch (real) | E12 (`:2365`) | NO-BET `DATA_ENTITY_MISMATCH`, never analysed | none | E12 |
| 4 | stale rows | E10, 120 d, undated kept | rows removed before windows | none | E10 |
| 5 | minimum recent rows | `recent_records_min=4`; only Recent5 is *required* (`season_required=false`); Season/Table need `played >= 5` both | missing Recent5 -> `INSUFFICIENT_DATA`; missing Season -> analysed on other groups | `min_src 4`, `min_W 1.8` | keep SFPT gates on baseline sources; add "< 4 rows after E10 -> no row sources" |
| 6 | independent sources | `gates.candidate_min_applicable=2`; Season and SeasonVenue count once (`independent_sources:698`) | candidate not admitted | n_src counts every source | `count_src=False` on E2 and E3 |
| 7 | price sanity | `odds > 1`, `fair > 0`; pick-time floor `> 1.25` for Over 1.5, Home/Away Over 0.5 (`allowed_markets.pick_odds_floor_exclusive`) | `floor_ok=False` | `min_odds 1.25` global | covered |
| 8 | disagreement / edge / probability | `|edge| <= 0.15`, `edge >= 0.03`, `p_vote >= 0.50` (`gates`) | ineligible | `min_gap 0.02` only | E14 |
| 9 | agreement of evidence groups | groups SeasonTable (Season+Table), Recent5, H2H, xG; green if `p >= fair + 0.02`, opposing if `p <= fair - 0.02` (`flags`); STRONG: >= 3 green groups (or >= 2 and all applicable green), 0 opposing; SUPPORTED: >= 2 green, 0 opposing (`evidence_groups`) | tier; ineligible otherwise | `sd` penalty | keep SFPT; optionally report `green/opposing` counts per source group in the packet |
| 10 | per-market SOP and team gates | E13; `team_gate_ok` (`market_scorer.py:362`: away O1.5/2.5 form+edge+odds, DNB-away needs Table green and home winless over last 3 rows, underdog DC needs edge >= 0.05) | `sop_ok=False` etc. | none | E13 |
| 11 | corner game state | team-corner Over refused if backed side 1X2 fair >= 0.60 (`corners_slip.py:347+`) | `game_state_ok=False` | none | E13 GAME_STATE |
| 12 | totals direction | among eligible, best total Over vs best total Under compete; loser side `direction_ok=False` (`apply_direction_rule:2121`) | drops one side | one pick/fixture | covered by one-pick rule |
| 13 | Under legs | contract bans Under legs except U3.5/U4.5 (`apply_boundary_guards:581`; `HFPTS_ENGINE.md` 1.3) | not carried | n/a | contract rule (already in `HFPTS_ENGINE.md`) |
| 14 | AH sign proof | `ah_sign_proof` (`market_scorer.py:733`) | AH rungs refused if non-monotone | none | gate on `ahLadder` |
| 15 | unmapped market | `contract/market_types.json` (`unmapped_guard`) | candidate dropped, counted | n/a | `HFPTS_ENGINE.md` |
| 16 | analyst | VETO removes the leg; DOWNGRADE halves stake; SWITCH re-aims to a priced sibling (`analyst.py`) | see section 4 | n/a | Sonnet verifier |

Labels (`labels_for:1471`, per record): `senior` / `thin` (`is_thin:151`, contract regexes; thin excluded from Elite/Bankers and from slips with `exclude_thin`, `directive_slips.py:569`), `goal_rich` (named `leagueId` list, or senior league whose slate mean >= 2.9 goals over >= 2 fixtures: Tier B, `_tier_b_leagues:1443`; ranking only), `cup` (`is_cup_fixture`, cup regex; goal-slip exclusion). Port `thin` (E17) and carry `cup` / `goal_rich` into the packet; `goal_rich` is not a gate.

### 3b. League baseline / `lakeBaselines` handling (ii)

- Directive board: league mu is `direct (stats.league, matches >= 20)` else slate estimator (E19). `lakeBaselines` (league -> goals/game) is read only by the legacy pricer: `byLeagueId` (never `byName`: the name `Championship` collides across countries, `directive_model.py:206-235`) divided by 2 for mu_team; `_with_league_mu` (`run.py:339`) copies a name-keyed value into events for `evidence.py`. Absent in the frozen inputs.
- Slate-wide calibration has no SFPT analogue and should NOT be ported: the old engine fits home advantage H (grid 1.00-1.20), Dixon-Coles rho (-0.05..-0.20), goal level S (0.90-1.10) so slate means of P(home), P(draw), P(over 2.5) match the de-vigged market, plus a strength-gap kappa (1.0-1.5) (`slate_calibration.py:77-190`); SFPT instead blends each selection with its own market price (`A_market=3`). Note the SFPT `Model` has no Dixon-Coles low-score correction (old rho -0.2 on the frozen run, see `HFPTS_ENGINE.md` section 2).
- `contract/method_state.json` does not exist in this worktree, so the old learned layers (Benter alpha/beta, shrink weights, recalibration, h2h auto-drop) ran at defaults; nothing to port.

### 3c. Already covered by SFPT (do not add again) (iii)

| SFPT already scores | old engine equivalent | note |
|---|---|---|
| `recentMatchDetails` rows as freq sources (home rows as is, away flipped, H2H w 0.6) | Recent5 family + EMPIRICAL | do not add a Recent5 lambda model: it is the same 5 games as `recentGoals` |
| `recentGoals` -> "form-goals model" w 0.8 | legacy S5 only (w .16) | already more generous than old; correlated with the row frequencies above |
| `scoringConceding.<side>.<home|away>` -> "venue-split model" (n >= 3) | tier-1 `directive_model` lambdas; SOP season pool | E2 overlaps it: skip E2 when this exists with n >= 5 |
| `scoringConceding` btts / failed_to_score / clean_sheet / goals_1h/2h / scoring_1h_rate | SOP `season_rates` | E13 pooling uses the same fields; do not add as sources again |
| `overunder` total/venue `overXX_pct`, `ht_/sh_` | Season family O/U blend, legacy S8 | covered |
| `league` over/btts/goals_p1/p2/corners_avg | league prior on Season rates; corner shrink target | covered; E19 only changes mu |
| `h2h` (last 8, oriented by `form.name`) | H2H family | E11 window only |
| `recentCorners(+Against)`, `recentMatchDetails_long`, `specialsRecent.corners`, league corner avg | corner Recent5/Recent10 groups | E6 adds only the season group |
| `xg.xgf/xga/n` -> "xG model" w 1.0 | xG(real) family | E9 gates it |
| `odds.half.win_either_half` fallback | n/a | keep |

## 4. Verifier packet contents (Sonnet verifier; old Opus analyst packet = `analyst.build_leg_packet:453`)

Transport facts to keep (`analyst.py`): default model `claude-sonnet-5-5` via `ORACLE_ANALYST_MODEL` (`:54`), `PROMPT_VERSION analyst-v5`, batches of 8 legs per call, 4 parallel, 90 s per call, 480 s total, one retry per missing leg, content-addressed cache; shortlist = unique `(eventId, type_key)` across the slips (`:1082`); an unreviewed leg counts as KEEP and is reported as `partial`. Actions `KEEP | DOWNGRADE | VETO | SWITCH`; reasons `STAT_CONTRADICTION, DRAW_HEAVY_PROFILE, MOTIVATION, NEWS_CONTEXT, DATA_SANITY, THIN_SAMPLE, GAME_STATE` (`:56`); caution reasons `STAT_CONTRADICTION, GAME_STATE, DRAW_HEAVY_PROFILE`. Verdict validation (`validate_verdict:635`) to keep verbatim: a DOWNGRADE/VETO must cite >= 1 existing dotted key and a legal reason; roots (`leg`, `model`, `stats`, `context`, `leg.legId`, `leg.fixture`, ...) are not evidence; a verdict citing only `context.*` becomes KEEP; a KEEP carrying a caution reason becomes DOWNGRADE if it cites real keys, else the reason is dropped; SWITCH only to a `type_key` in `alternatives` and must cite non-context evidence; everything after the PICKS line is untrusted data. Evidence-key vocabulary = every dotted path of the packet (`flatten_keys:242`, list items by index).

Packet = `{"leg":{...}, "model":{...}, "stats":{...}, "alternatives":[...], "context":{...}}`; absent value = absent key (`_prune`). Exact keys:

- `leg.`: `legId` (`eventId|key`), `eventId`, `type_key` (SFPT key, e.g. `18|O|2.5`), `selection` (label), `fixture`, `league`, `leagueId`, `kickoff`, `senior`, `thin`, `cup`, `goal_rich`, `market` (family), `odds`, `tier` (A/B/C data tier after E9), `snapshot_age_h`.
- `model.` (SFPT numbers, new): `p_comb`, `p_stats`, `p_mkt`, `p_mkt_shin`, `sd`, `n_src`, `W`, `core_n_src`, `core_W`, `push`, `p_win`, `ev`, `fair_odds`, `score`, `srcs` (list of `{name, kind, p, raw, n, w, k}` for every source incl. `E:` ones), `lambda` (`{home, away, total}` per Poisson model name, after E8), `s1`, `dq` (`{score, deductions[]}`), `gates` (`{sop_ok, sop_reasons, sop_detail, team_gate_ok, game_state_ok, disagreement_ok, ah_sign_ok}`), `enrich` (`{on, adjustments[], dropped_sources[], mu, muSource, xg_kind}`). Old `model.*` keys worth keeping by name for continuity: `p_vote`->`p_comb`, `g`->`p_stats-p_mkt`, `green_groups`/`opposing_groups`, `per_family`->`srcs`, `lambda`, `corner`, `sop`.
- `stats.`: `standings.{home,away}.{pos,points,gf,ga,played,w,d,l}` (**w/d/l, not won/drawn/lost**), `standings.tableSize`, `recent.{home,away}[]` (last 5: `venue, gf, ga, htGf, htGa, date`), `venue.{home,away}.{n, gfAvg, gaAvg}` (rows at today's venue), `h2h` (`{homeWins, draws, awayWins, n, drawRate}`), `h2h_meetings[]` (<= 6: `home_team, away_team, home_goals, away_goals, date, uts`), `xg.{home,away}` (all scraper keys by name: `xgf, xga, src, xgaSrc, n, npxgf, npxg, npxga, xagf, ppda, oppda, deep, deep_allowed, venueXgf, venueXga, venueN` + `kind: real|proxy`; add `mirrored`), `corners` (`recentCorners`, `recentCornersAgainst`, `possessionValue.<side>.corners_avg`, plus `long_run_avg.{home,away}.{cf,ca,n}`), `overunder` (season block as in sidecar), `scoringConceding.{home,away}.{total,home|away}` rates (btts_rate, failed_to_score_rate, clean_sheet_rate, scored/conceded_avg, matches), `recentGoals`, `form.{home,away}.{last5,streak,w,d,l}`, `positionHistory.{home,away}.{current,trend_last5,tableSize}`, `league` (`goals_ft_avg, goals_p1_avg, goals_p2_avg, over, btts_rate, corners_avg, matches`), `news.{home,away}[]` (<= 6: `category, polarity, summary, source, sourceDateUtc`, after the bot-check filter), `dq`, `oddsAgeMin`, `nullMapGaps` (names of missing groups), `intel` (only if a block exists: `status, coverageN, stale, sources, support{marketId}, contradicted[]`).
- `alternatives[]` (<= 5 priced same-fixture siblings that pass the gates, best edge first): `type_key, market, odds, p_comb, edge_pts`. SWITCH may only name one of these.
- `context.` (soft, cap 600 chars compact JSON, items added in this priority until the cap, `analyst.soft_context:328`): `cards` (possessionValue yellow/red avg), `discipline` (disciplinary total/yellow/red/yellowred/penalties_against avg), `set_pieces` (offsides_avg, freekicks_avg), `specials` (specialsRecent `for` cards/offsides/fouls/shots/sot + n), `referee` (`name`, `cards_rate`), `managers` (`manager`, `manager_days`; lineup manager fallback), `availability` (`missing, doubtful, missing_usual_starters, missing_top_scorer, formation, confirmed_xi`), `injuries_listed`, `next_match` (`next_days, next_competition, next_opponent`), `conditions` (`weather_code, wind_kmh, precip_mm, temp_c, travel_km, altitude_m`; event forecast fallback), `venue` (capacity, pitch `105x68`), `squad` (avg age/height/weight), `top_scorer`, `top_assister`, `league` (cards_avg, btts_rate, btts_matches, goals_p1_avg, goals_p2_avg), `facts` (first 2 commentary lines, 110 chars). Add: `signals` (names from the Context set that fire: rest, rotation, key_player, missing_starters, trend, streak, travel, altitude, dominance, press, new_manager, conditions_under_vote). `context.*` can never carry a verdict alone.

## 5. Test hooks (`DATA_LEDGER` registry)

Existing precedent: `contract/data_ledger.json` (246 entries) + `tools/oracle_engine/test_data_ledger.py` scan the scraper source and fail on any unledgered key; consumer vocabulary `family:|screen:|context:|corners:|analyst|settlement|report`. The HFPTS engine needs the same guard against the *sidecar census*, not the scraper:

```python
DATA_LEDGER = {  # name -> {"disposition": "consumed"|"context"|"unused", "where": "<function>", "reason": "<required if unused>"}
}
```

Rules for the test: (1) build the group set from `.tmp/census/census.py` output (or by walking the frozen sidecar): every key under `e.stats`, every key under `e.xg.<side>`, every key under `e.odds`, every event-level key, every `inputs` key; assert `set(groups) <= set(DATA_LEDGER)`; (2) `disposition` in the 3-value set; `unused` needs `reason` of >= 20 chars; `consumed` needs `where` naming a function that exists in the engine module and whose source mentions the group; `context` must appear as a key under the verifier packet (section 4); (3) with `HFPTS_ENRICH=off` every group whose only consumer is an `E#` component must have no effect: run both modes on the frozen sidecar and assert byte-identical slate rows; (4) a census-regeneration test: group names are stable across the frozen file (`stats` 30 keys, `xg` 14 keys, `odds` keys, event keys). Registered names (prefix shown once):

- `stats.`: availability, commentary, conditions, congestion, disciplinary, entityMismatch, entityMismatchSides, form, goals, h2h, league, lineup, overunder, positionHistory, possessionValue, recentCorners, recentCornersAgainst, recentGoals, recentMatchDetails, recentMatchDetails_long, scoringConceding, seasonHalves, specialsRecent, squadAverages, standings, teamInfo, teamProfiles, topAssists, topGoals, venue.
- `xg.`: xgf, xga, n, src, xgaSrc, npxg, npxga, ppda, oppda, deep, deep_allowed, venueXgf, venueXga, venueN.
- `odds.`: allMarkets, ahLadder, ah, 1x2, dc, dnb, btts, ou15, ou25, ou35, tt_home_05, tt_away_05, half, combo.
- event: eventId, home, away, league, leagueId, kickoff_utc, marketCount, stats, xg, odds, availability, weather, referee, liveInjuries, statscoverage, intel; top level: date, scraped_at, events, coverage.
- `inputs.`: contractVersion, date, sidecarPath, nowUtc, bannedEventIds, newsByTeam, webGateBlocked, calibrationFactor, ledgerN, lakeBaselines, sidecarSha256, strongBar, platformByFixture, consensusByEvent.

Suggested dispositions (seed): consumed = recentMatchDetails, recentMatchDetails_long, overunder, scoringConceding, recentGoals, h2h, league, recentCorners, recentCornersAgainst, specialsRecent, form (E3 + H2H names), standings (E1-E3), possessionValue (E4, E6), seasonHalves (E7), congestion (E8), xg.xgf/xga/n/src/npxg/npxga/venue* (E5, E9), entityMismatch/entityMismatchSides/teamProfiles.name (E12), odds.allMarkets, odds.ahLadder (ah sign gate), kickoff_utc/eventId/leagueId, inputs.bannedEventIds, inputs.nowUtc; context = availability, commentary, conditions, disciplinary, lineup, positionHistory, squadAverages, teamInfo, teamProfiles, topAssists, topGoals, venue, xg.ppda/oppda/deep/deep_allowed/xgaSrc, referee, weather, liveInjuries, statscoverage, inputs.newsByTeam, marketCount; unused (with reason) = stats.goals (n often 1, duplicates standings), odds structured keys (1x2..tt_*), odds.half and odds.combo (duplicate allMarkets; SFPT WEH fallback kept), intel, inputs.webGateBlocked / calibrationFactor / ledgerN / sidecarSha256 / strongBar / platformByFixture / consensusByEvent (stamped or no consumer), lakeBaselines (only when absent: resolver rank 2).

## 6. Not traced / uncertain (explicit)

- `tools/fixture_intel/*` (the intel *writer*, agent/merge) and `packages/runtime/src/newsV2.ts`, `top39Pipeline.ts` news handling: only headers read. The intel reader/alignment/rule in Python was read in full for behaviour; intel was never active on the frozen run.
- `report.py`, `render_directive.py`, `render_top39_html.py` display consumers: taken from `contract/data_ledger.json` ("report"), not re-read; they read the raw sidecar and need nothing from the new engine.
- Legacy-only internals skimmed, not line-audited: `candidates.py`, `doctrine.py`, `claims.py`, `gates_protocol.py` (DQS weights: odds 1x2 +15, form last5 +15, goals avg_scored +15, avg_conceded +15, overunder +10, real xG +10, h2h +10, availability +5, rest_days +5, squad +5, corners +4, disciplinary +3, >= 50 markets +5, season sample factor min(1, n/6)), `rank_market.py`, `shadow_fields.py` (finishing and referee shadows: report-only), `oracle_indep_run.granular_modifiers` (capped +-1.5 score modifiers; legacy score only). None of these chose a directive pick.
- `method_state` effects (Benter, shrink weights `w_cap_default 0.15`, recalibration identity) not applied here: file absent.
- Group "unknown unknowns": stats sub-keys the census marks with low counts (`missing_top_scorer` n=1, `goalscorer` coverage flags) were recorded as context, not studied.



## 2026-11-02 live probe (5 fixtures)

Method: plain `urllib` GET on the no-auth host `https://stats.fn.sportradar.com/sportybet/en/Etc:UTC/gismo/{query}` (UA header only, 1.05 s between calls), archive `sportybet_2026-11-01_20261101T070538Z_d9a60d676f30.json.gz`. Raw responses in `.tmp/probe/raw_*.json`. **Every call returned HTTP 200 and none demanded a token**; a non-existent query is HTTP 200 with `event:"exception"` (not a 404), so "absent" below means `event=exception`. All 5 matches were already played (kickoff 2026-11-01), so post-match docs exist for them.

Fixtures used (sportradar match id / season id / home uid, away uid):

| Slot | Match | League | mid | season | uids |
|---|---|---|---|---|---|
| top | Liverpool - Arsenal (0-1) | Premier League | 72221364 | 140756 | 44 / 42 |
| lower | CF Lorca Deportiva - UD Poblense | Segunda Federacion | 72507540 | 143470 | 5068 / 308746 |
| women | Angel City - Boston Legacy | NWSL | 67912398 | 138744 | 874721 / 1319036 |
| African | Gor Mahia - Kenya Commercial Bank | Kenya Premier League | 76161788 | 145844 | 134306 / 138478 |
| youth | Elche U19 - UCAM Murcia U19 | U19 Division de Honor Juvenil | 72885864 | 144162 | 390324 / 623948 |

### A. Shots on target

| Item | Status | Endpoint | Rows / coverage (top / lower / women / African / youth) | Acquired-unused? |
|---|---|---|---|---|
| Season-average SoT (`shots_on_goal`, `shots_off_goal`, `shots_blocked`) | available | `stats_season_uniqueteamstats/{season}` | 20 / 90 / 16 / 18 / 100 teams, all with `shots_on_goal` `{average,total,matches}` | consumed (`possessionValue.*_shots_on_target_avg`, engine ~line 1916-1934) |
| Per-match SoT, shots off/blocked, attempts, saves, fouls, cards, attack/dangerous-attack % | available | `match_details/{matchId}` (`values["125"]` = Shots on target, `126` off, `171` blocked, `goalattempts`) | 23-24 value keys per match for top / women / African / youth; lower fixture itself empty (`[]`, no scout coverage) but a prior lower match id returned 23 keys | **acquired-UNUSED**: `scrape_fixtures.py` `_parse_match_details_counts` already stores `sot` + `shots` into `stats.specialsRecent`, but `hfpts_selection_engine.py` only reads `specialsRecent.*.corners`; no `sot` consumer |
| Per-shot events (shotontarget / shotofftarget / shotblocked / goalkeeper_saved with minute + team) | available | `stats_match_timeline/{matchId}` | 146-185 events per match (top: 7 SoT, 10 off, 11 blocked, 6 saves) | not acquired |

### B. 20+ previous matches (last-N)

| Item | Status | Endpoint | Rows returned (home team / away team) | Acquired-unused? |
|---|---|---|---|---|
| Last-30 match list | available | `stats_team_lastxextended/{uid}/30` (default `/{uid}` with no suffix also returns 30; `_id` keying works only for the top fixture and returns 0 rows elsewhere, so use uid) | top 30/30, lower 30/30, women 30/30, African 30/30, youth 30/30 | rows are acquired; engine reads only 5 (`recentMatchDetails`) + `_long` (corners). Per-row fields: result, periods (`p1` HT present 30/30 for top/lower/women, 0/30 for African/youth), `corners` (27-30 of 30), `firstgoal` (24-29 of 30), `lastgoal`, `comment` (scorer + minute string; populated for top and women 28/30, African 1/30, lower 0, youth 0) |
| Last-30 with per-match SoT | available (one extra call per prior match) | `match_details/{priorMatchId}` from the lastx ids | probe confirmed 23 value keys for a prior African, lower and youth match | not acquired for more than ~5 matches (cap `ORACLE_SPECIALS_FETCH_BUDGET` default 300 uncached calls per run) |

### C. First goal / goal minute / who scores first

| Item | Status | Endpoint | Rows | Acquired-unused? |
|---|---|---|---|---|
| Team scored-first flag per past match | available | `firstgoal` ("home"/"away") on every `stats_team_lastxextended` row | 24-29 of 30 rows per team populated | **acquired-UNUSED** (in the raw doc; `_parse_recent_match_details` drops it) |
| Goal minute + scorer (past matches) | partial | `comment` string on lastx rows (e.g. `0:1 (16.) K.Havertz`) | top 28/30, women 28/30, African 1/30, lower and youth 0/30 | acquired-unused (dropped) |
| Exact goal minute, any covered match | available | `stats_match_timeline/{matchId}` events `type=goal`, `time` = minute, `team` = home/away, plus cards/subs/penalty_rewarded | goals matched final score: top 1, women 5, African 3, youth 3; lower fixture 0 events (no coverage) | not acquired |
| 15-min goal-minute bands (scored/conceded per team, home/away split) | available for top + women only | `stats_season_teamscoringconceding/{season}/{uid}/10` -> `scoring.goalsbyminutes`, `conceding.goalsbyminutes` (the `/30` suffix is `exception`; use `/10`) | present top, women; **absent lower, African, youth** (league lacks HT scores) | acquired as `stats.scoringConceding.minutes`; **no consumer in `hfpts_selection_engine.py`** |
| `stats_match_goalminutes`, `stats_team_goalminutes`, `stats_season_goalminutes` | absent (`exception`, all 5 fixtures) | n/a | n/a | n/a |
| `stats_season_firstgoal`, `stats_season_teamscoringfirst` | absent (`exception`) | n/a | n/a | n/a |

### D. Score-state (winning vs trailing) splits

| Item | Status | Endpoint | Notes |
|---|---|---|---|
| Pre-computed score-state splits | absent | no gismo query found | derive instead |
| Derivable from timeline | available | `stats_match_timeline/{matchId}`: goal minutes + team give the running score; SoT/corner/card events carry minute + team, so shots/corners/cards while leading, level or trailing are computable per past match | one timeline call per past match (146-185 events each, ~1 s per call); coverage as in C (the Segunda Federacion match itself had none) |
| `stats_match_situation/{matchId}` (per-minute attack / dangerous / safe counters per side, ~95-100 rows) | available for top / women / African / youth, absent for the lower fixture | per-minute pressure series; combine with goal minutes for pressure-while-trailing | not acquired |

### E. xT, OBV, PPDA

| Item | Status | Endpoint | Notes |
|---|---|---|---|
| xT (expected threat) | absent in gismo | `stats_team_xt` `exception` | no token path either (the token host serves the same query namespace) |
| OBV | absent in gismo | none found | proprietary StatsBomb metric, not on Sportradar |
| PPDA | absent in gismo | `stats_match_ppda` `exception`; `match_details` has no PPDA key | PPDA already comes from Understat (`xg.ppda`, `xg.oppda`, top-5 leagues only; see SKILL.md 2026-10-16 note) |
| Google AI Mode fallback (feasibility, one query, nothing built) | reachable | Playwright headless=False, `https://www.google.com/search?udm=50&q=...` loaded the AI Mode page (3.9 KB body) | first screen is the cookie/consent wall ("Reject all" must be clicked); answer text not extracted (out of scope) |

### F. Verdict / what to wire

1. **Wire first (data already in the sidecar, zero new requests)**: `specialsRecent.*.sot` and `shots` (per-match, last ~5 matches) into an SoT-based goals/over-under source; `firstgoal` from the 30 lastx rows already fetched (team scored-first / conceded-first rate).
2. **Wire second (cheap, bounded)**: consume `stats.scoringConceding.minutes` (already acquired, 15-minute bands) where present, with explicit "not recorded" for leagues without HT data (lower, African, youth in this probe).
3. **Optional, 1 call per past match**: `stats_match_timeline/{id}` for the last 10 matches to build score-state splits and exact goal-minute / first-goal-minute histories; coverage gaps (lower-league fixture returned zero events) mean it must degrade silently.
4. **Do not pursue**: xT, OBV (not in gismo), PPDA from gismo (use Understat), `stats_*_goalminutes` and `stats_season_firstgoal` (exception).
