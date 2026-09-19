#!/usr/bin/env python3
"""End-to-end proof that the tier repairs work through the REAL pipeline.

Run: python tools/verify_tier_repair_20260919.py

Non-destructive: redirects FIXTURE_CACHE / SPORTYBET_SIDECAR to a temp dir
BEFORE calling run_acquisition, so today's live .tmp/fixtures state (already
built and reported) is never touched. Answers three questions with evidence:

  1. Do the repaired tiers actually contribute rows to the merged cache?
  2. Does the retention bound shrink the append-only cache?
  3. Is a complete SportyBet sidecar still written (events + coverage)?

Uses --no-playwright: the browserless path is the one that must work when
Chromium is unavailable (the 2026-09-04 outage class), and it keeps this check
fast enough to run on demand.
"""
import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scrape_fixtures as sf

DATE = "2026-09-19"
TARGETS = ["Trabzonspor v Galatasaray"]


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="oracle-tier-verify-"))
    sf.FIXTURE_CACHE = tmp / "today.txt"
    sf.SPORTYBET_SIDECAR = tmp / "sportybet_today.json"
    # Seed a stale row so the retention bound has something provable to drop.
    sf.FIXTURE_CACHE.write_text(
        "Old Team vs Older Team, Serie C, Promotion Playoffs, 2026-06-07T16:00:00Z\n",
        encoding="utf-8",
    )

    buf = io.StringIO()
    with redirect_stdout(buf):
        merged, events = sf.run_acquisition(
            DATE, quiet=False, no_playwright=True, dry_run=False
        )
    log = buf.getvalue()

    print(f"temp fixtures dir: {tmp}")
    print(f"redirected cache written: {sf.FIXTURE_CACHE.exists()}")
    print(f"merged lines: {len(merged)}")

    # 1. Tiers contributed?
    tiers = [l for l in log.splitlines() if l.startswith("[scrape] ") and "fixtures (" in l]
    print(f"tier summary: {tiers[0] if tiers else 'MISSING'}")

    # 2. Retention dropped the seeded stale row?
    cache_lines = sf.FIXTURE_CACHE.read_text(encoding="utf-8").splitlines()
    stale_present = any("2026-06-07" in l for l in cache_lines)
    print(f"seeded 2026-06-07 row pruned: {not stale_present}")

    # 3. Sidecar written with coverage?
    sidecar_ok = sf.SPORTYBET_SIDECAR.exists()
    payload = json.loads(sf.SPORTYBET_SIDECAR.read_text(encoding="utf-8")) if sidecar_ok else {}
    cov = payload.get("coverage") or {}
    print(f"sidecar events: {len(payload.get('events') or [])}")
    print(f"coverage: apiTotalNum={cov.get('apiTotalNum')} "
          f"coveragePct={cov.get('coveragePct')} "
          f"enriched={cov.get('enriched')}/{cov.get('eventsForDate')} "
          f"enrichedPct={cov.get('enrichedPct')}")

    # Which of the originally-reported missing fixtures are now in the cache?
    cache_text = "\n".join(cache_lines)
    print("spot-check from the reported missing list:")
    for name in TARGETS:
        home = name.split(" v ")[0]
        print(f"   {name}: in cache = {home.lower() in cache_text.lower()}")

    print(f"\nfull log tail:\n" + "\n".join(log.strip().splitlines()[-12:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
