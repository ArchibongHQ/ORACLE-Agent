"""Owner 2026-11-29: the football-data.co.uk Elo-implied 1X2 counts in the analysis (it used to be shown only).

(a) a fixture whose Elo strongly favours the home side moves the story / side versus no Elo;
(b) no football-data Elo (or too few rated games) = identical to the behaviour without it;
(c) the stats chance of a result leg moves toward Elo, bounded by the Elo weight;
(d) the rationale and the key data name the Elo ratings.

Run: python -m pytest tools/test_fd_elo_weight_2026_11_29.py -q -p no:cacheprovider
"""
import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_pool_v6 as P  # noqa: E402
from tools import hfpts_stats_story as S  # noqa: E402
from tools import hfpts_story_market as M  # noqa: E402
from tools import stats_sidecar_features as SSF  # noqa: E402
from tools.test_hfpts_stats_story import CONTRACT, SNAP, row  # noqa: E402
from tools.test_story_market_2026_11_29 import _ctx  # noqa: E402

ELO_HOME = {"elo_home": 1700.0, "elo_away": 1450.0, "elo_p_home": 0.72, "elo_p_draw": 0.18, "elo_p_away": 0.10,
            "fd_home": {"elo_n": 60}, "fd_away": {"elo_n": 60}}
EVENT = {"home": "Home", "away": "Away"}


def _rows():
    return [{"fam": "DNB", "key": "dnb|h", "selection": "Home draw no bet", "odds": 1.55, "p_stats": 0.6},
            {"fam": "DNB", "key": "dnb|a", "selection": "Away draw no bet", "odds": 2.40, "p_stats": 0.4},
            {"fam": "Halves Specials", "key": "bh|no", "selection": "Both Halves Under 1.5 - No", "odds": 1.30,
             "p_stats": 0.7}]


def _apply(elo):
    an = {"legs": _rows(), "chosen": None, "no_bet_reason": None}
    if elo:
        an["elo"] = elo
    # half-time rows (audit 2026-12-01): Both Halves needs a measured two-goal-half rate to stay the fixture's story
    halves = {"home": [{"venue": "home", "gf": 2, "ga": 1, "htGf": 2, "htGa": 0}] * 8,
              "away": [{"venue": "away", "gf": 1, "ga": 2, "htGf": 0, "htGa": 0}] * 8}
    M.apply_to_analysis(EVENT, an, lambda e: dict(_ctx(1.45, 1.25), r=halves), lambda l: True)
    return an


# ------------------------------------------------------------------ elo_of: data-integrity guards only
def test_elo_of_weight_is_shrunk_by_games_rated_and_guards_bad_rows():
    e = S.elo_of(ELO_HOME)
    assert e["n"] == 60 and abs(e["w"] - S.ELO_W * 60 / 70) < 1e-4 and e["w"] < S.ELO_W
    assert abs(e["p_home"] + e["p_draw"] + e["p_away"] - 1) < 1e-12
    assert S.elo_of(dict(ELO_HOME, fd_away={"elo_n": S.ELO_MIN_N - 1})) is None      # too few games rated
    assert S.elo_of({k: v for k, v in ELO_HOME.items() if k != "elo_p_draw"}) is None
    assert S.elo_of(dict(ELO_HOME, elo_p_home=1.2)) is None
    assert S.elo_of(row()) is None and S.elo_of(None) is None


def test_merged_rows_carry_the_elo_keys_so_every_matched_fixture_has_them():
    sc = row()
    fd = dict(row(), **ELO_HOME, match_how="exact")
    merged = SSF.merge_rows(sc, fd)
    assert all(merged[k] == ELO_HOME[k] for k in ELO_HOME)
    assert S.elo_of(merged) is not None
    no_venue = {k: v for k, v in fd.items() if k not in ("venue_home", "venue_away")}
    assert SSF.merge_rows(sc, no_venue)["elo_p_home"] == 0.72                          # Elo still reaches the row
    assert "elo_p_home" not in SSF.merge_rows(sc, None)


# ------------------------------------------------------------------ (a) the story / side moves
def test_strong_home_elo_moves_the_side_strength_and_the_story():
    ctx = _ctx(1.45, 1.25)
    c0, c1 = M.central(ctx), M.central(dict(ctx, elo=S.elo_of(ELO_HOME)))
    assert abs(c1["mu_total"] - c0["mu_total"]) < 1e-12                              # the total is the goal models'
    assert c1["gd"] > c0["gd"] + 0.2 and c1["gd_model"] == pytest.approx(c0["gd"])
    assert c0["gd"] < c1["gd"] < c1["gd_elo"]                                        # a bounded pull toward Elo
    assert c1["p_home"] > c0["p_home"] and c1["p_away"] < c0["p_away"]
    s0 = {s[0] for s in M.stories_of(ctx, c0)}
    s1 = {s[0] for s in M.stories_of(ctx, c1)}
    assert "HOME_DNB" not in s0 and "HOME_DNB" in s1
    a0, a1 = _apply(None), _apply(S.elo_of(ELO_HOME))
    fams0 = {l["story"] for l in a0["story_legs"]}
    fams1 = {l["story"]: l for l in a1["story_legs"]}
    assert "RESULT_HANDICAP" not in fams0
    assert fams1["RESULT_HANDICAP"]["selection"] == "Home draw no bet"


