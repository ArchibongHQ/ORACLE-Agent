# Golden days 2026-10-02 / 03 / 04 settled on real results

Measured on outcomes, not EV. Small N throughout (5 to 39 rows per cell): a first look, not a verdict.

## Headline

- 137 of 138 board rows (7 boards) are settled. The one exception is TS 10-02 Vikingur v Thor/KA, a 2nd-half market: no source has a half-time score for it.
- **Python money board (banker + value): 37 decisive rows, 28W-9L, 3 pushes, 75.7% hit, -2.16u flat, ROI -5.8%.** Mean shipped probability 80.4% vs 75.7% realised (break-even 1/odds 79.2%). Banker 10W-2L-2P (ROI -0.2%), value 18W-7L-1P (ROI -8.6%).
- **TS delivered boards: 89 decisive rows, 64W-25L, 71.9% hit, -5.82u, ROI -6.5%.** Mean shipped probability 80.5% vs 71.9% realised. TS 10-04 (12 value rows at avg odds 1.79) was 6W-6L, -1.99u.
- Neither engine has a positive flat-stake ROI on these 3 days. Python is closer to calibrated (probability gap -4.7pt vs -8.6pt) with a smaller loss per bet, on N=37 vs N=89 and mostly different fixtures (7 fixtures overlap). Weak signal, not a ranking: one extra loss at 1.2 odds moves a 12-row cell by about 8 points of ROI.

## Table: W-L(-P), hit rate over decisive rows, flat 1u units, ROI

ROI = units / settled non-push rows. Flat 1u per row (what `tools/settle_daily.py` computes), not the engine's `stakePct`. Row count per cell = W+L+P (+ unsettled where shown).

| Engine / track | 10-02 | 10-03 | 10-04 | All 3 days |
|---|---|---|---|---|
| Python banker | 3W-0L (100%) +0.54u +18.0% | 2W-0L (100%) +0.45u +22.5% | 5W-2L-2P (71%) -1.01u -14.4% | 10W-2L-2P (83%) -0.02u -0.2% |
| Python value | 1W-2L (33%) -1.70u -56.7% | 3W-0L (100%) +0.78u +26.0% | 14W-5L-1P (74%) -1.22u -6.4% | 18W-7L-1P (72%) -2.14u -8.6% |
| **Python money (banker+value)** | 4W-2L (67%) -1.16u -19.3% | 5W-0L (100%) +1.23u +24.6% | 19W-7L-3P (73%) -2.23u -8.6% | 28W-9L-3P (76%) -2.16u -5.8% |
| Python Supported (0% stake, separate bucket) | 1W-0L +0.40u | 0W-1L -1.00u | 4W-1L +0.35u | 5W-2L (71%) -0.25u -3.6% |
| TS legacy (no `track` field) | 31W-7L (82%) +1.42u +3.7% [1 unsettled] | 27W-12L (69%) -5.25u -13.5% | - | 58W-19L (75%) -3.83u -5.0% |
| TS value (10-04 board) | - | - | 6W-6L (50%) -1.99u -16.6% | 6W-6L (50%) -1.99u -16.6% |
| **TS delivered, all rows** | 31W-7L (82%) +1.42u +3.7% [1 unsettled] | 27W-12L (69%) -5.25u -13.5% | 6W-6L (50%) -1.99u -16.6% | 64W-25L (72%) -5.82u -6.5% |

Boards: Python 10-02 = 6 money + 1 Supported rows, 10-03 = 5 + 1, 10-04 = 29 + 5. TS = 39, 39, 12 rows. The three days are not independent samples (same leagues, Over 1.5 / DC dominated).

Slip-level (all legs must win, from `settle_slip`): Python 10-03 full-board 5/5 W (+1.97u) and goals-only W (+0.98u); Python 10-02 and 10-04 full-board and goals-only slips lost; TS 10-04 full-board, goals-only and acca-builder lost. See `slips` in `settled_rows_2026-10.json`.

## Which boards were settled

| Board | Source file | Rows | Settled |
|---|---|---|---|
| TS 10-02 | `.tmp/top39_final_2026-10-02.json` (main checkout, generatedAt 08:57Z) | 39 | 38 |
| TS 10-03 | `.tmp/top39_final_2026-10-03.json.prev` (09:55 local morning board) | 39 | 39 |
| TS 10-04 | `docs/evidence/golden/2026-10-04/ts_board_2026-10-04.json` (delivered 10:02Z) | 12 | 12 |
| Python 10-02/03/04 | `.tmp/replay/<date>/top39_final_<date>.json` (engine=python, frozen-clock replay) | 7 / 6 / 34 | all |

Extra: the 19:18Z 10-03 re-run (`.tmp/top39_final_2026-10-03.json`, 1 row, Internacional Limeira v Brusque "Away or Over 2.5" @1.72) settles W, +0.72u. It is left out of the TS aggregate: it is a late partial re-run. Caveat: I picked `.json.prev` as "the delivered 10-03 board" from file times only; no committed artifact proves which file reached Telegram.

