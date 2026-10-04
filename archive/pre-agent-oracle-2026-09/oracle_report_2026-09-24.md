# ORACLE Independent Re-Analysis — 2026-09-24 (payload: oracle-top39-bets-2026-09-24.html)

## ⚠️ SINGLE-SOURCE WARNING (STEP 0, mandatory)
**WEB-GATE: BLOCKED — payload footer states "all 8 providers failed/absent — sidecar empty; external predictions NEVER synthesised".** External corroboration is absent for every fixture. Per protocol: **every stake on this card is capped at 0.5u**. No missing datum has been synthesised; gaps are listed per fixture in section D.

## A) Data-coverage audit (field -> consumed how -> pipeline effect)
| Field | Consumed how | Pipeline effect |
|---|---|---|
| recentMatchDetails (GF/GA + htGf/htGa) | Capped at 4/match; 5-match per-side means; HT sums | attack/defence shrunken rates -> data lambda; FH-share denominator |
| recentGoals (scored/conceded avg, n) | Cross-checked vs rmd means | shrinkage weight selection (n) |
| scoringConceding (FTS, BTTS, 1H, CS) | FTS >=50% gate; 1H <=0.2 gate; rates logged | -7% side lambda / -3% both lambda where fired |
| recentCorners (+Against) | Corner totals -> factor clamp(1+0.025*(c-10.4), 0.94, 1.08) | multiplicative lambda adjustment, logged |
| disciplinary / form / commentary | Form W/L tally cross-check vs rmd; commentary qualitative only | confidence context; no lambda change |
| engine panel (BEST BET/ALT, EV, rates, H2H, depth) | Cross-check only; never overrides model | stake modulation + corroboration labels |
| odds rows (1X2, O/U 1.5/2.5/3.5, BTTS, DC, DNB, 1H/2H, team totals, win-to-nil) | Devigged; O/U 2.5 anchor via bisection; class-gap blend weight | lambda_market; blend weight 0.65/0.35 or 50/50 |
| news-intel | Present for most panels; gating-only in payload | no lambda change; noted per fixture |
| xG | NULL everywhere (payload: "—/—") | -1 confidence, stated |
| availability / referee / weather | NULL (payload stamps "INSUFFICIENT — not captured") | -1 confidence, stated |
| league tables | Partial (standings P/Pts visible on some panels only) | -1 confidence, stated |


## B) THE CARD (all stakes <= 0.5u — WEB-GATE blocked; total exposure 2.75u of the 10u daily max)
### PLAY — core
| # | Fixture | League | KO | Market @ price | Model P | EV Euro | lambda data/mkt | Last-10 O2.5 | Stake | Engine |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Ironi Modiin v FC Ashdod | National League (ISR) | n/e | Over 2.5 @ 1.77 | 67.4% | +19.3% | 3.93 / 2.79 | 70% (7/10) | 0.5u | silent (its pick FH O0.5; companion O1.5 same direction) |
| 2 | Maccabi Herzliya v Hapoel Kiryat Yam | National League (ISR) | n/e | Over 2.5 @ 1.76 | 66.2% | +16.5% | 3.83 / 2.80 | 60% (6/10) | 0.5u | aligned-not-on-market (published O1.5 blocked by 1.30 floor) |
| 3 | Hapoel Acre v Hapoel Afula | National League (ISR) | n/e | Over 2.5 @ 1.71 | 65.3% | +11.7% | 3.98 / 2.87 | 70% (7/10) | 0.5u | corroborated in direction (engine pick DC12 blocked by price floor) |

R1: Ashdod last-5 GF/GA 14/3, five straight wins; Modiin 9/9. Data lambda 3.93 vs market anchor 2.79; blend 65/35 (fav devig 0.644 < 0.65) -> 3.47 after corner factor 0.9825 (total 9.7). O2.5 inside [2.8, 3.5] window at 3.47. Empirical O2.5 hit-rate: home side 3/5 (60%), away side 4/5 (80%) -> pooled 7/10 (70%).
R2: Kiryat Yam 10/7 last-5 vs Herzliya 7/10; data lambda 3.83 vs market 2.80; blend 65/35 (fav devig 0.379) -> 3.41. Empirical O2.5 60%.
R3: Acre 0 GF / 17 GA last-5 (0W, FTS 100% -> -7% gate), Afula 9/10. Afula fav devig 0.548. Data 3.98 vs market 2.87; blend -> 3.36; gates: corners 9.5 (x0.9775), 1H rate 0 (x0.97 both).

