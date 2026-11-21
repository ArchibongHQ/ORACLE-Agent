"""Tests for tools/hfpts_slips_v6.py on synthetic V6Leg dicts (no engine, no files)."""
import itertools
import math
import random

import pytest

from tools import hfpts_slips_v6 as S
from tools import sportybet_bonus

CFG = {"top_best": 40, "theme_max": 40,
       "top": {"leg_odds_min": 1.20, "leg_odds_max": 3.00, "max_legs": 40, "N": 20, "n": 10, "min_agree": 3, "max_red": 0},
       "odds3": {"target": 3.0, "lo": 2.85, "hi": 3.15, "min_legs": 3, "max_legs": 5}}


def leg(eid, key="18|O|1.5", odds=1.5, p=0.7, *, push=0.0, fam="Goals O/U", ret=-0.03, ko="2026-11-11T15:00:00Z",
        senior=True, ev_ok=True, dog=False, mid=None, src="map", tournament=None, p_mkt=None,
        q=None, d=None, rich=0.0, agree=0, red=0, flags=None):
    pw = p - push
    return {"eventId": str(eid), "key": key, "fam": fam, "theme_fam": fam, "family": "totals",
            "mid": mid or key.split("|")[0], "selection": key, "odds": odds,
            "book_as": {"market_name": "m", "specifier": "", "selection_desc": key, "odds": odds},
            "p_mkt": p if p_mkt is None else p_mkt, "p_power": None, "p_shin": None, "p_hat": pw if push else p,
            "p_hat_source": src, "ev": p * odds - 1, "p_push": push, "p_win": pw, "p_notlose": p,
            "cost": {"band": "1.3-1.5", "ret": ret, "n": 500, "source": "family"}, "dog_or_draw": dog,
            "route": None, "home": f"H{eid}", "away": f"A{eid}", "league": "L", "ko": ko, "women": not senior,
            "volatile": False, "thin": False, "no_stats": False, "senior": senior, "fd": None,
            "evidence": {"rule": "v6-interim-1"}, "evidence_ok": ev_ok, "tournament": tournament,
            "q": q, "d": d, "r": rich, "n_agree": agree, "n_red": red, "flags": flags or []}


def eids(legs):
    return [r["eventId"] for r in legs]


# ------------------------------------------------------------------ ranking
def test_one_leg_per_fixture_and_likeliest_first():
    legs = [leg(1, "a", p=0.8), leg(1, "b", p=0.9), leg(2, "c", p=0.85), leg(2, "d", p=0.6), leg(3, "e", p=0.7)]
    out, reason = S.build_top_price_only(legs, CFG)
    assert [r["key"] for r in out] == ["b", "c", "e"]
    assert len(set(eids(out))) == len(out)
    assert "3 of max 40" in reason


def test_ties_at_3dp_go_to_higher_odds_then_lower_cost():
    a, b = leg(1, "a", odds=1.40, p=0.7004), leg(1, "b", odds=1.50, p=0.7001)
    assert S.best_per_fixture([a, b], lambda r: True)[0]["key"] == "b"
    c, d = leg(1, "c", ret=-0.05), leg(1, "d", ret=-0.02)
    assert S.best_per_fixture([c, d], lambda r: True)[0]["key"] == "d"
    e, f = leg(1, "e", ret=None), leg(1, "f", ret=-0.20)
    assert S.best_per_fixture([e, f], lambda r: True)[0]["key"] == "f"   # unmeasured cost ranks last


def test_rank_uses_p_notlose_for_push_legs():
    dnb = leg(1, "dnb", p=0.90, push=0.25)          # wins 65%, refunded 25%: survives 90%
    ou = leg(1, "ou", p=0.80)
    assert S.best_per_fixture([ou, dnb], lambda r: True)[0]["key"] == "dnb"


def test_full_slip_caps_at_40():
    legs = [leg(i, p=0.5 + i / 200) for i in range(60)]
    out, reason = S.build_top_price_only(legs, CFG)
    assert len(out) == 40 and reason == ""
    assert out[0]["eventId"] == "59"


