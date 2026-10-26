# Fixture intelligence — phase status (2026-10-26)

Companion plan: `docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md`.
Frozen interfaces: `docs/plans/FIXTURE_INTEL_INTERFACE_FREEZE.md`.
**Owner approval is still required before any flip.** Every flag ships inert.

| Phase | State | Evidence |
|---|---|---|
| 0 — pin today's behaviour | **done** | `phase0.json` (board hash `1d586a9e…`, 2 rows, `fullSlateIdentical: true`), `test_intel_absent_is_noop.py` (5 tests); the board-vs-snapshot check skips once the daily scrape replaces the sidecar — see known gaps |
| 1 — the intake exists and does nothing | **done (agent + matrix + merge)** | `tools/fixture_intel/*` (54 tests: `agent`/`matrix`/`merge` + `sources` + `verify_fetch`); full-slate run: 819 blocks, `{partial: 809, unavailable: 10}`, exit 0 |
| 2 — visible to reviewer + report | **done** | `candidates._attach_intel`, `report.intel_section`, `analyst.build_stats_packet` intel keys (61 tests incl. `test_analyst`) |
| 3 — `support` as a tie-break only | **done (flag off)** | `k_f` appends support LAST; `test_intel_rank_tiebreak.py` pins that it cannot outrank an earlier key |
| 4 — `contradicted` as an exclusion | **done (flag off)** | the §4.5 rule applied to the pick in `_intel_rule` (row 4 exclusion needs `support ≥ support(pick) + switch_delta`; row 5 vetoes the fixture when nothing clears it); red-test inventory at `phase4_redtests.md` |
| 5 — MODIFY as a verdict | **done (flag off)** | `intelVerdict` ∈ {KEEP, DOWNGRADE, SWITCH, VETO} + `to`; all six §4.5 rows pinned one-per-test in `test_intel_verdict.py` |
| 6 — the four golden fixtures | **done at the decision layer, one tolerance UNMET** | `phase6.json`: Brugge KEEP, Crevillente **SWITCH** (AH −0.5 → DC), Toulouse KEEP, Viking KEEP — the verdicts and markets hold; **Toulouse's stated ordering tolerance does not** (the recorded matrix scores corners 72.0 vs Over 1.5 66.0, the plan asks for Over 1.5 ≥ corners), recorded as `tolerance.met = false` rather than edited into agreement |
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
- **A quote shorter than six words was refuted by construction** in `verify_fetch.confirm_claim`
  (measured 2026-10-26: the old 6-token shingle rule gives `want={"over 2.5 goals"}` against a
  page's 15 shingles, intersection empty ⇒ `confirmed=False` for a sentence sitting on the page).
  `False` is the value that may support a veto, so a length bug could have vetoed a pick. Now
  normalised token containment, one rule for every quote length, pinned by
  `test_verify_fetch.py::test_a_SHORT_quote_on_the_page_confirms_too`.

## Review pass, 2026-10-26 (two-axis review of the first commit)

The commit was reviewed along two axes (repo standards, and the plan as spec). Three defects
were in the headline claim itself — "ships inert" — so they were fixed here rather than filed:

1. **`candidates._attach_intel` published blocks with `enabled=false`.** That put
   `intel.support.*` in the analyst packet, where the reviewer may cite it and VETO — a
   selection change with every switch off. The master flag now gates the function;
   `test_intel_report.py::test_a_block_publishes_nothing_while_the_master_flag_is_down` pins it.
2. **The tier downgrade rode `enabled` alone**, so Phase 3 (`rank=tiebreak`) would have shipped
   Phase-4 behaviour and its "≤2 picks change on a 39-board" acceptance could never have been
   met. `intelWeak` is now stamped only when `gate = "on"`.
3. **§4.5 was approximated.** `contradicted` excluded unconditionally — looser than row 4, which
   requires an alternative at `support(pick) + switch_delta` — and the verdict named SWITCH for
   any contradicted market in the pool while row 1 (`INTEL_NA`) was unreachable. The rule now
   applies to the PICK, one test per row, and row 5 vetoes the fixture (`reason
   INTEL_CONTRADICTION`) when nothing clears the delta.

Also fixed: §5.2 TTL is enforced where the block enters the run (`_live_intel`, against the run
clock) instead of being a flag nobody read; `intel_contract` / `intel_alignment` are registered in
`test_manifest.NAMES` so "guarded" is true rather than a claim in prose; the deleted
`## Crown-mode shadow procedure` heading in `docs/PROMOTION_CHECKLIST.md` is restored.

Also fixed in the same pass, from the gstack-style red-team lens rather than the two-axis
review (each was a way the "inert" claim could be true of the *code paths we tested* and
false in production):

- **The intake wrote `"enabled": false` into every block**, and `parse_intel` refuses such a
  block while the merge was plain fill-only — so those blocks were un-replaceable. Flipping
  `intel.enabled` and re-running the intake would have printed "merged, exit 0" and changed
  nothing. The key is no longer written, a dead/partial block is refillable, and the audit row
  now carries `mergeFilled` / `mergeReplaced` / `mergeSkipped`.
- **A block rode the RECORD with the flags off**, so it would have been copied into the
  delivered `method_<date>.json` (unvalidated, and enough to make a same-date rerun archive the
  previous artifact). `_intel_record_block` gates on the master flag;
  `test_intel_absent_is_noop.py::test_a_sidecar_that_carries_intel_adds_nothing_to_the_record`
  pins it — the old licence test could not, because today's sidecar has no `intel` key.
- **`intelSupport: None` became `-1.0` in `k_f`**, ranking a market the matrix never scored
  BELOW one it scored 0.0. The key is written only when support exists and the tie-break
  component is `(1, support)` / `(0, 0.0)`.
- **The report path never applied the TTL** and always published `stale: false`, because
  `intel_summary` needs `now` to measure an age. The run clock is now threaded through
  `build_fixture` → `_attach_intel`.
- **`directive_select.py` was outside the digest lock** — the file that owns the entire §4.5
  rule was the one file a silent edit could move without a manifest failure. It is now in
  `test_manifest.NAMES`, and the test parses the canonical `- <short>: <digest>` lines instead
  of substring-matching the document (a hash pasted into prose no longer satisfies the lock).

**Known gaps, carried forward deliberately (each named, none hidden):**

- **The `k_f` tie-break now prefers evidence over silence.** With `rank="tiebreak"`, a market
  the matrix is silent about can lose a tie it would have won before intel existed. That is a
  bias, not a neutral tie-break, and Phase 3's acceptance ("≤2 picks change on a 39-board") is
  what decides whether it is tolerable. The flag ships off until then.

- **`verify_fetch.confirm_claim` has tests but no caller.** The §6.4 "confirm the claim a veto
  rests on" step is implemented and now covered (`test_verify_fetch.py`, 15 tests, no socket
  opened), but nothing invokes it: the veto path still trusts the block's own quote. Wiring it
  means a network call inside the selection path, which is a deliberate decision, not a TODO
  someone forgot.
