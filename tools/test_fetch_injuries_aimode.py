"""fetch_injuries_aimode: pure parsing on canned AI-Mode answers + offline wiring.
No browser, no network: the asker is a stub and the store/cache live in tmp_path."""
import json
from datetime import datetime, timezone

try:
    import fetch_injuries_aimode as fi
except ImportError:  # repo root on sys.path instead of tools/
    from tools import fetch_injuries_aimode as fi

# Real answer shape captured live on 2026-10-12 (page chrome stripped by extract_answer).
CANNED_LIVE = """Here is the team news, suspension breakdown, and match official info for tonight's Premier League clash.
Coventry City
Haji Wright – Out (Quad)
Luke Woolfenden – Out (Knee)
Taiwo Awoniyi – Suspended
Milan van Ewijk – Doubtful (Hamstring)
Newcastle United
Newcastle deals with several sidelined and doubtful players including Ewen Jaouen, Joelinton, Dan Burn, and Tino Livramento. For the complete breakdown of injuries and fitness updates, please visit Sports Mole.
Match Officials
Referee: John Brooks
VAR: Constantine Hatzidakis"""

CANNED_INLINE = """**Arsenal:** Bukayo Saka (hamstring, doubtful), Gabriel Jesus – out (knee)
**Chelsea:** No known injuries or suspensions."""

CANNED_BULLETS = """### Real Madrid
- Dani Carvajal: out with a knee ligament injury
- Eder Militao: suspended (yellow card accumulation)
### Getafe
- No new injury concerns reported."""

CANNED_UNKNOWN = ("I couldn't find reliable team news for this fixture yet. "
                  "Check the clubs' official websites closer to kickoff.")

CANNED_NO_STATUS = """Arsenal
Bukayo Saka – likely to start
Chelsea
Cole Palmer – in good form"""


def test_live_shape_listed_and_prose_names():
    p = fi.parse_injuries_answer(CANNED_LIVE, "Coventry City", "Newcastle")
    assert p["status"] == "found" and p["home_status"] == "listed" and p["away_status"] == "listed"
    by = {x["name"]: x for x in p["home"]}
    assert by["Haji Wright"] == {"name": "Haji Wright", "type": "out", "reason": "Quad"}
    assert by["Taiwo Awoniyi"]["type"] == "suspended"
    assert by["Milan van Ewijk"]["type"] == "doubtful" and by["Milan van Ewijk"]["reason"] == "Hamstring"
    # Prose list: names only, status honestly "unspecified" (never invented).
    assert [x["name"] for x in p["away"]] == ["Ewen Jaouen", "Joelinton", "Dan Burn", "Tino Livramento"]
    assert {x["type"] for x in p["away"]} == {"unspecified"}


def test_inline_team_headings_and_none_reported_side():
    p = fi.parse_injuries_answer(CANNED_INLINE, "Arsenal", "Chelsea FC")
    assert [(x["name"], x["type"], x["reason"]) for x in p["home"]] == [
        ("Bukayo Saka", "doubtful", "hamstring"), ("Gabriel Jesus", "out", "knee")]
    assert p["away"] == [] and p["away_status"] == "none_reported" and p["status"] == "found"


def test_bullets_and_suspension_reason():
    p = fi.parse_injuries_answer(CANNED_BULLETS, "Real Madrid", "Getafe")
    assert [(x["name"], x["type"]) for x in p["home"]] == [("Dani Carvajal", "out"), ("Eder Militao", "suspended")]
    assert p["home"][1]["reason"] == "yellow card accumulation"
    assert p["away_status"] == "none_reported"


def test_unknown_answer_is_unknown_not_invented():
    p = fi.parse_injuries_answer(CANNED_UNKNOWN, "Arsenal", "Chelsea")
    assert p["status"] == "unknown" and p["home"] == [] and p["away"] == []
    assert p["home_status"] == p["away_status"] == "unknown"
    assert fi.parse_injuries_answer("", "A", "B")["status"] == "unknown"


