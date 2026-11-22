"""[stats-v1, PR 5] Closing-line value per leg, rolled up per story and overall, with an alert below zero.

Every stats-v1 leg (a leg with a `stats` report in any slip except TOP39, the price-only benchmark) is logged once
per (date, eventId, type_key) with its taken price, its closing price (the latest pre-kickoff sighting in
`.tmp/closing_odds/<date>.jsonl`, `closing_odds.latest_closing`) and `clv_log` (`tools.settlement.clv`). A leg with no
captured close has `clv_log: null`: counted as a gap, never as zero.

Rolling CLV = mean `clv_log` over the last ROLL (100) legs that have one, newest by kickoff, for all legs and for each
story. A window exists only when 100 such legs exist. A mean below 0 is an ALERT line: alert only, nothing is
suspended (owner decision 14).

Run:  python -m tools.stats_clv --data-root .tmp --as-of D
Writes `<data-root>/learning/stats_clv.json` (the roll-up) and `stats_clv_legs.jsonl` (the per-leg log, rewritten each
run). Prints the summary and one `ALERT: ...` line per breach.
"""
import argparse
import json
from pathlib import Path

from tools.settlement import clv as clvmod
from tools.settlement import closing_odds as cmod

ROLL = 100
LAYOUT_PREFIX = "stats-v"


def stats_legs(method):
    """Distinct stats legs of one method file: {(eventId, type_key): leg}. TOP39 is the benchmark, not a stats leg."""
    out = {}
    for kind, legs in (method.get("slips") or {}).items():
        if kind == "TOP39" or not isinstance(legs, list):
            continue
        for leg in legs:
            st = leg.get("stats") if isinstance(leg, dict) else None
            if isinstance(st, dict) and st.get("story") and leg.get("eventId") and leg.get("type_key"):
                out.setdefault((str(leg["eventId"]), str(leg["type_key"])), leg)
    return out


def leg_rows(data_root, as_of):
    """One row per stats-v1 leg of every stats-v1 method file dated <= as_of, oldest first."""
    rows = []
    for p in sorted(Path(data_root, "oracle_engine").glob("method_*.json")):
        d = p.stem[len("method_"):]
        if d > as_of:
            continue
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not str(m.get("slip_layout") or "").startswith(LAYOUT_PREFIX):
            continue
        ko = {str(r.get("eventId")): r.get("kickoff_utc") for r in m.get("records") or [] if isinstance(r, dict)}
        close = cmod.latest_closing(cmod.read_rows(Path(data_root, "closing_odds", f"{d}.jsonl")))
        for (eid, tk), leg in sorted(stats_legs(m).items()):
            c = close.get((eid, tk))
            odds = clvmod._price(leg.get("odds"))
            cl = clvmod._price(c.get("odds_closing")) if c else None
            lg = clvmod.clv_log(odds, cl)
            rows.append({"date": d, "eventId": eid, "type_key": tk, "story": leg["stats"]["story"],
                         "kickoff_utc": ko.get(eid) or (c or {}).get("kickoff_utc"), "odds": odds,
                         "closing_odds": cl, "clv_log": None if lg is None else round(lg, 6)})
        del m
    rows.sort(key=lambda r: (r["kickoff_utc"] or r["date"], r["date"], r["eventId"], r["type_key"]))
    return rows


def _mean(rows):
    return clvmod.mean_clv(rows, settled_only=False)


def _rolling(rows, roll):
    """Mean CLV over the newest `roll` legs that have a CLV; `mean` is None until that many exist."""
    have = [r for r in rows if r["clv_log"] is not None]
    win = have[-roll:]
    full = len(win) >= roll
    m = _mean(win)
    return {"legs": len(rows), "measured": len(have), "window": len(win), "full": full,
            "mean": m["mean"] if full else None, "mean_pct": m["mean_pct"] if full else None,
            "all_time_mean": _mean(have)["mean"]}


def alerts(res):
    """Alert text for every full rolling window whose mean CLV is below 0 (overall, then each story)."""
    msgs = []
    for name, r in [("overall", res["overall"])] + list(res["by_story"].items()):
        if r["full"] and r["mean"] is not None and r["mean"] < 0:
            msgs.append(f"ORACLE stats-v1 CLV below 0: {name} rolling {res['roll']}-leg CLV {r['mean_pct']:+.2f}% "
                        f"({r['measured']} of {r['legs']} legs had a close), as of {res['as_of']}. "
                        "Alert only, nothing suspended.")
    return msgs


def rollup(rows, as_of, roll=ROLL):
    by_story = {}
    for r in rows:
        by_story.setdefault(r["story"], []).append(r)
    out = {"as_of": as_of, "roll": roll, "overall": _rolling(rows, roll),
           "by_story": {s: _rolling(v, roll) for s, v in sorted(by_story.items())}}
    out["alerts"] = alerts(out)
    return out


def run(data_root, as_of, roll=ROLL):
    rows = leg_rows(data_root, as_of)
    res = rollup(rows, as_of, roll)
    out = Path(data_root, "learning")
    out.mkdir(parents=True, exist_ok=True)
    (out / "stats_clv_legs.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows),
                                              encoding="utf-8")
    (out / "stats_clv.json").write_text(json.dumps(res, sort_keys=True, indent=1), encoding="utf-8")
    return res


def summary(res):
    lines = []
    for name, r in [("overall", res["overall"])] + list(res["by_story"].items()):
        roll = r["mean_pct"] if r["full"] else "n/a (window not full)"
        lines.append(f"stats CLV {name}: legs {r['legs']} measured {r['measured']} rolling{res['roll']} {roll} "
                     f"all-time {r['all_time_mean']}")
    lines += [f"ALERT: {m}" for m in res["alerts"]]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data-root", default=str(Path(__file__).resolve().parent.parent / ".tmp"))
    ap.add_argument("--as-of", required=True)
    ap.add_argument("--roll", type=int, default=ROLL)
    a = ap.parse_args(argv)
    res = run(a.data_root, a.as_of, a.roll)
    print(summary(res))
    return res


if __name__ == "__main__":
    main()
