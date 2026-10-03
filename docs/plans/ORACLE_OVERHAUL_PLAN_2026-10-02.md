# ORACLE Selection & Delivery Overhaul — Implementation Plan (2026-10-02)

> **Audience:** an LLM coding agent (Claude Code, Codex, etc.) implementing every fix below, and the
> owner/reviewer approving each PR. Written to be executed top-to-bottom without any other context.
> **Author basis:** independent audit of the 2026-10-02 Top-39 report (224 fixtures, 39 picks), a
> from-scratch reference model run on the same sidecar, and a code read of the scraper, the TS
> pricer, the Python engine, the audit gate, the slip builder, the renderer and the Telegram path.
> **Golden evidence (committed with this plan):** `docs/evidence/golden/2026-10-02/`
> - `sportybet_sidecar_2026-10-02.trimmed.json.gz` — the exact 224-event sidecar the report was built
>   from (player-prop markets removed, everything else byte-identical in content). 1.0 MB.
> - `reference_model.py` + `reference_select.py` — the independent reference oracle used in the
>   audit. `python reference_model.py <outdir> && cd <outdir> && python <path>/reference_select.py`.
>   It is NOT production code; it is the acceptance oracle for the numbers quoted in this plan.

---

## 0. Ground rules for the implementing agent (read first)

1. **Branching:** one branch + one PR per Phase (Section 5), named `bugfix/…`, `feature/…` or
   `chore/…`. Never push to `main`. Conventional Commits. Stack PRs in Phase order; never use
   `--delete-branch` on a stacked train (it closes children).
2. **Verification loop after every change** (`.claude/rules/verification.md`):
   `pnpm turbo run typecheck test --concurrency=1` (OOMs at higher concurrency on this machine),
   `python -m pytest tools/ -q`, and `pnpm biome ci .` before pushing (local `biome check` misses
   import-assist diagnostics CI catches). Diffs > 50 lines get `/gstack-review`.
3. **Python engine manifest lock:** any edit under `tools/oracle_engine/` MUST update the sha256
   lines + changelog in `tools/oracle_engine/SOURCE_MANIFEST.md`, or `test_manifest.py` fails CI.
4. **Surgical edits.** No drive-by refactors. When a section says "delete", delete the code AND its
   tests AND its doc mentions in the same PR.
5. **Flags:** bug fixes are unflagged (they are fixes). Policy changes ship behind the tri-state
   convention used across the repo (`off | shadow | on`, unrecognised ⇒ safe default) and are
   registered in the flag registry (`docs/evidence/PHASE0.md` lists it) and `workflows/markets_v3.md`.
   Owner instruction for this plan: **policy flags default `on` once the Phase-0 golden replay
   acceptance passes** (better results at the next run), with `off` as instant rollback.
6. **Never fabricate data.** Missing ⇒ `null` + documented. Zero is not missing and missing is not
   zero (see D4).
7. **Real money.** Every threshold in this plan is stated with its rationale; do not "tune to make a
   test pass". If an acceptance number cannot be met, stop and report the gap.
8. **Data is never a blocker** (project rule 6): any input that depends on a missing key falls back to
   the Playwright/Google-AI-Mode tier; never return BLOCKED.

---

## 1. Executive summary

### 1.1 What is wrong today (ranked by damage)

| # | Defect | Evidence (2026-10-02) | Effect |
|---|---|---|---|
| 1 | **Card factor inflates probabilities ×1.10** | `volatilityAdjustedProb` (`packages/engine/src/marketsV3/oracleBetMarketEngine.ts:1062-1075`) multiplies by `1−(cards−4)/10` clamped **[0.85, 1.10]**; `cardsProxy` (`:5900`) is the *mean of per-team* yellow averages (~2), compared to a *per-match* threshold (4.0). 179/224 fixtures and 36/39 picks got ×1.10; the other 3 got >1. Reproduces shipped numbers (Bray DC12 fair 0.758×1.1 = 0.834, shipped 83.2%). Test `packages/engine/test/lowVarianceCore.test.ts:123` uses per-match inputs (3.2/4.8). | Every short-priced market with fair p ≈ 0.73–0.76 becomes "+EV". Board floods with DC-12 (19) and 2nd-half DC (10). Independent model: only 2/39 picks positive EV, 27 negative (−4% to −11%). |
| 2 | **Scraper mis-maps DNB / AH / BTTS** | `tools/scrape_fixtures.py:1520-1552` matches by substring (`"draw no bet" in name`, `"asian handicap" in name`, `"both teams" in name`) so half-time variants overwrite full-time. DNB also uses wrong outcome ids (`"5"`,`"6"`; real ids are `4`=Home, `5`=Away). AH reads `o["handicap"]` which SportyBet never sends (line lives in `specifier: "hcp=-0.5"`). Result: `dnb.home` = **2nd-half DNB Away** price on 221/224, `dnb.away` null 224/224, `ah` null 224/224, `btts` null 110/224 although GG/NG exists for 185. | Engine de-vigs DNB/BTTS/AH from these typed fields (`oracleBetMarketEngine.ts:6072-6094`, `findBookOdds :4934-4975`) ⇒ those families are mis-priced or unpriced; they almost never surface. |
| 3 | **Python engine shrinks toward 0.5** | `tools/oracle_engine/oracle_indep_run.py:59,365,565` `p_s = 0.5 + (p−0.5)·0.40`. A true 0.80 becomes 0.62; the file's own comment (`:618`) says "odds < 1.57 could never pass". Crown requires positive shrunk edge (`:935`). | Engine #2 can never champion a low-variance market. Its board only reorders the TS board (`applyPythonBoardAgreement`, `packages/runtime/src/top39Pipeline.ts:173`) — it never vetoes. |
| 4 | **Audit engine runs after shipping, fail-open** | `apps/worker/src/auditSlot.ts` at 09:45 (board ships 09:35), default `shadow`. | Of the three engines only the TS pricer decides. No independent veto exists in practice. |
| 5 | **Under-ban vetoes instead of pivoting** | 1,337 vetoes "under-ban (delivery rule)" (`oracleBetMarketEngine.ts:5956-5962`). Pivot code exists only as an annotation (`pivotedFrom`, `:7004`) on AH legs that pass independently; the older `familyLadder.ts` pivot is not on the live path. | Low-scoring fixtures produce nothing. Reference: 3 of 5 genuine value picks today were Unders; Eldense–Oviedo U2.5 converts to **Oviedo AH +0.5 @1.52, p 70.3% vs fair 61.2%, EV +6.8%**. |
| 6 | **Booking slips wrong** | Report shipped 3 singles + Builder 1 + Builder 2 + Full board (39) + Goals only + DC/1-2 only = 8 tickets. Telegram caption (`apps/worker/src/dailyAcquisition.ts:375-382`) carries **no codes**. Full board 39 legs @12,433: P(hit) ≈ 0.05% even by the engine's own (inflated) numbers. | Owner rule violated (exactly 4 slips, codes with the caption). |
| 7 | **Board is filled to the ceiling** | 39/39 every day because of #1 + SEAT-CARRY waivers (`:6427-6447` lets edge < bar through; `evFloor −0.005`). Caveat text even admits "Near-fair Tier E rows … listed for completeness". `SLATE_CEILING = 50` (`marketsV3/outputs.ts:235`). | Owner rule: 39 is a ceiling; fewer is allowed; zero is allowed. |
| 8 | **Report shows raw implied as "market"** | "82.8% vs 79.4%" — 79.4% = 1/1.26, not the de-vigged fair (73.4%). | The displayed edge understates true model–market divergence by ~6pp; reviewers cannot see the margin. |
| 9 | **Data acquisition gaps** | Season `goals` present 51/224 although league table covered for 182 (93 even have `standings` with gf/ga/played); xG both sides 6/224; topGoals 16, topAssists 11, lineup 21; injuries / goalMinutes / matchStats / referee / weather 0/224. Null Map claims recentGoals/scoringConceding/recentMatchDetails absent 206/206 — sidecar has them 216/203/216 of 224 (audits the wrong object). | λ (expected-goals) inputs are thin; 124/224 fixtures have < 5 league games and their "season O/U%" (n = 1–2) is used as 0%/100% evidence. |
| 10 | **Fixed bars ignore odds band & margin** | `MIN_EDGE_PCT = 2` vs raw implied, `MIN_ODDS = 1.19` (TS) / 1.15 (Py), EV floor 0. SportyBet margin measured on the slate: 5.8% (Asian O/U) … 10.9% (win-either-half). | Short-odds low-variance markets need different, explicit rules; today they pass only via bugs. |

### 1.2 What changes (one paragraph)

One **probability core** (same maths in TS and Python, parity-tested) produces a calibrated
probability per market:
- margin removal: power method for two-way markets, Shin for 1X2;
- a Dixon-Coles scoreline grid on an expected-goals estimate (λ) fitted to the bookmaker's own
  market ladders, nudged by sample-weighted data;
- **no upward multipliers, ever**.

Selection runs **two explicit tracks** with stated parameters: *Value* and *Banker*
(low-variance, fair-or-better). Unders **pivot** to Asian Handicap +0.5/+1.0 for the side a
10-component strength score favours. Each fixture's market is chosen as the cheapest-margin
expression of the same view.

The board is **≤ 39, never padded**. Exactly **4 booking slips** are built from it (Full Board,
Goals Only, DC Only, ACCA Builder top-5) and delivered **with the HTML and in the caption**.

The Python engine becomes a real second key and the audit becomes a pre-ship gate. The scraper is
fixed and its coverage is audited daily. The report is redesigned around the slips, the picks, the
evidence and yesterday's results, at < 6 MB.

