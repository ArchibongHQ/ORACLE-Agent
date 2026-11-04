"""[intel §7 Phase 6] The four golden fixtures — the request verbatim, as an acceptance matrix.

The plan's own note is the important part: *"the engine is not required to reproduce the
transcript's percentage, only the verdict, the market and the ordering. Reproducing a
number the transcript never derived would be fitting noise."* So each test below asserts
one of those three, never a support value.

**Scope, stated honestly.** The four fixtures are real sidecar events, but the sidecar
itself is not committed, so this file pins the DECISION layer — `is_eligible`,
`_stamp_intel`, `k_f` and `_intel_verdict` — against the transcript's stated evidence,
using candidate pools that mirror the markets each fixture was argued over. Full
end-to-end pricing of the four runs needs the archived sidecar; what these runs produced
is recorded in ``docs/evidence/fixture_intel/phase6.json``.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from . import directive_select as D

GOLDEN = Path(__file__).resolve().parent / "fixtures" / "intel_golden_4.json"
DOC = json.loads(GOLDEN.read_text(encoding="utf-8"))
CASES = {c["fixture"]: c for c in DOC["fixtures"]}
A4 = ["Season", "Recent5", "H2H", "Table"]


class _Block:
    def __init__(self, payload: dict):
        self.status = payload["status"]
        self.is_complete = payload["status"] == "complete"
        self.alignment = payload["alignment"]


class _IC:
    def __init__(self, payload: dict):
        self.payload = payload

    def parse_intel(self, ev):
        payload = ev.get("intel") if isinstance(ev, dict) else None
        return _Block(payload) if isinstance(payload, dict) else None

    def support_of(self, _blk, mid):
        return (self.payload["alignment"].get(mid) or {}).get("support")

    def contradicted_of(self, _blk, mid):
        return bool((self.payload["alignment"].get(mid) or {}).get("contradicted"))

    def alignment_status(self, _blk, mid):
        return (self.payload["alignment"].get(mid) or {}).get("status", "na")


def _cand(market_id: str, type_key: str, *, edge: float, support: float | None = None) -> dict:
    """A candidate shaped like `market_scorer`'s output for the fields selection reads."""
    c = dict(type_key=type_key, cat=type_key.split(" ")[0], side=type_key, green=list(A4),
             applicable=list(A4), opposing=[], edge=edge, p=0.6, fair=0.6 - edge, odds=1.8,
             restricted=False, selectable=True, market_id=market_id, p_vote=0.6, edge_vote=edge,
             green_groups=list(A4), group_share=1.0, floor_ok=True, sop_ok=True,
             direction_ok=True, team_gate_ok=True, share=1.0)
    if support is not None:
        c["intelSupport"] = support
    return c


def _rec(case: dict) -> dict:
    return dict(eventId=case["eventId"], labels=dict(goal_rich=False, senior=True),
                dq=dict(score=1.0), intel=case["intel"])


def _setup(monkeypatch, case: dict):
    monkeypatch.setattr(D, "_intel_cfg",
                        lambda: {"enabled": True, "gate": "on", "rank": "tiebreak",
                                 "support_min": 60})
    monkeypatch.setattr(D, "_ic", lambda: _IC(case["intel"]))


def _run(monkeypatch, case: dict, cands: list[dict]) -> dict:
    _setup(monkeypatch, case)
    rec = _rec(case)
    cfg = D._profile_cfg("normative")
    D._stamp_intel(rec, cands)
    return D._intel_rule(rec, D._choose_seven(cands, cfg, None, rec), cands, cfg)


@pytest.mark.parametrize("name", list(CASES))
def test_each_golden_fixture_has_a_stated_acceptance_row(name):
    case = CASES[name]
    assert case["transcriptVerdict"], "an acceptance row without a stated verdict is not a test"
    assert case["expect"]["verdict"] in ("KEEP", "SWITCH_or_VETO")
    assert case["market"] in case["intel"]["alignment"] or \
        case["expect"].get("excludedMarket") in case["intel"]["alignment"]


