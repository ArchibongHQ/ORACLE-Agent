"""[2026-10-12] METHOD_VERSION 2026-10-12.2 — spec §18 (eleven slips, DC12 screen)
and §19 (selection-bias corrections), one block per rule.

Normative profile only; the reference profile keeps its 2026-10-09 behaviour
(test_reproduce_20261009.py stays exact). Constants come from
contract/method_params.json except hand-computed expectations.
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pytest

from . import directive_audit as DA
from . import directive_select as D
from . import directive_slips as DS
from . import slate_calibration as SC
from .directive import METHOD_PARAMS, METHOD_VERSION

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
NOW = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)
EARLY = datetime(2026, 10, 9, 8, 0, tzinfo=timezone.utc)       # MORNING slip needs fixtures still to play
DATE = "2026-10-09"
SL, DC, G, CAPS = METHOD_PARAMS["slips"], METHOD_PARAMS["dc12"], METHOD_PARAMS["gates"], METHOD_PARAMS["caps"]


def _events():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


@pytest.fixture(scope="module")
def run():
    return D.run_method(_events(), NOW, profile="normative", method_state=None, date=DATE)


@pytest.fixture(scope="module")
def early_run():
    return D.run_method(_events(), EARLY, profile="normative", method_state=None, date=DATE)


@pytest.fixture(scope="module")
def ref_run():
    return D.run_method(_events(), NOW, profile="reference")


def _cand(res, leg):
    rec = next(r for r in res["records"] if r["eventId"] == leg["eventId"])
    return rec, next(c for c in rec["candidates"] if c["type_key"] == leg["type_key"])


def _ko_min(rec):
    d = datetime.fromisoformat(rec["kickoff_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
    return d.hour * 60 + d.minute


# ── versions / params / reference ────────────────────────────────────────────
def test_version_and_params():
    assert METHOD_VERSION == METHOD_PARAMS["METHOD_VERSION"] == "2026-10-14.1"     # WP1 (BHU15_NO slip, banker gate, fh_o05/ou_o05, narrowed Under) + goal fixes
    assert DS.ELEVEN_KINDS == ("ELITE", "GOALS_RICH", "OVER15", "AH", "INSURANCE", "MORNING", "EVENING", "LONGSHOTS",
                               "RANDOM", "GOALS_FAV", "DC12", "BHU15_NO")
    assert DS.KINDS == ("ELITE", "GOALS_RICH", "OVER15", "AH", "INSURANCE", "MORNING", "EVENING", "LONGSHOTS",
                        "RANDOM", "GOALS_FAV", "DC12", "CORNERS", "BHU15_NO")
    assert SL["max_legs"] == CAPS["max_picks"] == 39 and SL["low_odds_floor"] == 1.01
    ref = METHOD_PARAMS["reference_profile"]
    for k in ("eleven_slips", "dc12", "identity_votes", "strength_gap", "odds_floor_goalrich_over",
              "km_lowest_odds", "kf_market_chance"):
        assert ref[k] is False, k
    assert ref["ev_gate_picks"] is True and METHOD_PARAMS["benter"]["ev_gate_picks"] is False


def test_reference_profile_unchanged(ref_run):
    cfg = D._profile_cfg("reference")
    for k in ("eleven", "dc12", "identity_votes", "strength_gap", "odds_floor_goalrich_over", "km_lowest_odds",
              "kf_market_chance"):
        assert not cfg[k], k
    assert set(ref_run["slips"]) == {"BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL"}
    assert "board" not in ref_run and "slips_meta" not in ref_run and "kappa" not in ref_run["calibration"]
    assert ref_run["recalibration"] is None
    for r in ref_run["records"]:
        assert "lambda" not in r and "kappa" not in (r["calibration"] or {})
        for c in r["candidates"]:
            assert not {"dc12_screen", "slip_pool_only", "goal_pref", "ev_gate_applies", "slips"} & set(c)
            assert G["odds_min"] <= c["odds"] <= G["odds_max"]


# ── §18.1 / §18.2 the eleven slips ───────────────────────────────────────────
def test_eleven_keys_and_meta(run):
    assert set(run["slips"]) == set(DS.KINDS)
    assert run["method"]["eleven_slips"] is True and run["board"] is not None
    for kind, legs in run["slips"].items():
        m = run["slips_meta"][kind]
        assert m["max_legs"] == 39 and m["legs"] == m["n_legs"] == len(legs) and m["book_by_default"] is True
        assert m["description"] == DS.DESCRIPTIONS[kind]
        if not legs:
            assert m["fair_joint"] is m["p_joint"] is m["total_odds"] is None
            continue
        assert m["fair_joint"] == pytest.approx(math.prod(x["fair"] for x in legs), rel=1e-12)
        assert m["p_joint"] == pytest.approx(math.prod(x["p"] for x in legs), rel=1e-12)
        assert m["total_odds"] == pytest.approx(math.prod(x["odds"] for x in legs), rel=1e-12)


def _check_shared(res, kind, legs):
    assert len(legs) <= 39
    assert len({x["eventId"] for x in legs}) == len(legs)                 # one leg per fixture per slip
    n: dict = {}
    for leg in legs:
        rec, c = _cand(res, leg)
        floor = SL["low_odds_floor"] if kind in ("OVER15", "GOALS_FAV", "DC12") else G["odds_min"]
        assert not c["restricted"] and c["selectable"] and not c.get("ah_blocked")
        assert abs(c["p_vote"] - c["fair"]) <= G["veto_abs_gap"] and floor <= c["odds"] <= G["odds_max"]
        assert leg["g"] == pytest.approx(c["p_vote"] - c["fair"], abs=1e-15)
        assert c["slips"].count(kind) == 1                                # membership stamped on the candidate
        if not DS.type_cap_exempt(kind, c["market_id"]):
            n[c["cap_type"]] = n.get(c["cap_type"], 0) + 1
    assert max(n.values(), default=0) <= CAPS["max_same_market_per_slip"]


def _legs(res, kind):
    return [_cand(res, leg) for leg in res["slips"][kind]]


def test_every_slip_shared_rules(run, early_run):
    for res in (run, early_run):
        for kind, legs in res["slips"].items():
            if kind in DS.ELEVEN_KINDS:            # CORNERS legs trace to record.corners (test_method_amendments_20.py)
                _check_shared(res, kind, legs)


def test_elite(run):
    legs = _legs(run, "ELITE")
    assert legs
    for rec, c in legs:
        assert len(c["groups"]) >= 2 and len(c["green_groups"]) == len(c["groups"]) and not c["opposing_groups"]
        assert c["p_vote"] >= 0.70 and c["p_vote"] - c["fair"] >= 0.05 and c["odds"] <= 1.65
        assert not rec["labels"].get("cup")                            # WP8: no cup fixtures
        assert DS.elite_exclusion(c, rec) is None                      # WP8: WP3 consistency pass
    odds = [c["odds"] for _, c in legs]
    assert odds == sorted(odds)                                           # rank: odds ascending first


def test_goals_rich(run):
    for rec, c in _legs(run, "GOALS_RICH"):
        assert rec["labels"]["goal_rich"]
        ok = (c["cat"] == "Over/Under" and c["side"] in ("Over 0.5", "Over 2.5", "Over 3", "Over 3.5")) or (
            c["cat"] in ("Home O/U", "Away O/U") and c["side"].startswith("Over")) or (
            c["market_id"] in ("ou_o05", "fh_o05"))  # WP1: the low goal-rich Overs join the rich slip
        assert ok and c["p_vote"] - c["fair"] >= G["edge_min"]


def test_over15(run):
    legs = _legs(run, "OVER15")
    assert legs
    for rec, c in legs:
        assert rec["labels"]["goal_rich"]
        assert c["market_id"] in ("ou_o15", "ou_o05", "fh_o05", "ou_o2", "bhu15_no") and c["p_vote"] >= c["fair"]
    assert any(c["odds"] < G["odds_min"] for _, c in legs)               # the 1.01 floor is used


def test_ah(run):
    gs = []
    for rec, c in _legs(run, "AH"):
        assert c["cat"] == "Asian Handicap" and c["p_vote"] - c["fair"] >= G["edge_min"]
        gs.append(c["p_vote"] - c["fair"])
    assert gs == sorted(gs, reverse=True)                                 # rank: g descending first


def test_insurance(run):
    allowed = {"2nd Half - Double Chance", "2nd Half - Draw No Bet", "Double Chance", "Draw No Bet", "1X2",
               "Home Team Or Over", "Away Team Or Over", "Draw Or Over"}
    for rec, c in _legs(run, "INSURANCE"):
        assert (c["cat"] in allowed or (c["cat"] == "2nd Half - 1X2" and c["side"] == "Draw")
                or c["market_id"] == "bhu15_no")
        assert c["p_vote"] - c["fair"] >= G["edge_min"] and not c["restricted"]


def test_morning_evening(early_run):
    m, e = _legs(early_run, "MORNING"), _legs(early_run, "EVENING")
    assert m and e
    assert all(600 <= _ko_min(r) < 840 for r, _ in m) and all(_ko_min(r) >= 840 for r, _ in e)
    for legs in (m, e):
        gs = [c["p_vote"] - c["fair"] for _, c in legs]
        assert min(gs) >= G["edge_min"] and gs == sorted(gs, reverse=True)


def test_longshots(run):
    ls = SL["longshots"]
    assert (ls["odds_min"], ls["odds_max"], ls["g_min"], ls["dq_min"]) == (1.60, 2.60, 0.05, 0.70)  # WP2 caps
    for rec, c in _legs(run, "LONGSHOTS"):
        assert ls["odds_min"] <= c["odds"] <= ls["odds_max"] and c["p_vote"] - c["fair"] >= ls["g_min"]
        assert rec["dq"]["score"] >= ls["dq_min"] and DS.longshot_reason(c, rec) is None


# ── WP2 LONGSHOTS caps + WP8 Elite tightening (unit, no fixtures) ─────────────
def _longshots_rec(dq=0.85):
    return dict(eventId="e-wp2", labels=dict(goal_rich=False, senior=True),
                dq=dict(score=dq), kickoff_utc="2026-10-09T15:00:00Z")


def _longshots_c(odds=1.90, g=0.06):
    return dict(market_id="x12_h", cat="1X2", side="Home", cap_type="1X2|", type_key="1X2 Home",
                restricted=False, selectable=True, odds=odds, fair=0.60 - g, p=0.60, p_vote=0.60,
                edge_vote=g, edge=g,
                groups={"SeasonTable": "green", "Recent5": "green"}, green_groups=["SeasonTable", "Recent5"],
                opposing_groups=[], group_share=1.0)


def test_longshots_caps_unit():
    rec = _longshots_rec()
    keep = _longshots_c()                                                # genuine 1.9x mispricing with edge: kept
    assert DS.longshot_reason(keep, rec) is None and DS.qualifies("LONGSHOTS", keep, rec)
    assert DS.longshot_reason(dict(keep, odds=3.13), rec) == "LONG_ODDS"  # 3.13 refused (cap 2.60)
    assert not DS.qualifies("LONGSHOTS", dict(keep, odds=3.13), rec)
    assert DS.longshot_reason(dict(keep, odds=2.60), rec) is None        # boundary passes
    assert DS.longshot_reason(dict(keep, odds=2.61), rec) == "LONG_ODDS"
    assert DS.longshot_reason(dict(keep, edge_vote=0.04, edge=0.04), rec) == "LONG_EDGE"
    assert DS.longshot_reason(keep, _longshots_rec(dq=0.65)) == "LONG_DQ"  # thin data refused
    assert DS.longshot_reason(keep, dict(eventId="e", labels={})) == "LONG_DQ"  # missing DQ refused


def _elite_c(**kw):
    c = dict(market_id="dnb_h", cat="Draw No Bet", side="Home", cap_type="Draw No Bet|",
             type_key="Draw No Bet Home", restricted=False, selectable=True, odds=1.50, fair=0.69,
             p=0.75, p_vote=0.75, edge_vote=0.06, edge=0.06,
             groups={"SeasonTable": "green", "Recent5": "green"}, green_groups=["SeasonTable", "Recent5"],
             opposing_groups=[], group_share=1.0)
    c.update(kw)
    return c


def _elite_rec(cup=False, dq=0.9):
    return dict(eventId="e-wp8", labels=dict(goal_rich=False, senior=True, cup=cup),
                league="FA Cup" if cup else "Premier League",
                dq=dict(score=dq), kickoff_utc="2026-10-09T15:00:00Z")


def test_elite_cup_refused_unit():
    c = _elite_c()
    assert DS.elite_exclusion(c, _elite_rec()) is None and DS.qualifies("ELITE", c, _elite_rec())
    assert DS.elite_exclusion(c, _elite_rec(cup=True)) == DS.CUP_FIXTURE
    assert not DS.qualifies("ELITE", c, _elite_rec(cup=True))            # cup leg refused


def test_elite_consistency_unit():
    rec = _elite_rec()
    assert DS.qualifies("ELITE", _elite_c(), rec)                        # non-goals leg unaffected
    bad = _elite_c(market_id="tth_o15", goal_slip_exclusion="CONSISTENCY")  # WP3-refused team total
    assert DS.elite_exclusion(bad, rec) == "CONSISTENCY"
    assert not DS.qualifies("ELITE", bad, rec)


def test_slips_no_fill_empty():
    # WP2 no-fill: builders return qualifying legs only — never padded, empty OK.
    only_long = _longshots_c(odds=3.13, g=0.10)
    assert DS.build_slip("LONGSHOTS", [dict(_longshots_rec(), candidates=[only_long])], DATE) == []
    cup_leg = _elite_c()
    assert DS.build_slip("ELITE", [dict(_elite_rec(cup=True), candidates=[cup_leg])], DATE) == []
    kept = DS.build_slip("LONGSHOTS", [dict(_longshots_rec(), candidates=[_longshots_c()])], DATE)
    assert len(kept) == 1 and kept[0]["odds"] == 1.90                    # genuine edge kept, not dropped


def test_goals_fav(run):
    legs = _legs(run, "GOALS_FAV")
    assert legs
    for rec, c in legs:
        lam = rec["lambda"]
        fav = "home" if lam["home"] >= lam["away"] else "away"
        assert lam[fav] > 2.0 or lam["home"] + lam["away"] > 2.5
        assert c["market_id"] in ("ou_o15", "ou_o05", "tth_o05" if fav == "home" else "tta_o05")
        assert 1.01 <= c["odds"] < 1.20 and c["p_vote"] >= c["fair"]


def test_dc12_slip(run):
    for rec, c in _legs(run, "DC12"):
        assert c["market_id"] == "dc_12" and c["odds"] > DC["odds_min_exclusive"] and c["dc12_screen"]["passed"]
        assert c["p_vote"] >= c["fair"]
    fd = [c["dc12_screen"]["fair_draw"] for _, c in _legs(run, "DC12")]
    assert fd == sorted(fd)


def test_slips_are_complete_and_ranked(run, early_run):
    """Each slip holds, in rank order, the best qualifying candidate of every qualifying fixture (unless
    the 39 limit or the type cap stops it)."""
    for res in (run, early_run):
        for kind in DS.ELEVEN_KINDS:                                   # CORNERS: test_method_amendments_20.py
            want = DS.build_slip(kind, res["records"], DATE)
            assert [(x["eventId"], x["type_key"]) for x in res["slips"][kind]] == \
                   [(x["eventId"], x["type_key"]) for x in want]
            keys = [DS.rank_key(kind, _cand(res, leg)[1], _cand(res, leg)[0], DATE) for leg in res["slips"][kind]]
            assert keys == sorted(keys)
            if len(want) < 39 and kind in ("OVER15", "GOALS_FAV"):          # uncapped: every fixture
                q = {r["eventId"] for r in res["records"]
                     if any(DS.in_pool(c, kind) and DS.qualifies(kind, c, r) for c in r["candidates"])}
                assert q == {x["eventId"] for x in want}


def test_floor_exemption_only_slips_3_10_and_11():
    c = dict(restricted=False, selectable=True, edge_vote=0.02, odds=1.15)
    assert DS.in_pool(c, "GOALS_FAV") and DS.in_pool(c, "DC12")
    assert DS.in_pool(dict(c, odds=1.25), "OVER15")  # OVER15 floor is 1.20 (WP1 narrow window)
    for kind in DS.KINDS:
        if kind not in ("OVER15", "GOALS_FAV", "DC12"):
            assert not DS.in_pool(c, kind), kind
    assert not DS.in_pool(dict(c, odds=1.005), "OVER15")
    assert not DS.in_pool(dict(c, odds=1.30, edge_vote=0.16), "OVER15")      # veto still applies


def test_goal_rich_gating():
    c = dict(market_id="ou_o25", cat="Over/Under", side="Over 2.5", edge_vote=0.05, odds=1.8, p_vote=0.6)
    rec = dict(eventId="e", labels=dict(goal_rich=True, senior=True))
    assert DS.qualifies("GOALS_RICH", c, rec)
    assert not DS.qualifies("GOALS_RICH", c, dict(rec, labels=dict(goal_rich=False, senior=True)))
    o15 = dict(c, market_id="ou_o15", side="Over 1.5", edge_vote=0.0, odds=1.35)
    assert DS.qualifies("OVER15", o15, rec)
    assert not DS.qualifies("OVER15", o15, dict(rec, labels=dict(goal_rich=False, senior=True)))
    assert not DS.qualifies("GOALS_RICH", dict(c, side="Over 1.5"), rec)


def test_random_determinism_and_weight(run):
    h = hashlib.sha256(b"2026-10-09|e1|Over/Under Over 2.5").hexdigest()[:13]
    assert DS.random_u(DATE, "e1", "Over/Under Over 2.5") == pytest.approx(int(h, 16) / 16 ** 13, abs=1e-15)
    c = dict(fair=0.5, group_share=0.5, type_key="Over/Under Over 2.5")
    k = DS.random_key(DATE, "e1", c)
    assert k == pytest.approx(math.log(DS.random_u(DATE, "e1", c["type_key"])) / (0.5 * 1.5), abs=1e-15)
    # a heavier weight pulls the (negative) key toward 0, i.e. it is drawn earlier
    assert DS.random_key(DATE, "e1", dict(c, fair=0.8)) > k
    again = DS.build_slip("RANDOM", run["records"], DATE)
    assert again == run["slips"]["RANDOM"] and len(again) == 39
    other = DS.build_slip("RANDOM", run["records"], "2026-10-10")
    assert [x["eventId"] for x in other] != [x["eventId"] for x in again]   # the date seeds the draw
    for leg in again:
        assert leg["g"] >= 0


def test_type_cap_exemptions():
    assert DS.type_cap_exempt("OVER15", "dnb_h") and DS.type_cap_exempt("GOALS_FAV", "x12_h")
    assert DS.type_cap_exempt("AH", "ou_o25") and DS.type_cap_exempt("AH", "tth_o15")
    assert DS.type_cap_exempt("INSURANCE", "dc_12") and DS.type_cap_exempt("ELITE", "bhu15_no")
    assert DS.type_cap_exempt("AH", "ah_h_-0.5")                   # owner 2026-10-12: the AH slip fills to 39
    assert not DS.type_cap_exempt("INSURANCE", "ah_h_-0.5") and not DS.type_cap_exempt("INSURANCE", "dnb_h")
    assert not DS.type_cap_exempt("INSURANCE", "shdc_12")


# ── §18.5 DC12 screen + Draw group ───────────────────────────────────────────
def _ev(x12=(1.5, 4.0, 6.0), ou=(1.8, 2.0), h2h=None, rh=None, ra=None):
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


LAM_HI = dict(home=2.0, away=0.9, total=2.9, fav="home")
LAM_LO = dict(home=1.2, away=1.0, total=2.2, fav="home")
WIN5 = [(2, 0)] * 5
OPEN5 = [(2, 1)] * 5                        # goals avg 3.0, scored 5/5, conceded 5/5, 0 draws
C9_BOOK = (1.6, 3.8, 5.5)                   # shin fair ~[0.597, 0.241, 0.162]: C9 passes


def test_dc12_each_check():
    s = DS.dc12_screen(_ev(x12=C9_BOOK, h2h=_meet(0), rh=OPEN5, ra=OPEN5), LAM_HI, "shin", NOW)
    assert s["checks"] == dict(C1="pass", C2="pass", C3="pass", C4="pass", C5="pass",
                              C6="pass", C7="pass", C8="pass", C9="pass")
    assert s["passed"] and s["score"] == 9 and s["evaluable"] == 9
    assert DS.dc12_screen(_ev(x12=(1.5, 3.4, 6.0)), LAM_HI, "shin", NOW)["checks"]["C1"] == "fail"
    assert DS.dc12_screen(_ev(x12=None), LAM_HI, "shin", NOW)["checks"]["C1"] == "na"
    # C2: lambda total OR the market's fair Over 2.5 >= 0.50
    assert DS.dc12_screen(_ev(ou=(2.4, 1.6)), LAM_LO, "shin", NOW)["checks"]["C2"] == "fail"
    assert DS.dc12_screen(_ev(ou=(1.7, 2.2)), LAM_LO, "shin", NOW)["checks"]["C2"] == "pass"
    assert DS.dc12_screen(_ev(ou=None), None, "shin", NOW)["checks"]["C2"] == "na"
    # C3: needs >= 3 meetings; <= 1 draw among the last 5
    assert DS.dc12_screen(_ev(h2h=_meet(2)), LAM_HI, "shin", NOW)["checks"]["C3"] == "fail"
    assert DS.dc12_screen(_ev(h2h=_meet(0, n=2)), LAM_HI, "shin", NOW)["checks"]["C3"] == "na"
    old = _meet(3, n=8)                     # 3 draws but only in meetings 1-3; the last 5 by date decide
    for i, m in enumerate(old):
        m["away_goals"] = 1 if i >= 5 else 0
    assert DS.dc12_screen(_ev(h2h=old), LAM_HI, "shin", NOW)["checks"]["C3"] == "pass"
    # C4: each team <= 2 draws in its last 5 (needs >= recent_records_min rows; owner 2026-10-14)
    two = [(1, 1), (1, 1), (2, 0), (2, 0), (2, 0)]
    assert DS.dc12_screen(_ev(rh=WIN5, ra=two), LAM_HI, "shin", NOW)["checks"]["C4"] == "pass"  # boundary: 2 <= 2
    three = [(1, 1), (1, 1), (1, 1), (2, 0), (2, 0)]
    assert DS.dc12_screen(_ev(rh=WIN5, ra=three), LAM_HI, "shin", NOW)["checks"]["C4"] == "fail"
    assert DS.dc12_screen(_ev(rh=WIN5, ra=WIN5[:3]), LAM_HI, "shin", NOW)["checks"]["C4"] == "na"
    # C5: clear favourite
    assert DS.dc12_screen(_ev(x12=(2.6, 3.7, 2.6)), LAM_HI, "shin", NOW)["checks"]["C5"] == "fail"
    # C6: combined recent gf+ga per game >= dc12.recent_goals_min (2.5); <4 rows/side -> na
    assert DS.dc12_screen(_ev(rh=WIN5, ra=WIN5), LAM_HI, "shin", NOW)["checks"]["C6"] == "fail"
    assert DS.dc12_screen(_ev(rh=OPEN5, ra=OPEN5), LAM_HI, "shin", NOW)["checks"]["C6"] == "pass"
    assert DS.dc12_screen(_ev(rh=WIN5, ra=WIN5[:3]), LAM_HI, "shin", NOW)["checks"]["C6"] == "na"
    # C7: each side scored and conceded in >= 3 of its last 5; missing gf/ga = not-scored
    assert DS.dc12_screen(_ev(rh=WIN5, ra=WIN5), LAM_HI, "shin", NOW)["checks"]["C7"] == "fail"
    assert DS.dc12_screen(_ev(rh=OPEN5, ra=OPEN5), LAM_HI, "shin", NOW)["checks"]["C7"] == "pass"
    assert DS.dc12_screen(_ev(rh=[(1, 1)] * 5, ra=[(1, 1)] * 5), LAM_HI, "shin", NOW)["checks"]["C7"] == "pass"
    assert DS.dc12_screen(_ev(rh=[(0, 0)] * 5, ra=OPEN5), LAM_HI, "shin", NOW)["checks"]["C7"] == "fail"
    assert DS.dc12_screen(_ev(rh=WIN5, ra=WIN5[:3]), LAM_HI, "shin", NOW)["checks"]["C7"] == "na"
    # C8: draws across both last-5 <= dc12.combined_draws_max (2) AND H2H last-5 draws
    # <= dc12.h2h_draws_max (1; owner 2026-10-14, matching C3)
    assert DS.dc12_screen(_ev(h2h=_meet(0), rh=OPEN5, ra=OPEN5), LAM_HI, "shin", NOW)["checks"]["C8"] == "pass"
    three = [(1, 1), (1, 1), (1, 1), (2, 0), (2, 0)]
    assert DS.dc12_screen(_ev(rh=WIN5, ra=three), LAM_HI, "shin", NOW)["checks"]["C8"] == "fail"
    assert DS.dc12_screen(_ev(rh=WIN5, ra=two), LAM_HI, "shin", NOW)["checks"]["C8"] == "pass"  # boundary: 2 <= 2
    assert DS.dc12_screen(_ev(h2h=_meet(1), rh=OPEN5, ra=OPEN5), LAM_HI, "shin", NOW)["checks"]["C8"] == "pass"  # 1 <= 1
    assert DS.dc12_screen(_ev(h2h=_meet(2), rh=OPEN5, ra=OPEN5), LAM_HI, "shin", NOW)["checks"]["C8"] == "fail"  # 2 > 1
    assert DS.dc12_screen(_ev(), LAM_HI, "shin", NOW)["checks"]["C8"] == "na"
    assert DS.dc12_screen(_ev(h2h=_meet(0)), LAM_HI, "shin", NOW)["checks"]["C8"] == "pass"
    # C9: fair draw <= 0.28 and max(home, away fair) <= 0.62; na with no 1X2 book
    assert DS.dc12_screen(_ev(x12=C9_BOOK), LAM_HI, "shin", NOW)["checks"]["C9"] == "pass"
    assert DS.dc12_screen(_ev(x12=(3.0, 3.0, 3.0)), LAM_HI, "shin", NOW)["checks"]["C9"] == "fail"
    assert DS.dc12_screen(_ev(x12=(1.25, 5.5, 10.0)), LAM_HI, "shin", NOW)["checks"]["C9"] == "fail"
    assert DS.dc12_screen(_ev(x12=None), LAM_HI, "shin", NOW)["checks"]["C9"] == "na"


def test_dc12_evaluable_counting_and_pass_rule():
    # only C1, C2, C5, C9 evaluable (no H2H, no recent rows): 4 >= min_evaluable -> passes
    s = DS.dc12_screen(_ev(x12=C9_BOOK), LAM_HI, "shin", NOW)
    assert s["evaluable"] == 4 and s["passed"] and DC["min_evaluable"] == 3
    # only 2 evaluable -> not passed although nothing fails
    s = DS.dc12_screen(_ev(x12=None), LAM_HI, "shin", NOW)
    assert s["evaluable"] == 1 and not s["passed"] and "fail" not in s["checks"].values()
    # any evaluable failure -> not passed
    assert not DS.dc12_screen(_ev(x12=(2.6, 3.7, 2.6), h2h=_meet(0), rh=WIN5, ra=WIN5), LAM_HI, "shin", NOW)["passed"]


def test_draw_vote():
    ch = dict(C1="pass", C2="pass", C3="na", C4="na", C5="pass")
    assert DS.draw_vote(dict(checks=ch, passed=True)) == "green"
    assert DS.draw_vote(dict(checks=dict(ch, C4="fail"), passed=False)) == "opposing"
    assert DS.draw_vote(dict(checks=dict(ch, C5="fail"), passed=False)) == "neutral"     # C5 alone: not opposing
    assert DS.draw_vote(dict(checks=dict(ch, C1="na", C2="na"), passed=False)) == "neutral"
    assert DS.draw_vote(dict(checks=dict(ch, C8="fail"), passed=False)) == "opposing"   # C8 joins C1-C4
    assert DS.draw_vote(dict(checks=dict(ch, C6="fail", C7="fail", C9="fail"),
                             passed=False)) == "neutral"                               # shape signals: not opposing


def test_draw_group_tallies(run):
    n = 0
    for r in run["records"]:
        for c in r["candidates"]:
            if c["market_id"] == "dc_12":
                n += 1
                assert c["groups"]["Draw"] == DS.draw_vote(c["dc12_screen"])
                assert c["green_groups"] == [k for k, v in c["groups"].items() if v == "green"]
                assert c["group_share"] == pytest.approx(len(c["green_groups"]) / len(c["groups"]))
            else:
                assert "Draw" not in (c.get("groups") or {}) and "dc12_screen" not in c
    assert n > 50


# ── directive_audit for the eleven slips ─────────────────────────────────────
def test_audit_eleven(run):
    res = copy.deepcopy(run)
    aud = DA.audit_method(res, _events(), "normative")
    assert not [t for t in aud["slipTrims"] if t["check"] == "LEG"]
    assert res["slips"] == run["slips"]
    kind = next(k for k, v in res["slips"].items() if len(v) > 3)
    res["slips"][kind][1] = dict(res["slips"][kind][1], odds=res["slips"][kind][1]["odds"] + 0.1)
    res["slips"][kind].append(dict(res["slips"][kind][0]))                    # duplicate fixture
    aud = DA.audit_method(res, _events(), "normative")
    checks = {(t["slip"], t["check"]) for t in aud["slipTrims"]}
    assert (kind, "LEG") in checks and (kind, "CAP") in checks
    assert res["slips_meta"][kind]["legs"] == len(run["slips"][kind]) - 1


# ── §19.1 identity votes ─────────────────────────────────────────────────────
def test_identity_votes(run):
    for k, v in run["recalibration"].items():
        assert (v["a"], v["b"], v["source"]) == (0.0, 1.0, "identity"), k
    lo, hi = METHOD_PARAMS["recalibration"]["p_clip"]
    for r in run["records"]:
        for c in r["candidates"][:10]:
            assert c["p_vote"] == pytest.approx(min(hi, max(lo, c["p_raw"])), abs=1e-14)
    big = METHOD_PARAMS["recalibration"]["outcomes_min_n"]
    fit = SC.fit_recalibration([], {"recalibration": {"R": {"a": 0, "b": 0.8, "n": big}}}, interim="identity")
    assert fit["R"]["source"] == "outcomes" and fit["R"]["b"] == 0.8 and fit["G"]["source"] == "identity"


# ── §19.2 K_m ────────────────────────────────────────────────────────────────
def _km(**kw):
    base = dict(groups={"A": "green", "B": "green", "C": "green"}, green_groups=["A", "B", "C"],
                opposing_groups=[], group_share=1.0, green=[], opposing=[], applicable=[], share=0.0,
                goal_pref=0, odds=1.8, edge_vote=0.05, p_vote=0.6, edge=0.04, p=0.58, fair=0.55)
    base.update(kw)
    return base


def test_km_goal_preference_then_lowest_odds():
    goal = _km(goal_pref=1, odds=2.1)
    other = _km(goal_pref=0, odds=1.4, edge_vote=0.12)
    assert D.best_of([other, goal]) is goal                       # goal market first in goal-rich fixtures
    a, b = _km(odds=1.9, edge_vote=0.15), _km(odds=1.5, edge_vote=0.04)
    assert D.best_of([a, b]) is b                                 # then the lowest odds, edge only after
    fewer = _km(odds=1.3, groups={"A": "green", "B": "neutral"}, green_groups=["A"], group_share=0.5)
    assert D.best_of([fewer, a]) is a                             # flags still lead
    old = {k: v for k, v in a.items() if k != "goal_pref"}       # no goal_pref -> the §16/§17 key
    assert D.k_m(old) == (3, 1.0, 0.15, 0.6)


def test_km_goal_pref_stamped(run):
    for r in run["records"]:
        for c in r["candidates"]:
            want = int(r["labels"]["goal_rich"] and c["market_id"].startswith(("ou_o", "tth_o", "tta_o")))
            assert c["goal_pref"] == want


# ── §19.3 EV gate off for picks ──────────────────────────────────────────────
def test_ev_gate_off_for_picks(run):
    c = _km(c=0.5, ev_gate=-0.05, ev_gate_applies=False)
    assert D.is_strong(c) and "EV_NEGATIVE" not in D.why_rejected(dict(c, edge=0.0))
    assert not D.is_strong(dict(c, ev_gate_applies=True))
    assert "EV_NEGATIVE" not in run["census"]["closest_headline"]
    # the self-audit honours the switch (test_method_amendments_16 audits a w = 1 run whose picks carry
    # negative ev_gate values without an EV failure)
    for r in run["records"]:
        for x in r["candidates"]:
            assert x["ev_gate_applies"] is False and x["c"] is not None and x["ev_gate"] is not None


# ── §19.4 strength gap kappa ─────────────────────────────────────────────────
def test_widen_hand_computed():
    lh, la = SC.widen(1.8, 1.0, 1.2)
    # r = ln 1.8 = 0.587787; 1.2 r = 0.705344; 2.8 / (1 + e^-0.705344) = 2.8 * 0.669372 = 1.874240
    assert lh == pytest.approx(2.8 / (1 + math.exp(-1.2 * math.log(1.8))), abs=1e-14)
    assert lh == pytest.approx(1.874240, abs=1e-6) and lh + la == pytest.approx(2.8, abs=1e-14)
    assert SC.widen(1.8, 1.0, 1.0) == (1.8, 1.0)
    assert SC.widen(1.3, 1.3, 1.5) == pytest.approx((1.3, 1.3))


def test_fit_kappa_rules():
    fams = {"S": dict(lh=1.6, la=1.0, w=1.0)}
    cal = dict(H=1.0, rho=-0.1, S=1.0)
    few = SC.fit_kappa([(fams, 0.6, 0.2, 0.44)] * 14, cal, True)
    assert few["kappa"] == 1.0 and few["n"] == 14
    ph, pa = SC._home_away(fams, (1.0, -0.1, 1.0), 0.44, True)
    rows = [(fams, ph, pa, 0.44)] * 15                     # market gap == model gap at kappa 1
    assert SC.fit_kappa(rows, cal, True)["kappa"] == 1.0
    wide = [(fams, ph + 0.08, pa - 0.08, 0.44)] * 15
    k = SC.fit_kappa(wide, cal, True)
    assert k["kappa"] > 1.0 and k["D_mkt"] == pytest.approx(ph - pa + 0.16)
    grid = METHOD_PARAMS["calibration"]["kappa_grid"]
    diffs = []
    for kap in grid:
        h, a = SC._home_away(SC._kappa_fams(fams, kap), (1.0, -0.1, 1.0), 0.44, True)
        diffs.append(abs(abs(h - a) - k["D_mkt"]))
    assert k["kappa"] == grid[diffs.index(min(diffs))]          # first minimum


def test_kappa_stamped(run):
    cal = run["calibration"]
    assert cal["kappa"] in METHOD_PARAMS["calibration"]["kappa_grid"]
    assert cal["kappa_fit"]["kappa"] == cal["kappa"] and cal["kappa_fit"]["n"] >= 15
    for r in run["records"]:
        if r["calibration"]:
            assert r["calibration"]["kappa"] == cal["kappa"]


# ── §19.5 goal-rich Over 1.5 / Over 0.5 floor ────────────────────────────────
def test_goalrich_over_floor(run):
    assert D.GOALRICH_OVER == {"ou_o15", "ou_o05", "fh_o05", "tth_o05", "tta_o05"}
    single_low = 0
    for r in run["records"]:
        for c in r["candidates"]:
            if c.get("slip_pool_only"):
                continue
            if c["odds"] < G["odds_min"]:
                single_low += 1
                assert r["labels"]["goal_rich"] and c["market_id"] in D.GOALRICH_OVER
                assert c["odds"] >= G.get("goalrich_low_floor", G["odds_min_goalrich_over"])  # WP1 low floor 1.15
            assert c["market_id"] not in ("ou_o05", "fh_o05") or r["labels"]["goal_rich"]
    assert single_low > 0


# ── §19.6 K_f ────────────────────────────────────────────────────────────────
def test_kf_market_chance_before_edge():
    cfg = D._profile_cfg("normative")
    rec = dict(labels=dict(goal_rich=False, senior=True), dq=dict(score=1.0))
    fav = _km(fair=0.70, edge_vote=0.03)
    dog = _km(fair=0.40, edge_vote=0.12)
    assert D.k_f(rec, fav, cfg) > D.k_f(rec, dog, cfg)
    assert D.k_f(rec, fav, cfg) == (3, 1.0, 1, 0.70, 0.03, 0.6, 1.0)
    ref = D._profile_cfg("reference")
    assert D.k_f(rec, fav, ref) < D.k_f(rec, dog, ref)              # reference: edge-led rk unchanged


def test_exempt_legs_do_not_use_up_the_type_cap():
    """§18.1: DC12 shares the cap type "Double Chance|" with DC 1X / X2; the exempt DC12 legs neither
    meet nor consume the 12-leg cap, so 12 non-exempt DC legs still fit after 13 DC12 legs."""
    def rec(i, mid, side, odds):
        c = dict(market_id=mid, cat="Double Chance", side=side, type_key=f"Double Chance {side}",
                 cap_type="Double Chance|", restricted=False, selectable=True, odds=odds, fair=0.7, p=0.71,
                 p_vote=0.75, edge_vote=0.05, edge=0.01, ev_gate=None, groups={"A": "green"},
                 green_groups=["A"], opposing_groups=[], group_share=1.0, green=[], opposing=[], applicable=[],
                 share=0.0)
        return dict(eventId=f"e{i:02d}", labels=dict(goal_rich=False, senior=True), candidates=[c])
    recs = [rec(i, "dc_12", "Home or Away", 1.26) for i in range(13)]
    recs += [rec(20 + i, "dc_x2", "Draw or Away", 1.30) for i in range(14)]
    legs = DS.build_slip("INSURANCE", recs, DATE)
    assert sum(x["market_id"] == "dc_12" for x in legs) == 13
    assert sum(x["market_id"] == "dc_x2" for x in legs) == CAPS["max_same_market_per_slip"]


# ── §19.7 pick edge and p floor on p_vote ────────────────────────────────────
def test_pick_gates_on_p_vote(run):
    assert D._profile_cfg("normative")["pick_edge_on_vote"] and not D._profile_cfg("reference")["pick_edge_on_vote"]
    c = _km(gate_on="p_vote", edge=0.05, edge_vote=0.05, p_vote=0.55, p=0.48, edge_val=0.004)
    assert D.is_strong(c)                                         # p_val 0.48 < p_min, p_vote 0.55 passes
    assert D.why_rejected(dict(c, p_vote=0.49)) == ["P(<0.50)", "BANKER_ODDS", "BANKER_P"]  # WP1 banker gates trail
    assert not D.is_strong(dict(c, gate_on=None))                 # without the switch p_min reads p_val
    picks = [r["pick"] for r in run["records"] if r["pick"]]
    assert picks
    for pk in picks:
        assert pk["edge"] == pk["edge_vote"] >= G["edge_min"] and pk["p_vote"] >= G["p_min"]
        assert pk["edge_val"] == pytest.approx(pk["p"] - pk["fair"], abs=1e-15)
    res = copy.deepcopy(run)
    aud = DA.audit_method(res, _events(), "normative")
    assert aud["checked"] == len(picks) and aud["failed"] == []
    rec = next(r for r in res["records"] if r["pick"])
    from . import market_scorer as MS
    ev = next(e for e in _events() if str(e["eventId"]) == rec["eventId"])
    rows = {r["id"]: r for r in MS.universe(ev, reference=False, slip_rows=True)}
    pk = rec["pick"]
    assert DA.check_pick(pk, ev, rows, "shin", res["benter"]) == []
    assert "EDGE" in DA.check_pick(dict(pk, edge_val=pk["edge_val"] + 0.01), ev, rows, "shin", res["benter"])


def test_ah_slip_fills_past_twelve(run):
    legs = run["slips"]["AH"]
    assert len(legs) > CAPS["max_same_market_per_slip"] and all(x["cap_type"] == "Asian Handicap" for x in legs)
