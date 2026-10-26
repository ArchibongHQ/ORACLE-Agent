# Owner approval plan — Occam's Law and the missing Home/Away (1X2) markets

**Date:** 2026-10-25
**Status:** proposal — nothing in this document has been implemented
**Method state audited:** `method_2026-10-25.json` (the live run of 2026-10-25)
**Author's rule:** every number below is reproduced by a script in Appendix A. Three
earlier readings in this investigation were reversed by measurement and are recorded
in §3.6 so they are not re-litigated.

---

## 0. Read this page first

**The question.** Why do Home/Away (1X2) markets never appear on the 39-pick board,
even though both are enabled and pass the contract gate? And how should Occam's Law —
prefer the simplest explanation and the fewest moving parts — be applied to ORACLE?

**The answer, in one sentence.** 1X2 is not disabled, not gate-starved and not
broken: 54 1X2 legs reach STRONG tier, but the board admits legs by two wildly
different standards — a leg carrying a third green evidence flag needs an edge of only
**+0.0599** to take a slot, while a leg without one needs **+0.1487** — and 1X2's best
leg is **+0.1455**. It misses by **0.0032**.

**The diagnosis — two ordinary rules compounding.** Neither rule is exotic, and each is
defensible alone.

1. **`p_min = 0.50` is a coin-flip threshold.** Applied to a three-outcome market it
   deletes **89% of 1X2 legs** (10.9% survive for Home, 5.1% for Away). It also deletes
   **10 of the 13** 1X2 legs that scored all three green flags. The single 1X2 leg with
   the largest disagreement in the whole book (edge **+0.2328**) is not rescued — the
   veto deletes it for disagreeing too much.
2. **The survivors are ranked green-count-first.** `k_f`
   (`tools/oracle_engine/directive_select.py:1392`) puts the raw green count ahead of
   edge, and that count is capped at 3 — so 38 fixtures hold a `g=3` leg, those 38 take
   34 of the 39 slots at edges as low as **+0.0599**, and the 5 leftover slots are
   contested at **+0.1487** and above.

1X2 loses both ways: the threshold strips its `g=3` legs, then the ranker charges its
remaining `g=2` legs the *ceiling* price. The board is therefore neither "the best bets"
nor "the most evidenced bets" — it is one threshold thinning a count that a second rule
then spends.

**What this is not.** There is no bug to patch, and no gate to relax. The board has no
stated objective — it is the emergent residue of ~9 boolean gates, 4 recalibration
classes, 3 slate dials and a 6-key sort, each added to fix a specific past complaint.
Occam's Law does not say "remove features"; it says "state one objective, and let
everything else be a consequence of it". Right now the objective is unstated, so a
0.0032 edge gap decides something nobody chose.

**What I recommend approving.** Seven items (§5), of which **two are decisions only the
owner can make**. They are ordered by evidence strength, not by size:

| # | Item | Effort | Risk | Role |
|---|------|--------|------|------|
| A1 | State the board's one objective in writing, before any code changes | 1 h | none | prerequisite |
| A2 | Decide whether 1X2 coverage is a *requirement* or an *outcome* | 30 min | none | **owner decision** |
| **A4** | **Make `p_min = 0.50` market-aware** — it deletes 89% of 1X2 legs and 10 of its 13 best-evidenced ones | ~2 h | **low** | **root cause** |
| A3 | Make the admission standard uniform: rank by edge (or edge/share), not raw flag count | ~1 day | medium — changes board composition | contributing |
| A5 | Reconcile the veto/rank contradiction (`veto_abs_gap` vs edge ranking) | ~2 h | low | contributing |
| A7 | Document the invariants that are *deliberate* so they are never "fixed" | 1 h | none | hygiene |
| ~~A6~~ | ~~Unify the two selectors~~ — **withdrawn**: measured, the two selectors already agree (§3.7) | — | — | **retired** |

A4 comes before A3 because A3 has nothing to rank until A4 stops deleting 1X2's
best-evidenced legs. A4 is also the cheapest item on the list — one JSON value.

**What I recommend against** (§6): changing the 39 cap, changing Shin de-vig, adding a
1X2-specific rule, or relaxing `veto_abs_gap`. Each is either already correct or would
trade one unexplained behaviour for another.

---

## 1. The 1X2 funnel — what actually happens to every leg

All figures from the live run, 819 fixtures in the slate, 690 carrying priced
candidates, 20,783 candidate legs in total.

| Stage | `x12_h` (Home) | `x12_a` (Away) |
|---|---|---|
| Candidates priced | 689 | 689 |
| Pass the contract gate (`p_min` 0.50, `edge_min` 0.03, `veto_abs_gap` 0.15) | **75** (10.9%) | **35** (5.1%) |
| Reach STRONG tier | **36** | **18** |
| Legs carrying a third green flag (`green = 3`) | 9 | 4 |
| Best edge available (STRONG, gate-passing) | +0.1455 | +0.1442 |
| **Rows on the 39-pick board** | **0** | **0** |

`x12_d` (Draw) has zero candidates: excluded by owner decision on 2026-10-16. That is a
ruling, not a defect, and is out of scope here.

So 54 1X2 legs at STRONG tier produced zero board rows. Where did they go? All 54
were traced individually, and the answer is not what it first appears:

| Outcome for the 54 STRONG 1X2 legs | Count |
|---|---|
| Lost inside its own fixture to another `g=3` leg (edge tie-break) | **2** |
| Its fixture produced no board row at all | **52** |
| **Shipped on the board** | **0** |

The 2 are ordinary and worth naming: `x12_a` +0.0779 lost to `bhu15_no` +0.1445, and
`x12_h` +0.1054 lost to `ah_h_-0.5` +0.1105. Both winners are `g=3` legs in the same
fixture with the same `share` (1.0), so the tie-break on edge decided. No market was
favoured; two `g=3` legs simply met.

The 52 are the finding. Their fixtures produced no board row at all, so the board never
even saw them. Eight cleared the board's *stated* edge floor of +0.060 comfortably and
still never shipped:

```
sr:match:73629984  x12_h  +0.1455
sr:match:72388052  x12_h  +0.1449
sr:match:72595174  x12_a  +0.1442
sr:match:73206884  x12_a  +0.1424
sr:match:72398762  x12_a  +0.1403
sr:match:72735850  x12_a  +0.1389
sr:match:73628716  x12_h  +0.1376
sr:match:71925068  x12_h  +0.1322
```

Every one of these clears the floor. Every one loses anyway. That is the contradiction
this plan exists to resolve, and §2.3 states it in one table.

---

## 2. The mechanism — proved, not inferred

### 2.1 The board, by the numbers

