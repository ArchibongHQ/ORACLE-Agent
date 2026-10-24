# FINAL CLOSE-OUT PLAN — 2026-10-24

**Status:** DRAFT — awaiting owner rulings Q1–Q10 (§5). No code changed by this document.
**Scope:** every open item from the P1–P7 post-mortem (Phases 0–9) **plus** the four owner
directives of 2026-10-24: D4 (slips), the Under ban, D7 (V-3 real), and a model for every
market including specials.
**Rule of the house:** every claim carries a file path and a number measured in this repo.
Where a number is missing, that phase's first slice is the measurement that produces it.

---

## 1. What the evidence actually says (measured 2026-10-24)

| # | Finding | Number | Source |
|---|---------|--------|--------|
| E1 | Under candidates the engine *wanted* to buy on 2026-10-23 | **4,048** | `slate_2026-10-23.json` → `engineMeta.census.underLegs` |
| E2 | Under candidates **gated out** by the blanket ban | **4,048** (100 %) | `census.gated.under_never_ships` |
| E3 | AH pivot legs created from those Under reads | **0** | `census.pivotLegs` |
| E4 | Candidates shipped | **9,537** of **67,416** entries | `census.shippable` / `census.entries` |
| E5 | Market rows the engine **cannot name** (no contract type) | **53,125** (79 %) | `census.unshippable.no_contract_type` |
| E6 | Priced candidates whose type has **no model** | **6,775** across **244** distinct types | `census.method.unmapped_market` / `unmapped_types` |
| E7 | "Shots on Target" present in the scrape (10-23, measured) | **5,508 market instances / 13,496 outcomes** — match-level id 900393 = 144 inst / 288 out; player-level SOT (800231/33/34/61/85) = **12,794 outcomes** (2,362 + 2,216 + 2,644 + 2,858 + **2,714**; the earlier 10,080 was the four-id sum and silently dropped 800285). *Re-measured 10-24: 5,394 inst / 13,082 out (Δ −114 / −414) — flagged, not yet reconciled.* | `.tmp/fixtures/sportybet_today.json` (`.tmp/audit_family_totals.py`). *Supersedes the earlier "3,408 rows" — that figure was unsourced and is retracted.* |
| E8 | Contract vocabulary for SOT | **none** — and worse, SOT is *aliased* onto `shots_over_*` / `shots_under_*` by `market_map.py:389-391` (id 900393) while true Shots (900394) is unnamed | `contract/market_types.json` (191 types, 15 buckets, 46 `underLeg`); `tools/oracle_engine/market_map.py` |
| E9 | Specials sample the SPECIALS slip demands | **259 of 347** events carry `stats.specialsRecent` (corners, cards, yellow, red, offsides, fouls, shots, sot, for & against) | sidecar `events[].stats.specialsRecent` |
| E10 | Raw market rows per slate | **59,485** in 10 book groups — Main 13,135 · **Players 11,191** · Goals 10,613 · Half 9,636 · Combo 7,396 · **Minutes 4,543** · Corners 1,497 · **Bookings 649** · Match 522 · Teams 303 | sidecar `odds.allMarkets` |
| E11 | Shipped board Under rows | **0** (the ban works at the board) | `.tmp/top39_final_2026-10-23.json`, `selection` field |
| E12 | Stats-first engine (`oracle_indep`) Under rows at μ ≥ 3.4 | **0 of 26** — it buys Over 1.5 / GG Yes on the same high-μ fixtures | `.tmp/oracle_engine/oracle_indep_top39_2026-10-23.json` |
| E13 | Lambda diagnostics on shipped rows | `lambdaBase` / `lamMarket` / `lamStats` = **null on all 39** | `.tmp/top39_final_2026-10-23.json` |
| E14 | Corroborated rows on 10-23 | **1 SUPPORTED** vs 184 STRONG, 135 NO_BET, 162 no-bet fixtures | `census.method` |
| E15 | Slip money surface | `slip_money.booked_slips: 0`, all 12 slip kinds under `not_booked` | `.tmp/reports/settle-2026-10-23.json` |

**In one paragraph.** The engine is neither ignoring the stats nor shipping Unders. It forms
**4,048 Under opinions a day** and deletes every one (E1–E3), while the escape hatch built for
exactly that case fires **zero** times. At the same time 79 % of the book's priced rows have no
name in our vocabulary (E5) and 244 named-but-unmodelled types sit unpriced (E6) — which is why
Shots on Target, team cards, win-both-halves, highest-scoring-half and the whole Players/Minutes
block never reach the board (E7–E10). The Al-Nassr complaint is therefore **two bugs in one
coat**: a selection bias we *hide* instead of fixing, and a coverage hole we *mislabel* as
"no qualifying legs".

---

## 1b. Coverage audit — is the SOT defect present in every family? (measured 2026-10-24)

Probes: `.tmp/audit_market_coverage.py`, `.tmp/audit_family_totals.py`.
Report: `.tmp/reports/market_coverage_audit_2026-10-23.md`.
Method: every one of the **244,729 scraped outcomes** on the 10-23 sidecar (347 fixtures) was pushed
through the real `market_map.map_market`, then `claims.settle_gate_reason` / `claims.uncomputable_reason`
and `contract.load_market_types`. Nothing here is name-matching by hand.

**Headline.** The book's own surface is **244,729 outcomes; 20,112 named (8.2 %); 224,617 unnamed.**
E5's 53,125 is the engine's *priced-candidate* universe — a different funnel. Both are true; the scrape
funnel is 4x worse than the one the plan was built on.

