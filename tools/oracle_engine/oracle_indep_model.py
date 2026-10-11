"""ORACLE independent slate analysis — core model layer (2026-09-27).

Builds a single joint scoreline grid per fixture from the raw sidecar granular
stats (venue-split recent goals, season scoring/conceding, xG, over/under
hit-rates, H2H, standings, form) and prices the sidecar's own market catalog
off that one distribution, so every market quoted for a fixture is derived from
the same underlying lambda (cross-market consistency).

Read-only with respect to the sidecar.
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from typing import Any, Iterable

try:
    # [2026-10-05 Phase 2] the market lambda anchor. `core.py` is a leaf (math +
    # typing only) so this adds no import cycle.
    from .core import fit_market_lambdas
except ImportError:  # standalone use (module run directly, not as package)
    from core import fit_market_lambdas  # type: ignore[no-redef]

try:
    from .oracle_indep_hygiene import fixture_trim as _fixture_trim
except ImportError:
    try:  # standalone use (module run directly, not as package)
        from oracle_indep_hygiene import fixture_trim as _fixture_trim
    except ImportError:  # pragma: no cover
        _fixture_trim = None

try:
    # [2026-10-05 plan Phase 2] the market lambda fit. Imported here (not
    # reimplemented) so the market read and the scoreline grid it is fitted
    # against cannot be two different models - the same rule the module already
    # follows for `fixture_trim`. `core.py` imports nothing from this package,
    # so there is no cycle.
    from .core import fit_market_lambdas as _fit_market_lambdas
except ImportError:  # standalone use (module run directly, not as package)
    from core import fit_market_lambdas as _fit_market_lambdas  # type: ignore[no-redef]

try:
    # [2026-10-03 R2] the canonical xG-provenance predicate (leaf module: it
    # imports nothing from the package, so this low-level model can use it
    # without any import cycle). Same rule the TS `isRealXgSide` applies.
    from .xg_source import is_real_xg_side
except ImportError:  # standalone use (module run directly, not as package)
    from xg_source import is_real_xg_side  # type: ignore[no-redef]

# ---------------------------------------------------------------------------
# constants (project conventions: oracle-bet-candidates SKILL + marketsV3 engine)
# ---------------------------------------------------------------------------
LEAGUE_MU = 2.65          # league-average total goals prior
# [P1 §1.4 bug 4] The PER-TEAM prior. `LEAGUE_MU` is a match total, so any
# quantity that is already per-team (a team's own xG, its own scoring rate)
# must be normalised against THIS, not against LEAGUE_MU -- dividing a per-team
# rate by a match total halves it. Named explicitly so the next reader does not
# have to rediscover the factor of two from the bug report.
PER_TEAM_MU = LEAGUE_MU / 2.0
HFA = 1.10                # home-field adjustment when no real venue split used
RHO = -0.13               # Dixon-Coles low-score correlation (EPL default)

# Phase 1.5: per-league rho table. Entries are fitted values ONLY (fit from
# the settled ledger's league draw rates at n>=100 per league); an absent
# league falls back to RHO. Do NOT fill this table with guesses — a wrong rho
# biases the 0-0/1-1 cells that govern Over 1.5 and Team-Over 0.5.
# Clamp matches Engine A's [-0.3, 0.02].
RHO_BY_LEAGUE: dict[str, float] = {}


def rho_for_league(league: str | None, dynamic: float | None = None) -> float:
    """Engine A resolveRho precedent: explicit dynamic estimate wins, else the
    league's fitted value, else the default. Always clamped."""
    try:
        if dynamic is not None and float(dynamic) == float(dynamic):
            return max(-0.3, min(0.02, float(dynamic)))
    except (TypeError, ValueError):
        pass
    try:
        v = RHO_BY_LEAGUE.get(str(league or "").strip().lower(), RHO)
        return max(-0.3, min(0.02, float(v)))
    except (TypeError, ValueError):
        return RHO
HALF_MAX = 8              # per-team per-half goal cap in the joint grid
SHRINK_K = 4.0            # Bayesian shrinkage constant for small samples
HT_SHARE_DEFAULT = 0.45   # default share of goals scored in the first half
CORNER_MU = 9.5           # league-average total corners prior
CARDS_MU = 4.2            # league-average total cards prior
CORNER_H1_SHARE = 0.46


def clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def num(v: Any) -> float | None:
    """Coerce sidecar numerics (float | int | numeric string) to float."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def mean(xs: Iterable[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    return sum(xs) / len(xs)


def stdev(xs: Iterable[float]) -> float:
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def shrunk(observed: float | None, n: float, prior: float, k: float = SHRINK_K) -> float | None:
    """Shrink a small-sample rate toward a prior."""
    if observed is None:
        return None
    n = max(0.0, float(n or 0.0))
    return (n * observed + k * prior) / (n + k)


def poisson_pmf(lam: float, kmax: int = HALF_MAX) -> list[float]:
    lam = clamp(lam, 1e-6, 12.0)
    ps = [math.exp(-lam) * lam ** k / math.factorial(k) for k in range(kmax + 1)]
    s = sum(ps)
    return [p / s for p in ps]


def dc_tau(hg: int, ag: int, lh: float, la: float, rho: float = RHO) -> float:
    if hg == 0 and ag == 0:
        return 1.0 - lh * la * rho
    if hg == 0 and ag == 1:
        return 1.0 + lh * rho
    if hg == 1 and ag == 0:
        return 1.0 + la * rho
    if hg == 1 and ag == 1:
        return 1.0 - rho
    return 1.0


# ---------------------------------------------------------------------------
# raw-stat aggregators
# ---------------------------------------------------------------------------
def venue_split(recent_matches: list[dict], side: str) -> dict:
    """Venue-split rates from recentMatchDetails (home team -> 'home' venue,
    away team -> 'away' venue)."""
    want = "home" if side == "home" else "away"
    gf, ga, htg, htga = [], [], [], []
    for m in recent_matches or []:
        if (m.get("venue") or "").lower() != want:
            continue
        g, a = num(m.get("gf")), num(m.get("ga"))
        if g is None or a is None:
            continue
        gf.append(g)
        ga.append(a)
        h, k = num(m.get("htGf")), num(m.get("htGa"))
        if h is not None and k is not None:
            htg.append(h)
            htga.append(k)
    return {"n": len(gf), "gf": mean(gf), "ga": mean(ga), "htgf": mean(htg), "htga": mean(htga)}


def h2h_rates(h2h: dict | None, require_recent: bool = True,
              now: datetime | None = None,
              ours: tuple[str, str] | None = None) -> dict:
    """Event-level H2H aggregates computed from the raw match list.

    v4.1: stale meetings (all older than 3 years) do not count toward the
    n>=2 gate — a 2008/2013-only sample misled Czechia v England (#10).

    [P1 §1.4 bug 7 — three defects, all fixed together]

    (a) ORIENTATION. The loop read `m["home_goals"]` / `m["away_goals"]` as
        scored/conceded for OUR pair. But a head-to-head list mixes meetings
        where each of our teams was at home and away, and some feeds record
        `home_team`/`away_team` that are NOT our home/away. Aggregating
        unoriented goals then reports a team's average as the sum of both its
        home and away rates. Each meeting is now oriented against the
        per-meeting `home_team` when the sidecar supplies it.

    `ours` is the `(home, away)` pair being priced. Pass it to enable
    orientation; omit it and the raw goal fields are used unoriented (the
    previous, wrong behaviour), which is why the caller in `estimate_lambdas`
    must pass it.

    (b) DROPPED COUNTS. home/away/draw counts were never tallied, so
        `draw_regime` always saw 0% H2H draws regardless of the data — a
        draw-heavy rivalry and a never-drawn one were indistinguishable. The
        three counts are now returned.

    (c) `datetime.now()`. Reading the wall clock made recency (and therefore
        the n>=2 gate and `n_recent`) depend on WHEN the engine ran, which
        breaks `--now` replays: the same fixture priced on two days could take
        different branches, and a committed golden day could not be
        reproduced. `now` is now an injected parameter, defaulted to the
        engine's own clock so the live path is unchanged.

    Plain English for (c): the replay has to be deterministic. Anything that
    reads today's date makes "yesterday's run" unreproducible, which is how a
    golden test stops being evidence.
    """
    ms = (h2h or {}).get("matches") or []
    tot = ov25 = ov15 = btts = 0
    hg: list[float] = []
    ag: list[float] = []
    n = 0
    recent = 0
    n_home = n_away = n_draw = 0
    clock = now or datetime.now()
    if clock.tzinfo is not None:
        # Meeting dates are naive; an aware replay clock (analyze_fixture's UTC
        # `now`) would raise TypeError on subtraction.
        clock = clock.astimezone(timezone.utc).replace(tzinfo=None)
    for m in ms:
        h, a = num(m.get("home_goals")), num(m.get("away_goals"))
        if h is None or a is None:
            continue
        n += 1
        # (a) ORIENT by the per-meeting `home_team`. An H2H list mixes meetings
        # where our team was home and away; summing `home_goals` blindly reports
        # our team's average as the sum of its home AND away rates. When the
        # sidecar names which of OUR teams was at home, we swap so `h` is always
        # OUR team's goals. When it does not (or names a third team, which some
        # feeds do for neutral-venue and reverse fixtures), the raw fields are
        # already the only available orientation and are used as-is.
        ours_home = None
        ht = m.get("home_team")
        at = m.get("away_team")
        if ht is not None and at is not None and ours is not None:
            ht_s, at_s = str(ht).strip(), str(at).strip()
            if ht_s in (ours[0], ours[1]) and at_s in (ours[0], ours[1]):
                ours_home = ht_s == ours[0]
        if ours_home is False:
            h, a = a, h
        t = h + a
        tot += t
        ov25 += 1 if t > 2.5 else 0
        ov15 += 1 if t > 1.5 else 0
        btts += 1 if (h >= 1 and a >= 1) else 0
        # (b) tally the result from this meeting's own perspective.
        if h > a:
            n_home += 1
        elif h < a:
            n_away += 1
        else:
            n_draw += 1
        hg.append(h)
        ag.append(a)
        for fmt in ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d"):
            try:
                d = datetime.strptime(str(m.get("date") or "").strip(), fmt)
                if (clock - d).days <= 3 * 365:
                    recent += 1
                break
            except ValueError:
                continue
    if not n:
        # [P1 §1.4 bug 7] The new count keys must be present here too, or a
        # caller reading `n_draw`/`draw_rate` gets a KeyError — or, worse,
        # treats the absent key as a genuine 0, which is the confusion this fix
        # exists to remove.
        return {"n": 0, "n_home": 0, "n_away": 0, "n_draw": 0, "draw_rate": 0.0}
    if require_recent and recent == 0 and n >= 2:
        # stale sample: report n but gate consumers on n_recent
        pass
    return {
        "n": n,
        "n_recent": recent,
        "n_home": n_home,
        "n_away": n_away,
        "n_draw": n_draw,
        "draw_rate": n_draw / n,
        "avg_total": tot / n,
        "over25": ov25 / n,
        "over15": ov15 / n,
        "btts": btts / n,
        "home_goals_avg": mean(hg),
        "away_goals_avg": mean(ag),
    }


def recent_rates(details: list[dict]) -> dict:
    """Over/BTTS/CS hit-rates computed directly from a team's recent scorelines."""
    tots: list[float] = []
    n = ov25 = ov15 = ov05 = btts = cs = fts = ht_ov05 = 0
    for m in details or []:
        g, a = num(m.get("gf")), num(m.get("ga"))
        if g is None or a is None:
            continue
        n += 1
        t = g + a
        tots.append(t)
        ov25 += 1 if t > 2.5 else 0
        ov15 += 1 if t > 1.5 else 0
        ov05 += 1 if t > 0.5 else 0
        btts += 1 if (g >= 1 and a >= 1) else 0
        cs += 1 if a == 0 else 0
        fts += 1 if g == 0 else 0
        hg, hga = num(m.get("htGf")), num(m.get("htGa"))
        if hg is not None and hga is not None:
            ht_ov05 += 1 if (hg + hga) > 0.5 else 0
    if not n:
        return {"n": 0}
    return {
        "n": n,
        "avg_total": mean(tots),
        "over25": ov25 / n,
        "over15": ov15 / n,
        "over05": ov05 / n,
        "btts": btts / n,
        "clean_sheet": cs / n,
        "failed_to_score": fts / n,
        "ht_over05": ht_ov05 / n,
    }


def _total_from_over25(p: float) -> float:
    """Invert P(total > 2.5) for a Poisson total (mu search)."""
    p = clamp(p, 0.02, 0.98)
    lo, hi = 0.3, 8.0
    for _ in range(50):
        mid = (lo + hi) / 2
        pmf = poisson_pmf(mid, 12)
        if (1 - sum(pmf[:3])) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _total_from_over15(p: float) -> float:
    p = clamp(p, 0.02, 0.98)
    lo, hi = 0.2, 8.0
    for _ in range(50):
        mid = (lo + hi) / 2
        pmf = poisson_pmf(mid, 12)
        if (1 - sum(pmf[:2])) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ---------------------------------------------------------------------------
# lambda ensemble
# ---------------------------------------------------------------------------
def _weighted_lambda(sources: dict[str, tuple[float, float, float, int]]) -> tuple[float, float]:
    tw = lh = la = 0.0
    for sh, sa, w, _n in sources.values():
        lh += sh * w
        la += sa * w
        tw += w
    if tw <= 0:
        return LEAGUE_MU / 2, LEAGUE_MU / 2
    return lh / tw, la / tw


#: [2026-10-05 plan Phase 2] Cap on how far the market-anchored lambda may be
#: tilted by the stats ensemble, in LOG space (so it is a symmetric +/- ratio).
#:
#: THIS CAP IS LOAD-BEARING AND WAS FOUND EMPIRICALLY. An earlier uncapped
#: version of this blend produced a contrarian "edge" on France v Belgium: the
#: stats ensemble liked Belgium, the market priced it -1.24, and the blend
#: carried Belgium to +0.57 goals - i.e. it moved lambda FURTHER from the market
#: than the stats-only estimate already was, on the fixture where the stats were
#: least trustworthy. The tilt is a correction toward the market, so it must not
#: be able to invert the market's own view. Do not widen this without the same
#: measurement that found it.
MARKET_TILT_LOG_CAP = 0.10
#: Weight the stats ensemble can carry against the market base, at full sample.
#: 0.15 is the floor of `anchor.MODEL_W_FLOOR`, so the stats never hold the
#: lambda on a fixture where the market disagrees; they only nudge it.
MARKET_TILT_W_MAX = 0.15
#: Recent-goals sample size at which the stats reach full weight.
MARKET_TILT_N_FULL = 5


def lambda_base_mode() -> str:
    """``"market"`` or ``"stats"`` from ``ORACLE_LAMBDA_BASE`` (default stats).

    Tri-state style as ``run.py``'s ``ORACLE_DIVERGENCE``: read once, strip,
    lower-case, and accept ONLY the two documented values. Anything else -
    including a typo, an empty string, or a value meant for a future phase -
    resolves to ``"stats"``, the behaviour that shipped before this flag existed.
    An unrecognised value must never be a partial application of the new path:
    a fixture priced by half the market anchor and half the stats ensemble is
    harder to reason about than either, and it is what a typo would produce.
    """
    raw = (os.environ.get("ORACLE_LAMBDA_BASE") or "").strip().lower()
    return "market" if raw == "market" else "stats"


def _recent_goals_n(sources: dict[str, tuple[float, float, float, int]]) -> int:
    """The sample size behind the RECENT-GOALS reading, for the market tilt.

    The smaller of the two teams' recent-goal counts, and only ever the sources
    that are literally recent goals: the venue split (S1) and, when it is absent,
    the last-5 block (S5). A season total or a standings row is not a recent
    sample no matter how many games it covers, and folding it in here would let
    a fixture with no recent form at all claim full confidence in its tilt.

    Read off `sources` rather than off `venue_split` directly so the number the
    tilt uses is the number that actually contributed an estimate.
    """
    best = 0
    for key in ("venue-split recent goals", "recent goals (last 5)"):
        s = sources.get(key)
        if s is not None:
            best = max(best, int(s[3] or 0))
    return best


def _apply_market_base(lh_stats: float, la_stats: float,
                       sources: dict[str, tuple[float, float, float, int]],
                       markets: list[dict] | None, base_mode: str) -> dict:
    """Apply ``ORACLE_LAMBDA_BASE`` to a stats lambda. Returns lh/la + diagnostics.

    THE MARKET PATH, in full:

    1. ``fit_market_lambdas(markets)`` -> ``(lh_mkt, la_mkt)`` or None.
    2. ``w = 0.15 * min(n, 5) / 5`` where ``n`` is the recent-goals sample.
    3. ``lam_final = lam_mkt * exp(clamp(w * ln(lam_stats / lam_mkt), ±0.10))``,
       per team.

    Step 3 is a TILT, not a blend, and the distinction is the whole safety
    argument. A blend ``(1-w)*mkt + w*stats`` moves lambda by an ABSOLUTE
    amount, so on a fixture where the market prices 0.7 goals and the stats say
    2.5, any weight above ~0.2 lands nearer the stats than the market. A log-space
    tilt moves lambda by a RATIO, capped at 10% either way, so the market always
    holds the base and the stats can only correct it - and the correction is
    largest exactly where the market and the stats disagree most in RELATIVE
    terms, which is not the same as disagreeing most in absolute terms.

    The uncapped version of this was measured producing the France v Belgium
    "edge" (Belgium at +0.57 goals against a market -1.24); see
    ``MARKET_TILT_LOG_CAP``. The cap is not a convergence nicety, it is the
    property.

    A None fit is a NORMAL outcome, not an error: it means the book is too thin,
    has no 1X2, or cannot be described by one Dixon-Coles pair. The caller then
    keeps the stats lambda unchanged and the fixture is stamped
    ``lambdaBase: "stats"`` so the fallback is visible on the row rather than
    inferred from a number that looks the same as a genuine market read.
    """
    if base_mode != "market" or not markets:
        return {"lh": lh_stats, "la": la_stats, "diag": {"lambdaBase": "stats"}}
    fit_error: str | None = None
    try:
        fit = _fit_market_lambdas(markets)
    except Exception as exc:  # noqa: BLE001 - deliberately broad, but RECORDED
        # A fitting failure must never take a fixture off the board: the stats
        # ensemble is a complete, shippable lambda on its own, so the only
        # correct response to a broken book is to ignore the book.
        #
        # [Review fix] The failure is RECORDED, not just swallowed. A bare
        # `except Exception: fit = None` made a real bug inside
        # `core.fit_market_lambdas` (TypeError, AttributeError — anything) look
        # exactly like a legitimately thin book: both stamp
        # `lambdaBase: "stats"` with no distinguishing mark, and nothing on the
        # row or the fixture said which had happened. `core.fit_market_lambdas`
        # goes to some length to keep its three failure reasons distinct for
        # exactly this reason; the caller now honours that. The exception is
        # still broad on purpose — a bug must not take a fixture off the board —
        # but it is no longer invisible.
        fit = None
        fit_error = f"{type(exc).__name__}: {exc}"
    if not fit:
        diag: dict[str, Any] = {"lambdaBase": "stats"}
        if fit_error is not None:
            diag["lambdaFitError"] = fit_error[:200]
        return {"lh": lh_stats, "la": la_stats, "diag": diag}

    n = _recent_goals_n(sources)
    w = MARKET_TILT_W_MAX * min(n, MARKET_TILT_N_FULL) / float(MARKET_TILT_N_FULL)
    tilt: list[float] = []
    out: list[float] = []
    for stats_side, mkt_side in ((lh_stats, fit["lh"]), (la_stats, fit["la"])):
        if mkt_side <= 0 or stats_side <= 0:
            out.append(stats_side)
            tilt.append(0.0)
            continue
        raw = w * math.log(stats_side / mkt_side)
        capped = clamp(raw, -MARKET_TILT_LOG_CAP, MARKET_TILT_LOG_CAP)
        tilt.append(capped)
        out.append(mkt_side * math.exp(capped))
    return {
        "lh": out[0], "la": out[1],
        "diag": {
            "lambdaBase": "market",
            "lamMarket": [fit["lh"], fit["la"]],
            "lamStats": [lh_stats, la_stats],
            "tiltPct": [t * 100.0 for t in tilt],
            "fitResidual": fit["residual"],
        },
    }


def estimate_lambdas(ev: dict, *, now: datetime | None = None,
                     markets: list[dict] | None = None,
                     include_xg: bool = True) -> dict:
    """Ensemble lambda from every independent granular goal-rate source.

    ``include_xg`` (``True``, so every existing call site is byte-identical)
    gates ONLY the S4 xG source below. It exists for the directive lambda model
    (``directive_model.py``), which runs its own blend at the directive's own
    weights (0.6 Poisson / 0.4 xG, ``directive.LAMBDA_*_W``) and must not have
    the xG term arrive pre-weighted at the ensemble's 0.30 to be weighted again.
    ``has_real_xg`` and ``sources`` describe the ENSEMBLE this call produced, so
    with ``include_xg=False`` both correctly say the xG term was not used; a
    caller that needs the event's xG provenance rather than the ensemble's reads
    ``xg_source.is_real_xg_side`` itself.

    v4.1: recentMatchDetails is outlier-trimmed (>=12-total games excluded)
    before venue splits; trim/affected flags ride along for selection gates.
    HT share is the single engine definition (clamp [0.36,0.56], default
    0.45) computed on retained HT-non-null games only.

    Every source here must be an INDEPENDENT estimate of the same quantity.
    `gismo-proxy` xG is not: it is a fit on the same season goals S1/S3 read, so
    including it would count the goals signal twice and would credit
    `has_real_xg` (which feeds `anchor.model_weight` -> `p_blend`) for a
    derived row. Such a fixture therefore drops S4 entirely -- either side
    being proxy is enough -- and the ensemble blends the genuine sources only.

    THE MARKET BASE (``ORACLE_LAMBDA_BASE=market``, plan Phase 2)
    ------------------------------------------------------------
    ``markets`` is the sidecar's ``odds.allMarkets`` list, passed through from
    ``analyze_fixture``. It is optional and defaults to None so every existing
    call site keeps the stats-only behaviour unchanged - including all the tests
    that call this with a hand-built ``ev``.

    When the flag is on and ``core.fit_market_lambdas`` succeeds, the returned
    ``lh``/``la`` are the MARKET-fitted lambdas, nudged toward the stats ensemble
    by at most ``MARKET_TILT_LOG_CAP`` (see that constant - the cap is the
    point, not a rounding guard). The stats ensemble is still computed in full
    and still returned as ``lamStats``; it is used for the nudge and for the
    diagnostics, never as the base.

    The ordering matters. The ensemble is NOT deleted when the flag is on,
    because the two answers are different questions - "what do these teams look
    like" vs "what does the market believe" - and only the first of those is
    something this engine can claim to measure independently. A lambda anchored
    on the market cannot also be the independent second opinion the two-engine
    setup exists to provide, which is why ``lambdaBase`` rides along on every
    row: a consumer that wants the independent view must be able to tell which
    one it is being handed.

    Returns ``lambdaBase``, ``lamMarket``, ``lamStats``, ``tiltPct`` and
    ``fitResidual`` on the market path; ``lambdaBase: "stats"`` (and no market
    keys) when the flag is off or the book was too thin to fit.
    """
    # Read the flag ONCE, at the top, beside the other inputs. Reading it deep in
    # the function is how a flag ends up honoured on one branch and not another.
    base_mode = lambda_base_mode()
    stats = ev.get("stats") or {}
    half_mu = LEAGUE_MU / 2.0
    sources: dict[str, tuple[float, float, float, int]] = {}

    rmd_raw = stats.get("recentMatchDetails") or {}
    if _fixture_trim is not None:
        _trim = _fixture_trim(rmd_raw)
        rmd = {"home": _trim["home"], "away": _trim["away"]}
    else:
        _trim = {"excluded": [], "flagged": [], "affected": False,
                 "affected_reason": None}
        rmd = rmd_raw

    def attack_defence(att, n_att, dfn, n_dfn, hfa):
        a = shrunk(att, n_att, half_mu)
        d = shrunk(dfn, n_dfn, half_mu)
        if a is None or d is None:
            return None
        return clamp((a / half_mu) * (d / half_mu) * half_mu * hfa, 0.15, 4.5)

    rhome = venue_split((rmd.get("home") or []), "home")
    raway = venue_split((rmd.get("away") or []), "away")
    venue_home_used = rhome["n"] >= 2
    venue_away_used = raway["n"] >= 2

    # S1 venue-split recent goals
    s1h = attack_defence(rhome["gf"], rhome["n"], raway["ga"], raway["n"], 1.0)
    s1a = attack_defence(raway["gf"], raway["n"], rhome["ga"], rhome["n"], 1.0)
    if s1h is not None and s1a is not None:
        w = 0.30 if (venue_home_used and venue_away_used) else 0.22
        sources["venue-split recent goals"] = (s1h, s1a, w, min(rhome["n"], raway["n"]))

    # S2 season scoringConceding
    sc = stats.get("scoringConceding") or {}
    sch, sca = sc.get("home") or {}, sc.get("away") or {}
    s2h = attack_defence(sch.get("scored_avg"), sch.get("matches", 0), sca.get("conceded_avg"), sca.get("matches", 0), HFA)
    s2a = attack_defence(sca.get("scored_avg"), sca.get("matches", 0), sch.get("conceded_avg"), sch.get("matches", 0), 1.0 / HFA)
    if s2h is not None and s2a is not None:
        n2 = int(min(sch.get("matches", 0) or 0, sca.get("matches", 0) or 0))
        sources["season scoring/conceding"] = (s2h, s2a, 0.22, n2)

    # S3 season goals block
    gb = stats.get("goals") or {}
    gbh, gba = gb.get("home") or {}, gb.get("away") or {}
    # [P1 §1.4 bug 5 -- "season-goals source hardcodes n=8", was :322-325]
    #
    # The shrinkage count was the literal 8 for both sides. The sidecar's goals
    # block carries its OWN `n`, which can be 1. Shrinkage trusts the count it
    # is given, so asserting 8 games of history for a single game produced a
    # far weaker prior than the truth -- and the plan records a 2-6 scoreline
    # yielding lambda 3.6.
    #
    # "This team scores 2.0 goals per game" from ONE game is not a rate, it is
    # a single observation. Believing it at eight games' strength is how a
    # one-off became a confident 3.6.
    #
    # `n` is read per side. A side that omits it gets NO confidence: passing 0
    # to `shrunk` is what the rest of the engine already does for an untrusted
    # count, and it shrinks the estimate hard toward the league prior. Falling
    # back to a fabricated 8 (the bug) or to the OTHER side's count (which
    # would let one well-sampled team vouch for the other) are both worse than
    # admitting we do not know.
    n3h = int(num(gbh.get("n")) or 0)
    n3a = int(num(gba.get("n")) or 0)
    s3h = attack_defence(gbh.get("avg_scored"), n3h, gba.get("avg_conceded"), n3a, HFA)
    s3a = attack_defence(gba.get("avg_scored"), n3a, gbh.get("avg_conceded"), n3h, 1.0 / HFA)
    if s3h is not None and s3a is not None:
        # The reported sample is the SMALLER of the two: it is the weakest claim
        # either side is making, and it is what a consumer gating on thin data
        # should see.
        sources["season goals block"] = (s3h, s3a, 0.10, min(n3h, n3a))

    # S4 xG attack x defence
    xg = ev.get("xg") or {}
    xh, xa = xg.get("home") or {}, xg.get("away") or {}
    xgf_h = num(xh.get("venueXgf")) if venue_home_used else None
    xga_a = num(xa.get("venueXga")) if venue_away_used else None
    xgf_h = xgf_h if xgf_h is not None else num(xh.get("xgf"))
    xga_a = xga_a if xga_a is not None else num(xa.get("xga"))
    xgf_a, xga_h = num(xa.get("xgf")), num(xh.get("xga"))
    # [2026-10-03 R2 -- "proxy xG never enters the lambda ensemble"]
    #
    # This block used to read `ev["xg"]` with no `src` check at all, so a
    # `gismo-proxy` row was accepted as xG evidence. But that row is a FIT ON THE
    # SAME SEASON GOALS the S1/S3 sources already use (`evidence.py`'s xG rule
    # documents this: "proxy xG is a deterministic function of the same season
    # goals the DC lambda already uses"). Accepting it double-counts one signal
    # -- the ensemble was not reading four independent goal-rate estimates plus
    # xG, it was reading the goals data twice and calling one copy xG.
    #
    # It also inflated `has_real_xg` (below), which feeds
    # `anchor.model_weight`'s +0.10 term, which feeds `p_blend`, which is the
    # number every shipped probability comes from. So the mislabel reached
    # production, not just a diagnostics field.
    #
    # The rule is "EITHER side proxy => skip": home attack and away defence are
    # one product, and a half-proxy product is a proxy product. Provenance is
    # tested with the SHARED predicate in `xg_source` (case-insensitive;
    # absent `src` stays real) rather than a fourth local copy.
    xg_real = include_xg and is_real_xg_side(xh) and is_real_xg_side(xa)
    if xg_real and None not in (xgf_h, xga_a, xgf_a, xga_h):
        # [P1 §1.4 bug 4 -- "xG source divides by 2.65", was :337-338]
        #
        # Was dividing by `LEAGUE_MU` (2.65), the league-average MATCH TOTAL.
        # But `xgf_h` is a per-team attack rate and `xga_a` a per-team defence
        # rate, so their product is already a per-team quantity. Dividing a
        # per-team figure by a match total halves it: 1.8 x 1.2 = 2.16 came
        # out as 0.82 instead of 1.63.
        #
        # The divisor is the per-team prior, `PER_TEAM_MU = LEAGUE_MU / 2`. This
        # matters more than a rounding quibble because xG carries the TOP source
        # weight (0.30): halving the single most trusted input made the engine
        # systematically pessimistic about scoring, and did so on every fixture
        # with xG data rather than on a scattered few.
        sources["xG attack x defence"] = (
            clamp((xgf_h * xga_a) / PER_TEAM_MU, 0.15, 4.5),
            clamp((xgf_a * xga_h) / PER_TEAM_MU, 0.15, 4.5),
            0.30,
            int(xh.get("venueN") or 0),
        )

    # S5 recentGoals block (used only when no real venue split exists)
    rg = stats.get("recentGoals") or {}
    rg_h, rg_a = rg.get("home") or {}, rg.get("away") or {}
    if "venue-split recent goals" not in sources:
        n5 = int(min(rg_h.get("n") or 0, rg_a.get("n") or 0))
        s5h = attack_defence(rg_h.get("scored_avg"), n5, rg_a.get("conceded_avg"), n5, HFA)
        s5a = attack_defence(rg_a.get("scored_avg"), n5, rg_h.get("conceded_avg"), n5, 1.0 / HFA)
        if s5h is not None and s5a is not None:
            sources["recent goals (last 5)"] = (s5h, s5a, 0.16, n5)

    # S6 standings goals/game
    st = stats.get("standings") or {}
    sth, sta = st.get("home") or {}, st.get("away") or {}
    if sth.get("played") and sta.get("played"):
        # [P1 §1.4 bug 6 -- "standings divide by min(played)", was :357-361]
        #
        # Two defects, both silent:
        #
        # (a) `min(played)` was used as the divisor for BOTH teams. Standing
        #     totals are CUMULATIVE, so a team with 30 games and an opponent
        #     with 6 (a promoted side part-way through the season) were both
        #     divided by 6. The 30-game team's rate was inflated five-fold,
        #     making it look like a scoring machine.
        #
        # (b) `(num(x) or 0)` turned a MISSING total into a genuine zero, so a
        #     team with unrecorded goals scored was treated as having conceded
        #     none -- the strongest possible defensive record, fabricated from
        #     absent data. This is the "never fabricate" rule the rest of the
        #     engine follows, violated in a place that made a team look safe.
        #
        # Each team is now divided by its OWN `played`, and a missing total
        # makes that side unusable rather than zero.
        n6h = int(num(sth.get("played")) or 0)
        n6a = int(num(sta.get("played")) or 0)
        if n6h > 0 and n6a > 0:
            gf_h, ga_h = num(sth.get("gf")), num(sth.get("ga"))
            gf_a, ga_a = num(sta.get("gf")), num(sta.get("ga"))
            if None not in (gf_h, ga_h, gf_a, ga_a):
                s6h = attack_defence(gf_h / n6h, n6h, ga_a / n6a, n6a, HFA)
                s6a = attack_defence(gf_a / n6a, n6a, ga_h / n6h, n6h, 1.0 / HFA)
                if s6h is not None and s6a is not None:
                    sources["standings goals/game"] = (s6h, s6a, 0.14, min(n6h, n6a))

    # S7 H2H goal rates
    # `now` threaded from analyze_fixture so H2H recency is replay-deterministic.
    h2h = h2h_rates(stats.get("h2h"), now=now, ours=(ev.get("home"), ev.get("away")))
    if h2h.get("n", 0) >= 2:
        hga, aga = h2h.get("home_goals_avg") or 0.0, h2h.get("away_goals_avg") or 0.0
        share_h = (hga / (hga + aga)) if (hga + aga) > 0.2 else 0.5
        tot = h2h["avg_total"]
        sources["H2H goal rates"] = (
            clamp(tot * share_h, 0.15, 4.5),
            clamp(tot * (1 - share_h), 0.15, 4.5),
            0.10,
            h2h["n"],
        )

    # S8 over/under hit-rate total calibration applied to the existing blend
    # [2026-10-03 R2] `ou` is bound HERE, before the `if sources:` block. It was
    # previously bound inside that block but read again further down (the
    # `ht_over15_pct` half-time share), so a fixture with NO surviving sources
    # raised `NameError: name 'ou' is not defined` on the way out. It only ever
    # survived because the early-return for the empty case is a separate branch
    # placed above; the two were one refactor away from each other.
    ou = stats.get("overunder") or {}
    if sources:
        ouh, oua = ou.get("home") or {}, ou.get("away") or {}
        hit25 = mean([num(ouh.get("over25_pct")), num(oua.get("over25_pct"))])
        hit15 = mean([num(ouh.get("over15_pct")), num(oua.get("over15_pct"))])
        mu_hit = _total_from_over25(hit25) if hit25 is not None else (
            _total_from_over15(hit15) if hit15 is not None else None)
        if mu_hit is not None:
            base = sum(v[0] + v[1] for v in sources.values()) / len(sources)
            scale = clamp(mu_hit / max(0.6, base), 0.75, 1.35)
            ref = _weighted_lambda(sources)
            sources["O/U hit-rates"] = (ref[0] * scale, ref[1] * scale, 0.12, 0)

    if not sources:
        # No granular source survived. `analyze_fixture` rejects this fixture on
        # `source_count == 0` (NO_GRANULAR, v4.1: never price off the league
        # prior alone), so these lambdas are diagnostics for the selftest and for
        # direct readers, never a shipped price.
        #
        # Routed through the SAME market helper as the populated branch, with the
        # source list empty. That is not a no-op under `ORACLE_LAMBDA_BASE=market`:
        # with zero stats the tilt weight is zero, so the lambdas become the pure
        # market fit. It is uniform on purpose - a fixture reporting
        # `lambdaBase: "market"` must always be reporting market lambdas, or the
        # key means two different things depending on which branch built it.
        base = _apply_market_base(half_mu * HFA, half_mu, {}, markets, base_mode)
        return {
            "lh": base["lh"], "la": base["la"], "sources": {}, "agreement": 0.0,
            "mu": base["lh"] + base["la"], "ht_share": HT_SHARE_DEFAULT,
            "venue_split_used": False,
            "has_real_xg": False, "source_count": 0,
            "trim_excluded": len(_trim.get("excluded", [])),
            "trim_flagged": len(_trim.get("flagged", [])),
            "outlier_affected": bool(_trim.get("affected")),
            "outlier_reason": _trim.get("affected_reason"),
            **base["diag"],
        }

    lh, la = _weighted_lambda(sources)
    # [P1 §1.4 bug 3 -- "Double HFA", was :402-404]
    #
    # REMOVED:
    #     if not (venue_home_used and venue_away_used):
    #         lh *= HFA
    #         la /= HFA
    #
    # Every HFA-bearing source already applies it inside `attack_defence` --
    # S2, S3 and S5 are all called with `HFA` for the home side and `1/HFA` for
    # the away side. When the venue split was unavailable the blend was scaled
    # by HFA a SECOND time, making the effective factor HFA**2 = 1.21 on home
    # (and 1/1.21 on away).
    #
    # "Home teams score about 10% more" became "about 21% more". This was a
    # one-directional systematic bias -- it always pushed the model toward
    # the home side -- landing on exactly the fixtures (no venue split) most
    # likely to be priced from thin data.
    #
    # S1 (venue-split recent goals) is the one source passed `1.0`, because it
    # IS the venue split and must not be adjusted. The branch is now simply
    # gone: if a venue split existed, S1 carries no HFA and no post-blend
    # adjustment is wanted; if it did not, every source already carries HFA
    # exactly once. The condition that selected this scaling was itself the
    # bug, not a missing feature.
    lh, la = clamp(lh, 0.15, 4.6), clamp(la, 0.15, 4.6)
    agreement = 1.0 - clamp(stdev([v[0] + v[1] for v in sources.values()]) / 0.90, 0.0, 1.0)

    shares: list[float] = []
    for k in ("home", "away"):
        d = sc.get(k) or {}
        h1, full = num(d.get("goals_1h_avg")), num(d.get("scored_avg"))
        if h1 is not None and full and full > 0.3:
            shares.append(clamp(h1 / full, 0.25, 0.60))
        p15 = num((ou.get(k) or {}).get("ht_over15_pct")) if sources else None
        if p15 is not None:
            shares.append(clamp(_total_from_over15(p15) / max(0.6, LEAGUE_MU), 0.25, 0.60))
    ht_share = mean(shares) if shares else HT_SHARE_DEFAULT

    # [2026-10-05 plan Phase 2] `ORACLE_LAMBDA_BASE=market` swaps the BASE of
    # lh/la for the market fit, tilting it toward the stats ensemble by at most
    # ±10% in log space. Everything else on this dict is unchanged: `sources`,
    # `agreement`, `has_real_xg` and the trim flags all still describe the stats
    # ensemble, because that ensemble is still what produced `lamStats`, and a
    # consumer reading `has_real_xg` is asking about the stats side.
    base = _apply_market_base(lh, la, sources, markets, base_mode)
    lh, la = base["lh"], base["la"]

    return {
        "lh": lh, "la": la, "sources": sources, "agreement": agreement, "mu": lh + la,
        "ht_share": clamp(ht_share, 0.36, 0.56), **base["diag"],
        "venue_split_used": bool(venue_home_used and venue_away_used),
        "has_real_xg": "xG attack x defence" in sources,
        "source_count": len(sources),
        "trim_excluded": len(_trim.get("excluded", [])),
        "trim_flagged": len(_trim.get("flagged", [])),
        "outlier_affected": bool(_trim.get("affected")),
        "outlier_reason": _trim.get("affected_reason"),
        **base["diag"],
    }


# ---------------------------------------------------------------------------
# joint scoreline grid + marginals
# ---------------------------------------------------------------------------
class Grid:
    """One fixture's single joint distribution over (1H home, 1H away, 2H home,
    2H away) goals. Every market family is priced off this object so all quotes
    share the same underlying lambdas."""

    __slots__ = ("cells", "ft", "h1", "h2", "htft", "lh", "la", "ht_share", "maxg", "rho")

    def __init__(self, lh: float, la: float, ht_share: float, rho: float = RHO):
        self.lh, self.la, self.ht_share, self.rho = lh, la, ht_share, rho
        p1h = poisson_pmf(lh * ht_share)
        p1a = poisson_pmf(la * ht_share)
        p2h = poisson_pmf(lh * (1 - ht_share))
        p2a = poisson_pmf(la * (1 - ht_share))
        cells: list[tuple[int, int, int, int, float]] = []
        tot = 0.0
        for h1, ph1 in enumerate(p1h):
            for a1, pa1 in enumerate(p1a):
                b = ph1 * pa1
                if b <= 0:
                    continue
                for h2, ph2 in enumerate(p2h):
                    for a2, pa2 in enumerate(p2a):
                        w = b * ph2 * pa2 * dc_tau(h1 + h2, a1 + a2, lh, la, self.rho)
                        if w > 0:
                            cells.append((h1, a1, h2, a2, w))
                            tot += w
        self.cells = [(h1, a1, h2, a2, w / tot) for h1, a1, h2, a2, w in cells]

        ft: dict[tuple[int, int], float] = {}
        h1d: dict[tuple[int, int], float] = {}
        h2d: dict[tuple[int, int], float] = {}
        htft: dict[tuple[int, int, int, int], float] = {}
        for hh1, aa1, hh2, aa2, w in self.cells:
            ft[(hh1 + hh2, aa1 + aa2)] = ft.get((hh1 + hh2, aa1 + aa2), 0.0) + w
            h1d[(hh1, aa1)] = h1d.get((hh1, aa1), 0.0) + w
            h2d[(hh2, aa2)] = h2d.get((hh2, aa2), 0.0) + w
            r1 = 0 if hh1 > aa1 else (1 if hh1 == aa1 else 2)
            r2 = 0 if (hh1 + hh2) > (aa1 + aa2) else (1 if (hh1 + hh2) == (aa1 + aa2) else 2)
            htft[(r1, r2)] = htft.get((r1, r2), 0.0) + w
        self.ft, self.h1, self.h2, self.htft = ft, h1d, h2d, htft
        self.maxg = max(max(k) for k in ft) if ft else 0


def build_grid(lams: dict) -> Grid:
    return Grid(lams["lh"], lams["la"], lams["ht_share"], lams.get("rho", RHO))


# ---- generic grid queries -------------------------------------------------
def _sel(grid: dict, fn) -> float:
    return sum(p for k, p in grid.items() if fn(k))


def res(g: dict) -> dict[int, float]:
    """Result probabilities on a (home, away) grid: 0=home, 1=draw, 2=away."""
    out = [0.0, 0.0, 0.0]
    for (i, j), p in g.items():
        out[0 if i > j else (1 if i == j else 2)] += p
    return {0: out[0], 1: out[1], 2: out[2]}


def dc_home_lambda(ft: dict) -> float:
    """Pure Dixon-Coles home expectation: E[home goals] off the DC joint grid
    (TS ``info.lHDc`` = ``expectedGoals(mat, "home")``). The grid's rho
    shifts the marginal means off the input lambdas; the A12 disagreement
    signal reads that shift against the blended ``lam_h``. Empty grid -> 0.0
    (never guessed)."""
    tot = sum(ft.values())
    if not tot:
        return 0.0
    return sum(h * p for (h, _a), p in ft.items()) / tot


def _quarter_legs(line: float) -> tuple[float, float] | None:
    """(lower, upper) half-stake legs of a quarter line (1.75 -> 1.5, 2.0), else None."""
    frac = abs(line - math.floor(line))
    if abs(frac - 0.25) < 1e-9 or abs(frac - 0.75) < 1e-9:
        return line - 0.25, line + 0.25
    return None


def _split(fn, line: float) -> tuple[float, float, float] | None:
    """[2026-10-04 F] A quarter line settles as two half stakes (TS
    `marketProbFromLambda`: over175 = 0.5*tLeg(1.5) + 0.5*tLeg(2)). Returned in
    the (win, lose, push) units ``ev_of`` reads: a half-won/half-refunded
    outcome is 1/2 win + 1/2 push, so EV and the TS half-weighted p agree.
    Without this, Over 1.75 was priced as Over 1.5 (a 2-goal game a FULL win)."""
    legs = _quarter_legs(line)
    if legs is None:
        return None
    a, b = fn(legs[0]), fn(legs[1])
    return 0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]), 0.5 * (a[2] + b[2])


