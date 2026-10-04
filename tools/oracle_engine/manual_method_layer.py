"""[2026-10-03 P1] The manual-method layer (GLM independent audit), Python side.

Ported from ``packages/engine/src/marketsV3/manualMethodLayer.ts``
(``classifyFixture`` :94). Plan §4.1 listed this as NOT PORTED; the P0
reachability pass found it REACHABLE with OUTPUTS SHIPPING ON EVERY ROW —
``methodTag`` / ``methodPick`` / ``methodConfidence`` (:7461-:7481) plus the
``fixtureReports`` copy at :7966. Drop it and the board loses three delivered
columns the report renders.

DOCTRINE (verbatim from the TS header — this is owner-approved methodology, not
a heuristic we get to re-tune):
    The market de-vig is the SANITY ANCHOR — a side tag only becomes
    STRONG-NONGOALS when the market favourite agrees. AVOID is first-class
    (probability ≠ value). H2H dominance weight scales with sample size
    (stale-H2H guard).

REACHABILITY CAVEAT
    ``methodTag`` is READ at ``oracleBetMarketEngine.ts`` :10218 (a LOW-CEILING
    fixture never ships dc-combo / or-side rows) and counted at :9799 inside
    ``dataSignalCountOf``. Both are DECISION reads — but both also live inside
    ``selectLumpedSlate`` (:9923), which is not on the default path
    (``ORACLE_SELECTION_V3=on`` sends the board to ``runSelectionV3`` :8934).
    So under defaults this is an OUTPUT obligation only: port it to keep the
    columns, not because it currently changes which row wins. If P8/P10 ever
    revives ``selectLumpedSlate``, the gate needs porting too — noted in the
    P1 PR body rather than silently assumed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

__all__ = [
    "MethodTag",
    "H2HRecord",
    "ManualMethodInput",
    "ManualMethodVerdict",
    "form_ppg",
    "season_ppg",
    "strength_edge",
    "goals_environment",
    "classify_fixture",
]

MethodTag = Literal[
    "GOALS-RICH", "STRONG-NONGOALS", "LOW-CEILING", "LEAN", "AVOID"
]

DEFAULT_SCORED = 1.3
DEFAULT_CONCEDED = 1.3

#: Season PPG is meaningless before this many games (TS: ``played < 5``).
_SEASON_PPG_MIN_PLAYED = 5


@dataclass(frozen=True)
class H2HRecord:
    """Per-team H2H record with resolved sides. Plain English: how many of the
    past meetings each side won, drew or lost, and how many of them went over
    2.5 goals — plus how many meetings that is based on (``sample``), which is
    what the weight thresholds below are keyed on."""

    home_wins: int = 0
    draws: int = 0
    away_wins: int = 0
    overs: int = 0
    sample: int = 0


@dataclass(frozen=True)
class ManualMethodInput:
    goals_home_scored: Optional[float] = None
    goals_home_conceded: Optional[float] = None
    goals_away_scored: Optional[float] = None
    goals_away_conceded: Optional[float] = None
    form_home: Optional[str] = None
    form_away: Optional[str] = None
    standings_home_points: Optional[float] = None
    standings_home_played: Optional[float] = None
    standings_away_points: Optional[float] = None
    standings_away_played: Optional[float] = None
    h2h: H2HRecord = H2HRecord()
    #: De-vigged 1X2 as (home, draw, away) — the market sanity anchor.
    market: tuple = (0.0, 0.0, 0.0)
    #: [O2 derby deflator] multiplies the goals environment (0.8 = -20%).
    env_deflator: Optional[float] = None


@dataclass(frozen=True)
class ManualMethodVerdict:
    tag: MethodTag
    pick: str
    confidence: float
    strength_edge: float
    environment: float
    h2h_overs_rate: Optional[float]


def form_ppg(last5: Optional[str]) -> float:
    """Points per game from a form string like ``"WWDLL"``. Unknown ⇒ 1.5."""
    if not last5:
        return 1.5
    pts = 0
    games = 0
    for char in last5.upper():
        if char == "W":
            pts += 3
            games += 1
        elif char == "D":
            pts += 1
            games += 1
        elif char == "L":
            games += 1
    return pts / games if games > 0 else 1.5



def season_ppg(
    points: Optional[float], played: Optional[float]
) -> Optional[float]:
    """Season points per game, or None below the sample floor (TS: played < 5).

    None, not 0.0: "too few games to say" and "averaged zero points" are
    different facts, and collapsing them is how a thin-sample team reads as a
    genuinely bad one. ``strength_edge`` treats None as neutral (0 contribution).
    """
    if points is None or not played or played < _SEASON_PPG_MIN_PLAYED:
        return None
    return points / played


def strength_edge(inp: ManualMethodInput) -> float:
    """How much stronger one side is than the other, blended from five sources.

    Weighted: recent form 0.35, season PPG 0.25, home attack vs away defence
    0.10, away attack vs home defence 0.10, and H2H dominance at a
    SAMPLE-SCALED weight (0.20 at >=6 meetings, 0.08 at >=3, else 0.02). That
    last one is the stale-H2H guard: a 0-0-0 record from two meetings must not
    outvote a season of form.
    """
    sh = inp.goals_home_scored if inp.goals_home_scored is not None else DEFAULT_SCORED
    ch = (
        inp.goals_home_conceded
        if inp.goals_home_conceded is not None
        else DEFAULT_CONCEDED
    )
    sa = inp.goals_away_scored if inp.goals_away_scored is not None else DEFAULT_SCORED
    ca = (
        inp.goals_away_conceded
        if inp.goals_away_conceded is not None
        else DEFAULT_CONCEDED
    )
    s_h = season_ppg(inp.standings_home_points, inp.standings_home_played)
    s_a = season_ppg(inp.standings_away_points, inp.standings_away_played)
    f_h = form_ppg(inp.form_home)
    f_a = form_ppg(inp.form_away)
    h2h_weight = 0.2 if inp.h2h.sample >= 6 else (0.08 if inp.h2h.sample >= 3 else 0.02)
    season_term = (s_h - s_a) if (s_h is not None and s_a is not None) else 0.0
    return (
        (f_h - f_a) * 0.35
        + season_term * 0.25
        + (sh - ca) * 0.1
        - (sa - ch) * 0.1
        + (inp.h2h.home_wins - inp.h2h.away_wins) * h2h_weight
    )


def goals_environment(inp: ManualMethodInput) -> float:
    """Expected goals in this fixture from the season scoring/conceding rates.

    ``(home scored + away conceded)/2 + (away scored + home conceded)/2`` — the
    two sides' attack-versus-defence pairings, averaged. This is the number the
    GOALS-RICH / LOW-CEILING tags are cut on.
    """
    sh = inp.goals_home_scored if inp.goals_home_scored is not None else DEFAULT_SCORED
    ch = (
        inp.goals_home_conceded
        if inp.goals_home_conceded is not None
        else DEFAULT_CONCEDED
    )
    sa = inp.goals_away_scored if inp.goals_away_scored is not None else DEFAULT_SCORED
    ca = (
        inp.goals_away_conceded
        if inp.goals_away_conceded is not None
        else DEFAULT_CONCEDED
    )
    return (sh + ca) / 2 + (sa + ch) / 2


def classify_fixture(inp: ManualMethodInput) -> ManualMethodVerdict:
    """Label the fixture's environment and name the market the doctrine implies.

    The order of the branches IS the doctrine — goals environment first, then
    low-ceiling, then a market-confirmed side lean, then a bare lean, then
    AVOID. Note the AVOID default is first-class (probability is not value),
    and that a side tag is only ever emitted when the DE-VIGGED market agrees
    (``m_h > 0.35`` / ``m_a > 0.3``), which is the sanity anchor that stops a
    model disagreeing with the book from shipping a confident side call.

    H2H overrides the blend where the sample is large: a fixture with env 3.1
    but 8/10 H2H unders is LOW-CEILING, not GOALS-RICH — the observed scoring
    pattern beats the season average (the Djurgardens case).
    """
    # [O2 derby deflator] high-stakes fixtures get the environment cut at source.
    env = goals_environment(inp) * (inp.env_deflator if inp.env_deflator is not None else 1.0)
    edge = strength_edge(inp)
    h2h = inp.h2h
    overs_rate = (h2h.overs / h2h.sample) if h2h.sample >= 4 else None
    m_h = inp.market[0] if len(inp.market) > 0 else 0.0
    m_a = inp.market[2] if len(inp.market) > 2 else 0.0

    # Goals-rich: high environment with H2H agreement (not contradicted).
    goals_rich = (
        (env >= 2.7 and (overs_rate is None or overs_rate >= 0.4))
        or (overs_rate is not None and overs_rate >= 0.7 and env >= 2.4)
    )
    # [2026-08-31 H5] Strong H2H unders trend overrides a high environment.
    h2h_unders_dominant = (
        overs_rate is not None and h2h.sample >= 8 and overs_rate <= 0.3
    )
    # Low-ceiling: low environment, or middling env with strong H2H unders.
    low_ceiling = (
        env <= 2.1
        or (env <= 2.4 and overs_rate is not None and overs_rate <= 0.35)
        or (h2h_unders_dominant and env < 3.4)
    )
    both_score = (inp.goals_home_scored or 0) > 0.8 and (inp.goals_away_scored or 0) > 0.8
    both_concede = (
        (inp.goals_home_conceded or 0) > 0.8 and (inp.goals_away_conceded or 0) > 0.8
    )

    sample_bonus = (0.15 if h2h.sample >= 6 else 0.0) + (
        0.15
        if (inp.standings_home_played or 0) >= 6 and (inp.standings_away_played or 0) >= 6
        else 0.0
    )
    confidence = min(1.0, 0.3 + abs(edge) * 0.4 + sample_bonus)

    def verdict(tag: MethodTag, pick: str) -> ManualMethodVerdict:
        return ManualMethodVerdict(
            tag=tag,
            pick=pick,
            confidence=confidence,
            strength_edge=edge,
            environment=env,
            h2h_overs_rate=overs_rate,
        )

    if goals_rich:
        pick = "BTTS Yes / Over 2.5" if (both_score and both_concede) else "Over 2.5"
        return verdict("GOALS-RICH", pick)
    if low_ceiling:
        return verdict("LOW-CEILING", "Under 2.5 / BTTS No")
    if edge > 0.5 and m_h > 0.35:
        return verdict("STRONG-NONGOALS", "Home win / -0.5 AH")
    if edge < -0.5 and m_a > 0.3:
        return verdict("STRONG-NONGOALS", "Away win / +0.5 AH")
    if edge > 0.25:
        return verdict("LEAN", "Home DNB / DC 1X")
    if edge < -0.25:
        return verdict("LEAN", "Away DNB / DC X2")
    return verdict("AVOID", "NO BET")
