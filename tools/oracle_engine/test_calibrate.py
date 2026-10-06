"""Phase 4 tests: market shrinkage `p_final = q + k*(p_ship - q)`, the per-family
`k` fit, its `n >= 30` ladder, and the anchor caps that precede it.

THE MEASURED FINDING IS PINNED HERE, INCLUDING THE FAILURE
---------------------------------------------------------
`test_calibration_does_not_produce_a_separable_edge_on_the_golden_slice` asserts
that the cross-validated paired band still CONTAINS ZERO and that the aggregate
log-loss is WORSE than the price's. Those are the honest Phase 4 numbers. They are
pinned for the same reason `backtest.REFERENCE` is: a measurement that silently
changes is worse than a measurement that is wrong on the record. If a later phase
does produce a separable edge, this test fails LOUDLY and the change has to be
justified rather than absorbed.

Do not "fix" this test by loosening the tolerance. The whole value of the result
is that it is unfalsifiable-by-taste.
"""
from __future__ import annotations

import json
import math
import random
from datetime import datetime
from pathlib import Path

import pytest

from tools.oracle_engine import anchor, backtest as BT, calibrate as C
from tools.oracle_engine.candidates import build_fixture
from tools.settlement.families import FAMILIES, family_of

NOW = datetime(2026, 10, 4, 9, 0)
GOLDEN = Path("docs/evidence/golden/settled_rows_2026-10.json")


def _golden_rows() -> list[dict]:
    if not GOLDEN.exists():  # pragma: no cover - the golden file is committed
        pytest.skip(f"missing golden rows {GOLDEN}")
    return BT.load_rows(GOLDEN)


# ── the transform ────────────────────────────────────────────────────────────
def test_k_one_is_the_identity_and_k_zero_is_the_price():
    assert C.shrink(0.80, 0.70, 1.0) == pytest.approx(0.80)
    assert C.shrink(0.80, 0.70, 0.0) == pytest.approx(0.70)


def test_shrink_lands_between_q_and_p_ship_for_every_k():
    for k in (0.0, 0.13, 0.5, 0.87, 1.0):
        out = C.shrink(0.85, 0.60, k)
        assert 0.60 - 1e-12 <= out <= 0.85 + 1e-12


def test_shrink_is_monotone_in_k():
    vals = [C.shrink(0.9, 0.5, k / 10) for k in range(11)]
    assert vals == sorted(vals)


def test_shrink_clamps_k_into_the_unit_interval():
    """An out-of-domain `k` from a hand-edited fixture is clamped, not trusted."""
    assert C.shrink(0.9, 0.5, 5.0) == pytest.approx(C.shrink(0.9, 0.5, 1.0))
    assert C.shrink(0.9, 0.5, -5.0) == pytest.approx(C.shrink(0.9, 0.5, 0.0))


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_k_or_probability_is_passed_through_not_propagated(bad):
    """A NaN reaching `ev_ship` silently drops a leg from every downstream
    comparison; it must not travel through the calibration.

    The law is the SECOND and THIRD assertions: a non-finite `q` or a non-finite
    `k` must leave the probability standing rather than blend a NaN into it.

    This test used to open with `assert isinstance(out, float) and
    math.isnan(out) if math.isnan(bad) else out == bad`, which parses as a
    conditional expression and reduced to `inf == inf` / `nan is nan` — a
    self-identity check on the input that asserted nothing. It also claimed the
    opposite of the code: `shrink` deliberately RETURNS a non-finite `p`
    unchanged rather than clamping it, so pinning a clamp here would have
    asserted the wrong contract.
    """
    assert C.shrink(0.8, bad, 0.5) == 0.8
    assert C.shrink(0.8, 0.5, bad) == 0.8


# ── the search ────────────────────────────────────────────────────────────────
def test_golden_min_finds_a_known_interior_minimum():
    f = lambda x: (x - 0.3) ** 2  # noqa: E731 - a one-line objective reads better inline
    assert C.golden_min(f, 0.0, 1.0) == pytest.approx(0.3, abs=1e-6)


def test_golden_min_respects_the_domain_endpoints():
    assert C.golden_min(lambda x: -x, 0.0, 1.0) == pytest.approx(1.0)
    assert C.golden_min(lambda x: x, 0.0, 1.0) == pytest.approx(0.0)


def test_golden_min_is_deterministic():
    f = lambda x: (x - 0.618) ** 2 + 0.01 * math.sin(9 * x)  # noqa: E731
    assert C.golden_min(f, 0.0, 1.0) == C.golden_min(f, 0.0, 1.0)


