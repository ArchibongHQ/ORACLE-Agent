# Fixture intelligence — phase status (2026-10-26)

Companion plan: `docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md`.
Frozen interfaces: `docs/plans/FIXTURE_INTEL_INTERFACE_FREEZE.md`.
**Owner approval is still required before any flip.** Every flag ships inert.

| Phase | State | Evidence |
|---|---|---|
| 0 — pin today's behaviour | **done** | `phase0.json` (board hash `1d586a9e…`, 2 rows, `fullSlateIdentical: true`), `test_intel_absent_is_noop.py` (5 tests); the board-vs-snapshot check skips once the daily scrape replaces the sidecar — see known gaps |
| 1 — the intake exists and does nothing | **done (agent + matrix + merge)** | `tools/fixture_intel/*` (54 tests: `agent`/`matrix`/`merge` + `sources` + `verify_fetch`); full-slate run: 819 blocks, `{partial: 809, unavailable: 10}`, exit 0 |
| 2 — visible to reviewer + report | **done** | `candidates._attach_intel`, `report.intel_section` (matrix count, sources with URLs **and quotes**, support table), `analyst.build_stats_packet` intel keys (68 tests incl. `test_analyst`) |
| 3 — `support` as a tie-break only | **done + measured (flag off)** | `k_f` appends support LAST, pinned so it cannot outrank an earlier key; **measured 2026-10-26 on 4 slates: 0 board rows and 0 picks changed (threshold ≤2), with 75 fixtures that actually contained a `k_f` tie** — `phase3.json` |
| 4 — `contradicted` as an exclusion | **done + measured (flag off)** | the §4.5 rule applied to the pick, one test per row; **measured with `gate` shadowed on across 4 slates: 31 exclusions, 0 without a named `killerRow`, 0 NO BET without a reason, §3b invariants held** — `phase4.json`. Two real defects were found and fixed by that measurement (below) |
| 5 — MODIFY as a verdict | **done (flag off)** | `intelVerdict` ∈ {KEEP, DOWNGRADE, SWITCH, VETO} + `to` on the record, and `report.intel_verdict` renders the one-line KEEP/MODIFY form plus the I7 price comparison against the top-supported market; 12/6/7/6 SWITCH and 3/5/1/3 DOWNGRADE measured across the four slates |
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

## The Phase 3 / Phase 4 / Phase 5 measurements (2026-10-26)

Both of those phases were marked done on the strength of their code paths. They are
measurements, so they were measured — `python -m tools.oracle_engine.measure_intel_shadow`,
which shadows `directive_select._P` in-process and never touches `contract/method_params.json`
(no flag was flipped; no network call, no panel spend).

Four slates were available with dated sidecars (2026-10-26, 10-23, 10-04, 10-03), sliced to the
45 richest fixtures each (`marketCount` desc, `eventId` asc — the Phase 0 rule).

| slate | board rows | `k_f` ties | rank Δ | gate Δ | partial Δ | verdicts (KEEP / SWITCH / DOWNGRADE / VETO) |
|---|---|---|---|---|---|---|
| 2026-10-26 | 31 | 16 | 0 | 19 | 0 | 20 / 12 / 3 / 1 |
| 2026-10-23 | 38 | 34 | 0 | 19 | 0 | 25 / 6 / 5 / 2 |
| 2026-10-04 | 19 | 0 | 0 | 14 | 0 | 15 / 7 / 1 / 2 |
| 2026-10-03 | 26 | 25 | 0 | 15 | 0 | 15 / 6 / 3 / 2 |

- **Phase 3 acceptance: MET.** `rank="tiebreak"` moved **0** picks and **0** board rows on all
  four slates, against a threshold of ≤2 — and the tie count (75 fixtures) says the slate
  actually contained ties, so this is not the vacuous "no tie existed" result.
- **Phase 4 acceptance: MET on all three checks.** 31 candidates excluded across the four
  slates, **0** without a named `killerRow`, **0** NO BET records without a reason, and §3b held
  (≤39 rows, one leg per fixture, no Over+Under twin). The gate is *not* cosmetic: 14-19 picks
  per slate change under it, which is the number an owner has to accept before flipping.
- **Phase 5 provenance: measured, and the measurement is why `report.intel_verdict` exists** —
  every verdict in that table came off the record, which is the path that was previously dead.
