# Audit — evidence-only engine and Under 3.5 / Under 4.5 policy (2026-10-21)

## Scope

This audit covers the new Python evidence path:

- `tools/oracle_engine/evidence_engine.py`
- `tools/oracle_engine/test_evidence_engine.py`
- `tools/oracle_engine/__main__.py` — `evidence` subcommand dispatch
- `tools/oracle_engine/run.py` — `--engine evidence` dispatch only

It does **not** cover the older 67-file TS/Python work. That set is archived in
`stash@{0}` and `.tmp/backup/2026-10-21-prior-work/`; it was not merged. Only
the two verified goal-rich IDs (UCL and Saudi Pro League) were salvaged from it
because the evidence replay needs them to label PSG/Stuttgart and Al Nassr
correctly.

## Owner decisions applied

| Question | Decision |
|---|---|
| Does the “stats project >2–3 goals → no Under” rule apply to Under 3.5? | **No — Under 4.5 only.** Under 3.5 remains governed by positive EV and its noise floor. This preserves Stuttgart Under 3.5 on the reference 9-leg slip. |
| What is “strong stats-backed evidence” for Under 4.5? | Independent two-sided non-mirrored real xG, positive EV, a gap that clears the noise floor, and no opposing family. `n >= 3` is not required because the sidecar’s xG blocks omit `n`. |
| Expected-goals gate | Allow when match expected total `<= 2.5`, **or** league total `<= 2.6`, **or** a cup final; never above a hard cap of `3.0`. |
| Cup context | **Cup finals only** may lift the 2.5 match threshold. Ordinary cup matches still need `<= 2.5`. |
| Where may U4.5 appear? | Value board and evidence-only when the gates pass; never in `evidenceNoUnders`; rejected rows stay visible in analysis. |
| TS/legacy scope | Python evidence engine only for this change. The prior TS `underBan` attempt is archived and untouched. |
| Al Nassr Under 4.5 | It fails the gate. Al Nassr is not removed: its best remaining goals candidate is **Under 3.5**, which stays in `goalsCandidates` and the analysis. It is not booked in the strict 9/8 slips because its xG is one-sided/proxy. |

## Reference replay

Command:

```powershell
python -m tools.oracle_engine evidence --date 2026-10-20 `
  --sidecar .tmp/fixtures/archive/sportybet_2026-10-20.json.gz `
  --now "2026-10-20T09:53:35.322Z" `
  --out .tmp/oracle_engine/review_2026-10-20_evidence --json
```

Exact result:

- Evidence-only: **9 legs**, model odds **30.499923957991484**
- No-Unders: **8 legs**, model odds **17.3295022488588**
- Value board: **23 legs**
- Fixtures: `158`
- Value-bet fixtures: `23`
- Goals-candidate fixtures: `134`
- Admitted rows: `341`
- Bookable rows: `46`

The evidence-only legs are:

1. Gillingham — Home Over 0.5 @ 1.42
2. Rotherham — Away Over 0.5 @ 1.38
3. Cheltenham — Home Over 0.5 @ 1.34
4. Stuttgart — Under 3.5 @ 1.76
5. York — Away Over 0.5 @ 1.43
6. Chesterfield — Away Over 0.5 @ 1.47
7. Rochdale — Home Over 0.5 @ 1.30
8. Liverpool — BTTS Yes @ 1.61
9. Luton — BTTS Yes @ 1.50

The no-Unders slip is the same list minus Stuttgart Under 3.5.

The dispatch path was also checked:

```powershell
python -m tools.oracle_engine run --engine evidence --date 2026-10-20 `
  --sidecar .tmp/fixtures/archive/sportybet_2026-10-20.json.gz `
  --now "2026-10-20T09:53:35.322Z" `
  --out .tmp/oracle_engine/review_2026-10-20_evidence_run
```

It printed `evidence-only 9 legs @ 30.50; no-unders 8 legs @ 17.33; value board
23 legs`, and the JSON totals were exact.

## Under 4.5 gate details

`DEFAULT_PARAMS`:

```python
under45Ships = True
under45RequiresIndependentXg = True
under45MaxExpectedGoals = 3.0
under45LowScoringTotal = 2.5
under45LowLeagueTotal = 2.6
under45AllowCup = True
```

A U4.5 row is bookable only when all of these hold:

1. It passes the normal admission tests (positive edge, positive EV, model noise
   floor, allowed market, no opposing family, price/probability minimums).
