---
name: oracle-bet-candidates
description: Generate and deliver ORACLE's daily Top-39 value-picks report — the consensus ranking (bookmaker de-vigged prior + green flags + positive EV) that powers the HTML report's Top-39 table and the Telegram caption summary. Use for the one-command daily bet-candidate run, or to understand/verify the candidate-ranking math. Includes the post-mortem v2 gates (2026-08-07, 46-bet review: 31W/15L/2V, 67.4% win rate) that veto known losing patterns.
triggers: /oracle-bet-candidates
---

# ORACLE Bet-Candidate Consensus Ranking

**Goal**: produce the daily ranked list of value picks (the "Top 39") and deliver
it via the existing report pipeline. The ranking synthesizes three independent
signals into one consensus score, so a reader can pick candidates directly from
the report without re-deriving the math.

## One-command daily run (reusable scripts)

The bet-candidate report is generated and delivered as part of the existing
daily fixture report — no separate command is needed. It runs automatically at
09:30 WAT via `apps/worker/src/dailyAcquisition.ts`'s `sendDailyFixtureReport()`.

To generate the report files manually for a date (PowerShell, from repo root):

```bash
# 1. Run the consensus runner (reads .tmp/fixtures/sportybet_today.json,
#    optional .tmp/top39_targets.json for preselected fixtures, runs the REAL
#    engine pipeline + post-mortem gates, writes .tmp/top39_final_{date}.json)
cd packages/runtime; node scripts/top39_runner.mjs 2026-08-07

# 2. Render the styled HTML dashboard
cd ../..; python packages/runtime/scripts/render_top39_html.py 2026-08-07
```

The HTML report (`oracle-top39-bets-{date}.html`) contains the **Top 39 Value
Picks** table. The Telegram caption (sent by the worker) appends a one-line
summary like `Top 39 value picks: 3× Goal Machine, 2× Heavy Superior, 1× BTTS
Banker`.

### Reusable scripts

| Script | Role |
|---|---|
| `packages/runtime/scripts/top39_runner.mjs` | Date-parameterized consensus runner. Loads sidecar + optional targets, runs `buildFixtureDataAnalysis` / `summarizeGreenFlags` / `rankBetCandidates` / `computeDqs`, applies the post-mortem gates (G1–G7), tiered-selects exactly 39, writes `.tmp/top39_final_{date}.json`. |
| `packages/runtime/scripts/render_top39_html.py` | Renders the styled dashboard from the runner's JSON to `.tmp/reports/oracle-top39-bets-{date}.html`. |
| `.tmp/top39_targets.json` | Optional preselected (fixture, market) list: `[["Home","Away","Market Label","kind",{"line":2.5}], ...]`. Kinds: `ou`, `ah`, `dc`, `dnb`, `weh`, `combo_away_or_over`, `combo_home_or_over`, `goal_bounds`, `bh_under15_no`, `h2_dc`. |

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

## Post-mortem gates (v2, 2026-08-07) — veto known losing patterns

A 46-bet review (31W / 15L / 2V, 67.4% win rate) identified 8 losses with
reproducible causes. The runner now applies these gates **before** a candidate
can be selected. Each gate is a hard veto (the candidate is excluded from the
tiered selection) and is surfaced in the report as a red gate-note.

| Gate | Rule | Post-mortem cause |
|---|---|---|
| **G1** | Model-market divergence `\|model − market\| ≤ 15pp` | Riga FC Over 2 lost 1-0 on a 22pp divergence (model 95.7% vs market 73.5%) — a model-error signal. |
| **G2** | 1X2 picks require model > 50% | Hapoel Tel Aviv Home Win lost 0-2 at model 47.2% — a near coin-flip. |
| **G3** | BTTS Yes vetoed when "Heavy Superior" flag fires | EIF Akademi BTTS Yes lost 3-0 — a blowout contradicts BTTS. |
| **G4** | BTTS No vetoed when model Over 2.5 > 45% | Mikkelin BTTS No lost 2-2 — goals contradicted the low-scoring lean. |
| **G5** | DC 12 vetoed when draw probability > 30% | Molodechno DC 12 lost 2-2 — DC 12 loses exactly on a draw. |
| **G6** | Away Win at odds > 2.5 requires model > 40% | EC Vitoria Away Win lost 1-1 — draw risk on a long away price. |
| **G7** | Cross-market consistency: when a strong 1X2 lean exists, prefer it over Over 2.5 on the same fixture | Alianza Over 2.5 lost 1-0 while its Home Win won — the favorite won 1-0. |

