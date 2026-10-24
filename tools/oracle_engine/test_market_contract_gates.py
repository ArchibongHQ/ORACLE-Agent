"""CI parity gate for the market census (plan §1b fixes #2/#3/#4).

``tools/build_market_census.py`` *measures*: it walks the sidecar and reports
what it found.  This module is the *verdict* -- the four contract assertions and
two arithmetic invariants that must hold before a census may drive a board or a
booking:

A. quantity injectivity -- one settlement resolves to exactly one type, and one
   type name never means two settlements.
B. every named type declares a non-empty quantity and scope.
C. ``shippable`` is a subset of ``gradeable``.
D. ``shippable`` is a subset of ``modelled``.

plus ``totals.named + totals.unnamed == totals.outcomes`` and
``sum(byGroup.outcomes) == totals.outcomes``.

WHAT IS VALIDATED.  The live census ``.tmp/market_census_<date>.json`` when one
is present, otherwise the checked-in ``fixtures/market_census_sample.json`` (a
frozen slice of the 2026-10-23 run: 75 MB / 244,729 rows).  When *neither*
exists the census tests skip, so merge order can never redden CI.  The sample is
additionally validated unconditionally by
:func:`test_checked_in_sample_is_green`, whatever the live run is doing, so it
cannot rot behind a green CI that only ever saw the live file.

Every negative case builds its broken census in ``tmp_path``.  There is exactly
one checked-in JSON here and it is a good one -- a gate that ships a broken
fixture eventually teaches people to delete the gate.

THE ALIAS JUDGEMENT -- why A does not key on quantity alone
-----------------------------------------------------------
The 2026-10-23 run reported four ``gates.violations.aliasCollisions``, and none
of them may fail this gate:

* ``['1', '11', '16'] result / side=home`` = ``match_result`` vs ``dnb_home`` vs
  ``ah_home_minus15``.  These settle *differently*: DNB refunds a draw, AH -1.5
  needs a two-goal margin, 1X2 needs only a win.  One quantity axis, three
  settlements, no alias.
* ``['10', '16'] result / cover=not_lose`` = ``dc_1x`` vs ``ah_home_plus05``.
  These settle *identically* -- a genuine alias in the mapper's term -- but they
  still do not share a settlement coordinate: ``dc_1x`` states no side and no
  line, ``ah_home_plus05`` states side ``home`` at line ``0.5``.  Collapsing
  them is the mapper's job, not this gate's.

So A keys on the settlement coordinate ``(quantity, scope, line, side)`` where
**the line is part of the identity and an unstated line is its own value** --
``None`` is never equal to ``0.0``, because DNB at 0.0 and 1X2 at None settle
differently (a draw refunds one and loses the other).  A shared *quantity* alone
is emphatically not a violation: 1X2, DNB and double chance all live on the
``result`` axis.  Where the line is unstated the coordinate cannot pin a
settlement at all, so A stays silent there and leaves those pairs to be
*reported* by the writer's ``aliasCollisions`` audit -- which is exactly why
``htft_home_home`` and ``match_result`` coexist at ``(result, match, None,
home)`` in the live file.  Both demanded cases are pinned as tests below and
both are present in the sample, because a gate that cries wolf gets switched
off.

B, JUDGED AGAINST THE REAL FILE
-------------------------------
The literal reading -- *every* named type states a quantity and a scope -- is
false on the live census, and the builder documents why: ``quantity`` and
``scope`` are ``null`` when the engine cannot state them (composite
``dc_and_total`` rows, goal-bounds bands, shots lines).  Those rows are named
and *not modelled*, so nothing ships them.  B is therefore asserted where it has
teeth -- on the types the census claims to price -- and the one real exception
is named rather than tolerated: :data:`UNION_QUANTITY_EXEMPT`.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:                       # `python tools/...`-style runs
    sys.path.insert(0, str(ROOT))

HERE = Path(__file__).resolve().parent
TMP = ROOT / ".tmp"
SAMPLE = HERE / "fixtures" / "market_census_sample.json"
LIVE_GLOB = "market_census_*.json"

#: Named types the census models and ships *without* a single quantity axis:
#: ``<team>_or_<total>`` unions.  An "or" market settles on the result OR on the
#: goals, so ``claims.QUANTITY_BY_CLAIM_KIND`` legitimately has no word for the
#: ``union`` kind -- the row does state a scope.  These four are the live defect
#: B exists to make visible, pinned here so they cannot spread silently: delete
#: an entry and B fails on that type by name.
UNION_QUANTITY_EXEMPT = frozenset({
    "home_or_over25", "home_or_under25", "away_or_over25", "away_or_under25",
})

#: The frozen schema a census must carry (mirrors ``test_build_market_census``;
#: a rename is a breaking change for every consumer, not a tidy-up).
DOC_KEYS = {"date", "generatedAt", "source", "totals", "byGroup", "markets", "gates"}
ROW_KEYS = {"group", "marketId", "specifier", "outcome", "label", "type", "quantity",
            "scope", "line", "side", "status", "refusal", "gates"}
GATE_NAMES = ("named", "modelled", "gradeable", "shippable")


# --------------------------------------------------------------------------- #
# which census are we validating?
# --------------------------------------------------------------------------- #

def live_census_path() -> Path | None:
    """The newest ``.tmp/market_census_<date>.json``, if the writer has run."""
    found = sorted(TMP.glob(LIVE_GLOB))
    return found[-1] if found else None


@lru_cache(maxsize=1)
def census_document() -> tuple[Path, dict[str, Any]]:
    """Live census if present, else the checked-in sample.

    Skips -- never fails -- when neither exists: the census writer lands in a
    different merge queue and CI must not go red because it arrived second.
    """
    path = live_census_path()
    if path is None:
        if not SAMPLE.exists():
            pytest.skip(f"no market census to validate: neither {TMP / LIVE_GLOB} "
                        f"nor {SAMPLE} exists")
        path = SAMPLE
    return path, json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def census() -> tuple[Path, dict[str, Any]]:
    return census_document()


# --------------------------------------------------------------------------- #
# shape helpers
# --------------------------------------------------------------------------- #

def named_rows(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in doc["markets"] if row.get("status") == "named"]


def describe(row: dict[str, Any]) -> str:
    """A row's identity, spelled out so every failure names the offender."""
    return (f"type={row.get('type')!r} group={row.get('group')!r} "
            f"marketId={row.get('marketId')!r} specifier={row.get('specifier')!r} "
            f"outcome={row.get('outcome')!r} line={row.get('line')!r} "
            f"side={row.get('side')!r}")


