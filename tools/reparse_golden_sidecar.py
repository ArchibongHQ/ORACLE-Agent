#!/usr/bin/env python3
"""[2026-10-02 - ORACLE overhaul] Re-derive the golden sidecar's typed odds.

WHY THIS EXISTS. The frozen capture in `docs/evidence/golden/2026-10-02/` is the
sidecar AS SHIPPED on 2026-10-02 - i.e. the pre-D1 one. Its typed blocks are
therefore still the broken ones: `btts = {yes: null, no: null}`, `dnb.away = null`
on 224/224, `ah = null` on 224/224 (half-time variants had overwritten the
full-time markets). Replaying against it faithfully reproduces a system that no
longer exists, and it hides the whole effect of D1 on the board.

The catalogue inside that capture is intact and authoritative, so re-parsing it
with the COMMITTED parser produces byte-for-byte what a fresh scrape would have
written - deterministically, offline, with no network and no fabrication:

  * `odds.*` re-derived by `scrape_fixtures._parse_odds` from `odds.allMarkets`
  * `stats.goals` merged with the standings-derived tier (D2)

The result is written to a SEPARATE file. The original capture is never modified:
it is the historical record of what shipped, and the acceptance oracle must keep
being able to measure against it.

    python tools/reparse_golden_sidecar.py
    pnpm replay:golden docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from scrape_fixtures import _parse_odds, merge_goals  # noqa: E402

GOLDEN_DIR = ROOT / "docs" / "evidence" / "golden" / "2026-10-02"
SRC = GOLDEN_DIR / "sportybet_sidecar_2026-10-02.trimmed.json.gz"
DST = GOLDEN_DIR / "sportybet_sidecar_2026-10-02.reparsed.json.gz"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", default=str(SRC))
    ap.add_argument("--dst", default=str(DST))
    args = ap.parse_args(argv)

    with gzip.open(args.src, "rt", encoding="utf-8") as fh:
        data = json.load(fh)

    counts = {"dnb": 0, "btts": 0, "ah": 0, "ahLadder": 0, "goals": 0, "events": 0}
    for ev in data.get("events") or []:
        odds = ev.get("odds")
        if not isinstance(odds, dict):
            continue
        markets = odds.get("allMarkets")
        if not isinstance(markets, list) or not markets:
            continue
        counts["events"] += 1
        retyped = _parse_odds({"markets": markets})
        for key in ("1x2", "ou15", "ou25", "ou35", "tt_home_05", "tt_away_05",
                     "btts", "dc", "dnb", "ah", "ahLadder"):
            if retyped.get(key) is not None:
                odds[key] = retyped[key]
        for key in ("dnb", "btts", "ah", "ahLadder"):
            if odds.get(key):
                counts[key] += 1
        stats = ev.get("stats")
        if isinstance(stats, dict):
            merged = merge_goals(stats.get("goals"), stats.get("standings"))
            if merged:
                stats["goals"] = merged
                counts["goals"] += 1

    data["reparsed"] = {
        "note": "typed odds re-derived from this capture's own catalogue by the "
                "committed scraper parser (overhaul D1/D2). The catalogue is "
                "unchanged; only the typed blocks differ from the shipped file.",
        "counts": counts,
    }
    Path(args.dst).parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.dst, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"), ensure_ascii=False)
    size_mb = Path(args.dst).stat().st_size / 1024 / 1024
    print(f"reparsed {counts['events']} events -> {args.dst} ({size_mb:.2f} MB)")
    print(json.dumps(counts, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())