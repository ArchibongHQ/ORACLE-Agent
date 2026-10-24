"""[2026-10-07 WS3 §3b] The claim vocabulary: what a leg must be true to win.

WHY THIS FILE EXISTS
    The 2026-10-07 audit (defect A4) found ``candidates.claim_for`` returning
    ``None`` for every contract family except result / FT goals / BTTS. ``None``
    means "no evidence analogue", the tally is then a hard-coded ``0/0``, and a
    market can never reach the directive's G5 (``c >= 3`` families). So corners,
    team totals, half totals, cards, either-half, HT/FT, Double-Chance-12 and the
    union markets were priced every morning and then structurally unable to ship.

    This module owns the CLAIM side of that gap: one constructor per claim kind,
    and one table that says which claim (if any) each contract market type makes.

THE MODE GATE IS THE POINT
    ``claim_for`` is mode-aware on purpose. Under
    ``ORACLE_SELECTION_MODE=legacy`` it returns exactly what the pre-WS3 function
    returned, byte for byte, so the rollback board is unchanged (plan §6
    criterion 7). Under ``directive`` it returns the full table below. The two
    paths are separate functions on purpose: "the legacy table" and "the legacy
    table plus the new families" are different claims to make about behaviour, and
    folding them into one function with a branch is how a rollback flag silently
    stops rolling back.

WHAT A CLAIM IS NOT
    A claim is a *statement about the world*, not a market. ``goals("over", 2.5)``
    is "this match produces more than 2.5 goals"; ``corners("over", 9.5)`` is
    "this match produces more than 9.5 corners"; ``team_goals("home", "over",
    1.5)`` is "the home team scores more than 1.5". Two markets that mean the
    same thing share a claim, and one market never carries two.

    Every claim carries a ``side`` key even when the family has no team
    dimension, because the legacy ``evidence.score_candidate`` blocks and the
    report's direction chip read ``claim["side"]``. Every claim also carries a
    ``cover`` key: ``evidence._b_h2h`` falls through to its result branch for any
    kind that is not ``goals``/``btts`` and then reads ``claim["cover"]``, so a
    claim without it is a ``KeyError`` on the shipping path. See
    ``LEGACY_SCORED_KINDS`` and ``needs_signal_families`` for the honest limit of
    that fallback.

WHAT IS DELIBERATELY ABSENT
    ``sh_dc_*`` (second-half double chance), ``bh_*`` (both halves), goal bounds
    (``gb_*``), shots on target, the DC-and-total combos, and to-qualify. The
    directive's rule R4 is "SKIP, do not guess": there is no family in F1-F10 that
    votes on a corner-adjacent corner case, so these return ``None`` and are
    recorded as ``UNCOMPUTABLE_SIGNALS`` rather than being given a claim that
    would let them ship on a tally nobody validated. They still appear as
    candidates; they just cannot be selected.

Pure: no clock, no I/O, no engine state. Reads ``ORACLE_SELECTION_MODE`` only
through :func:`tools.oracle_engine.directive.selection_mode`.
"""
from __future__ import annotations

import re

from .directive import selection_mode
from .evidence import btts_claim, goals_claim, result_claim

__all__ = [
    # existing claim kinds (re-exported from evidence.py, NOT redefined, so the
    # legacy dicts stay byte-identical -- `test_run.test_claim_for_directions`
    # asserts exact equality)
    "goals_claim",
    "btts_claim",
    "result_claim",
    # new claim kinds (WS3 §3b)
    "team_goals_claim",
    "half_goals_claim",
    "corners_claim",
    "cards_claim",
    "no_draw_claim",
    "either_half_claim",
    "union_claim",
    "htft_claim",
    # the table
    "claim_for",
    "claim_for_directive",
    "claim_for_legacy",
    "uncomputable_reason",
    "UNCOMPUTABLE_SIGNALS",
    "UNSETTLEABLE_MARKET",
    "UNCOMPUTABLE_REASONS",
    "settle_gate_reason",
    "is_settleable_market",
    "needs_signal_families",
    "LEGACY_SCORED_KINDS",
    # census (§3d)
    "UncomputableCensus",
    "CENSUS_REASONS",
]


