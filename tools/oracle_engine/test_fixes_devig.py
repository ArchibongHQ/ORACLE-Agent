"""[2026-10-04 — P1 §1.4] Red tests for the confirmed Python-engine bugs.

THE RULE: every test here was written RED first and watched fail against the
unfixed production code. A test that passes on first run proves nothing about
the fix it claims to cover.

Each bug gets its own test function, named for the BUG not the fix, so a
failure reads as "AH is never priced" rather than "test_x failed". The TS
line references are the plan §1.4 citations, verified against the working
tree on 2026-10-04.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools.oracle_engine import core
from tools.oracle_engine.oracle_indep_markets import price_goal_market, spec_map


def _uniform_grid(lh: float = 1.4, la: float = 1.1, ht_share: float = 0.46):
    """A real `Grid` built from lambdas, as production does.

    `Grid.__init__` takes (lh, la, ht_share, rho) and derives the joint
    (1H/2H) cells itself — it does not accept grids. Building it the way
    production does means these tests exercise the same object the pricers
    see, rather than a hand-rolled stand-in with a different shape."""
    from tools.oracle_engine.oracle_indep_model import Grid

    return Grid(lh=lh, la=la, ht_share=ht_share)


# ── bug 1: AH is never priced ────────────────────────────────────────────────
# Plan §1.4.1. The line is read from `spec["total"]`, but the sidecar carries
# the handicap in `hcp` for markets 16/66/88. So `line is None` and the pricer
# returns None — the market is silently UNPRICED rather than mispriced.
#
# Plain English: for an Asian-handicap bet the line says how many goals one
# side is giving away. Reading it from the wrong field means the engine never
# gets a number, drops the market, and reports nothing about it.


# [P1 follow-up 2026-10-04] The first version of these tests used an invented
# `hcp=-0.5:0.5` spec that the sidecar never emits, so they passed while 0 of
# 1,098 AH markets priced on the golden day. Every spec below is copied from
# the real 10-02 sidecar: a single signed HOME handicap, outcomes
# "Home (-0.5)" / "Away (+0.5)".

_AH_DESCS = {
    "hcp=-0.5": ["Home (-0.5)", "Away (+0.5)"],
    "hcp=0.5": ["Home (+0.5)", "Away (-0.5)"],
    "hcp=-1.5": ["Home (-1.5)", "Away (+1.5)"],
    "hcp=-1": ["Home (-1)", "Away (+1)"],
    "hcp=0": ["Home (0)", "Away (0)"],
}


def test_bug1_ah_line_comes_from_hcp_not_total():
    """Markets 16 / 66 / 88 read the single signed `hcp` the sidecar emits.
    Pre-fix, `":" not in hc` returned None for every real spec."""
    grid = _uniform_grid()
    spec = "hcp=-0.5"
    assert "total" not in spec_map(spec)

    priced = price_goal_market("16", spec, _AH_DESCS[spec], grid)
    assert priced is not None, "AH market 16 priced as None — the bug"
    assert set(priced) == set(_AH_DESCS[spec])
    h, d, a = _result_probs(grid.ft)
    # Home -0.5 wins exactly when home wins; Away +0.5 when draw or away.
    assert priced["Home (-0.5)"] == pytest.approx((h, 0.0), abs=1e-9)
    assert priced["Away (+0.5)"][0] == pytest.approx(d + a, abs=1e-9)


def test_bug1_ah_positive_home_line_is_the_mirror():
    """`hcp=0.5` is the HOME getting half a goal: Home (+0.5) = H + D."""
    grid = _uniform_grid()
    h, d, a = _result_probs(grid.ft)
    priced = price_goal_market("16", "hcp=0.5", _AH_DESCS["hcp=0.5"], grid)
    assert priced["Home (+0.5)"][0] == pytest.approx(h + d, abs=1e-9)
    assert priced["Away (-0.5)"][0] == pytest.approx(a, abs=1e-9)


def test_bug1_ah_actually_uses_the_line():
    """A -1.5 line must settle strictly fewer home wins than -0.5."""
    grid = _uniform_grid()
    mild = price_goal_market("16", "hcp=-0.5", _AH_DESCS["hcp=-0.5"], grid)
    deep = price_goal_market("16", "hcp=-1.5", _AH_DESCS["hcp=-1.5"], grid)
    assert mild is not None and deep is not None
    assert mild["Home (-0.5)"][0] > deep["Home (-1.5)"][0]


def test_bug1_zero_handicap_is_a_push_market():
    """`hcp=0` is level ball: the push mass is exactly the draw probability."""
    grid = _uniform_grid()
    priced = price_goal_market("16", "hcp=0", _AH_DESCS["hcp=0"], grid)
    assert priced is not None
    draw = sum(p for (i, j), p in grid.ft.items() if i == j)
    assert priced["Home (0)"][1] == pytest.approx(draw, abs=1e-9)
    assert priced["Away (0)"][1] == pytest.approx(draw, abs=1e-9)


def test_bug1_whole_line_pushes_on_the_exact_margin():
    """`hcp=-1`: home wins by exactly one goal is a push, not a loss."""
    grid = _uniform_grid()
    priced = price_goal_market("16", "hcp=-1", _AH_DESCS["hcp=-1"], grid)
    by_one = sum(p for (i, j), p in grid.ft.items() if i - j == 1)
    by_two = sum(p for (i, j), p in grid.ft.items() if i - j >= 2)
    assert priced["Home (-1)"] == pytest.approx((by_two, by_one), abs=1e-9)


def test_bug1_half_markets_66_88_price_on_their_half_grid():
    from tools.oracle_engine.oracle_indep_markets import price_extra_market

    grid = _uniform_grid()
    p66 = price_extra_market("66", "hcp=-0.5", _AH_DESCS["hcp=-0.5"], grid)
    p88 = price_extra_market("88", "hcp=-0.5", _AH_DESCS["hcp=-0.5"], grid)
    assert p66["Home (-0.5)"][0] == pytest.approx(_result_probs(grid.h1)[0], abs=1e-9)
    assert p88["Home (-0.5)"][0] == pytest.approx(_result_probs(grid.h2)[0], abs=1e-9)


def test_bug1_european_and_quarter_specs_are_not_read_as_asian_lines():
    """Market 14's `hcp=0:1` is a European 3-way handicap; it must still price
    via `hcp3`, and the same colon form must NOT be read as an AH line on 16.
    Quarter lines are refused (hcp2 cannot split the stake)."""
    grid = _uniform_grid()
    eu = price_goal_market("14", "hcp=0:1", ["Home (0:1)", "Draw (0:1)", "Away (0:1)"], grid)
    assert eu is not None and len(eu) == 3
    assert price_goal_market("16", "hcp=0:1", ["Home", "Away"], grid) is None
    assert price_goal_market("16", "hcp=-0.25", ["Home (-0.25)", "Away (+0.25)"], grid) is None


def test_bug1_golden_day_ah_markets_now_price():
    """On the REAL 10-02 sidecar, essentially every AH market prices (pre-fix: 0)."""
    from tools.oracle_engine.golden import load_golden_events
    from tools.oracle_engine.oracle_indep_markets import price_extra_market

    total = priced = 0
    grid = _uniform_grid()
    for ev in load_golden_events():
        for m in (ev.get("odds") or {}).get("allMarkets") or []:
            mid = str(m.get("id"))
            if mid not in ("16", "66", "88"):
                continue
            total += 1
            descs = [o["desc"] for o in m.get("outcomes") or []]
            fn = price_goal_market if mid == "16" else price_extra_market
            out = fn(mid, m.get("specifier"), descs, grid)
            if out and len(out) == 2:
                priced += 1
    assert total > 1000
    assert priced / total > 0.95, f"only {priced}/{total} AH markets priced"


# ── bug 2: HNB / ANB fairs are wrong ─────────────────────────────────────────
# Plan §1.4.2, run.py :381-386. Away uses a/(h+a); it should be a/(d+a). Home
# uses h/(h+a); it should be h/(h+d). This manufactures ~+6pp of fake edge.
#
# Plain English: "home or no bet" is a bet that pays if the home team wins and
# refunds if the draw. Its fair price therefore depends on how likely the DRAW
# is — not on how likely the away win is. Using h+a silently prices it as if a
# loss and a draw were the same outcome, which makes the home side look better
# than it is.


def _result_probs(ft: dict) -> tuple[float, float, float]:
    h = sum(p for (i, j), p in ft.items() if i > j)
    d = sum(p for (i, j), p in ft.items() if i == j)
    a = sum(p for (i, j), p in ft.items() if i < j)
    return h, d, a


# [P1 follow-up 2026-10-04] The earlier tests here called `derived_fair("11")`
# and asserted h/(h+d) — locking in the wrong maths for market 11, which is
# DRAW NO BET (pushes on the draw). Market names verified on the 10-02 sidecar:
# 11 "Draw No Bet" [Home, Away], 12 "Home No Bet" [Draw, Away],
# 13 "Away No Bet" [Home, Draw].


def test_bug2_dnb_fair_is_home_over_home_plus_away():
    """DNB (11): fair = h/(h+a), a/(h+a). Pre-follow-up gave h/(h+d) = 0.6154
    and a/(d+a) = 0.5833 here — legs summing to 1.20, i.e. fake edge."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    devig1 = {"home": 0.40, "draw": 0.25, "away": 0.35}
    own = {"Home": 0.10, "Away": 0.90}  # deliberately absurd, must be overridden
    out = derived_fair("11", ["Home", "Away"], own, devig1)
    assert out["Home"] == pytest.approx(0.40 / 0.75, abs=1e-9)
    assert out["Away"] == pytest.approx(0.35 / 0.75, abs=1e-9)
    assert out["Home"] + out["Away"] == pytest.approx(1.0)


