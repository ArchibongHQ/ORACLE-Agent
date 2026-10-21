"""P1 — one policy, enumerated derogations (2026-10-22).

The repo has ONE admission policy: ``evidence_engine.admission()`` (evidence-only,
the shipped default via ``run.py``'s ``selection_mode()`` dispatch). Two legacy
boards still carry their own gates:

  * ``selection.py``   -- a PORT of ``packages/engine/src/marketsV3/selectionV3.ts``
  * ``oracle_indep_run.py`` -- the legacy independent runner's Top-39 board

Those gates are pinned on both sides of the port and by
``tools/test_shared_tunables.py``, so they cannot be deleted to "match" the
shipped policy. What this file pins instead:

  1. where the two agree, the legacy constant is READ FROM the policy (no second
     declaration exists anywhere);
  2. where they differ, the departure is a named entry in
     ``LEGACY_DEROGATIONS`` whose recorded ``shipped`` value is re-checked
     against the LIVE policy table, so drift fails the build;
  3. the derogation SET IS CLOSED -- adding a gate means editing this file;
  4. the shipped policy cannot adjudicate DC / DNB / AH / 1X2 at all, which is
     why it is not wired in as a hard gate on the legacy board (it would empty
     those rows, not tighten them);
  5. one row per fixture is the rule for the BOARD as well as for a slip;
  6. the 2026-10-20 reference replay contract is untouched.

    python -m pytest tools/oracle_engine/test_selection_gates.py -q
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest

from . import evidence_engine as P
from . import oracle_indep_run as R
from . import selection as S

_PY_DIR = Path(__file__).resolve().parent

#: The closed derogation set. Adding a legacy gate means adding it here, which
#: means a reader is told, in one place, that it is NOT the shipped policy.
#: "equal" = the value matches the policy on purpose; "derogation" = it does not.
EXPECTED_SELECTION_DEROGATIONS = {
    "value_max_divergence_pp": "derogation",
    "value_min_edge_pp": "derogation",
    "value_ev_floor_bands": "derogation",
    "banker_min_edge_pp": "derogation",
    "banker_max_divergence_pp": "derogation",
    "value_max_market_margin": "derogation",
    "banker_max_market_margin": "derogation",
    "banker_min_prob": "derogation",
    "min_shippable_odds": "derogation",
    "s4_max_per_league_family": "derogation",
    "one_x_two_min_model_p": "derogation",
    "one_x_two_min_dqs": "derogation",
    "od1_banker_ev_tolerance": "derogation",
    "banker_min_corroboration_n": "derogation",
    "banker_min_data_sources": "derogation",
}

EXPECTED_RUN_DEROGATIONS = {
    "max_picks": "equal",
    "max_per_fixture": "equal",
    "max_per_league": "derogation",
    "min_market_depth": "derogation",
    "min_edge": "derogation",
    "min_ev": "derogation",
    "max_divergence": "derogation",
    "min_prob": "derogation",
}

#: The shipped policy's parameter table, frozen. If a policy number moves, this
#: fails and the reference replay has to be re-baselined deliberately -- not by
#: discovering it in a diff.
FROZEN_POLICY = {
    "minP": 0.50,
    "minPrice": 1.05,
    "minEdge": 0.0,
    "minEv": 0.0,
    "maxBoard": 39,
    "maxPerLeague": 10,
    "teamO05MinPrice": 1.0,
    "teamO05MinEv": 0.02,
    "minIndependentFamilies": 2,
}

#: The legacy board's numbers, frozen. A "consolidation" that quietly moves one
#: of these changes a board nobody asked it to change.
FROZEN_LEGACY = {
    "selection": {
        "VALUE_MIN_PROB": 0.50,
        "VALUE_MIN_EDGE_PP": 0.015,
        "VALUE_MAX_DIVERGENCE_PP": 0.15,
        "VALUE_EV_FLOOR_BANDS": ((1.15, 1.4, 0.01), (1.4, 2.0, 0.02), (2.0, 3.5, 0.035)),
        "VALUE_MAX_MARKET_MARGIN": 0.12,
        "BANKER_MIN_PROB": 0.78,
        "BANKER_MIN_EDGE_PP": 0.01,
        "BANKER_MAX_DIVERGENCE_PP": 0.10,
        "BANKER_MAX_MARKET_MARGIN": 0.10,
        "MIN_SHIPPABLE_ODDS": 1.15,
        "S4_BOARD_CEILING": 39,
        "S4_MAX_PER_LEAGUE_FAMILY": 6,
        "ONE_X_TWO_MIN_DQS": 70.0,
        "ONE_X_TWO_MIN_MODEL_P": 0.50,
        "OD1_BANKER_EV_TOLERANCE": -0.005,
        "BANKER_MIN_CORROBORATION_N": 5,
        "BANKER_MIN_DATA_SOURCES": 2,
    },
    "run": {
        "MAX_PICKS": 39,
        "MAX_PER_FIXTURE": 1,
        "MAX_PER_LEAGUE": 8,
        "MIN_MARKET_DEPTH": 60,
        "MIN_EDGE": 0.020,
        "MIN_EV": 0.020,
        "MAX_DIVERGENCE": 0.15,
        "MIN_PROB": 0.55,
    },
}


def _value_of(module, key: str, entry: dict):
    """selection.py DERIVES its constants from the registry; oracle_indep_run.py
    ANNOTATES bare literals with one (three of them are pinned as text by
    tools/test_shared_tunables.py). Support both shapes."""
    if "value" in entry:
        return entry["value"]
    return getattr(module, entry["const"])


# --- 1. the policy is named, singular and reachable -------------------------
def test_shipped_policy_is_the_single_declared_policy():
    assert S.SHIPPED_ADMISSION == "evidence_engine.admission()"
    assert callable(P.admission)
    # selection.py exposes the live table, not a copy of it. A copy would be the
    # exact defect this file exists to prevent.
    assert S.SHIPPED_POLICY is P.DEFAULT_PARAMS
    assert R.SHIPPED_POLICY is P.DEFAULT_PARAMS


def test_policy_table_is_frozen():
    for name, value in FROZEN_POLICY.items():
        assert P.DEFAULT_PARAMS[name] == value, f"{name} moved in the shipped policy"


def test_policy_equal_constants_are_read_from_the_policy():
    """VALUE_MIN_PROB (0.50) and the 39 ceiling are shared, so they are read,
    never re-typed. Re-typing them is how the two policies started to drift."""
    assert S.VALUE_MIN_PROB == float(P.DEFAULT_PARAMS["minP"])
    assert S.S4_BOARD_CEILING == int(P.DEFAULT_PARAMS["maxBoard"])


def test_no_legacy_gate_is_declared_as_a_bare_literal_in_selection():
    src = (_PY_DIR / "selection.py").read_text(encoding="utf-8")
    for name in sorted(FROZEN_LEGACY["selection"]):
        assert not re.search(rf"^{name}\s*=\s*[-0-9(]", src, re.M), (
            f"{name} is a bare literal again -- declare it in LEGACY_DEROGATIONS"
        )


def test_the_g1_divergence_rule_is_declared_exactly_once():
    """0.15 used to be typed in both files. It now has one declaration."""
    src = (_PY_DIR / "oracle_indep_run.py").read_text(encoding="utf-8")
    assert len(re.findall(r"^MAX_DIVERGENCE\s*=", src, re.M)) == 1
    assert "MAX_DIVERGENCE = _SELECTION_DEROGATIONS" in src
    assert S.VALUE_MAX_DIVERGENCE_PP == _value_of(
        S, "value_max_divergence_pp", S.LEGACY_DEROGATIONS["value_max_divergence_pp"]
    )


# --- 2. the derogation set is closed and policy-checked --------------------
@pytest.mark.parametrize("module,attr,expected", [
    (S, "LEGACY_DEROGATIONS", EXPECTED_SELECTION_DEROGATIONS),
    (R, "LEGACY_DEROGATIONS", EXPECTED_RUN_DEROGATIONS),
])
def test_derogation_set_is_closed(module, attr, expected):
    declared = getattr(module, attr)
    assert set(declared) == set(expected), (
        "a legacy gate was added or removed without updating this pin -- that is "
        "the point: a new divergence from the shipped policy must be announced"
    )
    for key, entry in declared.items():
        assert entry.get("why"), f"{key} must say why it departs from the policy"
        assert "shipped" in entry, f"{key} must record the value it departs from"


@pytest.mark.parametrize("module", [S, R])
def test_recorded_policy_values_match_the_live_policy(module):
    """Every ``shipped`` number is re-derived from DEFAULT_PARAMS here. If the
    policy moves, the registry is stale and this fails."""
    live = {
        "minEdge": float(P.DEFAULT_PARAMS["minEdge"]),
        "minEv": float(P.DEFAULT_PARAMS["minEv"]),
        "minP": float(P.DEFAULT_PARAMS["minP"]),
        "minPrice": float(P.DEFAULT_PARAMS["minPrice"]),
        "maxBoard": int(P.DEFAULT_PARAMS["maxBoard"]),
        "maxPerLeague": int(P.DEFAULT_PARAMS["maxPerLeague"]),
    }
    legal = set(live.values()) | {1, None}
    for key, entry in module.LEGACY_DEROGATIONS.items():
        assert entry["shipped"] in legal, (
            f"{key} records shipped={entry['shipped']!r}, which is not a live "
            f"policy value ({sorted(v for v in live.values())}) nor 1/None"
        )
    # And the two values the policy genuinely= owns are exact.
    assert module.LEGACY_DEROGATIONS.get(
        "max_picks", {}).get("shipped", live["maxBoard"]) == live["maxBoard"]
    assert isinstance(live["maxBoard"], int) and live["maxBoard"] == 39


@pytest.mark.parametrize("module,expected", [
    (S, EXPECTED_SELECTION_DEROGATIONS),
    (R, EXPECTED_RUN_DEROGATIONS),
])
def test_each_entry_agrees_with_its_recorded_relation(module, expected):
    for key, relation in expected.items():
        entry = module.LEGACY_DEROGATIONS[key]
        value = _value_of(module, key, entry)
        if entry["shipped"] is None:
            # The policy has no such gate at all -> by definition a departure.
            assert relation == "derogation", key
            continue
        same = value == entry["shipped"]
        assert same is (relation == "equal"), (
            f"{key}: value {value!r} vs policy {entry['shipped']!r} is "
            f"{'equal' if same else 'a departure'}, but it is classified "
            f"{relation!r} in this file"
        )


# --- 3. the legacy values themselves must not move -------------------------
def test_legacy_gate_values_are_unchanged():
    for name, value in FROZEN_LEGACY["selection"].items():
        assert getattr(S, name) == value, f"selection.{name} moved"
    for name, value in FROZEN_LEGACY["run"].items():
        assert getattr(R, name) == value, f"oracle_indep_run.{name} moved"


# --- 4. why admission() is NOT a hard gate on the legacy board -------------
def test_shipped_policy_is_silent_on_dc_dnb_ah_1x2():
    """evidence_engine's universe is 13 goals / team-goals / BTTS kinds. Its own
    SPEC comment says the lambda split "cannot price 1X2 / AH / DC honestly", so
    ``admission()`` answers ``market_not_allowed`` for them. Wiring it in as a
    hard gate would therefore EMPTY those rows rather than tighten the board --
    which is the structural reason this consolidation is a registry, not a
    re-route. If the policy ever learns these markets, this test fails and the
    re-route becomes possible."""
    label = set(P.LABEL)
    assert label.isdisjoint({"dc_1x", "dc_x2", "dc_12", "dc12_and_over25"})
    assert label.isdisjoint({"dnb_home", "dnb_away"})
    assert not [k for k in label if k.startswith("ah_")]
    assert label.isdisjoint(S.ONE_X_TWO_TYPES)
    # ...and the gap is enumerated rather than remembered.
    assert set(S.POLICY_MARKET_GAP) == {
        "double_chance", "draw_no_bet", "asian_handicap", "match_result",
    }
    for family, market_types in S.POLICY_MARKET_GAP.items():
        assert market_types, family
        assert not (set(market_types) & label), family
    # Behavioural proof, not just a table read.
    verdict = P.admission({"kind": "dc_1x", "price": 1.80, "p": 0.60, "fair": 0.56})
    assert verdict["admitted"] is False
    assert "market_not_allowed" in verdict["reasons"]


# --- 5. one row per fixture: board AND slip, decided explicitly ------------
def test_max_per_fixture_is_one_for_the_board_too():
    """The open question in NEXT_AGENT.md ("may the BOARD show more than one row
    per fixture?") is answered by the shipped policy, not by taste: its value
    board is built with ``_one_per_fixture(...)``, so 1 is the rule for the board
    as well as for a slip. Only the ANALYSIS row set (``select()``'s admitted /
    bookable lists) may hold several rows per fixture. Nothing here changes that.
    """
    assert R.MAX_PER_FIXTURE == 1
    assert R.LEGACY_DEROGATIONS["max_per_fixture"]["shipped"] == 1
    # The shipped value board is one-per-fixture too -- assert on the code that
    # builds it, so a future "let the board show doubles" edit trips here.
    src = inspect.getsource(P.select)
    assert "value_rows = _one_per_fixture(" in src

    fixture = {
        "eventId": "E1", "home": "A", "away": "B", "league": "L",
        "rows": [
            {"kind": "over15", "admitted": True, "bookable": True, "ev": 0.05, "edge": 0.02, "p": 0.6},
            {"kind": "home_o05", "admitted": True, "bookable": True, "ev": 0.08, "edge": 0.03, "p": 0.7},
        ],
    }
    board_rows = P._one_per_fixture([fixture], bookable_only=True, key="ev")
    assert len(board_rows) == 1
    assert board_rows[0]["kind"] == "home_o05"     # EV ranks inside the tier
    # The analysis row set is NOT capped -- that is the distinction.
    assert len([r for r in fixture["rows"] if r["admitted"]]) == 2


# --- 6. the reference replay contract is untouched -------------------------
def test_reference_replay_contract_is_untouched():
    assert len(P.REFERENCE_2026_10_20_EVIDENCE) == 9
    assert P.REFERENCE_2026_10_20_EVIDENCE[6] == ("Stuttgart", "Atletico Madrid", "Under 3.5")
    assert P.METHOD_VERSION == "2026-10-21.1"
    assert P.MODEL_NAME == "evidence-only-raw-stats"
    assert P.MAX_BOARD == 39 and P.MIN_P == 0.50


def test_legacy_registry_does_not_shadow_the_policy_object():
    """``SHIPPED_POLICY`` is the live dict, not a copy. A copy is how a "single
    source of truth" quietly becomes two."""
    S.SHIPPED_POLICY["_probe_marker"] = True
    try:
        assert P.DEFAULT_PARAMS["_probe_marker"] is True
    finally:
        S.SHIPPED_POLICY.pop("_probe_marker", None)
    assert "_probe_marker" not in P.DEFAULT_PARAMS
