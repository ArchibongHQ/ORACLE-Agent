"""[2026-10-12] METHOD_VERSION 2026-10-12.1 — spec §17 amendments, one block per item.

Spec: docs/method/ORACLE_METHOD.md §17 (normative profile only; the reference
profile keeps 2026-10-09 behaviour and test_reproduce_20261009.py stays exact).
Constants come from contract/method_params.json except the hand-computed
expectations of the examples.
"""
from __future__ import annotations

import copy
import gzip
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pytest

from . import directive_audit as DA
from . import directive_select as D
from . import market_scorer as MS
from . import slate_calibration as SC
from .directive import METHOD_PARAMS, METHOD_VERSION

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
NOW = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)
SH = METHOD_PARAMS["shrink"]
BIG = SH["outcomes_min_n"]
W1_STATE = {"shrink": {k: {"w": 1.0, "se": 0.01, "n": BIG} for k in SH["classes"]}}


def _events():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


@pytest.fixture(scope="module")
def interim_run():
    return D.run_method(_events(), NOW, profile="normative", method_state=None)


@pytest.fixture(scope="module")
def w1_run():
    return D.run_method(_events(), NOW, profile="normative", method_state=W1_STATE)


@pytest.fixture(scope="module")
def ref_run():
    return D.run_method(_events(), NOW, profile="reference")


def test_method_version_and_params():
    assert METHOD_VERSION == METHOD_PARAMS["METHOD_VERSION"] == "2026-10-19.3"     # §17 kept under WP1 + goal fixes
    assert SH["classes"] == ["R", "G", "H", "C", "A"]
    assert (SH["w_cap_default"], SH["w_cap_ah"]) == (0.15, 0.1)
    ref = METHOD_PARAMS["reference_profile"]
    assert ref["shrink_to_market"] is False and ref["ah_class"] is False


# ── §17.1 the shrink formula ─────────────────────────────────────────────────
def test_shrink_formula_hand_computed():
    # logit 0.6 = 0.405465; 0.15 * 0.405465 = 0.060820; sigmoid = 0.515200
    assert SC.shrink_to_market(0.6, 0.5, 0.15) == pytest.approx(0.5152002563082035, abs=1e-12)
    # logit .55 = .200671, logit .7 = .847298; .200671 + .1 * .646627 = .265333; sigmoid = .565947
    assert SC.shrink_to_market(0.7, 0.55, 0.10) == pytest.approx(0.5659469076774662, abs=1e-12)


@pytest.mark.parametrize("p_raw,fair", [(0.62, 0.55), (0.41, 0.48), (0.8, 0.7), (0.3, 0.35)])
def test_w0_is_fair_and_w1_is_p_raw(p_raw, fair):
    assert SC.shrink_to_market(p_raw, fair, 0.0) == pytest.approx(fair, abs=1e-14)       # no edge at w = 0
    assert SC.shrink_to_market(p_raw, fair, 1.0) == pytest.approx(p_raw, abs=1e-14)
    mid = SC.shrink_to_market(p_raw, fair, 0.5)
    assert min(p_raw, fair) < mid < max(p_raw, fair)


