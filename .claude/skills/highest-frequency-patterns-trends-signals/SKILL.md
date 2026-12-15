---
name: highest-frequency-patterns-trends-signals
description: Analyse any football fixtures odds+stats slate to output data-backed bet candidates, acca legs, or KEEP/MODIFY/REMOVE verdicts using frequency, pattern and trend signals.
---

# Highest Frequency, Patterns & Trends Signals (SFPT)

A fixture-agnostic, repeatable method for turning a daily football odds + stats snapshot into ranked, evidence-backed selections. It was built and battle-tested on a 399-fixture SportyBet slate (28 Oct 2026), then consolidated, corrected and extended into the engine in Appendix A.

Use this skill when the user:
- asks for "bet candidates", "best picks", "selections", "signals", "value" or "banker" picks from a fixtures file, folder or snapshot;
- asks for "an acca", "accumulator", "slip", "multiple" or "the top N legs";
- pastes or lists their own picks and asks you to "adjudicate", "check", "verify" or say "keep/modify/remove";
- names this skill, or "highest frequency, patterns and trends".

It produces three deliverables, chosen by the request:
1. **Candidates**: N picks (default 40), one market per fixture, spread across market families.
2. **Acca**: N legs ranked purely on hit probability, with cumulative win-probability and combined-odds maths.
3. **Adjudication**: KEEP / MODIFY / REMOVE for each user pick, with plain-football-English reasons and a data-backed replacement where relevant.

---

## 1. Directives (non-negotiable)

1. **Pre-match only.** Analyse only fixtures whose kick-off is later than *now* plus a safety buffer (default 10 minutes). Get *now* from a clock tool, never from memory. Re-check the clock immediately before delivering, and drop anything that has started.
2. **One market per fixture.** Never output two selections on the same fixture in a candidates or acca list. Correlated legs on one game break acca maths, and the user asked for it explicitly.
3. **Stats must agree with the price.** A selection qualifies only when the stats-derived hit rate beats the bookmaker's de-vigged implied probability by at least 2 points (`min_gap`). High frequency on its own is not enough; the market has to under-price it.
4. **Blend; never cherry-pick a single stat.** Every probability is a weighted blend of the market price and *all* available frequency, rate and model sources (Section 4). Quote the sources that drove it.
5. **Respect sample size.** Small samples are shrunk toward the market (two pseudo-observations) and down-weighted by reliability `n/(n+8)`. A "5/5" on five games is a lean, not a certainty.
6. **Agreement matters.** Penalise dispersion across sources. A pick where xG says 45% and recent form says 95% is fragile even when the average looks fine.
7. **Odds floor and ceiling.** Default 1.16 to 2.50. Below 1.16 the edge is usually noise and the pick adds nothing to a slip. Above 2.50 frequency signals are weak by construction. Say which floor you used, and offer to change it.
8. **Informative lines only.** Exclude trivially safe lines for candidates and accas: FT Under 4.5+, team Under 2.5+, half-time Under 2.5+, Asian handicaps beyond ±1.5, FT excluded-goals, and multigoals. They can still be adjudicated if a user brings them.
9. **Whole and quarter lines.** Price whole lines (Over 2, AH -1, DNB, No Bet) with push maths: conditional hit rate excluding the refund, the refund probability, and EV including the refund. Quarter lines are skipped by default. Never present a whole line as if it were a .5 line.
10. **Staleness.** Read `scraped_at`. If the odds are more than 3 hours old, say so prominently and tell the user to check live prices. When the user's odds differ from the feed, evaluate EV at the user's odds and mention the feed price.
11. **Volatile competitions.** Tag youth (U15-U23), reserve, academy and B-team fixtures, and exclude them from accas by default. Tag women's fixtures and keep them, noting that their samples are thinner.
12. **Honesty about accas.** Always show the cumulative probability of the whole slip landing (it multiplies). Recommend a realistic size, typically 5 to 15 legs. Never imply a 40-leg acca is likely to win.
13. **No fabrication.** Every number you quote must come from the snapshot or the engine output. If a market cannot be priced from the data, say so (verdict REVIEW). Do not guess.
14. **Plain football English.** Reasons read like a pundit with a spreadsheet: "Ried's last five all had three or more goals; the cup runs at 75% overs." Avoid jargon such as "posterior" or "de-vig" in user-facing text, apart from one short method line.
15. **Not financial advice.** Selections are probabilistic. Never promise outcomes. If the user shows signs of chasing losses or distress about gambling, address that first.

