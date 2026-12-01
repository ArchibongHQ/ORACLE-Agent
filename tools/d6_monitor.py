"""D6 shadow monitor: cards, fixture congestion and injuries (owner decision D6, 30 Nov 2026).

Owner decision: "log cards / congestion / injuries would-be effect for 3 days including 29 Nov, and enable whichever
shows an effect after 1 Dec 2026". The story selector (tools/hfpts_story_market) already READS all three, but they
barely move the pick:
    cards       expected bookings (cards_mu, with the referee's card rate) only tell a separate CARDS_HIGH story for
                the bookings slip; they never touch the goals estimate or the main pick.
    congestion  a favourite at rotation risk has its dominance / to-nil story strength x0.80 (ROTATION_SCALE) and the
                side score gets a 0.5 vote; rest days are shown as a caveat only.
    injuries    hfpts_availability moves each side's expected goals by at most +-10% (usually 0-6%), and the side
                score gets a 0.75 vote; the count of players out is shown only.

This module works out, per fixture, what each factor WOULD do at a defined strength and logs it next to the live
pick. Nothing changes the live pick unless the owner turns a switch on (ORACLE_D6_CARDS / ORACLE_D6_CONGESTION /
ORACLE_D6_INJURIES = on; all default OFF).

Flag rules (is the factor "present" on this fixture?):
    cards       expected bookings >= 1.15 x the league's bookings average (CARDS_FLAG_LG), or the referee's card
                factor >= 1.15 (CARDS_FLAG_REF).
    congestion  either side at rotation risk (true / high), or on <= 3 days' rest (CONG_REST_DAYS), or its
                congestion block says "congested".
    injuries    either side has >= 2 players listed definitely out (INJ_OUT_MIN: out / suspended / missing fixture),
                or a key player out (a usual starter missing, or the top scorer listed out).

Would-be rules (what the factor does to the expected goals when applied):
    cards       a card-heavy game is a stop-start game: both sides' expected goals x (1 - 0.05) (CARDS_GOALS_DAMP).
                Also logged: the bookings Over pick the selector would add (extra_pick), graded on its own.
    congestion  each congested side's expected goals x (1 - 0.10) (CONG_DAMP): a rotated XI scores less.
    injuries    each side's expected goals x (1 - 0.10 per key player out), at most -0.25 (INJ_PER_KEY, INJ_CAP).
                Key players = usual starters missing (+ the top scorer when listed out); without starter data, the
                players listed definitely out.
    Then the LIVE pick's chance of winning is recomputed (independent Poisson goals, graded by the production
    settlement rules over every score). If it falls by >= 5 points (CHANGE_PTS) the factor would change the pick:
    a goals Over/Under flips to the other side of the same line when that is priced ("flip"), anything else is
    dropped (no bet, "drop"). A rise of >= 5 points is logged as "strengthen" (pick unchanged).

Files (under .tmp/oracle-store/, or $ORACLE_D6_STORE, else $ORACLE_D1_STORE):
    d6_log_<YYYY-MM-DD>.jsonl   one line per fixture per run, append-only; the last line per fixture and date wins.
    d6_state.json               last verdicts.
    d6_report.md                plain-English report for the owner.

Verdict per factor (evaluate(), run daily by the worker's learning loop; never switches anything on):
    insufficient   fewer than the 3 required logged days (29 Nov, 30 Nov, 1 Dec) or < 30 flagged graded fixtures.
    shows-effect   flagged fixtures' live pick hit rate is >= 5 points below unflagged fixtures' (EFFECT_PTS) AND the
                   would-be pick is not worse (its flat return >= the live pick's on the fixtures where they differ,
                   with at least one such fixture graded).
    no-effect      anything else.

CLI: python -m tools.d6_monitor [--now ISO] [--store DIR] [--results-dir DIR]
     python -m tools.d6_monitor --backfill 2026-11-29 2026-11-30 [--data-root DIR] [--store DIR]
"""
from __future__ import annotations

import argparse
import glob
import gzip
import json
import math
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FACTORS = ("cards", "congestion", "injuries")
SWITCH = {"cards": "ORACLE_D6_CARDS", "congestion": "ORACLE_D6_CONGESTION", "injuries": "ORACLE_D6_INJURIES"}
REQUIRED_DATES = ("2026-11-29", "2026-11-30", "2026-12-01")
MIN_FLAGGED = 30
EFFECT_PTS = 0.05

