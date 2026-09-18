# ORACLE — NEXT-SESSION PROMPT (research-first, then implement ALL pending items)

Copy everything below the line into the next session.

---

ORACLE — PENDING-BACKLOG RESEARCH + IMPLEMENTATION SESSION (research-first, one session, todo-list driven)

## CONTEXT FILES (read first, in this order)

1. `C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\handoff.md` — read the **top banner (line 1)** and then the **"⏳ MASTER PENDING LIST — NEXT SESSION PICKS UP HERE (2026-09-17 EOD)"** block at the **END** of the file (it supersedes the 2026-09-08b list at line 3175). Also read SESSION 2026-09-17 and 2026-09-17 (cont.) for what just landed, plus the corpus-facts block.
2. `C:\Users\HP PC\Documents\ORACLE\oracle-prompt-v3.md` (224 lines — the v3 hard rules; esp. G-10 V-1/V-2/V-3, D-6/F-8, H-5/H-6/H-7, X grades, B-6, W web-gate).
3. Regression corpus (READ-ONLY): `C:\Users\HP PC\Documents\ORACLE\evid\` (`tally2.txt`, `tally2_board.txt`, `index.txt`, `prices_sel*.txt`, `owner_prices.txt`, `sum/ cats/ dec/ scans/ fx/`). The in-repo frozen subset is at `packages/engine/test/fixtures/evid/` + `MANIFEST.sha256`.
4. Delivered seams — **do NOT re-implement, extend only**: `packages/engine/src/marketsV3/familyLadder.ts` (`familyLadder` + `parseV3TallyMode` + `pivotValueGuard` + `applyPivotValueGuard`); `marketsV3/dataConsumption.ts` (`normaliseScoringSide`, `validPer90`/`validRate`, `scoringN`, `suppressionConfluence`, `htIneligible`, C3-tightened `cornerConfluence`); `marketsV3/oracleBetMarketEngine.ts` (familyLadder stamp, `EngineOptions.webGateBlocked`, E4 stake block, `selectLumpedSlate` re-seat); `packages/runtime/src/validationHarness.ts` (V-1/V-2/V-3 + quarantine); `runtime/src/top39Pipeline.ts`; `runtime/src/confidenceGrade.ts`; `runtime/src/webGate.ts`; `runtime/scripts/render_top39_html.py` (V-HARNESS badge + QUARANTINE section); `packages/notify/src/telegramRetryPolicy.ts` + `telegramDocument.ts` (TLS egress); `apps/booking/src/marketMap.ts` + `apps/booking/probe_gb_bh.mjs` (TODO-1b); `packages/engine/test/analysis/loadEvidCorpus.ts` + `evidReplay.ts` + `test/evidCorpusReplay.test.ts` (E11).

## STATE (verify first — re-run the suites; do not trust this text)

HEAD `832b2d0` == `origin/main`, tree clean. Dists rebuilt 2026-09-17 23:50; both Servy services restarted 23:51 (after dists). `ORACLE_V3_TALLY` and `ORACLE_V3_HARNESS` are **unset ⇒ shadow**. Suites: engine 63 files/1307 · runtime 53 · worker 16 · booking 2/68. Delivered: TODO-0 `8211206` · E1 `1c2b6ef` · E2 `1892fa3` · E3-pure `21a3339` · E3-wiring `99f9e6f` · E4 `3777b2e` · E5 `f2d2d7a` · E6 `024a8dd` · E7+E9 `f4d93be` · E8 `fd8fa02` · TODO-15 `f5ef150`+`f7ddfe3` · atomic-replace heal `a951830` · E10 `fe91533` · E10b `924ec20`+`a441a4a` · E11+TODO-1b `2bcfc28` · handoff `832b2d0`.

## PHASE 0 — RESEARCH PASS (do this BEFORE implementing; web_search may be 402-blocked)

Run these queries. If `web_search` returns 402, mark **BLOCKED-with-query**, try direct-fetch salvage, and **NEVER fabricate citations**. Record each finding with its source URL in the handoff.

**R-A (P5 — P8 token harvest, HIGHEST research value).** The scraper probes ~16 candidate names against the no-auth host and all miss; `goalMinutes`/`injuries` are `false` in 90/90 lake fixtures.
 - `"sportybet api" SIR token header authentication sportradar`
 - `sportradar soccer "SIR" token api goal minutes injuries`
 - `sportybet factsCenter api getOddsKey product sportradar gismo token`
 - `sportradar soccer extended api goal scorers minutes endpoint`
 - Before researching, grep the lake for an unused goal-minute histogram field in existing `stats_season_*` payloads, and check whether `gismo.sportradar.com` / `api.sportradar.com` soccer-extended fixture-summary endpoints are reachable without credentials.

**R-B (P6 — media-enrichment team-name matching, 0 matched).**
 - `fotmob api team name matching fuzzy normalisation football`
 - `sofascore api team search endpoint fuzzy match football`
 - Look specifically for team-name alias/normalisation tables (FC/CF/abbrev/accents) that would lift the 0/398 match rate.

**R-C (P7 — Step-6 endpoint usage).** For the 62 non-CONSUMED templates in `.tmp/endpoint_matrix.json`, research which SportyBet subtabs are redundant vs which carry unique signal:
 - `sportybet api subtab values football statistics possessionValue`
 - Determine which endpoints are genuinely unused upstream (safe to document as deliberately-unused) vs a real wiring gap.

**R-D (P1 — shadow⇒live risk).** Confirm enforcement semantics before flipping:
 - `telegram bot api 429 retry_after best practice` (confirm the shipped `telegramRetryPolicy.ts` bounds match current guidance)
 - Re-read `oracle-prompt-v3.md` G-10 to confirm the quarantine (owner Option B) semantics are consistent with the frozen prompt, which was written fail-closed. **If the prompt text and the shipped behaviour disagree, UPDATE THE PROMPT TEXT** — do not leave a silent divergence.

**R-E (P9 — F1 CLV).** `benter CLV closing line value betting model` — for the F1 cancel/CLV ledger behind the coverage bar.
## PHASE 1 — TODO LIST (execute in order; one todo per item; live checklist; after EVERY slice commit + push + rebuild dists + restart BOTH Servy services, verifying StartTime > newest dist mtime)

**TODO-P1 (DO FIRST — highest impact, unblocked).** Flip `ORACLE_V3_HARNESS=live`, then `ORACLE_V3_TALLY=live` **per stage** (GOALS → HT → E4 stakes → E5 pivot demotion), never all at once. `parseV3TallyMode` in `familyLadder.ts` is the single parse point — never re-parse the env elsewhere. For each flip: run one full daily cycle, diff the board vs the pre-flip board, record the seat-count deltas in the handoff. A row-scope V-2 failure must now quarantine only that row (card still ships, `PARTIAL` badge + QUARANTINE section); a board-scope V-1 divergence must still block. Verify both ways with a deliberately corrupted fixture.

**TODO-P2.** TODO-1b over/under re-probe on a SECOND fixture: `node apps/booking/probe_gb_bh.mjs <another-detail-url>`, diff the `Both Halves Over 1.5` vs `Under 1.5` cells (they were byte-identical on fixture 1 — either a SportyBet quirk or a shared-wrapper selector bug). Fix the selector/disambiguation if needed, add the second capture as a fixture, then watch the first live `gb_*`/`bh_*` pick bind → code → settlement.

**TODO-P3.** TODO-C board-count confirmation — present the owner with the facts (44 board rows in the corpus; 33 selected market rows / 90 fixtureReports / statusMix 56-25-3-6 on 09-17; `outputSize` 50; retired 39/50) and get the authoritative count. Non-blocking; do not gate anything on it.

**TODO-P4 (BLOCKED until the owner supplies the 39 picks).** Step-7 owner 39-fixture report: assert each owner pick is analyzed; diff owner-pick vs engine-pick (agree / override + the data reason); deliver as text. Build the report generator so it runs the moment the input file lands.

**TODO-P5.** P8 token harvest, driven by R-A. If R-A finds a reachable feed: wire it, add manifest rows + a parity lock, and surface a real H2H first-half HT indicator + an availability term. If R-A finds nothing reachable: record BLOCKED-with-query + the exact command evidence and move on — do not fake the term.

**TODO-P6.** Media-enrichment team matching, driven by R-B. Target: lift SoFascore/FotMob/Google-AI from 0 matched using a name-alias normaliser, with a test fixture per alias class (FC/CF/abbrev/diacritics).

**TODO-P7.** Step-6 gap closure, driven by R-C: for each non-CONSUMED endpoint, either wire it (manifest row + parity lock) or record WHY it is deliberately unused. Separately, investigate the `cats/` 89/120 catalogue-capture gap (31 fixtures with no capture) — same root, other end.

**TODO-P8.** Side-skew watch (report-only): recompute `sanityGates.sideSkew` across the last N days; if it persists, feed into the A4 side-bias audit as a CALIBRATION input, never a gate.

**TODO-P9.** Backlog in owner-value order: A7 calibration auto-tighten · C1 STE100 pass · D1 full turbo hook run · B5 cards pricing · player-props beyond shots · F1 cancel/CLV (Benter CLV ledger, behind a coverage bar; driven by R-E).

**TODO-P10.** Handoff update + session close: flip each delivered item to DELIVERED with commit hashes + test counts; append the session entry; update the MASTER PENDING LIST; fix the top banner.

## GLOBAL RULES

`ORACLE_V3_TALLY`/`ORACLE_V3_HARNESS` shadow until each stage passes its own gate. Input-correctness fixes may land ungated; behaviour mutations (stakes/demotion/live seats) stay behind flags. Full suites green before every commit (engine ~63/1307, runtime 53, worker 16, booking 68). No fabricated prices/predictions/headers/timestamps. Update the handoff at the end.

## SHELL/REPO MECHANICS (learned the hard way)

Run `pnpm exec biome format --write <files>` before committing (editor-written files arrive CRLF and biome rejects them); use SINGLE-LINE `git commit -m`; verify exact bytes before anchoring edits; **NEVER use `editor insert_line` at a computed EOF number — it split an object literal twice last session; anchor on unique text instead**; renderer `.py` edits need `python -m py_compile` + a scratch-date smoke render then DELETE the scratch artifacts; `search_codebase` times out and `rg` is not installed → scoped `Get-ChildItem | Select-String`; `.claude/worktrees` symlink recursion hangs naive globs 300 s+ → explicit paths, depth-1 non-recursive; rebuild dists AND restart both Servy services after every engine/runtime slice; `web_search` may be 402-blocked → BLOCKED-with-query, direct-fetch salvage allowed, never fabricate citations.