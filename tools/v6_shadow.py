"""
v6_shadow.py - nightly shadow log: how v6 probabilities and prices compare with the closing line.

What it does: for each past day it reads the day's method file (.tmp/oracle_engine/method_<D>.json:
shipped slip legs plus each fixture's candidate legs), grades every leg against the real score
(.tmp/results/results_<D>.json) with tools.settlement.book_as_grade, finds the same match in the
football-data.co.uk file, de-vigs the Betfair-exchange closing price (proportional) and writes one
row per leg to <data-root>/learning/v6_shadow.jsonl. Report-only: nothing here changes a pick.

Closing price mapping: 1X2 and Double Chance from the closing 1X2; Over/Under 2.5 from the closing
O/U 2.5; Handicap only at the closing Asian line. Every other market gets close_fair = null.
clv = odds * close_fair - 1 (positive = we took a better price than the exchange closed at).

Row: {date, eventId, type_key, family, odds, p_mkt, p_hat, p_power, p_shin, outcome, close_book,
close_fair, clv, fd_present, slips, x12, fd, p_push}. Model fields are read from the leg's `v6` object first
(p_hat is the chance given no refund), then from the top level for older legs. x12 = "home"/"draw"/"away" on 1X2 legs, else null; fd = the
football-data numbers the scoreboard needs (Elo 1X2 and last-10 averages) or null. Outcome is 1 / 0 / "push" / "half_win" / "half_loss" / null.
One row per (date, eventId, type_key); a re-run only fills a missing outcome or closing price.
football-data publishes with a lag, so the worker runs it over the last 8 days every night.
A missing method or results file skips that day with one note; a missing football-data file leaves
the closing price null. The exit code stays 0.

CLI: python -m tools.v6_shadow --data-root DIR --dates D-1..D-8   (or --date YYYY-MM-DD, repeatable)
"""
import argparse
import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from tools import football_data_features as F
from tools.hfpts_devig import devig
from tools.hfpts_families import family_of_mid
from tools.settlement import book_as_grade, grading

BOOK = "Betfair-ex-close"
OUT = {"win": 1, "loss": 0, "push": "push", "half-win": "half_win", "half-loss": "half_loss"}
DC = {"home or draw": (0, 1), "draw or away": (1, 2), "home or away": (0, 2)}
ONE_X_TWO = {"home": 0, "draw": 1, "away": 2}


def _today_wat():
    return (datetime.now(timezone.utc) + timedelta(hours=1)).date()


def parse_dates(spec, today=None):
    """'D-1..D-8', 'YYYY-MM-DD..YYYY-MM-DD', a single date, or a comma list of these -> sorted dates."""
    today = today or _today_wat()

    def one(tok):
        m = re.fullmatch(r"D(?:-(\d+))?", tok.strip())
        return (today - timedelta(days=int(m.group(1) or 0))) if m else date.fromisoformat(tok.strip())

    out = set()
    for part in str(spec or "").split(","):
        if not part.strip():
            continue
        a, _, b = part.partition("..")
        lo, hi = sorted((one(a), one(b))) if b else (one(a),) * 2
        out.update(lo + timedelta(days=i) for i in range((hi - lo).days + 1))
    return sorted(d.isoformat() for d in out)


def _first(*vals):
    return next((v for v in vals if v is not None), None)


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _pair(d):
    return (d["home"], d["away"]) if isinstance(d, dict) and d.get("home") is not None else None


def match_result(r):
    """results_<D>.json row -> grading.MatchResult (None when there is no full-time score)."""
    if r.get("home_goals") is None or r.get("away_goals") is None:
        return None
    return grading.MatchResult(
        home_goals=r["home_goals"], away_goals=r["away_goals"],
        home_goals_ht=r.get("home_goals_ht"), away_goals_ht=r.get("away_goals_ht"),
        corners=_pair(r.get("corners")), shots_on_target=_pair(r.get("shots_on_target")),
        cards=_pair(r.get("cards")), yellow=_pair((r.get("cards") or {}).get("yellow")),
        red=_pair((r.get("cards") or {}).get("red")), offsides=_pair(r.get("offsides")),
        fouls=_pair(r.get("fouls")), shots=_pair(r.get("shots")), sot=_pair(r.get("sot")),
        player_shots=r.get("player_shots") or None, source=r.get("source") or "unknown")


