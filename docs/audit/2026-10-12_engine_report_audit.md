# ORACLE engine + HTML report audit, why the 2026-10-11 picks were long-priced

Date: 2026-10-12. Branch `bugfix/audit-1012` (worktree `wt-audit-1012`, based on `feature/directive-method`).
Live checkout read-only; no services touched, no Telegram, no bookings, no state-changing git there.
Numbers: `docs/audit/2026-10-12_engine_report_audit.json` (machine-readable, every table below).

Plain-English glosses used throughout:
**fair** = the bookmaker's price with its margin removed (the market's own chance; Shin method).
**p** = the probability ORACLE ships after its §16.4 "recalibration". **p_raw** = before recalibration.
**edge** = p − fair (how much ORACLE thinks the market is wrong). **green group** = a group of data sources
(SeasonTable, Recent5, H2H, xG) whose own p is at least fair + 2 points. **STRONG** = passes every gate.
**hit** = won (pushes/voids left out). **ROI** = flat 1-unit profit per bet (push refunds).
**CI** = 95% interval (Wilson for rates, fixture-clustered bootstrap for differences). **n is small (2 days): read every CI.**

## 0. Data and reproduction

- Scores: SportyBet factsCenter per-event feed, fetched 2026-10-11T23:08Z (probe scripts re-pointed to
  `.tmp/aud/`): 2,095 finished, 25 in play, 13 void, 84 not started, 6 anomalies.
- 2026-10-11 (delivered, METHOD 2026-10-11.1): 91 picks, **81 settled** (6 still in play in the Americas,
  3 not started, 1 ended without a score). 2026-10-09: the §16 replay (`e16_norm`, same METHOD, not delivered),
  76 picks, all settled. **No method file exists for 2026-10-10 or 2026-10-12** (the new engine did not run on
  10-10; 10-12 has not run yet), so "last 3 days" = these 2 days.
- Every scored candidate (not only picks) was graded with `tools/settle_daily.py --learning` on its booked
  outcome: 7,836 settled eligible candidate rows (selectable, not restricted), 157 settled picks (145 decisive).
- Scripts: `.tmp/aud/{main_analysis,counterfactual,evgate,anomalies,green_info,family_tilt,html_check}.py`.
  `counterfactual.py` re-implements §8.2 choice from the stored candidates and reproduces the shipped picks
  exactly (167/167), so its alternative rules are measured on the engine's own numbers.

## 1. Bottom line (ranked by evidence)

1. **Root cause of the high odds = the §16.4 recalibration, amplified by the green-flag margin and the EV gate
   (high confidence).** The slate fit `logit p' = b·logit p_raw` with b ≈ 0.66 (class R) / 0.68 (class G)
   pulls every probability toward 0.5 while `fair` is left untouched. Result on 7,475 settled candidates:
   p − hit = **+6.2 pts at fair 0.2 to 0.3, +5.9 at 0.3 to 0.4, +4.6 at 0.4 to 0.5, −0.8 at 0.5 to 0.6, −3.9 at 0.6 to 0.7,
   −8.8 at 0.7 to 0.8**, whereas p_raw − hit stays within −3.0…+2.7 and fair − hit within −1.9…+2.2.
   So underdogs (long odds) get inflated p and "edge", favourites get deflated. The same transform is applied
   to each family before voting, so green flags follow: a family votes green on **65 to 73 % of candidates with
   fair < 0.45 but only 16 to 25 % with fair ≥ 0.55** (raw gap only +0.7…+2.7 pts; recalibrated gap +5…+6 pts).
   With p ≥ 0.50 also required, the only place both can pass is fair 0.40 to 0.50, i.e. odds ≈ 2.0 to 2.4 , 
   exactly where 91 of 157 picks sit. Counterfactual with b = 1 (no recalibration, same rules): 168 picks,
   bands 77 / 56 / 35 (<1.6 / 1.6 to 2.0 / 2.0 to 3.0) instead of 28 / 43 / 96.
