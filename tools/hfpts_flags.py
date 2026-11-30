"""Green flags, data chance and data richness for one leg (plan section 9, "Top best score").

For a leg (one outcome of one market at its offered price) this module answers, from that morning's
snapshot only:
  d       - the "data chance": how often this exact outcome would have won judging by the scraped numbers
            (each source shrunk by its sample size, then a weighted mean);
  r       - "data richness" 0..1: how much real data stands behind d (0 = no stats);
  flags   - one row per independent signal with its hit rate, the leg's break-even chance (1 / odds),
            whether it agrees (rate >= break-even) and whether it is a red flag (rate 15+ points below);
  n_agree / n_red - counts over the signals that take part in the rule ("counted").

Every hit rate is produced by grading this leg on past scores, so a flag always speaks about THIS market
and line: each side's recent matches are replayed with that side in today's role (home side as home, away
side as away), goal averages / xG go through an independent-Poisson score grid, and so on.

Signals (name -> source in the snapshot):
  recent5          each side's last 5 matches                      stats.recentMatchDetails
  last6_20         each side's matches 6..20                       stats.recentMatchDetails_goals_long
  home_away        home side's home matches + away side's away     (same two lists, venue-matched)
  season           season rate for this market where it exists     stats.overunder / scoringConceding / standings
  h2h              head to head, turned into today's orientation   stats.h2h.matches
  averages         Poisson grid from scoring/conceding averages    stats.goals + stats.recentGoals
  xg               Poisson grid from expected goals                event.xg
  league           league-wide rate for this market                stats.league
  corners_long     each side's per-match corner counts             stats.recentMatchDetails_long
  corners_recent   Poisson from last-5 corner averages             stats.recentCorners / recentCornersAgainst
  corners_specials Poisson from the specials block                 stats.specialsRecent
  fd_goals / fd_xg / fd_corners / fd_elo   football-data features (argument `fd`): counted, equal weight like
                   every other signal (owner 2026-11-29, superseding plan decision 23 "logged and scored first").

Measured 2026-11-13 (pattern probe: 23 graded days 2026-10-19..11-10, 4,467 fixtures; numbers in BLEND,
FLAG_LIFT and RULE_FIT below): no signal, no flag count, no richness band and no blend weight showed a
win-rate lift beyond the calibrated price chance q. The constants say so explicitly rather than pretend a
fit: BLEND["n"] is 0 (blended chance = q), every counted signal keeps equal weight inside d, and d, r and the
flags are still returned for display and for the nightly scoring that would move these numbers.

Pure: no file, network or clock access. Public: flags_for_leg, richness, blend, passes, BLEND, FLAG_WEIGHTS,
FLAG_LIFT, RULE_FIT.
"""
import math
import re
from datetime import date, datetime
from functools import lru_cache

#: Blend p = (N*q + n*r*d) / (N + n*r)  (plan section 9 item 4). Only the ratio n/N is identifiable from
#: results, so N stays at the plan's 20 "matches the price is worth" and n is the fitted part.
#:
#: FITTED 2026-11-13, and the fit is NOT inconclusive: on 132,930 graded favourite-side legs priced 1.20-3.00
#: (3,850 fixtures, 18 walk-forward days) the best n/N is 0, 95% interval [0, 0.075] -> n in [0, 1.5] at N=20.
#: The plan's starting value n=10 is outside that interval and scores measurably WORSE than the price alone
#: (log-loss +0.0012, interval [+0.0005, +0.0019]). So n = 0: the blended chance equals the calibrated price
#: chance q until a nightly refit measures a lift. `default_n` keeps the plan's unfitted starting value.
BLEND = {
    "N": 20.0,
    "n": 0.0,
    "fitted": True,
    "default_n": 10.0,
    "fit": {
        "as_of": "2026-11-13", "graded_days": 23, "walk_forward_days": 18, "first_day": "2026-10-19",
        "last_day": "2026-11-10",
        "1.20-3.00": {"legs": 132930, "fixtures": 3850, "n_over_N": 0.0, "n_over_N_ci95": [0.0, 0.075],
                      "n_at_N20_ci95": [0.0, 1.5], "default_n10_logloss_vs_price_only": 0.001216,
                      "default_n10_logloss_ci95": [0.000531, 0.001891]},
        "1.20-1.50": {"legs": 48918, "fixtures": 3801, "n_over_N": 0.0, "n_over_N_ci95": [0.0, 0.1],
                      "n_at_N20_ci95": [0.0, 2.0], "default_n10_logloss_vs_price_only": 0.001282,
                      "default_n10_logloss_ci95": [0.000552, 0.002023]},
        "1.50-3.00": {"legs": 84012, "fixtures": 3848, "n_over_N": 0.0, "n_over_N_ci95": [0.0, 0.1],
                      "n_at_N20_ci95": [0.0, 2.0], "default_n10_logloss_vs_price_only": 0.001178,
                      "default_n10_logloss_ci95": [0.000449, 0.001903]},
    },
}

