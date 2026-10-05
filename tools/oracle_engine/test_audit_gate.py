"""Tests for audit.py: the pre-ship row-level fail-closed / infrastructure fail-open stage.

Ported intent from the retired audit fork's board_gate.py (drift, kickoff, unmapped, Under leak,
duplicate fixture) and the retired runtime auditGate.ts (a row finding quarantines THAT row;
a crash returns the board unchanged). Plain English: each rule must catch exactly its own
case, a clean board must pass untouched, and a broken checker must never empty the board.
"""

from __future__ import annotations

import copy
import json

import pytest

from tools.oracle_engine import audit, contract
from tools.oracle_engine.audit import audit_board, audit_slate

NOW = "2026-10-04T09:00:00Z"
FUTURE = "2026-10-04T15:00:00Z"
PAST = "2026-10-04T08:00:00Z"


def row(i: int = 1, mtype: str = "over25", odds: float = 2.0, track: str = "value", **kw) -> dict:
    r = {
        "home": f"Home{i}",
        "away": f"Away{i}",
        "league": "Test League",
        "kickoffUtc": FUTURE,
        "eventId": f"E{i}",
        "market": "Over 2.5 Goals",
        "marketType": mtype,
        "bookOdds": odds,
        "modelProb": 0.55,
        "marketFair": 0.5,
        "pShip": 0.55,
        "evShip": 0.1,
        "ev": 0.1,
        "edge": 0.05,
        "track": track,
        "stakePct": 1.0,
    }
    r.update(kw)
    return r


def cat_for(*rows: dict, odds: float | None = None) -> dict:
    return {(r["eventId"], r["marketType"]): (odds if odds is not None else r["bookOdds"]) for r in rows}


def run(money, supp=(), catalogue="auto", **kw):
    if catalogue == "auto":
        catalogue = cat_for(*money, *supp)
    return audit_board(money, list(supp), catalogue=catalogue, now_utc=kw.pop("now_utc", NOW), **kw)


def reasons(res) -> list[str]:
    return [q["reason"] for q in res["quarantined"]]


# ── clean board ─────────────────────────────────────────────────────────────
def test_clean_board_passes_untouched():
    money = [row(1), row(2, "btts_yes", 1.8)]
    supp = [row(3, track="supported", stakePct=0.0)]
    res = run(money, supp)
    assert res["status"] == "OK"
    assert res["money_rows"] == money and res["supported_rows"] == supp
    assert res["quarantined"] == [] and res["warnings"] == [] and res["checked"] == 3


def test_empty_board_is_ok():
    res = run([], [], catalogue={})
    assert res["status"] == "OK" and res["checked"] == 0


def test_inputs_not_mutated_and_outputs_are_copies():
    money = [row(1), row(1, "btts_yes", 1.8), row(2, kickoffUtc=PAST)]
    supp = [row(3, track="supported")]
    before = copy.deepcopy((money, supp))
    res = run(money, supp)
    assert (money, supp) == before
    res["money_rows"][0]["bookOdds"] = 99
    assert money[0]["bookOdds"] == 2.0


# ── rule: price drift ───────────────────────────────────────────────────────
@pytest.mark.parametrize("drift,quarantined", [(0.049, False), (0.051, True)])
def test_price_drift_around_5pp(drift, quarantined):
    r = row(1, odds=2.0)  # implied 0.50
    res = run([r], catalogue={("E1", "over25"): 1.0 / (0.5 + drift)})
    assert (res["status"] == "QUARANTINED") is quarantined
    if quarantined:
        assert reasons(res) == ["price_drift"] and "pp" in res["quarantined"][0]["detail"]
        assert res["money_rows"] == []


def test_price_drift_is_symmetric():
    res = run([row(1, odds=2.0)], catalogue={("E1", "over25"): 1.0 / 0.44})
    assert reasons(res) == ["price_drift"]


def test_price_drift_full_book_uses_devigged_fair():
    # book 2.0/2.0 -> fair 0.5 each; row fair 0.5 -> no drift. Row fair 0.58 -> 8pp -> quarantine.
    ok = run([row(1, marketFair=0.5)], catalogue={("E1", "over25"): {"odds": 2.0, "outcomes": [2.0, 2.0]}})
    bad = run([row(1, marketFair=0.58)], catalogue={("E1", "over25"): {"odds": 2.0, "outcomes": [2.0, 2.0]}})
    assert ok["status"] == "OK" and reasons(bad) == ["price_drift"]