# flag rules
CARDS_FLAG_LG = 1.15
CARDS_FLAG_REF = 1.15
CONG_REST_DAYS = 3
INJ_OUT_MIN = 2
OUT_TYPES = {"out", "suspended", "missing fixture"}
ROTATION_ON = (True, "high", "High", "true")
# would-be rules
CARDS_GOALS_DAMP = 0.05
CONG_DAMP = 0.10
INJ_PER_KEY = 0.10
INJ_CAP = 0.25
CHANGE_PTS = 0.05
GRID_MAX = 9                  # full-time scores 0..8 a side
TOTAL_ODDS_KEYS = {1.5: "ou15", 2.5: "ou25", 3.5: "ou35"}


def store_dir():
    return Path(os.environ.get("ORACLE_D6_STORE") or os.environ.get("ORACLE_D1_STORE") or ROOT / ".tmp" / "oracle-store")


def _now():
    return datetime.now(UTC)


def _iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def switch_on(factor):
    """ORACLE_D6_<FACTOR>=on applies that factor's would-be rule to the live pick. Default OFF."""
    return str(os.environ.get(SWITCH[factor]) or "").strip().lower() in ("on", "1", "true", "yes")


# ------------------------------------------------------------------ flag rules
def cards_flag(cards_mu, cards_league, ref_factor):
    """(flagged, reason): expected bookings >= 1.15 x league average, or referee card factor >= 1.15."""
    cm, lg, rf = _f(cards_mu), _f(cards_league), _f(ref_factor)
    why = []
    if cm is not None and lg and cm >= CARDS_FLAG_LG * lg:
        why.append(f"expected bookings {cm:.1f} v league {lg:.1f}")
    if rf is not None and rf >= CARDS_FLAG_REF:
        why.append(f"referee card rate x{rf:.2f}")
    return bool(why), "; ".join(why) or None


def congestion_sides(event):
    """{side: reason} for each side at rotation risk, on <= 3 days' rest, or whose block says 'congested'."""
    cg = ((event or {}).get("stats") or {}).get("congestion") or {}
    out = {}
    for sd in ("home", "away"):
        b = cg.get(sd) if isinstance(cg, dict) else None
        if not isinstance(b, dict):
            continue
        why = []
        if b.get("rotation_risk") in ROTATION_ON:
            why.append("rotation risk")
        rd = _f(b.get("rest_days"))
        if rd is not None and rd <= CONG_REST_DAYS:
            why.append(f"{rd:g} days' rest")
        if any(isinstance(v, str) and "congest" in v.lower() for v in b.values()):
            why.append("congested schedule")
        if why:
            out[sd] = ", ".join(why)
    return out


def _out_players(event, sd):
    li = ((event or {}).get("liveInjuries") or {}).get(sd) if isinstance((event or {}).get("liveInjuries"), dict) else None
    if not isinstance(li, dict):
        return None
    pl = li.get("players")
    if isinstance(pl, list):
        return sum(1 for p in pl if isinstance(p, dict) and str(p.get("type") or "").strip().lower() in OUT_TYPES)
    return int(_f(li.get("count")) or 0) if li.get("count") is not None else None


def injury_sides(event):
    """{side: {"out", "key", "why"}}: sides with >= 2 players listed definitely out or a key player out; `key` = the
    key players counted by the would-be rule."""
    from tools import hfpts_availability as AV
    out = {}
    for sd in ("home", "away"):
        n_out = _out_players(event, sd)
        si = AV.side_inputs(event or {}, sd)
        starters = si.get("missing_usual_starters")
        top = bool(si.get("missing_top_scorer"))
        if starters is not None:
            key = starters + (1 if top and not starters else 0)
        else:
            key = (1 if top else 0) or (n_out or 0)
        why = []
        if n_out is not None and n_out >= INJ_OUT_MIN:
            why.append(f"{n_out} listed out")
        if starters:
            why.append(f"{starters} usual starter(s) missing")
        if top:
            why.append("top scorer out")
        if why:
            out[sd] = {"out": n_out, "key": int(key), "why": ", ".join(why)}
    return out


