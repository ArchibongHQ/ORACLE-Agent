"""§16 amendments (METHOD_VERSION 2026-10-11.1) in the verifier: unit tests from the spec text."""

from __future__ import annotations

import copy
import hashlib
import json
import math

import numpy as np
import pytest

from tools.oracle_verify import VERIFIER_METHOD_VERSION, checks, slips7
from tools.oracle_verify import grid as gr
from tools.oracle_verify import method as mt
from tools.oracle_verify.conftest import NOW
from tools.oracle_verify.data import resolve_profile
from tools.oracle_verify.devig import fair_three_way, shin_book, shin_two_way


def test_version_bumped(P):
    assert VERIFIER_METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-19.3"


# --- §16.5 Shin ------------------------------------------------------------------

def test_shin_two_way_hand_computed():
    """Two-way book 1.80 / 2.10: π = (0.555556, 0.476190), B = 1.031746.
    For two outcomes the Shin solution splits the overround equally:
    fair_1 = π_1 − (B − 1)/2 = 0.555556 − 0.015873 = 0.539683 (hand-computed);
    and z from Σ fair_i(z) = 1 is 0.0317522."""
    p1, p2 = 1 / 1.80, 1 / 2.10
    hand = p1 - (p1 + p2 - 1) / 2
    assert hand == pytest.approx(0.5396825397, abs=1e-10)
    f, z = shin_book([1.80, 2.10])
    assert f[0] == pytest.approx(hand, abs=1e-10) and f[1] == pytest.approx(1 - hand, abs=1e-10)
    assert z == pytest.approx(0.0317522, abs=1e-6)
    assert shin_two_way(1.80, 2.10) == pytest.approx(hand, abs=1e-10)


def test_shin_three_way_root_and_favourite_shift():
    """1X2 2.00 / 3.40 / 4.00: Σ fair = 1 at the root; the formula holds at the stated z;
    Shin moves probability toward the favourite vs proportional (favourite-longshot)."""
    odds = [2.0, 3.4, 4.0]
    f, z = shin_book(odds)
    assert sum(f) == pytest.approx(1, abs=1e-10)
    pis = [1 / o for o in odds]
    B = sum(pis)
    for fi, q in zip(f, pis):
        assert fi == pytest.approx((math.sqrt(z * z + 4 * (1 - z) * q * q / B) - z) / (2 * (1 - z)), abs=1e-15)
    assert f[0] > fair_three_way(2.0, odds) and f[2] < fair_three_way(4.0, odds)
    assert f == pytest.approx([0.4836477, 0.2799872, 0.2363650], abs=1e-6)


def test_shin_no_overround_falls_back_to_proportional():
    f, z = shin_book([2.0, 2.0])
    assert f == [0.5, 0.5] and z == 0.0


def test_normative_fair_is_shin_two_way(norm_derived, P):
    """Normative fair: two-way Shin per market (§16.5). The 1X2-sum Double Chance and AH-rung fairs
    belonged to rows that left the live universe (§2 / §1B B1, 2026-10-15.1); every live goal row is a
    two-way book (or its Goal Bounds complement)."""
    seen = 0
    for r in norm_derived["fixtures"]:
        for c in r.get("cands") or []:
            pr = c["price"]
            if pr["kind"] != "two" or c["fair_method"] != "two_way":
                continue
            m = r["mk"][(pr["name"], pr["spec"])]
            o, op = float(m[pr["sel"]]), float(m[pr["partner"]])
            assert c["fair"] == pytest.approx(shin_two_way(o, op), abs=1e-12)
            assert c["fair_prop"] == pytest.approx((1 / o) / (1 / o + 1 / op), abs=1e-15)
            seen += 1
    assert seen > 100
    # [2026-10-21 owner activation, §23.3] `allowed_markets` brings the 1X2-sum
    # Double Chance rows (`dc_*` / `shdc_*`) and the three-way 1X2 / Highest Scoring
    # Half families back into the live universe. They keep their own documented
    # de-vig — `shin_1x2_sum` for a 1X2-sum, `three_way` for a three-way book — and
    # the AH rungs stay out of it entirely (only two-way/AH-pair rows had them).
    other = {(c["price"]["kind"], c["fair_method"])
             for r in norm_derived["fixtures"] for c in r.get("cands") or []
             if c["price"]["kind"] != "two"}
    assert other <= {("sum2", "shin_1x2_sum"), ("three", "three_way")}
    assert not any(kind == "ah" for kind, _ in other)


