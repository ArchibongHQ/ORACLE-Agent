"""§20 Corners Only slip (METHOD_VERSION 2026-10-12.3) in the verifier: unit tests from the spec text."""

from __future__ import annotations

import copy

import pytest

from tools.oracle_verify import VERIFIER_METHOD_VERSION, checks
from tools.oracle_verify import method as mt
from tools.oracle_verify import slips20 as s20
from tools.oracle_verify.conftest import NOW
from tools.oracle_verify.data import market_index, resolve_profile


def _ev(rc=(6.0, 5.0), rca=(5.0, 6.0), n=(5, 5), cavg=(6.0, 5.5), played=(10, 10), markets=None):
    st = {"recentCorners": {"home": rc[0], "away": rc[1]}, "recentCornersAgainst": {"home": rca[0], "away": rca[1]},
          "recentGoals": {"home": {"n": n[0]}, "away": {"n": n[1]}},
          "possessionValue": {"home": {"corners_avg": cavg[0]}, "away": {"corners_avg": cavg[1]}},
          "standings": {"home": {"played": played[0]}, "away": {"played": played[1]}}}
    if markets is None:
        markets = [("Corners - Over/Under", "total=6.5", "1.10", "6.50"),
                   ("Corners - Over/Under", "total=9.5", "1.50", "2.50"),
                   ("Home Team Total Corners", "total=4.5", "1.40", "2.80"),
                   ("Away Team Total Corners", "total=4.5", "1.55", "2.35")]
    am = [{"name": nm, "specifier": sp, "outcomes": [{"desc": "Over " + sp[6:], "odds": o},
                                                    {"desc": "Under " + sp[6:], "odds": u}]} for nm, sp, o, u in markets]
    return {"eventId": "sr:match:1", "kickoff_utc": "2026-10-09T18:00:00Z", "stats": st, "odds": {"allMarkets": am}}


def _score(P, ev, recal=lambda x: x):
    return s20.score_fixture({"eventId": ev["eventId"], "ev": ev, "mk": market_index(ev)}, P, "shin", recal, 0.15)


# --- version / profiles ------------------------------------------------------------------------

def test_version_and_profiles(P, ref_derived):
    assert VERIFIER_METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-14.1"
    assert resolve_profile(P, "normative")["corners_slip"] and not resolve_profile(P, "reference")["corners_slip"]
    assert P["slips"]["kinds"][-2:] == ["CORNERS", "BHU15_NO"]
    assert "CORNERS" not in ref_derived["slips"]  # §20: reference profile keeps CORNERS off (10-09 reproduction)
    assert all("corners" not in r for r in ref_derived["fixtures"])


# --- §20.2 / §20.3 eligibility -----------------------------------------------------------------

def test_groups_and_lambdas(P):
    g = s20.corner_groups(_ev(), P)
    assert list(g) == ["Recent5", "SeasonTable"]
    assert g["Recent5"]["lh"] == (6.0 + 6.0) / 2 and g["Recent5"]["la"] == (5.0 + 5.0) / 2
    assert g["Recent5"]["w"] == P["families"]["recent_weight"] and g["SeasonTable"]["w"] == 1.0
    assert g["SeasonTable"]["lt"] == 11.5
    clamped = s20.corner_groups(_ev(cavg=(20.0, 0.2)), P)["SeasonTable"]
    assert (clamped["lh"], clamped["la"]) == (12, 1.5)  # corners.lambda_clamp


def test_eligibility_reasons(P):
    c = _score(P, _ev())
    assert c["eligible"] and c["reason"] is None and c["expected_total"] == pytest.approx((11.0 + 11.5) / 2)
    # short sample -> the group does not vote (not applicable), never opposing
    c = _score(P, _ev(n=(4, 5)))
    assert not c["eligible"] and c["reason"] == "corner data incomplete" and list(c["groups"]) == ["SeasonTable"]
    c = _score(P, _ev(n=(4, 5), played=(3, 10)))
    assert c["reason"] == "no corner data" and c["expected_total"] is None and c["candidates"] == []
    c = _score(P, _ev(rc=(4, 4), rca=(4, 4), cavg=(4.5, 4.5)))
    assert not c["eligible"] and c["reason"] == "not corners rich"
    assert all(x["why_not"] == "a" and not x["qualifies"] for x in c["candidates"])
    c = _score(P, _ev(markets=[("Corners - Over/Under", "total=10.5", "1.8", "1.9")]))  # line not in total_lines
    assert c["eligible"] and c["reason"] == "no corner market" and c["candidates"] == []


# --- §20.4 candidate set ------------------------------------------------------------------------

