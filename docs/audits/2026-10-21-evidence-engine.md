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


## 16.7 The seven evening rulings — implemented, and re-audited at HEAD `f8740dcf`

Base `14c6b997`. Eight commits carry these rulings: `7267dccf` (booking coverage),
`625c6ea5` (verifier soft slip legs), `6179c02f` (unpriceable-but-correct pick traced),
`49a9a230` (analyst `SWITCH` + plain wording), `1138f374` (write-once delivery, 00:05 /
09:00 / 09:30), `b84107a7` (bot poll health), `7bc5144c` (handoff), `f8740dcf` (notify pins
the write-once gate at the document path). Every `file:line` below was read at `f8740dcf`
with `git grep` / `Select-String`, not from memory.

**Two earlier statements in this audit are now superseded — kept, marked, not deleted:**

- §16.5 "The write-once guard for delivered days is **not** implemented" — **superseded** by
  §16.7.4 (`1138f374`). The 10/21 incident text stands as the reason it was written.
- §16.6 "the **00:00** WAT chain will not [run the new code]" — the slot itself moved:
  **superseded** by §16.7.7 (`00:05`). The observation that the daemons hold an old
  `dist` is still true.

### 16.7.1 Ruling Q1 — every slip category that produced legs books a code

**Ruling.** HALVES, RESULTS, DEFENCE and SPECIALS stop being display-only and book like the
other slips. XG_BACKED stays display-only — it is never a booking code — and **its leg-parity
check is dropped**, because a slip that can never issue a code cannot mis-ship money, so a
disagreement about its membership is noise rather than a safety defect.

**What changed.** `slips.booked` is `true` for the four themed kinds and `false` for
`XG_BACKED`; `slips.display_only.kinds` is a new key holding exactly `["XG_BACKED"]`. The
runtime mirror `SLIP_KINDS_DISPLAY` / `isDisplayKind` decides both the refusal text and the
`displayOnly` flag. The verifier now tags a display kind `SLIP_DISPLAY_ONLY(...)` instead of
`SLIPS_MISMATCH(XG_BACKED)`, and a slip leg it cannot price (`LABEL_UNKNOWN` /
`FAIR_UNDEFINED`) is **soft** — labelled, never deleted.

**Where it lives.**

| Fact | `file:line` at `f8740dcf` |
| --- | --- |
| `slips.booked` — HALVES / DEFENCE / RESULTS / SPECIALS `true` | `contract/method_params.json:465-468` |
| `slips.booked` — `XG_BACKED: false` | `contract/method_params.json:469` |
| `slips.display_only.kinds = ["XG_BACKED"]` | `contract/method_params.json:471-475` |
| `SLIP_KINDS_DISPLAY` / `isDisplayKind` | `packages/runtime/src/slipPolicy.ts:421`, `:477-478` |
| refusal + `displayOnly: true` | `packages/runtime/src/top39Pipeline.ts:1149-1153`, `:1157` |
| `notDelivered` (D3 brake, now never set for the four) | `packages/runtime/src/top39Pipeline.ts:1160` |
| display kind skips leg parity | `tools/oracle_verify/checks7.py:395` |
| a slip leg's market resolved from its `type_key` | `tools/oracle_verify/checks7.py:40`, `:74`, `:96` |
| slip-leg soft set (a slip leg the verifier cannot price is labelled, never deleted) | `tools/oracle_verify/checks.py:36`, `:1211-1221` |
| the `SLIP_LEG_DROP` alert itself | `tools/oracle_verify/checks.py:1233-1236` |

**How it is verified.** `.tmp/replay-halves2.log` (22:24:59 WAT) replays today's HALVES
ticket through the current `slipPolicy` and prints the whole chain: the 17:49 artifact ticket
reproduced verbatim (`"error": "the method sets book_by_default to false"`, `plannedLegs 6`),
`SLIP_KINDS_DISPLAY = ["XG_BACKED"]`, `isDisplayKind("HALVES") = false`, `shouldBookSlip ->
BOOK`, and on the six planned legs `built code {"kind":"HALVES","legs":6,"combinedOdds":7.5295}`
→ **"HALVES BOOKS - a code would be issued for all 6 legs"**. The contract-mirroring test
`packages/runtime/test/slipPolicy.test.ts` is green (**55 passed**, `.tmp/slipPolicy-green.log`).
Verifier side: `.tmp/verify_after_q1.err` ends `ALERT SLIP_LEG_DROP: 1 slip leg(s) failed:
[('CORNERS_OVER', 'sr:match:74165966')]` — one survivor, a real `TIER_GROUPS` disagreement,
not a label gap — and carries **no** `SLIPS_MISMATCH(XG_BACKED)`. (`verify_after_q1.json`:
0 matches for `SLIPS_MISMATCH(XG_BACKED)`, 1 for `SLIP_LEG_DROP`.) The "11 → 1" delta is
half-verified: the **1** is in the retained artifact, the **11** is §16.6's record of the
pre-fix delivery run and its raw artifact was not kept.

**Still open.** No live booking run has happened since the flip: `booking_2026-10-21.json`
is the 17:49 artifact, i.e. pre-fix, so the first evidence of the four kinds actually issuing
codes is the next 00:05 run's `booking_<date>.json`. Also `contract/method_params.json:457`
still carries the earlier sentence "the card carries exactly four booking codes" inside the
`_doc` string it later supersedes — the *text* contradicts the eleven booked kinds even though
the *flags* do not. Contract-owned: reported here, not edited.


