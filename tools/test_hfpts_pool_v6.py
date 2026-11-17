"""Tests for tools/hfpts_pool_v6.py (spec Set 1: T-A1..T-A6, refunds, tournament)."""
import glob
import gzip
import json
import math
import os

import pytest

from tools import hfpts_pool_v6 as P
from tools import hfpts_selection_engine as H
from tools.hfpts_calibration import fit_maps
from tools.settlement.book_as_grade import has_rule

NOW = "2026-11-11T06:00:00Z"
KO = "2026-11-11T15:00:00Z"


def M(mid, name, outs, spec=None):
    return {"id": mid, "name": name, "desc": name, "specifier": spec,
            "outcomes": [{"desc": d, "odds": str(o)} for d, o in outs]}


def event(markets, eid="sr:match:1", league="Premier League", home="Alpha", away="Beta", stats=True):
    st = None
    if stats:
        rows = [{"gf": 1, "ga": 0}] * 6
        st = {"standings": {"home": {"played": 10}, "away": {"played": 10}},
              "recentMatchDetails": {"home": rows, "away": rows}}
    return {"eventId": eid, "home": home, "away": away, "league": league, "leagueId": "sr:tournament:17",
            "kickoff_utc": KO, "stats": st, "xg": {}, "odds": {"allMarkets": markets}}


BASE = [
    M("1", "1X2", [("Home", 1.80), ("Draw", 3.60), ("Away", 4.50)]),
    M("10", "Double Chance", [("Home or Draw", 1.20), ("Home or Away", 1.30), ("Draw or Away", 2.00)]),
    M("18", "Over/Under", [("Over 2.5", 1.90), ("Under 2.5", 1.90)], "total=2.5"),
    M("29", "GG/NG", [("Yes", 1.80), ("No", 1.95)]),
    M("450004", "Excluded Goals", [("0", 1.08), ("1", 1.25), ("2", 1.36), ("3", 1.25), ("4", 1.10), ("5+", 1.05)]),
    M("450001", "Goal Bounds", [("1-5+", 1.10), ("3", 4.0), ("0-2", 1.95)]),
    M("60200", "1X2 - 1UP", [("Home", 1.40), ("Draw", 9.0), ("Away", 2.2)]),
    M("11", "Draw No Bet", [("Home", 1.30), ("Away", 3.30)]),
]


def legs_of(e, **kw):
    kw.setdefault("push", False)
    legs, members, exc = P.pool_event_v6(e, None, kw.pop("maps", None), NOW, **kw)
    return {l["key"]: l for l in legs}, {m["key"]: m for m in members}, exc


# ---------------------------------------------------------------- T-A1 predicate per rule
def test_pool_predicate_rules():
    legs, members, exc = legs_of(event(BASE))
    assert {"1|1", "1|X", "1|2", "10|1X", "10|12", "10|X2", "18|O|2.5", "29|Yes", "450004|0"} <= set(legs)
    assert "60200|Home" not in legs and exc["excluded_market"] >= 2          # 1UP never in the pool
    assert "450001|3" not in legs and "450001|3" not in members              # single-number bound: no grade rule
    assert exc["no_grade_rule"] >= 1
    assert "450001|1-5+" in members and "450001|1-5+" not in legs            # overlap: routing member only
    assert exc["overlap_member"] >= 1


def test_synthetic_double_chance_is_not_bookable():
    legs, _, exc = legs_of(event([BASE[0]]))
    assert not any(k.startswith("10|") for k in legs) and exc["not_bookable"] == 3


def test_fixture_checks_started_banned():
    e = event(BASE)
    legs, _, exc = P.pool_event_v6(e, None, None, "2026-11-11T15:00:00Z", push=False)
    assert legs == [] and exc["started"] > 0
    legs, _, exc = P.pool_event_v6(e, None, None, NOW, banned=["sr:match:1"], push=False)
    assert legs == [] and exc["banned"] > 0


