"""
fetch_weather.py — Match-day weather features from the Open-Meteo archive API.

No Kaggle, no API key, free. Historical daily weather at the home team's city.
Rain, cold, and wind demonstrably reduce goals and favour defences — directly
affects H/D/A probability calibration.

API: https://archive-api.open-meteo.com/v1/archive
  daily=temperature_2m_mean,precipitation_sum,wind_speed_10m_max&timezone=GMT
  Returns °C / mm / km/h already — no unit conversion needed.

Coordinates are city-level (weather is regional, not stadium-specific). The home
team name is normalised to a city via TEAM_CITY; NaN for any team not in the map
(XGBoost handles NaN). Covers ORACLE's top-5 + English league teams, plus the
other European top-flight priority leagues (Eredivisie, Primeira Liga, Belgian
Pro League, Scottish Premiership, Eliteserien, Swiss Super League, Danish
Superliga) — Phase I coverage extension, 2026-08-03.

Responses cached by (lat, lon, date) to .tmp/weather/cache/{lat}_{lon}_{date}.json
so re-runs hit disk, not the network.

Output: .tmp/weather/weather_features.csv
  date, home, league, temp_c, precip_mm, wind_kph, is_adverse

GBM features wired via load_weather() + build_features() in gbm_residual.py:
  tempC, precipMm, windKph, isAdverse

Usage:
    python tools/fetch_weather.py --backfill-dir .tmp/backfill
    python tools/fetch_weather.py --backfill-dir .tmp/backfill --dry-run
    python tools/fetch_weather.py --backfill-dir .tmp/backfill --seasons 2425 2324
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / ".tmp" / "weather"
CACHE_DIR = OUT_DIR / "cache"

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

# Adverse-weather thresholds (precip in mm, wind in km/h).
ADVERSE_PRECIP_MM = 5.0
ADVERSE_WIND_KPH = 50.0

# Home-team name (football-data.co.uk style) → (city_lat, city_lon).
# City-level coordinates — weather is regional. Covers the leagues ORACLE
# backfills (E0/E1/SP1/D1/I1/F1 + common N1/P1/B1/SC0 sides).
TEAM_CITY: dict[str, tuple[float, float]] = {
    # ── England (E0/E1) ──
    "arsenal": (51.51, -0.11), "chelsea": (51.48, -0.19), "tottenham": (51.60, -0.07),
    "west ham": (51.54, 0.02), "crystal palace": (51.40, -0.09), "fulham": (51.47, -0.22),
    "brentford": (51.49, -0.29), "qpr": (51.51, -0.23), "millwall": (51.49, -0.05),
    "charlton": (51.49, 0.04), "watford": (51.65, -0.40), "luton": (51.88, -0.43),
    "man united": (53.46, -2.29), "man city": (53.48, -2.20),
    "liverpool": (53.43, -2.96), "everton": (53.44, -2.97),
    "newcastle": (54.98, -1.62), "sunderland": (54.91, -1.39), "middlesbrough": (54.58, -1.22),
    "leeds": (53.78, -1.57), "sheffield united": (53.37, -1.47), "sheffield weds": (53.41, -1.50),
    "aston villa": (52.51, -1.89), "birmingham": (52.48, -1.87), "wolves": (52.59, -2.13),
    "west brom": (52.51, -1.96), "coventry": (52.45, -1.50), "leicester": (52.62, -1.14),
    "nott'm forest": (52.94, -1.13), "derby": (52.92, -1.45), "stoke": (53.01, -2.18),
    "southampton": (50.91, -1.39), "bournemouth": (50.74, -1.84), "brighton": (50.86, -0.08),
    "portsmouth": (50.80, -1.06), "norwich": (52.62, 1.31), "ipswich": (52.06, 1.15),
    "burnley": (53.79, -2.23), "blackburn": (53.73, -2.49), "preston": (53.77, -2.69),
    "hull": (53.75, -0.37), "bristol city": (51.44, -2.62), "cardiff": (51.47, -3.20),
    "swansea": (51.64, -3.93), "reading": (51.42, -0.98), "blackpool": (53.80, -3.05),
    "rotherham": (53.43, -1.36), "barnsley": (53.55, -1.47), "huddersfield": (53.65, -1.77),
    "wigan": (53.55, -2.65), "plymouth": (50.39, -4.15),
    # ── Spain (SP1) ──
    "real madrid": (40.45, -3.69), "ath madrid": (40.44, -3.60), "atletico madrid": (40.44, -3.60),
    "barcelona": (41.38, 2.12), "espanol": (41.35, 2.10), "espanyol": (41.35, 2.10),
    "sevilla": (37.38, -5.97), "betis": (37.36, -5.98), "valencia": (39.47, -0.36),
    "villarreal": (39.94, -0.10), "ath bilbao": (43.26, -2.95), "athletic club": (43.26, -2.95),
    "sociedad": (43.30, -1.97), "real sociedad": (43.30, -1.97), "celta": (42.21, -8.74),
    "getafe": (40.32, -3.71), "osasuna": (42.80, -1.61), "girona": (41.96, 2.83),
    "vallecano": (40.39, -3.66), "rayo vallecano": (40.39, -3.66), "mallorca": (39.59, 2.65),
    "alaves": (42.84, -2.69), "las palmas": (28.10, -15.46), "granada": (37.15, -3.60),
    "cadiz": (36.50, -6.27), "valladolid": (41.64, -4.76), "leganes": (40.34, -3.76),
    # ── Germany (D1) ──
    "bayern munich": (48.22, 11.62), "dortmund": (51.49, 7.45), "leverkusen": (51.04, 7.00),
    "leipzig": (51.34, 12.35), "rb leipzig": (51.34, 12.35), "ein frankfurt": (50.07, 8.65),
    "wolfsburg": (52.43, 10.80), "freiburg": (47.99, 7.83), "hoffenheim": (49.24, 8.89),
    "stuttgart": (48.79, 9.23), "union berlin": (52.46, 13.57), "werder bremen": (53.07, 8.84),
    "augsburg": (48.32, 10.89), "mainz": (50.01, 8.22), "m'gladbach": (51.17, 6.39),
    "bochum": (51.49, 7.24), "heidenheim": (48.68, 10.14), "st pauli": (53.55, 9.97),
    "koln": (50.93, 6.87), "fc koln": (50.93, 6.87), "darmstadt": (49.86, 8.65),
    "hamburg": (53.59, 10.02), "hertha": (52.51, 13.24), "schalke 04": (51.55, 7.07),
    # ── Italy (I1) ──
    "juventus": (45.11, 7.64), "inter": (45.48, 9.12), "milan": (45.48, 9.12),
    "napoli": (40.83, 14.19), "roma": (41.93, 12.45), "lazio": (41.93, 12.45),
    "atalanta": (45.71, 9.68), "fiorentina": (43.78, 11.28), "bologna": (44.49, 11.31),
    "torino": (45.04, 7.65), "genoa": (44.42, 8.95), "sampdoria": (44.42, 8.95),
    "udinese": (46.08, 13.20), "sassuolo": (44.62, 10.78), "verona": (45.44, 10.97),
    "cagliari": (39.20, 9.14), "lecce": (40.36, 18.21), "empoli": (43.72, 10.95),
    "monza": (45.58, 9.31), "parma": (44.79, 10.34), "como": (45.81, 9.08),
    "salernitana": (40.65, 14.84), "frosinone": (41.63, 13.32), "venezia": (45.44, 12.36),
    # ── France (F1) ──
    "paris sg": (48.84, 2.25), "marseille": (43.27, 5.40), "lyon": (45.77, 4.98),
    "monaco": (43.73, 7.42), "lille": (50.61, 3.13), "rennes": (48.11, -1.71),
    "nice": (43.70, 7.27), "lens": (50.43, 2.81), "nantes": (47.26, -1.52),
    "strasbourg": (48.56, 7.75), "montpellier": (43.62, 3.81), "reims": (49.25, 4.02),
    "toulouse": (43.58, 1.43), "brest": (48.40, -4.46), "nimes": (43.81, 4.34),
    "lorient": (47.75, -3.37), "clermont": (45.78, 3.08), "metz": (49.11, 6.16),
    "auxerre": (47.78, 3.59), "angers": (47.46, -0.53), "le havre": (49.49, 0.17),
    "st etienne": (45.46, 4.39), "bordeaux": (44.83, -0.56),
    # ── Netherlands (Eredivisie) ──
    "ajax": (52.31, 4.94), "psv": (51.44, 5.47), "feyenoord": (51.92, 4.52),
    "az alkmaar": (52.61, 4.74), "twente": (52.24, 6.84), "utrecht": (52.08, 5.14),
    "vitesse": (51.99, 5.89), "heerenveen": (52.96, 5.94), "groningen": (53.20, 6.57),
    "fortuna sittard": (51.00, 5.87), "sparta rotterdam": (51.92, 4.43),
    "go ahead eagles": (52.26, 6.20), "nec": (51.84, 5.87), "pec zwolle": (52.52, 6.09),
    "rkc waalwijk": (51.68, 5.07), "excelsior": (51.92, 4.48), "volendam": (52.49, 5.07),
    "almere city": (52.35, 5.22), "heerlen": (50.88, 5.98), "waalwijk": (51.68, 5.07),
    # ── Portugal (Primeira Liga) ──
    "benfica": (38.75, -9.18), "porto": (41.16, -8.58), "sporting lisbon": (38.76, -9.16),
    "sporting cp": (38.76, -9.16), "braga": (41.55, -8.43), "guimaraes": (41.45, -8.30),
    "vitoria guimaraes": (41.45, -8.30), "boavista": (41.16, -8.58), "rio ave": (41.30, -8.75),
    "famalicao": (41.41, -8.52), "gil vicente": (40.66, -8.63), "estoril": (38.71, -9.40),
    "maritimo": (32.65, -16.91), "nacional": (32.65, -16.91), "santa clara": (37.70, -25.67),
    "portimonense": (37.14, -8.54), "chaves": (41.74, -7.47), "arouca": (40.93, -8.25),
    "moreirense": (41.38, -8.17), "farense": (37.02, -7.93), "estrela": (38.71, -9.16),
    "casa pia": (38.75, -9.16), "vizela": (41.38, -8.30), "tondela": (40.52, -8.08),
    # ── Belgium (Belgian Pro League) ──
    "anderlecht": (50.84, 4.30), "club brugge": (51.21, 3.22), "genk": (50.98, 5.50),
    "standard liege": (50.61, 5.57), "gent": (51.04, 3.72), "antwerp": (51.22, 4.40),
    "charleroi": (50.41, 4.44), "mechelen": (51.03, 4.48), "cercle brugge": (51.21, 3.22),
    "oh leuven": (50.88, 4.70), "sint-truiden": (50.82, 5.19), "kortrijk": (50.82, 3.27),
    "eupen": (50.63, 6.03), "zulte waregem": (50.89, 3.44), "kv mechelen": (51.03, 4.48),
    "union sg": (50.84, 4.30), "royal antwerp": (51.22, 4.40), "beerschot": (51.22, 4.40),
    "westerlo": (51.09, 4.92), "dender": (50.87, 4.10), "rode": (50.84, 4.30),
    # ── Scotland (Scottish Premiership) ──
    "celtic": (55.85, -4.21), "rangers": (55.85, -4.31), "aberdeen": (57.16, -2.10),
    "hearts": (55.94, -3.22), "hibs": (55.96, -3.17), "hibernian": (55.96, -3.17),
    "dundee united": (56.46, -2.97), "dundee": (56.46, -2.97), "st mirren": (55.85, -4.76),
    "motherwell": (55.78, -3.98), "kilmarnock": (55.61, -4.51), "ross county": (57.60, -4.43),
    "st johnstone": (56.40, -3.44), "livingston": (55.90, -3.52), "dunfermline": (56.07, -3.45),
    "raith rovers": (56.11, -3.16), "partick thistle": (55.88, -4.27), "airdrie": (55.87, -3.98),
    # ── Norway (Eliteserien) ──
    "bodo/glimt": (67.28, 14.40), "bodo glimt": (67.28, 14.40), "molde": (62.74, 7.16),
    "rosenborg": (63.41, 10.40), "brann": (60.36, 5.35), "viking": (58.97, 5.73),
    "lillestrom": (59.97, 11.05), "vaalerenga": (59.91, 10.75), "valerenga": (59.91, 10.75),
    "stromsgodset": (59.71, 10.20), "odd": (59.13, 9.65), "sarpsborg 08": (59.28, 11.11),
    "hamkam": (60.79, 11.08), "tromso": (69.65, 18.96), "sandefjord": (59.13, 10.22),
    "kristiansund": (63.11, 7.73), "aalesund": (62.47, 6.15), "haukar": (64.01, -21.97),
    "jerv": (58.30, 8.52), "fredrikstad": (59.22, 10.93), "kfum": (59.91, 10.75),
    # ── Switzerland (Swiss Super League) ──
    "young boys": (46.96, 7.46), "basel": (47.54, 7.62), "zurich": (47.38, 8.54),
    "servette": (46.20, 6.13), "luzern": (47.05, 8.31), "st gallen": (47.42, 9.37),
    "lausanne": (46.52, 6.63), "sion": (46.23, 7.36), "lugano": (46.00, 8.95),
    "grasshopper": (47.38, 8.54), "thun": (46.76, 7.63), "winterthur": (47.50, 8.72),
    "yverdon": (46.78, 6.64), "stade lausanne": (46.52, 6.63), "fc zurich": (47.38, 8.54),
    # ── Denmark (Danish Superliga) ──
    "fc copenhagen": (55.70, 12.57), "copenhagen": (55.70, 12.57), "brondby": (55.65, 12.42),
    "midtjylland": (56.15, 8.99), "aab": (57.05, 9.92), "aalborg": (57.05, 9.92),
    "randers": (56.46, 10.04), "silkeborg": (56.17, 9.55), "nordsjaelland": (55.93, 12.30),
    "viborg": (56.45, 9.40), "sonderjyske": (54.91, 9.78), "lyngby": (55.77, 12.50),
    "vejle": (55.71, 9.53), "horsens": (55.86, 9.85), "esbjerg": (55.47, 8.45),
    "ob": (55.40, 10.39), "odense": (55.40, 10.39), "aarhus": (56.15, 10.20),
    "agf": (56.15, 10.20), "fc midtjylland": (56.15, 8.99), "hvidovre": (55.66, 12.47),
}

# Shared team-name normalisation (audit M2-1). The old local _normalise kept
# apostrophes; the shared one strips them and applies the alias map, so the
# TEAM_CITY keys are canonicalised once at import to keep lookups consistent.
try:
    from lib.team_names import normalise_team as _normalise
except ImportError:  # repo root on sys.path instead of tools/
    from tools.lib.team_names import normalise_team as _normalise

TEAM_CITY = {_normalise(k): v for k, v in TEAM_CITY.items()}


def _find_col(cols: list[str], candidates: list[str]) -> str | None:
    lower = {c.lower(): c for c in cols}
    for c in candidates:
        if c.lower() in lower:
            return lower[c.lower()]
    return None


def collect_matches(backfill_dir: Path, seasons: list[str] | None) -> list[dict]:
    """
    Read backfill CSVs → list of {date, home, league} for matches whose home team
    is in TEAM_CITY. football-data.co.uk dates are DD/MM/YYYY or DD/MM/YY.
    """
    matches: list[dict] = []
    seen: set[tuple] = set()
    files = sorted(backfill_dir.glob("*.csv"))
    for fp in files:
        # filename: {season}_{div}.csv e.g. 2425_E0.csv
        stem = fp.stem
        parts = stem.split("_")
        season = parts[0] if parts else ""
        if seasons and season not in seasons:
            continue
        try:
            with open(fp, newline="", encoding="utf-8-sig") as fh:
                reader = csv.DictReader(fh)
                cols = reader.fieldnames or []
                date_col = _find_col(cols, ["Date"])
                home_col = _find_col(cols, ["HomeTeam", "Home"])
                div_col = _find_col(cols, ["Div"])
                if not (date_col and home_col):
                    continue
                for raw in reader:
                    home_raw = (raw.get(home_col) or "").strip()
                    norm = _normalise(home_raw)
                    if norm not in TEAM_CITY:
                        continue
                    date_iso = _to_iso(raw.get(date_col, ""))
                    if not date_iso:
                        continue
                    league = (raw.get(div_col) or "").strip() if div_col else ""
                    key = (date_iso, norm)
                    if key in seen:
                        continue
                    seen.add(key)
                    matches.append({"date": date_iso, "home": norm, "league": league})
        except Exception as exc:
            print(f"[weather] skip {fp.name}: {exc}")
    print(f"[weather] {len(matches)} unique (date, home) matches with known coordinates")
    return matches


def _to_iso(date_raw: str) -> str:
    """DD/MM/YYYY or DD/MM/YY → YYYY-MM-DD. Empty on failure."""
    date_raw = date_raw.strip()
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4})$", date_raw)
    if not m:
        return ""
    d, mo, y = m.group(1), m.group(2), m.group(3)
    if len(y) == 2:
        y = ("20" if int(y) < 70 else "19") + y
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def fetch_weather(lat: float, lon: float, date_iso: str, throttle: float) -> dict | None:
    """
    Fetch daily weather for one (lat, lon, date). Disk-cached. Returns
    {temp_c, precip_mm, wind_kph} or None on failure/no-data.
    """
    cache_path = CACHE_DIR / f"{lat:.2f}_{lon:.2f}_{date_iso}.json"
    if cache_path.exists():
        try:
            with open(cache_path, encoding="utf-8") as fh:
                cached = json.load(fh)
            if cached.get("_miss"):
                return None
            return cached
        except Exception:
            pass

    url = (
        f"{ARCHIVE_URL}?latitude={lat:.2f}&longitude={lon:.2f}"
        f"&start_date={date_iso}&end_date={date_iso}"
        f"&daily=temperature_2m_mean,precipitation_sum,wind_speed_10m_max&timezone=GMT"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "oracle-agent/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as exc:
        print(f"[weather] fetch failed {lat:.2f},{lon:.2f} {date_iso}: {exc}")
        return None
    finally:
        if throttle > 0:
            time.sleep(throttle)

    daily = payload.get("daily") or {}
    temps = daily.get("temperature_2m_mean") or []
    precs = daily.get("precipitation_sum") or []
    winds = daily.get("wind_speed_10m_max") or []
    if not temps or temps[0] is None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as fh:
            json.dump({"_miss": True}, fh)
        return None

    result = {
        "temp_c": float(temps[0]),
        "precip_mm": float(precs[0]) if precs and precs[0] is not None else 0.0,
        "wind_kph": float(winds[0]) if winds and winds[0] is not None else 0.0,
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh)
    return result


FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_DATE_ISO_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")


def fetch_forecast(lat: float, lon: float, date_iso: str, throttle: float = 0.2) -> dict | None:
    """PR-25: live match-day counterpart to fetch_weather() above — same
    CACHE_DIR but a distinct "fc_"-prefixed cache key (forecast-tier and
    archive-tier entries are intentionally cached separately, since a date
    that later falls into the archive API's range should still get one
    fresh archive-tier fetch rather than silently reusing a forecast-tier
    value), same response shape ({temp_c, precip_mm, wind_kph}), but hits
    Open-Meteo's FORECAST endpoint instead of ARCHIVE. The archive API only
    serves PAST dates (this script's original backfill use case); today's/
    near-future kickoffs need the forecast API's 16-day window instead.
    Returns None on any failure/no-data/date-out-of-range/malformed-date —
    the caller degrades to "no weather for this fixture", never fatal."""
    if not _DATE_ISO_RE.match(date_iso):
        return None
    cache_path = CACHE_DIR / f"fc_{lat:.2f}_{lon:.2f}_{date_iso}.json"
    if cache_path.exists():
        try:
            with open(cache_path, encoding="utf-8") as fh:
                cached = json.load(fh)
            if cached.get("_miss"):
                return None
            return cached
        except Exception:
            pass

    url = (
        f"{FORECAST_URL}?latitude={lat:.2f}&longitude={lon:.2f}"
        f"&start_date={date_iso}&end_date={date_iso}"
        f"&daily=temperature_2m_mean,precipitation_sum,wind_speed_10m_max&timezone=GMT"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "oracle-agent/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as exc:
        print(f"[weather] forecast fetch failed {lat:.2f},{lon:.2f} {date_iso}: {exc}")
        return None
    finally:
        if throttle > 0:
            time.sleep(throttle)

    daily = payload.get("daily") or {}
    temps = daily.get("temperature_2m_mean") or []
    precs = daily.get("precipitation_sum") or []
    winds = daily.get("wind_speed_10m_max") or []
    if not temps or temps[0] is None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as fh:
            json.dump({"_miss": True}, fh)
        return None

    result = {
        "temp_c": float(temps[0]),
        "precip_mm": float(precs[0]) if precs and precs[0] is not None else 0.0,
        "wind_kph": float(winds[0]) if winds and winds[0] is not None else 0.0,
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh)
    return result


def city_for_team(team_normalised: str) -> tuple[float, float] | None:
    """PR-25: TEAM_CITY lookup for a name ALREADY run through the shared
    normalise() — exposed so scrape_fixtures.py's live-weather block can
    resolve coordinates without re-importing/duplicating TEAM_CITY."""
    return TEAM_CITY.get(team_normalised)


def write_output(rows: list[dict], out_path: Path, dry_run: bool) -> None:
    if dry_run:
        print(f"[weather] [dry-run] would write {len(rows)} rows")
        if rows:
            print(f"  sample: {rows[0]}")
        return
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=["date", "home", "league", "temp_c", "precip_mm", "wind_kph", "is_adverse"]
        )
        writer.writeheader()
        writer.writerows(rows)
    print(f"[weather] Wrote {len(rows)} rows -> {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Match-day weather features from Open-Meteo")
    parser.add_argument("--backfill-dir", default=".tmp/backfill",
                        help="Dir with football-data.co.uk backfill CSVs (default: .tmp/backfill)")
    parser.add_argument("--out-dir", default=str(OUT_DIR), help="Output directory (default: .tmp/weather)")
    parser.add_argument("--seasons", nargs="*", help="Only these season codes e.g. 2425 2324")
    parser.add_argument("--throttle", type=float, default=0.2,
                        help="Seconds to sleep between live API calls (default 0.2; 0 to disable)")
    parser.add_argument("--limit", type=int, default=0,
                        help="Cap number of matches processed (0 = all; useful for smoke tests)")
    parser.add_argument("--dry-run", action="store_true", help="List matches; no fetch, no write")
    args = parser.parse_args()

    backfill_dir = Path(args.backfill_dir)
    if not backfill_dir.exists():
        print(f"[weather] ERROR: backfill dir not found: {backfill_dir}")
        print("  Run tools/backfill_oracle.py first.")
        sys.exit(1)

    matches = collect_matches(backfill_dir, args.seasons)
    if args.limit > 0:
        matches = matches[: args.limit]

    if args.dry_run:
        write_output([], Path(args.out_dir) / "weather_features.csv", dry_run=True)
        print(f"[weather] [dry-run] {len(matches)} matches would be fetched "
              f"({len(TEAM_CITY)} teams in coordinate map)")
        if matches:
            print(f"  sample match: {matches[0]}")
        return

    rows: list[dict] = []
    hits = 0
    for i, m in enumerate(matches):
        lat, lon = TEAM_CITY[m["home"]]
        wx = fetch_weather(lat, lon, m["date"], args.throttle)
        if wx is None:
            continue
        hits += 1
        is_adverse = 1 if (wx["precip_mm"] > ADVERSE_PRECIP_MM or wx["wind_kph"] > ADVERSE_WIND_KPH) else 0
        rows.append({
            "date": m["date"],
            "home": m["home"],
            "league": m["league"],
            "temp_c": f"{wx['temp_c']:.1f}",
            "precip_mm": f"{wx['precip_mm']:.2f}",
            "wind_kph": f"{wx['wind_kph']:.1f}",
            "is_adverse": is_adverse,
        })
        if (i + 1) % 500 == 0:
            print(f"[weather] {i + 1}/{len(matches)} processed ({hits} resolved)")

    write_output(rows, Path(args.out_dir) / "weather_features.csv", dry_run=False)
    print(f"[weather] Done. {hits}/{len(matches)} matches resolved. "
          f"Next: python tools/gbm_residual.py --dry-run to verify tempC/precipMm/windKph/isAdverse cols")


if __name__ == "__main__":
    main()
