"""Re-apply the gap-fill injuries/referee tables to the day's EXISTING sidecar.

scrape_fixtures.py merges .tmp/oracle-store/injuries.json and
referee_assignments.json into the sidecar (`liveInjuries`, `referee`) at SCRAPE
time only, so rows fetched later by the 07:00 gap-fill (Google AI Mode) would
otherwise wait for the next scrape. This tool reuses scrape_fixtures' own table
loaders and lookups (`_load_injuries_table`/`_injuries_for`,
`_load_referee_assignments_table`/`_referee_for`) - no merge logic is duplicated.

Rules: fill only. A non-empty existing `liveInjuries` / named `referee` is never
overwritten; a missing/empty/malformed store file changes nothing; idempotent
(a second run is a no-op and does not touch the file); atomic write (temp +
replace) under a unique temp name (pid + random, so two overlapping runs never share
one); mtime AND size are re-checked immediately before the replace and, if the
sidecar changed on disk while we worked (a scrape), nothing is written.

A side the AI-Mode store marks `unknown` (home_status/away_status) is written as a
null side (`"away": null`), never `{"count": 0}`: scrape_fixtures' loader now
preserves the unknown side as null itself, and the re-marking below stays as a
redundant guard — either way "the answer did not say" never reads as
"no injuries" downstream.

Stats fallback (2026-11-09): an event with NO (or an empty) `stats` block gets the
minimal block built from tools/fetch_stats_aimode.py's per-event cache
(.tmp/stats_aimode/<sidecar date>/<eventId>.json, status "ok" = >= 5 validated rows per
side) - only what was fetched: recentMatchDetails (newest 5 rows) +
recentMatchDetails_goals_long (rows 6-10), recentGoals (means of the newest 5, as the
scraper derives it from the same rows) and form (W/D/L of the newest 5). Never xG, H2H,
table, corners. Provenance: stats.source = "aimode", per-row src = "aimode". A real
stats block is never touched; an "aimode" block is refreshed only when the cache changed.

CLI: python tools/remerge_sidecar_gaps.py [--sidecar PATH] [--stats-dir DIR]   (exit 0
always except unreadable args; a missing sidecar is a named no-op, never a crash)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import scrape_fixtures as sf
except ImportError:  # repo root on sys.path instead of tools/
    from tools import scrape_fixtures as sf
try:
    from atomic_io import atomic_replace_with_retry
except ImportError:
    from tools.atomic_io import atomic_replace_with_retry


def _inj_is_empty(block: Any) -> bool:
    if not isinstance(block, dict):
        return True
    for side in ("home", "away"):
        s = block.get(side)
        if isinstance(s, dict) and (s.get("count") or s.get("players")):
            return False
    return True


def _unknown_sides() -> dict:
    """{(normalised home, normalised away): {"home"|"away", ...}} for store entries whose
    side status is 'unknown' (written by fetch_injuries_aimode). Never raises."""
    try:
        data = json.loads(sf._INJURIES_PATH.read_text(encoding="utf-8"))
        entries = data.get("injuries") or []
        out: dict = {}
        for e in entries:
            if not isinstance(e, dict) or not e.get("home") or not e.get("away"):
                continue
            sides = {s for s in ("home", "away") if e.get(f"{s}_status") == "unknown"}
            if sides:
                out[(sf.normalise(e["home"]), sf.normalise(e["away"]))] = sides
        return out
    except Exception:  # noqa: BLE001 - best-effort annotation, a bad store must not crash the job
        return {}


def _safe(loader, default):
    try:
        return loader()
    except Exception:  # noqa: BLE001 - a malformed store file must never crash the job
        return default


def remerge_events(
    events: list,
    injuries_table: dict,
    assignments: dict,
    cards_by_key: dict,
    league_means: dict,
    unknown_sides: Optional[dict] = None,
) -> tuple[list, dict]:
    """Return (events, {"injuries_filled": n, "referee_filled": n}); mutates events in place."""
    inj_n = ref_n = 0
    for ev in events:
        if not isinstance(ev, dict):
            continue
        home, away, league = ev.get("home", ""), ev.get("away", ""), ev.get("league", "")
        if not isinstance(home, str) or not isinstance(away, str):
            continue
        cur_inj = ev.get("liveInjuries")
        if _inj_is_empty(cur_inj):
            new_inj = sf._injuries_for(injuries_table, home, away)
            unk = (unknown_sides or {}).get((sf.normalise(home), sf.normalise(away)))
            if new_inj is not None and unk:
                new_inj = {**new_inj, **{side: None for side in unk}}
            if new_inj is not None and new_inj != cur_inj and (cur_inj is None or not _inj_is_empty(new_inj)):
                ev["liveInjuries"] = new_inj
                inj_n += 1
        cur_ref = ev.get("referee")
        if not (isinstance(cur_ref, dict) and cur_ref.get("name")):
            new_ref = sf._referee_for(assignments, cards_by_key, league_means,
                                      home, away, league if isinstance(league, str) else "",
                                      str(ev.get("leagueId") or ""))
            if new_ref is not None and new_ref != cur_ref:
                ev["referee"] = new_ref
                ref_n += 1
    return events, {"injuries_filled": inj_n, "referee_filled": ref_n}


STATS_AIMODE_DIR = Path(__file__).resolve().parent.parent / ".tmp" / "stats_aimode"
STATS_MIN_ROWS = 5


def _aimode_row(r: dict) -> Optional[dict]:
    """A cached, validated row -> the scraper's recentMatchDetails row shape (+ provenance)."""
    try:
        d = datetime.strptime(str(r["date"])[:10], "%Y-%m-%d")
        gf, ga = r["gf"], r["ga"]
        if not all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 15 for x in (gf, ga)):
            return None
        if r.get("venue") not in ("home", "away"):
            return None
        hf, ha = r.get("htGf"), r.get("htGa")
        if not (isinstance(hf, int) and isinstance(ha, int) and 0 <= hf <= gf and 0 <= ha <= ga):
            hf = ha = None
    except (KeyError, TypeError, ValueError):
        return None
    return {"venue": r["venue"], "gf": float(gf), "ga": float(ga), "htGf": hf, "htGa": ha,
            "date": d.strftime("%d/%m/%y"), "opponent": r.get("opponent"), "url": r.get("url"), "src": "aimode"}


