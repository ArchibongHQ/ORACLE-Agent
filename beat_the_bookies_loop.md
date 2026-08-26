# Beat The Bookies Search Analysis — Automated Loop

> A self-pacing agent loop for Claude Code / Cursor / Codex. Copy the kickoff prompt below to start. The loop iterates over a batch of fixtures, runs a mandatory analysis pipeline on each, re-verifies every recommendation against fresh odds before shipping, and stops only when every fixture has a final decision.

---

## 1. KICKOFF PROMPT

```
Start the "Beat The Bookies Search Analysis" loop.

Goal: for every fixture in the batch, produce a FINAL DECISION (BEST BET /
BEST ALTERNATIVE / BEST ASIAN HANDICAP / BEST ASIAN TOTAL / BEST GEM /
STRONGEST AVOID / NO BET) where each recommended bet has been re-verified
against the freshest available odds, de-vigged, cross-market checked, and
ranked by risk-adjusted positive EV — NOT by raw probability.

Max iterations: 1 iteration per fixture + up to 3 re-verification passes.

Between iterations run:
  - Re-fetch the target fixture's CURRENT odds stream (not an earlier snapshot).
  - Recompute: overround/vig, de-vigged implied probabilities, model fair
    odds/probabilities, EV = (model_prob × decimal_odds) − 1, Asian Handicap
    and Asian-total equivalents, and the GEM check.
  - Record opening vs current price and any line movement since last pass.
  - Re-run the EV gate with the SAME threshold used before — never raise,
    lower, or bypass it to change the answer.

Exit when:
  - Every fixture in the batch has a final decision, AND
  - every recommended selection still shows positive EV on the freshest
    verified odds, AND
  - no positive-EV candidate was discarded for reasons that no longer exist
    (stale odds, resolved injury, lineup news that now supports the pick).
    If a discarded candidate qualifies again, reinstate it and continue.

Step 1: Take the next un-finalised fixture. Run the mandatory pipeline
(regime detection, scoring engines, market pricing, de-vig 1X2, fair model,
AH / Asian totals / BTTS / team-goal scans, cross-market consistency, GEM,
movement analysis). Emit the FINAL DECISION block for that fixture.

Step 2: Run the Between-iterations checks. Re-open only fixtures whose
verification changed materially. Keep Tier C (speculative) selections if they
still show positive EV — tier marks data confidence, never eligibility; the
+EV filter is identical for every tier.

Step 3: When all fixtures are finalised, produce the BATCH SUMMARY: a single
ranked shortlist of all selections across the batch, ordered by risk-adjusted
EV, each with its tier and confidence.

Self-pace this loop. After each iteration, run the check commands, read the
output, and only continue while the exit condition is unmet. Stop when every
fixture is finalised and re-verified, or max iterations is reached. Give a
short status update each pass (e.g. "3/9 fixtures finalised; 2 selections
re-verified; 1 reinstated after odds refresh").
```

---

## 2. CORE OBJECTIVE AND RULES

1. The objective is **NOT** to identify the most probable outcome.
2. The objective IS to find the **strongest risk-adjusted positive-EV betting
   opportunities** available in the current market, including less-obvious
   mispriced markets. Do not try to beat the bookmakers' statistical modelling
   — they know what you don't. Instead de-vig and hunt for mispricing or
   pricing errors.
3. **NO BET** is a valid and required conclusion whenever no sufficiently
   robust positive edge exists.
4. **Probability ≠ value.** A 58% bet at 2.10 can be worth more than a 75% bet
   at 1.25. Rank by risk-adjusted EV, never by probability alone.
5. **Tier labels mark confidence, never eligibility.** Tier A/B/C grade data
   quality and evidence strength; they never disqualify a positive-EV
   selection. Eligibility is `EV > 0` on the fresh verified price after vig,
   with no disputing evidence for that selection.
6. If the same failure repeats twice (stale odds, ambiguous data, repeated
   reinstatement), STOP and report a blocker instead of force-fitting a
   recommendation.

---

## 3. DATA RULES

### Sources
Use only current, publicly verifiable information. Prioritise:

- **Primary/official sources** — fixtures, lineups, injuries, suspensions,
  competition status, official match information.
- **Established statistical databases** — FBref, WhoScored, Sofascore,
  Transfermarkt, FootyStats, Forebet, Sport Mole, ODDSLOT — for xG, xGA,
  shots, possession, PPDA, progressive actions, goal distributions,
  historical performance.
- **Market sources** — reputable bookmakers and odds-comparison sites — for
  opening odds, current odds, consensus, line movement, liquidity, margin.
- **Prediction websites** are supplementary independent model opinions, NOT
  unquestioned truth.

