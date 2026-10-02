# Promotion proof — `ORACLE_DRAW_VALUE=on`

Live since `16a8fc3` (2026-10-01, owner override). Previously `off`, then
`shadow` (assess without selecting).

## Hypothesis
Draws are under-bet relative to their de-vigged price, so admitting a draw
leg when the model beats BOTH the league base rate and the market adds
positive-EV exposure that was previously left on the table — falsified if the
admitted draw legs underperform the board, or if the draw segment's
calibration gap widens.

## Primary metric
**CLV** on admitted draw legs, with the draw segment's calibration gap
(mean claimed draw probability vs realised draw rate) as the guard metric.
ROI alone is not sufficient because the admitted sample will be small for
months.

## Acceptance rule
`n >= 300 resolved draw-covering legs AND |ΔRPS| >= 0.002 AND CI_upper < 0`
on the slate-level comparison, AND no widening of the draw calibration gap
beyond its pre-flip band. Both conditions, not either.

## Current data status
- Admitted draw legs so far: **0 resolved** — the flag went live on
  2026-10-01 and no draw leg has settled yet.
- `draw_value_assess` shadow diagnostic has been computing into the Python
  fixture digest since Phase 4.1, but a shadow count is not a settled sample.
- Risk named by the external audit and accepted here: **new draw exposure**.
  The G2 bypass is deliberately narrow (it requires the edge to clear both the
  league base rate and the de-vigged market, with the model draw inside a
  0.20–0.35 livable band). That narrowness is the control; do not widen it
  without evidence.

## Verdict
**PENDING — insufficient data.**

## Rollback
`ORACLE_DRAW_VALUE=shadow` (priced but vetoed) or `=off` (not pooled at all).