def test_over_only_and_line_65(P):
    rows = s20.candidate_rows(P)
    assert rows[0]["market_id"] == "cor_t_o65" and rows[0]["sel"] == "Over 6.5" and rows[0]["spec"] == "total=6.5"
    assert [r["market_id"] for r in rows] == ["cor_t_o65", "cor_t_o75", "cor_t_o85", "cor_t_o95", "cor_h_o25",
                                               "cor_h_o35", "cor_h_o45", "cor_a_o25", "cor_a_o35", "cor_a_o45"]
    assert all(r["sel"].startswith("Over ") for r in rows)
    c = _score(P, _ev())
    assert [x["market_id"] for x in c["candidates"]] == ["cor_t_o65", "cor_t_o95", "cor_h_o45", "cor_a_o45"]
    assert all(x["side"].startswith("Over") and x["book_as"]["selection_desc"].startswith("Over") for x in c["candidates"])
    # one side unpriced -> not a candidate
    c = _score(P, _ev(markets=[("Corners - Over/Under", "total=6.5", "1.10", "0")]))
    assert c["candidates"] == []


def test_probability_and_fair(P):
    c = _score(P, _ev())
    x = next(x for x in c["candidates"] if x["market_id"] == "cor_t_o95")
    g = s20.corner_groups(_ev(), P)
    pr = {k: mt.gr.corners_over(g[k]["lt"], 9.5) for k in g}
    assert x["p_raw"] == pytest.approx((0.7 * pr["Recent5"] + 1.0 * pr["SeasonTable"]) / 1.7, abs=1e-15)
    assert x["fair"] == pytest.approx(0.625, abs=0.01) and x["fair_prop"] == pytest.approx((1 / 1.5) / (1 / 1.5 + 1 / 2.5))
    assert x["g"] == x["p_vote"] - x["fair"]
    assert x["p"] == mt.shrink_value(x["p_raw"], x["fair"], 0.15, P)
    h = next(x for x in c["candidates"] if x["market_id"] == "cor_h_o45")
    assert h["per_group"]["SeasonTable"]["p_raw"] == pytest.approx(mt.gr.corners_over(6.0, 4.5))


# --- §20.6 / §20.7 gate ------------------------------------------------------------------------

def test_gate_letters(P):
    c = {x["market_id"]: x for x in _score(P, _ev())["candidates"]}
    assert c["cor_t_o65"]["why_not"] == "b"  # 1.10 < corners.slip.odds_min 1.25
    for x in c.values():
        if x["qualifies"]:
            assert len(x["green_groups"]) >= 2 and not x["opposing_groups"] and x["g"] >= 0.03 and abs(x["g"]) <= 0.15
    # a vote map that pulls every p down -> groups oppose -> (c)
    low = _score(P, _ev(), recal=lambda p: p * 0.5)
    assert all(x["why_not"] in ("b", "c") for x in low["candidates"])
    # g just under g_min with both groups green is impossible (green needs +0.02 each); force (d) by margin
    Q = copy.deepcopy(P)
    Q["corners"]["slip"]["g_min"] = 0.99
    assert all(x["why_not"] in ("b", "c", "d") for x in _score(Q, _ev())["candidates"])
    assert any(x["why_not"] == "d" for x in _score(Q, _ev())["candidates"])
    Q = copy.deepcopy(P)
    Q["gates"]["veto_abs_gap"] = 0.0
    assert any(x["why_not"] == "e" for x in _score(Q, _ev())["candidates"])


# --- §20.8 / §20.9 choice and order ------------------------------------------------------------

def _c(order, green, share, odds, pv, q=True):
    return {"order": order, "green_groups": ["Recent5", "SeasonTable"][:green], "group_share": share, "odds": odds,
            "p_vote": pv, "g": 0.05, "qualifies": q}


def test_one_per_fixture_most_flags_wins():
    a, b, c = _c(0, 1, 1.0, 1.30, 0.9), _c(1, 2, 1.0, 1.60, 0.7), _c(2, 2, 1.0, 1.40, 0.7)
    assert s20.choose([a, b, c]) is c  # most green groups, then lowest odds
    d = _c(3, 2, 1.0, 1.40, 0.8)
    assert s20.choose([a, b, c, d]) is d  # then higher p_vote
    e = _c(4, 2, 1.0, 1.40, 0.8)
    assert s20.choose([d, e]) is d  # tie -> earlier canonical row
    assert s20.choose([_c(0, 2, 1.0, 1.3, 0.9, q=False)]) is None


def test_real_slip_rules_and_determinism(norm_derived, P):
    legs = norm_derived["slips"]["CORNERS"]
    assert 0 < len(legs) <= P["caps"]["max_picks"]
    assert len({x["eventId"] for x in legs}) == len(legs)
    fx = {r["eventId"]: r for r in norm_derived["fixtures"]}
    keys = []
    for x in legs:
        cr = fx[x["eventId"]]["corners"]
        best = s20.choose(cr["candidates"])
        assert cr["eligible"] and best["type_key"] == x["type_key"] and x["tier"] == "STRONG"
        assert x["odds"] >= 1.25 and x["g"] >= 0.03 and len(x["green_groups"]) >= 2
        keys.append(s20.slip_order_key(x["eventId"], best))
    assert keys == sorted(keys)
    again = s20.build_slip([r for r in norm_derived["fixtures"] if r.get("corners")], P)
    assert again[0] == legs and again[1] == norm_derived["slips_meta"]["CORNERS"]
    assert norm_derived["slips_meta"]["CORNERS"]["n_legs"] == len(legs)


# --- verifier checks: tampered CORNERS legs ----------------------------------------------------