# ------------------------------------------------------------------ would-be rules
def adjusted_mu(factor, mu_h, mu_a, info):
    """(mu_home, mu_away) after the factor's would-be rule. `info` = the factor's flag detail (see flags_of)."""
    if not info.get("flagged"):
        return mu_h, mu_a
    if factor == "cards":
        k = 1 - CARDS_GOALS_DAMP
        return mu_h * k, mu_a * k
    if factor == "congestion":
        sides = info.get("sides") or {}
        return (mu_h * (1 - CONG_DAMP) if "home" in sides else mu_h,
                mu_a * (1 - CONG_DAMP) if "away" in sides else mu_a)
    if factor == "injuries":
        sides = info.get("sides") or {}
        cut = {sd: min(INJ_CAP, INJ_PER_KEY * int((sides.get(sd) or {}).get("key") or 0)) for sd in ("home", "away")}
        return mu_h * (1 - cut["home"]), mu_a * (1 - cut["away"])
    return mu_h, mu_a


def _pois(k, mu):
    return math.exp(-mu) * mu ** k / math.factorial(k)


def p_win(book_as, odds, mu_h, mu_a, s1=0.45):
    """Chance the selection wins (a half-win counts half) under independent Poisson goals, graded by the production
    settlement rules (tools/settlement/book_as_grade) over every score; None when a score cannot settle it (corners,
    bookings, ...). Half markets use a first-half share s1."""
    if not book_as or not book_as.get("market_name") or mu_h is None or mu_a is None:
        return None
    from tools.settlement.book_as_grade import grade_book_as
    from tools.settlement.grading import MatchResult

    def run(cells):
        p = 0.0
        for (h, a, h1, a1), w in cells:
            g, _ = grade_book_as(book_as, MatchResult(h, a, h1, a1), odds)
            if g is None:
                return None
            o = str(g.outcome).replace("_", "-")
            p += w * (1.0 if o == "win" else 0.5 if o == "half-win" else 0.0)
        return p
    ft = [((h, a, None, None), _pois(h, mu_h) * _pois(a, mu_a)) for h in range(GRID_MAX) for a in range(GRID_MAX)]
    p = run([c for c in ft if c[1] > 1e-6])
    if p is not None:
        return p
    m = 5
    h1s, a1s = [_pois(i, mu_h * s1) for i in range(m)], [_pois(i, mu_a * s1) for i in range(m)]
    h2s, a2s = [_pois(i, mu_h * (1 - s1)) for i in range(m)], [_pois(i, mu_a * (1 - s1)) for i in range(m)]
    cells = [((x1 + x2, y1 + y2, x1, y1), h1s[x1] * a1s[y1] * h2s[x2] * a2s[y2])
             for x1 in range(m) for y1 in range(m) for x2 in range(m) for y2 in range(m)]
    return run([c for c in cells if c[1] > 1e-6])


def _pick(leg):
    if not leg:
        return None
    ba = leg.get("book_as")
    return {"key": leg.get("key"), "selection": leg.get("selection"), "market": (ba or {}).get("market_name"),
            "odds": _f(leg.get("odds")), "book_as": ({k: ba.get(k) for k in ("market_name", "specifier", "selection_desc")}
                                                     if isinstance(ba, dict) else None),
            "story_name": leg.get("story_name")}


def flip_pick(pick, rows=None, event=None):
    """The other side of a goals Over/Under pick on the same line ('18|O|2.5' -> '18|U|2.5'), priced from the engine's
    rows or the event's own totals odds; None when it is not a full-time goals total or has no price."""
    k = str((pick or {}).get("key") or "").split("|")
    if len(k) != 3 or k[0] != "18" or k[1] not in ("O", "U"):
        return None
    key = f"18|{'U' if k[1] == 'O' else 'O'}|{k[2]}"
    for r in rows or []:
        if r.get("key") == key and r.get("book_as") and _f(r.get("odds")):
            return _pick(r)
    line = _f(k[2])
    ou = ((event or {}).get("odds") or {}).get(TOTAL_ODDS_KEYS.get(line, "")) or {}
    odds = _f(ou.get("under" if k[1] == "O" else "over"))
    if not odds or odds <= 1:
        return None
    from tools.hfpts_routing import book_as_of_key
    return {"key": key, "selection": f"{'Under' if k[1] == 'O' else 'Over'} {k[2]} Goals", "market": "Over/Under",
            "odds": odds, "book_as": book_as_of_key(key), "story_name": (pick or {}).get("story_name")}


