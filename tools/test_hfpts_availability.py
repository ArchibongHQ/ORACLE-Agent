"""Phase 2 availability adjustment (tools/hfpts_availability.py) and its wiring in hfpts_stats_story.analyse_fixture.

Run: python -m pytest tools/test_hfpts_availability.py -q -p no:cacheprovider
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_availability as A
from tools import hfpts_stats_story as S
from tools.hfpts_selection_engine import LAMBDA_CLAMP
from tools.test_hfpts_stats_story import row

CONTRACT = json.loads((Path(__file__).resolve().parents[1] / "contract" / "method_params.json").read_text(encoding="utf-8"))


def ev(home=None, away=None, **kw):
    av = {k: v for k, v in (("home", home), ("away", away)) if v is not None}
    return {"eventId": "1", "home": "Home FC", "away": "Away FC", "stats": {"availability": av} if av else {}, **kw}


# ------------------------------------------------------------------ neutral on missing / unknown data
@pytest.mark.parametrize("event", [
    {}, None, {"stats": {}}, ev(),
    {"availability": {"home": {"idx": 0.4, "keyPlayerPresent": 0}, "away": {"idx": 0.9, "keyPlayerPresent": 1}}},
    ev(home={"formation": "4-3-3"}, away={"missing": 3, "doubtful": 2}),        # no starter / top-scorer evidence
    ev(home={"missing_usual_starters": None}),
    {"liveInjuries": {"home": {"count": 2, "players": [{"name": "A Striker", "type": "doubtful"}]}},
     "stats": {"topGoals": {"home": {"top_scorer_name": "A Striker"}}}},           # doubtful is not out
])
def test_neutral_when_data_missing_or_unknown(event):
    av = A.availability_factors(event)
    assert av["home"] == 1.0 and av["away"] == 1.0 and av["applied"] is False


def test_one_baseline_absence_is_neutral():
    av = A.availability_factors(ev(home={"missing_usual_starters": 1}, away={"missing_usual_starters": 0}))
    assert (av["home"], av["away"], av["applied"]) == (1.0, 1.0, False)


# ------------------------------------------------------------------ direction
def test_missing_top_scorer_lowers_own_lambda_only():
    av = A.availability_factors(ev(home={"missing_usual_starters": 1, "missing_top_scorer": True},
                                   away={"missing_usual_starters": 0}))
    assert av["home"] == pytest.approx(1 - A.KEY_ATTACKER) and av["away"] == 1.0 and av["applied"]


def test_missing_starters_lower_own_and_raise_opponent_lambda():
    av = A.availability_factors(ev(home={"missing_usual_starters": 3}, away={"missing_usual_starters": 0}))
    assert av["home"] == pytest.approx((1 - A.STARTER_ATT) ** 2, abs=1e-4)          # 3 out, 1 baseline -> 2 excess
    assert av["away"] == pytest.approx((1 + A.STARTER_DEF) ** 2, abs=1e-4)
    assert av["home"] < 1.0 < av["away"]


def test_top_scorer_listed_out_in_live_injuries():
    e = {"liveInjuries": {"away": {"count": 1, "players": [{"name": "Big Nine\tInjured", "type": "out"}]}},
         "stats": {"topGoals": {"away": {"top_scorer_name": "Big Nine"}}}}
    av = A.availability_factors(e)
    assert av["away"] == pytest.approx(1 - A.KEY_ATTACKER) and av["home"] == 1.0
    assert av["reasons"]["away"]["src"] == "liveInjuries"


# ------------------------------------------------------------------ cap
def test_cap_enforced_and_never_wider_than_lambda_clamp():
    e = ev(home={"missing_usual_starters": 11, "missing_top_scorer": True}, away={"missing_usual_starters": 0})
    av = A.availability_factors(e)
    assert av["home"] == LAMBDA_CLAMP[0] and av["away"] == LAMBDA_CLAMP[1]          # own attack floor, leak ceiling
    assert av["reasons"]["home"]["capped"] and av["reasons"]["home"]["raw"] < LAMBDA_CLAMP[0]
    assert av["reasons"]["away"]["capped"] and av["reasons"]["away"]["raw"] > LAMBDA_CLAMP[1]
    both = A.availability_factors(ev(home={"missing_usual_starters": 11}, away={"missing_usual_starters": 11}))
    assert all(LAMBDA_CLAMP[0] <= both[s] <= LAMBDA_CLAMP[1] for s in ("home", "away"))
    wide = A.availability_factors(e, cap=[0.5, 2.0])
    assert wide["cap"] == list(LAMBDA_CLAMP) and wide["home"] >= LAMBDA_CLAMP[0]
    tight = A.availability_factors(e, cap=[0.97, 1.03])
    assert tight["home"] == 0.97


# ------------------------------------------------------------------ wiring in analyse_fixture
def _run(event, cfg=None):
    return S.analyse_fixture(event, [], row(), cfg or CONTRACT)


def test_analyse_fixture_applies_and_records_the_factor():
    base = _run(ev())
    hit = _run(ev(home={"missing_usual_starters": 1, "missing_top_scorer": True}, away={"missing_usual_starters": 0}))
    assert base["metrics"]["availability"]["applied"] is False
    m = hit["metrics"]
    assert m["availability"]["applied"] and m["availability"]["home"] == pytest.approx(0.94)
    assert m["goals_stats"][0] == pytest.approx(base["metrics"]["goals_stats"][0] * 0.94, abs=2e-4)
    assert m["goals_stats"][1] == pytest.approx(base["metrics"]["goals_stats"][1], abs=1e-9)
    assert m["availability"]["goals_before"][0] == pytest.approx(base["metrics"]["goals_stats"][0], abs=1e-4)


def test_contract_switch_off_is_neutral():
    cfg = json.loads(json.dumps(CONTRACT))
    cfg["slips"]["stats"]["availability_adjust"] = False
    base = _run(ev())
    off = _run(ev(home={"missing_usual_starters": 5, "missing_top_scorer": True}), cfg)
    assert off["metrics"]["availability"]["applied"] is False
    assert off["metrics"]["goals_stats"] == base["metrics"]["goals_stats"]


def test_evidence_line_only_when_applied():
    e = ev(home={"missing_usual_starters": 1, "missing_top_scorer": True}, away={"missing_usual_starters": 0})
    m = _run(e)["metrics"]
    lines = S.evidence_lines("GOALS", row(), e, m["goals"], m, None)
    assert [l for l in lines if l.startswith("Availability:")] == \
        ["Availability: expected goals Home FC x0.94, Away FC x1.00 (Home FC top scorer out; Home FC 1 usual starter(s) out)"]
    m0 = _run(ev())["metrics"]
    assert not [l for l in S.evidence_lines("GOALS", row(), ev(), m0["goals"], m0, None) if l.startswith("Availability")]


def test_contract_carries_switch_and_cap():
    st = CONTRACT["slips"]["stats"]
    assert st["availability_adjust"] is True and st["availability_cap"] == [0.9, 1.1]
    assert "availability_adjust" in st["_doc"]
