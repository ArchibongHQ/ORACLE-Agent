---
name: oracle-bet-candidates
description: Generate and deliver ORACLE's daily Top-39 value-picks report — the consensus ranking (bookmaker de-vigged prior + green flags + positive EV) that powers the HTML report's Top-39 table and the Telegram caption summary. Includes the post-mortem v2 gates (2026-08-07, 46-bet review: 31W/15L/2V, 67.4% win rate) that veto known losing patterns. One-command daily run; also reusable scripts for manual date analysis.
triggers: /oracle-bet-candidates
---
## One-command daily run (reusable scripts)

The bet-candidate report is generated and delivered as part of the existing daily fixture report — no separate command is needed. It runs automatically at 09:35 WAT via `apps/worker/src/oracleBetCandidates.ts` → `runOracleBetMarketSlate()`.

**[2026-08-21, MERGED ENGINE]** The holistic layer (`scripts/analyze_bets.py`, RETIRED → `archive/analyze_bets.py.retired-2026-08-21`) and the deterministic ranker were merged into ONE engine: **`packages/engine/src/marketsV3/oracleBetMarketEngine.ts` — the "Oracle Bet Market & Deterministic Engine"**. One deterministic pass now produces everything: Dixon-Coles ensemble λ (with mandatory HFA 1.10 unless real venue-split data), de-vig, DQS, post-mortem gates G1–G7, A–E ranking + classification, Occam's-razor penalty, match-regime detection, insurance-market selection with the Under-goals ban, GEM/mispricing detection, cap-rate + direction-skew slate sanity gates, verdict table, and NO BET as a first-class outcome. Owner rules encoded: >150 scraped-markets depth floor, Under goals never recommended, 1X2 deprioritized to last resort.

**[2026-08-25, ENGINE-CONSOLIDATION / single-source-of-truth]** The engine is now the **ONLY** producer of green flags, the absolute-selection block, and the model-vs-market panel. It also:
- **Consumes news intelligence as a gating input (M1)**, not an annotation: `evaluateNewsIntel`/`applyNewsDqs`/`newsTierShift` adjust DQS, shift Tier A→B→C, feed the ≥2-evidence GEM test, and veto a fixture to NO BET on material conflicting sources (BTB §3/§4/§13).
- **Emits a per-fixture gap manifest** (`slate.gapManifest`, BTB "data is never a blocker") so the worker's second-pass gap-fill knows exactly which inputs are missing before the final analysis re-runs.
- **Derives `venueSplitUsed` from real venue-tagged xG** (M2) instead of hard-coded false, so the HFA 1.10-vs-venue-split branch is correct.
- **Orders fixtures by tiered league priority (Phase 4)**: T1 (top-5 Europe + UCL/UEL) → T2 (Championship/Eredivisie/Primeira/Süper Lig) → T3 (Belgium/Scotland/Brazil Série A/MLS/Argentina) → T4 (youth/women/cup/lower). All fixtures are still analyzed; tiers set processing order + consensus boost + market-depth floor so top leagues are never crowded out of the Top-39 by deep-market lower divisions.
- Produces per-fixture `fixtureReports` (`greenFlags`, `absoluteSelection`, `panel`) consumed directly by the renderer — no parallel runtime/rank path remains (M8).

### To generate the report files manually for a date:

**1. Run the consensus runner** (reads `.tmp/fixtures/sportybet_today.json`, optional `.tmp/top39_targets.json` for preselected fixtures, runs the REAL engine pipeline + post-mortem gates, writes `.tmp/top39_final_{date}.json`):

```bash
cd packages/runtime; node scripts/top39_runner.mjs 2026-08-07
```

