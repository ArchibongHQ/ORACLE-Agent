"""Evidence-only raw-stats engine (2026-10-21).

WHY THIS FILE EXISTS
    The 2026-10-20 corrected analysis was produced by two throw-away scripts
    (``.tmp/analysis/independent_1020.py`` and ``rebuild_1020.py``).  They were
    the first card that stopped manufacturing edges: raw sidecar stats only,
    a hard positive-EV test, a model-vs-market noise floor, and no padding.
    This module makes that analysis a first-class, testable engine path.

THE MODEL (ported, not re-invented)
    * one Dixon-Coles grid per fixture from season / venue / goals / recent /
      real-xG team rates;
    * weights ``season 1.00, venue 1.25, goals 0.60, recent 1.10, xg 1.35``;
    * sample decay ``1 - exp(-n/4)`` and shrink ``k = 3``;
    * lambda clamps ``0.35..3.4``, home ``1.08``, away ``0.95``;
    * market-total sanity anchor beyond ``0.85`` goals (half mix), total
      clamp ``1.0..4.4``, DC ``rho = -0.10``;
    * power de-vig, 75/25 empirical blend for match totals, 80/20 for team
      totals.

THE FIXES (the reason this is not the old board)
    * no asymmetric ``1.25`` floor on Over 1.5 / team Over 0.5;
    * no ``3pp..15pp`` edge band and no 15pp ceiling;
    * no ``dq >= 40`` / ``marketCount >= 60`` / tier-4 gate;
    * no PRIORITY market ordering and no top-N disagreement selection;
    * 39 is a ceiling, never a quota;
    * every admission must clear positive EV *and* the model noise floor
      (0.45 goals match totals, 0.22 goals team totals);
    * support is deduped to independent families: season/venue/recent/shots
      are one team-sample family, not four votes.  A real two-sided xG block
      is the one genuinely independent goals family in this feed, and a
      mirrored block (home xGF == away xGA exactly) is not evidence;
    * Under 4.5 is allowed only as a low-scoring value pick with independent
      two-sided xG and a projection at or below the owner's cap.  Under 3.5 is
      not auto-banned on a goal-rich league; it must clear its noise floor and
      pay positive EV.  A non-senior competition (women / youth / reserve) is
      labelled and never booked per contract D15 -- but it is still analysed,
      so the price is visible instead of silently dropped.

TWO LAYERS, ON PURPOSE
    ``value_board`` is EV-first: every bookable +EV row, one per fixture,
    ranked by EV.  ``evidence_only`` is the conservative portfolio the owner
    asked to preserve: one low-variance primary market per fixture, only when
    the fixture has independent two-sided real xG.  The no-Unders variant is
    the shipping-safe slip.  Neither layer pads and neither uses a top-N rule.

UCL
    UCL has a deep 1X2 market and understat venue xG, so it uses the prior
    ``ucl_1020.py`` treatment: calibrate lambdas from the de-vigged 1X2, blend
    50/50 with real xG where both sides exist, then price the same goals
    markets.  A direct H2H that contradicts an Under vetoes it.

This module is pure/synchronous apart from the CLI file I/O.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

try:  # package import
    from .xg_source import is_proxy_xg_side, is_real_xg_side
except ImportError:  # standalone use
    from xg_source import is_proxy_xg_side, is_real_xg_side  # type: ignore[no-redef]

METHOD_VERSION = "2026-10-21.1"
MODEL_NAME = "evidence-only-raw-stats"

DEFAULT_BUFFER_MIN = 90
MAX_BOARD = 39
MAX_PER_LEAGUE = 10
MIN_P = 0.50
MIN_PRICE = 1.05

#: The prior model only trusted these two providers when a sample size was
#: present.  A real row without ``n`` is still an independent evidence flag
#: (the sidecar's fotmob/understat blocks omit ``n``), but it cannot be given a
#: weight in the lambda blend.  That is stated in the output, not hidden.
MODEL_XG_SRC = ("understat", "fotmob")
REAL_XG_SRC = ("understat", "fotmob", "sofa", "opta", "statsbomb", "google_ai")

WEIGHTS = {"season": 1.0, "venue": 1.25, "goals": 0.6, "recent": 1.1, "xg": 1.35}
RHO = -0.10
GRID_N = 11
SHRINK_K = 3.0
HOME_FACTOR = 1.08
AWAY_FACTOR = 0.95

MATCH_NOISE = 0.45
TEAM_NOISE = 0.22

#: Strict evidence portfolio: a low-variance primary market per fixture.
#: This is a risk screen, not the value-board rank.  EV ranks inside a tier.
STRICT_PRIORITY = {
    "home_o05": 1,
    "away_o05": 1,
    "under35": 2,
    "under45": 2,
    "btts": 3,
    "home_o15": 4,
    "away_o15": 4,
    "over15": 5,
    "over25": 5,
    "over35": 5,
    "bhu15_no": 6,
    "home_or_o25": 7,
    "away_or_o25": 7,
}
UCL_STRICT_PRIORITY = {
    "under35": 1,
    "under45": 1,
    "btts": 2,
    "home_o05": 3,
    "away_o05": 3,
    "home_o15": 4,
    "away_o15": 4,
    "over15": 5,
    "over25": 5,
    "over35": 5,
    "bhu15_no": 6,
    "home_or_o25": 7,
    "away_or_o25": 7,
}

TEAM_TO_SCORE_KINDS = frozenset(("home_o05", "away_o05", "home_o15", "away_o15"))
UNDER_KINDS = frozenset(("under35", "under45"))

#: Under 4.5 is allowed by owner override, but only as a low-scoring value
#: pick with strong stats evidence.  It is not a blanket "high line" leg:
#: a goal-rich league label is a candidate flag, never an automatic veto, and
#: a goal projection above the cap is a hard no.  Under 3.5 is separate: the
#: 2026-10-20 reference shipped Stuttgart Under 3.5 on a goal-rich UCL
#: fixture because it cleared the 0.30-goal noise floor.

#: The ported scripts asked ``votes`` for a ``last5`` family while ``feat``
#: emits ``recent_*``, so no last-5 vote ever fired and every reference leg
#: shipped "2/2" raw support.  Turning it on would re-baseline every support
#: string on the card, so the switch is explicit and off; recent form still
#: enters lambda through ``WEIGHTS["recent"] = 1.10``.  Pinned by
#: ``test_recent_form_is_not_counted_as_a_separate_vote``.
RECENT_FORM_COUNTS_AS_EVIDENCE = False


#: The prior corrected card's slip.  Kept here so the integration test pins
#: the exact reference instead of a drifting "about nine legs" assertion.
REFERENCE_2026_10_20_EVIDENCE = (
    ("Gillingham FC", "Port Vale", "Home Over 0.5"),
    ("Rotherham United", "Newport County", "Away Over 0.5"),
    ("Cheltenham Town", "Fleetwood Town", "Home Over 0.5"),
    ("York City FC", "Accrington Stanley", "Away Over 0.5"),
    ("Chesterfield FC", "Colchester United", "Away Over 0.5"),
    ("Rochdale AFC", "Grimsby Town", "Home Over 0.5"),
    ("Stuttgart", "Atletico Madrid", "Under 3.5"),
    ("Liverpool", "Villarreal", "BTTS Yes"),
    ("Luton", "Barnsley FC", "BTTS Yes"),
)

DEFAULT_PARAMS: dict[str, Any] = {
    "bufferMin": DEFAULT_BUFFER_MIN,
    "maxBoard": MAX_BOARD,
    "maxPerLeague": MAX_PER_LEAGUE,
    "minP": MIN_P,
    "minPrice": MIN_PRICE,
    "minEdge": 0.0,
    "minEv": 0.0,
    "matchNoise": MATCH_NOISE,
    "teamNoise": TEAM_NOISE,
    # There is NO asymmetric price floor on team Over 0.5 (the old board
    # applied 1.25 to team Over 0.5 / Over 1.5 only).  Price >= 1.00 admits
    # every bookable price.  The strict slip still asks a team Over 0.5 to
    # pay for its variance with at least 2% EV; that is a return test, not a
    # price floor, and it is visible/tunable here.
    "teamO05MinPrice": 1.0,
    "teamO05MinEv": 0.02,
    # Contract D15: a non-senior competition (women / youth / reserve /
    # academy) is labelled and excluded from booking.  It stays in the
    # analysis, so a reader sees the price instead of a silent gap.
    "strictSeniorOnly": True,
    "excludeNonSeniorFromBooking": True,
    "requireIndependentEvidence": True,
    "minIndependentFamilies": 2,
    # Owner override (2026-10-21): Under 4.5 can ship, but only for a
    # low-scoring match/league/cup-final context with independent two-sided
    # xG.  A projection above ``under45MaxExpectedGoals`` is a hard no even
    # when the league is labelled low-scoring.  Al Nassr (expected 2.52,
    # one-sided proxy xG) fails both the context and the xG test; Stuttgart
    # Under 4.5 (expected 3.14) fails the cap, while Stuttgart Under 3.5
    # remains the reference leg.
    "under45Ships": True,
    "under45RequiresIndependentXg": True,
    "under45MaxExpectedGoals": 3.0,
    "under45LowScoringTotal": 2.5,
    "under45LowLeagueTotal": 2.6,
    "under45AllowCup": True,
    "maxAnalysisRows": 500,
}


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def finite_number(value: Any) -> float | None:
    """Finite number or None.  A quoted number is not an observation."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def num(value: Any) -> float | None:
    """Finite float or None for odds/stat fields (SportyBet quotes prices)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def g(obj: Any, *path: str) -> Any:
    cur = obj
    for key in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def _iso(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def load_events(path: str | Path) -> list[dict[str, Any]]:
    """Load a SportyBet sidecar/archive (plain JSON or gzip)."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    if p.suffix.lower() == ".gz":
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            doc = json.load(fh)
    else:
        with p.open(encoding="utf-8") as fh:
            doc = json.load(fh)
    if isinstance(doc, list):
        events = doc
    elif isinstance(doc, dict):
        events = doc.get("events") or doc.get("fixtures") or []
    else:
        events = []
    return [e for e in events if isinstance(e, dict)]


def is_under_kind(kind: str | None) -> bool:
    """True only for a real Under goals leg.  BHU 1.5-No is NOT an Under."""
    return str(kind or "") in UNDER_KINDS


