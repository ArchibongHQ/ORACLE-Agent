---
name: oracle-bet-candidates
description: Generate and deliver ORACLE's daily Top-39 value-picks report — the consensus ranking (bookmaker de-vigged prior + green flags + positive EV) that powers the HTML report's Top-39 table and the Telegram caption summary. Use for the one-command daily bet-candidate run, or to understand/verify the candidate-ranking math.
triggers: /oracle-bet-candidates
---

# ORACLE Bet-Candidate Consensus Ranking

**Goal**: produce the daily ranked list of value picks (the "Top 39") and deliver
it via the existing report pipeline. The ranking synthesizes three independent
signals into one consensus score, so a reader can pick candidates directly from
the report without re-deriving the math.

## One-command daily run

The bet-candidate report is generated and delivered as part of the existing
daily fixture report — no separate command is needed. It runs automatically at
09:30 WAT via `apps/worker/src/dailyAcquisition.ts`'s `sendDailyFixtureReport()`.

To generate the report files manually for a date:

```bash
# From repo root (PowerShell)
cd packages/runtime; npx tsx -e "import { generateAndWriteFixtureWorkbook } from './src/index.js'; generateAndWriteFixtureWorkbook('2026-08-03', '.tmp/reports').then(r => console.log(r ? 'OK ' + r.fixtureCount + ' fixtures' : 'no fixtures'))"
```

The HTML report (`oracle-fixtures-markets-{date}.html`) contains the **Top 39
Value Picks** table at the top. The Telegram caption (sent by the worker) appends
a one-line summary like `Top 39 value picks: 3× Goal Machine, 2× Heavy Superior,
1× BTTS Banker`.

## The ranking math

`packages/runtime/src/betCandidates.ts` — `rankBetCandidates(events, gfMap, panelMap)`:

1. **Bookmaker prior (de-vigged)**: for each fixture, the 1X2 odds are
   de-vigged (`devig3` — proportional margin removal) to get fair market
   probabilities. BTTS and Over 2.5 use the 2-way de-vig (`devig2`).
