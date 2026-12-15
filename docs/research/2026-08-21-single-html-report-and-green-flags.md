# Research Brief, Engine-Integrated Green Flags & Single-File HTML Report (2026-08-21)

Scope: upgrade `reportPatterns.ts` (green-flag derivation) and `fixtureWorkbook.ts`
(`renderFixturesMarketsPage` / `renderFixturesWorkbook`) to 2025/2026 standards, and
consolidate Telegram delivery to ONE daily HTML file (no .xlsx sends).

## 1. Pattern / flag math (green-flag derivation)

- **Empirical-Bayes shrinkage for venue splits** (Efron; Robinson, *Introduction to
  Empirical Bayes: Examples from Baseball Statistics*): a team's venue-split goal rate
  `r = g/n` must be shrunk toward the league mean before comparison:
  `r_shrunk = (g + k·μ) / (n + k)` with `k ≈ 5 to 10` pseudo-matches. Raw splits on
  n < 10 produce the "venue-split mismatch" false positives the current chips emit.
  → Apply in `buildReportPatternInput` before any net-gap computation.
- **Dixon-Coles time decay** (Dixon & Coles 1997, §4; Dixon-Robinson 1998): weight
  match contributions by `exp(−α·days)` with α ≈ 0.05 (half-life ≈ 14 days) when
  blending last-5 form into the engine λ. The engine already applies a 60/40
  recency/season blend; chips should cite the engine's blended μ, not raw last-5.
- **Matchup adjustment**: expected total for a fixture = attack(home)×defence(away)
  normalized by league mean (already the engine's `buildEnsembleLambda` step 1).
  Green flags must reuse that λ rather than recomputing from averages.
- **Draw inflation**: de-vigged draw probability ≥ 32% is the standard draw-heavy
  threshold (consistent with engine gate G5's 30% veto line); chips should surface
  it as a first-class regime signal.

## 2. Data-dense single-file HTML dashboards (2025/2026 standards)

- **Progressive disclosure**: `<details>/<summary>` per fixture card (the sample page's
  pattern) keeps initial paint cheap even at thousands of rows; add `Expand/Collapse all`
  controls (sample already does).
- **Dark mode**: `color-scheme: light dark` + `light-dark()` CSS function (MDN,
  Baseline 2024), no duplicate stylesheets, respects user preference automatically.
- **Rendering performance for huge pages** (web.dev/rendering-performance): use
  `content-visibility: auto` + `contain-intrinsic-size` on offscreen fixture cards so
  the browser skips layout/paint for collapsed cards; avoid per-row JS.
- **File size**: the 2026-08-18 sample is 14.7 MB, above Telegram's comfort zone and
  slow to open. Controls: cap scraped-market rows per card (e.g., top 12 by relevance),
  emit markets as compact tables, chunk the file write (avoid one multi-MB JS string
  concat), target ≤ 3 to 4 MB total.
- **Print fidelity**: `@media print` rules (expand all details, hide controls) so the
  owner can archive PDFs.

## 3. Honest model-vs-market display

- Every model claim carries an evidence label: **market-confirmed** (a scraped outcome
  exists and agrees) vs **model-derived** (no matching scraped outcome, the sample's
  "⚠ Not found in this fixture's N scraped markets" pattern). This is the repo's
  existing `matchMarketEvidence` convention; extend it to all new chips.
- Show model% vs market% side-by-side (sample's `tp-prob` "51.1% vs 47.2%" pattern)
  and EV with sign coloring.

## 4. Delivery consolidation

- Telegram: exactly ONE `sendTelegramDocument` per day, the consolidated HTML.
- `.xlsx` workbooks remain local-only artifacts (LLM feed / debug), never sent.
- Remove send calls in `dailyAcquisition.ts` (5 sites) and `goalsV3Pipeline.ts` (1 site);
  keep the file writes.

## Sources
- Dixon & Coles (1997), *Modelling Association Football Scores*; Dixon-Robinson (1998) time-decay extension.
- Efron, *Large-Scale Inference*; Robinson, varianceexplained.org empirical-Bayes series.
- MDN: CSS containment (`contain`, `content-visibility`), `color-scheme` / `light-dark()` (Baseline 2024).
- web.dev/rendering-performance (verified reachable 2026-08-21).