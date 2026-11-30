"""Offline tests for the BetExplorer second final-score source in tools/fetch_results.py (D7, 2026-11-30).

The HTML is a trimmed REAL BetExplorer day-results page (fetched 2026-11-30 for 2026-11-29):
tools/fixtures/match_results/betexplorer_day_2026-11-29.html. No network anywhere.

Run: py -3 -m pytest tools/test_fetch_results_second_source_2026_11_30.py -q
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import fetch_results as fr  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "match_results" / "betexplorer_day_2026-11-29.html"
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
DATE = "2026-11-29"


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    monkeypatch.setenv("ORACLE_RESULTS_WORKERS", "1")
    monkeypatch.setattr(fr, "_match_details_counts", lambda n: None)
    monkeypatch.setattr(fr, "_player_shots_field", lambda n: {})


@pytest.fixture(scope="module")
def be_rows():
    return fr.parse_betexplorer_day(FIXTURE.read_text(encoding="utf-8"))


def _rec(n: int, home: str, away: str, ko: str = "2026-11-29T14:00:00Z") -> dict:
    return {"eventId": f"sr:match:{n}", "home": home, "away": away, "kickoff_utc": ko,
            "candidates": [{"type_key": "x"}]}


def _gismo(monkeypatch, scores: dict[int, tuple[int, int]]):
    """Every fixture's gismo document: match `<n>` has result `scores[n]`, or no entry (unplayed)."""
    def doc(uid, tid):
        return {"matches": [
            {"_id": n, "result": {"home": h, "away": a, "period": "nt"},
             "periods": {"ft": {"home": h, "away": a}, "p1": {"home": 0, "away": 0}},
             "corners": {"home": 5, "away": 4}}
            for n, (h, a) in scores.items()]}
    monkeypatch.setattr(fr, "_match_info_ids",
                        lambda n: {"home": {"uid": 10, "id": 1}, "away": {"uid": 20, "id": 2}})
    monkeypatch.setattr(fr, "_lastx", doc)


def _run(records, rows, prior=None):
    return fr.fetch_results({"records": records}, DATE, NOW, prior=prior,
                            second_source=(lambda days: rows) if rows is not None else None)


# ---- parsing the real page -----------------------------------------------------------------

def test_parser_keeps_only_plain_final_scores(be_rows):
    teams = {r["teams"] for r in be_rows}
    assert "Esperance Tunis - Wiliete" in teams and "Eyupspor - Basaksehir" in teams
    # postponed / cancelled / abandoned / awarded / not started never become a row (never 0-0)
    for gone in ("Ben Aknoun - MC Alger", "Tzeirey Um El Fahem - Hapoel Karmiel", "Cleethorpes - Quorn",
                 "Socorro W - America EC W", "Biskra - Rouisset"):
        assert gone not in teams
    row = next(r for r in be_rows if r["teams"] == "Esperance Tunis - Wiliete")
    assert (row["hg"], row["ag"], row["hg_ht"], row["ag_ht"], row["date"]) == (3, 0, 2, 0, "2026-11-28")
    assert row["league"] == "Africa: CAF Champions League"


def test_parser_skips_extra_time_and_penalty_rows():
    html = ('<tr class="js-tournament"><th><a class="table-main__tournament" href="/x/">X: L</a></th></tr>'
            '<tr data-dt="29,11,2026,14,00"><td class="table-main__tt"><a href="/m/">A - B</a></td>'
            '<td class="table-main__result"><a href="/m/"><strong>1:0 <span>AET</span></strong></a></td></tr>'
            '<tr data-dt="29,11,2026,14,00"><td class="table-main__tt"><a href="/m/">C - D</a></td>'
            '<td class="table-main__result"><a href="/m/"><strong>2:2 <span>AfP</span></strong></a></td></tr>'
            '<tr data-dt="29,11,2026,14,00"><td class="table-main__tt"><a href="/m/">E - F</a></td>'
            '<td class="table-main__result"><a href="/m/"><strong>0:0</strong></a></td></tr>')
    assert [r["teams"] for r in fr.parse_betexplorer_day(html)] == ["E - F"]


