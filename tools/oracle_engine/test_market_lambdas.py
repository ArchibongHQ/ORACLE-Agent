"""[2026-10-05 plan Phase 2] The market lambda fit: `core.fit_market_lambdas`.

WHAT THIS FILE GUARDS
    1. The fit is INVERTIBLE. A book manufactured from a known lambda must come
       back to that lambda. Without this, every other test in the file is
       measuring a function that might not be a fit at all.
    2. The stats tilt is a TILT, not a blend: capped at +10% in log space. This
       is the property whose absence produced the France v Belgium "edge"
       (Belgium at +0.57 goals against a market -1.24).
    3. A thin book returns None instead of a confident wrong answer.
    4. On `la_roche_2026-10-03`, the market base moves p(X2) from the stats-only
       0.539 back to the market's own 0.458. That is the regression guard for
       plan Phase 3's honest double-count fix, and the reason the deliberately
       xfailed `test_fixes_p1_followup` guard exists at all.
    5. A book the family cannot describe returns None (residual guard), and the
       quotable-outcome filter ignores suspended legs and sub-1.01 prices.

The synthetic book is built with the SAME grid and rho the fit uses, so the
recovery test is a true inverse test rather than a coincidence: if the optimiser
had a bug, or the scan resolution were too coarse, this fails.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools.oracle_engine import oracle_indep_model as model
from tools.oracle_engine.core import (
    MKT_FIT_KMAX,
    MKT_FIT_MAX_RESIDUAL,
    MKT_FIT_RHO_DEFAULT,
    devig_power,
    dixon_coles_grid,
    fit_market_lambdas,
    model_probability,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GOLDEN_NOW = datetime(2026, 10, 3, 9, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# a book manufactured from a known lambda
# ---------------------------------------------------------------------------
def _p_win(lam: tuple[float, float], market: dict) -> float:
    """The grid's pWin for `market`, with no push (half lines and 1X2/BTTS only)."""
    grid = dixon_coles_grid(lam[0], lam[1], MKT_FIT_RHO_DEFAULT, MKT_FIT_KMAX)
    p = model_probability(grid, market)
    assert p["pPush"] <= 1e-12, "test helper only builds no-push markets"
    return p["pWin"]


def _power_exponent(fair: list[float], margin: float) -> float:
    """The power-method exponent `k` that turns fair probs into a `margin` book.

    `devig_power` inverts `q -> normalise(q**k)`, so the book whose de-vig is
    exactly `fair` quotes `odds_i = fair_i ** (-1/k)`, whose overround is
    `Σ fair_i**(1/k) - 1` - a strictly increasing function of `k`, so bisecting
    for `k` is exact and gives a book of the requested margin.

    Pricing naively at `1/fair * (1 + margin)` does NOT work: that book de-vigs
    to something else (power does not distribute the margin the way a flat
    multiplier does), and the "recovery" test would then be measuring the
    de-vig's own bias rather than the fit's accuracy - about 0.07 goals on
    λ=(2.35, 0.71), which is larger than the ±0.02 the test asserts.
    """
    lo, hi = 1.0, 64.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        overround = sum(v ** (1.0 / mid) for v in fair) - 1.0
        if overround < margin:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _price(fair: list[float], margin: float) -> list[str]:
    """Decimal odds whose `devig_power` is exactly `fair`, at `margin` overround."""
    k = _power_exponent(fair, margin)
    return [str(round(v ** (-1.0 / k), 2)) for v in fair]


def _ou_line(mid: str, line: float) -> dict:
    """One Over/Under market dict, prices left as placeholders."""
    return {
        "id": mid, "name": "Over/Under", "specifier": f"total={line}",
        "outcomes": [
            {"id": "12", "desc": f"Over {line}", "odds": "9.99"},
            {"id": "13", "desc": f"Under {line}", "odds": "9.99"},
        ],
    }


def _price_two_way(market: dict, lam: tuple[float, float], margin: float,
                   kind_market: dict) -> dict:
    over = _p_win(lam, {**kind_market, "side": "over"})
    for o, price in zip(market["outcomes"], _price([over, 1.0 - over], margin)):
        o["odds"] = price
    return market