- **The inertness licence, measured end-to-end:** with `enabled` on but the *real* intake's
  blocks (no panel, so all 45/45 `partial`), **0** picks and **0** board rows changed on any
  slate. §4.5 row 6 holds on real data, not just in a unit test.

### Two real defects the measurement found (both fixed here)

1. **A vetoed fixture was still slipped.** Row 5 sets `pick = None` but keeps the candidate
   pool on the record, so `directive_slips.build_slip` slotted an eligible market from a
   pick-less fixture into TOP39 and `select_board` died with
   `TypeError: 'NoneType' object is not subscriptable`. Any flip of `gate` would have crashed
   the first slate containing one veto. Fixed by carrying an `intelVetoed` fact on the record
   and refusing eligibility for it (`is_eligible`), the same gate every other exclusion uses.
2. **A SWITCH was recorded as KEEP.** `intelExcluded` lives on the candidate objects and the
   analyst's rebuild pass re-runs the choice on the same pool: pass 2 read the already-switched
   market as "not contradicted, support unknown" and overwrote the verdict with KEEP, while
   `intelVerdictSource` still said `INTEL_SWITCH` and `intelTo` still named the target (measured:
   12 switch fixtures on one slate, all labelled KEEP). Fixed by clearing the derived mark at
   the top of every pass; pinned by
   `test_intel_verdict.py::test_a_second_identical_decision_pass_returns_the_same_switch`.

Both were invisible while the flags are off, which is exactly what Phase 4's acceptance exists
to catch.

## Known gaps, carried forward deliberately (each named, none hidden)

- **The `k_f` tie-break now prefers evidence over silence.** With `rank="tiebreak"`, a market
  the matrix is silent about can lose a tie it would have won before intel existed. That is a
  bias, not a neutral tie-break. The measurement above bounds it at **0 changed picks on four
  slates with 75 tie fixtures**, but a synthetic-support run is a sensitivity bound, not the
  39-board the owner will see; re-run the harness on the first panel-populated slate before the
  flip.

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
- Appendix A items 1, 2, 3 and 6 of the plan were documented, not executed — **since executed
  2026-10-26; the record is at the end of the plan's Appendix A.**

## Closeout, 2026-10-26 (the three "done" claims that were not, and the plan's own drift)

**1. Owner decisions D-1…D-7 are taken** — `OWNER_DECISIONS_2026_10_26.md`, with the reasoning and,
for each, what it does *not* authorise. Nothing in that document flips a flag.

**2. The plan's text now matches the code** where it did not (each amendment is marked in place):
lock per sidecar instead of one global lock; audit trail is one row per **run** under `.tmp/` instead
of one per fixture under `docs/evidence/`; the coverage-line example no longer mixes a slate histogram
with one fixture's panel fraction; `no_api_key` (the code's spelling) instead of `no_key`; `thin`
surfaced where it actually lives; D-5's JSONL deviation recorded.

**3. The intake now reports honestly.** The coverage line prints every status even at zero, the
prediction denominator, the panel numerator/denominator and the `thin` count; the audit row carries
`wallMs`, the thin ids, the source counts and the archive result; `retention_days` prunes the archive
**and** the audit directories; `min_prediction_sources` is wired (and documented as non-binding while
every panel claim is prediction-class); quotes over 280 characters are cut at a word boundary and
marked `quoteTruncated`.

**4. D-5 and D-6 are implemented, not just decided.** `tools/fixture_intel/history.py` writes one
JSONL per slate (numbers only — no quotes), prunes by retention, and exposes `scored_picks()`, which
is Phase 7's "≥150 scored picks" entry condition expressed as a query rather than a memory. The report
card and the analyst packet both carry `supportCalibration: "uncalibrated"`.

**5. The manifest lock can no longer be satisfied by the wrong file.** `oracle_indep_run.py` and
`run.py` both derived the label `run`, so two `- run:` lines existed and a digest for one satisfied the
check for the other. There is now an explicit `SHORT` override plus two tests (unique mapping, no
duplicate label in the document).

**6. The four files that sat unstaged for a day were not leftovers at all** — they are PR #215
(`fix/post-mortem-reads-start-snapshot`), which was open, green and merged on 2026-10-26. That PR is
also what makes a starved CI runner report `VERDICT_RESOURCES` instead of "treat this as a code
failure", which is exactly the failure this session hit twice.