# --- §16.7 coherent HT/FT -----------------------------------------------------------

def test_convolution_normalises_and_matches_half_marginals():
    M = 10
    F = gr.dc_grid(0.62, 0.48, -0.1, M)
    S = gr.dc_grid(0.80, 0.61, -0.1, M)
    G = gr.convolve_halves(F, S)
    assert G.shape == (2 * M + 1, 2 * M + 1)
    assert G.sum() == pytest.approx(1.0, abs=1e-12) and (G >= 0).all()
    # FT home goals = HT home goals + 2H home goals (independent halves)
    assert np.allclose(G.sum(axis=1), np.convolve(F.sum(axis=1), S.sum(axis=1)), atol=1e-15)
    assert np.allclose(G.sum(axis=0), np.convolve(F.sum(axis=0), S.sum(axis=0)), atol=1e-15)
    # the batched calibration path agrees with the explicit convolution
    ph, px, po = gr.coherent_batch_probs(F[None], S[None], M)
    assert ph[0] == pytest.approx(gr.Ph(G), abs=1e-13)
    assert px[0] == pytest.approx(gr.Px(G), abs=1e-13)
    assert po[0] == pytest.approx(gr.total_over(G, 2.5)[0], abs=1e-13)


def test_normative_full_time_grid_is_convolution(norm_derived):
    r = next(r for r in norm_derived["fixtures"] if r["status"] == "ANALYSED")
    g = r["grids"]["Season"]
    assert np.allclose(g["G"], gr.convolve_halves(g["F"], g["S"]), atol=0)


# --- §16.3 evidence groups ---------------------------------------------------------

ALL5 = ["Season", "Recent5", "xG(real)", "H2H", "Table"]


@pytest.mark.parametrize("app,green,opp,exp_votes,exp_strong,exp_supp", [
    # SeasonTable green only when BOTH Season and Table are green
    (["Season", "Recent5", "Table"], ["Season", "Recent5"], [], {"SeasonTable": "neutral", "Recent5": "green"}, False, False),
    # 2 green of 2 applicable groups -> STRONG through the alt rule
    (["Season", "Recent5", "Table"], ["Season", "Recent5", "Table"], [], {"SeasonTable": "green", "Recent5": "green"}, True, False),
    # 2 green of 3 applicable (H2H neutral) -> SUPPORTED live (§23.10 D2, 2026-10-15.2: >= 2 green,
    # 0 opposing, neutral groups allowed); before 2026-10-15.2 it was neither
    (["Season", "Recent5", "H2H", "Table"], ["Season", "Recent5", "Table"], [],
     {"SeasonTable": "green", "Recent5": "green", "H2H": "neutral"}, False, True),
    # 3 green groups (xG neutral) -> STRONG
    (ALL5, ["Season", "Recent5", "H2H", "Table"], [],
     {"SeasonTable": "green", "Recent5": "green", "H2H": "green", "xG": "neutral"}, True, False),
    # one opposing member makes its group OPPOSING -> not STRONG
    (ALL5, ["Season", "Recent5", "H2H", "xG(real)"], ["Table"],
     {"SeasonTable": "opposing", "Recent5": "green", "H2H": "green", "xG": "green"}, False, False),
    # Season alone (Table not applicable) carries the group
    (["Season", "Recent5"], ["Season", "Recent5"], [], {"SeasonTable": "green", "Recent5": "green"}, True, False),
    # 1 of 2 groups green -> nothing
    (["Season", "Recent5"], ["Season"], [], {"SeasonTable": "green", "Recent5": "neutral"}, False, False),
])
def test_group_truth_table(P, app, green, opp, exp_votes, exp_strong, exp_supp):
    gv = mt.group_votes(app, green, opp, P)
    assert {g["group"]: g["vote"] for g in gv} == exp_votes
    vg = sum(g["vote"] == "green" for g in gv)
    vo = sum(g["vote"] == "opposing" for g in gv)
    s, sp = mt.flag_tiers(vg, vo, len(gv), P, True)
    # SUPPORTED is "not STRONG and all applicable green": every all-green case here is STRONG-flagged
    assert (s, (not s) and sp) == (exp_strong, exp_supp)


