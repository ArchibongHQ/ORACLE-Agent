"""D1 price-blend shadow monitor (owner 2026-11-30).

D1 pools the bookmaker's de-vigged price into the story selector's expected goals (tools/hfpts_story_market.central,
W_PRICE). Owner decision 30 Nov: D1 runs in SHADOW. Live picks use the unblended central(); every run also works out
the blended pick and logs both, so the blend can prove itself. Nothing is switched on automatically - the owner
promotes it.

Switch (blend_enabled, read once per engine process):
    ORACLE_D1_BLEND=on|off      env override (e.g. in .env); wins over the state file
    d1_state.json "promoted"    true = the blend is live; set by `python -m tools.d1_monitor --promote`
                                (`--demote` sets it back). Missing / unreadable file or key = OFF (shadow).

Files (all under .tmp/oracle-store/, or $ORACLE_D1_STORE):
    d1_picks_<YYYY-MM-DD>.jsonl   one line per fixture with a price: "unblended" and "blended" picks, "live" = which
                                  of the two was the live pick, "differ". Append-only.
    d1_state.json                 {"promoted", "activated_at", "status", "reason", "decided_at", ...}. activated_at =
                                  the first logged pick (shadow logging started).
    d1_report.md                  plain-English summary written by every evaluation, ready to send to the owner.

Grading reuses the backtest grader (tools/backtest_v6: _match_result + grade_v6 = settlement/book_as_grade, which
refunds whole-line handicaps and draw-no-bet, and leg_mult for the stake return) over the results files that
tools/fetch_results.py writes (.tmp/results/results_<date>.json). Hit rate = (win + half-win) / settled non-push picks;
flat return (ROI) = profit per 1-unit stake over every settled pick (a push returns the stake).

Verdict rules (evaluate(), run daily by the worker's learning loop), shadow = blended, live = unblended:
    1. Before 2 days have passed since activation: "collecting" - interim numbers only.
    2. The window is activation -> activation + 2 days; while it holds fewer than 30 DIFFERING graded fixtures (both
       picks graded, different selections) it grows to "now", up to 14 days ("insufficient", re-check daily).
    3. At least 30 differing graded fixtures in the window:
         shadow-validated  blended ROI > unblended ROI AND blended hit rate > unblended hit rate -> the report carries a
                           plain-English recommendation to promote (never applied automatically).
         shadow-rejected   blended ROI < unblended ROI AND blended hit rate < unblended hit rate.
         mixed             anything else - re-check daily.
    4. 14 days with fewer than 30 differing graded fixtures: "insufficient-14d" - the owner decides.
    "shadow-validated" and "shadow-rejected" are final: later runs refresh the report but never change the verdict.

CLI: python -m tools.d1_monitor [--now ISO] [--results-dir DIR] [--store DIR] [--promote | --demote]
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
FINAL = ("shadow-validated", "shadow-rejected")
PROMOTE_HOWTO = ("set ORACLE_D1_BLEND=on in .env (or run `python -m tools.d1_monitor --promote`), then restart the "
                 "worker; ORACLE_D1_BLEND=off / `--demote` rolls it back")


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
    """True only when promoted: ORACLE_D1_BLEND=on (env wins), else d1_state.json "promoted": true. Default OFF."""
    env = str(os.environ.get("ORACLE_D1_BLEND") or "").strip().lower()
    if env in ("on", "1", "true", "yes"):
        return True
    if env in ("off", "0", "false", "no"):
        return False
    return read_state(store).get("promoted") is True


def set_promoted(flag, store=None, now=None):
    """The owner's switch: write "promoted" into d1_state.json (takes effect at the next engine process)."""
    st = read_state(store)
    write_state(dict(st, promoted=bool(flag), promoted_changed_at=_iso(now or _now())), store)


def _pick(leg):
    if not leg:
        return None
    return {k: leg.get(k) for k in ("key", "selection", "odds", "book_as", "story_name", "lean")}


