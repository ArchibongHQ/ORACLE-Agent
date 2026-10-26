# Fixture Intelligence Engine — holistic implementation plan

**Date:** 2026-10-25
**Status:** proposal — **nothing in this document has been implemented**
**Method state audited:** `contract/method_params.json` (`METHOD_VERSION 2026-10-19.3`, `seven: true`),
`docs/method/ORACLE_METHOD.md` §23, `tools/oracle_engine/` as committed at `3609901`
**Companion plan:** `docs/plans/OWNER_APPROVAL_PLAN_OCCAM_AND_1X2_2026_10_25.md` (the `p_min` / 1X2
investigation). §7 Phase 3 and decision D-7 say which items of that plan must land **before** this one.
**Evidence rule:** every code claim carries `path:line`. Every web claim carries a URL and a
verification grade (§10).

---

## 0. Read this page first

**The request, in four sentences.** The four analysed fixtures in the attachment (Club Brugge v
St. Truiden, Crevillente, Toulouse v Troyes, Viking v Tromsø) follow one repeatable method: poll ≥10
independent prediction sources, verify every claim against a >15-row granular stat matrix for both
teams, rank *all* candidate markets by a support percentage, then rate the pick KEEP or MODIFY and
compare it with the top-ranked market on price. The engine must do exactly that, per fixture, on its
own. A Python cron agent must feed it: news/enrichment, market agreement/contradiction, missing xG
and stats, and a veto that re-aims a pick at another market when the combined data disagrees with it.
This document is the holistic plan for that, to be approved or rejected as a whole.

**The one sentence.** ORACLE already has every *decision* component this method needs — the evidence
families, per-market SOP checklists, an Opus reviewer that can already
`KEEP | DOWNGRADE | VETO | SWITCH` to a priced alternative (`tools/oracle_engine/analyst.py:560-565`),
one pick per fixture, and a multi-platform prediction intake
(`tools/scrape_platform_predictions.py`). What it does **not** have is the method's *shape*: one
per-fixture intelligence document with ≥10 sourced claims and a ≥15-row stat matrix, one `support%`
number per market, and one rule that removes a contradicted market so the existing
one-pick-per-fixture logic re-aims the fixture by itself. This plan adds that shape — one intake, one
number, one exclusion — and nothing else.

**What will NOT change.** No second selector. No new rank objective. No new market pricing. No
reintroduction of 1X2 into the live universe (separate owner decision, plan A2). No fabricated
percentages. `tools/oracle_engine/` stays the only deciding engine; TS stays shadow.

**The four asks → the four deliverables.**

| # | Your ask | Deliverable | Phase |
|---|---|---|---|
| 1 | Implement the method, parameters and logic exactly as the fixtures demonstrate | `intel` contract + `support%` definition + alignment rule (§4) | 1–4 |
| 2 | Python cron agent: enrichment, market cross-check, xG gap-fill, veto/re-aim | `tools/fixture_intel/` agent + merge tool + cron (§5) | 1–2 |
| 3 | Audit how those analyses were done and encode the logic aggressively | 7 invariants (§1) + the four fixtures as golden cases (§7 Phase 6) | 0, 6 |
| 4 | Logic/process/ingestion over new knobs | §4.1 one intake / one number / one exclusion; §9 refusals | all |

**The judgement calls only you can make** are §11 (D-1 … D-7). Everything else is engineering,
sequenced in §7.

---

## 1. What the attached protocol actually is

Stripped of prose, the four analyses share seven invariants. They are behavioural requirements, and
each one is testable.

| # | Invariant | Evidence in the attachment | Failure mode if skipped |
|---|---|---|---|
| I1 | **One fixture, one clock.** Every analysis opens with fixture, competition, kick-off in UTC and local. | "#19 Club Brugge v St. Truidense VV 15:00 UTC / 16:00 WAT Pro League" | Wrong-fixture data: the transcript caught a `proprognozy.ru` page describing the *reverse* December fixture and discarded it |
| I2 | **≥10 independent sources, each quoted.** Named site, verbatim quote, stated pick or explicit "stats only". Outliers named, never averaged away. | 12-source table; Forebet's 2-2 flagged as a minority while Viking was 7-of-8 | One source masquerading as consensus; copied content counted ten times |
| I3 | **A >15-row matrix, both teams, venue-split, sourced.** Goals, xG/xGA, over-rates, BTTS, corners taken/conceded, possession, shots on target, H2H, position/PPG/form. | 17-row and 18-row tables, every row sourced | A "85% support" with no rows behind it |
| I4 | **Alignment tested per prediction; contradiction produces an alternative.** | Crevillente: AH −0.5 contradicted by a 40% cover rate and 5 draws in 10 → propose DC / DNB | Veto with no replacement (fixture dies needlessly) |
| I5 | **Every candidate market ranked by support %, best first** — not just the pick and its rival. | "Rank / Market / % Support" in all four | The engine can only defend the market it already chose |
| I6 | **KEEP or MODIFY, with a reason tied to a named stat.** | Brugge KEEP (away corners 5.8 > 3.5); Viking KEEP (3.5 > 2.5); Crevillente MODIFY | A verdict nobody can audit after settlement |
| I7 | **The pick is compared with the top market on price, not opinion.** | "+EV if odds ≥ 1.75" rows | Confusing "most likely" with "best value" |

**What the attachment does *not* do, and the engine must not copy.** The support percentages (85%,
75%, 65%) are written as if measured. They are not: no formula, no calibration, and the same 65% label
covers both a 3.5-corner average and a 13.0-corner projection. §4.3 therefore defines `support%` as an
explicit reproducible quantity and marks it **uncalibrated** until scored against settled outcomes.

## 2. What ORACLE already has — honest audit

The cheapest way to build the wrong thing is to duplicate what already exists. Six of the seven
components this method needs exist in some form. Each row states what exists, where, and how far short
of the method it falls.

### 2.1 The prediction panel — 60% built, wrong shape

| Fact | Evidence |
|---|---|
| A multi-platform prediction scraper exists, built on Perplexity Sonar, cached to `.tmp/platform_preds/{date}.json`, keyed on `{home_slug}` and `{away_slug}` | `tools/scrape_platform_predictions.py:5-11`, `:22-23` |
| It asks for 12 named platforms: Forebet, PredictZ, WinDrawWin, Soccervista, SportyTrader, Betimate, FootyStats, WhoScored, Tipstrr, Sports Mole, Sambafoot, Predict Galaxy | `tools/scrape_platform_predictions.py:43-47` |
| It extracts only three markets — `pred1x2`, `ou25Lean`, `bttsLean` — plus `dataFacts` | `tools/scrape_platform_predictions.py:56-60` |
| Fewer than 4 platforms ⇒ the stage reports `PARTIAL`; 0 ⇒ `UNAVAILABLE` | `tools/scrape_platform_predictions.py:23` |
| The cache is read by the **TypeScript** runtime only, and the web path treats an empty cache as a hard failure | `packages/runtime/src/oracleBetMarketSlate.ts:78-88`, `packages/runtime/src/webGate.ts:63` |
| **The Python engine never reads it.** A repo scan for `platformPredictions` returns 10 hits, all under `packages/**`, zero under `tools/oracle_engine/` | measured 2026-10-25 (Appendix A) |

**Shortfall.** (a) The live method books 17 families (§23.1), but the panel speaks only 1X2 / O-U 2.5 /
BTTS — the three markets the live universe deliberately does **not** book, because §23.1 removes 1X2,
DC, DNB, AH and Win-Either-Half. The panel is rich exactly where the board is blind. (b) One LLM call
reporting what 12 sites say is not independent-source evidence: no verbatim quote, no URL, so a copied
claim is indistinguishable from an original one. (c) It needs paid egress and never reaches the engine
that decides.

### 2.2 The stat matrix — 90% of the data, 0% of the artifact

| Data block | Where it already lands | Used by |
|---|---|---|
| Season scoring/conceding per venue (`stats.scoringConceding.{home,away}`) | sidecar (D3) | `market_sop.py:78-118` |
| Last-5 rows with venue/gf/ga/htGf/htGa (`stats.recentMatchDetails`) | sidecar | SOP screens, Recent5 family |
| H2H, standings, context (cards, fouls, referee, managers, travel, weather) | sidecar | `families.context_*` in `method_params.json` |
| Real vs proxy xG, with a rule that a derived row may never be credited as real | `tools/oracle_engine/xg_source.py:1-46` | five call sites incl. the λ ensemble |
| Corner groups and negative-binomial pricing | §20 / §23.6 | corner candidates |

