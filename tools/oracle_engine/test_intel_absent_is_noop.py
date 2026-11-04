"""WHY THIS FILE EXISTS — Phase 0 of the Fixture Intelligence plan, the licence
for every later phase (`docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md:523-531`;
frozen interfaces in `docs/plans/FIXTURE_INTEL_INTERFACE_FREEZE.md:155`).

Every later phase (1-7) rests on one claim: *a slate with no `intel` key does not
move*. That claim is worth nothing unless today's behaviour is pinned BEFORE the
first line of intel code is written, so this module records a snapshot from a real
engine run and then keeps re-proving it:

1. :func:`test_intel_absent_slate_is_identical_across_two_runs` runs the real engine
   twice on a 3-fixture slice of the live sidecar, analyst off, clock pinned to the
   inputs doc's ``nowUtc``, out-dirs in ``tmp_path`` — and compares a canonical hash
   of the DECISION surface of the slate (the board, ``coverageLine``, pick counts).
   :func:`board_projection` holds the exact whitelist and the documented drop list.
2. :func:`test_slate_carries_no_intel_text` asserts ``"intel"`` occurs ZERO times in
   the serialized slate — the engine does not read the field yet (plan §2.1 audit).
3. :func:`test_board_matches_recorded_phase0_snapshot` compares today's board with
   ``docs/evidence/fixture_intel/phase0.json``, which :func:`record` writes by
   running this same code path. Nothing in that file is hand-typed.

WHY A PROJECTION AND NOT THE WHOLE SLATE: two runs legitimately differ in the
caller's sidecar file name, in the identity hashes of the caller's bytes and in the
run's clock stamps; a hash over the raw file would pin those instead of the board.
So :func:`board_projection` keeps every field a board row's decision is made of and
drops the rest BY NAME, each with its reason (see ``_DROPPED``). It is a whitelist,
not an excuse: an over-broad drop list would make this test vacuous, so the
deterministic-but-out-of-scope group is listed separately and the second run's FULL
slate is compared too (measured identical; recorded as ``fullSlateIdentical``).

``.tmp/`` is not committed, so a fresh clone has no inputs doc: every test here
SKIPS with a stated reason instead of failing (:func:`_discover_inputs`).

    python -m pytest tools/oracle_engine/test_intel_absent_is_noop.py -q
    python -m tools.oracle_engine.test_intel_absent_is_noop --record   # re-pin
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

from tools.oracle_engine import contract
from tools.oracle_engine import run as R

ROOT = Path(__file__).resolve().parents[2]
INPUTS_DIR = ROOT / ".tmp" / "oracle_engine"
PREFERRED_INPUTS = "inputs_2026-10-25.json"
EVIDENCE_PATH = ROOT / "docs" / "evidence" / "fixture_intel" / "phase0.json"
SLICE_N = 3
#: The one line every run prints about market coverage (run.py:933-938 — D6's law).
_COVERAGE_PREFIXES = ("coverage: ", "named ")
#: Why "nothing usable on this machine" is a SKIP and not a failure: `.tmp/` is not
#: committed, so CI on a fresh clone must stay green with this module present.
_SKIP_REASON = (
    f"no usable inputs doc under {INPUTS_DIR} (checked {PREFERRED_INPUTS} and every "
    "inputs_*.json there): .tmp/ is not committed, so a fresh clone has nothing to "
    "pin. Phase 0 evidence lives in docs/evidence/fixture_intel/phase0.json."
)


# ── inputs discovery (skip, never fail, on a fresh clone) ────────────────────
def _inputs_candidates() -> list[Path]:
    """Today's inputs doc first, then every other one newest-first by NAME.

    By name and not by mtime on purpose: the names are date stamps, so the order is
    the same on every machine (an mtime touches the filesystem's history, not the
    run's), and `record()` must name the SAME doc it used when it runs again.
    """
    preferred = INPUTS_DIR / PREFERRED_INPUTS
    others = sorted(INPUTS_DIR.glob("inputs_*.json"), key=lambda p: p.name, reverse=True)
    return [preferred] + [p for p in others if p.name != PREFERRED_INPUTS]


def _discover_inputs() -> Optional[dict]:
    """The first inputs doc whose ``sidecarPath`` exists on disk, or ``None``.

    ``None`` is what makes this module safe to run on a fresh clone (``.tmp/`` is not
    committed) and after a cleanup: the caller skips. A doc that exists but points at
    a sidecar that has been swept away is not usable either — the engine would exit 2
    — so it is skipped the same way and the NEXT newest doc is tried instead
    (`run.py:502-511`, ``--sidecar`` / ``inputs.sidecarPath`` resolution).
    """
    want = contract.contract_version()
    for path in _inputs_candidates():
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(doc, dict) or str(doc.get("contractVersion")) != want:
            continue                                     # run.py:107-109 -> exit 2
        sidecar = doc.get("sidecarPath")
        if not isinstance(sidecar, str) or not sidecar.strip() or not Path(sidecar).is_file():
            continue
        date, now = doc.get("date"), doc.get("nowUtc")
        if not isinstance(date, str) or not isinstance(now, str) or not date or not now:
            continue
        return {"path": path, "doc": doc, "sidecar": Path(sidecar), "date": date,
                "nowUtc": now, "fallback": path.name != PREFERRED_INPUTS}
    return None


# ── the 3-fixture slice ──────────────────────────────────────────────────────
def _slice_ids(events: list[dict]) -> list[str]:
    """The 3 fixtures to run, chosen deterministically from the sidecar alone.

    RULE: richest fixtures first — ``marketCount`` descending, ``eventId`` ascending
    as the tie-break. WHY NOT "the alphabetically first three eventIds": measured on
    the 2026-10-25 sidecar those three are 17-candidate placeholder fixtures that the
    directive method declines outright, so the slice produced an EMPTY board
    (``selectedTop39 == []``) and the hash would have pinned nothing at all. The
    richest-coverage rule is computable from the sidecar with no run, no clock and no
    network, so it lands on the same three fixtures everywhere, and it lands on
    fixtures the method can actually price (measured: 2 board rows, 3 fixtures).
    """
    ranked = sorted(events, key=lambda ev: (-int(ev.get("marketCount") or 0),
                                            str(ev.get("eventId"))))
    return [str(ev.get("eventId")) for ev in ranked[:SLICE_N]]


def _write_slice(spec: dict, dest_dir: Path) -> tuple[Path, list[str]]:
    """Write a 3-event sidecar (same envelope as the live one) and return its path.

    The live sidecar on 2026-10-25 is 103 MB / 819 events; the per-fixture stage is
    the expensive part of a run, so a slice is what keeps this module inside its
    ~90 s budget. Only ``events`` is read by the engine (`oracle_indep_run.load_events`),
    the rest of the envelope is carried over so the file is a faithful stand-in.
    """
    raw = json.loads(spec["sidecar"].read_text(encoding="utf-8"))
    events = raw.get("events") or []
    ids = _slice_ids(events)
    by_id = {str(ev.get("eventId")): ev for ev in events}
    payload = {k: raw.get(k) for k in ("date", "scraped_at", "coverage")}
    payload["events"] = [by_id[i] for i in ids if i in by_id]
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / "sidecar_slice.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path, [str(ev.get("eventId")) for ev in payload["events"]]


# ── one pinned engine run ────────────────────────────────────────────────────
def _run_once(spec: dict, slice_path: Path, out_dir: Path) -> dict:
    """One real ``run.run()``: analyst off, workers 1, clock pinned, output captured.

    ``workers=1`` keeps the per-fixture stage in-process (no process pool): the run is
    3 fixtures, so the pool would cost more than it saves, and one process makes the
    comparison a question about the engine rather than about a pool.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    # The per-fixture stage memoises its whole result set in-process, keyed by sidecar
    # sha | now | news | lambda base (`run.py:187-224`). Two runs of THIS test share
    # that key, so without this line the second run would replay the first run's
    # results and the comparison would only cover board assembly. Clearing it makes
    # run B a genuine recomputation — the thing the pin is supposed to prove.
    R._MEMO.clear()
    buf, err = io.StringIO(), io.StringIO()
    res = R.run(spec["date"], spec["path"], slice_path, spec["nowUtc"], out_dir,
                analyst="off", workers=1, stdout=buf, stderr=err)
    stdout = buf.getvalue()
    if res["exit"] != 0:
        raise RuntimeError(f"engine exited {res['exit']} on the pinned slice "
                           f"{slice_path.name}: {(err.getvalue() or stdout)[-2000:]}")
    slate = res["slate"]
    if not isinstance(slate, dict):
        raise RuntimeError("engine exited 0 without a slate")
    return {"slate": slate, "stdout": stdout, "coverageLine": _coverage_line(stdout),
            "slateText": R.dumps(slate)}


def _coverage_line(stdout_text: str) -> str:
    """The run's single market-coverage line (``run.py:933-938``).

    Read off stdout rather than recomputed: the line is part of what a run prints, and
    "exactly one, on every run" is the invariant `run.coverage_exit_line` exists to
    keep (run.py:1045-1062) — a second one is a failure, not something to pick from.
    """
    lines = [ln for ln in stdout_text.splitlines() if ln.startswith(_COVERAGE_PREFIXES)]
    if len(lines) != 1:
        raise RuntimeError(f"expected exactly one coverage line, found {len(lines)}: {lines}")
    return lines[0]



# ── the projection: what gets hashed, and what is dropped on purpose ─────────
#: Per board row: THE DECISION SURFACE, and nothing else. `p` is `pShip` (the shipped
#: probability) and not `modelProb`/`pBlend`; `odds` is `bookOdds` (the price the row
#: is taken at); `side` is the market LABEL because that string is what carries the
#: direction and the rung ("Away Team Total Corners Over 4.5") — `marketType` alone
#: does not name the line.
_ROW_FIELDS = (
    ("fixtureId", "eventId"), ("marketId", "marketType"), ("side", "market"),
    ("odds", "bookOdds"), ("edge", "edge"), ("p", "pShip"), ("ev", "evShip"),
    ("tier", "tier"), ("track", "track"), ("stakePct", "stakePct"),
    ("kickoffUtc", "kickoffUtc"),
)
#: `rank` is not a row key — it is the row's 1-based INDEX on the board, so a re-order
#: between two runs is a hash change even when every row object is unchanged.
_DROP_GROUPS = (
    ("volatile by construction — never allowed to reach a reproducibility hash", (
        ("generatedAt, nowUtc", "run clock stamps: pinned to inputs.nowUtc here, so they "
                                "would match; dropped so the hash answers 'what did the "
                                "board decide', not 'what time was it'"),
        ("engineMeta.sidecar", "the CALLER's sidecar file NAME — this module hands the "
                               "engine a tmp_path slice, so it differs per run and host"),
        ("engineMeta.sidecarSha256, engineMeta.inputsHash",
         "identity hashes of the caller's bytes; they move with the capture, never "
         "with a decision"),
    )),
    ("deterministic but not the decision — reported evidence, kept out because the "
     "rows above and the full-slate comparison below already cover it", (
        ("engineMeta (census/method/audit/warnings), fixtureReports, divergenceReport, "
         "noBet, noBetFixtures, noBetCause, verdictTable, verdictSummary, gapManifest, "
         "vetoCensus, candidateCensus, boardPolicyCensus, tailGuardedRows, "
         "nullMapCensus, priceIntegrityCensus, sanityGates, reserves",
         "run-level reports and censuses: derived summaries, not picks"),
        ("top39", "the pre-cap ranking — it can only differ when the board does"),
        ("boardCounts, fixturesAnalyzed, viableCount, fixtureCount, date, schemaVersion, "
         "engine",
         "run identity; boardCounts.selectedRows IS boardLines and "
         "fixtureReports is the slice size"),
        ("row: modelProb, marketFair, pBlend, pModel, modelWeight",
         "pricing intermediates behind the shipped p"),
        ("row: tally, cPrime, xPrime, dqs, corroborationCount, gatesPassed, marginSource",
         "the evidence trail that PRODUCED the gate verdicts, already reflected in "
         "tier/track"),
        ("row: lambdaBase, liveOdds, evLive, lamMarket, lamStats, tiltPct, fitResidual, "
         "lambdaFitError, calibrationK, calibrationSource",
         "diagnostics; null on this slice"),
        ("row: finishingShadow, refereeShadow", "shadow-only, never priced"),
        ("row: pickId", "redundant with fixtureId+marketId"),
        ("row: home, away, league", "fixture identity: fixtureId already names it"),
    )),
)


def board_projection(slate: dict, coverage_line: str) -> dict:
    """The hashable decision surface of a slate — see ``_ROW_FIELDS``/``_DROP_GROUPS``.

    ``boardLines`` is the number of rows on the board; ``pickCount`` is the number of
    DISTINCT fixtures those rows pick (one fixture can carry two board lines, so the
    two are not the same statement). Both are in the hash, so a row that silently
    displaces another fixture's row cannot pass as an unchanged board.
    """
    rows = []
    for rank, row in enumerate(slate.get("selectedTop39") or [], start=1):
        kept = {"rank": rank}
        kept.update({name: row.get(key) for name, key in _ROW_FIELDS})
        rows.append(kept)
    return {"rows": rows, "boardLines": len(rows),
            "pickCount": len({r["fixtureId"] for r in rows}),
            "coverageLine": coverage_line}


def canonical_json(obj: Any) -> str:
    """The exact text a hash is taken over: sorted keys, no whitespace, UTF-8, no NaN."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False)


def board_hash(projection: dict) -> str:
    return hashlib.sha256(canonical_json(projection).encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()



# ── the pin itself: two independent runs, one hash ───────────────────────────
def _skip_without_inputs(spec: Optional[dict]) -> dict:
    """Every test routes through here, so "no inputs on this machine" is a SKIP.

    A fresh clone has no ``.tmp/`` (not committed) and CI must not go red for that:
    skipping states the reason in the report, failing would claim the engine broke.
    """
    if spec is None:
        pytest.skip(_SKIP_REASON)
    return spec


def pin(workdir: Path, spec: Optional[dict] = None) -> dict:
    """Slice the sidecar, run the engine twice, and return both runs plus the hash.

    The two runs write to SEPARATE out-dirs on purpose: a run seeds
    ``DIR/odds_open_<date>.json`` from ``DIR/method_<date>.json`` (run.py:888-893), so
    two runs sharing a directory are not independent, and the same-date rewrite guard
    (run.py:368-388) would then be part of what is being measured.
    """
    spec = spec if spec is not None else _skip_without_inputs(_discover_inputs())
    slice_path, fixtures = _write_slice(spec, workdir / "slice")
    runs = [_run_once(spec, slice_path, workdir / f"run_{tag}") for tag in ("a", "b")]
    projection = board_projection(runs[0]["slate"], runs[0]["coverageLine"])
    method = (runs[0]["slate"].get("engineMeta") or {}).get("method") or {}
    if not method.get("METHOD_VERSION"):
        raise RuntimeError("slate.engineMeta.method.METHOD_VERSION is absent — the pin "
                           "cannot state which method it pinned")
    return {"spec": spec, "slicePath": slice_path, "fixtures": fixtures, "runs": runs,
            "projection": projection, "hash": board_hash(projection),
            "methodVersion": method["METHOD_VERSION"],
            "fullSlateIdentical": runs[0]["slateText"] == runs[1]["slateText"],
            "fullSlateSha256": hashlib.sha256(
                runs[0]["slateText"].encode("utf-8")).hexdigest()}


def _first_difference(a: Any, b: Any, path: str = "$") -> Optional[str]:
    """Name the first place two decoded JSON values part company (for failure text)."""
    if type(a) is not type(b):
        return f"{path}: {type(a).__name__} != {type(b).__name__}"
    if isinstance(a, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                return f"{path}.{key}: present on one side only"
            diff = _first_difference(a[key], b[key], f"{path}.{key}")
            if diff:
                return diff
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path}: {len(a)} items != {len(b)} items"
        for i, (x, y) in enumerate(zip(a, b)):
            diff = _first_difference(x, y, f"{path}[{i}]")
            if diff:
                return diff
        return None
    return None if a == b else f"{path}: {a!r} != {b!r}"


def _intel_paths(value: Any, path: str = "$") -> list[str]:
    """Every path in a decoded slate whose key OR string value contains ``intel``."""
    hits: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if "intel" in str(key).lower():
                hits.append(f"{path}.{key} (key)")
            hits.extend(_intel_paths(item, f"{path}.{key}"))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            hits.extend(_intel_paths(item, f"{path}[{i}]"))
    elif isinstance(value, str) and "intel" in value.lower():
        hits.append(f"{path} (value)")
    return hits


@pytest.fixture(scope="module")
def pinned(tmp_path_factory) -> dict:
    """The two pinned runs, computed once for the whole module (they cost ~10 s)."""
    return pin(tmp_path_factory.mktemp("phase0"))


# ── the tests ────────────────────────────────────────────────────────────────
def test_no_usable_inputs_doc_skips_instead_of_failing(tmp_path, monkeypatch):
    """The skip guard has to work on a machine with no ``.tmp/`` at all.

    Both shapes of "nothing usable" are covered: no inputs doc, and an inputs doc
    whose ``sidecarPath`` has been swept away (the engine would exit 2 on it —
    run.py:502-511 — so it must be treated as unusable, not as a failure).
    """
    monkeypatch.setattr(sys.modules[__name__], "INPUTS_DIR", tmp_path / "absent")
    assert _discover_inputs() is None
    with pytest.raises(pytest.skip.Exception):
        _skip_without_inputs(_discover_inputs())

    (tmp_path / "inputs_2026-10-25.json").write_text(json.dumps({
        "contractVersion": contract.contract_version(), "date": "2026-10-25",
        "nowUtc": "2026-10-25T08:20:54.300Z",
        "sidecarPath": str(tmp_path / "swept_away.json")}), encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "INPUTS_DIR", tmp_path)
    assert _discover_inputs() is None


def test_intel_absent_slate_is_identical_across_two_runs(pinned):
    """The licence: with no ``intel`` key anywhere, two runs decide the same slate.

    Uses the projection (see ``_ROW_FIELDS``/``_DROP_GROUPS``) for the recorded,
    portable claim, and then asserts the STRONGER thing as well — the two runs' full
    serialized slates are byte-identical, which is what plan §7 Phase 0 asks for and
    what ``run.py:28-30`` promises (no wall clock is read anywhere in the engine).
    """
    run_a, run_b = pinned["runs"]
    proj_a = board_projection(run_a["slate"], run_a["coverageLine"])
    proj_b = board_projection(run_b["slate"], run_b["coverageLine"])
    assert proj_a["boardLines"] > 0, (
        "the pinned slice produced an EMPTY board, so this hash would pin nothing and "
        f"read vacuously green (fixtures {pinned['fixtures']}); fix _slice_ids instead "
        "of accepting it")
    assert canonical_json(proj_a) == canonical_json(proj_b), (
        "two runs of the same slice disagree on the board; first difference: "
        f"{_first_difference(proj_a, proj_b)}")
    assert board_hash(proj_a) == board_hash(proj_b)
    assert board_hash(proj_a) == pinned["hash"]
    assert run_a["slateText"] == run_b["slateText"], (
        "the whole slate is not byte-identical across two runs; first difference: "
        f"{_first_difference(run_a['slate'], run_b['slate'])}")


def test_slate_carries_no_intel_text(pinned):
    """``"intel"`` must appear ZERO times: the engine does not read the field yet.

    Phase 0 writes no ``intel`` code, so any occurrence means the field is already
    reaching the slate by some other route — and then Phase 1's "reads it and does
    nothing" would be built on a false premise (plan §2.1, §7 Phase 1). This is
    deliberately NOT weakened to a key lookup: a substring test also catches a block
    smuggled in under some other name (``newsIntel``, a report string).
    """
    slate = pinned["runs"][0]["slate"]
    text = canonical_json(slate)
    assert "intel" not in text, (
        f"'intel' occurs {text.count('intel')} time(s) in the serialized slate, at: "
        f"{_intel_paths(slate)[:10]}")


def test_a_sidecar_that_carries_intel_adds_nothing_to_the_record(monkeypatch):
    """The licence, tested against a sidecar that DOES carry a block.

    ``test_slate_carries_no_intel_text`` passes only because today's sidecar has no
    ``intel`` key at all — it cannot catch a block the intake has already written. The
    record build is where a block would enter the engine, and with the master flag down
    it must not ride the record: the raw block is third-party (and partly LLM-authored)
    text, and anything on the record lands in the delivered ``method_<date>.json`` —
    unvalidated, and enough to make a same-date rerun archive the previous artifact as
    ``supersedes``.
    """
    from tools.oracle_engine import directive_select as D

    block = {"version": 1, "status": "complete", "alignment": {"ou_o25": {"support": 70.0}}}
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": False, "gate": "off", "rank": "off"})
    assert D._intel_record_block(block, None) is None
    monkeypatch.setattr(D, "_intel_cfg", lambda: {"enabled": True, "gate": "off", "rank": "off"})
    assert D._intel_record_block(block, None) == block


def test_board_matches_recorded_phase0_snapshot(pinned):
    """Today's board equals the snapshot ``record()`` wrote — a cross-check, not a lock.

    Honest about what this enforces: it skips whenever the artifact was taken on
    different bytes or a different clock (``sidecarSha256``/``nowUtc`` disagree), and
    ``.tmp/fixtures/sportybet_today.json`` is REFRESHED BY THE DAILY SCRAPE, so in
    practice this comparison runs only on the day it was recorded (measured
    2026-10-26: recorded sha ``4d8e0e8d…``, live sha ``353d526a…``, same path and
    clock → SKIP). It is still worth keeping — it is the one check that compares two
    *different* runs of the record path against a stored board — but the guards that
    hold on every clone and every day are
    ``test_intel_absent_slate_is_identical_across_two_runs`` (determinism) and
    ``test_a_sidecar_that_carries_intel_adds_nothing_to_the_record`` (no block rides
    the record). Making THIS one permanent needs the 3-fixture slice frozen into
    ``tools/oracle_engine/fixtures/`` (the slice is computable from the sidecar with no
    clock: see ``_slice_ids``) — named as a follow-up in
    docs/evidence/fixture_intel/PHASE_STATUS.md rather than claimed here.
    """
    if not EVIDENCE_PATH.is_file():
        pytest.skip(f"no recorded snapshot at {EVIDENCE_PATH.relative_to(ROOT)} yet: "
                    "record it with `python -m tools.oracle_engine."
                    "test_intel_absent_is_noop --record`")
    snapshot = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    if (snapshot.get("sidecarSha256") != file_sha256(pinned["spec"]["sidecar"])
            or snapshot.get("nowUtc") != pinned["spec"]["nowUtc"]):
        pytest.skip("the recorded snapshot was taken on a different sidecar/clock than "
                    f"this machine's inputs doc ({pinned['spec']['path'].name})")
    recorded = (snapshot.get("projectionDoc") or {}).get("projection")
    if not isinstance(recorded, dict):
        pytest.fail(f"{EVIDENCE_PATH.relative_to(ROOT)} carries no "
                    "projectionDoc.projection — the snapshot cannot be reproduced")
    live = pinned["projection"]
    assert canonical_json(live) == canonical_json(recorded), (
        "the board moved since Phase 0 was pinned; first difference: "
        f"{_first_difference(live, recorded)}. If the change is deliberate, re-pin with "
        "`python -m tools.oracle_engine.test_intel_absent_is_noop --record`")
    assert board_hash(live) == snapshot.get("boardHash")


# ── recording the evidence artifact (real numbers only) ──────────────────────
def record(workdir: Path, out_path: Path = EVIDENCE_PATH) -> dict:
    """Run the pin and write ``docs/evidence/fixture_intel/phase0.json``.

    Every number in the file comes from :func:`pin` — two real engine runs of the real
    sidecar — so nothing here can drift from the code. Refuses to write if the two runs
    disagree: a snapshot of a non-deterministic board would be evidence of nothing.
    """
    spec = _discover_inputs()
    if spec is None:
        raise RuntimeError(_SKIP_REASON)
    result = pin(workdir, spec=spec)
    run_a, run_b = result["runs"]
    if board_hash(board_projection(run_b["slate"], run_b["coverageLine"])) != result["hash"]:
        raise RuntimeError("the two runs disagree on the board — refusing to record a "
                           "snapshot of a non-deterministic run")
    proj = result["projection"]
    doc = {
        "date": spec["date"],
        "inputsPath": str(spec["path"]),
        "inputsFellBackToNewerDoc": spec["fallback"],
        "sidecarPath": str(spec["sidecar"]),
        "sidecarSha256": file_sha256(spec["sidecar"]),
        "sliceFile": "sidecar_slice.json (written into a temp dir by this module)",
        "sliceSha256": file_sha256(result["slicePath"]),
        "nowUtc": spec["nowUtc"],
        "methodVersion": result["methodVersion"],
        "fixtures": result["fixtures"],
        "boardLines": proj["boardLines"],
        "pickCount": proj["pickCount"],
        "coverageLine": proj["coverageLine"],
        "boardHash": result["hash"],
        "fullSlateIdentical": result["fullSlateIdentical"],
        "fullSlateSha256": result["fullSlateSha256"],
        "engineSettings": {"analyst": "off", "workers": 1, "profile": "normative",
                           "underAudit": False, "memoClearedBetweenRuns": True,
                           "runs": 2, "independentOutDirs": True},
        "projectionDoc": {
            "hash": "sha256 of UTF-8 bytes of json.dumps(projection, sort_keys=True, "
                    "ensure_ascii=False, separators=(',',':'), allow_nan=False)",
            "sliceRule": f"{SLICE_N} fixtures from the sidecar above, marketCount "
                         "descending then eventId ascending (see _slice_ids for why not "
                         "the alphabetically first three)",
            "keptRowFields": {"rank": "1-based index in slate.selectedTop39",
                              **{name: key for name, key in _ROW_FIELDS}},
            "keptSlateFields": ["rows (the board, in order)", "boardLines",
                                "pickCount (distinct fixtures picked)", "coverageLine"],
            "droppedByName": [{"group": group,
                               "fields": [{"field": field, "why": why}
                                          for field, why in fields]}
                              for group, fields in _DROP_GROUPS],
            "projection": proj,
        },
        "generatedBy": "tools/oracle_engine/test_intel_absent_is_noop.py "
                       "record() — no value in this file is hand-typed",
        "command": "python -m tools.oracle_engine.test_intel_absent_is_noop --record",
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    return doc


def _main(argv: Optional[list[str]] = None) -> int:
    """CLI: ``--record`` re-pins the artifact. (A CLI module may print.)"""
    ap = argparse.ArgumentParser(
        description="Phase 0 pin for Fixture Intelligence: run the engine twice on a "
                    "3-fixture slice and record/compare the board hash.")
    ap.add_argument("--record", action="store_true",
                    help="write the evidence artifact (default: print this help)")
    ap.add_argument("--out", default=str(EVIDENCE_PATH), help="artifact path")
    args = ap.parse_args(argv)
    if not args.record:
        ap.print_help()
        return 2
    import tempfile
    with tempfile.TemporaryDirectory(prefix="phase0_") as tmp:
        doc = record(Path(tmp), Path(args.out))
    print(f"wrote {args.out}")
    print(f"boardHash {doc['boardHash']}")
    print(f"boardLines {doc['boardLines']} pickCount {doc['pickCount']} "
          f"method {doc['methodVersion']} fullSlateIdentical {doc['fullSlateIdentical']}")
    print(doc["coverageLine"])
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())