| Group | Events | Outcomes | Named | Named % | Under-side named |
|---|---|---|---|---|---|
| Players | 38 | 56,511 | 0 | 0.0 % | 0 |
| Main | 347 | 48,372 | 10,898 | 22.5 % | 1,551 |
| Combo | 248 | 46,167 | 1,311 | 2.8 % | 373 |
| Half | 260 | 39,977 | 3,247 | 8.1 % | 1,107 |
| Goals | 303 | 35,323 | 3,998 | 11.3 % | 1,138 |
| Minutes | 115 | 11,344 | 0 | 0.0 % | 0 |
| Corners | 52 | 3,458 | 250 | 7.2 % | 125 |
| Match | 35 | 1,409 | 408 | 29.0 % | 142 |
| Bookings | 10 | 1,289 | 0 | 0.0 % | 0 |
| Teams | 26 | 879 | 0 | 0.0 % | 0 |
| **ALL** | 347 | **244,729** | **20,112** | **8.2 %** | **4,436** |

264 of 291 (group, id) pairs are named **zero** times. The largest single holes: Correct Score 8,528 ·
HT/FT & Total 10,626 · Player Fouls Won 4,835 · Total Goals 1→X min 7,012 · Multigoals 3,213 ·
Halftime/Fulltime correct score 7,406.

**The SOT diagnosis was half right — and the missing half is worse.** `sot_*` really is absent from the
191-type contract. But SOT is not dropped for want of a word; it is *renamed into another market's word*:

- `market_map.py:389-391` maps SportyBet id **900393 "Shots on Target Over/Under"** to
  `shots_over_9_5` / `shots_under_9_5`; true **Shots (900394)** returns `no_contract_type:900394`.
- The contract's `shots_*` ladder stops at 13.5 — a SOT range, not a shots range (shots run 20.5–30.5).
  The vocabulary was therefore authored *for SOT, under the wrong name*.
- `directive_select._COUNT_FAMILY` independently emits `sot_*`, which no contract names, so
  `audit.unmapped_market` quarantines it → part of the 244 types / 6,775 priced candidates.
- `claims.py:273` asserts `shots_* ⇒ shots_on_target`, cementing the collision in the settle layer.

Net: **SOT has three names and two quantities** — `shots_*` (SOT, ≤13.5), `sot_*` (SOT, contract-less),
and no name at all for shots above 13.5. That is not a vocabulary gap; it is a mislabelled price.

### Yes — every family has it, and each family fails a *different* gate

| Family | Measured on 10-23 | Its own shape of the bug |
|---|---|---|
| Goals totals | 3,998 named of 35,323 | Modelled **and** graded — then a blanket rule deletes the half that matters: 1,258 goal Unders banned/day — **re-measured 10-24: 2,162 total Under bans, of which 660 are goals-ex-halves** (`under15` 212, `under20` 92, `under25` 264, `under30` 92, `fh_under15` 190, `sh_under15` 201, `bh_under15_yes` 207; the last three are half-window legs and were double-counted inside the 1,258); pivot fires 0 |
| Team totals | 774 banned | Banned **twice**: 774 team-total Unders killed by the ban *and* `team_home_under25/35` (232) has no contract word |
| Halves | 3,247 named of 39,977; 598 banned | Contract has the goals-half types but not `wbh_*` (287), `hsh_*` (1,652), `cs_1h_h/a` (412), `fh_btts_yes`/`sh_btts_yes` (412), `bh_over15_yes` (207) — ~2,970 candidates quarantined |
| Corners | 250 named of 3,458 (7.2 %) | Unnamed ids: `900302` 1H home total (394), `900303` 1H away (390), `900300` home total (340), `900301` away (330), `177` 1H total (188), `165` Corner Handicap (174). The contract names **12** `corners_{home,away}_over_*` types no producer emits, while Under lines *are* derived; the only corners model lives in `corners_slip.py`/`count_slip.py`, off the board path. 120 corner Unders also banned |
| Cards | 1,289 Bookings outcomes, **0 named** | The one mapped card market (`800063`) is a **nested ladder** (`3+/4+/5+`), so the 5 contract `cards_under_*` types are *unreachable*; the mapped types are then gated `UNSETTLEABLE_MARKET` (124). Player-carded (800), exact bookings (90), team cards, `cards_1x2_*` all unnamed |
| SOT | 288 match + 12,794 player outcomes | Aliased into `shots_*`; `sot_*` contract-less; true Shots (296) unnamed |
| Shots | 296 outcomes + derived 20.5–30.5 | No word for real shots; `shots_*` above 13.5 derived then rejected (contract authored for SOT) |
| Fouls / offsides / booking points | derived by `_COUNT_FAMILY` | **100 % contract-less** — every one quarantined as `unmapped_market` |
| Goal bounds | 2,706 outcomes | Named **and** priced, but `claims.uncomputable_reason = goal_bounds` → cannot be graded (2,190 of them sit in Goals) |
| Combos | 46,167 outcomes, 7 named | The 7 named ones (`dc*_and_over25`, 564) are all `dc_and_total` → ungradeable; the other 44,856 unnamed (HT/FT & Total 10,626, HT/FT & 1H total 7,728, HT/FT & exact goals 5,796) |
| Players / Minutes / Teams | 56,511 + 11,344 + 879, **0 named** | Not one word for 68,734 outcomes; player-level SOT alone is 12,794 of them |
| Asian handicap | — | 16 of the contract's 55 dead types are `ah_*` quarter lines and ±3.5 (the `_AH_ABS_OK` refusal), so the rungs the pivot would need have no vocabulary either |

**Five mechanisms, one disease** — this is the answer to "in its own unique way":