**Shortfall.** The data is present but never assembled into one auditable per-fixture artifact with a
row count. Nothing can answer "how many independent data points did this fixture have?" —
`report.py:306-308` lists missing *blocks*, not matrix depth. The method's hard bar (>15 rows, both
teams, venue-split) therefore cannot be enforced, and a fixture analysed on 4 rows is ranked against
one analysed on 40.

### 2.3 The checklists — built, and better than the method's

`market_sop.py:1-44` implements a per-market checklist with pass/fail/na semantics and eleven reason
codes (`LOW_SCORING`, `CONSISTENCY`, `SLUMP`, `TEAM_BLANKS`, `AWAY_FORM`, `ROUTE_WEAK`, `BTTS_FORM`,
`GAME_STATE`, `EMPIRICAL`, `SPECIALS_SHORT`, `LOW_ENV`), thresholds in `method_params.json` `sop.*`.
The analyst prompt carries the same checklists in prose (`analyst.py:571-579`). **This is the part of
ORACLE the attachment's method should adopt, not replace** — the transcripts judge markets by exactly
these drivers, informally.

### 2.4 The ranking — exists, but it is not a support board

`k_f` (`directive_select.py:1392`) ranks STRONG-before-SUPPORTED, then raw green count (capped at 3),
then green share, then edge, then `p_vote`. Live gates read `contract/method_params.json:522-524`
(`veto_abs_gap 0.15`, `p_min 0.5`, `strong_min_flags 3`) through `directive.py:112-114`. There is no
market-vs-market percentage, and no quantity that combines "what the sources say" with "what the stats
say". The consequence is documented in the companion plan: the board is the residue of gates, not a
ranking of one stated quantity.

### 2.5 Veto and modify — implemented, but only by the LLM

`analyst.py:560-565` defines `KEEP | DOWNGRADE | VETO | SWITCH`, and SWITCH requires a `to` that is one
of the fixture's **already-priced** alternatives (`analyst.py:639-640`). Verdicts must cite packet keys
(`:566-567`); soft context alone can never carry one (`:643-644`, `:670-671`); every failure path
degrades to a pass-through KEEP (`:906-908`). Selection honours it at `directive_select.py:820` and
stamps `ANALYST_VETO` at `:986`.

**Shortfall.** The only route to "modify to another market" is one LLM call per pick, with no
deterministic rule behind it and no sourced evidence beyond one-line news summaries. With
`ORACLE_ANALYST=off`, or on any outage, contradiction has no path at all.

### 2.6 xG and gap-fill — built, with the honesty rule already nailed down

`fetch_xg.py` (Understat), `fetch_fbref.py`, `fetch_fotmob_xg.py`, `xg_fallback.py`, `xg_proxy.py` and
the nightly CI job (`.github/workflows/browser-scrape.yml:34-35`, 02:30 WAT) already acquire xG;
`tools/gapfill_daily.py` and `tools/remerge_sidecar_gaps.py` already push late data into the day's
sidecar; `xg_source.py:14-46` already refuses to let a goals-proxy row earn real-xG credit. **This ask
is ~80% done.** Missing: a *matrix-driven* trigger — fetch what the matrix says is missing, on demand,
for fixtures that can actually be picked.

### 2.7 The cron — exists, but not for this

The worker owns ~15 scheduled jobs (`docs/PIPELINE_MAP.md:210-221`); the acquisition chain already runs
gap-fill tools and re-merges them (`tools/acquire_daily.py:78-115`). There is no Python agent of this
kind, and adding a **second scheduler** would break the single-writer invariant
(`docs/PIPELINE_MAP.md:223-245`: the board has one writer; readers run after it). §5 therefore builds a
Python *agent*, not a Python *scheduler*.

---

## 3. The gap, stated as seven rows

| # | Method requirement | Today | Gap | Owner of the fix |
|---|---|---|---|---|
| G1 | ≥10 sourced claims per fixture, quoted, RU-tier included | 12 platforms, 3 markets, no quotes, TS-only | Add RU tier + quotes + reach the engine | §6, Phase 1 |
| G2 | >15-row matrix with a row count | Data present, no artifact, no count | One builder, one `coverage_n` | §4.2, Phase 1 |
| G3 | Per-prediction alignment → alternative | None (LLM intuition only) | Deterministic `agree/contradict` per market | §4.4, Phase 3 |
| G4 | Support % per market, all markets | Tier + green count + edge | One explicit formula, uncalibrated label | §4.3, Phase 3 |
| G5 | KEEP / MODIFY, auditable | LLM SWITCH, uncited by intel | One deterministic exclusion rule | §4.5, Phase 5 |
| G6 | Price comparison vs top market | `ev_pick`, Kelly, stake — all exist | Publish the comparison | §4.6, Phase 2 |
| G7 | xG/missing-stats gap-fill triggered by need | Tool-driven, schedule-driven | Matrix-driven trigger | §5.3, Phase 6 |

## 4. Design — one intake, one number, one exclusion, one clock

### 4.1 The Occam constraint this design obeys

The companion plan's central finding is that the board is the residue of stacked gates with no stated
objective, and its warning is that every new dial makes the next `0.0032` invisible. So this design
adds **four things and no more**, and every one of them is either data or a derived number:

1. **One intake** — a single `intel` block per fixture, produced once, immutable, hashed (§4.2).
2. **One number** — `support%` per candidate market, with an explicit formula and an
   `uncalibrated` label (§4.3).
3. **One exclusion** — a contradicted market is not eligible; the *existing* one-pick-per-fixture rule
   then re-aims the fixture on its own (§4.5). No new pivot, no new selector, no new pricing.
4. **One clock** — the agent runs relative to kick-off, because news and line-ups decay (§5.2).

Anything that does not fit those four is refused in §9, by name.

### 4.2 The `intel` contract

The engine already receives a list of sidecar event dicts (`run.py:113` → `load_sidecar`), hashes the
file (`run.py:514`), and folds that hash into the memo key (`run.py:541`). Adding a key to each event
therefore re-keys the cache correctly **with no engine change**, and both the Python engine and the TS
shadow see the same data — which is what keeps `shadow_diff` meaningful.

```jsonc
// sidecar event, new sibling of "stats" / "xg" / "newsIntel" / "liveInjuries"
"intel": {
  "version": 1,
  "status": "complete",            // complete | partial | unavailable
  "generatedAtUtc": "2026-10-25T09:40:11Z",
  "sourceDateUtc": "2026-10-25T09:38:00Z",   // newest source timestamp actually seen
  "ttlMinutes": 360,
  "matrix": {
    "coverageN": 17,               // count of DISTINCT, non-null, sourced rows
    "venueSplit": true,
    "rows": [                       // one row = one comparable quantity, both sides
      {"key": "goals.scored.pg", "label": "Goals scored / game", "home": 2.21, "away": 1.58,
       "venueSplit": true, "source": "sidecar.stats.scoringConceding", "weight": 1.0},
      {"key": "corners.taken.pg", "label": "Corners taken / game", "home": 6.8, "away": 5.8,
       "venueSplit": true, "source": "statof", "weight": 0.7}
    ],
    "missing": ["xg.away.xga", "shots.on.target.away"]
  },
  "sources": [
    {"id": "whoscored_ru", "name": "WhoScored (RU)", "lang": "ru", "kind": "prediction",
     "url": "https://ru.whoscored.com/...", "fetchedAtUtc": "2026-10-25T09:31:00Z",
     "independenceGroup": "whoscored", "weight": 0.8,
     "claims": [{"market": "home_win", "side": "for", "quote": "Прогноз выигрыш Хозяева Тотал голов больше 2.5"}],
     "facts": ["27/32 home matches over 2.5"]}
  ],
  "alignment": {                    // derived from matrix × sources, stored for audit
    "ou_o25": {"agree": 6, "contradict": 1, "neutral": 4, "killerRows": [],
               "support": 81.4, "contradicted": false},
    "btts_yes": {"agree": 5, "contradict": 2, "neutral": 4, "killerRows": [],
                 "support": 66.7, "contradicted": false}
  },
  "gapfill": {"attempted": ["xg.away.xga"], "filled": [], "failed": ["xg.away.xga"]},
  "blocked": [{"source": "forebet_ru", "reason": "http_403"}],
  "coverageLine": "intel complete: sources 11/11 (ru 7) · matrix 17/19 rows · gapfill 0/1 · blocked 1"
}
```

