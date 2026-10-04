"""[2026-10-02 - ORACLE overhaul P0/G1] Golden sidecar loader for the Python engine.

The live sidecar (`.tmp/fixtures/sportybet_today.json`) is overwritten every
morning, so there was no way to prove a Python-engine change improved anything.
This module loads the FROZEN 2026-10-02 sidecar
(`docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.trimmed.json.gz`)
- the exact 224-event capture the shipped Top-39 report was built from - so
`oracle_indep_run --sidecar <path> --now <iso>` replays deterministically.

Mirrors `packages/runtime/src/goldenReplay.ts` (same constants, same clock);
the two must agree or the TS/Python parity test (plan P4/T1) is meaningless.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
_GOLDEN_ROOT = ROOT / "docs" / "evidence" / "golden"

#: Golden-day registry. Mirrors `GOLDEN_DAYS` in packages/runtime/src/goldenReplay.ts
#: (same dates, same sidecar files, same clocks). 10-02 keeps its as-shipped capture
#: here (the TS side replays the `.reparsed` sibling).
#:   * 10-03: scraped 18:16:56Z; clock is 4s later, before the first replayed
#:     kickoff (18:00Z kickoffs are already past, La Roche / Le Puy are 18:45Z).
#:   * 10-04: scraped 09:05:07Z; clock is 1s later; 552 of 565 events still upcoming.
GOLDEN_DAYS: dict[str, dict[str, Any]] = {
    "2026-10-02": {
        "sidecar": _GOLDEN_ROOT / "2026-10-02" / "sportybet_sidecar_2026-10-02.trimmed.json.gz",
        "nowUtc": "2026-10-02T08:57:00Z",
    },
    "2026-10-03": {
        "sidecar": _GOLDEN_ROOT / "2026-10-03" / "sportybet_sidecar_2026-10-03.trimmed.json.gz",
        "nowUtc": "2026-10-03T18:17:00Z",
    },
    "2026-10-04": {
        "sidecar": _GOLDEN_ROOT / "2026-10-04" / "sportybet_sidecar_2026-10-04.trimmed.json.gz",
        "nowUtc": "2026-10-04T09:05:08Z",
    },
}

GOLDEN_DIR = _GOLDEN_ROOT / "2026-10-02"
GOLDEN_SIDECAR_PATH = GOLDEN_DAYS["2026-10-02"]["sidecar"]
GOLDEN_DATE = "2026-10-02"
#: Frozen replay clock - the report shipped at 09:35 local (08:35 UTC).
GOLDEN_NOW_UTC = GOLDEN_DAYS["2026-10-02"]["nowUtc"]


def load_golden(path: str | Path | None = None) -> dict[str, Any]:
    """Read the gzipped golden sidecar into the live sidecar's JSON shape."""
    p = Path(path) if path is not None else GOLDEN_SIDECAR_PATH
    with gzip.open(p, "rt", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data.get("events"), list):
        raise ValueError(f"[golden] {p} has no events list")
    return data


def load_golden_events(path: str | Path | None = None) -> list[dict[str, Any]]:
    """Just the event records, in sidecar order."""
    return load_golden(path)["events"]