2. **No selection rule tested earns money, because the model adds no information beyond the market (high
   confidence).** Logistic fit on all settled candidates: weight on the market 1.02, weight on ORACLE's
   deviation from it **−0.10 (CI −0.46…+0.17)**. Brier: p 0.2355, p_raw 0.2376, fair **0.2265** (market best).
   Picks: hit 51.7 % [44, 60] vs promised 60.0 % vs fair 48.4 %; ROI −0.8 %. Edge size does not predict
   hits (edge 0.08 to 0.12: 51.5 %; 0.12 to 0.15: 50.0 %), and 76 of 157 picks have edge ≥ 0.12, just under the
   0.15 veto: the engine selects where it disagrees most with the market, i.e. where it is most wrong.
3. **The owner's observation is right about hit rate, not about money.** Lower-odds alternatives in the same
   fixture did hit more often, but paid less, and ended at the same ROI (table §2). For accumulators the hit
   rate is what matters, so the long-odds skew directly cuts every slip's chance.
4. **"More green groups = better" is not supported by these 2 days**, and the implementation makes it worse:
   with 0 groups against, hit − fair is +2.2 pts at 2 green groups (CI −2.4…+6.8) and **−3.1 at 3 green
   groups (CI −8.2…+2.2; mean odds 2.43)**. Picks: 2 green 57.1 % (fair 51.3 %), 3 green 48.9 % (fair 46.7 %).
   With raw votes (b = 1) the 3-group bucket is still −6.6 (CI −13.3…+0.9). Honest reading: the principle is
   unproven (no information beyond price either way), and the recalibration turns "most green groups" into
   "longest odds".
5. **One clear code defect (fixed):** the TypeScript live re-price read the method's p (conditional on no push)
   as P(win ∪ push) and dropped 6 valid AH ±1 / Over 3 / DNB rows from the 10-11 board ("33/39" instead of 39).
6. **Report anomalies** (fixed or proposed): 731 "NO BET" tile vs census 176; no odds information anywhere;
   slip "Our chance"/"Return if our chance is right" computed on planned legs while the code row shows the
   booked total; "Shortest-priced" Bankers are not the shortest-priced picks.

## 2. Key numbers

### 2a. Hit rate by odds band (settled, both days)

| Odds | Picks: n dec, hit [CI] | fair | ROI | STRONG candidates: hit / fair / ROI | All candidates: hit / fair / ROI |
|---|---|---|---|---|---|
| < 1.60 | 26, **65.4 %** [46, 81] | 65.7 % | −6.3 % | 67.2 % / 65.8 % / −3.8 % (n 58) | 68.1 % / 67.7 % / −5.3 % (n 3,455) |
| 1.60 to 1.99 | 35, **54.3 %** [38, 70] | 51.2 % | −1.2 % | 48.8 % / 52.0 % / −11.8 % (n 82) | 51.2 % / 52.3 % / −9.0 % (n 1,688) |
| 2.00 to 2.99 | 84, **46.4 %** [36, 57] | 41.8 % | +0.9 % | 47.5 % / 42.0 % / +3.0 % (n 122) | 37.7 % / 38.0 % / −9.2 % (n 2,058) |
| ≥ 3.00 | 0 |, |, | 0 | 28.5 % / 28.9 % / −11.4 % (n 274) |

By day (picks, <1.6 / 1.6 to 2.0 / 2.0 to 3.0): 10-09 66.7 / 35.7 / 45.7 %; 10-11 64.3 / 66.7 / 47.4 %.

### 2b. Picks vs a lower-odds candidate of the same fixture (paired, same fixtures)

| Alternative definition | fixtures | pick hit / alt hit | paired hit diff [CI] | paired ROI diff [CI] |
|---|---|---|---|---|
| lower odds, also STRONG | 46 | 44.2 % / 54.3 % (alt odds 1.67) | **+9.3 pts [+2.3, +18.6]** | −2.7 [−19.0, +16.1] |
| lower odds, ≥ pick's green groups, 0 against | 95 | 49.4 % / 57.4 % (alt odds 1.61) | +7.0 [0.0, +14.0] | −8.3 [−20.8, +5.7] |
| lower odds, ≥ 2 green, 0 against | 119 | 48.1 % / 57.3 % | +8.5 [+1.9, +15.1] | −8.4 [−20.8, +4.6] |

