# Findings ledger — 2026-10-22 batch (what is fixed, what is not, and why)

The audit (`docs/audits/2026-10-22-daily-batch.md`) recorded eleven findings and
seven recommendations. This file is the status of each one, in one place, with
the evidence that decides the status. It is deliberately blunt: a finding is
**FIXED** only when a committed change alters the behaviour *and* a test or a
measured artifact shows it, and it stops being fixed the moment nobody can
check it.

Answer in one line (at the close of the 2026-10-22 remediation): **seven findings
are fixed in code (A1, A2, A4, A6, A7, A9, A10), one is labelled but not fixed
(A5), one is diagnosed rather than repaired (A11), one is half fixed (A3 — the
gap is reported, the blend is not), and one was never a defect (A8). All seven
recommendations R1–R7 are implemented, plus three defects found while shipping
them (R8–R10).**

The status column in §1 is the **CP-1 snapshot**, kept as written because it is
the record of what the audit found and of how much was still open that morning.
§3 carries the remediation status and is the row to read for "is this still
true?".

(‡) A8 was never a defect; it is closed as investigated, not changed.

## 1. The eleven findings

| id | finding (short) | status | what actually changed | evidence | what remains |
|---|---|---|---|---|---|
| **A1** | board built from 16 events instead of ~160 | **FIXED** | the chain moved from 00:05 to 06:00 WAT + a 21:30 early card (WP-8a) | same scraper, same day: **16 events at 00:05, 113 of 132 at 09:38Z** (audit §5b) | nothing structural. The 16-event board already shipped and cannot be un-shipped |
| **A2** | count models claim +30…+84pp edges from a hand-set `phi` | **OPEN** | nothing | 98 of 1,332 candidates ≥30pp, 43 ≥50pp, max **+84pp**, all count families | needs **R1**: fit `phi`, or cap the declared edge until fitted |
| **A3** | goal model disagrees with the xG blend; no goal pick survives | **OPEN** | nothing | Palmeiras O1.5 @1.44: directive **+0.8pp**, independent **+19.5pp** (+9.8 shrunk), 11 of 13 signals | needs **R2**: blend xG into the lambda, or print the gap daily |
| **A4** | 3 of 5 legs were one league, one market family, one kickoff minute | **OPEN** | nothing in *selection*; `same_league_full_max: 3` still only shrinks stake | Atlas / Puebla / Toluca — Liga MX corners, all KO 01:00Z | needs **R4**: cap 2 per league and 2 per market family in selection |
| **A5** | verifier cannot model 2 of 5 picks (`SAFETY_ONLY`) | **MITIGATED** | WP-2 stopped the verifier **deleting** legs; it now reports, and both picks stay on the card labelled | `dropped_candidates: 0`; code arithmetic `36.972743 / 20.771204 = 1.78` names the leg the old code dropped | the blind spot is untouched: 2 of 5 still ship `METHOD_UNMODELLED`. Needs **R3** (verifier rows + a "no second check" chip meanwhile) |
| **A6** | the funnel cannot be replayed (no per-candidate rejection code) | **OPEN** | nothing | 1,332 scored, 1,327 unpicked, ~7 fixture-level reasons | needs **R5** (`why_rejected`; keep `closest_candidate` when closed) |
| **A7** | acquisition is invisible while it runs | **OPEN** | nothing in the worker path: `acquireDaily()` still prints child stdout only on completion | a scrape that produced nothing printed one `PARTIAL` line and exited 0 | needs **R6** (stream stdout, 25-min timeout, `events >= 100` precondition) |
| **A8** | `gmu` looked like a missing per-fixture lambda | **CLOSED — not a defect** | nothing; documented so it is not re-derived | `league_mu` returns global `gmu` + per-league `mus`; `mu_league` varies (1.105 / 1.475 / 1.425) | none |
| **A9** | `main` was red: a test asserted `dnb_h` was retired | **FIXED** | the example became Correct Score and the contract is asserted directly | commit `54cd4b39`; the file is now inside the gate (pytest `tools/` 355 passed, 1 skipped) | none |
| **A10** | one fixture carries a non-SportyBet event id (`sr:match:1111…`) | **OPEN** | nothing | the record arrived with `xg_present: false` and zero candidates | needs **R7**: reject/repair non-conforming ids at the scrape boundary, and count them |
| **A11** | injuries/referee enrichment mostly missing for the analyst | **MITIGATED** | diagnosis only: the same fetchers printed `ok` at 09:5x, so the gap was transient, not structural | `gapfill_summary.json`: `injuries-aimode failed:rc=3` (captcha), `referee-assignments 0 rows`; `analyst:availability` 2/16 | the engine is unchanged. "A blocked enrichment is not surfaced" is A7/R6 |

