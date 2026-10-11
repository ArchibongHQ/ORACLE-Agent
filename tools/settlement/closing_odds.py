"""[2026-10-11 L16] Closing-odds capture for EVERY scored candidate (spec §16.10).

WHAT EXISTED, WHAT THIS ADDS
----------------------------
The worker's `closing-odds-sweep` cron (`apps/worker/src/dailyAcquisition.ts`) already
snapshots a fixed subset of parsed markets (1x2 / ou / btts / dc / dnb / ah / tt_*) once per
fixture at T-25..35 min into `oracle_v2026_closing_odds.json`, and `clv_ledger_<date>.json`
reports CLV for the delivered picks only. That cannot give a closing price for a corner,
half-time, goal-bound or any other candidate the engine scored, which is what the learning
loop needs (CLV for every candidate, not just picks).

This module is called FROM that same sweep (one extra step per tick; no parallel cron). For
each fixture in `method_<date>.json` kicking off within `window_min` minutes it fetches the
live SportyBet event (`factsCenter/event`, the endpoint `tools/scrape_fixtures.py` and the TS
`fetchEventData` use) and appends one row per scored candidate whose `book_as` outcome is still
on the book:

    {date, eventId, type_key, market_name, specifier, selection_desc, odds_closing,
     seen_at, kickoff_utc, minutes_to_ko}

to `.tmp/closing_odds/<date>.jsonl`. Every tick appends; the CLOSING price of a candidate is
the row with the latest `seen_at` that is strictly before kickoff (`latest_closing`).

Missing is not zero: an outcome that is off the book (suspended / withdrawn) writes no row.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.settlement import clv as clvmod  # noqa: E402

DEFAULT_WINDOW_MIN = 20.0
DEFAULT_OUT_DIR = ROOT / ".tmp" / "closing_odds"
_EVENT_URL = "https://www.sportybet.com/api/ng/factsCenter/event?eventId={eid}&productId=3"
_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0"}

Fetch = Callable[[str], Optional[dict]]


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def default_fetch(event_id: str) -> Optional[dict]:
    """Live factsCenter event payload (`data` object) or None. Reuses scrape_fixtures._sb_get
    (retry on 429/503, 8s socket timeout) when importable, else a minimal urllib client."""
    import urllib.parse  # noqa: PLC0415

    url = _EVENT_URL.format(eid=urllib.parse.quote(event_id))
    try:
        try:
            from tools.scrape_fixtures import _sb_get  # noqa: PLC0415

            doc = _sb_get(url)
        except ImportError:
            import urllib.request  # noqa: PLC0415

            with urllib.request.urlopen(urllib.request.Request(url, headers=_HEADERS), timeout=8) as r:
                doc = json.load(r)
    except Exception:  # noqa: BLE001 - a miss is retried next tick
        return None
    if not isinstance(doc, dict):
        return None
    data = doc.get("data", doc)
    return data if isinstance(data, dict) else None


def book_prices(payload: Optional[dict]) -> dict[tuple[str, str], dict[str, float]]:
    """`{(market_name, specifier): {outcome desc: odds}}` from a factsCenter event payload.

    Indexed under both the market `name` and `desc` (the booker matches either); a later market
    with the same key overwrites an earlier one, as `market_scorer.market_book` does."""
    out: dict[tuple[str, str], dict[str, float]] = {}
    for m in (payload or {}).get("markets") or []:
        if not isinstance(m, dict):
            continue
        spec = str(m.get("specifier") or "")
        prices = {}
        for o in m.get("outcomes") or []:
            if not isinstance(o, dict) or o.get("isActive") is False:
                continue
            odds = _num(o.get("odds"))
            if odds is not None and odds > 1.0 and o.get("desc") is not None:
                prices[str(o["desc"])] = odds
        if not prices:
            continue
        for nm in {m.get("name"), m.get("desc")}:
            if nm:
                out[(str(nm), spec)] = prices
    return out


def due_records(method: dict, now: datetime, window_min: float = DEFAULT_WINDOW_MIN) -> list[dict]:
    """Records with candidates whose kickoff is in (now, now + window_min]."""
    due = []
    for r in method.get("records") or []:
        if not isinstance(r, dict) or not r.get("candidates"):
            continue
        ko = clvmod.parse_utc(r.get("kickoff_utc"))
        if ko is None:
            continue
        mins = (ko - now).total_seconds() / 60.0
        if 0.0 < mins <= window_min:
            due.append(r)
    return due


def capture(
    method: dict,
    now: datetime,
    *,
    date: str,
    out_dir: Path = DEFAULT_OUT_DIR,
    window_min: float = DEFAULT_WINDOW_MIN,
    fetch: Fetch = default_fetch,
    pace_s: float = 0.15,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """One capture tick -> summary. Appends to `<out_dir>/<date>.jsonl`; never raises on a
    fetch miss (that fixture is simply absent this tick)."""
    recs = due_records(method, now, window_min)
    rows: list[dict] = []
    fetched = missed = 0
    seen_at = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for i, r in enumerate(recs):
        if i:
            sleep(pace_s)
        payload = fetch(str(r.get("eventId")))
        if not payload:
            missed += 1
            continue
        fetched += 1
        book = book_prices(payload)
        ko = clvmod.parse_utc(r.get("kickoff_utc"))
        mins = round((ko - now).total_seconds() / 60.0, 2) if ko else None
        for c in r.get("candidates") or []:
            ba = c.get("book_as") if isinstance(c, dict) else None
            if not isinstance(ba, dict):
                continue
            price = (book.get((str(ba.get("market_name")), str(ba.get("specifier") or ""))) or {}).get(
                str(ba.get("selection_desc"))
            )
            if price is None:
                continue
            rows.append({
                "date": date, "eventId": r.get("eventId"), "type_key": c.get("type_key"),
                "market_name": ba.get("market_name"), "specifier": str(ba.get("specifier") or ""),
                "selection_desc": ba.get("selection_desc"), "odds_closing": price,
                "seen_at": seen_at, "kickoff_utc": r.get("kickoff_utc"), "minutes_to_ko": mins,
            })
    if rows:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        with (out_dir / f"{date}.jsonl").open("a", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"date": date, "due": len(recs), "fetched": fetched, "missed": missed, "rows": len(rows)}


def read_rows(path: Path) -> list[dict]:
    rows: list[dict] = []
    p = Path(path)
    if not p.exists():
        return rows
    with p.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict):
                rows.append(d)
    return rows


def latest_closing(rows: Iterable[dict]) -> dict[tuple[str, str], dict]:
    """`{(eventId, type_key): row}`: the latest sighting strictly before kickoff. A sighting
    at/after kickoff (in-play) or with no parseable time is dropped, as `clv.closing_price`."""
    best: dict[tuple[str, str], tuple[datetime, dict]] = {}
    for r in rows:
        seen = clvmod.parse_utc(r.get("seen_at"))
        ko = clvmod.parse_utc(r.get("kickoff_utc"))
        odds = _num(r.get("odds_closing"))
        if seen is None or ko is None or seen >= ko or odds is None or odds <= 1.0:
            continue
        key = (str(r.get("eventId")), str(r.get("type_key")))
        if key not in best or seen >= best[key][0]:
            best[key] = (seen, r)
    return {k: v[1] for k, v in best.items()}


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Capture closing odds for scored candidates (spec §16.10)")
    ap.add_argument("--method", required=True, help="method_<date>.json")
    ap.add_argument("--date", default=None, help="board date (default: from the file name)")
    ap.add_argument("--now", default=None, help="ISO-8601 UTC (default: current time)")
    ap.add_argument("--window-min", type=float, default=DEFAULT_WINDOW_MIN)
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = ap.parse_args(argv)

    from tools.settlement import directive  # noqa: PLC0415

    mp = Path(args.method)
    if not mp.exists():
        print(f"[closing-odds] no method file at {mp}", file=sys.stderr)
        return 1
    try:
        method = directive.load_method(mp)
    except (OSError, ValueError) as e:
        print(f"[closing-odds] cannot read {mp}: {e}", file=sys.stderr)
        return 1
    date = args.date or directive.board_date(method, mp)
    if not date:
        print("[closing-odds] cannot derive the board date", file=sys.stderr)
        return 1
    now = clvmod.parse_utc(args.now) if args.now else datetime.now(timezone.utc)
    if now is None:
        print(f"[closing-odds] bad --now {args.now!r}", file=sys.stderr)
        return 1
    print("[closing-odds] " + json.dumps(
        capture(method, now, date=date, out_dir=Path(args.out_dir), window_min=args.window_min)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