- **A. No word at ingest.** 224,617 outcomes (Players, Minutes, Bookings, Teams, Combos, Correct Score).
- **B. Word emitted, contract absent.** 244 types / 6,775 priced candidates quarantined as `unmapped_market` (`sot_*`, `fouls_*`, `offsides_*`, `booking_points_*`, `corners_hcp_*`, `corners_1x2_*`, `cards_home/away_*`, `fh_corners_*`, `hsh_*`, `wbh_*`, `cs_1h_*`, `clean_sheet_*`, `win_to_nil_*`, `team_scores_both_halves_*`, `*_or_over25_no`, `team_*_under25/35`).
- **C. Contract exists, model does not.** `shots_*` ≤13.5 (i.e. SOT under a shots name). A source grep shows `corners`/`cards`/`sot`/`shots`/`fouls`/`offsides`/`booking_points` appear in `claims.py` and `report.py` only — **no pricer branch** in `candidates.py`, `directive_model.py`, `market_scorer.py`.
- **D. Model exists, grader does not.** 4,743 named-and-priced outcomes that `claims` refuses — four reasons
  sum to **4,449** (`goal_bounds`, `sh_double_chance`, `both_halves`, `dc_and_total`) and the remaining
  **294** is `shots_on_target` 284 + `to_qualify` 10, which the earlier reason list omitted + 124 cards.
- **E. Everything exists, a rule deletes it.** 2,162 Under legs/day (**goals 660 · halves 598 · team totals
  774 · corners 120 · cards 10** — the earlier "goals 1,258" reading double-counted the 598 half-window goals
  legs), `pivotLegs: 0` on every board and slate measured.
- **F. The reverse hole: dead vocabulary.** **55 of the 191 contract types are never emitted** — all 16 `ah_*` quarter/±3.5 rungs, all 5 `cards_under_*`, the 12 `corners_{home,away}_over_*`, `corners_over_5_5/6_5/12_5`, `gb_*_2_4/3/3_5`. The vocabulary was written for a book the feed does not have.

**A sixth defect nobody had named: the de-vig assumes every book partitions.** Measured mean
`sum(1/o)` per named type on 10-23: `dc_1x/12/x2` **2.166** · `sh_dc_*` **2.158** · `htft_*` 1.271 ·
`gb_match_*` **9.692** · `gb_home_*` **4.463** · `dc*_and_over25` **2.324** · card ladder **2.29–3.28**
(already documented in `market_map.py`). `candidates.market_fair` de-vigs "this market's own outcomes"
— correctly special-cased only for a 3-outcome DC (`dc-trio`, `q = 2·inv/s`) and a 3-way 1X2 (Shin);
everything else goes through `devig_power` as if it partitioned. Overlapping covers and nested ladders
therefore produce a `q_fair` that is not a probability of the bet.

Today every affected family is stopped earlier by gates C/D — **the wrong number and the blindness
protect each other**. Consequence for sequencing: the card/settlement ingest (Q8-A) must **not** land
before ladder-aware de-vig, or we ship the 2.29–3.28 number the moment cards become settleable.

### The fix — one ledger, four gates, no per-family patches

The mistake to avoid is treating this as 244 chores. Every mechanism above is the same missing object:
**nobody ever compares the feed to the vocabulary.** So build the comparison, publish it daily, and make
the build fail when it changes silently.

1. **`tools/build_market_census.py` (new).** Consume the live sidecar and emit
   `.tmp/market_census_<date>.json`: one row per (market id, specifier, outcome) → derived type, family,
   quantity, scope, scraped count, events carrying it. `contract/market_types.json` becomes **generated
   from the census and then curated**, not hand-maintained. P8a stops being "type 244 names by hand" and
   becomes "generate, then label the ones worth shipping".
2. **`quantity` + `scope` on every contract type** (`goals | shots | sot | corners | cards | fouls |
   offsides | booking_points | result | player`; `match | home | away | 1h | 2h | player`), plus a CI test:
   one **settlement coordinate** — `(quantity, scope, line, side)` — maps to exactly one type, and one type
   word states exactly one coordinate per side. **Corrected 2026-10-24:** the first draft keyed on
   `(market id, line, side)`, which is wrong on real data (1,758 duplicate row keys; market 10 carries
   `dc_1x`/`12`/`x2` with `side: null`), and a shared *quantity* is not an alias at all — the SOT→`shots_*`
   alias is a **quantity-stem** defect, not a line defect, so the gate must also assert that a type's stem
   matches its declared quantity (`sot_* ⇒ sot`, `shots_* ⇒ shots`). Two live collisions were adjudicated
   rather than "fixed": `dc_1x` ≡ `ah_home_plus_0_5` (same settlement — a true alias, 4 types affected) and
   `dnb_home` vs `1X2 home` (different settlements — a false positive the gate must tolerate, since DNB
   refunds a draw).
3. **Four-gate status per type, in the contract:** `named → modelled → gradeable → shippable`, each a
   generated set. `candidates`/`market_fair` may only touch `shippable`. Everything else prints with its
   lost-row count and its reason (`MODEL_MISSING`, `UNGRADEABLE`, `REFUSED:<reason>`, `DEAD`).
4. **Parity invariant in CI — LANDED** (`tools/oracle_engine/test_market_contract_gates.py`, 24 tests green,
   plus a checked-in 24-row slice of the real run so merge order cannot redden CI; `skipif` when neither the
   live census nor the slice exists). It asserts `shippable ⊆ gradeable`, `shippable ⊆ modelled`, `named +
   unnamed == outcomes`, `Σ byGroup == totals`, and that the summary gate lists equal what the rows derive —
   without that last clause an empty list passes the subset check vacuously. **It immediately found a §4
   violation nobody had counted:** `home_or_over25`, `home_or_under25`, `away_or_over25`,
   `away_or_under25` are `modelled: true` **and** `shippable: true` with `quantity: null` — the union ("or")
   markets have no quantity axis in the builder's `QUANTITY_BY_CLAIM_KIND`. They are pinned by name in the
   test as the sanctioned exception, so deleting the exemption fails B on that type and the exception cannot
   quietly grow. Today 4,743 + 124 outcomes break C with no alarm, and 55 types break D in the other
   direction.
