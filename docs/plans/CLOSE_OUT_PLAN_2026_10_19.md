# ORACLE close-out plan — 2026-10-19: take the 10-16 master plan from "good" to "excellent"

> **Who this is for:** a coding-agent session with no memory of the session that wrote it. Everything needed is here.
> **Predecessors:** `C:\Users\HP PC\.claude\plans\make-a-detailed-fix-serene-nest.md` (the 10-16 master plan, WS0–WS10, PRs A–E) and the audit session of 2026-10-18 (this document's source).
> **Line numbers drift:** every `file:line` below is as of 2026-10-18. Re-check with Grep before editing.
> **Plain-English rule (owner standing instruction):** every status update, finding or report you write must gloss each technical term in a few plain words.

---

## 0. State of the world at hand-off (2026-10-19)

| Fact | Detail |
|---|---|
| The 10-16 plan (PRs A–E + #196 + #202) | **Merged to `origin/main`.** Audited 2026-10-18 by 9 Opus auditors. Verdict: broad and mostly sound, **not excellent** (defects, skipped evidence tables, two binding rules bent). |
| Audit fixes + automated EV-gate flip + Under low-scoring screen | Committed **locally**, 3 commits on branch `feature/under-low-scoring-gate` (worktree `C:\Users\HP PC\Documents\ORACLE\wt-under`): `48ac53dd` gate flip, `5aa5544f` audit fixes, `2e6438d3` Under screen, plus a docs/evidence commit that carries this plan. **METHOD_VERSION `2026-10-19.2`.** |
| Checks on that branch | Python: 4,865 passed (combined) and 4,675 passed (Under worktree, smaller set), 0 failed. TypeScript: `pnpm turbo run typecheck test --concurrency=1` = 30/30 tasks. `biome ci .` = the **same 8 pre-existing format errors as main** (not caused by this work). |
| Live production folder | `C:\Users\HP PC\Documents\ORACLE\ORACLE Agent` was left on another session's branch (`feat/ws10-selection-backtest` @ 77cbd718). **Never edit it.** Deploy only merged PRs (§7). |
| Candidates run of 2026-10-18 | Delivered to the owner (top-39 + an ex-Unders version) from a frozen snapshot worktree. Nothing else to do for it. |
| Scratch worktrees (safe to delete once the PR merges) | `wt-audit-fix`, `wt-audit-stack`, `wt-gate`, `wt-run`, plus `wt-under` after merge. Report-only old WIP (do not touch): `wt-fix`, `wt-ste100`, `wt-audit-1012`, 3 stashes on the live checkout. |

**First 10 minutes:** `git -C "C:\Users\HP PC\Documents\ORACLE\ORACLE Agent" fetch origin`, `git worktree list`, check the PR for `feature/under-low-scoring-gate` (opened 2026-10-19; `gh pr list --head feature/under-low-scoring-gate`), read this file top to bottom, then start WP-0.

---

## 1. Owner decisions (2026-10-19) — binding, already decided

| # | Decision | What it means in code |
|---|---|---|
| D1 | **Do not cap goals; elevate the top best.** | The 3-slips-per-fixture cap must **not** shrink the market slips. `GOALS_ONLY`, `BTTS_GG` and `CORNERS_OVER` are **exempt** from the cap (new key `slips.cap_exempt`). Inside every slip the **highest-quality legs are ranked first** (by `p_sel × r_m`), and `ELITE_BANKERS` / `TOP39` keep first claim on the very best fixtures. No leg is dropped because of the cap in an exempt slip. |
| D2 | **Fill order:** `ELITE_BANKERS`, `TOP39`, `GOALS_ONLY`, `BTTS_GG`, `CORNERS_OVER`, then the four themed slips (`HALVES`, `DEFENCE`, `RESULTS`, `SPECIALS`), then `MORNING_KO`, `EVENING_KO`. | Contract `slips.fill_priority`. The cap (3 per fixture) applies only to the non-exempt slips: ELITE, TOP39, themed, KO slips. |
| D3 | **Themed slips never change today's real slips.** | The four themed slips are computed and shown, but **not booked and not delivered** until `slips.<NAME>.booked` is true. It flips to true **automatically** when the slip's own members meet the promotion bar (see WP-3). Until then the HTML shows "awaiting promotion: n/150 settled". |
| D4 | **Recent10 corner group needs a non-recent partner.** | A corner pick (Overs and the full-time extras) needs ≥ 1 non-recent evidence group (`SeasonTable`, shrunk or not) in addition to `min_groups`. New key `corners.slip.require_non_recent_group: true`. |
| D5 | **Push and open the PR.** | Done on 2026-10-19 for `feature/under-low-scoring-gate`. Never push to `main`; never `--delete-branch` on stacked PRs. |
| D6 | **`selection.auto_flip` stays, but hardened** (WP-1.4). | It may only flip on a method-state block written by the repo's own backtest writer, with minimum days/rows, and it must be able to flip back. |
| D7 | **H12 dead-code deletion: do it, last, in its own PR** (WP-9). | Archive first, delete second, behind a 2-week soak after the main work is deployed. |
| D8 | **SeasonVenue and ShotsProxy get a real flag vote — behind an automatic switch.** | Contract `evidence_groups` entries added but **off by default**; a nightly check turns them on when ≥ 300 graded rows per family show a log-loss gain (same automation pattern as the EV-gate flip). |
| D9 | **Everything is automated where a human flag existed.** | Matches the owner's 2026-10-18 instruction for the EV gate; keep that pattern for D3, D6, D8. |
| D10 | **Nothing skipped.** | Every item in §2 ends with a test or a measured number. "Not done" is only acceptable with a written reason and an owner question. |

---

## 2. Work packages

Order: WP-0 → WP-1 → WP-2 → WP-3 → … → WP-10 (the PR plan is in §3). Each WP: **Issue → Evidence → Solution → Tests → Acceptance**.

### WP-0 — Land what is already done (≈ 1 h)
- **Issue:** the audit fixes, gate flip and Under screen exist only on one branch.
- **Solution:**
  1. Confirm the PR for `feature/under-low-scoring-gate` is open against `main` (opened 2026-10-19; if not, `gh pr create --base main`). PR body must carry **What / Why / How to test** and the line `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
  2. Run `/gstack-review` (diff is > 50 lines), then `/gstack-cso` is **not** required.
  3. CI must be green except the 8 pre-existing `biome ci` format errors (fixed in WP-9).
  4. Merge (squash is fine; no `--delete-branch`).
- **Acceptance:** `origin/main` contains METHOD_VERSION `2026-10-19.2`; `git log origin/main --oneline | head` shows the three commits' content.

### WP-1 — Implement the owner decisions D1–D4, D6 (≈ 4 h, **Opus**)
Files (grep first): `contract/method_params.json` (`slips`, `selection`, `corners.slip`), `tools/oracle_engine/{directive_slips.py,directive_select.py,selection_score.py,corners_slip.py,count_slip.py}`, `tools/oracle_verify/{slips7.py,slips20.py,selection_score.py}`, `tools/oracle_engine/directive_audit.py`, `tools/oracle_engine/method_params.py` (REQUIRED_PATHS), `tools/oracle_engine/test_method_params.py`, `docs/method/ORACLE_METHOD.md`.

**1.1 Cap exemption (D1).** Today both `directive_slips.py:~575` and `oracle_verify/slips7.py:~380` apply the 3-slip cap in every mode, which cut GOALS_ONLY 28→9, BTTS_GG 5→3, EVENING_KO 33→27, MORNING_KO 10→8 on the 10-15 replay (154→125 legs). Add `slips.cap_exempt: ["GOALS_ONLY","BTTS_GG","CORNERS_OVER"]` (+ REQUIRED_PATHS + pin). The cap counter must ignore exempt slips both when counting a fixture's use **and** when refusing it. Mirror in the verifier and in the audit check `directive_audit.fixture_cap_audit()` (it must count distinct non-exempt slips per fixture).
**1.2 Fill order (D2).** Set `slips.fill_priority` as in D2. Both engine and verifier read it from the contract (never hard-code).
**1.3 Elevate the top best (D1).** Inside each slip, rank by `selection_score` key (`p_sel × r_m`, tie-break `G`, then `rank_R` tail). Check ELITE/TOP39 still select first from the best fixtures.
**1.4 Harden `selection.auto_flip` (D6).** `selection_score.mode()` currently flips when `method_state.selection_backtest.approved` is true. The other session's writer (`tools/settlement/selection_backtest.py`, called from `fit_method_state.py`) now writes that block — **read it first**. Require, in the contract (`selection.auto_flip_bars`): `min_days ≥ 14` distinct graded days, `min_rows ≥ 1500`, new rule not worse than `rank_R` on ROI **and** log-loss on the held-out part, and a data window + hash stamped in the block. Fail-safe to `shadow` if the block is missing/inconsistent. It must be able to flip back (hysteresis like `benter.ev_gate_flip_auto`). Verifier re-checks the stamped numbers, never re-fits. Add `selection.mode: "rank_R"` as a **true** off switch (today it silently maps to `shadow` and the cap stays on — P2-3 of the audit).
**1.5 Recent10 rule (D4).** In `corners_slip.py` / `count_slip.py` / `oracle_verify/slips20.py`: add the `require_non_recent_group` check; reason text "needs a season-level corner group". Interplay: full-time extras already must satisfy `min_groups` (fixed 2026-10-18).
- **Tests:** per rule (cap exemption incl. a fixture in 5 slips of which 3 exempt; fill order from contract; ranking order; auto_flip each bar failing + flip back + corrupt block; `rank_R` off switch gives pre-WS10 slips; Recent10 with/without partner); engine == verifier differential on a real day (the archived 2026-10-18 sidecar + `tools/replay_board.py`); 10-09 golden test unchanged.
- **Acceptance:** replay of 2026-10-18: GOALS_ONLY/BTTS_GG/CORNERS_OVER leg counts equal their **uncapped** counts; no fixture in > 3 non-exempt slips; verifier parity "exact"; METHOD_VERSION bumped to `2026-10-19.3` (grep every assertion site; keep historical mentions).

### WP-2 — Verifier stake mirror, `r_m` reliability, calibration of corner picks (≈ 3 h, **Opus**)
- **2.1 Verifier stake mirror (WS1 step 6, never done).** There is no verifier check of `display_stake` / `stakePct`; only the `p_gate` arithmetic is mirrored (`oracle_verify/checks.py:~780`, `method.py:~2194,~3148`). Implement an independent re-derivation in `tools/oracle_verify/` and a `STAKE_ARITH` check; update docs §19.8 (remove "the verifier does not re-derive stakes").
- **2.2 `r_m` market reliability is never applied.** `directive_select.py` calls `reliability`, `best_fixture`, `describe` with no state, so `r_m = 1.0`. The writer now exists (`promotion_report.write_reliability` → `method_state.market_reliability`, commit d36342da on main). Pass the state in; add the verifier twin (it has no `r_m`); docs §23.14 currently says "r_m = 1.0 until a writer exists" — update it.
- **2.3 Corner picks have no calibration check.** Under two-objective on 10-17, corners took 9/39 TOP39 legs at `p_sel 0.90` with `r_m` inert. Once 2.2 lands, add a corner-specific reliability (corner rows grade from the lastx documents) and show it in the census.
- **Tests / acceptance:** stake re-derivation matches on the 10-09 golden and the 2026-10-18 replay; a deliberately corrupted stake is flagged; `r_m` changes a ranking in a unit test; engine == verifier.

### WP-3 — Themed slips (D3) and WS9 pricing/verifier gaps (≈ 1 day, **Opus**)
- **3.1 Themed slips unbooked until promoted.** Add `slips.<NAME>.booked` (default false) for HALVES/DEFENCE/RESULTS/SPECIALS; `packages/runtime/src/slipPolicy.ts` (`SLIP_KINDS`) must skip booking/delivery while false; the HTML "Book now" strip shows `awaiting_promotion_text` (already wired 2026-10-18). Automation: `tools/settlement/promotion_report.py` computes `slip_ready` (all members' markets pass the 150-row/log-loss/ROI bar and no `promotion_hold`) and the nightly learning job stamps it; the engine reads the stamp. TS test in `apps/worker/test` / `packages/runtime/test`.
- **3.2 Unpriced-but-graded markets.** 2H team totals, 1H clean sheet, which-team-to-score, team highest-scoring-half are **graded** but no engine row **prices** them (listed `excluded: graded-not-priced` in the contract). Port the pricers from `tools/oracle_engine/oracle_indep_markets.py` (IM) into `market_scorer.py` on the same Dixon–Coles grid, add SOP screens (`market_sop.py`), then flip them to `shadow`. Goal timing: check `match_timeline/{match}` for goal minutes; if present price with the time-split Poisson (goal-minute bands from D3), else keep excluded with that reason recorded.
- **3.3 IM vs `market_scorer` parity.** Differences up to 2.8 pp (`hsh_eq`) because MS adjusts each half grid separately with ρ while IM adjusts once on the full-time total. Decide which is right (test against the settled shadow rows once n ≥ 150), align, and add a parity test with an explicit tolerance.
- **3.4 The verifier never prices shadow rows** (0 vs 5,592 engine shadow candidates; `oracle_verify/specials.py` is a line-for-line copy of the engine's, not independent). Write an independent derivation of the shadow-row prices in `tools/oracle_verify/` (separate code path) and a parity test; at minimum for goal-grid rows and the NB count rows.
- **3.5 Specials baselines.** `count_slip.py:~197` falls back to the teams' own averages when the league baseline is missing; the plan requires league baselines (D4 `stats.league.*`). Make a missing league baseline a *not-applicable* reason, not a silent fallback. `specials.py` reads `.tmp/oracle-store/referee_cards.json` at run time (machine-dependent): move it into the engine inputs (stamped with a hash) or the contract.
- **3.6 DEFENCE "no conflicting Over" filter is a no-op** (DEFENCE has no Over members): either delete the filter or enforce the intended conflict rule across slips; SPECIALS allows 2 correlated legs per fixture: add a correlation check (e.g. cards + fouls from the same match count as one for the 2-leg cap).
- **3.7 `writeback.py` builds its result without the specials counts**, so those rows cannot settle through that path: fix and test.
- **3.8 HALVES slip membership lacks 2H Double Chance**; the 2nd-half Draw has no key of its own (`sh_d`'s reason lives in `x12_d`'s text; adding the key would relabel the frozen 10-09 `track` field — add it only with a golden-test update that the owner can see in the diff, otherwise leave and document).
- **3.9 Booking map verification.** The plan required each new market's SportyBet id to be tested against a real event's `odds.allMarkets`. Build a table (market id → SportyBet market id/name/specifier) from the archived 2026-10-18 sidecar, add a vitest in `apps/booking/test` per shadow market, and make `mapMarket` **refuse** (return null) any label it cannot bind exactly (the 2026-10-18 guard already refuses bookings/offsides/fouls/shots 1X2 fallbacks).
- **Acceptance:** the four themed slips render "awaiting promotion" and are absent from booked/delivered output; all graded markets are priced or explicitly excluded with a reason; verifier prices shadow rows with 0 diffs on the 2026-10-18 replay; no real-slip change versus the pre-WS9 baseline when all themed slips are unbooked.

### WP-4 — Data capture and settlement completeness (≈ 5 h, Sonnet for scraper work, Opus for grading)
- **4.1 First-half corners and cards cannot settle.** The real `match_details` parser is full-time only (`scrape_fixtures.py:~3238`), so `corners_1h`/`cards_1h` never exist. **Capture real documents** (one covered league, one small/uncovered league, one with a red card, one with a second yellow) from `match_details/{id}` via `_gismo_doc`, save trimmed copies under `tools/fixtures/gismo/`, extend the parser to emit first-half counts if the feed has them (the 2026-10-16 live probe saw half splits), and turn the strict-xfail test in `tools/test_scrape_specials.py` into a real test.
- **4.2 Verify the claim "match_details shows 0 for uncovered matches".** Only an inference so far (the all-zero guard on 2026-10-19 drops zeros for corners/fouls/shots/SOT and an all-zero doc). The captures in 4.1 settle it; widen/narrow the guard accordingly.
- **4.3 Booking points / second yellow.** Decision 2026-10-18: yellow 10, red 25, second-yellow dismissal 35 (industry standard; Sportradar's `Yellow cards` stat excludes the second yellow). **SportyBet's own rule text is login-gated** and its search snippet suggests a red counts as 2 *cards*. Obtain the rule text from the SportyBet app/website (owner's session or a screenshot via the Chrome/Playwright tools), then: update `grading.py`, the scraper and docs §23.13, and **remove `promotion_hold`** on `points`, `cards`, `cards_1h`, `cards_1x2` in the contract. Until then they stay held.
- **4.4 League-wide fixtures.** `stats_season_uniqueteamstats_*.json` in `tools/fixtures/gismo/` has only 2 teams, so league corners/cards/conversion tests prove nothing. Capture a full-league document and test the matches-weighted averages against hand-computed numbers.
- **4.5 `possessionValue.matches` is the team's total match count, not the corner stat's own sample (`corner_kicks.matches`).** Use the stat's own count where the feed has it.
- **4.6 Synthetic fixture ids.** `fetch_results._is_synthetic_id` was invented by a fixer (fewer than 7 digits or starts `1111`). Replace with a real marker (a flag in the method file's fixture record, or the generator's own prefix — grep where synthetic ids are produced) and test it.
- **4.7 `learningLoop.ts` timing.** `fetch_results` has a 480 s budget; the worker's per-step timeout is 600 s, so one slow fixture can overrun. Set the fetch budget below the worker timeout minus the worst single-fixture time and add a test.
- **4.8 Opening-price coverage.** The 2026-10-18 morning run had no `odds_open` (the morning top-up ran out of time); make `_stamp_odds_open` seed from the first sidecar of the day, and report coverage in the census.
- **4.9 Weather/elevation.** `ORACLE_FETCH_WEATHER` is still off by default and forecasts at the home team's city, not the stadium coordinates (plan D8). Switch the forecast to the stadium coordinates (PR #196 added a forecast path — verify it is used), add an env switch for the Open-Meteo elevation call (new outbound host on every run).
- **Acceptance:** 1H corners/cards markets settle on a real finished match in a test; the zero guard is justified by a real capture; booking-points hold either lifted with the cited rule text or documented as still unconfirmed; league tests use a league-wide fixture.

### WP-5 — Wire the data nobody reads (WS8 owner rule; ≈ 1 day, Opus)
- **5.1 23 raw gismo fields are marked `CANDIDATE: no consumer`** in `tools/test_gismo_raw_fields.py`, and 95 ledger entries have consumer `report`. Triage each: *feeds the engine* (e.g. `neutralground` → home-advantage = 1.0 in `hfa`; kits/founded → nothing), *goes to the Opus analyst context* (`soft_context` in `analyst.py`, cap 600 chars), or *documented ignored with a one-line reason*. Update `IGNORED_RAW_FIELDS`, `contract/data_ledger.json`, tests.
- **5.2 Ledger test blind spot.** `test_data_ledger.py` checks that a function *names* the key, not that the *value* reaches the consumer (the analyst booleans case). Add a value-level test per analyst-bound key: build an event with the key set, assert it appears in the context block.
- **5.3 Context signals that are display-only.** `conditions_under_vote` is recorded in the screen detail but changes no verdict. Decide: wire it as a *tighten-only* check on Under/BTTS-No screens (can only fail a leg), with a contract bar (`wind ≥ 40 km/h` or heavy rain); or document it as report-only in the ledger with a reason.
- **5.4 Hard-coded values.** The `new_manager` 30-day threshold → contract key; E2 reads only the own-venue block — use the total/venue `btts_rate` and clean-sheet/failed-to-score rates as the plan said; ShotsProxy ignores possession share (WS8 table) — add it as the plan's chance-volume split.
- **5.5 SeasonVenue/ShotsProxy flag votes (D8).** Add them to `evidence_groups.groups` behind `families.venue_vote_enabled` / `families.shots_vote_enabled` (default false) plus the nightly automatic enable (same pattern as `ev_gate_flip`: chronological split, ≥ 300 graded rows per family, log-loss gain bar, hysteresis, stamped block, verifier consistency check). Docs §23.12/§23.13 must say exactly this.
- **Acceptance:** zero `CANDIDATE: no consumer` entries; every report-only ledger entry has a reason that is true; replay shows the census listing, per fixture, which data reached which consumer.

### WP-6 — HTML report excellence (≈ 4 h, Sonnet; screenshots need a browser)
- **6.1 Page weight.** H7 target ≤ 300 KB was missed (384 KB on 10-15; 4.2 MB on a 402-pick board, ≈ 11 KB per pick). Cards are ~51 % of the page: render card detail lazily (a `<details>` per card, content kept but collapsed; or per-card JSON loaded on open), cap the page by pick count (e.g. cards only for the board's picks, a compact table for the rest). Test `artifactBytes < 300_000` for ~35 picks and a per-pick budget for large boards.
- **6.2 Mobile (H10).** One-line legs on a phone (today two lines), sticky headers that actually stick on phones (`.tblwrap{overflow-x:auto}` defeats `position:sticky`; restructure so the scroll box is the table wrapper with `max-height`), no horizontal scroll at 390 px. **Verify in a real browser** (Claude-in-Chrome or the `browse`/`qa` skills) and attach before/after screenshots to the PR.
- **6.3 QC strictness.** The new QC asserts return exit 2 and the TS pipeline then does not publish; a seven-slip file with `ev`/`ev_gate` but no `ev_gate_applies` blocks the whole board (reproduced). Make the badge check tolerant of the absent key (treat as "not applicable"), keep exit 2 only for real contradictions.
- **6.4 Under legs show their evidence.** For every Under 3.5/4.5 leg print "expected goals X vs league average Y; market-implied total Z" (the data the owner used to judge Unders) and the LOW_ENV result.
- **6.5 Small items.** Card text vs glossary wording (finished 2026-10-18; re-read), `RENDERER_VERSION` bump rule, `p_joint` shown as "1 in N" everywhere (self-audit text "All 1 legs" grammar), the stale docstrings.
- **Acceptance:** sizes met, screenshots in the PR, QC cannot silently block a good board.

### WP-7 — Evidence the plan required and never produced (≈ 3 h + waiting for days to accumulate)
Archived sidecars exist from **2026-10-18** onward (`.tmp/fixtures/archive/sportybet_<date>.json.gz` + `.sha256`; created by `archiveSidecar`). The 10-13..10-15 sidecars are gone (overwritten) — those exact A/B tables are impossible; say so in the PR.
- **7.1 WS2e gate-flip replay table.** `py -3 -X utf8 tools/replay_board.py --date <D> --arm A|B` for each archived day; paste picks/legs per slip/stake/`ev_gate_source_used`/verifier parity. Note the gate now flips **automatically** (§23.14a), so Arm B is "forced on" for comparison only.
- **7.2 WS2d report.** Per date: fixtures, resolved, graded rows, pushes excluded, per-class (G/R/C/H) counts, fitted Benter α/β, n vs 1500, which classes reached 1500 (R and G did on the staged data). The staged store is `C:\Users\HP PC\Documents\ORACLE\wt-1016\.tmp\learning_staging\outcomes.jsonl` (14,897 rows; 11,044 usable).
- **7.3 WS2 live smoke test.** `py -3 tools/fetch_results.py --date <recent date>`: `resolved ≥ 60 %`; check **3 results by hand** against a public score site and record them in the PR.
- **7.4 WS3 corner before/after.** On each archived day report the number of fixtures rejected for "corner data incomplete" and corner picks before vs after the shrink (and after D4).
- **7.5 WS7 clean data-effect table.** `tools/data_effect_table.py` on the first sidecar whose games have **not** kicked off (the 2026-10-17 attempt was look-ahead contaminated: 19→26 picks proved nothing). Report families applicable (mean), INSUFFICIENT_DATA count, picks per slip, Context signals fired.
- **7.6 Scraper measurements.** Position-history coverage (target ≈ 113/131), the new keys' coverage table, scrape time before/after (limit +25 %), specials fetch counts with `ORACLE_SPECIALS_FETCH_BUDGET`.
- **7.7 Under re-check.** After ≥ 150 new settled Under 3.5/4.5 legs re-run `py -3 tools/under_env_backtest.py --csv docs/evidence/under_probe_2026-10-18/under_rows.csv` style analysis on the new data; update the §23.15 thresholds only if the out-of-sample result says so. Also test the LOW_ENV idea on team Unders / BTTS-No when data allows (not enough yet).
- **Acceptance:** every table above exists (in the PR descriptions or `docs/evidence/`), or a dated stub names the exact missing precondition.

### WP-8 — Learning loop goes live (deploy-time; ≈ 1 h)
- Promote the staged learning store and state into the live `.tmp/learning/` **as part of the deploy** (copy with a backup; never overwrite blindly). The EV-gate switch and the selection auto-flip then judge themselves.
- First nightly run after deploy must log `[learning] … graded=N` with N > 0 and status `ok`. If the log line is missing or `partial`, read the reason line (the loop names the empty source).
- Verify `method_state.json` contains `ev_gate_flip` and `selection_backtest` blocks with reasons, and that the census shows `ev_gate_source_used`.

### WP-9 — Hygiene and the deferred deletion (≈ 3 h, separate PRs)
- **9.1 `biome ci` is red on main** (8 format errors: `contract/method_params.json` (`markets.ids` not expanded), `docs/evidence/golden/*.json` ×4, `tools/oracle_engine/fixtures/calibration_k.json`, `scripts/supervise.mjs` (format + organizeImports)). One chore PR running `pnpm exec biome format --write` on exactly those files (format-only; verify `git diff --ignore-all-space` shows no value change; run the 10-09 golden test and `test_method_params.py`).
- **9.2 Docs consistency.** `contract/method_params.json` `corners.slip._doc` still says the sample is `standings.played`; plan section numbers (§23.11–§23.15) vs the plan text; add this plan's outcome to `handoff.md`; add the line "a new field is not done until it has a `data_ledger.json` entry and a consumer" to `workflows/scrape_fixtures.md` and `.claude/skills/sportybet-stats-probe/SKILL.md` (verify it is there).
- **9.3 Test hygiene.** Tests must not write into the worktree (`__pycache__`, `.tmp`); `requirements.txt` vs `defusedxml`/`markdown`/`python-docx` (declared) and `xgboost`/`scipy` (undeclared — either declare them in a dev requirements file or mark those tests `skipif` with a clear reason). Install the declared ones locally and confirm the 10 known failures disappear.
- **9.4 H12 (D7).** After WP-1..WP-8 are deployed and stable for 2 weeks: archive the historical rendered HTMLs, then delete the retired code (≈ 1,000 lines in `render_directive.py`: five/eleven-slip tables and notes, `_glossary_five`, old `render_codes`/`render_slip_value`, banker chips, odds-band profile, pivots, DC12/AH proof blocks, and `render_top39_html.py:1834-5939`), plus `test_an_older_file_renders_exactly_as_before`. One commit, one PR, golden/QC tests green.
- **9.5 Worktree cleanup.** After the PR merges: `git worktree remove` for `wt-audit-fix`, `wt-audit-stack`, `wt-gate`, `wt-run`, `wt-under`, `wt-1016`, `wt-1017`, `wt-d`, `wt-e`, `wt-leftovers`, `wt-method`, `wt-analyst`, `wt-guard` **only after confirming each branch is merged**; report (do not delete) `wt-fix`, `wt-ste100`, `wt-audit-1012` and the 3 stashes.

### WP-10 — Deploy and post-deploy verification (≈ 1 h; PowerShell, elevated for the services)
1. The live checkout is **clean and on `main`** (`git status`; it was left on `feat/ws10-selection-backtest` — switch it to `main` with `git switch main`, no uncommitted edits first).
2. `git pull --ff-only`; `pnpm turbo run build --filter @oracle/worker --filter @oracle/runtime --concurrency=1`.
3. `Restart-Service OracleWorker; Restart-Service OracleBot`; `Get-Service Oracle*` both `Running`.
4. Next morning (board ≈ 09:50 WAT): METHOD_VERSION as merged; stakes non-zero; analyst reviewed > 0 legs; no `AUDIT_FAIL`; HTML codes on top; no fixture in more than 3 non-exempt slips; GOALS_ONLY not cut; Under legs satisfy LOW_ENV; themed slips unbooked; the 10:20 worker log shows `[learning] … graded=N` (N > 0).
5. Rollback: set `selection.mode: "rank_R"` (true off switch after WP-1.4) and/or `benter.ev_gate_flip_mode: "off"`, then revert the merge commit with `git revert -m 1 <sha>` via a PR.

---

## 3. PR plan (stacked, in this order)

1. **PR-1** — `feature/under-low-scoring-gate` (already open): audit fixes + automated gate flip + Under screen + this plan + Under evidence. *(WP-0)*
2. **PR-2** — WP-1 + WP-2 (owner decisions D1–D4, D6; verifier stake mirror; `r_m`). Method `2026-10-19.3`.
3. **PR-3** — WP-3 + WP-4 + WP-5 (markets, data capture, consumers, D8). Method `2026-10-19.4`.
4. **PR-4** — WP-6 (report) — renderer-only, can run in parallel with PR-3.
5. **PR-5** — WP-9.1/9.2/9.3 hygiene (format-only, docs, tests).
6. **Evidence PRs/commits** — WP-7 tables as they become possible.
7. **PR-6** — WP-9.4 (H12) after a 2-week soak.
Rules: branch from `origin/main`; Conventional Commits, one commit per WP; co-author trailer per the session's attribution reminder; `/gstack-review` for any diff > 50 lines; **never push to `main`**; never `--delete-branch` on a stacked PR.

---

## 4. Ground rules (carry over, non-negotiable)

1. **The main folder is the LIVE production checkout.** Do all edits in a git worktree (e.g. `git worktree add "C:\Users\HP PC\Documents\ORACLE\wt-closeout" -b feature/closeout origin/main`). An uncommitted edit to `contract/method_params.json` there broke the live board on 2026-10-15.
2. Windows 11; PowerShell primary (Git-bash also available — do not mix syntax). Full TS pipeline: `pnpm turbo run typecheck test --concurrency=1` (higher concurrency runs out of memory). Python: `py -3 -m pytest …` from the worktree root, `PYTHONDONTWRITEBYTECODE=1`.
3. **Contract-shape rule:** a new/renamed key in `contract/method_params.json` ships in the same commit as its `REQUIRED_PATHS` entry (`tools/oracle_engine/method_params.py`) and its pin (`tools/oracle_engine/test_method_params.py`).
4. **Engine/verifier parity:** every rule exists twice — `tools/oracle_engine/` and the independent verifier `tools/oracle_verify/`. Change both. The frozen 10-09 reference replay (`tools/oracle_engine/test_reproduce_20261009.py`) must stay green and the reference profile unchanged.
5. **Manifest lock:** if a guarded engine file changes, recompute its hash (`tools/oracle_engine/test_manifest.py` documents it: sha256 over LF-normalised bytes, first 16 hex) and add a dated line to `tools/oracle_engine/SOURCE_MANIFEST.md`; the pre-commit hook enforces this. The pre-commit hook also runs typecheck and Biome format — **format changed TS files first** (`pnpm exec biome format --write <files>`; CRLF line endings fail it).
6. **METHOD_VERSION** bumps whenever picks change (grep every assertion site; docs header line 3 of `ORACLE_METHOD.md` must equal the contract).
7. **No paid APIs.** Data comes from SportyBet's no-auth gismo host through `scrape_fixtures._gismo_doc`. A missing key is never a blocker (CLAUDE.md rule 6).
8. **Real-time research before any new method decision** (CLAUDE.md rule 7): multi-source, cite URLs, never assert from memory.
9. **Model tiering for sub-agents:** Opus for engine/selection/settlement maths and anything high-stakes; Sonnet for bounded scraper/report/test work; self-contained prompts with exact files, constraints and the verification step; file-ownership partitioning (one owner per file per wave); sub-agents do not run git writes — the orchestrator commits. Session limits can kill agents mid-run: assess `git diff` for partial work and resume with `SendMessage` rather than re-spawning.
10. **No delivery side effects while testing:** leave Telegram/Slack/email/OpenClaw env vars unset in test runs.

---

## 5. Definition of "excellent" — the scorecard the next session must be able to tick

| Gate | Measure |
|---|---|
| Correctness | 0 known P0/P1 defects open; every audit finding (the 2026-10-18 list in §2) has a test or a written decline with an owner question |
| Parity | engine == verifier on the 2026-10-18 replay and the 10-09 golden; the verifier prices shadow rows and re-derives stakes |
| Safety | auto-switches (EV gate, selection, voting families) fail safe, can flip back, and are stamped with data window + hash; themed slips unbooked until promoted |
| Owner intent | goals not capped (D1); fill order (D2); Recent10 partner (D4); Unders pass LOW_ENV and show their evidence |
| Evidence | WP-7 tables exist; the learning loop logs `graded>0` after deploy; corner/specials shadow rows settle |
| Data | zero `CANDIDATE: no consumer`; ledger value-level tests; match_details half splits captured |
| Report | ≤ 300 KB at ~35 picks; mobile verified with screenshots; QC cannot block a good board |
| Repo health | `biome ci .` green; Python suite has no env-only failures; worktrees cleaned |
| Deploy | merged → built → services restarted → next-morning checklist passes |

---

## 6. Gotchas learned in the 2026-10-18 session

- A prior fixer reported "pycache litter": always set `PYTHONDONTWRITEBYTECODE=1`.
- `git cherry-pick` of the audit commit onto the other session's branch conflicted in five files (fetch_results docstring, SOURCE_MANIFEST, two `selection_score.py`, `test_promotion_report.py`): when combining branches, keep both sides for docs/tests and take the newest `calibration_approved` logic (the §23.14a helper) over older ones.
- `ORACLE_METHOD.md` §23.x numbering: PR B used §23.11; data wiring is §23.12; WS9 §23.13; selection §23.14 (+§23.14a gate flip); Under screen §23.15.
- The Quick Heal AV is gone; if a script looks stuck, check the process before assuming a hang.
- The live `.tmp/learning/outcomes.jsonl` was 0 bytes before the fetcher existed; the staged store has the 11,044 usable rows from 10-11..10-15.
- `gismo` last-matches documents contain later results, so re-scraping a past day leaks the future into "recent form" — never rebuild a past board from a fresh scrape; only from an archived sidecar.
- Sportradar serves zeros for uncovered matches: treat an exact `(0,0)` corners/fouls/shots/SOT pair as "not covered".
- The 2026-10-18 candidates run took ≈ 25 minutes; the odds refresh for ~300 fixtures is the slow part.

---

## 7. Artefacts to read first

- This plan; the 10-16 master plan; `handoff.md` (top entries); `docs/method/ORACLE_METHOD.md` §19.7–19.8, §20.2, §23.11–§23.15.
- Under evidence: `docs/evidence/under_probe_2026-10-18/` (+ `tools/under_env_backtest.py`).
- Gate flip: `tools/settlement/gate_flip_backtest.py`, `tools/oracle_engine/ev_gate_flip.py`, `tools/oracle_verify/ev_gate_flip.py`.
- Selection: `tools/oracle_engine/selection_score.py`, `tools/settlement/selection_backtest.py`.
- Replay tooling: `tools/replay_board.py`, `tools/data_effect_table.py`.
