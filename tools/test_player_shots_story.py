"""PLAYER_SHOTS story (stats-v1): per-player Poisson pricing, unknown player / minutes = unpriced with a reason, story
scored when rates are present, hold still applies outside stats-v1. No network, no files written.

Run: python -m pytest tools/test_player_shots_story.py -q -p no:cacheprovider
"""
import gzip
import json
import sys
from pathlib import Path

import pytest
from scipy.stats import poisson

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import fetch_player_rates as FR
from tools import hfpts_pool_v6 as P
from tools import hfpts_stats_story as S
from tools import market_registry as R
from tools import player_shots_model as M
from tools.test_hfpts_stats_story import CONTRACT, row

SNAP = Path(__file__).resolve().parent / "testdata" / "v6_engine_2026-11-12.json.gz"


def rec(name, side, shots=3.0, sot=1.2, minutes=2700, matches=30):
    return {"name": name, "team": "x", "side": side, "shots_p90": shots, "sot_p90": sot, "minutes": minutes,
            "matches": matches}


def pctx(players, opp=1.0, **kw):
    f = {"shots": opp, "sot": opp}
    return dict({"players": players, "home": "Turkiye", "away": "Belgium", "opp": {"home": f, "away": f},
                 "lineup": {}, "out": {"home": [], "away": [], "": []}}, **kw)


def book(mid, desc):
    return {"market_name": R.PLAYER_SHOTS[mid][0], "specifier": "variant=pre:playerprops:1:2", "selection_desc": desc}


def price(mid, desc, ctx):
    return S.price_leg({"book_as": book(mid, desc)}, {"player": ctx})


@pytest.fixture(scope="module")
def event():
    with gzip.open(SNAP, "rt", encoding="utf-8") as f:
        return next(e for e in json.load(f)["events"] if e["home"] == "Turkiye")


# ------------------------------------------------------------------ pricing
@pytest.mark.parametrize("n", [1, 2, 3, 5])
def test_shots_match_closed_form_poisson(n):
    ctx = pctx([rec("Kevin De Bruyne", "away", shots=3.0, minutes=2700, matches=30)])
    (w, q), why = price("776", f"De Bruyne, Kevin (Belgium) {n}+", ctx)
    assert why is None and q == 0.0                       # an N+ line can never push
    assert w == pytest.approx(poisson.sf(n - 1, 3.0), abs=1e-9)


def test_sot_uses_the_sot_rate_and_scales_with_minutes_and_opponent():
    ctx = pctx([rec("Kevin De Bruyne", "away", sot=1.5, minutes=2025, matches=30)], opp=1.2)   # 67.5 min per match
    (w, _), _ = price("777", "De Bruyne, Kevin (Belgium) 1+", ctx)
    assert w == pytest.approx(poisson.sf(0, 1.5 * 67.5 / 90 * 1.2), abs=1e-9)


def test_light_shrink_toward_the_team_mean():
    ps = [rec("Kevin De Bruyne", "away", shots=4.0, minutes=900, matches=30)] + \
         [rec(f"Mate {c}", "away", shots=2.0) for c in "abc"]
    (w, _), _ = price("776", "De Bruyne, Kevin (Belgium) 2+", pctx(ps))
    mean_team = (4.0 + 3 * 2.0) / 4
    rate = (4.0 * 10 + mean_team * M.SHRINK_NINETIES) / (10 + M.SHRINK_NINETIES)
    assert w == pytest.approx(poisson.sf(1, rate * 30 / 90), abs=1e-9)


@pytest.mark.parametrize("ctx,frag", [
    (pctx([rec("Hans Vanaken", "away")]), "unknown player"),
    (pctx([rec("Kevin De Bruyne", "away", minutes=None)]), "unknown expected minutes"),
    (pctx([rec("Kevin De Bruyne", "away", minutes=100, matches=30)]), "too few minutes"),
    (pctx([rec("Kevin De Bruyne", "away", shots=None)]), "no shots per 90"),
    (pctx([]), "no per-player rates"),
    (pctx([rec("Kevin De Bruyne", "away")], out={"home": [], "away": ["Kevin De Bruyne"], "": []}), "ruled out"),
    (pctx([rec("Kevin De Bruyne", "away")], lineup={"away": [f"P{i}" for i in range(11)]}), "not in the announced squad"),
])
def test_unknown_player_or_minutes_is_unpriced_with_a_reason(ctx, frag):
    pr, why = price("776", "De Bruyne, Kevin (Belgium) 2+", ctx)
    assert pr is None and frag in why


def test_ambiguous_name_is_unpriced():
    ps = [rec("Kevin De Bruyne", "away"), rec("Kenny De Bruyne", "away")]
    pr, why = price("776", "De Bruyne (Belgium) 2+", pctx(ps))
    assert pr is None and "ambiguous" in why


def test_name_forms_match():
    for n in ("De Bruyne, Kevin", "Kevin De Bruyne", "K. De Bruyne"):
        assert M.match_player(n, "away", [rec("Kevin De Bruyne", "away")])[0]


