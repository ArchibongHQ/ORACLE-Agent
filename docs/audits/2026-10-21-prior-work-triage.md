# Prior-work triage — 2026-10-21

## Archive

The 67-file uncommitted set that predates the evidence engine is preserved in
two independent places:

- Git stash `stash@{0}` (`10d021427ffdbdc745aaaa01574239e50d529b70`), message
  `prior-work-2026-10-21 archived before evidence-policy triage`.
- Filesystem backup:
  - `.tmp/backup/2026-10-21-prior-work/tracked.patch` (325,456 bytes,
    binary-safe tracked diff).
  - `.tmp/backup/2026-10-21-prior-work/untracked/` (all 9 untracked files,
    relative paths preserved).

Nothing in that set was deleted. The working tree was clean at the evidence
commits; the stash is the archive, not a branch to merge blindly.

## Decision

**Do not merge the 67-file set as one change.** It mixes three different things:

1. owner-policy conflicts (a global Under ban and a goal-rich U3.5/U4.5 ban);
2. useful but unverified feature work (board taxonomy, V3 on-path wiring,
   observability, booking-safety changes);
3. documentation and tests that only make sense with (2).

The evidence path is now the trustworthy baseline. Feature work from the
archive must be re-applied in small, reviewed commits after the baseline is
green.

## Salvaged now

| Path | Decision | Why |
|---|---|---|
| `contract/method_params.json` | **Keep two entries only** | Added UCL (`sr:tournament:7`) and Saudi Pro League (`sr:tournament:955`) to `goal_rich.leagues`. The evidence replay needs these IDs to label PSG/Stuttgart and Al Nassr correctly; both IDs are present in the 2026-10-20 archive. Committed as `6418751`. |
| `packages/runtime/src/boardHistory.ts` + `packages/runtime/test/boardHistory.test.ts` | **Preserve in archive; do not wire yet** | Standalone, low-risk board-size history for the ceiling-run alert. It has no caller at HEAD; adding an unused module would be dead code until the observability wiring is reworked. |
| `packages/runtime/src/ledgerRows.ts` + `packages/runtime/test/ledgerRows.test.ts` | **Preserve in archive; do not wire yet** | Standalone adapter between the runtime ledger and the calibration/alerts panels. Same reason: no caller at HEAD. |
| `ORACLE Reverse Engineering and Overhaul.txt`, `wtail.txt` | **Preserve in archive** | Scratch material; not part of any runtime path. |

## Do not merge as-is

These are the direct policy conflicts. They must be rewritten, not restored:

| Path | Conflict |
|---|---|
| `packages/engine/src/safety/underBan.ts` | Introduces a global Under ban and a shared `stripUndersWithCounterfactual`. The owner policy allows Under 3.5 and conditional Under 4.5; only the legacy TS path is intentionally unchanged. |
| `packages/engine/src/decision/index.ts`, `packages/engine/src/batch/index.ts`, `packages/engine/src/safety/pipeline.ts` | Carry the global Under strip into the legacy/V3 paths. |
| `tools/oracle_engine/directive_select.py` | Bans `ou_u35`/`ou_u45` on every `goal_rich` fixture. The owner decision is the opposite for Under 3.5, and Under 4.5 is governed by its own evidence gates. The EV-first parts may be salvaged later after review. |
| `tools/oracle_engine/test_value_first_20261020.py` | Pins the goal-rich Under ban and the old EV-first ranking; conflicts with the evidence policy. |
| `tools/oracle_engine/test_under_env_23_15.py` | Pins the old Under environment behaviour; needs a rewrite against the new policy. |

## Rework later, in separate commits

These files are potentially valuable but depend on a feature that is not in the
clean baseline. They stay in the archive until that feature is re-applied and
tested:

- **Board outcome taxonomy / delivery caption**:
  `packages/runtime/src/top39Pipeline.ts`,
  `packages/runtime/src/deliveryCaption.ts`,
  `packages/runtime/src/engineSlate.ts`,
  `packages/runtime/test/boardClassification.test.ts`,
  `packages/runtime/test/boardHistory.test.ts` wiring.
