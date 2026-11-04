"""[intel §7 Phase 1] The sidecar merge: fill-only, idempotent, atomic, never clobbering.

These tests write to a ``tmp_path`` copy, never to `.tmp/fixtures/` — the real sidecar is
the pipeline's live input, and a test that edits it would be a test that changes today's
board.
"""
from __future__ import annotations

import json
import os

import pytest

from tools.fixture_intel import merge as G

BLOCK = {"version": 1, "status": "complete", "coverageLine": "intel complete"}


def _sidecar(tmp_path, events):
    p = tmp_path / "sidecar.json"
    p.write_text(json.dumps({"events": events}), encoding="utf-8")
    return p


def test_fills_an_empty_event(tmp_path):
    p = _sidecar(tmp_path, [{"eventId": "a"}, {"eventId": "b"}])
    out = G.merge_intel(p, {"a": dict(BLOCK)})
    assert out["ok"] and out["changed"] == 1
    doc = json.loads(p.read_text(encoding="utf-8"))
    assert doc["events"][0]["intel"] == BLOCK
    assert "intel" not in doc["events"][1]


def test_never_overwrites_a_block_the_engine_can_read(tmp_path):
    """Fill-only protects SETTLED evidence — a complete, readable block."""
    good = {"version": 1, "status": "complete", "alignment": {"ou_o25": {"support": 70.0}}}
    p = _sidecar(tmp_path, [{"eventId": "a", "intel": good}])
    out = G.merge_intel(p, {"a": dict(BLOCK)})
    assert out["ok"] and out["skipped"] == 1 and out["changed"] == 0
    assert json.loads(p.read_text(encoding="utf-8"))["events"][0]["intel"] == good


def test_a_block_written_with_the_flag_off_is_replaceable(tmp_path):
    """The trap this test exists for: the intake used to stamp ``enabled: false``.

    `parse_intel` refuses such a block, and a plain fill-only rule then latched it — so
    flipping `intel.enabled` and re-running the intake would report "merged, exit 0"
    while the engine still read nothing. A dead block must be refillable.
    """
    dead = {"version": 1, "status": "complete", "enabled": False,
            "alignment": {"ou_o25": {"support": 70.0}}}
    p = _sidecar(tmp_path, [{"eventId": "a", "intel": dead}])
    live = {"version": 1, "status": "complete", "alignment": {"ou_o25": {"support": 70.0}}}
    out = G.merge_intel(p, {"a": dict(live)})
    assert out["ok"] and out["replaced"] == 1 and out["skipped"] == 0
    assert json.loads(p.read_text(encoding="utf-8"))["events"][0]["intel"] == live


def test_a_partial_block_is_replaceable_by_a_complete_one(tmp_path):
    partial = {"status": "partial", "alignment": {"ou_o25": {"support": 55.0}}}
    p = _sidecar(tmp_path, [{"eventId": "a", "intel": partial}])
    live = {"version": 1, "status": "complete", "alignment": {"ou_o25": {"support": 70.0}}}
    out = G.merge_intel(p, {"a": dict(live)})
    assert out["replaced"] == 1


def test_a_second_identical_run_writes_nothing(tmp_path):
    p = _sidecar(tmp_path, [{"eventId": "a"}])
    G.merge_intel(p, {"a": dict(BLOCK)})
    first = p.read_bytes()
    mtime = p.stat().st_mtime_ns
    out = G.merge_intel(p, {"a": dict(BLOCK)})
    assert out["ok"] and out["changed"] == 0
    assert p.read_bytes() == first and p.stat().st_mtime_ns == mtime


def test_a_concurrent_write_aborts_instead_of_clobbering(tmp_path, monkeypatch):
    p = _sidecar(tmp_path, [{"eventId": "a"}])
    real_write = type(p).write_text

    def _racing_write(self, data, *a, **kw):
        real_write(self, data, *a, **kw)
        # simulate the scrape landing between our read and our replace
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    monkeypatch.setattr(type(p), "write_text", _racing_write, raising=False)
    out = G.merge_intel(p, {"a": dict(BLOCK)})
    assert out["ok"] is False and out["reason"] == "concurrent_write"
    assert "intel" not in json.loads(p.read_text(encoding="utf-8"))["events"][0]


def test_no_temp_file_is_left_behind(tmp_path):
    p = _sidecar(tmp_path, [{"eventId": "a"}])
    G.merge_intel(p, {"a": dict(BLOCK)})
    assert [f.name for f in tmp_path.iterdir()] == ["sidecar.json"]


def test_a_missing_sidecar_is_reported_not_raised(tmp_path):
    out = G.merge_intel(tmp_path / "nope.json", {"a": dict(BLOCK)})
    assert out == {"ok": False, "changed": 0, "filled": 0, "replaced": 0, "skipped": 0,
                   "reason": "sidecar_missing"}


def test_an_unknown_event_is_counted_and_named(tmp_path):
    p = _sidecar(tmp_path, [{"eventId": "a"}])
    out = G.merge_intel(p, {"zzz": dict(BLOCK)})
    assert out["ok"] and out["reason"] == "events_not_found:1"
