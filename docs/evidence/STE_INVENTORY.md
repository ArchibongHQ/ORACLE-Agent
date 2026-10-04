# STE inventory — every visible text site in the ORACLE report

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

- Engine and pattern prose sites: **96**
- Renderer blocks: **25** (each block holds several text nodes)
- Phrasebook entries: **100**

### The measured report

The gate fixture is a `2026-10-02` replay report, recorded by
`tools/ste_gate_fixture.py` and reproducible with `pnpm replay:golden`.

| Measure | Value |
|---|---|
| Visible text nodes linted | **131,059** |
| Untagged nodes | **0** |
| Findings against the ratchet | **111** across 6 rules |
| Rendered size | 18.7 MB |
| Committed fixture | 1.08 MB, after removing 8.8 MB of `<script>` payload |

The `<script>` trim is proven lossless by `tools/test_ste_gate_fixture.py`,
which lints the untrimmed report too and requires identical counts and
identical sentences.

The node count is the reason the plan's 130-site grep is not enough: that
grep finds source lines, and one source line can emit hundreds of nodes.

## Engine prose sites

| # | Field | Site | Current text | Phrasebook code | Status |
|---|---|---|---|---|---|
| | **engine.devilsAdvocate** (1 sites) | | | | |
| 1 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7207` | `Counter-case: base-rate context may already be priced; regression-to-mean risk if recent goals came from wasteful finishing; small sample (${Math.m…` | `devils_advocate.default` | drafted |
| | **engine.flagCodes** (19 sites) | | | | |
| 2 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3320` | `High home attack (${(gh.avg_scored ?? 0).toFixed(2)}+${(ga.avg_conceded ?? 0).toFixed(2)} = ${homeAttack.toFixed(2)} g/m)` | `flag.high_home_attack` | drafted |
| 3 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3337` | `Low home goal env (${homeAttack.toFixed(2)} g/m)` | `flag.low_home_goal_env` | drafted |
| 4 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3350` | `High away attack (${awayAttack.toFixed(2)} g/m)` | `flag.high_away_attack` | drafted |
| 5 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3364` | `Low away goal env (${awayAttack.toFixed(2)} g/m)` | `flag.low_away_goal_env` | drafted |
| 6 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3407` | `Fast starters (${(avg1h * 100).toFixed(0)}% of goals in 1H)` | `flag.fast_starters` | drafted |
| 7 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3418` | `Second-half sides (${(avg1h * 100).toFixed(0)}% of goals in 1H)` | `flag.second_half_sides` | drafted |
| 8 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3444` | `Corner-heavy fixture (${corners.toFixed(1)}/match)` | `flag.corner_heavy` | drafted |
| 9 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3454` | `Low-corner fixture (${corners.toFixed(1)}/match)` | `flag.low_corner` | drafted |
| 10 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3479` | `Card-heavy fixture (${cards.toFixed(1)}/match)` | `flag.card_heavy` | drafted |
| 11 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3489` | `Clean fixture (${cards.toFixed(1)} cards/match)` | `flag.clean_fixture` | drafted |
| 12 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3511` | `H2H unders trend (${unders}/${h2hMatches.length} under 2.5)` | `flag.h2h_unders_trend` | drafted |
| 13 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3626` | `Corner-heavy fixture (${ds.corners.total.toFixed(1)}/match)` | `flag.corner_heavy` | drafted |
| 14 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3636` | `Low-corner fixture (${ds.corners.total.toFixed(1)}/match)` | `flag.low_corner` | drafted |
| 15 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3651` | `BTTS-friendly profile (${(((bh + ba) / 2) * 100).toFixed(0)}%)` | `flag.btts_friendly` | drafted |
| 16 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3667` | `Home clean-sheet form (${(ch * 100).toFixed(0)}%)` | `flag.home_clean_sheet` | drafted |
| 17 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3677` | `Away clean-sheet form (${(ca * 100).toFixed(0)}%)` | `flag.away_clean_sheet` | drafted |
| 18 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3689` | `Fast starters (1H scoring ${(((fhH + fhA) / 2) * 100).toFixed(0)}%)` | `flag.fast_starters` | drafted |
| 19 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3707` | `High shot quality both sides (SOT ${sH.toFixed(1)}/${sA.toFixed(1)}/gm)` | `flag.high_shot_quality` | drafted |
| 20 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:3721` | `Low shot quality both sides (SOT ${sH.toFixed(1)}/${sA.toFixed(1)}/gm)` | `flag.high_shot_quality` | drafted |
| | **engine.gateReasons** (12 sites) | | | | |
| 21 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6512` | `G1 divergence ${leg} ${(g1.diffPp * 100).toFixed(1)}pp` | `gate.divergence` | drafted |
| 22 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6517` | `G5 DC12 draw ${(pDraw * 100).toFixed(1)}%` | `gate.draw_probability` | drafted |
| 23 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6523` | `G1 divergence ${(g1.diffPp * 100).toFixed(1)}pp` | `gate.divergence` | drafted |
| 24 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6531` | `G2 1X2 model ≤ 50%` | `gate.model_below_half` | drafted |
| 25 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6535` | `1X2 requires DQS ≥ 70 (got ${base.dqs})` | `gate.data_quality` | drafted |
| 26 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6554` | `shadow` | `—` | todo |
| 27 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6569` | `1X2 requires DQS ≥ 70 (got ${base.dqs})` | `gate.data_quality` | drafted |
| 28 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6588` | `G3 BTTS Yes vs Heavy Superior` | `gate.btts_yes_conflict` | drafted |
| 29 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6596` | `G4 BTTS No vs O2.5 > 45%` | `gate.btts_no_conflict` | drafted |
| 30 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6605` | `G6 Away Win long price` | `gate.long_price` | drafted |
| 31 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6691` | `no-consensus-edge (${((consP - prob) * 100).toFixed(1)}pp short of consensus)` | `gate.no_consensus_edge` | drafted |
| 32 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7406` | `VL-8 audit: model ${(c.modelProb * 100).toFixed(0)}% vs raw market ${(c.bookProb * 100).toFixed(0)}% (${gapPp.toFixed(0)}pp) — flagged, not dropped` | `gate.audit_flagged` | drafted |
| | **engine.ladder** (5 sites) | | | | |
| 33 | | `packages/engine/src/marketsV3/familyLadder.ts:182` | `no rung met its bar — never a below-bar pick` | `—` | todo |
| 34 | | `packages/engine/src/marketsV3/familyLadder.ts:254` | `H-5 pivot-value-fail: received +1.0 at ${price.toFixed(2)} < 1.30` | `—` | todo |
| 35 | | `packages/engine/src/marketsV3/familyLadder.ts:261` | `H-5 pivot-value-fail: +1.5 fallback at ${price.toFixed(2)} < 1.15` | `—` | todo |
| 36 | | `packages/engine/src/marketsV3/familyLadder.ts:274` | `H-5 pivot-value-fail: +1.5 fallback W-or-D ${(input.winOrDrawRate * 100).toFixed(0)}% < 60%` | `—` | todo |
| 37 | | `packages/engine/src/marketsV3/familyLadder.ts:281` | `H-5 pivot-value-fail: surfaced ${input.leg} is not a received +1.0/+1.5 pivot leg` | `—` | todo |
| | **engine.ladder.audit** (12 sites) | | | | |
| 38 | | `packages/engine/src/marketsV3/familyLadder.ts:113` | `G${g}→goals` | `—` | todo |
| 39 | | `packages/engine/src/marketsV3/familyLadder.ts:116` | `G${g}` | `—` | todo |
| 40 | | `packages/engine/src/marketsV3/familyLadder.ts:129` | `S${supp}+priced→suppression` | `—` | todo |
| 41 | | `packages/engine/src/marketsV3/familyLadder.ts:132` | `S${supp}!priced` | `—` | todo |
| 42 | | `packages/engine/src/marketsV3/familyLadder.ts:133` | `S${supp}` | `—` | todo |
| 43 | | `packages/engine/src/marketsV3/familyLadder.ts:142` | `H${h}→ht` | `—` | todo |
| 44 | | `packages/engine/src/marketsV3/familyLadder.ts:148` | `H${h}` | `—` | todo |
| 45 | | `packages/engine/src/marketsV3/familyLadder.ts:161` | `C${c}+priced→corners` | `—` | todo |
| 46 | | `packages/engine/src/marketsV3/familyLadder.ts:164` | `C${c}!priced` | `—` | todo |
| 47 | | `packages/engine/src/marketsV3/familyLadder.ts:165` | `C${c}` | `—` | todo |
| 48 | | `packages/engine/src/marketsV3/familyLadder.ts:174` | `D${dir}→directional(half)` | `—` | todo |
| 49 | | `packages/engine/src/marketsV3/familyLadder.ts:177` | `D${dir}` | `—` | todo |
| | **engine.vetoedBy** (35 sites) | | | | |
| 50 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6155` | `${raw.label}: under-ban (delivery rule)` | `veto.under_ban` | drafted |
| 51 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6181` | `${raw.label}: half-total basis waived — data-rich SEAT-CARRY (${statBacking.length} corroborations)` | `veto.half_total_basis_waived` | drafted |
| 52 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6185` | `${raw.label}: half-total lacks fixture scoring basis${flatFallback ? " (flat fallback λ)" : ""}` | `veto.half_total_no_basis` | drafted |
| 53 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6208` | `${raw.label}: deep-total real-xG guard waived — data-rich SEAT-CARRY (${statBacking.length} corroborations)` | `veto.deep_total_guard_waived` | drafted |
| 54 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6212` | `${raw.label}: deep total line needs real-xG λ (post-mortem F1 — fallback λ tails over-price 4+ goal lines)` | `veto.deep_total_no_xg` | drafted |
| 55 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6371` | `${raw.label}: cross-market inconsistent quote (de-vigged ${(qFair * 100).toFixed(1)}% vs grid-derived ${(derived * 100).toFixed(1)}%, tol ${(gate5E…` | `veto.cross_market_quote` | drafted |
| 56 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6387` | `${raw.label}: totals quote diverges ${(Math.abs(qFair - gridTotals) * 100).toFixed(1)}pp from real-xG grid (stale/error bar 15pp @ n=${gate5MinN})` | `veto.cross_market_quote` | drafted |
| 57 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6400` | `${raw.label}: DRI veto (defensive resilience ${(dri! * 100).toFixed(0)}, model μ ${(lH + lA).toFixed(2)} < 2.6 — low-scoring spot)` | `veto.implausible_edge` | drafted |
| 58 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6418` | `${raw.label}: archetype filter — defensive league blocks goals-up markets without xG or strong scraped evidence` | `veto.archetype_defensive` | drafted |
| 59 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6428` | `${raw.label}: archetype filter — chaotic league blocks deep handicap nets (red-card collapse risk)` | `veto.archetype_chaotic` | drafted |
| 60 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6444` | `${raw.label}: insufficient data backing — fallback λ (${info.lambdaBasis}) with ${goalCorroborations}/2 quantitative corroborations (need ≥2: ${goa…` | `veto.insufficient_backing` | drafted |
| 61 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6462` | `${raw.label}: combo decoupled — "${legCheck.leg}" leg fails its own edge test (ship the single leg instead)` | `veto.combo_decoupled` | drafted |
| 62 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6482` | `${raw.label}: capped implausible edge ${rawEdgePp.toFixed(1)}pp` | `veto.implausible_edge` | drafted |
| 63 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6492` | `${raw.label}: claimed EV ${(ev * 100).toFixed(1)}% without real-xG λ (post-mortem F3 — extreme edges are model error)` | `veto.negative_ev` | drafted |
| 64 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6641` | `${raw.label}: below min-edge (${adjustedEdgePp.toFixed(1)}pp < ${minEdgePp}pp bar) — waived by data-rich SEAT-CARRY (${statBacking.length} corrobor…` | `veto.min_edge_waived` | drafted |
| 65 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6645` | `${raw.label}: below min-edge (${adjustedEdgePp.toFixed(1)}pp < ${minEdgePp}pp bar)` | `veto.min_edge_waived` | drafted |
| 66 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6672` | `${raw.label}: negative true EV at offered price (${(ev * 100).toFixed(1)}%) after market-prior blend` | `veto.negative_ev` | drafted |
| 67 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6703` | `${raw.label}: no corroborating scraped signal` | `veto.no_corroborating_signal` | drafted |
| 68 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6738` | `${raw.label}: goals-down profile (no high-scoring regime, H2H/O-U overs evidence < 45%)` | `veto.goals_down_profile` | drafted |
| 69 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6780` | `${raw.label}: youth/reserve/women league pivot — goals-market only` | `veto.youth_league_pivot` | drafted |
| 70 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6801` | `${raw.label}: contradicts the de-vigged market favourite (${favSide} at ${(Math.max(fair[0], fair[2]) * 100).toFixed(1)}%) — win-required market on…` | `veto.archetype_chaotic` | drafted |
| 71 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6810` | `${raw.label}: longshot contradicts market favourite (${favSide}) — underdog H2H ${h2hRec.homeWins}-${h2hRec.draws}-${h2hRec.awayWins} @ n=${h2hRec.…` | `veto.archetype_chaotic` | drafted |
| 72 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6829` | `${raw.label}: ${vetoReason}` | `—` | todo |
| 73 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6840` | `${raw.label}: travelling favourite on straight -0.5 in high-variance league — away clean-sheet rate ${csRate == null ? "insufficient sample" : (csR…` | `veto.travelling_favourite` | drafted |
| 74 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6857` | `${raw.label}: high-stakes deflator (${stakes.reason}) — environment cut 20%, fixture re-classified ${methodVerdict.tag}; Over/BTTS pivot to DNB/AH+` | `veto.insufficient_backing` | drafted |
| 75 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6899` | `${raw.label}: Gate-12 base-rate divergence (blended ${(probBlended * 100).toFixed(1)}% vs league O2.5 base ${(baseRate * 100).toFixed(1)}%) — waive…` | `veto.base_rate_divergence` | drafted |
| 76 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6903` | `${raw.label}: Gate-12 base-rate divergence (blended ${(probBlended * 100).toFixed(1)}% vs league O2.5 base ${(baseRate * 100).toFixed(1)}%)` | `veto.base_rate_divergence` | drafted |
| 77 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6916` | `${raw.label}: Gate-12 early-season clamp (blended ${(probBlended * 100).toFixed(1)}% outside ±5pp of base ${(baseRate * 100).toFixed(1)}%) — waived…` | `veto.base_rate_early_season` | drafted |
| 78 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6920` | `${raw.label}: Gate-12 early-season clamp (blended ${(probBlended * 100).toFixed(1)}% outside ±5pp of base ${(baseRate * 100).toFixed(1)}%, no xG, n…` | `veto.base_rate_early_season` | drafted |
| 79 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:6958` | `${raw.label}: DA quantitative veto waived — data-rich SEAT-CARRY (${statBacking.length} corroborations)` | `veto.min_edge_waived` | drafted |
| 80 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7375` | `protocol VL-1 no-score H2H lock: combos banned (capped)` | `veto.min_edge` | drafted |
| 81 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7414` | `protocol VL-5 low-λ side-pick gate (${before5 - top.length} dropped)` | `veto.min_edge` | drafted |
| 82 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7477` | `or-side re-rank: ${c.marketType} (side win ${(sideP * 100).toFixed(0)}% < ${(VL_CONSTS.orSideMinWinProb * 100).toFixed(0)}%) → ${best.marketType}` | `veto.combo_decoupled` | drafted |
| 83 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7533` | `side-data gate: ${c.marketType} side ${cSide} unsupported (data side ${dataSide ?? "none"}) — dropped, no data-backed alternative` | `veto.no_corroborating_signal` | drafted |
| 84 | | `packages/engine/src/marketsV3/oracleBetMarketEngine.ts:7546` | `side-data gate: ${c.marketType} (no data side) → ${best.marketType}` | `veto.no_corroborating_signal` | drafted |
| | **patterns** (12 sites) | | | | |
| 85 | | `packages/runtime/src/reportPatterns.ts:181` | `heavy_superior: One side scores more goals and concedes fewer goals at this venue. This shows a real quality gap. The model leans on that side's As…` | `pattern.heavy_superior` | drafted |
| 86 | | `packages/runtime/src/reportPatterns.ts:181` | `goal_machine: Both sides have high venue-adjusted expected goals. This fixture trends toward a high-scoring match. The model favors Over 2.5 or BTT…` | `pattern.goal_machine` | drafted |
| 87 | | `packages/runtime/src/reportPatterns.ts:181` | `btts_banker: Both teams score often at this venue. Neither team keeps clean sheets often. This is a stricter signal than Goal Machine. The model le…` | `pattern.btts_banker` | drafted |
| 88 | | `packages/runtime/src/reportPatterns.ts:181` | `corner_kings: One side draws more corners at this venue. The team's corners for plus the opponent's corners against is unusually high. The model le…` | `pattern.corner_kings` | drafted |
| 89 | | `packages/runtime/src/reportPatterns.ts:181` | `anomaly: The stronger side on venue-split form has odds that do not reflect that strength. The market may have missed a live form streak. The model…` | `pattern.anomaly` | drafted |
| 90 | | `packages/runtime/src/reportPatterns.ts:181` | `h2h_dominance: One side has won most recent head-to-head meetings at this venue. The last several meetings all went Over 2.5 or both teams scored. …` | `pattern.h2h_dominance` | drafted |
| 91 | | `packages/runtime/src/reportPatterns.ts:181` | `half_share: One or both sides score a lopsided share of goals in the first half. This shows a fast-starter or slow-starter tendency. The model lean…` | `pattern.half_share` | drafted |
| 92 | | `packages/runtime/src/reportPatterns.ts:200` | `T1: A key player is absent. The historical rates that produced this flag assumed a full-strength side. This reduces the pattern's reliability.` | `pattern.trap.t1` | drafted |
| 93 | | `packages/runtime/src/reportPatterns.ts:200` | `T2: One side plays on short rest. The opponent is well-rested. Fatigue or rotation risk is not in the season-average numbers.` | `pattern.trap.t2` | drafted |
| 94 | | `packages/runtime/src/reportPatterns.ts:200` | `T3: The favoured side has lost to this opponent in recent head-to-head meetings. This contradicts the general trend.` | `pattern.trap.t3` | drafted |
| 95 | | `packages/runtime/src/reportPatterns.ts:200` | `T4: The favoured side's recent scoring rate is below its season average. The pattern may read stale form, not current form.` | `pattern.trap.t4` | drafted |
| 96 | | `packages/runtime/src/reportPatterns.ts:200` | `T5: A market favourite has weak recent form. The price may reflect reputation, not current play.` | `pattern.trap.t5` | drafted |

## Renderer blocks

| Block | What it emits | Phrasebook code | Status |
|---|---|---|---|
| report header | title + intro paragraph | `report.caveat` | wired |
| Exec Summary | highlights, market-count line | `—` | wired |
| selection table | headers, chips, per-row rationale | `rationale.corroboration` | wired |
| evidence block | _ste_sentence + corroborationReasons + raw quotes | `rationale.corroboration` | wired |
| reserves | 'Just outside the Top-39' | `—` | wired |
| vetoes / near-misses | vetoedBy read as veto-text (engine wording, verbatim) + gateReasons as codes | `veto.* / gate.*` | wired |
| data-consumption audit | manifest key -> engine use | `—` | exempt: table cells |
| Feed-Corruption Census | census table + absence line | `report.census_absence` | wired |
| Price Integrity | panel title, tolerance, absence | `report.census_absence` | wired |
| Mispricing Report | panel lead rewritten as sentences | `report.census_absence` | wired |
| Structural patterns | cross-tab header + lead sentence | `—` | wired |
| Null Map | 'NO GOALS SOURCE' + absence | `report.census_absence` | wired |
| Selection Policy v2 | shadow/on census + absence | `report.census_absence` | wired |
| Staking / slip | builders, tickets, stake cap | `—` | wired |
| Governance panel | coverage, quarantine, honesty statements | `—` | wired |
| Kickoff gate | still-to-play split, bettable-by | `report.kickoff_gate` | wired |
| Variance mix | band cells + absence | `report.variance_absence` | wired |
| Booking Slip | per-leg line, code, total odds | `caption.booking_code` | wired |
| all-fixtures / raw stats | 'INSUFFICIENT — not captured in scrape' | `report.raw_absence` | wired |
| news intelligence | headline rows + overflow row | `commentary.quote` | wired |
| protocol trace | PROTOCOL line tagged data (engine diagnostic) | `—` | wired |
| suppression ledger | VL rule reasons | `—` | wired |
| Glossary | section 4.4 panel, abbreviation coverage test | `glossary.*` | wired |
| caption / Telegram | header, booking line, warning | `caption.*` | todo |
| green-flag chips | commentary-backed chips quoted, model chips labelled | `labelCode` | wired |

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
| `clampRationale` truncates to 120 chars | Renamed `rationaleText` on 2026-10-03 and the truncation deleted. A sentence cut to fit a length is a fragment (G4) and the ellipsis it leaves is banned (N2). |
| `under-ban (delivery rule)` | `under-ban (owner rule)` |
| 'corroboration(s)' (5 sites) | one site, `oracleBetMarketEngine.ts:1266`, built from `goalCorroborationNotes` and `statBacking` |
| `baseRateChain` (4 sites) | one site, `oracleBetMarketEngine.ts:6793` |
| 36 `vetoedBy.push` sites | 36 call sites, 35 with reader-facing text. The 36th pushes `daVetoReason`, a variable, so there is no literal to inventory. |
| 2 `devilsAdvocate` sites | 1. The second grep hit is the type declaration. |
| `corroborationReasons` (5 sites) | one literal site at line 1266; the other four are the type and its uses. |
| Scraped commentary is ORACLE's prose | It is SportyBet's. A green-flag chip with `basis: "commentary"` now goes through `commentary_ste` and is quoted when the parser cannot recognise it (plan 4.3). |
| 'match' in prose, 'fixture' allowed as a technical name | `synonyms.json` lists `fixture` as its own W2 entry, because the engine used it heavily and 1,605 occurrences reached the reader. |

## Open questions for the wording review

1. **RESOLVED 2026-10-03 — 'ORACLE' is the subject.** The plan's rewrites
   alternate between 'the engine' and 'ORACLE'. `normalise()` in
   `phrase.ts` rewrites the subject on the way out, in both languages, so
   the decision lives in one place and a template cannot reintroduce the
   other one.
2. **'Did not select' vs 'did not board'.** The plan picks the first, and
   the book uses it.
3. **The waived variants.** 6 veto strings carry a 'waived by data-rich
   SEAT-CARRY' tail. The phrasebook splits them into `_waived` codes.
   Still unconfirmed by the owner.
4. **`veto.negative_ev` says 'percent'.** The report shows EV as a
   percentage in a cell. Still unconfirmed by the owner.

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

## Shipped, and what is still open

Everything below used to sit in a 'Not yet done' list. It shipped, so the
list now records what is real: the remaining findings, and the sites that
still have no code.

| Plan item | State | Evidence |
|---|---|---|
| Linter, word lists, tests (section 2) | done | `tools/ste_lint/`, `tools/ste_lint/test_ste_lint.py` |
| Phrasebook + reason codes in the engine (3.1) | done | `packages/engine/src/report/ste/`, `ReasonCode` fields on the candidate |
| Renderer tagging and conversion (4.1-4.2) | done | `ste_tag.py`; 0 untagged nodes on a 131,059-node report |
| Commentary parser (4.3) | done | `commentary_ste.py` |
| Glossary panel (4.4) | done | `ste_glossary.py`, abbreviation coverage test |
| Truncation removed (4.5) | done | `rationaleText`, no `slice(0,117)` |
| Unit + report enforcement (5.1-5.2) | done | `steReasonCodes.test.ts`, `ste_gate.py` in CI |
| Telegram caption lint (5.3) | **open** | no caption snapshot test yet |
| No selection/probability/stake change (acceptance 3) | verified | board diffed field by field before and after; identical but two census labels |

### The findings still on the report

The ratchet records **111** findings against the
committed fixture. They are the remaining work, and the rule counts are
the honest size of it:

| Rule | Findings | What they are |
|---|---|---|
| G4 | 41 | 37 are the LOW-TIER panel lead (an emoji opening the sentence), plus 4 genuine one-off fragments |
| N1 | 5 | the harness self-check line: `5/5`, `80 groups` |
| N3 | 1 | one `row(s).` in the quarantine line |
| S2 | 1 | the harness self-check line, over 25 words |
| W1 | 61 | single unapproved words in headings and chip labels (`skew`, `blind`, `class`, `n`, `catalogue`, `tol`, `quarantine`, `honesty`, `zero`, `owner`, `integrity`) |
| W4 | 2 | the harness self-check line, which is an engine diagnostic |

None of these is a selection or a probability defect. They are wording
in panel headings and one self-check line, and each ratcheted down in a
later pass.

### Engine sites with no phrasebook code yet

These still push reader-facing text with no code beside it, so the renderer
falls back to the string. The census shows them as `todo` in the table
above.

- **engine.ladder.audit** — 12 site(s)
- **engine.ladder** — 5 site(s)
- **engine.vetoedBy** — 1 site(s)
- **engine.gateReasons** — 1 site(s)

The family-ladder rows are the bulk of it (`engine.ladder`, 5 sites, and
`engine.ladder.audit`, 12). Those strings are the trail the engine prints
when it re-seats a row, and they are code-table values like `G2→goals`
and `S3+priced→suppression` rather than sentences, so the right fix is
probably to tag them as data the way `fr-protocol` is tagged, not to write a
phrasebook entry for each.