### 16.7.2 Ruling Q1 (cont.) — DEFENCE survives; the pivot goes back on in directive mode

**Ruling.** DEFENCE booked nothing on 2026-10-21 because every leg it produced was an Under
and R4 forbids Unders shipping. The category is **not** deleted: the fix is to re-enable the
Under → AH pivot in directive mode, so DEFENCE fills from the AH ladder instead of dying.

**What changed.** Not the pivot itself — this is the ruling plus its measurement. DEFENCE
*may* hold AH rungs and they are gated on an Under signal; the per-fixture candidate pool
simply never contains them, because it retires the pivot in directive mode.

**Where it lives.**

| Fact | `file:line` at `f8740dcf` |
| --- | --- |
| pivot retired in directive mode: `fire_pivot = False` | `tools/oracle_engine/candidates.py:755-777` (`:765`) |
| `fire_pivot` gates the ladder build | `tools/oracle_engine/candidates.py:777` |
| DEFENCE's AH rungs gated on an Under signal | `tools/oracle_engine/directive_slips.py:425-441` |
| DEFENCE calls it | `tools/oracle_engine/directive_slips.py:528` |
| the R4 ladder builder (`EV = p_win·(odds−1) − p_loss`) | `tools/oracle_engine/pivot.py` |
| census: `pivotLegs: 0`, `method.pivots: 0` | `.tmp/top39_final_2026-10-21.json:240`, `:281`, `:366` |

**How it is verified.** `.tmp/replay-halves2.log` prints the booking builder's own omission
string: `"DEFENCE: all 10 method legs were dropped (Under leg (owner rule 2 - never ships))"` —
the death certificate, measured at HEAD. The census agrees from the other side:
`underLegs 778` and `gated.under_never_ships 778` against `pivotLegs 0`
(`.tmp/top39_final_2026-10-21.json:239-242`). `directive_slips.py:428-433` states the rule in
words — "Unders never ship; an Under SIGNAL pivots to the AH ladder" — so the slip rule is
ready and the missing piece is provably upstream of it.

**Still open.** `fire_pivot` is still `False` at `candidates.py:765`. Flipping it in directive
mode is a **selection-logic change**, so it lands under `docs/PROMOTION_CHECKLIST.md` (red
inventory measured before the flip, bar stated up front), not as a copy edit. Until then
DEFENCE books nothing and does so *honestly* — the omission string is a real "nothing
qualified", not a swallowed slip. One interaction to check when re-enabling: the §8.2
restricted-market pivot inside `directive_select.run_method` is documented at
`candidates.py:761-764` as already walking the AH ladder, so the two builders must not both
fire for the same fixture.



### 16.7.3 Ruling Q2 — Opus says one thing, in words, and may move a pick

**Ruling.** `Opus: KEEP — STAT_CONTRADICTION` was two verdicts in one sentence. A caution
reason attached to a KEEP now becomes a **DOWNGRADE** when it is cited and is **dropped**
when it is not; the card prints plain words (`Opus kept this pick`, `Opus halved the stake —
the stats point the other way`, `Opus removed this pick — …`); the top-39 table badges read
**Kept / Stake halved / Removed / Market moved** with the machine value kept on hover. The
owner also approved a fourth action, **`SWITCH`**: Opus may move the pick to another priced
market on the same fixture when the stats contradict it — it still cannot add a pick or
change a number.

**What changed.** `validate_verdict` resolves the KEEP+caution collision in one place
(`CAUTION_REASONS` cited → DOWNGRADE, uncited → dropped, `KEEP` returned with a reason);
`SWITCH` is legal only onto a sibling already in the fixture's priced alternatives and carries
its target in `analyst.to`; `apply_analyst_verdicts` copies the target beside the row; both
renderers speak plain words.

**Where it lives.**

| Fact | `file:line` at `f8740dcf` |
| --- | --- |
| `ACTIONS = ("KEEP","DOWNGRADE","VETO","SWITCH")` | `tools/oracle_engine/analyst.py:52` |
| `CAUTION_REASONS` | `tools/oracle_engine/analyst.py:60` |
| cited → DOWNGRADE, uncited → dropped | `tools/oracle_engine/analyst.py:648-657` |
| `validate_verdict(raw, packet_keys, alternatives)` | `tools/oracle_engine/analyst.py:614` |
| `_switch_alternatives` / the alternative gate | `tools/oracle_engine/analyst.py:400`, `:542` |
| `apply_analyst_verdicts` | `tools/oracle_engine/directive_select.py:1395` |
| contract: "KEEP / DOWNGRADE / VETO / SWITCH … never invents a pick" | `contract/slate.schema.json:332-333` |
| `_ANALYST_PLAIN` Kept / Stake halved / Removed / Market moved | `packages/runtime/scripts/render_top39_html.py:1715-1721` |
| `analyst_cell` — plain text, raw action in `title` | `packages/runtime/scripts/render_top39_html.py:1724-1749` |
| "moved this pick" in the directive card | `packages/runtime/scripts/render_directive.py:3052`, `:3063` |