def test_entity_mismatch_excluded(monkeypatch):
    monkeypatch.setattr(H, "entity_gate", lambda e: "home: listed 'Alpha' vs stats 'Gamma'")
    legs, _, exc = legs_of(event(BASE))
    assert legs == {} and exc["entity_mismatch"] > 0


def test_suspended_outcome_and_overround_cap_drop_the_market():
    mk = [M("18", "Over/Under", [("Over 2.5", 1.90), ("Under 2.5", 1.0)], "total=2.5"),   # Under suspended
          M("29", "GG/NG", [("Yes", 1.40), ("No", 1.60)])]                              # sum 1.339 > 1.25
    legs, _, exc = legs_of(event(mk))
    assert legs == {} and exc["no_partner"] == 3          # Over 2.5 (Under suspended) + both BTTS outcomes


def test_senior_split_women_thin_nostats():
    assert legs_of(event(BASE))[0]["1|1"]["senior"] is True
    w = legs_of(event(BASE, league="Premier League Women"))[0]["1|1"]
    assert w["women"] and not w["senior"]
    y = legs_of(event(BASE, home="Alpha U21"))[0]["1|1"]
    assert y["volatile"] and not y["senior"]
    n = legs_of(event(BASE, stats=False))[0]["1|1"]
    assert n["no_stats"] and n["thin"] and not n["senior"]


# ---------------------------------------------------------------- T-A2 k / partner table
def test_k_table():
    legs, _, _ = legs_of(event(BASE))
    assert abs(sum(legs[f"1|{c}"]["p_mkt"] for c in "1X2") - 1) < 1e-9
    assert abs(sum(legs[f"10|{c}"]["p_mkt"] for c in ("1X", "12", "X2")) - 2) < 1e-9      # DC k=2
    eg = [legs[f"450004|{d}"]["p_mkt"] for d in ("0", "1", "2", "3", "4", "5+")]
    assert abs(sum(eg) - 5) < 1e-9                                                       # k = len - 1
    q = [1 / x for x in (1.08, 1.25, 1.36, 1.25, 1.10, 1.05)]
    assert legs["450004|0"]["p_mkt"] == pytest.approx(q[0] / sum(q) * 5)


def test_excluded_goals_needs_the_full_number_set():
    mk = [M("450004", "Excluded Goals", [("0", 1.08), ("2", 1.36), ("5+", 1.05)])]
    legs, _, exc = legs_of(event(mk))
    assert legs == {} and exc["no_partner"] == 3


# ---------------------------------------------------------------- T-A3 identity families
def _maps():
    rows = [("totals", 0.5 + 0.004 * i, i % 3 != 0, f"e{i}") for i in range(100)]
    rows += [("btts", 0.5, i % 2 == 0, f"b{i}") for i in range(100)]
    m = fit_maps(rows, min_fixtures=10, min_top_rows=1, as_of="2026-11-10", n_days=7)
    m["pooled"] = {"kind": "logit", "params": [0.5, 1.0], "source": "own", "top": "own"}
    m["families"]["totals"] = {"kind": "logit", "params": [0.5, 1.0], "source": "own", "top": "own"}
    m["families"]["btts"] = {"kind": "logit", "params": [0.5, 1.0], "source": "own", "top": "own"}
    return m


