"""Report-only shadow fields: ``finishingShadow`` and ``refereeShadow``.

Pure ports of two TS diagnostics that are computed unconditionally and read by
NO pricing, gating, selection or staking path:

  * ``shadowFinishingRegression``  -> ``packages/engine/src/marketsV3/finishingRegression.ts``
  * ``shadowRefereeCards``         -> ``packages/engine/src/marketsV3/refereeCardsShadow.ts``
  * TS call sites                  -> ``marketsV3/analyzeFixtureMarkets.ts`` ~984-993
  * TS input derivation            -> ``packages/runtime/src/sportyBetStats.ts``
    ``buildStatsOverride`` (scoredPer90 / npxgf / cardsAvg / refereeCardsRate)
  * Field contract                 -> ``contract/slate.schema.json`` ``finishingShadow`` /
    ``refereeShadow`` (optional, ``object | null``; null = "not computed").

REPORT-ONLY GUARANTEE. Every public function takes the sidecar event ``ev`` and
(optionally) the row, READS them, and returns only the shadow value. Nothing is
mutated and no pick, probability, odds or stake is ever touched or returned.
No clock reads, no I/O.
"""
from __future__ import annotations

import math
from typing import Any

FINISHING_REGRESSION_THRESHOLD_DEFAULT = 0.25
REFEREE_CARDS_SHADOW_THRESHOLD_DEFAULT = 0.15
MIN_PLAYED_FOR_OVERRIDE = 4  # sportyBetStats.ts: MIN_PLAYED_FOR_OVERRIDE
RECENT_W = 0.6               # sportyBetStats.ts: blendRecencyScored


