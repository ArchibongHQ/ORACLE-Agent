"""[2026-10-03 P2] BTB-doctrine trust layer (5 signals), Python side.

Ported from ``packages/engine/src/marketsV3/doctrineLayer.ts`` and its call site
``oracleBetMarketEngine.ts`` :5476-:5494 (signals + flags) and :7009-:7010
(consensus term). ``docs/PORT_REACHABILITY_2026-10-03.md`` marks
``doctrineLayer`` REACHABLE / DECISION-RELEVANT (reassigned from P0 to P2):

    classify_competition  <- classifyCompetition   (§7, TS :80)
    forecastability_score <- forecastabilityScore  (§8, TS :121)
    compute_residual      <- computeResidual       (§5, TS :167)
    model_disagreement    <- modelDisagreement     (§12, TS :195)
    market_dispersion     <- marketDispersion      (§11, TS :204)

What changes vs the TS (deliberately — plan §4.3 direction-awareness):
the TS pushes each fired condition into the fixture-wide ``corroboration`` list
(:6115) with NO direction, so a "LOW-RELIABILITY" warning counted as a
*corroborating* flag for every candidate. Here each signal is direction-tagged
``{id, dir, supports, observed}``:

    supports True   the signal backs the claim
    supports False  the signal contradicts the claim
    supports None   not directional for this claim (quality / caution modifier)

Only the §5 residual is genuinely directional (goals-for minus lambda per team).
Competition reliability, forecastability, model disagreement and market
dispersion describe HOW MUCH to trust the fixture, not WHICH WAY it goes, so
they return ``supports=None`` and surface through ``cautions`` /
``consensus_adj`` instead of free +1 votes. ``cautions_vote=True`` opts in to
counting the fired cautions as contradictions (X').

``doctrine_votes`` yields ONE block vote (c, x each in {0, 1}) matching
evidence.py's one-vote-per-block convention.

Pure functions, no I/O, no clock reads, no ``oracle_indep_*`` imports.

NOT ported (unreachable per the reachability doc, or outside the 5 signals):
``deVigResearch``, ``leakAdmissible``, ``predictionFreezeDiff``,
``calibrationMetrics`` (barrel-exported, never called by the engine) and the
corner / card ``doctrineFlags`` at TS :5501-:5532.
"""
from __future__ import annotations

import math
import re
from typing import Any

from .xg_source import is_real_xg_side  # noqa: F401  (re-exported as _is_real_xg_side)

__all__ = [
    "classify_competition", "forecastability_score", "compute_residual",
    "model_disagreement", "market_dispersion", "fixture_view",
    "signal_competition", "signal_forecastability", "signal_residual",
    "signal_disagreement", "signal_dispersion", "doctrine_signals", "doctrine_votes",
]

# --- tunables (verbatim from the TS call site) --------------------------------
LOW_RELIABILITY_COEFF = 0.8     # TS :5488  reliabilityCoeff < 0.8 -> flag
HIGH_FORECAST_SCORE = 0.7       # TS :5490
RESIDUAL_PERSISTENT = 0.6       # TS :189  |R| > 0.6 goals
DISAGREE_SD = 0.12              # TS :5492
DISPERSION_SD = 0.05            # TS :5493 (and n >= 2)
RESIDUAL_BTTS_GAP = 0.3         # both teams must clear this for a BTTS vote
NOT_LOSE_CONTRADICT_MULT = 1.5  # same convention as evidence.py
RESIDUAL_MAX_ROWS = 5

