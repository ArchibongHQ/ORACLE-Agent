# Promotion proof — `ORACLE_DEVIG_METHOD=shin`

Live since `16a8fc3` (2026-10-01, owner override). Previously unset, which
routed through the legacy `ORACLE_SHIN_DEVIG` selector (Shin when on,
additive otherwise).

## Hypothesis
Shin's insider-trading correction is the least-biased 1X2 de-vig on this book,
so edges measured against it are closer to true — falsified if a Shin-fair
board shows systematically different realised RPS from the additive-fair
board on the same fixtures.

## Primary metric
**RPS** on the 1X2 distribution, because de-vig changes the probability the
model is compared against, not the price paid. CLV is the confirming metric.

## Acceptance rule
`n >= 300 AND |ΔRPS| >= 0.002 AND CI_upper < 0` (`tools/walkforward_backtest.py`
§8.3), one-sided, bootstrap CI. Measured against the additive-method baseline
(the previous live default), never against a literature table.

## Current data status
- The trial is **genuinely unsettled in the literature**: the repo's own
  `packages/engine/src/market[s]/devig.ts` header argues additive beats
  multiplicative on real book data, while external 2025 benchmarks score
  multiplicative marginally best on RPS. That is why the default was pinned
  explicitly and the trial instrumented rather than argued.
- No RPS comparison has been run: `ORACLE_DEVIG_METHOD` has been live for one
  delivery cycle only.
- Known watch item: Shin is documented as over-correcting draws downward. The
  draw segment must be read separately before this is called proven.

## Verdict
**PENDING — insufficient data.**

## Rollback
`ORACLE_DEVIG_METHOD=additive`, `=multiplicative`, or `ORACLE_SHIN_DEVIG=off`
(each is a one-value change; `ENGINE_POLICY` records which one produced a card).