# PROMOTION CHECKLIST (v2 Phase 4)

Engine changes land in the canonical Python engine first, then propagate.
"Canonical Python" = `tools/oracle_engine/` in THIS repo (Repo B). Repo A's
`ORACLE/scripts/` is a separate repository and is no longer the source of
truth — changes there must be manually ported here, never the reverse.

1. Edit `tools/oracle_engine/oracle_indep_*.py` (single codebase only —
   never parallel-edit `packages/engine` for the same change).
2. Run `python -m pytest tools/oracle_engine/ -q` (selector + self-test).
3. Run the audit gate: `python -m pytest tools/oracle_engine/test_audit_gate.py -q`
   (already covered by step 2; the `tools/oracle_audit/` fork was retired in P10).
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

[2026-10-21] **A selection-mode change adds one step before the bar: measure the red-test
inventory BEFORE the flip, and record it.** Flipping `selection.mode` (the two-objective switch in
`contract/method_params.json`; the kill switch is `ORACLE_SELECTION_AUTO_FLIP=off`) turns existing
pins red by construction — on 2026-10-21 the flip measured **22** engine failures
(`test_method_amendments_23` board==pick, `test_directive_select` live choice,
`test_selection_score` auto-flip, `test_method_params` approved value) and the contract records
**13** verifier failures (`test_method_v17` / `v18` / `v23`, `contract/method_params.json:351` —
that count was not independently re-measured). Without that inventory written down first, a flip
cannot be told apart from a regression; write the file list, the count and the reason each pin is
invalidated, then either re-base each pin or name it as an accepted delta.

## Crown-mode shadow procedure (plan Phase 1.1/B1)

`tools/replay_crown.py` compares support-mode vs ev-mode crowns on recorded
candidate sets — it does NOT reprice. Accrual (required before any
promotion): each date, archive that date's per-fixture candidate pools
(`familyGroup/marketId/weightedSupport/edgePpShrunk/score/bookOdds/ev`) to
`.tmp/oracle_engine/replay_sets/<date>.json` (no pre-existing archive
exists, so history starts now). Replay at ≥20 slate-dirs: report agreement
rate + mean-EV delta; promote ev-mode only on ROI/CLV parity-or-better with
the significance bar above. The TS `walkforward_backtest.py` harness covers
quant-core config deltas on AnalysisRecord pairs — a different question;
do not shoehorn crown comparison into it.

Note: the original plan's "canonical Python in ORACLE/scripts" referred to
Repo A, which this repo cannot enforce. This checklist supersedes it.
