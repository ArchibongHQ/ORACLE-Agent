"""fetch_stats_aimode: parsing, validation, team sanity, cache, budget. No browser (injected ask)."""
import json
from datetime import date

import pytest

try:
    import fetch_stats_aimode as fs
except ImportError:  # repo root on sys.path instead of tools/
    from tools import fetch_stats_aimode as fs

KO = date(2026, 11, 9)


def _row(d, opp="Opp FC", v="H", gf=1, ga=0, hf=None, ha=None, src="https://x.example/m"):
    return {"date": d, "opponent": opp, "venue": v, "goals_for": gf, "goals_against": ga,
            "ht_for": hf, "ht_against": ha, "source": src}


def _answer(team, n=10, start_day=30, **kw):
    rows = [_row(f"2026-10-{start_day - i:02d}", opp=f"Opp {i}", **kw) for i in range(n)]
    return "json\n" + json.dumps({"team": team, "matches": rows}, indent=1) + "\n```\nUse code with caution."


EV = [
    {"eventId": "sr:match:1", "home": "Gezira SC", "away": "Ittihad El-Shorta", "league": "Egypt Second Division B",
     "kickoff_utc": "2026-11-09T12:30:00Z", "marketCount": 21, "stats": None},
    {"eventId": "sr:match:2", "home": "United FC U23", "away": "Al Nasr U23", "league": "U23 Pro League",
     "kickoff_utc": "2026-11-09T12:55:00Z", "marketCount": 30, "stats": {}},
    {"eventId": "sr:match:3", "home": "Real A", "away": "Real B", "league": "L",
     "kickoff_utc": "2026-11-09T12:00:00Z", "marketCount": 99, "stats": {"form": {}}},
    {"eventId": "sr:match:4", "home": "SRL Team", "away": "Other", "league": "Simulated Reality League",
     "kickoff_utc": "2026-11-09T12:00:00Z", "stats": None},
    {"eventId": "sr:match:5", "home": "Tomorrow A", "away": "Tomorrow B", "league": "L",
     "kickoff_utc": "2026-11-10T12:00:00Z", "stats": None},
]


# -- selection ---------------------------------------------------------------

def test_select_only_no_stats_events_senior_first_and_filters():
    fx = fs.select_fixtures(EV, "2026-11-09")
    assert [f["eventId"] for f in fx] == ["sr:match:1", "sr:match:2"]   # U23 kept but last; real stats / SRL / other day dropped
    assert fs.select_fixtures(EV, "2026-11-09", event_ids={"sr:match:2"})[0]["eventId"] == "sr:match:2"
    from datetime import datetime, timezone
    assert fs.select_fixtures(EV, "2026-11-09", now=datetime(2026, 11, 9, 12, 40, tzinfo=timezone.utc))[0]["eventId"] == "sr:match:2"


# -- parsing -------------------------------------------------------------------

def test_extract_matches_from_rendered_code_block_and_trailing_commas():
    team, rows = fs.extract_matches(_answer("Gezira SC", n=6))
    assert team == "Gezira SC" and len(rows) == 6
    team, rows = fs.extract_matches('text {"team": "X", "matches": [{"date": "2026-10-01",},],} more')
    assert team == "X" and rows == [{"date": "2026-10-01"}]
    assert fs.extract_matches("no json here {not: valid}") == (None, None)
    # the echoed prompt template is not JSON (unquoted placeholders) -> never parsed as data
    assert fs.extract_matches(fs.build_query("Gezira SC", "L", "2026-11-09")) == (None, None)
    # a bare array of rows is accepted too
    assert len(fs.extract_matches(json.dumps([_row("2026-10-01")]))[1]) == 1


def test_parse_side_ok_rows_shape_newest_first_capped_at_10():
    p = fs.parse_side(_answer("Gezira SC", n=12, start_day=28), "Gezira SC", KO)
    assert p["status"] == "ok" and len(p["rows"]) == 10
    assert p["rows"][0] == {"date": "2026-10-28", "opponent": "Opp 0", "venue": "home", "gf": 1, "ga": 0,
                            "htGf": None, "htGa": None, "url": "https://x.example/m"}
    assert [r["date"] for r in p["rows"]] == sorted((r["date"] for r in p["rows"]), reverse=True)


# -- validation ----------------------------------------------------------------

def test_validation_rejects_bad_future_old_dates_and_implausible_scores():
    raw = [
        _row("2026-10-30"),                      # ok
        _row("30/10/2026"),                      # bad date format
        _row("2026-11-09"),                      # kickoff day -> not before kickoff
        _row("2026-12-01"),                      # future
        _row("2025-10-01"),                      # > 365 days old
        _row("2026-10-29", gf=16),               # implausible
        _row("2026-10-28", gf=-1),               # implausible
        _row("2026-10-27", gf="two"),            # not a number
        _row("2026-10-26", gf=True),             # bool is not a score
        _row("2026-10-25", v="N"),               # venue unknown
        _row("2026-10-24", opp=""),              # no opponent
        _row("2026-10-30", opp="Dupe"),          # duplicate date
        _row("2026-10-23", opp="Gezira SC"),     # plays itself
        "junk",
    ]
    good, rej = fs.validate_rows(raw, KO, "Gezira SC")
    assert [g["date"] for g in good] == ["2026-10-30"]
    reasons = [r["reason"] for r in rej]
    assert reasons == ["bad date", "date not before kickoff", "date not before kickoff", "date older than 365 days",
                       "implausible score", "implausible score", "implausible score", "implausible score",
                       "bad venue", "no opponent", "duplicate date", "opponent is the team itself", "not an object"]