#: Weight of each signal inside d. 1.0 = equal weight; 0.0 = shown on the leg but kept out of d.
#: FITTED 2026-11-13: no signal had a measured lift (see FLAG_LIFT), so none is favoured and none is dropped -
#: equal weights are the "nothing measured" value, not a fitted preference.
FLAG_WEIGHTS = {
    "recent5": 1.0, "last6_20": 1.0, "home_away": 1.0, "season": 1.0, "h2h": 1.0, "averages": 1.0, "xg": 1.0,
    "league": 1.0, "corners_long": 1.0, "corners_recent": 1.0, "corners_specials": 1.0,
    "fd_goals": 1.0, "fd_xg": 1.0, "fd_corners": 1.0, "fd_elo": 1.0,     # owner 2026-11-29: football-data counts
}

#: Measured lift per signal, band 1.20-3.00, 18 walk-forward days: (won minus q when the signal agrees) minus
#: (won minus q when it does not), in percentage points, with the fixture-clustered 95% interval. Every
#: interval covers zero. football-data signals have no graded history yet (None).
FLAG_LIFT = {
    "recent5": {"legs": 111634, "lift_pts": -0.38, "ci95": [-1.78, 1.07]},
    "last6_20": {"legs": 57059, "lift_pts": 0.04, "ci95": [-2.00, 2.07]},
    "home_away": {"legs": 81943, "lift_pts": -0.97, "ci95": [-2.55, 0.56]},
    "season": {"legs": 78179, "lift_pts": -0.61, "ci95": [-2.03, 0.85]},
    "h2h": {"legs": 64318, "lift_pts": -1.53, "ci95": [-3.42, 0.17]},
    "averages": {"legs": 117276, "lift_pts": -0.33, "ci95": [-2.01, 1.49]},
    "xg": {"legs": 113555, "lift_pts": -0.40, "ci95": [-2.17, 1.34]},
    "league": {"legs": 57708, "lift_pts": -1.29, "ci95": [-3.35, 0.73]},
    "corners_long": {"legs": 21133, "lift_pts": 0.54, "ci95": [-2.59, 3.73]},
    "corners_recent": {"legs": 21105, "lift_pts": 1.07, "ci95": [-2.53, 4.61]},
    "corners_specials": {"legs": 15669, "lift_pts": 1.75, "ci95": [-2.35, 5.92]},
    "fd_goals": None, "fd_xg": None, "fd_corners": None, "fd_elo": None,
}
#: Signals that take part in the ">= MIN_AGREE agree, none red" rule. football-data rows count too (owner 2026-11-29:
#: every acquired fixture datum is considered in the analysis).
COUNTED = frozenset({"recent5", "last6_20", "home_away", "season", "h2h", "averages", "xg", "league",
                     "corners_long", "corners_recent", "corners_specials", "fd_goals", "fd_xg", "fd_corners", "fd_elo"})
MIN_AGREE = 3            # plan section 9 item 5 (owner rule, not a fitted value)
RED_GAP = 0.15           # red flag: rate at least this far below the break-even chance (owner rule)
#: What the rule measured on the same 18 walk-forward days (won minus calibrated price chance q, percentage
#: points, fixture-clustered 95% intervals). The rule did not separate better legs from worse ones, and a daily
#: Top 40 built through it lost MORE legs than the price-only Top 40 (see slip_vs_price_only). Kept as the
#: plan defines it; these numbers are here so nobody reads the rule as proven.
RULE_FIT = {
    "as_of": "2026-11-13",
    "pass_minus_fail_won_minus_q": {"1.20-3.00": [-0.25, -1.60, 1.11], "1.20-1.50": [-0.71, -2.16, 0.69],
                                    "1.50-3.00": [0.06, -1.48, 1.64]},
    "five_plus_agree_won_minus_q": {"1.20-1.50": [-3.12, -5.20, -1.10], "1.50-3.00": [0.20, -1.65, 2.10]},
    "rich_minus_thin_won_minus_q": {"1.20-3.00": [-0.32, -1.34, 0.69]},
    "slip_vs_price_only": {"1.20-3.00": {"won_minus_q": [-3.30, -6.16, -0.33], "return_per_leg": [-4.57, -7.88, -1.10],
                                         "legs_lost_per_day": [8.6, 6.3]},
                           "1.50-3.00": {"won_minus_q": [3.67, -1.34, 8.56], "return_per_leg": [3.86, -3.39, 10.77],
                                         "legs_lost_per_day": [14.6, 14.9]}},
}
SHRINK_K = 4.0           # pseudo-matches every source is shrunk with (toward the league rate, else the price chance)
N_CAP = 20.0             # a source never counts for more than this many matches

NAME_TO_MID = {
    "1X2": "1", "Double Chance": "10", "Draw No Bet": "11", "Home No Bet": "12", "Away No Bet": "13",
    "Handicap": "16", "Corner Handicap": "165", "Over/Under": "18", "Home O/U": "19", "Away O/U": "20",
    "GG/NG": "29", "Home Team Clean Sheet": "31", "Away Team Clean Sheet": "32", "Both Halves Over X.5": "58",
    "Both Halves Under X.5": "59", "1st Half - Over/Under": "68", "2nd Half - Total": "90",
    "Corners - Over/Under": "166", "Home Team Total Corners": "900300", "Away Team Total Corners": "900301",
    "Home Team Or Over X.5": "854", "Home Team Or Under X.5": "855", "Draw Or Over X.5": "856",
    "Draw Or Under X.5": "857", "Away Team Or Over X.5": "858", "Away Team Or Under X.5": "859",
}
SUPPORTED_MIDS = frozenset(NAME_TO_MID.values())