45 of 157 picked fixtures had a lower-odds STRONG candidate with at least as many green groups, it lost only
on group share, edge or p in the `K_m` tie-break.

### 2c. Counterfactual selection rules (picked fixtures; each chooses within the fixture's STRONG set)

| Rule | odds bands (167 picks) | settled hit | fair | ROI |
|---|---|---|---|---|
| current `K_m` (green, share, edge, p) | 28 / 43 / 96 | 51.7 % | 48.4 % | −0.8 % |
| **L: max green groups, then lowest odds** | 49 / 48 / 70 | **54.7 %** | 52.2 % | −1.4 % |
| lowest odds STRONG | 49 / 48 / 70 | 54.7 % | 52.3 % | −1.6 % |
| max p STRONG |, | 55.1 % | 52.2 % | −0.9 % |
| no recalibration (b = 1), `K_m` | 77 / 56 / 35 (168 picks) | 57.1 % | 57.4 % | −4.7 % |
| no recalibration, rule L | 128 / 28 / 12 | 60.5 % | 64.9 % | −10.7 % |
| §17 shrink-to-market, w = 0.15 | **0 picks** |, |, |, |

Rule L vs current: 47 of 157 picks change; paired hit **+2.8 pts [+0.7, +5.5]**, paired ROI −0.6 [−5.2, +4.7].
Both days point the same way for hit rate (10-09 48.6 vs 47.2 %; 10-11 60.5 vs 56.2 %).
"Require p ≥ 0.55 at odds ≥ 2.0": kept legs hit 59.3 % vs dropped 40.7 %, but ROI flips sign between days
(10-09 kept −13.3 % vs dropped −1.1 %; 10-11 +16.9 % vs −18.4 %), not a stable money rule.

### 2d. Other measured effects

- **EV gate (Benter c, α = β = 0.5) kills low odds:** of candidates passing edge/p/veto, it removes
  **68 to 75 %** below 2.0 but only **18 to 25 %** at 2.0 to 3.0. With c ≈ halfway between p and fair, EV_gate ≥ 0
  needs edge ≈ 2 × (1/odds − fair) ≈ 2 × 4.4 pts ≈ 9 pts, which mostly the recalibration-inflated long sides reach.
- **Shin vs proportional fair:** fair_prop − fair_shin = −0.9 pts below 1.6, +0.8 pts at 2.0 to 3.0, adds
  ~1.7 pts of relative edge to long odds; same direction, small. No pick depends on it (0/167 fail edge with
  proportional fair).
- **Closing-line drift (picks with a closing price, n 79):** mean closing/booked −1 = +0.65 % (slightly
  stale/against us). Price shortened toward the pick: hit 70.8 %, ROI +24 % (n 28); lengthened against it:
  42.9 %, −14.8 % (n 29). The market's late move is the best signal seen in these data.
- **Clusters:** AH plus-lines over-rated (AH picks 44.0 % vs fair 46.8 %, ROI −12.5 %; Away (+1.5) 2/7,
  Away (+1) 3/8 + 3 pushes); Over/Under picks 55.3 % vs fair 46.5 %, ROI +8.8 % (n 38). Both inside noise.
- **Evidence groups:** no Season/Table double count at group level (a group is green only if every member
  is), but Table is the most long-shot-tilted family (green on 73 % of fair < 0.45 candidates). H2H green on
  favourites: hit − fair −6.4 pts (n 581). Context is display-only (0 votes), as §16.2 requires.

## 3. Engine anomaly checks (§C)