# ------------------------------------------------------------------ dog / draw
def test_dog_or_draw_skipped_everywhere_but_multiscore():
    good = [leg(i, "18|O|1.5", p=0.6, odds=1.6, fam="1X2") for i in range(1, 4)]
    dogs = [leg(i, "1|2", p=0.95, odds=1.6, fam="1X2", dog=True) for i in range(1, 4)]
    legs = good + dogs
    for out, _ in (S.build_top_price_only(legs, CFG), S.build_lottery(legs, CFG),
                   S.build_top([dict(r, d=0.7, r=1.0, n_agree=3) for r in legs], CFG),
                   S.build_theme(legs, "RESULTS", CFG),
                   S.build_ko(legs, "MORNING_KO", "2026-11-11T23:00:00Z", CFG),
                   S.build_nonsenior([dict(r, senior=False) for r in legs], CFG)):
        assert out and not any(r["dog_or_draw"] for r in out)
    ms = [leg(1, f"551|{d}", p=p, odds=round(1 / p, 2), fam="Multiscores", dog=(d == "Draw"))
          for d, p in zip(["Draw"] + [f"s{i}" for i in range(10)], [0.30] + [0.07] * 10)]
    out, _ = S.build_multiscore(ms, CFG)
    assert out[0]["key"] == "551|Draw"


def test_dog_or_draw_never_in_lottery_or_odds3():
    legs = [leg(i, "1|2", odds=1.5, p=0.99, dog=True) for i in range(5)] + \
           [leg(i, "18|O|1.5", odds=1.44, p=0.6) for i in range(5)]
    out, _ = S.build_odds3(legs, CFG)
    assert out and not any(r["dog_or_draw"] for r in out)


# ------------------------------------------------------------------ themes
def test_theme_membership_uses_theme_fam():
    legs = [leg(1, "a", fam="BTTS"), leg(2, "b", fam="Corners Total"), leg(3, "c", fam="Goals O/U"),
            leg(4, "60|x", fam="FH/SH Result & BTTS"), leg(5, "61|x", fam="FH/SH Result & BTTS")]
    legs.append(dict(leg(6, "32|No", fam="Clean Sheet / Win to Nil"), theme_fam="Team Goals"))  # routed leg
    assert eids(S.build_theme(legs, "BTTS_GG", CFG)[0]) == ["1"]
    assert eids(S.build_theme(legs, "CORNERS_OVER", CFG)[0]) == ["2"]
    assert sorted(eids(S.build_theme(legs, "GOALS_ONLY", CFG)[0])) == ["3", "6"]
    assert eids(S.build_theme(legs, "HALVES", CFG)[0]) == ["4"]
    assert S.build_theme(legs, "RESULTS", CFG)[0] == []
    assert S.build_theme([dict(r, senior=False) for r in legs], "BTTS_GG", CFG)[1]


# ------------------------------------------------------------------ kickoff split
def test_median_split_is_inclusive_and_ranked_separately():
    kos = ["2026-11-11T12:00:00Z", "2026-11-11T14:00:00Z", "2026-11-11T16:00:00Z", "2026-11-11T18:00:00Z"]
    med = S.median_ko(kos)
    assert med == "2026-11-11T14:00:00Z"          # lower middle of an even count: a real kickoff
    assert S.median_ko(kos[:3]) == "2026-11-11T14:00:00Z"
    assert S.median_ko([]) is None
    legs = [leg(i, ko=k, p=0.6 + i / 100) for i, k in enumerate(kos)]
    m, _ = S.build_ko(legs, "MORNING_KO", med, CFG)
    e, _ = S.build_ko(legs, "EVENING_KO", med, CFG)
    assert eids(m) == ["1", "0"] and eids(e) == ["3", "2"]
    # +01:00 (WAT) and Z stamps compare as instants
    assert eids(S.build_ko([leg(9, ko="2026-11-11T15:00:00+01:00")], "MORNING_KO", med, CFG)[0]) == ["9"]
    assert S.build_ko(legs, "MORNING_KO", None, CFG) == ([], "MORNING_KO: no median kickoff (no analysed fixtures)")


# ------------------------------------------------------------------ non-senior
def test_nonsenior_only_non_senior_legs():
    legs = [leg(1, senior=True, p=0.9), leg(2, senior=False, p=0.8), leg(3, senior=False, p=0.85)]
    out, _ = S.build_nonsenior(legs, CFG)
    assert eids(out) == ["3", "2"]
    assert eids(S.build_top_price_only(legs, CFG)[0]) == ["1"]


# ------------------------------------------------------------------ multiscore
def _ms(eid, probs, senior=True):
    return [leg(eid, f"551|g{i}", p=p, odds=round(1 / p * 0.93, 2), fam="Multiscores", senior=senior)
            for i, p in enumerate(probs)]


