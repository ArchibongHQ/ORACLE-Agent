# ORACLE — Implementation Checklist (Engine + Audit Programme)

Owner-facing checklist for the "improve/optimise the deterministic engine + build the
independent audit report" programme. **Every item closes only when its DoD passes**:

- `pnpm turbo run typecheck test build && pnpm exec biome ci .` green
- `python -m pytest tools/ -q` green (plus `tools/oracle_audit` once it exists)
- a **replayed before/after** on the same date via `ORACLE_NOW_UTC`, delta reported not asserted
- every new behaviour behind a tri-state env; `off` byte-identical to the previous release

Status: ✅ done · 🟡 in progress · ⬜ todo · ⏸️ blocked on data

> **▶ Episode-2 plan landed 2026-09-28 (planned, not executed — no code changed): see Workstream D below.** Full plan in the `handoff.md` banner **EPISODE-2 IMPLEMENTATION PLAN**. Output 3, Output 4, the §7.5 mini-ACCA and the 10-leg all-rows acca are **removed by owner ruling**; their existing surfaces are to be retired, not re-added.

---

## Workstream A — deterministic engine

| # | Item | Status | Notes / evidence |
|---|------|--------|------------------|
| E1 | **Ingestion plausibility gate** (`matchPlausibility.ts`) — R1 total≥12, R2 HT/FT order, R3 shape, R5 league clusters, R6 soft≥8 (**shadow**), R7 all-lost fallback, R4 HT backfill with **per-field provenance** | ✅ | Live: 1507 boxes → 22 excluded, 44 soft-flagged, 832 HT inferred, 0 all-lost. Wired at the single funnel + mirrored in the V-1 harness + `md_screen_report.mjs`. |
| E1b | **Feed-corruption census** — exclusion ledger, league/date clusters, λ before/after, shipped as `mdScreenCensus` | ✅ | Live: `mode=on, screened=116, excluded=22, flaggedOnly=44, htInferred=832`, rules `MD-TOTAL-HARD=22; MD-TOTAL-SOFT=39`. |
| E2 | **`TALLY_SLOTS` commensurability** — `G9/G9b` (trimmed recent-MD hit-rate, one slot), `G10` (SOT), `G11` (venue splits), `U5`, `N5`, `T5`; stamp 3.0→3.1 | ✅ | Denominators 8→11 (goalsOver), +1 each for goalsUnder/bttsNo/teamOvers. Live: 24/33 picks carry a new indicator. |
| E3a | **Line-relative slot scoring** — make the goals slots read at the candidate's OWN line instead of frozen 2.5/3.5 thresholds | ⏸️ | Instrument shipped (`tally_probe.mjs`). Day 1: **n=1 comparable** ⇒ `INSUFFICIENT SAMPLE (n<20)`. Needs daily accumulation + a bundle-level probe. |
| E3b | **Portfolio policy** — boring-edge volume layer, tail cap (≥4 corroborations + real xG), no acca >4 legs, variance tiering, skip sub-1.09 | ⬜ | Rides on renderer/slip, not the engine. `bankroll_montecarlo.mjs` arbitrates. |

## Workstream B — audit package (`tools/oracle_audit/`, Python, shadow)

