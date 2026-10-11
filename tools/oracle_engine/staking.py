"""Selection v3 staking (S6) + confidence grade + Strength Index (plan §4.1
`staking.py`, owner rule 8).

Ported from:
  * ``packages/engine/src/marketsV3/selectionV3.ts`` — ``fullKelly``,
    ``pushAwareKelly``, ``pushProbFromEv``, ``isPushCapableMarket``,
    ``stakePctV3`` and the ``S6_*`` constants.
  * ``packages/runtime/src/confidenceGrade.ts`` — ``tallyScoreToCount``,
    ``gradeRow``, ``bindStakeGrade``, ``strengthIndex``.

Owner rule 8:
  * Value  — quarter push-aware Kelly on p_win = p_ship*(1-p_push), where
    p_ship = P(win | no push) (canonical contract, see ``selection.py``),
    capped at 2% of bankroll.
  * Banker — flat 0.5%.
  * Pivot  — 0.25% until the shadow ledger carries n >= 50.
  * Supported (§4.3a) — 0%, always.
  * NEVER multiply the stake by the calibration factor: the calibration layer
    already moved p, so scaling the stake by the same factor counts it twice.
    No function here accepts a calibration factor, on purpose.

All stakes are in PERCENT of bankroll (0.5 == 0.5%). Pure, no I/O, no clock.
"""
from __future__ import annotations

import math
import re
from typing import Any

# --- S6 constants (selectionV3.ts) -----------------------------------------
S6_VALUE_KELLY_FRACTION = 0.25
S6_VALUE_STAKE_CAP_PCT = 2.0
S6_BANKER_STAKE_PCT = 0.5
S6_PIVOT_STAKE_PCT = 0.25
S6_PIVOT_LEDGER_N = 50
SUPPORTED_STAKE_PCT = 0.0

TRACKS = ("value", "banker", "supported")

_AH_RE = re.compile(r"^ah_(home|away)_(plus|minus)(\d+)$")
_TOTALS_RE = re.compile(r"^(over|under)(\d+)$")

#: The AH ladder's digit codes -> absolute line. A TABLE, not arithmetic: the
#: same table as TS ``AH_ABS_LINE_BY_DIGITS`` (oracleBetMarketEngine.ts). The AH
#: ladder does not spell lines like the totals ladder: ``ah_*_25`` is the 2.25
#: QUARTER line (``over25`` is 2.5), and ``ah_*_35`` is the 3.5 half line.
AH_ABS_LINE_BY_DIGITS: dict[str, float] = {
    "025": 0.25, "05": 0.5, "075": 0.75, "1": 1.0, "15": 1.5,
    "2": 2.0, "25": 2.25, "3": 3.0, "35": 3.5,
    # [2026-10-07] "250" = the 2.5 half line (x100, because "25" is the 2.25
    # quarter line). Evidence: the 2026-10-06 run shipped AH Home (+2.5)
    # and the settlement ledger could not grade it.
    "250": 2.5,
}


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def ah_line_of(market_type: str) -> tuple[str, float] | None:
    """``ah_away_minus25`` -> ("away", -2.25). None for a non-AH / unknown rung."""
    m = _AH_RE.match(str(market_type or "").lower())
    if m is None:
        return None
    a = AH_ABS_LINE_BY_DIGITS.get(m.group(3))
    if a is None:
        return None
    return m.group(1), (-a if m.group(2) == "minus" else a)


def totals_line_of(market_type: str) -> float | None:
    """``over225`` -> 2.25, ``under20`` -> 2.0. None for a non-totals type or
    an unknown digit width. The contract spells lines without the point:
    2 digits are tenths (``over05`` = 0.5, ``over20`` = 2.0), 3 digits are
    hundredths (``over175`` = 1.75). Only match-totals ``over*``/``under*``
    (never ``fh_``/``sh_``/``team_``/``corners_``/``shots_``)."""
    m = _TOTALS_RE.match(str(market_type or "").lower())
    if m is None:
        return None
    digits = m.group(2)
    if len(digits) == 2:
        return int(digits) / 10.0
    if len(digits) == 3:
        return int(digits) / 100.0
    return None


def is_push_capable_market(market_type: str) -> bool:
    """DNB, whole-line AH and QUARTER-line AH can refund (a quarter line is half
    the stake on each neighbouring half/whole line, and the whole one refunds);
    whole-line TOTALS (``over20``) refund in full and QUARTER-line totals
    (``over225``) refund half the stake on the whole-line leg; half lines
    never push. AH digits decode through ``AH_ABS_LINE_BY_DIGITS``, the TS
    ``ahLineOf`` table ("25" = 2.25, not 2.5)."""
    mt = str(market_type or "").lower()
    if mt in ("dnb_home", "dnb_away"):
        return True
    parsed = ah_line_of(mt)
    if parsed is not None:
        a = abs(parsed[1])
        return abs(a * 2 - round(a * 2)) > 1e-9 or abs(a - round(a)) < 1e-9
    line = totals_line_of(mt)
    if line is None:
        return False
    return abs(line * 2 - round(line * 2)) > 1e-9 or abs(line - round(line)) < 1e-9


