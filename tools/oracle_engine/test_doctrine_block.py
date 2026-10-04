"""[2026-10-04] The `doctrine` evidence block is wired, and stays wired.

`doctrine_votes` shipped since P3 promising "ONE block vote for evidence.py's
tally (`doctrine` block)" — but `doctrine` was never in `BLOCKS`, so the
function had zero production callers and the BTB doctrine layer contributed
nothing to corroboration. A correct gate fed by nothing is the state the O2/O3
fix just found one module over, so these tests assert the WIRING, not just the
gate: that `score_candidate` emits a doctrine block, and that it ABSTAINS on
every claim kind (goals, result, BTTS) with or without lambdas. Its only
directional signal, the A5 residual, is last-5 goals-for minus lambda: the
direction comes from the same last-5 rows `_b_recent`/`_b_venue` already vote
on, and the lambda only sets the threshold — so a doctrine vote would count one
observation a third time (BTTS Yes: venue +1, recent +1, doctrine +1 turned a
C'=2 value pick into a C'=3 banker).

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


def test_doctrine_abstains_on_btts_even_on_a_goals_rich_fixture():
    """Both sides scoring far above their lambdas used to earn BTTS Yes a third
    vote on top of venue and recent. Now: no vote either way."""
    for side in ("yes", "no"):
        t = E.score_candidate(_goals_rich_ev(), E.btts_claim(side), lam_h=1.1, lam_a=0.9)
        b = _doctrine_block(t)
        assert b["vote"] == 0, (side, b)
        assert b["observed"] is None or "residual" not in b["observed"]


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


def test_doctrine_abstains_on_result_claims_with_a_persistent_residual():
    """R_H +0.8, R_A -0.75 is a persistent residual advantage for the home side
    — and still no vote: home win, away win, not-lose and draw all abstain,
    because `_b_recent` already votes the same last-5 rows on the result."""
    ev = _side_ev([2, 1, 2, 1], [0, 0, 1, 0])
    claims = [E.result_claim("home", "win"), E.result_claim("away", "win"),
              E.result_claim("home", "not_lose"), E.result_claim("away", "not_lose"),
              E.result_claim("draw", "win")]
    for claim in claims:
        t = E.score_candidate(ev, claim, lam_h=0.7, lam_a=1.0)
        assert _doctrine_block(t)["vote"] == 0, claim


def test_doctrine_never_moves_c_or_x():
    """With lambdas on a fixture where the residual is strongly directional,
    `c`/`x` are exactly the eight other blocks' counts."""
    for claim in (E.btts_claim("yes"), E.result_claim("home", "win"),
                  E.goals_claim("over", 1.5)):
        t = E.score_candidate(_goals_rich_ev(), claim, lam_h=1.1, lam_a=0.9)
        others_c = sum(1 for b in t["blocks"] if b["block"] != "doctrine" and b["vote"] > 0)
        others_x = sum(1 for b in t["blocks"] if b["block"] != "doctrine" and b["vote"] < 0)
        assert (t["c"], t["x"]) == (others_c, others_x), claim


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