**Why a sidecar key and not a fresh file read.** One writer, one reader
(`docs/PIPELINE_MAP.md:223-245`). The merge follows `tools/remerge_sidecar_gaps.py:10-15` exactly:
fill-only (an existing non-empty `intel` is never overwritten), idempotent (a second run is a no-op),
atomic (temp + replace on a pid-unique temp name), and re-checks mtime **and** size immediately before
the replace so a scrape landing mid-run is never clobbered by a stale snapshot.

**Why the engine needs almost no wiring.** `analyze_one` receives the event dict
(`run.py:134`), and scoring already threads extra blocks through (`candidates.py:482` shows the
`{**ev, "newsIntel": news}` pattern). `intel` is one more block read by two new pure modules and
nothing else.

### 4.3 `support%` — the only new number, defined exactly

For a market `m` on a fixture:

```
a(m) = Σ_i w_i·[s_i = +1] / Σ_i w_i·[s_i ≠ 0]        # aligned share of the matrix
b(m) = 0.5 + 0.5·(for − against)/(for + against)     # source consensus share, 0..1
c(m) = |green(m)| / |applicable(m)|                  # the engine's own evidence groups
support(m) = 100·(0.40·a(m) + 0.40·b(m) + 0.20·c(m))  -- only if a(m) and b(m) both defined
```

Rules that make it honest:

- **`None`, never `50`.** If either `a` or `b` is undefined (no matrix rows touch the market, or no
  source speaks to it), `support = None`. The market is then excluded from intel gating and labelled
  `intel: n/a`. Imputing a neutral 50 is how a fabricated number enters a board.
- **`contradicted` outranks the score.** A `killerRow` is a matrix row that is the pick's *own* stated
  driver and points the other way (for an away-corners Over 3.5 pick: away corners taken/game ≤ 3.5).
  One killer row sets `contradicted=true` regardless of `support`.
- **Weights by evidence class, not by site count.** Matrix rows built from the engine's own model
  families (`w=1.0`) outweigh source-cited rows (`w=0.7`) and soft context (`w=0.25`). Ten copies of
  one claim add nothing (independence groups, §6.3).
- **`support_calibrated: false` until it earns the name.** It never enters EV, stake, Kelly or the
  offered price. It is a ranking and veto input only. Promotion to calibrated requires a scored
  sample: Brier/ignorance by support band, with the band edges and the MDE stated up front
  (`docs/PROMOTION_CHECKLIST.md:16-26`).
- **Weights 0.40/0.40/0.20 are provisional and named as such.** The transcripts blend these three
  inputs by unstated judgement; §10 group B says why an explicit blend is the defensible version, and
  the first calibration run is what sets them.

### 4.4 The alignment test (I3 + I4, made mechanical)

Every candidate market declares, in one table, **which matrix rows are its drivers and which direction
each must point**. That table is the missing link between "a stat matrix" and "a verdict"; without it
alignment is an adjective.

| Market family | Driver rows that must point FOR | Killer row (single row ⇒ contradicted) |
|---|---|---|
| Over 1.5 / Over 2.5 / Asian Over 2/3 | both attacks' scored rate, combined xG, H2H over-rate | combined xG < line − 0.6 **and** both sides' over-rate below 50% |
| Under 3.5 / 4.5 | conceded rates low, recent totals low, low-scoring context (`LOW_ENV` family) | either side's last-5 average total > line + 1.0 |
| Home Over 0.5 / 1.5 | home venue scored rate, away clean-sheet rate | home scored in ≤ 1 of last 5 at home |
| Away Over 0.5 / 1.5 | away venue scored rate, home clean-sheet rate | away failed to score in ≥ 3 of last 5 away |
| BTTS Yes | both scored rate ≥ 61%, both concede rate ≥ 61% | either side's scored rate < 50% over the window |
| Both Halves Under 1.5 – No | half-goal distribution, early/late goal share | both halves under 1.5 in ≥ 3 of last 5 |
| Total / Home / Away Corners Over | corners taken per game, opponent corners conceded per game | the backed side's own taken-per-game **≤ the line** |
| `X or Over 2.5` | both routes plausible (team route **and** goals route) | either route dead in the matrix |

Two properties matter more than the row contents:

1. **Neutral is a first-class answer.** A row that does not speak to the market scores `0`, not `+1`.
   The transcripts do this implicitly ("no major misalignment appears") and it is what stops a 17-row
   matrix from manufacturing 17 votes for every market.
2. **`na` is not `fail`.** Fewer than `minimums.recent_records_min` (4) rows on a side ⇒ the alignment
   for that market is `partial`, and a `partial` alignment can **never** veto (`§4.5`). This mirrors
   `market_sop.py:3-9` ("na = short data … and passes through"), so the two checklist systems cannot
   disagree about what short data means.

### 4.5 KEEP / MODIFY — one exclusion, and the existing rule does the rest

This is the design decision that keeps the plan small. The engine already picks **one market per
fixture** and already refuses a fixture whose only candidate is ineligible. Therefore "veto and modify
to another market" needs **no switch code at all**: exclude the contradicted market from eligibility,
and the existing within-fixture choice selects the best *remaining* candidate — or NO BET if none
remains (which is the correct behaviour for a fixture with no defensible market).

The deterministic rule, in full:

| # | Condition (evaluated only when `intel.status == complete` **and** `intel.enabled`) | Action | Reason code |
|---|---|---|---|
| 1 | `support(m)` is `None` for the pick's market | no intel action (fail-open, logged) | `INTEL_NA` |
| 2 | `contradicted == false` and `support ≥ gates.intel_support_min` | no action — the pick stands | — |
| 3 | `contradicted == false` and `support < intel_support_min` | **DOWNGRADE** the tier (never veto) | `INTEL_WEAK` |
| 4 | `contradicted == true` and another allowed market on the same fixture has `contradicted == false` and `support ≥ support(pick) + intel_switch_delta` | **exclude the pick's market**; the existing one-pick rule books the alternative | `INTEL_SWITCH` |
| 5 | `contradicted == true` and nothing clears (4) | **VETO the fixture → NO BET** | `INTEL_CONTRADICTION` |
| 6 | `status != complete` (partial / unavailable / absent) | nothing happens at all; the board is byte-identical to today | `INTEL_PARTIAL` |

**Precedence, stated once so two veto layers can never fight:**

```
1. hard data gates (DATA_ENTITY_MISMATCH §23.10 D4, EV gate §23.10 D3, SOP fail, kickoff/eligibility)
2. intel contradiction (rows 4–5 above)
3. analyst verdict (KEEP/DOWNGRADE/VETO/SWITCH)
4. rank key
```

The analyst may still VETO or SWITCH something intel passed — an LLM can see a team-talk, a
press-conference quote or a lineup that the matrix cannot. But it may **not** reinstate a market intel
excluded: `directive_select.py:820` is the only consumer of `analyst.action == "VETO"`, and intel
exclusion happens earlier, in eligibility. One direction only, which is the same asymmetry the repo
already uses for protocol bans ("bans hold on the board as well as in the report").

### 4.6 Where it wires — seven touch points, all small

| # | File | Change | Risk |
|---|---|---|---|
| 1 | `tools/fixture_intel/*` (new) | acquisition + merge (§5) | none — new files |
| 2 | `tools/oracle_engine/intel_contract.py` (new) | parse/validate/hash the block; `status` enum | none |
| 3 | `tools/oracle_engine/intel_alignment.py` (new) | driver table (§4.4), `a/b/c`, `support`, `contradicted` | none |
| 4 | `tools/oracle_engine/candidates.py` | attach `intel` next to `newsIntel` (`:482` pattern) and expose `intel_support` on the candidate | low |
| 5 | `tools/oracle_engine/directive_select.py` | **one** eligibility line (exclude `contradicted`), **one** tier downgrade, `intel_support` as a tie-break (Phase 3) | medium — measured |
| 6 | `tools/oracle_engine/report.py` | new per-fixture section: matrix count, source list with URLs, support table, `intel` verdict | low |
| 7 | `contract/method_params.json` + `test_method_params*.py` | new `intel` block; approved-value maps must be updated or CI fails by design | low, mechanical |

`analyst.py` needs **no** change to be useful: its packet builder can pass `intel.*` keys, and SWITCH
already validates `to` against the priced alternatives. Adding the block to the packet is Phase 2 and
is what makes the LLM's verdicts citable against the new evidence instead of against one-line news
summaries.

## 5. The Python cron agent

### 5.1 Module map — network code and pure logic stay apart

The repo already uses this split (`tools/fetch_xg.py` fetches; `tools/oracle_engine/xg_source.py`
decides what a fetched row means — `xg_source.py:20-33` explains the import-graph reason). The agent
follows it:

| Path | Job | Network? |
|---|---|---|
| `tools/fixture_intel/sources.py` | source registry v2 — id, kind, lang, independence group, weight, fetch tier, URL template, TTL | no |
| `tools/fixture_intel/search_llm.py` | one structured search-extraction call per fixture covering the whole panel; strict JSON; never invents a platform | yes (Perplexity) |
| `tools/fixture_intel/verify_fetch.py` | direct fetch of 2–3 high-value sites to *confirm or refute* a claim that will carry a veto; Playwright tier for 403 sites | yes |
| `tools/fixture_intel/matrix.py` | builds the ≥15-row matrix from data already on disk (sidecar stats, scoringConceding, h2h, standings, xG, corner groups); records `coverageN` and `missing[]` | no |
| `tools/fixture_intel/agent.py` | orchestrator + CLI + locks + budgets + `coverageLine` + audit log | yes |
| `tools/fixture_intel/merge.py` | merges the result into the day's sidecar, remerge-style | no |
| `tools/oracle_engine/intel_contract.py` | validation, `status` enum, hashing | no |
| `tools/oracle_engine/intel_alignment.py` | §4.4 driver table → `a/b/c`, `support`, `contradicted` | no |

CLI (one entry point, same shape as the existing tools):

```bash
python -m tools.fixture_intel --date 2026-10-25               # full slate, tiered
python -m tools.fixture_intel --date 2026-10-25 --limit 5     # cost control
python -m tools.fixture_intel --date 2026-10-25 --fixture <eventId>
python -m tools.fixture_intel --date 2026-10-25 --dry-run     # fetch + report, never merge
python -m tools.fixture_intel --date 2026-10-25 --no-llm      # matrix only (zero network cost)
```

Exit codes mirror `run.py:24`'s convention: `0` success, `2` unreadable input/sidecar, `3` contract
violation. **A missing API key or an unreachable site is never an error exit** — it is a `partial`
status with a named `blocked[]` entry, exactly like the per-source budgets in
`workflows/news_intel.md:84-88`.

### 5.2 The clock — kick-off relative, because the evidence decays

| Run | When | What it may add | Why |
|---|---|---|---|
| **First pass** | T−8 h (≈ the 09:30 WAT acquire window) | full source panel + matrix + gap-fill | predictions are published on the morning of the match |
| **Refresh** | T−2 h | news, line-ups, odds movement; predictions only if a source changed | team news is the one input that genuinely appears late |
| **Final** | T−45 m, **only** for fixtures whose provisional pick is `contradicted` | confirmation fetch of the contradicted driver | a veto must rest on evidence that still stands at booking time |
| never | after `kickoff.booking_min_minutes` | — | the booking guard already refuses late legs; intel must not become a fifth gate |

TTLs live in `method_params.json` `intel.ttl_*`: predictions 360 min, news 120 min, matrix 10 080 min
(7 days — season rates do not decay hourly). A block older than its TTL is `unavailable`, never
"stale but usable". That one rule prevents the worst imaginable failure here: a yesterday's-lineup
veto landing on today's card.

### 5.3 Who gets the expensive tier

A full panel for 819 fixtures is neither affordable nor useful. Two tiers, chosen by evidence value:

- **Tier A — every fixture, zero network.** The matrix, built only from data already on disk. This is
  what makes `coverageN` knowable for the whole slate at the cost of one pass over the sidecar.
- **Tier B — only fixtures that can actually reach the board**, defined mechanically: the fixture
  produced at least one *eligible* candidate in a provisional analysis pass, **or** it appears in any
  slip pool. That is the existing "deepest-market first" instinct (`workflows/news_intel.md:84-88`)
  sharpened from "big league" to "could be booked".
- Ordering inside tier B: league tier → market depth → earliest kick-off, the order the acquisition
  chain already uses, so a truncated budget degrades predictably.

At 60 tier-B fixtures the panel is ~60 structured calls plus ≤180 confirmation fetches; §8 puts
wall-clock and money on that.

### 5.4 Idempotency, single writer, observability

- **Lock.** One lock per sidecar (`<sidecar>.intel.lock`), the same in-flight discipline as
  `acquireChain` (`docs/PIPELINE_MAP.md:223-245`). A second invocation on the same sidecar exits `0`
  with `already-running` rather than racing it. *(Amended 2026-10-26: this bullet used to name a single
  `tools/fixture_intel/.lock`. A global lock would serialise runs against DIFFERENT sidecars — a
  debugging run on a frozen capture would block tonight's scrape — and the thing being protected is
  one sidecar, not the package. See `OWNER_DECISIONS_2026_10_26.md`.)*
- **Merge is fill-only and idempotent** (`remerge_sidecar_gaps.py:10-15`), including the mtime+size
  re-check, so a scrape that lands mid-run wins.
- **Audit trail.** `.tmp/fixture_intel/{date}/audit.jsonl` — one row per **run**: wall ms, call count,
  merge counters, the thin-fixture ids, the source/ru denominators and the archive result. *(Amended
  2026-10-26: this said "one line per fixture". A run-level row is what an operator reads — it answers
  "was the panel slower tonight" and "which fixtures were thin" in one line — and the per-fixture
  evidence lives in the blocks themselves and in the D-5 archive. The old default was
  `docs/evidence/fixture_intel/audit_<date>.jsonl`, i.e. a cron run wrote into a TRACKED directory;
  it is `.tmp` now.)*
- **Coverage line on every run**, in the same spirit as the engine's `coverage_line`
  (`docs/PIPELINE_MAP.md:32-50`) — a silently absent intel block is exactly what that line exists to
  prevent:

```
intel: complete 41 · partial 17 · unavailable 2 · sources 480/1500 (ru 310) · blocked 1 · thin 2 · calls 60
```

*(Amended 2026-10-26: the old example read `sources 11/11 (ru 7)`, which is ONE fixture's panel
beside a 60-fixture status histogram — two different denominators in one line. The panel figures are
now the slate's: `returned / attempted`, where attempted is the registry times the fixtures actually
sent to the panel. Every status prints even at zero, and `calls` replaces the trailing `6.2 min`
because calls are what D-4 caps and what an invoice can be checked against.)*

- **Quotes are capped** (≤280 chars) and otherwise stored verbatim; the agent never re-summarises a
  quote, because a paraphrase is indistinguishable from an invention afterwards. *(Amended
  2026-10-26: "capped" and "verbatim" cannot both hold for an over-long quote. The text is CUT at a
  word boundary — never rewritten — and the claim carries `quoteTruncated: true`, so a reviewer can
  see that what is on the card is not the whole sentence.)*

### 5.5 Failure modes, each with a stated behaviour

