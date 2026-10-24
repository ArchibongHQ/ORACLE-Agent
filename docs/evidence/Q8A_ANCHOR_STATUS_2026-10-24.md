# Q8-A anchor status — 2026-10-24

**Scope.** Pin the status of the ladder anchor (`tools/oracle_engine/market_ladder.py`,
Q8-A) against the feed as measured, so it cannot change silently. No engine module
was modified for this document; the claim is measured, then pinned by
`tools/oracle_engine/test_ladder_anchor_q8a.py`.

**The claim under test.**

> Card ladders on ids 800054, 800063, 800064, 800065 are one-sided `N+` books — no
> two-way complement exists in the feed — so `market_ladder.py::ladder_levels()`
> anchors ZERO rungs for them and card settlement may not read them. Corners
> (id 166) is two-way but never forms a ladder.

**Verdict: the mechanism holds exactly as stated. One wording correction.**

`ladder_levels` anchors **0 rungs** on all four ids, and no two-way complement
exists for any of them anywhere in the feed — confirmed on the pinned 2026-10-23
sidecar **and** on all three committed golden replays. Corners (166) is two-way and
never ladders. The correction: **800054 is not a card book.** It is
`Match Shots Outside Box`; the card ids are 800063 / 800064 / 800065 (match cards
FT / 1st half / 2nd half). 800054 is blocked by the identical mechanism, so it
belongs in the same sentence — but the sentence should say "card and
shots-outside-box ladders", not "card ladders".

**Where the numbers come from.** Every figure below is measured, never estimated:

```powershell
# the pinned feed the claim was measured on (347 events, 244,729 outcomes)
python -m pytest tools/oracle_engine/test_ladder_anchor_q8a.py -q
```