_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?")
_PAREN = re.compile(r"\(([^)]*)\)")
_WOMEN = re.compile(r"\bWomen|Womens|Femenin|Feminine|Frauen|\bW\b|Lionesses|Ladies", re.I)
_YOUTH = re.compile(r"\bU-?(15|16|17|18|19|20|21|23)\b|Reserves?|Juvenil|Primavera|Youth|Academy|\bII\b|\bB team\b", re.I)
_YOUTH_LEAGUE = re.compile(r"\bU-?(15|16|17|18|19|20|21|23)\b|Reserves?|Juvenil|Primavera|Youth|Academy", re.I)
_FRIENDLY = re.compile(r"friendl", re.I)
GOAL_MAX, HALF_MAX, CORNER_MAX = 11, 9, 26


# ------------------------------------------------------------------ small helpers
def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _spec(sp, key):
    m = re.search(key + r"=([-+]?\d+(?:\.\d+)?)", str(sp or ""))
    return float(m.group(1)) if m else None


def _first_num(s):
    m = _NUM.search(str(s or ""))
    return float(m.group()) if m else None


def _ou(v, line, over):
    """1 win, 0 loss, -1 refund; None when the line is not a whole or half line."""
    if v is None or line is None or (line * 2) % 1 != 0:
        return None
    if v == line:
        return -1
    return int((v > line) == over)


@lru_cache(maxsize=4096)
def _grader(mid, spec, desc):
    """f(h, a, h1, a1, ch, ca) -> 1 win / 0 loss / -1 refund / None (not gradeable from these numbers).
    Same settlement rules as tools/settlement/book_as_grade (cross-checked on 15,253 real legs, 0 differences).
    None when the market is not handled here."""
    low = str(desc).lower().strip()
    if mid == "1":
        if low not in ("home", "draw", "away"):
            return None
        return lambda h, a, h1, a1, ch, ca: int({"home": h > a, "draw": h == a, "away": h < a}[low])
    if mid == "10":
        if low not in ("home or draw", "home or away", "draw or away"):
            return None
        return lambda h, a, h1, a1, ch, ca: int({"home or draw": h >= a, "home or away": h != a,
                                                 "draw or away": h <= a}[low])
    if mid == "11":
        if low not in ("home", "away"):
            return None
        return lambda h, a, h1, a1, ch, ca: -1 if h == a else int((h > a) == (low == "home"))
    if mid in ("12", "13"):
        if low not in ("home", "draw", "away"):
            return None
        void_home = mid == "12"

        def f_nobet(h, a, h1, a1, ch, ca):
            if (h > a) if void_home else (a > h):
                return -1
            return int({"home": h > a, "draw": h == a, "away": h < a}[low])
        return f_nobet
    if mid in ("16", "165"):
        m = _PAREN.search(str(desc))
        ln = _first_num(m.group(1)) if m else None
        if ln is None or (ln * 2) % 1 != 0 or not (low.startswith("home") or low.startswith("away")):
            return None
        home, corner = low.startswith("home"), mid == "165"

        def f_hcp(h, a, h1, a1, ch, ca):
            x, y = (ch, ca) if corner else (h, a)
            if x is None or y is None:
                return None
            mg = (x - y if home else y - x) + ln
            return -1 if mg == 0 else int(mg > 0)
        return f_hcp
    if mid in ("18", "19", "20", "68", "90", "166", "900300", "900301"):
        ln = _first_num(desc)
        if ln is None or not (low.startswith("over") or low.startswith("under")):
            return None
        over = low.startswith("over")

        def f_total(h, a, h1, a1, ch, ca):
            if mid == "18":
                v = h + a
            elif mid == "19":
                v = h
            elif mid == "20":
                v = a
            elif mid in ("68", "90"):
                if h1 is None or a1 is None:
                    return None
                v = h1 + a1 if mid == "68" else h + a - h1 - a1
            else:
                if ch is None or ca is None:
                    return None
                v = ch + ca if mid == "166" else (ch if mid == "900300" else ca)
            return _ou(v, ln, over)
        return f_total
    if mid == "29":
        if low not in ("yes", "no"):
            return None
        return lambda h, a, h1, a1, ch, ca: int((h > 0 and a > 0) == (low == "yes"))
    if mid in ("31", "32"):
        if low not in ("yes", "no"):
            return None
        return lambda h, a, h1, a1, ch, ca: int(((a if mid == "31" else h) == 0) == (low == "yes"))
    if mid in ("58", "59"):
        L = _spec(spec, "total")
        if L is None or low not in ("yes", "no"):
            return None
        over = mid == "58"

        def f_halves(h, a, h1, a1, ch, ca):
            if h1 is None or a1 is None:
                return None
            t1, t2 = h1 + a1, h + a - h1 - a1
            v = (t1 > L and t2 > L) if over else (t1 < L and t2 < L)
            return int(v == (low == "yes"))
        return f_halves
    if mid in ("854", "855", "856", "857", "858", "859"):
        L = _spec(spec, "total")
        if L is None or low not in ("yes", "no"):
            return None
        who = {"854": "h", "855": "h", "856": "d", "857": "d", "858": "a", "859": "a"}[mid]
        over = mid in ("854", "856", "858")

        def f_combo(h, a, h1, a1, ch, ca):
            res = (h > a) if who == "h" else ((h == a) if who == "d" else (h < a))
            tot = (h + a > L) if over else (h + a < L)
            return int((res or tot) == (low == "yes"))
        return f_combo
    return None


