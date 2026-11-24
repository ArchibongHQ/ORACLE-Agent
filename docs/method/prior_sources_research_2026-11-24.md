# Prior-engine data sources: research before PR 8 (2026-11-24)

Step 0 of fix plan issue 16 (project rule 7). Each claim is cross-checked against at least two independent
sources, and each section ends with what the claim changes in the plan. **No finding contradicts the plan.**
Finding 1 triggers owner decision 16 (replace SPI with a live rating).

## 1. FiveThirtyEight SPI is dead; a live rating stands in for it

**Claims.**
1. 538 froze its club-soccer forecasts on 21-22 June 2023. The forecast page said it "will no longer be
   updated", and a staffer said the team no longer maintains the sports forecasts (Awful Announcing).
   A GitHub tool built on the feed says it is "broken due to FiveThirtyEight ceasing publication of their
   soccer statistics".
2. ABC News / Disney shut down all of FiveThirtyEight on 4-5 March 2025 (Nieman Lab, Mediaite, Daring Fireball).
3. Local data agrees. `.tmp/spi/spi_features.csv` (written by `tools/fetch_spi.py`) holds 11,636 rows dated
   2016-08-12 to 2018-12-02. No row falls in the November 2026 replay window.
4. ClubElo is the usual free replacement. It offers a CSV API by date (`api.clubelo.com/YYYY-MM-DD`) and is
   recalculated after every round (soccerdata docs, penaltyblog docs). Today `api.clubelo.com` timed out from
   this machine (curl exit 28). The only cached snapshot is `.tmp/clubelo/ratings_2026-06-04.json`, which is
   5 months old.

**Effect on plan.** SPI is kept as a source function, but it is a historical prior with 0% coverage of the
window. Two replacements are tested in its place (owner decision 16):
- `elo_fd`, an in-repo Elo rating. It is computed walk-forward from `.tmp/football_data_uk/matches.jsonl.gz`
  (74k results, latest 2026-11-23), uses only matches dated before the fixture, and is joined through the
  team map.
- `clubelo`, built from the cached June snapshot. It is stale but free of look-ahead.

**Sources.**
- https://awfulannouncing.com/disney/fivethirtyeight-no-more-sports-forecasts.html
- https://www.github.com/Pengor/cascadia-cup-odds
- https://niemanlab.org/2025/03/fivethirtyeight-is-shutting-down-as-part-of-broader-cuts-at-abc-and-disney
- https://www.mediaite.com/media/fivethirtyeight-gets-the-ax-as-abc-news-slashes-jobs-in-major-shakeup
- https://fromthebyline.substack.com/p/fivethirtyeight-is-dead-long-live
- ClubElo API: https://soccerdata.readthedocs.io/en/latest/datasources/ClubElo.html and
  https://penaltyblog.readthedocs.io/en/master/scrapers/clubelo.html

## 2. Odds movement and closing-line value as a model feature

**Claims.**
1. The closing price is treated as the sharpest public estimate. Kaunitz, Zhong & Kreiner use the
   bookmaker-average closing odds of 479,440 matches as "true" probabilities, and practitioner write-ups use
   closing-line value as the skill benchmark.
2. Evidence that movement itself carries extra signal is mixed:
   - In MLB, lines overreact with negatively autocorrelated changes (Simon 2024, *Management Science*), and
     larger moves are less accurate (Bouchard 2019).
   - In the NFL there is no significant accuracy difference between opening and closing lines (arXiv 1211.4000).
   - In soccer, match odds overreact to runs of results (Wheatcroft, JQAS 2019).
3. A move is only known once the later price is seen. A 06:00 board cannot use a 06:00 -> T-20 min move. The
   feature is legal only for a late (pre-kickoff) re-check pass, and CLV stays an evaluation column (plan
   correction 1).

**Effect on plan.** No contradiction. `odds_move` is tested as `log(odds_06:00) - log(odds_closing)`, from the
`.tmp/closing_odds` sweep. It passes the no-look-ahead check only because the closing sighting is stamped
before kickoff; the report states that it cannot feed the 06:00 picks. Depth: the sweep files exist from
2026-10-11. In the November replay only about 11% of decided story-slip legs have a closing sighting, because
the sweep watches booked legs, not every candidate.

**Sources.**
- https://arxiv.org/abs/1710.02824 (Kaunitz et al., "Beating the bookies with their own numbers")
- https://pubsonline.informs.org/doi/fpi/10.1287/mnsc.2022.00456 (Simon, real-time line movement)
- https://dash.harvard.edu/bitstream/handle/1/37364609/BOUCHARD-SENIORTHESIS-2019.pdf
- https://arxiv.org/pdf/1211.4000 (NFL opening vs closing lines)
- https://www.degruyterbrill.com/document/doi/10.1515/jqas-2019-0009/pdf (overreaction in soccer odds)

## 3. Transfermarkt squad value as a predictor

**Claims.**
1. Transfermarkt valuations carry real predictive signal: Peeters (2018) found it comparable to betting odds for
   international matches. For club football it is usually no better than Elo:
   - Csurilla & Csató (arXiv 2609.21674, Sep 2026): Elo and Transfermarkt values give "almost identical
     out-of-sample accuracy" for UEFA club matches, and combining them is only a modest gain.
   - Erasmus thesis: value predicts EPL results about as well as bookmakers, but does not beat Elo.
2. A value ratio is mostly already in the price, so any gain over a de-vigged price is expected to be small.

**Effect on plan.** No contradiction. The feature is `log(home squad value / away squad value)`, oriented to the
leg's side. The data is the Kaggle `davidcariboo/player-scores` valuations (latest valuation 2026-06-12, mostly
top-flight leagues). `.tmp/transfermarkt/squad_value_ratio.csv` has no value filled and ends May 2025.

**Sources.**
- https://arxiv.org/pdf/2609.21674
- https://arxiv.org/html/2411.09085v1
- https://thesis.eur.nl/pub/34476/MA-Thesis-Frank-Peschier-359484.pdf

## 4. Multiple testing when about 10 sources are tested

**Claims.**
1. With m tests at level alpha, the chance of at least one false pass grows with m. Bonferroni (alpha/m) and
   Holm control it under any dependence; Holm is uniformly more powerful.
2. Benjamini-Hochberg controls the false-discovery share instead, and it assumes independence (or positive
   dependence). Benjamini-Yekutieli covers arbitrary dependence.
3. Sources tested on the same legs are positively correlated, so a fixed stricter level is a reasonable
   conservative choice.

**Effect on plan.** The plan's rule holds, with a check. This run tests 9 sources:
- At the 99% level per source (one-sided 0.5% each), the expected number of false passes under the null is
  about 0.05. That is in the same range as Bonferroni at 5%/9 = 0.56% per source.
- The bar also needs a gain of at least 0.002, no harm in either half-window, and no Brier or ECE harm, which
  lowers false passes further.
- The harness applies the 99% level automatically whenever more than 5 sources are tested together.

**Sources.**
- https://www.stat.ethz.ch/education/semesters/ss2012/ams/slides/v8.2.pdf
- https://mikenguyen13.github.io/ai_in_action/166-multiple-comparisons-corrections.html
- https://towardsdatascience.com/multiple-testing-how-should-you-adjust-41048eab4a3d/
