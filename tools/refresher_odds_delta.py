#!/usr/bin/env python3
"""refresher_odds_delta.py — P6 Mission 1 fresh-odds re-verification + delta.

Re-pulls current 1X2/goals odds for the NEXT card's picks, drops dead-EV
selections, flags moved-odds (drift), and emits a Telegram-style delta.

Data:
  .tmp/top39_final_{date}.json        — the delivered card's selections
  sportybet sidecar (same date)       — the "old" odds baseline
  fresh factsCenter event fetch       — the "new" odds (via fetch_sportybet_api)

Output (stdout, JSON): a summary + a short Telegram-ready `delta` block.

Usage:
  python tools/refresher_odds_delta.py --date 2026-09-05
  python tools/refresher_odds_delta.py --date 2026-09-05 --threshold 0.05
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dns_bootstrap  # heals the local-resolver outage class (2026-09-04)
import fetch_sportybet_api as fsa

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(ROOT, ".tmp")


def _load_top39_picks(date: str) -> list[dict]:
    """absoluteSelection slots from the delivered report's fixtureReports.
    home/away are derived from the `fixture` display string ('Lyon v AJ
    Auxerre') so the fresh-listing matcher can re-find the event."""
    p = os.path.join(TMP, f"top39_final_{date}.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            blob = json.load(f)
    except (OSError, ValueError):
        return []
    picks = []
    for fr in blob.get("fixtureReports") or []:
        ab = fr.get("absoluteSelection") or {}
        if not isinstance(ab, dict):
            continue
        fixture = fr.get("fixture") or fr.get("key") or ""
        home = away = ""
        if " v " in fixture:
            home, away = fixture.split(" v ", 1)
        else:
            parts = fixture.split("-", 1)
            if len(parts) == 2:
                home, away = parts
        for name in ("bestBet", "bestAlternative", "bestAsianHandicap",
                     "bestAsianTotal", "bestGem", "avoid"):
            slot = ab.get(name)
            if isinstance(slot, dict) and slot.get("market"):
                picks.append({
                    "fixtureKey": fr.get("key") or "",
                    "home": (home or "").strip(),
                    "away": (away or "").strip(),
                    "slot": name,
                    "market": slot["market"],
                    "side": str(slot.get("side") or ""),
                    "odds": slot.get("odds"),
                    "ev": slot.get("ev"),
                })
    return picks


def _event_for(events, home: str, away: str):
    ph, pa = home.strip().lower(), away.strip().lower()
    for e in events:
        if (e.get("home", "").strip().lower() == ph and
                e.get("away", "").strip().lower() == pa):
            return e
    for e in events:
        eh = (e.get("home", "") or "").strip().lower()
        ea = (e.get("away", "") or "").strip().lower()
        if (ph in eh or eh in ph) and (pa in ea or ea in pa):
            return e
    return None


def _fresh_all_markets_for(event_id: str) -> list[dict]:
    """Fresh factsCenter/event allMarkets for one eventId (bounded, cached)."""
    import urllib.parse as _uparse
    import scrape_fixtures as sf
    eid = _uparse.quote(event_id)
    try:
        resp = fsa.api_get_json(sf._SB_EVENT_URL.format(eid=eid), timeout=15)
    except Exception:
        return []
    markets_payload = resp.get("data", resp) if isinstance(resp, dict) else {}
    try:
        am = sf._parse_all_markets(markets_payload)
        return am if isinstance(am, list) else []
    except Exception:
        return []


def _market_query(market: str, side: str):
    """Map an engine market label to SportyBet allMarkets search terms
    (market-substring, outcome-substring). Returns None for unmapped exotic
    markets → those are honestly 'unverified', never mispriced."""
    m = (market or "").strip().lower()
    s = (side or "").strip().lower()
    if m == "btts yes" or m == "btts no":
        return ("both teams to score", "yes" if m.endswith("yes") else "no")
    if m in ("home", "away", "draw"):
        return ("1x2", m)
    if m.startswith("over ") or m.startswith("under "):
        line = m.split()[-1]  # e.g. "2.5"
        return ("over/under", f"{m.split()[0]} {line}")
    if m.startswith("double chance"):
        if "12" in m:
            return ("double chance", "home or away")
        if "1x" in m:
            return ("double chance", "home or draw")
        if "x2" in m:
            return ("double chance", "away or draw")
        return None
    if m.startswith("dnb"):
        return ("draw no bet", "away" if "away" in m else "home")
    if m.startswith("ah "):  # Asian handicap, e.g. "AH Away +0.5"
        # side token ("home"/"away") + line ("+0.5")
        tokens = m.split()
        team = tokens[1] if len(tokens) > 1 and tokens[1] in ("home", "away") else ("away" if "away" in m else "home")
        line = tokens[-1] if len(tokens) > 2 else ""
        return ("asian handicap", f"{team} {line}".strip())
    if m.startswith("team "):  # team total
        tokens = m.split()
        team = tokens[1] if len(tokens) > 1 and tokens[1] in ("home", "away") else "home"
        line = tokens[-1] if len(tokens) > 2 else ""
        return (f"{team} over/under", f"{s} {line}".strip())
    return None


def _resolve_price(all_markets: list[dict], market: str, side: str):
    """Resolve a pick's fresh price via the market-normalization translator.
    Only mapped families resolve; everything else → None (unverified)."""
    q = _market_query(market, side)
    if q is None:
        return None
    m_sub, o_sub = q
    for mk in all_markets:
        name = (mk.get("name") or "").lower()
        # Match against the market NAME only — desc (e.g. "No Draw Both Teams
        # To Score Yes/No") would otherwise pull wrong variant markets.
        if m_sub not in name:
            continue
        for out in mk.get("outcomes") or []:
            od = (out.get("desc") or "").lower()
            if o_sub in od:
                return _to_float(out.get("odds"))
    return None


def _to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


PRIMARY_SLOTS = ("bestBet", "bestAlternative")


def build_delta(date: str, threshold: float = 0.05,
                max_events: int = 40) -> dict:
    """Re-verify the PRIMARY picks (bestBet + bestAlternative) against FRESH
    factsCenter allMarkets. Honest buckets:
      kept       — fresh price found, |drift| < threshold
      moved      — fresh price found, |drift| >= threshold
      changed    — fresh price moved AGAINST (drift <= -threshold) with thin EV
      dropped    — moved against and EV now negative (dead-EV)
      unverified — fresh listing/quote unavailable (NOT evidence of death)

    [2026-09-05 Phase 7] Also surfaces the flexible-bet getOddsKey multiplier
    for the ACTUAL engine pick-count (48h pre-delivery). The flex accumulator
    discounts combined odds by 0.65× for a 40+ leg acca — that is a REAL
    pricing input and must be visible in the message, not hidden."""
    dns_bootstrap.ensure(["www.sportybet.com"])
    events = fsa.fetch_listing(date)
    picks = [p for p in _load_top39_picks(date) if p["slot"] in PRIMARY_SLOTS]

    kept, moved, changed, dropped, unverified = [], [], [], [], []
    cache: dict = {}
    for pick in picks:
        home, away = pick.get("home"), pick.get("away")
        event = _event_for(events, home, away) if home and away else None
        eid = (event or {}).get("eventId")
        if not eid:
            unverified.append({**pick, "reason": "not-in-listing"})
            continue
        if eid not in cache and len(cache) < max_events:
            cache[eid] = _fresh_all_markets_for(eid)
        am = cache.get(eid, [])
        if not am:
            unverified.append({**pick, "reason": "no-fresh-quote"})
            continue
        fresh = _resolve_price(am, pick["market"], pick["side"])
        old = pick.get("odds")
        if fresh is None or old is None:
            unverified.append({**pick, "reason": "market-not-quoted"})
            continue
        drift = fresh - old
        rec = {**pick, "oldOdds": old, "newOdds": fresh, "drift": round(drift, 3)}
        ev = pick.get("ev") or 0.0
        if drift >= threshold:
            moved.append(rec)
        elif drift <= -threshold:
            if isinstance(ev, (int, float)) and ev < 0.03:
                dropped.append(rec)
            else:
                changed.append(rec)
        else:
            kept.append(rec)

    lines = [f"OC RE-FRESH ODDS DELTA {date}",
             f"Kept {len(kept)} · Moved {len(moved)} · Changed {len(changed)} · "
             f"Dropped {len(dropped)} · Unverified {len(unverified)}"]
    for r in dropped[:5]:
        lines.append(f"D DROP {r['slot']} {r.get('fixtureKey', '')[:44]} "
                     f"{r['oldOdds']} -> {r['newOdds']} ({r['market']})")
    for r in moved[:8]:
        lines.append(f"U MOVED {r['slot']} {r.get('fixtureKey', '')[:44]} "
                     f"{r['oldOdds']} -> {r['newOdds']} ({r['market']})")
    for r in changed[:4]:
        lines.append(f"C THIN {r['slot']} {r.get('fixtureKey', '')[:44]} "
                     f"{r['oldOdds']} -> {r['newOdds']} ({r['market']})")
    if unverified:
        lines.append(f"note: {len(unverified)} picks could not be re-quoted "
                     f"this pass (unverified, not dropped)")
    # ── [Phase 7] flexible-bet getOddsKey: the REAL price for the delivered acca
    flex_note = None
    try:
        keys = fsa.fetch_odds_keys(use_cache=True)
        if isinstance(keys, dict) and isinstance(keys.get("oddsKeys"), dict):
            leg_count = max(1, min(len(picks), 60))
            mult = keys["oddsKeys"].get(str(leg_count), keys.get("oddsKey", 1.0))
            flex_note = (f"FLEX: {leg_count}-leg acca flex odds-multiplier x{mult}"
                         f" (baseline flex oddsKey x{keys.get('oddsKey', 1.0)})")
    except Exception:
        flex_note = None
    if flex_note:
        lines.append(flex_note)
    return {"date": date, "checked": len(picks), "kept": len(kept),
            "moved": len(moved), "changed": len(changed),
            "dropped": len(dropped), "unverified": len(unverified),
            "flexKey": flex_note,
            "delta": "\n".join(lines)}


def main() -> None:
    ap = argparse.ArgumentParser(description="P6 fresh-odds re-verification delta")
    ap.add_argument("--date", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    ap.add_argument("--threshold", type=float, default=0.05,
                    help="odds drift threshold (default 0.05)")
    args = ap.parse_args()
    out = build_delta(args.date, args.threshold)
    print(json.dumps(out, indent=2))
    print("\n" + out["delta"])


if __name__ == "__main__":
    main()