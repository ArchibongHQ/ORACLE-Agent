# SOP: Daily Batch Run

## Objective
Run ORACLE's analysis engine against today's fixtures, produce a self-contained HTML report, and persist analysis records for post-match scoring.

## Current daily run — HFPTS engine (METHOD_VERSION 2026-10-29.hfpts1)

The picks come from the green-flag-first method restricted to an allowed-market list (spec: `docs/method/ORACLE_METHOD.md` §23; numbers: `contract/method_params.json`). Only 17 market families are analysed and picked (Over 1.5, Asian Over 2, Over 2.5, Asian Over 3, Under 3.5, Under 4.5, Home/Away Over 0.5, Home/Away Over 1.5, Home/Away or Over 2.5, Both Halves Under 1.5 No, BTTS/GG, and total, home and away Corners Over). Plain English: every match is analysed, and each gets the allowed market that the most independent data sources back and that passes its own checklist, or a NO BET with a reason. Since 21 Nov 2026 every v6/v7/stats slip leg is priced above 1.25 (1.26) to 5.00 (Correct Score 1.26-15.00; contract `slips.band`; the floor was 1.30 on 21 Nov and lowered 22 Nov), at analysis and at booking. Since 22 Nov the live layout is stats-v1 (`workflows/hfpts_engine.md`, "The stats-v1 layout"). Zero picks is a valid day. Never add picks to reach a slip's maximum.