def test_supported_requires_all_groups_green_when_not_strong(P):
    # with strong_min_groups 3 and the alt rule, an all-green set of >= 2 groups is always STRONG-flagged
    for va in (2, 3, 4):
        assert mt.flag_tiers(va, 0, va, P, True) == (True, True)
    assert mt.flag_tiers(1, 0, 1, P, True) == (False, False)  # 1 applicable group < supported_min_applicable


def test_normative_ranks_by_green_groups(norm_derived, P):
    """§7.3 (2026-10-15.1): the board order is R = tier, then most green groups, highest green share,
    biggest g, highest p_vote ... (A3 'flags, then edge'); odds appear in no live key."""
    from tools.oracle_verify.slips7 import rank_key
    for r in norm_derived["ranked"]:
        c = r["pick"]
        assert c["vg"] == len(c["green_groups"]) and c["va"] == len(c["applicable_groups"])
    keys = [rank_key(r, r["pick"]) for r in norm_derived["ranked"]]
    assert keys == sorted(keys)
    flags = [(-k[0], -k[1], -k[2]) for k in keys]
    assert flags == sorted(flags, reverse=True)


# --- §16.2 Context display-only ----------------------------------------------------

def test_context_display_only(norm_derived, P):
    """§16.2: Context never votes. It is a class-R family (result markets), and
    2026-10-15.1 removed every result row from the live universe (§2). [2026-10-21
    owner activation, §23.3] `allowed_markets` brings a named set of result rows back
    — Double Chance (`dc_*`, `shdc_*`), 1X2 (`x12_*`), Highest Scoring Half, Win
    Either Half and Draw No Bet — so
    class-R candidates are live again, but Context still never appears in a vote."""
    assert norm_derived["display_only_families"] == ["Context"]
    n = 0
    r_rows = 0
    for r in norm_derived["fixtures"]:
        for c in r.get("cands") or []:
            assert "Context" not in c["applicable"] and "Context" not in c["green"] and "Context" not in c["opposing"]
            # Display-only families may be SHOWN (`per_display`) — that is the point of
            # §16.2 — but nothing that is not display-only may sit there.
            assert set(c["per_display"]) <= set(norm_derived["display_only_families"])
            if c["cls"] == "R":
                r_rows += 1
                # [2026-10-21] The pin used to enumerate the admitted result NAMES and
                # went stale twice in one day (Win Either Half, then Draw No Bet). The
                # question is not "which names" but "is this id in the contract", so ask
                # the same `slips7` admission rule the slips use (ids + dynamic prefixes).
                assert slips7.market_is_live(P, c["market_id"]), c["market_id"]
            n += 1
    assert n > 0 and r_rows > 0


# --- §16.4 recalibration -------------------------------------------------------------

def _fake(cls, p_raw, fair, restricted=False, mid="x"):
    return {"rcls": cls, "p_raw": p_raw, "fair": fair, "restricted": restricted, "market_id": mid, "cls": cls}


def _norm_prof(P):
    """§16.4 slate-fit code path: the normative profile with the §19.1 identity interim switched off."""
    return dict(resolve_profile(P, "normative"), identity_votes=False)