| Failure | Behaviour |
|---|---|
| Perplexity key missing / quota exhausted | `status: partial`, `blocked: [{source: "panel", reason: "no_api_key"}]`; matrix still ships (the code's spelling; this row said `no_key` until 2026-10-26) |
| One site returns 403 (measured: `forebet.com/ru` returned **HTTP 403** on 2026-10-25) | that source is `blocked`; the panel still reports the other 10; §6.4 covers the browser tier |
| Two sources publish identical text | the second is demoted inside its `independenceGroup`; `b(m)` counts it once |
| Matrix has <15 rows | `status: partial`; no veto anywhere; the fixture is counted as `thin` in the run's coverage line and named by id in the audit row (`thin` is a run-level fact, not a field on the frozen block — amended 2026-10-26) |
| Sidecar replaced mid-run | nothing written, zero-byte change (existing remerge guard) |
| Agent crashes | sidecar untouched; the engine sees no `intel` block and behaves exactly as today (§7 Phase 0 pin) |

---

## 6. The source panel (G1)

### 6.1 The panel, and why these sources

The attachment's panel is 12 sites, of which 7 are Russian-language and 5 are Russian-accessible
English/global. The engine's panel must be explicitly *tiered by what it contributes*, because a
site that only publishes stats cannot vote on a market:

| Tier | Sources | Contributes | Panel weight |
|---|---|---|---|
| **P1 — prediction, RU-language** | WhoScored RU, Soccer365 RU, Forebet RU, Championat, Sports.ru, Sportsdaily, Metaratings, Bookmaker Ratings ("Рейтинг Букмекеров") | stated pick + quote + odds | 1.0 |
| **P2 — stats, RU-language** | Bombardir, Sportsdaily match centre, Championat match centre | matrix rows (possession, shots, corners, xG where published) | 0.7 |
| **P3 — stats, global** | FootyStats, Soccerstats, TotalCorner, xfoot, Statof, FBref, Understat, FotMob | matrix rows, corner rates, xG | 0.7 |
| **P4 — model/aggregator** | PredictZ, WinDrawWin, Soccervista, APWin, SportyTrader | probability vectors (used only as *claims*, never as truth) | 0.5 |

A source's `weight` multiplies its vote in `b(m)`; a source that publishes only stats contributes to
`a(m)` and **never** to `b(m)`. That distinction is the difference between "ten sources agree" and
"ten pages repeat one model" — and it is the single biggest reason the transcripts' percentages are
not directly transferable (§1, closing note).

### 6.2 The ≥10 rule, made enforceable

`intel.min_sources = 10`, but **10 of what** is the part that matters:

- ≥6 must be **P1** (predictions with a stated pick), or the panel is `partial`;
- ≥1 must be **RU-language** if any is available for that league — the request is explicit, and a
  silently monolingual panel would be a false claim of coverage;
- a source that returns "no prediction for this fixture" is recorded as *checked and empty*, not
  omitted. Coverage is `returned / attempted`, and `attempted` is the registry, not the result.

### 6.3 Independence — the rule that stops duplication

Every registry entry carries an `independenceGroup`: `whoscored`, `forebet`, `soccer365`,
`bookmaker-ratings`, `championat`, `sportsru`, `bombardir`, `footystats`, `soccerstats`, `statof`,
`fotmob`, `understat`, `fbref`, `predictz`, `windrawwin`, `soccervista`, `apwin`, `totalcorner`.
Claim de-duplication runs before counting:

1. identical normalised quote (≤6-token shingles) ⇒ one claim;
2. same `independenceGroup` ⇒ max weight 1.0 total, however many pages it owns;
3. same numeric fact with the same value from 3+ groups ⇒ **one** matrix row, `source: "3 sources"`,
   weight capped at 0.85 (corroboration raises confidence, it does not triple the vote).

Rule 3 is the anti-echo-chamber rule. Without it, one widely-republished stat becomes the whole matrix.

### 6.4 Acquisition, honestly costed

One structured call per fixture is what makes this affordable — and it is what
`scrape_platform_predictions.py` already does. The plan **extends that tool's prompt and schema** rather
than fleet-scraping 12 sites:

- **One call** returns, per source: `name`, `url`, `quote` (verbatim), `market`, `side`, `facts[1-3]`,
  `lang`. The prompt already forbids inventing a platform (`:25-31`); that rule is kept word for word.
- **Direct fetch only where a veto will rest on it** — at most 3 per fixture, chosen as the sources
  whose claim is the `killerRow` evidence. This is the honest compromise: verification where it
  changes a decision, not blanket crawling.
- **Anti-bot tier.** Measured on 2026-10-25: `forebet.com/ru` answers **HTTP 403** to a plain fetch.
  Browser-tier access goes through the existing shared-context Playwright pattern
  (`workflows/news_intel.md:76-78`), never one browser per page.
- **Terms and rate limits.** `robots.txt` respected per host; ≥1 request/2 s/host; no paywalled
  content bypassed; TTL caching so a fixture is fetched once per window, not once per run. If a site's
  terms forbid automated access the entry is `disabled` in the registry, and the panel reports
  coverage without it.

---

## 7. Phased rollout — each phase reversible, each flip measured

The repo's rule is that a selection change is not allowed to land unmeasured
(`docs/PROMOTION_CHECKLIST.md:16-37`), and that a mode flip must have its **red-test inventory written
down before the flip** (`:28-37`). Every phase below obeys both.

### Phase 0 — pin today's behaviour (prerequisite, ~2 h)

1. Run the engine on the committed sample fixture and on the most recent live sidecar; record the
   board hash, line count and `coverage_line` in `docs/evidence/fixture_intel/phase0.json`.
2. Add `test_intel_absent_is_noop.py`: with no `intel` key anywhere, the slate is **byte-identical** to
   the recorded snapshot. This test is the licence for every later phase — it is what proves the
   feature cannot move a board it did not annotate.
3. Backfill the companion plan's §7 to ≥20 sources (see §10) — that directive applies to *that*
   document too, and this plan's research makes it possible in one edit.

### Phase 1 — the intake exists and does nothing (`intel.enabled = false`, ~2–3 days)

Build `tools/fixture_intel/` + `intel_contract.py`; merge into the sidecar; engine reads and validates
but takes no action. Deliverables: `status` distribution, `coverageN` histogram, `blocked[]` census,
one coverage line per run. **Acceptance:** a full slate produces `intel` blocks with
`status ∈ {complete, partial, unavailable}` and the board is unchanged (Phase 0 test still green).

Why first: it separates "can we get the data at all" from "does the data change picks". Nearly every
failed project of this shape skipped this step and could not tell a data outage from a model change.

### Phase 2 — the block becomes visible to the reviewer and the report (~2 days)

Report gains the matrix count, source list with URLs and quotes, and the `support` table. The analyst
packet gains `intel.*` keys; SWITCH targets stay restricted to priced alternatives (`analyst.py:639`).
Board still unchanged. **Acceptance:** every analyst verdict that cites `intel.*` resolves against the
packet (the validator already drops unknown keys, `analyst.py:667-669`); report renders with no new
`missing[]` entries on a complete fixture.

### Phase 3 — `support` as a tie-break only (`intel.rank = tiebreak`, ~3 days)

Insert `intel_support` **after** the existing keys in `k_f` (`directive_select.py:1392`), so it can only
break exact ties. Measure: board membership change, per-fixture pick change, agreement with the
pre-phase board. **Acceptance:** ≤2 picks change on a 39-board, and every change is explainable by a
tie. If more change, the key is not a tie-break and the phase is rolled back.

This is deliberately the smallest possible rank change. The companion plan's A3 (rank by edge rather
than raw flag count) must **not** run in the same slate as this phase: two rank changes at once produce
a board nobody can attribute.

### Phase 4 — `contradicted` as an exclusion (`intel.gate = on`, ~3 days)

The §4.5 rule goes live for **complete** blocks only. Red-test inventory first (the pins that will
legitimately move): `test_directive_select` (eligibility), `test_method_amendments_23` (board==pick),
`test_selection_score`, `test_board_quality`. Record each as re-based or accepted-delta before flipping.

**Acceptance:** on the last 10 archived slates, (a) every excluded candidate has a named `killerRow`
with a source, (b) no fixture loses its only candidate without a `NO BET` reason, (c) the board still
satisfies every invariant in `docs/PIPELINE_MAP.md` §3b (≤39, never padded, one leg per fixture, no
Over+Under twin).

### Phase 5 — MODIFY becomes a verdict, not just an exclusion (~2 days)

The pick record gains `intelVerdict ∈ {KEEP, DOWNGRADE, SWITCH, VETO}` with `to` resolved from the
alternative that actually won. The report shows the KEEP/MODIFY line that the attachment's analyses end
with (I6), plus the price comparison (I7) against the top-supported market. This is presentation and
provenance; the decision was already made in Phase 4.

### Phase 6 — the four golden fixtures (~1 week)

Re-run the four attachment fixtures through the engine and compare with the transcripts. **Acceptance
matrix** (the strongest test in this plan, because it is the request verbatim):

| Fixture | Transcript verdict | Engine must produce | Tolerance |
|---|---|---|---|
| Club Brugge v St. Truiden | KEEP Away Corners Over 3.5 | KEEP, away-corners candidate eligible | corners support within ±10 pts of the top market |
| Crevillente | MODIFY (AH −0.5 → DC / DNB) | the AH market excluded by a `killerRow` (cover rate), a DC/DNB candidate booked **or** honest `NO BET` | the excluded market must be the same one |
| Toulouse v Troyes | KEEP Corners Over 8.5 | KEEP, corner candidate eligible | support ordering: Over 1.5 ≥ corners |
| Viking v Tromsø | KEEP Away Team Total Corner Over 2.5 | KEEP, away-corners candidate eligible | same market |

Note the deliberate looseness: the engine is **not** required to reproduce the transcript's percentage,
only the *verdict*, the *market*, and the *ordering*. Reproducing a number the transcript never
derived would be fitting noise.

### Phase 7 (optional, after calibration) — `support` into the rank key, and 1X2

Two changes that need ≥150 scored picks before they may even be proposed: promoting `support` from
tie-break to key, and (separately) revisiting 1X2. They are listed here only so nobody does them early.

---

## 8. What "aggressively" costs — budget, latency, money

