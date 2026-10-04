"""[2026-10-04] The `doctrine` evidence block is wired, and stays wired.

`doctrine_votes` shipped since P3 promising "ONE block vote for evidence.py's
tally (`doctrine` block)" — but `doctrine` was never in `BLOCKS`, so the
function had zero production callers and the BTB doctrine layer contributed
nothing to corroboration. A correct gate fed by nothing is the state the O2/O3
fix just found one module over, so these tests assert the WIRING, not just the
gate: that `score_candidate` emits a doctrine block, that it votes on side/BTTS
claims when it has lambdas to judge with, that it abstains without them, and
that it abstains on GOALS claims (the residual re-reads the same last-5 rows
`_b_recent`/`_b_venue` already vote on — a correlated triple count).

On abstention, stated plainly: of the layer's five signals only the A5 residual
is directional. Competition reliability, forecastability, model disagreement
and market dispersion describe HOW MUCH to trust a fixture, not WHICH WAY it
goes. A block that voted on those would manufacture corroboration out of
uncertainty — the precise failure this whole plan exists to eliminate. So the
doctrine block's default output is 0 with observed=None, and that is an honest
"no opinion", not a bug.
"""
from __future__ import annotations

from . import evidence as E


def _goals_rich_ev() -> dict:
    """Both sides scoring well above their lambdas — the residual's condition
    for a goals-direction vote."""
    return {
        "home": "Goals FC",
        "away": "Concede United",
        "league": "Test League",
        "stats": {
            "recentMatchDetails": {
                "home": [
                    {"venue": "home", "gf": 3, "ga": 1},
                    {"venue": "home", "gf": 4, "ga": 2},
                    {"venue": "home", "gf": 3, "ga": 0},
                    {"venue": "home", "gf": 2, "ga": 1},
                    {"venue": "home", "gf": 3, "ga": 2},
                ],
                "away": [
                    {"venue": "away", "gf": 2, "ga": 3},
                    {"venue": "away", "gf": 3, "ga": 2},
                    {"venue": "away", "gf": 1, "ga": 3},
                    {"venue": "away", "gf": 2, "ga": 2},
                    {"venue": "away", "gf": 3, "ga": 3},
                ],
            },
        },
    }


def _doctrine_block(tally: dict) -> dict:
    matches = [b for b in tally["blocks"] if b["block"] == "doctrine"]
    assert len(matches) == 1, f"expected exactly one doctrine block: {tally['blocks']}"
    return matches[0]


def test_tally_carries_the_doctrine_block():
    """The wiring: `doctrine` is the ninth block, in the fixed order."""
    t = E.score_candidate({"home": "A", "away": "B"}, E.goals_claim("over", 2.5))
    assert [b["block"] for b in t["blocks"]] == list(E.BLOCKS)
    assert "doctrine" in E.BLOCKS


def test_doctrine_abstains_without_lambdas():
    """No lambdas, no residual, no vote — and observed=None records that the
    block had no opinion rather than a measured zero."""
    t = E.score_candidate({"home": "A", "away": "B"}, E.goals_claim("over", 2.5))
    b = _doctrine_block(t)
    assert b["vote"] == 0
    assert b["observed"] is None


def test_doctrine_abstains_on_goals_claims_even_with_lambdas():
    """[2026-10-04] The goals residual is mean last-5 goals-for minus lambda —
    the SAME last-5 rows `_b_recent` and `_b_venue` already turn into a goals
    vote. Letting doctrine vote on goals counted one observation three times
    and inflated Supported Over-1.5 on the 10-02 golden day (24 -> 26 rows).
    So on a goals claim the block abstains, however rich the fixture."""
    for side in ("over", "under"):
        t = E.score_candidate(
            _goals_rich_ev(), E.goals_claim(side, 2.5), lam_h=1.1, lam_a=0.9
        )
        b = _doctrine_block(t)
        assert b["vote"] == 0, (side, b)
        assert b["observed"] is None


def test_doctrine_abstains_on_goals_on_a_dry_fixture_too():
    """The contradiction direction is gone as well: abstain means no vote
    either way, not a one-sided switch-off."""
    ev = _goals_rich_ev()
    ev["stats"]["recentMatchDetails"] = {
        "home": [{"venue": "home", "gf": 0, "ga": 0} for _ in range(5)],
        "away": [{"venue": "away", "gf": 0, "ga": 1} for _ in range(5)],
    }
    t = E.score_candidate(ev, E.goals_claim("over", 2.5), lam_h=2.2, lam_a=1.8)
    assert _doctrine_block(t)["vote"] == 0


