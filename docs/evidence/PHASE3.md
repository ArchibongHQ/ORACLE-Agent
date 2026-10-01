# Phase 3 evidence — deferred four + wiring

- 3.4-A: best-effort Python shadow invocation in `top39Pipeline` post-artifact
  (10-min timeout, logs exit code, never blocks delivery; skipped when harness
  failed). Outputs confined to `.tmp/oracle_engine/`.
- 3.1 FotMob live flip: NOT run (needs live network session) — code path
  tested offline, fallback intact.
- 3.2 Proxy feed: producer not built (sidecar recentGoals mapping unscoped);
  tier stays floor-guarded (inert by default).
- 3.3 Bar: unchanged (36 rows); tripwire documented; `overall_score`
  persisting on new ledger rows.
- Parity gates + cutover procedure: see ENGINE_ROLES.md governance note.
