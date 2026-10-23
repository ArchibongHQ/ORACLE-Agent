"""Check-level tests for the verifier (spec §11.2–§11.4, D20e)."""

from __future__ import annotations

import copy
import subprocess
import sys

import pytest

from tools.oracle_verify import checks
from tools.oracle_verify.conftest import NOW, SIDECAR
from tools.oracle_verify.data import REPO_ROOT, market_index


def _v(slate, sidecar, P, derived, profile="reference", now=NOW):
    return checks.verify(slate, sidecar, P, now, profile, derived=derived)


def _verdict(v, eid):
    return [p for p in v["picks"] if p["eventId"] == eid]


def _event(sidecar, eid):
    return next(e for e in sidecar["events"] if e["eventId"] == eid)


# --- §19.6 rank order: an ORDER difference, not a PICK difference ------------

def test_rank_order_ignores_a_pick_difference_and_names_it():
    """[2026-10-23 owner ruling] The check compares the legs both sides AGREE on.

    The engine refuses a market the contract cannot name (R8) and an Under leg
    other than Under 3.5/4.5 (R9) before it picks, so on those fixtures it takes
    its next eligible market while the verifier's own selection keeps the refused
    one. Comparing positions across different bets produced a 0.974 share on the
    2026-10-18 replay on a card where the two orders were identical on the 31
    fixtures both priced the same way. A pick difference is the pick-level
    checks' business; here it must be SET ASIDE AND NAMED.
    """
    slate = {"records": [
        {"eventId": "e1", "pick": {"market_id": "ou_o25", "rank": {"position": 1}}},
        # e2: the engine shipped the corner Over; the verifier wanted ou_u3.
        {"eventId": "e2", "pick": {"market_id": "cor_t_o95", "rank": {"position": 2}}},
        {"eventId": "e3", "pick": {"market_id": "ou_o15", "rank": {"position": 3}}},
    ]}
    d = {"ranked": [
        {"eventId": "e1", "pick": {"market_id": "ou_o25"}},
        {"eventId": "e2", "pick": {"market_id": "ou_u3"}},
        {"eventId": "e3", "pick": {"market_id": "ou_o15"}},
    ]}
    notes: list = []
    assert checks.rank_order_check(slate, d, 0.25, notes) == []
    assert not any(n.startswith("RANK_ORDER") for n in notes)      # no order dispute
    scope = [n for n in notes if n.startswith("RANK_SCOPE")]
    assert scope and "1 of 3" in scope[0] and "different market" in scope[0]


def test_rank_order_still_fails_a_real_reordering_of_the_same_legs():
    """The narrowing must not swallow a genuine order disagreement."""
    slate = {"records": [
        {"eventId": "e1", "pick": {"market_id": "ou_o25", "rank": {"position": 1}}},
        {"eventId": "e2", "pick": {"market_id": "ou_o15", "rank": {"position": 2}}},
        {"eventId": "e3", "pick": {"market_id": "ou_o35", "rank": {"position": 3}}},
        {"eventId": "e4", "pick": {"market_id": "ou_o45", "rank": {"position": 4}}},
        {"eventId": "e5", "pick": {"market_id": "ou_o55", "rank": {"position": 5}}},
    ]}
    d = {"ranked": [
        {"eventId": "e5", "pick": {"market_id": "ou_o55"}},
        {"eventId": "e4", "pick": {"market_id": "ou_o45"}},
        {"eventId": "e3", "pick": {"market_id": "ou_o35"}},
        {"eventId": "e2", "pick": {"market_id": "ou_o15"}},
        {"eventId": "e1", "pick": {"market_id": "ou_o25"}},
    ]}
    out = checks.rank_order_check(slate, d, 0.25, [])
    assert out and out[0].startswith("RANK_ORDER(K_f order differs at position 1")


# --- happy paths --------------------------------------------------------------

