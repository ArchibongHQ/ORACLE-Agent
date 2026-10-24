"""[task_0002 D5/D6] Coverage survives the exit path, and the reader resolves
against the REPO, not against whoever started the process.

TWO DEFECTS, one file, because they are the same silence seen twice:

D5 -- `market_coverage` resolved ``Path(".tmp")``, i.e. the CALLER's CWD, while
   ``tools/build_market_census.py`` writes ``ROOT/.tmp/market_census_<date>.json``.
   A run started from anywhere but the repo root reported "no census" for a census
   that was sitting on disk. The fix is one deterministic default (``ROOT/.tmp``)
   plus the existing ``tmp_dir`` override -- no walk up the tree.
D6 -- `run` caught ``EngineExit`` and returned FOUR keys while its own docstring
   promised six, and the coverage print sat after every branch that can raise, so
   a failed run printed no coverage line at all.

THE SUCCESS PATH IS PINNED ADDITIVELY, here and nowhere else: the same six keys,
exactly one coverage line, and ``wrote <path>`` still the last stdout line. Every
run below uses an EMPTY sidecar and a throwaway ``ROOT``, so neither the real
``.tmp`` nor the golden replay is read or written.

    python -m pytest tools/oracle_engine/test_coverage_exit_path.py -q
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path

import pytest

from tools.build_market_census import coverage_line

from . import run as R

DATE = "2026-10-23"
NOW = "2026-10-23T12:00:00Z"
#: The key set `run`'s docstring promises -- on EVERY outcome, not just the good one.
KEYS = {"slate", "path", "exit", "census", "coverage", "underAudit"}


def _sidecar(tmp_path: Path) -> Path:
    """An empty scrape.

    WHY EMPTY: a run over zero fixtures walks the whole success path (directive
    method, candidate census line, coverage line, ``wrote``) without needing the
    75 MB golden sidecar or its fixtures, so these tests stay fast and hermetic.
    """
    p = tmp_path / "sidecar.json"
    p.write_text(json.dumps({"events": []}), encoding="utf-8")
    return p


def _census(*, dead: int = 2) -> dict:
    """A census carrying only the fields the coverage line reads."""
    return {
        "date": DATE,
        "totals": {"outcomes": 24, "named": 4, "unnamed": 20, "namedPct": 16.7},
        "gates": {
            "named": [f"t{i}" for i in range(4)],
            "modelled": [f"t{i}" for i in range(3)],
            "gradeable": [f"t{i}" for i in range(2)],
            "shippable": [f"t{i}" for i in range(2)],
            "dead": [f"d{i}" for i in range(dead)],
            "violations": {"notGradeable": [], "notModelled": [],
                           "aliasCollisions": [{"id": 0}]},
        },
    }


def _write(path: Path, doc: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _fake_root(tmp_path: Path, *, census_for: str | None = None, dead: int = 2) -> Path:
    """A stand-in repo root, so no test can read or write the real ``.tmp``."""
    root = tmp_path / "repo"
    (root / ".tmp").mkdir(parents=True)
    if census_for is not None:
        _write(root / ".tmp" / f"market_census_{census_for}.json", _census(dead=dead))
    return root


@pytest.fixture
def clean_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """``ROOT`` pointed at a directory whose ``.tmp`` is empty.

    The success run below must behave the same whether or not this machine happens
    to hold a census for DATE, so the default directory is made empty on purpose.
    """
    root = _fake_root(tmp_path)
    monkeypatch.setattr(R, "ROOT", root)
    return root


# ── the success path, pinned (the identity this change must not move) ─────────
def test_a_successful_run_keeps_its_six_keys_and_still_ends_with_wrote(
        tmp_path: Path, clean_root: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    buf, err = io.StringIO(), io.StringIO()
    res = R.run(DATE, None, _sidecar(tmp_path), NOW, out, analyst="off",
                stdout=buf, stderr=err)
    lines = buf.getvalue().splitlines()

    assert res["exit"] == 0
    assert set(res) == KEYS
    # Exactly one coverage line, in the SAME words a missing census printed before
    # D5: the directory actually globbed moved to ROOT/.tmp, the message did not.
    coverage = [ln for ln in lines if ln.startswith("coverage:")]
    assert coverage == [
        f"coverage: census unavailable (no market_census_{DATE}*.json in .tmp)"]
    assert res["coverage"] is None           # no census read, so no block
    assert res["underAudit"] is None         # --under-audit is off by default
    # Order is the contract: the candidate census line, then coverage, then "wrote".
    census_at = next(i for i, ln in enumerate(lines) if ln.startswith("census: "))
    assert census_at < lines.index(coverage[0]) < len(lines) - 1
    assert lines[-1] == f"wrote {res['path']}"


def test_a_run_wired_to_a_census_prints_its_line_and_no_unavailable_line(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """D5 at the CALL SITE: ``_run`` passes no ``tmp_dir``, so a real run must find
    the census in ``ROOT/.tmp`` -- the production branch, where the line is the
    census's own counts and the block travels in the returned dict."""
    repo = _fake_root(tmp_path, census_for=DATE, dead=2)
    monkeypatch.setattr(R, "ROOT", repo)
    out = tmp_path / "out"
    out.mkdir()
    buf = io.StringIO()
    res = R.run(DATE, None, _sidecar(tmp_path), NOW, out, analyst="off",
                stdout=buf, stderr=io.StringIO())
    lines = buf.getvalue().splitlines()

    assert res["exit"] == 0 and set(res) == KEYS
    # [review D7, 2026-10-24] The line is ASKED FOR here, not re-typed. It was a
    # literal until D7 fixed the third field: that field had been
    # `modelled - shippable` under the name "ungradeable", so a type the model
    # gate dropped but a result source could still settle was reported as
    # ungradeable, and D7 began printing the `unshippable` and `gradeable` counts
    # the line had been rendering silently. That change was correct and belongs to
    # D7 -- but it left this file, which owns D5/D6 and not wording, asserting text
    # it does not own, so a reformat turned a test about file resolution red.
    #
    # So the composer is the oracle for the words. This test's subject stays D5/D6:
    # the SUCCESS path finds ROOT/.tmp's census, prints ITS line exactly once, and
    # still ends on `wrote <path>`. The wording itself is pinned in exactly one
    # place, `test_coverage_line`, where the formula and the field order are
    # argued; a second copy here would just be a second copy to forget.
    census_line = coverage_line(_census(dead=2))
    assert lines.count(census_line) == 1
    assert lines.count(census_line) == 1
    assert not [ln for ln in lines if ln.startswith("coverage: census unavailable")]
    assert res["coverage"] is not None
    assert res["coverage"]["dead"] == 2
    assert res["coverage"]["sourceFile"] == (
        repo / ".tmp" / f"market_census_{DATE}.json").as_posix()
    assert lines[-1] == f"wrote {res['path']}"