# --- §7 competition classifier ---------------------------------------------------
_F = re.IGNORECASE | re.ASCII  # JS regex: ASCII \b, case-insensitive
_CUP_RE = re.compile(r"cup|pokal|coppa|fa.?cup|league cup|domestic cup|copa", _F)
_CONTINENTAL_RE = re.compile(r"champions|europa|libertadores|sudamericana|afc|confederation|conference", _F)
_PLAYOFF_RE = re.compile(r"playoff|play-off|qualifier|relegation|promotion|final", _F)
_SUPER_RE = re.compile(r"super.?cup|supercopa|communit|shield", _F)
_RESERVE_RE = re.compile(r"\b(reserve|bvm|ii|iii|b\b|u21|u19|u23|2nd team|b team)\b", _F)
_YOUTH_RE = re.compile(r"u-?\d{2}|youth|academy|junior", _F)
_WOMEN_RE = re.compile(r"\b(women|ladies|femenina|fem|w)\b", _F)
_INTER_RE = re.compile(r"world cup|euro|nations league|international|qualifying", _F)
_FRIENDLY_RE = re.compile(r"friendly", _F)

_RELIABILITY_BY_TYPE = {
    "LEAGUE": "high", "INTERNATIONAL": "high", "CONTINENTAL_CUP": "moderate",
    "DOMESTIC_CUP": "moderate", "SUPER_CUP": "moderate", "PLAYOFF": "moderate",
    "WOMEN": "moderate", "FRIENDLY": "low", "RESERVE": "very-low", "YOUTH": "very-low",
}
_COEFF = {"high": 1.0, "moderate": 0.85, "low": 0.6, "very-low": 0.4}


def _num(v: Any) -> float | None:
    try:
        if v is None or isinstance(v, bool):
            return None
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def classify_competition(league: Any) -> dict:
    """§7. Same precedence chain as the TS (first match wins)."""
    lg = str(league or "")
    if _INTER_RE.search(lg):
        typ = "INTERNATIONAL"
    elif _SUPER_RE.search(lg):
        typ = "SUPER_CUP"
    elif _CONTINENTAL_RE.search(lg):
        typ = "CONTINENTAL_CUP"
    elif _PLAYOFF_RE.search(lg):
        typ = "PLAYOFF"
    elif _CUP_RE.search(lg):
        typ = "DOMESTIC_CUP"
    elif _WOMEN_RE.search(lg):
        typ = "WOMEN"
    elif _RESERVE_RE.search(lg):
        typ = "RESERVE"
    elif _YOUTH_RE.search(lg):
        typ = "YOUTH"
    elif _FRIENDLY_RE.search(lg):
        typ = "FRIENDLY"
    else:
        typ = "LEAGUE"
    rel = _RELIABILITY_BY_TYPE[typ]
    note = (f"{typ}: legs/incentives vary (first-leg caution, aggregate state, rotation)"
            if typ in ("CONTINENTAL_CUP", "DOMESTIC_CUP", "PLAYOFF") else None)
    return {"type": typ, "reliability": rel, "reliabilityCoeff": _COEFF[rel],
            "strategicVarianceNote": note}


# --- fixture adapter (sidecar ev -> the TS ForecastFixture shape) ---------------------
# [2026-10-03 R2] The xG provenance predicate now lives in the leaf module
# ``xg_source.py`` (one definition, shared with evidence/analyst/gates_protocol
# and the lambda ensemble). It is re-exported here under the old private name so
# existing doctrine call sites and tests keep working.
_is_real_xg_side = is_real_xg_side


def fixture_view(ev: dict) -> dict:
    """Map a sidecar event dict onto the flat shape the TS functions read.

    xG comes from ``ev['xg']`` (evidence.py convention) or ``stats.xg``;
    ``allMarkets`` is a count (``ev['marketCount']`` when no list is present);
    n per side from ``nHome/nAway`` -> ``stats.empirical`` -> standings.played.
    Absent data stays absent (never fabricated).
    """
    ev = ev or {}
    stats = ev.get("stats") or {}
    odds = ev.get("odds") or {}
    one_x_two = odds.get("1x2") if isinstance(odds.get("1x2"), dict) else odds
    am = odds.get("allMarkets")
    n_markets = len(am) if isinstance(am, (list, tuple)) else (_num(ev.get("marketCount")) or 0)
    emp = stats.get("empirical") or {}
    st = stats.get("standings") or {}

    def _n(top: str, emp_key: str, side: str) -> float:
        for v in (ev.get(top), emp.get(emp_key), (st.get(side) or {}).get("played")):
            f = _num(v)
            if f is not None:
                return f
        return 0.0

    return {
        "league": ev.get("league") or "",
        "n_markets": float(n_markets),
        "odds_1x2": [one_x_two.get(k) for k in ("home", "draw", "away")],
        "xg": ev.get("xg") or stats.get("xg") or {},
        "lineups": stats.get("lineups") or {},
        "form": stats.get("form") or {},
        "congestion": stats.get("congestion") or {},
        "recent": stats.get("recentMatchDetails") or {},
        "nHome": _n("nHome", "nH", "home"),
        "nAway": _n("nAway", "nA", "away"),
    }