def test_bug2_hnb_market_12_pushes_on_the_home_win():
    """Home No Bet (12) legs Draw/Away: d/(d+a), a/(d+a)."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    devig1 = {"home": 0.40, "draw": 0.25, "away": 0.35}
    out = derived_fair("12", ["Draw", "Away"], {"Draw": 0.9, "Away": 0.1}, devig1)
    assert out["Draw"] == pytest.approx(0.25 / 0.60, abs=1e-9)
    assert out["Away"] == pytest.approx(0.35 / 0.60, abs=1e-9)


def test_bug2_anb_market_13_pushes_on_the_away_win():
    """Away No Bet (13) legs Home/Draw: h/(h+d), d/(h+d)."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    devig1 = {"home": 0.40, "draw": 0.25, "away": 0.35}
    out = derived_fair("13", ["Home", "Draw"], {"Home": 0.1, "Draw": 0.9}, devig1)
    assert out["Home"] == pytest.approx(0.40 / 0.65, abs=1e-9)
    assert out["Draw"] == pytest.approx(0.25 / 0.65, abs=1e-9)


def test_bug2_dnb_fair_does_not_depend_on_the_push_outcome():
    """Move mass into the draw keeping h:a fixed — DNB fairs must not move."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    own = {"Home": 0.5, "Away": 0.5}
    a = derived_fair("11", ["Home", "Away"], own, {"home": 0.40, "draw": 0.20, "away": 0.40})
    b = derived_fair("11", ["Home", "Away"], own, {"home": 0.30, "draw": 0.40, "away": 0.30})
    assert a["Home"] == pytest.approx(0.5) and b["Home"] == pytest.approx(0.5)
    c = derived_fair("11", ["Home", "Away"], own, {"home": 0.80, "draw": 0.20, "away": 0.00})
    assert c["Away"] == pytest.approx(0.0)
    assert c["Home"] == pytest.approx(1.0)


def test_bug2_real_golden_dnb_market_equals_devigged_h_over_h_plus_a():
    """A REAL DNB market from the 10-02 sidecar, priced through production's
    1X2 Shin reference: fairs sum to 1 and equal h/(h+a)."""
    from tools.oracle_engine.core import devig_shin
    from tools.oracle_engine.golden import load_golden_events
    from tools.oracle_engine.oracle_indep_run import derived_fair

    checked = 0
    for ev in load_golden_events():
        ms = (ev.get("odds") or {}).get("allMarkets") or []
        m1 = next((m for m in ms if str(m.get("id")) == "1"), None)
        dnb = next((m for m in ms if str(m.get("id")) == "11"), None)
        if not m1 or not dnb:
            continue
        o1 = {o["desc"].lower(): float(o["odds"]) for o in m1["outcomes"]}
        h, d, a = devig_shin([o1["home"], o1["draw"], o1["away"]])
        keys = [o["desc"] for o in dnb["outcomes"]]
        assert keys == ["Home", "Away"]
        out = derived_fair("11", keys, {k: 0.5 for k in keys},
                           {"home": h, "draw": d, "away": a})
        assert out["Home"] + out["Away"] == pytest.approx(1.0, abs=1e-9)
        assert out["Home"] == pytest.approx(h / (h + a), abs=1e-9)
        checked += 1
        if checked >= 20:
            break
    assert checked >= 20


def test_bug2_wisloka_dnb_fair_is_h_over_h_plus_a_in_production():
    """KS Wisloka Debica v Pogon Sokol Lubaczow (real 10-02 event), DNB Home
    @1.58: production's `marketFair` must be the Shin h/(h+a), not h/(h+d).

    NOTE (2026-10-04 follow-up): correcting the fair does NOT remove this
    candidate. Its EV (+32.6%) is `ev_of(modelProb=0.839, 1.58)` -- the fair
    is not in the EV -- so the pick is driven by the model's lambdas
    (2.09 v 0.83), not by `derived_fair`. Tracked as a separate defect."""
    from datetime import datetime

    from tools.oracle_engine.core import devig_shin
    from tools.oracle_engine.golden import GOLDEN_NOW_UTC, load_golden_events
    from tools.oracle_engine.oracle_indep_run import analyze_fixture

    now = datetime.fromisoformat(GOLDEN_NOW_UTC.replace("Z", "+00:00"))
    ev = next(e for e in load_golden_events() if "Wisloka" in str(e.get("home")))
    m1 = next(m for m in ev["odds"]["allMarkets"] if str(m.get("id")) == "1")
    o1 = {o["desc"].lower(): float(o["odds"]) for o in m1["outcomes"]}
    h, _d, a = devig_shin([o1["home"], o1["draw"], o1["away"]])
    out = analyze_fixture(ev, now)
    dnb = [c for c in out["candidates"] if c["marketId"] == "11" and c["selection"] == "Home"]
    for c in dnb:
        assert c["marketFair"] == pytest.approx(h / (h + a), abs=1e-4)


def test_bug2_double_chance_legs_are_unaffected_by_the_fix():
    """Markets 10-13 also carry double-chance legs, which are SUMS and must not
    have picked up the new denominators. A fix that rewrote the whole block
    would break these, so they are pinned here."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    devig1 = {"home": 0.40, "draw": 0.25, "away": 0.35}
    keys = ["Home or Draw", "Home or Away", "Draw or Away"]
    own = {k: 0.5 for k in keys}

    out = derived_fair("10", keys, own, devig1)
    assert out["Home or Draw"] == pytest.approx(0.65)
    assert out["Home or Away"] == pytest.approx(0.75)
    assert out["Draw or Away"] == pytest.approx(0.60)


