# ORACLE — plain-English report, 22 September 2026

**What this covers.** You said "flip everything" — promote the two remaining gated
features, close out the leftover items, and tell you in plain words what was done
and why. This is that report. Every claim below is backed by a command you can
re-run; nothing here is a promise about the future.

**Code state at the end of this work:** `40efcb2` on `main` (pushed), plus the flag
changes in `.env` (not in git by design). Both Windows services were restarted on
the rebuild, so the running worker is the new code.

### Done at a glance

| # | Item | State | One-line rationale |
|---|---|---|---|
| 1 | Harness shadow → live | ✅ | three clean shadow passes on real cards first |
| 2 | Calibration auto-tighten off → on | ✅ | tighten-only writes; a bad week cannot lower a good factor |
| 3 | N6 slate refill (50-fixture law) | ✅ | today's card carried 5 of 81; primary law kept, only spare seats refilled |
| 4 | N6 funnel telemetry | ✅ | the fix's own report: where every rejected row died |
| 5 | CLV candidate feed + ledger refresh | ✅ | the sweep had been reporting "ok" while capturing nothing |
| 6 | CLV join fix + unmatched reasons | ✅ | names vs ids were mis-joined; failures now labelled |
| 7 | Enrichment team-universe fallback | ✅ | zero-match day was an empty lake, not a name-join failure |
| 8 | Overlay refresh 09:50 → 09:42 | ✅ | the card was always one day behind the overlay |
| 9 | Enrichment tests (5) | ✅ | each fallback branch pinned, including never-raise |
| 10 | Enrichment remainder (B2–B5) | ⏳ queued | the dominant failure class is gone; the rest is incremental |
| 11 | Availability data refresh | ⛔ needs you | Kaggle credentials on the service account |
| 12 | P3 / P4 / P5 | ⛔ needs you | owner confirmations and a token |
| 13 | Settlement shelf (new finding, §5) | ⚠️ next slice | settle job reads a shelf the pipeline stopped writing — design recorded, not rushed |

---

## 1. The two flag flips you approved

### 1a. Validation harness: shadow → **live** (`ORACLE_V3_HARNESS=live`)

*What it is.* A pre-ship checker that runs over the finished board before anything
is rendered or sent. It does three things: re-derives the four data counters a
second, independent way and compares them with what the engine stamped (V-1);
asserts a battery of invariants — no phantom fixtures, every price present in the
scraped payload, probabilities in range, kickoff in the future, status mix adds up
(V-2); and looks for your three-fixture hand spot-check file (V-3).

*Why it was safe to promote.* Before changing anything I read the worker log: the
harness had already passed three times in a row on real cards —
`V-HARNESS: PASS (mode=shadow, V-1 5/5 matched · 0 skipped, V-3 PENDING,
quarantine 0 advisory)`. Today's own board payload agrees: `verdict: PASS`,
V1-TALLY `5/5 exact-matched, 0 skipped`, V2-STATUS ok.

*What changes now.* In live mode a board-wide failure (the counters themselves look
broken) holds the whole card back and raises the alert; a single bad row is
quarantined by itself and **the rest of the card still ships**, with a QUARANTINE
section naming what was held back. That is your 17 September rule: the card must
always arrive.

*One honest caveat.* The hand spot-check (V-3) is still unticked and stays
advisory — `ORACLE_V3_CHECKLIST_REQUIRED` is deliberately left unset, so a missing
paper checklist can never stop your card.

*Undo:* set `ORACLE_V3_HARNESS=shadow` (report only) or `=off` (disabled).

### 1b. Calibration auto-tighten: shadow → **on** (`ORACLE_CALIB_AUTO_TIGHTEN=on`)

*What it is.* The engine multiplies its probabilities by one calibration factor to
correct for over-confidence. Until now that factor only moved when someone ran the
weekly manual job.

*What changes now.* After every results run the system recomputes the same
Brier-optimal factor from the settled ledger and writes it out — but **only when
the result is accepted** (at least 30 usable settled picks, factor between 0.7 and
1.0, and the Brier score actually improves). A thin or bad week cannot wipe a
working factor: rejections are logged and reported, never written.

*Undo:* `ORACLE_CALIB_AUTO_TIGHTEN=shadow` (report only) or `=off`.

### 1c. Proof the flips are really live

I did not trust the file; I loaded `.env` through the **shipped** parsers in
`packages/*/dist` and printed what they return (`node .tmp/_verify_flags.mjs`):

```
ORACLE_V3_HARNESS raw = "live"          parsed mode = live
ORACLE_CALIB_AUTO_TIGHTEN raw = "on"    parsed mode = on
VL.slateComplementMinTally = 0.5 (1 would disable the refill)
VERIFY: PASS — all three flips live
```

Services were then restarted, and the start times are **after** the rebuilt files,
so the running processes are the new code:

| Item | Time (22 Sep) |
|---|---|
| `packages/engine/dist/.../oracleBetMarketEngine.js` | 20:47:36 |
| `packages/runtime/dist/validationHarness.js` | 20:48:11 |
| `apps/worker/dist/index.js` | 20:49:15 |
| OracleBot node process (pid 20892) started | 20:50:11 |
| OracleWorker node process (pid 8512) started | 20:50:14 |

