"""[2026-10-03 P1] The A-E ranking framework + classification, Python side.

Ported from ``packages/engine/src/marketsV3/oracleBetMarketEngine.ts``
``rankMarket`` (:2510) — the TS "patterns trap-ranking" the plan §4.1 listed as
NOT PORTED. The P0 reachability pass (``docs/PORT_REACHABILITY_2026-10-03.md``)
found it REACHABLE and load-bearing: ``runOracleBetMarketEngine`` reads
``top.overallScore`` to set ``verdictSummary.confidence`` (:9414-:9418), and
``verdictSummary`` is a TOP-LEVEL slate key. Drop this and every delivered
board's confidence field has nothing to read. It is ported HERE, in P1, rather
than at P4, because P1 is where the candidate object is first built — a wrong
port here shows up in golden replay rather than silently at cutover.

REACHABILITY CAVEAT (read before assuming these are gates)
    ``classification`` filters the viable pool at ``:9219`` and ``overallScore``
    tie-breaks at ``:10088`` — but BOTH lines live inside ``selectLumpedSlate``
    (:9923), which is NOT on the default path: ``ORACLE_SELECTION_V3`` defaults
    to ``on``, so ``runSelectionV3`` (:8934) decides. Those two reads are dead
    under defaults. The LIVE read is the ``verdictSummary.confidence`` one above.
    So this port is an OUTPUT obligation, not a selection gate.

THE STRONG BAR IS A CONJUNCTION, NOT ONE NUMBER
    "STRONGLY Recommended" requires overall > ``overall_gt`` AND model
    probability > ``prob_gt``. The bar is DATA-DERIVED from
    ``docs/strong_bar_calibration.json`` (currently 85 / 0.85) — note the
    calibrated ``prob_gt`` is 0.85, much stricter than the 85 / 0.65 hard-coded
    fallback. The downgrade ladder below is applied at grading time so this
    function never emits half a conjunction.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

__all__ = [
    "Classification",
    "StrongBar",
    "RankMarketResult",
    "STRONG_BAR_FALLBACK",
    "parse_strong_bar",
    "default_bar",
    "rank_market",
    "confidence_of",
]

Classification = Literal[
    "STRONGLY Recommended",
    "Recommended",
    "Viable / Conservative",
    "Consider",
    "Avoid / Insufficient Evidence",
]

_MODEL_AGREEMENT_SCORE = {"high": 0.9, "medium": 0.6, "low": 0.3}

# Below this the model is too weak to carry even a "Recommended" label.
_PROB_FLOOR_RECOMMENDED = 0.55


@dataclass(frozen=True)
class StrongBar:
    """The conjunction halves. Mirrors ``StrongBar`` in strongBar.ts."""

    overall_gt: float
    prob_gt: float


@dataclass(frozen=True)
class RankMarketResult:
    overall_score: float
    classification: Classification


def _num(value: object) -> Optional[float]:
    """A finite float, or None. Mirrors ``num`` in strongBar.ts."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return f if f == f and f not in (float("inf"), float("-inf")) else None
    return None


def _valid_bar(overall: Optional[float], prob: Optional[float]) -> Optional[StrongBar]:
    if overall is None or prob is None:
        return None
    if not (0 < overall < 100) or not (0 < prob < 1):
        return None
    return StrongBar(overall_gt=overall, prob_gt=prob)


def parse_strong_bar(
    json_text: Optional[str] = None,
    env_overall_prob: Optional[str] = None,
    calibration_path: Optional[Path] = None,
) -> StrongBar:
    """JSON wins; then the env ``"o,p"`` pair; then the fallback. Never raises.

    Three orders of precedence, each failing SILENTLY to the next:
      1. a JSON object with ``{overall_gt, prob_gt}`` (both in range);
      2. an ``"o,p"`` string (the TS ``ORACLE_STRONG_BAR`` env var, injected as a
         parameter so this module keeps its no-I/O contract — the TS module takes
         the raw JSON text for the same reason);
      3. ``STRONG_BAR_FALLBACK``.
    ``calibration_path`` is a convenience for callers that already have a
    filesystem (the port reads ``docs/strong_bar_calibration.json``); it is
    read-and-ignored on any error.
    """
    if json_text is None and calibration_path is not None:
        try:
            json_text = calibration_path.read_text(encoding="utf-8")
        except OSError:
            json_text = None

    if json_text:
        try:
            parsed = json.loads(json_text)
            if isinstance(parsed, dict):
                bar = _valid_bar(
                    _num(parsed.get("overall_gt")), _num(parsed.get("prob_gt"))
                )
                if bar is not None:
                    return bar
        except (ValueError, TypeError):
            pass  # fall through to env, then the fallback

    if env_overall_prob:
        parts = env_overall_prob.split(",")
        if len(parts) == 2:
            try:
                overall = float(parts[0].strip())
                prob = float(parts[1].strip())
            except ValueError:
                overall = prob = None  # type: ignore[assignment]
            bar = _valid_bar(overall, prob)
            if bar is not None:
                return bar

    return STRONG_BAR_FALLBACK


