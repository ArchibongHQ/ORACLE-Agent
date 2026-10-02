"""[2026-10-02 — ORACLE overhaul Phase 4 / T1] The TS≡Python parity contract.

Engine #1 is the TypeScript pricer (`packages/engine/src/core`), engine #2 is
this Python engine. They are two implementations of ONE probability core, so a
disagreement is a bug in one of them rather than an argument about which book
is right. The contract is `docs/evidence/golden/2026-10-02/parity_cases.json`,
generated ONCE from the TS side; this module is the half of the check that
matters — it recomputes every number with the Python core and fails if the two
sides drift.

DIRECTION: **TS ⇒ Python.** The contract file is TS-generated, so Python is
the side that must match it (30 fixtures × 12 markets = 360 de-vig cases, of
which 330 carry a model probability and a blend). `coreParity.test.ts` is the
mirror: it proves the frozen file still faithfully records the TS core, so a
hand-edited or stale contract cannot quietly turn this check into a no-op.

TOLERANCES (plan T1): 0.5pp on probabilities, 0.02 on λ.

WHAT λ IS HERE — read this before believing a green run. λ is a CONTRACT
INPUT, not an estimator claim. The two engines run deliberately DIFFERENT λ
ensembles (TS: xG/rates/venue-split/market-anchored with recency tilts;
Python: eight granular sources, outlier-trimmed, O/U-hit-rate calibrated) —
that difference is the whole point of having a second engine. Measured on the
frozen 2026-10-02 board, the two disagree by up to 0.58 goals per side (e.g.
Ferro Carril Oeste–Deportivo Madryn: TS 0.54/0.53 vs Python 1.11/0.82), which
is 29x the plan's 0.02 λ tolerance. Parity is therefore asserted for
everything DOWNSTREAM of a fixed λ — the grid, the market probability, the
de-vig and the blend — and NOT for the two ensembles themselves. The plan's
"0.02 on λ" is unmeetable as written; see the Phase 4 report.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from tools.oracle_engine.core import (
    DevigInputError,
    blend_probability,
    devig_power,
    devig_proportional,
    devig_shin,
    dixon_coles_grid,
    margin_of,
    model_probability,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PARITY_PATH = (
    REPO_ROOT / "docs" / "evidence" / "golden" / "2026-10-02" / "parity_cases.json"
)

#: Plan T1 tolerances.
TOL_PROB = 0.005  # 0.5pp in probability units
TOL_LAMBDA = 0.02

#: The rejection set the Python core must reproduce exactly (mirrors
#: `coreDevig.test.ts`). A silent null instead of a raise is the failure mode
#: this pins: normalising garbage manufactures a distribution out of nothing.
REJECTED_BOOKS = [
    [],
    [1.47, 1.0],
    [1.47, 0.9],
    [1.47, -2.0],
    [1.47, float("nan")],
    [1.47, float("inf")],
]
SINGLE_OUTCOME_BOOK = [1.85]
FAIR_BOOK = [2.0, 2.0]


def _load() -> dict:
    assert PARITY_PATH.exists(), (
        f"missing parity contract {PARITY_PATH} — regenerate from the TS side"
    )
    return json.loads(PARITY_PATH.read_text(encoding="utf-8"))


CONTRACT = _load()
CASES = CONTRACT["cases"]


# ── the contract file itself ─────────────────────────────────────────────────
def test_contract_file_is_shaped_as_promised():
    assert CONTRACT["schema"] == "oracle-core-parity/1"
    assert CONTRACT["fixtureCount"] == 30
    assert len(CASES) == 30
    assert CONTRACT["tolerances"]["probPp"] == TOL_PROB
    assert CONTRACT["tolerances"]["lambdaAbs"] == TOL_LAMBDA
    assert len(CONTRACT["marketsPerFixture"]) == 12
    for case in CASES:
        assert len(case["markets"]) == 12, case["eventId"]
        assert case["lambda"]["lh"] > 0 and case["lambda"]["la"] > 0


def test_every_de_vig_case_reproduces_within_half_a_point():
    checked = 0
    for case in CASES:
        for m in case["markets"]:
            if not m.get("present"):
                continue
            odds = m["odds"]
            got = devig_shin(odds) if m["method"] == "shin" else devig_power(odds)
            assert len(got) == len(m["fair"]), (case["eventId"], m["key"])
            for i, (a, b) in enumerate(zip(got, m["fair"])):
                assert abs(a - b) <= TOL_PROB, (
                    f"{case['eventId']} {m['key']}[{i}]: python {a:.6f} vs ts {b:.6f} "
                    f"(Δ {abs(a - b) * 100:.4f}pp)"
                )
            # every de-vig is a distribution, on both sides
            assert abs(sum(got) - 1.0) <= 1e-9, (case["eventId"], m["key"])
            assert abs(margin_of(odds) - m["margin"]) <= 1e-6, (case["eventId"], m["key"])
            checked += 1
    assert checked == 360, f"expected 360 present market cases, asserted {checked}"


def test_proportional_baseline_reproduces_on_every_book():
    checked = 0
    for case in CASES:
        for m in case["markets"]:
            if not m.get("present") or m.get("fairProportional") is None:
                continue
            got = devig_proportional(m["odds"])
            for a, b in zip(got, m["fairProportional"]):
                assert abs(a - b) <= TOL_PROB, (case["eventId"], m["key"])
            checked += 1
    assert checked == 360


def test_grid_and_model_probability_reproduce_within_half_a_point():
    checked = 0
    for case in CASES:
        grid = dixon_coles_grid(case["lambda"]["lh"], case["lambda"]["la"], case["rho"])
        # lambda is the shared input; assert it is read, not re-derived
        assert abs(case["lambda"]["total"] - (case["lambda"]["lh"] + case["lambda"]["la"])) <= 0.001
        for m in case["markets"]:
            if not m.get("present") or m.get("pModel") is None:
                continue
            mp = model_probability(grid, m["model"])
            assert abs(mp["pWin"] - m["pModel"]) <= TOL_PROB, (
                f"{case['eventId']} {m['key']}: python pWin {mp['pWin']:.6f} vs ts "
                f"{m['pModel']:.6f} (Δ {abs(mp['pWin'] - m['pModel']) * 100:.4f}pp)"
            )
            assert abs(mp["pPush"] - m["pPush"]) <= TOL_PROB, (case["eventId"], m["key"])
            assert mp["pWin"] + mp["pPush"] + mp["pLose"] == pytest_approx(1.0)
            checked += 1
    assert checked == 330


def test_blend_reproduces_within_half_a_point():
    checked = 0
    for case in CASES:
        for m in case["markets"]:
            if not m.get("present") or m.get("pBlend") is None:
                continue
            q = m["fair"][m["quotedSide"]]
            got = blend_probability(q, m["pModel"], CONTRACT["mirrorAlpha"])
            assert abs(got - m["pBlend"]) <= TOL_PROB, (
                f"{case['eventId']} {m['key']}: python {got:.6f} vs ts {m['pBlend']:.6f}"
            )
            # the blend only ever moves p TOWARD q — it can never inflate a
            # price the model merely likes (the deleted x1.10 card multiplier
            # moved the other way and was the root cause of defect 1).
            if m["pModel"] > q:
                assert got <= m["pModel"] + 1e-12 and got > q
            elif m["pModel"] < q:
                assert got >= m["pModel"] - 1e-12 and got < q
            else:
                assert got == pytest_approx(q)
            checked += 1
    assert checked == 330


def pytest_approx(value: float, tol: float = 1e-9):
    """Tiny stand-in for pytest.approx so this file needs no test-runner import
    at module scope (it is also executed as a plain script in CI smoke runs)."""
    return _Approx(value, tol)


class _Approx:
    def __init__(self, value: float, tol: float) -> None:
        self.value = value
        self.tol = tol

    def __eq__(self, other: object) -> bool:
        try:
            return abs(float(other) - self.value) <= self.tol  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return False

    def __repr__(self) -> str:
        return f"approx({self.value}, tol={self.tol})"


# ── the E5 regression, in numbers ───────────────────────────────────────────
def test_e5_shrink_is_toward_the_market_not_a_coin_flip():
    """The plan's required value: p=0.80, q=0.73, alpha=0.5 ⇒ 0.765.

    The deleted `0.5 + (p - 0.5) * 0.40` returned 0.62 here and capped every
    reachable shrunk probability at 0.70, which is why (per the old comment in
    oracle_indep_run.py) no price below 1.57 could ever pass.
    """
    assert blend_probability(0.73, 0.80, 0.5) == 0.765
    assert 0.62 != pytest_approx(blend_probability(0.73, 0.80, 0.5), tol=0.02)


def test_blend_edge_cases():
    assert blend_probability(0.5, 0.5, 0.5) == 0.5  # agreement is never destroyed
    assert blend_probability(0.73, 0.80, 0.0) == 0.73  # alpha 0 ⇒ the market
    assert blend_probability(0.73, 0.80, 1.0) == 0.80  # alpha 1 ⇒ the raw model
    assert blend_probability(0.90, 0.95, 0.5) == 0.925  # a low-variance market
    # monotonic in p and in alpha — the property a hand-tuned threshold breaks
    seq = [blend_probability(0.5, p, 0.5) for p in (0.4, 0.5, 0.6, 0.7)]
    assert seq == sorted(seq)
    for bad in (float("nan"), float("inf")):
        try:
            blend_probability(bad, 0.5, 0.5)
        except DevigInputError:
            pass
        else:
            raise AssertionError("blend_probability accepted a non-finite input")
    for alpha in (-0.01, 1.01):
        try:
            blend_probability(0.5, 0.6, alpha)
        except DevigInputError:
            pass
        else:
            raise AssertionError("blend_probability accepted an alpha outside [0,1]")


# ── the edge-case contract, mirrored from coreDevig.test.ts ──────────────────
def test_rejection_set_matches_the_ts_core():
    for book in REJECTED_BOOKS:
        for fn in (devig_power, devig_proportional):
            try:
                fn(book)
            except DevigInputError:
                continue
            raise AssertionError(f"{fn.__name__} accepted a book it must refuse: {book}")


def test_shin_is_three_way_only():
    for book in ([1.47, 2.75], [1.1, 2.0, 3.0, 4.0]):
        try:
            devig_shin(book)
        except DevigInputError:
            continue
        raise AssertionError(f"devig_shin accepted a {len(book)}-outcome book")


def test_degenerate_books_behave_like_the_ts_core():
    assert devig_power(SINGLE_OUTCOME_BOOK) == [1.0]  # a certainty has no margin
    assert abs(sum(devig_power(FAIR_BOOK)) - 1.0) <= 1e-12
    for i, v in enumerate(devig_power(FAIR_BOOK)):
        assert abs(v - 0.5) <= 1e-12
    assert margin_of(FAIR_BOOK) == pytest_approx(0.0)
    # Shin refuses a vig-free 1X2 rather than rescaling it into a fourth
    # distribution belonging to no published de-vig family.
    try:
        devig_shin([4.0, 4.0, 4.0])
    except DevigInputError:
        pass
    else:
        raise AssertionError("devig_shin accepted a vig-free 1X2")


def test_power_favours_the_favourite_over_proportional():
    """The property that distinguishes the methods (favourite–longshot bias)."""
    for case in CASES[:10]:
        for m in case["markets"]:
            if not m.get("present") or m["method"] != "power" or len(m["odds"]) < 2:
                continue
            power = devig_power(m["odds"])
            prop = devig_proportional(m["odds"])
            fav = min(range(len(m["odds"])), key=lambda i: m["odds"][i])
            if prop[fav] > 0.5:  # over-rounded ⇒ k > 1 ⇒ favourite gains
                assert power[fav] > prop[fav] or math.isclose(power[fav], prop[fav], abs_tol=1e-6)


def test_grid_is_a_distribution_and_rejects_bad_lambda():
    for case in CASES:
        grid = dixon_coles_grid(case["lambda"]["lh"], case["lambda"]["la"], case["rho"])
        assert abs(sum(grid.values()) - 1.0) <= 1e-9, case["eventId"]
        assert all(v >= 0 for v in grid.values())
    for bad in ((0.0, 1.2), (1.2, -1.0), (float("nan"), 1.2)):
        try:
            dixon_coles_grid(bad[0], bad[1])
        except DevigInputError:
            continue
        raise AssertionError(f"dixon_coles_grid accepted lambda {bad}")


def test_model_probability_sums_to_one_everywhere():
    for case in CASES[:5]:
        grid = dixon_coles_grid(case["lambda"]["lh"], case["lambda"]["la"], case["rho"])
        for m in case["markets"]:
            if not m.get("present") or m.get("model") is None:
                continue
            mp = model_probability(grid, m["model"])
            assert abs(mp["pWin"] + mp["pPush"] + mp["pLose"] - 1.0) <= 1e-9, m["key"]