def test_recalibration_slate_fit_recovers_line(P):
    a0, b0 = 0.0, 0.6  # symmetric fit: line through the origin (a == 0)
    cands = []
    for i in range(40):
        p = 0.3 + 0.01 * i
        cands.append(_fake("R", p, mt.sigmoid(a0 + b0 * mt.logit(p))))
    cands.append(_fake("R", 0.5, 0.99, restricted=True))  # restricted rows never enter the fit
    fit = mt.fit_recalibration(cands, P, _norm_prof(P), None)
    assert fit["R"]["source"] == "slate" and fit["R"]["n"] == 40
    assert fit["R"]["a"] == 0.0 and fit["R"]["b"] == pytest.approx(b0, abs=1e-12)
    assert fit["G"] == {"a": 0.0, "b": 1.0, "source": "identity", "n": 0}  # n < slate_min_n
    f = mt.recal_fn(fit["R"], P)
    assert f(0.55) == pytest.approx(mt.sigmoid(a0 + b0 * mt.logit(0.55)), abs=1e-12)
    assert f(0.0) == pytest.approx(mt.sigmoid(a0 + b0 * mt.logit(P["recalibration"]["p_clip"][0])))


def test_recalibration_b_clamped(P):
    cands = [_fake("G", 0.3 + 0.01 * i, mt.sigmoid(0.1 * mt.logit(0.3 + 0.01 * i))) for i in range(30)]
    fit = mt.fit_recalibration(cands, P, _norm_prof(P), None)["G"]
    assert fit["b"] == P["recalibration"]["b_clamp"][0] and fit["b_unclamped"] == pytest.approx(0.1, abs=1e-12)
    assert fit["a"] == 0.0


def test_recalibration_outcomes_source_switch(P):
    cands = [_fake("R", 0.3 + 0.01 * i, 0.3 + 0.009 * i) for i in range(30)]
    n_min = P["recalibration"]["outcomes_min_n"]
    st = {"recalibration": {"R": {"a": -0.1, "b": 0.8, "n": n_min}, "G": {"a": 0.5, "b": 0.9, "n": n_min - 1}}}
    fit = mt.fit_recalibration(cands, P, _norm_prof(P), st)
    assert fit["R"] == {"a": 0.0, "b": 0.8, "source": "outcomes", "n": n_min}
    assert fit["G"]["source"] == "identity"  # below outcomes_min_n and no slate candidates
    ref = mt.fit_recalibration(cands, P, resolve_profile(P, "reference"), st)
    assert ref["R"]["source"] == "slate"  # the reference profile never reads learned state


def test_normative_stamps_recalibration(norm_output, P):
    rc = norm_output["recalibration"]
    assert set(rc) == set(P["recalibration"]["classes"])
    for v in rc.values():
        assert {"a", "b", "source", "n"} <= set(v)
        assert P["recalibration"]["b_clamp"][0] <= v["b"] <= P["recalibration"]["b_clamp"][1]
    assert all(o["offset"] is None for o in norm_output["offsets"].values())


# --- §16.6 Benter c + EV gate ---------------------------------------------------------

def test_benter_c_half_half():
    # a = b = 0.5: c = sqrt(p f) / (sqrt(p f) + sqrt((1-p)(1-f)))
    c = mt.benter_c(0.6, 0.5, 0.5, 0.5)
    assert c == pytest.approx(math.sqrt(0.3) / (math.sqrt(0.3) + math.sqrt(0.2)), abs=1e-15)
    assert c == pytest.approx(0.5505103, abs=1e-7)
    assert mt.benter_c(0.42, 0.42, 0.5, 0.5) == pytest.approx(0.42, abs=1e-15)
    assert mt.benter_c(0.7, 0.3, 1.0, 0.0) == pytest.approx(0.7, abs=1e-15)  # alpha=1, beta=0 -> p


@pytest.fixture(scope="module")
def evg_derived(sidecar, P):
    """§16.6 gate as a pick gate (benter.ev_gate_picks = true; §19.3 turns it off in the params)."""
    Q = copy.deepcopy(P)
    Q["benter"]["ev_gate_picks"] = True
    Q["benter"]["ev_gate_source"] = "c"  # §16.6 c-gate under test (§23.10 D3 live default is "auto")
    return mt.derive(sidecar, Q, "normative", NOW)


