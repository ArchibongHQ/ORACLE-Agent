"""Tests for tools/oracle_engine/recommendations.py — the 2026-10-22 audit's
R1/R2/R4/R5/R7 decisions.

Each test names the behaviour it protects, because every one exists to stop a
specific defect the audit measured: invented count edges (R1), a goal model
nobody could see disagree with xG (R2), three correlated legs on one board
(R4), 1,327 candidates with no stated reason (R5), and an event id that can
never settle (R7).
"""

from __future__ import annotations

import pytest

from . import recommendations as RC


# ── R1: which stat is this? ─────────────────────────────────────────────────
def test_stat_of_reads_the_market_id_prefix_first():
    assert RC.stat_of({"market_id": "cor_total", "market_name": "Corners"}) == "corners"
    assert RC.stat_of({"market_id": "cor_1h_total"}) == "corners_1h"
    assert RC.stat_of({"market_id": "sot_total"}) == "sot"
    assert RC.stat_of({"market_id": "book_points"}) == "booking_points"
    assert RC.stat_of({"market_id": "off_total"}) == "offsides"


def test_stat_of_falls_back_to_the_market_name():
    assert RC.stat_of({"market_id": "xyz", "market_name": "Shots on Target - Over/Under"}) == "sot"
    assert RC.stat_of({"market_id": "xyz", "market_name": "Cards - Over/Under"}) == "cards"


def test_stat_of_returns_none_for_a_goal_market():
    """R1 gates count markets only; a goal candidate must be untouched."""
    assert RC.stat_of({"market_id": "ou_o15", "market_name": "Over/Under"}) is None


# ── R1: the fit ─────────────────────────────────────────────────────────────
def test_fit_phi_is_method_of_moments():
    # 20 matches at 5 corners and 20 at 20 -> mean 12.5, var ~57.7,
    # phi = (57.7 - 12.5) / 12.5^2 ~ 0.289: genuinely over-dispersed.
    out = RC.fit_phi({"corners": [5.0] * 20 + [20.0] * 20}, min_n=10)
    assert out["corners"]["n"] == 40
    assert out["corners"]["mean"] == pytest.approx(12.5)
    assert out["corners"]["phi"] == pytest.approx(0.289, abs=0.002)


def test_fit_phi_clamps_under_dispersion_to_zero():
    """An under-dispersed stat gets the Poisson limit, never a negative tail."""
    out = RC.fit_phi({"cards": [3.0] * 40}, min_n=10)
    assert out["cards"]["phi"] == 0.0


def test_fit_phi_omits_a_thin_sample():
    assert RC.fit_phi({"sot": [5, 6, 7]}, min_n=30) == {}


def test_fitted_stats_is_fail_closed():
    """An absent fit must never read as trusted."""
    assert RC.fitted_stats(None) == {}
    assert RC.fitted_stats({}) == {}
    assert RC.fitted_stats({"phi_fit": None}) == {}
    assert RC.fitted_stats({"phi_fit": {"corners": "nonsense"}}) == {}
    assert RC.fitted_stats({"phi_fit": {"corners": {"phi": 1.2, "n": 40}}}) == {"corners": 1.2}
    assert RC.fitted_stats({"phi_fit": {"sot": 1.05}}) == {"sot": 1.05}



# ── R1: the gate ────────────────────────────────────────────────────────────
def test_cap_unfitted_edges_withdraws_an_extreme_claim_but_keeps_it_visible():
    c = {"cls": "N", "market_id": "sot_total", "edge": 0.84, "edge_vote": 0.86}
    assert RC.cap_unfitted_edges([c], {}) == 1
    assert c["edge"] == pytest.approx(0.20)
    assert c["edge_vote"] == pytest.approx(0.20)
    assert c["edge_capped_from"] == pytest.approx(0.84)
    assert c["tier_cap"] == "SUPPORTED"
    assert c["phi_fitted"] is False


def test_cap_unfitted_edges_leaves_a_fitted_stat_alone():
    c = {"cls": "N", "market_id": "cor_total", "edge": 0.44}
    assert RC.cap_unfitted_edges([c], {"corners": 1.1}) == 0
    assert c["edge"] == pytest.approx(0.44)
    assert "edge_capped_from" not in c


def test_cap_unfitted_edges_ignores_non_count_families():
    c = {"cls": "G", "market_id": "ou_o15", "edge": 0.60}
    assert RC.cap_unfitted_edges([c], {}) == 0
    assert c["edge"] == pytest.approx(0.60)


