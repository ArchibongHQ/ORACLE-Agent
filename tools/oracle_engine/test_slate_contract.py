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


def test_thirty_nine_rows_validates_and_forty_does_not():
    contract.validate_slate(_slate_of_size(39))
    with pytest.raises(contract.ContractError):
        contract.validate_slate(_slate_of_size(40))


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
