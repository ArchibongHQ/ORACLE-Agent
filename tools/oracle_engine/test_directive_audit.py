"""[2026-10-10 W3] Tests for the directive self-audit (``directive_audit``) and the
``noBetFixtures`` slate extension. Hand-built event + pick, so no 40 s whole-slate run."""
from __future__ import annotations

import copy

import pytest

from . import contract
from . import directive_audit as DA
from . import market_scorer as MS
from . import run as R
from .test_slate_contract import _valid_slate

O, U = 1.9, 1.95
FAIR = (1 / O) / (1 / O + 1 / U)


def _event(eid="e1"):
    return {"eventId": eid, "home": "A", "away": "B", "league": "L", "kickoff_utc": "2026-10-09T18:00:00Z",
            "odds": {"allMarkets": [{"name": "Over/Under", "specifier": "total=2.5",
                                     "outcomes": [{"desc": "Over 2.5", "odds": str(O)},
                                                  {"desc": "Under 2.5", "odds": str(U)}]}]}}


def _pick(eid="e1"):
    per = {k: dict(p_raw=v, p_q3=v, p_debiased=v, vote="green") for k, v in
           (("Season", 0.58), ("Recent5", 0.57), ("H2H", 0.56))}
    return dict(eventId=eid, market_id="ou_o25", cat="Over/Under", side="Over 2.5", type_key="Over/Under Over 2.5",
                cap_type="Over/Under|total=2.5", market_name="Over/Under", specifier="total=2.5",
                selection_desc="Over 2.5",
                book_as=dict(market_name="Over/Under", specifier="total=2.5", selection_desc="Over 2.5", odds=O),
                odds=O, fair=FAIR, fair_method="two_way", p=0.56, edge=0.56 - FAIR, per_family=per,
                green=list(per), opposing=[], applicable=list(per), tier="STRONG", pivot=None)


def _rows(ev):
    return {r["id"]: r for r in MS.universe(ev, reference=False)}


def _fails(**changes):
    ev, pk = _event(), _pick()
    pk.update(changes)
    return DA.check_pick(pk, ev, _rows(ev))


def test_clean_pick_passes():
    assert _fails() == []


@pytest.mark.parametrize("changes,check", [
    (dict(odds=2.0), "ODDS"),
    (dict(fair=FAIR + 0.01), "FAIR"),
    (dict(edge=0.2), "EDGE"),
    (dict(fair=0.3, edge=0.26, p=0.56), "VETO"),
    (dict(tier="SUPPORTED"), "TIER"),                       # 3 green is STRONG, not SUPPORTED
    (dict(p=0.49, edge=0.49 - FAIR), "TIER"),               # G-p
    (dict(cat="Over/Under", side="Under 2.5"), "RESTRICTED"),
])
def test_each_check_fires(changes, check):
    assert check in _fails(**changes)


def test_tier_strong_with_two_green_fails():
    pk = _pick()
    pk["green"] = pk["green"][:2]
    pk["per_family"]["H2H"]["p_debiased"] = FAIR            # neutral vote, consistent with the list
    assert "TIER" in DA.check_pick(pk, _event(), _rows(_event()))


def test_pick_not_traceable_to_sidecar_fails_odds():
    pk = _pick()
    assert DA.check_pick(pk, None, {}) == ["ODDS"]


def _result(picks):
    recs = [dict(eventId=p["eventId"], home="A", away="B", league="L", kickoff_utc="k", status="PICK",
                 pick=p, no_bet=None) for p in picks]
    recs.append(dict(eventId="x", home="C", away="D", league=None, kickoff_utc=None, status="NO_BET", pick=None,
                     no_bet=dict(reason="NO_MARKET_PASSES", detail="d",
                                 closest_candidate=dict(type_key="t", why_rejected=["OPPOSING(1)"]))))
    legs = [dict(eventId=p["eventId"], type_key=p["type_key"], tier="STRONG", odds=p["odds"]) for p in picks]
    # pre-§16 hand-built picks: proportional fair, no EV gate (the method stamp tells the audit which de-vig)
    return dict(method=dict(devig="proportional"), benter=None, records=recs, slips={k: list(legs) for k in ("BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL")},
                census=dict(STRONG=len(picks), SUPPORTED=0, NO_BET=1, pivots=0,
                            no_bet_reasons={"NO_MARKET_PASSES": 1}))


def test_failed_pick_becomes_no_bet_and_leaves_slips_and_census():
    good, bad = _pick("e1"), _pick("e2")
    bad["odds"] = 2.5
    res = _result([good, bad])
    events = [_event("e1"), _event("e2")]
    aud = DA.audit_method(res, events)
    assert (aud["checked"], aud["passed"]) == (2, 1) and aud["failed"] == [dict(eventId="e2", checks=["ODDS"])]
    r2 = res["records"][1]
    assert r2["status"] == "NO_BET" and r2["pick"] is None and r2["no_bet"]["reason"] == "AUDIT_FAIL(ODDS)"
    assert all(leg["eventId"] == "e1" for legs in res["slips"].values() for leg in legs)
    assert res["census"]["STRONG"] == 1 and res["census"]["NO_BET"] == 2
    assert res["census"]["no_bet_reasons"]["AUDIT_FAIL"] == 1
    nb = DA.no_bet_fixtures(res["records"])
    assert [(n["eventId"], n["reason"]) for n in nb] == [("e2", "AUDIT_FAIL(ODDS)"), ("x", "NO_MARKET_PASSES")]
    assert nb[0]["closest"]["why_rejected"] == ["AUDIT_FAIL(ODDS)"]


