# Promotion proof — `ORACLE_PYTHON_ENGINE=on`

Live since `16a8fc3` (2026-10-01, owner override). Previously `off`, with a
tail-end best-effort shadow comparison.

## Hypothesis
Running the canonical Python engine against the same sidecar and merging the
two boards agreement-first produces a better-ordered board than the TypeScript
board alone — falsified if the merged order does not beat the TS-only order on
CLV, or if the agreement rate is so low that the merge is decorative.

## Scope, stated precisely so it cannot be misread
This is **not** a source swap. The TypeScript pricer still builds and prices
the delivered board; the Python engine runs against the same sidecar and its
selections reorder the board by agreement. Delivery still depends on the TS
path being healthy. If the Python run fails, times out, or returns an empty
board, the pipeline falls back to TS-only and says so in the log.

## Primary metric
**CLV**, slate-level, merged order vs TS-only order on the same slate — a
paired comparison, which is the only honest way to read a reorder.

## Acceptance rule
`n >= 300 resolved picks AND |ΔRPS| >= 0.002 AND CI_upper < 0`, plus an
operational gate: fallback rate must stay below the alert threshold
(`[pipeline][ALERT]` fires at >= 50% fallback over >= 5 runs,
`packages/runtime/test/pythonEngineBoard.test.ts`).

## Current data status
- 1 delivery cycle live. No resolved rows.
- Fallback-rate monitor active; no alert fired as of 2026-10-02.
- **Latency watch item** from the external audit: the pre-slate spawn is
  synchronous with a 10-minute timeout. It fails open by design, but a run
  that starts missing its window is an ops problem before it is a model
  problem.

## Verdict
**PENDING — insufficient data.**

## Rollback
`ORACLE_PYTHON_ENGINE=shadow` (comparison only) or `=off` (TS-only).