"""Results & settlement board (owner 2026-12-05): grading against a real results feed, slip verdicts and the HTML.

No network: every input is a small file tree under `tmp_path`, shaped exactly like the live one
(`.tmp/booking/<date>.json`, `.tmp/oracle_engine/method_<date>.json`, `.tmp/results/results_<date>.json`).
"""
import json

from tools import render_results_board as R
from tools import results_board as RB

DATE = "2026-12-05"


def _leg(event, market, sp, sel, odds, slip, type_key, tier=0):
    return {"eventId": event, "slip": slip, "typeKey": type_key, "odds": odds, "tier": tier,
            "fixture": f"{event} home v {event} away", "league": "Test League",
            "kickoff": f"{DATE}T12:00:00Z",
            "bookAs": {"market_name": market, "specifier": sp, "selection_desc": sel, "odds": odds}}


def _fixture(root, *, results=None, booking=None, method=None):
    tmp = root / ".tmp"
    (tmp / "booking").mkdir(parents=True, exist_ok=True)
    (tmp / "oracle_engine").mkdir(parents=True, exist_ok=True)
    (tmp / "results").mkdir(parents=True, exist_ok=True)
    if booking is not None:
        (tmp / "booking" / f"booking_{DATE}.json").write_text(json.dumps(booking), encoding="utf-8")
    if method is not None:
        (tmp / "oracle_engine" / f"method_{DATE}.json").write_text(json.dumps(method), encoding="utf-8")
    if results is not None:
        (tmp / "results" / f"results_{DATE}.json").write_text(
            json.dumps({"header": {"date": DATE}, "results": results}), encoding="utf-8")
    return root


def _record(event, senior=True, women=False, league="Test League"):
    return {"eventId": event, "home": f"{event} home", "away": f"{event} away", "league": league,
            "kickoff_utc": f"{DATE}T12:00:00Z",
            "labels": {"senior": senior, "women": women, "cup": False, "thin": False},
            "candidates": [{"eventId": event, "type_key": f"{event}|key", "market_id": f"mid-{event}",
                            "family": "RESULT", "tier": 0}]}


def _world(tmp_path):
    """Two slips settle (one WON, one LOST), one is PENDING; e1's leg is doubled onto slip D."""
    results = [
        {"event_id": "e1", "home": "H1", "away": "A1", "home_goals": 2, "away_goals": 0,
         "home_goals_ht": 1, "away_goals_ht": 0},
        {"event_id": "e2", "home": "H2", "away": "A2", "home_goals": 1, "away_goals": 1,
         "home_goals_ht": 0, "away_goals_ht": 0},
        {"event_id": "e3", "home": "H3", "away": "A3", "home_goals": 0, "away_goals": 1,
         "home_goals_ht": 0, "away_goals_ht": 1},
        # e4 has no row at all -> its leg must stay pending, never a loss.
    ]
    legs = [
        _leg("e1", "1X2", "", "home", 1.5, "A", "e1|key"),
        _leg("e2", "GG/NG", "", "Yes", 1.8, "A", "e2|key"),
        _leg("e3", "1X2", "", "home", 2.0, "B", "e3|key"),
        _leg("e4", "Over/Under", "total=1.5", "Over 1.5", 1.2, "C", "e4|key"),
        _leg("e1", "1X2", "", "home", 1.5, "D", "e1|key"),  # same leg, second slip
    ]
    booking = {
        "date": DATE, "slipOrder": ["A", "B", "C", "D"],
        "tickets": [
            {"kind": "A", "label": "Slip A", "code": "AAA", "totalOdds": 2.7, "plannedLegs": 2, "booked": 2},
            {"kind": "B", "label": "Slip B", "code": "BBB", "totalOdds": 2.0, "plannedLegs": 1, "booked": 1},
            {"kind": "C", "label": "Slip C", "code": "CCC", "totalOdds": 1.2, "plannedLegs": 1, "booked": 1,
             "droppedLegs": ["e9"]},
            {"kind": "D", "label": "Slip D", "code": "DDD", "totalOdds": 1.5, "plannedLegs": 1, "booked": 1},
        ],
        "legs": legs,
    }
    method = {
        "METHOD_VERSION": "test-1",
        "records": [_record("e1"), _record("e2", senior=False), _record("e3"), _record("e4", women=True)],
        "slips": {},
    }
    return _fixture(tmp_path, results=results, booking=booking, method=method)


def test_legs_are_graded_by_the_shared_grader(tmp_path):
    b = RB.build(_world(tmp_path), DATE, fetch=False)
    st = {(r["eventId"], r["market"], r["selection"]): r["status"] for r in b["fixtures"]}
    assert st[("e1", "1X2", "home")] == "win"
    assert st[("e2", "GG/NG", "Yes")] == "win"
    assert st[("e3", "1X2", "home")] == "loss"
    assert st[("e4", "Over/Under", "Over 1.5")] == "pending"


