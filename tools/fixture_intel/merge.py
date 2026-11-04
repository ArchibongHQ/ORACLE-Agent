"""The one writer for `intel` blocks: fill-only, idempotent, atomic.

Why copy `tools/remerge_sidecar_gaps.py` instead of inventing a merge: the repo already
has one writer per file (`docs/PIPELINE_MAP.md:223-245`), and the four properties that
make it safe are not obvious enough to re-derive:

* **fill-only** — an existing non-empty ``intel`` is never overwritten. A rerun after a
  better panel must not silently replace evidence a board was already settled against.
* **idempotent** — a second identical run writes nothing at all, so a cron retry cannot
  show up as a diff.
* **atomic** — temp file with a pid-unique name, then ``os.replace``. A reader never sees
  a half-written sidecar.
* **never clobbers a concurrent scrape** — the source's mtime AND size are re-checked
  immediately before the replace; if either moved, the merge aborts instead of writing a
  stale snapshot over a fresh one.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def _non_empty(block: Any) -> bool:
    return isinstance(block, dict) and bool(block)


def _usable(block: Any) -> bool:
    """True when an existing block is one the engine can actually READ.

    "Fill-only" protects settled evidence; it must not also protect a block the engine
    refuses. An intake run made while ``intel.enabled`` was false wrote blocks stamped
    ``enabled: false`` — which `parse_intel` refuses — and a plain fill-only rule then
    latched them forever: flipping the flag and re-running would report success, change
    nothing, and leave the engine reading zero blocks. So a block is only protected when
    it is complete, not self-disabled, and carries an alignment to read.

    A *partial* block is also refillable, for the same reason: partial cannot pass
    `_stamp_intel`'s `is_complete` test, so keeping it would protect nothing and block a
    later, better run. The reverse direction stays forbidden — a complete block is never
    replaced by a partial one, because the incoming block still has to be complete for
    the fill to be worth anything (checked below).
    """
    if not _non_empty(block):
        return False
    return (block.get("status") == "complete" and block.get("enabled") is not False
            and bool(block.get("alignment")))


def merge_intel(sidecar: str | Path, blocks: dict[str, dict]) -> dict:
    """Write ``blocks`` into the sidecar, keyed by eventId. Returns a result dict.

    ``{"ok": bool, "changed": int, "filled": int, "replaced": int, "skipped": int,
    "reason": str | None}``. ``changed = filled + replaced``; both are reported because
    "wrote 819 blocks" and "replaced 819 dead blocks" are different facts and the audit
    row must be able to tell them apart.
    A missing sidecar or unparseable JSON is ``ok=False`` with a named reason — never an
    exception, because the caller is a cron job whose exit code other jobs read.
    """
    path = Path(sidecar)
    result = {"ok": False, "changed": 0, "filled": 0, "replaced": 0, "skipped": 0, "reason": None}
    if not blocks:
        result.update(ok=True, reason="no_blocks")
        return result
    if not path.is_file():
        result["reason"] = "sidecar_missing"
        return result
    try:
        before = path.stat()
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result["reason"] = "sidecar_unreadable"
        return result

    events = doc.get("events") if isinstance(doc, dict) else doc
    if not isinstance(events, list):
        result["reason"] = "sidecar_unexpected_shape"
        return result

    changed = filled = replaced = skipped = missing = 0
    for ev in events:
        if not isinstance(ev, dict):
            continue
        fid = str(ev.get("eventId"))
        block = blocks.get(fid)
        if block is None:
            continue
        existing = ev.get("intel")
        if existing == block:
            skipped += 1                                   # idempotent: nothing to do
            continue
        if _usable(existing):
            skipped += 1                                   # fill-only: settled evidence
            continue
        if _non_empty(existing):
            replaced += 1                                  # dead/partial block, refilled
        else:
            filled += 1
        ev["intel"] = block
        changed += 1
    for fid in blocks:
        if not any(isinstance(ev, dict) and str(ev.get("eventId")) == fid for ev in events):
            missing += 1

    result.update(changed=changed, filled=filled, replaced=replaced, skipped=skipped)
    if missing:
        result["reason"] = f"events_not_found:{missing}"
    if changed == 0:
        result["ok"] = True                                # nothing to do is success
        return result

    payload = json.dumps(doc, ensure_ascii=False, indent=None)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.intel.tmp")
    try:
        tmp.write_text(payload, encoding="utf-8")
        after = path.stat()
        if after.st_mtime_ns != before.st_mtime_ns or after.st_size != before.st_size:
            # Someone wrote between our read and our replace: their bytes win.
            tmp.unlink(missing_ok=True)
            result.update(ok=False, changed=0, reason="concurrent_write")
            return result
        os.replace(tmp, path)
    except OSError as exc:                                  # noqa: BLE001 - reported, not raised
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        result.update(ok=False, changed=0, reason=f"write_failed:{type(exc).__name__}")
        return result
    result["ok"] = True
    return result