| Item | Number | Basis |
|---|---|---|
| Tier A matrix, whole slate | 1 pass over the sidecar, no network | data already on disk |
| Tier B fixtures | ≈60/slate | fixtures with ≥1 eligible candidate or a slip slot |
| Panel calls | 1 per tier-B fixture (60), +60 at the T−2h refresh | one structured call, not 12 fetches |
| Confirmation fetches | ≤3 per tier-B fixture (≤180) | only where a veto will rest on the claim |
| Agent wall time | ≈10–18 min for 60 fixtures | 4 concurrent panel calls × 25 s ≈ 6–8 min; fetches at 1 req/2 s/host across ~6 hosts ≈ 3–5 min |
| Engine budget interaction | agent must finish **before** the engine starts | the engine's own budget is 2.5 s/fixture, floor 15 min, ceiling 45 min (`docs/PIPELINE_MAP.md:241-244`); a concurrent agent would compete for the same window |
| Money | bounded by **calls**, not by a promise | 120 panel calls/day worst case; `--limit` and `intel.max_fixtures` are the controls, and the audit log records the count so the invoice is predictable |

Two honest caveats. The wall-clock figures are **planning estimates from the transcript's own timings
and the existing per-source budgets, not measurements** — Phase 1 exists to replace them with the
audit log's real numbers. And every panel call is a paid call: the tier-B selection rule (§5.3) is the
cost control, so loosening it is the one change that can make this expensive without changing a line
of decision code.

---

## 9. What I recommend against, and the failure modes that justify it

### 9.1 Refusals (each is a decision, not an oversight)

| # | Refused | Why |
|---|---|---|
| R1 | A second selector, or an "intel ranking" that picks | The companion plan's whole finding is that stacked selectors made the board unattributable; §4.5 gets MODIFY from the existing one-pick rule instead |
| R2 | A second scheduler | `docs/PIPELINE_MAP.md:223-245` — one writer. The agent is invoked by the existing chain, and is standalone-runnable for debugging |
| R3 | An LLM in the deciding path | The analyst stays veto-only (`analyst.py:7`, fail-open). A model that can *add* picks cannot be audited after settlement |
| R4 | Imputing a neutral 50 when evidence is missing | The single easiest way to fabricate a percentage; `support = None` instead (§4.3) |
| R5 | Intel promoting a leg the existing gates rejected | Intel may only **remove**. Otherwise "10 sources agree" becomes a way to bypass `p_min`, the EV gate and the SOP screens — which is the exact mechanism that made the companion plan's 1X2 legs vanish and would now be used to smuggle them back |
| R6 | Full-slate 12-source crawling | Cost and rate limits aside, it would put a 45-minute agent in front of a 15-minute engine |
| R7 | Crediting scraped xG as real xG | `xg_source.py:14-46`; a proxy row is the goals data wearing an xG label |
| R8 | Scraping behind logins, paywalls, or against `robots.txt` | A source that must be bypassed is a source whose terms we are breaking; it is `disabled` in the registry and the coverage line says so |
| R9 | Reintroducing 1X2 through the intel path | 1X2 is out by §23.1; bringing it back is plan A2, an owner decision, not a side effect of a new data source |
| R10 | Intel changes to `p`, `fair`, EV or stake | Intel is ranking and veto only; touching a price would make the calibration ledger unreadable |

### 9.2 The four ways this could quietly go wrong

