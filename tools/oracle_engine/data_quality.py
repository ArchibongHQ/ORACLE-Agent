"""[2026-10-07 WS1] Directive data quality (G6) — "how much of this fixture's
case is actually made of data", on a 1.00 scale.

WHY A NEW SCORE AND NOT THE LEGACY DQS
    The legacy ``dqs`` is a 0-100 COVERAGE credit: it rewards having a field
    (``apply_news_dqs`` even ADDS points for news rows, because coverage is
    coverage). The directive asks the opposite question — not "is the field
    present?" but "can I trust this number?" — and it starts at 1.00 and takes
    deductions. A fixture with every field present but one of them a
    goals-derived row wearing an xG label scores badly here and well on the old
    DQS, which is the correct answer for a gate that decides whether a pick
    ships. All deduction values are ``directive``'s, not this file's: see
    ``DQ_*`` in ``directive.py``, which is the only place they may live.

TWO SCORES, DELIBERATELY
    ``directive_dq`` is the FIXTURE score: does the fixture have a second price
    and a real data base? ``leg_dq`` is the LEG score: is THIS leg's own price
    efficient? Margin is a per-leg quantity (``candidates.market_fair`` computes
    it per market from the de-vigged pair), so the two questions cannot share
    one number. They are reported separately (WS6) and G6 is applied to the leg.

THE TWO PRICES
    Oracle can only ever book SportyBet. A second bookmaker's fair price, or a
    tight own-market margin (suggestion S3 — a book that agrees with itself
    across its own outcomes is evidence the price is efficient), is what stands
    in for "someone else had a look at this too". Without it the pick is a
    single-book bet and says so.

    The second-price test therefore has TWO halves and BOTH belong to the leg:
    a tight margin SUPPRESSES the deduction (the leg does have a second price)
    and a wide margin applies it. Only implementing the penalty half charges
    every tight leg for the one thing it actually has — see ``leg_dq``.

READS NOTHING, WRITES NOTHING
    Pure functions over the sidecar event dict. ``league_known`` and
    ``sharp_price`` arrive as parameters because this module must not read the
    engine inputs (the caller owns ``lakeBaselines``) or the sharp feed.
"""
from __future__ import annotations

from typing import Any

from .directive import (
    DQ_BASELINE_N,
    DQ_INJURED_KEY,
    DQ_MISSING_CORE,
    DQ_NO_BASELINE,
    DQ_NO_H2H,
    DQ_PROXY_XG,
    DQ_SECOND_PRICE_MARGIN,
    DQ_SINGLE_BOOK,
    VENUE_MIN_MATCHES,
)
from .evidence import H2H_MIN_MEETINGS, _neg_availability
from .xg_source import is_proxy_xg_side

__all__ = ["DQ_INJURED_KEY_MAX_ROWS", "directive_dq", "leg_dq"]

#: The directive caps the injury penalty at three rows ("per injured key player
#: w/o replacement info, max 3"). Three is also where the penalty stops being a
#: marginal note: 3 x 0.05 = 0.15, the same weight as losing a whole core input,
#: and a fixture with more absences than that is a different kind of game rather
#: than a slightly less reliable one.
DQ_INJURED_KEY_MAX_ROWS = 3


