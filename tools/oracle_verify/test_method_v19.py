"""§19 selection-bias corrections (METHOD_VERSION 2026-10-12.2) in the verifier."""

from __future__ import annotations

import copy
import math

import pytest

from tools.oracle_verify import checks
from tools.oracle_verify import method as mt
from tools.oracle_verify.conftest import NOW
from tools.oracle_verify.data import resolve_profile


def test_profiles(P):
    n, r = resolve_profile(P, "normative"), resolve_profile(P, "reference")
    for k in ("identity_votes", "strength_gap", "odds_floor_goalrich_over", "km_lowest_odds", "kf_market_chance"):
        assert n[k] is True and r[k] is False
    assert n["ev_gate_picks"] is False


# --- §19.1 identity votes ------------------------------------------------------------------

def test_identity_votes(norm_derived, P):
    lo, hi = P["recalibration"]["p_clip"]
    for k, v in norm_derived["recalibration"].items():
        assert v["source"] == "identity" and v["b"] == 1.0 and v["a"] == 0.0
    for r in norm_derived["fixtures"]:
        for c in r.get("cands") or []:
            assert c["p_vote"] == pytest.approx(min(hi, max(lo, c["p_raw"])), abs=1e-12)
            for n, v in c["per"].items():
                assert c["p_hat"][n] == pytest.approx(min(hi, max(lo, v)), abs=1e-12)


def test_identity_yields_to_outcomes_fit(P):
    prof = resolve_profile(P, "normative")
    n = P["recalibration"]["outcomes_min_n"]
    cands = [{"rcls": "R", "p_raw": 0.3 + 0.01 * i, "fair": 0.31 + 0.01 * i, "restricted": False} for i in range(30)]
    fit = mt.fit_recalibration(cands, P, prof, {"recalibration": {"R": {"a": 0, "b": 0.8, "n": n}}})
    assert fit["R"]["source"] == "outcomes" and fit["R"]["b"] == 0.8
    assert fit["G"] == {"a": 0.0, "b": 1.0, "source": "identity", "n": 0}


# --- §19.2 K_m ----------------------------------------------------------------------------

def _c(vg=3, va=3, gp=0, odds=1.5, ev=0.05, pv=0.6):
    return {"vg": vg, "va": va, "gp": gp, "odds": odds, "edge_vote": ev, "p_vote": pv, "km19": True}


def test_km_order():
    assert mt.km(_c(vg=4, va=4, odds=2.5)) > mt.km(_c())            # flags first
    assert mt.km(_c(gp=1, odds=2.0)) > mt.km(_c(odds=1.3))           # then goal preference
    assert mt.km(_c(odds=1.4)) > mt.km(_c(odds=1.5, ev=0.2))         # then lowest odds
    assert mt.km(_c(va=3, odds=1.5)) > mt.km(_c(va=4, odds=1.5))     # then share
    assert mt.km(_c(ev=0.06)) > mt.km(_c())                          # then edge_vote
    a, b = _c(), _c()
    assert mt.best_km([a, b]) is a                                   # ties: canonical order, earlier wins


def test_gp_flag(norm_derived):
    from tools.oracle_verify.slips18 import is_goal_over
    seen = 0
    for r in norm_derived["fixtures"]:
        for c in r.get("cands") or []:
            assert c["gp"] == (1 if (r.get("goal_rich") and is_goal_over(c)) else 0)
            seen += c["gp"]
    assert seen > 0


def test_picks_are_km_best(norm_w1_derived, P_w1):
    from tools.oracle_verify.data import resolve_profile
    prof = resolve_profile(P_w1, "normative")
    for r in norm_w1_derived["ranked"]:
        pk = r["pick"]
        if pk["pivot"]:
            continue
        # WP1: the K_m contest runs inside the banker-eligible, tripwire-passing pool.
        pool, _ = mt.selection_pool(r, P_w1, prof)
        pool = [c for c in pool if (c["strong"] if pk["tier"] == "STRONG" else c["supported"])]
        assert mt.km(pk) == max(mt.km(c) for c in pool)


# --- §19.3 EV gate off ----------------------------------------------------------------------

def test_ev_gate_not_a_pick_gate(norm_w1_derived, norm_derived):
    for d in (norm_derived, norm_w1_derived):
        for r in d["fixtures"]:
            for c in r.get("cands") or []:
                assert "EV_NEGATIVE" not in c["why_rejected"] and "ev_gate" in c and "c" in c
    assert any(r["pick"]["ev_gate"] < 0 for r in norm_w1_derived["ranked"])  # shipped, displayed, not gated


# --- §19.4 kappa ---------------------------------------------------------------------------------

def test_kappa_split():
    h, a = mt.kappa_split(1.8, 0.9, 1.3)
    assert h + a == pytest.approx(2.7, abs=1e-15)
    assert math.log(h / a) == pytest.approx(1.3 * math.log(2.0), abs=1e-12)
    assert mt.kappa_split(1.8, 0.9, 1) == (1.8, 0.9)
    h, a = mt.kappa_split(1.0, 1.0, 1.4)
    assert h == a == 1.0