**How it is verified.** Four tests in `tools/oracle_engine/test_analyst.py`:
`test_a_caution_on_a_keep_becomes_a_downgrade_or_goes_away` (`:587`) —
`cited["action"] == "DOWNGRADE"`, `uncited["reason"] is None`, a soft reason
(`GAME_STATE`) dropped, `MOTIVATION` kept; `test_switch_is_legal_only_onto_a_priced_
alternative_of_the_same_fixture` (`:602`) — an off-fixture target and a target-less SWITCH
both fall back to `KEEP`; `test_apply_verdicts_carries_the_switch_target_beside_the_row`
(`:618`); `test_badges_are_plain_words` (`:630`). Renderer side, four tests in
`tools/test_render_top39_html.py`: `test_switch_shows_the_target_market_in_the_table` (`:2418`;
the target assertion is at `:2430`, the hover title `Opus review: SWITCH -> …` at `:2431`, and
`:2435` pins that a SWITCH carrying **no** target falls back to the bare `Market moved` badge —
the "names its destination in words" hardening is follow-up work, not in this commit).
Non-SWITCH rows keep their single plain word, pinned in the same file (`:2410` `Removed`,
`:2411` `title="Opus review: KEEP"`).

**Still open.** `SWITCH` is implemented and pinned but **has not yet been observed on a live
board** — no post-ruling run has produced one; the first board carrying `Market moved` is the
acceptance. The model-side prompt text (`analyst.py:560-590`) now lists four actions, so the
field and the parser agree; a live `SWITCH` is still the only thing that proves the packet
offers real alternatives.

### 16.7.4 Ruling Q3 — a date holds ONE delivered document

**Ruling.** A date holds one delivered document. A second one needs **both**
`--force-redeliver` **and** `--redeliver-reason "<why>"` of at least 12 trimmed characters;
the reason and the content-hash it replaced are stored in `.tmp/delivery_ledger.json`
(`reason`, `redeliveredFrom`).

**What changed.** The old guard refused only *identical bytes*, so a re-render of the same day
shipped a second board silently — exactly the 2026-10-21 double delivery. The gate now lives
in `@oracle/notify`, is consulted before any network work, and the worker refuses
`--force-redeliver` without a usable reason so the refusal happens before a send is attempted.
A duplicate returns `true` (the date *is* delivered) so hourly retries cannot read it as a
failed send.

**Where it lives.**

| Fact | `file:line` at `f8740dcf` |
| --- | --- |
| `REDELIVERY_REASON_MIN_CHARS = 12` | `packages/notify/src/deliveryLedger.ts:118` |
| `redeliveryReasonOk` (trimmed, ≥ 12) | `packages/notify/src/deliveryLedger.ts:145-147` |
| `redeliveryGate` — first / forced+reasoned / refused | `packages/notify/src/deliveryLedger.ts:150-177` |
| `redeliveredFrom` on the ledger record | `packages/notify/src/deliveryLedger.ts:30-32` |
| the reason + replaced hash written on send | `packages/notify/src/telegramDocument.ts:237` |
| gate consulted before any send | `packages/notify/src/telegramDocument.ts:147-166` |
| worker refusal, nothing sent | `apps/worker/src/dailyAcquisition.ts:829-831` |
| `--redeliver-reason` parsed | `apps/worker/src/index.ts:90-106` |

**How it is verified.** `packages/notify/test/telegramDocumentDedupe.test.ts` pins the three
cases at the transport (`f8740dcf`: "a re-render of a delivered date is refused (fetch called
once) … `--force-redeliver` without a usable reason is refused, nothing is sent … a forced
re-delivery with a written reason sends the second board and the ledger stores the reason and
the contentHash it replaced"). **No passing count is claimed for that file here**: the full
notify suite is 120 tests and one test in that file is being repaired in parallel, so the
suite size is stated and the pass count is deliberately left to the run that owns the fix.

**Still open.** Live proof is the next double-attempt: a second `--run-report-now` on an
already-delivered date must print the refusal line and leave the ledger at one record. Also
note the guard is per `date`+`kind`, so a *text* delivery for the same date is not covered by
it (text dedupe is separate, in `telegramTextDedupe`).

### 16.7.5 Ruling Q4 — 39 is a ceiling, never a quota; prove it before widening

**Ruling.** The board is the **best row per analysed fixture** across everything analysed.
39 is a maximum and never a quota — fewer is allowed, 0 is allowed, nothing is padded. Today's
20 rows came from a re-run, not from a gate, and the proof owed is a diff of the board against
every analysed fixture; any widening is automated and reversible.

**What changed.** Nothing in the ceiling — `BOARD_MAX_PICKS`, `SLATE_CEILING` and
`S4_BOARD_CEILING` are all still `39` (see `docs/PIPELINE_MAP.md` §3b R1). What changed is the
*evidence*: the day's census is now readable well enough to show why 20 is not a gate.

**Where it lives.** `.tmp/top39_final_2026-10-21.json` (written 5:49:51 PM, the re-run that
produced the delivered board): `method.events 161`, `method.BETTING_CLOSED 85`,
`method.analysed 63` (`:258-262`); `method.noBetFixtures 130` (`:255`); `selection.pivots 0`
(`:366`), `selection.rows 31` (`:367`), `selection.strong 31` (`:368`). Delivery line for the
same run: `20 picks / 1019 viable` (§16.6).

**How it is verified.** 85 of 161 fixtures were already `BETTING_CLOSED` when the board was
built, 9 were `INSUFFICIENT_DATA` and 4 `DATA_ENTITY_MISMATCH` (`:259-261`), so **63** fixtures
were analysed at all; 31 rows survived the method's pick stage and 20 reached the board. 20 ≤
39 means the ceiling was not the binding constraint — the binding constraint was that half the
lake had kicked off. That is the "not a gate" claim, and it is arithmetic on the census rather
than an inference.

