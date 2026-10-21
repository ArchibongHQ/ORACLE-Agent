"""§17 amendments (METHOD_VERSION 2026-10-12.1) in the verifier: unit tests from the spec text."""

from __future__ import annotations

import copy
import math

import pytest

from tools.oracle_verify import VERIFIER_METHOD_VERSION, checks
from tools.oracle_verify import method as mt
from tools.oracle_verify import selection_score as SSel
from tools.oracle_verify.conftest import NOW
from tools.oracle_verify.data import resolve_profile

NORM_ENUM = {"RESTRICTED_NO_PIVOT", "DATA_DISAGREEMENT", "NO_MARKET_PASSES"}


def test_version_bumped(P):
    assert VERIFIER_METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-19.3"


# --- §17.1 shrink formula ----------------------------------------------------------

def test_shrink_hand_computed(P):
    """p_raw 0.60, fair 0.50, w 0.15: logit(fair) = 0, logit(0.6) = ln 1.5 = 0.4054651;
    logit(p_val) = 0.15 * 0.4054651 = 0.0608198 -> p_val = 1 / (1 + e^-0.0608198) = 0.5152003.
    Equivalent odds form: odds(p_val) = odds(fair)^(1-w) * odds(p_raw)^w = 1.5^0.15."""
    pv = mt.shrink_value(0.60, 0.50, 0.15, P)
    assert pv == pytest.approx(0.5152003, abs=1e-7)
    o = 1.5 ** 0.15
    assert pv == pytest.approx(o / (1 + o), abs=1e-15)
    # off-centre fair: p_raw 0.70, fair 0.55, w 0.10
    of = (0.55 / 0.45) ** 0.9 * (0.70 / 0.30) ** 0.1
    assert mt.shrink_value(0.70, 0.55, 0.10, P) == pytest.approx(of / (1 + of), abs=1e-15)


@pytest.mark.parametrize("p_raw,fair", [(0.62, 0.48), (0.31, 0.44), (0.5, 0.5), (0.85, 0.71)])
def test_shrink_endpoints(P, p_raw, fair):
    assert mt.shrink_value(p_raw, fair, 0.0, P) == pytest.approx(fair, abs=1e-15)  # w = 0 -> the market
    assert mt.shrink_value(p_raw, fair, 1.0, P) == pytest.approx(p_raw, abs=1e-15)  # w = 1 -> the model


def test_shrink_clips_both_logits(P):
    lo, hi = P["recalibration"]["p_clip"]
    assert mt.shrink_value(0.999, 0.6, 1.0, P) == pytest.approx(hi, abs=1e-15)
    assert mt.shrink_value(0.4, 0.001, 0.0, P) == pytest.approx(lo, abs=1e-15)


# --- §17.2 weights --------------------------------------------------------------------

def test_interim_weights(P):
    w = mt.shrink_weights(P, resolve_profile(P, "normative"), None)
    assert set(w) == {"R", "G", "H", "C", "A"}
    for k in ("R", "G", "H", "C"):
        assert w[k] == {"w_used": P["shrink"]["w_cap_default"], "source": "interim", "n": None}
    assert w["A"] == {"w_used": P["shrink"]["w_cap_ah"], "source": "interim", "n": None}
    assert mt.shrink_weights(P, resolve_profile(P, "reference"), None) is None


def test_learned_weights_cap_lift(P):
    n = P["shrink"]["outcomes_min_n"]
    st = {"shrink": {
        "R": {"w": 0.40, "se": 0.10, "n": n},      # 0.40 - 0.196 > 0 -> cap lifted
        "G": {"w": 0.40, "se": 0.30, "n": n},      # CI touches 0 -> min(0.40, 0.15)
        "H": {"w": 1.70, "se": 0.10, "n": n},      # clamp to 1, lifted
        "C": {"w": -0.20, "se": 0.05, "n": n},     # clamp to 0 -> min(0, cap) = 0
        "A": {"w": 0.30, "se": 0.20, "n": n},      # not lifted -> min(0.30, w_cap_ah)
    }}
    w = mt.shrink_weights(P, resolve_profile(P, "normative"), st)
    assert w["R"] == {"w_used": 0.40, "source": "outcomes", "n": n}
    assert w["G"]["w_used"] == P["shrink"]["w_cap_default"] and w["G"]["source"] == "outcomes"
    assert w["H"]["w_used"] == 1.0
    assert w["C"]["w_used"] == 0.0
    assert w["A"]["w_used"] == P["shrink"]["w_cap_ah"]
    low = {"shrink": {"R": {"w": 0.9, "se": 0.01, "n": n - 1}}}
    w2 = mt.shrink_weights(P, resolve_profile(P, "normative"), low)
    assert w2["R"] == {"w_used": P["shrink"]["w_cap_default"], "source": "interim", "n": n - 1}