- **V3 on-path wiring**:
  `packages/engine/src/batch/index.ts`,
  `packages/engine/src/goalsV3/analyzeFixture.ts`,
  `packages/engine/src/goalsV3/edgeGate.ts`,
  `packages/engine/src/goalsV3/lambda.ts`,
  `packages/engine/src/marketsV3/analyzeFixtureMarkets.ts`,
  `packages/engine/src/marketsV3/oracleBetMarketEngine.ts`,
  `packages/engine/src/marketsV3/selectionPolicyV2.ts`,
  `packages/engine/src/marketsV3/selectionV3.ts`,
  `packages/engine/src/safety/pipeline.ts`,
  `packages/engine/test/v3OnPathWiring.test.ts`,
  the related `goalsV3` / `marketsV3` / `selectionV3` tests.
- **Runtime flags and seams**:
  `packages/runtime/src/env.ts`,
  `packages/runtime/src/engineSeam.ts`,
  `packages/runtime/src/engineSlate.ts`,
  `packages/runtime/test/env.test.ts`,
  `packages/runtime/test/engineWiring.test.ts`.
- **Booking safety / reprice**:
  `packages/runtime/src/reprice.ts`,
  `packages/runtime/src/top39Pipeline.ts`,
  `packages/runtime/test/bookingSafety.test.ts`,
  `packages/runtime/test/slateContract.test.ts`,
  `packages/runtime/test/dualKeyShadow.test.ts`.
- **Python directive and selection**:
  `tools/oracle_engine/directive_audit.py`,
  `tools/oracle_engine/directive_slips.py`,
  `tools/oracle_engine/oracle_indep_run.py`,
  `tools/oracle_engine/run.py`,
  `tools/oracle_engine/selection.py`,
  the matching `test_method_amendments_*`,
  `tools/oracle_engine/test_reproduce_20261009.py` and
  `test_two_objective_choice.py` changes.
- **Contract / schema / docs**:
  `contract/method_params.json` (the EV-first documentation and the remaining
  goal-rich additions),
  `contract/slate.schema.json`,
  `docs/ENGINE_ROLES.md`,
  `docs/PIPELINE_MAP.md`,
  `docs/method/ORACLE_METHOD.md`,
  `docs/prompts/unified-markets-analysis-prompt-v6.md`,
  `packages/engine/src/types.ts`.
- **Remaining engine/runtime/Python tests and index/execution files** (archived
  with the feature groups above, not merged):
  `packages/engine/src/execution/index.ts`,
  `packages/engine/src/index.ts`,
  `packages/engine/test/blendGate.test.ts`,
  `packages/engine/test/goalsV3.test.ts`,
  `packages/engine/test/marketsV3.test.ts`,
  `packages/engine/test/patternGate.test.ts`,
  `packages/engine/test/patternsIntegration.test.ts`,
  `packages/engine/test/promptDocParity.test.ts`,
  `packages/engine/test/selectionPolicyV2.test.ts`,
  `packages/engine/test/selectionV3.test.ts`,
  `packages/engine/test/slateUnification.test.ts`,
  `packages/engine/test/tallySlateRank.test.ts`,
  `packages/engine/test/underAhPivot.test.ts`,
  `packages/engine/test/underBan.test.ts`,
  `packages/engine/test/xCarveout.test.ts`,
  `packages/runtime/test/engineSlate.test.ts`,
  `packages/runtime/test/goalsCrossCheck.test.ts`,
  `tools/oracle_engine/test_method_params.py`,
  `tools/oracle_engine/test_method_amendments_20.py`,
  `tools/oracle_engine/test_method_amendments_23.py`,
  `tools/oracle_engine/test_method_amendments_23b.py`.

## Baseline after triage

| Check | Result |
|---|---|
| `pnpm --filter @oracle/engine test` | **102 files / 2072 tests passed** |
| `pnpm --filter @oracle/runtime test` | **93 files / 1582 tests passed** |
| `pnpm biome ci .` | **0 errors**, 108 warnings, 122 infos across 628 files |
| `python -m pytest tools/oracle_engine/test_evidence_engine.py -q` | **22 passed** |
| `python -m pytest tools/oracle_engine/test_method_params.py tools/oracle_engine/test_evidence_engine.py -q` | **228 passed** |
| Full `python -m pytest tools/ -q` | rerun in progress; the pre-triage failures are being re-checked on the clean baseline |

## Al Nassr decision

Al Nassr is **not removed** from the selections or the candidate list. Its
Under 4.5 fails the independent-xG and low-scoring-context gates. Its best
remaining goals candidate is **Under 3.5** (`p = 0.7405289843466347`,
`EV = 0.19225166479808187`, support `1/1`), classification
`GOALS_CANDIDATE_NO_VALUE`. It is not booked in the strict 9/8 evidence slips
because its xG is one-sided. There is no separate booked fallback slip.