def test_myindep_slate_all_checks_pass(ref_slate, sidecar, P, ref_derived):
    v = _v(ref_slate, sidecar, P, ref_derived)
    assert v["summary"] == {"total": 75, "PASS": 75, "DROP": 0, "SAFETY_ONLY": 0}, v["picks"][:3]
    assert v["all_checks_pass"] and v["mode"] == "NORMAL" and v["alerts"] == []
    assert v["disagreement"]["share"] == 0.0


def test_normative_self_slate_all_checks_pass(norm_output, sidecar, P, norm_derived):
    """The verifier's own §12 normative output (records + slips) verifies clean."""
    v = _v(norm_output, sidecar, P, norm_derived, profile="normative")
    assert v["all_checks_pass"], [p for p in v["picks"] if p["verdict"] != "PASS"][:5]
    assert v["summary"]["PASS"] == len(norm_output["picks"])


def test_cli_verify_prints_all_checks_pass(tmp_path, ref_slate):
    import json
    s = tmp_path / "slate.json"
    s.write_text(json.dumps(ref_slate), encoding="utf-8")
    out = tmp_path / "verdict.json"
    r = subprocess.run([sys.executable, "-m", "tools.oracle_verify", "--slate", str(s), "--sidecar", str(SIDECAR),
                        "--now", NOW, "--profile", "reference", "--out", str(out)],
                       cwd=REPO_ROOT, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr
    assert "ALL CHECKS PASS" in r.stdout
    assert json.loads(out.read_text(encoding="utf-8"))["summary"]["PASS"] == 75


# --- §11.2 safety ---------------------------------------------------------------

def test_tampered_odds_dropped(ref_slate, sidecar, P, ref_derived):
    p = ref_slate["picks"][0]
    p["odds"] = round(p["odds"] + 0.05, 2)
    v = _v(ref_slate, sidecar, P, ref_derived)
    (o,) = _verdict(v, p["eventId"])
    assert o["verdict"] == "DROP" and any(r.startswith("ODDS_NOT_VERBATIM") for r in o["reasons"])
    assert not v["all_checks_pass"] and any(a.startswith("SAFETY_DROP") for a in v["alerts"])
    assert v["summary"]["PASS"] == 74


def test_verifier_reasons_never_render_python_none(ref_slate, sidecar, P, ref_derived):
    """[2026-10-21] A DROP reason is rendered on the card, and the card's
    noPlaceholders QC fails the whole artifact on the word "None". A pick whose
    market is absent from the sidecar used to DROP with
    "ODDS_NOT_VERBATIM(slate 2.2 vs sidecar None)" — six such rows withheld the
    2026-10-21 re-analysed board. The reason must state the absence in words."""
    slate = copy.deepcopy(ref_slate)
    for q in slate["picks"]:
        q["market_name"] = "Junk Market"
        q["specifier"] = "total=99.5"
        q["selection_desc"] = "Over 99.5"
        if isinstance(q.get("book_as"), dict):
            q["book_as"]["market_name"] = "Junk Market"
            q["book_as"]["specifier"] = "total=99.5"
            q["book_as"]["selection_desc"] = "Over 99.5"
    v = _v(slate, sidecar, P, ref_derived)
    text = " ".join(r for o in v["picks"] for r in o["reasons"])
    assert "None" not in text, text[:400]
    assert "absent" in text  # at least one missing-price DROP names the absence


def test_restricted_market_dropped(ref_slate, sidecar, P, ref_derived):
    for p in ref_slate["picks"]:
        mk = market_index(_event(sidecar, p["eventId"]))
        u = (mk.get(("Over/Under", "total=2.5")) or {}).get("Under 2.5")
        if u:
            break
    p.update(cat="Over/Under", side="Under 2.5", type_key="Over/Under Under 2.5", odds=u)
    v = _v(ref_slate, sidecar, P, ref_derived)
    (o,) = _verdict(v, p["eventId"])
    assert o["verdict"] == "DROP" and "RESTRICTED_MARKET" in o["reasons"]


@pytest.mark.parametrize("cat,side", [("GG/NG", "No"), ("Home Team Or Over", "Home or Over 2.5 - No"),
                                      ("Home O/U", "Under 1.5")])
def test_restricted_labels_detected(P, cat, side):
    from tools.oracle_verify import method as mt
    assert mt.is_restricted(cat, side, P)


def test_duplicate_fixture_dropped(ref_slate, sidecar, P, ref_derived):
    ref_slate["picks"].append(copy.deepcopy(ref_slate["picks"][3]))
    v = _v(ref_slate, sidecar, P, ref_derived)
    dup = _verdict(v, ref_slate["picks"][3]["eventId"])
    assert len(dup) == 2 and all(o["verdict"] == "DROP" and "DUPLICATE_FIXTURE" in o["reasons"] for o in dup)


def test_edge_arithmetic_and_flags_recomputed(ref_slate, sidecar, P, ref_derived):
    a, b = ref_slate["picks"][1], ref_slate["picks"][2]
    a["edge"] += 0.01
    extra = [n for n in b["applicable"] if n not in b["green"]]
    b["green"] = b["green"] + extra[:1] if extra else b["green"][:-1]
    v = _v(ref_slate, sidecar, P, ref_derived)
    assert any(r.startswith("EDGE_ARITH") for r in _verdict(v, a["eventId"])[0]["reasons"])
    assert any(r.startswith("GREEN_RECOMPUTE") for r in _verdict(v, b["eventId"])[0]["reasons"])


def test_kickoff_too_close_dropped(ref_slate, sidecar, P, ref_derived):
    p = ref_slate["picks"][0]
    ko = _event(sidecar, p["eventId"])["kickoff_utc"]
    from datetime import timedelta
    from tools.oracle_verify.data import parse_iso
    now = (parse_iso(ko) - timedelta(minutes=P["kickoff"]["analysis_min_minutes"])).strftime("%Y-%m-%dT%H:%M:%SZ")
    v = _v(ref_slate, sidecar, P, ref_derived, now=now)
    assert "KICKOFF_TOO_CLOSE" in _verdict(v, p["eventId"])[0]["reasons"]


def _ah_ref_pick(ref_slate, ref_derived):
    """An Asian Handicap pick in the REFERENCE profile (the live seven profile has no AH, §1B B1 / §23.3;
    the AH sign proofs live on in the frozen 2026-10-09 reference rows, `reference_profile.ah_rungs`).
    The reference slate carries no AH pick, so one is built from a selectable AH candidate on a fixture
    that is on the slate. Returns (slate, pick, home-handicap key)."""
    slate = copy.deepcopy(ref_slate)
    picks = {p["eventId"]: p for p in slate["picks"]}
    for r in ref_derived["fixtures"]:
        if r["eventId"] not in picks:
            continue
        for c in r.get("cands") or []:
            key = float(c["market_id"].rsplit("_", 1)[1]) if c["cat"] == "Asian Handicap" else 0.0
            if c["cat"] == "Asian Handicap" and c["selectable"] and key:
                p = picks[r["eventId"]]
                p.update(cat=c["cat"], side=c["side"], type_key=c["type_key"], odds=c["odds"], fair=c["fair"],
                         p=c["p"], push=c["push"], edge=c["edge"], green=c["green"], opposing=c["opposing"],
                         applicable=c["applicable"], per_family={n: {"p_debiased": x} for n, x in c["p_hat"].items()})
                return slate, p, key
    raise AssertionError("no AH candidate on the reference slate")


def test_ah_sign_flipped_label_dropped(ref_slate, sidecar, P, ref_derived):
    slate, p, key = _ah_ref_pick(ref_slate, ref_derived)
    # Flip the rung the pick claims (its own ladder price triple).
    p["market_name"], p["selection_desc"] = "ahLadder", p["side"].split(" ")[0].lower()
    p["specifier"] = "%g" % -key
    v = _v(slate, sidecar, P, ref_derived)
    (o,) = _verdict(v, p["eventId"])
    assert o["verdict"] == "DROP" and any(r.startswith("AH_SIGN") for r in o["reasons"])


def test_ah_book_as_wrong_handicap_dropped(ref_slate, sidecar, P, ref_derived):
    """An engine-style pick whose SportyBet booking target sits on the wrong hcp line is dropped."""
    slate, p, key = _ah_ref_pick(ref_slate, ref_derived)
    p["book_as"] = {"market_name": "Handicap", "specifier": "hcp=%g" % -key, "selection_desc": p["side"],
                    "odds": p["odds"]}
    v = _v(slate, sidecar, P, ref_derived)
    (o,) = _verdict(v, p["eventId"])
    assert o["verdict"] == "DROP" and any(r.startswith("AH_SIGN(book_as") for r in o["reasons"])


def test_ah_ladder_swapped_fails_sign_proof(ref_slate, sidecar, P, ref_derived):
    """Swap home/away on the sidecar ladder: the §5.4 DNB anchor and monotonicity proofs fail."""
    slate, p, key = _ah_ref_pick(ref_slate, ref_derived)
    sc = copy.deepcopy(sidecar)
    ev = _event(sc, p["eventId"])
    for k, rung in ev["odds"]["ahLadder"].items():
        rung["home"], rung["away"] = rung["away"], rung["home"]
    assert checks.ah_sign_proof(_event(sidecar, p["eventId"]), P) == []
    v = _v(slate, sc, P, ref_derived)
    (o,) = _verdict(v, p["eventId"])
    assert o["verdict"] == "DROP"
    assert any(r.startswith("AH_MONOTONIC") for r in o["reasons"])
    assert any(r.startswith(("AH_DNB_ORDER", "AH_DNB_FAIR", "AH_LABEL_IDENTITY")) for r in o["reasons"])


def test_ah_sign_proof_holds_on_whole_sidecar(sidecar, P):
    """§5.4 on 10-09: 1168/1168 label identities, 123/123 DNB anchors, 812/812 monotone pairs."""
    fails = {e["eventId"]: checks.ah_sign_proof(e, P) for e in sidecar["events"]}
    assert {k: v for k, v in fails.items() if v} == {}


def test_slip_type_cap_and_limits(ref_slate, sidecar, P, ref_derived):
    """Reference five-slip limits and the per-type cap (frozen `reference_profile.slips` / `.type_cap`, §13.1).
    The seven live slips have their own limit tests in test_method_v23.py (no type cap, §1B B3)."""
    from tools.oracle_verify.data import resolve_profile
    RP = P["reference_profile"]
    bmax = RP["bankers"]["max_legs"]
    slate = copy.deepcopy(ref_slate)
    strong = [p["eventId"] for p in slate["picks"] if p["tier"] == "STRONG"]
    slate["slips"] = {"ACCA39": strong, "BANKERS": strong[: bmax + 1]}
    v = _v(slate, sidecar, P, ref_derived)
    over = _verdict(v, strong[bmax])[0]
    assert any(r.startswith("SLIP_OVER_LIMIT(BANKERS") for r in over["reasons"])
    # the per-type cap: 13 Double Chance legs (a capped, non-goal type) trim the 13th. The 10-09 replay itself
    # runs with type_caps off, so the cap primitive is exercised with the switch on over the reference copy.
    prof = dict(resolve_profile(P, "reference"), type_caps=True)
    picks = {f"g{i}": {"cat": "Double Chance", "side": "Home or Draw"} for i in range(13)}
    out = checks.slip_checks({"ACCA39": [f"g{i}" for i in range(13)]}, picks, P, prof)
    assert out == {"g12": [f"SLIP_TYPE_CAP(ACCA39: Double Chance| > {RP['type_cap']})"]}


def test_bound_market(norm_w1_output, sidecar, P_w1, norm_w1_derived):
    slate = copy.deepcopy(norm_w1_output)
    # binding expected = the allMarkets name / selection of book_as (§10.7(3), markets not in the observed list);
    # §19.2 changed which markets win, so any two such picks serve
    picks = [r for r in slate["records"] if r.get("pick") and r["pick"]["cat"] != "Asian Handicap"
             and r["pick"]["market_id"] not in checks._OBSERVED_BIND]
    good, bad = picks[0], picks[1]
    gb = good["pick"]["book_as"]
    slate["bookedLegs"] = [
        {"eventId": good["eventId"], "sportyMarket": gb["market_name"], "selectionLabel": gb["selection_desc"]},
        {"eventId": bad["eventId"], "sportyMarket": "1X2", "selectionLabel": bad["pick"]["side"]},
    ]
    v = _v(slate, sidecar, P_w1, norm_w1_derived, profile="normative")
    assert _verdict(v, good["eventId"])[0]["verdict"] == "PASS"
    o = _verdict(v, bad["eventId"])[0]
    assert o["verdict"] == "DROP" and any(r.startswith("WRONG_MARKET_BOUND") for r in o["reasons"])


def test_unknown_event_dropped(ref_slate, sidecar, P, ref_derived):
    ref_slate["picks"][0]["eventId"] = "sr:match:0"
    v = _v(ref_slate, sidecar, P, ref_derived)
    assert "UNKNOWN_EVENT" in _verdict(v, "sr:match:0")[0]["reasons"]


# --- §11.4 / D20e safeguards ------------------------------------------------------

def test_version_mismatch_safety_only(ref_slate, sidecar, P, ref_derived):
    ref_slate["METHOD_VERSION"] = "2026-01-01.0"
    ref_slate["picks"][0]["odds"] += 0.05
    v = _v(ref_slate, sidecar, P, None)  # no derive needed in safety-only mode
    assert v["mode"] == "SAFETY_ONLY" and not v["all_checks_pass"]
    assert any(a.startswith("VERSION_MISMATCH") for a in v["alerts"])
    assert v["summary"] == {"total": 75, "PASS": 0, "DROP": 1, "SAFETY_ONLY": 74}
    assert all(o["reasons"][0] == "VERSION_MISMATCH" for o in v["picks"] if o["verdict"] == "SAFETY_ONLY")


def test_missing_fields_safety_only(ref_slate, sidecar, P, ref_derived):
    del ref_slate["picks"][5]["per_family"]
    v = _v(ref_slate, sidecar, P, ref_derived)
    (o,) = _verdict(v, ref_slate["picks"][5]["eventId"])
    assert o["verdict"] == "SAFETY_ONLY" and o["reasons"][0].startswith("MISSING_FIELDS(per_family")


def test_single_disagreement_labelled_not_dropped(ref_slate, sidecar, P, ref_derived):
    """[2026-10-22 P1] An engine pick that is a valid STRONG market but not the
    method's best -> SAFETY_ONLY (labelled), never DROP. The old behaviour deleted
    it; measured cost 2026-10-21 was 6 of 31 picks, two of them cases where the
    verifier merely preferred a different MARKET for the same fixture."""
    picks = {p["eventId"]: p for p in ref_slate["picks"]}
    for r in ref_derived["fixtures"]:
        if r["eventId"] in picks and r.get("pick"):
            alt = [c for c in r["cands"] if c["strong"] and c["selectable"] and c["type_key"] != r["pick"]["type_key"]]
            if alt:
                c = alt[0]
                break
    p = picks[r["eventId"]]
    p.update(cat=c["cat"], side=c["side"], type_key=c["type_key"], odds=c["odds"], fair=c["fair"], p=c["p"],
             push=c["push"], edge=c["edge"], tier="STRONG", green=c["green"], opposing=c["opposing"],
             applicable=c["applicable"], per_family={n: {"p_debiased": x} for n, x in c["p_hat"].items()})
    v = _v(ref_slate, sidecar, P, ref_derived)
    (o,) = _verdict(v, p["eventId"])
    assert o["verdict"] == "SAFETY_ONLY" and o["reasons"][0].startswith("METHOD_DISAGREE(market")
    assert v["mode"] == "NORMAL"
    # [2026-10-22 P1] The pick stays on the board — labelled, never deleted.
    assert v["summary"]["PASS"] == 74
    assert v["summary"]["DROP"] == 0 and v["summary"]["SAFETY_ONLY"] == 1
    # [2026-10-22 owner audit] A disagreement below the contract threshold is a
    # labelled NOTE, not a warning: the card prints it and the banner stays green.
    assert any(a.startswith("METHOD_DISAGREEMENT") and "LABELLED" in a for a in v["notes"])
    assert not any(a.startswith("METHOD_DISAGREEMENT") for a in v["alerts"])
    assert not any(a.startswith("SAFETY_DROP") for a in v["alerts"])


def test_engine_mismatch_over_threshold(ref_slate, sidecar, P, ref_derived):
    ref_slate["picks"] = ref_slate["picks"][:45]  # 30 verifier-only picks: share 30/75 = 0.40 > 0.25
    v = _v(ref_slate, sidecar, P, ref_derived)
    assert v["mode"] == "ENGINE_MISMATCH" and v["disagreement"]["share"] == pytest.approx(0.4)
    assert v["summary"] == {"total": 45, "PASS": 0, "DROP": 0, "SAFETY_ONLY": 45}
    assert all(o["reasons"][0] == "ENGINE_MISMATCH" for o in v["picks"])
    assert any(a.startswith("ENGINE_MISMATCH") for a in v["alerts"]) and not v["all_checks_pass"]


def test_disagreement_under_threshold_is_not_mismatch(ref_slate, sidecar, P, ref_derived):
    ref_slate["picks"] = ref_slate["picks"][:70]  # 5 / 75 = 0.067
    v = _v(ref_slate, sidecar, P, ref_derived)
    assert v["mode"] == "NORMAL" and v["summary"]["PASS"] == 70
    assert len(v["disagreement"]["verifier_only_picks"]) == 5 and not v["all_checks_pass"]

# [2026-10-21 parity] A slate verified at a clock far from its own stamp must say so.
# On 2026-10-21 the 16:43 slate checked at the 11:24 board clock reported
# disagreement.share 0.983, of which 0.68 was this skew alone
# (.tmp/analysis/PARITY_2026-10-21.md section 2).


def test_clock_skew_alert_explains_an_artifact_mismatch():
    own = "2026-10-21T16:43:56.763000Z"
    alerts = checks.clock_skew_alert({"NOW": own}, checks.parse_iso("2026-10-21T11:24:37.978Z"))
    assert len(alerts) == 1, alerts
    assert alerts[0].startswith("CLOCK_MISMATCH("), alerts[0]
    assert "-319 min" in alerts[0], alerts[0]
    # Inside the window, absent, or unparseable: no noise.
    assert checks.clock_skew_alert({"NOW": own}, checks.parse_iso("2026-10-21T17:05:00Z")) == []
    assert checks.clock_skew_alert({}, checks.parse_iso("2026-10-21T11:24:37.978Z")) == []
    assert checks.clock_skew_alert({"NOW": "not-a-date"}, checks.parse_iso(own)) == []


def test_verify_carries_the_clock_alert_but_no_extra_verdict(P):
    """The alert is advisory: it never changes a pick's verdict."""
    slate = {"NOW": "2026-10-21T16:43:56.763000Z", "records": [], "slips": {}}
    sidecar = {"events": []}
    far = checks.verify(slate, sidecar, P, "2026-10-21T11:24:37.978Z", "reference")
    near = checks.verify(slate, sidecar, P, "2026-10-21T16:45:00Z", "reference")
    assert any(a.startswith("CLOCK_MISMATCH(") for a in far["alerts"]), far["alerts"]
    assert not any(a.startswith("CLOCK_MISMATCH(") for a in near["alerts"]), near["alerts"]
    assert far["summary"] == near["summary"], (far["summary"], near["summary"])


# --- WP-2 (2026-10-22): a preference is never a delete -------------------------
#
# The delivered 2026-10-22 board dropped three slip legs and none of them carried
# a safety reason: `TIER_GROUPS(CORNERS tier 'SUPPORTED' != 'STRONG')` -- a
# hard-coded §20 slip-rule literal (checks20.py:82-83) applied to every corner leg
# of every kind (checks7.py:159) -- removed two CORNERS_OVER legs and one
# XG_BACKED leg. The shipped CORNERS_OVER code H1N7D0 was 1 leg at 1.18 where the
# plan was 3 legs at 2.174976. See `.tmp/audit/a6-verifier.md` §1.3, §4, §5.

def _corner_kind_leg(slate, d, kind="CORNERS_OVER"):
    """One corner line both sides agree on, returned as (slate leg, verifier leg).

    Chosen from the intersection so a test exercises ONE rule and never a
    slate-vs-derive disagreement, and mutated on both sides. No fixture id is
    hard-coded: the 10-09 derive legitimately differs with and without learned
    method state.
    """
    ours = {(x["eventId"], x["type_key"]) for x in d["slips"][kind]}
    s_leg = next(x for x in slate["slips"][kind] if (x["eventId"], x["type_key"]) in ours)
    d_leg = next(x for x in d["slips"][kind]
                 if (x["eventId"], x["type_key"]) == (s_leg["eventId"], s_leg["type_key"]))
    return s_leg, d_leg


def _slip_leg(v, slip, event_id, index=None):
    legs = [x for x in v["slip_legs"] if x["slip"] == slip and x["eventId"] == event_id]
    return legs[-1] if index == -1 else legs[0]


def test_supported_corner_leg_is_not_dropped_from_corners_over(norm_output, sidecar, P, norm_derived):
    """A SUPPORTED corner leg on CORNERS_OVER ships: a tier bar is not a safety test."""
    slate, d = copy.deepcopy(norm_output), copy.deepcopy(norm_derived)
    s_leg, d_leg = _corner_kind_leg(slate, d)
    s_leg["tier"] = d_leg["tier"] = "SUPPORTED"
    v = checks.verify(slate, sidecar, P, NOW, "normative", derived=d)
    leg = _slip_leg(v, "CORNERS_OVER", s_leg["eventId"])
    assert leg["verdict"] == "PASS", leg["reasons"]
    assert v["slip_legs_summary"]["DROP"] == 0, [x for x in v["slip_legs"] if x["verdict"] == "DROP"]
    assert not any(a.startswith("SLIP_LEG_DROP") for a in v["alerts"]), v["alerts"]

    # ... and the §20 tier bar stays scoped to the §20 slip even when the owner
    # writes the policy: `corners.slip.require_tier` is the only source (no
    # literal), it is absent today (so inert), and a CORNERS_OVER leg is not
    # judged by a CORNERS-slip rule.
    Q = copy.deepcopy(P)
    assert "require_tier" not in Q["corners"]["slip"]
    Q["corners"]["slip"]["require_tier"] = "STRONG"
    v2 = checks.verify(slate, sidecar, Q, NOW, "normative", derived=d)
    assert _slip_leg(v2, "CORNERS_OVER", s_leg["eventId"])["verdict"] == "PASS"


def test_display_only_leg_never_raises_slip_leg_drop(norm_output, sidecar, P, norm_derived):
    """XG_BACKED is drawn and never booked: a would-be delete ships as a label."""
    slate = copy.deepcopy(norm_output)
    legs = slate["slips"]["XG_BACKED"]
    legs.append(copy.deepcopy(legs[0]))  # same fixture twice = a real structural reason
    v = checks.verify(slate, sidecar, P, NOW, "normative", derived=norm_derived)
    dup = _slip_leg(v, "XG_BACKED", legs[0]["eventId"], index=-1)
    assert any(r.startswith("SLIP_DUPLICATE_FIXTURE") for r in dup["reasons"]), dup["reasons"]
    assert dup["verdict"] == "SAFETY_ONLY", dup
    assert [x for x in v["slip_legs"] if x["verdict"] == "DROP"] == []
    assert not any(a.startswith("SLIP_LEG_DROP") for a in v["alerts"]), v["alerts"]


def test_slip_leg_safety_reason_still_drops(norm_output, sidecar, P, norm_derived):
    """The delete side is load-bearing: a proven-unsafe leg still leaves the code."""
    for reason in ("SLIP_LEG_MISMATCH(TOP39.odds: slate 9.99 vs verifier 2.73)",
                   "ODDS_NOT_VERBATIM(leg 9.99 vs sidecar 2.73)",
                   "RESTRICTED_MARKET"):
        assert checks.leg_reason_class(reason) == "safety", reason
        assert checks._leg_verdict([reason], "TOP39", "NORMAL") == "DROP", reason

    # End to end on a leg both sides agree on: a value mismatch deletes the leg
    # and the alert names it, in a sentence rather than a list repr.
    slate = copy.deepcopy(norm_output)
    bad = next(x for x in slate["slips"]["TOP39"] if x["type_key"] == "1X2 Away")
    bad["fair"] = 0.5
    v = checks.verify(slate, sidecar, P, NOW, "normative", derived=norm_derived)
    leg = _slip_leg(v, "TOP39", bad["eventId"])
    assert leg["verdict"] == "DROP" and any(r.startswith("SLIP_LEG_MISMATCH") for r in leg["reasons"]), leg
    alerts = [a for a in v["alerts"] if a.startswith("SLIP_LEG_DROP")]
    assert alerts and bad["eventId"] in alerts[0] and "TOP39" in alerts[0], v["alerts"]
    assert "1X2 Away" in alerts[0] and "[(" not in alerts[0], alerts[0]


def test_every_leg_reason_is_classified_once():
    """Table-driven: a new leg reason cannot silently default to DROP.

    Every reason family the three producers can build must sit in exactly one of
    `LEG_SAFETY_REASONS` / `LEG_PREFERENCE_REASONS` (or be named in
    `_LEG_REASON_OVERRIDES`), so the delete/label boundary is a policy rather
    than the tuple of five prefixes that used to live at the call site.
    """
    import inspect
    import re

    from tools.oracle_verify import checks7, checks20

    sources = [inspect.getsource(checks20.leg_structural), inspect.getsource(checks7._kind_market),
               inspect.getsource(checks7._leg_gates)]
    tags = set()
    for src in sources:
        tags |= set(re.findall(r"\b([A-Z][A-Z0-9_]{3,})\s*\(", src))   # TAGGED(reason ...)
        tags |= set(re.findall(r'"([A-Z][A-Z0-9_]{3,})"', src))        # bare "REASON"
    # Strings in these functions that are not reasons: slip kinds, analyst
    # actions, and tier VALUES compared against (`tier == "STRONG"`).
    tags -= {"BTTS_GG", "CORNERS_OVER", "DEFENCE", "ELITE_BANKERS", "EVENING_KO", "GOALS_ONLY",
             "HALVES", "MORNING_KO", "RESULTS", "SPECIALS", "TOP39", "XG_BACKED",
             "DOWNGRADE", "KEEP", "VETO", "STRONG", "SUPPORTED", "Home", "Away"}
    assert tags, sources

    for tag in sorted(tags):
        classes = [c for c, names in (("safety", checks.LEG_SAFETY_REASONS),
                                      ("preference", checks.LEG_PREFERENCE_REASONS)) if tag in names]
        assert len(classes) == 1, (tag, classes)
        assert checks.leg_reason_class(f"{tag}(example: 1)") == classes[0], tag

    assert not (checks.LEG_SAFETY_REASONS & checks.LEG_PREFERENCE_REASONS)
    # The one family that is both: the §20 tier bar is a preference, a stated-flag
    # lie keeps deleting.
    assert checks.leg_reason_class("TIER_GROUPS(CORNERS tier 'SUPPORTED' != 'STRONG')") == "preference"
    assert checks.leg_reason_class("TIER_GROUPS(STRONG with 2 of 5 groups green, 0 opposing)") == "safety"
    # No tier bar is baked into the verifier: the §20 tier preference can only
    # come from the contract key, so the owner's policy is the only policy.
    # (Comments are stripped: the explanation above quotes the retired literal.)
    code20 = "\n".join(ln for ln in inspect.getsource(checks20.leg_structural).splitlines()
                       if not ln.strip().startswith("#"))
    assert "require_tier" in code20 and '!= "STRONG"' not in code20, code20


