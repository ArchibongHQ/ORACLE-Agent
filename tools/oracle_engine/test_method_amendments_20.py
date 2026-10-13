"""[2026-10-12] METHOD_VERSION 2026-10-12.3 — spec §20, the twelfth slip CORNERS ("Corners Only").

Eligibility (corners rich, both groups with >= 5-match samples, honest no-data
exclusion), Over-only candidates with total line 6.5 included, one leg per
fixture chosen by the most green groups (then lowest odds), <= 39 legs,
determinism, the reference profile untouched and the self-audit LEG trace.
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
from .directive import METHOD_PARAMS, METHOD_VERSION

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
EARLY = datetime(2026, 10, 9, 8, 0, tzinfo=timezone.utc)
DATE = "2026-10-09"
CSP = METHOD_PARAMS["corners"]["slip"]


def _events():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


@pytest.fixture(scope="module")
def run():
    return D.run_method(_events(), EARLY, profile="normative", method_state=None, date=DATE)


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
def test_version_params_and_kinds():
    assert METHOD_VERSION == METHOD_PARAMS["METHOD_VERSION"] == "2026-10-13.1"
    assert DS.KINDS[-1] == "BHU15_NO" and "CORNERS" not in DS.ELEVEN_KINDS and "BHU15_NO" in DS.ELEVEN_KINDS
    assert 6.5 in CSP["total_lines"] and 7.5 in CSP["total_lines"]
    assert METHOD_PARAMS["slips"]["twelve"] is True
    assert METHOD_PARAMS["reference_profile"]["corners_slip"] is False
    assert D._profile_cfg("reference")["corners_slip"] is False and D._profile_cfg("normative")["corners_slip"]


def test_reference_profile_has_no_corners_slip():
    res = D.run_method(_events(), datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc), profile="reference")
    assert "CORNERS" not in res["slips"] and not any("corners" in r for r in res["records"])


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
    short2 = CS.score_corners(_ev(played=(4, 9)), "shin", None, None)              # season sample < 5
    assert set(short2["groups"]) == {"Recent5"} and not short2["eligible"]
    for c in short["candidates"]:
        assert set(c["per_group"]) == {"SeasonTable"}                              # absent group never votes


def test_no_corner_market():
    blk = CS.score_corners(_ev(markets=[]), "shin", None, None)
    assert blk["eligible"] and blk["reason"] == "no corner market" and blk["candidates"] == []


# ── §20.4 / §20.5 candidates ─────────────────────────────────────────────────
def test_over_only_and_line_65_included():
    mk = [_mk("Corners - Over/Under", 6.5, 1.30, 3.40), _mk("Corners - Over/Under", 10.5, 2.1, 1.7),
          _mk("Home Team Total Corners", 3.5, 1.5, 2.5), _mk("Away Team Total Corners", 2.5, 1.4, 2.8)]
    blk = CS.score_corners(_ev(markets=mk), "shin", None, None)
    ids = [c["market_id"] for c in blk["candidates"]]
    assert ids == ["cor_t_o65", "cor_h_o35", "cor_a_o25"]                       # 10.5 not in line set; order canonical
    assert all(c["side"].startswith("Over ") and c["book_as"]["selection_desc"].startswith("Over ")
               for c in blk["candidates"])
    t = blk["candidates"][0]
    assert t["book_as"] == dict(market_name="Corners - Over/Under", specifier="total=6.5", selection_desc="Over 6.5",
                                odds=1.30)
    lam = 11.0                                                                    # both groups λT = 11
    want = 1 - sum(math.exp(-lam) * lam ** c / math.factorial(c) for c in range(7))
    assert t["per_group"]["Recent5"]["p_raw"] == pytest.approx(want, abs=1e-12)
    assert t["p_vote"] == pytest.approx(want, abs=1e-12) and t["g"] == pytest.approx(want - t["fair"], abs=1e-15)
    h = blk["candidates"][1]
    assert h["per_group"]["Recent5"]["p_raw"] == pytest.approx(CS.pois_over(6.0, 3.5), abs=1e-15)


def test_unpriced_partner_is_not_a_candidate():
    mk = [dict(name="Corners - Over/Under", specifier="total=8.5", outcomes=[dict(desc="Over 8.5", odds="1.5")]),
          dict(name="Corners - Over/Under", specifier="total=9.5", outcomes=[dict(desc="Under 9.5", odds="1.8")])]
    assert CS.score_corners(_ev(markets=mk), "shin", None, None)["candidates"] == []


# ── §20.8 choice by most green flags, then lowest odds ───────────────────────
def _c(green, odds, p_vote=0.7, share=None, opp=()):
    n = 2
    return dict(green_groups=list(green), opposing_groups=list(opp), group_share=len(green) / n if share is None else share,
                odds=odds, p_vote=p_vote, g=0.05, qualifies=True, type_key=f"t{odds}{len(green)}", market_id="m",
                cap_type="x", fair=0.6, p=0.6, book_as={})


def test_choice_by_most_green_then_lowest_odds():
    one, two_hi, two_lo = _c(["Recent5"], 1.30), _c(["Recent5", "SeasonTable"], 1.80), _c(["Recent5", "SeasonTable"], 1.45)
    assert max([one, two_hi, two_lo], key=CS.k_c) is two_lo
    tie_a, tie_b = _c(["Recent5", "SeasonTable"], 1.45, p_vote=0.80), _c(["Recent5", "SeasonTable"], 1.45, p_vote=0.75)
    assert max([tie_b, tie_a], key=CS.k_c) is tie_a
    first, second = _c(["Recent5", "SeasonTable"], 1.45), _c(["Recent5", "SeasonTable"], 1.45)
    assert max([first, second], key=CS.k_c) is first                            # canonical order breaks full ties
    recs = [dict(eventId="e2", corners=dict(candidates=[two_hi, two_lo], expected_total=11.0)),
            dict(eventId="e1", corners=dict(candidates=[one], expected_total=10.5))]
    legs = CS.build_corners_slip(recs)
    assert [(x["eventId"], x["odds"]) for x in legs] == [("e2", 1.45), ("e1", 1.30)]   # flags lead the cross rank


def test_rule_letters():
    base = dict(odds=1.5, green_groups=["Recent5", "SeasonTable"], opposing_groups=[], g=0.05)
    assert CS.why_not(base, True) is None and CS.why_not(base, False) == "a"
    assert CS.why_not(dict(base, odds=1.20), True) == "b" and CS.why_not(dict(base, odds=3.3), True) == "b"
    assert CS.why_not(dict(base, green_groups=["Recent5"]), True) == "c"
    assert CS.why_not(dict(base, opposing_groups=["SeasonTable"]), True) == "c"
    assert CS.why_not(dict(base, g=0.02), True) == "d" and CS.why_not(dict(base, g=0.16), True) == "e"


# ── the slip on the 10-09 sidecar ────────────────────────────────────────────
def test_slip_on_1009(run):
    legs = run["slips"]["CORNERS"]
    assert run["method"]["corners_slip"] is True and 0 < len(legs) <= METHOD_PARAMS["caps"]["max_picks"]
    assert len({x["eventId"] for x in legs}) == len(legs)
    by = {r["eventId"]: r for r in run["records"]}
    keys = []
    for x in legs:
        rec = by[x["eventId"]]
        blk = rec["corners"]
        assert blk["eligible"] and blk["expected_total"] >= CSP["rich_min_total"]
        c = next(c for c in blk["candidates"] if c["type_key"] == x["type_key"])
        assert c["qualifies"] and c["side"].startswith("Over ") and len(c["green_groups"]) >= 2
        assert c["odds"] >= CSP["odds_min"] and x["g"] >= CSP["g_min"] and x["tier"] == "STRONG"
        assert c is max([q for q in blk["candidates"] if q["qualifies"]], key=CS.k_c)
        keys.append(CS.rank_key(c, x["eventId"]))
    assert keys == sorted(keys)
    q = {r["eventId"] for r in run["records"] if any(c["qualifies"] for c in (r.get("corners") or {}).get("candidates", []))}
    assert q == {x["eventId"] for x in legs}                                       # fills to whatever qualifies
    m = run["slips_meta"]["CORNERS"]
    assert m["legs"] == len(legs) and m["description"] == DS.DESCRIPTIONS["CORNERS"]
    assert m["total_odds"] == pytest.approx(math.prod(x["odds"] for x in legs), rel=1e-12)


def test_deterministic(run):
    again = D.run_method(_events(), EARLY, profile="normative", method_state=None, date=DATE)
    assert again["slips"]["CORNERS"] == run["slips"]["CORNERS"]


def test_audit_corners_leg(run):
    res = copy.deepcopy(run)
    aud = DA.audit_method(res, _events(), "normative")
    assert not [t for t in aud["slipTrims"] if t["slip"] == "CORNERS"]
    assert res["slips"]["CORNERS"] == run["slips"]["CORNERS"]
    legs = res["slips"]["CORNERS"]
    legs[0] = dict(legs[0], odds=legs[0]["odds"] + 0.1)                          # price no longer the sidecar's
    legs.append(dict(legs[-1]))                                                    # duplicate fixture
    aud = DA.audit_method(res, _events(), "normative")
    checks = {(t["slip"], t["check"]) for t in aud["slipTrims"]}
    assert ("CORNERS", "LEG") in checks and ("CORNERS", "CAP") in checks
    assert res["slips_meta"]["CORNERS"]["legs"] == len(run["slips"]["CORNERS"]) - 1
