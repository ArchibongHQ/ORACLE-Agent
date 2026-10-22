"""§18 (METHOD_VERSION 2026-10-12.2) in the verifier: eleven booking slips and the DC12 draw-risk screen.

2026-10-15.1 (plan §1C): the eleven/thirteen-slip normative is retired. Tests of its slips (ELITE ... DC12, the
odds floors/windows, RANDOM draw, per-type-cap exemptions) were deleted; the integration checks that still hold
are re-pointed to the seven slips (`slips7` / `checks7`). The slips18 primitives that still import cleanly
(random_u, t_key, dc12_screen on coded defaults) keep their unit tests; new seven-slip coverage is test_method_v23.py.
"""

from __future__ import annotations

import copy
import hashlib
import math

import pytest

from tools.oracle_verify import VERIFIER_METHOD_VERSION, checks
from tools.oracle_verify import method as mt
from tools.oracle_verify import slips18 as s18
from tools.oracle_verify import selection_score as SSel
from tools.oracle_verify import slips7 as s7
from tools.oracle_verify.conftest import NOW
from tools.oracle_verify.data import parse_iso, resolve_profile


def test_version_and_profiles(P):
    assert VERIFIER_METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-19.3"
    n, r = resolve_profile(P, "normative"), resolve_profile(P, "reference")
    # plan §7.0: seven live -> eleven/DC12 off; the reference five-slip profile is unchanged
    assert n["seven"] and not n["eleven_slips"] and not n["dc12"] and not r["eleven_slips"] and not r["dc12"]
    assert not r["seven"]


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


def test_every_leg_obeys_its_slip(norm_w1_derived, P_w1):
    """Plan §7.5 on the 10-09 replay: every leg of every seven slip is eligible, qualifies for its slip, is its
    fixture's best qualifying candidate by R, and the slip is R-sorted, one leg per fixture, within max_legs.
    No odds window: the only price rule is the strict pick-time floor on the three named ids (A2)."""
    P = P_w1  # §23.10 D3: the real-params 10-09 board is empty under the EV pick gate
    fx = _fx(norm_w1_derived)
    G_ = P["gates"]
    floor = P["allowed_markets"]["pick_odds_floor_exclusive"]
    assert tuple(norm_w1_derived["slips"]) == tuple(P["slips"]["kinds"])
    n_legs = 0
    for kind, legs in norm_w1_derived["slips"].items():
        assert len(legs) <= P["slips"]["max_legs"][kind] <= P["caps"]["max_picks"]
        assert len({x["eventId"] for x in legs}) == len(legs)  # one leg per fixture
        keys = []
        for x in legs:
            r = fx[x["eventId"]]
            c = _cand(r, x["type_key"])
            assert s7.is_eligible(c, r, P) and s7.qualifies(kind, r, c, P)
            assert not c["restricted"] and abs(c["p_vote"] - c["fair"]) <= G_["veto_abs_gap"]
            assert x["g"] == c["p_vote"] - c["fair"]
            if c["market_id"] in floor:
                assert c["odds"] > floor[c["market_id"]]
            # §23.14 WS10: in two_objective mode the LEG is the best p_sel with
            # EV >= 0 (support holds), while the slip stays ORDERED by rank_R;
            # an exempt kind (goals/btts/corners) ranks by p_sel in both modes.
            live = SSel.two_objective(P)
            exempt = SSel.is_cap_exempt(P, kind)
            choice = (lambda a: SSel.slip_key(P, r, a)) if (exempt or live) else (lambda a: s7.rank_key(r, a, P))
            order = (lambda a: SSel.slip_key(P, r, a)) if exempt else (lambda a: s7.rank_key(r, a, P))
            keys.append(order(c))
            alts = [a for a in r["cands"] if s7.is_eligible(a, r, P) and s7.qualifies(kind, r, a, P)]
            if live:
                alts = [a for a in alts if SSel.support_ok(P, a)
                        and SSel.ev(SSel.p_sel(P, a), max(0.0, float(a.get("push") or 0)),
                                    a["odds"]) >= 0]
            assert choice(c) == min(choice(a) for a in alts)
            n_legs += 1
        assert keys == sorted(keys)
    assert n_legs > 0


def test_kickoff_windows(norm_w1_derived, P_w1):
    """Plan §7.5: Morning = UTC time-of-day in [10:00, 14:00); Evening >= 14:00; before 10:00 in neither."""
    P = P_w1  # §23.10 D3: the real-params 10-09 board is empty under the EV pick gate
    assert P["slips"]["morning"] == {"start_utc": "10:00", "end_utc": "14:00"}
    assert P["slips"]["evening"] == {"start_utc": "14:00"}
    assert norm_w1_derived["slips"]["EVENING_KO"]
    for x in norm_w1_derived["slips"]["EVENING_KO"]:
        assert parse_iso(x["kickoff_utc"]).hour >= 14
    for x in norm_w1_derived["slips"]["MORNING_KO"]:
        assert 10 <= parse_iso(x["kickoff_utc"]).hour < 14


# --- RANDOM ------------------------------------------------------------------------------------

def test_random_u_hand_computed():
    s = "2026-10-09|sr:match:1|Over/Under Over 2.5"
    h = hashlib.sha256(s.encode()).hexdigest()[:13]
    u = int(h, 16) / 16 ** 13
    assert s18.random_u("2026-10-09", "sr:match:1", "Over/Under Over 2.5") == u
    assert 0 < u < 1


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