def test_ev_gate_applied_in_derive(evg_derived, P):
    neg = 0
    for r in evg_derived["fixtures"]:
        for c in r.get("cands") or []:
            exp_c = mt.benter_c(c["p"], c["fair"], 0.5, 0.5)
            assert c["c"] == pytest.approx(exp_c, abs=1e-15)
            assert c["ev_gate"] == pytest.approx(exp_c * (1 - c["push"]) * c["book_as"]["odds"] + c["push"] - 1, abs=1e-15)
            if c["ev_gate"] < P["gates"]["ev_min"]:
                neg += 1
                assert not c["strong"] and not c["supported"] and "EV" in c["why_rejected"]  # §23.10 D3 code
        if r.get("pick"):
            assert r["pick"]["ev_gate"] >= P["gates"]["ev_min"]
    assert neg > 0


# --- §16.1 reserve pattern ---------------------------------------------------------------

@pytest.mark.parametrize("home,away,thin", [
    ("De Graafschap", "Jong FC Utrecht", True),
    ("jong ajax amsterdam", "VVV Venlo", True),
    ("Bayern Munich II", "Ulm", True),
    ("Real Madrid B", "Sevilla", True),
    ("Sporting Kansas City 2", "Austin", True),
    ("Hertha BSC U-23", "Ulm", True),
    ("Ajax Am", "Spakenburg", True),
    ("Ajax Amateur", "Spakenburg", True),
    ("Celtic Reserves", "Rangers", True),
    ("FC Twente", "PSV Eindhoven", False),
    ("Brann", "Viking", False),
])
def test_reserve_pattern(P, home, away, thin):
    ev = {"league": "Eerste Divisie", "home": home, "away": away}
    assert mt._thin(ev, P, resolve_profile(P, "normative")) is thin
    assert mt._thin(ev, P, resolve_profile(P, "reference")) is False  # team check off in the reference profile


def test_jong_fixture_not_senior_on_1009(norm_derived):
    r = next(r for r in norm_derived["fixtures"] if r["eventId"] == "sr:match:72044714")  # De Graafschap v Jong FC Utrecht
    assert r["thin"] and not r["senior"] and r["priority"] == 0


# --- §16.8 H2H ------------------------------------------------------------------------------

STOP = {"club", "sport", "fc", "afc", "united"}


def test_h2h_shared_token_orientation():
    home, away = "Galatasaray Istanbul", "Kasimpasa Istanbul"
    assert mt.h2h_orient("Galatasaray", "Kasimpasa", home, away, STOP) == 1
    assert mt.h2h_orient("Kasimpasa", "Galatasaray", home, away, STOP) == -1
    assert mt.h2h_orient("Galatasaray Istanbul", "Kasimpasa Istanbul", home, away, STOP) == 1  # exact names
    assert mt.h2h_orient("Kasimpasa Istanbul", "Galatasaray Istanbul", home, away, STOP) == -1
    assert mt.h2h_orient("Besiktas", "Fenerbahce", home, away, STOP) == 0
    # the 2026-10-09 rule skipped these meetings: the shared token matches both teams
    assert mt.same_team("Galatasaray Istanbul", away, STOP)


def _h2h_event(home, away, meetings):
    return {"home": home, "away": away, "stats": {"h2h": {"matches": [
        {"uts": 1.7e9 + i * 1e6, "home_team": h, "away_team": a, "home_goals": hg, "away_goals": ag}
        for i, (h, a, hg, ag) in enumerate(meetings)]}}}