def test_names_without_a_status_word_are_dropped():
    p = fi.parse_injuries_answer(CANNED_NO_STATUS, "Arsenal", "Chelsea")
    assert p["status"] == "unknown" and p["home"] == [] and p["away"] == []


def test_global_no_injuries_is_none_reported():
    p = fi.parse_injuries_answer("Both teams are expected to be at full strength with no reported absences.",
                                 "Arsenal", "Chelsea")
    assert p["status"] == "none_reported"


def test_extract_answer_strips_chrome_and_sources():
    q = "Coventry vs Newcastle: list injuries"
    page = ("Skip to main content\nBefore you continue to Google\nSearch Results\n" + q +
            "\nCoventry\nA B – Out (Knee)\n \nESPN\nSome headline Referee: Should Notappear\n")
    ans = fi.extract_answer(page, q)
    assert ans.splitlines() == ["Coventry", "A B – Out (Knee)"]
    assert "Before you continue" not in ans and "Notappear" not in ans


def test_blocked_page_detection():
    assert fi.is_blocked_page("Our systems have detected unusual traffic from your computer network")
    assert not fi.is_blocked_page(CANNED_LIVE)


def _events():
    return [
        {"eventId": "e1", "home": "Arsenal", "away": "Chelsea", "league": "Premier League",
         "kickoff_utc": "2026-10-12T19:00:00Z", "marketCount": 900},
        {"eventId": "e2", "home": "Real Madrid", "away": "Getafe", "league": "La Liga",
         "kickoff_utc": "2026-10-12T20:00:00Z", "marketCount": 1500},
        {"eventId": "e3", "home": "Arsenal U21", "away": "Chelsea U21", "league": "x",
         "kickoff_utc": "2026-10-12T20:00:00Z", "marketCount": 9999},
        {"eventId": "e4", "home": "SRL Team A", "away": "SRL Team B", "league": "Simulated Reality League",
         "kickoff_utc": "2026-10-12T20:00:00Z", "marketCount": 9999},
        {"eventId": "e5", "home": "Early", "away": "Done", "league": "x",
         "kickoff_utc": "2026-10-12T08:00:00Z", "marketCount": 5000},
        {"eventId": "e6", "home": "Other", "away": "Day", "league": "x",
         "kickoff_utc": "2026-10-13T08:00:00Z", "marketCount": 5000},
    ]


def test_select_fixtures_filters_and_prioritises():
    now = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)
    sel = fi.select_fixtures(_events(), "2026-10-12", now)
    assert [f["eventId"] for f in sel] == ["e2", "e1"]  # youth/SRL/started/other-day dropped, bigger book first
    assert [f["eventId"] for f in fi.select_fixtures(_events(), "2026-10-12", None)] == ["e5", "e2", "e1"]


def test_collect_answers_caps_caches_and_never_requeries(tmp_path):
    fx = fi.select_fixtures(_events(), "2026-10-12", None)  # e5, e2, e1
    cache = tmp_path / "raw.json"
    calls = []

    def ask(q):
        calls.append(q)
        return "Search Results\n" + q + "\nArsenal\nA B – Out (Knee)"

    st = fi.collect_answers(fx, "2026-10-12", cache, ask, max_queries=2, sleep_s=0, sleep=lambda s: None)
    assert st["queried"] == 2 and st["over_cap"] == 1 and len(calls) == 2
    st2 = fi.collect_answers(fx, "2026-10-12", cache, ask, max_queries=2, sleep_s=0, sleep=lambda s: None)
    assert st2["cached"] == 2 and st2["queried"] == 1 and len(calls) == 3  # only the missing one
    assert fi.collect_answers(fx, "2026-10-12", cache, None)["queried"] == 0  # offline never asks


def test_collect_answers_stops_on_captcha_and_on_empty_streak(tmp_path):
    fx = fi.select_fixtures(_events(), "2026-10-12", None)
    st = fi.collect_answers(fx, "2026-10-12", tmp_path / "a.json",
                            lambda q: "unusual traffic from your computer", sleep_s=0, sleep=lambda s: None)
    assert st["blocked"] is True and st["queried"] == 1
    st = fi.collect_answers(fx, "2026-10-12", tmp_path / "b.json", lambda q: None, sleep_s=0, sleep=lambda s: None)
    assert st["queried"] == 3 and not st["blocked"]


