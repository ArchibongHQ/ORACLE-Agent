# HFPTS pattern signals v2 (2026-11-04)

Branch `feature/hfpts-pattern-signals` (off `feature/hfpts-sharp-4-verifier`). Code: `tools/hfpts_pattern_signals.py` (signals),
four one-line flag-gated hooks in `tools/hfpts_selection_engine.py` (`pat_F`, `pat_score`, `cal_p`, `sfpt.ps`),
`tools/hfpts_pattern_backtest.py` (backtest), `tools/test_hfpts_pattern_signals.py` (tests).

**Owner decision (binding):** do not tighten the EV floor; improve the pattern / highest-frequency / trend signals so they use the
stats acquired daily, not only the last 5-10 games. Starting evidence (`docs/method/HFPTS_SHARP_BASELINE_2026-11-04.md`, worktree
`wt-sharp0`): 292 graded legs on 11-01..11-03 hit 69.2%, exactly the market's 69.2%; the engine said 72.5% (3 points
over-confident); Brier skill vs the market -0.0095; higher-EV buckets did not hit more. Target = better calibrated, more
predictive signals, not more legs.

## 1. What is acquired per fixture, and what the engine reads (verified against the code, not the ledger)

Census of the live snapshot (`sportybet_today.json`, 139 events, 2026-11-04 06:35) and the 11-02 archive (195 events).
Consumed = moves a probability or the ranking; partial = some fields / some markets / capped enrichment only;
context = verifier packet text only; unused = read by nothing.

| data (per fixture) | coverage (11-04 / 139) | engine today | notes |
|---|---|---|---|
| `recentMatchDetails` last 5 rows per side: FT + HT score, date, `fg` first-goal flag, `venue` | 130 (5 rows on 256/278 sides) | **consumed** | every goal predicate as a raw frequency (`row_sources`), w 1.0, n = 5. `venue` of a row is NOT used for the frequencies (only the shadow screens / packet). `fg` feeds First Goal / 1UP. |
| `recentMatchDetails_long` rows 6-30: corners for/against, date, `fg` | 122-124 (>= 20 rows on 144/278 sides) | **partial** | corners only: base corner frequencies use 14 rows (`long_max`), E:L25 up to 25 when BOTH sides have >= 20. **The goals of matches 6-30 are fetched every day (lastx doc `result`/`periods`) and dropped by `scrape_fixtures._parse_recent_match_details_long`** - the deepest goal history we acquire never reaches the engine. |
| `standings` W/D/L, GF/GA, points, pos, played, + `venue` sub-block, `tableSize` | 117-119 | **partial** | E1 season-table / E2 season-venue / E3 table-form Poisson models (enrichment sources, capped at ENRICH_W_CAP = 1.0 in total), E8 motivation, thin-fixture filter, slate PPG for E-signals (d). W/D/L themselves only via points; `pos` only E8 (>= 20 played). |
| `overunder` season O0.5-5.5 rates, total + venue (+ `p1`/`p2` sub-blocks), `ht_`/`sh_` rates | 122 / venue 111-116 / halves 77-79 | **consumed** (goal lines) / **unused** (`total.p1/p2`, `venue.p1/p2`) | `ou_extra`, `half_extra` as frequencies with n = played. |
| `scoringConceding` total / home / away: BTTS, clean-sheet, failed-to-score rates, scored/conceded avgs, 1H/2H avgs, scoring-1H rate | 124 | **consumed** (BTTS, team scores, halves, venue-split model) | `minutes` (15-minute goal bands, 49 events): **unused**. |
| `seasonHalves` goals p1/p2 | 76-78 | consumed | E7 first-half share. |
| `league` goals/over/BTTS rates, p1/p2, corners, shots/SoT, conversion, cards/fouls/offsides | 129 | **partial** | over / BTTS / p1-p2 / corners as w 0.5-0.6 sources and E19 mu; shots for E-signals (c). Cards / fouls / offsides / red / yellow averages: unused (no count markets). **The league rate is used as one more vote, never as the prior a small sample should shrink toward.** |
| `possessionValue` season averages: corners, SoT/off/blocked shots, goals scored/conceded, clean sheets, conversion, possession, cards | 120-122 (possession 39-40) | partial | corners (E6), shots + goals conceded (E4 / E-signals c). goals_scored_avg, clean_sheets, team conversion, possession, freekicks, offsides, cards: unused. |
| `recentCorners` / `recentCornersAgainst` (L5 avgs) | 126-128 | consumed | `corner_mu`. |
| `specialsRecent` last-5 for/against: corners, SoT, shots, cards, fouls, offsides | 113-118 | partial | corners only (`corner_mu`). Per-match SoT / shots: unused (2026-11-02 probe item A). |
| `recentGoals` L5 scored/conceded avg | 130 | consumed | form-goals model (same 5 games as the rows). |
| `h2h` up to 10 meetings + W/D/L summary | 95 (10 meetings on 34) | consumed | 8 meetings, 6-year window, w 0.6 (E-signals split 5 + 3). Summary counts unused. |
| `form` last5 string, W/D/L, streak | 130 | partial | E3 table-form only (results markets, capped); streak = packet text. |
| `positionHistory` current / best / worst / trend / trend_last5 | 114-116 | context | packet only. |
| `xg` xgf/xga, n, src, npxG, venue xG, PPDA, deep | 132 (real understat/fotmob pair on ~10) | consumed / context | E9 provenance; PPDA / deep = packet only. |
| `congestion` rest days, rotation risk, next fixture | 122-130 | partial | E8 rest factor (lambda x0.97-1.03); rotation / next = packet. |
| `availability` missing, doubtful, key player, formation | 25-54 | context | data-quality note + packet. |
| `conditions` (wind, temp, precip, altitude, travel, referee name), `weather`, `referee` (cardsRate on 1), `liveInjuries` (1) | 106 / ~0 / 1 / 1 | context | packet only; the event-level blocks are almost always empty. |
| `disciplinary`, `squadAverages`, `teamInfo`, `teamProfiles`, `topGoals/Assists`, `venue`, `lineup`, `commentary` | 50-124 | context | packet only. |
| `goals` (n often 1) | 115 | unused | double-counts standings (ledger decision kept). |
| odds movement (`oracle_engine/odds_open_<date>.json`, `.tmp/closing_odds`) | to 10-31 / settlement | unused by the engine | only settlement / CLV read them. |
| league baselines (`inputs.lakeBaselines`) | absent | E19 rank 2 when present | |