### 1.3 Expected, measurable results (acceptance targets on the golden replay + first live week)

| Metric | Today | Target |
|---|---|---|
| Picks whose shipped p exceeds the market-anchored blend (card lift) | 36/39 | **0** |
| Typed DNB = catalogue DNB | 3/224 | **224/224** where listed |
| Typed AH ladder present | 0/224 | **≥ 219/224** |
| Typed BTTS present | 114/224 | **≥ 185/224** (= every fixture listing GG/NG) |
| Season goals present (incl. standings-derived) | 51/224 | **≥ 144/224** |
| xG (real or proxy, both sides) | 6/224 | **≥ 170/224** (proxy wherever SOT/shots exist) |
| Golden-replay picks that the reference rates "Avoid" (EV ≤ −3%) | 27/39 shipped | **0** |
| Golden-replay board size | 39 (forced) | **5–30**, whatever qualifies |
| DC-family share of board | 74% | **≤ 35%** |
| Booking slips built / in caption | 8 / 0 | **4 / 4** |
| HTML size | 20.4 MB | **≤ 6 MB** |
| Live: realised hit-rate vs claimed p, per family, rolling 30d | not measured | gap **≤ 3pp** (calibration panel) |

---

## 2. Owner rulings this plan implements (supersede older rulings where they conflict)

| ID | Ruling (owner, 2026-10-02) | Supersedes |
|---|---|---|
| R1 | 39 is the **maximum** daily picks in the HTML report. Never force/pad from scraped fixtures. Fewer is allowed; 0 is allowed (NO-BET day). | `SLATE_CEILING = 50`; "Tier E fillers listed for completeness"; F-10 note in `handoff.md` |
| R2 | Exactly **4 SportyBet booking slips** from the ≤39 selections: (1) Full Board (≤39), (2) Goals Only, (3) DC Only (1X, 12, X2), (4) ACCA Builder = top 5 by EV & edge. | P3.1 "exactly 3 codes"; EP2-8 singles/builders policy tickets |
| R3 | The 4 slips accompany the HTML report **and** appear in the Telegram caption, daily. | Caption without codes |
| R4 | Unders are not "banned to nothing": an Under signal **pivots to Asian Handicap +0.5 or +1.0** for Home or Away, chosen from multiple granular datapoints (stronger, likelier to score, better form, …). Unders themselves still never ship. | "Owner locked rule ② … veto" as implemented |
| R5 | Low-variance markets (O/U 1.5/2.5/3.5, Asian O2/O3, team totals 0.5/1.5, BTTS Y/N, AH ±0.5/±1.0, DC, DNB, win-either-half, 1H/2H O/U, Both Halves U1.5 – No, Home/Away or O2.5, corners 6.5–11.5, team corners, SOT, 12 & O2.5, top assist) must be **eligible** with explicitly defined parameters instead of the five blocking filters. | Fixed 2pp bar, 1.19 floor, SEAT-CARRY waivers, under-ban veto |

Decision points left to the owner (defaults chosen so work can proceed; each is one constant):
- **OD-1** Banker-track EV tolerance (default `−0.5%`, see S1). Set `0` to require strict +EV.
- **OD-2** Whether 2nd-half DC legs belong in the DC-Only slip (default **no**: full-time 1X/12/X2
  only; 2H-DC rides Full Board).
- **OD-3** ACCA Builder ranking (default EV desc, tie-break edge; alternative: EV×edge product).

---

## 3. As-is architecture (verified by code read)

```
07:00 stats-gapfill ─┐
09:30 acquire: tools/scrape_fixtures.py ──► .tmp/fixtures/sportybet_today.json (sidecar, 224 events)
09:35 apps/worker dailyAcquisition.sendDailyFixtureReport
        └─ runTop39Pipeline (packages/runtime/src/top39Pipeline.ts)
             ├─ Python engine pre-slate run (ORACLE_PYTHON_ENGINE=on default)  [ENGINE 2]
             ├─ runOracleBetMarketSlate → oracleBetMarketEngine.ts            [ENGINE 1 — decides]
             ├─ applyPythonBoardAgreement  (reorders only; never removes)
             ├─ selectionPolicyV2 → boardRows (≤ SLATE_CEILING 50)
             ├─ buildShadowSlip (singles+builders) + buildBookingCodes (3 codes)
             ├─ bookAccumulator per ticket (apps/booking, Playwright)
             ├─ render_top39_html.py → .tmp/reports/oracle-top39-bets-{date}.html (20 MB)
             └─ sendTelegramDocument(caption: "ORACLE — Low-Variance Top-50 (N picks…)")  ← no codes
09:45 auditSlot: tools/oracle_audit/audit_run.py (shadow, fail-open, AFTER ship)        [ENGINE 3]
```

## 4. To-be architecture

```
acquire (fixed parsers + coverage manifest + xG proxy + standings-derived goals)
   │
   ▼
Probability core (TS: packages/engine/src/core/  ≡  Python: tools/oracle_engine/core.py)
   market λ fit (1X2 + O/U ladder + team totals) ─┐
   data λ (xG/proxy, standings, recent-5, venue)  ├─► blended λ ─► Dixon-Coles grid (per-league ρ)
   sample weights n/(n+k), clamp to market ±35%  ─┘        │
   de-vig: power (2-way) / Shin (1X2)                      ▼
   p_model ─► p_blend = q + w·(p_model − q) ─► calibrate (isotonic when n≥200 else identity) ─► p_cal
   (NO upward multipliers; volatility damping may only move p toward q)
   │
   ▼
Candidate builder: every eligible market × fixture (incl. corners/SOT/team-corners/half team totals)
   + empirical corroboration (independent of λ) + margin per market
   │
   ▼
Selection v3: Under→AH pivot · equivalent-expression substitution (min margin) ·
   Value track / Banker track · 1 pick per fixture · ≤ 6 per league family · ≤ 39 · no padding
   │
   ▼
Dual key: Python engine must agree (EV ≥ 0 on its p for same market/direction) ─► demote if not
   │
   ▼
Audit pre-ship gate (row-level fail-closed: price drift, KO passed, unmapped market)
   │
   ▼
4 slips (Full / Goals / DC / ACCA-5) ─► book ─► render (≤ 6 MB) ─► Telegram doc + caption with 4 codes
   │
   ▼
Next day: settle ─► ledger ─► reliability/CLV panel ─► isotonic calibration refit (weekly)
```

---

## 5. Work breakdown

Each item: **Problem → Root cause → Fix (spec) → Parameters → Tests (with expected values) →
Acceptance → Rollback → Effort.** IDs are stable; reference them in commit messages.

Phase order and dependencies:

```
P0 (golden harness) ─► P1 (scraper/data) ─► P2 (probability core) ─► P3 (selection v3)
                                     └──────────────► P4 (three engines) ─┐
P3 ─► P5 (slips & delivery) ─► P6 (HTML) ─► P7 (settlement/calibration/monitoring)
P8 (independent fix list) items are slotted into the phase they touch (tagged).
```

Parallelisable (disjoint files): P1 (Python scraper) ∥ P2-E1/E2 (TS engine core) ∥ P6 renderer
skeleton. Everything in P3 depends on P2.

---

### PHASE 0 — Golden replay harness (do this first; ~3 h)

#### G1. Golden loader + offline replay CLI
- **Problem:** no deterministic way to prove a change improves the board; the live sidecar is
  overwritten daily.
- **Fix:**
  1. `packages/runtime/src/goldenReplay.ts`: `loadGoldenSidecar(path): SportyBetEvent[]` (gunzip +
     JSON parse; events shape is the live sidecar shape).
  2. `packages/runtime/scripts/replay_golden.mjs` — runs `runOracleBetMarketSlate` +
     selection + `buildBookingCodes` with `nowUtc = 2026-10-02T08:57:00Z`, **no booking, no
     network, no Telegram**; writes `.tmp/replay/2026-10-02/board.json` and `slips.json`.
  3. Python: `tools/oracle_engine/golden.py` exposing `load_golden(path)`; `oracle_indep_run` gains
     `--sidecar <path>` and `--now <iso>` arguments (update manifest).
  4. Root `package.json` script: `"replay:golden": "node packages/runtime/scripts/replay_golden.mjs docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.trimmed.json.gz"`.
- **Tests:** `packages/runtime/test/goldenReplay.test.ts` — loads 224 events; first event
  `eventId === "sr:match:68932364"`, `home === "Kazakhstan"`.
- **Acceptance:** `pnpm replay:golden` finishes < 120 s, produces a board.

#### G2. Baseline snapshot
- Run G1 on the **unmodified** code; commit `docs/evidence/golden/2026-10-02/baseline_board.json`.
  Expect 39 rows (matching the delivered report). Every later phase diffs against it in its PR
  description (count, family mix, mean EV by the reference model, list of rows added/removed).

#### G3. Reference-model acceptance oracle
- Port `docs/evidence/golden/2026-10-02/reference_model.py` evaluation into a test helper
  `tools/test_golden_acceptance.py` that:
  1. runs the reference on the golden sidecar,
  2. reads `.tmp/replay/2026-10-02/board.json`,
  3. asserts the acceptance numbers in §1.3 that are computable offline.

  Concretely, it must assert:
  - **No "Avoid" rows:** no board row matches a reference "Avoid" (reference EV ≤ −3%) on the same
    fixture + same market.
  - **Reference value picks recovered:** at least **3 of these 6** appear, matched on the same
    fixture and the same direction family (an AH pivot counts for an Under):
    - Naestved–Nykoebing Over 1.5
    - Suriname Over 0.5
    - Dukla–Jablonec Over 1.5
    - St Kitts–Cuba Over 1.5
    - Eldense–Oviedo → Oviedo AH +0.5
    - Dundalk–Bohemians Over 1.5
  - **Board size** in [5, 30].
  - **DC share** ≤ 35%.

  Fixtures that kicked off before 08:57Z on 2026-10-02 are not shippable in the replay.

