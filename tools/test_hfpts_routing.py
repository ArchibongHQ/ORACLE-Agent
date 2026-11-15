"""Tests for tools/hfpts_routing.py (spec Set 1: T-B1 hard gate, T-B2)."""
import glob
import gzip
import json
import os

import pytest

from tools import hfpts_pool_v6 as P
from tools import hfpts_routing as R
from tools.test_hfpts_pool_v6 import BASE, M, NOW, event


# ---------------------------------------------------------------- T-B1 (hard gate)
@pytest.mark.parametrize("name", sorted(R.CLASSES))
def test_every_member_grades_like_the_rep_on_every_score(name):
    """Full time 0..6 x 0..6 with every half-time split; a failing class must leave ENABLED."""
    assert R.class_mismatches(name) == []


def test_enabled_classes_are_all_green():
    assert all(R.class_mismatches(n) == [] for n in R.ENABLED)
    assert set(R.WAVE2) <= R.ENABLED


def _snapshot():
    root = r"C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp\fixtures\archive"
    files = sorted(glob.glob(os.path.join(root, "sportybet_2026-11-1*_*.json.gz")))
    if not files:
        pytest.skip("no real snapshot on this machine")
    with gzip.open(files[-1], "rt", encoding="utf-8") as f:
        d = json.load(f)
    return d["events"] if isinstance(d, dict) else d


def test_real_book_as_matches_class_table_and_grades_identically():
    """T-B1 on real book_as: every class key found in a real snapshot carries exactly the book_as the class
    table grades, and the class still grades identically with the real texts."""
    seen = {}
    for e in _snapshot():
        for s in P.selections_v6(e):
            if s["key"] in R.CLASS_OF_KEY and s.get("book_as"):
                ba = {f: s["book_as"][f] or "" for f in ("market_name", "specifier", "selection_desc")}
                assert ba == R.book_as_of_key(s["key"]), (s["key"], ba)
                seen.setdefault(s["key"], ba)
    assert len(seen) >= 20
    for name in R.ENABLED:
        assert R.class_mismatches(name, seen) == []


def test_event_class_by_key_and_book_as():
    assert R.event_class("32|No") == "home_ge1"
    assert R.event_class({"market_name": "Goal Bounds - Away", "specifier": "", "selection_desc": "1-3+"}) == "away_ge1"
    assert R.event_class("18|O|2.5") == "total_ge3"
    assert R.event_class("29|Yes") is None


# ---------------------------------------------------------------- T-B2 argmax / tie to rep / collapse
def _ev(home_o05, cs_no, gb):
    mk = [M("19", "Home O/U", [("Over 0.5", home_o05), ("Under 0.5", 2.65)], "total=0.5"),
          M("32", "Away Team Clean Sheet", [("Yes", 2.60), ("No", cs_no)]),
          M("450002", "Goal Bounds - Home", [("1-3+", gb), ("0", 2.7)])]
    return event(BASE + mk)


def test_routes_to_best_price_and_collapses_one_leg_per_class():
    legs = P.price_event_v6(_ev(1.40, 1.42, 1.44), now_cut=NOW, push=False)
    keys = [l["key"] for l in legs]
    cls = [l for l in legs if (l["route"] or {}).get("class") == "home_ge1"]
    assert len(cls) == 1 and cls[0]["key"] == "450002|1-3+" and cls[0]["odds"] == 1.44
    assert "19|O|0.5" not in keys and "32|No" not in keys
    r = cls[0]
    assert r["theme_fam"] == "Team Goals" and r["family"] == "team_totals" and r["fam"] == "Goal Bounds"
    assert r["route"]["rep_key"] == "19|O|0.5" and r["route"]["odds_gain"] == pytest.approx(1.44 / 1.40 - 1)
    p1 = (1 / 1.40) / (1 / 1.40 + 1 / 2.65)
    p2 = (1 / 1.42) / (1 / 1.42 + 1 / 2.60)
    assert r["p_mkt"] == pytest.approx((p1 + p2) / 2)          # Goal Bounds never supplies a chance
    assert r["ev"] == pytest.approx(r["p_hat"] * 1.44 - 1)
    assert r["book_as"] == {"market_name": "Goal Bounds - Home", "specifier": "", "selection_desc": "1-3+", "odds": 1.44}
    home_eq0 = [l for l in legs if (l["route"] or {}).get("class") == "home_eq0"]
    assert len(home_eq0) == 1 and home_eq0[0]["key"] == "19|U|0.5"   # 2.65 beats 2.60


def test_tie_goes_to_rep_then_lowest_key():
    legs = P.price_event_v6(_ev(1.42, 1.42, 1.42), now_cut=NOW, push=False)
    r = next(l for l in legs if (l["route"] or {}).get("class") == "home_ge1")
    assert r["key"] == "19|O|0.5" and r["route"]["odds_gain"] == 0
    legs = R.route([dict(k, eventId="e") for k in (
        {"key": "32|No", "odds": 1.5, "p_mkt": 0.6, "mid": "32", "fam": "Clean Sheet / Win to Nil"},)],
        [{"eventId": "e", "key": "450002|1-3+", "odds": 1.5, "mid": "450002", "fam": "Goal Bounds"}])
    assert legs[0]["key"] == "32|No" and legs[0]["route"]["odds_gain"] is None


def test_class_without_priced_member_is_dropped_and_others_pass_through():
    other = {"eventId": "e", "key": "29|Yes", "odds": 1.8, "p_mkt": 0.5}
    out = R.route([other], [{"eventId": "e", "key": "450002|1-3+", "odds": 1.5, "mid": "450002", "fam": "Goal Bounds"}])
    assert out == [other]


def test_disabled_class_is_not_routed():
    legs = P.pool_event_v6(_ev(1.40, 1.42, 1.44), None, None, NOW, push=False)
    out = R.route(legs[0], legs[1], enabled=set(R.ENABLED) - {"home_ge1"})
    keys = {l["key"] for l in out}
    assert {"19|O|0.5", "32|No"} <= keys and "450002|1-3+" not in keys


def test_fixtures_are_routed_separately():
    a = P.pool_event_v6(_ev(1.40, 1.42, 1.44), None, None, NOW, push=False)
    e2 = _ev(1.50, 1.42, 1.30)
    e2["eventId"] = "sr:match:2"
    b = P.pool_event_v6(e2, None, None, NOW, push=False)
    out = R.route(a[0] + b[0], a[1] + b[1])
    got = {l["eventId"]: l["key"] for l in out if (l["route"] or {}).get("class") == "home_ge1"}
    assert got == {"sr:match:1": "450002|1-3+", "sr:match:2": "19|O|0.5"}


def test_routed_wave2_result_leg_keeps_dog_flag_consistent():
    mk = [M("16", "Handicap", [("Home (-0.5)", 1.85), ("Away (+0.5)", 2.0)], "hcp=-0.5")]
    legs = P.price_event_v6(event(BASE + mk), now_cut=NOW, push=False)
    hw = next(l for l in legs if (l["route"] or {}).get("class") == "home_win")
    assert hw["key"] == "16|home|-0.5" and hw["odds"] == 1.85 and hw["theme_fam"] == "1X2"
    assert hw["dog_or_draw"] is False
    xa = next(l for l in legs if (l["route"] or {}).get("class") == "draw_or_away")
    assert xa["dog_or_draw"] is True and xa["key"] == "10|X2"     # 2.00 vs 2.00: tie to the rep