def test_doctrine_btts_votes_in_both_directions():
    """Both sides scoring well above their lambdas backs BTTS Yes and
    contradicts BTTS No — the residual still votes on BTTS."""
    yes = E.score_candidate(_goals_rich_ev(), E.btts_claim("yes"), lam_h=1.1, lam_a=0.9)
    no = E.score_candidate(_goals_rich_ev(), E.btts_claim("no"), lam_h=1.1, lam_a=0.9)
    assert _doctrine_block(yes)["vote"] == 1
    assert "residual" in _doctrine_block(yes)["observed"]
    assert _doctrine_block(no)["vote"] == -1


def _side_ev(home_gf, away_gf) -> dict:
    return {
        "home": "Home FC",
        "away": "Away FC",
        "league": "Test League",
        "stats": {"recentMatchDetails": {
            "home": [{"venue": "home", "gf": g, "ga": 1} for g in home_gf],
            "away": [{"venue": "away", "gf": g, "ga": 1} for g in away_gf],
        }},
    }


def test_doctrine_result_votes_with_the_residual_advantage():
    """Home outscoring its lambda while away underscores: home win +1, away
    win -1. (R_H = 1.5-0.7 = +0.8, R_A = 0.25-1.0 = -0.75; advantage 1.55.)"""
    ev = _side_ev([2, 1, 2, 1], [0, 0, 1, 0])
    home = E.score_candidate(ev, E.result_claim("home", "win"), lam_h=0.7, lam_a=1.0)
    away = E.score_candidate(ev, E.result_claim("away", "win"), lam_h=0.7, lam_a=1.0)
    assert _doctrine_block(home)["vote"] == 1
    assert _doctrine_block(away)["vote"] == -1


def test_doctrine_not_lose_needs_a_stronger_contradiction():
    """Advantage 0.75 against the away side: enough to contradict an away WIN
    (bar 0.6) but not an away NOT-LOSE (bar 0.6 x 1.5 = 0.9), which abstains."""
    ev = _side_ev([2, 1, 2, 1], [0, 0, 1, 0])  # means 1.5 / 0.25
    kw = {"lam_h": 0.85, "lam_a": 0.35}        # R_H +0.65, R_A -0.10
    win = E.score_candidate(ev, E.result_claim("away", "win"), **kw)
    not_lose = E.score_candidate(ev, E.result_claim("away", "not_lose"), **kw)
    assert _doctrine_block(win)["vote"] == -1
    assert _doctrine_block(not_lose)["vote"] == 0


def test_doctrine_abstains_on_a_draw_claim():
    """The residual has no draw direction; a draw claim gets no doctrine vote
    even on a fixture where it votes on both sides."""
    ev = _side_ev([2, 1, 2, 1], [0, 0, 1, 0])
    t = E.score_candidate(ev, E.result_claim("draw", "win"), lam_h=0.7, lam_a=1.0)
    assert _doctrine_block(t)["vote"] == 0


def test_doctrine_counts_once_in_c_and_x():
    """The block follows the one-vote-per-block convention: it contributes at
    most 1 to `c` or 1 to `x`, never both, and a 0 changes neither."""
    t = E.score_candidate(
        _goals_rich_ev(), E.btts_claim("yes"), lam_h=1.1, lam_a=0.9
    )
    others_c = sum(1 for b in t["blocks"] if b["block"] != "doctrine" and b["vote"] > 0)
    others_x = sum(1 for b in t["blocks"] if b["block"] != "doctrine" and b["vote"] < 0)
    assert t["c"] == others_c + 1
    assert t["x"] == others_x


def test_doctrine_abstains_on_a_claim_it_cannot_judge():
    """A claim kind outside result/goals/btts is not the doctrine layer's
    business. It abstains instead of raising inside a candidate build."""
    t = E.score_candidate({"home": "A", "away": "B"}, {"kind": "exotic", "side": "home"})
    b = _doctrine_block(t)
    assert b["vote"] == 0


def test_existing_callers_keep_their_tally_without_lambdas():
    """Every pre-existing caller passes no lambdas, so the doctrine block
    abstains for them and their c/x are exactly what they were with 8 blocks.
    If this fails, a caller started passing lambdas and the S1 corroboration
    counts moved — which is a decision, not an accident, and should say so."""
    from .test_evidence_anchor import la_roche

    t = E.score_candidate(la_roche(), E.result_claim("home", "win"))
    b = _doctrine_block(t)
    assert b["vote"] == 0
    assert b["observed"] is None or "cautions" in (b["observed"] or "")