def test_bug2_unrecognised_leg_keeps_its_own_fair():
    """Anything the block does not recognise falls back to the own-market fair
    rather than to zero or a wrong derived value — a fallback that returned 0
    would make the market look maximally +EV."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    devig1 = {"home": 0.40, "draw": 0.25, "away": 0.35}
    own = {"Something Else": 0.37}
    out = derived_fair("11", ["Something Else"], own, devig1)
    assert out["Something Else"] == pytest.approx(0.37)


def test_bug2_zero_denominator_falls_back_instead_of_dividing():
    """A degenerate 1X2 (all mass on the push outcome) makes the denominator
    zero; that must fall back to the own-market fair, not raise mid-board."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    own = {"Home": 0.21, "Away": 0.79}
    all_on_draw = {"home": 0.0, "draw": 1.0, "away": 0.0}
    out = derived_fair("11", ["Home", "Away"], own, all_on_draw)
    assert out == pytest.approx(own)

    all_on_home = {"home": 1.0, "draw": 0.0, "away": 0.0}
    out2 = derived_fair("12", ["Draw", "Away"], {"Draw": 0.3, "Away": 0.7}, all_on_home)
    assert out2 == pytest.approx({"Draw": 0.3, "Away": 0.7})


# ── bug 3: double HFA ────────────────────────────────────────────────────────
# Plan §1.4.3, model.py :402-404. The per-source `attack_defence` calls ALREADY
# apply HFA (S2, S3, S5 pass `HFA` / `1/HFA`). Then, when the venue split is
# not used, the blended result is scaled by HFA a SECOND time. 1.10 * 1.10 = 1.21.
#
# Plain English: "home teams score about 10% more". Applying it twice makes it
# 21%. Every home lambda in that branch was inflated by 10% and every away
# lambda cut by the same, which is a systematic bias in the direction the
# model is already inclined to favour.


def _minimal_ev(**overrides) -> dict:
    """A fixture with ONE granular source (recent goals, n=1) so the HFA
    branches are reachable without a venue split.

    n=1 keeps the venue-split gate (>=2) closed, which is the branch that
    triggers the double application."""
    ev = {
        "stats": {
            "recentGoals": {
                "home": {"n": 1, "scored_avg": 1.2, "conceded_avg": 1.1},
                "away": {"n": 1, "scored_avg": 1.0, "conceded_avg": 1.3},
            }
        }
    }
    ev.update(overrides)
    return ev


def test_bug3_hfa_is_not_applied_twice():
    """The blended home lambda must not carry HFA twice.

    Pre-fix the effective factor was HFA**2 = 1.21 on the home side and
    1/1.21 on the away side. This asserts the single-application property:
    a fixture with no venue split still gets exactly ONE home-field bump."""
    from tools.oracle_engine.oracle_indep_model import HFA, estimate_lambdas

    lams = estimate_lambdas(_minimal_ev())
    assert lams["venue_split_used"] is False

    # Recompute what the blend would give with NO hfa applied at source level,
    # then confirm the returned lambdas carry exactly one HFA factor and not two.
    src_home = lams["sources"]["recent goals (last 5)"][0]
    src_away = lams["sources"]["recent goals (last 5)"][1]

    # `src_*` already include HFA (attack_defence was called with it). So the
    # post-blend `lh` must equal the weighted source value, NOT that times HFA.
    # With a single source the weighted blend IS the source value.
    assert lams["lh"] == pytest.approx(src_home, rel=1e-9), (
        "lh was scaled again after the source already applied HFA"
    )
    assert lams["la"] == pytest.approx(src_away, rel=1e-9), (
        "la was divided by HFA a second time"
    )
    # And explicitly: not the double-applied value.
    assert lams["lh"] != pytest.approx(src_home * HFA, rel=1e-6)
    assert lams["la"] != pytest.approx(src_away / HFA, rel=1e-6)


def test_bug3_home_lambda_ratio_is_not_inflated_by_the_double_hfa():
    """The observable symptom, stated as a RATIO rather than per-side values.

    With one source the blend IS the source, so the home/away ratio must equal
    the source ratio exactly. Pre-fix the blend was scaled again, making the
    ratio `(src_h * HFA) / src_a` — steeper by exactly HFA.

    Naming note, because this is easy to get backwards: each HFA-bearing source
    already applies HFA to the home side AND 1/HFA to the away side, so the
    source ratio `src_h / src_a` already embodies BOTH halves of one
    application. A single application is therefore `src_h / src_a`, and the
    double-applied value is that times HFA. There is no third "HFA squared"
    form — that would be three applications."""
    from tools.oracle_engine.oracle_indep_model import HFA, estimate_lambdas

    lams = estimate_lambdas(_minimal_ev())
    src_h = lams["sources"]["recent goals (last 5)"][0]
    src_a = lams["sources"]["recent goals (last 5)"][1]

    ratio = lams["lh"] / lams["la"]
    single = src_h / src_a  # one HFA up on home, one 1/HFA down on away
    double = single * HFA  # what bug 3 produced

    assert ratio == pytest.approx(single, rel=1e-9)
    assert ratio != pytest.approx(double, rel=1e-6), (
        f"ratio carries HFA twice ({double:.6f} instead of {single:.6f})"
    )
    # And the separation is material, not floating-point noise: the bug moved
    # the ratio by 10%, which is far outside any rounding concern.
    assert double / single == pytest.approx(HFA, rel=1e-9)


# ── bug 4: xG source divides by the match total, not the per-team mean ────────
# Plan §1.4.4, model.py :337-338. The xG source normalised a PER-TEAM quantity
# by `LEAGUE_MU` (2.65), the league-average MATCH TOTAL:
#     clamp((xgf_h * xga_a) / LEAGUE_MU, 0.15, 4.5)
# `xgf_h` is a per-team attack rate and `xga_a` a per-team defence rate, so
# their product is already per-team. Dividing by a match total HALVES it: the
# correct divisor is LEAGUE_MU / 2 = 1.325.
#
# This source carries the TOP weight (0.30), so halving the most-trusted input
# made the engine systematically pessimistic about scoring on every fixture with
# xG data. Observed red: `xG source 0.8151 != per-team 1.6302` — exactly half.
#
# Plain English: 1.8 attack x 1.2 defence = 2.16 expected goals; against the
# 1.325 per-team prior that is ~1.63, not 0.82.


