"""[2026-10-06] Phase 2 lam_dc_h wiring proof: the pure Dixon-Coles home
lambda flows end-to-end (model -> candidates -> evidence -> doctrine) and
absent lam_dc_h abstains safely.

Covers what the existing suites pin only in parts:
- test_pivot.py pins signal_disagreement member count and dc_home_lambda math;
- test_tally_lambdas.py pins lam_h/lam_a threading (not lam_dc_h);
- test_doctrine_block.py pins abstention (vote always 0).
This file pins the lam_dc_h HANDOFF: present vs None changes the A12
disagreement member count through the public score_candidate path, while the
block vote stays 0 either way.
"""
from __future__ import annotations

import pytest

from . import evidence as E
from .doctrine import doctrine_votes, signal_disagreement

EV = {"home": "A", "away": "B", "league": "Test League"}
CLAIM = E.result_claim("home", "win")


def _disagreement(ev, claim, **kw):
    sigs = doctrine_votes(ev, claim, **kw)["signals"]
    return next(s for s in sigs if s["id"] == "disagreement")


def test_lam_dc_h_present_gives_two_disagreement_members():
    d = signal_disagreement(EV, CLAIM, lam_h=1.8, lam_dc_h=1.5)
    assert "over 2 members" in d["observed"]
    assert d["value"] == pytest.approx(0.15)


def test_lam_dc_h_absent_collapses_to_single_member_zero_sd():
    d = signal_disagreement(EV, CLAIM, lam_h=1.8)
    assert d["value"] == 0.0
    assert "over 1 members" in d["observed"]


def test_score_candidate_threads_lam_dc_h_to_doctrine():
    """End-to-end through the public tally: lam_dc_h far from lam_h pushes
    disagreement SD (0.15) past DISAGREE_SD (0.12), so the doctrine block's
    observed carries the disagreement caution; without it, no caution."""
    with_dc = E.score_candidate(EV, CLAIM, lam_h=1.8, lam_a=1.0, lam_dc_h=1.5)
    without = E.score_candidate(EV, CLAIM, lam_h=1.8, lam_a=1.0)
    b_with = next(b for b in with_dc["blocks"] if b["block"] == "doctrine")
    b_without = next(b for b in without["blocks"] if b["block"] == "doctrine")
    assert b_with["observed"] is not None and "disagreement" in b_with["observed"]
    assert b_without["observed"] is None
    # abstains safely either way: the caution never becomes a vote
    assert b_with["vote"] == 0 == b_without["vote"]
    assert (with_dc["c"], with_dc["x"]) == (without["c"], without["x"])


def test_doctrine_votes_member_count_parity():
    assert _disagreement(EV, CLAIM, lam_h=1.8, lam_a=1.0, lam_dc_h=1.5)["observed"] == \
        "SD 0.15 over 2 members"
    assert _disagreement(EV, CLAIM, lam_h=1.8, lam_a=1.0)["observed"] == \
        "SD 0.00 over 1 members"
