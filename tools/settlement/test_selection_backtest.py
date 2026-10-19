"""WS10 selection backtest: paired replay, floors, and the auto-flip block."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tools.oracle_engine import selection_score as SS
from tools.settlement import fit_method_state as F
from tools.settlement import selection_backtest as SB

PARAMS = json.loads((Path(__file__).resolve().parents[2] / "contract" / "method_params.json")
                    .read_text(encoding="utf-8"))


def _row(date="2026-10-11", event="sr:match:1", *, p=0.62, fair=0.55, odds=2.0,
         outcome=1, groups=None, is_pick=False, type_key="Over/Under Over 2.5"):
    return {
        "date": date,
        "eventId": event,
        "market_id": None,
        "type_key": type_key,
        "p": p,
        "fair": fair,
        "odds": odds,
        "push": 0.0,
        "outcome": outcome,
        "is_pick": is_pick,
        "selectable": True,
        "restricted": False,
        "cls": "G",
        "groups": groups or {"SeasonTable": "green", "Recent5": "green",
                             "H2H": "neutral", "Context": "neutral"},
    }


def _params(min_n=2, min_gain=0.0, min_roi=0.0, *, min_days=3, min_rows=1):
    p = copy.deepcopy(PARAMS)
    p["selection"]["auto_flip_min_n"] = min_n
    p["selection"]["auto_flip_min_logloss_gain"] = min_gain
    p["selection"]["auto_flip_min_roi"] = min_roi
    bars = p["selection"]["auto_flip_bars"]
    bars.update(min_days=min_days, min_rows=min_rows, min_logloss_gain=min_gain,
                min_roi=min_roi)
    return p


def test_legacy_groups_are_normalised():
    c = SB.candidate(_row(groups={"SeasonTable": "green", "H2H": "opposing", "Recent5": "neutral"}))
    assert c["green_groups"] == ["SeasonTable"]
    assert c["opposing_groups"] == ["H2H"]
    assert c["market_id"] == c["type_key"]      # early rows have no market_id
    assert c["edge"] == pytest.approx(0.07)
    assert c["ev"] > 0


def test_paired_backtest_writes_metrics_and_approves_only_at_all_floors():
    rows = [_row(date=f"2026-10-{d:02d}", event=f"sr:match:{d}", is_pick=True) for d in (11, 12, 13)]
    block = SB.backtest(rows, _params(min_n=2, min_gain=-1.0, min_rows=2), source_sha256="deadbeef")
    assert block is not None
    assert block["n"] == 3
    assert block["roi"] == pytest.approx(1.0)
    assert block["logloss_gain"] < 0.0     # p_sel is anchored to fair, so it is not the raw p
    assert block["approved"] is True
    assert block["dates"] == ["2026-10-11", "2026-10-12", "2026-10-13"]
    assert block["held_out"]["n"] == 1     # newest 30% of the three graded days
    assert block["data_window"] == {"start": "2026-10-11", "end": "2026-10-13"}
    assert block["data_sha256"] == "deadbeef"
    assert block["thresholds"]["min_rows"] == 2

    below_n = SB.backtest(rows, _params(min_n=4, min_gain=-1.0, min_rows=4), source_sha256="deadbeef")
    assert below_n is not None and below_n["approved"] is False

    below_roi = SB.backtest([_row(outcome=0)], _params(min_n=1, min_roi=0.0, min_days=0, min_rows=1),
                            source_sha256="deadbeef")
    assert below_roi is not None and below_roi["approved"] is False


def test_approval_needs_a_hash_and_a_held_out_part():
    rows = [_row(date=f"2026-10-{d:02d}", event=f"sr:match:{d}") for d in (11, 12, 13)]
    p = _params(min_gain=-1.0, min_rows=2)
    assert SB.backtest(rows, p, source_sha256=None)["approved"] is False
    # One graded day cannot be split: the held-out bar fails safe.
    one_day = [_row(date="2026-10-11", event=f"sr:match:{d}") for d in (1, 2, 3)]
    assert SB.backtest(one_day, _params(min_gain=-1.0, min_days=0, min_rows=1),
                       source_sha256="deadbeef")["approved"] is False


def test_unsettled_fixture_is_not_a_zero():
    assert SB.backtest([_row(outcome=None)], _params(min_n=1)) is None
    assert SB.backtest([], _params()) is None


def test_fit_state_includes_the_block_without_any_other_component(monkeypatch):
    block = {"approved": False, "n": 101, "logloss_gain": 0.007379, "roi": -0.022574}
    monkeypatch.setattr(SB, "backtest", lambda rows, params, state=None, source_sha256=None: block)
    state = F.fit_state([], _params())
    assert state is not None
    assert state["selection_backtest"] == block
    assert "recalibration" not in state and "benter" not in state


def _good_block():
    return {
        "approved": True, "n": 1600, "logloss_gain": 0.01, "roi": 0.02,
        "dates": [f"2026-10-{d:02d}" for d in range(1, 15)],
        "data_window": {"start": "2026-10-01", "end": "2026-10-14"},
        "data_sha256": "abc123",
        "held_out": {"logloss_gain": 0.01, "roi": 0.02},
        "thresholds": {"min_days": 14, "min_rows": 1500, "min_logloss_gain": 0.0,
                       "min_roi": 0.0, "require_held_out": True, "require_hash": True,
                       "stay_on": False},
    }


def test_auto_flip_reads_the_written_block_and_rechecks_every_bar():
    good = _good_block()
    try:
        SS.configure({"selection_backtest": good})
        assert SS.mode() == "two_objective"
        SS.configure({"selection_backtest": {**good, "roi": -0.01}})
        assert SS.mode() == "shadow"
        SS.configure({"selection_backtest": {**good, "n": 1499}})
        assert SS.mode() == "shadow"
        SS.configure({"selection_backtest": {**good, "dates": good["dates"][:13]}})
        assert SS.mode() == "shadow"
        SS.configure({"selection_backtest": {**good, "data_sha256": ""}})
        assert SS.mode() == "shadow"
        SS.configure({"selection_backtest": {**good, "held_out": {"logloss_gain": -0.01, "roi": 0.02}}})
        assert SS.mode() == "shadow"
        SS.configure({"selection_backtest": {**good, "approved": False}})
        assert SS.mode() == "shadow"
        # A corrupt block fails safe, never flip.
        SS.configure({"selection_backtest": {**good, "dates": None}})
        assert SS.mode() == "shadow"
    finally:
        SS.configure({})


def test_auto_flip_hysteresis_keeps_a_marginal_day_on_and_can_flip_back():
    good = _good_block()
    on = {**good, "thresholds": {**good["thresholds"], "min_logloss_gain": -0.005,
                                 "min_roi": -0.01, "stay_on": True}}
    # A marginal day would fail the strict bars but passes the relaxed ones.
    marginal = {**on, "logloss_gain": -0.004, "roi": -0.009,
                "held_out": {"logloss_gain": -0.004, "roi": -0.009}}
    try:
        SS.configure({"selection_backtest": marginal})
        assert SS.mode() == "two_objective"
        # The same numbers with the strict (not-on) bars flip it back.
        SS.configure({"selection_backtest": {**marginal, "thresholds": good["thresholds"]}})
        assert SS.mode() == "shadow"
    finally:
        SS.configure({})


def test_rank_R_is_a_true_off_switch(monkeypatch):
    good = _good_block()
    monkeypatch.setitem(SS._SEL, "mode", "rank_R")
    try:
        SS.configure({"selection_backtest": good})
        assert SS.mode() == "rank_R"
        assert SS.two_objective() is False
    finally:
        SS.configure({})


def test_write_block_preserves_existing_components(tmp_path):
    path = tmp_path / "method_state.json"
    path.write_text(json.dumps({"version": "x", "recalibration": {"R": {"a": 1.0}}}),
                    encoding="utf-8")
    block = {"approved": False, "n": 1, "logloss_gain": 0.0, "roi": 0.0}
    assert SB.write_block(path, block, _params()) is True
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["recalibration"] == {"R": {"a": 1.0}}
    assert doc["selection_backtest"] == block
