"""§18 (METHOD_VERSION 2026-10-12.2) in the verifier: eleven booking slips and the DC12 draw-risk screen."""

from __future__ import annotations

import copy
import hashlib
import math

import pytest

from tools.oracle_verify import VERIFIER_METHOD_VERSION, checks
from tools.oracle_verify import method as mt
from tools.oracle_verify import slips18 as s18
from tools.oracle_verify.conftest import NOW
from tools.oracle_verify.data import parse_iso, resolve_profile


def test_version_and_profiles(P):
    assert VERIFIER_METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-14.2"
    n, r = resolve_profile(P, "normative"), resolve_profile(P, "reference")
    assert n["eleven_slips"] and n["dc12"] and not r["eleven_slips"] and not r["dc12"]


def test_reference_keeps_five_slips(ref_derived):
    assert set(ref_derived["slips"]) == {"BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL"}
    for r in ref_derived["fixtures"]:
        assert "dc12" not in r and not r.get("xcands")
        for c in r.get("cands") or []:
            assert "dc12_screen" not in c


# --- derive: shared rules on every leg --------------------------------------------------------

def _fx(d):
    return {r["eventId"]: r for r in d["fixtures"]}


def _cand(r, tk):
    return next(c for c in list(r["cands"]) + list(r.get("xcands") or []) if c["type_key"] == tk)


def test_eleven_keys_and_meta(norm_derived, P):
    assert tuple(norm_derived["slips"]) == tuple(P["slips"]["kinds"])
    for k, legs in norm_derived["slips"].items():
        m = norm_derived["slips_meta"][k]
        assert m["max_legs"] == 39 and m["legs"] == len(legs) and m["description"]
        if legs:
            assert m["total_odds"] == pytest.approx(math.prod(x["odds"] for x in legs), rel=1e-12)
            assert m["fair_joint"] == pytest.approx(math.prod(x["fair"] for x in legs), rel=1e-12)
            assert m["p_joint"] == pytest.approx(math.prod(x["p"] for x in legs), rel=1e-12)
        else:
            assert m["fair_joint"] is None and m["total_odds"] is None
    assert sum(1 for v in norm_derived["slips"].values() if v) >= 8  # 10-09: MORNING (closed by 14:25) and DC12 empty


def test_every_leg_obeys_its_slip(norm_derived, P):
    fx = _fx(norm_derived)
    disp = set(norm_derived["display_only_families"])
    G_ = P["gates"]
    for kind, legs in norm_derived["slips"].items():
        assert len(legs) <= P["caps"]["max_picks"]
        assert len({x["eventId"] for x in legs}) == len(legs)  # one leg per fixture
        if kind == "CORNERS":  # §20: own candidate set, tested in test_method_v20.py
            continue
        keys, caps = [], {}
        for x in legs:
            r = fx[x["eventId"]]
            c = _cand(r, x["type_key"])
            ctx = {"date": NOW[:10], "hm": s18.kickoff_hm(r["ev"]), "lam": s18.fixture_lambdas(r, disp),
                   "fair_draw": s18.fair_draw(r, P)}
            assert s18.in_pool(c, P) and s18.qualifies(kind, r, c, P, ctx)
            assert not c["restricted"] and abs(c["p_vote"] - c["fair"]) <= G_["veto_abs_gap"]
            assert x["g"] == c["p_vote"] - c["fair"]
            if kind not in ("OVER15", "GOALS_FAV", "DC12"):
                assert c["odds"] >= G_["odds_min"]
            if kind == "GOALS_FAV":
                assert 1.01 <= c["odds"] < 1.20
                assert c["market_id"] in ("ou_o15", "ou_o2", "ou_o05", "tth_o05", "tta_o05")
            if kind == "OVER15":
                # WP1: Over 1.5 (+ Asian Over 2.0) only, at 1.20-1.50; BHU-No has its own slip.
                assert c["market_id"] in ("ou_o15", "ou_o2")
                assert 1.20 <= c["odds"] <= 1.50
            k = s18.rank_key(kind, r, c, ctx)
            keys.append(k)
            # the fixture's own best qualifying candidate for this slip
            alts = [a for a in list(r["cands"]) + list(r.get("xcands") or []) if s18.in_pool(a, P)
                    and s18.qualifies(kind, r, a, P, ctx)]
            assert k == min(s18.rank_key(kind, r, a, ctx) for a in alts)
            if not s18.cap_exempt(kind, c, P):
                caps[c["cap_type"]] = caps.get(c["cap_type"], 0) + 1
        assert keys == sorted(keys)
        assert all(v <= P["caps"]["max_same_market_per_slip"] for v in caps.values())