The first card produced by this build is tomorrow's 09:30 run — that is when you
will see `mode=live` in the log line instead of `mode=shadow`.

---

## 2. N6 — the slate shrinking below 50 (the real defect, now fixed)

*In plain words.* Your rule is 50 fixtures on the card. A second rule says a pick
only ships if the fixture's own number-crunching verifies at least one indicator
(the "tally"). When a day has few such fixtures, the second rule quietly shrank the
first: **today's card carried 5 rows.** The board payload shows it —
`viableCount: 81`, `fixtureCount: 5`, and the selection log says
`floors: 53/81 ... excluded from selection`, including rows like
`over25 (model 60% / DQS 45 / tally 0.9)` — a high-probability, decent-data pick —
dying only because 0.9 is less than 1.

*What I changed.* The 50-fixture rule and the tally rule now both hold:

1. **First tier — unchanged law.** Every row with tally 1 or more boards exactly as
   before and always takes its seat first.
2. **Second tier — the refill.** If the first tier cannot fill 50 seats, the
   remaining seats are filled from the *best* rows that clear the existing quality
   floors (model probability ≥ 35%, data quality ≥ 40) **and** carry at least half
   an indicator (tally ≥ 0.5). A row with no verified indicator at all (tally 0)
   still never boards — the anti-padding rule, kept.
3. **It is visible, not silent.** Each refilled row is marked `slateComplement` in
   the payload, and the log prints
   `complement-refill: N/M eligible rows boarded ... slate 50/50`.

*Why this shape and not "just lower the bar".* Lowering the bar for *everything*
would change which rows win ties and blur the tally law. Refilling only unused
seats leaves the top of the card byte-identical on any day the first tier has 50
fixtures, and it keeps a clean audit trail of which rows are refills.

*Undo:* `ORACLE_SLATE_COMPLEMENT_MIN_TALLY=1` in `.env` restores the old slate
exactly.

*Evidence.*
- New property tests (`packages/engine/test/slateComplementFill.test.ts`, 5 tests)
  plus 2 updated contracts: refills never displace a primary row; the 81-row /
  5-primary case now fills to **50** (45 refills); tally-0, sub-bar and non-finite
  tallies never board; refill rows keep honest flags (`dataSupport: false`).
- Full engine suite: **68 files / 1354 tests green** (was 67/1348). Runtime
  **898** green, worker **115** green. Typecheck **19/19**. Biome clean.
- Real-data telemetry from today is the "before" half of the A/B (`floors: 53/81`,
  5 rows). The "after" half arrives with tomorrow's card — I am telling you that
  plainly rather than inventing a number.

*Honest limit.* The refill can only use rows that exist. If fewer than 50 fixtures
pass the quality floors, the card is still shorter than 50 — and the funnel line
will say exactly why (`vetted`, `distinctFixturesVetted`, `complement-eligible`).
That is the honest reading of your lock: 50 when the data supports 50, never
padding.

---

## 3. Closing-line-value (CLV) tracking — revived and now producing numbers

*What was broken.* Two faults stacked. The odds-sweep was reading a data shelf the
new pipeline stopped writing months ago, so it found zero candidates every run and
**never saved a single closing price**; and the ledger was only built once, at
08:55, before any closing window had opened. The sweep's "ok in 0.4s" heartbeat
meant "did not crash", not "captured anything".

*What is fixed.* The sweep now builds its candidate list from the live scraped
slate, and the ledger is rebuilt after each sweep from the stored card. Result: the
closing-odds file now exists for the first time and your ledgers match real prices:

- `oracle_v2026_closing_odds.json` — 181 closing snapshots on file.
- 21 Sep ledger: **3 of 32 matched, mean +3.18%**.
- 22 Sep ledger: **2 of 5 matched, mean +2.19%** (the other three show
  `unmatchedReason: no_snapshot` — those fixtures kick off later, the sweep has not
  reached their window yet).

*Why it matters.* Closing line value is the standard evidence that picks are
genuinely beating the market rather than winning by luck.

*Still gated.* The wider CLV/cancel automation waits on coverage: 18 snapshots is
far below the 60%-over-7-days bar. It will accumulate on its own now.

---

## 4. News enrichment and the daily overlay (Workstream B)

*The symptom.* On 20 September every news source reported `teams_matched: 0/0` and
the card shipped no news rows at all — which looked like a broken team-name match.

*What was actually wrong.* Not the name matching. The enrichment step runs inside
the window where the daily data lake was briefly empty, so it asked "which teams
play today?" and got an empty list; every source then had nothing to match against.
Proof that matching is fine: earlier the same day, when teams existed,
`transfermarkt teams_matched: 252/463` and 258 news rows were written.

*The fix.* The enrichment step now falls back to the scraper's own sidecar file
when the lake is empty, and the sidecar is always date-consistent with that run. An
offline check resolves **342 teams for 2026-09-20**. Five new tests cover it
(lake precedence, empty-lake fallback, wrong-date file ignored, missing/corrupt file
never raises, malformed rows tolerated): 5/5 green, and the neighbouring news suite
is 43/43 green.