# ── rule: missing catalogue price ───────────────────────────────────────────
def test_missing_catalogue_entry_quarantined_with_named_reason():
    r1, r2 = row(1), row(2)
    res = run([r1, r2], catalogue={("E1", "over25"): 2.0, ("OTHER", "over25"): 2.0})
    assert reasons(res) == ["no_catalogue_price"]
    assert res["quarantined"][0]["pickId"] == "Home2|Away2::Over 2.5 Goals"
    assert res["money_rows"] == [r1]


def test_no_catalogue_supplied_is_no_opinion_not_a_verdict():
    for cat in (None, {}):
        res = audit_board([row(1)], [], catalogue=cat, now_utc=NOW)
        assert res["status"] == "OK" and len(res["money_rows"]) == 1
        assert any("catalogue" in w for w in res["warnings"])


def test_row_without_usable_odds_is_quarantined():
    res = run([row(1, bookOdds=None)], catalogue={("E1", "over25"): 2.0})
    assert reasons(res) == ["no_catalogue_price"]


# ── rule: kickoff ───────────────────────────────────────────────────────────
def test_kickoff_passed_vs_future():
    res = run([row(1, kickoffUtc=PAST), row(2, kickoffUtc=FUTURE)])
    assert reasons(res) == ["kickoff_passed"]
    assert [r["eventId"] for r in res["money_rows"]] == ["E2"]


def test_kickoff_key_aliases_and_unreadable():
    r_alias = row(1)
    del r_alias["kickoffUtc"]
    r_alias["kickoff_utc"] = PAST
    r_bad = row(2, kickoffUtc="not a date")
    r_none = row(3, kickoffUtc=None)
    res = run([r_alias, r_bad, r_none])
    assert reasons(res) == ["kickoff_passed", "kickoff_unreadable", "kickoff_unreadable"]


def test_kickoff_check_skipped_without_now():
    res = audit_board([row(1, kickoffUtc=PAST)], [], catalogue=cat_for(row(1)))
    assert res["status"] == "OK" and any("now_utc" in w for w in res["warnings"])


# ── rule: unmapped market ───────────────────────────────────────────────────
def test_unmapped_and_missing_market_type():
    r_unknown = row(1, mtype="totally_made_up_market")
    r_missing = row(2)
    del r_missing["marketType"]
    res = audit_board([r_unknown, r_missing], [], catalogue={("E1", "totally_made_up_market"): 2.0, ("E2", None): 2.0},
                      now_utc=NOW)
    assert reasons(res) == ["unmapped_market", "unmapped_market"]


def test_injected_market_types_are_honoured():
    res = run([row(1)], market_types={"btts_yes": {}})
    assert reasons(res) == ["unmapped_market"]
    assert run([row(1)], market_types={"over25": {}})["status"] == "OK"


# ── rule: Under leak ────────────────────────────────────────────────────────
@pytest.mark.parametrize("mtype", ["under25", "fh_under05", "bh_under15_yes", "home_or_under25", "under_25"])
def test_under_goals_leak_quarantined(mtype):
    r = row(1, mtype=mtype)
    res = audit_board([r], [], catalogue=cat_for(r), now_utc=NOW, market_types={mtype: {}})
    assert reasons(res) == ["under_leak"]


def test_under_leak_by_label_and_primary_reason_priority():
    by_label = run([row(1, market="Under 2.5 Goals")])  # mapped type, Under only in the label
    assert reasons(by_label) == ["under_leak"]
    both = run([row(1, mtype="zz_under25_x")])  # Under AND unmapped: single reason = under_leak
    assert both["quarantined"][0]["reason"] == "under_leak"
    assert "unmapped_market" in both["quarantined"][0]["detail"]


def test_sunderland_is_not_an_under():
    r = row(1, home="Sunderland", away="Spurs")
    assert run([r])["status"] == "OK"


# ── rule: duplicate fixture ─────────────────────────────────────────────────
def test_duplicate_fixture_keeps_first():
    a, b, c = row(1), row(1, "btts_yes", 1.8), row(2)
    res = run([a, b, c])
    assert reasons(res) == ["duplicate_fixture"]
    assert res["money_rows"] == [a, c]
    assert res["quarantined"][0]["market"] == "Over 2.5 Goals"


