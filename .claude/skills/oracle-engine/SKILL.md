---
name: oracle-engine
description: Navigate ORACLE's deterministic prediction engine (packages/engine/src) — module map, math quick-ref, decision-tree pipeline shape, and pointers to the actively-maintained spec docs. Use before touching prediction math, EV gating, staking, calibration, or safety-filter code.
triggers: /oracle-engine
---

# ORACLE Prediction Engine — Navigation

**Goal**: give an agent working knowledge of `packages/engine/src/` fast, without
re-deriving it from scratch, and without becoming a second source of truth that
drifts from the code. Two docs are already current and actively maintained
per-PR — `workflows/markets_v3.md` (goalsV3 + marketsV3 pricing spec-to-code map)
and `workflows/oracle_decision_rubric.md` (LLM decision-layer rubric, itself
auto-updated offline by `tools/skillopt.py` per `workflows/skillopt.md`). **Read
those for goalsV3/marketsV3/decision-layer detail — this skill points to them
rather than duplicating them.** This skill's own job is the parts nothing else
covers: the module map, the pipeline's actual (non-linear) shape, a `math/index.ts`
quick-reference, and full documentation of six modules that had zero coverage
anywhere as of 2026-07-08 (`safety/`, `rag/`, `swarm/`, `ratings/`, `gbm/`).

**Context (discovered 2026-07-08)**: the engine has no single clean entry point.
`batch/index.ts`'s `processOne` is a ~460-line decision tree through ~8 optional
stages gated by ~35 independent `ORACLE_*` flags (`types.ts`), and two pricer
generations coexist — the legacy `ExecutionEngine.scanMarkets` (hand-tuned
per-market blocks in `execution/index.ts`) and the newer `marketsV3` grid-based
engines — reconciled ad hoc via a `usedV3` boolean (`batch/index.ts:605-673`).
Three "generations" of the goals/markets pricer exist in the codebase
simultaneously (legacy → goalsV3 → marketsV3); treat any description of "the
pipeline" as a snapshot of a fast-moving decision tree, not a fixed spec — verify
against current code before trusting a line number.

## 1. Module index

| Module | Status | Where documented |
|---|---|---|
| `execution/index.ts` (2375 lines) | Live — `ExecutionEngine.scanMarkets()`, legacy per-market pricing, Monte Carlo sensitivity analysis, hosts the safety-layer call sites (§5) | Partial — no dedicated doc; large/legacy |
| `decision/index.ts`, `decision/marketExecutor.ts` | Live — LLM cascade (Opus→Gemini→OpenRouter→deterministic fallback) + arbiter + `validateSelection()` hard gates | `workflows/oracle_decision_rubric.md` |
| `goalsV3/` (`lambda.ts`, `matchShape.ts`, `edgeGate.ts`, `analyzeFixture.ts`) | Live — deterministic goals-only pipeline; `computeV3Lambdas` at `lambda.ts:211` | `workflows/markets_v3.md` |
| `marketsV3/` (`oracleBetMarketEngine.ts` — **the merged engine**, single source of truth; standalone `evGate.ts`/`absoluteSelection.ts`/`fixtureAnalysisPanel.ts` were merged here and deleted — A1) | Live — all-markets v3 engine, shared Poisson/DC grid, per-class EV gate (§4) | `workflows/markets_v3.md` |
| `math/index.ts` (1902 lines) | Live — core stats library, the whole engine's formula source | No dedicated doc — see §3 below |
| `calibration/index.ts` | Live — Brier/RPS/ECE/log-loss, isotonic PAVA, Platt scaling, bootstrap significance gate | `workflows/backtest.md` (verified accurate 2026-07-08) |
| `safety/index.ts` (1211 lines) | Live — `ConvergenceScorer`, `MLSafetyFilter`, `AntiSycophancyCircuit`; instantiated in `execution/index.ts:2200/2204/2207/2229` | **Documented here — §5, first coverage anywhere** |
| `ratings/index.ts` (83 lines) | **Dormant** — `TeamRatingsEngine` (Elo + pi-rating), zero `new TeamRatingsEngine(` call sites in `packages/` | **Documented here — §6** |
| `rag/index.ts` (403 lines) | Live — `RAGSystem`, instantiated `execution/index.ts:2204`, feeds `ConvergenceScorer`'s S10 signal | **Documented here — §5.4** |
| `gbm/index.ts` (263 lines) | **Gated off** — `blendGbmIntoFp` has zero call sites in `batch/`, `execution/`, `goalsV3/`, or `marketsV3/` despite an `enableGbmResidual` config flag existing; the wiring its own header describes doesn't exist yet | `workflows/gbm_residual.md` (rejection rationale) + **§6 here** (live-wiring status) |
| `swarm/index.ts` (193 lines) | Live — `runSwarm()` called from `batch/index.ts:757`, advisory-only, never sets `primaryPick` | **Documented here — §5.5** |
| `markets/` | Live — static market catalog + two/three-way devig helpers | — |
| `batch/index.ts`, `batch/pool.ts` | Live — `runBatch`/`processOne`, closest thing to a top-level entry point (§ above) | — |
| `safety/pipeline.ts` (new, Wave 3 WS3-A) | Live — `runSafetyPipeline()`, a verbatim-lift extraction of `execution/index.ts` `_run`'s post-pricing safety block (steam-chaser veto → portfolio correlation → AntiSycophancy → RAG → ConvergenceScorer → tier/family multipliers → MLSafetyFilter → rag.addToStore) into a source-agnostic function so both legacy and v3-adapted candidates run the identical stage; `v3AssessmentsToEvMarkets` adapter lives here too | No dedicated doc yet — see this file's own header comment |

### 1b. 2026-10-02 overhaul modules (Selection & Delivery overhaul, P0–P7)

Owner rulings R1–R5 live in `docs/PIPELINE_MAP.md` §3b (authoritative, with the
exact symbol per row); the single-engine model and the de-vig rules are in
`docs/ENGINE_ROLES.md`. Every path below was verified to exist.

| Module | Status | Where documented |
|---|---|---|
| `core/devig.ts`, `core/grid.ts`, `core/index.ts` | Live — **the shared probability core**: margin removal (`devigPower` two-way/n-way, `devigShin` 1X2, `devigProportional` baseline), the Dixon & Coles grid (`dixonColesGrid`, `GRID_KMAX=8`), `modelProbability`, and `blendProbability(q,p,alpha)` which shrinks **toward the market**. Pure arithmetic — no env, no clock, no I/O. `DevigInputError` makes a bad book loud instead of silently normalised. Mirrored by `tools/oracle_engine/core.py`; parity pinned by `coreParity.test.ts` (TS) + `tools/oracle_engine/test_core_parity.py` (Python) off one committed file `docs/evidence/golden/2026-10-02/parity_cases.json` | `docs/ENGINE_ROLES.md` §Core + `core/devig.ts`'s own header (method-selection citations) |
| `marketsV3/oracleBetMarketEngine.ts` board-pool helpers (2026-10-03) | Live — `boardPoolOf` (the board pool: no protocol-banned families, no NO BET fixtures), `isProtocolBannedFamily`, `isRealXgSide`/`isProxyXgSide`, `RECENCY_TILT_MIN/MAX` (±15%) | Changelog 2026-10-03 below |
| `marketsV3/selectionV3.ts` | Live — **Selection Policy v3**, replaces the old selection. Value/Banker tracks, margin-aware equivalent-expression substitution, the Under→AH pivot (R4), one pick per fixture ≤ `S4_BOARD_CEILING = 39` **never padded** (R1), kickoff lead time, v3 staking. `ORACLE_SELECTION_V3 = off\|shadow\|on`, default `on` (R1/R4/R5 are owner RULINGS, not experiments). Not a second probability model — it reads `p_ship`/`q`/`m` and decides which may ship | `docs/PIPELINE_MAP.md` §3b; constants are one-per-decision at the top of the file |
| `marketsV3/nullMap.ts` | Live — absent-field census + tail guard. **Must be handed the sidecar-keyed blob** (`fx.rawScraped` first, then `fx.stats`); the adapter's typed projection renames 3 blocks and drops 3 more, so reading sidecar names off it reported fields the feed delivers ~95% of the time as missing on EVERY fixture | `docs/ENGINE_ROLES.md` §Live path; `nullMapGoldenCensus.test.ts` |
| `runtime/slipPolicy.ts` | Live — the **4** booking codes (`buildBookingCodes`: Full Board ≤39, Goals Only, DC Only, ACCA Builder top-5 by EV) + the leg join. `buildShadowSlip` and `SINGLES_TYPES` deleted. Under legs, tail-guarded/kicked-off/`lateSingleOnly` rows never slip. `ORACLE_SLIP_POLICY`, default `on`. A code with no qualifying legs is **omitted with a stated reason, never padded** | `docs/PIPELINE_MAP.md` §3b (R2); `packages/runtime/test/slipPolicy.test.ts` |
| `runtime/deliveryCaption.ts` | Live — the caption carrying all four codes beside the HTML, ≤ `CAPTION_MAX_CHARS = 1024`. Assembles in priority order and drops the optional parts (never the codes, never the headline) until it fits. `apps/worker/src/captionCodes.ts` merges the booked code strings back in after booking | `docs/PIPELINE_MAP.md` §3b (R3) |
| `runtime/goldenReplay.ts` | Live — pins the frozen 2026-10-02 sidecar (224 events) and replays the whole selection path offline (`pnpm replay:golden` → `scripts/replay_golden.mjs`). `GOLDEN_DATE`, `GOLDEN_NOW_UTC = 2026-10-02T08:57:00Z`. Parses through the SAME `parseSidecarEvent` the live tier uses, so a replay is a faithful re-run, not a parallel one | `docs/evidence/golden/2026-10-02/`; `tools/test_golden_acceptance.py` |
| `runtime/dualKey.ts` | **Built + tested, NOT wired** — `applyDualKey` is the T2 second key (ship when Python prices the same market/view with `EV_py ≥ 0` and `\|p_ts − p_py\| ≤ 4pp`, else demote with a reason). No call site in `top39Pipeline.ts`; the old reorder-only `applyPythonBoardAgreement` merge was deleted in P8 (2026-10-04) — the board is now decided by ONE engine per `ORACLE_ENGINE` (`engineSlate.ts`), with Python only diffed in `shadow`. "Same view" imports `expressionViewOf` from the engine so it cannot drift from selection v3 | `dualKey.ts` header + `packages/runtime/test/dualKey.test.ts` |
| `runtime/auditGate.ts` | **Deleted (P10, 2026-10-05)** — never wired; superseded by the Python engine's pre-ship row audit `tools/oracle_engine/audit.py`. The 09:45 post-ship `auditSlot.ts` job and the `tools/oracle_audit/` fork were retired with it (`ORACLE_AUDIT` no longer read). | `tools/oracle_engine/audit.py` header |
| `runtime/calibrationPanel.ts` | **Built + tested, NOT wired** — claimed vs realised hit-rate per family + CLV over a rolling window. A cell under `MIN_ROWS_PER_CELL = 30` stays visible and labelled `insufficient`; no family is invented | `calibrationPanel.ts` header |
| `runtime/pipelineAlerts.ts` | **Built + tested, NOT wired** — the four `[pipeline][ALERT]` conditions, incl. **"board size exactly 39 three days running"** — the R1 padding smell. Below its minimum sample a check returns `null` ("not measured"), never "passed" | `pipelineAlerts.ts` header |
| `tools/oracle_engine/core.py` | Live (Python side) — the exact mirror of `core/`: Poisson grid, `devig_power`/`devig_shin`, `margin_of`, and `blend_probability`. Imported by `oracle_indep_run.py:40` | `core.py` docstring + `tools/oracle_engine/SOURCE_MANIFEST.md` |

**Three rules that are silent when broken** (full text and citations in
`docs/ENGINE_ROLES.md`):