def test_half_time_kept_only_when_it_fits_inside_full_time():
    good, _ = fs.validate_rows([_row("2026-10-30", gf=1, ga=1, hf=1, ha=0), _row("2026-10-29", gf=1, ga=0, hf=2, ha=0),
                                _row("2026-10-28", gf=2, ga=0, hf=1, ha=None), _row("2026-10-27", v="away", gf="3", ga=0)],
                               KO, "T")
    assert [(g["htGf"], g["htGa"]) for g in good] == [(1, 0), (None, None), (None, None), (None, None)]
    assert good[3]["venue"] == "away" and good[3]["gf"] == 3


def test_too_few_rows_is_insufficient():
    p = fs.parse_side(_answer("Gezira SC", n=4), "Gezira SC", KO)
    assert p["status"] == "insufficient" and len(p["rows"]) == 4
    assert fs.parse_side("prose only, no table", "Gezira SC", KO)["status"] == "no_json"


@pytest.mark.parametrize("listed,named,ok", [
    ("Gezira SC", "Gezira SC", True),
    ("Gezira SC", "El Gezira", True),
    ("Gezira SC", "Zamalek SC", False),
    ("Sportivo 2 de Mayo", "Club Sportivo 2 de Mayo", True),
    ("Al Nasr U23", "Al Nasr U23", True),
    ("Al Nasr U23", "Al Nasr", False),              # senior side's results for a U23 listing
    ("Al Nasr U23", "Al Nasr U21", False),          # another age group
    ("Bengaluru B", "Bengaluru FC B", True),
    ("Bengaluru B", "Bengaluru FC", False),
    # 2026-11-09 review P2-9: generic club words never match on their own
    ("Real Madrid", "Real Sociedad", False),
    ("Real Madrid", "Real Madrid CF", True),
    ("Manchester City", "Leicester City", False),
    ("Sporting CP", "Sporting Gijon", False),
    ("Atletico Madrid", "Real Madrid", False),
])
def test_team_name_sanity(listed, named, ok):
    assert fs.same_team(listed, named) is ok


def test_wrong_team_answer_gives_no_rows():
    p = fs.parse_side(_answer("Zamalek SC"), "Gezira SC", KO)
    assert p["status"] == "wrong_team" and p["rows"] == []


# -- cache + budget -------------------------------------------------------------

def _fixtures():
    return fs.select_fixtures(EV, "2026-11-09")


def test_collect_caches_per_event_and_never_requeries(tmp_path):
    asked = []

    def ask(q):
        asked.append(q)
        team = next(t for t in ("Gezira SC", "Ittihad El-Shorta", "United FC U23", "Al Nasr U23") if q.startswith(t))
        return _answer(team)

    st = fs.collect(_fixtures(), "2026-11-09", tmp_path, ask, sleep=lambda s: None)
    assert st["queried"] == 4 and st["ok"] == 2 and st["errors"] == 0
    f = fs.cache_file(tmp_path, "2026-11-09", "sr:match:1")
    assert f.name == "sr_match_1.json" and f.parent.name == "2026-11-09"
    e = json.loads(f.read_text(encoding="utf-8"))
    assert e["status"] == "ok" and e["source"] == "aimode" and len(e["sides"]["home"]["rows"]) == 10
    assert e["sides"]["away"]["team_named"] == "Ittihad El-Shorta"
    before = f.read_bytes()
    st2 = fs.collect(_fixtures(), "2026-11-09", tmp_path, ask, sleep=lambda s: None)
    assert st2["queried"] == 0 and st2["cached_sides"] == 4 and len(asked) == 4
    assert f.read_bytes() == before                     # unchanged cache is not rewritten


def test_no_json_answer_is_not_cached_and_empty_streak_stops(tmp_path):
    asked = []
    st = fs.collect(_fixtures(), "2026-11-09", tmp_path, lambda q: asked.append(q) or "Thinking...",
                    sleep=lambda s: None)
    assert st["queried"] == 3 and st["no_json"] == 3 and len(asked) == 3     # stopped after 3 empty answers
    e = json.loads(fs.cache_file(tmp_path, "2026-11-09", "sr:match:1").read_text(encoding="utf-8"))
    assert e["sides"] == {} and set(e["misses"]) == {"home", "away"}


