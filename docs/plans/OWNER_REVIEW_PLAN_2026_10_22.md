# ORACLE owner-review plan — 2026-10-22: eight audited defects, one board that lied about its own money

> **Who this is for:** the owner (approval) and the coding session that implements it. No prior memory assumed.
> **Status:** PROPOSAL. Nothing below has been implemented. No source file has been touched.
> **Evidence pack (8 read-only audits, one per finding):** `.tmp/audit/a1-schedule.md`, `a2-opus.md`,
> `a3-stakes.md`, `a4-cards.md`, `a5-selfaudit.md`, `a6-verifier.md`, `a7-html.md`, `a8-pipeline.md`.
> **Line numbers drift:** every `file:line` is as of HEAD `586692e8`. Re-grep before editing.
> **Plain-English rule (owner standing instruction):** gloss each technical term in a few words.

---

## 0. What the audit found — one screen

| # | Owner's report | Verdict | Root cause, in one line |
|---|---|---|---|
| 1 | "Scrape too early; 150+ fixtures today, 16 on the board" | **CONFIRMED — and worse than reported** | The same query returned **8 events at 00:44 WAT and 139 at 06:0x WAT**. Pagination never bound (cap 1,200; walk used 8). Separately, enrichment is capped at a **1,200 s budget covering ~350 fixtures**, so ">1000 fixtures" breaks on the budget, not the clock. |
| 2 | "Opus halved the stake — let it change market or keep full stake" | **CONFIRMED, with a worse layer underneath** | "Halved the stake" is a **false money claim**: the ×0.5 is dead on this path and the stake plan is flat, so all five picks carried 0.50 regardless. Opus **already has** switch power, **used it once today** (Palmeiras Over 9.5 → Over 8.5, six cited keys), and the pipeline **discarded it** by re-running selection after the verdict. |
| 3 | "Use flat ₦1,000, not units and 0.50%" | **CONFIRMED** | `0.50` is the base stake: `flat_pct 0.005 × bankroll 100`. Because 1 unit is *defined* as 1 % of 100, `0.50 units` and `0.50 %` are **the same number twice**. Two independent staking systems exist; only one reaches the page. |
| 4 | "Cards: blank fields, no Booking, no rating/weight/rank key" | **CONFIRMED — 20 defective fields** | 6 are legitimate absence that must say so, **6 are values already in the payload the renderer never prints**, **8 are real bugs** — including a **hardcoded `neutral` rating** stamped on sources that never voted. Booking is not missing data: `m["codes"]` holds both codes; `render_card` reads none of it. |
| 5 | "2 of 10 checks fail / census counts" | **CONFIRMED — both failures, one cause** | The renderer reads only `allowed_markets.ids` (81) and **ignores `allowed_markets.prefixes` (31)**, so it hides 2 contract-legal picks, then compares the 3 survivors to the engine's census of 5. A **third, unreported defect**: the audit gate quarantines the same 2 picks (`marketType None`, plus a family-blind `under_leak`), so the slate was already 3 of 5. |
| 6 | "Verifier: SLIP_LEG_DROP, 3 legs failed" | **CONFIRMED — zero safety reasons** | All three are **tier-preference** drops (the P1 class): a §20-only rule (`tier != STRONG`, a hard-coded literal) leaked into 7-slip corner legs because the scope guard exists on the 11-slip path and **is missing on the 7-slip path**. `H1N7D0` shipped as **1 leg at 1.18** where the plan was **3 legs at 2.17**. |
| — | *(not reported by owner)* | **NEW: the board contradicts itself 40 times** | 6 blockers: a booking code holding a leg that is on no card; "Do not use this board" shipped with `qcPass: true`; 2 of the 5 **staked** picks invisible; "The Opus review did not lower it" over three halved legs; one name ("xG slip") for two different objects; a 4-leg code drawn with 3 legs. |
| — | *(carried open)* | **CORRECTED: the 2-of-5 caption is not stale** | The artifact wrote **exactly the 2 kinds that had legs**; the other 3 were never booked (`omissions`: "the method listed no qualifying legs today"). `handoff.md`'s "five slip codes issued" is unsupported by artifact, log and HTML. |

**The sentence that explains the whole board:** the engine selected 5 picks; the audit gate quarantined 2
as unmapped/under; booking booked 4 of the 5 legs into `UNB9DG`; the renderer hid those same 2 picks and
6 slip legs from display; the stake plan kept staking all 5; and the self-audit noticed the arithmetic
mismatch but blamed the wrong side.

**What this audit did NOT find:** no engine probability, gate, threshold, edge cap, DQ score or rank
weight is wrong. `S4_BOARD_CEILING = 39` is intact and not binding. The defects are in the *distribution*
layer — what gets quarantined, hidden, booked, labelled, staked and explained.

---

## 1. Grounding in outside research (the owner's "multiple sources" requirement)

Each fix is anchored to independent sources, cited by the claim they support. Where a source contradicts
a proposed fix, that is stated.

### 1.1 Timing — why 06:00 is right, and why it still cannot cover the whole day

| Source | What it establishes | How it shapes the decision |
|---|---|---|
| OddsPapi, *Corners & Cards Odds API: the three-day clock on side markets* (live measurement, 30 fixtures, 10 competitions, 24 Aug 2026) | Match markets open "anywhere from six days to eight weeks ahead"; **corners median T−2.77 days, never earlier than 4.00**; **bookings median T−1.11 days**; before that "the market was not missing, it had not opened yet" | A same-day 06:00 scrape is **inside** the corner and booking windows (both opened ≥1 day before), so moving later **costs no side-market coverage**. It also confirms an early-morning scrape can be looking at a card the book has not populated — the exact 8-vs-139 symptom. |
| Football-Data, *Efficiency of Pinnacle opening prices vs bet365* (2017, updated 2026) | Pinnacle's opening prices are "efficient enough … as a reasonable measure of 'true' match result probabilities"; much of bet365's opening inefficiency "will have been bet away" by the time Pinnacle opens | Opening lines are no free lunch, but **pre-closing** prices still carry a usable signal. Supports pricing from the morning card rather than racing the first published lines. |
| SmartMatchPick, *Best time to place football bets* | "Odds open 48–96 hours before kick-off"; "Waiting for lineup confirmation (1–2 hours before kick-off) is better when lineup uncertainty is the primary prediction risk" | A 06:00 card is still **≥6 h** from most evening kick-offs — a reasonable information/liquidity compromise. It also names the residual risk: lineups land after the card is built. |
| GG Bettings, *Pre-match timelines* | 72–48 h squad news; 24 h injuries and XI leaks; 6–2 h public money and reversals | Confirms a 06:00 build is a snapshot, and that **late-window drift is normal**, not evidence the board is wrong. |