def tot_ou(g: dict, line: float) -> tuple[float, float, float]:
    """Over/Under for total goals on a grid -> (over, under, push). Quarter
    lines are the half-stake split of their two neighbouring legs."""
    q = _split(lambda ln: tot_ou(g, ln), line)
    if q is not None:
        return q
    over = under = push = 0.0
    for (i, j), p in g.items():
        t = i + j
        if abs(line - round(line)) < 1e-9 and t == int(line):
            push += p
        elif t > line:
            over += p
        else:
            under += p
    return over, under, push


def team_ou(g: dict, side: int, line: float) -> tuple[float, float, float]:
    """Over/Under for one team's goals on a grid; side 0=home, 1=away.
    Quarter lines split like ``tot_ou``."""
    q = _split(lambda ln: team_ou(g, side, ln), line)
    if q is not None:
        return q
    over = under = push = 0.0
    for k, p in g.items():
        v = k[side]
        if abs(line - round(line)) < 1e-9 and v == int(line):
            push += p
        elif v > line:
            over += p
        else:
            under += p
    return over, under, push


def hcp2(g: dict, home_hcp: float, side: str) -> tuple[float, float]:
    """Two-way handicap: home handicap applied, returns (win, push) for `side`."""
    win = push = 0.0
    for (i, j), p in g.items():
        adj = (i + home_hcp) - j
        if abs(adj) < 1e-9:
            push += p
        elif (adj > 0) == (side == "home"):
            win += p
    return win, push