5. **Ladder-aware de-vig — LANDED, with a correction to what it yields.**
   `tools/oracle_engine/market_ladder.py` (`detect_ladder`, `ladder_rungs`, `fair_cumulative`,
   `ladder_fair`, `PARTITION_BOOKSUM_MAX`) + 15 tests; `market_fair()` in `candidates.py` routes to it only
   when `Σ1/o > 1.15` **and** the rungs are monotone, so 2-way, 1X2 (Shin) and dc-trio stay bit-identical.
   Swept on the live slate: 99,557 partition · 44,638 unknown · **5,043 cumulative**, and 100 % of the
   cumulative ones are card ladders (`800054`, `800060`–`800065`) with booksums **2.287–3.278** — the plan's
   2.29–3.28 reproduced by a fresh implementation. Non-monotone or gappy ladders return `None`.
   **The correction matters for Phase 5:** one nested ladder identifies only **ratios** — `P(≥N)/P(≥N+1)`
   is pinned, the level is not. So `fair_cumulative` returns a **conditional share, not `P(cards ≥ N)`**.
   Card settlement must therefore not read it as an absolute probability. The anchor that supplies the
   level is either a two-way `3+` / `not 3+` complement from the same book (1X2-style de-vig on the top
   rung) or the model itself; until one is wired, every ladder leg is labelled
   `margin_source: "ratio-only"` and **refused at settlement** rather than silently priced. Q8-A's card
   ingest still waits on that anchor — the ordering constraint stands, but it now has a name.
6. **Under policy per family, not one switch** (Q4-C): `gates_policy.is_under_goals` becomes a per-family
   admission rule with the 5pp agreement test. **The instrumentation now exists** (Phase 2.1):
   `directive_select.py::apply_boundary_guards` derives each banned type's family from its own tokens
   (never a hand table — that is the `_COUNT_FAMILY` defect) and increments
   `under_leg_banned_by_family {goals, team_totals, halves, corners, cards, other}` alongside the untouched
   `under_leg_banned` / `under_leg_types`, so every existing reader still sees the same numbers.
   **Number corrected: the per-family split is goals 660 · halves 598 · team totals 774 · corners 120 ·
   cards 10 = 2,162.** The earlier `1,258 goals` figure double-counted the 598 half-window goals legs
   (`fh_under15` 190, `sh_under15` 201, `bh_under15_yes` 207), which are already inside it
   (1,258 − 598 = 660). Any per-family admission target set against 1,258 would have been measuring the
   halves family twice.
7. **Coverage printed on every delivered board** — one line:
   `named 20,112/244,729 (8.2 %) · unpriced 6,775 · ungradeable 4,743 · dead types 55/191`.
   **Corrected 2026-10-24 — the line cannot be assembled from one source.** `ungradeable 4,743` does not
   exist in the candidate census: on the 10-23 slate that funnel reports `uncomputable = {}` and
   `uncomputableTotal = 0`, so a reader that "prints 4,743 from the census" prints **0**. The figure lives
   in the scrape-driven audit (`named-and-refused`), the same one that yields `unpriced 6,775` and
   `dead types 55/191`, and its own reason list was incomplete: `goal_bounds + sh_double_chance +
   both_halves + dc_and_total = 4,449`, and the remaining **294** is `shots_on_target` 284 +
   `to_qualify` 10. So the board line must be composed from the scrape census, and the parity invariant
   in item 4 cannot be fed from any field the candidate census carries today.
   The blindfold becomes a number the owner can watch fall; a fix that does not move it is not a fix.





---

## 2. Execution order (each phase ends green before the next starts)

```
0  Observability spine      behaviour-neutral, no owner decision needed
1  P1 value floor           D1  — no STRONG at negative EV
2  P2 UNDER (flagship)      Q5  — instrument -> diagnose -> fix -> conditional admission
3  P8a coverage ledger     Q11 — census -> quantity field -> four gates -> alias killed
3b P8a vocabulary           Q6  — generated from the census, then curated
4  P8b models               Q7  — one model per family, research-grounded
5  P8c grading              Q8  — ship only what can be settled (ladder de-vig first)
6  P5  ingest & gaps        D5  — gapfill, injuries, re-settle 10-23
7  P4+P6 board & no-bet     D2/D3 — 39 is a maximum, NO_BET visible, EV printed
8  P7  slips                Q1-Q4 — BANKERS_COUPON, auto-book, settle parity
9  P9  signals + V-3        Q9/Q10 — picks stream, XPASS markers, V-3 made real
```

Phase 8 moves **after** 3-5 deliberately: a 3-5 leg coupon is only as good as the market
families behind it, and a coupon built on 244 unnamed types is a random-number generator with a
booking code.

---

## 3. Phase detail

### Phase 0 — Observability spine (BEHAVIOUR-NEUTRAL)

**Status: already built, uncommitted.** `apps/worker/src/gapManifest.ts` (129 lines),
`chainPreamble.ts` (160), `fixtureFeed.ts` (130) exist as untracked files with tests (78 + 130 + 34),
wired through `index.ts`, `oracleBetCandidates.ts`, `dailyHeartbeat.ts`, `statsGapFill.ts`,
`dailyAcquisition.ts`. The action for Phase 0 is therefore **verify, slice, commit, push** — not build.
Measured root causes are already documented in the module headers: `gapManifest` was persisted from a
*display* read taken at 06:51:42Z before the 07:55:42 WAT board existed, so `engineFailureSlate()` wrote
`fixturesWithGaps: 0` over a real **285-entry** manifest (newsIntel x281, h2h x54, xg x5, form x5).