def test_value_vs_vote_probability_on_every_candidate(interim_run):
    """p / edge / c / ev / ev_gate are on p_val; p_vote is the §16.4 recalibrated p; family votes untouched."""
    rc, b, sh = interim_run["recalibration"], interim_run["benter"], interim_run["shrink"]
    n = 0
    for r in interim_run["records"]:
        for c in r["candidates"]:
            if c.get("track") == "shadow":
                continue
            n += 1
            ab = rc[c["recal_class"]]
            assert c["p_vote"] == pytest.approx(SC.recal(c["p_raw"], (ab["a"], ab["b"])), abs=1e-15)
            assert c["edge_vote"] == pytest.approx(c["p_vote"] - c["fair"], abs=1e-15)
            assert c["w"] == sh[c["shrink_class"]]["w_used"]
            assert c["p"] == pytest.approx(SC.shrink_to_market(c["p_raw"], c["fair"], c["w"]), abs=1e-15)
            # §19.7: the pick edge reads p_vote; the value edge is ``edge_val``
            assert c["gate_on"] == "p_vote" and c["edge"] == c["edge_vote"]
            assert c["edge_val"] == pytest.approx(c["p"] - c["fair"], abs=1e-15)
            assert c["c"] == pytest.approx(D.benter_c(c["p"], c["fair"], b["alpha"], b["beta"]), abs=1e-15)
            assert c["ev"] == pytest.approx(c["p"] * (1 - c["push"]) * c["odds"] + c["push"] - 1, abs=1e-15)
            assert c["ev_gate"] == pytest.approx(c["c"] * (1 - c["push"]) * c["book_as"]["odds"] + c["push"] - 1,
                                                 abs=1e-15)
            for v in c["per_family"].values():               # family votes stay on the vote probabilities
                assert v["p_debiased"] == pytest.approx(SC.recal(v["p_raw"], (ab["a"], ab["b"])), abs=1e-15)
    assert n > 1000


def test_gates_split_vote_and_value():
    groups = {"SeasonTable": "green", "Recent5": "green", "H2H": "green"}
    base = dict(groups=groups, green_groups=list(groups), opposing_groups=[], group_share=1.0,
                green=[], opposing=[], applicable=[], share=0.0, c=0.6, ev_gate=0.01)
    ok = dict(base, p=0.62, edge=0.04, p_vote=0.70, edge_vote=0.12)
    assert D.is_strong(ok)
    vetoed = dict(ok, p_vote=0.80, edge_vote=0.22)              # veto reads p_vote, not the small p_val edge
    assert not D.is_strong(vetoed) and D.why_rejected(vetoed) == ["VETO(|edge|>0.15)"]
    thin = dict(ok, p=0.60, edge=0.02)                          # edge gate reads p_val although edge_vote is 0.12
    assert not D.is_strong(thin) and D.why_rejected(thin) == ["EDGE(<0.03)"]
    low = dict(ok, p=0.49, edge=0.04)                           # p_min reads p_val
    assert D.why_rejected(low) == ["P(<0.50)"]
    # rank key reads the vote probability: a bigger edge_vote wins over a bigger p_val edge
    a, b = dict(ok, edge=0.10, edge_vote=0.05), dict(ok, edge=0.04, edge_vote=0.08)
    assert D.best_of([a, b]) is b


def test_interim_day_census(interim_run):
    """§17.1 (0 picks allowed) as amended by §19.7: the pick gates read p_vote, so picks return; every
    pick clears edge_min and p_min on p_vote and the veto, whatever its p_val edge."""
    cen = interim_run["census"]
    assert cen["STRONG"] + cen["SUPPORTED"] + cen["NO_BET"] == cen["analysed"]
    assert set(cen["no_bet_reasons"]) <= set(D.NO_BET_REASONS)
    # §23.10 (2026-10-15.2, D3): the EV-on-c gate is a pick test; under the interim shrink it may
    # empty the day (10-09: every otherwise-eligible leg has EV_gate < 0), and says so in the census.
    assert cen["STRONG"] > 0 or cen["ev_gate_killed_fixtures"] > 0
    for r in interim_run["records"]:
        if r["pick"]:
            assert r["pick"]["edge"] == r["pick"]["edge_vote"] >= METHOD_PARAMS["gates"]["edge_min"]
            assert r["pick"]["p_vote"] >= METHOD_PARAMS["gates"]["p_min"]
            assert abs(r["pick"]["edge_vote"]) <= METHOD_PARAMS["gates"]["veto_abs_gap"]