def _synthetic(k_true: float, n: int = 2000, seed: int = 20261005):
    """Rows whose log-loss-minimising `k` is `k_true` BY CONSTRUCTION.

    Pick a market fair `q` and an engine belief `p_ship = q + d`. The OUTCOME is
    drawn Bernoulli(`r`) where `r = q + k_true * d`, so the truth is the price
    moved `k_true` of the way toward the engine — and `k = k_true` is exactly the
    setting that predicts `r`. Any other `k` over- or under-shoots.

    Two earlier constructions were WRONG, and this function is the fix:

    * hard `y in {0,1}` labels with `d = +-0.2`: log-loss then rewards pushing `p`
      as far from `q` toward the label as possible, so the optimum lands at
      `k = 1` for ANY planted `k < 1`. A search that "recovers" a planted `k`
      under that construction is measuring the construction.
    * drawing `y ~ Bernoulli(p_ship)` with `k_true` planted inside `p_ship`: that
      makes `p_ship` itself the truth, so the optimum is `k = 1` again.
    """
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        q = 0.30 + 0.40 * rng.random()
        d = 0.30 * (2.0 * rng.random() - 1.0)
        r = q + k_true * d
        rows.append((q + d, q, 1.0 if rng.random() < r else 0.0))
    return rows


def test_fit_k_recovers_a_synthetic_known_k():
    """If the search cannot find a planted optimum it cannot be trusted to find a
    real one. Tolerance 0.03: the objective is FLAT (on the real golden slice a
    0.4-wide stretch of `k` moves log-loss by <0.001), so the empirical minimum
    over 2000 simulated rows sits ~0.02 from the planted value. Tightening this
    would be measuring the seed, not the search."""
    for k_true in (0.0, 0.25, 0.42, 0.75, 1.0):
        trips = _synthetic(k_true)
        k, ll = C.fit_k(trips)
        assert k == pytest.approx(k_true, abs=0.03), f"planted k={k_true}, found {k}"
        assert ll == pytest.approx(C.objective(trips, k), abs=1e-12)
        # The planted value really is AT the minimum, not merely near it.
        for probe in (0.0, 0.5, 1.0):
            if abs(probe - k_true) > 0.05:
                assert C.objective(trips, k_true) <= C.objective(trips, probe) + 1e-12


def test_fit_k_on_an_empty_sample_is_the_identity_not_zero():
    """'We could not measure this' must not read as 'the measurement said zero'.
    `1.0` is the no-op; `0.0` would silently ship the price."""
    assert C.fit_k([]) == (1.0, None)


# ── the n >= 30 ladder ────────────────────────────────────────────────────────
def _rows(n: int, *, family_mt: str = "over25", date: str = "2026-10-02",
          k_true: float = 0.0, prefix: str = "e", seed: int = 20261005) -> list[dict]:
    """Ledger rows whose fitted `k` for their family is `k_true` by construction.

    `seed` MUST differ per family. `_synthetic` is seeded, so two calls with the
    same seed return the SAME 2000 triples — a test that planted `totals` at
    k=0.0 and `dc` at k=0.6 with one seed was actually handing both families
    identical k=0.0 rows and then asserting `dc` recovers 0.6. The families
    differ only by `marketType`, so the planted value has to be varied through
    the seed, not just the parameter.
    """
    return [{"date": date, "eventId": f"{prefix}{i}", "marketType": family_mt,
             "result": "W" if y else "L", "odds": 2.0, "p_ship": p, "q": q}
            for i, (p, q, y) in enumerate(_synthetic(k_true, seed=seed)[:n])]


def test_family_at_or_above_the_minimum_fits_its_own_k():
    rows = (_rows(1200, k_true=0.0, seed=101)
            + _rows(400, family_mt="dc_1x", k_true=0.6, prefix="d", seed=202))
    tbl = C.fit_table(rows)
    assert tbl["families"]["totals"]["n"] == 1200
    assert tbl["families"]["dc"]["n"] == 400
    for fam in ("totals", "dc"):
        assert tbl["families"][fam]["source"] == "family"
        # `applied_k` is this family's OWN fit, never the global's.
        assert tbl["families"][fam]["applied_k"] == pytest.approx(tbl["families"][fam]["k"])