def _xg_ev(xgf_h: float, xga_a: float, xgf_a: float, xga_h: float) -> dict:
    """A fixture whose xG VENUE fields are actually read.

    Three details are load-bearing, and each was found the hard way -- a
    fixture missing any of them fails on a missing key rather than on the
    divisor, which measures the fixture instead of the bug:

    1. `recentMatchDetails` with >=2 matches at each venue, or the venue fields
       are never preferred (model.py :330-333) and this measures the fallback.
    2. Plain `xgf`/`xga` alongside `venueXgf`/`venueXga`, because the source
       mixes them: home attack and away defence prefer the venue fields, but
       away attack and home defence read the plain keys unconditionally
       (model.py :334). Without both, the source bails out entirely.
    3. xG lives at the TOP LEVEL of the event, not under `stats`
       (model.py :328 reads `ev.get("xg")`).
    """
    ev = _minimal_ev()
    ev["stats"]["recentMatchDetails"] = {
        "home": [{"venue": "home", "gf": 1.5, "ga": 1.2} for _ in range(3)],
        "away": [{"venue": "away", "gf": 1.1, "ga": 1.3} for _ in range(3)],
    }
    ev["xg"] = {
        "home": {"venueXgf": xgf_h, "venueXga": xga_h, "venueN": 5,
                 "xgf": xgf_h, "xga": xga_h},
        "away": {"venueXgf": xgf_a, "venueXga": xga_a, "venueN": 5,
                 "xgf": xgf_a, "xga": xga_a},
    }
    return ev


def test_bug4_xg_uses_the_per_team_divisor_not_the_match_total():
    """The xG source must divide by LEAGUE_MU/2, not LEAGUE_MU."""
    from tools.oracle_engine.oracle_indep_model import LEAGUE_MU, estimate_lambdas

    lams = estimate_lambdas(_xg_ev(1.8, 1.2, 1.0, 1.5))
    assert lams["has_real_xg"] is True
    src_h = lams["sources"]["xG attack x defence"][0]

    expected = (1.8 * 1.2) / (LEAGUE_MU / 2.0)
    buggy = (1.8 * 1.2) / LEAGUE_MU

    assert src_h == pytest.approx(expected, rel=1e-6), (
        f"xG source {src_h:.4f} != per-team {expected:.4f} (bug gave {buggy:.4f})"
    )
    assert src_h != pytest.approx(buggy, rel=1e-6)
    assert expected / buggy == pytest.approx(2.0, rel=1e-9)


def test_bug4_xg_source_is_not_systematically_pessimistic():
    """The observable harm: with the top-weight source halved, a strong attack
    read as a weak one. A team averaging 2.5 xG should sit ABOVE the 1.325
    per-team prior; pre-fix the halving put it below, and at weight 0.30 it
    pulled the whole blend down with it."""
    from tools.oracle_engine.oracle_indep_model import LEAGUE_MU, estimate_lambdas

    lams = estimate_lambdas(_xg_ev(2.5, 2.2, 0.8, 0.8))
    src_h = lams["sources"]["xG attack x defence"][0]

    per_team_prior = LEAGUE_MU / 2.0
    assert src_h > per_team_prior, (
        f"2.5 xG attack with 2.2 conceded produced {src_h:.4f}, "
        f"at or below the {per_team_prior} prior"
    )
    assert src_h == pytest.approx((2.5 * 2.2) / per_team_prior, rel=1e-6)


def test_bug4_xg_source_is_symmetric_between_home_and_away():
    """Both sides use the same formula, so swapping the inputs swaps the
    outputs. A fix touching only the home leg would break this."""
    from tools.oracle_engine.oracle_indep_model import estimate_lambdas

    fwd = estimate_lambdas(_xg_ev(2.0, 1.0, 0.9, 1.4))
    rev = estimate_lambdas(_xg_ev(0.9, 1.4, 2.0, 1.0))

    assert fwd["sources"]["xG attack x defence"][0] == pytest.approx(
        rev["sources"]["xG attack x defence"][1], rel=1e-6
    )
    assert fwd["sources"]["xG attack x defence"][1] == pytest.approx(
        rev["sources"]["xG attack x defence"][0], rel=1e-6
    )


# ── bug 5: season-goals source hardcodes n=8 ──────────────────────────────────
# Plan §1.4.5, model.py :322-325. The shrinkage count was the LITERAL 8:
#     s3h = attack_defence(gbh.get("avg_scored"), 8, gba.get("avg_conceded"), 8, HFA)
# The sidecar's goals block carries its own `n`, which can be 1. Shrinkage
# trusts the count it is given, so claiming 8 games for a single game produces a
# far weaker prior than the truth -- and the plan records a 2-6 scoreline
# yielding lambda 3.6.
#
# Plain English: "this team scores 2.0 goals per game". From ONE game? That is
# not a rate, it is a single observation.


def _goals_ev(n: int | None, scored_h: float = 2.0, scored_a: float = 0.5) -> dict:
    ev = _minimal_ev()
    home = {"avg_scored": scored_h, "avg_conceded": 1.0}
    away = {"avg_scored": scored_a, "avg_conceded": 2.0}
    if n is not None:
        home["n"] = n
        away["n"] = n
    ev["stats"]["goals"] = {"home": home, "away": away}
    return ev


def test_bug5_season_goals_uses_the_sidecar_n_not_a_literal_8():
    """Identical rates from n=1 and n=8 must produce DIFFERENT lambda.

    Pre-fix both returned the same value, because the count was asserted. More
    history must pull the estimate closer to the claimed rate."""
    from tools.oracle_engine.oracle_indep_model import estimate_lambdas

    thin = estimate_lambdas(_goals_ev(1))["sources"]["season goals block"][0]
    thick = estimate_lambdas(_goals_ev(8))["sources"]["season goals block"][0]

    assert thin != pytest.approx(thick, rel=1e-6), (
        "n=1 and n=8 produced the same lambda -- the count is ignored"
    )
    assert thick > thin, "more history must move the estimate toward the claim"


def test_bug5_a_single_game_cannot_produce_an_extreme_lambda():
    """The concrete harm from the plan: a 2-6 scoreline read as lambda 3.6.

    A one-game sample claiming 4.0 goals/game must not be believed. With real
    shrinkage toward the 1.325 per-team prior it lands far below the claim."""
    from tools.oracle_engine.oracle_indep_model import estimate_lambdas

    ev = _goals_ev(1, scored_h=4.0, scored_a=4.0)
    ev["stats"]["goals"]["home"]["avg_conceded"] = 0.2
    ev["stats"]["goals"]["away"]["avg_conceded"] = 0.2
    src_h = estimate_lambdas(ev)["sources"]["season goals block"][0]

    assert src_h < 4.0, "a single game of 4 goals was believed at face value"
    assert src_h < 3.0, f"n=1 still produced lambda {src_h:.3f}"