def hcp3(g: dict, home_hcp: float, away_hcp: float) -> tuple[float, float, float]:
    out = [0.0, 0.0, 0.0]
    for (i, j), p in g.items():
        adj = (i + home_hcp) - (j + away_hcp)
        out[0 if adj > 0 else (1 if abs(adj) < 1e-9 else 2)] += p
    return out[0], out[1], out[2]


def btts(g: dict) -> tuple[float, float]:
    yes = sum(p for (i, j), p in g.items() if i >= 1 and j >= 1)
    return yes, 1.0 - yes


def clean_sheet(g: dict, side: str) -> float:
    """P(team keeps a clean sheet)."""
    idx = 1 if side == "home" else 0
    return sum(p for k, p in g.items() if k[idx] == 0)


def win_to_nil(g: dict, side: str) -> float:
    home = side == "home"
    tot_ = 0.0
    for (i, j), p in g.items():
        if home and i > j and j == 0:
            tot_ += p
        if not home and j > i and i == 0:
            tot_ += p
    return tot_


# ---------------------------------------------------------------------------
# corners / cards sub-models (separate granular stat families)
# ---------------------------------------------------------------------------
def corner_model(ev: dict) -> dict:
    """Team corner lambdas from recentCorners / recentCornersAgainst /
    possessionValue.corners_avg, cross-checked against shot volume."""
    stats = ev.get("stats") or {}
    rc = stats.get("recentCorners") or {}
    rca = stats.get("recentCornersAgainst") or {}
    pv = stats.get("possessionValue") or {}

    def team_lam(side: str) -> tuple[float | None, int]:
        s = "home" if side == "home" else "away"
        o = "away" if side == "home" else "home"
        parts: list[float] = []
        n = 0
        for_val, against_opp = num(rc.get(s)), num(rca.get(o))
        if for_val is not None and against_opp is not None:
            # own corners for + opponent's corners conceded, averaged
            parts.append((for_val + against_opp) / 2.0)
            n += 1
        elif for_val is not None:
            parts.append(for_val)
        elif against_opp is not None:
            parts.append(against_opp)
        season = num((pv.get(s) or {}).get("corners_avg"))
        if season is not None:
            parts.append(season)
        if not parts:
            return None, 0
        return mean(parts), len(parts)

    lh, nh = team_lam("home")
    la, na = team_lam("away")
    have = lh is not None and la is not None
    if not have:
        total = CORNER_MU
        share = 0.53
        lh = lh if lh is not None else total * share
        la = la if la is not None else total * (1 - share)
    # shots proxy only as a sanity flag
    shots = {}
    for s in ("home", "away"):
        d = pv.get(s) or {}
        vals = [num(d.get(k)) for k in ("shots_on_target_avg", "shots_off_target_avg", "shots_blocked_avg")]
        vals = [v for v in vals if v is not None]
        shots[s] = sum(vals) if vals else None
    return {
        "lh": clamp(lh, 1.0, 12.0),
        "la": clamp(la, 1.0, 12.0),
        "n_evidence": nh + na,
        "shots": shots,
        "have_recent": bool(rc.get("home") is not None or rc.get("away") is not None),
    }