# --------------------------------------------------------------------------- #
# gate reason strings
# --------------------------------------------------------------------------- #

#: Directive §7 hard rules (D6). A candidate carrying either can never ship,
#: whatever the value gates say. Emitted verbatim so the census can be grepped
#: for them (plan §6 criterion 2).
UNCOMPUTABLE_SIGNALS = "UNCOMPUTABLE_SIGNALS"
UNSETTLEABLE_MARKET = "UNSETTLEABLE_MARKET"

#: Every reason a contract market type can be refused a claim, as a closed set.
#: Closed on purpose: an unrecognised market type is reported as
#: ``unknown_market_type``, never silently lumped into a neighbour's bucket.
UNCOMPUTABLE_REASONS = (
    "sh_double_chance",     # sh_dc_1x / sh_dc_12 / sh_dc_x2
    "both_halves",          # bh_under15_yes / bh_under15_no
    "goal_bounds",          # gb_home_* / gb_away_*
    "shots_on_target",      # shots_over_* / shots_under_* / sot_over_* / sot_under_*
    "dc_and_total",         # dc1x_and_over25 / dc12_and_over25 / dcx2_and_over25
    "to_qualify",           # home_to_qualify / away_to_qualify
    "unknown_market_type",  # anything not in the table
)

#: The same strings as the census keys (§3d). Kept as a tuple so a report can
#: print every bucket including the zero ones -- a census that omits its empty
#: buckets reads as "we never saw one", which is the confusion
#: ``settlement.family_census`` exists to prevent.
CENSUS_REASONS = UNCOMPUTABLE_REASONS


# --------------------------------------------------------------------------- #
# claim constructors
# --------------------------------------------------------------------------- #

def team_goals_claim(team: str, side: str, line: float) -> dict:
    """``team_(home|away)_(over|under)NN`` -- THIS team's goals, not the match's."""
    if team not in ("home", "away") or side not in ("over", "under"):
        raise ValueError(f"bad team-goals claim {team!r}/{side!r}")
    return {"kind": "team_goals", "team": team, "side": side,
            "line": float(line), "cover": "win"}


def half_goals_claim(half: str, side: str, line: float) -> dict:
    """``fh_/sh_(over|under)NN``. ``half`` is ``"fh"`` or ``"sh"`` -- the market
    type's own prefix, which is the spelling ``settlement.families`` and
    ``grading.grade_leg`` already use for the same distinction."""
    if half not in ("fh", "sh") or side not in ("over", "under"):
        raise ValueError(f"bad half-goals claim {half!r}/{side!r}")
    return {"kind": "half_goals", "half": half, "side": side,
            "line": float(line), "cover": "win"}


def corners_claim(side: str, line: float) -> dict:
    """``corners_(over|under)_N_5`` -- match-total corners."""
    if side not in ("over", "under"):
        raise ValueError(f"bad corners claim {side!r}")
    return {"kind": "corners", "side": side, "line": float(line), "cover": "win"}


def cards_claim(side: str, line: float) -> dict:
    """``cards_(over|under)_N_5`` -- match-total cards."""
    if side not in ("over", "under"):
        raise ValueError(f"bad cards claim {side!r}")
    return {"kind": "cards", "side": side, "line": float(line), "cover": "win"}


def no_draw_claim() -> dict:
    """``dc_12`` -- "the fixture produces a result, not a draw".

    The complement of ``result_claim("draw", "win")``, and the directive's §6
    composition rule scores it as the negation of that claim's votes. ``side`` is
    ``"no_draw"`` rather than a team so nothing downstream can read it as a
    favourite; ``_norm_dir`` in ``report.py`` maps it to ``"neutral"``, which is
    the honest direction for a market that is about neither team."""
    return {"kind": "no_draw", "side": "no_draw", "cover": "win"}


def either_half_claim(team: str) -> dict:
    """``(home|away)_either_half`` -- the team leads at half-time OR wins."""
    if team not in ("home", "away"):
        raise ValueError(f"bad either-half claim {team!r}")
    return {"kind": "either_half", "team": team, "side": team, "cover": "win"}


