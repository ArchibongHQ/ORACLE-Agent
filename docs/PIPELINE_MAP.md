# PIPELINE MAP (v2 Phase 0 — verified 2026-09-30)

## 1. Repository topology

- Repo A: `C:\Users\HP PC\Documents\ORACLE` (own git repo, branch main).
  Legacy Python engine: `scripts/oracle_goals_*.py`, `scripts/oracle_indep_*.py`.
- Repo B: `C:\Users\HP PC\Documents\ORACLE\ORACLE Agent` (this repo, branch main).
  Live monorepo: `apps/`, `packages/`, `tools/`, `workflows/`, `docs/`, `.claude/`.
- Repo A sees Repo B as untracked nested directory (`?? "ORACLE Agent/"`).

## 2. Daily documents

| Document | Producer | Path |
|---|---|---|
| Top-39 board | `top39Pipeline.ts` + `render_top39_html.py` | `.tmp/reports/oracle-top39-bets-{date}.html` |
| Fixtures-markets | `fixtureWorkbook.ts` | `.tmp/reports/oracle-fixtures-markets-{date}.html` |

**`CANONICAL DOCUMENT (D1): oracle-top39-bets (owner decision 2026-09-30)`**
Approved design: `C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-30.html`
(owner stated ~7.85MB; measured on disk 2026-09-30: 3,982,059 B,
sha256 `88acacb6d5a7d5751cf18bc53674a39fb88c4a31cf1a275df205647f2f055a98`).
Pipeline copy `.tmp/reports/oracle-top39-bets-2026-09-30.html`: 3,913,110 B,
sha256 `862256D1F830DECC5864894EE41B41BD413DF05E97542FF2DFFB8CB5F61D65DA`
(design drift vs approved — renderer must reproduce the approved design).

Recorded 2026-09-30:
- `oracle-top39-bets-2026-09-30.html`: 3,913,110 B,
  sha256 `862256D1F830DECC5864894EE41B41BD413DF05E97542FF2DFFB8CB5F61D65DA`
- `oracle-fixtures-markets-2026-09-30.html`: 3,876,011 B,
  sha256 `CA0B72F20599DEAA1DC886BFF644AFFB419ABC747AB05E0C166D88F54D730676`

## 3. Size numbers (F-01)

- Telegram `sendDocument` cap: **50 MB**.
- Telegram `sendDocument` **caption** cap: **1024 characters**.
- HTML split budget (`TELEGRAM_HTML_BUDGET_BYTES`): **50 MB** ([2026-10-03]
  owner ruling: the allowance IS the cap; was 45 MB with headroom).
  Anything still over 50 MB after the `<details>`-boundary split is gzipped
  by the sender (`gzipOversizePart` / worker fallback), never skipped.
- HTML **design** budget (2026-10-02 owner ruling R3/§5 R2 of the overhaul plan):
  **≤ 6 MB**, asserted in `tools/test_golden_acceptance.py`. The 2026-10-02 report
  was 16–20 MB because every fixture's full catalogue was embedded twice.
  **Status: the 50 MB build gate ([2026-10-03] owner ruling; was 8 MB — the 8 MB
  gate is what left the 2026-10-03 14.4 MB card on disk with a stale QC file)
  passes; the 6 MB design target is still missed and is reported as a target
  miss rather than redefined into a pass.** What was removed was duplicate data; the residual is the per-fixture
  stats and evaluated-markets rendering, which is reader-facing.
- **Typed odds must survive the sidecar boundary as NUMBERS.** `sportybet`
  returns prices as JSON strings and the scraper stores them verbatim, so any
  consumer must coerce at the boundary. When this was missed, every de-vig
  branch in the engine silently fell back to the raw implied probability and
  25 of 27 shipped rows priced their edge against `1/odds`. See
  `oracleBetMarketSlate.ts`'s `num()` and handoff §0a.

