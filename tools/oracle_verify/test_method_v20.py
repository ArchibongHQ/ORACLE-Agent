"""§20 Corners Only slip (METHOD_VERSION 2026-10-12.3) in the verifier: unit tests from the spec text.

2026-10-15.1 (plan §2 / §6.4 / §7.5): the live corner lines are 5.5-12.5 (total) and 1.5-6.5 (team), there is
no corner odds floor, and the "Corners Only" slip is now CORNERS_OVER inside the seven slips. The slip-level
and check-level tests below were re-pointed to CORNERS_OVER; the seven-path maths (negative binomial, game
state flag, choice key without odds) are in test_method_v23.py. The slips20 unit tests that still run on the
coded pre-2026-10-15.1 defaults (gate letters, choose) are kept as primitive tests.
"""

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
    assert VERIFIER_METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-19.3"
    assert resolve_profile(P, "normative")["corners_slip"] and not resolve_profile(P, "reference")["corners_slip"]
    assert P["slips"]["kinds"][4] == "CORNERS_OVER" and "CORNERS" not in P["slips"]["kinds"]
    assert "CORNERS" not in ref_derived["slips"]  # §20: reference profile keeps CORNERS off (10-09 reproduction)
    assert all("corners" not in r for r in ref_derived["fixtures"])


# --- §20.2 / §20.3 eligibility -----------------------------------------------------------------

def test_groups_and_lambdas(P):
    g = s20.corner_groups(_ev(), P)
    assert list(g) == ["Recent5", "SeasonTable"]
    assert g["Recent5"]["lh"] == (6.0 + 6.0) / 2 and g["Recent5"]["la"] == (5.0 + 5.0) / 2
    assert g["Recent5"]["w"] == P["families"]["recent_weight"] and g["SeasonTable"]["w"] == 1.0
    assert g["SeasonTable"]["shrunk"] is False  # played=(10,10) >= min_samples
    assert g["SeasonTable"]["lt"] == 11.5
    clamped = s20.corner_groups(_ev(cavg=(20.0, 0.2)), P)["SeasonTable"]
    assert (clamped["lh"], clamped["la"]) == (12, 1.5)  # corners.lambda_clamp


def test_thin_season_table_is_shrunk_not_dropped(P):
    # §23.11 D3 (2026-10-16.1): a 2-4 game season table votes, shrunk toward CORNER_MU/2.
    S = P["corners"]["slip"]
    st = s20.corner_groups(_ev(played=(4, 9)), P)["SeasonTable"]
    assert st["shrunk"] is True and st["w"] == pytest.approx(S["season_weight"] * 4 / 5)
    assert st["lh"] == pytest.approx(mt.shrink(6.0, 4, s20.CORNER_MU / 2, s20.SMALL_SAMPLE_K))
    # the shrink maths: (2*7 + 4*4.75)/6 == 5.5
    g = s20.corner_groups(_ev(cavg=(7.0, 6.0), played=(2, 3)), P)["SeasonTable"]
    assert g["lh"] == pytest.approx(5.5) and g["shrunk"] is True and g["w"] == pytest.approx(S["season_weight"] * 2 / 5)
    # at/above min_samples unchanged: raw averages, full weight, shrunk False
    full = s20.corner_groups(_ev(played=(5, 9)), P)["SeasonTable"]
    assert full["shrunk"] is False and full["w"] == S["season_weight"] and full["lh"] == pytest.approx(6.0)


def test_eligibility_reasons(P):
    c = _score(P, _ev())
    assert c["eligible"] and c["reason"] is None and c["expected_total"] == pytest.approx((11.0 + 11.5) / 2)
    # short sample -> the group does not vote (not applicable), never opposing
    c = _score(P, _ev(n=(4, 5)))
    assert not c["eligible"] and c["reason"] == "corner data incomplete" and list(c["groups"]) == ["SeasonTable"]
    # §23.11 D3: the season table now votes from 2 games, so a 3-game table is incomplete, not empty;
    # a 1-game table still leaves no group at all ("no corner data").
    c = _score(P, _ev(n=(4, 5), played=(3, 10)))
    assert c["reason"] == "corner data incomplete" and list(c["groups"]) == ["SeasonTable"]
    c = _score(P, _ev(n=(4, 5), played=(1, 10)))
    assert c["reason"] == "no corner data" and c["expected_total"] is None and c["candidates"] == []
    c = _score(P, _ev(rc=(4, 4), rca=(4, 4), cavg=(4.5, 4.5)))
    assert not c["eligible"] and c["reason"] == "not corners rich"
    assert all(x["why_not"] == "a" and not x["qualifies"] for x in c["candidates"])
    # 13.5 is not in corners.total_lines (5.5-12.5 since 2026-10-15.1, plan section 2; 10.5 is now a valid line)
    c = _score(P, _ev(markets=[("Corners - Over/Under", "total=13.5", "1.8", "1.9")]))
    assert c["eligible"] and c["reason"] == "no corner market" and c["candidates"] == []


