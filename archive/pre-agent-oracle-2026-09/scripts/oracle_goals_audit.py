"""Audit: which granular blocks were used, which were not, and why."""
import io, json, os, sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

F = r"C:\Users\HP PC\Documents\ORACLE\oracle_fixtures_2026_09_22.json"
fx = json.load(io.open(F, encoding="utf-8"))

ODDS = {"1x2": "USED - de-vigged into a supremacy split for the home/away share",
        "ou15": "USED - ladder fit + EV price",
        "ou25": "USED - ladder fit + EV price",
        "ou35": "USED - ladder fit",
        "tt_home_05": "NOT USED  <-- market's own home-team scoring line, now added",
        "tt_away_05": "NOT USED  <-- market's own away-team scoring line, now added",
        "btts": "NOT USED  <-- only the BTTS *rate* was used, not the price. now added",
        "dc": "not used - redundant with 1X2, no goals information",
        "dnb": "not used - redundant with 1X2",
        "ah": "null in all 143 fixtures - nothing to use",
        "half": "NOT USED  <-- first-half totals. now documented as a cross-check",
        "combo": "not used - multi-leg combos, no extra goals information",
        "allMarkets": "PART USED - only the Over/Under family; corners, GG/NG, team totals ignored"}

STATS = {
 "form": "EXTRACTED, NOT MODELLED - last-5 W/D/L string adds no goals information on its own",
 "h2h": "USED - lambda factor (last 5, winsorised) + pooled history pool",
 "overunder": "USED - signals only, gated on a sample of n>=3",
 "congestion": "USED - rest days, short rest -3%",
 "possessionValue": "USED - shots on target, tempo factor",
 "recentCorners": "NOT USED  <-- pressure proxy, now added",
 "recentCornersAgainst": "NOT USED  <-- pressure proxy, now added",
 "recentGoals": "USED - team rate source",
 "recentMatchDetails": "USED - primary venue-split rate source",
 "scoringConceding": "USED - team rate source + BTTS/FTS/clean-sheet rates",
 "disciplinary": "NOT USED - card counts do not map to goals; no red-card minute feed",
 "squadAverages": "NOT USED - age, height, weight carry no goals signal",
 "venue": "NOT USED - name, city, capacity; no weather or pitch feed in payload",
 "teamProfiles": "PART USED - women's-team detection from names; jerseys, manager, stadium ignored",
 "xg": "null in 132 of 143 fixtures - nothing to use",
 "availability": "null in 141 of 143 fixtures - nothing to use",
 "lineup": "NOT USED - present in 19 fixtures only, no key-player mapping available",
 "standings": "USED - season rates + dead-rubber and relegation detection",
 "commentary": "NOT USED  <-- streak intel, now reviewed as corroboration",
 "goals": "USED - team rate fallback",
 "topGoals": "present in 1 fixture only",
 "topAssists": "present in 1 fixture only",
}

cnt = Counter()
for f in fx:
    for k, v in (f["odds"] or {}).items():
        if v not in (None, [], {}):
            cnt["odds." + k] += 1
    for k, v in (f["stats"] or {}).items():
        if v not in (None, [], {}, "None"):
            if isinstance(v, dict) and v.get("home") is None and v.get("away") is None:
                continue
            cnt["stats." + k] += 1

print("=== ODDS BLOCKS ===")
for k, note in ODDS.items():
    print(f"  {('odds.'+k):22s} n={cnt.get('odds.'+k,0):3d}   {note}")
print("\n=== STATS BLOCKS ===")
for k, note in STATS.items():
    print(f"  {('stats.'+k):26s} n={cnt.get('stats.'+k,0):3d}   {note}")

# how much team-total and BTTS price coverage actually exists
n_tt = sum(1 for f in fx if ((f["odds"].get("tt_home_05") or {}).get("over") and
                            (f["odds"].get("tt_away_05") or {}).get("over")))
n_bt = sum(1 for f in fx if (f["odds"].get("btts") or {}).get("yes"))
n_c = sum(1 for f in fx if f["stats"].get("recentCorners"))
n_cm = sum(1 for f in fx if f["stats"].get("commentary"))
n_ht = 0
for f in fx:
    for mk in (f["odds"].get("allMarkets") or []):
        if (mk.get("name") or "").startswith("1st Half - Over/Under") and (mk.get("specifier") or "").startswith("total="):
            n_ht += 1
            break
print(f"\nusable after audit: team-total 0.5 both sides {n_tt}, BTTS price {n_bt}, corners {n_c}, "
      f"commentary {n_cm}, first-half total market {n_ht}")
