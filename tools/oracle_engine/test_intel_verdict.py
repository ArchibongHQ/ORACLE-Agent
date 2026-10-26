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


# ── the price comparison §7 Phase 5 asks the report to show (I7) ─────────────
def test_the_price_comparison_names_the_pick_and_the_best_supported_market(monkeypatch):
    """The report only formats this, so it is computed and pinned at the decision.

    Both halves are facts that already existed on the board — the pick's decimal price
    and the price of the market the alignment rates highest. Deriving it in the renderer
    would mean matching market ids to labels there, i.e. guessing.
    """
    pick = _cand("ou_o25", "Over/Under Over 2.5", edge=0.07)
    other = _cand("btts_yes", "BTTS Yes", edge=0.02)
    out = _run(monkeypatch, [pick, other], {"ou_o25": (70.0, False), "btts_yes": (81.4, False)})
    assert out["intelVerdict"] == "KEEP"
    price = out["intelPrice"]
    assert price["pick"]["market"] == "ou_o25"
    assert price["topSupported"]["market"] == "btts_yes"
    assert price["topSupported"]["support"] == 81.4
    assert price["impliedPp"]["pick"] == pytest.approx(round(100 / 1.8, 2))
    assert price["impliedPp"]["delta"] == pytest.approx(0.0)      # both priced at 1.8 here


def test_a_market_the_alignment_is_silent_about_cannot_be_the_top_supported(monkeypatch):
    """§4.3: an unknown market is unknown, so it cannot be "the most supported" one."""
    pick = _cand("ou_o25", "Over/Under Over 2.5", edge=0.07)
    quiet = _cand("corners_o85", "Corners Over 8.5", edge=0.01)
    out = _run(monkeypatch, [pick, quiet], {"ou_o25": (70.0, False)})
    assert out["intelPrice"]["topSupported"]["market"] == "ou_o25"


def test_a_second_identical_decision_pass_returns_the_same_switch(monkeypatch):
    """The analyst rebuild re-runs `choose` on the same pool. It must not drift.

    `intelExcluded` is derived inside one pass, but it lives on the candidate objects, so
    the mark survived into pass 2: the already-switched market read as "not contradicted,
    support unknown" and pass 2 recorded `KEEP` while `intelVerdictSource` still said
    `INTEL_SWITCH` and `intelTo` still named the target. Measured 2026-10-26 on a real
    slate: 12 switch fixtures, all labelled KEEP. `_stamp_intel` now clears the mark.
    """
    dead = _cand("ou_o25", "Over/Under Over 2.5", edge=0.12)
    alt = _cand("btts_yes", "Both Teams to Score Yes", edge=0.04)
    align = {"ou_o25": (40.0, True), "btts_yes": (72.0, False)}      # 72 >= 40 + 10
    first = _run(monkeypatch, [dead, alt], align)
    assert first["intelVerdict"] == "SWITCH" and first["intelVerdictSource"] == "INTEL_SWITCH"
    second = D.choose([dead, alt], D._profile_cfg("normative"), rec=_rec())
    assert second["intelVerdict"] == "SWITCH", "a stale exclusion corrupted the second pass"
    assert second["intelVerdictSource"] == "INTEL_SWITCH"


def test_the_exclusion_mark_does_not_survive_into_the_next_pass(monkeypatch):
    cand = _cand("ou_o25", "Over/Under Over 2.5", edge=0.07)
    cand["intelExcluded"] = True                      # left over from a previous pass
    monkeypatch.setattr(D, "_intel_cfg",
                        lambda: {"enabled": True, "gate": "on", "rank": "off", "support_min": 60})
    monkeypatch.setattr(D, "_ic", lambda: _IC({"ou_o25": (70.0, False)}))
    D._stamp_intel(_rec(), [cand])
    assert "intelExcluded" not in cand


def test_a_fixture_the_rule_vetoed_is_not_eligible_for_any_slip(monkeypatch):
    """§4.5 row 5 + the slip builder: the veto must reach eligibility, not just the pick.

    The veto keeps the candidate pool on the record (the report and the audit show what
    was refused), so before this pin `build_slip` happily slotted an eligible market from
    a fixture with `pick=None` into TOP39, and `select_board` raised
    `TypeError: 'NoneType' object is not subscriptable`. Found by the Phase 4 shadow
    measurement on 2026-10-26; the flag ships off, so nothing in production had hit it.
    """
    cand = _cand("ou_o25", "Over/Under Over 2.5", edge=0.07)
    rec = _rec()
    assert D.is_eligible(cand, rec) is True, "the candidate is eligible on its merits"
    rec["intelVetoed"] = True
    assert D.is_eligible(cand, rec) is False, "and out once the fixture is vetoed"


def test_the_comparison_is_absent_when_the_pool_carries_no_support_at_all(monkeypatch):
    """Never a comparison against a made-up zero: row 1 leaves the pick standing and
    the price block simply does not exist."""
    pick = _cand("ou_o25", "Over/Under Over 2.5", edge=0.07)
    out = _run(monkeypatch, [pick], {})
    assert out["intelVerdict"] == "KEEP" and out["intelVerdictSource"] == "INTEL_NA"
    assert "intelPrice" not in out
