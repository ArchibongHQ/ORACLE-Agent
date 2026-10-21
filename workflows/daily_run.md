# SOP: Daily Batch Run

## Objective
Run ORACLE's analysis engine against today's fixtures, produce a self-contained HTML report, and persist analysis records for post-match scoring.

## Current daily run — allowed-markets method (METHOD_VERSION 2026-10-15.1)

The picks come from the green-flag-first method restricted to an allowed-market list (spec: `docs/method/ORACLE_METHOD.md` §23; numbers: `contract/method_params.json`). Only 17 market families are analysed and picked (Over 1.5, Asian Over 2, Over 2.5, Asian Over 3, Under 3.5, Under 4.5, Home/Away Over 0.5, Home/Away Over 1.5, Home/Away or Over 2.5, Both Halves Under 1.5 No, BTTS/GG, and total, home and away Corners Over). Plain English: every match is analysed, and each gets the allowed market that the most independent data sources back and that passes its own checklist, or a NO BET with a reason. There are no odds gates. Over 1.5, Home Over 0.5 and Away Over 0.5 are picked only when their analysed price is above 1.25. Zero picks is a valid day. Never add picks to reach a slip's maximum.

Steps (run in order; each step's output is the next step's input):
1. **Acquire the data** (00:00 WAT, job `daily-run@00:00-WAT`). Builds the day's sidecar: one JSON file with every match's odds and stats (`sportybet_sidecar_<date>.json`). The same chain first refreshes the enrichments the analysis reads — the stats gap-fill (`tools/gapfill_daily.py`) and the FotMob live-xG prior (`acquire_daily.py --live-xg-refresh`) — then runs the scrape, the market-catalog diff, and the fixture report. The unified batch fires the moment the scrape lands (`onScrapeComplete`), so the analysis overlaps the rest of the chain. A 09:30 WAT heartbeat then confirms the night produced today's card and, only if it did not (machine off, daemon dead across midnight), re-runs the whole chain.
2. **Run the engine.** `python -m tools.oracle_engine run --date <date> --sidecar <sidecar> --now <ISO time> --out <dir> --analyst off`. `--now` pins the clock; a match kicking off 25 minutes or less after it is not analysed. Output: `<dir>/method_<date>.json`.
3. **Verify.** `python -m tools.oracle_verify --slate <dir>/method_<date>.json --sidecar <sidecar> --now <ISO time> --profile normative --out <dir>/verify_<date>.json`. The independent verifier re-derives every pick from the raw sidecar. The final line must read `ALL CHECKS PASS`.
4. **Handle a verifier disagreement.** If at most 25% of picks disagree between the two engines, the disagreeing picks are dropped, the slips refilled, and an alert sent. If more than 25% disagree, the picks that pass the safety checks ship labelled `ENGINE_MISMATCH`, and an alert is sent.
4a. **Make the stake plan for singles.** `python -m tools.staking.plan --method <dir>/method_<date>.json --out .tmp/staking/stakes_<date>.json`. Plain English: the 39-leg slips are long shots, so the real value is in single STRONG picks. The tool puts a small flat stake (`staking.flat_pct`, 0.5% of the bankroll in `ORACLE_BANKROLL`, default 100 units) on each STRONG single whose `ev_gate` is 0 or more. A SUPPORTED pick gets 0. At most 3 full stakes per league per day (extra ones are halved) and at most 8% of the bankroll per day (best-ranked picks first). Quarter-Kelly stakes on the Benter gate probability `c` switch on by themselves ONLY when `contract/method_state.json` holds a Benter fit with n of at least `benter.outcomes_min_n` AND the learning panel shows Brier skill above 0 over at least 300 settled picks (`.tmp/learning/outcomes.jsonl`); until then the plan stays flat. All thresholds live in the `staking` group of `contract/method_params.json`. The renderer (step 5) reads `stakes_<date>.json` (beside the slate, in a `staking/` folder next to it, or in `.tmp/staking/`; or `--stakes <path>`) and shows the "Stake plan for singles" section; with no file the section says "not generated". The seven slips stay as optional tickets, labelled "optional – long shot". A missing plan never blocks the report.
5. **Render the HTML report.** `packages/runtime/scripts/render_top39_html.py` hands off to `render_directive.py` automatically when the slate is directive (or when `--method <dir>/method_<date>.json` is passed). The page has: the seven slips in order (Elite / Bankers, Top best 39, BTTS/GG, Goals, Corners, Morning kickoffs, Evening kickoffs); a filterable, sortable picks table; a card per pick (each data family's probability against fair, gates with their numbers, expected goals and top-3 scorelines, de-bias offset, data quality, the bound SportyBet market, the verifier verdict); a calibration panel; a NO BET census showing why the closest candidate failed; a self-audit checklist (computed, not typed); a verifier panel; and a glossary. It reads `verify_<date>.json` and `booking_<date>.json` beside the slate when present. Each fixture's self-audit (odds, fair price, edge, tier, restriction) is recomputed before the slate is written; a failure becomes NO BET `AUDIT_FAIL(<check>)`. **Still in progress:** if the Python engine fails, the day should ship a NO-BET card plus an alert with no TS fallback (runtime wiring not yet finished).
6. **Book.** Immediately before booking, `packages/runtime/src/reprice.ts` re-fetches each leg's live odds. There is no price check. A leg books at whatever live price SportyBet shows, and is dropped only for non-price reasons: kickoff under 10 minutes away, market not offered, suspended or unmappable, or wrong market bound. A leg whose live price cannot be fetched is kept. Dropped legs are replaced from the ranked list, up to 8 rounds.
7. **Settle the next day.** `python tools/settle_daily.py --method <dir>/method_<date>.json --recorded-results <results.json> [--dry-run] [--out report.json] [--ledger-out ledger.json] [--history-ledger old.json]`. `--dry-run` prints without writing. The tally panel shows:
   - **Brier score and log-loss** of ORACLE's probability against the de-vigged market price. Brier skill above 0 means ORACLE beat the market.
   - **Claimed vs realised edge** (the edge we promised against the edge the results delivered).
   - **Per-family hit rates.** Shown as "too few" below 20 settled bets. Weights are never auto-adjusted below 50.
   - **Per-slip results**, and one caption line.
   Win Either Half is graded as "the side outscores the opponent in the 1st or the 2nd half".

8. **Check the learning loop** (daily, after the 10:20 WAT learning job). `python tools/learning_health_check.py [--root <live checkout>] [--date <yesterday>] [--json]`. Read-only, no network, no Telegram. It checks: closing prices exist for at least 80% of yesterday's analysed fixtures that kicked off; `.tmp/learning/outcomes.jsonl` has rows for at least 80% of the finished ones (with row counts per market class); `contract/method_state.json` presence, age and each class's n against `recalibration.outcomes_min_n`; the latest CLV mean, % beating the close and Brier skill (CLV outside -30%..+30% or Brier skill outside -0.5..+0.5 is flagged suspicious); the `learning-loop@10:20-WAT` and `closing-odds-sweep` lines in the worker log; and the age of `.tmp/fixtures/sportybet_today.json`. It writes `.tmp/health/learning_<date>.json` (`{date, status: OK|WARN|FAIL, checks: [{name, status, detail, suggested_fix}]}`) and prints a short plain-English summary. Exit code 0 = OK, 1 = WARN, 2 = FAIL. `--out-dir` moves the file, `--no-write` skips it. A FAIL means the model has stopped learning and needs a person.

Rollback to the legacy TS path: set `ORACLE_SELECTION_MODE=legacy`. Sections below this one that mention the "All-markets v3" flow and the TS batch are the legacy path, kept for reference.

## All-markets v3 engine + v4 upgrade (2026-07-02+, v4 2026-07-04+)
Candidate generation runs through the deterministic all-markets v3 engine by default (`ORACLE_MARKETS_V3=on`) instead of the legacy `scanMarkets` cascade. The v4 upgrade (PRs #39–#44 + PR-7/PR-8) added the HFA λ term, v4 gates/completeness, slate pre-filter, Outputs A–D, R10 cross-check, corners/cards, the calibration feedback loop, and LLM posture A (demote draft cascade + arbiter top-N only) — see `workflows/markets_v3.md` for the full spec-to-code map, all env flags, and per-PR rollback.

## Daily control flow (WAT cron, source of truth = `apps/worker/src/index.ts`)
All jobs are pinned to explicit WAT (`WAT_TZ`). If the box was off at a slot, `checkHeartbeatFreshness` fires the missed acquire/unified-batch jobs on daemon restart.

**2026-07-10 cron merge:** the former 09:35 `daily-batch` and 09:40 `goals-batch` cron slots are now ONE `unified-batch` job at 09:35 WAT — `runDailyBatch` then `runGoalsBatch`, sequential, in the same job. This isn't just a schedule tidy-up: the goals pipeline's cross-batch veto (`goalsV3Pipeline.ts`'s `loadTodaysCompletedLegs`) reads the RunManifests `runDailyBatch` just wrote, so daily must complete before goals starts. Five minutes of clock separation used to satisfy that by coincidence, not by guarantee; running them in one job makes the ordering structural.

| Time (WAT) | Job | What |
|---|---|---|
| 02:00 | `fotmob-xg-refresh` | (PR-7) `acquire_daily.py --live-xg-refresh` → FotMob live-xG + `build_xg_table.py` rebuild (rolling xG prior, fills obscure-league gaps) when `ORACLE_FETCH_LIVE_XG=on` (default). Reads the on-disk sidecar for team names — no live scrape, no lake write. Standalone/off-peak by design: its Playwright browser-page swarm never stacks with the 09:30 job's own. |
| 09:30 | `acquire-daily` | `acquire_daily.py` → Parquet lake + JSON sidecar; news-intel enrichment; sends the fixture spreadsheet (xlsx) report to Telegram. Also runs `fetch_injuries.py` when `ORACLE_FETCH_INJURIES=on`, and `fetch_squad_availability.py` when `ORACLE_FETCH_SQUAD_AVAILABILITY=on`. |
| 09:35 | `unified-batch` | `runUnifiedBatchOnce` → **oracle-bet-candidates** deterministic flow (allowed-market directive board + the seven slips — the legacy `runDailyBatch` + `runGoalsBatch` analysis sequence is retired from the daily scheduler and remains only via manual `--run-now` / `--run-goals-now` one-shots). The ONE daily HTML report document is rendered **and** sent by the fixture-report chain (`sendDailyFixtureReport` → `runTop39Pipeline`) per the SINGLE-DELIVERY LAW; goals workbooks stay disk-only; picks TEXT is suppressed unless `ORACLE_ALLOW_PICKS_TEXT=on`. Calibration read side runs here (stamps `state.ledger` when `ORACLE_CALIBRATION_LEDGER=on`). |
| 10:00 | `resolve-yesterday` | `resolveDay` → fetch yesterday's results, write resolution records, **settle picks into the calibration ledger** (PR-7, shadow+on) + surface hit-rate/Brier/ECE/CLV metrics. |
| 10:00 / 12:00 / 13:00 | punt prompts | Named-slip counter-booking prompts (independent job). |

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
- `apps/worker/src/index.ts` → `runDailyBatch` (called by cron or `--run-now`)
- `packages/storage/src/GBrainAdapter.ts` → persistence (`.tmp/gbrain/`)

## Steps

### 1. Populate today's fixture list
Write today's fixtures to `.tmp/fixtures/today.txt`. Sources:
- Manual entry (recommended for small batches)
- `tools/fetch_fixtures.py` (when implemented) → calls api-football or football-data.org

### 2. Run the batch
**Scheduled (cron):** The worker runs the daily chain at **00:00 WAT**, the batch
fallback at **00:05 WAT**, and the confirmation heartbeat at **09:30 WAT** when
`node dist/index.js` is running (see the control-flow table above for the full
chain) — the main all-markets daily batch, then the goals discovery funnel over
the full SportyBet pool, sequentially in the same job (merged 2026-07-10;
previously two adjacent cron slots at 09:35/09:40, and before 2026-10-21 the
whole sequence started at 09:30).

**Manual one-shot:**
```bash
pnpm --filter @oracle/worker build
node apps/worker/dist/index.js --run-now
```

### 3. Verify output
- Report written to `.tmp/reports/oracle-YYYY-MM-DD.html` — open in any browser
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