def test_class_a_and_weights_in_derive(norm_derived, P):
    """§17.2 weights ride every live candidate. Class A (Asian Handicap) left the live universe with the AH rows
    (2026-10-15.1 §1B B1): no AH candidate exists, so every live row shrinks with its own vote class and the
    default cap; the A weight stays in the stamp (it is still part of the contract shape). [2026-10-21, §23.3]
    the owner activation brought the class-R result rows (Double Chance / 1X2 / Highest Scoring Half) back, so
    R is a live shrink class again — A is still the only class with no live row."""
    seen = set()
    for r in norm_derived["fixtures"]:
        for c in r.get("cands") or []:
            assert c["cat"] != "Asian Handicap"
            assert c["shrink_class"] == c["rcls"] and c["w"] == P["shrink"]["w_cap_default"]
            seen.add(c["shrink_class"])
    assert {"G", "H", "C", "R"} <= seen and "A" not in seen
    assert norm_derived["shrink"]["A"]["w_used"] == P["shrink"]["w_cap_ah"]


# --- §17.1 two probabilities in derive -------------------------------------------------------

def test_two_probabilities_in_derive(norm_derived, P):
    G_ = P["gates"]
    for r in norm_derived["fixtures"]:
        for c in r.get("cands") or []:
            assert c["p"] == pytest.approx(mt.shrink_value(c["p_raw"], c["fair"], c["w"], P), abs=1e-15)
            # §19.7: the reported edge is the vote edge; edge_val = p_val − fair rides alongside
            assert c["edge"] == c["edge_vote"] == c["p_vote"] - c["fair"] and c["edge_val"] == c["p"] - c["fair"]
            # flags on the vote side (recalibrated family p), veto on p_vote
            gthr = c["fair"] + P["flags"]["green_margin"]
            assert c["green"] == [n for n in c["applicable"] if c["p_hat"][n] >= gthr]
            assert c["gate_veto"] == (abs(c["p_vote"] - c["fair"]) <= G_["veto_abs_gap"])
            # §19.7: edge gate and p floor read p_vote; Benter c, EV and EV_gate read p_val
            assert c["gate_edge"] == (c["edge_vote"] >= G_["edge_min"]) and c["gate_p"] == (c["p_vote"] >= G_["p_min"])
            assert c["c"] == pytest.approx(mt.benter_c(c["p"], c["fair"], 0.5, 0.5), abs=1e-15)
            assert c["ev"] == pytest.approx(c["p"] * (1 - c["push"]) * c["odds"] + c["push"] - 1, abs=1e-15)


def test_interim_1009_no_bet_reasons(norm_derived, P):
    """0-pick days are allowed (§17.1); NO BET keeps the §8.3 enum and EDGE shows as the closest reason."""
    edge_seen = 0
    for r in norm_derived["fixtures"]:
        if r["status"] != "ANALYSED" or r.get("pick"):
            continue
        assert r["no_bet"]["reason"] in NORM_ENUM
        cl = r["no_bet"]["closest"]
        if cl is not None:
            edge_seen += any(x.startswith("EDGE(") for x in cl["why_rejected"])
    assert edge_seen > 0
    for r in norm_derived["ranked"]:
        assert r["pick"]["edge"] >= P["gates"]["edge_min"]