def _book(lam: tuple[float, float], margin: float,
          lines: tuple[float, ...] = (1.5, 2.5, 3.5)) -> list[dict]:
    """A book whose de-vigged probabilities ARE the DC grid's.

    Every leg is priced so `devig_power(odds)` returns the grid's own
    probability at the requested margin. That is the point: the fit is asked to
    invert a book that provably came from `lam`, with a realistic amount of vig
    on the way in.

    1X2 + `lines` total lines = 3 + 2*len(lines) targets, all at weight 1.0.
    """
    markets: list[dict] = []
    for line in lines:
        markets.append(_price_two_way(
            _ou_line("18", line), lam, margin, {"kind": "total", "line": line}))
    result = {"id": "1", "name": "1X2", "specifier": None, "outcomes": [
        {"id": "1", "desc": "Home", "odds": "9.99"},
        {"id": "2", "desc": "Draw", "odds": "9.99"},
        {"id": "3", "desc": "Away", "odds": "9.99"}]}
    fair = [_p_win(lam, {"kind": "result", "side": s}) for s in ("home", "draw", "away")]
    for o, price in zip(result["outcomes"], _price(fair, margin)):
        o["odds"] = price
    markets.insert(0, result)
    return markets


def _full_book(lam: tuple[float, float], margin: float) -> list[dict]:
    """1X2 + the total ladder + BTTS + both team-total ladders."""
    markets = _book(lam, margin, lines=(0.5, 1.5, 2.5, 3.5, 4.5))
    yes = _p_win(lam, {"kind": "btts", "side": "yes"})
    btts = {"id": "29", "name": "GG/NG", "specifier": None, "outcomes": [
        {"id": "74", "desc": "Yes", "odds": "9.99"},
        {"id": "76", "desc": "No", "odds": "9.99"}]}
    for o, price in zip(btts["outcomes"], _price([yes, 1.0 - yes], margin)):
        o["odds"] = price
    markets.append(btts)
    for mid, team in (("19", "home"), ("20", "away")):
        for line in (0.5, 1.5, 2.5):
            markets.append(_price_two_way(
                _ou_line(mid, line), lam, margin,
                {"kind": "team_total", "team": team, "line": line}))
    return markets


# ---------------------------------------------------------------------------
# 1. the fit inverts a book built from a known lambda
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("lam", [(1.6, 1.0), (2.35, 0.71), (0.95, 2.10), (1.35, 1.35)])
def test_recovers_a_synthetic_book_to_within_002(lam):
    fit = fit_market_lambdas(_book(lam, margin=0.06))
    assert fit is not None, f"no fit for lambda {lam}"
    assert fit["lh"] == pytest.approx(lam[0], abs=0.02)
    assert fit["la"] == pytest.approx(lam[1], abs=0.02)
    assert fit["residual"] <= MKT_FIT_MAX_RESIDUAL


def test_recovers_when_btts_and_team_totals_are_quoted():
    """The heavier weight mix must not move the answer: BTTS and the team totals
    are lower-weighted reads of the SAME two numbers, so including them can only
    confirm, not contradict."""
    lam = (1.85, 1.05)
    light = fit_market_lambdas(_book(lam, margin=0.05))
    heavy = fit_market_lambdas(_full_book(lam, margin=0.05))
    assert light is not None and heavy is not None
    assert heavy["n_targets"] > light["n_targets"]
    assert heavy["lh"] == pytest.approx(lam[0], abs=0.02)
    assert heavy["la"] == pytest.approx(lam[1], abs=0.02)


def test_whole_and_quarter_lines_are_not_fitted():
    """A whole line pushes, so `devig_power` on it is not the same quantity the
    grid's pWin is. It must not become a target."""
    lam = (1.6, 1.0)
    markets = _book(lam, margin=0.06, lines=(1.5, 2.5, 3.5))
    base = fit_market_lambdas(markets)
    markets.append({
        "id": "18", "name": "Over/Under", "specifier": "total=2",
        "outcomes": [{"id": "12", "desc": "Over 2", "odds": "1.42"},
                     {"id": "13", "desc": "Under 2", "odds": "2.80"}],
    })
    markets.append({
        "id": "18", "name": "Over/Under", "specifier": "total=2.25",
        "outcomes": [{"id": "12", "desc": "Over 2.25", "odds": "1.60"},
                     {"id": "13", "desc": "Under 2.25", "odds": "2.30"}],
    })
    after = fit_market_lambdas(markets)
    assert base is not None and after is not None
    assert after["n_targets"] == base["n_targets"]
    assert after["lh"] == pytest.approx(base["lh"], abs=1e-9)


