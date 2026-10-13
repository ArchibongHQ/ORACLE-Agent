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

CLI: python tools/remerge_sidecar_gaps.py [--sidecar PATH]   (exit 0 always except
unreadable args; a missing sidecar is a named no-op, never a crash)
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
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
                                      home, away, league if isinstance(league, str) else "")
            if new_ref is not None and new_ref != cur_ref:
                ev["referee"] = new_ref
                ref_n += 1
    return events, {"injuries_filled": inj_n, "referee_filled": ref_n}


def remerge_sidecar(sidecar: Optional[Path] = None) -> dict:
    """Fill the sidecar in place. Returns a stats dict incl. `status`."""
    path = Path(sidecar) if sidecar is not None else sf.SPORTYBET_SIDECAR
    try:
        st0 = path.stat()
        sig0 = (st0.st_mtime_ns, st0.st_size)
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"status": f"skipped:no readable sidecar ({type(exc).__name__})",
                "injuries_filled": 0, "referee_filled": 0}
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list) or not events:
        return {"status": "skipped:sidecar has no events", "injuries_filled": 0, "referee_filled": 0}

    inj = _safe(sf._load_injuries_table, {})
    asg = _safe(sf._load_referee_assignments_table, {})
    cards, means = _safe(sf._load_referee_cards_table, ({}, {}))
    _, stats = remerge_events(events, inj, asg, cards, means, _unknown_sides())
    if not (stats["injuries_filled"] or stats["referee_filled"]):
        return {"status": "ok:no changes", **stats}

    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.remerge.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        json.loads(tmp.read_text(encoding="utf-8"))  # must stay valid JSON
        st1 = path.stat()  # last check before the replace: a scrape rewrote it meanwhile -> do not clobber
        if (st1.st_mtime_ns, st1.st_size) != sig0:
            tmp.unlink(missing_ok=True)
            return {"status": "skipped:sidecar changed during remerge", "injuries_filled": 0, "referee_filled": 0}
        atomic_replace_with_retry(tmp, path)
    except (OSError, ValueError) as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return {"status": f"failed:{type(exc).__name__}: {exc}", "injuries_filled": 0, "referee_filled": 0}
    return {"status": "ok:updated", **stats}


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Re-merge gap-fill injuries/referee into the sidecar.")
    ap.add_argument("--sidecar", default=None, help="Sidecar JSON (default .tmp/fixtures/sportybet_today.json)")
    args = ap.parse_args(argv)
    r = remerge_sidecar(Path(args.sidecar) if args.sidecar else None)
    print(f"[remerge] {r['status']} injuries_filled={r['injuries_filled']} referee_filled={r['referee_filled']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
