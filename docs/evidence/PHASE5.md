# Phase 5 evidence — models and calibration

- 5.1 Weibull-count PMF implemented in house style + 5 unit tests
  (normalisation, closed form, geometric reduction, degenerate guards,
  hump shape). Unwired by design — fitting + A/B belong to a session with
  the walkforward harness + significance gate.
- 5.2 `blendEmpirical` gains optional `reliability` (default 1 =
  byte-identical) + test; extended lines (0.5/4.5) correctly NOT added
  (sidecar tracks no hit-rates for them — would need scrape changes).
- 5.3 Calibration promotion: evaluated, NOT flipped (no segment gate-passage
  evidence on record; last GBM revalidation Aug 30). Stays shadow per the
  refused blanket flip.
- **[2026-10-01 flip-on — owner override] Calibration ledger promoted
  shadow→on** (`ORACLE_CALIBRATION_LEDGER` default; `calculate()` read path
  already stamped `state.ledger` live in on/segment modes — the flip only
  changes the default, no new plumbing). `segment` mode stays opt-in
  (needs a clean slate of dual raw_p/calib_p persistence first). env +
  calibration unit tests updated to the live default.