---

## 2. Workflow

Create a task list at the start (inventory → parse/filter → price → select → verify → deliver) and keep it updated.

**Step 1: Intake and inventory**
- Locate the slate. It may be a connected folder on the user's computer, an attachment, or a path. List the folder, and identify snapshot files (`*.json`, `*.json.gz`). Several files may be duplicates or successive scrapes. The engine merges them, and the newest `scraped_at` wins per `eventId`.
- Stage the files into the workspace (point-in-time copy). Never edit the user's originals.
- Peek at the structure (`events[0]` keys, the `odds` and `stats` sub-keys) to confirm it matches the data contract in Section 3. If it is a different feed, write a small adapter that maps it to the contract before running the engine.

**Step 2: Clock and filter**
- Call the clock tool and convert to UTC. Pass `--now` explicitly if the container clock might differ.
- Use the user's timezone for display (for example `--tz-offset 1` for WAT, UTC+1). Mark next-day kick-offs.

**Step 3: Run the engine**
- Write Appendix A to `sfpt_engine.py` in a scratch directory, separate from the data directory. Run it with `python3 -I`.
- `candidates`: `python3 -I sfpt_engine.py candidates <snapshots...> --out OUT --n 40 --tz-offset 1`
- `acca`: `python3 -I sfpt_engine.py acca <snapshots...> --out OUT --n 40 --tz-offset 1`
- `adjudicate`: build `picks.json` (see Step 4), then `python3 -I sfpt_engine.py adjudicate <snapshots...> --picks picks.json --out OUT`
- `keys`: list every priceable selection key for one fixture: `python3 -I sfpt_engine.py keys <snapshots...> --fixture "Home v Away"`
- A run takes about 15 seconds per 200 fixtures. Outputs are `.txt` (human lines), `.csv` and `.json` (with evidence).

**Step 4: Map user picks (adjudication)**
- Users paste picks in bookmaker wording, for example "Yes / Man City v Brighton / Home Team to Win Either Half / 1.38" or "Away (-1.0) / Venezia v Inter / Asian Handicap / 1.56". Parse each entry into `{home, away, key, odds}` using the key cheat-sheet (Appendix B).
- If unsure of a key, run `keys` for that fixture and pick the matching line.
- Team names are matched on normalised exact names (accents and case ignored). Fuzzy matching (ratio ≥ 0.6) is used only by the `adjudicate` and `keys` modes, not the run path. Use the snapshot's exact names where you can.
- When no market exists in the feed, the engine derives some (Double Chance from 1X2) and flags them `[derived from 1X2]`. Otherwise it returns REVIEW; say "not priceable from this data" rather than inventing a verdict.

**Step 5: Review the output critically**
Before you deliver, read every line:
- Does the evidence make football sense? A "5/5" on five games against a 70% xG model is fine; one source saying 100% on n=2 while xG says 40% is not.
- Are any kick-offs within about 20 minutes? Flag them.
- Is any single market family more than about 20% of the list? (Caps should prevent it, but check.)
- Are there obviously duplicated fixtures under different names or IDs? Remove them.
- For whole lines, did you state the refund?

**Step 6: Verify**
- Re-read odds for 3 to 5 picks directly from the raw snapshot (independent lookup).
- Recompute one or two quoted frequencies by hand from `recentMatchDetails` or `recentMatchDetails_long`.
- Confirm uniqueness (one pick per eventId) and that every KO is still in the future.
- For high-stakes or very large outputs, ask a fresh sub-agent to spot-check 10 random lines against the raw data, if the user permits sub-agents.

**Step 7: Deliver**
- **Candidates and accas:** one line per pick: `rank. KO(local) | Home v Away (League) | Selection @odds | stats X% vs odds Y% | 2 to 3 key signals [flags]`.
- **Accas:** add the cumulative block ("first 5/10/15/20/40 legs: P(all win) …, combined odds …") and a one-line recommendation on slip size.
- **Adjudication:** group by KEEP / MODIFY / REMOVE. For each pick give the verdict, then one or two plain-English sentences with the numbers, then the replacement (for MODIFY, or optionally for REMOVE).
- Start with two or three caveat lines: snapshot age, odds floor, the "stats vs odds" meaning, and fixtures about to start.
- Use plain text when the user asks for it; no tables in that case.