def test_duplicate_fixture_detected_by_team_pair_when_ids_differ():
    a = row(1)
    b = row(1, "btts_yes", 1.8, eventId="E1b", home="Away1", away="Home1")  # reversed pair
    res = run([a, b])
    assert reasons(res) == ["duplicate_fixture"]


def test_bad_first_row_does_not_shadow_a_good_second_row():
    a = row(1, kickoffUtc=PAST)
    b = row(1, "btts_yes", 1.8)
    res = run([a, b])
    assert reasons(res) == ["kickoff_passed"] and res["money_rows"] == [b]


# ── Supported rows ──────────────────────────────────────────────────────────
def test_supported_row_on_money_fixture_quarantined():
    m = row(1)
    s_same = row(1, "btts_yes", 1.8, track="supported", stakePct=0.0)
    s_other = row(2, track="supported", stakePct=0.0)
    res = run([m], [s_same, s_other])
    assert reasons(res) == ["supported_on_money_fixture"]
    assert res["supported_rows"] == [s_other] and res["money_rows"] == [m]


def test_supported_rows_get_rules_1_to_4():
    supp = [row(1, track="supported", kickoffUtc=PAST), row(2, mtype="under25", track="supported"),
            row(3, track="supported", mtype="nope")]
    res = run([], supp, market_types={"over25": {}, "under25": {}})
    assert reasons(res) == ["kickoff_passed", "under_leak", "unmapped_market"]
    assert res["supported_rows"] == []


def test_supported_allowed_when_money_row_on_fixture_was_quarantined():
    m = row(1, kickoffUtc=PAST)
    s = row(1, "btts_yes", 1.8, track="supported", stakePct=0.0)
    res = run([m], [s])
    assert reasons(res) == ["kickoff_passed"] and res["supported_rows"] == [s]


# ── fail-open on infrastructure ─────────────────────────────────────────────
class _ExplodingCatalogue(dict):
    def __getitem__(self, key):
        raise RuntimeError("sidecar read blew up")


def test_infrastructure_crash_fails_open_without_raising():
    money, supp = [row(1), row(2, kickoffUtc=PAST)], [row(3, track="supported")]
    cat = _ExplodingCatalogue({("E1", "over25"): 2.0})
    res = audit_board(money, supp, catalogue=cat, now_utc=NOW)
    assert res["status"] == "infrastructure_error"
    assert res["money_rows"] == money and res["supported_rows"] == supp
    assert res["quarantined"] == []
    assert res["warnings"] and "RuntimeError" in res["warnings"][0]


def test_bad_now_is_infrastructure_not_a_verdict():
    res = audit_board([row(1)], [], catalogue=cat_for(row(1)), now_utc="garbage")
    assert res["status"] == "infrastructure_error" and len(res["money_rows"]) == 1


def test_row_level_finding_does_not_trigger_fail_open():
    res = run([row(1, kickoffUtc=PAST), row(2)])
    assert res["status"] == "QUARANTINED" and res["warnings"] == []
    assert len(res["money_rows"]) == 1


def test_non_dict_row_fails_open_never_raises():
    res = audit_board(["not a row"], [], catalogue={("x", "y"): 2.0}, now_utc=NOW)
    assert res["status"] == "infrastructure_error"


# ── determinism ─────────────────────────────────────────────────────────────
def test_deterministic_output():
    money = [row(1), row(1, "btts_yes", 1.8), row(2, kickoffUtc=PAST), row(3, mtype="under25")]
    supp = [row(4, track="supported"), row(1, "x", track="supported")]
    a = json.dumps(run(money, supp), sort_keys=True)
    b = json.dumps(run(money, supp), sort_keys=True)
    assert a == b


# ── adversarial-review regressions (2026-10-04) ─────────────────────────────
def test_kickoff_inside_the_10min_lead_is_quarantined():
    soon, edge = row(1, kickoffUtc="2026-10-04T09:05:00Z"), row(2, kickoffUtc="2026-10-04T09:10:00Z")
    res = run([soon, edge])
    assert reasons(res) == ["kickoff_passed"] and res["money_rows"] == [edge]


def test_int_keyed_catalogue_matches_string_event_ids():
    rows = [row(1, eventId="101"), row(2, eventId="102")]
    res = run(rows, catalogue={(101, "over25"): 2.0, (102, "over25"): 2.0})
    assert res["status"] == "OK" and res["money_rows"] == rows


