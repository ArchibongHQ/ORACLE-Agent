"""[2026-10-02 - ORACLE overhaul D8] Daily endpoint-coverage manifest + alert.

The failure this guards against is silent: an endpoint that stops answering
still yields a board, just a worse one, and the only symptom is a quiet change
in the board's character. D8 measures the sidecar's own acquisition against the
sidecar's own `statscoverage` eligibility flags, so a competition that never
offers `referee` is not counted as a broken referee feed.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "audit_endpoint_coverage", ROOT / "tools" / "audit_endpoint_coverage.py"
)
assert _spec and _spec.loader
cov = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cov)


def _event(event_id: str, stats: dict | None, coverage: dict | None = None, **extra) -> dict:
    return {
        "eventId": event_id,
        "stats": stats,
        "statscoverage": coverage or {},
        "odds": {"1x2": {"home": 1.9}, "dnb": {"home": 1.4}},
        **extra,
    }


@pytest.fixture(autouse=True)
def _isolated_coverage_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(cov, "COVERAGE_DIR", tmp_path / "coverage")
    return tmp_path


def _write_sidecar(tmp_path: Path, events: list[dict]) -> Path:
    p = tmp_path / "sidecar.json"
    p.write_text(json.dumps({"date": "2026-10-02", "events": events}), encoding="utf-8")
    return p


def test_counts_presence_and_eligibility(tmp_path: Path) -> None:
    events = [
        _event("a", {"standings": {"home": {"played": 3}}, "referee": None}, {"leaguetable": True, "referee": True}),
        _event("b", {"standings": None}, {"leaguetable": True, "referee": True}),
        _event("c", {"standings": {"home": {"played": 1}}}, {"leaguetable": True}),
    ]
    report = cov.audit(_write_sidecar(tmp_path, events), "2026-10-02")
    assert report["fixtures"] == 3
    assert report["fields"]["stats.standings"] == {
        "present": 2,
        "eligible": 3,
        "pct": 66.67,
        "median7d": None,
    }
    assert report["fields"]["event.referee"]["pct"] == 0.0
    assert report["fields"]["event.referee"]["eligible"] == 2
    assert report["fields"]["odds.dnb"]["pct"] == 100.0


def test_zero_and_empty_dicts_are_not_presence(tmp_path: Path) -> None:
    """`{played: 0}` is data; `{}` and `null` are not. Without this the manifest
    would report 100% coverage on a field that is present but empty."""
    events = [_event("a", {"goals": {"home": {}, "away": None}}), _event("b", {})]
    report = cov.audit(_write_sidecar(tmp_path, events), "2026-10-02")
    assert report["fields"]["stats.goals"]["present"] == 0


def test_alert_fires_on_a_30_point_drop(tmp_path: Path) -> None:
    for day in ("2026-10-01", "2026-10-02"):
        (cov.COVERAGE_DIR).mkdir(parents=True, exist_ok=True)
        (cov.COVERAGE_DIR / f"endpoint_coverage_{day}.json").write_text(
            json.dumps(
                {
                    "date": day,
                    "fields": {"event.referee": {"pct": 95.0}},
                }
            ),
            encoding="utf-8",
        )
    # Today's referee block is present on 0 of 10.
    events = [_event(f"e{i}", {}) for i in range(10)]
    report = cov.audit(_write_sidecar(tmp_path, events), "2026-10-03")
    row = report["fields"]["event.referee"]
    assert row["median7d"] == 95.0
    assert row["delta"] == -95.0
    assert [a["field"] for a in report["alerts"]] == ["event.referee"]


def test_no_alert_inside_the_20_point_band(tmp_path: Path) -> None:
    (cov.COVERAGE_DIR).mkdir(parents=True, exist_ok=True)
    (cov.COVERAGE_DIR / "endpoint_coverage_2026-10-01.json").write_text(
        json.dumps({"date": "2026-10-01", "fields": {"stats.goals": {"pct": 90.0}}}),
        encoding="utf-8",
    )
    # 10 fixtures, goals on 8 -> 80%, i.e. -10 points: inside the band.
    events = [_event(f"e{i}", {"goals": {"home": {"avg_scored": 1.0}}}) for i in range(8)]
    events += [_event(f"f{i}", {}) for i in range(2)]
    report = cov.audit(_write_sidecar(tmp_path, events), "2026-10-02")
    assert report["fields"]["stats.goals"]["delta"] == -10.0
    assert report["alerts"] == []


def test_write_round_trips(tmp_path: Path) -> None:
    events = [_event("a", {"goals": {"home": {"avg_scored": 1.0}}})]
    out = cov.write(cov.audit(_write_sidecar(tmp_path, events), "2026-10-02"))
    assert out.exists()
    assert json.loads(out.read_text(encoding="utf-8"))["date"] == "2026-10-02"


def test_golden_sidecar_is_fully_auditable() -> None:
    """The frozen capture must survive the auditor - a crash here would mean the
    daily job could not report on itself. It also quantifies the D1 defect from
    the outside: the sidecar AS SHIPPED carries 114 BTTS blocks and no AH ladder,
    because half-time markets overwrote the full-time ones."""
    import gzip

    from scrape_fixtures import _parse_odds

    golden = ROOT / "docs" / "evidence" / "golden" / "2026-10-02" / "sportybet_sidecar_2026-10-02.trimmed.json.gz"
    report = cov.audit(golden, "2026-10-02")
    assert report["fixtures"] == 224
    assert report["fields"]["odds.btts"]["present"] == 114, "golden btts baseline shifted"
    assert report["fields"]["odds.ahLadder"]["present"] == 0, "golden has no ahLadder yet"

    # Re-parsing the SAME catalogue with the D1 parser is the fix, measured.
    with gzip.open(golden, "rt", encoding="utf-8") as fh:
        events = json.load(fh)["events"]
    reparsed = [_parse_odds({"markets": (e.get("odds") or {}).get("allMarkets") or []}) for e in events]
    assert sum(1 for r in reparsed if r.get("btts") and r["btts"].get("yes")) == 185
    assert sum(1 for r in reparsed if r.get("ahLadder")) == 219
    assert sum(1 for r in reparsed if r.get("dnb") and r["dnb"].get("away")) == 224