"""[stats-v1] The report and settlement of a stats-v1 method file, produced by the real engine run on the 12 Nov
snapshot (synthetic football-data rows): ladder-style slips led by Stats Best, the per-leg story tag, +EV / +VALUE
badges and one-line statistical story, the run-level counts line, NO BET reasons, and the settlement kinds.

Run: python -m pytest tools/test_render_directive_stats.py -q -p no:cacheprovider
"""
import math
import pathlib
import re
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "packages" / "runtime" / "scripts"))
sys.path.insert(0, str(REPO))
import render_directive as rd  # noqa: E402
from tools.settlement import directive  # noqa: E402
from tools.test_hfpts_stats_engine import _env, _run  # noqa: E402,F401  (_env: the engine test's autouse fixture)

DATE = "2026-11-12"


def _booking(m):
    tickets = []
    for i, k in enumerate(m["slip_order"]):
        legs = m["slips"][k]
        tickets.append({"kind": k, "label": m["slips_meta"][k].get("label") or k, "code": f"S{i:04d}X",
                        "legCount": len(legs), "totalOdds": math.prod(l["odds"] for l in legs),
                        "legs": [{"eventId": l["eventId"], "typeKey": l["type_key"]} for l in legs]})
    return {"date": DATE, "codes": {}, "tickets": tickets, "slipLayout": "stats-v1", "slipOrder": m["slip_order"]}


def _render(m):
    model = rd.build_model({}, m, None, _booking(m), rd.load_params(), DATE)
    model["stakes"] = None
    model["outcomes"] = []
    html = rd.render_page(model)
    return model, html, re.sub(r"\s+", " ", rd.visible_text(html))


@pytest.fixture
def run(tmp_path):
    return _run(tmp_path)[2]


def test_layout_is_ladder_style_with_stats_labels(run):
    model, html, text = _render(run)
    assert model.get("ladder") is True
    assert "Stats Best 40" in text and "Top best 40 (price only)" in text
    assert 'data-statscounts="1"' in html and "Fixtures analysed: 14" in text and "stories:" in text


def test_every_stats_leg_shows_story_badges_numbers_and_one_line_story(run):
    _model, html, text = _render(run)
    n_legs = sum(len(run["slips"][k]) for k in run["slips"] if k != "TOP39" and not re.search(r"_TOP\d+$", k))
    assert html.count('data-statsleg="1"') == n_legs
    assert html.count('data-statsline="1"') == n_legs
    assert "+EV" in text and "+VALUE" in text and "Δp +" in text and "vs book" in text
    assert "Team Goals" in text and "of last 10" in text


def test_badges_follow_the_leg_flags_and_garbage_renders_nothing():
    leg = {"stats": {"story": "GOALS", "p_stats": 0.7, "p_fair": 0.6, "delta_p": 0.1, "ev": 0.02,
                     "badge_ev": False, "badge_value": True, "evidence_lines": ["A <b> line"]}}
    out = rd.stats_leg_block(leg)
    assert "+VALUE" in out and "+EV" not in out and "&lt;b&gt;" in out and "<b>" not in out
    for bad in (None, {}, {"stats": None}, {"stats": {"story": None}}, {"stats": "x"}, {"v6": {"stats": 3}}):
        assert rd.stats_leg_block(bad) == ""
    assert rd.stats_leg_block({"v6": {"stats": {"story": "CARDS"}}}).count("Cards") == 1
    assert rd.stats_counts_line({}) == "" and rd.stats_counts_line({"stats": {"counts": "x"}}) == ""


def test_no_bet_fixtures_carry_their_stats_reason(tmp_path):
    m = _run(tmp_path, fd=False)[2]
    _model, _html, text = _render(m)
    assert "insufficient stats" in text


def test_settlement_knows_the_stats_kinds_only_in_a_stats_file(run):
    assert directive._is_ladder(run) and directive._is_ladder({"slip_layout": "stats-v2"})
    kinds = directive.method_slip_kinds(run)
    assert kinds[-len(directive.STATS_SLIP_KINDS):] == directive.STATS_SLIP_KINDS
    assert "STATS_BEST" not in directive.method_slip_kinds({"slip_layout": "evidence-v1"})
    _specs, slips = directive.collect_method_legs(run)
    by = {s["kind"]: s for s in slips}
    for k, legs in run["slips"].items():
        if legs:
            assert by[k]["known_kind"] is True, k
    assert by["STATS_BEST"]["label"] == "Stats Best 40"
    assert directive._base_kind("STATS_BEST_TOP10", run) == "STATS_BEST"
