# FINAL evidence — acceptance gates (2026-10-01, branch `feat/v2-one-report-one-engine`)

## Gate matrix

| Gate | Result |
|---|---|
| `pnpm turbo run lint` | GREEN (11/11; fixed my import/format debt + 5 pre-existing biome errors: worker `env` unused, runtime `pDraw`/template/`.mjs` cleanups, engine export order) |
| `pnpm turbo run typecheck` | GREEN (all packages; verified per-package + in-gate) |
| `pnpm turbo run lint typecheck test build` (CI=true, cold, independent-verifier-pass) | 43/43 GREEN |
| `python -m pytest tools/ -q` | 740 passed, 3 skipped (pre-existing skips; 1 transient WinError-5 file-lock flake in `test_daily_store.py` on the full parallel run — 8/8 on isolated re-run) |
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

- DONE 2026-10-01 ~02:19 WAT: stale PIDs killed via elevated RunAs, 60
  probe keys cleaned, fresh tree verified live (web :8787 HTTP 200, bot
  heartbeat fresh, worker start-stamp fresh). Next 07:00 run writes the
  first real gate heartbeat; next 09:35 card is the first live
  single-delivery (one document + one 3-code text).
- Deferred: D1-ONLINE (FotMob live flip), sidecar→`--proxy-stats` feed, bar re-derivation at ≥100 rows.