def would_be(pick, mu_h, mu_a, mu2_h, mu2_a, rows=None, event=None):
    """{"action", "p_before", "p_after", "pick"}: what the live pick becomes when the expected goals move from
    (mu_h, mu_a) to (mu2_h, mu2_a). action: same / strengthen / flip / drop / n/a (pick not settled by goals)."""
    if not pick or (mu_h, mu_a) == (mu2_h, mu2_a):
        return {"action": "same" if pick else "n/a", "p_before": None, "p_after": None, "pick": pick}
    p0 = p_win(pick.get("book_as"), pick.get("odds"), mu_h, mu_a)
    p1 = p_win(pick.get("book_as"), pick.get("odds"), mu2_h, mu2_a)
    if p0 is None or p1 is None:
        return {"action": "n/a", "p_before": p0, "p_after": p1, "pick": pick}
    out = {"p_before": round(p0, 4), "p_after": round(p1, 4)}
    if p1 <= p0 - CHANGE_PTS + 1e-12:
        fl = flip_pick(pick, rows, event)
        return dict(out, action="flip" if fl else "drop", pick=fl)
    return dict(out, action="strengthen" if p1 >= p0 + CHANGE_PTS - 1e-12 else "same", pick=pick)


def flags_of(event, cards):
    """{factor: {"flagged", "why", ("sides")}} for one fixture. `cards` = hfpts_story_market._cards_estimate output."""
    cf, cwhy = cards_flag((cards or {}).get("cards_mu"), (cards or {}).get("cards_league"), (cards or {}).get("ref_factor"))
    cg = congestion_sides(event)
    inj = injury_sides(event)
    return {
        "cards": {"flagged": cf, "why": cwhy, "cards_mu": _f((cards or {}).get("cards_mu")),
                  "cards_league": _f((cards or {}).get("cards_league")), "ref_factor": _f((cards or {}).get("ref_factor"))},
        "congestion": {"flagged": bool(cg), "why": "; ".join(f"{s}: {w}" for s, w in cg.items()) or None, "sides": cg},
        "injuries": {"flagged": bool(inj), "why": "; ".join(f"{s}: {v['why']}" for s, v in inj.items()) or None,
                     "sides": inj},
    }


def _cards_pick(rows, cards_mu):
    if cards_mu is None or not rows:
        return None
    from tools import hfpts_story_market as SM
    return _pick(SM._pick_bookings_over(rows, cards_mu))


def record(event, mu_h, mu_a, cards, live_leg=None, rows=None, date=None, source="live", now=None):
    """One log row: the live pick, each factor's flag and would-be pick."""
    now = now or _now()
    live = _pick(live_leg)
    fl = flags_of(event, cards)
    factors = {}
    for f in FACTORS:
        info = fl[f]
        m2 = adjusted_mu(f, mu_h, mu_a, info)
        wb = would_be(live, mu_h, mu_a, *m2, rows=rows, event=event) if info["flagged"] and mu_h is not None \
            else {"action": "none", "pick": live}
        row = {k: v for k, v in info.items()}
        row["would"] = dict(wb, mu_home=round(m2[0], 4) if m2[0] is not None else None,
                            mu_away=round(m2[1], 4) if m2[1] is not None else None)
        if f == "cards" and info["flagged"]:
            cp = _cards_pick(rows, info.get("cards_mu"))
            if cp and (live or {}).get("key") != cp.get("key"):
                row["extra_pick"] = cp
        factors[f] = row
    return {"logged_at": _iso(now), "date": date or now.strftime("%Y-%m-%d"), "source": source,
            "eventId": str(event.get("eventId")), "home": event.get("home"), "away": event.get("away"),
            "league": event.get("league"), "kickoff_utc": event.get("kickoff_utc"),
            "mu_home": _f(mu_h), "mu_away": _f(mu_a),
            "mu_total": (mu_h + mu_a) if mu_h is not None and mu_a is not None else None,
            "live": live, "factors": factors}


def append(rows, store=None):
    store = Path(store or store_dir())
    store.mkdir(parents=True, exist_ok=True)
    by = {}
    for r in rows:
        by.setdefault(r["date"], []).append(json.dumps(r, ensure_ascii=False))
    for d, lines in by.items():
        with open(store / f"d6_log_{d}.jsonl", "a", encoding="utf-8", newline="") as f:
            f.write("\n".join(lines) + "\n")


