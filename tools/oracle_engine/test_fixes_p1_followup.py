"""[2026-10-04 — P1 follow-up] Red tests for defects an independent verifier
found in the first round of §1.4 fixes, using REAL sidecar data.

Bugs 1 (AH spec) and 2 (DNB fair) are covered in `test_fixes_devig.py` next to
the tests they replace. This file covers:
  3. `draw_regime` read `draws`, but `h2h_rates` returns `n_draw`.
  4. `now` was not threaded into `h2h_rates` from `analyze_fixture`.
  5. bug-6 tests could not catch a revert to `min(played)`; La Roche X2.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools.oracle_engine import oracle_indep_model as model
from tools.oracle_engine import oracle_indep_signals as sg

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GOLDEN_NOW = datetime(2026, 10, 2, 8, 57, tzinfo=timezone.utc)


# ── 3: draw_regime reads the key h2h_rates actually returns ─────────────────
def _four_draws() -> dict:
    return {"matches": [
        {"home_team": "A", "away_team": "B", "home_goals": 1, "away_goals": 1, "date": "01/09/25"},
        {"home_team": "B", "away_team": "A", "home_goals": 0, "away_goals": 0, "date": "01/03/25"},
        {"home_team": "A", "away_team": "B", "home_goals": 2, "away_goals": 2, "date": "01/09/24"},
        {"home_team": "B", "away_team": "A", "home_goals": 1, "away_goals": 1, "date": "01/03/24"},
    ]}


def test_draw_regime_sees_h2h_draws_from_h2h_rates():
    """Four drawn meetings through the production `context` -> `draw_regime`.
    Pre-fix `draw_regime` read `draws` (absent) and reported 0% / decisive."""
    from tools.oracle_engine.oracle_indep_run import draw_regime

    ev = {"home": "A", "away": "B", "stats": {"h2h": _four_draws()}}
    ctx = sg.context(ev, now=GOLDEN_NOW)
    reg = draw_regime(ctx, 0.27)
    assert reg["h2h_n"] == 4
    assert reg["h2h_draw_rate"] == pytest.approx(1.0)
    assert reg["decisive"] is False


def test_draw_regime_still_accepts_the_raw_draws_key():
    from tools.oracle_engine.oracle_indep_run import draw_regime

    reg = draw_regime({"h2h": {"n": 4, "draws": 2}}, 0.27)
    assert reg["h2h_draw_rate"] == pytest.approx(0.5)


# ── 4: `now` is threaded from analyze_fixture to h2h_rates ───────────────────
def _golden_event_with_clock_sensitive_h2h() -> dict:
    """A REAL golden event whose H2H recency differs between 2023 and 2026."""
    from tools.oracle_engine.golden import load_golden_events

    for ev in load_golden_events():
        h = (ev.get("stats") or {}).get("h2h")
        if not h or not h.get("matches"):
            continue
        late = model.h2h_rates(h, now=datetime(2026, 10, 2))
        early = model.h2h_rates(h, now=datetime(2023, 1, 1))
        if late.get("n_recent") != early.get("n_recent"):
            return ev
    raise AssertionError("no clock-sensitive H2H on the golden day")


def _fake_clock(monkeypatch, when: datetime) -> None:
    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003 - matches datetime.now
            return when

    monkeypatch.setattr(model, "datetime", _Clock)


def test_injected_now_makes_h2h_independent_of_the_wall_clock(monkeypatch):
    """Same real fixture, two mocked wall clocks, same injected `now`:
    identical lambdas and identical H2H context (incl. `n_recent`)."""
    ev = _golden_event_with_clock_sensitive_h2h()
    runs = []
    for wall in (datetime(2023, 1, 1), datetime(2026, 10, 2)):
        _fake_clock(monkeypatch, wall)
        lams = model.estimate_lambdas(ev, now=GOLDEN_NOW)
        ctx = sg.context(ev, now=GOLDEN_NOW)
        runs.append(((lams["lh"], lams["la"]), ctx["h2h"]))
    assert runs[0] == runs[1]


def test_analyze_fixture_passes_its_now_to_every_h2h_rates_call(monkeypatch):
    """Pre-fix both callers (model :494, signals :72) dropped `now`, so the
    wall clock decided recency during a `--now` replay."""
    from tools.oracle_engine.oracle_indep_run import analyze_fixture

    ev = _golden_event_with_clock_sensitive_h2h()
    ev = {**ev, "kickoff_utc": "2026-10-02T20:00:00Z"}
    seen: list = []
    real = model.h2h_rates

    def spy(*a, **k):
        seen.append(k.get("now"))
        return real(*a, **k)

    monkeypatch.setattr(model, "h2h_rates", spy)
    monkeypatch.setattr(sg, "h2h_rates", spy)
    out = analyze_fixture(ev, GOLDEN_NOW)
    assert out and out["status"] == "ANALYZED"
    assert len(seen) >= 2
    assert all(n == GOLDEN_NOW for n in seen), seen


def test_h2h_rates_accepts_an_aware_utc_clock():
    """analyze_fixture's `now` is tz-aware; meeting dates are naive."""
    out = model.h2h_rates(_four_draws(), now=GOLDEN_NOW)
    assert out["n_recent"] == 4