def test_over15_narrow_window_and_markets(norm_derived, P):
    """WP1: OVER15 = ou_o15 + ou_o2 only, odds [1.20, 1.50], goal-rich only, g >= 0, BHU-No out."""
    o15 = P["slips"]["over15"]
    assert o15["markets"] == ["ou_o15", "ou_o2"]
    assert o15["floor"] == 1.20 and o15["ceiling"] == 1.50 and o15["g_min"] == 0.0
    for legs in norm_derived["slips"]["OVER15"]:
        assert legs["market_id"] in ("ou_o15", "ou_o2")
        assert 1.20 <= legs["odds"] <= 1.50
    assert all(x["market_id"] != "bhu15_no" for x in norm_derived["slips"]["OVER15"])
    # unit checks against qualifies (goal-rich fixture, vote edge g)
    r = {"goal_rich": True}
    ctx = {}
    for mid, cat, side, odds, g, want in [
        ("ou_o15", "Over/Under", "Over 1.5", 1.30, 0.01, True),
        ("ou_o2", "Over/Under", "Over 2", 1.30, 0.00, True),
        ("ou_o15", "Over/Under", "Over 1.5", 1.20, 0.00, True),   # floor inclusive
        ("ou_o2", "Over/Under", "Over 2", 1.50, 0.00, True),      # ceiling inclusive
        ("ou_o15", "Over/Under", "Over 1.5", 1.19, 0.01, False),  # below floor -> GOALS_FAV
        ("ou_o2", "Over/Under", "Over 2", 1.51, 0.01, False),     # above ceiling
        ("ou_o2", "Over/Under", "Over 2", 1.10, 0.01, False),     # displaced to GOALS_FAV
        ("bhu15_no", "Both Halves Under 1.5", "No", 1.30, 0.05, False),  # own slip
        ("ou_o05", "Over/Under", "Over 0.5", 1.30, 0.05, False),
        ("fh_o05", "1st Half - Over/Under", "Over 0.5", 1.30, 0.05, False),
        ("ou_o25", "Over/Under", "Over 2.5", 1.30, 0.05, False),
    ]:
        c = {"market_id": mid, "cat": cat, "side": side, "odds": odds, "edge_vote": g}
        assert s18.qualifies("OVER15", r, c, P, ctx) is want, (mid, odds, g)
    # non-goal-rich never qualifies
    c = {"market_id": "ou_o15", "cat": "Over/Under", "side": "Over 1.5", "odds": 1.30, "edge_vote": 0.05}
    assert not s18.qualifies("OVER15", {"goal_rich": False}, c, P, ctx)
    # negative gate fails
    c = {"market_id": "ou_o15", "cat": "Over/Under", "side": "Over 1.5", "odds": 1.30, "edge_vote": -0.001}
    assert not s18.qualifies("OVER15", r, c, P, ctx)


