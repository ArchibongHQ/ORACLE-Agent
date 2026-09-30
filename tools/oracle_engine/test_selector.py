"""The single engine crowns per fixture the market with the most
green-flag/datapoint support (weightedSupport), full stop."""

from tools.oracle_engine import crown_fixture


def _cand(family, ws, edge=-1.0, score=70.0):
    return {
        "familyGroup": family,
        "weightedSupport": ws,
        "edgePpShrunk": edge,
        "score": score,
    }


def test_crown_picks_highest_weighted_support():
    cands = [
        _cand("GOALS", 9.5, edge=4.0),
        _cand("DC12", 12.0, edge=1.0),
        _cand("1X2", 15.0, edge=0.5),
    ]
    champ, members = crown_fixture(cands)
    assert champ == "1X2"
    assert all(m["familyGroup"] == "1X2" for m in members)


def test_crown_tiebreak_is_shrunk_edge_then_score():
    cands = [
        _cand("GOALS", 10.0, edge=1.0, score=90.0),
        _cand("DC12", 10.0, edge=5.0, score=60.0),
    ]
    champ, _ = crown_fixture(cands)
    assert champ == "DC12"


def test_crown_stamps_votes_on_every_candidate():
    cands = [_cand("GOALS", 9.0), _cand("DC12", 11.0)]
    champ, _ = crown_fixture(cands)
    for c in cands:
        assert c["familyChampion"] == champ
        assert set(c["familyVote"]) == {"GOALS", "DC12"}


def test_crown_empty_is_honest():
    assert crown_fixture([]) == ("", [])
