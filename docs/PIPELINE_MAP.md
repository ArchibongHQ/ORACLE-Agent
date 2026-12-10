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

**Every engine run prints a coverage line (2026-10-24).**
`tools/oracle_engine/run.py::market_coverage()` (`:1030`, called at `:922-923`)
prints one line per run and returns the same block in the run result under
`coverage` (`:935`); the line itself is `coverage_line`
(`tools/build_market_census.py`), shaped
`named N/M (P %) · unmodelled types N · ungradeable types N · dead types N/N ·
alias collisions N`. Run against the committed sample fixture it prints
`named 23/24 (95.8 %) · unmodelled types 3 · ungradeable types 0 · dead types
0/21 · alias collisions 4` (measured 2026-10-24). Its `dead types 0/21` and the
**216 dead** in the gates artefact below are both correct and are not comparable
numbers: the line reports the dead list *that census document carries* (the
sample carries none), while the artefact recomputes dead as every contract type
the sample never named (`tools/build_market_census.py:593`, `:688-690`). It reads
the **scrape** census, not the candidate census: the candidate census's
`uncomputableTotal` counts only legs that reached a directive before being
refused, so composing the line from candidates prints a flattering zero. Every
failure path prints `coverage: census unavailable (<reason>)` — in a clean
checkout with no `.tmp/market_census_<date>*.json` that is the line you get, not
a zero. A silently absent coverage line is the defect the function exists to end.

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
- **A nested ladder book is NOT a partition.** The cards book quotes
  `3+ 4+ 5+ 6+ 7+ 8+`, and every rung after the first is contained in the one
  above it, so `Σ(1/odds)` on the 2026-10-23 cards ladder runs **2.29–3.28**
  (`tools/oracle_engine/market_ladder.py:13-14`, measured again at 2.287–3.278 on
  the 2026-10-02 golden sidecar) rather than ~1.06. Normalising a 2.9-wide book
  down to 1 spreads it over the rungs and returns a number that is not
  `P(cards ≥ N)` for any N, while looking exactly as confident as a correct one.
  `market_ladder.detect_ladder` (`:206`) therefore classifies a book three ways:
  `partition` (`Σ1/o ≤ PARTITION_BOOKSUM_MAX` = **1.15**, `:80` — every 2-outcome
  book, the 3-way 1X2 and the DC trio keep the old path bit-for-bit),
  `cumulative` (over-rounds AND nests), or `unknown` (over-rounds with no nested
  family — deliberately unchanged, loudly classified for the census).
  `candidates.market_fair` delegates to `ladder_fair` for the `cumulative` case
  only (`:200-202`), so no ladder rung ever falls through to a two-way number.
- **A ladder identifies RATIOS, not probabilities — the absolute scale needs an
  anchor.** `fair_cumulative` (`:265`) returns
  `q_i = inv_i / Σ(inv_j for every rung j at or above i)` — the rung's share of
  the price still live once the count has reached it — tagged
  `marginSource: "ladder-cumulative"` (`:84`), and returns `None` (never a
  fallback number) on a non-monotone or gappy ladder. 2026-10-24 added
  `ladder_levels` (`:368`): it lifts the ratio-only reading to real level
  probabilities **only** when a two-way complement on the same level anchors the
  scale (`T_i = T_i+1 / (1 − q_i)` shallower, `T_i+1 = T_i · (1 − q_i)` deeper),
  returns `{levels, q, anchor, margin, marginSource: "ladder-anchored"}` (`:90`),
  and returns `None` when no anchor sits on a level the ladder carries, when the
  walk does not recover the anchor to 1e-9, or when the result is not a
  non-increasing distribution in `(0, 1]`. `ladder_fair` (`:434`) lifts its
  deepest-rung refusal only on an anchored ladder, so `marginSource` is what
  tells a reader whether a number is a probability or a share.
  **Measured status: the anchor path serves 0 rungs today.** The cards ladders
  (ids 800054/800063/800064/800065) are one-sided `N+` books with no Over/Under
  complement anywhere in the feed, and corners (id 166) is two-way *per line*, so
  it never forms a ladder (`tools/oracle_engine/test_ladder_anchor.py:19-25`).
  Card settlement still needs a model anchor — recorded, not implied.
- xlsx budget: 1.8 MB (vestigial; spreadsheets no longer sent).
- "59 MB" in three files was the REJECTED FILE SIZE on 2026-08-22, not the limit.

**Contract size — `contract/market_types.json` is authoritative, and it is
GENERATED.** **221** types (`count`, measured 2026-10-24; the `marketTypes`
array is the same 221), generated from
`packages/engine/src/marketsV3/marketTypes.ts` by
`packages/engine/test/marketTypesContract.test.ts` — "Do not hand-edit" is in the
file's own `note`. Do not carry this count in prose anywhere else; read the file.
The 2026-10-24 SOT/shots split took it **191 → 237**: **+22 `sot_*`** (SportyBet
id 900393, "Shots on TARGET", lines **3.5–13.5**) and **+24 `shots_*`** (id
900394, the real shots count, new lines **19.5–30.5**). Until then both ids
mapped into the single `shots_*` word, so a market could be graded against the
wrong count with nothing to catch it (`market_map.py:319-332`, `:497-502`).