Ledger check: `DATA_LEDGER` marks `recentMatchDetails_long` "consumed", true for corners only; it also marks `stats.form` and
`stats.standings` "consumed" although they reach the probability only through capped enrichment models (partial). The ledger
does not list `scoringConceding.minutes`, `overunder.*.p1/p2`, `specialsRecent.*.sot/shots` or the long rows' dropped goals.

**Reading of the inventory.** The full history the feed carries for GOAL markets is the season aggregates (standings,
overunder, scoringConceding, possessionValue) - per-match goal rows exist only for the last 5 games. The pattern ranking
(`pat_F`) nevertheless averages RAW frequencies with n capped at 10, so a season rate over 14 games weighs as much as 10
games, and on the many lines with no season rate (Double Chance, Goal Bounds, combos, halves specials, Win Either Half) the
whole "pattern" is the two teams' last 5 games. The league base rate is a vote, not a prior.

## 2. Research (2026-11-04, web; >= 2 independent sources per claim)

| claim used in the design | sources | used / rejected |
|---|---|---|
| Small-sample rates should be shrunk toward a population prior (beta-binomial / James-Stein); shrinkage is strong at small n and weak at large n; prior strength is a tunable pseudo-count to validate out of sample. | Efron-Morris via the Bundesliga penalty-conversion paper ([Springer, AStA 2021](https://link.springer.com/10.1007/s10182-021-00420-w)); [r-statistics.co Empirical Bayes](https://r-statistics.co/Empirical-Bayes-in-R.html); [m-clark Empirical Bayes](https://m-clark.github.io/posts/2019-06-21-empirical-bayes) | **used** (HFPTS_PS_EB, prior strength m = 8, also scored at 4 / 16) |
| Time decay: Dixon-Coles' xi = 0.0065 per half-week (half-life ~1 year); a 2026 Serie A study finds 0.002 / day (half-life ~347 days); typical 0.001-0.005 / day. | Dixon & Coles 1997 as cited in [arXiv 2608.11505](https://arxiv.org/pdf/2608.11505); [penaltyblog docs](https://penaltyblog.readthedocs.io/en/latest/models/overview.html); [sports-models-kb Dixon-Coles](https://sports-models-kb.pages.dev/dixon-coles-correction) | **rejected as a weight** (not as a principle): with a ~1-year half-life the decay inside one season is <= ~30% and the feed has no per-match goal rows beyond 5, so equal-weight pooling of the season window is the decay-consistent estimator. Recent games get NO extra weight. |
| Dixon-Coles low-score correction (rho) fixes the 0-0 / 1-0 / 0-1 / 1-1 cells of independent Poisson. | [sports-models-kb](https://sports-models-kb.pages.dev/dixon-coles-correction); [penaltyblog](https://penaltyblog.readthedocs.io/en/latest/models/overview.html) | **rejected for this pass**: it changes PRICING (every Poisson source), needs its own refit and validation, and arXiv 2608.11505 finds a tuned Dixon-Coles model gets weight 0.000 against the closing price - the market already has it. |
| A structural model adds nothing to a sharp closing price (log-pool weight 0.000, 19 Serie A seasons); the market is the better forecaster, so models should be anchored on it. | [arXiv 2608.11505](https://arxiv.org/pdf/2608.11505); our own baseline (Brier skill -0.0095, `wt-sharp0`) | **used**: the prior is the de-vigged market (mixed 50/50 with the league rate); calibration is a map ON TOP of logit(p_mkt). |
| Select / tune forecasting models on calibration, not accuracy. | Walsh & Joshi 2024, *Machine Learning with Applications* 16 ([DOAJ](https://doaj.org/article/2e36e6f3ec6a46b7b54308dee2d11c23), [arXiv 2303.06021](https://katalog.lib.cas.cz/KNAV/EdsRecord/edsarx,edsarx.2303.06021)) | **used**: every result below is scored by calibration (Brier, deciles), not hit rate alone. |
| Recent form / streaks regress to the mean; bettors (and prices) tend to over-react to recent results. | [Harvard Sports Analysis 2015](https://harvardsportsanalysis.org/2015/08/team-form-recency-bias-and-regression-to-the-mean/); Wheatcroft 2020 "Profiting from overreaction in soccer betting odds" ([x-mol](https://www.x-mol.com/paper/1212922193619263499)); NFL over-reaction studies in the same search | **used as a hypothesis to test**: HFPTS_PS_TREND is scored with BOTH signs (+0.10 follow the streak / -0.10 fade it). |
| Isotonic regression for calibration | (not adopted) | **rejected**: a non-parametric map needs far more than ~3k correlated legs; a 2-parameter logistic map on the market offset is fitted instead. |

## 3. Design (every flag default OFF; ranking / Core probability only)

Windows built from the sources each priced leg already carries (no new fetch, no pricing change):
`recent` (last-5 rows, L5 corners), `season` (season rates; else derived season averages; else the season-level Poisson models,
averaged, never pooled), `venue` (venue rates; else venue models), `long` (14 / 25 corner history rows), `h2h` (half weight),
`league` (the prior, not evidence). Each window's estimate is the beta-binomial posterior
`(hits + m * prior) / (games + m)` with `prior = 0.5 * p_mkt + 0.5 * league rate` (market alone when the line has no league rate).

| flag | what it changes | parameter env |
|---|---|---|
| `HFPTS_PS_EB` | `pat_F` = posterior of the DEEPEST window (season > long > recent) plus H2H at half weight | `HFPTS_PS_M` (default 8) |
| `HFPTS_PS_STABLE` | `pat_F` = mean of that posterior and the WEAKEST window (one window only: -0.05) | |
| `HFPTS_PS_TREND` | `pat_score += w * clip(recent posterior - full-history posterior, +-0.25)` | `HFPTS_PS_TREND_W` (default +0.10) |
| `HFPTS_PS_CAL` | `cal_p` (Core ranking, Core stop rule, slip P(all win)) = `sigma(a + logit(p_mkt) + b * (logit(p_comb) - logit(p_mkt)))` instead of `p_mkt + 0.25 (p_comb - p_mkt)` | `HFPTS_PS_CAL_AB="a,b"` (module default 0,1 = identity) |

Untouched by design: odds band, line / script caps, allow-list, the pattern qualifier `pat_ok` (so no flag adds or removes
supply), every EV floor (pattern -6%, Core -3.5%, hard remove -8%), pricing, `p_comb` and the EV printed on a leg. With any
flag on, each leg carries an `sfpt.ps` block (windows, f_eb, stability, trend, prior, flags) for the verifier and settlement.

## 4. Results

(filled in from `tools/hfpts_pattern_backtest.py`, see below)