The test reads `.tmp/fixtures/sportybet_2026-10-23.json` (falling back to the
byte-identical `.tmp/fixtures/archive/sportybet_2026-10-23.json.gz`), and skips with
an explicit reason naming both paths if neither is on disk. Both copies are the same
47,789,548 bytes, `sha256 065a8795ae6faf8651ba7696e7473864681b3f922472ac513673c284a7fced33`
(the archive's own `.sha256` file agrees), 347 events, 244,729 outcomes. It then
re-checks the shape over the committed replays
(`docs/evidence/golden/2026-10-0{2,3,4}/…trimmed.json.gz`), which are in the repo and
therefore cover a clean checkout. Pure local file reads: no network, no engine run.

---

## 1. The claim, measured — 2026-10-23, 347 events

| id | market name | events | books | outcomes | distinct rung sets | rung levels | Σ1/o per book | O/U outcomes | anchors |
|---|---|---|---|---|---|---|---|---|---|
| 800054 | Match Shots Outside Box | 18 | 18 | 97 | 9 | 8+ … 19+ | 2.290 – 3.351 | 0 | **0** |
| 800063 | Match Cards | 29 | 29 | 153 | 7 | 2+ … 10+ | 1.562 – 3.007 | 0 | **0** |
| 800064 | Match Cards 1st Half | 29 | 29 | 146 | 3 | 1+ … 6+ | 1.377 – 2.283 | 0 | **0** |
| 800065 | Match Cards 2nd Half | 29 | 29 | 151 | 4 | 1+ … 7+ | 1.711 – 2.909 | 0 | **0** |
| 166 | Corners - Over/Under | 34 | 136 | 272 | 7 | lines 6.5 – 12.5 | 1.054 – 1.094 | 272 | **0 (no ladder)** |

"Books" = market instances (one per event carrying the id); "anchors" = rungs for
which `ladder_levels` returns a distribution. `Σ1/o` is the booksum: every card /
shots book over-rounds past the 1.15 ratio guard, so all of them take the ladder
path (`detect_ladder(…)["kind"] == "cumulative"` on every single book); the corners
books all sit *below* the guard, so all 136 stay on the existing partition de-vig.

Every book carries exactly **one** rung set, and every rung in it is the same
direction. The 29 `800063` books, for example, are:

```
3+/4+/5+/6+/7+/8+   ×5     4+/5+/6+/7+/8+       ×10    2+/3+/4+/5+/6+   ×1
3+/4+/5+/6+/7+      ×7     4+/5+/6+/7+/8+/9+    ×3     6+/7+/8+/9+/10+  ×1
                                                        5+/6+/7+/8+/9+   ×2
```

**Rung directions, exhaustively.** Across all 105 card/shot books (18 + 29 + 29 + 29)
there are **zero** `Over N.5` / `Under N.5` outcomes. Every one of the 547 outcomes
is an `N+` label. `ladder_rungs` therefore returns one rung family per book whose
key is `(market id, "", "plus")` — no per-team side word either, so there is not
even a second direction inside a book to complement.

**What the 547 outcomes produced** (`ladder_fair`, per rung):

| id | tagged `ladder-cumulative` | refused (`None`) |
|---|---|---|
| 800054 | 79 | 18 |
| 800063 | 124 | 29 |
| 800064 | 117 | 29 |
| 800065 | 122 | 29 |
| **total** | **442** | **105** |

Every refusal is the *deepest* rung of its own book (18/29/29/29 = one per book) —
the rung whose conditional share is 1.0 by construction, refused because a
certainty is not what a de-vig can support. Nothing else was refused, and nothing
was tagged `ladder-anchored`.

---

## 2. Why zero — the mechanism, not a count

`ladder_levels` needs one absolute number to fix a ladder's scale. A nested book
identifies only ratios: with a proportional margin `m`, `inv_i = m · P(>=n_i)`, so
`fair_cumulative`'s share `q_i = inv_i / Σ_{j≥i} inv_j = P_i / T_i` is a *share of
a tail*, not a probability. One anchored `P_i0` gives `T_i0 = P_i0 / q_i0` and the
rest walks.

The only anchor source in the code is `_two_way_anchors`, which pairs an outcome
labelled `Over L` with one labelled `Under L` **in the same book**, requires their
booksum ≤ 1.15 (a genuine partition of one event), and reads
`P(>= L+1) = inv_over / (inv_over + inv_under)`.

A book that carries `3+ 4+ 5+` has no `Over`/`Under` label to pair, so the anchor
dictionary is empty and every rung returns `None`. That is the whole story — and
it is a fact about the feed, not about the function:

* **Feed-free control** — `test_a_synthetic_two_way_book_anchors` builds the real
  800063 shape (`3+ … 8+`) from a known distribution plus a known margin, adds an
  `Over 2.5 / Under 2.5` pair, and requires the distribution back to 1e-9. Without
  the pair, `None`.
* **Real-data control** — `test_a_complement_on_the_real_book_would_unblock_it`
  grafts that pair onto the **actual** 800063 book read from the sidecar. At level
  3 (a level the ladder carries) the anchor fires: `marginSource` becomes
  `ladder-anchored`, all six rungs become probabilities, and the deepest rung —
  refused one line earlier — returns a number. At a line *above* the ladder's top
  (`Over 9.5`, level 10, not carried) it still refuses.
* **Sensitivity** — the assertions were checked against mutations, and each of
  them fails as required: an `ladder_levels` that returns a distribution without a
  complement; a `ladder_fair` that tags a share `de-vig`; a card book that gains an
  `Over/Under` pair; a 166 book that gains a ladder; a ladder with two side words.

### What the numbers actually are (a worked example)

First `800063` book on the pinned feed — `3+ 1.23 · 4+ 1.57 · 5+ 2.23 · 6+ 3.50 ·
7+ 6.03 · 8+ 10.98` (Σ1/o = 2.4409):

| rung | `ladder_fair` q | `margin_source` | is it P(cards ≥ N)? |
|---|---|---|---|
| 3+ | 0.333062 | `ladder-cumulative` | **no** — a conditional share |
| 4+ | 0.391243 | `ladder-cumulative` | no |
| 5+ | 0.452477 | `ladder-cumulative` | no |
| 6+ | 0.526540 | `ladder-cumulative` | no |
| 7+ | 0.645503 | `ladder-cumulative` | no |
| 8+ | — (refused) | — | the anchor rung; share is 1.0 |

The marker that keeps this from being read as a probability is `margin_source`.
Only two values are ever emitted by this path:

* `ladder-cumulative` — the number is a share; **settlement may not read it**;
* `ladder-anchored` — the number is a probability; emitted **zero** times on this
  feed.

`candidates.market_fair` copies `fair["marginSource"]` straight onto the candidate
row as `margin_source`, and `candidates.build_fixture` drops the leg entirely when
the fair is `None` (`census["no_partner"] += 1`). So a card leg today is either a
`ladder-cumulative` share or an absent leg — never a number wearing a de-vig's
label. (The plan prose calls this marker `ratio-only`; the literal string the code
emits is `ladder-cumulative`. Same role, and the tests pin the literal.)

---

## 3. Corners (166): two-way, but never a ladder

Measured on the pinned feed: **136 books across 34 events, 272 outcomes, 7 lines.**

* Every 166 book is exactly **two outcomes** — `Over L` and `Under L` at the **same**
  `L`, with `L` in `total=` (6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5).
* Booksum per book: **1.054 – 1.094** — a real margin, comfortably under the 1.15
  ratio guard. `detect_ladder` therefore returns `partition` for all 136, and the
  existing two-way de-vig prices them exactly as it always did.
* `ladder_rungs` returns `None` for every 166 book: a ladder needs ≥ 2 rising rungs
  **in one book**, and a book here carries a single line. `ladder_fair` returns
  `None` for all 272 outcomes — not because the book is unusable (it is fine) but
  because there is no ladder to normalise.

It is also the anchor side of the same coin: `_two_way_anchors` finds one complement
per 166 book (136 of them). Those anchors have nothing to anchor, because the books
that need them (the card ladders) are a different market id and a different count.
The lookup is per book, so a corners pair can never fix a card ladder's scale even
at a numerically matching level.

**The structural rule behind "never a ladder"** — over the whole pinned feed, every
book that quotes both an `Over` and an `Under` has exactly **2 outcomes**: 12,174
two-way books, all single-line, zero exceptions; 47 market ids quote both sides and
**none of them is 800054 / 800063 / 800064 / 800065**. A two-way book in this feed is
a single-line partition by construction, and a ladder needs ≥ 2 rungs in one book.
That is why 166 cannot ladder — not a quirk of today's capture.
`test_no_over_under_book_in_the_feed_can_be_a_ladder` pins it.

---

## 4. What would unblock settlement

Two independent blockers stand between a card ladder and a settled card bet. Only
the first is this document's subject; both must be named so neither is mistaken for
the other.

**Blocker A — no absolute scale (the anchor).** `ladder_levels` accepts exactly one
kind of anchor: a partitioning two-way complement **in the same book** whose level
the ladder carries (`"kind": "two-way"`). Two ways it could be supplied:

1. **A two-way `3+ / not-3+` complement from the same book** — the feed starts
   quoting `Over 2.5 / Under 2.5` (match cards ≥ 3) alongside `3+ 4+ 5+ …`. The
   graft test shows this anchors the real book immediately, lifting the deepest-rung
   refusal and stamping `ladder-anchored` on every rung. Nothing in the engine needs
   to change.
2. **A model anchor** — a modelled `P(X ≥ n)` for the same count, used in place of
   the two-way pair. This does **not** exist today: `_two_way_anchors` is the only
   producer and it hard-codes `kind: "two-way"` from market prices. Adding a model
   anchor means adding a second anchor kind and a decision about what
   `margin_source` should then say (a model probability is not a market
   probability, and it would need its own label, not `ladder-anchored`). The
   independent-probability path does price cards from a Poisson λ
   (`oracle_indep_markets.price_card_market`, `1 - Σ pmf` for `k`), so the model
   number exists — what does not exist is an anchor that consumes it.

**Blocker B — no card count in any result source.** Even fully anchored, a card leg
cannot be graded: `claims.UNSETTELEABLE_FAMILIES = ("cards",)` gates the whole
family `UNSETTELEABLE_MARKET`, because no result reader carries a card count
(`settle_daily.FixtureResult` has `corners` and `shots_on_target` but no `cards`;
the captured gismo documents carry `corners` on 28 of 30 matches and no card key of
any kind). Anchoring the ladder fixes the *number*; it does not make the market
gradeable.

So: **anchoring is necessary, not sufficient.** Q8-A stays blocked, and the honest
sequencing is unchanged — ladder-aware de-vig and the anchor land first, so that the
day a card count appears the engine is not shipping a 2.29–3.35 booksum dressed up
as a probability.

---

## 5. Re-check

```powershell
# the claim, re-measured over the pinned feed and the committed replays
python -m pytest tools/oracle_engine/test_ladder_anchor_q8a.py -q

# the anchor's own arithmetic + the ladder de-vig, unchanged
python -m pytest tools/oracle_engine/test_ladder_anchor.py `
                 tools/oracle_engine/test_market_fair_ladder.py -q
```

Expected: **21 passed** (~10 s) and **26 passed** (~2 s), no network, no engine run.
If the pinned sidecar is absent the pinned half reports
`no pinned 2026-10-23 sidecar on disk: looked for .tmp/fixtures/sportybet_2026-10-23.json
and .tmp/fixtures/archive/sportybet_2026-10-23.json.gz (.tmp/ is gitignored, so this
half is local-only)` — the committed-replay half still runs.

### What a regression looks like

| symptom | what it means |
|---|---|
| `test_every_book_is_a_one_sided_plus_ladder` fails on a label assert | a card book grew an `Over`/`Under` leg — the feed can now anchor; re-measure this doc before trusting the zero |
| `…contributes_zero_anchors` fails | `ladder_levels` recovered a distribution **without** a complement, or the feed now has one. Both are settlement-relevant |
| `…mistaken_for_a_probability` fails | a share is being emitted under a label other than `ladder-cumulative` — a card leg could be read as `P(cards ≥ N)` |
| `test_no_over_under_book_in_the_feed_can_be_a_ladder` fails | the two-way books stopped being single-line, so 166's "never a ladder" reasoning no longer follows from the feed's shape |
| `test_the_pinned_feed_is_the_one_the_claim_was_measured_on` fails | the file at that path is a different capture. Re-measure; do not re-baseline the constants without a new document |

## 6. Limits

* The counts are a **2026-10-23** measurement. The shape assertions run on all three
  committed replays, so the *mechanism* is pinned across four feeds; the *counts* are
  pinned only for the 2026-10-23 capture, deliberately.
* `ladder_levels` is pinned as "anchors nothing here", not as "wrong". Its round trip
  (a known distribution recovered to 1e-9) and its refusals are covered by
  `test_ladder_anchor.py`; this document adds only the status of the live feed.
* Ids 800060–800062 (per-team cards) are absent from the pinned 2026-10-23 feed but
  present on the committed replays, where they are the same one-sided `N+` shape with
  the team name in the label (`Rwanda 3+`). They are not in the pinned count table
  because this capture does not contain them — not because they behave differently.
* `margin` on this path is a **booksum excess**, not a margin. The label
  `ladder-cumulative` exists to say so; never compare it to a two-way margin.