**Still open.** (a) The **31 → 20** gap is not explained by this audit and is not claimed to be:
it is exactly what the 00:05 re-run must show (board row ≡ best row per analysed fixture) before
anything is widened. (b) The proof is a diff script, not a reading: it has to compare every
analysed fixture's best row against `selectedTop39` and report the difference, with no manual
step. (c) Widening stays reversible: the ceiling is three constants, so the reversal is a
one-line change per constant, and no widening lands before (a) and (b).

### 16.7.6 Ruling Q5 — the §23 selection policy: decided, not flipped

**Ruling.** The two-objective §23 selection policy was measured in SHADOW and the owner approved
going live, with an environment kill-switch and a recorded baseline diff as the safety net.

**What changed.** Both engines are implemented and tested; `selection.mode` is still `shadow` in
the contract, and `ORACLE_SELECTION_AUTO_FLIP=off` remains the kill switch on both sides. This
section therefore claims the **decision**, not the flip: the flip is one word plus the
promotion gate.

**Where it lives.**

| Fact | `file:line` at `f8740dcf` |
| --- | --- |
| `selection.mode = "shadow"` (still) | `contract/method_params.json:352` |
| the ruling text + the failure inventory it demands | `contract/method_params.json:351` |
| kill switch constant | `tools/oracle_engine/selection_score.py:60-61`, `:184` |
| verifier mirrors the same switch | `tools/oracle_verify/selection_score.py:37-39`, `:107` |
| shadow census for the delivered slate | `.tmp/top39_final_2026-10-21.json:282-287` |
| admission policy (`evidence_engine.admission`) | `tools/oracle_engine/evidence_engine.py:1424` |

**How it is verified.** The census in the delivered artifact is `{"mode": "shadow", "same": 11,
"differ": 13, "none": 39}` (`.tmp/top39_final_2026-10-21.json:283-286`) — the baseline diff the
ruling asks for, recorded on the day's own slate. The *cost* of flipping is **half** verified,
and the difference matters:

- **engine — measured here**: with `mode = two_objective`, `22 failed, 2565 passed` in
  `.tmp/pytest_engine_full3.log`.
- **verifier — recorded, not re-measured**: `contract/method_params.json:351` states "the
  verifier reports 13 (test_method_v17/v18/v23)". The retained `pytest_v23*` logs show the family
  going red and then green on the day — `4 failed, 87 passed` (`.tmp/pytest_v23b.log`),
  `2 failed, 89 passed` (`.tmp/pytest_v23c.log`), `91 passed` (`.tmp/pytest_v23_shadow.log`) —
  which proves the pins exist and move, not that there are exactly 13. **The 13 is UNVERIFIED
  here** and is quoted only as the contract's own record.

**Still open.** The flip itself, and with it the live-run baseline diff (the shadow diff above
is board-vs-board on one slate; the promotion bar wants the CLV/RPS form). The `differ 13` is
the number any post-flip comparison has to move or justify — it is named here so it cannot be
quietly dropped.


### 16.7.7 Ruling Q6 — the day starts at 00:05 WAT, and there are two morning heartbeats

**Ruling.** Midnight resumption moves to **00:05 WAT** (was 00:00); the unified-batch fallback
moves to **00:10**; the daily-coverage watchdog fires at **01:35**; and a second heartbeat at
**09:00 WAT** is added beside the existing **09:30**.

**What changed.** One cron string and one constant describe the new clock: the daily chain is
`5 0 * * *`, the batch fallback `10 0 * * *`, the early heartbeat `0 9 * * *` with the 09:30
slot kept as the final word (same verdict function, so it is idempotent), and the watchdog keeps
its `*/20` poll but its slot floor moved with the chain. The five-minute floor is deliberate —
the overnight feed is still settling at 00:00 and the lake writer used to race the acquisition
across the date rollover.

**Where it lives.**

| Fact | `file:line` at `f8740dcf` |
| --- | --- |
| `ACQUIRE_SLOT_MINUTES = 5` (00:05) | `apps/worker/src/index.ts:326` |
| `WATCHDOG_GRACE_MINUTES = 90` | `apps/worker/src/index.ts:338` |
| daily chain `5 0 * * *` → `daily-run@00:05-WAT` | `apps/worker/src/index.ts:1078` |
| batch fallback `10 0 * * *` → `unified-batch@00:10-WAT` | `apps/worker/src/index.ts:1092-1101` |
| heartbeat `30 9 * * *` (kept) | `apps/worker/src/index.ts:1108` |
| heartbeat `0 9 * * *` (new) | `apps/worker/src/index.ts:1118` |
| catalog diff `35 0 * * *` (unmoved) | `apps/worker/src/index.ts:1158` |
| watchdog `*/20`, fires past `5 + 90` minutes | `apps/worker/src/index.ts:1183-1188` |

**How it is verified.** `apps/worker/test/dailyHeartbeat.test.ts` pins the schedule text:
"starts the chain at 00:05 WAT, not at midnight" (`:84-85`), the batch slot `"10 0 * * *"` +
`unified-batch@00:10-WAT` (`:90-91`), and "fires the heartbeat twice — 09:00 and 09:30 WAT"
(`:96-98`). The watchdog arithmetic is the constants plus one comparison:
`watMinutesSinceMidnight() < ACQUIRE_SLOT_MINUTES + WATCHDOG_GRACE_MINUTES` → `5 + 90 = 95`
minutes past midnight = **01:35 WAT**.