def day_legs(m):
    """{(eventId, type_key): leg} from candidates and shipped slips; 'slips' lists the kinds a leg shipped in."""
    legs = {}
    for rec in m.get("records") or []:
        for c in rec.get("candidates") or []:
            if isinstance(c, dict) and c.get("eventId") and c.get("type_key"):
                legs.setdefault((c["eventId"], c["type_key"]), dict(c, slips=[]))
    for kind, sl in (m.get("slips") or {}).items():
        for c in sl or []:
            if isinstance(c, dict) and c.get("eventId") and c.get("type_key"):
                leg = legs.setdefault((c["eventId"], c["type_key"]), dict(c, slips=[]))
                leg["slips"].append(kind)
    return legs


FD_KEYS = ("gf", "shots_for", "sot_for", "corners_for", "xg_for")


def fd_subset(fd):
    """Compact copy of a leg's football-data features, or None when the fixture had none."""
    if not isinstance(fd, dict) or not fd:
        return None
    return {"elo": [fd.get("elo_p_home"), fd.get("elo_p_draw"), fd.get("elo_p_away")],
            "h": {k: (fd.get("fd_home") or {}).get(k) for k in FD_KEYS},
            "a": {k: (fd.get("fd_away") or {}).get(k) for k in FD_KEYS}}


def close_fair(book_as, bfe):
    """Fair chance of the leg from the Betfair-exchange close, or None when the market is not mapped."""
    b = book_as or {}
    mn, sel = b.get("market_name"), str(b.get("selection_desc") or "").lower()
    if mn in ("1X2", "Double Chance") and bfe.get("bfe_close_1x2"):
        x = bfe["bfe_close_1x2"]
        p = devig([x["h"], x["d"], x["a"]])
        if p is None:
            return None
        if mn == "1X2":
            return p[ONE_X_TWO[sel]] if sel in ONE_X_TWO else None
        return sum(p[i] for i in DC[sel]) if sel in DC else None
    if mn == "Over/Under" and bfe.get("bfe_close_ou25") and re.search(r"total=2\.5$", str(b.get("specifier") or "")):
        x = bfe["bfe_close_ou25"]
        p = devig([x["over"], x["under"]])
        return None if p is None else (p[0] if sel.startswith("over") else p[1] if sel.startswith("under") else None)
    if mn == "Handicap" and bfe.get("bfe_close_ah"):
        x, mt = bfe["bfe_close_ah"], re.search(r"\(([-+]?\d+(?:\.\d+)?)\)", str(b.get("selection_desc") or ""))
        p = devig([x["home"], x["away"]])
        if p is None or not mt:
            return None
        ln = float(mt.group(1))
        if sel.startswith("home") and ln == x["line"]:
            return p[0]
        return p[1] if sel.startswith("away") and ln == -x["line"] else None
    return None


class FdIndex:
    """football-data matches findable from a slate fixture (team map plus date +-1)."""

    def __init__(self, data_root):
        self.load_note = None
        self.refusals = {}  # eventId -> why no football-data match was found (counted, logged once a day)
        try:
            self.matches = F.load_matches(data_root)
        except (OSError, ValueError, EOFError) as err:
            self.matches, self.load_note = None, f"matches file unusable ({type(err).__name__})"
        self.team_map = F.load_team_map_file(Path(data_root) / "football_data_uk" / "team_map.json")
        self.by_teams = {}
        for m in self.matches or []:
            self.by_teams.setdefault((m.get("div"), m.get("home"), m.get("away")), []).append(m)
        self.tables = {}

    def find(self, rec, d):
        if not self.matches:
            return {}
        if d not in self.tables:
            self.tables[d] = F.build_team_table(self.matches, (date.fromisoformat(d) + timedelta(days=2)).isoformat())
        h, a, how = F.match_fixture(rec.get("home"), rec.get("away"), rec.get("leagueId"), self.tables[d], self.team_map)
        if h is None:
            self.refusals[rec.get("eventId")] = how
            return {}
        day = date.fromisoformat(d)
        want = {(day + timedelta(days=i)).isoformat() for i in (-1, 0, 1)}
        for m in self.by_teams.get((h["div"], h["team"], a["team"]), []):
            if m.get("date") in want:
                return m
        return {}