def test_goals_fav_absorbs_displaced_ou_o2(norm_derived, P):
    """WP1: GOALS_FAV takes ou_o15/ou_o2 at [1.01, 1.20) plus the existing <1.20 goal legs."""
    gf = P["slips"]["goals_fav"]
    assert "ou_o15" in gf["markets"] and "ou_o2" in gf["markets"]
    for x in norm_derived["slips"]["GOALS_FAV"]:
        assert 1.01 <= x["odds"] < 1.20
        assert x["market_id"] in ("ou_o15", "ou_o2", "ou_o05", "tth_o05", "tta_o05")
    # unit: ou_o2 below 1.20 qualifies when the favourite is expected to score
    ctx = {"lam": (2.1, 1.0)}
    r = {"goal_rich": True}
    for mid, odds, want in [
        ("ou_o15", 1.10, True),
        ("ou_o2", 1.10, True),    # displaced leg
        ("ou_o2", 1.19, True),
        ("ou_o2", 1.20, False),   # exclusive ceiling
        ("ou_o05", 1.10, True),
        ("bhu15_no", 1.10, False),
    ]:
        c = {"market_id": mid, "cat": "Over/Under", "side": "Over", "odds": odds, "edge_vote": 0.01}
        # favourite team-total id depends on lambda; use tth_o05 for this lam
        if mid == "ou_o05":
            pass
        assert s18.qualifies("GOALS_FAV", r, c, P, ctx) is want, (mid, odds)


def test_low_odds_extension(norm_derived, P):
    ext = [c for r in norm_derived["fixtures"] for c in r.get("xcands") or []]
    assert ext
    for c in ext:
        if c["market_id"] in ("ou_o05", "fh_o05"):
            # WP1 slip-pool-only legs: scored up to the ceiling outside the low floor.
            assert P["slips"]["low_odds_floor"] <= c["odds"] <= P["gates"]["odds_max"]
        else:
            assert P["slips"]["low_odds_floor"] <= c["odds"] < P["gates"]["odds_min"]
    assert {c["market_id"] for c in ext} <= set(s18.EXTENSION_IDS)
    assert any(c["market_id"] == "ou_o05" for c in ext)
    # never part of the single-pick universe
    for r in norm_derived["fixtures"]:
        assert all(not c.get("low_odds_extension") for c in r.get("cands") or [])
    legs = [x for k, v in norm_derived["slips"].items() for x in v if x["odds"] < P["gates"]["odds_min"]]
    assert legs and all(x["odds"] >= 1.01 for x in legs)
    assert {k for k, v in norm_derived["slips"].items() for x in v if x["odds"] < P["gates"]["odds_min"]} <= {"OVER15", "GOALS_FAV", "DC12"}


def test_kickoff_windows(norm_derived):
    for x in norm_derived["slips"]["EVENING"]:
        t = parse_iso(x["kickoff_utc"])
        assert t.hour >= 14
    for x in norm_derived["slips"]["MORNING"]:
        t = parse_iso(x["kickoff_utc"])
        assert 10 <= t.hour < 14


# --- RANDOM ------------------------------------------------------------------------------------

def test_random_u_hand_computed():
    s = "2026-10-09|sr:match:1|Over/Under Over 2.5"
    h = hashlib.sha256(s.encode()).hexdigest()[:13]
    u = int(h, 16) / 16 ** 13
    assert s18.random_u("2026-10-09", "sr:match:1", "Over/Under Over 2.5") == u
    assert 0 < u < 1


def test_random_slip_is_the_sha256_draw(norm_derived, P):
    legs = norm_derived["slips"]["RANDOM"]
    assert len(legs) == 39
    fx = _fx(norm_derived)
    for x in legs:
        c = _cand(fx[x["eventId"]], x["type_key"])
        w = c["fair"] * (1 + c["vg"] / c["va"])
        u = s18.random_u(NOW[:10], x["eventId"], x["type_key"])
        assert x["random_key"] == math.log(u) / w and x["random_weight"] == w
    ks = [x["random_key"] for x in legs]
    assert ks == sorted(ks, reverse=True)


# --- T chain -----------------------------------------------------------------------------------

