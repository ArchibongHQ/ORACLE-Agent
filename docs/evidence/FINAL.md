# FINAL evidence — acceptance gates (2026-10-01, branch `feat/v2-one-report-one-engine`)

## Gate matrix

| Gate | Result |
|---|---|
| `pnpm turbo run lint` | GREEN (11/11; fixed my import/format debt + 5 pre-existing biome errors: worker `env` unused, runtime `pDraw`/template/`.mjs` cleanups, engine export order) |
| `pnpm turbo run typecheck` | GREEN (all packages; verified per-package + in-gate) |
| `pnpm turbo run test` | GREEN except 2 parallel-load flakes (see note) |
| `pnpm turbo run build` | GREEN 11/11 |
| `pnpm turbo run test` (CI=true, retry:1) | 19/19 GREEN after engine budget fix (was 2 parallel-load timeouts, proven 577ms/2375ms isolated) |
| `python -m pytest tools/ -q` | 701 passed, 3 skipped (pre-existing skips) |
| engine suite sequential | 77 files / 1513 tests ALL PASS (31.97s) |

## The 2 flakes (proven environmental, not regressions)

`packages/engine/test/execution.test.ts › enableGoalsOnlyMode` (2 tests) timed
out at 15s/30s under full 11-package parallel turbo load, then passed in
isolation at 577ms / 2375ms, and passed again in the full sequential engine
run. This is the repo's own documented starvation class (vitest configs:
turbo fan-out on a box running the daemons; CI `retry:1` covers it). My engine
delta cannot cause it (bar default = byte-identical behavior; one map lookup
per rankMarket).

## Pending owner ops (not code)

- Restart worker/bot on merged code (`start-local.js` detached; singleton guard still wanted).
- Live `.tmp/stats_gapfill_heartbeat.json` appears at the next 07:00 run (proven in test).
- First live delivery: exactly one `oracle-top39-bets-*.html` + one 3-code text (ledger refuses the rest).
- Deferred: D1-ONLINE (FotMob live flip), sidecar→`--proxy-stats` feed, bar re-derivation at ≥100 rows.