@lru_cache(maxsize=4096)
def _table(mid, spec, desc):
    """(kind, win cells, refund cells, symmetric) of a leg, or None. kind: 'ft' cells are (home goals, away
    goals); 'half' cells are (1st-half goals, 2nd-half goals); 'corner' cells are (home corners, away corners)."""
    f = _grader(mid, spec, desc)
    if f is None:
        return None
    if f(1, 1, None, None, None, None) is not None:
        kind, size, call = "ft", GOAL_MAX, (lambda i, j: f(i, j, None, None, None, None))
    elif f(1, 1, 1, 0, None, None) is not None:
        kind, size, call = "half", HALF_MAX, (lambda i, j: f(i + j, 0, i, 0, None, None))
    elif f(0, 0, None, None, 5, 4) is not None:
        kind, size, call = "corner", CORNER_MAX, (lambda i, j: f(0, 0, None, None, i, j))
    else:
        return None
    win, push, sym = [], [], True
    for i in range(size):
        for j in range(size):
            g = call(i, j)
            if g == 1:
                win.append((i, j))
            elif g == -1:
                push.append((i, j))
            if sym and kind == "ft" and g != call(j, i):
                sym = False
    return kind, tuple(win), tuple(push), sym and kind == "ft"


def _pois(lam, n):
    lam = max(1e-6, float(lam))
    out, t = [], math.exp(-lam)
    for k in range(n):
        out.append(t)
        t *= lam / (k + 1)
    return out


def _grid(table, lam_a, lam_b):
    """Chance the leg wins given no refund, the two counts being independent Poissons."""
    kind, win, push, _ = table
    size = {"ft": GOAL_MAX, "half": HALF_MAX, "corner": CORNER_MAX}[kind]
    pa, pb = _pois(lam_a, size), _pois(lam_b, size)
    w = sum(pa[i] * pb[j] for i, j in win)
    p = sum(pa[i] * pb[j] for i, j in push)
    return w / (1 - p) if p < 0.999 else None


def _pdate(s):
    try:
        return datetime.strptime(str(s), "%d/%m/%y").date()
    except (TypeError, ValueError):
        return None


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def _int(x, default=0):
    v = _f(x)
    return default if v is None else int(v)


def _kn(vals):
    return sum(1 for v in vals if v == 1), sum(1 for v in vals if v in (0, 1))


# ------------------------------------------------------------------ event context (shared by all legs of an event)
def _past(stats, side, cut):
    """Most-recent-first (gf, ga, 1st-half gf, 1st-half ga, venue) of one side; rows dated on/after `cut` dropped."""
    rows, seen = [], set()
    for key in ("recentMatchDetails", "recentMatchDetails_goals_long"):
        block = stats.get(key)
        for r in (block.get(side) if isinstance(block, dict) else None) or []:
            if not isinstance(r, dict):
                continue
            gf, ga, dt = _f(r.get("gf")), _f(r.get("ga")), _pdate(r.get("date"))
            if gf is None or ga is None or (dt is not None and cut is not None and dt >= cut):
                continue
            k = (r.get("date"), gf, ga)
            if k in seen:
                continue
            seen.add(k)
            h1, a1 = _f(r.get("htGf")), _f(r.get("htGa"))
            ht = h1 is not None and a1 is not None
            rows.append((dt or date(1900, 1, 1), len(rows), int(gf), int(ga), int(h1) if ht else None,
                         int(a1) if ht else None, r.get("venue")))
    rows.sort(key=lambda x: (x[0], -x[1]), reverse=True)
    return [r[2:] for r in rows]


def _corner_rows(stats, side, cut):
    block = stats.get("recentMatchDetails_long")
    out = []
    for r in (block.get(side) if isinstance(block, dict) else None) or []:
        if not isinstance(r, dict):
            continue
        cf, ca, dt = _f(r.get("cf")), _f(r.get("ca")), _pdate(r.get("date"))
        if cf is None or ca is None or (dt is not None and cut is not None and dt >= cut):
            continue
        out.append((int(cf), int(ca)))
    return out