def test_cap_unfitted_edges_marks_a_small_edge_without_changing_it():
    c = {"cls": "N", "market_id": "cor_total", "edge": 0.05}
    assert RC.cap_unfitted_edges([c], {}) == 0
    assert c["edge"] == pytest.approx(0.05)
    assert c["stat"] == "corners"
    assert c["phi_fitted"] is False


def test_cap_unfitted_edges_caps_a_negative_claim_too():
    c = {"cls": "N", "market_id": "book_points", "edge": -0.55}
    assert RC.cap_unfitted_edges([c], {}) == 1
    assert c["edge"] == pytest.approx(-0.20)


# ── R2: the gap, reported ───────────────────────────────────────────────────
def test_goal_gap_reports_diff_and_pct_when_both_numbers_exist():
    g = RC.goal_gap(2.2, 3.43, 3.1)
    assert g == {"directive": 2.2, "independent": 3.43, "xg": 3.1, "diff": 1.23, "pct": 55.9,
                 "xg_diff": 0.9, "xg_pct": 40.9}


def test_goal_gap_is_none_without_any_number():
    assert RC.goal_gap(None, None) is None


def test_goal_gap_without_an_independent_number_has_no_diff():
    g = RC.goal_gap(2.2, None, 3.1)
    # [R2, review finding] no verifier lambda ⇒ no `diff`; the xG gap is a
    # different number and is named differently, so the board's Rule 2 column
    # stops rendering an em dash on every fixture.
    assert g == {"directive": 2.2, "xg": 3.1, "xg_diff": 0.9, "xg_pct": 40.9}


def test_goal_gap_xg_diff_is_xg_minus_our_total():
    """The shipped path: the selector passes an independent lambda of None.

    The Rule 2 panel puts `directive` beside `xg` and labels the third column
    "Gap"; before `xg_diff` existed that column was always "—" in production
    because `diff` needs a verifier number no caller supplies.
    """
    g = RC.goal_gap(2.799, None, 2.459)
    assert g is not None
    assert "diff" not in g
    assert g["xg_diff"] == pytest.approx(-0.34)
    assert g["xg_pct"] == pytest.approx(-12.1)


def test_goal_gap_without_xg_has_no_xg_diff():
    g = RC.goal_gap(2.2, 3.43, None)
    assert g == {"directive": 2.2, "independent": 3.43, "diff": 1.23, "pct": 55.9}


def test_xg_total_from_sidecar_needs_both_sides():
    ev = {"xg": {"home": {"xgf": 2.0, "xga": 1.0}, "away": {"xgf": 1.0, "xga": 2.0}}}
    assert RC.xg_total_from_sidecar(ev) == pytest.approx(3.0)
    assert RC.xg_total_from_sidecar({"xg": {"home": {"xgf": 2.0, "xga": 1.0}, "away": {}}}) is None


# ── R4 RETIRED (2026-10-22 owner ruling) ────────────────────────────────────
def test_the_diversity_guard_no_longer_exists():
    """Rule 4 is gone: no league cap, no market-family cap, no re-entry.

    [2026-10-22 owner] "Oracle and the engine is supposed to analyze all the
    scraped fixtures and select all the best for the board/slips. Capping the
    leagues contradicts that directive." The 2026-10-22 slate lost 17 money rows
    to it (5 of them Europa League corners) on a 20-row board — well under the
    39 ceiling — so it was not protecting anything but the cap itself.
    """
    assert not hasattr(RC, "diversity_guard")
    assert not hasattr(RC, "_family")


# ── R5: three codes for every candidate ─────────────────────────────────────
def test_why_codes_truncates_to_three_bare_codes():
    out = RC.why_codes({}, lambda c: ["VETO(|edge|>0.30)", "FLAGS(1)", "NA(2)", "EXTRA(3)"])
    assert out == ["VETO", "FLAGS", "NA"]


def test_why_codes_is_empty_without_a_reader():
    assert RC.why_codes({}, None) == []


def test_why_codes_survives_a_reader_that_raises():
    def boom(_c):
        raise RuntimeError("diagnostic failure")
    assert RC.why_codes({}, boom) == []


