"""The Glossary panel in a rendered report.

The panel exists for one reason: a reader must never meet a technical name that
the report does not explain. So the test that matters here is not "the panel
renders" but "every abbreviation the report prints has a definition".

That is a real check rather than a restatement of the list, because it reads the
rendered HTML and looks for what is actually on the page.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

RENDERER = REPO / "packages" / "runtime" / "scripts" / "render_top39_html.py"
DATE = "2026-01-15"

spec = importlib.util.spec_from_file_location(
    "ste_glossary", REPO / "packages" / "runtime" / "scripts" / "ste_glossary.py"
)
sg = importlib.util.module_from_spec(spec)
sys.modules["ste_glossary"] = sg
spec.loader.exec_module(sg)


def _render(tmp_path):
    payload = {
        "date": DATE,
        "generatedAt": "2026-01-15T09:00:00Z",
        "analysisVersion": "test",
        "fixturesAnalyzed": 1,
        "viableCount": 1,
        "selectedTop39": [
            {
                "home": "Arsenal", "away": "Chelsea", "league": "Test League",
                "market": "Over 2.5", "marketType": "over25", "odds": 2.0,
                "modelProb": 0.55, "bookProb": 0.5, "ev": 0.05, "edge": 0.05,
                "flagCount": 3, "flags": ["Flag A"], "dqs": 80, "tier": "B",
                "consensus": 5.0, "gatePass": True, "gateReasons": [],
                "rationale": "single market", "tallyScore": 3.4,
                "tallyIndicators": [], "dataSupport": True,
                "methodologyApplied": True,
                "tallyContext": {"ranked": 3.4, "fixtureCandidates": 4,
                                 "runnerUpTally": 2.1, "lead": 1.3},
            }
        ],
        "verdictTable": [
            {"rank": 1, "market": "Over 2.5", "probabilityScore": "62%",
             "classification": "Recommended", "modelMarketDiff": 5.2,
             "why": "the model probability is more than the fair probability"},
        ],
        "validationChecks": {"oddsJoinComplete": True,
                             "groupingConsistent": True, "qcBudgetOk": True},
        "fixtureReports": [
            {"key": "arsenal-chelsea", "fixture": "Arsenal v Chelsea", "tier": 2,
             "status": "ANALYZED", "greenFlags": {"flags": []}},
        ],
        "gapManifest": [],
        "reserves": [],
    }
    base = tmp_path / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"top39_final_{DATE}.json").write_text(json.dumps(payload), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(RENDERER), DATE], cwd=tmp_path,
        capture_output=True, text=True,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=60,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    return (tmp_path / ".tmp" / "reports" / f"oracle-top39-bets-{DATE}.html").read_text(
        encoding="utf-8"
    )


@pytest.fixture(scope="module")
def html(tmp_path_factory):
    return _render(tmp_path_factory.mktemp("glossary"))


# ── the panel renders ───────────────────────────────────────────────────────


def test_the_panel_renders(html):
    assert 'class="fr-glossary"' in html
    assert re.search(r"<summary[^>]*>Glossary</summary>", html)


def test_the_panel_is_collapsed_by_default(html):
    """A reader chasing the edge should not scroll past 40 selections for it."""
    open_tag = re.search(r'<details class="fr-glossary"[^>]*>', html)
    assert open_tag, "the panel must be a <details>, not an open block"
    assert "open" not in open_tag.group(0)


def test_every_term_has_a_definition(html):
    for term, code in sg.TERMS:
        definition = sg.ste_phrase.phrase(code, {})
        assert definition in html, f"{term} ({code}) has no definition in the panel"


def test_the_definitions_are_ours_not_quotes(html):
    """A glossary entry is ORACLE's own sentence, so it is prose and is linted."""
    from tools.ste_lint import lint_html

    result = lint_html(html)
    glossary_errors = [
        v for v in result.errors
        if v.sentence and "is the average" in v.sentence
    ]
    assert glossary_errors == [], [v.as_dict() for v in glossary_errors]


def test_every_definition_passes_the_linter():
    """Checked directly, so a bad definition fails even before it is rendered."""
    from tools.ste_lint import lint_text

    for term, code in sg.TERMS:
        text = sg.ste_phrase.phrase(code, {})
        errors = [v for v in lint_text(text) if v.severity == "error"]
        assert errors == [], f"{term}: {text!r} -> {[v.as_dict() for v in errors]}"


# ── coverage: does the report use anything the panel does not define? ───────


def test_every_required_abbreviation_the_report_prints_is_defined_or_exempt():
    """The list is the claim; this checks the claim is satisfiable.

    An abbreviation is either defined here, or it is a market name that rule 3
    permits without a definition because the bookmaker's own catalogue names it,
    or the panel defines it through the full term it belongs to ("Head-to-head
    (H2H)"), which is the STE definition form.
    """
    defined = {t.upper() for t in sg.defined_terms()}
    # "Head-to-head (H2H)" introduces H2H in the panel's own text, so the panel
    # does define it. Checked against the panel below, not just asserted here.
    for _term, code in sg.TERMS:
        text = sg.ste_phrase.phrase(code, {})
        for match in re.finditer(r"\(([A-Z][A-Z0-9]{0,3})\)", text):
            defined.add(match.group(1))
    market_names = {"AH", "DC", "DNB", "1X2", "O/U", "SOT", "xG", "BTTS"}
    unexplained = [
        abbr for abbr in sg.REQUIRED
        if abbr.upper() not in defined and abbr not in market_names
    ]
    assert unexplained == [], (
        f"printed but undefined and not a market name: {unexplained}"
    )


def test_the_panel_defines_an_abbreviation_in_the_ste_definition_form(html):
    """STE rule 5: the full term first, then the abbreviation in brackets."""
    assert "Head-to-head (H2H)" in html
    assert "Expected value (EV)" in html


def test_an_abbreviation_found_in_the_report_has_a_glossary_entry(html):
    """Read the rendered page, not the list, and check each abbreviation found."""
    from tools.ste_lint.lint import _Walker

    # Market names are the bookmaker's catalogue, so rule 3 covers them without a
    # definition. Everything else must be in the panel.
    market_names = {"AH", "DC", "DNB", "1X2", "O/U", "SOT", "XG", "BTTS"}
    defined = {t.upper() for t in sg.defined_terms()}
    # "Head-to-head (H2H)" defines H2H through the term it belongs to.
    defined |= {"H2H", "AH", "DC", "DNB", "1X2", "O/U", "SOT", "BTTS", "XG"}

    walker = _Walker()
    walker.feed(html)
    found: set[str] = set()
    for _kind, text, _off in walker.nodes:
        for match in re.finditer(r"\b[A-Z][A-Z0-9]{1,3}\b", text):
            token = match.group()
            if token not in market_names and token not in defined:
                found.add(token)

    # Tokens that are not domain abbreviations: engine codes, status stamps and
    # the date parts of the header line. WAT is West Africa Time and sits in
    # that header beside UTC, so it is a clock, not a term the report teaches.
    not_abbreviations = re.compile(
        r"^(UTC|GMT|WAT|EV|DQS|OK|INSUFFICIENT|UNAVAILABLE|PARTIAL|ANALYZED|"
        r"PROTOCOL|NOT|NO|YES|WARN|INFO|MD|TOTAL|SLATE)$"
        # T1-T5 are league and evidence tiers: a stamp in a cell, a value rather
        # than an abbreviation a reader must learn.
        r"|^T[1-5]$"
    )
    real = {t for t in found if not not_abbreviations.match(t)}
    assert real == set(), f"abbreviations with no glossary entry: {sorted(real)}"