- `intel.min_prediction_sources` is pinned in the contract but reads as dead code: the agent's
  `partial` decision counts rows and sources, not *prediction-class* sources. §6.2 asks for the
  latter. Cheap to wire, not wired.
- **Phase 0's board-vs-snapshot check is a cross-day check, not a lock.** It skips unless the
  recorded `sidecarSha256`/`nowUtc` still describe the live inputs doc, and
  `.tmp/fixtures/sportybet_today.json` is overwritten by the daily scrape — measured
  2026-10-26: recorded `4d8e0e8d…`, live `353d526a…` at the same path and clock, so the test
  **skips** and enforces nothing that day. What holds on every clone and every day is the
  determinism pin (`test_intel_absent_slate_is_identical_across_two_runs`, 2 real runs) and the
  record-path pin (`test_a_sidecar_that_carries_intel_adds_nothing_to_the_record`). Making the
  snapshot permanent needs the 3-fixture slice — computable from the sidecar with no clock
  (`_slice_ids`) and small enough to commit next to `intel_golden_4.json` — frozen into
  `tools/oracle_engine/fixtures/`, then re-recorded. Not done here; it belongs with the flip,
  when the board must hold still across days.
- §5.4's "quotes are capped (≤280 chars)" has no enforcement anywhere in the intake.
- `intel.retention_days = 30` is pinned and unpruned — nothing deletes an old block.
- Appendix A items 1, 2, 3 and 6 of the plan were documented, not executed.