def test_btts_and_multiscore_identity_others_mapped():
    ms = M("551", "Multiscores", [(d, 9.0) for d in ("1:0, 2:0 or 3:0", "0:1, 0:2 or 0:3", "4:0, 5:0 or 6:0",
                                                     "0:4, 0:5 or 0:6", "2:1, 3:1 or 4:1", "1:2, 1:3 or 1:4",
                                                     "3:2, 4:2, 4:3 or 5:1", "2:3, 2:4, 3:4 or 1:5",
                                                     "Other Homewin", "Other Awaywin", "Draw")])
    legs, _, _ = legs_of(event(BASE + [ms]), maps=_maps())
    for k in ("29|Yes", "551|Draw"):
        assert legs[k]["p_hat"] == legs[k]["p_mkt"] and legs[k]["p_hat_source"] == "identity_family"
    assert legs["551|Draw"]["family"] == "multiscore" and legs["551|Draw"]["fam"] == "Multiscores"
    t = legs["18|O|2.5"]
    assert t["p_hat_source"] == "map" and t["p_hat"] > t["p_mkt"]
    assert t["ev"] == pytest.approx(t["p_hat"] * t["odds"] - 1)


# ---------------------------------------------------------------- T-A4 fail-open
def test_no_maps_means_plain_devig_and_evidence_unchanged():
    """Owner decision 40: stale or missing maps -> p_hat = de-vigged price ('devig'); evidence does not depend on maps."""
    legs, _, _ = legs_of(event(BASE))
    t = legs["18|O|2.5"]
    assert t["p_hat"] == t["p_mkt"] and t["p_hat_source"] == "devig"
    assert t["evidence"]["sources"] == ["sr_standings", "sr_form"] and t["evidence_ok"] is True
    assert legs_of(event(BASE), maps=_maps())[0]["18|O|2.5"]["evidence_ok"] is True


# ---------------------------------------------------------------- T-A5 has_rule
@pytest.mark.parametrize("ba,ok", [
    ({"market_name": "Over/Under", "specifier": "total=2.5", "selection_desc": "Over 2.5"}, True),
    ({"market_name": "Goal Bounds", "specifier": "", "selection_desc": "1-5+"}, True),
    ({"market_name": "Goal Bounds", "specifier": "", "selection_desc": "3"}, False),
    ({"market_name": "Multigoals", "specifier": "", "selection_desc": "1-3"}, True),         # v7 phase 2 rule
    ({"market_name": "Multiscores", "specifier": "", "selection_desc": "Draw"}, True),
    ({"market_name": "1st Half - 1X2", "specifier": "", "selection_desc": "Home"}, True),     # v7 phase 2 rule
    ({"market_name": "1X2", "specifier": "", "selection_desc": "Nobody"}, False),
    ({"market_name": "Draw No Bet", "specifier": "", "selection_desc": "Home"}, True),
    (None, False),
])
def test_has_rule(ba, ok):
    assert has_rule(ba) is ok


# ---------------------------------------------------------------- refunds (decision 32)
def test_push_leg_unpriced_excluded_when_module_cannot_price():
    legs, _, exc = legs_of(event(BASE), push={})
    assert "11|home" not in legs and exc["push_unpriced"] == 2


def test_push_leg_without_module_is_priced_as_no_refund():
    legs, _, _ = legs_of(event(BASE), push=False)
    d = legs["11|home"]
    assert d["push_capable"] and d["p_push"] == 0 and d["p_win"] == d["p_notlose"] == d["p_hat"]


def test_push_leg_refund_maths():
    legs, _, _ = legs_of(event(BASE), push={"11|home": {"p_win": 0.5, "p_push": 0.25, "source": "grid"}})
    d = legs["11|home"]
    q = (1 / 1.30) / (1 / 1.30 + 1 / 3.30)
    assert d["p_mkt"] == pytest.approx(q)                       # conditional on no refund
    assert d["p_push"] == 0.25 and d["p_win"] == pytest.approx(d["p_hat"] * 0.75)
    assert d["p_notlose"] == pytest.approx(d["p_win"] + 0.25)
    assert d["ev"] == pytest.approx(1.30 * d["p_win"] + 0.25 - 1)
    assert d["push_source"] == "grid" and "11|away" not in legs