def risk_priority(kind: str | None, *, ucl: bool = False) -> int:
    table = UCL_STRICT_PRIORITY if ucl else STRICT_PRIORITY
    return int(table.get(str(kind or ""), 99))


# --------------------------------------------------------------------------- #
# market catalogue
# --------------------------------------------------------------------------- #
#: The corrected board's goals-only universe.  The lambda split cannot price
#: 1X2 / AH / DC honestly; totals and team totals are robust to a bad split.
SPEC: dict[str, tuple[str, str | None, str]] = {
    "Under 3.5": ("Over/Under", "total=3.5", "Under 3.5"),
    "Under 4.5": ("Over/Under", "total=4.5", "Under 4.5"),
    "Over 1.5": ("Over/Under", "total=1.5", "Over 1.5"),
    "Over 2.5": ("Over/Under", "total=2.5", "Over 2.5"),
    "Over 3.5": ("Over/Under", "total=3.5", "Over 3.5"),
    "Home Over 0.5": ("Home O/U", "total=0.5", "Over 0.5"),
    "Home Over 1.5": ("Home O/U", "total=1.5", "Over 1.5"),
    "Away Over 0.5": ("Away O/U", "total=0.5", "Over 0.5"),
    "Away Over 1.5": ("Away O/U", "total=1.5", "Over 1.5"),
    "BTTS Yes": ("GG/NG", None, "Yes"),
    "Both Halves Under 1.5 - No": ("Both Halves Under X.5", "total=1.5", "No"),
    "Home or Over 2.5": ("Home Team Or Over X.5", "total=2.5", "Yes"),
    "Away or Over 2.5": ("Away Team Or Over X.5", "total=2.5", "Yes"),
}

LABEL = {
    "over15": "Over 1.5",
    "over25": "Over 2.5",
    "over35": "Over 3.5",
    "under35": "Under 3.5",
    "under45": "Under 4.5",
    "home_o05": "Home Over 0.5",
    "home_o15": "Home Over 1.5",
    "away_o05": "Away Over 0.5",
    "away_o15": "Away Over 1.5",
    "btts": "BTTS Yes",
    "bhu15_no": "Both Halves Under 1.5 - No",
    "home_or_o25": "Home or Over 2.5",
    "away_or_o25": "Away or Over 2.5",
}

KINDS = tuple(LABEL.keys())

MATCH_TOT = {
    "over15": 1.5,
    "over25": 2.5,
    "over35": 3.5,
    "under35": 3.5,
    "under45": 4.5,
}
TEAM_TOT = {
    "home_o05": ("h", 1),
    "away_o05": ("a", 1),
    "home_o15": ("h", 2),
    "away_o15": ("a", 2),
}


def _all(event: dict[str, Any], name: str, spec: str | None = None) -> dict | None:
    for market in (event.get("odds") or {}).get("allMarkets") or []:
        if (market.get("name") or "") != name:
            continue
        if spec is not None and (market.get("specifier") or "") != spec:
            continue
        return market
    return None


def _two(market: dict | None, desc_a: str, desc_b: str) -> tuple[float | None, float | None]:
    if not market:
        return None, None
    a = b = None
    for outcome in market.get("outcomes") or []:
        desc = outcome.get("desc") or ""
        if desc.startswith(desc_a):
            a = num(outcome.get("odds"))
        elif desc.startswith(desc_b):
            b = num(outcome.get("odds"))
    return a, b


def _from_all(event: dict[str, Any], kind: str) -> tuple[float | None, float | None, float | None]:
    if kind == "home_or_o25":
        m = _all(event, "Home Team Or Over X.5", "total=2.5")
        a, b = _two(m, "Yes", "No")
        return a, a, b
    if kind == "away_or_o25":
        m = _all(event, "Away Team Or Over X.5", "total=2.5")
        a, b = _two(m, "Yes", "No")
        return a, a, b
    if kind == "bhu15_no":
        m = _all(event, "Both Halves Under X.5", "total=1.5")
        a, b = _two(m, "Yes", "No")
        return b, b, a  # the bet is No
    if kind == "home_o15":
        m = _all(event, "Home O/U", "total=1.5")
        a, b = _two(m, "Over", "Under")
        return a, a, b
    if kind == "away_o15":
        m = _all(event, "Away O/U", "total=1.5")
        a, b = _two(m, "Over", "Under")
        return a, a, b
    return None, None, None


def market_fair(event: dict[str, Any], kind: str) -> tuple[float | None, float | None, float | None]:
    """Return ``(offered_price, offered_odds, opposite_odds)``."""
    odds = event.get("odds") or {}
    if kind == "over15":
        v = odds.get("ou15") or {}
        return num(v.get("over")), num(v.get("over")), num(v.get("under"))
    if kind == "over25":
        v = odds.get("ou25") or {}
        return num(v.get("over")), num(v.get("over")), num(v.get("under"))
    if kind == "over35":
        v = odds.get("ou35") or {}
        return num(v.get("over")), num(v.get("over")), num(v.get("under"))
    if kind == "under35":
        v = odds.get("ou35") or {}
        return num(v.get("under")), num(v.get("under")), num(v.get("over"))
    if kind == "under45":
        m = _all(event, "Over/Under", "total=4.5")
        a, b = _two(m, "Over", "Under")
        return b, b, a
    if kind == "home_o05":
        v = odds.get("tt_home_05") or {}
        return num(v.get("over")), num(v.get("over")), num(v.get("under"))
    if kind == "away_o05":
        v = odds.get("tt_away_05") or {}
        return num(v.get("over")), num(v.get("over")), num(v.get("under"))
    if kind == "btts":
        v = odds.get("btts") or {}
        return num(v.get("yes")), num(v.get("yes")), num(v.get("no"))
    return _from_all(event, kind)


def devig(price: float | None, other: float | None) -> float | None:
    """Power de-vig (not proportional): removes favourite-longshot bias."""
    if not price or not other or price <= 1 or other <= 1:
        return None
    p1, p2 = 1 / price, 1 / other
    if p1 + p2 <= 1.0:
        return p1
    lo, hi = 1.0, 2.5
    for _ in range(60):
        mid = (lo + hi) / 2
        if p1 ** mid + p2 ** mid > 1.0:
            lo = mid
        else:
            hi = mid
    return p1 ** ((lo + hi) / 2)


def _pois(k: int, mu: float) -> float:
    return math.exp(-mu) * mu ** k / math.factorial(k)


def grid(lh: float, la: float, rho: float = RHO, n: int = GRID_N) -> list[list[float]]:
    ph = [_pois(i, lh) for i in range(n)]
    pa = [_pois(j, la) for j in range(n)]
    out = [[0.0] * n for _ in range(n)]
    total = 0.0
    for i in range(n):
        for j in range(n):
            p = ph[i] * pa[j]
            if i == 0 and j == 0:
                p *= 1 - lh * la * rho
            elif i == 0 and j == 1:
                p *= 1 + lh * rho
            elif i == 1 and j == 0:
                p *= 1 + la * rho
            elif i == 1 and j == 1:
                p *= 1 - rho
            out[i][j] = p
            total += p
    return [[v / total for v in row] for row in out]


def market_prob(kind: str, lh: float, la: float, pgrid: list[list[float]]) -> float | None:
    n = len(pgrid)
    ph = [sum(pgrid[i][j] for j in range(n)) for i in range(n)]
    pa = [sum(pgrid[i][j] for i in range(n)) for j in range(n)]

    def tot_ge(k: int) -> float:
        return sum(pgrid[i][j] for i in range(n) for j in range(n) if i + j >= k)

    if kind == "over15":
        return tot_ge(2)
    if kind == "over25":
        return tot_ge(3)
    if kind == "over35":
        return tot_ge(4)
    if kind == "under35":
        return 1 - tot_ge(4)
    if kind == "under45":
        return 1 - tot_ge(5)
    if kind == "home_o05":
        return 1 - ph[0]
    if kind == "home_o15":
        return 1 - ph[0] - ph[1]
    if kind == "away_o05":
        return 1 - pa[0]
    if kind == "away_o15":
        return 1 - pa[0] - pa[1]
    if kind == "btts":
        return sum(pgrid[i][j] for i in range(1, n) for j in range(1, n))
    if kind == "home_or_o25":
        return sum(
            pgrid[i][j]
            for i in range(n)
            for j in range(n)
            if not (i <= j and i + j <= 2)
        )
    if kind == "away_or_o25":
        return sum(
            pgrid[i][j]
            for i in range(n)
            for j in range(n)
            if not (j <= i and i + j <= 2)
        )
    if kind == "bhu15_no":
        lh2, la2 = lh / 2, la / 2
        p_le1 = sum(_pois(i, lh2) for i in range(2)) * sum(_pois(j, la2) for j in range(2))
        return 1 - p_le1 ** 2
    return None


def _p_le(lam: float, n: int) -> float:
    return sum(math.exp(-lam) * lam ** k / math.factorial(k) for k in range(n + 1))


def _solve_total(target: float, n: int) -> float:
    lo, hi = 0.2, 7.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _p_le(mid, n) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def implied_total(line: float, fair_under: float) -> float:
    lo, hi = 0.05, 9.0
    for _ in range(70):
        mid = (lo + hi) / 2
        if _p_le(mid, int(math.floor(line))) > fair_under:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def implied_team(k: int, fair: float) -> float:
    lo, hi = 0.02, 6.0
    for _ in range(70):
        mid = (lo + hi) / 2
        p = 1 - sum(math.exp(-mid) * mid ** i / math.factorial(i) for i in range(k))
        if p < fair:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def gap_of(row: dict[str, Any], lh: float, la: float) -> tuple[float | None, float | None]:
    """Model-vs-market gap in GOALS, with the one-standard-error floor."""
    kind = row.get("kind")
    fair = row.get("fair")
    if fair is None:
        return None, None
    if kind in MATCH_TOT:
        line = MATCH_TOT[kind]
        fair_under = fair if str(kind).startswith("under") else 1 - fair
        return abs(implied_total(line, fair_under) - (lh + la)), MATCH_NOISE
    if kind in TEAM_TOT:
        side, k = TEAM_TOT[kind]
        lam = lh if side == "h" else la
        return abs(implied_team(k, fair) - lam), TEAM_NOISE
    return None, None