**What the research forbids:** claiming one 06:00 run serves a whole WAT day. The repo's own kickoff gates
make that a hard invariant — every gate is relative to the run instant (`KO > now + 10 min`; `≥60 min` to
be slip-eligible; `KO − 45 min` bettable-by; `KO − 10 min` at booking). A run at 06:00 can only ship
`KO ≥ 07:00`. Measured coverage: **06:10→24:00 = 75 % of the WAT day**; slip-eligible 71 %.

### 1.2 Staking — why flat beats units, and why it beats Kelly here

| Source | What it establishes | How it shapes the decision |
|---|---|---|
| Football-Data, *The Pitfalls of using Kelly Staking* | With a 3× overestimate of edge, Kelly turns a winner into a **66 % chance of a loss**; "**any kind of percentage staking will dramatically increase the range of possibilities, relative to flat staking**, and hence the downside risks"; fractional Kelly cuts the chance of halving the bank from 10 % to 1 % | ORACLE's edge is the thing most likely to be wrong (a model, not a market). Compounding a possibly-wrong edge into a percentage of balance is the documented failure mode. Flat stake is the defensible default. |
| Sports Insights (support doc) | "We recommend betting the same amount of money on every game … **2–5 % of your starting bankroll** for each play"; "People who fluctuate their unit size … are more likely to lose their bankroll in a short amount of time" | Independent confirmation that **level stakes** are the industry default and that per-pick multipliers are the risk. |
| Tofiko, *Staking Plans Compared* | "**Level stakes** — the same cash amount on every bet … **the only plan under which a straight comparison of profit across bets is meaningful**. It's what most published track records use." | Directly supports ₦1,000 flat: it makes the daily record auditable — what the owner needs while the model proves itself. |

**Consequence:** ₦1,000 flat is not merely presentation — it **removes the bankroll fiction** and makes
every number on the page a number the owner can hand to a bookmaker. The part worth keeping is the
**exposure guardrail** (today 8 % of balance), re-expressed as a **count of stakes** rather than a naira
cap: a naira cap silently doubles when the flat stake doubles.

### 1.3 Opus — why "switch market" is the right power, and why a cap is not optional

| Source | What it establishes | How it shapes the decision |
|---|---|---|
| Wang, Hyndman, Li & Kang, *Forecast combinations: an over 50-year review* (arXiv 2205.04216v2) | "It is now well established that forecast combinations are beneficial, offering substantially improved forecasts on average relative to constituent models"; the **forecast-combination puzzle** — simple/equal weights routinely beat estimated weights | When two forecasts disagree, the literature's answer is **combine**, not "pick the louder one". Hence the engine's probability stays the anchor and Opus is a **market selector**, never a probability source. The fix is scoped to *which market*, never *what number*. |
| ORACLE's own prompt and schema (already shipped) | `analyst.py:562-565`: "SWITCH means 'keep the fixture, change the market' … **do not VETO a fixture you can re-aim**"; `contract/slate.schema.json:332-340` accepts `SWITCH` + `to` | The capability the owner asked for **is already the documented contract**. The selector throws the target away. A wiring bug, not a new feature — which changes the cost by an order of magnitude. |
| The 2026-10-22 artifact | Opus emitted **9 DOWNGRADE / 1 SWITCH / 1 KEEP**; the single SWITCH carried 6 cited evidence keys and a price for its target | Unbounded, a model that re-aims 9 of 11 legs could manufacture a coherent story post-hoc for almost any fixture. **The cap is what makes the measurement meaningful** (CLV and Brier per `analyst.action`). |

### 1.4 The self-audit — why the banner must be trustworthy, not silenced

The repo treats a red self-audit as fatal in words ("Do not use this board until the cause is found") and
**non-fatal in code** (`qcPass: true`; the self-audit sits in `informational`). Either the banner is a
control or it is decoration. This plan makes it a control **after** the check is correctly specified — in
that order, because a mis-specified fail-closed check would starve the owner of boards.

---

## 2. Decisions the owner must make

