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
    # derived rungs (STATS_BEST_TOP5 ...) are not drawn as their own legs; STATS_TOP20 is a base slip (fix plan issue 7)
    n_legs = sum(len(run["slips"][k]) for k in run["slips"]
                 if k != "TOP39" and not (run["slips_meta"].get(k) or {}).get("derived_of"))
    assert html.count('data-statsleg="1"') == n_legs
    assert html.count('data-statsline="1"') == n_legs
    assert "+EV" in text and "+VALUE" in text and "Δp +" in text and "vs Book" in text and "Stats estimate" in text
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
    # owner 2026-11-30: the U20 / U23 fixtures are analysed like the rest (sidecar stats pick three of them for the
    # NONSENIOR slip); the one fixture left without stats carries that reason
    assert "no bet: 1 (insufficient stats 1)" in text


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


_BANNED = ("hit chance", "probability of winning", "P(all win)")


def test_stats_page_never_calls_the_stats_number_a_win_chance(run):
    _model, html, text = _render(run)
    low = text.lower()
    for bad in _BANNED:
        assert bad.lower() not in low, bad
    assert "Stats estimate (all legs)" in text and "Book (all legs)" in text
    assert "Stats estimate − Book" in text and "(model-estimated)" in text
    assert "stats chance" not in low
    assert 'data-label="Our chance"' not in html and 'data-label="Value chance to win"' not in html


def test_footnote_appears_exactly_once_per_slip_card(run):
    _model, html, text = _render(run)
    cards = html.count('class="slip-legs"')
    assert cards >= 1
    assert html.count('data-statsnote="1"') == cards
    assert text.count(rd.STATS_FOOTNOTE) == cards
    assert rd.STATS_FOOTNOTE.isascii() and len(rd.STATS_FOOTNOTE) < 200
    assert "not a win probability" in rd.STATS_FOOTNOTE and "68%" in rd.STATS_FOOTNOTE


def test_non_stats_layout_keeps_old_wording():
    assert rd._is_stats_layout({"method": {"slip_layout": "stats-v1"}}) is True
    assert rd._is_stats_layout({"method": {"slip_layout": "ladder-v1"}}) is False
    assert "P(all win)" in rd._pall(0.1, 5.0) and "Stats estimate (all legs)" in rd._pall(0.1, 5.0, True)
    assert "stats 62% vs odds 55%" in rd.sfpt_chip({"sfpt": {"p_stats": 0.62, "p_mkt": 0.55}})
    assert "Stats estimate 62% vs Book 55%" in rd.sfpt_chip({"sfpt": {"p_stats": 0.62, "p_mkt": 0.55}}, stats=True)


def test_slip_note_drops_the_return_promise_and_relabels_the_chance_in_stats_wording():
    n = rd._stats_note("ranked by stats chance, pays ~880.3x · wins about 1 day in 24 · average return +3538% of the stake")
    assert "stats estimate" in n and "Stats estimate (all legs) 1 in 24" in n
    assert "average return" not in n and "stats chance" not in n and "pays ~880.3x" in n
