"""Tests for tools/hfpts_model_v7.py (plan v7 §5)."""
import json
import math
import os

import numpy as np
import pytest

from tools import hfpts_model_v7 as M
from tools.oracle_verify import grid as GR

DATA_V7 = r"C:\Users\HP PC\Documents\ORACLE\wt-v7\.tmp\data_v7"


# ------------------------------------------------------------------ 1. margin removal

def test_devig_choice_prefers_shin_when_prices_have_favourite_longshot_bias():
    rng = np.random.default_rng(1)
    rows = []
    for _ in range(600):
        true = rng.dirichlet([4, 2, 3])
        imp = true ** 0.85                                       # longshots shaded harder: favourite-longshot bias
        imp = imp / imp.sum() * 1.06
        rows.append(("1x2", list((1 / imp).round(3)), int(rng.choice(3, p=true)), 1))
    chosen, table = M.choose_devig_methods(rows, min_n=300, min_gain=0.0)
    assert chosen["1x2"] in ("power", "shin")
    assert table["1x2"][chosen["1x2"]][1] <= table["1x2"]["proportional"][1]


def test_devig_choice_keeps_proportional_without_enough_rows():
    chosen, _ = M.choose_devig_methods([("x", [1.9, 1.9], 0, 1)] * 10, min_n=300)
    assert chosen["x"] == "proportional"


def test_fit_params_uses_stored_scores_and_league_fits():
    rng = np.random.default_rng(4)
    rows = []
    for _ in range(400):
        true = rng.dirichlet([4, 2, 3])
        imp = true ** 0.85
        imp = imp / imp.sum() * 1.06
        rows.append(("1x2", list(1 / imp), int(rng.choice(3, p=true)), 1))
    fx = [{"eid": str(i), "league": "L1", "hg": 1, "ag": 0, "ht": 0, "lh": 1.4, "la": 1.0, "lg_p1": 1.2,
           "lg_p2": 1.5, "counts": [["corners", 10.0, 12.0]] * 1} for i in range(40)]
    p = M.fit_params([{"devig": M.devig_scores(rows), "fixtures": fx}])
    assert p["devig"]["chosen"]["1x2"] in ("power", "shin")
    assert p["leagues"]["L1"]["h1_share"] < 0.45                 # every goal in the 2nd half pulls it down
    assert p["leagues"]["L1"]["h1_n"] == 40 and "corners" in p["count_disp"]


# ------------------------------------------------------------------ 2. goals and count models

def _league(seed, n_rounds, rho=0.0):
    rng = np.random.default_rng(seed)
    teams = ["A", "B", "C", "D"]
    att = {"A": 0.4, "B": 0.0, "C": -0.1, "D": -0.3}
    ms, day = [], 0
    for _ in range(n_rounds):
        for h in teams:
            for a in teams:
                if h != a:
                    day += 1
                    ms.append((h, a, int(rng.poisson(math.exp(0.45 + att[h])), ), int(rng.poisson(math.exp(0.2 + att[a]))),
                               day))
    return ms, day


def test_dc_fit_recovers_stronger_team_and_home_advantage():
    ms, day = _league(3, 40)
    fit = M.fit_dc(ms, day + 1, xi=0.0)
    assert fit["attack"]["A"] > fit["attack"]["D"]
    assert fit["home_adv"] > 0.1
    lh, la = M.dc_lambdas(fit, "A", "D")
    assert lh > la
    assert M.dc_lambdas(fit, "A", "ZZZ") is None


def test_dc_fit_uses_only_earlier_days_and_needs_enough_matches():
    assert M.fit_dc([("A", "B", 1, 0, d) for d in range(10)], 100) is None
    assert M.fit_dc([("A", "B", 1, 0, d) for d in range(100)], 50, min_matches=60) is None


def test_dc_cross_check_compares_lambdas_rho_and_low_score_cells():
    ms, day = _league(3, 30)
    cc = M.dc_cross_check(ms, day + 1, xi=0.0)
    assert set(cc) == {"lambda", "rho", "low_cells", "pb_grid_vs_paper"}
    assert cc["lambda"] < 0.12 and cc["rho"] < 0.1 and cc["low_cells"] < 0.02
    assert cc["pb_grid_vs_paper"] < 1e-6        # penaltyblog's FITTED model uses the paper's tau (its grid helper does not)
    assert M._fit_dc_scipy(ms, day + 1, xi=0.0)["source"] == "dc-fit"
    assert M.fit_dc(ms, day + 1, xi=0.0)["source"] == "penaltyblog"