def test_a_row_without_a_result_cannot_swallow_the_next_row():
    html = ('<tr data-dt="29,11,2026,14,00"><td class="table-main__tt"><a href="/m/">A - B</a></td>'
            '<td class="table-main__odds"></td></tr>'
            '<tr data-dt="29,11,2026,16,00"><td class="table-main__tt"><a href="/m/">C - D</a></td>'
            '<td class="table-main__result"><a href="/m/"><strong>3:1</strong></a></td></tr>')
    rows = fr.parse_betexplorer_day(html)
    assert [(r["teams"], r["hg"], r["ag"]) for r in rows] == [("C - D", 3, 1)]


# ---- team matching -------------------------------------------------------------------------

def test_matching_respects_women_and_youth_and_dates(be_rows):
    # senior men match the senior row, not the Women's or U19/U21 row of the same club
    hit = fr.find_betexplorer_row(be_rows, "Ibis", "America PE", DATE)
    assert (hit["hg"], hit["ag"]) == (2, 1)
    hit = fr.find_betexplorer_row(be_rows, "Ibis W", "America PE W", DATE)
    assert (hit["hg"], hit["ag"]) == (0, 2)
    assert fr.find_betexplorer_row(be_rows, "Obolon U21", "Zorya U21", DATE)["hg"] == 1
    assert fr.find_betexplorer_row(be_rows, "Eyupspor U19", "Istanbul Basaksehir U19", DATE)["hg"] == 2
    assert fr.find_betexplorer_row(be_rows, "Eyupspor", "Istanbul Basaksehir FK", "2026-12-05") is None
    assert fr.find_betexplorer_row(be_rows, "Totally", "Unknown", DATE) is None


def test_same_pairing_with_two_scores_on_the_nearest_date_is_ambiguous():
    rows = [{"teams": "A FC - B FC", "date": "2026-11-29", "hg": 1, "ag": 0, "hg_ht": None, "ag_ht": None},
            {"teams": "A FC - B FC", "date": "2026-11-29", "hg": 2, "ag": 2, "hg_ht": None, "ag_ht": None}]
    assert fr.find_betexplorer_row(rows, "A", "B", DATE) is None


# ---- the flow ------------------------------------------------------------------------------

def test_fills_a_missing_score(monkeypatch, be_rows):
    _gismo(monkeypatch, {})                      # gismo has no result for the fixture
    blob, c = _run([_rec(1, "Esperance Tunis", "Wiliete", "2026-11-28T17:00:00Z")], be_rows)
    (row,) = blob["results"]
    assert (row["home_goals"], row["away_goals"], row["home_goals_ht"], row["away_goals_ht"]) == (3, 0, 2, 0)
    assert row["source"] == "betexplorer" and row["event_id"] == "sr:match:1"
    assert "corners" not in row and "cards" not in row          # absent, never zero-filled
    assert (c["filled"], c["resolved"], c["unplayed"], c["errors"], c["disputed"]) == (1, 1, 0, 0, 0)
    assert "disputed" not in blob["header"]


def test_agreeing_scores_are_confirmed(monkeypatch, be_rows):
    _gismo(monkeypatch, {1: (3, 0)})
    blob, c = _run([_rec(1, "Esperance Tunis", "Wiliete", "2026-11-28T17:00:00Z")], be_rows)
    (row,) = blob["results"]
    assert row["source"] == "gismo-lastx" and row["confirmed_by"] == "betexplorer"
    assert row["corners"] == {"home": 5, "away": 4}                 # gismo's richer row is untouched
    assert (c["confirmed"], c["disputed"], c["filled"], c["resolved"]) == (1, 0, 0, 1)


