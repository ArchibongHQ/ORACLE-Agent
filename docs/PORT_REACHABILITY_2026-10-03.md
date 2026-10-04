# P0 reachability pass — what the Python engine must port, and what it must not

**Date:** 2026-10-03 · **Branch:** `feature/engine-contract-seam` · **Method:**
`python tools/oracle_engine/port_reachability.py` (resolves every definition and
call site of each candidate symbol across `packages/engine/src/**`).

Plan §4.1 listed eight TS items as **"not ported"**, on the claim that they are
*"unreachable from `runSelectionV3` under defaults"*, and asked P0 to confirm it.
**Four of the eight are reachable.** The claim was about the *selection* function
specifically; these modules are reached earlier, from the per-fixture analysis
path, and their outputs ship on every row. Recording that here is the whole point
of the pass — an unported module that writes `methodTag`, `overallScore` and
`tier` onto every delivered row is not dead code, it is output the Python engine
would silently stop producing.

Plain English: the plan assumed some old engine parts were switched off. They
aren't. Six of them still write values onto the picks we deliver, so the Python
rewrite has to reproduce them or the board quietly loses those columns.

## Verdict table

| TS item | Plan said | **P0 verdict** | Where it is reached from | Action |
|---|---|---|---|---|
| `selectLumpedSlate` + tally / familyLadder re-seat | not ported | **Confirmed not on the default path** | `oracleBetMarketEngine.ts` :9002 (v3 `shadow`) and :9043 (v3 `off`). Default `ORACLE_SELECTION_V3` is **`on`** (unknown values also resolve to `on`), so `runSelectionV3` decides and neither branch is taken. | Do not port. Delete with `applyPythonBoardAgreement` in P8/P10. |
| `selectionPolicyV2` / `buildBoardPolicyCensus` | not ported | **Confirmed shadow-only under defaults** | :9009 only under `v2mode === "on"`, which is not the default; the `v3mode !== "off"` branch above it takes precedence anyway. | Do not port. |
| `skewShrink` | not ported | **Confirmed unreachable** | **0 call sites.** `applySkewShrink` does not exist; the module is exported from the barrel but nothing calls it. | Do not port. |
| `finishingRegression` | not ported | **REACHABLE — but report-only** | `analyzeFixtureMarkets.ts` :989 `shadowFinishingRegression(...)` — called unconditionally, result returned as `finishingShadow` and never read by any pricing, gating or selection path. | Do not port the maths. Reproduce the **`finishingShadow` field** (or state its absence in the schema) so `report.py` does not drop a column the renderer reads. |
| `refereeCardsShadow` | not ported | **REACHABLE — but report-only** | `analyzeFixtureMarkets.ts` :984 `shadowRefereeCards(...)` — same shape: always computed, never gates. | Same as above: keep the `refereeShadow` field, skip the module. |
| `doctrineLayer` (`classifyCompetition`, `forecastabilityScore`, `computeResidual`, `modelDisagreement`, `marketDispersion`) | not ported | **REACHABLE — DECISION-RELEVANT** | `oracleBetMarketEngine.ts` :5486 `classifyCompetition(fx.league)` + four sibling calls, described in-file as *"decision-relevant signals … threaded into flags + consensus"*. | **MUST port the behaviour** or the Python green flags and consensus lose their calibration layer. This is P1/P2 work (`evidence.py`), not a skip. |
| `manualMethodLayer` (`classifyFixture`) | not ported | **REACHABLE — OUTPUTS SHIP ON EVERY ROW** | `oracleBetMarketEngine.ts` :5679. Its result becomes `methodVerdict`, stamped as **`methodTag`, `methodPick`, `methodConfidence`** on every candidate, and again in `fixtureReports`. | **MUST port.** Dropping it deletes three delivered columns and the GLM classification the report quotes. |
| `episode2Laws` (`EP2_BOARD_N_DEFAULT`) | not ported | **Confirmed shadow-only** | Read only inside `selectionPolicyV2.ts` :183, i.e. behind the v2 census. | Do not port; the ceiling comes from `selection.py` instead. |
| patterns trap-ranking (`rankMarket`) | not ported | **REACHABLE — sets `overallScore` + `classification`** | `oracleBetMarketEngine.ts` :6968, destructured straight onto the candidate. | **MUST port.** Without it `verdictSummary.confidence` (which reads `top.overallScore`) has nothing to read. |
| ratings tilt / GBM blend | not ported | **Confirmed unreachable** | **0 call sites** for `GBMTilt`; `packages/engine/src/gbm/` is not imported by the marketsV3 slate path. | Do not port (the plan already notes no inputs are supplied). |
| `validationChecks` (hard-coded `true`) | not ported | **Reachable but vacuous** | Built at :9423 as 11 literal `true`s, shipped on every slate. | Do not port the literal. Keep the key — `validationHarness.ts` :641 reads it and a missing key reads as *"not computed"*, not as a pass. |

## What this changes for the phase table

1. **`manualMethodLayer` and `rankMarket` must be added to the P1/P2 scope.**
   They are the two "not ported" items that write delivered output. Without them
   the Python board loses `methodTag` / `methodPick` / `methodConfidence` /
   `overallScore` / `classification`, and `verdictSummary.confidence` breaks.
2. **`doctrineLayer` is a P2 (`evidence.py`) obligation**, not dead code: its five
   signals feed the green flags and the consensus block that the whole §4.3 tally
   is built on.
3. **`finishingShadow` / `refereeShadow` are field-shaped, not behaviour-shaped.**
   `report.py` must emit them (or the schema must mark them optional with a stated
   reason) so the renderer does not lose two columns mid-migration.
4. **Two items are genuinely dead** (`skewShrink`, the GBM/ratings blend) and one
   is a hard-coded constant that should stay a constant.

## Re-run

```
python tools/oracle_engine/port_reachability.py
```

The script prints every definition and call site for the symbols above, so the
table can be re-derived rather than trusted after further phases move code.
