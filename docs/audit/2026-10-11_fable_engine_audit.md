# ORACLE directive-mode audit — 2026-10-11 (Fable 5.1, independent, read-only)

Scope: Python engine (`tools/oracle_engine`) in directive mode and its 2026-10-09 output.
Run: `python -m tools.oracle_engine run --date 2026-10-09 --sidecar …json.gz --now 2026-10-09T14:25:00Z --out .tmp/fable_audit/run --analyst off`
→ 166 analysed, 86 STRONG + 9 SUPPORTED = 95 picks, 71 NO BET, 5 pivots, calibration (H, ρ, S) = (1.04, −0.10, 1.05).
Scratch scripts: `.tmp/fable_audit/a1_output.py … a6_data.py`.
Tags: **[V]** computed from frozen data/engine output · **[S]** cited source · **[I]** inference.

## Executive summary
1. **[V] 16 of 95 picks are negative-EV at the booked price**, incl. the #2 pick (Banker: Braunschweig v Kiel, 2H DC @1.39, EV −1.2%) and 5 legs of the 39-acca. The 3-pt edge gate is measured against the margin-free fair price; margins on these selections average 3.5–6 pts. (Orchestrator re-checked: 16 confirmed.)
2. **[V] Green flags are not independent.** Correlation of (p̂_k − fair) on 1X2 Home: Season–Table 0.72, Recent5–Table 0.65, Season–Recent5 0.59. Context = Season λ tilted 5%, green 10/10 where it applied. 42 of 86 STRONG reach 3 flags only via Table and/or Context. Three flags at r≈0.65 ≈ 1.3 independent signals.
3. **[V] Residual underdog bias after de-bias.** Within result types, (p_raw − fair) falls as fair rises (slope −0.18…−0.28); after the constant offset the low-fair quartile keeps +2…+4 pts phantom edge, the high-fair quartile −2…−5. AH offsets grow with the line (Away +0.5 +0.026 → +1 +0.082 → +2 +0.121).
4. **[V] Coherent before de-bias, incoherent after.** Raw pairs agree to 1e-16; 0/169 O/U and 0/472 AH monotonicity violations. After de-bias the same event differs by up to 2.6 pts (AH Away +0.5 vs DC Draw-or-Away), larger than the 2-pt flag margin; DNB Home vs AH Home(0) flag counts differ in 3/48 fixtures. Half-time grids imply an FT draw 1.3–1.6 pts below the FT grid.
5. **[V] Slips compound the error.** Market-implied expected return: Bankers ≈ −35% (≈10% win chance); 39-acca ≈ −95% (≈1 in 13 billion). Model claims +32% / +5,553%. The report shows neither.

## A. Findings
### A1 Football blind spots
| # | Blind spot | Evidence | Severity |
|---|---|---|---|
| 1 | No opponent-strength adjustment in Season/Recent5 | `source_families.py:129-176`; pi-ratings won the 2017 Soccer Prediction Challenge [S] | High (long-term) |
| 2 | No time decay (equal-weight season; hard 5-game cut) | Dixon & Coles ξ≈0.0065/half-week [S] | Medium |
| 3 | Reserve teams labelled Senior ("Jong …", "… 2") | #1 pick De Graafschap v Jong FC Utrecht [V] | High (cheap) |
| 4 | Injuries/lineups/referee/weather unused | availability 6/166, weather/referee/liveInjuries 0/166; lineup 76, disciplinary 162, squadAverages 158 present but ignored [V] | Medium |
| 5 | Real xG nearly absent; `google_ai` xG copies opponent proxy | xG(real) applies 3/166 [V] | Low now / High if it fires |
| 6 | Early-season small samples | median min games 9; 54/166 ≤ 8 [V] | Medium |
| 7 | Cup / cross-league μ mismatch | 4 picks [V] | Low–Medium |
| 8 | Motivation, manager change, derby, travel, promoted/relegated | not modelled | Low (Occam) |
| 9 | Overdispersion / score effects | O/U offsets flat (slope ≈0) [V] | Low |

