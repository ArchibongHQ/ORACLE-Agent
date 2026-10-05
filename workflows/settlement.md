# Settlement ledger — spec + runbook (Phase 2: S3, 2.0, 2.6, 2.7)

## Canonical shape

Two ledgers, one schema family. TS `BetRecord` (`engine/src/calibration/index.ts`)
is canonical for the live path; the Python settlement rows
(`tools/settlement/data/settlement_*.json` + live `tools/settlement/data/oracle_settlement.json`) use the same field names:

| Canonical | Python row | Notes |
|---|---|---|
| date, home, away, league | same | fixture identity |
| market (+marketId/selection) | same | market identity |
| odds_publish | odds_publish | taken price |
| model_prob (+model_prob_shrunk) | same | claim |
| devig_prob | devig_prob | fair |
| ev (+ev_shrunk) | ev | edge |
| corr | corr | support count |
| overall_score | overall_score | persisted since 2026-10-01 for bar re-derivation |
| result W/L(/D) | result W/L | graded outcome |
| profit | profit | W: odds−1 (half outcomes ×0.5), L: −1, push/void: 0 |
| hcpLine | — | TS-only (S1); Python AH rows carry the line in `specifier` |

New rows MUST use this shape. The 09-29 seed file is a frozen import
adapter output — do not hand-edit it; append new dates as new files.

## 2.0 Stake-weighted ROI decision (C1)

The ledger measures **selection quality**: ROI is flat-stake by rule
(`profit = odds−1 | −1`), comparable across eras, stakes, and engines.
Kelly-weighted bankroll outcome is a *different KPI* (it mixes selection
with stake sizing) and is reported separately from `stakeAmt`-carrying
BetRecords — never blended into the headline ROI. Counterfactual rows
(`shipped:false`) are excluded from both.

## 2.6 Void / postponed / abandoned policy (C2)

- Void/cancel is an **explicit feed signal only** (`voided: {reason, source}`,
  `VoidReason = postponed|abandoned|cancelled`) — never inferred from
  absence ("no result after N hours" stays unmatched, never voided).
- A voided row is NEVER scored as a loss and is excluded from the
  calibration ledger and CLV coverage.
- Quarter-ball AH splits resolve to `half-win`/`half-loss` (profit ×0.5);
  whole-ball exact scores resolve `push` (profit 0).
- AH half-win/half-loss contribute to hit-rate/ROI (profit x0.5) but are
  excluded from ECE/log-loss calibration curves.

## 2.7 Settlement catch-up SOP (C3)

If the 10:00 resolve cron misses a day: run `resolveYesterday` (or
`resolveDay` for the date) manually — `analysisId` upserts make re-resolves
idempotent, never duplicate. Backfill odds via `workflows/backfill.md`;
results accept any date on football-data.org (API-Football free tier is
near-today only). Verify with `settlement.py` summary before closing the day.
