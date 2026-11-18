# Multiscore v7 model: design note (17 Nov 2026)

Code: `tools/hfpts_multiscore_v7.py`, tests `tools/test_hfpts_multiscore_v7.py`, hook in `tools/hfpts_slips_v7.py` `build_multiscore`.

## What market 551 is
SportyBet "Multiscores": 11 outcomes, each a group of exact full-time scores (from `tools/settlement/grading.py`
MULTISCORE_LABELS): 1:0/2:0/3:0; 0:1/0:2/0:3; 4:0/5:0/6:0; 0:4/0:5/0:6; 2:1/3:1/4:1; 1:2/1:3/1:4;
3:2/4:2/4:3/5:1; 2:3/2:4/3:4/1:5; Other home win; Other away win; Draw. Every score falls in exactly one group
(the code builds the score-to-group table from `grade_multiscore` itself, so model and grading cannot drift).
Measured margin (overround, the bookmaker's built-in cut): 25-32% on 551 vs about 4-8% on 1X2 and Over/Under.

## What research said (sources at the end)
1. Exact-score odds show the favourite-longshot bias (long shots priced too short) while match-result odds mostly
   do not; a plain goals model beat the bookmaker's scoreline odds (Reade, Singleton & Vaughan Williams 2020).
2. The power de-vig (remove margin by raising implied chances to one power) beats or matches Shin and plain
   normalising, and handles that bias (Clarke, Kovalchik & Ingram 2017); a 2026 odds-only study also finds
   normalising is beaten by bias-aware methods.
3. Goal rates can be backed out of de-vigged 1X2 + Over/Under prices with a Poisson / Dixon-Coles grid
   (penaltyblog `goal_expectancy_extended`; OddsPapi worked example). Dixon-Coles "rho" (extra 0-0/1-1 draws)
   is small and negative; sources disagree on size (-0.15..-0.05 vs ~0), so the fit picks rho from {-0.15,-0.10,-0.05,0}.
4. Log-linear (geometric) pooling is the log-loss-optimal way to combine probability forecasts (Neyman &
   Roughgarden 2022, arXiv 2202.11219; EA forum summary of Satopaa et al.).

## The model in plain English
1. **Price chance**: power de-vig of the 11 Multiscore prices.
2. **Goals grid**: find the home/away expected goals (and rho) whose score grid best reproduces the fixture's own
   goals legs: 1X2, total Over/Under, team Over/Under, BTTS (half lines only). Each leg's target is ORACLE's model
   chance `fair_chance` when Phase 3 wrote one (that is how xG, form and injuries get in), else its power de-vigged price.
   Fit error above 5 points = not used.
3. **Pool**: chance ~ price^(1-w) x grid^w with w = 551 margin / (551 margin + goals margin), max 0.8. Plain
   English: the noisier the Multiscore price (bigger cut), the more the cheaper goals markets count.
4. **Cap**: move every group at most 6 points from its price chance (shrink the whole move, so the 11 still sum to 1).
5. **Proposed score**: spread each group's chance over its scores in the grid's proportions; the likeliest cell is shown.
6. **Value**: edge = chance x odds - 1; uncertainty = odds x standard error (spread of 3 de-vig methods, fit error,
   half the grid-vs-price gap; floor 0.5 pt); value only if edge >= max(0, k x uncertainty). At this margin almost
   nothing qualifies, so the slip says "score proposals ... price-only / negative value, not a value bet".
7. No goals legs, or 551 incomplete/unreadable: chance = price (no move) or the old price rule.

## Backtest (28 archived days, 2,662 fixtures with full 551 + results)
Log loss on the winning group (lower is better): proportional 1.9247, power 1.9239, Shin 1.9315, goals grid alone
1.9205, model 1.9204. Model minus power = -0.0034 nats (standard error 0.0014). The 6-pt cap never bound.
Likeliest-group pick: price -23.5% return, model -23.3% (hit rate 26.4% vs 26.5%): better forecasts, no profit.

## Sources
- Reade, Singleton, Vaughan Williams (2020), Economic Issues 25(1): https://centaur.reading.ac.uk/89738 ; https://econpapers.repec.org/RePEc:eis:articl:120reade
- Clarke, Kovalchik, Ingram (2017), Am. J. Sports Sci.: https://www.sciencepublishinggroup.com/article/10.11648/j.ajss.20170506.12
- Odds-only methods study (2026): https://arxiv.org/pdf/2604.17194
- Whelan, expected loss / FLB: https://repec.cepr.org/repec/cpr/ceprdp/DP17948.pdf
- penaltyblog goal expectancy: https://penaltyblog.readthedocs.io/en/master/models/goal_expectancy.html
- OddsPapi correct-score reconstruction: https://oddspapi.io/blog/?p=3120
- Dixon-Coles dependence: https://arxiv.org/pdf/2103.07272 ; https://metricgate.com/docs/dixon-coles-soccer-model/
- Log pooling: https://arxiv.org/pdf/2202.11219 ; https://forum.effectivealtruism.org/posts/sMjcjnnpoAQCcedL2/when-pooling-forecasts-use-the-geometric-mean-of-odds
