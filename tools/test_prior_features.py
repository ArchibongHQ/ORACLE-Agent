"""Tests for tools/prior_features.py: orientation, fail-open, join rate, no look-ahead, flags default off."""
import gzip
import json

import pytest

from tools import prior_features as PF


def _leg(market, sel, home="Alpha FC", away="Beta United", ko="2026-11-10T15:00:00Z", **kw):
    return {"eventId": "sr:match:1", "type_key": f"{market} {sel}", "odds": 1.5, "home": home, "away": away,
            "kickoff_utc": ko, "book_as": {"market_name": market, "selection_desc": sel}, **kw}


@pytest.fixture(autouse=True)
def _clear_caches():
    for fn in (PF._aliases, PF._closing, PF._spi, PF._elo_fd, PF._clubelo, PF._tm_raw, PF._tm_asof, PF._sofascore,
               PF._kaggle):
        fn.cache_clear()
    yield


@pytest.mark.parametrize("market,sel,want", [
    ("1X2", "Home", 1), ("1X2", "Away", -1), ("1X2", "Draw", None),
    ("Double Chance", "Home or Draw", 1), ("Double Chance", "Draw or Away", -1), ("Double Chance", "Home or Away", None),
    ("Handicap", "Away (+1.5)", -1), ("Home O/U", "Over 0.5", 1), ("Home O/U", "Under 2.5", -1),
    ("Away O/U", "Over 0.5", -1), ("Away To Score In Both Halves", "No", 1), ("Multiscores", "1:0, 2:0 or 3:0", 1),
    ("Multiscores", "Draw", None), ("Over/Under", "Over 2.5", None), ("GG/NG", "Yes", None),
])
def test_orientation(market, sel, want):
    assert PF.orientation(_leg(market, sel)) == want


def test_flags_default_off(monkeypatch):
    for s in PF.SOURCES:
        monkeypatch.delenv(PF.flag_name(s), raising=False)
        assert PF.enabled(s) is False
    monkeypatch.setenv("ORACLE_PRIOR_ODDS_MOVE", "on")
    assert PF.enabled("odds_move") is True


def test_fail_open_missing_data(tmp_path):
    leg = _leg("1X2", "Home")
    for s in PF.SOURCES + PF.PR9_HOOKS:
        assert PF.feature(s, leg, tmp_path / "nowhere") is None


def test_fail_open_on_exception(monkeypatch, tmp_path):
    def boom(leg, root):
        raise RuntimeError("bad payload")
    monkeypatch.setitem(PF.FUNCS, "spi", boom)
    assert PF.feature("spi", _leg("1X2", "Home"), tmp_path) is None


def _write_closing(root, rows):
    (root / "closing_odds").mkdir(parents=True)
    with open(root / "closing_odds" / "2026-11-10.jsonl", "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def test_odds_move_uses_latest_sighting_before_kickoff(tmp_path):
    leg = _leg("1X2", "Home")
    base = {"eventId": "sr:match:1", "type_key": leg["type_key"]}
    _write_closing(tmp_path, [dict(base, odds_closing=1.4, seen_at="2026-11-10T14:40:00Z"),
                              dict(base, odds_closing=1.3, seen_at="2026-11-10T15:05:00Z")])   # after kickoff
    v = PF.feature("odds_move", leg, tmp_path)
    assert v == pytest.approx(__import__("math").log(1.5 / 1.4))


def test_no_lookahead_closing_after_kickoff_only(tmp_path):
    leg = _leg("1X2", "Home")
    _write_closing(tmp_path, [{"eventId": "sr:match:1", "type_key": leg["type_key"], "odds_closing": 1.3,
                               "seen_at": "2026-11-10T15:00:00Z"}])
    assert PF.feature("odds_move", leg, tmp_path) is None


def test_feature_drops_value_stamped_at_or_after_kickoff(monkeypatch, tmp_path):
    monkeypatch.setitem(PF.FUNCS, "kaggle", lambda leg, root: {"value": 1.0, "ts": "2026-11-10T15:00:00Z"})
    assert PF.feature("kaggle", _leg("1X2", "Home"), tmp_path) is None
    monkeypatch.setitem(PF.FUNCS, "kaggle", lambda leg, root: {"value": 1.0, "ts": "2026-11-10T14:59:00Z"})
    assert PF.feature("kaggle", _leg("1X2", "Home"), tmp_path) == 1.0


def test_elo_ignores_matches_on_or_after_kickoff_day(tmp_path):
    (tmp_path / "football_data_uk").mkdir()
    rows = [{"played": True, "date": "2026-11-01", "home": "Alpha FC", "away": "Beta United", "fthg": 2, "ftag": 0},
            {"played": True, "date": "2026-11-10", "home": "Beta United", "away": "Alpha FC", "fthg": 9, "ftag": 0},
            {"played": True, "date": "2026-11-12", "home": "Beta United", "away": "Alpha FC", "fthg": 9, "ftag": 0}]
    with gzip.open(tmp_path / "football_data_uk" / "matches.jsonl.gz", "wt", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    v = PF.feature("elo_fd", _leg("1X2", "Home"), tmp_path)
    assert v is not None and v > 0          # only the 1 Nov home win counts: Alpha rated above Beta
    assert PF.feature("elo_fd", _leg("1X2", "Away"), tmp_path) == pytest.approx(-v)


def test_stale_rating_is_absent(tmp_path):
    (tmp_path / "clubelo").mkdir()
    (tmp_path / "clubelo" / "ratings_2024-06-04.json").write_text(json.dumps(
        {"date": "2024-06-04", "clubs": [{"club": "Alpha FC", "elo": 1700}, {"club": "Beta United", "elo": 1600}]}),
        encoding="utf-8")
    assert PF.feature("clubelo", _leg("1X2", "Home"), tmp_path) is None


def test_join_rate(tmp_path, caplog):
    (tmp_path / "clubelo").mkdir()
    (tmp_path / "clubelo" / "ratings_2026-06-04.json").write_text(json.dumps(
        {"date": "2026-06-04", "clubs": [{"club": "Alpha FC", "elo": 1700}, {"club": "Beta United", "elo": 1600}]}),
        encoding="utf-8")
    legs = [_leg("1X2", "Home"), dict(_leg("1X2", "Home", home="Gamma", away="Delta"), eventId="sr:match:2")]
    caplog.set_level("INFO", logger="prior_features")
    assert PF.join_rate("clubelo", legs, tmp_path) == 0.5
    assert "joined 1 of 2 fixtures" in caplog.text
    assert PF.feature("clubelo", legs[0], tmp_path) == pytest.approx(100 / 400)


def test_sofascore_skipped_when_already_xg_source(tmp_path):
    (tmp_path / "xg").mkdir()
    (tmp_path / "xg" / "sofascore_xg.json").write_text(json.dumps(
        {"Alpha FC": {"xgf": 2, "xga": 1}, "Beta United": {"xgf": 1, "xga": 2}}), encoding="utf-8")
    leg = _leg("1X2", "Home", ko="2099-01-01T00:00:00Z")
    assert PF.feature("sofascore_xg", leg, tmp_path) == pytest.approx(2.0)
    leg["stats"] = {"xg_src": {"home": "sofascore", "away": "sofascore"}}
    assert PF.feature("sofascore_xg", leg, tmp_path) is None
