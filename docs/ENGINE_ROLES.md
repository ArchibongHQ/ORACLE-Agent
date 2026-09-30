# ENGINE ROLES (v2 Phase 4 — owner ruling 2026-09-30: literal single Python codebase)

## Canonical: `tools/oracle_engine/` (Python, single codebase)

ONE objective: for each fixture, crown the bet market with the most
green-flag/datapoint support (`crown_fixture`: family championship on
`weightedSupport`, tiebreaks shrunk edge → score).

| Module | Role |
|---|---|
| `oracle_indep_run.py` | deterministic runner: analyze → gate → crown → select → ledger |
| `oracle_indep_markets.py` | market pricing from shared lambdas |
| `oracle_indep_model.py` | Poisson core, shrink, de-vig |
| `oracle_indep_signals.py` | green-flag/datapoint signals + weights |
| `oracle_indep_hygiene.py` | trim/census/anomaly hygiene |
| `oracle_indep_selftest.py` | engine self-test |
| `test_selector.py` | one-objective proof: crown == max weightedSupport |

Merged verbatim from Repo A (`ORACLE/scripts/oracle_indep_*.py`) 2026-09-30;
only sibling imports were rewritten to relative package imports. The legacy
`oracle_goals_*` family was NOT merged (retired).

## Veto: `tools/oracle_audit/` (Python gate, fail-closed)

`audit_run.py` + `slots.py` + `divergence.py` (+ `dual_audit.py`,
`settlement.py` imported from Repo A). A board ships only on gate agreement;
mismatch ⇒ no ship with a stated reason. Test: `tools/oracle_audit/`
(pytest, incl. the audit-mismatch-refuses-board case).

## Deprecated path: `packages/engine` (TypeScript pricer)

Kept running so the live pipeline never regresses, but it is NOT canonical:
no new logic lands here; all selection improvements land in
`tools/oracle_engine/`. Removal is a future owner decision once the Python
engine drives the pipeline end-to-end.

## Out of scope: Repo A (`ORACLE/scripts/oracle_goals_*.py`)

A separate git repository; retirement happens there, not from this repo.