**237 was an intermediate number, not the destination.** Two further moves landed
the same day: review D3 retired the 20 pre-split `shots_*` 4.5–13.5 types (the
on-target ladder wearing the shots word), and task_0010 added the four rungs the
feed really quotes — `shots_{over,under}_{31_5,32_5}` — because a rung the book
quotes and the ladder does not carry was 11 markets / 22 outcome instances per
slate going unshippable with no line naming them. Net **237 → 221**, which is
**22 `sot_*`** (11 lines) + **28 `shots_*`** (14 lines, 19.5–32.5). The upper
rungs are carried but **unproduced**: no total-shots mean exists, so a `shots_*`
pick is a claim gap, not a vocabulary gap. Both prefixes are refused by
`tools/oracle_engine/claims.py` with the single reason `shots_on_target`
(`:273-281`, vocabulary at `:110`) — Gismo exposes the stat but no claim exists
yet, which is a missing claim, not a missing stat. Pinned by
`tools/oracle_engine/test_sot_shots_separation.py` (both sides of the split, and
the retired names' refusals) and `packages/engine/test/sotLadderCompleteness.test.ts`
(the 221 and the 28).

**The gates are a generated artefact with a CI drift gate —
`contract/market_gates.json`.** `python tools/build_market_census.py
--emit-gates` writes it; `--check-gates contract/market_gates.json` re-folds the
four gate sets, the dead set and the violations block and **exits nonzero when
the committed file is stale**, which is now a CI step
(`.github/workflows/ci.yml:122-123`). It is folded from
`tools/oracle_engine/fixtures/market_census_sample.json` **only** — never from
the gitignored `.tmp/` scrape — so the check can prove the sets in a clean
checkout. Measured fresh on 2026-10-24 (`--check-gates`, exit 0): **21 named / 18
modelled / 21 gradeable / 18 shippable / 200 dead of 221 contract types**, with
**4** `aliasCollisions` — all handicap-vs-result (`ah_*` against
`dnb_*`/`match_result`/`dc_*`), none of them shots. The artefact also carries a
`provenance.liveReference` block measured on the 2026-10-23 live slate from a
75 MB gitignored sidecar; those figures are recorded for scale only and are
**unverified** here, because a drift check must never depend on a file git
ignores.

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

**R2 outage exception (2026-11-11) — the one way R2 is allowed to be unmet, and
how it is repaired.** On 2026-11-11 a ~4.5-minute DNS window
(`TypeError:ENOTFOUND`) hit the board re-price. `createLiveFetchCache` memoised
every failed fetch **forever**, so the booking step that runs minutes later served
those 32 board events from memory with **zero network calls**: 13 of 14 slips
booked nothing (`[pipeline] SLIP-BOOKED … code=none booked=0`) while `LOWCONF`, the
one slip built from non-board events, fetched fresh and booked `GU5252` (18 legs /
756.48). The card still shipped, and every lost slip read "no picks could be mapped
to SportyBet selections" — a mapping bug that did not exist. R2 was reported as
satisfied-with-reasons instead of as an outage.

The rule that came out of it:

1. **A failure is not a fact about the event.** Cached fetch failures expire
   (`LIVE_CACHE_FAILURE_TTL_MS` = 90 s) and are cleared at the re-price → booking
   boundary (`liveCache.clearFailures()`), so booking always gets an honest attempt.
2. **An outage must cost one call, not one per event.** After
   `LIVE_OUTAGE_STRIKES` (3) consecutive transport failures the cache's breaker
   answers `network_down` immediately until a 30 s cooldown, then one probe decides.
3. **A slip whose every failed leg failed on the wire is retried ONCE**, out of one
   shared `ORACLE_BOOKING_OUTAGE_WAIT_MS` budget (default 300 s), once the book
   answers again.
4. **Say the wire.** The booking result carries `networkDown: true` and the reason
   `booking unavailable - SportyBet unreachable (<cause>)`; the caption's
   `plainReason` prints "network outage — SportyBet unreachable"; the pipeline
   logs `[pipeline] WARN REPRICE outage:` when every re-price failure is transport.
5. **A day with zero codes while slips were due one is never silent**: a stderr
   WARN, a `bookingCodesAlert` heartbeat and one Telegram notice naming the cause.
6. **Recovery does not re-run the engine.** `node apps/worker/dist/index.js
   --recodes --date=YYYY-MM-DD --redeliver-reason "…"` re-books **only** the kinds
   with no code from the day's method file (`onlyKinds`), keeps every code that
   already exists (no second code for a slip the owner holds), merges the artifact,
   re-renders the card from `top39_final_{date}.json` and re-sends it through the
   normal ledger + `forceRedelivery` + reason path. See the DNS/outage runbook.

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
- The web `/picks/` page, the fixtures-markets HTML table, the worker caption summary and the unified-batch candidates writer are display-only: they read the Python board the daily run wrote (`.tmp/oracle_engine/slate_{date}.json`, verifier verdicts applied) through `runDisplaySlate({ date, root })`. They never run the TS engine (retired as a decision-maker, D20a) and never spawn Python. `root` is **required** since 2026-10-25: defaulting it to `process.cwd()` made the worker (cwd = `apps/worker`) look for `apps/worker/.tmp/oracle_engine/…`, which never exists, so every display surface reported an empty board while the real one sat in `<repo>/.tmp`. That default is what produced `CLV ledger: 0/0`, `settlement shelf: 0/0` and a frozen `lastBatch`.

## 4. Cron table (WAT, `apps/worker/src/index.ts`)

[**Re-derived from the code 2026-10-25.** This table had been wrong twice: the
2026-10-22 move to 06:00 never reached it, and the rows still carried the
retired 00:05 / 00:10 / 00:35 / 01:35 / 09:30 slots. Every row below names the
`cron.schedule` call it comes from. A row that cannot be reproduced in code does
not belong in this table.]

| Time | Job |
|---|---|
| 06:00 | **daily-run** (`runDailyChain`: stats-gap-fill → live-xG → acquire → catalog diff → fixture report; the unified batch fires on `onScrapeComplete`) — `"0 6 * * *"`, index.ts:1242 |
| 06:10 | **batch fallback** (`runUnifiedBatchOnce("cron", sendDailyFixtureReport)`) — a fast no-op when the scrape hook already ran the day; skipped outright while the chain owns the slot (`"10 6 * * *"`, index.ts:1257) |
| 06:35 | catalog diff (belt and braces; the chain already ran it) — `"35 6 * * *"`, index.ts:1345 |
| 09:00 | **early heartbeat** (`runDailyHeartbeat`) — the catch-up check, with ~2.5h of measured slack behind the chain (`"0 9 * * *"`, index.ts:1286) |
| 09:20 | **daily-coverage watchdog** threshold — `ACQUIRE_SLOT_MINUTES 360` + `WATCHDOG_GRACE_MINUTES 200` = 560 min after midnight, polled `*/20`, so 09:20 is the first tick that can both decide and log the miss (`*/20 * * * *`, index.ts:1371) |
| 10:00 | resolve yesterday (`"0 10 * * *"`, index.ts:1303) + punt prompt (`:1320`) |
| 10:05 | calibration recompute (`"5 10 * * *"`, index.ts:1311) |
| 10:20 | learning loop (`LEARNING_LOOP_CRON`, learningLoop.ts:35; scheduled at index.ts:1414) |
| 11:00 | **final-word heartbeat** (`runDailyHeartbeat`) — the last automatic chance to notice a missing board and produce one (`"0 11 * * *"`, index.ts:1298) |
| 23:59 | **results & settlement board** (`resultsBoardJob(watDateString())`): grades the day's booked slips against a fresh results fetch, renders one HTML page, sends it in its own write-once ledger slot `board3` (`"59 23 * * *"`) |
| 00:09 | **results board retry** for the date that just ended (`resultsBoardJob(watYesterdayString())`) — the ledger refuses the send if the 23:59 board already landed, so this is a retry, never a second board (`"9 0 * * *"`) |
| hourly | heartbeat freshness (`"0 * * * *"`, index.ts:1351) |
| every 10 min | bot heartbeat (`*/10 * * * *"`, index.ts:1400) |
| every 5 min | closing-odds sweep (`*/5 * * * *`, index.ts:1406) |
| Sat 04:00 | Kaggle refresh (`"0 4 * * 6"`, index.ts:1327) |
| Sun 03:00 | GBM revalidation (`"0 3 * * 0"`, index.ts:1424) |

### 4b. One writer, one reader (2026-10-25)

- **The board has one writer**: `runTop39Pipeline`, called from
  `sendDailyFixtureReport`. `dailyBatch.ts` (a second analyst on no cron, only
  reachable from `--run-now`) is deleted; `--run-now` now runs the canonical
  `acquireDailyJob → sendDailyFixtureReport → resolveYesterdayWithTimeout`.
- **Readers run after the writer.** `runUnifiedBatchOnce` fires the report
  first and the candidates flow (CLV ledger, settlement shelf, gap manifest)
  after it, including when the report throws. The candidates flow used to run
  first, against a board that had not been rendered yet.
- **`lastBatch` has one author**: the report's delivery-success branch. It is
  healed from the delivery ledger by `healLastBatchFromLedger` when a delivery
  lands outside the worker. A read or a render never stamps it.
- **A blocked board is still a card.** When the validation harness refuses the
  board, `runTop39Pipeline` renders a WITHHELD page (no picks, failing codes
  named) and returns its path; the worker delivers it in the ledger's `notice`
  slot, which never consumes the day's single `document` slot. On 2026-10-25 a
  blocked board produced no document at all.
- **The engine budget scales with the card**: `resolveEngineTimeoutMs(...,
  fixtureCount)` → `2.5s/fixture`, floor 15 min, ceiling 45 min,
  `ORACLE_ENGINE_TIMEOUT_MS` still wins. The fixed 15 min killed the healthy
  819-fixture run of 2026-10-25 at 07:17 WAT.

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
