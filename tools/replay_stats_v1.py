"""
replay_stats_v1.py - replay the stats-v1 engine over archived SportyBet days and grade every slip leg.

What it does: for each day with an archived sidecar it runs tools.hfpts_engine_v6.run_pipeline_v6 (morning clock
<date>T05:00:00Z, HFPTS_RANK=v6, contract slips.layout) into <out>/<date>/, grades every leg of every slip
(TOP39, the price-only benchmark, included) against results_<date>.json plus the next day's file (late kickoffs),
and writes <out>/report.md and <out>/report.json: per-day engine counts, graded results per slip / story / badge,
totals, the detail day's Stats Best slip leg by leg, and caveats. A bad day is recorded and skipped, never raised.
Grading reuses tools.backtest_v6 (_match_result, leg_mult) and tools.settlement.book_as_grade.grade_book_as.

CLI: python -m tools.replay_stats_v1 --archive-dir .tmp/fixtures/archive --results-dir .tmp/results
         --from 2026-11-01 --to 2026-11-21 --out .tmp/replay_stats_v1 [--detail-day D] [--sidecar-glob PATTERN]
         [--day DATE=SIDECAR_PATH]... [--results DATE=RESULTS_PATH]...
A results file is looked up in --results-dir, then next to the day's sidecar. Report-only: exit code 0.
"""
import argparse
import glob
import json
import os
import re
import statistics
import sys
import traceback
from collections import Counter, defaultdict
from datetime import date as _date, timedelta
from pathlib import Path

DATE_RX = re.compile(r"(\d{4}-\d{2}-\d{2})")
NON_BOOKED = ("TOP39",)


# ------------------------------------------------------------------ inputs
def discover_days(archive_dir, d_from, d_to, sidecar_glob=None, explicit=None):
    """{date: sidecar path}: first file per date in archive_dir (or matching sidecar_glob), then --day overrides."""
    found = {}
    pats = [sidecar_glob] if sidecar_glob else [os.path.join(archive_dir or ".", "sportybet_*.json.gz")]
    for pat in pats:
        for p in sorted(glob.glob(pat)):
            m = DATE_RX.search(os.path.basename(p))
            if m:
                found.setdefault(m.group(1), p)
    found = {d: p for d, p in found.items() if (not d_from or d >= d_from) and (not d_to or d <= d_to)}
    found.update(explicit or {})
    return dict(sorted(found.items()))


def _results_path(date, results_dir, explicit, sidecar):
    if date in explicit:
        return explicit[date]
    cands = []
    if results_dir:
        cands.append(os.path.join(results_dir, f"results_{date}.json"))
    if sidecar:
        cands.append(os.path.join(os.path.dirname(sidecar), f"results_{date}.json"))
    return next((p for p in cands if os.path.exists(p)), None)