def union_claim(team: str, line: float = 2.5, *, direction: str = "over") -> dict:
    """``(home|away)_or_over25`` / ``_or_under25`` -- the team wins OR the total
    lands on ``direction`` of ``line``.

    ``direction`` defaults to ``"over"``, which is the contract spelling the plan
    names (``union(team, line=2.5)``). The ``_or_under`` siblings get
    ``direction="under"`` rather than ``None``: they are a real, computable claim
    that happens to be barred from shipping by the Under rule, and calling them
    uncomputable would be a different (and wrong) statement."""
    if team not in ("home", "away") or direction not in ("over", "under"):
        raise ValueError(f"bad union claim {team!r}/{direction!r}")
    return {"kind": "union", "team": team, "side": direction,
            "line": float(line), "cover": "win"}


def htft_claim(ht_side: str, ft_side: str) -> dict:
    """``htft_<ht>_<ft>`` -- half-time side AND full-time side.

    ``side`` is the FULL-TIME side because that is the outcome the leg is decided
    on at 90 minutes; the half-time side is carried separately so F9 (half
    tendency) can vote on it without re-parsing the claim."""
    if ht_side not in ("home", "draw", "away") or ft_side not in ("home", "draw", "away"):
        raise ValueError(f"bad htft claim {ht_side!r}/{ft_side!r}")
    return {"kind": "htft", "ht_side": ht_side, "ft_side": ft_side,
            "side": ft_side, "cover": "win"}


# --------------------------------------------------------------------------- #
# line / pattern parsing
# --------------------------------------------------------------------------- #

def _digits_line(digits: str) -> float | None:
    """``"05"`` -> 0.5, ``"15"`` -> 1.5, ``"175"`` -> 1.75, ``"5"`` -> 5.0.

    The contract's compressed spelling. Same arithmetic as
    ``settlement.grading._digits_line`` and the old ``candidates._line_of`` AH
    branch (``int(d) / 10 ** (len(d) - 1)``) -- three copies of it would be three
    chances to disagree about what ``ah_home_minus025`` means, so it is stated
    once here and the callers pass the digits in."""
    if not digits or not digits.isdigit():
        return None
    n = int(digits)
    if len(digits) == 1:
        return float(n)
    return n / 10 ** (len(digits) - 1)


def _goals_line(digits: str) -> float | None:
    """The GOALS encoding only: ``"05"`` -> 0.5, ``"175"`` -> 1.75, ``"5"`` -> 5.0.

    Deliberately NOT :func:`_digits_line`. The two differ on a leading-zero
    three-digit string (``"025"``: 2.5 here, 0.25 there), because the goals
    markets predate the AH encoding and ``candidates._line_of`` special-cased the
    leading zero. No contract type exercises the difference, but the legacy path
    has to stay byte-identical (plan §6 criterion 7), so the arithmetic is
    reproduced rather than unified."""
    if not digits or not digits.isdigit():
        return None
    if len(digits) == 1:
        return float(digits)
    if digits[0] == "0":
        return float(digits) / 10
    return int(digits) / 10 ** (len(digits) - 1)


_GOALS_TYPE = re.compile(r"^(over|under)(\d+)$")
_TEAM_TYPE = re.compile(r"^team_(home|away)_(over|under)(\d+)$")
_HALF_TYPE = re.compile(r"^(fh|sh)_(over|under)(\d+)$")
#: `corners_over_8_5` / `cards_over_5_5` -- the line is DOT-SEPARATED, which is a
#: different encoding from the goals markets' `over25` and gets its own pattern
#: rather than a guess (same reasoning as `settlement.grading._count_line`).
_COUNT_TYPE = re.compile(r"^(corners|cards)_(over|under)_(\d+)_(\d+)$")
_AH_TYPE = re.compile(r"^ah_(home|away)_(plus|minus)(\d+)$")
_HTFT_TYPE = re.compile(r"^htft_(home|draw|away)_(home|draw|away)$")
_EITHER_TYPE = re.compile(r"^(home|away)_either_half$")
_UNION_TYPE = re.compile(r"^(home|away)_or_(over|under)(\d+)$")


# --------------------------------------------------------------------------- #
# the table
# --------------------------------------------------------------------------- #

