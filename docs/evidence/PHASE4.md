# Phase 4 evidence — draw value and pricing trials

- 4.1 `draw_value_assess` (Python, shadow: computed into fixture digest,
  never selected) + `draw_regime()` generalized from `_dc12_case`
  (same thresholds/messages; DC12 behavior preserved) + tests.
- De-vig trial: `ORACLE_DEVIG_METHOD` (additive default (legacy
  `ORACLE_SHIN_DEVIG`) | shin | multiplicative) + `multiplicativeDevig3` (degenerate-book guard fixed during
  testing) + `ENGINE_POLICY` records the method; 5 trial tests green.
  Default unchanged on purpose (in-repo research disputes the external
  citation — trial goes through the walkforward harness, not fiat).
- Skellam: soundness suite green (monotone, bounded, symmetric); doc/code
  mismatch flagged for the flip session (`line=-0.5` admits k=0 draws);
  default stays false.
- Draw calibration segments + threshold fitting: pending accrual (no data yet).
