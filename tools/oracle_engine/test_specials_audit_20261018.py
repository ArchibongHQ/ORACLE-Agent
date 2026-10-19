"""2026-10-18 audit: shadow pricing / count-market fixes (all SHADOW markets).

5. real SportyBet book names accepted as aliases (Both Halves Over/Under X.5,
   2nd Half - Total, Home/Away Team Win To Nil);
6. tth_o25 / tta_o25 built once per fixture;
7. full-time corner extras need the same green-group bar as the corner Overs;
8. a league corners_avg <= 0 is never a shrink target (engine == verifier);
9. 1H cards referee blend uses the full-match rate / 4 (engine == verifier).
"""
from __future__ import annotations

import collections

import pytest

from tools.oracle_engine import corners_slip as CS
from tools.oracle_engine import count_slip as C
from tools.oracle_engine import market_scorer as MS
from tools.oracle_engine import specials as SP
from tools.oracle_verify import slips20 as s20
from tools.oracle_verify import specials as VS
from tools.oracle_verify.data import load_params

_ROWS = {t[0]: t for t in MS._WS9_SHADOW_ROWS}


def _row(mid):
    mid_, cat, side, cls, src, fn, gb = _ROWS[mid]
    return dict(id=mid_, cat=cat, side=side, cls=cls, src=src, fn=fn, gb=None, restricted=False)


def _yn(name, spec, yes, no):
    return dict(name=name, specifier=spec, outcomes=[dict(desc="Yes", odds=yes), dict(desc="No", odds=no)])


# ── 5. real feed names (as in the live sidecar: name, not desc) ─────────────
def test_shadow_rows_price_on_the_real_feed_names():
    ev = dict(odds=dict(allMarkets=[
        _yn("Both Halves Over X.5", "total=1.5", "6.10", "1.13"),
        _yn("Both Halves Under X.5", "total=1.5", "2.40", "1.55"),
        dict(name="2nd Half - Total", specifier="total=1.5",
             outcomes=[dict(desc="Over 1.5", odds="2.30"), dict(desc="Under 1.5", odds="1.60")]),
        _yn("Home Team Win To Nil", None, "3.75", "1.28"),
        _yn("Away Team Win To Nil", None, "5.50", "1.12"),
    ]))
    am = MS.market_book(ev)
    want = {"bh_o15": ("Both Halves Over X.5", 6.10), "bh_u15": ("Both Halves Under X.5", 2.40),
            "ou_2h_o15": ("2nd Half - Total", 2.30), "ou_2h_u15": ("2nd Half - Total", 1.60),
            "wtn_h": ("Home Team Win To Nil", 3.75), "wtn_a": ("Away Team Win To Nil", 5.50)}
    for mid, (name, odds) in want.items():
        pr = MS.price_row(am, _row(mid), "shin")
        assert pr is not None, mid
        assert pr["odds"] == pytest.approx(odds) and pr["book_as"]["market_name"] == name


def test_old_engine_names_still_price():
    ev = dict(odds=dict(allMarkets=[_yn("Both Halves Over 1.5", "total=1.5", "6.0", "1.1"),
                                    _yn("Home Team to Win to Nil", None, "3.5", "1.3")]))
    am = MS.market_book(ev)
    assert MS.price_row(am, _row("bh_o15"), "shin")["book_as"]["market_name"] == "Both Halves Over 1.5"
    assert MS.price_row(am, _row("wtn_h"), "shin")["book_as"]["market_name"] == "Home Team to Win to Nil"


# ── 6. every (event, market) id once ────────────────────────────────────────
def test_each_market_id_appears_once_per_fixture(monkeypatch):
    monkeypatch.setitem(MS.METHOD_PARAMS, "seven", True)
    ids = [r["id"] for r in MS.universe({"odds": {}}, reference=False)]
    dup = [k for k, v in collections.Counter(ids).items() if v > 1]
    assert dup == []
    assert "tth_o25" not in _ROWS and "tta_o25" not in _ROWS


# ── 7. FT corner extras: same green-group bar as the Overs ──────────────────
def _cand(mid, groups):
    return dict(market_id=mid, groups=groups, green_groups=[g for g, v in groups.items() if v == "green"],
                opposing_groups=[], g=0.10)


def test_ft_corner_extras_need_min_green_groups():
    one = {"SeasonTable": "green"}
    assert C._why_not(_cand("cor_t_u85", one)) == "c"
    assert C._why_not(_cand("cor_hcp_m05", one)) == "c"
    assert C._why_not(_cand("cor_1x2_h", one)) == "c"
    assert C._why_not(_cand("cor_t_u85", {"Recent5": "green", "SeasonTable": "green"})) is None
    # 1H extras carry a single group: the scaled bar stays (documented reason)
    assert C._why_not(_cand("cor_1h_t_u45", {"Recent5": "green"})) is None


# ── 8. league corners_avg == 0 is missing, not a target ─────────────────────
def _cev(league_avg):
    st = dict(recentCorners=dict(home=6.0, away=5.0), recentCornersAgainst=dict(home=5.0, away=6.0),
              recentGoals=dict(home=dict(n=5), away=dict(n=5)),
              possessionValue=dict(home=dict(corners_avg=6.0), away=dict(corners_avg=6.0)),
              standings=dict(home=dict(played=2), away=dict(played=2)),
              league=dict(corners_avg=league_avg))
    return dict(eventId="sr:match:1", stats=st, odds=dict(allMarkets=[]))


@pytest.mark.parametrize("lg", [0, 0.0, -1.0])
def test_zero_league_corner_average_falls_back_to_corner_mu(lg):
    eng = CS.corner_groups(_cev(lg))["SeasonTable"]
    ref = CS.corner_groups(_cev(None))["SeasonTable"]          # CORNER_MU / 2 = 4.75 target
    assert eng["lh"] == pytest.approx(ref["lh"]) and eng["lh"] > 4.0
    ver = s20.corner_groups(_cev(lg), load_params())["SeasonTable"]
    assert ver["lh"] == pytest.approx(eng["lh"], abs=1e-12) and ver["la"] == pytest.approx(eng["la"], abs=1e-12)


def test_positive_league_corner_average_is_still_used():
    eng = CS.corner_groups(_cev(8.0))["SeasonTable"]
    ver = s20.corner_groups(_cev(8.0), load_params())["SeasonTable"]
    assert eng["lh"] < CS.corner_groups(_cev(None))["SeasonTable"]["lh"]   # 4.0 target < 4.75
    assert ver["lh"] == pytest.approx(eng["lh"], abs=1e-12)


# ── 9. 1H cards referee blend: full-match rate / 4 ──────────────────────────
def test_cards_1h_referee_blend_uses_quarter_of_match_rate():
    base = SP.count_lambda(1.0, 1.0, 1.0, 10)
    got = SP.cards_lambda(1.0, 1.0, 1.0, 10, referee_rate=4.0, referee_n=10, half=True)
    assert got == pytest.approx(0.65 * base + 0.35 * 1.0, abs=1e-12)          # 4.0 / 4
    ft = SP.cards_lambda(1.0, 1.0, 1.0, 10, referee_rate=4.0, referee_n=10)
    assert ft == pytest.approx(0.65 * base + 0.35 * 2.0, abs=1e-12)           # FT unchanged: / 2
    assert VS.cards_lambda(None, 1.0, 1.0, 1.0, 10, referee_rate=4.0, referee_n=10, half=True) == \
        pytest.approx(got, abs=1e-12)