def test_non_push_leg_refund_fields_and_tournament():
    d = legs_of(event(BASE))[0]["1|1"]
    assert d["p_push"] == 0 and d["p_win"] == d["p_notlose"] == d["p_hat"]
    assert d["tournament"] == "sr:tournament:17"
    for f in ("eventId", "key", "fam", "theme_fam", "family", "mid", "selection", "odds", "book_as", "p_mkt",
              "p_power", "p_shin", "p_hat", "p_hat_source", "ev", "cost", "dog_or_draw", "route", "home", "away",
              "league", "ko", "women", "volatile", "thin", "no_stats", "senior", "fd", "evidence", "evidence_ok",
              "p_comb", "push", "p_stats", "srcs", "W", "sd", "n_src", "tier", "synthetic", "score_cand",
              "score_acca"):
        assert f in d, f


def test_real_push_module_contract_if_present():
    pytest.importorskip("tools.hfpts_push")
    legs, _, exc = P.pool_event_v6(event(BASE), None, None, NOW)       # real lookup: priced or push_unpriced
    keys = {l["key"] for l in legs}
    assert ("11|home" in keys) or exc["push_unpriced"] >= 1


# ---------------------------------------------------------------- favourite / underdog-draw
def test_fav_side_and_dog_or_draw():
    e = event(BASE)
    assert P.fav_side(e) == "home" and P.fav_side(event([])) is None
    dog = {k: P.dog_or_draw(k, "home") for k in (
        "1|1", "1|X", "1|2", "10|1X", "10|X2", "10|12", "11|away", "11|home", "16|away|0.5", "16|home|-1",
        "34|Yes", "33|Yes", "51|Yes", "857|2.5|Yes", "854|2.5|Yes", "858|2.5|No", "35|Draw & yes",
        "547|Home/Draw & Over 1.5", "547|Draw/Away & Over 1.5", "18|O|2.5", "63|X2", "551|Draw")}
    assert dog == {"1|1": False, "1|X": True, "1|2": True, "10|1X": False, "10|X2": True, "10|12": False,
                   "11|away": True, "11|home": False, "16|away|0.5": True, "16|home|-1": False, "34|Yes": True,
                   "33|Yes": False, "51|Yes": True, "857|2.5|Yes": True, "854|2.5|Yes": False,
                   "858|2.5|No": False, "35|Draw & yes": True, "547|Home/Draw & Over 1.5": False,
                   "547|Draw/Away & Over 1.5": True, "18|O|2.5": False, "63|X2": True, "551|Draw": False}
    assert P.dog_or_draw("10|1X", "away") is True and P.dog_or_draw("1|1", None) is True
    assert P.dog_or_draw("18|O|2.5", None) is False


# ---------------------------------------------------------------- evidence (section D)
def test_evidence_rule_interim_and_switch():
    ev = {"rule": "v6-interim-1", "min_sources": 2, "p_hat_source": "map", "sources": ["sr_form", "xg"]}
    assert P.evidence_ok(ev, True) is True
    assert P.evidence_ok(ev, False) is False
    assert P.evidence_ok(dict(ev, sources=["xg", "injuries"]), True) is False         # needs fd or sr_form
    assert P.evidence_ok(dict(ev, sources=["fd"]), True) is False                     # < 2 sources
    assert P.evidence_ok(dict(ev, p_hat_source="devig"), True) is True              # maps never matter
    assert P.evidence_ok(dict(ev, stats_present=True), False) is True                 # non-senior with stats
    assert P.evidence_ok(dict(ev, stats_present=False), False) is False
    assert P.evidence_ok(dict(ev, rule="v6-desk-1"), True) is False                   # no desk yet
    desk = {"hard_flags": [], "stats_n": 3, "analysis_n": 1, "facts": [{"url_fetched": True}]}
    assert P.evidence_ok(dict(ev, rule="v6-desk-1", desk=desk), True) is True
    assert P.evidence_ok(dict(ev, rule="nonsense"), True) is False