| Quantity | Value |
|---|---|
| Board rows | 39 |
| Distinct fixtures on the board | 39 (one pick per fixture) |
| Distinct markets represented | 19 |
| Rows whose leg carries `green = 3` | **34** |
| Rows whose leg carries `green = 2` | 5 |
| Board edge range | **+0.0600 … +0.1500** |
| Rows at edge ≥ 0.145 (against the 0.150 veto ceiling) | 8 |

### 2.2 The pool it is drawn from

| Quantity | Value |
|---|---|
| Fixtures in the slate | 819 |
| Candidate legs priced | 20,783 |
| Fixtures with at least one priced leg | 690 |
| Fixtures that produced a pick | 398 |
| STRONG legs in the pool | **4,090** |
| Fixtures holding at least one STRONG leg | **600** |
| STRONG legs with `green = 3` | 319 |
| STRONG legs with `green = 2` | 3,771 |
| Fixtures holding a **gate-passing** `green = 3` STRONG leg | **38** |
| … of those 38, how many took a board slot | **34** |
| Slots left over for `green = 2` legs | **5** |

The 398 → 39 collapse is the whole story: 398 fixtures each contribute exactly one leg,
and 359 of those legs never reach the owner.

### 2.3 The two admission standards

This is the finding. Because `k_f` compares `green` (the raw count) before it compares
`edge`, a third green flag is worth more than nine percentage points of measured edge:

| Leg | Green | Applicable | Edge | Board slot? |
|---|---|---|---|---|
| `cor_a_o55` | 3 | 3 | **+0.0599** | **yes** — cheapest admission on the board |
| `shdc_x2` | 3 | 3 | +0.0655 | yes |
| `cor_a_o45` | 3 | 3 | +0.0662 | yes |
| `dc_1x` | 2 | 2 | +0.1499 | yes — only because a slot was left |
| `tth_o25` | 2 | 2 | +0.1492 | yes — leftover slot |
| `dc_x2` | 2 | 2 | +0.1488 | yes — leftover slot |
| `ah_h_-0.5` | 2 | 2 | +0.1488 | yes — leftover slot |
| `ou_2h_o15` | 2 | 2 | +0.1487 | yes — **the last leftover slot** |
| **`x12_h` best leg** | **2** | **2** | **+0.1455** | **no — 0.0032 short** |
| **`x12_a` best leg** | **2** | **2** | **+0.1442** | **no — 0.0045 short** |

Read the first and the ninth row together. A corner leg at **+0.0599** is on the board.
The best 1X2 leg at **+0.1455** is not. Two and a half times the measured edge, and it
loses.

And note that the losing 1X2 legs are in the *same class* as the winning `green = 2` legs:
same green count (2), same applicable count (2), same `group_share` (1.0). They are not
disadvantaged by evidence. They are disadvantaged by 0.0032 of edge against a bar that
only exists for the five leftovers.

### 2.4 Why 1X2 can almost never produce that third flag

Green flags are counted per **evidence group** — `SeasonTable`, `Recent5`, `H2H`, `xG`
(`contract/method_params.json → evidence_groups`, §16.3). A group is applicable if any
member is applicable; green if every applicable member beats the market by
`green_margin` 0.02.

The distribution of `green` for 1X2 legs is:

| Green flags | `x12_h` | `x12_a` |
|---|---|---|
| 0 | 311 | 257 |
| 1 | 209 | 230 |
| 2 | 160 | 198 |
| **3** | **9** | **4** |

Thirteen legs out of 1,378. Across the whole slate, 319 of 4,090 STRONG legs (7.8%) carry
`green = 3`; for 1X2 it is 0.9%. An 8.6× gap. The reason is structural: every other major
market's settlement is a function of goals (`Over 2.5`, `BTTS`, handicaps, team totals),
and the evidence groups are overwhelmingly goal-shaped. 1X2's settlement is a function of
*which* goals went where — a stricter question the same evidence answers less often.

**But 1X2 is not locked out of the STRONG tier.** Of its 54 STRONG legs, **52 qualify
through the `green == applicable` branch** (green = 2, applicable = 2, `group_share` =
1.0) — the rescue clause in the tier rule works exactly as designed. The tier is fine.
What fails is the *board*, because all 52 of those legs land in the `green = 2` tier,
where admission costs **+0.1487** (§2.3).

That distinction matters for the fix: there is nothing wrong with how ORACLE decides a leg
is strong. There is something wrong with it charging two different prices for a board slot.

**Where the thirteen died.** This is the most decisive table in the audit. Each of the 13
`green = 3` 1X2 legs was traced to the rule that removed it:

| Removed by | Count | Detail |
|---|---|---|
| `p_min` 0.50 | **10** | `p_vote` = 0.2070, 0.2871, 0.3514, 0.3599, 0.3686, 0.3880, 0.4153, 0.4349, 0.4556, 0.4569 |
| `veto_abs_gap` 0.15 | **1** | `x12_a` at edge **+0.2328** — the largest disagreement in the 1X2 book |
| Reached the gate | **2** | both displaced *inside their own fixture* by another `g=3` leg in an ordinary tie-break |

The two survivors — `x12_a` +0.0779 and `x12_h` +0.1054 — were beaten by `bhu15_no`
+0.1445 and `ah_h_-0.5` +0.1105 respectively. Both are `g=3`, both share 1.0, so edge
decided; nothing 1X2-specific happened. Note their edges: the only two 1X2 legs that clear
every gate have edges *below* the `g=2` board bar. Even a perfect run would not have put
them on the board as `g=2` entries.

Ten of thirteen, removed by a single threshold. That is the answer to "why does 1X2 never
reach the board", and it is one line of configuration, not an architectural bias.

### 2.5 The board mix nobody chose

The 19 markets on today's board, with row counts:

```
ou_2h_o15 (6)   shdc_1x (5)    cor_a_o45 (4)   bhu15_no (3)   shdc_x2 (3)
cor_a_o55 (3)   ah_h_-0.5 (2)  dc_x2 (2)
cor_t_o105 / ah_h_0.5 / ou_1h_o15 / ou_o3 / cor_h_o45 / cor_a_o35 /
tth_o05 / tta_o05 / cor_a_o25 / dc_1x / tth_o25   (1 each)
```

Six of the 39 rows are second-half Over/Under 1.5, five are second-half double chance,
and seven are corners. Nobody specified any of that. It is the residue of which markets
score a third green flag often enough to buy a slot cheaply — corners contribute 7 of the
39 rows and include both the cheapest admission on the board (`cor_a_o55` at +0.0599) and
one of the widest dispersions in the pool.

### 2.6 The residual, and the discovery it exposed

38 fixtures hold a **gate-passing** `green = 3` STRONG leg; only 34 board rows are
`green = 3`. The other 4 are fully explained, and the explanation is the single most
important finding in this audit.