def test_disagreeing_scores_are_held_ungraded_and_logged(monkeypatch, be_rows, capsys):
    _gismo(monkeypatch, {1: (2, 2), 2: (2, 1)})
    recs = [_rec(1, "Eyupspor", "Istanbul Basaksehir FK"),      # gismo 2-2, BetExplorer 1-5
            _rec(2, "Ibis", "America PE", "2026-11-29T23:00:00Z")]  # agrees 2-1
    blob, c = _run(recs, be_rows)
    assert [r["event_id"] for r in blob["results"]] == ["sr:match:2"]
    (d,) = blob["header"]["disputed"]
    assert (d["event_id"], d["gismo_score"], d["betexplorer_score"]) == ("sr:match:1", [2, 2], [1, 5])
    assert (c["disputed"], c["confirmed"], c["resolved"]) == (1, 1, 1)
    err = capsys.readouterr().err
    assert "DISPUTED sr:match:1" in err and "2-2" in err and "1-5" in err


def test_source_down_leaves_behaviour_unchanged(monkeypatch, be_rows):
    _gismo(monkeypatch, {1: (2, 2)})
    recs = [_rec(1, "Eyupspor", "Istanbul Basaksehir FK"), _rec(2, "Nobody", "Unseen")]
    base, base_c = _run(recs, None)

    def boom(days):
        raise OSError("betexplorer unreachable")

    for second in (boom, lambda days: [], lambda days: None):
        blob, c = fr.fetch_results({"records": recs}, DATE, NOW, second_source=second)
        assert blob["results"] == base["results"] and c == base_c
        assert "disputed" not in blob["header"]


def test_betexplorer_rows_swallows_page_failures(monkeypatch, capsys):
    pages = {"2026-11-29": FIXTURE.read_text(encoding="utf-8")}
    sleeps: list[float] = []

    def fake(day):
        if day not in pages:
            raise TimeoutError("slow")
        return pages[day]

    monkeypatch.setattr(fr, "_fetch_betexplorer_day", fake)
    monkeypatch.setattr(fr.time, "sleep", sleeps.append)
    rows = fr.betexplorer_rows(["2026-11-30", "2026-11-29"])
    assert rows and all("hg" in r for r in rows)
    assert sleeps == [fr.BE_PACE_SEC] and fr.BE_PACE_SEC >= 2.0   # politeness between page requests
    assert "betexplorer 2026-11-30 failed" in capsys.readouterr().err
    monkeypatch.setattr(fr, "_fetch_betexplorer_day", lambda day: (_ for _ in ()).throw(OSError("down")))
    assert fr.betexplorer_rows(["2026-11-29"]) == []


def test_postponed_abandoned_awarded_are_not_graded_as_zero_zero(monkeypatch, be_rows):
    _gismo(monkeypatch, {})
    recs = [_rec(1, "Ben Aknoun", "MC Alger", "2026-11-29T14:00:00Z"),          # POSTP.
            _rec(2, "Cleethorpes", "Quorn", "2026-11-29T16:00:00Z"),            # ABN. (2:3 shown)
            _rec(3, "Socorro W", "America EC W", "2026-11-29T19:00:00Z"),       # AWA. (3:0 shown)
            _rec(4, "Tzeirey Um El Fahem", "Hapoel Karmiel", "2026-11-29T14:00:00Z")]  # CAN.
    blob, c = _run(recs, be_rows)
    assert blob["results"] == []
    assert (c["filled"], c["disputed"], c["confirmed"], c["unplayed"]) == (0, 0, 0, 4)


def test_a_gismo_score_is_not_disputed_by_a_postponed_betexplorer_row(monkeypatch, be_rows):
    _gismo(monkeypatch, {1: (1, 1)})
    blob, c = _run([_rec(1, "Ben Aknoun", "MC Alger")], be_rows)
    assert [r["home_goals"] for r in blob["results"]] == [1] and "disputed" not in blob["header"]
    assert c["confirmed"] == 0


