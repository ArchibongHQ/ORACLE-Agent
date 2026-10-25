# 2026-10-25 — one writer, one `lastBatch`, a card that always arrives

Owner-approved convergence of the two "report writers". This file is the evidence
record; the live tracker (`HANDOFF.md`) was left untouched because it carries
uncommitted edits from the CI-runner-health session, and mixing another author's
in-flight work into this change would have made it un-revertible.

## 1. What actually happened this morning

| Fact | Value | Source |
|---|---|---|
| Engine started / killed | 15 minutes (900,000 ms) — `ORACLE_ENGINE_TIMEOUT_MS` unset, so the fixed `ENGINE_PYTHON_TIMEOUT_MS` applied | `.tmp/servy_worker_stdout.log` `[pipeline][ALERT] engine python failed (timeout: no exit after 900000ms — process tree killed)` |
| Card size handed to Python | **819 fixtures** (`sidecarFixtureCensus`) | `[pipeline] V-HARNESS FAIL … fixtureReports (0) ≠ scraped fixtures (819)` |
| Board produced | NO-BET failure card, `engineMeta.engineVersion = "none (engine failed)"`, `noBetCause = "no qualifying candidates today (engine no-bet)"` | `.tmp/top39_final_2026-10-25.json` (137,801,768 bytes, 07:17:02) |
| Harness verdict | `V2-STATUS false` — `fixtureReports (0) ≠ scraped fixtures (819)`; every other check SKIP/PASS (nothing to check) | same file, `validationHarness.checks` |
| HTML | **none** — the renderer is skipped when the harness blocks, and `htmlPath` was returned as `null` | `packages/runtime/src/top39Pipeline.ts` (pre-change `:3431`, `:3855`) |
| Delivery ledger | no record for 2026-10-25 | `.tmp/delivery_ledger.json` |
| What the owner got | one text line (`ORACLE — V-HARNESS FAIL for 2026-10-25 …`) | Telegram |

So the gate did its job — it refused to certify a board with zero fixture
reports — but the failure was turned into *silence*: no document, no ledger
record, nothing that distinguishes "engine died" from "worker never ran".

## 2. Defects fixed

| # | Defect | Where | Fix |
|---|---|---|---|
| 1 | **P0 phantom board path.** `runDisplaySlate` defaulted `root` to `process.cwd()`; the worker's cwd is `apps/worker`, so every display read looked in `apps/worker/.tmp/oracle_engine/` (never exists) while the board sat in `<repo>/.tmp` | `packages/runtime/src/engineDisplaySlate.ts:27` | `root` is required, plus a runtime guard for untyped callers; both worker call sites pass `ROOT` |
| 2 | **P0 `lastBatch` two authors.** `dailyBatch.ts:517` (real analysis) and `oracleBetCandidates.ts:400` (a mere read) both wrote it; it froze at `2026-10-23T06:51:42Z` across two delivered days | worker | one author (report delivery success, `trigger: "fixture-report"`) + `healLastBatchFromLedger` for deliveries that land outside the worker |
| 3 | **P1 dead second analyst.** 532 lines, no cron, reachable only from `--run-now` | `apps/worker/src/dailyBatch.ts` | deleted; `--run-now` runs `acquireDailyJob → sendDailyFixtureReport → resolveYesterdayWithTimeout` |
| 4 | **P1 reader before writer.** Candidates (CLV ledger, settlement shelf) ran before the report wrote the board | `apps/worker/src/unifiedBatch.ts:110` | report first, reader after it — including when the report throws |
| 5 | **P2 doc drift.** `docs/PIPELINE_MAP.md` §4 still listed 00:05/00:10/00:35/09:30; `workflows/daily_run.md`, `workflows/resolve.md` likewise | docs | re-derived from `cron.schedule` call sites; every row now names its line |
| 6 | **P0 no document on a blocked board** (this morning) | `top39Pipeline.ts` render gate | renders a WITHHELD page (`withheldBoardView`) and returns its path; the worker delivers it in the ledger's new `notice` slot |
| 7 | **P0 the fixed 900 s engine ceiling** (this morning) | `engineSeam.resolveEngineTimeoutMs` | budget scales with the card: 2.5 s/fixture, floor 15 min, ceiling 45 min; `ORACLE_ENGINE_TIMEOUT_MS` still wins; the report lease is derived from the same ceiling (60 min) so a long engine run is not reclaimed mid-flight |

## 3. Why one code commit, not three

Each seam depends on the one before it to leave a green tree: requiring `root`
breaks the two call sites, so they must land together; the `notice` slot needs
the ledger kind; the report lease must outlive the engine ceiling it derives
from. A split would have produced intermediate commits that do not typecheck —
worse for bisecting than one coherent, revertible change.

## 4. Gates

| Gate | Result |
|---|---|
| `pnpm -w typecheck` | 19/19 packages successful |
| `packages/runtime` tests | **96 test files passed** — includes the new `withheldBoard.test.ts` and the scaled-budget cases in `slateContract.test.ts` |
| `packages/notify` tests | **8 test files passed** — includes "a notice does not consume the date's document slot" |
| `apps/worker` tests | **30 test files, 313 tests passed** — includes the withheld-card delivery, the text fallback, and `healLastBatchFromLedger` (no delivery / stale / already-today) |
| Live withheld render from this morning's real slate | `.tmp/top39_withheld_2026-10-25.json` → `oracle-top39-bets-2026-10-25.html`, **53,428 bytes (0.1 MB), 0 candidates, QC pass** — a blocked day now has a document, and it names `V2-STATUS: fixtureReports (0) ≠ scraped fixtures (819)` |

## 5. Acceptance for the next 06:00 run

- no `[gap-manifest] not persisted — no readable engine slate` on a day with a board;
- `lastBatch.trigger === "fixture-report"` dated that day;
- `CLV ledger: N/M` with `M > 0`;
- `[pipeline] engine budget 2047s for 819 fixture(s)` (or the day's own numbers) in the log;
- `back-online` runs once, then `skip — already fresh for today`;
- on a blocked day: a document arrives, and `.tmp/delivery_ledger.json` holds a `kind: "notice"` record for the date while the `document` slot stays free.