---

## 3. Data contract (observed SportyBet / Sportradar snapshot)

Top level: `{date, scraped_at (ISO Z), events[], coverage{}}`. Each event:

| Path | Meaning | Used for |
|---|---|---|
| `eventId`, `home`, `away`, `league`, `kickoff_utc` | identity & KO | filter, output |
| `odds.1x2 / ou15 / ou25 / ou35 / btts / dc / dnb / ah / ahLadder` | convenience prices | fallback |
| `odds.half.win_either_half.{home,away}.{yes,no}` | WEH | fallback when `allMarkets` lacks 50/51 |
| `odds.half.ht_ou / h2_ou / ht_team_ou / h2_team_ou / both_halves_ou` | half prices | fallback |
| `odds.combo.1x2_btts / ou_btts / 1x2_ou` | combos | fallback |
| `odds.allMarkets[] = {id, name, desc, group, specifier, outcomes[{id, desc, odds}]}` | **primary price source**: about 290 market types | everything |
| `stats.form.{home,away}.{name,last5,w,d,l,streak}` | form; `name` is the H2H naming | H2H orientation |
| `stats.recentMatchDetails.{home,away}[] = {venue, gf, ga, htGf, htGa, date}` | last ~5 results, HT score sometimes null | all goal predicates, halves |
| `stats.recentMatchDetails_long.{side}[] = {cf, ca, date}` | ~14 to 22 recent matches' corners for/against | corners frequencies |
| `stats.overunder.{side}.{total,venue}.{overXX_pct, played}`, `ht_overXX_pct`, `sh_overXX_pct`, `matches` | season O/U rates (FT, 1H, 2H) | totals, halves |
| `stats.scoringConceding.{side}.{total, home, away}` | btts_rate, failed_to_score_rate, clean_sheet_rate, scoring_1h_rate, goals_1h/2h_avg, conceded_1h/2h_avg, matches | BTTS, team goals, halves, venue model |
| `stats.recentGoals.{side}.{scored_avg, conceded_avg, n}` | last-5 goal rates | form-goals model |
| `stats.h2h.matches[] = {home_team, away_team, home_goals, away_goals, date}` | head-to-head | H2H frequencies (oriented by name) |
| `stats.league = {matches, goals_ft_avg, goals_p1_avg, goals_p2_avg, over{"0.5".."5.5"}, btts_rate, corners_avg, cards_avg, ...}` | competition baselines | league priors, 1H share |
| `stats.recentCorners / recentCornersAgainst .{home,away}` | last-5 corner averages | corner model |
| `stats.specialsRecent.{side}.{n, for{corners, cards, shots, sot, fouls, offsides}, against{…}}` | recent specials averages | corner model (and future shots/cards) |
| `xg.{home,away}.{xgf, xga, n, src}` | xG for/against (understat or "gismo-proxy") | xG model |
| `stats.seasonHalves`, `possessionValue`, `standings`, `positionHistory`, `congestion`, `availability`, `conditions`, `commentary`, `topGoals`, `lineup` | context | not scored by default (see Section 11) |

**Other feeds:** map their fields onto this contract. The minimum viable set is `kickoff_utc`, an `allMarkets`-style price list, recent results with HT scores, and either xG or recent goal averages. Corners need per-match corner for/against lists.

**Observed coverage on the 28 Oct slate** (399 events): xG 381, form and recent results 381, league baselines 378, corner lists 357, season O/U 309, scoring/conceding 309, specials 298, H2H 281, HT scores present in about 80% of recent rows, half-goal averages in about 47%. Expect cups and early-season ties to have season samples of n = 1 to 3. The shrinkage and reliability weights handle that.

---

## 4. Signal sources

Every selection is a **settle-predicate** `f(H, A, h1, a1) → W / P / L` (FT home and away goals, 1H home and away goals; 2H = FT − 1H). The same predicate is evaluated against every source, so a market only needs to be described once.

**A. Frequency sources (patterns)**, of kind `freq`, shrunk toward the market:

| Source | How | Weight |
|---|---|---|
| Home team's recent games | predicate on `(gf, ga, htGf, htGa)` as is | 1.0 |
| Away team's recent games | predicate on the flipped row `(ga, gf, htGa, htGf)`, so "home" means the away team's opponent | 1.0 |
| H2H (last 8, oriented to today's home side by name) | FT predicate only | 0.6 |
| Corner lists (last 14) | totals `cf+ca`, team `cf` vs opponent `ca`, margins `cf−ca` | 1.0 |

Pushes are removed from the denominator, so each source gives a conditional hit rate.

**B. Rate sources (season trends)**, of kind `freq`, attached per market type:
- **Totals:** each side's season and venue `overXX_pct`, plus the league over-rate (w 0.6).
- **BTTS:** each side's season and venue `btts_rate`, league BTTS (w 0.6), and the score/concede pattern `(1−(FTS_h+CS_a)/2)·(1−(FTS_a+CS_h)/2)`.
- **Team to score / team over 0.5:** own `1−failed_to_score_rate` and opponent `1−clean_sheet_rate`.
- **Half totals:** each side's `ht_/sh_overXX_pct`, the half-goal-averages Poisson (w 0.9), and the league half average (w 0.5).
- **Half team totals:** a team half-scoring Poisson from own half goals and the opponent's half concessions, plus the 1H scoring rate for 1H O0.5.

**C. Models (trends)**, of kind `model`, independent Poisson goals:
- **xG model:** λh = (xgf_h + xga_a)/2, λa = (xgf_a + xga_h)/2. Weight 1.0, n = min(30, xg.n).
- **Form-goals model:** λ from `recentGoals` (last 5). Weight 0.8.
- **Venue-split model:** λ from home-at-home and away-on-the-road scored/conceded. Weight 0.8, used only when both venue samples are at least 3.
- **First-half share:** s1 = league `goals_p1_avg / goals_ft_avg`, clipped to 0.38 to 0.50 (default 0.45). Halves are independent Poissons with λ·s1 and λ·(1−s1).
- **Corner models:** normal approximation with sd = 1.15·√μ (team 1.25·√μ). μ is built from long-run averages (w 1.0), last-5 averages (w 0.8), specials averages (w 0.8) and the league corner average (w 0.5).

---

## 5. Probability engine

1. **Market-implied probability (de-vig).**
   - Two-way: `p = (1/o1) / (1/o1 + 1/o2)`.
   - Overlapping or multi-outcome markets (double chance covers each result twice; excluded goals K−1 times; combos; multigoals): `p_i = (1/o_i) × coverage / Σ(1/o)`, where coverage = Σ model probabilities of the outcomes. This automatically gives 1 for exclusive markets and about 2 for double chance.
   - Push markets: the two-way de-vig gives the conditional (no-push) probability.
   - Derived double chance (no market in the feed): fair price from the de-vigged 1X2, flagged, used for adjudication only.
2. **Shrinkage (freq sources only):** `p' = (k + 2·p_mkt) / (n + 2)`.
3. **Reliability:** `r = n/(n+8)`; source weight = `w × r`; W = Σ weights.
4. **Stats probability:** `p_stats = Σ(w r p') / W`.
5. **Blend:** `p_comb = (3·p_mkt + W·p_stats) / (3 + W)`. The market carries the weight of about three solid sources, which is "all stats and all market odds combined".
6. **Dispersion:** `sd` = weighted standard deviation across the market and all sources.
7. **Push maths:** `P(refund)` is the model-average push probability; `p_win = p_comb × (1 − refund)`; `EV = p_win × odds + refund − 1`; fair odds = `(1 − refund) / p_win`.

---

## 6. Market catalogue (eligible markets observed)

SportyBet `allMarkets` IDs. Keys are what `picks.json` and `keys` mode use.

| Family | ID / key pattern | Selections | Settlement / notes | Default use |
|---|---|---|---|---|
| 1X2 | `1\|1`, `1\|X`, `1\|2` | home/draw/away | exclusive | candidates, acca, adjudicate |
| Double Chance | `10\|1X`, `10\|12`, `10\|X2` | DC | coverage 2; derived from 1X2 if missing | all |
| DNB / No Bet | `11\|home/away`; `12\|Draw/Away` (void if home win); `13\|Home/Draw` (void if away win) | | push | candidates, adjudicate (not acca) |
| Asian Handicap | `16\|home\|h`, `16\|away\|h` | all .5 and whole lines | whole = push; quarter skipped; candidates limited to \|h\| ≤ 1.5 | all |
| Goals O/U | `18\|O\|L`, `18\|U\|L` | 0.5 to 7 | whole = push; candidates exclude Under ≥ 4.5 | all |
| Team Goals | `19\|O\|L` (home), `20\|O\|L` (away), `U` too | .5 lines | team Under ≥ 2.5 excluded | all |
| BTTS | `29\|Yes`, `29\|No` | | | all |
| Clean Sheet / Win to Nil | `31/32\|Yes/No`, `33/34\|Yes/No` | | negation props ("No") allowed but flagged | all |
| Win Either Half | `50\|Yes/No` (home), `51\|…` (away) | | needs HT data; falls back to `odds.half.win_either_half` | all, with quota |
| Halves Specials | `48/49` win both halves, `56/57` score in both halves, `58\|L\|Yes/No` both halves over, `59\|L\|Yes/No` both halves under, `52\|1st half/2nd half/Equal` highest scoring half | | needs HT | all |
| FH/SH Goals | `68\|O/U\|L` (1H), `90\|O/U\|L` (2H) | 0.5 to 3.5 | whole = push; Under ≥ 2.5 excluded | all |
| FH/SH Team Goals | `69/70\|O/U\|L` (1H home/away), `91/92\|…` (2H) | 0.5, 1.5, 2.5 | | all |
| FH/SH Result & BTTS | `60/83\|code` half 1X2, `63/85\|code` half DC, `75/95\|Yes/No` half BTTS | | needs HT | all |
| Result/Goals Combos (OR) | `854 to 859\|L\|Yes/No` team/draw OR over/under; `860 to 862\|Yes/No` team/draw OR GG | | | all |
| Result/Goals Combos (AND) | `35` 1X2&GG, `36\|desc` O/U&GG, `37\|desc` 1X2&O/U, `546` DC&GG, `547\|desc` DC&Total | desc text, for example `547\|Home/Draw & Over 1.5` | parsed from outcome text | all (rarely clear the floor) |
| Excluded Goals | `450004\|x` (FT), `810002\|x` (1H), "total is NOT x" | | coverage K−1; FT version excluded from candidates (trivial) | 1H in candidates; both adjudicate |
| Multigoals | `548\|a-b`, `548\|No goal`, `548\|7+` | | overlapping ranges | adjudicate only |
| Corners Total | `166\|O/U\|L` | .5 lines | needs corner lists | all |
| Team Corners | `900300\|O/U\|L` (home), `900301\|…` (away) | | | all |
| Corner Handicap | `165\|home\|h`, `165\|away\|h` | .5 lines | | all |

**Observed but not modelled (and why):**
- **Bookings / cards** (139, 152, 900304 to 7, 136 to 161, 800063 to 5): settlement units vary (cards vs booking points) and per-match card lists are missing. Extend with referee and card averages only after confirming the settlement rule.
- **Shots, SOT, offsides, fouls, tackles, posts** (900394, 900393, 900396, 900342, 900614, 900617 and team versions): only averages are available, no per-match lists, so fewer than 4 sources and the gate fails. Implement like corners if lists become available.
- **Minute / time-band markets** (900313 goals 1-to-X min, 60180 early goals, 105, 101, 100, 900069): minute splits are only partial (`scoringConceding.minutes`, 5 matches).
- **Correct score, HT/FT, HT/FT correct score, winning margin, exact goals, odd/even, next/last goal, Xth goal/corner, method of victory, qualify/overtime/penalties**: low base rates or no frequency signal.
- **All player markets** (goals, shots, cards, fouls, passes…): no player-level history in the snapshot.
- **1H corners** (177), half corner handicap/1X2: no half-time corner data.
- **"Pre-canned BB" / "Smart Combo"** (820001, 820002): bookmaker bet-builders; price individual legs instead.

---

## 7. Gates

A priced selection enters the pool only if **all** of these hold:
- `min_odds ≤ odds ≤ max_odds` (default 1.16 to 2.50);
- at least 4 sources, and summed reliability W ≥ 1.8;
- `p_stats ≥ p_mkt + 0.02` (stats beat the price);
- push markets: EV ≥ −6% (pattern mode, `pat_ev_min`; −2% otherwise);
- it is not a trivial line (Directive 8);
- it is not synthetic (derived price with no bettable odds).

**Data tier:** A means xG, rows, season O/U and H2H are all present; B means two or three of those; C means one or none (score −0.03). Show `[data B]` or `[data C]` in output.

---

## 8. Scoring and selection

**Score (candidates):** `p_comb − 0.5·sd + 0.15·(p_stats − p_mkt)` (for push lines, use the conditional hit rate in place of `p_comb`).
**Score (acca):** `p_comb − 0.6·sd + 0.10·(p_stats − p_mkt)`. Reliability first; volatile leagues and push lines are excluded.

**Candidates selection:**
1. **Quota stage**, so every family the user expects is represented: WEH 3, DC 3, AH 4, Team Goals 4, FH/SH Goals 4, FH/SH Team Goals 2, Corners Total 3, Team Corners 3, Corner Handicap 1, Goals O/U 4, BTTS 3. Within each family take the best-scoring picks on unused fixtures.
2. **Fill stage:** the best remaining picks by score, with a cap of 5 per family (or the quota, if higher), until N is reached.
3. Sort by score. Quota-filled picks with EV < −5% are flagged `[low edge]`; tell the user these are coverage picks.

**Acca selection:** the best by score with one per fixture and a cap of 8 per family. Report the cumulative P(all win) and combined odds at legs 5, 10, 15, 20, 30 and 40. Recommend stopping where P(all) is still meaningful, typically 10 to 15 legs.

**Adjudication rules** (the engine applies them; you write the reasons):
- **KEEP:** stats ≥ odds-implied, EV at the user's odds ≥ −6%, hit ≥ 60%, and the data is not thin.
- **MODIFY (same family):** a related line or market in the same family (stats ≥ implied, at least 4 sources) scores ≥ 0.04 higher. Typical cases: Over 3 → Over 2.5; Over 2.5 → Under 4 when the data points under; Inter −1 → Venezia +1.5.
- **REMOVE:** stats are more than 3 points below implied, or EV < −8%. Offer the best alternative in the fixture if one exists.
- **MODIFY (any family):** otherwise, when the best gated alternative in the fixture scores ≥ 0.06 higher.
- **REVIEW:** the market is not priceable, or the fixture is not in the snapshot.
- Always report the hit rate, the refund (if any), stats vs implied, EV at the user's odds, fair odds, and the 2 to 4 strongest signals.
- Note when the user's odds beat the feed (it can turn a borderline pick into a KEEP) or are worse ("only take at X+").

**Writing the reasons** (plain football English):
- Lead with the deciding fact, for example "Over 3 needs four goals; only 4 of the last 10 games across both sides had that, and 2 of 8 meetings."
- Then give the price logic: "the price needs about 57%; the data says about 45%."
- Then the swap, if any: "Over 2.5 @1.49 lands about 65%."
- Convert frequencies to counts ("8 of 10") whenever you can.

---

## 9. Output templates

**Candidates and acca line:**
```
7. 20:45 | Celtic v Dundee United (Premiership) | Celtic Corners Under 10.5 @1.28 | stats 90% vs odds 73% | Celtic won ≤10 corners in 11 of 14; United conceded ≤10 in 14 of 14
```
**Acca header:**
```
Top 10: ~10.5% to land at ~10x | Top 15: ~3.1% at ~33x | Top 20: ~0.9% at ~113x | All 40: ~0.005% (≈1 in 20,000)
```
**Adjudication:**
```
KEEP (n)
- LASK v Ried, Over 2.5 @1.35, KEEP. 8 of the last 10 games across both sides had 3+ goals and the OFB Cup runs at 75% overs; stats 76% vs odds 69%. Only caution: past meetings were tight.
MODIFY (n)
- Liverpool v Chelsea, Over 3 @1.75 → Over 2.5 @1.49. Over 3 needs four goals (~45%); 3+ goals landed in 7 of 10 recent games.
REMOVE (n)
- Man City v Brighton, City Win Either Half @1.38, REMOVE. Stats 56% vs odds 69%; Brighton lost a half in only 1 of their last 5.
```
Open with up to three caveat lines (snapshot age, floor, meaning of stats vs odds), and finish with nothing else unless there is a real next step.

---

## 10. Verification checklist

- [ ] The clock was checked at the start and again just before delivery; every KO is later than now + buffer.
- [ ] One pick per fixture; no duplicate fixtures under different IDs or names.
- [ ] Odds for 3 to 5 picks re-read from raw `allMarkets`.
- [ ] One or two quoted frequencies recomputed by hand.
- [ ] Whole-line picks state their refund.
- [ ] The snapshot age is stated; stale odds are warned about.
- [ ] Acca cumulative maths is shown, with a slip-size recommendation.
- [ ] Every number in the reasons appears in the engine output or the raw data.

---

## 11. Improvements over the original (28 Oct) session, and roadmap

**Built into v2:**
1. One generic settle-predicate framework prices about 25 market families, including combos, half markets, excluded goals and multigoals. The original session hand-coded a few families and needed ad-hoc scripts for user picks.
2. Push-aware pricing for whole-line totals, AH, DNB and No Bet, with conditional hit rate, refund %, EV and fair odds.
3. Coverage-based de-vig for overlapping markets (DC, excluded goals, combos) instead of ad-hoc ×2 rules.
4. Small-sample shrinkage toward the market. This fixes "100% on n=2" sources dominating, which was seen on the slate.
5. Count-consistent evidence labels ("11/14") with team names; the original printed raw counts for inverted (Under) sources.
6. Derived double chance from 1X2 when the bookmaker lists none (for adjudication).
7. Snapshot merging (multiple scrapes, newest wins), staleness warnings, data tiers, and youth/reserve/women flags.
8. Three modes in one script (candidates, acca, adjudicate) plus `keys` discovery, all writing txt/csv/json.
9. Adjudication rules codified, so verdicts are reproducible; the same-family relaxed gate makes MODIFY suggest the natural neighbour line.

**Changelog - verifier v5 (2026-11-08, prompt `sfpt-verifier-v5`):** the engine's Sonnet verifier gets a market-model probability (`p_mm`, from the bookmaker's own prices fitted to one goals model), a live price and kickoff re-check, and web facts confirmed by two domains. Added adjudication rules (prompt rules 13-15, switched by `ORACLE_VERIFIER_V5_RULES`): when stats beat `p_mm` by more than `mm_gap_max` with no confirmed web fact, the edge counts as unproven, and if `ev_mm` < `mm_ev_floor` (0.06 / -0.03, accepted by the owner 2026-11-08) the leg is replaced, else it is KEPT with a note. Owner rule 2026-11-08 (`ORACLE_VERIFIER_SWAP_ONLY`, rule 16): Sonnet never just removes a leg. It swaps to the fixture's gated market best supported by combined data, patterns and trends; with no gated alternative, the slot goes to the best leg of another fixture. MODIFY is preferred to an alternative whose `p_mm` is at least 4 points higher at odds of 1.25 or more. A live price drift beyond 8% is cited and judged at the live price. A live rule failure (kicked off, suspended, out of band) is a hard REMOVE. These rules are deliberately kept out of the Adjudication-rules block above, because that block is copied into the prompt and must not restate rules the flag can switch off. SOP: `workflows/hfpts_engine.md` "Sonnet verifier v5".