def rows_for_day(d, data_root, fdx, note=print):
    m = _load(Path(data_root) / "oracle_engine" / f"method_{d}.json")
    res = _load(Path(data_root) / "results" / f"results_{d}.json")
    if not isinstance(m, dict):
        note(f"v6_shadow {d}: no method file, skipped")
        return []
    if not isinstance(res, dict):
        note(f"v6_shadow {d}: no results file, skipped")
        return []
    results = {r.get("event_id"): match_result(r) for r in res.get("results") or [] if isinstance(r, dict)}
    recs = {r.get("eventId"): r for r in m.get("records") or [] if isinstance(r, dict)}
    if fdx.matches is None:
        note(f"v6_shadow {d}: no football-data file, closing prices left null")
    fd_of, rows = {}, []
    before = set(fdx.refusals)
    for (eid, tk), leg in sorted(day_legs(m).items()):
        if eid not in fd_of:
            fd_of[eid] = fdx.find(recs[eid], d) if eid in recs else {}
        mr, odds = results.get(eid), leg.get("odds")
        grade = book_as_grade.grade_book_as(leg.get("book_as"), mr, odds)[0] if mr else None
        cf = close_fair(leg.get("book_as"), fd_of[eid])
        v = leg.get("v6") if isinstance(leg.get("v6"), dict) else {}
        fd = _first(v.get("fd"), leg.get("fd"))
        rows.append({
            "date": d, "eventId": eid, "type_key": tk,
            "family": _first(v.get("family"), leg.get("family"), family_of_mid(leg.get("mid") or leg.get("market_id"))),
            "odds": odds, "p_mkt": _first(v.get("p_mkt"), leg.get("p_mkt"), leg.get("fair")),
            "p_hat": _first(v.get("p_hat"), leg.get("p_hat"), leg.get("p")),
            "p_power": _first(v.get("p_power"), leg.get("p_power")),
            "p_shin": _first(v.get("p_shin"), leg.get("p_shin")),
            "p_push": _first(v.get("p_push"), leg.get("push")),
            "outcome": OUT.get(grade.outcome) if grade else None,
            "close_book": BOOK if cf is not None else None, "close_fair": cf,
            "clv": odds * cf - 1 if cf is not None and odds else None,
            "fd_present": bool(fd), "slips": sorted(set(leg["slips"])),
            "x12": (leg.get("book_as") or {}).get("market_name") == "1X2" and
                   str((leg.get("book_as") or {}).get("selection_desc") or "").lower() or None,
            "fd": fd_subset(fd)})
    got = {k: v for k, v in fdx.refusals.items() if k not in before}
    if got:  # one summary line per day, never one per event
        note(f"v6_shadow {d}: football-data {F.format_refusals(F.refusal_summary(got))}")
    return rows


def merge(old, new):
    """Rows by (date, eventId, type_key); an existing row only gains a missing outcome or closing price."""
    by = {(r["date"], r["eventId"], r["type_key"]): r for r in old}
    for r in new:
        k = (r["date"], r["eventId"], r["type_key"])
        o = by.get(k)
        if o is None or (o.get("outcome") is None and r["outcome"] is not None) \
                or (o.get("close_fair") is None and r["close_fair"] is not None):
            by[k] = r
    return [by[k] for k in sorted(by)]


def read_rows(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("date") and r.get("eventId") and r.get("type_key"):
                    rows.append(r)
    except OSError:
        pass
    return rows


def write_rows(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def run(data_root, dates, note=print):
    out = Path(data_root) / "learning" / "v6_shadow.jsonl"
    fdx, new = FdIndex(data_root), []
    for d in dates:
        try:
            new += rows_for_day(d, data_root, fdx, note)
        except Exception as e:  # fail-open: one bad day never stops the others
            note(f"v6_shadow {d}: skipped ({type(e).__name__}: {e})")
    rows = merge(read_rows(out), new)
    if new:
        write_rows(out, rows)
    return len(new), len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--data-root", default=str(Path(__file__).resolve().parent.parent / ".tmp"))
    ap.add_argument("--dates", help="e.g. D-1..D-8 (D = today, Lagos time) or 2026-11-01..2026-11-08")
    ap.add_argument("--date", action="append", default=[], help="one YYYY-MM-DD; repeatable")
    a = ap.parse_args(argv)
    dates = sorted(set(parse_dates(a.dates) + [date.fromisoformat(x).isoformat() for x in a.date]))
    n, total = run(a.data_root, dates)
    print(f"v6_shadow: {n} rows built for {len(dates)} days, {total} rows in the log")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
