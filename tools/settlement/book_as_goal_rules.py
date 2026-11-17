"""Goal-based market rules for `book_as_grade` (v7 Phase 2): half 1X2 / draw-no-bet / handicaps, odd/even, exact goals,
goal range, correct score, HT/FT, winning margin, which team scores, half clean sheets and win-to-nil, half combos, multigoals.

`grade(b, r)` returns "win" | "loss" | "push" for a market this module owns, or None for every other market name.
It raises `GoalRuleError` when the market is ours but cannot be settled (half-time score or a corner count absent,
unreadable outcome text). Markets whose meaning is not certain (GG/NG 2+, No Draw BTTS, "Res Or Match Res",
"Any Clean Sheet" combos, HT/FT & Exact Goals with team names) are deliberately NOT claimed, so they stay unsettleable.
"""
from __future__ import annotations

import re
from typing import Optional

from tools.settlement import grading


class GoalRuleError(Exception):
    pass


def _res(x: int, y: int) -> str:
    return "home" if x > y else ("away" if y > x else "draw")


def _yn(v: bool, sel: str) -> str:
    return "win" if v == (sel.strip().lower() in ("yes", "gg")) else "loss"


def _cover(sel: str) -> set:
    """'Home' / 'Home/Draw' / 'Draw/Away' / 'Home or Draw' -> {'home','draw'}..."""
    t = sel.strip().lower().replace(" or ", "/")
    parts = {p.strip() for p in t.split("/")}
    if not parts <= {"home", "draw", "away"} or not parts:
        raise GoalRuleError(f"unreadable result part {sel!r}")
    return parts


def _bound(n: int, sel: str, no_goal_ok: bool = False) -> bool:
    """'2' | '3+' | '1-2' | '1-3+' | '4+' | 'No goal' (inclusive ranges; trailing + = open ended)."""
    s = sel.strip().lower()
    if s in ("no goal", "no goals", "none"):
        return n == 0
    m = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?(\+?)", s)
    if not m:
        raise GoalRuleError(f"unreadable goal range {sel!r}")
    lo = int(m.group(1))
    hi = int(m.group(2)) if m.group(2) else lo
    if m.group(3):
        return n >= lo
    return lo <= n <= hi


def _halves(r: grading.MatchResult):
    if r.home_goals_ht is None or r.away_goals_ht is None:
        raise GoalRuleError("half-time score absent")
    h1, a1 = r.home_goals_ht, r.away_goals_ht
    return (h1, a1), (r.home_goals - h1, r.away_goals - a1)


def _scope(prefix_mn: str, r: grading.MatchResult):
    """(home, away) goals for the scope named by the market-name prefix: 1st Half / HT, 2nd Half, else full time."""
    low = prefix_mn.lower()
    if low.startswith(("1st half", "ht ", "1st h ")):
        return _halves(r)[0]
    if low.startswith("2nd half"):
        return _halves(r)[1]
    return r.home_goals, r.away_goals


def _num(s: str) -> Optional[float]:
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


def _line(sp: str, key: str) -> Optional[float]:
    m = re.search(key + r"=([-+]?\d+(?:\.\d+)?)", sp or "")
    return float(m.group(1)) if m else None


def _total(over: bool, n: int, line: Optional[float]) -> str:
    if line is None:
        raise GoalRuleError("no total line")
    out = grading.grade_asian_total(n, line, "over" if over else "under")
    if out is None:
        raise GoalRuleError(f"line {line} not settleable")
    return out


_HCP_NAMES = {"Handicap": "ft", "1st Half - Handicap": "1h", "2nd Half - Handicap": "2h", "2nd Half - Handicap X:Y": "2h"}
_ODD_EVEN = {
    "Odd/Even": ("ft", "total"), "1st Half - Odd/Even": ("1h", "total"), "2nd Half - Odd/Even": ("2h", "total"),
    "Home Team Odd/Even": ("ft", "home"), "Away Team Odd/Even": ("ft", "away"),
    "HT Home Total Odd/Even": ("1h", "home"), "HT Away Total Odd/Even": ("1h", "away"),
    "2nd Half Home Total Odd/Even": ("2h", "home"), "2nd Half Away Total Odd/Even": ("2h", "away"),
}
_EXACT = {"Exact Goals": ("ft", "total"), "1st Half - Exact Goals": ("1h", "total"), "2nd Half - Exact Goals": ("2h", "total"),
          "Home Team Exact Goals": ("ft", "home"), "Away Team Exact Goals": ("ft", "away")}