| Fixture | Its best `g=3` leg | What was picked instead |
|---|---|---|
| `sr:match:72036248` | `btts_no` +0.0968 | **nothing** — `no_bet = True`, no pick at all |
| `sr:match:72608034` | `cor_a_o35` **+0.1069** (g=3, share 1.0) | `shdc_x2` **+0.1418** (g=**2**, share 1.0) |
| `sr:match:73265464` | `cor_a_o35` **+0.1047** (g=3, share 1.0) | `shdc_x2` **+0.1267** (g=**2**, share 1.0) |
| `sr:match:72961050` | `ou_u35` **+0.1020** (g=3, share 1.0) | `shdc_x2` **+0.1186** (g=**2**, share 0.667) |

**No selector is inverted — and that is worth saying plainly.** I tested the tempting
hypothesis that the per-fixture pick ranks on edge while the board ranks on green. It is
false: across all 398 picks, the pick is the fixture's **highest-green-count** leg in
**379 (95.2%)** and the highest-edge leg in only **81 (20.4%)** — a subset of the same 379.
The pick and the board share a key. All 19 exceptions are *eligibility* exclusions: in
16 of them the greener leg had already failed `p_min`, 2 were `selectable = False`, and
1 had `sop_ok = False`. Not one lost on price.
`records[].pick` and the board do not disagree about how to rank; they disagree about
nothing at all.

The arithmetic closes exactly:

```
38  fixtures with a gate-passing g=3 STRONG leg
 -1  no_bet (72036248)                     -> no pick at all
 -3  the g=3 leg was not eligible          -> pick fell to a g=2 leg (sel=False x2, 1 deeper)
 ---
 34  picks carrying g=3                     -> all 34 took a board slot
 +5  g==a leftover slots                    -> 39 rows
```

34 + 5 = 39. Every board row is accounted for and no leg is left unexplained — which is
what makes this a diagnosis rather than a story. Getting here required killing four
looser hypotheses (§3.7), three of which are the ones a hurried audit would have shipped.

---

## 3. The audit, stage by stage

The brief was: audit fixture analysis → market selection → pick logic to analyst-grade
standard. Here is each stage, what it does, what the live run shows, and a verdict.

### 3.1 Fixture analysis — **sound**

The engine builds a bivariate-Poisson-style score grid per fixture and calibrates it
across the slate (`tools/oracle_engine/slate_calibration.py`). Three dials are
grid-searched so the model's slate-wide means for P(home), P(draw) and P(over 2.5) match
the de-vigged book: home advantage `H`, low-score correction `rho`, goal level `S`.
Ordering is `H` outer, `rho` middle, `S` inner, strict `<`, first minimum wins.

The guard that matters: *no single fixture is ever anchored to its own price* (§1.4).
That is the correct protection against the classic trap of recalibrating a model to the
very market it is being compared against.

**Verdict: keep.** This stage is doing what an analyst would do.

### 3.2 Market selection — the gates — **mis-specified for 3-way markets**

Contract gates, verbatim from `contract/method_params.json`:

| Gate | Value | Applies to |
|---|---|---|
| `p_min` | 0.50 | `p_vote` |
| `edge_min` | 0.03 | `g = p_vote − fair` |
| `veto_abs_gap` | 0.15 | `|g|` |

The first two problems are arithmetic, not opinion.

**Problem 1 — `p_min = 0.50` is a coin-flip threshold applied to a three-outcome
market.** By construction, one of three outcomes must exceed 0.50, two need not. Measured
effect on 1X2:

| | `x12_h` | `x12_a` |
|---|---|---|
| Gate pass rate as configured | 10.9% | 5.1% |
| Median edge of the passing legs | +0.018 | **+0.029** |

The away market is filtered **2.1× harder** than the home market, while carrying the
*better* median edge. That is a structural home bias in a product that has no stated
home preference. Dropping `p_min` alone lifts qualifying legs from 3,132 to **5,793**,
of which 1X2 is 248 + 302.

**Problem 2 — the veto and the ranking point in opposite directions.** `veto_abs_gap`
rejects any leg whose disagreement with the market exceeds 15 percentage points: 2,166
of 20,783 legs (10.4%). Every surviving leg therefore has edge in `[0.03, 0.15]`. The
board then fills its last 5 slots by edge **descending** (§2.3), so the survivors that
disagree *most* are precisely the ones admitted at the margin. The system excludes the
legs it distrusts for disagreeing too much, and then spends its remaining capacity on
whatever disagrees most among those it kept. It is chasing the very quantity it just
called evidence of error. Eight of the 39 board legs sit at ≥0.145 — hard against the
ceiling.

**Verdict: `p_min` needs a market-aware form; the veto/rank contradiction needs one of
the two to move.**

### 3.3 Evidence and STRONG tier — **well-built, but the score is used as a rank key**

The tier rule (`_flags_strong`, `directive_select.py:729`):

```
STRONG  =  opposing == 0 and ( green >= 3  or  ( green >= 2 and green == applicable ) )
```

Four evidence groups (§16.3): `SeasonTable` (Season + Table), `Recent5`, `H2H`,
`xG(real)`. A group is applicable if any member is; green if every applicable member
beats the market by 0.02; opposing if any member is 0.02 below.

This is a sound, conservative tier definition — it demands unanimity (no opposition) and
either breadth (3 groups) or completeness (all applicable groups green).

The error is not the definition. The error is that the *count* is then reused as the
primary **sort key**, which makes it do work it was never designed for. I tested the
obvious counter-hypothesis that 1X2 is starved of applicable groups, and it is false:

| Market | share of gate-passing legs with 2 applicable groups | with 3 |
|---|---|---|
| `x12_h` | 92.0% | 6.7% |
| `x12_a` | 91.4% | 8.6% |
| `ou_o25` | 94.0% | 6.0% |
| `bhu15_no` | 89.6% | 10.4% |
| `dc_x2` | 95.5% | 3.6% |

Nearly every leg in every market has 2 applicable groups. 1X2 is *typical* here, not
exceptional. `group_share` (green ÷ applicable) is already computed at
`directive_select.py:680` and carried on every candidate — and `k_f` uses it only as the
**second** key, behind the raw count.

**Verdict: keep the tier; stop using the raw count as the rank key.**


### 3.4 Pick logic — **one key used consistently; the key is the problem**

`k_f` (`directive_select.py:1392`) is the cross-fixture key, compared descending:

```python
def k_f(rec, c, cfg):
    g, _, _, share = counts(c)          # g = raw green count, share = g/applicable
    edge, p = c.get("edge_vote", c["edge"]), c.get("p_vote", c["p"])
    if cfg["rank_reference"]:
        return (g, share, edge, p)
    prio = 2 if rec["labels"]["goal_rich"] else (1 if rec["labels"]["senior"] else 0)
    if cfg.get("kf_market_chance"):     # §19.6
        return (g, share, prio, c["fair"], edge, p, rec["dq"]["score"])
    return (g, share, prio, edge, p, rec["dq"]["score"])
```

