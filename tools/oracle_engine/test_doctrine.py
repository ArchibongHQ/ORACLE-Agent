"""P2 tests: BTB-doctrine layer port (packages/engine/test/doctrineLayer.test.ts)
plus the direction-tagged signals + the single ``doctrine`` block vote."""
from __future__ import annotations

import pytest

from . import doctrine as D
from .evidence import btts_claim, goals_claim, result_claim


# --- ported TS tests ------------------------------------------------------------------
class TestCompetition:  # §7
    def test_league_high(self):
        c = D.classify_competition("Premier League")
        assert (c["type"], c["reliability"], c["reliabilityCoeff"]) == ("LEAGUE", "high", 1)

    def test_reserve_youth_very_low(self):
        c = D.classify_competition("Regionalliga North II Reserve")
        assert c["type"] in ("RESERVE", "YOUTH")
        assert c["reliabilityCoeff"] == 0.4

    def test_cup_moderate_with_note(self):
        c = D.classify_competition("UEFA Champions League")
        assert c["type"] == "CONTINENTAL_CUP" and c["reliability"] == "moderate"
        assert c["strategicVarianceNote"] is not None

    def test_knockout_not_auto_low_scoring(self):
        c = D.classify_competition("UEFA Champions League")
        assert c["type"] == "CONTINENTAL_CUP"
        assert "low-scor" not in (c["strategicVarianceNote"] or "").lower()

    @pytest.mark.parametrize("league,typ", [
        ("FIFA World Cup", "INTERNATIONAL"), ("Supercopa de Espana", "SUPER_CUP"),
        ("Premier League Playoff", "PLAYOFF"), ("FA Cup", "DOMESTIC_CUP"),
        ("Women Super League", "WOMEN"), ("Club Friendly", "FRIENDLY"),
        ("U19 League", "RESERVE"), ("Junior Academy League", "YOUTH"), ("", "LEAGUE"), (None, "LEAGUE"),
    ])
    def test_precedence(self, league, typ):
        assert D.classify_competition(league)["type"] == typ


class TestResidual:  # §5
    def test_flags_persistent_residual(self):
        fx = {"league": "L", "stats": {"form": {
            "home": {"last5": "W3-1 W2-0 W4-2 W3-1 W2-1"},   # ~2.8 gf vs lH=1.5
            "away": {"last5": "L0-2 L0-1 L1-3 L0-2 L1-2"}}}}  # ~0.4 gf vs lA=1.5
        r = D.compute_residual(D.fixture_view(fx), 1.5, 1.5)
        assert r["persistent"] is True
        assert r["residualHome"] == pytest.approx(2.8 - 1.5)  # goals FOR only (TS :174 fix)

    def test_no_residual_without_form(self):
        r = D.compute_residual(D.fixture_view({"league": "L"}), 1.5, 1.5)
        assert r["residualHome"] is None and r["residualAway"] is None
        assert r["persistent"] is False

    def test_letters_only_last5_falls_back_to_recent_rows(self):
        ev = {"stats": {"form": {"home": {"last5": "WWDWW"}},
                        "recentMatchDetails": {"home": [{"gf": 3, "ga": 0}] * 4}}}
        assert D.compute_residual(ev, 1.5, 1.5)["residualHome"] == pytest.approx(1.5)


