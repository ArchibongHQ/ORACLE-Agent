"""fetch_referee_aimode: pure parsing on canned AI-Mode answers + offline wiring.
No browser, no network."""
import json

try:
    import fetch_referee_aimode as fr
except ImportError:  # repo root on sys.path instead of tools/
    from tools import fetch_referee_aimode as fr

LIVE = "Match Officials\nReferee: John Brooks\nVAR: Constantine Hatzidakis"

PROSE_WITH_AVERAGES = (
    "The referee for the game will be Michael Oliver, who averages 3.9 yellow cards per match "
    "this season and awards 0.3 penalties per match."
)

INLINE_ROLES = "Officials: Referee: Anthony Taylor. Assistants: Gary Beswick, Adam Nunn. VAR: Stuart Attwell."

TBC = "Referee: TBC. The official will be confirmed by the league closer to kickoff."

UNKNOWN = "I could not find the appointed match officials for this fixture."

OFFICIATED = "The match will be officiated by Felix Zwayer, averaging 4.3 yellow cards a game."


def test_live_shape_name_only():
    p = fr.parse_referee_answer(LIVE)
    assert p == {"referee": "John Brooks", "avgYellowCards": None, "penaltiesPerMatch": None, "status": "found"}


def test_prose_name_with_average_cards_and_penalties():
    p = fr.parse_referee_answer(PROSE_WITH_AVERAGES)
    assert p["referee"] == "Michael Oliver" and p["avgYellowCards"] == 3.9 and p["penaltiesPerMatch"] == 0.3


def test_same_line_role_words_do_not_leak_into_the_name():
    assert fr.parse_referee_answer(INLINE_ROLES)["referee"] == "Anthony Taylor"
    assert fr.parse_referee_answer("Referee: John Brooks VAR: Someone Else")["referee"] == "John Brooks"


def test_officiated_by_pattern():
    p = fr.parse_referee_answer(OFFICIATED)
    assert p["referee"] == "Felix Zwayer" and p["avgYellowCards"] == 4.3


def test_placeholder_and_empty_are_unknown_never_invented():
    for text in (TBC, UNKNOWN, "", "Referee: Smith"):  # single token is not accepted as a name
        p = fr.parse_referee_answer(text)
        assert p["status"] == "unknown" and p["referee"] is None and p["avgYellowCards"] is None


def test_implausible_average_is_rejected_and_needs_a_referee():
    p = fr.parse_referee_answer("Referee: John Brooks, averaging 41 yellow cards per match")
    assert p["referee"] == "John Brooks" and p["avgYellowCards"] is None
    assert fr.parse_referee_answer("averages 3.9 yellow cards per match")["avgYellowCards"] is None


def _sidecar(tmp_path):
    p = tmp_path / "sidecar.json"
    p.write_text(json.dumps({"date": "2026-10-12", "events": [
        {"eventId": "e1", "home": "Coventry City", "away": "Newcastle", "league": "Premier League",
         "kickoff_utc": "2026-10-12T19:00:00Z", "marketCount": 900},
        {"eventId": "e2", "home": "Real Madrid", "away": "Getafe", "league": "La Liga",
         "kickoff_utc": "2026-10-12T20:00:00Z", "marketCount": 800},
    ]}), encoding="utf-8")
    return p


def test_main_offline_merges_found_and_keeps_epl_entries(tmp_path):
    sidecar = _sidecar(tmp_path)
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"e1": LIVE, "e2": UNKNOWN}), encoding="utf-8")
    store = tmp_path / "store" / "referee_assignments.json"
    store.parent.mkdir()
    store.write_text(json.dumps({"computedAt": "x", "source": "https://epl", "assignments": [
        {"home": "Coventry City", "away": "Newcastle", "referee": "Sam Barrott", "dateRaw": "x"}]}),
        encoding="utf-8")
    out = tmp_path / "aimode"
    rc = fr.main(["--sidecar", str(sidecar), "--fixture-file", str(answers), "--include-started",
                  "--date", "2026-10-12", "--out-dir", str(out), "--store", str(store)])
    assert rc == 0
    data = json.loads(store.read_text(encoding="utf-8"))
    assert data["source"] == "https://epl"  # top-level provenance untouched
    assert [a["referee"] for a in data["assignments"]] == ["Sam Barrott"]  # EPL-article entry wins, no overwrite
    detail = json.loads((out / "referee_2026-10-12.json").read_text(encoding="utf-8"))
    by = {e["eventId"]: e for e in detail["entries"]}
    assert by["e1"]["referee"] == "John Brooks" and by["e2"]["status"] == "unknown"


def test_main_offline_creates_store_with_consumer_shape(tmp_path):
    sidecar = _sidecar(tmp_path)
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"e2": PROSE_WITH_AVERAGES}), encoding="utf-8")
    store = tmp_path / "ra.json"
    assert fr.main(["--sidecar", str(sidecar), "--fixture-file", str(answers), "--include-started",
                    "--date", "2026-10-12", "--out-dir", str(tmp_path / "aimode"), "--store", str(store)]) == 0
    a = json.loads(store.read_text(encoding="utf-8"))["assignments"]
    assert len(a) == 1 and a[0]["home"] == "Real Madrid" and a[0]["away"] == "Getafe"
    assert a[0]["referee"] == "Michael Oliver" and a[0]["source"] == "google_ai_mode"
    assert a[0]["avgYellowCards"] == 3.9 and a[0]["evidence"]


def test_shared_raw_cache_means_second_tool_makes_no_queries(tmp_path):
    """Injuries run first fills raw_<date>.json; the referee tool then needs zero queries."""
    import fetch_injuries_aimode as fi
    sidecar = _sidecar(tmp_path)
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"e1": LIVE, "e2": LIVE}), encoding="utf-8")
    out = tmp_path / "aimode"
    common = ["--sidecar", str(sidecar), "--include-started", "--date", "2026-10-12", "--out-dir", str(out)]
    assert fi.main([*common, "--fixture-file", str(answers), "--store", str(tmp_path / "i.json")]) == 0
    # offline (no fixture file): can only succeed by reading the shared cache
    assert fr.main([*common, "--offline", "--store", str(tmp_path / "r.json")]) == 0
    a = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["assignments"]
    assert {x["referee"] for x in a} == {"John Brooks"} and len(a) == 2


def test_labelled_average_line_from_live_answer():
    live = ("Match Officials\nReferee: John Brooks\n"
            "Average Yellow Cards (Premier League this season): ~6.33 per match "
            "(averaging roughly 6 to 6.3 yellow cards across his early-season assignments).")
    p = fr.parse_referee_answer(live)
    assert p["referee"] == "John Brooks" and p["avgYellowCards"] == 6.33


def test_stale_sidecar_date_is_a_clear_skip_not_a_silent_zero(tmp_path, capsys):
    """07:00 gap-fill runs before the day's scrape: the sidecar on disk is yesterday's."""
    sidecar = _sidecar(tmp_path)  # dated 2026-10-12
    out, store = tmp_path / "aimode", tmp_path / "ra.json"
    assert fr.main(["--sidecar", str(sidecar), "--offline", "--date", "2026-10-13",
                    "--out-dir", str(out), "--store", str(store)]) == 0
    assert "skipped: sidecar date 2026-10-12 != run date 2026-10-13" in capsys.readouterr().out
    assert not out.exists() and not store.exists()  # nothing written (no empty detail file clobbering a good one)
