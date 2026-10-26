"""[intel D-5] The dated archive: numbers only, atomic, idempotent, pruned by retention.

Phase 7's entry condition is "≥150 scored picks". Those picks have to survive the scrape that
replaces the sidecar, which is why this exists at all — a history that only lives in
`.tmp/fixtures/sportybet_today.json` is a history that ends tomorrow morning.
"""
from __future__ import annotations

import json

from tools.fixture_intel import history as H

BLOCK = {
    "status": "complete",
    "matrix": {"coverageN": 17},
    "sources": [{"id": "a"}, {"id": "b"}],
    "alignment": {
        "ou_o25": {"support": 72.5, "contradicted": False},
        "btts_yes": {"support": None, "contradicted": False},
        "corners_o85": {"support": 41.0, "contradicted": True},
    },
    "blocked": [{"source": "forebet_ru", "reason": "http_403"}],
}


def test_a_row_carries_the_numbers_a_calibration_needs_and_no_text():
    row = H._numeric_row("e1", dict(BLOCK))
    assert row["eventId"] == "e1" and row["status"] == "complete"
    assert row["coverageN"] == 17 and row["sources"] == 2
    assert row["support"] == {"btts_yes": None, "corners_o85": 41.0, "ou_o25": 72.5}
    assert row["contradicted"] == ["corners_o85"]
    assert row["blocked"] == ["http_403"]
    assert "quotes" not in json.dumps(row), "the archive is a numeric history, not a text copy"


def test_an_unknown_support_stays_null_and_never_becomes_zero():
    """§4.3: a market the matrix never scored is `unknown`, not 0.0 — in the history too."""
    row = H._numeric_row("e1", dict(BLOCK))
    assert row["support"]["btts_yes"] is None


def test_the_archive_writes_one_sorted_file(tmp_path):
    out = H.archive_blocks("2026-10-26", {"b": dict(BLOCK), "a": dict(BLOCK)},
                           root=tmp_path, today="2026-10-26")
    assert out["written"] and out["rows"] == 2
    lines = (tmp_path / "2026-10-26.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["eventId"] for line in lines] == ["a", "b"], "sorted by fixture id"


def test_the_same_blocks_produce_the_same_bytes(tmp_path):
    """Idempotent: a cron retry must not append a second copy of the same night."""
    H.archive_blocks("2026-10-26", {"a": dict(BLOCK)}, root=tmp_path, today="2026-10-26")
    first = (tmp_path / "2026-10-26.jsonl").read_bytes()
    H.archive_blocks("2026-10-26", {"a": dict(BLOCK)}, root=tmp_path, today="2026-10-26")
    assert (tmp_path / "2026-10-26.jsonl").read_bytes() == first


def test_no_blocks_writes_nothing(tmp_path):
    assert H.archive_blocks("2026-10-26", {}, root=tmp_path)["written"] is False
    assert list(tmp_path.glob("*.jsonl")) == []


def test_pruning_removes_only_files_outside_the_window(tmp_path):
    for name in ("2026-09-01", "2026-10-20", "2026-10-25"):
        (tmp_path / f"{name}.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / "notes.jsonl").write_text("keep me\n", encoding="utf-8")
    removed = H.prune(tmp_path, retention_days=30, today="2026-10-26")
    assert removed == ["2026-09-01.jsonl"]
    assert (tmp_path / "notes.jsonl").exists(), "a non-dated file is not ours to delete"
    assert (tmp_path / "2026-10-20.jsonl").exists()


def test_an_unparseable_today_prunes_nothing(tmp_path):
    (tmp_path / "2020-01-01.jsonl").write_text("{}\n", encoding="utf-8")
    assert H.prune(tmp_path, retention_days=30, today="not-a-date") == []
    assert (tmp_path / "2020-01-01.jsonl").exists()


def test_retention_zero_disables_pruning(tmp_path):
    (tmp_path / "2020-01-01.jsonl").write_text("{}\n", encoding="utf-8")
    assert H.prune(tmp_path, retention_days=0, today="2026-10-26") == []
    assert (tmp_path / "2020-01-01.jsonl").exists()


def test_reading_a_missing_archive_is_empty_not_an_error(tmp_path):
    assert H.read_archive("1999-01-01", root=tmp_path) == []


def test_prune_audit_removes_old_dated_directories_only(tmp_path):
    """The audit trail grows one directory per slate; retention has to bound it too."""
    old = tmp_path / "2026-09-01"
    old.mkdir()
    (old / "audit.jsonl").write_text("{}\n", encoding="utf-8")
    fresh = tmp_path / "2026-10-25"
    fresh.mkdir()
    (fresh / "audit.jsonl").write_text("{}\n", encoding="utf-8")
    keep = tmp_path / "history"                       # a sibling with a non-date name
    keep.mkdir()
    (keep / "2026-09-01.jsonl").write_text("{}\n", encoding="utf-8")

    removed = H.prune_audit(tmp_path, retention_days=30, today="2026-10-26")
    assert removed == ["2026-09-01"]
    assert not old.exists() and fresh.exists(), "only the old date went"
    assert (keep / "2026-09-01.jsonl").exists(), "the archive is not this function's business"


def test_scored_picks_counts_fixtures_with_a_real_support(tmp_path):
    """The Phase 7 gate, as a query: null-only blocks are not scored picks."""
    H.archive_blocks("2026-10-25", {"a": dict(BLOCK), "b": dict(BLOCK)}, root=tmp_path,
                     today="2026-10-25")
    unscored = {"status": "partial", "matrix": {"coverageN": 3}, "sources": [],
                "alignment": {"ou_o25": {"support": None}}, "blocked": []}
    H.archive_blocks("2026-10-26", {"c": dict(unscored)}, root=tmp_path, today="2026-10-26")
    assert H.scored_picks(root=tmp_path) == 2, "two scored, one unknown"