# ── R8: nothing the contract cannot name reaches the board ──────────────────
def test_unmapped_guard_keeps_a_named_type_and_drops_an_unnamed_one():
    known = {"corners_over_9_5", "cards_over_3_5"}
    ok = {"market_id": "cor_t_o95"}
    bad = {"market_id": "cor_hcp_m05"}
    types = {"cor_t_o95": "corners_over_9_5", "cor_hcp_m05": "corners_hcp_minus05"}
    kept, dropped = RC.unmapped_guard([ok, bad], lambda c: types[c["market_id"]], known)
    assert kept == [ok]
    assert dropped == [bad]
    assert bad["why_rejected"] == ["UNMAPPED_MARKET"]
    assert bad["unmapped_type"] == "corners_hcp_minus05"


def test_unmapped_guard_drops_a_candidate_the_engine_cannot_name_at_all():
    kept, dropped = RC.unmapped_guard([{"market_id": "???", "why_rejected": ["NA(2)"]}],
                                      lambda c: None, {"corners_over_9_5"})
    assert kept == []
    assert dropped[0]["why_rejected"] == ["UNMAPPED_MARKET", "NA(2)"]


def test_unmapped_guard_survives_a_namer_that_raises():
    kept, dropped = RC.unmapped_guard([{"market_id": "x"}],
                                      lambda c: (_ for _ in ()).throw(KeyError("boom")),
                                      {"corners_over_9_5"})
    assert kept == [] and len(dropped) == 1


# ── R9: owner rule 2 inside the selector ────────────────────────────────────
def test_under_leg_guard_drops_an_under_and_keeps_the_exempt_pair():
    known = {"cards_under_3_5", "under35", "under45", "cards_over_3_5"}
    under = {"cards_under_3_5", "under35", "under45"}
    cands = [{"market_id": "cards_ou_u35", "type": "cards_under_3_5"},
             {"market_id": "ou_u35", "type": "under35"},
             {"market_id": "ou_u45", "type": "under45"},
             {"market_id": "cards_ou_o35", "type": "cards_over_3_5"}]
    kept, dropped = RC.under_leg_guard(cands, lambda c: c["type"], lambda t: t in under)
    assert [c["market_id"] for c in kept] == ["ou_u35", "ou_u45", "cards_ou_o35"]
    assert [c["market_id"] for c in dropped] == ["cards_ou_u35"]
    assert dropped[0]["why_rejected"] == ["UNDER_LEG"]
    assert dropped[0]["under_leg"] == "cards_under_3_5"
    assert known  # the vocab argument is the contract's; the guard takes a predicate


def test_under_leg_guard_never_raises_on_a_type_the_table_lacks():
    def rage(_t):
        raise KeyError("not in contract")
    kept, dropped = RC.under_leg_guard([{"type": "mystery"}], lambda c: c["type"], rage)
    assert len(kept) == 1 and dropped == []      # R8 owns unknown types


def test_carry_guard_counts_survives_the_provisional_census_reset():
    prev = {"unmapped_market": 8, "unmapped_types": {"corners_hcp_minus05": 3},
            "under_leg_banned": 22, "under_leg_types": {"cards_under_3_5": 22},
            "NO_BET": 999}
    fresh = {"unmapped_market": 0, "unmapped_types": {}, "under_leg_banned": 0,
             "under_leg_types": {}, "NO_BET": 3}
    RC.carry_guard_counts(fresh, prev)
    assert fresh["unmapped_market"] == 8 and fresh["under_leg_banned"] == 22
    assert fresh["unmapped_types"] == {"corners_hcp_minus05": 3}
    assert fresh["under_leg_types"] == {"cards_under_3_5": 22}
    assert fresh["NO_BET"] == 3          # nothing else is carried over


# ── R7: event ids at the boundary ───────────────────────────────────────────
def test_normalise_event_id_accepts_a_clean_id():
    assert RC.normalise_event_id("sr:match:74781110") == ("sr:match:74781110", None)


def test_normalise_event_id_repairs_a_lookalike_prefix():
    # The 2026-10-22 record carried a Cyrillic er where the "r" belongs.
    assert RC.normalise_event_id("sр:match:12345678") == ("sr:match:12345678", "repaired")


def test_normalise_event_id_rejects_the_15_digit_placeholder():
    """111111114530623 can never settle, so it must never reach the engine."""
    assert RC.normalise_event_id("sr:match:111111114530623") == (None, "rejected")


def test_normalise_event_id_rejects_empty():
    assert RC.normalise_event_id("") == (None, "rejected")
    assert RC.normalise_event_id(None) == (None, "rejected")
