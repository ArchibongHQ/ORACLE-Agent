"""WP1 (METHOD_VERSION 2026-10-13.1) staking tests: the new WP1 markets stake exactly like
any other market (no stake-logic change), and the `ev_gate >= ev_min` (§19.8) rule still
decides. Stake records carry the pick's `market_id`.

Run: `python -m pytest tools/staking -q --basetemp=.tmp/pytest_tmp_sh -p no:cacheprovider`
"""
from __future__ import annotations

from tools.staking import plan as sp
from tools.staking.test_plan import method, params, rec


def wp1_rec(i, market_id, **kw):
    r = rec(i, **kw)
    r["pick"]["market_id"] = market_id
    return r


def test_wp1_markets_stake_like_any_other_market():
    recs = [wp1_rec(1, "ou_o05"), wp1_rec(2, "fh_o05", league="B"),
            wp1_rec(3, "ou_u35", league="C"), wp1_rec(4, "ou_u45", league="D"),
            wp1_rec(5, "bhu15_no", league="E")]
    pl = sp.build_plan(method(*recs), params(), 100.0)
    assert [s["eventId"] for s in pl["stakes"]] == [f"sr:match:{i}" for i in range(1, 6)]
    assert [s["market_id"] for s in pl["stakes"]] == ["ou_o05", "fh_o05", "ou_u35", "ou_u45", "bhu15_no"]
    assert [s["stake_units"] for s in pl["stakes"]] == [0.5] * 5  # flat 0.5%, unchanged


def test_wp1_market_with_negative_ev_gate_is_skipped_and_carries_its_market_id():
    pl = sp.build_plan(method(wp1_rec(1, "fh_o05", ev_gate=-0.02), wp1_rec(2, "ou_u35", league="B")),
                       params(), 100.0)
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:2"]
    (skipped,) = pl["skipped"]
    assert (skipped["reason"], skipped["market_id"]) == ("EV_GATE_NEGATIVE", "fh_o05")


def test_dc12_and_gb_alt_stake_like_any_other_market():
    gb = wp1_rec(1, "ou_o05", league="A")
    gb["pick"]["book_as"] = {"market_name": "Goal Bounds", "specifier": "",
                             "selection_desc": "1-5+", "odds": 2.0}
    recs = [gb, wp1_rec(2, "dc_12", league="B")]
    pl = sp.build_plan(method(*recs), params(), 100.0)
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:1", "sr:match:2"]
    assert [s["market_id"] for s in pl["stakes"]] == ["ou_o05", "dc_12"]
    assert [s["stake_units"] for s in pl["stakes"]] == [0.5, 0.5]  # flat 0.5%, unchanged


def test_bhu_and_dc12_with_negative_ev_gate_are_skipped():
    pl = sp.build_plan(method(wp1_rec(1, "bhu15_no", ev_gate=-0.01),
                              wp1_rec(2, "dc_12", ev_gate=-0.05, league="B"),
                              wp1_rec(3, "ou_o15", league="C")),
                       params(), 100.0)
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:3"]
    assert {(s["market_id"], s["reason"]) for s in pl["skipped"]} == {
        ("bhu15_no", "EV_GATE_NEGATIVE"), ("dc_12", "EV_GATE_NEGATIVE")}
