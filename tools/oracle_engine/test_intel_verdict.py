"""[intel §7 Phase 5] The verdict is a NAME for a decision already taken.

Phase 5 adds presentation and provenance only ("the decision was already made in
Phase 4"). These tests exist to keep it that way: `_intel_verdict` must never change
`pick`, `tier`, `reason` or `detail` — it only labels them.
"""
from __future__ import annotations

import copy

import pytest

from . import directive_select as D


class _Block:
    status = "complete"

    def __init__(self, complete: bool = True):
        self.is_complete = complete


class _IC:
    def __init__(self, complete: bool = True):
        self.complete = complete

    def parse_intel(self, ev):
        return _Block(self.complete) if ev.get("intel") is not None else None

    def support_of(self, blk, mid):
        return 70.0

    def contradicted_of(self, blk, mid):
        return False

    def alignment_status(self, blk, mid):
        return "complete"


def _rec(**kw) -> dict:
    return dict(eventId="1", labels=dict(goal_rich=False, senior=True), dq=dict(score=1.0),
                intel={"status": "complete"}, **kw)


def _res(pick=None, **kw) -> dict:
    return dict(pick=pick, tier="STRONG" if pick else None, pivot=None,
                reason=None if pick else "NO_MARKET_PASSES", detail=None, closest=None, **kw)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": True, "gate": "on", "rank": "off"})
    monkeypatch.setattr(D, "_ic", lambda: _IC())


def test_knee_jerk_case_is_keep(on):
    res = _res(pick={"type_key": "Over 2.5", "intelSupport": 82.0})
    out = D._intel_verdict(_rec(), res, [res["pick"]])
    assert out["intelVerdict"] == "KEEP" and "intelTo" not in out


def test_weak_pick_is_named_downgrade(on):
    res = _res(pick={"type_key": "Over 2.5", "intelWeak": True, "intelSupport": 44.0})
    out = D._intel_verdict(_rec(), res, [res["pick"]])
    assert out["intelVerdict"] == "DOWNGRADE"
    assert out["intelVerdictSource"] == "INTEL_WEAK"


def test_a_pick_that_only_survived_an_exclusion_is_named_switch(on):
    pick = {"type_key": "BTTS Yes", "intelSupport": 71.0}
    dead = {"type_key": "Over 2.5", "intelContradicted": True}
    out = D._intel_verdict(_rec(), _res(pick=pick), [pick, dead])
    assert out["intelVerdict"] == "SWITCH" and out["intelTo"] == "BTTS Yes"
    assert out["intelVerdictSource"] == "INTEL_CONTRADICTION"


def test_no_pick_with_a_contradicted_pool_is_named_veto(on):
    dead = {"type_key": "Over 2.5", "intelContradicted": True}
    out = D._intel_verdict(_rec(), _res(), [dead])
    assert out["intelVerdict"] == "VETO"


def test_a_partial_block_is_labelled_and_changes_nothing(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": True, "gate": "on", "rank": "off"})
    monkeypatch.setattr(D, "_ic", lambda: _IC(complete=False))
    res = _res(pick={"type_key": "Over 2.5"})
    before = copy.deepcopy(res)
    out = D._intel_verdict(_rec(), res, [res["pick"]])
    assert out["intelVerdictSource"] == "INTEL_PARTIAL"
    added = {k: v for k, v in out.items() if k not in before}
    assert added == {"intelVerdict": out["intelVerdict"], "intelVerdictSource": "INTEL_PARTIAL"}
    assert {k: v for k, v in out.items() if k in before} == before


def test_the_verdict_never_edits_the_decision_it_labels(on):
    pick = {"type_key": "Over 2.5", "intelSupport": 90.0}
    res = _res(pick=pick, selection={"G": 0.1})
    out = D._intel_verdict(_rec(), res, [pick])
    assert out["pick"] is pick
    assert out["tier"] == "STRONG" and out["selection"] == {"G": 0.1}


def test_disabled_intel_returns_the_result_untouched(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": False})
    res = _res(pick={"type_key": "Over 2.5"})
    assert D._intel_verdict(_rec(), res, [res["pick"]]) is res
    assert "intelVerdict" not in res