- **The de-vig partner is the other side of the SAME market.** Two-way pairs
  come from `CATALOGUE_COMPLEMENT` (`oracleBetMarketEngine.ts:4575`) — reuse it,
  never hand-pair. `ah_home_plus05` (1X) paired with `ah_away_plus05` (X2) is
  the live example of what that costs: both cover the draw, and the wrong
  pairing manufactured a 38.3% margin on a book that charges 6.9%.
- **A Double Chance trio sums to 2, not 1.** Booksum `Σinv/2`, fair
  `2·invᵢ/Σinv`, margin `Σinv/2 − 1` — **not** `(Σinv−1)/2`, which halves the
  overround and reported a real 6.8% margin as 56.8%.
- **Typed odds must be coerced to NUMBERS at the sidecar boundary.** The feed
  returns JSON strings; a `typeof === "number"`-only reader maps every typed
  odds block to `undefined` and every de-vig branch silently falls back to the
  RAW implied probability (`oracleBetMarketSlate.ts`'s `num()`, `:126`).

### 1c. 2026-10-09 directive method (Python, green-flag-first) — `tools/oracle_engine/`

Spec: `docs/method/ORACLE_METHOD.md`; every number: `contract/method_params.json`.
Default selection mode is `directive`; `ORACLE_SELECTION_MODE=legacy` is the rollback.
Plain English: this path picks, per match, the market most supported by green flags
(independent data families rating the bet 2+ points above fair price). It does not use
the TS selection path.

| Module | Status | Where documented |
|---|---|---|
| `source_families.py` | Live — the six data families (Season, Recent5, xG(real), H2H, Table, Context) turn the sidecar into each family's own expected goals (spec §3). Mirrors `myindep.py` op for op | `ORACLE_METHOD.md` §3 |
| `slate_calibration.py` | Live — slate-wide dials (home advantage H, low-score correction rho, goal level S) tuned by grid search so model means match the de-vigged market; then per-market-type de-bias (spec §6) | `ORACLE_METHOD.md` §6 |
| `market_scorer.py` | Live — scoreline grid (0-0 to 10-10), market win/refund probabilities, de-vigged fair prices, canonical selectable universe (spec §4–§5) | `ORACLE_METHOD.md` §4–§5 |
| `directive_select.py` | Live — flags, STRONG/SUPPORTED gates, NO BET reasons, cross-fixture ranking (2026-10-15.1: no odds in the key), allowed-market eligibility, the seven slips (`slips7`; the five-slip layout and the Asian Handicap pivot are history for live runs) (spec §7–§10, §23) | `ORACLE_METHOD.md` §7–§10 |
| `directive_audit.py` | Live (W3) — in-engine self-audit; a failing pick becomes NO BET `AUDIT_FAIL(<check>)`; caps trimmed; `noBetFixtures` emitted | `ORACLE_METHOD.md` §11; `SOURCE_MANIFEST.md` 2026-10-10 entry |
| `directive.py` | Live — the single home for every directive constant; loads `contract/method_params.json` as `METHOD_PARAMS`; `ORACLE_SELECTION_MODE` resolver | module header |
| `tools/oracle_verify/` (separate package) | Live — independent verifier. Zero imports from `tools/oracle_engine`; re-derives every pick from the raw sidecar and runs safety checks (odds verbatim, AH sign, kickoff, caps) (spec §11). CLI: `python -m tools.oracle_verify` | `ORACLE_METHOD.md` §11 |
| `tools/test_ci_lock_20261009.py` | Live (W9) — CI lock: engine and verifier must pick identically on the frozen 2026-10-09 fixture | `ORACLE_METHOD.md` §11.6 |
| `tools/settlement/directive.py`, `panel.py` | Live (W7) — settles the directive board and builds the results panel (hit rates, Brier, log-loss) | `ORACLE_METHOD.md` §11; plan §10.8 |

Engine CLI: `python -m tools.oracle_engine run --date YYYY-MM-DD --sidecar <path> --now <ISO> --out <dir> --analyst off [--profile reference]`.

## 2. Pipeline shape (decision tree, not a fixed sequence)

`batch/index.ts:processOne` threads through, roughly in order: v3 goals →
optional v3 all-markets (`usedV3` set true at `batch/index.ts:624` when it runs)
→ LLM briefing/decision → optional swarm fan-out (`runSwarm`, gated to
APEX/PRIME/VIABLE tiers only, `swarm/index.ts:swarmWorkersForTier`) → optional
CVL verification → market executor → arbiter → cross-check. Each stage is gated
by its own flag; `usedV3` also demotes the LLM market executor to
unmapped-tail-only scope when v3 already priced the market
(`batch/index.ts:671-673`). **Don't assume every fixture goes through every
stage** — check the relevant `config.*` flags in `types.ts` before reasoning
about what ran. For the current flag → market-generation mapping, see
`workflows/markets_v3.md`'s env-flag table rather than duplicating it here.

**This tree is not the delivery path.** The board the owner actually reads is
built by `packages/runtime/src/top39Pipeline.ts` (`runTop39Pipeline`) →
`runOracleBetMarketSlate` → `oracleBetMarketEngine.runOracleBetMarketEngine`,
and its final selection is **Selection Policy v3** (§1b). Between selection and
delivery sit the booking codes and the caption (`slipPolicy.ts`,
`deliveryCaption.ts`). If you are changing what ships, start at §1b, not here.

## 3. `math/index.ts` quick-reference

Line numbers are a map, not gospel — grep the function name to confirm before
citing a constant; this file changes often.

| Function | File:line | What it does |
|---|---|---|
| `poissonPMF` | `math/index.ts:250` | Poisson PMF, log-space for stability, λ floored at 0.01 |
| `dixonColesTau` | `math/index.ts:289` | Low-score dependence correction (Dixon-Coles τ) |
| `sarmanovTau` | `math/index.ts:349` | Generalized DC τ for `order > 0` (Sarmanov) |
| `estimateDynamicRho` | `math/index.ts:305` | Per-league ρ via bracketed bisection on dL/dρ; consumed with shrinkage in `calibration/index.ts:456` and `goalsV3/lambda.ts:resolveRho:100` |
| `calculateDynamicRho` | `math/index.ts:1063` | Exponential decay on total λ |
| `shinPowerVigRemoval` | `math/index.ts:995` | Shin power-method devig (bisection on exponent k); two/three-way wrappers in `markets/devig.ts` |
| `hurdle` | `math/index.ts:1067` | Minimum-edge floor by win-probability band |
| `adjEV` | `math/index.ts:1077` | `modelP * odds - 1 - MOS` (EV minus margin-of-safety) |
| `optimizedKelly` | `math/index.ts:1080` | Canonical Kelly `f* = (mp·odds−1)/(odds−1)`, scaled by `base(0.25) × dqs × councilPenalty × varMultiplier × drawdownPenalty × calibFactor`, **hard-capped at 0.15** (line 1101) |
| `pairwiseCrossFixtureCorrelation` | `math/index.ts:1777` | League+kickoff-window-driven ρ between two portfolio legs |
| `copulaJointProbability` | `math/index.ts:1820` | Bivariate-normal joint exceedance across legs — portfolio correlation veto |

**Kelly cap note (was undocumented anywhere before this skill)**: `optimizedKelly`
clamps its output to `[0, 0.15]` regardless of how favorable the inputs are —
`math/index.ts:1101`. The `base` multiplier defaults to `0.25` (quarter-Kelly)
before the DQS/penalty/variance/drawdown/calibration multipliers are applied on
top, so the effective stake is very rarely close to the 0.15 ceiling in practice.
This is separate from `safety/index.ts`'s tier `kellyMultiplier` (§5.1), which is
applied afterward on top of whatever `optimizedKelly` already returned
(`execution/index.ts:643`, `applyConvergenceTierToStake`).

## 4. EV gate — per-class, not a single number

`oracle_decision_rubric.md` historically stated a blanket `ev > 0.04` gate. The
actual gate (exported from `marketsV3/oracleBetMarketEngine.ts` after the
standalone `evGate.ts` was merged+deleted — A1) is per market class
(`CLASS_GATE`):

| Class | `minAdjEdge` | `minAdjEvPct` | `maxOdds` |
|---|---|---|---|
| S | 0.03 | 0.04 | — |
| M | 0.05 | — (edge-only) | — |
| L | 0.06 | 0.15 | — |
| X | 0.06 | 0.20 | 15 |

A stricter v4 "heightened" variant exists (`CLASS_GATE_HEIGHTENED`, merged into
`marketsV3/oracleBetMarketEngine.ts`) — S/M/L bars raised, X excluded entirely.
See the same file's header comment for the full penalty/cap model
(§5.2–§5.4 of the spec it implements). `workflows/oracle_decision_rubric.md`
lines 24/82 were corrected to point here rather than restate a single number
(see that file's own changelog for the date).

## 5. `safety/index.ts` — ConvergenceScorer, MLSafetyFilter, AntiSycophancyCircuit

All three are instantiated per-fixture in `execution/index.ts`:
`AntiSycophancyCircuit().execute()` at `:2200`, `RAGSystem` at `:2204`,
`ConvergenceScorer().compute()` at `:2207`, `MLSafetyFilter().evaluate()` at
`:2229`.

### 5.1 `ConvergenceScorer` (`safety/index.ts:110-311`)

Scores each +EV candidate market on 14 signals (`S01`-`S14`, `scoreMarket` at
`:115`), sums to a 0–24 `totalScore`, maps to a tier (`getTier`, `:111`,
`TIERS` table at `:90-108`):

| Tier | Score | Kelly multiplier |
|---|---|---|
| APEX | 18–23 | 1.0 (Full Kelly) |
| PRIME | 13–17 | 1.0 (Full Kelly) |
| VIABLE | 8–12 | 0.5 (Half Kelly) |
| MARGINAL | 4–7 | 0.25 (Quarter Kelly) |
| NOISE | 0–3 | 0 (no bet) |

Signal summary (points awarded when condition true, `scoreMarket:126-219`):
`S01` model/implied gap >8pt (3pt) · `S02` sharp-book consensus ≥3 books (3–4pt)
· `S03` reverse-line-move without sharp compression (2pt) · `S04` sharp
compression without RLM (2pt) · `S05` CLV survival probability >0.7 (1pt) ·
`S06` adjusted EV >9% after a 5pt haircut (2pt) · `S07` model probability ≥0.75
(2pt) · `S08` adversary+referee debate both endorse (2pt) · `S09` calibration
factor >1.0 (1pt) · `S10` RAG best-analogue similarity ≥0.8, same category, not
survivorship-biased (1pt, feeds from `RAGSystem`, §5.4) · `S11` crowd-wisdom
alignment >0.6 confidence (1pt) · `S12` fair-prob exceeds implied under high
variance-multiplier (1pt) · `S13` market not suspended and >1.5h to kickoff
(1pt) · `S14` implied-vs-model excess ≤3pt, else `0` with a flag, and >5pt is a
**hard `[NEGATIVE_EV_ALERT]`** (`compute:288`) that the caller must respect.
`compute()` (`:254`) also emits a `[LOW_DISCRIMINATION]` warning when the APEX
market beats the runner-up by ≤3 points, and a `noConvergence` flag below
score 8.

### 5.2 `MLSafetyFilter` (`safety/index.ts:351-694`)

17 filters (`S1`-`S17`, `evaluate:352`) gate `mlAllowed`; several are **hard
rejects** that short-circuit immediately rather than just lowering a score:
odds outside `[1.3, 1.7]` (S1, `:366`), goals environment xG ≤2.1 when xG data
exists (S7, `:431`), derby or key-injury red flag (S11, `:506`), high-upset
league membership (S13, `:537`), confirmed sharp-book fade delta >0.1 (S16,
`:555`), severe miscalibration `calibFactor` <0.7 (S17, `:599`). Non-hard-reject
filters need ≥70% pass rate for `mlAllowed` (`_buildResult:626-651`). Several
filters (S7 xG, S16 sharp delta, S17 calibration) explicitly **skip rather than
reject when the underlying data is unavailable** — read the `reason` string,
don't assume "skipped" means "passed for a good reason." `_computeDrawRisk`
(`:654-694`) separately scores draw risk 0–100 from λ-similarity, total xG,
league draw-rate, weather, and squad depletion, mapping to
EXTREME/VERY_HIGH/HIGH/MODERATE/LOW tiers; `VERY_HIGH`+ (score ≥61) sets
`mlBlocked = true`, which forces `mlAllowed = false` regardless of the filter
pass rate.

### 5.3 `AntiSycophancyCircuit` (`safety/index.ts:706-1170`)

Three-stage deterministic debate, no LLM in the current implementation
(`execute()` header comment: "Phase 2 will wire LLM for the challenge() path" —
still true as of 2026-07-08, verify before assuming otherwise):
`evFinderAgent` (`:707`) scores every +EV candidate 0–15+ on edge size, model
probability, variance flags, RLM/steam/sharp-compression tags, and
model-vs-implied gap, keeps the top 12. `adversarialAgent` (`:795`) critiques
each proposal — deducts confidence for high-variance environments with thin
edge, unconfirmed lineups close to kickoff, active drawdown penalty, longshot
confidence bands (D/E — **auto-veto**), and MES <0.85 with edge <0.08
(**auto-veto**, "vig noise" zone). `refereeAgent` (`:912`) issues the ground-truth
verdict per market, called from `:1043`.

### 5.4 `RAGSystem` (`rag/index.ts`)

Postmortem/analogue-retrieval store, StoragePort-backed (persists via
`STORAGE_KEYS.ragStore`, capped at 200 entries, `MAX_STORE:21`). Each resolved
fixture becomes a 12-dimensional L2-normalized embedding
(`createEmbedding:75-105`: home/away λ, fair-prob triple, top-market EV×10,
variance multiplier, MES, league hash, hours-to-KO bucket, market-type bit,
draw spread). `findSimilar` (`:147`) does cosine similarity (pre-normalized, so
a plain dot product) against the store to surface analogous past fixtures —
this is what feeds `ConvergenceScorer`'s `S10` signal (§5.1), including the
survivorship-bias check (top-5 analogues drawn exclusively from
Premier/Champions/La Liga/Bundesliga/Serie A trips a warning, not a hard block).

### 5.5 `swarm/index.ts` — advisory sub-agent voting

`runSwarm()` (`:99`) fans out N worker agents (Kimi K2.6 preferred, OpenRouter
fallback, one slot tries the local Claude Code CLI) that each vote on the best
pick from the eligible set; `aggregate()` (`:76`) does confidence-weighted
voting to a consensus + a divergence score. Worker count by tier
(`swarmWorkersForTier:38`): APEX=7, PRIME=5, VIABLE=3, MARGINAL/NOISE=0 (skipped
entirely). **This is advisory evidence only** — injected into the decision's
`softContext` as a `[SWARM_CONSENSUS]` / `[SWARM_HIGH_DIVERGENCE]` item
(`swarmToSoftContext:174`, divergence >0.4 trips the high-divergence flag); it
never sets `primaryPick` — `decide()` + `validateSelection()` remain the
authoritative arbiters per the file's own header comment.

### 5.6 `weighReversibility` — defined, unwired

`safety/index.ts:1172`. Exported from the barrel (`index.ts:288`) but has zero
call sites anywhere in `packages/` beyond its own definition and that
re-export — currently dead code, not part of the live decision path. Verify
before assuming it affects picks.

## 6. Dormant modules

- **`ratings/index.ts`** (`TeamRatingsEngine`, Elo + Constantinou & Fenton 2013
  pi-ratings) — ported from `archive/ORACLE_v2026_8_0.jsx §4:1323-1371`. Fully
  self-contained (StoragePort-backed Elo/pi caches, `update`/`updatePi`
  methods) but **zero `new TeamRatingsEngine(` call sites in `packages/`** —
  defined, never instantiated. Do not assume Elo/pi-ratings influence live
  picks without checking this first.
- **`gbm/index.ts`** (`blendGbmIntoFp`, XGBoost residual blend on top of Poisson
  fair probs) — this is not simply forgotten, it's deliberately gated: the
  module's own header states the currently-saved model **fails its own
  walk-forward significance gate** (RPS improvement −0.0012 vs. the +0.002
  threshold required, per `tools/gbm_residual.py`), so it stays inert until
  `OracleConfig.enableGbmResidual` is explicitly set true *and* a model that
  passes the gate is dropped into `.tmp/models/gbm_residual.json`. Independent
  of that flag, `blendGbmIntoFp` currently has **no call site** in `batch/`,
  `execution/`, `goalsV3/`, or `marketsV3/` — the wiring is not present even
  behind the flag. See `workflows/gbm_residual.md` for the rejection rationale
  (dated 2026-06-07, concluded calibration-signal-only, not a probability
  replacement). **Precision note (2026-07-21 investigation)**: that "no call
  site" claim is true of the named `blendGbmIntoFp` export specifically —
  `execution/index.ts:1858-1887` (same original commit, `8ca94e0`) DOES call
  `predictGbm` directly behind `cfg.enableGbmResidual`, with the identical
  blend math re-inlined rather than delegating to `blendGbmIntoFp`. Still
  fully inert by default (`enableGbmResidual` is `undefined`/falsy unless a
  caller sets it), so this doesn't change any live behavior — flagged here so
  the next session doesn't re-read "zero call sites in execution/" as "GBM
  code never runs there under any config."

## Changelog

- **2026-11-22 (stats-v1 layout LIVE; docs only, no engine module changed)** — All in `tools/`, none in
   `packages/engine/src`. `hfpts_stats_story.py` (per-fixture story scores, DC-DI / negative-binomial chances,
   one in-band line per fixture, +EV / +VALUE badges), `hfpts_cs_model.py` (DC-DI correct-score ladder),
   `hfpts_slips_stats.py` (STATS_BEST, one slip per story, Morning/Evening; TOP39 = unbooked price-only
   benchmark). Contract `slips.layout` = `stats-v1`, `slips.stats.live_stories` = all twelve; band 1.26-5.00 (above 1.25; was 1.30 on 21 Nov)
   (CS 15.00). Rollback = `evidence-v1`. Usage: `workflows/hfpts_engine.md` ("The stats-v1 layout").

- **2026-11-17 (v7 phases 0-2 tooling; docs only, no engine module changed)** — Outside
   `packages/engine/src`, in `tools/`: `scoreboard.py` (`--booked`, `--slip-file`: grades
   booked slips from `book_as`, claimed vs actual win chance), `backtest_v6.py` (walk-forward
   replay, paired comparison with the price-only Top 40, the D1 gate) and `market_registry.py`
   (every market id -> family and grading rule; new markets pool only with
   `ORACLE_V7_MARKETS=on`, cards / booking points held by `promotion_hold`). Usage:
   `workflows/hfpts_engine.md` ("v7").
- **2026-11-17 (v7 phases 3-5; docs only, no engine module changed)** — All in `tools/`, none
   in `packages/engine/src`. `hfpts_model_v7.py` (`annotate_legs` adds `fair_chance` / `edge` /
   `uncertainty` per leg; model file `.tmp/hfpts_model_v7.json`; nightly fit behind worker env
   `ORACLE_V7_MODEL_FIT`, default off), `hfpts_slips_v7.py` + `hfpts_multiscore_v7.py` (the
   `evidence-v1` layout (LIVE since 18 Nov, PR #253), EVIDENCE40 and themed slips ranked on the model (value gate OFF since 18 Nov: `slips.v7.value_gate=false`), no price band;
   contract `slips.layout` = `evidence-v1`; rollback = set it back to `ladder-v1`), `hfpts_verifier_v7.py` (`HFPTS_VERIFIER`
   off|dry|on|replay, removes a fixture only on a hard fact from 2+ domains). Replay:
   `backtest_v6 --v7`. The 20-day walk-forward found no edge, so EVIDENCE40 must pass the D1
   gate before it replaces the price-only Top 40. Usage: `workflows/hfpts_engine.md` ("v7").
- **2026-10-24 (SOT/shots vocabulary split — on-target is `sot_*`, real shots is `shots_*`)** —
   Close-out of review D1/D3/D7 + task_0010. `marketsV3/oracleBetMarketEngine.ts`: the
   SportyBet "Shots on Target" family (id 900393, lines 3.5–13.5) now emits `sot_*` end to
   end — `SOT_LINE_TO_TYPE`, `sotLineOf`, `fixtureSotMeans`, the pricer branch and the
   delivery pool all renamed, and the `shots_*` arm is an explicit refuse-`continue` so no
   total-shots type can be priced off the on-target mean. `marketsV3/marketTypes.ts`:
   the pre-split shots ladder 4.5–13.5 is GONE and the total-shots ladder (id 900394,
   19.5–32.5) is 14 lines × 2 sides. `contract/market_types.json` regenerated only via
   `UPDATE_CONTRACT=1`: **count 237 → 221**, `sot_*=22`, `shots_*=28`. Python
   (`tools/oracle_engine/market_map.py`) matches: `_SHOTS_LINES` ends at 32.5 and the
   retired 4.5–13.5 names are refused by name. Runtime
   (`packages/runtime/src/slateSettlementBridge.ts`) gained `SOT_FAMILY` so a `sot_*` pick
   settles on the on-target family and a stale `shots_*` row never grades off a goal total.
   READ THE PIN: `packages/engine/test/sotLadderCompleteness.test.ts` (221 types, 28 shots
   lines) and `test/catalogueSotFamily.test.ts` are the one place the vocabulary is pinned.
   Spec/evidence: `docs/PIPELINE_MAP.md` §3b, `HANDOFF.md` 2026-10-24.
- **2026-10-24 (coverage line is never silent: D5/D6/D7)** — `tools/oracle_engine/run.py`:
   `market_coverage` reads `ROOT/.tmp` (not the caller's CWD), the `EngineExit` path returns
   the same six keys its docstring promises and prints one `coverage:` line naming the
   reason; `tools/build_market_census.py::coverage_line` counts `ungradeable` over `named`
   and prints the `unshippable` / `gradeable` fields it had been rendering silently.
   FIELD ORDER IS THE CONTRACT — `test_coverage_line.py` pins it, and
   `test_coverage_exit_path.py` pins the exit path.

- **2026-10-15 (allowed markets + seven slips — METHOD_VERSION 2026-10-15.1)** — Branch
  `feature/allowed-markets-seven-slips`. New corner market types in
  `packages/engine/src/marketsV3/marketTypes.ts`: `corners_over_5_5`, `corners_over_6_5`,
  `corners_over_12_5`; `corners_home_over_1_5` to `corners_home_over_6_5`; and
  `corners_away_over_1_5` to `corners_away_over_6_5` (15 in all). `contract/market_types.json`
  regenerated (`UPDATE_CONTRACT=1`): count 176 → 191. Python side: `market_scorer.py` universe
  reduced to the 17 allowed families (`contract/method_params.json` → `allowed_markets`); new
  `market_sop.py` per-market screens; `corners_slip.py` uses a negative binomial (φ default 1.20)
  instead of Poisson; `directive_slips.py` builds the seven slips (`slips7`); live analyst review
  (`analyst.py`) on by default, veto-only (`ORACLE_ANALYST=off`); engine timeout 25 min. Spec:
  `docs/method/ORACLE_METHOD.md` §23.
- **2026-10-11 (directive method implemented — green-flag-first)** — New Python
  modules `source_families.py`, `slate_calibration.py`, `market_scorer.py`,
  `directive_select.py`, `directive_audit.py`, plus `directive.py` as the constants
  home; independent verifier package `tools/oracle_verify/`; CI lock
  `tools/test_ci_lock_20261009.py`; settlement `tools/settlement/directive.py` +
  `panel.py`. Default `ORACLE_SELECTION_MODE=directive`; `legacy` is the rollback.
  Module table in §1c. Spec: `docs/method/ORACLE_METHOD.md`.
- **2026-10-05 (market-anchored engine, Phases 1–9 — NO-FLIP)** — Programme
  branch `feature/market-anchored-engine`. Settled evidence: engine Brier
  0.1863 / log-loss 0.5622 vs market q 0.1805 / 0.5444, overconfidence +6.5pp,
  flat ROI −5.6%. New: `backtest.py` (harness + paired/skill/concentration
  diagnostics), `xg_source.py` (one proxy-xG predicate; R2), `core.fit_market_lambdas`
  (stdlib DC fit to the book; `ORACLE_LAMBDA_BASE`, default `stats`),
  `calibrate.py` (per-family k, owner min n=30; **fitted k=0.0 everywhere** —
  gated behind `ORACLE_CALIBRATION=on`, default off), weight caps 0.25/0.15 +
  totals damping, `slate_sanity` emission + skew-tighten (C≥3),
  settlement write-back + CLV (`tools/settlement/`), 6th `lean` booking code +
  60% concentration cap + live re-price (TS), report/HTML evidence strip +
  price panel + sanity banner. **Phase 9 verdict NO-FLIP**: log-loss 0.5622 >
  0.5444, overconfidence 6.5pp > 2pp, paired 95% CI straddles 0, acceptance
  green. `anchor_lambdas` stays dead (TODO P9). Honest summary: fewer picks
  (golden day 4→0 money passers — the old edges included a settled 0-0 loss
  shipped at "EV +3%"), empty boards valid.
- **2026-10-05 (totals push unit + split)** — refundable full-time totals
  (whole 10/20/30/40, quarter 175/225/275/325) priced P(over | no push):
  whole legs `W/(W+L)`, quarters the pooled `ΣW/(ΣW+ΣL)` over both halves
  (Python `tot_ou`/`p_cond` parity), unders exact complements. New `totLineOf`
  feeds `pushStakeSplitOf` (whole: push on the exact total; quarter: adjacent
  whole-total half at half stake) so `pushAwareEvOf` matches brute-force
  settlement EV; `isPushCapableMarket` covers refundable totals. Golden replay
  (ts): boards unchanged 8/1/16. Test: `packages/engine/test/totalsPush.test.ts`
  (+ `quarterLines` pooled-formula re-derivation). FH/2H totals are all
  half-lines — untouched.
- **2026-10-05 (P10 retirement + engine close-out)** — `tools/oracle_audit/`
  fork, 09:45 `auditSlot.ts` job and `auditGate.ts` deleted (#165); settlement
  lives in `tools/settlement/` (ledger
  `tools/settlement/data/oracle_settlement.json`), audit is
  `tools/oracle_engine/audit.py` (pre-ship, per-row fail-closed). Owner parity
  items closed: push-aware EV (#166), Shin 1/booksum term (#168), settled
  golden results 10-02…10-04 (#169), 1X2-by-label + pivot-only `ledgerN` +
  Python `divergenceReport` (#167), `pivotedFrom` stamped on ledger rows
  (#171), settle pair-key prefix + swapped-source orient (#170), AH
  conditional unit + per-rung de-vig (#173). Default `ORACLE_ENGINE=python`
  (#161). Still open (deferred): whole/quarter TOTALS push handling in TS,
  `lam_dc_h` (A12) unwired in Python.
- **2026-10-05 (AH conditional unit + per-rung de-vig — closes the 4 opens below)** —
  (1) `marketProbFromLambda` AH legs now price **P(win | no push) = ΣW/(ΣW+ΣL)**
  (stake-weighted over a quarter line's two halves; half lines unchanged) instead
  of W+½P — the unit `pushAwareEvOf`, the de-vig and Python `p_cond` use
  (ah_away_minus1 @2.30, λ 1.0/1.6, ρ −0.13: true EV −15.03%, was shipped −8.98%).
  The pivot's model leg likewise. (2) `PivotLegInput.ev` (caller's
  `pushAwareEvOf`) is `planUnderPivot`'s rank key and S1 EV, so log == row;
  `shipEvOf`'s payload-ev cap is now `min(max(outright,0), ev)` (the old
  `min(outright, ev)` reported the outright figure for every −EV push leg;
  Python `ship_ev` parity). (3) `isPushCapableMarket` reads an AH digit table
  (quarter 0.25/0.75/2.25 → true; `25` = 2.25, `35` = 3.5 half). (4) New
  `isTypedAhRung`: the typed `odds.ah` pair is the de-vig partner, margin and
  `findBookOdds` fallback of ITS line only; every other rung uses its catalogue
  pair (Belgium AH Home −0.5 @1.57 had been referenced to the AH 0 pair: q 0.769
  vs own 0.610, fake EV +17.9%; FC Aarau "AH Away +0.5" @1.34 was the Away −0.5
  price). Golden replay (ts): 10-02 board 8→8 (Ranheim FH O1.5 → AH Home −0.5),
  mean EV 3.86→3.91%, viable 103→70; 10-03 1→1, viable 45→20; 10-04 15→16, mean
  EV 5.97→5.69%, viable 205→164. Test: `packages/engine/test/ahConditionalUnit.test.ts`
  (+ `ahLadderPriced`/`quarterLines` re-derived on the new unit; pushEvScale's
  pivot case moved Belgium → Racing Club). Still open: whole/quarter TOTALS
  (`over20`, `over175`…) are W+½P and not push-aware in EV; `execution/index.ts`
  and `math/index.ts` keep their own W+½P AH helpers.
- **2026-10-05 (push-aware EV unit fix)** — `analyzeFixture`'s E9 EV line split
  `prob` by `pushFractionOf` (P/(W+P)) as if it were P(win OR push), but on DNB /
  whole-line / quarter AH `prob` is **P(win | no push)** (de-vigged two-way + DNB
  `pH/(pH+pA)`). Every refund was booked as a loss. New exported
  `pushAwareEvOf(mt, p, odds, lH, lA, ρ)` = `(1-π)(p·odds-1)` with π the
  unconditional refunded stake (½ per adjacent leg on quarters) — Python's
  `selection.py` `ev_ship` contract. `pushFractionOf` kept (tests) but no longer
  feeds EV. Golden 2026-10-02: 46 DNB rows +3.0…+35.4pp EV (Encarnacion DNB Away
  @2.10 −35.5% → −7.1%), viable 89 → 103, shipped board unchanged (8 rows).
  The Under→AH pivot row (`buildUnderPivotCandidates`) ships `pushAwareEvOf` too
  (Belgium DNB Home @1.26 −11.3% → −3.7%). Test:
  `packages/engine/test/pushEvScale.test.ts`. Open: `planUnderPivot`'s in-pivot
  ranking / S1 log still use `selectionV3`'s share-split contract (p = P(win ∪
  push)); `isPushCapableMarket` misses quarter rungs; TS `pModel` for AH is W+½P
  (Python uses W/(W+L)); AH `qFair` de-vigs the main line for every rung.
- **2026-10-05 (Shin 1/booksum term)** — `shinDevig3` (TS) and `devig_shin`
  (Python `core.py`) omitted Shin's `/B` inside the square root. Correct form
  (Štrumbelj 2014; R `implied::shin_func`; penaltyblog `_shin_func`):
  `p_i = (√(z² + 4(1−z)·q_i²/B) − z) / (2(1−z))`, `q_i = 1/o_i`, `B = Σq`.
  Both sides now go through one n-way solver (`shinSolve` / `shin_solve`,
  returns `{probs, z}`), pinned by the shared fixture
  `packages/engine/test/fixtures/shin_reference.json` (2 cases from the
  mberk/shin README + 6 cases solved at 50 digits). Effect: 1X2 fair moves
  mean 1.25–1.40pp, max 5.22pp per book across the three golden sidecars
  (1,467 books); z roughly halves (1.20/6.00/12.00: 0.1025 → 0.0447). The
  2026-10-02 parity contract's 90 Shin `fair` + `pBlend` fields were
  regenerated from the TS core (λ/pModel untouched). Golden replays: row
  sets unchanged on all 3 days for both engines; TS mean EV +0.01–0.04pp,
  Python unchanged; acceptance suite unchanged (24 pass / 6 skip / 1 xfail).

- **2026-10-04 (engine-merge P1 — foundation, SCOPE WIDENED)** — two TS modules
  ported to Python that plan §4.1 had listed as **not ported**. The P0
  reachability pass (`docs/PORT_REACHABILITY_2026-10-03.md`) proved both are
  REACHABLE and ship delivered output, so a Python engine that skipped them
  would quietly stop producing columns the report renders.
  - `rankMarket` (`oracleBetMarketEngine.ts` :2510) → `tools/oracle_engine/rank_market.py`.
    Read this one before touching the A-E labels: **`verdictSummary.confidence`
    is computed from the top row's `overallScore`** at :9414-:9418, and
    `verdictSummary` is a top-level slate key, so this is load-bearing on the
    LIVE path. Note the STRONG bar is a **conjunction** (overall AND
    `modelProb`), and the bar is data-derived from
    `docs/strong_bar_calibration.json` — currently **85 / 0.85**, not the
    85 / 0.65 hard-coded fallback. The calibrated `prob_gt` of 0.85 is the
    strict half; using the fallback over-labels STRONGLY picks badly. Max
    attainable score is 87.5 (30 + 22.5 + 20 + 15 + 0), which is why the
    conjunction exists.
  - `classifyFixture` (`manualMethodLayer.ts` :94) →
    `tools/oracle_engine/manual_method_layer.py`. Ships `methodTag` /
    `methodPick` / `methodConfidence` on **every** row plus again in
    `fixtureReports`. Its doctrine is owner-approved: the de-vigged market is
    the **sanity anchor** (a side tag only becomes STRONG-NONGOALS when the
    market favourite agrees), AVOID is first-class, and the H2H weight is
    sample-scaled (0.20 / 0.08 / 0.02) as a stale-H2H guard.
  - **Reachability caveat, because it is easy to get backwards:** `methodTag`
    is read at :10218 and :9799 and `classification` at :9219, but **all three
    lines are inside `selectLumpedSlate` (:9923)**, which
    `ORACLE_SELECTION_V3=on` never reaches (`runSelectionV3` :8934 decides
    instead). Under defaults these are therefore **output obligations, not
    selection gates**. If a later phase revives `selectLumpedSlate`, those
    gates must be ported too.
  - `contract/slate.schema.json` gains **9 declared-optional row keys**
    (`overallScore`, `classification`, `methodTag`, `methodPick`,
    `methodConfidence`, `strengthEdge`, `environment`, `finishingShadow`,
    `refereeShadow`). They were entirely **undeclared** before, and rows are
    not closed, so a board could drop `overallScore` and still validate while
    the confidence field read nothing. Optional, NOT required — the 2026-10-02
    TS golden snapshot is the authority on required-ness.
  - No TS behaviour changed. Golden 10-02 is unchanged: board 8/39, viable 89,
    mean EV 3.86%.
  - Unrelated but found while verifying: `tools/test_settle_daily.py` has 2
    PRE-EXISTING failures on `main` (`settled 5 vs 4`, `slip_legs 19 vs 18`)
    — reproduced with an identical replay on a stashed tree. Not from this work.

- **2026-10-03 (engine-merge P0 — contract + seam scaffold)** — new
  `packages/engine/src/marketsV3/marketTypes.ts`; `MARKET_LABELS` in
  `oracleBetMarketEngine.ts` is now DERIVED. **The 150-member `MarketType`
  union is gone**: `MARKET_TYPES` is an array, `MarketType` is
  `(typeof MARKET_TYPES)[number]`, and `MARKET_TYPE_CLASS`
  (`Record<MarketType, {label, side, bucket, varianceBand, underLeg}>`) is the
  single table every consumer reads. Consequence: adding a market without
  classifying it is a **build error**, where before the two hand-maintained
  lists (the union and the label map) could disagree — and a label could say
  "Under 2.5" while nothing recorded that the row was Under-barred.
  `side` is proven equal to the live `sideOfMarket()` predicate and `underLeg`
  to the live `isUnderDesc()` regex by `test/marketTypesContract.test.ts`.
  Generated artifacts: `contract/market_types.json` (regenerate with
  `UPDATE_CONTRACT=1`) and `contract/slate.schema.json` (hand-written, validated
  by ajv in vitest AND jsonschema in pytest). New seam modules
  `packages/runtime/src/engineSeam.ts` (the `ORACLE_ENGINE` flag, default `ts`;
  the retired `ORACLE_PYTHON_ENGINE=on` maps to `shadow`, never `python`) and
  `slateKeyMap.ts`. `runTop39Pipeline` now WRITES
  `.tmp/oracle_engine/inputs_{date}.json` (news, platform preds, consensus,
  lake baselines, calibration, strong bar, **the sidecar path and clock actually
  used**) and takes a new `sidecarPath` opt — inert until P8, but the handover
  file exists before the cutover needs it. **No pricing behaviour changed**;
  golden replay is byte-identical (board 8/39, viable 89).
- **2026-10-03 (PR-A lambda hotfix)** — `buildEnsembleLambda` rewritten;
  tests `packages/engine/test/lambdaShrinkage20261003.test.ts`.
  **Shrink ratings, not lambda**: each side's attack/defence rating
  (`scored/L`, `conceded/L`, `L = leagueGpg/2`) is shrunk toward 1.0 by
  `n/(n+RATING_SHRINK_K)`, `RATING_SHRINK_K = 6` (new, in `protocolConstants.ts`),
  BEFORE lambda is built. The old Step 4 pulled BOTH lambdas toward the SAME
  league mean AFTER HFA, erasing supremacy and home advantage (~56% of the gap
  gone at n = 8, and a cliff at n = 10); it is deleted. **Per-side form**:
  `formSide` became `formFactor` returning 1.05/0.95/1.0, and home form now
  multiplies only `lambdaH`, away form only `lambdaA` (one shared factor netted
  a 5W home vs a 1W away to ~1.0 on both). **Continuous market anchor**:
  `marketAnchorMinSamples` is removed; the weight is now
  `marketAnchorWeight · K/(n+K)` on EVERY fixture with a full 1X2, so the
  most-shrunk band (n = 6-9) is no longer a sudden full-weight step and thick
  samples still get a modest anchor. **Recency tilt** `RECENCY_TILT_MIN/MAX`
  (±15%) are now scaled by `n/(n+K)` on thin data. **HFA suppression**
  (`oracleBetMarketSlate.ts`): `venueSplitUsed` requires venueN ≥
  `MIN_PLAYED_FOR_OVERRIDE` on BOTH sides and REAL xG, mirroring
  `sportyBetStats.pickXg`; the old `venueN > 0` test suppressed HFA on
  season-overall goal rates with nothing replacing it. One existing test
  re-pinned: `drawValue.test.ts` "a non-qualifying draw is vetoed" used a cold
  1.0/1.0 profile whose out-of-band draw depended on the deleted deflation; it
  now uses a lopsided model whose draw is genuinely below the 0.20 band floor.

- **2026-10-03 (review round)** — Tests `packages/engine/test/review20261003.test.ts`
  + `packages/runtime/test/review20261003.test.ts`. **Banker tolerance**:
  `boardPoolOf` now treats a fixture as NO BET only when no row is `gatePass &&
  ev > 0` AND no row clears S1's banker track (`passesS1(selectionRowOf(c),
  "banker")`, so EV ≥ `OD1_BANKER_EV_TOLERANCE` −0.5% still boards). **R3**: an
  `analyzeFixture`-level test pins the or-side re-rank (`sideSupportedAlternatives`)
  against resurrecting a VL-7-banned `btts_no`; `boardPoolOf`'s docstring now
  says `a.candidates` is already post-ban. **R5 proxy xG**: `isRealXgSide` /
  `isProxyXgSide` moved to `doctrineLayer.ts` (re-exported by the engine and the
  `@oracle/engine` barrel). `forecastabilityScore`, runtime `scoreCompleteness`
  (10-pt xG weight, `xgMissing`) and `inspectEvent` no longer count `gismo-proxy*`
  xG. **GB**: Goal Bounds team bands reaching `GOAL_BOUNDS_TEAM_TOP` (3) price as
  P(team ≥ lo) — SportyBet's "1-3+" is open-ended; it was priced P(1..3). Labels
  unchanged. **STAKE**: `stakePctV3` takes `pPush`; Kelly is
  `pushAwareKelly` = (pWin·(odds−1) − pLose)/(odds−1). `runSelectionV3` recovers
  pPush from S1's push-aware EV via `pushProbFromEv`.
- **2026-10-03** — Engine audit fixes B4–B7 (branch `bugfix/oracle-audit-2026-10-03`,
  tests `packages/engine/test/audit20261003.test.ts` + `packages/runtime/test/xgSrcMapping.test.ts`).
  All in `marketsV3/oracleBetMarketEngine.ts` unless noted. **B4 proxy xG**: the
  runtime slate mapping (`runtime/oracleBetMarketSlate.ts`) now carries the xG
  `src` tag. New `isProxyXgSide`/`isRealXgSide`: a `gismo-proxy*` row (OLS on the
  same season goals, R²≈0.17) no longer sets `hasRealXg`, so it gets no 40% λ
  blend, no `xg-ensemble` λ-basis (so no uncapped DQS), no DQS +10, no "real xG"
  corroboration or rationale. A row with no `src` still counts as real (older
  producers do not set the tag). **B5 recency tilt**: the W2 block in
  `buildEnsembleLambda` fed each side's OWN recent conceding into its OWN λ.
  Each λ now reads the OPPONENT's defence. Every bound is now
  `RECENCY_TILT_MIN/MAX` = 0.85/1.15 (was 0.65–1.5). On the Den Bosch shape the
  book favourite had flipped (λ 1.66 vs 1.93); after the fix the home side stays
  the λ favourite. **B6 either-half**: `gate5FamilyOf` classifies
  `home/away_either_half` as `side`. The feed has no Yes/No pair for these
  markets, so the grid check cannot run on them. They get a favourite-consistency
  veto instead: a pick on the de-vigged 1X2 underdog is vetoed when the model
  makes that underdog the favourite. **B7 board pool**: new pure
  `isProtocolBannedFamily` (VL-7 BTTS / VL-1 combos), used by the `top` filter,
  the re-rank `sideSupportedAlternatives` (a banned BTTS No re-entered `top`
  through this path) and new `boardPoolOf`. `boardPoolOf` is now the board's pool:
  it drops banned-family rows and every row from a NO BET fixture, judged after
  the ban (same `gatePass && ev > 0` qualifier as `buildEngineAbsoluteSelection`).
  Golden replay: board 9 → 8, viable 434 → 82 (344 dropped rows were gate-passing
  rows with ev ≤ 0 from NO BET fixtures), acceptance 11 passed / 1 xfailed both
  before and after.
- **2026-10-02** — Selection & Delivery overhaul, P0–P7 (branch
  `feature/oracle-overhaul-p6-html-size`; plan `docs/plans/ORACLE_OVERHAUL_PLAN_2026-10-02.md`,
  evidence `docs/evidence/golden/2026-10-02/`, measured table `handoff.md` §0a).
  New **§1b module index** for the modules the overhaul added — every path
  verified to exist before being written down. `packages/engine/src/core/`
  (`devig.ts` + `grid.ts` + `index.ts`) is the shared probability core: margin
  removal (`devigPower` two-way/n-way, `devigShin` 1X2, `devigProportional`
  baseline), the Dixon & Coles grid (`dixonColesGrid`, `GRID_KMAX=8`,
  `modelProbability`), and `blendProbability(q,p,alpha)` shrinking **toward the
  market**. Mirrored by `tools/oracle_engine/core.py` and pinned from both sides
  by `coreParity.test.ts` / `tools/oracle_engine/test_core_parity.py` off the one
  committed `parity_cases.json`. **The live TS pricer does not import it yet** —
  `oracleBetMarketEngine.ts` still routes through its own `devig2`/`devig3` and
  `marginOfMarket`, and `core/devig.ts`'s own header warns the two families are
  not interchangeable (additive vs booksum normalisation), so know which one
  produced a number before citing it. `marketsV3/selectionV3.ts` (Selection
  Policy v3: Value/Banker tracks, Under→AH pivot, `S4_BOARD_CEILING = 39` never
  padded, `ORACLE_SELECTION_V3` default `on`) and `marketsV3/nullMap.ts`
  (absent-field census, must read the sidecar object not the adapter's lossy
  typed projection) are both live and imported by `oracleBetMarketEngine.ts`.
  Runtime side: `slipPolicy.ts` (the **4** booking codes, `buildShadowSlip` +
  `SINGLES_TYPES` deleted) and `deliveryCaption.ts` (all four codes in a ≤1024
  char caption) and `goldenReplay.ts` (frozen 2026-10-02 capture, `pnpm
  replay:golden`) are wired into `top39Pipeline.ts`. **`dualKey.ts`,
  `auditGate.ts`, `calibrationPanel.ts` and `pipelineAlerts.ts` are built and
  unit-tested but have NO call site outside their tests** — flagged as
  built-not-wired in §1b so the next session does not read them as live.
  **Three measured bugs now documented as interpretation rules, not fixes**: (1)
  a raw implied probability was priced as a de-vigged fair (the feed returns
  JSON strings, so `oracleBetMarketSlate.ts`'s `num()` coercion at `:126` is
  load-bearing — without it every de-vig branch falls through to `1/odds`;
  25/27 golden rows were affected); (2) a refunded draw was valued as a full
  win, overstating EV by exactly `p_push·(odds−1)` — one DNB leg shipped as the
  board's best row at +9.5% when the push-aware figure is −21.4%; (3) the
  Under→AH pivot de-vigged against an OVERLAPPING market, manufacturing 38.3%
  where the book charges 6.9%. All three are silent — they look like ordinary
  output — so §1b carries the partner rule (`CATALOGUE_COMPLEMENT`), the
  double-counting DC trio booksum (`Σinv/2`, never `(Σinv−1)/2`) and the
  boundary-coercion rule. **This entry is documentation only** — no source file
  was read-modified by it.
- **2026-10-01** — data-derived STRONGLY bar (branch `feat/v2-one-report-one-engine`). New
  `marketsV3/strongBar.ts` (`parse/set/reset/getStrongBar`, fallback 85/0.65);
  `rankMarket` takes an optional `bar` (default: active bar) and now enforces
  BOTH halves of the conjunction at grading time (overall AND prob — the prob
  floor previously lived only at the row-building call site, which keeps its
  own `getStrongBar()` check as defense-in-depth). Live values come from
  `docs/strong_bar_calibration.json` (calibrated 85 / 0.85, n=14, low
  confidence), applied at pipeline entry by `runtime/top39Pipeline.ts`;
  missing file ⇒ fallback, never silent regression. Tests:
  `packages/engine/test/strongBar.test.ts` (5). Default-bar behavior is
  byte-identical to the old constants.
- **2026-07-21** — Phase 6, LLM demotion formalized (`feat/llm-demotion-defaults`, stateful-rolling-elephant
  plan, final phase). **Confidence sourcing fix** (`decision/index.ts`): `parseDecisionResponse`
  (`:459-461` in the plan's own line-numbering, now `:477+` after this diff) previously stored the LLM's
  self-reported `obj.confidence` verbatim whenever an LLM cascade tier won a fixture's decision — the
  ONE remaining place in the decision pipeline that trusted an LLM's own number instead of the engine's
  math, inconsistent with `deterministicDecide`'s `confidence: top.modelProb` (`:97`) and
  `validateSelection`'s Gate 1.5, which already grounds `odds`/`stake` against the matched `EVMarket`
  rather than the LLM's restated figures. Fix: new `findMatchingMarket(ref, eligibleBets)` (mirrors Gate
  1's market+normalized-side match, kept as an intentional small duplicate rather than a shared export —
  see the function's own header comment for why) resolves the LLM's chosen pick back to its `EVMarket`;
  when found, `confidence` is now `matched.modelProb` — the engine's own model probability for that exact
  market — not the LLM's self-report. `evApprox` (feeds `coerceGrade`'s fallback branch when the LLM's
  `grade` field is missing/invalid) is computed from this same corrected `confidence`, so the fallback
  grade is now also honestly EV-derived rather than riding an LLM-inflated confidence number. Threaded
  through all 4 call sites (`arbitrate` `:426`, Tier-1 local Claude Code `:700`, Gemini `:739`, OpenRouter
  free-tier loop `:808`) — all already had `eligibleBets` in scope. **Deliberately NOT changed**:
  `validateSelection` itself (`:829+`) — its own existing test
  ("passes through grade/confidence/rationale unchanged for a valid pick",
  `packages/engine/test/decision.test.ts:829-841`) pins it to leave `confidence` untouched when a
  `DecisionOutput` is constructed directly, so the fix had to live at the parse boundary instead; the
  cascade's fail-open-to-deterministic behavior on any tier failure is untouched by this change (only
  what `confidence` value gets stored when an LLM tier *does* win). New tests in
  `packages/engine/test/decision.test.ts`. **env.ts default** (`.env.example` only — the code default was
  already correct): `ENABLE_LLM_MARKET_EXECUTOR`'s tri-state parser (`parseLlmExecutorScope`, `env.ts:495`)
  already defaulted unset to `"off"`; `.env.example`'s documented template value was still `true` (`"full"`
  scope — a second full-catalogue LLM pass over every fixture), which real deployments likely copy
  verbatim. Changed the documented default to `unmapped` (per-fixture sweep of ONLY the recoverable
  skip-tail markets v3 couldn't price — `computeTailMarkets`, `marketsV3/feedDictionary.ts:407`) with an
  expanded comment explaining the tri-state contract. **Verified already fully wired, not a stub**: the
  `"unmapped"` scope's `batch/index.ts` wiring (`unmappedTailScope`/`decisionCtxForDecide` splice at
  `:1438-1544`) is real, PR-23-shipped, and covered by
  `packages/engine/test/decision.test.ts`'s "PR-23 unmapped-tail LLM executor scope" suite — confirmed via
  `git log` before assuming any gap. `v3DeterministicDraft` (`env.ts:383`, `ORACLE_V3_DETERMINISTIC_DRAFT`)
  verified unchanged, still defaults on. See `workflows/markets_v3.md`'s env-flag table for the new
  `ORACLE_UNIFIED_SLATE`/`ORACLE_V62_PATTERNS` rows added this same phase (the latter's actual shipped
  default is `"shadow"`, not the `"on"` the original Phase 3 plan text named — verified against
  `packages/runtime/src/env.ts:458`'s live `parseTriState` call before documenting, not copied from the
  plan).
- **2026-07-21** — `gbm.test.ts` feature-count-drift fix (`fix/gbm-feature-count-mismatch`).
  Root cause: `tools/gbm_residual.py`'s `build_features()` gained 25 new columns across three
  separate feature commits (`2682466` FBref squad stats, `079ec00` weather + squad availability,
  `d2b1dd7` 1X2 reverse line movement) inserted mid-schema — between `ahCloseDelta` and
  `h2hHomeWin` — pushing the trained model from 95 to 120 features (confirmed via
  `.tmp/models/gbm_residual.json`'s `learner_model_param.num_feature` and the matching
  `feat_cols` persisted in `gbm_residual_meta.json`, itself a deterministic mirror of
  `build_features()`'s per-row key-insertion order — every column is unconditionally
  initialized to `NaN`/a default per row regardless of lookup-dict availability, so column
  order is stable across retrains, not data-dependent). `packages/engine/src/gbm/index.ts`'s
  `GBM_FEAT_COLS` constant — and `gbm.test.ts`'s three hand-built reference vectors — were
  never updated to match; the model artifact is regenerated weekly by `apps/worker`'s Sunday
  03:00 WAT cron (§6 above), so a freshly-retrained `.tmp/models/gbm_residual.json` on any dev
  box immediately trips `predictGbm`'s length guard. Fix: extended `GBM_FEAT_COLS` to the
  current 120-column order (elo/market-prob indices 0-2/75-77 unchanged since the insertion
  point is after index 89, so the live `execution/index.ts:1866` call site — which sizes `x`
  dynamically off `gbmModel.numFeature`, not `GBM_FEAT_COLS.length` — was never actually
  broken by this drift); regenerated all three `gbm.test.ts` vectors/expected-probability
  triples at 120 length against the real checked-in model via `xgb.XGBClassifier().load_model()
  .predict_proba()` (same ground-truth method the file's own header documents) — no
  zero-padding, no fabricated expected values. `enableGbmResidual` stays `undefined`/off by
  default throughout, so no live pricing behavior changed.
- **2026-07-20** — Phase 4 λ fallback ladder (`feat/lambda-fallback-ladder`, stateful-rolling-elephant
  plan). NEW `marketsV3/lambdaFallback.ts`: `computeLambdaFallback()` — when `computeV3Lambdas`
  (goalsV3/lambda.ts) returns null (zero usable scoring signal for a side), tries progressively
  weaker, honestly-labeled λ sources instead of letting the fixture vanish from the slate: **F1**
  this fixture's own H2H over-2.5 hit rate (Poisson-inverted via bisection), **F2** each team's own
  season O2.5 hit-rate (independent of this pairing), **F3** the league baseline (always resolves —
  `v3LeaguePerTeamAvg` has a hardcoded default floor for any league string), **F4** market-implied via
  the devigged 1X2 book. F1-F3 are independent of the fixture's own odds, so a +EV pick priced off
  them is real; F4 derives λ FROM the fixture's own market, so pricing EV against it is circular —
  `analyzeFixtureMarketsV3` forces every F4-sourced outcome to `outcome:"below_gate"` +
  `gateReason:"lambda_market_implied"` (new `V3AllGateReason` member) so it can never reach
  `evMarkets`/`best`/`v3BestFallback`'s fill-to-39 pool but still surfaces in `v3Watchlist`
  (`outcome !== "done"`), labeled. **F3 always resolving means F4 is defensive-in-depth, not reachable
  through the real ladder today** — documented in-code rather than fabricating a test for it (same
  precedent as the Wave-2/X-carveout unreachable-branch findings below). **F5** (a single scraped O/U
  line's devigged probability, per the original plan) deliberately deferred — F4's devigged-1X2 book
  already covers every fixture that reaches pricing at all (no odds ⇒ no fixture in the pipeline),
  making it a strict superset of F5's coverage for a fraction of the anchored-line-parsing complexity.
  **§3.1b recency blend — found already shipped**, not built this pass: `sportyBetStats.ts`'s
  `blendRecencyScored()` (60/40 recent/season, `stats.recentGoals.{home,away}.scored_avg` with a
  form-string-decay fallback) was wired into `buildStatsOverride`'s `scoredPer90H/A` — which feeds
  `V3LambdaInput.homeScoredPer90/awayScoredPer90` directly — by the concurrent SportyBet
  stat-coverage session (`062b3e9`, same day) before this phase started; confirmed via `git log --
  packages/runtime/src/sportyBetStats.ts` rather than assumed. Not literally "venue-split" last-5 (the
  sidecar's `form.last5` is each team's last 5 matches overall, not filtered to home-only/away-only
  meetings — that specific cut of data does not exist in the Sportradar gismo feed) — using the real,
  honestly-labeled team-level recency signal instead of fabricating a venue-conditioned one that isn't
  scraped, per the plan's own explicit "verify the data exists first" gate. New tests:
  `test/lambdaFallback.test.ts` (11 per-rung unit tests) + 2 `marketsV3.test.ts` integration tests
  (zero-stats fixture yields an F3-labeled result instead of null; fully-statted fixture leaves
  `lambdaBasis`/`lambdaLabel` undefined — byte-identical to pre-Phase-4 output).
- **2026-07-16** — patterns-engine Wave 2, three phases stacked on Wave 1 (PR #69, merged): Phase 2
  (`feature/patterns-engine-wave2-gate`, `7810b38`), Phase 3 (`feature/patterns-engine-wave2-ah-pivot`,
  `41e98a8`, stacked on Phase 2), Phase 0 (`feature/patterns-engine-wave2-telemetry`, `fad1afc`, stacked
  on Phase 3) — not yet pushed/PR'd as of this entry, see handoff.md for exact commands.
  **Phase 2 — pattern-backed class-edge relaxation** (`evGate.ts`): `gateAllMarkets` gains
  `patternMode`/`patternBacked`/`patternStrength` opts. **The repo's SECOND deliberate gate
  relaxation** (after the X-carveout below) — relaxes ONLY `CLASS_GATE_BLEND`'s `minAdjEdgeBlend`,
  scaled by the Wave-1 detector's strength (`PATTERN_MIN_STRENGTH=0.3` floor, up to 50% relaxation at
  strength 1.0 via `PATTERN_EDGE_RELAX_MAX=0.5`). Every other bar (EV%, max odds, the raw absolute/
  relative caps, the noise gate) stays at full strength; adds an explicit `ev > 0` value floor ON TOP
  of the standard `blendEV >= evFloor` check (defensive-in-depth — provably redundant today since
  `evFloor` is always 0 and `blendEV < ev` whenever `rawEdge > 0`, but holds the line if `evFloor` is
  ever loosened below zero at a future call site). Three modes (`ORACLE_V3_PATTERNS`, default
  `shadow`): off (byte-identical), shadow (tags `patternRelaxed:"shadow_pass"`, never admits), on
  (admits, confidence floored at "medium", boosted by strength via `patternConfidence`).
  `analyzeFixtureMarkets.ts`'s `buildFixturePatternInput`/`sideMatches` build the per-fixture
  `PatternInput` and conservatively match each priced outcome's family+side against the detector's
  top pattern (anchored `descParse.ts` parsers — `sideOfDesc`/`dirOfDesc`/`lineOfDesc`, never a
  substring match; AH/DNB matching is side-only/line-insensitive, a documented limitation deferred to
  Phase 3's line-selection scope). **Fill-to-39**: `batch/index.ts` derives `v3BestFallback` (a
  fixture's best +EV candidate that failed ONLY the class_edge bar — `outcome==="below_gate" &&
  gateReason==="class_edge"`, NOT merely `outcome!=="done"`) for the slate pool
  (`slateOutputs.ts`'s tiered `buildMarketsV3SlateOutputs`, gate survivors always outrank fallbacks).
  **Independent Opus adversarial review caught a critical pre-merge bug**: the first fallback-filter
  draft used `outcome !== "done"`, which also admitted `"capped"`/`"noise"` outcomes — re-opening the
  exact fake-longshot-edge door (2026-07-09 HSH incident) the raw-edge caps exist to close. Fixed
  before commit; regression tests added (`marketsV3BatchIntegration.test.ts`). The review also found
  and fixed a corners line-match substring bug (`analyzeFixtureMarkets.ts`'s `sideMatches` now uses
  anchored `lineOfDesc`, not `.includes()`).
  **Phase 3 — Under→Asian Handicap pivot** (owner rule: NEVER recommend an Under market):
  `analyzeFixtureMarketsV3` unconditionally strips every `goals_ou`/`team_total` Under `EVMarket`
  entry before the final rank sort — not gated behind any flag or the legacy `LOW_SCORING` regime
  classifier. Deliberately does NOT synthesize a replacement price via `math/index.ts`'s
  `detectLowScoringRegime`/`asianHandicapPivot` (a documented, deliberate deviation from that
  function's literal mention in the original brief) — those recommend a theoretical AH line with no
  guaranteed real offered odds, and pricing an EV against odds nobody offers would be dishonest
  real-money math. The genuine "pivot" is structural: real `asian_handicap` outcomes are already
  priced+gated in the same per-outcome loop as every other market, so one already competes honestly
  in `evMarkets` on its own merit whenever it clears the gate — stripping the Under just lets it (or
  any other genuine survivor) surface as `best`. "Never drop": no fabrication — `best` is `null` when
  nothing else cleared the gate, same as any gate-dry fixture. `assessments`/`capped` stay untouched
  (Unders remain visible there for transparency). Also closed a cross-phase gap: Phase 2's
  `v3BestFallback` filter (sources from `assessments` directly, entirely outside this evMarkets-level
  strip) needed the identical `TOTALS_FAMILIES`+`dirOfDesc==="under"` exclusion added, or a near-miss
  Under could re-enter the actionable pool through the fill-to-39 back door.
  **Phase 0 — streak/last5Pts telemetry**: wires the sidecar's `form.streak` (signed win/loss run,
  direct passthrough) and `form.last5` (new `last5Points()` sum: 3/win+1/draw+0/loss) into
  `PatternInput.streakH/A`/`last5PtsH/A`, mirroring the existing `refereeCardsRate` 4-hop wiring
  precedent (`sportyBetStats.ts`'s `StatsOverride` → `RunState.telemetry` → `buildV3Input` →
  `V3AllMarketsInput` → `buildFixturePatternInput`). `h2hOversRate` (also named in the original brief)
  is explicitly deferred — it requires modifying the separate, rate-limited `h2h.ts` external-API
  module (its own 6h-cache/20-job-cap/football-data.org quota concerns), scoped out as its own
  follow-up rather than folded into this already-large wave.
  New tests: `patternGate.test.ts` (8, isolated gate-math invariants with hand-derived numeric
  scenarios), `patternsIntegration.test.ts` (3, full-pipeline integration),
  `underAhPivot.test.ts` (5, Under-strip/AH-survival/never-drop/never-fabricate/transparency,
  odds independently verified against a standalone Poisson/devig/gate replica before being committed).
  Engine 939/939, runtime 679/679, worker 65/65 at every commit; typecheck + biome clean throughout.
- **2026-07-11** — X-carveout (branch `feature/x-carveout`), same day, later than the Wave-4-accuracy
  entry below. New tri-state flag `ORACLE_V3_X_CARVEOUT` (config `v3XCarveout`; `off`/`shadow`/`on`,
  **default off**) — **the repo's FIRST deliberate gate relaxation** (patterns-engine Wave 2 above adds
  a second); every other flag in this codebase only raises bars. Background: Wave-4's
  `ORACLE_V3_BLEND_PRICING` made Class X exotics unreachable by
  construction (raw-space −5pt exotic penalty vs blend-space edges: max rawEdgeBlend=0.40×0.12=0.048,
  minus 0.05 ⇒ can never reach X's 0.02 blend floor). This carve-out re-evaluates ONLY the blend-edge
  floor, with the raw-space penalty rescaled into blend units (`X_CARVEOUT_PENALTY_RESCALE=1/3`, the
  same raw→blend ratio the class bars already use) — every other X bar stays at full strength and is
  NOT relaxed: `maxOdds≤15`, `blendEV≥12%`, the EV floor, raw absolute/relative edge caps + the noise
  gate (untouched, evaluated first, exactly as before), and the heightened-fixture X-exclusion
  (untouched). Additionally gates on data-quality conviction: confirmed real xG AND
  completeness≥0.8 (`X_CARVEOUT_MIN_COMPLETENESS=0.8`, ⇒ wModel≥0.37/0.40). Reachable window is
  deliberately narrow — shortish-odds exotics (roughly 3.0–3.5) with near-cap raw edge and near-full
  data quality; at long odds the 30% relative raw cap keeps X unreachable regardless. `shadow`: tags
  would-pass assessments (`xCarveout:"shadow_pass"`, carried into `V3AssessmentStat` for slate reports)
  without changing any outcome — this is the required first step. `on`: admits qualifiers, but pins
  `confidence:"medium"` (floor band, never higher) — a carve-out pick is never treated as high-confidence
  regardless of its raw numbers. Admitted picks stake/rank on `adjustedEdgeCarveout` (the rescaled
  carve-out edge, ≥0.02 by construction; `analyzeFixtureMarkets` swaps it in as the primary
  `adjustedEdge`) — the standard `adjustedEdgeBlend` is ≤ −0.002 for every X candidate and would
  zero-Kelly + bottom-rank the pick (Opus review finding, fixed pre-merge); shadow rows carry the
  same field as the counterfactual for ledger analysis. **Promotion bar is ledger evidence accumulated from shadow-tagged
  assessments across real slates — never a hand-flip**, same discipline as every other shadow-gated
  flag in this table (`ORACLE_V3_RATINGS`, `ORACLE_SHARP_FEED`; `ORACLE_CALIBRATION_LEDGER` joined
  them on 2026-07-10 but was promoted to default `on` by the owner flip-on 16a8fc3 on 2026-10-01).
  Implemented in `packages/engine/src/marketsV3/evGate.ts` (constants `X_CARVEOUT_PENALTY_RESCALE=1/3`,
  `X_CARVEOUT_MIN_COMPLETENESS=0.8`), threaded `env.ts` → `OracleConfig` → `buildV3Input` →
  `gateAllMarkets`; new test file `packages/engine/test/xCarveout.test.ts`. See
  `workflows/markets_v3.md`'s env-flag table for the full row.
- **2026-07-11** — Wave-4-accuracy (branch `feature/wave-4-accuracy`). Fixes the 2026-07-10 live
  pathologies. **Kelly staking wired** — `analyzeFixtureMarketsV3` picks now carry real
  `optimizedKelly` stakes via `v3AssessmentsToEvMarkets` (was hardcoded `stake:0` → every pick
  reported 0.0% Kelly). **Market-anchored blend pricing on ALL candidates** (`ORACLE_V3_BLEND_PRICING`,
  default on) — `evGate.ts` gains `CLASS_GATE_BLEND`/`CLASS_GATE_BLEND_HEIGHTENED` (rescaled ~1/3 raw
  bars; heightened ×1.30; Class X unreachable by construction (later same-day: default-off
  `ORACLE_V3_X_CARVEOUT` carve-out — see entry above)); gates/EV/confidence/ranking/stake use
  blended values, caps+noise stay on RAW edge (hard invariant). Kills fake soft-market edges (HSH).
  **Totals empirical blend** (`ORACLE_V3_TOTALS_EMPIRICAL`, default on) — goals O/U 1.5/2.5/3.5 blend
  hit-rates (goals counter only). **Eligibility rework** (`goalsV3/eligibility.ts`) — league whitelist
  demoted to non-gating `off_whitelist`; WC/internationals included; friendlies restricted to
  goals-Over markets (not discarded); derby→heightened. **News intel keyless** + real yield reporting.
  **Booking** anchored matcher (no wrong-market binds). **v5.1 prompt doc** + parity tests
  (`packages/{engine,runtime}/test/promptDocParity.test.ts`) make doc/constant drift a CI failure.
- **2026-07-10** — Refactor Wave 3, WS3-C hygiene sweep (branch `feature/wave-3`, P2-2/P2-3,
  comment-only — no executable-logic changes). `math/index.ts`: distinguished the §8.2 Skellam
  cross-check's Wilkens (2026) citation — **verified** (standard result: independent-Poisson goal
  margins are Skellam-distributed by construction) and correctly gated off-by-default behind
  `useSkellam` (`types.ts:200`, default `false` — historical: the owner flip-on
  16a8fc3 on 2026-10-01 promoted this to default `true`, matching `env.ts`
  `useSkellam: env.ORACLE_USE_SKELLAM?.toLowerCase() !== "off"`) — from
  `adaptiveVarianceRegime` (Antila 2024) and
  `leeRecoveryConstraint` (Lee 2025), which **stay flagged as house defaults**: both run
  UNCONDITIONALLY every pricing pass (no opt-out flag, feeding `execution/index.ts`'s
  `drawdownPenaltyFinal` via `_bindingRisk`) and neither citation/heuristic has been independently
  validated against ORACLE's own resolved-bet ledger. All three variants' doc comments now state
  their promotion bar explicitly: the same walk-forward/`significanceAcceptGate` treatment
  (minN=300, effect bar) already used to gate the ratings/GBM dormant variants. `gbm/index.ts`:
  added the same explicit gate pointer directly on `blendGbmIntoFp` (previously only stated at the
  module header) — do not wire a call site until `.tmp/models/gbm_residual_meta.json`'s
  `gate_passed` flag is true. `rag/index.ts`: found and documented a previously-unflagged dormant
  module — `PostmortemRegistry`/`postmortemRegistry` (pre-seeded with 4 confirmed 2026-03-10
  losses) has **zero live call sites** for `.check()`/`.formatWarning()` outside its own unit
  tests (verified via call-site grep across `packages/`), same unwired status as `safety/
  index.ts`'s `weighReversibility` (§5.6 below) — now documented at the class definition rather
  than silently assumed live. `safety/index.ts`: added the exact S02-S05 activation bar the
  existing `sharpSignalsEnabled` gating was missing — per Wave 2's WS2-C spec, `sharpFeedVerified`
  may only flip true after `runtime/sharpFeed.ts` demonstrates >=95% pick coverage over 7
  CONSECUTIVE slates (not a single clean slate); stated on both the SIGNAL TABLE comment and the
  `scoreMarket` parameter doc so it can't drift out of sync. No citations found needing correction
  in `safety/index.ts` (none present) or `rag/index.ts` (none present beyond well-known Benford's
  Law, unattributed to a specific paper by design). Module-index table above gained a row for
  `safety/pipeline.ts` (new this wave, WS3-A — not otherwise this workstream's file to edit).
- **2026-07-10** — Refactor Wave 2 (branch `feature/wave-2`, multi-workstream).
  **Per-segment calibration** (`calibration/index.ts`): `ORACLE_CALIBRATION_LEDGER=segment`
  mode accumulates `{n,wins,pSum}` factors scoped to `ORACLE_CALIBRATION_EPOCH_START`
  (default `2026-07-10`, the Wave-1 P0-2/P0-3 pricing-behavior boundary) so
  pre-epoch records don't poison segment factors derived from the new
  blend/penalty pricing. **pi-ratings blend, WS2-B, built but UNWIRED**
  (`ratings/index.ts`, `goalsV3/lambda.ts`, new `ratings/walkForward.ts`):
  `TeamRatingsEngine`'s `PiStore` gained a per-team `n` sample counter
  (`getPiN`, incremented in `updatePi`, missing `n` on old persisted data
  defaults to 0); new pure `ratingsXgd(homePi, awayPi)` derives a
  goal-difference-ish signal reusing `updatePi`'s own `/3` tanh
  normalization, and `buildRatingsLambdaInput(engine, home, away)` packages
  `{ratingsXgd, ratingsN}` for a caller. `goalsV3/lambda.ts`'s
  `V3LambdaInput` carries `ratingsXgd`/`ratingsN`; `computeV3Lambdas` gained
  a THIRD blend factor (after goals+xG, before HFA) behind
  `opts.ratingsBlend` (default **false**, opposite default of `xgBlend` —
  brand-new live-pricing input, opt-in only), weighted by new
  `ratingsBlendWeight(n, shrinkN)` = `min(0.25, 0.25) * n/(n+shrinkN)` — a
  HARD 0.25 ceiling that only asymptotically approaches, never reaches,
  unlike `xgBlendWeight`'s 0.5-ceiling linear ramp that hits its cap exactly
  at n=shrinkN. New `ratings/walkForward.ts` (`runRatingsWalkForward`)
  wraps `rankedProbabilityScore` + `significanceAcceptGate` into a reusable
  baseline-vs-candidate RPS harness. **As of this entry, NONE of this has a
  call site anywhere in `batch/`/`execution/`/`goalsV3/`/`marketsV3/`** —
  `opts.ratingsBlend` is never passed `true` by any caller yet, so
  `computeV3Lambdas`'s live output is unchanged. `ORACLE_V3_RATINGS`
  defaulting to `shadow` and actually wiring `buildRatingsLambdaInput` +
  `opts.ratingsBlend: true` into a real call site is explicitly Wave-3 scope,
  gated on the walk-forward harness clearing its +0.002 RPS bar against real
  historical data first (see `buildRatingsLambdaInput`'s own JSDoc for the
  exact contract). **Sharp feed + CLV persistence**
  (`runtime/sharpFeed.ts`, new `tools/fetch_sharp_odds.py`): sharp-reference
  odds capture (Odds API primary + Playwright/Google-AI-Mode fallback) gated
  `ORACLE_SHARP_FEED` (default `shadow`), persisting CLV records without yet
  flipping `sharpFeedVerified`. **v5 prompt adoption** (`decision/index.ts`):
  decision-layer prompt cascade updated to the v5 spec. **Telemetry additions
  (WS2-E, this entry's author)**: `runtime/columnFillReport.ts`'s
  `buildColumnFillReport()` — pure per-slate stats/xG/odds column-fill
  counter, run pre-pricing so data gaps are visible before completeness
  downgrades happen silently; `swarm/index.ts`'s `computeDisagreementRate()`
  — unweighted worker-dissent fraction, a second diagnostic alongside
  `SwarmResult.divergence`'s confidence-weighted metric, exported for a
  future ledger call site; `apps/worker/src/index.ts`'s new GBM
  re-validation cron (Sunday 03:00 WAT, internally gated to ~4 gameweeks) —
  runs `tools/gbm_residual.py` and logs the RPS-delta verdict vs the +0.002
  accept gate; **strictly read-only w.r.t. config** — it never flips
  `ORACLE_V3_RATINGS` or any other flag regardless of the result. See
  `workflows/markets_v3.md`'s flag table for the three new Wave-2 flags
  (`ORACLE_CALIBRATION_EPOCH_START`, `ORACLE_V3_RATINGS`, `ORACLE_SHARP_FEED`).
  **Known Wave-2 gap** (not this workstream's to close): `FixtureJobSuccess`/
  `BatchResult` (`batch/index.ts`) carry no per-fixture `safety.killCounts`
  or `evGate.gateReason` tally — the daily fixture report
  (`runtime/dailyFixtureReport.ts`) also runs at 09:30 WAT, before the
  09:35 WAT pricing batch even executes, so it structurally cannot surface
  either signal without either (a) a new post-batch report call site, or
  (b) wiring into `runtime/report.ts` (the report that already receives
  `BatchResult`) instead.
- **2026-07-10** — Refactor Wave 1 (branch `feature/wave-1`, 6 commits). **P0-2
  market-anchored blend** (`marketsV3/evGate.ts`): `gateAllMarkets` now computes
  `wModel = min(0.40, 0.15 + 0.15·completeness + 0.10·realXg)`,
  `pBlend = (1−w)·q_fair + w·P_model`, `blendEdge = pBlend·odds − 1` on every
  assessment; a **mandatory `blendEdge ≥ +5%` gate fires at odds ≥ 4.00** on top
  of the Class L/X bars (the longshot-inflation fix), tagged `model_hot_longshot`
  when it kills. `below_gate` is now reason-tagged (`gateReason`). `evFloor` is
  finally passed at the `analyzeFixtureMarkets.ts` call site (was defaulting to 0
  — latent bug). Flag `ORACLE_V3_BLEND` (default on; fields persisted in all
  modes). **P0-3/P0-4 safety** (`safety/index.ts`, `execution/index.ts`):
  MLSafetyFilter hard rejects (S1 odds-band, S7 low-xG, S11 derby/injury, S13
  upset-league, S16 sharp-fade, S17 miscalibration, draw-risk) become
  market-**family** stake downgrades via new `familyPenaltyMultiplier`, applied
  in `_run` after `MLSafetyFilter.evaluate({ mode })`; hard rejects survive only
  under `ORACLE_SAFETY_MODE=legacy` (rollback). Per-filter kill telemetry
  (`filters[]` + `killCounts`, previously built and discarded). `S01` is now
  graduated + sign-aware (≤5pt +3, 5–8pt 0, >8pt **−3**), reconciled with S14's
  `[NEGATIVE_EV_ALERT]`. S02–S05 zero-weighted until `sharpFeedVerified`.
  `weighReversibility` deleted (was dead). **LLM cascade** (`llm/`,
  `decision/index.ts`): local Claude Code CLI pinned to **Opus** (owner
  instruction), then Gemini 3.5 Flash, then OpenRouter **free tier** (GLM-5.2 →
  DeepSeek V4-Pro → V4-Flash → Gemma 4, each unverified `:free` slug backed by a
  verified free substitute); GLM-5.2 shadow path retired. Companion runtime work
  (P1-3 feed integrity, worker merge, v5 four-output delivery) lands in
  `@oracle/runtime` / `apps/worker` — see `workflows/markets_v3.md`.
- **2026-07-09** — PR-25 item 2: referee-assignment fetcher + cards shadow
  diagnostic. `tools/compute_referee_cards.py` (new) aggregates
  `.tmp/backfill/*.csv`'s existing `Referee`/`HY`/`AY`/`HR`/`AR` columns
  (zero new scraping) into a per-(league, referee) empirical-Bayes shrunk
  cards-per-game rate (count-based, NOT points-weighted — see the file's
  header for why that matters for unit-compatibility with the shadow
  diagnostic below), keyed by a first-initial+surname normaliser that
  bridges football-data.co.uk's abbreviated names ("R Jones") and
  premierleague.com's full names ("Rob Jones"). `tools/fetch_referee_
  assignments.py` (new) scrapes premierleague.com's "Match Officials for
  Matchweek N" articles (EPL only) — Playwright-required despite the
  referee text being static HTML, because the fixture/team-name half of
  each assignment only resolves via a client-side-rendered
  `embeddable-match-card` widget (verified live against a real matchweek
  page); no automated "find this week's article" discovery yet (documented
  limitation, not silently glossed over — see that file's header). Both
  fail-open (empty output, exit 0) per this repo's "missing data is never a
  blocker" convention. `scrape_fixtures.py`'s `enrich_sportybet_events` now
  merges a fixture-level (not home/away-split — one referee, both teams)
  `referee` block into the sidecar the same way as the existing xg/
  availability/weather tables. `sportyBetStats.ts`'s `StatsOverride` gained
  `refereeCardsRate`/`refereeName`/`refereeCardsRateSrc`, ungated like
  restH/restA (independent external data, not a team-sample statistic).
  New `marketsV3/refereeCardsShadow.ts` (`shadowRefereeCards`) — shadow-only
  (see `finishingRegression.ts`/`skewShrink.ts` precedent), compares the
  live cards Poisson model's total mean (`V3CardsMeans.total`) against the
  referee's independent rate and flags >15% divergence;
  `analyzeFixtureMarketsV3` computes it unconditionally (no new flag) and
  attaches it as `V3AllMarketsResult.refereeShadow` — never affects
  `ctx.cards`/`evMarkets`/`best`. Coverage caveat: EPL-only, so this fires
  far less often than skewShrink/finishingRegression.
- **2026-07-09** — PR-25 item 4: npxG/xAG as distinct shadow signals.
  `tools/build_xg_table.py` `_load_fbref_xg()` now also derives per-match
  `npxgf`/`xagf` (non-penalty xG / expected-assisted-goals) from
  `fetch_fbref.py`'s already-computed columns — zero new scraping.
  `scrape_fixtures.py` `_xg_for()` passes them through into the sidecar's xg
  block; `sportyBetStats.ts` surfaces `npxgfH/A`/`xagfH/A` on `StatsOverride`;
  `goalsV3/lambda.ts` `V3LambdaInput` carries `homeNpxgf`/`awayNpxgf` (NOT
  consumed by `computeV3Lambdas` — diagnostic input only). New
  `marketsV3/finishingRegression.ts` (`shadowFinishingRegression`) shadow-
  evaluates a team's actual scoring rate against its FBref npxG rate and
  flags >25% divergence; `analyzeFixtureMarketsV3` computes it unconditionally
  (no new flag, matching `skewShrink.ts`'s precedent) and attaches it as
  `V3AllMarketsResult.finishingShadow` — never affects lambdas/evMarkets/best.
  Coverage caveat: npxgf/xagf are FBref-only, absent for Understat/FotMob/
  Sofascore/AI-mode teams, so this fires far less often than skewShrink.
- **2026-07-08** — full-audit P3 per-league HFA. `tools/compute_league_baselines
  .py` now also fits per-league HFA (m = √(home gpg / away gpg), clamped
  [1.0, 1.30]) into the same JSON's `hfaByName`; `runtime/env.ts` `loadLakeHfa()`
  loads it into `config.v3HfaByLeague` when `ORACLE_V3_LAKE_HFA=on` (default off).
  `batch/index.ts` `buildV3Input` picks `v3HfaByLeague[job.league] ?? v3Hfa` for
  the all-markets λ HFA term (`opts.hfa` in `lambda.ts`, unchanged). Goals-only
  path still passes no HFA (pre-existing gap). Default off ⇒ global `v3Hfa`.
- **2026-07-08** — audit P0-2 lake baselines wired into the λ core.
  `goalsV3/lambda.ts` `v3LeaguePerTeamAvg` gained a third `lakeBaselines?`
  param (lookup order: ID-keyed override → lake-by-name → static
  `V3_LEAGUE_BASELINES` → `LEAGUE_PARAMS` → default); `computeV3Lambdas` opts
  and both `V3AnalyzeInput`/`V3AllMarketsInput` carry it, threaded from
  `config.v3LakeBaselines` in `batch/index.ts` + worker `goalsV3Pipeline.ts`.
  Loaded by `runtime/env.ts` `loadLakeBaselines()` from
  `.tmp/oracle-store/league_baselines.json` (produced by
  `tools/compute_league_baselines.py`) only when `ORACLE_V3_LAKE_BASELINES=on`
  (default off ⇒ static-only, byte-identical). Fails open to static on any load
  miss. See `workflows/markets_v3.md` env-flag table.
- **2026-07-08** — skill created. Navigation core (module index, pipeline
  shape, math quick-ref, Kelly-cap doc gap closed, EV-gate per-class
  correction) + first-ever documentation of `safety/`, `rag/`, `swarm/`,
  `ratings/` (dormant), `gbm/` (gated off, unwired). Companion fix: corrected
  the blanket "ev > 0.04" claim in `workflows/oracle_decision_rubric.md`
  (lines 24, 82).

**Maintenance**: if a PR touches
`packages/engine/src/{core,math,goalsV3,marketsV3,safety,calibration,ratings,rag,swarm,gbm}/**`,
update this skill's module-index table (§1/§1b) and/or add a changelog row here
(see `.claude/rules/git-workflow.md`'s PR self-review checklist, rule 4). Line
numbers cited throughout are a map, not gospel — grep the symbol name to
confirm before trusting a constant, and check a module path exists before
adding it to the index.