def _refusal_reason(mt: str) -> str | None:
    """Why this market type is on the refused list, or ``None`` if it is not.

    Purely a prefix/suffix test, deliberately separate from
    :func:`claim_for_directive` so neither has to call the other: a classifier
    that asks the table whether it has an entry, and a table that asks the
    classifier why it does not, is a cycle that only shows up on the first
    unrecognised market type."""
    if mt.startswith("sh_dc_"):
        return "sh_double_chance"
    if mt.startswith("bh_"):
        return "both_halves"
    if mt.startswith("gb_"):
        return "goal_bounds"
    if mt.startswith("shots_") or mt.startswith("sot_"):
        # Two words, one refusal. ``shots_*`` is the true Shots ladder (SportyBet
        # 900394) and ``sot_*`` is Shots on Target (900393) -- separate market
        # words since 2026-10-24, but neither has a claim in this table yet, so
        # both must be refused rather than one silently borrowing the other's
        # meaning. Gismo does expose ``shotsontarget``, so this is a missing
        # claim, not a missing stat: writing the ``sot_*`` claim is what moves
        # them from named-but-unmodelled to modelled.
        return "shots_on_target"
    if mt.endswith("_and_over25"):
        return "dc_and_total"
    if mt.endswith("_to_qualify"):
        return "to_qualify"
    return None


def uncomputable_reason(market_type: str) -> str | None:
    """Why this contract market type gets no claim, or ``None`` when it has one.

    Kept separate from :func:`claim_for` so a caller can label a refused
    candidate without building a claim, and so the §3d census has one function to
    ask instead of re-deriving the pattern match."""
    mt = (market_type or "").strip().lower()
    reason = _refusal_reason(mt)
    if reason is not None:
        return reason
    claim, _ = claim_for_directive(mt, "home" if mt == "match_result" else None, None)
    return None if claim is not None else "unknown_market_type"


def claim_for_directive(
    market_type: str, side: str | None, line: float | None,
) -> tuple[dict | None, str | None]:
    """``(claim, uncomputable_reason)`` for the full directive table.

    Exactly one is not ``None``. Returning the refusal reason alongside the claim
    is what lets the caller stamp ``UNCOMPUTABLE_SIGNALS`` and count the census
    without a second pattern match that could disagree with this one.

    ``match_result`` is the one type whose claim depends on its ``side``: the
    contract type names the FAVOURITE'S win, so "Home" and "Away" are the same
    type with different directions. ``side=None`` therefore has no claim, which is
    honest -- ``market_map`` never produces that combination."""
    mt = (market_type or "").strip().lower()

    m = _GOALS_TYPE.match(mt)
    if m:
        ln = _goals_line(m.group(2))
        return (goals_claim(m.group(1), ln), None) if ln is not None else (None, "unknown_market_type")

    m = _TEAM_TYPE.match(mt)
    if m:
        ln = _digits_line(m.group(3))
        return ((team_goals_claim(m.group(1), m.group(2), ln), None)
                if ln is not None else (None, "unknown_market_type"))

    m = _HALF_TYPE.match(mt)
    if m:
        ln = _digits_line(m.group(3))
        return ((half_goals_claim(m.group(1), m.group(2), ln), None)
                if ln is not None else (None, "unknown_market_type"))

    m = _COUNT_TYPE.match(mt)
    if m:
        ln = float(f"{m.group(3)}.{m.group(4)}")
        make = corners_claim if m.group(1) == "corners" else cards_claim
        return make(m.group(2), ln), None

    m = _AH_TYPE.match(mt)
    if m:
        ln = _digits_line(m.group(3))
        if ln is None:
            return None, "unknown_market_type"
        if m.group(2) == "minus":
            ln = -ln
        # +0.5 and wider survive a draw, so the opposing signal is damped.
        return result_claim(m.group(1), "not_lose" if ln >= 0.5 else "win"), None

    m = _HTFT_TYPE.match(mt)
    if m:
        return htft_claim(m.group(1), m.group(2)), None

    m = _EITHER_TYPE.match(mt)
    if m:
        return either_half_claim(m.group(1)), None

    m = _UNION_TYPE.match(mt)
    if m:
        ln = _digits_line(m.group(3))
        return ((union_claim(m.group(1), ln, direction=m.group(2)), None)
                if ln is not None else (None, "unknown_market_type"))

    if mt in ("btts_yes", "btts_no"):
        return btts_claim(mt[5:]), None
    if mt == "dc_1x":
        return result_claim("home", "not_lose"), None
    if mt == "dc_12":
        return no_draw_claim(), None
    if mt == "dc_x2":
        return result_claim("away", "not_lose"), None
    if mt in ("dnb_home", "dnb_away"):
        return result_claim(mt[4:], "win"), None
    if mt == "match_result_draw":
        return result_claim("draw", "win"), None
    if mt == "match_result" and side in ("home", "away"):
        return result_claim(side, "win"), None

    return None, _refusal_reason(mt) or "unknown_market_type"


