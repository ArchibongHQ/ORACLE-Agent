#!/usr/bin/env python3
"""build_fixture_feed.py — P3 RSS-P4 feed builder (RSS 2.0 + JSON Feed 1.1).

Publishes the daily card as standard feeds so downstream consumers (and the
P4 loadSportyBetIndex feed-preference tier) have a stable, diffable artifact
that survives scrape-path outages:

  .tmp/feeds/oracle-fixtures.rss   + oracle-fixtures.json    (full slate)
  .tmp/feeds/oracle-picks.rss      + oracle-picks.json       (engine picks back-stream)
  .tmp/feeds/oracle-fixtures-delta.rss + .json               (NEW/CHANGED only)

Delta semantics (diff-based): a state file (.tmp/feeds/feed_state_{stream}_{date}.json)
stores the per-item content hash of the previous run. First run → delta == full
feed. Identical re-run → delta files are DELETED (nothing changed). Changed
run → delta carries only new/updated items. Honest: feeds are always written
from real sidecar/top39 data; empty inputs produce empty feeds (never fabricated).

Usage:
  python tools/build_fixture_feed.py                       # today
  python tools/build_fixture_feed.py --date 2026-09-04
  python tools/build_fixture_feed.py --picks-file .tmp/top39_final_2026-09-04.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Optional
from xml.sax.saxutils import escape as _xesc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(ROOT, ".tmp")
FEEDS_DIR = os.path.join(TMP, "feeds")
FEED_URL_BASE = "https://www.sportybet.com/ng/sport/football"


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_sidecar(date_str: str) -> list[dict]:
    """The scraped card for `date` (falls back to the today sidecar)."""
    for name in (f"sportybet_{date_str}.json", "sportybet_today.json"):
        p = os.path.join(TMP, "fixtures", name)
        if not os.path.exists(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if raw.get("date") == date_str:
                return raw.get("events") or []
            # today-file with a stale date is only used for the today request
            if name == "sportybet_today.json":
                return raw.get("events") or []
        except (OSError, ValueError):
            continue
    return []


def load_league_cache() -> dict:
    """[2026-09-05 Phase 7] The leagueId cache written by fetch_sportybet_api
    (popularAndSportList taxonomy, weekly TTL). {} on any failure — the feed
    degrades to the sidecar's own leagueId, never blocks."""
    p = os.path.join(TMP, "feeds", "league_cache.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            blob = json.load(f)
        leagues = blob.get("leagues") if isinstance(blob, dict) else None
        if isinstance(leagues, dict):
            return leagues
    except (OSError, ValueError):
        pass
    return {}


def load_banned_events(date_str: str) -> set:
    """[2026-09-05 Phase 7] The day's banned/events ID set (written by
    fetch_sportybet_api). Empty set on any failure — fail-open by design."""
    p = os.path.join(TMP, f"banned_events_{date_str}.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            blob = json.load(f)
        ids = blob.get("eventIds") if isinstance(blob, dict) else None
        if isinstance(ids, list):
            return {str(x) for x in ids if x}
    except (OSError, ValueError):
        pass
    return set()


def fixture_items(events: list[dict], league_cache: Optional[dict] = None,
                  banned: Optional[set] = None) -> list[dict]:
    """Sidecar events → feed item dicts (id/title/url/summary/extras/hash).
    `extras` carries the machine-readable listing fields as a JSON Feed 1.1
    extension (`_oracle`) so the P4 loadSportyBetIndex feed tier can rebuild
    the slate without re-parsing prose."""
    items: list[dict] = []
    for ev in events:
        home, away = (ev.get("home") or "").strip(), (ev.get("away") or "").strip()
        if not home or not away:
            continue
        eid = ev.get("eventId") or ""
        kickoff = ev.get("kickoff_utc") or ""
        league = ev.get("league") or "Football"
        mc = ev.get("marketCount") or 0
        odds = ev.get("odds") or {}
        odds_txt = ""
        if isinstance(odds, dict) and odds:
            parts = [f"{k}={odds[k]}" for k in ("home", "draw", "away") if odds.get(k)]
            odds_txt = " | odds " + " ".join(parts) if parts else ""
        title = f"{home} vs {away} — {league}"
        summary = (f"Kickoff {kickoff} UTC | markets {mc}{odds_txt}"
                   f" | event {eid}").strip()
        extras = {
            "eventId": eid,
            "home": home,
            "away": away,
            "league": league,
            # [Phase 7] sidecar leagueId first; the popularAndSportList cache
            # fills the gap when the listing event lacks one. Honest "" when
            # neither source knows it.
            "leagueId": ev.get("leagueId") or (league_cache or {}).get(league) or "",
            "kickoff_utc": kickoff,
            "marketCount": mc,
        }
        if banned and eid and eid in banned:
            # [Phase 7] banned/events gate — carried on the item so the feed
            # tier can gate without re-reading the banned artifact.
            extras["banned"] = True
        if isinstance(odds, dict) and odds:
            extras["odds"] = odds
        items.append({
            "id": eid or f"{home}|{away}|{kickoff}",
            "title": title,
            "url": f"{FEED_URL_BASE}" if not eid else
                   f"{FEED_URL_BASE}/{league.replace(' ', '_')}/{home}_vs_{away}/{eid}",
            "summary": summary,
            "date_modified": kickoff or now_utc(),
            "tags": [league],
            "extras": extras,
        })
    return items


def pick_items(top39_path: str) -> list[dict]:
    """top39_final fixtureReports → engine-picks feed items (back-stream)."""
    try:
        with open(top39_path, "r", encoding="utf-8") as f:
            blob = json.load(f)
    except (OSError, ValueError):
        return []
    items: list[dict] = []
    # 2026-11-06: the HFPTS board carries its picks in top39 (fixtureReports has no absoluteSelection any more)
    for pk in blob.get("top39") or []:
        if not isinstance(pk, dict) or not pk.get("market"):
            continue
        home, away = pk.get("home") or "", pk.get("away") or ""
        if not (home or away):
            continue
        odds = pk.get("bookOdds") or 0
        ev_pct = (pk.get("ev") or 0) * 100
        items.append({
            "id": f"pick|{pk.get('eventId') or (home + '|' + away)}|{pk['market']}",
            "title": f"PICK {home} vs {away}: {pk['market']}@{odds:.2f}",
            "url": FEED_URL_BASE,
            "summary": f"{pk['market']} @{odds:.2f} EV{ev_pct:+.1f}% tier={pk.get('tier') or ''}",
            "date_modified": pk.get("kickoffUtc") or blob.get("generatedAt") or now_utc(),
            "tags": ["oracle-pick"],
        })
    if items:
        return items
    for fr in blob.get("fixtureReports") or []:
        ab = fr.get("absoluteSelection") or {}
        if not isinstance(ab, dict):
            continue
        key = fr.get("key") or ""
        m = re.match(r"(.+?)\s*\|\s*(.+?)(?:\s*\|\s*(.*))?$", key)
        home, away = (m.group(1), m.group(2)) if m else ("", "")
        if not home and not away:
            home = fr.get("home") or ""
            away = fr.get("away") or ""
        if not (home or away):
            continue
        label = f"{home} vs {away}".strip(" vs ")
        slots = []
        for name in ("bestBet", "bestAlternative", "bestAsianHandicap",
                     "bestAsianTotal", "bestGem", "avoid"):
            slot = ab.get(name)
            if isinstance(slot, dict) and slot.get("market"):
                ev_pct = (slot.get("ev") or 0) * 100
                slots.append(f"{name}={slot['market']}@{slot.get('odds') or 0:.2f}"
                             f" EV{ev_pct:+.1f}%")
        verdict = ab.get("verdict") or ("NO BET" if not slots else slots[0])
        items.append({
            "id": f"pick|{key or (home + '|' + away)}",
            "title": f"PICK {label}: {verdict if not slots else slots[0]}",
            "url": FEED_URL_BASE,
            "summary": verdict + (" | " + " ".join(slots) if slots else ""),
            "date_modified": blob.get("generatedAt") or now_utc(),
            "tags": ["oracle-pick"],
        })
    return items


def write_rss(path: str, title: str, feed_url: str, items: list[dict]) -> None:
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = title
    ET.SubElement(channel, "link").text = feed_url
    ET.SubElement(channel, "description").text = (
        "ORACLE deterministic engine feed — generated from scraped SportyBet data")
    ET.SubElement(channel, "lastBuildDate").text = now_utc()
    for it in items:
        e = ET.SubElement(channel, "item")
        ET.SubElement(e, "title").text = it["title"]
        ET.SubElement(e, "link").text = it["url"]
        guid = ET.SubElement(e, "guid", {"isPermaLink": "false"})
        guid.text = it["id"]
        ET.SubElement(e, "description").text = it["summary"]
        ET.SubElement(e, "pubDate").text = it["date_modified"]
        for tag in it.get("tags", []):
            ET.SubElement(e, "category").text = tag
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ET.ElementTree(rss).write(path, encoding="utf-8", xml_declaration=True)


def write_jsonfeed(path: str, title: str, feed_url: str, items: list[dict]) -> None:
    feed = {
        "version": "https://jsonfeed.org/version/1.1",
        "title": title,
        "feed_url": feed_url,
        "home_page_url": FEED_URL_BASE,
        "items": [
            {
                "id": it["id"],
                "url": it["url"],
                "title": it["title"],
                "content_text": it["summary"],
                "date_modified": it["date_modified"],
                "tags": it.get("tags", []),
                **({"_oracle": it["extras"]} if it.get("extras") else {}),
            }
            for it in items
        ],
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(feed, f, ensure_ascii=False, indent=2)


def _item_hash(items: list[dict]) -> dict:
    return {it["id"]: hashlib.sha256(
        (it["title"] + "\x1f" + it["summary"]).encode()).hexdigest() for it in items}


def write_delta(stream: str, date_str: str, items: list[dict]) -> dict:
    """Diff-based delta vs the previous run's per-item content hashes."""
    state_path = os.path.join(FEEDS_DIR, f"feed_state_{stream}_{date_str}.json")
    new_hash = _item_hash(items)
    old_hash: dict = {}
    if os.path.exists(state_path):
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                old_hash = json.load(f)
        except (OSError, ValueError):
            old_hash = {}
    delta_items = [it for it in items
                   if new_hash.get(it["id"]) != old_hash.get(it["id"])]
    os.makedirs(FEEDS_DIR, exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(new_hash, f)
    d_rss = os.path.join(FEEDS_DIR, f"oracle-{stream}-delta.rss")
    d_json = os.path.join(FEEDS_DIR, f"oracle-{stream}-delta.json")
    if delta_items:
        write_rss(d_rss, f"ORACLE {stream} delta {date_str}", FEED_URL_BASE, delta_items)
        write_jsonfeed(d_json, f"ORACLE {stream} delta {date_str}", FEED_URL_BASE,
                       delta_items)
    else:
        for p in (d_rss, d_json):
            if os.path.exists(p):
                os.remove(p)  # identical re-run → no delta artifacts
    return {"delta": bool(delta_items), "deltaItems": len(delta_items)}


def main() -> None:
    global FEEDS_DIR
    ap = argparse.ArgumentParser(description="ORACLE fixture + picks feed builder")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (default UTC today)")
    ap.add_argument("--picks-file", default=None,
                    help="top39_final_{date}.json path for the picks back-stream")
    ap.add_argument("--out-dir", default=FEEDS_DIR)
    args = ap.parse_args()
    FEEDS_DIR = args.out_dir
    date_str = args.date or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    events = load_sidecar(date_str)
    fx = fixture_items(events, league_cache=load_league_cache(),
                       banned=load_banned_events(date_str))
    base = os.path.join(FEEDS_DIR, "oracle-fixtures")
    write_rss(base + ".rss", f"ORACLE fixtures {date_str}", FEED_URL_BASE, fx)
    write_jsonfeed(base + ".json", f"ORACLE fixtures {date_str}", FEED_URL_BASE, fx)
    fx_delta = write_delta("fixtures", date_str, fx)

    picks: list[dict] = []
    picks_file = args.picks_file or os.path.join(TMP, f"top39_final_{date_str}.json")
    if os.path.exists(picks_file):
        picks = pick_items(picks_file)
        if not picks:
            print(f"ERROR: {picks_file} exists but yielded 0 pick items (board shape changed?)", file=sys.stderr)
    base = os.path.join(FEEDS_DIR, "oracle-picks")
    write_rss(base + ".rss", f"ORACLE picks {date_str}", FEED_URL_BASE, picks)
    write_jsonfeed(base + ".json", f"ORACLE picks {date_str}", FEED_URL_BASE, picks)
    pk_delta = write_delta("picks", date_str, picks)

    print(json.dumps({
        "date": date_str, "fixtures": len(fx), "picks": len(picks),
        "fixturesDelta": fx_delta, "picksDelta": pk_delta,
        "outDir": FEEDS_DIR,
    }, indent=2))


if __name__ == "__main__":
    main()
