"""Tests for report-only shadow fields (ports finishingRegression.test.ts and
refereeCardsShadow.test.ts, plus report-only / no-mutation guarantees)."""
from __future__ import annotations

import copy
import math

import pytest

from . import shadow_fields as S

F = S.shadow_finishing_regression
R = S.shadow_referee_cards


# ── shadowFinishingRegression ────────────────────────────────────────────────
def test_fin_no_npxg_coverage():
    assert F(home_scored_per90=1.8, away_scored_per90=1.2)["candidates"] == []


def test_fin_actual_missing():
    assert F(home_npxgf=1.5)["candidates"] == []


def test_fin_npxg_non_positive():
    assert F(home_npxgf=0, home_scored_per90=1.5)["candidates"] == []


def test_fin_overperformance():
    c = F(home_npxgf=1.0, home_scored_per90=2.0)["candidates"]
    assert len(c) == 1
    assert c[0] == {"side": "home", "npxgf": 1.0, "actualScoredPer90": 2.0,
                    "ratio": 2.0, "direction": "overperforming"}


def test_fin_underperformance():
    c = F(away_npxgf=1.0, away_scored_per90=0.5)["candidates"]
    assert len(c) == 1 and c[0]["side"] == "away" and c[0]["direction"] == "underperforming"


def test_fin_under_threshold_not_flagged():
    assert F(home_npxgf=1.0, home_scored_per90=1.1)["candidates"] == []


def test_fin_sides_independent():
    c = F(home_npxgf=1.0, home_scored_per90=2.0, away_npxgf=1.0, away_scored_per90=0.5)["candidates"]
    assert sorted(x["side"] for x in c) == ["away", "home"]


def test_fin_custom_threshold():
    assert F(home_npxgf=1.0, home_scored_per90=1.1,
             threshold_pct=S.FINISHING_REGRESSION_THRESHOLD_DEFAULT)["candidates"] == []
    tighter = F(home_npxgf=1.0, home_scored_per90=1.1, threshold_pct=0.05)
    assert len(tighter["candidates"]) == 1 and tighter["thresholdPct"] == 0.05


def test_fin_nonfinite_and_strings_rejected():
    assert F(home_npxgf=math.nan, home_scored_per90=2.0)["candidates"] == []
    assert F(home_npxgf=1.0, home_scored_per90=math.inf)["candidates"] == []
    assert F(home_npxgf="1.0", home_scored_per90=2.0)["candidates"] == []


def test_fin_format_null_without_candidates():
    assert S.format_finishing_regression_shadow("Arsenal vs Chelsea", F()) is None


def test_fin_format_single_side():
    line = S.format_finishing_regression_shadow("Arsenal vs Chelsea", F(home_npxgf=1.0, home_scored_per90=2.0))
    assert "Arsenal vs Chelsea" in line and "home overperforming npxG" in line
    assert "not applied" in line and "by 100%" in line and "2.00 actual vs 1.00 npxG" in line


def test_fin_format_both_sides():
    line = S.format_finishing_regression_shadow(
        "Arsenal vs Chelsea",
        F(home_npxgf=1.0, home_scored_per90=2.0, away_npxgf=1.0, away_scored_per90=0.5))
    assert "home overperforming" in line and "away underperforming" in line


# ── shadowRefereeCards ───────────────────────────────────────────────────────
def test_ref_missing_inputs():
    assert R(referee_cards_rate=4.0) is None
    assert R(model_cards_mean=4.0) is None


def test_ref_non_positive():
    assert R(0, 4.0) is None and R(-1, 4.0) is None
    assert R(4.0, 0) is None


def test_ref_non_finite():
    assert R(math.nan, math.inf) is None


def test_ref_below_threshold():
    assert R(4.0, 4.3) is None


def test_ref_stricter():
    r = R(4.0, 5.0)
    assert r["direction"] == "stricter"
    assert r["ratio"] == pytest.approx(1.25, abs=1e-5)
    assert r["deviationPct"] == pytest.approx(0.25, abs=1e-5)
    assert set(r) == {"modelCardsMean", "refereeCardsRate", "ratio", "deviationPct", "direction"}


def test_ref_lenient():
    r = R(4.0, 3.0)
    assert r["direction"] == "lenient" and r["deviationPct"] == pytest.approx(0.25, abs=1e-5)


