"""[2026-10-12] METHOD_VERSION 2026-10-12.2 §18/§19, re-based on 2026-10-15.1 (spec §23, plan §12.1).

What this file still locks: the §19 selection-bias corrections that are live in the seven-slip method
(identity votes, EV gate off for picks, strength-gap kappa, pick gates on p_vote), the reference profile
being untouched, and the seven slips' shared rules / meta / completeness / self-audit.

Retired with 2026-10-15.1 and therefore deleted from this file (plan §1C, §12.1): the eleven/twelve slips
(ELITE, GOALS_RICH, OVER15, AH, INSURANCE, MORNING, EVENING, LONGSHOTS, RANDOM, GOALS_FAV, DC12, BHU15_NO
slips), the DC12 draw screen C1-C9 and the "Draw" evidence group, the per-type cap and its exemptions, the
goal-rich Over odds floor, K_m lowest-odds and K_f market-chance keys. The new slips' own rules
(Elite filters, kickoff windows, BTTS / Goals / Corners membership, no padding) are covered in
test_method_amendments_23.py.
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
from . import directive_slips as DS
from . import selection_score as SS
from . import slate_calibration as SC
from .directive import METHOD_PARAMS, METHOD_VERSION

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
NOW = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)
EARLY = datetime(2026, 10, 9, 8, 0, tzinfo=timezone.utc)       # MORNING_KO needs fixtures still to play
DATE = "2026-10-09"
SL7, G, CAPS = METHOD_PARAMS["slips"], METHOD_PARAMS["gates"], METHOD_PARAMS["caps"]
REF = METHOD_PARAMS["reference_profile"]
SEVEN_KEYS = ("ELITE_BANKERS", "TOP39", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER", "MORNING_KO", "EVENING_KO",
              "HALVES", "DEFENCE", "RESULTS", "SPECIALS", "XG_BACKED")


def _events():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


@pytest.fixture(scope="module")
def events():
    """The frozen slate, parsed once for the whole module.

    WHY A FIXTURE NOW: this file runs the frozen 10-09 slate four times (normative at NOW,
    normative with the D3 switch off, normative at EARLY, and the reference profile) and
    used to re-read + re-parse the 30 MB gzip for every one of them plus four more times
    inside individual tests. The parse is pure — nothing mutates the returned list — so
    module scope is safe and the file drops the redundant reads. The four `run_method`
    calls are inherent: each one is a different configuration, and the point of the file is
    that they agree.
    """
    return _events()


@pytest.fixture(scope="module")
def run(events):
    return D.run_method(events, NOW, profile="normative", method_state=None, date=DATE)


@pytest.fixture(scope="module")
def run_noev(events):
    """§23.10 (2026-10-15.2, D3): with the EV-on-c pick gate the frozen 10-09 slate ships
    no leg (every eligible leg has EV_gate < 0 under the interim shrink), so the slip /
    audit mechanics below run with the D3 switch off."""
    D._BENTER["ev_gate_picks"] = False
    try:
        return D.run_method(events, NOW, profile="normative", method_state=None, date=DATE)
    finally:
        D._BENTER["ev_gate_picks"] = True


@pytest.fixture(scope="module")
def early_run(events):
    return D.run_method(events, EARLY, profile="normative", method_state=None, date=DATE)


@pytest.fixture(scope="module")
def ref_run(events):
    return D.run_method(events, NOW, profile="reference")


def _cand(res, leg):
    rec = next(r for r in res["records"] if r["eventId"] == leg["eventId"])
    return rec, next(c for c in rec["candidates"] if c["type_key"] == leg["type_key"])


# ── versions / params / reference ────────────────────────────────────────────
def test_version_and_params():
    assert METHOD_VERSION == METHOD_PARAMS["METHOD_VERSION"] == "2026-10-19.3"
    assert DS.KINDS == SEVEN_KEYS == tuple(SL7["kinds"])
    assert CAPS["max_picks"] == 39 and all(v <= 39 for v in SL7["max_legs"].values())
    assert "low_odds_floor" not in SL7 and "dc12" not in METHOD_PARAMS      # retired keys stay deleted
    for k in ("eleven_slips", "dc12", "identity_votes", "strength_gap", "odds_floor_goalrich_over",
              "km_lowest_odds", "kf_market_chance"):
        assert REF[k] is False, k
    assert REF["ev_gate_picks"] is True and METHOD_PARAMS["benter"]["ev_gate_picks"] is True   # §23.10 D3
    # the pre-2026-10-15 slip settings survive only at reference_profile.*
    assert REF["slips"]["twelve"] is True and REF["odds_min"] == 1.25 and REF["odds_max"] == 3.2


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
            assert REF["odds_min"] <= c["odds"] <= REF["odds_max"]


# ── the seven slips: keys, meta, shared rules, completeness, audit ───────────
def test_seven_keys_and_meta(run):
    assert set(run["slips"]) == set(DS.KINDS) and not set(run["slips"]) & {"ELITE", "DC12", "CORNERS", "BHU15_NO"}
    assert run["method"]["seven"] is True and run["method"]["eleven_slips"] is False
    assert [x["eventId"] for x in run["board"]] == [x["eventId"] for x in run["slips"]["TOP39"]]   # board == TOP39
    for kind, legs in run["slips"].items():
        m = run["slips_meta"][kind]
        assert m["max_legs"] == SL7["max_legs"][kind] and m["legs"] == m["n_legs"] == len(legs)
        assert m["label"] == SL7["labels"][kind]
        # D3: the four themed slips are unbooked until promoted.
        assert m["book_by_default"] is bool(SL7.get("booked", {}).get(kind, True))
        assert m["description"] == DS.DESCRIPTIONS[kind]
        if not legs:
            assert m["fair_joint"] is m["p_joint"] is m["total_odds"] is None
            continue
        assert m["fair_joint"] == pytest.approx(math.prod(x["fair"] for x in legs), rel=1e-12)
        # §23.14 WS10 / 2026-10-21 mode flip: the joint chance is on p_sel while
        # selection is two_objective (slips_meta mirrors selection_score.mode()).
        want_p = (math.prod(x.get("p_sel", x["p"]) for x in legs) if SS.two_objective()
                  else math.prod(x["p"] for x in legs))
        assert m["p_joint"] == pytest.approx(want_p, rel=1e-12)
        assert m["total_odds"] == pytest.approx(math.prod(x["odds"] for x in legs), rel=1e-12)


def _check_shared(res, kind, legs):
    assert len(legs) <= SL7["max_legs"][kind]
    assert len({x["eventId"] for x in legs}) == len(legs)                 # one leg per fixture per slip
    for leg in legs:
        rec, c = _cand(res, leg)
        # 2026-10-15.1: no odds window anywhere (plan A2) and no per-type cap (B3) - only the safety rules remain
        assert not c["restricted"] and c["selectable"] and not c.get("ah_blocked")
        assert abs(c["p_vote"] - c["fair"]) <= G["veto_abs_gap"]
        assert leg["g"] == pytest.approx(c["p_vote"] - c["fair"], abs=1e-15)
        assert c["slips"].count(kind) == 1                                # membership stamped on the candidate


def test_every_slip_shared_rules(run, early_run):
    for res in (run, early_run):
        for kind, legs in res["slips"].items():
            _check_shared(res, kind, legs)


def test_slips_are_complete_and_ranked(run, early_run):
    """Each slip holds, in rank order, the best qualifying candidate of every qualifying fixture (never
    padded, short slips are valid)."""
    for res in (run, early_run):
        built = DS.build_seven(res["records"], DATE)
        for kind in DS.KINDS:
            want = built[kind]
            assert [(x["eventId"], x["type_key"]) for x in res["slips"][kind]] == \
                   [(x["eventId"], x["type_key"]) for x in want]
            keys = [DS.rank_key(kind, _cand(res, leg)[1], _cand(res, leg)[0], DATE) for leg in res["slips"][kind]]
            assert keys == sorted(keys)
        used: dict = {}
        for kind, legs in res["slips"].items():
            if SS.is_cap_exempt(kind):
                continue
            for leg in legs:
                used[leg["eventId"]] = used.get(leg["eventId"], 0) + 1
        assert max(used.values() or [0]) <= SL7["max_slips_per_fixture"]


def test_audit_seven_slips(run_noev, events):
    run = run_noev                                             # §23.10 (D3): see the fixture
    res = copy.deepcopy(run)
    aud = DA.audit_method(res, events, "normative")
    assert not [t for t in aud["slipTrims"] if t["check"] == "LEG"]
    assert res["slips"] == run["slips"]
    kind = next(k for k, v in res["slips"].items() if len(v) > 3)
    res["slips"][kind][1] = dict(res["slips"][kind][1], odds=res["slips"][kind][1]["odds"] + 0.1)
    res["slips"][kind].append(dict(res["slips"][kind][0]))                    # duplicate fixture
    aud = DA.audit_method(res, events, "normative")
    checks = {(t["slip"], t["check"]) for t in aud["slipTrims"]}
    assert (kind, "LEG") in checks and (kind, "CAP") in checks
    assert res["board"] == res["slips"]["TOP39"]                              # E5: board == TOP39 after trimming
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


# ── §19.2 helper: a vote-ready candidate dict (K_m lowest-odds / K_f keys are retired, plan A3) ──
def _km(**kw):
    base = dict(groups={"A": "green", "B": "green", "C": "green"}, green_groups=["A", "B", "C"],
                opposing_groups=[], group_share=1.0, green=[], opposing=[], applicable=[], share=0.0,
                goal_pref=0, odds=1.8, edge_vote=0.05, p_vote=0.6, edge=0.04, p=0.58, fair=0.55)
    base.update(kw)
    return base


# ── §19.3 EV gate switch; §23.10 (2026-10-15.2, D3): ON for picks ───────────
def test_ev_gate_on_for_picks(run, run_noev):
    c = _km(c=0.5, ev_gate=-0.05, ev_gate_applies=False)
    assert D.is_strong(c) and "EV" not in D.why_rejected(dict(c, edge=0.0))
    assert not D.is_strong(dict(c, ev_gate_applies=True))
    assert "EV" in D.why_rejected(dict(c, ev_gate_applies=True))
    assert "EV_NEGATIVE" not in run["census"]["closest_headline"]
    for r in run["records"]:
        for x in r["candidates"]:
            assert x["ev_gate_applies"] is True and x["c"] is not None and x["ev_gate"] is not None
        if r["pick"]:                                          # §23.10 (D3 amended): auto = p_vote source
            assert r["pick"]["ev_pick"] >= G["ev_min"] and r["pick"]["ev_gate_source"] == "p_vote"
    # the switch off (diagnostic) leaves c / EV_gate computed but no pick test
    for r in run_noev["records"]:
        for x in r["candidates"]:
            assert x["ev_gate_applies"] is False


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


# ── §19.7 pick edge and p floor on p_vote ────────────────────────────────────
def test_pick_gates_on_p_vote(run_noev, events):
    run = run_noev                                             # §23.10 (D3): see the fixture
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
    aud = DA.audit_method(res, events, "normative")
    assert aud["checked"] == len(picks) and aud["failed"] == []
    rec = next(r for r in res["records"] if r["pick"])
    from . import market_scorer as MS
    ev = next(e for e in events if str(e["eventId"]) == rec["eventId"])
    rows = {r["id"]: r for r in MS.universe(ev, reference=False, slip_rows=True)}
    pk = rec["pick"]
    assert DA.check_pick(pk, ev, rows, "shin", res["benter"], restricted=False) == []
    assert "EDGE" in DA.check_pick(dict(pk, edge_val=pk["edge_val"] + 0.01), ev, rows, "shin",
                                   res["benter"], restricted=False)
