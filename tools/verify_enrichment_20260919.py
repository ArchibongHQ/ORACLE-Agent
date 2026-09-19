#!/usr/bin/env python3
"""Live check: do the recovered 2026-09-19 fixtures get granular data + markets?

The operator's report had two halves: fixtures missing from the slate, AND
fixtures present with "no granular data, no markets → no adjudication possible"
(Trabzonspor v Galatasaray). The listing fix answers the first half; this
script answers the second by running the REAL enrichment path
(enrich_sportybet_events: factsCenter/event + gismo) over a small sample of the
newly-recovered fixtures and reporting, per fixture, whether the fields the
adjudicator reads are actually populated:

    odds.1x2 / odds.ou25 / odds.btts / odds.dc   → markets
    stats.form / stats.goals / stats.scoringConceding → granular

Usage: python tools/verify_enrichment_20260919.py [--limit N]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scrape_fixtures as sf  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LIVE = ROOT / ".tmp" / "fixtures" / "_live_http_listing_20260919.json"

# The headline cases from the report — the one explicitly called out as having
# no granular data/markets, plus a spread of the recovered set.
TARGETS = [
    ("Trabzonspor", "Galatasaray"),
    ("River Plate", "Huracan"),
    ("Atletico Mineiro", "Chapecoense"),
    ("Maccabi Netanya", "Maccabi Tel Aviv"),
]

MARKET_KEYS = ["1x2", "ou25", "btts", "dc"]
STAT_KEYS = ["form", "goals", "scoringConceding"]


def describe(rec: dict) -> str:
    odds = rec.get("odds") or {}
    stats = rec.get("stats") or {}
    markets = [k for k in MARKET_KEYS if odds.get(k)]
    granular = [k for k in STAT_KEYS if stats.get(k)]
    return (f"markets {len(markets)}/{len(MARKET_KEYS)} {markets} | "
            f"granular {len(granular)}/{len(STAT_KEYS)} {granular} | "
            f"marketCount {rec.get('marketCount')}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0,
                    help="Cap the sample size (0 = all TARGETS)")
    args = ap.parse_args()

    listing = json.loads(LIVE.read_text(encoding="utf-8"))
    sample = []
    for home, away in (TARGETS[:args.limit] if args.limit else TARGETS):
        hit = next((r for r in listing
                    if home.lower() in r.get("home", "").lower()
                    and away.lower() in r.get("away", "").lower()), None)
        if hit is None:
            print(f"[skip] {home} v {away} — not in the live listing")
            continue
        sample.append(hit)

    print(f"enriching {len(sample)} recovered fixtures via the live path…\n")
    enriched = sf.enrich_sportybet_events([dict(r) for r in sample], date="2026-09-19")

    ok = 0
    for rec in enriched:
        line = describe(rec)
        markets = len([k for k in MARKET_KEYS if (rec.get("odds") or {}).get(k)])
        granular = len([k for k in STAT_KEYS if (rec.get("stats") or {}).get(k)])
        verdict = "ADJUDICABLE" if markets and granular else "INCOMPLETE"
        ok += verdict == "ADJUDICABLE"
        print(f"[{verdict:>11}] {rec.get('home')} v {rec.get('away')}\n"
              f"              {line}")

    print(f"\nadjudicable: {ok}/{len(enriched)}")
    return 0 if enriched and ok == len(enriched) else 1


if __name__ == "__main__":
    sys.exit(main())
