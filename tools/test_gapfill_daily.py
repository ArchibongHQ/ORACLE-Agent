"""gapfill_daily: argument wiring, graceful skips, honest per-step status.
No network: ROOT is redirected to a tmp tree holding fake fetcher scripts."""
import json
import textwrap

import pytest

try:
    import gapfill_daily as gd
except ImportError:  # repo root on sys.path instead of tools/
    from tools import gapfill_daily as gd

SCRIPTS = [s for _, s, _ in gd.STEPS]


def _write(p, body):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(body), encoding="utf-8")


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(gd, "ROOT", tmp_path)
    for k in ("ORACLE_FETCH_XG_FALLBACK", "ORACLE_GAPFILL_XG_MAX_TEAMS"):
        monkeypatch.delenv(k, raising=False)
    # Default fake: exit 0, write nothing.
    for s in SCRIPTS:
        _write(tmp_path / "tools" / s, "import sys\nsys.exit(0)\n")
    return tmp_path


def _sidecar(root, teams):
    events = [{"home": h, "away": a} for h, a in zip(teams[::2], teams[1::2])]
    p = root / ".tmp" / "fixtures" / "sportybet_today.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"events": events}), encoding="utf-8")


def _table(root, keys):
    p = root / ".tmp" / "xg" / "team_xg_table.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({k: {"xgf": 1.0, "xga": 1.0} for k in keys}), encoding="utf-8")


FAKE_FALLBACK = """
    import sys, json
    from pathlib import Path
    if "--teams-file" not in sys.argv:
        sys.stderr.write("required --teams/--teams-file")
        sys.exit(2)
    teams = Path(sys.argv[sys.argv.index("--teams-file") + 1]).read_text().splitlines()
    out = Path(".tmp/xg/ai_mode_xg.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({t.lower(): {"xgf": 1.0, "xga": 1.0, "src": "google_ai"} for t in teams}))
"""


def test_gapfill_xg_fallback_gets_teams_file_from_sidecar_residual(root):
    _write(root / "tools" / "fetch_xg_fallback.py", FAKE_FALLBACK)
    _sidecar(root, ["Como 1907", "Obscure One", "AJ Auxerre", "Obscure Two"])
    _table(root, ["como", "auxerre"])  # alias-covered teams must NOT be queried
    res = gd.run_step("xg-fallback", "fetch_xg_fallback.py", [], False, {})
    assert res["status"] == "ok" and res["rows_added"] == 2
    lines = (root / ".tmp" / "xg" / "teams_gapfill_today.txt").read_text(encoding="utf-8").splitlines()
    assert lines == ["Obscure One", "Obscure Two"]


def test_gapfill_xg_stale_sidecar_uses_todays_listing_first(root, monkeypatch):
    """[review P2, 23 Nov] At 06:00 the sidecar is yesterday's card: today's teams come from the listing."""
    try:
        import acquire_daily as ad
    except ImportError:
        from tools import acquire_daily as ad
    _write(root / "tools" / "fetch_xg_fallback.py", FAKE_FALLBACK)
    p = root / ".tmp" / "fixtures" / "sportybet_today.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    # yesterday's card: A->Z these would sort BEFORE today's teams
    p.write_text(json.dumps({"date": "2000-01-01", "events": [{"home": "Aaa Old", "away": "Abb Old"}]}), encoding="utf-8")
    monkeypatch.setattr(ad, "_listing_events", lambda d: [{"home": "Zed Today", "away": "Zulu Today"}])
    monkeypatch.setattr(gd, "_CARD_DATE", "2026-11-23", raising=False)
    _table(root, [])
    res = gd.run_step("xg-fallback", "fetch_xg_fallback.py", [], False, {})
    assert res["status"] == "ok"
    lines = (root / ".tmp" / "xg" / "teams_gapfill_today.txt").read_text(encoding="utf-8").splitlines()
    assert lines[:2] == ["Zed Today", "Zulu Today"] and "Aaa Old" in lines


def test_gapfill_xg_fallback_cap_env(root, monkeypatch):
    _write(root / "tools" / "fetch_xg_fallback.py", FAKE_FALLBACK)
    _sidecar(root, [f"Team {i:02d}" for i in range(10)])
    monkeypatch.setenv("ORACLE_GAPFILL_XG_MAX_TEAMS", "3")
    gd.run_step("xg-fallback", "fetch_xg_fallback.py", [], False, {})
    assert len((root / ".tmp" / "xg" / "teams_gapfill_today.txt").read_text(encoding="utf-8").splitlines()) == 3


