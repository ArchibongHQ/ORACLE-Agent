"""Offline tests for tools.v6_shadow on small synthetic files."""
import gzip
import json
from datetime import date

import pytest

from tools import v6_shadow as v

D = "2026-11-10"
EID = "sr:match:1"


def ba(mn, sp, sel, odds):
    return {"market_name": mn, "specifier": sp, "selection_desc": sel, "odds": odds}


def leg(tk, book_as, odds, **kw):
    return {"eventId": EID, "type_key": tk, "book_as": book_as, "odds": odds, "p_mkt": 0.5, "p_hat": 0.52,
            "p_power": 0.51, "p_shin": 0.5, **kw}


def fd_match(day=D, home="Liverpool", away="Everton", **kw):
    m = {"div": "E0", "date": day, "home": home, "away": away, "played": True, "fthg": 2, "ftag": 1,
         "bfe_close_1x2": {"h": 1.9, "d": 3.8, "a": 3.8},
         "bfe_close_ou25": {"over": 1.8, "under": 2.2},
         "bfe_close_ah": {"line": -0.5, "home": 1.9, "away": 1.9}}
    m.update(kw)
    return m


def setup(tmp_path, legs, fd=None, result=True):
    (tmp_path / "oracle_engine").mkdir()
    (tmp_path / "results").mkdir()
    rec = {"eventId": EID, "home": "Liverpool", "away": "Everton", "leagueId": "sr:tournament:17", "candidates": legs}
    (tmp_path / "oracle_engine" / f"method_{D}.json").write_text(
        json.dumps({"records": [rec], "slips": {"TOP39": [legs[0]]}}), encoding="utf-8")
    if result:
        (tmp_path / "results" / f"results_{D}.json").write_text(json.dumps({"results": [
            {"event_id": EID, "home_goals": 2, "away_goals": 1, "home_goals_ht": 1, "away_goals_ht": 0}]}), encoding="utf-8")
    if fd is not None:
        (tmp_path / "football_data_uk").mkdir()
        # earlier games make both teams "recent" in the table
        prior = [fd_match("2026-11-01", "Liverpool", "Arsenal"), fd_match("2026-11-02", "Chelsea", "Everton")]
        with gzip.open(tmp_path / "football_data_uk" / "matches.jsonl.gz", "wt", encoding="utf-8") as f:
            f.writelines(json.dumps(m) + "\n" for m in prior + fd)


def rows(tmp_path):
    return [json.loads(x) for x in (tmp_path / "learning" / "v6_shadow.jsonl").read_text(encoding="utf-8").splitlines()]


LEGS = [leg("1X2 Home", ba("1X2", "", "Home", 1.9), 1.9, p_mkt=0.48),
        leg("DC 1X", ba("Double Chance", "", "Home or Draw", 1.3), 1.3),
        leg("OU Over 2.5", ba("Over/Under", "total=2.5", "Over 2.5", 1.9), 1.9),
        leg("BTTS Yes", ba("GG/NG", "", "Yes", 1.8), 1.8)]


def test_parse_dates():
    t = date(2026, 11, 12)
    assert v.parse_dates("D-1..D-3", t) == ["2026-11-09", "2026-11-10", "2026-11-11"]
    assert v.parse_dates("2026-11-01", t) == ["2026-11-01"]


def test_join_grade_and_null_close_for_unmapped(tmp_path):
    setup(tmp_path, LEGS, fd=[fd_match(day="2026-11-11")])  # +1 day: still joins
    assert v.main(["--data-root", str(tmp_path), "--date", D]) == 0
    by = {r["type_key"]: r for r in rows(tmp_path)}
    h = by["1X2 Home"]
    assert h["outcome"] == 1 and h["close_book"] == "Betfair-ex-close"
    assert h["close_fair"] == pytest.approx(0.5) and h["clv"] == pytest.approx(1.9 * 0.5 - 1)
    assert h["p_mkt"] == 0.48 and h["slips"] == ["TOP39"] and by["DC 1X"]["slips"] == []
    assert by["DC 1X"]["close_fair"] == pytest.approx(0.75)
    assert by["OU Over 2.5"]["close_fair"] == pytest.approx((1 / 1.8) / (1 / 1.8 + 1 / 2.2))
    b = by["BTTS Yes"]
    assert b["close_fair"] is None and b["clv"] is None and b["close_book"] is None and b["outcome"] == 1


def test_handicap_only_at_closing_line():
    x = {"bfe_close_ah": {"line": -0.5, "home": 1.9, "away": 1.9}}
    assert v.close_fair(ba("Handicap", "", "Home (-0.5)", 2), x) == pytest.approx(0.5)
    assert v.close_fair(ba("Handicap", "", "Away (0.5)", 2), x) == pytest.approx(0.5)
    assert v.close_fair(ba("Handicap", "", "Home (-1.5)", 2), x) is None