def test_catalogue_tracing_no_row_fails_open_not_mass_quarantine():
    rows = [row(1), row(2), row(3, track="supported")]
    res = run(rows[:2], rows[2:], catalogue={("SOME_OTHER_DAY", "over25"): 2.0})
    assert res["status"] == "OK" and len(res["money_rows"]) == 2 and len(res["supported_rows"]) == 1
    assert any("traces 0 of 3" in w for w in res["warnings"])
    # one traced row keeps the rule live for the rest
    part = run(rows[:2], catalogue={("E1", "over25"): 2.0})
    assert reasons(part) == ["no_catalogue_price"]


def test_full_book_drift_uses_the_rows_own_leg_not_the_nearest():
    book = {"odds": 3.2, "outcomes": [3.2, 1.4]}  # de-vigged ~0.30 / ~0.70
    wrong_side = run([row(1, odds=3.2, marketFair=0.68)], catalogue={("E1", "over25"): book})
    right_side = run([row(1, odds=3.2, marketFair=0.30)], catalogue={("E1", "over25"): book})
    assert reasons(wrong_side) == ["price_drift"] and right_side["status"] == "OK"


def test_generator_input_fail_open_still_returns_the_board():
    money = [row(1), row(2)]
    res = audit_board((r for r in money), None, catalogue=_ExplodingCatalogue({("E1", "over25"): 2.0}),
                      now_utc=NOW)
    assert res["status"] == "infrastructure_error" and res["money_rows"] == money


# ── audit_slate + schema ────────────────────────────────────────────────────
def _slate(rows: list[dict]) -> dict:
    return {
        "schemaVersion": contract.contract_version(),
        "engine": "python",
        "date": "2026-10-04",
        "nowUtc": NOW,
        "engineMeta": {"engine": "python", "schemaVersion": contract.contract_version(),
                       "analystStatus": "off", "inputsHash": "abc"},
        "boardCounts": {"ceiling": 39, "selectedRows": len(rows)},
        "fixturesAnalyzed": 10,
        "viableCount": len(rows),
        "fixtureCount": len({(r["home"], r["away"]) for r in rows}),
        "top39": copy.deepcopy(rows),
        "selectedTop39": copy.deepcopy(rows),
        "reserves": [],
        "noBet": False,
    }


def test_audit_slate_removes_rows_from_both_lists_and_stays_schema_valid():
    rows = [row(1), row(2, kickoffUtc=PAST), row(1, "btts_yes", 1.8),
            row(3, track="supported", stakePct=0.0), row(4, track="supported", stakePct=0.0, mtype="under25")]
    slate = _slate(rows)
    before = copy.deepcopy(slate)
    out, census = audit_slate(slate, catalogue=cat_for(*rows), now_utc=NOW)
    assert slate == before  # not mutated
    assert census["status"] == "QUARANTINED" and census["checked"] == 5
    assert sorted(reasons(census)) == ["duplicate_fixture", "kickoff_passed", "under_leak"]
    assert out["selectedTop39"] == out["top39"]
    assert [r["eventId"] for r in out["top39"]] == ["E1", "E3"]
    assert out["boardCounts"]["selectedRows"] == 2 and out["boardCounts"]["quarantinedRows"] == 3
    assert out["fixtureCount"] == 2 and out["noBet"] is False
    assert "auditCensus" not in out  # schema is closed at the top level
    contract.validate_slate(out)


def test_audit_slate_all_money_rows_quarantined_becomes_valid_nobet():
    rows = [row(1, kickoffUtc=PAST)]
    out, census = audit_slate(_slate(rows), catalogue=cat_for(*rows), now_utc=NOW)
    assert out["top39"] == [] and out["noBet"] is True and out["noBetCause"]
    contract.validate_slate(out)


def test_audit_slate_clean_is_identical_and_infra_returns_slate_unchanged():
    rows = [row(1), row(2)]
    slate = _slate(rows)
    out, census = audit_slate(slate, catalogue=cat_for(*rows), now_utc=NOW)
    assert census["status"] == "OK" and out["top39"] == slate["top39"]
    out2, census2 = audit_slate(slate, catalogue=_ExplodingCatalogue({("E1", "over25"): 2.0}), now_utc=NOW)
    assert census2["status"] == "infrastructure_error" and out2 == slate