def _view(fx_or_ev: dict) -> dict:
    """Accept either a sidecar ev or an already-built ``fixture_view``."""
    return fx_or_ev if "n_markets" in fx_or_ev and "odds_1x2" in fx_or_ev else fixture_view(fx_or_ev)


# --- §8 forecastability -----------------------------------------------------------------
def forecastability_score(fx: dict, calibration: float | None = None,
                          liquidity: float | None = None) -> dict:
    """§8 (TS :121). ``fx`` = ``fixture_view`` output (or a raw ev)."""
    v = _view(fx)
    market_count = v["n_markets"] / 400
    xg = v["xg"] or {}
    has_real_xg = _is_real_xg_side(xg.get("home")) and _is_real_xg_side(xg.get("away"))
    n = max(v["nHome"], v["nAway"], 0.0)
    data_coverage = min(1.0, 0.35 * (1 if has_real_xg else 0)
                        + 0.25 * (1 if n > 6 else n / 6)
                        + 0.4 * min(1.0, market_count))
    lu = v["lineups"] or {}
    lineup_reliability = 1.0 if (lu.get("home") is not None and lu.get("away") is not None
                                 and lu.get("home") != "" and lu.get("away") != "") else 0.55
    liq = min(1.0, market_count * (1.0 if liquidity is None else liquidity))
    historical = min(1.0, n / 12)
    model_cal = min(1.0, 0.9 if calibration is None else calibration)
    rest = _num(((v["congestion"] or {}).get("home") or {}).get("rest_days"))
    squad_vol = min(1.0, 0.3 if (rest is not None and rest < 3) else 0.1)
    score = max(0.0, 0.28 * data_coverage + 0.14 * lineup_reliability + 0.16 * liq
                + 0.16 * historical + 0.18 * model_cal - 0.08 * squad_vol)
    return {"score": score, "components": {
        "dataCoverage": data_coverage, "lineupReliability": lineup_reliability,
        "liquidity": liq, "historicalSample": historical,
        "modelCalibration": model_cal, "squadVolatility": squad_vol}}


# --- §5 residual --------------------------------------------------------------------------
_PAIR_RE = re.compile(r"\d+\s*-\s*\d+")


def _goals_for(v: dict, side: str) -> list[float]:
    """Goals FOR over the last <=5 matches. TS parses "W3-1" pairs out of
    ``form.<side>.last5``; the live sidecar's last5 is often letters only
    ("WWDWW"), so fall back to ``recentMatchDetails.<side>[].gf``."""
    pairs = _PAIR_RE.findall(str(((v["form"] or {}).get(side) or {}).get("last5") or ""))
    if pairs:
        return [float(p.split("-")[0].strip()) for p in pairs]
    rows = (v["recent"] or {}).get(side) or []
    gf = [_num(r.get("gf")) for r in rows if isinstance(r, dict)]
    return [g for g in gf if g is not None][:RESIDUAL_MAX_ROWS]


