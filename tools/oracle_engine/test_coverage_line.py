"""The coverage line must print on every run, and must never be a silent zero.

Plan §1b item 7: a reader should not have to open a 75 MB census file to learn
that 8.2 % of outcomes are named and 55 contract types are dead. The line existed
as ``build_market_census.coverage_line`` and was printed nowhere.

TWO THINGS ARE PINNED HERE, and the second is the one that matters:

A. the line renders from the newest ``market_census_<date>*.json`` and its numbers
   are the census's own gate counts -- not a recomputation that could drift;
B. every failure mode (no file, unreadable file, half-written file, import
   failure, EMPTY census) returns a line that names the reason. A missing artefact
   must never raise inside a live delivery, and must never render as "0 refused" --
   the candidate census's ``uncomputableTotal`` of 0 on a slate with 4,743 real
   refusals is exactly the flattering zero this test family exists to prevent.

[2026-10-24 review D5 + D7] Two defects closed here, and both are the same
flattering-zero defect seen from different sides:

D7 -- the line printed ``modelled - shippable`` under the name "ungradeable", so a
   named type the MODEL gate dropped was reported as ungradeable when it was in
   fact perfectly gradeable (the ``shots_*`` class), and an ungradeable type the
   model gate had already dropped was not counted at all. The three shortfalls are
   now set differences off the ``named`` set, and the real ``gradeable`` count --
   which ``market_coverage`` was already returning in its block and rendering
   nowhere -- is on the line.
D5 -- a zero-shaped census (``gates`` present but empty) rendered
   ``named 0/0 (0.0 %) · unmodelled types 0 · ...``, a percentage with no
   denominator, and the reader handed it back as a normal block. It now reads as
   ``coverage: census unavailable (<file>: EmptyCensus)`` with NO block, in the
   same wording the reader already uses for a half-written file.
"""
from __future__ import annotations

import json

from .run import market_coverage

DATE = "2026-10-23"

#: The four gate sets of the fixture, chosen so that (a) the parity rule the census
#: measures holds -- ``shippable = modelled ∩ gradeable`` -- and (b) every count on
#: the line is a DIFFERENT number, because a fixture where two counts coincide
#: cannot tell a correct field from a copy of its neighbour:
#:
#:     named t0..t6 (7) | modelled t0..t3 (4) | gradeable t0,t1,t4 (3)
#:     shippable t0,t1 (2)
#:     unmodelled 3 (t4,t5,t6) · ungradeable 4 (t2,t3,t5,t6) · unshippable 5
#:
#: ``gradeable`` is deliberately NOT a subset of ``modelled``: t4 is gradeable and
#: unmodelled, which is the shape of the committed sample (21 named, 18 modelled,
#: 21 gradeable) and the shape review D7 is about.
NAMED = tuple(f"t{i}" for i in range(7))
MODELLED = tuple(f"t{i}" for i in range(4))
GRADEABLE = ("t0", "t1", "t4")
SHIPPABLE = ("t0", "t1")


def _doc(*, named=NAMED, modelled=MODELLED, gradeable=GRADEABLE,
         shippable=SHIPPABLE, dead=2, named_pct=29.2, collisions=1, outcomes=24):
    """A census document carrying only what the coverage line reads."""
    return {
        "date": DATE,
        "totals": {"outcomes": outcomes, "named": len(named),
                   "unnamed": outcomes - len(named), "namedPct": named_pct},
        "gates": {
            "named": list(named),
            "modelled": list(modelled),
            "gradeable": list(gradeable),
            "shippable": list(shippable),
            "dead": [f"d{i}" for i in range(dead)],
            "violations": {"notGradeable": [], "notModelled": [],
                           "aliasCollisions": [{"id": i} for i in range(collisions)]},
        },
    }


def _write(path, doc):
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_the_line_renders_with_the_censuss_own_counts(tmp_path):
    _write(tmp_path / f"market_census_{DATE}.json", _doc())
    line, block = market_coverage(DATE, tmp_dir=tmp_path)
    assert line == ("named 7/24 (29.2 %) · unmodelled types 3 · ungradeable types 4"
                    " · unshippable types 5 · gradeable types 3 · dead types 2/9"
                    " · alias collisions 1")
    assert block is not None
    assert (block["named"], block["outcomes"], block["modelled"],
            block["gradeable"], block["shippable"], block["dead"],
            block["aliasCollisions"]) == (7, 24, 4, 3, 2, 2, 1)
    assert block["sourceFile"].endswith(f"market_census_{DATE}.json")


def test_ungradeable_is_counted_over_named_types_not_over_modelled_ones(tmp_path):
    """[review D7] The old formula, ``modelled - shippable``, renders 2 here.

    The correct ungradeable count is 4: the types the model gate already dropped
    (t5, t6) are still types no result source can settle, and the old subtraction
    silently omitted them. Both numbers are pinned, so a revert to the subtraction
    is a red test rather than a quiet regression.
    """
    _write(tmp_path / f"market_census_{DATE}.json", _doc())
    line, _ = market_coverage(DATE, tmp_dir=tmp_path)

    assert "ungradeable types 4" in line
    assert "ungradeable types 2" not in line          # what modelled - shippable says
    assert "unshippable types 5" in line              # named - shippable
    assert "gradeable types 3" in line                # the real gradeable count


