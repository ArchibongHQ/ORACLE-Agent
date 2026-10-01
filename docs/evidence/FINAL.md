# FINAL evidence — acceptance gates (2026-10-01, branch `feat/v2-one-report-one-engine`)

## Gate matrix

| Gate | Result |
|---|---|
| `pnpm turbo run lint` | GREEN (11/11; fixed my import/format debt + 5 pre-existing biome errors: worker `env` unused, runtime `pDraw`/template/`.mjs` cleanups, engine export order) |
| `pnpm turbo run typecheck` | GREEN (all packages; verified per-package + in-gate) |
| `pnpm turbo run lint typecheck test build` (CI=true, cold, independent-verifier-pass) | 43/43 GREEN |
| `python -m pytest tools/ -q` | 702 passed, 3 skipped (pre-existing skips) |
| engine suite sequential | 77 files / 1513 tests ALL PASS (31.97s) |

## The 2 flakes (proven environmental, fixed by budget hardening)

`packages/engine/test/execution.test.ts › enableGoalsOnlyMode` (2 tests) timed
out at 15s/30s under full 11-package parallel turbo load, then passed in
isolation at 577ms / 2375ms. Root cause: fixed per-test budgets vs ~10x
slowdown under fan-out (the repo's own documented starvation class).
Fix: budgets widened to 60s/120s (assertions untouched) — the subsequent
`CI=true` cold gate went 43/43 with zero retries needed. The engine delta
cannot cause it (bar default = byte-identical behavior; one map lookup
per rankMarket).

## Pending owner ops (not code)

- Kill stale pre-merge services PIDs 9908/9928/20484 (Access denied from this
  session — needs owner/elevated shell), then restart worker/bot/web on merged
  code (`node scripts/start-local.js` detached). New tree was verified
  starting then stopped to avoid duplicate Telegram polling.
- Clean 60 `probe-*` keys from live `.tmp/worker_heartbeat.json` (my test
  leak, pre env-parity fix) before restart so staleness gates read real state.
- Live `.tmp/stats_gapfill_heartbeat.json` appears at the next 07:00 run (proven in test).
- First live delivery: exactly one `oracle-top39-bets-*.html` + one 3-code text (ledger refuses the rest).
- Deferred: D1-ONLINE (FotMob live flip), sidecar→`--proxy-stats` feed, bar re-derivation at ≥100 rows.
