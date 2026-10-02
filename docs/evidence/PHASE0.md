# Phase 0 evidence — close, gate, govern

- Round-2 audit block committed as real content (`handoff.md` +78); the two
  untracked plan docs committed as history.
- NEW-1: explicit 90s budget on the F-04 heartbeat test (fixed-budget
  starvation under fan-out); NEW-2: `tools/oracle_engine/__main__.py`
  clears the runpy RuntimeWarning (verified with `-W error`).
- Worktrees absorbed by hand-port (patch did not apply — 2 months drift):
  referee-cards blend (flag `v3RefereeCards` default off — historical: the
  owner flip-on 16a8fc3 on 2026-10-01 promoted this to default `on`, see the
  registry note below; ±15% cap, byte-identical default, 9 new tests incl. one
  worktree-test bugfix for float exactness) + league-comparison averages
  (report-only; dead workbook threading deliberately NOT ported).
- Flag registry: FOTMOB_API, STRONG_BAR_JSON/STRONG_BAR, CROWN_OBJECTIVE,
  PYTHON_ENGINE (reserved), AUDIT, DEVIG_METHOD, DRAW_VALUE,
  V3_REFEREE_CARDS (+ runtime `v3RefereeCards`).
- **[2026-10-01 flip-on — owner override] Registry flips live**:
  CROWN_OBJECTIVE default ev (explicit support = rollback),
  PYTHON_ENGINE default on (pre-slate run + board merge, TS fallback),
  DEVIG_METHOD explicit shin, DRAW_VALUE default on (both engines),
  V3_REFEREE_CARDS default on (explicit off = rollback),
  CALIBRATION_LEDGER default on (segment stays opt-in),
  useSkellam default true (`ORACLE_USE_SKELLAM=off` = rollback).
  Deliberately NOT flipped: ORACLE_AUDIT (shadow stays — audit never gates
  by design), Weibull (math-only, no call-site), blendEmpirical reliability
  (stays 1 — per-league table empty), v3Patterns/v62Patterns/v3Ratings/
  sharpFeed/v3XCarveout/v3Safety (evidence-gated per their own promotion
  bars — outside this flip's itemized scope).
- Audit CI gate: `test_audit_divergence_gate.py` (edge arithmetic + grouping
  on recorded rows); runtime veto deliberately absent (card-always-arrives).
- Punt suites green (13 + 9 + 5); override logic consumes engine confidence
  unchanged → covered; full re-validation scheduled at crown promotion.
- SRL/esports + G9 verified pre-done (token-anchored regex + regression
  tests + wired gates + cross-language parity; unified sequence live).
- Cold `--force` gate per FINAL matrix.