def test_gapfill_xg_fallback_default_cap_is_60(root):
    _write(root / "tools" / "fetch_xg_fallback.py", FAKE_FALLBACK)
    _sidecar(root, [f"Team {i:03d}" for i in range(100)])
    gd.run_step("xg-fallback", "fetch_xg_fallback.py", [], False, {})
    assert len((root / ".tmp" / "xg" / "teams_gapfill_today.txt").read_text(encoding="utf-8").splitlines()) == 60


def test_gapfill_xg_fallback_skips_without_sidecar_or_residual(root):
    r = gd.run_step("xg-fallback", "fetch_xg_fallback.py", [], False, {})
    assert r["status"].startswith("skipped:no readable sidecar")
    _sidecar(root, ["Como 1907", "AJ Auxerre"])
    _table(root, ["como", "auxerre"])
    r = gd.run_step("xg-fallback", "fetch_xg_fallback.py", [], False, {})
    assert r["status"].startswith("skipped:no residual")


def test_gapfill_squad_skips_gracefully_without_kaggle(root):
    r = gd.run_step("squad-availability", "fetch_squad_availability.py", [], False, {})
    assert r["status"].startswith("skipped:Kaggle player-scores not downloaded")
    assert "games.csv" in r["status"]


def test_gapfill_squad_runs_when_kaggle_present(root):
    k = root / gd.KAGGLE_PLAYER_SCORES
    for f in gd.KAGGLE_REQUIRED:
        _write(k / f, "a\n1\n")
    _write(
        root / "tools" / "fetch_squad_availability.py",
        """
        from pathlib import Path
        p = Path(".tmp/squad-availability/availability_features.csv")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("date,club\\n2026-01-01,A\\n")
        """,
    )
    r = gd.run_step("squad-availability", "fetch_squad_availability.py", [], False, {})
    assert r["status"] == "ok" and r["rows_total"] == 1


def test_gapfill_reports_empty_rc0_as_skipped_not_ok(root):
    _write(
        root / "tools" / "fetch_live_injuries.py",
        """
        import json
        from pathlib import Path
        p = Path(".tmp/oracle-store/injuries.json")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"injuries": []}))
        """,
    )
    r = gd.run_step("injuries", "fetch_live_injuries.py", [], False, {})
    assert r["status"].startswith("skipped:no rows written")
    assert r["rows_total"] == 0


def test_gapfill_reports_failure_with_error_text(root):
    _write(root / "tools" / "fetch_weather.py", "import sys\nsys.stderr.write('boom')\nsys.exit(3)\n")
    r = gd.run_step("weather", "fetch_weather.py", [], False, {})
    assert r["status"].startswith("failed:rc=3") and "boom" in r["status"]


def test_gapfill_rebuild_only_when_fallback_added_rows(root):
    skipped = gd.run_step(
        "xg-table-rebuild", "build_xg_table.py", [], False, {"xg-fallback": {"status": "ok", "rows_added": 0}}
    )
    assert skipped["status"].startswith("skipped:")
    _write(
        root / "tools" / "build_xg_table.py",
        """
        import json
        from pathlib import Path
        p = Path(".tmp/xg/team_xg_table.json")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"a": {}}))
        """,
    )
    r = gd.run_step(
        "xg-table-rebuild", "build_xg_table.py", [], False, {"xg-fallback": {"status": "ok", "rows_added": 2}}
    )
    assert r["status"] == "ok" and r["rows_total"] == 1


def test_gapfill_main_summary_lists_failed_and_skipped(root, tmp_path_factory):
    _write(root / "tools" / "fetch_weather.py", "import sys\nsys.exit(1)\n")
    out = tmp_path_factory.mktemp("stats")
    assert gd.main(["--date", "2026-10-12", "--out", str(out)]) == 0
    s = json.loads((out / "2026-10-12_gapfill_summary.json").read_text(encoding="utf-8"))
    assert "weather" in s["failed"] and "weather" in s["missing"]
    assert "squad-availability" in s["skipped"] and "squad-availability" not in s["failed"]
    assert s["partial"] is True
    assert s["steps"]["weather"]["status"].startswith("failed:")
    assert s["steps"]["corners"]["status"] == "ok"