# ── §17.2 shrink weights ─────────────────────────────────────────────────────
def test_class_a_for_every_ah_rung(interim_run):
    """[2026-10-23 owner ruling] AH is live (2026-10-21) and a live AH rung keeps
    the class it was calibrated with — R, not A.

    The old body asserted "no candidate is class A" and shipped AH as A. That was
    written when the live profile scored no AH rung at all (§1B B1), so the
    override was inert; AH going live made the assertion false *and* made the
    override load-bearing in the worst way: an AH rung is calibrated with the
    class-R mapping (`market_scorer` stamps `cls="R"`), then shrunk with the
    class-A cap of 0.10, and `method_state.n_by_class` has no A bucket — so
    nothing could ever lift it. The ruling: `contract/method_params.json →
    shrink.ah_class` is false, so A is reserved for a number that reaches the
    value path with no calibrated class. The helper still maps AH to A when
    asked (legacy/reference path).
    """
    assert D.shrink_class({"cat": "Asian Handicap", "recal_class": "R"}) == "A"
    assert D.shrink_class({"cat": "Asian Handicap", "recal_class": "R"}, ah_class=False) == "R"
    assert D.shrink_class({"cat": "Over/Under", "recal_class": "G"}) == "G"
    assert D.shrink_class({"cat": "2nd Half - 1X2", "recal_class": "H"}) == "H"
    cands = [c for r in interim_run["records"] for c in r["candidates"]
             if c.get("track") != "shadow"]          # §23.13: shadow rows carry class N, no fit
    assert cands
    ahs = [c for c in cands if c["cat"] == "Asian Handicap"]
    assert ahs, "AH is live since 2026-10-21; the interim run scores rungs"
    assert all(c["shrink_class"] == "R" == c["recal_class"] for c in ahs)
    assert all(c["shrink_class"] == c["recal_class"] for c in cands)
    assert all(c["w"] == SH["w_cap_default"] for c in cands)   # no class-A leg left at 0.10


def test_interim_weights_and_stamp(interim_run):
    w = D.shrink_weights(None)
    assert w == {k: dict(w_used=SH["w_cap_ah"] if k == "A" else SH["w_cap_default"], source="interim", n=0)
                 for k in SH["classes"]}
    assert interim_run["shrink"] == w
    assert interim_run["method"]["shrink_to_market"] is True and interim_run["method"]["ah_class"] is False


def test_cap_lift_rule():
    st = {"shrink": {
        "R": {"w": 0.40, "se": 0.10, "n": BIG},        # 0.40 - 0.196 > 0 -> cap lifted, w_used 0.40
        "G": {"w": 0.40, "se": 0.25, "n": BIG},        # 0.40 - 0.49 <= 0 -> min(0.40, 0.15)
        "H": {"w": 0.08, "se": 0.30, "n": BIG},        # below the cap, not significant -> 0.08
        "C": {"w": 1.70, "se": 0.10, "n": BIG},        # clamp to 1, lifted
        "A": {"w": 0.40, "se": 0.10, "n": BIG - 1},    # n below outcomes_min_n -> interim cap
    }}
    w = D.shrink_weights(st)
    assert w["R"] == dict(w_used=0.40, source="outcomes", n=BIG)
    assert w["G"] == dict(w_used=0.15, source="outcomes", n=BIG)
    assert w["H"] == dict(w_used=0.08, source="outcomes", n=BIG)
    assert w["C"] == dict(w_used=1.0, source="outcomes", n=BIG)
    assert w["A"] == dict(w_used=SH["w_cap_ah"], source="interim", n=BIG - 1)
    neg = D.shrink_weights({"shrink": {"A": {"w": -0.3, "se": 0.01, "n": BIG}}})
    assert neg["A"]["w_used"] == 0.0                   # clamp(w, 0, 1); w - 1.96 se < 0 -> min(0, cap)
    nose = D.shrink_weights({"shrink": {"R": {"w": 0.9, "n": BIG}}})
    assert nose["R"]["w_used"] == SH["w_cap_default"]  # no se -> cap never lifted
    assert D.shrink_weights({"shrink": "junk"})["R"]["source"] == "interim"


def test_learned_weights_flow_into_the_run(w1_run):
    assert all(v == dict(w_used=1.0, source="outcomes", n=BIG) for v in w1_run["shrink"].values())
    for r in w1_run["records"]:
        for c in r["candidates"][:5]:
            assert c["w"] == 1.0 and c["p"] == pytest.approx(min(0.99, max(0.01, c["p_raw"])), abs=1e-14)


