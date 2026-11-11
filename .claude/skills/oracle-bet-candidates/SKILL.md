---
name: oracle-bet-candidates
description: (Engine replaced 2026-10-29 by tools/hfpts_selection_engine.py - see workflows/hfpts_engine.md; the text below describes the DEPRECATED fallback engine.) Generate and deliver ORACLE's daily picks board under the allowed-markets method (METHOD_VERSION 2026-10-15.1). Only 17 market families are analysed and picked (goals, BTTS, corners, Under 3.5/4.5, Both Halves Under 1.5 No); every fixture is analysed, each market is checked by its own SOP screens, and the live Opus 5.5 review is veto-only. Seven slips, each a maximum and never padded - Elite / Bankers, Top best 39, BTTS/GG, Goals, Corners, Morning kickoffs, Evening kickoffs. No odds gates - legs book at whatever live price SportyBet shows (only exception - Over 1.5, Home Over 0.5 and Away Over 0.5 are picked only above 1.25). The 13 older slips, the Under-to-Asian-Handicap pivot, the 6-code and 5-slip (2026-10-09) layouts and the older odds bands are history.
triggers: /oracle-bet-candidates
---
**Deprecated file.** The whole of this file describes the deprecated fallback engine (`tools/oracle_engine`), not the live one. The live engine is `tools/hfpts_selection_engine.py`, documented in `workflows/hfpts_engine.md`. The live reviewer is Claude Sonnet (the Sonnet verifier), not Opus; any "Opus" or "seven slips" text below is history.

## Read this first — engine replaced 2026-10-29 (HFPTS)

The daily board is now chosen by `tools/hfpts_selection_engine.py` (the Highest Frequency Patterns, Trends and Signals Selection Engine). Maths: `.claude/skills/highest-frequency-patterns-trends-signals/SKILL.md`. SOP and flags: `workflows/hfpts_engine.md`. Output contract: `docs/method/HFPTS_ENGINE.md`. Owner decisions: the "Opus analyst" is now the **Sonnet verifier** (`claude-sonnet-5-5`, verdicts KEEP / MODIFY / REMOVE, on by default via `ORACLE_ANALYST` (corrected 2026-11-08), never overturns a deterministic hard REMOVE); **Top best 39 is now Top best 40** (key `TOP39`, 40 legs, exempt from the per-fixture slip cap); each bookable slip has a Core code (`<KIND>_CORE`) next to its Full code. Rollback: `ORACLE_ENGINE=python` + `ORACLE_VERIFIER=on`, restart `OracleWorker`.

Everything from the next heading down (the 17-family allowed-markets list, the Opus 5.5 veto-only review, Top best 39) is the method of the **DEPRECATED Python engine** (`tools/oracle_engine/`). It still runs when the fallback fires or `ORACLE_ENGINE=python`.

## Read this first — DEPRECATED engine method (METHOD_VERSION 2026-10-15.1: allowed markets + seven slips, no price gates)

The live selection is the directive method with an allowed-market list (`ORACLE_SELECTION_MODE=directive`, the default; `legacy` is the rollback). Spec: `docs/method/ORACLE_METHOD.md` §23. Every number: `contract/method_params.json` (`allowed_markets`, `slips7`). Engine: Python in `tools/oracle_engine/` (module table in the `oracle-engine` skill, §1c).

