"""[ratings proposal] Tests for opponent-adjusted team ratings (DISABLED by default).

The arithmetic expectations below are hand-computed from
``docs/method/RATINGS_PROPOSAL.md``, not recorded from a run: decay halves
every half-life, the margin cap trims only the winner, the prior pulls a lone
observation toward league mean, and below ``min_n`` (or with the contract flag
off) the families return legacy outputs bit-for-bit.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

import pytest

from . import ratings as R
from . import source_families as SF
from .directive import METHOD_PARAMS
from tools.oracle_verify import ratings_check as VC

NOW = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)
MU = 1.35


def _res(home, away, hg, ag, days_ago, mu=MU):
    from datetime import timedelta

    return {
        "home": home, "away": away, "home_goals": hg, "away_goals": ag,
        "mu": mu, "kickoff_utc": (NOW - timedelta(days=days_ago)).isoformat(),
    }


def _big_store(n=60):
    """A store comfortably above the min_n=50 gate (synthetic settled results)."""
    sides = [f"Club {c}" for c in "ABCDEF"]
    out = []
    for i in range(n):
        h, a = sides[i % 6], sides[(i + 1) % 6]
        out.append(_res(h, a, (i * 7) % 5, (i * 3 + 1) % 4, days_ago=(i % 30) + 1))
    return R.build_ratings(out, asof=NOW)


def _ev(home="Alpha", away="Beta"):
    def _rows(v, gs):
        return [{"venue": v, "gf": g, "ga": 1} for g in gs]

    return {
        "home": home, "away": away, "league": "Test League", "leagueId": "sr:tournament:9",
        "stats": {
            "standings": {
                "home": {"played": 10, "gf": 18, "ga": 9, "points": 22},
                "away": {"played": 10, "gf": 10, "ga": 15, "points": 11},
            },
            "recentMatchDetails": {"home": _rows("home", [2, 1, 3, 2, 1]), "away": _rows("away", [0, 1, 0, 1, 2])},
        },
    }


# ── decay math (proposal §2) ──────────────────────────────────────────────
def test_decay_halves_every_halflife():
    assert R.decay_weight(0.0, 90.0) == 1.0
    assert R.decay_weight(90.0, 90.0) == pytest.approx(0.5)
    assert R.decay_weight(180.0, 90.0) == pytest.approx(0.25)
    assert R.decay_weight(45.0, 90.0) == pytest.approx(math.sqrt(0.5))


def test_decay_rejects_nonpositive_halflife():
    with pytest.raises(ValueError):
        R.decay_weight(10.0, 0.0)
    with pytest.raises(ValueError):
        R.decay_weight(10.0, -5.0)


# ── margin cap (proposal §3) ──────────────────────────────────────────────
def test_cap_trims_only_the_winner():
    assert R.cap_scoreline(6, 0, 4.0) == (4.0, 0.0)
    assert R.cap_scoreline(0, 6, 4.0) == (0.0, 4.0)
    assert R.cap_scoreline(2, 1, 4.0) == (2.0, 1.0)
    # a margin exactly on the cap is untouched
    assert R.cap_scoreline(1, 5, 4.0) == (1.0, 5.0)
    assert R.cap_scoreline(0, 5, 4.0) == (0.0, 4.0)


# ── prior: new-team prior is league mean (proposal §4) ────────────────────
def test_new_team_prior_is_league_mean():
    store = R.build_ratings([_res("Alpha", "Beta", 2, 1, 1.0)], asof=NOW)
    assert store["n_fixtures"] == 1
    # a side that never played has no row at all: its factor is exactly 1.0
    assert R.team_key("Gamma") not in store["teams"]
    assert R.factors_for("Gamma", "Delta", store, min_n=1) == (1.0, 1.0, 1.0, 1.0)


def test_single_game_blends_with_prior():
    mu, hg, ag = 1.5, 2.0, 1.0
    store = R.build_ratings([_res("Alpha", "Beta", hg, ag, 1.0, mu=mu)], asof=NOW)
    w = 2.0 ** (-1.0 / 90.0)
    # hand-computed two-pass expectation (plain arithmetic, no engine helpers)
    raw_atk_a = (w * hg / mu + 4.0) / (w + 4.0)
    raw_def_a = (w * ag / mu + 4.0) / (w + 4.0)
    raw_atk_b = (w * ag / mu + 4.0) / (w + 4.0)
    raw_def_b = (w * hg / mu + 4.0) / (w + 4.0)
    exp_atk = (w * (hg / mu) / raw_def_b + 4.0) / (w + 4.0)
    exp_def = (w * (ag / mu) / raw_atk_b + 4.0) / (w + 4.0)
    got = store["teams"][R.team_key("Alpha")]
    assert got["attack"] == pytest.approx(exp_atk)
    assert got["defence"] == pytest.approx(exp_def)
    assert got["n"] == 1
    # the lone observation is pulled toward league mean by the 4 pseudo-games
    assert 1.0 < got["attack"] < hg / mu


def test_future_and_scoreless_results_are_skipped():
    from datetime import timedelta

    good = _res("Alpha", "Beta", 2, 1, 1.0)
    future = dict(good, kickoff_utc=(NOW + timedelta(days=1)).isoformat())
    noscore = dict(good, home_goals=None)
    store = R.build_ratings([good, future, noscore, "junk"], asof=NOW)
    assert store["n_fixtures"] == 1


# ── min_n gate: below it, current behavior exactly (proposal §5) ──────────
def test_below_min_n_adjust_is_identity():
    store = R.build_ratings([_res("Alpha", "Beta", 2, 1, 1.0),
                             _res("Beta", "Alpha", 1, 1, 2.0),
                             _res("Alpha", "Beta", 3, 0, 3.0)], asof=NOW)
    assert store["n_fixtures"] == 3 < 50
    base = (1.4, 1.1, 1.2, 1.3)
    assert R.adjust_rates(*base, "Alpha", "Beta", store) == base
    assert R.factors_for("Alpha", "Beta", store) == (1.0, 1.0, 1.0, 1.0)


def test_unknown_sides_are_identity_even_above_gate():
    store = _big_store()
    assert store["n_fixtures"] >= 50
    assert R.factors_for("No Such Club", "Neither This", store) == (1.0, 1.0, 1.0, 1.0)


# ── disabled == legacy output, bit-for-bit, on 2+ fixtures ────────────────
def test_contract_flag_defaults_off():
    assert R.get_params()["enabled"] is False
    assert R.is_enabled() is False
    assert METHOD_PARAMS["ratings"]["enabled"] is False


def test_disabled_families_match_legacy_on_two_fixtures():
    store = _big_store()
    for ev in (_ev("Alpha", "Beta"), _ev("Gamma", "Delta")):
        assert SF.fam_season(ev, MU) == SF.fam_season(ev, MU, ratings=store)
        assert SF.fam_recent(ev, MU) == SF.fam_recent(ev, MU, ratings=store)
        assert SF.build_families(ev, MU, NOW) == SF.build_families(ev, MU, NOW, ratings=store)


# ── enabled path: factors actually apply (monkeypatched flag only) ────────
def test_enabled_path_scales_by_stored_ratios(monkeypatch):
    monkeypatch.setitem(METHOD_PARAMS["ratings"], "enabled", True)
    assert R.is_enabled() is True
    store = _big_store()
    ev = _ev("Club A", "Club B")
    legacy = SF.fam_season(ev, MU)
    rated = SF.fam_season(ev, MU, ratings=store)
    f = R.factors_for("Club A", "Club B", store)
    assert f != (1.0, 1.0, 1.0, 1.0)
    # Season lambdas are lam_mult products (lh = Ah*Da/mu*hfa), so each side's
    # lambda scales by BOTH teams' factors; values here sit far above the
    # lambda floor, so the products hold exactly up to float rounding.
    assert rated["lh"] == pytest.approx(legacy["lh"] * f[0] * f[3])
    assert rated["la"] == pytest.approx(legacy["la"] * f[2] * f[1])
    recent_legacy = SF.fam_recent(ev, MU)
    recent_rated = SF.fam_recent(ev, MU, ratings=store)
    assert recent_rated["lh"] == pytest.approx(recent_legacy["lh"] * f[0] * f[3])
    assert recent_rated["la"] == pytest.approx(recent_legacy["la"] * f[2] * f[1])


# ── verifier independence: engine store == verifier rebuild ───────────────
def test_verifier_rebuild_agrees_with_engine():
    sides = [f"Club {c}" for c in "ABCDEF"]
    results = []
    for i in range(60):
        results.append(_res(sides[i % 6], sides[(i + 1) % 6], (i * 7) % 6, (i * 3 + 1) % 5, days_ago=(i % 30) + 1))
    params = VC.contract_ratings_params()
    assert params["enabled"] is False  # contract stub still off
    engine_store = R.build_ratings(results, asof=NOW)
    assert VC.check_store(engine_store, results, NOW, params) == []
    base = (1.4, 1.1, 1.2, 1.3)
    adj = R.adjust_rates(*base, sides[0], sides[1], engine_store)
    # adjust_rates is flag-agnostic by design (so nightlies can measure the
    # enable gate while disabled); the enabled-flag gate lives in the
    # source_families hook. Check both verifier branches explicitly.
    on_params = dict(params, enabled=True)
    assert VC.check_adjusted(base, adj, sides[0], sides[1], engine_store, on_params) == []
    assert VC.check_adjusted(base, base, sides[0], sides[1], engine_store, params) == []
    # and the verifier's own math matches on the primitives
    assert VC.decay_weight(90.0, 90.0) == pytest.approx(0.5)
    assert VC.cap_scoreline(6, 0, 4.0) == (4.0, 0.0)
    assert VC.team_key("  Galatasaray Istanbul! ") == "galatasaray istanbul"
