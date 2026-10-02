# Phase 4 evidence — draw value and pricing trials

- 4.1 `draw_value_assess` (Python, shadow: computed into fixture digest,
  never selected) + `draw_regime()` generalized from `_dc12_case`
  (same thresholds/messages; DC12 behavior preserved) + tests.
- **[2026-10-01 flip-on — owner override] Draw-value selection wired live
  on both engines behind `ORACLE_DRAW_VALUE` (default on)**. Python:
  tri-state mode + `_gate_notes` admits a qualifying Draw past the
  short-odds Tier-A bars (MIN_PROB/80%/EV-floor/odds-cap/G2 — all
  definitionally unreachable for draws); every other gate untouched;
  `drawValueMode` rides the digest + fixtureDigest. TS: `drawValueAssess` +
  `drawRegime` (Python parity) + a dedicated `match_result_draw` pool leg
  (grid draw mass, typed 1X2-draw price, devigged-draw anchor, consensus
  gate, DQS bar) admitted past G2 only on qualification + non-decisive
  regime, with `drawValueAdmit` provenance; shadow prices-but-vetoes,
  off skips pooling (byte-identical). 15 engine tests + 4 Python gate tests.
- De-vig trial: `ORACLE_DEVIG_METHOD` (additive default (legacy
  `ORACLE_SHIN_DEVIG`) | shin | multiplicative) + `multiplicativeDevig3` (degenerate-book guard fixed during
  testing) + `ENGINE_POLICY` records the method; 5 trial tests green.
  Default unchanged on purpose (in-repo research disputes the external
  citation — trial goes through the walkforward harness, not fiat).
- **[2026-10-01 flip-on — owner override] De-vig default now explicit `shin`
  in code** (`ORACLE_DEVIG_METHOD` unset/unknown ⇒ `shin`, byte-identical to
  the pre-flip legacy path since `ORACLE_SHIN_DEVIG` defaults on).
  `analyzeFixture`'s fixture-level `fair` + consensus reference now route
  through the method-aware `devig1x2` (identical under the default; the flag
  actually governs the site for multiplicative/additive). Rollback:
  `ORACLE_DEVIG_METHOD=multiplicative|additive`, or `ORACLE_SHIN_DEVIG=off`.
  Python engine keeps its own multiplicative own-market devig (derived-1X2
  for DC/DNB) — unchanged, different engine/different calibration.
- Skellam: soundness suite green (monotone, bounded, symmetric); doc/code
  mismatch flagged for the flip session (`line=-0.5` admits k=0 draws);
  default stays false.
- **[2026-10-01 218c9c4] Skellam doc/code mismatch CLOSED (doc-only).** The
  predicate `k > line` was always correct; the `skellamAHCover` docstring was
  the wrong half. Prose now reads `line=-0.5 → P(K≥0) = P(home win OR draw)`
  (home +0.5 cover / 1X double-chance), `line=0 → P(K≥1) = P(home wins
  outright)`, and cover a spread `ahLine` via `line=-ahLine`. New test pins
  `cover(-0.5) = P(home)+P(draw)` and `cover(0) = P(home)`. No live math
  changed.
- **[2026-10-01 flip-on — owner override] Skellam cross-check/blend now
  live by default** (`useSkellam` defaults true at the execution call-site;
  `ORACLE_USE_SKELLAM=off` / explicit false restores the matrix-only
  baseline). A live call-site existed, so per the flip plan the default
  flipped with the rollback lever documented. Weibull stays math-only (no
  pricer call-site exists — force-fitting one would invent precision the
  ledger hasn't validated); `blendEmpirical` reliability stays default 1
  (per-league table empty — nothing to flip).
- Draw calibration segments + threshold fitting: pending accrual (no data yet).
