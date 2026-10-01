# Phase 2 evidence — settlement completion

- S1: `hcpLine` threaded route → assessment → EVMarket; `settlePick` grades
  whole (push exact), half, quarter (half-win/half-loss splits); missing line
  stays null. 11-case test green; header audit note closed.
- S2: `gradeDiscarded` top-3 into separate `counterfactualLedger` key with
  `shipped:false`; calibration ledger untouched (pricing factors learn only
  from shipped picks). Test asserts separation + ids.
- S6: both sources fetched when keyed; agreement required on overlap
  (conflict → unmatched, never scored); single-source still resolves (C5).
  Old "no fallback call" test updated to the new contract. `workflows/resolve.md` synced.
- S3/2.0/2.6/2.7: `workflows/settlement.md` runbook (canonical schema map,
  flat-stake-primary decision, void policy, catch-up SOP).
- S5: sequenced (SharpFeed promotion first); price vector already persisted
  (`frozenOddsAtAnalysis`); no flag flipped without evidence.
- AH half-win/half-loss contribute to hit-rate/ROI (profit x0.5) but are
  excluded from ECE/log-loss calibration curves.
