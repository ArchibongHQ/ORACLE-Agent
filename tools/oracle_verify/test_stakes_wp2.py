# §11.2 / WP-2.1 (2026-10-19.3): the displayed stake is re-derived, not trusted.
"""Verifier stake re-derivation tests (WP-2.1)."""
from __future__ import annotations

import pytest

from tools.oracle_verify import stakes as ST


def test_supported_banker_and_pivot_are_flat():
    assert ST.display_stake(0.7, 0.0, 1.9, "supported", False, 0.1, 0.0) == 0.0
    assert ST.display_stake(0.7, 0.0, 1.9, "banker", False, 0.1, 0.0) == 0.5
    assert ST.display_stake(0.7, 0.0, 1.9, "value", True, 0.1, 0.0) == 0.25


def test_value_is_half_kelly_capped_at_two_percent():
    # p_gate 0.60, no push, odds 1.90: kelly = (0.60*0.9 - 0.40)/0.90 = 0.15556;
    # half Kelly = 0.07778 -> 7.78% of bankroll, shown at the 2% cap.
    assert ST.display_stake(0.60, 0.0, 1.90, "value", False, 0.1, 0.0) == pytest.approx(2.0)
    # p_gate 0.55, odds 1.90: kelly = (0.55*0.9 - 0.45)/0.90 = 0.05;
    # half = 0.025 -> 2.5%, still capped at 2.
    assert ST.display_stake(0.55, 0.0, 1.90, "value", False, 0.1, 0.0) == pytest.approx(2.0)
    # p_gate 0.52, odds 1.90: kelly = (0.52*0.9 - 0.48)/0.90 = 0.0 -> 0%.
    assert ST.display_stake(0.52, 0.0, 1.90, "value", False, 0.1, 0.0) == 0.0


def test_ev_floor_zeroes_the_stake():
    assert ST.display_stake(0.80, 0.0, 2.0, "value", False, -0.01, 0.0) == 0.0
    assert ST.display_stake(0.80, 0.0, 2.0, "banker", False, -0.01, 0.0) == 0.0


def test_push_is_a_refund_not_a_loss():
    # p_win = 0.6*0.8 = 0.48, p_push 0.2, odds 1.8:
    # kelly = (0.48*0.8 - 0.32)/0.8 = 0.08; half = 0.04 -> 4%, capped 2.
    assert ST.push_aware_kelly(0.48, 0.2, 1.8) == pytest.approx(0.08)
    assert ST.display_stake(0.6, 0.2, 1.8, "value", False, 0.06, 0.0) == pytest.approx(2.0)


def test_check_row_reads_the_stamped_pick_gate_fields():
    row = {"stake_pct": 0.5, "odds": 1.9, "p_push": 0.0, "track": "banker", "is_pivot": False,
           "method": {"p_gate": 0.7, "ev_pick": 0.1}}
    assert ST.check_row(row, 0.0) == (0.5, 0.5)
    row["stake_pct"] = 1.0
    assert ST.check_row(row, 0.0) == (0.5, 1.0)
    # A row without the stamped gate fields is `na`, never a pass or a fail.
    row["method"] = {}
    assert ST.check_row(row, 0.0) == (None, 1.0)