**Roadmap** (implement when data allows):
- **Calibration:** store each day's outputs, settle them against results, fit isotonic or Platt scaling per family, and tune `A_market`, `shrink_k` and `rel_k` per league tier.
- **Line movement:** with two or more scrapes per day, add a "steam" signal (odds shortening toward the pick).
- **Lineups and availability:** downgrade picks when `availability.keyPlayerPresent` is 0 or rotation risk is true (`congestion`).
- **Weather and pitch:** high wind or rain lowers totals; altitude raises totals for the home side.
- **Referee:** card markets, once settlement units are confirmed.
- **Recency weighting** inside the last-5 rows (for example 1.0, 0.9, 0.8 …).
- **League-specific half shares and corner dispersion** from accumulated data.
- **Correlation-aware accas:** allow two legs on one fixture only with an explicit joint probability.

---

## 12. Lessons from the 28 Oct 2026 slate

- 399 fixtures, 233 still to kick off at analysis time, about 9,500 priced selections, and about 2,400 passing the gates. The best signals clustered at odds 1.25 to 1.35. Raising the floor trades hit rate for price; offer it.
- The strongest repeatable patterns were 1H/2H Over 0.5 in high-scoring cups (NM Cup, OFB Cup), team corner unders for low-corner sides against tight defences, "underdog +1.5" where the favourite rarely wins by 2+, and Home-or-Away in competitions with very low draw rates.
- User "Over 3" whole-line picks were usually better as Over 2.5. Win Either Half on short prices for favourites was often over-priced by the market (the stats lagged the implied probability).
- Women's fixtures had 2 to 4-game samples. Youth (U19) BTTS looked strong but is volatile, so exclude it from accas.
- H2H names follow `stats.form.*.name`, not the event names. Orient H2H by those names, or the H2H rows silently drop.
- About 20% of recent rows lack HT scores. Half-market sources then rely on the season rates and models, which is acceptable.
- Some fixtures had no DC market. Deriving it from 1X2 avoided a "not priceable" verdict on a user pick.