def _rc(eid="e1", vg=2, odds=1.5, tier=None, senior=True, g=0.05, ev=0.01, strong=False):
    r = {"eventId": eid, "goal_rich_tier": tier, "senior": senior}
    c = {"vg": vg, "odds": odds, "edge_vote": g, "ev": ev, "strong": strong, "supported": False}
    return r, c


def test_t_chain_order():
    base = _rc()
    assert s18.t_key(*_rc(vg=3)) < s18.t_key(*base)               # more green groups first
    assert s18.t_key(*_rc(odds=1.4)) < s18.t_key(*base)           # then lower odds
    assert s18.t_key(*_rc(tier="A")) < s18.t_key(*_rc(tier="B")) < s18.t_key(*base) < s18.t_key(*_rc(senior=False))
    assert s18.t_key(*_rc(g=0.06)) < s18.t_key(*base)
    assert s18.t_key(*_rc(ev=0.02)) < s18.t_key(*base)
    assert s18.t_key(*_rc(strong=True)) < s18.t_key(*base)
    assert s18.t_key(*_rc(eid="e0")) < s18.t_key(*base)


# --- DC12 screen ---------------------------------------------------------------------------------

def _dc_fixture(draw=3.8, home=1.6, away=5.5, o25=(1.7, 2.1), lam=(1.6, 1.1),
                h2h=((2, 1), (1, 0), (3, 1), (2, 0), (3, 0)),
                recent=((3, 1), (2, 1), (3, 2), (2, 0), (3, 0))):
    mk = {}
    if draw:
        mk[("1X2", "")] = {"Home": home, "Draw": draw, "Away": away}
    if o25:
        mk[("Over/Under", "total=2.5")] = {"Over 2.5": o25[0], "Under 2.5": o25[1]}
    now = parse_iso(NOW).timestamp()
    ev = {"home": "Alpha City", "away": "Beta Town", "stats": {
        "h2h": {"matches": [{"uts": now - (i + 1) * 1e7, "home_team": "Alpha City", "away_team": "Beta Town",
                             "home_goals": a, "away_goals": b} for i, (a, b) in enumerate(h2h)]},
        "recentMatchDetails": {s: [{"gf": a, "ga": b} for a, b in recent] for s in ("home", "away")}}}
    fams = {"Season": {"lh": lam[0], "la": lam[1]}, "Recent5": {"lh": lam[0], "la": lam[1]}}
    return {"ev": ev, "mk": mk, "fams": fams}, now


def test_dc12_screen_all_pass(P):
    r, now = _dc_fixture()
    s = s18.dc12_screen(r, P, now, set())
    assert s["checks"] == {"C1": "pass", "C2": "pass", "C3": "pass", "C4": "pass", "C5": "pass",
                           "C6": "pass", "C7": "pass", "C8": "pass", "C9": "pass"}
    assert s["passed"] and s["score"] == 9 and s18.draw_vote(s) == "green"


