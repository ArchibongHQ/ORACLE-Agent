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

**Loud warning: 12 slates, 626 fixtures on the shipped boards, 1,597 fixtures overall. Legs inside a fixture move together and
days differ a lot; every interval below is a bootstrap 90% interval and most of them straddle zero. Read directions, not verdicts.**

### 4a. Method

`python -m tools.hfpts_pattern_backtest --from 2026-10-23 --to 2026-11-03 --out .tmp/ps_bt` (run 1: all `HFPTS_PS_*` configs;
run 2 `--configs "base,EB+STABLE,RANK_SHRUNK(step3b)"`, base reproduced to the last digit). Each archived morning snapshot
(`ORACLE Agent/.tmp/fixtures/archive/sportybet_<date>.json.gz`) is re-priced by the CURRENT engine (production defaults,
analyst off, clock = scrape time, so only pre-match data), every gated leg is graded from `results_<date>.json` (FT / HT
score, corners) with its own settle rule (pushes, goal-order markets and missing scores ungraded, never guessed), and the
slips are rebuilt per configuration. Analyst-off verifier replay: deterministic non-KEEP verdicts excluded, MODIFY swaps not
re-inserted (approximation). Calibration maps are fitted leave-one-day-out. 15,044 gated legs, **8,414 graded (1,597
fixtures)**, 2,592 of them pattern-qualified (1,006 fixtures). Results coverage is thin on 10-24 (218 of 1,989 graded),
10-31 (1,622 / 3,066) and 11-01 (887 / 2,507).

### 4b. Shipped legs (every slip + Core, each physical leg once)

excess = realised hit rate minus the market's de-vigged probability on the same legs (the only number that shows the slips
pick legs that beat their price). delta CI = day-bootstrap interval of (config excess - base excess).

| config | legs | graded | fixtures | hit % | market % | reported p % | excess pts | 90% CI | delta vs base 90% CI | Brier skill | ROI % |
|---|---|---|---|---|---|---|---|---|---|---|---|
| base (today) | 1292 | 918 | 626 | 69.0 | 68.0 | 68.8 | +1.0 | [-1.6, +3.8] | - | +0.0002 | -5.4 |
| EB (m 8) | 1305 | 919 | 623 | 68.1 | 68.1 | 69.0 | -0.0 | [-2.8, +2.9] | [-1.8, -0.1] | -0.0008 | -6.8 |
| EB m 4 | 1307 | 917 | 624 | 68.3 | 68.1 | 68.9 | +0.2 | [-2.6, +2.9] | [-1.4, -0.2] | -0.0005 | -6.5 |
| EB m 16 | 1308 | 927 | 624 | 68.7 | 68.3 | 69.1 | +0.4 | [-2.3, +3.1] | [-1.4, +0.2] | -0.0004 | -6.2 |
| STABLE | 1301 | 927 | 622 | 69.0 | 68.3 | 69.2 | +0.7 | [-2.0, +3.5] | [-1.2, +0.7] | -0.0002 | -5.8 |
| TREND +0.10 | 1293 | 918 | 626 | 68.4 | 68.0 | 68.8 | +0.4 | [-2.4, +3.3] | [-0.8, -0.3] | -0.0003 | -6.1 |
| TREND -0.10 | 1302 | 924 | 628 | 68.7 | 67.9 | 68.8 | +0.8 | [-2.0, +3.7] | [-0.5, +0.1] | +0.0001 | -5.6 |
| CAL (LODO map) | 1292 | 918 | 626 | 69.0 | 68.0 | 68.0 | +1.0 | [-1.6, +3.8] | [0, 0] | -0.0015 | -5.4 |
| EB+STABLE | 1301 | 927 | 622 | 69.0 | 68.3 | 69.2 | +0.7 | [-2.0, +3.5] | [-1.2, +0.7] | -0.0002 | -5.8 |
| EB+STABLE+CAL | 1301 | 927 | 622 | 69.0 | 68.3 | 68.3 | +0.7 | [-2.0, +3.5] | [-1.2, +0.7] | -0.0015 | -5.8 |
| RANK_SHRUNK (sharp step 3b, comparator) | 1228 | 881 | 604 | 70.0 | 68.6 | 69.5 | +1.4 | [-1.3, +4.2] | [-0.4, +1.3] | +0.0004 | -4.8 |

Per slip (graded / hit % / excess) the flags move single slips by up to +-6 points in both directions (e.g. STABLE: RESULTS
+1.7 -> +5.0, MORNING_KO -0.4 -> -5.8; EB: HALVES +5.6 -> +2.0) - the pattern of noise, not of a signal. Full table:
`.tmp/ps_bt_run1/report.md` and `.tmp/ps_bt2/report.md` in this worktree.