# --- §20.4 candidate set ------------------------------------------------------------------------

def test_over_only_and_lines_55_to_125(P):
    rows = s20.candidate_rows(P)
    assert rows[0]["market_id"] == "cor_t_o55" and rows[0]["sel"] == "Over 5.5" and rows[0]["spec"] == "total=5.5"
    # plan section 2 / 20.4 order: total lines 5.5-12.5, then home 1.5-6.5, then away 1.5-6.5
    assert [r["market_id"] for r in rows] == (
        ["cor_t_o%d" % round(x * 10) for x in (5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5)]
        + ["cor_h_o%d" % round(x * 10) for x in (1.5, 2.5, 3.5, 4.5, 5.5, 6.5)]
        + ["cor_a_o%d" % round(x * 10) for x in (1.5, 2.5, 3.5, 4.5, 5.5, 6.5)])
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


def test_real_slip_rules_and_determinism(norm_w1_derived, P_w1):
    """Plan section 7.5 CORNERS_OVER: corner legs only, one per fixture, R-sorted, <= max_legs, never padded, and no
    corner odds floor (a corner leg may be priced anywhere above 1.0)."""
    from tools.oracle_verify import selection_score as SSel
    from tools.oracle_verify import slips7 as s7
    legs = norm_w1_derived["slips"]["CORNERS_OVER"]
    assert 0 < len(legs) <= P_w1["slips"]["max_legs"]["CORNERS_OVER"]
    assert len({x["eventId"] for x in legs}) == len(legs)
    fx = {r["eventId"]: r for r in norm_w1_derived["fixtures"]}
    keys = []
    for x in legs:
        r = fx[x["eventId"]]
        c = next(c for c in r["cands"] if c["type_key"] == x["type_key"])
        assert x["market_id"].startswith(("cor_t_o", "cor_h_o", "cor_a_o")) and x["tier"] == "STRONG"
        assert x["odds"] > 1.0 and x["g"] >= 0.03 and len(x["green_groups"]) >= 2
        assert s7.is_eligible(c, r, P_w1) and s7.qualifies("CORNERS_OVER", r, c, P_w1)
        # D1 (2026-10-19.3 / §23.14): the exempt CORNERS_OVER slip ranks by p_sel x r_m.
        # In two_objective mode the leg must also clear the weighted-support gate and
        # EV >= 0 (selection_score.slip_leg, the engine's chooser); in shadow the
        # slip takes the min key over every qualifying candidate, so no such filter
        # applies (the 2026-10-21 mode flip surfaced that difference).
        keys.append(SSel.slip_key(P_w1, r, c))
        alts = [a for a in r["cands"]
                if s7.is_eligible(a, r, P_w1) and s7.qualifies("CORNERS_OVER", r, a, P_w1)]
        if SSel.two_objective(P_w1):
            alts = [a for a in alts if SSel.support_ok(P_w1, a)
                    and SSel.ev(SSel.p_sel(P_w1, a), max(0.0, float(a.get("push") or 0)),
                                a.get("odds")) >= 0]
        assert keys[-1] == min(SSel.slip_key(P_w1, r, a) for a in alts)
    assert keys == sorted(keys)
    again = s7.build_seven(norm_w1_derived["fixtures"], P_w1)  # deterministic re-derivation of the whole board
    assert again[0]["CORNERS_OVER"] == legs
    assert norm_w1_derived["slips_meta"]["CORNERS_OVER"]["legs"] == len(legs)


# --- verifier checks: tampered CORNERS legs ----------------------------------------------------

@pytest.fixture(scope="module")
def full(norm_w1_derived, P_w1):
    return mt.to_output(norm_w1_derived, P_w1, include_candidates=True)


def _v(slate, sidecar, P, d):
    return checks.verify(slate, sidecar, P, NOW, "normative", derived=d)


def _legs(v):
    return [x for x in v["slip_legs"] if x["slip"] == "CORNERS_OVER"]


def test_self_slate_passes(full, sidecar, P_w1, norm_w1_derived):
    assert full["slips"]["CORNERS_OVER"]
    v = _v(full, sidecar, P_w1, norm_w1_derived)
    assert v["all_checks_pass"], v["alerts"]
    assert all(x["verdict"] == "PASS" for x in _legs(v))


