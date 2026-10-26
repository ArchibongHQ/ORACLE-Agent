"""[intel §7 Phase 3] ``intel.rank = "tiebreak"`` may only separate EXACT ties.

Phase 3 is the smallest possible rank change on purpose: if support can outrank
``g``, ``share``, ``prio``, ``edge``, ``p`` or DQ then it is not a tie-break, and
the plan's acceptance ("≤2 picks change on a 39-board, every change explainable by
a tie") is unmeasurable. These tests pin the structural claim, not a number.

See ``docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md`` §7 Phase 3.
"""
from __future__ import annotations

import pytest

from . import directive_select as D

A4 = ["Season", "Recent5", "H2H", "Table"]


def _rec(i: int = 1, goal_rich: bool = False, senior: bool = True, dq: float = 1.0) -> dict:
    return dict(eventId=str(i), labels=dict(goal_rich=goal_rich, senior=senior), dq=dict(score=dq))


def _cand(tk: str, green, app, edge: float = 0.05, p: float = 0.6, support=None) -> dict:
    c = dict(type_key=tk, cat=tk.split(" ")[0], side=tk, green=list(green), applicable=list(app),
             opposing=[], edge=edge, p=p, restricted=False, selectable=True, odds=1.8, fair=p - edge,
             market_id="ou_o25", p_vote=p, edge_vote=edge, green_groups=list(green),
             group_share=len(green) / len(app), floor_ok=True, sop_ok=True, direction_ok=True,
             team_gate_ok=True)
    c["share"] = len(green) / len(app)
    if support is not None:
        c["intelSupport"] = support
    return c


@pytest.fixture
def rank_off(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": True, "rank": "off", "gate": "off"})


@pytest.fixture
def rank_on(monkeypatch):
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": True, "rank": "tiebreak", "gate": "off"})


def test_rank_off_is_identical_to_a_candidate_with_no_intel_fields(rank_off):
    cfg = D._profile_cfg("normative")
    plain = _cand("Over 2.5", A4, A4, edge=0.06)
    untouched = D.k_f(_rec(), plain, cfg)
    stamped = _cand("Over 2.5", A4, A4, edge=0.06, support=91.0)
    assert D.k_f(_rec(), stamped, cfg) == untouched


def test_rank_on_appends_exactly_one_element_and_keeps_the_prefix(monkeypatch):
    cfg = D._profile_cfg("normative")
    c = _cand("Over 2.5", A4, A4, edge=0.06, support=71.5)
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": True, "rank": "off", "gate": "off"})
    off = D.k_f(_rec(), c, cfg)
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": True, "rank": "tiebreak", "gate": "off"})
    on = D.k_f(_rec(), c, cfg)
    assert len(on) == len(off) + 1
    assert on[:-1] == off, "support must be the LAST element, never an earlier one"
    # One appended COMPONENT, and it carries the fact as well as the number: `(1, sup)`
    # means "the matrix scored this market", `(0, 0.0)` means "it did not". Encoding
    # absence as a number (-1.0, or 0.0) would be the imputation §4.3 forbids.
    assert on[-1] == (1, 71.5)


def test_support_separates_an_exact_tie(rank_on):
    cfg = D._profile_cfg("normative")
    low = _cand("Over 2.5", A4, A4, edge=0.06, support=40.0)
    high = _cand("Under 2.5", A4, A4, edge=0.06, support=80.0)
    rec = _rec()
    ranked = sorted([low, high], key=lambda c: D.k_f(rec, c, cfg), reverse=True)
    assert ranked[0] is high


def test_no_evidence_loses_a_tie_but_a_real_zero_still_ranks(rank_on):
    """Absence never fabricates a score; it only fails to supply one.

    The pre-review key turned ``None`` into ``-1.0``, i.e. it ranked a market the matrix
    never spoke to BELOW one it scored 0.0 ("total disagreement"). Now the component
    says which case it is, so a real zero still outranks silence without anyone inventing
    a number for silence.
    """
    cfg = D._profile_cfg("normative")
    unknown = _cand("Over 2.5", A4, A4, edge=0.06)              # no intelSupport at all
    zero = _cand("Under 2.5", A4, A4, edge=0.06, support=0.0)
    rec = _rec()
    ranked = sorted([unknown, zero], key=lambda c: D.k_f(rec, c, cfg), reverse=True)
    assert ranked[0] is zero, "a real 0 is evidence; silence is not"
    assert D.k_f(rec, unknown, cfg)[-1] == (0, 0.0)


def test_support_can_never_override_an_earlier_key(rank_on):
    cfg = D._profile_cfg("normative")
    weaker_edge = _cand("Over 2.5", A4, A4, edge=0.05, support=99.0)
    stronger_edge = _cand("Under 2.5", A4, A4, edge=0.09, support=10.0)
    rec = _rec()
    ranked = sorted([weaker_edge, stronger_edge], key=lambda c: D.k_f(rec, c, cfg), reverse=True)
    assert ranked[0] is stronger_edge, "a tie-break that wins on a non-tie is a rank change"