**Precision worth keeping.** The watchdog *threshold* is 01:35, but the schedule is `*/20`, so
the first tick that can observe it is **01:40** — 01:35 is the earliest a missing acquisition is
*decidable*, not the earliest it is *logged*. Both numbers are true and they are not the same
number; the doc should never quote one as the other.

**Still open.** The clock is code, not behaviour: the long-running daemons were started before
these commits and still hold the old `dist`, so no 00:05 / 09:00 / 09:30 tick has run on the new
schedule yet. `Restart-Service OracleWorker/OracleBot` needs an elevated shell (§16.5) — until
then the 00:05 chain and the 09:00 heartbeat are **configured and pinned, not observed**.

### 16.7.8 Ruling Q7 — out-of-scope bugs are recorded, not silently fixed

**Ruling.** Bugs found outside this delivery's scope are written down with their evidence, so
they stop being rediscovered every session, and are not "fixed" by a doc edit that hides them.

| Bug | Evidence at `f8740dcf` | Status |
| --- | --- | --- |
| Bot poll loop retried every 3 s and logged a line per failure, so one DNS outage wrote 3,068 `ENOTFOUND` lines and the stderr log grew to 9.5 MB, never rotated | `apps/bot/src/pollHealth.ts:1-21` (the 3,068 / 750 / 95 / 53 / 21 / 3 breakdown is written into the module header); measured: `.tmp/servy_bot_stderr.log` is **9,967,518 B** and still holds **61,802** `ENOTFOUND` occurrences | **fixed** (`b84107a7`): bounded backoff 3 s → 60 s with ±25 % jitter (`:25-37`) + hourly one-line aggregation; 49 bot tests green (`.tmp/vitest_bot_final.log`) |
| Build-freshness reports `dist STALE` on a turbo cache replay | §16.6 bullet on `[build-freshness] WARN @oracle/runtime dist STALE (src > dist by 785 s)` | **open** — mtime artefact, not a stale build; the false STALE is recorded, not "fixed" |
| `slateFileGuard` fails only under CPU contention | `packages/runtime/test/slateFileGuard.test.ts`, §16.4 | **open** — passes in isolation (20/20) and in the quiet run; spawns python pipelines and dies of starvation |
| `runpy` RuntimeWarning when the engine is imported | `tools/oracle_engine/__main__.py:2` (the header states the `__main__` shim exists to avoid it) | **explained, not silenced** |
| Mojibake in Python source comments | measured by decoding every `tools/**/*.py` as UTF-8: **3** files carry double-encoded sequences — `tools/oracle_engine/selection_score.py`, `tools/oracle_engine/test_data_ledger.py`, `tools/oracle_verify/selection_score.py` | **open** — cosmetic only; rewriting the mojibake would move `SOURCE_MANIFEST.md` hashes for no behavioural gain, so it is a deliberate non-fix |

Note on the 3,068: the number is reproducible only as the module's own recorded measurement of
one outage. The retained log now holds 61,802 `ENOTFOUND` occurrences because it kept growing
until the fix landed, so neither number contradicts the other — but the doc must say *which*
measurement it is quoting.


## 17. Verification inventory at `f8740dcf` — what is measured, and what is only claimed

Every count below is a summary line read out of a retained log at `f8740dcf`, not a count
reconstructed from test files. The logs are `.tmp/`-local and git-ignored: they are evidence of
a run, and a fresh run is required to re-verify them.

| Suite | Result at HEAD | Log |
| --- | --- | --- |
| engine `pytest tools/oracle_engine` (with the `two_objective` flip) | **22 failed, 2565 passed, 1 xfailed** in 1316.76 s | `.tmp/pytest_engine_full3.log` |
| engine subset at `mode: shadow` | **9 failed, 558 passed** in 787.84 s | `.tmp/pytest_engine_subset.log` |
| the same subset in a clean worktree at `14c6b997` | **6 failed, 46 passed, 1 skipped** — the 6 are the pre-existing failures | `.tmp/pytest_base_set.log` |
| verifier `pytest tools/oracle_verify` | **1694 passed** in 159.01 s | `.tmp/pytest_verify6.log` |
| runtime `packages/runtime` | green, incl. `slipPolicy.test.ts` **55 passed** | `.tmp/vitest_runtime_full.log`, `.tmp/slipPolicy-green.log` |
| worker `apps/worker` | **274 passed / 27 files** | `.tmp/vitest_worker_final.log` |
| bot `apps/bot` | **49 passed / 2 files** (incl. `pollHealth.test.ts` 34) | `.tmp/vitest_bot_final.log` |
| notify `packages/notify` | **suite size 120 tests**; **no passing count is claimed** — one test in `test/telegramDocumentDedupe.test.ts` is being repaired in parallel | — |
| `pnpm turbo run build` | **11 successful, 11 total** (4 cached), 35.9 s | `.tmp/turbo_build2.log` |

**One methodological note, because it bit this pass.** The working tree was **dirty** while
this re-audit ran: a parallel session was committing the follow-up hardening described in
§16.7.3 (`SWITCH` target-in-words, escaped target, extra tests) and additional slip-leg soft
cases in `checks.py`. Line numbers read from the working tree therefore drifted mid-audit — the
same file reported the `SWITCH` test at `:2430` and then at `:2438` within one session. Every
citation in §16.7 was consequently re-pinned with `git show HEAD:<path>` and refers to
`f8740dcf` **only**; the uncommitted work is excluded on purpose, so a reader who checks out HEAD
sees the lines this audit names.

