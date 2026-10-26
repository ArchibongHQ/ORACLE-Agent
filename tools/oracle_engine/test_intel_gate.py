"""[intel §7 Phase 4] The exclusion: one eligibility line, and the existing
one-pick-per-fixture rule does the re-aim.

The design claim under test is the small one from the plan (§4.5): "veto and modify
to another market" needs no switch code at all, because the engine already picks one
market per fixture. Exclude the contradicted market from eligibility and the existing
choice books the best remaining candidate — or NO BET when none remains.

A stub contract is injected so these tests pin the SELECTION logic, not the parser.
"""
from __future__ import annotations

import pytest

from . import directive_select as D

A4 = ["Season", "Recent5", "H2H", "Table"]


class _Block:
    status = "complete"

    def __init__(self, complete: bool = True):
        self.is_complete = complete


class _IC:
    """Minimal stand-in for ``intel_contract`` keyed by market_id."""

    def __init__(self, align: dict, complete: bool = True):
        self.align = align
        self.complete = complete

    def parse_intel(self, ev):
        return _Block(self.complete) if ev.get("intel") is not None else None

    def support_of(self, blk, mid):
        return self.align.get(mid, (None, False))[0]

    def contradicted_of(self, blk, mid):
        return self.align.get(mid, (None, False))[1]

    def alignment_status(self, blk, mid):
        return "complete" if mid in self.align else "na"


def _rec(i: int = 1) -> dict:
    return dict(eventId=str(i), labels=dict(goal_rich=False, senior=True), dq=dict(score=1.0),
                intel={"status": "complete"})


def _live(market_id: str, tk: str, green, app, edge: float = 0.05, p: float = 0.6, odds: float = 1.8):
    c = dict(type_key=tk, cat=tk.split(" ")[0], side=tk, green=list(green), applicable=list(app),
             opposing=[], edge=edge, p=p, restricted=False, selectable=True, odds=odds, fair=p - edge,
             market_id=market_id, p_vote=p, edge_vote=edge, green_groups=list(green),
             group_share=len(green) / len(app), floor_ok=True, sop_ok=True, direction_ok=True,
             team_gate_ok=True)
    c["share"] = len(green) / len(app)
    return c


def _cfg(gate: str):
    def _f():
        return {"enabled": True, "gate": gate, "rank": "off", "support_min": 60}
    return _f