@pytest.mark.parametrize("kw,check,res", [
    ({"draw": 3.4}, "C1", "fail"),
    ({"lam": (1.2, 1.0), "o25": (2.2, 1.6)}, "C2", "fail"),
    ({"lam": (1.2, 1.0), "o25": (1.8, 1.95)}, "C2", "pass"),      # fair Over 2.5 >= 0.50 rescues C2
    ({"h2h": ((1, 1), (0, 0), (2, 1), (1, 0), (3, 0))}, "C3", "fail"),
    ({"h2h": ((1, 1), (0, 0))}, "C3", "na"),                       # < 3 meetings
    ({"recent": ((1, 1), (0, 0), (2, 1), (1, 0), (3, 0))}, "C4", "pass"),   # 2 draws/side <= 2 (owner 2026-10-14)
    ({"recent": ((1, 1), (0, 0), (2, 2), (1, 0), (3, 0))}, "C4", "fail"),   # 3 draws/side > 2
    ({"recent": ((1, 1), (2, 1), (1, 0))}, "C4", "na"),             # < recent_records_min
    ({"home": 2.6, "away": 2.7, "draw": 3.6}, "C5", "fail"),
    ({"recent": ((1, 0), (1, 0), (1, 0), (1, 0), (1, 0))}, "C6", "fail"),  # mean 1.0 < 2.5
    ({"recent": ((1, 0), (2, 1))}, "C6", "na"),                            # < recent_records_min
    ({"recent": ((3, 0), (2, 0), (3, 0), (2, 0), (3, 0))}, "C7", "fail"),  # never concedes
    ({"recent": ((1, 0), (2, 1))}, "C7", "na"),
    ({"recent": ((1, 1), (1, 1), (3, 2), (2, 0), (3, 0))}, "C8", "fail"),  # combined 4 > 2 (C4 fails too)
    ({"h2h": ((1, 1), (2, 1), (1, 0), (3, 1), (2, 0))}, "C8", "pass"),      # 1 H2H draw <= 1 (owner 2026-10-14)
    ({"h2h": ((1, 1), (0, 0), (2, 1), (1, 0), (3, 0))}, "C8", "fail"),      # 2 H2H draws > 1
    ({"h2h": ((1, 0), (2, 1)), "recent": ((1, 0), (2, 1))}, "C8", "na"),   # neither half evaluable
    ({"home": 1.3, "away": 8.0, "draw": 4.0}, "C9", "fail"),               # favourite fair > 0.62
    ({"draw": None}, "C9", "na"),
])
def test_dc12_screen_checks(P, kw, check, res):
    r, now = _dc_fixture(**kw)
    s = s18.dc12_screen(r, P, now, set())
    assert s["checks"][check] == res
    assert s["passed"] is (res != "fail" and sum(v != "na" for v in s["checks"].values()) >= 3
                           and "fail" not in s["checks"].values())


def test_dc12_screen_min_evaluable_and_draw_vote(P):
    r, now = _dc_fixture(draw=None, h2h=((1, 0),), recent=((1, 0),))  # C1, C3, C4, C5, C6-C9 n/a; only C2
    s = s18.dc12_screen(r, P, now, set())
    assert s["checks"]["C1"] == s["checks"]["C5"] == "na" and not s["passed"]
    assert s["checks"]["C6"] == s["checks"]["C7"] == s["checks"]["C8"] == s["checks"]["C9"] == "na"
    assert s18.draw_vote(s) == "neutral"
    r, now = _dc_fixture(home=2.6, away=2.7, draw=3.6)  # only C5 fails -> not passed, no C1-C4/C8 fail -> NEUTRAL
    s = s18.dc12_screen(r, P, now, set())
    assert not s["passed"] and s18.draw_vote(s) == "neutral"
    r, now = _dc_fixture(draw=3.0)
    assert s18.draw_vote(s18.dc12_screen(r, P, now, set())) == "opposing"
    # C8 fails -> OPPOSING (two H2H draws: C3 still passes at <=1, C8 fails above it); C9 fails -> NEUTRAL (not in the opposing set)
    r, now = _dc_fixture(h2h=((1, 1), (0, 0), (2, 1), (1, 0), (3, 0)))
    s = s18.dc12_screen(r, P, now, set())
    assert s["checks"]["C8"] == "fail" and s18.draw_vote(s) == "opposing"
    r, now = _dc_fixture(home=1.3, away=8.0, draw=4.0)
    s = s18.dc12_screen(r, P, now, set())
    assert s["checks"]["C9"] == "fail" and not s["passed"] and s18.draw_vote(s) == "neutral"
    # FAIL-open: missing data is na, never fail
    r, now = _dc_fixture(draw=None, h2h=(), recent=())
    s = s18.dc12_screen(r, P, now, set())
    assert all(v == "na" or k == "C2" for k, v in s["checks"].items() if k in ("C1", "C3", "C4", "C5", "C6", "C7", "C8", "C9"))