def full_kelly(p: float, odds: float) -> float:
    """``f* = (p*odds - 1)/(odds - 1)``, floored at 0."""
    if not (odds > 1) or not (p > 0):
        return 0.0
    f = (p * odds - 1) / (odds - 1)
    return f if f > 0 else 0.0


def push_aware_kelly(p_win: float, p_push: float, odds: float) -> float:
    """Kelly for a leg that can refund: ``(pWin*(odds-1) - pLose)/(odds-1)``,
    ``pLose = 1 - pWin - pPush``, floored at 0. ``p_push = 0`` == full_kelly."""
    if not (odds > 1) or not (p_win > 0):
        return 0.0
    p_lose = 1 - p_win - p_push
    f = (p_win * (odds - 1) - p_lose) / (odds - 1)
    return f if f > 0 else 0.0


def push_prob_from_ev(market_type: str, p: float, odds: float, ev: float) -> float:
    """Recover P(push) from the push-aware EV under the canonical contract
    (``p`` = p_ship = P(win | no push)): ``ev = (1 - pPush)*(p*odds - 1)``.
    0 for a leg that cannot push or when ``p*odds - 1`` is ~0 (unidentifiable);
    clamped to [0, 1)."""
    if not is_push_capable_market(market_type) or not (odds > 1):
        return 0.0
    outright = p * odds - 1
    if abs(outright) < 1e-9:
        return 0.0
    return min(1 - 1e-9, max(0.0, 1 - ev / outright))


def stake_pct_v3(track: str, p: float, odds: float, is_pivot: bool = False,
                 ledger_n: int = 0, p_push: float = 0.0) -> float:
    """S6 stake in % of bankroll. ``p`` is p_ship = P(win | no push) (the
    canonical contract; plain P(win) on a leg that cannot push); ``p_push`` is
    the model P(push). Unconditional ``p_win = p*(1 - p_push)`` feeds
    ``push_aware_kelly(p_win, p_push, odds)``.

    Order (TS parity): Supported -> 0; pivot with ledger n < 50 -> 0.25%
    (flat, independent of p — a pivot never falls to 0% on p semantics);
    Banker -> 0.5%; Value -> quarter push-aware Kelly, capped at 2%."""
    if track not in TRACKS:
        raise ValueError(f"unknown track {track!r}")
    if track == "supported":
        return SUPPORTED_STAKE_PCT
    if is_pivot and ledger_n < S6_PIVOT_LEDGER_N:
        return S6_PIVOT_STAKE_PCT
    if track == "banker":
        return S6_BANKER_STAKE_PCT
    pp = min(1.0, max(0.0, p_push or 0.0))
    p_win = p * (1 - pp)
    qk = push_aware_kelly(p_win, pp, odds) * S6_VALUE_KELLY_FRACTION * 100
    return min(S6_VALUE_STAKE_CAP_PCT, max(0.0, qk))


# --- confidence grade (confidenceGrade.ts) ----------------------------------
def tally_score_to_count(score: float | None) -> int:
    """Weighted tally score -> integer indicator count (>= 1 when stamped)."""
    if not _finite(score):
        return 0
    # JS Math.round rounds .5 up; Python round() is banker's rounding.
    return max(1, int(math.floor(score + 0.5)))


def grade_row(indicator_count: int, n_home: int | None, n_away: int | None, tier: str,
              negative_modifier: str | None = None, descent: bool = False,
              price_vs_fair: float | None = None, is_corners: bool = False) -> str:
    """A / B / C confidence grade (v3 X + H-7). Pure, never throws."""
    if negative_modifier is not None:
        return "C"
    if descent:
        return "C"
    n_values = [n for n in (n_home, n_away) if n is not None]
    if any(n == 1 for n in n_values):
        return "C"
    min_n = min(n_values) if n_values else None  # None = rows absent (fail-open)
    if is_corners:
        return "C"
    if indicator_count >= 5:
        if (min_n is None or min_n >= 3) and tier in ("A", "B") and \
                (price_vs_fair is None or price_vs_fair <= 0.1):
            return "A"
        return "B"
    if indicator_count >= 4 and (min_n is None or min_n >= 2):
        return "C" if tier in ("D", "E") else "B"
    return "C"


def bind_stake_grade(grade: str, stake_pct: float | None, is_corners: bool) -> float:
    """min(grade cap, row stake), 2dp. A 1.5%, B 2%, C 0.5% (corners 0.25%).
    A grade can only LOWER a stake, never raise it."""
    cap = 1.5 if grade == "A" else (0.25 if is_corners else 0.5) if grade == "C" else 2.0
    stake = stake_pct or 0.0
    return math.floor(min(cap, stake) * 100 + 0.5) / 100


def strength_index(rows: list[dict]) -> list[dict]:
    """Best-first re-sort: grade (A best) -> indicator_count desc -> stake_pct
    desc -> book_odds asc. Returns a new list; never mutates the rows."""
    rank = {"A": 0, "B": 1}

    def key(r: dict) -> tuple:
        return (rank.get(r.get("grade"), 2), -(r.get("indicator_count") or 0),
                -(r.get("stake_pct") or 0), r.get("book_odds") or 0)

    return sorted(rows, key=key)