def test_low_cells_follow_dixon_coles_1997():
    lh, la, rho = 1.7, 0.9, -0.1
    c = M._low_cells(lh, la, rho)
    base = math.exp(-lh - la)
    assert c[1] == pytest.approx(base * la * (1 + lh * rho))      # 0-1 cell gets 1 + lambda_home x rho
    assert c[2] == pytest.approx(base * lh * (1 + la * rho))      # 1-0 cell gets 1 + lambda_away x rho


def test_fit_rho_recovers_dixon_coles_rho_at_known_lambdas():
    rng = np.random.default_rng(2)
    rows = []
    for _ in range(20000):
        lh, la = rng.uniform(0.8, 2.0), rng.uniform(0.6, 1.6)
        G = GR.dc_grid(lh, la, -0.12, 10)
        k = rng.choice(G.size, p=(G / G.sum()).ravel())
        rows.append((k // 11, k % 11, lh, la))
    rho, n = M.fit_rho(rows)
    assert n == 20000 and rho == pytest.approx(-0.12, abs=0.03)
    assert M.fit_rho([]) == (0.0, 0)


def test_half_share_shrinks_toward_prior_and_follows_data():
    assert M.fit_half_share([]) == pytest.approx(0.45)
    assert M.fit_half_share([(4, 10)] * 1000) == pytest.approx(0.40, abs=0.01)


def test_count_models():
    assert M.shrunk_rate(None, 0, 5.0) == 5.0
    assert M.shrunk_rate(8.0, 5, 4.0, k=5) == pytest.approx(6.0)
    assert M.count_lambda(6.0, 5.0, 5.0) == pytest.approx(6.0)
    assert sum(M.nb_pmf(k, 5.0, 0.2) for k in range(200)) == pytest.approx(1.0, abs=1e-6)
    assert M.nb_pmf(3, 4.0, 0.0) == pytest.approx(math.exp(-4) * 4 ** 3 / 6)
    assert M.nb_over(10.0, 14.5, 0.3) > M.nb_over(10.0, 14.5, 0.0)
    for d in (0.0, 0.1):                                          # closed-form cdf == summed pmf
        assert M.nb_over(10.0, 9.5, d) == pytest.approx(1 - sum(M.nb_pmf(k, 10.0, d) for k in range(10)))
    push = M.nb_pmf(10, 10.0, 0.1)
    assert M.nb_over_nopush(10.0, 10.0, 0.1) == pytest.approx(M.nb_over(10.0, 10.0, 0.1) / (1 - push))


def test_dispersion_detects_overdispersed_counts():
    rng = np.random.default_rng(5)
    counts = rng.negative_binomial(n=5, p=5 / 11, size=4000)      # mean 6.0, var = 6 + 6^2/5
    assert M.fit_dispersion(counts, np.full(4000, 6.0)) == pytest.approx(0.2, abs=0.06)
    assert M.fit_dispersion([1, 2], [1, 2]) == 0.0


def test_count_grid_recovers_mean_and_dispersion_from_line_prices():
    lines = [(L, M.nb_over_nopush(10.4, L, 0.08)) for L in (7.5, 8.5, 9.5, 10.5, 11.5, 12.5)]
    mu, d, rmse = M.fit_count_lines(lines)
    assert mu == pytest.approx(10.4, rel=0.02) and d == pytest.approx(0.08, abs=0.03) and rmse < 1e-3
    two = M.fit_count_lines(lines[2:4])
    assert two[0] == pytest.approx(10.4, rel=0.1) and two[1] == 0.0          # two lines: mean only, Poisson
    assert M.fit_count_lines(lines[:1]) is None


# ------------------------------------------------------------------ 3. capped input corrections

def test_adjust_caps_each_unfitted_input_and_the_total():
    p, moves, capped = M.adjust(0.60, {"weather": 5.0}, {"weather": 2.0})
    assert moves["weather"] == pytest.approx(0.015)
    assert p == pytest.approx(0.615)
    sig = {k: 3.0 for k in ("injuries", "referee", "weather", "h2h", "form")}
    p, moves, capped = M.adjust(0.50, sig, {k: 2.0 for k in sig}, fitted={"form"})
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
    form, noise = rng.normal(size=n), rng.normal(size=n)
    won = rng.random(n) < M._expit(M._logit(p0) + 0.25 * form)
    rows = [(p0[i], bool(won[i]), {"form": form[i], "weather": noise[i]}) for i in range(n)]
    fit = M.fit_weights(rows, inputs=("form", "weather"), l2=50.0, prior={})
    assert fit["weights"]["form"] == pytest.approx(0.25, abs=0.08)
    assert abs(fit["weights"].get("weather", 0.0)) < 0.08
    assert fit["lift"] > 0
    assert M.fit_weights([], prior={})["n"] == 0


def test_d4_priors_are_live_from_day_one_and_capped():
    """Injuries / referee / weather carry a prior weight with no history at all, stay 'prior-only' (clamped to +/-1.5
    pts) while they have < MIN_FIT_ROWS legs, and become fitted once data exists."""
    empty = M.fit_weights([])
    assert empty["weights"] == M.PRIOR_WEIGHTS and set(empty["prior_only"]) == set(M.PRIOR_WEIGHTS)
    rows = [(0.6, i % 2 == 0, {"injuries": 1.0} if i < 10 else {}) for i in range(500)]
    thin = M.fit_weights(rows)
    assert thin["weights"]["injuries"] == M.PRIOR_WEIGHTS["injuries"] and "injuries" not in thin["fitted"]
    p, moves, _ = M.adjust(0.5, {"injuries": 50.0}, thin["weights"], set(thin["fitted"]))
    assert moves["injuries"] == pytest.approx(0.015)
    rng = np.random.default_rng(2)
    s = rng.normal(size=4000)
    won = rng.random(4000) < M._expit(0.4 * s)
    fit = M.fit_weights([(0.5, bool(won[i]), {"injuries": s[i]}) for i in range(4000)], l2=5.0)
    assert "injuries" in fit["fitted"] and fit["weights"]["injuries"] == pytest.approx(0.4, abs=0.1)


def test_nested_weights_use_earlier_days_only():
    rng = np.random.default_rng(3)
    days = {}
    for d in range(4):
        rows = []
        for _ in range(400):
            s = rng.normal()
            rows.append((0.5, bool(rng.random() < M._expit((0.5 if d < 3 else -0.5) * s)), {"form": s}))
        days[f"2026-09-0{d + 1}"] = rows
    nw = M.nested_weights(days, inputs=("form",), prior={})
    assert "2026-09-01" not in nw                                 # nothing earlier to fit on
    assert nw["2026-09-04"]["form"] > 0.3                          # fitted on days 1-3 only: day 4's flip unseen
    assert nw["2026-09-02"] == M.fit_weights(days["2026-09-01"], inputs=("form",), prior={})["weights"]


def test_kill_switch_kills_a_contradicted_prior_and_keeps_a_useful_input():
    """'good' runs on nested (earlier-days-only) weights; 'bad' is a D4-style prior the data contradicts (the truth
    runs the other way): its lift is negative day after day, so the kill switch turns it off."""
    rng = np.random.default_rng(2)
    days = {}
    for d in range(30):
        rows = []
        for _ in range(150):
            p0 = rng.uniform(0.4, 0.7)
            s, b = rng.normal(), rng.normal()
            won = rng.random() < M._expit(M._logit(p0) + 0.3 * s - 0.3 * b)
            rows.append((p0, bool(won), {"good": s, "bad": b}))
        days[f"2026-09-{d + 1:02d}"] = rows
    nw = M.nested_weights(days, inputs=("good",), min_train_days=3, prior={})
    wbd = {d: dict(w, bad=0.3) for d, w in nw.items()}
    lifts = M.input_lifts(days, wbd, inputs=("good", "bad"))
    assert "2026-09-01" not in lifts["good"]                      # no weights fitted before day 1
    status, _ = M.kill_switch(lifts)
    assert status["good"] == "keep" and status["bad"] == "kill"
    thin, _ = M.kill_switch({"x": {"d1": 0.1}})
    assert thin["x"] == "thin"


# ------------------------------------------------------------------ 4. reliability and uncertainty

def test_reliability_cut_is_zero_on_perfectly_calibrated_data():
    rng = np.random.default_rng(9)
    rows = []
    for i in range(40000):
        p = rng.uniform(0.05, 0.97)
        odds = 1.0 / (p * 1.06)
        rows.append(("goals", p, max(odds, 1.01), rng.random() < p, f"e{i // 4}"))
    t = M.build_reliability(rows)
    cuts = []
    for _ in range(3000):
        p = rng.uniform(0.05, 0.97)
        r = M.reliability_cut(t, "goals", p, max(1.0 / (p * 1.06), 1.01))
        cuts.append(p - r["p_cut"])
    cuts = np.array(cuts)
    assert np.mean(cuts > 0) < 0.06 and cuts.mean() < 0.002       # the old bin-edge rule cut about half of these


def test_reliability_cut_removes_the_measured_shortfall():
    rows = [("goals", 0.82, 1.25, i < 284, f"e{i}") for i in range(400)]   # claimed 82%, won 71%
    rows += [("btts", 0.82, 1.25, i < 360, f"b{i}") for i in range(400)]   # won 90%: never raised
    t = M.build_reliability(rows)
    r = M.reliability_cut(t, "goals", 0.84, 1.25)
    assert r["p_cut"] == pytest.approx(0.84 - (0.82 - 0.71)) and r["n"] == 400 and r["source"] == "own"
    assert "won 71% of 400 (claimed 82%)" in r["text"]
    assert M.reliability_cut(t, "btts", 0.84, 1.25)["p_cut"] == pytest.approx(0.84)
    r = M.reliability_cut(t, "corners", 0.84, 1.25)
    assert r["source"] == "borrowed" and "borrowed history" in r["text"]
    assert M.reliability_cut(t, "goals", 0.30, 3.5)["source"] == "none"
    merged = M.merge_reliability([M.build_reliability(rows[:400]), M.build_reliability(rows[400:])])
    assert merged["cells"].keys() == t["cells"].keys()            # day tables add up
    assert all(merged["cells"][k] == pytest.approx(v) for k, v in t["cells"].items())


def test_se_table_measures_between_day_wobble_and_floors_calibrated_cells():
    rng = np.random.default_rng(6)
    rows, flat = [], []
    for d in range(20):
        bias = rng.normal(0, 0.04)                                 # each day's estimates are off by ~4 pts
        for i in range(300):
            p = rng.uniform(0.5, 0.9)
            rows.append(("grid", "goals", 1.5, p, rng.random() < min(0.99, max(0.01, p + bias)), f"d{d}", f"{d}-{i}"))
            flat.append(("grid", "btts", 1.5, p, rng.random() < p, f"d{d}", f"{d}-{i}"))
    t = M.fit_se_table(rows + flat)
    se, where = M.se_for(t, "grid", "goals", 1.5)
    assert where == "own" and se == pytest.approx(0.04, abs=0.015)
    assert M.se_for(t, "grid", "btts", 1.5)[0] < 0.02
    assert M.se_for(t, "sharp", "goals", 1.5) == (M.SE_SHARP, "constant")
    assert M.se_for(None, "grid", "x", 2.0, fit_rmse=0.05)[0] == 0.05


# ------------------------------------------------------------------ 5. selection correction

def test_selection_scaling_grows_with_candidates_searched():
    rows = [(30, 0.80, i % 5 != 0) for i in range(400)]
    rows += [(400, 0.80, i % 3 != 0) for i in range(400)]
    s = M.fit_selection_scaling(rows)
    assert M.selection_k_for(s, 400) > M.selection_k_for(s, 30) >= 0.99
    assert M.selection_k_for(s, 100) == 1.0
    assert M.selection_k_for(None, 5) == 1.0


def test_value_correction_fits_on_the_value_set_and_grows_with_z():
    # z in [0, 0.5): calibrated (claimed 60%, won 60%); z in [1, 1.5): claimed 60%, won 50% -> k = 0.5 / 0.4 = 1.25 raw
    rows = [(0.2, 1.8, 0.60, i % 5 < 3) for i in range(1000)]
    rows += [(1.2, 1.8, 0.60, i % 2 == 0) for i in range(1000)]
    rows += [(-0.5, 1.8, 0.60, False)] * 50                       # z < 0: not a value candidate, ignored
    c = M.fit_value_correction(rows)
    assert c["z"]["0"]["n"] == 1000 and c["z"]["0"]["k_raw"] == pytest.approx(1.0)
    assert c["z"]["2"]["k_raw"] == pytest.approx(1.25)
    assert M.value_k_for(c, 1.2, 1.8) > M.value_k_for(c, 0.2, 1.8)
    assert M.value_k_for(c, -1.0, 1.8) == 1.0 and M.value_k_for(None, 1.2, 1.8) == 1.0
    assert M.value_k_for(c, 1.7, 1.8) == 1.0                      # z bucket with no history: no correction
    assert c["cells"]["2|1"]["claimed"] == pytest.approx(0.60)    # band [1.5, 2.2) is index 1


def test_leg_fields_uses_value_correction_when_given():
    c = M.fit_value_correction([(z, 1.5, 0.75, i % 2 == 0) for i, z in enumerate([0.3, 0.8, 1.3, 1.8, 2.5, 4.0] * 200)])
    plain = M.leg_fields(0.75, "sharp", 1.5, "goals")
    fixed = M.leg_fields(0.75, "sharp", 1.5, "goals", value_corr=c)
    assert fixed["selection_basis"] == "value" and plain["selection_basis"] == "candidates"
    assert fixed["value_z"] == pytest.approx(plain["value_z"]) and fixed["value_z"] > 0
    assert fixed["fair_chance"] < plain["fair_chance"] and fixed["edge"] < plain["edge"]


# ------------------------------------------------------------------ 6. leg assembly

def test_make_line_evidence_summary_skips_overlaps_and_caps_n():
    big, small = M.make_line("last 5", 0.8, 10), M.make_line("h2h", 0.2, 2)
    assert big["weight"] > small["weight"]
    w, n = M.evidence_summary([big, small, M.make_line("venue split", 1.0, 20, overlaps=True)])
    assert n == 12 and 0.5 < w < 0.8                             # the overlapping venue line adds nothing
    assert M.evidence_summary([M.make_line("league base rate", 0.5, 339)])[1] == M.LINE_N_CAP
    assert M.evidence_summary([]) == (None, 0)


def test_leg_fields_assembles_capped_and_cut_leg():
    table = M.build_reliability([("goals", 0.80, 1.25, i < 284, f"e{i}") for i in range(400)])
    f = M.leg_fields(0.80, "grid", 1.25, "goals", signals={"weather": 5.0}, weights={"weather": 2.0}, reliability=table,
                     n_searched=40, fit_rmse=0.02, evidence_lines=[M.make_line("last 5", 0.8, 10)])
    assert f["fair_chance"] == pytest.approx(0.815 - 0.09)        # +1.5 pt input move, then the 9 pt shortfall
    assert f["edge"] == pytest.approx(f["fair_chance"] * 1.25 - 1)
    assert f["reliability"] == {"won": 0.71, "n": 400, "flagged": False,
                                "text": "legs like this won 71% of 400 (claimed 80%)"}
    assert f["input_moves"][0]["input"] == "weather" and f["input_moves"][0]["pts"] == pytest.approx(1.5, abs=0.01)
    assert f["uncertainty"] > 0 and f["evidence_n"] == 10 and f["fair_source"] == "grid"


def test_leg_fields_refuses_unusable_input_and_shrinks_for_many_candidates():
    assert M.leg_fields(None, "grid", 1.5, "goals") is None
    assert M.leg_fields(0.6, "price", 1.5, "goals") is None
    assert M.leg_fields(0.6, "sharp", 0.9, "goals") is None
    scaling = M.fit_selection_scaling([(400, 0.80, i % 3 != 0) for i in range(400)])
    plain = M.leg_fields(0.80, "sharp", 1.3, "goals")
    shrunk = M.leg_fields(0.80, "sharp", 1.3, "goals", scaling=scaling, n_searched=400)
    assert shrunk["fair_chance"] < plain["fair_chance"] and shrunk["selection_k"] > 1
    assert plain["reliability"]["flagged"] is True and plain["input_moves"] == []


# ------------------------------------------------------------------ 0. adapter

def test_family_and_group_adapter_prefers_registry_family():
    assert M.family_of({"mid": "18"}) == "totals" and M.group_of({"mid": "18"}) == "totals"
    assert M.family_of({"mid": "18", "registry_family": "goals_totals"}) == "goals_totals"
    assert M.group_of({"mid": "999999", "registry_family": "shots"}) == "stats"
    assert M.group_of({"key": "16|home|-1"}) == "results"           # Phase 1 base: 'other' family, mid fallback
    assert M.group_of({"mid": "424242"}) == "other"


# ------------------------------------------------------------------ 7. live path

def _mk(mid, name, outs, spec=None):
    return {"id": mid, "name": name, "desc": name, "group": "Main", "specifier": spec,
            "outcomes": [{"id": str(i), "desc": d, "odds": f"{o:.4f}"} for i, (d, o) in enumerate(outs)]}


def _event(home_points=60, away_points=20, rain=0.0, corners=True, eid="sr:match:1"):
    lh, la = 1.7, 1.0
    G = GR.dc_grid(lh, la, 0.0, 10)
    o = lambda ps, m=1.06: [1 / (p * m) for p in ps]                 # noqa: E731
    mk = [_mk("1", "1X2", list(zip(("Home", "Draw", "Away"), o([GR.Ph(G), GR.Px(G), GR.Pa(G)]))))]
    for L in (1.5, 2.5, 3.5):
        ov = GR.total_over(G, L)[0]
        mk.append(_mk("18", "Over/Under", list(zip((f"Over {L:g}", f"Under {L:g}"), o([ov, 1 - ov]))), f"total={L:g}"))
    b = GR.btts_yes(G)
    mk.append(_mk("29", "GG/NG", list(zip(("Yes", "No"), o([b, 1 - b])))))
    if corners:
        for L in (8.5, 9.5, 10.5):
            ov = M.nb_over(10.0, L, 0.05)
            mk.append(_mk("166", "Corners - Over/Under", list(zip((f"Over {L:g}", f"Under {L:g}"), o([ov, 1 - ov]))),
                          f"total={L:g}"))
    st = {"standings": {"home": {"points": home_points, "played": 30, "w": 18, "d": 6, "l": 6},
                        "away": {"points": away_points, "played": 30, "w": 5, "d": 5, "l": 20}},
          "conditions": {"precip_mm": rain, "wind_kmh": 5.0, "temp_c": 15.0},
          "league": {"matches": 200, "goals_ft_avg": 2.7, "corners_avg": 10.0, "goals_p1_avg": 1.2, "goals_p2_avg": 1.5},
          "goals": {"home": {"avg_scored": 1.9, "avg_conceded": 0.9, "n": 30},
                    "away": {"avg_scored": 0.9, "avg_conceded": 1.8, "n": 30}},
          "recentMatchDetails": {"home": [{"venue": "home", "gf": 2, "ga": 0, "htGf": 1, "htGa": 0, "date": f"0{i}/11/26"}
                                          for i in range(1, 6)],
                                 "away": [{"venue": "away", "gf": 0, "ga": 2, "htGf": 0, "htGa": 1, "date": f"0{i}/11/26"}
                                          for i in range(1, 6)]}}
    return {"eventId": eid, "home": "Home FC", "away": "Away FC", "league": "Test League", "leagueId": "sr:t:1",
            "kickoff_utc": "2026-11-20T15:00:00Z", "odds": {"allMarkets": mk}, "stats": st}


def _legs(event):
    from tools import hfpts_pool_v6 as P
    legs, _, _ = P.pool_event_v6(event, None, None, None, push=False)
    return legs


def _by(legs, key):
    hit = [x for x in legs if x["key"] == key]
    assert hit, (key, [x["key"] for x in legs])
    return hit[0]


def test_annotate_legs_contract_on_a_synthetic_fixture():
    ev = _event()
    legs = _legs(ev)
    assert legs
    out = M.annotate_legs(ev, legs, None)
    assert out is legs
    done = [x for x in legs if "fair_chance" in x]
    assert done and all(x["fair_source"] in ("sharp", "grid") for x in done)
    for x in done:
        assert 0 < x["fair_chance"] < 1
        assert x["edge"] == pytest.approx(x["fair_chance"] * x["odds"] - 1)
        assert x["uncertainty"] > 0 and x["n_searched"] == len(done)
        assert set(x["reliability"]) == {"won", "n", "flagged", "text"}
        assert all(set(m) == {"input", "pts"} for m in x["input_moves"])
        assert all({"label", "text", "weight", "n"} <= set(ln) for ln in x["evidence_lines"])
        assert "model_skip_reason" not in x
    for x in legs:
        if "fair_chance" not in x:
            assert "edge" not in x and "uncertainty" not in x and x["model_skip_reason"]
    corner = [x for x in done if x["mid"] == "166"]
    assert corner, "corner O/U lines must be priced from the fixture's corner grid"
    # the grid reproduces a noiseless book: fair chance ~ the margin-free price, so edge ~ -margin
    o25 = _by(legs, [x["key"] for x in legs if x["mid"] == "18" and "2.5" in x["key"] and x["key"].split("|")[1].startswith("O")][0])
    assert o25["fair_chance"] == pytest.approx(o25["p_mkt"], abs=0.02)


def test_annotate_legs_never_raises_and_strips_stale_fields():
    legs = [{"key": "1|1", "mid": "1", "odds": "x", "fair_chance": 0.9, "edge": 3.0}, {"key": None}]
    assert M.annotate_legs({"odds": None}, legs, {"garbage": True}) is legs
    assert all("fair_chance" not in x and "edge" not in x and x["model_skip_reason"] for x in legs)
    assert M.annotate_legs(None, [], None) == []
    bad = [{"key": "1|1"}]
    M.annotate_legs(None, bad, None)
    assert bad[0]["model_skip_reason"].startswith("error")


def test_signals_are_oriented_to_the_selection():
    ev = _event(home_points=70, away_points=15, rain=5.0)
    legs = _legs(ev)
    home, away = _by(legs, "1|1"), _by(legs, "1|2")
    sh, sa = M.signals_for_leg(ev, home), M.signals_for_leg(ev, away)
    assert sh["position"] > 0 > sa["position"]                   # better table position helps Home, hurts Away
    assert sh["streak"] is not None and sh["streak"] > 0          # home won its last 5 at home
    over = [x for x in legs if x["mid"] == "18" and x["key"].split("|")[1].startswith("O")][0]
    under = [x for x in legs if x["mid"] == "18" and x["key"].split("|")[1].startswith("U")][0]
    so, su = M.signals_for_leg(ev, over), M.signals_for_leg(ev, under)
    assert so["weather"] < 0 < su["weather"]                      # heavy rain: fewer goals
    assert sh["injuries"] is None and sh["referee"] is None       # not in the scrape: None, never faked
    assert abs(so["position"]) < abs(sh["position"])


def test_model_file_roundtrip_and_age(tmp_path):
    p = tmp_path / "m.json"
    M.save_model({"version": M.MODEL_VERSION, "as_of": "2026-11-16", "weights": {}}, str(p))
    assert M.load_model(str(p))["as_of"] == "2026-11-16"
    assert M.load_model(str(p), today="2026-11-17") is not None
    assert M.load_model(str(p), today="2026-11-30") is None        # stale
    assert M.load_model(str(p), today="2026-11-15") is None        # fitted after "today": would have seen the future
    assert M.load_model(str(tmp_path / "missing.json")) is None
    p.write_text("{not json", encoding="utf-8")
    assert M.load_model(str(p)) is None


# ------------------------------------------------------------------ 8. walk-forward

def _synthetic_day(rng, d, n_fix=60, legs_per=8, bias=0.0):
    cols = {k: [] for k in ("eid", "mid", "fam", "grp", "odds", "p", "won", "ret", "anchor", "src", "rmse", "ns",
                            "reason", "sig", "evw", "evn")}
    for f in range(n_fix):
        for j in range(legs_per):
            p = rng.uniform(0.3, 0.9)
            s = rng.normal()
            truth = M._expit(M._logit(p) + 0.3 * s) - bias
            won = float(rng.random() < truth)
            odds = 1 / (p * 1.06)
            cols["eid"].append(f"{d}-{f}")
            cols["mid"].append("18")
            cols["fam"].append("totals")
            cols["grp"].append("totals")
            cols["odds"].append(odds)
            cols["p"].append(p)
            cols["won"].append(won)
            cols["ret"].append(odds - 1 if won else -1.0)
            cols["anchor"].append(p)
            cols["src"].append(1)
            cols["rmse"].append(0.0)
            cols["ns"].append(legs_per)
            cols["reason"].append("")
            cols["sig"].append([s if k == "form" else float("nan") for k in M.INPUTS])
            cols["evw"].append(float("nan"))
            cols["evn"].append(0.0)
    day = {"legs": cols, "params": {"devig": {"chosen": {}}, "leagues": {}, "leagues_pooled": {}, "count_disp": {}}}
    day["a"] = M._arrays(day)
    return day


def test_walk_forward_learns_a_real_input_out_of_sample():
    rng = np.random.default_rng(12)
    days = {f"2026-10-{i + 1:02d}": _synthetic_day(rng, i) for i in range(14)}
    model, applied = M.walk(days, window_days=60, log=lambda *_: None)
    assert 0.1 < model["weights"]["totals"]["form"] < 0.4 and "form" in model["fitted"]["totals"]   # ridge: a fixture counts once
    assert model["kill"]["totals"]["form"] == "keep"
    assert set(model) >= {"reliability", "se", "selection", "devig", "leagues", "count_disp", "kill_ci"}
    rep = M.evaluate_walk(applied, days, min_train_days=7)
    assert len(rep["test_days"]) == 7
    assert rep["overall"]["fair"] < rep["overall"]["price"]        # the real signal improves log-loss out of sample
    assert set(rep["value"]) == {"0.5", "1.0", "1.5", "2.0"}
    first = applied["2026-10-01"]
    assert first["n_train"] == 0 and np.allclose(first["p_adj"], days["2026-10-01"]["a"]["anchor"], atol=0.0151)


def test_apply_model_matches_leg_fields():
    rng = np.random.default_rng(13)
    days = {f"2026-10-{i + 1:02d}": _synthetic_day(rng, i, n_fix=30, bias=0.05) for i in range(9)}
    model, _ = M.walk(days, window_days=60, log=lambda *_: None)
    a = _synthetic_day(rng, 99, n_fix=5)["a"]
    ap = M.apply_model(model, a)
    w, fitted = M._group_weights(model, "totals")
    for i in range(len(a["p"])):
        sig = {k: (None if not np.isfinite(a["sig"][i, j]) else a["sig"][i, j]) for j, k in enumerate(M.INPUTS)}
        f = M.leg_fields(a["anchor"][i], "grid", a["odds"][i], "totals", signals=sig, weights=w, fitted=fitted,
                         reliability=model["reliability"], scaling=M._scaling(model), n_searched=int(a["ns"][i]),
                         fit_rmse=0.0, se_table=model["se"], value_corr=model.get("value_sel"))
        assert ap["p_fair"][i] == pytest.approx(f["fair_chance"], abs=1e-9)
        assert ap["unc"][i] == pytest.approx(f["uncertainty"], abs=1e-9)


@pytest.mark.skipif(not os.path.isdir(DATA_V7), reason="archived v7 data not on this machine")
def test_annotate_real_archived_fixtures():
    from tools import backtest_v6 as B
    from tools import hfpts_pool_v6 as P
    files = B._day_files(DATA_V7, "2026-11-14", "2026-11-14")
    if not files:
        pytest.skip("no 2026-11-14 archive")
    pairs = B._day_candidates(*files[0])[:6]
    n = done = 0
    for ev, _ in pairs:
        legs = P.price_event_v6(ev, None, None, None)
        M.annotate_legs(ev, legs, None)
        n += len(legs)
        done += sum("fair_chance" in x for x in legs)
        json.dumps(legs, default=str)                              # report-serialisable
    assert n and done / n > 0.8
