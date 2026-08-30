"""[2026-08-29 C4] Regression tests for the Top-39 HTML renderer
(packages/runtime/scripts/render_top39_html.py).

Locks the delivery-surface behaviours the owner depends on so they cannot
silently break:
  1. grouped multi-pick rendering (same-fixture picks share the fixture cell)
  2. pick → fixture-analysis cross-links (D4: href matches the anchor id)
  3. #40-just-outside reserves section renders when present and is omitted
     when empty (C3)

Runs the real script as a subprocess against a seeded .tmp/top39_final_*.json
inside pytest tmp_path, so nothing here touches the repo's real .tmp/ state.
"""
import json
import pathlib
import subprocess
import sys

SCRIPT = (
    pathlib.Path(__file__).resolve().parents[1]
    / "packages"
    / "runtime"
    / "scripts"
    / "render_top39_html.py"
)
DATE = "2026-01-15"


def _candidate(home, away, market, ev=0.05):
    return {
        "home": home,
        "away": away,
        "league": "Test League",
        "market": market,
        "marketType": "over25",
        "odds": 2.0,
        "modelProb": 0.55,
        "bookProb": 0.5,
        "ev": ev,
        "edge": 0.05,
        "flagCount": 3,
        "flags": ["Flag A", "Flag B"],
        "dqs": 80,
        "tier": "B",
        "consensus": 5.0,
        "gatePass": True,
    }


def _payload():
    return {
        "date": DATE,
        "generatedAt": "2026-01-15T09:00:00Z",
        "analysisVersion": "test",
        "fixturesAnalyzed": 2,
        "viableCount": 3,
        "selectedTop39": [
            _candidate("Arsenal", "Chelsea", "Over 2.5", ev=0.08),
            _candidate("Arsenal", "Chelsea", "BTTS Yes", ev=0.04),
            _candidate("Barcelona", "Real Madrid", "Over 1.5", ev=0.06),
        ],
        "verdictTable": [
            {
                "rank": 1,
                "market": "Over 2.5",
                "probabilityScore": "62%",
                "classification": "Recommended",
                "modelMarketDiff": 5.2,
                "why": "test fixture row",
            }
        ],
        "validationChecks": {
            "oddsJoinComplete": True,
            "groupingConsistent": True,
            "qcBudgetOk": True,
        },
        "fixtureReports": [
            {
                "key": "arsenal-chelsea",
                "fixture": "Arsenal v Chelsea",
                "tier": 2,
                "status": "ANALYZED",
                "greenFlags": {"flags": []},
            },
            {
                "key": "barcelona-real-madrid",
                "fixture": "Barcelona v Real Madrid",
                "tier": 3,
                "status": "ANALYZED",
                "greenFlags": {"flags": []},
            },
        ],
        "gapManifest": [],
        "reserves": [_candidate("Ajax", "PSV", "Over 2.5", ev=0.03)],
    }


def _render(tmp_path, payload=None):
    payload = payload if payload is not None else _payload()
    base = tmp_path / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"top39_final_{DATE}.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), DATE],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = tmp_path / ".tmp" / "reports" / f"oracle-top39-bets-{DATE}.html"
    assert proc.returncode == 0, f"renderer failed: {proc.stdout}\n{proc.stderr}"
    return out.read_text(encoding="utf-8")


def test_grouped_multi_pick_fixture_shares_one_fixture_cell(tmp_path):
    html = _render(tmp_path)
    # Arsenal v Chelsea carries two positive-EV markets → grouped rowspan cell
    assert 'rowspan="2"' in html
    # Both grouped markets render, adjacent, without a duplicated fixture cell
    assert "Over 2.5" in html and "BTTS Yes" in html
    assert html.count("Arsenal v Chelsea") <= 2  # fixture cell + report summary


def test_pick_rows_cross_link_to_fixture_report_anchors(tmp_path):
    html = _render(tmp_path)
    # D4: the pick-row href and the report block id are the same slug
    assert 'href="#fxr-arsenal-v-chelsea"' in html
    assert 'id="fxr-arsenal-v-chelsea"' in html
    assert 'href="#fxr-barcelona-v-real-madrid"' in html
    assert 'id="fxr-barcelona-v-real-madrid"' in html


def test_reserves_section_renders_when_present(tmp_path):
    html = _render(tmp_path)
    assert "Just outside the Top-39" in html
    assert "Ajax v PSV" in html
    # Reserve ranks continue after the Top-39 (#40 for a 39-row slate is
    # generic; here the payload has 3 picks so the reserve is #4)
    assert "#4" in html


def test_reserves_section_omitted_when_empty(tmp_path):
    payload = _payload()
    payload["reserves"] = []
    html = _render(tmp_path, payload)
    assert "Just outside the Top-39" not in html