Steps (run in order; each step's output is the next step's input):
1. **Acquire the data** (06:00 WAT, job `daily-run@06:00-WAT`). Builds the day's sidecar: one JSON file with every match's odds and stats (`sportybet_sidecar_<date>.json`). The same chain first refreshes the enrichments the analysis reads — the stats gap-fill (`tools/gapfill_daily.py`) and the FotMob live-xG prior (`acquire_daily.py --live-xg-refresh`) — then runs the scrape, the market-catalog diff, and the fixture report. The unified batch fires the moment the scrape lands (`onScrapeComplete`), so the analysis overlaps the rest of the chain. A 09:00 WAT heartbeat then confirms the night produced today's card and, only if it did not (machine off, daemon dead across midnight), re-runs the whole chain.
1a. **Input-health preflight** (2026-11-23, `apps/worker/src/inputHealth.ts`, flag `ORACLE_INPUT_PREFLIGHT=on|off`, default on). Plain English: a checklist that runs once per day right before the engine (from `onScrapeComplete` and from the report path, whichever comes first; only once today's sidecar is on disk). It checks `football_data_uk/features_<date>.json`, `.tmp/cs_model.json` (missing or older than `ORACLE_CS_FIT_DAYS`), `.tmp/platform_preds/<date>.json`, the stats gap-fill summary and `.tmp/stats_calibration.json` (older than 3 days = stale). Each missing rebuildable input is rebuilt once with a timeout: features (2 min), the correct-score fit (10 min), platform predictions through the Google AI Mode last tier (`tools/scrape_platform_predictions.py <date> --via google-ai-mode --budget-s 120`: one browser page, fail-open; also used automatically when `PERPLEXITY_API_KEY` is absent). The result is written to `.tmp/input_health/<date>.json`, copied onto the board as `engineMeta.inputHealth`, and the harness line reads `PASS (degraded inputs: ...)` when anything is still missing. One Telegram line (`INPUT HEALTH <date>: ...`, including "SportyBet listed N, captured M") goes out only when something is still missing or a non-routine input was rebuilt; a routine features build alone stays quiet. Nothing here blocks the run. Why: on 23 Nov the machine crashed at 14:16 on 22 Nov and came back at 06:51, so the 05:30 fetch + correct-score fit never ran (the back-online path does not call them), and the features were written 3 minutes after the engine.
2. **Run the engine** (since 2026-10-29: the HFPTS engine, `tools/hfpts_selection_engine.py`; SOP `workflows/hfpts_engine.md`). `ORACLE_ENGINE=hfpts` is the default. The deprecated `python -m tools.oracle_engine run --date <date> --sidecar <sidecar> --now <ISO time> --out <dir> --analyst off` runs only as the automatic one-shot fallback or with `ORACLE_ENGINE=python` (the rollback). The Sonnet 5.5 verifier is ON by default (`ORACLE_ANALYST=off` disables it; `ORACLE_VERIFIER` is a different switch, the old `tools/oracle_verify` cross-check, off). `--now` pins the clock; a match kicking off 25 minutes or less after it is not analysed. Output: `<dir>/slate_<date>.json` and `<dir>/method_<date>.json`.
3. **Verify.** `python -m tools.oracle_verify --slate <dir>/method_<date>.json --sidecar <sidecar> --now <ISO time> --profile normative --out <dir>/verify_<date>.json`. The independent verifier re-derives every pick from the raw sidecar. The final line must read `ALL CHECKS PASS`.
4. **Handle a verifier disagreement.** If at most 25% of picks disagree between the two engines, the disagreeing picks are dropped, the slips refilled, and an alert sent. If more than 25% disagree, the picks that pass the safety checks ship labelled `ENGINE_MISMATCH`, and an alert is sent.
4a. **Make the stake plan for singles.** `python -m tools.staking.plan --method <dir>/method_<date>.json --out .tmp/staking/stakes_<date>.json`. Plain English: the 39-leg slips are long shots, so the real value is in single STRONG picks. The tool puts a small flat stake (`staking.flat_pct`, 0.5% of the bankroll in `ORACLE_BANKROLL`, default 100 units) on each STRONG single whose `ev_gate` is 0 or more. A SUPPORTED pick gets 0. At most 3 full stakes per league per day (extra ones are halved) and at most 8% of the bankroll per day (best-ranked picks first). Quarter-Kelly stakes on the Benter gate probability `c` switch on by themselves ONLY when `contract/method_state.json` holds a Benter fit with n of at least `benter.outcomes_min_n` AND the learning panel shows Brier skill above 0 over at least 300 settled picks (`.tmp/learning/outcomes.jsonl`); until then the plan stays flat. All thresholds live in the `staking` group of `contract/method_params.json`. The renderer (step 5) reads `stakes_<date>.json` (beside the slate, in a `staking/` folder next to it, or in `.tmp/staking/`; or `--stakes <path>`) and shows the "Stake plan for singles" section; with no file the section says "not generated". The seven slips stay as optional tickets, labelled "optional – long shot". A missing plan never blocks the report.
5. **Render the HTML report.** `packages/runtime/scripts/render_top39_html.py` hands off to `render_directive.py` automatically when the slate is directive (or when `--method <dir>/method_<date>.json` is passed). The page has: the slips in order (Elite / Bankers, Top best 40 (the old Top best 39: key `TOP39`, 40 legs, exempt from the per-fixture slip cap), BTTS/GG, Goals, Corners, Morning kickoffs, Evening kickoffs), each with a Core code (top legs until P(all win) < 5% or 15 legs) above its Full code and the cumulative P(all win) and combined odds beside each; a filterable, sortable picks table; a card per pick (each data family's probability against fair, gates with their numbers, expected goals and top-3 scorelines, de-bias offset, data quality, the bound SportyBet market, the verifier verdict); a calibration panel; a NO BET census showing why the closest candidate failed; a self-audit checklist (computed, not typed); a verifier panel; and a glossary. Rows may show "stats X% vs odds Y%" and the Sonnet verifier's KEEP / MODIFY / REMOVE. It reads `verify_<date>.json` and `booking_<date>.json` beside the slate when present. Each fixture's self-audit (odds, fair price, edge, tier, restriction) is recomputed before the slate is written; a failure becomes NO BET `AUDIT_FAIL(<check>)`. **Still in progress:** if the Python engine fails, the day should ship a NO-BET card plus an alert with no TS fallback (runtime wiring not yet finished).
6. **Book.** Both codes of a slip are booked: `<KIND>_CORE` (Core) and `<KIND>` (Full). Immediately before booking, `packages/runtime/src/reprice.ts` re-fetches each leg's live odds. There is no price floor, ceiling or window. A leg books at whatever live price SportyBet shows, and is dropped for non-price reasons (kickoff under 10 minutes away, market not offered, suspended or unmappable, or wrong market bound) and for one price reason: on a v6 / ladder-v1 method file a leg is dropped as `ODDS_DRIFT` when its live price is below 0.96 times the analysed price (a fall of more than 4%; checked at re-price and again on the booked price). A leg whose live price cannot be fetched is kept. Dropped legs are replaced from the ranked list, up to 8 rounds.
7. **Settle the next day.** `python tools/settle_daily.py --method <dir>/method_<date>.json --recorded-results <results.json> [--dry-run] [--out report.json] [--ledger-out ledger.json] [--history-ledger old.json]`. `--dry-run` prints without writing. The tally panel shows:
   - **Brier score and log-loss** of ORACLE's probability against the de-vigged market price. Brier skill above 0 means ORACLE beat the market.
   - **Claimed vs realised edge** (the edge we promised against the edge the results delivered).
   - **Per-family hit rates.** Shown as "too few" below 20 settled bets. Weights are never auto-adjusted below 50.
   - **Per-slip results**, and one caption line.
   Win Either Half is graded as "the side outscores the opponent in the 1st or the 2nd half".

8. **Check the learning loop** (daily, after the 10:20 WAT learning job). `python tools/learning_health_check.py [--root <live checkout>] [--date <yesterday>] [--json]`. Read-only, no network, no Telegram. It checks: closing prices exist for at least 80% of yesterday's analysed fixtures that kicked off; `.tmp/learning/outcomes.jsonl` has rows for at least 80% of the finished ones (with row counts per market class); `contract/method_state.json` presence, age and each class's n against `recalibration.outcomes_min_n`; the latest CLV mean, % beating the close and Brier skill (CLV outside -30%..+30% or Brier skill outside -0.5..+0.5 is flagged suspicious); the `learning-loop@10:20-WAT` and `closing-odds-sweep` lines in the worker log; and the age of `.tmp/fixtures/sportybet_today.json`. It writes `.tmp/health/learning_<date>.json` (`{date, status: OK|WARN|FAIL, checks: [{name, status, detail, suggested_fix}]}`) and prints a short plain-English summary. Exit code 0 = OK, 1 = WARN, 2 = FAIL. `--out-dir` moves the file, `--no-write` skips it. A FAIL means the model has stopped learning and needs a person. **2026-11-08 fixes:** (1) the worker-log checks also read the rotated copies Servy writes (`.tmp/servy_worker_stdout.<YYYYMMDD_HHMMSS>.log`, `servy_worker_stderr.*.log`). The 11-07 "closing-odds-sweep never ran" FAIL was a log rotated one second before the check: the learning job's own output had filled the log. (2) `tools/fetch_results.py` fetches results with 8 parallel plain-HTTP workers (`ORACLE_RESULTS_WORKERS`, 1-8; no browser pages) inside the same 480 s limit. One at a time, the 895-fixture 11-07 slate resolved 157 fixtures and deferred 736, so `outcomes_rows` read 18%. At 8 workers it resolves about 1.7 fixtures per second (about 815 per run, 0 errors measured); deferred fixtures still go first the next night.
9. **Grade what was booked** (on demand, after results are in). `python -m tools.scoreboard --booked [--from D --to D]`, or `--slip-file FILE [--date D]` for a hand-made slip. It grades each booked slip from its booked market text against the results files and prints claimed win chance (given no refund) against the actual win rate by price band, market and family, plus every unsettled leg with its reason. For a replay or backfill, `python tools/fetch_results.py --date D --snapshot <sidecar snapshot>` fetches results for every slate fixture, not only the analysed ones. See `workflows/hfpts_engine.md` ("v7") for the replay and the retired PATTERN40 slip.
10. **v7 switches and the verifier report** (deploy / ops; every switch defaults off, so nothing changes until it is set). Engine, read from `.env`: `ORACLE_V7_MARKETS` (`off`, new Phase 2 markets enter the pool only with `on`) and `HFPTS_VERIFIER` (`off|dry|on|replay`; set `dry` at deploy, `on` only after 7-10 days of graded dry results; `HFPTS_VERIFIER_MAX` default 60 and `HFPTS_VERIFIER_CACHE_HOURS` default 6 tune it; it runs only on the v6 path, `HFPTS_RANK=v6`). Worker, restart `OracleWorker` after a change: `ORACLE_V7_MODEL_FIT` (`off`; `on` fits `.tmp/hfpts_model_v7.json` in the 10:20 WAT learning loop). After a run, read `method['verifier']` in `method_<date>.json` (`mode`, `fixtures_searched`, `hard_facts`, `removals`, `errors`, `skipped_cap`) and `.tmp/verifier_v7/removals_<date>.jsonl`; a non-empty `removals` list in `dry` means those fixtures would have been dropped. The evidence-v1 slip layout is a contract switch (`slips.layout`), not an env flag; see `workflows/hfpts_engine.md` ("v7").

Rollback to the legacy TS path: set `ORACLE_SELECTION_MODE=legacy`. Sections below this one that mention the "All-markets v3" flow and the TS batch are the legacy path, kept for reference.

## All-markets v3 engine + v4 upgrade (2026-07-02+, v4 2026-07-04+)
Candidate generation runs through the deterministic all-markets v3 engine by default (`ORACLE_MARKETS_V3=on`) instead of the legacy `scanMarkets` cascade. The v4 upgrade (PRs #39–#44 + PR-7/PR-8) added the HFA λ term, v4 gates/completeness, slate pre-filter, Outputs A–D, R10 cross-check, corners/cards, the calibration feedback loop, and LLM posture A (demote draft cascade + arbiter top-N only) — see `workflows/markets_v3.md` for the full spec-to-code map, all env flags, and per-PR rollback.

## Daily control flow (WAT cron, source of truth = `apps/worker/src/index.ts`)
All jobs are pinned to explicit WAT (`WAT_TZ`). If the box was off at a slot, `checkHeartbeatFreshness` fires the missed acquire/unified-batch jobs on daemon restart.

**2026-07-10 cron merge → 2026-10-25 single-writer:** the former 09:35 `daily-batch` and 09:40 `goals-batch` slots were merged into ONE `unified-batch` job. Since 2026-10-25 that job fires the **fixture report first** and the **candidates read second** (`runUnifiedBatchOnce`), because the candidates flow reads the board the report writes. The old `runDailyBatch` analyst is deleted — a second analysis path with its own `lastBatch` meaning was the defect, not a feature.

| Time (WAT) | Job | What |
|---|---|---|
| 02:00 | `fotmob-xg-refresh` | (PR-7) `acquire_daily.py --live-xg-refresh` → FotMob live-xG + `build_xg_table.py` rebuild (rolling xG prior, fills obscure-league gaps) when `ORACLE_FETCH_LIVE_XG=on` (default). Takes team names from TODAY's browserless SportyBet listing (2026-11-23; the on-disk sidecar is only the fallback, since before the scrape it holds the previous day) — no browser scrape, no lake write. AI-Mode fallback slot order: see `workflows/markets_v3.md` `ORACLE_XG_FALLBACK_MAX_TEAMS`. No-network boot (2026-11-23 owner decision): when today's listing gets no answer, or the AI-Mode pass fetched 0 rows on network errors, `acquire_daily.py --live-xg-refresh` exits 3 and the step counts as NOT done; the chain preamble retries it once on a later tick (`LIVE_XG_MAX_ATTEMPTS=2` in `apps/worker/src/liveXgRefresh.ts`), then the day is closed. Standalone/off-peak by design: its Playwright browser-page swarm never stacks with the morning chain's own. |
| 06:00 | `daily-run` | `runDailyChain`: stats gap-fill → live-xG → `acquireDailyJob` (`acquire_daily.py` → Parquet lake + JSON sidecar; news-intel enrichment; `fetch_injuries.py` when `ORACLE_FETCH_INJURIES=on`) → catalog diff → fixture report. The unified batch fires on `onScrapeComplete`. |
| 06:10 | `unified-batch` (fallback) | `runUnifiedBatchOnce("cron", sendDailyFixtureReport)`: report first (the ONE writer), then **oracle-bet-candidates** (the reader: CLV ledger, settlement shelf, gap manifest). A fast no-op when the 06:00 chain already ran the day; skipped while the chain is still in flight. |
| 06:35 | `catalog-diff` | Belt and braces; the chain already ran it. |
| 09:00 | `daily-heartbeat` | Early verdict: confirms the morning's outputs or starts the catch-up chain (~2.5h of measured slack). |
| 09:20 | daily-coverage watchdog | `ACQUIRE_SLOT_MINUTES 360` + `WATCHDOG_GRACE_MINUTES 200` = 560 min, polled `*/20`: past this, a missing/empty today-partition is logged loudly and acquisition re-fires. |
| 10:00 | `resolve-yesterday` | `resolveDay` → fetch yesterday's results, write resolution records, **settle picks into the calibration ledger** (PR-7, shadow+on) + surface hit-rate/Brier/ECE/CLV metrics. Punt prompts run at the same minute. |
| 10:05 | `calibration-recompute` | Recompute calibration from the settled history. |
| 10:20 | `learning-loop` | `LEARNING_LOOP_CRON` (`learningLoop.ts:35`). |
| 11:00 | `daily-heartbeat` | Final word: last automatic chance to notice a missing board and produce one. |
| hourly / 10 min / 5 min | freshness / bot heartbeat / closing-odds sweep | `checkHeartbeatFreshness`, `checkBotHeartbeatFreshness`, `closingOddsSweepJob`. |
| Sat 04:00 / Sun 03:00 | Kaggle refresh / GBM revalidation | Weekly. |

**The card always arrives (2026-10-25).** A board-scope validation-harness failure no longer withholds the *document*: `runTop39Pipeline` renders a WITHHELD page (no picks, the failing codes named) and the worker sends it in the delivery ledger's `notice` slot, so a blocked morning can never look like a dead worker, and the day's `document` slot stays free for a retry that produces a real board.

**HTML report vs xlsx workbook:** the engine + LLM read the **Parquet lake + sidecar directly** — neither rendered artifact is the analysis feed. The **xlsx workbook** (`fixtureWorkbook.ts`) is the canonical LLM-readable delivery; the **HTML report** (`report.ts`) is human-facing only. Neither is sent to Telegram as a standalone file anymore (owner rule 2026-08-21): the **ONE daily Telegram file is the consolidated HTML report** (`oracle-top39-bets-{date}.html`).

**SINGLE-DELIVERY LAW (owner 2026-08-26 #11, hardened 2026-09-13):** the one daily picks delivery is the HTML report document, rendered **and** sent exclusively by `sendDailyFixtureReport` → `runTop39Pipeline` (fixture-report chain). The oracle-bet-candidates batch writes only `top39_final_{date}.json` (no second render/send). Goals workbooks are disk-only. Picks-as-Telegram-TEXT is suppressed at every pick producer unless `ORACLE_ALLOW_PICKS_TEXT=on` (debug/opt-in) — the only Telegram text messages on the daily path are operational alerts (no-fixtures, markets-empty, delivery failure).

## Required inputs
- `.tmp/fixtures/today.txt` — newline-delimited fixture list (see format below)
- `.env` — API keys (Gemini, Claude, etc.) at repo root

## Fixture file format

```
# Matchday N — YYYY-MM-DD
Arsenal vs Chelsea, Premier League, 2026-06-05T15:00:00Z
Real Madrid vs Barca, La Liga, 2026-06-05T20:00:00Z
Bayern Munich vs Dortmund, Bundesliga, 2026-06-06T18:30:00Z
```

Supported separators: comma `,` or pipe `|`. Lines starting with `#` and blank lines are ignored.

## Tools
- `packages/engine/src/batch/index.ts` → `parseFixtureList`, `runBatch`
- `apps/worker/src/report.ts` → `writeReport`
- `apps/worker/src/index.ts` → the 06:00 chain (`runDailyChain`) and the `--run-now` one-shot (acquire → `sendDailyFixtureReport` → resolve). `runDailyBatch` is deleted (2026-10-25): the report path is the only writer of the day's board.
- `packages/storage/src/GBrainAdapter.ts` → persistence (`.tmp/gbrain/`)

## Steps

### 1. Populate today's fixture list
Write today's fixtures to `.tmp/fixtures/today.txt`. Sources:
- Manual entry (recommended for small batches)
- `tools/fetch_fixtures.py` (when implemented) → calls api-football or football-data.org

### 2. Run the batch
**Scheduled (cron):** The worker runs the daily chain at **06:00 WAT**, the batch
fallback at **06:10 WAT**, and the confirmation heartbeats at **09:00 and 11:00
WAT** when `node dist/index.js` is running (see the control-flow table above for
the full chain). The chain acquires the card, then the fixture report writes and
sends the day's ONE HTML document; the candidates flow runs after it.

**Manual one-shot:**
```bash
pnpm --filter @oracle/worker build
node apps/worker/dist/index.js --run-now
```

### 3. Verify output
- Report written to `.tmp/reports/oracle-top39-bets-YYYY-MM-DD.html` — open in any browser
- Analysis records appended to `.tmp/gbrain/` (GBrainAdapter persistent store)
- Console shows `Batch done — N ok / M errors / K actionable`

### 4. On errors
- Per-fixture errors are logged but do not abort the batch
- The error reason is shown in the report as a red error card
- Common causes: missing odds data (oddsAvailable: false), network timeout
- Fix: check `.env` API keys, verify fixture name spelling, re-run with corrected input

## Edge cases
- **No fixture file**: Worker logs a warning and skips the batch run — does NOT throw
- **All no-odds fixtures**: Batch completes; all cards show `NO_ODDS` flag and `NO_BET`
- **Whitelist mode**: Pass `marketWhitelist: ['Goals O/U']` to `runBatch` to restrict scoring to specific market categories
- **Empty fixture list**: `parseFixtureList` returns `[]`; `runBatch` returns a valid `BatchResult` with 0 jobs

## Post-match resolution
Scheduled at **10:00 WAT** (`resolve-yesterday`), or one-shot:
```bash
node apps/worker/dist/index.js --run-resolve
```
Resolution fetches actual results, writes resolution records, and (PR-7) settles each resolved pick into the calibration ledger — active whenever `ORACLE_CALIBRATION_LEDGER` is `shadow` or `on` (default **on since the 2026-10-01 flip-on**). See `workflows/markets_v3.md` for the calibration flag semantics and `workflows/skillopt.md` for the full loop.