Use multiple independent sources rather than forcing every metric to appear
on five sites.

### Recency framework
Separate and label every dataset:

- **LIVE/TIME-SENSITIVE** (24–72 h): odds, movement, injuries, suspensions,
  expected/confirmed lineups, weather, availability, postponements.
- **RECENT FORM**: last 5, last 10 where useful, most recent competition
  matches.
- **CURRENT SEASON**: season-to-date statistics.
- **HISTORICAL**: longer-term/H2H only when statistically relevant; never let
  old H2H dominate current team strength.

Label each sample: Season / Competition / Last 5 / Last 10 / Historical /
Current Market — with retrieval timestamp.

### No fabrication
Never invent statistics, present estimates as verified, fabricate odds, CLV,
injuries, lineups, weather, or Asian prices, or assume a market exists at a
particular price. If a figure cannot be verified, state exactly: "Not
publicly available", "No verified data found", or "Conflicting sources"
(explaining the conflict briefly). Model-derived probabilities must always be
labelled as model estimates.

### Data quality score
Assign HIGH / MEDIUM / LOW / CONFLICTING / INSUFFICIENT to each major evidence
category before betting analysis, considering sample size, source reliability,
freshness, league coverage, lineup stability, completeness, bookmaker
liquidity, and source disagreement. For reserve/youth/lower-league fixtures,
explicitly account for unstable lineups, rotation, limited public stats, thin
liquidity, larger margins, and reduced model reliability. Weak-data edges are
graded down in tier — they are never silently treated as strong-data edges.

### CLV
Never claim positive or negative CLV before the market closes. Pre-kickoff,
report opening price, current price, movement direction only, labelled
"Closing Line Value: Not yet determinable."

---

## 4. ANALYSIS PIPELINE (per fixture, in order)

1. **MATCH REGIME DETECTOR** — classify the match as one or more of:
   LOW-SCORING, HIGH-SCORING, DRAW-HEAVY, HOME-DOMINANT, AWAY-DOMINANT,
   BALANCED, ONE-SIDED, HIGH-VOLATILITY, LOW-VOLATILITY, UNCERTAIN. State the
   independent signals supporting the classification.

2. **LOW-SCORING DETECTION ENGINE (mandatory)** — explicitly search for a
   low-goal environment across: home/away goals per match, xG, npxG, xGA,
   shots, shots on target, big chances, shot conversion, failed-to-score %,
   clean-sheet %, BTTS %, first-half vs second-half goals, average total
   goals, goal timing, team goal distributions, opponent defensive strength,
   attacking volume, possession/tempo, transition frequency, pressing style,
   finishing over/under-performance, bookmaker goal line, total-goals market
   movement. If multiple independent indicators point low, PRIORITISE Under
   2.5, Under 3.0/3.25/3.5 Asian totals, Under 2.75, Under 1.5 where
   justified, Team Under 1.5/0.5, BTTS No, and other low-goal derivatives —
   but only if the fresh price delivers positive EV. Never force these.

3. **HIGH-SCORING DETECTION** — mirrored test: high combined xG, shots, SOT,
   big chances, poor defensive numbers, high BTTS, scoring frequency,
   transition frequency, defensive absences, high goal-line market. Then test
   Over 1.5/2.5/2.75/3.0/3.25/3.5, BTTS Yes, team overs — again only where
   the available price provides value.

4. **TEAM-STRENGTH & MATCHUP ENGINE** — assess home advantage, home/away PPG,
   recent form, strength of schedule, xG/npxG/xGA differentials, shot, SOT,
   big-chance, set-piece, possession/territorial, pressing, transition
   differentials, defensive weakness, squad availability, tactical matchup.
   Classify the underlying gap as negligible / small / moderate / large /
   extreme. Never auto-convert superiority into a win bet; if superiority is
   small and the match low-scoring, explicitly test DNB, ±0.25, ±0.5, 0 AH.

5. **MARKET PRICING ENGINE** — acquire current odds from multiple reputable
   sources. For each relevant market record: bookmaker, market, line, current
   odds, opening odds if available, timestamp, best available price, consensus
   price, number of books checked. Never fabricate unavailable prices.

6. **DE-VIG 1X2** — compute overround = P(H)+P(D)+P(A); normalise to
   vig-adjusted implied probabilities. Compare model probabilities against
   vig-adjusted market probabilities only — never raw implied.

7. **PROBABILITY MODEL** — build evidence-weighted fair probabilities and
   fair odds (1/p), clearly separating observed data from model-derived
   estimates. Weighting order: current team strength, current-season
   performance, recent underlying performance, squad availability, tactical
   matchup, competition context, independent statistical models, market
   consensus. H2H carries low weight unless demonstrably relevant.

