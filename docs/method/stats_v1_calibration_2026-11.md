# stats-v1 calibration: findings, November 2026

Short answer: **no calibration of `p_stats` beats the de-vigged price.** Over 1-21 Nov, with every map fitted
only on earlier days, the best calibrated chance is a log-odds blend that puts almost all of its weight on the
price. It matches the price on log-loss, it does not beat it, and no version earns a better flat return. Nothing
goes into production from this work. This note records what was measured, why the live run showed 0 calibrated
legs on 22 Nov, and what to do next.

Reproduce:

```
python -m tools.stats_v1_calibration_wf --replay-dir .tmp/replay_stats_v1 --results-dir .tmp/results --out <scratch>
```

Inputs: the `tools/replay_stats_v1` output (`<date>/method_<date>.json`) and `results_<date>.json` (plus the next
day's file). Population: every leg of every `STATS_<STORY>` slip, which is each fixture's chosen leg for a story,
deduped by event and selection. That is the same population the nightly producer (`tools/stats_story_gate`)
fits on. Legs are graded with `tools.replay_stats_v1.grade_leg`. 18 of the 21 days had results: 1,559 settled
legs, 1,558 of them decided.

## 1. Why the 22 Nov run had 0 calibrated legs

The pipeline works as designed. It just has no data yet.

- Producer: `tools/stats_story_gate.py` (nightly, worker `statsStoryGate.ts`). It writes
  `.tmp/stats_calibration.json`, which is per-story isotonic for two-way legs and a temperature for 1X2 legs.
- Loader: `stats_story_gate.load_calibration`. It is applied in `hfpts_stats_story.calibrate`, and only where a
  component has **n >= 300** (`CAL_MIN_N`). In that case `p_stats_raw` and `calibration` are written onto the leg.
- The producer reads only **live** `oracle_engine/method_<date>.json` files. 22 Nov is the first live day with
  `STATS_*` slips (19-21 Nov have none). So the 22 Nov file (as_of 2026-11-22) has n = 0 and an identity map for
  every story. The map loaded, but no component reached 300, so 0 legs were calibrated.
- With about 150-250 story legs a day, the biggest stories reach 300 decided legs after about 2-3 weeks of live
  running. **At that point isotonic switches on by itself.** Section 3 shows that isotonic is the worst option
  measured here.

## 2. The reliability gap (raw `p_stats`, decided legs, 1-21 Nov replay)

| claimed bin | n | mean claimed | hit rate | gap | mean book p_fair |
|---|---|---|---|---|---|
| 50-60% | 53 | 55.3% | 47.2% | -8.1 pts | 52.2% |
| 60-70% | 103 | 65.8% | 61.2% | -4.7 pts | 57.3% |
| 70-80% | 626 | 75.3% | 69.3% | -6.0 pts | 66.7% |
| 80-90% | 611 | 84.1% | 68.9% | -15.2 pts | 67.8% |
| 90-100% | 118 | 92.8% | 66.1% | -26.7 pts | 66.2% |

(Bins below 50% hold 47 legs, mostly CORRECT_SCORE. The full table is in the script output.)

Above 70%, the hit rate is **flat at about 66-69%, whatever the claim**. It tracks the book's 66-68%, not the
model's 75-93%. A higher claim does not lead to more wins. The model's extra confidence is noise on top of the
price.

| story | n | claimed | hit | gap | ECE | log-loss | log-loss book | flat ret/leg |
|---|---|---|---|---|---|---|---|---|
| GOALS | 180 | 78.9% | 72.2% | -6.7 | 0.075 | 0.624 | 0.587 | -4.0% |
| BTTS | 284 | 73.1% | 66.5% | -6.5 | 0.066 | 0.637 | 0.630 | -4.3% |
| TEAM_GOALS | 355 | 82.9% | 66.5% | -16.4 | 0.169 | 0.750 | 0.636 | -5.8% |
| RESULT_HANDICAP | 446 | 78.4% | 68.4% | -10.1 | 0.101 | 0.657 | 0.606 | -1.3% |
| HALVES | 203 | 77.4% | 65.5% | -11.8 | 0.118 | 0.693 | 0.639 | -9.7% |
| CORRECT_SCORE | 40 | 27.4% | 12.5% | -14.9 | 0.158 | 0.411 | 0.383 | -63.1% |
| CORNERS | 50 | 88.8% | 60.0% | -28.8 | 0.296 | 1.241 | 0.614 | -18.3% |

Every story is over-confident, and the price has a lower log-loss for every story. Stats Best legs alone: 457
decided, claimed 86.0%, hit 67.8%, book 66.2%, -4.8%/leg. This matches the replay report's 85.2% / 68.1%, which
counts slightly differently. RESULT_HANDICAP's +4.8% in the replay report covers only its Stats Best legs. Over
all of the story's legs it is -1.3%, and in the walk-forward window it is -6.3%.

## 3. Walk-forward test (fit only on days strictly before the scored day)

Scored days: 12 (7-21 Nov). A day is scored once at least 300 decided legs come before it. 1,160 test legs.

| method | log-loss | minus market [95% CI, resampled by day] | Brier | ECE | top-40/day flat ret | +EV legs, ret/leg |
|---|---|---|---|---|---|---|
| raw p_stats | 0.6965 | +0.083 [+0.050, +0.127] | 0.2355 | 0.121 | -4.6% | 901, -6.8% |
| **market p_fair** | **0.6139** | 0 | **0.2123** | **0.016** | **-2.5%** | n/a |
| isotonic per story (current producer's kind) | 0.7274 | +0.114 [+0.051, +0.220] | 0.2272 | 0.059 | -4.5% | 382, -5.5% |
| beta (Kull 2017) per story | 0.6362 | +0.022 [+0.014, +0.031] | 0.2218 | 0.047 | -2.7% | 378, -9.3% |
| log-odds blend toward market, w in [0,1] | 0.6161 | +0.002 [-0.004, +0.007] | 0.2131 | 0.028 | -3.0% | 212, -4.2% |
| stack c + a logit p_stats + b logit p_fair | 0.6216 | +0.008 [+0.001, +0.015] | 0.2157 | 0.027 | -4.6% | 314, -10.9% |

TOP39 price-only on the same days: 422 legs, -3.2%/leg.

Reading:

- **Isotonic is worse than leaving `p_stats` alone on log-loss** (+0.114 vs +0.083). It improves ECE and Brier,
  but it also maps some legs to near 0% or 100% that then lose or win. Its 0-10% bin holds 26 legs with a 31%
  hit rate. With fewer than 1,000 legs this is the overfitting that the calibration literature warns about.
- **The fitted blend weight on `p_stats` is about 0** pooled (0.00-0.13 on every test day). It is 0 for GOALS,
  TEAM_GOALS and HALVES. Only BTTS (0.29-0.52) and RESULT_HANDICAP (0.25-0.62) keep a nonzero weight in
  training. Out of sample that weight does not help: blend minus market log-loss per story is BTTS -0.002 and
  RESULT_HANDICAP +0.007. Both are inside noise.
- **Ranking:** taking the top 40 a day by any calibrated chance never beats taking the top 40 by price. All
  95% intervals of the difference include 0, and the means are negative. "+EV under the calibrated chance" loses
  money for every method.
- The calibrated chance that is actually best is the price itself. `p_stats` adds no measurable information
  over the de-vigged SportyBet price in this window.

Honest limits: this covers 12 scored days and 1,160 legs on one bookmaker, with replayed (not live) inputs.
The population is chosen legs, so selection on the maximum is built in. A small real BTTS signal cannot be ruled
out at this sample size, but nothing here supports claiming one.

## 4. What shipped and what did not

Shipped: `tools/stats_v1_calibration_wf.py` (diagnostic, report-only), its tests, and this note.

Not shipped: any calibration file, producer change or engine change. The task rule was to implement the
production path only if walk-forward evidence supports it. It does not.

## 5. Recommended next steps (owner decisions)

1. **Decide what happens when isotonic switches on by itself.** It activates once a story has 300 live decided
   legs (about 2-3 weeks). On this evidence it is worse than raw on log-loss. Options:
   - (a) Raise `CAL_MIN_N` or set `stats_calibration` off until reviewed.
   - (b) Switch the producer's two-way kind to the log-odds blend toward `p_fair`. This needs `p_fair_of` to be
     computed before `calibrate()` in `hfpts_stats_story.analyse_fixture`, which is a small hook change.

   The blend is the only method that is not worse than the price. Because its weight is about 0, adopting it
   means "show the price".
2. **Stop presenting `p_stats` as a win probability on the board.** Claims of 85-93% hit about 66-69%. Show
   `p_fair` (or the blend) as the chance, and keep `p_stats` as a ranking score only, if at all.
3. **Gate claims, not just stories.** The existing suspension gate (`stats_story_gate.gate`, ECE > 0.06 or hit
   more than 5 pts below claim) would suspend most stories as soon as 100 live legs exist. Expect that.
4. **Re-run this script monthly** on the growing replay plus live archive. Ship a map only when its walk-forward
   log-loss is below the market's with the day-bootstrap interval entirely below 0.
5. CORNERS and CORRECT_SCORE: samples are tiny (30-50 legs) and badly over-confident (CORNERS claims 89%, hits
   60%). Keep them off Stats Best until the samples grow.

## Sources

- Kull, Silva Filho, Flach (2017), *Beta calibration: a well-founded and easily implemented improvement on
  logistic calibration for binary classifiers*, AISTATS, PMLR 54:623-631. https://proceedings.mlr.press/v54/kull17a.html
  (isotonic is prone to overfitting on small sets; beta is preferred for smaller datasets).
- Niculescu-Mizil, Caruana (2005), *Predicting Good Probabilities with Supervised Learning*, ICML.
  https://mlanthology.org/icml/2005/niculescumizil2005icml-predicting
- scikit-learn, Probability calibration guide (sigmoid preferable with limited calibration data).
  https://scikit-learn.org/0.23/modules/calibration.html
- Walsh, Joshi (2024), *Machine learning for sports betting: Should model selection be based on accuracy or
  calibration?*, Machine Learning with Applications 16. https://doaj.org/article/2e36e6f3ec6a46b7b54308dee2d11c23
  (calibration, not accuracy, drives betting return).
- Egidi, Pauli, Torelli (2018), *Combining historical data and bookmakers' odds in modelling football scores*.
  https://arxiv.org/abs/1802.08848 (convex combination of model and odds information).
- Wunderlich, Memmert (2018), *The Betting Odds Rating System: Using soccer forecasts to forecast soccer*.
  https://www.ncbi.nlm.nih.gov/pmc/articles/PMC5988281/ (odds carry more information than results).
- Goto, Takeishi, Yairi (2026), *Forecast Sports Outcomes under Efficient Market Hypothesis*.
  https://arxiv.org/abs/2604.17194 (GLMs largely re-learn what the odds already encode).
- Logarithmic (log-odds) pooling of forecasts: https://ar5iv.labs.arxiv.org/html/1502.04206