# ---------------------------------------------------------------------------
# 2. the tilt is capped at ±10% in log space
# ---------------------------------------------------------------------------
def _sources_with_recent_n(n: int) -> dict:
    """A `sources` dict as `estimate_lambdas` builds it, with only the
    venue-split recent-goals sample size varying.

    The tilt maths is a pure function of (λ_mkt, λ_stats, n), and `n` is read out
    of this dict, so it is tested directly rather than through a hand-built
    `recentMatchDetails` whose ensemble output would have to be reverse-engineered
    to land on an exact lambda. `test_the_tilt_formula_holds_end_to_end` then
    pins the same formula through the real public entry point.
    """
    return {"venue-split recent goals": (1.6, 1.0, 0.30, n)}


def test_stats_tilt_is_capped_at_10_percent_and_never_reaches_three_x():
    """λ_stats = 3x λ_mkt must come back as λ_mkt * exp(+0.10) ≈ 1.105 λ_mkt.

    The uncapped blend carried this straight to 3x, which is the France v Belgium
    failure: a stats ensemble three times the market's own reading produced an
    "edge" against the market's number rather than a correction to it.
    """
    lam = (1.60, 1.00)
    markets = _book(lam, margin=0.05)
    fit = fit_market_lambdas(markets)
    assert fit is not None

    out = model._apply_market_base(3 * lam[0], 3 * lam[1],
                                   _sources_with_recent_n(10), markets, "market")
    assert out["diag"]["lambdaBase"] == "market"
    for side, key in ((0, "lh"), (1, "la")):
        expected = fit["lh" if side == 0 else "la"] * math.exp(0.10)
        assert out[key] == pytest.approx(expected, rel=1e-9)
        assert out[key] < 3.0 * lam[side] * 0.5, "the cap did not bind"
    assert out["diag"]["tiltPct"] == pytest.approx([10.0, 10.0], rel=1e-6)
    assert out["diag"]["lamStats"] == pytest.approx([4.8, 3.0], rel=1e-9)


def test_tilt_weight_scales_with_the_recent_goals_sample():
    """`w = 0.15 * min(n,5)/5`: n=0 gives no tilt at all, n>=5 the full 0.15.

    A team with no recent games must not move the market's lambda, because the
    stats ensemble is not making a claim on this fixture - there is nothing to
    correct.
    """
    lam = (1.60, 1.00)
    markets = _book(lam, margin=0.05)
    fit = fit_market_lambdas(markets)
    assert fit is not None
    mkt = (fit["lh"], fit["la"])

    for n, expected_w in ((0, 0.0), (1, 0.03), (2, 0.06), (4, 0.12), (5, 0.15), (40, 0.15)):
        out = model._apply_market_base(3 * mkt[0], 3 * mkt[1],
                                       _sources_with_recent_n(n), markets, "market")
        want = math.exp(min(model.MARKET_TILT_LOG_CAP, expected_w * math.log(3.0)))
        assert out["lh"] == pytest.approx(mkt[0] * want, rel=1e-9), n
        assert out["diag"]["tiltPct"][0] == pytest.approx(
            min(10.0, expected_w * math.log(3.0) * 100.0), rel=1e-6), n


def test_tilt_is_symmetric_in_log_space():
    """A stats lambda BELOW the market's is capped at -10%, and the cap is the
    same number in both directions because the tilt is on ln(ratio). An absolute
    cap would be asymmetric in ratio terms - ±0.10 goals means -6% on a 1.6 and
    -25% on a 0.4 - which is a different rule for weak and strong sides."""
    lam = (1.60, 1.00)
    markets = _book(lam, margin=0.05)
    fit = fit_market_lambdas(markets)
    assert fit is not None
    mkt = (fit["lh"], fit["la"])

    out = model._apply_market_base(mkt[0] / 3.0, mkt[1] / 3.0,
                                   _sources_with_recent_n(10), markets, "market")
    assert out["diag"]["tiltPct"] == pytest.approx([-10.0, -10.0], rel=1e-6)
    assert out["lh"] == pytest.approx(mkt[0] * math.exp(-0.10), rel=1e-9)

    # A ratio well inside the cap is passed through uncapped, so the tilt is a
    # real correction and not a constant.
    #
    # The tilt is `w * ln(stats/mkt)`, NOT `ln(stats/mkt)`: `w = 0.15 * min(n,5)/5`
    # is the plan's damping on the stats signal, so at full sample (n >= 5)
    # a +5% stats disagreement moves lambda by 0.15 * ln(1.05) = +0.732%, not
    # by +5%. The 10% cap only bites once the ratio itself is large
    # (ln(3) = 1.0986, times w=0.15, still clears 0.10 — hence the first block).
    out = model._apply_market_base(mkt[0] * 1.05, mkt[1] * 1.05,
                                   _sources_with_recent_n(5), markets, "market")
    want = 100.0 * model.MARKET_TILT_W_MAX * math.log(1.05)
    assert out["diag"]["tiltPct"] == pytest.approx([want, want], rel=1e-9)
    # And the correction is genuinely sub-unity in ratio terms.
    assert out["lh"] == pytest.approx(mkt[0] * 1.05 ** model.MARKET_TILT_W_MAX, rel=1e-9)

    # A THIN sample damps the tilt further, so the same 5% disagreement with
    # n=1 moves lambda by 0.15 * (1/5) * ln(1.05) = 0.146%.
    thin = model._apply_market_base(mkt[0] * 1.05, mkt[1] * 1.05,
                                    _sources_with_recent_n(1), markets, "market")
    assert thin["diag"]["tiltPct"] == pytest.approx([want / 5.0, want / 5.0], rel=1e-9)