def test_leg_evidence_block_and_ok_with_maps():
    legs, _, _ = legs_of(event(BASE), maps=_maps(), fd={"elo": 1})
    t = legs["18|O|2.5"]
    assert t["evidence"]["sources"] == ["sr_standings", "sr_form", "fd"] and t["evidence"]["fd_matched"]
    assert t["evidence_ok"] is True
    assert legs_of(event(BASE), maps=_maps(), evidence={"rule": "v6-desk-1"})[0]["18|O|2.5"]["evidence_ok"] is False


# ---------------------------------------------------------------- cost
def test_cost_of_family_pooled_none():
    costs = {"families": {"totals": {"[1.8,2.2)": {"n": 300, "ret": -0.03}}}, "pooled": {"[1.8,2.2)": {"n": 900, "ret": -0.05}}}
    assert P.cost_of(costs, "totals", 1.9) == {"band": "[1.8,2.2)", "ret": -0.03, "n": 300, "source": "own"}
    assert P.cost_of(costs, "btts", 1.9)["source"] == "pooled"
    assert P.cost_of(None, "btts", 1.9) == {"band": "[1.8,2.2)", "ret": None, "n": 0, "source": "none"}
    assert P.band_of(5.0) == "[3,inf)" and P.band_of(1.0) == "[1,1.2)"


# ---------------------------------------------------------------- T-A6 corners
def _snapshot():
    root = r"C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp\fixtures\archive"
    files = sorted(glob.glob(os.path.join(root, "sportybet_2026-11-1*_*.json.gz")))
    if not files:
        pytest.skip("no real snapshot on this machine")
    with gzip.open(files[-1], "rt", encoding="utf-8") as f:
        d = json.load(f)
    return d["events"] if isinstance(d, dict) else d


def test_corner_sels_match_engine_keys_and_book_as():
    n = 0
    for e in _snapshot():
        try:
            c = H.build_ctx(e)
        except Exception:
            continue
        eng = H.corner_selections(c)
        if not eng:
            continue
        mine = {s["key"]: s for s in P.corner_sels_v6(e)}
        for s in eng:
            assert s["key"] in mine and mine[s["key"]]["book_as"] == s["book_as"] and mine[s["key"]]["fam"] == s["fam"]
            n += 1
        extra = [s for k, s in mine.items() if k not in {x["key"] for x in eng}]
        assert all(s["push"] for s in extra)                     # only the added whole lines differ
    if not n:
        pytest.skip("no fixture with corner history in the snapshot")


def test_corner_sels_synthetic_whole_line_is_push():
    mk = [M("166", "Corners - Over/Under", [("Over 9.5", 1.9), ("Under 9.5", 1.9)], "total=9.5"),
          M("166", "Corners - Over/Under", [("Over 10", 2.1), ("Under 10", 1.7)], "total=10"),
          M("900300", "Home Team Total Corners", [("Over 4.5", 1.8), ("Under 4.5", 2.0)], "total=4.5"),
          M("165", "Corner Handicap", [("Home (-1.5)", 1.9), ("Away (+1.5)", 1.9)], "hcp=-1.5")]
    s = {x["key"]: x for x in P.corner_sels_v6(event(mk))}
    assert set(s) == {"166|O|9.5", "166|U|9.5", "166|O|10", "166|U|10", "900300|O|4.5", "900300|U|4.5",
                      "165|home|-1.5", "165|away|1.5"}
    assert s["166|O|10"]["push"] and not s["166|O|9.5"]["push"]
    assert s["165|away|1.5"]["book_as"]["selection_desc"] == "Away (+1.5)"


def test_real_snapshot_pool_runs_and_every_leg_is_gradeable():
    evs = _snapshot()[:40]
    for e in evs:
        for l in P.price_event_v6(e, now_cut=None, push=False):
            assert has_rule(l["book_as"]) and l["odds"] > 1 and 0 < l["p_hat"] < 1
            assert l["book_as"]["market_name"] not in P.EXCLUDED_MARKETS
            assert math.isfinite(l["ev"])


