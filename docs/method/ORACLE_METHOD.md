# ORACLE Method Specification

**METHOD_VERSION:** `2026-10-19.3` (§1-§15 = 2026-10-09.1 base; §16 = 2026-10-11.1; §17 = 2026-10-12.1; §18-§19.7 = 2026-10-12.2; §20 = 2026-10-12.3; §19.8 = 2026-10-12.4; WP1 = 2026-10-13.1: §4.8 new rows, §8.1 Under narrowing + draw bans, §18 slip 13, §19.9 notes, §21 PROPOSED; post-mortem goal = 2026-10-14.1: §4.10 consistency, §4.11 team gates, §8.4, §18 OVER15 narrow + LONGSHOTS/ELITE bars + DC12 1.01/C8≤2, §20.8 corners game-state, cup exclusion; §23 = 2026-10-15.1: allowed markets, seven slips, no price gates; §23.10 = 2026-10-15.2: Season group needs >= 5 games and is optional, SUPPORTED reachable, EV gate on every pick, stale recent-form rows ignored, entity-mismatch fixtures NO BET; §23.11 = 2026-10-16.1: stakes and the EV gate read the pick-gate probability; §23.12 = 2026-10-17.1: the newly scraped data (D1-D10) wired into selection, SeasonVenue + ShotsProxy families, direct league baseline, season SOP evidence, Context signals, npxG preference, league corner average; §23.13 = 2026-10-18.1: market expansion, shadow picks and themed-slip promotion; §23.14 = 2026-10-19.1: selection score + exposure cap; §23.15 = 2026-10-19.2: Under 3.5 / 4.5 need a low-scoring game (LOW_ENV), Under gap cap, no goal-rich bonus for Unders) (must equal `METHOD_VERSION` in `contract/method_params.json`)
**Status:** normative. The analysis engine (`tools/oracle_engine`) and the verification engine (`tools/oracle_verify`) are each implemented from this document and `contract/method_params.json` alone. They MUST NOT share code (D20).
**Reference run:** `docs/evidence/directive/2026-10-09/` (frozen per D22). The reference script is `session_scripts/myindep.py`, the reference output is `session_outputs/myindep.json`, and the slip builder is `session_scripts/myslips.py`.
**Approved decisions:** D1-D24 in the 2026-10-09 plan ("Approved decisions"). Where the reference script and an approved decision differ, the decision is normative here and the difference is listed in §13.

Conventions:
- "MUST", "MUST NOT" and "SHOULD" are normative.
- `P.x.y` means the value at key path `x.y` in `contract/method_params.json`. A number written inline beside a key is the value at the time of writing and is informative only: the params file wins.
- Keys removed from `contract/method_params.json` on 2026-10-15 (METHOD_VERSION 2026-10-15.1): `gates.odds_min`, `gates.odds_max`, `gates.odds_min_goalrich_over`, `gates.goalrich_over_markets`, `gates.goalrich_low_floor`, `gates.banker_odds_min`, `gates.banker_odds_max`, `gates.banker_p_min`, `booking.odds_min`, `booking.reprice_min_ratio`, `caps.max_same_market_per_slip`, `caps.goal_markets_uncapped`, `caps.dc12_uncapped`, `team_gates.away_over_odds_max`, `corners.line`, `corners.slip.odds_min`, and the top-level `restricted`, `ah_ladder`, `dc12`, `evidence_groups_extra`, `rank19`. Where §1-§22 (historical, reference-profile text) cite one of them, read the frozen copy under `P.reference_profile.*` instead: `odds_min` / `odds_max`, `bankers`, `type_cap` (the old per-slip same-market cap, 12), `restricted`, `ah_ladder`, `long_shots`, `corners_line` (7.5), and `P.reference_profile.slips.*` for the pre-2026-10-15 slip settings (the old `P.slips.*`: `kinds`, `max_legs`, `elite`, `eleven`, `twelve`, `over15`, `goals_fav`, …). Keys with no frozen copy (`dc12.*`, `gates.banker_*`, `gates.*goalrich*`, `booking.odds_min`, `booking.reprice_min_ratio`, `team_gates.away_over_odds_max`, `corners.slip.odds_min`) are historical only. `P.slips` is now the seven-slip block of §23.5.
- All arithmetic is IEEE-754 double precision. Where an operation order changes the result at the last bit and that change can flip a threshold, the order is stated.
- "Home" and "away" always refer to the fixture as listed in the sidecar (`events[].home`, `events[].away`).
- The plain-English meaning of every term is in §15.

---

## §1 Principle

1.1 ORACLE picks, for each fixture, **the market most supported by the most green flags from granular data**. A green flag is one independent data family (§3) whose own probability for the outcome beats the bookmaker's de-vigged fair probability by a margin (§7).

1.2 **Value is a filter, never the ranking driver.** "Edge" (combined probability minus fair probability) MUST clear a minimum (`P.gates.edge_min`) and a veto ceiling (`P.gates.veto_abs_gap`), but among markets that pass, a market with more green flags always ranks ahead of a market with fewer, whatever their edges.

1.3 **Expected value (EV) is shown, not gated.** EV (§7.6) is computed and displayed for every pick. No gate reads it.

1.4 **No per-fixture anchoring to the market.** The bookmaker price enters only (a) as the fair probability that flags and edge are measured against, (b) through slate-wide calibration constants (§6), and (c) through per-market-type de-bias offsets (§6.5). A fixture's own price MUST NOT be blended into its model probability.

1.5 **Restricted markets never ship** (§8): Under, BTTS-No, and "Home/Away/Draw or Over N - No". When the best-supported market is restricted, the engine pivots to the Asian Handicap ladder.

1.6 **One pick per fixture**, ranked across the slate (§9), packed into five slips (§10), and independently re-derived by the verifier before delivery (§11).

---

## §2 Inputs and eligibility

### 2.1 The sidecar

The input is one sidecar JSON object (the 10-09 reference is `sportybet_sidecar_2026-10-09.json.gz`, gzip). Top level: `date`, `scraped_at` (ISO-8601 Z), `events[]`, `coverage`. Each event uses these fields:

| Field path (per event) | Type | Used by |
|---|---|---|
| `eventId` | string, e.g. `sr:match:72478616` | identity everywhere |
| `home`, `away` | string | display, H2H orientation (§3.6) |
| `league` | string, **not country-unique** (e.g. `Premier League` covers several countries) | league μ grouping (§3.2), thin detection (§2.5); never used for goal-rich |
| `leagueId` | string, e.g. `sr:tournament:8`, country-unique Sportradar tournament id | goal-rich Tier A and Tier B (§9.5) |
| `kickoff_utc` | ISO-8601 with `Z` | kickoff exclusion (§2.3), booking (§10.6) |
| `odds.allMarkets[]` | `{name, specifier (string or null), outcomes[]: {desc, odds (decimal string)}}` | all market prices (§5) |
| `odds.ahLadder` | object keyed by the **HOME handicap** as a string (`"-1"`, `"0.5"`, …), each value `{home: "<odds>", away: "<odds>"}` | AH ladder (§4.4, §5.4) |
| `stats` | object or `null` (8 of 371 events on 10-09 are `null`) |, |
| `stats.standings.{home,away}` | `{played, gf, ga, points, w, d, l, pos, diff}` | league μ (§3.2), Season (§3.3), Table (§3.7), DQ (§9.6) |
| `stats.overunder.{home,away}` | `{over15_pct, over25_pct, over35_pct, …}`, **fractions 0 to 1** | Season O/U rate blend (§3.3) |
| `stats.form.{home,away}` | `{last5 (string e.g. "LLDDL"), w, d, l, streak}` | Table (§3.7) |
| `stats.recentMatchDetails.{home,away}[]` | `{venue: "home"/"away", gf, ga, htGf, htGa, date}`, newest first, at most 5 rows on 10-09 | Recent5 (§3.4), first-half share (§3.9), minimums (§2.4) |
| `stats.h2h.matches[]` | `{uts (unix seconds), home_team, away_team, home_goals, away_goals, date, winner}` | H2H (§3.6), DQ |
| `stats.congestion.{home,away}.rest_days` | number (days) | Context (§3.8) |
| `availability.{home,away}` | `{idx, keyPlayerPresent (0/1)}`, often `{}` (only 10 of 371 populated on 10-09) | Context (§3.8), DQ |
| `xg.{home,away}` | `{xgf, xga, src, …}`; `xg` may be `null` | xG(real) (§3.5), DQ |
| `stats.recentCorners.{home,away}`, `stats.recentCornersAgainst.{home,away}` | number (corners per game, last 5) | corners (§4.6) |
| `stats.possessionValue.{home,away}.corners_avg` | number (season corners per game) | corners (§4.6) |

`stats.goals` duplicates `standings` (`src: "standings"`) and is NOT used. All other fields are ignored by the method.

Missing-value rule: a field that is absent, `null`, or not convertible to a number is "missing". An odds string is converted with `float()`; a non-convertible or zero value is missing. When the same `(name, specifier)` market appears twice in `allMarkets`, the **last** occurrence wins, and likewise for a repeated `desc` inside one market (reference behaviour). The market lookup key is `(name, specifier or "")`; a `null` specifier becomes `""`.

### 2.2 The clock

The run has one clock value `NOW` (UTC). Production uses the wall clock at the start of the analysis. Reproduction runs MUST pin it (§11.6).

### 2.3 Kickoff exclusion (D8)

A fixture is **not analysed** when `kickoff_utc ≤ NOW + P.kickoff.analysis_min_minutes` (25 min). Its record is NO BET with reason `BETTING_CLOSED`. Note the `≤`: a kickoff exactly 25 minutes away is excluded.

### 2.4 Hard minimums (D7)

*Live profile (2026-10-15.2, §23.10): only the Recent5 requirement below is a hard minimum; the Season requirement is dropped (`P.minimums.season_required` = false) and the SeasonTable group is merely optional (applicable only when both teams have `played ≥ P.minimums.season_games_min` = 5). The text below is the reference-profile rule.*

A fixture that passes §2.3 is analysed only if **both** of these hold:
- the Season family is applicable: both teams have `standings.played ≥ P.minimums.season_games_min` (5 in the reference profile; the live value was 1 from 2026-10-14, owner: MD1 league-phases and cup groups gated out despite full data, *superseded live by §23.10 D1, back to 5 and no longer a hard minimum*. The 2026-10-09 reference profile pins 5 for the replay, §13.1);
- the Recent5 family is applicable: both teams have at least `P.minimums.recent_records_min` (4) rows in `recentMatchDetails`.

If either fails (including `stats` being `null` or standings missing), the record is NO BET with reason `INSUFFICIENT_DATA`. No other data minimum exists. DQ (§9.6) is displayed and used only as the last rank tie-break.

### 2.5 Youth, women and reserve detection (D15)

