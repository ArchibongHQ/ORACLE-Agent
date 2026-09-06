#!/usr/bin/env python3
"""reconcile_sources.py — P5 Fabric B: per-field truth + DQS.

Merges the day's source payloads into one reconciled CDM snapshot using
tools/source_registry.json priority (BTB: primary wins when present) and the
computeDqs weight model (packages/engine/src/cdm/canonicalFields.ts — the
authoritative TS implementation; this mirrors it exactly for the Python
pipeline: weight required=2/optional=1; credit Verified=1, Conflicting=0.5,
Missing=0; dqs = sum(w*credit)/sum(w); zero fields -> neutral 0.85).

Inputs (all optional; whatever exists is used):
  .tmp/fixtures/sportybet_{date}.json      — source "sidecar" (scraper card)
  .tmp/fabric/cdm_snapshot_{date}.json     — source "cdm" (llm_fallback gapfill)
  .tmp/feeds/oracle-fixtures.json          — source "feed" (P3 JSON Feed)

Output: .tmp/fabric/reconciled_{date}.json
  { date, reconciledAtUtc, dqs: {...}, fields: [ReconciledField...],
    verificationLog: [VerificationLogEntry...] }

Usage:
  python tools/reconcile_sources.py --date 2026-09-04
  python tools/reconcile_sources.py --fixture-index 0   # reconcile one event
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(ROOT, ".tmp")
REGISTRY_PATH = os.path.join(ROOT, "tools", "source_registry.json")

# Canonical fields the reconciler evaluates per fixture (subset with real
# source coverage — the full 100+ appendix lives in canonicalFields.ts).
# NOTE: fixtureId/season/timezone etc. are DERIVED keys, not raw source
# payload fields — they stay in the canonical appendix but are never
# reconciled against raw payloads (would always report Missing).
PER_FIXTURE_FIELDS = [
    "eventId", "league", "leagueId", "home", "away",
    "kickoff_utc", "marketCount",
    "odds.home", "odds.draw", "odds.away",
]


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_registry() -> dict:
    with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_sources(date: str) -> dict:
    """Returns {source_name: [per-fixture dicts]} (sidecar/ feed) + cdm blob."""
    out: dict = {"sidecar": [], "feed": [], "cdm": {}}
    p = os.path.join(TMP, "fixtures", f"sportybet_{date}.json")
    if not os.path.exists(p):
        p = os.path.join(TMP, "fixtures", "sportybet_today.json")
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                out["sidecar"] = json.load(f).get("events") or []
        except (OSError, ValueError):
            pass
    fp = os.path.join(TMP, "feeds", "oracle-fixtures.json")
    if os.path.exists(fp):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                items = (json.load(f).get("items")) or []
            out["feed"] = [it.get("_oracle") for it in items
                           if isinstance(it.get("_oracle"), dict)]
        except (OSError, ValueError):
            pass
    cp = os.path.join(TMP, "fabric", f"cdm_snapshot_{date}.json")
    if os.path.exists(cp):
        try:
            with open(cp, "r", encoding="utf-8") as f:
                out["cdm"] = json.load(f)
        except (OSError, ValueError):
            pass
    return out


def _flat_odds(ev: dict) -> dict:
    odds = ev.get("odds") if isinstance(ev.get("odds"), dict) else {}
    flat = {}
    for k in ("home", "draw", "away"):
        if isinstance(odds.get(k), (int, float)) and odds[k] > 0:
            flat[f"odds.{k}"] = odds[k]
    return flat


def _field_value(source: str, ev: dict, field: str):
    """Extract a canonical field's raw value from one source's event dict."""
    if source == "cdm":
        return ev.get(field)
    if field in ("odds.home", "odds.draw", "odds.away"):
        return _flat_odds(ev).get(field)
    return ev.get(field)


REQUIRED_FIELDS = {"eventId", "league", "home", "away",
                   "kickoff_utc", "marketCount"}

# Registry source names -> loaded tiers (load_sources keys). Registry sources
# without a tier (e.g. understat when the CDM snapshot is absent) are skipped.
SOURCE_TIER_ALIASES = {
    "sportybet:factsCenter": "sidecar",
    "sportybet:pcUpcomingEvents": "sidecar",
    "gismo:stats.fn.sportradar.com": "sidecar",
    "gismo:stats_match_lineup": "sidecar",
    "gismo:stats_season_topassists": "sidecar",
    "gismo:stats_team_info": "sidecar",
    "gismo:injuries": "sidecar",
    "sharps": "cdm",
    "football-data": "cdm",
    "understat": "cdm",
    "fbref": "cdm",
    "gismo:proxy": "cdm",
    "api-football": "cdm",
    "transfermarkt": "sidecar",
    "open-meteo": "sidecar",
    "rss": "sidecar",
    "google-ai": "sidecar",
    "espn": "feed",
    "feed": "feed",
    "sidecar": "sidecar",
}



def compute_dqs(fields: list[dict]) -> dict:
    """Python mirror of canonicalFields.ts computeDqs (same weights)."""
    if not fields:
        return {"dqs": 0.85, "verified": 0, "conflicting": 0, "missing": 0,
                "total": 0, "neutral": True}
    w_sum = 0.0
    credit = 0.0
    counts = {"Verified": 0, "Conflicting": 0, "Missing": 0}
    for f in fields:
        w = 2 if f["required"] else 1
        w_sum += w
        counts[f["status"]] += 1
        if f["status"] == "Verified":
            credit += w
        elif f["status"] == "Conflicting":
            credit += w * 0.5
    dqs = min(1.0, max(0.0, credit / w_sum))
    return {"dqs": round(dqs, 4), "verified": counts["Verified"],
            "conflicting": counts["Conflicting"], "missing": counts["Missing"],
            "total": len(fields), "neutral": False}


def reconcile_fixture(sources: dict, registry: dict, fixture_idx: int) -> dict:
    """One fixture: candidates in registry priority order -> ReconciledField."""
    fields: list[dict] = []
    log: list[dict] = []
    ts = now_utc()
    for field in PER_FIXTURE_FIELDS:
        reg = registry["fields"].get(field) or {}
        priority = reg.get("priority") or ["sidecar"]
        required = field in REQUIRED_FIELDS
        # registry priority -> loaded tiers (BTB order), deduped; the loaded
        # tiers always trail as fallbacks so a stale registry entry can't
        # silently hide real data.
        tiers: list[str] = []
        for src in priority:
            tier = SOURCE_TIER_ALIASES.get(src, src)
            if tier in sources and tier not in tiers:
                tiers.append(tier)
        for tier in ("sidecar", "feed"):
            if tier not in tiers:
                tiers.append(tier)
        candidates = []
        for tier in tiers:
            evs = sources.get(tier) or []
            if not isinstance(evs, list):
                continue  # cdm is a global blob, not per-fixture rows
            ev = evs[fixture_idx] if fixture_idx < len(evs) else None
            if ev is None:
                continue
            val = _field_value(tier, ev, field)
            if val is not None and val != "":
                candidates.append({"source": tier, "retrievedUtc": ts, "value": val})
        if not candidates:
            status, winner = "Missing", None
        elif len(candidates) >= 2 and json.dumps(candidates[0]["value"]) != json.dumps(candidates[1]["value"]):
            status, winner = "Conflicting", candidates[0]
        else:
            status, winner = "Verified", candidates[0]
        fields.append({
            "field": field,
            "value": winner["value"] if winner else None,
            "source": winner["source"] if winner else None,
            "retrievedUtc": winner["retrievedUtc"] if winner else None,
            "status": status,
            "required": required,
        })
        log.append({
            "field": field,
            "source": (winner["source"] if winner else
                       (priority[0] if candidates == [] else "multiple")),
            "retrievedUtc": ts,
            "status": status,
            "note": f"priority={priority}",
        })
    return {"fields": fields, "verificationLog": log, "dqs": compute_dqs(fields)}


def main() -> None:
    ap = argparse.ArgumentParser(description="P5 per-field source reconciliation")
    ap.add_argument("--date", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    ap.add_argument("--fixture-index", type=int, default=0)
    ap.add_argument("--max-fixtures", type=int, default=0,
                    help="0 = all fixtures (per-fixture reconciled blocks)")
    args = ap.parse_args()

    registry = load_registry()
    sources = load_sources(args.date)
    n_fixtures = max(len(sources["sidecar"]), len(sources["feed"]))
    if n_fixtures == 0:
        print(json.dumps({"date": args.date, "error": "no source payloads found",
                          "dqs": compute_dqs([])}, indent=2))
        sys.exit(2)

    limit = n_fixtures if args.max_fixtures <= 0 else min(args.max_fixtures, n_fixtures)
    per_fixture = []
    all_fields: list[dict] = []
    for i in range(limit):
        r = reconcile_fixture(sources, registry, i)
        per_fixture.append({"fixtureIndex": i, **{k: r[k] for k in ("fields", "verificationLog", "dqs")}})
        all_fields.extend(r["fields"])

    out = {
        "date": args.date,
        "reconciledAtUtc": now_utc(),
        "registryVersion": registry["_meta"]["version"],
        "fixturesReconciled": len(per_fixture),
        "dqs": compute_dqs(all_fields),
        "perFixture": per_fixture,
    }
    os.makedirs(os.path.join(TMP, "fabric"), exist_ok=True)
    out_path = os.path.join(TMP, "fabric", f"reconciled_{args.date}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"[reconcile] {len(per_fixture)} fixtures -> {out_path} "
          f"(DQS {out['dqs']['dqs']}, {out['dqs']['verified']} verified / "
          f"{out['dqs']['conflicting']} conflicting / {out['dqs']['missing']} missing)")


if __name__ == "__main__":
    main()