def stats_block_from_cache(entry: Any) -> Optional[dict]:
    """The minimal engine stats block from one fetch_stats_aimode cache entry, or None."""
    if not isinstance(entry, dict) or entry.get("status") != "ok":
        return None
    sides = entry.get("sides") or {}
    rows: dict = {}
    for sd in ("home", "away"):
        s = sides.get(sd) or {}
        if s.get("status") != "ok":
            return None
        rr = [x for x in (_aimode_row(r) for r in (s.get("rows") or []) if isinstance(r, dict)) if x]
        rr.sort(key=lambda x: datetime.strptime(x["date"], "%d/%m/%y"), reverse=True)
        if len(rr) < STATS_MIN_ROWS:
            return None
        rows[sd] = rr[:10]
    recent = {sd: rows[sd][:5] for sd in rows}

    def letter(m: dict) -> str:
        return "W" if m["gf"] > m["ga"] else "D" if m["gf"] == m["ga"] else "L"

    block: dict = {
        "source": "aimode",
        "aimode": {"fetchedAt": entry.get("fetchedAt"),
                   "rows": {sd: len(rows[sd]) for sd in rows},
                   "teamNamed": {sd: (sides.get(sd) or {}).get("team_named") for sd in rows}},
        "recentMatchDetails": recent,
        "recentGoals": {sd: {"scored_avg": round(sum(m["gf"] for m in recent[sd]) / len(recent[sd]), 2),
                             "conceded_avg": round(sum(m["ga"] for m in recent[sd]) / len(recent[sd]), 2),
                             "n": len(recent[sd])} for sd in recent},
        "form": {sd: {"name": entry.get(sd), "last5": "".join(letter(m) for m in recent[sd]),
                      "w": sum(letter(m) == "W" for m in recent[sd]), "d": sum(letter(m) == "D" for m in recent[sd]),
                      "l": sum(letter(m) == "L" for m in recent[sd]), "src": "aimode"} for sd in recent},
    }
    long_ = {sd: rows[sd][5:10] for sd in rows}
    if any(long_.values()):
        block["recentMatchDetails_goals_long"] = long_
    return block


