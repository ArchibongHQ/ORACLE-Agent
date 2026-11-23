# stats-v1 calibration: findings, November 2026

**Short answer: no calibration of `p_stats` beats the de-vigged price.** Over 1-21 Nov, every map was fitted only on
earlier days. The best calibrated chance is a log-odds blend that puts almost all of its weight on the price. It
ties the price on log-loss and never beats it. No version earns a better flat return. The only production change
is a safety switch: the nightly map no longer turns itself on. It is applied only when
`ORACLE_STATS_CALIBRATION=on` (default off, so today's behaviour is unchanged).

Reproduce:

```bash
python -m tools.stats_v1_calibration_wf --replay-dir .tmp/replay_stats_v1 --results-dir .tmp/results --out <scratch>
```

**Inputs.** The `tools/replay_stats_v1` output (`<date>/method_<date>.json`), plus `results_<date>.json` and the
next day's results file.

**Population.** Every leg of every `STATS_<STORY>` slip, deduped by event and selection. This is each fixture's
chosen leg for a story, and it is the same population the nightly producer (`tools/stats_story_gate`) fits on.
Legs are graded with `tools.replay_stats_v1.grade_leg`.

**Counts.** 18 of the 21 days had results. That gives 1,854 settled legs, of which 1,853 were decided (won or
lost outright).

**Legs without a de-vigged price.** 295 decided legs have no de-vigged price (`p_fair` = None): 96 GOALS and 199
TEAM_GOALS. They count in the reliability tables. They are left out of every log-loss comparison against the
book and out of the walk-forward, because the market arm and the blends need `p_fair`.

## 1. Why the 22 Nov run had 0 calibrated legs

The pipeline worked as designed, but it had no data yet.

- **Producer.** `tools/stats_story_gate.py` runs nightly from the worker (`statsStoryGate.ts`). It writes
  `.tmp/stats_calibration.json`, with a per-story isotonic map for two-way legs and a temperature for 1X2 legs.
- **Loader.** `stats_story_gate.load_calibration` loads the file. `hfpts_stats_story.calibrate` applies a map
  only when the component has **n >= 300** (`CAL_MIN_N`).
- **Why n was 0.** The producer reads only **live** `oracle_engine/method_<date>.json` files. 22 Nov is the
  first live day with `STATS_*` slips (19-21 Nov have none). So the 22 Nov file has n = 0 and an identity map for
  every story. The map loaded, but nothing qualified.
- **The risk this created.** About 2-3 weeks of live running would take the largest stories past 300 decided
  legs. The isotonic map would then have switched on by itself. Section 3 shows that map does worse than the
  price. It is now gated behind `ORACLE_STATS_CALIBRATION` (see section 4).

## 2. The reliability gap (raw `p_stats`, decided legs, 1-21 Nov replay)

| claimed bin | n | mean claimed | hit rate | gap | mean book p_fair (priced legs) |
|---|---|---|---|---|---|
| 50-60% | 66 | 55.6% | 51.5% | -4.1 pts | 52.2% |
| 60-70% | 139 | 65.9% | 59.0% | -6.9 pts | 57.3% |
| 70-80% | 728 | 75.3% | 68.4% | -6.9 pts | 66.7% |
| 80-90% | 733 | 84.3% | 69.8% | -14.4 pts | 67.8% |
| 90-100% | 140 | 92.7% | 64.3% | -28.4 pts | 66.2% |

The bins below 50% hold 47 legs, mostly CORRECT_SCORE. The full table is in the script output.

Above a 70% claim, the hit rate stays at **64-70% whatever the claim**. It follows the book's 66-68%, not the
model's 75-93%. A higher claim does not lead to more wins.

Log-loss and Brier are on the priced legs only; the other columns use all decided legs.

| story | n | no price | claimed | hit | gap | ECE | log-loss | log-loss book | flat ret/leg |
|---|---|---|---|---|---|---|---|---|---|
| GOALS | 276 | 96 | 76.8% | 67.4% | -9.4 | 0.097 | 0.624 | 0.587 | -6.1% |
| BTTS | 284 | 0 | 73.1% | 66.5% | -6.5 | 0.066 | 0.637 | 0.630 | -4.3% |
| TEAM_GOALS | 554 | 199 | 82.4% | 67.7% | -14.7 | 0.156 | 0.750 | 0.636 | -3.7% |
| RESULT_HANDICAP | 446 | 0 | 78.4% | 68.4% | -10.1 | 0.101 | 0.657 | 0.606 | -1.3% |
| HALVES | 203 | 0 | 77.4% | 65.5% | -11.8 | 0.118 | 0.693 | 0.639 | -9.7% |
| CORRECT_SCORE | 40 | 0 | 27.4% | 12.5% | -14.9 | 0.158 | 0.411 | 0.383 | -63.1% |
| CORNERS | 50 | 0 | 88.8% | 60.0% | -28.8 | 0.296 | 1.241 | 0.614 | -18.3% |

Every story is over-confident, and the book beats `p_stats` on log-loss in every story.

**Stats Best legs alone:** 570 decided, claimed 85.8%, hit 68.4%, flat return -3.9%/leg.

**Why this differs from the replay report.** The report's 85.2% / 68.1% comes from two different counting rules.
It graded only the 533 Stats Best legs dated 1-20 Nov, because `results_2026-11-21.json` did not exist when the
report ran. It also averaged `p_stats_win` (the chance net of a refund) instead of `p_stats`. This note counts all
570 legs, including 37 from 21 Nov, and averages `p_stats`. The first version of this note said 86.0% / 67.8%
because it also dropped the 113 Stats Best legs that have no `p_fair`.

RESULT_HANDICAP's +4.8% in the replay report covers only its Stats Best legs. Across all of the story's legs it is
-1.3%, and in the walk-forward window it is -6.3%.

## 3. Walk-forward test (fit only on days strictly before the scored day)

12 days were scored (7-21 Nov). A day is scored once at least 300 decided priced legs come before it. That gives
1,160 test legs.

The **isotonic** arm is the producer's own map, applied exactly as production applies it: `_eval_base`, then the
[1e-4, 0.995] clamp in `calibrate()`.

In the table, "minus market" is the method's log-loss minus the market's. A negative value means the method beats
the price. The 95% interval comes from resampling whole days.

| method | log-loss | minus market [95%] | Brier | ECE | top-40/day flat ret | +EV legs, ret/leg |
|---|---|---|---|---|---|---|
| raw p_stats | 0.6965 | +0.083 [+0.050, +0.127] | 0.2355 | 0.121 | -4.6% | 901, -6.8% |
| **market p_fair** | **0.6139** | 0 | **0.2123** | **0.016** | **-2.5%** | n/a |
| isotonic per story (producer's map) | 0.6795 | +0.066 [+0.032, +0.124] | 0.2272 | 0.058 | -4.2% | 383, -5.8% |
| beta (Kull 2017) per story | 0.6362 | +0.022 [+0.014, +0.031] | 0.2218 | 0.047 | -2.7% | 378, -9.3% |
| log-odds blend toward market, w in [0,1] | 0.6161 | +0.002 [-0.004, +0.007] | 0.2131 | 0.028 | -3.0% | 212, -4.2% |
| stack c + a logit p_stats + b logit p_fair | 0.6216 | +0.008 [+0.001, +0.015] | 0.2157 | 0.027 | -4.6% | 314, -10.9% |

TOP39 price-only on the same days: 422 legs, -3.2%/leg.

What the table shows:

- **Isotonic** improves on raw `p_stats` (log-loss 0.680 vs 0.697, ECE 0.058 vs 0.121). It is still clearly
  worse than the price: the interval does not include 0. It also overfits at the edges. It mapped 25 test legs to
  about 0.1%, and 28% of those won. With fewer than 1,000 legs, the calibration literature warns about exactly
  this.
- **Beta and stack** are better than isotonic, but both are still worse than the price, and their intervals do
  not include 0.
- **The blend** puts almost no weight on `p_stats`. The pooled weight w is 0.00-0.13 on every test day. Per
  story, w is 0 for GOALS, TEAM_GOALS and HALVES. Only BTTS (0.29-0.52) and RESULT_HANDICAP (0.25-0.62) keep
  some weight in training. Out of sample the blend is still no better than the market: BTTS -0.002 and
  RESULT_HANDICAP +0.007, both inside noise.
- **Ranking:** taking the top 40 a day by any calibrated chance never beats taking the top 40 by price. All 95%
  intervals of the difference include 0, and the means are negative. Betting the legs a calibrated chance calls
  +EV (expected value above zero) loses money under every method.
- **Bottom line:** in this window `p_stats` adds no information beyond the de-vigged SportyBet price. The best
  calibrated chance is the price itself.

**Limits:**

- The sample is 12 scored days and 1,160 legs from one bookmaker.
- The inputs are replayed, not live.
- The population is chosen legs only, so it carries the bias of picking the maximum.
- 295 unpriced legs are outside the walk-forward.
- A small real BTTS signal cannot be ruled out at this sample size, but nothing here supports claiming one.

## 4. What shipped

- **`ORACLE_STATS_CALIBRATION` (default off).** `hfpts_stats_story.calibrate` applies a story map only when the
  variable is exactly `on`. Any other value or no value returns None, so `p_stats` is unchanged even for a
  component with n >= 300.
  - The producer still writes its maps and the suspension gate is unchanged, so turning the flag on later needs
    no backfill.
  - `method.stats.gate.calibration_enabled` records the flag on every run.
  - Documented in `workflows/hfpts_engine.md` (stats-v1 layout section).
- **`tools/stats_v1_calibration_wf.py`**: the report-only diagnostic, with its tests.
- **This note.**

No calibration file or map change was shipped. The task rule was to implement the production path only if
walk-forward evidence supports it, and it does not.

## 5. Recommended next steps (owner decisions)

1. **Keep `ORACLE_STATS_CALIBRATION` off.** Turn it on only after a re-run of this script shows the producer's
   map with walk-forward log-loss below the market's and the day-bootstrap interval entirely below 0. If the
   two-way map is to change, the blend toward `p_fair` is the only candidate that ties the price. It needs
   `p_fair_of` to be computed before `calibrate()` in `analyse_fixture`. Because its weight is about 0, adopting it
   means "show the price".
2. **Stop presenting `p_stats` as a win probability on the board.** Legs claimed at 85-93% won about 64-70% of
   the time. Show `p_fair` as the chance, and keep `p_stats` as a ranking score only, if at all.
3. **Expect suspensions.** The suspension gate (`stats_story_gate.gate`) trips at ECE above 0.06, or a hit rate
   more than 5 points below the claim. On this evidence it will suspend most stories once they have 100 live
   decided legs.
4. **Re-run this script monthly** on the growing replay and live archive.
5. **Keep CORNERS and CORRECT_SCORE off Stats Best.** Their samples are tiny (30-50 legs) and badly over-confident.
   For example, CORNERS claims 89% and hits 60%.

## Sources

- Kull, Silva Filho, Flach (2017), *Beta calibration: a well-founded and easily implemented improvement on
  logistic calibration for binary classifiers*, AISTATS, PMLR 54:623-631. https://proceedings.mlr.press/v54/kull17a.html
  Isotonic is prone to overfitting on small sets; beta is preferred for smaller datasets.
- Niculescu-Mizil, Caruana (2005), *Predicting Good Probabilities with Supervised Learning*, ICML.
  https://mlanthology.org/icml/2005/niculescumizil2005icml-predicting
- scikit-learn, Probability calibration guide. https://scikit-learn.org/0.23/modules/calibration.html
  Sigmoid calibration is preferable when calibration data is limited.
- Walsh, Joshi (2024), *Machine learning for sports betting: Should model selection be based on accuracy or
  calibration?*, Machine Learning with Applications 16. https://doaj.org/article/2e36e6f3ec6a46b7b54308dee2d11c23
  Calibration, not accuracy, drives betting return.
- Egidi, Pauli, Torelli (2018), *Combining historical data and bookmakers' odds in modelling football scores*.
  https://arxiv.org/abs/1802.08848
- Wunderlich, Memmert (2018), *The Betting Odds Rating System*. https://www.ncbi.nlm.nih.gov/pmc/articles/PMC5988281/
- Goto, Takeishi, Yairi (2026), *Forecast Sports Outcomes under Efficient Market Hypothesis*. https://arxiv.org/abs/2604.17194
- Logarithmic (log-odds) pooling of forecasts: https://ar5iv.labs.arxiv.org/html/1502.04206

## 23 Nov replay gate (fix plan 2026-11-23, PR 3)

Replay 1-23 Nov 2026 (`tools.replay_stats_v1`), PR 3 code vs main (e960d775), same snapshots and results; 1-22 Nov graded.
Walk-forward: `python -m tools.stats_v1_calibration_wf --replay-dir <new> --results-dir .tmp/results --out <dir>
--maps-data-root .tmp --maps-cache-dir <copy of .tmp/learning/v6_days>`; maps refitted before each scored day.
15 scored days (6-22 Nov), 1,993 decided priced story-slip legs, hit 72.3%.

| method | mean p | log-loss | minus market [95% by day] | Brier | ECE |
|---|---|---|---|---|---|
| raw model | 78.0% | 0.6058 | +0.0192 [+0.0092, +0.0302] | 0.2054 | 0.061 |
| market (de-vigged price) | 71.3% | 0.5866 | 0 | 0.1988 | 0.017 |
| lin50 (shipped: 0.5 model + 0.5 price) | 74.6% | 0.5902 | +0.0036 [-0.0009, +0.0085] | 0.2002 | 0.024 |
| lin50 + family map | 76.7% | 0.5944 | +0.0078 [+0.0012, +0.0150] | 0.2016 | 0.045 |
| logit50 (diagnostic) | 74.9% | 0.5909 | +0.0043 [-0.0006, +0.0097] | 0.2004 | 0.027 |
| fitted logit blend | 72.2% | 0.5886 | +0.0019 [-0.0008, +0.0049] | 0.1995 | 0.006 |

Verdict:
1. Family maps FAIL the gate (worse than the blend alone, interval above 0). `ORACLE_STATS_FAMILY_MAPS` stays off.
   Expected: the maps were fitted on price chances and push the blend back up.
2. Blend ships default on (`ORACLE_STATS_BLEND`): it beats the raw model on log-loss, Brier and ECE (0.061 -> 0.024).
   It is not better than the price alone (interval includes 0), the same finding as the 1-21 Nov run.
3. The fitted weight on the model is 0.03-0.08 (pooled) on the last days, far below 0.5. The 0.5 weight is the owner's
   decision and is tunable (`slips.stats.blend_w`, `ORACLE_STATS_BLEND_W`) without code.

Board effect (Stats Best, 1-22 Nov, decided legs): claimed 86.0% -> 76.9%, hit 68.5% -> 74.0%;
mean (chance minus fair price) +19.8 -> +3.9 pts. 23 Nov Stats Best: +13.0 -> +4.0 pts.
Top 5: claimed 93.7% -> 80.3%, hit 66.7% -> 74.2%. The gate made 880 fixture-days NO BET (picks 7,507 -> 6,627).
TOP39 (price only) hit 75.1% on the same days.

### Re-run at blend_w 0.2 (owner decision 23 Nov; shipped default)

Same replay days and results, `slips.stats.blend_w` 0.2. Line choice uses the blended chance, so the slips hold a
slightly different set of legs: 2,090 decided priced story-slip legs in the walk-forward, hit 69.2%.

| method | mean p | log-loss | minus market [95% by day] | Brier | ECE |
|---|---|---|---|---|---|
| raw model | 73.4% | 0.5895 | +0.0185 [+0.0112, +0.0274] | 0.1988 | 0.058 |
| market (de-vigged price) | 68.9% | 0.5709 | 0 | 0.1921 | 0.012 |
| lin20 (shipped: 0.2 model + 0.8 price) | 69.8% | 0.5716 | +0.0007 [-0.0006, +0.0021] | 0.1924 | 0.008 |
| lin50 | 71.1% | 0.5752 | +0.0043 [+0.0010, +0.0081] | 0.1938 | 0.030 |
| lin50 + family map | 73.0% | 0.5779 | +0.0070 [+0.0017, +0.0124] | 0.1947 | 0.044 |

Verdict: 0.2 is the best-calibrated arm (ECE 0.008, log-loss within 0.001 of the price, interval includes 0); 0.5 is
now significantly worse than the price. Family maps still fail and stay off.

Board effect (1-22 Nov, decided legs), main -> w 0.2 (w 0.5 in brackets):

| slip | claimed | hit | mean chance minus fair |
|---|---|---|---|
| Stats Best | 86.0% -> 74.6% (76.9%) | 68.5% -> 74.0% (74.0%) | +19.8 -> +0.9 pts (+3.9) |
| Stats Best Top 5 | 93.7% -> 76.9% (80.3%) | 66.7% -> 75.0% (74.2%) | +30.1 -> +1.2 pts (+5.6) |
| Stats Best Top 10 | 91.9% -> 76.5% (79.5%) | 66.4% -> 75.3% (74.4%) | +26.4 -> +1.2 pts (+5.1) |
| Morning KO | 82.8% -> 73.3% (75.6%) | 68.2% -> 71.5% (71.8%) | +16.9 -> +0.7 pts (+3.4) |
| Evening KO | 82.1% -> 73.3% (75.3%) | 69.9% -> 72.3% (72.7%) | +15.3 -> +0.5 pts (+3.2) |

The gate made 803 fixture-days NO BET at 0.2 (880 at 0.5; picks 7,507 -> 6,704). TOP39 (price only) unchanged, 75.1%.

Issue 13 recount, 23 Nov (all priced legs, 111 fixtures), main / w 0.5 / w 0.2:
- Over 1.5: 67 priced, median final chance 78.4% / 77.2% / 75.8%; 35 of 67 priced below 1.26 (15 at 1.20-1.25).
- Over 2.5: 64 priced, median 53.0% / 53.2% / 52.9%; at or above 70%: 6 / 2 / 2.
- Team Over 0.5: chosen line on 23 / 13 / 12 fixtures (of 97 / 94 / 94 chosen); 46 of 112 priced below 1.26.