def test_the_tilt_formula_holds_end_to_end(monkeypatch):
    """The same formula through the public entry point, on a real fixture, with
    whatever stats lambda the ensemble actually produced."""
    monkeypatch.setenv("ORACLE_LAMBDA_BASE", "market")
    ev = _la_roche()
    out = model.estimate_lambdas(ev, now=GOLDEN_NOW, markets=ev["odds"]["allMarkets"])
    assert out["lambdaBase"] == "market"
    w = model.MARKET_TILT_W_MAX * min(
        model._recent_goals_n(out["sources"]), model.MARKET_TILT_N_FULL
    ) / model.MARKET_TILT_N_FULL
    for side, key in ((0, "lh"), (1, "la")):
        raw = w * math.log(out["lamStats"][side] / out["lamMarket"][side])
        capped = max(-model.MARKET_TILT_LOG_CAP, min(model.MARKET_TILT_LOG_CAP, raw))
        assert out["tiltPct"][side] == pytest.approx(capped * 100.0)
        assert out[key] == pytest.approx(out["lamMarket"][side] * math.exp(capped))


# ---------------------------------------------------------------------------
# 3. thin books fall back rather than guess
# ---------------------------------------------------------------------------
def test_only_1x2_is_a_thin_book():
    markets = [{
        "id": "1", "name": "1X2", "specifier": None,
        "outcomes": [{"id": "1", "desc": "Home", "odds": "1.77"},
                     {"id": "2", "desc": "Draw", "odds": "3.70"},
                     {"id": "3", "desc": "Away", "odds": "4.30"}],
    }]
    assert fit_market_lambdas(markets) is None


def test_totals_without_a_1x2_are_underdetermined():
    """The totals see lh+la only. A fit without a 1X2 returns two numbers for a
    one-number question, and whichever split it happened to land on would be
    read as a market view on the away team."""
    markets = _book((1.6, 1.0), margin=0.06)
    assert fit_market_lambdas([m for m in markets if m["id"] != "1"]) is None


def test_empty_and_junk_books_are_none():
    assert fit_market_lambdas([]) is None
    assert fit_market_lambdas(None) is None            # type: ignore[arg-type]
    assert fit_market_lambdas([{"id": "18"}]) is None
    assert fit_market_lambdas([{"id": "1", "outcomes": []}]) is None


# ---------------------------------------------------------------------------
# 4. la_roche: the market base restores p(X2) to the market's own number
# ---------------------------------------------------------------------------
def _la_roche() -> dict:
    with open(FIXTURES / "la_roche_2026-10-03.json", encoding="utf-8") as fh:
        return json.load(fh)["event"]


#: The market's own p(X2), from the 1X2 book de-vigged with the core's method.
#: 1.77 / 3.70 / 4.30 -> power [0.543, 0.247, 0.210] -> draw + away = 0.457.
MARKET_P_X2 = 0.458


def _p_x2(lams: dict, league: str | None) -> float:
    lams = dict(lams)
    lams["rho"] = model.rho_for_league(league)
    r = model.res(model.build_grid(lams).ft)
    return r[1] + r[2]