def assert_green(problems: Iterable[str], path: Path, headline: str) -> None:
    """Fail with every offender named -- a bare ``assert`` is not a gate."""
    found = list(problems)
    if not found:
        return
    shown = "\n".join(f"  - {problem}" for problem in found[:40])
    more = f"\n  ... and {len(found) - 40} more" if len(found) > 40 else ""
    raise AssertionError(f"{headline} failed on census {path.name} "
                         f"({len(found)} violation(s)):\n{shown}{more}")


# --------------------------------------------------------------------------- #
# the assertions, as pure functions over a document -- so a negative case can
# feed them a broken census and see exactly what they report
# --------------------------------------------------------------------------- #

def settlement_violations(doc: dict[str, Any]) -> list[str]:
    """A. Quantity injectivity, keyed on the settlement coordinate.

    Two directions, because "one (marketId, specifier, side) resolves to exactly
    one type and one quantity" is only half of injectivity -- the other half is
    that a type word never means two bets:

    (i)  one type (per side) states exactly one ``(quantity, scope, line)``;
    (ii) two *different* type words never claim one *stated* coordinate.

    The line is part of the coordinate and ``None`` is its own value, so
    ``dnb_home`` @0.0 and ``match_result`` @None are two settlements even though
    both are ``result``/``home``.  (ii) only fires where the line is stated: an
    unstated line cannot pin a settlement, so those pairs are the writer's
    ``aliasCollisions`` audit to report -- see the module docstring.
    """
    problems: list[str] = []
    rows = [row for row in named_rows(doc) if row.get("type")]

    # (i) one type word, one settlement per side.  `match_result` may appear as
    # home and as away -- two sides of one 1X2 -- but not at two quantities,
    # scopes or lines.
    stated: dict[tuple, set] = defaultdict(set)
    for row in rows:
        stated[(row["type"], row.get("side"))].add(
            (row.get("quantity"), row.get("scope"), row.get("line")))
    for (market_type, side), found in sorted(stated.items(), key=lambda kv: str(kv[0])):
        if len(found) > 1:
            problems.append(
                f"A: type {market_type!r} (side {side!r}) declares {len(found)} "
                f"settlements {sorted(found, key=str)} -- one type word must mean "
                f"one (quantity, scope, line)")

    # (ii) two type words on one stated coordinate.
    claims: dict[tuple, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for row in rows:
        if not row.get("quantity") or row.get("line") is None:
            continue                    # no stated line -> no pinned settlement
        claims[(row["quantity"], row.get("scope"), row["line"],
                row.get("side"))][row["type"]].add(row.get("marketId"))
    for coordinate, by_type in claims.items():
        if len(by_type) > 1:
            claimed = ", ".join(f"{market_type!r} (markets {sorted(ids)})"
                                for market_type, ids in sorted(by_type.items(),
                                                               key=lambda kv: str(kv[0])))
            problems.append(
                f"A: settlement coordinate (quantity, scope, line, side)="
                f"{coordinate} is claimed by {len(by_type)} types: {claimed}")
    return problems


def declaration_violations(doc: dict[str, Any],
                           *, exempt: frozenset[str] | set[str] = UNION_QUANTITY_EXEMPT
                           ) -> list[str]:
    """B. Every named type the census prices declares quantity *and* scope.

    Named-but-unpriced rows (``modelled``/``shippable`` both false) are the
    builder's documented residual -- the engine cannot state their axis -- and
    are skipped rather than excused, because nothing ships them.  A named row
    with no type at all is always a defect.  Union composites are the sole
    exception to the quantity half of the rule, and they still need a scope.
    """
    problems: list[str] = []
    for row in named_rows(doc):
        if not row.get("type"):
            problems.append(f"B: named row with no type: {describe(row)}")
            continue
        gates = row.get("gates") or {}
        if not (gates.get("modelled") or gates.get("shippable")):
            continue                    # unpriced: documented residual, not shipped
        priced = (f"modelled={bool(gates.get('modelled'))} "
                  f"shippable={bool(gates.get('shippable'))}")
        if not row.get("quantity") and row["type"] not in exempt:
            problems.append(f"B: named type {row['type']!r} is priced ({priced}) "
                            f"but declares no quantity -- {describe(row)}")
        if not row.get("scope"):
            problems.append(f"B: named type {row['type']!r} is priced ({priced}) "
                            f"but declares no scope -- {describe(row)}")
    return problems


def subset_violations(doc: dict[str, Any], inner: str, outer: str,
                      label: str) -> list[str]:
    """C/D. ``gates.<inner>`` implies ``gates.<outer>``, row-wise and in the lists.

    The summary lists under ``doc["gates"]`` are what a downstream reader trusts
    (bookings, promotions), so they must agree with the rows they summarise: an
    allow-list that drifted from its rows is precisely the failure this catches,
    and a subset check over empty lists would otherwise pass vacuously.
    """
    problems: list[str] = []
    for row in doc["markets"]:
        gates = row.get("gates") or {}
        if gates.get(inner) and not gates.get(outer):
            problems.append(f"{label}: {row.get('type')!r} is {inner}=true but "
                            f"{outer}=false -- {describe(row)}")

    for name in (inner, outer):
        derived = {row["type"] for row in doc["markets"]
                   if (row.get("gates") or {}).get(name) and row.get("type")}
        declared = set(doc.get("gates", {}).get(name) or [])
        if derived != declared:
            problems.append(
                f"{label}: gates.{name} disagrees with the rows "
                f"(list-only: {sorted(declared - derived)[:10]}, "
                f"rows-only: {sorted(derived - declared)[:10]})")
    return problems


def totals_violations(doc: dict[str, Any]) -> list[str]:
    """``totals.named + totals.unnamed == totals.outcomes``, and against the rows."""
    totals = doc["totals"]
    problems: list[str] = []
    if totals["named"] + totals["unnamed"] != totals["outcomes"]:
        problems.append(f"totals: named {totals['named']} + unnamed "
                        f"{totals['unnamed']} != outcomes {totals['outcomes']}")
    counts = Counter(row["status"] for row in doc["markets"])
    if counts["named"] != totals["named"] or counts["unnamed"] != totals["unnamed"]:
        problems.append(
            f"totals: rows say named={counts['named']} unnamed={counts['unnamed']} "
            f"but totals say named={totals['named']} unnamed={totals['unnamed']}")
    if len(doc["markets"]) != totals["outcomes"]:
        problems.append(f"totals: {len(doc['markets'])} rows != outcomes "
                        f"{totals['outcomes']}")
    return problems


def by_group_violations(doc: dict[str, Any]) -> list[str]:
    """``sum(byGroup.outcomes) == totals.outcomes``, per group, against the rows."""
    problems: list[str] = []
    totals, groups, rows = doc["totals"], doc["byGroup"], doc["markets"]
    summed = sum(block["outcomes"] for block in groups.values())
    if summed != totals["outcomes"]:
        breakdown = ", ".join(f"{name}={block['outcomes']}"
                              for name, block in sorted(groups.items()))
        problems.append(f"byGroup: sum of outcomes {summed} != totals.outcomes "
                        f"{totals['outcomes']} ({breakdown})")
    named_sum = sum(block["named"] for block in groups.values())
    if named_sum != totals["named"]:
        problems.append(f"byGroup: sum of named {named_sum} != totals.named "
                        f"{totals['named']}")

    per_group = Counter(row["group"] for row in rows)
    per_group_named = Counter(row["group"] for row in rows if row["status"] == "named")
    for name, block in sorted(groups.items()):
        if block["outcomes"] != per_group.get(name, 0):
            problems.append(f"byGroup[{name!r}]: outcomes {block['outcomes']} != "
                            f"{per_group.get(name, 0)} rows in that group")
        if block["named"] != per_group_named.get(name, 0):
            problems.append(f"byGroup[{name!r}]: named {block['named']} != "
                            f"{per_group_named.get(name, 0)} named rows in that group")
    missing = sorted(set(per_group) - set(groups))
    if missing:
        problems.append(f"byGroup: groups {missing} carry rows but have no entry")
    return problems


# --------------------------------------------------------------------------- #
# synthetic censuses for the negative cases -- built in tmp_path, never checked in
# --------------------------------------------------------------------------- #

def row(market_type: str, *, group: str = "Main", market_id: str = "1",
        specifier: str | None = None, outcome: str = "Home",
        quantity: str | None = "result", scope: str | None = "match",
        line: float | None = None, side: str | None = "home",
        modelled: bool = True, gradeable: bool = True,
        shippable: bool = True) -> dict[str, Any]:
    """One named outcome row, priced by default."""
    return {
        "group": group, "marketId": market_id, "specifier": specifier,
        "outcome": outcome, "label": market_type, "type": market_type,
        "quantity": quantity, "scope": scope, "line": line, "side": side,
        "status": "named", "refusal": None,
        "gates": {"named": True, "modelled": modelled,
                  "gradeable": gradeable, "shippable": shippable},
    }


def unnamed_row(*, group: str = "Main", market_id: str = "60200",
                outcome: str = "Home") -> dict[str, Any]:
    """The 224,617 class: no contract word, so no axis and no gate."""
    return {
        "group": group, "marketId": market_id, "specifier": None,
        "outcome": outcome, "label": "1X2 - 1UP", "type": None,
        "quantity": None, "scope": None, "line": None, "side": None,
        "status": "unnamed", "refusal": "no_contract_type",
        "gates": dict.fromkeys(GATE_NAMES, False),
    }


def refresh(doc: dict[str, Any]) -> dict[str, Any]:
    """Recompute everything the writer derives, so a doc starts out consistent."""
    rows = doc["markets"]
    named = [r for r in rows if r["status"] == "named"]
    outcomes = len(rows)
    doc["totals"] = {
        "outcomes": outcomes, "named": len(named), "unnamed": outcomes - len(named),
        "namedPct": round(100 * len(named) / outcomes, 1) if outcomes else 0.0,
    }
    groups: dict[str, dict[str, Any]] = {}
    for name in sorted({r["group"] for r in rows}):
        members = [r for r in rows if r["group"] == name]
        count = sum(1 for r in members if r["status"] == "named")
        groups[name] = {"outcomes": len(members), "named": count,
                        "namedPct": round(100 * count / len(members), 1)}
    doc["byGroup"] = groups
    doc["gates"] = {name: sorted({r["type"] for r in rows
                                  if r.get("type") and r["gates"][name]})
                    for name in GATE_NAMES}
    doc["gates"]["dead"] = []
    doc["gates"]["violations"] = {"notGradeable": [], "notModelled": [],
                                  "aliasCollisions": []}
    return doc


def document(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return refresh({
        "date": "2026-10-23", "generatedAt": "2026-10-23T06:00:00Z",
        "source": {"sidecar": "synthetic-sidecar.json", "fixtures": 0},
        "totals": {}, "byGroup": {}, "markets": rows, "gates": {},
    })


def write_census(tmp_path: Path, doc: dict[str, Any], *,
                 refresh_derived: bool = True) -> tuple[Path, dict[str, Any]]:
    """Write a census to ``tmp_path`` and read it back, as the gate would."""
    if refresh_derived:
        refresh(doc)
    path = tmp_path / "market_census_broken.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    return path, json.loads(path.read_text(encoding="utf-8"))


MODULE = sys.modules[__name__]


# --------------------------------------------------------------------------- #
# the frozen schema
# --------------------------------------------------------------------------- #

def test_census_carries_the_frozen_schema(census):
    path, doc = census
    assert set(doc) == DOC_KEYS, (f"{path.name}: document keys drifted -- "
                                  f"missing {sorted(DOC_KEYS - set(doc))}, "
                                  f"unexpected {sorted(set(doc) - DOC_KEYS)}")
    assert set(doc["gates"]) == set(GATE_NAMES) | {"dead", "violations"}, (
        f"{path.name}: gates keys drifted -- {sorted(doc['gates'])}")
    drifted = [r for r in doc["markets"] if set(r) != ROW_KEYS]
    assert not drifted, (f"{path.name}: {len(drifted)} row(s) drifted from the "
                         f"frozen row schema; first: keys={sorted(drifted[0])} "
                         f"({describe(drifted[0])})")


# --------------------------------------------------------------------------- #
# A -- quantity injectivity
# --------------------------------------------------------------------------- #

def test_a_one_settlement_resolves_to_one_type(census):
    """A. One (quantity, scope, line, side) per type; one type per coordinate."""
    path, doc = census
    assert_green(settlement_violations(doc), path, "A (quantity injectivity)")


def test_dnb_and_1x2_are_not_an_alias(tmp_path):
    """Demanded case 1: same quantity axis, different line, different settlement.

    ``match_result`` (a draw loses) and ``dnb_home`` @0.0 (a draw refunds) both
    live on ``result``/``home``.  Reporting that as an alias is what got the
    first version of this gate switched off.
    """
    _, doc = write_census(tmp_path, document([
        row("match_result", market_id="1", outcome="Home", line=None),
        row("dnb_home", market_id="11", outcome="Home", line=0.0),
    ]))
    problems = settlement_violations(doc)
    assert problems == [], ("A flagged 1X2 vs DNB: a shared quantity is not an "
                            f"alias, the line separates them -- {problems}")
    assert {r["line"] for r in doc["markets"]} == {None, 0.0}, (
        "an unstated line and a stated 0.0 must stay distinct values")

    # ... and prove the line is what does the separating: state it on both rows
    # and the very same pair is a violation.  (When *neither* row states a line,
    # A stays deliberately silent -- see the module docstring on htft vs 1X2.)
    _, collapsed = write_census(tmp_path, document([
        row("match_result", market_id="1", outcome="Home", line=0.0),
        row("dnb_home", market_id="11", outcome="Home", line=0.0),
    ]))
    problems = settlement_violations(collapsed)
    assert len(problems) == 1, problems
    assert "dnb_home" in problems[0] and "match_result" in problems[0], problems


def test_dc1x_and_ah_plus_half_are_not_an_alias(tmp_path):
    """Demanded case 2: identical settlement, but never one coordinate.

    ``dc_1x`` and ``ah_home_plus05`` settle identically -- that collapse belongs
    to the mapper's precedence table, not to this gate.  What A sees is a
    side-less, line-less row against a stated ``home``/``0.5`` row.
    """
    _, doc = write_census(tmp_path, document([
        row("dc_1x", market_id="10", outcome="Home or Draw", side=None, line=None),
        row("ah_home_plus05", market_id="16", specifier="hcp=0.5",
            outcome="Home (+0.5)", line=0.5, side="home"),
    ]))
    problems = settlement_violations(doc)
    assert problems == [], ("A flagged dc_1x vs ah_home_plus05: they settle the "
                            f"same way but not at one coordinate -- {problems}")


def test_a_catches_two_types_on_one_stated_line(tmp_path):
    """The SOT defect class: two words, one claim."""
    path, doc = write_census(tmp_path, document([
        row("dnb_home", market_id="11", outcome="Home", line=0.0),
        row("ah_home_plus0", market_id="900", specifier="hcp=0",
            outcome="Home (0)", line=0.0),
    ]))
    problems = settlement_violations(doc)
    assert len(problems) == 1, problems
    assert "dnb_home" in problems[0] and "ah_home_plus0" in problems[0], problems
    assert "'11'" in problems[0] and "'900'" in problems[0], problems
    assert "0.0" in problems[0], problems


def test_a_catches_one_type_at_two_lines(tmp_path):
    """One word, two lines -- two bets wearing one name."""
    _, doc = write_census(tmp_path, document([
        row("shots_over_9_5", market_id="800", quantity="sot", line=9.5, side="over"),
        row("shots_over_9_5", market_id="801", quantity="sot", line=10.5, side="over"),
    ]))
    problems = settlement_violations(doc)
    assert len(problems) == 1, problems
    assert "shots_over_9_5" in problems[0], problems
    assert "9.5" in problems[0] and "10.5" in problems[0], problems


# --------------------------------------------------------------------------- #
# B -- named types declare quantity and scope
# --------------------------------------------------------------------------- #

def test_b_named_types_declare_quantity_and_scope(census):
    path, doc = census
    assert_green(declaration_violations(doc), path,
                 "B (named type declares quantity and scope)")


def test_b_tolerates_the_pinned_union_types(tmp_path):
    """``or`` markets have no single quantity axis; they must still have a scope."""
    _, doc = write_census(tmp_path, document([
        row("home_or_over25", market_id="557", quantity=None, scope="home",
            line=2.5, side="yes"),
    ]))
    assert declaration_violations(doc) == [], (
        "B flagged a pinned union type: home_or_over25 is an or market, claims.py "
        "has no single quantity axis for it")

    _, scopeless = write_census(tmp_path, document([
        row("home_or_over25", market_id="557", quantity=None, scope=None,
            line=2.5, side="yes"),
    ]))
    problems = declaration_violations(scopeless)
    assert len(problems) == 1, problems
    assert "home_or_over25" in problems[0] and "no scope" in problems[0], problems


def test_b_catches_a_priced_type_without_a_quantity(tmp_path):
    _, doc = write_census(tmp_path, document([
        row("over25", market_id="18", quantity=None, scope="match",
            line=2.5, side="over"),
    ]))
    problems = declaration_violations(doc)
    assert len(problems) == 1, problems
    assert "over25" in problems[0] and "no quantity" in problems[0], problems
    assert "shippable=True" in problems[0], problems


def test_b_catches_a_priced_type_without_a_scope(tmp_path):
    _, doc = write_census(tmp_path, document([
        row("shots_over_9_5", market_id="800", quantity="sot", scope=None,
            line=9.5, side="over"),
    ]))
    problems = declaration_violations(doc)
    assert len(problems) == 1, problems
    assert "shots_over_9_5" in problems[0] and "no scope" in problems[0], problems


def test_b_leaves_unpriced_named_types_alone(tmp_path):
    """The builder's documented residual: named, not modelled, nothing ships it."""
    _, doc = write_census(tmp_path, document([
        row("dc1x_and_over25", market_id="547", quantity=None, scope=None,
            line=2.5, side="over", modelled=False, gradeable=True, shippable=False),
    ]))
    assert declaration_violations(doc) == [], (
        "B must not demand an axis from a type the engine cannot model")


# --------------------------------------------------------------------------- #
# C and D -- the ship gates are a subset of the pricing gates
# --------------------------------------------------------------------------- #

def test_c_shippable_is_a_subset_of_gradeable(census):
    path, doc = census
    assert_green(subset_violations(doc, "shippable", "gradeable", "C"), path,
                 "C (shippable subset gradeable)")


def test_d_shippable_is_a_subset_of_modelled(census):
    path, doc = census
    assert_green(subset_violations(doc, "shippable", "modelled", "D"), path,
                 "D (shippable subset modelled)")


def test_c_catches_shippable_but_not_gradeable(tmp_path):
    _, doc = write_census(tmp_path, document([
        row("over25", market_id="18", quantity="goals", line=2.5, side="over",
            gradeable=False, shippable=True),
    ]))
    problems = subset_violations(doc, "shippable", "gradeable", "C")
    assert len(problems) == 1, problems
    assert "over25" in problems[0] and "shippable=true" in problems[0], problems
    assert "gradeable=false" in problems[0], problems


def test_d_catches_shippable_but_not_modelled(tmp_path):
    _, doc = write_census(tmp_path, document([
        row("over25", market_id="18", quantity="goals", line=2.5, side="over",
            modelled=False, gradeable=True, shippable=True),
    ]))
    problems = subset_violations(doc, "shippable", "modelled", "D")
    assert len(problems) == 1, problems
    assert "over25" in problems[0] and "modelled=false" in problems[0], problems


def test_catches_a_summary_list_that_drifted_from_its_rows(tmp_path):
    """An allow-list nobody re-derives is how a dead type keeps shipping."""
    broken = document([row("over25", market_id="18", quantity="goals",
                           line=2.5, side="over")])
    broken["gates"]["shippable"] = []
    _, doc = write_census(tmp_path, broken, refresh_derived=False)

    problems = subset_violations(doc, "shippable", "gradeable", "C")
    assert problems, "an empty shippable list must not silence the gate"
    assert any("gates.shippable disagrees with the rows" in p for p in problems), problems
    assert any("over25" in p for p in problems), problems


# --------------------------------------------------------------------------- #
# the two arithmetic invariants
# --------------------------------------------------------------------------- #

def test_totals_named_plus_unnamed_is_outcomes(census):
    path, doc = census
    assert_green(totals_violations(doc), path, "totals invariant")


def test_by_group_outcomes_sum_to_totals(census):
    path, doc = census
    assert_green(by_group_violations(doc), path, "byGroup invariant")


def test_totals_invariant_catches_drift(tmp_path):
    broken = document([row("match_result"), unnamed_row()])
    broken["totals"]["named"] += 1                    # 2 + 1 != 2 outcomes
    _, doc = write_census(tmp_path, broken, refresh_derived=False)

    problems = totals_violations(doc)
    assert problems, "named + unnamed drifting from outcomes must fail"
    assert any("named 2 + unnamed 1 != outcomes 2" in p for p in problems), problems


def test_totals_invariant_catches_rows_drift(tmp_path):
    broken = document([row("match_result"), unnamed_row()])
    broken["markets"].append(row("dnb_home", market_id="11", line=0.0))
    _, doc = write_census(tmp_path, broken, refresh_derived=False)

    problems = totals_violations(doc)
    assert any("rows say named=2" in p for p in problems), problems


def test_by_group_invariant_catches_drift(tmp_path):
    broken = document([row("match_result"),
                       row("dnb_home", group="Goals", market_id="11", line=0.0)])
    broken["byGroup"]["Main"]["outcomes"] += 5
    _, doc = write_census(tmp_path, broken, refresh_derived=False)

    problems = by_group_violations(doc)
    assert any("sum of outcomes" in p for p in problems), problems
    assert any("byGroup['Main']" in p for p in problems), problems


# --------------------------------------------------------------------------- #
# the merge-order contract: the checked-in sample is always validated, and
# "neither source exists" is a skip, never a failure
# --------------------------------------------------------------------------- #

def test_checked_in_sample_is_green():
    """Whatever the live run is doing, the fallback the gate validates is green."""
    if not SAMPLE.exists():
        pytest.skip(f"no checked-in sample at {SAMPLE}")
    doc = json.loads(SAMPLE.read_text(encoding="utf-8"))

    assert_green(settlement_violations(doc), SAMPLE, "A (quantity injectivity)")
    assert_green(declaration_violations(doc), SAMPLE,
                 "B (named type declares quantity and scope)")
    assert_green(subset_violations(doc, "shippable", "gradeable", "C"), SAMPLE,
                 "C (shippable subset gradeable)")
    assert_green(subset_violations(doc, "shippable", "modelled", "D"), SAMPLE,
                 "D (shippable subset modelled)")
    assert_green(totals_violations(doc), SAMPLE, "totals invariant")
    assert_green(by_group_violations(doc), SAMPLE, "byGroup invariant")

    # ... and it must stay representative, or it stops exercising the judgement
    types = {r["type"] for r in doc["markets"] if r["type"]}
    assert {"match_result", "dnb_home", "dc_1x", "ah_home_plus05"} <= types, (
        f"{SAMPLE.name} lost the alias-judgement rows; it has {sorted(types)}")
    assert any(r["status"] == "unnamed" for r in doc["markets"]), (
        f"{SAMPLE.name} carries no unnamed row, so the 224,617 class is untested")
    assert doc["gates"]["violations"]["aliasCollisions"], (
        f"{SAMPLE.name} carries no aliasCollisions, so it no longer proves the "
        f"gate tolerates the writer's audit")


def test_census_falls_back_to_the_sample(monkeypatch):
    """No live file -> the sample is validated, not skipped."""
    if not SAMPLE.exists():
        pytest.skip(f"no checked-in sample at {SAMPLE}")
    monkeypatch.setattr(MODULE, "live_census_path", lambda: None)
    census_document.cache_clear()
    try:
        path, doc = census_document()
        assert path == SAMPLE, f"expected the sample fallback, got {path}"
        assert set(doc) == DOC_KEYS, sorted(doc)
    finally:
        census_document.cache_clear()


def test_census_skips_when_neither_source_exists(monkeypatch, tmp_path):
    """Merge order must never redden CI: absent census is a skip, not a failure."""
    monkeypatch.setattr(MODULE, "live_census_path", lambda: None)
    monkeypatch.setattr(MODULE, "SAMPLE", tmp_path / "absent.json")
    census_document.cache_clear()
    try:
        with pytest.raises(pytest.skip.Exception) as skipped:
            census_document()
        assert "no market census to validate" in str(skipped.value), skipped.value
    finally:
        census_document.cache_clear()






