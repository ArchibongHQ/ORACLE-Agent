"""[2026-10-02 C1] Whole-board / whole-slip grading for shipped legs.

WHY THIS MODULE EXISTS
----------------------
Plan §5 C1 requires the daily settlement to grade *every* shipped row and every
slip leg, including whole/half/quarter Asian handicaps and Asian totals. The
plan names the audit fork's `settlement.py` (now `tools/settlement/settlement.py`) as the place that grading already
lives. It does not: `settlement.py` is a *reporting* module over the Python
ledger (summary / by_corr / by_league / by_market / calibration /
by_odds_band / draw_bias) and contains no grading function at all — that line of
the plan does not match the code. So this module is the grading. It lives in the
same package so the ledger vocabulary (`result in {W,L,P,V,U}`, `profit`) stays
one vocabulary, and `settle_daily.py` writes rows that `settlement.settled()` /
`settlement.summary()` read with no translation layer.

THE TWO GRADING PATHS THAT ALREADY EXIST, AND WHY THIS IS THE THIRD
-------------------------------------------------------------------
* `packages/runtime/src/calibrationFeed.ts::settlePick` — the TypeScript
  calibration-ledger settler. Its `asian_handicap` case grades whole/half/quarter
  AH correctly (the floor / half-ceil split) and that rule is reproduced here
  exactly. Its `goals_ou` case, however, is `total === line -> push` with no
  quarter split, which is WRONG for the two most common Asian totals the engine
  prices (2.25 and 2.75 half-win / half-loss at 2 or 3 goals) and cannot express
  a half-settlement at all. It also has no HT score (so no 2nd-half market) and no
  corner/SOT counts. The 2.25/2.75 gap is named in the hand-off as the TS mirror
  still owed.
* the retired audit fork's `audit_run.py` (deleted in P10) — the independent
  audit's *pricing* path. It computed push-aware EV but never graded a shipped leg.

LINE-VOCABULARY LAWS (a wrong line silently inverts a settlement)
----------------------------------------------------------------
* A **whole** line (`2.0`, `-1.0`) pushes on an exact hit and can never half-settle.
* A **half** line (`2.5`, `-0.5`) can never push and can never half-settle.
* A **quarter** line (`2.25`, `2.75`, `-0.25`) is two half-stakes on the two
  surrounding half lines, so it is `win`, `loss`, `push` (two pushes) or a
  `half-win` / `half-loss` split. `win+loss` is impossible because the two lines
  differ by exactly 0.5 on an integer goal margin.
* A line that is neither a multiple of 0.25 nor lands exactly on a quarter split
  (`2.1`) is a BUG in the feed: `grade_leg` returns None with a reason. It never
  guesses, because a guessed line is how a settlement gets inverted.

MISSING IS NOT ZERO
-------------------
Every entry point returns `None` (never a fabricated result) when the input it
needs is absent: no HT score for a half-scoped market, no corner count for a
corners market. `settle_daily.py` counts those as `unsettleable` WITH the
reason, because a settled-looking row built on a defaulted 0 is the exact
fabrication plan §0.6 forbids ("Missing ⇒ null + documented. Zero is not missing").
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Literal, Optional

Outcome = Literal["win", "half-win", "push", "half-loss", "loss"]

#: `settlement.py` ledger vocabulary, kept here so the two modules cannot drift:
#: `settle_daily.py` writes these letters and `settlement.settled()` filters on
#: exactly `W`/`L`.
RESULT_LETTER: dict[str, str] = {
    "win": "W",
    "loss": "L",
    "push": "P",
    "half-win": "V",
    "half-loss": "U",
}

#: Stake fraction returned by each outcome. A half-win returns half the win, a
#: half-loss half the loss — the P&L a bookmaker actually pays.
_STAKE_FRACTION: dict[str, float] = {
    "win": 1.0,
    "half-win": 0.5,
    "push": 0.0,
    "half-loss": -0.5,
    "loss": -1.0,
}


def pnl_units(outcome: str, odds: Optional[float]) -> Optional[float]:
    """Profit in units staked, or None when no price was captured.

    None (not 0.0) when odds are missing: a win with no price recorded is an
    unknown P&L, and 0.0 would read as "broke even".
    """
    if odds is None:
        return None
    try:
        o = float(odds)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(o) or o <= 1.0:
        return None
    frac = _STAKE_FRACTION.get(outcome)
    if frac is None:
        return None
    return (o - 1.0) * frac if frac > 0 else frac


@dataclass(frozen=True)
class MatchResult:
    """One settled fixture, as far as the grading needs to know.

    `home_goals_ht` / `away_goals_ht` are the HALF-TIME score, carried
    separately rather than folded into the FT score at parse time: a fixture
    whose FT is known but whose HT is not is genuinely half-settleable and must
    not be back-solved from the FT.
    """

    home_goals: int
    away_goals: int
    home_goals_ht: Optional[int] = None
    away_goals_ht: Optional[int] = None
    corners: Optional[tuple[int, int]] = None
    shots_on_target: Optional[tuple[int, int]] = None
    # §23.13 (WS9-E): specials counts from match_details (all optional; None =
    # missing, never zero — "Missing ⇒ null + documented").
    corners_1h: Optional[tuple[int, int]] = None
    # cards / cards_1h count every card as 1. Bookings markets do NOT read them directly: see bookings_counts().
    cards: Optional[tuple[int, int]] = None           # yellow + red, FT
    cards_1h: Optional[tuple[int, int]] = None        # yellow + red, 1H
    # yellow = cautions EXCLUDING a second yellow (Sportradar type 40); red =
    # dismissals = straight red (50) + yellow/red (45). A two-yellow sending-off
    # is therefore 1 yellow + 1 red (2 cards, 35 booking points).
    yellow: Optional[tuple[int, int]] = None
    red: Optional[tuple[int, int]] = None
    offsides: Optional[tuple[int, int]] = None
    fouls: Optional[tuple[int, int]] = None
    shots: Optional[tuple[int, int]] = None           # all shots (on + off + blocked)
    sot: Optional[tuple[int, int]] = None             # shots on target, match_details (read via _sot_counts)
    # Goal-order hook (no results feed carries goal minutes/order yet): (home_ever_led, away_ever_led) from a goal
    # timeline. Only "1X2 - 1UP" reads it; None = goal order unknown.
    ever_led: Optional[tuple[bool, bool]] = None
    # Per-player counts {name: {"shots": int|None, "sot": int|None, "played": bool|None}} (tools/fetch_player_shots.py).
    # None = no player feed for this match; a player absent from the dict is unknown, never zero.
    player_shots: Optional[dict] = None
    source: str = "unknown"

    @property
    def second_half(self) -> Optional[tuple[int, int]]:
        """(2H home, 2H away), or None when the HT score was never captured."""
        if self.home_goals_ht is None or self.away_goals_ht is None:
            return None
        return (self.home_goals - self.home_goals_ht, self.away_goals - self.away_goals_ht)

    @property
    def first_half(self) -> Optional[tuple[int, int]]:
        if self.home_goals_ht is None or self.away_goals_ht is None:
            return None
        return (self.home_goals_ht, self.away_goals_ht)


def bookings_counts(result: MatchResult, half: str = "ft") -> Optional[tuple[int, int]]:
    """(home, away) BOOKINGS as SportyBet counts them: a yellow card is 1 booking and a red card 2; the second yellow
    that leads to a red is not counted on its own. SportyBet's Football Markets help article says so (login-gated; read
    as indexed search text on 2026-11-17, matching a third-party SportyBet guide). `yellow` already excludes the second
    yellow and `red` includes yellow/red, so a two-yellow sending-off is 1 + 2 = 3, a straight red alone 2.
    First half: the results feed has only a colour-blind first-half total (`cards_1h`), so it is weighed only when no
    red card was shown in the whole match (then every first-half card was a yellow). None = cannot be graded."""
    if result.yellow is None or result.red is None:
        return None
    if half == "1h":
        if result.cards_1h is None or tuple(result.red) != (0, 0):
            return None
        return result.cards_1h
    return (result.yellow[0] + 2 * result.red[0], result.yellow[1] + 2 * result.red[1])


def _sot_counts(result: MatchResult) -> Optional[tuple[int, int]]:
    """The ONE shots-on-target pair every SOT rule reads.

    `sot` (match_details type 125, written by `fetch_results._counts_to_recorded`)
    and `shots_on_target` (the match result's `shotsontarget`) are the same stat
    from two sources; `sot` wins when both exist. Total shots (`shots`) is a
    different stat and is never substituted for either.
    """
    return result.sot if result.sot is not None else result.shots_on_target


@dataclass(frozen=True)
class Grade:
    """A graded leg. `pnl` is None when no price was captured; `reason` is the audit string."""

    outcome: Outcome
    pnl: Optional[float]
    reason: str

    @property
    def result_letter(self) -> str:
        return RESULT_LETTER[self.outcome]


# ── line arithmetic ──────────────────────────────────────────────────────────

def quarter_split(line: float) -> Optional[tuple[float, float]]:
    """The two half-stakes a QUARTER line splits into, else None.

    `2.25 -> (2.0, 2.5)`, `2.75 -> (2.5, 3.0)`, `-0.25 -> (-0.5, 0.0)`, `-0.75 ->
    (-1.0, -0.5)`. Whole and half lines return None — they do not split.

    BOTH fractional parts split the same way, `line ± 0.25`, and that is the whole
    rule. An earlier version of this function used `line ± 0.75` for the 0.75
    case, which is not a split at all: it turned Over 2.75 into half Over 2.0 +
    half Over 3.0, so a 2-goal match came back HALF-LOSS (2.0 pushes) instead of
    the correct full LOSS (both halves lose), and AH -0.25 into half -1.0 + half
    +0.5 instead of half -0.5 + half 0.0. The two rules agree for the 0.25 part,
    which is exactly why the error survived the first round of tests; the 0.75
    part is what a quarter handicap line always produces.
    """
    frac = line - math.floor(line)
    if abs(frac - 0.25) < 1e-9 or abs(frac - 0.75) < 1e-9:
        return (line - 0.25, line + 0.25)
    return None


def is_quarter(line: float) -> bool:
    return quarter_split(line) is not None


def is_whole(line: float) -> bool:
    return abs(line - round(line)) < 1e-9


def is_half(line: float) -> bool:
    """A half line is a half-integer: 0.5, 1.5, 2.5 … (and -0.5)."""
    doubled = line * 2
    return abs(doubled - round(doubled)) < 1e-9 and not is_whole(line)


def is_settleable_line(line: float) -> bool:
    return is_whole(line) or is_half(line) or is_quarter(line)


def _grade_single_line(margin: float) -> Optional[Outcome]:
    """Grade a whole/half line against a goal margin (integer margins only)."""
    if abs(margin * 2 - round(margin * 2)) > 1e-9:
        return None
    if margin > 0:
        return "win"
    if margin < 0:
        return "loss"
    return "push"


def _combine(a: Outcome, b: Outcome) -> Outcome:
    """Two half-stakes -> one quarter-line verdict, by AVERAGING the stakes.

    Averaging the returned-stake fractions is the only rule that gets every pair
    right, including the ones that are easy to get backwards: a quarter line is
    50% on each of two half lines, so `push + loss` is a HALF-LOSS (half the stake
    came back, half was lost) and `push + win` is a HALF-WIN. Treating a push as
    "no result" instead would report Over 2.25 at exactly 2 goals as a clean loss.
    """
    mean = (_STAKE_FRACTION[a] + _STAKE_FRACTION[b]) / 2.0
    for name, frac in _STAKE_FRACTION.items():
        if abs(frac - mean) < 1e-9:
            return name  # type: ignore[return-value]
    # Unreachable for a legal quarter line (the two halves differ by 0.5 on an
    # integer goal margin, so win+loss cannot occur). Kept explicit rather than
    # silently returning something a quarter line never means.
    raise ValueError(f"illegal quarter-line combination {a}+{b} (fraction {mean})")


#: Verdict on the Over side -> the same point in outcome space seen from Under.
#: Half settlements are included: the half that pushes on the Over side is the
#: half that pushes on the Under side, and a half-win on Over is a half-loss on
#: Under. Omitting them makes any quarter total raise KeyError.
_UNDER_FLIP: dict[str, Outcome] = {
    "win": "loss",
    "half-win": "half-loss",
    "push": "push",
    "half-loss": "half-win",
    "loss": "win",
}


def grade_asian_total(total: float, line: float, side: Literal["over", "under"]) -> Optional[Outcome]:
    """Grade an ASIAN TOTAL (whole / half / quarter) on a goal count.

    The margin is `total - line`; `side` flips the verdict. A quarter line splits
    into its two surrounding half lines, which is how an Over 2.25 half-wins at
    exactly 2 goals — the case `calibrationFeed.settlePick` grades as a push.
    """
    if not is_settleable_line(line):
        return None
    split = quarter_split(line)
    if split is not None:
        first = _grade_single_line(total - split[0])
        second = _grade_single_line(total - split[1])
        if first is None or second is None:
            return None
        out = _combine(first, second)
    else:
        out = _grade_single_line(total - line)
        if out is None:
            return None
    if side == "under":
        # An Under verdict is the mirror of the Over verdict at the same
        # outcome-space point, INCLUDING the quarter-line half settlements: a
        # half-loss on the Over side is a half-WIN on the Under side, because the
        # stake that came back is the stake that was not lost. An earlier version
        # flipped only win/loss/push and raised KeyError("half-loss") on any
        # quarter line — i.e. the settlement CRASHED rather than reporting a
        # result on exactly the markets the overhaul promoted.
        return _UNDER_FLIP[out]
    return out


def grade_asian_handicap(goals_for: int, goals_against: int, line: float) -> Optional[Outcome]:
    """Grade an ASIAN HANDICAP for one side.

    The settled quantity is the ADJUSTED GOAL DIFFERENCE `d = goals_for - goals_against + line`,
    so a positive line is a gift to the backed side and a negative line is a handicap.
    A quarter line is two half-stakes on its two surrounding lines, and each leg
    carries its OWN adjusted difference — `d(line - 0.25)` and `d(line + 0.25)` —
    not one shared difference compared against both.

    That distinction is load-bearing. On AH -0.25 with a 1-1 draw: `d(0) = 0`
    pushes while `d(-0.5) = -0.5` loses, so the verdict is a HALF-LOSS. Grading
    both legs against a single adjusted difference would compare one number with
    two lines and get a half-loss reported as a push or as a full loss.

    The half-stake averaging in `_combine` also keeps `win + loss` unreachable
    here, which is what its comment claims: `d` differs between the two legs by
    exactly 0.5, so when one leg is 0 (possible only on the whole-line leg) the
    other is ±0.5.
    """
    d = goals_for - goals_against
    split = quarter_split(line)
    if split is not None:
        first = _grade_single_line(d + split[0])
        second = _grade_single_line(d + split[1])
        if first is None or second is None:
            return None
        return _combine(first, second)
    return _grade_single_line(d + line)


def grade_double_chance(home: int, away: int, covers: frozenset[str]) -> Outcome:
    """1X / 12 / X2 on a score. `covers` is the set of 1X2 outcomes that win."""
    actual = "home" if home > away else ("away" if home < away else "draw")
    return "win" if actual in covers else "loss"


def grade_draw_no_bet(home: int, away: int, side: Literal["home", "away"]) -> Outcome:
    if home == away:
        return "push"
    won = (home > away) if side == "home" else (away > home)
    return "win" if won else "loss"


def grade_btts(home: int, away: int, want_yes: bool) -> Outcome:
    both = home > 0 and away > 0
    return "win" if both == want_yes else "loss"


def grade_bound(count: int, lo: int, hi: int) -> Outcome:
    """`Goal Bounds - n within [lo, hi]` inclusive. Never a push."""
    return "win" if lo <= count <= hi else "loss"


def _split_halves(h: int, a: int, line) -> Optional[tuple[tuple[int, int], tuple[int, int]]]:
    """``((h1, a1), (h2, a2))`` from an ``(ht_tuple, ft_tuple)`` line, else None.

    The WS9-E half rules are called from ``_grade_full(h, a, ...)`` which only
    sees one score window, so they take the half split as ``line`` =
    ``((h1, a1), (h2, a2))`` (what ``fetch_results`` writes from
    ``match_details``). A missing/malformed split is None (unsettleable, never
    guessed from the FT score alone).
    """
    try:
        (h1, a1), (h2, a2) = line
        h1, a1, h2, a2 = int(h1), int(a1), int(h2), int(a2)
    except (TypeError, ValueError):
        return None
    if h1 + h2 != h or a1 + a2 != a or min(h1, a1, h2, a2) < 0:
        return None
    return (h1, a1), (h2, a2)


#: Market stems whose rule needs the (1H, 2H) score split.
_HALF_SPLIT_PREFIXES = ("wbh_", "hsh_", "team_scores_both_halves_")


def _result_split(result: "MatchResult") -> Optional[tuple[tuple[int, int], tuple[int, int]]]:
    """``((h1, a1), (h2, a2))`` from the MatchResult HT/FT scores, else None."""
    fh, sh = result.first_half, result.second_half
    if fh is None or sh is None:
        return None
    return fh, sh


def grade_win_both_halves(h: int, a: int, side: Literal["home", "away"], line=None) -> Optional[Outcome]:
    """WBH: the side OUTSCORES the opponent in BOTH halves (level either half loses)."""
    halves = _split_halves(h, a, line)
    if halves is None:
        return None
    (h1, a1), (h2, a2) = halves
    won = [(h1 > a1, h2 > a2) if side == "home" else (a1 > h1, a2 > h2)]
    return "win" if all(won[0]) else "loss"


def grade_highest_half(h: int, a: int, want: str, line=None) -> Optional[Outcome]:
    """HSH: which half had more TOTAL goals (1h / 2h / equal, plus team forms)."""
    halves = _split_halves(h, a, line)
    if halves is None:
        return None
    (h1, a1), (h2, a2) = halves
    t1, t2 = h1 + a1, h2 + a2
    w = (want or "").lower()
    # Close-out WP-3.2: the team-level books ("Home Highest Scoring Half") come
    # in three outcomes; the FT branch only knew the 1H form. Map the aliases
    # before the match-total branches so "h"/"a" cannot fall through to a 3-way
    # match read.
    if w in ("h", "home"):
        w = "home_1h"
    if w in ("a", "away"):
        w = "away_1h"
    if w in ("home_2h", "away_2h", "home_eq", "away_eq"):
        side = "home" if w.startswith("home") else "away"
        s1 = h1 if side == "home" else a1
        s2 = (h - h1) if side == "home" else (a - a1)
        if w.endswith("_eq"):
            return "win" if s1 == s2 else "loss"
        return "win" if s2 > s1 else "loss"
    if w in ("1h", "first", "first_half", "home_1h", "away_1h"):
        if "home" in w or "away" in w:
            side = "home" if "home" in w else "away"
            s1 = h1 if side == "home" else a1
            s2 = (h - h1) if side == "home" else (a - a1)
            if s1 == s2:
                return "loss"  # equal split loses, as match HSH (own Equal outcome)
            return "win" if s1 > s2 else "loss"
        if t1 == t2:
            # Highest Scoring Half is a 3-way book with its own Equal outcome
            # (`hsh_eq`), so a tied split LOSES the 1H leg; it is not a push.
            return "loss"
        return "win" if t1 > t2 else "loss"
    if w in ("2h", "second", "second_half", "home_2h", "away_2h"):
        if "home" in w or "away" in w:
            side = "home" if "home" in w else "away"
            s1 = h1 if side == "home" else a1
            s2 = (h - h1) if side == "home" else (a - a1)
            if s1 == s2:
                return "loss"  # equal split loses, as match HSH (own Equal outcome)
            return "win" if s2 > s1 else "loss"
        if t1 == t2:
            return "loss"
        return "win" if t2 > t1 else "loss"
    if w in ("equal", "draw", "tie"):
        return "win" if t1 == t2 else "loss"
    return None


def grade_team_scores_both_halves(h: int, a: int, side: Literal["home", "away"], line=None) -> Optional[Outcome]:
    """Team scores >= 1 in BOTH halves (level/scoreless either half loses)."""
    halves = _split_halves(h, a, line)
    if halves is None:
        return None
    (h1, a1), _ = halves
    h2, a2 = h - h1, a - a1
    s = (h1, h2) if side == "home" else (a1, a2)
    return "win" if (s[0] >= 1 and s[1] >= 1) else "loss"


def grade_either_half(
    home_ht: int, away_ht: int, home_ft: int, away_ft: int, side: Literal["home", "away"]
) -> Outcome:
    """`Home/Away Either Half` — the side leads at EITHER half-time or full-time.

    A win in either window settles the bet, so this wins if the side led at the
    break OR leads at the final whistle. It pushes only when the side was never
    ahead and the two windows cannot resolve: level at HT and level at FT.
    Returns None when the half-time score is absent — a half-scoped market
    cannot be graded from the full-time score alone, and guessing one would
    fabricate the only input that decides it.
    """
    led_ht = (home_ht > away_ht) if side == "home" else (away_ht > home_ht)
    led_ft = (home_ft > away_ft) if side == "home" else (away_ft > home_ft)
    if led_ht or led_ft:
        return "win"
    trailed_ht = (home_ht < away_ht) if side == "home" else (away_ht < home_ht)
    trailed_ft = (home_ft < away_ft) if side == "home" else (away_ft < home_ft)
    if trailed_ht and trailed_ft:
        return "loss"
    return "push"  # never ahead, and the two windows did not both go against it


def grade_side_or_total(
    home: int,
    away: int,
    side: Literal["home", "away", "draw"],
    line: float,
) -> Outcome:
    """`Home/Away/Draw or Over n` — the side wins the match (or, for `draw`, the
    match is drawn) OR the total clears n.

    A union of two mutually exclusive legs, so it can never push: exactly one of
    the two conditions holds or neither does. `line` is the total-goals line.
    [2026-10-11] `draw` added: `draw_or_over25` used to fall through the
    `"home" if startswith("home") else "away"` choice in `_grade_full` and was
    graded as `away_or_over25`, i.e. every "Draw or Over N - No" learning row
    carried the wrong outcome.
    """
    side_won = {"home": home > away, "away": away > home, "draw": home == away}[side]
    total_over = (home + away) > line
    return "win" if (side_won or total_over) else "loss"


_MS_SCORE = re.compile(r"(\d+)\s*:\s*(\d+)")
#: SportyBet "Multiscores" (market 551): 11 mutually exclusive outcomes covering every regular-time score.
MULTISCORE_LABELS: tuple[str, ...] = (
    "1:0, 2:0 or 3:0", "0:1, 0:2 or 0:3", "4:0, 5:0 or 6:0", "0:4, 0:5 or 0:6",
    "2:1, 3:1 or 4:1", "1:2, 1:3 or 1:4", "3:2, 4:2, 4:3 or 5:1", "2:3, 2:4, 3:4 or 1:5",
    "Other Homewin", "Other Awaywin", "Draw",
)


def _multiscore_named() -> set[tuple[int, int]]:
    return {(int(x), int(y)) for lab in MULTISCORE_LABELS for x, y in _MS_SCORE.findall(lab)}


def grade_multiscore(home: int, away: int, label: str) -> Optional[Outcome]:
    """`win`/`loss` for a Multiscores outcome label (scores are home:away), None for an unreadable label.

    The score list is parsed from the label; `Other Homewin` / `Other Awaywin` are any home / away win not
    named in another group, `Draw` any draw. Exactly one of the 11 labels wins for every score.
    """
    lab = " ".join(str(label or "").split())
    low = lab.lower()
    if low == "draw":
        return "win" if home == away else "loss"
    if low in ("other homewin", "other awaywin"):
        side_won = home > away if low == "other homewin" else away > home
        return "win" if side_won and (home, away) not in _multiscore_named() else "loss"
    pairs = {(int(x), int(y)) for x, y in _MS_SCORE.findall(lab)}
    if not pairs:
        return None
    return "win" if (home, away) in pairs else "loss"


# ── market-type parsing ──────────────────────────────────────────────────────

def side_of_market_type(market_type: str) -> Optional[str]:
    """Home/away side implied by a market type's SUFFIX (`dnb_away`, `btts_no`)."""
    mt = (market_type or "").lower()
    for side in ("home", "away"):
        if mt.endswith(f"_{side}"):
            return side
    return None


def parse_total_line(market_type: str) -> Optional[tuple[float, Literal["over", "under"]]]:
    """`(line, side)` for a totals market type.

    The engine encodes a goal line as `line x 10` for whole/half lines
    (`over25` -> 2.5, `over20` -> 2.0) and `line x 100` for quarter lines
    (`over225` -> 2.25) — the same digit-count convention `nullMap.goalLineOf`
    documents on the TS side, reused here rather than a second table.
    """
    mt = (market_type or "").lower()
    for side in ("over", "under"):
        if not mt.startswith(side):
            continue
        digits = mt[len(side):]
        if not digits.isdigit() or len(digits) < 2:
            return None
        n = int(digits)
        line = n / 10 if len(digits) <= 2 else n / 100
        if line <= 0:
            return None
        return (line, "over" if side == "over" else "under")
    return None


#: AH digit code -> absolute line. A TABLE, not `digits / 100`: the engine's
#: AH ladder (TS `AH_ABS_LINE_BY_DIGITS`, Python `staking.AH_ABS_LINE_BY_DIGITS`;
#: equality is asserted by test_grading_ah_line.py). `25` is the 2.25 QUARTER
#: line, `35` the 3.5 half line, `05` is 0.5 and `1` is 1.0.
AH_ABS_LINE_BY_DIGITS: dict[str, float] = {
    "025": 0.25, "05": 0.5, "075": 0.75, "1": 1.0, "15": 1.5,
    "2": 2.0, "25": 2.25, "3": 3.0, "35": 3.5,
    # [2026-10-07] "250" = the 2.5 half line (x100, because "25" is the 2.25
    # quarter line). Evidence: the 2026-10-06 run shipped AH Home (+2.5)
    # and the settlement ledger could not grade it.
    "250": 2.5,
    # [2026-10-12] Whole-line rungs "4" (4.0) / "5" (5.0), SETTLEMENT ONLY.
    # Evidence: the live .tmp ledger shipped AH Home (4:0) (hcp=4:0, line -4.0)
    # and ledger._ah_type refused it ("AH line -4.0 is not in the grader's
    # AH_ABS_LINE_BY_DIGITS ladder"). Grading a whole-line outcome needs no
    # model params (push on exact hit, else win/loss on the integer margin),
    # so these rungs are safe to grade; the engine pivot range (+-2.5) and
    # staking.AH_ABS_LINE_BY_DIGITS are deliberately UNCHANGED. This table is
    # now a SUPERSET of the engine table (test_grading_ah_line's equality
    # assertion covers the shared rungs; the 4.0/5.0 rungs are settlement-only).
    "4": 4.0, "5": 5.0,
}


def parse_ah_line(market_type: str) -> Optional[tuple[float, Literal["home", "away"]]]:
    """`(line, side)` for an AH market type (`ah_home_plus05`, `ah_away_plus1`).

    `ah_{side}_{plus|minus}{NN}` where NN decodes through `AH_ABS_LINE_BY_DIGITS`
    (an unknown code is refused, never guessed). A bare `ah_home` / `ah_away` is
    the line-0 (DNB-equivalent) rung.
    """
    mt = (market_type or "").lower()
    parts = mt.split("_")
    if len(parts) < 2 or parts[0] != "ah":
        return None
    side = parts[1]
    if side not in ("home", "away"):
        return None
    tag = parts[2] if len(parts) > 2 else ""
    if not tag:
        return (0.0, side)
    for prefix, sign in (("plus", 1.0), ("minus", -1.0)):
        if tag.startswith(prefix):
            abs_line = AH_ABS_LINE_BY_DIGITS.get(tag[len(prefix):])
            if abs_line is None:
                return None
            return (sign * abs_line, side)
    return None


def _digits_line(digits: str) -> Optional[float]:
    """`15` -> 1.5, `20` -> 2.0, `225` -> 2.25 (the engine's `x10` / `x100` convention)."""
    if not digits.isdigit() or len(digits) < 2:
        return None
    n = int(digits)
    return n / 10 if len(digits) <= 2 else n / 100


def _team_line(market_type: str) -> Optional[float]:
    """Line of `team_home_over15` / `team_away_under05` — `line x 10` or `x 100`."""
    digits = "".join(ch for ch in market_type.split("_")[-1] if ch.isdigit())
    return _digits_line(digits)


def _count_line(market_type: str) -> Optional[float]:
    """Line of a CORNERS / SOT market type, whose digits are dot-separated.

    `corners_over_8_5` -> 8.5, `corners_under_5_5` -> 5.5,
    `team_home_sot_over_4_5` -> 4.5. This is a different encoding from the goal
    markets' `over25`, so it gets its own parser rather than a guess.
    """
    parts = market_type.split("_")
    for i, p in enumerate(parts):
        if p in ("over", "under") and i + 1 < len(parts):
            tail = [t for t in parts[i + 1:]]
            if not tail or not all(t.isdigit() for t in tail):
                return None
            try:
                return float(".".join(tail))
            except ValueError:
                return None
    return _team_line(market_type)


# ── the dispatcher ───────────────────────────────────────────────────────────

#: `dc1x_and_over25` / `dcx2_and_under35` → (dc key, total part). [2026-10-03 audit]
_DC_AND_TOTAL_RE = re.compile(r"^dc(1x|x2|12)_and_((?:over|under)\d+)$")

#: Team Goal Bounds top band; any band reaching it is open-ended ("1-3+").
#: Mirrors packages/engine GOAL_BOUNDS_TEAM_TOP. [2026-10-03 audit]
GOAL_BOUNDS_TEAM_TOP = 3
#: Match-level Goal Bounds top band ("3-5+", "2-5+" on SportyBet id 450001): the
#: band reaching 5 is open-ended, so `gb_match_3_5` = 3 OR MORE total goals (it
#: settles exactly like Over 2.5) and `gb_match_2_5` = 2 or more (Over 1.5).
GOAL_BOUNDS_MATCH_TOP = 5

#: `bh_under15_yes` / `bh_over05_no` -> (direction, digits, answer). Both Halves:
#: the line must hold in EACH half on its own (1H goals and 2H goals), never on
#: the full-time total. [2026-10-09 W8 / D8]
_BH_RE = re.compile(r"^bh_(over|under)(\d+)_(yes|no)$")

#: [2026-10-11 W7] "Win Either Half" as the BOOK and the method spec (§4.3) define it:
#: the side must OUTSCORE the opponent in the 1st half or in the 2nd half (half
#: scores compared; level in both halves loses, there is no push). Distinct from the
#: legacy `home_either_half` / `away_either_half` below, which grade "led at HT or at
#: FT" and so mis-grade a side that only wins the 2nd half (e.g. HT 0-1, FT 2-2:
#: bet wins, legacy says push) and refund a bet that lost (HT 0-0, FT 0-1: legacy
#: push, real loss). The directive path maps `*_either_half` onto these.
WIN_EITHER_HALF_TYPES = ("weh_home", "weh_away")

#: Market types with a grading rule. Anything else is skipped+counted with a
#: reason (never guessed) — see `unsettled_reason`.
_SETTLEABLE_EXACT = frozenset({
    "dc_1x", "dc_12", "dc_x2",
    "dnb_home", "dnb_away",
    "btts_yes", "btts_no",
    "home", "away", "draw",
})


def unsettled_reason(
    market_type: str,
    result: MatchResult,
    line: Optional[float] = None,
) -> Optional[str]:
    """Why this leg cannot be settled from this result, or None when it can.

    Split out from `grade_leg` so `settle_daily.py` can publish a reason for
    every unsettleable row. An unsettleable row with no stated reason is
    indistinguishable from a row nobody looked at.
    """
    mt = (market_type or "").lower()
    base = mt[3:] if mt.startswith(("sh_", "fh_")) else mt
    # A half-scoped GOAL market needs the HT score. A half-scoped COUNT market
    # (1H cards, 1H corners, ...) is graded from its own 1H count below, so the
    # HT goals are irrelevant to it. [close-out WP-3.7: the old guard refused
    # fh_cards_* before the count check could ever see cards_1h.]
    _count_bases = ("cards", "corners", "offsides", "fouls", "sot", "shots", "booking")
    if (mt.startswith(("sh_", "fh_")) and result.second_half is None and result.first_half is None
            and not base.startswith(_count_bases)):
        return "half-time score absent — a half-scoped market cannot be graded from the FT score"
    # [2026-10-18 audit] *_1x2 stems first: the cards/offsides/fouls branch below
    # demands a count line, which a most-count 1X2 never has.
    for _p in ("sot_1x2", "shots_1x2", "corners_1x2", "offsides_1x2", "cards_1x2", "fouls_1x2"):
        if base.startswith(_p):
            stat = _p.split("_1x2")[0]
            src = {"sot": _sot_counts(result), "shots": result.shots,
                   "corners": result.corners_1h if mt.startswith("fh_") else result.corners,
                   "offsides": result.offsides,
                   "cards": bookings_counts(result), "fouls": result.fouls}[stat]
            if src is None:
                if stat == "cards":
                    return "yellow/red cards count absent — bookings weigh a red as 2, a colour-blind card total cannot be used"
                return f"{stat} count absent — no match_details for this fixture"
            return None
    if base.startswith("corners_") and "_1x2" not in base:
        if mt.startswith("fh_") and result.corners_1h is None:
            return "first-half corner count absent — match_details never supplied corners_1h"
        if result.corners is None:
            return ("corner count absent — the sidecar carries a rolling corner MEAN, never a "
                    "corner RESULT, and gismo match_get's corner field is unverified")
        return None
    if "sot" in base or base.startswith("shots_"):
        # [2026-10-18 audit] total-shots markets need `shots`; SOT markets need
        # the SOT pair (`_sot_counts`). The old check demanded shots_on_target for
        # both, so a match_details-only result could never settle either.
        if base.startswith("shots_") and "sot" not in base:
            if result.shots is None:
                return "total-shots count absent — no match_details for this fixture"
        elif _sot_counts(result) is None:
            return "shots-on-target count absent — no match_details / match result carries it"
        return None
    if base.startswith("ah_"):
        parsed = parse_ah_line(base)
        if parsed is None:
            return f"unparseable AH market type {market_type!r} — no line to grade"
        ln = line if line is not None else parsed[0]
        if not is_settleable_line(ln):
            return f"AH line {ln} is not a whole/half/quarter line — feed bug, refusing to guess"
        return None
    # §23.13 WS9-E: the new specials / halves / defence rules below.
    if base.startswith(("cards", "offsides", "fouls")):
        attr = "cards" if base.startswith("cards") else ("offsides" if base.startswith("offsides") else "fouls")
        if base.startswith("cards"):
            if bookings_counts(result, "1h" if mt.startswith("fh_") else "ft") is None:
                if result.yellow is None or result.red is None:
                    return "yellow/red cards count absent — bookings weigh a red as 2, a colour-blind card total cannot be used"
                if mt.startswith("fh_") and result.cards_1h is None:
                    return "first-half card count absent — match_details never supplied cards_1h"
                return ("a red card was shown and the first-half count has no colour split — "
                        "first-half bookings cannot be weighed")
        elif getattr(result, attr) is None:
            return f"{attr} count absent — no match_details for this fixture"
        ln = line if line is not None else _count_line(base)
        if ln is None:
            return f"no parseable count line in market type {market_type!r}"
        if not is_settleable_line(ln):
            return f"count line {ln} is not a whole/half/quarter line — feed bug, refusing to guess"
        return None
    if base.startswith("bookings") or base.startswith("booking_points"):
        if result.yellow is None or result.red is None:
            # Booking points weight yellows and reds differently, so a colour-blind
            # card total cannot be converted to points without guessing.
            return "yellow/red card split absent — booking points cannot be graded from a card total"
        ln = line if line is not None else _count_line(base)
        if ln is None:
            return f"no parseable count line in market type {market_type!r}"
        if not is_settleable_line(ln):
            return f"count line {ln} is not a whole/half/quarter line — feed bug, refusing to guess"
        return None
    if base.startswith("corner_handicap") or base.startswith("corners_handicap"):
        if mt.startswith("fh_") and result.corners_1h is None:
            return "first-half corner count absent — match_details never supplied corners_1h"
        if result.corners is None:
            return "corner count absent — no match_details for this fixture"
        return None
    if base.startswith(_HALF_SPLIT_PREFIXES):
        # The split comes from the result's HT score (else an explicit split `line`).
        if _result_split(result) is None and _split_halves(result.home_goals, result.away_goals, line) is None:
            return ("half-time score absent — a both-halves / highest-scoring-half market "
                    "needs the 1H and 2H goals and cannot be graded from the FT score")
        return None
    if mt.startswith("cs_1h_"):
        if result.home_goals_ht is None or result.away_goals_ht is None:
            return ("half-time score absent - a first-half clean sheet needs the HT score "
                    "and cannot be graded from the full-time score")
        return None
    if mt.startswith(("team_home_2h_", "team_away_2h_")):
        if result.home_goals_ht is None or result.away_goals_ht is None:
            return ("half-time score absent - a 2nd-half team total needs the HT score "
                    "and cannot be graded from the full-time score")
        if _count_line(mt) is None:
            return f"no parseable count line in market type {market_type!r}"
        return None
    if base.startswith(("cs_", "clean_sheet_", "wtn_", "win_to_nil_", "wtts_", "which_team_to_score")):
        return None  # FT goals only, always present
    if base.startswith(("over", "under", "team_")):
        ln = line
        if ln is None:
            parsed_total = parse_total_line(base)
            ln = parsed_total[0] if parsed_total else (None if not base.startswith("team_") else _team_line(base))
        if ln is None:
            return f"no parseable goal line in market type {market_type!r}"
        if not is_settleable_line(ln):
            return f"goals line {ln} is not a whole/half/quarter line — feed bug, refusing to guess"
        return None
    if base in _SETTLEABLE_EXACT or base.startswith("gb_"):
        return None
    bh = _BH_RE.match(mt)
    if bh:
        if result.first_half is None:
            return ("half-time score absent — a Both Halves market needs the 1H and 2H "
                    "goals separately and cannot be graded from the full-time score")
        ln = _digits_line(bh.group(2))
        if ln is None or not is_half(ln):
            return f"Both Halves line {ln} is not a half line (x.5) — refusing to guess"
        return None
    # [2026-10-02 C3] The two families C3 added grading rules for. They reach
    # this point only when the DATA is missing, never because the rule is absent.
    if base in WIN_EITHER_HALF_TYPES:
        if result.first_half is None:
            return ("half-time score absent - Win Either Half compares the two half scores "
                    "and cannot be graded from the full-time score")
        return None
    if base.endswith("either_half"):
        if result.first_half is None:
            return ("half-time score absent — an either-half market cannot be "
                    "graded from the full-time score")
        return None
    if "_or_over" in base or "_or_under" in base:
        parsed_union = parse_total_line(base.split("_or_", 1)[1])
        if parsed_union is None:
            return f"no parseable goal line in union market type {market_type!r}"
        ln = line if line is not None else parsed_union[0]
        if not is_settleable_line(ln):
            return f"goals line {ln} is not a whole/half/quarter line — feed bug, refusing to guess"
        return None
    if _DC_AND_TOTAL_RE.match(base):
        return None
    return f"market type {market_type!r} has no grading rule — skipped+counted, never guessed"


def grade_leg(
    market_type: str,
    result: MatchResult,
    odds: Optional[float] = None,
    line: Optional[float] = None,
) -> Optional[Grade]:
    """Grade one shipped leg against a settled fixture.

    `line` overrides the line parsed from the market type (for a feed that
    carries the handicap separately from the market name). Returns None when the
    leg cannot be settled — read `unsettled_reason` for why.
    """
    if unsettled_reason(market_type, result, line):
        return None
    outcome = _grade(market_type, result, line)
    if outcome is None:
        return None
    return Grade(
        outcome=outcome,
        pnl=pnl_units(outcome, odds),
        reason=f"{market_type} -> {outcome}",
    )


def _grade(mt: str, result: MatchResult, line: Optional[float]) -> Optional[Outcome]:
    """Count-family selection (corners / SOT), then the score-window rule set."""
    counted = _grade_counts(mt, result, line)
    if counted is not None:
        return counted
    # §23.13 WS9-E: 1X2 on counts (most corners / shots / SOT / offsides / cards / fouls).
    for _p in ("sot_1x2", "shots_1x2", "corners_1x2", "offsides_1x2", "cards_1x2", "fouls_1x2"):
        if mt.startswith(_p) or mt.startswith("fh_" + _p) or mt.startswith("sh_" + _p):
            stat = _p.split("_1x2")[0]
            src = {"sot": _sot_counts(result), "shots": result.shots,
                   "corners": result.corners if not mt.startswith("fh_") else result.corners_1h,
                   "offsides": result.offsides, "cards": bookings_counts(result), "fouls": result.fouls}[stat]
            if src is None:
                return None
            if src[0] > src[1]:
                return "win" if mt.endswith("home") else "loss"
            if src[1] > src[0]:
                return "win" if mt.endswith("away") else "loss"
            return "win" if mt.endswith("draw") else "loss"
    # [2026-10-02 C3] Either-half markets need BOTH windows, so they are graded
    # here rather than in `_grade_full` (which only ever sees one score). A side
    # that leads at half-time settles the bet regardless of the final whistle.
    base_mt = mt[3:] if mt.startswith(("sh_", "fh_")) else mt
    if base_mt in WIN_EITHER_HALF_TYPES:
        fh, sh = result.first_half, result.second_half
        if fh is None or sh is None:
            return None
        home = base_mt.endswith("home")
        won = [(h > a) if home else (a > h) for h, a in (fh, sh)]
        return "win" if any(won) else "loss"
    if base_mt.endswith("either_half"):
        fh = result.first_half
        if fh is None:
            return None
        return grade_either_half(
            fh[0],
            fh[1],
            result.home_goals,
            result.away_goals,
            "home" if base_mt.startswith("home") else "away",
        )
    bh = _BH_RE.match(mt)
    if bh:
        fh, sh = result.first_half, result.second_half
        ln = _digits_line(bh.group(2))
        if fh is None or sh is None or ln is None or not is_half(ln):
            return None
        direction = bh.group(1)
        holds = all(
            (sum(half) > ln) if direction == "over" else (sum(half) < ln) for half in (fh, sh)
        )
        return "win" if holds == (bh.group(3) == "yes") else "loss"
    if mt.startswith(_HALF_SPLIT_PREFIXES):
        # [2026-10-18 audit] production passes the candidate's numeric line (None
        # for these), never a half split: derive the split from the MatchResult HT
        # score first; an explicit ((h1, a1), (h2, a2)) `line` is the fallback.
        split = _result_split(result) or line
        return _grade_full(result.home_goals, result.away_goals, mt, split)
    if mt.startswith("sh_"):
        sh = result.second_half
        return None if sh is None else _grade_full(sh[0], sh[1], mt[3:], line)
    if mt.startswith("fh_"):
        fh = result.first_half
        return None if fh is None else _grade_full(fh[0], fh[1], mt[3:], line)
    # ── Close-out WP-3.2: the half-scoped markets priced this session ────────
    # They need the HT score, which `_grade_full` never sees, so they dispatch
    # here rather than at the bottom.
    if mt.startswith("cs_1h_"):
        fh = result.first_half
        if fh is None:
            return None
        side = "home" if mt.endswith(("h", "home")) else ("away" if mt.endswith(("a", "away")) else None)
        if side is None:
            return None
        conceded = fh[1] if side == "home" else fh[0]
        return "win" if conceded == 0 else "loss"
    if mt.startswith(("team_home_2h_", "team_away_2h_")):
        sh = result.second_half
        ln = _count_line(mt)
        if sh is None or ln is None:
            return None
        side = "home" if mt.startswith("team_home_2h_") else "away"
        direction: Literal["over", "under"] = "under" if "_under_" in mt else "over"
        return grade_asian_total(sh[0] if side == "home" else sh[1], ln, direction)
    return _grade_full(result.home_goals, result.away_goals, mt, line)


def _grade_counts(mt: str, result: MatchResult, line: Optional[float]) -> Optional[Outcome]:
    """Corners and shots-on-target markets — graded on their OWN counts.

    Returns None both when the rule does not apply and when the count is absent;
    `unsettled_reason` (which runs first) is what separates "no rule" from "no
    data", so this function never has to guess which one it hit.
    """
    base = mt[3:] if mt.startswith(("sh_", "fh_")) else mt
    half = mt[:3] if mt.startswith(("sh_", "fh_")) else ""
    if base.startswith("corners"):
        # §23.13 WS9-E fix: the old code stripped fh_ and graded 1H corners on
        # the FULL-TIME count. 1H corners grade on corners_1h only (None when
        # match_details never supplied it); 2H/FT use the FT count.
        counts = result.corners_1h if half == "fh_" else result.corners
        if counts is None:
            return None
        side = "over" if "over" in base else ("under" if "under" in base else None)
        if side is None:
            return None
        ln = line if line is not None else _count_line(base)
        if ln is None or not is_settleable_line(ln):
            return None
        if "_home_" in base:
            count = counts[0]
        elif "_away_" in base:
            count = counts[1]
        else:
            count = counts[0] + counts[1]
        return grade_asian_total(count, ln, side)
    if "sot" in base or base.startswith("shots_"):
        # SOT markets read `_sot_counts` (sot, else shots_on_target); total-shots
        # markets read `shots` only (never the SOT pair).
        is_total_shots = base.startswith("shots_") and "sot" not in base
        src = result.shots if is_total_shots else _sot_counts(result)
        if src is None:
            return None
        side = "over" if "over" in base else ("under" if "under" in base else None)
        if side is None:
            return None
        ln = line if line is not None else _count_line(base)
        if ln is None or not is_settleable_line(ln):
            return None
        if "_home_" in base:
            count = src[0]
        elif "_away_" in base:
            count = src[1]
        else:
            count = src[0] + src[1]
        return grade_asian_total(count, ln, side)
    # §23.13 WS9-E: cards / offsides / fouls count markets (total + team O/U).
    for _stat, _attr in (("cards", "cards"), ("offsides", "offsides"), ("fouls", "fouls")):
        if base.startswith(_stat):
            # §23.13 WS9-E: 1H cards grade on cards_1h (the same bug the corner
            # fix removes: stripping fh_ must not read the FULL-TIME count).
            # [2026-11-17] cards markets are SportyBet Bookings: a red weighs 2 (bookings_counts).
            src = (bookings_counts(result, "1h" if half == "fh_" else "ft") if _stat == "cards"
                   else getattr(result, _attr))
            if src is None:
                return None
            side = "over" if "over" in base else ("under" if "under" in base else None)
            if side is None:
                return None
            ln = line if line is not None else _count_line(base)
            if ln is None or not is_settleable_line(ln):
                return None
            if "_home_" in base:
                count = src[0]
            elif "_away_" in base:
                count = src[1]
            else:
                count = src[0] + src[1]
            return grade_asian_total(count, ln, side)
    if base.startswith("bookings") or base.startswith("booking_points"):
        # Booking points = 10 x yellow + 25 x red per side (decision 2026-10-18,
        # §23.13 WS9-E). Yellow 10 / red 25 and "one player cannot cause more than
        # 35 booking points" (a second yellow scores 10 + 25, the 2nd yellow itself
        # is not counted): SportyBet's own Football Markets help article (indexed
        # text; https://sportybetng.zendesk.com/hc/en-us/articles/360006289097 is
        # login-gated, so not read verbatim), goal.com
        # (https://www.goal.com/en-gb/betting/what-are-booking-points-and-how-do-they-work/bltb800276edd4ee1e4)
        # and Planet Sport (https://planetsport.com/soccer/betting-guides/booking-points-in-football-betting-what-are-they-and-how-do-they-work).
        # The inputs make that true: `yellow` = Sportradar type 40, which EXCLUDES
        # the second yellow (checked 2026-10-18 against match_timeline for
        # 66887092 / 68823386 / 68823400), and `red` = type 50 (straight red) +
        # type 45 (yellow/red), so a sent-off-on-two-yellows player is 10 + 25 = 35.
        # Promotion stays on hold (`markets.points.promotion_hold`) until the rule
        # text is read verbatim. Without the colour split the leg is unsettleable
        # (never every card counted as 10).
        y, r = result.yellow, result.red
        if y is None or r is None:
            return None
        pts = (y[0] * 10 + r[0] * 25, y[1] * 10 + r[1] * 25)
        side = "over" if "over" in base else ("under" if "under" in base else None)
        if side is None:
            return None
        ln = line if line is not None else _count_line(base)
        if ln is None or not is_settleable_line(ln):
            return None
        if "_home_" in base:
            count = pts[0]
        elif "_away_" in base:
            count = pts[1]
        else:
            count = pts[0] + pts[1]
        return grade_asian_total(count, ln, side)
    if base.startswith("corner_handicap") or base.startswith("corners_handicap"):
        # Corner handicap: (home corners + line) vs away corners. A fh_ type
        # grades on the FIRST-HALF count, never the FT count (§23.13 WS9-E).
        counts = result.corners_1h if half == "fh_" else result.corners
        if counts is None:
            return None
        ln = line if line is not None else _count_line(base)
        if ln is None:
            return None
        margin = (counts[0] + ln) - counts[1]
        if margin > 0:
            return "win" if "home" in base else "loss"
        if margin < 0:
            return "loss" if "home" in base else "win"
        return "push"
    return None


def _grade_full(h: int, a: int, mt: str, line: Optional[float]) -> Optional[Outcome]:
    # [2026-10-02 C3] Union markets MUST be intercepted before the generic
    # total-goals parse below. `away_or_over25` contains the substring "over25",
    # so `parse_total_line` would happily read it and settle it as a PLAIN
    # Over 2.5 — silently discarding the "or Away" half of the bet. A grading
    # rule that quietly drops half the contract is worse than no rule at all,
    # because it reports a settled result.
    # [2026-10-03 audit] DC & total combos (`dc1x_and_over25`) are an
    # INTERSECTION: the DC cover AND the total must both land. Intercepted here
    # for the same reason as the unions below - "over25" is a substring.
    dc_total = _DC_AND_TOTAL_RE.match(mt)
    if dc_total:
        covers = {
            "1x": frozenset({"home", "draw"}),
            "x2": frozenset({"draw", "away"}),
            "12": frozenset({"home", "away"}),
        }[dc_total.group(1)]
        parsed_dc_total = parse_total_line(dc_total.group(2))
        if parsed_dc_total is None:
            return None
        ln, direction = parsed_dc_total
        if line is not None:
            ln = line
        dc_won = grade_double_chance(h, a, covers) == "win"
        total_won = (h + a) > ln if direction == "over" else (h + a) < ln
        return "win" if (dc_won and total_won) else "loss"
    if "_or_over" in mt or "_or_under" in mt:
        side: Literal["home", "away", "draw"] = (
            "home" if mt.startswith("home") else ("draw" if mt.startswith("draw") else "away")
        )
        parsed_union = parse_total_line(mt.split("_or_", 1)[1])
        if parsed_union is None:
            return None
        ln = line if line is not None else parsed_union[0]
        return grade_side_or_total(h, a, side, ln)
    if mt == "dc_1x":
        return grade_double_chance(h, a, frozenset({"home", "draw"}))
    if mt == "dc_12":
        return grade_double_chance(h, a, frozenset({"home", "away"}))
    if mt == "dc_x2":
        return grade_double_chance(h, a, frozenset({"draw", "away"}))
    if mt in ("dnb_home", "dnb_away"):
        return grade_draw_no_bet(h, a, "home" if mt.endswith("home") else "away")
    if mt in ("btts_yes", "btts_no"):
        return grade_btts(h, a, mt.endswith("yes"))
    # §23.13 WS9-E: win-both-halves / highest-scoring-half / team-scores-both.
    if mt.startswith("wbh_"):
        side = "home" if mt.endswith("home") else ("away" if mt.endswith("away") else None)
        if side is None:
            return None
        return grade_win_both_halves(h, a, side, line)
    if mt.startswith("hsh_"):
        want = mt[len("hsh_"):]
        return grade_highest_half(h, a, want, line)
    if mt.startswith("team_scores_both_halves_"):
        side = "home" if mt.endswith("home") else ("away" if mt.endswith("away") else None)
        if side is None:
            return None
        return grade_team_scores_both_halves(h, a, side, line)
    # §23.13 WS9-E: clean sheet / win to nil / which team to score.
    if mt.startswith("cs_") or mt.startswith("clean_sheet_"):
        side = "home" if mt.endswith("home") else ("away" if mt.endswith("away") else None)
        if side is None:
            return None
        conceded = a if side == "home" else h
        return "win" if conceded == 0 else "loss"
    if mt.startswith("wtn_") or mt.startswith("win_to_nil_"):
        side = "home" if mt.endswith("home") else ("away" if mt.endswith("away") else None)
        if side is None:
            return None
        won = (h > a) if side == "home" else (a > h)
        conceded = a if side == "home" else h
        return "win" if (won and conceded == 0) else "loss"
    if mt.startswith("wtts_") or mt.startswith("which_team_to_score"):
        want = mt.split("_", 1)[1] if "_" in mt else ""
        home_scored, away_scored = h > 0, a > 0
        if "both" in want:
            return "win" if (home_scored and away_scored) else "loss"
        if "home" in want:
            return "win" if (home_scored and not away_scored) else "loss"
        if "away" in want:
            return "win" if (away_scored and not home_scored) else "loss"
        if "neither" in want or "none" in want:
            return "win" if (not home_scored and not away_scored) else "loss"
        return None
    if mt == "home":
        return "win" if h > a else "loss"
    if mt == "away":
        return "win" if a > h else "loss"
    if mt == "draw":
        return "win" if h == a else "loss"
    if mt.startswith("ah_"):
        parsed = parse_ah_line(mt)
        if parsed is None:
            return None
        ln, side = parsed
        if line is not None:
            ln = line
        return grade_asian_handicap(h if side == "home" else a, a if side == "home" else h, ln)
    if mt.startswith(("team_home_over", "team_home_under", "team_away_over", "team_away_under")):
        ln = line if line is not None else _team_line(mt)
        if ln is None:
            return None
        side: Literal["over", "under"] = "over" if "over" in mt else "under"
        return grade_asian_total(h if mt.startswith("team_home") else a, ln, side)
    parsed_total = parse_total_line(mt)
    if parsed_total is not None:
        ln, side = parsed_total
        if line is not None:
            ln = line
        return grade_asian_total(h + a, ln, side)
    if mt.startswith("gb_"):
        parts = mt.split("_")
        if len(parts) < 4:
            return None
        try:
            lo, hi = int(parts[2]), int(parts[3])
        except ValueError:
            return None
        if parts[1] == "match":
            # [2026-10-09 W8 / D9] Match-level bands count TOTAL goals; the top band
            # ("3-5+", "2-5+") is open-ended.
            return grade_bound(h + a, lo, 10**6 if hi >= GOAL_BOUNDS_MATCH_TOP else hi)
        # [2026-10-03 audit] The team bounds top band is open-ended on SportyBet
        # ("1-3+" = 1 or more), mirroring the engine's GOAL_BOUNDS_TEAM_TOP.
        if hi >= GOAL_BOUNDS_TEAM_TOP:
            hi = 10**6
        return grade_bound(h if parts[1] == "home" else a, lo, hi)
    return None