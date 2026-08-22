"""Fetch match-day weather forecasts for today's SportyBet fixtures.

Uses fetch_weather.py's keyless Open-Meteo forecast endpoint (fetch_forecast)
for the subset of today's fixtures whose home team is in TEAM_CITY. Writes a
JSON map keyed by eventId -> {temp_c, precip_mm, wind_kph} so the report
script can inject it into the loaded SportyBetEvent.detail.stats.weather.
"""
from __future__ import annotations
import importlib.util, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

# shared team-name normaliser
spec = importlib.util.spec_from_file_location("tn", ROOT / "tools/lib/team_names.py")
tn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tn)

from fetch_weather import TEAM_CITY, fetch_forecast  # noqa: E402

sidecar = json.load(open(ROOT / ".tmp/fixtures/sportybet_today.json", encoding="utf-8"))
today = sidecar["date"]
events = sidecar["events"]

out: dict[str, dict] = {}
for e in events:
    norm = tn.normalise_team(e["home"])
    if norm not in TEAM_CITY:
        continue
    lat, lon = TEAM_CITY[norm]
    wx = fetch_forecast(lat, lon, today, throttle=0.3)
    if wx:
        key = e.get("eventId") or f"{e['home']}-{e['away']}"
        out[key] = wx
        print(f"WX {e['home']} v {e['away']} ({e['league']}): {wx}")

out_path = ROOT / ".tmp/weather" / f"today_weather_{today}.json"
out_path.parent.mkdir(parents=True, exist_ok=True)
json.dump(out, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print(f"\nWeather fetched for {len(out)}/{len(events)} fixtures -> {out_path}")