def test_tampered_odds_and_under(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    s["slips"]["CORNERS_OVER"][0]["odds"] += 0.05
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    x = _legs(v)[0]
    assert x["verdict"] == "DROP" and any(r.startswith("ODDS_NOT_VERBATIM") for r in x["reasons"])
    assert not v["all_checks_pass"]
    # an Under corner leg is not a booked market (Over only, plan section 2): no sidecar row, not in the verifier slip
    s = copy.deepcopy(full)
    leg = s["slips"]["CORNERS_OVER"][0]
    leg["type_key"] = leg["type_key"].replace(" Over ", " Under ")
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    rs = _legs(v)[0]["reasons"]
    assert _legs(v)[0]["verdict"] == "DROP" and "LABEL_MISSING" in rs
    # [2026-10-22 owner audit] The verifier priced this fixture's Over line where the
    # engine's leg says Under: that is one engine choosing a different allowed market,
    # so the leg is told `SLIP_LEG_CHOICE`, not that a verifier leg is missing.
    assert any(r.startswith("SLIP_LEG_CHOICE(CORNERS_OVER: ") for r in rs)
    assert not v["all_checks_pass"]


def test_tampered_numbers_and_flags(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    leg = s["slips"]["CORNERS_OVER"][0]
    leg["green_groups"] = ["SeasonTable"]
    leg["fair"] -= 0.01
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    rs = _legs(v)[0]["reasons"]
    assert any(r.startswith("FAIR_MISMATCH") for r in rs) and any(r.startswith("TIER_GROUPS") for r in rs)
    assert any(r.startswith("EDGE_VOTE_ARITH") for r in rs)
    assert not v["all_checks_pass"]


def test_swapped_leg_order_and_missing_leg(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    assert len(s["slips"]["CORNERS_OVER"]) >= 2
    s["slips"]["CORNERS_OVER"] = list(reversed(s["slips"]["CORNERS_OVER"]))
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    # [2026-10-22 owner audit] Order is not a slip invariant. The same legs in another
    # order is a note, and every leg still passes.
    assert any(n.startswith("SLIP_ORDER_INFO(CORNERS_OVER") for n in v["notes"])
    assert not any(a.startswith("SLIPS_MISMATCH") for a in v["alerts"])
    assert all(x["verdict"] == "PASS" for x in _legs(v))
    s = copy.deepcopy(full)
    s["slips"]["CORNERS_OVER"] = s["slips"]["CORNERS_OVER"][1:]
    s["slips_meta"]["CORNERS_OVER"]["legs"] -= 1
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    # A leg the engine dropped is a fixture-set difference (note); the meta that still
    # claims it is the failure.
    assert any(n.startswith("SLIPS_FIXTURES_DIFFER(CORNERS_OVER") for n in v["notes"])
    assert any(a.startswith("SLIPS_META_MISMATCH(CORNERS_OVER.total_odds") for a in v["alerts"])
    assert not v["all_checks_pass"]


def test_method_mismatch_labels_legs_instead_of_deleting_slips(full, sidecar, P_w1, norm_w1_derived):
    """[2026-10-21] §11.3 applies to legs too: in ENGINE_MISMATCH the engine's slip legs
    ship labelled SAFETY_ONLY, never DROP. Before this, a verifier that ranked different
    legs (SLIPS_MISMATCH) dropped every engine leg it did not share, which deleted whole
    §23 slips from the card (2026-10-21: EVENING_KO and RESULTS lost every leg, so the
    delivery carried 2 distinct booking codes instead of 5)."""
    d = copy.deepcopy(norm_w1_derived)
    for r in d["fixtures"]:
        r["pick"] = None
    d["slips"] = {k: [] for k in d["slips"]}
    v = _v(full, sidecar, P_w1, d)
    assert v["mode"] == "ENGINE_MISMATCH"
    assert any(a.startswith("ENGINE_MISMATCH") for a in v["alerts"])
    assert v["slip_legs"] and all(x["verdict"] == "SAFETY_ONLY" for x in v["slip_legs"])
    assert not any(x["verdict"] == "DROP" for x in v["slip_legs"])
    assert not any(a.startswith("SLIP_LEG_DROP") for a in v["alerts"])
    # still a failing audit: the method genuinely disagrees, the card carries the warning
    assert not v["all_checks_pass"]
    # a labelled leg keeps the reason that labelled it (nothing is silently kept).
    # [2026-10-22 owner audit] In ENGINE_MISMATCH the verifier has no slip or pick of
    # its own, so the reason that explains a leg IS the mode; parity is never computed,
    # and nothing is dropped. (A display-only kind keeps `SLIP_DISPLAY_ONLY` when parity
    # IS computed — see test_a_display_only_kind_is_tagged_and_never_dropped.)
    assert all(any(r.startswith(("ENGINE_MISMATCH", "SLIPS_MISMATCH(", "SLIP_DISPLAY_ONLY("))
                   for r in x["reasons"])
               for x in v["slip_legs"])
    assert any(r.startswith("ENGINE_MISMATCH") for x in v["slip_legs"] for r in x["reasons"])


def test_a_display_only_kind_is_tagged_and_never_dropped(full, sidecar, P_w1, norm_w1_derived):
    """[2026-10-21 owner ruling #2] XG_BACKED is drawn and never booked, so its leg
    parity is not a safety question: `checks7.method` tags each of its legs
    `SLIP_DISPLAY_ONLY` and the leg ships SAFETY_ONLY instead of DROP."""
    s = copy.deepcopy(full)
    s["slips"]["XG_BACKED"] = [copy.deepcopy(s["slips"]["CORNERS_OVER"][0])]
    s["slips_meta"]["XG_BACKED"] = {"legs": 1, "total_odds": 2.0, "p_joint": 0.5}
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    legs = [x for x in v["slip_legs"] if x["slip"] == "XG_BACKED"]
    assert legs, "the display-only slip must still be reported leg by leg"
    for x in legs:
        assert x["verdict"] == "SAFETY_ONLY", x
        assert any(r.startswith("SLIP_DISPLAY_ONLY(") for r in x["reasons"]), x


def test_wrong_fixture_choice_and_duplicate(full, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(full)
    leg = s["slips"]["CORNERS_OVER"][0]
    rec = next(r for r in s["records"] if r["eventId"] == leg["eventId"])
    # another priced corner line of the same fixture (no odds window any more: any price above 1.0 is admissible)
    other = next(c for c in rec["candidates"] if c["market_id"].startswith("cor_") and c["type_key"] != leg["type_key"])
    leg.update(type_key=other["type_key"], market_id=other["market_id"], cap_type=other["cap_type"],
               odds=other["odds"], book_as=dict(other["book_as"]))
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    # [2026-10-22 owner audit] Same fixture, another priced corner line: the engines chose
    # different markets, which is `SLIP_LEG_CHOICE`, not a missing leg.
    assert any(r.startswith("SLIP_LEG_CHOICE(CORNERS_OVER: ") for r in _legs(v)[0]["reasons"])
    s = copy.deepcopy(full)
    s["slips"]["CORNERS_OVER"].append(copy.deepcopy(s["slips"]["CORNERS_OVER"][0]))
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any("SLIP_DUPLICATE_FIXTURE(CORNERS_OVER)" in x["reasons"] for x in _legs(v))


def test_meta_tamper(full, sidecar, P_w1, norm_w1_derived):
    """The per-record `corners` block (CORNERS_RECORD_MISMATCH) no longer exists on the seven path; the slip meta does."""
    assert not any(r.get("corners") for r in full["records"])
    s = copy.deepcopy(full)
    s["slips_meta"]["CORNERS_OVER"]["p_joint"] *= 1.01
    v = _v(s, sidecar, P_w1, norm_w1_derived)
    assert any(a.startswith("SLIPS_META_MISMATCH(CORNERS_OVER.p_joint") for a in v["alerts"])
    assert not v["all_checks_pass"]


def test_older_version_without_corners_is_safety_only(full, sidecar, P_w1):
    """A version mismatch is SAFETY_ONLY (no method veto), but the checks7 structural pass still runs (plan
    section 8 item 4: safety checks are intended in SAFETY_ONLY), so the missing seven kind is reported."""
    s = copy.deepcopy(full)
    s["METHOD_VERSION"] = "2026-10-12.2"
    del s["slips"]["CORNERS_OVER"]
    del s["slips_meta"]["CORNERS_OVER"]
    v = checks.verify(s, sidecar, P_w1, NOW, "normative")
    assert v["mode"] == "SAFETY_ONLY" and not v["all_checks_pass"]
    assert any(a.startswith("VERSION_MISMATCH") for a in v["alerts"])
    assert "SLIP_KIND_MISSING(CORNERS_OVER)" in v["alerts"]
    assert not any(a.startswith(("SLIPS_MISMATCH", "SLIPS_META_MISMATCH")) for a in v["alerts"])  # no method compare
    s["METHOD_VERSION"] = "2026-10-15.1"
    v = checks.verify(s, sidecar, P_w1, NOW, "normative")
    assert any(a == "SLIP_KIND_MISSING(CORNERS_OVER)" for a in v["alerts"])
