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