2. **Model probability**: from the engine's `FixtureAnalysisPanel`
   (`result1x2`, `btts`, `goalsOU`), which is the market-blended model
   probability (see `fixtureAnalysisPanel.ts`'s `blendModelToMarket`).
3. **Green flags**: the pattern detector's corroborating signals
   (`summarizeGreenFlags` in `reportPatterns.ts`). A candidate needs ≥2 flags
   (or ≥1 side-specific flag) to qualify.
4. **EV filter**: `modelProb × odds − 1 > 0` (1X2) or `> 0.02` (BTTS/O2.5),
   with odds in `[1.3, 6.0]`.
5. **DQS (data quality score)**: `computeDqs` — a 0–100 completeness score
   from field presence (odds, form, O/U, H2H, congestion, discipline, squad,
   market depth).
6. **Consensus score**: `flagCount + (dqs/100)×3 + min(1, ev×3)` — ranks
   best-to-worst. Higher flags, fuller data, and larger EV all raise a pick.

## Key files

| File | Role |
|---|---|
| `packages/runtime/src/betCandidates.ts` | `rankBetCandidates`, `summarizeTopPicks`, `BetCandidate` type, de-vig + DQS + consensus math |
| `packages/runtime/src/fixtureWorkbook.ts` | `renderTopPicksSection` (the HTML Top-39 table) + `renderFixturesMarketsPage` (wires it in) |
| `packages/runtime/src/reportPatterns.ts` | `summarizeGreenFlags`, `buildFixtureDataAnalysis`, `KIND_MEANING`/`TRAP_MEANING` (ASD-STE100) |
| `packages/engine/src/marketsV3/fixtureAnalysisPanel.ts` | `blendModelToMarket` — the market-blended model probability |
| `packages/engine/src/marketsV3/patterns.ts` | `detectPatterns` — the green-flag detector + `sampleShrink` (sqrt curve) |
| `apps/worker/src/dailyAcquisition.ts` | `sendDailyFixtureReport` — computes the caption summary + delivers via Telegram |

## Verification

- **Typecheck**: `cd packages/runtime; npx tsc -p tsconfig.json --noEmit`
- **Tests**: `cd packages/runtime; npx vitest run test/dailyFixtureReport.test.ts test/reportPatterns.test.ts`
- **Engine tests** (probability model + patterns): `cd packages/engine; npx vitest run test/fixtureAnalysisPanel.test.ts test/patterns.test.ts`

## Reusable reproduction prompt (copy-paste to another agent)

The text below is the full prompt that reproduces the Top-39 report (including
the Top-5 highlights and their selection rationale). It assumes the sidecar
(`.tmp/fixtures/sportybet_today.json`) has been scraped and the runtime
`rankBetCandidates` + `renderTopPicksSection` functions exist. Give it to any
agent with repo access to replicate the task.

````text
Produce ORACLE's daily Top-39 value-picks report using the "Script Build spec"
consensus methodology. Do NOT fabricate any data — where a metric is not
verifiable from the available sources, do not use it.

1. Read the SportyBet sidecar `.tmp/fixtures/sportybet_today.json` and extract
   every yet-to-kick-off fixture (home, away, league, kickoff, odds, and the
   stats block: form, scoring/conceding, over/under, H2H, congestion,
   disciplinary, squad averages).

2. For each fixture's markets (1x2, BTTS, O/U, team totals, HT markets, DNB),
   build a consensus-based analysis:
   - Bookmaker implied probability is the PRIMARY estimate (market-calibrated,
     most reliable). De-vig the 1X2 odds (proportional margin removal) to get
     fair market probabilities.
   - Sidecar stats are used as CORROBORATION only (green flags that support a
     market), never to override the bookmaker.
   - Flag a candidate only when ≥2 corroborating signals align with the
     bookmaker's lean.
   - Rank by a consensus score = (number of corroborating flags) + (DQS/100 × 3)
     + min(1, EV × 3), where DQS is a 0–100 data-quality completeness score
     (odds, form, O/U, H2H, congestion, discipline, squad, market depth) and
     EV = modelProb × odds − 1.

3. Gap-fill: check the available online tools — `fetch_weather.py`'s forecast
   endpoint (`.tmp/weather/`) and `team_xg_table.json` (`.tmp/xg/`). If today's
   fixtures are predominantly lower-tier leagues these tools don't cover, note
   that coverage explicitly (e.g. "0/39 candidates had weather/xG coverage")
   and rely on the sidecar's own rich stats (form, scoring, over/under, H2H,
   congestion) instead.

4. Select the top 39 candidates that have strong data support: all DQS ≥ 60,
   all with ≥3 corroborating flags, all with positive EV. Sort best-to-worst by
   consensus score.

5. Render a styled dashboard to `.tmp/reports/oracle-top39-bets-{date}.html`
   listing all 39 candidates, each showing: fixture, market, odds, model vs
   bookmaker probability, EV, edge, DQS, and the corroborating green flags.

6. Write a summary that includes:
   - How many fixtures were analysed and what data was extracted.
   - The consensus methodology (bookmaker primary + stats corroboration + ≥2
     flags + consensus score).
   - Any data-coverage gap (weather/xG) and how you handled it.
   - The Top 5 highlights, each with the value that earned it a top slot:
     (a) a high EV and (b) a high flag count (≥5) and (c) a high DQS (≥95).
     Format each as: "Team A vs Team B — Market @ odds (EV +X.X%, N flags, DQS N)".
   - A clear caveat: this is a data-driven screening tool, not a guarantee.
     Odds move in real time — verify current prices before acting.
````

## Changelog

- **2026-08-04** — added the reusable reproduction prompt (including Top-5
  selection rationale) to the skill.
- **2026-08-03** — skill created. Documents the Phase B/C/D/F work: probability
  model blending (`blendModelToMarket`), strength-crush fix (`sampleShrink`
  sqrt), Top-39 ranked section, and the Telegram caption summary.