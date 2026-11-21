"""Grade a leg from its SportyBet `book_as` (market_name, specifier, selection_desc).

The HFPTS engine prices ~25 market families. Where `contract/market_types.json` has no exact type its
legs carry `contract_market_type = "sfpt_<token>"`, which `grading.grade_leg` has no rule for. The booked
market name + outcome text is exact and complete, so this module settles those legs from it, reusing the
repo's own Asian-total / Asian-handicap / goal-bound arithmetic. It is a FALLBACK: a leg the repo grader
can settle is always graded by the repo grader (the 2026-11-01 backtest agreed on 1,628 of 1,628 legs).

Never guesses: an unknown market, or a missing half-time / corner count, returns `(None, reason)`.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Optional

from tools import market_registry
from tools.settlement import book_as_goal_rules as goal_rules
from tools.settlement import grading

_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?")


class _NoRule(Exception):
    pass


def _num(s: Any) -> Optional[float]:
    m = _NUM.search(str(s or ""))
    return float(m.group()) if m else None


def _spec(sp: Any, key: str) -> Optional[float]:
    m = re.search(key + r"=([-+]?\d+(?:\.\d+)?)", str(sp or ""))
    return float(m.group(1)) if m else None


def _res(h: int, a: int) -> str:
    return "1" if h > a else ("2" if a > h else "X")


def _yn(v: bool, yes: bool) -> str:
    return "win" if v == yes else "loss"


def _tot(over: bool, total: float, line: Optional[float]):
    if line is None:
        raise _NoRule("no goal/corner line in the selection text")
    out = grading.grade_asian_total(total, line, "over" if over else "under")
    if out is None:
        raise _NoRule(f"line {line} is not a whole/half/quarter line")
    return out


def _hcp(a: int, b: int, line: Optional[float]):
    if line is None:
        raise _NoRule("no handicap line in the selection text")
    out = grading.grade_asian_handicap(a, b, line)
    if out is None:
        raise _NoRule(f"handicap {line} is not a whole/half/quarter line")
    return out


def _count_pair(stat: str, half: str, r: grading.MatchResult):
    """(home, away) count for a registry count market, or _NoRule when the results feed lacks it."""
    if stat == "booking_points":
        if r.yellow is None or r.red is None:
            raise _NoRule("booking points need the yellow/red split")
        if half == "1h":
            # the feed's first-half count has no colours: with no red in the whole match every card was a yellow (10)
            b = grading.bookings_counts(r, "1h")
            if b is None:
                raise _NoRule("first-half booking points need cards_1h and a match with no red card")
            return (b[0] * 10, b[1] * 10)
        return (r.yellow[0] * 10 + r.red[0] * 25, r.yellow[1] * 10 + r.red[1] * 25)
    if stat == "shots_on_target":
        pair = grading._sot_counts(r)
    elif stat == "corners":
        pair = r.corners_1h if half == "1h" else r.corners
    elif stat == "cards":
        # SportyBet Bookings: yellow 1, red 2 (grading.bookings_counts); never a colour-blind card total
        pair = grading.bookings_counts(r, half)
        if pair is None:
            raise _NoRule("bookings need the yellow/red split (and, for the first half, a match with no red card)")
    else:
        pair = getattr(r, stat, None)       # shots / fouls / offsides: full time only
    if pair is None:
        raise _NoRule(f"{stat} count absent")
    return pair


def _grade_count(cm: dict, b: dict, r: grading.MatchResult) -> str:
    """Generic rule for every COUNT_MARKETS entry (corners, cards, shots, fouls, offsides, booking points)."""
    pair = _count_pair(cm["stat"], cm["half"], r)
    sel = str(b.get("selection_desc") or "")
    low = sel.lower()
    ln = _num(sel)
    if cm["kind"] == "handicap":
        if low.startswith("home"):
            return _hcp(pair[0], pair[1], ln)
        if low.startswith("away"):
            return _hcp(pair[1], pair[0], ln)
        raise _NoRule("unreadable handicap selection")
    if not (low.startswith("over") or low.startswith("under")):
        raise _NoRule("unreadable over/under selection")
    value = pair[0] if cm["side"] == "home" else (pair[1] if cm["side"] == "away" else pair[0] + pair[1])
    return _tot(low.startswith("over"), value, ln)


# "<Name> (<Team>) <N>+" is the only shape SportyBet 776/777 emit (tools/testdata/v6_engine_2026-11-12.json.gz); an
# "Over/Under <n.5>" tail is accepted too. Name is "Surname, First" or "First Surname".
_PLAYER_SEL = re.compile(r"^(.+?)\s*(?:\(([^)]*)\))?\s*(?:(\d+)\+|(over|under)\s+(\d+(?:\.\d+)?))$", re.I)


def _name_tokens(name: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", " ", plain.replace("-", " ")).split()


def _name_match(want: list[str], have: list[str]) -> int:
    """2 = same name tokens, 1 = every token of the shorter name is in the other (a single letter is an initial), else 0."""
    if sorted(want) == sorted(have):
        return 2
    short, long_ = sorted((want, have), key=len)
    full = [t for t in short if len(t) > 1]
    if not full or not all(t in long_ for t in full):
        return 0
    rest = list(long_)
    for t in full:
        rest.remove(t)
    return 1 if all(any(x.startswith(t) for x in rest) for t in short if len(t) == 1) else 0


def _find_player(players: dict, name: str) -> Optional[dict]:
    """The one player record matching `name`; an unknown or ambiguous name is _NoRule, never a guess."""
    want = _name_tokens(name)
    scored = [(_name_match(want, _name_tokens(k)), v) for k, v in players.items()]
    for level in (2, 1):
        hit = [v for sc, v in scored if sc == level]
        if len(hit) == 1:
            return hit[0]
        if len(hit) > 1:
            raise _NoRule(f"player name {name!r} matches {len(hit)} players in the feed")
    raise _NoRule(f"player {name!r} is not in the player-stats feed")


def _player_sel(sel: str):
    m = _PLAYER_SEL.match(sel.strip())
    if not m or not _name_tokens(m.group(1)):
        raise _NoRule("unreadable player-shots selection")
    return m.group(1), m.group(3), m.group(4), m.group(5)


def _grade_player_shots(stat: str, sel: str, r: grading.MatchResult) -> str:
    name, plus, side, line = _player_sel(sel)
    if not r.player_shots:
        raise _NoRule("player shots absent")
    rec = _find_player(r.player_shots, name)
    if rec.get("played") is False:
        return "push"                           # the feed says he did not play: stake refunded
    n = rec.get(stat)
    if n is None:
        raise _NoRule(f"player {stat} count absent")
    if plus:
        return "win" if n >= int(plus) else "loss"
    return "win" if (n > float(line)) == (side.lower() == "over") else "loss"


def _grade(b: dict, r: grading.MatchResult) -> str:
    try:
        owned = goal_rules.grade(b, r)          # half results, odd/even, exact goals, correct score, HT/FT, half combos
    except goal_rules.GoalRuleError as err:
        raise _NoRule(str(err)) from err
    if owned is not None:
        return owned
    mn = str(b.get("market_name") or "")
    sp = b.get("specifier") or ""
    low = str(b.get("selection_desc") or "").lower()
    sel = str(b.get("selection_desc") or "")
    h, a = r.home_goals, r.away_goals
    have_ht = r.home_goals_ht is not None and r.away_goals_ht is not None
    h1, a1 = (r.home_goals_ht, r.away_goals_ht) if have_ht else (None, None)
    h2, a2 = (h - h1, a - a1) if have_ht else (None, None)

    def need_ht():
        if not have_ht:
            raise _NoRule("half-time score absent")

    def half(mn_: str):
        if mn_.startswith("1st"):
            need_ht()
            return h1, a1
        if mn_.startswith("2nd"):
            need_ht()
            return h2, a2
        return h, a

    def corners():
        if r.corners is None:
            raise _NoRule("corner count absent")
        return r.corners

    over = low.startswith("over")
    L = _spec(sp, "total")
    if mn == "1X2":
        return "win" if _res(h, a) == {"home": "1", "draw": "X", "away": "2"}[low] else "loss"
    if mn in ("Double Chance", "1st Half - Double Chance", "2nd Half - Double Chance"):
        x, y = half(mn)
        cov = {"home or draw": "1X", "draw or away": "X2", "home or away": "12"}[low]
        return "win" if _res(x, y) in cov else "loss"
    if mn == "Draw No Bet":
        rr = _res(h, a)
        return "push" if rr == "X" else ("win" if rr == {"home": "1", "away": "2"}[low] else "loss")
    if mn in ("Home No Bet", "Away No Bet"):
        rr = _res(h, a)
        if rr == ("1" if mn.startswith("Home") else "2"):
            return "push"
        tg = {{"home": "1", "draw": "X", "away": "2"}[t.strip()] for t in low.replace(" or ", ",").split(",")}
        return "win" if rr in tg else "loss"
    if mn in ("GG/NG", "1st Half - GG/NG", "2nd Half - GG/NG"):
        x, y = half(mn)
        return _yn(x > 0 and y > 0, low in ("yes", "gg"))
    if mn in ("Over/Under", "1st Half - Over/Under", "2nd Half - Total", "Home O/U", "Away O/U", "1st Half - Home O/U",
              "1st Half - Away O/U", "2nd Half - Home Team Total", "2nd Half - Away Team Total"):
        x, y = half(mn)
        t = x if "Home" in mn else (y if "Away" in mn else x + y)
        return _tot(over, t, _num(sel))
    if mn in ("Home Team Total Corners", "Away Team Total Corners", "Corners - Over/Under"):
        c = corners()
        t = c[0] if mn.startswith("Home") else (c[1] if mn.startswith("Away") else c[0] + c[1])
        return _tot(over, t, _num(sel))
    if mn in ("Corner Handicap", "Handicap"):
        pair = corners() if mn == "Corner Handicap" else (h, a)
        m = re.search(r"\(([^)]*)\)", sel)
        ln = _num(m.group(1)) if m else None
        return _hcp(pair[0], pair[1], ln) if low.startswith("home") else _hcp(pair[1], pair[0], ln)
    if mn.startswith("Goal Bounds"):
        m = re.match(r"(\d+)-(\d+)(\+?)", sel)
        if not m:
            raise _NoRule("unreadable goal-bound range")
        lo, hi = int(m.group(1)), int(m.group(2))
        cnt = h + a if mn == "Goal Bounds" else (h if "Home" in mn else a)
        top = 5 if mn == "Goal Bounds" else 3
        # 'a-b+' is open-ended (goals >= a); a bare 'a-b' keeps the original top-band rule.
        return grading.grade_bound(cnt, lo, 10**6 if (m.group(3) or hi >= top) else hi)
    if mn == "Excluded Goals - 1st Half":       # first-half goals (the market the engine emitted before 2026-11-02); unchanged rule
        need_ht()
        plus = sel.endswith("+")
        x = int(sel.rstrip("+"))
        t = h1 + a1
        return "loss" if (t >= x if plus else t == x) else "win"
    if mn == "Excluded Goals":                  # total goals; '0'/'1' = not that number, '5+' = fewer than 5
        m = re.fullmatch(r"\s*(\d+)(\+?)\s*", sel)
        if not m:
            raise _NoRule("unreadable excluded-goals selection")
        x, plus = int(m.group(1)), bool(m.group(2))
        return "win" if (h + a < x if plus else h + a != x) else "loss"
    if mn == "1X2 - 1UP":                       # wins if the team EVER led by a goal
        # Goal order is unknown unless the result carries a timeline (`ever_led`). Without one a row is graded only when
        # the score pattern PROVES the outcome in either direction (x/y = this side's / the other side's goals):
        #   won   : x > y (won the match, so it led at some point) | ahead at half time
        #   lost  : x == 0 | scored nothing at half time and no more than y1 in total (no order of goals reaches a lead)
        #   undecidable: scored but drew/lost and was not ahead at half time -> unsettleable, never graded either way.
        if low not in ("home", "away"):
            raise _NoRule("unreadable 1UP selection")
        x, y = (h, a) if low == "home" else (a, h)
        if x > y:
            return "win"                        # winning at full time means it led at some point
        led = getattr(r, "ever_led", None)      # optional (home_led, away_led) from a goal timeline
        if led is not None:
            return _yn(bool(led[0] if low == "home" else led[1]), True)
        if x == 0:
            return "loss"                       # a side with no goals can never have led
        if have_ht:
            x1, y1 = (h1, a1) if low == "home" else (a1, h1)
            if x1 > y1:
                return "win"
            if x1 == 0 and x <= y1:
                return "loss"                   # never led in 1H (0 goals); in 2H even all its goals first only reach y1
        raise _NoRule("1UP undecidable: team scored but did not win and was not ahead at half time; "
                      "no goal timeline, so it may or may not have led before level/trailing")
    if mn == "Next Goal":
        if _spec(sp, "goalnr") != 1:
            raise _NoRule("only goalnr=1 (first goal) is graded")
        if low not in ("home", "away", "none", "no goal", "no goals"):
            raise _NoRule("unreadable next-goal selection")
        if h + a == 0:
            return "win" if low.startswith("no") else "loss"
        if low.startswith("no"):
            return "loss"
        side = getattr(r, "first_goal_side", None)      # optional 'home'/'away' from a goal timeline
        if side not in ("home", "away"):
            if a == 0:
                side = "home"
            elif h == 0:
                side = "away"
            elif have_ht and h1 + a1 > 0 and (h1 == 0 or a1 == 0):
                side = "home" if a1 == 0 else "away"       # only one side had scored by half time, so it scored first
            else:
                raise _NoRule("first goal side unknown: both sides scored and no goal timeline")
        return "win" if side == low else "loss"
    if mn == "Highest Scoring Half":            # '1st half' / '2nd half' / 'Equal'
        need_ht()
        want = {"1st half": "1h", "2nd half": "2h", "equal": "equal"}.get(low)
        if want is None:
            raise _NoRule("unreadable Highest Scoring Half selection")
        out = grading.grade_highest_half(h, a, want, ((h1, a1), (h2, a2)))
        if out is None:
            raise _NoRule("Highest Scoring Half not gradeable")
        return out
    if mn in ("Home Team Clean Sheet", "Away Team Clean Sheet"):
        return _yn((a if mn.startswith("Home") else h) == 0, low == "yes")
    if mn in ("Home Team Win To Nil", "Away Team Win To Nil"):
        v = (h > a and a == 0) if mn.startswith("Home") else (a > h and h == 0)
        return _yn(v, low == "yes")
    if mn in ("Home To Win Both Halves", "Away To Win Both Halves", "Home To Win Either Half", "Away To Win Either Half",
              "Home To Score In Both Halves", "Away To Score In Both Halves"):
        need_ht()
        x1, y1, x2, y2 = (h1, a1, h2, a2) if mn.startswith("Home") else (a1, h1, a2, h2)
        v = (x1 > y1 and x2 > y2) if "Win Both" in mn else ((x1 > y1 or x2 > y2) if "Either" in mn else (x1 > 0 and x2 > 0))
        return _yn(v, low == "yes")
    if mn in ("Both Halves Over X.5", "Both Halves Under X.5"):
        need_ht()
        if L is None:
            raise _NoRule("no total in the specifier")
        t1, t2 = h1 + a1, h2 + a2
        return _yn((t1 > L and t2 > L) if "Over" in mn else (t1 < L and t2 < L), low == "yes")
    m = re.match(r"(Home Team|Away Team|Draw) Or (Over|Under) X\.5$", mn)
    if m:
        if L is None:
            raise _NoRule("no total in the specifier")
        who = {"Home Team": "1", "Away Team": "2", "Draw": "X"}[m.group(1)]
        v = _res(h, a) == who or ((h + a) > L if m.group(2) == "Over" else (h + a) < L)
        return _yn(v, low == "yes")
    m = re.match(r"(Home Team|Away Team|Draw) Or GG/NG$", mn)
    if m:
        who = {"Home Team": "1", "Away Team": "2", "Draw": "X"}[m.group(1)]
        return _yn(_res(h, a) == who or (h > 0 and a > 0), low == "yes")
    if mn in ("Double Chance & Total", "Double Chance & GG/NG", "Over/Under & GG/NG", "1X2 & Over/Under", "1X2 & GG/NG"):
        # two-part combos: both parts must hold; the selection text is 'part & part' (e.g. 'Home/Draw & Over 1.5', 'Away & yes')
        parts = [p.strip().lower() for p in sel.split("&")]
        if len(parts) != 2:
            raise _NoRule("unreadable combo selection")
        res_cover = {"home": "1", "away": "2", "draw": "X", "home/draw": "1X", "draw/away": "X2", "home/away": "12"}

        def part_holds(p: str) -> bool:
            if p in res_cover:
                return _res(h, a) in res_cover[p]
            if p in ("yes", "no"):
                return (h > 0 and a > 0) == (p == "yes")
            m2 = re.fullmatch(r"(over|under)\s+(\d+\.5)", p)
            if not m2:
                raise _NoRule("unreadable combo part")
            return (h + a > float(m2.group(2))) if m2.group(1) == "over" else (h + a < float(m2.group(2)))

        return "win" if all(part_holds(p) for p in parts) else "loss"
    if mn == "Multiscores":                     # SportyBet market 551: score list parsed from the selection text
        out = grading.grade_multiscore(h, a, sel)
        if out is None:
            raise _NoRule("unreadable Multiscores selection")
        return out
    cm = market_registry.count_entry(mn)
    if cm:
        return _grade_count(cm, b, r)
    ps = market_registry.player_shots_entry(mn)
    if ps:
        return _grade_player_shots(ps["stat"], sel, r)
    raise _NoRule(f"no book_as rule for market {mn!r}")


#: Fixed results has_rule() grades a book_as on: every probe carries half-time and corners, so only a missing rule
#: (or an unreadable selection text) can fail.
_COUNTS = dict(corners_1h=(2, 1), cards=(2, 1), cards_1h=(1, 0), yellow=(2, 1), red=(0, 0), shots=(12, 9),
               sot=(4, 3), offsides=(2, 1), fouls=(11, 10))
_PROBES = (
    grading.MatchResult(home_goals=1, away_goals=1, home_goals_ht=1, away_goals_ht=0, corners=(5, 4), **_COUNTS),
    grading.MatchResult(home_goals=0, away_goals=0, home_goals_ht=0, away_goals_ht=0, corners=(3, 2), **_COUNTS),
    grading.MatchResult(home_goals=2, away_goals=1, home_goals_ht=0, away_goals_ht=1, corners=(6, 6), **_COUNTS),
)


def has_rule(book_as: Any) -> bool:
    """True when this module can grade the leg: `_grade` settles every probe result without `_NoRule` or an error.
    Read-only helper for the v6 pool (it never changes how a leg is graded)."""
    if not isinstance(book_as, dict) or not book_as.get("market_name"):
        return False
    if market_registry.player_shots_entry(str(book_as["market_name"])):
        try:                                    # needs per-player data no probe result carries: the text must be readable
            _player_sel(str(book_as.get("selection_desc") or ""))
        except _NoRule:
            return False
        return True
    try:
        for r in _PROBES:
            _grade(book_as, r)
    except Exception:
        return False
    return True


def grade_book_as(
    book_as: Any, result: grading.MatchResult, odds: Optional[float] = None
) -> tuple[Optional[grading.Grade], Optional[str]]:
    """`(Grade, None)` or `(None, reason)`. Never raises."""
    if not isinstance(book_as, dict) or not book_as.get("market_name"):
        return None, "no book_as on the leg - nothing to grade it from"
    try:
        outcome = _grade(book_as, result)
    except _NoRule as err:
        return None, str(err)
    except Exception as err:        # a malformed selection text is a refusal, never a guess
        return None, f"book_as unreadable ({type(err).__name__}: {err})"
    return (
        grading.Grade(outcome=outcome, pnl=grading.pnl_units(outcome, odds), reason=f"book_as {book_as.get('market_name')} -> {outcome}"),
        None,
    )