def test_multiscore_needs_full_market_and_picks_likeliest():
    full = _ms(1, [0.2] + [0.08] * 10)
    short = _ms(2, [0.5] + [0.05] * 9)            # only 10 outcomes
    other = _ms(3, [0.25] + [0.075] * 10)
    tie = _ms(4, [0.15, 0.15] + [0.0778] * 9)
    tie[1]["odds"] = tie[0]["odds"] + 0.1
    out, _ = S.build_multiscore(full + short + other + tie + _ms(5, [0.3] + [0.07] * 10, senior=False), CFG)
    assert eids(out) == ["3", "1", "4"]
    assert out[2]["key"] == "551|g1"


# ------------------------------------------------------------------ Top best (section 9)
def tl(eid, key="k", odds=1.40, q=0.75, d=0.80, rich=1.0, agree=3, red=0, **kw):
    return leg(eid, key, odds=odds, p=q, d=d, rich=rich, agree=agree, red=red, **kw)


def test_blend_formula_and_display_fields():
    assert S.blend(0.75, 0.85, 1.0) == pytest.approx((20 * 0.75 + 10 * 0.85) / 30)
    assert S.blend(0.75, 0.85, 0.5, N=10, n=10) == pytest.approx((10 * 0.75 + 5 * 0.85) / 15)
    assert S.blend(0.75, None, 1.0) == 0.75 and S.blend(0.75, 0.9, 0.0) == 0.75
    out, _ = S.build_top([tl(1, q=0.75, d=0.85, rich=1.0, flags=["over-rate 8/10"], ret=None)], CFG)
    r = out[0]
    assert r["p"] == pytest.approx((20 * 0.75 + 10 * 0.85) / 30)
    assert r["value"] == pytest.approx(r["p"] * 1.40 - 1)
    assert (r["q"], r["d"], r["r"], r["n_agree"], r["n_red"], r["flags"]) == (0.75, 0.85, 1.0, 3, 0, ["over-rate 8/10"])
    out, _ = S.build_top([tl(1, q=0.75, d=0.85, rich=1.0, ret=None)], {"top": {"N": 30, "n": 15}})
    assert out[0]["p"] == pytest.approx((30 * 0.75 + 15 * 0.85) / 45)        # N, n come from cfg


def test_top_q_falls_back_to_p_notlose():
    r = leg(1, "x", odds=1.5, p=0.70, d=0.70, rich=1.0, agree=3, ret=None)    # q missing
    assert S.build_top([dict(r, q=None)], CFG)[0][0]["q"] == pytest.approx(0.70)


def test_top_eligibility_rules():
    legs = [tl(1, "ok"),
            tl(2, "lowprice", odds=1.19), tl(3, "hiprice", odds=3.01), tl(4, "edge_lo", odds=1.20, q=0.85, d=0.86),
            tl(5, "edge_hi", odds=3.00, q=0.34, d=0.36),
            tl(6, "nodata", d=None), tl(7, "r0", rich=0.0), tl(8, "agree2", agree=2), tl(9, "red", red=1),
            tl(10, "dog", dog=True), tl(11, "women_data", senior=False), tl(12, "women_nodata", senior=False, rich=0.0)]
    nofloor = {"top": dict(CFG["top"], pattern_min_p_win=0)}               # price band only; the chance floor has its own test
    out, _ = S.build_top([dict(r, cost={"ret": None}) for r in legs], nofloor)
    assert sorted(r["key"] for r in out) == ["edge_hi", "edge_lo", "ok", "women_data"]
    out, _ = S.build_top([dict(r, cost={"ret": None}) for r in legs],
                         {"top": {"leg_odds_max": 2.50}})                    # the band is cfg, not a constant
    assert "edge_hi" not in {r["key"] for r in out}


def test_top_value_check_against_cost_floor():
    # p = .70; value = .70 * 1.40 - 1 = -0.02
    legs = [tl(1, "pass", q=0.70, d=0.70, ret=-0.03), tl(2, "fail", q=0.70, d=0.70, ret=-0.01),
            tl(3, "nofloor", q=0.70, d=0.70, ret=None)]
    assert sorted(r["key"] for r in S.build_top(legs, CFG)[0]) == ["nofloor", "pass"]