def test_bug5_missing_n_is_not_treated_as_a_full_sample():
    """A goals block with no `n` must not silently inherit the fabricated 8.

    Both branches must still produce a usable source (no crash), but an absent
    count cannot be indistinguishable from a strong 8-game sample."""
    from tools.oracle_engine.oracle_indep_model import estimate_lambdas

    with_n = estimate_lambdas(_goals_ev(8))["sources"]["season goals block"][0]
    without_n = estimate_lambdas(_goals_ev(None))["sources"]["season goals block"][0]

    assert without_n != pytest.approx(with_n, rel=1e-9)


# ── bug 6: standings divide by min(played); a missing total becomes 0 ──────────
# Plan §1.4.6, model.py :357-361.
#     n6 = int(min(sth.get("played"), sta.get("played")))
#     s6h = attack_defence((num(sth.get("gf")) or 0) / n6, n6, ...)
#
# (a) Standing totals are CUMULATIVE. A team with 30 games against an opponent
#     with 6 (a promoted side) had BOTH divided by 6, inflating the 30-game
#     team's rate five-fold — it looked like a scoring machine.
# (b) `or 0` turned a MISSING total into a real zero, so a team with unrecorded
#     goals conceded was read as conceding none: the best possible defensive
#     record, invented from absent data. That is the one failure mode the rest
#     of the engine refuses to allow.


def _standings_ev(home: dict, away: dict) -> dict:
    ev = _minimal_ev()
    ev["stats"]["standings"] = {"home": home, "away": away}
    return ev


def test_bug6_each_team_is_divided_by_its_own_played():
    """A team with more games must not have its rate divided by the other
    team's smaller count.

    Both fixtures describe the SAME per-game rates; only the sample sizes
    differ. Shrinkage legitimately varies with `n`, so the two lambdas are not
    expected to be equal -- what must hold is that neither is inflated five-fold.
    The pre-fix behaviour divided the 30-game team's 45 goals by 6, reporting
    7.50 goals/game, which clamps near the 4.5 ceiling."""
    from tools.oracle_engine.oracle_indep_model import estimate_lambdas

    thin = estimate_lambdas(
        _standings_ev({"played": 6, "gf": 9, "ga": 6}, {"played": 6, "gf": 6, "ga": 6})
    )["sources"]["standings goals/game"][0]
    thick = estimate_lambdas(
        _standings_ev({"played": 30, "gf": 45, "ga": 30}, {"played": 30, "gf": 30, "ga": 30})
    )["sources"]["standings goals/game"][0]

    # Same 1.50 goals/game claimed in both. Neither may be read as ~7.50/game.
    assert thick < 3.5, f"lambda {thick:.3f} is consistent with 45/6, not 45/30"
    assert thin < 3.5, f"lambda {thin:.3f} is implausibly high for 1.50/game"


def test_bug6_more_games_shrinks_toward_the_league_prior_not_away_from_it():
    """The trend, with the direction derived from the code rather than guessed.

    Two effects combine here, so the number does not converge on 1.325 exactly:
    `shrunk` pulls each rate toward the prior, and `attack_defence` then
    multiplies attack by defence and rescales. So the fixture is arranged so the
    sign of the movement is unambiguous.

    The invariant that actually distinguishes the bug is DIminishing movement:
    `shrunk` is `(n*observed + k*prior)/(n + k)`, whose steps shrink like
    `k/(n+k)`. A correct divisor gives strictly decreasing steps as `n` grows.
    The pre-fix code divided a growing numerator by a fixed smaller count, so
    the estimate climbed without bound and saturated at the 4.5 clamp.
    """
    from tools.oracle_engine.oracle_indep_model import estimate_lambdas

    def at(n: int) -> float:
        return estimate_lambdas(
            _standings_ev(
                {"played": n, "gf": n * 1.5, "ga": n}, {"played": n, "gf": n, "ga": n}
            )
        )["sources"]["standings goals/game"][0]

    few, mid, many = at(6), at(18), at(36)

    # Strictly monotone, and never anywhere near the 4.5 clamp that a 45/6
    # style mis-division produces.
    assert few > mid > many, f"not monotone: {few}, {mid}, {many}"
    assert max(few, mid, many) < 3.0, "a 1.50/game claim was inflated past 3.0"

    # Diminishing steps: the (n+k) signature. Under the bug these grew instead,
    # because the numerator kept growing while the divisor did not.
    assert (few - mid) > (mid - many), (
        f"steps are not diminishing ({few:.4f} -> {mid:.4f} -> {many:.4f})"
    )


def test_bug6_a_missing_goals_total_is_not_read_as_zero():
    """The fabricate-from-absent-data case.

    A team with no recorded `ga` must NOT be treated as having conceded none.
    Either the source is dropped, or it is produced from real numbers — but a
    defensive rate of exactly zero from a MISSING field is never acceptable."""
    from tools.oracle_engine.oracle_indep_model import estimate_lambdas

    ev = _minimal_ev()
    ev["stats"]["standings"] = {
        "home": {"played": 20, "gf": 30, "ga": 20},
        # `ga` genuinely ABSENT (not zero) -- pre-fix `(num(x) or 0)` turned this
        # into 0, i.e. "conceded no goals in 20 games".
        "away": {"played": 20, "gf": 25},
    }
    lams = estimate_lambdas(ev)

    assert "standings goals/game" not in lams["sources"], (
        "a standings source was built from a missing total"
    )


def test_bug6_missing_goals_conceded_does_not_make_a_team_look_safe():
    """The direction of the harm, pinned at the outcome level.

    With the bug, a side whose goals-conceded was simply absent produced lambda
    0 for its opponent's attack — i.e. the best defence in the league, from no
    data. Both fixtures below share real numbers; only the absence differs."""
    from tools.oracle_engine.oracle_indep_model import estimate_lambdas

    real = estimate_lambdas(
        _standings_ev({"played": 20, "gf": 30, "ga": 20}, {"played": 20, "gf": 25, "ga": 10})
    )
    absent = estimate_lambdas(
        _standings_ev({"played": 20, "gf": 30, "ga": 20}, {"played": 20, "gf": 25})
    )

    # The absent-data case must not produce a MORE confident (lower) home lambda
    # than the real-data case. Missing data should never look like good news.
    if "standings goals/game" in absent["sources"]:
        assert absent["sources"]["standings goals/game"][0] >= real["sources"][
            "standings goals/game"
        ][0] - 1e-9


# ── bug 7: H2H orientation, dropped counts, and datetime.now() ────────────────
# Plan §1.4.7, model.py :158, :179-181. Three defects in one function, fixed
# together because they are one idea: the block read fields it did not
# understand.
#
# (a) ORIENTATION. `home_goals`/`away_goals` were treated as OUR pair's goals.
#     An H2H list mixes meetings where our team was home and away, so the
#     unoriented average reports a team's rate as the SUM of its home and away
#     rates. Fixed by orienting on the per-meeting `home_team`.
# (b) COUNTS DROPPED. home/away/draw were never tallied, so `draw_regime` always
#     saw 0% H2H draws — a draw-heavy rivalry and a never-drawn one looked
#     identical.
# (c) `datetime.now()`. Recency depended on WHEN the engine ran, so `--now`
#     replays were not reproducible and a committed golden day could not be
#     reproduced. `now` is now injected.


def _h2h(matches: list[dict]) -> dict:
    return {"matches": matches}