def test_identity_families_are_evidence_eligible():
    """Owner call 2026-11-12: BTTS / Multiscore legs (identity p_hat) pass the gate like mapped legs."""
    ev = {"rule": "v6-interim-1", "min_sources": 2, "p_hat_source": "identity_family", "sources": ["sr_form", "xg"]}
    assert P.evidence_ok(ev, True) is True
    legs, _, _ = legs_of(event(BASE), maps=_maps(), fd={"elo": 1})
    assert legs["29|Yes"]["p_hat_source"] == "identity_family" and legs["29|Yes"]["evidence_ok"] is True
    legs, _, _ = legs_of(event(BASE), maps=None, fd={"elo": 1})        # identity even without maps
    assert legs["29|Yes"]["evidence_ok"] is True and legs["18|O|2.5"]["evidence_ok"] is True


def test_multiscore_market_uses_its_wider_overround_cap():
    descs = ("1:0, 2:0 or 3:0", "0:1, 0:2 or 0:3", "4:0, 5:0 or 6:0", "0:4, 0:5 or 0:6", "2:1, 3:1 or 4:1",
             "1:2, 1:3 or 1:4", "3:2, 4:2, 4:3 or 5:1", "2:3, 2:4, 3:4 or 1:5", "Other Homewin", "Other Awaywin", "Draw")
    ms = M("551", "Multiscores", [(d, 11 / 1.31) for d in descs])                 # overround 1.31 > 1.25
    legs, _, _ = legs_of(event([ms]))
    assert len(legs) == 11 and legs["551|Draw"]["p_mkt"] == pytest.approx(1 / 11)
    ms = M("551", "Multiscores", [(d, 11 / 1.45) for d in descs])
    assert legs_of(event([ms]))[0] == {}


def test_q_is_p_hat_or_p_notlose_for_refund_legs():
    legs, _, _ = legs_of(event(BASE), push={"11|home": {"p_win": 0.5, "p_push": 0.25, "source": "grid"}})
    assert legs["1|1"]["q"] == legs["1|1"]["p_hat"]
    d = legs["11|home"]
    assert d["q"] == pytest.approx(d["p_notlose"]) and d["q"] > d["p_hat"] * 0.75


def test_women_youth_reserve_legs_stay_in_pool_flagged_non_senior():
    """Decision 37: non-senior legs are never cut; senior False, evidence-eligible when stats are present."""
    for kw in ({"league": "Premier League Women"}, {"home": "Alpha U21"}, {"home": "Alpha Reserves"}):
        legs, _, _ = legs_of(event(BASE, **kw))
        assert legs and all(l["senior"] is False for l in legs.values())
        assert legs["18|O|2.5"]["evidence_ok"] is True and "q" in legs["18|O|2.5"]
    legs, _, _ = legs_of(event(BASE, stats=False))
    assert legs and legs["18|O|2.5"]["evidence_ok"] is False          # no stats: no sources


def test_pool_has_no_odds_ceiling():
    legs, _, _ = legs_of(event(BASE))
    assert legs["1|2"]["odds"] == 4.5 and legs["1|X"]["odds"] == 3.6    # far above the 2.50 / 3.00 slip bands


def test_favourite_result_or_goals_no_side_is_dog_or_draw():
    """'<favourite> or ...' No = the favourite does not win (sr:match:76638868: 854/855/860 No, home favourite)."""
    for k in ("854|2.5|No", "855|2.5|No", "860|No"):
        assert P.dog_or_draw(k, "home") is True and P.dog_or_draw(k, "away") is False
    for k in ("858|2.5|No", "859|2.5|No", "862|No"):
        assert P.dog_or_draw(k, "away") is True and P.dog_or_draw(k, "home") is False
    assert P.dog_or_draw("856|2.5|No", "home") is False and P.dog_or_draw("854|2.5|Yes", "home") is False