def test_kappa_three_step_fit(norm_derived, P):
    cal = norm_derived["calibration"]
    k, info = cal["kappa"], cal["kappa_fit"]
    assert k in P["calibration"]["kappa_grid"] and info["n"] >= P["calibration"]["kappa_min_n"]
    gaps = [abs(info["D_model"][x] - info["D_mkt"]) for x in P["calibration"]["kappa_grid"]]
    assert P["calibration"]["kappa_grid"][gaps.index(min(gaps))] == k  # first minimum
    assert k == 1.05  # 10-09 (pinned clock)
    # family λ = κ-split raw λ, then (H, S)
    r = next(r for r in norm_derived["fixtures"] if r["status"] == "ANALYSED")
    f0, f = r["fams_raw"]["Season"], r["fams"]["Season"]
    h, a = mt.kappa_split(f0["lh"], f0["la"], k)
    assert f["lh"] == pytest.approx(h * cal["S"] * cal["H"], abs=1e-15) and f["la"] == pytest.approx(a * cal["S"] / cal["H"], abs=1e-15)


def test_kappa_min_n(P):
    an = [{"mk": {}, "fams_raw": {}, "aux": {"fh": 0.44}}] * 3
    k, info = mt.select_kappa(an, P, 10, {"H": 1, "rho": -0.1, "S": 1}, True, {"Context"})
    assert k == 1.0 and info["n"] == 0


def test_reference_has_no_kappa(ref_derived):
    assert "kappa" not in ref_derived["calibration"]


# --- §19.5 goal-rich Over floor ---------------------------------------------------------------------

def test_goalrich_over_floor(norm_derived, P):
    lo = P["gates"].get("goalrich_low_floor", P["gates"]["odds_min_goalrich_over"])
    low = 0
    for r in norm_derived["fixtures"]:
        for c in r.get("cands") or []:
            if c["odds"] < P["gates"]["odds_min"]:
                assert r["goal_rich"] and c["market_id"] in mt.GOALRICH_OVER_IDS and c["odds"] >= lo
                low += 1
        for c in r.get("xcands") or []:
            if c["market_id"] in ("ou_o05", "fh_o05") and not (
                    r.get("goal_rich") and c["market_id"] in mt.GOALRICH_OVER_IDS):
                # WP1 slip-pool-only legs: scored up to the ceiling outside the low floor.
                assert P["slips"]["low_odds_floor"] <= c["odds"] <= P["gates"]["odds_max"]
                continue
            top = lo if (r.get("goal_rich") and c["market_id"] in mt.GOALRICH_OVER_IDS) else P["gates"]["odds_min"]
            assert c["odds"] < top
    assert low > 0