def compute_residual(fx: dict, lam_h: float | None, lam_a: float | None) -> dict:
    """§5 (TS :167): R = mean goals-for (last 5) - lambda, per team."""
    v = _view(fx)
    gh, ga = _goals_for(v, "home"), _goals_for(v, "away")
    lh, la = _num(lam_h), _num(lam_a)
    rh = (sum(gh) / len(gh) - lh) if (gh and lh is not None) else None
    ra = (sum(ga) / len(ga) - la) if (ga and la is not None) else None
    persistent = ((rh is not None and abs(rh) > RESIDUAL_PERSISTENT)
                  or (ra is not None and abs(ra) > RESIDUAL_PERSISTENT))
    return {"residualHome": rh, "residualAway": ra, "persistent": persistent}


# --- §12 / §11 -----------------------------------------------------------------------------
def _pop_sd(m: list[float]) -> float:
    mean = sum(m) / len(m)
    return math.sqrt(sum((x - mean) ** 2 for x in m) / len(m))


def model_disagreement(members: list) -> dict:
    """§12 (TS :195): population SD across the ensemble members present."""
    m = [f for f in (_num(x) for x in members) if f is not None]
    if len(m) < 2:
        return {"sd": 0.0, "memberCount": len(m)}
    return {"sd": _pop_sd(m), "memberCount": len(m)}


def market_dispersion(probs: list) -> dict:
    """§11 (TS :204): SD over finite, strictly-positive probabilities."""
    m = [f for f in (_num(x) for x in probs) if f is not None and f > 0]
    if len(m) < 2:
        return {"sd": 0.0, "n": len(m)}
    return {"sd": _pop_sd(m), "n": len(m)}


def _implied_1x2(v: dict) -> list[float]:
    """TS :5482-:5485: 1/odd for each numeric 1X2 price (0 -> Infinity in JS,
    dropped by marketDispersion; here skipped)."""
    out = []
    for o in v["odds_1x2"]:
        f = _num(o)
        if f is not None and f > 0:
            out.append(1.0 / f)
    return out


# --- direction-tagged signals --------------------------------------------------------------
def _sig(id_: str, dir_: Any, supports: bool | None, observed: str | None, **extra: Any) -> dict:
    return {"id": id_, "dir": dir_, "supports": supports, "observed": observed, **extra}


def signal_competition(ev: dict, claim: dict | None = None) -> dict:
    cc = classify_competition(_view(ev)["league"])
    low = cc["reliabilityCoeff"] < LOW_RELIABILITY_COEFF
    return _sig("competition", "any", None,
                f"{cc['type']} ({cc['reliability']}, x{cc['reliabilityCoeff']:.2f})",
                caution=low, value=cc["reliabilityCoeff"])


def signal_forecastability(ev: dict, claim: dict | None = None) -> dict:
    fsp = forecastability_score(ev)["score"]
    return _sig("forecastability", "any", None, f"F {fsp:.2f}",
                caution=False, value=fsp, high=fsp >= HIGH_FORECAST_SCORE)


def signal_disagreement(ev: dict, claim: dict | None = None, lam_h: float | None = None,
                        lam_dc_h: float | None = None) -> dict:
    d = model_disagreement([lam_dc_h, lam_h])
    return _sig("disagreement", "any", None,
                f"SD {d['sd']:.2f} over {d['memberCount']} members",
                caution=d["sd"] > DISAGREE_SD, value=d["sd"])


def signal_dispersion(ev: dict, claim: dict | None = None) -> dict:
    d = market_dispersion(_implied_1x2(_view(ev)))
    return _sig("dispersion", "any", None, f"SD {d['sd'] * 100:.1f}pp (n={d['n']})",
                caution=d["sd"] > DISPERSION_SD and d["n"] >= 2, value=d["sd"])