### 4c. Every graded gated leg (n = 8,414; 1,597 fixtures)

| probability | Brier | skill vs market |
|---|---|---|
| market `p_mkt` | 0.22852 | 0 |
| engine `p_comb` | 0.22974 | -0.0053 |
| `cal_v1` = p_mkt + 0.25 (p_comb - p_mkt) (in force) | 0.22863 | -0.0005 |
| HFPTS_PS_CAL global map, leave-one-day-out | 0.22874-0.22880 | -0.0010 / -0.0012 |
| per-family map, leave-one-day-out | 0.22881 | -0.0013 (beats the market on 5 of 12 days) |
| per-family market-bias intercept only | 0.22875 | -0.0010 |

On pattern-qualified legs (2,592): market 0.21305, p_comb -0.0015, cal_v1 **+0.0006**, global map -0.0008, family map -0.0036.

Calibration by decile, p_comb -> realised: 43->37, 48->40, 52->51, 56->52, 60->56, 63->61, 67->67, 70->68, 73->73, 76->74
(n ~841 each); the market: 40->35, 45->42, 49->50, 53->52, 57->56, 60->61, 64->67, 67->69, 71->73, 74->74. The engine is
over-confident by ~3 points across the board (mean 61.0% vs 57.9% realised); the market is within ~2 points everywhere
except its lowest decile.

**Fitted map on all 8,414 legs: b = -0.08 (ridge toward the market), a = +0.007; per family b runs -0.12 .. +0.17 (FH/SH
Goals +0.17, the rest within +-0.12).** b is the weight the data put on the engine's deviation from the price: zero means the
deviation carries no information. This is the central finding: the stats-built probability, whatever window it reads, adds
nothing measurable to the SportyBet de-vigged price - matching arXiv 2608.11505 (structural model weight 0.000 against the
close).

### 4d. Do the signals carry information beyond the price?

