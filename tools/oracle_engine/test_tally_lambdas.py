"""[2026-10-04] One tally per candidate: the lambdas a row is DISPLAYED with are
the lambdas it was GATED with.

`build_fixture` threads the fixture's lambdas into `score_candidate` (the
doctrine block's A5 residual needs them), but the Under -> AH pivot scored its
rungs with no lambdas. A pivot row therefore passed or failed the S1
corroboration bar (C' >= 2, X' = 0) on one tally and carried another in its
`tally` field. These tests pin the single-tally invariant at both layers: the
pivot module itself, and the `build_fixture` wiring that feeds it.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from . import candidates as C
from . import evidence as E
from . import pivot as P
from .test_pivot import HOME_STRONG, LA_ROCHE_LADDER, TRIGGER, _p_cover, la_roche

LAM = {"lam_h": 0.7, "lam_a": 1.0}


@pytest.fixture(autouse=True)
def lambda_sensitive_doctrine(monkeypatch):
    """The real doctrine block abstains on every claim (its residual re-reads
    the rows recent/venue already vote on), so no production block reads the
    lambdas today and every consistency check below would pass vacuously. This
    probe stands in for the one block that takes lambdas: +1 when they reach it,
    0 when they do not. A call site that drops the lambdas then shows up as a
    one-vote C' difference — which is exactly the 10-04 pivot bug's shape."""
    def probe(ev, claim, lam_h=None, lam_a=None, lam_dc_h=None):
        return (1, "probe: lambdas received") if lam_h is not None else (0, None)

    monkeypatch.setattr(E, "_b_doctrine", probe)


def test_the_lambdas_actually_move_the_home_tally():
    """Guard for the tests below: without this, 'consistent' could just mean
    'the lambdas do nothing on this fixture'."""
    claim = E.result_claim("home", "win")
    without = E.score_candidate(la_roche(), claim)
    with_ = E.score_candidate(la_roche(), claim, **LAM)
    assert with_["c"] == without["c"] + 1


def test_evaluate_rung_scores_with_the_lambdas_it_is_given():
    # [2026-10-08 WS4] The expectation goes through `score_tally` — the same
    # dispatcher `evaluate_rung` uses — not `evidence.score_candidate`
    # directly: in directive mode the rung is gated on F1-F10, and comparing
    # it against the legacy eight blocks would assert the two engines agree
    # when the whole point of WS4 is that only one of them is asked.
    rungs = P.ah_pivot_rungs("home", LA_ROCHE_LADDER)
    assert rungs
    for rung in rungs:
        r = P.evaluate_rung(rung, la_roche(), _p_cover(2.0, 0.55), **LAM)
        t = P.score_tally(la_roche(), r["claim"], **LAM)
        assert (r["c"], r["x"]) == (t["c"], t["x"]), rung


def test_pivot_pick_tally_matches_the_lambda_tally():
    """The shipped pivot pick's C'/X' are the lambda-aware tally, so the
    corroboration gate and the displayed tally are the same numbers."""
    picks = P.build_under_pivot_candidates(la_roche(), TRIGGER, HOME_STRONG,
                                           LA_ROCHE_LADDER, _p_cover(2.0, 0.55), **LAM)
    assert picks
    from .directive import selection_mode
    if selection_mode()[0] != "directive":
        # [WS5] Legacy keeps its single legacy-key winner, asserted as always;
        # directive (D2) returns every rung that clears the local bars and the
        # selector's pattern-first key picks among them — the PROPERTY below
        # (displayed tally == lambda tally) is what both modes must honour.
        assert len(picks) == 1
    for pick in picks:
        t = P.score_tally(la_roche(), pick["claim"], **LAM)
        assert (pick["c"], pick["x"]) == (t["c"], t["x"])


def test_pivot_without_lambdas_keeps_its_old_tally():
    """Lambdas are optional: a caller that passes none gets the same tally a
    lambda-less direct call returns (mode's own engine, doctrine abstains)."""
    picks = P.build_under_pivot_candidates(la_roche(), TRIGGER, HOME_STRONG,
                                           LA_ROCHE_LADDER, _p_cover(2.0, 0.55))
    assert picks
    t = P.score_tally(la_roche(), picks[0]["claim"])
    assert (picks[0]["c"], picks[0]["x"]) == (t["c"], t["x"])


# --- the build_fixture wiring -------------------------------------------------------
def _ah_market(spec: str, home: str, away: str) -> dict:
    line = float(spec)
    return {"id": "16", "name": "Handicap", "specifier": f"hcp={spec}",
            "outcomes": [{"id": "1714", "desc": f"Home ({line:+g})", "odds": home},
                         {"id": "1715", "desc": f"Away ({-line:+g})", "odds": away}]}


def _event() -> dict:
    ev = la_roche()
    ev.update({
        "eventId": "sr:match:42",
        "league": "France National",
        "kickoff_utc": "2026-10-05T14:00:00Z",
        "odds": {"allMarkets": [
            {"id": "1", "name": "1X2", "specifier": None, "outcomes": [
                {"id": "1", "desc": "Home", "odds": "1.45"},
                {"id": "2", "desc": "Draw", "odds": "4.20"},
                {"id": "3", "desc": "Away", "odds": "7.50"}]},
            _ah_market("0.5", "1.12", "6.0"),
            _ah_market("0", "1.22", "4.0"),
            _ah_market("-0.5", "2.05", "1.85"),
            _ah_market("-1", "1.95", "1.85"),
            _ah_market("-1.5", "2.90", "1.40"),
        ]},
    })
    return ev


def _analysis() -> dict:
    import math
    pmf = lambda k, l: math.exp(-l) * l ** k / math.factorial(k)  # noqa: E731
    ft = {(h, a): pmf(h, 3.0) * pmf(a, 0.3) for h in range(10) for a in range(10)}
    return {
        "candidates": [{"marketId": "16", "specifier": "hcp=-0.5", "marketName": "Handicap",
                        "selection": "Home (-0.5)", "bookOdds": "2.05", "modelProb": 0.70}],
        "model": {"res": [0.70, 0.18, 0.12], "ft": ft, "o25": 0.35, "hasRealXg": False,
                  "mu": 2.2, "lh": LAM["lam_h"], "la": LAM["lam_a"]},
    }


def test_build_fixture_threads_the_model_lambdas_into_every_tally(monkeypatch):
    """Every `score_tally` call `build_fixture` makes — the candidate tally
    AND the pivot path — carries the model's lambdas.

    [2026-10-08 WS4] The spy moved from `score_candidate` to `score_tally`:
    directive mode dispatches through the families, and a spy on the legacy
    eight-block scorer would see ZERO calls while the assertion below passed
    vacuously on the name it used to patch. The claim (same lambdas, every
    tally) is unchanged; only the callee's name is."""
    seen: list[tuple] = []
    real = C.score_tally

    def spy(ev, claim, **kw):
        seen.append((claim.get("kind"), kw.get("lam_h"), kw.get("lam_a")))
        return real(ev, claim, **kw)

    monkeypatch.setattr(C, "score_tally", spy)
    monkeypatch.setattr(P, "score_tally", spy)
    C.build_fixture(_event(), _analysis(), now=datetime(2026, 10, 4, 9, 0))
    assert seen, "build_fixture made no tally calls"
    missing = [s for s in seen if (s[1], s[2]) != (LAM["lam_h"], LAM["lam_a"])]
    assert not missing, f"tally calls without the model lambdas: {missing}"


def test_build_fixture_pivot_rows_gate_on_the_tally_they_display(monkeypatch):
    # [2026-10-08 WS5 §7 item 5] The fixture triggers via the LEGACY low-total
    # rule (P(U2.5) >= 0.58, no Under leg in the book at all); directive mode
    # replaced that trigger (D2: best-ranked candidate is an Under) and this
    # file's other tests already cover the directive tally property. Pinned to
    # legacy so the assertion stays byte-for-byte — never deleted.
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    from . import candidates as _cand
    monkeypatch.setattr(_cand, "_MODE", ("legacy",))
    out = C.build_fixture(_event(), _analysis(), now=datetime(2026, 10, 4, 9, 0))
    rows = out.get("candidates") or []
    assert any(r.get("is_pivot") for r in rows), "fixture must ship a pivot row"
    for r in rows:
        assert (r["c"], r["x"]) == (r["tally"]["c"], r["tally"]["x"]), (
            r["market_type"], r.get("is_pivot"))