def test_family_below_the_minimum_inherits_the_global_k_not_its_own_fit():
    """The discriminator is the global value: it is planted away from both 1.0
    (the "no data, do nothing" answer) and 0.0 (the "trust the price" answer), so
    an implementation that hard-codes either rung fails here."""
    rows = (_rows(1200, k_true=0.6, seed=303)
            + _rows(9, family_mt="ah_home_minus15", k_true=0.0, prefix="a", seed=404))
    tbl = C.fit_table(rows)
    ah = tbl["families"]["ah"]
    assert ah["n"] == 9 < C.MIN_FAMILY_N
    assert tbl["global"]["usable"] is True
    assert 0.2 < tbl["global"]["k"] < 1.0, "the planted global must be distinguishable from 0 and 1"
    assert ah["source"] == "global"
    assert ah["applied_k"] == pytest.approx(tbl["global"]["k"])
    # Its OWN fit is still recorded, so the decision is auditable rather than silent.
    assert C._valid_k(ah["k"])


def test_when_the_global_sample_is_also_thin_the_family_runs_at_k_one():
    rows = _rows(10, k_true=0.0) + _rows(10, family_mt="dc_1x", k_true=0.0, prefix="d")
    tbl = C.fit_table(rows)
    assert tbl["global"]["usable"] is False
    for fam in ("totals", "dc"):
        assert tbl["families"][fam]["source"] == "identity"
        assert tbl["families"][fam]["applied_k"] == 1.0


def test_every_family_gets_an_entry_including_the_empty_ones():
    tbl = C.fit_table(_rows(40, k_true=0.0))
    assert set(tbl["families"]) == set(FAMILIES)
    assert tbl["families"]["corners"]["n"] == 0
    assert tbl["families"]["corners"]["source"] == "global"
    assert C._valid_k(tbl["families"]["corners"]["applied_k"])


# ── table resolution / degradation ────────────────────────────────────────────
def test_missing_table_resolves_to_the_identity(tmp_path):
    assert C.k_for("totals", C.load_table(tmp_path / "nope.json")) == 1.0
    assert C.k_source("totals", C.load_table(tmp_path / "nope.json")) == "identity"


@pytest.mark.parametrize("body", [
    "{not json",
    "[]",
    '"a string"',
    "null",
    '{"families": "not-a-dict"}',
    '{"families": {"totals": "not-a-dict"}}',
    '{"families": {"totals": {}}}',
])
def test_a_corrupt_table_never_raises_and_never_becomes_k_zero(tmp_path, body):
    """The dangerous corruption is the one that reads as `k = 0`, because `k = 0`
    IMPROVES the measured log-loss and would look like a passing gate."""
    p = tmp_path / "calibration_k.json"
    p.write_text(body, encoding="utf-8")
    tbl = C.load_table(p)
    assert C.k_for("totals", tbl) == 1.0


@pytest.mark.parametrize("bad_k", ["0.4", None, True, 1.5, -0.1, float("nan")])
def test_an_invalid_k_in_the_table_is_rejected_not_coerced(tmp_path, bad_k):
    tbl = {"families": {"totals": {"applied_k": bad_k, "source": "family"}}}
    assert C.k_for("totals", tbl) == 1.0


def test_bool_is_not_a_valid_k_even_though_bool_is_an_int():
    assert not C._valid_k(True)
    assert not C._valid_k(False)
    assert C._valid_k(1.0)


def test_a_family_absent_from_the_table_inherits_the_global():
    tbl = {"global": {"k": 0.3},
           "families": {"totals": {"applied_k": 0.7, "source": "family"}}}
    assert C.k_for("totals", tbl) == 0.7
    assert C.k_for("dc", tbl) == 0.3
    assert C.k_source("dc", tbl) == "global"


def test_round_trip_through_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("ORACLE_CALIBRATION", "on")
    tbl = C.fit_table(_rows(40, k_true=0.0))
    p = C.save_table(tbl, tmp_path / "sub" / "calibration_k.json")
    assert json.loads(p.read_text(encoding="utf-8")) == tbl
    assert C.k_for("totals", C.load_table(p)) == tbl["families"]["totals"]["applied_k"]