def test_la_roche_market_fit_lands_on_the_markets_own_goals():
    ev = _la_roche()
    fit = fit_market_lambdas(ev["odds"]["allMarkets"])
    assert fit is not None
    # Measured: 1.7254 / 0.9840, residual 3.8e-6, 9 targets (1X2 + the three
    # x.5 total lines; the whole lines 1-4 are correctly not fitted).
    assert fit["lh"] == pytest.approx(1.725, abs=0.02)
    assert fit["la"] == pytest.approx(0.984, abs=0.02)
    assert fit["n_targets"] == 9
    assert fit["residual"] < 1e-4


def test_la_roche_market_base_moves_p_x2_back_to_the_market(monkeypatch):
    """THE KEY REGRESSION GUARD for this phase.

    Plan Phase 3 removed the proxy-xG double count, which moved this fixture's
    stats lambda 1.80/0.62 -> 1.35/0.88 and p(X2) 0.41 -> 0.539, past the 0.47
    the AH-shipping guard pins. The market prices p(X2) = 0.458. So:
    stats-only is 0.081 away from the market; market-anchored must be much
    closer. If this ever inverts, the market fit is no longer anchoring
    anything and the AH guard is firing for the right reason by accident.
    """
    ev = _la_roche()
    markets = ev["odds"]["allMarkets"]
    stats_only = model.estimate_lambdas(ev, now=GOLDEN_NOW)
    assert stats_only["lambdaBase"] == "stats"
    p_stats = _p_x2(stats_only, ev.get("league"))
    assert p_stats == pytest.approx(0.539, abs=0.005), (
        "the stats-only fixture moved; re-measure the Phase 3 numbers first")

    monkeypatch.setenv("ORACLE_LAMBDA_BASE", "market")
    mkt = model.estimate_lambdas(ev, now=GOLDEN_NOW, markets=markets)
    assert mkt["lambdaBase"] == "market"
    assert mkt["lamMarket"] == pytest.approx([1.725, 0.984], abs=0.02)
    assert mkt["lamStats"] == pytest.approx([stats_only["lh"], stats_only["la"]], rel=1e-9)
    assert abs(mkt["fitResidual"]) <= MKT_FIT_MAX_RESIDUAL
    p_mkt = _p_x2(mkt, ev.get("league"))

    err_stats = abs(p_stats - MARKET_P_X2)
    err_mkt = abs(p_mkt - MARKET_P_X2)
    assert err_mkt < err_stats / 3.0, (
        f"market p(X2) {p_mkt:.3f} is not materially closer to {MARKET_P_X2} "
        f"than stats-only {p_stats:.3f}")
    # Measured: market-anchored 0.471 vs market 0.458 (0.013) vs stats-only
    # 0.539 (0.081). The tilt is the 1.5% / 0.7% nudge toward the stats
    # ensemble; the market base itself prices p(X2) at 0.467.
    assert p_mkt < 0.50, "still clears the AH-shipping bar"
    assert mkt["tiltPct"] == pytest.approx([-1.48, -0.69], abs=0.05)


def test_la_roche_market_base_never_ships_ah_away_plus_half(monkeypatch):
    """The safety property the xfailed guard encodes, checked on the path that
    is supposed to fix it: with the market base on, the AH Away +0.5 leg is not
    among the priced candidates. The xfail in `test_fixes_p1_followup` calls
    `estimate_lambdas` with NO markets, so it keeps exercising the stats-only
    number and keeps its pin; this one exercises the repaired path."""
    from tools.oracle_engine.oracle_indep_run import analyze_fixture

    monkeypatch.setenv("ORACLE_LAMBDA_BASE", "market")
    ev = _la_roche()
    out = analyze_fixture(ev, GOLDEN_NOW)
    assert out["status"] == "ANALYZED"
    bad = [c for c in out["candidates"]
           if c["marketId"] == "16" and c["selection"].startswith("Away (+0.5)")]
    assert bad == []


