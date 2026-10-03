# STE inventory â€” every visible text site in the ORACLE report

Generated from the source, not typed by hand. Regenerate with the script
that produced this file if a line number moves.

**Status key**

| Status | Meaning |
|---|---|
| `todo` | Site identified. No phrasebook entry yet, or the entry is not wired. |
| `drafted` | A phrasebook entry exists and its sample passes the linter. Not yet emitted by the code. |
| `wired` | The call site emits the code and the renderer reads it. |
| `exempt` | Out of scope by the plan. The reason is in the row. |

## Totals

- Engine and pattern prose sites: **98**
- Renderer blocks: **24** (each block holds several text nodes)
- Phrasebook entries drafted so far: **100**
- Real 2026-10-02 report: **144,572** visible text nodes, **34,521** distinct, across a 20.4 MB file

The node count is the reason the plan's 130-site grep is not enough: that
grep finds source lines, and one source line can emit hundreds of nodes.

## Engine prose sites

| # | Field | Site | Current text | Phrasebook code | Status |
|---|---|---|---|---|---|
| | **engine.devilsAdvocate** (1 sites) | | | | |
| 1 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7120` | `Counter-case: base-rate context may already be priced; regression-to-mean risk if recent goals came from wasteful finishing; small sample (${Math.mâ€¦` | `devils_advocate.default` | drafted |
| | **engine.flagCodes** (19 sites) | | | | |
| 2 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3307` | `High home attack (${(gh.avg_scored ?? 0).toFixed(2)}+${(ga.avg_conceded ?? 0).toFixed(2)} = ${homeAttack.toFixed(2)} g/m)` | `flag.high_home_attack` | drafted |
| 3 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3324` | `Low home goal env (${homeAttack.toFixed(2)} g/m)` | `flag.low_home_goal_env` | drafted |
| 4 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3337` | `High away attack (${awayAttack.toFixed(2)} g/m)` | `flag.high_away_attack` | drafted |
| 5 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3351` | `Low away goal env (${awayAttack.toFixed(2)} g/m)` | `flag.low_away_goal_env` | drafted |
| 6 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3394` | `Fast starters (${(avg1h * 100).toFixed(0)}% of goals in 1H)` | `flag.fast_starters` | drafted |
| 7 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3405` | `Second-half sides (${(avg1h * 100).toFixed(0)}% of goals in 1H)` | `flag.second_half_sides` | drafted |
| 8 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3431` | `Corner-heavy fixture (${corners.toFixed(1)}/match)` | `flag.corner_heavy` | drafted |
| 9 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3441` | `Low-corner fixture (${corners.toFixed(1)}/match)` | `flag.low_corner` | drafted |
| 10 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3466` | `Card-heavy fixture (${cards.toFixed(1)}/match)` | `flag.card_heavy` | drafted |
| 11 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3476` | `Clean fixture (${cards.toFixed(1)} cards/match)` | `flag.clean_fixture` | drafted |
| 12 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3498` | `H2H unders trend (${unders}/${h2hMatches.length} under 2.5)` | `flag.h2h_unders_trend` | drafted |
| 13 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3613` | `Corner-heavy fixture (${ds.corners.total.toFixed(1)}/match)` | `flag.corner_heavy` | drafted |
| 14 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3623` | `Low-corner fixture (${ds.corners.total.toFixed(1)}/match)` | `flag.low_corner` | drafted |
| 15 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3638` | `BTTS-friendly profile (${(((bh + ba) / 2) * 100).toFixed(0)}%)` | `flag.btts_friendly` | drafted |
| 16 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3654` | `Home clean-sheet form (${(ch * 100).toFixed(0)}%)` | `flag.home_clean_sheet` | drafted |
| 17 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3664` | `Away clean-sheet form (${(ca * 100).toFixed(0)}%)` | `flag.away_clean_sheet` | drafted |
| 18 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3676` | `Fast starters (1H scoring ${(((fhH + fhA) / 2) * 100).toFixed(0)}%)` | `flag.fast_starters` | drafted |
| 19 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3694` | `High shot quality both sides (SOT ${sH.toFixed(1)}/${sA.toFixed(1)}/gm)` | `flag.high_shot_quality` | drafted |
| 20 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3708` | `Low shot quality both sides (SOT ${sH.toFixed(1)}/${sA.toFixed(1)}/gm)` | `flag.high_shot_quality` | drafted |
| | **engine.gateReasons** (12 sites) | | | | |
| 21 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6425` | `G1 divergence ${leg} ${(g1.diffPp * 100).toFixed(1)}pp` | `gate.divergence` | drafted |
| 22 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6430` | `G5 DC12 draw ${(pDraw * 100).toFixed(1)}%` | `gate.draw_probability` | drafted |
| 23 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6436` | `G1 divergence ${(g1.diffPp * 100).toFixed(1)}pp` | `gate.divergence` | drafted |
| 24 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6444` | `G2 1X2 model ≤ 50%` | `gate.model_below_half` | drafted |
| 25 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6448` | `1X2 requires DQS ≥ 70 (got ${base.dqs})` | `gate.data_quality` | drafted |
| 26 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6467` | `shadow` | `â€”` | todo |
| 27 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6482` | `1X2 requires DQS ≥ 70 (got ${base.dqs})` | `gate.data_quality` | drafted |
| 28 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6501` | `G3 BTTS Yes vs Heavy Superior` | `gate.btts_yes_conflict` | drafted |
| 29 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6509` | `G4 BTTS No vs O2.5 > 45%` | `gate.btts_no_conflict` | drafted |
| 30 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6518` | `G6 Away Win long price` | `gate.long_price` | drafted |
| 31 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6604` | `no-consensus-edge (${((consP - prob) * 100).toFixed(1)}pp short of consensus)` | `gate.no_consensus_edge` | drafted |
| 32 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7319` | `VL-8 audit: model ${(c.modelProb * 100).toFixed(0)}% vs raw market ${(c.bookProb * 100).toFixed(0)}% (${gapPp.toFixed(0)}pp) — flagged, not dropped` | `gate.audit_flagged` | drafted |
| | **engine.ladder** (5 sites) | | | | |
| 33 | | `packages/engine/src/marketsV3/familyLadder.ts:182` | `no rung met its bar — never a below-bar pick` | `â€”` | todo |
| 34 | | `packages/engine/src/marketsV3/familyLadder.ts:254` | `H-5 pivot-value-fail: received +1.0 at ${price.toFixed(2)} < 1.30` | `â€”` | todo |
| 35 | | `packages/engine/src/marketsV3/familyLadder.ts:261` | `H-5 pivot-value-fail: +1.5 fallback at ${price.toFixed(2)} < 1.15` | `â€”` | todo |
| 36 | | `packages/engine/src/marketsV3/familyLadder.ts:274` | `H-5 pivot-value-fail: +1.5 fallback W-or-D ${(input.winOrDrawRate * 100).toFixed(0)}% < 60%` | `â€”` | todo |
| 37 | | `packages/engine/src/marketsV3/familyLadder.ts:281` | `H-5 pivot-value-fail: surfaced ${input.leg} is not a received +1.0/+1.5 pivot leg` | `â€”` | todo |
| | **engine.ladder.audit** (12 sites) | | | | |
| 38 | | `packages/engine/src/marketsV3/familyLadder.ts:113` | `G${g}→goals` | `â€”` | todo |
| 39 | | `packages/engine/src/marketsV3/familyLadder.ts:116` | `G${g}` | `â€”` | todo |
| 40 | | `packages/engine/src/marketsV3/familyLadder.ts:129` | `S${supp}+priced→suppression` | `â€”` | todo |
| 41 | | `packages/engine/src/marketsV3/familyLadder.ts:132` | `S${supp}!priced` | `â€”` | todo |
| 42 | | `packages/engine/src/marketsV3/familyLadder.ts:133` | `S${supp}` | `â€”` | todo |
| 43 | | `packages/engine/src/marketsV3/familyLadder.ts:142` | `H${h}→ht` | `â€”` | todo |
| 44 | | `packages/engine/src/marketsV3/familyLadder.ts:148` | `H${h}` | `â€”` | todo |
| 45 | | `packages/engine/src/marketsV3/familyLadder.ts:161` | `C${c}+priced→corners` | `â€”` | todo |
| 46 | | `packages/engine/src/marketsV3/familyLadder.ts:164` | `C${c}!priced` | `â€”` | todo |
| 47 | | `packages/engine/src/marketsV3/familyLadder.ts:165` | `C${c}` | `â€”` | todo |
| 48 | | `packages/engine/src/marketsV3/familyLadder.ts:174` | `D${dir}→directional(half)` | `â€”` | todo |
| 49 | | `packages/engine/src/marketsV3/familyLadder.ts:177` | `D${dir}` | `â€”` | todo |
| | **engine.rationale** (1 sites) | | | | |
| 50 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7113` | `single-λ (${lH.toFixed(2)}–${lA.toFixed(2)}) ${regimeTag}; DQS ${base.dqs}; λ-basis ${info.lambdaBasis}${info.hfaApplied ? "; HFA 1.10" : "; venue-â€¦` | `â€”` | todo |
| | **engine.rationale.default** (1 sites) | | | | |
| 51 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:5744` | `Value against the de-vigged market price.` | `rationale.default` | drafted |
| | **engine.vetoedBy** (35 sites) | | | | |
| 52 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6074` | `${raw.label}: under-ban (delivery rule)` | `veto.under_ban` | drafted |
| 53 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6100` | `${raw.label}: half-total basis waived — data-rich SEAT-CARRY (${statBacking.length} corroborations)` | `veto.half_total_basis_waived` | drafted |
| 54 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6104` | `${raw.label}: half-total lacks fixture scoring basis${flatFallback ? " (flat fallback λ)" : ""}` | `veto.half_total_no_basis` | drafted |
| 55 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6121` | `${raw.label}: deep-total real-xG guard waived — data-rich SEAT-CARRY (${statBacking.length} corroborations)` | `veto.deep_total_guard_waived` | drafted |
| 56 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6125` | `${raw.label}: deep total line needs real-xG λ (post-mortem F1 — fallback λ tails over-price 4+ goal lines)` | `veto.deep_total_no_xg` | drafted |
| 57 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6284` | `${raw.label}: cross-market inconsistent quote (de-vigged ${(qFair * 100).toFixed(1)}% vs grid-derived ${(derived * 100).toFixed(1)}%, tol ${(gate5Eâ€¦` | `veto.cross_market_quote` | drafted |
| 58 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6300` | `${raw.label}: totals quote diverges ${(Math.abs(qFair - gridTotals) * 100).toFixed(1)}pp from real-xG grid (stale/error bar 15pp @ n=${gate5MinN})` | `veto.cross_market_quote` | drafted |
| 59 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6313` | `${raw.label}: DRI veto (defensive resilience ${(dri! * 100).toFixed(0)}, model μ ${(lH + lA).toFixed(2)} < 2.6 — low-scoring spot)` | `veto.implausible_edge` | drafted |
| 60 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6331` | `${raw.label}: archetype filter — defensive league blocks goals-up markets without xG or strong scraped evidence` | `â€”` | todo |
| 61 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6341` | `${raw.label}: archetype filter — chaotic league blocks deep handicap nets (red-card collapse risk)` | `â€”` | todo |
| 62 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6357` | `${raw.label}: insufficient data backing — fallback λ (${info.lambdaBasis}) with ${goalCorroborations}/2 quantitative corroborations (need ≥2: ${goaâ€¦` | `veto.insufficient_backing` | drafted |
| 63 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6375` | `${raw.label}: combo decoupled — "${legCheck.leg}" leg fails its own edge test (ship the single leg instead)` | `veto.combo_decoupled` | drafted |
| 64 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6395` | `${raw.label}: capped implausible edge ${rawEdgePp.toFixed(1)}pp` | `veto.implausible_edge` | drafted |
| 65 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6405` | `${raw.label}: claimed EV ${(ev * 100).toFixed(1)}% without real-xG λ (post-mortem F3 — extreme edges are model error)` | `veto.negative_ev` | drafted |
| 66 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6554` | `${raw.label}: below min-edge (${adjustedEdgePp.toFixed(1)}pp < ${minEdgePp}pp bar) — waived by data-rich SEAT-CARRY (${statBacking.length} corroborâ€¦` | `veto.min_edge_waived` | drafted |
| 67 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6558` | `${raw.label}: below min-edge (${adjustedEdgePp.toFixed(1)}pp < ${minEdgePp}pp bar)` | `veto.min_edge_waived` | drafted |
| 68 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6585` | `${raw.label}: negative true EV at offered price (${(ev * 100).toFixed(1)}%) after market-prior blend` | `veto.negative_ev` | drafted |
| 69 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6616` | `${raw.label}: no corroborating scraped signal` | `veto.no_corroborating_signal` | drafted |
| 70 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6651` | `${raw.label}: goals-down profile (no high-scoring regime, H2H/O-U overs evidence < 45%)` | `veto.goals_down_profile` | drafted |
| 71 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6693` | `${raw.label}: youth/reserve/women league pivot — goals-market only` | `veto.youth_league_pivot` | drafted |
| 72 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6714` | `${raw.label}: contradicts the de-vigged market favourite (${favSide} at ${(Math.max(fair[0], fair[2]) * 100).toFixed(1)}%) — win-required market onâ€¦` | `veto.archetype_chaotic` | drafted |
| 73 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6723` | `${raw.label}: longshot contradicts market favourite (${favSide}) — underdog H2H ${h2hRec.homeWins}-${h2hRec.draws}-${h2hRec.awayWins} @ n=${h2hRec.â€¦` | `veto.archetype_chaotic` | drafted |
| 74 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6742` | `${raw.label}: ${vetoReason}` | `â€”` | todo |
| 75 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6753` | `${raw.label}: travelling favourite on straight -0.5 in high-variance league — away clean-sheet rate ${csRate == null ? "insufficient sample" : (csRâ€¦` | `veto.travelling_favourite` | drafted |
| 76 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6770` | `${raw.label}: high-stakes deflator (${stakes.reason}) — environment cut 20%, fixture re-classified ${methodVerdict.tag}; Over/BTTS pivot to DNB/AH+` | `veto.insufficient_backing` | drafted |
| 77 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6812` | `${raw.label}: Gate-12 base-rate divergence (blended ${(probBlended * 100).toFixed(1)}% vs league O2.5 base ${(baseRate * 100).toFixed(1)}%) — waiveâ€¦` | `veto.base_rate_divergence` | drafted |
| 78 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6816` | `${raw.label}: Gate-12 base-rate divergence (blended ${(probBlended * 100).toFixed(1)}% vs league O2.5 base ${(baseRate * 100).toFixed(1)}%)` | `veto.base_rate_divergence` | drafted |
| 79 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6829` | `${raw.label}: Gate-12 early-season clamp (blended ${(probBlended * 100).toFixed(1)}% outside ±5pp of base ${(baseRate * 100).toFixed(1)}%) — waivedâ€¦` | `veto.base_rate_early_season` | drafted |
| 80 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6833` | `${raw.label}: Gate-12 early-season clamp (blended ${(probBlended * 100).toFixed(1)}% outside ±5pp of base ${(baseRate * 100).toFixed(1)}%, no xG, nâ€¦` | `veto.base_rate_early_season` | drafted |
| 81 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6871` | `${raw.label}: DA quantitative veto waived — data-rich SEAT-CARRY (${statBacking.length} corroborations)` | `veto.min_edge_waived` | drafted |
| 82 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7288` | `protocol VL-1 no-score H2H lock: combos banned (capped)` | `veto.min_edge` | drafted |
| 83 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7327` | `protocol VL-5 low-λ side-pick gate (${before5 - top.length} dropped)` | `veto.min_edge` | drafted |
| 84 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7390` | `or-side re-rank: ${c.marketType} (side win ${(sideP * 100).toFixed(0)}% < ${(VL_CONSTS.orSideMinWinProb * 100).toFixed(0)}%) → ${best.marketType}` | `veto.combo_decoupled` | drafted |
| 85 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7446` | `side-data gate: ${c.marketType} side ${cSide} unsupported (data side ${dataSide ?? "none"}) — dropped, no data-backed alternative` | `veto.no_corroborating_signal` | drafted |
| 86 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7459` | `side-data gate: ${c.marketType} (no data side) → ${best.marketType}` | `veto.no_corroborating_signal` | drafted |
| | **patterns** (12 sites) | | | | |
| 87 | | `packages/runtime/src/reportPatterns.ts:181` | `heavy_superior: One side scores more goals and concedes fewer goals at this venue. This shows a real quality gap. The model leans on that side's Asâ€¦` | `pattern.heavy_superior` | drafted |
| 88 | | `packages/runtime/src/reportPatterns.ts:181` | `goal_machine: Both sides have high venue-adjusted expected goals. This fixture trends toward a high-scoring match. The model favors Over 2.5 or BTTâ€¦` | `pattern.goal_machine` | drafted |
| 89 | | `packages/runtime/src/reportPatterns.ts:181` | `btts_banker: Both teams score often at this venue. Neither team keeps clean sheets often. This is a stricter signal than Goal Machine. The model leâ€¦` | `pattern.btts_banker` | drafted |
| 90 | | `packages/runtime/src/reportPatterns.ts:181` | `corner_kings: One side draws more corners at this venue. The team's corners for plus the opponent's corners against is unusually high. The model leâ€¦` | `pattern.corner_kings` | drafted |
| 91 | | `packages/runtime/src/reportPatterns.ts:181` | `anomaly: The stronger side on venue-split form has odds that do not reflect that strength. The market may have missed a live form streak. The modelâ€¦` | `pattern.anomaly` | drafted |
| 92 | | `packages/runtime/src/reportPatterns.ts:181` | `h2h_dominance: One side has won most recent head-to-head meetings at this venue. The last several meetings all went Over 2.5 or both teams scored. â€¦` | `pattern.h2h_dominance` | drafted |
| 93 | | `packages/runtime/src/reportPatterns.ts:181` | `half_share: One or both sides score a lopsided share of goals in the first half. This shows a fast-starter or slow-starter tendency. The model leanâ€¦` | `pattern.half_share` | drafted |
| 94 | | `packages/runtime/src/reportPatterns.ts:200` | `T1: A key player is absent. The historical rates that produced this flag assumed a full-strength side. This reduces the pattern's reliability.` | `pattern.trap.t1` | drafted |
| 95 | | `packages/runtime/src/reportPatterns.ts:200` | `T2: One side plays on short rest. The opponent is well-rested. Fatigue or rotation risk is not in the season-average numbers.` | `pattern.trap.t2` | drafted |
| 96 | | `packages/runtime/src/reportPatterns.ts:200` | `T3: The favoured side has lost to this opponent in recent head-to-head meetings. This contradicts the general trend.` | `pattern.trap.t3` | drafted |
| 97 | | `packages/runtime/src/reportPatterns.ts:200` | `T4: The favoured side's recent scoring rate is below its season average. The pattern may read stale form, not current form.` | `pattern.trap.t4` | drafted |
| 98 | | `packages/runtime/src/reportPatterns.ts:200` | `T5: A market favourite has weak recent form. The price may reflect reputation, not current play.` | `pattern.trap.t5` | drafted |

## Renderer blocks

| Block | What it emits | Phrasebook code | Status |
|---|---|---|---|
| report header | title + intro paragraph | `report.caveat` | todo |
| Exec Summary | highlights, market-count line | `â€”` | todo |
| selection table | headers, chips, per-row rationale | `rationale.corroboration` | todo |
| evidence block | _ste_sentence + corroborationReasons + raw quotes | `rationale.corroboration` | todo |
| reserves | 'Just outside the Top-39' | `â€”` | todo |
| vetoes / near-misses | vetoedBy + gateReasons rendered verbatim | `veto.* / gate.*` | todo |
| data-consumption audit | manifest key -> engine use | `â€”` | exempt: table cells |
| Feed-Corruption Census | census table + absence line | `report.census_absence` | todo |
| Price Integrity | panel title, tolerance, absence | `report.census_absence` | todo |
| Mispricing Report | panel + 'none at the min-n bar' | `report.census_absence` | todo |
| Structural patterns | 'never a seat input' | `â€”` | todo |
| Null Map | 'NO GOALS SOURCE' + absence | `report.census_absence` | todo |
| Selection Policy v2 | shadow/on census + absence | `report.census_absence` | todo |
| Staking / slip | 'Step-7 slip', builders, tickets | `â€”` | todo |
| Governance panel | coverage, quarantine, honesty statements | `â€”` | todo |
| Kickoff gate | still-to-play split, bettable-by | `report.kickoff_gate` | todo |
| Variance mix | band cells + absence | `report.variance_absence` | todo |
| Booking Slip | per-leg line, code, total odds | `caption.booking_code` | todo |
| all-fixtures / raw stats | 'INSUFFICIENT â€” not captured in scrape' | `report.raw_absence` | todo |
| news intelligence | headline rows + overflow row | `commentary.quote` | todo |
| protocol trace | 'PROTOCOL env=...' | `â€”` | todo |
| suppression ledger | VL rule reasons | `â€”` | todo |
| Glossary | (new panel, section 4.4) | `glossary.*` | todo |
| caption / Telegram | header, booking line, warning | `caption.*` | todo |

## Wording decisions already fixed against the plan's own rewrites

Three of the section 3.2 'after' sentences break a rule the plan itself
sets. Each is corrected here, and the reason is recorded so the wording
review can overturn any of them.

| Plan's rewrite | Problem | Used instead |
|---|---|---|
| 'The scoring data for this match is not sufficient.' | `scoring` is an -ing form, so W4 fails. | 'The goal data for this match is not sufficient.' |
| 'this second-half market' | `second-half` is a coinage outside the technical names. | 'this market for the second half' |
| 'Nine data sources agree with this market.' | N1 requires digits, and the plan's own section 1 says so. | '9 data sources agree with this market.' |

| Plan says | Reality in the code |
|---|---|
| `clampRationale` at lines 5646-5651 | lines 5658-5662 |
| `under-ban (delivery rule)` | `under-ban (owner rule)` |
| 'corroboration(s)' (5 sites) | one site, `oracleBetMarketEngine.ts:1266`, built from `goalCorroborationNotes` and `statBacking` |
| `baseRateChain` (4 sites) | one site, `oracleBetMarketEngine.ts:6793` |
| 36 `vetoedBy.push` sites | 36 call sites, 35 with reader-facing text. The 36th pushes `daVetoReason`, a variable, so there is no literal to inventory. |
| 2 `devilsAdvocate` sites | 1. The second grep hit is the type declaration. |
| `corroborationReasons` (5 sites) | one literal site at line 1266; the other four are the type and its uses. |

## Open questions for the wording review

1. **'Engine' or 'ORACLE' as the subject.** The plan's rewrites use both.
   Every veto sentence now starts 'The engine did not select ...'. Pick one.
2. **'Did not select' vs 'did not board'.** The plan picks the first.
3. **The waived variants.** 6 veto strings carry a 'waived by data-rich
   SEAT-CARRY' tail. The phrasebook splits them into `_waived` codes.
   Confirm that is the reading the owner wants.
4. **`veto.negative_ev` says 'percent'.** The report shows EV as a
   percentage in a cell. Confirm 'percent' rather than 'percentage
   points' in the sentence.

## W1 is now enforced, against an openly licensed baseline

The ASD-STE100 Issue 9 dictionary is a copyright of ASD and is not in
this repo. The linter instead reads a vendored, MIT-licensed community
wordset (OpenSTE v1.01), with full provenance in
`tools/ste_lint/wordlists/PROVENANCE.md`. The owner's copy of the real
Issue 9 PDF takes precedence over it with no code change, by pointing
`ORACLE_STE_WORDLIST` at the extracted words.

Turning it on was worth the trouble. It rejected **136 words** across the
88 drafted sentences, and the findings split into three kinds:

| Kind | Example | What happened |
|---|---|---|
| Real jargon | `from the scrape` | Rewritten to `from the collected data` |
| Real wordiness | `fatigue` | Rewritten to `tiredness` |
| Aerospace bias | `avoid`, `already`, `insufficient` | Added to `domain_words.txt` |

One finding is the load-bearing caveat recorded in PROVENANCE.md: the
baseline contains neither `Warning` nor `Caution`, the two alert words
rule 16 of the specification requires. A test now asserts those two words
survive, so the linter can never fail the report for following the
standard it is meant to enforce.

## Drafted codes not yet wired to a site

Every entry below exists in `phrasebook.json` and passes the linter. Some
are emitted by a call site already; some are reached only through the
commentary parser's pattern table or the glossary's term list. They are all
listed here so the coverage test in
`packages/engine/test/steReasonCodes.test.ts` can tell a pending entry from
a forgotten one. A code is deleted once it is wired, or once its feature is
cut.

**Glossary panel (section 4.4) — reached by ste_glossary.TERMS**

- `glossary.asian_handicap_half`
- `glossary.asian_handicap_one`
- `glossary.btts`
- `glossary.dqs`
- `glossary.edge`
- `glossary.ev`
- `glossary.expected_goals`
- `glossary.fair_probability`
- `glossary.h2h`
- `glossary.margin`
- `glossary.model_probability`


**Verdict stamps (section 4.2) — reached by ste_rows.verdict**

- `verdict.best_selection`
- `verdict.no_selection_below_threshold`
- `verdict.no_selection_not_analyzed`
- `verdict.pass`
- `verdict.platform_unavailable`

**Closing-line note (section 4.2) — reached by ste_rows.verdict**

- `clv.not_determinable`

**Telegram caption (section 5.3)**

- `caption.booking_code`
- `caption.header`
- `caption.warning`

**Scraped commentary parser (section 4.3) — reached by commentary_ste.PATTERNS**

- `commentary.away_draw_streak`
- `commentary.away_loss_streak`
- `commentary.away_record`
- `commentary.away_win_streak`
- `commentary.home_record`
- `commentary.no_goals_streak`
- `commentary.no_loss_streak`
- `commentary.no_win_streak`
- `commentary.quote`
- `commentary.unbeaten_streak`


**Renderer static text (section 4.2)**

- `report.caveat`
- `report.census_absence`
- `report.evidence_absence`
- `report.kickoff_gate`
- `report.raw_absence`
- `report.variance_absence`

**Veto reasons (engine section 3.1)**

- `veto.archetype_chaotic`
- `veto.archetype_defensive`
- `veto.base_rate_divergence`
- `veto.base_rate_early_season`
- `veto.combo_decoupled`
- `veto.cross_market_quote`
- `veto.deep_total_guard_waived`
- `veto.deep_total_no_xg`
- `veto.goals_down_profile`
- `veto.half_total_basis_waived`
- `veto.half_total_no_basis`
- `veto.implausible_edge`
- `veto.insufficient_backing`
- `veto.min_edge`
- `veto.min_edge_waived`
- `veto.negative_ev`
- `veto.no_corroborating_signal`
- `veto.travelling_favourite`
- `veto.under_ban`
- `veto.youth_league_pivot`

**Gate reasons (engine section 3.1)**

- `gate.audit_flagged`
- `gate.btts_no_conflict`
- `gate.btts_yes_conflict`
- `gate.data_quality`
- `gate.divergence`
- `gate.draw_probability`
- `gate.draw_value_shadow`
- `gate.long_price`
- `gate.model_below_half`
- `gate.no_consensus_edge`

**Flag labels (engine section 3.1)**

- `flag.away_clean_sheet`
- `flag.btts_friendly`
- `flag.card_heavy`
- `flag.clean_fixture`
- `flag.corner_heavy`
- `flag.fast_starters`
- `flag.h2h_unders_trend`
- `flag.high_away_attack`
- `flag.high_home_attack`
- `flag.high_shot_quality`
- `flag.home_clean_sheet`
- `flag.low_away_goal_env`
- `flag.low_corner`
- `flag.low_home_goal_env`
- `flag.low_shot_quality`
- `flag.second_half_sides`

**Corroboration reasons (engine section 3.1)**

- `corroboration.market_anchored`

**Base-rate chain (engine section 3.1)**

- `baserate.chain`

**Rationale (engine section 3.1)**

- `rationale.corroboration`
- `rationale.default`
- `rationale.single_lambda`

**Pattern and trap meanings (reportPatterns.ts)**

- `pattern.anomaly`
- `pattern.btts_banker`
- `pattern.corner_kings`
- `pattern.goal_machine`
- `pattern.h2h_dominance`
- `pattern.half_share`
- `pattern.heavy_superior`
- `pattern.trap.t1`
- `pattern.trap.t2`
- `pattern.trap.t3`
- `pattern.trap.t4`
- `pattern.trap.t5`

**Devil's Advocate (engine section 3.1)**

- `devils_advocate.default`

## Not yet done

- Engine reason-code fields (`vetoReasons`, `gateReasons` codes,
  `rationaleCode`, `devilsAdvocateCodes`, `flagCodes`). Section 3.1.
- Renderer tagging and conversion. Section 4.
- Commentary parser, Glossary panel, render-time gate. Sections 4.3-5.2.
- The golden render test, which waits on the replay harness.