def test_top_value_check_with_refund_leg():
    # decision 44: not-lose .80 = win .60 + refund .20; q = .60, p = (20*.60 + 10*.80)/30 = 2/3 (a win chance)
    # value = p * 1.6 + .20 - 1 = 0.2667
    r = tl(1, "ah", odds=1.60, q=0.80, d=0.80, push=0.20, ret=0.25)
    out, _ = S.build_top([r], CFG)
    assert out[0]["q"] == pytest.approx(0.60) and out[0]["p"] == pytest.approx(2 / 3)
    assert out[0]["value"] == pytest.approx(2 / 3 * 1.6 + 0.2 - 1)
    assert S.build_top([dict(r, cost={"ret": 0.30})], CFG)[0] == []


def test_top_slips_rank_by_win_chance_not_notlose():
    # refund leg: not-lose .90 but wins only .65; plain leg wins .80
    dnb, ou = leg(1, "dnb", odds=1.50, p=0.90, push=0.25), leg(1, "ou", odds=1.40, p=0.80)
    assert S.build_top_price_only([dnb, ou], CFG)[0][0]["key"] == "ou"
    assert S.best_per_fixture([dnb, ou], lambda r: True)[0]["key"] == "dnb"     # other slips: not-lose
    a, b = leg(2, "a", odds=1.40, p=0.7504), leg(2, "b", odds=1.50, p=0.7501)  # tie at 3 dp -> higher odds
    assert S.build_top_price_only([a, b], CFG)[0][0]["key"] == "b"
    dnb2 = tl(3, "dnb", odds=1.50, q=0.90, d=0.90, push=0.25, ret=None)       # win q .65 -> p .70
    ou2 = tl(3, "ou", odds=1.40, q=0.80, d=0.80, ret=None)                     # p .80
    assert S.build_top([dnb2, ou2], CFG)[0][0]["key"] == "ou"


def test_top_rank_order_and_one_per_fixture():
    legs = [tl(1, "a", q=0.80, d=0.80, ret=None), tl(1, "b", q=0.82, d=0.82, ret=None),   # same fixture: b wins
            tl(2, "c", q=0.79, d=0.79, odds=1.30, ret=None),
            tl(3, "d", q=0.79, d=0.79, odds=1.30, rich=0.5, ret=None),                    # same p and value, less rich
            tl(4, "e", q=0.79, d=0.79, odds=1.35, ret=None)]                              # same p, higher value
    out, _ = S.build_top(legs, CFG)
    assert [r["key"] for r in out] == ["b", "e", "c", "d"]
    assert len(set(eids(out))) == len(out)


def test_top_is_a_maximum_not_a_quota():
    out, reason = S.build_top([tl(i, ret=None) for i in range(55)], CFG)
    assert len(out) == 40 and reason == ""
    out, reason = S.build_top([tl(i, ret=None) for i in range(7)], CFG)
    assert len(out) == 7 and "7 of max 40" in reason


def test_price_only_and_lottery_shadow():
    legs = [leg(1, "a", odds=1.10, p=0.95), leg(1, "b", odds=1.30, p=0.80), leg(2, "c", odds=3.00, p=0.33),
            leg(3, "d", odds=3.20, p=0.30), leg(4, "e", odds=1.50, p=0.66, senior=False)]
    out, _ = S.build_top_price_only(legs, CFG)
    assert [r["key"] for r in out] == ["b", "c"]
    assert S.build_lottery(legs, CFG) == S.build_top_price_only(legs, CFG)
    assert S.LOTTERY_META["book_by_default"] is False


def test_no_stale_map_skips():
    legs = [dict(tl(i, ret=None), p_hat_source="fail_open") for i in range(5)]
    assert len(S.build_top(legs, CFG)[0]) == 5
    assert len(S.build_lottery(legs, CFG)[0]) == 5
    out, reason = S.build_odds3([dict(r, evidence_ok=False) for r in legs], CFG)
    assert out == [] and "stale" not in reason


def _total(legs):
    return math.prod(r["odds"] for r in legs)