| # | Item | Status | Notes |
|---|------|--------|-------|
| C1 | Promote `oracle_indep_*.py` into `tools/oracle_audit/` — **Python for genuine independence** | ✅ | 8 modules, 3.4k lines: `audit_run` (runner) · `audit_model` (own joint scoreline/corner/card model + de-vig) · `audit_markets` (market pricers) · `audit_signals` (corroboration library) · `engine_ref` · `slots` · `classify` · `divergence`. Live 2026-09-27: 478 sidecar events → 159 analyzed, 104 candidates → 39 selected. |
| C2 | Inputs: sidecar = THE DATA; artifact + page = cross-reference only | ✅ | `load_events` reads `.tmp/fixtures/sportybet_today.json` only. The engine's artifact is loaded by `engine_ref` and used for QUOTES/verdicts, never for a probability, odds or threshold — the separation the module header states and the independent model requires. |
| C3 | Artifacts: `oracle-audit-{date}.json` (+`.html`), divergence JSON/HTML, `-diff.json` with named reason codes | 🟡 | Written live: `oracle-audit-{date}.json`, `oracle-audit-{date}.md`, `oracle-market-divergence-{date}.json`. Remaining: the HTML renderer (C5) and a `-diff.json` carrying named reason codes. |
| C4 | Optional sampled independent odds re-check (opt-in, never synthesised into consensus) | ⬜ | v1 needs zero new scrape. |
| C5 | Renderer `render_audit_html.py` — `esc()`, full-value `<details>` blocks, Telegram budget + `-part{i}of{n}` | ⬜ | Today's output is Markdown (`audit_run` writes `oracle-audit-{date}.md`); same conventions as `render_top39_html.py` still owed. |
| C6 | Delivery `scripts/send_audit_report.mjs` + `reportFiles.ts` registration **after** the board | ⬜ | Mirrors `send_top39_report.mjs`. |
| C7 | Worker wiring ~09:45 WAT, **fail-open**, `ORACLE_AUDIT=off|shadow|on` (default shadow) | 🟡 | The runner's own tri-state exists (`ORACLE_AUDIT_STEP0`, default shadow, unrecognised ⇒ safe shadow) and `ORACLE_NOW_UTC` replay is honoured. The worker slot + fail-open wiring is not built. |
| C8 | Tests: audit maths pytest, **golden parity** (de-vig delta 0, grid delta <1e-9), renderer regression, CI step | 🟡 | NEW `tools/oracle_audit/test_audit.py` (27 tests, 2 skips). **de-vig delta 0 is REAL, not assumed**: the audit used PROPORTIONAL de-vig while the engine uses ADDITIVE (`markets/devig.ts`) — up to ~5pp apart on a skewed three-way, larger than the 2pp edge gate — so the audit was aligned to the engine's convention and the golden vectors now assert exact equality. Not yet pinned: grid parity <1e-9 (needs a frozen fixture pair) and a renderer regression (no renderer yet). |
| C9 | **Anti-drift**: every audit candidate carries the engine's `tallyScore`/`tallyContext`/`conf`/vetoes beside its own count | ✅ | `engineSlots` (the TALLY_SLOTS mirror, pinned against `marketTally.ts` by test) + `step0` quotes the engine's own numbers verbatim with a NAMED reason code. Live census: `agree 1 · silent 44 · disagree 59 · slot-map 54 of 104`. |

## Workstream C — prompt

| # | Item | Status | Notes |
|---|------|--------|-------|
| P1 | `oracle-prompt-v4.md` — re-point to the sidecar (A1–A3), λ canonical + delta (A4), de-vig parity (A5), slot-registry counting (A6), seat-first tiers (A7), engine-law verification (A8–A9), shadow-only recalibration (A10), STEP 0 engine cross-reference (A11), delivery note (A12) | ⬜ | v3.0's structural gains (hygiene step, mispricing report, stake policy, learning loop) are kept. |

---

## Verification log (chronological)

| Date | Phase | Result |
|------|-------|--------|
| 2026-09-27 | E1 + E1b | engine tests green (+6 new); runtime 908/908; live census + full replay |
| 2026-09-27 | E2 | engine **1441/1441**, runtime **908/908**, lint/build clean; replay `analysisVersion=3.1`; 24/33 picks carry new indicators |
| 2026-09-27 | E1c (G1 re-based) + C-audit | engine **1477/1477**, runtime **908/908**, tools pytest **665 passed / 3 skipped**; audit runs end-to-end on the live sidecar (478 events → 159 analyzed → 104 candidates → 39 selected; STEP 0 `agree 1 · silent 44 · disagree 59`; divergence 9,691 priced selections, 257 blind spots at the n≥3 bar). **4 real audit bugs found and fixed by the new tests**: de-vig convention mismatch vs the engine (proportional → additive), `classify.market_class` filing Corners/Cards labels as "Total O/U", case-sensitive CONTEXT_SIGNALS markers (3 half-λ signals silently counted as independent evidence), and `market_token("over25")` → `over:25` (a false disagree on any row carrying marketType without its label). |
| 2026-09-28 | E1d (Episode-1 panels in delivered HTML) | Four report-only census panels wired into `render_top39_html.py` (`_episode1_panels`, inserted between the harness and web-gate sections); verbatim-quote + stated-absence round-trip tests added (`tools/test_render_top39_html.py` +2); tools pytest **667 passed / 3 skipped**; renderer `ast.parse` clean; commit `e10675b`. |


**Known pre-existing flake (flagged, not buried):** `test/pricerParity.test.ts` failed once
during a full engine run; passes in isolation and on full re-run. E2 adds no markets and
touches no pricing path.

