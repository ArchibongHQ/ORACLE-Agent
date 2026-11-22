# 2026-10-25 â€” one writer, one `lastBatch`, a card that always arrives

> **SUPERSEDED 2026-11-22 (PR #259).** The 'withheld card' document described below (P0 row 6: a WITHHELD page delivered in the ledger's `notice` slot) is gone. On 22 Nov that page turned out to carry the full booked slips and codes (Telegram message 2700 went out unchecked). A harness FAIL now sends ONE text notice only (check codes + counts + the `.tmp/top39_withheld_<date>.json` path) and never an HTML document, slips or booking codes; `withheldBoardView` drops `slipPolicy` and the render is skipped when the harness fails. The rest of this record is kept as history.


Owner-approved convergence of the two "report writers". This file is the evidence
record; the live tracker (`HANDOFF.md`) was left untouched because it carries
uncommitted edits from the CI-runner-health session, and mixing another author's
in-flight work into this change would have made it un-revertible.

## 1. What actually happened this morning

| Fact | Value | Source |
|---|---|---|
| Engine started / killed | 15 minutes (900,000 ms) â€” `ORACLE_ENGINE_TIMEOUT_MS` unset, so the fixed `ENGINE_PYTHON_TIMEOUT_MS` applied | `.tmp/servy_worker_stdout.log` `[pipeline][ALERT] engine python failed (timeout: no exit after 900000ms â€” process tree killed)` |
| Card size handed to Python | **819 fixtures** (`sidecarFixtureCensus`) | `[pipeline] V-HARNESS FAIL â€¦ fixtureReports (0) â‰  scraped fixtures (819)` |
| Board produced | NO-BET failure card, `engineMeta.engineVersion = "none (engine failed)"`, `noBetCause = "no qualifying candidates today (engine no-bet)"` | `.tmp/top39_final_2026-10-25.json` (137,801,768 bytes, 07:17:02) |
| Harness verdict | `V2-STATUS false` â€” `fixtureReports (0) â‰  scraped fixtures (819)`; every other check SKIP/PASS (nothing to check) | same file, `validationHarness.checks` |
| HTML | **none** â€” the renderer is skipped when the harness blocks, and `htmlPath` was returned as `null` | `packages/runtime/src/top39Pipeline.ts` (pre-change `:3431`, `:3855`) |
| Delivery ledger | no record for 2026-10-25 | `.tmp/delivery_ledger.json` |
| What the owner got | one text line (`ORACLE â€” V-HARNESS FAIL for 2026-10-25 â€¦`) | Telegram |

So the gate did its job â€” it refused to certify a board with zero fixture
reports â€” but the failure was turned into *silence*: no document, no ledger
record, nothing that distinguishes "engine died" from "worker never ran".

## 2. Defects fixed

| # | Defect | Where | Fix |
|---|---|---|---|
| 1 | **P0 phantom board path.** `runDisplaySlate` defaulted `root` to `process.cwd()`; the worker's cwd is `apps/worker`, so every display read looked in `apps/worker/.tmp/oracle_engine/` (never exists) while the board sat in `<repo>/.tmp` | `packages/runtime/src/engineDisplaySlate.ts:27` | `root` is required, plus a runtime guard for untyped callers; both worker call sites pass `ROOT` |
| 2 | **P0 `lastBatch` two authors.** `dailyBatch.ts:517` (real analysis) and `oracleBetCandidates.ts:400` (a mere read) both wrote it; it froze at `2026-10-23T06:51:42Z` across two delivered days | worker | one author (report delivery success, `trigger: "fixture-report"`) + `healLastBatchFromLedger` for deliveries that land outside the worker |
| 3 | **P1 dead second analyst.** 532 lines, no cron, reachable only from `--run-now` | `apps/worker/src/dailyBatch.ts` | deleted; `--run-now` runs `acquireDailyJob â†’ sendDailyFixtureReport â†’ resolveYesterdayWithTimeout` |
| 4 | **P1 reader before writer.** Candidates (CLV ledger, settlement shelf) ran before the report wrote the board | `apps/worker/src/unifiedBatch.ts:110` | report first, reader after it â€” including when the report throws |
| 5 | **P2 doc drift.** `docs/PIPELINE_MAP.md` Â§4 still listed 00:05/00:10/00:35/09:30; `workflows/daily_run.md`, `workflows/resolve.md` likewise | docs | re-derived from `cron.schedule` call sites; every row now names its line |
| 6 | **P0 no document on a blocked board** (this morning) | `top39Pipeline.ts` render gate | renders a WITHHELD page (`withheldBoardView`) and returns its path; the worker delivers it in the ledger's new `notice` slot |
| 7 | **P0 the fixed 900 s engine ceiling** (this morning) | `engineSeam.resolveEngineTimeoutMs` | budget scales with the card: 2.5 s/fixture, floor 15 min, ceiling 45 min; `ORACLE_ENGINE_TIMEOUT_MS` still wins; the report lease is derived from the same ceiling (60 min) so a long engine run is not reclaimed mid-flight |

## 3. Why one code commit, not three

Each seam depends on the one before it to leave a green tree: requiring `root`
breaks the two call sites, so they must land together; the `notice` slot needs
the ledger kind; the report lease must outlive the engine ceiling it derives
from. A split would have produced intermediate commits that do not typecheck â€”
worse for bisecting than one coherent, revertible change.

## 4. Gates

| Gate | Result |
|---|---|
| `pnpm -w typecheck` | 19/19 packages successful |
| `packages/runtime` tests | **96 test files passed** â€” includes the new `withheldBoard.test.ts` and the scaled-budget cases in `slateContract.test.ts` |
| `packages/notify` tests | **8 test files passed** â€” includes "a notice does not consume the date's document slot" |
| `apps/worker` tests | **30 test files, 313 tests passed** â€” includes the withheld-card delivery, the text fallback, and `healLastBatchFromLedger` (no delivery / stale / already-today) |
| Live withheld render from this morning's real slate | `.tmp/top39_withheld_2026-10-25.json` â†’ `oracle-top39-bets-2026-10-25.html`, **53,428 bytes (0.1 MB), 0 candidates, QC pass** â€” a blocked day now has a document, and it names `V2-STATUS: fixtureReports (0) â‰  scraped fixtures (819)` |

## 5. Acceptance for the next 06:00 run

- no `[gap-manifest] not persisted â€” no readable engine slate` on a day with a board;
- `lastBatch.trigger === "fixture-report"` dated that day;
- `CLV ledger: N/M` with `M > 0`;
- `[pipeline] engine budget 2047s for 819 fixture(s)` (or the day's own numbers) in the log;
- `back-online` runs once, then `skip â€” already fresh for today`;
- on a blocked day: a document arrives, and `.tmp/delivery_ledger.json` holds a `kind: "notice"` record for the date while the `document` slot stays free.

## 6. 2026-10-25 recovery â€” the blocked day got its card

The owner asked for the HTML; the morning produced a text line. After the change
was committed, the same day was recovered through the new path:

| Step | Evidence |
|---|---|
| Render from the morning's real slate | `.tmp/top39_withheld_2026-10-25.json` â†’ `.tmp/reports/oracle-top39-bets-2026-10-25.html`, **53,428 bytes**, `oracle-top39-qc-2026-10-25.json` `qcPass: true`, 0 candidates |
| Send through the worker's exact branch (`ledgerKind: "notice"`, same caption) | `.tmp/send_withheld_1025.mjs` â†’ `[withheld-recovery] sent=true codes=V2-STATUS` |
| Ledger after the send | `2026-10-25 Â· kind=notice Â· oracle-top39-bets-2026-10-25.html Â· 53,428 B Â· 08:20:49Z` |
| `document` slot for 2026-10-25 | **0 records** â€” still free, so a later healthy run can still deliver the real board |

That is the invariant the change exists for, executed against production Telegram
(not a mock): a refused board no longer means a silent day, and a notice can
never burn the date's write-once document slot.

### 6b. Two honest notes from the recovery attempt

1. **A manual `--run-report-now` alongside the Servy service is not a safe
   recovery tool.** One was started at 08:27 WAT; it ran the engine for ~50 min
   (the LLM analyst phase dominated wall time â€” `.tmp/oracle_engine/analyst_cache`
   grew to 780 entries) and the shell that launched it ended the process before
   the pipeline could record an outcome. The engine budget (2048 s here) was
   never reached, so this run neither proves nor disproves the budget â€” it only
   shows that the analyst phase, not the arithmetic, is the wall-clock driver.
   Worth a follow-up ticket; the budget change is still correct.
2. **`apps/worker/test/analystAlert.test.ts` flaked once** in a parallel
   full-suite run (`alerts again for a new day or a changed status`) and passed
   in isolation and on the immediate re-run (30 files / 313 tests). The suite
   shares one heartbeat file via `vitest.config.ts`, so the file is racy under
   fan-out. It is untouched by this change and is recorded here rather than
   silently re-rolled.

## 7. CI caught what the local pass missed

The biome pass in `9f3b8e7` was scoped to `apps/worker`
(`pnpm --filter @oracle/worker lint`). CI lints the **whole workspace**, so run
`40176505714` failed on `@oracle/runtime#lint` with 4 errors — every one of them
in a file this change touched:

| File | Rule | Fix |
|---|---|---|
| `packages/runtime/test/withheldBoard.test.ts` | `format` — **local CRLF artifact**, not a repo problem | none needed: the committed blob is LF and already clean; a CRLF working copy makes biome rewrite every line, and `git add` normalises it back to identical content |
| `packages/runtime/src/index.ts` | `assist/source/organizeImports` — `ENGINE_PYTHON_TIMEOUT_CEILING_MS` must sort before `ENGINE_PYTHON_TIMEOUT_MS` | export order swapped |
| `packages/runtime/src/top39Pipeline.ts` | `format` — the withheld-card write | 10-line reflow |
| `packages/runtime/test/slateContract.test.ts` | `format` — one long `expect` | 4-line reflow |

Fixed with a scoped `biome check --write`: 12 insertions / 4 deletions across the
three real files — whitespace and export order only, no behaviour. `pnpm -w lint`
→ **10/10 tasks**, every package "No fixes applied"; `pnpm -w typecheck` → **19/19**.

The lesson is the gate, not the formatting: "lint passed locally" meant "lint
passed in the one package I remembered to name." The full-workspace command is
the only one that maps to the CI job.

The rest of that run's red is **not** from this branch:

- `python-tools` (34m) — scheduled run `40175717299` on `main` failed the same
  job: `tools/oracle_engine/test_board_quality.py::test_reserves_are_next_best_unshipped_rows`
  blew the 180 s per-test watchdog inside `stability(build_grid, lams)` (the λ
  grid sweep). This branch touches **0 files under `tools/`**. An engine-side
  timing finding, routed to whoever owns `tools/oracle_engine`.
- The self-hosted box logged 10 unclean shutdown / BugCheck events in 24 h
  (`ids [41, 6008]`), which is what starved run `40176505714` in the queue for
  22 min before it started.