def cards_model(ev: dict) -> dict:
    """Card lambdas from the disciplinary block (+ referee assignment when
    present). Falls back to the league prior."""
    stats = ev.get("stats") or {}
    disc = stats.get("disciplinary") or {}
    vals = []
    for s in ("home", "away"):
        d = disc.get(s) or {}
        y, r = num(d.get("yellow_avg")), num(d.get("red_avg"))
        if y is None and r is None:
            continue
        vals.append((y or 0.0) + (r or 0.0))
    ref = ev.get("referee") or {}
    ref_cards = None
    if isinstance(ref, dict):
        for k in ("cards_per_game", "cards_avg", "yellow_avg", "avg_cards"):
            ref_cards = num(ref.get(k))
            if ref_cards is not None:
                break
    lam_total = None
    n_ev = len(vals)
    if vals:
        lam_total = max(1.6, sum(vals))
    if ref_cards is not None and lam_total is not None:
        lam_total = 0.65 * lam_total + 0.35 * ref_cards
    elif ref_cards is not None:
        lam_total = ref_cards
    if lam_total is None:
        lam_total = CARDS_MU
    # [P1 §1.4 bug 9 -- "cards per team are halved", was :652]
    #
    # `per_team` was `[(v / max(1, len(vals))) ...]`. But `vals` holds each
    # team's OWN per-game card average, already per-team. Dividing by the
    # number of teams divided a per-team quantity by a pair count, halving it.
    #
    # This compounded with the total: `lam_total` is the sum of `vals` (correct),
    # while `per_team` was half of `vals` (wrong). The two disagreed by exactly
    # 2x on every fixture with disciplinary data, so whichever consumer used
    # `per_team` saw half the cards the total implied.
    #
    # With no evidence, the fallback is the league total split evenly -- the
    # one case where dividing by 2 is right, because CARDS_MU is a MATCH total.
    per_team = list(vals) if vals else [CARDS_MU / 2, CARDS_MU / 2]
    return {
        "lam_total": clamp(lam_total, 1.6, 8.5),
        "per_team": per_team,
        "n_evidence": n_ev,
        "referee": ref_cards,
    }