`g` is first. `share` second. `prio` third — a label-derived promotion that outranks
edge. `edge` is only fourth.

Consequences, all measured:

- A third green flag outranks **any** edge difference (**§2.3**: 0.0599 admitted,
  0.1455 refused).
- `prio` (goal-rich → 2, senior → 1) outranks edge. A leg in a goal-rich fixture beats a
  higher-edge leg in a non-goal-rich fixture, regardless of price.
- The within-fixture ranker at `directive_select.py:833` (`rank_R`) is
  `R = (-tier_rank, -|green_groups|, -group_share, -g, -p_vote, …)` — the same raw count,
  same position, sorted ascending. Two functions, one ordering. That consistency is a
  virtue: there is **no** disagreement between `records[].pick` and the board (measured:
  95.2% of picks are their fixture's highest-green leg, and every exception is an
  eligibility exclusion, §2.6).

So the defect is not that two selectors disagree. It is that **one selector is used
everywhere and it ranks on a proxy instead of the objective.** `green` is a *count of
evidence groups in agreement*, capped at 3, computed from groups whose sizes differ — and
it is being used as if it were a quality score.

**Verdict: keep one ranker, change its key (A3). Keep `p_min` out of the evidence count's
way (A4).**

### 3.5 Slip and render layer — **cleared of suspicion**

This was the first hypothesis and it was wrong. `directive_slips.py:576` returns `True`
for TOP39 before the `slip_eligible` test runs, so the board — which *is* the TOP39 slip —
is exempt from `slip_eligible`. `slip_eligible` only bites on `THEMED_SLIPS`
(`SLIP_ORDER_SEVEN[7:]`). `x12_h`/`x12_a` carry `slip_eligible: ["RESULTS"]`, and the
RESULTS slip independently shows 0 1X2 legs — consistent with §2, not causal.

**Verdict: not the cause. Recorded so it is not re-investigated.**

### 3.6 What is already analyst-grade — do not touch

Credit where due, and a warning against "fixing" working parts:

| Component | State | Evidence |
|---|---|---|
| **De-vig** | **Shin** (§16.5), `contract/method_params.json → devig.method` | Correct choice. Proportional normalisation is known to distort longshots; Shin exists to price insider-driven bias. Already right. |
| Proportional kept only as display | `fair_prop` | Good: display and decision are separated. |
| Class recalibration §16.4 | `R` b=0.794 (n=13,448), `G` b=0.918 (n=16,829), `C` b=0.542 (n=1,967), `H` identity (n=2,228) | Fitted on **settled outcomes**, not on today's prices. This is the right source. |
| Slate dials H/rho/S | grid-searched per run | Correct, and insulated from single-fixture anchoring. |
| Shrink weight | `w = 0.15` uniform across every market | Uniform means it is not a hidden discriminator. Good. |
| Per-bet-type offsets | all `None` — superseded by §16.4 | Nothing is silently debiased for one market and not another. Good. |
| 39 cap | a **maximum**, not a quota (PIPELINE_MAP §3b) | Leave it. |
| Exactly 4 booking codes, de-vig partner rule | invariants | Leave them. |

### 3.7 Four readings I reversed — recorded so they are not repeated

1. **"1X2 is gate-starved."** False. 75 and 35 legs pass; `dc_x2` passes fewer.
2. **"1X2 has only 2 applicable evidence groups, so `green == applicable` never fires."**
   False. 92% of *every* market's legs have 2 applicable groups; 1X2 is typical — and the
   clause does fire, for 52 of 54 STRONG 1X2 legs.
3. **"Thin markets show larger measured edge, so the board is chasing illiquidity."**
   False. Median-of-medians edge is +0.017 for thin markets and +0.018 for deep markets —
   no gradient. Corner markets instead show a wide symmetric dispersion
   (`cor_a_o65` +0.145 … `cor_h_o25` −0.129), which is the signature of noise, not edge.
4. **"Two inverted selectors: the pick ranks on edge, the board ranks on green."**
   **False, and this one was nearly shipped.** The per-fixture pick is green-first in
   **379 of 398** cases (95.2%) and edge-first in only 81 (20.4%). Of the 19 fixtures where
   a greener leg existed and lost, **16 lost to `p_min`**, 2 to `selectable = False`, and
   1 to `sop_ok = False` — every one an eligibility gate, none a preference. There is no selector conflict; there is one
   selector with a bad key. Had I written the inversion into the plan, item A6 would have
   sent a developer to unify two functions that already agree — and the real culprit
   (`p_min`) would have shipped unchanged.

The mechanism in §2 survived all four tests, but only after test 4 rewrote *which* rule is
named as primary. What the tests killed, they killed cheaply — which is the point of
running them before writing the fix, not after.

---

## 4. Occam's Law — the diagnosis

### 4.1 What Occam's Law actually asks for

Occam's razor is usually misread as "use fewer features". The version that matters for a
betting system is: **the number of independent, unstated decision rules should be zero.**
A system is "simple" when every output can be traced to one stated objective, not when it
has few lines of code. A system with nine gates and no objective is more complicated than
one with a single objective, even if it has more code.

### 4.2 What ORACLE currently decides with

Count the independent rules that each get a veto over what the owner sees:

| # | Rule | Where |
|---|---|---|
| 1 | `p_min` 0.50 | contract gate |
| 2 | `edge_min` 0.03 | contract gate |
| 3 | `veto_abs_gap` 0.15 | contract gate |
| 4 | STRONG tier (3 conditions) | `_flags_strong` |
| 5 | `green` count, descending | `k_f` key 1 |
| 6 | `group_share`, descending | `k_f` key 2 |
| 7 | `prio` (goal-rich / senior) | `k_f` key 3 |
| 8 | `edge`, descending | `k_f` key 4 |
| 9 | `dq.score`, descending | `k_f` key 6 |
| 10 | one pick per fixture | slip builder |
| 11 | 39 cap | owner invariant |
| 12 | class recalibration (4 curves) | §16.4 |
| 13 | shrink `w` | §17.2 |
| 14 | slate dials H/rho/S | §6 |

Fourteen. None of them says what the board is *for*. Each was added to suppress a
specific past failure, and each is individually defensible. Their conjunction is not.

### 4.3 The three symptoms of an unstated objective

All three are present:

1. **A 0.0032 gap decides an owner-visible outcome** (§2.3). No one chose that 1X2 should
   be absent; a four-decimal tie did.
2. **A veto and a ranking that contradict each other** (§3.2). The system distrusts large
   disagreement and then sorts by it.
3. **A proxy is spent as if it were the objective** (§3.4, §2.4). The green count is a
   count of agreeing evidence groups, capped at 3, and it decides both fixtures and slots.
   Worse, the threshold that governs the count (`p_min`) is calibrated as if every market
   were two-way, so the count is thinned hardest exactly where evidence is scarcest — and
   then the thinned count is the thing being ranked.