| Check | Result |
|---|---|
| p, p_raw, fair, push in [0, 1]; `edge = p − fair`; `ev = p(1−Q)o + Q − 1`; `c` (Benter); `ev_gate = c(1−Q)·o_book + Q − 1` | **0 violations** over every candidate of both days |
| picks with p·odds or push-aware return ≥ 1.30 | 0 (pick EV: min 6.0 %, median 14.0 %, max 28.6 %; mean claimed edge 11.7 pts) |
| picks with fair < 0.35 | 0 (13 picks with fair < 0.40, all 2 to 3 green groups) |
| identical (λh, λa) in two families | 0 records |
| picks without `leagueId` / on the global μ | 0 / 0 (17 league names map to >1 leagueId and are grouped apart, as §9.5 requires) |
| first-half share clamp [0.40, 0.50] | 51 records at 0.40, 32 at 0.50, of 267 (31 % clamped), informational |
| `book_as` vs pick side/sign, all 91 picks | 91/91 consistent; 10 Away O/U Over 0.5 booked as `Goal Bounds - Away 1-3+` (better-price equivalence, §5.5, by design) |
| booked legs: bound market == `book_as` | 125/125; bound odds vs analysed +0.86 % mean (−2.6 % … +9.3 %) |
| **TS re-price (R8) push convention** | **defect, fixed**, see §4 |
| TS `pushProb` recovered from (p, ev, odds) | 2 board rows disagree with the engine's push (Mallorca AH +1: 0.06 vs 0.24; Westerlo Over 3: 0.05 vs 0.18). Consumer is the legacy slip policy only; not changed (see proposal 6) |

## 4. Defect fixed (with regression tests)

**F1, live re-price dropped valid push-capable rows.** `packages/runtime/src/top39Pipeline.ts` (re-price
call) passed the directive row's `p` = P(win | no push) (METHOD §4.7) into `RepriceRow.pShip`, which is
documented as P(win ∪ push). The push-aware EV became `p·o − 1 − Q(o−1)` instead of `p(1−Q)o + Q − 1`.
On 2026-10-11 it dropped Rennes AH +1, St. Gallen AH +1, IK Start Over 3, Babelsberg DNB, Morrinhos DNB and
Aachen DNB at "live EV −2.3 % … −16.3 %"; their method EV at the live price was +8.4 % … +19.1 % and the
spec EV gate (c-based) +0.1 % … +7.0 %. Effect: the board/top39 and the title showed 33 instead of 39 rows
(the booked directive slips were not affected, booking runs its own spec-compliant live check).
Fix: `reprice.ts:directiveWinOrPushProb` converts `p·(1−Q) + Q` for directive rows only (legacy rows unchanged).
Tests: `packages/runtime/test/reprice.test.ts`, new block pins the real Babelsberg numbers (raw p reproduces
the −16.33 % drop; converted p gives +8.39 % = method EV and keeps the row).

**F2, report: NO BET tile mixed populations.** `render_directive.py:render_header` printed
"731 matches with NO BET" (all non-picks, including 439 started and 116 too-little-data) while the census says
NO_BET 176. Now two tiles: "matches with NO BET after analysis" and "matches not analysed (started, near the
start, or not enough data)". Test `test_header_kpis_equal_json_counts` updated.

**F3, report: odds were invisible.** New section `#odds` (`render_odds_profile`): selections per odds band
with mean market and model chance and legs per slip; "Lower odds in the same match" (pick vs the same match's
lowest-odds candidate with ≥ the pick's green groups and 0 against, and whether it passes all tests; 57 of 91
on 10-11); "Settled results by odds" from the learning file (`--outcomes`, default `.tmp/learning/outcomes.jsonl`,
"too few" below 20). Tests: 4 new in `tools/test_render_directive.py` (band counts vs JSON, the alternative
rule re-derived independently on an injected fixture, history table incl. push/restricted exclusion and
"too few", empty-history text), all STE-clean. Rendering 10-11 with it: 48 of 91 selections at ≥ 2.00.

No change under `tools/oracle_engine/**` (no arithmetic or spec-contradicting defect found there), so
`SOURCE_MANIFEST.md` and the CI lock are untouched.

## 5. HTML report review (§D), 10-11 page vs `method_2026-10-11.json`

- All 91 summary rows checked programmatically: odds, edge, EV gate, EV at our probability, green/applicable
  groups, slip membership, goal-rich badge, rank order, **0 mismatches** (the Flags column's `data-v` is a
  sort key `g + g/a`, by design).