# ------------------------------------------------------------------ live hook + switches
def apply_switches(an, rec, rows=None):
    """Apply every switched-on factor's would-be rule to an["chosen"] (combined expected-goals change, one re-test).
    Returns the action taken ("same" when nothing changes). Default OFF: no switch on = no-op."""
    on = [f for f in FACTORS if switch_on(f) and rec["factors"][f]["flagged"]]
    live = rec.get("live")
    if not on or not live or rec.get("mu_home") is None:
        return "same"
    mh, ma = rec["mu_home"], rec["mu_away"]
    for f in on:
        mh, ma = adjusted_mu(f, mh, ma, rec["factors"][f])
    wb = would_be(live, rec["mu_home"], rec["mu_away"], mh, ma, rows=rows, event={"odds": rec.get("_odds") or {}})
    old = an.get("chosen")
    names = ", ".join(SWITCH[f] for f in on)
    if wb["action"] == "drop":
        an["chosen"] = None
        an["no_bet_reason"] = (f"D6 ({names}): the pick's chance falls {wb['p_before']:.0%} -> {wb['p_after']:.0%} "
                               "with the factor applied, and it has no priced opposite")
    elif wb["action"] == "flip":
        row = next((r for r in rows or [] if r.get("key") == wb["pick"]["key"]), None)
        new = dict(row or {}, **{k: v for k, v in wb["pick"].items() if k not in ("market", "story_name")})
        note = (f" D6 ({names}): with the factor applied the chance of {live['selection']} falls "
                f"{wb['p_before']:.0%} -> {wb['p_after']:.0%}, so the other side of the line is taken.")
        an["chosen"] = dict(old, **new, rationale=str(old.get("rationale") or "") + note,
                            chosen_by=f"{old.get('chosen_by')} - D6 flip", d6_from=live.get("selection"))
    else:
        return wb["action"]
    if an.get("best_leg") is old:
        an["best_leg"] = an["chosen"]
    return wb["action"]


def on_fixture(event, an, c, legs, now=None, store=None):
    """Called by hfpts_story_market.apply_to_analysis after the pick is made: log the three factors' would-be effect
    (shadow) and apply any switched-on factor. A fixture that has already kicked off is not logged (replays)."""
    now = now or _now()
    cards = {k: c.get(k) for k in ("cards_mu", "cards_league", "ref_factor")}
    rec = record(event, c.get("mu_home"), c.get("mu_away"), cards, an.get("chosen"), rows=legs, now=now)
    rec["_odds"] = (event or {}).get("odds") or {}
    action = apply_switches(an, rec, legs)
    rec.pop("_odds", None)
    if action in ("flip", "drop"):
        rec["applied"] = action
    ko = event.get("kickoff_utc")
    if ko and datetime.fromisoformat(str(ko).replace("Z", "+00:00")) <= now:
        return rec
    append([rec], store)
    return rec


# ------------------------------------------------------------------ backfill
def _sidecar(archive_dir, date):
    p = Path(archive_dir) / f"sportybet_{date}.json.gz"
    if not p.exists():
        snaps = sorted(glob.glob(str(Path(archive_dir) / f"sportybet_{date}_*.json.gz")))
        if not snaps:
            return {}
        p = Path(snaps[-1])
    with gzip.open(p, "rt", encoding="utf-8") as f:
        d = json.load(f)
    evs = d.get("events") if isinstance(d, dict) else d
    return {str(e.get("eventId")): e for e in evs or []}


def _mu_of(entry):
    m = re.match(r"\s*([\d.]+)\s*\+\s*([\d.]+)", str((entry.get("key_data") or {}).get("Expected goals") or ""))
    return (float(m.group(1)), float(m.group(2))) if m else (None, None)