def log_pick(event, unblended, blended, store=None, now=None, blend_live=False):
    """Append one fixture's unblended and blended picks (`blend_live` says which one was live); records activated_at on
    the first call. A fixture that has already kicked off is not logged (replays of past slates must not feed the
    verdict). Never raises."""
    try:
        now = now or _now()
        ko = event.get("kickoff_utc")
        if ko and _parse(ko) <= now:     # a replay of a past slate (tools/replay_stats_v1) is not a live pick
            return
        store = Path(store or store_dir())
        store.mkdir(parents=True, exist_ok=True)
        st = read_state(store)
        if not st.get("activated_at"):
            write_state(dict(st, activated_at=_iso(now), status="collecting"), store)
        u, b = _pick(unblended), _pick(blended)
        line = json.dumps({"logged_at": _iso(now), "eventId": event.get("eventId"), "home": event.get("home"),
                           "away": event.get("away"), "kickoff_utc": event.get("kickoff_utc"), "unblended": u,
                           "blended": b, "live": "blended" if blend_live else "unblended",
                           "differ": (u or {}).get("key") != (b or {}).get("key")},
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
    """{"differ": {...}, "overall": {...}}: blended (shadow) v unblended (live) on fixtures where both picks graded."""
    out = {}
    for name, only_diff in (("differ", True), ("overall", False)):
        b, u = [], []
        for r in rows:
            if only_diff and not r.get("differ"):
                continue
            res = results.get(r.get("eventId"))
            gb, gu = grade(r.get("blended"), res), grade(r.get("unblended"), res)
            if gb[0] and gu[0]:
                b.append(gb)
                u.append(gu)
        out[name] = {"blended": _agg(b), "unblended": _agg(u)}
    return out


def decide(cmp, elapsed_days):
    """(status, reason) from the comparison and the days since activation (module docstring rules)."""
    d = cmp["differ"]
    n = d["blended"]["n"]
    if elapsed_days < WINDOW_DAYS:
        return "collecting", f"{elapsed_days:.1f} of {WINDOW_DAYS} days since shadow logging began; {n} differing graded so far"
    if n < MIN_DIFFER:
        if elapsed_days >= MAX_DAYS:
            return "insufficient-14d", (f"only {n} differing graded fixtures after {MAX_DAYS} days (need {MIN_DIFFER}): "
                                        "the blend stays in shadow, the owner decides")
        return "insufficient", f"only {n} differing graded fixtures (need {MIN_DIFFER}): re-check daily"
    b, u = d["blended"], d["unblended"]
    droi, dhit = b["roi"] - u["roi"], (b["hit"] or 0) - (u["hit"] or 0)
    txt = (f"with blend {_pct(b['hit'])} hit / {_roi(b['roi'])} v live (no blend) {_pct(u['hit'])} / {_roi(u['roi'])} "
           f"on {n} fixtures")
    if droi > 0 and dhit > 0:
        return "shadow-validated", "the blend beat the live picks on both hit rate and return: " + txt
    if droi < 0 and dhit < 0:
        return "shadow-rejected", "the blend did worse than the live picks on both hit rate and return: " + txt
    return "mixed", "the blend is better on one measure and not the other: re-check daily: " + txt


def _pct(x):
    return "-" if x is None else f"{x:.1%}"


def _roi(x):
    return "-" if x is None else f"{x:+.1%}"


def report_md(st, cmp, status, reason, now, live=False):
    lines = ["# D1 price blend - shadow monitor report", "",
             (f"Checked {_iso(now)}. Shadow logging since {st.get('activated_at') or 'not yet'}; the blend is "
              f"**{'LIVE (promoted)' if live else 'in SHADOW (not used for picks)'}** (status: {status})."), "",
             f"{reason}.", ""]
    if status == "shadow-validated":
        lines += [("**Recommendation: promote the price blend.** On the fixtures where the two picks differ, the "
                   "blended pick won more often and returned more per stake than the live pick. It is NOT switched on "
                   f"automatically. To promote: {PROMOTE_HOWTO}."), ""]
    elif status == "shadow-rejected":
        lines += ["**Recommendation: leave the blend off.** It did worse than the live picks on both measures.", ""]
    lines += [("What this measures: on every fixture with a price the engine picked a market from its own expected goals "
               "(the live pick) and also worked out what it would pick with the bookmaker's price blended in (the shadow "
               "pick). Below, both sets are graded against the final scores. 'Hit' = share of settled picks that won "
               "(refunds left out); 'Return' = profit per 1-unit stake on every pick."), "",
              "| Fixtures | Picks | With blend (shadow): hit | return | Live (no blend): hit | return |",
              "|---|---|---|---|---|---|"]
    for name, lab in (("differ", "Where the two picks differ"), ("overall", "All fixtures")):
        b, u = cmp[name]["blended"], cmp[name]["unblended"]
        lines.append(f"| {lab} | {b['n']} | {_pct(b['hit'])} | {_roi(b['roi'])} | {_pct(u['hit'])} | {_roi(u['roi'])} |")
    lines += ["", (f"Rules: a verdict needs at least {MIN_DIFFER} graded fixtures where the picks differ, after "
                   f"{WINDOW_DAYS} days (the window grows daily up to {MAX_DAYS} days). Better on both hit rate and "
                   "return -> shadow-validated (recommend promotion, the owner decides). Worse on both -> "
                   "shadow-rejected. Anything else -> mixed.")]
    return "\n".join(lines) + "\n"


def evaluate(now=None, store=None, results_dir=None):
    """Grade the logged picks, apply the verdict rules, write d1_state.json (unless final) and d1_report.md.
    Never changes "promoted". Returns {"status", "reason", "compare", "state"}."""
    now = now or _now()
    store = Path(store or store_dir())
    results_dir = Path(results_dir or ROOT / ".tmp" / "results")
    st = read_state(store)
    if not st.get("activated_at"):
        cmp = {k: {"blended": _agg([]), "unblended": _agg([])} for k in ("differ", "overall")}
        status, reason = "not-active", "no fixture has been logged yet"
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
            write_state(st, store)
    store.mkdir(parents=True, exist_ok=True)
    with open(store / "d1_report.md", "w", encoding="utf-8", newline="") as f:
        f.write(report_md(st, cmp, status, reason, now, live=blend_enabled(store)))
    return {"status": status, "reason": reason, "compare": cmp, "state": st}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--now")
    ap.add_argument("--store")
    ap.add_argument("--results-dir")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--promote", action="store_true", help="make the price blend live (owner decision)")
    g.add_argument("--demote", action="store_true", help="back to shadow")
    a = ap.parse_args(argv)
    if a.promote or a.demote:
        set_promoted(a.promote, a.store)
        print(f"[d1-monitor] promoted={a.promote} (takes effect at the next engine run)")
        return 0
    r = evaluate(_parse(a.now) if a.now else None, a.store, a.results_dir)
    d = r["compare"]["differ"]
    print(f"[d1-monitor] status={r['status']} differ_graded={d['blended']['n']} "
          f"live={blend_enabled(a.store)} - {r['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
