# ENGINE ROLES (v2 Phase 4 — owner ruling in chat 2026-09-30: literal single
# Python codebase as the canonical DIRECTION)

## Canonical target: `tools/oracle_engine/` (Python, single codebase)

Status 2026-10-01: **runnable and smoke-tested** (`python -m
tools.oracle_engine.oracle_indep_run` executes against the live sidecar;
9 pytest incl. ROOT/sidecar/out-dir smoke + selector proof), but **not yet
wired into any delivery pipeline** — no app, cron, or tool invokes it.
Promotion to the live path requires: (1) a shadow-validation period against
real cards, (2) wiring behind a flag, (3) this doc updated to mark it live.
Until then the TS pricer below remains the implementation that builds the
board. Canonical = direction of travel + sole place for new selection
logic, NOT yet the live path — stated plainly so no reader mistakes the
doc claim for deployed reality (audit F-B).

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

Live today: the ONLY engine that builds the delivered board. Kept running so
the live pipeline never regresses; all NEW selection logic lands in
`tools/oracle_engine/`. Removal/replacement is a future owner decision once
the Python engine completes shadow validation and is wired end-to-end
(see "Canonical target" status above).

### Governance: what "one engine" means during the cutover (D2)

"One engine" is the end state (one holistic codebase, no duplicates), NOT a
description of today. During Phase 3.4 the live path is TS + Python shadow:
two implementations by design, with parity gates (direction agreement,
ledger precision, full-board + AH-settlement parity) as the promotion
contract. The cutover flag (`ORACLE_PYTHON_ENGINE`, to be registered in
`workflows/markets_v3.md` when created) flips only on gate passage, with
instant rollback to the byte-identical TS path. No second engine ships to
users before then.

## Out of scope: Repo A (`ORACLE/scripts/oracle_goals_*.py`)

A separate git repository; retirement happens there, not from this repo.
