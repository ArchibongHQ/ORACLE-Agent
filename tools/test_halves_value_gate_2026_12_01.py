"""Audit 2026-12-01: Both Halves Under 1.5 No rests on a MEASURED two-goal-half rate (H1), and every selected leg
carries a SHADOW value-gate verdict that changes nothing (H2)."""
import copy

import pytest

from tools import hfpts_story_market as M
from tools.test_story_extension_2026_11_29 import ROWS
from tools.test_story_market_2026_11_29 import _ctx


def _m(venue, gf, ga, hf, ha):
    return {"venue": venue, "gf": gf, "ga": ga, "htGf": hf, "htGa": ha}


def _r(home_games, away_games):
    """ctx['r'] in build_ctx's shape: home side's rows then away side's rows (each side's own for / against)."""
    return {"home": home_games, "away": away_games}


RICH_H = [_m("home", 2, 1, 2, 0)] * 8 + [_m("away", 0, 0, 0, 0)] * 4      # every home game: a 2-goal first half
RICH_A = [_m("away", 1, 2, 0, 0)] * 8 + [_m("home", 0, 0, 0, 0)] * 4      # every away game: 3 second-half goals
QUIET_H = [_m("home", 1, 0, 1, 0)] * 8                                    # 1 goal: no half reaches 2
QUIET_A = [_m("away", 0, 1, 0, 0)] * 8


def _ctx_r(lh, la, rh, ra, **kw):
    ctx = _ctx(lh, la, home="Foo", away="Bar", **kw)
    ctx["r"] = _r(rh, ra)
    ctx["lg"] = {"goals_p1_avg": 1.2, "goals_p2_avg": 1.5}
    return ctx


# ------------------------------------------------------------------ H1: the rate
def test_half_hits_counts_either_half_and_skips_missing_half_time_scores():
    rows = [(2, 1, 2, 0), (1, 2, 0, 0), (1, 0, 1, 0), (3, 0, None, 0), (1, 1, 2, 0)]   # last: HT > FT, invalid
    assert M._half_hits(rows) == (2, 3)


def test_small_samples_are_shrunk_toward_the_league_rate():
    league = M.two_goal_half_p(1.2, 1.5)
    small = M.halves_rate(_ctx_r(1.5, 1.2, RICH_H[:3], RICH_A[:3]), 0.45)
    big = M.halves_rate(_ctx_r(1.5, 1.2, RICH_H * 3, RICH_A * 3), 0.45)
    assert small["home"]["n"] == 3 and small["home"]["raw"] == 1.0
    assert small["home"]["rate"] == pytest.approx((3 + M.BH_RATE_K * league) / (3 + M.BH_RATE_K))
    assert league < small["rate"] < big["rate"] < 1.0       # 3 games barely move it; 24 games move it most of the way
    assert big["home"]["n"] == 24 and big["home"]["where"] == "home games"


def test_venue_split_uses_home_games_of_the_home_side_and_away_games_of_the_away_side():
    out = M.halves_rate(_ctx_r(1.5, 1.2, RICH_H, RICH_A), 0.45)
    assert (out["home"]["hits"], out["home"]["n"]) == (8, 8)     # the 4 goalless away games are not counted
    assert (out["away"]["hits"], out["away"]["n"]) == (8, 8)


def test_missing_half_time_data_is_not_computable_and_names_the_gap():
    rh = [dict(m, htGf=None) for m in RICH_H]
    out = M.halves_rate(_ctx_r(1.5, 1.2, rh, RICH_A), 0.45)
    assert out["rate"] is None and out["missing"].startswith(M.BH_MISSING)
    assert "home side 0 home games" in out["missing"]


def test_line_prints_the_sample_sizes():
    c = M.central(_ctx_r(2.0, 1.4, RICH_H, RICH_A))
    line = M.halves_line(c["bh"])
    assert "8 of 8 home games" in line and "8 of 8 away games" in line and "blended" in line


# ------------------------------------------------------------------ H1: the story uses it
def test_story_uses_the_measured_rate_blended_with_the_total():
    c = M.central(_ctx_r(2.0, 1.4, RICH_H, RICH_A))
    bh = c["bh"]
    assert bh["p"] == pytest.approx(M.BH_RATE_W * bh["rate"] + (1 - M.BH_RATE_W) * bh["p_total"])
    st = {n: (s, ev) for n, s, ev in M.stories_of(_ctx_r(2.0, 1.4, RICH_H, RICH_A), c)}
    assert "BH_UNDER_NO" in st and st["BH_UNDER_NO"][1][0].startswith("Two-goal halves:")


