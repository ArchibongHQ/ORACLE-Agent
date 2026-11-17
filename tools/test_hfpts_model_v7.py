"""Tests for tools/hfpts_model_v7.py (plan v7 §5)."""
import math

import numpy as np
import pytest

from tools import hfpts_model_v7 as M


def _bookmaker(true_p, margin_fn):
    return [1.0 / margin_fn(p) for p in true_p]


def test_devig_choice_prefers_shin_when_prices_have_favourite_longshot_bias():
    rng = np.random.default_rng(1)
    rows = []
    for _ in range(600):
        true = rng.dirichlet([4, 2, 3])
        # bookmaker shades longshots harder: implied = true^0.9 scaled -> favourite-longshot bias
        imp = true ** 0.85
        imp = imp / imp.sum() * 1.06
        odds = list((1 / imp).round(3))
        rows.append(("1x2", odds, int(rng.choice(3, p=true)), 1))
    chosen, table = M.choose_devig_methods(rows, min_n=300, min_gain=0.0)
    assert chosen["1x2"] in ("power", "shin")
    assert table["1x2"][chosen["1x2"]][1] <= table["1x2"]["proportional"][1]


def test_devig_choice_keeps_proportional_without_enough_rows():
    rows = [("x", [1.9, 1.9], 0, 1)] * 10
    chosen, _ = M.choose_devig_methods(rows, min_n=300)
    assert chosen["x"] == "proportional"


def test_dc_fit_recovers_stronger_team_and_home_advantage():
    rng = np.random.default_rng(3)
    teams = ["A", "B", "C", "D"]
    att = {"A": 0.4, "B": 0.0, "C": -0.1, "D": -0.3}
    ms, day = [], 0
    for _ in range(40):
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                day += 1
                lh = math.exp(0.2 + 0.25 + att[h] - 0.0)
                la = math.exp(0.2 + att[a])
                ms.append((h, a, int(rng.poisson(lh)), int(rng.poisson(la)), day))
    fit = M.fit_dc(ms, day + 1, xi=0.0)
    assert fit["attack"]["A"] > fit["attack"]["D"]
    assert fit["home_adv"] > 0.1
    lh, la = M.dc_lambdas(fit, "A", "D")
    assert lh > la
    assert M.dc_lambdas(fit, "A", "ZZZ") is None


def test_dc_fit_uses_only_earlier_days_and_needs_enough_matches():
    ms = [("A", "B", 1, 0, d) for d in range(10)]
    assert M.fit_dc(ms, 100) is None
    ms = [("A", "B", 1, 0, d) for d in range(100)]
    assert M.fit_dc(ms, 50, min_matches=60) is None            # only 50 matches before day 50


def test_half_share_shrinks_toward_prior_and_follows_data():
    assert M.fit_half_share([]) == pytest.approx(0.45)
    big = [(4, 10)] * 1000                                       # 40% of goals in the first half
    assert M.fit_half_share(big) == pytest.approx(0.40, abs=0.01)


def test_count_models():
    assert M.shrunk_rate(None, 0, 5.0) == 5.0
    assert M.shrunk_rate(8.0, 5, 4.0, k=5) == pytest.approx(6.0)
    assert M.count_lambda(6.0, 5.0, 5.0) == pytest.approx(6.0)
    assert sum(M.nb_pmf(k, 5.0, 0.2) for k in range(200)) == pytest.approx(1.0, abs=1e-6)
    # Poisson limit and overdispersion fattens the tails
    assert M.nb_pmf(3, 4.0, 0.0) == pytest.approx(math.exp(-4) * 4 ** 3 / 6)
    assert M.nb_over(10.0, 14.5, 0.3) > M.nb_over(10.0, 14.5, 0.0)
    assert M.nb_over(10.0, 9.5, 0.1) == pytest.approx(1 - sum(M.nb_pmf(k, 10.0, 0.1) for k in range(10)))


