# Corners / team-total coverage recovery — 2026-10-24

> **Superseded count, same day.** This page measures the **237**-type contract.
> Later on 2026-10-24 the vocabulary moved to **221** (review D3 retired the 20
> pre-split `shots_*` 4.5–13.5 names; task_0010 added
> `shots_{over,under}_{31_5,32_5}`), and the gate artefact now reads
> **21 named / 18 modelled / 21 gradeable / 18 shippable / 200 dead of 221**. The
> corners/team-total findings below are unaffected — none of them involve the
> shots families — but every "of 237" denominator here should be read as "of the
> contract as it stood when this was measured". Current numbers:
> `docs/PIPELINE_MAP.md` §3.

**Scope.** Recover the largest measurable coverage hole in
`tools/oracle_engine/market_map.py` **without growing the market contract**.
`contract/market_types.json` is generated from
`packages/engine/src/marketsV3/marketTypes.ts`; neither file was touched, and no
type name outside the existing 237 was invented. Every recovery below names a
contract word that was **already in the vocabulary and had no producer**.

**Where the numbers come from.** Every figure is measured, never estimated:

```powershell
python tools/build_market_census.py --date 2026-10-23 `
    --sidecar .tmp/fixtures/sportybet_2026-10-23.json `
    --out .tmp/market_census_2026-10-23_{before,after}.json
```

The pinned sidecar (`.tmp/fixtures/sportybet_2026-10-23.json`, 347 fixtures) was
walked twice: once on the pre-change map (`_before`) and once on this change
(`_after`). The "before" columns below are that first walk, not a memory of it —
`test_corners_coverage.py` re-derives them from the rule and pins both walks.

---

## 1. Audit — what the feed quotes, and whether the contract has a word for it

### a) ids 900300 / 900301 — Home / Away Team Total Corners (no branch at all)

Measured shapes: both books are plain `Over N.5` / `Under N.5` two-way books with
the line in `total=`, and **the team is in the market id, never in the desc**.

| id | market name | lines quoted | outcomes |
|---|---|---|---|
| 900300 | Home Team Total Corners | 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5 | 340 (170 instances) |
| 900301 | Away Team Total Corners | 0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5 | 330 (165 instances) |

Contract vocabulary that already existed (grep of `contract/market_types.json`):

```
corners_home_over_1_5 … corners_home_over_6_5   (6 types, side=home, bucket=physical)
corners_away_over_1_5 … corners_away_over_6_5   (6 types, side=away, bucket=physical)
```

**No** `corners_{home,away}_under_*` word exists at any line. So the contract can
carry the Over side of both books at 1.5-6.5 — 298 of the 670 outcomes — and the
Under side is a vocabulary gap, not a mapping gap.

Settlement already grades these words
(`tools/settlement/test_seven_slips.py::test_team_corner_lines_grade_on_that_teams_count`),
which is why mapping them cannot create an ungradeable leg.

### b) `_TEAM_LINES = (0.5, 1.5)` — team total goals, ids 19 / 20

| id | market name | lines quoted | outcomes | refused by the line set |
|---|---|---|---|---|
| 19 | Home O/U | 0.5, 1.5, 2.5, 3.5, 4.5, 5.5 | 1,464 | 574 |
| 20 | Away O/U | 0.5, 1.5, 2.5, 3.5, 4.5 | 1,392 | 474 |

Contract vocabulary already existing:

```
team_{home,away}_over{05,15,25,35}     (8 types)
team_{home,away}_under{05,15}          (4 types)  <- NO under25 / under35
```

So 2.5 / 3.5 can be named on the **Over** side (494 outcomes); Under 2.5 / 3.5
(494 outcomes) and both sides at 4.5 / 5.5 (60 outcomes) have no word and stay
refused.

### c) corners (id 166) — `_CORNER_LINES = 7.5-11.5`

