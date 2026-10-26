"""[intel §5.4/§5.5, D-5] What a run REPORTS: the coverage line, the audit row, the archive.

`test_agent.py` pins the run's decisions (statuses, blocked census, the merge). This file pins
the things an operator reads afterwards — and each of them was wrong or missing before
2026-10-26:

* the audit trail defaulted into the *tracked* `docs/evidence/` directory, so every cron run
  dirtied the working tree and an operational log could be committed as if it were evidence;
* the coverage line printed one status (the modal one) and a raw dict, so a slate with 17
  `unavailable` and 41 `complete` read as pure success;
* §5.5's "intel thin" had no home, `intel.min_prediction_sources` was dead config, and
  `retention_days` bounded nothing;
* nothing archived the support values, so Phase 7's "≥150 scored picks" could never be
  counted (D-5).

Every test here asserts a fact a human would otherwise have to trust.
"""
from __future__ import annotations

import json

import pytest

from tools.fixture_intel import agent as A
from tools.fixture_intel import history as H
from tools.fixture_intel import sources as SR

RICH = {
    "eventId": "e1", "home": "A", "away": "B", "league": "L",
    "kickoff_utc": "2026-10-25T14:00:00Z",
    "stats": {
        "goals": {"home": {"avg_scored": 2.1, "avg_conceded": 0.8},
                  "away": {"avg_scored": 1.3, "avg_conceded": 1.4}},
        "recentGoals": {"home": {"scored_avg": 2.4, "conceded_avg": 0.6},
                        "away": {"scored_avg": 1.0, "conceded_avg": 1.6}},
        "scoringConceding": {
            "home": {"scored_avg": 2.5, "conceded_avg": 0.5, "btts_rate": 0.25,
                     "clean_sheet_rate": 0.5, "failed_to_score_rate": 0.0},
            "away": {"scored_avg": 1.5, "conceded_avg": 1.5, "btts_rate": 0.75,
                     "clean_sheet_rate": 0.25, "failed_to_score_rate": 0.25}},
        "overunder": {"home": {"over15_pct": 0.75, "over25_pct": 0.5, "over35_pct": 0.25},
                      "away": {"over15_pct": 0.5, "over25_pct": 0.5, "over35_pct": 0.25}},
        "recentCorners": {"home": 5.2, "away": 4.4},
        "recentCornersAgainst": {"home": 4.0, "away": 5.0},
        "specialsRecent": {"home": {"for": {"corners": 5.8}, "against": {"corners": 4.1}},
                           "away": {"for": {"corners": 4.6}, "against": {"corners": 5.3}}},
        "seasonHalves": {"home": {"goals_p1": 8, "goals_p2": 9, "matches": 8},
                         "away": {"goals_p1": 5, "goals_p2": 6, "matches": 8}},
        "recentMatchDetails": {"home": [{"venue": "home", "gf": 2, "ga": 1},
                                        {"venue": "away", "gf": 1, "ga": 1}],
                               "away": [{"venue": "away", "gf": 0, "ga": 2},
                                        {"venue": "home", "gf": 1, "ga": 3}]},
        "form": {"home": {"w": 4, "d": 1, "l": 0}, "away": {"w": 1, "d": 1, "l": 3}},
        "standings": {"home": {"pos": 2}, "away": {"pos": 11}},
    },
    "xg": {"home": {"xgf": 2.0, "xga": 1.0, "src": "fotmob"},
           "away": {"xgf": 1.2, "xga": 1.9, "src": "fotmob"}},
    "odds": {"allMarkets": [{"id": "ou_o25"}, {"id": "btts_yes"}, {"id": "cor_a_o45"}]},
}

THIN = {"eventId": "e2", "home": "C", "away": "D", "league": "L",
        "kickoff_utc": "2026-10-25T16:00:00Z",
        "stats": {"goals": {"home": {"avg_scored": 1.4, "avg_conceded": 1.1},
                            "away": {"avg_scored": 1.2, "avg_conceded": 1.3}}},
        "odds": {"allMarkets": [{"id": "ou_o25"}]}}

EMPTY = {"eventId": "e3", "home": "E", "away": "F", "league": "L",
         "kickoff_utc": "2026-10-25T18:00:00Z", "odds": {"allMarkets": []}}


def _panel(n: int = 12, kind: str | None = "prediction") -> str:
    srcs = []
    for i in range(n):
        s = {"name": f"site{i}", "url": f"https://site{i}.example/p",
             "lang": "ru" if i == 0 else "en", "market": "ou_o25", "side": "for",
             "quote": f"Over 2.5 looks likely {i}"}
        if kind is not None:
            s["kind"] = kind
        srcs.append(s)
    return json.dumps({"sources": srcs})


