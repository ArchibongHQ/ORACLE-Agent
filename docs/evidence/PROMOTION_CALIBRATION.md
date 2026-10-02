# Promotion proof — `ORACLE_CALIBRATION_LEDGER=on`

Live since `16a8fc3` (2026-10-01, owner override). Previously `shadow`
(write-only).

## Hypothesis
Applying the ledger's learned `calibFactor` and isotonic 1X2 adjustment to
live pricing improves calibration and therefore CLV, once the factor is
estimated from enough settled bets — falsified if applied factors degrade RPS,
or if the drift guard clamps often enough that the feature is inert.

## This was the highest-risk flip in the batch (accepted knowingly)
`calibFactor` is a **stake multiplier**, folded linearly into every Kelly
stake and read by the ensemble path as `calibDeficit = clamp(1 - calibFactor,
0, 0.3)`. Before the drift guard, the only envelope it could escape into was
a legacy per-level domain clamp of [0.5, 1.2] reachable from as few as 10
resolved bets. A factor of 0.5 would halve every stake on the board and
nearly triple the Elo weight in the ensemble fusion.

## Controls now in force
- **Drift bound**: `CALIB_FACTOR_DRIFT_MIN/MAX = [0.85, 1.15]`
  (`packages/engine/src/calibration/index.ts`), taken from this codebase's own
  calibration domain (`formAdjustFactor` clamps to exactly [0.85, 1.15]) and
  not invented. Clamp events are counted and exposed, not just logged.
- **Below-floor identity**: a segment below the significance floor resolves to
  exactly `1.0`, never a partially-estimated value.
- **Existing significance gate**: per-segment `accepted = false` below
  `SIGNIFICANCE_MIN_N` stays in force with the flag ON.
- **Sampling-noise cross-check**: the factor is a win-rate ratio whose standard
  error is ~2.9% at the n=300 floor but ~15.8% at the global n=10 floor — the
  second case is exactly what the bound exists to stop.

## Primary metric
**RPS** (calibration is a probability question first), CLV confirming.

## Acceptance rule
`n >= 300 AND |ΔRPS| >= 0.002 AND CI_upper < 0` **and** clamp count == 0 on
consecutive days. A non-zero clamp count is a revert signal, not a tuning knob.

## Current data status
- Ledger: ~36 settled rows, single date, single source.
- No applied-factor history; last GBM revalidation 2026-08-30.
- The drift guard has not yet seen live traffic.

## Verdict
**PENDING — insufficient data.** Highest-risk item in the batch; watch it
first.

## Rollback
`ORACLE_CALIBRATION_LEDGER=shadow` (write-only, write side intact) or `=off`.