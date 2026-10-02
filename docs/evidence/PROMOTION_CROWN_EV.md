# Promotion proof — `ORACLE_CROWN_OBJECTIVE=ev`

Live since `16a8fc3` (2026-10-01, owner override). Previously `support`.

## Hypothesis
Ranking each fixture's family championship by EV (with support only as
tiebreak, a hard +EV floor, a separate Asian-handicap title, band-discounted
and information-gain-scaled support) selects a strictly more profitable board
than ranking by weighted signal count — falsified if the two modes pick the
same families and the ev mode does not beat it on CLV.

## Primary metric
**CLV** (realised closing-line value), reported per slate and pooled. ROI is
explicitly *not* the primary metric: on this ledger's sample size the ROI
confidence interval straddles zero, so an ROI-only verdict would be noise
laundered into a decision.

## Acceptance rule (fixed before looking at results)
Per `tools/walkforward_backtest.py` §8.3 (the repo's own gate):
`n >= 300 resolved picks AND |ΔRPS| >= 0.002 AND CI_upper < 0` for the
RPS comparison, with CLV as the confirming metric. Nothing here is promoted on
"20 slates" or any other round number.

## Current data status
- Replay candidate sets: **0 archived slates** (the accrual writer landed
  2026-10-02; `tools/replay_crown.py` has nothing to compare yet).
- Settled ledger: ~36 rows on a single date, single-source.
- `tools/replay_crown.py` agreement rate: not yet measurable.

## Verdict
**PENDING — insufficient data.** Not a FAIL; the change is live and reversible.

## Rollback
`ORACLE_CROWN_OBJECTIVE=support` restores the byte-identical legacy branch.