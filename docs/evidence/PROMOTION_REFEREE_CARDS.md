# Promotion proof — `ORACLE_V3_REFEREE_CARDS=on`

Live since `16a8fc3` (2026-10-01, owner override). Previously `off`
(diagnostic-only shadow).

## Hypothesis
Nudging the cards Poisson mean toward the assigned referee's own shrunk
cards-per-game rate (bounded to +/-15%) prices cards markets better than
ignoring the referee — falsified if cards-side CLV does not improve, or if
the nudge increases pricing error on the lines it touches.

## Why the risk here is low (and why that is an argument, not an excuse)
The adjustment is a clamped multiplier on an existing calculation, capped at
15%, and it is a no-op whenever the referee rate is absent (the common case
outside the EPL, or any week the appointment scraper did not run). It cannot
fabricate an adjustment. It also leaves `refereeShadow`'s reported divergence
computed against the **unadjusted** baseline, so the diagnostic stays
independent of the nudge rather than shrinking precisely because the nudge
worked.

## Primary metric
**CLV** on cards-family picks; supporting metric is the cards family's
calibration gap (mean claimed cards probability vs realised).

## Acceptance rule
`n >= 300 resolved cards-family picks AND |ΔRPS| >= 0.002 AND CI_upper < 0`.
Cards is a small share of the board, so per-family n will be the binding
constraint — this is expected to take longer than the slate-level flags.

## Current data status
- Cards-family settled picks: **0**. The engine prices cards for the map but
  has shipped almost none, so this flag has had no measurable effect yet.
- Coverage is EPL-only; every other league takes the no-op path today.

## Verdict
**PENDING — insufficient data.**

## Rollback
`ORACLE_V3_REFEREE_CARDS=off` restores byte-identical pre-blend pricing
(`=shadow` keeps the diagnostic without the nudge).