def backfill(dates, data_root=None, store=None):
    """Rebuild the log for past slates from the story board json (picks, expected goals), the archived sidecar (raw
    blocks, totals odds) and the method json (each pick's book_as). Earlier backfill rows of those dates are
    superseded (last row wins). Returns {date: {"fixtures", "flagged": {factor: n}, "changed": {factor: n}}}."""
    from tools import hfpts_story_market as SM
    root = Path(data_root or ROOT / ".tmp")
    out = {}
    for date in dates:
        bp = root / "oracle_engine" / f"story_board_{date}.json"
        if not bp.exists():
            out[date] = {"fixtures": 0, "error": f"no {bp.name}"}
            continue
        with open(bp, encoding="utf-8") as f:
            board = json.load(f)
        events = _sidecar(root / "fixtures" / "archive", date)
        cands = {}
        mp = root / "oracle_engine" / f"method_{date}.json"
        if mp.exists():
            with open(mp, encoding="utf-8") as f:
                for r in json.load(f).get("records") or []:
                    cands[str(r.get("eventId"))] = r.get("candidates") or []
        now = datetime.fromisoformat(str(board.get("generated_at") or f"{date}T12:00:00+00:00").replace("Z", "+00:00"))
        rows = []
        for fam in board.get("families") or []:
            for e in fam.get("fixtures") or []:
                eid = str(e.get("eventId"))
                ev = dict(events.get(eid) or {}, eventId=eid, home=e.get("home"), away=e.get("away"),
                          league=e.get("league"), kickoff_utc=e.get("kickoff_utc"))
                rws = cands.get(eid) or []
                leg = next((r for r in rws if r.get("key") == e.get("key")), None)
                if leg is None:
                    from tools.hfpts_routing import _MN, book_as_of_key
                    ba = book_as_of_key(e["key"]) if str(e.get("key") or "").split("|")[0] in _MN else None
                    leg = {"key": e.get("key"), "selection": e.get("selection"), "book_as": ba, "odds": e.get("odds")}
                leg = dict(leg, story_name=e.get("story"), odds=e.get("odds"))
                try:
                    cards = SM._cards_estimate(SM.blocks(ev)) if ev.get("stats") else {}
                except Exception:  # noqa: BLE001 - a block that cannot be read is no flag, never a guess
                    cards = {}
                mh, ma = _mu_of(e)
                rows.append(record(ev, mh, ma, cards, leg, rows=rws, date=date, source="backfill", now=now))
        append(rows, store)
        out[date] = {"fixtures": len(rows),
                     "flagged": {f: sum(1 for r in rows if r["factors"][f]["flagged"]) for f in FACTORS},
                     "changed": {f: sum(1 for r in rows if r["factors"][f]["would"]["action"] in ("flip", "drop"))
                                 for f in FACTORS}}
    return out


# ------------------------------------------------------------------ evaluation
def load_log(store):
    """{(date, eventId): row} - the last row per fixture and slate date."""
    out = {}
    for p in sorted(glob.glob(str(Path(store) / "d6_log_*.jsonl"))):
        with open(p, encoding="utf-8") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                    out[(r["date"], r["eventId"])] = r
                except (ValueError, KeyError, TypeError):
                    continue
    return out


def _agg(graded):
    from tools.d1_monitor import _agg as agg
    return agg(graded)


def compare(rows, results):
    """Per factor: live pick flagged v unflagged, the would-be pick where it differs, goals actual v expected."""
    from tools.d1_monitor import grade
    out = {}
    for f in FACTORS:
        fl, un, live_d, wb_d, extra = [], [], [], [], []
        gerr = {"flagged": [], "unflagged": []}
        n_diff = 0
        for r in rows:
            res = results.get(r.get("eventId"))
            info = (r.get("factors") or {}).get(f) or {}
            flagged = bool(info.get("flagged"))
            if res and r.get("mu_total") is not None:
                gerr["flagged" if flagged else "unflagged"].append(
                    res["home_goals"] + res["away_goals"] - r["mu_total"])
            g = grade(r.get("live"), res)
            if g[0]:
                (fl if flagged else un).append(g)
            wb = info.get("would") or {}
            if flagged and wb.get("action") in ("flip", "drop") and g[0]:
                n_diff += 1
                live_d.append(g)
                if wb["action"] == "drop":
                    wb_d.append(("skip", 1.0))       # not staked: no profit, no loss
                else:
                    gw = grade(wb.get("pick"), res)
                    wb_d.append(gw if gw[0] else ("skip", 1.0))
            if info.get("extra_pick"):
                ge = grade(info["extra_pick"], res)
                if ge[0]:
                    extra.append(ge)
        wb_staked = [x for x in wb_d if x[0] != "skip"]
        out[f] = {"flagged": _agg(fl), "unflagged": _agg(un), "differ_n": n_diff, "live_differ": _agg(live_d),
                  "would_differ": dict(_agg(wb_staked),
                                       roi=(sum(m - 1 for o, m in wb_d) / len(wb_d)) if wb_d else None,
                                       n=len(wb_d), dropped=sum(1 for x in wb_d if x[0] == "skip")),
                  "extra": _agg(extra),
                  "goals_err": {k: (sum(v) / len(v) if v else None, len(v)) for k, v in gerr.items()}}
    return out


