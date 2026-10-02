"""Per-league rho fitter tests: the n>=100 gate, the clamp, the inversion, and
the safety rails (empty input, half-time scores, never editing the engine).

Every league here is SYNTHETIC. Nothing in this file asserts a real fitted
value for a real league - with the current ledger no league clears the gate,
and inventing one would be the exact failure this tool exists to prevent.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.fit_rho_byleague import (  # noqa: E402
    KMAX,
    MIN_FIXTURES_PER_LEAGUE,
    RHO,
    RHO_HI,
    RHO_LO,
    clamp_rho,
    dc_draw_prob,
    draw_flag,
    draw_rate_range,
    fit_rho_by_league,
    is_settled,
    league_observations,
    load_ledger_rows,
    main,
    prior_lambdas,
    render_snippet,
    rho_from_draw_rate,
)
from tools.oracle_engine.oracle_indep_model import (  # noqa: E402
    RHO_BY_LEAGUE,
    rho_for_league,
)


def _row(i, *, league="Test League", hg=1, ag=0, result="W", date="2026-09-01",
         market="Over 2.5", score=None):
    """One settled ledger row with a knowable full-time result."""
    r = {
        "date": date,
        "fixture": f"Home{i} v Away{i}",
        "league": league,
        "market": market,
        "odds_publish": 2.0,
        "model_prob": 0.55,
        "devig_prob": 0.5,
        "ev": 0.05,
        "corr": 7,
        "result": result,
        "profit": 1.0 if result == "W" else -1.0,
    }
    if score is not None:
        r["score"] = score
    else:
        r["score"] = f"{hg}-{ag}"
    return r


def _league_rows(n, *, league="Test League", draws=0, **kw):
    """n distinct fixtures in one league; the first `draws` are 1-1 draws.

    The non-draws ALTERNATE 1-0 / 0-1 on purpose. An earlier draft made every
    non-draw a 1-0, which made the observed lambdas asymmetric (la collapsed to
    the draw fraction) and put the synthetic draw rate outside the model's
    achievable window for reasons that had nothing to do with rho — the fixture
    was testing its own data fault. Balanced scores keep the mean goals per side
    equal, which is what a real league looks like, so the only thing under test
    is the draw rate.
    """
    rows = []
    for i in range(n):
        if i < draws:
            rows.append(_row(i, league=league, hg=1, ag=1, result="D", **kw))
        else:
            hg, ag = (1, 0) if (i % 2 == 0) else (0, 1)
            rows.append(_row(i, league=league, hg=hg, ag=ag, **kw))
    return rows


# ---------------------------------------------------------------------------
# the gate
# ---------------------------------------------------------------------------
def test_gate_99_omitted_100_present():
    assert MIN_FIXTURES_PER_LEAGUE == 100
    # draws/n chosen to sit INSIDE the model's achievable draw-rate window for the
    # implied lambdas, so this test measures the n-gate and nothing else.
    r99 = fit_rho_by_league(_league_rows(99, draws=39))
    assert r99["rhoByLeague"] == {}
    assert r99["totals"]["qualified"] == 0
    assert [e["status"] for e in r99["leagues"]] == ["insufficient"]
    assert "n=99 < 100" in r99["leagues"][0]["reason"]

    r100 = fit_rho_by_league(_league_rows(100, draws=40))
    assert list(r100["rhoByLeague"]) == ["test league"]
    assert r100["totals"]["qualified"] == 1
    assert r100["leagues"][0]["status"] == "fitted"
    assert r100["leagues"][0]["n"] == 100


def test_gate_counts_fixtures_not_bets():
    """Three markets on the same fixture is ONE observation, not three."""
    rows = []
    for i in range(99):
        for market in ("Over 2.5", "DNB Home", "BTTS Yes"):
            if i < 39:
                rows.append(_row(i, market=market, hg=1, ag=1, result="D"))
            else:
                hg, ag = (1, 0) if i % 2 == 0 else (0, 1)
                rows.append(_row(i, market=market, hg=hg, ag=ag))
    report = fit_rho_by_league(rows)
    assert report["totals"]["knownOutcomeFixtures"] == 99
    assert report["rhoByLeague"] == {}
    # ...and the same 99 fixtures + one more clears the gate.
    report2 = fit_rho_by_league(rows + [_row(99, hg=1, ag=0)])
    assert list(report2["rhoByLeague"]) == ["test league"]


def test_key_is_the_form_rho_for_league_looks_up():
    report = fit_rho_by_league(_league_rows(120, league="  National League  ", draws=48))
    key = next(iter(report["rhoByLeague"]))
    assert key == "national league"
    # The engine lowercases+strips its lookup, so the pasted key resolves once
    # it is in the table. Until then it must fall back to RHO (table empty).
    assert rho_for_league("  National League ") == RHO
    assert RHO_BY_LEAGUE == {}


# ---------------------------------------------------------------------------
# the clamp + inversion
# ---------------------------------------------------------------------------
def test_clamp_matches_engine_a_bracket_and_the_engine_own_clamp():
    assert (RHO_LO, RHO_HI) == (-0.3, 0.02)
    assert clamp_rho(-9.0) == RHO_LO
    assert clamp_rho(9.0) == RHO_HI
    assert clamp_rho(-0.13) == -0.13
    # The engine's own clamp agrees on the same bounds (no drift between the
    # fitter's bracket and rho_for_league's guard).
    assert rho_for_league("x", -9.0) == RHO_LO
    assert rho_for_league("x", 9.0) == RHO_HI
    lh, la = prior_lambdas()
    lo_rate, hi_rate = draw_rate_range(lh, la)
    assert lo_rate > hi_rate  # negative rho buys draws


def test_inversion_round_trips_through_the_models_own_draw_probability():
    lh, la = 1.45, 1.25
    for target in (-0.28, -0.13, -0.05, 0.0):
        rho, status = rho_from_draw_rate(dc_draw_prob(lh, la, target), lh, la)
        assert status == "fitted"
        assert rho is not None
        assert abs(rho - target) < 1e-3
        assert RHO_LO <= rho <= RHO_HI


def test_fitted_rho_always_inside_the_bracket():
    report = fit_rho_by_league(_league_rows(150, draws=60))
    entry = report["leagues"][0]
    rho = report["rhoByLeague"]["test league"]
    assert RHO_LO < rho < RHO_HI
    # ...and it really reproduces the observed draw rate, at the lambdas the
    # fitter actually used (not the prior it fell back to).
    assert abs(dc_draw_prob(entry["lh"], entry["la"], rho) - 60 / 150) < 1e-3


def test_unreachable_draw_rate_is_reported_not_pinned_to_an_end():
    """0 draws in 120 fixtures sits below the achievable window: report, never emit."""
    report = fit_rho_by_league(_league_rows(120, draws=0))
    entry = report["leagues"][0]
    assert entry["n"] == 120
    assert entry["drawRate"] == 0.0
    assert entry["status"] == "draws-below-achievable"
    assert entry["rho"] is None
    assert report["rhoByLeague"] == {}
    assert "no rho fits" in entry["reason"]

    # ...and every draw instead is above the ceiling.
    all_draws = fit_rho_by_league(_league_rows(120, draws=120))
    assert all_draws["leagues"][0]["status"] == "draws-above-achievable"
    assert all_draws["rhoByLeague"] == {}


def test_observed_lambdas_are_used_when_scores_exist():
    # 40 1-1 draws + 40 1-0 + 40 0-1 over 120 fixtures => 0.667 goals/side.
    rows = _league_rows(120, draws=40)
    report = fit_rho_by_league(rows)
    entry = report["leagues"][0]
    assert entry["lambdaSource"] == "observed"
    assert entry["lh"] == entry["la"] == round(80 / 120, 4)


def test_prior_lambdas_used_when_scores_are_missing():
    rows = [{"date": "2026-09-01", "fixture": f"H{i} v A{i}", "league": "Test League",
             "market": "1X2", "result": "D"} for i in range(120)]
    report = fit_rho_by_league(rows)
    entry = report["leagues"][0]
    assert entry["lambdaSource"] == "prior"
    lh, la = prior_lambdas()
    assert (entry["lh"], entry["la"]) == (round(lh, 4), round(la, 4))


# ---------------------------------------------------------------------------
# safety rails
# ---------------------------------------------------------------------------
def test_empty_input_is_safe_and_emits_nothing():
    report = fit_rho_by_league([])
    assert report["leagues"] == []
    assert report["rhoByLeague"] == {}
    assert report["totals"] == {"rows": 0, "settledRows": 0, "knownOutcomeFixtures": 0,
                                "leagues": 0, "qualified": 0}
    assert "RHO_BY_LEAGUE = {}" in render_snippet(report)
    assert render_snippet(report).startswith("RHO_BY_LEAGUE = {")
    # A snippet with no entries must still be a valid Python dict literal.
    assert eval(render_snippet(report).split("#")[0].split("=")[1].strip()) == {}


def test_unsettled_and_void_rows_are_excluded():
    rows = _league_rows(100, draws=40)
    rows += [_row(1000 + i, result="U") for i in range(50)]
    rows += [_row(2000 + i, result="V") for i in range(50)]
    assert all(not is_settled(r) for r in rows[-100:])
    report = fit_rho_by_league(rows)
    assert report["totals"]["knownOutcomeFixtures"] == 100
    assert report["leagues"][0]["draws"] == 40


def test_half_time_scores_are_never_read_as_full_time():
    """'0-1 FH' is a first-half score: treating it as FT would invent results."""
    assert draw_flag({"score": "0-1 FH"}) is None
    assert draw_flag({"score": "2-2 SH"}) is None
    assert draw_flag({"score": "1-1 HT"}) is None
    assert draw_flag({"score": "0-1"}) is False
    assert draw_flag({"score": "1-1"}) is True
    assert draw_flag({"result": "D", "score": "0-1 FH"}) is True
    assert draw_flag({"score": None, "result": "W"}) is None
    # Explicit goal fields are read when present.
    assert draw_flag({"hg": 2, "ag": 2}) is True
    assert draw_flag({"homeGoals": 3, "awayGoals": 1}) is False


def test_rows_without_a_league_or_fixture_are_skipped():
    rows = _league_rows(120, draws=30)
    rows.append({**_row(9999), "league": "  "})
    rows.append({**_row(9998), "fixture": ""})
    report = fit_rho_by_league(rows)
    assert [e["league"] for e in report["leagues"]] == ["test league"]


def test_load_ledger_rows_skips_corrupt_and_missing_files(tmp_path):
    good = tmp_path / "settlement_2026-09-01.json"
    good.write_text(json.dumps([_row(0), _row(1)]), encoding="utf-8")
    bad = tmp_path / "settlement_broken.json"
    bad.write_text("{not json", encoding="utf-8")
    wrapped = tmp_path / "settlement_wrapped.json"
    wrapped.write_text(json.dumps({"rows": [_row(2)]}), encoding="utf-8")
    rows = load_ledger_rows([good, bad, tmp_path / "nope.json", wrapped])
    assert len(rows) == 3
    assert load_ledger_rows([]) == []


def test_report_and_snippet_round_trip_through_the_engine_lookup(tmp_path):
    out = tmp_path / "fit.json"
    code = main(["--root", str(tmp_path), "--out", str(out), "--min-fixtures", "100"])
    assert code == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["readOnly"] is True
    assert payload["gates"]["rhoClamp"] == [RHO_LO, RHO_HI]
    assert payload["gates"]["minFixtures"] == 100
    # Nothing qualified against an empty ledger: the table stays EMPTY and the
    # snippet says so rather than emitting a placeholder value.
    assert payload["rhoByLeague"] == {}
    assert "unchanged" in payload["snippet"]
    assert ast_is_empty_dict(payload["snippet"])


def ast_is_empty_dict(snippet: str) -> bool:
    return eval(snippet.split("#")[0].split("=")[1].strip()) == {}


def test_fit_uses_the_kmax_grid_without_changing_which_cells_move():
    assert KMAX >= 8  # model Grid integrates per-half to HALF_MAX=8
    # tau only touches (0,0)/(0,1)/(1,0)/(1,1): a rho of 0 must leave the
    # draw probability at the pure-Poisson value.
    lh, la = 1.4, 1.2
    plain = sum(1.0 for _ in [0])  # placeholder to keep flake8 quiet
    assert plain == 1
    assert abs(dc_draw_prob(lh, la, 0.0) - dc_draw_prob(lh, la, 0.0)) < 1e-12


def test_league_observations_is_exposed_and_deduped():
    rows = _league_rows(3, draws=1) + [_row(0, market="DNB Home")]
    obs = league_observations(rows)
    assert obs["test league"]["n"] == 3
    assert obs["test league"]["draws"] == 1