# ── reference profile unchanged ──────────────────────────────────────────────
def test_reference_profile_has_no_section_17(ref_run):
    assert "shrink" not in ref_run and "slips_meta" not in ref_run
    assert "shrink_to_market" not in ref_run["method"]
    for r in ref_run["records"]:
        for c in r["candidates"]:
            assert not {"p_vote", "edge_vote", "w", "shrink_class"} & set(c)
    cfg = D._profile_cfg("reference")
    assert not cfg["shrink"] and not cfg["ah_class"] and not cfg["slips17"]
    assert D.slip_limits(cfg)["GOALS"] == D.slip_limits(cfg)["GOALRICH"] == METHOD_PARAMS["caps"]["max_picks"]


# ── §17.3 slips (superseded in the normative profile by the §18 eleven slips) ─
# The run-level slip checks moved to test_method_amendments_18.py; the §17.3 helpers stay locked here.
def test_slip_caps():
    # Reference-profile helper (the five pre-2026-10-15 slips): old slip settings live at reference_profile.*
    ref = METHOD_PARAMS["reference_profile"]
    lim = D.slip_limits(True)
    assert lim == {"BANKERS": ref["bankers"]["max_legs"],
                   "GOALS": ref["slips"]["goals"]["max_legs"],
                   "GOALRICH": ref["slips"]["goalrich"]["max_legs"],
                   "ACCA39": METHOD_PARAMS["caps"]["max_picks"], "FULL": None}
    # owner 2026-10-12: GOALS / GOALRICH are capped only by the 39-leg booking-code limit
    assert lim["GOALS"] == lim["GOALRICH"] == METHOD_PARAMS["caps"]["max_picks"] == 39


def test_goal_market_predicate():
    for mid in ("ou_o15", "ou_o25", "ou_o35", "ou_o2", "tth_o05", "tta_o15", "bhu15_no"):
        assert D.is_goal_market(mid), mid
    for mid in ("ou_u25", "orh25", "btts_no", "cor75", "dnb_h", "ah_h_-0.5", "shdc_12", None):
        assert not D.is_goal_market(mid), mid


#: The per-type cap is a reference-profile primitive (``reference_profile.type_cap``); the seven slips
#: have no per-type cap (plan §1B B3), so these unit tests drive ``cap_walk`` with a hand-built cfg.
_CAP_CFG = dict(type_caps=True, goal_uncapped=True)
_TYPE_CAP = METHOD_PARAMS["reference_profile"]["type_cap"]


def test_goal_bounds_bookings_are_goal_markets():
    """Spec 17.3 lists Goal Bounds as goal markets (exempt from the per-type cap). A Goal Bounds booking is
    the O/U candidate at the better Goal Bounds price (5.5), so the booked market name decides, not only the id."""
    assert D.is_goal_market("ou_o25", "Goal Bounds") and D.is_goal_market("tth_o05", "Goal Bounds - Home")
    assert D.is_goal_market("orh25", "Goal Bounds - Away") and D.is_goal_market("gb_match_3_5")
    assert not D.is_goal_market("orh25", "Home Team Or Over X.5") and not D.is_goal_market(None, None)
    rec = dict(eventId="e")
    gb = [(rec, dict(cap_type="Goal Bounds|", market_id="odd_id", book_as=dict(market_name="Goal Bounds"))) for _ in range(20)]
    other = [(rec, dict(cap_type="Odd|", market_id="odd_id", book_as=dict(market_name="Something Else"))) for _ in range(20)]
    assert len(D.cap_walk(gb, 39, _CAP_CFG)) == 20
    assert len(D.cap_walk(other, 39, _CAP_CFG)) == _TYPE_CAP