def test_rank_uses_vote_values(norm_w1_derived, P):
    """§17.1 / §7.3: the live key R = (-tier, -|green|, -share, -g, -p_vote, ...) reads the VOTE edge and VOTE
    probability (g = edge_vote = p_vote - fair); odds and the market's chance (fair) are in no live key."""
    from tools.oracle_verify.slips7 import rank_key
    assert norm_w1_derived["ranked"]
    for r in norm_w1_derived["ranked"]:
        pk = r["pick"]
        k = rank_key(r, pk)
        cap = P["gates"]["under_gap_max"]
        if pk.get("market_id") in ("ou_u35", "ou_u45") and pk["edge_vote"] > cap:
            # §23.15 (2026-10-19.2): an Under past the gap cap ranks at the cap.
            assert k[3] == -cap and k[4] == pytest.approx(-(pk["fair"] + cap))
            continue
        assert k[3] == -pk["edge_vote"] == -(pk["p_vote"] - pk["fair"]) and k[4] == -pk["p_vote"]
        assert pk["odds"] not in k[:5] and pk["fair"] not in k[:5]


# --- reference profile unchanged --------------------------------------------------------------

def test_reference_profile_unchanged(ref_derived, P):
    assert ref_derived["shrink"] is None and ref_derived["slips_meta"] is None
    for r in ref_derived["fixtures"]:
        for c in r.get("cands") or []:
            assert "shrink_class" not in c and c["p_vote"] == c["p"] and c["edge_vote"] == c["edge"]
    lims = mt.slip_limits(P, resolve_profile(P, "reference"))
    assert lims["GOALS"] == lims["GOALRICH"] == P["caps"]["max_picks"]
    out = mt.to_output(ref_derived, P, include_candidates=False)
    assert all("p_vote" not in r["pick"] for r in out["records"] if r.get("pick"))


# --- §17.3 slips ---------------------------------------------------------------------------------

def test_slip_caps_and_meta(norm_w1_derived, P_w1, ref_derived, P):
    """Slip maximums and meta arithmetic. Live (2026-10-15.1 §7.5): seven slips, each a maximum from
    `slips.max_legs`, never padded; the five-slip limits survive only in `reference_profile.*` (§13.1)."""
    s, m = norm_w1_derived["slips"], norm_w1_derived["slips_meta"]
    S = P_w1["slips"]
    assert list(s) == S["kinds"] == list(m)
    for k, legs in s.items():
        assert len(legs) <= S["max_legs"][k] and m[k]["max_legs"] == S["max_legs"][k] and m[k]["legs"] == len(legs)
        assert m[k]["book_by_default"] is bool(S.get("booked", {}).get(k, True)) and m[k]["label"] == S["labels"][k]
    assert m["ELITE_BANKERS"]["max_legs"] == 15 and m["TOP39"]["max_legs"] == P_w1["caps"]["max_picks"] == 39
    assert 0 < len(s["TOP39"]) <= 39 and 0 < len(s["ELITE_BANKERS"]) <= 15
    by = {r["eventId"]: r for r in norm_w1_derived["fixtures"]}
    for k, legs in s.items():
        fj = pj = 1.0
        for leg in legs:
            c = next(c for c in by[leg["eventId"]]["cands"] if c["type_key"] == leg["type_key"])
            fj *= c["fair"]
            # §23.14 WS10: p_joint is Π p_sel while selection.mode is two_objective
            pj *= SSel.p_sel(P_w1, c) if SSel.two_objective(P_w1) else c["p"]
        if legs:
            assert m[k]["fair_joint"] == pytest.approx(fj, rel=1e-12) and m[k]["p_joint"] == pytest.approx(pj, rel=1e-12)
    # reference: the five slips, no meta, limits from reference_profile (BANKERS 6; GOALS/GOALRICH 39)
    rs = ref_derived["slips"]
    assert list(rs) == ["BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL"] and ref_derived["slips_meta"] is None
    lims = mt.slip_limits(P, resolve_profile(P, "reference"))
    assert lims["BANKERS"] == P["reference_profile"]["bankers"]["max_legs"] == 6
    assert len(rs["BANKERS"]) <= 6 and len(rs["GOALS"]) <= lims["GOALS"]


def test_empty_slips_meta(norm_derived):
    for k, legs in norm_derived["slips"].items():
        if not legs:
            assert norm_derived["slips_meta"][k]["fair_joint"] is None and norm_derived["slips_meta"][k]["p_joint"] is None