_MULTI = {"Multigoals": ("ft", "total"), "Home Team Multigoals": ("ft", "home"), "Away Team Multigoals": ("ft", "away"),
          "1st Half - Multigoals": ("1h", "total"), "2nd Half - Multigoals": ("2h", "total")}
_HALF_OF = {"ft": lambda r: (r.home_goals, r.away_goals), "1h": lambda r: _halves(r)[0], "2h": lambda r: _halves(r)[1]}


def _count(scope: str, side: str, r: grading.MatchResult) -> int:
    x, y = _HALF_OF[scope](r)
    return x + y if side == "total" else (x if side == "home" else y)


_CORRECT_SCORE = {"Correct Score": "ft", "1st Half - Correct Score": "1h", "2nd Half - Correct Score": "2h"}
_WIN_NIL = {"HT Home to Win to Nil Yes/No": ("1h", "home"), "HT Away to Win to Nil Yes/No": ("1h", "away"),
            "2nd Half Home to Win to Nil Y/N": ("2h", "home"), "2nd Half Away to Win to Nil Y/N": ("2h", "away")}
_HALF_CS = {"1st Half - Home Clean Sheet": ("1h", "home"), "1st Half - Away Clean Sheet": ("1h", "away"),
            "2nd Half - Home Clean Sheet": ("2h", "home"), "2nd Half - Away Clean Sheet": ("2h", "away")}
_HALF_1X2_COMBO = re.compile(r"^(1st Half|2nd Half) - 1X2 & (GG/NG|Total)$")
_HALF_DC_COMBO = re.compile(r"^(1st Half|2nd Half) - DC & GG/NG$")
_DC_HALF_BTTS = {"DC & 1st Half Both Teams Score": "1h", "DC & 2nd Half Both Teams Score": "2h"}
_DC_TOTAL = {"HT DC and Over/Under": "1h", "2nd Half DC and Over/Under": "2h"}


def _btts(x: int, y: int) -> bool:
    return x > 0 and y > 0


def _part_total(part: str, n: int) -> bool:
    m = re.fullmatch(r"(over|under)\s+(\d+(?:\.\d+)?)", part.strip().lower())
    if not m:
        raise GoalRuleError(f"unreadable total part {part!r}")
    return n > float(m.group(2)) if m.group(1) == "over" else n < float(m.group(2))


def _split_and(sel: str):
    parts = [p.strip() for p in sel.split("&")]
    if len(parts) != 2:
        raise GoalRuleError(f"unreadable combo {sel!r}")
    return parts