def load_results(date, results_dir, explicit, sidecar):
    """({event_id: row with a final score}, [files read]) from the day's file plus the next day's (late kickoffs)."""
    rows, files = {}, []
    d0 = _date.fromisoformat(date)
    for i in (0, 1):
        d = (d0 + timedelta(days=i)).isoformat()
        p = _results_path(d, results_dir, explicit, sidecar if i == 0 else None)
        if not p:
            continue
        try:
            with open(p, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        files.append(p)
        for r in (doc.get("results") if isinstance(doc, dict) else doc) or []:
            eid = r.get("event_id") or r.get("eventId")
            if eid and r.get("home_goals") is not None and r.get("away_goals") is not None:
                rows.setdefault(eid, r)
    return rows, files


# ------------------------------------------------------------------ grading
def grade_leg(leg, results):
    """leg -> (outcome, mult, why). outcome win/loss/push/half-win/half-loss or None (unsettled, with a reason)."""
    from tools.backtest_v6 import _match_result, leg_mult
    from tools.settlement.book_as_grade import grade_book_as
    res = results.get(leg.get("eventId"))
    if res is None:
        return None, None, "no final score"
    mr = _match_result(res)
    if mr is None:
        return None, None, "no final score"
    try:
        odds = float(leg["odds"])
        g, why = grade_book_as(leg.get("book_as") or {}, mr, odds)
    except Exception as e:  # a grader error is a gap, not a crash
        return None, None, f"grader error: {e}"
    if g is None:
        return None, None, why or "ungradeable"
    out = str(g.outcome).replace("_", "-")
    return out, leg_mult(out, odds), None


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def claimed(leg):
    s = leg.get("stats") or {}
    for v in (s.get("p_stats_win"), s.get("p_stats")):
        if _num(v) is not None:
            return float(v)
    return None


def grade_slip(legs, results):
    """Grade one slip: per-leg rows plus the accumulator verdict."""
    rows = []
    for leg in legs:
        out, mult, why = grade_leg(leg, results) if results else (None, None, "no results file")
        rows.append({"outcome": out, "mult": mult, "why": why})
    settled = [r for r in rows if r["outcome"]]
    lost = any(r["outcome"] in ("loss", "half-loss") for r in rows)
    pending = len(settled) < len(rows)
    full_loss = any(r["outcome"] == "loss" for r in rows)
    acc = {"won": False if lost else (None if pending else True),
           "total_odds": _prod(float(l["odds"]) for l in legs) if legs else None,
           "return": 0.0 if full_loss else (None if pending else _prod(r["mult"] for r in rows))}
    return rows, acc


def _prod(it):
    p = 1.0
    for x in it:
        p *= x
    return p


def tally(pairs):
    """[(leg, graded row)] -> counts, hit rate (won/(won+lost)), mean claimed p_stats and flat return per settled leg."""
    c = Counter(r["outcome"] or "unsettled" for _, r in pairs)
    won, lost = c["win"], c["loss"]
    settled = [(l, r) for l, r in pairs if r["outcome"]]
    ps = [p for p in (claimed(l) for l, _ in pairs) if p is not None]
    ps_wl = [claimed(l) for l, r in pairs if r["outcome"] in ("win", "loss") and claimed(l) is not None]
    return {"legs": len(pairs), "won": won, "lost": lost, "void": c["push"],
            "half": c["half-win"] + c["half-loss"], "unsettled": c["unsettled"],
            "hit": won / (won + lost) if won + lost else None,
            "claimed": statistics.fmean(ps_wl) if ps_wl else (statistics.fmean(ps) if ps else None),
            "ret": sum(r["mult"] - 1 for _, r in settled) / len(settled) if settled else None}


def badge_of(leg):
    s = leg.get("stats") or {}
    return "+EV" if s.get("badge_ev") else "+VALUE" if s.get("badge_value") else "none"


# ------------------------------------------------------------------ one day
def _odds_stats(legs):
    o = [float(l["odds"]) for l in legs if _num(l.get("odds")) is not None]
    return [min(o), statistics.median(o), max(o)] if o else None


def run_day(date, sidecar, out_dir, results_dir, explicit_results, now_str=None):
    """Run the engine for one day and grade it. Returns the day record (never raises)."""
    rec = {"date": date, "sidecar": str(sidecar), "error": None}
    old = os.environ.get("HFPTS_RANK")
    os.environ["HFPTS_RANK"] = "v6"
    try:
        from tools import hfpts_engine_v6 as E
        day_dir = Path(out_dir) / date
        _, _, method = E.run_pipeline_v6(date, None, [str(sidecar)], now_str or f"{date}T05:00:00Z", day_dir, "off")
        slips = {k: v for k, v in (method.get("slips") or {}).items()}
        st = method.get("stats") or {}
        cnt = st.get("counts") or {}
        recs = method.get("records") or []
        rec["layout"] = st.get("layout")
        rec["analysed"] = cnt.get("analysed", len(recs))
        rec["picked"] = cnt.get("chosen")
        rec["no_bet"] = cnt.get("no_bet")
        rec["no_bet_by_reason"] = cnt.get("no_bet_by_reason") or {}
        rec["stats_src"] = st.get("stats_src") or {}
        rec["badges"] = {"+EV": cnt.get("badge_ev"), "+VALUE": cnt.get("badge_value")}
        uniq = {}
        for k, legs in slips.items():
            if k in NON_BOOKED:
                continue
            for l in legs or []:
                if l.get("stats"):
                    uniq.setdefault((l.get("eventId"), l.get("type_key")), l)
        rec["story_mix"] = dict(Counter(l["stats"].get("story") for l in uniq.values()))
        rec["tier_mix"] = dict(Counter(str(l["stats"].get("data_tier")) for l in uniq.values()))
        rec["slip_odds"] = {k: _odds_stats(v) for k, v in slips.items() if v}
        rec["slip_legs"] = {k: len(v or []) for k, v in slips.items()}
        rec["booked_slips"] = sum(1 for k, v in slips.items() if v and k not in NON_BOOKED)
        res, files = load_results(date, results_dir, explicit_results, sidecar)
        rec["results_files"], rec["results_rows"] = files, len(res)
        rec["graded"] = bool(res)
        rec["slips"] = {}
        for k, legs in slips.items():
            rows, acc = grade_slip(legs or [], res)
            rec["slips"][k] = {"acc": acc, "legs": [_leg_view(l, r) for l, r in zip(legs or [], rows)]}
        Path(day_dir).mkdir(parents=True, exist_ok=True)
        (Path(day_dir) / f"replay_{date}.json").write_text(json.dumps(rec, indent=1, default=str), encoding="utf-8")
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {e}"
        rec["trace"] = traceback.format_exc(limit=4)
    finally:
        if old is None:
            os.environ.pop("HFPTS_RANK", None)
        else:
            os.environ["HFPTS_RANK"] = old
    return rec


def _leg_view(leg, row):
    s = leg.get("stats") or {}
    b = leg.get("book_as") or {}
    return {"eventId": leg.get("eventId"), "home": leg.get("home"), "away": leg.get("away"), "league": leg.get("league"),
            "kickoff_utc": leg.get("kickoff_utc") or leg.get("ko"), "market": b.get("market_name"),
            "specifier": b.get("specifier") or "", "selection": b.get("selection_desc"), "odds": leg.get("odds"),
            "story": s.get("story"), "p_stats": claimed(leg), "p_fair": s.get("p_fair"), "delta_p": s.get("delta_p"),
            "ev": s.get("ev"), "badge": badge_of(leg) if s else None, "stats_src": s.get("stats_src"),
            "data_tier": s.get("data_tier"), "line": (s.get("evidence_lines") or [None])[0],
            "outcome": row["outcome"], "mult": row["mult"], "why": row["why"]}


def _pairs(day, kind):
    """[(leg view, row)] of one slip on one day."""
    s = (day.get("slips") or {}).get(kind) or {}
    return [(l, {"outcome": l["outcome"], "mult": l["mult"]}) for l in s.get("legs") or []]


def _claimed_view(l):
    return l.get("p_stats")


def _tally_view(pairs):
    return tally([({"stats": {"p_stats": l.get("p_stats")}}, r) for l, r in pairs])


# ------------------------------------------------------------------ aggregation
def aggregate(days):
    """Totals over graded days: per slip, per story (Stats Best legs), per badge, TOP39 beside Stats Best."""
    good = [d for d in days if not d.get("error") and d.get("graded")]
    kinds = []
    for d in good:
        for k in d["slips"]:
            if k not in kinds:
                kinds.append(k)
    per_slip, accs = {}, {}
    for k in kinds:
        pairs, a = [], {"slips": 0, "won": 0, "lost": 0, "pending": 0}
        for d in good:
            ps = _pairs(d, k)
            if not ps:
                continue
            pairs += ps
            acc = d["slips"][k]["acc"]
            a["slips"] += 1
            a["won" if acc["won"] else "pending" if acc["won"] is None else "lost"] += 1
        per_slip[k], accs[k] = _tally_view(pairs), a
    story, badge = defaultdict(list), defaultdict(list)
    for d in good:
        for l, r in _pairs(d, "STATS_BEST"):
            story[l["story"]].append((l, r))
            badge[l["badge"]].append((l, r))
    return {"days_graded": len(good), "per_slip": per_slip, "acc": accs,
            "per_story": {k: _tally_view(v) for k, v in sorted(story.items())},
            "per_badge": {k: _tally_view(v) for k, v in sorted(badge.items())}}


# ------------------------------------------------------------------ report
def _f(x, nd=2, pct=False):
    if x is None:
        return "-"
    return f"{x * 100:.1f}%" if pct else f"{x:.{nd}f}"


def _signed(x):
    return "-" if x is None else f"{x * 100:+.1f}%"


def _kv(d):
    return ", ".join(f"{k} {v}" for k, v in sorted((d or {}).items(), key=lambda kv: -kv[1])) or "-"


def _tally_row(name, t, acc=None):
    cells = [name, t["legs"], t["won"], t["lost"], t["void"], t["unsettled"], _f(t["hit"], pct=True),
             _f(t["claimed"], pct=True), _signed(t["ret"])]
    if acc is not None:
        cells += [f"{acc['won']}/{acc['slips']}"]
    return "| " + " | ".join(str(c) for c in cells) + " |"


T_HEAD = "| {} | legs | won | lost | void | unsettled | hit rate | mean claimed p_stats | flat return/leg |"


def _table(first, rows, acc=False):
    head = T_HEAD.format(first) + (" slip accumulators won |" if acc else "")
    n = head.count("|") - 1
    return "\n".join([head, "|" + "---|" * n] + rows)


def build_report(days, agg, detail_day, args_note=""):
    L = ["# stats-v1 replay report", "", args_note, ""]
    L += ["## 1. Per-day engine output", "",
          "| date | analysed | picked | NO BET (reasons) | stats source | data tier | story mix | +EV | +VALUE | booked slips | graded | error |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for d in days:
        if d.get("error"):
            L.append(f"| {d['date']} | - | - | - | - | - | - | - | - | - | - | {d['error'][:90]} |")
            continue
        L.append(f"| {d['date']} | {d['analysed']} | {d['picked']} | {d['no_bet']} ({_kv(d['no_bet_by_reason'])}) | "
                 f"{_kv(d['stats_src'])} | {_kv(d['tier_mix'])} | {_kv(d['story_mix'])} | {d['badges']['+EV']} | "
                 f"{d['badges']['+VALUE']} | {d['booked_slips']} | {'yes' if d['graded'] else 'no results'} | |")
    L += ["", "### Leg odds per slip (min / median / max) and leg counts", ""]
    for d in days:
        if d.get("error"):
            continue
        L.append(f"- **{d['date']}**: " + ("; ".join(
            f"{k} {d['slip_legs'].get(k)} legs {'/'.join(_f(x) for x in v)}" for k, v in d["slip_odds"].items()) or "no slips"))
    L += ["", "## 2. Graded results (days with results)", ""]
    if not agg["days_graded"]:
        L += ["No day had a results file: nothing to grade.", ""]
    else:
        L += [f"Days graded: {agg['days_graded']}. Hit rate = won / (won + lost); flat return = mean (stake multiplier - 1) "
              "over settled legs; accumulator = every leg wins (refund counts 1.0).", ""]
        sk = list(agg["per_slip"])
        head = [k for k in ("STATS_BEST", "STATS_BEST_TOP5", "STATS_BEST_TOP10", "TOP39") if k in sk]
        L += ["### Stats Best, its Top 5 / Top 10 and the TOP39 price-only benchmark", "",
              _table("slip", [_tally_row(k, agg["per_slip"][k], agg["acc"][k]) for k in head], acc=True), ""]
        L += ["### Per slip (all)", "",
              _table("slip", [_tally_row(k, agg["per_slip"][k], agg["acc"][k]) for k in sk], acc=True), ""]
        L += ["### Per story (Stats Best legs)", "",
              _table("story", [_tally_row(k, t) for k, t in agg["per_story"].items()]), "",
              "### Per badge (Stats Best legs; +EV takes precedence over +VALUE)", "",
              _table("badge", [_tally_row(k, t) for k, t in agg["per_badge"].items()]), ""]
        L += ["### Daily slip verdicts", "",
              "| date | slip | legs | total odds | accumulator | return (x stake) |", "|---|---|---|---|---|---|"]
        for d in days:
            if d.get("error") or not d.get("graded"):
                continue
            for k in ("STATS_BEST", "STATS_BEST_TOP5", "STATS_BEST_TOP10", "TOP39"):
                s = (d["slips"] or {}).get(k)
                if s and s["legs"]:
                    a = s["acc"]
                    L.append(f"| {d['date']} | {k} | {len(s['legs'])} | {_f(a['total_odds'])} | "
                             f"{'pending' if a['won'] is None else 'yes' if a['won'] else 'no'} | {_f(a['return'])} |")
        L.append("")
    L += ["## 3. Totals across all days", ""]
    ok = [d for d in days if not d.get("error")]
    L += [f"- Days run: {len(ok)} of {len(days)}; graded: {agg['days_graded']}.",
          f"- Fixtures analysed: {sum(d['analysed'] for d in ok)}; picked: {sum(d['picked'] or 0 for d in ok)}; "
          f"NO BET: {sum(d['no_bet'] or 0 for d in ok)}.",
          f"- +EV legs: {sum(d['badges']['+EV'] or 0 for d in ok)}; +VALUE legs: {sum(d['badges']['+VALUE'] or 0 for d in ok)}.",
          f"- Booked (non-empty, non-TOP39) slips: {sum(d['booked_slips'] for d in ok)}.",
          f"- Story mix: {_kv(_sum_counts(d['story_mix'] for d in ok))}; stats source: "
          f"{_kv(_sum_counts(d['stats_src'] for d in ok))}; data tier: {_kv(_sum_counts(d['tier_mix'] for d in ok))}.", ""]
    if agg["days_graded"]:
        ps = agg["per_slip"]
        for k in ("STATS_BEST", "TOP39"):
            if k in ps:
                t = ps[k]
                L.append(f"- {k}: {t['legs']} legs, {t['won']} won, {t['lost']} lost, hit {_f(t['hit'], pct=True)} vs "
                         f"claimed {_f(t['claimed'], pct=True)}, flat return {_signed(t['ret'])} per leg.")
        L.append("")
    L += _detail(days, detail_day)
    L += ["## 5. Caveats", ""] + [f"- {c}" for c in _caveats(days)] + [""]
    return "\n".join(L)


def _sum_counts(dicts):
    c = Counter()
    for d in dicts:
        c.update(d or {})
    return c


def _detail(days, detail_day):
    d = next((x for x in days if x["date"] == detail_day), None)
    L = [f"## 4. Detail day {detail_day}: Stats Best", ""]
    if d is None or d.get("error"):
        return L + [f"Day not available ({(d or {}).get('error') or 'no archived sidecar for that date'}).", ""]
    best = (d["slips"].get("STATS_BEST") or {}).get("legs") or []
    if not best:
        return L + ["Stats Best is empty on that day (never padded).", ""]
    a = d["slips"]["STATS_BEST"]["acc"]
    L += [f"{len(best)} legs, total odds {_f(a['total_odds'])}"
          + (f", accumulator {'pending' if a['won'] is None else 'WON' if a['won'] else 'lost'}" if d["graded"] else "")
          + ".", ""]
    for i, l in enumerate(best, 1):
        L += _leg_block(i, l, d["graded"])
    for k in ("STATS_BEST_TOP5", "STATS_BEST_TOP10"):
        legs = (d["slips"].get(k) or {}).get("legs") or []
        L += [f"### {k} ({len(legs)} legs, total odds {_f(d['slips'][k]['acc']['total_odds']) if legs else '-'})", ""]
        L += [f"{i}. {l['home']} v {l['away']} - {l['market']} {l['specifier']} / {l['selection']} @ {_f(l['odds'])}"
              + (f" -> {l['outcome'] or 'unsettled'}" if d["graded"] else "") for i, l in enumerate(legs, 1)] + [""]
    return L


def _leg_block(i, l, graded):
    res = f" Result: **{l['outcome'] or 'unsettled'}**" + (f" ({l['why']})" if l["why"] else "") + "." if graded else ""
    return [f"**{i}. {l['home']} v {l['away']}** - {l['league']} - KO {l['kickoff_utc']}",
            f"   - {l['market']} {l['specifier']} / {l['selection']} @ {_f(l['odds'])} - story {l['story']} - "
            f"stats chance {_f(l['p_stats'], pct=True)} vs book {_f(l['p_fair'], pct=True)} (dp {_f(l['delta_p'], 3)}) - "
            f"EV {_f(l['ev'], 3)} - badge {l['badge']} - tier {l['data_tier']} ({l['stats_src']})",
            f"   - {l['line'] or 'no story line'}{res}", ""]


def _caveats(days):
    c = []
    err = [d for d in days if d.get("error")]
    if err:
        c.append("Days that failed (recorded, replay continued): " + "; ".join(f"{d['date']} ({d['error'][:80]})" for d in err))
    nores = [d["date"] for d in days if not d.get("error") and not d.get("graded")]
    if nores:
        c.append("No results file (engine output shown, nothing graded): " + ", ".join(nores))
    part = [d["date"] for d in days if not d.get("error") and d.get("graded")
            and any(r["outcome"] is None for s in d["slips"].values() for r in s["legs"])]
    if part:
        c.append("Some legs unsettled (fixture missing from results, or a half-time/count stat the feed lacks): " + ", ".join(part))
    nofd = [d["date"] for d in days if not d.get("error") and not any("football-data" in k for k in d["stats_src"])]
    if nofd:
        c.append("No football-data blend on: " + ", ".join(nofd) + " (local DB / features file absent or unmatched; "
                 "stats came from the sidecar only or the fixture was NO BET).")
    c += ["The replay uses today's code, contract and calibration state against the archived sidecar; the live run of that "
          "day may have differed (flags, gate state, football-data as of that morning, maps).",
          "Results are matched by event id; a late kickoff is graded from the next day's file only when that file exists.",
          "Flat return assumes a 1-unit stake on every settled leg at the archived price; no closing-line or bonus effects."]
    return c


# ------------------------------------------------------------------ driver
def replay(days_map, results_dir, explicit_results, out_dir, detail_day=None, now_str=None, note=""):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    days = []
    for date, sidecar in days_map.items():
        d = run_day(date, sidecar, out, results_dir, explicit_results, now_str)
        print(f"{date}: " + (f"ERROR {d['error']}" if d["error"] else f"analysed {d['analysed']} picked {d['picked']} "
              f"graded={d['graded']}"), file=sys.stderr)
        if d["error"] and d.get("trace"):
            print(d["trace"], file=sys.stderr)
        days.append(d)
    agg = aggregate(days)
    detail_day = detail_day or (days[-1]["date"] if days else "")
    report = build_report(days, agg, detail_day, note)
    (out / "report.md").write_text(report, encoding="utf-8")
    (out / "report.json").write_text(json.dumps({"detail_day": detail_day, "days": days, "aggregate": agg},
                                                indent=1, default=str), encoding="utf-8")
    return days, agg, report


def _kvs(items):
    out = {}
    for it in items or []:
        k, _, v = it.partition("=")
        out[k.strip()] = v.strip()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--archive-dir", default=".tmp/fixtures/archive")
    ap.add_argument("--results-dir", default=".tmp/results")
    ap.add_argument("--from", dest="d_from")
    ap.add_argument("--to", dest="d_to")
    ap.add_argument("--out", default=".tmp/replay_stats_v1")
    ap.add_argument("--detail-day")
    ap.add_argument("--sidecar-glob")
    ap.add_argument("--day", action="append", default=[], help="DATE=SIDECAR_PATH (repeatable)")
    ap.add_argument("--results", action="append", default=[], help="DATE=RESULTS_PATH (repeatable)")
    a = ap.parse_args(argv)
    days_map = discover_days(a.archive_dir, a.d_from, a.d_to, a.sidecar_glob, _kvs(a.day))
    note = f"Range {a.d_from or '-'} to {a.d_to or '-'}; archive {a.archive_dir}; {len(days_map)} archived day(s) found."
    days, agg, _ = replay(days_map, a.results_dir, _kvs(a.results), a.out, a.detail_day, note=note)
    print(f"wrote {Path(a.out) / 'report.md'} ({len(days)} days, {agg['days_graded']} graded)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