def test_a_dispute_stays_held_on_rerun_while_betexplorer_is_down(monkeypatch, be_rows):
    _gismo(monkeypatch, {1: (2, 2)})
    recs = [_rec(1, "Eyupspor", "Istanbul Basaksehir FK")]
    first, _ = _run(recs, be_rows)
    assert first["results"] == [] and first["header"]["disputed"]
    # rerun: BetExplorer empty (down) -> same gismo score is still held; a changed score is not
    again, _ = fr.fetch_results({"records": recs}, DATE, NOW, prior=first, second_source=lambda d: [])
    assert again["results"] == [] and [d["event_id"] for d in again["header"]["disputed"]] == ["sr:match:1"]
    third, c3 = fr.fetch_results({"records": recs}, DATE, NOW, prior=first,
                                 second_source=lambda d: [{"teams": "X - Y", "date": DATE, "hg": 0, "ag": 0,
                                                           "hg_ht": None, "ag_ht": None}])
    assert third["results"] == [] and [d["event_id"] for d in third["header"]["disputed"]] == ["sr:match:1"]
    assert c3["disputed"] == 1 and c3["resolved"] == 0
    _gismo(monkeypatch, {1: (1, 5)})                                   # gismo now agrees with BetExplorer
    fixed, c4 = fr.fetch_results({"records": recs}, DATE, NOW, prior=first,
                                 second_source=lambda d: be_rows)
    assert [r["confirmed_by"] for r in fixed["results"]] == ["betexplorer"] and c4["disputed"] == 0


def test_a_betexplorer_filled_row_is_retried_on_gismo_next_run(monkeypatch, be_rows):
    rec = _rec(1, "Esperance Tunis", "Wiliete", "2026-11-28T17:00:00Z")
    _gismo(monkeypatch, {})
    first, _ = _run([rec], be_rows)
    assert first["results"][0]["source"] == "betexplorer"
    _gismo(monkeypatch, {1: (3, 0)})
    second, c = _run([rec], be_rows, prior=first)
    assert second["results"][0]["source"] == "gismo-lastx" and c["confirmed"] == 1


def test_default_call_has_no_second_source(monkeypatch):
    """Backwards compatible: without `second_source` nothing is fetched and counts keep their old keys."""
    _gismo(monkeypatch, {1: (2, 2)})
    monkeypatch.setattr(fr, "betexplorer_rows", lambda days: pytest.fail("must not be called"))
    blob, c = fr.fetch_results({"records": [_rec(1, "Eyupspor", "Istanbul Basaksehir FK")]}, DATE, NOW)
    assert set(c) == {"fixtures", "resolved", "unplayed", "errors"} and len(blob["results"]) == 1


def test_main_wires_betexplorer_and_never_resurrects_a_disputed_row(monkeypatch, tmp_path, be_rows):
    _gismo(monkeypatch, {1: (2, 2)})
    method = tmp_path / "method.json"
    method.write_text(json.dumps({"records": [_rec(1, "Eyupspor", "Istanbul Basaksehir FK")]}), encoding="utf-8")
    out = tmp_path / "results.json"
    out.write_text(json.dumps({"header": {}, "results": [
        {"event_id": "sr:match:1", "home": "Eyupspor", "away": "Istanbul Basaksehir FK",
         "home_goals": 2, "away_goals": 2, "source": "gismo-lastx"}]}), encoding="utf-8")
    monkeypatch.setattr(fr, "betexplorer_rows", lambda days: be_rows)
    assert fr.main(["--date", DATE, "--method", str(method), "--out", str(out)]) == 0
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["results"] == [] and saved["header"]["disputed"][0]["betexplorer_score"] == [1, 5]
    # the kill switch
    monkeypatch.setenv("ORACLE_RESULTS_SECOND_SOURCE", "off")
    monkeypatch.setattr(fr, "betexplorer_rows", lambda days: pytest.fail("second source is off"))
    out.unlink()
    assert fr.main(["--date", DATE, "--method", str(method), "--out", str(out)]) == 0
    assert len(json.loads(out.read_text(encoding="utf-8"))["results"]) == 1