**Verified 2026-10-24 (re-run, output seen):** `npx vitest run test/gapManifest.test.ts
test/chainPreamble.test.ts test/fixtureFeed.test.ts` → **3 files, 28 tests passed** (8 + 12 + 8; fixtureFeed
grew 3 -> 8 when 0.3 landed). Full `apps/worker` suite → **31 files, 318 tests passed**. Repo pipeline
`pnpm turbo run typecheck test` → **30 tasks successful, 30 total, 0 failed** (worker 318, runtime 1,593).
`git diff --numstat` → **+291 / -48** across 7 tracked files (handoff.md contributes +54; the three new
modules are untracked and therefore outside that number).

**0.3 landed 2026-10-24 (behaviour of the happy path unchanged).** `verifyPicksArtefact()` returns
`{ok, sha256, items, reason}` with reasons `missing | empty | unparseable | no-items | empty-items`; a
picks feed that is absent, empty or truncated now fails the run instead of being reported as "published".
The heartbeat gains `picksItems` and `picksSha` (12-char), and `FixtureFeedOutcome` gains `picksSha256` /
`picksItems`, so the artefact that described the card is pinned by hash. Rationale, measured from the
builder: `build_fixture_feed.py` writes the **full-slate** stream (L285-288) *before* it looks for
`top39_final_<date>.json` (L291-296), so `oracle-fixtures.json` existing proves nothing about the card.
`empty-items` is treated as a failure on purpose — the builder runs after `runTop39Pipeline`, so a
zero-item picks feed means it ran before the board existed, which is the `fixturesWithGaps: 0` bug in a
second costume.

| Slice | Change | Acceptance |
|-------|--------|-----------|
| 0.1 | `gapManifest` written **from the board**, not the scrape: per fixture, which stat keys (`goalMinutes`, `injuries`, `xg`, `lineup`) were absent, with counts. Today it reports `fixturesWithGaps: 0` while the slate carries 285 real gaps. | Manifest exists for the day; `fixturesWithGaps` equals the log-observed count; unit test feeds a fixture with a missing key and asserts it is listed. |
| 0.2 | Chain preamble + heartbeat: `.tmp/worker_heartbeat.json` gains `phases[]` (`scrape -> build -> board -> booking -> settle`) with start/end/status, plus a preamble line at chain start. | A killed chain shows the stalled phase, not a stale heartbeat. |
| 0.3 | Fixture feed after delivery: `fixtureFeed.ts:46/96` verifies only `oracle-fixtures.{rss,json}`. Add `oracle-picks.json` existence + sha check (the builder already writes the picks stream, `tools/build_fixture_feed.py` ~L291-297). **DONE 2026-10-24** — plus `empty-items` and `unparseable` treated as failures. | Feed test fails when picks are absent, passes when present. |
| 0.4 | `docs(handoff)` correction: the five worker fixes plus the three new modules are **live** (PID 11552/11556, start 23:52:18 > build 22:14:07). | HANDOFF.md matches the process table. |
| 0.5 | `--signals` stream in the fixture feed — the one genuinely missing artefact. Ships inside Phase 9 with the signals contract, not before it. | See Phase 9. |
**Deployment truth, measured 2026-10-24 — this corrects row 0.4.** `apps/worker/src/fixtureFeed.ts` is
stamped 01:44:44 while `dist/fixtureFeed.js` is stamped 22:14:07 the previous day, and the built file
contains neither `oracle-picks` nor `verifyPicksArtefact`. The worker *did* restart (child 11596
cancelled 21:38:41Z, relaunched 22:52:18Z as child 11556 — the process running now), but that restart
post-dates the build and pre-dates 0.3's source. So **0.3 is green in tests and absent from the running
process**: a rebuild plus `Restart-Service OracleWorker` is required before the picks guard protects
anything. Also unproven on live data: no heartbeat yet carries `fixtureFeed`, `picksItems`, `picksSha` or
a `source` on `oracleGapManifest`, and the last delivery stamp (06:58:11.494Z) predates the restart, so no
path has fired a single time.

### Delivered alongside Phase 0 on 2026-10-24 (six workstreams, each independently verified)

| # | Deliverable | Evidence |
|---|-------------|----------|
| T1 | `tools/build_market_census.py` (540 lines) + `test_build_market_census.py` (16 tests) | Live run on the 10-23 sidecar: **244,729 outcomes, 20,112 named (8.2 %)**, 39 unmodelled, 5 ungradeable, **dead 55 of 191**, aliasCollisions 4. Frozen schema; `.tmp/market_census_2026-10-23.json`. |
| T2 | `tools/oracle_engine/market_ladder.py` + 15 tests; ratio guard in `market_fair()` | Bit-identical on 2-way / 1X2 (Shin) / dc-trio; 5,043 cumulative markets = **all** card ladders, booksums 2.287–3.278. Yield is conditional, see fix #5. |
| T3 | `test_under_census.py`; `under_leg_banned_by_family` in `directive_select.py::apply_boundary_guards`; pivot counters at `directive_select.py:1256` | **111 passed** across the new file plus `test_directive_select` / `_constants` / `_audit`. Additive: `under_leg_banned` and `under_leg_types` unchanged. |
| T4 | `test_market_contract_gates.py` + `fixtures/market_census_sample.json` | **24 passed**, incl. the live census and four `tmp_path` negative cases. Found the 4 union types shipping without a quantity axis. |
| T5 | `docs/evidence/COVERAGE_AUDIT_VERIFICATION_2026-10-24.md` | Six §1b headlines re-measured and **confirmed**; four sub-claims **refuted** (see below). |
| T6 | `docs/evidence/PHASE0_OBSERVABILITY_2026-10-24.md`; `handoff.md` corrected in place | The 0.3-not-in-dist finding above, found by measuring mtimes rather than reading status lines. |