### A2 Model/statistics
- Double shrinkage compresses strength gaps (consistent with the negative slope) [I].
- Model vs market: logit(fair) = −0.01 + 0.54·logit(p_raw) for 1X2 Home (n=137), r≈0.64; O2.5 slope 0.37 [V].
- Per-type constant de-bias is a 1-parameter fix for a 2-parameter (level + slope) problem [V].
- De-bias is partly circular: a green flag means "more bullish than the model usually is vs the market" — a relative signal; only outcomes prove it predicts wins.
- H2H ~uncorrelated with others; sign agreement with Season on DNB Home 44% [V] → mostly noise.
- (H, ρ, S) not over-fitted (3 slate means over 156 fixtures); the 30–60 per-type offsets are the larger, refitted-every-slate parameter load.
- FH-share clamp binds in 61/166; half grids use FT ρ → incoherent FT draw.
- Push: conditional p averaged across families (conditional of a mixture ≠ mixture of conditionals) — small [I].

### A3 Selection workflow
- Rank key's |green| largely counts data availability (5/5 beats 4/4 regardless of quality).
- Edge gate ignores margin → 16 −EV picks (2H DC margin 5.3, BH-U 5.7, DC 4.7, AH 4.1, O/U 4.6 pts).
- Proportional de-vig inflates favourite edges (favourite–longshot bias); Shin better on soccer (Štrumbelj 2014) [S].
- Pivot not tied to its trigger (Under 3.5 → Away −0.5 at Brann v Viking).
- Bankers labelled "safe" (≈10% market win chance).
- Odds band 1.25–3.2 sensible [S: Bolton & Chapman].

### A4 Data ingestion
- Odds 6.1–14.2 h old at kickoff (median 8.2 h); booking re-price only checks a >4% fall [V].
- Missing recent goals → 0: latent (0/1,659 missing on 10-09) [V].
- H2H shared-token skip drops all meetings in 4 fixtures (Galatasaray/Kasimpasa "Istanbul", Bala/Buckley "Town", …) [V].
- Proxy-xG exclusion works; `google_ai` treated as real (A1-5).

### A5 Output review
Numbers consistent with spec. Misleading to owner: "safe" Bankers; total odds without win chance (39-acca 652,950,747); EV hidden; "5/5 green" ≠ 5 independent confirmations; Jong FC Utrecht labelled Senior; spec §14.1 example describes the reference profile only.

### A6 Probability axioms
Family grids non-negative, normalised, truncation-absorbed. Raw pairs coherent; across market classes the combined p comes from different family mixtures; after de-bias same-event p differs:

| Pair | n | Δp after de-bias |
|---|---|---|
| AH Away(+0.5) vs DC Draw-or-Away | 121 | −0.026 |
| AH Home(+0.5) vs DC Home-or-Draw | 78 | −0.022 |
| AH Home(−0.5) vs 1X2 Home | 119 | +0.013 |
| DC Home-or-Away + 1X2 Draw − 1 | 16 | −0.015 |
| AH Home(+1.5) + AH Away(−1.5) − 1 | 15 | +0.016 |
| Over 1.5 + Under 1.5 − 1 | 23 | −0.011 |

## B. Benter / Occam / Tsitsiklis
Sources: Benter 1994 (primary text; combined `c ∝ exp(α·log f + β·log π)`, R² 0.1016 model / 0.1237 public / 0.1327 combined; tipster+public 0.1239), Bolton & Chapman 1986, Hubáček et al. 2019, Walsh & Joshi 2024 (calibration-selected +34.7% ROI vs accuracy-selected −35.2%), Štrumbelj 2014 (Shin), Baker & McHale 2013 (shrunk Kelly), Dixon & Coles 1997, Karlis & Ntzoufras 2003, Boshnakov et al. 2017, Constantinou & Fenton 2013.

| Element | Verdict |
|---|---|
| Ω per match, one base distribution, event algebra, axiom tests in CI | ADOPT |
| EV = p·b − (1−p) | ADOPT as gate, never ranker |
| Benter second-stage blend (fit on outcomes) | ADAPT — shadow pilot; gate + stake only; needs owner waiver of spec §1.4 |
| 100+-variable conditional logit | REJECT for now (no outcome labels) |
| Calibration (Brier, reliability, Platt/isotonic) on all analysed fixtures | ADOPT |
| Kelly | ADAPT: quarter-Kelly on blended p, capped; never Kelly accas |
| Realised vs theoretical EV + CLV headline | ADOPT |
| Slip win chance (model vs market) | ADOPT |
| Occam: fewer knobs | ADOPT: drop Context vote, group Season+Table, pilot H2H removal, few outcome-fitted recalibration params; keep (H, ρ, S) |

