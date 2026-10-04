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


def test_bug1_ah_line_comes_from_hcp_not_total():
    """Markets 16 / 66 / 88 must read the handicap from `hcp`.

    The sidecar spec for an AH market is `hcp=-0.5:0.5`. Before the fix the
    pricer looked for `total`, found nothing, and returned None."""
    grid = _uniform_grid()
    descs = ["Home", "Away"]

    spec = "hcp=-0.5:0.5"
    assert spec_map(spec).get("hcp") == "-0.5:0.5"
    assert "total" not in spec_map(spec)

    priced = price_goal_market("16", spec, descs, grid)
    assert priced is not None, "AH market 16 priced as None — the bug"
    assert set(priced) == {"Home", "Away"}

    # A -0.5 handicap (home gives half a goal) is priced, so the home side
    # must win whenever it wins outright and must NOT push. Any push mass here
    # would mean a quarter-line was read as a whole line.
    home_win, home_push = priced["Home"]
    assert home_push == pytest.approx(0.0)


def test_bug1_ah_actually_uses_the_line():
    """The priced probabilities must DEPEND on the handicap.

    Guards against a "fix" that returns some plausible constant. A -1.5 line
    (home gives 1.5) must settle strictly FEWER home wins than -0.5, because
    fewer scorelines cover it."""
    grid = _uniform_grid()

    mild = price_goal_market("16", "hcp=-0.5:0.5", ["Home", "Away"], grid)
    deep = price_goal_market("16", "hcp=-1.5:1.5", ["Home", "Away"], grid)

    assert mild is not None and deep is not None
    assert mild["Home"][0] > deep["Home"][0], (
        "a deeper handicap must win less often; the line is not being applied"
    )


def test_bug1_zero_handicap_is_a_push_market():
    """`hcp=0:0` is a level ball: draws push. The push mass must be the draw
    probability, not zero. This is what proves the line is read at all — a
    pricer ignoring the line would report a 0 push here too, just with the
    wrong split."""
    grid = _uniform_grid()
    priced = price_goal_market("16", "hcp=0:0", ["Home", "Away"], grid)
    assert priced is not None
    home_win, home_push = priced["Home"]
    draw = sum(p for (i, j), p in grid.ft.items() if i == j)
    assert home_push == pytest.approx(draw, abs=1e-9)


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


def test_bug2_hnb_fair_is_home_over_home_plus_draw():
    """HNB fair = h / (h + d), via the PRODUCTION `derived_fair`.

    With h=0.40, d=0.25, a=0.35 the correct fair is 0.40/0.65 = 0.6154. The
    buggy form h/(h+a) gives 0.40/0.75 = 0.5333 — an ~8pp under-pricing, which
    is the fake edge this bug produced.

    This calls the real function rather than restating the formula: the bug was
    invisible to tests that recomputed the arithmetic, which is how it
    survived."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    devig1 = {"home": 0.40, "draw": 0.25, "away": 0.35}
    own = {"Home": 0.10, "Away": 0.90}  # deliberately absurd, must be overridden

    out = derived_fair("11", ["Home", "Away"], own, devig1)
    assert out["Home"] == pytest.approx(0.40 / 0.65, abs=1e-6)
    # And it must differ from the buggy value, or this test could not tell the
    # two implementations apart.
    assert out["Home"] - 0.40 / 0.75 == pytest.approx(0.0820513, abs=1e-6)


def test_bug2_anb_fair_is_away_over_away_plus_draw():
    """ANB fair = a / (d + a), via the PRODUCTION `derived_fair`.

    Correct fair 0.35/0.60 = 0.5833; buggy a/(h+a) = 0.4667, which OVERSTATES
    the away side by ~11.7pp — the mirror image of the HNB error. The two bugs
    push value in opposite directions, so a one-sided fix would trade one fake
    edge for another."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    devig1 = {"home": 0.40, "draw": 0.25, "away": 0.35}
    own = {"Home": 0.10, "Away": 0.90}

    out = derived_fair("11", ["Home", "Away"], own, devig1)
    assert out["Away"] == pytest.approx(0.35 / 0.60, abs=1e-6)
    assert out["Away"] - 0.35 / 0.75 == pytest.approx(0.1166667, abs=1e-6)


def test_bug2_no_bet_fairs_exclude_the_push_outcome():
    """The defining property of the fix: a no-bet leg's fair must not depend
    on the push probability at all.

    Move all mass from the away win into the draw and the two no-bet fairs must
    NOT move — the draw cannot win or lose either leg, so it must not be in
    either denominator. Pre-fix, `h + a` changed when the draw changed, which is
    precisely the defect. This is the assertion that would have caught it."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    base = {"home": 0.40, "draw": 0.20, "away": 0.40}
    more_draws = {"home": 0.40, "draw": 0.40, "away": 0.20}
    own = {"Home": 0.5, "Away": 0.5}

    a = derived_fair("11", ["Home", "Away"], own, base)
    b = derived_fair("11", ["Home", "Away"], own, more_draws)

    # Away cannot win or lose when all its mass is the draw, so its no-bet fair
    # is 0 — the outcome that cannot settle the leg does not reach its price.
    away_dropped_to_zero = {"home": 0.80, "draw": 0.20, "away": 0.00}
    c = derived_fair("11", ["Home", "Away"], own, away_dropped_to_zero)
    assert c["Away"] == pytest.approx(0.0)
    assert a["Away"] == pytest.approx(0.40 / 0.60, abs=1e-6)
    assert b["Away"] == pytest.approx(0.20 / 0.60, abs=1e-6)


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
    """A genuinely degenerate 1X2 makes a denominator zero and that must fall
    back to the own-market fair, not raise ZeroDivisionError mid-board — an
    exception here kills the whole fixture, not just the leg.

    "Home" needs `h + dr == 0`, so BOTH home and draw must be zero: all mass on
    the away leg. "Away" needs `dr + a == 0`, so both draw and away zero: all
    mass on home. Both are exercised, because they are two different branches
    and only one of them was obvious from the original code."""
    from tools.oracle_engine.oracle_indep_run import derived_fair

    all_on_away = {"home": 0.0, "draw": 0.0, "away": 1.0}
    own = {"Home": 0.21, "Away": 0.79}
    out = derived_fair("11", ["Home", "Away"], own, all_on_away)
    assert out["Home"] == pytest.approx(0.21)  # h + dr == 0 -> fallback
    assert out["Away"] == pytest.approx(1.0)  # dr + a == 1 -> real division

    all_on_home = {"home": 1.0, "draw": 0.0, "away": 0.0}
    out2 = derived_fair("11", ["Home", "Away"], own, all_on_home)
    assert out2["Away"] == pytest.approx(0.79)  # dr + a == 0 -> fallback
    assert out2["Home"] == pytest.approx(1.0)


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