### PLAY — secondary
| # | Fixture | League | KO | Market @ price | Model P | EV Euro | lambda data/mkt | Last-10 O2.5 | Stake | Engine |
|---|---|---|---|---|---|---|---|---|---|---|
| 4 | Serbia v Bulgaria | UEFA Nations League | n/e | Under 2.5 @ 1.95 | 56.9% | +11.0% | 2.29 / 2.77 | 50% (5/10) | 0.5u | silent (fixture not engine-analyzed) |
| 5 | CD Everton Vina del Mar v Universidad de Chile | Copa Chile | n/e | Home Over 0.5 @ 1.32 | 80.0% | +5.6% | team lambda 1.61 (post-gates) | 80% (8/10) | 0.5u | corroborated (engine reserve #12, +4.0%) |
| 6 | SM Caen v FC Rouen | National (FRA) | n/e | Under 2.5 @ 1.95 | 66.4% | +29.5% | 1.67 / 2.75 | 20% (2/10) | 0.25u | contradicted-by-policy (engine under-ban) -> halved |

R4: Serbia 2 GF / 11 GA last-5 (0.4/gm scored); Bulgaria 5/7. Data lambda 2.29 << market 2.77. Blend (65/35, fav devig 0.443 < 0.65) -> 2.46; FTS gate -7% on Serbia (FTS 60%) -> 2.40 (0.781 / 1.621). P(U2.5) 56.9% vs devigged implied 47.9% (+9.1pp) -> no-under policy suspended per rule.
R5: Everton GF 10 / GA 4 last-5; cup gate -10% both; corners 8.8 -> factor 0.96. Team lambda 1.61 -> P(score) 80.0% at 1.32 (devig 70.1%).
R6: Rouen 11 GF / 1 GA, Caen 5/3; data lambda 1.67 vs market 2.75. Blend (65/35, fav devig 0.381) -> 2.05 (0.89 / 1.16). P(U2.5) 66.4% vs devig 48.3% (+18.1pp). Stake halved for engine under-ban conflict; see section E.

### AVOID (reasons, numbers only)
| Fixture | Market @ price | Reason |
|---|---|---|
| FK Podkonice v MFK Ruzomberok B | Over 2.5 @ 1.70 (engine rank-1) | Model lambda 4.07 (Ruzomberok B capped GF 3.2/gm incl. 6-0, 5-1 wins) — outside hard window [2.8, 3.5]; data >> market (2.85). Engine published; model blocks. |
| FK Podkonice v MFK Ruzomberok B | DC 12 @ 1.26 | Price < 1.30 floor. Model P 81.8% ~= engine 82.1% — agreement noted, price excluded. |
| Ironi Modiin v FC Ashdod | Over 1.5 @ 1.25 | Model ~85%, EV ~+6% — price < 1.30 floor. |
| Maccabi Herzliya v Hapoel Kiryat Yam | Over 1.5 @ 1.24 (published pick) | Price < 1.30 floor. |
| Maccabi Herzliya v Hapoel Kiryat Yam | FH Over 0.5 @ 1.34 | Model 72.7%, EV -2.6%. |
| CD Everton v U de Chile | FH Over 0.5 @ 1.34 (published pick) | Model 70.8%, EV -5.1% (cup -10% gate + corner factor 0.96). |
| CD Everton v U de Chile | Over 1.5 @ 1.25; Over 2.5 @ 1.80 | Price floor; lambda 2.71 < 2.8 window. |
| SM Caen v FC Rouen | DC X2 @ 1.41 (published pick); DNB Away @ 1.77 | TRAP TAG: market lambda 2.75 >> data 1.67; divergence +16.2pp; payload deviation-risk row (away-handicap). Model X2 82.3% vs devig 66.1%. |
| Qatar v Bahrain | DC X2 @ 1.61 (published pick) | Model 77.8% vs devig 56.1% (+21.7pp > 15pp divergence gate); payload deviation-risk row. Away O0.5 @ 1.58 correlated duplicate. |
| Hapoel Acre v Hapoel Afula | DC 12 @ 1.23 (published pick) | Price < 1.30 floor (model 90.7%, EV +11.6% — suppressed by rule, logged). |
| Hapoel Acre v Hapoel Afula | O3.5 @ 2.75 | EV +19.4% but correlated duplicate of fixture position. |
| Maccabi Herzliya | O3.5 @ 2.85; Away O0.5 @ 1.25 | Correlated duplicates of fixture position. |
| Serbia v Bulgaria | O2.5 @ 1.79 | EV -22.9% (model P(O2.5) 43.1% vs devig 52.1%). |

## C) Push-risk list (lambda within 0.3 of 3.0; exact push %)
| Fixture | lambda | P(N=3) = push % at Asian 3.0 | Note |
|---|---|---|---|
| CD Everton v U de Chile | 2.71 | 22.1% | If pricing Asian totals, prefer 2.75 over 3.0. |
| Hapoel Rishon Lezion v Nazareth | 3.14 | 22.3% | Fixture unpriced (no qualifying market); listed for completeness. |
| Myanmar v Timor-Leste | 3.23 | 22.2% | Unpriced; no qualifying market. |
No published pick on this card settles on a whole 3.0 line; all goal picks are 2.5-lines (no push possible).

## D) Missing-data and limitations statement
- xG: NULL on all inspected panels ("xG for/against: —/—"). -1 confidence, all fixtures.
- Squad availability / injuries: "INSUFFICIENT — not captured in scrape" stamps. -1 confidence.
- Referee / weather: "INSUFFICIENT — not captured in scrape". -1 confidence.
- League tables: standings P/Pts visible on some panels only; not used in lambda. -1 confidence.
- Kickoff times: per-fixture KO is NOT extractable for the published fixtures (panel summary lines exceed the per-line display cap of the reader). Only Andorra v Malta carries a visible KO (2026-09-24 16:00). Payload timestamp 2026-09-24 09:31 UTC. Confirm each fixture has not started before staking.
- Market coverage: BTTS is priced "—" (absent, no price) on several panels; win-to-nil rows truncated on most panels — therefore not priced.
- Engine fallback artifact: engine 1X2 model columns show identical placeholders ("Home 35.2 / Draw 29.7 / Away 35.2") on non-analyzed fixtures — engine-side artefact, not consumed as data.
- Fixture-matching method: 100 fixture panels in fr-all; every consumed field was bound to its parent fixture by cross-matching scraped odds rows against engine-published companion picks (never by team-name assumption).
- Reader line-cap: mid-line truncation affected ~40 of 100 panels; those fixtures appear in the slate CSV with fields marked "not extractable". No datum was inferred or synthesised.

## E) Owner notices
1. **Provider-gate status: WEB-GATE BLOCKED (payload footer).** Single-source card; all stakes <= 0.5u. External corroboration absent; nothing synthesised.
2. **Median overround per market (from scraped rows):** 1X2: 7.8% median (range 7.2–8.5%); O/U 1.5: 7.0%; O/U 2.5: 7.1%; O/U 3.5: 7.4%. DC rows are pair prices; where the complementary leg was scraped the pair overround reconciled with the ~7% band, and every DC leg used in this card was devigged from the 1X2 complements.
3. **Slate-quality counts (as observable in payload):** ANALYZED 7 (the engine's published set). GATE_VETOED: confirmed on Andorra v Malta and Alianza FC v CD Fuerte San Francisco; census for the remaining ~91 panels not extractable (line cap) — the engine's own summary implies ~93 fixtures carry no published market. INSUFFICIENT: 0 labelled in this payload. STARTED (SKIPPED_STARTED): 0 observed in THIS payload's fr-all section (the SKIPPED_STARTED stamps seen elsewhere belong to the previous day's scrape file in the workspace, which is NOT part of this payload and was not used).
4. **Policy contradictions found:**
   a. Engine published 4 legs priced < 1.30 (O1.5 @ 1.24/1.25 x3, DC 12 @ 1.23) — violates the 1.30 floor on this card; all moved to AVOID.
   b. Engine's under-ban ("Under goals structurally excluded", 520 under vetoes) collides with the under-suspension clause: at SM Caen and Serbia the market's lambda exceeds data lambda — the divergence IS the under edge, not a trap. Card publishes both unders at reduced stakes and prints the conflict.
   c. Engine rank-1 pick (Podkonice O2.5 @ 1.70, EV +4.9%) is blocked by the hard lambda window [2.8, 3.5]: model lambda 4.07 driven by a reserve side's capped blowouts (6-0, 5-1). Engine/model contradiction logged; engine did not move the model.
   d. Payload's deviation-risk rows flag exactly the two X2 picks (Caen, Qatar) that breach the 15pp divergence gate — consistent treatment applied.
   e. Kickoff times are unverifiable for the published fixtures, so no fixture can be certified as not-yet-started; stake only after manual kickoff confirmation (see section D).
5. **Gates fired (verbatim log):** Cup gate -10% both sides: Everton (Copa Chile). FTS >= 50% (-7% to that side): Acre, Qatar, Serbia. 1H-scoring rate <= 0.2 (-3% both sides): Acre, Qatar. Corner factors: Modiin 0.9825, Herzliya 0.9825, Acre 0.9775, Everton 0.96, Podkonice 0.97, Qatar 1.0025, Myanmar 0.95675, Serbia n/a (corners not captured for that panel).

## F) Method notes (deterministic, reproducible)
- Baselines: men 1.35 (all priced fixtures are men's; women/youth baselines unused — no women/youth fixture priced). Shrink w=0.7 (n=5 everywhere used).
- lambda_raw = att_h*def_a/1.35 and att_a*def_h/1.35; clip [0.25, 3.4]; home x1.08 / away x0.92 then renormalised to pre-advantage total.
- Market anchor: bisection on symmetric Poisson to devigged P(O2.5). Class-gap: devig fav >= 0.75 -> mkt 0.65; >= 0.65 -> 50/50; else data 0.65/mkt 0.35. Devigged favs: Modiin 0.644, Herzliya 0.379, Acre 0.548, Caen 0.381, Serbia 0.443, Qatar 0.439, Everton 0.412, Podkonice 0.393 -> all data 0.65/mkt 0.35.
- Dixon-Coles rho=0.12 tau applied on (0,0),(0,1),(1,0),(1,1); renormalisation residual < 0.001% in all grids.
- FH lambda = total x FH-share (clamped 0.38-0.55): Everton 0.4545 -> 1.232 (P 70.8%); Modiin 0.40 -> 1.389 (75.1%); Acre 0.278 -> clamp 0.38 -> 1.278 (72.1%); Herzliya 0.235 -> clamp 0.38 -> 1.297 (72.7%); Caen 0.45 -> 0.921 (60.2%); Qatar 0.353 -> clamp 0.38 -> 0.913 (59.9%); Podkonice 0.514 -> 2.095 (87.7%, no price captured).
- Empirical last-10 over-2.5 rates pooled from both sides' last-5 (per-match totals, capped data).
- **European vs Asian-3.0 EV + settlement label:** all six card picks are goal-total legs, five on 2.5-lines (O2.5 x3 at 1.77/1.76/1.71; U2.5 x2 at 1.95) and one on a 0.5 team-total line (Home O0.5 @1.32). For each, the Asian-3.0 alternative was checked and rejected: a 3.0 line splits the same probability mass into win/push/lose, while 2.5 and 0.5 lines cannot push in either convention — therefore **European EV = Asian EV for every published pick, settlement label "Euro, unconditional (no push)"**. The resetting-to-3.0 lines would only add push risk, and the slate's push exposure is concentrated exactly there (Everton 22.1%, Rishon Lezion 22.3%, Myanmar 22.2%) — e.g. Everton at O2.5 @1.80 is EV -8.4% (P(N>=3) 50.9% at lambda 2.71), whereas the Asian 3.0 version of that price is EV -48.1% (win-or-push only). No full-3.0 line is on this card.

## G) Results ledger
File: results_ledger.csv (same directory). Status: **file did not exist before this card — no historical calibration available.** Today's 6 published picks appended (fixture, market, price, model P, EV, stake). Future cards: report Brier/roll-up before presenting.