def _vw1(slate, sidecar, P_w1, d):
    return checks.verify(slate, sidecar, P_w1, NOW, "normative", derived=d)


def _o(v, eid):
    return next(x for x in v["picks"] if x["eventId"] == eid)


def test_goals_slip_limits(ref_slate, sidecar, P, ref_derived):
    """§17.3 (owner 2026-10-12) in the reference profile: GOALS takes up to 39 legs (7 is fine); BANKERS stays
    <= 6 (`reference_profile.bankers.max_legs`). The seven live slips' limits are in test_method_v23.py."""
    slate = copy.deepcopy(ref_slate)
    ids = [p["eventId"] for p in slate["picks"]][:7]
    slate["slips"] = {"GOALS": ids, "BANKERS": ids}
    v = checks.verify(slate, sidecar, P, NOW, "reference", derived=ref_derived)
    assert not any(x.startswith("SLIP_OVER_LIMIT(GOALS") for o in v["picks"] for x in o["reasons"])
    assert any(x.startswith("SLIP_OVER_LIMIT(BANKERS > 6)") for x in _o(v, ids[6])["reasons"])
    # Over-limit detection is positional (checks.py: limit read from P): with a lowered booking cap
    # (caps.max_picks, which bounds GOALS in the reference profile) the 6th leg of 7 fires.
    small = copy.deepcopy(P)
    small["caps"]["max_picks"] = 5
    v = checks.verify(slate, sidecar, small, NOW, "reference", derived=ref_derived)
    assert any(x.startswith("SLIP_OVER_LIMIT(GOALS > 5)") for x in _o(v, ids[5])["reasons"])


@pytest.mark.parametrize("cat,side,mid,book,goal", [
    ("Over/Under", "Over 2.5", "ou_o25", "Over/Under", True),
    ("Over/Under", "Over 1.5", "ou_o15", "Goal Bounds", True),
    ("Home O/U", "Over 0.5", "tth_o05", "Goal Bounds - Home", True),
    ("Away O/U", "Over 1.5", "tta_o15", "Away O/U", True),
    ("Both Halves Under 1.5", "No", "bhu15_no", "Both Halves Under X.5", True),
    ("Home Team Or Over", "Home or Over 2.5", "orh25", "Home Team Or Over X.5", False),
    ("Corners - Over/Under", "Over 7.5", "cor75", "Corners - Over/Under", False),
    ("Asian Handicap", "Home (-1)", "ah_home_-1", "ahLadder", False),
    ("Double Chance", "Home or Draw", "dc_1x", "Double Chance", False),
])
def test_goal_market_predicate(cat, side, mid, book, goal):
    assert mt.is_goal_market(cat, side, mid, book) is goal


def _goal_entries(n):
    return [({"eventId": i}, {"cat": "Over/Under", "side": "Over 2.5", "market_id": "ou_o25", "cap_type": "Over/Under|total=2.5",
                              "book_as": {"market_name": "Over/Under"}}) for i in range(n)]


def test_goal_markets_exempt_from_type_cap_in_derive(P):
    """The per-type cap is a reference-only primitive now (`reference_profile.type_cap`, 12): the seven live
    slips have no cap at all (§1B B3), so the §17.3 goal-market exemption (caps.goal_markets_uncapped) is
    gone with the key. Goal markets are NOT exempt in the reference profile; the cap walk still works."""
    cmax = P["reference_profile"]["type_cap"]
    assert cmax == 12 and "goal_markets_uncapped" not in P["caps"] and "max_same_market_per_slip" not in P["caps"]
    norm, ref = resolve_profile(P, "normative"), resolve_profile(P, "reference")
    assert norm["type_caps"] is False and norm["seven"] is True
    assert mt.goal_cap_exempt(P, norm) is False and mt.goal_cap_exempt(P, ref) is False
    assert len(mt.cap_walk(_goal_entries(20), 39, norm["type_caps"], cmax, False)) == 20  # live: no cap
    assert len(mt.cap_walk(_goal_entries(20), 39, True, cmax, mt.goal_cap_exempt(P, ref))) == cmax  # reference
    dc = [(r, dict(c, cat="Double Chance", side="Home or Draw", market_id="dc_1x", cap_type="Double Chance|"))
          for r, c in _goal_entries(20)]
    assert len(mt.cap_walk(dc, 39, True, cmax, True)) == cmax  # the primitive: exempt only goal types