def test_gapfill_dry_run_is_byte_identical_and_reports_no_gaps(root, tmp_path_factory):
    out = tmp_path_factory.mktemp("stats")
    gd.main(["--date", "2026-10-12", "--out", str(out), "--dry-run"])
    first = (out / "2026-10-12_gapfill_summary.json").read_bytes()
    gd.main(["--date", "2026-10-12", "--out", str(out), "--dry-run"])
    assert first == (out / "2026-10-12_gapfill_summary.json").read_bytes()
    s = json.loads(first)
    assert s["partial"] is False and s["missing"] == []


# -- Google AI-Mode injuries / referee fallback steps -------------------------

FAKE_AIMODE_INJ = """
    import sys, json
    from pathlib import Path
    cap = sys.argv[sys.argv.index("--max-queries") + 1]
    Path(".tmp/aimode").mkdir(parents=True, exist_ok=True)
    Path(".tmp/aimode/cap.txt").write_text(cap)
    p = Path(".tmp/oracle-store/injuries.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"injuries": [{"home": "A", "away": "B"}, {"home": "C", "away": "D"}]}))
"""


def test_gapfill_aimode_steps_are_wired_after_their_keyed_sources():
    labels = [s for s, _, _ in gd.STEPS]
    assert labels.index("injuries") < labels.index("injuries-aimode") < labels.index("squad-availability")
    assert labels.index("referee-assignments") < labels.index("referee-aimode") < labels.index("weather")


def test_gapfill_aimode_skips_without_sidecar_or_when_off(root, monkeypatch):
    r = gd.run_step("injuries-aimode", "fetch_injuries_aimode.py", [], False, {})
    assert r["status"].startswith("skipped:no readable sidecar")
    _sidecar(root, ["A", "B"])
    monkeypatch.setenv("ORACLE_FETCH_AIMODE_GAPS", "off")
    r = gd.run_step("referee-aimode", "fetch_referee_aimode.py", [], False, {})
    assert r["status"] == "skipped:ORACLE_FETCH_AIMODE_GAPS=off"
    monkeypatch.delenv("ORACLE_FETCH_AIMODE_GAPS")
    monkeypatch.setenv("ORACLE_GAPFILL_AIMODE_MAX_QUERIES", "0")
    r = gd.run_step("referee-aimode", "fetch_referee_aimode.py", [], False, {})
    assert r["status"].startswith("skipped:ORACLE_GAPFILL_AIMODE_MAX_QUERIES<=0")


def test_gapfill_aimode_passes_default_cap_and_measures_rows(root):
    _write(root / "tools" / "fetch_injuries_aimode.py", FAKE_AIMODE_INJ)
    _sidecar(root, ["A", "B"])
    r = gd.run_step("injuries-aimode", "fetch_injuries_aimode.py", [], False, {})
    assert r["status"] == "ok" and r["rows_total"] == 2 and r["rows_added"] == 2
    assert (root / ".tmp" / "aimode" / "cap.txt").read_text(encoding="utf-8") == "40"


def test_gapfill_aimode_cap_env_override(root, monkeypatch):
    _write(root / "tools" / "fetch_injuries_aimode.py", FAKE_AIMODE_INJ)
    _sidecar(root, ["A", "B"])
    monkeypatch.setenv("ORACLE_GAPFILL_AIMODE_MAX_QUERIES", "7")
    gd.run_step("injuries-aimode", "fetch_injuries_aimode.py", [], False, {})
    assert (root / ".tmp" / "aimode" / "cap.txt").read_text(encoding="utf-8") == "7"


def test_gapfill_aimode_failure_never_fails_the_job(root, tmp_path_factory):
    _write(root / "tools" / "fetch_injuries_aimode.py",
           "import sys\nsys.stderr.write('captcha')\nsys.exit(3)\n")
    _write(root / "tools" / "fetch_referee_aimode.py", "raise SystemExit(0)\n")
    _sidecar(root, ["A", "B"])
    out = tmp_path_factory.mktemp("stats")
    assert gd.main(["--date", "2026-10-12", "--out", str(out)]) == 0
    s = json.loads((out / "2026-10-12_gapfill_summary.json").read_text(encoding="utf-8"))
    assert "injuries-aimode" in s["failed"] and "captcha" in s["steps"]["injuries-aimode"]["status"]
    assert s["steps"]["referee-aimode"]["status"].startswith("skipped:no rows written")
    assert "injuries-aimode" in s["missing"] and "referee-aimode" in s["missing"]


