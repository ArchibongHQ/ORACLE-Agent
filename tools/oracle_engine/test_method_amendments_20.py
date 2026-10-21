"""[2026-10-12] spec §20 corner scoring, re-based on METHOD_VERSION 2026-10-15.1 (spec §23, plan §6.4).

Kept: eligibility (corners rich, both groups with >= 5-match samples, honest no-data exclusion),
Over-only candidates, qualification letters a/c/d/e, the reference profile untouched and the self-audit
LEG trace. Changed for 2026-10-15.1: the old twelfth slip CORNERS is now the seven-slip method's
CORNERS_OVER (no odds floor, plan A2; corner lines 5.5-12.5 total / 1.5-6.5 team; negative-binomial
probabilities, B10; within-fixture choice by flags then edge with no odds term, A3).
"""
from __future__ import annotations

import copy
import gzip
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pytest

from . import corners_slip as CS
from . import directive_audit as DA
from . import directive_select as D
from . import directive_slips as DS
from . import selection_score as SS
from .directive import METHOD_PARAMS, METHOD_VERSION

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
EARLY = datetime(2026, 10, 9, 8, 0, tzinfo=timezone.utc)
DATE = "2026-10-09"
CSP = METHOD_PARAMS["corners"]["slip"]
#: §23.10 (D3): learned state with the shrink cap lifted (w = 1), see the ``run`` fixture.
W1_STATE = {"shrink": {k: {"w": 1.0, "se": 0.01, "n": METHOD_PARAMS["shrink"]["outcomes_min_n"]}
                       for k in METHOD_PARAMS["shrink"]["classes"]}}


def _events():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


@pytest.fixture(scope="module")
def run():
    # §23.10 (2026-10-15.2, D3): EV-on-c gate empties the 10-09 slate under the interim shrink;
    # the corners-slip invariants run on a learned state with the shrink cap lifted (w = 1).
    return D.run_method(_events(), EARLY, profile="normative", method_state=W1_STATE, date=DATE)


def _mk(name, line, over, under):
    ls = f"{line:g}"
    return dict(name=name, specifier=f"total={ls}",
                outcomes=[dict(desc=f"Over {ls}", odds=str(over)), dict(desc=f"Under {ls}", odds=str(under))])


def _ev(rc=(6.0, 5.0), rca=(5.0, 6.0), n=(5, 5), cavg=(6.0, 5.0), played=(8, 8), markets=None):
    st = dict(recentCorners=dict(home=rc[0], away=rc[1]), recentCornersAgainst=dict(home=rca[0], away=rca[1]),
              recentGoals=dict(home=dict(n=n[0]), away=dict(n=n[1])),
              possessionValue=dict(home=dict(corners_avg=cavg[0]), away=dict(corners_avg=cavg[1])),
              standings=dict(home=dict(played=played[0]), away=dict(played=played[1])))
    return dict(eventId="sr:match:1", home="H", away="A", stats=st,
                odds=dict(allMarkets=markets if markets is not None else [_mk("Corners - Over/Under", 9.5, 1.9, 1.9)]))


# ── params / version / reference ─────────────────────────────────────────────
OLD_SLIPS = ("ELITE", "GOALS_RICH", "OVER15", "AH", "INSURANCE", "MORNING", "EVENING", "LONGSHOTS", "RANDOM",
             "GOALS_FAV", "DC12", "CORNERS", "BHU15_NO")


def test_version_params_and_kinds():
    assert METHOD_VERSION == METHOD_PARAMS["METHOD_VERSION"] == "2026-10-19.3"
    # [2026-10-21] twelve contract kinds: the eleven + display-only XG_BACKED.
    assert DS.KINDS == tuple(METHOD_PARAMS["slips"]["kinds"]) and DS.KINDS[4] == "CORNERS_OVER" and len(DS.KINDS) == 12
    assert DS.KINDS[-1] == "XG_BACKED"
    assert not set(OLD_SLIPS) & set(DS.KINDS) and "CORNERS" not in DS.ELEVEN_KINDS
    assert CSP["total_lines"] == [5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5]
    assert CSP["team_lines"] == [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]
    assert CSP["distribution"] == "negbin" and CSP["var_ratio"] == 1.2
    assert "odds_min" not in CSP and "line" not in METHOD_PARAMS["corners"]       # plan A2: no corner odds floor
    assert METHOD_PARAMS["reference_profile"]["slips"]["twelve"] is True            # frozen old setting
    assert METHOD_PARAMS["reference_profile"]["corners_slip"] is False
    assert D._profile_cfg("reference")["corners_slip"] is False and D._profile_cfg("normative")["corners_slip"]


