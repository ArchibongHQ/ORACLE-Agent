"""DC-DI correct-score model (plan PR 3c): grid, fit, leakage, pricing by the settlement rule, cs_pick, walk-forward.

Run: python -m pytest tools/test_hfpts_cs_model.py -q -p no:cacheprovider
"""
import math
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
from scipy.stats import binom

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_cs_model as C

I, J = np.meshgrid(np.arange(C.M + 1), np.arange(C.M + 1), indexing="ij")
TRUE = {"c0": 0.05, "c_h": 0.08, "beta": 0.85, "rho": -0.08, "p": 0.07, "theta": [0.5, 0.3, 0.2]}


def _ba(mn, sel, sp=""):
    return {"market_name": mn, "specifier": sp, "selection_desc": sel}


def _synthetic(n, prm, seed=7, start=date(2024, 8, 1), divs=("E0",)):
    """Matches whose scores are drawn from the DC-DI grid of known params on random stats-first rates."""
    rng = np.random.default_rng(seed)
    out = []
    for k in range(n):
        lh_s, la_s = rng.uniform(0.8, 2.2), rng.uniform(0.6, 1.8)
        G, _ = C.grid_for(lh_s, la_s, prm)
        cell = rng.choice(G.size, p=G.ravel())
        out.append({"div": divs[k % len(divs)], "date": (start + timedelta(days=k * 600 // n)).isoformat(),
                    "home": f"H{k % 20}", "away": f"A{k % 20}", "fthg": int(cell // (C.M + 1)),
                    "ftag": int(cell % (C.M + 1)), "played": True, "lam_stats": (lh_s, la_s)})
    return out


def test_grid_sums_to_one_and_is_non_negative():
    for lh, la, rho, p in ((1.4, 1.1, -0.13, 0.0), (3.9, 0.3, -0.3, 0.15), (0.2, 0.2, 0.1, 0.05)):
        G = C.di_grid(lh, la, rho, p, (0.2, 0.5, 0.3))
        assert G.shape == (11, 11) and abs(G.sum() - 1) < 1e-12 and (G >= 0).all()


def test_diagonal_inflation_raises_the_draw_cells():
    base, inf = C.di_grid(1.3, 1.1, -0.1), C.di_grid(1.3, 1.1, -0.1, 0.1, (1 / 3, 1 / 3, 1 / 3))
    for i, j in C.DIAG:
        assert inf[i, j] > base[i, j]
    assert inf[1, 0] < base[1, 0]                      # mass comes from the other cells
    assert np.allclose(C.di_grid(1.3, 1.1, -0.1, 0.0), base)


def test_m0_is_plain_dixon_coles_on_the_stats_rates():
    G, lam = C.grid_for(1.5, 1.2, None)
    assert lam == pytest.approx((1.5, 1.2)) and np.allclose(G, C.di_grid(1.5, 1.2, -0.13))


def test_fit_recovers_known_params_on_synthetic_data():
    ms = _synthetic(8000, TRUE)
    fit = C.fit_league(ms, "2030-01-01", xi=0.0, model="M2")
    assert fit["n"] == 8000
    assert fit["c0"] == pytest.approx(TRUE["c0"], abs=0.07)
    assert fit["c_h"] == pytest.approx(TRUE["c_h"], abs=0.06)
    assert fit["beta"] == pytest.approx(TRUE["beta"], abs=0.1)
    assert fit["rho"] == pytest.approx(TRUE["rho"], abs=0.07)
    assert fit["p"] == pytest.approx(TRUE["p"], abs=0.035)
    assert 0 <= fit["p"] <= C.P_MAX and C.RHO_LO <= fit["rho"] <= C.RHO_HI
    assert sum(fit["theta"]) == pytest.approx(1.0)
    m1 = C.fit_league(ms, "2030-01-01", xi=0.0, model="M1")
    assert m1["p"] == 0.0 and m1["nll"] > fit["nll"]           # inflation is real in this data: M2 fits better


def test_fit_ignores_matches_on_or_after_as_of():
    ms = _synthetic(1200, TRUE)
    cut = ms[600]["date"]
    seen = []

    def lam(m):
        seen.append(m["date"])
        return m["lam_stats"]
    future = [dict(m, fthg=9, ftag=9) for m in ms if m["date"] >= cut]      # absurd results after the cut
    past = [m for m in ms if m["date"] < cut]
    a = C.fit_league(past + future, cut, xi=0.0019, lam_fn=lam)
    assert seen and max(seen) < cut
    b = C.fit_league(past, cut, xi=0.0019)
    assert a["n"] == b["n"] == len(past) and a["nll"] == pytest.approx(b["nll"])


def test_fit_all_shrinks_big_leagues_and_pools_small_ones():
    ms = _synthetic(900, TRUE, divs=("E0", "E0", "SC3"))       # E0 600 matches, SC3 300 -> both >= N0
    small = _synthetic(120, TRUE, seed=3, divs=("N1",))
    fits = C.fit_all(ms + small, "2030-01-01", xi=0.0)
    assert fits["leagues"]["N1"]["M2"]["source"] == "pooled"
    e0 = fits["leagues"]["E0"]["M2"]
    assert e0["source"] == "league+pooled" and e0["w_league"] == pytest.approx(600 / 900, abs=1e-4)
    assert C.params_for(fits, "XX", "M2")["rho"] == fits["pooled"]["M2"]["rho"]
    assert C.params_for(fits, "E0", "M0") == C.M0 and C.params_for(None, "E0", "M2") == C.M0


@pytest.mark.parametrize("ba,mask", [
    (_ba("Over/Under", "Over 2.5", "total=2.5"), lambda: I + J > 2.5),
    (_ba("GG/NG", "Yes"), lambda: (I > 0) & (J > 0)),
    (_ba("1X2", "Home"), lambda: I > J),
    (_ba("Double Chance", "Draw or Away"), lambda: I <= J),
    (_ba("Home O/U", "Under 1.5", "total=1.5"), lambda: I < 1.5),
    (_ba("Correct Score", "1:1"), lambda: (I == 1) & (J == 1)),
    (_ba("Odd/Even", "Odd"), lambda: (I + J) % 2 == 1),
    (_ba("Exact Goals", "2"), lambda: I + J == 2),
    (_ba("Winning Margin", "Home by 2"), lambda: I - J == 2),
    (_ba("Home Team Clean Sheet", "Yes"), lambda: J == 0),
    (_ba("Away Team Win To Nil", "Yes"), lambda: (J > I) & (I == 0)),
])
def test_full_time_prices_match_brute_force_grid_sums(ba, mask):
    G = C.di_grid(1.6, 1.1, -0.1, 0.06, (0.4, 0.4, 0.2))
    (p_win, p_push), why = C.price_goal(G, ba)
    assert why is None and p_push == 0.0
    assert p_win == pytest.approx(float(G[mask()].sum()), abs=1e-12)


def test_push_aware_asian_handicap_and_draw_no_bet():
    G = C.di_grid(1.6, 1.1, -0.1, 0.06, (0.4, 0.4, 0.2))
    (w, q), _ = C.price_goal(G, _ba("Draw No Bet", "Home"))
    assert w == pytest.approx(G[I > J].sum()) and q == pytest.approx(G[I == J].sum())
    (w, q), _ = C.price_goal(G, _ba("Handicap", "Away (-1)", "hcp=1"))
    assert w == pytest.approx(G[J - I > 1].sum()) and q == pytest.approx(G[J - I == 1].sum())
    (w, q), _ = C.price_goal(G, _ba("Handicap", "Home (-0.25)", "hcp=-0.25"))   # quarter: half push on a draw
    assert w == pytest.approx(G[I > J].sum()) and q == pytest.approx(0.5 * G[I == J].sum())


def test_half_markets_use_the_binomial_half_split_of_the_full_time_grid():
    G, s1 = C.di_grid(1.5, 1.2, -0.1, 0.05, (0.5, 0.3, 0.2)), 0.44
    T = C.half_tensor(G, s1)
    assert T.sum() == pytest.approx(1.0)
    over = sum(G[h, a] * binom.pmf(h1, h, s1) * binom.pmf(a1, a, s1)      # exact split, no truncation
               for h in range(11) for a in range(11) for h1 in range(h + 1) for a1 in range(a + 1) if h1 + a1 > 0)
    (w, q), why = C.price_goal(G, _ba("1st Half - Over/Under", "Over 0.5", "total=0.5"), s1)
    assert why is None and q == 0 and w == pytest.approx(over, abs=1e-9)
    (hh, _), _ = C.price_goal(G, _ba("Halftime/Fulltime", "Home/Home"), s1)
    assert 0 < hh < G[I > J].sum()


def test_unpriceable_leg_returns_the_reason():
    pr, why = C.price_goal(C.di_grid(1.2, 1.0, -0.1), _ba("Correct Score", "Other"))
    assert pr is None and "other" in why.lower()


def _book(G, margin, descs=None):
    descs = descs or [f"{i}:{j}" for i in range(5) for j in range(5)]
    ps = [G[int(d[0]), int(d[2])] for d in descs]
    rest = 1 - sum(ps)
    return [{"odds": round(1 / (p * (1 + margin)), 2), "book_as": _ba("Correct Score", d)} for p, d in zip(ps, descs)] + \
        [{"odds": round(1 / (rest * (1 + margin)), 2), "book_as": _ba("Correct Score", "Other")}]


def test_cs_pick_finds_value_in_a_fair_book_and_respects_the_band():
    G = C.di_grid(1.4, 1.1, -0.1, 0.05, (0.4, 0.4, 0.2))
    model = C.di_grid(1.4, 1.1, -0.1, 0.12, (0.2, 0.6, 0.2))        # model sees more 1-1 than the book
    book = _book(G, 0.03)
    pick, why = C.cs_pick(model, book, k=1.0, lo=1.30, hi=15.0)
    assert why is None and pick["book_as"]["selection_desc"] == "1:1" and 1.30 <= pick["odds"] <= 15.0
    assert pick["cs_score"] > 0 and pick["cs_se"] >= C.SE_FLOOR
    pick2, _ = C.cs_pick(model, book, k=1.0, lo=1.30, hi=5.0)      # 1:1 priced above 5.00 -> not allowed
    assert pick2 is None or pick2["odds"] <= 5.0


def test_cs_pick_has_no_value_gate_on_a_high_margin_book_and_skips_disagreements():
    G = C.di_grid(1.4, 1.1, -0.1)
    pick, why = C.cs_pick(G, _book(G, 0.30))                          # owner 21 Nov: no EV gate, still picks
    assert why is None and pick["cs_score"] <= 0 and 1.30 <= pick["odds"] <= 15.0
    far = C.di_grid(3.5, 0.3, -0.1)                                    # model disagrees > x1.5 with every cell
    pick, why = C.cs_pick(far, _book(G, 0.03))
    assert pick is None or abs(math.log(pick["cs_p"] / pick["cs_p_mkt"])) <= C.CS_DISAGREE


def test_score_metrics_are_zero_for_a_certain_correct_grid():
    G = np.zeros((11, 11))
    G[2, 1] = 1.0
    m = C.score_metrics(G, 2, 1)
    assert m["logloss"] == 0 and m["brier121"] == 0 and m["rps_1x2"] == 0 and m["rps_total"] == 0 and m["top_hit"] == 1
    m = C.score_metrics(C.di_grid(1.3, 1.1, -0.1), 0, 0)
    assert 0 < m["rps_1x2"] < 1 and 0 < m["brier121"] < 2 and m["logloss"] > 0


def test_walk_forward_eval_reports_every_model_and_the_promotion_rule():
    strong = {"c0": 0.2, "c_h": 0.15, "beta": 0.7, "rho": -0.05, "p": 0.12, "theta": [0.6, 0.3, 0.1]}
    ms = _synthetic(4000, strong, divs=("E0", "SP1"))
    out = C.walk_forward_eval(ms, xi=0.0019, step_days=120, burn_in_days=360)
    assert out["folds"] >= 2 and set(out["leagues"]) == {"E0", "SP1"}
    for v in out["leagues"].values():
        assert set(v) == {"M0", "M1", "M2"}
        for s in v.values():
            assert s["n"] > 0 and math.isfinite(s["logloss"]) and 0 <= s["rps_1x2"] <= 1 and s["top_ece"] >= 0
            assert set(s["draw_z"]) == {"0-0", "1-1", "2-2"}
        assert "dm_vs_m0" in v["M2"] and v["M2"]["logloss"] < v["M0"]["logloss"]      # data drawn from M2
    assert out["promotion"]["promoted"] is True and out["promotion"]["no_worse_share"] == 1.0
    assert C.promotion({"a": {"M0": {"logloss": 1.0}, "M2": {"logloss": 1.1}},
                        "b": {"M0": {"logloss": 1.0}, "M2": {"logloss": 0.9}}})["promoted"] is False


def _fd_match(div, d, home, away, hg, ag, time="15:00"):
    return {"div": div, "date": d, "time": time, "home": home, "away": away, "fthg": hg, "ftag": ag, "hthg": 0,
            "htag": 0, "played": True, "season": "2526", "hs": 12, "as_": 9, "hst": 5, "ast": 3, "hc": 6, "ac": 4,
            "hf": 10, "af": 12, "hy": 2, "ay": 1, "hr": 0, "ar": 0}


def test_history_rows_use_only_earlier_matches():
    ms = [_fd_match("E0", f"2025-08-{10 + k:02d}", "A", "B" if k % 2 else "C", k, 0) for k in range(8)]
    ms.append(_fd_match("E0", "2025-08-17", "A", "D", 7, 7, time="20:00"))      # same day, later kickoff
    rows = C.history_rows(ms)
    by = {(m["date"], m["away"]): r for m, r in rows}
    assert by[("2025-08-10", "C")]["venue_home"]["n"] == 0                       # first match: no history
    r = by[("2025-08-13", "B")]
    assert r["venue_home"]["n"] == 3 and r["venue_home"]["last10"]["gf"] == pytest.approx(1.0)   # 0,1,2
    late = by[("2025-08-17", "D")]
    assert late["venue_home"]["n"] == 8 and late["venue_home"]["last10"]["gf"] == pytest.approx(3.5)
    assert late["venue_home"]["rest"]["days_since_last"] == pytest.approx(5 / 24, abs=0.01)


def test_history_rows_same_kickoff_matches_do_not_see_each_other():
    ms = [_fd_match("E0", "2024-08-10", h, a, 5 if h == "A" else 1, 5 if h == "A" else 0)
          for h, a in (("A", "B"), ("C", "D"), ("E", "F"), ("G", "H"))]
    avgs = {r["league_avg"]["goals_home"] for _, r in C.history_rows(ms)}
    assert len(avgs) == 1                                   # nobody saw the 5-5 played at the same 15:00 kickoff
    nt = [dict(m, time=None) for m in ms]                   # no kickoff time -> whole day is one group
    assert len({r["league_avg"]["goals_home"] for _, r in C.history_rows(nt)}) == 1


def test_half_tensor_keeps_the_full_time_grid_exactly():
    G = C.di_grid(3.5, 1.0, -0.1)
    t = C.half_tensor(G)
    ft = np.zeros_like(G)
    np.add.at(ft, (C._H_FT, C._A_FT), t)
    assert np.allclose(ft, G, atol=1e-12)


def test_fit_stays_where_the_dixon_coles_cells_are_non_negative():
    d = {"llh": np.log([4.2]), "lla": np.log([0.9]), "x": np.array([0.0]), "y": np.array([1.0]),
         "gx": np.zeros(1), "gy": np.zeros(1), "w": np.ones(1), "wsum": 1.0, "n": 1,
         "00": np.zeros(1), "01": np.ones(1), "10": np.zeros(1), "11": np.zeros(1), "22": np.zeros(1)}
    th_bad = np.array([0.0, 0.0, 1.0, -10.0])               # rho ~ -0.3: 1 + 4.2 * rho < 0
    th_ok = np.array([0.0, 0.0, 1.0, 2.0])
    assert C._nll(th_bad, d, "M1") > C._nll(th_ok, d, "M1") + 100


def test_stats_lambdas_shrink_blend_and_rest_cap():
    blk = lambda gf, ga, n, xs="none", rest=None: {"n": n, "rest": rest or {}, "last10": {
        "gf": gf, "gf_n": n, "ga": ga, "ga_n": n, "xg_for": 3.0, "xg_against": 3.0, "xg_src": xs}}
    avg = dict(C.LEAGUE_DEFAULTS)
    lh, _, _ = C.stats_lambdas({"venue_home": blk(2.0, 1.0, 10), "venue_away": blk(1.0, 2.0, 10)}, avg)
    att = (10 * 2.0 + 6 * 1.45) / 16
    dfn = (10 * 2.0 + 6 * 1.45) / 16
    assert lh == pytest.approx(att * dfn / 1.45)
    lh_x, _, _ = C.stats_lambdas({"venue_home": blk(2.0, 1.0, 10, "real"), "venue_away": blk(1.0, 2.0, 10, "real")}, avg)
    assert lh_x > lh                                                             # xG 3.0 blended in 50/50
    assert C.rest_factor({"days_since_last": 1, "matches_prev_14d": 6}) == pytest.approx(0.95)
    assert C.rest_factor({"days_since_last": 30}) == pytest.approx(1.03)
    assert C.stats_lambdas({"venue_home": {"last10": {}}, "venue_away": blk(1, 1, 5)}, avg) is None


def test_cli_without_data_exits_zero_with_a_message(tmp_path, capsys):
    assert C.main(["eval", "--data-root", str(tmp_path), "--out", str(tmp_path / "e.json")]) == 0
    assert C.main(["fit", "--data-root", str(tmp_path), "--as-of", "2026-11-21", "--out", str(tmp_path / "f.json")]) == 0
    assert "no football-data history" in capsys.readouterr().out
    assert not (tmp_path / "e.json").exists() and C.load_params(tmp_path / "f.json") is None


def test_cli_fit_writes_a_loadable_params_file(tmp_path):
    import gzip
    import json
    rng = np.random.default_rng(1)
    teams = [f"T{i}" for i in range(10)]
    ms, d = [], date(2024, 8, 1)
    for k in range(700):
        h, a = rng.choice(10, 2, replace=False)
        ms.append(_fd_match("E0", (d + timedelta(days=k // 3)).isoformat(), teams[h], teams[a],
                            int(rng.poisson(1.5)), int(rng.poisson(1.1)), time=f"{12 + k % 3 * 3}:00"))
    root = tmp_path / "football_data_uk"
    root.mkdir()
    with gzip.open(root / "matches.jsonl.gz", "wt", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(m) for m in ms))
    out = tmp_path / "cs.json"
    assert C.main(["fit", "--data-root", str(tmp_path), "--as-of", "2025-06-01", "--out", str(out)]) == 0
    p = C.load_params(out)
    e0 = p["leagues"]["E0"]
    assert {"M1", "M2", "avg", "h1_share", "ref"} <= set(e0) and p["count_disp"]
    assert C.league_avg(p, "E0")["corners"] != C.LEAGUE_DEFAULTS["corners"]
    assert all(r == sorted(r) for r in e0["ref"].values())
