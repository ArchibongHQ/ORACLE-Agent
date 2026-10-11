# ORACLE Directive Alignment — Pattern-First, Value-Filtered Engine + Report + Tally Overhaul

> Written for a coding LLM **without internet access**. Every parameter, file, and rule needed is
> stated here. Do not invent thresholds; do not "improve" rules beyond what is written. Where this
> plan says *verify*, read the named file first and adapt only the mechanics, never the rule.
> Repo root: `C:\Users\HP PC\Documents\ORACLE\ORACLE Agent` (Windows 11, PowerShell primary, Bash also available).

---

## 0. Context — why this change

The owner's directive ("Oracle modifications.txt", summarised in §2 below) says ORACLE's job is:

> **Pattern first, value-filtered.** For each fixture find the ONE market whose outcome is most
> strongly and repeatedly supported by ≥3 *independent* statistical signal families, then ship it
> only if it also passes value gates (odds > 1.19, edge ≥ 3pp, EV > 2%). Otherwise NO BET.

The audit (2026-10-07, read-only) found the live Python engine does the opposite — it is EV-first
and structurally blind to most patterns:

| # | Defect (plain English) | Where | Effect |
|---|---|---|---|
| A1 | **Market-anchor crush.** Model probability is diluted to 9–15% before edge is measured: `p_blend = q_fair + w·(p_model − q_fair)`, `w = min(cap, 0.15+0.15·DQS/100+0.10·realXg) × sample_damp`, cap 0.15 on `stats` base. A real 10pp pattern shows as ~1pp edge. | `tools/oracle_engine/anchor.py:13-31,121-142`, used at `candidates.py:611-612` | On current HEAD the golden 10-02 replay ships **0 rows** (6,837 candidates). |
| A2 | **G1 divergence veto** rejects any leg where raw model vs market ≥ 15pp — exactly the strong-pattern legs. | `gates_policy.py:27-28,137` | 1,207 legs vetoed on 10-06. |
| A3 | **EV-first ranking.** `rank_key = EV × (1 + 0.05·C' − 0.05·X')`; one-pick-per-fixture and expression substitution both sort by it. | `selection.py:271,337-366,408-417` | Highest-EV leg wins, not best-supported pattern. |
| A4 | **Tally only covers result / FT goals / BTTS.** `claim_for` returns `None` for team totals, half totals, corners, cards, either-half, HT/FT, `dc_12`, union "X or Over 2.5" → C'=0 → can never pass C'≥2. | `candidates.py:129-155` | Corners / half / team-total patterns never ship. |
| A5 | **Goals votes need total ≥ league mean (~2.9)** and the O/U block votes on deviation from base, not absolute hit-rate. | `evidence.py:198-260` | Over 1.5 patterns muted in average fixtures. |
| A6 | **1X2 home/away never mapped** (`match_result_is_favourite_leg`). | `market_map.py:258-264` | Team-win patterns cannot ship. |
| A7 | **Correlated blocks counted twice** (`venue` ⊂ `recent`; `standings`/`form`/`ou` overlap). | `evidence.py:390-415` | Violates directive P2. |
| A8 | **Banker track accepts EV −0.5%.** | `selection.py:78,216` | 3 negative-EV picks shipped with stake on 10-06. |
| A9 | **Small-sample rates used raw** (e.g. `scoringConceding.matches = 1` → 100% BTTS). | sidecar → `evidence.py` | Fake patterns. |
| A10 | **Card markets priced but not in contract**; no card results in settlement. | `oracle_indep_markets.py:612`, `contract/market_types.json` | Cards can never ship / settle. |

Report (10-06 HTML, `packages/runtime/scripts/render_top39_html.py`, 5,904 lines):
reasoning placeholder on 11/11 picks; renderer reads wrong field names (`marketMargin` vs `margin`,
`flagCount`, `corroborationTotal`); "Gate pass" always true; picks repeated ~7×; 97% of 4.9 MB is a
doubled fixture dump; 14-column table unreadable on phone; caption built after HTML from stale slip
data; `TNone`, unrounded odds, wrong "39-leg" label; ~2,640 candidate drops unexplained; no per-fixture NO BET reason.

Results tally: settles the 09:35 **TS display slate**, not the delivered Python board; corners/half
markets skipped; `half-win` counted as full loss; slips never settled; no per-signal attribution.

**Intended outcome:** one directive-compliant engine path (Python, the live engine), a report that
shows the pattern + value evidence for every pick and a reason for every NO BET, and a results tally
that settles exactly what was delivered and measures whether the directive's edges are real.

---

## 1. Owner decisions (binding — asked and answered 2026-10-07)

| ID | Decision |
|---|---|
| D1 Shrinkage | Directive §4.7 decides the shipped probability **plus an agreement check**: if the empirical repeated rate and the model probability differ by > 15pp the leg is rejected (`PATTERN_DISAGREEMENT`). Old G1 divergence veto deleted. Old market-anchored blend kept only as diagnostic `p_anchor`. |
| D2 Unders | **Unders never ship (R4 stays).** When a fixture's crowned pattern is an Under-goals leg, the shipped pick is an **Asian Handicap on the strongest / data-supported side, restricted to lines −1.0, −0.5, +0.5, +1.0** (−: side to win; +: side to win or draw). If no rung passes the gates, fall through to the fixture's next-ranked non-Under candidate. |
| D3 Gates | **One gate set G1–G7** for every money pick. Value/Banker tracks retired as *gates*; "Banker" survives only as a display label (odds ≤ 1.45 and p ≥ 0.78). Supported tier remains a 0%-stake watchlist. |
| D4 Ranking | **Pattern-first**: signal families ↓, model probability ↓, edge ↓, odds ↓, data quality ↓; still tied → NO BET for that fixture. The union market competes on the same key. |
| D5 Data score | Directive deductions **adapted to Oracle's sources**: single-bookmaker −0.10 only when no second price exists; proxy xG = half-missing (−0.075); baseline needs ≥ 10 matches/team (not 20); line shopping shown as "SportyBet only (bookable)". |

