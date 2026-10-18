"""Data-effect table for the WS6/WS7 scraper additions (plan L1c, 2026-10-17).

  python tools/data_effect_table.py --sidecar <read-only sidecar> --n 60 --out-dir <scratch>

Question it answers: on the SAME fixtures, how much more evidence does the engine see when a
fixture's ``stats`` come from the new scraper than from the old one?

  BEFORE = the sidecar exactly as the old scraper wrote it.
  AFTER  = the same sidecar, but ``stats`` / ``statscoverage`` of a stratified sample of fixtures are
           re-fetched with today's ``scrape_fixtures._fetch_fixture_detail`` (odds, xG, availability
           are untouched, so only the new stats differ).

The engine (analyst off, normative profile) is then run on both with the same pinned clock, and the
sampled fixtures are compared: families applicable per fixture, INSUFFICIENT_DATA count, and how
many Context signals agree (the family stores the count, not the names).

HONEST LIMIT: when the sidecar is older than the games (the usual case when this is run after the fact),
gismo's "last matches" documents already contain the fixture's own result, so Recent form/H2H in AFTER
see the future. Availability metrics (what data exists) are valid; pick-level differences are NOT
evidence. Run it on a sidecar whose fixtures have not kicked off for a clean read. Never writes to
the sidecar path or to the live ``.tmp/``.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))


def _pick_sample(events: list[dict], now_iso: str, n: int) -> list[str]:
    """Every k-th fixture (sorted by league then kickoff) that has not kicked off at ``now``."""
    open_ev = [e for e in events if e.get("eventId") and (e.get("kickoff_utc") or "") > now_iso]
    open_ev.sort(key=lambda e: (str(e.get("leagueId") or e.get("league") or ""), e.get("kickoff_utc") or ""))
    if not open_ev:
        return []
    step = max(1, len(open_ev) // n)
    return [e["eventId"] for e in open_ev[::step][:n]]


def _applicable(rec: dict) -> list[str]:
    fam = rec.get("families") or {}
    out = []
    for k, v in fam.items():
        if isinstance(v, dict) and v.get("applicable"):
            out.append(k)
    return out


def _context_n(rec: dict) -> int:
    """How many Context signals agreed (the family records the count, not the names)."""
    ctx = (rec.get("families") or {}).get("Context")
    if isinstance(ctx, dict) and ctx.get("applicable") and isinstance(ctx.get("n"), int):
        return ctx["n"]
    return 0


def summarise(method: dict, ids: set[str]) -> dict:
    recs = [r for r in method.get("records") or [] if r.get("eventId") in ids]
    fam_counts = [len(_applicable(r)) for r in recs]
    ctx_n = Counter(_context_n(r) for r in recs if _context_n(r))
    status = Counter(r.get("status") for r in recs)
    fam_present = Counter(f for r in recs for f in _applicable(r))
    return {
        "fixtures": len(recs),
        "families_applicable_mean": round(sum(fam_counts) / len(fam_counts), 3) if fam_counts else None,
        "family_applicable_counts": dict(sorted(fam_present.items())),
        "status": dict(status),
        "insufficient_data": status.get("INSUFFICIENT_DATA", 0),
        "context_signals_agreeing": {str(k): v for k, v in sorted(ctx_n.items())},
        "picks": sum(1 for r in recs if r.get("pick")),
    }


def run_engine(date: str, sidecar: Path, now_iso: str, out_dir: Path) -> dict:
    from tools.oracle_engine import run as engine_run

    out_dir.mkdir(parents=True, exist_ok=True)
    res = engine_run.run(date, None, sidecar, now_iso, out_dir, analyst="off")
    if res.get("exit") != 0:
        raise SystemExit(f"engine exit {res.get('exit')} for {sidecar}")
    return json.loads((out_dir / f"method_{date}.json").read_text(encoding="utf-8"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sidecar", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--reuse-after", action="store_true",
                    help="reuse <out-dir>/sidecar_after.json from an earlier run (skip the slow re-fetch)")
    ap.add_argument("--now", default=None, help="pinned clock (default: scraped_at + 5 min)")
    a = ap.parse_args(argv)

    doc = json.loads(a.sidecar.read_text(encoding="utf-8"))
    events = doc.get("events") or []
    date = doc.get("date")
    scraped = doc.get("scraped_at")
    now_dt = (datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now
              else datetime.fromisoformat(str(scraped).replace("Z", "+00:00")) + timedelta(minutes=5))
    now_iso = now_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sample = _pick_sample(events, now_iso, a.n)
    if not sample:
        print("no fixture kicks off after the pinned clock; nothing to compare", file=sys.stderr)
        return 2
    print(f"[data-effect] {len(sample)} sampled fixtures, clock {now_iso}", flush=True)

    a.out_dir.mkdir(parents=True, exist_ok=True)
    after_path = a.out_dir / "sidecar_after.json"
    fetched = None
    if a.reuse_after and after_path.exists():
        print("[data-effect] reusing existing sidecar_after.json", flush=True)
    else:
        import scrape_fixtures as sf

        after = copy.deepcopy(doc)
        by_id = {e["eventId"]: e for e in after["events"] if e.get("eventId")}
        fetched = 0
        for i, eid in enumerate(sample, 1):
            ev = by_id[eid]
            try:
                d = sf._fetch_fixture_detail(eid, ev.get("kickoff_utc"), ev.get("home", ""), ev.get("away", ""))
            except Exception as exc:  # noqa: BLE001 — one bad fixture must not stop the table
                print(f"[data-effect] {eid}: {exc}", flush=True)
                continue
            if d.get("stats"):
                ev["stats"] = d["stats"]
                if d.get("statscoverage"):
                    ev["statscoverage"] = d["statscoverage"]
                fetched += 1
            if i % 10 == 0:
                print(f"[data-effect] fetched {i}/{len(sample)}", flush=True)
        after_path.write_text(json.dumps(after), encoding="utf-8")

    ids = set(sample)
    before_m = run_engine(date, a.sidecar, now_iso, a.out_dir / "before")
    after_m = run_engine(date, after_path, now_iso, a.out_dir / "after")
    b, f = summarise(before_m, ids), summarise(after_m, ids)
    out = {"date": date, "clock": now_iso, "sampled": len(sample), "refetched": fetched,
           "before": b, "after": f}
    (a.out_dir / "data_effect.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
