"""Tests for the scraped-commentary rewriter.

Two properties are being protected, and they pull in opposite directions.

The first is that a line we recognise becomes a sentence we stand behind: no
contractions, no "-ing", no synonym for "match". The second is that a line we do
NOT recognise is never touched. Rewriting a line we only half understood would
drop or invent information and attribute it to us, which is worse than showing
SportyBet's own words.

So every "unmatched" test asserts the original text survives verbatim.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
SCRIPTS = REPO / "packages" / "runtime" / "scripts"

spec = importlib.util.spec_from_file_location(
    "commentary_ste", SCRIPTS / "commentary_ste.py"
)
cs = importlib.util.module_from_spec(spec)
# @dataclass resolves annotations through sys.modules, so the module has to be
# registered before it is executed or the decorator fails on a None lookup.
sys.modules["commentary_ste"] = cs
spec.loader.exec_module(cs)

spec2 = importlib.util.spec_from_file_location("ste_phrase", SCRIPTS / "ste_phrase.py")
sp = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(sp)

PHRASE = sp.phrase


# ── the lines the plan named, rewritten ─────────────────────────────────────


@pytest.mark.parametrize(
    "line,expected",
    [
        (
            "Moldova haven't won in their last 17 games.",
            "Moldova did not win in the last 17 matches.",
        ),
        (
            "Celtic have lost 5 away matches in a row",
            "Celtic lost the last 5 away matches.",
        ),
        (
            "Arsenal's home record this season: 8-4-2",
            "At home this season, Arsenal won 8 matches. Arsenal drew 4 matches. "
            "Arsenal lost 2 matches.",
        ),
    ],
)
def test_the_plans_examples_rewrite(line, expected):
    got = cs.rewrite(line, PHRASE)
    assert got.matched is True
    assert got.text == expected


@pytest.mark.parametrize(
    "line,expected",
    [
        ("Celtic have won 4 away matches in a row", "Celtic won the last 4 away matches."),
        ("Shamrock have drawn 3 away matches in a row", "Shamrock drew the last 3 away matches."),
        ("Bayern are unbeaten in 7 games", "Bayern did not lose in the last 7 matches."),
        ("Torino have not scored in 3 games", "Torino did not score in the last 3 matches."),
        ("Moldova haven't lost in their last 9 games", "Moldova did not lose in the last 9 matches."),
        (
            "Chelsea's away record this season: 5-3-6",
            "Away this season, Chelsea won 5 matches. Chelsea drew 3 matches. "
            "Chelsea lost 6 matches.",
        ),
    ],
)
def test_the_other_recognised_forms_rewrite(line, expected):
    got = cs.rewrite(line, PHRASE)
    assert got.matched is True, f"{line!r} did not convert"
    assert got.text == expected


@pytest.mark.parametrize(
    "line",
    [
        "Moldova haven't won in their last 17 games.",
        "Celtic have lost 5 away matches in a row",
        "Arsenal's home record this season: 8-4-2",
    ],
)
def test_every_rewritten_line_is_our_own_text(line):
    """The output must not carry the defects we are rewriting away."""
    from tools.ste_lint import lint_text

    text = cs.rewrite(line, PHRASE).text
    errors = [v for v in lint_text(text) if v.severity == "error"]
    assert errors == [], [v.as_dict() for v in errors]


# ── the lines we must not touch ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "line",
    [
        # A sentence with an embedded number and a clause: a partial rewrite
        # would have to guess which part is the claim.
        "Arsenal have won 5 of their last 6 at home against teams in the bottom half.",
        # Negation the patterns do not cover.
        "Neither side has scored in the first half of any of their last 4 meetings.",
        # Conditional.
        "If they win here, Celtic would go top of the league.",
        # Two claims in one line.
        "Moldova haven't won in their last 17 games and haven't scored in 3.",
        # A superlative with no countable fact.
        "Both managers have been in charge for over 100 games.",
        # Empty and whitespace.
        "",
        "   ",
        # Not a claim at all.
        "Match preview: Arsenal v Chelsea",
    ],
)
def test_an_unrecognised_line_is_never_rewritten(line):
    got = cs.rewrite(line, PHRASE)
    if line.strip():
        assert got.matched is False, f"{line!r} was rewritten to {got.text!r}"
        assert got.text == line.strip(), "an unrecognised line must survive verbatim"
    else:
        assert got.text == ""


def test_a_line_that_only_half_matches_is_not_rewritten():
    """The whole-line requirement, and why it exists.

    "Moldova haven't won in their last 17 games this year" is the same claim with
    a qualifier. Rewriting it to "did not win in the last 17 matches" would drop
    "this year", so it must not convert.
    """
    line = "Moldova haven't won in their last 17 games this year"
    got = cs.rewrite(line, PHRASE)
    assert got.matched is False
    assert got.text == line


def test_a_code_missing_from_the_book_falls_back_to_the_quote():
    """An unrewritable line is still information, so it is kept, not dropped."""

    def broken(code, params):
        raise KeyError(code)

    got = cs.rewrite("Moldova haven't won in their last 17 games.", broken)
    assert got.matched is False
    assert got.text == "Moldova haven't won in their last 17 games."


def test_an_empty_line_does_not_count_towards_the_rate():
    converted, total = cs.match_rate(
        [
            "Moldova haven't won in their last 17 games.",
            "",
            "Some line we do not know.",
        ],
        PHRASE,
    )
    assert (converted, total) == (1, 2)


def test_rewrite_all_keeps_order_and_length():
    lines = [
        "Moldova haven't won in their last 17 games.",
        "Unknown line one.",
        "Celtic have lost 5 away matches in a row",
    ]
    out = cs.rewrite_all(lines, PHRASE)
    assert len(out) == len(lines)
    assert [c.matched for c in out] == [True, False, True]
    assert out[1].text == "Unknown line one."


def test_rewrite_all_tolerates_a_missing_list():
    assert cs.rewrite_all(None, PHRASE) == []


# ── the pattern table itself ────────────────────────────────────────────────


def test_every_pattern_code_exists_in_the_phrasebook():
    """A pattern naming a code the book lacks would fail at render time."""
    book = json.loads(
        (
            REPO / "packages" / "engine" / "src" / "report" / "ste" / "phrasebook.json"
        ).read_text(encoding="utf-8")
    )
    for _pattern, code, _groups in cs.PATTERNS:
        assert code in book, f"commentary pattern names a missing code: {code}"


def test_every_pattern_declares_the_groups_it_uses():
    for pattern, code, groups in cs.PATTERNS:
        named = set(pattern.groupindex)
        assert named == set(groups), (
            f"{code}: pattern captures {sorted(named)} but declares {sorted(groups)}"
        )


def test_every_pattern_is_anchored_at_both_ends():
    """An unanchored pattern would convert a line it only partly understands."""
    for pattern, code, _groups in cs.PATTERNS:
        assert pattern.pattern.startswith("^"), code
        assert pattern.pattern.endswith("$"), code


def test_the_rendered_output_of_every_pattern_is_linted():
    """Every template the parser can reach passes the linter.

    The three named examples are linted above. This covers the whole table, so a
    template added later is checked without anyone remembering to add a case.
    """
    from tools.ste_lint import lint_text

    book = json.loads(
        (
            REPO / "packages" / "engine" / "src" / "report" / "ste" / "phrasebook.json"
        ).read_text(encoding="utf-8")
    )
    checked = 0
    for _pattern, code, groups in cs.PATTERNS:
        params = {name: 3 for name in groups if name != "team"}
        if "team" in groups:
            params["team"] = "Arsenal"
        text = PHRASE(code, params)
        errors = [v for v in lint_text(text) if v.severity == "error"]
        assert errors == [], f"{code}: {text!r} -> {[v.as_dict() for v in errors]}"
        checked += 1
    assert checked == len(cs.PATTERNS)