# --------------------------------------------------------------------------- #
# model
# --------------------------------------------------------------------------- #
def xg_quality(event: dict[str, Any]) -> dict[str, Any]:
    """Classify the event's xG block without ever calling a proxy independent.

    ``independent`` means both sides have a real, non-mirrored xG pair.  That
    is the evidence-only gate.  ``modelUsed`` additionally requires a sample
    size on both sides; the current fotmob/understat blocks omit ``n``, so
    they are evidence flags but not lambda inputs.  That limitation is
    reported, never papered over.
    """

    def side(x: Any) -> dict[str, Any] | None:
        if not isinstance(x, dict):
            return None
        if is_proxy_xg_side(x):
            return None
        if not is_real_xg_side(x):
            return None
        xgf = finite_number(x.get("xgf"))
        xga = finite_number(x.get("xga"))
        if xgf is None or xga is None:
            return None
        src = str(x.get("src") or "").lower()
        return {
            "xgf": xgf,
            "xga": xga,
            "n": int(x.get("n") or 0),
            "src": src,
        }

    block = event.get("xg") or {}
    home = side(block.get("home"))
    away = side(block.get("away"))
    mirrored = bool(
        home
        and away
        and abs(home["xgf"] - away["xga"]) < 1e-9
        and abs(home["xga"] - away["xgf"]) < 1e-9
    )
    both = bool(home and away and not mirrored)
    model_used = bool(
        both
        and home["n"] >= 3
        and away["n"] >= 3
        and home["src"] in MODEL_XG_SRC
        and away["src"] in MODEL_XG_SRC
    )
    if mirrored:
        reason = "mirrored"
    elif not (home and away):
        reason = "one_sided_or_proxy"
    elif home["src"] not in REAL_XG_SRC or away["src"] not in REAL_XG_SRC:
        reason = "unknown_source"
    else:
        reason = "ok"
    return {
        "home": home,
        "away": away,
        "both": both,
        "independent": both and reason == "ok",
        "mirrored": mirrored,
        "modelUsed": model_used,
        "reason": reason,
        "sources": sorted({x["src"] for x in (home, away) if x and x["src"]}),
        "modelNote": (
            "real two-sided xG used in lambda"
            if model_used
            else (
                "real two-sided xG present but no sample size (n); "
                "used as independent evidence only, not in lambda"
                if both and not model_used
                else "not independent xG evidence"
            )
        ),
    }


def h2h_stats(event: dict[str, Any]) -> dict[str, Any]:
    h = g(event, "stats", "h2h") or {}
    matches = h.get("matches") or []
    totals: list[int] = []
    btts: list[int] = []
    for m in matches:
        hg, ag = m.get("home_goals"), m.get("away_goals")
        if isinstance(hg, int) and isinstance(ag, int):
            totals.append(hg + ag)
            btts.append(1 if hg > 0 and ag > 0 else 0)
    return {
        "n": len(totals),
        "avg_total": sum(totals) / len(totals) if totals else None,
        "btts_rate": sum(btts) / len(btts) if btts else None,
        "over35_rate": (
            sum(1 for t in totals if t > 3.5) / len(totals) if totals else None
        ),
    }


def empirical_ou(event: dict[str, Any], line: str) -> tuple[float | None, int]:
    vals: list[float] = []
    ns: list[int] = []
    for side in ("home", "away"):
        ou = g(event, "stats", "overunder", side) or {}
        tot = ou.get("total") or {}
        p = tot.get("over%s_pct" % line)
        n = int(tot.get("played") or ou.get("matches") or 0)
        if p is not None and n >= 3:
            vals.append(float(p) * n)
            ns.append(n)
    if not vals:
        return None, 0
    return sum(vals) / sum(ns), sum(ns)


def empirical_team_score(event: dict[str, Any], side: str) -> tuple[float | None, int, float | None]:
    sc = g(event, "stats", "scoringConceding", side) or {}
    tot = sc.get("total") or {}
    if tot.get("matches") and tot.get("scored_avg") is not None:
        return (
            float(tot["scored_avg"]),
            int(tot["matches"]),
            num(tot.get("failed_to_score_rate")),
        )
    return None, 0, None


