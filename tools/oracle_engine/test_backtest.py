"""[Phase 1 market-anchored] Tests for the backtest measuring instrument.

WHY THESE TESTS ARE ARITHMETIC AND NOT SNAPSHOTS
-----------------------------------------------
A snapshot test ("the number is whatever it was last time") cannot catch a
harness that computes the right answer for the wrong reason, and it CANNOT catch
a harness that was tuned until it agreed with a plan. So every score asserted
here is derived twice: once by the module, and once below, written out longhand
from the fixture rows, in this file, with no reference to the module's helpers.

The four-row fixture is chosen so the hand arithmetic is checkable at a glance
and so that every structurally interesting case appears in it:

    r0  over15  W   p_ship 0.80  q 0.60   family `totals`
    r1  over25  L   p_ship 0.70  q 0.50   family `totals`
    r2  over25  W   p_ship 0.60  q 0.40   family `totals`
    r3  dc_12   L   p_ship 0.90  q 0.70   family `dc`

Brier(p_ship) = mean of (p-1)^2 over wins and (p-0)^2 over losses
              = ((0.8-1)^2 + 0.7^2 + (0.6-1)^2 + 0.9^2) / 4
              = (0.04 + 0.49 + 0.16 + 0.81) / 4 = 1.50/4 = 0.375
Brier(q)      = ((0.6-1)^2 + 0.5^2 + (0.4-1)^2 + 0.7^2) / 4
              = (0.16 + 0.25 + 0.36 + 0.49) / 4 = 1.26/4 = 0.315
log-loss(y=1) = -ln p ; log-loss(y=0) = -ln(1-p)
log-loss(p_ship) = ( -ln0.8 + -ln0.3 + -ln0.6 + -ln0.1 ) / 4
log-loss(q)      = ( -ln0.6 + -ln0.5 + -ln0.4 + -ln0.3 ) / 4

Flat-stake P&L uses odds, not probabilities: each row stakes 1u.
r0 2.00 win -> +1.00 ; r1 1.50 loss -> -1.00 ; r2 3.00 win -> +2.00 ; r3 1.80 loss -> -1.00
units = 1.00 - 1.00 + 2.00 - 1.00 = +1.00 over 4 rows -> ROI +0.25, hit rate 2/4 = 0.50
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from tools.oracle_engine import backtest as bt

# ── the 4-row hand-checked fixture ────────────────────────────────────────────
def _row(mt: str, result: str, p: float, q: float, odds: float, pnl: float) -> dict:
    """One graded row. `fixture` is deliberately non-unique across rows to prove
    the loader keys on identity, not on the fixture name (R13)."""
    return {
        "date": "2026-10-02", "fixture": "Same FC v Same FC", "market": mt, "marketType": mt,
        "odds": odds, "p_ship": p, "q": q, "ev": 0.0, "stake_pct": 2.0,
        "eventId": "sr:match:1", "score": "1-0", "result": result, "pnl": pnl,
        "result_source": "test", "unsettleable_reason": None, "board": "PY", "engine": "PY",
    }


#: r0/r2 wins, r1/r3 losses; `odds` chosen so units land on round numbers.
BASE: list[dict] = [
    _row("over15", "W", 0.80, 0.60, 2.00, 1.00),
    _row("over25", "L", 0.70, 0.50, 1.50, -1.00),
    _row("over25", "W", 0.60, 0.40, 3.00, 2.00),
    _row("dc_12", "L", 0.90, 0.70, 1.80, -1.00),
]

#: hand-computed, written out longhand in the module docstring above
WANT_BRIER_PSHIP = 0.375          # (0.04 + 0.49 + 0.16 + 0.81) / 4
WANT_BRIER_Q = 0.315              # (0.16 + 0.25 + 0.36 + 0.49) / 4
WANT_LL_PSHIP = (-math.log(0.8) - math.log(0.3) - math.log(0.6) - math.log(0.1)) / 4
WANT_LL_Q = (-math.log(0.6) - math.log(0.5) - math.log(0.4) - math.log(0.3)) / 4
WANT_ROI = 0.25                   # (+1.00 - 1.00 + 2.00 - 1.00) / 4
WANT_HIT = 0.50                   # 2 wins / (2 wins + 2 losses)

#: Paired per-row Brier deltas for BASE, `(p_ship - y)^2 - (q - y)^2`:
#:   r0 y=1: (0.80-1)^2 - (0.60-1)^2 = 0.0400 - 0.1600 = -0.1200
#:   r1 y=0: (0.70-0)^2 - (0.50-0)^2 = 0.4900 - 0.2500 = +0.2400
#:   r2 y=1: (0.60-1)^2 - (0.40-1)^2 = 0.1600 - 0.3600 = -0.2000
#:   r3 y=0: (0.90-0)^2 - (0.70-0)^2 = 0.8100 - 0.4900 = +0.3200
WANT_D_BRIER_MEAN = (-0.12 + 0.24 - 0.20 + 0.32) / 4   # = +0.06
#:   -> the MODEL is worse than the price on BASE (positive = q closer to truth)
WANT_ROWS_PRICE_CLOSER = 2       # r0, r2
WANT_ROWS_MODEL_CLOSER = 2       # r1, r3


def test_paired_comparison_matches_hand_computed_deltas():
    """The paired view is the one immune to the single-bin blind spot, so it is
    checked against longhand arithmetic exactly like the aggregates are.

    On BASE the model is the CLOSER call on r1 and r3 and the worse one on r0
    and r2, and the mean signed Brier delta is POSITIVE (+0.06) — i.e. `q` beat
    the model overall even though they tied 2-2 on rows. A win-count-only view
    would call that a draw; the mean is what says which one is better.
    """
    rep = bt.backtest(BASE)
    p = rep["brier_log_loss"]["overall"]["paired"]
    assert p["n"] == 4
    assert p["d_brier_mean"] == pytest.approx(WANT_D_BRIER_MEAN, abs=1e-12)
    assert p["rows_price_closer"] == WANT_ROWS_PRICE_CLOSER
    assert p["rows_model_closer"] == WANT_ROWS_MODEL_CLOSER
    assert p["rows_tied"] == 0
    # Positive d_brier means q was closer to the outcome on average.
    assert p["d_brier_mean"] > 0


def test_paired_joins_on_the_row_not_by_zipping_two_independent_lists():
    """A row missing `q` must not shift the pairing.

    The `p_ship` and `q` pair lists drop rows independently, so a naive zip
    would pair row A's prediction with row B's price. Here r1 has no `q`, so
    only r0/r2/r3 are paired; if the implementation zipped the two filtered
    lists the mean would be built from the wrong triples.
    """
    rows = [dict(r) for r in BASE]
    rows[1].pop("q")
    p = bt.backtest(rows)["brier_log_loss"]["overall"]["paired"]
    assert p["n"] == 3
    # r0 (-0.12), r2 (-0.20), r3 (+0.32) -> (+0.00)/3 = 0.0
    assert p["d_brier_mean"] == pytest.approx(0.0, abs=1e-12)


def test_paired_reports_a_confidence_interval_and_withholds_a_verdict_when_it_cannot():
    """`model_beats_price` is derived from the 95% band, so it must be withheld
    (None) on a population too small to support one, not defaulted to False."""
    tiny = bt.backtest(BASE[:1])["brier_log_loss"]["overall"]["paired"]
    assert tiny["n"] == 1
    assert tiny["d_brier_stderr"] is None
    assert tiny["d_brier_ci95"] is None
    assert tiny["model_beats_price"] is None


@pytest.mark.skipif(not Path(bt.DEFAULT_ROWS).is_file(),
                    reason=f"golden rows not present: {bt.DEFAULT_ROWS}")
def test_concentration_exposes_the_single_bin_blind_spot():
    """The reason `_paired` exists.

    On the real golden slice 100 of 134 rows land in the 0.8-0.9 decile, so an
    aggregate Brier is close to one bin's calibration. This asserts the
    diagnostic that makes that visible, and asserts it on the golden data where
    the concentration actually is severe.
    """
    base = bt.backtest(BASE)["brier_log_loss"]["overall"]["concentration"]
    # BASE predictions 0.80, 0.70, 0.60, 0.90 land in bins 8, 7, 6, 9 — one row
    # each, so the top share is 1/4. (0.90 is bin 9: the top bin is closed on
    # the right only for p == 1.0.)
    assert base["p_ship"]["n"] == 4
    assert base["p_ship"]["bins_used"] == 4
    assert base["p_ship"]["top_bin_share"] == pytest.approx(0.25)

    golden = bt.backtest(bt.load_rows(bt.DEFAULT_ROWS))
    conc = golden["brier_log_loss"]["overall"]["concentration"]["p_ship"]
    assert conc["top_bin"] == 8
    assert conc["top_bin_share"] > 0.70, (
        "the golden slice is ~75% one decile; if this ever drops, the single-bin "
        "blind spot that motivated `_paired` has changed and the reasoning in "
        "its docstring must be revisited"
    )


def test_resolution_separates_a_calibrated_but_useless_model_from_a_skilled_one():
    """A model that predicts the base rate everywhere is perfectly calibrated and
    worthless. Brier skill score is what tells the two apart, and it is not
    readable off the reliability table."""
    flat = [
        _row("over15", "W", 0.50, 0.50, 2.00, 1.00),
        _row("over25", "L", 0.50, 0.50, 1.50, -1.00),
        _row("over25", "W", 0.50, 0.50, 3.00, 2.00),
        _row("dc_12", "L", 0.50, 0.50, 1.80, -1.00),
    ]
    res = bt.backtest(flat)["brier_log_loss"]["overall"]["resolution"]["p_ship"]
    assert res["stdev_pred"] == pytest.approx(0.0)
    assert res["brier_skill_score"] == pytest.approx(0.0, abs=1e-12)

    # A model that SPREADS its predictions but is worse than the base rate
    # scores NEGATIVE. BASE is exactly that: Brier 0.375 against a base-rate
    # Brier of 0.25 (base rate 0.5, so every row misses by 0.5), giving
    # 1 - 0.375/0.25 = -0.5. Spread alone is not skill, which is the whole
    # reason this metric exists next to the reliability table.
    res2 = bt.backtest(BASE)["brier_log_loss"]["overall"]["resolution"]["p_ship"]
    assert res2["stdev_pred"] > 0.0
    assert res2["brier_skill_score"] == pytest.approx(-0.5, abs=1e-12)

    # A model that actually discriminates scores positive: confident on the rows
    # it got right, humble on the ones it did not.
    skilled = [
        _row("over15", "W", 0.95, 0.60, 2.00, 1.00),
        _row("over25", "L", 0.55, 0.50, 1.50, -1.00),
        _row("over25", "W", 0.85, 0.55, 3.00, 2.00),
        _row("dc_12", "L", 0.30, 0.45, 1.80, -1.00),
    ]
    res3 = bt.backtest(skilled)["brier_log_loss"]["overall"]["resolution"]["p_ship"]
    assert res3["brier_skill_score"] > 0.0


@pytest.mark.skipif(not Path(bt.DEFAULT_ROWS).is_file(),
                    reason=f"golden rows not present: {bt.DEFAULT_ROWS}")
def test_golden_paired_result_shows_the_model_is_not_separably_better_than_the_price():
    """Pins the plan's central empirical claim at the row level.

    The model is closer on 97 of 134 rows yet its mean paired Brier advantage is
    NOT separable from zero (the 95% band straddles 0), because it is closer by
    a little on many rows and much worse on a few. Counting wins alone would
    have reported a decisive win; the paired mean does not. This is the exact
    failure mode the paired diagnostic was added to prevent.
    """
    golden = bt.backtest(bt.load_rows(bt.DEFAULT_ROWS))
    p = golden["brier_log_loss"]["overall"]["paired"]
    assert p["n"] == 134
    assert p["rows_model_closer"] > p["rows_price_closer"]
    assert p["model_beats_price"] is False
    lo, hi = p["d_brier_ci95"]
    assert lo < 0 < hi


# ── the exact-value test: hand arithmetic, computed independently ─────────────
def test_brier_and_log_loss_match_hand_computed_values():
    """Assert against numbers derived in THIS file from the rows above.

    The `math.log` expressions are the longhand; `BASE` is read only for its
    `p_ship` / `q` / `result` fields, so the expected value does not depend on
    any code path under test.
    """
    rep = bt.backtest(BASE)
    o = rep["brier_log_loss"]["overall"]
    assert o["n"] == 4
    assert o["p_ship"]["brier"] == pytest.approx(WANT_BRIER_PSHIP, abs=1e-12)
    assert o["q"]["brier"] == pytest.approx(WANT_BRIER_Q, abs=1e-12)
    assert o["p_ship"]["log_loss"] == pytest.approx(WANT_LL_PSHIP, abs=1e-12)
    assert o["q"]["log_loss"] == pytest.approx(WANT_LL_Q, abs=1e-12)


def test_mean_and_hit_rate_and_roi_match_hand_computed_values():
    rep = bt.backtest(BASE)
    mo = rep["mean_overconfidence"]
    assert mo["hit_rate"] == pytest.approx(WANT_HIT, abs=1e-12)
    assert mo["n"] == 4
    # mean p_ship = (0.8 + 0.7 + 0.6 + 0.9)/4 = 0.75 ; overconfidence = 0.75 - 0.50
    assert mo["p_ship"]["mean_pred"] == pytest.approx(0.75, abs=1e-12)
    assert mo["p_ship"]["overconfidence"] == pytest.approx(0.25, abs=1e-12)
    # mean q = (0.6 + 0.5 + 0.4 + 0.7)/4 = 0.55 ; overconfidence = 0.55 - 0.50
    assert mo["q"]["mean_pred"] == pytest.approx(0.55, abs=1e-12)
    assert mo["q"]["overconfidence"] == pytest.approx(0.05, abs=1e-12)
    pnl = rep["pnl"]
    assert pnl["units"] == pytest.approx(1.00, abs=1e-12)
    assert pnl["roi"] == pytest.approx(WANT_ROI, abs=1e-12)
    assert pnl["hit_rate"] == pytest.approx(WANT_HIT, abs=1e-12)
    assert (pnl["wins"], pnl["losses"]) == (2, 2)


def test_family_breakdown_sums_back_to_the_total():
    """Every row is in exactly one family, so the n-weighted per-family Brier
    must reconstruct the overall Brier EXACTLY. A report whose parts do not add
    to its whole is not a measurement."""
    rep = bt.backtest(BASE)
    by_fam = rep["brier_log_loss"]["by_family"]
    o = rep["brier_log_loss"]["overall"]
    assert set(by_fam) == {"totals", "dc"}
    assert sum(b["n"] for b in by_fam.values()) == o["n"] == 4
    assert by_fam["totals"]["n"] == 3 and by_fam["dc"]["n"] == 1
    for key in ("p_ship", "q"):
        weighted = math.fsum(b[key]["brier"] * b[key]["n"] for b in by_fam.values()) / o["n"]
        assert weighted == pytest.approx(o[key]["brier"], abs=1e-12)
        weighted_ll = math.fsum(b[key]["log_loss"] * b[key]["n"] for b in by_fam.values()) / o["n"]
        assert weighted_ll == pytest.approx(o[key]["log_loss"], abs=1e-12)
    # The `totals` family alone: ((0.8-1)^2 + 0.7^2 + (0.6-1)^2)/3 = 0.69/3 = 0.23
    assert by_fam["totals"]["p_ship"]["brier"] == pytest.approx(0.23, abs=1e-12)


def test_family_labels_come_from_the_canonical_map():
    """`sh_dc_1x` is `dc`, NOT `half` — the ordering bug families.py exists to
    prevent. A fourth ad-hoc classifier in this module would be a regression."""
    assert bt.family_of("sh_dc_1x") == "dc"
    assert bt.family_of("sh_over05") == "totals"  # half-scoped totals stays totals
    assert bt.family_of("gb_away_1_3") == "goal-bounds"
    assert bt.family_of("corners_over_8_5") == "corners"
    assert bt.family_of("nonsense") == "other"


# ── push handling ─────────────────────────────────────────────────────────────
def test_pushes_are_excluded_from_brier_and_log_loss():
    """A push returns the stake: it says nothing about whether the forecaster
    was right. Add a push at a wild probability — if it were scored, the score
    would move; it must not."""
    pushed = dict(_row("over35", "P", 0.05, 0.02, 2.00, 0.0))
    base = bt.backtest(BASE)
    with_push = bt.backtest(BASE + [pushed])
    assert base["brier_log_loss"]["overall"]["n"] == 4
    assert with_push["brier_log_loss"]["overall"]["n"] == 4, "push entered the scoring set"
    assert with_push["brier_log_loss"]["overall"]["p_ship"]["brier"] == pytest.approx(
        base["brier_log_loss"]["overall"]["p_ship"]["brier"], abs=1e-15)
    # ... but it IS counted, and it is NOT counted in the P&L denominator either.
    assert with_push["counts"]["pushes"] == 1
    assert with_push["pnl"]["n_money"] == 4, "a push has no stake to return"
    assert with_push["pnl"]["units"] == pytest.approx(1.0, abs=1e-12)


def test_half_win_and_half_loss_are_scored_fractionally_not_dropped():
    """`V` is a HALF-WIN and `U` is a HALF-LOSS. They move money on part of the
    stake, so they belong in both the scores (target 0.5) and the P&L."""
    # V at p_ship 0.8 -> (0.8-0.5)^2 = 0.09 ; U at p_ship 0.6 -> (0.6-0.0)^2 = 0.36
    rows = [
        _row("over15", "V", 0.80, 0.60, 2.00, 0.50),
        _row("over25", "U", 0.60, 0.60, 2.00, -0.50),
    ]
    rep = bt.backtest(rows)
    assert rep["brier_log_loss"]["overall"]["n"] == 2, "V/U must not be dropped"
    assert rep["brier_log_loss"]["overall"]["p_ship"]["brier"] == pytest.approx((0.09 + 0.36) / 2, abs=1e-12)
    # hit rate counts V as a win and U as a loss -> 1/2
    assert rep["pnl"]["hit_rate"] == pytest.approx(0.5, abs=1e-12)
    assert rep["pnl"]["units"] == pytest.approx(0.0, abs=1e-12)


def test_shares_match_the_ledger_alphabet():
    """`V` = half-win, `U` = half-loss. Reading `V` as a win and `U` as a loss
    would overstate the hit rate; reading `U` as a push would understate the
    loss. Assert the triples straight off `grading`'s own fractions."""
    assert bt._shares_for("W") == (1.0, 0.0, 0.0)
    assert bt._shares_for("V") == (0.5, 0.0, 0.5)
    assert bt._shares_for("P") == (0.0, 0.0, 1.0)
    assert bt._shares_for("U") == (0.0, 0.5, 0.5)
    assert bt._shares_for("L") == (0.0, 1.0, 0.0)
    # unknown / missing is UNKNOWN, never a default
    assert bt._shares_for("X") is None
    assert bt._shares_for(None) is None
    assert bt._shares_for("") is None