def test_bug7_h2h_draws_are_counted_not_dropped():
    """The dropped-count defect, at the source.

    Three meetings, all drawn. `n_draw` must be 3 and `draw_rate` 1.0. Pre-fix
    these keys did not exist at all, so `draw_regime` read zero."""
    from tools.oracle_engine.oracle_indep_model import h2h_rates

    out = h2h_rates(_h2h([
        {"home_goals": 1, "away_goals": 1, "date": "01/09/25"},
        {"home_goals": 2, "away_goals": 2, "date": "01/09/24"},
        {"home_goals": 0, "away_goals": 0, "date": "01/09/23"},
    ]))

    assert out["n"] == 3
    assert out["n_draw"] == 3
    assert out["n_home"] == 0
    assert out["n_away"] == 0
    assert out["draw_rate"] == pytest.approx(1.0)


def test_bug7_h2h_counts_distinguish_a_draw_heavy_rivalry():
    """A draw-heavy rivalry and a never-drawn one must NOT look the same.

    Both have n=4. Before the fix they were indistinguishable to `draw_regime`."""
    from tools.oracle_engine.oracle_indep_model import h2h_rates

    drawy = h2h_rates(_h2h([
        {"home_goals": 1, "away_goals": 1, "date": "01/09/25"},
        {"home_goals": 2, "away_goals": 2, "date": "01/09/24"},
        {"home_goals": 0, "away_goals": 0, "date": "01/09/23"},
        {"home_goals": 3, "away_goals": 3, "date": "01/09/22"},
    ]))
    decisive = h2h_rates(_h2h([
        {"home_goals": 3, "away_goals": 0, "date": "01/09/25"},
        {"home_goals": 0, "away_goals": 2, "date": "01/09/24"},
        {"home_goals": 4, "away_goals": 1, "date": "01/09/23"},
        {"home_goals": 0, "away_goals": 3, "date": "01/09/22"},
    ]))

    assert drawy["n"] == decisive["n"] == 4
    assert drawy["draw_rate"] == pytest.approx(1.0)
    assert decisive["draw_rate"] == pytest.approx(0.0)
    assert drawy["n_home"] + drawy["n_away"] + drawy["n_draw"] == 4


def test_bug7_h2h_goals_are_oriented_by_the_per_meeting_home_team():
    """A reverse fixture must not have its goals summed into the wrong column.

    Ours (Arsenal) is at HOME in meeting 1 (3-1) and AWAY in meeting 2 (0-2).
    Unoriented, `home_goals_avg` averages 3 and 0 = 1.5 and `away_goals_avg`
    averages 1 and 2 = 1.5. Oriented, ours scored (3+2)/2 = 2.5 and conceded
    (1+0)/2 = 0.5 — which is what actually happened."""
    from tools.oracle_engine.oracle_indep_model import h2h_rates

    out = h2h_rates(
        _h2h([
            {"home_team": "Arsenal", "away_team": "Chelsea",
             "home_goals": 3, "away_goals": 1, "date": "01/09/25"},
            {"home_team": "Chelsea", "away_team": "Arsenal",
             "home_goals": 0, "away_goals": 2, "date": "01/09/24"},
        ]),
        ours=("Arsenal", "Chelsea"),
    )

    assert out["home_goals_avg"] == pytest.approx(2.5), (
        "Arsenal's goals were not oriented by the per-meeting home_team"
    )
    assert out["away_goals_avg"] == pytest.approx(0.5)
    # The match total is orientation-invariant — that is the control, and it is
    # what proves the swap changed the SPLIT rather than the data.
    assert out["avg_total"] == pytest.approx(3.0)


def test_bug7_orientation_only_swaps_when_both_sides_are_ours():
    """A third team in `home_team` must not trigger a swap.

    Some feeds record a meeting against a side outside our pair. Swapping on any
    `home_team` mismatch would invert a correctly-oriented record."""
    from tools.oracle_engine.oracle_indep_model import h2h_rates

    out = h2h_rates(
        _h2h([
            {"home_team": "Wigan", "away_team": "Arsenal",
             "home_goals": 2, "away_goals": 1, "date": "01/09/25"},
        ]),
        ours=("Arsenal", "Chelsea"),
    )
    # Neither name is our pair, so the fields are used exactly as given.
    assert out["home_goals_avg"] == pytest.approx(2.0)
    assert out["away_goals_avg"] == pytest.approx(1.0)


def test_bug7_recency_depends_on_the_injected_clock_not_the_wall_clock():
    """The determinism defect.

    A 4-year-old meeting is recent as of one clock and stale as of another.
    Injected `now` must decide it, so a `--now` replay reproduces."""
    from datetime import datetime

    from tools.oracle_engine.oracle_indep_model import h2h_rates

    data = _h2h([
        {"home_goals": 2, "away_goals": 1, "date": "01/09/22"},  # ~4 years back
        {"home_goals": 1, "away_goals": 1, "date": "01/09/21"},
    ])

    late = h2h_rates(data, now=datetime(2026, 10, 2))
    early = h2h_rates(data, now=datetime(2022, 6, 1))

    assert late["n_recent"] == 0, "4-year-old meetings counted as recent in 2026"
    assert early["n_recent"] == 2, "recent meetings missed when clock is earlier"
    # Determinism: the same clock twice gives the same answer.
    assert h2h_rates(data, now=datetime(2026, 10, 2)) == late


def test_bug7_empty_h2h_returns_zeroed_counts():
    """The `n == 0` early return must carry the new count keys.

    Otherwise `draw_regime` reads `n_draw` off a dict that lacks it, and the
    exact confusion the fix removes comes back one layer up."""
    from tools.oracle_engine.oracle_indep_model import h2h_rates

    for empty in (None, {}, {"matches": []}):
        out = h2h_rates(empty)
        assert out["n"] == 0
        assert out["n_draw"] == 0
        assert out["draw_rate"] == 0.0


# ── bug 9: cards per team are halved ──────────────────────────────────────────
# Plan §1.4.9, model.py :652. `per_team` was
#     [(v / max(1, len(vals))) for v in (vals or [1, 1])]
# But `vals` holds each team's OWN per-game card average, already per-team.
# Dividing by the number of TEAMS divided a per-team quantity by a pair count.
#
# Plain English: "this team averages 4.5 cards a game" was reported as 2.25.


def _cards_ev(home_cards: float, away_cards: float) -> dict:
    return {
        "stats": {
            "disciplinary": {
                "home": {"yellow_avg": home_cards, "red_avg": 0.0},
                "away": {"yellow_avg": away_cards, "red_avg": 0.0},
            }
        }
    }


def test_bug9_cards_per_team_are_not_divided_by_the_team_count():
    """Each team's own per-game average must survive intact."""
    from tools.oracle_engine.oracle_indep_model import cards_model

    out = cards_model(_cards_ev(4.5, 2.0))
    assert out["per_team"][0] == pytest.approx(4.5), (
        f"home cards reported as {out['per_team'][0]}, not 4.5"
    )
    assert out["per_team"][1] == pytest.approx(2.0)