def test_the_lambda_diagnostics_actually_reach_the_slate_row(monkeypatch):
    """[review fix] The Phase-2 diagnostics were DEAD on the shipped row.

    `report._slate_row` read `lambdaBase` / `lamMarket` / `lamStats` / `tiltPct`
    / `fitResidual` off `r["fixture"]` — the RAW sidecar event, which carries
    none of them — so all five were unconditionally `None` and the Phase 7 price
    panel's lambda branch could never fire. `lambdaBase` had escaped notice only
    because `anchor.model_weight` consumes it earlier, inside `candidates`; the
    other four had no path to the row at all. SOURCE_MANIFEST.md claimed these
    keys ship.

    The chain now runs analyze_fixture -> candidate -> `_slate_row`, and this
    test walks it end to end so a break anywhere in it fails here rather than as
    a silently blank panel on a live board.
    """
    import tools.oracle_engine.candidates as CD
    import tools.oracle_engine.report as RP
    from tools.oracle_engine.oracle_indep_run import analyze_fixture

    monkeypatch.setenv("ORACLE_LAMBDA_BASE", "market")
    out = analyze_fixture(_la_roche(), GOLDEN_NOW, keep_vetoed=True)
    assert out["status"] == "ANALYZED"

    # (a) forwarded off `model` by analyze_fixture. `model` is only present on
    # the `keep_vetoed=True` path — the one `run.py` uses and the one
    # `candidates.build_fixture` is documented to receive.
    assert out["model"]["lambdaBase"] == "market"
    assert out["model"]["lamMarket"] is not None
    assert out["model"]["lamStats"] is not None
    assert out["model"]["fitResidual"] is not None

    # (b) stamped onto every candidate by candidates.build_fixture
    built = CD.build_fixture(_la_roche(), out, now=GOLDEN_NOW)
    market_cands = [c for c in built["candidates"] if c.get("lambdaBase") == "market"]
    assert market_cands, "no candidate carries the market base"
    for c in market_cands:
        assert c["lamMarket"] is not None and len(c["lamMarket"]) == 2
        assert c["lamStats"] is not None and len(c["lamStats"]) == 2
        assert c["tiltPct"] is not None and len(c["tiltPct"]) == 2
        assert c["fitResidual"] is not None

    # (c) read back onto the slate row by _slate_row — the read that was broken
    row = RP._slate_row(market_cands[0], built["fixture"], supported=False)
    assert row["lambdaBase"] == "market"
    assert row["lamMarket"] is not None, "lamMarket still None on the slate row"
    assert row["lamStats"] is not None, "lamStats still None on the slate row"
    assert row["tiltPct"] is not None, "tiltPct still None on the slate row"
    assert row["fitResidual"] is not None, "fitResidual still None on the slate row"


def test_a_failing_market_fit_is_recorded_not_silently_a_thin_book(monkeypatch):
    """[review fix] `_apply_market_base` wrapped the fit in a bare
    `except Exception: fit = None`. A real bug inside `fit_market_lambdas`
    (TypeError, AttributeError, anything) was then indistinguishable from a
    legitimately thin book: both stamped `lambdaBase: "stats"` with no
    distinguishing mark. The exception stays broad on purpose — a bug must not
    take a fixture off the board — but it is no longer invisible."""
    import tools.oracle_engine.oracle_indep_model as M
    from tools.oracle_engine.oracle_indep_run import analyze_fixture

    monkeypatch.setenv("ORACLE_LAMBDA_BASE", "market")
    monkeypatch.setattr(
        M, "_fit_market_lambdas",
        lambda markets: (_ for _ in ()).throw(TypeError("synthetic fit bug")),
    )
    out = analyze_fixture(_la_roche(), GOLDEN_NOW, keep_vetoed=True)
    assert out["status"] == "ANALYZED", "a fit failure must not take the fixture off the board"
    assert out["model"]["lambdaBase"] == "stats"
    err = out["model"].get("lambdaFitError")
    assert err is not None, "the failure was swallowed again"
    assert "synthetic fit bug" in err


def test_a_thin_book_records_no_error_because_none_occurred(monkeypatch):
    """The control for the test above: a genuinely unfittable book takes the
    `fit is None` path, NOT the exception path, so it must carry no error mark.
    Without this, 'always stamp something' would satisfy both."""
    import tools.oracle_engine.oracle_indep_model as M
    from tools.oracle_engine.oracle_indep_run import analyze_fixture

    monkeypatch.setenv("ORACLE_LAMBDA_BASE", "market")
    monkeypatch.setattr(M, "_fit_market_lambdas", lambda markets: None)
    out = analyze_fixture(_la_roche(), GOLDEN_NOW, keep_vetoed=True)
    assert out["model"]["lambdaBase"] == "stats"
    assert out["model"].get("lambdaFitError") is None