None of these is a coding bug. Each is what happens when a rule is added without an
objective to attach it to.

### 4.4 The Occam statement I recommend the owner adopt

> **The board is the 39-leg portfolio with the highest expected log growth, subject to
> one leg per fixture, priced after Shin de-vig, using probabilities calibrated on
> settled outcomes. Every other rule is a sanity assertion that can only reject a leg
> for being malformed or unpriced — never for being merely less preferred.**

Why log growth and not edge: edge is a first-moment quantity, and maximising it prefers
the noisiest estimates. Expected log growth (the Kelly criterion) is the quantity that
compounds, and it automatically penalises the variance that a raw-edge ranking ignores.
Kelly's own reference work is explicit that **practitioners bet a fraction of Kelly
precisely "to reduce the chance of ruin, reduce volatility, and account for model
error"** — which is the same admission that a measured edge is not a certain edge.
See §7 for sources.

Under that statement:

- `green >= 3` stops being an admission ticket and becomes a confidence input.
- `prio` stops outranking edge; it can only break ties.
- `p_min` becomes "is this leg priceable", not "is this the favourite".
- `veto_abs_gap` becomes a data-integrity assertion (reject impossible disagreements),
  which is the job it was written for.

### 4.5 The honest part: there may be no fix, only a decision

If the owner's requirement is "the board must sometimes show Home or Away", then that is
a **coverage requirement**, and it cannot be derived — it must be stated. Two honest
options:

- **"1X2 coverage is a requirement."** Then specify it: *when a 1X2 leg passes the
  contract gate and reaches STRONG, at least one 1X2 leg appears on the board.* This
  costs one board slot and is trivial to implement (A2 + A3).
- **"1X2 coverage is an outcome."** Then the current behaviour is *correct*, and the
  right action is to document that 1X2 is a deliberately reserve market that ships only
  when it wins on merit — and to stop treating its absence as a defect.

Both are defensible. What is not defensible is leaving it unstated, because then the
answer to "why is Home/Away missing?" is "because a corner leg scored 0.0599 and yours
scored 0.1455" — which is true, and which nobody can defend to a customer.

**This decision is A2, and it gates A3 together with A4. I am not proposing to make it for
you.**

---

## 5. The approval items

Each item states: what changes, where, why, the measured evidence, expected effect, effort,
risk, and how to verify and roll back. Nothing is implemented.

One item (**A6**) is listed as **withdrawn**: it was proposed, measured, and disproved
during this review. It is kept in the document because a withdrawn item with its
disproving measurement attached is worth more than a tidy list — it stops the next person
re-proposing it.

---

### A1 — Write down the board's objective before touching code

**What.** Add one paragraph to `docs/PIPELINE_MAP.md` §3b stating what the 39-pick board
is for, in the form given in §4.4. No code changes.

**Where.** `docs/PIPELINE_MAP.md` §3b (board + booking invariants).

**Why.** Fourteen rules currently decide the board and none states the goal. Until the
goal exists, every subsequent change is a preference dressed as a fix, and "why is Home
missing?" has no answer except a four-decimal tie.

**Evidence.** §4.2 (fourteen rules), §4.3 (three symptoms).
**Effort.** 1 hour.  **Risk.** None — documentation only.
**Verify.** The paragraph names a single ranking quantity and states that the other
thirteen rules may only reject, not prefer.

---

### A2 — OWNER DECISION: is 1X2 coverage a requirement or an outcome?

**What.** Decide one of:

- **(a) Requirement.** "When a 1X2 leg passes the contract gate and is STRONG, at least
  one 1X2 leg appears on the board."
- **(b) Outcome.** "1X2 ships only when it wins on merit; its absence is expected and
  will be documented."

**Where.** Owner decision; recorded in `docs/PIPELINE_MAP.md` §3b and `HANDOFF.md`.

**Why.** This is not a technical question and cannot be derived from the data. Under (b),
1X2's current absence **is correct behaviour** and the only defect is that nobody wrote
that down. Under (a), a concrete mechanism is needed, and the cheapest honest one is a
coverage constraint — not a gate relaxation, which would flood the board.

Note that (b) does **not** make A4 optional. A4 is about whether `p_min` is a correct
filter, which is a separate question from whether 1X2 must appear on the board. An owner
who answers (b) should still approve A4, because deleting 10 of 13 well-evidenced legs is
a defect regardless of which market they belong to.

**Evidence.** §2.3 (the 0.0032 gap), §1 (54 STRONG legs, 0 rows).
**Effort.** 30 minutes of owner time.  **Risk.** None.
**Blocks.** A3 cannot be specified until this is answered.

---

### A3 — Rank on one quantity instead of two admission standards  *(secondary)*

**Status: contributing cause, not the root cause.** Fix A4 first. On its own, A3 does
**not** put a single 1X2 leg on the board — all 13 `g=3` 1X2 legs fail earlier (§2.4), so
A3 alone only changes which *other* markets occupy the 39 slots.

**What.** Change the comparator so that evidence breadth cannot outrank a large edge
difference. Two candidate forms, in increasing order of change:

- **A3a (minimal).** Move `edge` ahead of `green` in `k_f`:
  `(share, edge, prio, g, p, dq)`.
- **A3b (Occam form).** Rank on expected log growth:
  `score = share_weight * E[log(1 + edge)]` with edge shrunk by class reliability, and
  use `g` only as a tiebreak.

**Where.** `tools/oracle_engine/directive_select.py:1392` (`k_f`). The within-fixture
ranker at `:833` (`rank_R`) uses the same ordering **on purpose** and must change in the
same commit, or the fixture pick and the board will genuinely diverge.

**Why.** `k_f` admits a leg at **+0.0599** and refuses one at **+0.1455**, solely on the
presence of a third green flag. A proxy for confidence is standing in for the thing it
proxies.

**Evidence.**
- 34 of 39 board rows are `green=3`; only 5 slots are open to `green=2` legs (§2.1–2.2).
- The 5 open slots are decided at edge **+0.1487 … +0.1499** (§2.3).
- A `green=3` corner leg wins a slot at **+0.0599**; 1X2's best is **+0.1455** (§2.3).
- 1X2 reaches `green=3` on **13 of 1,378 legs** (0.9%), and **10 of those 13 die at
  `p_min`** (§2.4) — hence the dependency on A4.

**Expected effect.** Under A3a, a leg at +0.145 competes directly with legs at +0.1487;
board composition shifts toward whichever markets have the largest measured edge, and the
`green=3` cliff disappears. Corner markets lose the 7 cheap rows they currently hold.
Board composition **will change** — that is the point, and it is why A2 must come first.

