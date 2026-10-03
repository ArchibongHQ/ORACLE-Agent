"""The reason-code boundary between the engine and the renderer.

Two properties, pulling against each other again. A code must be preferred so
the wording has one home, and a missing or malformed code must cost one sentence
rather than the whole report.

The second is the one this file is really about. The codes arrive on a JSON
artifact that a worker wrote earlier, possibly by an older build, so every shape
of wrong value has to be survivable.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "packages" / "runtime" / "scripts"))

spec = importlib.util.spec_from_file_location(
    "ste_rows", REPO / "packages" / "runtime" / "scripts" / "ste_rows.py"
)
sr = importlib.util.module_from_spec(spec)
sys.modules["ste_rows"] = sr
spec.loader.exec_module(sr)

MIN_EDGE = {
    "code": "veto.min_edge",
    "params": {"market": "Double Chance 1X", "edge": -2.0, "min": 1.5},
}


# ── a code is preferred ─────────────────────────────────────────────────────


def test_a_code_renders_its_sentence():
    text = sr.from_code(MIN_EDGE)
    assert text == (
        "ORACLE did not select Double Chance 1X. The edge is -2.0 percentage "
        "points. The minimum edge is 1.5 percentage points."
    )


def test_a_code_wins_over_the_legacy_string():
    """The whole point: the string must not be used when a code is present."""
    text = sr.from_code(MIN_EDGE, fallback="Double Chance 1X: below min-edge")
    assert "below min-edge" not in text
    assert "ORACLE did not select" in text


def test_a_list_of_codes_renders_every_sentence():
    row = {"gateReasonCodes": [MIN_EDGE, {"code": "gate.data_quality", "params": {"got": 62}}]}
    text = sr.from_codes(row["gateReasonCodes"])
    assert "ORACLE did not select Double Chance 1X" in text
    assert "The data quality score is 62." in text


def test_numbers_come_back_out_of_the_same_params():
    """The sentence and the cell must not disagree about the number."""
    got = sr.numbers(MIN_EDGE)
    assert got == {"edge": -2.0, "min": 1.5}
    assert str(got["edge"]) in sr.from_code(MIN_EDGE)


# ── nothing on disk can lose the report ─────────────────────────────────────


@pytest.mark.parametrize(
    "value",
    [
        None,
        "veto.min_edge",
        42,
        [],
        {},
        {"params": {"market": "x"}},           # no code
        {"code": "", "params": {}},              # empty code
        {"code": 7, "params": {}},               # code is not a string
        {"code": "veto.min_edge", "params": []},  # params is not a dict
        {"code": "veto.does_not_exist", "params": {}},   # not in the book
        {"code": "veto.min_edge", "params": {"market": "x"}},  # a slot missing
    ],
)
def test_a_broken_code_falls_back_and_does_not_raise(value):
    text = sr.from_code(value, fallback="the legacy string")
    assert text == "the legacy string"


@pytest.mark.parametrize(
    "value", [None, "nonsense", 42, {}, [None, "x", 7], [{"code": ""}], [{}]]
)
def test_a_broken_code_list_falls_back_and_does_not_raise(value):
    assert sr.from_codes(value, fallback="the legacy strings") == "the legacy strings"


def test_a_partly_renderable_list_keeps_the_ones_that_work():
    """One bad code must not cost the good ones."""
    row = [
        {"code": "veto.does_not_exist", "params": {}},
        {"code": "gate.data_quality", "params": {"got": 62}},
    ]
    text = sr.from_codes(row, fallback="legacy")
    assert "The data quality score is 62." in text
    assert "does_not_exist" not in text
    assert text != "legacy", "a renderable code must beat the fallback"


def test_an_absent_code_with_no_fallback_renders_empty():
    assert sr.from_code(None) == ""
    assert sr.from_codes(None) == ""


# ── coverage is reported, not asserted ──────────────────────────────────────


def test_coverage_counts_what_can_be_rendered():
    row = {"gateReasonCodes": [
        {"code": "gate.data_quality", "params": {"got": 62}},
        {"code": "gate.nope", "params": {}},
    ]}
    assert sr.coverage(row, "gateReasonCodes") == (1, 2)


def test_coverage_of_a_row_with_no_codes_is_zero():
    assert sr.coverage({}, "gateReasonCodes") == (0, 0)


# ── the ORACLE subject, end to end ──────────────────────────────────────────


def test_every_code_renders_with_oracle_as_the_subject():
    """The owner's decision must hold through the code path, not just the book."""
    import json

    import ste_phrase

    book = json.loads(
        (
            REPO / "packages" / "engine" / "src" / "report" / "ste" / "phrasebook.json"
        ).read_text(encoding="utf-8")
    )
    for code, entry in book.items():
        if code.startswith("$") or not isinstance(entry, dict) or "text" not in entry:
            continue
        text = sr.from_code({"code": code, "params": entry["sample"]})
        assert "The engine" not in text, code
        assert "the engine" not in text, code
    assert ste_phrase is not None