def test_merge_into_store_adds_found_only_and_keeps_other_sources(tmp_path):
    store = tmp_path / "injuries.json"
    store.write_text(json.dumps({"injuries": [
        {"home": "Arsenal", "away": "Chelsea", "home_injuries": [{"name": "X"}], "away_injuries": [],
         "home_count": 1, "away_count": 0}]}), encoding="utf-8")
    rows = [
        {"eventId": "e1", "home": "Arsenal", "away": "Chelsea", "status": "found", "home_injuries": [{"name": "Y"}],
         "away_injuries": [], "home_count": 1, "away_count": 0, "home_status": "listed", "away_status": "unknown",
         "source": fi.SOURCE, "fetchedAt": "t", "evidence": "e"},
        {"eventId": "e2", "home": "Real Madrid", "away": "Getafe", "status": "found",
         "home_injuries": [{"name": "Z", "type": "out", "reason": ""}], "away_injuries": [], "home_count": 1,
         "away_count": 0, "home_status": "listed", "away_status": "none_reported", "source": fi.SOURCE,
         "fetchedAt": "t", "evidence": "e"},
        {"eventId": "e3", "home": "A", "away": "B", "status": "unknown", "home_injuries": [], "away_injuries": [],
         "home_count": 0, "away_count": 0, "home_status": "unknown", "away_status": "unknown",
         "source": fi.SOURCE, "fetchedAt": "t", "evidence": ""},
    ]
    assert fi.merge_into_store(rows, store) == 1
    data = json.loads(store.read_text(encoding="utf-8"))["injuries"]
    assert len(data) == 2
    assert data[0]["home_injuries"] == [{"name": "X"}]  # API-Football entry untouched
    assert data[1]["home"] == "Real Madrid" and data[1]["source"] == "google_ai_mode"
    # Re-merge replaces the AI-mode entry in place (idempotent), never duplicates.
    assert fi.merge_into_store(rows, store) == 1
    assert len(json.loads(store.read_text(encoding="utf-8"))["injuries"]) == 2


def test_main_offline_fixture_file_end_to_end(tmp_path):
    sidecar = tmp_path / "sidecar.json"
    sidecar.write_text(json.dumps({"date": "2026-10-12", "events": _events()}), encoding="utf-8")
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"e1": CANNED_INLINE, "e2": CANNED_UNKNOWN}), encoding="utf-8")
    out, store = tmp_path / "aimode", tmp_path / "store" / "injuries.json"
    rc = fi.main(["--sidecar", str(sidecar), "--fixture-file", str(answers), "--include-started",
                  "--date", "2026-10-12", "--out-dir", str(out), "--store", str(store)])
    assert rc == 0
    detail = json.loads((out / "injuries_2026-10-12.json").read_text(encoding="utf-8"))
    by = {e["eventId"]: e for e in detail["entries"]}
    assert by["e1"]["status"] == "found" and by["e1"]["evidence"] and by["e2"]["status"] == "unknown"
    stored = json.loads(store.read_text(encoding="utf-8"))["injuries"]
    assert [e["home"] for e in stored] == ["Arsenal"]  # the unknown fixture is NOT written as "no injuries"
    assert stored[0]["home_count"] == 2 and stored[0]["away_status"] == "none_reported"


# Second live shape seen on 2026-10-12: "Name - Reason (Status)" under "<Team> Team News".
CANNED_REASON_FIRST = """Match Officials
Referee: John Brooks
Coventry City Team News
Taiwo Awoniyi \u2013 Suspended (Out)
Haji Wright \u2013 Quad (Out)
Milan van Ewijk \u2013 Hamstring (Doubtful)
Newcastle United Team News
Anthony Elanga \u2013 Unspecified (Doubtful)
Nico Gonz\u00e1lez \u2013 Concussion (Doubtful)"""