def _pair(block, k_for, k_against, k_n, min_n=3):
    """(lambda home, lambda away, n) from per-side for/against averages, or None."""
    if not isinstance(block, dict):
        return None
    h, a = block.get("home") or {}, block.get("away") or {}
    if not isinstance(h, dict) or not isinstance(a, dict):
        return None
    v = [_f(h.get(k_for)), _f(h.get(k_against)), _f(a.get(k_for)), _f(a.get(k_against))]
    n = min(_int(h.get(k_n)), _int(a.get(k_n))) if k_n else 5
    if None in v or n < min_n:
        return None
    return (v[0] + v[3]) / 2, (v[2] + v[1]) / 2, n


def _is_non_senior(event, stats):
    lg, names = str(event.get("league") or ""), f"{event.get('home', '')} {event.get('away', '')}"
    if _WOMEN.search(lg) or _WOMEN.search(names) or _YOUTH_LEAGUE.search(lg) or _YOUTH.search(names):
        return True
    tp = stats.get("teamProfiles") if isinstance(stats.get("teamProfiles"), dict) else {}
    for s in ("home", "away"):
        b = tp.get(s) or {}
        if isinstance(b, dict) and (str(b.get("sex") or "").lower() == "f" or b.get("suffix")):
            return True
    return False


_MEMO = {"key": None, "event": None, "fd": None, "ctx": None}


def _context(event, fd):
    if _MEMO["key"] == (id(event), id(fd)) and _MEMO["event"] is event and _MEMO["fd"] is fd:
        return _MEMO["ctx"]
    stats = event.get("stats") if isinstance(event.get("stats"), dict) else {}
    cut = None
    try:
        cut = date.fromisoformat(str(event.get("kickoff_utc"))[:10])
    except (TypeError, ValueError):
        pass
    C = {"stats": stats, "past_h": _past(stats, "home", cut), "past_a": _past(stats, "away", cut),
         "corn_h": _corner_rows(stats, "home", cut), "corn_a": _corner_rows(stats, "away", cut)}
    C["lam_season"] = _pair(stats.get("goals"), "avg_scored", "avg_conceded", "n")
    C["lam_recent"] = _pair(stats.get("recentGoals"), "scored_avg", "conceded_avg", "n")
    C["lam_xg"] = _pair(event.get("xg"), "xgf", "xga", None)
    rc, rca = stats.get("recentCorners"), stats.get("recentCornersAgainst")
    C["lam_c_recent"] = None
    if isinstance(rc, dict) and isinstance(rca, dict):
        v = [_f(rc.get("home")), _f(rca.get("home")), _f(rc.get("away")), _f(rca.get("away"))]
        if None not in v:
            C["lam_c_recent"] = ((v[0] + v[3]) / 2, (v[2] + v[1]) / 2, 5)
    C["lam_c_spec"] = None
    sp = stats.get("specialsRecent")
    if isinstance(sp, dict):
        try:
            hh, aa = sp["home"], sp["away"]
            v = [_f(hh["for"]["corners"]), _f(hh["against"]["corners"]), _f(aa["for"]["corners"]),
                 _f(aa["against"]["corners"])]
            n = min(_int(hh.get("n")), _int(aa.get("n")))
            if None not in v and n >= 3:
                C["lam_c_spec"] = ((v[0] + v[3]) / 2, (v[2] + v[1]) / 2, n)
        except (KeyError, TypeError):
            pass
    fm = stats.get("form") if isinstance(stats.get("form"), dict) else {}
    tp = stats.get("teamProfiles") if isinstance(stats.get("teamProfiles"), dict) else {}
    hn = {_norm(x) for x in ((fm.get("home") or {}).get("name"), (tp.get("home") or {}).get("name"),
                             event.get("home")) if x}
    an = {_norm(x) for x in ((fm.get("away") or {}).get("name"), (tp.get("away") or {}).get("name"),
                             event.get("away")) if x}
    rows = []
    h2h = stats.get("h2h") if isinstance(stats.get("h2h"), dict) else {}
    for m in (h2h.get("matches") or [])[:10]:
        if not isinstance(m, dict):
            continue
        x, y = _f(m.get("home_goals")), _f(m.get("away_goals"))
        if x is None or y is None:
            continue
        mh, ma = _norm(m.get("home_team")), _norm(m.get("away_team"))
        if mh in hn or ma in an:
            rows.append((int(x), int(y), True))
        elif mh in an or ma in hn:
            rows.append((int(y), int(x), True))
        else:
            rows.append((int(x), int(y), False))
    C["h2h"] = rows
    C["non_senior"] = _is_non_senior(event, stats)
    C["fd"] = fd if isinstance(fd, dict) else None
    C["r"] = _richness(event, stats, C)
    _MEMO.update(key=(id(event), id(fd)), event=event, fd=fd, ctx=C)
    return C