**Green-flag independent verification (mandatory step):** after the runner
computes green flags, independently re-verify each flag against the raw sidecar
stats before trusting it. Specifically:
- **Heavy Superior** must be backed by a large form/points gap AND a strong
  venue-split scoring rate — if it fires on a thin sample, treat it as a
  *blowout risk* (vetoes BTTS Yes, G3) rather than a value signal.
- **Goal Machine / BTTS Banker** must be backed by both teams' Over 2.5 rates
  and scoring-conceding rates — if the model's own Over 2.5 is < 45%, the flag
  is suspect (vetoes BTTS No, G4).
- **Hidden Value** must be backed by a positive model-vs-market edge — if the
  model and market agree within 5pp, the "value" is illusory (G1).
- **Fast/Slow Starter** must be backed by the 1H goals rate — if the fixture's
  own 1H scoring is average, the flag is noise.
- **Trap warnings** (T1–T5) always veto the candidate regardless of flags.

If a flag fails independent verification, drop it from the flag count and
re-run the consensus score. This prevents a single spurious flag from
inflating a pick's rank.

## Tiered selection (to reach exactly 39)

The runner fills to exactly 39 candidates using sequential tiers, preferring
the strongest available support:

| Tier | Criteria | Notes |
|---|---|---|
| A (task-strict) | DQS ≥ 75, ≥3 flags, EV > 0 | The ideal pick. |
| B (skill fallback) | DQS ≥ 60, ≥2 flags, EV > 0 | Acceptable when the slate is thin. |
| C (relaxed) | ≥1 flag, EV > 0 | Only if needed to fill. |
| D (positive EV) | EV > 0 | Bookmaker-aligned, no corroboration. |
| E (near-fair fill) | EV > −5% | Bookmaker-aligned, no independent edge — listed for completeness, NOT as value. |

Each row in the report shows its tier badge. Tier E rows are explicitly
labelled "no independent edge" in the caveat.

## Key files

| File | Role |
|---|---|
| `packages/runtime/src/betCandidates.ts` | `rankBetCandidates`, `summarizeTopPicks`, `BetCandidate` type, de-vig + DQS + consensus math |
| `packages/runtime/src/fixtureWorkbook.ts` | `renderTopPicksSection` (the HTML Top-39 table) + `renderFixturesMarketsPage` (wires it in) |
| `packages/runtime/src/reportPatterns.ts` | `summarizeGreenFlags`, `buildFixtureDataAnalysis`, `KIND_MEANING`/`TRAP_MEANING` |
| `packages/engine/src/marketsV3/fixtureAnalysisPanel.ts` | `blendModelToMarket` — the market-blended model probability |
| `packages/engine/src/marketsV3/patterns.ts` | `detectPatterns` — the green-flag detector + `sampleShrink` (sqrt curve) |
| `apps/worker/src/dailyAcquisition.ts` | `sendDailyFixtureReport` — computes the caption summary + delivers via Telegram |
| `packages/runtime/scripts/top39_runner.mjs` | Reusable daily consensus runner (post-mortem gates + tiered selection) |
| `packages/runtime/scripts/render_top39_html.py` | Reusable HTML dashboard renderer |

## Verification

- **Typecheck**: `cd packages/runtime; npx tsc -p tsconfig.json --noEmit`
- **Tests**: `cd packages/runtime; npx vitest run test/dailyFixtureReport.test.ts test/reportPatterns.test.ts`
- **Engine tests** (probability model + patterns): `cd packages/engine; npx vitest run test/fixtureAnalysisPanel.test.ts test/patterns.test.ts`
- **Runner smoke test**: `cd packages/runtime; node scripts/top39_runner.mjs 2026-08-07` then `python ../scripts/render_top39_html.py 2026-08-07` — confirm 39 rows and no gate-note on the top 5.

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