def test_unshippable_is_the_union_of_the_two_named_shortfalls(tmp_path):
    """``unshippable`` is ``named - shippable``, i.e. unmodelled OR ungradeable.

    Stated as an identity rather than a bare number, because that identity is what
    makes the three shortfall counts on one line add up instead of double-counting.
    """
    doc = _doc()
    _write(tmp_path / f"market_census_{DATE}.json", doc)
    line, _ = market_coverage(DATE, tmp_dir=tmp_path)

    named = set(doc["gates"]["named"])
    shortfalls = (named - set(doc["gates"]["modelled"])) | (
        named - set(doc["gates"]["gradeable"]))
    assert len(shortfalls) == len(named - set(doc["gates"]["shippable"])) == 5
    assert "unshippable types 5" in line


def test_the_NEWEST_walk_of_the_slate_wins(tmp_path):
    """Two walks of one slate: the later file is the one that describes today."""
    older = _write(tmp_path / f"market_census_{DATE}.json", _doc(dead=9))
    newer = _write(tmp_path / f"market_census_{DATE}_rerun.json",
                   _doc(dead=2, named_pct=42.0))
    import os
    os.utime(older, (1_000_000, 1_000_000))
    os.utime(newer, (2_000_000, 2_000_000))
    line, block = market_coverage(DATE, tmp_dir=tmp_path)
    assert "42.0 %" in line and block["dead"] == 2
    assert block["sourceFile"].endswith("_rerun.json")


def test_no_census_is_reported_by_name_not_raised(tmp_path):
    line, block = market_coverage(DATE, tmp_dir=tmp_path)
    assert line == ("coverage: census unavailable "
                    f"(no market_census_{DATE}*.json in {tmp_path.as_posix()})")
    assert block is None


def test_a_half_written_census_is_reported_by_name(tmp_path):
    path = tmp_path / f"market_census_{DATE}.json"
    path.write_text('{"totals": {"named": 1}, "gates": {"na', encoding="utf-8")
    line, block = market_coverage(DATE, tmp_dir=tmp_path)
    assert line.startswith("coverage: census unavailable (")
    assert path.name in line
    assert block is None


def test_a_document_without_gates_is_not_a_coverage_line(tmp_path):
    """A census shape this code does not understand must say so, not guess."""
    _write(tmp_path / f"market_census_{DATE}.json", {"date": DATE, "totals": {}})
    line, block = market_coverage(DATE, tmp_dir=tmp_path)
    assert line.startswith("coverage: census unavailable (")
    assert block is None


# ── D5: a zero-shaped census is not a zero ───────────────────────────────────
def test_a_zero_shaped_census_is_unavailable_not_a_zero_line(tmp_path):
    """The exact document review D5 rendered as ``named 0/0 (0.0 %) · ...``.

    WHY IT MUST NOT RENDER: 0/0 is a percentage with no denominator, ``dead types
    0/0`` claims the vocabulary is empty, and the reader returned the whole thing
    as a normal block -- five flattering zeros where the truth is "no measurement".
    """
    _write(tmp_path / f"market_census_{DATE}.json",
           _doc(named=(), modelled=(), gradeable=(), shippable=(), dead=0,
                named_pct=0.0, collisions=0, outcomes=0))
    line, block = market_coverage(DATE, tmp_dir=tmp_path)

    assert line == (f"coverage: census unavailable "
                    f"(market_census_{DATE}.json: EmptyCensus)")
    assert block is None


def test_a_census_whose_gates_describe_no_vocabulary_is_unavailable(tmp_path):
    """Second zero shape: it walked outcomes, and still states no vocabulary."""
    _write(tmp_path / f"market_census_{DATE}.json",
           _doc(named=(), modelled=(), gradeable=(), shippable=(), dead=0,
                named_pct=0.0, collisions=0, outcomes=24))
    line, block = market_coverage(DATE, tmp_dir=tmp_path)

    assert line == (f"coverage: census unavailable "
                    f"(market_census_{DATE}.json: EmptyCensus)")
    assert block is None


def test_a_real_zero_percent_is_a_measurement_not_an_unavailable_census(tmp_path):
    """The guard must not swallow the alarming truth.

    A walk that saw 244,729 outcomes and named none of them is the worst news this
    line can carry; reporting it as "unavailable" would be the same flattering zero
    one level up, so only a census with nothing behind it is refused.
    """
    _write(tmp_path / f"market_census_{DATE}.json",
           _doc(named=(), modelled=(), gradeable=(), shippable=(),
                dead=217, named_pct=0.0, collisions=0, outcomes=244_729))
    line, block = market_coverage(DATE, tmp_dir=tmp_path)

    assert line.startswith("named 0/244,729 (0.0 %) · unmodelled types 0")
    assert line.endswith("dead types 217/217 · alias collisions 0")
    assert block is not None and block["named"] == 0