| Risk | Why it is real | Mitigation built into the design |
|---|---|---|
| **Consensus capture** — ten agreeing sites drag the pick toward the popular side, which is where the price is shortest | Measured: crowd forecasts beat individuals but showed "limited profitability" against betting odds, i.e. they are a good *check* and a poor *edge* (§10 [B1]) | `b(m)` is 40% of a ranking number, never a probability; intel can only remove a leg; `support` never enters EV |
| **Plausible vetoes** — one mis-parsed stat kills a good leg | Sources publish conflicting corner averages constantly (the transcripts themselves show 4.8/5.8/6.8 for the same team across sites) | A veto requires a `killerRow` **plus** a confirmation fetch at T−45 m; `<15` rows or `partial` status cannot veto at all |
| **Source drift** — a site redesign silently returns nothing | `enrich_news.py` already has this exact scar (Sofascore's search box "times out at 5s for every team on this box", `workflows/news_intel.md:88`) | `blocked[]` + per-source `returned/attempted` in the coverage line, so a dead source shows up as a number, not as silence |
| **Scope creep** — "while we're here, let's also rank 1X2" | It is the most natural next request and it is the one the companion plan spent a whole document on | R9 above, and Phase 7 requires ≥150 scored picks first |

---

## 10. Web grounding — 25 sources, and what each one changes

**Verification legend.** **[F]** = fetched and read this session (2026-10-25); any quotation or number
below comes only from these. A row marked **[F] — HTTP 403** was fetched but the server refused, so it is
a measured *negative* result, not a read source. **[S]** = the page exists and its title/publisher was
confirmed through a search result, but it was **not** read end-to-end; it is cited for *existence and
topic*, never for a figure. If a claim is not in an [F] row, this plan does not make it.

### Group A — the source panel itself (the ≥10 requirement, made concrete)

| # | Source | Language | What it publishes | Role in the panel | Ver. |
|---|---|---|---|---|---|
| A1 | `metaratings.ru/prognozy/futbol/` | RU | per-match forecast with reasoning and odds | P1 prediction | [S] |
| A2 | `bookmaker-ratings.ru/tip/sport-types/tip-footbal-tips-betting/` | RU | "Рейтинг Букмекеров" expert forecasts, per-match | P1 prediction | [S] |
| A3 | `soccer365.ru/predictions/` | RU | per-match prediction tab, user + expert picks | P1 prediction | [S] |
| A4 | `bombardir.ru/online/` | RU | live/finished match statistics: possession, shots, corners | P2 stats | [S] |
| A5 | `championat.com` | RU | match centre, H2H, standings | P1/P2 | [S] |
| A6 | `sports.ru` | RU | blogs and previews with explicit picks | P1 | [S] |
| A7 | `ru.whoscored.com` | RU | statistical preview + "Прогноз" line | P1 | [S] |
| A8 | `forebet.com/ru/` | RU | mathematical 1X2/O-U/BTTS predictions with probabilities | P1 | **[F] — HTTP 403** |
| A9 | `sportsdaily.ru` | RU | match statistics and previews | P2 | [S] |
| A10 | `totalcorner.com` | RU-accessible | corner totals and over/under hit rates | P3 stats | [S] |
| A11 | `xfoot.ru` | RU | per-match corner counts, home/away splits | P3 stats | [S] |
| A12 | `statof.com` | RU-accessible | team form, corners, per-match splits | P3 stats | [S] |

[A8] is the most useful row in this table, because it is a **measured constraint**: a plain fetch of
`forebet.com/ru/` returned **HTTP 403 Forbidden** on 2026-10-25. That single result is why §6.4 has a
browser tier and a `blocked[]` census instead of a `requests.get()` loop — the plan would otherwise have
been written as though 12 sites answer politely.

### Group B — combining many forecasts (why the panel is weighted, not averaged)

| # | Source | What it establishes | Where this plan uses it | Ver. |
|---|---|---|---|---|
| B1 | Madsen (2025), *Goal-line oracles: Exploring accuracy of wisdom of the crowd for football predictions*, PLOS ONE 20(1): e0312487 — `journals.plos.org/plosone/article?id=10.1371/journal.pone.0312487` | Across **760 team predictions**, "collective crowd predictions outperform individual estimates consistently", **but** "when tested against betting odds, Wisdom of the Crowd demonstrates limited profitability", concluding it is "a supplementary rather than sole prediction tool" | The whole architecture of §4: consensus is a **check** with a bounded weight (`b(m)` = 40%), never a probability, never an EV input. It is also the direct justification for R5 (intel may only remove) | **[F]** |
| B2 | Ranjan & Gneiting (2010), *Combining Probability Forecasts*, JRSS-B 72(1):71 — `academic.oup.com/jrsssb/article/72/1/71` | Forecast combination is a statistical problem with better and worse estimators; equal weighting is a baseline, not a law | Why the 0.40/0.40/0.20 blend is declared **provisional** and scheduled for calibration instead of being asserted as correct | [S] |
| B3 | *Forecast combinations: an over 50-year review* (arXiv:2205.04216) — `arxiv.org/html/2205.04216v2` | Fifty years of evidence on when combination helps and when it hurts | Why the panel is de-duplicated before it is combined (§6.3): combining copies of one forecast adds nothing | [S] |
| B4 | Lichtendahl, Grushka-Cockayne, Jose & Winkler, *Averaging Probability Forecasts: Back to the Future* (HBS WP 19-039) — `hbs.edu` | Averaging probabilities can be improved by accounting for dependence between forecasters | Direct source of the `independenceGroup` mechanism (§6.3): dependence is modelled explicitly, not assumed away | [S] |

### Group C — market efficiency, price and the closing line (why I7 is a price test)

| # | Source | What it establishes | Where this plan uses it | Ver. |
|---|---|---|---|---|
| C1 | Football-Data.co.uk, *Using the Closing Betting Odds to test for a Tipster's Skill* (2016, updated 22/10/26) — `football-data.co.uk/blog/closing_odds.php` | "the closing line, and more specifically that of Pinnacle.com, can be used with great effectiveness as another tool to assess the quality of a tipster"; the worked example — "if you bet odds of 1.8 and they closed at 1.65 (with a margin of 3%), your predicted profit expectation would be given by 1.8 divided by 1.65 divided by 1.03, or about **5.9%**" | The exact form of invariant I7: the KEEP/MODIFY line must end in a price test, and the closing-line ratio is the test to use. It is also the design template for Phase 4's acceptance ("did the excluded leg close shorter or longer?") | **[F]** |
| C2 | Cain, Law & Peel (2000), *The Favourite–Longshot Bias and Market Efficiency in UK Football Fixed-Odds Betting*, Scottish J. Political Economy — `onlinelibrary.wiley.com/doi/10.1111/1467-9485.00151` | Long-priced outcomes in UK football fixed-odds were systematically over-bet | Why `intel_support` **cannot** be allowed to favour longshots quietly: a high-support, high-price leg is exactly where the historical bias lives, so the support number must never be read as an edge (R10) | [S] |
| C3 | *Are Betting Markets Inefficient?* (Journal of Sports Economics, 2023) — `journals.sagepub.com/doi/full/10.1177/15270025231204997` | Inefficiency claims have to survive simulation and real-data tests | Why Phase 7 needs ≥150 scored picks before `support` may become a rank key: "inefficient" is a measured claim, not an assumption | [S] |
| C4 | Stockholm School of Economics working paper, *The Favourite–Longshot Bias in Fixed-Odds Betting Markets* — `arc.hhs.se` | The bias is a property of the *book's* price structure, not of the teams | Why intel never touches `fair` or `p`: the bias is already handled by de-vig and calibration, and adding intel there would double-correct | [S] |
| C5 | *Favourite-longshot bias* (encyclopedic summary) — `en.wikipedia.org/wiki/Favourite-longshot_bias` | A neutral, checkable summary of the effect and its proposed causes | Background only; no number from this row is used | [S] |
| C6 | *Mathematics of bookmaking* (encyclopedic summary) — `en.wikipedia.org/wiki/Mathematics_of_bookmaking` | How an overround is formed and removed | Background for why `fair` stays the de-vig output and `support` is a separate quantity | [S] |

### Group D — xG, corners and how to score a forecast

| # | Source | What it establishes | Where this plan uses it | Ver. |
|---|---|---|---|---|
| D1 | Mead, O'Hare & McMenemy (2023), *Expected goals in football: Improving model performance and demonstrating value*, PLOS ONE 18(4): e0282295 — `pmc.ncbi.nlm.nih.gov/articles/PMC10075453/` | xG built with richer features improves predictive performance over traditional statistics | Why the matrix's xG rows are weighted 1.0 and why `matrix.missing` triggers a gap-fill for xG first (§2.6, G7) | **[F]** |
| D2 | Pålsson & Laurens (2023), *Forecasting Football Corner Odds: Statistical Modelling, Betting Strategies and Assessing Market Efficiency*, Lund University — `lup.lub.lu.se/student-papers/record/9127007` | "Since the number of corners in a football match is count data but exhibits **overdispersion**, negative binomial regression was used"; models were profitable on the Premier League but "the explanatory power and profitability decreased significantly when the Premier League-based models were tested on the Bundesliga without retraining" | Two things: the corner markets (the attachment's most-used family) already use the distribution the literature recommends — `market_sop.py`/§23.6 NB pricing — so this plan adds **evidence**, not a new corner model; and corner evidence **must not transfer across leagues**, which is why matrix rows carry the league in their key | **[F]** |
| D3 | Wheatcroft (2019), *Evaluating probabilistic forecasts of football matches: The case against the Ranked Probability Score*, arXiv:1908.08980 — `arxiv.org/html/1908.08980` | In simulation experiments "the ignorance score is found to outperform both the RPS and the Brier score" | The calibration test for `support` (§4.3) is scored with the ignorance/log score, not only RPS — which matters because the repo's existing promotion bar is stated in RPS and would otherwise under-detect a support-band failure | **[F]** |

### What the literature actually changes in this plan

Four design decisions are the *result* of this reading, not decoration:

1. **B1 → the panel is a check, not an edge.** Without it, "10 sources agree" reads as evidence of
   value; with it, the panel is capped at a 40% share of a ranking number that never reaches a price.
2. **B4 → independence must be modelled.** Averaging dependent forecasts is the classic way to
   manufacture false consensus; `independenceGroup` is the countermeasure.
3. **D2 → corner evidence is league-scoped and distribution-aware.** The attachment leans heavily on
   corner picks; the literature says the model transfers badly across leagues, so the matrix keys carry
   the competition.
4. **C1 + D3 → the acceptance test is closing-line and log-score, not "did it win".** A phase that
   cannot be judged by price and by a proper scoring rule does not get promoted.

**Scope honesty.** This is 25 sources, of which **5 were read in full** ([F]). A sixth — [A8]
`forebet.com/ru/` — was fetched and refused with **HTTP 403** (re-measured 2026-10-26), so it is cited as
a measured constraint rather than as a read source. The remaining 20 are cited
for existence and topic. That is a deliberate limit: this document is a plan, and a plan that quotes 20
unread papers is less trustworthy than one that quotes 5 it actually read. The companion plan's §7 is
currently backed by only 2 sources; Phase 0 item 3 backfills it from this table so the ≥20 directive is
satisfied there too.

---

## 11. Owner decisions (the only seven things I cannot decide)

| # | Decision | Options | My recommendation | Cost of getting it wrong |
|---|---|---|---|---|
| **D-1** | **Does intel get veto power, or is it evidence-only forever?** | (a) evidence/report only; (b) veto only where the matrix is complete; (c) veto everywhere | **(b)** — §4.5 row 6 makes (a) the automatic behaviour whenever data is thin, so (b) is (a) plus one rule that fires only on complete evidence | (a) leaves the Crevillente case unhandled; (c) lets a 6-row fixture kill a good leg |
| **D-2** | **Tier-B scope** | (a) ~60 fixtures with an eligible candidate; (b) every fixture in the top-3 league tiers; (c) every fixture | **(a)** | (c) is a 10× cost for fixtures that cannot be booked; (b) pays for fixtures whose only candidates fail the gates |
| **D-3** | **Is a Russian-language source mandatory or best-effort?** | (a) mandatory ≥1 RU source or the block is `partial`; (b) best-effort, coverage reported not enforced | **(a)** for P1 leagues, **(b)** for lower tiers where no RU source covers the match | (b) everywhere silently ships a monolingual panel while claiming 10 sources |
| **D-4** | **Paid panel ceiling** | calls/day: 60 / 120 / unlimited | **120/day** (= one first pass + one refresh on 60 fixtures), hard-capped in code | An uncapped agent is the one part of this plan that can bill without bound |
| **D-5** | **Persist intel to the lake?** | (a) yes, Parquet per date; (b) `.tmp` only | **(a)** — without a persisted history the `support` calibration in Phase 7 can never run | (b) makes calibration permanently impossible and the weights permanently "provisional" |
| **D-6** | **Is `support%` on the owner-facing board before it is calibrated?** | (a) yes, labelled `uncalibrated`; (b) internal/report only | **(a) with the label** — the attachment's whole value is a readable support table, and the label is what keeps it honest | (b) hides the feature's main benefit for months; showing it unlabelled would be the actual error |
| **D-7** | **Sequencing against the companion plan** | (a) A4 (`p_min`) first, then this; (b) this first; (c) parallel | **(a)** — A4 is a ~2-hour change with a measured root cause; this plan is multi-week, and Phase 3 must not share a slate with A3 | Doing two rank changes together produces a board whose change cannot be attributed to either |

**Status of these seven, 2026-10-26:** all decided — see
`docs/evidence/fixture_intel/OWNER_DECISIONS_2026_10_26.md`. D-5 was taken as **(a) persist**, with
one stated deviation: the archive is JSONL (`tools/fixture_intel/history.py`), not Parquet, because
this package is stdlib-only by repo rule. A lake job reads it with
`pandas.read_json(path, lines=True)`; the schema is flat, sorted and stable, so nothing downstream
depends on the container.

---

## 12. Approval block

**What I am asking you to approve now:** Phases 0–2 (≈1 week), which build the intake, prove it cannot
move the board, and make it visible to the report and the reviewer. Phases 3–6 are gated on the phase
before them passing its acceptance test, so approving them is approving a *sequence*, not a promise.

| Phase | What ships | Risk | Reversible by |
|---|---|---|---|
| 0 | behaviour pin + no-op test + companion-plan §7 backfill | none | delete the test |
| 1 | `intel` block produced and merged; board unchanged | none | `intel.enabled=false` (already) |
| 2 | report section + analyst packet keys; board unchanged | none | flag |
| 3 | support as tie-break | low, measured | flag |
| 4 | contradiction exclusion | medium, measured | flag |
| 5 | KEEP/MODIFY verdict on the card | low | flag |
| 6 | four golden fixtures prove the method | none (test-only) | delete the test |

**Total engineering:** ≈3 weeks for one developer at the boundaries above, of which ≈1 week is tests and
evidence files. **Nothing here requires touching the TS engine** — the shadow comparison keeps working
because both engines read the same sidecar key.

**If you approve only one thing,** approve Phase 0 + Phase 1. They cost two to three days, carry no
decision risk, and answer the only question that can invalidate the rest: *can these sources actually be
reached, per fixture, at a price and latency that fits in front of the engine?* Everything after Phase 1
is a decision about what to do with data we have proven we can get.

## Appendix A — how to reproduce every claim in this document

```powershell
# 1. the gate values quoted in §2.4
python -c "import json;g=json.load(open('contract/method_params.json',encoding='utf-8'))['gates'];print({k:g[k] for k in ('p_min','veto_abs_gap','strong_min_flags','supported_min_green','edge_min','ev_min')})"

# 2. the analyst verdict set quoted in §2.5
Select-String -Path tools/oracle_engine/analyst.py -Pattern 'KEEP, DOWNGRADE, VETO or SWITCH','is not a priced alternative'

# 3. the ranking key quoted in §2.4
Select-String -Path tools/oracle_engine/directive_select.py -Pattern 'def k_f'

# 4. "the Python engine never reads platformPredictions" (§2.1)
Get-ChildItem -Recurse -Include *.py,*.ts -Path tools,packages |
  Select-String -Pattern 'platformPredictions' |
  Group-Object { $_.Path.Split('\')[-3] }   # all hits are packages/**, none tools/oracle_engine

# 5. the 403 measured in §6.4 / §10 [A8]
try { (Invoke-WebRequest -Uri 'https://www.forebet.com/ru/' -UseBasicParsing).StatusCode }
catch { $_.Exception.Response.StatusCode.value__ }        # 403

# 6. the suite that must stay green (§7 Phase 0)
python -m pytest tools/oracle_engine/ -q
```

The code claims in §2 were verified by reading the quoted line ranges in this session. Item 4 is the one
that matters most: if it ever returns a hit under `tools/oracle_engine/`, §2.1's gap has closed by some
other route and Phase 1 must be re-scoped rather than built.

### Execution record, 2026-10-26

All six commands were run on the finished branch (`feature/fixture-intel-intake`). Results, so this
appendix stops being a promise:

| # | Claim | Observed |
|---|---|---|
| 1 | gate values in §2.4 | `p_min 0.5`, `veto_abs_gap 0.15`, `strong_min_flags 3`, `supported_min_green 2`, `edge_min 0.03`, `ev_min 0.0` — unchanged |
| 2 | analyst verdict set (§2.5) | `analyst.py:578` "KEEP, DOWNGRADE, VETO or SWITCH"; `analyst.py:658` "is not a priced alternative" — both present |
| 3 | ranking key (§2.4) | `directive_select.py:1728 def k_f(rec, c, cfg)` — one key, appends support LAST under Phase 3 |
| 4 | no `platformPredictions` under `tools/oracle_engine/` | **holds**: the only hits are `tools/scrape_platform_predictions.py:3` and three TS files under `packages/**`. (Note: the PowerShell one-liner above recurses into `packages/*/node_modules` and dies on a dangling symlink; scope `-Path tools,packages/engine/src,packages/runtime/src`.) |
| 5 | `forebet.com/ru` → 403 | re-measured 2026-10-26 in `PHASE_STATUS.md`; also recorded in the source registry as `blocked_reason: "http_403"` |
| 6 | the suite stays green | `python -m pytest tools/oracle_engine/ test_report test_manifest test_method_params*` → 496 passed; `tools/fixture_intel` + 10 intel suites → 281 passed, 1 skipped |

Two counts in §10 were re-checked while doing this, because they had been carried as suspected errors:
**25 grounding rows** (12 A + 4 B + 6 C + 3 D) and **5 read in full** plus `[A8]` refused with a 403
(= 6 `[F]` marks). §10.4's sentence is correct as written; the suspected inconsistency was a
mis-reading and the follow-up item is withdrawn.

## Appendix B — the `intel` parameter block (proposed defaults)

```jsonc
"intel": {
  "_doc": "Fixture intelligence: sourced panel + stat matrix + support ranking. Intel may REMOVE a leg or re-aim a fixture; it may never add one, never change p/fair/EV/stake, and never promote a leg the existing gates rejected.",
  "enabled": false,                 // Phase 0/1 false; Phase 4 true
  "rank": "off",                    // off | tiebreak (Phase 3) | key (Phase 7 only, after calibration)
  "gate": "off",                    // off | on (Phase 4)
  "min_sources": 10,
  "min_prediction_sources": 6,
  "min_matrix_rows": 15,
  "require_ru_source": true,
  "support_min": 60,                // DOWNGRADE below this; never a veto on its own
  "switch_delta": 10,               // a switch must beat the pick's market by this many points
  "weights": {"matrix": 0.40, "sources": 0.40, "green": 0.20},
  "row_weight": {"model": 1.0, "source": 0.7, "soft": 0.25},
  "max_fixtures": 60,               // tier B
  "max_panel_calls_per_day": 120,
  "max_confirm_fetches_per_fixture": 3,
  "ttl_minutes": {"predictions": 360, "news": 120, "matrix": 10080},
  "retention_days": 30
}
```

Adding this block is **not** free: `tools/oracle_engine/test_method_params.py` pins approved values and
`test_method_params_guard.py` pins the key set, so both must be extended in the same commit or CI fails —
the guard working as designed (`docs/PROMOTION_CHECKLIST.md:16-37`).

**Tests to add with Phase 1** — each pins a promise made above:

| Test | Pins |
|---|---|
| `test_intel_absent_is_noop.py` | no `intel` key ⇒ byte-identical slate (the licence for every later phase) |
| `test_intel_contract.py` | malformed block ⇒ `status: unavailable`, never a crash; unknown fields rejected |
| `test_intel_support_none.py` | missing evidence ⇒ `support = None`, never 50 |
| `test_intel_partial_cannot_veto.py` | `partial` status ⇒ no exclusion, whatever the score |
| `test_intel_killer_row.py` | one contradicting driver ⇒ `contradicted = true` regardless of `support` |
| `test_intel_switch_is_existing_rule.py` | a switched fixture books its next-best candidate through the existing path |
| `test_intel_order_preserved.py` | intel exclusion never reorders unrelated fixtures |
| `test_intel_golden_4.py` | the §7 Phase 6 acceptance matrix, on committed fixtures |

---

## Appendix C — the one-paragraph version, for the chat

The four analyses you attached all do the same seven things (one fixture and a clock, ten quoted
sources, a 15-plus-row stat matrix, an alignment test that names an alternative when the data
disagrees, a support ranking across every market, a KEEP/MODIFY verdict tied to a named stat, and a
price comparison). ORACLE already owns six of the seven decision parts — evidence families, per-market
SOP checklists, an Opus reviewer that can already SWITCH to a priced alternative, one pick per fixture,
a working multi-platform intake, and an xG chain with an anti-proxy rule. What it lacks is the shape:
one per-fixture intelligence document, one `support%` number with a formula, and one exclusion that lets
the existing one-pick rule re-aim the fixture on its own. This plan adds exactly those three things, in
seven reversible phases over about three weeks, with the four fixtures becoming the acceptance tests.
Approving Phase 0 + 1 (two to three days, zero decision risk) answers the only question that can
invalidate the rest: whether the sources are reachable at a price and latency that fits.