def decide(cmp_f, dates_logged):
    """(verdict, reason) for one factor (module docstring rules)."""
    missing = [d for d in REQUIRED_DATES if d not in dates_logged]
    n = cmp_f["flagged"]["n"]
    if missing:
        return "insufficient", f"waiting for the logged days {', '.join(missing)}; {n} flagged graded so far"
    if n < MIN_FLAGGED:
        return "insufficient", f"only {n} flagged graded fixtures (need {MIN_FLAGGED})"
    fh, uh = cmp_f["flagged"]["hit"], cmp_f["unflagged"]["hit"]
    if fh is None or uh is None:
        return "insufficient", "no hit rate to compare"
    gap = uh - fh
    lr, wr = cmp_f["live_differ"]["roi"], cmp_f["would_differ"]["roi"]
    if gap >= EFFECT_PTS - 1e-12:
        if not cmp_f["differ_n"]:
            return "no-effect", (f"flagged picks hit {fh:.1%} v {uh:.1%} unflagged, but the would-be rule changes no "
                                 "graded pick, so switching it on would not help")
        if wr is not None and lr is not None and wr >= lr:
            return "shows-effect", (f"flagged picks hit {fh:.1%} v {uh:.1%} unflagged ({gap:+.1%} worse); where the "
                                    f"rule changes the pick ({cmp_f['differ_n']}) it returns {wr:+.1%} v the live "
                                    f"pick's {lr:+.1%}")
        return "no-effect", (f"flagged picks hit {fh:.1%} v {uh:.1%} unflagged, but the would-be pick did worse "
                             f"({_roi(wr)} v {_roi(lr)})")
    return "no-effect", f"flagged picks hit {fh:.1%} v {uh:.1%} unflagged (gap under {EFFECT_PTS:.0%})"


def _pct(x):
    return "-" if x is None else f"{x:.1%}"


def _roi(x):
    return "-" if x is None else f"{x:+.1%}"


LABEL = {"cards": "Cards (bookings and referee)", "congestion": "Fixture congestion (rest and rotation)",
         "injuries": "Injuries and suspensions"}
RULE_TEXT = {
    "cards": (f"flagged when expected bookings are at least {CARDS_FLAG_LG:.2f} x the league average or the referee "
              f"shows {CARDS_FLAG_REF:.2f} x the usual cards; would-be: both sides' expected goals cut "
              f"{CARDS_GOALS_DAMP:.0%} (a stop-start game)"),
    "congestion": (f"flagged when a side may rotate, has {CONG_REST_DAYS} days' rest or fewer, or its schedule is "
                   f"marked congested; would-be: that side's expected goals cut {CONG_DAMP:.0%}"),
    "injuries": (f"flagged when a side has {INJ_OUT_MIN}+ players listed out or a key player out; would-be: that "
                 f"side's expected goals cut {INJ_PER_KEY:.0%} per key player out, at most {INJ_CAP:.0%}"),
}