# ------------------------------------------------------------------ 3-odds
def _odds3_brute(legs, cfg):
    oc = cfg["odds3"]
    lo, hi = S._sub(cfg, "odds3")["leg_odds_min"], S._sub(cfg, "odds3")["leg_odds_max"]
    c = [r for r in legs if r["senior"] and r["evidence_ok"] and not r["dog_or_draw"] and lo <= r["odds"] <= hi]
    best = None
    for k in range(oc["min_legs"], oc["max_legs"] + 1):
        for combo in itertools.combinations(c, k):
            if len({r["eventId"] for r in combo}) < k:
                continue
            t = _total(combo)
            if oc["lo"] - 1e-9 <= t <= oc["hi"] + 1e-9:
                key = (sum(math.log(r["p_notlose"]) for r in combo), t)
                if best is None or key[0] > best[0] + 1e-12 or (abs(key[0] - best[0]) <= 1e-12 and t > best[1]):
                    best = key
    return best


@pytest.mark.parametrize("seed", range(30))
def test_odds3_optimal_against_brute_force(seed):
    rng = random.Random(100 + seed)
    noise = 0.0 if seed % 3 == 0 else 0.04          # every third instance: near-ties (same margin on every leg)
    legs = []
    for i in range(12):
        o = round(rng.uniform(1.05, 2.2), 2)
        legs.append(leg(i % 9, f"k{i}", odds=o, p=min(0.99, 0.95 / o + rng.uniform(-noise, noise)),
                        ev_ok=rng.random() > 0.1))
    best = _odds3_brute(legs, CFG)
    out, reason = S.build_odds3(legs, CFG)
    if best is None:
        assert out == [] and "multiply to 2.85-3.15" in reason
        return
    assert 3 <= len(out) <= 5 and len(set(eids(out))) == len(out)
    assert 2.85 - 1e-9 <= _total(out) <= 3.15 + 1e-9
    assert all(r["evidence_ok"] for r in out)
    assert sum(math.log(r["p_notlose"]) for r in out) == pytest.approx(best[0], abs=1e-9)
    assert _total(out) == pytest.approx(best[1], abs=1e-9)


def test_odds3_tie_prefers_higher_product_and_infeasible_reason():
    legs = [leg(1, "a", odds=1.45, p=0.7), leg(2, "b", odds=1.45, p=0.7), leg(3, "c", odds=1.40, p=0.7),
            leg(4, "d", odds=1.41, p=0.7)]
    out, _ = S.build_odds3(legs, CFG)       # every triple scores the same; 1.45*1.45*1.41 is the largest in band
    assert sorted(r["key"] for r in out) == ["a", "b", "d"]
    assert S.build_odds3([leg(i, odds=1.05) for i in range(6)], CFG)[0] == []


# ------------------------------------------------------------------ maths, refunds, bonus, note
def test_slip_maths_products_and_avg_return():
    legs = [leg(1, odds=1.5, p=0.7, p_mkt=0.65), leg(2, odds=2.0, p=0.55, p_mkt=0.5)]
    m = S.slip_maths_v6(legs)
    assert m["p_joint"] == pytest.approx(0.385)
    assert m["fair_joint"] == pytest.approx(0.325)
    assert m["total_odds"] == pytest.approx(3.0)
    assert m["avg_return"] == pytest.approx(0.385 * 3.0)
    assert m["maths_source"] == "engine-v6"
    assert S.slip_maths_v6([])["p_joint"] is None and S.honest_note(S.slip_maths_v6([])) == ""


def test_refunded_leg_keeps_slip_alive_with_smaller_payout():
    dnb = leg(1, "dnb", odds=1.8, p=0.80, push=0.25)       # win 0.55, refund 0.25, lose 0.20
    ou = leg(2, "ou", odds=1.5, p=0.70)
    m = S.slip_maths_v6([dnb, ou])
    assert m["p_joint"] == pytest.approx(0.80 * 0.70)       # the refund outcome still survives
    # exact expectation over every win/refund/lose outcome: a refund settles at odds 1.0
    exp = 0.0
    for a, pa in ((1.8, 0.55), (1.0, 0.25), (0.0, 0.20)):
        for b, pb in ((1.5, 0.70), (0.0, 0.30)):
            exp += pa * pb * a * b
    assert m["avg_return"] == pytest.approx(exp)
    assert m["avg_return"] < m["p_joint"] * m["total_odds"]
    assert m["n_push_legs"] == 1
    assert "refund shortens the payout" in S.honest_note(m)