def default_bar() -> StrongBar:
    """The bar derived from the committed calibration file, else the fallback.

    Plain English: the file is the tuning; this reads it so P1 does not have to
    pass the bar around, and falls back if the file is missing or malformed.
    """
    root = Path(__file__).resolve().parents[2]
    return parse_strong_bar(
        calibration_path=root / "docs" / "strong_bar_calibration.json"
    )

# The long-standing fallback, also used when the calibration file is absent or
# invalid — behaviour can never regress silently.
def rank_market(
    *,
    model_prob: float,
    model_agreement: Literal["high", "medium", "low"],
    data_quality: float,
    forecast_stability_pp_change: float,
    market_disagreement_pp: Optional[float],
    occam_penalty: float = 0.0,
    bar: Optional[StrongBar] = None,
) -> RankMarketResult:
    """Score a candidate 0-100 and label it A-E.

    Five weighted inputs (A-E), each 0-100, then the Occam penalty subtracted
    and the result clamped:

      A 0.30  the model's own probability — the honest probability of winning.
      B 0.25  model agreement (high .9 / medium .6 / low .3).
      C 0.20  data quality (DQS).
      D 0.15  stability — a 50pp forecast swing costs the full 0.25 penalty,
              capped there so a wild swing cannot dominate the score.
      E 0.10  market disagreement, floored at 0 (a negative value is not a
              bonus; disagreement is a cost, never a credit).

    The Occam penalty subtracts: among qualifying +EV markets, the one derived
    from the fewest independent variables outranks multi-leg combos. That is
    the whole reason this is a ranking function and not just a probability.
    """
    if bar is None:
        bar = default_bar()

    score_a = model_prob * 100.0
    score_b = _MODEL_AGREEMENT_SCORE[model_agreement] * 100.0
    score_c = data_quality
    stability = 1.0 - min(0.25, forecast_stability_pp_change / 50.0)
    score_d = stability * 100.0
    score_e = (
        market_disagreement_pp
        if market_disagreement_pp is not None and market_disagreement_pp > 0
        else 0.0
    )

    overall = 0.30 * score_a + 0.25 * score_b + 0.20 * score_c + 0.15 * score_d
    overall += 0.10 * score_e
    overall -= occam_penalty
    overall = max(0.0, min(100.0, overall))

    if overall > bar.overall_gt:
        classification: Classification = "STRONGLY Recommended"
    elif overall >= 75:
        classification = "Recommended"
    elif overall >= 60:
        classification = "Viable / Conservative"
    elif overall >= 45:
        classification = "Consider"
    else:
        classification = "Avoid / Insufficient Evidence"

    # The prob half of the conjunction, applied at grading time so this function
    # never emits half a conjunction.
    if classification == "STRONGLY Recommended" and model_prob <= bar.prob_gt:
        classification = "Recommended"
    if classification == "Recommended" and model_prob <= _PROB_FLOOR_RECOMMENDED:
        classification = "Viable / Conservative"

    return RankMarketResult(overall_score=overall, classification=classification)


def confidence_of(overall_score: float) -> Literal["High", "Medium", "Low"]:
    """``verdictSummary.confidence`` — the live consumer of ``overallScore``.

    Ported from ``runOracleBetMarketEngine`` :9414-:9418 so the one place on the
    live path that READS this score is pinned by a test. Thresholds are the TS
    literals (85 / 60) and are deliberately NOT read from the calibration file:
    the strong BAR is calibrated, this confidence BAND is not.
    """
    if overall_score > 85:
        return "High"
    if overall_score > 60:
        return "Medium"
    return "Low"

STRONG_BAR_FALLBACK = StrongBar(overall_gt=85.0, prob_gt=0.65)