class EvidenceModel:
    """Raw-stat model for one card.  One instance owns the league caches."""

    def __init__(
        self,
        events: Sequence[dict[str, Any]],
        *,
        now: datetime | None = None,
        buffer_min: int = DEFAULT_BUFFER_MIN,
        include_started: bool = False,
    ) -> None:
        self.events = [e for e in events if isinstance(e, dict)]
        self.now = now or datetime.now(timezone.utc)
        if self.now.tzinfo is None:
            self.now = self.now.replace(tzinfo=timezone.utc)
        self.buffer_min = 0 if include_started else int(buffer_min)
        self._lm_cache: dict[str, float] = {}
        self.goal_rich_ids = _load_goal_rich_ids()

    # -- league means ----------------------------------------------------- #
    def league_mean(self, league: str | None) -> float:
        key = str(league or "")
        if key in self._lm_cache:
            return self._lm_cache[key]
        rates: list[float] = []
        for event in self.events:
            if event.get("league") != league:
                continue
            for side in ("home", "away"):
                st = g(event, "stats", "standings", side) or {}
                played = num(st.get("played")) or 0
                gf = num(st.get("gf"))
                if played >= 3 and gf is not None:
                    rates.append(gf / played)
        value = sum(rates) / len(rates) if len(rates) >= 6 else 1.35
        self._lm_cache[key] = value
        return value

    # -- features --------------------------------------------------------- #
    def feat(self, event: dict[str, Any], side: str) -> dict[str, tuple[float, int]]:
        out: dict[str, tuple[float, int]] = {}
        st = g(event, "stats", "standings", side) or {}
        played = num(st.get("played")) or 0
        if played >= 2 and st.get("gf") is not None and st.get("ga") is not None:
            out["season_att"] = (float(st["gf"]) / played, int(played))
            out["season_def"] = (float(st["ga"]) / played, int(played))

        venue = g(st, "venue", side) or {}
        vplayed = num(venue.get("played")) or 0
        if vplayed >= 2 and venue.get("gf") is not None:
            out["venue_att"] = (float(venue["gf"]) / vplayed, int(vplayed))
            out["venue_def"] = (float(venue["ga"]) / vplayed, int(vplayed))

        goals = g(event, "stats", "goals", side) or {}
        if goals.get("n") and goals.get("avg_scored") is not None:
            out["goals_att"] = (float(goals["avg_scored"]), int(goals["n"]))
            out["goals_def"] = (float(goals["avg_conceded"]), int(goals["n"]))

        recent = g(event, "stats", "recentGoals", side) or {}
        if recent.get("n") and recent.get("scored_avg") is not None:
            out["recent_att"] = (float(recent["scored_avg"]), int(recent["n"]))
            out["recent_def"] = (float(recent["conceded_avg"]), int(recent["n"]))

        xq = xg_quality(event)
        if xq["both"] and not xq["mirrored"]:
            x = (event.get("xg") or {}).get(side) or {}
            n = int(x.get("n") or 0)
            src = str(x.get("src") or "").lower()
            if src in MODEL_XG_SRC and n >= 3 and x.get("xgf") is not None:
                out["xg_att"] = (float(x["xgf"]), n)
                out["xg_def"] = (float(x["xga"]), n)
        return out

    @staticmethod
    def blend(features: dict[str, tuple[float, int]], key: str) -> tuple[float | None, float]:
        total = 0.0
        den = 0.0
        neff = 0.0
        for fam, weight in WEIGHTS.items():
            value = features.get(fam + "_" + key)
            if not value or value[0] is None:
                continue
            rate, n = value
            cw = weight * (1.0 - math.exp(-n / 4.0))
            if cw <= 0:
                continue
            total += rate * cw
            den += cw
            neff += n * cw
        if den == 0:
            return None, 0.0
        return total / den, neff / den

    @staticmethod
    def shrink(rate: float, n: float, lm: float, k: float = SHRINK_K) -> float:
        a = n / (n + k)
        return lm + (rate - lm) * a

    def team_rates(
        self, event: dict[str, Any], side: str, lm: float
    ) -> tuple[float | None, float | None]:
        features = self.feat(event, side)
        att, na = self.blend(features, "att")
        df, nd = self.blend(features, "def")
        if att is None or df is None:
            return None, None
        return self.shrink(att, na, lm), self.shrink(df, nd, lm)

    # -- prices ----------------------------------------------------------- #
    def market_total(self, event: dict[str, Any]) -> float | None:
        price, pa, pb = market_fair(event, "under35")
        if price and pa and pb:
            fair = devig(pa, pb)
            if fair and 0.03 < fair < 0.97:
                return _solve_total(fair, 3)
        price, pa, pb = market_fair(event, "over25")
        if price and pa and pb:
            fair = devig(pa, pb)
            if fair and 0.03 < fair < 0.97:
                return _solve_total(1 - fair, 2)
        return None

    # -- votes ------------------------------------------------------------ #
    def fam_pair(self, event: dict[str, Any], fam: str, lm: float) -> tuple[float, float] | None:
        vals: list[tuple[float, float]] = []
        for side in ("home", "away"):
            f = self.feat(event, side)
            if fam == "season" and fam + "_att" not in f and "goals_att" in f:
                f = dict(f)
                f["season_att"], f["season_def"] = f["goals_att"], f["goals_def"]
            if fam + "_att" not in f or fam + "_def" not in f:
                return None
            vals.append((f[fam + "_att"][0], f[fam + "_def"][0]))
        (ah, dh), (aa, da) = vals
        lh = max(0.3, min(3.6, ah * da / lm * HOME_FACTOR))
        la = max(0.3, min(3.6, aa * dh / lm * AWAY_FACTOR))
        return lh, la

    def votes(
        self,
        event: dict[str, Any],
        kind: str,
        lh: float,
        la: float,
        pgrid: list[list[float]],
        lm: float,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []

        def add(name: str, p: float, family: str, source: str) -> None:
            out.append(
                {
                    "name": name,
                    "p": p,
                    "support": p >= 0.60,
                    "oppose": p <= 0.45,
                    "family": family,
                    "source": source,
                }
            )

        def pf(fh: float, fa: float) -> float | None:
            return market_prob(kind, fh, fa, grid(fh, fa))

        totals = ("over15", "over25", "over35", "under35", "under45")
        team = (
            "home_o05",
            "home_o15",
            "home_or_o25",
            "away_o05",
            "away_o15",
            "away_or_o25",
        )

        # ``venue`` and ``recent`` are columns in ``feat`` but they are NOT
        # separate evidence families: venue is the same team sample sliced by
        # ground, and the reference card never counted a last-5 vote (see
        # ``RECENT_FORM_COUNTS_AS_EVIDENCE``).  season / sc / emp / halves all
        # collapse into ``team_sample`` inside ``support_summary``, so four
        # views of one team sample can never look like four independent votes.
        fams = ["season", "xg"]
        if RECENT_FORM_COUNTS_AS_EVIDENCE:
            fams.insert(1, "recent")
        for fam in fams:
            pair = self.fam_pair(event, fam, lm)
            if pair:
                p = pf(*pair)
                if p is not None:
                    family = "xg" if fam == "xg" else "team_sample"
                    add(fam, p, family, "xg" if fam == "xg" else fam)

        if kind in totals + ("bhu15_no",):
            h = h2h_stats(event)
            if h["n"] >= 3 and h["avg_total"] is not None:
                eg = max(0.6, h["avg_total"])
                p = pf(eg / 2 * HOME_FACTOR, eg / 2 * AWAY_FACTOR)
                if p is not None:
                    add("h2h", p, "h2h", "h2h")
            line = {
                "over15": "15",
                "over25": "25",
                "over35": "35",
                "under35": "35",
                "under45": "45",
                "bhu15_no": "15",
            }[kind]
            eo, n = empirical_ou(event, line)
            if eo is not None and n >= 12:
                eo = 0.5 + (eo - 0.5) * n / (n + 10)
                p = (1 - (1 - eo) ** 2) if kind == "bhu15_no" else (
                    eo if kind.startswith("over") else 1 - eo
                )
                add("emp" if kind != "bhu15_no" else "emp15", p, "team_sample", "overunder")
            if kind == "bhu15_no":
                halves: list[float] = []
                for side in ("home", "away"):
                    tot = (g(event, "stats", "overunder", side) or {}).get("total") or {}
                    for key in ("ht_over15_pct", "sh_over15_pct"):
                        if tot.get(key) is not None:
                            halves.append(float(tot[key]))
                if len(halves) >= 2:
                    avg = sum(halves) / len(halves)
                    add("halves", 1 - (1 - avg) ** 2, "team_sample", "overunder")

        if kind in team:
            side = "home" if kind.startswith("home") else "away"
            avg, n, _fts = empirical_team_score(event, side)
            if avg is not None and n >= 10:
                avg = lm + (avg - lm) * n / (n + 8)
                p = 1 - math.exp(-avg)
                if kind.endswith("15") or kind in ("home_or_o25", "away_or_o25"):
                    p = 1 - math.exp(-avg) * (1 + avg)
                add("sc", p, "team_sample", "scoringConceding")

        if kind == "btts":
            h = h2h_stats(event)
            if h["n"] >= 3 and h["btts_rate"] is not None:
                add("h2h", h["btts_rate"], "h2h", "h2h")
            rates: list[float] = []
            for side in ("home", "away"):
                tot = g(event, "stats", "scoringConceding", side, "total") or {}
                if tot.get("btts_rate") is not None and (tot.get("matches") or 0) >= 10:
                    n = int(tot["matches"])
                    rates.append(0.5 + (float(tot["btts_rate"]) - 0.5) * n / (n + 10))
            if rates:
                add("btts_rate", sum(rates) / len(rates), "team_sample", "scoringConceding")

        return out

    @staticmethod
    def support_summary(votes: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Dedupe votes to independent families.  Duplicate views are not votes."""
        families: dict[str, dict[str, bool]] = {}
        for vote in votes:
            fam = str(vote.get("family") or vote.get("name") or "unknown")
            slot = families.setdefault(fam, {"support": False, "oppose": False})
            slot["support"] = slot["support"] or bool(vote.get("support"))
            slot["oppose"] = slot["oppose"] or bool(vote.get("oppose"))
        oppose = {f for f, v in families.items() if v["oppose"]}
        support = {f for f, v in families.items() if v["support"] and f not in oppose}
        n_fam = len(families)
        raw_green = sum(1 for v in votes if v.get("support"))
        raw_red = sum(1 for v in votes if v.get("oppose"))
        return {
            "n_fam": n_fam,
            "green_fams": sorted(support),
            "red_fams": sorted(oppose),
            "green": len(support),
            "red": len(oppose),
            "support": f"{len(support)}/{n_fam}" if n_fam else "0/0",
            "raw_green": raw_green,
            "raw_red": raw_red,
            "raw_n_fam": len(votes),
            "raw_support": f"{raw_green}/{len(votes)}" if votes else "0/0",
            "duplicate_support": raw_green > len(support),
        }

    # -- fixture evaluation ---------------------------------------------- #
    def _make_row(
        self,
        *,
        event: dict[str, Any],
        kind: str,
        p: float,
        price: float,
        fair: float,
        src: str,
        lh: float,
        la: float,
        xq: dict[str, Any],
        votes: Sequence[dict[str, Any]] | None = None,
        model: str = "raw",
        red_fams: Iterable[str] = (),
        green_fams: Iterable[str] = (),
    ) -> dict[str, Any]:
        summary = self.support_summary(votes or [])
        red = sorted(set(summary["red_fams"]) | set(red_fams))
        green = sorted(set(summary["green_fams"]) | set(green_fams))
        n_fam = max(summary["n_fam"], len(set(red) | set(green)), 1)
        label = LABEL[kind]
        book_name, spec, desc = SPEC[label]
        row: dict[str, Any] = {
            "kind": kind,
            "label": label,
            "market": label,
            "side": label,
            "p": float(p),
            "modelProb": float(p),
            "price": float(price),
            "odds": float(price),
            "fair": float(fair),
            "edge": float(p - fair),
            "ev": float(p * price - 1.0),
            "src": src,
            "model": model,
            "lam": [round(lh, 2), round(la, 2)],
            "lambda": [float(lh), float(la)],
            "bookAs": {
                "market_name": book_name,
                "specifier": spec or "",
                "selection_desc": desc,
                "odds": float(price),
            },
            "votes": list(votes or []),
            "n_fam": n_fam,
            "green": len(green),
            "red": len(red),
            "green_fams": green,
            "red_fams": red,
            "support": f"{len(green)}/{n_fam}",
            "raw_support": summary["raw_support"],
            "raw_green": summary["raw_green"],
            "raw_red": summary["raw_red"],
            "duplicate_support": summary["duplicate_support"],
            "xg": xq,
        }
        gap, floor = gap_of(row, row["lam"][0], row["lam"][1])
        row["gap"] = gap
        row["noiseFloor"] = floor
        row["clearsNoise"] = gap is None or (floor is not None and gap >= floor)
        return row

    def eval_fixture(self, event: dict[str, Any]) -> dict[str, Any] | None:
        lm = self.league_mean(event.get("league"))
        lh_att, lh_def = self.team_rates(event, "home", lm)
        la_att, la_def = self.team_rates(event, "away", lm)
        if None in (lh_att, lh_def, la_att, la_def):
            return None
        assert lh_att is not None and lh_def is not None
        assert la_att is not None and la_def is not None
        lh = max(0.35, min(3.4, lh_att * la_def / lm * HOME_FACTOR))
        la = max(0.35, min(3.4, la_att * lh_def / lm * AWAY_FACTOR))

        market_total = self.market_total(event)
        raw_total = lh + la
        if market_total and abs(raw_total - market_total) > 0.85:
            k = (0.5 * raw_total + 0.5 * market_total) / raw_total
            lh *= k
            la *= k
            raw_total = lh + la
        if raw_total > 4.4:
            lh *= 4.4 / raw_total
            la *= 4.4 / raw_total
        elif raw_total < 1.0:
            lh *= 1.0 / raw_total
            la *= 1.0 / raw_total

        pgrid = grid(lh, la)
        xq = xg_quality(event)
        rows: list[dict[str, Any]] = []
        for kind in KINDS:
            p_model = market_prob(kind, lh, la, pgrid)
            price, pa, pb = market_fair(event, kind)
            if p_model is None or not price or not pa or not pb:
                continue
            fair = devig(pa, pb)
            if fair is None:
                continue
            src = "grid"
            if kind in ("over15", "over25", "over35", "under35", "under45"):
                line = {
                    "over15": "15",
                    "over25": "25",
                    "over35": "35",
                    "under35": "35",
                    "under45": "45",
                }[kind]
                eo, n = empirical_ou(event, line)
                if eo is not None and n >= 12:
                    eo = 0.5 + (eo - 0.5) * n / (n + 10)
                    ep = eo if kind.startswith("over") else 1 - eo
                    p_model = 0.75 * p_model + 0.25 * ep
                    src = "grid+emp"
            elif kind in ("home_o05", "home_o15", "away_o05", "away_o15"):
                side = "home" if kind.startswith("home") else "away"
                avg, n, _fts = empirical_team_score(event, side)
                if avg is not None and n >= 12:
                    avg = lm + (avg - lm) * n / (n + 8)
                    ep = 1 - math.exp(-avg)
                    if kind.endswith("15"):
                        ep = 1 - math.exp(-avg) * (1 + avg)
                    p_model = 0.8 * p_model + 0.2 * ep
                    src = "grid+sc"
            votes = self.votes(event, kind, lh, la, pgrid, lm)
            rows.append(
                self._make_row(
                    event=event,
                    kind=kind,
                    p=p_model,
                    price=price,
                    fair=fair,
                    src=src,
                    lh=lh,
                    la=la,
                    xq=xq,
                    votes=votes,
                    model="raw",
                )
            )

        best = max(rows, key=lambda r: (r["ev"], r["edge"]), default=None)
        return {
            "home": event.get("home"),
            "away": event.get("away"),
            "league": event.get("league"),
            "kickoff": event.get("kickoff_utc"),
            "eventId": event.get("eventId"),
            "tournamentId": event.get("tournament_id") or event.get("leagueId"),
            "marketCount": event.get("marketCount"),
            "fkind": kind_of_fixture(event),
            "cupFinal": is_cup_final(event),
            "lm": round(lm, 2),
            "expectedGoals": round(lh + la, 4),
            "xg": xq,
            "rows": rows,
            "best": best,
            "model": "raw",
        }

    # -- UCL market-anchored xG model ------------------------------------- #
    def eval_ucl_fixture(self, event: dict[str, Any]) -> dict[str, Any] | None:
        one = (event.get("odds") or {}).get("1x2") or {}
        try:
            oh, od, oa = float(one["home"]), float(one["draw"]), float(one["away"])
        except (KeyError, TypeError, ValueError):
            return None
        inv = 1 / oh + 1 / od + 1 / oa
        ph, _pd, pa = (1 / oh) / inv, (1 / od) / inv, (1 / oa) / inv
        mlh, mla, _err = fit_market_lambdas(ph, pa)
        xgl, base = ucl_xg_lambdas(event)
        if xgl:
            bx = 0.5 * xgl[0] + 0.5 * mlh
            ba = 0.5 * xgl[1] + 0.5 * mla
        else:
            bx, ba = mlh, mla
        pgrid = ucl_grid(bx, ba)
        probs = ucl_probs(pgrid, bx, ba)
        xq = xg_quality(event)
        h = h2h_stats(event)
        market_total = mlh + mla
        red_under: set[str] = set()
        if (
            h["n"] >= 5
            and (
                (h.get("avg_total") is not None and h["avg_total"] >= market_total + 0.25)
                or (h.get("over35_rate") is not None and h["over35_rate"] >= 0.60)
            )
        ):
            red_under.add("h2h")
        rows: list[dict[str, Any]] = []
        for kind, p in probs.items():
            if kind not in LABEL:
                continue
            price, pa_o, pb_o = market_fair(event, kind)
            if not price or not pa_o or not pb_o:
                continue
            fair = devig(pa_o, pb_o)
            if fair is None:
                continue
            red = red_under if kind in UNDER_KINDS else set()
            green = {"xg"} if xq["independent"] else set()
            row = self._make_row(
                event=event,
                kind=kind,
                p=p,
                price=price,
                fair=fair,
                src="ucl_1x2+xg" if xgl else "ucl_1x2",
                lh=bx,
                la=ba,
                xq=xq,
                votes=[],
                model="ucl",
                red_fams=red,
                green_fams=green,
            )
            row["xgRequired"] = True
            # The UCL model is anchored to the de-vigged 1X2 and blended with
            # venue xG, so its total-goals residual is tighter than the raw
            # lower-league model.  Use 0.30 goals, not 0.45, for UCL totals.
            if row.get("kind") in MATCH_TOT and row.get("gap") is not None:
                row["noiseFloor"] = 0.30
                row["clearsNoise"] = row["gap"] >= 0.30
            row["h2h"] = h
            row["marketLambda"] = [round(mlh, 2), round(mla, 2)]
            row["xgLambda"] = [round(xgl[0], 2), round(xgl[1], 2)] if xgl else None
            rows.append(row)
        best = max(rows, key=lambda r: (r["ev"], r["edge"]), default=None)
        return {
            "home": event.get("home"),
            "away": event.get("away"),
            "league": event.get("league"),
            "kickoff": event.get("kickoff_utc"),
            "eventId": event.get("eventId"),
            "tournamentId": event.get("tournament_id") or event.get("leagueId"),
            "marketCount": event.get("marketCount"),
            "fkind": kind_of_fixture(event),
            "cupFinal": is_cup_final(event),
            "lm": round(base, 2),
            "expectedGoals": round(bx + ba, 4),
            "xg": xq,
            "rows": rows,
            "best": best,
            "model": "ucl",
            "marketLambda": [round(mlh, 2), round(mla, 2)],
            "xgLambda": [round(xgl[0], 2), round(xgl[1], 2)] if xgl else None,
            "h2h": h,
        }

    def analyze(self) -> list[dict[str, Any]]:
        fixtures: list[dict[str, Any]] = []
        for event in self.events:
            kickoff = _iso(event.get("kickoff_utc"))
            if kickoff is None:
                continue
            if kickoff - self.now < timedelta(minutes=self.buffer_min):
                continue
            league = str(event.get("league") or "")
            if league == "UEFA Champions League":
                fixture = self.eval_ucl_fixture(event)
            else:
                fixture = self.eval_fixture(event)
            if fixture is None:
                continue
            fixtures.append(fixture)
        return fixtures


# --------------------------------------------------------------------------- #
# UCL helpers (ported from the corrected 2026-10-20 ucl_1020.py)
# --------------------------------------------------------------------------- #
UCL_RHO = -0.03
UCL_MAXG = 9


def ucl_grid(lh: float, la: float, rho: float = UCL_RHO, n: int = UCL_MAXG) -> list[list[float]]:
    out = [[_pois(i, lh) * _pois(j, la) for j in range(n)] for i in range(n)]
    out[0][0] *= 1 - lh * la * rho
    out[0][1] *= 1 + lh * rho
    out[1][0] *= 1 + la * rho
    out[1][1] *= 1 - rho
    total = sum(sum(row) for row in out)
    return [[v / total for v in row] for row in out]


def ucl_probs(
    pgrid: list[list[float]], lh: float | None = None, la: float | None = None
) -> dict[str, float]:
    n = len(pgrid)

    def t(fn) -> float:  # type: ignore[no-untyped-def]
        return sum(pgrid[i][j] for i in range(n) for j in range(n) if fn(i, j))

    out = {
        "H": t(lambda i, j: i > j),
        "D": t(lambda i, j: i == j),
        "A": t(lambda i, j: i < j),
        "over15": t(lambda i, j: i + j > 1.5),
        "over25": t(lambda i, j: i + j > 2.5),
        "over35": t(lambda i, j: i + j > 3.5),
        "under35": 1 - t(lambda i, j: i + j > 3.5),
        "under45": 1 - t(lambda i, j: i + j > 4.5),
        "btts": t(lambda i, j: i >= 1 and j >= 1),
        "home_o05": t(lambda i, j: i >= 1),
        "home_o15": t(lambda i, j: i >= 2),
        "away_o05": t(lambda i, j: j >= 1),
        "away_o15": t(lambda i, j: j >= 2),
        "home_or_o25": t(lambda i, j: i >= 1 or i + j > 2.5),
        "away_or_o25": t(lambda i, j: j >= 1 or i + j > 2.5),
    }
    if lh is not None and la is not None:
        le1_h = sum(_pois(i, lh / 2) for i in range(2))
        le1_a = sum(_pois(j, la / 2) for j in range(2))
        out["bhu15_no"] = 1 - (le1_h * le1_a) ** 2
    else:
        out["bhu15_no"] = 0.0
    return out


def fit_market_lambdas(ph: float, pa: float) -> tuple[float, float, float]:
    best = (1e9, 1.4, 1.2)
    lh = 0.30
    while lh <= 4.01:
        la = 0.30
        while la <= 4.01:
            p = ucl_probs(ucl_grid(lh, la), lh, la)
            err = (p["H"] - ph) ** 2 + (p["A"] - pa) ** 2
            if err < best[0]:
                best = (err, lh, la)
            la += 0.04
        lh += 0.04
    return best[1], best[2], best[0]


def ucl_xg_lambdas(event: dict[str, Any]) -> tuple[tuple[float, float] | None, float]:
    base = float(g(event, "stats", "league", "goals_ft_avg") or 2.7) / 2
    block = event.get("xg") or {}
    vals: list[tuple[float, float, int] | None] = []
    for side in (block.get("home") or {}, block.get("away") or {}):
        src = str(side.get("src") or "").lower()
        if src == "understat" and side.get("venueXgf") and side.get("venueXga") and side.get("venueN"):
            vals.append((float(side["venueXgf"]), float(side["venueXga"]), int(side["venueN"])))
        elif src == "understat" and side.get("xgf") and side.get("xga"):
            vals.append((float(side["xgf"]), float(side["xga"]), 8))
        else:
            vals.append(None)
    h, a = vals
    if not h or not a:
        return None, base
    raw_h = (h[0] + a[1]) / 2
    raw_a = (a[0] + h[1]) / 2
    n = min(h[2], a[2])
    w = n / (n + 4)
    return (w * raw_h + (1 - w) * base, w * raw_a + (1 - w) * base), base


def kind_of_fixture(event: dict[str, Any]) -> str:
    blob = str(event.get("league") or "").lower()
    if any(w in blob for w in ("women", "womens", "feminine", "fem.")):
        return "women"
    if "reserve" in blob or "reserv" in blob:
        return "reserve"
    if any(w in blob for w in ("u19", "u20", "u21", "u23", "youth", "next gen")):
        return "youth"
    if "cup" in blob or "copa" in blob or "coupe" in blob or "pohar" in blob:
        return "cup"
    return "league"


def is_cup_final(event: dict[str, Any]) -> bool:
    """True only for a final, not a semi/quarter-final.

    The sidecar does not always carry a round, so this is best-effort: it
    checks every human-readable stage field the feed may expose.  A cup final
    is the only cup context that can lift the 2.5 match threshold; an ordinary
    cup match still has to pass the normal low-scoring match/league tests.
    """
    blob = " ".join(
        str(event.get(key) or "")
        for key in ("round", "stage", "name", "league", "tournament")
    ).lower()
    if any(token in blob for token in ("semi-final", "semi final", "quarter-final", "quarter final")):
        return False
    return "final" in blob


_SENIOR_PATTERNS_CACHE: tuple[re.Pattern[str], re.Pattern[str]] | None = None

#: Fallback only when ``contract/method_params.json`` cannot be read.  Kept
#: narrow on purpose -- a false positive retires a real senior league.
_FALLBACK_NON_SENIOR_LEAGUE = (
    r"women|ladies|feminin|femenin|frauen|vrouwen|damallsvenskan"
    r"|u-?1[0-9]|u-?2[0-3]|under[- ]?(1[0-9]|2[0-3])"
    r"|reserve|youth|junior|academy|primavera"
)
_FALLBACK_NON_SENIOR_TEAM = r"(^Jong\s|\s(B|II|2|U-?1[0-9]|U-?2[0-3])$|\sReserves?$|\sYouth$)"


def _load_senior_patterns() -> tuple[re.Pattern[str], re.Pattern[str]]:
    """Contract D15's non-senior league/team regexes (best effort, cached).

    The contract owns these patterns (``senior.non_senior_league_pattern`` and
    ``senior.non_senior_team_pattern``); copying them here would let the two
    definitions drift, which is exactly how a youth fixture ends up booked as a
    senior one.
    """
    here = Path(__file__).resolve()
    league_re, team_re = _FALLBACK_NON_SENIOR_LEAGUE, _FALLBACK_NON_SENIOR_TEAM
    for parent in (here.parents[2], here.parents[1]):
        path = parent / "contract" / "method_params.json"
        if not path.exists():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            break
        league_re = str(g(doc, "senior", "non_senior_league_pattern") or league_re)
        team_re = str(g(doc, "senior", "non_senior_team_pattern") or team_re)
        break
    return (re.compile(league_re, re.IGNORECASE), re.compile(team_re, re.IGNORECASE))


def is_non_senior(
    event: dict[str, Any],
    patterns: tuple[re.Pattern[str], re.Pattern[str]] | None = None,
) -> bool:
    """Contract D15: women / youth / reserve / academy competition or team.

    The competition name is the primary signal.  The club-name pattern catches
    a reserve or academy side that plays inside a senior league (``Jong Ajax``,
    ``Bayern II``); it is anchored to the end of the name, so a club whose name
    merely contains a B (``Bayer Leverkusen``) is untouched.
    """
    league_re, team_re = patterns or _SENIOR_PATTERNS_CACHE or _load_senior_patterns()
    if league_re.search(str(event.get("league") or "")):
        return True
    for side in ("home", "away"):
        name = str(event.get(side) or "")
        if name and team_re.search(name):
            return True
    return False



def _load_goal_rich_ids() -> set[str]:
    """Best-effort read of the method's verified goal-rich tournament IDs."""
    here = Path(__file__).resolve()
    for parent in (here.parents[2], here.parents[1]):
        path = parent / "contract" / "method_params.json"
        if not path.exists():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            leagues = g(doc, "goal_rich", "leagues") or []
            return {str(x.get("tournament_id")) for x in leagues if x.get("tournament_id")}
        except (OSError, ValueError):
            return set()
    return set()


# --------------------------------------------------------------------------- #
# selection
# --------------------------------------------------------------------------- #
def admission(row: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
    """The corrected admission test.  No band, no cap, no dq/tier gate.

    What is deliberately NOT an admission test:

    * the asymmetric 1.25 floor that used to apply only to Over 1.5 / team
      Over 0.5 -- there is no price floor beyond ``minPrice``;
    * any edge ceiling or 3pp..15pp band -- a large edge is not a red flag.

    What is a *bookability* test rather than an evidence test, so the row stays
    visible in the analysis while being kept off a slip:

    * contract D15 -- a non-senior competition is labelled, never booked;
    * Under 4.5's owner-override screens -- independent two-sided xG, a
      low-scoring match/league or cup-final context, and a hard expected-goals
      cap.  ``under45Ships=False`` suppresses the market card-wide.
    """
    p = {**DEFAULT_PARAMS, **(params or {})}
    reasons: list[str] = []
    kind = str(row.get("kind") or "")
    price = num(row.get("price"))
    prob = num(row.get("p"))
    fair = num(row.get("fair"))
    if kind not in LABEL:
        reasons.append("market_not_allowed")
    if prob is None or prob < float(p["minP"]):
        reasons.append("p_below_min")
    if price is None or price < float(p["minPrice"]):
        reasons.append("price_below_min")
    edge = None if (prob is None or fair is None) else prob - fair
    ev = None if (prob is None or price is None) else prob * price - 1.0
    if edge is None or edge <= float(p["minEdge"]):
        reasons.append("non_positive_edge")
    if ev is None or ev <= float(p["minEv"]):
        reasons.append("non_positive_ev")
    gap = row.get("gap")
    floor = row.get("noiseFloor")
    clears = gap is None or (floor is not None and float(gap) >= float(floor))
    if not clears:
        reasons.append("inside_model_noise")
    red = set(row.get("red_fams") or [])
    if red:
        reasons.append("opposing_evidence")
    no_xg = bool(row.get("xgRequired")) and not (row.get("xg") or {}).get("independent")
    if no_xg:
        reasons.append("no_independent_xg")
    has_xg = bool((row.get("xg") or {}).get("independent"))
    families = int(row.get("n_fam") or 0)
    independent_evidence = has_xg or families >= int(p["minIndependentFamilies"])
    if p.get("requireIndependentEvidence", True) and not independent_evidence:
        reasons.append("insufficient_independent_evidence")

    # -- bookability-only screens (they never pretend to be evidence) ------ #
    senior_block = bool(row.get("nonSenior")) and bool(
        p.get("excludeNonSeniorFromBooking", True)
    )
    if senior_block:
        reasons.append("non_senior_excluded")
    under45_off = kind == "under45" and not bool(p.get("under45Ships", True))
    if under45_off:
        reasons.append("under45_not_shipped")
    under45_no_xg = (
        kind == "under45"
        and bool(p.get("under45RequiresIndependentXg", True))
        and not has_xg
    )
    if under45_no_xg:
        reasons.append("under45_requires_independent_xg")
    under45_context = kind == "under45" and not bool(row.get("under45Context"))
    if under45_context:
        reasons.append("under45_not_low_scoring")

    admitted = not any(
        r
        for r in reasons
        if r
        in {
            "market_not_allowed",
            "p_below_min",
            "price_below_min",
            "non_positive_edge",
            "non_positive_ev",
            "inside_model_noise",
        }
    )
    bookable = (
        admitted
        and not red
        and not senior_block
        and not under45_off
        and not under45_no_xg
        and not under45_context
        and not no_xg
        and (independent_evidence or not p.get("requireIndependentEvidence", True))
    )
    return {
        "admitted": admitted,
        "bookable": bookable,
        "reasons": reasons,
        "edge": edge,
        "ev": ev,
        "clearsNoise": clears,
        "under45Context": row.get("under45Context"),
        "under45RequiresIndependentXg": under45_no_xg,
    }


_GOAL_RICH_CACHE: set[str] | None = None


def _annotate(fixtures: Sequence[dict[str, Any]], params: dict[str, Any]) -> None:
    global _GOAL_RICH_CACHE, _SENIOR_PATTERNS_CACHE
    p = {**DEFAULT_PARAMS, **(params or {})}
    if _GOAL_RICH_CACHE is None:
        _GOAL_RICH_CACHE = _load_goal_rich_ids()
    if _SENIOR_PATTERNS_CACHE is None:
        _SENIOR_PATTERNS_CACHE = _load_senior_patterns()
    for fixture in fixtures:
        # Both labels must exist BEFORE admission runs: they are bookability
        # screens, not decoration.  (They used to be stamped afterwards, so the
        # goal-rich label and the D15 seniority label could not bite.)
        goal_rich = str(fixture.get("tournamentId") or "") in _GOAL_RICH_CACHE
        non_senior = is_non_senior(
            {
                "league": fixture.get("league"),
                "home": fixture.get("home"),
                "away": fixture.get("away"),
            },
            _SENIOR_PATTERNS_CACHE,
        )
        fixture["goalRich"] = goal_rich
        fixture["nonSenior"] = non_senior

        # Under 4.5 owner override (2026-10-21): it is a low-scoring value
        # market, not a high-line automatic.  Require a stats-backed expected
        # total at or below the hard cap, plus either a low-scoring match, a
        # low-scoring league, or a cup-final context.  A goal-rich league is
        # not a veto by itself.
        expected = num(fixture.get("expectedGoals"))
        league_total = 2.0 * float(num(fixture.get("lm")) or 0.0)
        low_match = expected is not None and expected <= float(
            p["under45LowScoringTotal"]
        )
        low_league = league_total > 0.0 and league_total <= float(
            p["under45LowLeagueTotal"]
        )
        cup_context = bool(p.get("under45AllowCup", True)) and (
            bool(fixture.get("cupFinal"))
            or (fixture.get("fkind") == "cup" and low_match)
        )
        under45_context = (
            expected is not None
            and expected <= float(p["under45MaxExpectedGoals"])
            and (low_match or low_league or cup_context)
        )
        fixture["under45Context"] = under45_context
        fixture["cupContext"] = cup_context
        fixture["expectedGoals"] = expected
        for row in fixture.get("rows") or []:
            row["fixture"] = _fixture_ref(fixture)
            row["goalRich"] = goal_rich
            row["nonSenior"] = non_senior
            row["under45Context"] = under45_context
            row["cupContext"] = cup_context
            row["expectedGoals"] = expected
            verdict = admission(row, params)
            row.update(verdict)
        bookable = [r for r in fixture.get("rows") or [] if r.get("bookable")]
        admitted = [r for r in fixture.get("rows") or [] if r.get("admitted")]
        # If the only admitted row is a rejected Under 4.5, show the best
        # admitted alternative instead of making the rejected market look like
        # the fixture's recommendation.  If there is no alternative, the row is
        # still visible in the analysis with its rejection reasons.
        admitted_non_u45 = [r for r in admitted if r.get("kind") != "under45"]
        pool = bookable or admitted_non_u45 or admitted or list(fixture.get("rows") or [])
        best_goals = max(
            pool,
            key=lambda r: (bool(r.get("bookable")), r.get("p", 0), r.get("ev", 0)),
            default=None,
        )
        strict_pick = _strict_candidate(fixture, params)
        if strict_pick:
            kind = strict_pick.get("kind")
            label = strict_pick.get("label")
            best_goals = next(
                (
                    r
                    for r in fixture.get("rows") or []
                    if r.get("kind") == kind and r.get("label") == label
                ),
                best_goals,
            )
            fixture["strictPick"] = strict_pick
        fixture["bestGoalsCandidate"] = best_goals
        fixture["classification"] = (
            "VALUE_BET"
            if bookable
            else ("GOALS_CANDIDATE_NO_VALUE" if admitted or fixture.get("rows") else "NO_GOALS_MARKET")
        )


def _one_per_fixture(
    fixtures: Sequence[dict[str, Any]],
    *,
    bookable_only: bool = True,
    key: str = "ev",
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for fixture in fixtures:
        rows = [r for r in fixture.get("rows") or [] if r.get("admitted")]
        if bookable_only:
            rows = [r for r in rows if r.get("bookable")]
        if not rows:
            continue
        row = max(rows, key=lambda r: (r.get(key, 0), r.get("edge", 0), r.get("p", 0)))
        row = dict(row)
        row["fixture"] = _fixture_ref(fixture)
        out.append(row)
    return out


def _fixture_ref(fixture: dict[str, Any]) -> dict[str, Any]:
    return {
        "eventId": fixture.get("eventId"),
        "home": fixture.get("home"),
        "away": fixture.get("away"),
        "league": fixture.get("league"),
        "kickoff": fixture.get("kickoff"),
        "tournamentId": fixture.get("tournamentId"),
        "fkind": fixture.get("fkind"),
        "goalRich": bool(fixture.get("goalRich")),
        "cupFinal": bool(fixture.get("cupFinal")),
        "expectedGoals": fixture.get("expectedGoals"),
    }


def _cap(
    rows: Sequence[dict[str, Any]],
    *,
    max_board: int,
    max_per_league: int,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for row in rows:
        if len(out) >= max_board:
            break
        fixture = row.get("fixture") or {}
        league = str(fixture.get("league") or "")
        if max_per_league and seen.get(league, 0) >= max_per_league:
            continue
        seen[league] = seen.get(league, 0) + 1
        out.append(row)
    return out


def _strict_candidate(
    fixture: dict[str, Any], params: dict[str, Any]
) -> dict[str, Any] | None:
    if not (fixture.get("xg") or {}).get("independent"):
        return None
    if params.get("strictSeniorOnly", True) and (
        fixture.get("nonSenior")
        or fixture.get("fkind") in {"youth", "reserve", "women"}
    ):
        return None
    rows = [r for r in fixture.get("rows") or [] if r.get("admitted") and r.get("bookable")]
    if fixture.get("model") == "ucl":
        if not (fixture.get("xg") or {}).get("independent"):
            return None
        rows = [r for r in rows if r.get("kind") in LABEL]
        if not rows:
            return None
        # UCL: Under first, then BTTS, then team totals.  Highest edge in tier.
        row = min(
            rows,
            key=lambda r: (
                risk_priority(r.get("kind"), ucl=True),
                -(r.get("edge") or 0),
                -(r.get("ev") or 0),
            ),
        )
    else:
        rows = [r for r in rows if r.get("kind") in LABEL]
        if not rows:
            return None
        # Low-variance primary: a team Over 0.5 must pay for the variance
        # (>= 2% EV, no price floor).  Otherwise the tier order applies; EV
        # ranks inside the tier, never a top-N edge rule.
        def eligible(r: dict[str, Any]) -> bool:
            if r.get("kind") in ("home_o05", "away_o05"):
                return (
                    (r.get("price") or 0) >= float(params.get("teamO05MinPrice", 1.0))
                    and (r.get("ev") or 0) >= float(params.get("teamO05MinEv", 0.02))
                )
            return True

        rows = [r for r in rows if eligible(r)]
        if not rows:
            return None
        row = min(
            rows,
            key=lambda r: (
                risk_priority(r.get("kind"), ucl=False),
                -(r.get("ev") or 0),
                -(r.get("edge") or 0),
            ),
        )
    row = dict(row)
    row["fixture"] = _fixture_ref(fixture)
    return row


def _slip_legs(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    legs: list[dict[str, Any]] = []
    for i, row in enumerate(rows, 1):
        fixture = row.get("fixture") or {}
        legs.append(
            {
                "rank": i,
                "home": fixture.get("home"),
                "away": fixture.get("away"),
                "league": fixture.get("league"),
                "kickoff": fixture.get("kickoff"),
                "eventId": fixture.get("eventId"),
                "market": row.get("label"),
                "side": row.get("side") or row.get("label"),
                "odds": row.get("price"),
                "price": row.get("price"),
                "modelProb": row.get("p"),
                "edge": row.get("edge"),
                "ev": row.get("ev"),
                "fair": row.get("fair"),
                # The admission proof travels with the leg.  Without these a
                # reader cannot tell a leg that cleared the noise floor from
                # one that never had a floor to clear (BTTS etc.), and the
                # "edge" would look like a bare percentage again.
                "gap": row.get("gap"),
                "noiseFloor": row.get("noiseFloor"),
                "clearsNoise": row.get("clearsNoise"),
                "tier": risk_priority(row.get("kind"), ucl=row.get("model") == "ucl"),
                "goalRich": bool((row.get("fixture") or {}).get("goalRich")),
                "nonSenior": bool(row.get("nonSenior")),
                "support": row.get("support"),
                "rawSupport": row.get("raw_support"),
                "independentSupport": row.get("support"),
                "bookAs": row.get("bookAs"),
                "sourceModel": row.get("model"),
                "xg": {
                    "independent": (row.get("xg") or {}).get("independent"),
                    "mirrored": (row.get("xg") or {}).get("mirrored"),
                    "sources": (row.get("xg") or {}).get("sources"),
                    "modelUsed": (row.get("xg") or {}).get("modelUsed"),
                },
            }
        )
    return legs


def _total_odds(legs: Sequence[dict[str, Any]]) -> float:
    out = 1.0
    for leg in legs:
        out *= float(leg.get("odds") or 1.0)
    return out


def correlation_report(legs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Report correlated team-to-score clusters honestly.

    Six League Two team-to-score legs are not six independent bets.  The
    conservative same-league team-to-score correlation used here is
    ``rho = 0.60``, which gives ``6 / (1 + 5*0.60) = 1.5`` independent bets.
    """
    clusters: dict[str, dict[str, Any]] = {}
    for leg in legs:
        kind = _kind_from_label(leg.get("market"))
        if kind not in TEAM_TO_SCORE_KINDS:
            continue
        league = str(leg.get("league") or "")
        cluster = clusters.setdefault(league, {"league": league, "legs": 0, "kind": "team_to_score"})
        cluster["legs"] += 1
    rho = 0.60
    for cluster in clusters.values():
        n = cluster["legs"]
        cluster["rho"] = rho
        cluster["effectiveIndependentBets"] = round(n / (1 + (n - 1) * rho), 3)
        cluster["warning"] = (
            f"{n} team-to-score legs in {cluster['league']} are ~"
            f"{cluster['effectiveIndependentBets']:.1f} independent bets, not {n}."
            if n >= 2
            else None
        )
    effective = sum(c["effectiveIndependentBets"] for c in clusters.values())
    non_cluster = sum(
        1
        for leg in legs
        if _kind_from_label(leg.get("market")) not in TEAM_TO_SCORE_KINDS
    )
    return {
        "clusters": sorted(clusters.values(), key=lambda c: (-c["legs"], c["league"])),
        "teamToScoreLegs": sum(c["legs"] for c in clusters.values()),
        "effectiveTeamToScoreBets": round(effective, 3),
        "nonClusterLegs": non_cluster,
        "effectiveIndependentBets": round(effective + non_cluster, 3),
        "rho": rho,
    }


def _kind_from_label(label: Any) -> str | None:
    wanted = str(label or "")
    for kind, value in LABEL.items():
        if value == wanted:
            return kind
    return None


def select(
    fixtures: Sequence[dict[str, Any]],
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    p = {**DEFAULT_PARAMS, **(params or {})}
    _annotate(fixtures, p)

    all_rows = [r for f in fixtures for r in (f.get("rows") or [])]
    admitted = [r for r in all_rows if r.get("admitted")]
    bookable = [r for r in admitted if r.get("bookable")]
    admitted.sort(key=lambda r: (-(r.get("ev") or 0), -(r.get("edge") or 0)))
    bookable.sort(key=lambda r: (-(r.get("ev") or 0), -(r.get("edge") or 0)))

    # Value board: EV-first, one per fixture, 39 ceiling, no padding.
    value_rows = _one_per_fixture(fixtures, bookable_only=True, key="ev")
    value_rows.sort(key=lambda r: (-(r.get("ev") or 0), -(r.get("edge") or 0)))
    value_board = _cap(
        value_rows,
        max_board=int(p["maxBoard"]),
        max_per_league=int(p["maxPerLeague"]),
    )

    # Evidence-only portfolio: one low-variance primary market per fixture,
    # only with independent two-sided real xG.
    strict_rows: list[dict[str, Any]] = []
    for fixture in fixtures:
        row = _strict_candidate(fixture, p)
        if row is not None:
            strict_rows.append(row)
    strict_rows.sort(key=lambda r: (-(r.get("ev") or 0), -(r.get("edge") or 0)))
    evidence_only = _cap(
        strict_rows,
        max_board=int(p["maxBoard"]),
        max_per_league=int(p["maxPerLeague"]),
    )
    no_under_rows = [
        r for r in evidence_only if not is_under_kind(_kind_from_label(r.get("label")))
    ]
    evidence_no_unders = _cap(
        no_under_rows,
        max_board=int(p["maxBoard"]),
        max_per_league=int(p["maxPerLeague"]),
    )

    evidence_legs = _slip_legs(evidence_only)
    no_under_legs = _slip_legs(evidence_no_unders)
    value_legs = _slip_legs(value_board)

    # Rejections are evidence, not noise.  Keep the rows a human would ask
    # about (failed admission or failed bookability), with their reasons.
    rejections = [
        {
            "home": (r.get("fixture") or {}).get("home"),
            "away": (r.get("fixture") or {}).get("away"),
            "league": (r.get("fixture") or {}).get("league"),
            "label": r.get("label"),
            "kind": r.get("kind"),
            "p": r.get("p"),
            "price": r.get("price"),
            "edge": r.get("edge"),
            "ev": r.get("ev"),
            "gap": r.get("gap"),
            "noiseFloor": r.get("noiseFloor"),
            "reasons": r.get("reasons"),
        }
        for r in all_rows
        if not r.get("admitted") or not r.get("bookable")
    ][:300]

    return {
        "method": MODEL_NAME,
        "methodVersion": METHOD_VERSION,
        "params": p,
        "fixtures": len(fixtures),
        "counts": {
            "fixtures": len(fixtures),
            "valueBetFixtures": sum(1 for f in fixtures if f.get("classification") == "VALUE_BET"),
            "goalsCandidateFixtures": sum(
                1 for f in fixtures if f.get("classification") == "GOALS_CANDIDATE_NO_VALUE"
            ),
            "admittedRows": len(admitted),
            "bookableRows": len(bookable),
            "valueBoard": len(value_board),
            "evidenceOnly": len(evidence_only),
            "evidenceNoUnders": len(evidence_no_unders),
        },
        "valueBoard": value_legs,
        "evidenceOnly": evidence_legs,
        "evidenceNoUnders": no_under_legs,
        "slips": {
            "evidence_only": {
                "name": "evidence_only",
                "legs": evidence_legs,
                "count": len(evidence_legs),
                "totalOdds": _total_odds(evidence_legs),
                "noPadding": len(evidence_legs) <= int(p["maxBoard"]),
                "correlation": correlation_report(evidence_legs),
            },
            "evidence_no_unders": {
                "name": "evidence_no_unders",
                "legs": no_under_legs,
                "count": len(no_under_legs),
                "totalOdds": _total_odds(no_under_legs),
                "noPadding": len(no_under_legs) <= int(p["maxBoard"]),
                "correlation": correlation_report(no_under_legs),
            },
            "value_board": {
                "name": "value_board",
                "legs": value_legs,
                "count": len(value_legs),
                "totalOdds": _total_odds(value_legs),
                "noPadding": len(value_legs) <= int(p["maxBoard"]),
                "correlation": correlation_report(value_legs),
            },
        },
        "goalsCandidates": [
            {
                "home": f.get("home"),
                "away": f.get("away"),
                "league": f.get("league"),
                "kickoff": f.get("kickoff"),
                "eventId": f.get("eventId"),
                "classification": f.get("classification"),
                "goalRich": f.get("goalRich"),
                "best": (
                    {
                        "market": f["bestGoalsCandidate"].get("label"),
                        "p": f["bestGoalsCandidate"].get("p"),
                        "edge": f["bestGoalsCandidate"].get("edge"),
                        "ev": f["bestGoalsCandidate"].get("ev"),
                        "support": f["bestGoalsCandidate"].get("support"),
                    }
                    if f.get("bestGoalsCandidate")
                    else None
                ),
            }
            for f in fixtures
            if f.get("classification") in ("GOALS_CANDIDATE_NO_VALUE", "VALUE_BET")
        ],
        "analysis": admitted[: int(p["maxAnalysisRows"])],
        "rejections": rejections,
    }


# --------------------------------------------------------------------------- #
# output
# --------------------------------------------------------------------------- #
def _slip_table(legs: Sequence[dict[str, Any]]) -> list[str]:
    if not legs:
        return ["_No legs._"]
    lines = [
        "| # | Fixture | League | Market | Price | Model p | Edge | EV | Gap/floor | Support | xG |",
        "|---:|---|---|---|---:|---:|---:|---:|---|---|---|",
    ]
    for leg in legs:
        xg = "yes" if leg.get("xg", {}).get("independent") else "no"
        gap, floor = leg.get("gap"), leg.get("noiseFloor")
        noise = (
            f"{float(gap):.2f}/{float(floor):.2f}"
            if gap is not None and floor is not None
            else "n/a"
        )
        lines.append(
            "| {rank} | {home} v {away} | {league} | {market} | {odds:.2f} | "
            "{p:.3f} | {edge:+.1f}% | {ev:+.1f}% | {noise} | {support} | {xg} |".format(
                rank=leg["rank"],
                home=leg["home"],
                away=leg["away"],
                league=leg["league"],
                market=leg["market"],
                odds=float(leg["odds"]),
                p=float(leg["modelProb"]),
                edge=float(leg["edge"]) * 100,
                ev=float(leg["ev"]) * 100,
                noise=noise,
                support=leg.get("support"),
                xg=xg,
            )
        )
    return lines


def render_report(result: dict[str, Any], *, date: str) -> str:
    counts = result["counts"]
    lines = [
        f"# Evidence-only engine — {date}",
        "",
        f"**Method:** `{result['method']}` `{result['methodVersion']}`  ",
        f"**Fixtures analysed:** {counts['fixtures']}  ",
        f"**Value-bet fixtures:** {counts['valueBetFixtures']}  ",
        f"**Goals candidates (no value):** {counts['goalsCandidateFixtures']}  ",
        f"**Admitted rows:** {counts['admittedRows']}  ",
        "",
        "## Evidence-only slip",
        "",
        f"**{counts['evidenceOnly']} legs · total odds {result['slips']['evidence_only']['totalOdds']:.2f}**",
        "",
        *_slip_table(result["evidenceOnly"]),
        "",
        "## Evidence-only slip — no Unders",
        "",
        f"**{counts['evidenceNoUnders']} legs · total odds "
        f"{result['slips']['evidence_no_unders']['totalOdds']:.2f}**",
        "",
        *_slip_table(result["evidenceNoUnders"]),
        "",
        "## Value board (EV-first, one per fixture)",
        "",
        f"**{counts['valueBoard']} legs · total odds {result['slips']['value_board']['totalOdds']:.2f}**",
        "",
        *_slip_table(result["valueBoard"]),
        "",
        "## Correlation",
        "",
    ]
    for slip_name in ("evidence_only", "evidence_no_unders"):
        corr = result["slips"][slip_name]["correlation"]
        lines.append(
            f"- `{slip_name}`: {corr['effectiveIndependentBets']:.2f} effective independent bets "
            f"({corr['teamToScoreLegs']} team-to-score legs, rho={corr['rho']:.2f})."
        )
        for cluster in corr["clusters"]:
            if cluster.get("warning"):
                lines.append(f"  - {cluster['warning']}")
    lines.extend(
        [
            "",
            "## What changed",
            "",
            "- No asymmetric 1.25 floor on Over 1.5 / team Over 0.5.",
            "- No 3–15pp edge band and no 15pp ceiling.",
            "- No dq / marketCount / tier gate.",
            "- 39 is a ceiling, never a quota; the slips are never padded.",
            "- Positive EV and the model noise floor are both hard admission tests; "
            "every shipped leg carries its `gap/floor` so the test is visible.",
            "- Support is deduped by independent family; season/venue/recent/shots "
            "are one team-sample family, and the recent-form vote stays off "
            "(`RECENT_FORM_COUNTS_AS_EVIDENCE = False`) exactly as on the reference card.",
            "- Mirrored or proxy xG is not independent evidence.",
            "- Under 4.5 can ship only as a low-scoring value pick: independent "
            "two-sided xG, a low-scoring match/league or cup-final context, and "
            "an expected-goals cap of 3.0. It may appear on the value board and "
            "evidence-only slip when the gates pass; `evidenceNoUnders` excludes "
            "it. Al Nassr (2.52 expected, one-sided proxy xG) is rejected; "
            "Stuttgart Under 4.5 (3.14 expected) is rejected while Stuttgart "
            "Under 3.5 remains the reference leg.",
            "- Al Nassr is not removed from the candidate list: its best "
            "remaining goals market is Under 3.5 (p .7405, EV .1923, support "
            "1/1), classification `GOALS_CANDIDATE_NO_VALUE`. It is not booked "
            "in the strict 9/8 slips because its xG is one-sided/proxy.",
            "- Under 3.5 is not auto-banned on a goal-rich league; it must clear "
            "its noise floor and pay positive EV. Both Halves Under 1.5 - No "
            "remains allowed.",
            "- Non-senior competitions (women / youth / reserve / academy) are "
            "labelled `nonSenior` and never booked (contract D15), but they stay "
            "in the candidate analysis so the price is visible.",
            "",
            "## Limitation stated plainly",
            "",
            "The fotmob/understat xG blocks in this sidecar omit `n`. They are "
            "therefore independent evidence flags, but they are not blended into "
            "the lambda (the model requires `n >= 3`). The output marks "
            "`modelUsed: false` on those rows. This is the same behaviour as the "
            "2026-10-20 reference card; it is not hidden.",
            "",
        ]
    )
    return "\n".join(lines)


def write_outputs(result: dict[str, Any], out_dir: str | Path, *, date: str) -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary_path = out / f"evidence_{date}.json"
    slips_path = out / f"evidence_slips_{date}.json"
    candidates_path = out / f"evidence_candidates_{date}.json"
    report_path = out / f"evidence_report_{date}.md"
    summary = {
        "method": result["method"],
        "methodVersion": result["methodVersion"],
        "date": date,
        "params": result["params"],
        "counts": result["counts"],
        "valueBoard": result["valueBoard"],
        "evidenceOnly": result["evidenceOnly"],
        "evidenceNoUnders": result["evidenceNoUnders"],
        "slips": result["slips"],
        "goalsCandidates": result["goalsCandidates"],
    }
    summary_path.write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    slips_path.write_text(
        json.dumps(result["slips"], indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    candidates_path.write_text(
        json.dumps(result["analysis"], indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report_path.write_text(render_report(result, date=date), encoding="utf-8")
    return {
        "summary": summary_path,
        "slips": slips_path,
        "candidates": candidates_path,
        "report": report_path,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.oracle_engine evidence")
    parser.add_argument("--date", required=True)
    parser.add_argument("--sidecar", required=True)
    parser.add_argument("--now", default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument("--buffer-min", type=int, default=DEFAULT_BUFFER_MIN)
    parser.add_argument("--include-started", action="store_true")
    parser.add_argument("--json", action="store_true", help="print the summary JSON")
    args = parser.parse_args(list(argv) if argv is not None else None)

    now = _iso(args.now) if args.now else datetime.now(timezone.utc)
    if now is None:
        print(f"bad --now: {args.now!r}", file=sys.stderr)
        return 2
    events = load_events(args.sidecar)
    model = EvidenceModel(
        events,
        now=now,
        buffer_min=args.buffer_min,
        include_started=args.include_started,
    )
    fixtures = model.analyze()
    result = select(fixtures)
    out_dir = args.out or str(Path(".tmp/oracle_engine") / f"review_{args.date}")
    paths = write_outputs(result, out_dir, date=args.date)
    if args.json:
        print(json.dumps({k: str(v) for k, v in paths.items()}, indent=1))
    else:
        print(
            f"evidence-only {result['counts']['evidenceOnly']} legs "
            f"@ {result['slips']['evidence_only']['totalOdds']:.2f}; "
            f"no-unders {result['counts']['evidenceNoUnders']} legs "
            f"@ {result['slips']['evidence_no_unders']['totalOdds']:.2f}; "
            f"value board {result['counts']['valueBoard']} legs"
        )
        for key, path in paths.items():
            print(f"  {key}: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