What T5 changed in this document: the Under split (660 not 1,258 goals), player SOT (12,794 not 10,080),
the 4,743 taxonomy (+294), and the source of the board coverage line. What it could not confirm:
`5,508 / 13,496` for E7 re-measures as `5,394 / 13,082` — flagged above rather than silently rewritten,
because a Δ of 114 instances has an explanation we have not found yet.


### Phase 1 — P1 value floor (D1)

EV floor 0.00 on board and slips; no `STRONG` badge on a negative-EV row; EV printed on every
row; an explicit `NO_BET` row instead of a blank. Measured today: 39/39 STRONG at mean EV
-3.15 %, and 1 SUPPORTED in 184 (E14). Acceptance: the 10-23 replay yields zero negative-EV
STRONG rows, and the before/after table is committed under `docs/evidence/`.

### Phase 2 — P2 the Under question (flagship; Q5 sets the end-state)

**2.1 Instrument (no behaviour change). LANDED 2026-10-24 in `directive_select.py`.** Emit
`.tmp/under_audit_<date>.json`: one record per Under candidate — fixture, family, line, model p, market
fair q, **stats-only p**, mu stats, mu market, blend weight. Today we have the count (4,048) and nothing
else. The counters that make it possible are already live and additive:

- `under_leg_banned` — unchanged, still the total (2,162/day on the 10-23 corpus).
- `under_leg_types` — unchanged, per-type counts.
- `under_leg_banned_by_family` — **new**, keys `goals | team_totals | halves | corners | cards | other`,
  derived from each type's own tokens by a precedence rule (quantity first, scope second) rather than a
  hand table, because a hand table can only hold the lines somebody remembered to type — the
  `_COUNT_FAMILY` defect. Initialised with all six keys at zero, so a zero family is a fact and not an
  omission, and a census written by an older builder still prints the full picture.
- pivot: `pivotCandidates` / `pivotAdmitted` are counted at the real decision site
  (`directive_select.py:1256`, the only place `ch["pivot"]` is built), with the live-seven path
  (`_choose_seven`, L1321-1352) documented as returning `pivot=None` unconditionally — which is *why*
  `pivotLegs` reads 0 on every board rather than it being a coincidence.

Verified: `pytest tools/oracle_engine/test_under_census.py test_directive_select.py
test_directive_constants.py test_directive_audit.py` → **111 passed**, i.e. the instrumentation is
behaviour-neutral against the three suites that pin the selector's actual output.

**2.2 Diagnose.** Per fixture compute `p_model(Under) - p_stats_only(Under)`, flag |delta| > 7pp.
Five hypotheses, each with a cheap falsifier:
- **H1 market-anchored lambda** — if `ORACLE_LAMBDA_BASE` / `modelWeight` lets `lamMarket`
  dominate, the engine inherits the book's total even when the side's scoring says otherwise.
  Falsifier: `tiltPct` distribution on high-mu fixtures.
- **H2 league-mu shrinkage** — `league_mu_group` pulls a 2.4-goals-a-game side toward the group
  mean. Falsifier: mu_stats vs realised goals per side over 30 days.
- **H3 recency weight** — `signals` shows "recent matches scoring (5 games)"; if the blend gives
  season averages equal weight, a hot side is regressed toward its cold past.
- **H4 de-vig error on Under lines** — a stale/over-rounded book makes Under look cheap.
  Falsifier: overround by family on settled days.
- **H5 mis-flagging** — `bh_under15_no` is exempted, but `home_or_under25_no`,
  `away_or_under25_no`, `draw_or_over25_no` are **unmapped**: an Over claim that can never ship
  while a true Under still can. Falsifier: label-vs-type audit over the 244 unmapped types.

**2.3 Baseline scoreboard.** Rolling 30-day Brier / log-loss per family for three forecasters:
model, stats-only, market fair. Nothing scores them today (`ledgerN: 0` on 10-23), so this slice
also creates the ledger the rest of the plan leans on.

**2.4 Fix + admit.** Whatever 2.2 proves, the end-state is *conditional admission* (Q5 option C):
an Under ships only when (a) the stats-only model agrees with the model within tolerance,
(b) the fixture's scoring profile is below the family's high-scoring threshold, and (c) it clears
the EV floor. Everything else is expressed through a **pivot that actually fires** — 0 pivots
against 4,048 Under reads is a bug in `tools/oracle_engine/pivot.py` or in its trigger
(`fire_pivot = under_passes_s1 or p_under25 >= 0.58`) and is fixed inside this phase.

**2.5 Al-Nassr regression set.** Golden fixtures: big-scoring favourites (mu >= 3.4) where the
line sits at or below mu - 0.75. Assert **zero** Under selections; if the model still leans Under
there, fail hard and print the mu / line / p triple. This test is the contract with the owner's
complaint: red before 2.4, green after.

### Phases 3-5 — P8 market coverage: name it, model it, grade it

**P8a coverage ledger (Q11) — new, and it goes first.** `tools/build_market_census.py` renders the feed
against the vocabulary every day and writes `.tmp/market_census_<date>.json` (one row per market id +
specifier + outcome, with derived type, `quantity`, `scope`, scraped count, events). The four gates
(`named / modelled / gradeable / shippable`) become generated sets in `contract/market_types.json`, and
CI gains three assertions from §1b: quantity injectivity (kills the SOT→`shots_*` alias), `shippable ⊆
gradeable`, `shippable ⊆ modelled`. Acceptance: every one of the 10-23 sidecar's 244,729 outcomes carries
a type **or** a named refusal; id 900393 → `sot_*`, id 900394 → `shots_*` extended to 30.5; the 55 dead
types are deleted or justified in writing; the coverage line prints on the board.