**Effort.** ~1 day including tests (`tools/oracle_engine/test_rank_and_manual_method.py`
already covers `_rank` and has a `_rank(**overrides)` helper).
**Risk.** **Medium.** Changes which 39 legs ship. Must be replayed against settled
outcomes before promotion, not eyeballed.
**Rollback.** `k_f` is a pure function of `(rec, c, cfg)`; revert the one-line key order.
**Verify.** Re-run and assert: (i) board still exactly ≤39 rows and one per fixture;
(ii) no leg outside `[edge_min, veto_abs_gap]` appears; (iii) compare 30-day settled
log-growth of the old vs new board before switching.

---

### A4 — Make `p_min` market-aware, or drop it  *(PRIMARY — highest value, lowest risk)*

**Status: this is the root cause.** It removes 10 of 1X2's 13 best-evidenced legs and 89%
of its book, before any ranking happens.

**What.** Either replace `p_min 0.50` with a per-market threshold, or remove it and let
`edge_min` plus the veto do the work.

**Where.** `contract/method_params.json` (gate block); enforced in `directive_select.py`.

**Why.** 0.50 is a coin-flip threshold. On a **three-outcome** market no single outcome is
usually above 0.50, so the filter is not asking "is this priceable" — it is asking "is this
the favourite". Measured consequences:

- It filters `x12_a` at 5.1% versus `x12_h` at 10.9% — a 2.1× penalty — while the away legs
  have the **better** median edge (+0.029 vs +0.018). A product with no stated home
  preference is structurally home-only.
- It deletes **10 of the 13** 1X2 legs that scored all three green flags, with `p_vote`
  spread from 0.2070 to 0.4569 — i.e. it is not removing bad legs, it is removing *close*
  ones (§2.4).
- The next gate up then removes the most valuable one anyway: the single largest
  disagreement in the 1X2 book (**+0.2328**) is deleted by `veto_abs_gap` for being too
  large (A5).

**Evidence.** §2.4 (the 13-leg table), §3.2. Counterfactual: dropping `p_min` moves
qualifying legs 3,132 → 5,793; `x12_h` 75 → 248, `x12_a` 35 → 302.

**Expected effect.** More candidates, and away-side legs stop being filtered twice. By
itself it will **not** put 1X2 on the board — the `g=2` admission price is still +0.1487
(A3) — but it is the only change that restores 1X2's best-evidenced legs to the pool where
any ranking can see them. Without it, A3 has nothing to rank.

**Effort.** ~2 hours.  **Risk.** Low, but a larger candidate pool changes downstream ranks,
so land it *before* A3 and measure again.
**Rollback.** Restore one JSON value.
**Verify.** Assert `x12_a` pass rate rises roughly to `x12_h`'s; assert all 13 `g=3` 1X2
legs now reach the STRONG tier; assert no leg with `|g| > 0.15` appears.


---

### A5 — Resolve the veto/rank contradiction

**What.** Pick one reading of `veto_abs_gap` and make the ranking agree with it:

- **(i) Data-integrity reading (recommended).** The veto exists to reject impossible
  disagreements. Keep 0.15, but stop ranking by the quantity it distrusts — cap the
  ranking's sensitivity above ~0.10, or rank on log growth, which is concave and therefore
  self-limiting.
- **(ii) Distrust reading.** If large disagreement really is evidence of error, then the
  board must *not* prefer it, and the 8 legs at edge ≥ 0.145 should be reviewed rather
  than promoted.

**Where.** `contract/method_params.json` (`veto_abs_gap`), `k_f`.
**Why.** The system rejects 2,166 of 20,783 legs (10.4%) for disagreeing too much, then
sorts the survivors by disagreement. Two rules, opposite directions, one outcome.
**Evidence.** §3.2; board edges **+0.0600 … +0.1500**, 8 rows ≥ 0.145.
**Effort.** ~2 hours.  **Risk.** Low.
**Verify.** No board leg may exceed the ceiling; the *shape* of the ranking should stop
piling legs against it.

---

### A6 — RETIRED: there are not two selectors  *(superseded — kept as a guard)*

**Status: withdrawn after measurement.** I proposed this item, tested it, and it is
wrong. Recorded here so it is not re-proposed.

**What I claimed.** That `records[].pick` ranks on edge while the board ranks on green, so
a fixture could hold a `green=3` STRONG leg and still ship a lower-evidence pick.

**What the data says.** Across 398 picks, the pick is the fixture's highest-**green** leg
in **379 (95.2%)** and the highest-**edge** leg in only **81 (20.4%)** — and those 81 are a
subset of the 379. The two rankers agree by construction: `rank_R`
(`directive_select.py:833`) and `k_f` (`:1392`) both put the green count first. The name
check also settles it: `two_objective` occurs **0** times in the run file.

**What actually explains the four anomalous fixtures** (they are real, they are just not
a selector conflict):

| Fixture | Explanation | Type |
|---|---|---|
| `72036248` | `no_bet = True` — a downstream rule declined to bet the fixture | eligibility |
| `72608034` | `cor_a_o35` had `selectable = False` | eligibility |
| `73265464` | `cor_a_o35` had `selectable = False` | eligibility |
| `72961050` | `ou_u35` passed `selectable` but had **`sop_ok = False`** | eligibility |

All four are eligibility exclusions **downstream of the contract gate** — not a ranking
disagreement. Of the 19 fixtures where a greener leg existed and lost, **16 lost at
`p_min`**, 2 at `selectable`, 1 at `sop_ok`. Not one of the 19 was outranked on price.
That is why A4, not this item, is the fix.

**What to keep.** One assertion, cheap and permanent: *for every fixture, `pick` must
equal the highest-green-count eligible leg, or the divergence must name one of the four
enumerated reasons above.* If a future change makes that fail, the rankers really have
diverged.
**Effort.** 30 minutes (the assertion, not a refactor).  **Risk.** None.

---

### A7 — Record what is deliberate, so it is never "fixed"

**What.** Add to `docs/PIPELINE_MAP.md` §3b a short "do not change" list: 39 is a maximum
not a quota; exactly 4 booking codes; de-vig partner rule; Shin de-vig; `x12_d` excluded by
owner ruling 2026-10-16; `slip_eligible` does not constrain TOP39.

**Why.** During this investigation three separate components were suspected of causing the
1X2 absence and all three were cleared (§3.5, §3.7). Each clearance cost hours. The next
person will repeat the work unless it is written down.
**Effort.** 1 hour.  **Risk.** None.

---

## 6. What I recommend against

Stated explicitly, with reasons, because these are the obvious moves and each is wrong.