class TestForecastability:  # §8
    def test_rich_beats_poor(self):
        rich = D.forecastability_score({
            "league": "Premier League", "nHome": 12, "nAway": 12,
            "stats": {"xg": {"home": {"xgf": 1.8}, "away": {"xgf": 1.2}},
                      "lineups": {"home": {}, "away": {}}},
            "odds": {"allMarkets": [None] * 600}})
        poor = D.forecastability_score({"league": "Reserve League", "nHome": 1, "nAway": 1,
                                        "odds": {"allMarkets": []}})
        assert rich["score"] > poor["score"]

    def test_weak_rich_league_beats_elite_poor(self):
        weak_rich = D.forecastability_score({
            "league": "1st Division", "nHome": 12, "nAway": 12,
            "stats": {"xg": {"home": {"xgf": 1.6}, "away": {"xgf": 1.4}},
                      "lineups": {"home": {}, "away": {}}},
            "odds": {"allMarkets": [None] * 800}})
        elite_poor = D.forecastability_score({"league": "Premier League", "nHome": 1, "nAway": 1,
                                              "odds": {"allMarkets": []}})
        assert weak_rich["score"] > elite_poor["score"]

    def test_proxy_xg_earns_no_coverage(self):  # TS isRealXgSide / review R5
        base = {"nHome": 12, "nAway": 12, "odds": {"allMarkets": []}}
        real = D.forecastability_score({**base, "stats": {"xg": {
            "home": {"xgf": 1.5, "src": "understat"}, "away": {"xgf": 1.1}}}})
        proxy = D.forecastability_score({**base, "stats": {"xg": {
            "home": {"xgf": 1.5, "src": "gismo-proxy-ols"}, "away": {"xgf": 1.1}}}})
        assert real["components"]["dataCoverage"] - proxy["components"]["dataCoverage"] == pytest.approx(0.35)

    def test_market_count_fallback_and_rest_days(self):
        v = D.forecastability_score({"marketCount": 400, "stats": {"congestion": {"home": {"rest_days": 2}}}})
        assert v["components"]["liquidity"] == 1.0
        assert v["components"]["squadVolatility"] == 0.3


class TestDispersionDisagreement:  # §11/§12
    def test_low_disagreement(self):
        d = D.model_disagreement([0.5, 0.5, 0.5])
        assert d["sd"] == 0 and d["memberCount"] == 3

    def test_high_disagreement(self):
        assert D.model_disagreement([0.2, 0.6, 0.7])["sd"] > 0.1

    def test_dispersion_zero_under_two(self):
        d = D.market_dispersion([0.5])
        assert d["n"] == 1 and d["sd"] == 0

    def test_non_finite_and_nonpositive_dropped(self):
        assert D.market_dispersion([0.5, float("inf"), -1, 0, None])["n"] == 1
        assert D.model_disagreement([None, 1.2])["memberCount"] == 1


# --- signals / votes ---------------------------------------------------------------------
def _ev(**kw) -> dict:
    ev = {"league": "Ligue 2", "home": "A", "away": "B", "marketCount": 300,
          "odds": {"home": 1.5, "draw": 4.2, "away": 6.5},
          "stats": {"standings": {"home": {"played": 10}, "away": {"played": 10}},
                    "form": {"home": {"last5": "W3-0 W2-0 W3-1 W2-0 W3-0"},
                             "away": {"last5": "L0-2 L0-1 L0-2 D0-0 L1-3"}}}}
    ev.update(kw)
    return ev