# ── the ORACLE_CALIBRATION gate ──────────────────────────────────────────────
def test_application_is_off_unless_explicitly_enabled(monkeypatch, tmp_path):
    """A fitted table on disk is EVIDENCE, not a policy switch.

    `k = 0` is the fitted value for every family on the golden slice, and
    `selection._edge` is `p_ship - q_fair`, so at `k = 0` the edge is identically
    zero and no leg can clear `VALUE_MIN_EDGE_PP` — the board goes empty. Whether
    the engine should ship nothing is a Phase 9 product decision, not something a
    JSON file gets to decide by being present."""
    monkeypatch.delenv("ORACLE_CALIBRATION", raising=False)
    p = tmp_path / "calibration_k.json"
    C.save_table(C.fit_table(_rows(40, k_true=0.0)), p)
    assert json.loads(p.read_text(encoding="utf-8"))["global"]["k"] == 0.0
    assert C.calibration_enabled() is False
    assert C.load_table(p) == {}
    assert C.k_for("totals", C.load_table(p)) == 1.0
    assert C.calibrate(0.9, 0.7, "over25", C.load_table(p)) == pytest.approx(0.9)


@pytest.mark.parametrize("raw", ["on", "ON", " on "])
def test_the_gate_enables_on_exactly_on(monkeypatch, raw):
    monkeypatch.setenv("ORACLE_CALIBRATION", raw)
    assert C.calibration_enabled() is True


@pytest.mark.parametrize("raw", ["", "1", "true", "yes", "enabled", "off", "onn", "typo"])
def test_an_unrecognised_gate_value_resolves_to_off(monkeypatch, raw):
    """A typo must never half-apply a policy."""
    monkeypatch.setenv("ORACLE_CALIBRATION", raw)
    assert C.calibration_enabled() is False


def test_the_gate_does_not_affect_analysis(monkeypatch):
    """`fit_table` / `cross_validate` / `in_sample_report` must keep working with
    the gate off — that is how the acceptance numbers get produced at all."""
    monkeypatch.delenv("ORACLE_CALIBRATION", raising=False)
    rows = _golden_rows()
    assert C.fit_table(rows)["n_graded"] == 134
    assert C.cross_validate(rows)["ok"] is True
    assert C.in_sample_report(rows)["n"] == 134


def test_calibrate_classifies_with_the_canonical_family_map():
    """A half-scoped BTTS line must reach the BTTS bucket (`family_of` checks the
    BTTS branch before the half-scope rule), not `half` — otherwise it inherits
    the wrong family's `k`."""
    tbl = {"families": {"totals": {"applied_k": 0.25, "source": "family"},
                        "btts": {"applied_k": 0.9, "source": "family"}}}
    assert family_of("sh_over25") == "totals"
    assert family_of("sh_btts_yes") == "btts"
    assert C.calibrate(0.9, 0.7, "sh_over25", tbl) == pytest.approx(0.7 + 0.25 * 0.2)
    assert C.calibrate(0.9, 0.7, "sh_btts_yes", tbl) == pytest.approx(0.7 + 0.9 * 0.2)
    # An unrecognised token lands in `other`, which has no entry here, so it
    # inherits the global — never a neighbour's statistic by accident.
    assert family_of("mystery_market") == "other"


# ── the sample is the acceptance sample ───────────────────────────────────────
def test_graded_slice_excludes_pushes_and_unsettleable_rows():
    rows = [
        {"result": "W", "p_ship": 0.8, "q": 0.7},                    # graded
        {"result": "P", "p_ship": 0.8, "q": 0.7},                    # push -> out
        {"result": "W", "p_ship": 0.8, "q": 0.7,
         "unsettleable_reason": "no HT"},                             # unsettleable -> out
        {"result": "V", "p_ship": 0.8, "q": 0.7},                    # half-win -> graded
    ]
    assert len(C.graded_rows(rows)) == 2
    assert C.triples(rows)[1][2] == 0.5  # the half-win's fractional target


def test_the_calibration_sample_matches_the_harness_sample_on_the_golden_slice():
    """The decisive structural check: `backtest` grades 134 rows and so must we.
    `backtest._triples` does NOT filter pushes (its caller does), which is exactly
    the trap this pins."""
    rows = _golden_rows()
    graded = BT.backtest(rows)
    n_harness = graded["brier_log_loss"]["overall"]["n"]
    assert n_harness == 134
    assert len(C.triples(rows)) == n_harness
    assert len(C.graded_rows(rows)) == n_harness
    assert sum(len(v) for v in C.family_partitions(rows).values()) == n_harness


def test_calibrate_agrees_with_the_harness_on_log_loss():
    """One scoring rule, imported. Two copies is two numbers."""
    rows = _golden_rows()
    ours = C._log_loss([(p, y) for p, _q, y in BT._triples(C.graded_rows(rows))])
    theirs = BT.backtest(rows)["brier_log_loss"]["overall"]["p_ship"]["log_loss"]
    assert ours == pytest.approx(theirs, abs=1e-12)