A fixture is **thin** (not senior men's) when its `league` string matches the case-insensitive regular expression `P.senior.non_senior_league_pattern`:

```
women|\bw\b|u1[0-9]|u2[0-3]|reserve|youth|olympic
```

`senior = not thin`. Thin fixtures are analysed and can be picked. They are labelled, rank behind senior fixtures at equal support (§9.3), are never goal-rich (§9.5), and are excluded from Bankers (§10.2).

### 2.6 Proxy-xG detection

An xG side record `xg.<side>` is **real** only when all of the following hold:
- `src` is present and non-empty;
- the substring `proxy` does not occur in `str(src)`;
- `xgf` and `xga` are both non-missing.

On 10-09 the `src` values were `gismo-proxy` (590 sides), `gismo-proxy-recent5` (93), `understat` (23), `fotmob` (12), `google_ai` (7) and missing (17). Proxy xG is derived from goals, so it MUST NOT count as an independent family (plan mistake #5).

### 2.7 Census (10-09 reference)

There were 371 events. With `NOW` = 2026-10-09T14:25:00Z the census is:
- 133 `BETTING_CLOSED`;
- 72 `INSUFFICIENT_DATA`;
- 166 analysed, of which 71 were STRONG, 4 SUPPORTED and 91 NO BET.

See §11.6 for the clock note.

---

## §3 Families by data source

A **family** is one independent data source that produces its own pair of expected goals `(λh, λa)` for the fixture. Each family has a weight `w`, a sample size `n`, and a class that says which markets it may vote on (§3.10). The families are fixed. There are exactly six, and the F1-F10 names are report wording only (D2).

| Family | Data | Weight w | Votes on |
|---|---|---|---|
| `Season` | standings goals for/against plus season O/U rates | `min(nh, na, P.families.season_weight_cap_games) / P.families.season_weight_cap_games` | all markets |
| `Recent5` | last-N match rows, venue-weighted | `P.families.recent_weight` (0.7) | all markets |
| `xG(real)` | real xG only (§2.6) | `P.families.xg_weight` (0.8) | all markets |
| `H2H` | previous meetings within the time window | `P.families.h2h_weight_base · min(n, P.families.h2h_weight_cap_meetings) / P.families.h2h_weight_cap_meetings` | all markets |
| `Table` | points per game plus last-5 form points | `P.families.table_weight` (0.6) | result markets only (class R) |
| `Context` | rest-day gap or key-player availability gap | `P.families.context_weight` (0.0, so it votes only) | result and AH markets only (class R) |

Family names MUST be spelled exactly as above (`xG(real)` included). The TS V-1 harness vocabulary depends on them (plan mistake #10).

### 3.1 Helper functions

- `shrink(r, n, m, k) = (r·n + m·k) / (n + k)`. This pulls a rate `r` measured on `n` games toward a prior `m` with pseudo-count `k`.
- `lam_mult(Ah, Dh, Aa, Da, μ, (hh, ha))`:
  - `λh = max(P.families.lambda_floor, Ah · Da / μ · hh)`
  - `λa = max(P.families.lambda_floor, Aa · Dh / μ · ha)`
  - Here A is attack (goals scored per game), D is defence (goals conceded per game), μ is the league mean per team per game, and `(hh, ha)` is that family's home-advantage pair.
- `P.families.lambda_floor` = 0.12. It applies at family construction, **before** calibration scaling (§6.4). After scaling, a λ may fall below the floor. That is correct reference behaviour.

### 3.2 League scoring mean μ

1. **Samples.** For **every event in the sidecar**, including events later excluded by §2.3 or §2.4, and for each side `s ∈ {home, away}` with `stats.standings.s.played ≥ P.families.league_mu_min_played` (4), take one sample: `x = (gf + ga) / (2 · played)`. That is goals per team per game in that team's matches.
2. **Grouping.** Group the samples by the exact `league` string. This is reference behaviour; see the ambiguity note in §13.3.
3. **Global mean.** `GMU = mean(all samples across all leagues)`. This is the mean of the samples, not of the league means. On 10-09, GMU = 1.489757287919845.
4. **League mean.** `μ_L = shrink(mean(samples_L), n_L, GMU, P.families.league_mu_shrink_k)` with k = 4, where `n_L` is the league's sample count.
5. A league with no samples uses `μ = GMU`.

### 3.3 Season family

- **Applicable** when both teams have `played ≥ P.minimums.season_games_min` (5; the 2026-10-14 value 1 is superseded live by §23.10 D1; reference profile: 5).
- With `nh, na` = played:
  - `Ah = shrink(gf_h/nh, nh, μ, P.families.season_shrink_k)`
  - `Dh = shrink(ga_h/nh, nh, μ, k)`
  - `Aa = shrink(gf_a/na, na, μ, k)`
  - `Da = shrink(ga_a/na, na, μ, k)`
  - with `k = 4`.
- `(λh, λa) = lam_mult(Ah, Dh, Aa, Da, μ, P.families.season_hfa)`, where `season_hfa` = (1.08, 0.93).
- `w = min(nh, na, 15)/15`; `n = min(nh, na)`.
- **Season O/U rates.** For each line `L ∈ {1.5, 2.5, 3.5}` with keys `over15_pct`, `over25_pct`, `over35_pct`: when both teams' values are non-missing, `rate_L = (home_pct + away_pct) / 2`.
- **Rate blend.** For the Season family only, on markets of the `Over/Under` market (full-time match total) at a line `L` that has a `rate_L`, the family's market probability is `p = (1 − β)·p_grid + β·rate_L` for Over, with `β = P.families.season_ou_rate_blend` = 0.5. Under (scored only for the restricted trigger, §8) uses `1 − rate_L`. Here `p_grid` is the conditional probability from §4.7. Whole lines (2, 3) have no rate. Team totals have no rate.
- `ppg_h = points_h / nh` and `ppg_a = points_a / na` are used by Table. Each is missing when `points` is missing.

### 3.4 Recent5 family

- **Rows.** `R_h` = the first `P.families.recent_n` (5) rows of `recentMatchDetails.home`, and likewise `R_a` for away. Feed order is newest first. On 10-09 no team had more than 5 rows.
- **Applicable** when `|R_h| ≥ 4` and `|R_a| ≥ 4` (`P.minimums.recent_records_min`).
- **Venue weight.** A row whose `venue` equals the team's role in this fixture (`"home"` for the home team's rows, `"away"` for the away team's rows) has weight `P.families.recent_venue_weight` (2.0). Every other row has weight 1.0.
- `wavg(rows, key) = Σ(row[key] · weight) / Σ weight`.
- With `k = P.families.recent_shrink_k` = 3, `nh = |R_h|`, `na = |R_a|`:
  - `Ah = shrink(wavg(R_h, gf), nh, μ, k)`
  - `Dh = shrink(wavg(R_h, ga), nh, μ, k)`
  - `Aa = shrink(wavg(R_a, gf), na, μ, k)`
  - `Da = shrink(wavg(R_a, ga), na, μ, k)`
- `(λh, λa) = lam_mult(…, P.families.recent_hfa)`, where `recent_hfa` = (1.04, 0.965).
- `w = 0.7`; `n = min(nh, na)`.

### 3.5 xG(real) family

- **Applicable** only when **both** sides are real (§2.6).
- `(λh, λa) = lam_mult(xgf_h, xga_h, xgf_a, xga_a, μ, P.families.xg_hfa)`, where `xg_hfa` = (1.08, 0.93). There is no shrink. Venue xG fields are not used.
- `w = 0.8`; `n = P.families.xg_nominal_n` (8, display only).

### 3.6 H2H family

1. **Time window.** Use only meetings with non-missing `uts` and `NOW.timestamp() − uts ≤ P.families.h2h_max_years · 365 · 86400` seconds (6 years of 365 days).
2. **Name normalisation.** `norm(s)` applies Unicode NFKD, drops non-ASCII, lower-cases, and replaces every character outside `[a-z0-9 ]` with a space. `tokens(s)` = the words of `norm(s)` with length > 2, excluding `P.labels.h2h_name_stopwords` = `["club","sport","fc","afc","united"]`. `same_team(a, b)` ⇔ `tokens(a) ∩ tokens(b) ≠ ∅`.
3. **Orientation.** For each meeting, in this order:
   - if `same_team(m.home_team, home)` and not `same_team(m.home_team, away)`, then `gh += home_goals`, `ga += away_goals`, `n += 1`;
   - else if `same_team(m.away_team, home)` and not `same_team(m.away_team, away)`, then `gh += away_goals`, `ga += home_goals`, `n += 1`;
   - otherwise skip the meeting.
4. **Applicable** when `n ≥ P.families.h2h_min_meetings` (3).
5. With `k = P.families.h2h_shrink_k` = 3 and `(hh, ha) = P.families.h2h_mu_hfa` = (1.08, 0.93):
   - `λh = shrink(gh/n, n, μ·hh, k)`
   - `λa = shrink(ga/n, n, μ·ha, k)`
   - There is no floor and no `lam_mult`.
6. `w = 0.35 · min(n, 6)/6`; `n` = meetings used.

### 3.7 Table family (results only)

- **Applicable** when Season is applicable and both `ppg_h` and `ppg_a` are non-missing.
- **Form points.** For each team, when `form.<side>.last5` is non-empty, `fp = (3·w + d) / 5`, using the `w` and `d` fields with missing treated as 0, and always dividing by 5. Otherwise `fp` is missing.
- **Superiority.**
  `sup = c_ppg·(ppg_h − ppg_a) + [c_form·(fp_h − fp_a) if both fp present, else 0] + c_home`
  with `c_ppg = P.families.table_ppg_coef` (0.55), `c_form = P.families.table_form_coef` (0.35), `c_home = P.families.table_home_const` (0.25).
- **Total.** `T = λh_Season + λa_Season`, using the Season family's **uncalibrated** λ (before §6.4).
- **Lambdas.**
  - `λh = max(P.families.table_lambda_floor, (T + sup)/2)`
  - `λa = max(0.15, (T − sup)/2)`
- `w = 0.6`; `n` = Season n.
- The Table family votes only on class-R markets (§3.10).

### 3.8 Context family (D16, results/AH only)

This family is not in the reference script (§13). Normative definition:

1. **Rest signal.** Let `rh = stats.congestion.home.rest_days` and `ra = stats.congestion.away.rest_days`. If both are present and `|rh − ra| ≥ P.families.context_rest_gap_days` (2), the rest signal favours the side with more rest.
2. **Availability signal.** Let `kh = availability.home.keyPlayerPresent` and `ka = availability.away.keyPlayerPresent`. If both are present and exactly one equals 0, the availability signal favours the side whose value is 1.
3. **Neutral.** If no signal fires, or the two signals favour different sides, the family is **not applicable**. "Neutral if absent" means it neither votes nor counts toward the applicable set.
4. **Tilt.** Otherwise let `t = P.families.context_tilt · (number of signals fired)`, where `context_tilt` = 0.05. This is 1 or 2 signals, both favouring the same side. Starting from the Season family's **calibrated** λ pair, multiply the favoured side's λ by `(1 + t)` and divide the other side's λ by `(1 + t)`.
5. `w = P.families.context_weight` (0.0). With weight 0 the family changes no combined probability, push, edge or EV. It only adds a green, opposing or neutral vote and counts in the applicable set.
6. Calibration (§6.2) MUST exclude Context.

### 3.9 First-half share

The first-half share is one number per fixture:
- Over all rows of both teams' `recentMatchDetails` (no `recent_n` cut) with non-missing `htGf` and `htGa`:
  - `fh = Σ(htGf + htGa)`
  - `ft = Σ(gf + ga)`
- `sh = clamp((P.families.fh_share_prior · W + fh) / (W + ft), lo, hi)` with:
  - `fh_share_prior` = 0.44;
  - `W = P.families.fh_share_prior_weight` (25);
  - `[lo, hi] = P.families.fh_share_clamp` ([0.40, 0.50]).

### 3.10 Market classes and applicability

Every market in the universe (§4.8) has a class:
- **G (goals)** markets: full-time totals, team totals, "X or Over N", Both Halves Under, Goal Bounds and BTTS. Table and Context MUST NOT vote on them.
- **R (result)** markets: 1X2, Double Chance, Draw No Bet, Win Either Half, 2nd-half 1X2 and Double Chance, and AH. All applicable families vote.
- **C (corners)**: only the corner families vote (§4.6).

A family is applicable to a market when the family is applicable to the fixture (above) and the class allows it. A candidate needs at least `P.gates.candidate_min_applicable` (2) applicable families to be scored at all.

---

## §4 Scoreline grid and market probabilities

### 4.1 Grid

For a λ pair `(λh, λa)` and the calibrated `ρ` (§6), the grid is defined for `i, j ∈ {0, …, M}` with `M = P.grid.max_goals` (10). That is an 11×11 matrix with row `i` = home goals and column `j` = away goals.

1. `pois(λ)_k = exp(−λ' + k·ln λ' − lnΓ(k+1))` with `λ' = max(λ, 1e-6)`.
2. `G[i,j] = pois(λh)_i · pois(λa)_j`.
3. Dixon-Coles correction:
   - `G[0,0] ·= 1 − λh·λa·ρ`
   - `G[0,1] ·= 1 + λh·ρ`
   - `G[1,0] ·= 1 + λa·ρ`
   - `G[1,1] ·= 1 − ρ`
4. `G ← G / ΣG`. This normalisation also absorbs the truncation at M.

Notation used below: `D = i − j` (home margin) and `T = i + j` (total goals).
- `Ph(G) = Σ_{D>0} G`
- `Px(G) = Σ_{D=0} G` (the trace)
- `Pa(G) = Σ_{D<0} G`

### 4.2 Half grids

Using the fixture share `sh` (§3.9), each family has three grids:
- `G` = full time, `grid(λh, λa, ρ)`;
- `F` = first half, `grid(sh·λh, sh·λa, ρ)`;
- `S` = second half, `grid((1−sh)·λh, (1−sh)·λa, ρ)`.

The same ρ is used for all three. F and S are treated as independent.

### 4.3 Event probabilities: win `W` and push `Q`

Every selection is scored as a pair `(W, Q)` = (probability the bet wins, probability it is refunded). Losing is `1 − W − Q`.

| Selection | W | Q |
|---|---|---|
| 1X2 Home / Draw / Away | `Ph(G)` / `Px(G)` / `Pa(G)` | 0 |
| DC Home or Draw / Draw or Away / Home or Away | `1−Pa(G)` / `1−Ph(G)` / `1−Px(G)` | 0 |
| DNB Home / Away | `Ph(G)` / `Pa(G)` | `Px(G)` |
| Over L (match total), L half-line | `Σ_{T>L} G` | 0 |
| Over L, L whole number | `Σ_{T>L} G` | `Σ_{T=L} G` |
| Under L (restricted) | `Σ_{T<L} G` | as Over |
| Home team Over L / Away team Over L | `Σ_{i>L} G` / `Σ_{j>L} G` | `Σ_{i=L}` / `Σ_{j=L}` if L is whole |
| Team Under L (restricted) | complement as above | as above |
| BTTS Yes / No (No restricted) | `Σ_{i≥1,j≥1} G` / `1 − Yes` | 0 |
| Home or Over N - Yes | `Ph(G) + Σ_{T>N, D≤0} G` | 0 |
| Away or Over N - Yes | `Pa(G) + Σ_{T>N, D≥0} G` | 0 |
| Draw or Over N - Yes | `Px(G) + Σ_{T>N, D≠0} G` | 0 |
| X or Over N - No (restricted, D24) | `1 − Yes` | 0 |
| Home / Away To Win Either Half - Yes | `1 − (1−Ph(F))·(1−Ph(S))` / `1 − (1−Pa(F))·(1−Pa(S))` | 0 |
| Both Halves Under 1.5 - No / Yes | `1 − F(T≤1)·S(T≤1)` / `F(T≤1)·S(T≤1)` | 0 |
| 2nd Half 1X2 Draw (= SH Draw) | `Px(S)` | 0 |
| 2nd Half DC Home or Draw / Draw or Away / Home or Away | `1−Pa(S)` / `1−Ph(S)` / `1−Px(S)` | 0 |
| 2nd Half Over L | as Over L on S | as Over L on S |
| HT/FT r1/r2 | `Σ F[a,b]·S[c,d]` over HT result r1 from (a,b) and FT result r2 from (a+c, b+d) | 0 |
| Goal Bounds (match) `3-5+` / `2-5+` | `Σ_{T≥3} G` / `Σ_{T≥2} G` (≡ Over 2.5 / Over 1.5) | 0 |
| Goal Bounds - Home / - Away `1-3+` | `Σ_{i≥1} G` / `Σ_{j≥1} G` (≡ team Over 0.5) | 0 |

HT/FT, 2nd Half Over, BTTS Yes and Draw or Over Yes are defined for completeness. They are **not** in the selectable universe (§4.8) and MUST NOT be picked.

### 4.4 Asian Handicap, any line

A rung is identified by the ladder key `k` (the **home** handicap) and a side:
- **Home at key k:** the home team receives handicap `k`, so the margin is `m = D + k`.
- **Away at key k:** the away team receives handicap `−k`, so the margin is `m = −D − k` (i.e. `−D + h` where `h = −k` is the away handicap).

The sign convention is proved in §5.4.

- **Whole or half line:**
  - `W = Σ_{m > ε} G`
  - `Q = Σ_{|m| ≤ ε} G`
  - with `ε = 1e-9`. A half line has `Q = 0`.
- **Quarter line** (`h mod 0.5 = 0.25`): split the stake into two halves at `h − 0.25` and `h + 0.25`. Score each half as above to get `(W1, Q1)` and `(W2, Q2)`. Define the win-equivalent `W = (W1 + W2)/2` and push-equivalent `Q = (Q1 + Q2)/2`. These feed §4.7 unchanged. There are no quarter keys in the 10-09 sidecar.
- **Display labels:**
  - `cat = "Asian Handicap"`
  - `side = "Home (" + fmt(k) + ")"` for Home, or `"Away (" + fmt(−k) + ")"` for Away
  - `fmt(x)` = `"0"` for 0, `"+"` followed by `%g` for x > 0, and `%g` (which carries the minus sign) for x < 0.
  - Examples: ladder key `-1` Away → `Away (+1)`; key `1` Home → `Home (+1)`.

### 4.5 Totals with quarter lines

Quarter O/U lines (if ever offered) use the same half-stake split as §4.4.

### 4.6 Corners O/U 7.5 (D11)

Corners are scored only when all three of these hold:
1. `allMarkets` has `Corners - Over/Under` with specifier `total=` + `P.corners.line` (7.5), and both Over and Under are priced;
2. both teams' `recentCorners` and `recentCornersAgainst` are present;
3. at least one more corner family exists (below).

Otherwise the report states "no corner data". The selection is **Over only**. Corner Under is never scored.

Two corner families (class C), each giving a Poisson total `λc`:
- **`Recent5` (corners):**
  - `ch = clamp((recentCorners.home + recentCornersAgainst.away)/2, P.corners.lambda_clamp)`
  - `ca = clamp((recentCorners.away + recentCornersAgainst.home)/2, [1.5, 12])`
  - `λc = ch + ca`
  - `w = P.families.recent_weight`
- **`Season` (corners):** `λc = possessionValue.home.corners_avg + possessionValue.away.corners_avg`, applicable when both are present. `w = 1.0`.

`W = 1 − Σ_{c=0}^{⌊line⌋} Pois(c; λc)`, `Q = 0`. Corners take no calibration scaling. De-bias (§6.5) applies as for any type.

### 4.7 Family probability, combined probability, push

For a candidate selection and each applicable family `k` with grids `(G, F, S)`:
1. Compute `(W_k, Q_k)` per §4.3 to 4.6.
2. **Conditional probability:** `p_k = W_k / (1 − Q_k)` if `Q_k < P.grid.push_cap` (0.999), else 0. Markets without a push have `p_k = W_k`.
3. Apply the Season O/U rate blend (§3.3) when it applies.
4. **Combined:**
   - `p_raw = Σ_k w_k · p_k / Σ_k w_k`
   - `Q = Σ_k w_k · Q_k / Σ_k w_k`
   - Both sums run over applicable families **with w > 0**. A zero-weight family (Context) is excluded from both sums, but its `p_k` is still computed for voting.

Push markets are therefore compared with their two-way fair price on a no-push basis. That is correct: a refunded bet is not a loss, and the bookmaker's two-way price already prices that way.

### 4.8 The selectable universe (D11) and canonical order

*Superseded live by §23 (2026-10-15.1).*

Candidates are generated in this canonical order. The order is the final within-fixture tie-break (§9.2), so it MUST be preserved. Rows 1 to 18 are the reference markets in reference order. `ref` marks markets the reference scored.

| # | id | cat / side (display; de-bias type = `cat + " " + side`) | priced from (`allMarkets` name, specifier → selection / partner) | class | ref |
|---|---|---|---|---|---|
| 1 | `ou_o15` | Over/Under / Over 1.5 | `Over/Under`, `total=1.5` → `Over 1.5` / `Under 1.5` | G | ✓ |
| 2 | `ou_o2` | Over/Under / Over 2 | `Over/Under`, `total=2` → `Over 2` / `Under 2` | G | ✓ |
| 3 | `ou_o25` | Over/Under / Over 2.5 (+ `Goal Bounds` `3-5+` alt price) | `Over/Under`, `total=2.5` | G | ✓ |
| 4 | `ou_o3` | Over/Under / Over 3 | `Over/Under`, `total=3` | G | ✓ |
| 5 | `orh25` | Home Team Or Over / Home or Over 2.5 | `Home Team Or Over X.5`, `total=2.5` → `Yes` / `No` | G | ✓ |
| 6 | `ora25` | Away Team Or Over / Away or Over 2.5 | `Away Team Or Over X.5`, `total=2.5` → `Yes` / `No` | G | ✓ |
| 7 | `weh_h` | Home To Win Either Half / Yes | `Home To Win Either Half`, `""` → `Yes` / `No` | R | ✓ |
| 8 | `weh_a` | Away To Win Either Half / Yes | `Away To Win Either Half`, `""` → `Yes` / `No` | R | ✓ |
| 9 | `bhu15_no` | Both Halves Under 1.5 / No | `Both Halves Under X.5`, `total=1.5` → `No` / `Yes` | G | ✓ |
| 10 | `dnb_h` | Draw No Bet / Home | `Draw No Bet`, `""` → `Home` / `Away` | R | ✓ |
| 11 | `dnb_a` | Draw No Bet / Away | `Draw No Bet` → `Away` / `Home` | R | ✓ |
| 12 | `x12_h` | 1X2 / Home | `1X2`, `""` → `Home`, 3-way | R | ✓ |
| 13 | `x12_d` | 1X2 / Draw | `1X2` → `Draw`, 3-way | R | ✓ |
| 14 | `dc_1x` | Double Chance / Home or Draw | `Double Chance`, `""`, sum-2 | R | ✓ |
| 15 | `dc_x2` | Double Chance / Draw or Away | sum-2 | R | ✓ |
| 16 | `dc_12` | Double Chance / Home or Away | sum-2 | R | ✓ |
| 17 | `sh_d` | 2nd Half - 1X2 / Draw | `2nd Half - 1X2`, `""` → `Draw`, 3-way | R | ✓ |
| 18 | `shdc_12` | 2nd Half - Double Chance / Home or Away | `2nd Half - Double Chance`, `""`, sum-2 | R | ✓ |
| 19 | `ou_o35` | Over/Under / Over 3.5 | `Over/Under`, `total=3.5` | G | |
| 20 | `shdc_1x` | 2nd Half - Double Chance / Home or Draw | sum-2 | R | |
| 21 | `shdc_x2` | 2nd Half - Double Chance / Draw or Away | sum-2 | R | |
| 22 to 24 | `tth_o15/25/35` | Home O/U / Over 1.5, 2.5, 3.5 | `Home O/U`, `total=L` → `Over L` / `Under L` | G | |
| 25 to 27 | `tta_o15/25/35` | Away O/U / Over 1.5, 2.5, 3.5 | `Away O/U`, `total=L` | G | |
| 28 | `tth_o05` | Home O/U / Over 0.5 (+ `Goal Bounds - Home` `1-3+` alt price) | `Home O/U`, `total=0.5` | G | |
| 29 | `tta_o05` | Away O/U / Over 0.5 (+ `Goal Bounds - Away` `1-3+` alt price) | `Away O/U`, `total=0.5` | G | |
| 30 | `cor75` | Corners - Over/Under / Over 7.5 | `Corners - Over/Under`, `total=7.5` | C | |
| 32 | `ou_o05` | Over/Under / Over 0.5 (+ `Goal Bounds` `1-5+` alt price) | `Over/Under`, `total=0.5` → `Over 0.5` / `Under 0.5` | G | |
| 33 | `fh_o05` | 1st Half Over/Under / Over 0.5 | `1st Half Over/Under`, `total=0.5` → `Over 0.5` / `Under 0.5` | H | |
| 34 | `ou_u35` | Over/Under / Under 3.5 (shippable, §8.1) | `Over/Under`, `total=3.5` → `Under 3.5` / `Over 3.5` | G | |
| 35 | `ou_u45` | Over/Under / Under 4.5 (shippable, §8.1) | `Over/Under`, `total=4.5` → `Under 4.5` / `Over 4.5` | G | |
|, | `ou_o05` alt | `Goal Bounds` `1-5+` (match 1 to 5 goals) is the alt price of row 32 | | | |
|, | `fh_o05` alts | `Goal Bounds - Home` `2-3+` ≡ Home Over 1.5 and `Goal Bounds - Away` `2-3+` ≡ Away Over 1.5 are alt prices of the matching team-total Over 1.5 rows (§5.5 better-price rule) | | | |
|, | `ou_o15` alt | `Goal Bounds` `2-5+` is the alt price of row 1 | | | |
| 31… | AH Home rungs | Asian Handicap / Home (fmt k), for each ladder key k with `P.ah_ladder.min ≤ k ≤ P.ah_ladder.max`, ascending k | `odds.ahLadder[k].home` / `.away` | R | only k = +1 |
| … | AH Away rungs | Asian Handicap / Away (fmt −k), for each key with `min ≤ −k ≤ max`, ascending −k | `odds.ahLadder[k].away` / `.home` | R | only key −1 |
| R1… | restricted (§8) | Over/Under / Under L (L ∈ {1.5, 2, 2.5, 3}; Under 3.5/4.5 sides are shippable rows 34 to 35, §8.1); Home O/U and Away O/U / Under L (L ∈ {0.5, 1.5, 2.5}; an Under 3.5/4.5 side is shippable wherever offered, §8.1); GG/NG / No; Home Team Or Over / Home or Over 2.5 - No; Away Team Or Over / Away or Over 2.5 - No; Draw Or Over / Draw or Over 2.5 - No | partner = the opposite outcome of the same market | G | |

In the reference, the AH rungs came last after row 18: Home (+1), then Away (+1). Rows 19+ are appended after row 18 and before the AH rungs. Restricted rows come last. Owner-list markets not listed here are not in the universe (1X2 Away, BTTS Yes, Draw or Over Yes, HT/FT, 2nd Half totals, Both Halves Under - Yes, corner Under). See §13.3.

### 4.9 Candidate admission

A selection becomes a **candidate** only when all of these hold:
1. its fair probability is defined and non-zero (§5);
2. its odds `o` (the booked price, §5.5) satisfy `P.reference_profile.odds_min ≤ o ≤ P.reference_profile.odds_max` (1.25 ≤ o ≤ 3.20), *Superseded live by §23.2 (2026-10-15.1): the live profile has no odds window; a live candidate needs only odds > 1.0. This window is the reference profile's.*;
3. it has at least `P.gates.candidate_min_applicable` (2) applicable families with w > 0, or with any weight in the case of corners.

Non-candidates are dropped silently. They do not enter de-bias pools.

### 4.10 Goals consistency screen (WP3, normative-only)

Raw averages lie: one 6-0 hides four blanks. The post-mortem losers all backed teams to score that routinely blank (Kapfenberger, Kafr Qasim, Guingamp kept out by Nancy, Gerasdorf/Schladming 0-0s); the winners pass consistency. So the judged goals candidates below must also pass a consistency screen over the last `P.goals_consistency.window_n` (5) recent rows plus standings. Every threshold is read from `P.goals_consistency` (`scored_min` 3, `concede_min` 3, `window_n` 5, `slump_gap` 0.8); the short-data rule reads `P.minimums.recent_records_min` (4). The reference profile ignores this section entirely.

1. **Team Over 1.5 (`tth_o15` / `tta_o15`).** The backed side must have scored 2+ in at least `scored_min` of its last `window_n` games **at its own venue**, the home team's `venue == "home"` rows for `tth_o15`, the away team's `venue == "away"` rows for `tta_o15`, strictly venue-split.
2. **Match Over 2.5 / 3.5 (`ou_o25` / `ou_o35`).** Both teams' scored-rate (`gf ≥ 1` over the last `window_n`, all venues) must be at least `scored_min / window_n` (3/5 = 60%, boundary passes).
3. **Miser-veto.** An Over 2.5 where neither side concedes regularly is refused: at least one side must have conceded (`ga ≥ 1`) in at least `concede_min` of the last `window_n`; when both sides are below that (both rates ≤ 40% at 3-of-5) the candidate is refused.
4. **False-unders guard.** When the pooled season goals/game (both standings sides: `Σ(gf + ga) / Σ played`) exceeds the pooled recent goals/game (both teams' first-`window_n` recent rows with scores) by more than `slump_gap` (0.8, strict `>`), the fixture is in a scoring slump the season average does not share: its shippable Unders (`ou_u35` / `ou_u45`) are vetoed and the Over ranks first instead.

**Short data = na (pass-through, never fail).** Any gate whose fixture has fewer than `P.minimums.recent_records_min` (4) recent rows on either side, or (rule 1) no venue-split rows at all, or (rule 4) incomplete standings, passes through. A missing score inside a row counts as a miss, never as a pass. Refused candidates keep their scores and carry the reason code `CONSISTENCY` (rules 1 to 3) or `SLUMP` (rule 4) on the candidate record for closest/NO-BET reporting, never dropped silently.

### 4.11 Away team-total special bar (WP4, normative-only)

*Superseded live by §23.6 (2026-10-15.1) for rule 3 and for the placement of rule 2: live `tta_o15` is screened by rule 1 only (`AWAY_FORM`); the vote edge of rule 2 is enforced by the team gate (`team_gate_ok`, §23.4), not by the SOP screen; rule 3 (price bar) is removed; `tta_o25` is not in the live universe.*

Away team-total Overs are a lottery at long prices (post-mortem: away Over 1.5 legs at 3.13/3.19/3.14 all lost, sub-30% chances compounded by away inefficiency; Marcilio Dias 1.53 and MVV 1.59 lost the same way). So `tta_o15` / `tta_o25` ship, as single picks and on every slip, only through a special bar read from `P.team_gates` (`away_over_min_scored` 3, `away_over_min_edge` 0.05, and, in the historical text only, `away_over_odds_max` 2.20, a key since removed from the params):

1. **Away scoring form.** The away side must have scored 2+ in at least `away_over_min_scored` of its last-5 away-venue rows (`recentMatchDetails.away[:5]` filtered to `venue == "away"`).
2. **Vote edge.** `edge_vote = p_vote − fair ≥ away_over_min_edge` (0.05, boundary passes).
3. **Price bar.** Booked odds `≤ away_over_odds_max` (2.20, boundary passes). *Superseded live by §23.6 (2026-10-15.1): no price bar; the key no longer exists.*

Anything else is refused with reason `AWAY_FORM` (display-only: the candidate stays scored and stays a candidate for closest/NO-BET reporting). Home team-total Overs (`tth_*`) and every other market are unchanged. Short data (fewer than `P.minimums.recent_records_min` (4) recent rows on either side, or no away-venue rows at all) is na (pass-through, never fail); a missing score counts as a miss. The reference profile ignores this section entirely.

---

## §5 Fair price (de-vig)

`inv(o) = 1/o`. All odds are the decimal values parsed from the feed strings.

### 5.1 Two-way markets

O/U, team totals, X or Over N, Win Either Half, Both Halves Under, DNB, corners and AH:

`fair_sel = inv(o_sel) / (inv(o_sel) + inv(o_partner))`

The partner is the opposite outcome of the same `(name, specifier)` market (table §4.8). If the partner is missing, fair is undefined and the selection is not a candidate.

### 5.2 Three-way markets

1X2 and 2nd Half 1X2 use proportional de-vig:

`fair_sel = inv(o_sel) / Σ_{every priced outcome of that market} inv(o)`

This requires at least 3 priced outcomes. Otherwise fair is undefined.

### 5.3 Double Chance and 2nd-Half Double Chance (sum-2)

The three DC outcomes overlap: each match result is covered twice, so true probabilities sum to 2. Therefore:

`fair_sel = 2 · inv(o_sel) / Σ_{the three outcomes} inv(o)`

This requires all 3 outcomes. Example (Rostov v Akron, 2H DC): odds Home or Draw 1.23, Home or Away 1.47, Draw or Away 1.58 give Σinv = 2.126191, so fair(Home or Away) = 2 × 0.680272 / 2.126191 = 0.639890.

### 5.4 Asian Handicap: partner and sign proof

- **Rung key.** A rung at key `k` reads `odds.ahLadder[k]`. String keys are parsed as numbers. When both `"1"` and `"1.0"` exist, the exact feed string `str(k)` is tried first, then `str(k) + ".0"` (reference rule).
- **Fair.**
  - `fair_home(k) = inv(home_k) / (inv(home_k) + inv(away_k))`
  - `fair_away(k) = inv(away_k) / (inv(home_k) + inv(away_k))`
  - The partner is always the other side **at the same key**.
- **Sign proof** (why the key is the home handicap and the away side carries `−k`). The verifier MUST re-check all three of these on every slate:
  1. **Label identity.** For every ladder key k with a matching `allMarkets` market `Handicap` with specifier `hcp=k` (a 2-way market, specifier without `:`), the outcome labelled `Home (<k>)` has exactly the price `ahLadder[k].home`, and the outcome labelled `Away (<−k>)` has exactly the price `ahLadder[k].away`. Example: `hcp=-1` → `Home (-1.0)` 4.90 and `Away (+1.0)` 1.18 = `ahLadder["-1"]`. On 10-09: 1168 of 1168 rungs matched.
  2. **DNB anchor.** When `ahLadder["0"]` and `Draw No Bet` both exist, the cheaper side is the same in both, and the two-way fair prices differ by at most `P.verify.ah_dnb_fair_tol` (0.02). Rung 0 *is* DNB, but the two are priced separately, so equality is not verbatim. On 10-09: 123 of 123 orderings agreed, and the maximum fair gap was 0.0066.
  3. **Monotonicity.** Across ascending keys, `home` odds are non-increasing and `away` odds are non-decreasing: more start for home means the home bet is easier. On 10-09: 812 of 812 adjacent pairs passed.

  A slate failing (1) or (3) for a fixture MUST NOT ship an AH pick on that fixture.

### 5.5 Goal Bounds equivalence and "better price" (D11)

`Goal Bounds 3-5+` ≡ Over 2.5, `Goal Bounds 2-5+` ≡ Over 1.5, `Goal Bounds - Home 1-3+` ≡ Home Over 0.5, and `Goal Bounds - Away 1-3+` ≡ Away Over 0.5. Each equivalent pair is **one** candidate under the O/U type key (row 3, 1, 28 or 29):
- **fair** is from the O/U two-way pair. If that pair is missing, fair is from the Goal Bounds complement pair (`3-5+` vs `0-2`, `2-5+` vs `0-1`, team `1-3+` vs `0`) by §5.1.
- **booked odds** `o = max(o_OU, o_GB)` over whichever is priced. Ties go to O/U. The record stores `book_as` (the market and selection actually to be booked).
- The odds band (§4.9) and EV use the booked odds.

---

## §6 Slate calibration and de-bias (D3)

### 6.1 Purpose

All families share the same Poisson/Dixon-Coles model, so they share its bias. Agreement between families is meaningless until that common bias is removed (plan mistake #4). The removal is done slate-wide, never per fixture.

### 6.2 Target set

The target set is every analysed fixture (passed §2.3 and §2.4) whose `1X2` has `Home`, `Draw` and `Away` all priced **and** whose `Over/Under total=2.5` has `Over 2.5` and `Under 2.5` both priced. For each target fixture compute the market probabilities:
- `mh`, `md` = proportional 3-way de-vig of 1X2 Home and Draw (§5.2);
- `mo` = two-way de-vig of Over 2.5 (§5.1).

The slate means of these are `M_H`, `M_D` and `M_O`. On 10-09: n = 156, `M_H` = 0.432, `M_D` = 0.243, `M_O` = 0.576.

### 6.3 Grid search

For each `H ∈ P.calibration.H_grid`, then each `ρ ∈ P.calibration.rho_grid`, then each `S ∈ P.calibration.S_grid` (nested in exactly that order: H outer, S inner):

1. For each target fixture, compute the model's `ph`, `pd` and `po`. Each is the **w-weighted mean over all the fixture's applicable families except Context** (Season, Recent5, xG(real), H2H **and Table**: Table is included here even for O2.5) of `Ph(G)`, `Px(G)` and `Σ_{T>2.5} G` respectively. Here `G = grid(λh·S·H, λa·S/H, ρ)` uses the family's uncalibrated λ. No conditional step, no rate blend, no offsets.
2. Average over the target set to get `Ph̄`, `Pd̄` and `Pō`.
3. `err = (Ph̄ − M_H)² + (Pd̄ − M_D)² + (Pō − M_O)²`.

Keep the triple with the smallest `err`, using strict `<` so the first-visited triple wins ties. Grids:
- `H_grid` = [1.0, 1.04, 1.08, 1.12, 1.16, 1.2]
- `rho_grid` = [−0.05, −0.1, −0.15, −0.2]
- `S_grid` = [0.9, 0.95, 1.0, 1.05, 1.1]

On 10-09 the result is `(H, ρ, S) = (1.04, −0.10, 1.05)`, with model means 0.421 / 0.244 / 0.589.

### 6.4 Applying the calibration

For every analysed fixture and every family, including those not in the target set, set `λh ← λh·S·H` and `λa ← λa·S/H`. The calibrated `ρ` is used in every grid from here on. Context is built **after** this step from the calibrated Season λ (§3.8). Corners are not scaled.

### 6.5 Per-market-type de-bias

1. Score every candidate on every analysed fixture (§4.7, §4.9), including restricted ones. Its **type key** is `cat + " " + side`, e.g. `Draw No Bet Away`, `Asian Handicap Away (+1)`, `Over/Under Under 2.5`.
2. For each type τ, compute `off_τ = mean over all candidates of type τ of (p_raw − fair)`, where `n_τ` is the candidate count.
3. If `n_τ < P.calibration.debias_min_n` (15), τ is **not selectable**. Its candidates are reported but can never be picked, can never be "closest" for a NO BET, and cannot trigger a pivot.
4. Otherwise, for each candidate of type τ:
   - `p = p_raw − off_τ`
   - `edge = p − fair`
   - per family `k`: `p̂_k = q3(p_k) − off_τ`, where `q3(x) = rint(x · 1000) / 1000` and `rint` is round-half-to-even applied to the double product (numpy `round(x, 3)` semantics). **Per-family values are quantised to 3 decimals before the offset is subtracted, while `p_raw` is not quantised.** This is reference behaviour and MUST be reproduced exactly, because flags are decided on `p̂_k`.

On 10-09 the offsets were (n in brackets):

| Type | Offset (n) | Type | Offset (n) |
|---|---|---|---|
| Over/Under Over 1.5 | +0.0185 (41) | Draw No Bet Home | −0.0082 (118) |
| Over/Under Over 2 | +0.0247 (40) | Draw No Bet Away | +0.0051 (117) |
| Over/Under Over 2.5 | +0.0121 (152) | 1X2 Home | −0.0173 (137) |
| Over/Under Over 3 | +0.0002 (67) | 1X2 Draw | −0.0007 (16) |
| Home Team Or Over Home or Over 2.5 | +0.0202 (68) | Double Chance Home or Draw | −0.0029 (109) |
| Away Team Or Over Away or Over 2.5 | +0.0230 (81) | Double Chance Draw or Away | −0.0005 (144) |
| Home To Win Either Half Yes | −0.0252 (84) | Double Chance Home or Away | +0.0165 (82) |
| Away To Win Either Half Yes | −0.0107 (91) | 2nd Half - 1X2 Draw | +0.0216 (130) |
| Both Halves Under 1.5 No | +0.0297 (113) | 2nd Half - Double Chance Home or Away | −0.0253 (138) |
| Asian Handicap Away (+1) | +0.0816 (45) | Asian Handicap Home (+1) | +0.0306 (19) |

After de-bias, every type's mean `(p − fair)` is 0 to 4 dp. These constants MUST be stamped into the slate output and the report.

---

## §7 Flags and gates

For a selectable candidate with fair `f`, de-biased `p`, `edge` and per-family `p̂_k`:

### 7.1 Votes (D1)

- **Green** ⇔ `p̂_k ≥ f + P.flags.green_margin` (0.02).
- **Opposing** ⇔ `p̂_k ≤ f − P.flags.oppose_margin` (0.02).
- **Neutral** otherwise.

Let `app` be the applicable families, `grn` the green ones and `opp` the opposing ones. The agreement share is `|grn| / |app|`.

### 7.2 Combined p

`p` (§6.5) is the de-biased weighted mean. It is not the mean of the `p̂_k`.

### 7.3 Value gates (D4, D5)

- **G-edge:** `edge ≥ P.gates.edge_min` (0.03).
- **G-veto:** `|edge| ≤ P.gates.veto_abs_gap` (0.15). A larger gap means the data disagree with a liquid market too much to trust. Failing it is `DATA_DISAGREEMENT`.
- **G-p:** `p ≥ P.gates.p_min` (0.50).

### 7.4 STRONG (D6)

`|grn| ≥ P.gates.strong_min_flags` (3) and `|opp| ≤ P.gates.strong_max_opposing` (0) and G-edge, G-veto and G-p.

### 7.5 SUPPORTED (D6)

Not STRONG, and all of: `|app| ≥ P.gates.supported_min_applicable` (2), `|grn| = |app|`, `|opp| = 0`, G-edge, G-veto and G-p. SUPPORTED picks only fill the 39-acca (§10.5).

### 7.6 EV (display only)

`EV = p·(1 − Q)·o + Q − 1`. For markets with no push this is `p·o − 1`. Here `o` is the booked odds and `Q` the combined push.

---

## §8 Restricted markets and the AH pivot

*Superseded live by §23 (2026-10-15.1), except §8.3, which stays live in reduced form: the NO BET reasons are `BETTING_CLOSED`, `INSUFFICIENT_DATA`, `DATA_DISAGREEMENT` and `NO_MARKET_PASSES` (`RESTRICTED_NO_PIVOT` is never emitted live); the closest candidate is the best by the §23.4 key `R` among allowed non-eligible candidates; and `why_rejected` additionally lists the §23.6 SOP reason codes, `PICK_FLOOR(<=1.25)`, `DIRECTION`, `GAME_STATE` and `ANALYST_VETO` (no `BANKER_*` reasons). §8.1, §8.2 and §8.4 apply to the reference profile only.*

### 8.1 Restricted list (D9/10, D24)

`P.restricted.markets` lists patterns `"<market name>:<outcome desc glob>"`:

```
Over/Under:Under *      Home O/U:Under *      Away O/U:Under *
GG/NG:No                Home Team Or Over X.5:No
Away Team Or Over X.5:No                      Draw Or Over X.5:No
```

A restricted selection is scored (rows R1… in §4.8) **only** to detect when it is a fixture's best-supported market. It MUST NOT ship. The booking tool may still bind both Yes and No (D24). That is a booking capability, not an analysis permission.

WP1 (METHOD_VERSION 2026-10-13.1):
- **Under 3.5 / Under 4.5 are shippable.** The Under rule (`P.restricted.markets[0].side_pattern`) matches only `Under 1`, `Under 1.5`, `Under 2`, `Under 2.5`, `Under 3` and `Under 3.0` sides, so an `Under 3.5` or `Under 4.5` side (§4.8 rows 34 to 35) is an ordinary shippable candidate wherever offered.
- **Draw bans.** `1X2 / Draw` (`x12_d`, §4.8 row 13) and `2nd Half - 1X2 / Draw` (`sh_d`, row 17) MUST NOT ship as single picks. They are still scored (fair, votes, gates) for the closest-candidate record (§8.3) and remain eligible inside slips that list them (INSURANCE, §18.2 item 5).

### 8.2 Selection with pivot

For a fixture, let:
- `C` = selectable candidates;
- `C_S` = those passing STRONG;
- `C_P` = those passing SUPPORTED;
- `K_m(c) = (|grn|, |grn|/|app|, edge, p)`, compared descending, with ties broken by canonical order (§4.8, earlier wins).

Steps:
1. `pool = C_S` if non-empty, else `C_P`. If `pool` is empty, the fixture is NO BET (§8.3).
2. `top = argmax_{K_m} pool`. If `top` is not restricted, the pick is `top` and the tier is STRONG if `pool = C_S`, else SUPPORTED.
3. If `top` is restricted, **pivot**, taking the first non-empty step:
   1. AH rungs (both sides, every key in `[P.ah_ladder.min, P.ah_ladder.max]`) in `C_S`: take the best by `K_m`, tier STRONG.
   2. Non-restricted, non-AH candidates in `C_S`: best by `K_m`, tier STRONG.
   3. AH rungs in `C_P`: best, tier SUPPORTED.
   4. Non-restricted, non-AH candidates in `C_P`: best, tier SUPPORTED.
   5. Otherwise NO BET `RESTRICTED_NO_PIVOT`.

   The pick records `pivot = {from: <restricted type key>, step: a|b|c|d}`.

AH rungs are also ordinary candidates on every fixture. They can win in step 2 without any pivot.

### 8.3 NO BET reasons and closest candidate

The `no_bet.reason` enum has exactly five values, assigned in this priority order:

| Reason | When |
|---|---|
| `BETTING_CLOSED` | §2.3 kickoff exclusion (also used when the owner bans the event). |
| `INSUFFICIENT_DATA` | §2.4 hard minimums fail. |
| `RESTRICTED_NO_PIVOT` | §8.2 step 3.5. |
| `DATA_DISAGREEMENT` | No candidate passes, and the closest candidate's **only** failing gate is G-veto. |
| `NO_MARKET_PASSES` | Everything else, including "no selectable candidate". |

The **closest candidate** is the `K_m`-maximal candidate among selectable, non-restricted candidates, ignoring all gates. It is null when there is none. Its record is `{cat, side, odds, fair, p, edge, green, opposing, applicable, why_rejected}`. `why_rejected` lists **every** failing check in this fixed order:
1. `OPPOSING(n)`
2. `FLAGS(g of a)` (when not STRONG-flagged and not all-agree)
3. `EDGE(<0.03)`
4. `VETO(|edge|>0.15)`
5. `P(<0.50)`

The first entry is the headline.

On 10-09 the closest-candidate failures for the 91 NO BETs were:
- opposing 52;
- flags 14;
- p 14;
- veto only 8 (→ `DATA_DISAGREEMENT`);
- edge 2;
- no selectable candidate 1.

### 8.4 Away cover bars (WP7, normative-only)

Away cover legs die into home low-blocks and runaway favourites (post-mortem: away DNBs died 4×, Lyon, Fratria, Van Spor, Sariyer, into home low-blocks; 2nd-half double-chance underdog legs died when favourites pulled away, Preussen 3-3 flip, Etar 2-0, Nomme 0-2, Vejle 2-1). So the following legs ship, as single picks and on every slip, only through these bars, both read from `P.team_gates`:

1. **Away DNB (`dnb_a`).** The Table family must be green on the fixture (when `P.team_gates.dnb_away_table_agree`, true) AND the home side must be winless (no row with `gf > ga`) across its last `P.team_gates.dnb_away_home_winless_n` (3) recent rows, any venue or competition. Anything else is refused with reason `DNB_HOME_FORM`. Home DNB (`dnb_h`) is unchanged.
2. **Underdog-side Double Chance (`shdc_1x` / `shdc_x2` / `shdc_12` / `dc_12` / `dc_1x` / `dc_x2` with `fair < 0.5`).** The vote edge must clear `P.team_gates.h2_underdog_min_edge` (0.05, boundary passes), else refused with reason `H2_UNDERDOG`. Favourite-side legs (`fair ≥ 0.5`) and every other market are unchanged.

Refused legs are display-only: they stay scored with their reason code on the candidate record for closest/NO-BET reporting (a refused closest leg carries its `AWAY_FORM` / `DNB_HOME_FORM` / `H2_UNDERDOG` reason alongside its other failing checks), never dropped silently. Short data (fewer than `P.minimums.recent_records_min` (4) recent rows on either side) is na (pass-through, never fail); a row with a missing score cannot prove a home win (DNB bar) and counts as a miss (away-Over bar). The reference profile ignores this section entirely.

---

## §9 Selection and ranking

### 9.1 One pick per fixture

Each analysed fixture yields at most one pick (§8.2). Each slip contains at most one leg per fixture.

### 9.2 Within-fixture choice

The within-fixture choice is `K_m` (§8.2). Priority and DQ are constant within a fixture, so the D13 key reduces to `K_m`.

### 9.3 Cross-fixture rank key (D13)

The board, the 39-acca, Goals and Goal-rich are ordered by:

`K_f = (|grn|, |grn|/|app|, priority, edge, p, DQ)`, all compared descending.

Remaining ties keep sidecar event order, using a stable sort. Priority is defined as:
- 2 if the fixture is goal-rich (§9.5, which implies senior);
- 1 if senior and not goal-rich;
- 0 if thin.

Because a SUPPORTED pick has at most 2 green flags and every STRONG pick has at least 3, STRONG always ranks above SUPPORTED.

The reference ranked with `rk = (|grn|, |grn|/|app|, edge, p)`, i.e. with no priority and no DQ (§13.5).

### 9.4 Caps (D12)

- `P.caps.max_picks` (39) is a **maximum, never a quota**. It bounds the leg count of the 39-acca, Goals, Goal-rich and Bankers slips. Bankers has its own smaller cap.
- `P.caps.max_same_market_per_slip` (12) bounds the legs of one **cap type** in any money slip, Full board included. Cap type = `(allMarkets market name, specifier)` of the priced market, with every AH rung counting as the single type `Asian Handicap`. So all three DC selections share one type; Over 1.5 and Over 2.5 are different types; DNB Home and DNB Away share one.
- There is no league cap.
- **Cap walk.** Walk the ranked list in order, skip any leg whose cap type is already at 12, and stop at the slip's leg limit. Skipped legs stay on the report board.

### 9.5 Goal-rich (D14)

A fixture is goal-rich when it is **senior** (§2.5) and either of the following holds.

**Tier A, named list `P.goal_rich.leagues`, keyed by Sportradar tournament id.** Each entry is `{name, tournament_id, id_verified}`. A fixture matches **if and only if** the sidecar event's `leagueId` is in the set of entry `tournament_id`s.

- League **names MUST NOT be matched** in any form: not substring, not exact, not normalised. The sidecar has no country field, and names collide across countries. For example, "Ligue 2" exists for France (`sr:tournament:182`) and Algeria (`sr:tournament:14321`), there are 8+ "Premier League"s and 3 "National League"s, "Pro League" covers Belgium (38) and Iran (915), and "Super League" covers Switzerland and Indonesia (1015).
- `name` is display only.
- `id_verified` records whether the id was confirmed against a real sidecar. It does not change matching, and the report SHOULD list entries with `id_verified = false`.
- The entries derive from myindep.py's list. Ids seen in the 10-09 sidecar (`id_verified = true`):
  - Bundesliga `sr:tournament:35`
  - 2. Bundesliga 44
  - Eredivisie 37
  - Eerste Divisie 131
  - Eliteserien 20
  - Ligue 2 (France) 182
  - Challenge League (SUI) 216
  - Pro League (BEL) 38
- The remaining entries carry ids from the params file and are not verified on 10-09:
  - Swiss Super League
  - OBOS-ligaen
  - A-League
  - MLS
  - Besta deild
  - Singapore Premier League
  - Malaysia Super League
  - New Zealand National League

**Tier B, slate evidence.** Group **all** sidecar events by `leagueId`. An event with no `leagueId` cannot be Tier B; it is never grouped by name. A fixture contributes `t = ((gf_h+ga_h)/played_h + (gf_a+ga_a)/played_a) / 2` when both sides have `played ≥ P.families.league_mu_min_played`. A group is goal-rich when it is senior, has at least `P.goal_rich.min_fixtures` (2) contributing fixtures, and has `mean(t) ≥ P.goal_rich.slate_mean_min` (2.90). On 10-09 this admits 34 leagues, e.g. Eerste Divisie 3.633, Challenge League 3.022 and Saudi Pro League 2.905.

Goal-rich is used for ranking (priority) and the Goal-rich slip only (D14). It never relaxes a gate.

**Cup fixtures (WP5, normative-only).** A fixture is a **cup fixture** when its `league` string matches the case-insensitive regular expression `P.senior.cup_pattern` (`cup|copa|trophy|shield`, same technique as the thin-league regex §2.5). Cup fixtures are analysed, ranked and reported like any fixture, but are **ineligible for the goal slips** OVER15, GOALS_FAV, GOALRICH (GOALS_RICH) and GOALS (normative eleven + five): a cup fixture never seeds those slips and never appears as a leg there. Excluded legs are reported with reason `CUP_FIXTURE`. Cup fixtures stay eligible for every other slip and for single picks. The reference profile ignores this rule.

**Over 3.5 asymmetric gate (WP5, normative-only).** The `Over/Under Over 3.5` candidate (`ou_o35`) ships on a goal slip only through the asymmetric gate: within the SAME `leagueId` group with at least `P.gates.over35_asymmetric.min_teams` (6) distinct teams having standings (`played`/`gf`/`ga`), the home side's attack (`gf/played` descending) must rank ≤ 3 AND the away side's defence (`ga/played` ascending, worst last) must rank in the bottom 3 (`≥ n−2` 1-indexed). Anything else is refused with reason `NO_ASYMMETRY` (display-only: the candidate stays scored and stays a candidate for closest/NO-BET reporting). The gate is read from `P.gates.over35_asymmetric.enabled`; the reference profile ignores it.

### 9.6 DQ (data quality; display + last tie-break)

`DQ = max(0, 1 − Σ deductions)`, rounded to 6 dp. It is computed from the sidecar only, using these deductions:

| Code | Amount | When |
|---|---|---|
| `NO_XG` | `P.dq.no_real_xg` (0.15) | neither side has any xG record |
| `PROXY_XG` | `P.dq.proxy_xg` (0.075) | an xG record exists but xG(real) is not applicable (replaces `NO_XG`) |
| `NO_BASELINE` | `P.dq.no_baseline` (0.10) | either team `played < P.dq.baseline_n` (10) |
| `NO_H2H` | `P.dq.no_h2h` (0.10) | H2H family not applicable |
| `KEY_PLAYER_OUT` | `P.dq.key_player_out` (0.05) per side | `availability.<side>.keyPlayerPresent == 0` |
| `NO_LEAGUE_MU` | `P.dq.no_league_mu` (0.15) | the league has no μ sample (uses GMU) |

---

## §10 Slips (D19) and booking safety (D17)

*Superseded live by §23 (2026-10-15.1).*

### 10.1 Pools

- `STRONG_RANKED` = STRONG picks sorted by `K_f`.
- `SUPPORTED_RANKED` = SUPPORTED picks sorted by `K_f`.
- Every slip applies §9.4.

### 10.2 Bankers

- **Members:** STRONG picks with:
  - `p ≥ P.slips.bankers.p_min` (0.70);
  - `|grn| = |app|`;
  - senior when `P.slips.bankers.senior_only` (true);
  - booked odds `≤ P.slips.bankers.odds_max` (1.65).
- **Order:** `(|grn|, p)` descending, then `K_f`, then sidecar order.
- **Limit:** `P.slips.bankers.max_legs` (6).

### 10.3 Goals

- **Per fixture:** from all of that fixture's selectable, non-restricted **class-G** candidates passing STRONG, take the best by `K_m`. This can be a different market from the fixture's board pick.
- **Order:** `K_f` using that candidate's values.
- **Limit:** `P.caps.max_picks`.

### 10.4 Goal-rich

STRONG_RANKED filtered to goal-rich fixtures, limited to `P.caps.max_picks`.

### 10.5 39-acca

STRONG_RANKED, then SUPPORTED_RANKED appended, cap-walked and limited to `P.caps.max_picks` (39). SUPPORTED legs enter only after every STRONG leg (D6).

### 10.6 Full board

All of STRONG_RANKED, cap-walked (12 per type). There is no count limit: the 10-09 Full slip had 65 legs (§13.9). SUPPORTED picks are not included.

### 10.7 Booking safety (applies to every slip)

1. **Live re-price.** Immediately before booking, re-fetch each leg's live price. Let `o_live` be the live price and `o` the analysed (stale) price.
2. **Drop a leg** when any of these hold:
   - `o_live < P.booking.odds_min` (1.25);
   - `o_live < P.booking.reprice_min_ratio · o` (0.96, i.e. a fall of more than 4%);
   - `kickoff_utc − now < P.kickoff.booking_min_minutes` (10 min);
   - the leg is unbookable;
   - the bound market fails item 3 below.
3. **Bound-market verification.** The market and selection that SportyBet actually bound (`bookedLegs[].sportyMarket`, `selectionLabel`) MUST equal the expected binding for the leg's market. Observed bindings on 10-09 (market / selection):
   - `Over/Under / Over L`
   - `Home Team or Over 2.5 / Yes`
   - `Away or Over 2.5 / Yes`
   - `Win Either Half / Yes` (side not visible in the binding, see §13)
   - `Both Halves Under 1.5 / No`
   - `Draw No Bet / Home|Away`
   - `1X2 / Home|Draw`
   - `Double Chance / <side>`
   - `2nd Half - 1X2 / Draw`
   - `2nd Half - Double Chance / <side>`

   For markets not observed yet, the expected market name is the `allMarkets` name of `book_as`. A mismatch is dropped and logged (`WRONG MARKET BOUND`). A leg is never re-bound to another market.
4. **Refill.** Add the dropped legs' fixtures to a per-slip blacklist, rebuild the slip from its ranked pool without them (re-applying the cap walk and limit, so the next-ranked legs fill in), and re-book. Repeat up to `P.booking.max_rounds` (8) times. When a round has no drops, the code is final.
5. A dropped leg is dropped from that slip only. It stays on the report board with its drop reason.

---

## §11 Verification contract (D20, D20e)

The verifier (`tools/oracle_verify`) has zero imports from `tools/oracle_engine`. It reads the raw sidecar, `contract/method_params.json` and the engine's slate output.

### 11.1 Independent re-derivation

From the sidecar the verifier MUST re-derive:
- eligibility (§2);
- μ (§3.2);
- all families (§3) and the first-half share (§3.9);
- calibration (§6.3);
- offsets (§6.5);
- every candidate's fair, p, per-family votes and edge;
- tier, pivot and pick per fixture;
- `K_f` ranks;
- slip memberships.

### 11.2 Per-pick safety checks

These checks are always run, including in safety-only mode:
1. **Odds verbatim.** The pick's odds equal the sidecar outcome price for its `(name, specifier, desc)`, or the `ahLadder[k]` side price, or the Goal Bounds price when `book_as` is Goal Bounds.
2. **Label match.** That `(name, specifier, desc)` exists in `allMarkets` (or as a ladder rung) and the display label maps to it per §4.8 and §4.4.
3. **AH sign proof.** §5.4 checks (1)-(3) for any AH pick.
4. **No restricted market.** §8.1.
5. **One pick per fixture.**
6. **Slip limits.** Leg counts are within §9.4 and §10 for every slip, and no cap type exceeds 12 in any money slip.
7. **Kickoff.** Analysis kickoff is more than 25 min after `NOW`; booked legs are at least 10 min from kickoff at booking time.
8. **Arithmetic.**
   - `fair` is recomputed from the odds per §5;
   - `edge = p − fair`;
   - EV per §7.6;
   - `0.03 ≤ edge ≤ 0.15`;
   - `p ≥ 0.50`;
   - green and opposing sets recomputed from the stated `p̂_k` and fair;
   - tolerance `1e-9` on all floats.
9. **Bound market.** §10.7(3) for every booked leg.

### 11.3 Method checks and disagreement

A pick **agrees** when the verifier's pick for that fixture has the same `(eventId, type key)` and the same tier. A NO BET on one side and a pick on the other is a disagreement.

`share = disagreements / (fixtures where either engine ships a pick)`.

- `share ≤ P.disagreement.engine_mismatch_share` (0.25): disagreeing picks are dropped from all slips, the slips are refilled and re-booked (§10.7(4)), and an alert is raised listing them.
- `share > 0.25`: this is an **engine mismatch**. Picks that pass all §11.2 safety checks ship, labelled `ENGINE_MISMATCH`, and an alert is raised.

### 11.4 Version guard

If the engine's stamped `METHOD_VERSION` ≠ the verifier's `METHOD_VERSION`, or ≠ `P.METHOD_VERSION`, the verifier runs §11.2 **only** (safety-only mode). It never vetoes on method and raises an alert.

### 11.5 Output

The verifier emits a per-pick verdict `{eventId, safety: PASS|FAIL [checks], method: AGREE|DISAGREE|SKIPPED, detail}` and a final line `ALL CHECKS PASS` only when every shipped pick passes §11.2 and no disagreement remains.

### 11.6 CI lock and the 10-09 fixture (D22, D20e-4)

1. **CI lock.** On the frozen 10-09 sidecar, under the **normative** method, the analysis engine and the verifier MUST produce identical picks: the same `(eventId, type key, tier)` set and the same `K_f` order.
2. **Reproduction test (W9).** Under the **reference profile** (§13.1), the engine MUST reproduce `myindep.json`:
   - calibration `(1.04, −0.10, 1.05)`;
   - the 166 analysed eventIds;
   - 71 STRONG + 4 SUPPORTED picks, matching on fixture, cat, side, green list, applicable list and opposing list;
   - floats within 1e-9;
   - the pre-reprice 39-acca order = first 39 STRONG by the reference `rk`.
3. **Clock.**
   - With `NOW = 2026-10-09T14:21:00Z` (the plan's value), all 166 analysed eventIds and all 75 picks reproduce exactly. The census differs by one fixture: `sr:match:75264146`, kicking off 14:50Z, is counted `INSUFFICIENT_DATA` instead of `BETTING_CLOSED`.
   - With `NOW = 2026-10-09T14:25:00Z` the census also matches exactly: 133 closed, 72 insufficient.
   - Both were verified by re-running the reference script with a pinned clock.
   - The test MUST pin `NOW` and assert on the eventId set (the README's rule).

---

## §12 Output record per fixture

Every sidecar event yields exactly one record:

```
{
  method_version, eventId, home, away, league, leagueId, kickoff_utc,
  labels: { senior, thin, goal_rich, goal_rich_tier: "A"|"B"|null, goal_rich_reason },
  status: "PICK" | "NO_BET",
  mu_league, gmu, fh_share,
  calibration: { H, rho, S, target_n },                  // slate-level, repeated for audit
  families: { <name>: { applicable, lh, la, w, n, reason_if_not } },   // calibrated λ, 2 dp in display, full in data
  dq: { score, deductions: [ {code, amount, plain} ] },
  pick: null | {
    market_id, cat, side, type_key, cap_type,
    market_name, specifier, selection_desc,              // the exact feed triple (or "ahLadder", key, side)
    book_as: { market_name, specifier, selection_desc, odds },
    odds, fair, fair_method: "two_way"|"three_way"|"sum2"|"ah_ladder"|"goal_bounds_complement",
    p_raw, offset, p, push, edge, ev,
    per_family: { <name>: { p_raw, p_q3, p_debiased, vote: "green"|"opposing"|"neutral" } },
    green: [..], opposing: [..], applicable: [..], share,
    tier: "STRONG"|"SUPPORTED",
    pivot: null | { from_type_key, step },
    rank: { key: [flags, share, priority, edge, p, dq], position },
    slips: [ "BANKERS"|"GOALS"|"GOALRICH"|"ACCA39"|"FULL" ],
    booking: { live_odds, bound_market, bound_selection, dropped_from: [ {slip, reason} ] }
  },
  no_bet: null | { reason, detail, closest_candidate: null | { cat, side, odds, fair, p, edge,
                    green, opposing, applicable, why_rejected: [..] } },
  candidates: [ ...every scored candidate with the pick fields above, selectable: bool ]
}
```

The slate envelope carries:
- `METHOD_VERSION`;
- `NOW`;
- `calibration`;
- `offsets` (type → `{offset, n, selectable}`);
- the census;
- the five slip codes.

---

## §13 Deltas from the 2026-10-09 reference script

### 13.1 Reference profile (for the W9 reproduction test only)

The normative method differs from `myindep.py`. To reproduce `myindep.json` bit-for-bit, the reproduction test runs the engine with these overrides. The profile is reached through the params key `reference_profile`.
- Universe = rows 1 to 18 plus exactly two AH rungs: Home at key `1` and Away at key `-1`. No restricted rows, no pivot, no rows 19 to 30.
- Families: no Context.
- Rank and order: `rk` with no priority and no DQ. The 39-acca is STRONG-only, with no type caps.
- Goal-rich: the reference substring list. Goal-rich does not affect the picks.

Everything else (§2-§7 arithmetic, rounding and order) is identical, and the reproduction is exact (§11.6).

### 13.2 Deltas: normative behaviour that MAY legitimately differ from `myindep.json`

| # | Topic | Reference (`myindep.py` / `myslips.py`) | Normative (decision) | Effect on 10-09 |
|---|---|---|---|---|
| 1 | AH universe | only Home (+1) and Away (+1) | every offered rung −2.5…+2.5, both sides (D9/10) | new AH candidates; an AH rung may win a fixture |
| 2 | Restricted markets | never scored; no pivot | Under, BTTS-No and X-or-Over-No scored; pivot per §8.2 (D9/10, D24) | fixtures whose best is restricted re-route to AH (step a) |
| 3 | Market list | 18 markets | adds Over 3.5, 2H DC 1X/X2, team totals, Goal Bounds equivalents at the better price, corners 7.5 (D11) | more candidates per fixture; Over 2.5 and Over 1.5 may carry a Goal Bounds price |
| 4 | Context family | absent | D16 (§3.8) | can add a green vote, or an opposing vote that blocks STRONG |
| 5 | Rank key | `(flags, share, edge, p)` | `(flags, share, priority, edge, p, DQ)` (D13) | cross-fixture order and 39-acca membership change; per-fixture choice unchanged |
| 6 | Goal-rich | substring name tokens on `norm(league)` (flagged Saudi Pro League, Challenger Pro League, USL Super League Women; would also catch Algeria's Ligue 2 and Iran's Pro League) | Tier A by `leagueId ∈ {tournament_id}` only (never by name), plus Tier B by `leagueId`, senior only (D14) | 34 Tier B leagues on 10-09; USL Women no longer goal-rich |
| 7 | Senior priority | thin label only | senior ranks ahead at equal support; thin excluded from Bankers (D15) | Bankers unchanged (the reference already excluded thin) |
| 8 | 39-acca fill | STRONG only | STRONG, then SUPPORTED fill (D6) | none on 10-09 (71 ≥ 39) |
| 9 | Type cap | none (Full slip had 17 DC, 15 2H-DC) | ≤ 12 per cap type per money slip (D12) | Full board drops the 13th and later DC and 2H-DC legs |
| 10 | Booking kickoff | not checked | drop below 10 min (D8, D17) |, |
| 11 | Goals slip key | per-fixture `(flags, edge, p)`, order `(flags, edge)` | `K_m` / `K_f` | order may differ |
| 12 | Bound check | `startswith` prefix map | exact market and selection equality (§10.7) | stricter |
| 13 | Odds band with Goal Bounds | O/U price | booked (better) price | band edge cases only |
| 14 | Season Under blend | n/a | `1 − rate` (extension for the restricted trigger) | trigger detection only |
| 15 | DQ | absent | §9.6 | last tie-break only |
| 16 | Clock | wall clock ≈ 14:25 to 14:30Z | pinned | see §11.6 |

### 13.3 Known reference behaviours kept (decision needed before changing)

- ~~μ grouped by `league` name~~, superseded by §13.4 (a).
- The Table family **is** included in calibration for the O2.5 target even though it never votes on goals markets.
- Half grids reuse the full-time ρ.

### 13.4 Orchestrator decisions on open ambiguities (2026-10-09, under owner delegation "find and decide a fix")

| # | Ambiguity | Decision | Params |
|---|---|---|---|
| a | League μ pooled by name ("Premier League" mixed 21 events from several countries) | **Normative: group μ by `leagueId`.** Reference profile keeps name grouping so the reproduction stays exact. | `families.league_mu_group` = `leagueId`; `reference_profile.league_mu_group` = `name` |
| b | Full board size | Every STRONG pick that survives booking safety and the type caps; not limited to 39. The 39 maximum (D12) applies to the 39-acca and every other money slip. | `caps.max_picks` |
| c | "One market type" for the 12 cap | Market name + line; all AH rungs count as one type ("Asian Handicap"). | `caps.max_same_market_per_slip` |
| d | Context family formula | Votes only (weight 0, tilt 0.05 per signal for the vote's p). Revisit after ≥50 settled Context votes (W7 tally). | `families.context_weight`, `families.context_tilt` |
| e | Reserve/B teams inside senior leagues | A fixture is also non-senior when either **team name** matches `senior.non_senior_team_pattern`. Off in the reference profile. | `senior.non_senior_team_pattern` |
| f | NO BET reason names | §8.3's five reasons are normative. Legacy `directive_select.py` names (e.g. `NO_MARKET_PASSED_GATES`) map onto them in W2. |, |
| g | Corners can never reach STRONG (≤2 families) | Accepted: corners ship only as SUPPORTED filler in the 39-acca, never in Bankers. | `corners.line` |
| h | Win Either Half side not visible in the bound market name | The bound check compares the SportyBet **outcome id/description** as well as the market name (W5a). |, |

---

## §14 Worked examples (from `myindep.json`, cal = (1.04, −0.10, 1.05))

### 14.1 Malaga CF v Espanyol (LaLiga, KO 19:00Z), STRONG, Draw No Bet Away @1.83

1. **μ.** LaLiga has 2 samples, giving μ = 1.40984.
2. **Season** (played 7/7; Malaga gf 3, ga 12; Espanyol gf 10, ga 10; k = 4):
   - Malaga: A = (3+4μ)/11 = 0.78540, D = 1.60358
   - Espanyol: A = D = 1.42176
   - λh = 0.78540·1.42176/μ·1.08 = 0.85540
   - λa = 1.42176·1.60358/μ·0.93 = 1.50393
   - calibrated: ×S·H = 1.092 → **0.9341**; ×S/H = 1.009615 → **1.5184**
   - w = 7/15
3. **Recent5:**
   - Malaga venues A, H, A, H, A have weights 1, 2, 1, 2, 1, so gf = 3/7 and ga = 12/7.
   - Espanyol's away rows have weight 2: gf = 10/8, ga = 12/8.
   - shrink k = 3, n = 5, HFA (1.04, 0.965) → calibrated **0.9408 / 1.4485**.
4. **xG(real)** (understat, both sides): calibrated **1.0358 / 1.4415**.
5. **H2H:** not applicable. Only 2 meetings fall inside 6 years; the 2020-09-02 meeting is about 6.1 years old.
6. **Table:**
   - ppg 0.4286 vs 1.0; form points 0.4 vs 0.8
   - sup = 0.55(−0.5714) + 0.35(−0.4) + 0.25 = −0.2043
   - T = 2.3593
   - λ = (1.0775, 1.2818) → calibrated **1.1767 / 1.2941**
7. **First-half share:** (11 + 15)/(25 + 25) = 0.52 → clamped to **0.50**.
8. **Fair.** DNB odds 1.99 / 1.83 give fair(Away) = 0.546448 / (0.502513 + 0.546448) = **0.52094**.
9. **De-bias.** Offset (DNB Away) = +0.00511. p_raw = 0.63367 → **p = 0.62856**, combined push Q = 0.2907.
10. **Votes** (thresholds: green ≥ 0.54094, opposing ≤ 0.50094):
    - Season 0.6879 green
    - Recent5 0.6669 green
    - xG 0.6309 green
    - Table 0.5349 neutral
    - Result: 3 green / 4 applicable, 0 opposing.
11. **Gates.** edge = **0.10762** (passes 0.03 ≤ edge ≤ 0.15), p ≥ 0.50 → **STRONG**.
12. **Competing candidates:**
    - DC Draw or Away (3/4, edge 0.0784) and Away WEH (3/4, edge 0.0615) tie on flags and share and lose on edge.
    - 2H Draw (4/4, share 1.0) has p = 0.4107 < 0.50, so it fails.
13. **EV** = 0.62856·(1 − 0.2907)·1.83 + 0.2907 − 1 = **+0.107** (display only).

### 14.2 FK Rostov v FK Akron Tolyatti (Premier League RUS), STRONG, 2nd Half DC Home or Away @1.47

1. **Families:** Season, Recent5, H2H (6 meetings) and Table. xG is `gismo-proxy`, so xG(real) is not applicable.
2. **First-half share:** clamped to **0.40**, so the second half carries 60% of goals.
3. **Fair (sum-2):** **0.63989** (see §5.3). The offset is −0.0253, so p = **0.7023** and edge = **0.0624**.
4. **Votes:** Season 0.6983, Recent5 0.7263, H2H 0.6703 and Table 0.6963 are all ≥ 0.6599. Result: **4/4 green**.
5. **Higher-edge markets lost to the veto:**
   - DNB Away (4/4, edge 0.1768) and Away WEH (4/4, edge 0.1534) both fail **G-veto** (> 0.15).
   - Over 1.5, 2, 2.5 and 3 have only 3 applicable families (Table does not vote on goals markets), so they rank below 4 flags.
6. **EV** = 0.7023·1.47 − 1 = **+0.032**.
7. This is principle §1.2 in action: the pick is the best-supported market, not the highest edge.

### 14.3 Sutton United v Boreham Wood (National League), STRONG, Over 1.5 @1.26

1. **Applicable families:** Season, Recent5 and H2H (4 meetings, w = 0.2333). Table is excluded because this is a goals market.
2. **Season rate blend:**
   - grid P(T > 1.5) = 0.838641
   - rate = (0.833 + 1.0)/2 = 0.9165
   - blend 0.877571 → q3 → 0.878 → minus offset 0.01851 → **0.8595**
3. **Fair.** O/U 1.26 / 3.80 give fair = **0.75099**. p = **0.8728**, edge = **0.1219**.
4. **Votes:** 3/3 green → STRONG.
5. **Runner-up:** Home or Over 2.5 (3/3, edge 0.1155) loses on edge.
6. **EV** = 0.8728·1.26 − 1 = **+0.100**.

### 14.4 CD Egues v Doneztebe (Tercera Federación G15), SUPPORTED, Over 2.5 @1.73

1. **Applicable families:** only Season and Recent5. There is no H2H or real xG, and Table does not vote on goals.
2. **Fair** = 0.52988; p = 0.5788; edge = 0.0489.
3. **Votes:** 2/2 green, 0 opposing → SUPPORTED (39-acca fill only).
4. **EV** = 0.5788·1.73 − 1 = **+0.001**. The pick clears the edge gate, but EV at the bookmaker's price is near zero. That is why EV is shown and not gated (§1.3).

### 14.5 Galatasaray v Kasimpasa (Super Lig), NO BET, `DATA_DISAGREEMENT`

1. **Closest candidate:** Asian Handicap Away (+1) @2.95, ladder key `-1`, away 2.95 vs home 1.41.
2. **Fair** = 0.338983 / (0.338983 + 0.709220) = **0.32339**.
3. **Model:** offset +0.0816, p = 0.6472, 4/4 green, edge **0.3238**.
4. **Verdict:** the only failing gate is VETO(|edge| > 0.15) → `DATA_DISAGREEMENT`. The veto stops the model's known pro-underdog AH bias from becoming a bet.

---

## §15 Glossary (plain English)

| Term | Meaning |
|---|---|
| Agreement share | Green flags divided by the number of families that could vote. 3 of 4 = 0.75. |
| AH (Asian Handicap) | A bet where one team gets a goal start or deficit. "Away (+1)" wins if the away team, given one extra goal, finishes ahead. If it finishes level, the stake is refunded. |
| AH ladder / rung | The list of handicap lines the bookmaker offers for one match. One line is one rung. |
| Applicable family | A data source with enough data for this match and allowed to vote on this kind of market. |
| Booked price / book_as | The price and exact market actually placed with the bookmaker. |
| BTTS | "Both teams to score". |
| Calibration | Three slate-wide dials (home advantage H, low-score correction ρ, goal level S). They are tuned so the model's average home-win, draw and over-2.5 rates match the bookmaker's across today's matches. |
| Cap type | The market family used for the "no more than 12 of one kind per slip" rule. |
| Class G / R / C | Goals markets / result markets / corner markets. They decide which families may vote. |
| Closest candidate | For a no-bet match, the market that came nearest to qualifying, with the reasons it failed. |
| Conditional probability (push markets) | The chance of winning given the bet is not refunded. It is what the bookmaker's two-way price measures. |
| Context family | Rest days and missing key players. It votes on result bets only. |
| De-bias / offset | Today's average gap between the model and the market for one bet type, removed so a model quirk does not look like an edge. |
| De-vig / fair price | The bookmaker's price with its profit margin taken out, turned into a probability. |
| Dixon-Coles (ρ) | A small correction to the goals model that makes 0-0, 1-0, 0-1 and 1-1 more realistic. |
| DNB (Draw No Bet) | Back a team. If the match is drawn, the stake is refunded. |
| DQ (data quality) | A 0 to 1 score of how complete the match's data is. It is shown, and used only to break exact ties. |
| Double Chance / sum-2 | A bet covering two of the three results. The three DC prices together cover every result twice, so their fair probabilities add up to 2. |
| Edge | Our probability minus the fair probability. It must be at least 3 points and at most 15 points. |
| EV (expected value) | Average profit per unit staked at the actual price. It is shown, never used to decide. |
| Family | One independent source of evidence: Season, Recent5, xG(real), H2H, Table or Context. |
| First-half share | The fraction of a match's goals expected before half-time, estimated from recent matches and kept between 40% and 50%. |
| Fixture | One match. |
| Green flag / opposing flag | A family that rates the bet at least 2 points above fair (green) or at least 2 points below fair (opposing). |
| Goal Bounds | Bets on a range of total goals (e.g. "3-5+" = three or more). They are priced as the matching "Over" bet. |
| Goal-rich | A league that produces many goals: on the owner's named list, or averaging at least 2.90 goals today across at least 2 matches. It moves picks up the ranking but never relaxes a rule. |
| Grid | The table of every possible score (0-0 up to 10-10) with its probability. |
| H2H | Head-to-head: previous meetings between the two teams, last 6 years only. |
| HFA | Home-field advantage multiplier. |
| λ (lambda) | Expected goals for one team in this match. |
| League μ (mu) | The league's average goals per team per game, from today's league tables, pulled toward the all-league average when the sample is small. |
| METHOD_VERSION | The version stamp of this document. Both engines must carry the same one. |
| NO BET | The match gets no pick. The reason is always stated. |
| Pivot | When the best-supported bet is a banned type (e.g. Under), switch to the best qualifying Asian Handicap line instead. |
| Proxy xG | "Expected goals" figures that were derived from actual goals rather than shot data. They are not independent, so they do not count. |
| Push | A refunded bet (e.g. DNB on a draw, Over 2 when exactly 2 goals are scored). |
| q3 | Rounding to 3 decimals, done exactly as the reference did, before de-bias. |
| Restricted market | A bet ORACLE never places: Under, BTTS-No, "X or Over N - No". |
| Senior / thin | Senior = adult men's competition. Thin = women's, youth, reserve or Olympic. |
| Shrink | Pulling a small-sample average toward a sensible prior so a few games cannot dominate. |
| Sidecar | The daily scraped data file with every match's odds and stats. |
| Slip | A booked accumulator with a SportyBet code: Bankers, Goals, Goal-rich, 39-acca or Full board. |
| STRONG | At least 3 green flags, none opposing, and the value gates passed. |
| SUPPORTED | Every family that could vote agrees (at least 2), none opposing, and the value gates passed. Used only to fill the 39-acca. (Live from 2026-10-15.2: at least 2 groups agree, none opposes, undecided groups allowed; it is a normal eligible tier, ranked below STRONG, §23.10 D2.) |
| Veto (DATA_DISAGREEMENT) | If our probability is more than 15 points away from the market's, the data is treated as unreliable and the bet is refused. |
| Verifier | The second, independently written engine that re-checks every pick before delivery. |
| xG | Expected goals from shot quality. Real xG counts as its own family. |

---

## §16 Amendments for METHOD_VERSION 2026-10-11.1 (owner-approved 2026-10-11, audit `docs/audit/2026-10-11_fable_engine_audit.md`)

These rules apply to the **normative** profile and override earlier sections where they conflict. The **reference** profile keeps the 2026-10-09 behaviour (switches in `P.reference_profile`), so the 10-09 reproduction stays exact. Both engines MUST implement §16 independently from this text. Notation as before: `p` combined probability, `fair` de-vigged fair, `Q` push probability, `o` decimal odds.

### 16.1 Reserve teams (proposal #3)
A fixture is non-senior when either team name matches `P.senior.non_senior_team_pattern` (case-insensitive), which now also covers "Jong …", "… 2", "… U-21/U-23", "… Am/Amateur".

### 16.2 Context is display-only (proposal #2)
Families listed in `P.evidence_groups.display_only_families` are still computed and reported but never count as green, opposing or applicable, and never enter the combined `p`.

### 16.3 Evidence groups (proposal #7)
Votes are counted per group in `P.evidence_groups.groups` (SeasonTable = {Season, Table}; Recent5; H2H; xG = {xG(real)}).
- A group is **applicable** for a candidate when at least one member family is applicable.
- **GREEN** iff every applicable member is green (§7.1 margins unchanged); **OPPOSING** iff any applicable member is opposing; otherwise NEUTRAL.
- **STRONG** = 0 opposing groups AND (green groups ≥ `strong_min_groups` (3) OR (green groups ≥ `strong_alt_min_groups` (2) AND every applicable group is green)), plus all §7.3 value gates and the §16.6 EV gate.
- **SUPPORTED** = ≥ `supported_min_applicable` applicable groups, all green, 0 opposing (39-acca filler only, unchanged role).
- Rank key §9.3: replace `|green|` and share by green-group count and green-group share.
- With the 2-group alternative, SUPPORTED is rarely reachable; that is accepted. Corners (≤ 2 groups) may reach STRONG via the alternative rule (supersedes §13.4 g) but stay out of the Bankers slip.
- `EV_NEGATIVE` is recorded as the last `why_rejected` entry of the closest candidate; the NO BET reason stays one of the §8.3 five. Report family-level votes as before for transparency.

### 16.4 Logit recalibration replaces per-type offsets (proposal #8)
For each market class k in `P.recalibration.classes` (the §3.10 class of the candidate; H = half-time/2nd-half markets, C = corners):
`logit p' = a_k + b_k · logit(clip(p_raw))`, with `clip` to `P.recalibration.p_clip` and `b_k` clamped to `b_clamp`.
- Applied to every family probability AND the combined probability (flags compare recalibrated family p to fair, as before).
- **Symmetric fit (coherence, 2026-10-11 orchestrator decision):** `a_k ≡ 0`. Every observation is paired with its complement (`−x, −y`), so the fit passes through the origin and `p'(A) + p'(not A) = 1` holds exactly (an intercept made Over L + Under L ≈ 1.031 on 10-09).
- **Interim source "slate"**: `b_k = Σ x·y / Σ x²` with `x = logit(p_raw combined)`, `y = logit(fair)` over all scored, non-restricted candidates of class k on the slate (n ≥ `slate_min_n`; otherwise b=1), clamped to `b_clamp`.
- **Source "outcomes"**: when `method_state.json` has a fit for class k with n ≥ `outcomes_min_n`, use its `b_k` (logistic regression of settled 0/1 outcome on `logit p_raw` with no intercept, each row paired with its complement `(−x, 1−y)`); `a_k` stays 0. Pushes and voids are excluded from fitting.
- **Class H** = every market read from the half grids (Win Either Half, Both Halves Under 1.5, 2nd-half 1X2/DC/DNB). The §6.5 rule "types with n < 15 are not selectable" still applies; only the offsets are removed. Family votes use unrounded recalibrated p.
- The per-market-type offsets of §6.5 are not applied in the normative profile. (H, ρ, S) calibration §6.3 is unchanged.
- Stamp `(a_k, b_k, source, n)` per class into the output.

### 16.5 Shin de-vig (proposal #10)
`fair` uses Shin's method (`P.devig.method = "shin"`): for a book with implied probabilities π_i = 1/o_i and Σπ = B, solve for z ∈ [0,1) such that Σ fair_i = 1 where
`fair_i = (sqrt(z² + 4(1−z)·π_i²/B) − z) / (2(1−z))`
(bisection on z to `z_tol`). Two-way and n-way books use the same formula. DC and 2H-DC: `fair(DC xy) = fair_x + fair_y` from the Shin-de-vigged 1X2 (or 2H 1X2) book of the same fixture when offered; otherwise the §5.3 sum-2 rule. AH rungs: two-way Shin per rung. Goal Bounds equivalence §5.5 unchanged. Keep the proportional value as `fair_prop` (display only).

### 16.6 EV gate with Benter gate probability (proposals #1 and #9)
Gate probability `c` (owner waived §1.4 for this use only; never used for flags or ranking):
`c = p^α · f^β / (p^α · f^β + (1−p)^α · (1−f)^β)` with `f = fair` (Shin), `p` the conditional (no-push) combined probability, `(α, β)` from `method_state.json` when fitted with n ≥ `P.benter.outcomes_min_n`, else `(alpha_default, beta_default)` = (0.5, 0.5).
EV gate: `EV_gate = c·(1−Q)·o + Q − 1 ≥ P.gates.ev_min` (0.0) at the odds of the booked outcome (`book_as.odds`). Failing candidates are not selectable (closest_candidate reason `EV_NEGATIVE`). EV (display) keeps using `p`. Report both `ev` and `ev_gate`, and `c`.

### 16.7 Coherent half-time / full-time model (proposal #11)
For each family, build first-half grid F(λ·sh) and second-half grid S(λ·(1−sh)) (each Dixon-Coles adjusted with the calibrated ρ, as §4.2), then define the full-time grid as their convolution `G(i,j) = Σ F(a,b)·S(i−a, j−b)`. Every full-time and half market (1X2, DC, DNB, AH, O/U, BTTS, team totals, Goal Bounds, Win Either Half, Both Halves, 2H markets) reads this one joint distribution. The §6.3 calibration grid search uses this G.

### 16.8 H2H name matching and auto-drop (proposal #12)
Orientation of a past meeting: first exact match of the normalised full names; token matching only when a token belongs to exactly one of the two teams (tokens shared by both names are ignored, not disqualifying). If `method_state.json` reports H2H `brier_skill ≤ P.h2h.drop_if_brier_skill_le` with n ≥ `P.h2h.skill_min_n`, H2H becomes display-only (as §16.2).

### 16.9 Learned state file
`contract/method_state.json` (written nightly by `tools/settlement`, never by the engines): `{version, fitted_at, n_by_class, recalibration: {k: {a, b, n}}, benter: {alpha, beta, n}, h2h: {brier_skill, n}}`. Missing file or fields → interim behaviour. Both engines stamp the file's sha256 (or `null`) in the output; the verifier treats a sha mismatch like a METHOD_VERSION mismatch (§11.4).

### 16.10 Data capture for learning (proposal #4)
Nightly, settlement records for **every analysed fixture** (not only picks): final and half-time score, the last pre-kickoff odds seen for every scored candidate's booked outcome ("closing odds"), `p_raw` per family, combined p, fair (Shin and proportional), c, and the candidate's class. This feeds §16.4/§16.6/§16.8 fits and CLV.

### 16.11 Report honesty (proposal #5) and live re-check (proposal #6)
- Report: per slip, P(win) = Π leg probability under the model (`p`) and under the market (`fair`), and expected return under both; EV column on the main table; red badge when `ev_gate < 0`; Bankers renamed **"Shortest-priced, all sources agree"** (key BANKERS unchanged in data).
- *Superseded live by §23.8 (2026-10-15.1): the live-value re-check below is not run on directive legs.* Booking (§10.7 addition): at the live price, recompute Shin fair from the live two-way/n-way book of the leg's market, edge = p − fair_live and EV_gate at live odds; drop with reason `LIVE_VALUE_GONE` when edge < `P.gates.edge_min` or EV_gate < `P.gates.ev_min`, then refill.

---

## §17 Amendments for METHOD_VERSION 2026-10-12.1 (owner-approved 2026-10-11 after the settlement probe, `docs/audit/2026-10-11_probe_report.md`)

Evidence: over 305 finished fixtures on two days the model's weight beyond the market price was −0.01 (95% CI −0.35…+0.28); picks realised 49.6% against 59.9% promised; Asian Handicap plus-line sides were over-rated by 3.6 pts; recalibration shrank toward 0.5, not toward the market. Applies to the **normative** profile only (reference profile unchanged; `P.reference_profile` switches `shrink_to_market: false`, `ah_class: false`).

### 17.1 Two probabilities per candidate
- **Vote probability** `p_vote` (families and combined): exactly the §16.4 recalibrated probabilities. Flags (§7.1), green/opposing groups (§16.3), the veto `|p_vote − fair| > gates.veto_abs_gap` (§7.3) and the rank key (§9.3) use `p_vote` only. The owner's rule "rank by most green flags" is unchanged.
- **Value probability** `p_val` = the combined probability shrunk toward the market:
  `logit(p_val) = logit(fair) + w_k · ( logit(p_raw_combined) − logit(fair) )`,
  where `p_raw_combined` is the §16.4 pre-recalibration combined probability (push markets: the conditional no-push probability and `fair` the matching two-way fair), `k` is the candidate's class and `w_k ∈ [0, 1]` as in §17.2. Both logits use `P.recalibration.p_clip`.
- **Gates that use `p_val`:** edge `p_val − fair ≥ gates.edge_min`; `p_val ≥ gates.p_min`; the Benter gate probability `c` (§16.6, with `p := p_val`); `EV_gate`; stakes; slip leg probabilities; displayed `p`/`edge` in the report's value columns. Report both `p_vote` and `p_val` per pick.
- Because `w_k ≤ 0.15` initially, few candidates will clear the 3-pt edge on `p_val`; days with 0 picks are allowed and are shown as NO BET with closest-candidate reason `EDGE` (existing enum value).

### 17.2 Shrink weight `w_k`
Classes: R, G, H, C (§16.4) **plus class A = every Asian Handicap rung** (AH rungs leave class R/H for A in the value path; their `p_vote` recalibration class is unchanged).
- Interim (no learned state): `w_k = P.shrink.w_cap_default` (0.15); class A: `P.shrink.w_cap_ah` (0.10); class C: `P.shrink.w_cap_default`.
- Learned: `contract/method_state.json` → `shrink[k] = {w, se, n}` where `w` is the maximum-likelihood coefficient of the one-parameter offset model `P(y=1) = σ( logit fair + w·(logit p_raw − logit fair) )` (pushes and voids excluded; each row paired with its complement). When `n ≥ P.shrink.outcomes_min_n`: `w_fit = clamp(w, 0, 1)`; if `w − 1.96·se > 0` then `w_k = w_fit` (cap lifted), else `w_k = min(w_fit, w_cap_k)`.
- Stamp `{k: {w_used, source: interim|outcomes, n}}` in the output (`shrink`), and the method_state sha as in §16.9.

### 17.3 Slips (default booked set)
`P.slips`: BANKERS ≤ 6 legs (unchanged); GOALS and GOALRICH are **not capped** below the booking-code limit (`slips.goals.max_legs` = `slips.goalrich.max_legs` = 39 = `caps.max_picks`, owner decision 2026-10-12). Goal markets (Over/Under Over lines, team-total Overs, Goal Bounds, Both Halves Under 1.5 - No) are also exempt from the per-market-type cap `caps.max_same_market_per_slip` in every slip (`caps.goal_markets_uncapped`). ACCA39 and FULL are still computed and reported, labelled **optional long shot**, and are NOT booked unless the run is started with `ORACLE_BOOK_LONG_SHOTS=on`. Per-slip report values: market-fair chance of winning `Π fair`, model chance `Π p_val`, total odds; no "return if model right" multiples.

### 17.4 Evidence for the rule (report + learning)
Nightly settlement adds hit rate and realised edge by number of green groups (0…4+), by class and by pick type; the report prints them with n and the text "too few" below n = 20. No automatic change to ranking from these numbers.

### 17.5 What stays
Flags, groups, restricted markets, AH pivot, caps, Shin fair, Benter `c` blend, recalibration (§16.4) for votes, all D1-D24 not mentioned above.

---

## §18 Eleven daily booking slips

*Superseded live by §23 (2026-10-15.1).* (METHOD_VERSION 2026-10-12.2; owner-approved 2026-10-12)

Supersedes §10.1-§10.6 and §17.3 for the normative profile: the five old slips (BANKERS, GOALS, GOALRICH, ACCA39, FULL) are replaced by the eleven below. From METHOD_VERSION 2026-10-12.3 a twelfth slip, CORNERS (§20), is added; from 2026-10-13.1 a thirteenth slip, BHU15_NO (§18.6), is added, so **thirteen** daily slips are booked; §18 governs the eleven plus BHU15_NO and §20 the twelfth. All are booked by default (one code each, ≤ `caps.max_picks` = 39 legs). Reference profile unchanged.

### 18.1 Candidate pool and shared rules
- **Pool** = every scored candidate of every analysed fixture (not only the fixture's single pick) with: not restricted (§8.1), `selectable`, kickoff more than `kickoff.analysis_min_minutes` away, `|p_vote − fair| ≤ gates.veto_abs_gap`, and odds within `[gates.odds_min, gates.odds_max]` (1.25 to 3.2), **except slips 3, 10 and 11**, whose lower odds bound is `slips10.low_odds_floor` (1.01).
- **Gate %** `g = p_vote − fair` (the vote edge, §17.1). A leg *passes the gate* when `g ≥ gates.edge_min` (0.03), except slip 8 (LONGSHOTS), which requires `g ≥ slips.longshots.g_min` (0.05). No EV gate and no Benter `c` test apply to slip legs (the §16.6 EV gate still applies to single picks and stakes). Slips 3, 9, 10 and 11 require only `g ≥ 0`.
- **One leg per fixture per slip.** Within a slip, if several candidates of one fixture qualify, the one ranked first by that slip's rank key is used. Fixtures may appear in several slips.
- **Leg cap** `caps.max_picks` (39) per slip, and `caps.max_same_market_per_slip` (12) legs of one cap type per slip (§9.4) except slips 3, 10 and 11 and the AH slip (4) (single-market-family by definition; owner 2026-10-12: the AH slip fills up to 39), **all goal markets** (owner 2026-10-12: "do not cap goals markets", `caps.goal_markets_uncapped`), and the market Double Chance "Home or Away" (full time), which is exempt in every slip. **Exempt legs are outside the count:** they neither are blocked by nor use up the 12 of any cap type they share (e.g. "Home or Away" legs do not consume the full-time Double Chance budget of "Home or Draw" / "Draw or Away" legs). Cap walk: walk the ranked list, skip a non-exempt leg whose type already holds 12, stop at 39 legs. Fewer legs (or none) when fewer qualify; a slip with 0 legs gets no code. No-fill enforcement (WP2): builders return qualifying legs only and never backfill from any pool, a short or empty slip (especially ELITE) is a valid outcome and renders "no qualifying legs".
- **Common tie-break chain** `T` (used where a slip says "then T"): green-group count ↓, odds ↑, league priority (goal-rich tier A before B before none, senior before thin) ↓, `g` ↓, `ev` ↓ (display EV, `p_val·odds − 1`), tier (STRONG before SUPPORTED) ↓, then eventId ↑ for determinism.
- **Goal-rich** = §9.5 (tier A by leagueId, or tier B by slate mean).
- **Goal markets** = Over/Under *Over* lines and Home/Away team-total *Over* lines (the Under side is restricted).

### 18.2 The eleven slips (key, rule, rank)
1. **ELITE** ("Elite Gate"): every applicable evidence group green, 0 opposing, ≥ 2 applicable groups, `p_vote ≥ 0.70`, `g ≥ 0.05`, odds ≤ 1.65. WP8: goals legs must also pass the WP3 consistency screen (`goals_consistency_ok`; non-goals legs unaffected) and cup fixtures are excluded (`labels.cup` → `CUP_FIXTURE`). Rank: odds ↑, then `g` ↓, then T.
2. **GOALS_RICH**: goal markets in goal-rich fixtures with Over line ∈ {2.5, 3.0, 3.5} (full-time total) or team-total Over (Home/Away, any offered line); gate passes. Rank: T.
3. **OVER15**: goal-rich fixtures only; markets Over 1.5 (FT, `ou_o15`) and Asian Over 2.0 (FT, `ou_o2`) only (`P.slips.over15.markets`); odds in [`P.slips.over15.floor`, `P.slips.over15.ceiling`] (1.20 to 1.50); Both Halves Under 1.5 - No stays out (own slip §18.6); `g ≥ P.slips.over15.g_min` (0). Rank: T. At most 39 legs, never padded.
4. **AH**: Asian Handicap rungs (any line, both sides, §8.2 ladder); gate passes. Rank: `g` ↓, odds ↑.
5. **INSURANCE**: markets 2nd-Half Double Chance, 2nd-Half DNB, 2nd-Half 1X2 (Draw), Both Halves Under 1.5 - No, "Home/Away/Draw or Over N" (Yes side), Double Chance, Draw No Bet, 1X2; gate passes. Rank: odds ↑, then `g` ↓.
6. **MORNING**: kickoff ≥ 10:00 UTC and < 14:00 UTC; any non-restricted market; gate passes. Rank: `g` ↓, then T.
7. **EVENING**: kickoff ≥ 14:00 UTC; any non-restricted market; gate passes. Rank: `g` ↓, then T.
8. **LONGSHOTS**: odds in [`slips.longshots.odds_min`, `slips.longshots.odds_max`] (1.60 to 2.60); `g ≥ slips.longshots.g_min` (0.05); fixture DQ ≥ `slips.longshots.dq_min` (0.70). Refused legs carry `LONG_ODDS` / `LONG_EDGE` / `LONG_DQ`. Rank: `g` ↓, then T.
9. **RANDOM**: `g ≥ 0`. Weighted random choice, one leg per fixture, ≤ 39 legs. Weight `w = fair · (1 + green_group_share)` (favourites and bookmaker agreement weigh more). Deterministic draw: for each candidate `u = int(sha256(f"{date}|{eventId}|{type_key}").hexdigest()[:13], 16) / 16**13` (clip to [1e-12, 1−1e-12]); key `= ln(u)/w`; per fixture keep the candidate with the largest key; take the 39 fixtures with the largest keys.
10. **GOALS_FAV**: fixtures where the favourite's expected goals `λ_fav > 2.0` or the total expected goals `λ_h + λ_a > 2.5` (λ = mean of the applicable families' calibrated λ; favourite = the side with the larger λ); markets Over 1.5 (FT, `ou_o15`) and Asian Over 2.0 (FT, `ou_o2`) at odds in [1.01, 1.20) (the legs displaced from OVER15) plus Total Over 0.5 (`ou_o05`) and the favourite's Home/Away Over 0.5 (`tth_o05`/`tta_o05`) at odds `< 1.20` (`P.slips.goals_fav.markets`); odds ≥ 1.01 and `< P.slips.goals_fav.odds_max_exclusive` (1.20); `g ≥ 0`. Rank: T.

11. **DC12** ("12 Double Chance Home or Away"): full-time Double Chance "Home or Away" candidates with odds `> 1.01` (and `≤ gates.odds_max`), `g ≥ 0`, that pass the §18.5 draw-risk screen. Rank: market fair draw probability ↑ (lowest draw chance first), then T. ≤ 39 legs. **No per-market-type cap** applies to this market in any slip (§18.1 cap exemption), only the 39-leg limit.

### 18.3 Booking rules specific to slips 3, 10 and 11
`booking.odds_min` (1.25) does not apply to slips OVER15, GOALS_FAV (floor 1.01) and DC12 (floor `dc12.odds_min_exclusive`, 1.01); the live checks still drop a leg whose live price fell below `booking.reprice_min_ratio` × stale or that kicks off in < 10 min. The §16.11 live *value* re-check for every slip uses that slip's own gate (`p_vote − fair_live ≥` the slip's gate; none for slips 3, 9, 10 beyond `≥ 0`, and `g ≥ dc12.g_min` for slip 11), not the EV gate.

### 18.4 Output and settlement
`method_<date>.json.slips` has the eleven keys above (plus `CORNERS`, §20, and `BHU15_NO`, §18.6); `slips_meta[KIND]` = {`max_legs`, `legs`, `fair_joint` (Π fair), `p_joint` (Π p_val), `total_odds`, `description`}. Settlement settles all eleven slips, and the nightly table "slip → n days, hit rate, average legs, market-fair joint chance" lets the owner see which slips earn their place.

### 18.5 Draw-risk screen for Double Chance "Home or Away" (DC12) and its evidence group
Computed for every full-time DC12 candidate (not 2nd-half). Each check is **evaluable** only when its data exists, and then returns pass/fail:
- **C1 draw odds:** the 1X2 Draw price of the fixture `≥ P.dc12.draw_odds_min` (3.60) (market draw probability ≤ 1/3.6).
- **C2 high scoring:** total expected goals `λ_h + λ_a > P.dc12.total_lambda_min` (2.5) (mean of the applicable families' calibrated λ), or the market's fair Over 2.5 probability ≥ 0.50.
- **C3 H2H draws:** among the last `P.dc12.h2h_last_n` (5) meetings within the H2H window (§3.6; needs ≥ `families.h2h_min_meetings` meetings), draws ≤ `P.dc12.h2h_draws_max` (1).
- **C4 recent draws:** each team's draws in its last `families.recent_n` (5) matches ≤ `P.dc12.recent_draws_max` (2; owner 2026-10-14: relaxed from 1 so the slip can fill) (needs ≥ `minimums.recent_records_min` records).
- **C5 clear favourite:** `max(fair_home, fair_away) ≥ P.dc12.favourite_fair_min` (0.50), using the 1X2 Shin fair.
- **C6 recent goal volume:** mean per-game total goals (`gf + ga`) pooled across both teams' last-`families.recent_n` (5) samples (rows missing scores excluded from the mean but counted for evaluability; needs ≥ `minimums.recent_records_min` (4) rows each; na when rows are short or no scored rows) `≥ P.dc12.recent_goals_min` (2.5). Form-based counterpart of C2's model/market goal expectancy.
- **C7 shootout profile:** each side scored (`gf > 0`) in ≥ 3 AND conceded (`ga > 0`) in ≥ 3 of its recent sample (same row-count evaluability as C6; 3-of-5, unparameterised; scoreless rows count as not-scored, i.e. fail, not na), both teams play games with goals at both ends, the shape that beats a draw.
- **C8 combined no-draw:** home recent draws plus away recent draws (`gf == ga`, same samples as C6) `≤ P.dc12.combined_draws_max` (2) AND draws in the last-`h2h_last_n` (5) H2H meetings ≤ `P.dc12.h2h_draws_max` (1; owner 2026-10-14: relaxed from zero, matching C3's bar). Each half is independently evaluable, the recent half needs ≥ `minimums.recent_records_min` (4) rows/side, the H2H half needs the H2H sample (≥ `families.h2h_min_meetings` (3) meetings); na only when neither half is evaluable, else fail if any evaluable half fails.
- **C9 competitive odds:** the 1X2 Shin fair draw probability `≤ P.dc12.draw_fair_max` (0.28) AND `max(fair_home, fair_away) ≤ P.dc12.fav_fair_max` (0.62), same Shin fair as C5. With C5 the favourite's fair is bracketed to [0.50, 0.62]: a mild favourite at a drawable price, a steamroller's DC12 price is too short to carry edge, so the screen refuses it.
The screen **passes** when no evaluable check fails and at least `P.dc12.min_evaluable` (3) checks are evaluable. Report `{checks: {C1..C9: pass|fail|na}, score, evaluable, passed, fair_draw, draw_odds, lambda_total, fair_over25}` on the candidate (`dc12_screen`). Engines SHOULD also report `recent_goals_combined` (the C6 mean), `recent_draws: [home, away]` (the C8 per-team counts) and `h2h_draws` (the C8 H2H count) for the report card, which shows them when present.
**Evidence group "Draw"** (applicable only to DC12 candidates): GREEN iff the screen passes, OPPOSING iff any evaluable check among C1-C4 or C8 fails, else NEUTRAL (a C5/C6/C7/C9-only failure still fails the screen but votes neutral); it counts in the §16.3 group tallies for DC12 candidates only.
**Rank and fill:** the DC12 slip draws candidates from the all-day pool (no kickoff window). Rank: market fair draw probability ascending (lowest draw chance first), then T (§18.1). The slip fills to at most 39 legs in that order; 39 is a maximum, never a quota.
Motivation / cup-knockout / relegation / dead-rubber context is **not** modelled in this version (no match-stage data); noted as future work.

### 18.6 Thirteenth slip BHU15_NO (METHOD_VERSION 2026-10-13.1; owner-approved WP1)

**BHU15_NO** ("Both Halves Under 1.5 - No"): `Both Halves Under 1.5 / No` candidates (`bhu15_no`, §4.8 row 9) with gate `g = p_vote − fair ≥ P.slips.bhu15_no.g_min` (0.03). Rank: T (§18.1). ≤ `P.slips.bhu15_no.max_legs` (39) legs; the §18.1 one-leg-per-fixture and cap-walk rules apply. The slip key is `BHU15_NO` (the thirteenth entry of `P.slips.kinds`, after `CORNERS`). Output and settlement follow §18.4 with the `BHU15_NO` key.

---

## §19 Selection-bias corrections

*Superseded live by §23 (2026-10-15.1) for §19.2, §19.5, §19.6 and §19.9 (the within-fixture and cross-fixture keys become the §23.4 key `R`; the goal-rich low floor and the banker overlay are removed). §19.1, §19.3, §19.4, §19.7 and §19.8 remain live.* (METHOD_VERSION 2026-10-12.2; owner-approved 2026-10-12 after the audit `docs/audit/2026-10-12_engine_report_audit.md`)

Normative profile only. The reference profile keeps its 2026-10-09 behaviour (switches `reference_profile.identity_votes`, `ev_gate_picks`, `strength_gap`, `odds_floor_goalrich_over`, `km_lowest_odds`, `kf_market_chance` all false-valued as in the params). Evidence: the §16.4 recalibration pulled every vote toward 50% (b ≈ 0.66 on 10-11) while the market price was untouched, so long-odds sides looked like value and short-odds sides like over-priced; 53% of picks were at odds ≥ 2.0 and Over 1.5 failed 135 of 140 times.

### 19.1 Votes use the model's own probabilities (audit proposal 1)
Interim source for the §16.4 recalibration is **identity**: `b_k = 1`, `a_k = 0` for every class until `method_state.json` holds an outcomes fit with n ≥ `P.recalibration.outcomes_min_n` for that class (then the fitted `b_k`, clamped to `b_clamp`, applies as in §16.4). `p_vote` (§17.1) is therefore the model's probability after the (H, ρ, S, κ) slate calibration (§6.3, §19.4) with no logit pull. Everything else in §16.4 (symmetric, p_clip, stamping) is unchanged; stamp source `"identity"`. The §17 shrink to market for `p_val` is unchanged.

### 19.2 Within-fixture choice: flags, goal preference, lowest odds (audit proposals 2 and 11)
Replace `K_m` (§8.2) in the normative profile by
`K_m(c) = (|grn|, gp, −odds, |grn|/|app|, edge_vote, p_vote)`, compared descending, ties by canonical order (§4.8, earlier wins), where `gp = 1` when the fixture is goal-rich (§9.5) and `c` is a goal market (§18.1) and `gp = 0` otherwise; `−odds` means the lowest decimal odds ranks first; `edge_vote = p_vote − fair`. The closest candidate (§8.3), the pivot choices (§8.2 step 3), Goals/Goal-rich slips (when a per-fixture choice is needed) and every other use of `K_m` use this key.

### 19.3 EV gate off for picks (audit proposal 3)
`P.benter.ev_gate_picks = false` in the normative profile: the §16.6 EV gate (`EV_gate ≥ ev_min`) is **not** a pass/fail test for single picks or slips; `c` and `ev_gate` are still computed and displayed, and `EV_NEGATIVE` is dropped from `why_rejected` and the NO BET census. The gate stays mandatory for **staking** (`tools/staking/plan.py` already requires `ev_gate ≥ ev_min`); it also stays the live re-price value test for staked singles only. When a Benter fit with n ≥ `P.benter.outcomes_min_n` exists in `method_state.json`, set `ev_gate_picks` true again (a params change, version bump).

### 19.4 Strength-gap factor κ (audit proposal 8)
The goal model compresses the gap between the teams, so favourites look too weak and underdog "+" lines too strong (plus-line sides rated 4.6 pts high, won 5.5 pts below the market). Normative profile, after each family's (λ_h, λ_a) is built (§3) and before the score grid: `T = λ_h + λ_a`, `r = ln(λ_h / λ_a)`, `r' = κ·r`, `λ_h' = T / (1 + e^(−r'))`, `λ_a' = T − λ_h'` (total goals unchanged, only the split widens; κ = 1 is the identity). κ is a slate constant:
1. Fit (H, ρ, S) per §6.3 with κ = 1.
2. For each κ in `P.calibration.kappa_grid` (ascending, default 1.00, 1.05, …, 1.50), build the combined model P(Home) and P(Away) for every fixture that has a 1X2 book and compute `D_model(κ) = mean_f |P_model(Home) − P_model(Away)|`; `D_mkt = mean_f |fair_Home − fair_Away|` (Shin fair, §16.5). Choose κ minimising `|D_model(κ) − D_mkt|`, strict `<` so the **first** minimum wins.
3. Refit (H, ρ, S) once more with that κ (same grids, same order). Stamp `{H, rho, S, kappa}`.
Fewer than `P.calibration.kappa_min_n` (15) fixtures with a 1X2 book: κ = 1. Reference profile: κ ≡ 1.

### 19.5 Over 1.5 / Over 0.5 odds floor in goal-rich fixtures (audit proposal 10)
For the single-pick candidate pool (§2/§7 odds window) the lower odds bound is `P.gates.odds_min_goalrich_over` (1.10) instead of `gates.odds_min` (1.25) for the full-time total Over 1.5, and total / home / away Over 0.5, in goal-rich fixtures only. All other markets and fixtures keep 1.25. Booking (§16.11/§18.3): such a leg is not dropped by `booking.odds_min` while live odds ≥ the same 1.10 floor. The edge gate (`g ≥ gates.edge_min`) still applies.

### 19.6 Cross-fixture rank key (audit proposal 4)
Normative `K_f = (|grn|, |grn|/|app|, priority, fair, edge_vote, p_vote, DQ)`, all descending: after flags, agreement share and priority, the **market's chance** (`fair`, higher first) ranks ahead of edge. Edge remains a filter, never the lead ranker. Slips with their own rank keys (§18.2) are unaffected except through ties (T chain unchanged).

### 19.7 Pick edge and probability floor use the vote probability (owner decision 2026-10-12)
The shrunk value probability made the single board nearly empty (0 picks on 10-09, 1 on 10-11 with w ≤ 0.15). In the normative profile the single-pick gates use `p_vote` (the model's own probability, §19.1), like the slips: **edge gate** `p_vote − fair ≥ gates.edge_min` and **probability floor** `p_vote ≥ gates.p_min`; the veto already uses `p_vote`. `p_val` (§17.1) is retained for the Benter `c` / `ev_gate` display pair and the report's "trust in our numbers" line; the reported `edge` of a pick is `p_vote − fair` and `edge_val = p_val − fair` is shown separately. `P.gates.pick_edge_on = "p_vote"`; reference profile `pick_edge_on_vote: false` keeps its behaviour (reference profile has no shrink at all). Stakes do **not** read `p_val` any more: since 2026-10-16.1 (§23.11 D1) they read the pick-gate probability `p_gate` and its EV (§19.8).

### 19.8 Zero stake when the pick-gate EV is negative (METHOD_VERSION 2026-10-12.4; amended 2026-10-16.1, §23.11 D1)
A pick whose **pick-gate EV**, `EV_gate` on the calibrated `c` before 2026-10-16.1, now `ev_pick` = the EV of the probability the pick gate actually used (`p_gate`, §19.7/§23.10 D3), at the booked odds, is below `P.gates.ev_min` (0.0) **stays on the board and in every slip** but its stake is 0 (`stakePct` = 0), whatever its track (Banker flat, pivot 0.25%, Value half-Kelly). Picks with that EV ≥ `ev_min` keep the existing stake rule unchanged, and the Value half-Kelly runs on the same `p_gate`, so the zero test and the Kelly never read two different probabilities. Picks with no `ev_pick` / `EV_gate` (reference profile: no Benter gate) are unchanged, so the 2026-10-09 reproduction is exact. Evidence: on the 2026-10-12 board 6 of 39 rows carried a stake (0.20%-0.25%) with `EV_gate` −0.013…−0.073; on the whole 2026-10-15 board every leg passed the gate on `p_vote` but had `EV_gate` (on the interim-shrunk `c`) below zero, so all 34 stakes displayed as 0. The verifier does not re-derive stakes (§11) but re-derives `p_gate` arithmetic (`P_GATE_ARITH`); `tools/staking/plan.py` applies the same test on the same values.

`benter.ev_gate_source` controls which probability that is: `"auto"` (live) reads `p_vote` until `method_state.json` carries a fitted Benter calibration (`source == "outcomes"`, n ≥ `benter.outcomes_min_n` 1500) **and** `benter.ev_gate_flip_approved` is true (§23.11 D2), then `c`; `"p_vote"` and `"c"` pin it. The chosen source is stamped on every pick as `ev_gate_source` and echoed in `census.ev_gate_source_used`.

### 19.9 Banker overlay and AH tripwire note (METHOD_VERSION 2026-10-13.1; WP1)
- **Banker overlay.** A single pick carrying the Banker track additionally reports the overlay gates `p_vote ≥ P.gates.banker_p_min` (0.80) with booked odds in [`P.gates.banker_odds_min`, `P.gates.banker_odds_max`] (1.25 to 1.65). The overlay is display only: it never promotes, demotes or drops a pick or slip leg.
- **AH tripwire note.** When a fixture's best-supported market is restricted (§8.2) and the pivot AH rung is taken, the record carries the tripwire note `ah_tripwire: true` with the pivot step (a/b/c/d) for report and settlement review. The tripwire never changes the pivot choice.

---

## §20 Corners Only slip (METHOD_VERSION 2026-10-12.3; owner request 2026-10-12)

Owner request: "Corners Only: all corners rich fixtures with green flags including Home O/U, Away O/U, Total Corners O/U - depending on which has the most green flags. Consider total Corner's Over 6.5 too." Normative profile only; the reference profile has no CORNERS slip (`P.reference_profile.corners_slip` = false, so the 10-09 reproduction stays exact). Every constant below is under `P.corners.slip` unless another path is given. The slip key is `CORNERS` (the twelfth entry of `P.reference_profile.slips.kinds`; superseded live by the seven-slip key `CORNERS_OVER`, §23.5).

### 20.1 Fixture set
Every **analysed** fixture (passed §2.3 kickoff exclusion and §2.4 hard minimums, not banned), the same fixture set as the §18.1 pool. Corner candidates are scored per fixture independently of that fixture's single pick and of the §4.8 universe (the §4.6 `cor75` row is unchanged).

### 20.2 Corner data groups
`clamp(x) = min(hi, max(lo, x))` with `[lo, hi] = P.corners.lambda_clamp` ([1.5, 12]). "Missing" is the §2.1 rule. Each group `k` yields per-team expected corners `(λH_k, λA_k)` and `λT_k = λH_k + λA_k`.

| Group (§16.3 name) | Data | Applicable iff | λH_k / λA_k | weight w_k |
|---|---|---|---|---|
| `Recent5` | `stats.recentCorners.{home,away}` (corners won, last ≤ 5) and `stats.recentCornersAgainst.{home,away}` (corners conceded, same matches) | all four values non-missing **and** `stats.recentGoals.home.n ≥ min_samples` **and** `stats.recentGoals.away.n ≥ min_samples` | `λH = clamp((recentCorners.home + recentCornersAgainst.away)/2)`, `λA = clamp((recentCorners.away + recentCornersAgainst.home)/2)` | `P.families.recent_weight` (0.7) |
| `SeasonTable` | `stats.possessionValue.{home,away}.corners_avg` (season corners won per game) | both non-missing **and** `min(stats.possessionValue.{home,away}.matches) ≥ season_shrink_min_played` (2); the sample falls back to `stats.standings.{home,away}.played` when `matches` is absent | `λH = clamp(EB(corners_avg.home, played.home))`, `λA = clamp(EB(corners_avg.away, played.away))` (see the shrink note below; the shrink target is the league `corners_avg / 2`, fallback 4.75) | `season_weight` (1.0), scaled to `season_weight · min(played) / min_samples` when thin |
| `H2H`, `xG` |, | never: the sidecar carries no corner counts per meeting and no corner xG |, |, |

Sample sizes: the sidecar has no corner-specific match count. `recentGoals.<side>.n` counts the matches of the same last-5 document the corner averages are read from (scraper `stats_team_lastxextended`), and `standings.played` is the season sample of `corners_avg`; `min_samples` = 5. A group whose data or sample is short **does not vote** (it is not applicable, never "opposing"); the one exception since 2026-10-16.1 (§23.11 D3) is a season table of 2 to 4 games, which votes shrunk and down-weighted (see below) instead of being dropped.

**Season table shrink (2026-10-16.1, §23.11 D3).** With `n = min(played.home, played.away)`: at `n ≥ min_samples` the group keeps its raw averages at full `season_weight` and `record.corners.groups.SeasonTable.shrunk` is false; for `season_shrink_min_played` (2) `≤ n < min_samples` (5) the season table still votes, but each side is shrunk toward the per-team league mean `mu = CORNER_MU / 2` (4.75) by `EB(x, p) = (p·x + K·mu)/(p + K)` with `K = 4` (the engine's `SMALL_SAMPLE_K`, `directive_model.shrink`), the group weight is scaled to `season_weight · n / min_samples`, and `shrunk` is true; below `season_shrink_min_played` the group still does not vote. `CORNER_MU` = 9.5 is the league-average total-corner prior (`oracle_indep_model.CORNER_MU`); the verifier mirrors both constants (`slips20.CORNER_MU`, `slips20.SMALL_SAMPLE_K`).

### 20.3 Eligibility ("corners rich")
`E = (Σ_{k applicable} λT_k) / |applicable|` (unweighted mean). A fixture is **eligible** iff `|applicable| ≥ min_groups` (2) and `E ≥ rich_min_total` (10.0). Otherwise `record.corners.reason` is the first that applies: `no corner data` (0 groups), `corner data incomplete` (1 group), `not corners rich`. An eligible fixture with no priced candidate (§20.4) gets `no corner market`.

### 20.4 Candidate set (Over only)
*Line lists superseded live by §23.1 (2026-10-15.1): live lines are `P.corners.slip.total_lines` [5.5 … 12.5] and `P.corners.slip.team_lines` [1.5 … 6.5]; the order of this section (total ascending, home ascending, away ascending) is the live corner canonical order.*
In this canonical order (the final within-fixture tie-break):
1. for each `L` in `total_lines` ascending ([6.5, 7.5, 8.5, 9.5]): market `Corners - Over/Under`, specifier `total=` + `%g`(L), selection `Over L`, partner `Under L`, subject T, `market_id = "cor_t_o" + digits(L)`;
2. for each `L` in `team_lines` ascending ([2.5, 3.5, 4.5]): `Home Team Total Corners`, `total=L`, `Over L` / `Under L`, subject H, `market_id = "cor_h_o" + digits(L)`;
3. the same lines for `Away Team Total Corners`, subject A, `market_id = "cor_a_o" + digits(L)`.

`digits(L)` = `%g`(L) with the dot removed (6.5 → `65`). A row is a candidate only when both the Over and the Under outcome of that `(name, specifier)` are priced (§2.1 lookup, last occurrence wins). **Corner Under is never a candidate** (§1.5, §8.1: it never ships and the booking mapper does not bind it). `type_key = name + " Over " + %g(L)`; `cap_type = name + "|total=" + %g(L)`; `book_as = {market_name: name, specifier: "total=" + %g(L), selection_desc: "Over " + %g(L), odds: o_over}`.

### 20.5 Probabilities and fair
- *Superseded live by §23.6 (2026-10-15.1): the live distribution is negative binomial when `P.corners.slip.distribution` = `negbin`; the Poisson text below is the `poisson` setting.*
- **Distribution: Poisson.** For group `k` and subject `s ∈ {T, H, A}`: `p_k = 1 − Σ_{c=0}^{⌊L⌋} e^{−λ} λ^c / c!` with `λ = max(λs_k, 1e-6)`. Justification: (i) it is the §4.6 corner model already shared by both engines; (ii) once team-level means are modelled, match-level count models show dispersion close to 1 and no significant gain from a negative-binomial fit, whereas a negative binomial needs a dispersion parameter that ORACLE has no settled corner data to fit (corner settlement starts with this slip, §16.10); (iii) the book is de-vigged on its own two outcomes, so a shape error moves all lines of one fixture alike rather than the cross-fixture rank. Revisit when ≥ `P.recalibration.outcomes_min_n` settled corner legs exist (class C fit).
- **Combined:** `p_raw = Σ_k w_k·p_k / Σ_k w_k` over applicable groups. No push (half lines only).
- **Vote probabilities** (class C, §16.4 with §19.1): `p_vote_k = recal(p_k, (a_C, b_C))`, `p_vote = recal(p_raw, (a_C, b_C))`, where `(a_C, b_C)` is the slate's class-C recalibration (identity `(0, 1)` until an outcomes fit exists, so `p_vote = clip(p_raw, P.recalibration.p_clip)`).
- **Fair:** two-way de-vig of `(o_over, o_under)` with `P.devig.method` (Shin, §16.5); `fair_prop` = proportional (display).
- **Value probability:** `p_val = shrink_to_market(p_raw, fair, w_C)` (§17.1, class C weight); `ev = p_val·o − 1` (display).
- `g = p_vote − fair`.

### 20.6 Votes
Per applicable group: **green** iff `p_vote_k ≥ fair + P.flags.green_margin` (0.02); **opposing** iff `p_vote_k ≤ fair − P.flags.oppose_margin`; else neutral. Each corner group has a single member, so the group vote equals that member's vote. `green_groups`, `opposing_groups` in table order (Recent5, SeasonTable); `group_share = |green_groups| / |applicable|`.

### 20.7 Leg qualification
A candidate qualifies iff all hold: (a) the fixture is eligible (§20.3); (b) the odds window 1.25 ≤ o ≤ 3.2 (historical; the keys `corners.slip.odds_min` and `gates.odds_max` no longer exist), *Superseded live by §23.2 (2026-10-15.1): clause (b) is dropped, no odds clause*; (c) `|green_groups| ≥ min_green_groups` (2) and `|opposing_groups| ≤ max_opposing` (0), with at most two corner groups this is the §16.3 alternative STRONG rule (every applicable group green), so every leg is labelled `tier = "STRONG"`; (d) `g ≥ g_min` (0.03); (e) `|g| ≤ P.gates.veto_abs_gap` (0.15). Not applied: `p_min`, the EV gate, the Benter `c` test and the §6.5 "n_τ ≥ 15 selectable" rule (identity votes estimate no per-type offset). `why_not` records the first failing letter (`a`…`e`) or null.

### 20.8 One leg per fixture (most green flags)
*Superseded live by §23.6 (2026-10-15.1): the `−odds` (lowest odds) component is replaced by `g`, so live `K_c = (|green_groups|, group_share, g, p_vote)`; the game-state rule below is live as the eligibility flag `game_state_ok`.*
Among a fixture's qualifying candidates choose the maximum of `K_c = (|green_groups|, group_share, −odds, p_vote)` (lexicographic, descending: most green groups, then more agreeing share, then the **lowest odds**, then higher `p_vote`); ties go to the earlier canonical row (§20.4).

**Team-vs-total game-state rule.** A home/away team-total Over ships only when the backed team is not a strong favorite: that team's 1X2 Shin fair (home fair for a home line, away fair for an away line, de-vigged with `P.devig.method`) MUST be below `P.corners.fav_fair_max` (0.60). A strong favorite that leads early parks the bus and kills its own team line, while the match total keeps running through the chasing side. So when the `K_c`-winning candidate is a favorite-backed team line, the fixture ships its qualifying total-line Over at the same line when offered, else the nearest line (ties by `K_c`, canonical first), instead; when no total-line Over qualifies the fixture yields no corner leg (`team_vs_total.reason = GAME_STATE`, reported on the record's corners block). A fixture with no fully-priced 1X2 book is exempt (rule na: the team line stands as before).

### 20.9 Slip ranking and size

*Superseded live by §23 (2026-10-15.1).*
Sort the chosen legs ascending by `(−|green_groups|, −group_share, odds, −g, −p_vote, eventId)` and keep at most `max_legs` (= `P.caps.max_picks`, 39). No per-market-type cap (the slip is one market family). Fewer legs or none when fewer qualify; an empty slip gets no booking code.

### 20.10 Output
- Per analysed record: `corners = {eligible, reason, expected_total (E or null), groups: {Recent5|SeasonTable: {lh, la, lt, w, n_home, n_away}}, candidates: [...]}` (`reason` = null for an eligible fixture with candidates). Each candidate: `market_id, cat (= market name), side ("Over L"), subject, line, type_key, cap_type, market_name, specifier, selection_desc, book_as, odds, fair, fair_prop, p_raw, p_vote, p (= p_val), g, ev, per_group {k: {p_raw, p_vote, vote}}, groups {k: vote}, green_groups, opposing_groups, group_share, qualifies, why_not`.
- `slips["CORNERS"]` legs: `eventId, type_key, market_id, cap_type, tier ("STRONG"), odds, fair, p (p_val), p_vote, g, kickoff_utc, book_as, green_groups, expected_total`.
- `slips_meta["CORNERS"]` = the §18.4 fields (`max_legs, legs, n_legs, fair_joint, p_joint, total_odds, description, book_by_default`).
- `method.corners_slip = true` is stamped when the slip is built.

### 20.11 Self-audit and booking
The in-engine audit traces every CORNERS leg to its record's corner candidate (same `type_key`) and re-derives from the sidecar: the Over price equals `odds` and `book_as.odds`, the two-way fair, `g = p_vote − fair`, the group votes from the stated `per_group.p_vote`, and §20.7; a failing leg is trimmed with check `LEG`, a duplicate fixture or a leg beyond 39 with `CAP`. Booking binds `book_as` verbatim (SportyBet names `Corners - Over/Under`, `Home Team Total Corners`, `Away Team Total Corners`, selection `Over L`); the §18.3 live value re-check uses the slip's own gate (`p_vote − fair_live ≥ g_min`) and `booking.odds_min` (1.25) *(superseded live by §23.8: no live value re-check, no odds floor)*.

### 20.12 Clarifications (no change of behaviour)
- **"Not banned"** (§20.1) means: the fixture is in the analysed set of §2.3/§2.4; there is no separate ban list.
- **`expected_total`** (§20.10) is `E` computed from the groups that have data; it is `null` only when no group has data (one group is enough to report `E`).
- **Non-eligible fixtures** (§20.3) still get scored candidates when at least one group exists; only eligible fixtures can reach the slip.
- **Odds floor path:** historical (`corners.slip.odds_min` = 1.25, equal to the old `gates.odds_min`); both keys were removed and the live profile has no odds floor (§23.2).
- **Recalibration scope:** the class-C fit of §20.5 is fitted on the §20 corner lines. It is the identity `(0, 1)` today, so the choice has no effect until an outcomes fit exists.

---

## §21 PROPOSED signals (METHOD_VERSION 2026-10-13.1; WP1, explicitly non-normative)

This section is **not normative**. It records wording for signals under evaluation. No engine reads this section and no pick, vote, gate, rank or slip may depend on it. The params mirror is `P.proposed.*`, which **engines MUST ignore**.

| Key | Signal wording (proposed) |
|---|---|
| `lineup` | Starting-lineup changes (late team news) |
| `discipline` | Suspensions and accumulated-card discipline state |
| `squad` | Squad rotation / congestion-driven rotation risk |
| `injury` | Injury-room impact beyond the key-player flag (§3.8) |
| `referee` | Referee appointment effects on penalties and cards |
| `weather` | Weather (heat, rain, wind) effects on totals |

Promotion of any row to normative requires a params change with a METHOD_VERSION bump and a fitted outcomes basis (§16.9).

---

## §22 Post-mortem goal fixes (METHOD_VERSION 2026-10-14.1; owner post-mortem 2026-10-13)

Normative profile only; reference profile unchanged. Evidence: settled review of the 10-09 board (BHU 10W-2L, Corners 5W-3L, DC12 1W-1L, OVER15 37W-2L on the wrong mix, Board 31W-8L, Longshots 14W-24L). Losers share one fingerprint: backed-to-score teams that routinely blank, away team-total lottery tickets, away DNBs into home low-blocks, team-corner lines killed by game state, cup-fixture 0 to 0s.

- **§4.10 consistency screen:** team Over 1.5 needs the backed side at 2+ in ≥3 of last 5 at its venue; match Overs need both scored-rates ≥60% and at least one side conceding regularly; season-outruns-recent by >0.8 goals/game vetoes Unders (`SLUMP`). Short data passes through.
- **§4.11 + §8.4 team gates:** away Over 1.5/2.5 needs 3-of-5 aways + edge ≥0.05 + odds ≤2.20 (`AWAY_FORM`); away DNB needs Table agreement + home winless in 3 (`DNB_HOME_FORM`); underdog-side DC legs need edge ≥0.05 (`H2_UNDERDOG`).
- **§18:** OVER15 = Over 1.5 + Asian Over 2.0 at 1.20 to 1.50 only (sub-1.20 legs to GOALS_FAV); LONGSHOTS 1.60 to 2.60 with `g ≥ 0.05` and DQ ≥ 0.70; ELITE adds consistency + cup exclusion; DC12 floor 1.01 with C8 ≤ 2; 39 is a maximum on every slip, never padded.
- **§20.8:** team-total corner Overs ship only for non-favorites (1X2 fair < 0.60), else the total line (`GAME_STATE`).
- **§9.5/cup:** cup fixtures (`senior.cup_pattern`) are ineligible for goal slips; Over 3.5 ships only top-3 home attack vs bottom-3 away defense (`NO_ASYMMETRY` otherwise).

---

## §23 Allowed markets, seven slips, no price gates (METHOD_VERSION 2026-10-15.1; owner request 2026-10-15; amended by §23.10 = 2026-10-15.2)

Normative. Overrides §4.8 (live rows), §4.9 item 2, §4.11 items 2 to 3, §8 (except §8.3 in reduced form), §10, §16.11 live re-check, §18, §19.2, §19.5, §19.6, §19.9, §20.5 distribution, §20.7(b), §20.8 "lowest odds", §20.9 where they conflict. The reference profile (§13.1, `P.reference_profile.*`, `P.reference_profile.seven` = false) is unchanged and keeps the frozen 2026-10-09 replay bit-exact. The live profile is selected by `P.seven` = true. In this section `P.slips` is the seven-slip block; the pre-2026-10-15 slip settings are frozen at `P.reference_profile.slips` and are read by the reference profile only.

### 23.1 Allowed universe

The live profile scores, picks, books and reports ONLY the markets in `P.allowed_markets` (`ids`: 14 goal/BTTS ids; `corner_prefixes`: 3 corner prefixes):

- Match totals: `ou_o15` (Over 1.5), `ou_o2` (Asian Over 2, refund on exactly 2), `ou_o25` (Over 2.5), `ou_o3` (Asian Over 3, refund on exactly 3), `ou_u35` (Under 3.5), `ou_u45` (Under 4.5).
- Team totals: `tth_o05` (Home Over 0.5), `tta_o05` (Away Over 0.5), `tth_o15` (Home Over 1.5), `tta_o15` (Away Over 1.5).
- Side-or-total: `orh25` (Home or Over 2.5), `ora25` (Away or Over 2.5).
- Halves: `bhu15_no` (Both Halves Under 1.5 - No, i.e. at least one half has 2+ goals).
- BTTS: `btts_yes` (GG/NG Yes; wins iff home ≥ 1 and away ≥ 1; priced from `GG/NG`, selection `Yes`, partner `No`; probability = the mass of the coherent full-time grid with both teams ≥ 1 goal, push 0).
- Corners: `cor_t_o{d}` (Total Corners Over L), `cor_h_o{d}` (Home Corners Over L), `cor_a_o{d}` (Away Corners Over L), where `{d}` is `%g`(L) without the dot (6.5 → `65`). Corner lines: `P.corners.slip.total_lines` = [5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5], `P.corners.slip.team_lines` = [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]; a line is a candidate only when both Over and Under are priced.

`P.allowed_markets.goal_ids` (the 13 goal ids, no `btts_yes`), `total_over_ids` (`ou_o15`, `ou_o2`, `ou_o25`, `ou_o3`) and `total_under_ids` (`ou_u35`, `ou_u45`) are the subsets used below.

Removed from the live universe: 1X2, Double Chance, DNB, Win Either Half, 2nd-half markets, AH rungs, Over 0.5, 1st-half Over 0.5, Over 3.5, team Over 2.5/3.5, all restricted rows, the `cor75` single row (superseded by `cor_t_o75`). Goal Bounds twins (A1): match `2-5+` twins Over 1.5, `3-5+` twins Over 2.5, team `1-3+` twins team Over 0.5, team `2-3+` twins team Over 1.5; Asian Over 2 / 3 have no twin; when the twin pays more, book the twin (§5.5 better-price rule). The §6.5 rule "a type with fewer than `P.calibration.debias_min_n` (15) slate candidates is not selectable" still applies to goal ids; corner ids are exempt (as §20.7).

**Canonical candidate order (final tie-break, `canonical_index` of §23.4).** A fixture's candidate list is its goal candidates in the universe order below, followed by its corner candidates in §20.4 order:
1. `ou_o15`, `ou_o2`, `ou_o25`, `ou_o3`, `orh25`, `ora25`, `bhu15_no` (the surviving reference-order rows 1 to 6 and 9 of §4.8);
2. `tth_o15`, `tta_o15` (the surviving §4.8 rows 22 and 25), then `tth_o05`, `tta_o05` (rows 28 to 29);
3. `btts_yes`;
4. `ou_u35`, `ou_u45` (§4.8 rows 34 to 35);
5. corner candidates: all total-corner lines ascending (`cor_t_o55` … `cor_t_o125`), then all home-corner lines ascending (`cor_h_o15` … `cor_h_o65`), then all away-corner lines ascending (`cor_a_o15` … `cor_a_o65`).

The first candidate in this order wins an otherwise complete tie. Rows removed from the universe leave their position empty (they never shift the relative order of the kept rows).

### 23.2 No odds window + pick-time floor

There is no odds window live. A candidate is admitted with odds > 1.0 and fair > 0 (not `P.reference_profile.odds_min ≤ o ≤ P.reference_profile.odds_max`, which is the reference replay's 1.25 to 3.20 window and applies to the reference profile only). The keys `gates.odds_min`, `gates.odds_max`, `gates.odds_min_goalrich_over`, `gates.goalrich_*`, `gates.banker_*`, `booking.odds_min`, `booking.reprice_min_ratio`, `corners.slip.odds_min` no longer exist. No Bankers ≤ 1.65 ceiling, no per-slip low floor, no drift drop, no live value re-check. Every leg books at whatever live price SportyBet shows. Each booked leg records `oddsAnalysed`, `oddsLive`, `drift = oddsLive/oddsAnalysed − 1` (display). Single exception (owner A2): Over 1.5, Home Over 0.5 and Away Over 0.5 are only picked when the analysed `book_as.odds` is strictly above 1.25 (`P.allowed_markets.pick_odds_floor_exclusive`; `floor_ok = book_as.odds > floor`, evaluated on the price actually booked, i.e. the Goal Bounds twin's price when the twin is the better price). `floor_ok` is `true` for every other id.

### 23.3 No restricted rows / AH / pivot live

Asian Handicap is not allowed, so the Under → AH pivot, AH rungs and scoring of banned rows (Under 1.5 to 3, BTTS-No, "X or Over - No") leave the live profile. NO-BET `RESTRICTED_NO_PIVOT` is never emitted live (reversible B1). The reference profile alone keeps `P.reference_profile.restricted`, `P.reference_profile.ah_ladder`, `P.reference_profile.type_cap` (12) and `P.reference_profile.corners_line` (7.5); the live profile reads none of them and no longer has `P.restricted`, `P.ah_ladder`, `P.dc12`, `P.caps.max_same_market_per_slip` or `P.corners.line`. The `shippable Under` exemption of §8.1 is moot: `ou_u35` and `ou_u45` are ordinary allowed ids.

### 23.4 Eligibility, within-fixture choice, rank key

An eligible candidate satisfies ALL of:
1. allowed market (`P.allowed_markets.ids` or a corner prefix);
2. odds > 1.0, fair > 0, kickoff more than `P.kickoff.analysis_min_minutes` (25) away;
3. `floor_ok` (§23.2);
4. `|g| ≤ P.gates.veto_abs_gap` (0.15), `g ≥ P.gates.edge_min` (0.03), `p_vote ≥ P.gates.p_min` (0.50), where `g = p_vote − fair`;
5. STRONG or SUPPORTED under the §16.3 evidence groups with 0 opposing groups (SUPPORTED as redefined live by §23.10 D2; the SeasonTable group counts only when applicable per §23.10 D1);
5a. (2026-10-15.2, §23.10 D3; 2026-10-16.1, §23.11 D2) `ev_ok`: the pick-gate EV `ev_pick` at the analysed `book_as.odds` is `≥ P.gates.ev_min` (0.0), i.e. `q·(1−Q)·odds + Q − 1 ≥ 0`, where `q = p_gate` is the probability named by `benter.ev_gate_source` (`p_vote` on `auto` until the Benter fit is live **and** `benter.ev_gate_flip_approved` is true, then `c`; §23.11 D2), when `P.benter.ev_gate_picks` is true; applies to goal and corner candidates alike;
6. goal ids: `sop_ok` (§23.6) and `team_gate_ok`; corner ids: fixture corners-eligible (§20.3), §20.7 (a), (c), (d), (e), and `game_state_ok`. The live `team_gate_ok` is: for `tta_o15` the vote edge `p_vote − fair ≥ P.team_gates.away_over_min_edge` (0.05, boundary passes), rule 2 of §4.11, enforced here and nowhere in the SOP screen; every other live id passes it (the DNB and Double Chance bars of §8.4 have no live market);
7. `direction_ok` (§23.6 totals-direction rule);
8. analyst action ≠ VETO (§23.7).

The EV gate is display + staking AND (from 2026-10-15.2) a pick-eligibility gate, item 5a (§19.3 is superseded live; ranking `R` is unchanged and contains no EV term). One ascending sort tuple

`R = (−tier_rank, −|green_groups|, −group_share, −g, −p_vote, −priority, −DQ, eventId, canonical_index)`

drives the within-fixture choice, the board and every slip (A3: flags, then edge; the `−odds` and market-chance keys of §19.2/§19.6/§20.8 are removed). `tier_rank`: STRONG 2, SUPPORTED 1 (STRONG therefore always sorts first, also now that SUPPORTED may hold up to all-but-one groups green, §23.10 D2). `priority`: goal-rich 2, senior 1, thin 0 (§9.3). `DQ` as §9.6. `canonical_index` = position in the candidate order of §23.1 (the final tie-break). Odds appear in no live key. The within-fixture pick is the eligible candidate minimising `R`; the single-pick board equals the Top best 39 slip (§23.5).

Live NO-BET reasons: `BETTING_CLOSED`, `INSUFFICIENT_DATA`, `DATA_DISAGREEMENT`, `NO_MARKET_PASSES`, and (2026-10-15.2, §23.10 D4) `DATA_ENTITY_MISMATCH`. `INSUFFICIENT_DATA` is now emitted live only when the Recent5 minimum (§2.4, `P.minimums.recent_records_min`) fails or `stats` is null; a missing or short season table no longer triggers it (§23.10 D1). The closest candidate is the best by `R` among allowed non-eligible candidates; `why_rejected` adds the SOP reason codes, `PICK_FLOOR(<=1.25)`, `DIRECTION`, `GAME_STATE`, `ANALYST_VETO` and (2026-10-15.2) `EV` (item 5a failed; this is the live name of the `EV_NEGATIVE` entry of §16.3); no `BANKER_*` reason exists live.

### 23.5 Seven slips + removed slips

The thirteen old slips (§1C: ELITE, GOALS_RICH, OVER15, AH, INSURANCE, MORNING, EVENING, LONGSHOTS, RANDOM, GOALS_FAV, DC12, CORNERS, BHU15_NO) are deleted live; the reference profile keeps its five (`P.reference_profile.slips`). The seven new slips (`P.slips.kinds`, `P.slips.labels`, `P.slips.max_legs`) are, in this order everywhere (report, caption, booking loop): `ELITE_BANKERS` Elite / Bankers (max 15), `TOP39` Top best 39, `BTTS_GG` BTTS/GG, `GOALS_ONLY` Goals, `CORNERS_OVER` Corners, `MORNING_KO` Morning kickoffs, `EVENING_KO` Evening kickoffs (max 39 each). Each is a maximum, never padded or backfilled; per fixture the slip holds at most one leg, the best qualifying eligible candidate by `R`; legs sorted by `R`; truncated at `P.slips.max_legs[kind]`; no per-market-type cap. A fixture may appear on several slips with different markets. The board = the `TOP39` legs.

| Slip | Qualifies (on top of eligible, §23.4) |
|---|---|
| `ELITE_BANKERS` | all applicable groups green, ≥ `P.slips.elite.min_applicable` (2) applicable, 0 opposing; `p_vote ≥ P.slips.elite.p_vote_min` (0.70); `g ≥ P.slips.elite.g_min` (0.05); fixture not thin (`P.slips.elite.exclude_thin`: youth, women, reserve per `P.senior.non_senior_*_pattern`, §2.5) and not cup (`P.slips.elite.exclude_cup`, `P.senior.cup_pattern`); analyst action ≠ DOWNGRADE (`P.slips.elite.exclude_downgraded`; KEEP, unreviewed and analyst-unavailable all count as KEEP) |
| `TOP39` | any eligible candidate |
| `BTTS_GG` | `market_id == "btts_yes"`; cup fixtures are excluded only when `P.slips.btts_gg.exclude_cup` (false) |
| `GOALS_ONLY` | `market_id ∈ P.allowed_markets.goal_ids`; cup fixtures are excluded (`P.slips.goals.exclude_cup` = true: the 2026-10-13 "cup fixtures off goal slips" rule, B5, stays) |
| `CORNERS_OVER` | corner Over candidates (total, home, away) |
| `MORNING_KO` | kickoff UTC time-of-day in [`P.slips.morning.start_utc`, `P.slips.morning.end_utc`) = [10:00, 14:00) |
| `EVENING_KO` | kickoff UTC time-of-day ≥ `P.slips.evening.start_utc` (14:00) |

Kickoffs before 10:00 UTC are in neither time slip (they still reach the other slips); 09:59 is out, 13:59 is Morning, 14:00 is Evening. `TOP39`, `BTTS_GG` (default), `CORNERS_OVER`, `MORNING_KO` and `EVENING_KO` include every fixture class; only Elite (thin, cup) and Goals (cup) filter by fixture class. `P.slips.book_all_by_default` = true: every slip with at least one leg is booked. `slips_meta` carries per kind `max_legs` and `label`, and `method.seven = true` is stamped.

### 23.6 SOP screens, direction rule, corners NB

**Definitions.** *Recent rows* are `stats.recentMatchDetails.{home,away}[:5]` (fields `venue`, `gf`, `ga`, `htGf`, `htGa`, goals from the row team's own perspective). *Scored-rate* of a side = (rows with `gf ≥ 1`) / (rows in its window, ≤ 5, all venues); *conceded-rate* = rows with `ga ≥ 1` over the same rows. A missing score never satisfies the tested event (a row with missing `gf` is not a scoring row; a row with missing `ga` is neither a conceding row nor a clean sheet). *H2H rows*: meetings from `stats.h2h.matches[]` oriented to the upcoming fixture by §3.6/§16.8 into `(fh, fa)` = goals of the fixture's home and away side; the window is anchored at NOW (the run time, §2.2), `NOW − uts ≤ P.families.h2h_max_years · 365 · 86400`; a meeting with no `uts`, a missing score or a failed orientation is skipped. Each screen rule returns `pass`, `fail` or `na`. **`na` = short data: fewer than `P.minimums.recent_records_min` (4) recent rows on either side**, or a data piece the rule needs is absent (an unpriced book, incomplete standings, no venue-split rows); `na` passes through (never fails). `sop_ok` = no rule failed. A failing candidate stays scored with `sop_reasons` and `sop_detail` (empirical hits and n) for closest-candidate text and the analyst packet, but is not eligible. The screen is binding on the board and every slip.

**Per-market rules** (all thresholds read from `P.sop.*` and `P.goals_consistency.*`; boundaries pass):

| Market(s) | Rule | Reason code |
|---|---|---|
| `ou_o15`, `ou_o2` | the higher side's scored-rate ≥ `P.sop.over_low.strong_side_scored_rate_min` (0.8) AND the lower side's ≥ `P.sop.over_low.other_side_scored_rate_min` (0.4) | `LOW_SCORING` |
| `ou_o25`, `ou_o3` | §4.10 rule 2 (both scored-rates ≥ `P.goals_consistency.scored_min / window_n` = 0.6) and rule 3 (miser veto: at least one side conceded in ≥ `P.goals_consistency.concede_min` (3) of its last `window_n` (5) rows; fail when neither does) | `CONSISTENCY` |
| `ou_u35`, `ou_u45` | §4.10 rule 4: fail when pooled season goals/game − pooled recent goals/game > `P.goals_consistency.slump_gap` (0.8) (incomplete standings → na) | `SLUMP` |
| `ou_u35`, `ou_u45` (§23.15, 2026-10-19.2) | low-scoring environment: fail when the leg's de-vigged fair < `P.sop.under_env.fair_min` (Under 3.5 0.69, Under 4.5 0.76), OR the Season or the Recent5 family's expected total `lh + la` > `P.sop.under_env.family_total_max` (2.6 / 3.0), OR either family is missing. Boundaries pass; **not** gated on short data (it reads the price and the families, not the recent rows) | `LOW_ENV` |
| `tth_o05` / `tta_o05` | the backed side scored (`gf ≥ 1`) in ≥ `P.sop.team_over05.backed_scored_min` (4) of its last 5 rows AND the opponent kept ≤ `P.sop.team_over05.opp_clean_sheets_max` (2) clean sheets (`ga == 0`) in its last 5 rows | `TEAM_BLANKS` |
| `tth_o15` | §4.10 rule 1: the home side scored 2+ in ≥ `P.goals_consistency.scored_min` (3) of its last `window_n` rows at `venue == "home"` (no home-venue rows → na) | `CONSISTENCY` |
| `tta_o15` | §4.11 rule 1 only (**form rule only**): the away side scored 2+ in ≥ `P.team_gates.away_over_min_scored` (3) of its last-5 `venue == "away"` rows (no away-venue rows → na). The vote edge (§4.11 rule 2) is enforced by the team gate `team_gate_ok` (§23.4 item 6), not here; the price bar (rule 3) is removed | `AWAY_FORM` |
| `orh25` / `ora25` | the backed side's 1X2 Shin fair ≥ `P.sop.or_over.side_fair_min` (0.40) OR the fixture's Over 2.5 Shin fair ≥ `P.sop.or_over.over25_fair_min` (0.50). Either book unpriced → na | `ROUTE_WEAK` |
| `btts_yes` | both sides' scored-rates ≥ `P.sop.btts.scored_rate_min` (0.6) AND both sides' conceded-rates ≥ `P.sop.btts.conceded_rate_min` (0.6) | `BTTS_FORM` |
| every goal id | the empirical rule below | `EMPIRICAL` |
| corner ids | not a SOP screen: the game-state flag `game_state_ok` (a home/away team-corner candidate is refused when the backed team's 1X2 Shin fair ≥ `P.corners.fav_fair_max` (0.60); no priced 1X2 book → na, passes; total-line candidates are never refused) | `GAME_STATE` |

`bhu15_no` has no checklist rule: only the empirical rule screens it.

**Empirical rule** ("does the real recent record clearly contradict the price?"). Each goal id is tested on a row set; a row is a hit or a miss; a row with a missing score needed by the test is a miss and still counts in `n`, except where stated.
- Match totals (`ou_*`): rows = home side's last 5 + away side's last 5 + oriented H2H meetings; `T = gf + ga` (H2H: `fh + fa`). Over 1.5 hit `T ≥ 2`; Over 2.5 hit `T ≥ 3`; Under 3.5 hit `T ≤ 3`; Under 4.5 hit `T ≤ 4`. Asian Over 2 (`ou_o2`): hit `T ≥ 3`, rows with `T == 2` are refunded and **excluded from `n`**; Asian Over 3 (`ou_o3`): hit `T ≥ 4`, rows with `T == 3` excluded from `n`. For the two Asian lines `fair` is the push-conditional fair, i.e. the two-way Shin fair of the Over/Under 2 (or 3) book, which is already conditional on no refund.
- Team totals (`tth_*` / `tta_*`, line L ∈ {0.5, 1.5}): the backed team's own rows hit when `gf > L`; the opponent's rows hit when `ga > L` (goals it conceded); each H2H meeting hits when the backed side's goals (`fh` for home, `fa` for away) `> L`.
- `btts_yes`: every row (both sides' last 5 + H2H) hits when `gf ≥ 1` and `ga ≥ 1` (H2H: `fh ≥ 1` and `fa ≥ 1`).
- `bhu15_no`: rows = both sides' last 5 (no H2H). A row hits when the first half had 2+ goals (`htGf + htGa ≥ 2`) or the second half did (`(gf − htGf) + (ga − htGa) ≥ 2`); a row missing half-time scores is **excluded from `n`**; a row with half-time scores but a missing full-time score still counts in `n` and hits when the first half had 2+ goals.
- `orh25`: the home side's rows hit when `gf > ga` or `T ≥ 3`; the away side's rows hit when `ga > gf` (the away side lost) or `T ≥ 3`; each H2H meeting hits when the upcoming home side won it (`fh > fa`) or `T ≥ 3`. `ora25` mirrors it: the away side's rows hit when `gf > ga` or `T ≥ 3`; the home side's rows hit when `ga > gf` or `T ≥ 3`; each H2H meeting hits when the upcoming away side won (`fa > fh`) or `T ≥ 3`.
- `emp = (hits + k·fair) / (n + k)` with `k = P.sop.empirical.k_prior` (4). **The rule fails iff `n ≥ P.sop.empirical.min_rows` (6) and `emp ≤ fair − P.sop.empirical.contradict_margin` (0.10)**; otherwise it passes. Short data (< `P.minimums.recent_records_min` (4) rows on either side) is `na`. *Note (§23.15):* for Under 3.5 / 4.5 this rule only refuses a leg the record clearly contradicts; it never asks whether the game is low-scoring (a leg with `emp` just under `fair` passes). The positive low-scoring test is `LOW_ENV` above.

**Totals-direction rule** (switch `P.sop.direction_rule`; when false, `direction_ok` is always true). On a fixture's final eligible set (after SOP, floors and analyst vetoes), let `O*` = the best candidate by `R` among `P.allowed_markets.total_over_ids` and `U*` = the best among `P.allowed_markets.total_under_ids`. If both exist, every candidate on the lower-ranked side gets `direction_ok = false` (reason `DIRECTION`), so a fixture never carries both a total-goals Over and a total-goals Under leg anywhere. Computed once, not iterated. Team totals, BTTS, `orh25`/`ora25`, `bhu15_no` and corners are outside the rule.

**Corners distribution** (switch `P.corners.slip.distribution`: `negbin` live, `poisson` = §20.5 as written). Negative binomial with mean λ and variance ratio φ: if φ ≤ 1 + 1e-9 use Poisson; else `r = λ/(φ − 1)`, `q = 1/φ`, `P(X = c) = exp(lgamma(c + r) − lgamma(r) − lgamma(c + 1) + r·ln q + c·ln(1 − q))`, `P(Over L) = 1 − Σ_{c=0}^{⌊L⌋} P(X = c)`; used for the total, home and away subjects and every group of §20.2/§20.5. φ = `method_state.json → corners_var_ratio.phi` when its `n ≥ P.corners.slip.var_ratio_fit_min_n` (200), else `P.corners.slip.var_ratio` (1.20); clamped to `P.corners.slip.var_ratio_clamp` ([1.0, 2.0]). Corner leg qualification is §20.7 with clause (b) removed and the `game_state_ok` flag added (§23.4 item 6); the within-fixture corner choice is `R` (§23.4), whose `g` replaces the `−odds` component of `K_c` (§20.8). The corner candidate carries the full general candidate fields so it joins the main pool; corner votes are computed once in the corner scorer and not re-calibrated again.

### 23.7 Opus 5.5 review and verifier consumption

Live Opus 5.5 review (analyst-v3) is ON by default, veto-only: it reviews every leg of every provisional slip (KEEP / DOWNGRADE / VETO with cited stats), never adds a leg or changes a number; outage or budget = pass-through (unreviewed = KEEP). DOWNGRADE excludes from Elite only (badge + Elite exclusion, no ranking effect). After the verdicts, the direction rule (§23.6) is applied to the final eligible set and the slips are rebuilt. The verifier re-derives §23.1-§23.6 independently (no engine imports) and applies analyst verdicts as input data (`method.analyst.verdicts["<eventId>|<type_key>"]`; VETO = ineligible, DOWNGRADE = Elite exclusion; a verdict on a leg the verifier already considers ineligible is ignored). In the verifier's safety-only mode (method-version mismatch) it still drops legs for `NOT_ALLOWED_MARKET` and `PICK_FLOOR` (live profile only) and for an analyst VETO.

### 23.8 Booking without price checks

Booking keeps every non-price drop (kickoff < `P.kickoff.booking_min_minutes` (10) away, market not offered / suspended / unmappable, wrong market bound, unbookable, not submitted; the refill loop is bounded by `P.booking.max_rounds`). A leg whose live price cannot be fetched is kept and booked at the live price SportyBet binds (B11). The price-window drop, `LIVE_VALUE_GONE`, `LIVE_UNVERIFIED_THIN` and the board EV-floor-by-odds-band do not run on directive legs. `skipPriceGuard` is set (no `modelProb` forwarded) so the binder cannot refuse on price. **One price rule is back for v6 files (v7 Phase 1):** a leg of a ladder-v1 method file (`method.selection = "v6"` or `slip_layout` `ladder-vN`) carries `driftGuard` and is dropped as `ODDS_DRIFT` when its live price is below `booking.reprice_min_ratio` (0.96, the `reprice.ts` default; the contract no longer lists the key) times the analysed price, i.e. a fall of more than 4%. It runs at re-price and again on the booked price after binding. It is the only price drop: no floor, no ceiling, no window, no fair-odds guard. A leg whose live price cannot be fetched is still kept. `Under 3.5` and `Under 4.5` legs ship (they are allowed ids; the generic "Under never ships" guards exempt contract types `under35` / `under45`).

### 23.9 Output fields + settlement

Method output adds `method.slips` (the seven keys only), `slips_meta`, `seven = true`, an `allowed_markets` echo, `analyst {status, reviewed, verdicts}`, and on EVERY scored candidate (goal and corner alike) `floor_ok, sop_ok, sop_reasons, sop_detail, direction_ok, game_state_ok, analyst`, plus the Benter/EV fields of §16.6. The report shows only allowed markets and the seven slips in the §23.5 order, with `Booked @`, `Drift %`, the Opus badge and SOP reasons on the closest candidate. Settlement grades the seven kinds (old kinds kept for history); `btts_yes` grading and team-corner stems already exist, only the new total/team corner lines are added. `fit_method_state.py` writes `corners_var_ratio = {phi, n}` = `Σ(y − λ)² / Σλ` over settled corner legs, clamped to `P.corners.slip.var_ratio_clamp`.

### 23.10 Amendment 2026-10-15.2 (owner, after the 2026-10-15 board probe)

Normative for the live profile (`P.seven` = true) only. The reference profile (`P.reference_profile.*`, which pins its own `season_games_min` = 5, no `season_required`, no EV pick gate, no data hygiene) is untouched and the frozen 2026-10-09 replay stays bit-exact. Evidence: on the 2026-10-15 board 19 of 34 picks rested on a season table of fewer than 5 games and were skewed to Unders; SUPPORTED was unreachable; 30 of 34 legs had negative EV on `c`; last-season form rows were still being read; and a fixture flagged `entityMismatch` was picked.

**D1, Season table needs 5 games and is optional** (`P.minimums.season_games_min` = 5, `P.minimums.season_required` = false). Supersedes the 2026-10-14 text of §2.4 and §3.3 (`season_games_min` 5→1).
- The SeasonTable group (Season + Table members, §16.3) is applicable only when BOTH teams have `standings.played ≥ P.minimums.season_games_min` (5) in the table the engine uses. Below that, or with an empty, missing or played-0 table, the group is NOT applicable: it does not vote, is not green and is not opposing.
- Because `season_required` is false, that is no longer `INSUFFICIENT_DATA` (§2.4): the fixture is still analysed on its other groups. Recent5 stays required (`P.minimums.recent_records_min` = 4). Tiers still need ≥ 2 applicable groups, so a fixture with Recent5 alone can never be picked.
- The corners' own season group (`played ≥ 5`, §20) is unchanged.
- Why: a table of 1 to 4 games says almost nothing, yet it was voting and carrying picks; no table now means no vote, not a made-up one.

**D2, SUPPORTED is reachable** (`P.gates.supported_min_green` = 2). Supersedes §7.5/§16.3 SUPPORTED for the live profile.
- SUPPORTED = at least `P.gates.supported_min_green` (2) GREEN groups, 0 OPPOSING groups; neutral groups (applicable, neither green nor opposing) are allowed; plus all §23.4 gates. The `supported_min_applicable` ≥ 2 and `|grn| = |app|` conditions no longer apply live.
- STRONG is unchanged (§16.3) and ranks first (`tier_rank` 2 vs 1, §23.4). Elite is unchanged (it needs every applicable group green, §23.5).
- Why: with "all applicable green" SUPPORTED was identical to STRONG's 2-group branch, so the tier could never appear; one disagreeing-but-not-opposing group should not discard a 2-group-green leg.

**D3, EV gate on every pick** (`P.benter.ev_gate_picks` = true, `P.gates.ev_min` = 0.0). Supersedes §19.3 and the 23.4 "display + staking only" text.
- A live candidate (goal and corner) is eligible only when `c·(1−Q)·odds + Q − 1 ≥ P.gates.ev_min`, with `c` the Benter gate probability (§16.6) and `odds` the analysed `book_as.odds` (the Goal Bounds twin's price when it is the better price). It applies to the board and to every slip (§23.4 item 5a). Boundary passes.
- Ranking `R` is unchanged and carries no EV term. A candidate failing it is not eligible; as the closest candidate its `why_rejected` carries `EV`.
- Why: 30 of 34 legs on the 10-15 board were negative EV on `c`, so the system was booking bets its own gate probability says lose money.

**D4, Data hygiene** (`P.data_hygiene.recent_max_age_days` = 120, `P.data_hygiene.block_entity_mismatch` = true).
- *Stale recent rows.* A row of `stats.recentMatchDetails.{home,away}` dated more than `recent_max_age_days` (120) days before NOW (§2.2) is ignored everywhere recent rows are read live: the Recent5 family, the §23.6 SOP screens (scored/conceded rates, the `EMPIRICAL` rule, `recent_records_min` counts) and the analyst packet. The filter is applied before the "last 5" window is cut (the window is then the first 5 surviving rows). A row with no date is kept and counted in the census as `recent_undated`. Boundary: age exactly 120 days is kept.
- *Entity mismatch.* A fixture whose sidecar `stats` carry a truthy `entityMismatch` is NO BET with reason `DATA_ENTITY_MISMATCH` (live only; checked before scoring, no closest candidate).
- Why: last-season form rows describe a different team (new squad, new manager), and a fixture whose data was matched to the wrong club is worse than no data.

### 23.11 Amendment 2026-10-16.1 (owner, 2026-10-16)

Normative for the live profile (`P.seven` = true) only; the reference profile and the frozen 2026-10-09 replay are untouched.

- **D1, Stake follows the pick gate** (§19.7/§19.8): the display stake's zero test and its Value half-Kelly read the same probability the pick gate used (`p_gate`, i.e. `p_vote` while `P.benter.ev_gate_source` = `auto` is on `p_vote`, `c` once the approved fit is live). *(WS1)*
  - `_ev_pick` (`directive_select.py`) stamps `p_gate` = `q` next to `ev_pick` and onto the pick record (and the closest candidate); `_contract_row` builds the stake from `p_gate` / `ev_pick`, falling back to `p` / `ev_gate` when absent, so a method file written before this version renders exactly as before.
  - The verifier re-derives the same `p_gate` on its candidates and reports `P_GATE_ARITH` when a pick's `p_gate` disagrees with its `ev_gate_source`.
  - `tools/staking/plan.py` tests `ev_pick` (falling back to `ev_gate`) and runs Kelly on `p_gate` (falling back to `c`); both earlier values still ship as `ev_gate_calibrated`.
  - Evidence: the 2026-10-15 board shipped 34 picks with 0% stakes (`stakes_2026-10-15.json` listed every pick under `EV_GATE_NEGATIVE`).
- **D2, The `p_vote` → `c` gate flip needs owner approval** (`P.benter.ev_gate_flip_approved`): with `auto`, `c` is read only when the Benter fit is present **and** the flag is true.
  - Engine `ev_gate_source_used` (`directive_select.py`) and verifier `ev_gate_on_vote` (`oracle_verify/method.py`): `auto` → `c` iff the fit is `source == "outcomes"` (n ≥ `outcomes_min_n`) **and** `ev_gate_flip_approved` is true; fitted+unapproved, unfitted+approved and unfitted+unapproved all stay `p_vote`. The flag ships `false`; it is flipped only by a follow-up PR after the owner approves the replay check. The reference profile is unaffected. *(WS2c)*
- **D3, A thin corner season table shrinks instead of being dropped** (`P.corners.slip.season_shrink_min_played`): between that many games and `P.corners.slip.min_samples` the season group still votes, with its rates shrunk toward the per-team league mean and its weight scaled by `n / min_samples`. *(WS3)*
  - Engine `corner_groups` (`corners_slip.py`) and its verifier twin (`slips20.py → corner_groups`) both compute `n = min(played.home, played.away)`: `n ≥ min_samples` (5) keeps the raw `clamp(corners_avg)` at full `season_weight` (`shrunk = false`); `season_shrink_min_played` (2) `≤ n < min_samples` shrinks each side with `directive_model.shrink` (`K = SMALL_SAMPLE_K = 4`, verifier `mt.shrink`) toward `CORNER_MU / 2 = 4.75`, sets the group weight to `season_weight · n / min_samples`, and stamps `shrunk = true`; below 2 games the group still does not vote. The contract's own doctrine (`method_params.json`: "thin samples are down-weighted by shrink + w, not gated") is what this follows.
  - The vote rule is untouched: still ≥ 2 green groups, 0 opposing, `g_min` 0.03, `rich_min_total` 10.0 and the §20.8 game-state reroute; `market_scorer.cor75` (reference-only) is unchanged. Only the `SeasonTable` group carries `shrunk`; `Recent5` is unaffected.
  - Expected effect (not yet measured on a full replay, the 10-13…10-15 sidecars were overwritten): the "corner data incomplete" count falls and the corner picks / `CORNERS_OVER` legs rise or hold; goals picks are unchanged. `test_corners_wp6.py` stays 6/6 (its fixtures use `played = 8`).
- **D4, The learning loop grades real results and fails loudly** *(WS2a/b)*: `tools/fetch_results.py` resolves each analysed fixture's result by gismo `eventId` (never by team name) from the home (else away) team's `stats_team_lastxextended` document, incl. half-time score and corners, and writes the recorded-results shape `settle_daily` already reads. The nightly `runLearningLoop` fetches before it settles, passes `--recorded-results`, and reports `partial` (not `ok`) when a date grades 0 of N candidates; `settle_daily --quiet` always prints one `[settle] <date> graded=… candidates=… no_result=…` line. No selection rule changes.
- **D5, Report fixes** *(WS4)*: the HTML shows the pick-gate EV (`ev_pick`) and its source, "Our chance" = `p_vote`, an honest stake panel, no Opus claim when no review ran, the `slips` params, no empty tables, a "Book now" strip, a smaller page, and fails (exit 2) rather than falling back to the legacy renderer when a directive slate has no method file. Presentation only; no pick, price or stake changes.

### 23.12 Amendment 2026-10-17.1 (PR C, owner rule: every new datum reaches selection)

Normative profile only. Every hook below is switched by a `wiring` flag that the engine (`directive_select`: `wire = not cfg["reference"]`) and the verifier (`derive`: `wire = profile != "reference"`) pass to `league_mu`, `build_families`, `fh_share` and `dq_of`; the SOP screens (E2, E9) and the corner groups (E4) run only on the seven-slip (normative) path. The reference profile therefore cannot move whatever keys a sidecar carries: a test re-runs the frozen 2026-10-09 sidecar under the reference profile with EVERY new key injected on every event and asserts the output is byte-identical to the plain run (engine `test_wp_data_wiring.py::test_reference_replay_is_byte_identical_whatever_new_keys_exist`, verifier `test_method_v23_11.py::test_reference_replay_byte_identical_with_new_keys`). Older sidecars are NOT all silent under the normative profile: `form.streak` and `possessionValue.possession_pct_avg` were already scraped (10-09: 363 / 95 events), so the `streak` / `dominance` Context signals can fire on historical normative replays (display only, see Context below).

Owner rule (2026-10-16): "every new datum must reach selection, not just the report." Scraping is PR C WS6 (D1-D10); this is WS7 (engine + verifier) and WS8 (ledger + analyst context). Strong evidence goes into lambdas, rates and screens; weak signals go into the votes-only **Context** family.

**New contract keys.** `families.venue_min_played` (3), `families.venue_weight` (0.45), `families.league_direct_min_matches` (20), `families.shots_proxy_weight` (0.5), `families.shots_proxy_min_matches` (5), `families.context_trend_gap` (4), `families.context_streak_gap` (4), `families.context_travel_km` (1500), `families.context_altitude_m` (1500), `families.context_altitude_low_m` (500), `families.context_wind_kmh` (40), `families.context_possession_gap` (10.0), `families.context_press_gap` (2.0), `families.context_missing_gap` (2), `sop.season_rates` (true), `sop.season_rates_min_matches` (5). Each has a `REQUIRED_PATHS` entry and an `APPROVED` pin.

**E1, Family `SeasonVenue`** (D1 home/away table). The home side's **home** GF/GA and the away side's **away** GF/GA (`stats.standings.<side>.venue`), each shrunk with `season_shrink_k` to its own venue-adjusted mean: home-team goals (`A_h` = home side's home GF, `D_a` = away side's away GA) to `mu·hfa_home`, away-team goals (`A_a`, `D_h`) to `mu·hfa_away`. Venue rates already contain home advantage, so the product is normalised by the venue-adjusted league means instead of applying `season_hfa` again: `lh = A_h·D_a / (mu·hfa_home)`, `la = A_a·D_h / (mu·hfa_away)` (floor `lambda_floor`). Example: average teams 1.5 / 1.2 at mu 1.35 → 1.543 / 1.147 on a large sample (the old `lam_mult` gave 1.725 / 1.045); league-average sides with the home edge give exactly `mu·hfa` (1.458 / 1.2555) at any sample size. (Audit 2026-10-18: shrinking all four rates to `mu` reversed home advantage on small samples, 1.337 / 1.366 at 3 venue games.) Applicable only when BOTH venue samples ≥ `venue_min_played` (3) and carry goals; weight ramps to `venue_weight` (0.45) at half of Season's cap. It has no `rates` (the venue over/under block is report-only). SeasonVenue and Season read the same table, so **for `gates.candidate_min_applicable` they count as ONE source** (`source_families.independent_sources`; verifier `score_row`). **Open owner decision:** SeasonVenue is a member of no `evidence_groups.groups` entry (the groups are SeasonTable = Season + Table, Recent5, H2H, xG), so today it adjusts the blended probability (with its own weight) and the source count but casts **no flag vote**; whether it should join SeasonTable (or its own group) changes picks and is the owner's call. **Table** uses own-venue PPG (home side's home `points/played` v away side's away) only when BOTH venue samples ≥ `venue_min_played`, and then does NOT add `table_home_const` (the venue PPG already contains home advantage); otherwise overall PPG + `table_home_const` exactly as before. A real 0.0 venue PPG is used (no falsy fallback).

**E2, Season half-split and SOP evidence** (D3). `fh_share` prefers `stats.seasonHalves.<side>.{goals_p1,goals_p2,matches}` (scraper `_parse_season_halves`) pooled over both sides when each side's `matches` ≥ `sop.season_rates_min_matches` (5); otherwise the 5-row estimate (the league half averages are NOT used). When `sop.season_rates` is true, the BTTS-Yes and team Over 0.5 screens read the side's own-venue D3 sub-block (`scoringConceding.<side>.<venue>`; the flat pre-D3 shape is ignored, so historical sidecars keep their verdicts), scored rate `1 − failed_to_score_rate`, concede rate `1 − clean_sheet_rate`, and pool it in AFTER the recent rows pass. The /10 block already contains the recent rows, so it is weighted by `max(matches − rows, 0)`. Season evidence can only **tighten** a screen, never rescue a recent fail. Team Over 0.5 compares rates with `backed_scored_min / window_n` and `opp_clean_sheets_max / window_n` (window 5), so a 4-row side is not held to 4/4.

**E3, Direct league baseline + rate prior** (D4). A league with `stats.league.matches` ≥ `league_direct_min_matches` (20) uses `mu_L = goals_ft_avg / 2` directly (and counts as mu-sampled for the dq `NO_LEAGUE_MU` deduction, engine = verifier). Its `stats.league.over["<line>"]` is the prior of the Season over/under rates: `(rate·n + league·k)/(n + k)` with `n = min(played)`, `k = season_shrink_k`.

**E4, Corners.** SeasonTable corner sample = `possessionValue.<side>.matches` (fallback `standings.played`); the thin-sample shrink target is `stats.league.corners_avg / 2` (fallback `CORNER_MU / 2`); the ineligible reason text shows the league average. `rich_min_total` unchanged.

**E6, Family `ShotsProxy`.** No real xG: `lh = shrink(SoT_h · conv · (GCA_a / mu) · hfa_home, n_h, mu·hfa_home, k)`, `la` mirrored (shrink target `mu·hfa_away`; audit 2026-10-18: a `mu` target squashed home advantage on thin samples), with `conv = stats.league.conversion` (league goals / league shots on target), `GCA` the OPPONENT's `possessionValue.goals_conceded_avg`, `hfa = season_hfa`, `n = possessionValue.matches`. Applicable when the league conversion exists and both sides have `matches ≥ shots_proxy_min_matches` (5). Weight `shots_proxy_weight` (0.5). Never labelled xG. Like SeasonVenue it is in no `evidence_groups` group, so it adjusts the blended probability and the source count but casts **no flag vote** (open owner decision). (The per-side `possessionValue.conversion` is goals per ALL shots and is report-only.)

**Context (E5, E7, E8, E9, E11, WS8), display/votes-only.** New signals `trend` (|Δ trend_last5| ≥ 4, climbing side), `missing_starters` (|Δ missing_usual_starters| ≥ 2, less-depleted side; availability = `stats.availability` primary, event `availability` fallback, per key), `rotation` (opponent of a `rotation_risk` side), `travel` (≥ 1500 km, home), `altitude` (venue ≥ 1500 m and away home < 500 m, home), `dominance` (possession gap ≥ 10), `press` (PPDA gap ≥ 2, lower PPDA; no producer writes `xg.<side>.ppda` yet, tolerant), `streak` (streak gap ≥ 4), `new_manager` (`teamProfiles.<side>.manager_days` ≤ 30, fallback `teamInfo`; favours the opponent). Context keeps `context_weight` 0 and stays outside the evidence groups, so these signals are **display/context only until the owner approves them into `evidence_groups` after ≥ 300 graded rows**. Disagreeing signals → Context not applicable (reason: "no Context signal fires, or the signals disagree"). No tilt cap was added (w = 0 makes the tilt display-only).

**E9, Bad-weather vote.** `conditions_under_vote` (wind ≥ 40 km/h, or a heavy-rain / snow / storm code) is recorded in the Under screen's detail (`conditions_under_vote: true`) as a supporting vote for the analyst and the report. It **never converts an na or fail verdict** (engine and verifier identical). §23.13 WS9 added a shadow `btts_no` market, but its screen (the mirrored BTTS form screen) does not read this vote, so the BTTS-No half still has no consumer.

**E11, npxG.** `fam_xg` uses non-penalty xG only when BOTH `npxgf` (scraper spelling; `npxg` accepted) and `npxga` exist on a real side. The scraper (`_xg_for`, D10) writes `npxg` / `npxga` (plus `ppda`, `oppda`, `deep`, `deep_allowed`) for the six Understat leagues only; every other side keeps xGF/xGA.

**E10** line movement is logged in the learning rows (`movement`), not a feature until the owner approves.

**WS8, soft context and the ledger.** The per-leg analyst packet carries a `context` block (`analyst.soft_context`, ≤ 600 chars of compact JSON): cards / penalties against / offsides / free kicks, referee, managers + appointment age, availability, external injury counts, next match, conditions, venue capacity + pitch size, squad age/height/weight, top scorer / assister, league cards/BTTS baselines, two fun facts. Citable like any packet key; absent data → no block, review unchanged (`PROMPT_VERSION` analyst-v4). Each analysed record carries `data_reach` (families, Context signals, SOP season rows, fh season, direct mu, corner league avg, conditions vote, analyst context fields) and the census `data_reach` counts fixtures per consumer. `contract/data_ledger.json` maps every scraped key to a real consumer; `test_data_ledger.py` rejects a `where` in the scraper (producer) unless consumer ⊆ {settlement, report} with a reason, accepts renderer locations only for `report` with a reason, and requires `analyst` entries to point into `analyst.py`.

**WS8 follow-ups (2026-10-17, same version).**

- **statscoverage as a not-applicable reason** (normative profile only; engine `source_families.COVERAGE_REASONS` / `coverage_reason` and verifier `aux["na_reasons"]`). A family that is not applicable gets `; data quality: <phrase>` appended to its reason when the event's own `statscoverage` flag for it is explicitly `False`: `leaguetable` -> Season / SeasonVenue / Table ("league has no league table"), `formtable` -> Table ("league has no form table"), `headtohead` -> H2H ("league has no head-to-head data"), `complexstat` -> ShotsProxy ("league has no detailed team statistics"). An absent flag (every sidecar before 10-17) or a `True` flag adds nothing, and the text reaches the HTML method census through `reason_if_not`. `halftimetable` / `secondhalftables` / `overunderhalftime` are deliberately NOT mapped: no family is starved by them (the season half-split is the auxiliary `fh_share`, which has no reason slot).
- **`disciplinary.fouls_avg` removed.** Live check 2026-10-17 (`stats_season_teamdisciplinary`, seasons 145948 and 142776, captures under `tools/fixtures/gismo/`): the doc carries `yellowcards`, `yellowredcards`, `redcards` and `penaltiesawardedagainst` (each with an `...average`, `{total, home, away}`) and NO fouls key, so `foulsaverage` never existed and `fouls_avg` was always empty. It is not faked (free kicks awarded are not fouls committed). `_parse_disciplinary` now also keeps `yellowred_avg` and `penalties_against_avg`; both go to the analyst `context` (`discipline`). No season-level fouls source is known on the endpoints in use.
- **Corner group `Recent10`** (`corners_slip.recent10_rows`, verifier `slips20.corner_groups`). The scraper keeps matches 6-30 of `stats_team_lastxextended` (`matches[5:30]` by index: the newest 5 are what Recent5 / `recentMatchDetails` already read, so up to 25 rows) as `stats.recentMatchDetails_long.<side>[{cf, ca, date}]` (corners won / conceded per match, newest first; `_parse_recent_match_details_long`). When BOTH sides have 10 rows with numeric `cf` and `ca`, `Recent10` votes beside `Recent5` and `SeasonTable`: `lh = clamp((home cf mean + away ca mean) / 2)`, `la = clamp((away cf mean + home ca mean) / 2)` over the first 10 rows = lastx matches 6-15 (the Recent5 convention, no shrink; the two groups never share a match, so a fixture with Recent5 + Recent10 and no SeasonTable has two independent groups and is eligible, while Recent5 alone stays "corner data incomplete"), weight `corners.slip.recent10_weight` (0.7 = `families.recent_weight`, new contract key). The flag bar is unchanged (>= 2 green, 0 opposing) but now counts over up to 3 groups; `expected_total` (the `rich_min_total` test) and the weighted `p_raw` average the groups present, so a fixture with `recentMatchDetails_long` can price differently from the same fixture without it. A sidecar without the key prices exactly as before. Rows older than `data_hygiene.recent_max_age_days` (120) are dropped by the same age hygiene (`drop_stale_recent` / `hygiene_event`) without entering the census counts. The goal-consistency windows (WP3) still use 5 rows: `recentMatchDetails_long` carries no goals.
- **D9 opening price.** `run._stamp_odds_open` keeps an append-only per-date store `DIR/odds_open_<date>.json` (`{"odds": {"<eventId>|<type_key>": price}}`, merged read-modify-write through `tools.atomic_io`, first write wins; seeded once from an existing `method_<date>.json` when the store is new). A candidate an EARLIER run priced gets `odds_open` = that first price (a candidate priced in run 1, absent in run 2 and repriced in run 3 keeps run 1's price); a candidate seen for the first time is recorded and gets no stamp. `learning.build_rows` stores `odds_open` (null when no stamp) and `movement = (odds_open - closing) / odds_open`, which is null without a stamp: the board price is NOT a fallback, because against the same close it would make `movement` a function of `clv`. Limits: a date analysed once has no movement; two runs racing on the same date can lose a first sighting (read-modify-write, no lock); the closing sweep must still capture a close.
- **Soft context cannot carry a verdict.** `analyst.validate_verdict` coerces a VETO / DOWNGRADE to KEEP when every evidence key is under `context.` (the soft block may only support); at least one key from the model or stats packet is required. The prompt says so.
- **Ledger scan.** `test_data_ledger.py` now follows parsers passed to `_safe(_parse_x, ...)`, keys written by a loop over a literal tuple (`for k in ("npxg", ...): out[k] = ...`) and the event-level `xg` block (`_xg_for`, `_xg_proxy_for`, ledgered as `xg.<side>.<key>`). The old scan missed `stats.league.btts_matches` (parser behind `_safe`) and every advanced xg key (loop-written, not a `_parse_*`). The pointer check now reads CODE (comments and docstrings stripped with `ast`): a `where` function must name the key in code, a leaf of 4 characters or fewer needs a quoted read (`row.get("cf")`) plus its block named in the function or file, and a `where` into a `test_*.py` file is rejected. `_xg_flagged` forwards the xg keys to the analyst by name.

**L2 match-day forecast at the real stadium (2026-10-17, same version).** `stats.conditions.{wind_kmh,precip_mm,temp_c,weather_code}` was almost never filled (only the off-by-default `ORACLE_FETCH_WEATHER` city table fed it). `scrape_fixtures._forecast_for_venue(coords, kickoff_utc)` now asks Open-Meteo (keyless) at the stadium's `googlecoords` for the kickoff hour through +2 h UTC: `windKph` = max wind, `precipMm` = sum, `tempC` = value at kickoff, `weatherCode` = highest WMO code. It runs only when the legacy table gave nothing, only feeds `_parse_conditions(forecast=)`, and is switched by the env var `ORACLE_FETCH_FORECAST` (default on, `off` = zero calls; not a contract key, so no `REQUIRED_PATHS` entry). A WMO code of 65/67/82 maps to the label "heavy rain", 71/73/75/77/85/86 to "snow", 95/96/99 to "storm" (the vocabulary `conditions_under_vote` already matches), only when the existing precipitation/temperature derivation set no label. No threshold or contract value changed (wind >= 40 km/h stays), nothing in TypeScript reads `stats.conditions`, and the legacy `fetched.weather` lambda penalty path is untouched. Cached in `.tmp/cache/forecast.json` (6 h TTL), 3-consecutive-failure breaker, HTTP never inside the lock. Live coverage check on the 2026-10-16 slate (277 events): 191 forecasts (every event whose `match_info` carried coordinates), 0 events at wind >= 40 km/h, 5 with a weather label.

**L3 second settlement source: probed, not available (2026-10-17, no engine change).** `stats_match_stats/<N>` carries per-player shots, saves, cards and goals only, with no corners and no team-level block (small leagues return no players at all), so it cannot fill the corners that `stats_team_lastxextended` lacks (17 of 119 resolved 10-15 fixtures, all small leagues). `match_details/<N>` has a "Corner kicks" field, but for matches without statistics coverage every value is 0 (a Ligue 3 match probed on 2026-10-17 returned 0 for all 17 stats). Zero there means "not covered", not "no corners", so it must NOT be used to grade corners. Rows without a real corner count stay ungraded. Evidence: `tools/fixtures/gismo_probes/`.

### 23.13 Amendment 2026-10-18.1 (PR D, market expansion WS9)

Normative profile only. Every new or re-enabled market is analysed, priced, logged and settled from day one as a shadow pick (`track="shadow"`, stake 0, never enters real slips, shown in the Shadow picks section). It enters real slips only after a PR flips `markets.<id>.status` to `live` once `promotion_report.py` shows settled n >= `markets_promotion.min_n` (150) AND the model's log-loss below the market's de-vigged fair AND ROI >= `markets_promotion.min_roi` (0). TOP39, ELITE_BANKERS, MORNING_KO and EVENING_KO draw from every live market; the 4 new themed slips (HALVES/DEFENCE/RESULTS/SPECIALS, caps 15/15/12/15) render as "awaiting promotion" rows while their markets are shadow. The Draw stays banned, the Under-to-AH pivot stays off, odd/even and long-odds exact-score markets stay excluded with reasons in `markets.<id>.excluded_reason`.

**Auto-promotion (2026-10-18, no owner step).** The PR flip above is replaced by a machine-written overlay. Each nightly `fit_method_state.py` run recomputes, from the settled rows alone, which shadow CONTRACT FAMILIES clear the same `markets_promotion` bar (`promotion_report.promotion_verdict`) and writes them to `method_state.market_promotion.families`; absent when none qualifies. `tools/oracle_engine/market_promotion.py` (verifier twin `tools/oracle_verify/market_promotion.py`) overlays those families as `live` on the contract `markets` block, after re-checking n, log-loss and ROI against the contract bar at read time. Only a family whose contract status is `shadow` can be promoted: an `excluded` market, an already-live market and any line-level `type_key` (e.g. an Asian Handicap line) never are. A family whose verdict later fails drops out of the block the same night (demotion). Any malformed state, or `ORACLE_MARKET_AUTO_PROMOTE=off`, leaves the contract statuses untouched. The contract file itself is never rewritten. `allowed_markets` and `slip_eligible` remain separate owner gates. Every evaluation is appended to `.tmp/learning/auto_gates.jsonl` (see §23.14).

**New contract keys.** `markets` (per-market `{status, slip_eligible, excluded_reason}`; a concrete line id takes the longest matching family key, e.g. `cards_ou_o35` -> `cards`, `cor_t_o95` -> `cor_t_o`), `markets_promotion.{min_n, require_logloss_beats_market, min_roi}`, `specials.{phi_default, cards_referee_weight, cards_referee_min_matches, min_matches}`; `slips.kinds`/`labels`/`max_legs` gain the 4 themed slips. Each REQUIRED_PATHS entry has an APPROVED pin.

**WS9-A, Specials history from `match_details` (D11).** `scrape_fixtures._fetch_match_details(match_id)` caches finished matches forever in `.tmp/cache/match_details/<id>.json` and builds `stats.specialsRecent.<side> = {n, for/against: {corners, cards, yellow, red, offsides, fouls, shots, sot, corners_1h, cards_1h}}` per-match averages from each team's last 10 matches.

**WS9-C, Pricing.** New `specials.py`: `nb_count_probs(lam, phi)` / `price_count_market(kind, line, side, lam_h, lam_a, phi)` for corners Unders, cards, offsides, fouls, shots, SOT; per-side lambda = `shrink(for_side x against_opp / league_mean, n, league_mean)` reusing `directive_model.shrink`; phi per stat from `method_state` once fitted else `specials.phi_default`; cards blend the referee rate at `specials.cards_referee_weight` (0.35, same as the IM cards model) when the referee has >= 8 matches. Goal-grid markets are ported IM pricers as rows on the same Dixon-Coles grid and `fh_share`. Corner Unders/handicap/most-corners use the cumulative NB over the existing corner lambda with the same groups and votes as Overs (WS3/E4). New `count_slip.py` builds every count candidate: corner extras (FT/1H Unders, handicap, corners 1X2) vote on the corner groups; specials (cards FT/1H, offsides, fouls, shots, SOT, booking points, and the most-count 1X2 books) vote on `Season` and `Recent5`, and only exist when `specialsRecent.n >= specials.min_matches` on both sides. The same per-match `specialsRecent` history is forwarded to the analyst's soft-context block (`context.specials`), so the data is priced and reviewed. `run_method` emits the flat shadow envelope (`shadow.candidates`, `by_market` by contract family, `total`) beside the census counts.

**WS9-D, SOP screens.** Each new family gets a screen in the §23.6 style; flag votes come from the evidence groups (Season/Table, Recent5, H2H, xG) and `specialsRecent`, with Context display-only, while SeasonVenue and ShotsProxy change the blended probability and the source count but cast no flag vote (§23.12 E1/E6); SUPPORTED unchanged (>= 2 green, 0 opposing); RESULTS adds the corners game-state favourite check; DC12 screen restored unchanged from `_dc12_case`; specials need `specialsRecent.n >= specials.min_matches` (5) both sides plus league baselines.

**WS9-E, Settlement.** `MatchResult` gains cards/offsides/fouls/shots/SOT/first-half corners; `fetch_results.py` fetches `match_details` per board fixture; new grading rules for WBH/HSH/team-scores-both-halves/CS/WTN/WTTS/cards/bookings/points/offsides/fouls/shots/SOT/count-1X2/corner-handicap/1H corners+cards; the `fh_corners_*` bug (graded on FT corners) and its cards twin (`fh_cards_*` read the FT count) are fixed, `leg_spec` derives the count rule and the signed handicap line from the candidate's own market id / `line`.

**WS9-E, Cards and booking points (decision 2026-10-18).** Booking points = 10 per yellow + 25 per red; a player sent off for a second yellow scores 10 + 25 = 35 (the second yellow itself is not counted; 35 is the per-player maximum), per SportyBet's Football Markets help article (https://sportybetng.zendesk.com/hc/en-us/articles/360006289097, login-gated: read only as search-indexed text), goal.com (https://www.goal.com/en-gb/betting/what-are-booking-points-and-how-do-they-work/bltb800276edd4ee1e4) and Planet Sport (https://planetsport.com/soccer/betting-guides/booking-points-in-football-betting-what-are-they-and-how-do-they-work); bookmakers differ in detail. Sportradar `match_details` type 40 ("Yellow cards") EXCLUDES the second yellow, 45 counts yellow/red dismissals and 50 straight reds (checked against `match_timeline` for matches 66887092, 68823386, 68823400), so the scraper's `red = 50 + 45` and the grader's `10·yellow + 25·red` already give 35 for a two-yellow sending-off; no recorded field was added. A card count scores that player 2 cards (the Paddy Power / Sportsbet rule). SportyBet's indexed text says its Bookings books weigh a red as 2, which this count does not, so `markets.{points, cards, cards_1h, cards_1x2}.promotion_hold` keeps those shadow markets unpromotable (`promotion_report.py` never passes a held market) until the rule text is read verbatim.

**WS9-G, Four new slips.** HALVES / DEFENCE / RESULTS / SPECIALS per the WS9-G table; booking maps each new market to its SportyBet id; while shadow, the 4 slips render as "awaiting promotion: n/150 settled".

### 23.14 Amendment 2026-10-19.1 (PR E, selection score + exposure cap, WS10)

Normative profile only. `rank_R` ranked by green-group count, then edge; on the 2026-10-15 board its biggest gap decided 19 of 20 fixtures, the chosen pick had the highest probability only 5 of 20 times, and odds appeared in no live key. The market is now chosen by a two-objective score. Owner decision 2026-10-19: the mode stays `shadow`, but it **auto-flips** when the backtest clears its thresholds, `selection.mode = "auto"` behaviour is carried by `selection.auto_flip = true` plus `method_state.selection_backtest = {approved, n, logloss_gain, roi}`. All four must clear `auto_flip_min_n` (150), `auto_flip_min_logloss_gain` (0.0) and `auto_flip_min_roi` (0.0); until then `rank_R` drives the real picks and the two-objective choice is written to every record as `selection_shadow` plus `census.selection.{same,differ,none}`. The 3-slip exposure cap is live in every mode: it is a risk rule, not a model change.

**Backtest writer (2026-10-18).** `tools/settlement/selection_backtest.py` replays every settled fixture under both choices on the same eligible pool: rank_R (baseline) and `selection_score.best_fixture` (challenger). `n` is the number of paired, decisive fixtures with a usable price on both sides; `logloss_gain` is baseline minus challenger log-loss (positive = challenger better); `roi` is the challenger's flat 1-unit P&L. Pushes are settled but excluded from both scores. `fit_method_state.py` writes the block into `contract/method_state.json` every night; `selection_score.mode()` re-checks all floors at read time. The first WS2d replay (14,897 rows / 541 fixtures, 10-11…10-15) produced **n=101, logloss_gain=+0.007379, ROI=−2.2574%**, so `approved=false` and the mode stayed `shadow` (evidence: `docs/evidence/ws2d_backfill_2026-10-18.md`).

**Auto-flip audit and kill switch (2026-10-18).** `selection_score.decide()` is the single rule: `shadow` unless `selection_backtest.approved is True` AND `n >= auto_flip_min_n` AND `logloss_gain >= auto_flip_min_logloss_gain` AND `roi >= auto_flip_min_roi`, all present and finite; anything else (missing, non-numeric, garbled, exception) is `shadow`. It is recomputed from the stored block on every read, so a later failing backtest reverts the mode with no manual step. `fit_method_state.py` calls `tools/settlement/auto_gates.py` each night to append one JSON line per gate (`selection_mode`, `market_promotion`) to `.tmp/learning/auto_gates.jsonl` with `decision`, `previous`, `transition`, `reason` and the numbers, whether or not anything flipped; an identical re-run on the same date adds nothing. Kill switches (engine, verifier and the audit all read them): `ORACLE_SELECTION_AUTO_FLIP=off` forces `shadow` (also over `selection.mode = two_objective`); `ORACLE_MARKET_AUTO_PROMOTE=off` discards every promotion. Accepted off values: `off`, `0`, `false`, `no`, `shadow`, `disabled`. Today (10-18 evidence) n=101, ROI -2.26% -> `shadow`.

**Weighted evidence (the gate).** For each applicable group `w = quality[group] × n/(n + n_k)` with `n_k = 4` and `n` = the smallest sample behind an applicable member family (a group is green only when every member is). `support = Σ w·vote / Σ w`, vote +1 green / −1 opposing / 0 neutral. Quality: SeasonTable/Season/SeasonVenue/xG 1.0, Recent5/Recent10 0.8, ShotsProxy 0.6, H2H/Table 0.5, Context 0.0. The gate is unchanged (STRONG or SUPPORTED, 0 opposing) plus `support ≥ selection.min_support` (0.6). 2/2 and 3/3 now compete on equal terms, and corners can win.

**Selection probability.** Until the owner approves the Benter calibration (`benter.ev_gate_flip_approved` and a fitted `source="outcomes"`): `p_sel = fair + 0.5 × (p_vote − fair)`. After approval: `p_sel = c`. Push markets keep the push share separate (`p_push`) and use the push-aware EV/Kelly form.

**Singles / board.** `p_sel` is P(win | no refund) (the goal-market `p` divided by `1 − p_push`), so `p_win = p_sel·(1−p_push)`, `p_loss = (1−p_sel)·(1−p_push)`, and a push returns the stake (log term 0). `f = min(0.05, 0.25 × push_aware_kelly(p_win, p_push, odds))` with `push_aware_kelly = (p_win(o−1) − p_loss)/(o−1)` floored at 0; `G = p_win·ln(1+f(o−1)) + p_loss·ln(1−f)`; `EV = p_win(o−1) − p_loss` (= `p_sel(1−p_push)·o + p_push − 1`, the engine's EV); score `= G × r_m`. A candidate with `G ≤ 0` can never be chosen. `r_m = clip(1 + brier_skill, 0.5, 1.0)` once `method_state.market_reliability.<family>.n ≥ 150`, else 1.0. **No change writes `method_state.market_reliability` yet and the live call sites pass no state, so `r_m = 1.0` for every market until a future change adds that writer.** Tie-breaks: support, then `p_sel`, then today's `rank_R` tail (priority, DQ, eventId, canonical index).

**Accumulator legs.** Within a slip, a fixture's leg is the slip-eligible market with the highest `p_sel × r_m` among legs with `EV(p_sel) ≥ 0`; ELITE applies `slips.elite.p_vote_min` to `p_sel`. Fixtures are ranked by `p_sel × r_m`, then `G`. `p_joint` and the joint odds are shown on every slip in the HTML "Book now" strip.

**Exposure cap.** New contract keys `slips.max_slips_per_fixture: 3` and `slips.fill_priority` (`ELITE_BANKERS`, `TOP39`, the four themed slips, `MORNING_KO`, `EVENING_KO`, then `GOALS_ONLY`, `BTTS_GG`, `CORNERS_OVER`). Slips are built in priority order under one usage counter; a fixture already in 3 booked slips is skipped and the slip takes its next-ranked fixture. A short slip is reported, never padded. The cap is live in shadow mode; the same assignment is recomputed by `directive_audit` and the verifier.

**New contract keys.** `selection.{mode, auto_flip, auto_flip_min_n, auto_flip_min_logloss_gain, auto_flip_min_roi, n_k, default_n, anchor_alpha, min_support, kelly_fraction, kelly_cap, reliability_min_n, reliability_clip, quality}`, `slips.{max_slips_per_fixture, fill_priority}`. Each REQUIRED_PATHS entry has an APPROVED pin. `tools/oracle_verify/selection_score.py` mirrors every formula; the engine stamps `support`, `p_sel`, `growth`, `r_m` and `group_n` on every candidate record so parity is checkable from one document.

- **§23.14a Amendment 2026-10-18 (automatic EV-gate flip; METHOD_VERSION unchanged).** The `p_vote` → `c` pick-gate flip (§23.10 D3, §23.11 D2) no longer needs the owner flag. Every nightly fit (`tools/settlement/gate_flip_backtest.py`, called by `fit_method_state.py`) sorts the settled outcomes by kickoff, fits Benter on the earliest 70 % and judges it on the latest `benter.ev_gate_flip_auto.eval_fraction` (0.3), and stamps `method_state.ev_gate_flip = {approved, reasons, n, n_eval, logloss, brier (p_vote / c / fair), logloss_gain, picks, roi, train_fit, thresholds, data}` (written only once n ≥ `outcomes_min_n`). `approved` needs all of: n ≥ 1500; ≥ 1000 out-of-sample rows; ≥ 30 out-of-sample p_vote-gated picks; log-loss(p_vote) − log-loss(c) ≥ 0.002; picks passing EV ≥ 0 on c / on p_vote ≥ 35 % (the board must not be emptied); ROI(c-gated) − ROI(p_vote-gated) ≥ −0.02. While the previous fit was approved the bars relax by `hysteresis` (stay-on bars 0.0 / 25 % / −0.05). Engine `ev_gate_decision` and verifier `ev_gate_on_vote` (and both `selection_score.calibration_approved`) read c only when the Benter fit is live AND (`benter.ev_gate_flip_mode` = `on` or legacy `ev_gate_flip_approved` = true, or mode `auto` with the stamped block approved, consistent with its own numbers and clearing the current contract bars); `ev_gate_flip_mode` = `off` is the emergency stop; any missing/corrupt block is p_vote. `census.ev_gate_source_reasons` / `method.ev_gate_source_reasons` say why; the verifier's `ev_gate_flip` output flags a stamped/recomputed mismatch. Learning rows now carry `p_vote`. First run on the staged WS2d outcomes (11,044 rows): c beats p_vote by +0.0030 log-loss, but 0 of 26 p_vote-gated eval picks pass on c, so `approved = false` and the gate stays on p_vote.

### 23.15 Amendment 2026-10-19.2 (Under 3.5 / 4.5 need a low-scoring game)

Normative profile only (the screen runs on the seven path; `rank_R` is the seven key); the reference profile and the frozen 2026-10-09 replay are unchanged. Engine (`market_sop.screen`, `directive_select.rank_R`) and verifier (`oracle_verify/sop.screen`, `slips7.rank_key`, `selection_score.leg_priority`) implement each rule independently.

**Why.** The owner reported that Under picks were heavy-scoring games. A probe of every graded Under 3.5 / 4.5 candidate 2026-10-11…10-18 (2,176 rows) found that the legs were chosen where ORACLE's goal estimate sat furthest *below* the bookmaker's, not where games are low-scoring, and in those games the market was right: hit rate 0.656 against a market fair of 0.683; on eligible Unders the model said 0.786 but they hit 0.676 (market 0.704); the median market-implied total of the Under picks was 2.94 to 3.17 goals (not low); on 2026-10-18 22 of 43 graded Under legs won (ROI −27.5 %) and the 21 losers averaged 5.2 goals. Causes: (1) the Under screen had only the season-vs-recent slump test, no low-scoring test (Overs get attack-side checks, Unders none); (2) the empirical rule fails a leg only when the record clearly contradicts the price (`emp ≤ fair − 0.10`); (3) eligibility reads `p_vote ≥ 0.5` and `g ≥ 0.03`, not the market fair; (4) `rank_R` ranks on `−g` (biggest model-vs-market gap) before `p_vote`, and gave goal-rich fixtures extra priority even for Unders; (5) the market-anchored `p_sel` exists but `selection.mode` is `shadow`.

**Rule 1, `LOW_ENV` SOP screen (`P.sop.under_env`).** For `ou_u35` / `ou_u45` only, with `enabled = true`: the leg fails (reason `LOW_ENV`, detail `sop_detail.LOW_ENV = {fair, fair_min, season_total, recent5_total, family_total_max, failed_on}`) when
- its de-vigged market fair < `fair_min[id]` (Under 3.5 **0.69**, Under 4.5 **0.76**), or
- the Season family's expected total `lh + la` > `family_total_max[id]` (**2.6** / **3.0**), or the Recent5 family's does, or
- either family is missing (no evidence of a low-scoring game = no Under).

Boundaries pass. The families are the fixture's built, calibrated families (§6.4, the same `lh`/`la` the grids use and `record.families` reports). The screen does not depend on the recent rows, so it binds on short data too. Other Unders (team Unders, BTTS-No, half Unders, `bhu15_no`) are untouched. `census.under_env = {checked, failed, failed_fair, failed_season, failed_recent5}`. A caller that passes no family view at all (unit callers) gets `na`; the live scorer and the verifier always pass the families.

**Rule 2, Under gap cap (`P.gates.under_gap_max` = 0.10).** In `rank_R` (and the verifier's `R`), when an Under 3.5 / 4.5 leg's vote gap `g = p_vote − fair` exceeds the cap, the leg ranks at the cap: `g → under_gap_max` and `p_vote → fair + under_gap_max` (the market-anchored probability at the cap). A large disagreement with the market is therefore never rewarded, and among capped Unders the one the market rates highest ranks first. Eligibility (`|g| ≤ veto_abs_gap`, `g ≥ edge_min`, `p_vote ≥ p_min`) and the displayed `p_vote` are unchanged; the capped values appear in the pick's `rank.key`. (Simplest consistent reading of "rank on `p_sel`": `p_sel` itself is unchanged and still drives only the shadow two-objective score.)

**Rule 3, no goal-rich bonus for Unders.** The `priority` component of `R` (2 goal-rich, 1 senior, 0 otherwise) is computed per leg: an Under 3.5 / 4.5 leg in a goal-rich fixture gets the senior level (1, or 0 when thin). Other markets keep 2. The `rank_R` tail used by the shadow two-objective score follows the same per-leg priority.

**Evidence (backtest on the probe CSV; universe = legs that shipped: pick, board or slip; train = days ≤ 16, test = days 17 to 18; ROI = flat 1-unit P&L per leg; "heavy losses" = Under 3.5 legs with ≥ 4 goals, Under 4.5 with ≥ 5).** Reproduce with `py -3 tools/under_env_backtest.py --csv <under_rows.csv>`:

| Split | Rule | n | hit | mean fair | ROI | heavy losses |
|---|---|---|---|---|---|---|
| train (10-11…10-16) | baseline | 51 | 0.706 | 0.676 | +3.4 % | 15 |
| train (10-11…10-16) | §23.15 LOW_ENV | 13 | 0.692 | 0.734 | −11.2 % | 4 |
| test (10-17…10-18) | baseline | 193 | 0.663 | 0.672 | −7.3 % | 65 |
| test (10-17…10-18) | §23.15 LOW_ENV | 62 | 0.790 | 0.782 | −3.2 % | 13 |

On all 2,176 candidates (shipped or not): test baseline n=1,581 hit 0.657 ROI −9.8 % → rule n=267 hit 0.798 ROI −5.6 %; train baseline n=595 hit 0.655 ROI −7.7 % → rule n=87 hit 0.747 ROI −8.9 %.

**Honesty caveat.** Only 8 days of data. No rule tried makes Unders profitable: the rule raises the hit rate and cuts heavy-goal losses, but its kept legs still lose money at the booked prices, and the two splits disagree on the ROI direction (better on test, worse on the small train split). The backtest is a filter on legs that shipped under the old rules; it does not re-run selection, so the markets that replace the refused Unders are not measured here. The thresholds are a first estimate: **re-check every threshold (`sop.under_env.*`, `gates.under_gap_max`) after ≥ 150 more settled Under 3.5 / 4.5 legs**, with `tools/under_env_backtest.py` on a fresh export.

**New contract keys.** `sop.under_env.{enabled, fair_min, family_total_max, _doc}`, `gates.under_gap_max`; each has a REQUIRED_PATHS entry and an APPROVED pin. New reason code `LOW_ENV` (report text: "the bookmaker and the season and recent form do not show a low-scoring match for this Under").

---

### 23.17 Amendment 2026-10-19.4 (close-out part 2: automation, data honesty, report weight)

This section is normative and supersedes only the clauses it names. **METHOD_VERSION stays
`2026-10-19.3`**: every change below is shadow-only or display-only, so no real-slip pick moves.

**D3 automation - the themed slips promote themselves.** `promotion_report.py` computes
`slip_promotion` for every slip whose `slips.booked.<NAME>` is false. A slip is `ready` only when
**every** market that declares it in `markets.<id>.slip_eligible` qualifies on the §23.13 bar
(>= `markets_promotion.min_n` settled rows, model log-loss below the market's de-vigged fair,
ROI >= `min_roi`, no `promotion_hold`); a slip with **no** declared members is never ready. The
nightly loop writes the block into `contract/method_state.json` with `data_window` and a sha256
of the decision; the engine's `selection_score.booked_by_default` reads the stamp, and the
verifier's `slip_promotion.check_block` re-checks its shape and internal consistency. A missing,
hand-edited or inconsistent stamp leaves the slip **unbooked** (fail-safe). The contract flag
`true` remains the owner's standing override.

**WP-3.5 - a missing league baseline is not-applicable.** The count markets no longer fall back
to the two teams' own recent averages. Each stat reads its own `stats.league` key
(`corners_avg`, `cards_avg`, `offsides_avg`, `fouls_avg`, `shots_avg`, `sot_avg`, `yellow_avg`,
`red_avg`), divided per team (1H stats by four). A missing key is recorded in
`counts.not_applicable` with the missing key named; the stat produces no candidate. The lake
referee store is **opt-in** via `ORACLE_REFEREE_STORE`; without it only the sidecar's own
referee block is used, so a sidecar yields the same board on every machine. When set, the path's
sha256 is stamped as `referee_store_sha256`.

**WP-3.7 - the specials settle through writeback.** `writeback.grade_row` now forwards every
count field (`corners_1h`, `cards`, `cards_1h`, `yellow`, `red`, `offsides`, `fouls`, `shots`,
`sot`) into `grading.MatchResult`; before this, every specials row hit "count absent" and could
never settle, so the SPECIALS slip could never promote. A half-scoped **count** market (1H cards,
1H corners) is graded from its own 1H count and no longer requires the half-time goal score.

**WP-3.2 - the six graded-but-unpriced markets are priced.** On the same Dixon-Coles half grids:
`tth_2h_o15` / `tta_2h_o15` ("2nd Half - Home|Away Team Total", 1.5), `cs_1h_h` / `cs_1h_a`
("1st Half - Home|Away Clean Sheet"), and `hsh_home_*` / `hsh_away_*` ("Home|Away Highest
Scoring Half", 1st half / 2nd half / Equal) - each a team's OWN 1H vs 2H goals, not the match
total. Real feed names and outcomes were read from the archived 2026-10-18 sidecar. Three
grading rules the contract claimed but did not have were written with the pricers: first-half
clean sheet, 2nd-half team totals, and the 2nd-half / Equal outcomes of a team's highest-scoring
half. `wtts` stays **excluded**: "Which Team To Score" is a FOUR-way book and the engine's de-vig
knows only two- and three-way books, so pricing it would invent a fair probability.

**WP-3.9 - a shadow market binds exactly or not at all.** `apps/booking/test/fixtures/shadowMarkets.json`
is the captured table (market -> real SportyBet id + specifier, 2026-10-18, sha256 pinned). A
vitest asserts, per market, that `mapMarket` returns the exact real name or `null` - never a
different market. Team-level and 1H count markets without a proven side encoding are refused,
which is deliberate: a wrong ticket is worse than no ticket.

**WP-6 - report weight and phones.** Above 60 picks, a pick that is in **no booked slip** gets a
compact card (Rules + booking facts); a booked pick keeps the full four-table audit card. The
402-pick board that was 4.2 MB drops to roughly a fifth. `.tblwrap` is now the scroll box on
every viewport (`max-height: 70vh; overflow: auto`), so sticky headers work on a phone.
`RENDERER_VERSION` is `directive-5`. `WP-6.1`'s 300 KB target is **not** met at ~35 booked picks:
the audit tables the owner reads are the floor; the per-pick guard stays.

**Still pending and why.** `3.3` (align the IM and MS half-grid pricers) needs >= 150 settled
shadow rows before a decision is evidence-based; the two models are known to differ by up to 2.8
pp on `hsh_eq`. `3.4` (an independent verifier that prices the shadow rows) is a dedicated module,
not a copy of the engine. `5.4`'s E2/ShotsProxy possession-share modelling and `5.5`'s
SeasonVenue/ShotsProxy automatic vote switches need their own PR: they change the evidence-group
structure, and half-wiring that is worse than not wiring it. `WP-4` waits on captured `match_details`
documents and SportyBet's login-gated rule text; `WP-7` fills forward, day by day; `WP-9.4`
waits for the two-week soak; `WP-10.4` is tomorrow morning's board.



### 23.16 Amendment 2026-10-19.3 (close-out: owner decisions D1-D4/D6)

This section is normative and supersedes only the clauses it names. METHOD_VERSION `2026-10-19.3`.

**D1 - goals are not capped; the best legs rank first.** `slips.cap_exempt` = `GOALS_ONLY`, `BTTS_GG`, `CORNERS_OVER`. The fixture exposure cap (`slips.max_slips_per_fixture` = 3) counts only NON-exempt slips; an exempt slip is never refused by the cap and never increments the counter. Inside an exempt slip the per-fixture leg and the slip order are `p_sel x r_m` (ties: growth, weighted support, then the deterministic rank_R tail). `ELITE_BANKERS` and `TOP39` keep first claim on the best fixtures through `slips.fill_priority`; no leg is dropped because of the cap in an exempt slip.

**D2 - fill order.** `ELITE_BANKERS`, `TOP39`, `GOALS_ONLY`, `BTTS_GG`, `CORNERS_OVER`, then the four themed slips (`HALVES`, `DEFENCE`, `RESULTS`, `SPECIALS`), then `MORNING_KO`, `EVENING_KO`. The cap applies only to the non-exempt slips in that order.

**D3 - themed slips book only once promoted.** `slips.booked.<NAME>` is `false` for `HALVES`, `DEFENCE`, `RESULTS` and `SPECIALS` at this version. A false flag makes `slips_meta.<NAME>.book_by_default` false: the engine still computes the slip and the HTML shows it, but the booking layer does not book it and the delivery caption omits the line entirely. The nightly `promotion_report.py` may set the flag true only when every member family clears `markets_promotion` (>= 150 settled rows, model log-loss below the market's, ROI >= 0); a later failure may set it false again. The seven core slips are always booked.

**D4 - a Recent10 corner group needs a season-level partner.** `corners.slip.require_non_recent_group` = true. A corner pick (the live Overs and the full-time extras) needs at least one season-level group (`SeasonTable`, shrunk or not) in addition to `min_groups`; Recent5 + Recent10 alone is refused with `needs a season-level corner group` (the extras use reason code `f`). The rule also needs the corners to be rich, as before.

**D6 - the selection auto-flip is hardened.** `selection.mode = rank_R` is a TRUE off switch (no auto-flip, no shadow choice). `shadow` auto-flips only on a stamped `method_state.selection_backtest` block that clears `selection.auto_flip_bars`: >= 14 distinct graded days, >= 1,500 paired decisive fixtures, overall AND chronologically held-out (newest 30% of graded days) log-loss gain and ROI at or above their floors, a `data_window` and `data_sha256` present, and an `approved` flag that follows from the block's own numbers and stamped thresholds. Hysteresis relaxes the continuous bars while the flip is already on, so one marginal day cannot flip it back and forth; the same check can flip it back. `ORACLE_SELECTION_AUTO_FLIP=off` still forces `shadow`. The verifier re-checks the stamped numbers and never re-fits. The writer stamps the exact `thresholds` it used, including `stay_on`.

**WP-3.6 - one leg per fixture everywhere.** Every slip, `SPECIALS` included, holds one leg per fixture. The `DEFENCE` Over/Under no-op block is deleted (it never changed a leg); two correlated specials legs on one match are declined rather than modelled. The engine and the verifier mirror the rule.

**Compatibility.** The frozen 2026-10-09 reference profile is unchanged (D22): it never reads `selection`, `market_promotion`, the themed `booked` flags or the cap exemption. The normative golden replay is byte-identical.

## HFPTS engine (2026-10-29)

The deprecated Python engine (`tools/oracle_engine/`, sections 23 to 23.16 above) is replaced as the daily selector by `tools/hfpts_selection_engine.py`, the Highest Frequency Patterns, Trends and Signals engine. Plain English: it blends the market price with every frequency and rate source for a fixture, keeps a pick only when the stats-based chance beats the de-vigged price by at least 2 points, and picks one market per fixture. Owner decisions: the "Opus analyst" is renamed the **Sonnet verifier** (`claude-sonnet-5-5`, verdicts KEEP / MODIFY / REMOVE; it may tighten a verdict but never overturn a deterministic hard REMOVE; off by default); **Top best 39 becomes Top best 40** (slip key `TOP39`, 40 legs, exempt from the per-fixture slip cap); each bookable slip gets a **Core** code (`<KIND>_CORE`: the top legs until the chance that all win falls below 5%, or 15 legs) next to its **Full** code, with the cumulative P(all win) and combined odds shown per slip. The old engine stays as an automatic one-shot fallback. Maths: `.claude/skills/highest-frequency-patterns-trends-signals/SKILL.md`; SOP: `workflows/hfpts_engine.md`; output contract: `docs/method/HFPTS_ENGINE.md`.