# ---------------------------------------------------------------------------
# market math helpers
# ---------------------------------------------------------------------------
def implied(odds: float) -> float:
    return 1.0 / odds if odds and odds > 1.0 else 0.0


def devig(odds_list: list[float]) -> tuple[list[float], float]:
    """Multiplicative de-vig. Returns (fair probs, overround)."""
    imps = [implied(o) for o in odds_list]
    s = sum(imps)
    if s <= 0:
        return [0.0] * len(imps), 0.0
    return [i / s for i in imps], s


def ev_of(p_win: float, p_push: float, odds: float) -> float:
    """Expected value per unit stake including push refunds."""
    p_lose = max(0.0, 1.0 - p_win - p_push)
    return p_win * (odds - 1.0) + p_push * 0.0 - p_lose


def stability(grid_fn, lams: dict) -> float:
    """Forecast stability: mean |dp| of headline markets when lambda +/-0.25."""
    base = {}
    for name, fn in _STABILITY_MARKETS:
        base[name] = fn(grid_fn(lams))
    deltas = []
    for dh, da in ((0.25, 0.0), (-0.25, 0.0), (0.0, 0.25), (0.0, -0.25)):
        alt = dict(lams)
        alt["lh"] = clamp(lams["lh"] + dh, 0.15, 4.6)
        alt["la"] = clamp(lams["la"] + da, 0.15, 4.6)
        g = grid_fn(alt)
        for name, fn in _STABILITY_MARKETS:
            deltas.append(abs(fn(g) - base[name]))
    return mean(deltas) or 0.0


def _p_over25(g: Grid) -> float:
    return tot_ou(g.ft, 2.5)[0]


def _p_btts(g: Grid) -> float:
    return btts(g.ft)[0]


def _p_homewin(g: Grid) -> float:
    return res(g.ft)[0]


_STABILITY_MARKETS = (
    ("o25", _p_over25),
    ("btts", _p_btts),
    ("1", _p_homewin),
)