1. **Only 17 market families are analysed, picked and reported.** Over 1.5; Asian Over 2; Over 2.5; Asian Over 3; Under 3.5; Under 4.5; Home Over 0.5; Away Over 0.5; Home Over 1.5; Away Over 1.5; Home or Over 2.5; Away or Over 2.5; Both Halves Under 1.5 – No; BTTS/GG (Yes); Total Corners Over; Home Corners Over; Away Corners Over. Goal Bounds twins are booked when they pay more (2-5+ for Over 1.5, 3-5+ for Over 2.5, team 1-3+ for team Over 0.5, team 2-3+ for team Over 1.5). Everything else (1X2, double chance, draw-no-bet, Asian Handicap, halves, the rest) is out of the live universe. Under 3.5 and Under 4.5 now ship; they were wrongly dropped at booking before.
2. **How a pick is chosen.** Every scraped fixture is analysed. Each market must pass its own SOP screens (per-market checklist rules such as low scoring, form, consistency, game state). A market is also a green-flag candidate: an independent data family (season, last 5, head-to-head, real xG, table, corners) rating it at least 2 points above the bookmaker's **fair price** (price with margin removed). STRONG = at least 3 green families, or at least 2 with every applicable one green, and none opposing. SUPPORTED = every applicable family green, not STRONG. Edge (our probability minus fair) must be at least 3 points and the gap to fair at most 15 points. Model probability (`p_vote`) must be at least 50%.
3. **Pick floor.** Over 1.5, Home Over 0.5 and Away Over 0.5 are picked only when their analysed price is strictly above 1.25. No other price floor or ceiling exists anywhere.
4. **Ranking (no odds in the key).** STRONG before SUPPORTED, then most green families, then highest green share, then biggest edge (`p_vote` minus fair), then highest `p_vote`.
5. **Totals rule.** A fixture never carries both an Over and an Under total leg. The side whose best candidate ranks higher wins.
6. **Seven slips replace the old thirteen.** Each is a maximum, never padded; one leg per fixture per slip; no per-market-type cap. In order: **Elite / Bankers** (max 15: no youth, women, reserve or cup fixtures; `p_vote` at least 0.70; edge at least 0.05; every evidence group green; not downgraded by the analyst); **Top best 39** (the single-pick board, max 39); **BTTS/GG** (max 39); **Goals** (max 39; cup fixtures excluded); **Corners** (max 39); **Morning kickoffs** (10:00–14:00 UTC); **Evening kickoffs** (14:00 UTC onward). Kickoffs before 10:00 UTC appear only in the other slips.
7. **No odds gates anywhere.** No price window, no slip price bands, no drift drop. Legs book at whatever live price SportyBet shows. Booking still drops non-price problems: kickoff under 10 minutes away, market not offered, suspended or unmappable, wrong market bound, not submitted. A leg whose live price cannot be fetched is kept.
8. **Live Opus 5.5 review (analyst-v3)** is on by default and is veto-only: each leg gets KEEP, DOWNGRADE or VETO with cited stats. DOWNGRADE only removes a leg from Elite; VETO removes it. It never adds a leg or changes a number, and an outage passes through as KEEP. `ORACLE_ANALYST=off` disables it.
9. **Before booking**: the independent verifier (`tools/oracle_verify`) re-derives every pick from raw data. The booking step (`packages/runtime/src/reprice.ts`) applies only the non-price checks in item 7.
10. **Settle** the previous day with `python tools/settle_daily.py --method <method_file> --recorded-results <results.json> [--dry-run]`. The tally panel shows Brier score and log-loss against the market price (Brier skill above 0 means ORACLE beat the market), claimed vs realised edge, per-family hit rates ("too few" below 20 settled bets), and per-slip results.

Anything below labelled **History** (and the older Phase 0–10, insured-selection and staking sections) describes earlier legacy paths. It is kept for reference, not as current behaviour.

## History — rules before 2026-10-15 (superseded; kept for reference)

Three facts that were correct until 2026-10-09 (owner rulings R1–R5,
`docs/PIPELINE_MAP.md` §3b; rulings in `handoff.md` §0a):

1. **39 is a MAXIMUM, never a quota.** Fewer is allowed, **0 is allowed** (a
   NO-BET day). Nothing is ever added to reach it. The old `SLATE_CEILING = 50`
   is superseded — the live value is `39` (`outputs.ts` `SLATE_CEILING`,
   `top39Pipeline.ts` `BOARD_MAX_PICKS`, `selectionV3.ts`
   `S4_BOARD_CEILING`). Three separate constants carry the same number on
   purpose; all three are 39.
2. **Exactly 6 booking codes**: R2's four — **Full Board** (≤39), **Goals
   Only**, **DC Only** (full-time 1X/12/X2), **ACCA Builder** (top 5 by EV) —
   plus **Supported** (§4.3a: green-flag rows with no price edge, stake 0%) and
   **Lean** (Phase 6, owner decision 2026-10-05: near-zero-EV rows, −1.5% ≤ EV
   < 0 with C ≥ 2, booked at 0% stake for review, never to bet). The three
   singles and the two 4-leg builders are deleted. All six travel in the
   Telegram caption (≤1024 chars) beside the HTML. A code with no qualifying
   legs is **omitted with a stated reason, never padded**. No code may hold
   more than 60% of legs on one direction (concentration cap, owner-approved).