@pytest.fixture(scope="module")
def full(norm_w1_derived, P_w1):
    return mt.to_output(norm_w1_derived, P_w1, include_candidates=True)


def _v(slate, sidecar, P, d):
    return checks.verify(slate, sidecar, P, NOW, "normative", derived=d)


def _legs(v):
    return [x for x in v["slip_legs"] if x["slip"] == "CORNERS"]


def test_self_slate_passes(full, sidecar, P_w1, norm_w1_derived):
    assert full["slips"]["CORNERS"]
    v = _v(full, sidecar, P_w1, norm_w1_derived)
    assert v["all_checks_pass"], v["alerts"]
    assert all(x["verdict"] == "PASS" for x in _legs(v))


def test_tampered_odds_and_under(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    s["slips"]["CORNERS"][0]["odds"] += 0.05
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    x = _legs(v)[0]
    assert x["verdict"] == "DROP" and any(r.startswith("ODDS_NOT_VERBATIM") for r in x["reasons"])
    assert not v["all_checks_pass"]
    s = copy.deepcopy(full)
    leg = s["slips"]["CORNERS"][0]
    leg["type_key"] = leg["type_key"].replace(" Over ", " Under ")
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(r.startswith("RESTRICTED_MARKET") for r in _legs(v)[0]["reasons"])
    assert not v["all_checks_pass"]


def test_tampered_numbers_and_flags(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    leg = s["slips"]["CORNERS"][0]
    leg["green_groups"] = ["SeasonTable"]
    leg["fair"] -= 0.01
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    rs = _legs(v)[0]["reasons"]
    assert any(r.startswith("FAIR_MISMATCH") for r in rs) and any(r.startswith("TIER_GROUPS") for r in rs)
    assert any(r.startswith("CORNERS_LEG_MISMATCH(green_groups") for r in rs)
    s = copy.deepcopy(full)
    s["slips"]["CORNERS"][0]["p_vote"] += 0.001
    s["slips"]["CORNERS"][0]["g"] += 0.001
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(r.startswith("CORNERS_LEG_MISMATCH(p_vote") for r in _legs(v)[0]["reasons"])


def test_swapped_leg_order_and_missing_leg(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    assert len(s["slips"]["CORNERS"]) >= 2
    s["slips"]["CORNERS"] = list(reversed(s["slips"]["CORNERS"]))
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(a.startswith("SLIPS_MISMATCH(CORNERS: same legs, different order") for a in v["alerts"])
    s = copy.deepcopy(full)
    s["slips"]["CORNERS"] = s["slips"]["CORNERS"][1:]
    s["slips_meta"]["CORNERS"]["legs"] -= 1
    s["slips_meta"]["CORNERS"]["n_legs"] -= 1
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(a.startswith("SLIPS_MISMATCH(CORNERS: 1 verifier leg(s) missing") for a in v["alerts"])
    assert not v["all_checks_pass"]


def test_wrong_fixture_choice_and_duplicate(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    leg = s["slips"]["CORNERS"][0]
    rec = next(r for r in s["records"] if r["eventId"] == leg["eventId"])
    other = next(c for c in rec["corners"]["candidates"] if c["type_key"] != leg["type_key"] and 1.25 <= c["odds"] <= 3.2)
    leg.update(type_key=other["type_key"], market_id=other["market_id"], cap_type=other["cap_type"],
               odds=other["odds"], book_as=dict(other["book_as"]))
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(r.startswith("SLIPS_MISMATCH(CORNERS: leg") for r in _legs(v)[0]["reasons"])
    s = copy.deepcopy(full)
    s["slips"]["CORNERS"].append(copy.deepcopy(s["slips"]["CORNERS"][0]))
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any("SLIP_DUPLICATE_FIXTURE(CORNERS)" in x["reasons"] for x in _legs(v))


def test_record_and_meta_tamper(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    rec = next(r for r in s["records"] if (r.get("corners") or {}).get("reason") == "not corners rich")
    rec["corners"]["reason"] = None
    rec["corners"]["eligible"] = True
    s["slips_meta"]["CORNERS"]["p_joint"] *= 1.01
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(a.startswith(f"CORNERS_RECORD_MISMATCH({rec['eventId']}.eligible") for a in v["alerts"])
    assert any(a.startswith("SLIPS_META_MISMATCH(CORNERS.p_joint") for a in v["alerts"])
    assert not v["all_checks_pass"]


def test_older_version_without_corners_is_safety_only(full, sidecar, P_w1):
    s = copy.deepcopy(full)
    s["METHOD_VERSION"] = "2026-10-12.2"
    del s["slips"]["CORNERS"]
    del s["slips_meta"]["CORNERS"]
    v = checks.verify(s, sidecar, P_w1, NOW, "normative")
    assert v["mode"] == "SAFETY_ONLY" and not v["all_checks_pass"]
    assert not any("CORNERS" in a for a in v["alerts"])
    s["METHOD_VERSION"] = "2026-10-14.1"
    v = checks.verify(s, sidecar, P_w1, NOW, "normative")
    assert any(a == "SLIP_KIND_MISSING(CORNERS)" for a in v["alerts"])