def test_reason_before_status_shape():
    p = fi.parse_injuries_answer(CANNED_REASON_FIRST, "Coventry City", "Newcastle")
    assert [(x["name"], x["type"], x["reason"]) for x in p["home"]] == [
        ("Taiwo Awoniyi", "suspended", ""), ("Haji Wright", "out", "Quad"),
        ("Milan van Ewijk", "doubtful", "Hamstring")]
    assert [(x["name"], x["type"], x["reason"]) for x in p["away"]] == [
        ("Anthony Elanga", "doubtful", ""), ("Nico Gonz\u00e1lez", "doubtful", "Concussion")]


def test_unknown_side_is_written_null_never_zero(tmp_path):
    """One side listed, the other not mentioned: the store must not say '0 injuries' for the silent side."""
    fx = [{"eventId": "e1", "home": "Arsenal", "away": "Chelsea", "league": "Premier League",
           "kickoff_utc": "", "marketCount": 1}]
    cache = {"e1": {"answer": "Arsenal\nBukayo Saka \u2013 Out (Knee)\nGabriel Jesus \u2013 Doubtful (Calf)",
                    "fetchedAt": "t"}}
    rows = fi.build_entries(fx, cache)
    r = rows[0]
    assert r["status"] == "found" and r["home_status"] == "listed" and r["away_status"] == "unknown"
    assert r["home_count"] == 2 and r["away_count"] is None and r["away_injuries"] is None
    store = tmp_path / "injuries.json"
    assert fi.merge_into_store(rows, store) == 1
    e = json.loads(store.read_text(encoding="utf-8"))["injuries"][0]
    assert e["away_count"] is None and e["away_injuries"] is None and e["away_status"] == "unknown"
    assert e["home_count"] == 2
    # a side the answer explicitly says is clear keeps a real 0
    cache["e1"]["answer"] = "Arsenal: Bukayo Saka (hamstring, doubtful)\nChelsea: No known injuries or suspensions."
    r2 = fi.build_entries(fx, cache)[0]
    assert r2["away_status"] == "none_reported" and r2["away_count"] == 0 and r2["away_injuries"] == []


def test_deadline_stops_new_queries_cleanly(tmp_path):
    fx = fi.select_fixtures(_events(), "2026-10-12", None)  # 3 fixtures
    calls = []

    def ask(q):
        calls.append(q)
        return "Search Results\n" + q + "\nArsenal\nA B \u2013 Out (Knee)"

    st = fi.collect_answers(fx, "2026-10-12", tmp_path / "raw.json", ask, max_queries=10, sleep_s=0,
                            sleep=lambda s: None, deadline=0.0)  # monotonic() is always >= 0
    assert st["deadline"] is True and st["queried"] == 0 and calls == [] and st["over_cap"] == 3


def test_stale_sidecar_date_is_a_clear_skip_not_a_silent_zero(tmp_path, capsys):
    sidecar = tmp_path / "sidecar.json"
    sidecar.write_text(json.dumps({"date": "2026-10-12", "events": _events()}), encoding="utf-8")
    out, store = tmp_path / "aimode", tmp_path / "store" / "injuries.json"
    rc = fi.main(["--sidecar", str(sidecar), "--offline", "--include-started", "--date", "2026-10-13",
                  "--out-dir", str(out), "--store", str(store)])
    assert rc == 0
    assert "skipped: sidecar date 2026-10-12 != run date 2026-10-13" in capsys.readouterr().out
    assert not out.exists() and not store.exists()
    # no explicit --date: the run date is today (UTC), not the sidecar's own date
    sidecar.write_text(json.dumps({"date": "2000-01-01", "events": _events()}), encoding="utf-8")
    assert fi.main(["--sidecar", str(sidecar), "--offline", "--out-dir", str(out), "--store", str(store)]) == 0
    assert "skipped: sidecar date 2000-01-01 !=" in capsys.readouterr().out
    assert not out.exists()