# --- checks ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def full(norm_w1_derived, P_w1):
    return mt.to_output(norm_w1_derived, P_w1, include_candidates=True)


def _v(slate, sidecar, P, d, **kw):
    return checks.verify(slate, sidecar, P, NOW, "normative", derived=d, **kw)


def _legs(v, kind, eid=None):
    return [x for x in v["slip_legs"] if x["slip"] == kind and (eid is None or x["eventId"] == eid)]


def test_self_slate_seven_passes(full, sidecar, P_w1, norm_w1_derived):
    v = _v(full, sidecar, P_w1, norm_w1_derived)
    assert v["all_checks_pass"], (v["alerts"], [x for x in v["slip_legs"] if x["verdict"] != "PASS"][:3])
    # [2026-10-22 owner audit] A display-only kind (XG_BACKED) is drawn and never
    # booked, so its legs are never parity-checked. They read SAFETY_ONLY, not PASS:
    # PASS would claim an agreement the verifier did not establish. Every other leg
    # must read PASS, and nothing is dropped.
    s = v["slip_legs_summary"]
    n_legs = sum(len(x) for x in full["slips"].values())
    assert n_legs > 0 and s["DROP"] == 0
    assert s["PASS"] + s["SAFETY_ONLY"] == n_legs
    display = set(P_w1["slips"]["display_only"]["kinds"])
    mixed = [x for x in v["slip_legs"] if (x["verdict"] == "SAFETY_ONLY") != (x["slip"] in display)]
    assert mixed == [], mixed[:3]


def test_duplicate_and_over_limit(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    s["slips"]["EVENING_KO"].append(copy.deepcopy(s["slips"]["EVENING_KO"][0]))
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any("SLIP_DUPLICATE_FIXTURE(EVENING_KO)" in x["reasons"] for x in _legs(v, "EVENING_KO"))
    assert any(r.startswith("SLIP_OVER_LIMIT(EVENING_KO > 39)") for x in _legs(v, "EVENING_KO") for r in x["reasons"])
    assert not v["all_checks_pass"]


def test_wrong_kickoff_window(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    s["slips"]["MORNING_KO"] = [copy.deepcopy(s["slips"]["EVENING_KO"][0])]
    s["slips_meta"]["MORNING_KO"]["legs"] = 1
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    x = _legs(v, "MORNING_KO")[0]
    assert x["verdict"] == "DROP" and any(r.startswith("WRONG_KICKOFF_WINDOW(MORNING_KO") for r in x["reasons"])


def test_slips_mismatch_and_meta(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    s["slips"]["EVENING_KO"] = s["slips"]["EVENING_KO"][:-1]
    s["slips_meta"]["EVENING_KO"]["legs"] -= 1
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    # [2026-10-22 owner audit] "SLIPS_MISMATCH(EVENING_KO: 1 verifier leg(s) missing)"
    # was the wrong sentence at the wrong severity: the message named legs the ENGINE
    # had, and the engine's slip being shorter is a ranking difference between two
    # engines (labelled), while the stale `total_odds` is the hard failure.
    assert any(n.startswith("SLIPS_FIXTURES_DIFFER(EVENING_KO") for n in v["notes"])
    assert any(a.startswith("SLIPS_META_MISMATCH(EVENING_KO.total_odds") for a in v["alerts"])
    s = copy.deepcopy(full)
    s["slips_meta"]["BTTS_GG"]["total_odds"] *= 1.01
    s["slips_meta"]["ELITE_BANKERS"]["p_joint"] *= 1.01
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(a.startswith("SLIPS_META_MISMATCH(BTTS_GG.total_odds") for a in v["alerts"])
    assert any(a.startswith("SLIPS_META_MISMATCH(ELITE_BANKERS.p_joint") for a in v["alerts"])
    assert not v["all_checks_pass"]


def test_kinds_missing_and_unexpected(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    del s["slips"]["BTTS_GG"]
    s["slips"]["DC12"] = []
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert "SLIP_KIND_MISSING(BTTS_GG)" in v["alerts"] and "SLIP_KIND_UNEXPECTED(DC12)" in v["alerts"]


def test_safety_only_still_checks_legs(full, sidecar, P_w1):
    """A version mismatch still runs the safety checks on slip legs: a leg outside allowed_markets is dropped
    (NOT_ALLOWED_MARKET, plan §8 item 4), every other leg is SAFETY_ONLY."""
    s = copy.deepcopy(full)
    s["METHOD_VERSION"] = "2026-10-12.1"
    bad = copy.deepcopy(s["slips"]["EVENING_KO"][0])
    bad.update(cat="Double Chance", side="Home or Draw", market_id="dc_1x", type_key="Double Chance Home or Draw")
    s["slips"]["EVENING_KO"][0] = bad
    v = checks.verify(s, sidecar, P_w1, NOW, "normative")
    assert v["mode"] == "SAFETY_ONLY"
    assert any(x["verdict"] == "DROP" for x in _legs(v, "EVENING_KO"))
    assert {x["verdict"] for x in v["slip_legs"]} == {"DROP", "SAFETY_ONLY"}
    assert all(x["reasons"] == ["VERSION_MISMATCH"] for x in v["slip_legs"] if x["verdict"] == "SAFETY_ONLY")
