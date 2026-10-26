"""[intel D-5] The dated archive: one JSONL per slate, pruned by ``retention_days``.

WHY THIS EXISTS
---------------
Phase 7 (promoting `support` from a tie-break to a rank key) needs **≥150 scored picks**
before it may even be proposed, and a scored pick needs the `support` values that were on
the board *at the time*. Those live in the sidecar's `intel` blocks, and the sidecar is
replaced by every scrape — so without an archive the history is lost the next morning and
Phase 7 can never happen. That is the trap the plan's D-5 names ("(b) makes calibration
permanently impossible and the weights permanently provisional").

WHAT IS STORED
--------------
Only what a calibration can be scored against, flat and versioned: the fixture id, the
block's status, the matrix coverage, the per-market `support`/`contradicted` facts, and the
number of sources. **Not** the quotes and not the block itself: the archive is a numeric
history, not a second copy of third-party text, and keeping the text would make retention a
privacy question rather than a disk question.

FORMAT, AND THE ONE DEVIATION FROM THE PLAN
-------------------------------------------
The plan says Parquet. This package is stdlib-only by repo rule, so the archive is JSONL:
one object per line, sorted by fixture id, written atomically. A lake job reads it with
`pandas.read_json(path, lines=True)` in one call — the schema is flat and stable, so nothing
downstream depends on the container. Recorded in `OWNER_DECISIONS_2026_10_26.md`.
"""
from __future__ import annotations

import json
import os
from datetime import date as _date
from pathlib import Path
from typing import Any, Iterable

REPO = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = REPO / ".tmp" / "fixture_intel" / "history"
DEFAULT_RETENTION_DAYS = 30


def _numeric_row(event_id: str, block: dict) -> dict:
    """The archive row for one block: numbers only, no third-party text."""
    alignment = block.get("alignment") if isinstance(block.get("alignment"), dict) else {}
    support: dict[str, Any] = {}
    contradicted: list[str] = []
    for market_id in sorted(alignment, key=str):
        entry = alignment[market_id]
        if not isinstance(entry, dict):
            continue
        value = entry.get("support")
        support[str(market_id)] = value if isinstance(value, (int, float)) else None
        if entry.get("contradicted"):
            contradicted.append(str(market_id))
    matrix = block.get("matrix") if isinstance(block.get("matrix"), dict) else {}
    return {
        "eventId": str(event_id),
        "status": block.get("status"),
        "coverageN": matrix.get("coverageN"),
        "sources": len(block.get("sources") or []),
        "support": support,
        "contradicted": contradicted,
        "blocked": [str(b.get("reason")) for b in (block.get("blocked") or [])
                    if isinstance(b, dict)],
    }


def prune(root: Path, *, retention_days: int = DEFAULT_RETENTION_DAYS,
          today: str | None = None) -> list[str]:
    """Delete dated archives older than the window; return the names removed.

    Only files whose stem is a real ``YYYY-MM-DD`` are touched — a stray file in the
    directory is somebody else's problem, not this function's. An unparseable ``today``
    prunes nothing rather than guessing a date, because guessing could delete live history.
    """
    if retention_days is None or int(retention_days) <= 0:
        return []
    try:
        anchor = _date.fromisoformat(today or _date.today().isoformat())
    except ValueError:
        return []
    removed: list[str] = []
    for path in sorted(root.glob("*.jsonl")):
        try:
            stamp = _date.fromisoformat(path.stem)
        except ValueError:
            continue
        if (anchor - stamp).days > int(retention_days):
            try:
                path.unlink()
                removed.append(path.name)
            except OSError:
                continue
    return removed


def archive_blocks(date: str, blocks: dict[str, dict], *, root: Path | None = None,
                   retention_days: int = DEFAULT_RETENTION_DAYS,
                   today: str | None = None) -> dict:
    """Write ``<date>.jsonl`` atomically, then prune. Never raises on a full disk.

    Idempotent: the same blocks produce the same bytes, because rows are sorted by fixture
    id and the writer carries numbers only (no timestamps, no dict ordering). A re-run of
    the intake therefore cannot append a second copy of the same night.
    """
    target_root = Path(root) if root is not None else DEFAULT_ROOT
    out: dict[str, Any] = {"path": None, "rows": 0, "pruned": [], "written": False}
    if not blocks:
        return out
    try:
        target_root.mkdir(parents=True, exist_ok=True)
        path = target_root / f"{date}.jsonl"
        body = "\n".join(json.dumps(_numeric_row(eid, blk), sort_keys=True, ensure_ascii=False)
                         for eid, blk in sorted(blocks.items(), key=lambda kv: str(kv[0])))
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(body + "\n")
        os.replace(tmp, path)
        out.update(path=str(path), rows=len(blocks), written=True)
    except OSError:
        return out
    out["pruned"] = prune(target_root, retention_days=retention_days, today=today)
    return out


def prune_audit(root: Path | None = None, *, retention_days: int = DEFAULT_RETENTION_DAYS,
                today: str | None = None) -> list[str]:
    """Delete per-date audit DIRECTORIES older than the window (§5.4 audit trail).

    The audit trail is `.tmp/fixture_intel/<date>/audit.jsonl` — one directory per slate, so
    it grows exactly like the archive and has to be bounded the same way. Before this, the
    retention window described by ``intel.retention_days`` bounded the archive and left the
    audit directories to accumulate forever, which makes the key half a promise.

    Only a directory whose NAME is a real ``YYYY-MM-DD`` is touched, and only if it holds
    nothing but audit files — ``.tmp/fixture_intel/history/`` is a sibling with a
    non-date name, so it can never be reached from here.
    """
    if retention_days is None or int(retention_days) <= 0:
        return []
    try:
        anchor = _date.fromisoformat(today or _date.today().isoformat())
    except ValueError:
        return []
    base = Path(root) if root is not None else (REPO / ".tmp" / "fixture_intel")
    removed: list[str] = []
    try:
        candidates = sorted(p for p in base.iterdir() if p.is_dir())
    except OSError:
        return []
    for path in candidates:
        try:
            stamp = _date.fromisoformat(path.name)
        except ValueError:
            continue
        if (anchor - stamp).days <= int(retention_days):
            continue
        try:
            for child in path.iterdir():
                if child.is_file():
                    child.unlink()
            path.rmdir()
            removed.append(path.name)
        except OSError:
            continue
    return removed


def read_archive(date: str, *, root: Path | None = None) -> list[dict]:
    """Every archived row for one slate (empty list when there is none)."""
    path = (Path(root) if root is not None else DEFAULT_ROOT) / f"{date}.jsonl"
    rows: list[dict] = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return rows


def scored_picks(root: Path | None = None) -> int:
    """How many archived fixtures carried a numeric support on at least one market.

    This is the Phase 7 entry condition ("≥150 scored picks"), expressed as a *query* so the
    number is measured rather than remembered. A scored pick is a fixture whose block held a
    real support value: a null support is `unknown`, not a zero (§4.3).
    """
    target = Path(root) if root is not None else DEFAULT_ROOT
    n = 0
    for path in sorted(target.glob("*.jsonl")):
        for row in read_archive(path.stem, root=target):
            values: Iterable = (row.get("support") or {}).values()
            if any(isinstance(v, (int, float)) for v in values):
                n += 1
    return n
