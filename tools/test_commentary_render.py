"""The commentary row in the rendered report.

The rewriter has its own tests. This checks the part that decides whether a
reader can tell whose words they are reading, which is the whole reason the
quote path exists: a rewritten line is ours, a quoted line is SportyBet's, and the
report must say so.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

RENDERER = REPO / "packages" / "runtime" / "scripts" / "render_top39_html.py"
DATE = "2026-01-15"

RECOGNISED = "Moldova haven't won in their last 17 games."
UNRECOGNISED = "If they win here, Celtic would go top of the league."


def _render(tmp_path, commentary, keep_ste_attrs=False):
    payload = {
        "date": DATE,
        "generatedAt": "2026-01-15T09:00:00Z",
        "analysisVersion": "test",
        "fixturesAnalyzed": 1,
        "viableCount": 1,
        "selectedTop39": [],
        "verdictTable": [],
        "validationChecks": {
            "oddsJoinComplete": True,
            "groupingConsistent": True,
            "qcBudgetOk": True,
        },
        "fixtureReports": [
            {"key": "a-v-b", "fixture": "Alpha v Beta", "tier": 2,
             "status": "ANALYZED", "greenFlags": {"flags": []}},
        ],
        "gapManifest": [],
        "reserves": [],
        "rawFixtures": [
            {
                "key": "sr:match:alph",
                "eventId": "sr:match:alph",
                "home": "Alpha",
                "away": "Beta",
                "league": "Test League",
                "leagueId": None,
                "kickoff_utc": "2026-01-15T19:00:00Z",
                "marketCount": 100,
                "detail": {
                    "eventId": "sr:match:alph",
                    "stats": {
                        "commentary": commentary,
                        "statscoverage": {"complexstat": True},
                    },
                },
            }
        ],
    }
    base = tmp_path / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"top39_final_{DATE}.json").write_text(json.dumps(payload), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(RENDERER), DATE],
        cwd=tmp_path, capture_output=True, text=True,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=60,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    html = (tmp_path / ".tmp" / "reports" / f"oracle-top39-bets-{DATE}.html").read_text(
        encoding="utf-8"
    )
    # The data-ste attribute is stripped for the markup assertions below so they
    # read as plain HTML. The lint test needs it, so it asks for it back.
    return html if keep_ste_attrs else re.sub(
        r'\s+data-ste="(?:prose|label|data|quote)"', "", html
    )


@pytest.fixture
def both(tmp_path):
    return _render(tmp_path, [RECOGNISED, UNRECOGNISED])


def test_a_recognised_line_is_rewritten(both):
    assert "Moldova did not win in the last 17 matches." in both
    # The verbatim scrape payload also ships in the report, by the owner's
    # nothing-omitted rule, so the original is expected to appear there. What
    # must not happen is the original sitting beside the rewrite in the
    # commentary row, where a reader would see both as our statement.
    row = re.search(
        r'<span class="fr-rawstats-label">Commentary:</span>(.*?)</div></div>',
        both,
        re.DOTALL,
    )
    assert row, "no commentary row rendered"
    assert "Moldova did not win in the last 17 matches." in row.group(1)
    assert "haven't won" not in row.group(1), (
        "the unrewritten line is still in the commentary row"
    )


def test_an_unrecognised_line_is_quoted_verbatim(both):
    assert UNRECOGNISED in both, "an unrecognised line must be shown as SportyBet wrote it"


def test_a_quoted_line_names_its_source(both):
    assert "<blockquote" in both
    assert "The source is SportyBet." in both
    assert "ORACLE did not write this text." in both


def test_a_rewritten_line_is_not_in_a_blockquote(both):
    """A rewritten line is ours, so quoting it would understate what we did."""
    quoted = re.findall(r"<blockquote[^>]*>(.*?)</blockquote>", both, re.DOTALL)
    for block in quoted:
        assert "did not win in the last 17 matches" not in block


def test_a_quoted_line_is_tagged_as_a_quote_and_not_linted(tmp_path):
    """The tag is what keeps the linter away from text we did not write."""
    from tools.ste_lint import lint_html

    payload_html = _render(tmp_path, [UNRECOGNISED], keep_ste_attrs=True)
    result = lint_html(payload_html)
    # "If they win here, Celtic would go top of the league." breaks M1 (would)
    # and G4. If the quote tag were missing, those would be errors.
    quoted_errors = [
        v for v in result.errors
        if "would" in v.message or "Celtic would go" in v.sentence
    ]
    assert quoted_errors == [], [v.as_dict() for v in quoted_errors]


def test_the_two_lines_are_distinguishable_in_the_markup(tmp_path):
    """A rewritten line and a quoted line must not render identically."""
    html = _render(tmp_path, [RECOGNISED, UNRECOGNISED])
    rewritten_at = html.find("did not win in the last 17 matches")
    quoted_at = html.find("<blockquote")
    assert rewritten_at != -1 and quoted_at != -1
    assert abs(rewritten_at - quoted_at) > 0


def test_no_commentary_renders_nothing(tmp_path):
    html = _render(tmp_path, [])
    assert "Commentary" not in html