def test_h2h_family_with_fix(P):
    """Meeting rows that carry the shared token: the 2026-10-09 rule skips them, §16.8 keeps them."""
    ev = _h2h_event("Galatasaray Istanbul", "Kasimpasa Istanbul",
                    [("Galatasaray Istanbul", "Kasimpasa Istanbul", 3, 1), ("Kasimpasa Istanbul", "Galatasaray Istanbul", 0, 2),
                     ("Galatasaray", "Kasimpasa Istanbul", 1, 1)])
    now = 1.7e9 + 1e7
    fixed, aux = mt.build_families(ev, 1.4, P, now, h2h_fix=True)
    assert aux["h2h_n"] == 3 and "H2H" in fixed
    k, (hh, ha) = P["families"]["h2h_shrink_k"], P["families"]["h2h_mu_hfa"]
    assert fixed["H2H"]["lh"] == pytest.approx(mt.shrink(6 / 3, 3, 1.4 * hh, k))  # 3 + 2 + 1 home-team goals
    assert fixed["H2H"]["la"] == pytest.approx(mt.shrink(2 / 3, 3, 1.4 * ha, k))
    old, aux_old = mt.build_families(ev, 1.4, P, now, h2h_fix=False)
    assert aux_old["h2h_n"] == 1 and "H2H" not in old  # only the row without "Istanbul" survived


def test_h2h_fix_on_1009(sidecar, P):
    """Offenbacher FC Kickers 1901 v FC 08 Homburg-Saar: rows read "Homburg-Saar v Offenbach"; the
    meeting is oriented through the away team's distinctive tokens (0 -> 10 meetings)."""
    from tools.oracle_verify.data import parse_iso
    now = parse_iso(NOW).timestamp()
    ev = next(e for e in sidecar["events"] if e["eventId"] == "sr:match:72809294")
    stop = set(P["labels"]["h2h_name_stopwords"])
    m = ev["stats"]["h2h"]["matches"][0]
    assert (m["home_team"], m["away_team"]) == ("Homburg-Saar", "Offenbach")
    assert mt.h2h_orient(m["home_team"], m["away_team"], ev["home"], ev["away"], stop) == -1
    assert mt.build_families(ev, 1.4, P, now, True)[1]["h2h_n"] == 10
    assert mt.build_families(ev, 1.4, P, now, False)[1]["h2h_n"] == 0


def test_h2h_auto_drop_from_state(P):
    prof = resolve_profile(P, "normative")
    n = P["h2h"]["skill_min_n"]
    assert "H2H" in mt.display_only_families(P, prof, {"h2h": {"brier_skill": -0.01, "n": n}})[0]
    assert "H2H" not in mt.display_only_families(P, prof, {"h2h": {"brier_skill": -0.01, "n": n - 1}})[0]
    assert "H2H" not in mt.display_only_families(P, prof, {"h2h": {"brier_skill": 0.02, "n": n}})[0]
    assert mt.display_only_families(P, prof, None)[0] == {"Context"}


# --- §16.9 learned state sha ----------------------------------------------------------------

def test_sha_mismatch_safety_only(norm_w1_output, sidecar, P_w1, norm_w1_derived, tmp_path):
    slate = copy.deepcopy(norm_w1_output)
    # The suite derives with no learned state (see conftest `_no_learned_method_state`):
    # `contract/method_state.json` is git-ignored and refit daily, so a sha here would
    # be a property of this box, not of the contract.
    assert slate["method_state_sha256"] is None
    st = tmp_path / "method_state.json"
    st.write_text(json.dumps({"version": 1, "h2h": {"brier_skill": 0.01, "n": 10}}), encoding="utf-8")
    v = checks.verify(slate, sidecar, P_w1, NOW, "normative", derived=norm_w1_derived, state_path=st)
    assert v["mode"] == "SAFETY_ONLY" and not v["all_checks_pass"]
    assert any(a.startswith("METHOD_STATE_MISMATCH") for a in v["alerts"])
    assert v["picks"] and all(o["verdict"] == "SAFETY_ONLY" and o["reasons"][0] == "METHOD_STATE_MISMATCH" for o in v["picks"])
    # the matching sha restores normal mode (method checks run)
    slate["method_state_sha256"] = hashlib.sha256(st.read_bytes()).hexdigest()
    v2 = checks.verify(slate, sidecar, P_w1, NOW, "normative", derived=norm_w1_derived, state_path=st)
    assert v2["mode"] == "NORMAL" and v2["all_checks_pass"]


def test_sha_stamped_wrong_without_state_file(norm_output, sidecar, P, norm_derived, tmp_path):
    slate = copy.deepcopy(norm_output)
    slate["method_state_sha256"] = "ab" * 32
    v = checks.verify(slate, sidecar, P, NOW, "normative", derived=norm_derived, state_path=tmp_path / "absent.json")
    assert v["mode"] == "SAFETY_ONLY"