def grade(b: dict, r: grading.MatchResult) -> Optional[str]:
    mn = str(b.get("market_name") or "")
    sp = b.get("specifier") or ""
    sel = str(b.get("selection_desc") or "")
    low = sel.strip().lower()
    h, a = r.home_goals, r.away_goals

    # --- handicaps: 3-way "Home (0:1)" and half 2-way "Home (-0.5)"
    if mn in _HCP_NAMES:
        scope = _HCP_NAMES[mn]
        x, y = _HALF_OF[scope](r)
        m3 = re.fullmatch(r"(home|draw|away)\s*\((\d+):(\d+)\)", low)
        if m3:
            adj_h, adj_a = x + int(m3.group(2)), y + int(m3.group(3))
            return "win" if _res(adj_h, adj_a) == m3.group(1) else "loss"
        if mn == "Handicap" and not sp.startswith("hcp=") and ":" not in sel:
            return None
        if mn == "Handicap" and scope == "ft" and ":" not in sel:
            return None                         # full-time two-way handicap stays with book_as_grade's own rule
        m2 = re.fullmatch(r"(home|away)\s*\(([-+]?\d+(?:\.\d+)?)\)", low)
        if not m2:
            raise GoalRuleError(f"unreadable handicap {sel!r}")
        line = float(m2.group(2))
        pair = (x, y) if m2.group(1) == "home" else (y, x)
        out = grading.grade_asian_handicap(pair[0], pair[1], line)
        if out is None:
            raise GoalRuleError(f"handicap {line} not settleable")
        return out
    # --- half results
    if mn in ("1st Half - 1X2", "2nd Half - 1X2"):
        x, y = _scope(mn, r)
        return "win" if _res(x, y) == low else "loss"
    if mn in ("1st Half - Draw No Bet", "2nd Half - Draw No Bet"):
        x, y = _scope(mn, r)
        if x == y:
            return "push"
        return "win" if _res(x, y) == low else "loss"
    # --- odd / even
    if mn in _ODD_EVEN or mn in ("Odd/Even Corners", "1st Half - Odd/Even Corners"):
        if mn in _ODD_EVEN:
            n = _count(*_ODD_EVEN[mn], r)
        else:
            c = r.corners_1h if mn.startswith("1st") else r.corners
            if c is None:
                raise GoalRuleError("corner count absent")
            n = c[0] + c[1]
        if low not in ("odd", "even"):
            raise GoalRuleError(f"unreadable odd/even {sel!r}")
        return "win" if (n % 2 == 1) == (low == "odd") else "loss"
    # --- exact goals / multigoals / ranges
    if mn in _EXACT or mn in _MULTI:
        n = _count(*(_EXACT.get(mn) or _MULTI[mn]), r)
        return "win" if _bound(n, sel) else "loss"
    if mn == "Goal Range":
        return "win" if _bound(h + a, sel) else "loss"
    if mn == "Goal Bounds - 1st Half":
        return "win" if _bound(_halves(r)[0][0] + _halves(r)[0][1], sel) else "loss"
    if mn in ("Excluded Goals - Home", "Excluded Goals - Away"):
        n = h if mn.endswith("Home") else a
        m = re.fullmatch(r"(\d+)(\+?)", low)
        if not m:
            raise GoalRuleError(f"unreadable excluded goals {sel!r}")
        x = int(m.group(1))
        return "win" if (n < x if m.group(2) else n != x) else "loss"
    # --- correct score family
    if mn in _CORRECT_SCORE:
        x, y = _HALF_OF[_CORRECT_SCORE[mn]](r)
        m = re.fullmatch(r"(\d+)\s*:\s*(\d+)", low)
        if not m:
            raise GoalRuleError("correct score outcome is not a plain score (an 'other' bucket cannot be settled)")
        return "win" if (int(m.group(1)), int(m.group(2))) == (x, y) else "loss"
    if mn == "Halftime/fulltime correct score":
        m = re.fullmatch(r"(\d+)\s*:\s*(\d+)\s+(\d+)\s*:\s*(\d+)", low)
        if not m:
            raise GoalRuleError(f"unreadable HT/FT score {sel!r}")
        (h1, a1), _ = _halves(r)
        return "win" if tuple(map(int, m.groups())) == (h1, a1, h, a) else "loss"
    if mn == "Halftime/Fulltime":
        m = re.fullmatch(r"(home|draw|away)/(home|draw|away)", low)
        if not m:
            raise GoalRuleError(f"unreadable HT/FT {sel!r}")
        (h1, a1), _ = _halves(r)
        return "win" if (_res(h1, a1), _res(h, a)) == m.groups() else "loss"
    if mn == "Winning Margin":
        if low == "draw":
            return "win" if h == a else "loss"
        m = re.fullmatch(r"(home|away) by (\d+)(\+?)", low)
        if not m:
            raise GoalRuleError(f"unreadable winning margin {sel!r}")
        margin = (h - a) if m.group(1) == "home" else (a - h)
        k = int(m.group(2))
        return "win" if (margin >= k if m.group(3) else margin == k) else "loss"
    if mn == "Which Team To Score":
        actual = "none" if h + a == 0 else ("both teams" if h and a else ("only home" if h else "only away"))
        return "win" if low == actual else "loss"
    # --- team-in-half markets
    if mn in _WIN_NIL:
        scope, side = _WIN_NIL[mn]
        x, y = _HALF_OF[scope](r)
        v = (x > y and y == 0) if side == "home" else (y > x and x == 0)
        return _yn(v, sel)
    if mn in _HALF_CS:
        scope, side = _HALF_CS[mn]
        x, y = _HALF_OF[scope](r)
        return _yn((y if side == "home" else x) == 0, sel)
    if mn in ("Home Highest Scoring Half", "Away Highest Scoring Half"):
        (h1, a1), (h2, a2) = _halves(r)
        t1, t2 = (h1, h2) if mn.startswith("Home") else (a1, a2)
        actual = "1st half" if t1 > t2 else ("2nd half" if t2 > t1 else "equal")
        return "win" if low == actual else "loss"
    if mn == "Both Halves Over 0.5":
        (h1, a1), (h2, a2) = _halves(r)
        return _yn(h1 + a1 > 0.5 and h2 + a2 > 0.5, sel)
    if mn == "GG in Both Halves Yes/No":
        (h1, a1), (h2, a2) = _halves(r)
        return _yn(_btts(h1, a1) and _btts(h2, a2), sel)
    if mn == "1st/2nd Half GG/NG":
        m = re.fullmatch(r"(yes|no)/(yes|no)", low)
        if not m:
            raise GoalRuleError(f"unreadable 1st/2nd half GG {sel!r}")
        (h1, a1), (h2, a2) = _halves(r)
        return "win" if (_btts(h1, a1), _btts(h2, a2)) == (m.group(1) == "yes", m.group(2) == "yes") else "loss"
    # --- combos
    m = _HALF_1X2_COMBO.match(mn)
    if m:
        x, y = _scope(mn, r)
        who, other = _split_and(sel)
        ok = _res(x, y) in _cover(who)
        if m.group(2) == "GG/NG":
            return "win" if ok and _btts(x, y) == (other.lower() == "yes") else "loss"
        return "win" if ok and _part_total(other, x + y) else "loss"
    if _HALF_DC_COMBO.match(mn):
        x, y = _scope(mn, r)
        who, other = _split_and(sel)
        return "win" if _res(x, y) in _cover(who) and _btts(x, y) == (other.lower() == "yes") else "loss"
    if mn in _DC_HALF_BTTS:
        x, y = _HALF_OF[_DC_HALF_BTTS[mn]](r)
        who, other = _split_and(sel)
        return "win" if _res(h, a) in _cover(who) and _btts(x, y) == (other.lower() == "yes") else "loss"
    if mn in _DC_TOTAL:
        x, y = _HALF_OF[_DC_TOTAL[mn]](r)
        who, other = _split_and(sel)
        res_scope = _res(x, y)
        return "win" if res_scope in _cover(who) and _part_total(other, x + y) else "loss"
    if mn in ("Halftime/Fulltime & Total", "HT/FT & 1st Half Total"):
        left, tot = _split_and(sel)
        m2 = re.fullmatch(r"(home|draw|away)/(home|draw|away)", left.lower())
        if not m2:
            raise GoalRuleError(f"unreadable HT/FT part {left!r}")
        (h1, a1), _ = _halves(r)
        n = h + a if mn == "Halftime/Fulltime & Total" else h1 + a1
        return "win" if (_res(h1, a1), _res(h, a)) == m2.groups() and _part_total(tot, n) else "loss"
    return None