| D6 No pre-filtering | **Remove all legacy gating** (owner, 2026-10-07): every fixture is analysed and every priceable market is scored. SUSPENDED notes, tail-without-real-xG block, half-DC/DNB note, news-conflict veto, old policy G1–G7, VL-1/VL-7 protocol bans, O1–O3 overrides, skew-tighten, league-family cap, S5 60-min lead and the fixture pre-gates `NO_GRANULAR` / thin data are **no longer vetoes** — each becomes a visible `risks` line (and, where it is a data gap, a DQ deduction). The ONLY things that stop a pick: directive G1–G7, Under-never-ships (→ AH pivot), betting closed (kickoff ≤ 10 min away or started — physically unbookable), and markets the engine cannot compute or settle (`UNCOMPUTABLE_SIGNALS`, `UNSETTLEABLE_MARKET`). |
| D7 Senior priority (asked 2026-10-07, weighted) | **All fixtures are still analysed** (D6 unchanged); this is selection only. The pattern-first key becomes `(−(c + boost), −p_ship, −edge, −odds, −dq)` with `boost = SENIOR_PRIORITY_BOOST = 2` for **senior men's** fixtures and 0 for women's / youth / junior / reserve (markers: `_WOMEN_YOUTH` **plus `U18`–`U23` / `Under NN`** — the current regex misses age-band sides). Only an overwhelming high-variance pattern (e.g. 8 families vs 3) outranks a senior fixture. The boost NEVER touches gates: G5 always counts real corroborating families. |
| D8 Claims lift (owner Q6) | `sh_dc_*`, team `gb_*` and `bh_under15_*` are **no longer refused a claim**; §3b's refusal row keeps only `shots_*`, `*_to_qualify` and `*_and_over25`. `bh_*` additionally needs a grading rule (`FH < 1.5 AND SH < 1.5`) in `tools/settlement/grading.py` plus F9 family inputs. Until WS4 lands, the interlock stands: neutral tally, `UNCOMPUTABLE_SIGNALS` visible in the census — never silent. The census buckets stay in `CENSUS_REASONS` (zero rows are the point). **Implementation note (2026-10-07):** today these types never *reach* the claim table — `oracle_indep_markets.SUPPORTED_IDS` excludes the `gb`/`bh`/`shots`/`to_qualify` ids, and half-DC books `63`/`85` are dropped at the Shin de-vig (`DevigInputError`, their three outcomes overlap so implieds sum ≈ 2.1) — so `census.uncomputable` reads zero on the golden capture. Part of D8 is opening enumeration, which forces its own decision: an overlapping-book de-vig rule (base-2 proportional normalisation is the candidate) must be parity-verified before it changes the shared analysis path. |
| D9 Contract gaps (owner Q6) | Add contract types + mapping + claims + grading for **match-level Goal Bounds** (feed labels "Goal Bounds 3-5+" / "2-5+"; band set verified against the capture at implementation time — only `gb_home/away_*` exist today) and **SH - Draw** (the Draw outcome of SportyBet's `2nd Half - 1X2`; e.g. `sh_draw` — grading already works via the `sh_` half-strip). Regenerate `contract/market_types.json` + the TS mirror via the `marketTypesContract.test.ts` generator. "FT Markets" is a section header, not a market — no-op. |
| D10 Interactive report (owner Q4) | WS7 gains a zero-dependency vanilla-JS layer (works from `file://`, no build step): click-to-sort columns, filter chips (league · market · track · NO BET reason), text search, expand/collapse-all pick cards, live KPI counters — layered on the §7b mobile-first layout. |

Standing owner rules that remain: 39 is a **maximum** (never padded, 0 allowed); one pick per
fixture; booking slips (6 codes, `slipPolicy.ts`) unchanged in count; Opus analyst stays veto-only.

---

## 2. The directive, as implementable constants

Create **`tools/oracle_engine/directive.py`** — the single source of truth. No other file may
hard-code these numbers; import them.

```python
# --- G-gates (directive §7) ---
ODDS_MIN_EXCLUSIVE   = 1.19   # G2: odds  > 1.19
EDGE_MIN             = 0.03   # G3: p_ship - 1/odds >= 0.03   (implied = 1/odds, vig INCLUDED)
EV_MIN_EXCLUSIVE     = 0.02   # G4: EV > 0.02  (push-aware: (1-p_push)*(p_win_cond*odds-1))
MIN_FAMILIES         = 3      # G5: >= 3 independent families vote +1
DQ_MIN               = 0.70   # G6
MIN_FAMILY_MARGIN    = 2      # G7 + §8: c - x >= 2  AND  x < c
# --- §4.7 calibration + D1 agreement check ---
SHRINK_TRIGGER       = 0.15   # |p_model - q_fair| > 0.15 -> shrink
SHRINK_FACTOR        = 0.5    # p_ship = q_fair + 0.5*(p_model - q_fair)
AGREEMENT_MAX_GAP    = 0.15   # |p_model - p_empirical| > 0.15 -> PATTERN_DISAGREEMENT
EMPIRICAL_MIN_N      = 6      # pooled matches needed before p_empirical exists
# --- §4.1 lambdas ---
LAMBDA_POISSON_W     = 0.6
LAMBDA_XG_W          = 0.4
LAMBDA_ADJ_MIN, LAMBDA_ADJ_MAX = 0.90, 1.10   # total context adjustment clamp per side
SMALL_SAMPLE_K       = 4      # empirical-Bayes shrink of team rates toward league (better-suggestion S1)
VENUE_MIN_MATCHES    = 3
# --- §4.2 / §4.4 ---
DC_RHO_DEFAULT       = -0.05  # replaces RHO=-0.13 default (per-league fit still wins if present)
FH_SHARE_DEFAULT     = 0.42   # replaces 0.45 default; team-data share (clamp 0.36-0.56) still wins
# --- families (§6) ---
FAMILY_SUPPORT_P     = 0.60   # family's own estimate of P(claim) >= 0.60 -> +1
FAMILY_CONTRA_P      = 0.40   # <= 0.40 -> -1   (i.e. the opposite is >= 60% likely)
# --- union (attachment §"three conditions") ---
UNION_SIDE_MIN_P     = 0.60
UNION_OVER_MIN_P     = 0.62
# --- Kelly (§12) ---
KELLY_MULTIPLIER     = 0.5    # half Kelly
KELLY_CAP            = 0.05   # 5% of bankroll
# --- D5 data quality ---
DQ_MISSING_CORE      = 0.15   # each: real xG, venue splits, league avg
DQ_PROXY_XG          = 0.075  # proxy xG only
DQ_NO_BASELINE       = 0.10   # either team < DQ_BASELINE_N matches
DQ_BASELINE_N        = 10
DQ_NO_H2H            = 0.10   # < 3 meetings
DQ_INJURED_KEY       = 0.05   # per injured key player w/o replacement info, max 3
DQ_SINGLE_BOOK       = 0.10   # only if no second price (see §5.6)
DQ_SECOND_PRICE_MARGIN = 0.08 # sidecar own-market margin < 8% counts as "second price" proxy
# --- AH pivot (D2) ---
PIVOT_LINES          = (-1.0, -0.5, 0.5, 1.0)
# --- tie tolerances (§8) ---
TIE_P, TIE_EDGE, TIE_ODDS, TIE_DQ = 0.005, 0.002, 0.01, 0.01
# --- rollback flag ---
SELECTION_MODE_ENV   = "ORACLE_SELECTION_MODE"   # "directive" (default) | "legacy"
```

---

## 3. Architecture after the change (pipeline map)

```
sidecar (.tmp/fixtures/sportybet_today.json) + inputs_{date}.json
  └─ run.py analyze_all → oracle_indep_run.analyze_fixture        (pricer: grid, corners, cards)  [unchanged entry]
       └─ NEW directive_model.directive_lambdas  (§4.1)  → fed into the existing Grid build
  └─ candidates.build_fixture                                      (canonical candidate dicts)
       ├─ NEW probability: p_model → §4.7 shrink → p_ship ; p_anchor kept as diagnostic
       ├─ NEW signal_families.score_families(ev, claim)  (F1–F10)  replaces evidence.score_candidate for gating
       ├─ NEW data_quality.directive_dq(ev, inputs)       (G6)
       └─ pivot: Under → AH ±0.5/±1.0 (D2)
  └─ ORACLE_SELECTION_MODE=directive → NEW directive_select.select_board   (G1–G7, pattern-first, union, NO BET reasons)
     ORACLE_SELECTION_MODE=legacy    → existing selection.select_board      (untouched, rollback)
  └─ NEW directive_output.build_records (§10 JSON per fixture) + directive_audit.self_audit (§11)
  └─ report._slate_row / run._enrich  (+ "directive" object on every row, + "noBet" list)
TS runtime (top39Pipeline.ts): slips → booking → caption (MOVED before render) → render_top39_html.py (redesigned) → Telegram
Worker 10:00: NEW settle delivered board via tools/settle_daily.py → ledger → tally panel
```

Rollback with no rebuild: set `ORACLE_SELECTION_MODE=legacy` in the OracleWorker service env and restart.

---

## 4. Work plan — 9 workstreams, ordered

Branching: first merge/rebase the current branch `fix/python-lam-dc-h` (commit `70563fb` fixes a
NameError hitting every `estimate_lambdas` call — the live service was not running HEAD). Then create
`feature/directive-pattern-first` off updated `main`. One commit per workstream, Conventional Commits.
Never push to `main` directly; open a PR at the end (owner rule).

### WS0 — Baseline (no code change)
1. `python -m pytest tools/oracle_engine -q` and `python -m pytest tools -q` → record pass counts.
2. `pnpm replay:golden` then `python -m pytest tools/test_golden_acceptance.py -q` → record.
3. Run the engine on the 10-06 sidecar copy (`.tmp/reports/archive/` holds the board; the sidecar is
   `docs/evidence/golden/2026-10-02/...` for 10-02). Record: rows, NO BET count, census. Save to
   `docs/evidence/directive/baseline_2026-10-07.md`.

### WS1 — `directive.py` constants + `data_quality.py` (G6)
New file `tools/oracle_engine/data_quality.py`, pure:

```python
def directive_dq(ev: dict, *, league_known: bool, sharp_price: bool) -> dict:
    """Returns {"score": float, "deductions": [{"code","amount","plain"}...]}  floor 0.0"""
```
Deductions (each recorded with a plain-English line for the report):
| code | rule (sidecar fields) | amount |
|---|---|---|
| `NO_XG` | neither side has real xG (`ev.xg.{home,away}` where `xg_source.is_proxy_xg_side` is False and `xgf`,`xga` present) | 0.15 |
| `PROXY_XG` | xG present but proxy on ≥1 side | 0.075 |
| `NO_VENUE_SPLIT` | NOT (`stats.scoringConceding.home.matches ≥ 3` and `.away.matches ≥ 3`) AND NOT (≥3 `recentMatchDetails.home` rows with venue=="home" and ≥3 away rows with venue=="away") | 0.15 |
| `NO_LEAGUE_AVG` | `league_known` False (league not in `lakeBaselines.byName`) | 0.15 |
| `NO_BASELINE` | either team: max(`stats.goals.<side>.n`, `stats.standings.<side>.played`) < 10 | 0.10 |
| `NO_H2H` | `< 3` meetings with both goal values in `stats.h2h.matches` | 0.10 |
| `INJURED_KEY` | per negative verified injury/suspension row in `newsIntel.<side>` (same filter as `evidence._neg_availability`), max 3 rows total | 0.05 each |
| `SINGLE_BOOK` | `sharp_price` False | 0.10 |

`sharp_price` = True when a Pinnacle/sharp fair exists for this event in the inputs (verify field from
`packages/runtime/src/sharpFeed.ts`; if the engine inputs carry none, compute False) **or** the leg's
own-market margin < `DQ_SECOND_PRICE_MARGIN` (a tight book is treated as efficient-price evidence).
Because margin is per-leg, compute DQ per **candidate** (fixture score − 0.10 when that leg's margin ≥ 8%
and no sharp price). Report the fixture-level score and the per-leg score.

Tests `tools/oracle_engine/test_data_quality.py`: one test per deduction, floor at 0, the 10-06
example (Kazakhstan v Faroe: proxy xG one side, venue matches=1 → expect 1 − 0.075 − 0.15 − 0.10(baseline n=3) − … ).

### WS2 — Statistical engine (§4)
**2a. Lambdas (§4.1)** — new `tools/oracle_engine/directive_model.py`:
```
mu_team = league_gpg/2  (lakeBaselines.byName[league]; else 2.65/2 = 1.325)
```
*Why /2:* the directive's `league_avg_goals` must be the per-team per-match average for
`attack × defence / avg` to stay in goals-per-team units; using the match total would halve every λ.
```
shrink(x, n) = (n*x + K*mu_team)/(n + K),  K = SMALL_SAMPLE_K = 4      # S1 small-sample fix (A9)
home_gf_home = shrink(scoringConceding.home.scored_avg,   scoringConceding.home.matches)
away_ga_away = shrink(scoringConceding.away.conceded_avg, scoringConceding.away.matches)
away_gf_away = shrink(scoringConceding.away.scored_avg,   ...away.matches)
home_ga_home = shrink(scoringConceding.home.conceded_avg, ...home.matches)
λ_pois_h = home_gf_home * away_ga_away / mu_team
λ_pois_a = away_gf_away * home_ga_home / mu_team
```
Fallback when either `scoringConceding.<side>.matches < 1`: use venue rows from
`recentMatchDetails` (venue-filtered gf/ga means, n = rows); if still none, use the existing ensemble
`oracle_indep_model.estimate_lambdas(..., include_xg=False)` (add that keyword, default True, which
skips the xG source at `oracle_indep_model.py:671-676`). Record `lambdaPoissonSource` ∈ {`venue_split`,`venue_rows`,`ensemble`}.

xG-based: only when BOTH sides have **real** xG: `λ_xg_h = xgf_h × xga_a / mu_team`, `λ_xg_a = xgf_a × xga_h / mu_team`.
`λ = 0.6·λ_pois + 0.4·λ_xg` if real xG, else `λ = λ_pois`. Record `xgBlendUsed` bool.

Context adjustments (multiply, then clamp each side's product to [0.90, 1.10]); record each applied factor:
- Rest: `stats.congestion.<side>.rest_days`; if `|rest_h − rest_a| ≥ 2` → rested ×1.03, tired ×0.97; any side `< 3` days → that side ×0.97.
- Injuries: per verified negative availability row whose text/position (any of `position`,`role`,`text`,`title`) matches `/striker|forward|attacker|winger|st\b|cf\b/i` → own λ ×0.95 (max 2 rows); matches `/defender|centre-back|center-back|goalkeeper|keeper|cb\b|gk\b/i` → opponent λ ×1.04 (max 2 rows). No role info → no adjustment (never guess).
- Motivation: `gates_policy.detect_high_stakes(...)` reason contains "derby" → both ×0.95; standings: team in top 2 or bottom 3 with `played ≥ 20` → that team ×1.03.

Clamp final λ to [0.15, 4.6] (existing bounds). Feed `(λ_h, λ_a)` into the existing `Grid` construction
inside `oracle_indep_run.analyze_fixture` **only when `ORACLE_SELECTION_MODE=directive`** (legacy keeps
`estimate_lambdas`). Keep `estimate_lambdas` output as diagnostic `lamEnsemble`.

**2b. Dixon-Coles (§4.2)** — in `oracle_indep_model.py:72` (`rho_for_league` / `RHO`): default ρ → `DC_RHO_DEFAULT = -0.05` in directive mode; `RHO_BY_LEAGUE` entries (from `tools/fit_rho_byleague.py`) still override. Existing grid is 9⁴ half-cells (0–8 per team per half) — a superset of the directive's 0–8 FT grid; keep it.

**2c. Half split (§4.4)** — `oracle_indep_model.py:808-830`: default FH share `0.45 → 0.42` in directive mode; team-data share (clamped 0.36–0.56) still wins when present (better suggestion S2: data beats a constant).

**2d. Corners (§4.5)** — keep `corner_model` (`oracle_indep_model.py:1019`): per-team λ = mean(own corners-for, opponent corners-against), total = sum. *Why not the literal `(home_cf + away_cf)/2`:* that is a per-team average; applied to a match-total line (O/U 8.5) it halves the total. Document this in the code comment. League corner average: compute per run from the slate (mean of `possessionValue.<side>.corners_avg × 2` across that league's events when ≥ 4 events), else global 9.5. Add `leagueCornersMu` stamp in `run._with_league_mu`.

**2e. Cards (§4.6)** — keep `cards_model` (`:1072`): team sum, 0.65/0.35 blend with referee average when present; add derby ×1.10. Cards become shippable only if settlement can grade them (WS3c).

**2f. Calibration (§4.7) + agreement check (D1)** — in `candidates.build_fixture` (around `:609-640`), directive mode:
```
p_model  = p_win/(p_win+p_loss)                       # existing conditional-on-no-push
p_anchor = anchor.blend(q_fair, p_model, model_weight(...))   # DIAGNOSTIC ONLY, never gates
p_ship   = q_fair + 0.5*(p_model - q_fair) if abs(p_model - q_fair) > 0.15 else p_model
shrunk   = abs(p_model - q_fair) > 0.15
p_emp    = signal_families.empirical_rate(ev, claim)   # pooled F5+F8 hit-rate, None if n < 6
agreement_ok = p_emp is None or abs(p_model - p_emp) <= 0.15
implied  = 1/odds
edge     = p_ship - implied
ev_ship  = (1 - p_push)*(p_ship*odds - 1)
```
`ORACLE_CALIBRATION` k-table stays off and is NOT applied in directive mode (document). Stamp all of
`p_model, p_anchor, p_ship, shrunk, p_emp, agreement_ok, implied, edge, ev_ship` on the candidate.

Tests `test_directive_model.py`: λ formula hand example; shrink with n=1; xG blend on/off; each
adjustment and the clamp; ρ default; FH default; §4.7 both branches; agreement check both branches.

### WS3 — Market translation layer (§5)
**3a. 1X2 home/away** — `market_map.py:258-264`: map `home|1` → `_ok("match_result", "home", None)`, `away|2` → `_ok("match_result", "away", None)` (contract type `match_result` already exists). Update `test_market_map.py`.

**3b. Claims for every family** — rewrite `candidates.claim_for` to return a claim for every contract
type the pricer can price. New claim kinds (add constructors to `signal_families.py`):
| market_type pattern | claim |
|---|---|
| `over*/under*` FT | `goals(side, line)` (existing) |
| `team_(home|away)_(over|under)NN` | `team_goals(team, side, line)` |
| `fh_(over|under)NN`, `sh_(over|under)NN` | `half_goals(half, side, line)` |
| `corners_(over|under)_N_5` | `corners(side, line)` |
| `cards_(over|under)_N_5` (new, 3c) | `cards(side, line)` |
| `btts_yes/no` | `btts(side)` (existing) |
| `match_result` home/away, `dnb_*`, `ah_*`, `dc_1x/x2`, `match_result_draw` | `result(...)` (existing) |
| `dc_12` | `no_draw()` |
| `(home|away)_either_half` | `either_half(team)` |
| `(home|away)_or_over25` | `union(team, line=2.5)` |
| HT/FT types | `htft(ht_side, ft_side)` |
| `shots_*`, `*_to_qualify`, `*_and_over25` | return `None` → candidate stamped `UNCOMPUTABLE_SIGNALS`, never ships (R4: "SKIP, do not guess"). **Amended 2026-10-07 (D8/D9):** `sh_dc_*`, team `gb_*` and `bh_*` are lifted to real claims (owner Q6); match-level goal bounds and `sh_draw` become new contract types. |

**3c. Cards contract** — add `cards_over_N_5` / `cards_under_N_5` (N ∈ 2..6) to
`packages/engine/src/marketsV3/marketTypes.ts` (follow the `corners_*` entries' shape exactly), then
regenerate `contract/market_types.json` via the generator test `packages/engine/test/marketTypesContract.test.ts`
(read its header for the regenerate command). Map card market ids `800060..800065` in `market_map.py`
(read `oracle_indep_markets.price_card_market:612` for each id's line/side semantics). Settlement:
`tools/settle_daily.py` `FixtureResult` has `corners` but no cards and `tools/scrape_match_results.py`
does not capture cards. Add `cards: Optional[tuple[int,int]]` to `FixtureResult`, read it in
`read_gismo_results` if the gismo result doc carries card counts (inspect a doc under `.tmp/` first).
**If no card source exists, card legs get gate reason `UNSETTLEABLE_MARKET` and never ship** (they still
appear in rejected candidates). Do not ship anything the tally cannot grade.

**3d. Unmapped census** — every unmapped/unpriceable market increments `census.uncomputable[reason]`;
the report shows the top 10.

### WS4 — Independent signal families F1–F10 (§6)
New `tools/oracle_engine/signal_families.py`, pure, no I/O. Public:
```python
FAMILIES = ("F1","F2","F3","F4","F5","F6","F7","F8","F9","F10")
FAMILY_NAMES = {"F1":"Home attack","F2":"Away attack","F3":"Home defence weakness",
  "F4":"Away defence weakness","F5":"Venue splits","F6":"League base rate","F7":"Head-to-head",
  "F8":"Recent form (last 5)","F9":"Half tendency","F10":"Referee / weather / context"}
def score_families(ev, claim, *, lam_h, lam_a, mu_team, league_corners_mu) -> dict:
    # {"claim", "c", "x", "families":[{"family","name","vote":+1|0|-1,"p":float|None,"evidence":str,"inputs":{...}}]}
def empirical_rate(ev, claim) -> float | None
```
**Independence rule (P2):** each family reads its own data and casts ONE vote. Inside a family,
multiple metrics are averaged into one estimate `p_f` of P(claim). Vote: `p_f ≥ 0.60 → +1`,
`p_f ≤ 0.40 → −1`, else 0; missing data → 0 with evidence "no data". `c` = #(+1), `x` = #(−1).
Every evidence string must contain the numbers used (e.g. `"home scores 1.80/g (n=8), over2.5 rate 67%"`).

All rates are first shrunk: `rate_s = (n·rate + 4·base)/(n + 4)` where base = league base for that
claim (S1). Poisson helpers reuse `evidence._p_over_poisson` (move to a shared helper if needed; do not duplicate math).

Per-claim family inputs (`mu_t = mu_team`; "P(...)" = Poisson with the stated mean):
| family | goals(side,L) FT | result(side,cover) / no_draw / either_half | btts | team_goals(t,side,L) | half_goals(h,side,L) | corners(side,L) | cards(side,L) |
|---|---|---|---|---|---|---|---|
| F1 Home attack | mean{P_over(L; home_scored+mu_t), overunder.home.overL_pct (if L∈1.5/2.5/3.5)}; uses `goals.home.avg_scored`→`scoringConceding.home.scored_avg`, real `xg.home.xgf`, `possessionValue.home.shots_on_target_avg` (SOT>4.5 adds +0.03 to p_f, <3 −0.03) | home attack − mu_t ≥ +0.35 → favours home; ≤ −0.35 → favours away (vote relative to claim side; draw/no_draw use |·|) | P(home scores)= mean{1−fts_rate_home, 1−e^{−home_scored}} | own team (if t=home) attack Poisson | FH: λ_h·share | λ = home corners-for (`recentCorners.home`, `possessionValue.home.corners_avg` mean) + league_corners_mu/2 | home `disciplinary.home.total_avg` + league_cards/2 |
| F2 Away attack | mirror of F1 for away | mirror | mirror | mirror (t=away) | mirror | away corners-for | away cards |
| F3 Home defence weakness | P_over(L; home_conceded+mu_t) | home conceded − mu_t ≥ +0.35 → favours away | P(away scores)= 1−clean_sheet_rate_home | opponent defence when t=away | λ via conceded·share | home corners-against (`recentCornersAgainst.home`) + mu/2 | abstain |
| F4 Away defence weakness | mirror | mirror | mirror | mirror | mirror | away corners-against | abstain |
| F5 Venue splits | empirical hit-rate of `gf+ga > L` over home-team home rows ∪ away-team away rows (`recentMatchDetails`, n≥4 pooled) | venue net GD gap ≥ 0.75 (existing `VENUE_NET_GAP`) | venue btts rate | own venue rows gf > L rate | `htGf+htGa > L` (FH) / `(gf−htGf)+(ga−htGa) > L` (SH) on venue rows | abstain (no venue corner data) | abstain |
| F6 League base | P_over(L; league_gpg) | abstain (HFA is not a fixture signal) | P(both score) with mu_t each | P_over(L; mu_t) | P_over(L; league_gpg×share) | P_over(L; league_corners_mu) | P_over(L; league_cards=4.2 or league value) |
| F7 H2H | meetings `home_goals+away_goals > L` rate, n≥3 (P5: F7 is a tiebreaker → it can vote but G5 needs ≥2 of the other families too, i.e. `c − [F7 voted +1] ≥ 2`) | existing `_b_h2h` orientation, gap 0.25 | h2h btts rate | own goals in meetings | abstain (no HT in h2h) | abstain | abstain |
| F8 Recent form | empirical all-venue last-5 `gf+ga > L` pooled both teams (n≥6) | `form.last5` points gap ≥ 3 | recent btts rate | own last-5 gf > L rate | half rate over all rows | abstain | abstain |
| F9 Half tendency | abstain on FT claims | either_half / htft only: per-team share of rows winning ≥1 half | abstain | abstain | `overunder.<side>.ht_over05_pct/ht_over15_pct` mean, `scoringConceding.<side>.goals_1h_avg`, `scoring_1h_rate` | abstain | abstain |
| F10 Context | weather (if present: rain/wind/snow keywords → −1 for over, +1 for under), else abstain | news net availability (existing `_b_news`) + rest-day diff ≥ 3 → favours rested | abstain | same as goals | abstain | weather same as goals | referee: `ev.referee` cards avg ≥ 4.5 → +1 over / ≤ 3.5 → +1 under; derby (`detect_high_stakes`) → +1 over |

Special claims:
- `union(team, 2.5)`: a family supports if it votes +1 on `result(team,"win")` OR on `goals(over,2.5)` and votes −1 on neither; contradicts if it votes −1 on both. `c`,`x` computed that way.
- `no_draw()`: votes = negation of the `result(draw,"win")` votes.
- `htft(a,b)`: F9 on HT side, F1–F8 on FT side; family supports only if it supports both.
- `empirical_rate`: the pooled F5 ∪ F8 hit-rate for goals / team_goals / half_goals / btts claims; for result claims the pooled win (or not-lose) rate of the claimed side; None if pooled n < 6; corners/cards → None.

`evidence.py` stays (legacy mode, pivot strength) — do NOT delete. Directive mode uses `signal_families` everywhere a tally is needed (`candidates.tally`, pivot side agreement).

Tests `test_signal_families.py`: each family × each claim kind with a hand-built event; P2 test (two
correlated metrics in one family give one vote); small-sample shrink (matches=1 rate 100% does not
reach +1 alone); union/no_draw/htft composition; missing data → 0.

### WS5 — Selection engine `directive_select.py` (§7, §8, union, pivot, Kelly)
New `tools/oracle_engine/directive_select.py`. `run.py:391` dispatches on `ORACLE_SELECTION_MODE`
(default `directive`; unknown value → `directive` and a census warning). Return shape identical to
`selection.select_board` (`status, reason, rows, supported, dropped, census`) **plus** `no_bet: [...]`
(one per analysed fixture without a pick) so `report.py`/`run.py` keep working.

**Gates per candidate** (record every gate's value and pass/fail in `gates: {G1..G7}`):
- G1 market exists in feed: candidate came from `allMarkets` with odds (pivot rungs: offered rung only).
- G2 `odds > 1.19`.
- G3 `p_ship − 1/odds ≥ 0.03`.
- G4 `ev_ship > 0.02`.
- G5 `c ≥ 3` and `c − (1 if F7 voted +1 else 0) ≥ 2`.
- G6 per-leg DQ ≥ 0.70.
- G7 `x < c` and `c − x ≥ 2` and `agreement_ok` (D1).
Plus the **only hard rules that remain (D6)**: Under-goals never ship (→ pivot); betting closed
(kickoff ≤ 10 min away or already started — `KICKOFF_HARD_BUFFER_MINUTES`, `gates_policy.py:38`);
`UNCOMPUTABLE_SIGNALS`; `UNSETTLEABLE_MARKET`.
**Removed in directive mode (D6 — become `risks` strings, never vetoes):** old G1 divergence, old G2 1X2 floor,
G3 BTTS-yes heavy-superior, G4 BTTS-no vs O2.5, G5 DC12 draw, G6 away-odds, G7 O2.5-vs-favourite (it directly
forbids the union pattern), VL-1 combo ban, VL-7 BTTS ban, O1–O3 overrides, skew-tighten, Value/Banker bands,
S5 60-min lead (now a "late — under 60 min to kickoff" risk), `SUSPENDED` ledger notes (sub-1.60 Over 2.5,
SH team totals, UEFA Nations directionals — 237 legs on 10-06), `v4.1 tail BLOCKED without real xG`,
`v4.1 half-DC/DNB own-normalized`, news conflict (`gates_policy.py:509`), league-family cap 6, and the
legacy `_gate_notes` kept list (`candidates.py:95 LEGACY_NOTE_KEEP`). Implementation: in directive mode,
`candidates.gates()` (`candidates.py:551-567`) returns only the four hard rules above; everything
`policy_gate_reasons` / legacy notes / protocol produce is moved to `c["policy_risks"]` and copied into
`risks`. Keep all that code for legacy mode untouched.

**Fixture-level pre-gates (D6):** in directive mode `oracle_indep_run.analyze_fixture` (`:353-381`) no longer
returns early on `NO_GRANULAR`; it prices with whatever data exists (λ falls back down the chain in WS2a,
ending at league priors `mu_team` + HFA from `lakeBaselines.hfaByName` else 1.10), and the thin data shows up
as DQ deductions → usually NO BET `INSUFFICIENT_DATA`, but the fixture is analysed and listed. A fixture with
no `allMarkets` at all cannot be priced: it is listed as NO BET `INSUFFICIENT_DATA` ("no bookmaker markets
scraped"). Started / ≤ 10 min fixtures are listed as NO BET with reason text "betting closed" (enum
`INSUFFICIENT_DATA` is wrong for this — add enum value `BETTING_CLOSED` to the NO BET reasons and to the
schema). `bannedEventIds` from inputs: keep honouring (owner bans an event explicitly) but list as NO BET
"banned by owner".
Rename nothing in legacy code; in new code call the old ones `policy_*` in risk text to avoid confusion with directive G1–G7.

**Union rule** (attachment): a `(team)_or_over25` candidate is admissible only if model
`P(team win) ≥ 0.60` AND `P(over 2.5) ≥ 0.62` AND team is the model-favoured side (`P(team) > P(other)`);
otherwise gate reason `UNION_COMPONENTS_WEAK`. Admissible unions then compete on the normal key — so
if "Home Win" alone ranks higher, it wins (this reproduces the attachment's worked example; add it as a test:
Home 62%@2.00, Over2.5 65%@1.85, union 84%@1.22 → Home Win; union @1.35 → union).

**Pattern-first ranking (D4)** within a fixture, over candidates passing all gates:
`key = (−c, −p_ship, −edge, −odds, −dq)`; two candidates are "tied" only if `c` equal and p within
0.005, edge within 0.002, odds within 0.01, dq within 0.01 → fixture = NO BET (`CONFLICTING_SIGNALS`, "too ambiguous").
Same-claim expressions (S2 groups from `selection.expression_view_of`) are NOT substituted by EV any more —
the key above decides.

**Opposite-side conflict (P7/§8):** if both sides of the same market line pass gates (e.g. Over 2.5 and
Under 2.5→pivot both), keep the one with ≥ 2 more families, else NO BET `CONFLICTING_SIGNALS`.

**Under → AH pivot (D2)** — in `pivot.py`, directive mode only:
- `PIVOT_LADDER` → `directive.PIVOT_LINES = (-1.0, -0.5, 0.5, 1.0)` (as line received by the favoured side).
- Trigger: the fixture's best-ranked gate-passing (G2–G7, ignoring the Under ban) candidate is an Under-goals leg. (Replaces `P(U2.5) ≥ 0.58 & μ ≤ 2.35`.)
- Side: existing `compute_strength_score` (10 components, side bar 0.15) **and** the F1–F10 result-claim tally must agree (`c − x ≥ 2` for that side's `not_lose` claim). Disagree → no pivot → fall through.
- Rungs: −1.0/−0.5 use claim `result(side,"win")`; +0.5/+1.0 use `result(side,"not_lose")`. Each rung is priced push-aware (existing `rung_split`, `push_aware_ev`), goes through §4.7 and G1–G7, and the pattern-first key picks among passing rungs.
- No rung passes → fixture falls through to its next-ranked non-Under candidate (directive: "skip to runner up markets"). The row records `pivotedFrom` (the Under label, e.g. "Under 2.5") and the report says "Under 2.5 pattern → shipped as AH +0.5 Home".
- Old odds floors 1.25/1.30 and 0.25% stake are replaced by G2 and Kelly below.

**Board:** one crowned pick per fixture → order the board by the same key → ceiling 39 (never padded;
fixtures beyond 39 get NO BET reason text "board ceiling 39 reached" with their pick shown as reserve)
→ 0 rows = `NO_BET`. No league-family cap (D6). Supported tier (0% stake watchlist) = fixtures with no
money pick whose best candidate has `c ≥ 5, x = 0` and passes G1, G2, G6 (keep `supported_tier_eligible` thresholds).

**Kelly (§12):** `b = odds − 1`; push-aware full Kelly via existing `staking.push_aware_kelly(p_win, p_push, odds)`
(where `p_win = p_ship·(1 − p_push)`); `kelly_fraction` = full Kelly; `stake_pct = 100 × min(0.5 × kelly, 0.05)`.
Track label: `"banker"` if odds ≤ 1.45 and p_ship ≥ 0.78, else `"value"` (schema enum unchanged).

**Confidence (§10 field):** `0.5·p_ship + 0.3·min(1, c/6) + 0.2·dq`, rounded 3 dp. Document in code.

**NO BET reasons (§10)** — exactly one per analysed fixture without a pick:
| reason | rule |
|---|---|
| `INSUFFICIENT_DATA` | fixture DQ < 0.70, or pre-gate `INSUFFICIENT_DATA`/`NO_GRANULAR` |
| `CONFLICTING_SIGNALS` | best pattern failed G7 or `PATTERN_DISAGREEMENT`, or tie, or opposite-side conflict |
| `ODDS_TOO_LOW` | best pattern (by key, ignoring value gates) failed only G2 |
| `NO_POSITIVE_EV` | best pattern failed G3 or G4 |
| `NO_MARKET_PASSED_GATES` | anything else (incl. < 3 families everywhere, board ceiling reached) |
| `BETTING_CLOSED` | kickoff ≤ 10 min away or started (added enum value; owner-banned events also use this enum with text "banned by owner") |
`closest_candidate` = the best-ranked candidate by key ignoring value gates, with `why_rejected` = its
first failed gate in the order G1…G7 written in plain English with the numbers
(e.g. "Edge 1.8pp below the 3pp bar (model 74.0% vs implied 72.2% @1.385)").

Tests `test_directive_select.py`: every gate pass/fail edge (1.19 exactly fails; edge 0.03 exactly passes;
EV 0.02 exactly fails); ranking key order; tie → NO BET; union worked example (both variants); Under → AH
pivot chooses side and rung, falls through when no rung passes; one pick per fixture; ceiling 39; league cap;
Kelly half + 5% cap; each NO BET reason; pivot disagreement.

### WS6 — §10 output + §11 self-audit
**6a.** New `tools/oracle_engine/directive_output.py` builds, per analysed fixture, the §10 object exactly
(keys as in the directive: `fixture_id, fixture, kickoff_utc, pick{market,line,selection,bookmaker:"SportyBet",decimal_odds,implied_probability,model_probability,edge,ev,kelly_fraction,confidence}, signal_families[{family,evidence}], reasoning, risks, data_quality_score, lambda_home, lambda_away, lambda_corners, top_alt_scores[3], rejected_candidates[≤5]`)
or the NO BET object (`pick:null, reason, closest_candidate`). Write the array to
`.tmp/oracle_engine/directive_{date}.json` and attach each pick's object as `row["directive"]` in
`run._enrich` (`run.py:197-223`) and each NO BET object to a new slate top-level `noBetFixtures` list
(schema is open below top level for rows; **add `noBetFixtures` as an optional property to
`contract/slate.schema.json`** and to the TS type in `packages/runtime/src/engineSeam.ts`/`engineSlate.ts`
where the slate is typed).
`model_probability` = `p_ship`; also include `model_probability_raw` = `p_model`, `shrunk` bool, `empirical_rate`.
`top_alt_scores` = three highest FT cells of the grid `ft` (`model.ft` in `build_fixture`).
`reasoning` = deterministic 3–5 sentences from a template (no LLM):
1. "{n} independent signal families back {selection}: {F-list with numbers}."
2. "The model gives {p_ship:.0%} against the bookmaker's {implied:.0%} at {odds}, an edge of {edge_pp:+.1f}pp and EV {ev:+.1%}."
3. (if shrunk) "The model was {gap}pp from the market, so it was pulled halfway back."
4. (if pivot) "The data pointed to Under {L}; Under bets never ship, so it is expressed as {AH label} on {team}, the stronger side."
5. "Main risk: {first risk}."
Sentences must pass `tools/ste_gate.py` (Simplified Technical English lint used in CI) — run it on the template output.
`risks` = contradicting family votes (x>0) with evidence + demoted policy verdicts + DQ deductions ≥ 0.10.

**6b.** New `tools/oracle_engine/directive_audit.py::self_audit(record, candidate, ev) -> list[str]` runs §11:
one pick per fixture; every cited number traceable to `ev` (check that each family `inputs` value exists
in the event dict paths it names); odds equal feed odds (`allMarkets` lookup); `abs(ev − (p·odds−1)) < 1e-9`
for non-push legs (push legs: push-aware formula); `abs(edge − (p − 1/odds)) < 1e-9`; families ≥ 3;
DQ ≥ 0.70; JSON round-trips (`json.loads(json.dumps(record))`). Any failure → pick replaced by NO BET
with reason `NO_MARKET_PASSED_GATES` and `closest_candidate.why_rejected = "self-audit: <failure>"`.
The existing `audit.audit_slate` (`run.py:497`) still runs after.

Tests: `test_directive_output.py`, `test_directive_audit.py` (deliberately corrupt each field → caught).

### WS7 — HTML report + caption redesign
Files: `packages/runtime/scripts/render_top39_html.py`, `packages/runtime/src/top39Pipeline.ts`,
`packages/runtime/src/deliveryCaption.ts`, `apps/worker/src/captionCodes.ts`, `tools/test_render_top39_html.py`.

**7a. Field bugs (fix first):**
- `margin_pct` (L1492): read `row.get("margin")`, fallback `marketMargin`.
- `evidence_summary` (L1727): read `row["directive"]["signal_families"]` (fallback `tally.blocks`).
- "≥3 corroborating flags" (≈L4041): count `len(directive.signal_families) ≥ 3`, not `flagCount`.
- "Gate pass" : all of `directive` gates true (read `row["gates"]` stamped by WS5), never default True.
- Lambda block (L2875): read `directive.lambda_home/away/corners`.
- `TNone` in All-matches tier column → "—"; round all odds/totals to 2 dp (`total 10.0984…` bug); slip label uses actual leg count ("11-leg combo", not "39-leg"); "1 banker selection" / "7 banker selections" pluralisation; Supported slip with 0 mapped legs is hidden, not "Total odds 0.00".
- Update the test fixture at `tools/test_render_top39_html.py:77` to the real row keys (`margin`, `directive`) so tests match production rows.

*(D10: add the zero-dependency interactive layer — click-sort columns, filter chips (league · market · track · NO BET reason), text search, expand/collapse-all pick cards, live KPI counters — vanilla JS that works from `file://`, no build step.)*

**7b. New page order (mobile-first, max-width 760px, 16px gutter, no horizontal scroll):**
1. Header: "ORACLE Daily Picks — {date}" (single H1), one line: "{n} picks · {k} NO BET · {m} fixtures analysed · engine python/directive".
2. Booking codes card (once): each code, leg count, total odds (2 dp), stake. No separate "Booking slips" + "Booking codes" duplication.
3. Summary table, 7 columns: `# · KO (WAT) · Fixture · Pick · Odds · Edge · Families` (Families as "4/10"). Sorted by board order. On < 600px render as stacked rows.
4. Pick cards (one per pick, collapsed `<details>` open for first 5):
   - Title: fixture, league, KO; pick line "{market} @ {odds} — stake {stake}% (half-Kelly)".
   - 4 metric chips: Model {p}% · Bookmaker implied {i}% · Edge {pp} · EV {ev}%; if shrunk show "(model raw {p_raw}%, pulled halfway to market)".
   - "Why this pick" = `directive.reasoning`.
   - Signal families table: Family · Plain name · ✅/❌/– · Evidence (numbers). All 10 rows always shown so absent families are visible.
   - Value gates checklist G1–G7 with the actual number and the bar ("G3 Edge 4.1pp ≥ 3.0pp ✅").
   - Expected goals: λ home / away / corners; top 3 scorelines with %.
   - Data quality: score + each deduction in plain English.
   - Risks (bullets) and "Also considered" = `rejected_candidates` (market, reason).
   - Pivot note when `pivotedFrom` set.
5. NO BET fixtures: compact table `Fixture · Reason (plain English) · Closest market · Why rejected`, every analysed fixture without a pick.
6. Results tally (WS8 panel).
7. Supported watchlist (0% stake).
8. Collapsed "Diagnostics": funnel (enumerated → priced → passed each gate G1…G7 → crowned → shipped, from `census`), uncomputable-market census top 10, veto census, data health, governance. Remove: Top-5 block, Verdict table, Divergence table rows that only say "not measured".
9. Collapsed "All matches": ONE compact line per fixture (fixture, KO, status, pick or NO BET reason). Delete the doubled nested fixture render (each fixture currently rendered twice — find the second `render_fixture_report` call in `main()` around L5339–5490 and remove it). Full per-fixture reports are not embedded (they stay in the JSON).
10. Glossary (plain English for: edge, EV, implied probability, de-vig, Kelly, λ, Dixon-Coles, signal family, DQ) + footer with `RENDERER_VERSION = "directive-1"` and engine version.
Size target ≤ 1.5 MB; QC fails above 3 MB.

**7c. Placeholder ban:** the strings "stated, not filled in", "No counter-case data", "carries no expected goals block", "no reason strings stamped" must not appear when `row["directive"]` exists. Add a QC assertion in the QC json writer (find `qcPass` producer in `top39Pipeline.ts`) and a renderer test.

**7d. Caption before render:** in `top39Pipeline.ts` move caption construction (L2567–2594) to after booking (≈L2268) and before the render spawn (≈L2352); write it into the payload so the HTML shows the same caption Telegram sends. `withBookingCodes` (`apps/worker/src/captionCodes.ts`) must then be a no-op when codes are already present (test in `apps/worker/test/captionCodes.test.ts`). Caption format (≤ 1024 chars): line 1 date + counts; then up to 8 picks "KO · Home v Away · Market @odds"; then codes; then "+{n} more in the report".

**7e. Stale-renderer guard:** QC check `RENDERER_VERSION` in the HTML equals the constant in the repo; the 10-06 report ran an old renderer because the service checkout had not pulled `main`. Add the deploy step to the handoff (WS9).

### WS8 — Results tally overhaul
Files: `apps/worker/src/resolveYesterday.ts` (or a new `apps/worker/src/settleDeliveredBoard.ts`),
`tools/settle_daily.py`, `tools/settlement/{grading,ledger,writeback}.py`, renderer tally block L4240–4429.

1. **Settle what was delivered.** New worker step at 10:00 (after `resolveYesterdayFixtures`): spawn
   `python tools/settle_daily.py --date <yesterday> --board .tmp/top39_final_<yesterday>.json --gismo-results <path> --ledger-out .tmp/oracle-store/directive_ledger.json --out .tmp/settlement/settled_<yesterday>.json`
   (gismo results path: find what `resolveYesterday.ts` already fetches; if it only has a TS shape, add
   `--recorded-results` output from the TS resolve step). Same spawn conventions as `engineSlate.ts:288-376`
   (timeout, `taskkill /T /F`). Never throws into the worker loop; failure logs + alert.
2. **The TS display-slate bridge stops feeding the results tally** (`oracleBetCandidates.ts:496-520` →
   keep for CLV only). The HTML tally reads `directive_ledger.json`.
3. **Grading:** half-win = +0.5·(odds−1) units, half-loss = −0.5 units, push = 0 (fix renderer L4277–4312
   which treats non-win as loss). Verify `tools/settlement/grading.py` already emits `half-win/half-loss`; add if not.
4. **Ledger row** (append-only, keyed `pickId`): date, fixture, market_type, family_of(market), odds,
   p_ship, p_model, implied, edge, ev, stake_pct, kelly_fraction, c, x, families (list of +1 family ids),
   dq, shrunk, pivotedFrom, union flag, outcome, units, closing odds/CLV if present. Also settle every slip.
5. **Tally panel** (HTML + one caption line "Yesterday 5W-2L-1P, +2.3u"):
   - Yesterday W-L-P-½ and units; 7-day and 30-day hit rate, units, ROI.
   - By market family; by families count (3, 4, 5, 6+); by odds band (1.20–1.40, 1.40–2.00, 2.00+).
   - **Model vs market honesty:** Brier and log-loss of `p_ship` vs `implied` on settled rows (and
     `p_anchor` for comparison) — shows whether directive edges are real. Average edge claimed vs realised.
   - **Signal reliability:** for each F1–F10, hit rate of picks where it voted +1 (n shown; "too few" if n < 20). Informational only — no auto re-weighting until n ≥ 50 (state this in the panel).
   - Slip results (each booking code won/lost).
6. Tests: `tools/test_settle_daily.py` (half-win, slips, directive fields carried), worker test for the new step.

### WS9 — TS fallback guard, docs, handoff, skills
**9a. TS fallback guard** (engine fallback / `ORACLE_ENGINE=ts`): new `packages/runtime/src/directiveGuard.ts`
applied in `engineSlate.ts` whenever the board is TS-decided: drop rows with odds ≤ 1.19, `p − 1/odds < 0.03`,
EV ≤ 0.02, or any Under-goals leg; stamp `directiveGuard: "ts-fallback (signal families not computed)"`.
Constants duplicated in a `DIRECTIVE` object with a comment pointing at `tools/oracle_engine/directive.py`
(parity test reads both files and asserts equality). Test `packages/runtime/test/directiveGuard.test.ts`.
The full F1–F10 engine lives in Python only, because Python is the engine that decides the live board
(`ORACLE_ENGINE` default `python`, `engineSeam.ts:81`).

**9b. Docs (update, do not create new workflows without need):**
- `README.md`: "How ORACLE picks" section — pattern-first, value-filtered; G1–G7 table; families table; NO BET reasons; `ORACLE_SELECTION_MODE` rollback.
- `handoff.md`: new top section "CURRENT — directive alignment" with what changed, flags, verification evidence, deploy steps (pull `main` on the service checkout, `pnpm turbo run build --concurrency=1`, restart OracleWorker), rollback, open items.
- `.claude/skills/oracle-engine/SKILL.md`: module index rows for `directive.py`, `directive_model.py`, `signal_families.py`, `data_quality.py`, `directive_select.py`, `directive_output.py`, `directive_audit.py`; changelog row (required by git-workflow rule 4).
- `.claude/skills/oracle-bet-candidates/SKILL.md`: replace Value/Banker gate text with G1–G7; codes count = 6 (fix "exactly 4").
- `workflows/markets_v3.md:100`, `docs/ENGINE_ROLES.md:14`, `engineSeam.ts:10` comment: default engine is `python` (stale "shadow").
- `docs/PIPELINE_MAP.md`: add the directive path.

---

## 5. Independent improvements (non-conflicting, included above)
| ID | Suggestion | Why |
|---|---|---|
| S1 | Empirical-Bayes shrink (k=4) of every team rate/average toward league before use | Sidecar venue blocks often have n=1; a 1-match "100% BTTS" is not a pattern (A9). |
| S2 | Data-derived FH share beats the 0.42 constant | Teams differ; the constant is the fallback. |
| S3 | Per-leg DQ using own-market margin as a "second price" proxy | Oracle can only book SportyBet; a tight book is evidence the price is efficient. |
| S4 | `ORACLE_SELECTION_MODE=legacy` rollback | Revert without rebuild if live results degrade. |
| S5 | Model-vs-market Brier panel + per-family reliability | The 10-05 evidence showed the model less accurate than the price; this makes the directive's claims measurable daily. |
| S6 | Caption built before HTML; renderer version QC | Removes stale caption/renderer drift seen on 10-06. |
| S7 | F7 (H2H) cannot be one of the required three on its own (`c − F7 ≥ 2`) | Directive P5: H2H is a tiebreaker. |

---

## 6. Expected outcome (acceptance criteria)
On the golden 10-02 replay and a 10-06 replay (and the first live board):
1. Every shipped row: odds > 1.19, edge ≥ 3pp (vs 1/odds), EV > 2%, ≥ 3 families (+1), `c − x ≥ 2`, agreement ok, DQ ≥ 0.70, no Under leg, one per fixture, ≤ 39 rows.
2. **Every scraped fixture** (e.g. all 162 on 10-06, not 150) appears in the output with exactly one of: a pick, or a NO BET with reason + closest candidate. No legacy veto (SUSPENDED, tail, news, policy G1–G7, VL bans, league cap) removes any leg — grep the census: `gated` contains only `under_never_ships`, `betting_closed`, `UNCOMPUTABLE_SIGNALS`, `UNSETTLEABLE_MARKET`, `G1`…`G7`.
3. Corners, team totals, half totals, 1X2 and union markets appear among candidates with non-zero family counts; at least one non-goals-FT family is *eligible* in the census (shipping depends on prices).
4. Under-crowned fixtures ship AH ∈ {−1.0, −0.5, +0.5, +1.0} on the strength-and-tally side or fall through.
5. HTML ≤ 1.5 MB, zero placeholder strings, every pick card shows families table + gates + reasoning, 7-column summary, no duplicated pick lists, renders without horizontal scroll at 375px.
6. Results tally settles `top39_final_<date>.json` rows and slips; half results graded correctly.
7. `ORACLE_SELECTION_MODE=legacy` reproduces today's board byte-for-byte on the golden replay (rows/order/stakes).
Board size will change (likely more fixtures eligible, fewer edge-crushed): record before/after in `docs/evidence/directive/`.

---

## 7. Verification (run after every workstream; all must be green before the next)
1. `python -m pytest tools/oracle_engine -q` and `python -m pytest tools -q` (CI runs the latter, `.github/workflows/ci.yml:77`).
2. `pnpm turbo run typecheck test --concurrency=1` (local OOM at higher concurrency — CLAUDE.local.md).
3. `pnpm biome ci .` (CI uses `biome ci`, not `biome check` — memory note).
4. `python tools/ste_gate.py` on the rendered HTML / commentary output.
5. Golden: `pnpm replay:golden` → `python -m pytest tools/test_golden_acceptance.py -q`. Tests that encode retired legacy policy in directive mode (`test_selection_staking`, `test_gates_policy`, `test_pivot`, `test_owner_rules_live`, `test_board_quality`, golden acceptance thresholds) must be **parametrised to run under `ORACLE_SELECTION_MODE=legacy`** (unchanged expectations) and get new directive-mode counterparts — never delete a legacy assertion.
6. End-to-end dry run: `python -m tools.oracle_engine run --date 2026-10-06 --inputs .tmp/oracle_engine/inputs_2026-10-06.json --sidecar <10-06 sidecar> --now 2026-10-06T07:00:00Z --out .tmp/directive_check --analyst off`, then render with `python packages/runtime/scripts/render_top39_html.py` on a payload built by `pnpm --filter @oracle/worker start:now` in a non-delivering mode (verify the flag that suppresses Telegram in `dailyAcquisition.ts`; if none, run the pipeline function from a vitest harness). Open the HTML at 375px and 1280px widths (gstack browse or Chrome) and check §6 items 5.
7. Diff > 50 lines → `/gstack-review` before PR (rule). Independent pass with `.claude/agents/verifier.md`.
8. PR description: What / Why / How to Test, attribution footer.

---

## 8. Critical files (modify)
- New: `tools/oracle_engine/{directive,directive_model,data_quality,signal_families,directive_select,directive_output,directive_audit}.py` + tests; `packages/runtime/src/directiveGuard.ts` + test.
- `tools/oracle_engine/candidates.py` (claim_for, build_fixture probability block, pivot block), `run.py` (mode dispatch `:391`, `_enrich :197`, `_with_league_mu :269`, noBetFixtures), `report.py` (`_slate_row :1108` add directive keys), `pivot.py` (ladder/trigger/side in directive mode), `market_map.py` (1X2, cards), `oracle_indep_model.py` (include_xg kwarg, ρ/FH defaults in directive mode), `oracle_indep_run.py` (directive λ into Grid).
- `contract/slate.schema.json` (+`noBetFixtures`), `packages/engine/src/marketsV3/marketTypes.ts` → regenerated `contract/market_types.json` (cards).
- `packages/runtime/scripts/render_top39_html.py`, `packages/runtime/src/top39Pipeline.ts`, `deliveryCaption.ts`, `engineSlate.ts`, `apps/worker/src/captionCodes.ts`, worker settle step.
- `tools/settle_daily.py`, `tools/settlement/grading.py|ledger.py`.
- Docs: `README.md`, `handoff.md`, two skills, `workflows/markets_v3.md`, `docs/ENGINE_ROLES.md`, `docs/PIPELINE_MAP.md`.

Reuse, do not rewrite: `core.devig_shin/devig_power`, `candidates.market_fair`, `oracle_indep_model.Grid/hcp2/corner_model/cards_model`, `oracle_indep_markets.price_*`, `evidence._p_over_poisson`, `pivot.compute_strength_score/rung_split/push_aware_ev`, `staking.push_aware_kelly`, `gates_policy.detect_high_stakes/policy_gate_reasons` (kickoff part), `xg_source.is_proxy_xg_side`, `selection.expression_view_of`.

## 9. Estimated effort
WS0 0.5h · WS1 2h · WS2 5h · WS3 4h · WS4 8h · WS5 7h · WS6 4h · WS7 8h · WS8 6h · WS9 3h ≈ **47–50 hours** for one implementer; WS1/WS3 and WS7a/WS8 can run in parallel (separate files).


---

## 10. IMPLEMENTATION STATUS / SESSION HANDOFF (updated 2026-10-08)

> This section is the single source of truth for resuming work. A session ends
> when its context window fills; the next session reads THIS section first,
> verifies the stated state with the commands given, and continues at **WS4**.

### 10.1 Branch & commit state

- Branch: `feature/directive-pattern-first` (HEAD moves with the status commit below; base was `27ce785`).
- Commits landed this phase (all pre-commit hooks green: turbo typecheck, Biome,
  SOURCE_MANIFEST lock):
  | Commit | Content |
  |---|---|
  | `083c5df` | **WS3** market translation layer + AH ±2.5 ship/settle alignment (23 files: `claims.py`+`test_claims.py` NEW, `market_map`, `candidates`, `run`, `staking`, `pivot` + tests, `contract/market_types.json`, TS `marketTypes.ts`/`oracleBetMarketEngine.ts`/`selectionV3.ts` + 3 engine tests, `tools/settlement/{grading,ledger}` + tests, `SOURCE_MANIFEST.md`) |
  | `d4a93f1` | runtime: slipPolicy refresh (top-level + delivery) + caption-before-render + slate file guard hardening (`top39Pipeline.ts`, `slateFileGuard.ts`, test) |
  | `04d7ed6` | STE: plain-English calibration wording in `render_top39_html.py` + **re-recorded** `tools/testdata/ste_golden/` fixture (via `python tools/ste_gate_fixture.py <report> --date 2026-10-02`) + `docs/evidence/STE_INVENTORY.md` |
  | `27ce785` | `gbm.test.ts` ground-truth vectors regenerated for the 2026-10-04 weekly-retrained artifact (test-only) |
- **Working tree after this doc's commit: only `.tmp/` scratch (gitignored).** No uncommitted work remains.
- Do NOT push `main`; PR flow per `.claude/rules/git-workflow.md` (diff > 50 lines → `/gstack-review`).

### 10.2 Completed (verified green at handoff)

- **WS0** baseline · **WS1** `directive.py` (§2 constants + `SELECTION_MODE` rollback) + `data_quality.py` (G6/D5) — commits `9f102a8`, `3acd69b`.
- **WS2** `directive_model.py` §4.1 λ chain + id-keyed league baselines + DC ρ −0.05 + FH 0.42 — commits `0324359`, `47467c0` (4 review defects closed).
- **WS3 COMPLETE** (`083c5df`): full claim table in `claims.py`; 1X2 Home/Away map (audit A6); cards contract (`cards_over/under_N_5`, `gate5FamilyOf`=physical, still `UNSETTLEABLE_MARKET` by design — no card result source); **AH ±2.5 ships AND settles** (digit `"250"`; `marketProbFromLambda` prices the four names as plain half lines; ladder tests 36→40); `run.py` rolls `census.uncomputable` up sorted and `census_line` prints `uncomputable_top[...]` (the WS7 top-10 panel data source); `test_golden_uncomputable_census_and_top10_panel` pins it.
- **Owner decisions D7–D10 written into §2** (senior boost rank-only; D8 claims lift; D9 match-level Goal Bounds + `sh_draw`; D10 interactive report) + §3b row amended + WS7 D10 note.
- 2026-10-07/08 sidecars **rejected as golden** by owner (selections may be subpar); temp copy deleted; golden = 10-02 (canonical), 10-03, 10-04 only.

### 10.3 Verification state at handoff (all green)

- `python -m pytest tools -q` → **3052 passed**, 10 skipped, 2 xfailed (≈6 min; use `--basetemp=.tmp\pytest_tmp` — the default pytest temp dir throws `PermissionError [WinError 5]` on this box).
- `pnpm turbo run typecheck test build lint` → typecheck 19/19, **test 19/19**, lint 10/10, build green.
- `pnpm replay:golden` (10-02) runs; preserved-board flow works ("later re-run produced 0 rows → earlier board kept").
- STE suite (`test_ste_gate_fixture`, `test_ste_inventory`, `test_render_ste`, `test_ste_rows`, `ste_gate`) → 99 passed after fixture re-record.

### 10.4 PENDING — owner request todo list (execute in this order)

- [x] **WS4** `tools/oracle_engine/signal_families.py` + `test_signal_families.py` — **landed `03fd1c1`** — F1–F10 (home/away attack, defence weakness, venue splits, league base, H2H, recent form, half tendency, referee/weather/rest/news), one vote per family (`+1` at p ≥ `FAMILY_SUPPORT_P`, `−1` at ≤ `FAMILY_CONTRA_P`), **P2 independence** (F1/F2 must NOT emit identical p on goals claims — use attack×leak cross paths), `shrink_rate` k=4 (`SMALL_SAMPLE_K`) on every team rate before use, **numeric evidence strings** (every family cites the numbers used — the §6 anti-hallucination law), F7 may vote but cannot count toward the required 3 (G5: `c − F7_voted ≥ 2`). Per-claim family table in plan §6 including corners/cards/team/half/union claims. Until WS4 lands the D8 interlock holds: neutral tally + `UNCOMPUTABLE_SIGNALS` visible in census — never silent.
- [ ] **WS5** `tools/oracle_engine/directive_select.py` + `run.py` mode dispatch + D6 legacy-gates→`risks`: gates G1–G7 exactly as §2 constants; pattern-first `rank_key = (−(c + SENIOR_PRIORITY_BOOST), −p_ship, −edge, −odds, −dq)` with `boost=2` for senior men's fixtures (rank only, never gates; extend `_WOMEN_YOUTH` markers with `U18`–`U23` / `Under NN`); union rule (`p_side ≥ 0.60 ∧ p_O2.5 ≥ 0.62 ∧ p_side > p_other`); §8 tie tolerances → `CONFLICTING_SIGNALS`; NO BET enum incl. `BETTING_CLOSED` (10-min buffer) with `closest_candidate.why_rejected`; D2 Under→AH pivot over `PIVOT_LINES`, side agreed by BOTH the 10-component strength score AND the family tally, ladder read the way the feed stores it (reference: `directive_final.py` `ladder_rungs()`); `ORACLE_SELECTION_MODE=legacy` must reproduce the golden board byte-for-byte.
- [ ] **WS6** `tools/oracle_engine/directive_output.py` (§10 JSON, exactly one entry per analysed fixture: pick OR reason+closest candidate; `confidence = 0.5·p_ship + 0.3·min(1, c/6) + 0.2·dq`; `top_alt_scores`, `rejected_candidates ≤ 5`, `reasoning` 3–5 sentences) + `directive_audit.py` (§11: recompute edge/EV from fields, family floor, DQ floor, JSON round-trip — **a failing self-audit REPLACES the pick with NO BET**) + `noBetFixtures` on report rows + `contract/slate.schema.json` update.
- [ ] **WS7** `packages/runtime/scripts/render_top39_html.py` redesign §8 items 1–10 (per-pick gates checklist with actual numbers, λ block + top-3 scorelines, DQ deductions plain-English, risks bullets, per-fixture NO BET rows, diagnostics funnel from `engineMeta.census`, **uncomputable top-10 panel** from `report["census"]["uncomputable_top"]`, booking-codes card, tally panel, glossary, `RENDERER_VERSION="directive-1"`) + **D10 interactive layer** (zero-dep vanilla JS from `file://`: click-sort, filter chips, search, expand/collapse, live KPIs) + delete the doubled fixture render (`main()` ~L5339–5490). Caption-before-render already done (`d4a93f1`).
- [ ] **WS8** settle delivered board via `tools/settle_daily.py` → ledger → tally: Brier + log-loss of `p_ship` vs `implied` (`p_anchor` diagnostic only), average claimed-vs-realised edge, per-family hit rates (n shown, "too small" until n ≥ 20, no auto re-weight before n ≥ 50).
- [ ] **WS9** TS fallback guard (worker: Python engine not deciding ⇒ guarded TS path), **`tools/verify_directive_slate.py`** adapted from `C:\Users\HP PC\AppData\Local\Temp\opencode\independent_verify.py` (odds verbatim in raw `payload.odds`, gate arithmetic, λ chain, AH-label-verbatim + AH-sign vs DNB, one-per-fixture/ceiling-39, numeric family evidence, Under-ban join-bug guard) wired into §7 acceptance with evidence under `docs/evidence/directive/`; docs/HANDOFF/SKILLS update.
- [ ] **D8 remainder** — open enumeration (`oracle_indep_markets.SUPPORTED_IDS` for `gb`/`bh`/`shots`/`to_qualify` ids) + overlapping-book de-vig rule for half-DC books `63`/`85` (base-2 proportional normalisation candidate; parity-verify before touching the shared path) + `bh_*` grading rule (`FH < 1.5 AND SH < 1.5`) in `tools/settlement/grading.py` + F9 family inputs.
- [ ] **D9 remainder** — contract types for match-level Goal Bounds (band set verified against feed labels "Goal Bounds 3-5+"/"2-5+" — 1,196 occurrences in golden sidecar) and `sh_draw`; regen via `UPDATE_CONTRACT=1 pnpm --filter @oracle/engine exec vitest run test/marketTypesContract.test.ts`.
- [ ] **Commits** — one conventional commit per WS with tests (rule); run §7 verification after each.
- [ ] **Sub-agents** — this harness has NO spawn-agent tool; parallelize with batched concurrent tool calls (multiple `run_commands`/`read_files` per turn).


### 10.4b 2026-10-09 — WS4 vocabulary-drift incident (closed) + ops hardening

WS4's python board stamped **F1–F10** block names that the TS harness's legacy `PYTHON_TALLY_BLOCKS` (9 python block names) never knew, so V-1 fail-closed **0/39** and the worker withheld the HTML card, sending only a `V-HARNESS FAIL` placeholder alert. This is the drift guard working as designed (unknown vocabulary = board-scope FAIL, never advisory) — the gap was that the two vocabularies had nothing pinning them together.

Fixed in **`f2b0d59`** (`packages/runtime` + `apps/worker`, 7 files): `PYTHON_TALLY_FAMILY_BLOCKS` (F1–F10) added beside the legacy list, a new `mixed tally vocabularies` defect, a **source-pinned parity test** (`test/tallyVocabularyParity.test.ts`, parses `evidence.py BLOCKS` + `signal_families.py FAMILIES` in both directions), an honest V-1 detail line (`counts agree — vocabulary drift` vs real divergence), spawn `error` handlers on the renderer/export/python-shadow children (the chronic `CATCHUP FAILED (exit 1)`), and watchdog python resolution. Today's card was recovered and delivered at 10:40Z; the 2026-10-10 09:30 WAT run is the first unattended proof.

Same-day ops hardening (not WS work): a cross-process run lock (`.tmp/oracle_acquire.lock` / `oracle_report.lock`, taken by the worker in `acquireDailyJob`/`sendDailyFixtureReport`, waited on by the watchdog catch-up) so the daemon and the catch-up can no longer run two pipelines over one board — the race that overwrote the python board at 09:30; and `sync_cloud_news.py` bounded at 5 min (`CLOUD_NEWS_SYNC_TIMEOUT_MS`) instead of the 15-min `DEFAULT_PYTHON_TIMEOUT_MS` it was hanging on, which alone made the card 15 min late. Still open: `PERPLEXITY_API_KEY` unset.

### 10.5 Out-of-scope findings (NOT fixed — recorded so they are not rediscovered)

1. **Card-ladder de-vig defect** (`market_map.py` KNOWN LIMITS): id 800063 is a nested ladder (`3+ 4+ …` overlap); `candidates.market_fair` de-vigs it as if outcomes were disjoint ⇒ `q_fair` on rejected card candidates is NOT P(cards ≥ N). Never reaches a shipped row (all card legs `UNSETTLEABLE_MARKET`). Fix = ratio-to-cumulative de-vig (TS `oracleBetMarketEngine` corner-ladder shape), touches `market_fair` — outside WS3 ownership.
2. **`priceIntegrity.ts` `AH_LADDER` copy** mirrors only lines 0.25–2 (six rungs) — predates this change, deliberately shadow/non-gating; it does not see 2.5/3/3.5. If a 7th row is ever added there, keep the sign convention `[abs, homeGiving, homeReceiving, awayReceiving, awayGiving]`.
3. **Live-env leak into tests** (this box): the interactive shell inherits `ORACLE_LOCAL_DECISION=true`, `ORACLE_PRICE_INTEGRITY=on`, `ORACLE_TAIL_XG_GUARD=on` (= `NULL_MAP_ENV`), `ORACLE_V3_*`, etc. Running `vitest` DIRECTLY with those set fails default-mode tests (`decision.test`, `episode1ReportPanels.test`, `batch.test` timeouts). **This is not a code defect** — `pnpm turbo run test` strips them (strict env mode) and is the canonical verification. If you must run vitest directly, `Remove-Item Env:ORACLE_*` first.
4. **GBM artifact** `.tmp/models/gbm_residual.json` is locally present; `gbm.test.ts` is `skipIf(!existsSync(MODEL_PATH))` — CI skips without it. Re-verify with `iteration_range=(0, best_iteration+1)` if the model retrains again (weekly).
5. **pytest default basetemp** → `PermissionError [WinError 5]`; always pass `--basetemp=.tmp\pytest_tmp`.
6. **`rg` (ripgrep) is NOT installed** on this box — use `Select-String`.
7. **No sub-agent/spawn tool** in this harness — parallelize with batched concurrent tool calls (multiple `run_commands`/`read_files` in one turn).
8. **Owner rejected 2026-10-07/08 sidecars as golden** (selections may be subpar); `docs/evidence/golden/` holds 10-02 (canonical), 10-03, 10-04 only. Never re-add a same-day sidecar without owner sign-off.

### 10.6 Reference implementations (read, don't re-derive)

- `C:\Users\HP PC\AppData\Local\Temp\opencode\directive_final.py` — full single-file replay: F1–F10 with numeric evidence, `ladder_rungs()` pivot reference, `strength_score`/`tally_side`, §10 output, §11 self-audit, constants block mirroring `directive.py`. Use its module-boundary header as the skeleton for WS4/WS5/WS6 file layout. **Its DQ, rank key, gates and league cap predate the plan — the plan wins on conflict.**
- `C:\Users\HP PC\AppData\Local\Temp\opencode\independent_verify.py` — the verifier to adapt for WS9 (`tools/verify_directive_slate.py`).
- The pasted "revised replay" in the 2026-10-07 session prompt (D6 risks, 10-min buffer, rank `(-c,-p,-edge,-odds,-dq)`, NO BET enum incl. `BETTING_CLOSED`) — same rule: plan wins on conflict; use as behaviour reference.
- Temp files are volatile — copy them into `docs/evidence/directive/artifacts/` early in the next session if still present.

### 10.7 Next-session kickoff prompt

> Continue implementing `docs/plans/ORACLE_DIRECTIVE_ALIGNMENT_PLAN_2026-10-07.md` on branch `feature/directive-pattern-first`. **Read §10 (Implementation Status / Session Handoff) of that plan FIRST** — it records what is done (WS0–WS3 with commit hashes `083c5df`, `d4a93f1`, `04d7ed6`, `27ce785`; owner decisions D7–D10 in §2), the verified-green state (`python -m pytest tools -q` 3052 passed with `--basetemp=.tmp\pytest_tmp`; `pnpm turbo run typecheck test build lint` all green), the ordered todo list (§10.4), out-of-scope findings (§10.5: live-env leak ⇒ always verify via `pnpm turbo run test`, no ripgrep, no sub-agent tool, golden excludes 10-07/08), and reference implementations (§10.6: `directive_final.py` + `independent_verify.py` under `%TEMP%\opencode\` — plan wins on conflict). Confirm state with `git status` + `git log --oneline -5` and the §7 verification commands, then start at **WS4: `tools/oracle_engine/signal_families.py`** (F1–F10, P2 independence, k=4 shrink, numeric evidence strings, F7 tie-breaker) + tests, then WS5 → WS6 → WS7 (incl. D10 interactive layer) → WS8 → WS9 + D8/D9 remainders, one conventional commit per WS, running §7 verification after each. Never push `main`.

> **Superseded by §10.8 (2026-10-11).** The kickoff prompt above is kept for history only.

### 10.8 Status table — 2026-10-11 (the directive method is implemented)

The method now lives in `docs/method/ORACLE_METHOD.md` (METHOD_VERSION `2026-10-09.1`) and `contract/method_params.json`. The W-numbers below are the names used from 2026-10-10 onward; the WS-numbers are this plan's original workstreams.

| Plan item | Status | What happened |
|---|---|---|
| **WS5** `directive_select.py` (gates, pivot, ranking) | Superseded | Replaced by the 2026-10-09 method, reworked in place. The 10-08 gates and rank key are no longer used. |
| **WS6** §10 output + §11 self-audit | Done as **W3** | `directive_audit.py` (failing pick becomes NO BET `AUDIT_FAIL(<check>)`) + `noBetFixtures` on the slate. |
| **WS7** HTML report + caption redesign | Report done as **W6**; caption partly done | Report done: `render_directive.py` (renderer `directive-2`), dispatched from `render_top39_html.py`. Caption-before-render was done earlier (`d4a93f1`); the 5-code caption with verifier status is part of the runtime wiring. |
| **WS8** results tally overhaul | Done as **W7** | Settlement panel (`tools/settlement/directive.py`, `panel.py`) via `tools/settle_daily.py --method`. |
| **WS9** TS fallback guard, verifier, docs | Reproduction + CI lock done (**W9**); runtime wiring in progress | Reproduction test against the frozen 10-09 reference and CI lock (`tools/test_ci_lock_20261009.py`) are done. TS fallback retired (Python failure = NO-BET card + alert) and verifier-before-booking are being finished. |
| **D8 remainder** (open enumeration, half-DC de-vig, `bh_*` grading) | Done as **W8** | |
| **D9 remainder** (match-level Goal Bounds, `sh_draw` contract types) | Done as **W8** | |

Remaining after this table: the runtime wiring above (Python-failure NO-BET card, verifier before booking, live re-price of the 5 slips, 5-code caption with verifier status). W6 (report) and W7 (settlement) are done. Commit history for each workstream is in `git log` on `feature/directive-pattern-first`.

