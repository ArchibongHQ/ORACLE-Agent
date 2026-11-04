# SOP: HFPTS Selection Engine (Highest Frequency Patterns, Trends and Signals)

## Objective
Pick the day's board from the scraped slate with `tools/hfpts_selection_engine.py`. Plain English: it replaces the old Python engine (`python -m tools.oracle_engine run`). It turns the stats on each fixture into a hit probability, keeps only the picks whose stats-based chance beats the bookmaker's de-vigged chance (the price with the bookmaker's margin removed) by at least 2 points, then cuts the slips. An optional Sonnet 5.5 "verifier" reads the result and may tighten it. Spec of the maths: `.claude/skills/highest-frequency-patterns-trends-signals/SKILL.md`. Spec of the output files: `docs/method/HFPTS_ENGINE.md`.

The old engine is DEPRECATED but stays as an automatic one-shot fallback (see Edge cases).

## Required Inputs
- `sportybet_sidecar_<date>.json` (the day's odds and stats, built by step 1 of `workflows/daily_run.md`).
- `--date`, `--now <ISO time>` (pins the clock; a match kicking off within 25 minutes is not analysed), `--out <dir>` (default `.tmp/oracle_engine`). The CLI matches the old engine's, so the TS caller (`engineSlate.ts`) is unchanged.
- `.env`: `CLAUDE_BIN` (path to the `claude` CLI). The worker runs as LocalSystem, so also set `CLAUDE_USERPROFILE` (the owner profile that holds the CLI login).

## Tools Used
- `tools/hfpts_selection_engine.py` - the deterministic SFPT maths, the slips and the output files.
- Sonnet 5.5 verifier (`claude -p --model claude-sonnet-5-5`; model set by `ORACLE_ANALYST_MODEL`) - optional second reader.
- `tools/oracle_verify` - the older independent re-derivation of the picks from raw data. It is a different thing from the Sonnet verifier; it still runs on `method_<date>.json` (see `docs/method/HFPTS_ENGINE.md` section 6 for how it behaves with this engine).
- `packages/runtime/scripts/render_top39_html.py` -> `render_directive.py` - the HTML report.

## Outputs
- `<out>/slate_<date>.json` and `<out>/method_<date>.json` (same shape the old engine wrote; the extra fields below are tolerated by the contract).
- Slips: the same kinds as before. **Top best 40** is the old TOP39 slip: the kind key stays `TOP39`, it holds up to 40 legs, and it is exempt from the per-fixture slip cap. Every other slip keeps its own maximum (usually 39, Elite / Bankers 15).
- Per bookable slip two booking codes: **Core** (`<KIND>_CORE`: the top legs, stopping when the chance that all of them win falls below 5%, or at 15 legs) and **Full** (`<KIND>`). The report shows, per slip, the cumulative P(all win) and the combined odds.
- Each row may carry `sfpt` with `p_stats` (chance from the stats) and `p_mkt` (chance from the odds). The report shows it as "stats X% vs odds Y%".
- `analyst.verdicts` (only when the verifier ran): an object keyed `<eventId>|<type_key>`, each `{verdict: KEEP|MODIFY|REMOVE, action: KEEP|DOWNGRADE|VETO|SWITCH (legacy word), source: llm|deterministic, reason, evidence[], note, to?}`. The report maps the legacy words: VETO -> REMOVE, SWITCH -> MODIFY, DOWNGRADE stays "DOWNGRADE (Elite only)".

## Environment flags
| Flag | Values | Meaning |
|---|---|---|
| `ORACLE_ENGINE` | `hfpts` (default) / `python` | Which engine the worker spawns. `python` = the deprecated engine. |
| `ORACLE_VERIFIER` | `on` / `off` (default off) | Run the Sonnet verifier after the deterministic pass. Off by default: the deterministic board ships alone. |
| `ORACLE_ANALYST_MODEL` | model id, default `claude-sonnet-5-5` | Reviewer model. Read by the deprecated engine (`tools/oracle_engine/analyst.py`) and by the verifier. |
| `CLAUDE_BIN` | path | The `claude` CLI binary. |
| `HFPTS_ENRICH` | `on` (default) / `off` | `off` = the pure skill (parity with `tools/hfpts_reference`); also switches the calibration layer off. |
| `HFPTS_PROXY_XG` | `reduce` (default) / `drop` / `full` | How proxy/mirrored xG counts as a source. |
| `HFPTS_CALIB` | `on` (default) / `off` | Calibration layer v1 (2026-11-01): ranking and the Core cut-off use `p_cal = p_mkt + 0.25*(p_comb - p_mkt)`, the stats-vs-price gap bonus is dropped, BTTS legs take a 0.08 penalty and legs with total source weight W > 4 a 0.04 penalty. Gates and the reported `p_comb` are unchanged. Reason: on 921 graded legs (10-28..10-30) the stats edge had no positive predictive value and `p_comb` ran 12 points above the realised hit rate. Three days is a small sample: re-fit `calib_lambda` in `CFG` once 30+ days are graded. |
| `HFPTS_RANK` | `pattern` (default) / `likelihood` | `pattern` = every slip ranked by pattern strength (team-form frequency, source agreement, line-relative z), price never ranks. `likelihood` = the old rank-by-win-probability builder (rollback). |
| `HFPTS_QUOTAS` | `off` (default) / `on` | `on` reserves places per market class and caps legs priced under 1.30 at 40% of a slip. Off by owner decision 2026-11-02. |
| `HFPTS_ZW` | number, default `0.08` | Weight of the line-relative z-score in the pattern ordering. |
| `HFPTS_ALLOWLIST` | `on` (default) / `off` | The 2026-11-02 directive's market list: only those markets are bookable, and Goal Bounds, 1X2-1UP and First Goal are priced. `off` = the reference engine (used by the parity tests). |
| `HFPTS_EDGE_CEIL` | number, default `0.08` / `off` | A stats-over-market gap above 8 points is clipped to 8 (not rejected) before the blend. |
| `HFPTS_LINE_CAP` | share, default `0.25` / `off` | No single market line fills more than 25% of a slip (BTTS/GG exempt). Was 40% until the 11-02 review (Both Halves Under 1.5 No was 38-40% of five slips). |
| `HFPTS_SCRIPT_CAP` | share, default `0.60` / `off` | Goals-volume legs (goal lines, Goal Bounds, team/half goals, Both Halves Under 1.5 No) fill at most 60% of Top best and Bankers: one game script must not carry the board. |
| `HFPTS_COVERAGE` | `on` (default) / `off` | Every allowed market with a pattern-qualified candidate gets one slot (up to 30% of a slip), rarest market first. 1UP, Draw No Bet and First Goal may qualify for this slot only, at a 55% hit floor (they sit at 45-65% by nature). |
| `HFPTS_CORE` / `HFPTS_CORE_EV_MIN` | `hybrid` (default) / `order`; default `-0.035` | Core codes rank by acca score (likelihood) and take only legs with expected value >= -3.5%. `0` left 7 of 10 Core codes empty on 11-02. |
| `HFPTS_KO_SPLIT` | `median` (default) / `fixed` | Morning / Evening KO = earlier / later half of the Top best 40 by kickoff. `fixed` restores 10:00-14:00 / 14:00+ UTC. |
| `HFPTS_FIXTURE_FILTER` | `on` (default) / `off` | No women's matches and no side with < 6 played games (table; no table: < 5 recent rows). |
| `HFPTS_SD` | `stats` (default) / `all` | The pattern gate's source-spread test reads the stats sources only; `all` restores the old market-inclusive spread. |

Other 2026-11-02 changes: E10 keeps one season (365 d) of the 25-match history rows (the 5-10 row block still uses 120 d); DNB / AH / whole lines (push markets) gate down to the pattern EV floor (-6%) in pattern mode; the verifier prompt (`sfpt-verifier-v4`, 2026-11-04) asks Sonnet to weigh the odds against its own read of the fixture (`leg.odds` vs `model.fair_odds` / `ev`) and lets it MODIFY to a market with higher OR lower odds (the alternatives list always offers both sides; targets stay gated, allow-listed and inside 1.25-2.50), and to REMOVE capped-edge, negative-EV legs, and legs refilled after a REMOVE/MODIFY get up to two extra review passes (`analyst.passes`). Total corners: 32 of 195 fixtures offer them and 55 of 60 priced Overs fail only the 2-point stats-over-market gap (the model finds the line fairly priced) - not a data gap. **2026-11-04 owner decision:** corner totals are exempt from the 2-point gap (stats must still not sit below the price); `HFPTS_CORNER_GAP=on` restores it (`gap_ok` in the engine). Ranking stays hybrid (pattern for the big slips, likelihood/acca score for the `*_CORE` codes). Share-API acceptance proven 2026-11-04 for Excluded Goals, 1UP, First Goal, Draw No Bet, Home Team Total Corners and Corners Over/Under (six single-leg probe codes re-read from SportyBet, all stored as booked). Themed slips are exempt from the 12-per-type booking cap (`reprice.ts` `typeCapExempt`).

**Settlement note:** legs whose `contract_market_type` is `sfpt_*` have no exact contract type; `tools/settlement/book_as_grade.py` settles them from the booked market text (`book_as`). A market it does not know, or a missing half-time / corner count, is reported unsettleable, never guessed.

## Steps
1. Build the sidecar (daily_run step 1).
2. Run the engine: `python -m tools.hfpts_selection_engine run --date <date> --sidecar <sidecar> --inputs <inputs> --now <ISO time> --out <dir>` (same arguments as the old engine; the worker passes them). Confirm the exact entry point with the file's `--help`.
3. If `ORACLE_VERIFIER=on`, the engine calls the Sonnet verifier on the shortlisted legs and applies the verdicts under the rule below.
4. Run `tools.oracle_verify`, book, render and settle as in `workflows/daily_run.md`.

## Sonnet verifier: the asymmetric safety rule
The verifier may only make a verdict stricter. Plain English: Sonnet can say "remove this leg", "move it to another priced market of the same match", or "lower it (Elite only)", but it can never rescue a leg that the deterministic rules already removed.
- A deterministic hard REMOVE (a rule failure such as stale data, a banned market, kicked off, price missing) is final. A Sonnet KEEP or MODIFY on that leg is ignored and logged.
- Sonnet may turn a deterministic KEEP into MODIFY or REMOVE, citing evidence keys that exist in the packet. A non-KEEP verdict without cited evidence is treated as KEEP.
- Sonnet never adds a leg and never changes a number.
- If the CLI is down, times out or returns junk, the board ships on the deterministic verdicts alone (`analyst.status` = `unavailable` or `partial`, with a reason). The report shows "Sonnet verifier: not available (reason)" and the warning that the legs it did not read shipped without the verifier check.

## Expected Output
A board and slips as above, `analystStatus` in `engineMeta`, and the usual HTML report with Top best 40, Core + Full codes per slip, and P(all win) with combined odds on each code.

## Edge Cases & Known Constraints
- **Automatic fallback:** if the HFPTS engine crashes or writes an invalid slate, the caller runs the old engine once with the same arguments and records the cause. No second retry. Both failing gives the NO-BET card plus an alert.
- **Contract limits that still bind:** the slate schema caps `selectedRows` at 39, so the 40th Top-best-40 leg lives in the method file's `slips.TOP39` only unless the schema is relaxed. The renderer's board ceiling is raised to 40 for HFPTS boards (`render_directive.py`); `contract/method_params.json` (`caps.max_picks`) is deliberately not edited.
- **Renderer hard requirements:** `analyst.verdicts` must be an object, not a list; all slip keys must exist as lists; `method.calibration` must exist; a null in any printed field fails the page check `noPlaceholders`.
- **Settlement:** `*_CORE` slip keys look like an extra slip kind to the settlement code; see `docs/method/HFPTS_ENGINE.md` (the `*_CORE` row of the extensions table).
- **Rollback:** set `ORACLE_ENGINE=python` and `ORACLE_VERIFIER=on`, then restart the `OracleWorker` Windows service (Servy-managed, admin shell). That returns to the old engine with its Sonnet review on. Check the worker log after the next 06:00 WAT chain.
- **Data is never a blocker:** a missing key means use the Playwright / Google AI Mode fallback tier (CLAUDE.md rule 6), not a stop.


## Directive 2026-11-02 (market list and slips)

- **Markets:** only the owner's list is bookable (DNB, 1UP, Home/Away or Over 2.5, FH/SH Over 0.5/1.5, Over 1.5/2/2.5/3, Goal Bounds 3-5+ / 2-5+ / Home 1-3+ / Away 1-3+, Win Either Half, BTTS Yes, corner Overs, Both Halves Under 1.5 No, AH Away +0.5 / Home +1.0 / -1.0, Double Chance 12 / 1X / X2, Excluded Goals 0 / 1, First Goal). The list is `ALLOWED_RULES` in `tools/hfpts_selection_engine.py`, keyed by SportyBet market id.
- **Band and cut-off:** odds 1.25 to 2.50; fixtures within 25 minutes of kickoff are skipped.
- **Slips (10):** Bankers Core (15), Top best 40, BTTS/GG, Goals (up to 50, real-xG fixtures only), Corners, Halves, Defence & Results, Random 25 (seeded draw from Top best 40), Morning KO and Evening KO (both cut from Top best 40). Each has a `*_CORE` code. The old DEFENCE, SPECIALS and XG_BACKED slips are gone.
- **Goals first:** a goals leg with p_comb >= 65% (or stats >= 65% and above the market) sorts ahead of every non-goals leg.
- **Known caveat:** 1UP and First Goal are priced from the Poisson goal process; recent rows only know full-time and half-time scores, so their frequency sources are lower bounds or proxies. Booking labels for Excluded Goals, 1UP and Next Goal on the SportyBet page (DOM path) are not live-verified.

## Sharp plan (2026-11-04, owner-approved overrides)
Each step ships behind a flag, default off, shadow-tested first; one PR per step; the owner approves any flip.
- **Step 1 - Core EV floor (Core slips ONLY, owner override).** `HFPTS_CORE_EV_MIN` (default -0.035, target -0.01) is the floor in force. `HFPTS_CORE_EV_SHADOW` (default -0.01) is reporting-only: every `*_CORE` entry in `slips_meta` carries `ev_shadow` = {floor_now, floor_shadow, core_now, core_at_shadow, dropped, still_fills}. Flip by setting `HFPTS_CORE_EV_MIN=-0.01` once `still_fills` is true for the Core codes. The main pattern pool keeps its -6% floor. Slip legs now also carry `fair_odds` = (1-push)/p_win for the price guard (step 2).

- **Step 2 - Price guard (Core slips ONLY, owner override).** Core slip legs carry the engine's `fair_odds`; `reprice.ts` compares the live price with it. `ORACLE_PRICE_GUARD=off|log|on` (default `log`): `log` writes `[price-guard] LOG ONLY, would drop ...`, `on` drops the leg as `PRICE_BELOW_FAIR` with the numbers in the drop detail. Full slips are untouched. A Core identical to its Full is booked once under the Full key, so the guard does not see it.
- **Step 3 - stat logic (all default off).** `HFPTS_SRC_GROUPS=on`: the last-5 rows, the form-goals model and a proxy / mirrored xG count as ONE recent-form voice in the source count (`eff_n_src`) and the 80% agreement test. `HFPTS_RANK_SHRUNK=on`: `pat_F` / `pat_agree` read the small-sample-shrunk frequency instead of the raw one (the hit-rate test already reads the shrunk blend). `HFPTS_EDGE_REJECT=0.15`: a stats-vs-market gap above 15 points sends the leg to data review (`DATA_REVIEW(...)` in the reason) instead of being clipped onto the board.
- **Pattern signals v2 (2026-11-04, all default off; `tools/hfpts_pattern_signals.py`, `docs/method/HFPTS_PATTERN_SIGNALS_V2.md`).** Ranking / Core probability only: odds band, caps, allow-list, `pat_ok` and every EV floor are untouched. `HFPTS_PS_EB=on`: the pattern frequency (`pat_F`) is an empirical-Bayes estimate of the deepest history window (season rates > long corner rows > last 5), H2H at half weight, shrunk `HFPTS_PS_M` (default 8) pseudo-games toward 0.5 x market + 0.5 x league rate. `HFPTS_PS_STABLE=on`: the frequency term is the mean of that estimate and the weakest window (last 5 / season / venue / long), so a last-5-only streak ranks below a pattern that holds everywhere. `HFPTS_PS_TREND=on` (`HFPTS_PS_TREND_W`, default +0.10): adds w x (last-5 estimate - full-history estimate). `HFPTS_PS_CAL=on` (`HFPTS_PS_CAL_AB="a,b"`): `cal_p` = sigma(a + logit(p_mkt) + b x (logit(p_comb) - logit(p_mkt))). With any flag on, legs carry `sfpt.ps`. Backtest: `python -m tools.hfpts_pattern_backtest --from <d> --to <d> --out .tmp/ps_bt [--reuse]` (archived snapshots + recorded results). Result (12 slates, 8,414 graded legs): none of the four helps (shipped-leg excess over the market +1.0 pts base, every flag <= that, intervals straddle zero; the fitted calibration map puts ~0 weight on the engine's deviation from the price), so all stay OFF. Nothing flips without the owner.
- **Step 4 - verifier powers (both default off).** `ORACLE_VERIFIER_CONTEXT_REMOVE=on`: a REMOVE citing two or more independent `context.*` topics is accepted (never a MODIFY, never an upgrade). `ORACLE_VERIFIER_DATA_VETO=on`: each packet carries an `integrity` block (mirrored / proxy xG, women's or non-senior label, single-game sources, implausible gap, odds out of band) and a `DATA_SANITY` REMOVE / MODIFY must cite a flagged `integrity.*` key; every non-KEEP verdict is also written to `verifier_verdict_log_<date>.jsonl` next to the method file. Not done: adding legs, fixture swaps, a second pass after lineups (owner declined or out of scope).