**Two honesty notes on that table.**

- The `558 passed / 9 failed` subset is not the whole engine suite; it is the selection of files
  the flip touches. Its companion log (`.tmp/pytest_base_set.log`) shows *why* 6 of the 9 are
  not this work's: they fail identically on a clean `14c6b997` worktree.
- `notify` is the one suite whose size is quoted instead of a pass count. A retained full run at
  22:21:58 (`.tmp/vitest_notify_full2.log`) records **127 passed / 8 files**, i.e. it predates
  the last five cases `f8740dcf` added to the dedupe file, and the file's six cases were green
  in the run that followed. Quoting either as "the notify suite passes" would overstate what a
  single run proves, so the doc quotes the size and the open repair instead.

**Not re-measured in this pass** (so not claimed): `pnpm exec biome ci .` (last green in §16.3),
`pnpm turbo run test --force` (§16.4), and the root `python -m pytest tools/ -q` sweep. Each
needs its own quiet-box run; the §16 numbers stand as the last recorded run and are not
re-dated here.

**What §16.7 could not verify, and says so:**

- The pre-fix `SLIP_LEG_DROP 11` count: the "→ 1" side is in `.tmp/verify_after_q1.json`; the
  "11" is §16.6's record and its raw artifact was not retained.
- Any live effect of the 00:05 / 09:00 / 09:30 clock: the services still run the old `dist`
  (§16.5), so the new schedule is pinned by test and unobserved in production.
- A live booking run after the Q1 flip, a live `SWITCH`, and a live refusal of a second
  delivery for one date: all three are implemented and pinned, none has been observed yet. The
  next 00:05 run is the acceptance for all three, and this audit stops one step short of
  claiming them.

## 17.1 Addendum at `676d32f2` — five commits landed after this audit

The audit above is pinned at `f8740dcf` and stays pinned; this addendum is the only part of
the document measured at a later HEAD. Five commits landed on top of it, all of them follow-ups
this audit itself asked for:

| Commit | Unit |
| --- | --- |
| `bb04b501` | `fix(verify)` — `slips7.is_eligible` honours the engine's three §7.1 pre-odds refusals |
| `930368da` | `feat(verify)` — `CLOCK_MISMATCH` alert above 30 minutes, advisory only |
| `b6013cc3` | `fix(render)` — a `SWITCH` names its target from `analyst.to` or `analystVerdict.to`, else says "target unavailable" |
| `67a0e67e` | `fix(engine)` — a same-date rewrite archives the outgoing artifact and stamps `supersedes` |
| `6951b90c`, `676d32f2` | docs — this handoff, `PIPELINE_MAP` §3b, and the measured cost of P1 |

**Suites re-measured after those commits.** Each number is a summary line from a retained log,
same rule as §17:

| Suite | Result | Log |
| --- | --- | --- |
| verifier `pytest tools/oracle_verify` | **1697 passed, 0 failed** in 395.01 s (was 1694) | `.tmp/pytest_verify9.log` |
| `tools/test_render_top39_html.py` | **91 passed** in 168.97 s (4 new `SWITCH` cases: `:2430`, `:2445`, `:2453`, `:2466`) | `.tmp/pytest_top39.log` |
| `tools/oracle_verify/test_checks.py` | **26 passed** (2 new clock cases) | `.tmp/pytest_testchecks.log` |
| `notify packages/notify` | **127 passed / 8 files** — this is now the *current* suite, not a superseded size; §17's caveat is discharged by `f8740dcf`'s own repair | `.tmp/vitest_notify_full2.log` |
| `tools/oracle_engine/test_run.py` | **28 passed, 2 failed** — `test_golden_invariants`, `test_audit_price_trace`; both already fail at base `14c6b997` and neither touches the write path | `.tmp/pytest_run_archive.log` |

**`test_golden_invariants` is worth naming precisely, because "pre-existing" hides a defect.**
The guard at `test_run.py:159` is

```python
assert "under" not in r["market"].lower() or _BH_UNDER_NO_LABEL.search(r["market"])
```

and `_BH_UNDER_NO_LABEL` (`gates_policy.py`) is exactly one shape:
`^\s*both halves under\s*1\.5\s*-?\s*no\s*$`. So the invariant is a substring test with a
single-row exemption, and the HALVES market vocabulary added a second legitimate shape it does
not know about. The failing row is `1st half - over/under over 1.5` — an **Over** market that
trips the substring because "over/under" appears in the name — with
`_BH_UNDER_NO_LABEL.search(...)` returning `None`, so the escape does not fire. The invariant it
means to assert is about the parsed side (`is_under_goals` / `types[...]["underLeg"]`), not about
the spelling. Recorded, not changed: whether the guard or the label is wrong is an owner call,
and Q7 says out-of-scope bugs are recorded rather than silently fixed. It fails identically at
base `14c6b997`, so nothing in the five commits above masks it. `test_audit_price_trace`'s
failure is unrelated and follows in the same log as `KeyError: ('sr:match:72477460', None)`.

**Verifier report at the slate's own clock** (`.tmp/verify_ownclock_post.json`,
`--now 2026-10-21T16:43:56.763Z`): `mode=NORMAL PASS=24 DROP=6 SAFETY_ONLY=1`, disagreement
share `0.250` of `32` against a threshold of `0.250`. This is the post-fix baseline, and it sits
exactly on the mode boundary — `checks.py:1193` tests `share > threshold`, so one further
disagreement restores `ENGINE_MISMATCH` and re-labels all six. The six DROPs, and why two of
them are market-level rather than numeric, are enumerated in `handoff.md` under P1.



