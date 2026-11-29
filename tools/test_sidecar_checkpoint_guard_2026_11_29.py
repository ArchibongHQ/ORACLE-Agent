"""2026-11-29 incident: a killed run's mid-enrich checkpoint (50 events, no coverage) replaced the day's complete
623-event sidecar and the engine analysed zero fixtures. A checkpoint may never shrink a complete same-day sidecar."""
import json

import pytest

import tools.scrape_fixtures as SF


@pytest.fixture
def sidecar(tmp_path, monkeypatch):
    monkeypatch.setattr(SF, "SPORTYBET_SIDECAR", tmp_path / "sportybet_today.json")
    monkeypatch.setattr(SF, "SPORTYBET_SIDECAR_META", tmp_path / "sportybet_today.meta.json")
    return tmp_path


def _ev(n):
    return [{"eventId": f"e{i}"} for i in range(n)]


def test_a_checkpoint_never_replaces_a_complete_same_day_sidecar(sidecar):
    SF.write_sportybet_sidecar("2026-11-29", _ev(600), coverage={"apiTotalNum": 610})
    SF.write_sportybet_sidecar("2026-11-29", _ev(50))                       # checkpoint: no coverage block
    d = json.loads((sidecar / "sportybet_today.json").read_text(encoding="utf-8"))
    assert len(d["events"]) == 600 and d["coverage"]
    assert len(json.loads((sidecar / "sportybet_today.partial.json").read_text(encoding="utf-8"))["events"]) == 50


def test_a_new_day_or_a_complete_scrape_still_replaces(sidecar):
    SF.write_sportybet_sidecar("2026-11-29", _ev(600), coverage={"apiTotalNum": 610})
    SF.write_sportybet_sidecar("2026-11-30", _ev(50))                       # another day: the checkpoint is the new file
    assert json.loads((sidecar / "sportybet_today.json").read_text(encoding="utf-8"))["date"] == "2026-11-30"
    SF.write_sportybet_sidecar("2026-11-30", _ev(80), coverage={"apiTotalNum": 80})
    assert len(json.loads((sidecar / "sportybet_today.json").read_text(encoding="utf-8"))["events"]) == 80


def test_a_growing_checkpoint_is_written(sidecar):
    SF.write_sportybet_sidecar("2026-11-29", _ev(100), coverage={"apiTotalNum": 100})
    SF.write_sportybet_sidecar("2026-11-29", _ev(150))                      # bigger than the complete one: fine
    assert len(json.loads((sidecar / "sportybet_today.json").read_text(encoding="utf-8"))["events"]) == 150