def claim_for_legacy(market_type: str, side: str | None,
                     line: float | None) -> dict | None:
    """The pre-WS3 table, verbatim. See the module docstring on why this is a
    separate function rather than a branch."""
    mt = market_type
    m = _GOALS_TYPE.match(mt)
    if m:
        ln = _goals_line(m.group(2))
        return goals_claim(m.group(1), ln) if ln is not None else None
    if mt in ("btts_yes", "btts_no"):
        return btts_claim(mt[5:])
    if mt == "dc_1x":
        return result_claim("home", "not_lose")
    if mt == "dc_x2":
        return result_claim("away", "not_lose")
    if mt in ("dnb_home", "dnb_away"):
        return result_claim(mt[4:], "win")
    if mt == "match_result_draw":
        return result_claim("draw", "win")
    m = _AH_TYPE.match(mt)
    if m:
        ln = _digits_line(m.group(3))
        if ln is None:
            return None
        if m.group(2) == "minus":
            ln = -ln
        return result_claim(m.group(1), "not_lose" if ln >= 0.5 else "win")
    if mt == "match_result" and side in ("home", "away"):
        return result_claim(side, "win")
    return None


def claim_for(
    market_type: str,
    side: str | None,
    line: float | None,
    *,
    mode: str | None = None,
    census: "UncomputableCensus | None" = None,
) -> dict | None:
    """The claim a leg needs to be true. ``None`` = no claim (see §3b).

    ``mode=None`` reads ``ORACLE_SELECTION_MODE``. In ``legacy`` this is exactly
    the pre-WS3 function, so the rollback board is unchanged; in ``directive`` it
    is the full table. ``census``, when given, is incremented with the refusal
    reason for every market type that gets no claim (§3d)."""
    resolved = mode or selection_mode()[0]
    if resolved == "legacy":
        return claim_for_legacy(market_type, side, line)
    claim, reason = claim_for_directive(market_type, side, line)
    if claim is None and census is not None:
        census.note(reason or "unknown_market_type")
    return claim


# --------------------------------------------------------------------------- #
# settlement feasibility (WS3 §3c)
# --------------------------------------------------------------------------- #

#: Claim kinds whose count NO result source in this repo can grade.
#:
#: Evidence (2026-10-07, verified against every result reader, not assumed):
#:   * ``tools/settle_daily.py::FixtureResult`` carries ``corners`` and
#:     ``shots_on_target`` -- there is no ``cards`` field to read into.
#:   * ``read_gismo_results`` reads ``corners`` and ``shotsontarget`` off the
#:     gismo match-result document and nothing else.
#:   * The real captured gismo ``stats_team_lastxextended`` documents (4 teams,
#:     30 match objects, ``.tmp/api_discovery/sportybet_endpoint_map.json``) carry
#:     ``corners`` on 28 of 30 matches and NO card key of any kind -- no
#:     ``cards``, ``yellowcards``, ``redcards`` or ``bookings``.
#:   * The live sidecar's only card-named keys are ``statscoverage.yellowcards`` /
#:     ``.redcards``, which are BOOLEANS ("does the book offer this stat") and
#:     ``stats.disciplinary``, which is a SEASON AVERAGE per team, not a match.
#:   * ``scrape_match_results.py``'s ``ScoreResult`` carries goals and half-time
#:     goals only.
#:
#: So a card leg is priced, mappable, claimable -- and ungradable. It stays a
#: candidate (the rejection is visible) and is stamped ``UNSETTLEABLE_MARKET``,
#: which is a hard rule (D6): never ship what the tally cannot grade.
UNSETTLEABLE_FAMILIES = ("cards",)