def _richness(event, stats, C):
    """0..1. Depth (recent matches per side, 5 each = full) x fields present, cut for thin contexts."""
    if not stats:
        return 0.0
    depth = min(len(C["past_h"]), len(C["past_a"]), 5) / 5.0
    if depth <= 0:
        return 0.0

    def both(block):
        return isinstance(block, dict) and bool(block.get("home")) and bool(block.get("away"))

    fields = [both(stats.get("form")), both(stats.get("overunder")) or both(stats.get("scoringConceding")),
              both(stats.get("standings")), both(stats.get("recentCorners")) or C["lam_c_spec"] is not None,
              C["lam_xg"] is not None, bool(C["fd"])]
    r = depth * (0.4 + 0.6 * sum(fields) / len(fields))
    if _FRIENDLY.search(str(event.get("league") or "")):
        r *= 0.6
    sd = stats.get("standings") if isinstance(stats.get("standings"), dict) else {}
    if both(sd) and min(_int((sd.get("home") or {}).get("played")), _int((sd.get("away") or {}).get("played"))) < 5:
        r *= 0.8                                           # early season / new group stage
    cg = stats.get("congestion") if isinstance(stats.get("congestion"), dict) else {}
    if any(isinstance(cg.get(s), dict) and cg[s].get("rotation_risk") for s in ("home", "away")):
        r *= 0.85
    if C["non_senior"]:
        r *= 0.7
    if stats.get("entityMismatch"):
        r *= 0.5                                           # the stats may belong to a different team
    return round(max(0.0, min(1.0, r)), 3)


def richness(event, fd=None):
    """Data richness r (0..1) of a fixture: 0 without stats or without recent matches for a side."""
    return _context(event, fd)["r"]


# ------------------------------------------------------------------ per-leg sources
def _season(mid, low, line, spec, stats):
    """(rate, n) from the season summary blocks for this market, or None."""
    ou = stats.get("overunder") if isinstance(stats.get("overunder"), dict) else {}
    sc = stats.get("scoringConceding") if isinstance(stats.get("scoringConceding"), dict) else {}
    sd = stats.get("standings") if isinstance(stats.get("standings"), dict) else {}
    oh, oa = ou.get("home") or {}, ou.get("away") or {}

    def pct(o, prefix, ln):
        return _f(o.get(f"{prefix}over{int(ln * 10):02d}_pct")) if (ln * 2) % 2 == 1 else None

    def line_rate(o, prefix):
        if line is None:
            return None
        if (line * 2) % 2 == 1:                              # half line
            v = pct(o, prefix, line)
            return None if v is None else (v if low.startswith("over") else 1 - v)
        hi, lo = pct(o, prefix, line + 0.5), pct(o, prefix, line - 0.5)   # whole line: refund on exactly `line`
        if hi is None or lo is None or lo - hi >= 0.999:
            return None
        v = hi / (1 - (lo - hi))
        return v if low.startswith("over") else 1 - v

    if mid in ("18", "68", "90"):
        prefix = {"18": "", "68": "ht_", "90": "sh_"}[mid]
        n = min(_int(oh.get("matches")), _int(oa.get("matches")))
        a, b = line_rate(oh, prefix), line_rate(oa, prefix)
        return None if n < 3 or a is None or b is None else ((a + b) / 2, n)
    if mid in ("58", "59"):
        L = _spec(spec, "total")
        n = min(_int(oh.get("matches")), _int(oa.get("matches")))
        if L is None or (L * 2) % 2 != 1 or n < 3:
            return None
        vs = []
        for o in (oh, oa):
            x, y = pct(o, "ht_", L), pct(o, "sh_", L)
            if x is None or y is None:
                return None
            yes = x * y if mid == "58" else (1 - x) * (1 - y)
            vs.append(yes if low == "yes" else 1 - yes)
        return sum(vs) / 2, n

    def tot(side):
        b = sc.get(side) or {}
        return (b.get("total") if isinstance(b.get("total"), dict) else b) or {}

    th, ta = tot("home"), tot("away")
    n = min(_int(th.get("matches")), _int(ta.get("matches")))
    if mid in ("19", "20") and line == 0.5:
        t, o = (th, ta) if mid == "19" else (ta, th)
        a, b = _f(t.get("failed_to_score_rate")), _f(o.get("clean_sheet_rate"))
        if n < 3 or a is None or b is None:
            return None
        v = ((1 - a) + (1 - b)) / 2
        return (v if low.startswith("over") else 1 - v), n
    if mid in ("31", "32"):
        t, o = (th, ta) if mid == "31" else (ta, th)
        a, b = _f(t.get("clean_sheet_rate")), _f(o.get("failed_to_score_rate"))
        if n < 3 or a is None or b is None:
            return None
        v = (a + b) / 2
        return (v if low == "yes" else 1 - v), n
    if mid == "29":
        a, b = _f(th.get("btts_rate")), _f(ta.get("btts_rate"))
        if n < 3 or a is None or b is None:
            return None
        v = (a + b) / 2
        return (v if low == "yes" else 1 - v), n
    if mid in ("1", "10", "11"):
        h, a = sd.get("home") or {}, sd.get("away") or {}
        nh, na = _int(h.get("played")), _int(a.get("played"))
        if nh < 3 or na < 3 or any(_f(x.get(k)) is None for x in (h, a) for k in ("w", "d", "l")):
            return None
        hw, hd, hl = h["w"] / nh, h["d"] / nh, h["l"] / nh
        aw, ad, al = a["w"] / na, a["d"] / na, a["l"] / na
        home_w, away_w, draw = (hw + al) / 2, (aw + hl) / 2, (hd + ad) / 2
        if mid == "11":
            dec = home_w + away_w
            v = None if dec <= 0 else (home_w if low == "home" else away_w) / dec
        else:
            v = {"home": home_w, "away": away_w, "draw": draw, "home or draw": home_w + draw,
                 "draw or away": away_w + draw, "home or away": home_w + away_w}.get(low)
        return None if v is None else (min(1.0, v), min(nh, na))
    return None