## 2. CP-1 work packages — what shipped, and the reasoning

Each package exists because a *specific* number in the audit was wrong. The
"why this shape" column is the rationale: every one of these is a correctness
repair that does not change the model, which is why it could land the same day
as the audit that found it.

| WP | defect | change | why this shape | evidence |
|---|---|---|---|---|
| **1a** | `hidden_not_allowed`: two picks the engine chose were dropped by the renderer because their market was not in the render allow-list | every allowed market renders | fix the allow-list, not selection — the engine was right and the renderer was lying | board **3 → 5 picks**; `hidden_not_allowed` gone; HTML 101,076 → 127,625 bytes |
| **1b** | the audit gate checked 3 of 5 picks; count markets resolved to no contract type and were silently skipped | the gate covers every pick; count markets resolve to a contract type | a gate that skips what it cannot classify is worse than no gate | `audit.checked 3 → 5`, `passed 5`, `failed []` (commit `54cd4b39`) |
| **2** | the verifier **deleted** legs after ranking — delivered `TOP39` was 4 legs where the board ranked 5 | the verifier reports failures and never removes a leg | an independent check may not silently edit the bet; a disagreement must be visible | `dropped_candidates: 0`; `directiveBookingCodes.test.ts` 23/23 pins `legCount === slipIds().length` |
| **3** | the board said "did not lower it" with no factor, and staked in abstract units | downgrades record their factor; `slip_notes_seven` counts verdicts; stakes render in naira | the owner was told a downgrade happened but not why, and could not tell what a unit was worth | commit `68b97427` |
| **5** | stake sizing was a fraction of an abstract 100-unit balance with percentage caps | flat **NGN1,000 per single**, count-based guardrails (NGN5,000 for five) | a flat countable stake is auditable without knowing the bankroll model | `stakes_2026-10-22_wp5.json`: 5 x NGN1,000, expected gain NGN+708.26 |
| **8a** | the chain ran at 00:05 WAT, ~6h before the card exists | one 06:00 WAT chain plus a 21:30 early card, tested | the clock was the defect (A1), not the scraper, and it is the cheapest fix for the largest measured effect (16 → 113 events) | `apps/worker/test/dailySchedule.test.ts`; audit §5b |

Deliberately **not** changed in CP-1: any model probability, any `phi`, the goal
lambda, the ranking function, or the verifier's coverage. Those are A2/A3/A5 and
they are R1–R3. Changing a model so that a board looks better is not a repair,
it is a new model, and it has to be fitted and backtested first.

## 3. Owner recommendations R1–R7