# ── D6: the exit path ────────────────────────────────────────────────────────
def test_a_failed_run_returns_the_same_six_keys_its_docstring_promises(
        tmp_path: Path) -> None:
    """D6: four keys on the way out was the defect."""
    out = tmp_path / "out"
    out.mkdir()
    buf, err = io.StringIO(), io.StringIO()
    res = R.run("not-a-date", None, _sidecar(tmp_path), NOW, out, analyst="off",
                stdout=buf, stderr=err)

    assert res["exit"] == 2
    assert set(res) == KEYS
    assert res["slate"] is None and res["path"] is None and res["census"] is None
    assert res["coverage"] is None and res["underAudit"] is None
    # The reason still goes to stderr exactly as before: nothing was moved off it.
    assert err.getvalue() == (
        "oracle_engine run: --date must be YYYY-MM-DD, got 'not-a-date'\n")


def test_the_exit_path_prints_exactly_one_coverage_line_naming_the_reason(
        tmp_path: Path) -> None:
    """D6: a failed run must never be silent about coverage."""
    out = tmp_path / "out"
    out.mkdir()
    buf = io.StringIO()
    R.run("not-a-date", None, _sidecar(tmp_path), NOW, out, analyst="off",
          stdout=buf, stderr=io.StringIO())

    # Nothing else is printed on stdout before the raise, so this is the whole
    # stream: one line, in the shape market_coverage's own failure paths use.
    assert buf.getvalue().splitlines() == [
        "coverage: census unavailable "
        "(run exited 2: --date must be YYYY-MM-DD, got 'not-a-date')"]


