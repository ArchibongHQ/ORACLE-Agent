"""D1 price-blend monitor with automatic switch-off (owner 2026-11-30).

D1 pools the bookmaker's de-vigged price into the story selector's expected goals (tools/hfpts_story_market.central,
W_PRICE). It is live from the first run after deploy. This module watches it and switches it off on its own if it
does worse than the selector without it.

Files (all under .tmp/oracle-store/, or $ORACLE_D1_STORE):
    d1_picks_<YYYY-MM-DD>.jsonl   one line per fixture analysed with the blend on: the blended pick and the
                                  counterfactual pick (what the selector chose with the blend off). Append-only.
    d1_state.json                 {"enabled", "activated_at", "status", "reason", "decided_at", ...}. activated_at is
                                  written on the first logged pick. enabled=false switches the blend off (central()
                                  reads the file once per process; a missing / unreadable file means ON).
    d1_report.md                  plain-English summary written by every evaluation, ready to send to the owner.

Grading reuses the backtest grader (tools/backtest_v6: _match_result + grade_v6 = settlement/book_as_grade, which
refunds whole-line handicaps and draw-no-bet, and leg_mult for the stake return) over the results files that
tools/fetch_results.py writes (.tmp/results/results_<date>.json). Hit rate = (win + half-win) / settled non-push picks;
flat return (ROI) = profit per 1-unit stake over every settled pick (a push returns the stake).

Verdict rules (evaluate(), run daily):
    1. Before 2 days have passed since activation: "collecting" - interim numbers only, nothing changes.
    2. The window is activation -> activation + 2 days; while it holds fewer than 30 DIFFERING graded fixtures (both
       picks graded, different selections) it grows to "now", up to 14 days ("insufficient - keep on, re-check daily").
    3. At least 30 differing graded fixtures in the window:
         NEGATIVE  blended ROI < counterfactual ROI AND blended hit rate < counterfactual hit rate
                   -> enabled=false, status "switched-off", reason and timestamp. central() stops blending from the
                      next process start (the worker re-spawns the engine for every run).
         POSITIVE  blended ROI >= counterfactual ROI -> status "validated" (stays on).
         MIXED     anything else (ROI lower, hit rate not lower) -> stays on, "mixed - re-check daily".
    4. 14 days with fewer than 30 differing graded fixtures: status "insufficient-14d" - stays on, the owner decides.
    "switched-off" and "validated" are final: later runs refresh the report but never change the state.
Rollback by hand: write {"enabled": false} into d1_state.json.

CLI: python tools/d1_monitor.py [--now ISO] [--results-dir DIR] [--store DIR]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOW_DAYS = 2
MAX_DAYS = 14
MIN_DIFFER = 30
FINAL = ("switched-off", "validated")


def store_dir():
    return Path(os.environ.get("ORACLE_D1_STORE") or ROOT / ".tmp" / "oracle-store")


def _now():
    return datetime.now(UTC)


def _iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s):
    return datetime.fromisoformat(str(s))


def read_state(store=None):
    try:
        with open(Path(store or store_dir()) / "d1_state.json", encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(st, store=None):
    p = Path(store or store_dir()) / "d1_state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, p)


def blend_enabled(store=None):
    """False only when the state file says enabled=false; on when missing or unreadable."""
    return read_state(store).get("enabled") is not False


def _pick(leg):
    if not leg:
        return None
    return {k: leg.get(k) for k in ("key", "selection", "odds", "book_as", "story_name", "lean")}


def log_pick(event, blended, counter, store=None, now=None):
    """Append one fixture's blended and counterfactual picks; records activated_at on the first call. A fixture that
    has already kicked off is not logged (replays of past slates must not feed the verdict). Never raises."""
    try:
        now = now or _now()
        ko = event.get("kickoff_utc")
        if ko and _parse(ko) <= now:     # a replay of a past slate (tools/replay_stats_v1) is not a live pick
            return
        store = Path(store or store_dir())
        store.mkdir(parents=True, exist_ok=True)
        st = read_state(store)
        if not st.get("activated_at"):
            write_state(dict(st, enabled=st.get("enabled", True), activated_at=_iso(now), status="collecting"), store)
        b, c = _pick(blended), _pick(counter)
        line = json.dumps({"logged_at": _iso(now), "eventId": event.get("eventId"), "home": event.get("home"),
                           "away": event.get("away"), "kickoff_utc": event.get("kickoff_utc"), "blended": b,
                           "counterfactual": c, "differ": (b or {}).get("key") != (c or {}).get("key")},
                          ensure_ascii=False)
        with open(store / f"d1_picks_{now:%Y-%m-%d}.jsonl", "a", encoding="utf-8", newline="") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001, S110 - the monitor must never break a board run
        pass


def load_picks(store, start, end):
    """Logged rows with start <= logged_at <= end; the last row per fixture wins (re-runs of the same day)."""
    out = {}
    for p in sorted(glob.glob(str(Path(store) / "d1_picks_*.jsonl"))):
        with open(p, encoding="utf-8") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                    t = _parse(r["logged_at"])
                except (ValueError, KeyError, TypeError):
                    continue
                if start <= t <= end:
                    out[r.get("eventId")] = r
    return list(out.values())


def load_results(results_dir):
    """event_id -> results row with a full-time score, from every results_<date>.json."""
    out = {}
    for p in sorted(glob.glob(str(Path(results_dir) / "results_*.json"))):
        if not re.search(r"results_\d{4}-\d{2}-\d{2}\.json$", p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                rows = json.load(f).get("results") or []
        except (OSError, ValueError):
            continue
        for r in rows:
            if isinstance(r, dict) and r.get("home_goals") is not None and r.get("away_goals") is not None:
                out[r.get("event_id")] = r
    return out


def grade(pick, result):
    """(outcome, stake return) of one logged pick, or (None, None) when it cannot be settled."""
    from tools.backtest_v6 import _match_result, grade_v6, leg_mult
    if not pick or not result or not pick.get("book_as") or not pick.get("odds"):
        return None, None
    try:
        out = grade_v6({"book_as": pick["book_as"], "odds": float(pick["odds"])}, _match_result(result))
    except Exception:  # noqa: BLE001 - an unreadable pick is ungraded, never a guess
        return None, None
    return (out, leg_mult(out, pick["odds"])) if out else (None, None)


def _agg(graded):
    """{"n", "hit", "roi"} over [(outcome, mult)]."""
    n = len(graded)
    dec = [o for o, _ in graded if o != "push"]
    hits = sum(1 for o in dec if o in ("win", "half-win"))
    return {"n": n, "hit": hits / len(dec) if dec else None, "roi": sum(m - 1 for _, m in graded) / n if n else None}


def compare(rows, results):
    """{"differ": {...}, "overall": {...}}: blended v counterfactual aggregates on fixtures where both picks graded."""
    out = {}
    for name, only_diff in (("differ", True), ("overall", False)):
        b, c = [], []
        for r in rows:
            if only_diff and not r.get("differ"):
                continue
            res = results.get(r.get("eventId"))
            gb, gc = grade(r.get("blended"), res), grade(r.get("counterfactual"), res)
            if gb[0] and gc[0]:
                b.append(gb)
                c.append(gc)
        out[name] = {"blended": _agg(b), "counterfactual": _agg(c)}
    return out


def decide(cmp, elapsed_days):
    """(status, reason) from the comparison and the days since activation (module docstring rules)."""
    d = cmp["differ"]
    n = d["blended"]["n"]
    if elapsed_days < WINDOW_DAYS:
        return "collecting", f"{elapsed_days:.1f} of {WINDOW_DAYS} days since activation; {n} differing graded so far"
    if n < MIN_DIFFER:
        if elapsed_days >= MAX_DAYS:
            return "insufficient-14d", (f"only {n} differing graded fixtures after {MAX_DAYS} days (need {MIN_DIFFER}): "
                                        "the blend stays on, the owner decides")
        return "insufficient", f"only {n} differing graded fixtures (need {MIN_DIFFER}): keep on, re-check daily"
    b, c = d["blended"], d["counterfactual"]
    droi, dhit = b["roi"] - c["roi"], (b["hit"] or 0) - (c["hit"] or 0)
    txt = (f"blended {_pct(b['hit'])} hit / {_roi(b['roi'])} v without blend {_pct(c['hit'])} / {_roi(c['roi'])} "
           f"on {n} fixtures")
    if droi < 0 and dhit < 0:
        return "switched-off", "blend did worse on both hit rate and return: " + txt
    if droi >= 0:
        return "validated", "blend at least as profitable: " + txt
    return "mixed", "return lower but hit rate not lower: keep on, re-check daily: " + txt


def _pct(x):
    return "-" if x is None else f"{x:.1%}"


def _roi(x):
    return "-" if x is None else f"{x:+.1%}"


def report_md(st, cmp, status, reason, now):
    lines = ["# D1 price blend - monitor report", "",
             (f"Checked {_iso(now)}. Blend switched on {st.get('activated_at') or 'not yet'}; "
              f"it is now **{'ON' if st.get('enabled') is not False else 'OFF'}** (status: {status})."), "",
             f"{reason}.", "",
             ("What this measures: on every fixture the engine picked a market with the bookmaker's price blended into "
              "its expected goals, and also worked out what it would have picked without the blend. Below, both sets "
              "are graded against the final scores. 'Hit' = share of settled picks that won (refunds left out); "
              "'Return' = profit per 1-unit stake on every pick."), "",
             "| Fixtures | Picks | With blend: hit | return | Without blend: hit | return |", "|---|---|---|---|---|---|"]
    for name, lab in (("differ", "Where the two picks differ"), ("overall", "All fixtures")):
        b, c = cmp[name]["blended"], cmp[name]["counterfactual"]
        lines.append(f"| {lab} | {b['n']} | {_pct(b['hit'])} | {_roi(b['roi'])} | {_pct(c['hit'])} | {_roi(c['roi'])} |")
    lines += ["", (f"Rules: a verdict needs at least {MIN_DIFFER} graded fixtures where the picks differ, after "
                   f"{WINDOW_DAYS} days (the window grows daily up to {MAX_DAYS} days). Worse on both hit rate and "
                   "return -> the blend switches itself off. At least as profitable -> validated and kept.")]
    return "\n".join(lines) + "\n"


def evaluate(now=None, store=None, results_dir=None):
    """Grade the logged picks, apply the verdict rules, write d1_state.json (unless final) and d1_report.md.
    Returns {"status", "reason", "compare", "state"}."""
    now = now or _now()
    store = Path(store or store_dir())
    results_dir = Path(results_dir or ROOT / ".tmp" / "results")
    st = read_state(store)
    if not st.get("activated_at"):
        cmp = {k: {"blended": _agg([]), "counterfactual": _agg([])} for k in ("differ", "overall")}
        status, reason = "not-active", "no fixture has been analysed with the blend yet"
    else:
        act = _parse(st["activated_at"])
        elapsed = (now - act).total_seconds() / 86400
        end = act + timedelta(days=min(max(elapsed, WINDOW_DAYS), MAX_DAYS))
        cmp = compare(load_picks(store, act, end), load_results(results_dir))
        status, reason = decide(cmp, elapsed)
        if st.get("status") in FINAL:
            status, reason = st["status"], st.get("reason") or reason
        else:
            st = dict(st, status=status, reason=reason, checked_at=_iso(now))
            if status in FINAL:
                st["decided_at"] = _iso(now)
            if status == "switched-off":
                st["enabled"] = False
            write_state(st, store)
    store.mkdir(parents=True, exist_ok=True)
    with open(store / "d1_report.md", "w", encoding="utf-8", newline="") as f:
        f.write(report_md(st, cmp, status, reason, now))
    return {"status": status, "reason": reason, "compare": cmp, "state": st}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--now")
    ap.add_argument("--store")
    ap.add_argument("--results-dir")
    a = ap.parse_args(argv)
    r = evaluate(_parse(a.now) if a.now else None, a.store, a.results_dir)
    d = r["compare"]["differ"]
    print(f"[d1-monitor] status={r['status']} differ_graded={d['blended']['n']} "
          f"enabled={r['state'].get('enabled') is not False} - {r['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