- Title "ORACLE Daily Picks (33/39)" vs "91 selections in all": the 33 is the R8-pruned board (F1); with the fix
  it would read 39/39. The page never explains that 91 STRONG picks exist but slips hold 6 to 67 of them.
- KPI "731 matches with NO BET", fixed (F2).
- Slip value table: Bankers "Our chance 22.80 %, market 7.01 %, return if our chance is right +124.1 %" is the
  **planned 6-leg** slip at total odds 9.83, but the code row shows the **booked 5-leg** total 6.98 (one leg was
  dropped by the since-fixed "Under leg" bug). Same mismatch for every slip (Goals 39 planned / 28 booked).
- "Return if our chance is right +29,364 %" (39-acca) / "+1,162,942.9 %" (Full board) are model-product
  fantasies (model claims 1 in 5.7·10^8, market 1 in 3.1·10^12). §17.3 (other team) already removes them.
- "Shortest-priced, all sources agree": ordered by (green groups, p), not by price; 6 picks priced 1.27 to 1.55
  (e.g. Universidad Nacional Over 1.5 @1.27) are outside it while it holds legs at 1.55 to 1.56. The label promises
  something the rule does not do.
- Summary text "More green groups of sources rank first. Edge only decides between selections with the same
  support" is accurate, but nothing warned that green-group count is strongly tied to long odds (§1.1). F3 adds that.
- No odds-band summary and no settled history, added (F3).

## 6. METHOD proposals for the owner (not applied; each needs a METHOD_VERSION bump and an independent
matching change in `tools/oracle_verify`)

1. **Stop shrinking toward 0.5; recalibrate toward the market or not at all (votes and gates).**
   Issue: §1.1. Evidence: p − hit +6.2 … −8.8 pts by fair band while p_raw is within ±3; recalibrated votes put
   73 % green on underdogs. Change: §16.4 `b_k := 1` for votes until an outcomes fit exists (source
   "outcomes", n ≥ `outcomes_min_n`), or fit `logit y ~ logit fair + w(logit p_raw − logit fair)` as §17 does
   for `p_val` and use it for votes too. Expected effect (measured, b = 1): 168 picks, odds bands 77/56/35
   (vs 28/43/96), hit 57.1 % vs fair 57.4 %, ROI −4.7 % (CI wide); every slip's joint chance rises because
   mean fair per leg rises from 0.48 to 0.57. Risk: no money edge appears (model weight −0.10, CI −0.46…+0.17);
   it only removes the skew. Bump: yes (2026-10-12.x). Verifier: re-derive votes with the same b.
   Note: §17 `p_val` (other team) fixes the value gates but keeps §16.4 for votes and ranking, so the
   long-odds tilt of the green-group count and of the within-fixture rank survives §17 unless this is adopted.
2. **Within-fixture choice: among candidates with the most green groups, take the lowest odds (rule L).**
   Issue: `K_m` breaks green-group ties by share, then edge, edge is the inflated, information-free number.
   Evidence: paired hit +2.8 pts [+0.7, +5.5], ROI −0.6 [−5.2, +4.7] over 157 fixtures; 47 picks change;
   bands 49/48/70. Change: §8.2 `K_m = (|grn groups|, −odds, edge, p)` (share dropped or kept after odds , 
   owner choice). Risk: lower payout per leg; ROI unchanged within noise. Bump: yes; verifier `method.py` K_m.
3. **EV gate: drop the Benter `c` gate until (α, β) are fitted, or evaluate it on `p_val` only.**
   Evidence: with α = β = 0.5 it removes 68 to 75 % of value-passing legs below 2.0 vs 18 to 25 % above, i.e. it is a
   second long-odds filter. Change: §16.6 gate off while `benter.source = default`. Risk: more low-odds picks
   with a near-zero true edge. Overlaps §17 (gate on `p_val`); decide together.
4. **Rank across fixtures and fill slips by market chance, not by edge, after green groups** (§9.3 `K_f`:
   `(|grn|, share, priority, fair, …)`). Evidence: edge is not predictive (§1.2); fair is (Brier 0.2265).
   Expected: slips made of the highest-fair STRONG legs; 39-acca mean leg fair would rise. Bump: yes.