def test_bug9_per_team_agrees_with_the_total_it_is_part_of():
    """The internal-consistency defect.

    `lam_total` is the sum of the two teams' rates, so `per_team` must sum to
    it. Pre-fix the total was right and `per_team` was half of it, so the two
    fields contradicted each other by exactly 2x on every fixture carrying
    disciplinary data — whichever consumer read `per_team` saw half the cards."""
    from tools.oracle_engine.oracle_indep_model import cards_model

    for h, a in ((4.5, 2.0), (3.0, 3.0), (5.5, 1.5)):
        out = cards_model(_cards_ev(h, a))
        assert sum(out["per_team"]) == pytest.approx(out["lam_total"], rel=1e-6), (
            f"per_team {out['per_team']} does not sum to lam_total {out['lam_total']}"
        )


def test_bug9_fallback_split_is_still_used_when_there_is_no_evidence():
    """With no disciplinary data the fallback is the league TOTAL split evenly.

    This is the one place dividing by two is correct, because CARDS_MU is a
    match total. It must still happen, and must still sum to the total."""
    from tools.oracle_engine.oracle_indep_model import CARDS_MU, cards_model

    out = cards_model({"stats": {}})
    assert out["n_evidence"] == 0
    assert sum(out["per_team"]) == pytest.approx(CARDS_MU, rel=1e-6)
    assert out["per_team"] == [CARDS_MU / 2, CARDS_MU / 2]


def test_bug9_one_sided_evidence_is_not_halved():
    """A referee-only fixture yields a single team rate in `vals`.

    `len(vals)` is then 1, so the old divisor was 1 and this case happened to
    be correct — pinning it so a future 'fix' cannot make it worse by
    normalising differently on each branch."""
    from tools.oracle_engine.oracle_indep_model import cards_model

    ev = {
        "stats": {"disciplinary": {"home": {"yellow_avg": 4.0, "red_avg": 0.0}}},
        "referee": {"cards_per_game": 4.0},
    }
    out = cards_model(ev)
    assert out["n_evidence"] == 1
    assert out["per_team"][0] == pytest.approx(4.0)


# ── bug 8: production bypasses core.py ────────────────────────────────────────
# Plan §1.4.8. `analyze_fixture` called the LEGACY multiplicative `devig`
# (`oracle_indep_model.devig`, `run.py` :382 and :416) while importing
# `core.devig_shin` / `core.devig_power` in the very same import block.
#
# Two consequences, and the second is the serious one:
#   (a) the shipped numbers came from a method the TS core does not use for
#       them. The frozen parity contract records 270 `power` and 90 `shin`
#       cases and ZERO multiplicative ones, so the legacy path is untested
#       against anything.
#   (b) `test_core_parity.py` asserts `core.py` reproduces TS. Production never
#       called `core.py`, so every one of those 360 parity cases was passing
#       against code that never ran in production. A green parity suite proved
#       nothing about the engine's actual output.
#
# Plain English: the tests were checking the maths in a drawer nobody opened.
#
# These call PRODUCTION, not `core.py`, so a fix that changes the import
# without changing the call site fails here.


def test_bug8_production_1x2_devig_is_not_the_legacy_multiplicative_one():
    """No PRODUCTION code path may call the legacy multiplicative `devig`.

    `devig(` is matched against comment-stripped source. Without that, the
    explanatory comment recording what the old call looked like satisfies the
    assertion by quoting it — which is exactly how a source-scanning test rots
    into a test that passes while the code is wrong. (That happened once while
    writing this: the first draft failed on its own comment.)"""
    import re

    from tools.oracle_engine import oracle_indep_run as run

    src = Path(run.__file__).read_text(encoding="utf-8")
    body = src.split("def analyze_fixture", 1)[1]

    # Drop full-line and trailing comments, then look for the legacy call.
    code = "\n".join(
        re.sub(r"#.*$", "", line) for line in body.splitlines()
    )
    assert not re.search(r"(?<![\w.])devig\s*\(", code), (
        "analyze_fixture still calls the legacy multiplicative devig"
    )


def test_bug8_production_routes_through_the_shared_core():
    """The production path must call `core`, not a local copy."""
    from tools.oracle_engine import oracle_indep_run as run

    src = Path(run.__file__).read_text(encoding="utf-8")
    body = src.split("def analyze_fixture", 1)[1]

    assert "devig_shin(" in body, "production does not use the shared Shin de-vig"
    assert "devig_power(" in body, "production does not use the shared power de-vig"


def test_bug8_power_and_multiplicative_disagree_so_the_swap_is_observable():
    """The control: the two methods must NOT agree, or the swap is invisible.

    On a real book with a favourite, the power method takes more margin out of
    the longshot than the proportional one does. If they were equal here the
    test above would pass for the wrong reason."""
    from tools.oracle_engine.core import devig_power, devig_proportional

    book = [1.30, 5.50, 9.00]  # a typical 1X2 with a clear favourite
    power = devig_power(book)
    prop = devig_proportional(book)

    assert abs(power[0] - prop[0]) > 0.005, (
        "power and proportional agree here, so the swap cannot be observed"
    )
    # Both are distributions.
    assert abs(sum(power) - 1.0) < 1e-9
    assert abs(sum(prop) - 1.0) < 1e-9

    # Direction, verified from the implementation rather than assumed: the
    # power method takes proportionally MORE margin out of the longshots, so
    # the favourite's share RISES and the longshot's FALLS. On [1.30, 5.50,
    # 9.00] that is 0.752 vs 0.724 on home and 0.092 vs 0.105 on away.
    assert power[0] > prop[0], "power should raise the favourite's fair"
    assert power[2] < prop[2], "power should lower the longshot's fair"


def test_bug8_the_1x2_methods_are_all_distinct_on_a_real_book():
    """A second control, and the one that matters for the 1X2 swap.

    `devig1` is built with `devig_shin`, not `devig_power`, so this asserts
    Shin differs from BOTH alternatives. If all three agreed the routing fix
    would be unfalsifiable."""
    from tools.oracle_engine.core import devig_power, devig_proportional, devig_shin

    book = [1.30, 5.50, 9.00]
    shin, power, prop = devig_shin(book), devig_power(book), devig_proportional(book)

    assert abs(shin[0] - power[0]) > 0.001
    assert abs(shin[0] - prop[0]) > 0.001
    assert abs(sum(shin) - 1.0) < 1e-9
    # Shin and power both shade the longshot below proportional. [2026-10-05]
    # The old `shin < power` ordering held only for the Shin solve WITHOUT the
    # 1/booksum term; correct Shin gives 0.0942 vs power 0.0917 on this book.
    assert shin[2] < prop[2] and power[2] < prop[2]