Seven decisions. **D1 is blocking** (it changes the schedule design and therefore WP-8's shape); the rest
can be answered in one line each.

### D1 — What happens to the 00:00–06:00 WAT block? *(DECIDED 2026-10-22: **B**)*

Owner ruling: **two boards per WAT day** — the 06:00 main card for 06:10→24:00, plus a 21:30 previous-evening
card for the next day's 00:00–06:00 kick-offs. Coverage becomes ~99 % of the WAT day, and the delivery
ledger already permits two documents for two dates, so no single-delivery ruling is reversed.

Consequences now baked into WP-8:

1. **Two windows, one function.** `slateWindowFor(runAt, phase)` → `[06:10, 24:00)` for `main`,
   `[next 00:00, next 06:00)` for `early`. No overlap, no gap, asserted across a full 24 h.
2. **The early card carries tomorrow's date**, so `booking_<date>.json`, `method_<date>.json` and the
   ledger entry all belong to that date — the two runs never write the same file for the same board.
3. **A real merge, not an append.** The 06:00 run must merge into `method_<date>.json` for a date the
   21:30 run already touched, keeping one row per `fixtureId` and the later `analysedAt`. A naive append
   re-prices a fixture twice and corrupts settlement denominators.
4. **The box's OOM history is the constraint, not the clock.** The two runs must never overlap their
   Playwright batches (the early run owns 21:30–23:30, the main run 06:00–08:00), and the early card must
   skip the news tier entirely if the previous night's run is still in flight.
5. **Today's run is main-phase only.** The first early card runs tonight at 21:30 and serves **tomorrow's**
   00:00–06:00 block. Nothing about today's acceptance changes.

<details>
<summary>Options considered (for the record)</summary>

| Option | What it means | Why not |
|---|---|---|
| **A — 06:00 only** | Board covers 06:10→24:00 (75 %); overnight block out of scope. | Silently deletes a quarter of the day — and the quarter where soft books are thinnest. |
| **C — 06:00 + intraday re-render** | Re-render, re-deliver only on material growth. | Every material re-render re-opens the write-once ruling; does nothing for 00:00–06:00. |
| **D — 23:00 previous-day single board** | One board the evening before. | Contradicted by the evidence: at 23:00 the card is thinner than the 8 events seen at 00:44. |

</details>


### D2 — How is enrichment budgeted for >1,000-fixture days?

`ORACLE_ENRICH_BUDGET_SEC = 1200` covers **~350 fixtures at 3.4 s/fixture**; the 3,600 s top-up adds
~1,050. Measured at the cut: **37.5 % coverage on 1,134 fixtures**. More wall-clock changes nothing.

- **A — Scale with the card**: `max(1200, ceil(3.4 × N × 1.15))`, hard ceiling 3,600 s, then the existing top-up. *Makes >1,000 complete; adds ~20 min on big days.* **(recommended)**
- **B — Prioritise instead of extend**: enrich top-tier leagues and every boardable candidate first, leave the tail un-enriched and say so. *Keeps the runtime; honest if the report states coverage.*
- **C — A and B**: priority order **and** a scaled budget. *Best quality, most code.*

### D3 — Opus's switch power: capped or free?

- **A — Switch, capped at 2 per board, rank order, plus a CLV/Brier-by-`analyst.action` arm.** **(recommended — the cap is what makes the arm measurable)**
- **B — Uncapped switch.** Maximum owner intent, minimum discipline.
- **C — No switch: honest label + full stake only.** Cheapest honest option; leaves the pick on a market Opus believes is wrong, which is the owner's stated objection.

### D4 — The exposure guardrail once stakes are flat ₦1,000

- **A — `max_daily_stakes: 16`** (a count; survives a change in stake size). **(recommended)**
- **B — `max_daily_naira: 16000`** (a naira cap; silently doubles if the flat stake doubles).
- **C — No cap.** With no denominator, nothing can say "too much".

### D5 — Does the news tier block the board?

`enrich_news` is budgeted at 1,140 s and can exceed 25 min; `sync_cloud_news` then burns 5 more. Today's
board shipped with `news coverage: 0/16 fixtures have intel rows` — the dependency is already soft in fact.

- **A — Fire-and-forget after the board ships** (`onAcquired` already exists and is deliberately not awaited). **(recommended)**
- **B — Keep it blocking, cut the cap to 900 s.** Fresher news; later card.
- **C — Its own cron slot**, and stop gating the card on it.

### D6 — When the self-audit fails, does the board still ship?

Today it shipped with `qcPass: true` **and** "Do not use this board" printed on it — the contradiction the
owner saw.

- **A — After the check is fixed: self-audit failure ⇒ `qcPass: false` ⇒ delivery refused, failing check named in the caption.** **(recommended, in this order)**
- **B — Ship with a red banner** (status quo, but at least the QC flag agrees with the page).
- **C — Silence the banner** unless a safety check fails. *Rejected: it is how census noise gets "fixed".*

### D7 — Delivery shape

- **A — Staged PRs by cluster** (integrity → money-truth → Opus → report → timing → throughput), each with its own tests and evidence. **(recommended)**
- **B — One large PR.** Faster to review once; makes two policy changes unattributable — the reason Q5 was dropped from the last close-out.

---

## 3. Work packages

Order is dependency order, not severity order: WP-1 must land before anything that changes the board's row
count, or every downstream count is measured against a broken baseline. Each WP: **Issue → Evidence →
Solution → Tests → Acceptance**. Effort: **S** ≤ 2 h · **M** ≤ 1 day · **L** > 1 day.

### WP-1 — Board integrity: honour the contract's market lists *(S–M, blocks everything else)*

- **Issue.** Two of the five picks the engine made are invisible on the board, still staked, and one of
  them is inside the delivered booking code. The self-audit reports this as a census mismatch and names
  the wrong side.
- **Evidence.** `render_directive.py:194-199` reads only `allowed_markets.ids` (81) and
  `corner_prefixes` (3), **ignoring `allowed_markets.prefixes` (31)** which the contract ships at
  `contract/method_params.json:297+` and which `directiveGuard.ts:210-217` actively enforces. So
  `render_directive.py:1142-1158` hides `sot_ou_o95` and `cor_t_u95` ⇒ `picks` 5→3, and
  `render_directive.py:1744` compares 3 against `census.STRONG = 5`. Independently,
  `directive_select.contract_market_type` (`:317-330`) has **no entry for those families**
  (`CONTRACT_TYPE` = 67 entries) ⇒ `marketType None` ⇒ `audit.py:222-223` quarantines both ⇒
  `audit.py:407-425` rewrites `boardCounts.selectedRows = 3` **before the renderer ever sees them**.
  `audit.py:94`'s `_UNDER_LABEL = re.compile(r"\bunder\s*-?\d")` is **family-blind**, so a corner Under
  is reported as a goals `under_leak`.
- **Solution.** Four independent changes:
  1. `allowed_markets_of()` returns `ids ∪ prefixes ∪ corner_prefixes`; `market_id_allowed()` uses it.
  2. Derive the contract type for prefixed families instead of hand-maintaining a 67-entry map — read
     `contract/market_types.json` and assert coverage; where a family genuinely has none, add it to the
     contract rather than letting `None` reach the audit.
  3. Make `under_leak` family-aware: the ban is on **goals** Unders; corner / shots / cards / fouls
     Unders are their own families with their own pivot rule.
  4. Re-specify the census check as a **partition** (`events = analysed + BETTING_CLOSED`;
     `analysed = STRONG + SUPPORTED + NO_BET`) plus a **page-vs-artifact** cross-check
     (`len(picks) == slate.boardCounts.selectedRows`; for every booked code,
     `rendered legs == codes[k].legCount`). Un-disable the `NO_BET` comparison
     (`render_directive.py:1750` is hardwired `want=None` and can never fail).
- **Tests.** (a) `market_id_allowed("sot_ou_o95")` and `("cor_t_u95")` are True against the real params;
  (b) `contract_market_type(c) is not None` over every allowed id and one sample per prefix family;
  (c) a corners Under produces no `under_leak`; (d) on the 2026-10-22 quadruple,
  `hidden_not_allowed == []` and `self_audit` has zero failures; (e) the partition is exact, plus a
  negative case with one record removed; (f) a booked code's rendered legs equal its `legCount`.
- **Acceptance.** Re-render 2026-10-22 from the shipped artifacts: **5 picks, 0 hidden, UNB9DG draws 4
  legs, self-audit green** — and the diff shows no other number moved.

### WP-2 — Verifier: a preference is never a delete *(S)*

- **Issue.** Three slip legs dropped for a tier preference; a delivered slip shrank from 3 legs to 1.
- **Evidence.** The only recorded reason on all three is
  `TIER_GROUPS(CORNERS tier 'SUPPORTED' != 'STRONG')` — no safety reason on any of them. The rule is a
  **hard-coded literal** at `checks20.py:82-83` (a §20 eleven-slip rule), and `checks7.py:159-163` routes
  **every corner leg of every kind** through it, while the 11-slip path correctly guards on
  `kind == s20.KIND` (`checks18.py:104-105`). It is also tautological on the verifier's own output
  (`slips20.py:330` stamps `STRONG`), so its only live effect is on the engine's seven-slip legs, whose
  own definitions do not tier-gate (`directive_slips.py:504-505`, `slips7.py:397-398`). Measured damage:
  `H1N7D0` = **1 leg @1.18** vs planned **3 legs @2.174976**; `ELITE_BANKERS` lost its only leg.
- **Solution.** Add the missing scope guard; move the tier bar into the contract as
  `corners.slip.require_tier` (absent today ⇒ the check is inert until the owner writes that policy);
  classify leg reasons into one named **safety** set and one named **preference** set (never a hand-typed
  tuple at the call site); display-only kinds (`XG_BACKED`) can never raise `SLIP_LEG_DROP`; translate the
  alert from a Python list repr into a sentence.
- **Tests.** Supported corner leg ⇒ `PASS`, `DROP == 0`, no alert; display-only leg ⇒ `SAFETY_ONLY`, never
  a drop; `SLIP_LEG_MISMATCH` / `ODDS_NOT_VERBATIM` / `RESTRICTED_MARKET` on a leg ⇒ still DROP (the
  regression guard for the delete side); a fuzz asserting every constructible reason classifies as exactly
  one of safety/preference.
- **Acceptance.** Re-run the verifier on 2026-10-22: `slip_legs_summary.DROP == 0`, `H1N7D0` planned 3
  legs, and a deliberately corrupted price still drops.

### WP-3 — Money truth: stop claiming a halving that never happened *(S; pairs with WP-5)*

- **Issue.** Three cards and three leg rows say "Opus halved the stake"; every pick carried the same
  0.50 units. The module also states "The Opus review did not lower it" above a slip the review emptied.
- **Evidence.** The ×0.5 lives at `analyst.py:932-933` inside `apply_verdicts`, which the method path
  **never enters** (`run.py:680-684`); every pick's `stakePct` is `None`; the board's numbers come from
  `plan.py:300` (`flat_pct 0.005 × bankroll 100`), which reads neither `stakePct` nor `analyst`. The only
  live effect of DOWNGRADE is one exclusion at `directive_slips.py:484` (`ELITE_BANKERS`). The "did not
  lower it" sentence is emitted whenever `analyst.reviewed > 0` (`render_directive.py:264-269`) with no
  test for an actual DOWNGRADE.
- **Solution.** Two parts, landing together:
  1. Split what DOWNGRADE fuses: a **market-level** caution (STAT_CONTRADICTION / GAME_STATE on *this*
     market) with fixture conviction intact ⇒ **stake unchanged**, label "Opus flagged this market —
     stake unchanged". A **fixture-level** doubt (motivation, news, data sanity, thin sample) ⇒ a **real**
     half stake. With flat ₦1,000 (WP-5) "halved" becomes ₦500 and is finally true.
  2. Emit "did not lower it" only when no leg of that slip carries a DOWNGRADE; otherwise say
     "the review removed N leg(s)".
- **Tests.** Market-level ⇒ stake ₦1,000, no halving wording; fixture-level ⇒ ₦500; a slip with a
  DOWNGRADE leg never prints "did not lower it"; a board-wide assertion that no verdict string claims a
  money change the plan did not make.
- **Acceptance.** No string on the page asserts a stake change that `stakes_<date>.json` does not show.

### WP-4 — Opus may change the market *(M, after WP-3)*

- **Issue.** The owner asked for this; it is already built and then thrown away.
- **Evidence.** Opus is sent ≤5 **priced, eligible** siblings of the same fixture (`analyst.py:400-429`,
  `:542-547`); the prompt tells it to switch rather than veto (`:562-565`); the schema accepts `SWITCH` +
  `to` (`contract/slate.schema.json:332-340`); the selector can re-point a pick
  (`directive_select.py:1395-1429`). On 2026-10-22 it emitted a validated SWITCH — Palmeiras
  **Over 9.5 → Over 8.5**, six cited keys — the record kept `analyst_switched_from`, and then
  `directive_select.py:1930-1932` re-ran `_settle` (`:1864-1872` clears `_pick_cand`) and shipped
  Over 9.5 anyway. `moved this pick` appears **0** times in the artifact; only 3 of 5 picks get a card, so
  a switch on picks 4–5 renders nowhere.
- **Solution.** (i) Honour the target: skip the re-`_settle` for switched records, or carry the target into
  `_settle` and prefer it while `is_eligible` still holds. (ii) Re-project everything downstream from the
  target candidate — `pick`, `odds`, `book_as`, `ev_pick`, stake, and the slip legs (move
  `DS.build_seven` after verdicts, or re-cut). (iii) Render it: `opus_chip` already formats "Opus moved
  this pick — … (now: X)". (iv) Give **every** shipped pick a card. (v) Cap at
  `MAX_SWITCHES_PER_BOARD = 2`, rank order, one switch per record. (vi) Ship the **measurement arm** in
  the same change: CLV and Brier per `analyst.action`, so a switch-happy reviewer is falsifiable.
- **Tests.** Switch survives re-settle; a target that later fails `is_eligible` is refused, not silently
  kept; `_switch_alternatives` empty/1/5 and cross-fixture refusal; the switch chip renders with its
  `(now: …)`; a switched leg grades on its own market at settlement; the cap is deterministic under
  replay; a golden-replay equality test.
- **Acceptance.** A live board shows `Opus moved this pick → Over 8.5` on the card, the stake row and the
  slip leg all naming the **same** market, and the CLV ledger can be filtered by `analyst.action`.

### WP-5 — Flat ₦1,000 per selection *(M)*

- **Issue.** Units and percentages of a fictional 100-unit balance.
- **Evidence.** `0.50` = `flat_pct 0.005 × bankroll 100` (`plan.py:250,300,341`), all five with
  `factor 1.0`, `n_halved 0`; because 1 unit is defined as 1 % of 100, `0.50 units` and `0.50 %` are the
  same number. Two staking systems exist (engine display S6 at `selectionV3.ts:1011` — today
  `stake_pct: None`; the daily plan at `tools/staking/plan.py`). Booking carries **no stake**
  (`apps/booking/src/index.ts:443-448`). Settlement/CLV are already stake-agnostic
  (`tools/settlement/grading.py:72-95`, `clvLedger.ts`).
- **Solution.** `flat_naira: 1000` in `contract/method_params.json`; `stake_naira = flat_naira × factor`;
  totals become `total_stake_naira`, `expected_gain_naira`, `n_staked`, `n_skipped_daily_cap`; delete
  `bankroll`, `flat_pct`, `stake_pct`, `total_stake_pct`, `min_stake_pct` and the Kelly block (its
  auto-enable gate never fired — Benter n and 300 settled picks are not met); daily guardrail per **D4**;
  league guardrail becomes `same_league_extra_naira: 500`. Report: `Stake (₦)`, `Expected gain (₦)`, KPIs
  "₦5,000 staked in all / ₦708 expected gain / ₦16,000 daily limit", and the "A unit is 1 % of a balance
  of 100 units" paragraph deleted.
- **Tests.** 5 picks over 3 leagues ⇒ `[1000]*5`, total 5,000; expected gain `₦708.26`
  (= `1000 × 0.708256`, today's five re-based); 5 same-league picks ⇒ `[1000,1000,1000,500,500]`; 30 picks
  ⇒ 16 staked, 14 skipped; `assert "bankroll" not in plan` and no `_pct`/`_units` key survives (the
  anti-regression test); `flat_naira == 1000` in the params file.
- **Acceptance.** Every money number on the page is naira; no `unit` string in the stake section; the plan
  JSON contains no percentage field.

### WP-6 — Cards: make "how this was made" true *(M)*

- **Issue.** 20 defective fields; no Booking line; a fabricated Rating column; a raw 9-number Rank key.
- **Evidence.** Classification (A = legitimate absence, must say so; B = value already in the payload,
  never printed; C = real bug): **6 A / 6 B / 8 C**. The C list is led by `render_directive.py:3398`
  `_vote_cell("neutral")` — a **literal** stamped on 7 of 8 rows, i.e. a rating for sources that never
  voted. Row 1 says Season "does not rate this kind of market" while the same card's group table says
  SeasonTable is green via `Season, Table`. The B list: `Recent10` and `SeasonTable` carry
  `p_debiased` / `.vote` in `pick.per_family` and `_family_rows` reads neither. Booking is a **missing
  join**, not missing data: `m["codes"]` already holds `UNB9DG` (TOP39) and `H1N7D0` (CORNERS_OVER) with
  per-leg booked odds and drift; `render_card` never reads it, and `pick.booking` is a null stub
  (`directive_select.py:2045`). `Rank key` prints
  `-2, -3, -1.000, -0.144, -0.570, -2, -1.000, sr:match:72055256, 91` — the `rank_R` 9-tuple verbatim.
- **Solution.** Print what exists (Recent10/SeasonTable rows; the `Context` "no weight" hint in the right
  branch); delete `_vote_cell("neutral")` so an unused source gets "—" and **no rating**; add the missing
  `FAMILY_PLAIN` entries; rewrite "Do the sources agree?" as **two** blocks — "What rated this pick"
  (pricing families only) and "Sources that do not rate this market" (one plain sentence each, no
  rating/weight columns); add a **Booking** fact row per card (which slip(s), code, booked odds, drift, and
  "not in the code" when dropped); render the Rank key with its nine labels; add one derived verdict
  sentence ("3 of 3 sources that can rate corners are green; 70.4 % against the market's 42.6 %").
- **Tests.** No `vote neutral` span for an unused family; a corners card shows all three corner groups with
  a percentage; every "not used" row has a non-empty reason and the same blanket string is not reused for
  two different causes; the card contains its slip code and booked odds; the rank key is labelled and the
  raw blob is gone; a golden snapshot of card #1 (nothing pins cell text today, which is how 8 C-class
  defects shipped).
- **Acceptance.** A reader can answer "why this market, at this price, in which code" from one card without
  opening another section.

### WP-7 — The report stops contradicting itself *(M)*

- **Issue.** 40 findings, 6 of them blockers, in a 101 KB page.
- **Evidence.** `.tmp/audit/a7-html.md`. Blockers: (1) `UNB9DG 4 legs / 20.77` drawn as 3 legs / 9.94 — the
  missing leg is exactly the quarantined Palmeiras 2.09; (2) "Do not use this board" shipped with
  `qcPass: true`; (3) 2 of the 5 **staked** picks absent from the board (1.00 of 2.50 units invisible);
  (4) "The Opus review did not lower it" over three halved legs (WP-3); (5) "halved" ×3 with no halving
  (WP-3); (6) two different objects both called "xG slip" (`render_xg_slip` 3 picks @9.94 vs the
  `XG_BACKED` row 2 legs @1.51). Also HIGH: "reviewed 11 of 11 legs" reconciles to no leg count on the page;
  `Legs` is planned-first while `Odds` beside it is booked-first; every card lists "Elite / Bankers"
  although that slip has 0 legs; "3/3 groups green" rests on a group with no sources; the EV cell shows
  −3.8 % while the rule row says "✓ met".
- **Solution.** Fix the code/leg join at the source (WP-1 makes 4 = 4); make `qcPass` agree with the page
  (D6); make the stake plan run through the same visibility filter as picks; rename or delete the duplicate
  xG block; make `Legs` booked-first to match its neighbour; write card `Slips` from the post-verdict slip
  table, not the pre-Opus plan; print the EV the gate actually used and label it. Lower-severity, same
  sweep: 62 dashes and 6 empty cells replaced by "none"/"no reasons"; TOC gains the 3 unlinked sections;
  raw `sr:match:` ids, `NOW`, Python list reprs and `profile normative` translated; `1 in N` prints beside
  its percentage.
- **Tests.** Rendered code leg count equals the on-page legs table; `qcPass == false` whenever the banner is
  red; every staked pick appears in the selections table; no `sr:match` id outside the Verifier evidence
  table; no empty `<td>` in the Reasons column.
- **Acceptance.** Zero BLOCKER/HIGH findings from a re-run of the same review brief.

### WP-8 — Schedule: 06:00 main + 21:30 early card, heartbeats at 09:00 and 11:00 *(S for 8a, M for 8b)*

- **Issue.** The chain starts at 00:05, when the book has published almost nothing; and one run can never
  cover a whole WAT day.
- **Evidence.** Same query, six hours apart: **0 events** on the primary sweep at 00:44 WAT (the whole board
  came from the secondary 1-day sweep, 8 events) → **139 events** at 06:0x WAT. The 16 fixtures captured
  were every one of the overnight Americas kick-offs (00:00Z–01:20Z). Pagination never bound (cap 1,200;
  walked 8). Also measured: **no 00:05 chain has ever completed** — `[daily-run] chain done` appears
  **0 times in 80,553 log lines**.

#### WP-8a — the main card at 06:00 (lands first, gates today's run)

- `cron.schedule("5 0 * * *" → "0 6 * * *")`; the 00:10 fallback moves with it; heartbeats become **09:00**
  (confirm) and **11:00** (final word + catch-up), replacing 09:30.
- **Re-base the guards or the move is unsafe:** `ACQUIRE_SLOT_MINUTES = 5` → **360**, else the hourly
  `checkHeartbeatFreshness` fires a full acquire at 01:00…05:00 WAT because `isLakeFreshForToday()` is false
  for the new date; move the watchdog grace so the 07:30 tick cannot land inside a 1,000-fixture run;
  update `statsGapFill.ts`'s stale "07:00 WAT / 09:15 gate" header; re-check the 00:35 catalog-diff slot and
  the `*/5` closing sweep against the new window.

#### WP-8b — the early card at 21:30 (per **D1 = B**)

- New cron `"30 21 * * *"` → `runDailyEarlyChain`: scrape → select only `next 00:00–06:00` kick-offs →
  render/send as **that next date's** board. It owns its date's `method_<date>.json`,
  `booking_<date>.json` and ledger entry, so the write-once gate needs no change.
- The **06:00 run merges** into that date's `method_<date>.json` instead of replacing it: one row per
  `fixtureId`, the later `analysedAt` wins, and `settle_daily.py`'s denominators are not double-counted.
- **No overlapping Playwright**: the early run is fenced to 21:30–23:30 and must stand down if the previous
  chain is still in flight (`dailyChainInFlight`, the flag the 00:10 fallback already reads).
- The early card skips the news tier (per D5 it will be fire-and-forget anyway).

- **Tests.** `slateWindowFor(runAt, phase)` → `[06:10, 24:00)` / `[next 00:00, next 06:00)`, no overlap and
  no gap across 24 h; a 00:30 WAT fixture is `ship` from the early run and `SKIPPED_STARTED` from the main
  run; `methodMerge.test.ts` keeps one row per fixture and does not double-count settlement;
  `redeliveryGate.twoKinds.test.ts` — two documents, same date, different `kind` ⇒ both allowed without
  `force`, same `kind` ⇒ refused; a 09:00 heartbeat on a completed night logs a confirm and starts nothing;
  no acquire fires before `ACQUIRE_SLOT_MINUTES`.
- **Acceptance 8a.** A live 06:00 run acquires **>100** fixtures and delivers before 10:00 WAT.
- **Acceptance 8b.** Tonight's 21:30 card delivers a board for **tomorrow** containing at least one
  overnight kick-off that the 06:00 run would have skipped, and tomorrow's 06:00 card carries those same
  fixtures exactly once.


### WP-9 — Throughput: the budget, not the clock *(S–M; depends on D2)*

- **Issue.** On any day above ~380 fixtures, enrichment **truncates by design**, so a third of the card is
  priced on missing data.
- **Evidence.** `[enrich] stopping early (1204s, 425/1134 done) — completing 709 fixtures un-enriched`;
  observed coverage at the cut **37.5 %** (1,134 fx), 19.9 % (904), 42.1 % (183), 87.7 % (285). Central rate
  **3.4 s/fixture** (median of 8 passes; spread 2.8–10.3). `ORACLE_ENRICH_BUDGET_SEC = 1200` is not
  overridden in `.env`. Top-up adds up to 3,600 s (~1,050 fixtures). End-to-end anchor: **1,134 fixtures in
  90.7 min** from acquire start to DELIVERED.
- **Solution.** Per **D2**: scale the budget to the card with a ceiling, and/or enrich in priority order
  (top-tier leagues and every boardable candidate first). Report enrichment coverage on the page either
  way — today it is invisible, which is why the 37.5 % night looked like a normal board.
- **Tests.** A synthetic 1,200-fixture run asserts coverage ≥ the configured floor; budget scaling is a pure
  function of N; a truncated run stamps `enrichmentCoverage` into the board payload and the report prints
  it.
- **Acceptance.** A >1,000-fixture run reports ≥95 % coverage, or reports its real coverage on the page.

### WP-10 — Pipeline hygiene: transport, news, booking, QC *(M)*

- **Issue.** Four independent defects that all make the pipeline lie about what it did.
- **Evidence.**
  - **No stream:** `runPythonScript` uses `execFile` (`workerUtils.ts:405`), which buffers both pipes and
    calls back on exit — so a 25-minute script prints **nothing** until it ends. "14 min with no output" is
    the transport, not the symptom. `enrich_news` budgets 1,140 s of source work plus an **unbounded**
    Perplexity loop against a 1,500 s kill (360 s headroom), and dies in the Playwright batch under memory
    pressure.
  - **News on the critical path:** `enrich_news` (25 min) then `sync_cloud_news` (5 min) are awaited inside
    `acquireDailyJob`, behind a 130-minute chain ceiling that only stops *waiting*.
  - **Four writers** of `booking_<date>.json`, all whole-file `writeFileSync`, two using the **UTC** date
    (`dailyBatch.ts:462`). The canonical object already exists in memory:
    `Top39PipelineResult.bookedCodes` (`top39Pipeline.ts:693-696`).
  - **QC never fails:** `qcPass: true` alongside a red self-audit.
- **Solution.** Replace `execFile` with `spawn` + an incremental pump, and have `enrich_news` print a
  heartbeat every 30 s inside the browser loop (a watchdog needs something to watch); then per **D5**, move
  news off the critical path (or cut it to 900 s) and give Perplexity its own deadline; make
  `withBookingCodes` read `bookedCodes` first and the file only as a fallback; make the QC gate fail when
  the self-audit fails, after WP-1 (**D6**).
- **Tests.** A script that prints then sleeps surfaces its output before exit; a silent-but-healthy run is
  not killed (heartbeat present); the caption's codes equal `bookedCodes` with no file read; `qcPass` is
  false on a red self-audit fixture.
- **Acceptance.** A real `enrich_news` run shows progress lines in the worker log while it runs, and the
  caption on a delivered board carries every booked code.

### WP-11 — The debts this audit found still unowned *(S–M, parallel)*

| Item | Evidence | Action in this plan |
|---|---|---|
| `test_audit_price_trace` KeyError | fails at base `14c6b997`; the brief's key `sr:match:72477460` appears **nowhere** in `handoff.md` — which is why nobody owns it | Fix the fixture or the trace, and **name the failing key in the test's docstring** so it stops being anonymous |
| `marketTypesContract` count drift | committed `count: 171`, source generates 176 | Regenerate with `UPDATE_CONTRACT=1`, in WP-1's commit (same contract surface) |
| HALVES acceptance (Q1) | `.tmp/booking_2026-10-22.json`: "the method listed no qualifying legs today" — the policy holds; the 16-fixture slate had nothing to fill | Accepted as **unprovable on a small card**; WP-8 delivers the first card large enough to prove it |
| Q5 `selection.mode` | census today: `{mode: shadow, same 1, differ 3, none 8}` — shadow disagrees on **3 fixtures** | **Untouched** here. Its red-test inventory stays the starting point for a dedicated pass |
| D1 canonical document (~3.8 MB pair) | `handoff.md:1226-1231`, Phase 2 blocked "do not guess" | Needs one owner line: which HTML is canonical |
| `stats_gapfill_heartbeat.json` never written | `handoff.md:1162`: "highest-value single fix" | Write it from the gap-fill job (one line), or delete the gate that reads it |
| 67-file uncommitted set in `stash@{0}` | `docs/audits/2026-10-21-prior-work-triage.md` | **Out of scope** — flagged, not touched; it carries policy conflicts (a global Under ban) |

---

## 4. Order, checkpoints, and what must not move

### 4.1 Two checkpoints

**CP-1 — "the board tells the truth"** (WP-1, WP-2, WP-3, WP-5, **WP-8a**). The minimum for a board that
is internally consistent, honest about money, and built from a full card. After CP-1 the daily batch runs
live as the acceptance test.

**CP-2 — "the board explains itself, Opus is free, the day is covered"** (WP-4, WP-6, WP-7, **WP-8b**,
WP-9, WP-10, WP-11).

Rationale: WP-4 and WP-7 both change what the page says; landing them in the same batch as WP-1 makes a bad
board unattributable — the exact reason Q5 was dropped from the last close-out.

### 4.2 Commit sequence (one commit per line, each with its test in the same commit)

1. `docs(audit): eight read-only audits, one per owner finding` — the `.tmp/audit/*.md` pack + this plan.
2. `fix(render): honour allowed_markets.prefixes; census becomes a partition` — WP-1 (a, d) + tests.
3. `fix(engine): every allowed market has a contract type; under_leak is family-aware` — WP-1 (b, c).
4. `fix(verify): a tier preference labels a slip leg, it never deletes it` — WP-2.
5. `fix(staking): flat N1,000 per selection; the unit system is deleted` — WP-5.
6. `fix(analyst): DOWNGRADE means halved-or-flagged, never a claim the plan does not keep` — WP-3.
7. `feat(schedule): daily chain at 06:00 WAT; heartbeats at 09:00 and 11:00` — WP-8a (incl. the
   `ACQUIRE_SLOT_MINUTES` re-base and the stale header in `statsGapFill.ts`).
8. `feat(schedule): 21:30 early card for the next day's overnight block` — WP-8b (window split, method
   merge, ledger kind).
9. `feat(analyst): honour SWITCH, capped at 2, with a CLV arm` — WP-4.
10. `fix(report): cards show every rating, weight, source reason and booking code` — WP-6.
11. `fix(report): no booked code drawn with fewer legs than it holds` — WP-7.
12. `fix(pipeline): stream child output; news off the critical path; caption reads bookedCodes` — WP-10.
13. `chore(contract): regenerate market_types; name the failing trace key` — WP-11.

### 4.3 What must NOT move in this plan

- **No engine probability, gate, threshold, edge cap, DQ score or rank weight changes.** A diff touching
  `oracleBetMarketEngine.ts` or `tools/oracle_engine/method.py` maths is out of scope and must be reverted
  before review.
- **`S4_BOARD_CEILING = 39` stays a maximum.** This plan adds no picks; WP-1 only stops hiding picks the
  engine already made.
- **`selection.mode` stays `shadow`.**
- **No new third-party dependency.**
- **Nothing pushed to `main` directly** (`AGENTS.md` → `git-workflow.md`).

---

## 5. Verification protocol (every WP, before it is called done)

1. **Targeted tests first, in the same commit** — the new test must fail on the old code (state the failure
   message in the commit body).
2. **Full suites, launched detached** (pytest/vitest exceed the 30 s tool cap — redirect to `.tmp/*.log`
   and poll):
   - `python -m pytest tools/ -q` (known-red pins named in WP-11; no new reds)
   - `pnpm turbo run typecheck test --concurrency=1`
   - `biome ci .` (the pre-existing format set is the ceiling, not the floor)
3. **Re-render the frozen 2026-10-22 board** from the shipped artifacts and diff the numbers: the only
   intended changes are 3→5 visible picks, `H1N7D0` 1→3 legs, and naira stakes. Any other delta is a
   regression.
4. **Golden replay** (`pnpm replay:golden`) for anything touching selection; a board-identity diff is
   explained line by line.
5. **Promotion**: `docs/PROMOTION_CHECKLIST.md`, including the red-test inventory it demands.

---

## 6. Today's live run (requested): what it proves, and in what order

The owner asked for the full daily batch to run again today. It should run **at CP-1**, not at the end: a
later run on the same fixes proves less (fewer fixtures left), and a run *before* CP-1 would reproduce the
very board under review.

**Gate for the run (all must be true):**

| # | Gate | How it is checked |
|---|---|---|
| 1 | WP-1 landed | re-render of 10-22 shows 5 picks, 0 hidden, self-audit green |
| 2 | WP-2 landed | verifier `slip_legs_summary.DROP == 0` on 10-22 |
| 3 | WP-3 + WP-5 landed | report money is naira; no "halved" claim the plan does not keep |
| 4 | WP-8a config landed | cron reads `0 6 * * *`, `ACQUIRE_SLOT_MINUTES = 360`, heartbeats 09:00/11:00 |
| 5 | Suites green | §5 item 2 |

**Then, in this order:**

1. **Dry acquisition first (no delivery).** Run the acquire chain for today and read
   `[sportybet-http] N events` — acceptance is **>100** (139 were live at 06:0x). If it returns ~16 again,
   the clock was not the whole story and WP-8 stops for re-diagnosis.
2. **Full chain with delivery.** Expect: fixtures >100, enrichment coverage printed, every pick visible,
   naira stakes, self-audit with 0 failures, and a caption whose codes equal the booked codes.
3. **Verify the delivery**: HTML byte size, caption text, booking artifact `codes`, Telegram receipt. Check
   the delivered board against the six owner complaints **explicitly** — that list is the acceptance script,
   not a summary.
4. **Record it** in `docs/audits/2026-10-22-…md` with the exact numbers, so the next session inherits
   evidence instead of claims. Two claims in `handoff.md` are already known wrong (the "five slip codes" and
   the implication the 00:05 chain completed) — the correction goes in the same commit.

**Honest limitation, to be stated on the board:** today's 00:00–06:00 WAT block has already kicked off, so
today's re-run proves only the **06:10→24:00** window. That block is not lost from tomorrow onward: under
**D1 = B** tonight's 21:30 card serves tomorrow's 00:00–06:00 kick-offs, and tomorrow's 06:00 card merges
with it into one board per date.

---

## 7. Risks, and the ones this plan refuses to take

| Risk | Mitigation |
|---|---|
| WP-1 un-hides 2 picks, so a board grows 3→5 **and** a code 3→4 legs — the record changes | Intended, and the only intended number change; pinned by the frozen-board re-render |
| Fail-closed QC (D6) could suppress a board on a false positive | Lands **after** WP-1, only once the partition check is exact; the failing check is named in the caption |
| Moving to 06:00 without the `ACQUIRE_SLOT_MINUTES` re-base triggers hourly full acquires at 01:00–05:00 | Same commit as the cron change; a test asserts no acquire fires before the slot |
| Opus switching could manufacture a post-hoc story | Cap 2, rank order, one switch per record, same-fixture-only, priced-target-only, plus the CLV/Brier arm |
| Flat ₦1,000 removes the only exposure limit | D4 keeps a guardrail as a **count**; a test asserts it fires at the 17th stake |
| Two boards/day (**D1 = B**, decided) doubles scrape on a box with an OOM history | Phase-in: WP-8a first; the early run is fenced to 21:30–23:30, stands down if a chain is in flight, and skips the news tier |
| A 67-file stashed set is merged by accident | Explicitly out of scope; flagged in WP-11 |

---

## 8. Approval checklist

- [x] **D1** schedule/coverage shape — **DECIDED: B** (06:00 main + 21:30 early card), recorded above
- [ ] **D2** enrichment budget
- [ ] **D3** Opus cap
- [ ] **D4** exposure guardrail
- [ ] **D5** news tier
- [ ] **D6** fail-closed QC
- [ ] **D7** staged PRs vs one PR
- [ ] Confirm nothing in §4.3 may move
- [ ] Confirm the CP-1 gate (§6) is the trigger for today's live run

**On approval, the order of execution is §4.2, and the first action is the CP-1 commit — not a live
scrape.** Nothing in this document has been implemented yet.








