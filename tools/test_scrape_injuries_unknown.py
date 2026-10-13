"""Injury unknown-side handling in scrape_fixtures' loader/lookup.

Contract (mirrors tools/fetch_injuries_aimode.py build_entries):
  unknown side  -> None side, never {"count": 0} ("the answer did not say"
                   must not read as "confirmed no injuries");
  confirmed 0   -> {"count": 0, "players": [...]} (legacy byte-identical);
  player lists  -> passed through untouched.
No network; the injuries store path is redirected into tmp_path.
"""
import json

try:
    import scrape_fixtures as sf
except ImportError:  # repo root on sys.path instead of tools/
    from tools import scrape_fixtures as sf


def _write_store(path, entries):
    path.write_text(json.dumps({"injuries": entries}), encoding="utf-8")


def test_unknown_side_loads_as_none_not_zero(tmp_path, monkeypatch):
    inj = tmp_path / "injuries.json"
    monkeypatch.setattr(sf, "_INJURIES_PATH", inj)
    _write_store(inj, [{
        "home": "Alpha FC", "away": "Beta FC",
        "home_injuries": [{"name": "P1"}], "away_injuries": None,
        "home_count": 1, "away_count": None,
        "home_status": "listed", "away_status": "unknown",
    }])
    table = sf._load_injuries_table()
    entry = table[(sf.normalise("Alpha FC"), sf.normalise("Beta FC"))]
    assert entry["home_count"] == 1 and entry["home_status"] == "listed"
    assert entry["away_count"] is None and entry["away"] is None
    assert entry["away_status"] == "unknown"
    block = sf._injuries_for(table, "Alpha FC", "Beta FC")
    assert block["home"] == {"count": 1, "players": [{"name": "P1"}]}
    assert block["away"] is None  # never {"count": 0}


def test_confirmed_zero_stays_zero(tmp_path, monkeypatch):
    inj = tmp_path / "injuries.json"
    monkeypatch.setattr(sf, "_INJURIES_PATH", inj)
    _write_store(inj, [{
        "home": "Alpha FC", "away": "Beta FC",
        "home_injuries": [], "away_injuries": [],
        "home_count": 0, "away_count": 0,
    }])
    table = sf._load_injuries_table()
    block = sf._injuries_for(table, "Alpha FC", "Beta FC")
    assert block == {
        "home": {"count": 0, "players": []},
        "away": {"count": 0, "players": []},
    }


def test_player_lists_pass_through(tmp_path, monkeypatch):
    inj = tmp_path / "injuries.json"
    monkeypatch.setattr(sf, "_INJURIES_PATH", inj)
    home_list = [{"name": "P1", "type": "Injured", "reason": "Knee"}]
    away_list = [{"name": "P2", "type": "Suspended", "reason": "Cards"}]
    _write_store(inj, [{
        "home": "Alpha FC", "away": "Beta FC",
        "home_injuries": home_list, "away_injuries": away_list,
        "home_count": 1, "away_count": 1,
        "home_status": "listed", "away_status": "listed",
    }])
    block = sf._injuries_for(sf._load_injuries_table(), "Alpha FC", "Beta FC")
    assert block["home"] == {"count": 1, "players": home_list}
    assert block["away"] == {"count": 1, "players": away_list}


def test_missing_fixture_returns_none_and_bad_store_is_empty(tmp_path, monkeypatch):
    inj = tmp_path / "injuries.json"
    monkeypatch.setattr(sf, "_INJURIES_PATH", inj)
    _write_store(inj, [{
        "home": "Alpha FC", "away": "Beta FC",
        "home_injuries": [], "away_injuries": [],
        "home_count": 0, "away_count": 0,
    }])
    table = sf._load_injuries_table()
    assert sf._injuries_for(table, "Nobody", "Else") is None
    inj.write_text("{broken", encoding="utf-8")
    assert sf._load_injuries_table() == {}
    inj.write_text(json.dumps({"injuries": [1, "x", None]}), encoding="utf-8")
    assert sf._load_injuries_table() == {}