- **The de-vig partner is the OTHER SIDE OF THE SAME MARKET.** Two rules that
  look interchangeable and are not:
  - *Two-way pair:* `over25`↔`under25`, `dnb_home`↔`dnb_away`,
    `ah_home_plus05`↔`ah_away_minus05`. The canonical table is
    `CATALOGUE_COMPLEMENT`; reuse it, never hand-pair.
  - *Double-counting trio:* the DC trio (1X/12/X2) sums to **2**, not 1, because
    each outcome is covered twice. Its booksum is `Σinv/2`, so the fair is
    `2·invᵢ/Σinv` and the margin is `Σinv/2 − 1` — **not** `(Σinv−1)/2`, which
    halves the overround and reported a real 6.8% margin as 56.8%.
  Getting this wrong is silent and looks like an ordinary de-vig. The tell is a
  margin far outside the book's real range; cross-check any two-way fair against
  a *different market expressing the same claim* (AH Home +0.5 must agree with
  DC 1X), which is how both bugs were caught.
- xlsx budget: 1.8 MB (vestigial; spreadsheets no longer sent).
- "59 MB" in three files was the REJECTED FILE SIZE on 2026-08-22, not the limit.

## 3b. Board + booking invariants (2026-10-02 owner rulings)

| ID | Rule | Where it lives |
|---|---|---|
| R1 | **39 is a MAXIMUM** daily picks. Never force or pad; fewer is allowed and 0 is allowed (NO-BET day). [Re-verified 2026-10-21: the three constants are `39`; the two paths below gained a `marketsV3/` segment since this row was written, and two line numbers had drifted — corrected here.] | `BOARD_MAX_PICKS` (top39Pipeline.ts:1491), `SLATE_CEILING` (`packages/engine/src/marketsV3/outputs.ts:238`), `S4_BOARD_CEILING` (`packages/engine/src/marketsV3/selectionV3.ts:807`) — all three are `39` |
| R2 | **One code per shipped slip, and no code that is not a method slip.** The 2026-10-02 ruling fixed *exactly 4* codes: Full Board (≤39), Goals Only, DC Only (full-time 1X/12/X2), ACCA Builder (top 5 by EV); singles and the two 4-leg builders were deleted. **Amended by §23.5/§23.13** (`METHOD_VERSION 2026-10-15.1`, live in `directive` mode): the delivery now carries the eleven §23 slips — `ELITE_BANKERS`, `TOP39`, `BTTS_GG`, `GOALS_ONLY`, `CORNERS_OVER`, `MORNING_KO`, `EVENING_KO` — plus the themed `HALVES`, `DEFENCE`, `RESULTS`, `SPECIALS`. **Amended again 2026-10-21 (owner ruling: every category that produced legs must book).** The count is a *maximum, not a quota* — a slip books a code exactly when it produced at least one bookable leg, and **all eleven kinds now book**: `slips.booked` is `true` for `HALVES`, `DEFENCE`, `RESULTS` and `SPECIALS` exactly as it is for the seven core slips (contract/method_params.json:465-468). `XG_BACKED` (the twelfth kind) is **label-only**: drawn on the board and never issued, `slips.booked.XG_BACKED: false` (contract/method_params.json:469) and `slips.display_only.kinds` holds exactly one member, `["XG_BACKED"]` (contract/method_params.json:471-475; `SLIP_KINDS_DISPLAY` slipPolicy.ts:421, `isDisplayKind` slipPolicy.ts:477, refusal + `displayOnly: true` at top39Pipeline.ts:1149-1157). The verifier does **not** check a display kind's leg parity (`SLIP_DISPLAY_ONLY(...)`, checks7.py:395): a slip that can never book cannot mis-ship money, so a membership disagreement about `XG_BACKED` is noise, not a defect — that check is deliberately **unverified**, not merely skipped. [Superseded, kept as history: until the 2026-10-21 evening commit the four themed slips carried `book_by_default: false`, and the day's card shipped 6 of 12 codes — HALVES had 6 planned legs, `results` 5, and `.tmp/booking_2026-10-21.json` records `HALVES … error: the method sets book_by_default to false`. That artifact is the pre-fix measurement; it is not the current state, and no live booking run has happened since the flip.] `DEFENCE` booking depends on it holding a *non-Under* leg: every leg it produced on 2026-10-21 was an Under, and the Under → AH pivot is retired in directive mode (`fire_pivot = False`, candidates.py:765), so it books nothing until that pivot is re-enabled — an empty slip, not a swallowed one. A slip with no bookable leg states "no qualifying legs today" and books no code; two slips whose legs are identical share one SportyBet share code (the booker dedupes). | `slipPolicy.ts` `buildBookingCodes`, `SLIP_KINDS_SEVEN`, `SLIP_KINDS_THEMED`, `SLIP_KINDS_DISPLAY`; `contract/method_params.json` `slips.booked` / `slips.display_only` |
| R3 | **Every booked code appears in the Telegram caption** beside the HTML, plus the data-health line. Caption ≤ 1024 chars. | `deliveryCaption.ts`, `apps/worker/src/captionCodes.ts` |
| R4 | Unders never ship, but an Under signal **pivots to the full AH ladder (−1.5…+1.5, only lines actually offered)** for the side favoured by BOTH the green-flag tally and the 10-component strength score (disagreement → no pivot). Each rung is priced P(win \| no push) with the exact push fraction (`EV = p_win·(odds−1) − p_loss`; quarter lines split stake half/half). **Status 2026-10-21: the pool-level pivot is OFF in directive mode** (`fire_pivot = False`, `tools/oracle_engine/candidates.py:765`; census `pivotLegs: 0`), so today this rule ships *no Unders* and *no pivot rungs* — which is why `DEFENCE` produces nothing (R2). Re-enabling it is the DEFENCE fix, and it is a selection-logic change, so it lands under `docs/PROMOTION_CHECKLIST.md`. | `selectionV3.ts` (S3), `tools/oracle_engine/pivot.py` (R4 AMENDED 2026-10-03), `tools/oracle_engine/directive_slips.py:425-441` (DEFENCE's rungs gated on an Under signal) |
| R5 | Low-variance markets are **eligible with explicit parameters** (Value / Banker tracks), not blocked by five fixed filters. | `selectionV3.ts` (S1) |

Measured with `pnpm replay:golden` against the frozen 2026-10-02 sidecar; scored
by `tools/test_golden_acceptance.py`.

**Engine selection (P8, 2026-10-04; default `python` since #161, 2026-10-05) — `ORACLE_ENGINE=ts|shadow|python` like so.**
[Corrected 2026-10-21: **`ts` and `shadow` are retired** (D20a). The code is explicit —
`packages/runtime/src/engineSlate.ts:42-45`: "`python` The only deciding engine. `ts, shadow`
RETIRED (D20a). Still readable from `ORACLE_ENGINE` for back-compat; each logs a deprecation
warning and behaves exactly like `python`. `tsRun` is accepted for call compatibility and NEVER
called" (`:1172` logs `[engine][DEPRECATED] ORACLE_ENGINE=… is retired (D20a)`). The three bullets
below are kept as the pre-D20a record and the `shadow`-as-default bullet is **superseded**;
where they disagree with `engineSlate.ts`, the code is right.]
`runTop39Pipeline` gets its slate through `runEngineSlate` (`packages/runtime/src/engineSlate.ts`).
- `ts`: TS engine only, no Python spawn (the golden replay pins this for itself).
- `shadow` (default): TS decides the board; `python -m tools.oracle_engine run` runs beside it and the comparison is written to `.tmp/oracle_engine/shadow_diff_{date}.json`. The shipped board is the TS board, unchanged. `ORACLE_ENGINE_TIMEOUT_MS` bounds the wait (default 5 min; 15 min in `python`).
- `python`: the Python engine decides; any failure ships the TS board stamped `engineFallback:"ts"` + `engineFallbackCause`. TS still owns webGate, harness, kickoff gate, slips, governance, delivery, booking and caption.
- Retired: `applyPythonBoardAgreement` and the pre-slate reorder merge. `ORACLE_PYTHON_ENGINE=on` now maps to `shadow`.
- The web `/picks/` page, the fixtures-markets HTML table, the worker caption summary and the unified-batch candidates writer are display-only and always use `ts` (`runDisplaySlate`); only the delivered board honours the flag.

## 4. Cron table (WAT, `apps/worker/src/index.ts`)

[2026-10-21 owner ruling, **amended the same evening**] The daily match resumption runs
at **00:05 WAT** — one dependency-ordered chain (enrichments → scrape → analysis → HTML),
the unified-batch fallback follows at **00:10**, and the day is confirmed by **two**
heartbeats (09:00 and 09:30 WAT) that re-run the full batch only when it did not run.
[Superseded, kept as history: the first 2026-10-21 ruling said **00:00 WAT** with a single
09:30 heartbeat and a 00:05 batch fallback; the second ruling moved the chain off the
midnight boundary because the overnight feed is still settling at 00:00 and the lake writer
used to race the acquisition across the date rollover (`apps/worker/src/index.ts:320-326`).]

| Time | Job |
|---|---|
| 00:05 | daily-run (`runDailyChain`: stats-gapfill → live-xG → acquire → catalog diff → fixture report; the unified batch fires on `onScrapeComplete`) — `cron.schedule("5 0 * * *")`, index.ts:1078 |
| 00:10 | main batch fallback (`runUnifiedBatchOnce` + fixture report) — no-op when the scrape already triggered it (`"10 0 * * *"`, index.ts:1092-1101) |
| 00:35 | catalog diff (belt-and-braces; the chain already ran it) |
| 01:35 | daily-coverage watchdog threshold (`ACQUIRE_SLOT_MINUTES` 5 + `WATCHDOG_GRACE_MINUTES` 90, index.ts:326/338): past it, a missing or empty today-partition logs LOUDLY and re-fires acquisition through the lake gate. It polls `*/20` (index.ts:1183-1188), so the first tick that can observe 01:35 is **01:40** — 01:35 is when the miss becomes decidable, not when it is logged |
| 09:00 | **early heartbeat** (`runDailyHeartbeat`): same idempotent verdict as 09:30, starts the catch-up half an hour earlier (`"0 9 * * *"`, index.ts:1118) |
| 09:30 | **heartbeat** (`runDailyHeartbeat`): logs gapfill/xg/scrape/analysis/report state; on a miss alerts and re-runs the whole chain — the final word (`"30 9 * * *"`, index.ts:1108) |
| 10:00 | resolve yesterday; calibration recompute 10:05; punt prompt (single) |
| hourly / 10min / 5min | heartbeat freshness / bot heartbeat / closing-odds sweep |
| Sat 04:00 / Sun 03:00 | Kaggle refresh (now downloads the datasets first) / GBM revalidation |

## 5. Known-broken list

- F-01: "59 MB cap" myth in 3 files (doc-only fix).
- F-02: bot has own Telegram transport, bypasses `@oracle/notify`.
- F-03: documents have no dedupe; text dedupe 10-min in-memory.
- F-04: gate heartbeat file never written (gate permanently false).
- F-05: skill xG claim true for gismo only.
- F-06: FotMob ids free from `/api/data/matches`; venue split exists.
- F-07: xG low coverage = source coverage + browser transport.
- F-08: "matcher failure" framing wrong.
- F-09: STRONGLY bar is a conjunction (>85 AND >0.65).
- F-10: [2026-10-03, corrected] older plans carried a 50-pick ceiling. R1 fixes
  the board ceiling at 39 and forbids padding; `SLATE_CEILING` is now `39`.
- F-15: [2026-10-02, X20] superseded by the F-10 correction above, which states
  the current value instead of leaving a known-wrong number to be contradicted
  by the line beneath it.
- F-11: stale worktrees (6 pruned 2026-09-30; 2 retained with uncommitted work — see ledger).
- F-12: Repo A is a separate git repository.
- F-13: Top-5 by board position.
- F-14: heartbeat file unbounded.

## 6. Retained worktrees (uncommitted work — do not delete)

- `.claude/worktrees/agent-a52763a7c4a9ea450` (referee-cards-blend):
  M `packages/engine/src/batch/index.ts`, `packages/engine/src/index.ts`,
  `packages/engine/src/marketsV3/analyzeFixtureMarkets.ts`
- `.claude/worktrees/agent-ad490cd892c34d3a9` (league-comparison-averages):
  M `packages/runtime/src/dailyFixtureReport.ts`, `packages/runtime/src/fixtureWorkbook.ts`,
  ?? `packages/runtime/src/leagueComparisonAverages.ts`