def test_dedupe_and_fill_later(tmp_path):
    setup(tmp_path, LEGS, fd=None)  # no football-data yet: close null
    v.main(["--data-root", str(tmp_path), "--date", D])
    v.main(["--data-root", str(tmp_path), "--date", D])
    assert len(rows(tmp_path)) == 4 and all(r["close_fair"] is None for r in rows(tmp_path))
    setup_fd = [fd_match()]
    (tmp_path / "football_data_uk").mkdir()
    with gzip.open(tmp_path / "football_data_uk" / "matches.jsonl.gz", "wt", encoding="utf-8") as f:
        f.writelines(json.dumps(m) + "\n" for m in [fd_match("2026-11-01", "Liverpool", "Arsenal"),
                                                    fd_match("2026-11-02", "Chelsea", "Everton")] + setup_fd)
    v.main(["--data-root", str(tmp_path), "--date", D])
    r = rows(tmp_path)
    assert len(r) == 4 and {x["type_key"]: x["close_fair"] is not None for x in r}["1X2 Home"]


def test_missing_files_are_skipped_exit_zero(tmp_path, capsys):
    assert v.main(["--data-root", str(tmp_path), "--date", D]) == 0
    assert "no method file" in capsys.readouterr().out
    assert not (tmp_path / "learning" / "v6_shadow.jsonl").exists()
    setup(tmp_path, LEGS, result=False)
    assert v.main(["--data-root", str(tmp_path), "--date", D]) == 0
    assert "no results file" in capsys.readouterr().out


def test_grading_loss_and_ungraded_without_book_as(tmp_path):
    setup(tmp_path, [leg("1X2 Away", ba("1X2", "", "Away", 4.0), 4.0), {**leg("x", None, 2.0), "type_key": "no rule"}])
    v.main(["--data-root", str(tmp_path), "--date", D])
    by = {r["type_key"]: r for r in rows(tmp_path)}
    assert by["1X2 Away"]["outcome"] == 0 and by["no rule"]["outcome"] is None


def test_v6_shaped_leg_reads_nested_fields_and_refund_p_hat(tmp_path):
    fd = {"elo_p_home": 0.5, "elo_p_draw": 0.25, "elo_p_away": 0.25, "fd_home": {"gf": 1.5}, "fd_away": {"gf": 1.0}}
    lg = {"eventId": EID, "type_key": "AH home", "book_as": ba("Handicap", "", "Home (-1)", 2.0), "odds": 2.0,
          "p": 0.137, "push": 0.3,
          "v6": {"p_mkt": 0.45, "p_hat": 0.666, "p_power": 0.44, "p_shin": 0.43, "p_push": 0.3,
                 "family": "handicap", "fd": fd}}
    setup(tmp_path, [lg])  # 2-1 home win on a -1 handicap: push
    v.main(["--data-root", str(tmp_path), "--date", D])
    r = rows(tmp_path)[0]
    assert (r["p_hat"], r["p_mkt"], r["p_power"], r["p_shin"], r["p_push"]) == (0.666, 0.45, 0.44, 0.43, 0.3)
    assert r["family"] == "handicap" and r["outcome"] == "push"
    assert r["fd_present"] is True and r["fd"]["elo"] == [0.5, 0.25, 0.25] and r["fd"]["h"]["gf"] == 1.5


def test_unmatched_fixture_reasons_are_counted_in_one_line(tmp_path):
    setup(tmp_path, [LEGS[0]], fd=[fd_match("2026-11-09", "Liverpool", "Everton")])
    lines = []
    fdx = v.FdIndex(tmp_path)
    m = json.loads((tmp_path / "oracle_engine" / f"method_{D}.json").read_text(encoding="utf-8"))
    m["records"][0]["leagueId"] = "sr:tournament:999999"
    (tmp_path / "oracle_engine" / f"method_{D}.json").write_text(json.dumps(m), encoding="utf-8")
    v.rows_for_day(D, tmp_path, fdx, note=lines.append)
    assert len(lines) == 1 and "league not covered 1" in lines[0]


def test_corrupt_matches_file_does_not_crash(tmp_path):
    (tmp_path / "football_data_uk").mkdir()
    (tmp_path / "football_data_uk" / "matches.jsonl.gz").write_bytes(b"garbage")
    fdx = v.FdIndex(tmp_path)
    assert fdx.matches is None and fdx.find({"home": "A", "away": "B"}, D) == {}