---

## 18. 2026-10-22 00:05 WAT — the first live run on the new `dist`, and the three defects it exposed

This section exists because the close-out could not end at "the code is committed": the
services were restarted on the new `dist` (`OracleWorker` pid 5576 -> node pid 4356,
`2026-10-21T23:29:23Z`) and the 00:05 WAT slot ran for the first time on this build. It did
**not** deliver a board. The evidence below is entirely from that run, not from a replay.

### 18.1 What the 00:05 run actually did

`.tmp/worker_heartbeat.json` and `.tmp/servy_worker_stdout.log`, verbatim:

```
[daily-run] start 2026-10-21T23:05:00.031Z (WAT 2026-10-22)
[stats-gapfill] start 2026-10-21T23:29:55.850Z          # (a re-trigger; see 18.4)
[live-xg] done in 135.1s (ok)
[sportybet-http] 3 events for 2026-10-21 (pages=3, apiTotalNum=3, dupes=6)
[acquire_daily] lake write - fixtures:3 odds:71 stats:80
[daily_store] refusing fixtures write for dt=2026-10-21:
  new=3 rows would replace existing=183 rows (< 50% threshold) - keeping old partition
fixtureReportAttempt  2026-10-21T23:10:04Z  date=2026-10-22  path=top39-pipeline
fixtureReportPlaceholder 2026-10-21T23:10:22Z  date=2026-10-22  reason=no-fixtures
```

No `dt=2026-10-22` partition was ever created; the newest was `dt=2026-10-21` (09:56 WAT).
No board, no booking artifact, no delivery.

### 18.2 Defect 1 (fatal) — the acquisition keyed "today" off UTC, the pipeline off WAT

At 00:05 WAT the UTC date is still the previous day (WAT = UTC+1, no DST). Two independent
places keyed the scrape off UTC while every consumer keyed off WAT:

| file | expression | effect at 23:05Z |
|---|---|---|
| `tools/acquire_daily.py:662` | `date_str = args.date or ds.utc_today()` | **this is the one that ran** — it passes an explicit `date_str` into `run_acquisition`, so the scraper's own default never applied |
| `tools/scrape_fixtures.py:7269` | `date_str = args.date or _utc_today()` | the default for every other invocation |

The shrink guard then did exactly its job and refused to replace 10-21's 183 rows with the 3
rows left on a dying card. That refusal is the only reason the incident cost no data.

**Fixed** by introducing one business-day rule and using it at both sites:
`tools/daily_store.py::wat_today()` (canonical) and `tools/scrape_fixtures.py::_wat_today()`
(injectable clock for tests), with `tools/test_scrape_fixtures_wat_date.py` (6 tests) pinning
the 23:00-23:59Z boundary, the no-DST property, and the agreement of the two helpers. The
`--date` help string said "default: UTC today"; it now says "WAT today, not UTC today".

Verified live afterwards: `[sportybet-http] 16 events for 2026-10-22`.

### 18.3 Defect 2 (loud) — the 00:10 fallback reported on a lake the chain had not written yet

The chain is `gap-fill -> live-xG -> acquire -> catalog -> report`. Measured on this run:
gap-fill 208s + live-xG 135s = 343s, which is **more than the 300s** between the 00:05 chain
and the 00:10 fallback. So the fallback's `sendDailyFixtureReport()` ran at `23:10:04Z` — four
seconds after live-xG finished and **before the acquisition had started** — and stamped
`no-fixtures` for `2026-10-22` at `23:10:22Z`.

"No fixtures" and "nobody has acquired today yet" are different states and must not share a
placeholder: the first is legitimate (re-running is pointless), the second is an outage (the
watchdog should re-fire). Two changes:

1. `index.ts` — `dailyChainInFlight` flag, set for the duration of `runDailyChain` and read by
the 00:10 cron, which now logs `skip - 00:05 daily chain still running (it acquires, then
reports)` instead of racing it. "Chain first, fallback second" is now structural rather than
a five-minute assumption.
2. `dailyAcquisition.ts` — the `!result` branch refuses to stamp the placeholder unless
`isLakeFreshForToday()`: no partition means the acquisition has not landed, and the report
says so and returns. The artifact is the arbiter.

Pinned by two new cases in `apps/worker/test/dailyAcquisition.test.ts` (partition absent ->
no placeholder, no Telegram, the "not landed yet" warning; partition present and empty -> the
placeholder still stamps exactly once). Worker suite **33/33** (was 31). The new guard fired
for real at `23:36:22Z` when a one-shot chain was run against the still-empty lake:
`[fixture-report] WARN no fixtures partition for 2026-10-22 - the acquisition has not landed
yet; not stamping the no-fixtures placeholder`.

### 18.4 Defect 3 (silent) — `lastAcquire` was stamped 30 minutes late, and news enrichment blocks the night

`lastAcquire` was written *after* `runNewsEnrichment()` (25-min cap) and `runCloudNewsSync()`
(5-min cap), so during the whole enrichment window the heartbeat still described yesterday's
acquisition while today's partition was already on disk. Every reader of that stamp
(`isLakeFreshForToday`, the coverage watchdog, the daily heartbeat verdict, and the new
not-yet-acquired guard above) was reading a stale claim. **Fixed**: the stamp now happens the
moment `acquireDaily()` returns a non-zero count. `onAcquired` deliberately stays where it
was — analysis must still see an enriched news cache.