| specifier | outcomes | contract word? |
|---|---|---|
| 6.5 | 6 (3 Over / 3 Under) | `corners_over_6_5` **yes** · `corners_under_6_5` no |
| 7.5-11.5 | 250 | both sides yes (already mapped) |
| 12.5 | 16 (8 Over / 8 Under) | `corners_over_12_5` **yes** · `corners_under_12_5` no |

The old range was the contract's **Under** set; the Over set is wider on both
ends. 11 Over outcomes were refused while a word for them existed.

---

## 2. What changed (inside the existing contract only)

| file | change |
|---|---|
| `tools/oracle_engine/market_map.py` | new `_team_corners()` branch + `_TEAM_CORNER_IDS` / `_TEAM_CORNER_LINES` for 900300 / 900301; `_TEAM_LINES` 0.5-1.5 → 0.5-3.5; `_CORNER_LINES` 7.5-11.5 → 5.5-12.5 |
| `tools/oracle_engine/test_market_map.py` | one pin moved from a now-mapped shape to the still-refused Under of the same line; 8 hand-picked mapped shapes added |
| `tools/oracle_engine/test_corners_coverage.py` | **new** — pins for all three holes, the residual refusal list, the claims invariant, both named-count deltas |
| `docs/evidence/CORNERS_COVERAGE_2026-10-24.md` | this document |

Three design points worth the reader's attention:

* **One corner line tuple, not two.** `_totals` already refuses a line whose
  *type* is missing with the same `total=<line>` string, so a single tuple
  spanning the union (5.5-12.5) cannot make an unworded Under available — and a
  second tuple could disagree with the first.
* **`corners_over_5_5` is admitted although this slate does not quote it**
  (measured: zero outcomes here and on both golden sidecars). The alternative is
  a refusal whose reason says "no contract type" about a type that exists, which
  is exactly the defect class this module exists to prevent.
* **Team-corner Under is refused by name.** `corners_*_under_*` does not exist at
  any line, so the reason is `no_contract_type:<id>:under_team_corners` — the
  missing word is the *side*, and it must not look like a missing *line*.

---

## 3. Before / after (pinned 2026-10-23 slate, 244,729 outcomes)

| metric | before | after | delta |
|---|---|---|---|
| outcomes walked | 244,729 | 244,729 | 0 |
| **named** | **20,390 (8.3 %)** | **21,193 (8.7 %)** | **+803** |
| unnamed | 224,339 | 223,536 | −803 |
| named types | 162 | 180 | +18 |
| modelled types | 97 | 103 | +6 |
| gradeable types | 157 | 175 | +18 |
| **shippable types** | **92 / 237** | **98 / 237** | **+6** |
| dead types | 75 / 237 | 57 / 237 | −18 |
| unmodelled named types | 65 | 77 | +12 |
| ungradeable named types | 5 | 5 | 0 |
| alias collisions | 4 | 4 | 0 |
| parity violations (`notModelled` / `notGradeable`) | none | none | 0 |

The +803 is fully accounted for by the five ids the change touches, so no other
id's behaviour moved:

| id | outcomes | named before | named after | recovered | what recovered it |
|---|---|---|---|---|---|
| 900300 | 340 | 0 | 139 | **+139** | new branch, Over 1.5-6.5 |
| 900301 | 330 | 0 | 159 | **+159** | new branch, Over 1.5-6.5 |
| 19 | 1,464 | 890 | 1,153 | **+263** | `_TEAM_LINES` +2.5 / +3.5 (Over) |
| 20 | 1,392 | 918 | 1,149 | **+231** | `_TEAM_LINES` +2.5 / +3.5 (Over) |
| 166 | 272 | 250 | 261 | **+11** | `_CORNER_LINES` +6.5 / +12.5 (Over) |
| **total** | 3,798 | 2,058 | 2,861 | **+803** | |

By hole: **a) 298** (139 + 159), **b) 494** (263 + 231), **c) 11** — 803.

Golden sidecars (both, identical): 1,822 watched outcomes, 1,062 named → 1,417
named = **+355**, same five rows.