def test_bonus_fields_and_note():
    legs = [leg(i, odds=1.25, p=0.82) for i in range(40)]
    m = S.slip_maths_v6(legs)
    assert m["bonus_rate"] == pytest.approx(1.62)
    assert m["bonus_multiplier"] == pytest.approx(sportybet_bonus.bonus_multiplier(
        [{"odds": 1.25, "tournament": None}] * 40))
    assert m["avg_return_with_bonus"] == pytest.approx(m["avg_return"] * 2.62)
    note = S.honest_note(m)
    assert "162% multi-bet bonus" in note and f"{m['avg_return_with_bonus'] - 1:+.0%}" in note
    cut = S.slip_maths_v6(legs[:-1] + [leg(99, odds=1.25, p=0.82, tournament="sr:tournament:1191")])
    assert cut["bonus_rate"] == pytest.approx(1.35)


def test_honest_note_without_bonus():
    m = {"p_joint": 0.25, "total_odds": 2.1, "avg_return": 0.52, "bonus_rate": 0.0}
    assert S.honest_note(m) == "pays ~2.1x · wins about 1 day in 4 · average return -48% of the stake"


# ------------------------------------------------------------------ determinism
def _rich_slate(seed=11):
    rng = random.Random(seed)
    legs = []
    fams = ["Goals O/U", "BTTS", "Corners Total", "FH/SH Goals", "1X2", "Team Goals"]
    for i in range(70):
        ko = f"2026-11-11T{10 + i % 12:02d}:00:00Z"
        sen = i % 7 != 0
        for j in range(4):
            o = round(rng.choice([rng.uniform(1.18, 1.30), rng.uniform(1.1, 2.6)]), 2)
            pp = round(min(0.97, 0.97 / o + rng.uniform(-0.03, 0.03)), 3)
            legs.append(leg(i, f"k{i}_{j}", odds=o, p=pp,
                            fam=fams[(i + j) % 6], ko=ko, senior=sen, dog=(j == 3 and i % 5 == 0),
                            ret=rng.choice([None, -0.02, -0.04]), d=round(min(0.99, pp + rng.uniform(-0.05, 0.08)), 3),
                            rich=rng.choice([0.0, 0.5, 1.0]), agree=rng.choice([2, 3, 4]), red=rng.choice([0, 0, 1])))
        legs += _ms(1000 + i, [0.2] + [0.08] * 10) if i < 5 else []
    return legs


BUILDERS = {
    "top": lambda L: S.build_top(L, CFG),
    "price_only": lambda L: S.build_top_price_only(L, CFG),
    "theme": lambda L: S.build_theme(L, "GOALS_ONLY", CFG),
    "ko": lambda L: S.build_ko(L, "EVENING_KO", S.median_ko([r["ko"] for r in L]), CFG),
    "nonsenior": lambda L: S.build_nonsenior(L, CFG),
    "multiscore": lambda L: S.build_multiscore(L, CFG),
    "lottery": lambda L: S.build_lottery(L, CFG),
    "odds3": lambda L: S.build_odds3(L, CFG),
}


@pytest.mark.parametrize("name", sorted(BUILDERS))
def test_builders_deterministic_and_order_independent(name):
    legs = _rich_slate()
    fn = BUILDERS[name]
    base = fn(legs)
    assert fn(list(legs)) == base
    for s in range(5):
        sh = list(legs)
        random.Random(s).shuffle(sh)
        out, reason = fn(sh)
        assert [(r["eventId"], r["key"]) for r in out] == [(r["eventId"], r["key"]) for r in base[0]]
        assert reason == base[1]
    if name in ("top", "price_only", "lottery", "odds3"):
        assert base[0], base[1]


def test_slip_maths_blended_p_field():
    legs = [tl(1, "a", odds=1.40, q=0.70, d=0.85, ret=None),
            tl(2, "ah", odds=1.60, q=0.80, d=0.80, push=0.20, ret=None)]
    top, _ = S.build_top(legs, CFG)
    pa = next(r["p"] for r in top if r["key"] == "a")              # (20*.70 + 10*.85)/30 = .75
    assert pa == pytest.approx(0.75)
    pah = next(r["p"] for r in top if r["key"] == "ah")            # win: (20*.60 + 10*.80)/30 = 2/3
    assert pah == pytest.approx(2 / 3)
    m = S.slip_maths_v6(top, p_field=S.MATHS_P_FIELD.get("PATTERN40", "p_notlose"))
    assert m["p_field"] == "p"
    assert m["p_joint"] == pytest.approx(0.75 * (2 / 3 + 0.20))     # survives on a win or a refund
    assert m["avg_return"] == pytest.approx((0.75 * 1.40) * (2 / 3 * 1.60 + 0.20))
    d = S.slip_maths_v6(top)                                       # default: the price chance
    assert d["p_field"] == "p_notlose" and d["p_joint"] == pytest.approx(0.70 * 0.80)
    assert "1 day in 2" in S.honest_note(m)                        # 1 / 0.65 -> 2
    assert S.MATHS_P_FIELD.get("LOTTERY", "p_notlose") == "p_notlose"
    assert S.MATHS_P_FIELD.get("TOP39", "p_notlose") == "p_notlose"          # decision 43: TOP39 is price-only
    with pytest.raises(ValueError):
        S.slip_maths_v6(top, p_field="q")