def test_acquire_daily_aimode_hook_defaults_on_and_off_switch(monkeypatch):
    try:
        import acquire_daily as ad
    except ImportError:
        from tools import acquire_daily as ad
    calls = []
    monkeypatch.setattr(ad.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or type("P", (), {"returncode": 0})())
    monkeypatch.setenv("ORACLE_ACQUIRE_AIMODE_GAPS", "off")
    ad._maybe_fetch_aimode_gaps(quiet=True)
    assert calls == []
    monkeypatch.delenv("ORACLE_ACQUIRE_AIMODE_GAPS", raising=False)  # default is ON
    ad._maybe_fetch_aimode_gaps(quiet=True)
    assert [c[1].rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for c in calls] == [
        "fetch_injuries_aimode.py", "fetch_referee_aimode.py", "remerge_sidecar_gaps.py"]
    inj, ref, rem = calls
    assert inj[2:5] == ["--max-queries", "15", "--deadline-s"] and "--offline" not in inj
    assert ref[2:4] == ["--max-queries", "15"] and ref[-1] == "--offline"  # referee never queries live
    assert rem[2:] == []
    monkeypatch.setattr(ad.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("boom")))
    ad._maybe_fetch_aimode_gaps(quiet=True)  # must not raise


def test_gapfill_remerge_step_runs_after_aimode_and_failure_is_not_fatal(root, tmp_path_factory):
    labels = [s for s, _, _ in gd.STEPS]
    assert labels.index("referee-aimode") < labels.index("sidecar-remerge") < labels.index("weather")
    r = gd.run_step("sidecar-remerge", "remerge_sidecar_gaps.py", [], False, {})
    assert r["status"].startswith("skipped:no sidecar")
    _sidecar(root, ["A", "B"])
    _write(root / "tools" / "remerge_sidecar_gaps.py", "import sys\nsys.stderr.write('boom')\nsys.exit(1)\n")
    out = tmp_path_factory.mktemp("stats")
    assert gd.main(["--date", "2026-10-12", "--out", str(out)]) == 0
    s = json.loads((out / "2026-10-12_gapfill_summary.json").read_text(encoding="utf-8"))
    assert "sidecar-remerge" in s["failed"]


def test_gapfill_remerge_step_counts_filled_sidecar_rows(root):
    _sidecar(root, ["A", "B"])
    fill = (
        "import json\nfrom pathlib import Path\n"
        "p = Path('.tmp/fixtures/sportybet_today.json'); d = json.loads(p.read_text())\n"
        "d['events'][0]['referee'] = {'name': 'X'}; p.write_text(json.dumps(d))\n"
    )
    _write(root / "tools" / "remerge_sidecar_gaps.py", fill)
    r = gd.run_step("sidecar-remerge", "remerge_sidecar_gaps.py", [], False, {})
    assert r["status"] == "ok" and r["rows_total"] == 1 and r["rows_added"] == 1


def test_acquire_hook_one_shared_budget_clamped_to_15_and_passes_date(monkeypatch):
    import acquire_daily as ad
    calls = []
    monkeypatch.setattr(ad.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or type("P", (), {"returncode": 0})())
    monkeypatch.delenv("ORACLE_ACQUIRE_AIMODE_GAPS", raising=False)
    monkeypatch.setenv("ORACLE_ACQUIRE_AIMODE_MAX_QUERIES", "100")  # cannot raise the hook above 15
    ad._maybe_fetch_aimode_gaps(quiet=True, date_str="2026-10-13")
    inj, ref, rem = calls
    assert inj[0][inj[0].index("--max-queries") + 1] == "15" and "--offline" not in inj[0]
    assert inj[0][inj[0].index("--date") + 1] == "2026-10-13" and "--deadline-s" in inj[0]
    assert "--offline" in ref[0] and ref[0][ref[0].index("--date") + 1] == "2026-10-13"
    # wall-clock: every subprocess is bounded and the three together cannot exceed the 300 s budget
    assert sum(kw["timeout"] for _, kw in calls) <= ad.AIMODE_HOOK_BUDGET_S <= 300
    assert all(0 < kw["timeout"] <= 240 for _, kw in calls)