def merge_stats_events(events: list, stats_dir: Optional[Path]) -> int:
    """Fill events lacking stats from the AI-Mode cache; returns the number of events changed.
    A real (non-aimode) stats block is never overwritten. Never raises on one bad entry."""
    if stats_dir is None or not Path(stats_dir).is_dir():
        return 0
    n = 0
    for ev in events:
        if not isinstance(ev, dict) or not ev.get("eventId"):
            continue
        cur = ev.get("stats")
        if isinstance(cur, dict) and cur and cur.get("source") != "aimode":
            continue
        try:
            f = Path(stats_dir) / (re.sub(r"[^A-Za-z0-9._-]", "_", str(ev["eventId"])) + ".json")
            entry = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
            if isinstance(entry, dict) and str(entry.get("eventId")) != str(ev["eventId"]):
                entry = None
            block = stats_block_from_cache(entry)
        except (OSError, ValueError):
            block = None
        if block is not None and block != cur:
            ev["stats"] = block
            n += 1
    return n


def remerge_sidecar(sidecar: Optional[Path] = None, stats_dir: Optional[Path] = None) -> dict:
    """Fill the sidecar in place. Returns a stats dict incl. `status`.
    `stats_dir` = the AI-Mode stats cache root (default .tmp/stats_aimode); the sidecar's date picks the day."""
    path = Path(sidecar) if sidecar is not None else sf.SPORTYBET_SIDECAR
    zero = {"injuries_filled": 0, "referee_filled": 0, "stats_filled": 0}
    try:
        st0 = path.stat()
        sig0 = (st0.st_mtime_ns, st0.st_size)
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"status": f"skipped:no readable sidecar ({type(exc).__name__})", **zero}
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list) or not events:
        return {"status": "skipped:sidecar has no events", **zero}

    inj = _safe(sf._load_injuries_table, {})
    asg = _safe(sf._load_referee_assignments_table, {})
    cards, means = _safe(sf._load_referee_cards_table, ({}, {}))
    _, stats = remerge_events(events, inj, asg, cards, means, _unknown_sides())
    day = payload.get("date")
    root = Path(stats_dir) if stats_dir is not None else STATS_AIMODE_DIR
    stats["stats_filled"] = (_safe(lambda: merge_stats_events(events, root / day), 0)
                             if isinstance(day, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else 0)
    if not (stats["injuries_filled"] or stats["referee_filled"] or stats["stats_filled"]):
        return {"status": "ok:no changes", **stats}

    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.remerge.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        json.loads(tmp.read_text(encoding="utf-8"))  # must stay valid JSON
        st1 = path.stat()  # last check before the replace: a scrape rewrote it meanwhile -> do not clobber
        if (st1.st_mtime_ns, st1.st_size) != sig0:
            tmp.unlink(missing_ok=True)
            return {"status": "skipped:sidecar changed during remerge", **zero}
        atomic_replace_with_retry(tmp, path)
    except (OSError, ValueError) as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return {"status": f"failed:{type(exc).__name__}: {exc}", **zero}
    return {"status": "ok:updated", **stats}


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Re-merge gap-fill injuries/referee into the sidecar.")
    ap.add_argument("--sidecar", default=None, help="Sidecar JSON (default .tmp/fixtures/sportybet_today.json)")
    ap.add_argument("--stats-dir", default=None, help="AI-Mode stats cache root (default .tmp/stats_aimode)")
    args = ap.parse_args(argv)
    r = remerge_sidecar(Path(args.sidecar) if args.sidecar else None,
                        Path(args.stats_dir) if args.stats_dir else None)
    print(f"[remerge] {r['status']} injuries_filled={r['injuries_filled']} referee_filled={r['referee_filled']} "
          f"stats_filled={r['stats_filled']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