def _league(mid, low, line, spec, table, stats):
    lg = stats.get("league") if isinstance(stats.get("league"), dict) else {}
    n = _int(lg.get("matches"))
    if n < 10:
        return None
    if mid == "18" and line is not None:
        ov = lg.get("over") if isinstance(lg.get("over"), dict) else {}

        def at(ln):
            return _f(ov.get(f"{ln:g}")) if _f(ov.get(f"{ln:g}")) is not None else _f(ov.get(f"{ln:.1f}"))
        if (line * 2) % 2 == 1:
            v = at(line)
        else:
            hi, lo = at(line + 0.5), at(line - 0.5)
            v = None if hi is None or lo is None or lo - hi >= 0.999 else hi / (1 - (lo - hi))
        return None if v is None else ((v if low.startswith("over") else 1 - v), n)
    if mid == "29":
        v = _f(lg.get("btts_rate"))
        return None if v is None else ((v if low == "yes" else 1 - v), n)
    if table[0] == "half":
        g1, g2 = _f(lg.get("goals_p1_avg")), _f(lg.get("goals_p2_avg"))
        if g1 is None or g2 is None:
            return None
        v = _grid(table, g1, g2)
        return None if v is None else (v, n)
    return None


def _sources(mid, spec, desc, C):
    """{name: (rate, n)} for one leg."""
    table = _table(mid, spec, desc)
    if table is None:
        return {}, None
    f = _grader(mid, spec, desc)
    kind = table[0]
    low = str(desc).lower().strip()
    line = _first_num(desc)
    S = {}
    fd = C["fd"] or {}
    fh, fa = fd.get("fd_home") or {}, fd.get("fd_away") or {}

    def fd_pair(k_for, k_against, n_key):
        v = [_f(fh.get(k_for)), _f(fh.get(k_against)), _f(fa.get(k_for)), _f(fa.get(k_against))]
        n = min(_int(fh.get(n_key)), _int(fa.get(n_key)))
        return None if None in v or n < 5 else ((v[0] + v[3]) / 2, (v[2] + v[1]) / 2, n)

    if kind == "corner":
        vals_h = [f(0, 0, None, None, cf, ca) for cf, ca in C["corn_h"][:20]]
        vals_a = [f(0, 0, None, None, ca, cf) for cf, ca in C["corn_a"][:20]]
        (kh, nh), (ka, na) = _kn(vals_h), _kn(vals_a)
        if nh >= 4 and na >= 4:
            S["corners_long"] = ((kh + ka) / (nh + na), nh + na)
        for name, lam in (("corners_recent", C["lam_c_recent"]), ("corners_specials", C["lam_c_spec"]),
                          ("fd_corners", fd_pair("corners_for", "corners_against", "corners_for_n"))):
            if lam is not None:
                v = _grid(table, lam[0], lam[1])
                if v is not None:
                    S[name] = (v, lam[2])
        return S, table

    ph, pa = C["past_h"], C["past_a"]

    def as_home(rows):
        return [f(gf, ga, h1, a1, None, None) for gf, ga, h1, a1, _ in rows]

    def as_away(rows):
        return [f(ga, gf, a1, h1, None, None) for gf, ga, h1, a1, _ in rows]

    for name, lo, hi, need in (("recent5", 0, 5, 3), ("last6_20", 5, 20, 3)):
        (kh, nh), (ka, na) = _kn(as_home(ph[lo:hi])), _kn(as_away(pa[lo:hi]))
        if nh >= need and na >= need:
            S[name] = ((kh + ka) / (nh + na), nh + na)
    (kh, nh), (ka, na) = (_kn(as_home([r for r in ph if r[4] == "home"][:10])),
                          _kn(as_away([r for r in pa if r[4] == "away"][:10])))
    if nh >= 2 and na >= 2 and nh + na >= 5:
        S["home_away"] = ((kh + ka) / (nh + na), nh + na)

    def model(lam):
        if lam is None:
            return None
        if kind == "half":
            t = lam[0] + lam[1]
            return _grid(table, 0.45 * t, 0.55 * t)
        return _grid(table, lam[0], lam[1])

    av = [(model(l), l[2]) for l in (C["lam_season"], C["lam_recent"]) if l is not None]
    av = [x for x in av if x[0] is not None]
    if av:
        S["averages"] = (sum(v for v, _ in av) / len(av), sum(n for _, n in av))
    for name, lam in (("xg", C["lam_xg"]), ("fd_goals", fd_pair("gf", "ga", "gf_n")),
                      ("fd_xg", fd_pair("xg_for", "xg_against", "xg_for_n"))):
        v = model(lam)
        if v is not None:
            S[name] = (v, lam[2])
    if kind == "ft" and C["h2h"]:
        k, n = _kn([f(x, y, None, None, None, None) for x, y, oriented in C["h2h"] if oriented or table[3]])
        if n >= 3:
            S["h2h"] = (k / n, n)
    v = _season(mid, low, line, spec, C["stats"])
    if v is not None:
        S["season"] = v
    v = _league(mid, low, line, spec, table, C["stats"])
    if v is not None:
        S["league"] = v
    if fd and mid in ("1", "10", "11"):
        eh, ed, ea = _f(fd.get("elo_p_home")), _f(fd.get("elo_p_draw")), _f(fd.get("elo_p_away"))
        if None not in (eh, ed, ea):
            if mid == "11":
                v = None if eh + ea <= 0 else (eh if low == "home" else ea) / (eh + ea)
            else:
                v = {"home": eh, "draw": ed, "away": ea, "home or draw": eh + ed, "draw or away": ed + ea,
                     "home or away": eh + ea}.get(low)
            if v is not None:
                S["fd_elo"] = (v, min(_int(fh.get("elo_n"), 10), _int(fa.get("elo_n"), 10)))
    return S, table