# ── unsettleable handling ─────────────────────────────────────────────────────
def test_unsettleable_rows_are_excluded_and_counted_with_their_reason():
    """A half-scoped market with no HT score cannot be graded from the FT score
    (grading.py: MISSING IS NOT ZERO). It must be EXCLUDED and COUNTED — never
    scored as a loss, which would punish the engine for a missing input."""
    bad = _row("sh_dc_1x", None, 0.99, 0.99, 1.30, None)
    bad["unsettleable_reason"] = "half-time score absent"
    rep = bt.backtest(BASE + [bad])
    o = rep["brier_log_loss"]["overall"]
    assert o["n"] == 4, "unsettleable row entered the scoring set"
    assert o["p_ship"]["brier"] == pytest.approx(WANT_BRIER_PSHIP, abs=1e-12)
    c = rep["counts"]
    assert c["total_rows"] == 5
    assert c["settled"] == 4
    assert c["excluded_unsettleable"] == 1
    assert c["excluded_reasons"] == {"half-time score absent": 1}


def test_a_row_with_a_missing_result_letter_is_excluded_not_scored_as_a_loss():
    """Same law, reached from the other direction: a null `result` with no
    reason string is still not a loss."""
    rep = bt.backtest(BASE + [_row("over35", None, 0.9, 0.9, 2.0, None)])
    assert rep["brier_log_loss"]["overall"]["n"] == 4
    assert rep["counts"]["excluded_unsettleable"] == 1
    assert "no recognised result letter" in rep["counts"]["excluded_reasons"]