class TestSignals:
    def test_five_signals_shape_and_order(self):
        s = D.doctrine_signals(_ev(), result_claim("home"), 1.5, 1.2, 1.4)
        assert [x["id"] for x in s] == ["competition", "forecastability", "residual",
                                        "disagreement", "dispersion"]
        for x in s:
            assert {"id", "dir", "supports", "observed"} <= set(x)
            assert x["supports"] in (True, False, None)

    def test_residual_direction_result(self):
        # home gf 2.2 vs lam 1.5 (+0.7); away gf 0.4 vs lam 1.5 (-1.1)
        assert D.signal_residual(_ev(), result_claim("home"), 1.5, 1.5)["supports"] is True
        assert D.signal_residual(_ev(), result_claim("away"), 1.5, 1.5)["supports"] is False

    def test_not_lose_needs_stronger_opposite(self):
        # adv for away = -1.8 (>= 1.5*0.6=0.9 magnitude) -> still contradicted;
        # shrink the gap to 0.7: win claim contradicted, not_lose is not.
        ev = _ev()
        ev["stats"]["form"] = {"home": {"last5": "W2-0"}, "away": {"last5": "W1-0"}}
        # rh = 2-1.5 = +0.5 ... use lam to craft rh=+0.7, ra=0.0 -> adv(away) = -0.7
        win = D.signal_residual(ev, result_claim("away", "win"), 1.3, 1.0)
        nl = D.signal_residual(ev, result_claim("away", "not_lose"), 1.3, 1.0)
        assert win["supports"] is False and nl["supports"] is None

    def test_residual_goals_direction(self):
        ev = _ev()
        ev["stats"]["form"] = {"home": {"last5": "W3-0 W3-0"}, "away": {"last5": "W2-0 W2-0"}}
        # rh=+1.5, ra=+0.5 -> total +2.0
        assert D.signal_residual(ev, goals_claim("over", 2.5), 1.5, 1.5)["supports"] is True
        assert D.signal_residual(ev, goals_claim("under", 2.5), 1.5, 1.5)["supports"] is False

    def test_residual_btts_direction(self):
        ev = _ev()
        ev["stats"]["form"] = {"home": {"last5": "W2-1"}, "away": {"last5": "W2-1"}}
        assert D.signal_residual(ev, btts_claim("yes"), 1.0, 1.0)["supports"] is True
        assert D.signal_residual(ev, btts_claim("no"), 1.0, 1.0)["supports"] is False

    def test_residual_neutral_without_lambda_or_form(self):
        s = D.signal_residual(_ev(), result_claim("home"))
        assert s["supports"] is None and s["observed"] is None
        s = D.signal_residual({"league": "L"}, result_claim("home"), 1.5, 1.5)
        assert s["supports"] is None

    def test_residual_draw_neutral(self):
        assert D.signal_residual(_ev(), result_claim("draw"), 1.5, 1.5)["supports"] is None

    def test_non_directional_signals_are_neutral(self):
        s = D.doctrine_signals(_ev(), result_claim("home"), 1.5, 1.5, 1.5)
        assert [x["supports"] for x in s if x["id"] != "residual"] == [None] * 4

    def test_cautions_fire(self):
        v = D.doctrine_votes(_ev(league="Regionalliga II Reserve"), result_claim("home"),
                             1.5, 1.5, 2.0)
        assert "competition" in v["cautions"]       # coeff 0.4 < 0.8
        assert "disagreement" in v["cautions"]      # SD 0.25 > 0.12
        assert "dispersion" in v["cautions"]        # 1x2 implied lopsided, SD > 0.05


class TestVotes:
    def test_block_vote_is_one_per_block(self):
        v = D.doctrine_votes(_ev(), result_claim("home"), 1.5, 1.5)
        assert (v["c"], v["x"], v["vote"]) == (1, 0, 1)
        v = D.doctrine_votes(_ev(), result_claim("away"), 1.5, 1.5)
        assert (v["c"], v["x"], v["vote"]) == (0, 1, -1)

    def test_no_lambda_no_vote(self):
        v = D.doctrine_votes(_ev(), result_claim("home"))
        assert (v["c"], v["x"]) == (0, 0)

    def test_cautions_vote_opt_in(self):
        ev = _ev(league="Regionalliga II Reserve")
        assert D.doctrine_votes(ev, goals_claim("over", 2.5))["x"] == 0
        v = D.doctrine_votes(ev, goals_claim("over", 2.5), cautions_vote=True)
        assert v["x"] == 1 and v["n_false"] >= 1

    def test_consensus_adj_matches_ts_formula(self):
        ev = _ev()
        fsp = D.forecastability_score(ev)["score"]
        v = D.doctrine_votes(ev, result_claim("home"), 1.5, 1.5)
        assert v["consensus_adj"] == pytest.approx((1.0 - 0.8) * 1.5 + fsp * 0.6)

    def test_bad_claim_raises(self):
        with pytest.raises(ValueError):
            D.doctrine_votes(_ev(), {"kind": "corners"})

    def test_empty_ev_is_safe(self):
        v = D.doctrine_votes({}, result_claim("home"), 1.5, 1.5)
        assert (v["c"], v["x"]) == (0, 0) and len(v["signals"]) == 5

    def test_accepts_flat_1x2_and_nested(self):
        a = D.signal_dispersion(_ev())
        b = D.signal_dispersion(_ev(odds={"1x2": {"home": 1.5, "draw": 4.2, "away": 6.5}}))
        assert a["value"] == b["value"] > 0.05
