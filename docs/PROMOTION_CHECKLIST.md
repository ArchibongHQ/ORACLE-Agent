# PROMOTION CHECKLIST (v2 Phase 4)

Engine changes land in the canonical Python engine first, then propagate.
"Canonical Python" = `tools/oracle_engine/` in THIS repo (Repo B). Repo A's
`ORACLE/scripts/` is a separate repository and is no longer the source of
truth — changes there must be manually ported here, never the reverse.

1. Edit `tools/oracle_engine/oracle_indep_*.py` (single codebase only —
   never parallel-edit `packages/engine` for the same change).
2. Run `python -m pytest tools/oracle_engine/ -q` (selector + self-test).
3. Run the audit gate: `python -m pytest tools/oracle_audit/ -q`.
4. Record the diff and the two suites' output in `docs/evidence/`.
5. Commit on `feat/v2-one-report-one-engine` (or successor); CI must stay green.

Note: the original plan's "canonical Python in ORACLE/scripts" referred to
Repo A, which this repo cannot enforce. This checklist supersedes it.