8. **ASIAN HANDICAP VALUE ENGINE (pivot rule)** — never settle for 1X2. Test
   Home 0/−0.25/−0.5/−0.75/−1/−1.25/−1.5 and Away 0/+0.25/+0.5/+0.75/+1/
   +1.25/+1.5 — only lines actually listed. If 1X2 is draw-sensitive, the
   projected margin small, draw probability elevated, the favourite
   overpriced at −0.5, or the underdog defensively competitive, automatically
   investigate whether an AH line gives superior EV (with correct push /
   half-win / half-loss mechanics).

9. **ASIAN TOTALS ENGINE (pivot)** — evaluate 1.5, 1.75, 2.0, 2.25, 2.5,
   2.75, 3.0, 3.25, 3.5, 3.75, 4.0 where listed. Watch specifically for
   "Under 2.5 marginal but Under 3.0 materially better protection" and
   "Over 2.5 overpriced but Over 2.0 better risk/reward".

10. **CROSS-MARKET CONSISTENCY ENGINE** — compare 1X2, DNB, AH, Asian totals,
    standard totals, BTTS, team totals, either-half markets, double chance,
    qualification. Hunt contradictions as prompts to investigate, e.g.:
    close match + low goals → test AH +0.25/+0.5, DNB, U3.0/U2.5;
    strong favourite + low goals → favourite 0 AH, −0.25, team over 0.5,
    U3.5; low scoring + one side unlikely to score → BTTS No, opponent team
    unders, U2.5. These are investigation prompts, never automatic bets.

11. **GEM / MISPRICING DETECTOR (mandatory, independent stage)** — search ALL
    legitimately available, verifiable markets for material model-vs-price
    discrepancies beyond the obvious markets. A GEM requires: real positive
    EV, current verified odds, ≥2 independent supporting evidence categories,
    no contradictory data, acceptable market quality/liquidity, reasonable
    model confidence. Never call a high-probability no-EV play a GEM; never
    call a one-website forecast a GEM.

12. **REQUIRED MARKET SEARCH** — at minimum evaluate, where actually listed:
    1X2 (Home/Draw/Away/DNB); AH lines from +1.5 to −1.5; O/U 0.5–4.5 plus
    relevant Asian totals; BTTS Yes/No; Home O/U 0.5–1.5 and Away O/U 0.5–1.5;
    home/away to win either half; first-half totals; HT/FT where statistically
    justified; double chance; DC+BTTS combinations; Home-or-Over 2.5 /
    Away-or-Over 2.5 / Home-or-Under 2.5 / Away-or-Under 2.5; qualification
    only in genuine knockout context (else "Not applicable").

13. **DO NOT FORCE EVERY MARKET** — if a market is unavailable, illiquid,
    poorly sourced, irrelevant, structurally unsuitable, or negative EV, say
    so. Never assign a probability merely to complete the list.

14. **MARKET-MOVEMENT ANALYSIS** — where verified data exists, analyse opening
    line, current line, opening/current prices, largest movement, reverse line
    movement, consensus direction. Do not assume movement means sharp money;
    state only what can be verified.

15. **UNCERTAINTY PENALTY** — reduce confidence (Tier A→B→C) for small
    samples, conflicting sources, unknown lineups, reserve/youth involvement,
    illiquid odds, unusually high margins, weak coverage, single-source
    dependence, or estimated edge inside model uncertainty. The penalty moves
    the tier; it removes a selection entirely ONLY when the edge sits inside
    model uncertainty or the market is not tradable.

16. **EV, FAIR ODDS AND EDGE CALCULATION**
    - Fair odds = 1 / model probability.
    - EV = (model probability × decimal odds) − 1, expressed as %.
    - For Asian lines incorporate win / push / half-win / half-loss /
      full-loss correctly.
    - Probability Edge = model probability − vig-adjusted market probability.
    - Odds Edge = market odds − fair odds.
    - Rank primarily by verified EV adjusted for uncertainty, data quality and
      market quality; use edge figures as secondary reporting.

---

## 5. FINAL RANKING SYSTEM

Rank opportunities using: verified EV, data quality, model confidence, price
quality, market liquidity, cross-source agreement, cross-market consistency,
model uncertainty, competition reliability.

- **TIER A — STRONG VALUE**: clear positive EV with strong evidence.
- **TIER B — VALUE**: positive EV with good evidence but greater uncertainty.
- **TIER C — SPECULATIVE VALUE**: potential edge still positive, insufficient
  robustness for a primary selection — keep it, smaller stake weight.
- **FAIR / NO EDGE**: probability may be high, but price offers no value.
- **NEGATIVE EV**: avoid.
- **DATA INSUFFICIENT**: do not bet.