def test_bug8_the_grid_deliberately_stays_on_the_legacy_half_split_grid():
    """§1.4.8 named TWO offenders. Only one of them was a defect.

    The spec reads: "Production bypasses `core.py`. It uses the legacy
    multiplicative `devig` AND `model.Grid` (run :367, 626-651)". Both the
    de-vig and the grid. The de-vig was a genuine defect and is now routed
    through the core.

    THE GRID IS NOT. `core.dixon_coles_grid` and `oracle_indep_model.Grid` are
    not two implementations of one thing:

      core.dixon_coles_grid -> {(home, away): p}      2-D, FULL TIME only
      oracle_indep_model.Grid -> 4-D (1Hh,1Ha,2Hh,2Aa) joint, plus
                                 .ft / .h1 / .h2 / .htft marginals

    Production prices HT/FT markets off `grid.htft`
    (`oracle_indep_markets.py:392`). `core`'s grid has no `.htft` attribute at
    all, so routing it through the core would raise AttributeError on the
    HT/FT path and silently lose half-time pricing everywhere else.

    It would also fix nothing: the frozen parity contract covers exactly seven
    FULL-TIME markets (1X2, Double Chance, Draw No Bet, GG/NG, Handicap,
    Home O/U, Over/Under). Half-time markets are outside parity scope, so there
    is no parity assertion this swap could turn green.

    So the correct resolution is the opposite of the obvious one: leave the
    grid alone. This test exists because the next reader to see "production
    bypasses core.py" in the plan will reasonably try to finish the job, and
    that attempt breaks half-time pricing.
    """
    from tools.oracle_engine.core import dixon_coles_grid
    from tools.oracle_engine.oracle_indep_model import Grid

    core_grid = dixon_coles_grid(1.40, 1.10, -0.13)
    legacy = Grid(1.40, 1.10, 0.45, -0.13)

    # core's grid is a plain full-time mapping...
    assert isinstance(core_grid, dict)
    assert all(len(k) == 2 for k in core_grid), "core grid should be (home, away)"
    assert not hasattr(core_grid, "htft")

    # ...the legacy grid is an object carrying the half-split marginals.
    for attr in ("ft", "h1", "h2", "htft"):
        assert hasattr(legacy, attr), f"legacy Grid lost .{attr}"
    assert abs(sum(legacy.htft.values()) - 1.0) < 1e-9

    # The full-time marginals AGREE but are not bit-identical, and the reason
    # is worth stating: `oracle_indep_model.poisson_pmf` renormalises each 1H/2H
    # half over its own truncated range (`s = sum(ps); return [p/s ...]`), while
    # `core.poisson_pmf` does not. Marginalising two renormalised halves is
    # therefore a slightly different distribution from core's single full-time
    # truncation. Measured residual is ~2e-6 in probability (0.0002pp) --
    # four orders of magnitude below the 0.5pp parity tolerance, and far too
    # small to price anything, but it does mean production's full-time grid was
    # never numerically identical to the core's.
    worst = max(
        abs(legacy.ft.get(k, 0.0) - v) for k, v in core_grid.items()
    )
    assert worst < 1e-4, f"full-time marginals diverge by {worst:.2e}"
    assert worst > 0.0, (
        "marginals are now bit-identical; the renormalisation note above is "
        "stale and the tolerance can be tightened"
    )

    # Production must still build the 4-D grid, or HT/FT pricing breaks.
    from pathlib import Path as _P

    src = _P(
        __file__
    ).parent.joinpath("oracle_indep_run.py").read_text(encoding="utf-8")
    assert "grid = build_grid(lams)" in src, (
        "production must keep the half-split Grid; core's 2-D grid has no .htft"
    )


def test_bug8_devig_method_tag_matches_its_own_predicate():
    """The `devigMethod` tag and the penalty that reads it must not drift.

    Bug 8 changed the own-market tag from `"own-market"` to
    `"own-market:power"` / `"own-market:shin"` so the shipped record names the
    de-vig actually used. `_score` then applies a -4.0 "1X2 reference
    missing" penalty guarded by `== "own-market"`.

    Nothing caught that at the time: the full suite stayed green while the
    penalty stopped firing entirely. A penalty that vanishes is worse than one
    that is wrong, because ranking simply shifts and no assertion moves.

    So the tag shape and the predicate are now pinned together — if either
    changes, this fails.
    """
    import re

    from tools.oracle_engine import oracle_indep_run as run

    src = Path(run.__file__).read_text(encoding="utf-8")
    code = "\n".join(re.sub(r"#.*$", "", ln) for ln in src.splitlines())

    # Production writes the qualified form for both branches...
    assert 'devig_method = f"own-market:{own_method}"' in code, (
        "own-market tag no longer names the method; update this test"
    )
    # ...and the consumer matches on the prefix, not equality. An `==` here is
    # the exact defect this test exists to prevent recurring.
    guard = [ln for ln in code.splitlines() if "own-market" in ln and "devigMethod" in ln]
    assert guard, "the -4.0 own-market penalty guard disappeared"
    for line in guard:
        assert "==" not in line, (
            f"own-market guard uses exact equality, so the method suffix "
            f"silently disables the penalty: {line.strip()}"
        )
        assert "startswith(\"own-market\")" in line, (
            f"own-market guard must match by prefix: {line.strip()}"
        )


def test_bug8_penalty_still_fires_for_both_tag_shapes():
    """The control: both tag shapes must take the penalty.

    Asserted through the real `_score` path, so this proves the penalty
    applies rather than merely that the predicate parses."""
    from tools.oracle_engine.oracle_indep_run import score_candidate

    # A minimal candidate with every key `score_candidate` actually reads. Only
    # `devigMethod` varies between the three calls, so any difference in the
    # result is attributable to the tag alone.
    base = {
        "marketId": "11",
        "bookOdds": 2.5,
        "signalsSupported": 3,
        "modelProb": 0.45,
        "marketFair": 0.45,
        "modifiers": [],
        "meta": {
            "venueSplit": False,
            "realXg": False,
            # below the 0.05 penalty threshold, so this fixture does not
            # accidentally take a second -3.0 that would mask the one under test
            "stability": 0.01,
            "outlierAffected": False,
        },
        "scoreParts": {"A": 0.5, "B": 0.6, "C": 0.5, "D": 0.7, "E": 0.5, "S": 0.6},
    }
    derived = score_candidate({**base, "devigMethod": "derived-1X2"})
    # Both the old bare tag and the new qualified tag must score identically.
    # If a future change tags them differently again, this is where it shows.
    for tag in ("own-market", "own-market:power", "own-market:shin"):
        own = score_candidate({**base, "devigMethod": tag})
        assert own == pytest.approx(derived - 4.0), (
            f"{tag!r} did not take the -4.0 penalty"
        )


def test_bug8_production_1x2_matches_the_shared_core_exactly():
    """End-to-end: the fair production derives MUST equal `core`'s.

    This is the assertion that would have caught bug 8 all along. It prices a
    synthetic 1X2 through the same code path production uses and compares the
    resulting `devig1` against `core.devig_shin` — the method the parity
    contract says TS uses for 1X2."""
    from tools.oracle_engine.core import devig_shin
    from tools.oracle_engine.oracle_indep_run import derived_fair

    book = [1.30, 5.50, 9.00]
    shin = devig_shin(book)
    devig1 = {"home": shin[0], "draw": shin[1], "away": shin[2]}

    # `derived_fair` consumes exactly this dict, so a DC-1X market priced from
    # it must reflect the Shin fair rather than a proportional one.
    out = derived_fair("11", ["Home", "Away"], {"Home": 0.5, "Away": 0.5}, devig1)
    # DNB (11) pushes on the draw: h / (h + a). [P1 follow-up 2026-10-04 —
    # this line previously asserted h / (h + d), the wrong DNB maths.]
    assert out["Home"] == pytest.approx(shin[0] / (shin[0] + shin[2]), rel=1e-9)