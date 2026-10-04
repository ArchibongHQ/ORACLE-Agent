# ENGINE ROLES (v2 Phase 4 — owner ruling in chat 2026-09-30: literal single
# Python codebase as the canonical DIRECTION. Selection & Delivery overhaul
# 2026-10-02: shared probability core + cross-language parity — see §Core.)

## Canonical target: `tools/oracle_engine/` (Python, single codebase)

Status 2026-10-02: **wired into the delivery pipeline** (this replaces the
earlier "runnable and smoke-tested but NOT yet wired — no app, cron, or tool
invokes it" status).
**P8 update (2026-10-04) — supersedes the paragraph this replaced.** The
pre-slate `oracle_indep_run` call and `applyPythonBoardAgreement` (the
agreement-first reorder merge) are deleted. `runTop39Pipeline` now calls the
`runEngineSlate` facade (`packages/runtime/src/engineSlate.ts`), switched by
`ORACLE_ENGINE=ts|shadow|python` (default **`shadow`**; legacy
`ORACLE_PYTHON_ENGINE=on` maps to `shadow`). The Python engine **decides only in
`python` mode**; in `shadow` the TS engine decides and the comparison lands in
`.tmp/oracle_engine/shadow_diff_{date}.json`. Any Python failure (exit, timeout,
schema or contract violation) ships the TS board stamped `engineFallback:"ts"`;
`pythonEngineHealth` tracks the fallback rate. The legacy `oracle_indep_run` still
runs once at the tail of each live run, only to feed the crown-replay accrual.
The stricter dual-key gate (`applyDualKey`, `packages/runtime/src/dualKey.ts`)
is built and tested but not wired.

The Python side is now drift-locked: `tools/oracle_engine/SOURCE_MANIFEST.md`
carries a sha256 per module and `tools/oracle_engine/test_manifest.py` fails CI
if any file changes without the manifest being updated. The legacy
`oracle_goals_*` family was NOT merged (retired).

ONE objective: for each fixture, crown the best bet market. **The default
crown mode changed on 2026-10-01** — `ORACLE_CROWN_OBJECTIVE` now defaults to
`ev` (`oracle_indep_run.py:1033`): EV leads, support is the tiebreak, a group
whose best shrunk edge is not positive cannot champion, and NO BET is a
first-class outcome. Explicit `ORACLE_CROWN_OBJECTIVE=support` restores the
legacy byte-identical behaviour (family championship on `weightedSupport`,
tiebreaks shrunk edge → score) for rollback. A doc that says "crown ==
max weightedSupport" without naming the mode is now half a claim.

| Module | Role |
|---|---|
| `oracle_indep_run.py` | deterministic runner: analyze → gate → crown → select → ledger |
| `oracle_indep_markets.py` | market pricing from shared lambdas |
| `oracle_indep_model.py` | Poisson core, shrink, de-vig |
| `core.py` | **the shared probability core** (§Core) — Poisson/DC grid, de-vig power + Shin, market margin, the calibration shrink |
| `golden.py` | frozen-capture loader (`--sidecar` / `--now`), mirrors `packages/runtime/src/goldenReplay.ts` |
| `oracle_indep_signals.py` | green-flag/datapoint signals + weights |
| `oracle_indep_hygiene.py` | trim/census/anomaly hygiene |
| `oracle_indep_selftest.py` | engine self-test |
| `test_selector.py` | one-objective proof: crown == the mode's objective |
| `test_core_parity.py` | the cross-language parity contract (§Core) |
| `test_manifest.py` | the drift lock (hashes vs `SOURCE_MANIFEST.md`) |
| `SOURCE_MANIFEST.md` | per-module hashes + the changelog of post-merge edits |

Merged verbatim from Repo A (`ORACLE/scripts/oracle_indep_*.py`) 2026-09-30;
only sibling imports were rewritten to relative package imports.

## Core: `packages/engine/src/core/` ⇄ `tools/oracle_engine/core.py`

[2026-10-02 overhaul P2 + P4/T1] One implementation of the margin-removal and
grid arithmetic, mirrored in Python so a disagreement between the two engines
is a bug in one of them rather than an argument about which book is "right".
Pure arithmetic: no env, no clock, no I/O.

| TS | Python | Role |
|---|---|---|
| `core/devig.ts` | `core.py` `implied_probabilities` / `margin_of` / `devig_power` / `devig_shin` / `devig_proportional` | margin removal; `DevigInputError` on a non-finite, empty, or ≤1 book — a bad book is loud, never silently normalised |
| `core/grid.ts` | `core.py` `poisson_pmf` / `dixon_coles_grid` / `model_probability` / `blend_probability` | Dixon & Coles (1997) grid, truncated at `GRID_KMAX = 8`; `blend_probability(q, p, alpha)` shrinks **toward the market** |
| `core/index.ts` | — | barrel |

Parity contract: `docs/evidence/golden/2026-10-02/parity_cases.json`, asserted
from both sides of the same file — `tools/oracle_engine/test_core_parity.py`
(Python within 0.5pp) and `packages/engine/test/coreParity.test.ts` (TS).
`oracle_indep_run.py:40` imports `core.py`, so the Python engine prices
through it.

**The live TS pricer does not.** `oracleBetMarketEngine.ts` still routes through
its own `devig2` (`:262`), `devig3` (`:253`), `readDcTrio`/`dcTrioFair`/
`dcTrioMargin` (`:301`/`:314`/`:323`) and `marginOfMarket` (`:5140`). The two
families are **not interchangeable** — `core/devig.ts`'s own header says the
legacy `devig2`/`devig3` subtract an EQUAL SHARE of the margin (additive) while
`devigProportional` normalises by the booksum (multiplicative). So a number on
the delivered board may have come from either family; know which before citing
it.

### De-vig: the partner is the other side of the SAME market

Getting this wrong is silent — the result still looks like an ordinary de-vig.
Three rules, all load-bearing:

1. **Two-way pair.** `over25` ↔ `under25`, `ah_home_plus05` ↔
   `ah_away_minus05`, `dnb_home` ↔ `dnb_away`. The canonical table is
   `CATALOGUE_COMPLEMENT` (`oracleBetMarketEngine.ts:4575`) — reuse it, never
   hand-pair. The AH ladder has no table of its own: a ladder row *is* the
   whole two-way market, so its partner is `ladder[key][otherSide]`, the other
   side of the **same row** (`ahPivotRungs`, `:8297`).
2. **Double-counting trio.** Double Chance (1X/12/X2) covers the outcome space
   **twice**, so its implied probabilities sum to 2, not 1. Booksum is
   `Σinv/2`, fair is `2·invᵢ/Σinv`, margin is `Σinv/2 − 1`. It is **not**
   `(Σinv−1)/2`, which halves the overround instead of taking the booksum — a
   real 6.8% margin read as **56.8%**, and every DC row was then refused by the
   12% Value / 10% Banker margin bar for a phantom reason. The same trio also
   owns its own de-vig family (`devig2`/`devig3` do not apply to it).
3. **Typed odds must be NUMBERS at the sidecar boundary.** SportyBet returns
   prices as JSON **strings**; the scraper stores them verbatim. A consumer
   that accepts only `typeof v === "number"` maps every typed odds block to
   `{home: undefined, away: undefined}`, and every de-vig branch then silently
   falls through to `qFair = 1/odds` — the **raw implied** probability, priced
   as if it were the fair. Coerce at the boundary
   (`oracleBetMarketSlate.ts`'s `num()`, `:126`); a silent `undefined` is the
   worst possible failure mode for a price.

The tell for a wrong partner or a wrong booksum is a **margin far outside the
book's real range**. Cross-check any two-way fair against a *different market
expressing the same claim* — "AH Home +0.5" is `P[home wins or draws]` = DC 1X,
and the two must agree. That check is how both live bugs were caught.

## Three measured defects that change how a number should be read

Found by measuring the golden replay (`pnpm replay:golden`, frozen 2026-10-02
capture, 224 events), not by reading the code. Each was quietly manufacturing
picks; each is now a rule rather than a fix.

- **A raw implied probability priced as a de-vigged fair** — the string-odds
  coercion above. 25 of 27 shipped rows priced their edge against `1/odds`;
  the Eldense DNB fair moved 0.4878 → 0.4515 and its EV +15.6% → +9.5%.
  Read any edge as "model minus the **margin-free** price" or not at all.
- **A refunded draw counted as a full win.** `ev = prob·odds − 1` ran for
  push-capable rows too, overstating EV by exactly `p_push·(odds−1)`. The
  Eldense DNB leg shipped as the board's best row at +9.5% EV when the
  push-aware figure (`p_win·odds + p_push − 1`, `pushAwareEv`,
  `selectionV3.ts:321`; `pushAwareEvLeg`, `oracleBetMarketEngine.ts:8724`) is
  **−21.4%** — a 31pp overstatement. A row with a push leg is not comparable
  to a row without one.
- **An AH pivot de-vigged against an OVERLAPPING market.** `ah_home_plus05`
  (= 1X) was paired with `ah_away_plus05` (= X2); both cover the draw, so they
  are not complementary. 38.3% reported against a book that charges 6.9%.
  This is rule 1 above, and the fix is `CATALOGUE_COMPLEMENT`, not a wider
  allowlist.

Measured effect across the overhaul: board rows 50 → 39 → 27 → 11 → 10 → 9,
mean shipped EV 4.08% → 5.48%, rows priced against the raw implied 25/27 → 0/27,
push-capable rows shipped 1 → 0. Full before/after table in `handoff.md` §0a.

## De-vig note: the audit is still post-hoc

`tools/oracle_audit/` (below) runs at 09:45 WAT, **ten minutes after** the
09:35 board shipped, in `shadow` (`apps/worker/src/auditSlot.ts:23`,
`parseAuditMode`, default `shadow`). It can describe a board that has already
gone out and nothing gates it. `packages/runtime/src/auditGate.ts` is the
row-level, fail-closed pre-ship gate that replaces that (`ORACLE_AUDIT` gains
`gate` as its new default) — it is built and unit-tested but **not yet called
from `top39Pipeline.ts`**. Until it is, treat "the audit agrees" as a report,
not a guarantee.

## Veto: `tools/oracle_audit/` (Python gate, fail-closed)

`audit_run.py` + `slots.py` + `divergence.py` (+ `dual_audit.py`,
`settlement.py`, `board_gate.py`, `families.py`). Test: `tools/oracle_audit/`
(pytest, incl. the audit-mismatch-refuses-board case).

**Fail-closed applies per row, not to the board.** `evaluateAuditReport`
(`packages/runtime/src/auditGate.ts:160`) quarantines the rows it implicates —
price drift > 5pp vs the catalogue, a kickoff already passed, an unmapped
market, an Under that leaked past selection, a duplicate fixture — and nothing
else, so one bad leg never empties a good board. Infrastructure failures (crash,
non-zero exit, 120s timeout, unreadable output) return `ok: true` with an empty
quarantine and a populated `infrastructureFailure`: a broken audit script must
never empty the board, which is the same failure mode as shipping an unpriced
board, only louder. See the de-vig note above for where this actually runs.

## Live path: `packages/engine` (TypeScript pricer)

Live today: the engine that BUILDS the board. Kept running so the live
pipeline never regresses; all NEW selection logic lands in
`tools/oracle_engine/` + the shared `packages/engine/src/core/` (§Core).
Removal/replacement is a future owner decision once shadow validation
completes (see "Canonical target" status above).

Ten modules landed in the 2026-10-02 overhaul and belong on this path
(`.claude/skills/oracle-engine/SKILL.md` §1b indexes the same set alongside the
engine modules). Verified locations — check a path before citing it:

| Module | Role |
|---|---|
| `packages/engine/src/core/` (`devig.ts`, `grid.ts`, `index.ts`) | the shared probability core; mirrored by `tools/oracle_engine/core.py`, pinned by `coreParity.test.ts` + `test_core_parity.py` |
| `packages/engine/src/marketsV3/selectionV3.ts` | Selection Policy v3 — Value/Banker tracks, Under→AH pivot, `S4_BOARD_CEILING = 39` never padded (`ORACLE_SELECTION_V3`, default `on`) |
| `packages/engine/src/marketsV3/nullMap.ts` | absent-field census + tail guard; reads the **sidecar** object (`fx.rawScraped` first), not the adapter's lossy typed projection |
| `packages/runtime/src/slipPolicy.ts` | the **4** booking codes (`buildBookingCodes`) + the leg join; `buildShadowSlip` and `SINGLES_TYPES` deleted |
| `packages/runtime/src/deliveryCaption.ts` | the caption carrying all four codes, ≤ 1024 chars (`CAPTION_MAX_CHARS`) |
| `packages/runtime/src/dualKey.ts` | `applyDualKey` — the T2 second key. **Built, not wired** into `top39Pipeline` |
| `packages/runtime/src/auditGate.ts` | row-level pre-ship audit gate. **Built, not wired** |
| `packages/runtime/src/calibrationPanel.ts` | claimed-vs-realised hit rate per family; thin cells stay visible and labelled `insufficient`. **Built, not wired** |
| `packages/runtime/src/pipelineAlerts.ts` | the four `[pipeline][ALERT]` conditions (incl. "board size exactly 39 three days running" — the R1 padding smell). **Built, not wired** |
| `packages/runtime/src/goldenReplay.ts` | the frozen 2026-10-02 capture + `buildGoldenIndex`; wired via `pnpm replay:golden` |

### Selection Policy v3 (replaces the fixed bars)

`selectionV3.ts` replaced the old selection wholesale. Every owner decision is
one exported constant, so a reviewer changes a parameter without reading
control flow.

| Constant | Value | Rule |
|---|---|---|
| `S4_BOARD_CEILING` | `39` | a **ceiling, never a quota** — fewer allowed, 0 allowed (NO-BET day), never padded |
| `S4_MAX_PER_FIXTURE` | `1` | one pick per fixture |
| `S4_MAX_PER_LEAGUE_FAMILY` | `6` | league-family cap |
| `MIN_SHIPPABLE_ODDS` | `1.15` | odds floor |
| `VALUE_ODDS_MIN`/`MAX` | `1.15` / `3.5` | the Value track's band |
| `BANKER_ODDS_MIN`/`MAX` | `1.15` / `1.45` | the Banker track's band |
| `VALUE_MIN_PROB` / `BANKER_MIN_PROB` | `0.50` / `0.78` | per-track probability floors |
| `VALUE_MIN_EDGE_PP` / `BANKER_MIN_EDGE_PP` | `1.5` / `1.0` | edge over the de-vigged fair |
| `VALUE_MIN_CORROBORATION` / `BANKER_MIN_CORROBORATION` | `2` / `3` | independent supporting sources |
| `VALUE_MAX_MARKET_MARGIN` / `BANKER_MAX_MARKET_MARGIN` | `0.12` / `0.10` | the overround bar |
| `MARGIN_UNKNOWN_FAILS_CLOSED` | `false` | an **unmeasurable** margin is flagged (`marginUnknown`), not vetoed — refusing every unmeasurable row is what made every low-variance family structurally ineligible (384 of 392 golden candidates) |

Ranking across the two tracks is `rankKeyOf` = `EV_ship × (1 + 0.05·C)`, with
Value ahead of Banker at an equal key. The booking constants —
`BOOKING_CODE_MAX_LEGS` (39), `ACCA_BUILDER_LEGS` (5), `ACCA_MIN_EV` (2%),
`ACCA_MIN_ODDS` (1.20), `ACCA_MAX_PER_LEAGUE_FAMILY` (2), `ACCA_MIN_LEGS` (3)
— live in `slipPolicy.ts`, not here.

`docs/PIPELINE_MAP.md` §3b carries the same rulings with the exact symbol per
row; prefer it over this summary when the two disagree.

### Governance: what "one engine" means during the cutover (D2)

"One engine" is the end state (one holistic codebase, no duplicates), NOT a
description of today. As of the 2026-10-02 overhaul the live path is TS + the
Python engine running first: two implementations by design, with the
cross-language parity contract (`docs/evidence/golden/2026-10-02/
parity_cases.json`, §Core) as the promotion contract on the arithmetic, and
direction agreement + ledger precision as the contract on the picks. The
cutover flag is `ORACLE_ENGINE` (`ts|shadow|python`, default `shadow`); `ts`
is the instant rollback to the byte-identical TS path. No second engine ships
to users before the gates pass.

## Out of scope: Repo A (`ORACLE/scripts/oracle_goals_*.py`)

A separate git repository; retirement happens there, not from this repo.