**P8a vocabulary (Q6).** Grown out of the census, then curated by hand — each type with `bucket` /
`underLeg` / `quantity` / `scope`: `sot_*` (total, team, 1x2), `shots_*` to 30.5, `team_home_cards_*` /
`team_away_cards_*` / `cards_1x2_*`, `clean_sheet_*`, `win_to_nil_*`, `wbh_*` (win both halves), `hsh_*`
(highest scoring half), `team_scores_both_halves_*`, `fh_btts_*`, `sh_btts_*`, `team_*_under25`,
`team_*_under35`, `corners_{home,away}_under_*`, `corners_hcp_*`, `corners_1x2_*`, `fh_corners_*`,
`fouls_*`, `offsides_*`, `booking_points_*`, `*_or_over25_no`, half handicaps. Target: `no_contract_type`
53,125 -> under 5 % of entries, every remaining refusal carrying a reason. Note the trap:
`directive_slips._SPECIALS_PREFIXES` already lists `sot_` — dead config today, live the moment the
vocabulary exists.

**P8b models (Q7).** One model per family, none shipped on vibes:

| Family | Model (research-grounded) | Priors already in the repo |
|--------|---------------------------|----------------------------|
| Goals / team totals / halves | bivariate Poisson + Dixon-Coles low-score correction (the existing core) | `recentGoals`, `scoringConceding`, `xg`, `overunder` |
| Corners (match + team) | **compound Poisson** (Poisson / negative binomial / geometric-Poisson) — arXiv:2112.13001 shows overdispersion must be modelled and cross-market odds add accuracy | `specialsRecent.corners.{for,against}`, `recentCorners`, `recentCornersAgainst` |
| Cards / bookings | Poisson / NegBin on per-team card rate with a referee multiplier | `disciplinary`, `referee`, `refereeShadow`, `specialsRecent.cards/yellow` |
| Shots | Poisson on team shots-for scaled by opponent shots-against — **after** the alias is broken, so `shots_*` means shots | `specialsRecent.shots.{for,against}` (259/347 events) |
| Shots on Target | Poisson on the SOT rate, or SOT = shots x team on-target share — own `sot_*` stem, never `shots_*` (the alias costs 288 match + **12,794** player outcomes a day) | `specialsRecent.sot` beside `specialsRecent.shots` |
| Fouls / offsides | Poisson with league priors; analysis-only until graded | `specialsRecent.fouls/offsides` |
| Player props (Players 11,191 rows, Minutes 4,543) | per-90 rate x expected minutes from the lineup | `lineup`, `squadAverages`, `topGoals`, Minutes group |
| Combos (7,396 rows) | **not modelled** — correlated, never priced | — |

**P8c grading (Q8).** Shipping and settling must move together: cards already map but are gated
`UNSETTLEABLE_MARKET` (124 rows) because no result source carries a card count. P8c therefore
adds a post-match stat ingest (goals, corners, cards, shots, SOT per fixture) plus a
`settle_gradable` registry: a type may ship only if a grading source exists. Types without one
are **analysis-only**, and labelled so on the card.

