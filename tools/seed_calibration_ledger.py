#!/usr/bin/env python3
"""[2026-08-29 Phase 3] Seed the calibration ledger from the Aug-28 settlement.

Joins the 31 settled picks (owner's post-mortem of oracle-top39-bets-
2026-08-28.html) against the archived slate JSON to produce resolved BetRecords
in .tmp/oracle-store/oracle_v2026_ledger.json — warming the Benter refinement
loop so tools/compute_calibration.py has a real sample to fit.

HONESTY NOTE: model probabilities are the CURRENT engine's re-analysis values
(the archived original report predates the settlement-driven engine overhaul),
tagged epoch="2026-08-28-settlement-seed" so downstream consumers can exclude
them from future segment fits if needed. Outcomes are the owner's verified
settled results — the ground truth this seed exists to supply.

Usage:  python tools/seed_calibration_ledger.py
Idempotent: re-running replaces prior seed records (matched by id prefix).
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
LEDGER = ROOT / ".tmp/oracle-store/oracle_v2026_ledger.json"
SLATE = ROOT / ".tmp/top39_final_2026-08-28.json"

# [owner post-mortem 2026-08-29] The 31 settled picks: (home, away, marketType,
# outcome). marketType uses the engine's own vocabulary.
SETTLEMENT = [
    ("Cobresal", "CD Palestino", "dcx2_and_over25", "loss"),
    ("Independiente Valle Del Cauca", "Itagui Leones FC", "btts_no", "win"),
    ("Independiente Valle Del Cauca", "Itagui Leones FC", "ah_away_plus15", "win"),
    ("Independiente Valle Del Cauca", "Itagui Leones FC", "ah_away_plus1", "push"),
    ("SC FC Voluntari", "ASC Otelul Galati", "dcx2_and_over25", "win"),
    ("Shenzhen Peng City", "Shanghai Port FC", "dcx2_and_over25", "loss"),
    ("Shanghai Shenhua FC", "Shandong Taishan FC", "ah_away_plus1", "win"),
    ("FC CSKA 1948", "PFC Lokomotiv Plovdiv", "btts_yes", "loss"),
    ("AC Horsens", "Viborg FF", "dnb_home", "loss"),
    ("FC Universitatea Cluj", "FC Petrolul Ploiesti", "ah_away_plus05", "win"),
    ("FC Universitatea Cluj", "FC Petrolul Ploiesti", "ah_away_plus15", "win"),
    ("Lille", "PSG", "dc1x_and_over25", "win"),
    ("Lille", "PSG", "over35", "win"),
    ("Alaves", "Villarreal", "dc1x_and_over25", "loss"),
    ("Alaves", "Villarreal", "dnb_home", "win"),
    ("AC Milan", "Venezia FC", "sh_dc_x2", "loss"),
    ("AC Milan", "Venezia FC", "ah_away_plus15", "loss"),
    ("AC Milan", "Venezia FC", "dc_x2", "loss"),
    ("Goias EC GO", "Sao Bernardo FC", "dnb_away", "loss"),
    ("Goias EC GO", "Sao Bernardo FC", "ah_away_plus05", "loss"),
    ("Rio Ave FC", "Sporting CP", "dc_1x", "loss"),
    ("Rio Ave FC", "Sporting CP", "team_home_over15", "loss"),
    ("FC Aarau", "Neuchatel Xamax", "dnb_away", "loss"),
    ("FC Aarau", "Neuchatel Xamax", "ah_away_plus05", "loss"),
    ("SC Kriens", "FC Stade Nyonnais", "ah_away_plus15", "loss"),
    ("SC Kriens", "FC Stade Nyonnais", "sh_dc_x2", "loss"),
    ("FC Groningen", "Fortuna Sittard", "ah_away_plus1", "win"),
    ("FC Groningen", "Fortuna Sittard", "sh_dc_x2", "win"),
    ("FC Groningen", "Fortuna Sittard", "ah_away_plus15", "win"),
    ("Barrow AFC", "Yeovil Town", "dnb_away", "win"),
    ("Montpellier", "US Boulogne", "ah_away_plus05", "win"),
]

FAMILY_OF = {
    "over15": "goals_ou", "over25": "goals_ou", "over35": "goals_ou",
    "under25": "goals_ou",
    "dc_1x": "double_chance", "dc_12": "double_chance", "dc_x2": "double_chance",
    "dnb_home": "dnb", "dnb_away": "dnb",
    "btts_yes": "btts", "btts_no": "btts",
}


def seg_key(league: str, market_type: str) -> str:
    fam = FAMILY_OF.get(market_type, market_type)
    return f"{league}::{fam}"


def main() -> int:
    if not SLATE.exists():
        print(f"archived slate missing: {SLATE}")
        return 1
    slate = json.loads(SLATE.read_text(encoding="utf-8"))
    picks = slate.get("selectedTop39") or slate.get("top39") or []

    # Index archived picks by (home-lower, away-lower, marketType).
    by_key: dict = {}
    for c in picks:
        key = (
            str(c.get("home", "")).lower().strip(),
            str(c.get("away", "")).lower().strip(),
            str(c.get("marketType", "")).lower().strip(),
        )
        by_key[key] = c

    ledger: list = []
    if LEDGER.exists():
        try:
            ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
            if not isinstance(ledger, list):
                ledger = []
        except json.JSONDecodeError:
            ledger = []
    # Drop prior seed rows (idempotent re-seed).
    ledger = [
        r for r in ledger if not str(r.get("id", "")).startswith("seed-2026-08-28::")
    ]

    matched = unmatched = 0
    for i, (home, away, mt, outcome) in enumerate(SETTLEMENT):
        key = (home.lower().strip(), away.lower().strip(), mt.lower().strip())
        pick = by_key.get(key)
        if pick is None:
            unmatched += 1
            continue
        matched += 1
        mp = pick.get("modelProb")
        odds = pick.get("odds") or pick.get("bookOdds")
        league = pick.get("league", "")
        ledger.append(
            {
                "id": f"seed-2026-08-28::{i}",
                "status": "resolved",
                "home": home,
                "away": away,
                "league": league,
                "mp": mp,
                "odds": odds,
                "outcome": outcome,
                "marketType": mt,
                "family": FAMILY_OF.get(mt, mt),
                "segmentKey": seg_key(league, mt),
                "epoch": "2026-08-28-settlement-seed",
                "loggedAt": "2026-08-28",
                "resolvedAt": "2026-08-29",
                "seed": True,
            }
        )

    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(ledger, indent=1), encoding="utf-8")
    print(f"seeded {matched} records ({unmatched} unmatched) -> {LEDGER}")
    if matched == 0:
        print(
            "NOTE: 0 matches — the archived slate was regenerated by the settlement-driven\n"
            "engine overhaul, so the settled pick/markets no longer exist in it. Going\n"
            "FORWARD the ledger populates automatically via apps/worker/src/resolveYesterday.ts\n"
            "(real resolutions appended daily); this seed path works whenever the ORIGINAL\n"
            "pre-settlement top39_final_{date}.json artifact is preserved."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
