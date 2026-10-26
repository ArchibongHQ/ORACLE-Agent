# Fixture intelligence — phase status (2026-10-26)

Companion plan: `docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md`.
Frozen interfaces: `docs/plans/FIXTURE_INTEL_INTERFACE_FREEZE.md`.
**Owner approval is still required before any flip.** Every flag ships inert.

| Phase | State | Evidence |
|---|---|---|
| 0 — pin today's behaviour | **done** | `phase0.json` (board hash `1d586a9e…`, 2 rows, `fullSlateIdentical: true`), `test_intel_absent_is_noop.py` (4 tests) |
| 1 — the intake exists and does nothing | **done (agent + matrix + merge)** | `tools/fixture_intel/*` (23 tests); full-slate run: 819 blocks, `{partial: 809, unavailable: 10}`, exit 0 |
| 2 — visible to reviewer + report | **done** | `candidates._attach_intel`, `report.intel_section`, `analyst.build_stats_packet` intel keys (61 tests incl. `test_analyst`) |
| 3 — `support` as a tie-break only | **done (flag off)** | `k_f` appends support LAST; `test_intel_rank_tiebreak.py` pins that it cannot outrank an earlier key |
| 4 — `contradicted` as an exclusion | **done (flag off)** | one line in `is_eligible`; red-test inventory at `phase4_redtests.md` |
| 5 — MODIFY as a verdict | **done (flag off)** | `intelVerdict` ∈ {KEEP, DOWNGRADE, SWITCH, VETO} + `to`; `test_intel_verdict.py` |
| 6 — the four golden fixtures | **done at the decision layer** | `phase6.json`: Brugge KEEP, Crevillente **SWITCH** (AH −0.5 → DC), Toulouse KEEP, Viking KEEP — matches all four transcript verdicts |
| 7 — support as a rank key / 1X2 | **not started, by design** | needs ≥150 scored picks; refusals R9 and the plan's §7 Phase 7 |

## What is deliberately NOT done

- **No cron wiring.** `docs/PIPELINE_MAP.md` §4 says a row that cannot be reproduced in code
  does not belong in its table, so no row was added. The agent is standalone-runnable
  (`python -m tools.fixture_intel --date …`) and is invoked by hand until Phase 1 signs off.
- **No flip.** `enabled=false`, `gate="off"`, `rank="off"`. Flipping any of them is a
  selection change and takes the red-test route first.
- **No real panel spend.** Every panel test injects a fake `call_fn`; no paid call was made in
  this work. `max_panel_calls_per_day=120` is the ceiling, `audit_<date>.jsonl` records the count.
- **No end-to-end pricing of the four golden fixtures** — their sidecar is not committed. The
  decision layer is pinned instead, which is what the plan's acceptance row actually asks for
  ("verdict, market and ordering, not the transcript's percentage").

## Measured facts this work added

- `platformPredictions` has **zero** hits under `tools/oracle_engine/` (Appendix A item 4) —
  the §2.1 gap is real and Phase 1's scope stands.
- `forebet.com/ru` answers **HTTP 403** to a plain fetch, re-measured 2026-10-26 — the
  browser tier and `blocked[]` census in §6.4 are justified by a live result, not a memory.
- Tier A reaches the 15-row floor on **388/400** sampled fixtures (mean 19.8 comparable rows
  before the xG-proxy fix, 18.9 after) — the ≥15 requirement is reachable, not aspirational.
- The sidecar's xG block marks its proxy sides (`src: "gismo-proxy"`), and those rows are now
  dropped rather than scored — §9.1 R7 enforced in code, not just in prose.