def test_reference_profile_has_no_corners_slip():
    res = D.run_method(_events(), datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc), profile="reference")
    assert "CORNERS" not in res["slips"] and "CORNERS_OVER" not in res["slips"]
    assert not any("corners" in r for r in res["records"])


# ── §20.2 / §20.3 groups and eligibility ─────────────────────────────────────
def test_groups_and_rich_expected_total():
    blk = CS.score_corners(_ev(), "shin", None, None)
    g = blk["groups"]
    assert set(g) == {"Recent5", "SeasonTable"}
    assert (g["Recent5"]["lh"], g["Recent5"]["la"]) == (6.0, 5.0)        # (6+6)/2, (5+5)/2
    assert (g["SeasonTable"]["lh"], g["SeasonTable"]["la"]) == (6.0, 5.0)
    assert blk["expected_total"] == pytest.approx(11.0) and blk["eligible"] and blk["reason"] is None


def test_not_corners_rich():
    blk = CS.score_corners(_ev(rc=(4.0, 4.0), rca=(4.0, 4.0), cavg=(4.0, 4.0)), "shin", None, None)
    assert blk["expected_total"] == pytest.approx(8.0) and blk["expected_total"] < CSP["rich_min_total"]
    assert not blk["eligible"] and blk["reason"] == "not corners rich"
    assert all(c["why_not"] == "a" and not c["qualifies"] for c in blk["candidates"])


def test_no_data_and_short_samples_do_not_vote():
    ev = _ev()
    ev["stats"] = {}
    blk = CS.score_corners(ev, "shin", None, None)
    assert blk["reason"] == "no corner data" and blk["candidates"] == [] and blk["expected_total"] is None
    short = CS.score_corners(_ev(n=(5, 4)), "shin", None, None)                    # Recent5 sample < 5
    assert set(short["groups"]) == {"SeasonTable"} and short["reason"] == "corner data incomplete"
    one = CS.score_corners(_ev(played=(1, 9)), "shin", None, None)                 # season sample < shrink floor
    assert set(one["groups"]) == {"Recent5"} and not one["eligible"] and one["reason"] == "corner data incomplete"
    for c in short["candidates"]:
        assert set(c["per_group"]) == {"SeasonTable"}                              # absent group never votes


def test_thin_season_table_is_shrunk_not_dropped():
    # §23.11 D3 (2026-10-16.1): a 2-4 game season table now votes, shrunk toward CORNER_MU/2.
    thin = CS.score_corners(_ev(played=(4, 9)), "shin", None, None)
    assert set(thin["groups"]) == {"Recent5", "SeasonTable"} and thin["eligible"] and thin["reason"] is None
    st = thin["groups"]["SeasonTable"]
    assert st["shrunk"] is True and st["w"] == pytest.approx(CSP["season_weight"] * 4 / 5)
    assert st["lh"] == pytest.approx((4 * 6.0 + 4 * 4.75) / 8)                     # dm_shrink(ch, ph, CORNER_MU/2)
    # the shrink maths: (2*7 + 4*4.75)/6 == 5.5
    g = CS.corner_groups(_ev(cavg=(7.0, 6.0), played=(2, 3)))["SeasonTable"]
    assert g["lh"] == pytest.approx(5.5) and g["shrunk"] is True and g["w"] == pytest.approx(CSP["season_weight"] * 2 / 5)
    # at/above min_samples the group is unchanged: raw averages, full weight, shrunk False
    full = CS.corner_groups(_ev(played=(5, 9)))["SeasonTable"]
    assert full["shrunk"] is False and full["w"] == CSP["season_weight"] and full["lh"] == pytest.approx(6.0)


def test_no_corner_market():
    blk = CS.score_corners(_ev(markets=[]), "shin", None, None)
    assert blk["eligible"] and blk["reason"] == "no corner market" and blk["candidates"] == []


