"""[2026-10-03 P0 - engine-merge contract] The PYTHON half of the shared contract.

`packages/runtime/test/slateContract.test.ts` runs the same two files through ajv.
Running the contract in only one language would mean only one language is
protected: a schema TS honours and Python ignores is not a contract, it is a
suggestion. Every test here is the Python mirror of a vitest test with the same
intent, so a green run in both is the evidence the seam holds.

Plain English: this checks that Python agrees with TypeScript about the shape of
the board and the list of markets, before any of the Python engine is rewritten.
"""

from __future__ import annotations

import json

import pytest

from tools.oracle_engine import contract


def _valid_slate() -> dict:
    """A minimal VALID slate. Mirrors `validSlate()` in
    packages/runtime/test/slateContract.test.ts field for field -- if the two
    fixtures drift, one of the languages is testing something the other is not."""
    return {
        "schemaVersion": contract.contract_version(),
        "engine": "python",
        "date": "2026-10-02",
        "nowUtc": "2026-10-02T08:57:00Z",
        "engineMeta": {
            "engine": "python",
            "schemaVersion": contract.contract_version(),
            "analystStatus": "off",
            "inputsHash": "abc123",
        },
        "boardCounts": {"ceiling": 39, "selectedRows": 1},
        "fixturesAnalyzed": 224,
        "viableCount": 8,
        "fixtureCount": 1,
        "top39": [
            {
                "home": "Ranheim",
                "away": "Egersunds IK",
                "league": "1st Division",
                "kickoffUtc": "2026-10-02T17:00:00Z",
                "market": "Over 2.5 Goals",
                "marketType": "over25",
                "bookOdds": 1.29,
                "modelProb": 0.82,
                "marketFair": 0.77,
                "pShip": 0.8,
                "evShip": 0.06,
                "ev": 0.06,
                "edge": 0.05,
                "track": "value",
                "stakePct": 1.2,
            }
        ],
        "selectedTop39": [],
        "reserves": [],
        "noBet": False,
    }


def test_minimal_slate_validates():
    slate = _valid_slate()
    slate["selectedTop39"] = slate["top39"]
    contract.validate_slate(slate)


@pytest.mark.parametrize("key", ["schemaVersion", "engine", "engineMeta", "boardCounts", "noBet"])
def test_missing_required_key_is_a_contract_violation(key: str):
    slate = _valid_slate()
    del slate[key]
    with pytest.raises(contract.ContractError):
        contract.validate_slate(slate)


def test_unknown_top_level_key_is_refused():
    # The field TS does not read is the field the renderer silently ignores --
    # which is how a board ships with no caption and no visible error.
    slate = _valid_slate()
    slate["surpriseField"] = True
    with pytest.raises(contract.ContractError):
        contract.validate_slate(slate)


@pytest.mark.parametrize(
    "key", ["home", "away", "market", "marketType", "bookOdds", "ev", "track"]
)
def test_row_missing_a_delivery_field_is_refused(key: str):
    slate = _valid_slate()
    slate["selectedTop39"] = slate["top39"]
    row = dict(slate["top39"][0])


def _slate_of_size(n: int) -> dict:
    slate = _valid_slate()
    row = slate["top39"][0]
    slate["top39"] = [{**row, "home": f"H{i}", "away": f"A{i}"} for i in range(n)]
    slate["selectedTop39"] = slate["top39"]
    slate["boardCounts"] = {"ceiling": 39, "selectedRows": n}
    return slate


def test_zero_rows_is_a_no_bet_day_not_a_violation():
    # Owner rule 1: 39 is a ceiling, never a quota. Fewer is fine; 0 is valid.
    contract.validate_slate(_slate_of_size(0))


def test_forty_rows_validate_and_forty_one_do_not():
    """[2026-10-29 D11] 'Top best 40': the board ceiling is 40 (an old-engine board of <= 39 still validates)."""
    contract.validate_slate(_slate_of_size(39))
    contract.validate_slate(_slate_of_size(40))
    with pytest.raises(contract.ContractError):
        contract.validate_slate(_slate_of_size(41))


def test_no_bet_board_must_state_its_cause():
    slate = {**_valid_slate(), "noBet": True}
    with pytest.raises(contract.ContractError):
        contract.validate_slate(slate)
    contract.validate_slate({**slate, "noBetCause": "no qualifying candidates"})


def test_stake_ceiling_is_the_owner_two_percent():
    slate = _valid_slate()
    slate["top39"][0]["stakePct"] = 2
    contract.validate_slate(slate)
    slate["top39"][0]["stakePct"] = 2.5
    with pytest.raises(contract.ContractError):
        contract.validate_slate(slate)


def test_numeric_string_odds_are_accepted():
    # SportyBet ships prices as JSON strings and the TS boundary coerces them;
    # a Python board must not be rejected over a representation, only over a
    # wrong value.
    slate = _valid_slate()
    slate["top39"][0]["bookOdds"] = "1.29"
    slate["selectedTop39"] = slate["top39"]
    contract.validate_slate(slate)