# ------------------------------------------------------------------ public
def _leg_market(leg):
    ba = leg.get("book_as") if isinstance(leg.get("book_as"), dict) else {}
    spec = ba.get("specifier") if ba.get("specifier") is not None else leg.get("specifier")
    desc = ba.get("selection_desc") if ba.get("selection_desc") is not None else leg.get("desc")
    mid = str(leg.get("mid")) if leg.get("mid") is not None else ""
    name = ba.get("market_name") or leg.get("market_name")
    if mid == "14" or (name == "Handicap" and ":" in str(spec or "")):
        return None, None, None                              # European (three-way) handicap: not handled
    if mid not in SUPPORTED_MIDS:
        mid = NAME_TO_MID.get(str(name or ""), "")
    return mid, str(spec or ""), str(desc or "")


def flags_for_leg(event, leg, fd=None):
    """Flags, data chance and richness of one leg.

    event: one snapshot event (home, away, league, kickoff_utc, stats, xg, odds...).
    leg:   a v6 pool leg (needs `odds`, `mid` and `book_as` = {market_name, specifier, selection_desc};
           `p_mkt` / `q` when present is the fallback prior the sources are shrunk toward).
    fd:    optional football-data features of the fixture (tools/football_data_features.features_for_slate).

    Returns {"d": float|None, "r": float, "flags": [{"name", "value", "line_breakeven", "agrees", "red", "n",
    "weight", "counted"}], "n_agree": int, "n_red": int, "n_flags": int, "passes": bool}.
    d is None when fewer than two weighted sources exist; an unknown market gives no flags."""
    C = _context(event, fd)
    out = {"d": None, "r": C["r"], "flags": [], "n_agree": 0, "n_red": 0, "n_flags": 0, "passes": False}
    odds = _f(leg.get("odds"))
    mid, spec, desc = _leg_market(leg)
    if not mid or odds is None or odds <= 1.0 or C["r"] <= 0:
        return out
    S, table = _sources(mid, spec, desc, C)
    if not S:
        return out
    be = 1.0 / odds
    prior = S["league"][0] if "league" in S else None
    if prior is None:
        prior = next((v for v in (_f(leg.get("p_mkt")), _f(leg.get("q")), _f(leg.get("p_hat"))) if v is not None), None)
    if prior is None:
        prior = min(0.99, be / 1.06)
    num = den = 0.0
    n_w = 0
    for name in FLAG_WEIGHTS:
        if name not in S:
            continue
        v, n = S[name]
        v = max(0.0, min(1.0, float(v)))
        w = float(FLAG_WEIGHTS.get(name, 0.0))
        counted = name in COUNTED
        out["flags"].append({"name": name, "value": round(v, 4), "line_breakeven": round(be, 4),
                             "agrees": bool(v >= be), "red": bool(v <= be - RED_GAP), "n": int(n),
                             "weight": w, "counted": counted})
        if counted:
            out["n_flags"] += 1
            out["n_agree"] += int(v >= be)
            out["n_red"] += int(v <= be - RED_GAP)
        if w > 0:
            ne = min(max(float(n), 1.0), N_CAP)
            num += w * (v * ne + prior * SHRINK_K) / (ne + SHRINK_K)
            den += w
            n_w += 1
    if n_w >= 2 and den > 0:
        out["d"] = round(num / den, 4)
    out["passes"] = passes(out)
    return out


def passes(res):
    """Plan section 9 item 5: at least MIN_AGREE counted signals agree and none is red."""
    return bool(res and res.get("n_agree", 0) >= MIN_AGREE and res.get("n_red", 0) == 0)


def blend(q, d, r, N=None, n=None):
    """Blended chance p = (N*q + n*r*d) / (N + n*r); q alone when there is no data chance or no richness."""
    N = float(BLEND["N"] if N is None else N)
    n = float(BLEND["n"] if n is None else n)
    if q is None:
        return None
    if d is None or not r or r <= 0 or n <= 0:
        return float(q)
    w = n * float(r)
    return (N * float(q) + w * float(d)) / (N + w)