| E4 | **Grade starvation + veto calibration** — measure high-tally rows graded C; join `vetoCensus.samples` × settled ledger into a shadow report | ⬜ | Evidence: live row0 = tally 6.46 / 8 indicators / **grade C**. Reuses `calibrationAutoTighten` tri-state + tighten-only. |
| E5 | **Mispricing / divergence product** — per-fixture × per-market de-vig vs grid (pp), "book blind spot" tags, `oracle-market-divergence-{date}.json` | ✅ | `divergenceReport.ts` in-engine (`ORACLE_DIVERGENCE`, default shadow) + `market_divergence_report.mjs`. Guard pinned by tests: never enters `TallySide`, never a seat input. Live 2026-09-27: 107 examined, 78 groups, 0 blind spots at the n≥3 bar. |
| E6 | **Backtest loop** — per (grade × tally bucket × family × corroboration band) n/win%/ROI/CLV + calibration honesty gate | ⬜ | Infra exists (`clvLedger`, `slateSettlementBridge`, archives). Needs ≥200 settled rows. |
| E7 | **Timing** — (c) `BETTABLE BY` chip + still-to-play split **now**; (a) measure sidecar completeness at an earlier slot before moving the cron | ⬜ | (b) two cards rejected: amends the SINGLE-DELIVERY LAW. |
| E8 | **Slip construction** — flat-stake singles by grade, 2–4 leg builders from independent fixtures, publish modelled joint probability | ⬜ | Artifact/render change only; engine untouched. |
| E9 | **xG coverage gate for tails** — `P(over)<0.6 ∧ xgBlended=false ∧ scoringN<SHRINK_N` ⇒ display-only/watchlist | ✅ | `nullMap.ts` `tailGuardVerdict` (ORACLE_TAIL_XG_GUARD, default shadow): fires on circular λ at ANY probability, or P<0.6 ∧ no real xG ∧ scoring n<3. Stamped on candidates pre-selection; shadow records only. |
| E1c | **Price-integrity census** (G1) — shipped price vs catalogue twin, |Δ implied| pp bar, mode-gated quarantine. **RE-BASED 2026-09-27**: the typed `odds` blocks arrive as EMPTY placeholders on the delivered feed (`ou25 shape: plain {over} on 0/144 fixtures`), so the fixed-key half alone had ZERO coverage on the real path — the PRIMARY population is now the SHIPPED candidate rows vs `scanCataloguePrices`, with the fixed-key pass kept and its coverage reported as a visible count | ✅ | Live 2026-09-27: candidate=107 fixedKey=0 **match=107 mismatch=0** — every shipped price appears in the book (verified, not assumed). `ORACLE_PRICE_INTEGRITY=on` quarantines at the eligibility gate; `off` computes nothing. |
| E1d | **Census panels in the delivered HTML** — the four Episode-1 report-only panels (Feed-Corruption Census/E1b, Price Integrity/G1, Mispricing Report/G2, Null Map/G3) rendered inside `oracle-top39-bets-{date}.html`, quoting their artifact censuses verbatim | ✅ | `render_top39_html.py` `_episode1_panels()` wired between the harness and web-gate sections; report-only — no pricing/gating/selection path touched. Missing artifact key ⇒ stated one-line "Not computed this run" absence, never an empty table (same law as the `mdScreenCensus` passthrough in `top39Pipeline.ts`). Round-trip tests: `tools/test_render_top39_html.py` +2 (present + flag-off states), tools pytest **667 passed / 3 skipped**. Commit `e10675b` (2026-09-28). |
| 2026-09-28 | CI closure: `python-tools` job + lint + E11 corpus line-ending repair | New `python-tools` CI job (the `pytest tools/` DoD gate — never ran in CI before; 8a1fa7f). The 09-27 lint red was hidden by **turbo cache replay** — `turbo run lint --force` exposed real biome errors, fixed with safe fixes in 8 files, no behaviour change (f347fbc; lint 10/10, typecheck+test 30/30, build 11/11). Last red step was `evidCorpusReplay` 6-entry drift, **CI-only**: `.gitattributes` pins `eol=lf` (index = LF) but the six `evid/` `.txt` files sat CRLF in the Windows worktree and `MANIFEST.sha256` had been regenerated from those CRLF bytes (`index.txt`: CRLF hash `df928cea…` == manifest vs LF blob `cf85ea68…`). Repaired to LF-canonical (worktree normalised — zero content diff, files were already LF in the index — manifest regenerated over LF bytes, header now documents the rule + a CRLF-normalising regeneration command). New regression test `MANIFEST.sha256 hashes LF bytes …` + `sha256FileLf()`: replaying the CRLF incident fails LOCALLY (`expected [ 'index.txt' ] to deeply equal []`). engine **73 files / 1478 tests**. |

## Workstream D — Episode 2 — "the prompt as engine law" (plan authored 2026-09-28 · **NOTHING EXECUTED**)

> Full plan: the `handoff.md` banner **"EPISODE-2 IMPLEMENTATION PLAN"** at the top of the file. This table is the same 12 items, prioritised.
> **Removed by owner ruling (2026-09-28) — do NOT implement, and retire the existing surfaces:** Output 3 (best 5, odds ≥ 4.00) · Output 4 (best 3, 2.50–3.99) · the §7.5 mini-ACCA output · the 10-leg all-rows accumulator.
> **DoD for every row** = the plan's §9: `pnpm turbo run typecheck test --force` + `biome ci` + `pytest tools/ -q` green · `ORACLE_NOW_UTC` replayed before/after on the same date (delta shown, never asserted) · the item's switch `off` byte-identical · card proof · then commit → `pnpm build --force` → restart `OracleWorker`/`OracleBot`.