3. **Selection Policy v3 replaced the old selection** — two tracks (Value,
   Banker) with explicit parameters, an Under→AH handicap pivot, and a
   forbidden-padding rule. A board at exactly 39 three days running is treated as
   a smell, not a success.

## One-command daily run (reusable scripts)

The bet-candidate report is generated and delivered as part of the existing daily fixture report — no separate command is needed. It runs automatically at 09:35 WAT via `apps/worker/src/unifiedBatch.ts` → `runOracleBetCandidatesBatch()` (`apps/worker/src/oracleBetCandidates.ts` → `runOracleBetMarketSlate()`); the same slate is built by `runTop39Pipeline` on the delivery path (`apps/worker/src/dailyAcquisition.ts:308`).

**[2026-10-02, SELECTION & DELIVERY OVERHAUL]** The overhaul replaced the selection path and the delivery shape end to end. What an agent must know before reading a board or changing a number:

- **`packages/engine/src/marketsV3/selectionV3.ts`** is now the selection policy. Two tracks — **Value** (odds 1.15–3.5, p ≥ 0.50, edge ≥ +1.5pp over the de-vigged fair, ≥2 corroborating sources, market margin ≤12%) and **Banker** (odds 1.15–1.45, p ≥ 0.78, edge ≥ +1.0pp, ≥3 corroborations, margin ≤10%) — replace the old fixed 2pp bar / 1.19 floor / SEAT-CARRY waivers. Rank key is `EV_ship × (1 + 0.05·C)`, Value ahead of Banker at an equal key.
- **An Under signal pivots to the full Asian Handicap ladder (−1.5…+1.5, only lines actually offered)** for the side favoured by BOTH the green-flag tally and the 10-component strength score (disagreement → no pivot). Unders never ship, but the Under is not simply vetoed to nothing — the pivot fires and its legs are priced and gated like any other.
- **An unmeasurable market margin is flagged, not vetoed** (`MARGIN_UNKNOWN_FAILS_CLOSED = false`). DC/DNB rows quote one side of an outcome space whose partner price is never resolved, so their overround is not derivable — refusing those is what made every low-variance family structurally ineligible (384 of 392 golden candidates).
- **`packages/engine/src/marketsV3/nullMap.ts`** is the absent-field census. It must be handed the **sidecar** object (`fx.rawScraped`), not the adapter's typed projection — the projection renames 3 stat blocks and drops 3 more, so reading sidecar names off it reported fields the feed delivers ~95% of the time as missing on *every* fixture. Absence is a map, not corruption and not a gap in the board.
- **`pnpm replay:golden`** replays the whole selection path against the frozen 2026-10-02 capture (224 events, clock pinned at 08:57Z) — no network, no booking, no Telegram. `python -m pytest tools/test_golden_acceptance.py -q` scores the result against the independent reference model committed with the plan. Any claim that a selection change "improves the board" should be measured here, not asserted; before the harness existed every such claim was unfalsifiable.

### The de-vig partner rule (silent when broken)

The edge is always `model probability − the DE-VIGGED fair`. Three ways to get that wrong, all of which look like ordinary output:

- **The partner is the other side of the SAME market.** Two-way pairs come from the canonical table `CATALOGUE_COMPLEMENT` (`packages/engine/src/marketsV3/oracleBetMarketEngine.ts:4575`) — `over25`↔`under25`, `ah_home_plus05`↔`ah_away_minus05`. Never hand-pair. Pairing `ah_home_plus05` (= 1X) with `ah_away_plus05` (= X2) — both cover the draw, so not complementary — manufactured a 38.3% margin on a book that charges 6.9%.
- **A Double Chance trio sums to 2, not 1**, because each outcome is covered twice. Booksum `Σinv/2`, fair `2·invᵢ/Σinv`, margin `Σinv/2 − 1`. **Not** `(Σinv−1)/2`, which halves the overround: a real 6.8% margin read as **56.8%**, and every DC row was then refused by the 12%/10% margin bar for a phantom reason.
- **Typed odds must be coerced to NUMBERS at the sidecar boundary.** SportyBet returns prices as JSON **strings** and the scraper stores them verbatim; a consumer that accepts only `typeof v === "number"` maps every typed odds block to `undefined` and every de-vig branch silently falls back to the **raw implied** probability `1/odds`. 25 of 27 golden rows priced their edge that way. Coerce at the boundary (`packages/runtime/src/oracleBetMarketSlate.ts`'s `num()`).

**How to read a number**: a row with a **push** leg (DNB, whole-line AH) is not comparable to one without. `ev = p·odds − 1` overstates a push-capable row by exactly `p_push·(odds−1)`; one DNB leg shipped as the board's best row at a claimed +9.5% when the push-aware figure was **−21.4%**. The tell for a wrong partner or a wrong booksum is a margin far outside the book's real range — cross-check any two-way fair against a *different market expressing the same claim* ("AH Home +0.5" is DC 1X).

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

Current (directive method, 2026-10-15.1):

| Script | Role |
|---|---|
| `python -m tools.oracle_engine run --date YYYY-MM-DD --sidecar <path> --now <ISO> --out <dir> --analyst off [--profile reference]` | Builds the directive board (`method_<date>.json`), including `noBetFixtures`. |
| `python -m tools.oracle_verify --slate <out>/method_<date>.json --sidecar <path> --now <ISO> --profile normative --out <out>/verify_<date>.json` | Independent re-derivation and safety checks. Exit 0 only on `ALL CHECKS PASS`. |
| `python -m tools.oracle_verify derive ...` | Re-derives picks from the raw sidecar alone (no engine output needed). |
| `python tools/settle_daily.py --method <method_file> ...` | Settles the board and feeds the tally panel. |

Legacy path (TS, rollback only, pre-2026-10-09; the 6-code table below is history):

| Script | Role |
|---|---|
| `packages/engine/src/marketsV3/oracleBetMarketEngine.ts` | **THE merged engine** (single source of truth). Pure deterministic functions: `buildEnsembleLambda`, `marketProbFromLambda`, `computeDqs`, gates G1–G6, `rankMarket`, `detectRegime`, `analyzeFixture`, `runOracleBetMarketEngine`, plus the consolidated report producers `buildEngineGreenFlags`, `buildEngineAbsoluteSelection`, `buildEnginePanel`, the news-gating helpers `evaluateNewsIntel`/`applyNewsDqs`/`newsTierShift`, and the league-tier functions `leagueTier`/`isPriorityLeague`/`tierMinMarkets`. Enforces the Under ban, 1X2 deprioritization, implausible-edge cap (>12pp), min-edge bar (5pp), tiered top-league depth floors, and emits `slate.gapManifest` + `slate.fixtureReports`. Also owns `CATALOGUE_COMPLEMENT` (the de-vig partner table) and `marginOfMarket` (the per-market margin). |
| `packages/engine/src/marketsV3/selectionV3.ts` | **Selection Policy v3** — the current selection: Value/Banker tracks, margin-aware equivalent-expression substitution, the Under→AH pivot, `S4_BOARD_CEILING = 39` never padded, kickoff lead time, v3 staking. `ORACLE_SELECTION_V3 = off\|shadow\|on`, default `on`. Every owner decision is one exported constant. |
| `packages/engine/src/marketsV3/nullMap.ts` | Absent-field census + deep-line tail guard. Reads the sidecar object, not the adapter's typed projection. |
| `packages/engine/src/core/` (`devig.ts`, `grid.ts`, `index.ts`) | The shared probability core: de-vig (power / Shin / proportional), the Dixon & Coles grid, and the market-anchored `blendProbability`. Mirrored by `tools/oracle_engine/core.py`; parity pinned from both sides off one committed fixture file. |
| `packages/runtime/src/slipPolicy.ts` | **The 6 booking codes** — `buildBookingCodes(boardRows)` returns Full Board (≤39), Goals Only, DC Only, ACCA Builder (≤5 legs, ≤2 per league family, ≥+2% EV at ≥1.20, ≥3 qualifying or omitted-with-reason), Supported (stake 0%), Lean (near-zero-EV watchlist, stake 0%, ≥3 legs or omitted). No Under leg, no tail-guarded or kicked-off leg; 60%-per-direction cap per code. Live re-price (`reprice.ts`, `ORACLE_REPRICE` default on) drops rows whose live EV falls below the track floor, keeps rows on fetch failure. `ORACLE_SLIP_POLICY`, default `on`. |
| `packages/runtime/src/deliveryCaption.ts` | Builds the delivery caption as a pure function — all six codes beside the HTML, ≤1024 chars, dropping optional parts (never the codes) until it fits. `apps/worker/src/captionCodes.ts` merges the booked code strings back in afterwards. |
| `packages/runtime/src/goldenReplay.ts` + `scripts/replay_golden.mjs` | The frozen 2026-10-02 capture + offline replay. `pnpm replay:golden` → `.tmp/replay/{date}/` (board, slips, summary, baseline). Nothing is booked or sent. |
| `packages/runtime/scripts/top39_runner.mjs` | Date-parameterized consensus runner (manual path). Loads sidecar + optional targets, runs the merged engine in-process (`runOracleBetMarketSlate`), merges preselected targets into the engine pool by consensus, writes `.tmp/top39_final_{date}.json` in the renderer-compatible holistic shape (`selectedTop39` + `verdictTable` + `validationChecks`). |
| `packages/runtime/scripts/render_top39_html.py` | Renders the styled dashboard from the runner's JSON to `.tmp/reports/oracle-top39-bets-{date}.html`. |
| `tools/test_golden_acceptance.py` | The acceptance oracle — scores a replay board against the independent reference model committed in `docs/evidence/golden/2026-10-02/`. Run it before claiming a selection change is an improvement. |
| `.tmp/top39_targets.json` | Optional preselected (fixture, market) list: `[["Home","Away","Market Label","kind",{"line":2.5}], ...]`. Kinds: `ou`, `ah`, `dc`, `dnb`, `weh`, `combo_away_or_over`, `combo_home_or_over`, `goal_bounds`, `bh_under15_no`, `h2_dc`. |

## History: the legacy consensus score (retired for the directive method)

The directive method ranks by green-flag count first, then agreement share, league priority, edge, probability and data quality (`ORACLE_METHOD.md` §9.3). The score below belongs to the legacy path only.

The legacy consensus score ranks best-to-worst using three independent signals:

```
flagCount: number of post-mortem gates that did NOT veto the candidate
DQS: data quality score (0–100, derived from the 55-field stats spec coverage / deepseek fill)
ev: model-market edge in probability points (positive = +EV)
Consensus score = flagCount + (DQS/100)×3 + min(1, ev×3)
```

Higher flags, fuller data, and larger EV all raise a pick.

## History: post-mortem gates v2 (2026-08-07) — legacy path only

The directive method does not apply these gates; its own gates are in `ORACLE_METHOD.md` §7.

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
- **Implementation**: `rankBetCandidates()` is **retired** — the deterministic
  ranker was merged into `oracleBetMarketEngine.ts` and that path was removed.
  The variable audit now lives in `occamPenaltyFor(sourcesCited)`
  (`oracleBetMarketEngine.ts:2526`), applied per candidate before ranking and
  folded into the `overall` score. Selection Policy v3 sits on top of it and
  applies its own equivalent-expression substitution, which is a different
  mechanism: it swaps a candidate for another pricing the *same claim* rather
  than penalising a multi-source one.

## Insurance-structured market focus

The skill prioritizes "insurance-structured" markets — low-variance markets that provide downside protection while retaining positive expected value. The hard rule: **Under Goals never ships**, and it does not simply veto to nothing either — an Under signal **pivots to the full Asian Handicap ladder (−1.5…+1.5, only lines actually offered)** for the side favoured by BOTH the green-flag tally and the 10-component strength score (disagreement → no pivot), and that pivot's legs are then priced and gated like any other candidate. (Owner ruling R4 as amended 2026-10-03; implemented in `selectionV3.ts` S3 / `tools/oracle_engine/pivot.py`.)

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
- The 07:00 WAT stats gap-fill job runs `tools/gapfill_daily.py` (deterministic fetchers). The per-fixture Cline gap-fill (`.tmp/stats/{fixture_id}.json`) was removed 2026-10-12 because nothing consumed its output.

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

## Staking (v5.1 §7, superseded by Selection v3 S6)

Kelly staking is live — every surviving pick carries a real stake (previously every pick reported 0.0% Kelly). **The v3 numbers live in `selectionV3.ts` (`stakePctV3`), not in an env var**:

| Track | Rule | Constant |
|---|---|---|
| Value | quarter-Kelly on `p_ship`, **capped at 2%** of bankroll | `S6_VALUE_KELLY_FRACTION = 0.25`, `S6_VALUE_STAKE_CAP_PCT = 2` |
| Banker | flat **0.5%** | `S6_BANKER_STAKE_PCT = 0.5` |
| An Under→AH pivot | **0.25%** until the shadow ledger carries n ≥ 50 | `S6_PIVOT_STAKE_PCT`, `S6_PIVOT_LEDGER_N` |

`stakePctV3` deliberately does NOT multiply by the calibration `calibFactor`:
the isotonic layer already moved `p`, so multiplying the stake by the same
factor would count it twice. The drift guard stays an **alarm** (it logs the
delta), never a multiplier. There is no `ORACLE_KELLY_FRACTION` env var — a
reference to one in older docs is stale.

## Skill invocation

- **Daily batch**: Runs automatically at 09:35 WAT via `apps/worker/src/unifiedBatch.ts` → `runOracleBetCandidatesBatch()`. The 07:00 WAT stats gap-fill (`tools/gapfill_daily.py`) runs first.
- **Manual date analysis**: `cd packages/runtime; node scripts/top39_runner.mjs YYYY-MM-DD` then `python packages/runtime/scripts/render_top39_html.py YYYY-MM-DD`.
- **Measure a change**: `pnpm replay:golden` then `python -m pytest tools/test_golden_acceptance.py -q`.
- **Standing priorities (in order)**: (1) Honesty over volume — a thin or empty list is valid, and **0 is a valid answer**. (2) Low-variance markets with strong data support outrank higher-variance ones at comparable edge. (3) The market is the prior — edges are deviations you can defend with named data, measured against the **de-vigged** price, never the raw implied.

## Changelog

- **2026-10-15 (allowed markets + seven slips — METHOD_VERSION 2026-10-15.1)** — Branch
  `feature/allowed-markets-seven-slips`. Only 17 market families are analysed, picked and reported;
  every other market is removed from the live universe. Seven slips (Elite / Bankers, Top best 39,
  BTTS/GG, Goals, Corners, Morning kickoffs, Evening kickoffs) replace the five 2026-10-09 slips and
  the thirteen earlier ones. No odds gates (only Over 1.5 / Home Over 0.5 / Away Over 0.5 need a
  price above 1.25 at pick time). Ranking is green flags, then edge, with no odds in the key. Per-market
  SOP screens and a totals-direction rule apply to every pick. Corners use a negative binomial model.
  Live Opus 5.5 review is on by default and veto-only (`ORACLE_ANALYST=off` disables it). Under 3.5 and
  Under 4.5 now ship (they were dropped at booking before). Spec: `docs/method/ORACLE_METHOD.md` §23.
- **2026-10-11 (directive method implemented — green-flag-first)** — Current
  selection is the directive method (`ORACLE_SELECTION_MODE=directive`, default).
  Five slips (Bankers, Goals, Goal-rich, 39-acca, Full board) replace the old
  6 booking codes; Under / BTTS-No / "X or Over N - No" never ship (AH pivot);
  edge is a filter (3–15 points), not the ranking. Old sections re-labelled
  History. Spec: `docs/method/ORACLE_METHOD.md`.
- **2026-10-05 (market-anchored engine, Phases 1–9 — NO-FLIP)** — Branch
  `feature/market-anchored-engine`. Selection: market-fitted λ base
  (`ORACLE_LAMBDA_BASE`, default `stats`), weight caps 0.25/0.15 + totals
  damping, per-family calibration (fitted k=0.0 everywhere — gated behind
  `ORACLE_CALIBRATION=on`), slate sanity emission + skew-tighten, settlement
  write-back + CLV. Delivery: 6th `lean` code (near-zero-EV, 0% stake),
  60%-per-direction cap, live re-price (`ORACLE_REPRICE`), push-aware booking
  EV, report evidence strip + price panel + sanity banner + reproducibility
  footer. **Phase 9 verdict NO-FLIP** (log-loss 0.5622 > 0.5444, paired band
  straddles 0). Engine default stays `stats`; calibration stays off. Full
  detail in the oracle-engine changelog.
- **2026-10-05 (P10 retirement + engine close-out)** — the post-ship audit fork
  is deleted; settlement lives in `tools/settlement/`, audit is
  `tools/oracle_engine/audit.py`. R4 now reads the full AH ladder (−1.5…+1.5)
  with the exact push fraction (amended 2026-10-03). Default engine is Python;
  Python boards carry `divergenceReport` (V-DIV PASS) and pivots settle with
  `pivotedFrom` provenance. Full detail in the oracle-engine changelog.
- **2026-10-03 (review round)** — Full detail in the oracle-engine changelog. NO
  BET on the board now keeps the banker track's −0.5% EV tolerance. A weak
  or-side pick can no longer be re-ranked into a VL-7-banned BTTS row. Proxy xG
  earns no forecastability or completeness credit. Goal Bounds "1-3+" prices as
  team ≥ 1 goal (was 1–3 only). DNB / whole-line AH stakes use Kelly on the
  win/push/lose split, not on P(win or push).
- **2026-10-03** — Board-integrity fixes (branch `bugfix/oracle-audit-2026-10-03`; full
  detail in `.claude/skills/oracle-engine/SKILL.md` changelog). The board pool is
  now `boardPoolOf`. A fixture's protocol bans (VL-7 BTTS, VL-1 combos) and its
  NO BET verdict now hold on the board as well as in the fixture report. Before
  this, a `bttsBanned` fixture shipped BTTS No at #3. "Win Either Half" on the
  book's underdog is vetoed when the model has flipped the favourite. The
  recency λ tilt now reads the opponent's defence and is bounded to ±15%. Proxy
  xG (`src: gismo-proxy*`) no longer earns "real xG" credit.
- **2026-10-02** — Selection & Delivery overhaul, P0–P7 (branch
  `feature/oracle-overhaul-p6-html-size`; rulings in `docs/PIPELINE_MAP.md` §3b,
  measured table in `handoff.md` §0a). **Documentation only — no source file was
  changed by this entry.** Frontmatter `description` rewritten: the board is no
  longer described as "Top-39" without saying that **39 is a MAXIMUM, never a
  quota** (fewer allowed, 0 allowed). New opening section carries the three
  superseding facts: **39 is a maximum** (`SLATE_CEILING` / `BOARD_MAX_PICKS` /
  `S4_BOARD_CEILING`, all `39`; the old `SLATE_CEILING = 50` is superseded),
  **exactly 4 booking codes** (not 8 tickets, not 3 codes — `buildShadowSlip`
  and the two 4-leg builders are deleted, and a code with no qualifying legs is
  omitted-with-a-reason, never padded), and **Selection Policy v3** replacing
  the old fixed bars with the Value/Banker tracks + the Under→AH pivot.
  New "de-vig partner rule" section, because all three failure modes are
  silent — they look like ordinary output: the partner is the other side of the
  **same** market via `CATALOGUE_COMPLEMENT` (never hand-paired; the live
  `ah_home_plus05`/`ah_away_plus05` mistake manufactured 38.3% on a 6.9% book);
  a Double Chance trio sums to **2**, so booksum is `Σinv/2`, fair
  `2·invᵢ/Σinv`, margin `Σinv/2 − 1` and **not** `(Σinv−1)/2` (which halved the
  overround and reported a real 6.8% margin as 56.8%); and typed odds must be
  coerced to **numbers** at the sidecar boundary because the feed returns JSON
  strings and a `typeof === "number"`-only reader silently falls back to the raw
  implied `1/odds` (25 of 27 golden rows). Also states the push rule: a DNB /
  whole-line-AH row is not comparable to a row without a push leg — one shipped
  at a claimed +9.5% EV whose push-aware figure was −21.4%.
  Reusable-scripts table gained the modules the overhaul added
  (`selectionV3.ts`, `nullMap.ts`, `core/`, `slipPolicy.ts`,
  `deliveryCaption.ts`, `goldenReplay.ts`, `tools/test_golden_acceptance.py`).
  **Three stale claims fixed**: the Under rule said "pivot per issue #6" and
  omitted the pivot entirely — now states R4's actual behaviour (the pivot fires
  and its legs are priced and gated); the Occam's-razor "Implementation" line
  cited `rankBetCandidates()`, which is retired (the variable audit is
  `occamPenaltyFor`, `oracleBetMarketEngine.ts:2526`); and the Kelly section
  named an `ORACLE_KELLY_FRACTION` env var that **does not exist anywhere in the
  codebase** — replaced with the real `stakePctV3` constants (Value quarter-Kelly
  capped at 2%, Banker flat 0.5%, pivot 0.25% until n ≥ 50). Also added the
  measurement command (`pnpm replay:golden` + the acceptance oracle) as the
  answer to "does this change make the board better".

---
**Audit available: Yes**