def test_draw_group_only_on_dc12(norm_derived):
    n = 0
    for r in norm_derived["fixtures"]:
        for c in r.get("cands") or []:
            names = [g["group"] for g in c.get("groups") or []]
            if c["market_id"] == "dc_12":
                assert c["dc12_screen"] is r["dc12"]
                vote = next(g["vote"] for g in c["groups"] if g["group"] == "Draw")
                assert vote == s18.draw_vote(r["dc12"])
                assert c["va"] == len(names) and c["vg"] == sum(g["vote"] == "green" for g in c["groups"])
                n += 1
            else:
                assert "Draw" not in names
    assert n > 0


def _fake_r(eid, ko, cands, draw_fair_odds=(1.5, 4.2, 6.0)):
    return {"eventId": eid, "ev": {"kickoff_utc": ko}, "cands": cands, "xcands": [], "goal_rich_tier": None,
            "senior": True, "fams": {"Season": {"lh": 1.5, "la": 1.0}},
            "mk": {("1X2", ""): dict(zip(("Home", "Draw", "Away"), draw_fair_odds))}}


def _fake_c(eid, odds, g=0.02, passed=True, mid="dc_12"):
    return {"market_id": mid, "cat": "Double Chance", "side": "Home or Away", "type_key": "Double Chance Home or Away",
            "cap_type": "Double Chance|", "odds": odds, "fair": 0.7, "p": 0.71, "p_vote": 0.7 + g, "edge_vote": g,
            "ev": 0.0, "vg": 2, "va": 3, "vo": 0, "restricted": False, "selectable": True, "strong": False,
            "supported": False, "book_as": {"market_name": "Double Chance"},
            "dc12_screen": {"checks": {}, "score": 4, "passed": passed}}


def test_dc12_slip_rules_and_no_cap(P):
    prof = resolve_profile(P, "normative")
    rs = [_fake_r(f"e{i:02d}", "2026-10-09T18:00:00Z", [_fake_c(f"e{i:02d}", 1.30)],
                  draw_fair_odds=(1.5, 3.6 + 0.05 * i, 6.0)) for i in range(20)]
    rs.append(_fake_r("x1", "2026-10-09T18:00:00Z", [_fake_c("x1", 1.01)]))          # odds must be > 1.01
    rs.append(_fake_r("x2", "2026-10-09T18:00:00Z", [_fake_c("x2", 1.40, passed=False)]))  # screen fails
    rs.append(_fake_r("x3", "2026-10-09T18:00:00Z", [_fake_c("x3", 1.40, g=-0.001)]))      # g < 0
    slips, meta = s18.build_eleven(rs, P, prof, NOW, set())
    dc = slips["DC12"]
    assert len(dc) == 20 > P["caps"]["max_same_market_per_slip"]  # no per-type cap on DC Home or Away
    assert {x["eventId"] for x in dc} == {f"e{i:02d}" for i in range(20)}
    fd = [x["fair_draw"] for x in dc]
    assert fd == sorted(fd)  # lowest market draw chance first
    assert len(slips["INSURANCE"]) == 0  # g 0.02 < gate 0.03
    assert meta["DC12"]["legs"] == 20


# --- checks ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def full(norm_w1_derived, P_w1):
    return mt.to_output(norm_w1_derived, P_w1, include_candidates=True)


def _v(slate, sidecar, P, d, **kw):
    return checks.verify(slate, sidecar, P, NOW, "normative", derived=d, **kw)


def _legs(v, kind, eid=None):
    return [x for x in v["slip_legs"] if x["slip"] == kind and (eid is None or x["eventId"] == eid)]