def test_odds3_big_card_of_short_prices():
    # 800 fixtures, almost every leg 1.02-1.10 (cost ratio favours them); a minority priced 1.20-1.80
    rng = random.Random(42)
    legs = []
    for i in range(800):
        for j in range(4):
            o = round(rng.uniform(1.02, 1.10), 2)
            legs.append(leg(i, f"s{i}_{j}", odds=o, p=min(0.995, 0.985 / o)))
        if i % 10 == 0:
            o = round(rng.uniform(1.20, 1.80), 2)
            legs.append(leg(i, f"m{i}", odds=o, p=0.96 / o))
    out, reason = S.build_odds3(legs, CFG)
    assert reason == "" and 3 <= len(out) <= 5
    assert 2.85 - 1e-9 <= _total(out) <= 3.15 + 1e-9
    assert len(set(eids(out))) == len(out)
    assert all(1.20 <= r["odds"] <= 1.80 for r in out)


def test_thin_and_no_stats_fixtures_stay_out_of_top_slips():
    legs = [tl(1, "ok", ret=None), dict(tl(2, "thin", ret=None), thin=True),
            dict(tl(3, "nostats", ret=None), no_stats=True),
            dict(tl(4, "women_thin", ret=None, senior=False), thin=True)]
    assert [r["key"] for r in S.build_top(legs, CFG)[0]] == ["ok"]
    assert [r["key"] for r in S.build_top_price_only(legs, CFG)[0]] == ["ok"]


def test_slip_maths_empty_slip_has_full_key_set():
    full = S.slip_maths_v6([leg(1)])
    for pf in ("p_notlose", "p"):
        m = S.slip_maths_v6([], p_field=pf)
        assert set(m) == set(full)
        assert m["p_field"] == pf and m["p_joint"] is None and m["maths_source"] == "engine-v6"
    assert S.honest_note(S.slip_maths_v6([])) == ""
    with pytest.raises(ValueError):
        S.slip_maths_v6([], p_field="q")


# ------------------------------------------------------------------ decision 45: themed-slip leg band
def test_themed_slips_use_the_leg_band():
    legs = [leg(1, "short", odds=1.19, p=0.97, fam="Goals O/U"), leg(2, "lo", odds=1.20, p=0.80, fam="Goals O/U"),
            leg(3, "hi", odds=3.00, p=0.32, fam="Goals O/U"), leg(4, "long", odds=3.01, p=0.31, fam="Goals O/U")]
    ns = [dict(r, senior=False) for r in legs]
    med = "2026-11-11T23:00:00Z"
    for out in (S.build_theme(legs, "GOALS_ONLY", CFG)[0], S.build_ko(legs, "MORNING_KO", med, CFG)[0],
                S.build_nonsenior(ns, CFG)[0]):
        assert sorted(r["key"] for r in out) == ["hi", "lo"]
    # a fixture whose likeliest leg is too short falls back to its best in-band leg
    two = [leg(5, "a", odds=1.03, p=0.96, fam="BTTS"), leg(5, "b", odds=1.40, p=0.70, fam="BTTS")]
    assert [r["key"] for r in S.build_theme(two, "BTTS_GG", CFG)[0]] == ["b"]
    # the band is config: theme.leg_odds_min / theme.leg_odds_max
    out, _ = S.build_theme(legs, "GOALS_ONLY", {"theme": {"leg_odds_min": 1.01, "leg_odds_max": 5.0}})
    assert len(out) == 4
    # Multiscore and 3-odds are not banded by it
    assert S.build_multiscore(_ms(9, [0.2] + [0.08] * 10), {"theme": {"leg_odds_max": 1.5}})[0]