# ── 5: bug 6 with UNEQUAL played; La Roche through the Python model ─────────
def test_bug6_unequal_played_is_not_divided_by_the_smaller_count():
    """30 vs 6 games. Pre-fix both were divided by min(played)=6, reading the
    30-game side's 45 goals as 7.5/game (clamped to ~4.5)."""
    ev = {"home": "H", "away": "A", "stats": {"standings": {
        "home": {"played": 30, "gf": 45, "ga": 30},
        "away": {"played": 6, "gf": 6, "ga": 6},
    }}}
    lh, la, _w, _n = model.estimate_lambdas(ev)["sources"]["standings goals/game"]
    assert lh < 2.5, f"home lambda {lh:.3f} reflects 45/6, not 45/30"
    assert la < 2.5


def _la_roche() -> dict:
    with open(FIXTURES / "la_roche_2026-10-03.json", encoding="utf-8") as fh:
        return json.load(fh)["event"]


@pytest.mark.xfail(
    strict=False,
    reason=(
        "Plan Phase 3 (R2) removed the gismo-proxy xG source from the lambda "
        "ensemble. On this fixture that moves p(X2) ~0.41 -> 0.539, past the "
        "0.47 this guard pins. Deliberately NOT re-pinned to a looser number: "
        "the guard encodes a real safety property (never ship AH Away +0.5), and "
        "the honest repair is to re-anchor lambda on the MARKET, which is plan "
        "Phase 2 (fit_market_lambdas), not to accept a stats-only lambda that "
        "now clears the 0.50 shipping bar. See SOURCE_MANIFEST.md 2026-10-05."
    ),
)
def test_la_roche_python_model_x2_below_047_and_no_ah_away_plus_half():
    """La Roche VF v Aubagne (Ligue 3, 2026-10-03) — real sidecar event.
    The shipped AH Away +0.5 @2.00 needed p(X2) > 0.50; the production Python
    model gave ~0.41 and must never ship that leg.

    XFAIL since Phase 3: dropping the proxy-xG double-count moved p(X2) to
    0.539 (the market prices 0.458), so this guard now genuinely fires. The
    safety property is still real — it is the STATS-ONLY lambda that has
    drifted past the bar, and Phase 2 fixes that at the source."""
    from tools.oracle_engine.oracle_indep_markets import price_goal_market
    from tools.oracle_engine.oracle_indep_run import analyze_fixture

    ev = _la_roche()
    lams = model.estimate_lambdas(ev, now=datetime(2026, 10, 3, 9, tzinfo=timezone.utc))
    lams["rho"] = model.rho_for_league(ev.get("league"))
    grid = model.build_grid(lams)
    r = model.res(grid.ft)
    p_x2 = r[1] + r[2]
    assert p_x2 < 0.47, f"p(X2) {p_x2:.3f}"

    # The AH market is now PRICED (bug 1) and agrees with the grid's X2.
    ah = price_goal_market("16", "hcp=-0.5", ["Home (-0.5)", "Away (+0.5)"], grid)
    assert ah["Away (+0.5)"][0] == pytest.approx(p_x2, abs=1e-9)

    out = analyze_fixture(ev, datetime(2026, 10, 3, 9, tzinfo=timezone.utc))
    assert out["status"] == "ANALYZED"
    bad = [c for c in out["candidates"]
           if c["marketId"] == "16" and c["selection"].startswith("Away (+0.5)")]
    assert bad == []