def test_self_slate_eleven_passes(full, sidecar, P_w1, norm_w1_derived):
    v = _v(full, sidecar, P_w1, norm_w1_derived)
    assert v["all_checks_pass"], (v["alerts"], [x for x in v["slip_legs"] if x["verdict"] != "PASS"][:3])
    assert v["slip_legs_summary"]["PASS"] == sum(len(x) for x in full["slips"].values()) > 0


def test_duplicate_and_over_limit(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    s["slips"]["EVENING"].append(copy.deepcopy(s["slips"]["EVENING"][0]))
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any("SLIP_DUPLICATE_FIXTURE(EVENING)" in x["reasons"] for x in _legs(v, "EVENING"))
    assert any(r.startswith("SLIP_OVER_LIMIT(EVENING > 39)") for x in _legs(v, "EVENING") for r in x["reasons"])
    assert not v["all_checks_pass"]


def test_odds_floor_misuse(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    low = copy.deepcopy(s["slips"]["GOALS_FAV"][0])
    assert low["odds"] < 1.25
    s["slips"]["EVENING"][0] = low
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    x = _legs(v, "EVENING", low["eventId"])[0]
    assert x["verdict"] == "DROP" and any(r.startswith("ODDS_FLOOR_MISUSE(EVENING") for r in x["reasons"])
    assert all(x["verdict"] == "PASS" for x in _legs(v, "GOALS_FAV"))  # the 1.01 floor is legal there


def test_wrong_kickoff_window(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    s["slips"]["MORNING"] = [copy.deepcopy(s["slips"]["EVENING"][0])]
    s["slips_meta"]["MORNING"]["legs"] = 1
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    x = _legs(v, "MORNING")[0]
    assert x["verdict"] == "DROP" and any(r.startswith("WRONG_KICKOFF_WINDOW(MORNING") for r in x["reasons"])


def test_random_draw_mismatch(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    s["slips"]["RANDOM"] = list(reversed(s["slips"]["RANDOM"]))
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(a.startswith("RANDOM_DRAW_MISMATCH(RANDOM: same legs, different order") for a in v["alerts"])
    s = copy.deepcopy(full)
    ins = [x for x in s["slips"]["INSURANCE"] if x["eventId"] not in {y["eventId"] for y in s["slips"]["RANDOM"]}]
    s["slips"]["RANDOM"][0] = copy.deepcopy(ins[0])
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    x = _legs(v, "RANDOM", ins[0]["eventId"])[0]
    assert x["verdict"] == "DROP" and any(r.startswith("RANDOM_DRAW_MISMATCH(RANDOM: leg") for r in x["reasons"])
    assert not v["all_checks_pass"]


def test_slips_mismatch_and_meta(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    s["slips"]["LONGSHOTS"] = s["slips"]["LONGSHOTS"][:-1]
    s["slips_meta"]["LONGSHOTS"]["legs"] -= 1
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(a.startswith("SLIPS_MISMATCH(LONGSHOTS: 1 verifier leg(s) missing") for a in v["alerts"])
    s = copy.deepcopy(full)
    s["slips_meta"]["AH"]["total_odds"] *= 1.01
    s["slips_meta"]["ELITE"]["p_joint"] *= 1.01
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(a.startswith("SLIPS_META_MISMATCH(AH.total_odds") for a in v["alerts"])
    assert any(a.startswith("SLIPS_META_MISMATCH(ELITE.p_joint") for a in v["alerts"])
    assert not v["all_checks_pass"]


def test_kinds_missing_and_unexpected(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    del s["slips"]["DC12"]
    s["slips"]["BANKERS"] = []
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert "SLIP_KIND_MISSING(DC12)" in v["alerts"] and "SLIP_KIND_UNEXPECTED(BANKERS)" in v["alerts"]


def test_type_cap_and_exemptions(full, sidecar, P_w1, P):
    """2nd-half DC legs keep the 12 cap; the AH slip (§18.1, slips.ah.uncapped), goal markets and DC Home or
    Away are exempt; OVER15 / GOALS_FAV fully exempt."""
    prof = resolve_profile(P_w1, "normative")
    ev = sidecar["events"]
    by = {e["eventId"]: e for e in ev}
    def legs_of(pred):
        out = []
        for r in full["records"]:
            for c in r.get("candidates") or []:
                if pred(c) and r["eventId"] not in {x["eventId"] for x in out}:
                    out.append({"eventId": r["eventId"], "type_key": c["type_key"], "cat": c["cat"], "side": c["side"],
                                "odds": c["odds"]})
        return out

    st = __import__("tools.oracle_verify.checks18", fromlist=["x"]).structural
    t0 = parse_iso("2026-10-09T00:00:00Z")
    ah_legs = legs_of(lambda c: c["cat"] == "Asian Handicap")
    shdc = legs_of(lambda c: c["cat"] == "2nd Half - Double Chance")
    assert len(ah_legs) > 13 and len(shdc) > 13
    rows, _ = st({"slips": {"AH": ah_legs[:20], "INSURANCE": shdc[:13]}, "slips_meta": {}}, by, P_w1, prof, t0)
    ah = [x for x in rows if x["slip"] == "AH"]
    ins = [x for x in rows if x["slip"] == "INSURANCE"]
    assert not any(r_.startswith("SLIP_TYPE_CAP") for x in ah for r_ in x["reasons"])  # AH slip uncapped
    assert any(r_.startswith("SLIP_TYPE_CAP(INSURANCE: 2nd Half - Double Chance|") for r_ in ins[12]["reasons"])
    assert not any(r_.startswith("SLIP_TYPE_CAP") for r_ in ins[11]["reasons"])
    assert s18.cap_exempt("AH", {"cat": "Asian Handicap", "side": "Home (-1)", "market_id": "ah_home_-1"}, P)
    assert not s18.cap_exempt("EVENING", {"cat": "Asian Handicap", "side": "Home (-1)", "market_id": "ah_home_-1"}, P)
    goal = [{"cat": "Over/Under", "side": "Over 2.5", "market_id": "ou_o25"}] * 13
    assert all(s18.cap_exempt("EVENING", c, P) for c in goal)
    assert s18.cap_exempt("INSURANCE", {"cat": "Double Chance", "side": "Home or Away", "market_id": "dc_12"}, P)
    assert not s18.cap_exempt("INSURANCE", {"cat": "Double Chance", "side": "Home or Draw", "market_id": "dc_1x"}, P)
    assert s18.cap_exempt("OVER15", {"cat": "Both Halves Under 1.5", "side": "No", "market_id": "x"}, P)


def test_dc12_screen_mismatch(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    rec, c = next((r, c) for r in s["records"] for c in r.get("candidates") or [] if c["market_id"] == "dc_12")
    c["dc12_screen"]["checks"]["C1"] = "fail" if c["dc12_screen"]["checks"]["C1"] != "fail" else "pass"
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(a.startswith("DC12_SCREEN_MISMATCH(C1") and rec["eventId"] in a for a in v["alerts"])
    assert not v["all_checks_pass"]


def test_safety_only_still_checks_legs(full, sidecar, P_w1):
    s = copy.deepcopy(full)
    s["METHOD_VERSION"] = "2026-10-12.1"
    s["slips"]["EVENING"][0] = copy.deepcopy(s["slips"]["GOALS_FAV"][0])
    v = checks.verify(s, sidecar, P_w1, NOW, "normative")
    assert v["mode"] == "SAFETY_ONLY"
    assert any(x["verdict"] == "DROP" for x in _legs(v, "EVENING"))
    assert {x["verdict"] for x in v["slip_legs"]} == {"DROP", "SAFETY_ONLY"}
    assert all(x["reasons"] == ["VERSION_MISMATCH"] for x in v["slip_legs"] if x["verdict"] == "SAFETY_ONLY")
