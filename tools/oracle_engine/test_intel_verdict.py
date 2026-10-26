"""[intel §7 Phase 5] The verdict is a NAME for the §4.5 decision, row by row.

Phase 5 adds presentation and provenance only ("the decision was already made in
Phase 4"), so these tests drive the real `choose` and then read the label off the
result. Each test names the plan row it pins:

| row | condition | label |
|---|---|---|
| 1 | `support(m)` is None for the pick | `KEEP` + `INTEL_NA` |
| 2 | not contradicted, `support >= support_min` | `KEEP` |
| 3 | not contradicted, `support < support_min` | `DOWNGRADE` + `INTEL_WEAK` |
| 4 | contradicted, an alternative clears `+switch_delta` | `SWITCH` + `INTEL_SWITCH` |
| 5 | contradicted, nothing clears | `VETO` + `INTEL_CONTRADICTION` |
| 6 | partial / unavailable block | `INTEL_PARTIAL`, nothing moves |

The two rows that are easy to fake are 1 and 5: a verdict that defaults to `KEEP`
because it could not read the block is indistinguishable from a KEEP it earned, and a
`VETO` that fires on a thin pool would punish good data.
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
    """Stand-in for ``intel_contract``: ``{market_id: (support, contradicted)}``."""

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


def _rec() -> dict:
    return dict(eventId="1", labels=dict(goal_rich=False, senior=True), dq=dict(score=1.0),
                intel={"status": "complete"})


def _cand(market_id: str, type_key: str, *, edge: float) -> dict:
    """A candidate carrying the fields selection reads (same shape as `market_scorer`)."""
    return dict(type_key=type_key, cat=type_key.split(" ")[0], side=type_key, green=list(A4),
                applicable=list(A4), opposing=[], edge=edge, p=0.6, fair=0.6 - edge, odds=1.8,
                restricted=False, selectable=True, market_id=market_id, p_vote=0.6, edge_vote=edge,
                green_groups=list(A4), group_share=1.0, floor_ok=True, sop_ok=True,
                direction_ok=True, team_gate_ok=True, share=1.0)


def _run(monkeypatch, cands, align, *, gate: str = "on", enabled: bool = True):
    monkeypatch.setattr(D, "_intel_cfg",
                        lambda: {"enabled": enabled, "gate": gate, "rank": "off",
                                 "support_min": 60, "switch_delta": 10})
    monkeypatch.setattr(D, "_ic", lambda: _IC(align))
    return D.choose(cands, D._profile_cfg("normative"), rec=_rec())


def test_row_2_a_supported_pick_stands_as_keep(monkeypatch):
    pick = _cand("ou_o25", "Over/Under Over 2.5", edge=0.07)
    out = _run(monkeypatch, [pick], {"ou_o25": (82.0, False)})
    assert out["pick"] is pick
    assert out["intelVerdict"] == "KEEP" and out["intelVerdictSource"] is None
    assert "intelTo" not in out


def test_row_1_an_unscored_market_is_named_intel_na_not_a_default_keep(monkeypatch):
    pick = _cand("ou_o25", "Over/Under Over 2.5", edge=0.07)
    out = _run(monkeypatch, [pick], {"btts_yes": (90.0, False)})     # speaks to another market
    assert out["pick"] is pick
    assert out["intelVerdict"] == "KEEP"
    assert out["intelVerdictSource"] == "INTEL_NA", "fail-open must be visible as such"


def test_row_3_weak_support_downgrades_the_tier_and_never_vetoes(monkeypatch):
    pick = _cand("ou_o25", "Over/Under Over 2.5", edge=0.07)
    out = _run(monkeypatch, [pick], {"ou_o25": (44.0, False)})
    assert out["pick"] is pick, "row 3 is a DOWNGRADE, never a veto"
    assert out["intelVerdict"] == "DOWNGRADE"
    assert out["intelVerdictSource"] == "INTEL_WEAK"


def test_row_4_names_the_switch_even_when_the_new_market_is_itself_weak(monkeypatch):
    """§4.5 precedence: one verdict, and the switch outranks the downgrade it implies.

    The alternative here clears the delta (52 ≥ 40 + 10) but sits below
    `support_min` (60), so both row 4 and row 3 are true of the world. The switch is
    what moved the market, so it is the word the report must quote.
    """
    dead = _cand("ou_o25", "Over/Under Over 2.5", edge=0.12)
    alive = _cand("btts_yes", "Both Teams to Score Yes", edge=0.04)
    out = _run(monkeypatch, [dead, alive], {"ou_o25": (40.0, True), "btts_yes": (52.0, False)})
    assert out["pick"] is alive and out["intelVerdict"] == "SWITCH"


def test_row_4_excludes_the_pick_when_an_alternative_clears_the_delta(monkeypatch):
    dead = _cand("ou_o25", "Over/Under Over 2.5", edge=0.12)
    alive = _cand("btts_yes", "Both Teams to Score Yes", edge=0.04)
    align = {"ou_o25": (40.0, True), "btts_yes": (72.0, False)}      # 72 >= 40 + 10
    out = _run(monkeypatch, [dead, alive], align)
    assert dead.get("intelExcluded") is True
    assert out["pick"] is alive
    assert out["intelVerdict"] == "SWITCH"
    assert out["intelTo"] == "Both Teams to Score Yes"
    assert out["intelVerdictSource"] == "INTEL_SWITCH"


def test_row_5_vetoes_the_fixture_when_the_alternative_does_not_clear_the_delta(monkeypatch):
    """The delta is the whole difference between row 4 and row 5.

    Without it the engine would book a 45-support market because the 40-support pick
    was contradicted — a looser rule than the plan's, and the exact case the veto is
    for. A NO BET with a reason beats a bet with none.
    """
    dead = _cand("ou_o25", "Over/Under Over 2.5", edge=0.12)
    weak = _cand("btts_yes", "Both Teams to Score Yes", edge=0.04)
    align = {"ou_o25": (40.0, True), "btts_yes": (45.0, False)}      # 45 < 40 + 10
    out = _run(monkeypatch, [dead, weak], align)
    assert out["pick"] is None
    assert out["intelVerdict"] == "VETO"
    assert out["intelVerdictSource"] == "INTEL_CONTRADICTION"
    assert out["reason"] == "INTEL_CONTRADICTION" and out["detail"], "a NO BET is never silent"


def test_row_6_a_partial_block_labels_itself_and_moves_nothing(monkeypatch):
    pick = _cand("ou_o25", "Over/Under Over 2.5", edge=0.07)
    monkeypatch.setattr(D, "_intel_cfg",
                        lambda: {"enabled": True, "gate": "on", "rank": "off", "support_min": 60})
    monkeypatch.setattr(D, "_ic", lambda: _IC({"ou_o25": (10.0, True)}, complete=False))
    out = D.choose([pick], D._profile_cfg("normative"), rec=_rec())
    assert out["pick"] is pick, "§4.4: a partial alignment can never veto"
    assert out["intelVerdictSource"] == "INTEL_PARTIAL"


def test_the_gate_off_publishes_evidence_but_takes_no_decision(monkeypatch):
    dead = _cand("ou_o25", "Over/Under Over 2.5", edge=0.12)
    out = _run(monkeypatch, [dead], {"ou_o25": (40.0, True)}, gate="off")
    assert out["pick"] is dead, "the exclusion needs `intel.gate = on`"
    assert out["intelVerdict"] == "KEEP" and out["intelVerdictSource"] is None
    assert "intelExcluded" not in dead


def test_disabled_intel_returns_the_result_untouched(monkeypatch):
    dead = _cand("ou_o25", "Over/Under Over 2.5", edge=0.12)
    out = _run(monkeypatch, [dead], {"ou_o25": (40.0, True)}, enabled=False)
    assert out["pick"] is dead
    assert not any(k.startswith("intel") for k in out), "no verdict key at all"
    assert not any(k.startswith("intel") for k in dead), "and nothing stamped on the pool"