def test_ref_custom_threshold():
    assert R(4.0, 4.3, 0.05) is not None
    assert R(4.0, 4.3, S.REFEREE_CARDS_SHADOW_THRESHOLD_DEFAULT) is None


def test_ref_threshold_at_or_just_above():
    assert R(4.0, 4.61) is not None


def test_ref_format_null():
    assert S.format_referee_cards_shadow("Arsenal vs Chelsea", "Anthony Taylor", None) is None


def test_ref_format_line():
    line = S.format_referee_cards_shadow("Arsenal vs Chelsea", "Anthony Taylor", R(4.0, 5.0))
    for s in ("Arsenal vs Chelsea", "Anthony Taylor", "stricter", "25%", "not applied"):
        assert s in line


def test_ref_format_unknown_name():
    assert "referee" in S.format_referee_cards_shadow("Arsenal vs Chelsea", None, R(4.0, 5.0))


# ── ev adapters + report-only guarantee ──────────────────────────────────────
def _ev() -> dict:
    return {
        "home": "Arsenal", "away": "Chelsea",
        "xg": {"home": {"npxgf": 1.0}, "away": {"npxgf": 1.2}},
        "stats": {
            "scoringConceding": {"home": {"matches": 10, "scored_avg": 2.0},
                                 "away": {"matches": 2, "scored_avg": 9.0}},  # thin sample -> goals block
            "goals": {"home": {"avg_scored": 1.0}, "away": {"avg_scored": 0.6}},
            "disciplinary": {"home": {"yellow_avg": 2.0, "red_avg": 0.1},
                             "away": {"yellow_avg": 1.9}},
            "referee": {"name": "Anthony Taylor", "cardsRate": 5.0},
        },
    }


def _row() -> dict:
    return {"eventId": "e1", "home": "Arsenal", "away": "Chelsea", "pick": "Over 2.5",
            "p": 0.55, "odds": 1.9, "stakePct": 1.0, "ev": 0.045}


def test_adapter_finishing_from_ev():
    r = S.finishing_shadow(_ev())
    sides = {c["side"]: c for c in r["candidates"]}
    assert sides["home"]["ratio"] == 2.0 and sides["home"]["direction"] == "overperforming"
    assert sides["away"]["direction"] == "underperforming"  # 0.6 vs 1.2 (thin venue sample ignored)


def test_adapter_recent_goals_blend():
    ev = _ev()
    ev["stats"]["recentGoals"] = {"home": {"scored_avg": 1.0}}
    # 1.0*0.6 + 2.0*0.4 = 1.4 vs npxg 1.0 -> 40% over
    c = S.finishing_shadow(ev)["candidates"][0]
    assert c["side"] == "home" and c["actualScoredPer90"] == pytest.approx(1.4)


def test_adapter_referee_from_ev():
    r = S.referee_shadow(_ev())
    assert r["modelCardsMean"] == pytest.approx(4.0)  # 2.1 + 1.9, unadjusted
    assert r["direction"] == "stricter" and r["refereeCardsRate"] == 5.0


def test_adapter_not_computed_is_none():
    assert S.referee_shadow({}) is None
    assert S.referee_shadow({"stats": {"disciplinary": _ev()["stats"]["disciplinary"]}}) is None  # no referee
    ev = _ev()
    del ev["stats"]["referee"]["name"]
    assert S.referee_shadow(ev) is None  # TS requires a referee name
    assert S.finishing_shadow({}) == {"thresholdPct": 0.25, "candidates": []}


def test_inputs_not_mutated_and_only_shadow_dict_returned():
    ev, row = _ev(), _row()
    ev0, row0 = copy.deepcopy(ev), copy.deepcopy(row)
    out = S.shadow_fields(ev, row)
    assert set(out) == {"finishingShadow", "refereeShadow"}
    assert ev == ev0 and row == row0
    for k in ("pick", "p", "odds", "stakePct", "ev"):
        assert k not in out
    assert S.finishing_shadow(ev, row) == out["finishingShadow"]
    assert S.referee_shadow(ev, row) == out["refereeShadow"]
    assert ev == ev0 and row == row0
    # returned dicts are fresh objects, not aliases of the inputs
    assert out["finishingShadow"] is not ev["xg"]


def test_deterministic():
    assert S.shadow_fields(_ev(), _row()) == S.shadow_fields(_ev(), _row())
