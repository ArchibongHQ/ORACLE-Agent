"""The governance panel's validation-check labels.

`_validation_label` has two jobs, and they conflict: an engine key arrives as a
camelCase identifier ("oddsJoinComplete") that must be split into English, while
a key that is ALREADY prose must be left alone. The split used to run
unconditionally, so a prose key containing an acronym came out as
"O R A C L E did not invent any data" - five one-letter words, which then failed
the linter's W1 and W4 rules as if they were our own.

So this tests the function directly on both shapes, because the failure is
silent in the HTML and only shows up as odd words on the page.
"""
from __future__ import annotations

import importlib.util
import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

# The renderer is a script, not a package, so it is loaded by path - the same way
# ste_glossary is. Its module-level import of ste_phrase/ste_rows resolves because
# the scripts directory is already on sys.path above.
spec = importlib.util.spec_from_file_location(
    "render_top39_html",
    REPO / "packages" / "runtime" / "scripts" / "render_top39_html.py",
)
r = importlib.util.module_from_spec(spec)
sys.modules["render_top39_html"] = r
spec.loader.exec_module(r)


def test_a_camel_case_key_is_still_split_into_english():
    # The original job, and the reason the split exists at all. The split
    # capitalises each word; that is the pre-existing behaviour and this test
    # pins it, because the guard below is only allowed to change WHICH keys reach
    # the split, never what the split produces.
    assert r._validation_label("someNewCheck") == "Some New Check"
    # Not one of the three mapped keys, so it really takes the split path.
    assert r._validation_label("duplicateRowsRemoved") == "Duplicate Rows Removed"


def test_a_mapped_key_is_used_verbatim():
    assert r._validation_label("oddsJoinComplete") == "Every market on a row matched a price."
    assert r._validation_label("qcBudgetOk") == "The quality checks stayed within their limit."


def test_a_prose_key_is_not_split_apart():
    """The regression: an acronym inside a prose key was spaced out per letter.

    The engine's validation claims are sentences now, and one of them names
    ORACLE. The unconditional camelCase split turned "ORACLE did not invent any
    data" into "O R A C L E did not invent any data", so the page showed a
    letter-spaced acronym and the linter read six separate one-word tokens.
    """
    cases = [
        "ORACLE did not invent any data",
        "Every market uses the same expected goals value",
        "ORACLE did not choose the checks after seeing the results",
        "ORACLE confirmed the match, the date, the time and the status",
    ]
    for key in cases:
        got = r._validation_label(key)
        assert got == key, f"{key!r} was rewritten to {got!r}"
        assert "O R A C L E" not in got
        # No single-letter run anywhere: that is the shape of the bug.
        assert not re.search(r"\b[A-Z](\s+[A-Z])+\b", got), got