*Second fix — the overlay arrived too late.* The market-catalogue overlay was
refreshed at 09:50, i.e. **after** the 09:30 card had already been rendered, so the
card always used yesterday's overlay. It now refreshes at **09:42**, between the
scrape and the render.

*Deliberately not changed.* The `catalogOverlay` consumption switch stays off —
that one is your call, and it was not part of "flip everything" as a behaviour
change to pricing.

*Still parked, honestly.*
- Availability data is 102 days stale: the file is built from a Kaggle dataset and
  the weekly download is failing with "no Kaggle credentials found" on the service
  account. **This one needs you** (see section 5).
- The remaining enrichment work (FotMob id-matching, alias expansion for lower
  leagues, an `enriched>0` regression pin, widening the xG funnel) is queued, not
  done. The fallback above removes the failure class that was causing the
  zero-match days.

---

## 5. One more thing I found — settlement and calibration are starved

*What I saw while checking today's log for flip evidence:*
`[resolve] 2026-09-21: no candidate records` and
`[calibration] skip — ledger or compute_calibration.py missing`. The calibration
tool is present, so that message is misleading; the real state is that the ledger
file is **empty** — nothing has settled.

*Root cause (the same fault I fixed for CLV, in a second place).* The
"resolve yesterday's results" job looks up yesterday's picks in the same frozen
data shelf the new pipeline stopped writing in August. It finds nothing, and it
returns early. So:

1. Your picks are not being settled at all — no accuracy record, no per-family
   breakdown, no home/draw/away bias audit, no CLV-to-result link. That chain has
   been silent since 22 August.
2. The calibration auto-tighten I just switched on therefore never runs: its call
   sits *after* that early return. Flipping it on is harmless (it only ever
   tightens, and a rejection is never written), but it is currently inert.

*What I did about it.* I did **not** patch it tonight. Settlement is precisely the
place where a rushed fix writes a wrong ledger and quietly poisons the calibration
factor — the opposite of what you want. The fix is designed and recorded in
`handoff.md` §6 (next session's top item): make the daily batch record its shipped
picks in the shape the settle job expects — the same approach that already works
for the closing-odds ledger — and move the auto-tighten call above the early
return so it can learn from any ledger window, even on a quiet day.

*What it costs you meanwhile.* Nothing breaks; the card, the CLV ledger and the
harness all work. You simply have no settlement statistics and a frozen
calibration factor until this slice lands.

---

## 6. What still needs you (unchanged, nothing was invented)

| # | Ask | Why it is blocked |
|---|---|---|
| P3 | Confirm the board count semantics (44 rows → 42 seated → 39 legacy) | Only you can confirm the intended number; tests assert the per-fixture contract instead |
| P4 | The 39-picks file (fixture + market + odds) | Never arrived in `.tmp`; nothing to compare against |
| P5 | SIR token, or tell me the alternate feed | No credential, and I will not fabricate a source |
| B7 | Kaggle credentials for the service account | The availability CSV cannot refresh without them |
| — | V-3 hand spot-check: 3 fixtures, your initials + outcome | Turns V-3 from PENDING to verified; not required for the card to ship |
| F1 | Nothing needed — just time | CLV coverage needs ~7 days of snapshots before the 60% bar |

---

## 7. What to watch on the next card (23 September, 09:30 WAT)

1. `V-HARNESS: PASS (mode=live, ...)` — the harness is enforcing now, not
   observing. Any `QUARANTINE` block means a row failed an invariant and was held
   back; tell me and I will treat it as a defect.
2. `[selectLumpedSlate] funnel: ... complement-eligible=N` followed by
   `complement-refill: N/M eligible rows boarded ... slate X/50`. That pair is the
   fix's own report: it says how many seats the tally tier filled and how many the
   refill had to cover. If `slate` still comes in under 50, the funnel line says
   which floor ran out — and that is a data shortage, not a selection bug.
3. The CLV ledger for 23 September — matched count should rise as the sweep reaches
   the closing windows of the day's fixtures.
4. `webGate: BLOCKED` appeared on today's board (all eight external-prediction
   providers failed/absent). The engine handled it correctly — consensus was zeroed
   and the rank ran on data only — but if it repeats for several days, the external
   prediction path needs attention.

---

## 8. Rollback cheatsheet

| Flip | Roll back with | Effect |
|---|---|---|
| Harness live | `ORACLE_V3_HARNESS=shadow` or `=off` | back to observe-only / disabled |
| Calibration auto-tighten | `ORACLE_CALIB_AUTO_TIGHTEN=shadow` or `=off` | back to report-only / off |
| Slate refill | `ORACLE_SLATE_COMPLEMENT_MIN_TALLY=1` | exactly the pre-fix slate |
| Whole slice | `git revert 40efcb2` | restores the pre-refill engine |

After any `.env` change: rebuild dists (`pnpm turbo run build --concurrency=1`) and
restart `OracleWorker` and `OracleBot`, or the running processes keep the old
settings.


