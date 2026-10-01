"""Replay comparator tests: agreement math on synthetic recorded sets."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _cand(family, ws, edge, odds=2.0, mid="30", ev=0.05):
    return {"familyGroup": family, "weightedSupport": ws, "edgePpShrunk": edge,
            "score": 70.0, "bookOdds": odds, "marketId": mid, "ev": ev,
            "evShrunk": ev}


def test_replay_reports_agreement(tmp_path):
    from tools.replay_crown import load_sets, run_mode

    sets = tmp_path / "sets"
    sets.mkdir()
    (sets / "a.json").write_text(json.dumps([
        {"fixture": "A v B", "candidates": [
            _cand("GOALS", 14.0, 1.0, odds=1.25),
            _cand("DC12", 6.0, 6.0, odds=2.2),
        ]},
        {"fixture": "C v D", "candidates": [
            _cand("GOALS", 12.0, 5.0, odds=2.0),
            _cand("DC12", 4.0, 1.0, odds=2.0),
        ]},
    ]), encoding="utf-8")
    loaded = load_sets(sets)
    assert len(loaded) == 2
    sup = run_mode(loaded, "support")
    evm = run_mode(loaded, "ev")
    assert sup["champs"]["A v B"] == "GOALS"  # support-first
    assert evm["champs"]["A v B"] == "DC12"  # EV-first
    assert evm["mean_ev"] >= sup["mean_ev"]


def test_replay_empty_dir_is_honest(tmp_path, capsys):
    from tools.replay_crown import load_sets
    from tools.replay_crown import main

    assert load_sets(tmp_path / "nope") == []
    assert main(["--sets-dir", str(tmp_path / "nope")]) == 0
    assert "no recorded sets" in capsys.readouterr().out
