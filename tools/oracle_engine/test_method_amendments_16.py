"""[2026-10-11] METHOD_VERSION 2026-10-11.1 — spec §16 amendments (kept under 2026-10-12.1), one block per item.

Spec: docs/method/ORACLE_METHOD.md §16 (normative profile only; the reference
profile keeps 2026-10-09 behaviour and test_reproduce_20261009.py stays exact).
Constants come from contract/method_params.json (never hard-coded here except
as the hand-computed expectations of the examples).
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from . import directive_select as D
from . import market_scorer as MS
from . import slate_calibration as SC
from . import source_families as SF
from .directive import METHOD_PARAMS, METHOD_VERSION

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
NOW = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)
SHIN_REF = json.loads((ROOT / "packages" / "engine" / "test" / "fixtures" / "shin_reference.json")
                      .read_text(encoding="utf-8"))


def _events():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


@pytest.fixture(scope="module")
def norm_run():
    return D.run_method(_events(), NOW, profile="normative", method_state=None)


#: §17 (2026-10-12.1): under the interim shrink (w <= 0.15) the 10-09 slate yields no pick, so the
#: §16 checks that need picks run on a learned state whose shrink weight is 1 with the cap lifted
#: (p_val = p_raw), which leaves every §16 mechanism in force. The interim behaviour itself is locked
#: in test_method_amendments_17.py.
W1_STATE = {"shrink": {k: {"w": 1.0, "se": 0.01, "n": METHOD_PARAMS["shrink"]["outcomes_min_n"]}
                       for k in METHOD_PARAMS["shrink"]["classes"]}}


@pytest.fixture(scope="module")
def norm_run_w1():
    return D.run_method(_events(), NOW, profile="normative", method_state=W1_STATE)


# ── §16.1 reserve teams ──────────────────────────────────────────────────────
@pytest.mark.parametrize("home,away,thin", [
    ("De Graafschap", "Jong FC Utrecht", True),
    ("Flekkeroy IL", "Odds BK 2", True),
    ("jong ajax amsterdam", "VVV Venlo", True),           # case-insensitive (§16.1)
    ("Bayern Munich II", "Ulm", True),
    ("Real Madrid Castilla", "Celta B", True),
    ("Brentford U-21", "Leeds U23", True),
    ("Jongeren FC", "Ajax", False),                       # "Jong" must be a separate word
    ("Bristol City", "Stoke City", False),
])
def test_reserve_team_pattern(home, away, thin):
    ev = {"league": "Eerste Divisie", "home": home, "away": away}
    assert SF.is_thin(ev) is thin
    assert SF.is_thin(ev, team_check=False) is False      # reference profile: no team check


def test_jong_fc_utrecht_labelled_non_senior_on_1009(norm_run):
    rec = next(r for r in norm_run["records"] if r["away"] == "Jong FC Utrecht")
    assert rec["labels"]["senior"] is False and rec["labels"]["thin"] is True
    rec2 = next(r for r in norm_run["records"] if r["away"] == "Odds BK 2")
    assert rec2["labels"]["senior"] is False


# ── §16.2 Context display-only ───────────────────────────────────────────────
def test_context_is_display_only(norm_run):
    # 2026-10-15.1 (plan §1B B1): the Context family was only ever computed for result markets
    # (1X2 / DC / DNB / AH), which are not scored live any more, so on the allowed-market universe it never
    # appears. What stays true: Context never votes, and it is still declared display-only.
    for r in norm_run["records"]:
        for c in r["candidates"]:
            assert "Context" not in c["applicable"] and "Context" not in c["green"]
            assert "Context" not in c["opposing"]
            if "Context" in c["per_family"]:
                assert c["per_family"]["Context"]["vote"] == "display"
    assert norm_run["method"]["display_only"] == ["Context"]


# ── §16.3 evidence groups ────────────────────────────────────────────────────
@pytest.mark.parametrize("app,green,opp,want", [
    # Season green + Table neutral -> SeasonTable neutral (every applicable member must be green)
    (["Season", "Table", "Recent5"], ["Season", "Recent5"], [],
     {"SeasonTable": "neutral", "Recent5": "green"}),
    # both members green -> one green group (not two)
    (["Season", "Table"], ["Season", "Table"], [], {"SeasonTable": "green"}),
    # Table absent (goals market) -> SeasonTable decided by Season alone
    (["Season", "Recent5", "H2H"], ["Season", "Recent5", "H2H"], [],
     {"SeasonTable": "green", "Recent5": "green", "H2H": "green"}),
    # any opposing member -> opposing group, even with a green partner
    (["Season", "Table", "xG(real)"], ["Season", "xG(real)"], ["Table"],
     {"SeasonTable": "opposing", "xG": "green"}),
    # family not in any group (Context) contributes nothing
    (["Recent5", "Context"], ["Recent5", "Context"], [], {"Recent5": "green"}),
    ([], [], [], {}),
])
def test_group_vote_truth_table(app, green, opp, want):
    assert D.group_votes(app, green, opp) == want


def _cand(groups, edge=0.05, p=0.6, ev_gate=0.01):
    gg = [k for k, v in groups.items() if v == "green"]
    return dict(groups=groups, green_groups=gg, opposing_groups=[k for k, v in groups.items() if v == "opposing"],
                group_share=len(gg) / len(groups) if groups else 0.0, edge=edge, p=p, ev_gate=ev_gate,
                green=[], applicable=[], opposing=[], share=0.0)


@pytest.mark.parametrize("groups,strong,supported", [
    ({"SeasonTable": "green", "Recent5": "green", "H2H": "green"}, True, False),
    # §23.10 (2026-10-15.2, D2): 2 green + 1 neutral, 0 opposing = SUPPORTED.
    ({"SeasonTable": "green", "Recent5": "green", "H2H": "neutral"}, False, True),
    ({"SeasonTable": "green", "Recent5": "green", "H2H": "green", "xG": "neutral"}, True, False),
    ({"SeasonTable": "green", "Recent5": "green"}, True, False),          # alt rule: 2 of 2 all green
    ({"SeasonTable": "green", "Recent5": "neutral"}, False, False),
    ({"SeasonTable": "green", "Recent5": "green", "H2H": "opposing"}, False, False),
    ({"SeasonTable": "green"}, False, False),                             # < supported_min_applicable
])
def test_group_tiers(groups, strong, supported):
    c = _cand(groups)
    assert D.is_strong(c) is strong
    assert D.is_supported(c) is supported


def test_rank_key_uses_green_group_count_and_share():
    a = _cand({"SeasonTable": "green", "Recent5": "green", "H2H": "green"}, edge=0.03)
    b = _cand({"SeasonTable": "green", "Recent5": "green", "H2H": "neutral"}, edge=0.12)
    assert D.k_m(a) > D.k_m(b)
    assert D.k_m(a)[:2] == (3, 1.0)


def test_candidates_carry_groups_and_family_votes(norm_run):
    for r in norm_run["records"]:
        for c in r["candidates"]:
            assert set(c["green_groups"]) == {k for k, v in c["groups"].items() if v == "green"}
            assert c["green_groups"] == [k for k in c["groups"] if c["groups"][k] == "green"]
        pk = r["pick"]
        if pk:
            # §23.10 (2026-10-15.2, D2): SUPPORTED = >= 2 green, 0 opposing, neutral allowed
            assert not pk["opposing_groups"]
            g, a = len(pk["green_groups"]), len(pk["groups"])
            if pk["tier"] == "STRONG":
                assert g >= 3 or (g >= 2 and g == a)
            else:
                assert pk["tier"] == "SUPPORTED" and 2 <= g < a


# ── §16.4 logit recalibration ────────────────────────────────────────────────
def _syn(n, a, b, cls="R", restricted=False):
    out = []
    for i in range(n):
        p_raw = 0.2 + 0.6 * i / max(1, n - 1)
        x = math.log(p_raw / (1 - p_raw))
        fair = 1 / (1 + math.exp(-(a + b * x)))
        out.append(dict(p_raw=p_raw, fair=fair, recal_class=cls, restricted=restricted))
    return out


def test_recalibration_ols_recovers_line():
    # Symmetric fit (§16.4): through the origin, a == 0, so complements stay coherent.
    fit = SC.fit_recalibration(_syn(40, 0.0, 0.6), None)
    assert fit["R"]["source"] == "slate" and fit["R"]["n"] == 40
    assert fit["R"]["a"] == 0.0 and fit["R"]["b"] == pytest.approx(0.6, abs=1e-12)
    assert SC.fit_recalibration(_syn(40, 0.3, 0.6), None)["R"]["a"] == 0.0
    assert fit["G"] == dict(a=0.0, b=1.0, source="identity", n=0)


def test_recalibration_min_n_clamp_restricted_and_outcomes():
    n_min = METHOD_PARAMS["recalibration"]["slate_min_n"]
    assert SC.fit_recalibration(_syn(n_min - 1, 0.1, 0.6), None)["R"]["source"] == "identity"
    assert SC.fit_recalibration(_syn(40, 0.1, 0.6, restricted=True), None)["R"]["source"] == "identity"
    lo, hi = METHOD_PARAMS["recalibration"]["b_clamp"]
    f = SC.fit_recalibration(_syn(40, 0.0, 0.1), None)["R"]
    assert f["b"] == lo
    big = METHOD_PARAMS["recalibration"]["outcomes_min_n"]
    st = {"recalibration": {"R": {"a": -0.2, "b": 9.0, "n": big}, "G": {"a": 0.3, "b": 0.7, "n": big - 1}}}
    fit = SC.fit_recalibration(_syn(40, 0.1, 0.6, "G"), st)
    assert fit["R"] == dict(a=0.0, b=hi, source="outcomes", n=big)
    assert fit["G"]["source"] == "slate"                          # n below outcomes_min_n -> interim
    assert SC.recal(0.5, (0.0, 1.0)) == pytest.approx(0.5)
    assert SC.recal(0.999999, (0.0, 1.0)) == pytest.approx(METHOD_PARAMS["recalibration"]["p_clip"][1])


def test_recalibration_stamped_and_applied(norm_run):
    rc = norm_run["recalibration"]
    assert set(rc) == set(METHOD_PARAMS["recalibration"]["classes"])
    for v in rc.values():
        assert set(v) == {"a", "b", "source", "n"}
    for r in norm_run["records"]:
        for c in r["candidates"][:5]:
            ab = rc[c["recal_class"]]
            assert c["offset"] is None
            # §17.1: the recalibrated combined p is the VOTE probability (``p`` is now p_val)
            assert c["p_vote"] == pytest.approx(SC.recal(c["p_raw"], (ab["a"], ab["b"])), abs=1e-15)
            for v in c["per_family"].values():
                assert v["p_debiased"] == pytest.approx(SC.recal(v["p_raw"], (ab["a"], ab["b"])), abs=1e-15)
    assert all(v["offset"] is None for v in norm_run["offsets"].values())


def test_recal_class_h_for_half_markets():
    assert MS.recal_class("shdc_12", "R") == "H" and MS.recal_class("bhu15_no", "G") == "H"
    assert MS.recal_class("dc_12", "R") == "R" and MS.recal_class("cor75", "C") == "C"


# ── §16.5 Shin de-vig ────────────────────────────────────────────────────────
@pytest.mark.parametrize("case", [c for c in SHIN_REF["cases"] if c["origin"] == "external"],
                         ids=lambda c: c["name"])
def test_shin_matches_external_reference(case):
    got = MS.shin(case["odds"])
    assert got == pytest.approx(case["probs"], abs=1e-9)
    assert sum(got) == pytest.approx(1.0, abs=1e-9)


def test_shin_hand_computed_two_way():
    # Odds 1.5 / 2.74: pi = (0.666667, 0.364964), B = 1.031630. Solving
    # sum (sqrt(z^2 + 4(1-z) pi^2/B) - z) / (2(1-z)) = 1 by hand gives z = 0.0317273
    # and fair = (0.650852, 0.349148) (mberk/shin README prints the same).
    f = MS.shin([1.5, 2.74])
    z = 0.03172728540646625
    B = 1 / 1.5 + 1 / 2.74
    by_formula = [(math.sqrt(z * z + 4 * (1 - z) * (1 / o) ** 2 / B) - z) / (2 * (1 - z)) for o in (1.5, 2.74)]
    assert f == pytest.approx(by_formula, abs=1e-9)
    assert f == pytest.approx([0.650852, 0.349148], abs=1e-6)
    # the favourite gets MORE than proportional (favourite-longshot correction)
    assert f[0] > (1 / 1.5) / B


def _am(*markets):
    return MS.market_book({"odds": {"allMarkets": [
        {"name": n, "specifier": sp, "outcomes": [{"desc": d, "odds": o} for d, o in outs]}
        for n, sp, outs in markets]}})


def test_dc_fair_from_shin_1x2_else_sum2():
    x12 = ("1X2", None, [("Home", "2.0"), ("Draw", "3.4"), ("Away", "3.9")])
    dc = ("Double Chance", None, [("Home or Draw", "1.28"), ("Home or Away", "1.33"), ("Draw or Away", "1.80")])
    am = _am(x12, dc)
    sh = MS.shin([2.0, 3.4, 3.9])
    fair, odds, how, prop = MS.fair_of(am, "Double Chance", "", "Home or Draw", "DC", "shin")
    assert how == "dc_from_1x2" and odds == 1.28 and fair == pytest.approx(sh[0] + sh[1], abs=1e-15)
    inv = 1 / 1.28 + 1 / 1.33 + 1 / 1.80
    assert prop == pytest.approx(2 * (1 / 1.28) / inv, abs=1e-15)
    # no 1X2 book -> the §5.3 sum-2 rule
    fair2, _, how2, _ = MS.fair_of(_am(dc), "Double Chance", "", "Home or Draw", "DC", "shin")
    assert how2 == "sum2" and fair2 == pytest.approx(prop, abs=1e-15)
    # 2H DC reads the 2H 1X2 book
    sh2 = ("2nd Half - 1X2", None, [("Home", "2.6"), ("Draw", "2.2"), ("Away", "4.0")])
    sdc = ("2nd Half - Double Chance", None, [("Home or Draw", "1.2"), ("Home or Away", "1.6"), ("Draw or Away", "1.5")])
    f3, _, how3, _ = MS.fair_of(_am(sh2, sdc), "2nd Half - Double Chance", "", "Home or Away", "DC", "shin")
    s = MS.shin([2.6, 2.2, 4.0])
    assert how3 == "dc_from_1x2" and f3 == pytest.approx(s[0] + s[2], abs=1e-15)


def test_two_way_and_ah_rung_are_shin_with_fair_prop():
    am = _am(("Draw No Bet", None, [("Home", "1.99"), ("Away", "1.83")]))
    row = dict(src=("Draw No Bet", "", "Away", "Home"), gb=None)
    pr = MS.price_row(am, row, "shin")
    assert pr["fair"] == pytest.approx(MS.shin([1.83, 1.99])[0], abs=1e-15)
    assert pr["fair_prop"] == pytest.approx((1 / 1.83) / (1 / 1.83 + 1 / 1.99), abs=1e-15)
    ah = dict(src=("ahLadder", "-1", "away", "home"), gb=None, rung={"home": "1.41", "away": "2.95"})
    pa = MS.price_row({}, ah, "shin")
    assert pa["fair"] == pytest.approx(MS.shin([2.95, 1.41])[0], abs=1e-15)
    assert pa["fair_prop"] == pytest.approx(0.32339, abs=1e-5)                 # §14.5


# ── §16.6 Benter gate probability + EV gate ──────────────────────────────────
def test_benter_c_formula():
    p, f = 0.6, 0.5
    want = math.sqrt(p * f) / (math.sqrt(p * f) + math.sqrt((1 - p) * (1 - f)))
    assert D.benter_c(p, f, 0.5, 0.5) == pytest.approx(want, abs=1e-15)
    assert D.benter_c(p, f, 0.5, 0.5) == pytest.approx(0.550510257, abs=1e-9)
    assert D.benter_c(p, f, 1.0, 0.0) == pytest.approx(p)        # all model
    assert D.benter_c(p, f, 0.0, 1.0) == pytest.approx(f)        # all market
    assert D.benter_c(0.7, 0.7, 0.5, 0.5) == pytest.approx(0.7)  # agreement is a fixed point


def test_benter_params_interim_and_fitted():
    d = METHOD_PARAMS["benter"]
    assert D.benter_params(None) == dict(alpha=d["alpha_default"], beta=d["beta_default"], source="default", n=0)
    st = {"benter": {"alpha": 0.8, "beta": 0.3, "n": d["outcomes_min_n"]}}
    assert D.benter_params(st) == dict(alpha=0.8, beta=0.3, source="outcomes", n=d["outcomes_min_n"])
    st["benter"]["n"] -= 1
    assert D.benter_params(st)["source"] == "default"


def test_ev_gate_blocks_strong_and_is_named():
    groups = {"SeasonTable": "green", "Recent5": "green", "H2H": "green"}
    assert D.is_strong(_cand(groups, ev_gate=0.0))                 # >= ev_min passes
    bad = _cand(groups, ev_gate=-0.001)
    assert not D.is_strong(bad) and not D.is_supported(bad)
    assert D.why_rejected(bad) == ["EV"]                   # §23.10 (D3) code


@pytest.mark.parametrize("run", ["norm_run", "norm_run_w1"])
def test_ev_gate_on_picks_and_candidates(run, request):
    norm_run = request.getfixturevalue(run)
    b = norm_run["benter"]
    assert b["source"] == "default" and (b["alpha"], b["beta"]) == (0.5, 0.5)
    n = 0
    for r in norm_run["records"]:
        for c in r["candidates"]:
            cc = D.benter_c(c["p"], c["fair"], b["alpha"], b["beta"])
            assert c["c"] == pytest.approx(cc, abs=1e-15)
            assert c["ev_gate"] == pytest.approx(cc * (1 - c["push"]) * c["book_as"]["odds"] + c["push"] - 1,
                                                 abs=1e-15)
            assert c["ev"] == pytest.approx(c["p"] * (1 - c["push"]) * c["odds"] + c["push"] - 1, abs=1e-15)
        pk = r["pick"]
        if pk:
            n += 1
            # §19.3 (2026-10-12.2): the EV gate is no pick test in the normative profile (still computed)
            assert pk["ev_gate_applies"] is METHOD_PARAMS["benter"]["ev_gate_picks"]
            if pk["ev_gate_applies"]:              # §23.10 (D3 amended): the gate reads ev_pick (auto: p_vote)
                assert pk["ev_pick"] >= METHOD_PARAMS["gates"]["ev_min"] and pk["ev_gate_source"] == "p_vote"
            assert {"ev", "ev_gate", "c", "push"} <= set(pk)
    assert n > 0 or run == "norm_run"                    # §17: 0 picks allowed under the interim shrink
    # §19.3: EV_NEGATIVE is dropped from why_rejected and the NO BET census while ev_gate_picks is false
    # §23.10 (2026-10-15.2, D3): the EV gate is a pick test again (code ``EV``).
    assert "EV_NEGATIVE" not in norm_run["census"]["closest_headline"]
    assert METHOD_PARAMS["benter"]["ev_gate_picks"] is True


# ── §16.7 coherent HT/FT ─────────────────────────────────────────────────────
def test_convolution_sums_to_one_and_matches_half_marginals():
    F, S = MS.grid(0.62, 0.48, -0.1), MS.grid(0.81, 0.66, -0.1)
    G = MS.convolve_halves(F, S)
    assert G.shape == (2 * F.shape[0] - 1,) * 2
    assert G.sum() == pytest.approx(1.0, abs=1e-12)
    brute = np.zeros_like(G)
    for a in range(F.shape[0]):
        for b in range(F.shape[1]):
            brute[a:a + S.shape[0], b:b + S.shape[1]] += F[a, b] * S
    assert np.abs(G - brute).max() < 1e-15
    # home-goal and away-goal marginals = convolution of the half marginals
    assert np.allclose(G.sum(axis=1), np.convolve(F.sum(axis=1), S.sum(axis=1)), atol=1e-15)
    assert np.allclose(G.sum(axis=0), np.convolve(F.sum(axis=0), S.sum(axis=0)), atol=1e-15)
    # FT draw read off G = P(first-half margin + second-half margin = 0)
    pd = sum(F[a, b] * S[c, d] for a in range(11) for b in range(11) for c in range(11) for d in range(11)
             if a - b + c - d == 0)
    assert np.trace(G) == pytest.approx(pd, abs=1e-12)


def test_coherent_family_grids_and_markets_read_g():
    G, F, S = MS.family_grids(1.4, 1.1, -0.1, 0.45, coherent=True)
    G0, F0, S0 = MS.family_grids(1.4, 1.1, -0.1, 0.45)
    assert np.array_equal(F, F0) and np.array_equal(S, S0) and G.shape == (21, 21) and G0.shape == (11, 11)
    w, q = MS._over(2.5)(G, F, S)
    _, tot, _ = MS.masks(G)
    assert w == pytest.approx(G[tot > 2.5].sum()) and q == 0
    # DNB Home on G = AH Home(0) on G
    assert MS.ah_wq(G, "home", 0.0) == pytest.approx((MS.p_side(G, "home"), np.trace(G)))


# ── §16.8 H2H orientation + auto-drop ───────────────────────────────────────
def test_h2h_shared_token_case():
    home, away = "Galatasaray Istanbul", "Kasimpasa Istanbul"
    assert SF.h2h_orient("Galatasaray", "Kasimpasa", home, away) == 1
    assert SF.h2h_orient("Kasimpasa Istanbul", "Galatasaray Istanbul", home, away) == -1
    assert SF.h2h_orient("Kasimpasa SK", "Galatasaray SK", home, away) == -1
    assert SF.h2h_orient("Istanbul XI", "Somebody", home, away) == 0        # only the shared token
    # the 2026-10-09 rule skips every one of these meetings ("istanbul" belongs to both)
    assert not (SF.same_team("Galatasaray Istanbul", home) and not SF.same_team("Galatasaray Istanbul", away))
    ev = {"home": home, "away": away, "stats": {"h2h": {"matches": [
        {"uts": NOW.timestamp() - 86400 * 100 * i, "home_team": h, "away_team": a, "home_goals": hg, "away_goals": ag}
        for i, (h, a, hg, ag) in enumerate([("Galatasaray Istanbul", "Kasimpasa Istanbul", 3, 1),
                                             ("Kasimpasa Istanbul", "Galatasaray Istanbul", 0, 2),
                                             ("Galatasaray", "Kasimpasa", 2, 2)], start=1)]}}}
    assert SF.fam_h2h(ev, 1.4, NOW) is None
    fam = SF.fam_h2h(ev, 1.4, NOW, fixed=True)
    assert fam is not None and fam["n"] == 3
    k, (hh, ha) = METHOD_PARAMS["families"]["h2h_shrink_k"], METHOD_PARAMS["families"]["h2h_mu_hfa"]
    assert fam["lh"] == pytest.approx(SF.shrink(7 / 3, 3, 1.4 * hh, k))       # 3 + 2 + 2 home-team goals
    assert fam["la"] == pytest.approx(SF.shrink(3 / 3, 3, 1.4 * ha, k))       # 1 + 0 + 2


def test_h2h_exact_name_first():
    # "Real Madrid" v "Real Sociedad": exact names orient even though "real" is shared
    assert SF.h2h_orient("Real Sociedad", "Real Madrid", "Real Madrid", "Real Sociedad") == -1
    assert SF.h2h_orient("Real Madrid", "Real Sociedad", "Real Madrid", "Real Sociedad") == 1


def test_h2h_auto_drop_thresholds():
    h = METHOD_PARAMS["h2h"]
    assert D.h2h_dropped({"h2h": {"brier_skill": h["drop_if_brier_skill_le"], "n": h["skill_min_n"]}})
    assert not D.h2h_dropped({"h2h": {"brier_skill": h["drop_if_brier_skill_le"], "n": h["skill_min_n"] - 1}})
    assert not D.h2h_dropped({"h2h": {"brier_skill": 0.01, "n": 10_000}})
    assert not D.h2h_dropped(None)


def test_h2h_auto_drop_and_outcome_fits_in_run():
    ev = _events()
    big = METHOD_PARAMS["recalibration"]["outcomes_min_n"]
    st = {"h2h": {"brier_skill": -0.02, "n": 400}, "recalibration": {"R": {"a": 0.0, "b": 0.8, "n": big}}}
    res = D.run_method(ev, NOW, profile="normative", method_state=st, method_state_sha256="abc")
    assert res["method_state_sha256"] == "abc"
    assert res["recalibration"]["R"]["source"] == "outcomes"
    assert "H2H" in res["method"]["display_only"]
    shown = 0
    for r in res["records"]:
        for c in r["candidates"]:
            assert "H2H" not in c["applicable"]
            if "H2H" in c["per_family"]:
                shown += 1
                assert c["per_family"]["H2H"]["vote"] == "display"
    assert shown


# ── §16.9 learned state ──────────────────────────────────────────────────────
def test_load_method_state(tmp_path):
    assert D.load_method_state(tmp_path / "absent.json") == (None, None)
    p = tmp_path / "method_state.json"
    body = json.dumps({"version": 1, "benter": {"alpha": 0.6, "beta": 0.4, "n": 10}}).encode()
    p.write_bytes(body)
    st, sha = D.load_method_state(p)
    assert st["benter"]["alpha"] == 0.6 and sha == hashlib.sha256(body).hexdigest()
    p.write_bytes(b"not json")
    assert D.load_method_state(p) == (None, hashlib.sha256(b"not json").hexdigest())


def test_slate_stamps(norm_run):
    assert norm_run["METHOD_VERSION"] == METHOD_VERSION == METHOD_PARAMS["METHOD_VERSION"]
    assert "method_state_sha256" in norm_run and norm_run["method_state_sha256"] is None
    m = norm_run["method"]
    assert m["devig"] == "shin" and m["halves_coherent"] and m["evidence_groups"] and m["ev_gate"] and m["h2h_fix"]


def test_reference_profile_switches_everything_off():
    ref = D.run_method(_events()[:60], NOW, profile="reference")
    assert ref["recalibration"] is None and ref["benter"] is None and ref["method_state_sha256"] is None
    assert ref["method"]["devig"] == "proportional" and not ref["method"]["halves_coherent"]
    for r in ref["records"]:
        for c in r["candidates"]:
            assert "groups" not in c and c["c"] is None and c["ev_gate"] is None


# ── §16.10 learning capture ──────────────────────────────────────────────────
def test_every_scored_candidate_carries_learning_fields(norm_run):
    n = 0
    for r in norm_run["records"]:
        for c in r["candidates"]:
            n += 1
            for k in ("p_raw", "p", "fair", "fair_prop", "c", "cls", "recal_class", "book_as", "push"):
                assert c.get(k) is not None, (r["eventId"], c["type_key"], k)
            assert all("p_raw" in v for v in c["per_family"].values())
    assert n > 1000


# ── probability axioms on the frozen 10-09 sidecar ───────────────────────────
# 2026-10-15.1 (plan §1B B1, §12.1): the AH / DNB / 1X2 / DC / Under<=3 identity pairs this test used to
# check (AH(0)=DNB, AH(-0.5)=1X2, Over L + Under L = 1) all involve markets that are no longer scored in the
# live profile, so they were retired. The axioms below hold for the allowed goal rows that remain:
# every family's raw probability is monotone along each line ladder.
_CHAINS = [
    # Asian Over 2 / 3 are left out: their p_raw is conditional on no refund (win/(1-push)), so it is not bounded by the neighbours.
    ("Over/Under Over 1.5", "Over/Under Over 2.5"),
    ("Over/Under Under 4.5", "Over/Under Under 3.5"),                                  # Unders grow with the line
    ("Home O/U Over 0.5", "Home O/U Over 1.5"),
    ("Away O/U Over 0.5", "Away O/U Over 1.5"),
]


def test_probability_axioms_same_event_pairs(norm_run):
    checked = 0
    for r in norm_run["records"]:
        by = {c["type_key"]: c for c in r["candidates"]}
        for chain in _CHAINS:
            rows = [by[k] for k in chain if k in by]
            for lo, hi in zip(rows, rows[1:]):
                for fam in set(lo["per_family"]) & set(hi["per_family"]):
                    x, y = lo["per_family"][fam]["p_raw"], hi["per_family"][fam]["p_raw"]
                    assert x + 1e-9 >= y, (r["eventId"], lo["type_key"], hi["type_key"], fam, x, y)
                    checked += 1
    assert checked > 100


# ── directive_audit: Shin FAIR, group TIER, EV gate ──────────────────────────
def test_self_audit_passes_normative_and_catches_ev_and_shin(norm_run_w1):
    import copy

    from . import directive_audit as DA
    res = copy.deepcopy(norm_run_w1)
    aud = DA.audit_method(res, _events(), "normative")
    assert aud["checked"] > 0 and aud["failed"] == []
    rec = next(r for r in res["records"] if r["pick"])
    ev = next(e for e in _events() if str(e["eventId"]) == rec["eventId"])
    rows = {r["id"]: r for r in MS.universe(ev, reference=False)}
    pk = copy.deepcopy(rec["pick"])
    assert DA.check_pick(pk, ev, rows, "shin", res["benter"]) == []
    assert "FAIR" in DA.check_pick(pk, ev, rows, "proportional", res["benter"])
    bad = dict(pk, ev_gate=pk["ev_gate"] + 0.01)
    assert "EV" in DA.check_pick(bad, ev, rows, "shin", res["benter"])
    g2 = dict(pk, groups={k: "neutral" for k in pk["groups"]})
    assert "TIER" in DA.check_pick(g2, ev, rows, "shin", res["benter"])