# ── cross-validation ──────────────────────────────────────────────────────────
def test_cv_folds_partition_the_rows_and_never_train_on_the_held_out_date():
    rows = C.graded_rows(_golden_rows())
    cv = C.cross_validate(_golden_rows())
    assert cv["ok"] is True
    assert len(cv["folds"]) == 3
    # Each fold splits the WHOLE graded slice: nothing is dropped between folds
    # and nothing is counted twice.
    for f in cv["folds"]:
        assert f["n_train"] > 0 and f["n_test"] > 0
        assert f["n_train"] + f["n_test"] == len(rows)


def test_cv_is_not_the_in_sample_number():
    """The two must differ. If they ever matched, the CV would be leaking."""
    rows = _golden_rows()
    cv = C.cross_validate(rows)
    ins = C.in_sample_report(rows)
    assert cv["p_calibrated"]["log_loss"] != pytest.approx(ins["p_calibrated"]["log_loss"], abs=1e-9)


def test_cv_on_rows_without_dates_fails_loudly_rather_than_scoring_nothing():
    bad = [{"eventId": "a", "marketType": "over25", "result": "W", "p_ship": 0.8, "q": 0.7,
            "odds": 2.0, "date": "", "kickoffUtc": ""}]
    out = C.cross_validate(bad)
    assert out["ok"] is False and "no dates" in out["error"]


# ── the measured finding, pinned ──────────────────────────────────────────────
def test_calibration_does_not_produce_a_separable_edge_on_the_golden_slice():
    """THE PHASE 4 RESULT, pinned including its failure.

    On 134 graded rows over 3 dates the fitted `k` is 0 for every family — the
    log-loss-minimising move is to discard the model and ship the price. Held out
    by date, that `k` is NOT stable (two folds fit 0.0, one fits ~0.46), so the
    cross-validated engine lands BETWEEN the two:

        aggregate log-loss  0.5566  vs the price's 0.5444   -> WORSE
        paired d_brier      +0.0034  95% CI [-0.0012, +0.0079]  -> CONTAINS ZERO
        Brier skill score   0.0640  vs the price's 0.0811   -> WORSE

    So the tightened acceptance gate is NOT met: the paired band does not exclude
    zero, and the aggregate is worse than the price. That is the honest finding,
    and Phase 9's flip/no-flip decision has to be made on it.
    """
    rows = _golden_rows()
    cv = C.cross_validate(rows)
    paired = cv["paired"]
    ci = paired["d_brier_ci95"]

    assert paired["n"] == 134
    assert paired["model_beats_price"] is False, (
        "the paired band now excludes zero — re-open the Phase 4 acceptance "
        "discussion rather than loosening this assertion")
    assert ci[0] < 0 < ci[1], f"expected a band spanning zero, got {ci}"
    assert cv["p_calibrated"]["log_loss"] > cv["q"]["log_loss"]
    assert cv["brier_skill_score_p"] < cv["brier_skill_score_q"]


def test_the_fitted_k_is_zero_on_the_golden_slice_so_the_model_adds_nothing():
    """The fitted `k` for every family with data is 0.0, and the unconstrained
    optimum is NEGATIVE (~-0.55). Both are recorded rather than acted on:
    `k < 0` would mean 'bet against the model', a different product decision."""
    tbl = C.fit_table(_golden_rows())
    assert tbl["n_graded"] == 134
    assert tbl["global"]["k"] == pytest.approx(0.0, abs=1e-6)
    for fam in ("totals", "dc"):
        assert tbl["families"][fam]["n"] >= C.MIN_FAMILY_N
        assert tbl["families"][fam]["source"] == "family"
        assert tbl["families"][fam]["applied_k"] == pytest.approx(0.0, abs=1e-6)
    for fam in ("ah", "dnb", "goal-bounds", "other"):
        assert tbl["families"][fam]["n"] < C.MIN_FAMILY_N
        assert tbl["families"][fam]["source"] == "global"


def test_the_unconstrained_optimum_is_negative_and_is_deliberately_not_shipped():
    rows = C.triples(_golden_rows())
    k = C.golden_min(lambda x: C.objective(rows, x), -1.0, 1.0)
    assert k < 0.0
    assert C.K_MIN == 0.0, "the search domain must not widen to admit `bet against the model`"
    assert C.objective(rows, k) < C.objective(rows, 0.0)