## C. Proposals (ranked)
| # | Proposal | Effort | Bump | Mark |
|---|---|---|---|---|
| 1 | EV ≥ 0 gate at booked odds (filter only) | 2 h | Yes | ADOPT-NOW |
| 2 | Context display-only (no vote) | 1 h | Yes | ADOPT-NOW |
| 3 | Reserve pattern: `^Jong\s`, `\s2$`, `\sU-?2[0-3]$`, `\sAm(ateur)?$` | 0.5 h | Yes | ADOPT-NOW |
| 4 | Nightly settle every analysed fixture + closing odds; store per-family p_raw, fair, Shin fair | 4 h | No | ADOPT-NOW |
| 5 | HTML: slip P(win) model vs market, EV column, red −EV badge, rename Bankers | 3 h | No | ADOPT-NOW |
| 6 | Live re-check of edge + EV at booking | 3 h | No | ADOPT-NOW |
| 7 | Evidence groups ({Season+Table}=1, Recent5, H2H, xG) | 4 h | Yes | PILOT-IN-SHADOW |
| 8 | Logit recalibration per class (a + b·logit p) instead of per-type constant | 6 h | Yes | PILOT-IN-SHADOW |
| 9 | Benter blend for EV gate + stake only | 8 h | Yes | PILOT-IN-SHADOW (owner waiver §1.4) |
| 10 | Shin de-vig for fair | 3 h | Yes | PILOT-IN-SHADOW |
| 11 | Coherent HT/FT score model | 5 h | Yes | LATER |
| 12 | H2H: track Brier; drop if no skill after 300; fix shared-token skip | 2 h | If dropped | PILOT-IN-SHADOW |
| 13 | pi-ratings / time-decayed strengths replacing Season | 20–30 h | Yes | LATER |
| 14 | Quarter-Kelly on blended p | 2 h | No | LATER |
| 15 | EV-first ranking / 100-var logit / bivariate Weibull now | — | — | REJECT |

Sources: https://www.gwern.net/doc/statistics/decision/1994-benter.pdf · https://ideas.repec.org/a/inm/ormnsc/v32y1986i8p1040-1060.html · https://ideas.repec.org/a/eee/intfor/v35y2019i2p783-796.html · https://arxiv.org/abs/2010.12508v1 · https://researchportal.bath.ac.uk/en/publications/machine-learning-for-sports-betting-should-model-selection-be-bas/ · https://arxiv.org/pdf/2604.17194 · https://link.springer.com/article/10.1007/s10479-022-04722-3 · https://pypi.org/project/shin · https://ideas.repec.org/a/inm/ordeca/v10y2013i3p189-199.html · https://arxiv.org/pdf/1701.02814 · https://arxiv.org/pdf/2508.05891 · https://penaltyblog.readthedocs.io/en/latest/models/overview.html · https://ftp.math.utah.edu/pub/tex/bib/idx/jrss-d-2000/52/3/381-393.html · https://ideas.repec.org/a/eee/intfor/v33y2017i2p458-466.html · https://mlanthology.org/mlj/2019/hubacek2019mlj-learning · https://mlanthology.org/mlj/2024/yeung2024mlj-evaluating

## Owner decisions (2026-10-11)
- #1 EV ≥ 0 gate — APPROVED
- #2 Context display-only — APPROVED
- #3 Reserve-team pattern — APPROVED
- #6 Live edge + EV re-check at booking — APPROVED
- #4 Settle every analysed fixture nightly + closing odds — APPROVED
- #5 Honest report (slip win chance model vs market, EV column, −EV badge, rename Bankers) — APPROVED
- #7 Evidence groups — APPROVED, LIVE (no shadow)
- #8 Two-parameter logit recalibration per market class — APPROVED, LIVE (no shadow). Interim: fitted slate-wide vs the de-vigged market until ≥ N settled outcomes exist (from #4), then auto-switch to the outcome fit.
- #9 Benter blend for EV gate + stake — APPROVED, LIVE; owner waives spec §1.4 for the gate/stake only. Interim equal-weight log blend until α, β are fitted on settled outcomes.
- #10 Shin de-vig — APPROVED, LIVE
- #11 Coherent HT/FT score model — APPROVED, NOW
- #12 H2H shared-token fix + auto-drop if no skill after 300 settled — APPROVED
- #13 pi-ratings, #14 quarter-Kelly — LATER (auditor default); #15 EV-first ranking / 100-var logit / bivariate Weibull — REJECT