def test_second_pick_on_one_fixture_fails_one_per_fixture():
    a, b = _pick("e1"), _pick("e1")
    res = _result([a, b])
    aud = DA.audit_method(res, [_event("e1")])
    assert aud["failed"] == [dict(eventId="e1", checks=["ONE_PER_FIXTURE"])]


def test_slip_over_cap_is_trimmed():
    picks = [_pick(f"e{i}") for i in range(14)]
    # normative (§17.3, owner 2026-10-12): Over 2.5 is a goal market -> exempt from the per-type cap
    res = _result(picks)
    aud = DA.audit_method(res, [_event(f"e{i}") for i in range(14)])
    assert not aud["failed"] and len(res["slips"]["ACCA39"]) == 14 and len(res["slips"]["GOALS"]) == 14
    assert len(res["slips"]["BANKERS"]) == 6                     # bankers max_legs still applies
    # reference profile: the per-type cap of 12 still trims
    res = _result(picks)
    aud = DA.audit_method(res, [_event(f"e{i}") for i in range(14)], profile="reference")
    assert not aud["failed"]
    assert len(res["slips"]["ACCA39"]) == 12                     # max_same_market_per_slip, same cap type
    assert len(res["slips"]["BANKERS"]) == 6                     # bankers max_legs
    assert {t["check"] for t in aud["slipTrims"]} == {"CAP"}


def test_goals_slip_leg_is_capped_under_its_own_market_type_not_the_picks():
    # 14 fixtures whose PICK is Over/Under 2.5 (cap 12) but whose GOALS-slip leg is a BTTS goals candidate:
    # the legs must be counted under BTTS (own type), not under the pick's Over/Under type.
    picks = [_pick(f"e{i}") for i in range(14)]
    res = _result(picks)
    for rec in res["records"][:14]:
        rec["candidates"] = [dict(type_key="BTTS Yes", cap_type="BTTS|", cls="G"),
                             dict(type_key=rec["pick"]["type_key"], cap_type=rec["pick"]["cap_type"], cls="G")]
    res["slips"]["GOALS"] = [dict(eventId=p["eventId"], type_key="BTTS Yes", tier="STRONG", odds=1.8) for p in picks]
    # reference profile: only the per-type cap trims (BTTS is not a §17.3 goal market either, the
    # normative goal-market exemption is locked in test_method_amendments_17.py)
    DA.audit_method(res, [_event(f"e{i}") for i in range(14)], profile="reference")
    cap = DA._CAPS["max_same_market_per_slip"]
    assert len(res["slips"]["GOALS"]) == cap                      # trimmed by BTTS's own count (== cap)
    # mixed slip: 12 BTTS legs + 2 legs that ARE the pick (Over/Under) -> none trimmed (old code trimmed 2)
    res = _result(picks)
    for rec in res["records"][:14]:
        rec["candidates"] = [dict(type_key="BTTS Yes", cap_type="BTTS|", cls="G")]
    res["slips"]["GOALS"] = (
        [dict(eventId=p["eventId"], type_key="BTTS Yes", tier="STRONG", odds=1.8) for p in picks[:cap]]
        + [dict(eventId=p["eventId"], type_key=p["type_key"], tier="STRONG", odds=1.9) for p in picks[cap:]])
    aud = DA.audit_method(res, [_event(f"e{i}") for i in range(14)], profile="reference")
    assert len(res["slips"]["GOALS"]) == 14 and not [t for t in aud["slipTrims"] if t["slip"] == "GOALS"]


def test_no_bet_fixtures_validate_against_the_slate_schema():
    res = _result([_pick("e1")])
    slate = _valid_slate()
    slate["noBetFixtures"] = DA.no_bet_fixtures(res["records"]) + [
        dict(eventId="e9", home="A", away="B", league=None, kickoff_utc=None,
             reason="AUDIT_FAIL(FAIR)", closest=None)]
    contract.validate_slate(slate)
    for bad_reason in ("AUDIT_FAIL", "WHATEVER", "AUDIT_FAIL(fair)"):
        broken = copy.deepcopy(slate)
        broken["noBetFixtures"][0]["reason"] = bad_reason
        with pytest.raises(contract.ContractError):
            contract.validate_slate(broken)
    broken = copy.deepcopy(slate)
    del broken["noBetFixtures"][0]["closest"]
    with pytest.raises(contract.ContractError):
        contract.validate_slate(broken)


def test_legacy_slate_without_no_bet_fixtures_still_validates():
    slate = _valid_slate()
    assert "noBetFixtures" not in slate
    contract.validate_slate(slate)


def test_enrich_stamps_method_votes_as_tally_blocks():
    c = dict(method=dict(green=["Season", "H2H"], opposing=["Table"], applicable=["Season", "Recent5", "H2H", "Table"]),
             c=2, tier="STRONG")
    out = R._enrich([dict(eventId="e1", marketType="over25")], [c], 0)[0]
    votes = {b["block"]: b["vote"] for b in out["tally"]["blocks"]}
    assert votes == {"Season": 1, "Recent5": 0, "H2H": 1, "Table": -1}
    assert (out["tally"]["c"], out["tally"]["x"]) == (2, 1)