| # | Pri | Item | Depends on | Definition of done | Proof artifact |
|---|---|---|---|---|---|
| EP2-1 | P0 | **v6 prompt doc** — self-contained (no Output 3/4, no §7.5) + `<!-- PARITY:… -->` anchors for N=39, tier bars, caps, 5pp, MD 12/8, de-vig, half-split, ≤4 legs; **both** `promptDocParity.test.ts` re-pointed to v6; v5/v5.1 get superseded headers | — | both parity suites read v6 and are green; a one-number drift fails | drift drill output (fail → revert → green) in the session log |
| EP2-2 | P0 | **Retire Output 3/4 + mini-ACCA surfaces** (`bot:490-491,522-523` · `web/page:302-305` · `worker/dailyBatch:344` · `goalsAccumulator:326-327,358,386` · `crossBatchVeto:83-99` · `slateArbiter:55`) | — | zero delivered surface prints them; apps **and** packages compile | `git grep` census + a card render with no such section |
| EP2-3 | P0 | **`V-PI` / `V-DIV` / `V-NULL`** harness rules beside V-1/V-2/V-3 | — | all three PASS on replay; an injected drift fails | replay log + 6 new tests |
| EP2-4 | P0 | **Flip G1 + G3 live** (`ORACLE_PRICE_INTEGRITY=on`, `ORACLE_TAIL_XG_GUARD=on`) | EP2-3 | `mode:on`; harness-backed; delta zero or explained | before/after replay table |
| EP2-5 | P0 | **Corroboration published per pick** (count + reasons + quoted raw evidence) **+ candidate-enumeration funnel** (5b) | — | every pick shows `n/total` + an evidence block; the funnel reconciles arithmetically | card column + `<details>` blocks + `candidateCensus` |
| EP2-6 | P0 | **Selection Policy v2** — **goals-preference fill key**, tier bars A/B/C mapped onto `candTierIdx`, within-tier **corroboration-desc** ranking, combo penalty, **≤8/league-family**, outlier ≥4 corroborations, **N = 39** | EP2-5 | filled to 39 wherever data allows (never padded); census reconciles; owner signs the delta | `boardPolicyCensus` + the signed 10 → up-to-39 table |
| EP2-7 | P0 | **Kickoff gate stated + re-pool proof** (KO, `bettableBy` = KO − 45 min, still-to-play n/m) | — | two `ORACLE_NOW_UTC` replays show the drop **and** the replacement boarding | header line + boundary test |
| EP2-8 | P0 | **Step-7 slip & stake policy** — singles volume layer + ≤4-leg builders, **never >4 legs**, no Unders, stake by variance band; **kills the 10-leg acca** | EP2-5, EP2-6 | the booked ticket **is** the published slip; `legs ≤ 4` asserted in code | booking unit test + live ticket proof |
| EP2-9 | P0 | **Variance band** (low/med/high) on every pick, from `cls` + `lowVariance` + odds band + source sample | — | 100% of rows carry a band; a missing `cls` renders a stated absence | card column + band mix counts |
| EP2-10 | P1 | **Mispricing Report as co-primary** — ranked by `exploitability`, league-family × market-family aggregation, blind-spot list | — | the section renders; the "never a seat input" guard stays green | card section + engine guard test |
| EP2-11 | P1 | **Governance panel + caveats** — coverage N/N, quarantine list, outlier **rank-effect**, precision, independence assumption, unavailability, page-vs-engine anti-drift | EP2-3, EP2-5b | every numbered statement renders; the zero-skipped claim is computed, not typed | card panel + renderer tests |
| EP2-12 | P1 ⏸️ | **Step-9 learning-loop schema** (shipped **and** vetoed rows, closing odds, tier × corr-band × source-test × league-family slices); recalibration, E4 and E6 stay deferred | EP2-6 | round-trip schema test green; new fields written on a replay | settled-row diff; E6 still visibly blocked at ≥200 rows |

**Sequencing (from the plan's §10):** **S1** = EP2-1 / 2 / 3 / 7 / 9, then the EP2-4 flip — board unchanged, every `off` state byte-identical → **S2** = EP2-5 / 6 / 8 / 10 / 11 / 12 in **shadow only** (publish everything, act on nothing) → **S3** = the EP2-6 and EP2-8 flips with owner sign-off. Estimated ≈2.5 sessions including verification.

**First action when this workstream starts:** re-read the `handoff.md` banner (it carries the evidence table, the drift register and the omissions register), then run EP2-1 — the doc and its parity pins come before any behaviour change, so every later item has a law to point at.