# --- §16 checks ---------------------------------------------------------------------------------

def _pick_rec(slate, pred=lambda r: True):
    return next(r for r in slate["records"] if r.get("pick") and pred(r))


def test_check_ev_gate_drop(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    pk = _pick_rec(slate)["pick"]
    pk["p"] = pk["fair"]  # c = fair at a = b = 0.5 -> EV_gate = Shin fair x odds - 1 < 0 (book margin)
    pk["edge"] = 0.0
    for k in ("ev", "c", "ev_gate"):
        pk.pop(k, None)
    Q = copy.deepcopy(P_w1)
    Q["benter"]["ev_gate_picks"] = True  # §16.6 gate on
    Q["benter"]["ev_gate_source"] = "c"  # the c-gate (live "auto" reads p_vote until Benter is fitted)
    v = checks.verify(slate, sidecar, Q, NOW, "normative", derived=norm_w1_derived)
    o = next(x for x in v["picks"] if x["eventId"] == _pick_rec(slate)["eventId"])
    assert o["verdict"] == "DROP" and any(x.startswith("EV_GATE(") for x in o["reasons"])
    # §19.3 (gate off): arithmetic only, no EV_GATE drop. §23.10 D3 turned it on in the params.
    Q["benter"]["ev_gate_picks"] = False
    v = checks.verify(slate, sidecar, Q, NOW, "normative", derived=norm_w1_derived)
    o = next(x for x in v["picks"] if x["eventId"] == _pick_rec(slate)["eventId"])
    assert not any(x.startswith("EV_GATE(") for x in o["reasons"])


def test_check_ev_gate_arith(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    rec = _pick_rec(slate)
    rec["pick"]["ev_gate"] += 0.01
    v = checks.verify(slate, sidecar, P_w1, NOW, "normative", derived=norm_w1_derived)
    o = next(x for x in v["picks"] if x["eventId"] == rec["eventId"])
    assert any(x.startswith("EV_GATE_ARITH") for x in o["reasons"])


def test_check_shin_fair_recomputed(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    rec = _pick_rec(slate, lambda r: abs(r["pick"]["fair"] - r["pick"]["fair_prop"]) > 1e-4)
    rec["pick"]["fair"] = rec["pick"]["fair_prop"]  # a proportional fair is no longer the method's fair
    rec["pick"]["edge"] = rec["pick"]["p"] - rec["pick"]["fair"]
    v = checks.verify(slate, sidecar, P_w1, NOW, "normative", derived=norm_w1_derived)
    o = next(x for x in v["picks"] if x["eventId"] == rec["eventId"])
    assert o["verdict"] == "DROP" and any(x.startswith("FAIR_MISMATCH") for x in o["reasons"])


def test_check_group_tier_consistency(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    rec = _pick_rec(slate, lambda r: r["pick"]["tier"] == "STRONG" and "Recent5" in r["pick"]["green"])
    pk = rec["pick"]
    pk["green"] = [g for g in pk["green"] if g not in ("Recent5", "H2H", "xG(real)")]  # leaves <= 1 green group
    v = checks.verify(slate, sidecar, P_w1, NOW, "normative", derived=norm_w1_derived)
    o = next(x for x in v["picks"] if x["eventId"] == rec["eventId"])
    assert o["verdict"] == "DROP"
    assert any(x.startswith("TIER_GROUPS(STRONG") for x in o["reasons"])
    assert any(x.startswith("GROUP_RECOMPUTE(green_groups") for x in o["reasons"])


def test_reference_profile_has_no_v16_fields(ref_derived):
    assert ref_derived["recalibration"] is None and ref_derived["benter"] is None and ref_derived["devig"] == "proportional"
    assert ref_derived["display_only_families"] == []
    c = next(c for r in ref_derived["fixtures"] for c in (r.get("cands") or []))
    assert "ev_gate" not in c and "groups" not in c