def test_no_type_cap_on_seven_slips(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    """§1B B3: the seven slips carry no per-type cap.

    §23.15 (2026-10-19.2) retired the >12-of-one-type (Under 3.5) TOP39 that the
    original 10-09 premise was built on, and §23.3 (2026-10-21) rebuilt the live
    universe again — so "find a board that breaches a cap of 12" is no longer a
    stable premise. The invariant is proved directly instead: take this board's
    worst repeated market type, set the caps BELOW it, and require a clean verify
    with no SLIP_TYPE_CAP. If the seven profile consulted a per-type cap at all,
    this board would trip it.
    """
    counts: dict = {}
    for leg in norm_w1_output["slips"]["TOP39"]:
        counts[leg["cap_type"]] = counts.get(leg["cap_type"], 0) + 1
    worst_type, worst = max(counts.items(), key=lambda kv: kv[1])
    assert worst >= 2, f"TOP39 must repeat a market type; got {counts}"
    P_w1 = copy.deepcopy(P_w1)
    P_w1["caps"]["max_same_market_per_slip"] = worst - 1
    P_w1["reference_profile"]["type_cap"] = worst - 1
    v = _vw1(copy.deepcopy(norm_w1_output), sidecar, P_w1, norm_w1_derived)
    assert v["all_checks_pass"], v["alerts"]
    assert not any("SLIP_TYPE_CAP" in x for o in v["picks"] for x in o["reasons"]), worst_type


def test_self_slate_with_candidates_passes(norm_w1_derived, sidecar, P_w1):
    out = mt.to_output(norm_w1_derived, P_w1, include_candidates=True)
    v = _vw1(out, sidecar, P_w1, norm_w1_derived)
    assert v["all_checks_pass"] and v["summary"]["PASS"] == len(out["picks"]) > 0, v["alerts"]


# --- tamper tests ----------------------------------------------------------------------------------

def _consistent(pk, p_new, P):
    """Restate p and every field derived from it so only the shrink rule can catch the tamper."""
    pk["p"] = p_new
    pk["edge"] = p_new - pk["fair"]
    q = pk["push"]
    o = pk["book_as"]["odds"]
    pk["ev"] = p_new * (1 - q) * pk["odds"] + q - 1
    pk["c"] = mt.benter_c(p_new, pk["fair"], 0.5, 0.5)
    pk["ev_gate"] = pk["c"] * (1 - q) * o + q - 1


def test_unshrunk_p_vote_dropped(norm_w1_output, sidecar, P, norm_derived):
    """Stated w is the real interim weight but p is the unshrunk vote probability (§19.1: p_vote = p_raw)."""
    slate = copy.deepcopy(norm_w1_output)
    shr = mt.shrink_weights(P, resolve_profile(P, "normative"), None)
    slate["shrink"] = shr
    rec = next(r for r in slate["records"] if r.get("pick") and abs(r["pick"]["p_vote"] - r["pick"]["fair"]) > 0.03)
    pk = rec["pick"]
    pk["w"] = shr[pk["shrink_class"]]["w_used"]
    _consistent(pk, pk["p_vote"], P)
    v = checks.verify(slate, sidecar, P, NOW, "normative", derived=norm_derived)
    o = _o(v, rec["eventId"])
    assert o["verdict"] == "DROP" and not any(x.startswith("SHRINK_W_MISMATCH") for x in o["reasons"])
    assert any(x.startswith("P_VAL_MISMATCH") and "UNSHRUNK p_vote" in x for x in o["reasons"]), o["reasons"]


def test_unshrunk_engine_slate_under_real_params(norm_w1_output, sidecar, P):
    """An engine that stated w = 1 and p = p_raw (no shrink) against the real interim caps: every pick DROPs."""
    slate = copy.deepcopy(norm_w1_output)
    slate["shrink"] = mt.shrink_weights(P, resolve_profile(P, "normative"), None)  # stamp itself honest
    v = checks.verify(slate, sidecar, P, NOW, "normative", derived=mt.derive(sidecar, P, "normative", NOW))
    assert v["picks"] and all(o["verdict"] == "DROP" for o in v["picks"])
    for o in v["picks"]:
        assert any(x.startswith("SHRINK_W_MISMATCH") for x in o["reasons"])
        assert any(x.startswith("P_VAL_MISMATCH") and "UNSHRUNK" in x and "p_raw" in x for x in o["reasons"]), o["reasons"]


def test_shrink_input_missing(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    rec = next(r for r in slate["records"] if r.get("pick"))
    del rec["pick"]["p_vote"]
    o = _o(_vw1(slate, sidecar, P_w1, norm_w1_derived), rec["eventId"])
    assert o["verdict"] == "DROP" and "SHRINK_INPUT_MISSING(p_vote)" in o["reasons"]


def test_shrink_class_tamper(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    rec = next(r for r in slate["records"] if r.get("pick") and r["pick"]["shrink_class"] == "G")
    rec["pick"]["shrink_class"] = "H"
    o = _o(_vw1(slate, sidecar, P_w1, norm_w1_derived), rec["eventId"])
    assert o["verdict"] == "DROP" and any(x.startswith("SHRINK_CLASS_MISMATCH") for x in o["reasons"])


def test_veto_reads_p_vote(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    rec = next(r for r in slate["records"] if r.get("pick"))
    rec["pick"]["p_vote"] = rec["pick"]["fair"] + P_w1["gates"]["veto_abs_gap"] + 0.01
    rec["pick"].pop("edge_vote", None)
    o = _o(_vw1(slate, sidecar, P_w1, norm_w1_derived), rec["eventId"])
    assert o["verdict"] == "DROP" and any(x.startswith("VETO_GATE(|p_vote - fair|") for x in o["reasons"])


def test_shrink_stamp_consistency(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    slate["shrink"]["A"]["w_used"] = 0.5
    v = _vw1(slate, sidecar, P_w1, norm_w1_derived)
    assert not v["all_checks_pass"] and any(a.startswith("SHRINK_STAMP_MISMATCH(A") for a in v["alerts"])
    del slate["shrink"]
    v = _vw1(slate, sidecar, P_w1, norm_w1_derived)
    assert not v["all_checks_pass"] and "SHRINK_STAMP_MISSING" in v["alerts"]


def test_slips_meta_tamper(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    slate["slips_meta"]["TOP39"]["p_joint"] *= 1.01
    slate["slips_meta"]["ELITE_BANKERS"]["max_legs"] = 39
    slate["slips_meta"]["BTTS_GG"]["total_odds"] *= 1.01
    v = _vw1(slate, sidecar, P_w1, norm_w1_derived)
    assert not v["all_checks_pass"]
    assert any(a.startswith("SLIPS_META_MISMATCH(TOP39.p_joint") for a in v["alerts"])
    assert any(a.startswith("SLIPS_META_MISMATCH(ELITE_BANKERS.max_legs") for a in v["alerts"])
    assert any(a.startswith("SLIPS_META_MISMATCH(BTTS_GG.total_odds") for a in v["alerts"])


def test_odds_form_matches_logit_form():
    for p, f, w in ((0.3, 0.42, 0.15), (0.77, 0.66, 0.1)):
        o = (f / (1 - f)) ** (1 - w) * (p / (1 - p)) ** w
        assert mt.sigmoid(mt.logit(f) + w * (mt.logit(p) - mt.logit(f))) == pytest.approx(o / (1 + o), abs=1e-15)
        assert not math.isnan(o)


def test_shrink_stamp_interim_n_zero_accepted(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    """An interim stamp may carry n = 0 (no settled outcomes) instead of null; a learned one may not drift."""
    slate = copy.deepcopy(norm_w1_output)
    for v in slate["shrink"].values():
        v["n"] = 0
    assert _vw1(slate, sidecar, P_w1, norm_w1_derived)["all_checks_pass"]
    assert checks.shrink_stamp_check({"shrink": {"R": {"w_used": 0.4, "source": "outcomes", "n": 1499}}},
                                     {"R": {"w_used": 0.4, "source": "outcomes", "n": 1500}}, 1500)