# ------------------------------------------------------------------ pool: hold only lifted for stats-v1
def test_registry_hold_applies_outside_stats_v1(event):
    mids = lambda sels: {str(s["mid"]) for s in sels}
    assert not mids(P.registry_sels_v6(event, set())) & {"776", "777"}
    assert mids(P.registry_sels_v6(event, set(), stats_story=True)) >= {"776", "777"}
    assert R.classify("776", "Player shots")["hold"]
    assert R.classify("776", "Player shots", stats_story=True)["hold"] is None
    assert R.classify("800231", "Player SOT outside box", stats_story=True)["family"] == "player_prop"   # logged only


# ------------------------------------------------------------------ story scoring on a real event
def _legs(event):
    sels = P.registry_sels_v6(event, set(), stats_story=True)
    return P.price_event_v6(event, sels=sels, routing=False)


def test_story_scored_when_rates_present_and_unscored_with_reason_otherwise(event):
    legs = _legs(event)
    assert any(S.story_of(l)[0] == "PLAYER_SHOTS" for l in legs)
    rates = {"players": [rec("Kevin De Bruyne", "away", shots=3.2), rec("Hakan Calhanoglu", "home", shots=2.6),
                         rec("Leandro Trossard", "away", shots=2.4)], "reason": "cache"}
    cfg = {"slips": {"stats": CONTRACT["slips"]["stats"]}}
    res = S.analyse_fixture(event, legs, row(player_rates=rates), cfg)
    assert "PLAYER_SHOTS" in res["story_scores"] and "PLAYER_SHOTS" not in res["story_unscored"]
    priced = [l for l in res["legs"] if l["story"] == "PLAYER_SHOTS" and l.get("p_stats") is not None]
    assert priced and all(l["p_stats_push"] == 0 for l in priced)
    names = {M.parse_outcome(l["book_as"]["selection_desc"])[0] for l in priced}
    assert all("Bruyne" in n or "Calhanoglu" in n or "Çalhanoğlu" in n or "Trossard" in n for n in names)
    skipped = [l for l in res["legs"] if l["story"] == "PLAYER_SHOTS" and l.get("p_stats") is None]
    assert skipped and all(l["stats_skip_reason"] for l in skipped)
    assert all(l.get("p_fair") is None for l in priced)                  # a ladder has no de-vigged partner
    none = S.analyse_fixture(event, legs, row(player_rates={"players": [], "reason": "no cached rates"}), cfg)
    assert "PLAYER_SHOTS" not in none["story_scores"] and none["story_unscored"]["PLAYER_SHOTS"] == "no cached rates"


def test_contract_has_player_shots_weights():
    w = CONTRACT["slips"]["stats"]["story_weights"]["PLAYER_SHOTS"]
    assert set(w) == {"top_shots", "minutes", "opp_conceded"}


# ------------------------------------------------------------------ fetcher parsing, cache and env switch
ANSWER = """Here you go
| Player | Team | Shots/90 | SoT/90 | Minutes | Matches |
Kevin De Bruyne | Belgium | 3.1 | 1.2 | 2400 | 28
**Hakan Calhanoglu | Turkiye | 2.5 | 0.9 | 2500 | 30**
Bad Row | Belgium | 2.0 | 3.0 | 2000 | 30
No Minutes | Belgium | 2.0 | 1.0 | - | 30
"""


def test_parse_answer_keeps_sane_rows_and_sets_side():
    ps = FR.parse_answer(ANSWER, "Turkiye", "Belgium")
    assert [(p["name"], p["side"]) for p in ps] == [("Kevin De Bruyne", "away"), ("Hakan Calhanoglu", "home")]


def test_fetch_is_cache_only_by_default_and_fail_open(tmp_path, monkeypatch):
    monkeypatch.delenv("ORACLE_PLAYER_RATES", raising=False)
    calls = []
    ask = lambda q: calls.append(q) or ANSWER
    ps, why = FR.fetch_player_rates("Turkiye", "Belgium", "2026-11-12", "e1", root=tmp_path, ask=ask)
    assert ps == [] and calls == [] and "live fetch off" in why
    monkeypatch.setenv("ORACLE_PLAYER_RATES", "on")
    ps, why = FR.fetch_player_rates("Turkiye", "Belgium", "2026-11-12", "e1", root=tmp_path, ask=ask)
    assert len(ps) == 2 and why == "google_ai_mode" and len(calls) == 1
    ps, why = FR.fetch_player_rates("Turkiye", "Belgium", "2026-11-12", "e1", root=tmp_path, ask=ask)
    assert why == "cache" and len(calls) == 1
    boom = lambda q: (_ for _ in ()).throw(RuntimeError("captcha"))
    ps, why = FR.fetch_player_rates("A", "B", "2026-11-12", "e2", root=tmp_path, ask=boom)
    assert ps == [] and "captcha" in why
    monkeypatch.setenv("ORACLE_PLAYER_RATES", "off")
    assert FR.fetch_player_rates("Turkiye", "Belgium", "2026-11-12", "e1", root=tmp_path)[1] == "ORACLE_PLAYER_RATES=off"