5. **Use the closing-line move.** Price shortened toward the pick: 70.8 % hit / +24 % ROI (n 28) vs lengthened
   42.9 % / −14.8 % (n 29). Proposal: book singles/slips as late as safely possible, and at booking drop a
   leg whose price lengthened by more than X % (today only a fall >4 % is checked, §10.7). Needs more days.
6. **Retire the legacy R8 re-price for directive boards** (top39 pruning with legacy floors 3.5 %/2 % that are not
   in the method), since booking already applies the §16.11 live-value check; and stop the TS `pushProbOf`
   recovery for directive rows (feed the engine's `push`). No METHOD change; a pipeline change.
7. **Report:** compute slip chance/return over the booked legs when a code exists (or label "planned legs");
   rename Bankers to "All sources agree, odds ≤ 1.65" or order it by odds; add the settled odds-band and
   green-group tables to the Telegram caption. No METHOD change.

## 7. What could not be verified

- 2026-10-10 and 2026-10-12 under the new method: no method file exists (engine did not run / has not run).
- 10 of 91 10-11 picks unsettled at the snapshot (6 in play, 3 not started, 1 no score); 21 corner rows ungradable.
- Out-of-sample validity: every rule above is measured on the same 2 days it was found on (167 picks,
  ~7.8 k candidates, strongly correlated within fixtures). CIs are given; none of the ROI differences is significant.
- The full Python suite, runtime typecheck/tests, biome and the STE gate results are listed in §8.

## 8. Verification

- `pnpm turbo run typecheck test --filter=@oracle/runtime --concurrency=1`, 87 files, 1,452 tests passed.
- `pnpm exec biome check` on the 3 changed TS files, 0 errors (2 pre-existing warnings, untouched lines).
- `python tools/ste_gate.py tools/testdata/ste_golden/oracle-top39-bets-2026-10-02.html.gz`, PASSED.
- `python tools/build_ste_inventory.py`, no change to `docs/evidence/STE_INVENTORY.md`.
- Re-render of 10-11 with the patched renderer: QC pass, STE errors 0.
- `python -m pytest tools -q --basetemp=.tmp/pytest_tmp_aud -p no:cacheprovider`, 4,736 passed, 37 skipped,
  1 xfailed (CI lock `tools/test_ci_lock_20261009.py` included).

## 9. Addendum, the owner's three complaints (2026-10-11 slate)

Sources: sidecar `.tmp/fixtures/sportybet_today.json` (1X2 odds, standings, last-5, goals, xG, H2H),
`method_2026-10-11.json`, settled outcomes. Numbers in the JSON under `owner_addendum`.
Scripts `.tmp/aud/{ah_audit,ah2,ah3}.py`. "Favourite" = shorter 1X2 price in the sidecar.

### 9.1 Asian Handicap: mostly on underdogs, mostly wrong

**No sign, mapping or grid defect.** Every AH rung that is the same bet as another market has the identical
model probability on every fixture of both days (p_raw gap 0.000000): Away (+0.5) = DC Draw or Away (186
fixtures on 10-11), Home (+0.5) = DC Home or Draw (129), Home (−0.5) = 1X2 Home (181), AH 0 = DNB (92 + 86);
their fair prices agree within 0.3 pts. So AH reads the same λ / Dixon-Coles grid as 1X2, and the ladder key is
correctly the home handicap (`hcp=-1` → `Away (+1.0)`; 91/91 picks, 125/125 bound legs). Pushes are handled as
the spec says (p conditional on no push; 4 of the 30 settled AH picks pushed).

**Root cause: the model compresses the strength gap between teams (high confidence, model level).** On all
10-11 candidates, by market role:

| Candidate | n | p_raw − fair | hit − fair (settled n) |
|---|---|---|---|
| AH underdog, plus line | 534 | **+4.6 pts** | **−5.5 pts** (428) |
| AH favourite, minus line | 434 | −4.9 | +4.5 (352) |
| DNB underdog / favourite | 111 / 55 | +2.3 / −5.7 | −4.0 / +6.0 |
| 1X2 underdog / favourite | 28 / 175 | +3.9 / −3.5 | +0.4 / +3.7 |

The raw model (before recalibration) rates underdogs too high and favourites too low, and the results side with
the market. Why: every family shrinks attack and defence toward the league mean while teams have played few
games (Season k = 4 after 5 to 9 games = 30 to 45 % shrink, Recent5 k = 3, H2H k = 3), and the §6.3 calibration matches
only the slate means of P(home), P(draw), P(over 2.5); it has no parameter for the spread of team strength. All
families inherit the same compression, so all vote green on the underdog's plus line → 3 green groups → top of
`K_m` and `K_f`. Within a fixture, edge then picks the rung where the compression is largest (+0.5 / +1 at odds
2.0 to 2.5) over the safer +1.5 (Rennes: +1 @2.25, edge 14.5 pts, beat +1.5 @1.74, edge 7.9 pts).

10-11 AH picks: 36 (30 plus lines, 30 on the market underdog, 7 pivots from an Under); settled 12 W / 14 L / 4 P;
hit 46 % vs fair 47 %, they lost at the market's rate, not worse. The 25 settled underdog-plus picks hit 52.4 %
vs fair 49.2 %. A counterfactual that bans underdog plus lines (same rules otherwise, both days) gives 139 picks,
hit 50.8 %, ROI −2.6 % (current 167 picks, 51.7 %, −0.8 %): **banning them does not help**; the fix belongs in the
λ model.

Five wrong AH picks and what the data said:

| Match (score) | Pick @odds; p / fair | Sidecar data | Family λ (home / away) |
|---|---|---|---|
| Rennes v Auxerre (4-1) | Away (+1) @2.25; 0.57 / 0.42 | 1X2 1.46 v 6.68; 6th v 14th of 18; ppg 2.0 v 1.2; xG 1.85 v 1.28; last-5 LLDWW v WWLLL; H2H 2-4-4 | Season 2.32/1.43, Table 2.33/1.42, Recent5 1.65/1.07, H2H 1.72/1.20 |
| Benfica v Guimaraes (2-0) | Away (+1.5) @2.10 (pivot from Under 3); 0.51 / 0.45 | 1X2 1.29 v 10.16; 4th v 14th; ppg 2.29 v 0.71; GD +15 v −3; xG 2.88 v 0.50; LWWWW v WDLDL | Season 2.43/0.70, Recent5 1.79/0.64, H2H 2.55/0.75 |
| Sparta Prague v Pardubice (2-0) | Away (+1) @2.30; 0.51 / 0.40 | 1X2 1.38 v 7.20; 8th v 14th; ppg 1.67 v 0.89; xG 2.15 v 0.90; WWWWW v WWWDL | Season 2.18/0.97, Recent5 2.00/1.52, H2H 2.77/1.40 |
| BK Hacken v Orgryte (3-0) | Away (+1.5) @2.05; 0.54 / 0.46 | 1X2 1.29 v 8.70; 5th v 15th; GD +9 v −24; xG 2.23 v 0.95 | Season 2.73/0.98, Recent5 1.82/1.06, Table 2.44/1.25 |
| Partizan v Novi Pazar (1-0) | Away (+0.5) @2.45; 0.52 / 0.38 | 1X2 1.52 v 5.30; 12th v 8th; ppg 0.89 v 1.30; xG 1.75 v 1.24; H2H 7-3 | Season 1.66/1.35, Recent5 1.79/1.36, H2H 2.04/1.03 |

In each case the data and the family λ point to the favourite, but by a smaller goal margin than the market
prices, so the plus line looks like value in every family at once (Partizan is the one case where the table favours
the away side). The data were read correctly; the model turns them into too-small goal gaps.

### 9.2 Over 1.5 was (almost) never selected

It is scored and offered: on 10-11 Over 1.5 is a candidate on 140 analysed fixtures (10-09: 44) and was picked
once on each day. Where it fails (10-11):
1. **The odds floor 1.25 removes it before scoring** on 101 of 265 analysed fixtures, and on **57 of 72 goal-rich**
   fixtures (6 more have no Over 1.5 price; only 9 goal-rich fixtures had it as a candidate).
2. **Flags fail on 135 of 140** candidates (4 more fail only the EV gate). The recalibration deflates every
   high-probability selection: Over 1.5 p − fair = **−7.1 pts** (p_raw − fair −1.9 pts), so the families vote
   neutral or opposing; at fair 0.70 an edge of +3 pts needs p_raw near fair + 10 pts.
3. It is not lost in ranking or booking: it never reaches the per-fixture comparison, and the binding
   `Over/Under total=1.5 → Over 1.5` is correct (the 10-09 pick booked).

Settled: Over 1.5 candidates hit 73.2 % vs fair 70.3 % (n 123). Below the floor, goal-rich fixtures priced < 1.25
hit **90.7 % vs fair 81.9 % (n 54, CI 80 to 96 %)**; other fixtures < 1.25 hit 69.7 % vs fair 77.6 % (n 33). One day.

### 9.3 Goal-rich fixtures got non-goal markets

10-11: 25 goal-rich picks = 12 goal markets + 11 AH + 1 DC + 1 DNB. In **12 of the 13 non-goal picks no goal
market passed STRONG** in that fixture, so ranking never chose between them. The best goal market failed on
FLAGS (7: Rennes, Benfica, Hacken, Hammarby, Slovan, Babelsberg, Tofta), P < 0.50 (3: Mechelen, St. Gallen,
Skala), VETO (San Marcos) or EV (Differdange). 3 of the 13 are pivots: the best-supported market was an Under
(restricted, D9/D10), so the spec sends it to AH. The only tie was Real Sociedad (Away O/U Over 0.5 @1.55, same 2
green groups, lost on share/edge to AH Away (+1) @1.79; the goal market won, the AH pushed). 10-09: 38 goal-rich
picks, 23 non-goal, a STRONG goal market existed in 2. Goal-rich priority is used only across fixtures (§9.3
`K_f`), never within a fixture, exactly as the spec says (D14: "never relaxes a gate"). "Goal-rich" is also wide:
tier B (slate mean ≥ 2.90 over ≥ 2 fixtures) made 72 of 265 analysed fixtures goal-rich.

### 9.4 Root causes and proposals (owner decisions, not applied)

No clear defect was found in these three areas, so no code was changed for them. Proposals, framed for the
single-pick selector (the §18 slips OVER15 / GOALS_RICH / AH already pool every candidate with their own floors):

8. **Spread calibration of team strength** (fixes 9.1 at the source). Add a gap factor to §6.3 that scales
   `log(λh/λa)` per family, fitted so the slate mean of model P(favourite) matches the market's (or fitted on
   outcomes once `method_state` has n ≥ 300). Evidence: underdog plus lines +4.6 pts too high, hit 5.5 pts below
   fair (n 428); favourite minus lines the mirror. Expected effect: fewer green votes on underdog plus lines; the
   effect on the pick list needs an engine re-run (not simulated here). METHOD bump + independent verifier change.
9. **AH rung choice: the lowest-odds rung among the rungs with the most green groups** (proposal 2 restricted to
   AH; Rennes +1.5 @1.74 instead of +1 @2.25). Measured within the proposal-2 numbers.
10. **Over 1.5 in the single-pick selector:** (a) class-G votes on raw p (proposal 1): Over 1.5 p − fair moves from
    −7.1 to −1.9 pts; (b) an odds floor of 1.10 for full-time Over lines in goal-rich fixtures only (up to 57 more
    candidates on 10-11; those hit 90.7 % vs fair 81.9 %, n 54, one day: needs more days first).
11. **Goal-rich within-fixture tie-break:** on a green-group tie, prefer a class-G candidate in a goal-rich fixture.
    Effect: 1 pick on 10-11, 2 on 10-09 (small). The real levers are proposal 1 and a narrower tier B (for example
    ≥ 3 contributing fixtures).