2. Its xG is independent and two-sided; mirrored/proxy xG is not enough.
3. The fixture’s expected total is at or below `3.0`.
4. At least one low-scoring context is true: match expected `<= 2.5`, league
   total `<= 2.6`, or a cup final.

Rejected U4.5 rows remain in `analysis` and `rejections` with explicit reasons
such as `under45_requires_independent_xg` and `under45_not_low_scoring`.

## Al Nassr

Al Nassr v Neom, Saudi Pro League:

- Expected total: `2.5223`
- xG: one-sided `google_ai` (proxy; not independent)
- U4.5: admitted for visibility, **not bookable**
- Reasons: `insufficient_independent_evidence`,
  `under45_requires_independent_xg`, `under45_not_low_scoring`
- Best remaining goals candidate: **Under 3.5**, `p = 0.7405289843466347`,
  `EV = 0.19225166479808187`, support `1/1`
- Classification: `GOALS_CANDIDATE_NO_VALUE`

The fixture is therefore not removed from the selections/candidate list; it is
simply not booked on U4.5. The older full-slip file
`.tmp/analysis/book_picks.json` also used Al Nassr Under 3.5, so this replacement
is consistent with that history.

## Under 3.5 on goal-rich fixtures

Stuttgart’s UCL Under 3.5 remains the reference leg:

- Expected total: `3.14`
- Independent understat xG
- Gap `0.312` against the UCL `0.30` noise floor
- `goalRich: true` on the slip leg

---

# Audit addendum — delivery integrity on 2026-10-21 (`ENGINE_MISMATCH`, slip leg drops, CLV staleness)

Written after the 11:34 UTC delivery of `oracle-top39-bets-2026-10-21.html`
(5 picks, 3 booked codes, 2 distinct share codes). Three defects were found and
fixed; one is a **known open parity gap** and is flagged, not papered over.

## 1. Verifier mode was `ENGINE_MISMATCH` on every pick — root cause recorded, not fixed

`verify_2026-10-21.json`:

| field | value |
|---|---|
| `mode` | `ENGINE_MISMATCH` |
| `summary` | `{total: 5, PASS: 0, DROP: 0, SAFETY_ONLY: 5}` |
| `disagreement.share` | `0.727` (8 of 11 fixtures, threshold 0.25) |
| `slip_legs_summary` | `{PASS: 8, DROP: 7}` |
| alerts | 7 × `SLIPS_MISMATCH(...)`, `ENGINE_MISMATCH`, `SLIP_LEG_DROP` |