# ── reliability ───────────────────────────────────────────────────────────────
def test_reliability_bins_skip_empty_bins_and_use_the_same_population():
    rep = bt.backtest(BASE)
    bins = rep["brier_log_loss"]["overall"]["reliability"]["p_ship"]
    assert sum(b["n"] for b in bins) == 4, "reliability must score exactly the graded rows"
    # 0.8 -> bin 8, 0.7 -> bin 7, 0.6 -> bin 6, 0.9 -> bin 9
    assert [b["bin"] for b in bins] == [6, 7, 8, 9]
    assert all(b["n"] > 0 for b in bins)
    # bin 6 holds p=0.6 which realised as a win -> 1.0
    b6 = next(b for b in bins if b["bin"] == 6)
    assert b6["hit_rate"] == pytest.approx(1.0, abs=1e-12)
    # bin 7 holds p=0.7 which realised as a loss -> 0.0
    b7 = next(b for b in bins if b["bin"] == 7)
    assert b7["hit_rate"] == pytest.approx(0.0, abs=1e-12)
    assert bins[0]["lo"] == 0.6 and bins[-1]["hi"] == 1.0


def test_reliability_top_bin_is_closed_so_p_equals_one_is_not_lost():
    rep = bt.backtest([_row("over15", "W", 1.0, 1.0, 2.0, 1.0)])
    bins = rep["brier_log_loss"]["overall"]["reliability"]["p_ship"]
    assert len(bins) == 1 and bins[0]["bin"] == 9 and bins[0]["n"] == 1