| Tempting fix | Why not |
|---|---|
| **Raise the 39 cap** | 39 is an invariant (§3b) and the board already cannot fill its 5 open slots at a sane edge. The cap is not binding. |
| **Lower `edge_min` 0.03** | It is not binding either — every STRONG leg already clears it. Lowering it changes nothing on the board and quietly widens the pool. |
| **Raise `veto_abs_gap` above 0.15** | This would admit legs the system currently calls unreliable. The 5 open slots are already decided at 0.1487 — the ceiling is what is doing the work, not the floor. |
| **Add a "1X2 gets N slots" rule** | This is quota logic by another name, and §3b is explicit that 39 is a maximum, not a quota. It also violates Occam's Law by adding rule fifteen. |
| **Change the de-vig** | Already Shin (§16.5), which is the best-practice choice for favourite–longshot bias (§7). Nothing to fix. |
| **Re-fit the recalibration classes** | Already fitted on settled outcomes with large samples (`C` b=0.542 on n=1,967 is the smallest). Refitting would be re-doing correct work with less data. |
| **Widen the evidence groups for 1X2** | This would raise `green` to 3 for 1X2 by definition-shopping — manufacturing the flag that the ranking rewards. It fixes the symptom by corrupting the measure. |

---

## 7. Web grounding — what the literature says, and which parts ORACLE follows

I checked the two load-bearing claims against current sources rather than asserting them.

