"""Phase 5 tests: calibration panel is report-only (owner rule 8)."""
from __future__ import annotations

from .calibration_report import build_calibration_panel


def _row(family="value", p=0.6, result="W", market=None):
    r = {"family": family, "p_ship": p, "result": result}
    if market is not None:
        r["marketType"] = market
    return r


def test_thin_cell_is_insufficient_and_invents_no_multiplier():
    rows = [_row("value", p=0.6, result="W") for _ in range(5)]
    panel = build_calibration_panel(rows, min_rows=30)
    cell = panel["value"]
    assert cell["n"] == 5
    assert cell["verdict"] == "insufficient"
    assert cell["shadow_multiplier"] is None
    assert cell["appliedToStakes"] is False


def test_sufficient_cell_math_is_exact():
    # 30 rows: p_ship alternates 0.5/0.7 -> claimed 0.6; 18 W / 12 L -> realised 0.6.
    rows = [
        _row("banker", p=0.5 if i % 2 == 0 else 0.7, result="W" if i < 18 else "L")
        for i in range(30)
    ]
    panel = build_calibration_panel(rows, min_rows=30)
    cell = panel["banker"]
    assert cell["n"] == 30
    assert cell["verdict"] == "sufficient"
    assert cell["claimed"] == 0.6
    assert cell["realised"] == 18 / 30
    assert cell["shadow_multiplier"] == (18 / 30) / 0.6
    assert cell["appliedToStakes"] is False


def test_empty_input_is_an_empty_panel_not_a_crash():
    assert build_calibration_panel([], min_rows=30) == {}
    assert build_calibration_panel(None, min_rows=30) == {}


def test_unknown_family_is_carried_not_dropped():
    rows = [_row("mystery", p=0.55, result="W") for _ in range(3)]
    panel = build_calibration_panel(rows, min_rows=30)
    assert "mystery" in panel
    assert panel["mystery"]["n"] == 3
    assert panel["mystery"]["verdict"] == "insufficient"


def test_market_bucket_present_when_market_field_exists():
    rows = [_row("value", p=0.6, result="W", market="over25") for _ in range(3)]
    panel = build_calibration_panel(rows, min_rows=30)
    assert panel["value"]["n"] == 3
    assert panel["market:over25"]["n"] == 3