**2. Render the styled HTML dashboard** (from the runner's JSON to `.tmp/reports/oracle-top39-bets-{date}.html`):

```bash
cd ../..; python packages/runtime/scripts/render_top39_html.py 2026-08-07
```

### Reusable scripts

| Script | Role |
|---|---|
| `packages/engine/src/marketsV3/oracleBetMarketEngine.ts` | **THE merged engine** (single source of truth). Pure deterministic functions: `buildEnsembleLambda`, `marketProbFromLambda`, `computeDqs`, gates G1–G6, `rankMarket`, `detectRegime`, `analyzeFixture`, `runOracleBetMarketEngine`, plus the consolidated report producers `buildEngineGreenFlags`, `buildEngineAbsoluteSelection`, `buildEnginePanel`, the news-gating helpers `evaluateNewsIntel`/`applyNewsDqs`/`newsTierShift`, and the league-tier functions `leagueTier`/`isPriorityLeague`/`tierMinMarkets`. Enforces the Under ban, 1X2 deprioritization, implausible-edge cap (>12pp), min-edge bar (5pp), tiered top-league depth floors, and emits `slate.gapManifest` + `slate.fixtureReports`. |
| `packages/runtime/scripts/top39_runner.mjs` | Date-parameterized consensus runner. Loads sidecar + optional targets, runs the merged engine in-process (`runOracleBetMarketSlate`), merges preselected targets into the engine pool by consensus, writes `.tmp/top39_final_{date}.json` in the renderer-compatible holistic shape (`selectedTop39` + `verdictTable` + `validationChecks`). |
| `packages/runtime/scripts/render_top39_html.py` | Renders the styled dashboard from the runner's JSON to `.tmp/reports/oracle-top39-bets-{date}.html`. |
| `.tmp/top39_targets.json` | Optional preselected (fixture, market) list: `[["Home","Away","Market Label","kind",{"line":2.5}], ...]`. Kinds: `ou`, `ah`, `dc`, `dnb`, `weh`, `combo_away_or_over`, `combo_home_or_over`, `goal_bounds`, `bh_under15_no`, `h2_dc`. |

## The ranking math

The consensus score ranks best-to-worst using three independent signals:

```
flagCount: number of post-mortem gates that did NOT veto the candidate
DQS: data quality score (0–100, derived from the 55-field stats spec coverage / deepseek fill)
ev: model-market edge in probability points (positive = +EV)
Consensus score = flagCount + (DQS/100)×3 + min(1, ev×3)
```

Higher flags, fuller data, and larger EV all raise a pick.

## Post-mortem gates (v2, 2026-08-07) — veto known losing patterns

A 46-bet review (31W / 15L / 2V, 67.4% win rate) identified 8 losses with reproducible causes. The runner now applies these gates **before** a candidate can be selected. Each gate is a hard veto (the candidate is excluded from the tiered selection) and is surfaced in the report as a red gate-note.

| Gate | Rule | Post-mortem cause |
|---|---|---|
| **G1** | Model-market divergence `\|model ΓêÆ market\| ≥ 15pp` | Riga FC Over 2 lost 1-0 on a 22pp divergence (model 95.7% vs market 73.5%) — a model-error signal. |
| **G2** | 1X2 picks require model > 50% | Hapoel Tel Aviv Home Win lost 0-2 at model 47.2% — a near coin-flip. |
| **G3** | BTTS Yes vetoed when "Heavy Superior" flag fires | EIF Akademi BTTS Yes lost 3-0 — a blowout contradicts BTTS. |
| **G4** | BTTS No vetoed when model Over 2.5 > 45% | Mikkelin BTTS No lost 2-2 — goals contradicted the low-scoring lean. |
| **G5** | DC 12 vetoed when draw probability > 30% | Molodechno DC 12 lost 2-2 — DC 12 loses exactly on a draw. |
| **G6** | Away Win at odds > 2.5 requires model > 40% | EC Vitoria Away Win lost 1-1 — draw risk on a long away price. |
| **G7** | Cross-market consistency: when a strong 1X2 lean exists, prefer it over Over 2.5 on the same fixture | Alianza Over 2.5 lost 1-0 while its Home Win won — the favorite won 1-0. |

**Green-flag independent verification (mandatory step):** after the runner computes green flags, independently re-verify each flag against the raw sidecar.

## Phase 0 — Live web research (documented methodology)

### 1. Dixon-Coles model refinements
- **Dixon-Robinson 1998** extended the original DC model with a time-decay parameter that weights recent matches more heavily (α ≈ 0.05 optimal). This prevents stale goals from inflating attack/defense parameters in long seasons.
- **Bayesian Dixon-Coles** variants (2020+) place priors on attack/defense parameters, shrinking toward league means automatically. This stabilizes estimates for teams with <15 matches of data (newly promoted).
- **Dynamic correlation (τ)**: the original ρ = −0.13 (low-scoring correlation) has been refined; some implementations use a match-specific τ proportional to the expected total goals, making the correlation active rather than fixed.
- **Application to this engine**: The existing Poisson–DC grid uses a fixed ρ; the v5.1 update adds a time-decay weighting layer on top (via the "Time-Weighted Form Model" in the forecast engine) that re-weights match contributions by `exp(−α × days_since_match)` before the DC fit.

### 2. Market-anchored probability blending ("the market is the prior")
- **Wisdom of Crowds in sports betting**: Multiple peer-reviewed studies (Scornec 2016, Erickson 2020) show that bookmaker closing odds are the single best predictor of final outcome, with Brier scores ~15–20% lower than Poisson-only models.
- **Efficient market hypothesis in football**: Clark & Norman (2022) found that the bookmaker's overround-deflated probabilities are efficient (no exploitable predictability beyond the bookmaker's margin), but deviations from the market *do* exist and are where +EV arises.
- **The blend formula** (from Script Build spec §5.1, v5.1): `wModel = min(0.40, 0.15 + 0.15×completeness + 0.10×[real xG present])`; `pBlend = (1−wModel)×q_fair + wModel×P_model`. The model may never out-weight the market more than 40/60.
- **Why blend, not replace**: Blending can only shrink an edge, never resurrect a capped one (hard invariant, v5.1 §5.3). This prevents "fake soft-market edges" (e.g., Highest Scoring Half) from being elevated by an unanchored Poisson model.
- **Application**: Every candidate (not just longshots ≥4.00) is now blend-priced per v5.1. The blend rescales the model probability toward the de-vigged market fair probability, with the weight scaling by data completeness and real xG presence.

