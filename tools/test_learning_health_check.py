"""Tests for tools/learning_health_check.py with synthetic temp checkouts.

Run: python -m pytest tools/test_learning_health_check.py -q --basetemp=.tmp/pytest_tmp_sh -p no:cacheprovider
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tools import learning_health_check as lh

DAY = "2026-10-10"
NEXT = "2026-10-11"
NOW = datetime(2026, 10, 11, 11, 0, tzinfo=timezone.utc)          # 12:00 WAT, learning job (10:20) is done
N_FIX = 10


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _jl(path: Path, rows) -> None:
    _w(path, "".join(json.dumps(r) + "\n" for r in rows))


def build(tmp: Path, *, n_fix=N_FIX, closing=None, outcomes=None, state=None, log=None, sidecar=None,
          params_min_n=1500, with_method=True, out_rows=None) -> Path:
    """A healthy checkout; every argument overrides one part."""
    root = tmp / "live"
    fx = [f"sr:match:{i}" for i in range(n_fix)]
    ko = lambda i: datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc) + timedelta(minutes=30 * i)   # noqa: E731
    _w(root / "contract" / "method_params.json", json.dumps({
        "recalibration": {"classes": ["R", "G", "H", "C"], "outcomes_min_n": params_min_n},
        "benter": {"outcomes_min_n": params_min_n}, "h2h": {"skill_min_n": 300}}))
    if with_method:
        recs = [{"eventId": e, "home": f"H{i}", "away": f"A{i}", "kickoff_utc": ko(i).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "status": "PICK", "pick": {"type_key": "x"}, "candidates": [{"type_key": "x"}]}
                for i, e in enumerate(fx)]
        recs.append({"eventId": "sr:match:999", "kickoff_utc": "2026-10-10T20:00:00Z", "status": "NO_BET",
                     "pick": None, "candidates": []})                  # not analysed: must not count
        _w(root / ".tmp" / "oracle_engine" / f"method_{DAY}.json", json.dumps({"records": recs}))
    ids = fx if closing is None else closing
    _jl(root / ".tmp" / "closing_odds" / f"{DAY}.jsonl",
        [{"eventId": e, "type_key": "x", "odds_closing": 1.9, "seen_at": "2026-10-10T12:00:00Z"} for e in ids])
    if outcomes is None:
        rows = []
        for i, e in enumerate(fx):
            for k, cls in enumerate(("R", "G")):
                win = (i + k) % 2
                rows.append({"date": DAY, "eventId": e, "type_key": f"t{k}", "cls": cls, "outcome": win,
                             "p": 0.55, "fair": 0.5, "odds": 2.0, "closing_odds": 1.95, "clv": 0.0256,
                             "restricted": False})
        outcomes = rows
    if outcomes is not False:
        _jl(root / ".tmp" / "learning" / "outcomes.jsonl", out_rows if out_rows is not None else outcomes)
    if state:
        _w(root / "contract" / "method_state.json", json.dumps(state))
    if log is None:
        log = (
            "".join(f"[worker] 2026-10-10T{h:02d}:{m:02d}:00.000Z closing-odds-sweep: start\n"
                    f'[closing-odds] {{"date": "{DAY}", "due": 2, "fetched": 2, "missed": 0, "rows": 9}}\n'
                    f"[worker] 2026-10-10T{h:02d}:{m:02d}:30.000Z closing-odds-sweep: ok in 30.0s\n"
                    for h in (12, 13, 14) for m in (0, 30))
            + f"[worker] {NEXT}T09:20:00.000Z {lh.LEARNING_JOB}: start\n"
              "[learning] fit ok\n"
            + f"[worker] {NEXT}T09:21:00.000Z {lh.LEARNING_JOB}: ok in 60.0s\n"
        )
    _w(root / ".tmp" / "servy_worker_stdout.log", log)
    _w(root / ".tmp" / "fixtures" / "sportybet_today.json",
       sidecar if sidecar is not None else json.dumps({"date": NEXT, "scraped_at": f"{NEXT}T08:30:00Z", "events": []}))
    return root


def run(root: Path, **kw) -> dict:
    return lh.run_checks(root, kw.get("day", DAY), kw.get("now", NOW))


def by_name(v: dict) -> dict:
    return {c["name"]: c for c in v["checks"]}


# ── healthy ───────────────────────────────────────────────────────────────────

def test_healthy_tree_is_ok(tmp_path):
    v = run(build(tmp_path))
    assert v["status"] == "OK", [c for c in v["checks"] if c["status"] != "OK"]
    c = by_name(v)
    assert set(c) == {"closing_odds_capture", "outcomes_rows", "method_state", "panel_values",
                      "closing_odds_sweep_log", "learning_job_log", "sidecar_fresh"}
    assert "10 of 10 analysed fixtures" in c["closing_odds_capture"]["detail"]
    assert "R 10 rows (10 graded)" in c["outcomes_rows"]["detail"] and "G 10 rows" in c["outcomes_rows"]["detail"]
    assert "CLV mean +2.56%" in c["panel_values"]["detail"] and "n=20" in c["panel_values"]["detail"]
    assert "6 runs, 6 ok, 0 failed" in c["closing_odds_sweep_log"]["detail"]


def test_verdict_shape_and_text(tmp_path):
    v = run(build(tmp_path))
    assert v["date"] == DAY and v["status"] == "OK"
    assert all(set(c) == {"name", "status", "detail", "suggested_fix"} for c in v["checks"])
    txt = lh.summary_text(v)
    assert txt.startswith("Learning-loop health for 2026-10-10: OK") and "healthy" in txt


# ── (a) closing odds ──────────────────────────────────────────────────────────

def test_closing_odds_80_percent_boundary(tmp_path):
    ok = by_name(run(build(tmp_path, closing=[f"sr:match:{i}" for i in range(8)])))["closing_odds_capture"]
    assert ok["status"] == "OK" and "8 of 10" in ok["detail"]
    warn = by_name(run(build(tmp_path / "w", closing=[f"sr:match:{i}" for i in range(7)])))["closing_odds_capture"]
    assert warn["status"] == "WARN" and warn["suggested_fix"]
    fail = by_name(run(build(tmp_path / "f", closing=[f"sr:match:{i}" for i in range(4)])))["closing_odds_capture"]
    assert fail["status"] == "FAIL"


def test_closing_odds_file_missing_fails(tmp_path):
    root = build(tmp_path)
    (root / ".tmp" / "closing_odds" / f"{DAY}.jsonl").unlink()
    c = by_name(run(root))["closing_odds_capture"]
    assert c["status"] == "FAIL" and "missing" in c["detail"]


def test_closing_odds_only_counts_fixtures_that_kicked_off(tmp_path):
    root = build(tmp_path, closing=["sr:match:0", "sr:match:1"])
    early = datetime(2026, 10, 10, 13, 0, tzinfo=timezone.utc)      # only fixtures 0..2 have kicked off
    c = by_name(lh.run_checks(root, DAY, early))["closing_odds_capture"]
    assert "2 of 3" in c["detail"] and c["status"] == "WARN"


def test_no_method_file_is_a_warning_not_a_crash(tmp_path):
    c = by_name(run(build(tmp_path, with_method=False)))
    assert c["closing_odds_capture"]["status"] == "WARN" and "method_2026-10-10.json" in c["closing_odds_capture"]["detail"]
    assert c["outcomes_rows"]["status"] == "WARN"


# ── (b) outcomes ──────────────────────────────────────────────────────────────

def test_outcomes_missing_file_fails_when_job_was_due(tmp_path):
    c = by_name(run(build(tmp_path, outcomes=False)))["outcomes_rows"]
    assert c["status"] == "FAIL" and "does not exist" in c["detail"]


def test_outcomes_missing_file_is_ok_before_the_job_is_due(tmp_path):
    early = datetime(2026, 10, 10, 23, 30, tzinfo=timezone.utc)      # board day just ended, job not due
    c = by_name(lh.run_checks(build(tmp_path, outcomes=False), DAY, early))["outcomes_rows"]
    assert c["status"] == "OK" and "not due yet" in c["detail"]


def test_outcomes_coverage_below_80_percent(tmp_path):
    rows = [{"date": DAY, "eventId": f"sr:match:{i}", "type_key": "t", "cls": "R", "outcome": 1, "p": .55,
             "fair": .5, "odds": 2.0, "closing_odds": 1.95, "clv": .02} for i in range(6)]
    c = by_name(run(build(tmp_path, outcomes=rows)))["outcomes_rows"]
    assert c["status"] == "WARN" and "6 of 10" in c["detail"]
    rows = rows[:3]
    assert by_name(run(build(tmp_path / "x", outcomes=rows)))["outcomes_rows"]["status"] == "FAIL"


def test_outcomes_of_other_dates_do_not_count(tmp_path):
    rows = [{"date": "2026-10-09", "eventId": f"sr:match:{i}", "type_key": "t", "cls": "R", "outcome": 1,
             "p": .55, "fair": .5} for i in range(10)]
    assert by_name(run(build(tmp_path, outcomes=rows)))["outcomes_rows"]["status"] == "FAIL"


def test_unfinished_fixtures_are_not_expected(tmp_path):
    root = build(tmp_path, outcomes=[])
    mid = datetime(2026, 10, 10, 12, 30, tzinfo=timezone.utc)        # nothing finished yet (needs ko + 150 min)
    assert by_name(lh.run_checks(root, DAY, mid))["outcomes_rows"]["status"] == "OK"


# ── (c) method_state ──────────────────────────────────────────────────────────

def test_ready_class_without_a_fit_fails(tmp_path):
    c = by_name(run(build(tmp_path, params_min_n=5)))["method_state"]
    assert c["status"] == "FAIL" and "R, G" in c["detail"]


def test_state_present_lists_components_and_age(tmp_path):
    st = {"version": "x", "fitted_at": "2026-10-11T09:25:00Z", "n_by_class": {"R": 10, "G": 10},
          "recalibration": {"R": {"a": 0, "b": .7, "n": 10}, "G": {"a": 0, "b": .6, "n": 10}},
          "benter": {"alpha": .5, "beta": .5, "n": 20}}
    c = by_name(run(build(tmp_path, params_min_n=5, state=st)))["method_state"]
    assert c["status"] == "OK"
    assert "recalibration G (n=10), R (n=10)" in c["detail"] and "benter (n=20 of 5)" in c["detail"]
    assert "R 10/5" in c["detail"]


def test_state_missing_a_ready_class_and_stale_state(tmp_path):
    st = {"fitted_at": "2026-10-11T09:25:00Z", "recalibration": {"R": {"a": 0, "b": .7, "n": 10}}}
    c = by_name(run(build(tmp_path, params_min_n=5, state=st)))["method_state"]
    assert c["status"] == "FAIL" and "no fit" in c["detail"]
    old = {"fitted_at": "2026-09-01T00:00:00Z", "recalibration": {"R": {"n": 3}, "G": {"n": 3}}}
    c = by_name(run(build(tmp_path / "o", params_min_n=5, state=old)))["method_state"]
    assert c["status"] == "WARN" and "older than" in c["detail"]


def test_corrupt_state_fails(tmp_path):
    root = build(tmp_path)
    (root / "contract" / "method_state.json").write_text("{nope", encoding="utf-8")
    assert by_name(run(root))["method_state"]["status"] == "FAIL"


# ── (d) panel sanity ──────────────────────────────────────────────────────────

def _rows(clv=0.02, p_win=0.55, p_lose=0.55, n=10):
    rows = []
    for i in range(n):
        win = i % 2
        rows.append({"date": DAY, "eventId": f"sr:match:{i}", "type_key": "t", "cls": "R", "outcome": win,
                     "p": p_win if win else p_lose, "fair": 0.5, "odds": 2.0, "closing_odds": 1.9, "clv": clv})
    return rows


def test_clv_out_of_bounds_is_suspicious(tmp_path):
    c = by_name(run(build(tmp_path, outcomes=_rows(clv=0.45))))["panel_values"]
    assert c["status"] == "WARN" and "SUSPICIOUS" in c["detail"] and "CLV mean +45.0%" in c["detail"]
    c = by_name(run(build(tmp_path / "n", outcomes=_rows(clv=-0.31))))["panel_values"]
    assert c["status"] == "WARN"


def test_brier_skill_out_of_bounds_is_suspicious(tmp_path):
    c = by_name(run(build(tmp_path, outcomes=_rows(p_win=0.99, p_lose=0.01))))["panel_values"]   # too good to be true
    assert c["status"] == "WARN" and "Brier skill" in c["detail"] and "outside" in c["detail"]


def test_panel_bounds_edges_are_ok(tmp_path):
    c = by_name(run(build(tmp_path, outcomes=_rows(clv=0.30))))["panel_values"]
    assert c["status"] == "OK"


def test_panel_without_rows_is_a_warning(tmp_path):
    assert by_name(run(build(tmp_path, outcomes=False)))["panel_values"]["status"] == "WARN"


def test_clv_missing_prices_are_not_zero(tmp_path):
    rows = _rows()
    for r in rows[:5]:
        r["clv"] = None
        r["closing_odds"] = None
    c = by_name(run(build(tmp_path, outcomes=rows)))["panel_values"]
    assert "n=5" in c["detail"].split("CLV")[1]


# ── (e) worker log ────────────────────────────────────────────────────────────

def test_learning_job_never_ran_fails(tmp_path):
    log = "[worker] 2026-10-10T12:00:00.000Z closing-odds-sweep: start\n[worker] 2026-10-10T12:00:20.000Z closing-odds-sweep: ok in 20.0s\n"
    c = by_name(run(build(tmp_path, log=log)))["learning_job_log"]
    assert c["status"] == "FAIL" and "did not run" in c["detail"]


def test_learning_job_failed_line_fails_and_step_error_warns(tmp_path):
    base = "[worker] 2026-10-10T12:00:00.000Z closing-odds-sweep: start\n[worker] 2026-10-10T12:00:20.000Z closing-odds-sweep: ok in 20.0s\n"
    log = base + f"[worker] {NEXT}T09:20:00.000Z {lh.LEARNING_JOB}: start\n[worker] {NEXT}T09:20:05.000Z {lh.LEARNING_JOB}: FAILED after 5.0s — boom\n"
    assert by_name(run(build(tmp_path, log=log)))["learning_job_log"]["status"] == "FAIL"
    log = (base + f"[worker] {NEXT}T09:20:00.000Z {lh.LEARNING_JOB}: start\n"
           f"[learning] {DAY}: settle FAILED — x\n[worker] {NEXT}T09:21:00.000Z {lh.LEARNING_JOB}: ok in 60.0s\n")
    c = by_name(run(build(tmp_path / "w", log=log)))["learning_job_log"]
    assert c["status"] == "WARN" and "settle FAILED" in c["detail"]


def test_learning_job_in_flight_is_warn_not_fail(tmp_path):
    # [2026-10-13 self-race fix] start with no ok yet + `now` just after the start
    # is the health check observing its own running job -> WARN, not FAIL.
    base = "[worker] 2026-10-10T12:00:00.000Z closing-odds-sweep: start\n[worker] 2026-10-10T12:00:20.000Z closing-odds-sweep: ok in 20.0s\n"
    log = base + f"[worker] {NEXT}T09:20:00.000Z {lh.LEARNING_JOB}: start\n"
    soon = datetime(2026, 10, 11, 9, 20, 4, tzinfo=timezone.utc)   # 4 s after start, as in production
    c = by_name(lh.run_checks(build(tmp_path, log=log), DAY, soon))["learning_job_log"]
    assert c["status"] == "WARN" and "still in flight" in c["detail"]
    # ...but the same log observed 100 min later is a genuinely abandoned job -> FAIL.
    c = by_name(run(build(tmp_path / "late", log=log)))["learning_job_log"]
    assert c["status"] == "FAIL" and "never finished ok" in c["detail"]


def test_learning_job_not_due_yet_is_ok(tmp_path):
    early = datetime(2026, 10, 11, 5, 0, tzinfo=timezone.utc)        # 06:00 WAT, before 10:20 WAT
    log = "[worker] 2026-10-10T12:00:00.000Z closing-odds-sweep: start\n"
    c = by_name(lh.run_checks(build(tmp_path, log=log), DAY, early))["learning_job_log"]
    assert c["status"] == "OK"


def test_sweep_failures_and_misses(tmp_path):
    ok = "[worker] 2026-10-10T12:00:00.000Z closing-odds-sweep: start\n[worker] 2026-10-10T12:00:20.000Z closing-odds-sweep: ok in 20.0s\n"
    bad = "[worker] 2026-10-10T12:05:00.000Z closing-odds-sweep: start\n"
    log = ok * 9 + bad + f"[worker] {NEXT}T09:20:00.000Z {lh.LEARNING_JOB}: start\n[worker] {NEXT}T09:21:00.000Z {lh.LEARNING_JOB}: ok in 1.0s\n"
    root = build(tmp_path, log=log)
    (root / ".tmp" / "servy_worker_stderr.log").write_text(
        "[worker] 2026-10-10T12:05:30.000Z closing-odds-sweep: FAILED after 30.0s — Error: timeout\n", encoding="utf-8")
    c = by_name(run(root))["closing_odds_sweep_log"]
    assert c["status"] == "WARN" and "1 failed" in c["detail"] and "10 runs" in c["detail"]


def test_sweep_never_ran_fails_and_most_failing_fails(tmp_path):
    root = build(tmp_path, log=f"[worker] {NEXT}T09:20:00.000Z {lh.LEARNING_JOB}: start\n")
    assert by_name(run(root))["closing_odds_sweep_log"]["status"] == "FAIL"
    log = "".join(f"[worker] 2026-10-10T12:0{i}:00.000Z closing-odds-sweep: start\n"
                  f"[worker] 2026-10-10T12:0{i}:05.000Z closing-odds-sweep: FAILED after 5.0s — x\n" for i in range(5))
    root = build(tmp_path / "b", log=log)
    assert by_name(run(root))["closing_odds_sweep_log"]["status"] == "FAIL"


def test_sweep_misses_reported(tmp_path):
    log = ("[worker] 2026-10-10T12:00:00.000Z closing-odds-sweep: start\n"
           f'[closing-odds] {{"date": "{DAY}", "due": 10, "fetched": 4, "missed": 6, "rows": 9}}\n'
           "[worker] 2026-10-10T12:00:20.000Z closing-odds-sweep: ok in 20.0s\n"
           f"[worker] {NEXT}T09:20:00.000Z {lh.LEARNING_JOB}: start\n[worker] {NEXT}T09:21:00.000Z {lh.LEARNING_JOB}: ok in 1.0s\n")
    c = by_name(run(build(tmp_path, log=log)))["closing_odds_sweep_log"]
    assert c["status"] == "WARN" and "6 of 10 due fixtures were not fetched" in c["detail"]


def test_log_lines_of_other_days_are_ignored(tmp_path):
    log = ("[worker] 2026-10-09T12:00:00.000Z closing-odds-sweep: start\n"
           "[worker] 2026-10-09T12:00:05.000Z closing-odds-sweep: FAILED after 5.0s — x\n"
           "[worker] 2026-10-10T12:00:00.000Z closing-odds-sweep: start\n[worker] 2026-10-10T12:00:20.000Z closing-odds-sweep: ok in 20.0s\n"
           f"[worker] {NEXT}T09:20:00.000Z {lh.LEARNING_JOB}: start\n[worker] {NEXT}T09:21:00.000Z {lh.LEARNING_JOB}: ok in 1.0s\n")
    c = by_name(run(build(tmp_path, log=log)))["closing_odds_sweep_log"]
    assert c["status"] == "OK" and "1 runs, 1 ok, 0 failed" in c["detail"]


def test_missing_worker_log_warns(tmp_path):
    root = build(tmp_path)
    (root / ".tmp" / "servy_worker_stdout.log").unlink()
    assert by_name(run(root))["worker_log"]["status"] == "WARN"


# ── (f) sidecar ───────────────────────────────────────────────────────────────

def test_sidecar_stale_old_and_missing(tmp_path):
    warn = json.dumps({"date": NEXT, "scraped_at": "2026-10-09T23:00:00Z", "events": []})     # 36 h old
    assert by_name(run(build(tmp_path, sidecar=warn)))["sidecar_fresh"]["status"] == "WARN"
    fail = json.dumps({"date": DAY, "scraped_at": "2026-10-08T08:00:00Z", "events": []})      # 3 days old
    assert by_name(run(build(tmp_path / "f", sidecar=fail)))["sidecar_fresh"]["status"] == "FAIL"
    root = build(tmp_path / "m")
    (root / ".tmp" / "fixtures" / "sportybet_today.json").unlink()
    assert by_name(run(root))["sidecar_fresh"]["status"] == "FAIL"


def test_sidecar_dated_before_the_scores_day_warns(tmp_path):
    s = json.dumps({"date": DAY, "scraped_at": f"{NEXT}T08:30:00Z", "events": []})            # fresh but yesterday's date
    c = by_name(run(build(tmp_path, sidecar=s)))["sidecar_fresh"]
    assert c["status"] == "WARN" and "Expected file date 2026-10-11" in c["detail"]


# ── CLI ───────────────────────────────────────────────────────────────────────

def test_cli_exit_codes_json_and_file(tmp_path, capsys):
    root = build(tmp_path)
    out = tmp_path / "health"
    rc = lh.main(["--root", str(root), "--date", DAY, "--now", NOW.isoformat(), "--json", "--out-dir", str(out)])
    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["status"] == "OK" and printed["date"] == DAY
    saved = json.loads((out / f"learning_{DAY}.json").read_text(encoding="utf-8"))
    assert saved == printed

    (root / ".tmp" / "closing_odds" / f"{DAY}.jsonl").write_text("", encoding="utf-8")
    rc = lh.main(["--root", str(root), "--date", DAY, "--now", NOW.isoformat(), "--no-write"])
    assert rc == 2 and "FAIL" in capsys.readouterr().out


def test_cli_warn_exit_code_and_default_date(tmp_path, capsys):
    root = build(tmp_path, closing=[f"sr:match:{i}" for i in range(7)])
    assert lh.main(["--root", str(root), "--date", DAY, "--now", NOW.isoformat(), "--no-write"]) == 1
    capsys.readouterr()
    assert lh.default_date(NOW) == DAY                        # 12:00 WAT on 10-11 -> yesterday = 10-10
    assert lh.default_date(datetime(2026, 10, 10, 23, 30, tzinfo=timezone.utc)) == DAY   # 00:30 WAT on 10-11
    default_dir = root / ".tmp" / "health"
    lh.main(["--root", str(root), "--date", DAY, "--now", NOW.isoformat()])
    assert (default_dir / f"learning_{DAY}.json").exists()


def test_cli_bad_inputs(tmp_path, capsys):
    assert lh.main(["--root", str(tmp_path / "nope")]) == 2
    assert lh.main(["--root", str(tmp_path), "--date", "10/10/2026"]) == 2
    assert lh.main(["--root", str(tmp_path), "--now", "garbage"]) == 2


def test_script_never_writes_into_the_root_when_asked_not_to(tmp_path):
    root = build(tmp_path)
    before = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    lh.main(["--root", str(root), "--date", DAY, "--now", NOW.isoformat(), "--no-write"])
    after = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert before == after


def test_sidecar_archive_check(tmp_path):
    """[2026-10-17 L1a] no archive folder -> no check; folder present -> OK / WARN cases."""
    root = tmp_path / "r"
    assert lh.check_sidecar_archive(root, DAY) is None
    arch = root / ".tmp" / "fixtures" / "archive"
    arch.mkdir(parents=True)
    assert lh.check_sidecar_archive(root, DAY)["status"] == "WARN"          # folder but no file for DAY
    (arch / f"sportybet_{DAY}.json.gz").write_bytes(b"x")
    (arch / f"sportybet_{DAY}.sha256").write_text("abc", encoding="utf-8")
    assert lh.check_sidecar_archive(root, DAY)["status"] == "OK"            # no recorded hash to compare
    _w(root / ".tmp" / "oracle_engine" / f"inputs_{DAY}.json", json.dumps({"sidecarSha256": "abc"}))
    assert lh.check_sidecar_archive(root, DAY)["status"] == "OK"
    _w(root / ".tmp" / "oracle_engine" / f"inputs_{DAY}.json", json.dumps({"sidecarSha256": "zzz"}))
    assert lh.check_sidecar_archive(root, DAY)["status"] == "WARN"


def test_rotated_worker_log_is_read(tmp_path):
    """2026-11-08: Servy rotated the log one second before the 11-07 check, which then read 0 sweep lines (false FAIL)."""
    import os
    fresh = f"[worker] {NEXT}T09:35:30.000Z {lh.LEARNING_JOB}: ok in 900.0s\n"
    root = build(tmp_path, log=fresh)
    assert by_name(run(root))["closing_odds_sweep_log"]["status"] == "FAIL"          # only the fresh file: the old false FAIL
    rotated = root / ".tmp" / "servy_worker_stdout.20261011_093527.log"
    _w(rotated, "[worker] 2026-10-10T12:00:00.000Z closing-odds-sweep: start\n"
                "[worker] 2026-10-10T12:00:20.000Z closing-odds-sweep: ok in 20.0s\n")
    assert by_name(run(root))["closing_odds_sweep_log"]["status"] == "OK"
    lo, _ = lh.wat_window(DAY)
    os.utime(rotated, (lo.timestamp() - 3600, lo.timestamp() - 3600))              # written before the window: ignored
    assert by_name(run(root))["closing_odds_sweep_log"]["status"] == "FAIL"