def test_the_baseline_paired_band_is_reproduced_still_containing_zero():
    """Phase 1's number, re-measured here so this module cannot be blamed for a
    drifting baseline."""
    paired = BT._paired(BT._triples(C.graded_rows(_golden_rows())))
    assert paired["rows_model_closer"] == 97
    assert paired["d_brier_mean"] == pytest.approx(0.005764, abs=5e-5)
    assert paired["model_beats_price"] is False


# ── anchor: the caps that precede calibration ────────────────────────────────
def test_lambda_base_caps_the_weight_below_the_owner_ceiling():
    assert anchor.model_weight(100, True, 20, "over25", lambda_base="market") == pytest.approx(0.25)
    assert anchor.model_weight(100, True, 20, "over25", lambda_base="stats") == pytest.approx(0.15)
    assert anchor.MODEL_W_CAP_MARKET_BASE < anchor.MODEL_W_CAP
    assert anchor.MODEL_W_CAP_STATS_BASE < anchor.MODEL_W_CAP_MARKET_BASE


def test_omitting_lambda_base_is_exactly_the_pre_phase_4_weight():
    """`lambda_base` is additive: every existing caller and test is unaffected."""
    for mt in ("over25", "ah_away", "dc_1x", "under35"):
        assert anchor.model_weight(88, True, 12, mt) == pytest.approx(
            min(0.40, 0.15 + 0.15 * 0.88 + 0.10))


@pytest.mark.parametrize("unknown", [None, "", "  ", "MARKETS", "typo", 7])
def test_an_unknown_lambda_base_applies_no_cap_and_guesses_nothing(unknown):
    """Mapping an unknown base onto the stricter `stats` cap would move every
    shipped probability toward the price on the strength of a typo — and since
    `k -> 0` is the log-loss floor, that would manufacture a passing gate."""
    assert anchor.inner_cap(unknown) == anchor.MODEL_W_CAP


def test_lambda_base_is_case_and_whitespace_insensitive():
    assert anchor.inner_cap("  MARKET ") == anchor.MODEL_W_CAP_MARKET_BASE
    assert anchor.inner_cap("Stats") == anchor.MODEL_W_CAP_STATS_BASE


def test_the_cap_composes_with_sample_damping_not_instead_of_it():
    assert anchor.model_weight(100, True, 2, "over25", lambda_base="market") == pytest.approx(0.25 * 0.4)
    assert anchor.model_weight(100, True, 5, "over25", lambda_base="stats") == pytest.approx(0.15 * 0.6)
    # An absent min_n is UNKNOWN, not thin: no damping.
    assert anchor.model_weight(100, True, None, "over25", lambda_base="stats") == pytest.approx(0.15)


def test_totals_families_are_now_damped_on_the_same_bands_as_side_families():
    """The Phase 4 extension. Previously a totals leg on 2 games of history
    carried a HIGHER weight than a handicap leg on 8, because both are estimated
    from the same thin sample by the same ensemble."""
    for mt in ("over25", "under35", "btts_yes", "team_home_over25"):
        assert anchor.is_damped_family(mt)
        assert anchor.model_weight(100, True, 2, mt) == pytest.approx(0.40 * 0.4)
        assert anchor.model_weight(100, True, 5, mt) == pytest.approx(0.40 * 0.6)
        assert anchor.model_weight(100, True, 8, mt) == pytest.approx(0.40)


def test_families_the_model_does_not_price_on_min_n_are_not_damped():
    for mt in ("corners_over_8_5", "sot_over_4_5", "gb_away_1_3"):
        assert not anchor.is_damped_family(mt)
        assert anchor.model_weight(100, True, 2, mt) == pytest.approx(0.40)


def test_side_families_are_still_damped():
    for mt in ("ah_away_minus15", "dc_1x", "dnb_home", "match_result"):
        assert anchor.is_damped_family(mt)


# ── candidates: calibration lands before ev_ship, and p_blend survives ─────────
def _event():
    return {
        "eventId": "sr:match:9", "home": "Alpha FC", "away": "Beta FC",
        "league": "U19 Northern League", "kickoff_utc": "2026-10-05T14:00:00Z",
        "odds": {"allMarkets": [
            {"id": "16", "name": "Handicap", "specifier": "hcp=0.5",
             "outcomes": [{"id": "1714", "desc": "Home (+0.5)", "odds": "1.90"},
                          {"id": "1715", "desc": "Away (-0.5)", "odds": "1.90"}]},
            {"id": "1", "name": "1X2", "specifier": None,
             "outcomes": [{"id": "1", "desc": "Home", "odds": "4.20"},
                          {"id": "2", "desc": "Draw", "odds": "3.60"},
                          {"id": "3", "desc": "Away", "odds": "1.80"}]}]},
        "stats": {},
    }


