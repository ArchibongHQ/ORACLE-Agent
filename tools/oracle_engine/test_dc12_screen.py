"""[2026-10-12] DC12 draw-elimination C6-C9: pass/fail/na matrix + DC12 rank order.

Normative profile only; the reference profile never reaches ``dc12_screen``
(test_reproduce_20261009.py stays exact). Thresholds come from
``contract/method_params.json`` (``dc12``) except hand-computed expectations;
the four new keys (``recent_goals_min`` 2.5, ``combined_draws_max`` 2,
``draw_fair_max`` 0.28, ``fav_fair_max`` 0.62) are read defensively via
``_DC.get``, so the matrix below pins behaviour, not the params source.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import directive_slips as DS
from .directive import METHOD_PARAMS

NOW = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)
DATE = "2026-10-09"
DC, CAPS = METHOD_PARAMS["dc12"], METHOD_PARAMS["caps"]
LAM_HI = dict(home=2.0, away=0.9, total=2.9, fav="home")
OPEN5 = [(2, 1)] * 5                        # goals avg 3.0, scored 5/5, conceded 5/5, 0 draws
WIN5 = [(2, 0)] * 5                         # goals avg 2.0, scored 5/5, conceded 0/5, 0 draws


def _ev(x12=(1.6, 3.8, 5.5), ou=(1.8, 2.0), h2h=None, rh=None, ra=None):
    am = []
    if x12:
        am.append({"name": "1X2", "specifier": "", "outcomes": [
            {"desc": d, "odds": str(o)} for d, o in zip(("Home", "Draw", "Away"), x12)]})
    if ou:
        am.append({"name": "Over/Under", "specifier": "total=2.5", "outcomes": [
            {"desc": "Over 2.5", "odds": str(ou[0])}, {"desc": "Under 2.5", "odds": str(ou[1])}]})
    rows = lambda gs: [{"venue": "home", "gf": a, "ga": b} for a, b in gs]  # noqa: E731
    st = {"recentMatchDetails": {"home": rows(rh or []), "away": rows(ra or [])},
          "h2h": {"matches": h2h or []}}
    return {"eventId": "e", "home": "Alpha City", "away": "Beta Town", "odds": {"allMarkets": am}, "stats": st}


def _meet(n_draws, n=5):
    base = NOW.timestamp() - 86400 * 30
    return [{"uts": base - i * 86400 * 100, "home_team": "Alpha City", "away_team": "Beta Town",
             "home_goals": 1, "away_goals": 1 if i < n_draws else 0} for i in range(n)]


def _check(**kw):
    return DS.dc12_screen(_ev(**kw), LAM_HI, "shin", NOW)["checks"]


# ── C6 goals-volume ────────────────────────────────────────────────────────────
def test_c6_matrix():
    assert _check(rh=OPEN5, ra=OPEN5)["C6"] == "pass"          # avg 3.0 >= 2.5
    assert _check(rh=WIN5, ra=WIN5)["C6"] == "fail"            # avg 2.0 < 2.5
    assert _check(rh=WIN5, ra=OPEN5)["C6"] == "pass"           # pooled avg 2.5 >= 2.5
    assert _check()["C6"] == "na"                              # no rows
    assert _check(rh=WIN5, ra=WIN5[:3])["C6"] == "na"          # <4 rows/side
    half = [(2, 0.5)] * 5                                      # avg exactly 2.5: the boundary passes
    assert _check(rh=half, ra=half)["C6"] == "pass"


# ── C7 shootout-profile ────────────────────────────────────────────────────────
def test_c7_matrix():
    assert _check(rh=OPEN5, ra=OPEN5)["C7"] == "pass"
    assert _check(rh=[(1, 1)] * 5, ra=[(1, 1)] * 5)["C7"] == "pass"   # draws still score+concede
    assert _check(rh=WIN5, ra=WIN5)["C7"] == "fail"                   # conceded 0/5
    assert _check(rh=[(0, 0)] * 5, ra=OPEN5)["C7"] == "fail"          # scored 0/5
    assert _check(rh=WIN5, ra=WIN5[:3])["C7"] == "na"                # rows short
    assert _check()["C7"] == "na"


def test_c7_missing_scores_count_as_not_scored():
    ev = _ev(rh=OPEN5, ra=OPEN5)
    ev["stats"]["recentMatchDetails"]["home"] = [{"venue": "home"}] * 5   # rows present, no gf/ga
    s = DS.dc12_screen(ev, LAM_HI, "shin", NOW)
    assert s["checks"]["C7"] == "fail"      # 0 scored, 0 conceded -- evaluable, not na
    assert s["checks"]["C6"] == "pass"      # C6 pools the scored games (away's avg 3.0); na only ...
    ev["stats"]["recentMatchDetails"]["away"] = [{"venue": "away"}] * 5
    assert DS.dc12_screen(ev, LAM_HI, "shin", NOW)["checks"]["C6"] == "na"  # ... when neither side has one


# ── C8 combined-no-draw ───────────────────────────────────────────────────────
def test_c8_matrix():
    assert _check(h2h=_meet(0), rh=OPEN5, ra=OPEN5)["C8"] == "pass"
    two = [(1, 1), (1, 1), (2, 0), (2, 0), (2, 0)]
    assert _check(rh=WIN5, ra=two)["C8"] == "pass"              # 2 recent draws <= 2 (owner 2026-10-13)
    one = [(1, 1), (2, 0), (2, 0), (2, 0), (2, 0)]
    assert _check(rh=two, ra=one)["C8"] == "fail"               # 3 recent draws > 2
    assert _check(h2h=_meet(1), rh=OPEN5, ra=OPEN5)["C8"] == "pass"   # 1 H2H draw <= 1 (owner 2026-10-14)
    assert _check()["C8"] == "na"                                    # nothing evaluable
    assert _check(h2h=_meet(0))["C8"] == "pass"              # H2H alone suffices when rows short
    assert _check(h2h=_meet(2))["C8"] == "fail"              # 2 H2H draws > 1 still fails


# ── C9 competitive-odds ───────────────────────────────────────────────────────
def test_c9_matrix():
    assert _check(x12=(1.6, 3.8, 5.5))["C9"] == "pass"       # shin ~[0.597, 0.241, 0.162]
    assert _check(x12=(3.0, 3.0, 3.0))["C9"] == "fail"       # fair draw 1/3 > 0.28
    assert _check(x12=(1.25, 5.5, 10.0))["C9"] == "fail"     # home fair 0.764 > 0.62
    assert _check(x12=None)["C9"] == "na"                    # no 1X2 book


def test_c9_honours_devig():
    ev = _ev(x12=(1.5, 4.0, 6.0))                            # proportional home 0.615 <= 0.62 ...
    assert DS.dc12_screen(ev, LAM_HI, "proportional", NOW)["checks"]["C9"] == "pass"
    assert DS.dc12_screen(ev, LAM_HI, "shin", NOW)["checks"]["C9"] == "fail"   # ... shin home 0.633


# ── draw_vote with all nine checks ────────────────────────────────────────────
def _full(passed, **over):
    ch = dict(C1="pass", C2="pass", C3="pass", C4="pass", C5="pass",
              C6="pass", C7="pass", C8="pass", C9="pass")
    ch.update(over)
    return dict(checks=ch, passed=passed)


def test_draw_vote_nine_checks():
    assert DS.draw_vote(_full(True)) == "green"
    assert DS.draw_vote(_full(False, C1="fail")) == "opposing"
    assert DS.draw_vote(_full(False, C8="fail")) == "opposing"     # C8 joins C1-C4
    for k in ("C5", "C6", "C7", "C9"):                            # shape signals: never opposing
        assert DS.draw_vote(_full(False, **{k: "fail"})) == "neutral", k
    assert DS.draw_vote(_full(False, C1="na", C2="na", C3="na", C4="na", C5="na",
                              C6="na", C7="na", C8="na", C9="na")) == "neutral"


# ── DC12 slip: fair_draw asc, then the T chain; 39 cap-walk; type uncapped ────
def _cand(fd, odds=1.5, edge=0.05, key="Double Chance Home or Away"):
    groups = {"SeasonTable": "green", "Recent5": "green", "H2H": "green", "xG": "green", "Draw": "green"}
    return dict(market_id="dc_12", cat="Double Chance", side="Home or Away", type_key=key,
                cap_type="Double Chance|", restricted=False, selectable=True,
                odds=odds, fair=0.65, p=0.65, p_vote=0.65 + edge, edge=0.05, edge_vote=edge,
                groups=dict(groups), green_groups=list(groups), opposing_groups=[], group_share=1.0,
                dc12_screen=dict(checks={}, score=9, evaluable=9, passed=True, fair_draw=fd,
                                 draw_odds=3.8, lambda_total=2.9, fair_over25=0.55))


def _rec(eid, *cands):
    return dict(eventId=eid, labels=dict(goal_rich=False, senior=True, goal_rich_tier=None),
                candidates=list(cands))


def test_dc12_rank_fair_draw_then_chain():
    recs = [_rec("e1", _cand(0.30)), _rec("e2", _cand(0.20)), _rec("e3", _cand(0.25))]
    assert [x["eventId"] for x in DS.build_slip("DC12", recs, DATE)] == ["e2", "e3", "e1"]
    tied = [_rec("e1", _cand(0.20, odds=1.9)), _rec("e2", _cand(0.20, odds=1.5))]
    assert [x["eventId"] for x in DS.build_slip("DC12", tied, DATE)] == ["e2", "e1"]  # T: lower odds first


def test_dc12_one_leg_per_fixture_cap_walk_uncapped():
    recs = [_rec(f"e{i:02d}", _cand(0.20 + i / 1000)) for i in range(40)]
    legs = DS.build_slip("DC12", recs, DATE)
    assert len(legs) == 39                                                   # the booking-code ceiling ...
    assert len({x["eventId"] for x in legs}) == 39                           # ... one leg per fixture ...
    assert all(x["market_id"] == "dc_12" for x in legs)                      # ... past the 12 type cap
    two = _rec("eX", _cand(0.20, odds=1.9, key="Double Chance Home or Away A"),
               _cand(0.20, odds=1.5, key="Double Chance Home or Away B"))
    assert [x["type_key"] for x in DS.build_slip("DC12", [two], DATE)] == ["Double Chance Home or Away B"]


def test_dc12_slip_gates():
    bad_screen = _rec("e1", _cand(0.10))
    bad_screen["candidates"][0]["dc12_screen"] = dict(bad_screen["candidates"][0]["dc12_screen"], passed=False)
    assert DS.build_slip("DC12", [bad_screen], DATE) == []                  # failing screen: no leg
    floor = _rec("e1", _cand(0.10, odds=1.01, edge=0.05))
    assert DS.build_slip("DC12", [floor], DATE) == []                       # odds floor is exclusive (> 1.01)
    neg = _rec("e1", _cand(0.10, edge=-0.01))
    assert DS.build_slip("DC12", [neg], DATE) == []                         # vote edge gate g >= 0