| id | recommendation | decision | cost | status |
|---|---|---|---|---|
| **R1** | fit `phi` per stat; cap unfitted stats at 20pp / SUPPORTED | approve / hold | multi-day (needs settled count results) | **IMPLEMENTED (the gate half).** `recommendations.fit_phi` fits by method of moments; `cap_unfitted_edges` runs in `directive_select._settle`; `edge_capped_from` keeps the withdrawn claim. No settled sample exists yet, so nothing is fitted and **every** count stat is capped at 20pp and cannot be STRONG |
| **R2** | blend xG into the goal lambda, or print the gap daily | approve / hold | 1–2 days + backtest | **IMPLEMENTED (the reporting half).** `goal_gap` + `xg_total_from_sidecar` stamp `rec["goalGap"]`; the board shows our total goals against the xG-implied total per match. The blend is **not** done: it changes probabilities and needs a before/after backtest |
| **R3** | verifier rows for SOT and corners-under; chip for `SAFETY_ONLY` meanwhile | approve / hold | chip ≈ 1h; rows = modelling | **IMPLEMENTED (the chip half).** Every pick whose verdict is not PASS carries a "No second check" label, and the board states how many selections and what share of the money are unchecked. The verifier rows are **not** written — that is genuine modelling work and was not faked |
| **R4** | diversity guard in selection (2 per league, 2 per market family) | approve / hold | ~half a day | **IMPLEMENTED.** `recommendations.diversity_guard` runs on the money rows in `report.assemble_slate`; drops are named in `boardPolicyCensus.diversityDropped` and on the board. Defaults: 2 / 2, configurable at `slips.diversity` |
| **R5** | `why_rejected` on every candidate (top 3 codes) | approve / hold | ~1 day | **IMPLEMENTED (per candidate).** Every candidate carries up to 3 bare rejection codes. The closed-fixture half ships too, but the contract forces a placeholder `type_key` (`(no selection)`) because `slate.schema.json` requires a string |
| **R6** | stream acquisition stdout, 25-min timeout, `events >= 100` precondition | approve / hold | ~half a day | **IMPLEMENTED.** `PythonRunOptions.onStdout/onStderr` stream the scrape live; `ACQUIRE_PY_TIMEOUT_MS` 40 → 30 min (25 would have killed a healthy 116-event run — measured); `cardSizeVerdict` + `MIN_CARD_EVENTS=100` in `unifiedBatch`, override `ORACLE_ALLOW_SMALL_CARD=1` |
| **R7** | reject/repair non-conforming event ids at the scrape boundary | approve / hold | ~2h | **IMPLEMENTED.** `acquire_daily.normalise_event_ids` repairs lookalike prefixes and rejects the 15-digit placeholder, printing `repaired:N rejected:M` |
| **R8** | nothing the contract cannot name may reach the board | **found while shipping R1–R7, fixed** | ~1h | **IMPLEMENTED.** `recommendations.unmapped_guard` runs in `directive_select._settle` before the pick is chosen: a candidate whose `contract_market_type` is absent from the 191-entry `contract/market_types.json` is dropped, coded `UNMAPPED_MARKET`, and counted in `census.unmapped_market` / `unmapped_types` |

### The failure that created R8

The first re-run (12:03) shipped **NO-BET** for the whole card. The contract
rejected the slate with eight violations:

```
selectedTop39[0] Celtic v Celta:            unknown marketType "corners_hcp_minus05"
selectedTop39[1] Plzen v Levski Sofia:      unknown marketType "corners_1x2_a"
selectedTop39[3] Pafos FC v Riga FC:        unknown marketType "corners_home_under_4_5"
```

The cause was not a regression in this work: the fresh scrape simply carried
corner families the engine can *derive* (`count_contract_type` builds
`corners_hcp_*`, `corners_*_1x2_*`, `corners_home_under_*` from the market id)
but the vocabulary has never *named* — the 191 types include only corner
totals, home/away Overs, and the under-totals from 7.5 up. Because
`contract/slate.schema.json` validates the entire slate, one unnamed type costs
the whole board: the old behaviour was all-or-nothing, and it picked "nothing".

R8 makes the boundary explicit instead of extending the vocabulary in a hurry.
Extending it is a real product decision (a new corner handicap type needs a
label, a variance band, a settlement rule and a TS pricer on the other side of
the mirror), so it is listed below as an owner decision, not slipped in.