def test_strong_away_elo_flips_the_handicap_pivot_side():
    ctx = _ctx(1.40, 1.20)
    away = dict(ELO_HOME, elo_home=1450.0, elo_away=1750.0, elo_p_home=0.10, elo_p_draw=0.18, elo_p_away=0.72,
                fd_home={"elo_n": 200}, fd_away={"elo_n": 200})
    rows = [{"fam": "Asian Handicap", "selection": f"{t} {x:+g}", "odds": 1.9} for t in ("Home", "Away")
            for x in (-1.0, -0.5, 0.5, 1.0, 1.5)]
    c0, c1 = M.central(ctx), M.central(dict(ctx, elo=S.elo_of(away)))
    assert M.pivot_ah(c0, rows, ctx)[2] == "HOME" and M.pivot_ah(c1, rows, ctx)[2] == "AWAY"


# ------------------------------------------------------------------ (b) no Elo = unchanged
def test_no_elo_is_identical_to_the_old_central_estimate():
    ctx = _ctx(1.45, 1.25)
    c = M.central(ctx)
    assert "elo" not in c and "gd_elo" not in c
    assert c == M.central(dict(ctx, elo=None))
    p = M.outcome_probs(1.45, 1.25)
    assert (c["p_home"], c["p_draw"], c["p_away"]) == p
    a = _apply(None)
    assert "Elo" not in json.dumps(a["story_legs"])


# ------------------------------------------------------------------ (c) p_stats moves toward Elo, bounded
@pytest.fixture(scope="module")
def priced():
    mp = pytest.MonkeyPatch()
    mp.setenv("ORACLE_V7_MARKETS", "on")
    with gzip.open(SNAP, "rt", encoding="utf-8") as f:
        events = json.load(f)["events"]
    out = []
    for e in events:
        legs = P.price_event_v6(e, routing=False)
        if any((l.get("book_as") or {}).get("market_name") == "1X2" for l in legs):
            out.append((e, legs))
        if len(out) >= 3:
            break
    mp.undo()
    return out


def _by_key(an):
    return {l["key"]: l for l in an["legs"] if l.get("p_stats") is not None}


def test_result_chances_move_toward_elo_and_stay_bounded(priced):
    elo_row = row(**ELO_HOME)
    w = S.elo_of(elo_row)["w"]
    moved = 0
    for e, legs in priced:
        a0, a1 = S.analyse_fixture(e, legs, row(), CONTRACT), S.analyse_fixture(e, legs, elo_row, CONTRACT)
        assert a1["elo"]["w"] == w and "elo" not in a0
        k0, k1 = _by_key(a0), _by_key(a1)
        for k, l1 in k1.items():
            l0 = k0[k]
            b = l1.get("book_as") or {}
            if b.get("market_name") == "1X2":
                assert l1["elo_w"] == w and l1["p_elo"] is not None
                d = l1["p_stats_raw"] - l0["p_stats_raw"]
                assert abs(d) <= w + 1e-9                                   # bounded by the Elo weight
                assert d == pytest.approx(w * (l1["p_elo"] - l0["p_stats_raw"]), abs=1e-5)
                if b.get("selection_desc") == "Home":
                    assert l1["p_elo"] == pytest.approx(0.72, abs=1e-4)
                    assert l1["p_stats"] > l0["p_stats"]                  # Elo says 72% home: the home chance rises
                    moved += 1
                if b.get("selection_desc") == "Away":
                    assert l1["p_stats"] < l0["p_stats"]
            elif not S.elo_applies(dict(l1, story=l1.get("story"))):
                assert l1["p_stats"] == l0["p_stats"] and "p_elo" not in l1  # totals, BTTS, halves, counts: untouched
    assert moved >= 1


def test_too_few_rated_games_leaves_every_chance_unchanged(priced):
    thin = row(**dict(ELO_HOME, fd_home={"elo_n": 2}))
    for e, legs in priced:
        a0, a1 = S.analyse_fixture(e, legs, row(), CONTRACT), S.analyse_fixture(e, legs, thin, CONTRACT)
        assert {k: l["p_stats"] for k, l in _by_key(a0).items()} == {k: l["p_stats"] for k, l in _by_key(a1).items()}
        assert "elo" not in a1


# ------------------------------------------------------------------ (d) the board says so
def test_rationale_and_key_data_mention_elo():
    a = _apply(S.elo_of(ELO_HOME))
    leg = next(l for l in a["story_legs"] if l["story"] == "RESULT_HANDICAP")
    assert "Elo ratings (football-data): home 1700 v away 1450, implied win 72% / draw 18% / loss 10%" in leg["rationale"]
    assert leg["key_data"]["Elo ratings (football-data)"].startswith("home 1700 v away 1450, implied win 72%")
    txt = S.elo_text(S.elo_of(ELO_HOME))
    assert txt.startswith("Elo ratings (football-data): home 1700 v away 1450, implied win 72% / draw 18% / loss 10%")