# ── §20.4 / §20.5 candidates ─────────────────────────────────────────────────
def _nb_over(lam, line, phi):
    """Hand NB: mean lam, variance phi*lam -> r = lam/(phi-1), q = 1/phi; P(X > line) for a half line."""
    r, q = lam / (phi - 1), 1 / phi

    def pmf(c):
        return math.exp(math.lgamma(c + r) - math.lgamma(r) - math.lgamma(c + 1) + r * math.log(q)
                        + c * math.log(1 - q))
    return 1 - sum(pmf(c) for c in range(int(line) + 1))


def test_over_only_and_new_lines_included():
    # 2026-10-15.1: total lines 5.5-12.5 (10.5 now in; 4.5 out), team lines 1.5-6.5; canonical order T, H, A.
    mk = [_mk("Corners - Over/Under", 6.5, 1.30, 3.40), _mk("Corners - Over/Under", 10.5, 2.1, 1.7),
          _mk("Corners - Over/Under", 4.5, 1.1, 6.0),
          _mk("Home Team Total Corners", 3.5, 1.5, 2.5), _mk("Away Team Total Corners", 2.5, 1.4, 2.8)]
    blk = CS.score_corners(_ev(markets=mk), "shin", None, None)
    ids = [c["market_id"] for c in blk["candidates"]]
    assert ids == ["cor_t_o65", "cor_t_o105", "cor_h_o35", "cor_a_o25"]          # 4.5 not in the line set
    assert all(c["side"].startswith("Over ") and c["book_as"]["selection_desc"].startswith("Over ")
               for c in blk["candidates"])
    t = blk["candidates"][0]
    assert t["book_as"] == dict(market_name="Corners - Over/Under", specifier="total=6.5", selection_desc="Over 6.5",
                                odds=1.30)
    phi = blk["phi"]
    assert phi == CSP["var_ratio"] == 1.2 and blk["distribution"] == "negbin"
    want = _nb_over(11.0, 6.5, phi)                                              # both groups lambda_T = 11
    assert t["per_group"]["Recent5"]["p_raw"] == pytest.approx(want, abs=1e-12)
    assert t["p_vote"] == pytest.approx(want, abs=1e-12) and t["g"] == pytest.approx(want - t["fair"], abs=1e-15)
    assert want < CS.pois_over(11.0, 6.5)                                        # NB shaves short-line Overs
    h = blk["candidates"][2]
    assert h["per_group"]["Recent5"]["p_raw"] == pytest.approx(_nb_over(6.0, 3.5, phi), abs=1e-12)


def test_unpriced_partner_is_not_a_candidate():
    mk = [dict(name="Corners - Over/Under", specifier="total=8.5", outcomes=[dict(desc="Over 8.5", odds="1.5")]),
          dict(name="Corners - Over/Under", specifier="total=9.5", outcomes=[dict(desc="Under 9.5", odds="1.8")])]
    assert CS.score_corners(_ev(markets=mk), "shin", None, None)["candidates"] == []


# ── §23 choice: most green flags, then share, then edge g (no odds term, A3) ──
def _c(green, odds, p_vote=0.7, share=None, opp=(), g=0.05):
    n = 2
    return dict(green_groups=list(green), opposing_groups=list(opp), group_share=len(green) / n if share is None else share,
                odds=odds, p_vote=p_vote, g=g, qualifies=True, type_key=f"t{odds}{len(green)}", market_id="m",
                cap_type="x", fair=0.6, p=0.6, book_as={})


def test_choice_by_most_green_then_edge_never_odds():
    one, two_hi, two_lo = _c(["Recent5"], 1.30), _c(["Recent5", "SeasonTable"], 1.80), _c(["Recent5", "SeasonTable"], 1.45)
    assert CS.k_c(two_hi) == CS.k_c(two_lo) > CS.k_c(one)                       # flags lead; odds are not in the key
    big_edge_long = _c(["Recent5", "SeasonTable"], 3.0, g=0.09)
    small_edge_short = _c(["Recent5", "SeasonTable"], 1.2, g=0.04)
    assert max([small_edge_short, big_edge_long], key=CS.k_c) is big_edge_long   # bigger edge beats lower odds
    tie_a, tie_b = _c(["Recent5", "SeasonTable"], 1.45, p_vote=0.80), _c(["Recent5", "SeasonTable"], 1.45, p_vote=0.75)
    assert max([tie_b, tie_a], key=CS.k_c) is tie_a                              # then p_vote
    first, second = _c(["Recent5", "SeasonTable"], 1.45), _c(["Recent5", "SeasonTable"], 1.45)
    assert max([first, second], key=CS.k_c) is first                            # canonical order breaks full ties