def test_cap_walk_goal_markets_exempt():
    rec = dict(eventId="e")
    goal = [(rec, dict(cap_type="Over/Under|total=2.5", market_id="ou_o25")) for _ in range(20)]
    other = [(rec, dict(cap_type="Draw No Bet|", market_id="dnb_h")) for _ in range(20)]
    assert len(D.cap_walk(goal, 39, _CAP_CFG)) == 20
    assert len(D.cap_walk(other, 39, _CAP_CFG)) == _TYPE_CAP
    assert len(D.cap_walk(goal, 39, D._profile_cfg("reference"))) == 20      # reference: no type caps at all
    assert len(D.cap_walk(other, 39, D._profile_cfg("reference"))) == 20


def test_slips_meta_arithmetic_by_hand():
    recs = [dict(eventId="a", pick=dict(type_key="X", fair=0.5, p=0.55), candidates=[]),
            dict(eventId="b", pick=dict(type_key="Y", fair=0.6, p=0.62),
                 candidates=[dict(type_key="Z", fair=0.4, p=0.45)])]
    slips = {"BANKERS": [], "GOALS": [dict(eventId="a", type_key="X", odds=1.9), dict(eventId="b", type_key="Z", odds=2.4)],
             "GOALRICH": [], "ACCA39": [dict(eventId="a", type_key="X", odds=1.9)], "FULL": []}
    m = D.slips_meta(slips, recs)
    assert m["GOALS"]["fair_joint"] == pytest.approx(0.5 * 0.4)
    assert m["GOALS"]["p_joint"] == pytest.approx(0.55 * 0.45)
    assert m["GOALS"]["odds_total"] == pytest.approx(1.9 * 2.4)
    assert m["ACCA39"]["optional_long_shot"] and not m["ACCA39"]["book_by_default"]
    assert m["BANKERS"]["p_joint"] is None and m["BANKERS"]["book_by_default"]


# ── §17.4 data: green-group count on every record ────────────────────────────
def test_records_carry_green_groups(interim_run):
    for r in interim_run["records"]:
        for c in r["candidates"]:
            assert isinstance(c["green_groups"], list)
        if r["no_bet"] and r["no_bet"]["closest_candidate"]:
            cc = r["no_bet"]["closest_candidate"]
            # 2026-10-15.1 (§7.4 _choose_seven): the closest-candidate summary carries the vote fields,
            # not the shrink weight / class.
            assert "green_groups" in cc and {"p_vote", "edge_vote"} <= set(cc)


# ── directive_audit: value gates on p_val, vote checks on p_vote ─────────────
def test_self_audit_rederives_p_val(w1_run):
    res = copy.deepcopy(w1_run)
    aud = DA.audit_method(res, _events(), "normative")
    assert aud["checked"] > 0 and aud["failed"] == []
    rec = next(r for r in res["records"] if r["pick"])
    ev = next(e for e in _events() if str(e["eventId"]) == rec["eventId"])
    rows = {r["id"]: r for r in MS.universe(ev, reference=False)}
    pk = copy.deepcopy(rec["pick"])
    assert DA.check_pick(pk, ev, rows, "shin", res["benter"]) == []
    assert "EDGE" in DA.check_pick(dict(pk, w=0.5), ev, rows, "shin", res["benter"])        # p_val not from w
    assert "EDGE" in DA.check_pick(dict(pk, edge_vote=pk["edge_vote"] + 0.01), ev, rows, "shin", res["benter"])
    far = dict(pk, p_vote=pk["fair"] + 0.2, edge_vote=0.2)
    assert "VETO" in DA.check_pick(far, ev, rows, "shin", res["benter"])                    # veto on p_vote


def test_contract_row_reports_both_probabilities(w1_run):
    rec = next(r for r in w1_run["records"] if r["pick"])
    row = D._contract_row(rec, "value")
    assert row["p_ship"] == rec["pick"]["p"]
    assert row["method"]["p_val"] == rec["pick"]["p"] and row["method"]["p_vote"] == rec["pick"]["p_vote"]
    assert row["method"]["w"] == rec["pick"]["w"] and row["method"]["shrink_class"] == rec["pick"]["shrink_class"]
