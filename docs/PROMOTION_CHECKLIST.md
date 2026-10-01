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

## Promotion bar (plan Phase 1.0 — matches the repo's own precedents)

No selection-logic change promotes on ROI alone or on point comparisons.
Promote on CLV and/or RPS with a stated significance bar matching the
house precedent (`+0.002 RPS` walk-forward, cf. `ORACLE_V3_RATINGS`,
`workflows/gbm_residual.md`): minimum-detectable-effect + confidence
interval stated up front, sample sized from the MDE (never round numbers
like "20 slates"). The de-vig method band (1–2% on thin directional edges)
is the measurement-error floor — acceptance must clear it, not sit inside it.
Note: −19.2% on 36 picks is statistically indistinguishable from zero; cite
it as a monitoring data point, never as calibration evidence.

Note: the original plan's "canonical Python in ORACLE/scripts" referred to
Repo A, which this repo cannot enforce. This checklist supersedes it.