---

## Appendix B: `picks.json` and key cheat-sheet

```json
[
  {"home": "Man City", "away": "Brighton", "key": "50|Yes", "odds": 1.38},
  {"home": "Liverpool", "away": "Chelsea", "key": "18|O|3", "odds": 1.75},
  {"home": "Venezia FC", "away": "Inter", "key": "16|away|-1", "odds": 1.56},
  {"home": "Genoa", "away": "Juventus", "key": "11|away", "odds": 1.30},
  {"home": "Sunderland AFC", "away": "Brentford", "key": "858|2.5|Yes", "odds": 1.33},
  {"home": "Dundee FC", "away": "Kilmarnock FC", "key": "861|Yes", "odds": 1.44},
  {"home": "CSD Coban Imperial", "away": "CD Suchitepequez", "key": "59|1.5|No", "odds": 1.47},
  {"home": "Bayern Munich W", "away": "Real Madrid W", "key": "85|12", "odds": 1.32},
  {"home": "Chelsea FC W", "away": "AS Roma W", "key": "810002|1", "odds": 1.34},
  {"home": "Santos FC SP", "away": "SE Palmeiras SP", "key": "166|O|8.5", "odds": 1.31}
]
```
| User wording | Key |
|---|---|
| Over/Under "Over 2.5" / "Over 3" | `18\|O\|2.5` / `18\|O\|3` |
| Home/Away team over X | `19\|O\|X` / `20\|O\|X` |
| GG/NG Yes / No | `29\|Yes` / `29\|No` |
| Double Chance 1X / 12 / X2 ("Home or Away" = 12) | `10\|1X` / `10\|12` / `10\|X2` |
| Draw No Bet Home / Away | `11\|home` / `11\|away` |
| Asian Handicap "Away (-1.0)" | `16\|away\|-1` (home line +1 is `16\|home\|1`) |
| Home / Away Team to Win Either Half, Yes | `50\|Yes` / `51\|Yes` |
| Home / Away to score in both halves | `56\|Yes` / `57\|Yes` |
| Both Halves Under 1.5, No | `59\|1.5\|No` |
| Both Halves Over 0.5 / 1.5 | `58\|0.5\|Yes` / `58\|1.5\|Yes` |
| 1st Half Over 0.5 / 2nd Half Over 1.5 | `68\|O\|0.5` / `90\|O\|1.5` |
| 1H home team over 0.5 / 2H away team over 0.5 | `69\|O\|0.5` / `92\|O\|0.5` |
| 1st / 2nd Half Double Chance "Home or Away" | `63\|12` / `85\|12` |
| Home Team or Over 2.5 / Away or Over 2.5 / Draw or Over 2.5 | `854\|2.5\|Yes` / `858\|2.5\|Yes` / `856\|2.5\|Yes` |
| Home or Under 2.5 / Away or Under 2.5 / Draw or Under 2.5 | `855\|2.5\|Yes` / `859\|2.5\|Yes` / `857\|2.5\|Yes` |
| Home or GG / Draw or GG / Away or GG | `860\|Yes` / `861\|Yes` / `862\|Yes` |
| Excluded Number of Goals - First Half "1" | `810002\|1` |
| Excluded Goals (FT) "3" | `450004\|3` |
| Corners Over 8.5 / Home corners Under 4.5 / Away corners +1.5 | `166\|O\|8.5` / `900300\|U\|4.5` / `165\|away\|1.5` |
| DC & Total, 1X2 & O/U, DC & GG… | `547\|Home/Draw & Over 1.5`, `37\|Home & Over 1.5`, `546\|Home/Away & Yes` (exact outcome text) |

---

## Appendix A: engine

The engine source is kept verbatim in `tools/hfpts_reference/sfpt_reference.py` (the parity oracle). The production engine is `tools/hfpts_selection_engine.py`.