def test_brugge_keeps_the_away_corners_leg(monkeypatch):
    case = CASES["Club Brugge v St. Truidense VV"]
    pick = _cand(case["market"], case["typeKey"], edge=0.06)
    res = _run(monkeypatch, case, [pick])
    assert res["pick"] is pick, "KEEP means the argued market is still eligible"
    assert res["intelVerdict"] == "KEEP"


def test_crevillente_excludes_the_handicap_and_never_vetoes_silently(monkeypatch):
    case = CASES["Crevillente Deportivo v CD Bunol"]
    dead = _cand(case["market"], case["typeKey"], edge=0.14)
    alt = _cand("dc_1x", "Double Chance Home or Draw", edge=0.04)
    res = _run(monkeypatch, case, [dead, alt])
    assert res["pick"] is not dead, "the contradicted AH market must not be booked"
    assert res["intelVerdict"] in ("SWITCH", "VETO")
    if res["pick"] is not None:
        assert res["intelVerdict"] == "SWITCH"
        assert res["intelTo"] == "Double Chance Home or Draw"


def test_crevillente_with_no_alternative_is_an_honest_no_bet(monkeypatch):
    case = CASES["Crevillente Deportivo v CD Bunol"]
    dead = _cand(case["market"], case["typeKey"], edge=0.14)
    res = _run(monkeypatch, case, [dead])
    assert res["pick"] is None and res["intelVerdict"] == "VETO"
    assert res["reason"] == "INTEL_CONTRADICTION", "row 5 names itself, not a generic NO BET"


def test_toulouse_keeps_the_corner_leg_but_the_ordering_tolerance_is_UNMET(monkeypatch):
    """Plan §7 Phase 6 asks for "support ordering: Over 1.5 ≥ corners" on Toulouse.

    The recorded matrix says the opposite (corners 72.0 vs Over 1.5 66.0). The matrix in
    `fixtures/intel_golden_4.json` is built from the transcript's stated rows, not
    measured from a live sidecar, so swapping two numbers would "pass" the row without
    testing anything. What the acceptance row is really about — the VERDICT and the
    MARKET — does hold, so this test asserts the verdict and then asserts the
    disagreement out loud: `phase6.json` records `tolerance.met = false` for Toulouse and
    `PHASE_STATUS.md` repeats it. If someone later re-measures the matrix and the ordering
    flips, this test fails and the evidence gets updated rather than quietly drift.
    """
    case = CASES["Toulouse v ESTAC Troyes"]
    corners = _cand(case["market"], case["typeKey"], edge=0.05)
    over15 = _cand("ou_o15", "Over/Under Over 1.5", edge=0.05)
    _setup(monkeypatch, case)
    rec = _rec(case)
    D._stamp_intel(rec, [corners, over15])
    assert corners["intelSupport"] == pytest.approx(72.0)
    assert over15["intelSupport"] == pytest.approx(66.0)
    assert corners["intelSupport"] > over15["intelSupport"], \
        "the recorded matrix does NOT reproduce the plan's ordering tolerance"
    assert D.is_eligible(corners, rec) and D.is_eligible(over15, rec)


def test_viking_keeps_the_away_corner_total(monkeypatch):
    case = CASES["Viking FK v Tromsoe IL"]
    pick = _cand(case["market"], case["typeKey"], edge=0.07)
    res = _run(monkeypatch, case, [pick])
    assert res["pick"] is pick and res["intelVerdict"] == "KEEP"
    assert pick["intelSupport"] == pytest.approx(84.0)


def test_every_golden_fixture_is_inert_with_intel_disabled(monkeypatch):
    """The licence, re-checked on the four fixtures: off means off."""
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": False})
    for case in CASES.values():
        cands = [_cand(case["market"], case["typeKey"], edge=0.06)]
        rec = _rec(case)
        D._stamp_intel(rec, cands)
        assert not any(k.startswith("intel") for k in cands[0]), case["fixture"]