# ---------------------------------------------------------------------------
# 5. the residual guard, and what counts as a quotable price
# ---------------------------------------------------------------------------
def test_residual_above_the_threshold_returns_none(monkeypatch):
    """A book whose targets no single lambda pair can explain is REFUSED. This
    is the "the quote is not a football market" case, and answering it with the
    least-bad lambdas would be a fabricated number presented as the market's."""
    import tools.oracle_engine.core as core

    lam = (1.6, 1.0)
    markets = _book(lam, margin=0.06)
    assert fit_market_lambdas(markets) is not None

    seen: list[float] = []
    real = core._mkt_fit_minimise

    def spy(masked, rho, kmax):
        out = real(masked, rho, kmax)
        seen.append(out[2])
        return out[0], out[1], MKT_FIT_MAX_RESIDUAL * 10.0

    monkeypatch.setattr(core, "_mkt_fit_minimise", spy)
    assert core.fit_market_lambdas(markets) is None
    assert seen and seen[0] <= MKT_FIT_MAX_RESIDUAL, "the premise book was already bad"


def test_a_book_that_cannot_be_a_grid_is_refused(monkeypatch):
    """Not a threshold hack: a book whose two legs are inconsistent with each
    other. Over 0.5 priced at a near-certainty while Over 4.5 is also priced at a
    near-certainty cannot both be true of one Poisson total, and the fit must say
    so instead of splitting the difference."""
    markets = [
        {"id": "1", "name": "1X2", "specifier": None, "outcomes": [
            {"id": "1", "desc": "Home", "odds": "2.10"},
            {"id": "2", "desc": "Draw", "odds": "3.40"},
            {"id": "3", "desc": "Away", "odds": "3.60"}]},
        {"id": "18", "specifier": "total=0.5", "outcomes": [
            {"id": "12", "desc": "Over 0.5", "odds": "1.01"},
            {"id": "13", "desc": "Under 0.5", "odds": "80.00"}]},
        {"id": "18", "specifier": "total=1.5", "outcomes": [
            {"id": "12", "desc": "Over 1.5", "odds": "1.01"},
            {"id": "13", "desc": "Under 1.5", "odds": "80.00"}]},
        {"id": "18", "specifier": "total=2.5", "outcomes": [
            {"id": "12", "desc": "Over 2.5", "odds": "1.01"},
            {"id": "13", "desc": "Under 2.5", "odds": "80.00"}]},
        {"id": "18", "specifier": "total=3.5", "outcomes": [
            {"id": "12", "desc": "Over 3.5", "odds": "80.00"},
            {"id": "13", "desc": "Under 3.5", "odds": "1.01"}]},
        {"id": "18", "specifier": "total=4.5", "outcomes": [
            {"id": "12", "desc": "Over 4.5", "odds": "80.00"},
            {"id": "13", "desc": "Under 4.5", "odds": "1.01"}]},
    ]
    assert fit_market_lambdas(markets) is None


def test_a_book_over_the_margin_ceiling_is_skipped_not_fitted():
    """A 26% book is not a book with a wide margin; it is a stale or wrong quote,
    and fitting it would move the lambda toward a number nobody transacted on."""
    lam = (1.6, 1.0)
    wide = _book(lam, margin=0.30)
    assert fit_market_lambdas(wide) is None


def test_suspended_and_dead_prices_are_not_read():
    """A suspended leg and a sub-1.01 price are both unquotable. Reading either
    would let `devig_power` see a one-legged book, which it correctly reports as
    a certainty - and a certainty would be fitted as if the market had an
    opinion about that market.

    The 2.5 line is the one being killed, so the fit still succeeds on the rest;
    what must change is the target count, which is how "this market contributed
    nothing" becomes observable.
    """
    lam = (1.6, 1.0)
    whole = fit_market_lambdas(_book(lam, margin=0.06))
    assert whole is not None and whole["n_targets"] == 9

    dead = _book(lam, margin=0.06)
    for m in dead:
        if m.get("specifier") == "total=2.5":
            m["outcomes"][0]["odds"] = "1.004"   # dead: <= 1.0 is not a price
            m["outcomes"][1]["odds"] = "1.00"
    fit = fit_market_lambdas(dead)
    assert fit is not None
    assert fit["n_targets"] == whole["n_targets"] - 2, "the dead line was still fitted"
    assert fit["lh"] == pytest.approx(lam[0], abs=0.02)

    susp = _book(lam, margin=0.06)
    for m in susp:
        if m.get("specifier") == "total=2.5":
            m["outcomes"][0]["suspended"] = True
    fit = fit_market_lambdas(susp)
    assert fit is not None
    assert fit["n_targets"] == whole["n_targets"] - 2

    # An entire market that is not active is skipped the same way.
    off = _book(lam, margin=0.06)
    for m in off:
        if m.get("specifier") == "total=2.5":
            m["isActive"] = False
    assert fit_market_lambdas(off)["n_targets"] == whole["n_targets"] - 2