Observed twice tonight (and once on 2026-10-21): `tools/enrich_news.py` runs for >14 minutes
with no output and no exit, and because `acquireDailyJob` awaits it, the batch and the report
wait with it. With 3 fixtures that is not volume. This is **recorded, not fixed** — bounding
it means deciding whether analysis may start on a partial news cache, which changes board
inputs and is an owner call. Evidence: the process tree at 00:42 WAT
(`python.exe tools/enrich_news.py`, parent = the worker, created 00:31:04, still alive).

### 18.5 What this section does not claim

No board was delivered by the 00:05 slot on 2026-10-22. The fixes above are verified by
tests and by live log lines, not by a delivered card; the acceptance for Q1 booking, a live
`SWITCH`, and live second-delivery refusal is still the next real `00:05` run.

### 18.6 Outcome — the corrected run delivered a live board

After 18.2 was fixed in `acquire_daily.py` (not just the scraper default), a direct
`python tools/acquire_daily.py --date 2026-10-22` produced:

```
[sportybet-http] 16 events for 2026-10-22 (pages=2, apiTotalNum=8, dupes=8)
[enrich] done - 16 fixtures; 16 with odds/stats (100.0% enrich coverage)
[daily_store] fixtures/odds/stats dt=2026-10-22 written 00:44:28Z
acquired:16   EXIT=0
```

and the chain then delivered **`oracle-top39-bets-2026-10-22.html`, 101,428 bytes, at
`2026-10-21T23:48:39Z` (00:48:39 WAT)** — the delivery ledger's newest record, date
`2026-10-22`. This is the first board on the new `dist`, and the first time the 00:05 path has
produced a card on the day it names.

Booking issued **five** codes: `GOALS_ONLY KSUWX8` (3 booked), `MORNING_KO RVG4MF` (2),
`EVENING_KO JDJ5TV` (1), `TOP39 UNB9DG` (4), `CORNERS_OVER H1N7D0` (1). `RESULTS` booked 0
(both legs verifier-dropped, logged as `code=none booked=0`). HALVES / DEFENCE / SPECIALS
appear on the card but issued no ticket on a 16-fixture, 3-pick slate — so **Q1's HALVES
acceptance is still unproven**: the 10-21 artifact that showed `plannedLegs 6` remains the
only HALVES evidence.

**Open defect this exposed (recorded, not fixed): the caption's booking artifact carries only
two of the five codes.** `withBookingCodes` (`apps/worker/src/captionCodes.ts:406-419`) reads
`.tmp/booking_{date}.json`; that file was written at `00:48:28Z` with `codes =
[TOP39, CORNERS_OVER]` and `tickets = [TOP39, CORNERS_OVER]`, and it was never rewritten when
the other three kinds booked seconds later. The delivered HTML carries the same two. So
`KSUWX8`, `RVG4MF`, `JDJ5TV` exist in the log and in SportyBet, but not in the caption the
owner reads. Two writers describe the same booking and only one of them reaches the artifact;
that is the next code item, and it is a visibility defect rather than a pricing one.

### 18.7 The `test_golden_invariants` guard is repaired, and only the named failure remains

`tools/oracle_engine/test_run.py:159` asserted Under-ness by substring over the display
label. It now relies on the parsed side only (the assertion immediately above it:
`is_under_goals(marketType)` and `types[marketType]["underLeg"]`), with the reasoning and the
one-shape escape hatch recorded inline. `python -m pytest tools/oracle_engine/test_run.py -q`
→ **1 failed, 29 passed** (`.tmp/pytest_run_invariant.log`); the single failure is
`test_audit_price_trace_uses_the_sidecar_price_not_the_pick`, the
`KeyError: ('sr:match:72477460', None)` that also fails at base `14c6b997`.
`test_golden_invariants` passes.



### 18.8 Two live confirmations, and one more stall

**The write-once gate refused a second delivery on a live artifact.** Running
`--run-report-now` at 00:48:46 WAT, ten seconds after the real delivery, produced:

```
[fixture-report] start 2026-10-21T23:48:49.180Z (creds=true)
[fixture-report] skip - already delivered for 2026-10-22 (2026-10-22)
```

That is Q3's acceptance criterion observed on the day it mattered, not in a test.

**`lastAcquire` correctly stayed at 10-21.** After the reorder in 18.4 it stamps the
moment `acquireDaily()` returns a non-zero count — and the service's own pre-fix scrape
at 00:29 returned **0**, because the shrink guard refused its 3-row write over 10-21's
183. So no stamp was written, which is the stamp telling the truth: nothing landed for
that attempt. The 16-fixture card that shipped came from the corrected direct run. Worth
stating explicitly so a later reader does not conclude the reorder failed.

**`sync_cloud_news.py` stalls too**: `timed out after 300000ms` in the same chain, after
`enrich_news.py` had already burned 14+ minutes. The nightly enrichment budget is now
25 min (news) + 5 min (cloud sync) of *blocking* work between the scrape and the batch,
which is why the 00:05 chain cannot reach its own report step before ~00:35 even on a
healthy night. This is the same finding as 18.4, one process further along, and it is
still recorded rather than fixed: both steps are described as "best-effort, never
blocks" in their own comments while `acquireDailyJob` awaits them unconditionally.