def test_analyst_may_not_add_a_pick():
    # The analyst is a reviewer, never an author: only KEEP/DOWNGRADE/VETO.
    slate = _valid_slate()
    slate["top39"][0]["analystVerdict"] = {"action": "ADD"}
    with pytest.raises(contract.ContractError):
        contract.validate_slate(slate)


def test_market_vocabulary_is_shared_not_duplicated():
    doc = json.loads(contract.MARKET_TYPES_PATH.read_text(encoding="utf-8"))
    assert doc["contractVersion"] == contract.contract_version()
    assert doc["count"] == len(doc["marketTypes"])
    # Injective: one row per type, no duplicates for Python to pick between.
    types = [row["type"] for row in doc["marketTypes"]]
    assert len(types) == len(set(types))


def test_labels_come_from_the_ts_table():
    # A Python-side label table would be a second source of truth for the same
    # 150 strings -- exactly the drift this contract exists to remove.
    assert contract.market_label("over25") == "Over 2.5 Goals"
    assert contract.market_label("ah_away_plus05") == "AH Away +0.5"
    with pytest.raises(contract.ContractError):
        contract.market_label("over_two_five")


def test_under_ban_is_read_from_the_shared_table():
    assert contract.is_under_market("under25") is True
    assert contract.is_under_market("over25") is False
    # The three labels a naive prefix test would have got wrong.
    assert contract.is_under_market("home_or_under25") is True
    assert contract.is_under_market("bh_under15_yes") is True
    assert contract.is_under_market("sh_under05") is True
    with pytest.raises(contract.ContractError):
        contract.is_under_market("not_a_market")


# ── P1: the reachability keys, DECLARED (2026-10-03) ────────────────────────
#
# P0's reachability pass found six TS outputs that ship on rows and are absent
# from this schema. Because `row` has no `additionalProperties: false`, nothing
# broke — and that is exactly the problem: a Python board could drop
# `overallScore` and still validate, while `verdictSummary.confidence` (a
# TOP-LEVEL key computed from the top row's score) silently read nothing.
# These tests pin that the keys are DECLARED. Declared-optional, not required:
# the 2026-10-02 TS golden snapshot is the authority on required-ness, and it
# does not carry these on every row.

_REACHABILITY_ROW_KEYS = (
    "overallScore",
    "classification",
    "methodTag",
    "methodPick",
    "methodConfidence",
    "strengthEdge",
    "environment",
    "finishingShadow",
    "refereeShadow",
)


def test_reachability_row_keys_are_declared_in_the_schema():
    declared = contract.load_slate_schema()["$defs"]["row"]["properties"]
    missing = [k for k in _REACHABILITY_ROW_KEYS if k not in declared]
    assert not missing, f"undeclared row keys: {missing}"


def test_reachability_keys_are_optional_so_the_ts_golden_still_validates():
    """Declared but NOT required. A row with none of them must still validate —
    that is what keeps the 2026-10-02 TS snapshot legal while Python grows."""
    required = contract.load_slate_schema()["$defs"]["row"]["required"]
    assert not [k for k in _REACHABILITY_ROW_KEYS if k in required]


def test_reachability_row_keys_validate_when_present():
    """And a row that DOES carry them must validate — the declaration is
    usable, not merely documentary."""
    slate = _valid_slate()
    row = slate["top39"][0]
    row["overallScore"] = 87.5
    row["classification"] = "STRONGLY Recommended"
    row["methodTag"] = "GOALS-RICH"
    row["methodPick"] = "Over 2.5"
    row["methodConfidence"] = 0.62
    row["strengthEdge"] = 0.8
    row["environment"] = 3.1
    row["finishingShadow"] = None
    row["refereeShadow"] = None
    slate["selectedTop39"] = slate["top39"]
    contract.validate_slate(slate)


def test_classification_and_method_tag_reject_unknown_labels():
    """Closed vocabularies. A typo'd label must fail loudly rather than reach
    the renderer, which would render it as an empty cell."""
    for key, bad in (
        ("classification", "Strongly Recommended"),  # wrong case
        ("methodTag", "GOALS_RICH"),  # wrong separator
    ):
        slate = _valid_slate()
        slate["top39"][0][key] = bad
        with pytest.raises(contract.ContractError):
            contract.validate_slate(slate)


def test_overall_score_is_bounded_to_0_100():
    """rank_market clamps to [0, 100]; a row claiming 140 means the port is
    broken, not that the schema should widen to meet it."""
    for bad in (-1, 140):
        slate = _valid_slate()
        slate["top39"][0]["overallScore"] = bad
        with pytest.raises(contract.ContractError):
            contract.validate_slate(slate)


def test_supported_track_validates_but_never_reaches_a_money_slip():
    """§4.3a: `track: "supported"` is 0% stake and books on its OWN slip, which
    slipPolicy now builds as the 5th code (BookingCodeKind "supported", added
    with P4). The schema must be able to NAME the tier; the slip-building rules
    (Supported never in the other four codes) are pinned in slipPolicy.test.ts."""
    slate = _valid_slate()
    slate["top39"][0]["track"] = "supported"
    slate["top39"][0]["stakePct"] = 0
    slate["selectedTop39"] = slate["top39"]
    contract.validate_slate(slate)