def _analysis():
    return {"candidates": [{"marketId": "16", "specifier": "hcp=0.5", "marketName": "Handicap",
                            "selection": "Away (-0.5)", "bookOdds": "1.90"}],
            "model": {"res": [0.20, 0.25, 0.55],
                      "ft": {(0, 0): 0.05, (1, 0): 0.10, (0, 1): 0.15, (1, 1): 0.10, (2, 1): 0.10,
                             (1, 2): 0.20, (2, 0): 0.10, (0, 2): 0.20},
                      "o25": 0.5, "hasRealXg": False, "mu": 2.6, "lh": 1.2, "la": 1.4}}


def _candidates(table=None, monkeypatch=None) -> list[dict]:
    if table is not None:
        monkeypatch.setattr(C, "load_table", lambda *a, **k: table)
    return build_fixture(_event(), _analysis(), now=NOW)["candidates"]


def test_p_ship_is_the_calibrated_value_and_p_blend_is_kept_as_a_diagnostic(monkeypatch):
    tbl = {"families": {"ah": {"applied_k": 0.5, "source": "family"}}}
    rows = _candidates(tbl, monkeypatch)
    ah = next(r for r in rows if r["market_type"] == "ah_away_minus05")
    assert ah["p_ship"] == pytest.approx(ah["q_fair"] + 0.5 * (ah["p_blend"] - ah["q_fair"]))
    assert ah["p_blend"] != ah["p_ship"]
    assert ah["calibration_k"] == 0.5
    assert ah["calibration_source"] == "family"


def test_ev_ship_is_computed_from_the_calibrated_probability(monkeypatch):
    """The ordering is the point: if `ev_ship` were built from `p_blend` the
    correction would be cosmetic and every EV-based gate would read the
    uncorrected number."""
    tbl = {"families": {"ah": {"applied_k": 0.5, "source": "family"}}}
    rows = _candidates(tbl, monkeypatch)
    ah = next(r for r in rows if r["market_type"] == "ah_away_minus05")
    assert ah["ev_ship"] == pytest.approx((1.0 - ah["p_push"]) * (ah["p_ship"] * ah["odds"] - 1.0))
    assert ah["ev_ship"] != pytest.approx((1.0 - ah["p_push"]) * (ah["p_blend"] * ah["odds"] - 1.0))


def test_with_no_usable_table_the_candidate_is_exactly_the_pre_phase_4_candidate(monkeypatch):
    """Identity calibration must be a true no-op: same `p_ship`, same `p_blend`,
    same `ev_ship` as the un-calibrated engine."""
    rows = _candidates({}, monkeypatch)
    for r in rows:
        assert r["p_ship"] == pytest.approx(r["p_blend"])
        assert r["ev_ship"] == pytest.approx((1.0 - r["p_push"]) * (r["p_ship"] * r["odds"] - 1.0))
        assert r["calibration_k"] == 1.0
        assert r["calibration_source"] == "identity"


def test_the_stake_is_not_scaled_by_the_calibration():
    """`stake_pct_v3` already reads `p`. Scaling both would apply the same
    correction twice — not a conservative version of it, a different (and
    double-discounted) policy.

    Asserted at the SOURCE level rather than through a stake number, because a
    stake number cannot distinguish "the stake was left alone" from "the stake was
    scaled and the result happened to be small": on this fixture the Value leg
    stakes 0.0 either way, so any behavioural assertion here would be vacuous. A
    source guard fails loudly the moment someone adds the factor back.
    """
    here = Path(__file__).resolve().parent
    for name in ("staking.py", "selection.py", "run.py"):
        src = (here / name).read_text(encoding="utf-8")
        assert "calibration_k" not in src, f"{name} reads calibration_k; the stake must not be scaled by k"
        assert "k_source" not in src, f"{name} reads k_source; the stake must not be scaled by k"
    # run.py MAY stamp the fitted table onto the artifact for the Phase 7
    # reproducibility footer — that is reporting, not sizing. It is allowed to
    # call `calibrate.load_table()` but must never route the result into a stake,
    # so the guard above (which reads the same source text) is what still holds
    # the line: `stake_pct`/`stakePct` must never be a function of `k`.