A pick may be Tier B/C and still be recommended. The exit condition demands
every final pick be positive EV on its current verified odds — it does not
demand every pick be Tier A.

---

## 6. NO BET TRIGGERS

Return **NO BET** when any of the following holds:

- The edge disappears after vig adjustment.
- The best price is unavailable or the market is too illiquid.
- Model uncertainty exceeds the apparent edge.
- Data quality is insufficient for the selection's evidence chain.
- Lineup uncertainty is material.
- Sources materially conflict.
- The competition lacks sufficient reliable data.
- The apparent edge is caused primarily by stale information.

Never manufacture a recommendation merely because a fixture was supplied.

---

## 7. OUTPUT STRUCTURE

Do not dump raw datasets. Per fixture emit:

### A. Match Diagnosis
Regime classification; low/high-scoring assessment; strength differential;
draw risk; tactical structure; major squad/context factors; data-quality
assessment.

### B. Market Mispricing Summary
| Rank | Market | Best Verified Odds | Model Prob | Fair Odds | Mkt Prob | Edge | EV | Confidence | Tier |

Only include markets with meaningful evidence.

### C. Best Bet
Market, best available odds, model probability, fair odds, vig-adjusted
market probability, probability edge, EV, confidence — then explain why the
price is mispriced.

### D. Best Asian Handicap
Best AH opportunity; explain why preferable to the corresponding 1X2 market
where applicable.

### E. Best Asian Total
Best Asian goal line; explain why preferable to the standard total.

### F. Best Low-Scoring Angle
Only if the match passes the low-scoring regime test.

### G. Best Gem
What the market is; why overlooked; what data supports it; why the current
price is mispriced; what could invalidate the edge.

### H. Markets to Avoid
Attractive-by-probability markets failing the EV test, briefly explained.

### I. Other Key Markets
Classify remaining majors as Strong Value / Value / Fair / Weak / Avoid /
Not Applicable / Insufficient Data. Never rank negative-EV markets as picks.

### J. Final Decision
1. Absolute Best Bet · 2. Best Alternative · 3. Best Asian Handicap ·
4. Best Asian Total · 5. Best Gem · 6. Strongest Avoid · 7. Overall
confidence · 8. NO BET if applicable.

### Batch Summary (loop end)
One ranked shortlist across all fixtures, ordered by risk-adjusted EV, each
entry with market, odds, EV, tier, confidence.

---

## 8. SOURCE TRANSPARENCY

Cite the sources behind important claims via the evidence chain, e.g.:
"Under 3.0 AH — Value: low combined attacking output, elevated failed-to-
score rates and conservative goal distributions support the low-total
hypothesis, while the available price provides positive EV after vig.
Confidence reduced because reserve-team lineup stability is uncertain."
Prefer this over "five sources predict X". Never claim five independent
sources support a selection unless they actually do.

---

## 9. LOOP FEEDBACK GATES

1. **Odds gate** — re-fetch between passes. Price moved against / EV
   vanished → drop or down-weight. Positive EV appeared → add.
2. **Data-quality gate** — if a low-quality category supports the pick,
   require second independent confirmation; absent it → NO BET.
3. **Memory gate** — on the second identical failure, append a guardrail note
   (failure + avoidance) to the run log, apply it once, then stop and report
   blockers rather than gaming the loop.
4. **Exit gate** — the loop ends only when (a) all fixtures have final
   decisions, (b) every recommended bet satisfies EV > 0 on the freshest
   verified price, and (c) no previously discarded positive-EV candidate was
   dropped for reasons that no longer exist.

---

## 10. FINAL QUALITY CONTROL (silent pre-ship check)

Before emitting any final answer, verify internally:

- Did I distinguish probability from value?
- Did I calculate EV?
- Did I account for bookmaker margin?
- Did I compare multiple bookmakers?
- Did I search Asian Handicap value?
- Did I search Asian Goal lines?
- Did I actively test for a low-scoring regime?
- Did I test team-goal markets?
- Did I check BTTS?
- Did I examine derivative markets?
- Did I search cross-market inconsistencies?
- Did I search for a genuine non-obvious GEM?
- Did I penalise weak reserve/youth data?
- Did I distinguish current, recent and season-long data?
- Did I avoid treating prediction websites as facts?
- Did I avoid fabricating unavailable odds?
- Did I avoid claiming CLV before closing?
- Did I allow NO BET?
- Did I rank by risk-adjusted EV rather than probability?
- Did I identify the best price actually available?
- Did I avoid recommending a bet merely because it is the least bad option?

If any answer is NO, correct the analysis before responding.