def test_dispersion_detects_overdispersed_counts():
    rng = np.random.default_rng(5)
    mu = np.full(4000, 6.0)
    counts = rng.negative_binomial(n=5, p=5 / 11, size=4000)    # mean 6.0, var = 6 + 6^2/5
    assert M.fit_dispersion(counts, mu) == pytest.approx(0.2, abs=0.06)
    assert M.fit_dispersion([1, 2], [1, 2]) == 0.0


def test_adjust_caps_each_unfitted_input_and_the_total():
    p, moves, capped = M.adjust(0.60, {"weather": 5.0}, {"weather": 2.0})
    assert moves["weather"] == pytest.approx(0.015)
    assert p == pytest.approx(0.615)
    sig = {k: 3.0 for k in ("injuries", "referee", "weather", "h2h", "form")}
    w = {k: 2.0 for k in sig}
    p, moves, capped = M.adjust(0.50, sig, w, fitted={"form"})
    assert capped and abs(sum(moves.values())) == pytest.approx(0.06)
    assert p == pytest.approx(0.56)
    assert moves["form"] > moves["weather"]                      # fitted input not clamped to 1.5 pts first


def test_adjust_ignores_missing_zero_and_nan():
    p, moves, capped = M.adjust(0.5, {"elo": None, "xg": float("nan"), "form": 1.0}, {"elo": 1, "xg": 1, "form": 0.0})
    assert p == 0.5 and moves == {} and not capped
    p, _, _ = M.adjust(0.5, {"form": -2.0}, {"form": 1.0})
    assert p < 0.5


def test_fit_weights_finds_real_signal_and_ignores_noise():
    rng = np.random.default_rng(11)
    n = 6000
    p0 = rng.uniform(0.3, 0.8, n)
    form = rng.normal(size=n)
    noise = rng.normal(size=n)
    true_p = M._expit(M._logit(p0) + 0.25 * form)
    won = rng.random(n) < true_p
    rows = [(p0[i], bool(won[i]), {"form": form[i], "weather": noise[i]}) for i in range(n)]
    fit = M.fit_weights(rows, inputs=("form", "weather"), l2=50.0)
    assert fit["weights"]["form"] == pytest.approx(0.25, abs=0.08)
    assert abs(fit["weights"].get("weather", 0.0)) < 0.08
    assert fit["lift"] > 0
    assert M.fit_weights([])["n"] == 0


def test_fit_weights_keeps_thin_input_at_zero():
    rows = [(0.6, i % 2 == 0, {"referee": 1.0} if i < 10 else {}) for i in range(500)]
    assert "referee" not in M.fit_weights(rows, inputs=("referee",))["weights"]


def test_kill_switch_kills_a_harmful_input_and_keeps_a_useful_one():
    rng = np.random.default_rng(2)
    days = {}
    for d in range(60):
        rows = []
        for _ in range(80):
            p0 = rng.uniform(0.4, 0.7)
            s = rng.normal()
            won = rng.random() < M._expit(M._logit(p0) + 0.3 * s)      # 'good' truly predicts; 'bad' is anti-signal
            rows.append((p0, bool(won), {"good": s, "bad": -s}))
        days[f"2026-09-{d + 1:02d}"] = rows
    lifts = M.input_lifts(days, {"good": 0.3, "bad": 0.3}, inputs=("good", "bad"))
    status, ci = M.kill_switch(lifts)
    assert status["good"] == "keep" and status["bad"] == "kill"
    thin, _ = M.kill_switch({"x": {"d1": 0.1}})
    assert thin["x"] == "thin"


def test_reliability_cut_reports_measured_rate_and_never_raises():
    rows = [("goals", 0.80, 1.25, i < 71) for i in range(100)]   # claimed 80%, won 71%
    rows += [("btts", 0.80, 1.25, i < 90) for i in range(100)]    # measured 90%
    t = M.build_reliability(rows)
    r = M.reliability_cut(t, "goals", 0.80, 1.25)
    assert r["p_cut"] == pytest.approx(0.71) and r["n"] == 100 and r["source"] == "own"
    assert "won 71% of 100" in r["text"]
    r = M.reliability_cut(t, "btts", 0.80, 1.25)
    assert r["p_cut"] == pytest.approx(0.80)                      # measured 0.90 > claimed: not raised
    r = M.reliability_cut(t, "corners", 0.80, 1.25)
    assert r["source"] == "borrowed" and "borrowed history" in r["text"]
    assert M.reliability_cut(t, "goals", 0.30, 3.5)["source"] == "none"