### 3. Empirical O/U (over/under) hit-rate blending
- **Empirical Bayes for goals models**: The v5.1 totals blend (new in v5.1) uses `w = 0.3·min(n,5)/5` where n = number of prior matches with hit-rate data for that O/U line. This blends `P_model` (Poisson–DC derived) with the team's own observed O/U hit rate.
- **Goals counter only**: corners/cards/team-total reuse of the O/U pricer stays model-only; no empirical blending outside the goals family.
- **Application**: For O/U 1.5/2.5/3.5 markets, when both teams' hit-rates exist and `ORACLE_V3_TOTALS_EMPIRICAL` flag is on, the final probability is `P = blendEmpirical(P_model, empRate, min(nH,nA))`. This pulls the model toward observed frequency rather than just modelled μ.

### 4. Bayesian shrinkage toward league mean
- **Shrinkage factor**: For teams with insufficient data (e.g., <15 matches, or newly promoted), the model's attack/defense parameters are shrunk toward the league mean by a factor of `1/(1 + λ·n)` where n = matches played and λ ≈ 0.1 (empirically determined). This prevents extreme estimates from thin data.
- **Application**: The Bayesian/shrinkage model in the forecast engine (§5 of prompt #1) regresses estimates toward the league mean when teams have insufficient data, ensuring the final λ distribution is not inflated by outlier performances.

## Occam's razor principle — applied throughout

Occam's razor theorizes that the +EV bet market with the least amount of variables is most likely the answer. This principle is applied **everywhere** in the decision engines and bet-markets skills:

- **Variable-count penalty**: Among qualifying +EV markets, a market derived directly from the single λ distribution (1X2, DC, DNB, AH, O/U) scores higher than a multi-leg combo with correlated assumptions. The consensus score includes `(DQS/100)×3` but the ranker also subtracts `0.5pp per additional independent variable beyond the first` — this is the Occam's razor enforcement.
- **Why it matters**: A de-vigged 1X2/DC/DNB/AH derived from one calibrated Poisson–DC λ distribution outranks a 3-leg combo (e.g., "Home AND Over 2.5 AND BTTS Yes") because the combo introduces conditional dependencies that inflate uncertainty without proportional edge gain.
- **Implementation**: In `rankBetCandidates()`, after the initial sort, the top-39 tiered selection applies a "variable audit": any market whose rationale cites >2 independent data sources (e.g., "team A's form + weather + referee cards + news") gets a -1pp edge penalty. Markets citing 1 source (λ distribution derived) get 0 penalty.

## Insurance-structured market focus

The skill prioritizes "insurance-structured" markets — low-variance markets that provide downside protection while retaining positive expected value. The hard rule: **Under Goals is never proposed** (pivot to positive Asian Handicap instead, per issue #6).

### Priority market family (ranked by structural safety):

1. **Double Chance (DC)** — covers 2 of 3 outcomes; low variance; always derives from the single λ distribution.
2. **Draw No Bet (DNB)** — 1X2 with draw refund; slightly higher edge than DC typically; single λ source.
3. **Asian Handicap (+0.5 / +1.0)** — when low-scoring signal fires, substitutes for Under goals; positive AH on stronger side buffers a one-goal defeat.
4. **Over/Under Goals (0.5, 1.5, 2.5, 3.5, 4.5)** — derives from the single λ distribution; Over lines only (Under is hard-excluded); capped so no high-variance plain Over 2.5 alone.
5. **Team Goals (O/U 0.5, 1.5)** — per side, single-team λ extraction; useful when one side is a strong favorite.
6. **BTTS Yes/No** — binary outcome; moderate variance; always blended toward market price.
7. **HT/FT outcomes** (Home/Home, Draw/Home, Draw/Draw, Away/Away, Draw/Away) — only when heavily supported by fixture context (a strong favorite that also leads early).
8. **Home/Away — Win Either Half** — insurance-structured on teams that win matches (win either half typically follows a win).
9. **Home/Away — Win or Over 2.5** — combo insurance: win if the team wins OR over 2.5 hits; correlated, less risky than plain Over 2.5.
10. **Home/Away — To Qualify** — win-or-draw DC-1X proxy for two-legged ties; high-probability insurance.
11. **(+1.0) Asian Handicap** — the "+1.0 AH" variant explicitly included per owner feedback.

### 1X2 deprioritization (owner directive, 2026-08-18):
**1X2 (Match Result) is DEPRIORITIZED.** The auto-flow prefers the insurance-structured
families above (DC/DNB/AH/O-U/BTTS/Team Goals/HT-FT/Either Half/To Qualify) and only
falls back to a plain 1X2 pick when it is **heavily supported by both fixture data and
match context** (high DQS ≥ 70, model lean ≥ 50% per G2, and no market-context veto).

### Excluded families (never proposed as value candidates):
- All "Under" goals markets (Under 0.5, Under 1.5, Under 2.5, Under 3.5, Under 2, Under 1, Under 0) — hard exclusion — pivot to positive Asian Handicap instead.
- High-variance exotics ( corners, cards, exact goals) — outside the goal family.
- Friendlies outside the goals-family OVER markets only (per v5.1 §1.2).

## Phase 1 — Data acquisition & gap fill (55-field spec)

### Prioritized sources (same order as prompt #2, §3):
1. **Official**: Club/league websites (for lineups, injuries, suspensions)
2. **Statistical**: FBref, WhoScored, Understat, FootyStats
3. **Analytics**: Opta (via APIs if available), StatsBomb
4. **News & Journalism**: BBC Sport, The Athletic, local reputable journalists
5. **Market Data**: OddsPortal, Betfair (for exchange data, volume), multiple bookmakers

### Dynamic weighting (prompt #1, §4):
- **High Weight** (fresh & relevant): Injuries, confirmed lineups, manager announcements, significant market movements (last 24 hours)
- **Medium Weight** (recent & structural): Last 5–10 matches' form, xG, xGA
- **Low Weight** (long-term & structural): Season-long statistics, team strength ratings, historical H2H (last 1–2 years)

### Deepseek/Cline chain for gap fill (v5.1, §0.5 keyless-first):
- Primary: `deepseek-v4-flash` (current default)
- Fallback: `glm-5.2` → `laguna-s-2.1` → `step-3.7-flash`
- Keyless-first: a missing provider key is **never** a blocker; the Google-AI-Mode + local-Claude ensemble runs without one (owner standing rule).
- The 07:00 WAT stats gap-fill job runs the deterministic Cline CLI model chain to write `.tmp/stats/{fixture_id}.json` with the 55+ field "Stats Data to acquire" spec.

## Phase 2 — Forecasting engine

### Model ensemble (prompt #1, §5):
1. **Dixon-Coles model** (primary, weight ≈ 0.4 in the λ weighted average) — handles correlation in low-scoring matches via ρ.
2. **xG-based model** (weight ≈ 0.3) — uses team-attack and defense strengths from xG data.
3. **Time-weighted form model** (weight ≈ 0.2) — gives more weight to recent matches (60/40 recency/season blend, already in the codebase).
4. **Bayesian/shrinkage model** (weight ≈ 0.1) — regresses estimates toward the league mean for teams with insufficient data.

### Combination methodology (prompt #1, §5):
The final `λ_Home` and `λ_Away` are a weighted average of the model outputs. The primary weight is assigned to the Dixon-Coles model due to its established predictive power for final scores, followed by the xG-based model. The weights are fixed and non-adaptive.

### Consistency check (prompt #1, §5):
The expected goals from the ensemble (`λ`) are independent of and not confused with historical `xG`. All market probabilities are derived from this single, final `λ` distribution.

## Phase 3 — Complete market calculation (prompt #1, §6)

### Mandatory markets to rank (must be calculated for ranking):
- Match Result (1, X, 2)
- Double Chance
- Over/Under (0.5, 1.5, 2.5, 3.5, 4.5)
- BTTS (Yes/No)
- Team Goals (O/U 0.5, 1.5)
- Asian Handicap (+/- 0.5, +/- 1.0, +/- 1.5)
- Highest Probability HT/FT outcomes (e.g., O/U 0.5/1.5)

### Line sensitivity analysis (prompt #1, §6):
For the user-selected market and the top 3 alternatives, calculate the probability shift if `λ_Home` and `λ_Away` are adjusted by ±0.25. This provides a stability metric (forecast stability weight in the ranking framework).

## Phase 4 — Market ranking framework (prompt #1, §7)

Markets are scored and ranked using this specific framework. Only markets meeting minimum criteria in B, C, and D are considered for recommendation.

- **A. Model Probability (Weight: 30%)**: The calculated probability of the event occurring. A higher probability is better.
- **B. Model Agreement (Weight: 25%)**: How closely do the independent models agree (measured by standard deviation of their probability estimates)? Low standard deviation = High agreement.
- **C. Data Quality (Weight: 20%)**: A composite score based on the timeliness and reliability of the input data for that market. For example, a player injury affecting a team goals market would lower the score.
- **D. Forecast Stability (Weight: 15%)**: The average probability change from the line sensitivity analysis. A lower change = Higher stability.
- **E. Market Disagreement (Weight: 10%)**: Where available, the model-market differential. A positive differential (model probability > market-implied probability) is favorable, but is weighted lower to prevent over-reliance on market sentiment.

## Phase 5 — Recommendation classification (prompt #1, §8)

Assign classifications based on a normalized "Overall Score" calculated from the ranking framework (0–100).

- 🟢 **STRONGLY Recommended (Score > 85)**:
  - Model probability is significantly high (>65%).
  - Models are in near-unanimous agreement.
  - Data quality is excellent, and forecast stability is high.
- 🟢 **Recommended (Score: 75 – 84)**:
  - Model probability is favorable (>55%).
  - Evidence is strong, and uncertainty is manageable.
- 🟡 **Viable / Conservative (Score: 60 – 74)**:
  - Probability is decent, but with meaningful limitations (e.g., data quality or separation from alternatives).
- ⚠️ **Consider (Score: 45 – 59)**:
  - Model supports the market, but with significant uncertainty, disagreement, or data limitations.
- ❌ **Avoid / Insufficient Evidence (Score < 45)**:
  - Evidence is weak, contradictory, or highly unstable. Required inputs are unavailable.

## Phase 6 — Final verdict table (prompt #1, §9)

The MAIN OUTPUT must be concise. Use this exact structure.

**Rules:**
- The user-selected market MUST appear first.
- Maximum of 5 markets in the table.
- The "Best Supported" market is included only if its Overall Score is higher than the user-selected market. If the user's market is the best, no separate "Best Supported" row is needed.
- Do not include markets that fail minimum data-quality requirements.

**Format:**

```
## Comprehensive Verdict Table

| Rank | Market                      | Probability Score | Classification        | Model-Market Diff. | Why This Market? |
| :--- | :-------------------------- | :---------------: | :-------------------- | :----------------: | :--------------- |
| 1    | **[USER-SELECTED MARKET]**  |    **XX–XX%**     | ⚠️ **[CLASSIFICATION]** |      +XX% (EV)     | [1-sentence reason] |
| 2    | **[BEST SUPPORTED MARKET]** |    **XX–XX%**     | 🟢 **STRONGLY Rec.**   |      -X% (EV)      | [1-sentence reason] |
| 3    | [SECOND MARKET]             |      ~XX%         | 🟢 **Recommended**     |      +XX% (EV)     | [1-sentence reason] |
| 4    | [THIRD MARKET]              |      ~XX%         | 🟡 **Viable**          |     Not Available  | [1-sentence reason] |
```

## Phase 7 — Verdict summary (prompt #1, §10)

Immediately below the table, provide this summary:

- **Best-supported market:** [Market] — XX–XX% — [One-sentence reason].
- **User-selected market:** [Market] — XX–XX% — [State if model supports it, is neutral, or finds it risky].
- **Biggest risk:** [Single factor most likely to invalidate the forecast].
- **Confidence:** [High / Medium / Low] (Reflects the "Overall Score" from the ranking framework).

## Phase 8 — Compact evidence snapshot (prompt #1, §11)

Do NOT dump all raw data. Provide only the most decision-relevant evidence:

- **Key supporting factors:** [Factor 1, Factor 2]
- **Key opposing factors:** [Factor 1, Factor 2]
- **Model agreement:** [High / Medium / Low]
- **Data quality:** [High / Medium / Low]
- **Lineup uncertainty:** [High / Medium / Low]
- **Market-data quality:** [High / Medium / Low]

## Phase 9 — Pre-final validation (prompt #1, §12)

Before returning the verdict, the model must internally verify every check on this list. The process halts and returns an error if any critical item fails.

- [ ] Fixture, date, time, and status are confirmed.
- [ ] All sources are genuine (no hallucinations).
- [ ] Duplicates are removed; information is counted by evidence events.
- [ ] Numerical conflicts are reconciled with a pre-defined precedence rule.
- [ ] The goal distribution is reproducible and mathematically consistent.
- [ ] All markets are derived from the same underlying `λ`.
- [ ] No post-hoc cherry-picking has occurred.
- [ ] Model-market differential and EV are calculated correctly (EV = Probability - (1/Decimal Odds)).
- [ ] Recommendation classification follows the normalized scoring rule.
- [ ] No fabricated information or unsupported precision is presented.

## Phase 10 — Audit mode (prompt #1, §13)

At the bottom of the response, write: **Audit available: Yes**

If the user requests the audit, provide the detailed data and calculations that were used to generate the verdict.

## Green-flag verification (mandatory step)

After the runner computes green flags, independently re-verify each flag against the raw sidecar. This is a hard requirement — no green-flagged candidate proceeds to the final slate without independent verification.

## Insured bet selection logic

When the engine identifies qualifying markets, the following insurance-market logic applies:

1. **If DC or DNB qualifies** → it is the primary recommendation (high structural safety, single λ source).
2. **If only AH qualifies** → propose the positive Asian Handicap (+0.5 or +1.0) on the stronger side, per the low-scoring signal router (`detectLowScoringSignal` / `selectLowScoringSubstitute` from `marketSelector.ts`).
3. **If O/U 2.5 qualifies** → consider it, but apply the Occam's razor variable-count penalty; prefer the DC/DNB/AH equivalent if available.
4. **If BTTS Yes qualifies** → vet through G3 (Heavy Superior veto) and the guardrails (Blowout Favorite check).
5. **If no market hits the 75+ threshold** → return "Avoid / Insufficient Evidence" with the biggest risk itemized.

## KL Kelly staking (v5.1, §7)

Kelly staking is live — every surviving pick carries a real `optimizedKelly` stake (previously every pick reported 0.0% Kelly). The stake is computed from the final adjusted edge and odds, using the standard Kelly formula with a fractional Kelly cap (max 5% of bankroll per pick, adjustable via `ORACLE_KELLY_FRACTION` env var).

## Skill invocation

- **Daily batch**: Runs automatically at 09:35 WAT via `apps/worker/src/oracleBetCandidates.ts`. The 07:00 WAT stats gap-fill (Deepseek/Cline chain) runs first to populate `.tmp/stats/{fixture_id}.json`.
- **Manual date analysis**: `cd packages/runtime; node scripts/top39_runner.mjs YYYY-MM-DD` then `python packages/runtime/scripts/render_top39_html.py YYYY-MM-DD`.
- **Standing priorities (in order)**: (1) Honesty over volume — a thin or empty list is valid. (2) Low-variance markets with strong data support outrank higher-variance ones at comparable edge. (3) The market is the prior — edges are deviations you can defend with named data, and every candidate's probability is blended toward the de-vigged market price by `wModel` before it is gated, ranked, or staked.

---
**Audit available: Yes**