"""The coverage line must print on every run, and must never be a silent zero.

Plan §1b item 7: a reader should not have to open a 75 MB census file to learn
that 8.2 % of outcomes are named and 55 contract types are dead. The line existed
as ``build_market_census.coverage_line`` and was printed nowhere.

TWO THINGS ARE PINNED HERE, and the second is the one that matters:

A. the line renders from the newest ``market_census_<date>*.json`` and its numbers
   are the census's own gate counts -- not a recomputation that could drift;
B. every failure mode (no file, unreadable file, half-written file, import
   failure) returns a line that names the reason. A missing artefact must never
   raise inside a live delivery, and must never render as "0 refused" -- the
   candidate census's ``uncomputableTotal`` of 0 on a slate with 4,743 real
   refusals is exactly the flattering zero this test family exists to prevent.
"""
from __future__ import annotations

import json

from .run import market_coverage

DATE = "2026-10-23"


def _doc(*, named_pct=16.7, named=4, modelled=3, shippable=2, dead=2, collisions=1):
    """A census document carrying only what the coverage line reads."""
    return {
        "date": DATE,
        "totals": {"outcomes": 24, "named": 4, "unnamed": 20, "namedPct": named_pct},
        "gates": {
            "named": [f"t{i}" for i in range(named)],
            "modelled": [f"t{i}" for i in range(modelled)],
            "gradeable": [f"t{i}" for i in range(shippable)],
            "shippable": [f"t{i}" for i in range(shippable)],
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
    assert line == ("named 4/24 (16.7 %) · unmodelled types 1 · ungradeable types 1"
                    " · dead types 2/6 · alias collisions 1")
    assert block is not None
    assert (block["named"], block["outcomes"], block["modelled"],
            block["shippable"], block["dead"], block["aliasCollisions"]) == (
                4, 24, 3, 2, 2, 1)
    assert block["sourceFile"].endswith(f"market_census_{DATE}.json")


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