**Shippable +6, not +4.** Four of the six are
`team_{home,away}_over{25,35}`. The other two are `corners_over_6_5` and
`corners_over_12_5`: they already carried a claim and a grader, but no outcome
could reach them, so the census counted them *dead*. Naming them moves them
straight to shippable. `claims.py` was **not edited**: all six words were already
in its table.


---

## 4. What remains blocked by the contract — exact list

937 outcomes across these five ids stay refused, each with a named reason. Every
row below is a **contract** gap: the word does not exist in
`contract/market_types.json`, so adding it is a vocabulary change owned by
`marketTypes.ts`, not a mapping change.

| id | market | shape | outcomes | reason string | missing word |
|---|---|---|---|---|---|
| 900300 | Home Team Total Corners | Under at 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5 | 170 | `no_contract_type:900300:under_team_corners` | `corners_home_under_*` (no line at all) |
| 900301 | Away Team Total Corners | Under at 0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5 | 165 | `no_contract_type:900301:under_team_corners` | `corners_away_under_*` (no line at all) |
| 900300 | Home Team Total Corners | Over 7.5 (19), 8.5 (7), 9.5 (2), 10.5 (1), 11.5 (1), 12.5 (1) | 31 | `no_contract_type:900300:total=<line>` | `corners_home_over_{7_5..12_5}` |
| 900301 | Away Team Total Corners | Over 0.5 (1), 7.5 (4), 8.5 (1) | 6 | `no_contract_type:900301:total=<line>` | `corners_away_over_0_5` / `_7_5` / `_8_5` |
| 19 | Home O/U | Under 2.5 (197), Under 3.5 (66) | 263 | `no_contract_type:19:total=<line>` | `team_home_under25`, `team_home_under35` |
| 20 | Away O/U | Under 2.5 (184), Under 3.5 (47) | 231 | `no_contract_type:20:total=<line>` | `team_away_under25`, `team_away_under35` |
| 19 | Home O/U | 4.5 Over (23) + Under (23), 5.5 Over (1) + Under (1) | 48 | `no_contract_type:19:total=<line>` | `team_home_over45` / `under45` / `over55` / `under55` |
| 20 | Away O/U | 4.5 Over (6) + Under (6) | 12 | `no_contract_type:20:total=<line>` | `team_away_over45` / `under45` |
| 166 | Corners O/U | Under 6.5 (3), Under 12.5 (8) | 11 | `no_contract_type:166:total=<line>` | `corners_under_6_5`, `corners_under_12_5` |
| | | | **937** | | |

Totals by word gap: team-corner Under **335**, team-corner Over outside 1.5-6.5
**37**, team-total Under 2.5/3.5 **494**, team-total 4.5/5.5 **60**, corner Under
6.5/12.5 **11**.

The team-total Under 2.5 / 3.5 block is the single largest remaining word gap
behind this family (494 outcomes) and it is **not** a mapping decision: the
widening admitted the line, and the Over side of it now names
`team_*_over25/35`; the Under side needs `team_*_under25/35` to exist in the
contract (and, for shipping, a `claims.py` line whose `underLeg` semantics are
right). That is a `marketTypes.ts` change, not this one.

**`claims.py` invariant (task rule 3).** `claims.py` was not modified. It refuses
exactly what it refused before; the checks are
`test_the_corner_words_this_change_adds_are_still_refused_a_claim` (all 12
team-corner words remain `unknown_market_type`) and
`test_team_total_under_25_and_35_keep_the_exact_refusal_they_had` (the Under legs
keep the byte-identical `no_contract_type:<id>:total=<line>` string they had when
the line set, not the vocabulary, was doing the refusing).


---

## 5. Blast radius — no shipped leg and no existing mapping moved

