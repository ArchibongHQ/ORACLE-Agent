# Phase 1 evidence — objective and selection

- Crown: `support` default byte-identical (existing 4 selector tests green);
  `ev` mode adds EV-first ranking, hard +EV floor (empty board when negative),
  AH championship split, band discount (1.2), info-gain scale (1.3) — 4 new tests.
- `rho_for_league()` + `Grid` rho + `build_grid` passthrough (1.5); table
  empty by design (no fabricated values) + clamp tests.
- `is_shippable_family` + selection filter + counter (1.7, owner-approved).
- Settlement `by_odds_band` + `draw_bias` on own ledger (1.8).
- `replay_crown.py` + agreement tests; accrual procedure in PROMOTION_CHECKLIST
  (no pre-existing candidate archives — history starts now, honestly stated).
- Objective restated in `__init__.py` (D3); promotion bar with significance
  rule in PROMOTION_CHECKLIST (1.0); shared-tunables cross-check test (1.6).
- Engine pytest: selector/smoke/manifest/shared/replay suites green.