The engine's own internal comparison agrees with itself (`census.selection =
{mode: shadow, same: 3, differ: 0, none: 23}`). The disagreement is entirely
between `tools/oracle_engine` (authority, `ORACLE_ENGINE=python`) and
`tools/oracle_verify` (independent audit). The verifier's `derive()` selected
**Unders the engine never selects** — `Under 2.5`, `Under 3.5`, `Under 1.5`,
`Away O/U Under 2.5`, `1st Half Under 1.5`, `Both Halves Under 1.5 No` — plus
`Over 3.5` on a fixture the engine refuses with `AUDIT_FAIL(FAIR)`. The engine's
2 `Double Chance` picks were called `METHOD_DISAGREE(verifier: NO BET)`.

So the audit is currently verifying a **different selection policy**, not the
engine's arithmetic. The arithmetic half is fine: the three fixtures both sides
picked agreed on market, tier, fair, p and edge (`_method_diff` clean).

**This is the top open item and it needs its own work item** (mirror
`directive_select`'s ranking + eligibility into `oracle_verify`, or make the
verifier's derivation read the engine's candidate set instead of re-deriving it).
It is not fixable by tuning a threshold: 0.727 is structural.

**Reproducibility defect found while investigating:** `verify_<date>.json` is not
reproducible after the fact — `.tmp/fixtures/sportybet_today.json` is overwritten
by the next scrape. `inputs_2026-10-21.json` records
`sidecarSha256 = 28f9a2bb…a207`, and the file on disk is `8dda10c0…db03`
(100 events vs the 183 the run analysed). Proposed follow-up: snapshot the
sidecar the verifier is handed (`.tmp/oracle_engine/sidecar_<date>.json`) so any
`verify_<date>.json` can be re-derived.


## 2. Method disagreement was deleting inventory (fixed)

`checks.py` turned **any** leg reason into `DROP`, including `SLIPS_MISMATCH`
which only means "the verifier's own derive put different legs in that slip".
On 2026-10-21 that dropped every `EVENING_KO` and `RESULTS` leg and 2 of the 3
`TOP39` legs, which is why the card booked 3 codes with only 2 distinct share
codes (`S41EFH` TOP39; `RVG4MF` shared by GOALS_ONLY/MORNING_KO).

`§11.3` already says a safety-passing *pick* in `ENGINE_MISMATCH` ships labelled,
never dropped. The fix applies the same rule to *legs*:

- `SLIPS_MISMATCH(...)` (membership) is now **soft**: it labels the leg
  `SAFETY_ONLY` in `ENGINE_MISMATCH` and still reports in `alerts`.
- `SLIP_LEG_MISMATCH(...)` (the two sides agree on the leg but its numbers
  differ) and every structural/safety reason **still DROP**, in every mode.
- In `NORMAL` mode nothing changes: a genuine one-sided mismatch still drops.

Pinned by `tools/oracle_verify/test_method_v20.py::test_method_mismatch_labels_legs_instead_of_deleting_slips`.

## 3. Stale CLV bookkeeping (fixed)

`refreshClvLedgerFromArtifacts` only ran when a closing-odds **snapshot** landed.
The 11:34 re-price re-rendered the board from 6 picks to 5 without a snapshot, so
`clv_ledger_2026-10-21.json` and the F1 coverage clock kept `picks: 6`
(`2/6 matched`, `33.3%`) against a 5-pick delivered board — and settlement grades
off that ledger.

`refreshClvLedgerIfBoardChanged` now rebuilds the ledger whenever
`top39_final_<date>.json` is newer than `clv_ledger_<date>.json`, called at the
top of every `closing-odds-sweep` tick (so it runs even when nothing is due).
Two `statSync` calls per tick when nothing changed. Pinned by
`apps/worker/test/clvLedgerRefresh.test.ts`.

## 4. Booking-code invariant (docs corrected, no code change)

`docs/PIPELINE_MAP.md` §3b R2 still said "exactly 4 booking codes". Since
`METHOD_VERSION 2026-10-15.1` the `directive` delivery carries the eleven §23
slips (`slipPolicy.ts` `SLIP_KINDS_SEVEN` + `SLIP_KINDS_THEMED`), one code per
non-empty slip, with "no qualifying legs today" for the empty ones. R2 is

## Test-pin updates (all stale, all traceable to the 2026-10-21 roll-out)

| test | old pin | why it was stale |
|---|---|---|
| `tools/oracle_engine/test_specials.py` | count 1X2 books `shadow` / not live | `cards_1x2`…`sot_1x2` went live (98 live / 0 shadow) |
| `tools/settlement/test_promotion_report.py` | `points/cards/cards_1h/cards_1x2` status `shadow` | same roll-out; `promotion_hold` still blocks promotion |
| `tools/oracle_verify/test_method_v23.py` | `cards_1x2_h` is "not allowed" | it is an allowed, live market now |
| `tools/oracle_engine/test_method_amendments_23.py` | `cards_1x2_h` / `offsides_1x2_h` block eligibility | same; replaced with an id the contract does not carry + the `odds <= 1.0` blocker |
| `tools/test_render_directive_seven.py` | no "Double Chance" / "Draw No Bet" in the card; `Home win`/`Draw` absent from calibration; SPECIALS shows `not yet:` | Double Chance, Draw No Bet and 1X2 are live and render; the cards/points/shots/sot markets are live, so a themed slip states "no qualifying legs today" instead of a promotion wait |

One failure remains and is **pre-existing, proven not caused by this work**:

- `tools/oracle_verify/test_method_v20.py::test_self_slate_passes` — 41 picks
  fail `§11.2` safety on the frozen 2026-10-09 fixture. Reproduced with
  `checks.py` restored from `HEAD` (identical `SAFETY_DROP` alert), so the
  fixture predates the current contract, not the leg-verdict change.

## Deleted

`.tmp/reports/oracle-fixtures-markets-2026-10-21.html` (8.95 MB) — the unsent
legacy fallback that was never delivered. `delivery_ledger.json` holds exactly
one 2026-10-21 record (`oracle-top39-bets-2026-10-21.html`, 164 352 bytes,
10:34:11Z), so there was **no duplicate delivery**.

amended in place; the surviving invariant is *no code that is not a slip, and
every non-empty slip gets its code*.


A goal-rich league is a candidate label, not an automatic Under veto. Under 3.5
must still clear its noise floor and pay positive EV.


## 5. Ledger join could not read the Python engine's Double Chance labels (fixed)

`clvLedger.closingOddsFor` matched `double chance 1x|12|x2` but not the Python
engine's spelling (`Double Chance Home or Draw`, `… Home or Away`,
`… Draw or Away`). Since `ORACLE_ENGINE=python` is the default board, **every DC
pick stamped `unresolvable_market` and could never match a closing price** — a
silent hole in the CLV KPI and in the F1 coverage clock built on it. Three
prefix checks added; pinned by `packages/runtime/test/clvLedger.test.ts`
("Python engine DC labels").

## 6. The day's artifacts were rewritten after delivery (reported, not repaired)

At **11:06–11:07Z** a non-delivering run replaced the whole 10:34Z artifact set:

| artifact | delivered run (10:34Z) | after the 11:06Z rerun |
|---|---|---|
| `slate_2026-10-21.json` | — | 24 rows |
| `method_2026-10-21.json` | 5 board rows | 34 board rows |
| `top39_final_2026-10-21.json` (+`.prev`) | 5 `selectedTop39` | 23 (legacy TS board, caption "23 picks") |
| `booking_2026-10-21.json` | 3 codes / 2 distinct | single `code` |
| `delivery_ledger.json` | 1 record, unchanged | 1 record (nothing was delivered) |

The delivered card is still the 5-pick Python one (`oracle-top39-bets-2026-10-21.html`,
164 352 B, `1956f7cb…`). Nothing in the ledger records the rerun, so **the day now
has two disjoint boards: the one that shipped and the one the artifacts describe.**

Consequence for the CLV ledger: `readTodayClvPicks` reads `top39_final`, so the
ledger's denominator follows whichever board last wrote that file. It was rebuilt
from the shipped code path after the rerun (`0/23`, honest — those fixtures had no
T-30m snapshot yet in the 25–35 min window) so it matches the artifact, not the
card. **Whoever owns the rerun needs to decide which board is canonical before
settlement grades today**, and the rerun should not overwrite a delivered day's
artifacts without a delivery record.

**Follow-up worth doing:** make `top39_final_<date>.json` write-once for a given
delivered `contentHash`, or have the rerun path refuse to clobber a day whose
`delivery_ledger` already holds a record.

## Verification

- `python -m compileall -q tools/oracle_engine` — clean.
- `python -m pytest tools/oracle_engine/test_evidence_engine.py -q` — **22
  passed in ~28s**.
- `python -m pytest tools/oracle_engine/test_method_params.py
  tools/oracle_engine/test_evidence_engine.py -q` — **228 passed**.
- Direct evidence CLI — exact 9/8 replay above.
- `run --engine evidence` dispatch — exact 9/8 replay above.
- `pnpm --filter @oracle/engine test` — **102 files / 2072 tests passed**.
- `pnpm --filter @oracle/runtime test` — **93 files / 1582 tests passed**
  after pinning the contract Benter defaults in `directiveBookingCodes.test.ts`.
- `pnpm biome ci .` — **0 errors**, 108 warnings, 122 infos across 628 files.
- Full `python -m pytest tools/ -q` — rerun in progress on the clean baseline;
  the old 14-failure list is not assumed.

## Known limitations and prior work

- The fotmob/understat xG blocks in the sidecar omit `n`. They count as
  independent evidence flags but are not blended into the lambda; the output
  marks `modelUsed: false`. This is the same behavior as the reference card and
  is stated in the report.
- The earlier 67-file TS/Python set is archived in `stash@{0}` and
  `.tmp/backup/2026-10-21-prior-work/`; it is not merged. Its global
  `packages/engine/src/safety/underBan.ts` and the goal-rich U3.5/U4.5 ban in
  `tools/oracle_engine/directive_select.py` conflict with the owner policy.
  Disposition: `docs/audits/2026-10-21-prior-work-triage.md`.
- The TS/legacy `underBan` path is intentionally unchanged in this commit.
- The runtime test `directiveBookingCodes.test.ts` now pins the contract Benter
  defaults, so the git-ignored local `contract/method_state.json` cannot change
  the LIVE_UNVERIFIED margin test.


# Addendum 2 — late 2026-10-21: verifier survival, pick-level parity, fixture immutability

Owner scope for this pass: **P3** (fixture snapshot immutability), **P4** (verifier /
engine parity), **P5** (`test_self_slate_passes`). P0 (delivery decision), P1 (worker
restart) and P2 (write-once artifacts) were explicitly **out of scope** and are
untouched: `delivery_ledger.json` still holds exactly one record (the 10:34Z card
`1956f7cb…`), the 12:28Z seven-code board is **not** delivered, and no service was
restarted.

## 10. The verifier could not run at all on the 12th slip (fixed)

`contract/method_params.json` gained **slip 12 `XG_BACKED`** during the day (working
tree, uncommitted: `+200/−95`; `slips.kinds`, `max_legs` and `labels` all carry it, and
the engine side `tools/oracle_engine/directive_slips.py` plus the TS side `slipPolicy.ts`,
`directiveGuard.ts`, `deliveryCaption.ts`, `render_directive.py` were taught it).

`tools/oracle_verify/slips7.py` was not. `qualifies()` ends in `raise ValueError(kind)`,
so `method.derive() → slips7.build_seven()` died:

```
tools/oracle_verify/slips7.py:365: ValueError: XG_BACKED
tools/oracle_verify/method.py:1897  _prov_slips, _ = _s7.build_seven(analysed, P)
```

Measured before the fix:

- `python -m tools.oracle_verify --slate … --sidecar …` exits with that traceback on
  **every** run — the independent verifier was dark for the rest of the day;
- `tools/oracle_verify/test_method_v20.py::test_self_slate_passes` errored in fixture
  setup with the same traceback (this is what the "41 `SAFETY_DROP`s" note had become);
- `tools/oracle_verify/test_method_v23.py` — 5 failed / 86 passed.

Fix (a knowledge gap labels, it does not delete):

- `slips7.MODELLED_KINDS` + `is_modelled()`: the eleven kinds the verifier can rank.
  `build_seven(analysed, P, skipped=None)` skips the rest and reports them.
- `method.derive` returns `unmodelled_slips: ["XG_BACKED"]` and an **empty**
  `slips["XG_BACKED"]` — the verifier never invents legs for a rule it does not have.
- `checks7.method` labels those legs `SLIP_UNMODELLED(<slip>: verifier has no rule for
  this slip kind)` instead of `SLIPS_MISMATCH`; an empty `ours` would otherwise report
  every engine leg of slip 12 as a disagreement.
- `checks.verify` treats `SLIP_UNMODELLED(` like `SLIPS_MISMATCH(` at leg level:
  `SAFETY_ONLY`, never `DROP`. `checks7.structural` still checks those legs (allowed
  market, price verbatim, floor, analyst veto) — the shipped-slip gate is unchanged.


## 11. P4 — pick-level parity: a knowledge gap labels, it does not delete

Recorded in §2 for slip legs; the same defect existed for **picks**. `verify()` dropped
any pick whose `safety` list was non-empty, so a market the contract allows but the
verifier has no universe row for (`LABEL_UNKNOWN`) or cannot price from the sidecar
(`FAIR_UNDEFINED`) was deleted as if it had failed a check. On the 11:24Z board those
were `Total Booking Points Over 15.5` and `Corners 1X2 Away` (only `LABEL_UNKNOWN`, i.e.
allowed by `allowed_markets`).

`checks.SOFT_PICK_PREFIXES = ("LABEL_UNKNOWN(", "FAIR_UNDEFINED")`: those reasons now
produce `SAFETY_ONLY` with the reason kept; every proven failure still `DROP`s
(`ODDS_NOT_VERBATIM`, gates, `NOT_ALLOWED_MARKET`, `RESTRICTED_MARKET`, `LABEL_MISMATCH`,
method veto).

Measured with the exact command `spawnVerifier` uses (`--profile normative`,
`--now 2026-10-21T11:24:37.978Z`):

| slate | picks | PASS | DROP | SAFETY_ONLY | legs |
|---|---|---|---|---|---|
| `verify_2026-10-21.json` (pipeline, 11-slip board, pre-fix) | 53 | 0 | **16** | 37 | 21 DROP / 158 |
| 12-slip board on disk now (post-fix) | 55 | 0 | **4** | 51 | 27 DROP / 166 |

**These two rows are not a clean A/B.** The 12:31Z re-run rewrote
`method_2026-10-21.json` with a *twelve*-slip board, so the slate the post-fix run grades
is not the slate the 11:24Z run graded (§6 is why the old one cannot be restored).
Attributable to this fix:

- the verifier runs at all on the current contract (before: traceback);
- the 12 `NOT_ALLOWED_MARKET`/`RESTRICTED_MARKET` pick DROPs present at 11:24Z are gone —
  they were **pool rows graded as single picks**; `checks7.structural` gates the same
  markets at leg level, where 0 `NOT_ALLOWED_MARKET` legs were reported, i.e. nothing
  outside `allowed_markets` ever reached a shipped slip;
- 8 `XG_BACKED` legs are now labelled `SLIP_UNMODELLED` instead of `DROP`.

Still open (the real P4 residue):

- `disagreement.share` on the 12-slip board is **0.984** (54 of 64 fixtures) against
  0.309 on the 11-slip board. `derive()` still selects markets the engine never selects
  (Under 2.5/3.5/1.5, team O/U Unders, Both Halves/2nd Half Unders) and calls the
  engine's Double Chance picks `METHOD_DISAGREE`. Parity means mirroring

## 12. P3 — per-run sidecar snapshots (the archive had the same bug it fixed)

`archiveSidecar()` has kept `.tmp/fixtures/archive/sportybet_<date>.json.gz` since
2026-10-17 — **one slot per date**. Today shows the flaw:
`.tmp/fixtures/archive/sportybet_2026-10-21.json.gz` was rewritten at 12:24:38Z with
`sha256 3e9542ac…`, so the bytes the 10:00 run pinned (`28f9a2bb…`, 183 events) are gone
from the archive as well as from `.tmp/fixtures/sportybet_today.json`, and
`.tmp/oracle_engine/inputs_2026-10-21.json` was rewritten to match (`nowUtc
11:24:37.978Z`, 100 events). Three revisions of one day, one reproducible capture, and it
is not the delivered one.

Written on every live run now (replay runs unchanged):

- `sportybet_<date>_<UTCstamp>_<sha12>.json.gz` + `.sha256` — immutable per-run snapshot;
  the name carries the timestamp and a content prefix, so the `sidecarSha256` recorded in
  `inputs_<date>.json` resolves back to bytes by glob;
- `sportybet_<date>.json.gz` / `.sha256` — unchanged name = newest capture of the date,
  so every existing replay/reader keeps working;
- the pipeline logs `sidecar snapshot <path> (sha256 <sha>)`;
- the prune regex is widened to `sportybet_<date>(_…)?\.(json\.gz|sha256)` so snapshots
  age out with the dated copy.

Test: `packages/runtime/test/engineInputsWiring.test.ts` — "a second run of the same day
cannot destroy the first capture" (two runs, two shas, both snapshots still readable, the
dated pointer is the newest). The old comment "same day again overwrites" *was* the bug.

## 13. P5 — `test_self_slate_passes`

Green by root cause, **without** `xfail`: `tools/oracle_verify/test_method_v20.py` —
**17 passed** (its `test_self_slate_passes` is the §18/§20 corner slips; the fixture error
came from the unguarded 12th slip). `tools/oracle_verify/test_method_v23.py` — **91
passed** (was 5 failed / 86 passed; three "exactly eleven kinds" pins now assert the
twelve-kind reality and two new tests pin unmodelled-slip behaviour).

## 14. Cross-session collision — `test_render_directive_*` was red mid-audit (resolved, §16)

`packages/runtime/scripts/render_directive.py` is modified **in the working tree by
another session** (+120/−4: `XG_BACKED` in `SEVEN`, plus its label and description).
`tools/test_render_directive_seven.py` builds its fixture from a local `LABELS` list that
still has **11** entries, so `make_seven()` raises `IndexError` on the 12th kind:
`23 failed, 60 passed, 2 skipped, 16 errors`. This is **not** caused by the verifier work
above and is left to the slip-12 change; the render gates cannot be trusted until it is
fixed.

## 15. Verification run for this addendum

- `python -m pytest tools/oracle_verify/test_method_v23.py -q` — **91 passed** (226s).
- `python -m pytest tools/oracle_verify/test_method_v20.py -q` — **17 passed** (146s),
  including `test_self_slate_passes`.
- `python -m tools.oracle_verify --slate .tmp/oracle_engine/method_2026-10-21.json
  --sidecar .tmp/fixtures/sportybet_today.json --now 2026-10-21T11:24:37.978Z --profile
  normative --out .tmp/verify_p4_ctrl.json` — runs, exit 1, verdicts written: 55 picks,
  0 PASS / 4 DROP / 51 SAFETY_ONLY; legs 0 / 27 / 139. Re-run after the last tweak:
  54 picks, 0 / 4 / 50; legs 0 / 30 / 164. The slate is being rewritten by a concurrent
  session, so the totals drift between runs; the 4 DROPs and their reason class are
  stable.
- `npx vitest run test/engineInputsWiring.test.ts` (packages/runtime) — **8 passed**,
  both `archiveSidecar` tests included.
- `npx biome check` on the three touched TS files — my edits clean; two pre-existing
  `lint/complexity/useOptionalChain` errors remain at `top39Pipeline.ts:1300`
  (`if (!booking || !booking.code)`, identical text at HEAD) and `:2294`
  (`harness != null && harness.quarantineEnforced …`). Neither line was touched here.
- 4 hard pick DROPs remain, all one class: `LABEL_MISMATCH(2nd Half - Over/Under /
  Under 1.5 cannot be booked as ('2nd Half - Total', 'total=1.5', 'Under 1.5'))` ×3 and
  the Both-Halves twin ×1, each also `ODDS_NOT_VERBATIM(… vs sidecar absent)` +
  `FAIR_UNDEFINED`. The verifier has no booking-label mapping for those two markets, and
  the prices are absent because the sidecar was replaced (§6). Both are the next bounded
  fixes.

## 16. Close-out — the three red gates, and the four DROPs

Everything in §14 and the two open items at the end of §15 is closed here. One structural
note first: the four delegated runs (`verifier-parity`, `legacy-gates`, `render-fix`,
`artifacts-writeonce`) all came back `failed — Unauthorized … re-authenticate Cline`, so
**nothing was delegated**; this section is inline work, and `artifacts-writeonce` was shut
down on purpose because a second live session owns `top39Pipeline.ts` /
`dailyAcquisition.ts`.

### 16.1 The render gate (§14)

`slip_key_seven()` gained the last needle, `("xgbacked", "XG_BACKED")` — last because
`"xgbacked"` is unambiguous and no earlier needle can swallow it, and the kind is label-only
(`book_by_default=false`). `test_render_directive_seven.py` already carried the 12-entry
`LABELS` from the slip-12 change; the only stale literal left was the header pin, now derived
from `len(SEVEN)` so the next kind cannot leave one behind:

- `pytest tools/test_render_directive_seven.py tools/test_render_directive_eleven.py
  tools/test_render_directive.py -q` — **145 passed, 3 skipped** (217 s). §14's
  `23 failed / 16 errors` is gone.

### 16.2 The verifier pin that went stale twice in one day

`test_method_v16.py::test_context_display_only` enumerated result-market **names**
(`Double Chance`, `1X2`, …) and failed on `Home To Win Either Half` (missing), then on
`Draw No Bet` (also missing) — both are class-R rows listed in `allowed_markets.ids`. Fix: ask
`slips7.market_is_live(P, c["market_id"])`, the same admission rule the slips use, so the pin
tracks the contract instead of a hand-kept list.

- `pytest tools/oracle_verify/test_method_v16.py test_method_v17.py test_method_v19.py
  test_method_wp1.py -q` — **134 passed** before the fix, `test_context_display_only`
  failing; **135 passed** after.
- `pytest tools/oracle_verify/test_method_v20.py test_method_v23.py -q` — **108 passed**
  (138 s).

### 16.3 `biome ci .` was red on two import orders plus a generated file

Two error-severity `assist/source/organizeImports` diagnostics (`apps/worker/src/index.ts`,
`packages/runtime/test/sevenSlips.test.ts`) — fixed with `biome check --write`. Then one
leftover: `contract/method_state.json`, a **git-ignored** machine artifact (it lives in
`.git/info/exclude`, which `vcs.useIgnoreFile` does not read), so `biome ci` was red for
anyone who had refitted. Added `"!contract/method_state.json"` to `biome.json` `files.includes`
— the file is generated on every run and never shipped.

- `pnpm exec biome ci .` — **exit 0**, 631 files, no errors.

### 16.4 The whole gate, on a quiet box

Two orphaned `pytest tools/oracle_engine -q` processes from 14:07 (83 min wall, 1.5 k s CPU
each) were still burning cores and one TS test timed out under them — killed before the
re-run. With the box quiet:

| gate | result |
| --- | --- |
| `pnpm turbo run build` | 11/11 tasks, 56 s |
| `pnpm turbo run test --force` | **19/19 tasks** — runtime 1590, engine 2072, worker 246, booking 201, web 25, bot 15, cli 14 |
| `pnpm exec biome ci .` | exit 0 |
| `pytest … v16 v17 v19 wp1` | 135 passed |
| `pytest … v20 v23` | 108 passed |
| `pytest test_evidence_engine test_selection_gates test_xg_backed_slip test_kaggle_fetch test_checks test_slips_ws9` | **95 passed**, the reference replay still exact at `rel=1e-12` (9 legs @ 30.499923957991484, no-unders 8 @ 17.3295022488588) |

`test/slateFileGuard.test.ts > flags AH-shaped codes outside the contract vocabulary` failed
once inside the contended run and passes in isolation (20/20) and in the quiet full run — it
spawns python pipelines and dies of CPU starvation, not of a code defect.

### 16.5 What is still open (carried, not claimed)

- The 4 hard pick DROPs (§15) — `2nd Half - Total` and the Both-Halves twin have no booking
  label in the verifier, and their prices are absent because the sidecar was replaced. Still
  the next bounded fix.
- The write-once guard for delivered days is **not** implemented (`artifacts-writeonce` was
  shut down before it wrote anything); the 10/21 incident — delivered at 10:34Z, artifacts
  rewritten 3× while `delivery_ledger.json` held one record — is documented, not prevented.
- `Restart-Service OracleWorker/OracleBot` needs an elevated shell; this account is not
  administrator (both services run as `LocalSystem` through
  `C:\ProgramData\Servy\Servy.Service.CLI.exe`).

### 16.6 Re-delivery executed — 17:49 WAT, one run, owner-approved

The 13:52 board was never delivered (the daily-delivered guard short-circuits
`--run-report-now`), so the owner approved exactly one `--force-redeliver`. It is reachable
**only** from argv — `workflows/*.md`, `apps/worker/src/*.ts` and `apps/worker/package.json`
were grepped: no cron slot carries it.

```
node dist/index.js --force-redeliver        # apps/worker, log .tmp/redeliver_1733.log
[fixture-report] REDELIVERY override — delivered guard bypassed for 2026-10-21
                 (owner-approved; the new content hash is recorded in the ledger)
[pipeline] V-HARNESS: PASS (mode=live, V-1 20/20 matched · 0 skipped,
                 V-PI PASS 5/5 · V-DIV PASS 80 groups · V-NULL PASS (tail-guarded on
                 board: 0), V-3 PENDING, quarantine 0 ENFORCED)
[fixture-report] DELIVERED engine top39 report for 2026-10-21 (20 picks / 1019 viable)
```

- `fixtureReportDelivered` moved **10:34:11Z, 5 picks / 545 viable →
  16:49:55Z, 20 picks / 1019 viable**.
- Board: `[engine] python decided the board (20 rows)`, census drift informational
  (lake 189 vs sidecar 161 — 28 lake fixtures off the card: kickoff passed or never priced;
  the board reconciles against the sidecar).
- Codes booked (R2 as amended by §23.5/§23.13 — one code per shipped slip):
  `ELITE_BANKERS` UJN9TD 9 · `TOP39` RU8P9N 20 · `BTTS_GG` G0SA5E 3 · `GOALS_ONLY` SASEHN 8 ·
  `CORNERS_OVER` MN9T6F 3 · `EVENING_KO` JZQV45 12. `HALVES` (6 candidates) and `RESULTS`
  (5) shipped "no qualifying legs today" and booked no code. `XG_BACKED` booked nothing —
  display-only, as ruled.
- `booking_2026-10-21.json`: 6 codes / 8 tickets / 55 legs.
- Two verifier ALERTs, non-blocking (the delivery passed the harness anyway):
  `SLIPS_MISMATCH(XG_BACKED: 6 verifier leg(s) missing from the engine slip)` — the verifier
  now models the display-only slip well enough to compare it, and
  `SLIP_LEG_DROP: 11 slip leg(s) failed` across `CORNERS_OVER`, `EVENING_KO`, `RESULTS`,
  `TOP39` and `XG_BACKED`. Same family as §15 — still the next bounded fix, not a regression
  from this close-out.
- `[build-freshness] WARN @oracle/runtime dist STALE (src > dist by 785 s)` is an mtime
  artifact of the turbo cache replay, not a stale build: `packages/runtime/dist/slipPolicy.js`
  carries `XG_BACKED` and `apps/worker/dist/dailyHeartbeat.js` carries
  `dailyHeartbeatVerdict`.
- The long-running daemons were started **before** these commits (2026-10-20 23:26 and
  2026-10-21 12:35), so they still hold the old `dist`. `--force-redeliver` ran the new code
  because it was started explicitly; the 00:00 WAT chain will not, until the services are
  restarted from an elevated shell.