def test_a_leg_on_two_slips_is_graded_once_and_names_both(tmp_path):
    b = RB.build(_world(tmp_path), DATE, fetch=False)
    e1 = next(r for r in b["fixtures"] if r["eventId"] == "e1")
    assert sorted(e1["slips"]) == ["A", "D"]
    assert len(b["fixtures"]) == 4          # 5 booked legs, e1 deduped
    assert b["counts"]["legs"] == 4


def test_slip_verdicts_are_won_lost_and_pending(tmp_path):
    b = RB.build(_world(tmp_path), DATE, fetch=False)
    v = {s["kind"]: s for s in b["slips"]}
    assert v["A"]["verdict"] == "WON" and v["A"]["won"] == 2 and v["A"]["lost"] == 0
    assert v["A"]["return_unit"] == 2.7                       # total odds paid out only on a won slip
    assert v["B"]["verdict"] == "LOST" and v["B"]["lost"] == 1 and v["B"]["return_unit"] == 0.0
    assert v["C"]["verdict"] == "PENDING" and v["C"]["pending"] == 1
    assert v["D"]["verdict"] == "WON"
    c = b["counts"]
    assert (c["slips"], c["slips_won"], c["slips_lost"], c["slips_pending"]) == (4, 2, 1, 1)


def test_pending_is_never_counted_as_a_loss(tmp_path):
    b = RB.build(_world(tmp_path), DATE, fetch=False)
    c = b["counts"]
    assert (c["legs"], c["won"], c["lost"], c["pending"], c["decided"]) == (4, 2, 1, 1, 3)
    assert c["hit_pct"] == 66.7                               # 2 of 3 decided, the pending leg excluded
    pend = b["pending"][0]
    assert "no final score" in pend["why"]


def test_analysis_groups_by_family_league_audience_and_price(tmp_path):
    b = RB.build(_world(tmp_path), DATE, fetch=False)
    a = b["analysis"]
    assert [r["name"] for r in a["by_family"]] == ["RESULT"]
    assert a["by_league"][0]["name"] == "Test League"
    aud = {r["name"]: r for r in a["by_audience"]}
    assert aud["Senior"]["legs"] == 2 and aud["Junior / reserve / youth"]["legs"] == 1 and aud["Women"]["legs"] == 1
    assert [r["name"] for r in a["by_price_band"]] == ["1.00-1.29", "1.30-1.59", "1.60-1.99", "2.00-2.99"]
    assert [r["fixture"] for r in a["best_wins"]] == ["e2 home v e2 away", "e1 home v e1 away"]  # odds desc


def test_render_marks_each_status_and_escapes_html(tmp_path):
    b = RB.build(_world(tmp_path), DATE, fetch=False)
    b["fixtures"][0]["selection"] = "<img src=x onerror=1>"
    page = R.render(b)
    assert "<img src=x" not in page and "&lt;img src=x" in page
    assert "Tier 1" in page and "Tier 2" in page and "Tier 3" in page
    assert "v-WON" in page and "v-LOST" in page and "v-PENDING" in page
    assert "12:00Z" not in page and "13:00" in page            # kick-off shown in WAT


def test_cli_writes_the_html_and_refuses_an_empty_board(tmp_path):
    root = _world(tmp_path)
    board = RB.build(root, DATE, fetch=False)
    bpath, hpath = tmp_path / "b.json", tmp_path / "b.html"
    bpath.write_text(json.dumps(board), encoding="utf-8")
    assert R.main(["--board", str(bpath), "--out", str(hpath)]) == 0
    assert "ORACLE results" in hpath.read_text(encoding="utf-8")

    empty = tmp_path / "e.json"
    empty.write_text(json.dumps({"counts": {"legs": 0}}), encoding="utf-8")
    assert R.main(["--board", str(empty), "--out", str(tmp_path / "e.html")]) == 2
    assert not (tmp_path / "e.html").exists()


def test_missing_inputs_degrade_instead_of_raising(tmp_path):
    b = RB.build(tmp_path, DATE, fetch=False)                  # nothing on disk at all
    assert b["counts"]["legs"] == 0 and b["slips"] == []
    assert R.main(["--board", str(tmp_path / "nope.json"), "--out", str(tmp_path / "o.html")]) == 2


def test_cli_writes_the_board_json(tmp_path):
    root = _world(tmp_path)
    out = tmp_path / "board.json"
    assert RB.main(["--date", DATE, "--no-fetch", "--root", str(root), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["counts"]["slips_won"] == 2