#: ``evidence.score_candidate`` only knows how to vote three kinds. Anything else
#: reaching it today falls through ``_b_h2h`` into the RESULT branch, where a
#: corners claim is scored on a home/away win gap -- a vote about a different
#: market. WS4's ``signal_families.score_families`` is that consumer (wired in
#: ``candidates.tally``); the neutral-tally path in ``score_tally`` keeps the
#: honest statement for any caller that still reaches the legacy scorer with
#: a non-legacy kind.
LEGACY_SCORED_KINDS = frozenset({"goals", "btts", "result"})


def needs_signal_families(claim: Optional[dict]) -> bool:
    """True when the claim's family can only be scored by WS4's F1-F10."""
    return claim is not None and claim.get("kind") not in LEGACY_SCORED_KINDS


def settle_gate_reason(market_type: str) -> Optional[str]:
    """``UNSETTLEABLE_MARKET`` for a family no result source can grade, else None."""
    mt = (market_type or "").strip().lower()
    for fam in UNSETTLEABLE_FAMILIES:
        if mt == fam or mt.startswith(fam + "_"):
            return UNSETTLEABLE_MARKET
    return None


def is_settleable_market(market_type: str) -> bool:
    """Whether the tally could grade this market type at all."""
    return settle_gate_reason(market_type) is None


# --------------------------------------------------------------------------- #
# §3d -- the unmapped / unpriceable census
# --------------------------------------------------------------------------- #

class UncomputableCensus:
    """Counts WHY markets never became candidates, by reason.

    A census that reports only the markets it handled is indistinguishable from a
    census that found nothing wrong. This one records refusals, and
    :meth:`top` exists because the report shows the top ten (plan §3d) -- the tail
    is a long tail of one-off feed ids that would otherwise crowd out the two or
    three reasons that actually matter.

    Every bucket in :data:`CENSUS_REASONS` is present in :meth:`counts`, including
    the zero-valued ones, for the same reason ``settlement.family_census`` keeps
    its empty families: "we have never seen one" and "we ship this" must not read
    the same.
    """

    __slots__ = ("_counts",)

    def __init__(self) -> None:
        self._counts: dict[str, int] = {r: 0 for r in CENSUS_REASONS}

    def note(self, reason: str, n: int = 1) -> None:
        """Count one refusal. An unknown reason string is counted under itself, so
        a new refusal mode shows up in the census instead of vanishing into a
        bucket that was not declared."""
        self._counts[reason] = self._counts.get(reason, 0) + int(n)

    def note_market(self, market_type: str) -> Optional[str]:
        """Count the refusal for ``market_type``; return the reason, or ``None``
        when it has a claim and so is not a census entry."""
        reason = uncomputable_reason(market_type)
        if reason is not None:
            self.note(reason)
        return reason

    def counts(self) -> dict[str, int]:
        """A copy, so a caller cannot mutate the census by holding the dict."""
        return dict(self._counts)

    def total(self) -> int:
        return sum(self._counts.values())

    def top(self, n: int = 10) -> list[tuple[str, int]]:
        """The ``n`` largest NON-ZERO buckets, most frequent first, ties broken by
        name so the report is stable between runs.

        Zero buckets are excluded here even though :meth:`counts` keeps them.
        The two views answer different questions and conflating them is the bug
        this class exists to prevent: ``counts()`` is the full table, where "we
        have never seen one" must be visible next to "we ship this"; ``top()`` is
        the report's panel, where a row reading ``goal_bounds: 0`` is noise that
        pushes a real problem off the bottom."""
        rows = sorted(((r, n) for r, n in self._counts.items() if n),
                      key=lambda kv: (-kv[1], kv[0]))
        return rows[:n]

    def merge(self, other: "UncomputableCensus") -> "UncomputableCensus":
        """Fold another census into this one (run-level roll-up across fixtures)."""
        for reason, n in other.counts().items():
            self.note(reason, n)
        return self

    def reset(self) -> None:
        self._counts = {r: 0 for r in CENSUS_REASONS}

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        rows = ", ".join(f"{k}={v}" for k, v in sorted(self._counts.items()) if v)
        return f"UncomputableCensus({rows or 'empty'})"