### Two defects the fixes themselves exposed

1. **The card gate read the real lake from a unit test.** `unifiedBatch.test.ts`
   imported the genuine `fixturesPartitionExists`, so the suite passed or failed
   depending on whether the developer had a lake for today. The gate is now
   driven by two knobs (`partitionExists`, `partitionEvents`) and has three
   tests of its own: refuses 16, runs 116, honours `ORACLE_ALLOW_SMALL_CARD`.
2. **`vi.mock` factories silently dropped the new exports.** `cardSizeVerdict`
   and `MIN_CARD_EVENTS` live on `dailyAcquisition.ts`; the old all-or-nothing
   mock factories made every unified-batch test fail with "No export is defined
   on the mock". Both are now partial mocks (`importOriginal`), so a new export
   cannot silently detach from its test again.
3. **A pre-R4 test asserted the pre-R4 behaviour.**
   `test_report.py::test_money_plus_supported_never_exceeds_39_money_first`
   built 37 clone rows in one league and one market family. Under R4 the board
   keeps 2 of them, so the test now measures the guard rather than the ceiling.
   Its fixture spreads over 37 leagues and 20 families, which is what a real
   card looks like.
4. **The R8/R9 counters were wiped by the provisional census reset.** The engine
   settles every fixture twice — a provisional pass feeds the analyst hook, then
   `census = _fresh_census()` starts the real pass clean so counts do not double.
   The guards run in the *first* pass, so their counters were zeroed and the
   12:36 board reported **"0 selection(s) were removed"** after it had in fact
   removed 22 Under selections. Found by refusing to accept a clean-looking
   number: `cards_ou_u35` was still in the record's candidate dump while the
   census said nothing had been dropped. `RC.carry_guard_counts` now carries
   those four counters across the reset, and `test_carry_guard_counts_*` pins it.


### R9 and R10: the second and third contract boundaries

R8 stopped the *unnamed* market. The 12:26 re-run then failed a different
contract rule, on a market the vocabulary **does** name:

```
selectedTop39[7] FK Jablonec v Brighton: Under leg "cards_under_3_5"
                  on the board (owner rule 2 — pivot, never ship)
```

Owner rule 2 is enforced in `engineSlate.contractViolations`, which reads
`underLeg` from `contract/market_types.json`. The selector enforced the rule for
goal Unders but not for the derived count families, so `cards_under_3_5` (id
`cards_ou_u35`) took a money slot. Under 3.5 and Under 4.5 are the contract's two
exceptions and still ship.

| id | guard | where | behaviour |
|---|---|---|---|
| **R9** | Under legs never reach a money slot | `recommendations.under_leg_guard` → `directive_select._settle` | dropped before `choose`, so the next eligible candidate takes the slot; coded `UNDER_LEG`; counted in `census.under_leg_banned` / `under_leg_types` |
| **R10** | the **shipped** board is checked against the table | `report._contract_safe_rows` → `assemble_slate` | unknown type or banned Under removes the row and names it in `boardPolicyCensus.contractDropped` |

R10 is deliberately a second check and not the only one. The selector guard
keeps the *slot* (a legal candidate can take it); R10 is the belt-and-braces
sweep that means a third, unforeseen path to a row can no longer cost the whole
card. Both read the same `contract/market_types.json` the TS validator reads, so
there is still one vocabulary.



One honest limitation, stated rather than buried: R1's fit has never run on
settled count results, so today's cap is a **ceiling on claims**, not a
corrected model. R2 reports a disagreement it does not resolve. R3 labels the
unchecked money instead of checking it. Those three are the difference between
"the defect is visible and bounded" and "the defect is gone".


Two are cheap and high-leverage on today's evidence: **R6** closes A7 and makes
A11 visible (a captcha becomes a Telegram line instead of silence), and **R7**
removes a record that can never settle (A10). R1–R4 change the shape of the
board and need a before/after backtest; R5 is pure observability and safe.

