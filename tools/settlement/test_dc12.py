"""DC12 C6-C9 settlement mirror - offline, synthetic.

Leg grading unchanged (draw = loss, never a push); the engine's C1-C9 stamp is
preserved verbatim for the panel, which counts pass/fail/na per check.

Run: `python -m pytest tools/settlement/test_dc12.py -q`
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.settlement import directive, panel  # noqa: E402
from tools.settlement import grading  # noqa: E402
from tools.settlement.test_directive_settlement import cand, method, rec, results  # noqa: E402
from tools import settle_daily as sd  # noqa: E402


def test_dc12_grade_draw_is_loss_never_push():
    assert directive.dc12_grade(2, 1) == "W"
    assert directive.dc12_grade(0, 1) == "W"
    assert directive.dc12_grade(1, 1) == "L"
    assert directive.dc12_grade(0, 0) == "L"
    assert directive.dc12_grade(None, 1) is None
    assert directive.is_dc12_leg({"contract_market_type": "dc_12"})
    assert not directive.is_dc12_leg({"contract_market_type": "over25"})
    # through the real grader: draw loses, no push exists for dc_12
    mr_draw = grading.MatchResult(home_goals=1, away_goals=1)
    mr_home = grading.MatchResult(home_goals=2, away_goals=1)
    assert grading.grade_leg("dc_12", mr_draw, odds=1.5).outcome == "loss"
    assert grading.grade_leg("dc_12", mr_home, odds=1.5).outcome == "win"


def test_leg_spec_preserves_dc12_screen():
    scr = {"checks": {"C1": "pass", "C6": "fail", "C9": "na"}, "passed": False, "score": 1}
    c = cand("Double Chance Home or Away", "dc_12", tier="STRONG", dc12_screen=scr)
    s = directive.leg_spec(rec(1, c), c, "STRONG", method([]))
    assert s["row_extra"]["dc12_screen"]["checks"] == scr["checks"]
    assert s["row_extra"]["dc12_screen"]["passed"] is False
    # no screen -> no key (old rows stay valid)
    c2 = cand("Over 2.5", "over25", tier="STRONG")
    assert "dc12_screen" not in directive.leg_spec(rec(2, c2), c2, "STRONG", method([]))["row_extra"]


def test_panel_counts_c6_c9():
    rows = [
        {"result": "W", "p": 0.6, "fair": 0.5,
         "dc12_screen": {"checks": {"C6": "pass", "C7": "fail", "C8": "na", "C9": "pass"}}},
        {"result": "L", "p": 0.6, "fair": 0.5,
         "dc12_screen": {"checks": {"C6": "fail", "C7": "pass", "C8": "pass", "C9": "na"}}},
        {"result": "W", "p": 0.6, "fair": 0.5},
    ]
    counts = panel.dc12_screen_counts(rows)
    assert counts["C6"] == {"pass": 1, "fail": 1, "na": 0, "n": 2}
    assert counts["C8"] == {"pass": 1, "fail": 0, "na": 1, "n": 2}
    assert set(counts) == set(directive.DC12_CHECKS) == set(panel.DC12_CHECKS)
    assert panel.build_panel(rows)["dc12"] == counts


def test_dc12_slip_settles_draw_as_loss():
    scr = {"checks": {k: "pass" for k in directive.DC12_CHECKS}, "passed": True, "score": 9}
    w = cand("Double Chance Home or Away", "dc_12", odds=1.5, tier="STRONG", dc12_screen=scr)
    l = cand("Double Chance Home or Away", "dc_12", odds=1.5, tier="STRONG", dc12_screen=scr)
    m = method([rec(1, w), rec(2, l)],
               {"DC12": [{"eventId": "sr:match:1", "type_key": w["type_key"], "tier": "STRONG", "odds": 1.5},
                         {"eventId": "sr:match:2", "type_key": l["type_key"], "tier": "STRONG", "odds": 1.5}]})
    rep = sd.settle_method(m, "2026-10-09", recorded=results((1, (2, 1), (0, 0)), (2, (1, 1), (0, 0))))
    by = {r["eventId"]: r for r in rep["rows"]}
    assert by["sr:match:1"]["result"] == "W" and by["sr:match:2"]["result"] == "L"  # draw = loss
    assert all(r["result"] in ("W", "L") for r in rep["rows"])  # push n/a for dc_12
    dc = next(s for s in rep["slips"] if s["kind"] == "DC12")
    assert dc["verdict"] == "lost" and dc["n_lost"] == 1