def test_candidates_exposes_the_k_it_used_so_the_correction_is_auditable():
    """The gap between `p_blend` and `p_ship` IS the calibration. Both fields and
    the `k` that produced them survive onto the candidate so Phase 7 can render
    the difference rather than assert it."""
    import tools.oracle_engine.candidates as CD

    src = Path(CD.__file__).read_text(encoding="utf-8")
    for field in ('"p_blend"', '"p_ship"', '"calibration_k"', '"calibration_source"'):
        assert field in src
    # `ev_ship` must read `p_ship`, never `p_blend`.
    assert "(1.0 - p_push) * (p_ship * odds - 1.0)" in src
    assert "(1.0 - p_blend * odds" not in src


def test_model_weight_threads_lambda_base_through_to_the_candidate(monkeypatch):
    """Phase 2's key is read from the analysis dict; when it is absent the weight
    is the pre-Phase-4 one, so the two phases compose without either waiting.

    Asserted against `anchor.model_weight` computed independently rather than
    against a bigger/smaller number: with a sparse sidecar the floor is what binds,
    so a bare "market is lower" assertion would pass vacuously.
    """
    import tools.oracle_engine.candidates as CD

    base_out = build_fixture(_event(), _analysis(), now=NOW)
    base_rows = {r["market_type"]: r for r in base_out["candidates"]}
    mt = "ah_away_minus05"
    assert base_rows[mt]["model_weight"] == pytest.approx(
        anchor.model_weight(base_out["fixture"]["dqs"], False, None, mt))

    analysis = _analysis()
    analysis["model"]["lambdaBase"] = "market"
    mkt_out = build_fixture(_event(), analysis, now=NOW)
    mkt_rows = {r["market_type"]: r for r in mkt_out["candidates"]}
    assert mkt_rows[mt]["model_weight"] == pytest.approx(
        anchor.model_weight(mkt_out["fixture"]["dqs"], False, None, mt, lambda_base="market"))
    assert mkt_rows[mt]["model_weight"] <= anchor.MODEL_W_CAP_MARKET_BASE

    analysis["model"]["lambdaBase"] = "stats"
    st_rows = {r["market_type"]: r for r in build_fixture(_event(), analysis, now=NOW)["candidates"]}
    assert st_rows[mt]["model_weight"] == pytest.approx(
        min(anchor.MODEL_W_CAP_STATS_BASE, anchor.model_weight(
            mkt_out["fixture"]["dqs"], False, None, mt)))
    assert CD.family_of is family_of


# ── the shipped fixture ───────────────────────────────────────────────────────
def test_the_shipped_fixture_is_a_valid_table(monkeypatch):
    """Pinned whether or not the fixture exists, so a MISSING fixture is a visible
    fact rather than a silent fallback to k=1 that nobody notices."""
    monkeypatch.setenv("ORACLE_CALIBRATION", "on")
    tbl = C.load_table()
    if not tbl:
        pytest.skip("no fitted fixture on disk yet")
    assert tbl["schema"] == 1
    assert tbl["min_family_n"] == C.MIN_FAMILY_N
    assert tbl["fit_date"]
    assert set(tbl["families"]) == set(FAMILIES)
    for fam, e in tbl["families"].items():
        assert C._valid_k(e["applied_k"]), f"{fam}: {e}"
        assert e["source"] in ("family", "global", "identity")
        assert (e["source"] == "family") == (e["n"] >= C.MIN_FAMILY_N)


def test_the_shipped_fixture_says_the_model_is_not_evaluated(monkeypatch):
    """The fixture's own claim, checked against the fixture. If a later re-fit
    changes it, this fails and the change has to be justified in the report rather
    than picked up silently."""
    monkeypatch.setenv("ORACLE_CALIBRATION", "on")
    tbl = C.load_table()
    if not tbl:
        pytest.skip("no fitted fixture on disk yet")
    assert tbl["n_graded"] == 134
    assert tbl["global"]["k"] == pytest.approx(0.0, abs=1e-6)
    for fam in ("totals", "dc"):
        assert tbl["families"][fam]["n"] >= C.MIN_FAMILY_N
        assert tbl["families"][fam]["source"] == "family"
        assert tbl["families"][fam]["applied_k"] == pytest.approx(0.0, abs=1e-6)
