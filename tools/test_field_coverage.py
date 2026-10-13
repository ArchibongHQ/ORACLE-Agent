"""field_coverage: schema-only tests (no thresholds — this is an inventory, not a gate).

Asserts the report shape: tracked/ignored sets, per-event present/missing keys
and their consistency, summary reconciliation. Deliberately asserts nothing
about HOW MUCH is present.
"""
import json

try:
    import field_coverage as fc
except ImportError:  # repo root on sys.path instead of tools/
    from tools import field_coverage as fc

EXPECTED_TRACKED = [
    "standings", "overunder", "form", "recentDetails", "h2h",
    "congestion", "availability", "xg", "corners", "possessionValue",
]
EXPECTED_IGNORED = [
    "lineup", "liveInjuries", "injuries", "referee", "weather",
    "squad", "discipline", "scoringConceding", "market_count",
]


def _full_event():
    stats = {k: {"home": {"v": 1}, "away": {"v": 2}} for k in (
        "standings", "overunder", "form", "recentMatchDetails", "h2h",
        "congestion", "recentCorners", "possessionValue")}
    return {"eventId": "sr:match:1", "home": "H", "away": "A", "league": "L",
            "stats": stats,
            "availability": {"home": None, "away": {"idx": 0.5}},
            "xg": {"home": {"xgf": 1.0}, "away": {"xgf": 1.2}}}


def _sparse_event():
    return {"eventId": "sr:match:2", "home": "H2", "away": "A2", "league": "L",
            "stats": None, "availability": None, "xg": None}


def _write_sidecar(path):
    path.write_text(json.dumps(
        {"date": "2026-10-12", "events": [_full_event(), _sparse_event()]}), encoding="utf-8")


def test_report_schema_and_field_sets(tmp_path):
    side = tmp_path / "sidecar.json"
    _write_sidecar(side)
    report = fc.build_report(side)
    assert report["date"] == "2026-10-12"
    assert report["tracked"] == EXPECTED_TRACKED
    assert report["ignored"] == EXPECTED_IGNORED
    assert set(report["tracked"]).isdisjoint(set(report["ignored"]))
    assert isinstance(report["generatedAt"], str) and report["generatedAt"]
    assert len(report["events"]) == 2
    for row in report["events"]:
        assert set(row) == {"eventId", "home", "away", "league", "present", "missing"}
        assert set(row["present"]) == set(EXPECTED_TRACKED)
        assert all(isinstance(v, bool) for v in row["present"].values())
        assert row["missing"] == [f for f in EXPECTED_TRACKED if not row["present"][f]]
    full, sparse = report["events"]
    assert full["missing"] == []
    assert set(sparse["missing"]) == set(EXPECTED_TRACKED)
    summary = report["summary"]
    assert summary["n_events"] == 2
    assert set(summary["present_counts"]) == set(EXPECTED_TRACKED)
    assert set(summary["missing_counts"]) == set(EXPECTED_TRACKED)
    for f in EXPECTED_TRACKED:
        assert summary["present_counts"][f] + summary["missing_counts"][f] == 2


def test_partial_sides_and_empty_blocks_count_as_missing():
    assert fc.event_coverage({"stats": {}, "availability": {}, "xg": {}})["standings"] is False
    assert fc.event_coverage({"stats": {"standings": {"home": None, "away": None}}})["standings"] is False
    ev = {"stats": {"standings": {"home": None, "away": {"pos": 3}}}}
    assert fc.event_coverage(ev)["standings"] is True
    assert fc.event_coverage({"stats": {"recentMatchDetails": []}})["recentDetails"] is False


def test_cli_writes_dated_report_file(tmp_path):
    side = tmp_path / "sidecar.json"
    _write_sidecar(side)
    out_dir = tmp_path / "evidence"
    assert fc.main(["--sidecar", str(side), "--out-dir", str(out_dir)]) == 0
    path = out_dir / "field_coverage_2026-10-12.json"
    assert json.loads(path.read_text(encoding="utf-8"))["summary"]["n_events"] == 2


def test_unreadable_sidecar_exits_two_and_writes_nothing(tmp_path, capsys):
    out_dir = tmp_path / "evidence"
    assert fc.main(["--sidecar", str(tmp_path / "absent.json"),
                    "--out-dir", str(out_dir)]) == 2
    assert not out_dir.exists()