Correlation of each signal with (hit - p_mkt), all graded gated legs / pattern-qualified legs: raw frequency (today's `pat_F`)
+0.016 / -0.020; EB full-history +0.031 / -0.034; stability +0.028 / -0.013; trend -0.008 / +0.024; today's pattern score
+0.025 / -0.016. |r| < 0.035 everywhere at n = 8,414 / 2,592: no usable information. By family the EB / stability signal is
weakly positive on Double Chance (+0.13, n 664), Win Either Half (+0.09, n 602), Halves Specials (+0.07, n 497), DNB (+0.18,
n 74) and negative on Corners Total (-0.08, n 433) - single-family, single-fortnight correlations of this size are expected
by chance among 13 families; not acted on.

Same signals on the 292 graded LIVE legs of 11-01..11-03 (`wt-sharp0` rows joined to the shipped legs' own `sfpt.srcs`; Brier
reproduces the baseline exactly: p_comb 0.2139, market 0.2119): corr with (hit - p_mkt) raw -0.052, EB -0.021, stability
-0.022, trend -0.086. Nothing positive.

### 4e. Shadow run, frozen 10-28 slate (analyst off), legs per slip (same legs as base)

| slip | max | base | EB | STABLE | TREND+ | CAL | EB+STABLE |
|---|---|---|---|---|---|---|---|
| ELITE_BANKERS | 15 | 5 | 5 (5) | 5 (5) | 5 (5) | 5 (5) | 5 (5) |
| TOP39 | 40 | 40 | 40 (32) | 40 (33) | 40 (39) | 40 (40) | 40 (33) |
| BTTS_GG | 40 | 8 | 8 (8) | 8 (8) | 8 (8) | 8 (8) | 8 (8) |
| GOALS_ONLY | 50 | 8 | 8 (8) | 8 (8) | 8 (8) | 8 (8) | 8 (8) |
| CORNERS_OVER | 40 | 21 | 21 (20) | 21 (20) | 21 (20) | 21 (21) | 21 (20) |
| HALVES | 40 | 30 | 30 (27) | 30 (28) | 30 (30) | 30 (30) | 30 (28) |
| RESULTS | 40 | 18 | 18 (14) | 18 (13) | 18 (16) | 18 (18) | 18 (13) |
| RANDOM_25 | 25 | 25 | 25 (15) | 25 (19) | 25 (20) | 25 (25) | 25 (19) |
| MORNING_KO | 40 | 20 | 20 (15) | 19 (15) | 20 (20) | 20 (20) | 19 (15) |
| EVENING_KO | 40 | 20 | 20 (16) | 20 (15) | 20 (19) | 20 (20) | 20 (15) |
| Cores (TOP39 / RESULTS / RANDOM_25) | 15 | 9 / 6 / 7 | 8 / 7 / 8 | 8 / 7 / 7 | 9 / 6 / 7 | 9 / 6 / 7 | 8 / 7 / 7 |

Every slip fills exactly as before (qualification is untouched), except MORNING_KO 20 -> 19 under STABLE (the 25% line cap
trims one leg). EB / STABLE change 7-10 of the 40 Top best legs and up to 10 of the 25 Random legs. CAL with the fitted map
(a 0.007, b -0.081) changes nothing on this slate. Other Core codes: unchanged counts.

## 5. Verdict per signal (honest read)

| flag | helps? | recommendation |
|---|---|---|
| HFPTS_PS_EB | No. Shipped-leg excess +1.0 -> -0.0 (delta CI [-1.8, -0.1], the only interval that clears zero, in the WRONG direction); no information in the signal (r +0.03 / -0.03). | keep OFF |
| HFPTS_PS_STABLE | No. +1.0 -> +0.7 (delta CI [-1.2, +0.7]); r <= 0.03. | keep OFF |
| HFPTS_PS_TREND | No, either sign. +0.10: delta [-0.8, -0.3] (worse); -0.10 (fade the streak): delta [-0.5, +0.1]. Live 292 legs lean "fade" (r -0.09), the 8,414 legs do not. | keep OFF |
| HFPTS_PS_CAL | No over what is in force. The fitted map collapses onto the market (b ~ 0); cal_v1 (the existing 0.25 shrink) is already within 0.0005 Brier of the market and slightly ahead of it on pattern-qualified legs. | keep OFF; cal_v1 stays |
| comparator: HFPTS_RANK_SHRUNK (sharp step 3b) | +1.0 -> +1.4 (delta CI [-0.4, +1.3]) with 64 fewer legs: noise-sized. | owner's call; not evidence of an edge |

Plain English: using the whole acquired season does not make the pattern ranking pick legs that beat their price any more
than the last 5 games do, because NEITHER beats the price: on 8,414 graded legs the engine's view of a leg, built from every
stats window the feed carries, adds no information to the bookmaker's de-vigged probability. The slips hit ~1 point above
that probability (not significant), which at SportyBet's margin is a -5% flat-stake ROI. The 3-point over-confidence is real
and is already handled where it matters (cal_v1 for ranking / Core / P(all win)); the printed `p_comb` and EV still carry it.

## 6. What could still move the needle (not done here, each needs its own backtest)

1. **Acquired-but-dropped goal history:** `scrape_fixtures._parse_recent_match_details_long` keeps only corners for matches
   6-30, though the same lastx doc carries the score and half-time score. Adding `gf/ga/htGf/htGa/venue` to those rows
   (additive keys) would give 30-game per-match goal frequencies; the EB windows here would read them with no further
   change to the ranking code. It cannot be backtested until ~2 weeks of snapshots carry it.
2. **Printed probability / EV:** report `cal_v1` (or the market) next to `p_comb`; the EV shown on a leg is inflated by the
   3-point over-confidence. This changes no selection but would change the EV numbers the owner reads (and any EV floor
   reading them - owner decision, deliberately not touched here).
3. **Closing-line value, not hits,** is the faster test of any future signal (the baseline has 370 CLV legs; hits need
   thousands).
4. Rejected for now: Dixon-Coles rho (pricing change; market already prices it), isotonic calibration (too few independent
   legs), PPDA / xT (not in the feed beyond Understat leagues).

## 7. Reproduce

```
python -m tools.hfpts_pattern_backtest --from 2026-10-23 --to 2026-11-03 --out .tmp/ps_bt          # ~25 min, writes pool_<date>.json caches
python -m tools.hfpts_pattern_backtest --from 2026-10-23 --to 2026-11-03 --out .tmp/ps_bt --reuse  # re-score configs only
python -m pytest tools/test_hfpts_directive.py tools/test_hfpts_selection_engine.py tools/test_hfpts_pattern_signals.py -q
```
Flags-off identity: the frozen 10-28 run (analyst off, production defaults) gives the same sha256 of `slips`, `slips_meta`,
`records` and the slate's `top39` before and after the hooks (checked 2026-11-04); `test_frozen_flags_off_byte_identical`
pins unset == `off` == the engine with the module stubbed out.
