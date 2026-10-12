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
    lines = (root / ".tmp" / "xg" / "teams_gapfill_today.txt").read_text().splitlines()
    assert lines == ["Obscure One", "Obscure Two"]


def test_gapfill_xg_fallback_cap_env(root, monkeypatch):
    _write(root / "tools" / "fetch_xg_fallback.py", FAKE_FALLBACK)
    _sidecar(root, [f"Team {i:02d}" for i in range(10)])
    monkeypatch.setenv("ORACLE_GAPFILL_XG_MAX_TEAMS", "3")
    gd.run_step("xg-fallback", "fetch_xg_fallback.py", [], False, {})
    assert len((root / ".tmp" / "xg" / "teams_gapfill_today.txt").read_text().splitlines()) == 3


def test_gapfill_xg_fallback_default_cap_is_40(root):
    _write(root / "tools" / "fetch_xg_fallback.py", FAKE_FALLBACK)
    _sidecar(root, [f"Team {i:03d}" for i in range(100)])
    gd.run_step("xg-fallback", "fetch_xg_fallback.py", [], False, {})
    assert len((root / ".tmp" / "xg" / "teams_gapfill_today.txt").read_text().splitlines()) == 40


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
    s = json.loads((out / "2026-10-12_gapfill_summary.json").read_text())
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