* **Existing types keep their prices.** `candidates.catalogue_for` (the only place
  the map's output becomes a price the shipped pipeline can see) was recomputed on
  all 347 fixtures with the old and with the new line/id sets:

  ```
  catalogue types (union)   160  ->  178      (18 added)
  prices LOST                 0
  prices CHANGED              0
  added: corners_{home,away}_over_{1_5..6_5} (12), corners_over_6_5,
         corners_over_12_5, team_{home,away}_over{25,35} (4)
  ```

  Additive: no pre-existing type gained a competing id, so `winning_id` and the
  catalogue's own price for every existing type are unchanged. The candidate pool
  itself is built from the analysis layer's entries (`candidates.py:678`), which
  never discovers markets through `market_map`, so the selectable set is
  untouched — only the traceability catalogue grows.
* **Injectivity holds with the new ids present.** Both golden sidecars already
  contain ids 900300 / 900301 / 166 / 19 / 20, and
  `test_market_map.py::test_injective_one_bet_per_type_except_documented_dnb_duplicate`
  passes over all 94,421 outcome instances — one (id, line, side) per type, the
  only cross-id sharing still being Draw No Bet.
* **Contract untouched.** `contract/market_types.json` and `packages/engine/**`
  were not edited; `run.py`, `SOURCE_MANIFEST.md`, `claims.py` and
  `contract/market_gates.json` were not edited either.

---

## 6. Verification

```powershell
python -m pytest tools/oracle_engine/test_market_map.py `
    tools/oracle_engine/test_corners_coverage.py tools/oracle_engine/test_claims.py -q
# 405 passed in 9.61s
```

The pinned-slate pin runs on a machine that has the sidecar (it does not skip):

```
tools/oracle_engine/test_corners_coverage.py::test_the_named_count_moved_by_exactly_803_on_the_pinned_slate PASSED
```

`--check-gates` still passes, and the reason matters:

```powershell
python tools/build_market_census.py --check-gates contract/market_gates.json
# gates: contract/market_gates.json is fresh -- 21 named / 18 modelled /
# 21 gradeable / 18 shippable / 216 dead of 237 contract types   (exit 0)
```

The gate artefact is folded from the **committed sample**
(`tools/oracle_engine/fixtures/market_census_sample.json`, 24 rows), which carries
none of the five ids this change touches — so it is fresh by construction, not
stale-but-lucky. Nothing was regenerated here.

### Artefacts whose EVIDENCE text is now stale (not regenerated in this task)

| artefact | what is stale | owner action |
|---|---|---|
| `tools/oracle_engine/dead_type_dispositions.json` | 18 of its entries (`corners_home_*`, `corners_away_*`, `corners_over_6_5`/`_12_5`, `team_*_over25/35`) are no longer dead: `count` 75 → 57, `recoverableCount` falls by 18 | regenerate with `tools/build_dead_type_dispositions.py` against a fresh census. Its own test compares the file with `.tmp/market_census_2026-10-23_postfix.json`, which this change did not touch, so nothing is red today |
| `docs/evidence/DEAD_TYPES_2026-10-24.md` | quotes named 20,390 / dead 75 | update the headline to 21,193 / 57 when that document is next touched |
| `tools/build_dead_type_dispositions.py` `RULES` evidence strings | "`_TEAM_LINES` is (0.5, 1.5)", "`_CORNER_LINES` admits 7.5-11.5", "900300 … every one unmapped" now describe the old map | rewrite the five family strings (`corners_home`, `corners_away`, `corners_over`, `corners_under`, `team_home`, `team_away`) when the artefact is regenerated |
| `.tmp/market_census_2026-10-23.json` / `_postfix.json` | pre-change walks (20,390 named) | re-run the census before quoting a coverage number again |

---

## 7. Reproduce

```powershell
# census
python tools/build_market_census.py --date 2026-10-23 `
    --sidecar .tmp/fixtures/sportybet_2026-10-23.json `
    --out .tmp/market_census_2026-10-23_after.json

# tests
python -m pytest tools/oracle_engine/test_market_map.py `
    tools/oracle_engine/test_corners_coverage.py tools/oracle_engine/test_claims.py -q

# gate artefact freshness (must stay exit 0; do NOT regenerate here)
python tools/build_market_census.py --check-gates contract/market_gates.json
```