def test_themed_slips_cap_at_40():
    legs = [leg(i, odds=1.5, p=0.6, fam="BTTS") for i in range(55)]
    out, reason = S.build_theme(legs, "BTTS_GG", CFG)
    assert len(out) == 40 and reason == ""


# ------------------------------------------------------------------ decision 46: selection-bias correction
def test_selection_k_lookup():
    maps = {"selection_k": {"TOP39": 1.24, "PATTERN40": 1.13}}
    assert S.selection_k_of(maps, "TOP39") == 1.24
    assert S.selection_k_of(maps, "TOP39_TOP10") == 1.24          # rung -> base kind
    assert S.selection_k_of(maps, "GOALS_ONLY") == 1.0
    assert S.selection_k_of(None, "TOP39") == 1.0 and S.selection_k_of({}, "TOP39") == 1.0
    fitted = {"selection_k": {"as_of": "2026-11-11", "prior_n": 200, "TOP39": {"k": 1.166, "k_raw": 1.236, "n": 480}}}
    assert S.selection_k_of(fitted, "TOP39") == 1.166                 # the fitter's record shape
    assert S.selection_k_of(fitted, "TOP39_TOP5") == 1.166


def test_selection_k_one_is_identity():
    legs = [leg(1, odds=1.5, p=0.7), leg(2, "dnb", odds=1.8, p=0.8, push=0.25)]
    assert S.slip_maths_v6(legs, selection_k=1.0) == dict(S.slip_maths_v6(legs), selection_k=1.0)
    assert S.leg_chances(legs[1]) == pytest.approx((0.8, 0.55))
    assert S.slip_maths_v6(legs)["selection_k"] == 1.0
    assert S.slip_maths_v6([], selection_k=1.24)["selection_k"] == 1.24


def test_selection_k_above_one_lowers_chance_and_return():
    legs = [leg(1, odds=1.5, p=0.70), leg(2, "dnb", odds=1.8, p=0.80, push=0.25)]
    base, m = S.slip_maths_v6(legs), S.slip_maths_v6(legs, selection_k=1.24)
    # q' = 1 - 1.24 * (1 - q): .70 -> .628, .80 -> .752 (win .752 - .25 = .502)
    assert m["p_joint"] == pytest.approx(0.628 * 0.752)
    assert m["avg_return"] == pytest.approx((0.628 * 1.5) * (0.502 * 1.8 + 0.25))
    assert m["p_joint"] < base["p_joint"] and m["avg_return"] < base["avg_return"]
    assert m["total_odds"] == base["total_odds"] and m["selection_k"] == 1.24
    assert S.leg_chances(legs[0], selection_k=1.24) == pytest.approx((0.628, 0.628))
    # blended Pattern 40 chance: p is a win chance, not-lose = p + push before the correction
    top, _ = S.build_top([tl(3, "x", q=0.80, d=0.80, ret=None)], CFG)
    pm = S.slip_maths_v6(top, p_field="p", selection_k=1.13)
    assert pm["p_joint"] == pytest.approx(1 - 1.13 * 0.2)


def test_selection_k_does_not_change_ranking():
    legs = [leg(i, p=0.6 + i / 100) for i in range(10)]
    out, _ = S.build_top_price_only(legs, CFG)
    assert [r["key"] for r in out] == [r["key"] for r in S.build_top_price_only(legs, CFG)[0]]
    assert "selection_k" not in out[0]


def test_pattern40_win_chance_floor_uses_corrected_chance():
    # decision 47: a Pattern 40 leg needs a corrected win chance of 60%+ (1 - k(1 - p))
    strong = tl(1, "strong", q=0.70, d=0.70, ret=None)
    weak = tl(2, "weak", odds=2.50, q=0.55, d=0.55, ret=None)
    keys = [r["key"] for r in S.build_top([strong, weak], CFG)[0]]
    assert keys == ["strong"]
    edge = tl(3, "edge", q=0.62, d=0.62, ret=None)
    assert [r["key"] for r in S.build_top([edge], CFG)[0]] == ["edge"]               # 62% passes at k = 1
    assert S.build_top([edge], CFG, selection_k=1.2)[0] == []                       # 1 - 1.2 * 0.38 = 54.4%
    off = {"top": dict(CFG["top"], pattern_min_p_win=0)}
    assert [r["key"] for r in S.build_top([weak], off)[0]] == ["weak"]               # floor is configurable