def test_acquire_hook_wall_clock_budget_is_enforced(monkeypatch):
    import acquire_daily as ad
    clock = {"t": 1000.0}
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd[1], kw["timeout"]))
        clock["t"] += kw["timeout"]  # worst case: each script runs until its timeout
        raise ad.subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(ad.subprocess, "run", fake_run)
    monkeypatch.setattr(ad.time, "monotonic", lambda: clock["t"])
    monkeypatch.delenv("ORACLE_ACQUIRE_AIMODE_GAPS", raising=False)
    ad._maybe_fetch_aimode_gaps(quiet=True)  # a TimeoutExpired must not raise either
    assert clock["t"] - 1000.0 <= ad.AIMODE_HOOK_BUDGET_S
    assert len(calls) == 3 and calls[0][1] == 240.0
    # budget already spent -> later scripts are skipped, not run
    calls.clear()
    clock["t"] = 1000.0
    monkeypatch.setattr(ad, "AIMODE_HOOK_BUDGET_S", 10.0)
    ad._maybe_fetch_aimode_gaps(quiet=True)
    assert [c[1] <= 10.0 for c in calls] == [True] * len(calls) and len(calls) == 1


FAKE_ARGV_DUMP = """
    import sys, json
    from pathlib import Path
    Path(".tmp/aimode").mkdir(parents=True, exist_ok=True)
    Path(".tmp/aimode/argv_" + Path(sys.argv[0]).stem + ".json").write_text(json.dumps(sys.argv[1:]))
    p = Path(".tmp/oracle-store/injuries.json" if "injuries" in sys.argv[0] else ".tmp/oracle-store/referee_assignments.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"injuries": [{"home": "A", "away": "B"}], "assignments": [{"home": "A", "away": "B"}]}))
"""


def test_gapfill_referee_step_is_offline_and_only_injuries_spends_the_query_budget(root):
    _write(root / "tools" / "fetch_injuries_aimode.py", FAKE_ARGV_DUMP)
    _write(root / "tools" / "fetch_referee_aimode.py", FAKE_ARGV_DUMP)
    _sidecar(root, ["A", "B"])
    gd.run_step("injuries-aimode", "fetch_injuries_aimode.py", [], False, {})
    gd.run_step("referee-aimode", "fetch_referee_aimode.py", [], False, {})
    inj = json.loads((root / ".tmp" / "aimode" / "argv_fetch_injuries_aimode.json").read_text(encoding="utf-8"))
    ref = json.loads((root / ".tmp" / "aimode" / "argv_fetch_referee_aimode.json").read_text(encoding="utf-8"))
    assert "--offline" not in inj and "--deadline-s" in inj and inj[inj.index("--max-queries") + 1] == "40"
    assert "--offline" in ref and "--deadline-s" not in ref


def test_gapfill_aimode_skips_with_clear_status_when_sidecar_is_another_days_file(root, monkeypatch):
    p = root / ".tmp" / "fixtures" / "sportybet_today.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"date": "2026-10-11", "events": [{"home": "A", "away": "B"}]}), encoding="utf-8")
    monkeypatch.setattr(gd, "_CARD_DATE", "2026-10-12")
    for label, script in (("injuries-aimode", "fetch_injuries_aimode.py"), ("referee-aimode", "fetch_referee_aimode.py")):
        r = gd.run_step(label, script, [], False, {})
        assert r["status"].startswith("skipped:sidecar date 2026-10-11 != card date 2026-10-12"), r
    p.write_text(json.dumps({"date": "2026-10-12", "events": [{"home": "A", "away": "B"}]}), encoding="utf-8")
    _write(root / "tools" / "fetch_injuries_aimode.py", FAKE_AIMODE_INJ)
    assert gd.run_step("injuries-aimode", "fetch_injuries_aimode.py", [], False, {})["status"] == "ok"


def test_sidecar_pass_runs_only_sidecar_steps_and_keeps_first_pass(tmp_path):
    import json

    from tools import gapfill_daily as G

    (tmp_path / "2026-11-01_gapfill_summary.json").write_text(
        json.dumps({"steps": {"xg": {"status": "ok"}, "injuries-aimode": {"status": "skipped:sidecar date x != card date y"}}}),
        encoding="utf-8",
    )
    assert G.main(["--date", "2026-11-01", "--out", str(tmp_path), "--dry-run", "--pass", "sidecar"]) == 0
    steps = json.loads((tmp_path / "2026-11-01_gapfill_summary.json").read_text(encoding="utf-8"))["steps"]
    assert steps["xg"] == {"status": "ok"}                              # first-pass result preserved
    assert set(G.SIDECAR_STEPS) <= set(steps)                            # second-pass steps re-run
    assert "weather" not in steps and "injuries" not in steps            # nothing else re-run
