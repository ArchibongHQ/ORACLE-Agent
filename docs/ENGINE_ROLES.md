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
| `market_map.py` | SportyBet market id + specifier → contract `type`. `sot_*` (id 900393, shots on target) and `shots_*` (id 900394, shots) are separate words — §Shots vs Shots-on-Target |
| `market_ladder.py` | ladder-aware de-vig — `detect_ladder` / `fair_cumulative` / `ladder_levels` / `ladder_fair` (§The ladder rule) |
| `claims.py` | which contract types have a settlement claim; `shots_*` and `sot_*` both refuse as `shots_on_target` |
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

### Shots vs Shots-on-Target: one contract, two words (2026-10-24)

The contract is the vocabulary **both** engines read, so it is the one place the
single-engine claim is already literal: TypeScript generates
`contract/market_types.json` from
`packages/engine/src/marketsV3/marketTypes.ts`
(`packages/engine/test/marketTypesContract.test.ts`, "Do not hand-edit") and
`tools/oracle_engine/contract.py:33,50-60` loads that same file. **221 types**
(measured 2026-10-24 — `count` in the file; never quote this from memory).

SportyBet id 900393 is **shots on TARGET** and id 900394 is **shots**. Until
2026-10-24 both mapped into the single `shots_*` word, so a market could be
graded against the wrong count with nothing to catch it. They are now `sot_*`
(lines 3.5–13.5, **22** types) and `shots_*` (lines 19.5–32.5, **28** types) —
`market_map.py:319-332`, `:497-502`. That is 50 types over 25 lines, and the
count is 221 rather than 237 because the 20 pre-split `shots_*` 4.5–13.5 types
were retired (review D3) while the four rungs the feed actually quotes,
`shots_{over,under}_{31_5,32_5}`, were added (task_0010). The 31.5/32.5 rungs are
carried but **unproduced** — a rung with no mean behind it is a claim gap, not a
vocabulary gap, so nothing widens the ladder to fake one.
`claims.py:273-281` (vocabulary at `:110`) refuses both prefixes with the single
reason `shots_on_target` — Gismo exposes the stat but there is no claim yet,
which is a missing claim, not a missing stat.

### The ladder rule: a nested book is not a partition, and a ratio is not a probability

A nested cumulative book (cards `3+ 4+ 5+ 6+ …`, every rung inside the one
above) does not partition the outcome space, so de-vigging it as a partition
returns a confident probability of nothing — measured booksum **2.29–3.28**
instead of ~1.06 (`market_ladder.py:13-14`). `market_ladder.py` classifies
`partition` / `cumulative` / `unknown` behind `PARTITION_BOOKSUM_MAX` = **1.15**,
and `candidates.market_fair` delegates to `ladder_fair` for the `cumulative` case
only (`:200-202`) — so every partitioning book (2-outcome, 3-way 1X2, DC trio)
keeps its existing numbers bit-for-bit.

`fair_cumulative` returns **ratio-only** shares
(`q_i = inv_i / Σ(inv_j, j ≥ i)`), tagged `marginSource: "ladder-cumulative"`.
`ladder_levels` (added 2026-10-24) converts those shares to absolute level
probabilities **only** when a two-way complement on the same level anchors the
scale, and tags them `marginSource: "ladder-anchored"`; it returns `None` for no
anchor, an anchor on a level the ladder does not carry, or an anchor that
contradicts the ladder's own ratios. `ladder_fair` therefore lifts its
deepest-rung refusal only on an anchored ladder. A reader must look at
`marginSource` before treating a rung as a probability.

**This arithmetic has no TS mirror, and it is idle today.** `packages/engine/src`
carries no `fair_cumulative` / `ladder_levels` equivalent — the TS de-vig family
(`devig2` / `devig3` / the DC trio) has no cumulative branch — and no case in the
parity contract (`docs/evidence/golden/2026-10-02/parity_cases.json`: no `ladder`
or `sot_` entry), so a cards rung priced in Python and the same rung on a TS-built
board are **not** interchangeable — say which engine produced the number. And the
anchor path currently serves **0** rungs: the cards ladders
(ids 800054/800063/800064/800065) are one-sided `N+` books with no Over/Under
complement anywhere in the feed, while corners (id 166) is two-way *per line* and
so never forms a ladder (`tools/oracle_engine/test_ladder_anchor.py:19-25`). Card
settlement still needs a model anchor; the capability is for a future two-way
card book.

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

## Audit: `tools/oracle_engine/audit.py` (pre-ship, per-row fail-closed)

P10 (2026-10-05) retired the old post-hoc audit: the `tools/oracle_audit/` fork,
the 09:45 WAT `apps/worker/src/auditSlot.ts` job (`ORACLE_AUDIT`, no longer read)
and the never-wired `packages/runtime/src/auditGate.ts` are deleted. The audit now
runs inside the Python engine before the board ships: a row finding (price drift
> 5pp, kickoff passed, unmapped market, leaked Under, duplicate fixture)
quarantines THAT row only; an infrastructure failure fails OPEN and never empties
the board. Test: `tools/oracle_engine/test_audit_gate.py`. Settlement, grading and
the ledger live in `tools/settlement/` (live ledger:
`tools/settlement/data/oracle_settlement.json`).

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
| `packages/runtime/src/calibrationPanel.ts` | claimed-vs-realised hit rate per family; thin cells stay visible and labelled `insufficient`. **Built, not wired** |
| `packages/runtime/src/pipelineAlerts.ts` | the four `[pipeline][ALERT]` conditions (incl. "board size exactly 39 three days running" — the R1 padding smell). **Built, not wired** |
| `packages/runtime/src/goldenReplay.ts` | the frozen 2026-10-02 capture + `buildGoldenIndex`; wired via `pnpm replay:golden` |

### Selection Policy v3 (replaces the fixed bars; historical for live runs)

**Current method (METHOD_VERSION 2026-10-15.1).** Live picks no longer use the Value/Banker tracks or the odds bands below. Only 17 market families are analysed and picked, and each market must pass its own checklist (SOP screens). Picks are ranked by green flags, then edge, with no odds in the ranking key. Seven slips are built (Elite / Bankers, Top best 39, BTTS/GG, Goals, Corners, Morning kickoffs, Evening kickoffs), each a maximum and never padded. There are no odds gates at booking. The only pick-time price floor is above 1.25, for Over 1.5, Home Over 0.5 and Away Over 0.5. Spec: `docs/method/ORACLE_METHOD.md` §23. The table below is the 2026-10-02 to 2026-10-14 record; its odds-band rows (`MIN_SHIPPABLE_ODDS`, `VALUE_ODDS_*`, `BANKER_ODDS_*`) no longer gate live picks.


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