## Result sources (each row in the results files carries its source)

130 unique fixtures across the 7 boards.

1. **Sportradar gismo `match_info`** (`https://stats.fn.sportradar.com/sportybet/en/Etc:UTC/gismo/match_info/<id>`), 108 fixtures. Status `Ended`/`AET`, `result` + `periods.ft`/`p1`. This is the feed SportyBet's markets are built on. Fetched 2026-10-05 01:00-01:10Z; two late 10-04 matches (Guastatoya v Aurora, Bucaramanga v Junior) were still in the 2nd half at first fetch and were re-fetched once `Ended`.
2. **ESPN `soccer/all` scoreboard cross-check**: 22 of the 130 fixtures appear on ESPN, **22/22 agree** with Sportradar on the full-time score. The other 108 Sportradar scores have no second structured source.
3. **Google AI Mode** (`tools/scrape_google_ai.py`, CLAUDE.md rule 6), 22 fixtures where Sportradar shows `Ended` but a null result (no scout coverage). Accepted only when two independent queries agree on the FT score and cite result pages (Flashscore, Sofascore, Kicker, BBC, Futbol24, local press). One exception, lower confidence: Dinamo Vologda v Dinamo St Petersburg 0-3, a single answer citing a Sportbox headline (a Python Supported row). Rows are tagged `google-ai-mode (n-query)` with a `cited` list.
4. Not used: `.tmp/settlement/settle_2026-10-02.json` and `tools/testdata/results/recorded_2026-10-02_golden.results.json` hold SYNTHETIC scores. They were not touched.

Sensitivity: 23 board rows depend on the AI-mode scores. Excluding them, TS is 51W-21L (70.8%, ROI -8.4%) and Python money is 26W-8L-2P (76.5%, ROI -4.4%). Conclusions do not change.

Half-time scores are missing for 22 fixtures; only one carried a half-scoped row (the unsettled Vikingur row).

Grading is `tools/settlement/grading.py` (whole/half/quarter AH and totals; `Over 2.0` at exactly 2 goals, `AH +1.0` losing by one, and DNB on a draw are pushes). Mindil Aces v Darwin Olympic (10-03, TS "2nd Half DC Home or Away" @1.31) was a play-off final that went to extra time (5-2 AET per LiveScore/Sofascore via AI Mode); it is graded on the 90-minute score 1-1 (HT 0-0), a loss. If the book settled on the ET score the row would differ.

## Files

- `docs/evidence/golden/2026-10-02/results_2026-10-02.json` (new); `.../2026-10-03/results_2026-10-03.json` and `.../2026-10-04/results_2026-10-04.json` (replace the earlier `results: null` stubs). Same `{date, results:[{event_id, home, away, home_goals, away_goals, home_goals_ht, away_goals_ht, source, matched_by}]}` shape `tools/settle_daily.py --recorded-results` reads, plus provenance fields.
- `docs/evidence/golden/settled_rows_2026-10.json`: all 138 settled rows, the summary table, slip results.
- Reproduce one day: `python tools/settle_daily.py --date 2026-10-04 --board .tmp/replay/2026-10-04/top39_final_2026-10-04.json --recorded-results docs/evidence/golden/2026-10-04/results_2026-10-04.json --out <scratch>.json`. `--ledger-out` was never passed; the live ledger `tools/oracle_audit/oracle_settlement.json` was not written.

## Defects and caveats

1. **`tools/settle_daily.py` pair-key fallback never hits.** `resolve_results` files eventId-less targets under `"p:<pair>"`, but `settle_payload` looks them up as `"<pair>"` (no `p:` prefix), so a board row without `eventId` stays unsettled even when a result exists. TS boards for 10-02 and 10-04 have no `eventId`; I injected ids from the day's sidecar (home, away, kickoff date) into scratch copies and did not edit `settle_daily.py`. One-line fix, owner call.
2. TS 10-02 and 10-03 rows have no `track` (legacy tiers A/B/C): no banker/value split exists for them.
3. Not like-for-like. TS boards are 39 rows of mostly 2nd-half DC / DC12 / FH Over 0.5 at about 1.25 odds (10-02, 10-03) and 12 combo / goal-bound rows at about 1.8 (10-04). Python boards are 6 to 34 rows, mostly Over 1.5 and AH. The Python replay used a frozen clock (09:05Z on 10-04), so it saw fixtures TS had already skipped.
4. Python boards are post-hoc replays tuned with these days in view (golden acceptance), so treat the Python numbers as in-sample and TS as the only out-of-sample column.
5. Pushes are excluded from hit rate and the ROI denominator; counting them as stakes gives Python money ROI -5.4% on 40 rows.
