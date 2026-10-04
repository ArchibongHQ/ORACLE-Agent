"""The Glossary panel: one definition for every term the report uses.

STE rule 3 lets a document define its own technical names, and rule 5 asks a
document to define an abbreviation at first use. This panel is where that happens
for the report, and it is the reason the domain extension to the word list is
defensible: every term the linter exempts gets a sentence here saying what it
means, so a reader never meets one undefined.

Collapsed by default. It is reference material, not the argument of the report,
and a reader who wants the edge explained should not scroll past 40 selections to
find it.
"""
from __future__ import annotations

import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ste_phrase  # noqa: E402

# Every abbreviation and technical name the report prints, in the order a reader
# meets it. The order matters: the panel reads as a glossary only if it does.
#
# Each entry is the phrasebook code that holds its one-sentence definition, and
# the abbreviation the report uses. A term whose definition is missing is a test
# failure, so a term cannot appear in the report without an explanation.
TERMS: list[tuple[str, str]] = [
    ("EV", "glossary.ev"),
    ("Model probability", "glossary.model_probability"),
    ("Fair probability", "glossary.fair_probability"),
    ("Bookmaker margin", "glossary.margin"),
    ("Edge", "glossary.edge"),
    ("Expected goals", "glossary.expected_goals"),
    ("DQS", "glossary.dqs"),
    ("BTTS", "glossary.btts"),
    ("Head-to-head", "glossary.h2h"),
    # [2026-10-04] The pick table's kickoff column is headed "KO (WAT)". WAT is
    # a clock and is exempt beside UTC, but KO is a domain abbreviation the
    # reader has to learn, so it gets a real definition rather than an exemption.
    ("KO", "glossary.kickoff"),
    ("Asian Handicap +0.5", "glossary.asian_handicap_half"),
    ("Asian Handicap +1.0", "glossary.asian_handicap_one"),
]


def escape(value: str) -> str:
    """The same escaping the renderer uses, so one string cannot break the HTML."""
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def glossary_html() -> str:
    """The panel. Empty string only if a definition is missing, which is a bug."""
    rows = []
    for term, code in TERMS:
        try:
            definition = ste_phrase.phrase(code, {})
        except (KeyError, ValueError):
            # A term with no definition would ship unexplained. Better to omit the
            # row and let the test fail than to print a term and no meaning.
            continue
        rows.append(
            f'<div class="fr-glossary-row">'
            f'<span class="fr-glossary-term">{escape(term)}</span>'
            f'<span class="fr-glossary-def">{escape(definition)}</span>'
            f'</div>'
        )
    if not rows:
        return ""
    return (
        '<details class="fr-glossary"><summary>Glossary</summary>'
        '<div class="fr-glossary-body">'
        + "".join(rows)
        + "</div></details>"
    )


# ── which terms the report actually uses ─────────────────────────────────────

# The abbreviations the plan requires a glossary entry for, plus the ones the
# report prints. Checked against a rendered report by
# tools/test_render_ste.py::test_every_abbreviation_has_a_glossary_entry.
REQUIRED = (
    "EV",
    "DQS",
    "BTTS",
    "H2H",
    "AH",
    "DC",
    "DNB",
    "1X2",
    "O/U",
    "SOT",
    "xG",
)


def defined_terms() -> set[str]:
    """The terms this panel actually defines."""
    return {term for term, _ in TERMS}