def test_pick_odds_floor_misuse(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    rec = next(r for r in norm_w1_output["records"]
               if r.get("pick") and r["labels"]["goal_rich"]
               and r["pick"]["market_id"] in mt.GOALRICH_OVER_IDS)
    v = checks.verify(norm_w1_output, sidecar, P_w1, NOW, "normative", derived=norm_w1_derived)
    assert next(o for o in v["picks"] if o["eventId"] == rec["eventId"])["verdict"] == "PASS"
    Q = copy.deepcopy(P_w1)
    # WP1: the goal-rich low floor lives at gates.goalrich_low_floor (1.15).
    Q["gates"]["goalrich_low_floor"] = rec["pick"]["odds"] + 0.01  # floor above the pick -> out of window
    v = checks.verify(norm_w1_output, sidecar, Q, NOW, "normative", derived=norm_w1_derived)
    o = next(o for o in v["picks"] if o["eventId"] == rec["eventId"])
    assert o["verdict"] == "DROP" and any(x.startswith("ODDS_FLOOR_MISUSE(pick odds") for x in o["reasons"])


# --- §19.6 K_f ---------------------------------------------------------------------------------------

def test_kf_fair_before_edge(norm_w1_derived, P_w1):
    prof = resolve_profile(P_w1, "normative")
    keys = [mt.kf_of(r["pick"], r, prof) for r in norm_w1_derived["ranked"]]
    assert keys == sorted(keys, reverse=True)
    r = norm_w1_derived["ranked"][0]
    assert mt.kf_of(r["pick"], r, prof)[3] == r["pick"]["fair"]


def test_rank_order_mismatch(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(norm_w1_output)
    s["picks"][0], s["picks"][1] = s["picks"][1], s["picks"][0]
    v = checks.verify(s, sidecar, P_w1, NOW, "normative", derived=norm_w1_derived)
    assert any(a.startswith("RANK_ORDER_MISMATCH(K_f order differs at position 1") for a in v["alerts"])
    assert not v["all_checks_pass"]


def test_calibration_and_recalibration_stamps(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    s = copy.deepcopy(norm_w1_output)
    s["calibration"]["kappa"] = 1.0
    s["recalibration"]["R"]["source"] = "slate"
    v = checks.verify(s, sidecar, P_w1, NOW, "normative", derived=norm_w1_derived)
    assert any(a.startswith("CALIBRATION_MISMATCH(kappa") for a in v["alerts"])
    assert any(a.startswith("RECALIBRATION_MISMATCH(R") for a in v["alerts"])
    assert not v["all_checks_pass"]


# --- §19.7 pick edge and p floor on p_vote ------------------------------------------------------

def test_pick_edge_on_vote_profiles(P):
    assert resolve_profile(P, "normative")["pick_edge_on_vote"] is True
    assert resolve_profile(P, "reference")["pick_edge_on_vote"] is False


def test_pick_gates_read_p_vote(norm_derived, P):
    G_ = P["gates"]
    for r in norm_derived["fixtures"]:
        for c in r.get("cands") or []:
            assert c["edge"] == c["p_vote"] - c["fair"] and c["edge_val"] == c["p"] - c["fair"]
            assert c["gate_edge"] == (c["p_vote"] - c["fair"] >= G_["edge_min"])
            assert c["gate_p"] == (c["p_vote"] >= G_["p_min"])
            assert c["c"] == pytest.approx(mt.benter_c(c["p"], c["fair"], 0.5, 0.5), abs=1e-15)  # p_val for c
    for r in norm_derived["ranked"]:
        assert r["pick"]["edge"] >= G_["edge_min"] and r["pick"]["p_vote"] >= G_["p_min"]
    assert len(norm_derived["ranked"]) > 0  # 10-09 is no longer an empty board


def test_reference_edge_unchanged(ref_derived):
    for r in ref_derived["fixtures"]:
        for c in r.get("cands") or []:
            assert "edge_val" not in c and c["edge"] == c["p"] - c["fair"]


def test_check_pick_edge_arith(norm_output, sidecar, P, norm_derived):
    s = copy.deepcopy(norm_output)
    rec = next(r for r in s["records"] if r.get("pick"))
    pk = rec["pick"]
    pk["edge"] = pk["p"] - pk["fair"]  # edge on p_val: wrong under §19.7
    v = checks.verify(s, sidecar, P, NOW, "normative", derived=norm_derived)
    o = next(x for x in v["picks"] if x["eventId"] == rec["eventId"])
    assert o["verdict"] == "DROP" and any(x.startswith("EDGE_ARITH(edge") and "p_vote - fair" in x for x in o["reasons"])
    s = copy.deepcopy(norm_output)
    rec = next(r for r in s["records"] if r.get("pick"))
    del rec["pick"]["edge_val"]
    v = checks.verify(s, sidecar, P, NOW, "normative", derived=norm_derived)
    assert "EDGE_VAL_MISSING" in next(x for x in v["picks"] if x["eventId"] == rec["eventId"])["reasons"]
    s = copy.deepcopy(norm_output)
    rec = next(r for r in s["records"] if r.get("pick"))
    rec["pick"]["edge_val"] += 0.01
    v = checks.verify(s, sidecar, P, NOW, "normative", derived=norm_derived)
    assert any(x.startswith("EDGE_VAL_ARITH") for x in next(x for x in v["picks"] if x["eventId"] == rec["eventId"])["reasons"])


def test_check_p_floor_on_p_vote(norm_output, sidecar, P, norm_derived):
    s = copy.deepcopy(norm_output)
    rec = next(r for r in s["records"] if r.get("pick"))
    rec["pick"]["p_vote"] = P["gates"]["p_min"] - 0.01
    rec["pick"]["edge"] = rec["pick"]["p_vote"] - rec["pick"]["fair"]
    rec["pick"].pop("edge_vote", None)
    v = checks.verify(s, sidecar, P, NOW, "normative", derived=norm_derived)
    o = next(x for x in v["picks"] if x["eventId"] == rec["eventId"])
    assert o["verdict"] == "DROP" and any(x.startswith("P_GATE(p_vote") for x in o["reasons"])


def test_self_slate_real_params_passes(norm_derived, sidecar, P):
    out = mt.to_output(norm_derived, P, include_candidates=True)
    v = checks.verify(out, sidecar, P, NOW, "normative", derived=norm_derived)
    assert v["all_checks_pass"], (v["alerts"], [x for x in v["picks"] if x["verdict"] != "PASS"][:3])


def test_goalrich_over_ids_are_read_from_params_not_hard_coded(P):
    assert set(mt.goalrich_over_ids(P)) == {"ou_o15", "ou_o05", "tth_o05", "tta_o05", "fh_o05"}
    assert set(mt.GOALRICH_OVER_IDS) == set(mt.goalrich_over_ids(P))
    Q = copy.deepcopy(P)
    Q["gates"]["goalrich_over_markets"] = ["ou_o1.5", "tth_o0.5"]
    assert mt.goalrich_over_ids(Q) == ("ou_o15", "tth_o05")
    Q["gates"]["goalrich_over_markets"] = ["not_a_market"]
    with pytest.raises(ValueError):
        mt.goalrich_over_ids(Q)