def _num(v: Any) -> float | None:
    """A finite real number, else None (bool / str / NaN / inf all rejected,
    mirroring TS ``typeof v === "number" && Number.isFinite(v)``)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _js_round(x: float) -> int:
    """JS ``Math.round`` (half rounds up), unlike Python's banker's rounding."""
    return int(math.floor(x + 0.5))


# ── pure ports (explicit-argument form) ──────────────────────────────────────
def _evaluate_side(side: str, npxgf: Any, actual: Any, threshold: float) -> dict | None:
    n, a = _num(npxgf), _num(actual)
    if n is None or n <= 0:
        return None
    if a is None:
        return None
    ratio = a / n
    if abs(ratio - 1) < threshold:
        return None
    return {
        "side": side,
        "npxgf": n,
        "actualScoredPer90": a,
        "ratio": ratio,
        "direction": "overperforming" if ratio > 1 else "underperforming",
    }


def shadow_finishing_regression(
    home_npxgf: Any = None,
    home_scored_per90: Any = None,
    away_npxgf: Any = None,
    away_scored_per90: Any = None,
    threshold_pct: float = FINISHING_REGRESSION_THRESHOLD_DEFAULT,
) -> dict:
    """TS ``shadowFinishingRegression``. Always returns
    ``{"thresholdPct", "candidates": [...]}``; empty candidates is the common case."""
    candidates = []
    home = _evaluate_side("home", home_npxgf, home_scored_per90, threshold_pct)
    if home:
        candidates.append(home)
    away = _evaluate_side("away", away_npxgf, away_scored_per90, threshold_pct)
    if away:
        candidates.append(away)
    return {"thresholdPct": threshold_pct, "candidates": candidates}


def format_finishing_regression_shadow(fixture_label: str, result: dict) -> str | None:
    """TS ``formatFinishingRegressionShadow`` (report line; None when nothing diverges)."""
    cands = result.get("candidates") or []
    if not cands:
        return None
    pct = _js_round(result["thresholdPct"] * 100)
    lst = "; ".join(
        f"{c['side']} {c['direction']} npxG by {abs(_js_round((c['ratio'] - 1) * 100))}% "
        f"({c['actualScoredPer90']:.2f} actual vs {c['npxgf']:.2f} npxG)"
        for c in cands
    )
    return f"{fixture_label}: finishing-luck shadow (±{pct}% threshold, not applied) — {lst}"


def shadow_referee_cards(
    model_cards_mean: Any = None,
    referee_cards_rate: Any = None,
    threshold_pct: float = REFEREE_CARDS_SHADOW_THRESHOLD_DEFAULT,
) -> dict | None:
    """TS ``shadowRefereeCards``. None when either input is missing / non-finite /
    non-positive, or the divergence is below ``threshold_pct`` (>=, not >)."""
    m, r = _num(model_cards_mean), _num(referee_cards_rate)
    if m is None or m <= 0 or r is None or r <= 0:
        return None
    ratio = r / m
    dev = abs(ratio - 1)
    if dev < threshold_pct:
        return None
    return {
        "modelCardsMean": m,
        "refereeCardsRate": r,
        "ratio": ratio,
        "deviationPct": dev,
        "direction": "stricter" if ratio > 1 else "lenient",
    }


def format_referee_cards_shadow(
    fixture_label: str, referee_name: str | None, result: dict | None
) -> str | None:
    """TS ``formatRefereeCardsShadow``."""
    if not result:
        return None
    pct = _js_round(result["deviationPct"] * 100)
    who = referee_name if referee_name is not None else "referee"
    thr = _js_round(REFEREE_CARDS_SHADOW_THRESHOLD_DEFAULT * 100)
    return (
        f"{fixture_label}: referee cards shadow ({who}, ±{thr}% threshold, not applied) — "
        f"{result['direction']} by {pct}% ({result['refereeCardsRate']:.2f} referee rate vs "
        f"{result['modelCardsMean']:.2f} model mean)"
    )


# ── sidecar-event adapters (derive TS inputs from ``ev``) ────────────────────
def _d(x: Any) -> dict:
    return x if isinstance(x, dict) else {}


def _valid_per90(v: Any) -> float | None:
    """TS ``validPer90``: finite and >= 0."""
    n = _num(v)
    return n if n is not None and n >= 0 else None


def _scored_per90(stats: dict, side: str) -> float | None:
    """TS ``buildStatsOverride`` scoredPer90H/A: venue-split scoringConceding.scored_avg
    when that side has >= MIN_PLAYED_FOR_OVERRIDE matches, else goals.avg_scored;
    then the 0.6 recent / 0.4 season blend when ``recentGoals.<side>.scored_avg`` is
    present. (The form-string temporal-decay fallback is NOT ported: with no
    recentGoals it returns the season average — see module report.)"""
    sc = _d(_d(stats.get("scoringConceding")).get(side))
    goals = _d(_d(stats.get("goals")).get(side))
    ok = (_num(sc.get("matches")) or 0) >= MIN_PLAYED_FOR_OVERRIDE
    season = _valid_per90(sc.get("scored_avg")) if ok else None
    if season is None:
        season = _valid_per90(goals.get("avg_scored"))
    if season is None or season <= 0:
        return season
    recent = _num(_d(_d(stats.get("recentGoals")).get(side)).get("scored_avg"))
    if recent is not None and recent > 0:
        return recent * RECENT_W + season * (1 - RECENT_W)
    return season


def finishing_shadow(
    ev: dict, row: dict | None = None,
    threshold_pct: float = FINISHING_REGRESSION_THRESHOLD_DEFAULT,
) -> dict:
    """The dict stored under ``row['finishingShadow']``. Reads ``ev`` only
    (``row`` accepted for call-site symmetry, never read or mutated)."""
    ev = _d(ev)
    stats = _d(ev.get("stats"))
    xg = _d(ev.get("xg")) or _d(stats.get("xg"))
    return shadow_finishing_regression(
        _d(xg.get("home")).get("npxgf"), _scored_per90(stats, "home"),
        _d(xg.get("away")).get("npxgf"), _scored_per90(stats, "away"),
        threshold_pct,
    )


def _cards_avg(disc: Any) -> float | None:
    """TS ``cards`` in buildStatsOverride: yellow_avg (>0) + red_avg (finite, else 0)."""
    d = _d(disc)
    y = _num(d.get("yellow_avg"))
    if y is None or y <= 0:
        return None
    r = _num(d.get("red_avg"))
    return y + (r if r is not None else 0.0)


def _referee(ev: dict) -> dict:
    stats = _d(ev.get("stats"))
    return _d(stats.get("referee")) or _d(ev.get("referee"))


def referee_shadow(
    ev: dict, row: dict | None = None,
    threshold_pct: float = REFEREE_CARDS_SHADOW_THRESHOLD_DEFAULT,
) -> dict | None:
    """The value stored under ``row['refereeShadow']`` (None = not computed /
    below threshold). Model mean = home + away cards avg from the UNADJUSTED
    disciplinary block (TS ``cardsMeansBase``, no referee nudge). The referee
    needs a ``name`` and a finite ``cardsRate`` (alias ``cards_per_game``)."""
    ev = _d(ev)
    stats = _d(ev.get("stats"))
    disc = _d(stats.get("disciplinary"))
    h, a = _cards_avg(disc.get("home")), _cards_avg(disc.get("away"))
    model = h + a if h is not None and a is not None else None
    ref = _referee(ev)
    rate = _num(ref.get("cardsRate"))
    if rate is None:
        rate = _num(ref.get("cards_per_game"))
    if not ref.get("name") or rate is None:
        rate = None
    return shadow_referee_cards(model, rate, threshold_pct)


def shadow_fields(ev: dict, row: dict | None = None) -> dict:
    """``{"finishingShadow": ..., "refereeShadow": ...}`` — the ONLY thing returned.
    Merge it onto a row yourself; this module never writes to ``ev`` or ``row``."""
    return {
        "finishingShadow": finishing_shadow(ev, row),
        "refereeShadow": referee_shadow(ev, row),
    }