3. Apply the post-mortem gates (v2, 2026-08-07) — veto any candidate that
   trips one:
   - G1: model-market divergence |model − market| > 15pp (model error signal)
   - G2: 1X2 pick with model ≤ 50% (near coin-flip)
   - G3: BTTS Yes when "Heavy Superior" flag fires (blowout risk)
   - G4: BTTS No when model Over 2.5 > 45% (goals contradict)
   - G5: DC 12 when draw probability > 30% (DC 12 loses on a draw)
   - G6: Away Win at odds > 2.5 with model ≤ 40% (draw risk)
   - G7: prefer a strong 1X2 lean over Over 2.5 on the same fixture

4. Independently verify every green flag against the raw sidecar stats and data acquired from the stats gaps-fill before
   trusting it (Heavy Superior = blowout risk, Goal Machine/BTTS Banker needs
   both teams' Over 2.5, Hidden Value needs a real model-vs-market edge,
   Fast/Slow Starter needs a 1H goals rate). Drop any flag that fails
   verification and re-run the consensus score.

5. Gap-fill: check the available online tools — `fetch_weather.py`'s forecast
   endpoint (`.tmp/weather/`) and `team_xg_table.json` (`.tmp/xg/`). If today's
   fixtures are predominantly lower-tier leagues these tools don't cover, note
   that coverage explicitly (e.g. "0/39 candidates had weather/xG coverage")
   and rely on the sidecar's own rich stats (form, scoring, over/under, H2H,
   congestion) instead.

6. Select the top 39 candidates that have strong data support: all DQS ≥ 60,
   all with ≥3 corroborating flags, all with positive EV. Sort best-to-worst by
   consensus score. Use the tiered selection (A strict → E near-fair fill) to
   reach exactly 39, labelling each row's tier.

7. Render a styled dashboard to `.tmp/reports/oracle-top39-bets-{date}.html`
   listing all 39 candidates, each showing: fixture, market, odds, model vs
   bookmaker probability, EV, edge, DQS, the corroborating green flags, and any
   gate-note.

8. Write a summary that includes:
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

## Post-mortem record (2026-08-07)

**46-bet review** (across two sheets): 31 won ✅, 15 lost ❌, 2 voided 🔄 —
**67.4% net win rate**.

**What worked (won):**
- Strong favorites on Home Win (Toolon Taisto 3-1, Stjarnan 2-0, Alianza 1-0)
- Clear away favorites on Away Win (B36 2-1, Estudiantes 2-0, Minsk 2 1-0)
- Over 1.5 on high-scoring fixtures (Bnei Yehuda 2-0, Hapoel Kfar Saba 5-1)
- BTTS Yes on balanced fixtures (Pakhtakor 2-1)
- Away +1.0 AH on away-favoured (Beitar/Austria 2-1)
- Away-or-Over 2.5 combos (Debreceni 3-0, Hradec 1-0)
- Goal Bounds 3-5+ (KR 3-1), 2nd Half DC (Valur), Home +1.0 (Mali 1-1)

**What failed (lost) and the fix:**
- EIF BTTS Yes (3-0): Heavy Superior flag contradicted BTTS → **G3**
- Alianza Over 2.5 (1-0): favorite won 1-0, Home Win was the better pick → **G7**
- EC Vitoria Away Win (1-1): draw risk on long away price → **G6**
- Molodechno DC 12 (2-2): DC 12 loses on a draw → **G5**
- Mikkelin BTTS No (2-2): goals contradicted the low-scoring lean → **G4**
- Hapoel Tel Aviv Home Win (0-2): near coin-flip model → **G2**
- Riga FC Over 2 (1-0): 22pp model-market divergence → **G1**

## Changelog

- **2026-08-07** — v2: added post-mortem gates (G1–G7) from the 46-bet review
  (31W/15L/2V, 67.4%), the mandatory green-flag independent-verification step,
  the tiered selection (A–E) to reach exactly 39, and the reusable runner +
  renderer scripts (`top39_runner.mjs`, `render_top39_html.py`).
- **2026-08-04** — added the reusable reproduction prompt (including Top-5
  selection rationale) to the skill.
- **2026-08-03** — skill created. Documents the Phase B/C/D/F work: probability
  model blending (`blendModelToMarket`), strength-crush fix (`sampleShrink`
  sqrt), Top-39 ranked section, and the Telegram caption summary.