def _num(value: Any) -> float | None:
    """A finite float, or None. Numbers only — a quoted number is not a number
    (same rule, and the same reason, as ``xg_source._finite``)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _block(ev: dict, key: str) -> dict:
    return _dict(_dict(ev).get(key))


def _side(block: dict, side: str) -> dict:
    return _dict(_dict(block).get(side))


def _count(value: Any) -> int | None:
    """A non-negative integer count, or None when the field is not a count.

    Booleans and negatives are rejected rather than coerced: ``True`` is not one
    match, and a negative sample size is a broken producer, and both would
    otherwise pass through as a number a gate can trust.
    """
    f = _num(value)
    if f is None or f < 0 or f != int(f):
        return None
    return int(f)


def _rows(block: dict, side: str) -> list[dict]:
    rows = _dict(block).get(side)
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _xg_sides(ev: dict) -> tuple[dict, dict]:
    """(home, away) xG rows. ``ev.xg`` is the canonical location ``evidence``
    reads; a missing block yields two empty dicts, which read as "no xG"."""
    xg = _block(ev, "xg")
    return _side(xg, "home"), _side(xg, "away")


def _has_xg_pair(side: dict) -> bool:
    """True when this xG side carries BOTH goal values as numbers.

    BOTH, not either: a side with xgf but no xga is a partial row, and ``_real_xg``
    in evidence.py already declined to vote on one. Reusing that pair rule here
    keeps "real xG" meaning the same thing in the DQ score and in the tally.
    """
    return _num(side.get("xgf")) is not None and _num(side.get("xga")) is not None


def _is_real_xg(side: dict) -> bool:
    """Real xG = both values present AND not a ``gismo-proxy*`` row.

    ``is_proxy_xg_side`` is the single shared provenance predicate (see its
    module docstring — the whole point of it is that five call sites must not
    disagree about which rows are derived). This is the pair rule on top of it,
    not a second provenance opinion.
    """
    return _has_xg_pair(side) and not is_proxy_xg_side(side)


def _venue_split_ok(ev: dict) -> bool:
    """Is there a usable home/away split from EITHER producer?

    ``stats.scoringConceding`` is the season venue split (matches + rates);
    ``stats.recentMatchDetails`` is the raw recent-match box score with a
    ``venue`` column. Either is enough — they are two scrapes of the same fact
    and demanding both would fail a fixture that legitimately has one.
    """
    sc = _block(_block(ev, "stats"), "scoringConceding")
    if (_count(_side(sc, "home").get("matches")) or -1) >= VENUE_MIN_MATCHES and \
            (_count(_side(sc, "away").get("matches")) or -1) >= VENUE_MIN_MATCHES:
        return True
    rmd = _block(_block(ev, "stats"), "recentMatchDetails")
    home_venue = sum(1 for r in _rows(rmd, "home") if str(r.get("venue") or "").strip().lower() == "home")
    away_venue = sum(1 for r in _rows(rmd, "away") if str(r.get("venue") or "").strip().lower() == "away")
    return home_venue >= VENUE_MIN_MATCHES and away_venue >= VENUE_MIN_MATCHES


def _baseline_n(ev: dict) -> tuple[int | None, int | None]:
    """Per-team sample size: max(``stats.goals.n``, ``stats.standings.played``).

    The MAXIMUM, because the two producers disagree — ``goals`` is scraped from
    one source and ``standings`` from another, and taking the smaller would let
    the stingier producer delete data the other one has. Neither alone is
    guaranteed present, hence the maximum of two optionals.
    """
    st = _block(ev, "stats")
    out = []
    for side in ("home", "away"):
        goals_n = _count(_side(_block(st, "goals"), side).get("n"))
        played = _count(_side(_block(st, "standings"), side).get("played"))
        known = [n for n in (goals_n, played) if n is not None]
        out.append(max(known) if known else None)
    return out[0], out[1]


def _h2h_n(ev: dict) -> int:
    """Meetings with BOTH goal values recorded.

    A meeting with only one score (or neither) cannot tell us anything about a
    scoreline or a total, so counting it would inflate the H2H family with rows
    that carry no claim. Accepts the sidecar's ``home_goals``/``homeGoals``
    spelling, as ``gates_policy`` does.
    """
    matches = _dict(_block(_block(ev, "stats"), "h2h")).get("matches")
    rows = [m for m in matches if isinstance(m, dict)] if isinstance(matches, list) else []
    n = 0
    for row in rows:
        hg = _num(row.get("home_goals", row.get("homeGoals")))
        ag = _num(row.get("away_goals", row.get("awayGoals")))
        if hg is not None and ag is not None:
            n += 1
    return n


def _neg_availability_split(ev: dict) -> tuple[int, int]:
    """(home, away) negative verified availability rows.

    Delegates to ``evidence._neg_availability`` — the SAME filter the news
    evidence block votes with (category injury/suspension/availability, polarity
    negative, not explicitly unverified). Re-implementing it here would create a
    second, drifting definition of "the striker is out", and the two would
    disagree on the boundary rows exactly where a decision changes.
    """
    news = _block(ev, "newsIntel")
    return _neg_availability(_rows(news, "home")), _neg_availability(_rows(news, "away"))


def _deduction(code: str, amount: float, plain: str) -> dict:
    return {"code": code, "amount": round(amount, 6), "plain": plain}


def directive_dq(ev: dict, *, league_known: bool, sharp_price: bool) -> dict:
    """Score one fixture's data from 1.00 down, floor 0.0.

    ``ev`` is the sidecar event dict. ``league_known`` says whether the league
    appears in ``lakeBaselines.byName`` (the caller owns the inputs, so this
    module never reads them). ``sharp_price`` says whether a second book's fair
    price exists for this fixture.

    Returns ``{"score": float, "deductions": [{"code", "amount", "plain"}, ...]}``.
    Every deduction carries a short factual English line because WS7 renders
    these strings straight into the customer-facing report: "no expected-goals
    (xG) data for either side" beats "NO_XG -0.15" to a reader deciding whether
    to place a real bet, and costs the report nothing.

    Deduction order is the directive's table order, so the report reads top-down
    from "the big missing input" to "the note".
    """
    ev = _dict(ev)
    out: list[dict] = []

    home_xg, away_xg = _xg_sides(ev)
    proxy_sides = [name for name, side in (("home", home_xg), ("away", away_xg))
                   if _has_xg_pair(side) and is_proxy_xg_side(side)]
    # ASSUMPTION, STATED BECAUSE IT IS CROSS-ROW: NO_XG is the "NOTHING AT ALL"
    # row, not the "NOT REAL" one. Read in isolation the plan's text ("neither
    # side has real xG") is also true of a fixture whose xG rows are BOTH
    # proxies, which would charge 0.15 + 0.075 = 0.225 for one input — more than
    # a fixture with no xG data at all, which is not a penalty scale. D5 settles
    # it: the proxy penalty is "half-missing", i.e. HALF of DQ_MISSING_CORE, so
    # it REPLACES the missing-xG charge rather than sitting on top of it. The xG
    # block is therefore a ladder: real (nothing), proxy (half), absent (all) -
    # and exactly one of NO_XG / PROXY_XG can fire.
    if not proxy_sides and not (_is_real_xg(home_xg) or _is_real_xg(away_xg)):
        out.append(_deduction(
            "NO_XG", DQ_MISSING_CORE,
            "no expected-goals (xG) data for either side"))
    if proxy_sides:
        who = "both sides" if len(proxy_sides) == 2 else f"{proxy_sides[0]} side"
        out.append(_deduction(
            "PROXY_XG", DQ_PROXY_XG,
            f"xG for {who} is a goals proxy, not measured shot data"))

    if not _venue_split_ok(ev):
        sc = _block(_block(ev, "stats"), "scoringConceding")
        h = _count(_side(sc, "home").get("matches"))
        a = _count(_side(sc, "away").get("matches"))
        if h is not None and a is not None:
            detail = f"home {h} matches, away {a} matches"
        else:
            detail = "no home and away match rows"
        out.append(_deduction(
            "NO_VENUE_SPLIT", DQ_MISSING_CORE,
            f"no home/away venue split ({detail}; {VENUE_MIN_MATCHES} each needed)"))

    if not league_known:
        out.append(_deduction(
            "NO_LEAGUE_AVG", DQ_MISSING_CORE,
            "no league average goals for this league, so the average fixture is a global guess"))

    n_home, n_away = _baseline_n(ev)
    thin = [name for name, n in (("home", n_home), ("away", n_away))
            if n is None or n < DQ_BASELINE_N]
    if thin:
        shown = ", ".join(f"{name} {n if n is not None else 0}"
                          for name, n in (("home", n_home), ("away", n_away)))
        out.append(_deduction(
            "NO_BASELINE", DQ_NO_BASELINE,
            f"{' and '.join(thin)} below {DQ_BASELINE_N} matches played ({shown})"))

    meetings = _h2h_n(ev)
    if meetings < H2H_MIN_MEETINGS:
        out.append(_deduction(
            "NO_H2H", DQ_NO_H2H,
            f"{meetings} previous {'meeting' if meetings == 1 else 'meetings'} with a full score "
            f"({H2H_MIN_MEETINGS} needed)"))

    h_neg, a_neg = _neg_availability_split(ev)
    injured = min(h_neg + a_neg, DQ_INJURED_KEY_MAX_ROWS)
    if injured:
        out.append(_deduction(
            "INJURED_KEY", injured * DQ_INJURED_KEY,
            f"{injured} player(s) out or suspended with no replacement news "
            f"(home {h_neg}, away {a_neg})"))

    if not sharp_price:
        out.append(_deduction(
            "SINGLE_BOOK", DQ_SINGLE_BOOK,
            "SportyBet only (bookable)"))

    total = sum(d["amount"] for d in out)
    return {"score": round(max(0.0, 1.0 - total), 6), "deductions": out}


#: ``SINGLE_BOOK`` is the only deduction ``leg_dq`` may ADD or REMOVE. It is
#: matched by code, not by index, because the fixture score's row list is
#: rebuilt by every caller that composes it and an index would silently start
#: removing somebody else's deduction.
_SINGLE_BOOK_CODE = "SINGLE_BOOK"


def _drop_single_book(deductions: list[dict]) -> tuple[list[dict], float]:
    """Remove every SINGLE_BOOK row; return (what is left, the amount refunded)."""
    kept: list[dict] = []
    refunded = 0.0
    for d in deductions:
        if isinstance(d, dict) and d.get("code") == _SINGLE_BOOK_CODE:
            amount = _num(d.get("amount"))
            refunded += amount if amount is not None else DQ_SINGLE_BOOK
        else:
            kept.append(d)
    return kept, refunded


def leg_dq(fixture_dq: dict | float, *, margin: float | None, sharp_price: bool) -> dict:
    """Apply the per-leg single-book rule to a fixture DQ score.

    SUGGESTION S3, and the reason this is separate from ``directive_dq``: Oracle
    can only book one bookmaker, so "did anyone else price this?" is answered per
    market. A fixture-level sharp price (a real Pinnacle fair) answers it for
    every leg at once. When there is none, this leg's OWN market margin is the
    evidence — and the plan's ``sharp_price`` definition has BOTH halves, so
    both are implemented here:

    * SUPPRESSION (``margin < DQ_SECOND_PRICE_MARGIN``) — a book whose own
      outcomes imply almost the same overround is a book that agrees the price
      is efficient. That IS the second-price evidence the deduction is asking
      for, so this leg has a second price and ``SINGLE_BOOK`` must NOT apply to
      it. It does not merely decline to add a row: ``directive_dq`` was handed
      ``sharp_price=False`` (no sharp feed reached the engine) and charged the
      0.10 on that basis, so the row has to come back OFF. A tight leg priced by
      one book is the OPPOSITE of an unchecked price, and charging it the
      single-book penalty twice over is how a 0-row board happened.
    * PENALTY (``margin >= DQ_SECOND_PRICE_MARGIN``) — a wide overround means one
      book, one opinion, and the leg loses ``DQ_SINGLE_BOOK`` on top of the
      fixture view. The two stack here by design because they answer different
      questions: the fixture score asks whether a second book had a look at this
      game at all, the leg score asks whether THIS price looks efficient.

    ``margin=None`` means there is no own-market price to compare (no partner
    outcome, nothing to de-vig against). Neither half can fire, so the
    fixture-level view stands untouched — neither adding a row nor refunding one.
    Unknown is not evidence of a wide book, and it is equally not evidence of an
    efficient one; guessing either way would move a gate on missing data.

    Returns the same shape as ``directive_dq``, clamped at 0.0.
    """
    base = fixture_dq if isinstance(fixture_dq, dict) else {"score": fixture_dq, "deductions": []}
    out = [dict(d) for d in (base.get("deductions") or [])]
    score = _num(base.get("score"))
    if score is None:
        score = 1.0

    m = _num(margin)
    if not sharp_price and m is not None:
        if m < DQ_SECOND_PRICE_MARGIN:
            out, refunded = _drop_single_book(out)
            score += refunded
        else:
            out.append(_deduction(
                "SINGLE_BOOK", DQ_SINGLE_BOOK,
                f"own-market margin {m:.1%}, no second price for this market"))
            score -= DQ_SINGLE_BOOK

    return {"score": round(max(0.0, score), 6), "deductions": out}