def test_a_suspended_1x2_is_not_an_1x2():
    """The whole contract's hinge: with no usable 1X2 the two lambdas are not
    separately identified, whatever else is quoted."""
    markets = _book((1.6, 1.0), margin=0.06)
    for m in markets:
        if m["id"] == "1":
            m["suspended"] = True
    assert fit_market_lambdas(markets) is None


# ---------------------------------------------------------------------------
# 6. the flag itself
# ---------------------------------------------------------------------------
def test_flag_defaults_to_stats_and_rejects_unknown_values(monkeypatch):
    monkeypatch.delenv("ORACLE_LAMBDA_BASE", raising=False)
    assert model.lambda_base_mode() == "stats"
    for raw in ("", "  ", "stats", "MARKET-ISH", "marke", "1", "off", "shadow"):
        monkeypatch.setenv("ORACLE_LAMBDA_BASE", raw)
        assert model.lambda_base_mode() == "stats", raw
    for raw in ("market", "MARKET", " Market "):
        monkeypatch.setenv("ORACLE_LAMBDA_BASE", raw)
        assert model.lambda_base_mode() == "market", raw


def test_flag_off_is_byte_identical_to_before(monkeypatch):
    """`markets` must not change ANYTHING when the flag is off. Otherwise adding
    the argument would have silently altered every existing call site."""
    monkeypatch.delenv("ORACLE_LAMBDA_BASE", raising=False)
    ev = _la_roche()
    markets = ev["odds"]["allMarkets"]
    without = model.estimate_lambdas(ev, now=GOLDEN_NOW)
    with_mkts = model.estimate_lambdas(ev, now=GOLDEN_NOW, markets=markets)
    assert without == with_mkts
    assert without["lambdaBase"] == "stats"
    assert "lamMarket" not in without


def test_no_1x2_on_the_market_path_falls_back_and_says_so(monkeypatch):
    """The fallback must be VISIBLE on the row. A fixture stamped
    `lambdaBase: "market"` must always be reporting market lambdas."""
    monkeypatch.setenv("ORACLE_LAMBDA_BASE", "market")
    ev = _la_roche()
    out = model.estimate_lambdas(ev, now=GOLDEN_NOW, markets=[])
    assert out["lambdaBase"] == "stats"
    assert "lamMarket" not in out


def test_the_fit_is_deterministic():
    """No clock, no env, no RNG, no set iteration: two calls on the same book
    must return identical floats, or every replay test in the repo is a coin
    toss."""
    markets = _full_book((1.7, 1.1), margin=0.06)
    a = fit_market_lambdas(markets)
    b = fit_market_lambdas(list(markets))
    assert a == b


def test_fit_uses_its_own_rho_and_kmax_not_the_core_defaults():
    """`DC_RHO_DEFAULT` / `GRID_KMAX` are parity-pinned against
    `parity_cases.json` on the TS side. The fit must not move when they do."""
    import tools.oracle_engine.core as core

    assert core.MKT_FIT_RHO_DEFAULT == -0.06
    assert core.MKT_FIT_RHO_DEFAULT != core.DC_RHO_DEFAULT
    assert core.MKT_FIT_KMAX != core.GRID_KMAX
    lam = (1.6, 1.0)
    markets = _book(lam, margin=0.06)
    a = fit_market_lambdas(markets)
    b = fit_market_lambdas(markets, rho=core.DC_RHO_DEFAULT)
    assert a is not None and b is not None
    # A different rho is a different fit, and the book it was built from (at the
    # fit's own rho) is better explained at that rho.
    assert a["residual"] < b["residual"]


def test_de_vigged_fair_is_read_with_the_core_method():
    """The fit must agree with `devig_power` on the 1X2 to the digit - the
    plan's stated ground truth for `la_roche` is 1.77/3.70/4.30 de-vigged."""
    fair = devig_power([1.77, 3.70, 4.30])
    assert fair[1] + fair[2] == pytest.approx(MARKET_P_X2, abs=0.002)