#: Every market name this module settles. The v6 pool keeps these OUT while ORACLE_V7_MARKETS is off, so adding a
#: settlement rule never changes which legs the live pipeline pools (grading of an already-booked leg always uses it).
OWNED = frozenset(
    {n for n in _HCP_NAMES if n != "Handicap"} | set(_ODD_EVEN) | set(_EXACT) | set(_MULTI) | set(_CORRECT_SCORE)
    | set(_WIN_NIL) | set(_HALF_CS) | set(_DC_HALF_BTTS) | set(_DC_TOTAL)
    | {"Odd/Even Corners", "1st Half - Odd/Even Corners", "Goal Range", "Goal Bounds - 1st Half", "Excluded Goals - Home",
       "Excluded Goals - Away", "Halftime/fulltime correct score", "Halftime/Fulltime", "Winning Margin",
       "Which Team To Score", "Home Highest Scoring Half", "Away Highest Scoring Half", "Both Halves Over 0.5",
       "GG in Both Halves Yes/No", "1st/2nd Half GG/NG", "1st Half - 1X2", "2nd Half - 1X2",
       "1st Half - Draw No Bet", "2nd Half - Draw No Bet", "1st Half - 1X2 & GG/NG", "2nd Half - 1X2 & GG/NG",
       "1st Half - 1X2 & Total", "2nd Half - 1X2 & Total", "1st Half - DC & GG/NG", "2nd Half - DC & GG/NG",
       "Halftime/Fulltime & Total", "HT/FT & 1st Half Total"}
)