def test_selection_scaling_grows_with_candidates_searched():
    rows = [(30, 0.80, i % 5 != 0) for i in range(400)]            # few candidates: calibrated (20% lost, 20% predicted)
    rows += [(400, 0.80, i % 3 != 0) for i in range(400)]          # many candidates: 33% lost vs 20% predicted
    s = M.fit_selection_scaling(rows)
    assert M.selection_k_for(s, 400) > M.selection_k_for(s, 30) >= 0.99
    assert M.selection_k_for(s, 100) == 1.0                        # bucket with no history
    assert M.selection_k_for(None, 5) == 1.0


def test_dc_penaltyblog_and_scipy_fits_agree():
    rng = np.random.default_rng(3)
    teams = ["A", "B", "C", "D"]
    att = {"A": 0.4, "B": 0.0, "C": -0.1, "D": -0.3}
    ms, day = [], 0
    for _ in range(30):
        for h in teams:
            for a in teams:
                if h != a:
                    day += 1
                    ms.append((h, a, int(rng.poisson(math.exp(0.45 + att[h]))), int(rng.poisson(math.exp(0.2 + att[a]))), day))
    assert M.dc_cross_check(ms, day + 1, xi=0.0) < 0.12
    assert M._fit_dc_scipy(ms, day + 1, xi=0.0)["source"] == "dc-fit"
    assert M.fit_dc(ms, day + 1, xi=0.0)["source"] == "penaltyblog"


def test_make_line_and_evidence_summary():
    big, small = M.make_line("last 10", 0.8, 10), M.make_line("h2h", 0.2, 2)
    assert big["weight"] > small["weight"]
    w, n = M.evidence_summary([big, small])
    assert n == 12 and 0.5 < w < 0.8                           # dominated by the larger sample
    assert M.evidence_summary([]) == (None, 0)


def test_leg_fields_assembles_capped_and_cut_leg():
    table = M.build_reliability([("goals", 0.80, 1.25, i < 71) for i in range(100)])
    f = M.leg_fields(0.80, "grid", 1.25, "goals", signals={"weather": 5.0}, weights={"weather": 2.0}, reliability=table,
                     n_searched=40, fit_rmse=0.02, evidence_lines=[M.make_line("last 10", 0.8, 10)])
    assert f["fair_chance"] == pytest.approx(0.71)             # cut to measured 71% even after the +1.5 pt input move
    assert f["edge"] == pytest.approx(0.71 * 1.25 - 1)
    assert f["reliability"] == {"won": 0.71, "n": 100, "flagged": False, "text": "legs like this won 71% of 100"}
    assert f["input_moves"][0]["input"] == "weather" and f["input_moves"][0]["pts"] == pytest.approx(1.5, abs=0.01)
    assert f["uncertainty"] > 0 and f["evidence_n"] == 10 and f["fair_source"] == "grid"


def test_leg_fields_refuses_unusable_input_and_shrinks_for_many_candidates():
    assert M.leg_fields(None, "grid", 1.5, "goals") is None
    assert M.leg_fields(0.6, "price", 1.5, "goals") is None     # fair_source must be sharp|grid
    assert M.leg_fields(0.6, "sharp", 0.9, "goals") is None
    scaling = M.fit_selection_scaling([(400, 0.80, i % 3 != 0) for i in range(400)])
    plain = M.leg_fields(0.80, "sharp", 1.3, "goals")
    shrunk = M.leg_fields(0.80, "sharp", 1.3, "goals", scaling=scaling, n_searched=400)
    assert shrunk["fair_chance"] < plain["fair_chance"] and shrunk["selection_k"] > 1
    assert plain["reliability"]["flagged"] is True and plain["input_moves"] == []