def test_max_queries_and_wall_clock_budget(tmp_path):
    st = fs.collect(_fixtures(), "2026-11-09", tmp_path, lambda q: _answer("Gezira SC"), max_queries=1,
                    sleep=lambda s: None)
    assert st["queried"] == 1 and st["over_cap"] == 3
    clock = {"t": 0.0}

    def ask(q):
        clock["t"] += 30.0
        return _answer(q.split(" (")[0])

    st = fs.collect(_fixtures(), "2026-11-09", tmp_path / "b", ask, budget_s=100.0, sleep=lambda s: None,
                    clock=lambda: clock["t"], query_cost_s=45.0)
    # starts at 0 and 30 (30+45 < 100); at 60 another 45 s query no longer fits
    assert st["queried"] == 2 and st["deadline"] is True and clock["t"] <= 100.0


def test_captcha_stops_run_and_one_bad_fixture_never_raises(tmp_path, monkeypatch):
    st = fs.collect(_fixtures(), "2026-11-09", tmp_path, lambda q: "Our systems have detected unusual traffic",
                    sleep=lambda s: None)
    assert st["blocked"] is True and st["queried"] == 1
    calls = {"n": 0}
    real = fs.finalize

    def boom(entry, fx, date):
        calls["n"] += 1
        if fx["eventId"] == "sr:match:1":
            raise RuntimeError("bad")
        return real(entry, fx, date)

    monkeypatch.setattr(fs, "finalize", boom)
    st = fs.collect(_fixtures(), "2026-11-09", tmp_path / "c", lambda q: _answer(q.split(" (")[0]), sleep=lambda s: None)
    assert st["errors"] == 1 and st["ok"] == 1


def test_offline_revalidates_cache_without_asking(tmp_path):
    fs.collect(_fixtures(), "2026-11-09", tmp_path, lambda q: _answer(q.split(" (")[0], n=5), sleep=lambda s: None)
    st = fs.collect(_fixtures(), "2026-11-09", tmp_path, None)
    assert st["queried"] == 0 and st["ok"] == 2


def test_cli_dry_run_off_switch_and_date_mismatch(tmp_path, monkeypatch, capsys):
    side = tmp_path / "s.json"
    side.write_text(json.dumps({"date": "2026-11-09", "events": EV}), encoding="utf-8")
    assert fs.main(["--date", "2026-11-09", "--sidecar", str(side), "--include-started", "--dry-run",
                    "--cache-dir", str(tmp_path / "c")]) == 0
    out = capsys.readouterr().out
    assert "dry-run fixtures=2" in out and "sr:match:1" in out and not (tmp_path / "c").exists()
    assert fs.main(["--date", "2026-11-10", "--sidecar", str(side), "--dry-run"]) == 0
    assert "skipped: sidecar date" in capsys.readouterr().out
    monkeypatch.setenv("ORACLE_STATS_AIMODE", "off")
    assert fs.main(["--date", "2026-11-09", "--sidecar", str(side)]) == 0
    assert "ORACLE_STATS_AIMODE=off" in capsys.readouterr().out


def test_env_defaults(monkeypatch):
    monkeypatch.setenv("ORACLE_STATS_AIMODE_MAX", "7")
    monkeypatch.setenv("ORACLE_STATS_AIMODE_TIMEOUT_S", "bad")
    assert fs._env_num("ORACLE_STATS_AIMODE_MAX", 40) == 7 and fs._env_num("ORACLE_STATS_AIMODE_TIMEOUT_S", 45) == 45


# -- acquire_daily hook ------------------------------------------------------------

def test_acquire_daily_stats_hook(monkeypatch):
    try:
        import acquire_daily as ad
    except ImportError:
        from tools import acquire_daily as ad
    calls = []
    monkeypatch.setattr(ad.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or type("P", (), {"returncode": 0})())
    monkeypatch.delenv("ORACLE_STATS_AIMODE", raising=False)
    monkeypatch.delenv("ORACLE_ACQUIRE_AIMODE_GAPS", raising=False)
    ad._maybe_fetch_stats_aimode(quiet=True, date_str="2026-11-09")
    (cmd, kw), = calls                                    # remerge is left to the aimode-gaps hook that runs next
    assert cmd[1].replace("\\", "/").endswith("tools/fetch_stats_aimode.py")
    assert cmd[2:] == ["--budget-s", str(ad.STATS_AIMODE_HOOK_BUDGET_S), "--date", "2026-11-09"]
    assert kw["timeout"] == ad.STATS_AIMODE_HOOK_TIMEOUT_S > ad.STATS_AIMODE_HOOK_BUDGET_S   # backstop above the tool's own budget
    calls.clear()
    monkeypatch.setenv("ORACLE_ACQUIRE_AIMODE_GAPS", "off")   # no later remerge -> this hook runs it
    ad._maybe_fetch_stats_aimode(quiet=True)
    assert [c[0][1].replace("\\", "/").rsplit("/", 1)[-1] for c in calls] == ["fetch_stats_aimode.py", "remerge_sidecar_gaps.py"]
    calls.clear()
    monkeypatch.setenv("ORACLE_STATS_AIMODE", "off")
    ad._maybe_fetch_stats_aimode(quiet=True)
    assert calls == []
    monkeypatch.delenv("ORACLE_STATS_AIMODE")
    monkeypatch.setattr(ad.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(ad.subprocess.TimeoutExpired("x", 1)))
    ad._maybe_fetch_stats_aimode(quiet=True)              # never raises
