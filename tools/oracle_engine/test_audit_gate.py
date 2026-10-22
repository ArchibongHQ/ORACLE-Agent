"""Tests for audit.py: the pre-ship row-level fail-closed / infrastructure fail-open stage.

Ported intent from the retired audit fork's board_gate.py (drift, kickoff, unmapped, Under leak,
duplicate fixture) and the retired runtime auditGate.ts (a row finding quarantines THAT row;
a crash returns the board unchanged). Plain English: each rule must catch exactly its own
case, a clean board must pass untouched, and a broken checker must never empty the board.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tools.oracle_engine import audit, contract, directive_select
from tools.oracle_engine.audit import audit_board, audit_slate

ROOT = Path(__file__).resolve().parents[2]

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


# ── WP-1b (2026-10-22): every allowed market has a contract type, the Under ban
#    is family-aware, and the shipped 2026-10-22 board keeps all five picks ───
#
# Measured defect (`.tmp/audit/a5-selfaudit.md` §4.3): `contract_market_type`
# ended at the static 67-entry table, so the count families the §23.13 expansion
# added (`sot_ou_o95`, `cor_t_u95`) resolved to None; the audit then fired
# `unmapped_market`, and `_UNDER_LABEL` (family-blind) also read the corner Under
# as a goals Under. Two of five engine picks were quarantined before the renderer
# saw them.

BOARD_DATE = "2026-10-22"
METHOD_PATH = ROOT / ".tmp" / "oracle_engine" / f"method_{BOARD_DATE}.json"
SLATE_PATH = ROOT / ".tmp" / "oracle_engine" / f"slate_{BOARD_DATE}.json"
MARKET_TYPES_PATH = ROOT / "contract" / "market_types.json"
MARKET_TYPES_TS = ROOT / "packages" / "engine" / "src" / "marketsV3" / "marketTypes.ts"

#: One representative market id per `allowed_markets.prefixes` family, taken
#: from the ids `count_slip` actually builds (``_stat_ids`` / ``_ou_cands`` /
#: ``_hcp_cands``). The key set is asserted against the contract in
#: `test_the_prefix_sample_covers_every_allowed_family`, so a NEW prefix family
#: fails here until somebody names a sample id for it.
PREFIX_SAMPLE = {
    "ah_h_": "ah_h_-0.5", "ah_a_": "ah_a_-1",
    "cor_t_u": "cor_t_u95", "cor_h_u": "cor_h_u45", "cor_a_u": "cor_a_u45",
    "cor_hcp": "cor_hcp_m05", "cor_1x2": "cor_1x2_h",
    "cor_1h_t_o": "cor_1h_t_o35", "cor_1h_t_u": "cor_1h_t_u35",
    "cor_1h_h": "cor_1h_h_o25", "cor_1h_a": "cor_1h_a_u25",
    "cor_1h_hcp": "cor_1h_hcp_m05", "cor_1h_1x2": "cor_1h_1x2_h",
    "cards_ou_": "cards_ou_o25", "cards_team_": "cards_team_h_o15",
    "cards_1h_ou_": "cards_1h_ou_o15", "cards_1h_team_": "cards_1h_team_h_o15",
    "offsides_ou_": "offsides_ou_o35", "offsides_team_": "offsides_team_h_u15",
    "fouls_ou_": "fouls_ou_o215", "fouls_team_": "fouls_team_a_u215",
    "shots_ou_": "shots_ou_o225", "shots_team_": "shots_team_h_u125",
    "sot_ou_": "sot_ou_o95", "sot_team_": "sot_team_a_o85",
    "points_ou_": "points_ou_o455",
    "cards_1x2_": "cards_1x2_h", "offsides_1x2_": "offsides_1x2_a",
    "fouls_1x2_": "fouls_1x2_h", "shots_1x2_": "shots_1x2_h", "sot_1x2_": "sot_1x2_a",
}
#: The three corner-Over families live in `allowed_markets.corner_prefixes`, not
#: in `prefixes`, and are part of the allowed set too.
CORNER_OVER_SAMPLE = {"cor_t_o": "cor_t_o105", "cor_h_o": "cor_h_o55", "cor_a_o": "cor_a_o55"}


def allowed_markets() -> dict:
    return json.loads((ROOT / "contract" / "method_params.json").read_text(encoding="utf-8"))["allowed_markets"]


#: [2026-10-22 WP-1b] Known residual, NOT introduced by this change and NOT
#: fixed by it: allowed `ids` whose `CONTRACT_TYPE` value has no row in
#: `contract/market_types.json` (the contract lacks the clean-sheet /
#: win-to-nil / highest-scoring-half / half-team families). A pick from one of
#: these still trips `unmapped_market`. Pinned so the inventory can only shrink:
#: fixing it means adding the families to `MARKET_TYPES`
#: (packages/engine/src/marketsV3/marketTypes.ts, a delivery-contract change) or
#: dropping the ids from `allowed_markets` -- both outside this work package.
STAMPED_WITHOUT_A_CONTRACT_ROW = {
    "tth_1h_o05": "fh_team_home_over05", "tta_1h_o05": "fh_team_away_over05",
    "bh_o15": "bh_over15_yes",
    "wtn_both_h": "team_scores_both_halves_home", "wtn_both_a": "team_scores_both_halves_away",
    "wbh_h": "wbh_home", "wbh_a": "wbh_away",
    "hsh_1h": "hsh_1h", "hsh_2h": "hsh_2h", "hsh_eq": "hsh_equal",
    "btts_1h": "fh_btts_yes", "btts_2h": "sh_btts_yes",
    "cs_h": "clean_sheet_home", "cs_a": "clean_sheet_away",
    "tth_2h_o15": "team_home_2h_over_1_5", "tta_2h_o15": "team_away_2h_over_1_5",
    "cs_1h_h": "cs_1h_h", "cs_1h_a": "cs_1h_a",
    "hsh_home_1h": "hsh_home_1h", "hsh_home_2h": "hsh_home_2h", "hsh_home_eq": "hsh_home_eq",
    "hsh_away_1h": "hsh_away_1h", "hsh_away_2h": "hsh_away_2h", "hsh_away_eq": "hsh_away_eq",
    "wtn_h": "win_to_nil_home", "wtn_a": "win_to_nil_away",
}


def test_the_prefix_sample_covers_every_allowed_family():
    am = allowed_markets()
    assert set(PREFIX_SAMPLE) == set(am["prefixes"])
    assert set(CORNER_OVER_SAMPLE) == set(am["corner_prefixes"])


def test_contract_market_type_is_never_none_for_an_allowed_market():
    """(a) every allowed id, (b) one id per prefix family -> a contract type.

    Fails on the old code: `sot_ou_o95` and `cor_t_u95` returned None, which is
    what made the pre-ship audit quarantine two of the five 2026-10-22 picks.
    "A contract type" also means traceable for the families this change derives
    -- a row of `contract/market_types.json`, or a type the derivation states a
    closed grammar for (`directive_select.is_derived_contract_type`).
    """
    am = allowed_markets()
    cases = list(am["ids"]) + list(PREFIX_SAMPLE.values()) + list(CORNER_OVER_SAMPLE.values())
    missing = {mid: directive_select.contract_market_type({"market_id": mid})
               for mid in cases
               if directive_select.contract_market_type({"market_id": mid}) is None}
    assert missing == {}, f"no contract type for {sorted(missing)}"

    table = contract.load_market_types()
    derived_cases = list(PREFIX_SAMPLE.values()) + list(CORNER_OVER_SAMPLE.values())
    types = {directive_select.contract_market_type({"market_id": mid}) for mid in derived_cases}
    untraceable = sorted(t for t in types
                         if t not in table and not directive_select.is_derived_contract_type(t))
    assert untraceable == []


def test_the_untraceable_allowed_ids_are_the_pinned_inventory():
    """The remaining allowed ids whose contract type has no contract row.

    Not this work package's defect, and not silently grown either: if a change
    adds another allowed id whose type the contract does not carry, this fails
    and the inventory has to be justified.
    """
    table = contract.load_market_types()
    am = allowed_markets()
    measured = {mid: directive_select.contract_market_type({"market_id": mid}) for mid in am["ids"]}
    measured = {mid: t for mid, t in measured.items()
                if t not in table and not directive_select.is_derived_contract_type(t)}
    assert measured == STAMPED_WITHOUT_A_CONTRACT_ROW


def test_the_derivation_is_a_grammar_not_a_wildcard():
    for junk in ("", None, "zz_made_up_market", "totally_made_up_market", "cards_ou_x",
                 "cards_over_two_five", "under25", "corners_under_", "sot_1x2_z"):
        assert directive_select.contract_market_type({"market_id": junk}) is None, junk
    assert not directive_select.is_derived_contract_type("totally_made_up_market")
    assert not directive_select.is_count_contract_type("under25")
    assert not directive_select.is_count_contract_type("team_home_under25")  # a goals Under
    assert directive_select.is_derived_contract_type("team_home_under25")


def test_count_family_types_are_settleable_spellings():
    """The derived names are what the settlement grader parses (§23.13)."""
    assert directive_select.count_contract_type("cor_t_u95") == "corners_under_9_5"
    assert directive_select.count_contract_type("sot_ou_o95") == "sot_over_9_5"
    assert directive_select.count_contract_type("cards_team_h_o15") == "cards_home_over_1_5"
    assert directive_select.count_contract_type("points_ou_o455") == "booking_points_over_45_5"
    assert directive_select.count_contract_type("cor_1h_t_u35") == "fh_corners_under_3_5"
    assert directive_select.count_contract_type("sot_1x2_a") == "sot_1x2_a"


def test_corner_under_is_not_an_under_leak():
    """The Under ban is a GOALS ban; a count-family Under is its own family.

    Fails on the old code: `_UNDER_LABEL` matched "Under 9.5" in the corner
    label and quarantined the row as `under_leak` (the second 2026-10-22
    false positive), while a genuine goals Under must still be caught.
    """
    corner = row(1, mtype="corners_under_9_5", market="Corners - Over/Under Under 9.5")
    res = run([corner])
    assert "under_leak" not in reasons(res) and res["status"] == "OK"

    for i, (mtype, market) in enumerate([
            ("sot_under_9_5", "Shots on Target Over/Under Under 9.5"),
            ("cards_under_3_5", "Bookings - Over/Under Under 3.5"),
            ("fouls_away_under_21_5", "Away Team Fouls Over/Under Under 21.5"),
            ("offsides_over_3_5", "Offsides Over/Under Over 3.5")], start=2):
        r = row(i, mtype=mtype, market=market)
        assert "under_leak" not in reasons(run([r])), mtype

    # label-only: an unmapped count Under is still not a goals Under
    unknown = row(6, mtype="zz_under95", market="Corners - Over/Under Under 9.5")
    assert reasons(run([unknown])) == ["unmapped_market"]

    # the genuine cases keep working, by type and by label
    assert reasons(run([row(7, mtype="under25")])) == ["under_leak"]
    assert reasons(run([row(8, market="Under 2.5 Goals")])) == ["under_leak"]
    assert reasons(run([row(9, mtype="team_home_under25", market="Home Team Total Goals Under 2.5")])) == [
        "under_leak"]
    # ... and the agreed exemptions
    assert run([row(10, mtype="under35", market="Under 3.5")])["status"] == "OK"
    assert run([row(11, mtype="under45", market="Under 4.5")])["status"] == "OK"
    assert run([row(12, mtype="bh_under15_no",
                    market="Both Halves Under 1.5 - No")])["status"] == "OK"


@pytest.mark.skipif(not (METHOD_PATH.exists() and SLATE_PATH.exists()),
                    reason=f"shipped {BOARD_DATE} artifacts are not in this checkout")
def test_audit_gate_keeps_every_engine_pick_on_the_2026_10_22_board():
    """The gate must keep every pick the 2026-10-22 artifact carries.

    [2026-10-22 owner audit] This test used to pin `len(rows) == 5` and four
    corner/shot market types. It described the 12:04Z artifact, whose board the
    gate had cut from 5 rows to 3 — but `.tmp/oracle_engine/` is the LIVE run
    output, and the later runs of the same day overwrote it (37 picks at 13:30
    local). A pinned count there measures the clock, not the gate. The claim that
    matters is count-free: every PICK record must survive the pre-ship gate, and
    no row may be quarantined for a contract name the selector can resolve.
    """
    method = json.loads(METHOD_PATH.read_text(encoding="utf-8"))
    slate = json.loads(SLATE_PATH.read_text(encoding="utf-8"))
    for rec in method["records"]:
        pk = rec.get("pick")
        if pk:
            pk["contract_market_type"] = directive_select.contract_market_type(pk)
    n_pick = sum(1 for rec in method["records"] if rec.get("pick"))
    assert n_pick, "the artifact carries no picks"
    board = directive_select.select_board(method)
    rows = board["rows"] + board["supported"]
    assert len(rows) == n_pick, [r["fixture_id"] for r in rows]
    # every shipped row names a contract market type the selector resolved
    assert all(r.get("market_type") for r in rows), [r for r in rows if not r.get("market_type")]

    catalogue = {(rec["eventId"], rec["pick"]["contract_market_type"]): rec["pick"]["book_as"]["odds"]
                 for rec in method["records"] if rec.get("pick")}
    pre_gate = dict(slate, selectedTop39=copy.deepcopy(rows), top39=copy.deepcopy(rows),
                    boardCounts=dict(slate["boardCounts"], selectedRows=len(rows), quarantinedRows=0))
    out, census = audit_slate(pre_gate, catalogue=catalogue, now_utc=method["NOW"])

    assert census["status"] == "OK", census["quarantined"]
    assert census["quarantined"] == []
    assert census["checked"] == n_pick
    assert out["boardCounts"]["selectedRows"] == n_pick
    assert out["boardCounts"]["quarantinedRows"] == 0
    assert [r["fixture_id"] for r in out["selectedTop39"]] == [r["fixture_id"] for r in rows]


def _generated_market_types(source: str) -> list[str]:
    """The members of `export const MARKET_TYPES = [...]` in the TS source.

    That array IS the generator's input: `marketTypesContract.test.ts` writes
    `contract/market_types.json` from it (with `UPDATE_CONTRACT=1`) and fails
    when the committed file differs, so comparing against this list is
    comparing against the generator.
    """
    start = source.index("export const MARKET_TYPES = [")
    end = source.index("\n]", start)
    out = []
    for line in source[start:end].splitlines():
        hit = line.strip()
        if hit.startswith('"') and hit.rstrip(",").endswith('"'):
            out.append(hit.rstrip(",").strip('"'))
    return out


@pytest.mark.skipif(not MARKET_TYPES_TS.exists(), reason="the TS market-type source is not in this checkout")
def test_market_types_contract_count_matches_its_generator():
    """The committed `count` field equals what the generator produces.

    `contract/market_types.json` is generated, never hand-edited
    (`packages/engine/test/marketTypesContract.test.ts`). The plan recorded a
    committed `count` that disagreed with the generated length; this pins the
    three numbers together so that drift cannot come back.
    """
    doc = json.loads(MARKET_TYPES_PATH.read_text(encoding="utf-8"))
    generated = _generated_market_types(MARKET_TYPES_TS.read_text(encoding="utf-8"))
    assert generated, "no MARKET_TYPES members parsed out of the TS source"
    assert doc["count"] == len(doc["marketTypes"]) == len(generated)
    assert [r["type"] for r in doc["marketTypes"]] == generated