# ── loader shapes (R11) ───────────────────────────────────────────────────────
def test_loader_accepts_an_object_with_rows_and_a_bare_array(tmp_path: Path):
    payload = {"generated_utc": "2026-10-05T00:00:00Z", "rows": BASE, "summary": {}}
    obj = tmp_path / "obj.json"
    obj.write_text(json.dumps(payload), encoding="utf-8")
    arr = tmp_path / "arr.json"
    arr.write_text(json.dumps(BASE), encoding="utf-8")
    assert bt.load_rows(obj) == BASE
    assert bt.load_rows(arr) == BASE
    # both shapes score identically
    assert bt.backtest(bt.load_rows(obj))["brier_log_loss"]["overall"]["p_ship"]["brier"] == \
        bt.backtest(bt.load_rows(arr))["brier_log_loss"]["overall"]["p_ship"]["brier"]


def test_loader_rejects_malformed_input_loudly(tmp_path: Path):
    """A silently dropped row changes the denominator, so a bad row is an error."""
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"rows": [{"a": 1}, "not-an-object"]}), encoding="utf-8")
    with pytest.raises(ValueError, match="not objects"):
        bt.load_rows(bad)
    no_rows = tmp_path / "norows.json"
    no_rows.write_text(json.dumps({"summary": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="no 'rows'"):
        bt.load_rows(no_rows)
    scalar = tmp_path / "scalar.json"
    scalar.write_text(json.dumps(42), encoding="utf-8")
    with pytest.raises(ValueError, match="bare array"):
        bt.load_rows(scalar)
    with pytest.raises(OSError):
        bt.load_rows(tmp_path / "does-not-exist.json")


# ── P&L edge: missing price is UNKNOWN, not zero ──────────────────────────────
def test_missing_price_is_unknown_pnl_not_zero():
    """`grading.pnl_units` returns None when no price was captured. Reporting
    0.0 would read as 'broke even' — which is how a broken feed hides green."""
    row = _row("over15", "W", 0.8, 0.6, 2.0, None)
    row["odds"] = None
    rep = bt.backtest([row])
    assert rep["pnl"]["n_pnl_known"] == 0
    assert rep["pnl"]["n_pnl_unknown"] == 1
    assert rep["pnl"]["units"] == pytest.approx(0.0, abs=1e-12)
    assert rep["pnl"]["roi"] is None, "no valued rows => no ROI, not a fake 0"
    # but it is still a scored row: the outcome is known even if the P&L is not
    assert rep["brier_log_loss"]["overall"]["n"] == 1


# ── replay ────────────────────────────────────────────────────────────────────
def test_replay_degrades_gracefully_on_a_missing_sidecar(tmp_path: Path):
    """A measuring instrument that crashes tells you nothing about what it was
    measuring. The failure is recorded, the scores survive."""
    rep = bt.replay("2026-10-04", str(tmp_path / "nope.json"), BASE, out_dir=tmp_path)
    assert rep["ok"] is False
    assert "sidecar not found" in rep["error"]
    assert rep["n_settled"] == 4
    assert rep["runs"] == []


def test_replay_records_engine_failure_instead_of_raising(tmp_path: Path):
    """An unreadable sidecar makes the engine exit 2. That must land in the
    report, not in a traceback."""
    sidecar = tmp_path / "bad.json"
    sidecar.write_text("{not json", encoding="utf-8")
    rep = bt.replay("2026-10-04", str(sidecar), BASE, out_dir=tmp_path)
    assert rep["ok"] is False
    assert len(rep["runs"]) == 2, "both lambda bases must be attempted"
    for r in rep["runs"]:
        assert r["lambda_base"] in bt.LAMBDA_BASE_VALUES
        assert r["ok"] is False and r["error"]
    assert "stats" in rep["error"] and "market" in rep["error"]


def test_join_key_is_event_id_market_type_specifier_never_the_fixture_name():
    """R13: fixture names are not unique. Every row in BASE carries the SAME
    fixture name, so a name join would cross-wire all four legs."""
    keys = {bt._join_key(r) for r in BASE}
    assert all(k[0] == "sr:match:1" and k[1] in ("over15", "over25", "dc_12") for k in keys)
    assert len(keys) == 3, "marketType must be part of the key"
    slate_row = {"eventId": "sr:match:1", "marketType": "over15", "pShip": 0.42}
    assert bt._join_key(slate_row) in keys
    # a different event must NOT join
    assert bt._join_key({"eventId": "sr:match:2", "marketType": "over15"}) not in keys


# ── CLI ───────────────────────────────────────────────────────────────────────
def test_cli_writes_json_and_markdown_and_exits_zero(tmp_path: Path, capsys):
    rows_file = tmp_path / "rows.json"
    rows_file.write_text(json.dumps({"rows": BASE}), encoding="utf-8")
    out_dir = tmp_path / "out"
    assert bt.main(["--rows", str(rows_file), "--out-dir", str(out_dir)]) == 0
    jsons = sorted(out_dir.glob("*.json"))
    mds = sorted(out_dir.glob("*.md"))
    assert len(jsons) == 1 and len(mds) == 1, "one report pair per run"
    # stamp is UTC YYYYMMDDTHHMMSSZ
    assert jsons[0].stem[8] == "T" and jsons[0].stem.endswith("Z") and len(jsons[0].stem) == 16
    rep = json.loads(jsons[0].read_text(encoding="utf-8"))
    assert rep["brier_log_loss"]["overall"]["p_ship"]["brier"] == pytest.approx(WANT_BRIER_PSHIP, abs=1e-12)
    assert rep["slice"]["graded"] == 4
    md = mds[0].read_text(encoding="utf-8")
    assert "# Backtest report" in md and "0.3750" in md
    assert "wrote" in capsys.readouterr().out


def test_cli_accepts_repeated_rows_flags_and_merges_them(tmp_path: Path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(BASE[:2]), encoding="utf-8")
    b.write_text(json.dumps(BASE[2:]), encoding="utf-8")
    out_dir = tmp_path / "out"
    assert bt.main(["--rows", str(a), "--rows", str(b), "--out-dir", str(out_dir)]) == 0
    rep = json.loads(sorted(out_dir.glob("*.json"))[0].read_text(encoding="utf-8"))
    assert rep["slice"]["total_rows"] == 4
    assert rep["brier_log_loss"]["overall"]["n"] == 4


def test_cli_replay_date_requires_a_sidecar(tmp_path: Path):
    assert bt.main(["--rows", str(tmp_path / "x.json"), "--replay-date", "2026-10-04"]) == 2


def test_cli_reports_an_unreadable_rows_file_without_a_traceback(tmp_path: Path):
    assert bt.main(["--rows", str(tmp_path / "missing.json")]) == 2


def test_markdown_report_renders_every_section(tmp_path: Path):
    rep = bt.backtest(BASE + [_row("over35", "P", 0.05, 0.02, 2.0, 0.0)],
                      replay={"date": "2026-10-04", "sidecar": "x", "ok": False,
                              "error": "sidecar not found: x", "runs": [],
                              "join_key": ["eventId", "marketType", "specifier"],
                              "join_note": "never by fixture name"})
    md = bt.render_markdown(rep)
    for heading in ("## Brier / log-loss", "## Calibration", "### Reliability — `p_ship`",
                    "### Reliability — `q`", "## Flat-stake P&L", "## Counts by family",
                    "## Reference check", "## Replay"):
        assert heading in md, heading
    assert "replay did not run" in md


# ── the acceptance gate ───────────────────────────────────────────────────────
@pytest.mark.skipif(not Path(bt.DEFAULT_ROWS).is_file(),
                    reason=f"golden rows not present: {bt.DEFAULT_ROWS}")
def test_golden_rows_reproduce_the_plan_reference_numbers():
    """THE ACCEPTANCE TEST. Phase 1 exists to produce these six numbers; if the
    harness drifts, every later phase is being judged against a ruler that moved.

    Slice: all 138 golden rows minus the 1 unsettleable = 137 settled, minus the
    3 pure pushes = **134 graded rows**. Not a board/engine slice — the plan's
    numbers describe the whole ledger.
    """
    rows = bt.load_rows(bt.DEFAULT_ROWS)
    rep = bt.backtest(rows)
    s, tol = rep["slice"], bt.REFERENCE["tolerance"]
    assert s["total_rows"] == 138
    assert s["excluded_unsettleable"] == 1
    # the `counts` block must agree with `slice` — they are two views of one
    # partition, and a total that disagrees is a double-counted denominator
    c = rep["counts"]
    assert c["total_rows"] == s["total_rows"] == 138
    assert c["settled"] == s["settled"] == 137
    assert c["excluded_unsettleable"] == 1
    assert c["pushes"] == 3 and c["graded"] == 134
    assert c["settled"] - c["pushes"] == c["graded"]
    # the family census is a census of SETTLED rows, so it sums to `settled`
    # (not to `total_rows`) — an unsettleable row has no family to count under
    assert sum(c["by_family_settled"].values()) == c["settled"]
    assert s["settled"] == 137
    assert s["pushes_excluded"] == 3
    assert s["graded"] == 134 == rep["brier_log_loss"]["overall"]["n"]

    o = rep["brier_log_loss"]["overall"]
    assert o["p_ship"]["brier"] == pytest.approx(0.1863, abs=tol)
    assert o["p_ship"]["log_loss"] == pytest.approx(0.5622, abs=tol)
    assert o["q"]["brier"] == pytest.approx(0.1805, abs=tol)
    assert o["q"]["log_loss"] == pytest.approx(0.5444, abs=tol)

    mo, pnl = rep["mean_overconfidence"], rep["pnl"]
    assert mo["p_ship"]["mean_pred"] == pytest.approx(0.796, abs=0.001)
    assert mo["q"]["mean_pred"] == pytest.approx(0.752, abs=0.001)
    assert mo["hit_rate"] == pytest.approx(0.731, abs=0.001)
    assert pnl["roi"] == pytest.approx(-0.056, abs=0.001)

    assert rep["reference_check"]["all_ok"] is True


@pytest.mark.skipif(not Path(bt.DEFAULT_ROWS).is_file(),
                    reason=f"golden rows not present: {bt.DEFAULT_ROWS}")
def test_golden_family_breakdown_reconstructs_the_overall_scores():
    """Same invariant as the 4-row test, on real data: a per-family breakdown
    that does not add back to its own total is a reporting bug, not a finding."""
    rep = bt.backtest(bt.load_rows(bt.DEFAULT_ROWS))
    o = rep["brier_log_loss"]["overall"]
    by_fam = rep["brier_log_loss"]["by_family"]
    assert sum(b["n"] for b in by_fam.values()) == o["n"] == 134
    for key in ("p_ship", "q"):
        for score in ("brier", "log_loss"):
            weighted = math.fsum(b[key][score] * b[key]["n"] for b in by_fam.values()) / o["n"]
            assert weighted == pytest.approx(o[key][score], abs=1e-12), f"{key}.{score}"