def _residual_supports(res: dict, claim: dict) -> bool | None:
    """Direction of the §5 residual for ``claim``. Needs a PERSISTENT residual."""
    if not res["persistent"]:
        return None
    rh, ra = res["residualHome"], res["residualAway"]
    thr = RESIDUAL_PERSISTENT
    kind, side = claim["kind"], claim["side"]
    if kind == "goals":
        if rh is None and ra is None:
            return None
        tot = (rh or 0.0) + (ra or 0.0)  # missing side contributes 0 (no evidence)
        if abs(tot) < thr:
            return None
        return (tot > 0) == (side == "over")
    if kind == "btts":
        if rh is None or ra is None:
            return None
        if min(rh, ra) >= RESIDUAL_BTTS_GAP:
            return side == "yes"
        if max(rh, ra) <= -RESIDUAL_BTTS_GAP:
            return side == "no"
        return None
    # result
    if rh is None or ra is None or side == "draw":
        return None
    adv = (rh - ra) if side == "home" else (ra - rh)
    mult = NOT_LOSE_CONTRADICT_MULT if claim.get("cover") == "not_lose" else 1.0
    if adv >= thr:
        return True
    if adv <= -thr * mult:
        return False
    return None


def signal_residual(ev: dict, claim: dict, lam_h: float | None = None,
                    lam_a: float | None = None) -> dict:
    res = compute_residual(ev, lam_h, lam_a)
    if res["residualHome"] is None and res["residualAway"] is None:
        return _sig("residual", claim.get("side"), None, None, caution=False, value=None)
    rh, ra = res["residualHome"], res["residualAway"]
    obs = "R H {} A {}".format("n/a" if rh is None else f"{rh:+.2f}",
                               "n/a" if ra is None else f"{ra:+.2f}")
    return _sig("residual", claim.get("side"), _residual_supports(res, claim), obs,
                caution=False, value=res["persistent"])


def doctrine_signals(ev: dict, claim: dict, lam_h: float | None = None,
                     lam_a: float | None = None, lam_dc_h: float | None = None) -> list[dict]:
    """The 5 direction-tagged signals, fixed order."""
    v = fixture_view(ev) if not ("n_markets" in ev and "odds_1x2" in ev) else ev
    return [
        signal_competition(v, claim),
        signal_forecastability(v, claim),
        signal_residual(v, claim, lam_h, lam_a),
        signal_disagreement(v, claim, lam_h, lam_dc_h),
        signal_dispersion(v, claim),
    ]


def doctrine_votes(ev: dict, claim: dict, lam_h: float | None = None,
                   lam_a: float | None = None, lam_dc_h: float | None = None,
                   cautions_vote: bool = False) -> dict:
    """ONE block vote for evidence.py's tally (``doctrine`` block).

    ``c``/``x`` are each 0 or 1 (one vote per block): c=1 if more signals back
    the claim than contradict it, x=1 for the reverse, both 0 on a tie.
    ``lam_h``/``lam_a`` are the fixture's blended lambdas (needed for the §5
    residual; absent -> the residual is neutral). ``lam_dc_h`` is the pure
    Dixon-Coles home lambda (TS ``info.lHDc``) for §12 disagreement.
    ``cautions_vote=True`` counts each fired caution as a contradiction.
    ``consensus_adj`` is the TS consensus term (:7009-:7010) for the ranker.
    """
    if claim.get("kind") not in ("result", "goals", "btts"):
        raise ValueError(f"bad claim {claim!r}")
    v = fixture_view(ev) if not ("n_markets" in ev and "odds_1x2" in ev) else ev
    sigs = doctrine_signals(v, claim, lam_h, lam_a, lam_dc_h)
    if cautions_vote:
        for s in sigs:
            if s["supports"] is None and s.get("caution"):
                s["supports"] = False
    n_true = sum(1 for s in sigs if s["supports"] is True)
    n_false = sum(1 for s in sigs if s["supports"] is False)
    c, x = int(n_true > n_false), int(n_false > n_true)
    comp = classify_competition(v["league"])
    fsp = forecastability_score(v)["score"]
    return {
        "c": c, "x": x, "vote": c - x, "n_true": n_true, "n_false": n_false,
        "signals": sigs,
        "cautions": [s["id"] for s in sigs if s.get("caution")],
        "consensus_adj": (comp["reliabilityCoeff"] - 0.8) * 1.5 + fsp * 0.6,
    }