def report_md(cmp, verdicts, dates_logged, now):
    lines = ["# D6 shadow monitor - cards, congestion, injuries", "",
             f"Checked {_iso(now)}. Logged slate days: {', '.join(sorted(dates_logged)) or 'none yet'}. "
             "Nothing here changes the live picks; each factor is switched on only by the owner.", "",
             "How to read this: for every fixture on the board we note whether each factor is present ('flagged'), "
             "then grade the live pick against the final score. 'Hit' = share of settled picks that won (refunds left "
             "out). 'Return' = profit per 1-unit stake. The 'would-be' pick is what the pick becomes if the factor "
             f"were applied: when the pick's chance of winning falls by {CHANGE_PTS * 100:.0f} percentage points or more, a goals "
             "Over/Under switches to the other side of the line, anything else is dropped (no bet, counted as zero "
             "return).", ""]
    recs = []
    for f in FACTORS:
        c, (v, why) = cmp[f], verdicts[f]
        lines += [f"## {LABEL[f]} - **{v}**", "", f"{why}.", "", f"Rule: {RULE_TEXT[f]}.", "",
                  "| Fixtures | Picks graded | Hit | Return |", "|---|---|---|---|",
                  f"| Factor present | {c['flagged']['n']} | {_pct(c['flagged']['hit'])} | {_roi(c['flagged']['roi'])} |",
                  f"| Factor absent | {c['unflagged']['n']} | {_pct(c['unflagged']['hit'])} | {_roi(c['unflagged']['roi'])} |",
                  f"| Live pick where the rule would change it | {c['live_differ']['n']} | {_pct(c['live_differ']['hit'])} | {_roi(c['live_differ']['roi'])} |",
                  f"| Would-be pick there ({c['would_differ']['dropped']} dropped) | {c['would_differ']['n']} | "
                  f"{_pct(c['would_differ']['hit'])} | {_roi(c['would_differ']['roi'])} |"]
        if f == "cards":
            lines.append(f"| Extra bookings Over pick (graded alone) | {c['extra']['n']} | {_pct(c['extra']['hit'])} | "
                         f"{_roi(c['extra']['roi'])} |")
        ge = c["goals_err"]
        lines += ["", "Goals scored minus goals expected (positive = more goals than we expected): factor present "
                  f"{_err(ge['flagged'])}, absent {_err(ge['unflagged'])}."]
        lines.append("")
        if v == "shows-effect":
            recs.append(f"{LABEL[f]}: set {SWITCH[f]}=on in .env and restart the worker")
    lines += ["## Recommendation after 1 Dec 2026", ""]
    lines += ([f"- Enable {r}." for r in recs] if recs else
              ["- No factor has shown an effect yet: leave ORACLE_D6_CARDS, ORACLE_D6_CONGESTION and "
               "ORACLE_D6_INJURIES off."])
    lines += ["", f"Rules: a verdict needs the logged days {', '.join(REQUIRED_DATES)} and at least {MIN_FLAGGED} "
              f"graded picks with the factor present. 'shows-effect' = those picks hit at least {EFFECT_PTS * 100:.0f} "
              "percentage points less often than the rest AND the would-be pick returned at least as much where it differs. "
              "Switch names take 'on' / 'off'; all are off by default."]
    return "\n".join(lines) + "\n"


def _err(x):
    m, n = x
    return "-" if m is None else f"{m:+.2f} goals per game over {n}"


def evaluate(now=None, store=None, results_dir=None):
    """Grade every logged fixture, write d6_state.json and d6_report.md. Never switches anything on."""
    from tools.d1_monitor import load_results
    now = now or _now()
    store = Path(store or store_dir())
    log = load_log(store)
    rows = list(log.values())
    dates = {d for d, _ in log}
    cmp = compare(rows, load_results(Path(results_dir or ROOT / ".tmp" / "results")))
    verdicts = {f: decide(cmp[f], dates) for f in FACTORS}
    store.mkdir(parents=True, exist_ok=True)
    st = {"checked_at": _iso(now), "dates_logged": sorted(dates),
          "verdicts": {f: {"verdict": v, "reason": r, "switch": SWITCH[f], "switch_on": switch_on(f)}
                       for f, (v, r) in verdicts.items()}}
    tmp = store / "d6_state.json.tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, store / "d6_state.json")
    with open(store / "d6_report.md", "w", encoding="utf-8", newline="") as f:
        f.write(report_md(cmp, verdicts, dates, now))
    return {"verdicts": verdicts, "compare": cmp, "dates": sorted(dates)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--now")
    ap.add_argument("--store")
    ap.add_argument("--results-dir")
    ap.add_argument("--data-root", help="the .tmp folder holding oracle_engine/ and fixtures/archive/ (backfill)")
    ap.add_argument("--backfill", nargs="+", metavar="DATE")
    a = ap.parse_args(argv)
    if a.backfill:
        r = backfill(a.backfill, a.data_root, a.store)
        for d, s in r.items():
            print(f"[d6-monitor] backfill {d}: {json.dumps(s)}")
        return 0
    r = evaluate(datetime.fromisoformat(a.now) if a.now else None, a.store, a.results_dir)
    print("[d6-monitor] " + "; ".join(f"{f}={v}" for f, (v, _) in r["verdicts"].items())
          + f" (days logged: {', '.join(r['dates']) or 'none'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