def test_the_rule_excludes_the_pick_and_is_eligible_honours_the_mark(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", _cfg("on"))
    monkeypatch.setattr(D, "_ic", lambda: _IC({"ou_o25": (85.0, True), "btts_yes": (96.0, False)}))
    rec = _rec()
    dead = _live("ou_o25", "Over/Under Over 2.5", A4, A4, edge=0.12)
    alive = _live("btts_yes", "Both Teams to Score Yes", A4[:3], A4, edge=0.04)
    D.choose([dead, alive], D._profile_cfg("normative"), rec=rec)
    assert dead["intelExcluded"] is True
    assert D.is_eligible(dead, rec) is False, "the mark is the exclusion, not the flag"
    assert D.is_eligible(alive, rec) is True


def test_the_same_market_stays_eligible_when_the_gate_is_off(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", _cfg("off"))
    monkeypatch.setattr(D, "_ic", lambda: _IC({"ou_o25": (81.0, True)}))
    rec, c = _rec(), _live("ou_o25", "Over/Under Over 2.5", A4, A4)
    D._stamp_intel(rec, [c])
    assert c["intelContradicted"] is True, "the flag may be stamped; only the gate decides"
    assert D.is_eligible(c, rec) is True


def test_a_partial_block_stamps_nothing_and_vetoes_nothing(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", _cfg("on"))
    monkeypatch.setattr(D, "_ic", lambda: _IC({"ou_o25": (10.0, True)}, complete=False))
    rec, c = _rec(), _live("ou_o25", "Over/Under Over 2.5", A4, A4)
    D._stamp_intel(rec, [c])
    assert "intelContradicted" not in c, "§4.4: a partial alignment can never veto"
    assert D.is_eligible(c, rec) is True


def test_an_absent_block_leaves_the_candidate_untouched(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", _cfg("on"))
    monkeypatch.setattr(D, "_ic", lambda: _IC({}))
    rec, c = dict(eventId="9", labels=dict(goal_rich=False, senior=True), dq=dict(score=1.0)), \
        _live("ou_o25", "Over/Under Over 2.5", A4, A4)
    D._stamp_intel(rec, [c])
    assert not any(k.startswith("intel") for k in c), "no block ⇒ no keys, no behaviour change"


def test_weak_support_downgrades_the_tier_and_never_vetoes(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", _cfg("on"))
    monkeypatch.setattr(D, "_ic", lambda: _IC({"ou_o25": (41.0, False)}))
    rec, c = _rec(), _live("ou_o25", "Over/Under Over 2.5", A4, A4)
    D._stamp_intel(rec, [c])
    assert c["intelWeak"] is True
    assert D.is_strong(c) is False, "row 3 is a DOWNGRADE, never a veto"
    assert D.is_supported(c) is True
    assert D.is_eligible(c, rec) is True


def test_the_choice_books_the_remaining_market_instead_of_the_contradicted_one(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", _cfg("on"))
    monkeypatch.setattr(D, "_ic", lambda: _IC({"ou_o25": (85.0, True), "btts_yes": (96.0, False)}))
    rec = _rec()
    # The contradicted market is the stronger candidate: it would win without intel.
    dead = _live("ou_o25", "Over/Under Over 2.5", A4, A4, edge=0.12)
    alive = _live("btts_yes", "Both Teams to Score Yes", A4[:3], A4, edge=0.04)
    cfg = D._profile_cfg("normative")
    ch = D.choose([dead, alive], cfg, rec=rec)
    assert ch["pick"] is alive
    assert ch["intelVerdict"] == "SWITCH" and ch["intelTo"] == "Both Teams to Score Yes"


def test_an_analyst_switch_cannot_reinstate_an_intel_excluded_market(monkeypatch):
    """§4.5 "one direction only": the analyst may veto or switch a pick intel passed,
    but may never switch ONTO a market intel excluded. This holds by construction —
    ``apply_analyst_verdicts`` re-checks ``is_eligible`` on the target (:1956) — and
    this test is what keeps that construction true.
    """
    monkeypatch.setattr(D, "_intel_cfg", _cfg("on"))
    monkeypatch.setattr(D, "_ic", lambda: _IC({"ou_o25": (85.0, True), "btts_yes": (96.0, False)}))
    rec = _rec()
    keep = _live("btts_yes", "Both Teams to Score Yes", A4[:3], A4, edge=0.04)
    banned = _live("ou_o25", "Over/Under Over 2.5", A4, A4, edge=0.12)
    cands = [keep, banned]
    ch = D.choose(cands, D._profile_cfg("normative"), rec=rec)
    assert ch["pick"] is keep and banned["intelExcluded"] is True
    rec["_cands"] = cands
    rec["_pick_cand"] = ch["pick"]
    D.apply_analyst_verdicts([rec], {"1|Both Teams to Score Yes":
                                     {"action": "SWITCH", "to": "Over/Under Over 2.5"}})
    assert rec["_pick_cand"] is keep, "intel excluded it; the analyst may not bring it back"
    assert "analyst_switched_from" not in rec


def test_no_candidate_left_is_an_honest_no_bet_with_a_verdict(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", _cfg("on"))
    monkeypatch.setattr(D, "_ic", lambda: _IC({"ou_o25": (85.0, True)}))
    rec = _rec()
    dead = _live("ou_o25", "Over/Under Over 2.5", A4, A4, edge=0.12)
    ch = D.choose([dead], D._profile_cfg("normative"), rec=rec)
    assert ch["pick"] is None
    assert ch["reason"] and ch["detail"], "a NO BET is never silent"
    assert ch["intelVerdict"] == "VETO"
