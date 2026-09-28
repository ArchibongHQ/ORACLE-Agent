"""The Mispricing Report — E5, a first-class deliverable in its own right.

WHY THIS IS SEPARATE FROM THE PICKS
-----------------------------------
The audit already computes, for every priced market of every fixture, both the
grid-derived probability and the de-vigged market probability. Their difference
was being used ONCE (as a gate input) and then thrown away. That difference is
the most durable asset in the whole pipeline: a pick is a single bet that
resolves in 90 minutes, whereas "this book's 2nd-Half Double Chance is
systematically priced 20-57pp away from a Poisson grid" is a structural claim
about the BOOK that persists across fixtures and days.

WHAT IT PRODUCES
----------------
Per group (market class x league family x selection):
  n                  candidates examined
  meanEdgePp         signed (model - de-vig), pp — the direction of the bias
  meanAbsEdgePp      magnitude, pp
  shareOver10pp      share of candidates beyond the blind-spot bar
  shareOver15pp      the strong bar
  exploitability     n * mean_abs_edge_pp — a repeated mispricing beats a
                     one-off, and this is what ranks the report

TALLY GUARD — READ THIS BEFORE EXTENDING
----------------------------------------
Divergence is evidence about the BOOK, not about the fixture. It must NEVER
enter TallySide / TALLY_SLOTS and must never be an input to the seat. If it were
allowed into the tally, the engine would start selecting the fixtures whose
prices are most wrong rather than the fixtures whose DATA most agrees — the
opposite of tally supremacy, and exactly the drift the tally law prevents. It is
its own product, with its own ranking key.
"""
from __future__ import annotations

from classify import league_family, market_class

BLIND_SPOT_PP = 10.0         # tag bar
STRONG_BLIND_SPOT_PP = 15.0  # the audit's own "20-57pp" finding sits above this
MIN_N_FOR_PATTERN = 3        # below this a "pattern" is one fixture's arithmetic
MIN_BLIND_SHARE = 0.50       # at least half the group's candidates beyond the bar


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _summarise(key, bucket, group_kind):
    edges = [c["_edge_pp"] for c in bucket]
    abss = [abs(e) for e in edges]
    n = len(bucket)
    return {
        "group": list(key) if isinstance(key, tuple) else key,
        "groupKind": group_kind,
        "n": n,
        "meanEdgePp": _mean(edges),
        "meanAbsEdgePp": _mean(abss),
        "shareOver10pp": (sum(1 for a in abss if a > BLIND_SPOT_PP) / n) if n else 0.0,
        "shareOver15pp": (sum(1 for a in abss if a > STRONG_BLIND_SPOT_PP) / n) if n else 0.0,
        "maxAbsEdgePp": max(abss) if abss else None,
        "exploitability": n * (_mean(abss) or 0.0),
    }


def build(candidates: list[dict], meta: dict | None = None) -> dict:
    """Aggregate every priced candidate into the structural inefficiency map.

    `candidates` should be the BROAD set — every priced market of every analyzed
    fixture, not the gated board. Filtering to the picks first would hide the
    very markets the engine declines to ship, which is where the book's
    structural blind spots live.
    """
    rows = [c for c in (candidates or [])
            if c.get("marketFair") is not None and c.get("modelProb") is not None]
    # A row with no de-vigged fair probability (or no model probability) cannot
    # produce an edge. It is COUNTED, never silently dropped — the same field the
    # engine's own report publishes (`candidatesSkippedNoMarketFair` in
    # marketsV3/divergenceReport.ts), so "we examined 107 of 120" is a stated
    # fact on both sides rather than an unexplained gap between two totals.
    skipped = len(candidates or []) - len(rows)
    groups: dict[tuple, list[dict]] = {}
    by_class: dict[str, list[dict]] = {}
    by_league: dict[str, list[dict]] = {}
    for c in rows:
        c["_edge_pp"] = (c.get("modelProb", 0.0) - c.get("marketFair", 0.0)) * 100.0
        cls = market_class(c.get("marketId"), c.get("selection"))
        fam = league_family(c.get("league"))
        groups.setdefault((cls, fam, c.get("family") or c.get("selection")), []).append(c)
        by_class.setdefault(cls, []).append(c)
        by_league.setdefault(fam, []).append(c)

    market_rows = [_summarise(k, v, "market") for k, v in groups.items()]
    market_rows.sort(key=lambda r: -r["exploitability"])

    # A blind spot must be BOTH large and repeated. A single 57pp outlier on one
    # fixture is not a pattern about the book; it is one fixture's arithmetic.
    blind = [r for r in market_rows
             if r["n"] >= MIN_N_FOR_PATTERN
             and r["shareOver10pp"] >= MIN_BLIND_SHARE
             and (r["meanAbsEdgePp"] or 0.0) > BLIND_SPOT_PP]
    strong = [r for r in blind if (r["meanAbsEdgePp"] or 0.0) > STRONG_BLIND_SPOT_PP]

    return {
        "date": (meta or {}).get("date"),
        "generatedAt": (meta or {}).get("generatedAt"),
        "bars": {"blindSpotPp": BLIND_SPOT_PP, "strongPp": STRONG_BLIND_SPOT_PP,
                 "minN": MIN_N_FOR_PATTERN, "minBlindShare": MIN_BLIND_SHARE},
        "candidatesExamined": len(rows),
        "candidatesSkippedNoMarketFair": skipped,
        "marketGroups": len(market_rows),
        "summary": {
            "meanAbsEdgePp": _mean([abs(c["_edge_pp"]) for c in rows]),
            "shareOver10pp": (sum(1 for c in rows if abs(c["_edge_pp"]) > BLIND_SPOT_PP)
                              / len(rows)) if rows else 0.0,
            "shareOver15pp": (sum(1 for c in rows if abs(c["_edge_pp"]) > STRONG_BLIND_SPOT_PP)
                              / len(rows)) if rows else 0.0,
        },
        "blindSpotCount": len(blind),
        "strongBlindSpotCount": len(strong),
        "blindSpots": blind[:60],
        "strongBlindSpots": strong[:30],
        "byMarketClass": sorted((_summarise(k, v, "class") for k, v in by_class.items()),
                                key=lambda r: -r["exploitability"]),
        "byLeagueFamily": sorted((_summarise(k, v, "league") for k, v in by_league.items()),
                                 key=lambda r: -r["exploitability"])[:40],
        "topMarkets": market_rows[:80],
        "note": ("Divergence is evidence about the BOOK, never about the fixture. It does not "
                 "enter the tally and does not select the seat. Groups with n < "
                 f"{MIN_N_FOR_PATTERN} are reported but never tagged a pattern."),
    }