def test_every_exit_cause_reaches_the_coverage_line_not_just_a_bad_date(
        tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    buf = io.StringIO()
    res = R.run(DATE, None, tmp_path / "missing.json", NOW, out, analyst="off",
                stdout=buf, stderr=io.StringIO())

    assert res["exit"] == 2 and set(res) == KEYS
    lines = buf.getvalue().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(
        "coverage: census unavailable (run exited 2: sidecar unreadable: ")
    assert "missing.json" in lines[0]


# ── D5: the directory the reader resolves against ────────────────────────────
def test_the_default_census_directory_is_the_repos_tmp_not_the_callers_cwd(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """D5: the census is where build_market_census puts it, not where you stand.

    A decoy census sits in the CWD's own ``.tmp`` with a different ``dead`` count:
    the old ``Path(".tmp")`` default would have read the decoy, so this test fails
    without the fix rather than merely passing alongside it.
    """
    repo = _fake_root(tmp_path, census_for=DATE, dead=2)
    caller = tmp_path / "elsewhere"
    _write(caller / ".tmp" / f"market_census_{DATE}.json", _census(dead=9))
    monkeypatch.chdir(caller)
    monkeypatch.setattr(R, "ROOT", repo)

    line, block = R.market_coverage(DATE)

    assert block is not None
    assert block["dead"] == 2, "read the caller's CWD .tmp instead of ROOT/.tmp"
    assert block["sourceFile"] == (repo / ".tmp" / f"market_census_{DATE}.json").as_posix()
    assert not line.startswith("coverage: census unavailable")


def test_the_missing_census_line_names_dot_tmp_when_the_cwd_is_elsewhere(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same words a missing census printed before D5 -- never the CWD."""
    repo = _fake_root(tmp_path)                       # empty .tmp
    caller = tmp_path / "elsewhere"
    caller.mkdir()
    monkeypatch.chdir(caller)
    monkeypatch.setattr(R, "ROOT", repo)

    line, block = R.market_coverage(DATE)

    assert line == (f"coverage: census unavailable "
                    f"(no market_census_{DATE}*.json in .tmp)")
    assert block is None


def test_an_explicit_tmp_dir_still_overrides_the_default(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The override is not collateral damage: a chosen directory still wins."""
    repo = _fake_root(tmp_path, census_for=DATE, dead=2)
    chosen = tmp_path / "chosen"
    _write(chosen / f"market_census_{DATE}.json", _census(dead=7))
    monkeypatch.setattr(R, "ROOT", repo)

    _, block = R.market_coverage(DATE, tmp_dir=chosen)

    assert block is not None
    assert block["dead"] == 7
    assert block["sourceFile"].startswith(chosen.as_posix())


def test_the_newest_walk_still_wins_in_the_default_directory(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """D5 moved the base, so the "newest mtime wins" rule is re-proven on it."""
    repo = _fake_root(tmp_path, census_for=DATE, dead=9)
    older = repo / ".tmp" / f"market_census_{DATE}.json"
    newer = _write(repo / ".tmp" / f"market_census_{DATE}_rerun.json", _census(dead=2))
    os.utime(older, (1_000_000, 1_000_000))
    os.utime(newer, (2_000_000, 2_000_000))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(R, "ROOT", repo)

    _, block = R.market_coverage(DATE)

    assert block is not None
    assert block["dead"] == 2
    assert block["sourceFile"].endswith("_rerun.json")