**Ordering constraint (from §1b):** the card market is a **nested ladder** (`3+/4+/5+`, measured
`sum(1/o)` 2.29–3.28), so `market_fair`'s two-way de-vig is wrong for it today. Card settlement must
therefore land **with** ladder-aware de-vig (§1b fix #5), never before it — otherwise Q8-A turns a
blocked-but-wrong number into a shipped one. The same applies to any goal-bounds type admitted later
(`gb_match_*` measured at 9.692).

### Phase 6 — P5 ingestion & gaps

`tools/gapfill_daily.py` issues 40 queries against `AIMODE_HOOK_MAX_QUERIES = 15`; injuries are
the visible casualty. Acceptance: injuries present on >= 90 % of analysed fixtures for three
consecutive days, `gapManifest` agreeing, then re-settle 10-23 behind the V-3 checklist.

### Phase 7 — P4 board invariants + P6 no-bet transparency (D2/D3)

39 is a **maximum, not a quota**: no padding, no duplicate fixtures, and a family-diversity rule
so one family cannot eat the board (relevant once specials arrive). `NO_BET` becomes a visible
row with its reason (162 fixtures are silent today). The news-gate `insufficient` state becomes
visible instead of a phantom veto.

### Phase 8 — P7 slips (Q1-Q4)

1. **BANKERS_COUPON** — a new, 13th slip: 3-5 legs, singles allowed, drawn from the
   Bankers/Elite pool (the owner's original intent for ELITE_BANKERS). The existing 12 slips keep
   their definitions (status quo), ELITE_BANKERS included.
2. **Novelty flag** — any slip above 10 legs renders as `NOVELTY - not bookable`. Today:
   TOP39 39 legs @ 2.16e9, EVENING_KO 38 @ 4.08e9, GOALS_ONLY 39 @ 1,329.
3. **Auto-book on delivery** — every slip delivered to the owner is recorded as booked
   (`bookedSource: "auto-delivery"`). Booking and settlement must agree: `booked_slips` on
   settle equals slips delivered on the card. Today 0/12 (E15).
4. **Sane coupon** — CORNERS_OVER 9 legs @ 14.2 is the only genuinely priceable coupon today;
   BTTS_GG 418, DEFENCE 326, RESULTS 1,371, HALVES 1,405 are novelty by construction.

### Phase 9 — P9 signals, XPASS markers, V-3 made real (Q9/Q10)

- `--signals` stream in `tools/build_fixture_feed.py` + picks-artefact verification (Phase 0.5).
- XPASS markers close with the ruling that owns them: `test_ci_lock_20261009.py` (pick set),
  `test_golden_acceptance.py` (pivot -> Phase 2), `test_scrape_specials.py` (SPECIALS shape ->
  Phase 3/8), `test_fixes_p1_followup.py` (pricing guard -> Phase 1).
- **V-3 real (D7):** the harness must fail a board that ships 39 STRONG rows at mean EV -3.15 %
  (today it passes: `qcPass: true`, 10/10). Two halves: (a) an automated value gate in CI
  (EV floor, STRONG-vs-EV consistency, non-null lambda diagnostics — E13 is exactly the hole);
  (b) `.tmp/v3_harness_checklist.json` genuinely written each day with analyst initials, >= 3
  fixture ids and outcomes, enforced when `ORACLE_V3_CHECKLIST_REQUIRED=true` instead of
  reporting PENDING forever.

---

## 4. Close-out definition (all true on the same day)

1. `booked_slips == delivered slips`, and every slip kind either prices or states why not.
2. Zero negative-EV STRONG rows; every NO_BET fixture visible with a reason.
3. `pivotLegs > 0`, and the Al-Nassr regression suite green.
4. `no_contract_type` under 5 % of entries; every one of the 244 formerly-unmapped types either
   modelled or labelled analysis-only with a reason; **scrape-level naming >= 60 %** (8.2 % today,
   20,112 of 244,729), `sot_*` and `shots_*` are two distinct quantities with no alias,
   `shippable ⊆ gradeable ∧ shippable ⊆ modelled` holds in CI, and **0 of the 191 contract types are
   dead**.
5. Every shipping type has a grading source (`settle_gradable`), and settle grades the board.
6. V-3 fails a deliberately bad board in CI (red test) and passes a good one.
7. `docs/PIPELINE_MAP.md`, `HANDOFF.md` and `docs/evidence/` carry the before/after numbers of §1.

---

## 5. Owner rulings (Q1-Q11 answered, 2026-10-24)

Each question has options and a recommendation; the recommendation is what the plan above
assumes. Nothing is built until these are answered.

| # | Question | Options | Recommendation |
|---|----------|---------|----------------|
| Q1 | How does the 3-5 leg coupon exist? | A new 13th slip seeded from the Bankers pool · B convert ELITE_BANKERS in place · C new slip and retire ELITE_BANKERS | **A** (keeps the 12 as they are, delivers the owner's original intent) |
| Q2 | Booking source of truth | A auto-book on delivery · B keep manual booking, show delivered count · C auto-book only when the coupon passes a price sanity check | **A** (owner books every delivered slip) |
| Q3 | What happens to >10 leg slips | A show, labelled NOVELTY - not bookable · B hide them · C render only the first 10 legs | **A** |
| Q4 | Under end-state | A keep the blanket ban, fix only the pivot · B lift the ban outright · C conditional admission + working pivot · D goals Unders stay banned, count Unders allowed when stats agree | **C** (with D as the fallback if 2.2 shows the skew is goals-specific) |
| Q5 | How strict is the "stats strongly indicate Under" bar | A model and stats-only agree within 5pp + EV floor · B within 7pp · C no agreement test, EV floor only | **A** |
| Q6 | Vocabulary scope in P8a | A name everything incl. Players/Minutes, ship a subset · B name match-level families only · C name nothing until a model exists | **A** |
| Q7 | Which families get models first | A corners + cards + SOT · B player props · C breadth-first, one line per family | **A** (data exists, grading is checkable) |
| Q8 | Grading before shipping | A add a post-match stat ingest and gate on it · B ship analysis-only with a visible label · C ship only families today's result source can grade | **A**, with B as the interim label |
| Q9 | How V-3 becomes real | A automated value gate in CI · B human checklist enforced · C both, automated gate blocking + daily checklist required | **C** |
| Q10 | Board ceiling once specials arrive | A keep 39 + family-diversity rule · B raise the ceiling · C keep 39, no diversity rule | **A** |
| Q11 | **New, forced by the §1b audit:** how the SOT class gets fixed across every family | A one coverage ledger — census + `quantity` field + four gates + CI parity — and the vocabulary generated from it · B patch each family as it is noticed (244 hand edits) · C widen `market_map` allow-lists and leave the contract alone | **A — ruled 2026-10-24.** One ledger. The 244 unnameable types get patched *by the census*, not by hand — B is the method that produced 55 dead types, 244 orphan types and a three-week-old alias, and C is exactly what `_COUNT_FAMILY` already does, and it *is* the bug |

**Rulings received 2026-10-24:** Q1 **A** · Q2 **A** · Q3 **A** · Q4 **C** (D documented as the fallback) ·
Q5 **A** · Q6 **A** · Q7 **A** — with the owner's additions: goals market, Asian handicaps, corners, cards,
shots on target **and every market type the 12 slips touch**, and the engine must map what the stats data
says onto the market that reflects the most agreeing indicators / sources / green flags, not onto the
family it happens to model · Q8 **A** with B as the interim label · Q9 **C** · Q10 **A**, with the owner's
clarification that 39 is a maximum chosen for combined EV / probability / edge / indicators / green flags /
bookie mispricing **across all markets** — if goals is where the value is, goals is what ships — and
specials keep their own slip. **Q11 ruled A (2026-10-24):** one coverage ledger; the 244 unnameable types
are patched by the census, not by hand. **No rulings remain open.**