def test_quiet_halves_veto_a_goal_rich_total():
    ctx = _ctx_r(2.0, 1.4, QUIET_H * 3, QUIET_A * 3)       # 3.4 goals expected, but 0 of 24 games had a 2-goal half
    c = M.central(ctx)
    assert c["bh"]["p_total"] >= M.BH_NO_P and c["bh"]["p"] < M.BH_NO_P
    assert "BH_UNDER_NO" not in {n for n, _s, _e in M.stories_of(ctx, c)}


def test_no_half_time_data_means_not_selectable_and_the_reason_says_so():
    ctx = _ctx(2.0, 1.4, home="Foo", away="Bar")            # 3.4 goals expected, no half-time rows at all
    c = M.central(ctx)
    assert "BH_UNDER_NO" not in {n for n, _s, _e in M.stories_of(ctx, c)}
    _legs, _top, _best, why_none = M._select({"home": "Foo", "away": "Bar"}, ctx, c, ROWS, None, None)
    assert any(w.startswith("Both Halves: half-time scores not available") for w in why_none)


def test_the_card_shows_the_rate_as_key_data():
    ctx = _ctx_r(2.0, 1.4, RICH_H, RICH_A)
    c = M.central(ctx)
    legs, _top, _best, _why = M._select({"home": "Foo", "away": "Bar"}, ctx, c, ROWS, None, None)
    bh = [l for l in legs if l["story_name"] == "BH_UNDER_NO"]
    assert bh and "8 of 8" in bh[0]["key_data"]["Two-goal halves rate"]
    assert all("Two-goal halves rate" not in l["key_data"] for l in legs if l["story_name"] != "BH_UNDER_NO")


# ------------------------------------------------------------------ H2: shadow value gate
def test_value_gate_edge_ev_and_threshold():
    vg = M.value_gate({"p_stats": 0.60, "p_fair": 0.59, "odds": 1.60})
    assert vg["edge_pp"] == pytest.approx(1.0) and vg["ev"] == pytest.approx(-0.04) and vg["would_block"]
    assert "value_gate_shadow" in vg["reason"]
    ok = M.value_gate({"p_stats": 0.62, "p_fair": 0.60, "odds": 1.70})
    assert ok["edge_pp"] == pytest.approx(2.0) and not ok["would_block"] and ok["reason"] is None
    assert M.value_gate({"p_stats": 0.6, "odds": 1.7})["would_block"]          # no fair price: no measured edge


def _run(monkeypatch, on):
    monkeypatch.setenv("ORACLE_VALUE_GATE_SHADOW", "on" if on else "off")
    rows = [dict(r, p_fair=0.55 + 0.01 * i, p_stats=0.56 + 0.005 * i) for i, r in enumerate(copy.deepcopy(ROWS))]
    ctx = _ctx_r(2.0, 1.4, RICH_H, RICH_A)
    return M._select({"home": "Foo", "away": "Bar"}, ctx, M.central(ctx), rows, None, None)


SHADOW_KEYS = ("value_gate", "wouldDropReason")


def test_shadow_gate_changes_no_pick_rank_slip_or_label(monkeypatch):
    on, off = _run(monkeypatch, True), _run(monkeypatch, False)
    strip = lambda legs: [{k: v for k, v in l.items() if k not in SHADOW_KEYS} for l in legs]
    assert strip(on[0]) == off[0]                                     # every story leg, in rank order
    assert strip([on[1]]) == [off[1]] and strip([on[2]]) == [off[2]] and on[3] == off[3]
    assert all("value_gate" in l for l in on[0]) and not any("value_gate" in l for l in off[0])
    assert any(l["wouldDropReason"] for l in on[0])


def test_board_count_reports_n_of_m(monkeypatch):
    legs = _run(monkeypatch, True)[0]
    analyses = {str(i): {"chosen": dict(l, rationale="x")} for i, l in enumerate(legs)}
    analyses["none"] = {"chosen": None}
    board = M.add_value_gate_count({"counts": {"selected": len(legs)}}, analyses)
    n = sum(1 for l in legs if l["value_gate"]["would_block"])
    assert board["counts"]["would_block_under_value_gate"] == f"{n} of {len(legs)}"