---

### PHASE 1 — Data acquisition (scraper) (~1.5 d)

All in `tools/scrape_fixtures.py` unless stated. Tests in `tools/test_scrape_fixtures_odds.py`
(new) using markets reconstructed from the golden (`{"markets": event["odds"]["allMarkets"]}` —
entries keep `id`, `name`, `specifier`, outcome `id`/`desc`/`odds`).

#### D1. `_parse_odds`: id-exact market matching (fixes DNB / BTTS / AH)
- **Root cause** (`:1520-1552`): branch conditions `mid == "16" or "asian handicap" in name`,
  `mid == "29" or "both teams" in name or "btts" in name`, `mid == "11" or "draw no bet" in name`;
  half-time markets (`"1st Half - Draw No Bet"`, `"2nd Half - Draw No Bet"`, `"1st Half - Asian
  Handicap"`, `"Both Teams to Score in Both Halves"`) come later in the list and overwrite. DNB
  outcome ids wrong (`"5"`/`"6"`; live ids `4`=Home, `5`=Away). AH outcomes carry no `handicap`
  key; the line is in `specifier` (`hcp=-0.5`) and the outcome desc (`"Home (-0.5)"`); outcome ids
  are `1714` (Home) / `1715` (Away).
- **Fix:**
  ```python
  # match by market id ONLY; names are display text and are shared by half variants
  if mid == "11":   # Draw No Bet (full time)
      result["dnb"] = {"home": outcomes.get("4"), "away": outcomes.get("5")}
  elif mid == "29": # GG/NG (full time)
      result["btts"] = {"yes": outcomes.get("74"), "no": outcomes.get("76")}
  elif mid == "16": # Asian Handicap (full time), one market per line
      line = _spec_num(spec, "hcp")          # "hcp=-0.5" -> -0.5
      if line is not None:
          ladder = result.setdefault("ahLadder", {})
          ladder[_fmt_line(line)] = {"home": outcomes.get("1714"), "away": outcomes.get("1715")}
  ```
  After the loop: `result["ah"] = closest-to-zero non-null pair from ahLadder` (back-compat shape
  `{line, home, away}`), and keep `ahLadder` (new key). Add `_spec_num(spec, key)` helper that parses
  `k=v|k2=v2` specifiers. Keep the existing `mid == "1"`, `"18"`, `"19"`, `"20"`, `"10"` branches
  (already id-based) but **drop every `or "<name>" in name` fallback** in the function.
- **Also fix every consumer of the typed fields** so they read the new truth:
  `packages/runtime/src/oracleBetMarketSlate.ts:244-247` (map `ahLadder` through as
  `ahLadder: Record<string,{home,away}>`), `sidecarOdds.ts:29-30,84-85`, `selectFixtures.ts:1240`,
  `clvLedger.ts:83-84`, `dnbDetector.ts`, `closing_odds_snapshot.py` (`_SNAPSHOT_FIELDS` add
  `ahLadder`), `fixtureWorkbook.ts:121-122`, `dailyFixtureReport.ts:67-69`.
- **Tests (expected values from the golden):**
  | Event | dnb | btts | ah (closest to 0) | ahLadder sample |
  |---|---|---|---|---|
  | Kazakhstan v Moldova `sr:match:68932364` | `{home:"1.38", away:"3.10"}` | `{yes:"2.20", no:"1.67"}` | `{line:0, home:"1.38", away:"3.10"}` | `"-0.5":{home:"1.91",away:"1.90"}`, `"1":{home:"1.06",away:"9.50"}`, `"0.5":{home:"1.23",away:"4.20"}` |
  | Belgium v Turkiye `sr:match:68931482` | `{home:"1.26", away:"3.90"}` | `{yes:"1.61", no:"2.35"}` | `{line:0, home:"1.26", away:"3.90"}` | `"-1":{home:"1.91",away:"1.90"}`, `"0.5":{home:"1.19",away:"4.80"}` |
  - **Select golden events by `eventId`, never by team name** — the slate has two fixtures with
    home "Belgium" (v Turkiye and v Northern Ireland, DNB 1.09/6.20). Note the catalogue's `name`
    for id 16 is the display text "Handicap"; only `id` + `specifier` are reliable.
  - Property test over all 224 golden events: whenever the catalogue lists market id `11`, typed
    `dnb` equals the catalogue pair; whenever id `29`, typed `btts` equals it; `ahLadder` has one
    entry per id-`16` market.
- **Acceptance:** golden re-parse: dnb match 224/224 where listed, ahLadder ≥ 219, btts ≥ 185.
- **Effort:** 2 h.

#### D2. Season goals: fix id trap + derive from standings
- **Problem:** `goals` present 51/224; 93 fixtures have `standings` (with `gf/ga/played`) but no
  `goals`; 131 have `statscoverage.leaguetable = true` but no goals.
- **Root cause hypothesis (verify first, do not assume):** `_parse_goals` (`:1787`) keys
  `stats_season_goals` rows by `team._id` and compares with `home_id`; the same `_id`-vs-`uid` trap
  documented for H2H/overunder (`:2864` comment). Verify by fetching
  `stats_season_goals/{season_id}` for 3 of the 93 fixtures (use the `sportybet-stats-probe` skill)
  and logging which id field matches.
- **Fix:**
  1. Match on `team._id` **or** `team.uid` (try both against `home_id`/`home_uid`).
  2. If still absent and `standings.{side}.played ≥ 1`, derive
     `{avg_scored: gf/played, avg_conceded: ga/played, n: played, src: "standings"}`.
  3. Always emit `n` (matches) and `src` (`"season_goals" | "standings"`).
- **Tests:** synthetic payload where ids only match by `uid` ⇒ parsed; standings-only fixture ⇒
  `src == "standings"`, values = gf/played rounded 3dp (golden example: a fixture with standings
  `home {played: 8, gf: 14, ga: 14}` ⇒ `{avg_scored: 1.75, avg_conceded: 1.75, n: 8}`).
- **Acceptance:** golden re-derivation coverage ≥ 144/224.

#### D3. Carry sample size `n` on every aggregate
- **Problem:** `overunder.*_pct`, `possessionValue.*_avg`, `recentCorners`, `disciplinary`,
  `scoringConceding` are emitted without the match count, so 1-match "100%" and 30-match "100%"
  look identical. 124/224 fixtures have < 5 league games.
