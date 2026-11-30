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


_GB_AWAY = M("450003", "Goal Bounds - Away", [("0", 8.35), ("0-1", 3.42), ("0-2", 1.87), ("1-3+", 1.04),
                                                ("2-3+", 1.27), ("3+", 1.83)])


def test_bounds_pair_finds_the_exact_complement():
    fx = P.fixture_of(event(BASE + [_GB_AWAY]))
    sel = lambda d: {"mid": "450003", "book_as": {"market_name": "Goal Bounds - Away", "specifier": "", "selection_desc": d}}
    assert P.bounds_pair(sel("2-3+"), fx) == ((1.27, 3.42), 0, 1)       # >= 2 vs <= 1
    assert P.bounds_pair(sel("0-2"), fx) == ((1.87, 1.83), 0, 1)        # <= 2 vs 3+
    assert P.bounds_pair(sel("1-3+"), fx) == ((1.04, 8.35), 0, 1)       # >= 1 vs exactly 0
    assert P.bounds_pair(sel("3+"), fx) == ((1.83, 1.87), 0, 1)
    assert P.bounds_pair(dict(sel("1-2")), fx) is None                  # a band has no single complement
    assert P.bounds_pair({"mid": "18", "book_as": {"market_name": "Over/Under", "specifier": "total=2.5",
                                                   "selection_desc": "Over 2.5"}}, fx) is None


def test_class_without_its_ou_line_is_priced_from_the_goal_bounds_pair():
    """Harland & Wolff Welders v Linfield (11-24): no 'Away O/U 1.5' listed, so 'Goal Bounds - Away 2-3+' (away >= 2)
    was a routing member with no priced leg and the whole class vanished. Its own complement ('0-1') prices it."""
    exc = __import__("collections").Counter()
    legs = P.price_event_v6(event(BASE + [_GB_AWAY]), now_cut=NOW, push=False, excluded=exc)
    r = next(l for l in legs if (l["route"] or {}).get("class") == "away_ge2")
    assert r["key"] == "450003|2-3+" and r["odds"] == 1.27 and r["theme_fam"] == "Team Goals"
    assert r["p_mkt"] == pytest.approx((1 / 1.27) / (1 / 1.27 + 1 / 3.42))
    assert r["book_as"]["selection_desc"] == "2-3+" and r["p_comb_check"] == "ok"
    assert exc["bounds_pair"] >= 1


def test_goal_bounds_pair_never_overrides_a_listed_ou_line():
    mk = [M("20", "Away O/U", [("Over 1.5", 1.25), ("Under 1.5", 3.60)], "total=1.5"), _GB_AWAY]
    legs = P.price_event_v6(event(BASE + mk), now_cut=NOW, push=False)
    r = next(l for l in legs if (l["route"] or {}).get("class") == "away_ge2")
    assert r["key"] == "450003|2-3+"                                    # best price still booked
    assert r["p_mkt"] == pytest.approx((1 / 1.25) / (1 / 1.25 + 1 / 3.60))   # chance from the O/U line only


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