**1. Ranking on raw edge over-concentrates; rank on growth instead.** The Kelly criterion
maximises expected *logarithmic* wealth, not expected profit. Verbatim: *"Gamblers would
use less than full Kelly in order to reduce the chance of ruin, reduce volatility, and
account for model error."* That last clause is the admission that a measured edge is an
estimate with error. A first-moment ranking (raw `edge`) cannot express that; a log-growth
ranking prices it in automatically. This is the basis for A3b.
*Source: [Kelly criterion](https://en.wikipedia.org/wiki/Kelly_criterion) — quote
re-verified verbatim 2026-10-25.*

**2. De-vig must not be proportional, and longshots are the reason.** On two-outcome
markets, verbatim: bettors *"tend to overvalue 'longshots' and relatively undervalue
favorites"*, and *"losing 5% by betting on the favorite, but losing 40% on longshots is not
uncommon."* The same page states that *"the goto_conversion, Power and Shin"* methods *"can
be used to measure the bias by converting betting odds to true probabilities."* ORACLE
already uses **Shin** (§16.5), which models insider-driven mispricing directly — so this
part of the engine is at published best practice and should be left alone.
*Source: [Favourite-longshot bias](https://en.wikipedia.org/wiki/Favourite-longshot_bias) —
quote re-verified verbatim 2026-10-25.*

**3. Raw edge is variance-blind.** A leg at +0.145 in a corner market and a leg at +0.145
in Over 2.5 carry very different variance; edge alone cannot separate them. The
measurement in §3.7 shows corner markets with wide *symmetric* dispersion
(`cor_a_o65` +0.145 … `cor_h_o25` −0.129) — the signature of noise rather than edge.
Log-growth ranking handles this; raw-edge ranking does not.

**4. Model-side reference.** The bivariate-Poisson score model with a low-score correction
that `slate_calibration.py` implements is the standard Dixon–Coles construction; the `rho`
dial in the grid search *is* that correction. Nothing needs to change — cited only so the
owner can see §3.1 is not an internal invention.

### 7.1 The grounding set — 26 sources, and what each one actually bears on

Phase 0 item 3 of the sibling fixture-intelligence plan requires this document to carry the same
≥20-source grounding its research was done under. The set below is that set. **[F]** = fetched and
read in full; **[S]** = page exists and its title/publisher was confirmed through a search result, but
it was not read end-to-end — cited for *existence and topic*, never for a number. A row marked
**[F] — HTTP 403** was fetched and refused, which is a measured negative result, not a read source.

**Load-bearing** rows are the ones a reader can use to falsify this plan. **Background** rows informed
it. **Panel only** rows are the prediction sites the sibling plan acquires from; no claim *here*
depends on them, and they are listed so the count is transparent rather than padded.

| # | Source | Ver. | Bears on |
|---|---|---|---|
| — | [Kelly criterion](https://en.wikipedia.org/wiki/Kelly_criterion) | **[F]** | **Load-bearing** — A3b (log-growth ranking, "account for model error"), quoted in §7 |
| C5 | [Favourite-longshot bias](https://en.wikipedia.org/wiki/Favourite-longshot_bias) | **[F]** | **Load-bearing** — the de-vig claim and the longshot overvaluation quoted in §7 |
| C1 | [Football-Data.co.uk — using the closing odds to test a tipster's skill](https://football-data.co.uk/blog/closing_odds.php) | **[F]** | **Load-bearing** — the closing-line ratio is the only price test this plan accepts; it is why A1 asks for an objective *before* code |
| C2 | Cain, Law & Peel (2000), *The Favourite–Longshot Bias and Market Efficiency in UK Football Fixed-Odds Betting* | [S] | **Load-bearing** — A4's market-aware `p_min`: the bias is a property of the price structure, so a single cut-off cannot be right for every market |
| D3 | Wheatcroft (2019), *Evaluating probabilistic forecasts of football matches: The case against the Ranked Probability Score* | **[F]** | **Load-bearing** — the promotion bar must be scored with ignorance/log score, not RPS alone (§3.3) |
| B1 | Madsen (2025), *Goal-line oracles*, PLOS ONE 20(1): e0312487 | **[F]** | **Load-bearing** — crowd consensus is "a supplementary rather than sole prediction tool" *against betting odds*: agreement is a check, never an edge |
| B2 | Ranjan & Gneiting (2010), *Combining Probability Forecasts*, JRSS-B 72(1):71 | [S] | Background — equal weighting is a baseline, not a law; why A3's replacement key must be measured, not asserted |
| B3 | *Forecast combinations: an over 50-year review* (arXiv:2205.04216) | [S] | Background — when combination helps and when it hurts |
| B4 | Lichtendahl, Grushka-Cockayne, Jose & Winkler, *Averaging Probability Forecasts: Back to the Future* (HBS WP 19-039) | [S] | Background — dependence between forecasters must be modelled explicitly |
| C3 | *Are Betting Markets Inefficient?* (J. Sports Economics, 2023) | [S] | Background — inefficiency claims must survive simulation and real-data tests |
| C4 | Stockholm School of Economics WP, *The Favourite–Longshot Bias in Fixed-Odds Betting Markets* | [S] | Background — the bias belongs to the book's price structure, not to the team |
| C6 | [Mathematics of bookmaking](https://en.wikipedia.org/wiki/Mathematics_of_bookmaking) | [S] | Background — how the overround is formed and removed; why `fair` stays the de-vig output |
| D1 | Mead, O'Hare & McMenemy (2023), *Expected goals in football*, PLOS ONE 18(4): e0282295 | **[F]** | Background — §3.1's "sound" verdict: richer-feature xG beats traditional stats |
| D2 | Pålsson & Laurens (2023), *Forecasting Football Corner Odds*, Lund University | **[F]** | Background — corners are overdispersed count data (NB, not Poisson), and models transfer badly across leagues: the §3.7 dispersion reading |
| A1 | [metaratings.ru — football predictions](https://metaratings.ru/prognozy/futbol/) | [S] | Panel only |
| A2 | [bookmaker-ratings.ru — expert tips](https://bookmaker-ratings.ru/tip/sport-types/tip-footbal-tips-betting/) | [S] | Panel only |
| A3 | [soccer365.ru — predictions](https://soccer365.ru/predictions/) | [S] | Panel only |
| A4 | [bombardir.ru — live match statistics](https://bombardir.ru/online/) | [S] | Panel only |
| A5 | [championat.com](https://www.championat.com) | [S] | Panel only |
| A6 | [sports.ru](https://www.sports.ru) | [S] | Panel only |
| A7 | [ru.whoscored.com](https://ru.whoscored.com) | [S] | Panel only |
| A8 | [forebet.com/ru — mathematical predictions](https://forebet.com/ru/) | **[F] — HTTP 403** | Panel only, and a measured constraint: the site refuses a plain fetch, which is why the sibling plan acquires through a browser tier rather than a `requests.get()` loop |
| A9 | [sportsdaily.ru](https://www.sportsdaily.ru) | [S] | Panel only |
| A10 | [totalcorner.com — corner totals and hit rates](https://www.totalcorner.com) | [S] | Panel only |
| A11 | [xfoot.ru — per-match corner counts](https://xfoot.ru) | [S] | Panel only |
| A12 | [statof.com — team form and corners](https://www.statof.com) | [S] | Panel only |

**Count, stated plainly.** 26 sources: 7 read in full (**[F]**), 1 fetched and refused (A8, HTTP 403),
18 confirmed for existence and topic (**[S]**). Six rows are load-bearing for a specific decision in
this document; the rest are background or panel. The two *internal* grounds in §7 — the variance
argument (point 3) and the Dixon–Coles construction (point 4) — are measurements and a code
reference, not citations, and are labelled as such for that reason.

**What the literature does not settle.** There is no published rule for how many distinct
markets should appear on a 39-leg board. Coverage is a product decision — which is exactly
why A2 is an owner decision and not an engineering one.


---

## 8. Suggested order of work

Sequenced so every step is measurable and no step depends on an unmeasured assumption.

| Order | Item | Gate to next step |
|---|---|---|
| 1 | **A2** owner decision | Written answer to (a) or (b) |
| 2 | **A1** + **A7** documentation | Objective paragraph exists |
| 3 | **A4** `p_min` (root cause) | Re-measure 1X2 gate pass rates; all 13 `g=3` 1X2 legs now reach STRONG |
| 4 | **A5** veto/rank contradiction | Re-measure board edge distribution |
| 5 | **A3** single rank quantity | 30-day settled log-growth, old vs new |
| ~~6~~ | ~~A6 unify selectors~~ | withdrawn — see §3.7 |

A4 and A5 land before A3 because both are cheap, low-risk, and change the pool that A3
ranks — doing A3 first would mean measuring against a pool that is about to change.

**Promotion rule.** Per `docs/PROMOTION_CHECKLIST.md`, nothing here ships on a single run.
A3 in particular must be replayed across at least 30 settled days and compared on
log growth, not on how the board looks.

---

## 9. Summary for approval

**Approve, in this order:**

1. **A2** — answer (a) requirement or (b) outcome. Nothing else can be specified first.
2. **A1 + A7** — write the objective and the do-not-touch list. 2 hours, zero risk.
3. **A4** — make `p_min` market-aware. Two hours, one JSON value, **the root cause**.
4. **A5** — resolve the veto/rank contradiction. Two hours, low risk.
5. **A3** — one rank quantity. One day, medium risk, needs a 30-day replay.
6. ~~**A6**~~ — withdrawn. There is no selector conflict; measuring it saved a day of
   pointless refactoring and, more importantly, redirected the fix to A4.

**The finding in one line:** 1X2 does not reach the board because `p_min = 0.50` — a
coin-flip threshold applied to a three-outcome market — deletes 10 of its 13
best-evidenced legs before ranking happens, and the 5 slots that remain are then priced at
**+0.1487** while 1X2's best surviving leg is **+0.1455**. It misses by 0.0032.

**The Occam's Law conclusion:** the defect is not any single rule. It is that fourteen
rules decide the board and none of them states what the board is for. Fix the objective
first; the rules then have something to be consistent with.

---

## Appendix A — Reproduction, and what is *not* yet verified

Every number in §1–§4 comes from one script, run against the live run file. No number in
this document was written from memory or inferred from a partial read.

```
python .tmp/verify_plan_numbers.py            # 15 blocks, top to bottom
```

| Block | Produces | Cited in |
|---|---|---|
| 1–2 | slate census: 819 fixtures, 20,783 legs, 690 priced, 398 picks | §2.2 |
| 3 | board composition by market | §2.1, §2.5 |
| 4–5 | `green` distribution per market; 319 / 4,090 STRONG legs | §2.4 |
| 6 | the two admission standards, +0.0599 vs +0.1487 | §2.3 |
| 7–8 | STRONG-tier reconciliation; fate of the 54 1X2 legs | §1 |
| 9 | 38 → 34 → 39 arithmetic, all four fixtures named | §2.6 |
| 10 | the 5 `g==a` leftover rows | §2.3 |
| 11–14 | pick keys: 379/398 green-first, 81/398 edge-first, 19 exceptions | §2.6, §3.4, A6 |
| **15** | **fate of all 13 `g=3` 1X2 legs: 10 `p_min`, 1 veto, 2 displaced** | **§2.4, A4** |

**Two field-shape traps** that will waste an afternoon if re-discovered:

- `green`, `applicable` and `opposing` are *family-level lists*, not counts. The usable
  fields are `green_groups` and `group_n`. `applicable_groups` is always `None` — it is a
  decoy name that reads exactly like the field you want.
- `tier` lives on `pick`, not on candidates. On a candidate it is `None`, which makes an
  ineligible leg look like an untiered one. Use `selectable`, `sop_ok` and
  `no_bet` instead.

**What is still a judgement, not a measurement:**

- The choice between A5 reading (i) data-integrity and (ii) distrust is an owner call. The
  measurements show the contradiction exists; they do not say which side is right.
- `cor_a_o35` is `selectable = False` in two fixtures. That `selectable` is doing the
  excluding is measured; *why* that market is not selectable was not traced.
- All effort estimates are estimates.
- Every figure here is one slate on one day. Nothing in §1–§4 has been replayed across
  settled days — which is precisely why A3 carries a 30-day replay gate (§8) and why no
  item in this plan is approved for promotion on the strength of this document alone.