- **Fix:** each parser adds `n` per side (from the endpoint's `matches`/`total`/count of rows).
  `recentCorners`/`recentCornersAgainst` become `{home: {avg, n}, away: {avg, n}}` **behind a
  version bump** of the sidecar (`schemaVersion: 2` at top level); the TS adapter accepts both
  shapes for one release.
- **Tests:** each parser fixture asserts `n`. Adapter test accepts v1 and v2 shapes.

#### D4. Zero-as-missing guard
- **Problem:** 3 Danish fixtures show `goals = {0,0,0,0}` with 9 games played (placeholder).
  Engine fallback `?? leagueGpg/2` (`oracleBetMarketEngine.ts:1412`) does not catch `0`; DQS adds
  +15 for "goals present" (`:2225`).
- **Fix (scraper):** if `scoredsum` and `concededsum` are both 0 (or missing) while `matches ≥ 3`,
  emit `null` for that side and log `[scrape] WARN zero-placeholder goals <team>`.
  **Fix (engine):** a shared `isUsableRate(v, n)` = `v != null && (v > 0 || n < 3)`; DQS credit
  only when usable.
- **Tests:** placeholder payload ⇒ `null`; engine fixture with zeros + `n=9` ⇒ λ falls back, DQS
  not credited.

#### D5. xG coverage: wire the proxy tier into the sidecar
- **Problem:** both-sides xG on 6/224. `tools/out/xg_proxy_coeffs.json` exists (P6.3, R² 0.18/0.16,
  `goals_proxy`) but "sidecar feed wiring deferred" (handoff P6.4).
- **Fix:**
  1. In `enrich_sportybet_events`, after real-xG lookup (`_xg_for`), if a side is missing and
     `possessionValue.{side}` has shots/SOT with `n ≥ 3`, compute
     `xgf = a·SOT + b·shots_off + c·blocked + d` using the fitted coefficients, and `xga` from the
     opponent's figures where available; emit `{xgf, xga, src: "gismo-proxy", n}`.
  2. Shot-based expected-goals proxies are standard where event-level xG is unavailable (Wheatcroft
     2020 forecasts goals from shots/corners;
     [arXiv 2001.09097](https://arxiv.org/pdf/2001.09097)); the low R² is why the proxy gets a
     **lower weight** than real xG in E3.
- **Tests:** proxy computed for an event with SOT and no real xG; `src` stamped; real xG never
  overwritten.
- **Acceptance:** golden re-enrichment ≥ 170/224 both sides (real or proxy).

#### D6. Top scorers / assisters coverage (16 / 11 of 224)
- Same `_id`/`uid` trap suspected in `_parse_top_goals`/`_parse_top_assists` (`:2390`, `:2503`) —
  they accept `team_id, team_uid`; verify which matches with the probe skill, fix, and **emit the
  top 5 per team** (name, goals, assists, matches) instead of only the top 1 (needed for E7 top-
  assist pricing and for the key-player concentration signal in E6).
- **Acceptance:** ≥ 60% of fixtures with `statscoverage.topgoals = true` carry data.

#### D7. Dormant endpoints (0/224): injuries, goalMinutes, matchStats, referee, weather, lineup (21)
- **Fix:** for each, run the `sportybet-stats-probe` skill against 5 golden event ids, record the
  real response shape in `docs/step6_endpoint_matrix.json`, fix the parser, and add a recorded-
  payload test. Weather/referee come from separate tables (`_load_weather_table`,
  `_load_referee_assignments_table`): verify the producing tools ran (check
  `.tmp/` artifacts' dates) and that keys match (`normalise()` names). If an endpoint truly does not
  exist for a competition, record `unsupported` per competition, not per fixture.
- **Acceptance:** each field either ≥ 50% coverage on leagues where `statscoverage.<flag> = true`,
  or documented `unsupported` with the probe evidence.

#### D8. Daily endpoint-coverage manifest + alert
- **Fix:** new `tools/audit_endpoint_coverage.py --date YYYY-MM-DD` reading the sidecar; writes
  `.tmp/coverage/endpoint_coverage_{date}.json`:
  `{field: {present, eligible (statscoverage says available), pct, median7d, delta}}` for every stats
  key + typed odds key (`dnb`, `btts`, `ahLadder`, `xg`, `goals`, …).
  Run it in the pipeline right after acquisition. Alert (worker log `[coverage][ALERT]` + one line
  in the caption) when any field drops > 20 points vs its 7-day median. The HTML renders it (R5).
- **Tests:** synthetic sidecar ⇒ expected pct; alert fires on a 30-point drop.

#### D9. Team-name entity resolution sanity (from audit)
- Seen on the slate: stats entity `"Dinamo 1948"` for `"FC Dinamo Bucuresti 1948 2"` (reserve side
  may be getting first-team stats); `"De Red FC"` for `"Dejan FC"`. Add a check in enrichment:
  when the listing team name contains a reserve marker (`" 2"`, `" II"`, `" B"`, `"U19/U21/U23"`,
  `"Women"`, `"(W)"`) and the stats team name does not, set `stats.entityMismatch = true`. The
  engine then sets `wModel = 0` for that fixture (market-only pricing, no edge claims). Mirrors
  memory rule "disambiguate fixture level".

---

### PHASE 2 — Probability core (TS engine #1, mirrored in Python engine #2) (~2 d)

New shared folder `packages/engine/src/core/` (TS) and `tools/oracle_engine/core.py` (Python). The
TS live pricer (`oracleBetMarketEngine.ts`) and the Python engine both call it. Parity test in P4.

#### E1. Remove the card-factor lift (critical, unflagged bug fix)
- **Fix** in `volatilityAdjustedProb` (`oracleBetMarketEngine.ts:1062-1075`):
  ```ts
  // cardsMatch = expected TOTAL cards in the match (both teams)
  if (fixtureCardsAvg != null && fixtureCardsAvg > 0) {
    cardFactor = Math.min(1.0, Math.max(0.85, 1 - (fixtureCardsAvg - 4.0) / 10)); // never > 1
  }
  // pAdj may only move TOWARD the market fair q, never away from it / never above probBlended
  const damped = qFair + (probBlended - qFair) * (1 - sigmaModel) * cardFactor;
  ```
  Note the semantic change: today `pAdj = probBlended × (1−σ) × cardFactor` damps toward **0**,
  which is wrong for a probability (it lowers favourites' p and raises nothing). Damping must shrink
  the **model's deviation from the market**, i.e. toward `qFair`.
  `cardsProxy` (`:5900`) becomes `yH + yA + rH + rA` (sum of per-team averages = expected match
  total), using `null` (not 2.0) when a side is missing.
- **Tests** (`packages/engine/test/lowVarianceCore.test.ts`, rewrite lines 117-125):
  - `volatilityAdjustedProb(0.75, 0.75, 0.75, 4.0).pAdj === 0.75`
  - `volatilityAdjustedProb(0.80, 0.85, 0.75, 2.0).pAdj ≤ 0.80` and `≥ 0.75`
  - card-heavy: `(0.80, 0.80, 0.75, 5.5)` ⇒ `0.75 + 0.05·1·0.85 = 0.7925`
  - property test (1,000 random tuples): `min(q,pb) ≤ pAdj ≤ max(q,pb)`.
- **Acceptance (golden replay):** count of rows with `pAdj > probBlended` = **0**; DC-12 rows drop
  from 19 to ≤ 8.
- **Effort:** 1 h + tests.

#### E2. Margin removal (de-vig) done right, everywhere
- **Current:** `devig2` proportional for two-way; DC fair `2·inv/Σinv`; Shin default for 1X2
  (`ORACLE_DEVIG` explicit shin per handoff Ph4).
- **Fix:** `core/devig.ts`:
  - two-way markets (O/U, team totals, BTTS, DNB, AH, half totals, corners, SOT, either-half,
    or-markets): **power method** — solve `Σ p_i^k = 1` for `k` (bisection, 1e-10 tol). Research:
    the power method outperforms multiplicative and matches or beats Shin across bookmakers, and
    assigns favourites more of the true probability, which matches the favourite–longshot bias
    ([Clarke et al. 2017, *Adjusting bookmaker's odds to allow for overround*](https://outlier.bet/wp-content/uploads/2023/08/2017-clarke-adjusting_bookmakers_odds.pdf);
    [pena.lt 2025 review](https://pena.lt/y/2025/09/14/from-biased-odds-to-fair-probabilities/)).
  - 1X2: keep **Shin** (designed for informed/uninformed bettor mix on multi-way books).
  - DC / DNB / AH ±0.5 are **derived from the de-vigged 1X2** (`P(1X)=pH+pD`, `DNB_home =
    pH/(pH+pA)`, `AH home −0.5 = pH`) and **cross-checked** against their own de-vigged pair; if
    the two differ by > 4pp, use the 1X2-derived value and flag `crossMarketGap` (do not veto).
  - **Whole-line AH (±1.0) and Asian totals (2.0/3.0) push handling:** the book's two-way pair
    prices outcomes *conditional on no push*. Compare `p_win/(1−p_push)` against the de-vigged
    fair; EV = `p_win·odds + p_push·1 − 1`. (The reference model's naive comparison of `p_win`
    with fair shows the trap: Hungary AH Away +1.0 `p_win 0.597` vs `fair 0.728` with 22% push.)
  - `margin` (overround − 1) stored on every candidate; displayed in the report.
- **Tests:** power devig of `(1.47, 2.75)` ⇒ sums to 1, favourite share > proportional share; Shin
  on `(1.97, 3.39, 4.61)` sums to 1; AH+1.0 conditional comparison on a constructed grid.
- **Golden acceptance:** median margin per family reproduces the audit table within 0.2pp:
  Asian O/U 5.8%, corners 6.0%, team corners 6.1%, AH±1 7.0%, O/U1.5 7.3%, AH±0.5 7.6%, team
  total 0.5 8.1%, DC 8.9%, O/U2.5 8.8%, DNB 9.7%, 1X2 9.9%, BTTS 10.1%, win-either-half 10.9%.

#### E3. Expected-goals (λ) construction
- **Problems:** λ can be wildly off the market (Ranheim engine μ 6.95 vs book 3.82; Rosenborg
  league-baseline 2.58 vs book 4.11); thin samples (n = 1–2) are used as season evidence.
- **Fix (`core/lambda.ts`):**
  1. **Market λ**: fit `(λH, λA)` by weighted least squares to the de-vigged 1X2 (weights 2,1,2),
     O/U 1.5/2.5/3.5 (O2.5 weight 2), and both team-total ladders 0.5/1.5 on the Dixon-Coles grid
     (Nelder-Mead in log-space, start `(1.4, 1.1)`). This is the reference model's
     `fit_market_lambda` — port it.
  2. **Data λ** = weighted mean of available sources, each `(att_side + def_opp)/2`, with weights
     `w_src · n/(n + k)`, `k = 6`:
     | Source | w_src | n | notes |
     |---|---|---|---|
     | real xG (venue split if `venueN ≥ 4`) | 0.45 | xG match count | |
     | proxy xG (D5) | 0.20 | proxy n | |
     | season goals / standings (D2) | 0.30 | played | only if `n ≥ 5` |
     | recent-5 (recency weights 0.40/0.25/0.15/0.12/0.08 — existing) | 0.20 | 5 | |
     | venue splits (scoringConceding) | 0.10 | its `matches` | |
     HFA: ×1.10 home / ×0.92 away **only** when no venue split was used (existing rule).
  3. **Clamp** data λ to market λ × [0.65, 1.35] per side (no data source may claim a
     scoring rate more than 35% away from the book without real xG; with real xG the band is
     [0.55, 1.45]).
  4. **Blend:** `λ = λ_mkt + w_data·(λ_data − λ_mkt)`, `w_data = min(0.45, Σ effective weights ×
     0.5)`; `w_data = 0` when the only data is league baseline, when `entityMismatch` (D9), or when
     both sides have < 3 usable boxes.
- **Tests:** Ranheim golden fixture ⇒ `μ ≤ 3.82 × 1.35 = 5.16` (today 6.95); Rosenborg ⇒ `w_data
  = 0` if only baseline; synthetic `n=1` season source ⇒ effective weight `1/7`.

#### E4. Draws, halves and the scoreline grid
- **Evidence:** slate's own 2,151 recent boxes: FT draw 20.0%, 1H draw 37.4%, **2H draw 30.9%**,
  43.1% of goals in the 1st half. Independent Poisson underestimates draws (0-0, 1-1); Dixon-Coles
  τ or diagonal inflation corrects it ([Karlis & Ntzoufras 2003](http://www2.stat-athens.aueb.gr/~jbn/papers2/08_Karlis_Ntzoufras_2003_RSSD.pdf);
  [arXiv 2103.07272](https://arxiv.org/pdf/2103.07272)).
- **Fix:**
  - ρ per league from `RHO_BY_LEAGUE` (Python `oracle_indep_model.py:36`, currently empty) filled by
    `tools/fit_rho_byleague.py` when `n ≥ 100`; default ρ = −0.10 (TS currently −0.13).
  - Half split share `FH = 0.44` default (empirical 0.431 on this slate; literature ≈ 0.44–0.45),
    per-league override when the ledger has ≥ 150 matches with HT scores.
  - Halves are **not independent** in practice (score-state effects); apply a 2H draw sanity check:
    model 2H draw must be within ±6pp of the league empirical 2H draw rate when n ≥ 100, else
    blend 50/50 toward it.
  - Optional diagonal inflation `θ` (Karlis–Ntzoufras) behind `ORACLE_DRAW_INFLATION` (shadow),
    fit θ per league family from the ledger.
- **Tests:** grid sums to 1; with ρ = −0.10, λ = (1.4, 1.2): P(draw) ≥ independent-Poisson P(draw);
  2H DC "Home or Away" on golden Ranheim ≤ 0.72 (engine shipped 0.823).

#### E5. Calibration layer (replaces SHRINK_ALPHA toward 0.5)
- **Python bug (engine #2):** `p_s = 0.5 + (p − 0.5)·0.40` (`oracle_indep_run.py:59,365,565`)
  shrinks toward a coin flip, killing every short-priced market. **Replace** with shrink toward the
  market: `p_s = q + α·(p − q)`, `α = 0.5` until calibrated.
- **Both engines:** `core/calibrate.ts|py` — per market family, isotonic regression of
  realised outcome on `p_blend` once the ledger has `n ≥ 200` settled rows for that family (else
  identity). Calibration-optimised selection is materially more profitable than accuracy-optimised
  selection in betting ([Walsh & Joshi 2024, *ML for sports betting: accuracy or calibration?*](https://arxiv.org/pdf/2303.06021)),
  and Kelly staking presumes calibrated p.
- **Winner's-curse haircut:** selecting the max-EV candidate among many biases the chosen p upward.
  Apply `p_ship = p_cal − 0.25·σ_p`, where `σ_p = |p_model − q|·0.5` (the existing σ_model), before
  computing ship EV.
- **Tests:** isotonic fit on synthetic over-confident data reduces Brier score; identity when n < 200;
  Python shrink of `p=0.80, q=0.73` ⇒ `0.765` (was 0.62).

#### E6. Empirical corroboration engine (independent of λ)
- **Why:** "strong data support" must be measured on raw outcomes, not on the same λ that produced
  p. The reference model's `emp_*` logic is the spec.
- **Spec (`core/corroboration.ts`):** for each candidate return `[{source, rate, n}]` where `rate` is
  the empirical frequency of the bet winning:
  | Family | Sources (each needs n ≥ 5 unless noted) |
  |---|---|
  | Totals over/under L | last-10 boxes (both teams' last-5) `tot > L`; season O/U% (only if played ≥ 5); H2H (n ≥ 3, last 6 years, recency-weighted) |
  | Team total side L | own scored > L last-5; opponent conceded > L last-5; venue scoring (1 − FTS rate) for L = 0.5 |
  | BTTS Y/N | last-10 BTTS; venue BTTS rates; H2H |
  | 1H / 2H totals | last-10 HT goals (`htGf+htGa`); 2H goals (`gf−htGf + ga−htGa`); season HT O/U% (played ≥ 5) |
  | DC / DNB / AH | side not-lost / won rates last-5; opponent lost rates; draw-free rate; H2H no-draw; standings W/D/L per game (played ≥ 5) |
  | Either half | side won a half in last-5 (from HT/FT boxes) |
  | Both-halves U1.5 No | last-10 rate of "some half had ≥ 2" |
  | Corners / team corners | recentCorners + recentCornersAgainst means (n), possessionValue corners_avg; **both** must agree in direction |
  | SOT | possessionValue SOT avg both sides (n ≥ 3) |
  A source **supports** when `rate ≥ q_fair − 0.02`; **contradicts** when `rate < q_fair − 0.10`.
- **Tests:** golden Naestved O1.5 ⇒ supports = 3/3 (boxes 1.0 n=9, season 0.945, H2H 0.8); golden
  Llanelli Home O0.5 ⇒ "own scored last-5 = 0.2" contradicts.

#### E7. Markets that are not modelled or have no usable data
| Market | Today | Fix |
|---|---|---|
| Corners total 6.5 / 12.5 | MarketType has 7.5–11.5 only | Add `corners_over_6_5`, `corners_over_12_5` (+unders for pivot logs); NB model mean = `0.6·market-fit + 0.4·data` with dispersion fitted per league (default var = 1.3·mean). Corners are over-dispersed; NB/geometric-Poisson beat Poisson ([arXiv 2112.13001](https://arxiv.org/pdf/2112.13001)). |
| Team total corners (900300/900301) | not a MarketType | Add `team_home_corners_over_{L}` / `team_away_corners_over_{L}` for L ∈ {2.5…7.5}; NB per team; data mean `(own for + opp against)/2`. |
| Shots on target total/team (900393/900546/900547) | only `shots_over_*` (total shots) | Add `sot_over_{L}`, `team_home_sot_over_{L}`, `team_away_sot_over_{L}`; NB disp 1.4. |
| 1H/2H team totals (69/70/91/92) | not modelled | Add `fh_team_{home,away}_over{05,15}`, `sh_team_…`; grid halves. |
| Home/Away or Over 2.5 (854/858) | MarketType exists; catalogue scan must map desc `"Home Team or Over 2.5"` / `"Away or Over 2.5"` | Fix `scanCataloguePrices` keys; price from grid `(I>J)∪(I+J>2.5)`. |
| 12 & Over 2.5 (DC & O/U 2.5) | `dc12_and_over25` exists | Map from catalogue market `"Double Chance & Over/Under 2.5"`; price joint on the grid (not product of legs). |
| Asian Over 2.0 / 3.0 | `over20`, `over30` exist | Ensure push-aware EV (E2). |
| Both Halves U1.5 – No | `bh_under15_no` exists | Price with half grids; corroboration E6. |
| **Top assist / score-or-assist** | no data, no type | **Shadow only** (never ships until ledger n ≥ 100): `P(player involved) = 1 − exp(−λ_team · share)`, `share = (goals + assists)/team goals` from D6 top-5 lists; price "To Score or Assist" (800289) outcomes. Rendered in a "Player watch" panel. |
- **Tests:** each new type has a catalogue-scan test against the golden (e.g. Belgium v Turkiye
  `sr:match:68931482`: home team corners (id 900300, total=4.5) O 1.46 / U 2.65; SOT total
  (id 900393, total=8.5) O 1.49 / U 2.38).

#### E8. Delete the waivers and the hacks
- Remove SEAT-CARRY / `richOverride` waivers (`:5621`, `:5987`, `:6008`, `:6427-6447`) and the
  `evFloor −0.005` path (`:6461`). Rationale: they exist only to let below-bar rows through and
  are the mechanism that fills the board.
- `MIN_ODDS`: TS 1.19 → **1.15** (matches Python and SportyBet's practical floor); the ACCA builder
  has its own 1.20 floor (B1).
- Remove the `LOW_VARIANCE_TYPES` one-step tier boost justified by "Aug-28 settlement DC12 83.3%"
  (`:1077-1080`, n too small to justify a structural boost).
- Python: remove `score -= 8.0` "half-DC/DNB artifact" penalty (`oracle_indep_run.py` score_candidate)
  once D1 fixes the DNB data it compensated for.

---

### PHASE 3 — Selection policy v3 (~1.5 d)

Single module `packages/engine/src/marketsV3/selectionV3.ts` (+ Python mirror). Flag
`ORACLE_SELECTION_V3` (`off|shadow|on`, default `on` after G3 passes).

#### S1. Two tracks with explicit parameters (replaces the "five filters")

Let `p` = shipped probability (E5), `q` = de-vigged fair (E2), `o` = offered odds,
`EV = p·o − 1` (push-aware for whole lines), `edge = p − q`, `m` = market margin, `C` = number of
supporting corroboration sources (E6), `X` = contradicting sources.

| Parameter | Value track | Banker track (low-variance) | Rationale |
|---|---|---|---|
| Odds band | 1.15 – 3.50 | 1.15 – 1.45 | > 3.5 = lottery; banker = low variance by definition |
| Probability | p ≥ 0.50 | **p ≥ 0.78** | banker = high hit-rate |
| EV floor (by odds) | [1.15,1.40): **+1.0%**; [1.40,2.00): **+2.0%**; [2.00,3.50]: **+3.5%** | **≥ −0.5%** (OD-1) | required edge scales with return variance; short prices are most efficient (favourite–longshot) so smaller real edges are credible there |
| Edge vs fair | ≥ **+1.5pp** | ≥ **+1.0pp** | model must sit above the margin-free price, not the raw price |
| Corroboration | C ≥ 2, X = 0 | **C ≥ 3, X = 0**, each n ≥ 5 | banker carries the least margin for error |
| Market margin | m ≤ 12% | m ≤ 10% | > 12% is a stale/error quote or a market not worth playing |
| Data quality | λ data weight > 0 | λ data weight > 0 and ≥ 2 independent data sources | no edge claims on market-only fixtures |
| Max divergence | |p − q| ≤ 15pp (G1, existing) | ≤ 10pp | larger gaps are model error (post-mortem F3) |
| Stake | quarter-Kelly on p, cap 2% | flat **0.5%** | |

Ranking inside the board: Value rows first (by EV desc, tie-break edge), then Banker rows (by p
desc). The **report** labels the track on every row.

Why not simply delete the EV floor: margins of 6–11% compound; any leg with negative EV makes an
accumulator worse multiplicatively ([Whelan, *Why bookmakers love multi-leg bets*](https://finemarginskarlwhelan.substack.com/p/why-bookmakers-love-multi-leg-bets)).
The banker tolerance (−0.5%) is the smallest concession that admits fair-priced high-probability
legs; it is tracked separately in the ledger and can be set to 0 (OD-1).

#### S2. Margin-aware equivalent-expression substitution
- For each fixture, group candidates by **view** (the same football claim expressed in several
  markets):
  - "≥ 2 goals": O1.5, Asian O2.0, Home/Away or O2.5, team overs.
  - "side not losing": DC 1X/X2, AH +0.5, DNB + draw refund via AH 0.
  - "side ≥ draw within 1 goal": AH +1.0.
  - "no-draw": DC 12, 12 & O2.5.
  - "goals in a half": 1H/2H O0.5, both-halves U1.5 No.
- Inside a view, keep the expression with the **highest EV after margin** (Asian O/U carries 5.8%
  margin vs O/U 2.5's 8.8% on this slate). Ties ⇒ lower variance (higher p).
- **Test:** golden fixture with both O1.5 and Asian O2.0 qualifying ⇒ the higher-EV expression is
  kept and the other is listed as "alternative" in the drill-down.

#### S3. Under → Asian Handicap pivot (R4)
- **Trigger** (per fixture): the best goals-family candidate before the ban is an Under that passes
  S1 on its own (Value or Banker), **or** `P(U2.5) ≥ 0.58` and `μ ≤ 2.35`.
- **Strength score** `S = Σ w_k · z_k` (home − away; `z_k = clamp(raw_k / scale_k, −2, 2)`):
  | k | Component (home − away) | w | scale | Source |
  |---|---|---|---|---|
  | 1 | logit(pH_fair) − logit(pA_fair) | 0.30 | 1.0 | de-vigged 1X2 (anchor) |
  | 2 | (xgf − xga)_home − (xgf − xga)_away (real ×1, proxy ×0.5 weight) | 0.15 | 1.0 | D5 |
  | 3 | season goal-difference per game (n ≥ 5) | 0.12 | 1.0 | D2/standings |
  | 4 | recent-5 goal-difference per game | 0.10 | 1.5 | recentMatchDetails |
  | 5 | last-5 points per game (W3 D1) | 0.08 | 1.5 | form |
  | 6 | points-per-game in table (n ≥ 5) | 0.07 | 1.0 | standings |
  | 7 | venue split: home scoring rate at home − away scoring rate away | 0.06 | 1.0 | scoringConceding |
  | 8 | SOT per game | 0.05 | 3.0 | possessionValue |
  | 9 | H2H dominance, recency-weighted (last 6 years) | 0.04 | 1.0 | h2h |
  | 10 | rest-days difference (cap ±3) | 0.03 | 3.0 | congestion |
  Missing components: weights renormalise; require component 1 + ≥ 3 others. "Likely to score":
  `P(side ≥ 1 goal) ≥ 0.65` is a tie-breaker.
- **Choice:**
  1. `side = sign(S)` when `|S| ≥ 0.15`; otherwise "balanced" ⇒ evaluate both sides.
  2. Candidates for the chosen side(s): **AH +0.5** (odds ≥ 1.25) and **AH +1.0** (odds ≥ 1.30;
     push-aware EV; existing H-5 guard `familyLadder.pivotValueGuard` reused), and **AH 0** (DNB)
     only if the side is the stronger one and P(win) ≥ 0.45.
  3. Price on the **low-total grid** (same λ; low μ raises cover probability for + lines).
  4. Keep the max-EV candidate that passes S1 (Value or Banker). If none passes ⇒ **no pick** for
     that fixture (a valid outcome).
  5. Stamp `pivotedFrom: "<Under label>"`, `strength: S`, components, and record the original
     Under in the shadow ledger (`shadowUnder: true`) so its real hit-rate is measured.
- **Golden expectations:**
  - Eldense–Oviedo (U2.5 @1.50, p 0.698) ⇒ **Oviedo AH +0.5 @1.52**, p ≈ 0.70, fair 0.612, EV ≈ +6.8%.
  - Seekirchen–Gurten (U3.5) ⇒ Seekirchen AH +0.5 @1.67 EV ≈ +1.9%. Fails the Value floor for
    1.40–2.00 (+2.0%), so **no pick** unless the strength score flips the side.
  - Hungary–Georgia ⇒ Georgia AH +1.0 @1.31 must be evaluated push-aware (22% push); expected
    no pick.
- **Tests:** unit tests for strength-score sign on synthetic data; golden assertions above.

#### S4. One pick per fixture, ≤ 39, no padding
- Crown per fixture: highest `rankKey = EV_ship × (1 + 0.05·C)` among S1-passing candidates (Value
  outranks Banker at equal key). Max 1 per fixture, ≤ 6 per league family, ≤ 39 total.
- `SLATE_CEILING` (`marketsV3/outputs.ts:235`) → **39**; `boardCounts.ceiling`
  (`top39Pipeline.ts:1170`) → 39; delete "Tier E/filler" code paths (`fillerTier3`, `:9005`) and
  the caveat sentence about Tier E rows (renderer).
- **Zero picks:** pipeline still renders and delivers a NO-BET card (B4).

#### S5. Kickoff lead time
- Ship only fixtures with KO ≥ delivery time + **60 min** (today a pick with KO 10:00 UTC was
  delivered 08:59 with "bettable by 09:15"). Rows with KO between +15 and +60 min may appear in the
  table as "late — single only", never in a slip.

#### S6. Staking
- Quarter-Kelly on `p_ship`, cap 2% (Value); flat 0.5% (Banker); 0.25% for pivots until ledger
  n ≥ 50. Remove the calibration `calibFactor` multiplication of stakes once E5 isotonic is live
  (double counting).

---

### PHASE 4 — The three engines working as one (~1.5 d)

#### T1. Parity contract (TS engine #1 ≡ Python engine #2)
- `packages/engine/test/coreParity.test.ts` + `tools/oracle_engine/test_core_parity.py` read
  `docs/evidence/golden/2026-10-02/parity_cases.json` (generated once from the TS core: 30
  fixtures × {λ, de-vigged fair for 12 markets, p_blend}) and assert Python within **0.5pp** on
  probabilities and **0.02** on λ.

#### T2. Dual-key shipping (Python becomes a real second opinion)
- Replace `applyPythonBoardAgreement`'s reorder-only role with a gate behind
  `ORACLE_DUAL_KEY` (`off|shadow|on`, default `on` after T1 passes):
  - A TS row ships if Python prices the **same market** (or same view, S2) with `EV_py ≥ 0` and
    `|p_ts − p_py| ≤ 4pp`.
  - Otherwise demote to "watchlist" with reason `dual-key: python EV x% / Δp y pp`.
  - Python failure (no board) ⇒ fall back to TS-only **and** stamp the caption
    `⚠ single-engine day` (existing health monitor `pythonEngineHealth`).
- **Tests:** pure-function tests for agree / disagree / python-missing.

#### T3. Audit engine (#3) moves before render, row-level fail-closed
- Call `tools/oracle_audit/audit_run.py --board .tmp/top39_final_{date}.json` inside
  `runTop39Pipeline` **after selection and before booking**.
  - Row-level failures quarantine that row: price drift > 5pp vs catalogue, KO passed, unmapped
    market, Under leaked, duplicate fixture.
  - Infrastructure failures (script crash, timeout 120 s) are **fail-open** with a logged warning.
  - Keep the 09:45 slot as a post-hoc report only.
- `ORACLE_AUDIT` gains value `gate` (new default) alongside `off|shadow`.
- **Tests:** audit returns quarantine list ⇒ rows removed from board and slips; audit crash ⇒
  board unchanged + warning.

---

### PHASE 5 — Booking slips & Telegram delivery (~0.5 d)

#### B1. Exactly four booking codes (R2)
In `packages/runtime/src/slipPolicy.ts`:
- `BookingCodeKind = "full-board" | "goals-only" | "dc-only" | "acca-builder"`.
- **Delete** `buildShadowSlip`, `SINGLES_TYPES`, singles/builders booking in `top39Pipeline.ts:1403-1430`,
  the "policy ticket" labels, the `EP2_SLIP_*` singles constants that become unused, and their
  tests; update `docs/PIPELINE_MAP.md` and `handoff.md` P3.1 row.
- `buildBookingCodes(boardRows)` returns, in this order:
  1. **Full Board** — all bookable board rows (≤ 39), board order. Label `Full Board (N)`.
  2. **Goals Only** — rows whose bucket is `goals`. Bucket map:
     - all totals overs, team totals overs, 1H/2H overs and team overs, Asian O2/O3
     - BTTS Y/N, Both-Halves-U1.5-No, Home/Away or O2.5, 12 & O2.5
     - corners and SOT (goal-adjacent volume markets; documented decision)
  3. **DC Only** — `dc_1x`, `dc_12`, `dc_x2` (full-time). OD-2 controls `sh_dc_*` (default
     excluded). Label `DC Only (1X/12/X2)`.
  4. **ACCA Builder** — top **5** board rows by `EV_ship` desc, tie-break edge desc, with:
     each leg EV ≥ +2%, odds ≥ 1.20, ≤ 2 legs per league family, KO ≥ +60 min. Fewer than 5
     qualifying ⇒ build with what qualifies if ≥ 3, else omit (stated in caption).
     Label `ACCA Builder (5)`.
  - AH / DNB / 1X2 / 2H-DC rows ride Full Board only. Unmapped family still throws (existing
    safety), but the bucket map is now exhaustive over `MarketType` — add a compile-time
    exhaustiveness test (`satisfies Record<MarketType, Bucket>`).
- Each code carries `{kind, label, legs, combinedOdds, hitProbModel (Π p_ship), hitProbFair (Π q),
  evModel (Π p·o − 1)}`.
- **Tests (`packages/runtime/test/slipPolicy.test.ts`, rewrite):**
  - 39-row board ⇒ 4 codes, full = 39 legs.
  - 7-row board with 0 DC rows ⇒ 3 codes, and the caption states "DC Only: none today".
  - ACCA picks the 5 highest EV with tie-break; never 2 legs from the same fixture; respects league cap.
  - Golden replay: `slips.json` has `kind` set ⊆ the four kinds; ACCA hitProbModel reported.

#### B2. Book all four and persist
- Book each code via `bookAccumulator` (existing). `booking_{date}.json` schema:
  `{date, tickets:[{kind,label,code,loadUrl,totalOdds,booked,unmatched,hitProbModel,evModel,error?}], legs:[…]}`.
  Unmatched legs are listed, never padded.

#### B3. Caption carries the four codes (R3)
- Builder `formatDeliveryCaption(pipeline, booking)` in
  `packages/runtime/src/deliveryCaption.ts` (pure, tested), used by `dailyAcquisition.ts:375`.
  Template (≤ 1024 chars, Telegram's caption limit; `truncateCaption` already exists):
  ```
  ORACLE · Fri 2 Oct 2026 · 14 picks (max 39) · 9 value · 4 banker · 1 AH-pivot
  🎟 Full Board (14) — ABC123 · @38.40
  ⚽ Goals Only (6) — DEF456 · @4.10
  🛡 DC Only (3) — GHI789 · @2.05
  🎯 ACCA Builder (5) — JKL012 · @7.92 · model hit ≈ 31%
  ⭐ Best value: Eldense v Oviedo — Oviedo AH +0.5 @1.52 (EV +6.8%)
  Data: xG 172/224 · goals 151/224 · ⚠ coverage alerts: none
  Results yesterday: 8W 3L 1P · ROI +6.2%
  ```
  Missing code ⇒ `— not booked (reason)`. Multi-part HTML ⇒ codes only on part 1.
- **Tests:** snapshot test of the caption; length ≤ 1024 with 39 picks and long team names; 0-pick
  day text.

#### B4. NO-BET day
- 0 qualifying picks ⇒ render the card (slips section says "No bet today — 0 of N fixtures cleared
  the bars"; top 10 near-misses listed) and caption `ORACLE · NO BET today (0 qualified of 224) —
  near-misses inside`. This is a successful delivery (stamp `fixtureReportDelivered`).

---

### PHASE 6 — HTML report redesign (~1 d)

Renderer: `packages/runtime/scripts/render_top39_html.py` (2,495 lines). Tests:
`tools/test_render_top39_html.py`.

#### R1. Information architecture (top to bottom, one consistent order everywhere)
1. **Header bar** (sticky): date, generated time (UTC + WAT), "N picks (max 39)", value/banker/pivot
   counts, data-health chip (green/amber/red from D8), single-engine warning if T2 fell back.
2. **Booking slips** — 4 cards: code (tap-to-copy), "Open slip" link, legs, total odds, model hit
   %, fair hit %, EV; expandable leg list. Rationale: this is what the owner acts on first.
3. **Picks table** (≤ 39), columns:
   `# · KO (WAT) · Fixture/League · Market · Track (Value/Banker/Pivot) · Odds · Fair p · Model p ·
   Edge pp · EV · Margin · Evidence (e.g. "O1.5 9/9 last-10 · H2H 8/10") · Data grade · Stake`.
   - "Fair p" is the **de-vigged** probability (fixes defect 8).
   - Rank order = selection order; the same order feeds slips, highlights and caption (today there
     are four different orders: table rank, policy slot, staking order, highlights).
4. **Per-pick drill-down** (`<details>`):
   - why: 3 bullets from the corroboration sources;
   - counter-case: one sentence;
   - market λ vs data λ;
   - the top 5 alternative markets on the fixture (with EV and why not chosen);
   - pivot provenance (Under label + strength components);
   - raw last-5 boxes for both teams.
5. **Near misses / watchlist** (top 15) with the single bar each failed.
6. **Yesterday's results** — each pick W/L/P, P&L, running 30-day ROI, CLV (closing-line value)
   where captured. Accountability is the strongest trust signal for the reader.
7. **Calibration** — claimed vs realised hit-rate per family (30d, n shown, cells with n < 30 marked
   "insufficient").
8. **Data health** — D8 coverage table (today vs 7-day median), xG coverage, typed-odds coverage,
   endpoint alerts.
9. **Diagnostics** (collapsed): veto census, governance, price integrity, null map (fixed, X1).
10. **All fixtures** (collapsed, lazy): one row per fixture with status and reason; full catalogue
    **not inlined** (see R2).

#### R2. Size budget ≤ 6 MB
- Stop embedding every fixture's full catalogue twice (JSON blob + rendered text). Embed per fixture
  only: odds for the markets the engine evaluated (≈ 60 rows) + stats. Full catalogue goes to a
  sibling `oracle-fixtures-catalogue-{date}.json.gz` kept on disk (not sent).
- **Test:** golden render ≤ 6 MB; QC assertion in the renderer fails the build above 8 MB.

#### R3. Design system
- Mobile-first (Telegram opens HTML in a phone browser): 16 px side gutter, no horizontal page
  scroll (table scrolls inside its own container), tap targets ≥ 40 px.
- Colour tokens on `:root` with light/dark (existing tokens kept); tabular numerals; EV coloured by
  sign; track badges; no emoji-only meaning (text label always present).
- Rename everywhere "Top 50" / "Top-39 value picks" → **"ORACLE Daily Picks (N/39)"**; file name
  stays `oracle-top39-bets-{date}.html` (transport canon D1).

#### R4. Copy rules
- Every number on a row states what it is (no bare "Score 71"). Remove "Prob Score", "Strongly
  Rec" bar text when its basis is < 100 settled rows (show "calibrating — n = 36").

#### R5. Tests
- Renderer unit tests:
  - 4 slip cards present;
  - fair p column equals de-vigged values from the payload;
  - one ordering across the table, slips and caption;
  - NO-BET variant renders;
  - size budget.

---

### PHASE 7 — Settlement, calibration and monitoring (~1 d)

#### C1. Daily settlement
- 10:00 job `resolve yesterday` (exists) must settle **every shipped row and every slip**:
  - Result sources: next-day sidecar `recentMatchDetails`, then the gismo match result endpoint.
  - Grading: whole/half/quarter AH and Asian totals via the existing settlement module
    (`tools/oracle_audit/settlement.py`).
  - Ledger rows carry `{date, fixture, market, track, p_ship, q, odds, closing_odds, result, pnl,
    pivotedFrom, shadowUnder}`.
- **Test:** golden-day settlement from a recorded results file.

#### C2. Reliability + CLV
- `tools/reliability_curves.py` (exists) feeds the HTML calibration panel (R1-7). CLV = `odds_taken
  / closing_odds − 1` from `closingOddsSweep`; mean CLV > 0 over 100 picks is the earliest honest
  signal of edge.

#### C3. Parameter promotion rules (no hand-tuning on small samples)
- A threshold in S1 changes only when its family has n ≥ 200 settled rows and the change improves
  log-loss on a held-out 30% split. Record each change in `docs/evidence/PROMOTION_*.md` (existing
  pattern).

#### C4. Alerts
- `[pipeline][ALERT]` when:
  - realised hit-rate falls > 8pp below claimed over 50 rows in any family;
  - DC share > 50% on any board;
  - board = 39 three days running (padding smell);
  - any coverage alert from D8.

---

### PHASE 8 — Independent fix list (audit findings not already itemised)

Tagged with the phase PR they ride in.

| ID | Finding | Fix | Phase |
|---|---|---|---|
| X1 | Null Map audits the wrong object: claims recentGoals/scoringConceding/recentMatchDetails absent 206/206; sidecar has 216/203/216 of 224 | `marketsV3/nullMap.ts` must read `rawScraped`/sidecar keys (or the adapter's typed fields under their real names); test with golden ⇒ absent counts ≤ 21 | P2 |
| X2 | Data-Consumption Audit is a hand-maintained table | Instrument the adapter with a read-tracking proxy in tests; generate the consumption table from actual reads on the golden; target ≥ 90% of acquired fields consumed computationally | P2 |
| X3 | Unconsumed / under-consumed fields (see list below) | Wire each per the table in §6 | P2/P3 |
| X4 | "Model vs Market" column = raw implied | Show fair p + margin (R1) | P6 |
| X5 | "Pre-Final Validation ❌ Side picks data-backed (no single-side flood)" shipped anyway | A ❌ in pre-final validation blocks the offending rows (quarantine) instead of decorating the report | P4 (T3) |
| X6 | "Mispricing Report" labels model bias as "most exploitable" book error | Rename to "Model–market divergence"; add realised hit-rate per group once n ≥ 30; never call it exploitable without settled evidence | P6 |
| X7 | WEB-GATE: all 8 providers failed, consensus zeroed | Either fix providers via the Playwright tier (rule 6) or remove consensus from the rank key; today it silently changes ranking inputs day to day | P4 |
| X8 | Kickoff gate allowed a pick bettable for only 15 min after delivery | S5 (+60 min lead) | P3 |
| X9 | Mixed caption/report naming ("Top-50", "Top-39", "Top 50 Value Picks") | R3 rename | P6 |
| X10 | 20 MB HTML | R2 | P6 |
| X11 | Python engine edits require manifest update — easy to forget | Add a pre-commit hook check that runs `tools/oracle_engine/test_manifest.py` when that folder is staged | P4 |
| X12 | `calibFactor` multiplies stakes AND Elo weight (double use) | After E5, stakes use calibrated p only; keep the drift guard as an alarm, not a multiplier | P3 |
| X13 | `closing_odds_snapshot.py` snapshots the broken `dnb/ah/btts` typed fields | Snapshot `ahLadder` + fixed fields (D1) | P1 |
| X14 | `dnbDetector.ts`, `selectFixtures.ts:1240`, `clvLedger.ts:83-84` read broken typed DNB | Covered by D1 consumer list; add tests | P1 |
| X15 | Feed-corruption: 42 MD-TOTAL-SOFT hits only flagged | Promote `ORACLE_MD_SOFT` to exclusion for boxes > 9 total goals in senior men's leagues (keep flag-only for youth/women) | P2 |
| X16 | `entityMismatch` (reserve vs first team stats) | D9 | P1 |
| X17 | Worker test suite flaky cold (handoff F-L/NEW-1) | Not in scope to fix here; do not add new timing-sensitive tests; mark replay tests `--concurrency=1` | all |
| X18 | `Strongly Recommended` bar from 36 settled rows | Hide bar until n ≥ 100 (R4) | P6 |
| X19 | Highlights #1 had EV +0.2% | Highlights = top 5 of the single ordering (R1) | P6 |
| X20 | Audit/handoff docs claim "39 max / ceiling 50" | Update `docs/PIPELINE_MAP.md`, `handoff.md`, `docs/ENGINE_ROLES.md`, `.claude/skills/oracle-bet-candidates/SKILL.md`, `.claude/skills/oracle-engine/SKILL.md` (module index + changelog row per git-workflow rule 4) | each PR |

---

## 6. Unconsumed / under-consumed data → where it goes (X3)

| Field (sidecar) | Coverage today | Consumed today | New use |
|---|---|---|---|
| `standings.gf/ga/w/d/l/pos` | 126 | only `played`, `points` mapped (`oracleBetMarketSlate.ts:354-361`) | season λ fallback (D2/E3), team draw propensity `d/played` → draw sanity (E4), strength comp. 3/6 (S3), corroboration for DC/DNB (E6) |
| `possessionValue.shots_off/blocked/corners_avg/possession_pct` | 177 | only SOT | xG proxy (D5), corners data mean (E7), dominance in S3 |
| `scoringConceding` (btts_rate, FTS, 1H scoring, clean sheets) | 203 | partial (BTTS flags) | BTTS, team totals, 1H totals corroboration (E6); S3 comp. 7 |
| `recentMatchDetails` HT/FT | 216 | λ recency + MD screen | half-share per team, 2H draw rate, "win either half" corroboration (E6) |
| `h2h.matches` (dates) | 180 | counts | recency-weighted (age > 6 y ignored) H2H in E6/S3 |
| `congestion.next_days` | 185 | rest only | rotation-risk flag (big match in ≤ 3 days) ⇒ ×0.5 data weight for that side |
| `topGoals/topAssists` | 16/11 (→ D6) | goals-support flag | key-player concentration (share of team goals) × availability ⇒ λ adjustment; top-assist shadow pricing (E7) |
| `squadAverages` | 208 | height nudge (corners) | keep; age only as report context |
| `disciplinary` | 200 | card factor (buggy) | cards markets shadow + variance damping (E1, fixed) |
| `commentary` facts | 70 | flags | numeric streak parser ("haven't won in 17") ⇒ corroboration source, capped weight |
| `teamProfiles.manager` + `positionHistory` | 216 / report-only | context | manager change in last 30 days flag (new-manager effect) — report + small data-weight reduction |
| `venue.capacity` | 132 | report only | HFA scaling tier (≤ 5k: ×1.06, 5–20k: ×1.10, > 20k: ×1.12) when no venue split |
| full catalogue ladders (O/U 0.5–5.5, team totals, corners, SOT) | 224 | partial | market λ fit uses the **whole** ladder (E3), corners/SOT market means (E7) |
| `statscoverage` flags | 224 | DQS breadth | denominators for D8 coverage (eligible vs present) |
| `odds.combo`, half markets | 224 | partial | book-internal consistency checks (gate 5) |
| `lineup` | 21 | confidence context | when confirmed XI present and ≥ 2 regular starters absent (vs last-5 XI), data weight ×0.7 for that side |

---

## 7. Final acceptance checklist (the PR train is done when all are true)

1. `pnpm replay:golden` + `python -m pytest tools/test_golden_acceptance.py` green:
   - 0 rows with p lifted above the blend
   - 0 reference-"Avoid" rows
   - ≥ 3 of the 6 reference picks recovered
   - board 5–30
   - DC share ≤ 35%
   - 4 slip kinds only
   - caption ≤ 1024 chars with the codes
   - HTML ≤ 6 MB
2. Scraper re-parse of golden: DNB 224/224 where listed, AH ladder ≥ 219, BTTS ≥ 185, season goals
   ≥ 144, xG (real/proxy) ≥ 170.
3. `pnpm turbo run typecheck test build --concurrency=1`, `python -m pytest tools/ -q`,
   `pnpm biome ci .` all green; `/gstack-review` on each PR > 50 lines.
4. Live day 1 after merge + worker rebuild/restart (`pnpm --filter @oracle/worker build`, restart
   the `OracleWorker` Servy service from an elevated shell):
   - Telegram receives one HTML + a caption with 4 codes (or the stated reasons).
   - The worker log shows `[coverage]` with no alerts, and `[pipeline]` with dual-key and audit-gate
     counts.
5. Day 7: calibration panel populated; per-family claimed-vs-realised gap reported (no target can be
   claimed before n ≥ 50 per family — state it).

---

## 8. Effort & sequencing summary

| Phase | Scope | Est. agent time | Risk |
|---|---|---|---|
| P0 | golden harness, baseline, acceptance oracle | 3 h | low |
| P1 | scraper D1–D9 | 1.5 d | medium (live endpoint shapes — probe first) |
| P2 | probability core E1–E8 | 2 d | high (core maths; parity matters) |
| P3 | selection v3 S1–S6 | 1.5 d | medium |
| P4 | three-engine orchestration T1–T3 | 1.5 d | medium |
| P5 | slips + caption B1–B4 | 0.5 d | low |
| P6 | HTML R1–R5 | 1 d | low |
| P7 | settlement/calibration C1–C4 | 1 d | low |
| **Total** | | **≈ 9–10 agent-days** | |

Fastest path to a better board tomorrow: **D1 + E1 + E8 + S4 + B1 + B3** (≈ 1 day). These remove
the inflation bug, fix DNB/AH/BTTS prices, stop padding, and deliver the 4 slips with the caption.
Everything else compounds on top.

---

## 9. Research sources (consulted 2026-10-02; cross-check before changing a parameter)

- De-vig methods: [Clarke, Kovalchik & Ingram 2017 — Adjusting bookmaker's odds to allow for overround](https://outlier.bet/wp-content/uploads/2023/08/2017-clarke-adjusting_bookmakers_odds.pdf) · [pena.lt (2025) — From biased odds to fair probabilities](https://pena.lt/y/2025/09/14/from-biased-odds-to-fair-probabilities/) · [Favourite–longshot bias](https://en.wikipedia.org/wiki/Favourite-longshot_bias)
- Draw modelling: [Karlis & Ntzoufras 2003 — bivariate Poisson / diagonal inflation](http://www2.stat-athens.aueb.gr/~jbn/papers2/08_Karlis_Ntzoufras_2003_RSSD.pdf) · [arXiv 2103.07272 — dependence in football outcomes](https://arxiv.org/pdf/2103.07272) · [arXiv 2307.02139 — extending Dixon-Coles](https://arxiv.org/pdf/2307.02139)
- Corners: [arXiv 2112.13001 — over-dispersed corner counts (NB / geometric-Poisson)](https://arxiv.org/pdf/2112.13001) · [Lund thesis — forecasting corner odds](https://lup.lub.lu.se/student-papers/record/9127007/file/9127013.pdf)
- Calibration: [Walsh & Joshi 2024 — accuracy vs calibration for betting](https://arxiv.org/pdf/2303.06021) · [ML in sports betting systematic review](https://arxiv.org/html/2410.21484v1)
- Totals bias: [Wheatcroft — profitable O/U model using shots & corners (LSE)](https://eprints.lse.ac.uk/103712/1/Predict_total_goals_LSE.pdf) · [Bettor preferences in totals markets](https://link.springer.com/article/10.1007/BF02761585)
- Shots-based forecasting / xG proxy: [Wheatcroft 2020 — forecasting by predicting match statistics (arXiv 2001.09097)](https://arxiv.org/pdf/2001.09097)
- Accumulator margin compounding: [Whelan — Why bookmakers love multi-leg bets](https://finemarginskarlwhelan.substack.com/p/why-bookmakers-love-multi-leg-bets) · [football-bet-prediction — multibet maths](https://football-bet-prediction.com/articles/football-accumulator-betting-strategy-math/)
