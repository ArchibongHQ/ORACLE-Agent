"""Evidence-led line pick and fixture ranking (owner 2026-11-24): the data's margin over the price decides,
not the safest chance. ORACLE_STATS_RANK=chance restores the earlier rule."""
import pytest

from tools import hfpts_slips_stats as SS
from tools import hfpts_stats_story as ST


def leg(key, p, raw, fair, event="e1", tier=0):
    return {"eventId": event, "key": key, "p_stats": p, "p_stats_raw": raw, "p_fair": fair,
            "delta_p": round(p - fair, 6), "data_tier": tier}


SAFE = leg("U5", 0.95, 0.95, 0.94)       # very likely, no margin over the price
OVER = leg("O2.5", 0.62, 0.70, 0.58)     # less likely, the data beats the price by 12 pts


def test_best_line_prefers_margin_over_safety(monkeypatch):
    monkeypatch.delenv("ORACLE_STATS_RANK", raising=False)
    assert ST.best_line([SAFE, OVER], 0.03)["key"] == "O2.5"


def test_best_line_chance_mode_is_the_rollback(monkeypatch):
    monkeypatch.setenv("ORACLE_STATS_RANK", "chance")
    assert ST.best_line([SAFE, OVER], 0.03)["key"] == "U5"


def test_best_line_empty_and_no_fair_price(monkeypatch):
    monkeypatch.delenv("ORACLE_STATS_RANK", raising=False)
    assert ST.best_line([], 0.03) is None
    nofair = {"eventId": "e1", "key": "X", "p_stats": 0.7, "p_stats_raw": None, "p_fair": None, "delta_p": None}
    assert ST.evidence_edge(nofair) == -1.0
    assert ST.best_line([nofair, OVER], 0.03)["key"] == "O2.5"


def test_rank_key_orders_fixtures_by_margin(monkeypatch):
    monkeypatch.delenv("ORACLE_STATS_RANK", raising=False)
    a, b = dict(SAFE, eventId="a"), dict(OVER, eventId="b")
    assert sorted([a, b], key=SS.rank_key)[0]["eventId"] == "b"
    monkeypatch.setenv("ORACLE_STATS_RANK", "chance")
    assert sorted([a, b], key=SS.rank_key)[0]["eventId"] == "a"


def test_data_tier_still_comes_first(monkeypatch):
    monkeypatch.delenv("ORACLE_STATS_RANK", raising=False)
    full = dict(SAFE, eventId="a", tier=0, data_tier=0)
    thin = dict(OVER, eventId="b", data_tier=1)
    assert sorted([thin, full], key=SS.rank_key)[0]["eventId"] == "a"


def test_gate_floor_is_half_by_default():
    sc = dict(ST.DEFAULT_STATS)
    ok = leg("O3", 0.52, 0.60, 0.50)
    low = leg("O3", 0.45, 0.50, 0.44)
    ok["story"] = low["story"] = "GOALS"
    assert ST.gate_ok(ok, sc) and not ST.gate_ok(low, sc)