def _sidecar(tmp_path, events):
    p = tmp_path / "sidecar.json"
    p.write_text(json.dumps({"events": events}), encoding="utf-8")
    return p


@pytest.fixture(autouse=True)
def _isolated_archive(tmp_path, monkeypatch):
    """Every run in this file archives into tmp_path — never into `.tmp/fixture_intel/`."""
    monkeypatch.setattr(H, "DEFAULT_ROOT", tmp_path / "history")


def _rows(tmp_path) -> list[dict]:
    return H.read_archive("2026-10-25", root=tmp_path / "history")


# ── 1. the audit trail no longer lands in the evidence tree ──────────────────
def test_the_audit_default_lands_in_tmp_and_never_in_the_evidence_tree(tmp_path, monkeypatch):
    """A cron run must not dirty a tracked directory.

    The default used to be `docs/evidence/fixture_intel/audit_<date>.jsonl`, so every slate
    appended to a directory the repo treats as evidence. `REPO` is redirected here rather
    than the path being re-derived, so the test fails if the default ever moves back.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(A, "REPO", repo)
    p = _sidecar(tmp_path, [RICH])
    A.run_date("2026-10-25", sidecar=p, no_llm=True, now="2026-10-25T07:00:00Z")
    landed = repo / ".tmp" / "fixture_intel" / "2026-10-25" / "audit.jsonl"
    assert landed.is_file(), "the audit row must land under .tmp/fixture_intel/<date>/"
    assert not (repo / "docs" / "evidence" / "fixture_intel").exists()


def test_an_explicit_audit_dir_still_wins_and_appends_one_row_per_run(tmp_path):
    p = _sidecar(tmp_path, [RICH])
    for _ in range(2):
        A.run_date("2026-10-25", sidecar=p, no_llm=True,
                   now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    lines = (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2, "a re-run appends; it must not truncate the history"
    row = json.loads(lines[-1])
    assert row["date"] == "2026-10-25" and isinstance(row["wallMs"], int) and row["wallMs"] >= 0


# ── 2. the coverage line is the plan's shape, with the zeros printed ────────
def test_the_coverage_line_is_the_plans_shape():
    line = A._run_coverage_line(counts={"complete": 41, "partial": 17, "unavailable": 2},
                                sources=480, attempted=1500, ru=310, blocked=1, thin=2, calls=60)
    assert line == ("intel: complete 41 · partial 17 · unavailable 2 · sources 480/1500 "
                    "(ru 310) · blocked 1 · thin 2 · calls 60")


def test_the_coverage_line_prints_every_status_even_at_zero():
    """"unavailable 0" must be visible: absent is not the same as never wired."""
    line = A._run_coverage_line(counts={"complete": 2}, sources=0, attempted=0, ru=0,
                                blocked=0, thin=0, calls=0)
    assert "partial 0" in line and "unavailable 0" in line and "thin 0" in line


def test_a_run_aggregates_the_panel_denominator_across_blocks(tmp_path):
    """§6.2 coverage is `returned / attempted`; attempted is the registry, never the answer.

    `panel_claims` is called with ``limit_sources = intel.min_sources`` (10), so 12 returned
    claims are capped at 10 — and the denominator stays the registry (25). A line that read
    ``10/10`` would be measuring the cap against itself.
    """
    p = _sidecar(tmp_path, [RICH])
    out = A.run_date("2026-10-25", sidecar=p, no_llm=True,
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert "sources 0/0 (ru 0)" in out["coverageLine"], out["coverageLine"]
    out2 = A.run_date("2026-10-25", sidecar=p, call_fn=lambda _p: _panel(),
                      now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    capped = min(12, int(A._cfg()["min_sources"]))
    assert f"sources {capped}/{len(SR.panel())} (ru 1)" in out2["coverageLine"], out2["coverageLine"]


# ── 3. §5.5 "intel thin" ───────────────────────────────────────────────────
def test_a_thin_fixture_is_counted_in_the_line_and_named_in_the_audit(tmp_path):
    p = _sidecar(tmp_path, [RICH, THIN])
    out = A.run_date("2026-10-25", sidecar=p, no_llm=True,
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["thin"] == ["e2"], out["thin"]
    assert "thin 1" in out["coverageLine"]
    row = json.loads((tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["thin"] == ["e2"], "the audit row says WHICH fixture, not just how many"


def test_a_zero_row_fixture_is_unavailable_and_never_thin(tmp_path):
    """A fixture with no rows is `unavailable` — a stated absence, a different severity."""
    p = _sidecar(tmp_path, [EMPTY])
    out = A.run_date("2026-10-25", sidecar=p, no_llm=True,
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["status"] == {"unavailable": 1}
    assert out["thin"] == [] and "thin 0" in out["coverageLine"]


def test_thin_never_rides_into_the_block(tmp_path):
    """The block shape is frozen (`parse_intel` reads a whitelist); `thin` lives on the run."""
    from tools.oracle_engine import intel_contract as IC

    p = _sidecar(tmp_path, [THIN])
    A.run_date("2026-10-25", sidecar=p, no_llm=True, now="2026-10-25T07:00:00Z",
               audit_dir=tmp_path)
    block = json.loads(p.read_text(encoding="utf-8"))["events"][0]["intel"]
    assert "thin" not in block
    assert IC.validate_intel(dict(block))[0] == []


# ── 4. §6.2 prediction floor ───────────────────────────────────────────────
def test_min_prediction_sources_refuses_a_panel_of_stats(tmp_path):
    """≥10 sources is not enough if none of them states a pick (§6.2)."""
    p = _sidecar(tmp_path, [RICH])
    out = A.run_date("2026-10-25", sidecar=p, call_fn=lambda _p: _panel(kind="stats"),
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["status"] == {"partial": 1}, "a stats-only panel cannot be `complete`"


def test_sources_without_a_kind_still_count_as_prediction(tmp_path):
    """Blocks written before `kind` existed must not be demoted by the new floor."""
    p = _sidecar(tmp_path, [RICH])
    out = A.run_date("2026-10-25", sidecar=p, call_fn=lambda _p: _panel(kind=None),
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["status"] == {"complete": 1}, out["blocked"]


# ── 5. D-5 the archive ─────────────────────────────────────────────────────
def test_the_archive_is_written_after_a_run_and_carries_no_quotes(tmp_path):
    p = _sidecar(tmp_path, [RICH])
    out = A.run_date("2026-10-25", sidecar=p, call_fn=lambda _p: _panel(),
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["archive"]["written"] is True and out["archive"]["rows"] == 1
    rows = _rows(tmp_path)
    assert len(rows) == 1 and rows[0]["eventId"] == "e1"
    assert "support" in rows[0] and "quote" not in json.dumps(rows[0])


def test_a_dry_run_writes_no_archive(tmp_path):
    p = _sidecar(tmp_path, [RICH])
    out = A.run_date("2026-10-25", sidecar=p, no_llm=True, dry_run=True,
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["archive"] == {}
    assert _rows(tmp_path) == [], "a dry run must write nothing at all"


def test_the_cli_can_point_the_audit_trail_somewhere_else(tmp_path):
    """§5.4's override must be reachable from the CLI, not just from `run_date(...)`.

    `--audit-dir` did not exist until 2026-10-26: `run_date(audit_dir=…)` was there and no
    cron job could reach it, so the default was the only behaviour in production.
    """
    from tools.fixture_intel import __main__ as CLI

    p = _sidecar(tmp_path, [RICH])
    code = CLI.main(["--date", "2026-10-25", "--sidecar", str(p), "--no-llm", "--dry-run",
                     "--audit-dir", str(tmp_path)])
    assert code == 0
    assert (tmp_path / "audit.jsonl").is_file()


def test_the_cli_can_point_the_archive_somewhere_else(tmp_path, monkeypatch):
    """D-5's target is a lake path in production; a fixed module constant cannot reach it."""
    from tools.fixture_intel import __main__ as CLI

    p = _sidecar(tmp_path, [RICH])
    lake = tmp_path / "lake"
    code = CLI.main(["--date", "2026-10-25", "--sidecar", str(p), "--no-llm",
                     "--history-dir", str(lake), "--audit-dir", str(tmp_path)])
    assert code == 0
    assert (lake / "2026-10-25.jsonl").is_file()
    monkeypatch.setattr(H, "DEFAULT_ROOT", H.DEFAULT_ROOT)      # restored by monkeypatch


def test_the_archive_row_keeps_the_support_map_and_never_invents_a_zero(tmp_path):
    """The row a later calibration reads: support per market id, `None` where unknown.

    It is deliberately NOT asserted that a synthetic panel produces a numeric support — the
    alignment decides that, and a test that demanded one would be asserting the harness
    rather than the contract. What is pinned is the shape the Phase 7 query relies on.
    """
    p = _sidecar(tmp_path, [RICH])
    A.run_date("2026-10-25", sidecar=p, call_fn=lambda _p: _panel(),
               now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    rows = _rows(tmp_path)
    assert len(rows) == 1
    support = rows[0]["support"]
    assert isinstance(support, dict) and support, "the row carries the market → support map"
    assert all(v is None or isinstance(v, (int, float)) for v in support.values())
    assert "ou_o25" in support, "the priced market the panel spoke about is keyed by id"
