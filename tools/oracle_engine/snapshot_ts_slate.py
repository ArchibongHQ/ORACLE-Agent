"""[2026-10-03 P0] Snapshot the golden TS slate's KEY MAP as the committed reference.

Plan §4.6 P0 asks for "TS snapshot of the 10-02 golden slate committed as the
reference". This writes the KEYS, not the 47 MB payload: `rawFixtures` carries
the whole SportyBet catalogue for 224 events and must never enter git. What the
merge needs is which keys exist, which are conditional, and which the consumers
read — so that is what is committed, plus the row-level field set of a real
delivered row.

Run after `pnpm replay:golden`:
    python tools/oracle_engine/snapshot_ts_slate.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REPLAY = ROOT / ".tmp" / "replay" / "2026-10-02" / "board.json"
OUT = ROOT / "docs" / "evidence" / "golden" / "2026-10-02" / "ts_slate_keys.json"

#: Keys the renderer / slips / caption / booking / settlement actually read.
#: A key outside this set and outside the row/evidence set is provenance only.
CONSUMED_BY_DELIVERY = {
    "top39",
    "selectedTop39",
    "strengthIndex",
    "reserves",
    "verdictTable",
    "verdictSummary",
    "sanityGates",
    "noBet",
    "noBetCause",
    "validationChecks",
    "vetoCensus",
    "tailGuardedRows",
    "fixtureReports",
    "gapManifest",
    "boardCounts",
    "fixturesAnalyzed",
    "viableCount",
    "fixtureCount",
    "slipPolicy",
    "webGate",
    "validationHarness",
    "quarantine",
    "kickoffGate",
    "governance",
    "feedHealth",
    "mdScreenCensus",
    "priceIntegrityCensus",
    "divergenceReport",
    "nullMapCensus",
    "candidateCensus",
    "selectionV3Census",
    "boardPolicyCensus",
    "indexSource",
    "rawFixtures",
}


def snapshot(board: dict[str, Any]) -> dict[str, Any]:
    keys = list(board)
    rows = board.get("top39") or []
    row_keys: list[str] = []
    if rows:
        # Union across rows, sorted, so one sparse row cannot hide a field.
        acc: set[str] = set()
        for row in rows:
            acc |= set(row)
        row_keys = sorted(acc)
    return {
        "generatedBy": "python tools/oracle_engine/snapshot_ts_slate.py (after pnpm replay:golden)",
        "date": board.get("date"),
        "nowUtc": "2026-10-02T08:57:00Z",
        "engine": "ts",
        "contractVersion": "1.0.0",
        "note": (
            "Key map of the TS golden slate. NOT the payload: rawFixtures alone is "
            "tens of MB and must never enter git. Use this to answer 'does the Python "
            "slate have to emit this key, and may it be absent?' — the shape rules "
            "live in contract/slate.schema.json, the index in packages/runtime/src/slateKeyMap.ts."
        ),
        "topLevelKeyCount": len(keys),
        "topLevelKeys": keys,
        "consumedByDelivery": sorted(k for k in keys if k in CONSUMED_BY_DELIVERY),
        "rowCount": len(rows),
        "rowKeys": row_keys,
        "boardCounts": board.get("boardCounts"),
        "noBet": board.get("noBet"),
        "noBetCause": board.get("noBetCause"),
    }


def main() -> None:
    if not REPLAY.exists():
        raise SystemExit(f"{REPLAY} missing — run `pnpm replay:golden` first")
    board = json.loads(REPLAY.read_text(encoding="utf-8"))
    doc = snapshot(board)
    # `indent=2` + no trailing newline mismatch: biome owns JSON formatting in
    # this repo (`biome ci .` is the CI gate), so the snapshot is formatted the
    # same way the committed one is rather than fighting it on every regen.
    text = json.dumps(doc, indent=2) + "\n"
    OUT.write_text(text, encoding="utf-8")
    print(f"[snapshot] {OUT} — {doc['topLevelKeyCount']} keys, {doc['rowCount']} rows")


if __name__ == "__main__":
    main()