def test_rule_letters():
    base = dict(odds=1.5, green_groups=["Recent5", "SeasonTable"], opposing_groups=[], g=0.05)
    assert CS.why_not(base, True) is None and CS.why_not(base, False) == "a"
    # 2026-10-15.1 (plan A2): the odds clause "b" is gone - no price qualifies or disqualifies a corner leg.
    for odds in (1.01, 1.20, 3.3, 9.0):
        assert CS.why_not(dict(base, odds=odds), True) is None, odds
    assert CS.why_not(dict(base, green_groups=["Recent5"]), True) == "c"
    assert CS.why_not(dict(base, opposing_groups=["SeasonTable"]), True) == "c"
    assert CS.why_not(dict(base, g=0.02), True) == "d" and CS.why_not(dict(base, g=0.16), True) == "e"


# ── the CORNERS_OVER slip on the 10-09 sidecar ───────────────────────────────
KIND = "CORNERS_OVER"


def test_slip_on_1009(run):
    legs = run["slips"][KIND]
    assert 0 < len(legs) <= METHOD_PARAMS["slips"]["max_legs"][KIND] <= METHOD_PARAMS["caps"]["max_picks"]
    assert len({x["eventId"] for x in legs}) == len(legs)                          # one leg per fixture
    by = {r["eventId"]: r for r in run["records"]}
    keys = []
    for x in legs:
        rec = by[x["eventId"]]
        blk = rec["corners"]
        assert blk["eligible"] and blk["expected_total"] >= CSP["rich_min_total"]
        c = next(c for c in rec["candidates"] if c["type_key"] == x["type_key"])
        assert c["market_id"].startswith(tuple(METHOD_PARAMS["allowed_markets"]["corner_prefixes"]))
        assert c["side"].startswith("Over ") and len(c["green_groups"]) >= 2 and c["game_state_ok"]
        assert DS.qualifies(KIND, c, rec) and x["g"] >= CSP["g_min"]
        # the leg is the fixture's best qualifying corner candidate by the one live key R (no odds term)
        qs = [(DS.rank_key(KIND, q, rec, DATE, i), q) for i, q in enumerate(rec["candidates"])
              if DS.qualifies(KIND, q, rec)]
        assert min(qs, key=lambda t: t[0])[1] is c
        keys.append(min(k for k, _ in qs))
    assert keys == sorted(keys)
    q = {r["eventId"] for r in run["records"] if any(DS.qualifies(KIND, c, r) for c in r["candidates"])}
    assert {x["eventId"] for x in legs} <= q      # the cap may leave qualifying fixtures out
    used: dict = {}
    for kind, slip_legs in run["slips"].items():
        if SS.is_cap_exempt(kind):
            continue
        for x in slip_legs:
            used[x["eventId"]] = used.get(x["eventId"], 0) + 1
    assert max(used.values() or [0]) <= METHOD_PARAMS["slips"]["max_slips_per_fixture"]
    m = run["slips_meta"][KIND]
    assert m["legs"] == len(legs) and m["description"] == DS.DESCRIPTIONS[KIND]
    assert m["total_odds"] == pytest.approx(math.prod(x["odds"] for x in legs), rel=1e-12)


def test_deterministic(run):
    again = D.run_method(_events(), EARLY, profile="normative", method_state=W1_STATE, date=DATE)
    assert again["slips"][KIND] == run["slips"][KIND]


def test_audit_corners_leg(run):
    res = copy.deepcopy(run)
    aud = DA.audit_method(res, _events(), "normative")
    assert not [t for t in aud["slipTrims"] if t["slip"] == KIND]
    assert res["slips"][KIND] == run["slips"][KIND]
    legs = res["slips"][KIND]
    legs[0] = dict(legs[0], odds=legs[0]["odds"] + 0.1)                          # price no longer the sidecar's
    legs.append(dict(legs[-1]))                                                    # duplicate fixture
    aud = DA.audit_method(res, _events(), "normative")
    checks = {(t["slip"], t["check"]) for t in aud["slipTrims"]}
    assert (KIND, "LEG") in checks and (KIND, "CAP") in checks
    assert res["slips_meta"][KIND]["legs"] == len(run["slips"][KIND]) - 1
