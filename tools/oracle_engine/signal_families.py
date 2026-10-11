"""[2026-10-08 WS4 §6] The ten independent signal families F1–F10.

One claim, ten families, ONE vote each (plan §6, independence rule P2)::

    F1 Home attack            F6 League base rate
    F2 Away attack            F7 Head-to-head
    F3 Home defence weakness  F8 Recent form (last 5)
    F4 Away defence weakness  F9 Half tendency
    F5 Venue splits           F10 Referee / weather / context

Each family reads ITS OWN data and reduces it to a single estimate ``p_f`` of
P(claim). The vote is mechanical: ``p_f >= FAMILY_SUPPORT_P (0.60) -> +1``,
``p_f <= FAMILY_CONTRA_P (0.40) -> -1``, otherwise 0; missing data -> 0 with the
evidence string ``"no data"``. ``c`` counts +1 votes, ``x`` counts -1 votes.
Every non-abstain evidence string carries the numbers it used (the §6
anti-hallucination law); a report must be able to re-derive the vote from the
string alone.

WHY THE VOTE IS A PROBABILITY AND NOT A THRESHOLD
    The plan's per-family table states two shapes. Rate families state
    probabilities (``P_over(L; home_scored + mu_t)``); directional families
    state gap thresholds ("home attack − mu_t ≥ +0.35 → favours home"). They
    are one rule read twice: the gap→p maps below are built so a family's
    stated threshold IS the 0.60/0.40 boundary — ``_p_favours(g, t)`` crosses
    0.60 exactly at ``g = t`` and 0.40 exactly at ``g = −t`` — so no vote can
    disagree with the plan's table. Draw-style claims go through ``_p_level``,
    whose bands reproduce ``evidence._result_vote``'s draw branch (support
    while |gap| ≤ t/2, contradiction at |gap| ≥ 2t).

    A family's p_f is often a LENS rather than the whole probability: F1 only
    knows the home side (its BTTS estimate is P(home scores)), F3 only the
    away side. That IS P2 — F1 and F2 can never emit the same p on a goals
    claim because they read different columns (attack×leak cross paths) — and
    the collective tally is the union of the lenses.

S1 SHRINK (``SMALL_SAMPLE_K = 4``): every team rate is shrunk BEFORE use via
    ``directive_model.shrink`` — ``(n·rate + 4·base)/(n + 4)`` toward the
    league base for that claim. One match at 100% is one observation.

F7 is a tie-breaker by plan: it may vote, but G5 needs
    ``c − [F7 voted +1] ≥ 2``. This module votes honestly and the ``families``
    list lets WS5's gate apply that subtraction; nothing here special-cases F7.

COMPOSITIONS (plan §6 special claims):
    ``no_draw``        = negation of the ``result(draw, win)`` votes.
    ``union(team, L)`` = per family: +1 if it voted +1 on EITHER sub-claim
                         (result(team) / goals(direction, L)) and −1 on
                         neither; −1 only if it voted −1 on BOTH; else 0.
    ``htft(a, b)``     = F9 votes the HT side, F1–F8/F10 the FT side; a family
                         supports only if every sub-claim it evaluates is +1
                         (single-side families reduce to their side vote).

``score_tally`` is the mode dispatcher: ``ORACLE_SELECTION_MODE=legacy`` runs
the pre-WS4 ``evidence.score_candidate`` eight-block tally (plus the neutral
``UNCOMPUTABLE_SIGNALS`` path for claim kinds the legacy scorer cannot
score — unreachable through the legacy claim table, which only yields the
three scored kinds, so that branch is defensive); directive mode runs the
families everywhere a tally is needed (``candidates.tally``, pivot side
agreement).

Pure: no I/O, no clock, no engine state. Reads no environment (the mode read
is one ``selection_mode()`` call inside ``score_tally``).
"""
from __future__ import annotations

import json
import math
from typing import Any, Callable

from .claims import UNCOMPUTABLE_SIGNALS, needs_signal_families
from .directive import (
    EMPIRICAL_MIN_N,
    FAMILY_CONTRA_P,
    FAMILY_SUPPORT_P,
    FH_SHARE_DEFAULT,
    MU_TEAM_FALLBACK,
    selection_mode,
)
from .directive_model import shrink
from .evidence import (
    FORM_POINTS_GAP,
    H2H_MIN_MEETINGS,
    H2H_WIN_SHARE_GAP,
    NEWS_NEG_GAP,
    RECENT_MIN_N,
    VENUE_MIN_N,
    VENUE_NET_GAP,
    _neg_availability,
    _num,
    _p_over_poisson,
    _points,
    base_over_rate,
    btts_claim,
    goals_claim,
    result_claim,
    score_candidate,
)
from .gates_policy import detect_high_stakes
from .oracle_indep_model import CARDS_MU, CORNER_MU
from .xg_source import is_proxy_xg_side

# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #

FAMILIES = ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10")

FAMILY_NAMES = {
    "F1": "Home attack",
    "F2": "Away attack",
    "F3": "Home defence weakness",
    "F4": "Away defence weakness",
    "F5": "Venue splits",
    "F6": "League base rate",
    "F7": "Head-to-head",
    "F8": "Recent form (last 5)",
    "F9": "Half tendency",
    "F10": "Referee / weather / context",
}

__all__ = [
    "FAMILIES",
    "FAMILY_NAMES",
    "score_families",
    "empirical_rate",
    "score_tally",
]

# --------------------------------------------------------------------------- #
# family-local thresholds — plan WS4 §6 table (state plan, cite plan)
# --------------------------------------------------------------------------- #

#: F1/F2 attack bar: ``attack − mu_team ≥ ±0.35`` favours a side.
ATTACK_GAP = 0.35
#: F3/F4 defence bar: ``conceded − mu_team ≥ ±0.35`` favours a side.
DEFENCE_GAP = 0.35
#: F10 rest bar: a rest-day difference of 3+ favours the rested side.
REST_GAP = 3.0
#: F10 goals/corners weather: adverse keywords stamp the probability bands.
WEATHER_MARKERS = ("rain", "wind", "snow")
#: F10 cards referee bars: ≥ 4.5 books the over, ≤ 3.5 the under.
REFEREE_OVER, REFEREE_UNDER = 4.5, 3.5
#: The directional stamps the referee/derby/weather rules land on. They sit
#: strictly inside the vote bands (0.65 → +1, 0.35 → −1) because the plan
#: states them as direct votes ("→ +1 over"), not as calibrations.
_STAMP_FOR, _STAMP_AGAINST = 0.65, 0.35

#: Season over-rates usable on a goals claim (the only lines the sidecar
#: carries), and the half-time equivalents for F9.
_RATE_PCT_KEYS = {1.5: "over15_pct", 2.5: "over25_pct", 3.5: "over35_pct"}
_HALF_PCT_KEYS = {0.5: "ht_over05_pct", 1.5: "ht_over15_pct"}
#: ``ev.referee`` card-average keys, same order as
#: ``oracle_indep_model.cards_model`` reads them.
_REF_CARD_KEYS = ("cards_per_game", "cards_avg", "yellow_avg", "avg_cards")


# --------------------------------------------------------------------------- #
# gap → probability maps (the two shapes the plan's table is written in)
# --------------------------------------------------------------------------- #
def _p_favours(gap: float, thr: float) -> float:
    """Signed gap → P(claim), with the vote bands EXACTLY at ``±thr``.

    ``gap`` is oriented so positive favours the claim. The plan states this
    family's rule as "gap ≥ +thr → favours the claim / ≤ −thr → favours the
    opposite"; the map is piecewise linear through ``(thr, 0.60)``,
    ``(0, 0.50)``, ``(−thr, 0.40)`` so ``_vote`` reproduces that table line
    for line, and extrapolates outside (a twice-the-bar gap reads 1.00/0.00).
    """
    if gap >= thr:
        return min(1.0, 0.6 + 0.4 * (gap - thr) / thr)
    if gap <= -thr:
        return max(0.0, 0.4 + 0.4 * (gap + thr) / thr)
    return 0.5 + 0.1 * (gap / thr)


def _p_level(gap: float, thr: float) -> float:
    """|gap| → P(DRAW-style claim): support while level, contradiction when
    one side runs away. Bands reproduce ``evidence._result_vote``'s draw
    branch — +1 while ``|gap| ≤ thr/2``, −1 from ``|gap| ≥ 2·thr``, neutral
    between — expressed as a probability crossing 0.60/0.40 at those edges.
    """
    a = abs(gap)
    if a <= 0.5 * thr:
        return 0.6 + 0.1 * (0.5 * thr - a) / (0.5 * thr)
    if a < 2.0 * thr:
        return 0.6 - 0.2 * (a - 0.5 * thr) / (1.5 * thr)
    return max(0.0, 0.4 - 0.4 * (a - 2.0 * thr) / (2.0 * thr))


def _gap_p(gap: float | None, thr: float, claim: dict, favours: str) -> float | None:
    """Orient a family's raw gap to the claim, then map it to p.

    ``favours`` is the side the raw gap supports when positive (most families
    compute a home-favoured gap; F3/F4 compute an away-favoured one). Draw
    claims ignore direction and use levelness — the plan's "draw/no_draw use
    |·|" — via :func:`_p_level`.
    """
    if gap is None:
        return None
    if claim.get("side") == "draw":
        return _p_level(gap, thr)
    return _p_favours(gap if claim.get("side") == favours else -gap, thr)


def _vote(p: float | None) -> int:
    if p is None:
        return 0
    if p >= FAMILY_SUPPORT_P:
        return 1
    if p <= FAMILY_CONTRA_P:
        return -1
    return 0


def _flip(p: float | None, claim: dict) -> float | None:
    """Point a positive-direction estimate (P(over)/P(yes)) at the claim's
    side. Under/No claims take the complement."""
    if p is None:
        return None
    return 1.0 - p if claim.get("side") in ("under", "no") else p


def _mean(xs: list[float | None]) -> float | None:
    vals = [x for x in xs if x is not None]
    return sum(vals) / len(vals) if vals else None


def _p_over(line: float, mu: float) -> float:
    """P(total > line) at mean ``mu`` — the shared settlement-unit Poisson
    (plan WS4: reuse ``evidence._p_over_poisson``, never re-derive)."""
    return _p_over_poisson(line, mu)


def _exp_neg(mu: float) -> float:
    """P(a team scores) = 1 − e^(−mu) at rate ``mu`` (Poisson, one team)."""
    return 1.0 - math.exp(-mu)


# --------------------------------------------------------------------------- #
# fixture context — every number any family may read, extracted ONCE
# --------------------------------------------------------------------------- #
def _rows(st: dict, team: str, venue: str | None) -> list[dict]:
    """``recentMatchDetails.<team>`` rows with numeric gf/ga, optionally
    filtered to a venue (``"home"``/``"away"``)."""
    out = []
    for m in ((st.get("recentMatchDetails") or {}).get(team) or []):
        if venue and str(m.get("venue") or "").strip().lower() != venue:
            continue
        if _num(m.get("gf")) is None or _num(m.get("ga")) is None:
            continue
        out.append(m)
    return out


def _dedupe(rows: list[dict]) -> list[dict]:
    """Drop the mirrored copy of a MUTUAL meeting: the sidecar lists it once
    from each team's perspective (gf/ga swapped), and a pooled hit-rate must
    count it once. Key = date + orientation-free score shape. Two different
    fixtures colliding would need the same date, total, margin and HT sum —
    accepted risk, recorded here rather than left implicit."""
    seen: set = set()
    out: list[dict] = []
    for r in rows:
        gf, ga = _num(r.get("gf")) or 0.0, _num(r.get("ga")) or 0.0
        key = (str(r.get("date") or ""), round(gf + ga, 3), round(abs(gf - ga), 3))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def _team_n(st: dict, team: str, rows: list[dict]) -> float:
    """Sample size behind a team's season rates: ``scoringConceding.matches``,
    else ``standings.played``, else the row count."""
    sc = (st.get("scoringConceding") or {}).get(team) or {}
    n = _num(sc.get("matches"))
    if n:
        return n
    n = _num(((st.get("standings") or {}).get(team) or {}).get("played"))
    if n:
        return n
    return float(len(rows))


def _ht_total(r: dict) -> float | None:
    hg, ag = _num(r.get("htGf")), _num(r.get("htGa"))
    return None if hg is None or ag is None else hg + ag


def _sh_total(r: dict) -> float | None:
    """Second-half total: ``(gf − htGf) + (ga − htGa)`` — same arithmetic
    ``gates_protocol`` validates; impossible rows (HT > FT) return None."""
    g, c = _num(r.get("gf")), _num(r.get("ga"))
    hg, ag = _num(r.get("htGf")), _num(r.get("htGa"))
    if None in (g, c, hg, ag) or g < hg or c < ag:
        return None
    return (g - hg) + (c - ag)


def _won_a_half(r: dict) -> bool | None:
    """Did THIS row's team win at least one half? ``None`` without an HT box
    (the SH leg cannot be derived)."""
    hg, ag = _num(r.get("htGf")), _num(r.get("htGa"))
    g, c = _num(r.get("gf")), _num(r.get("ga"))
    if None in (hg, ag, g, c) or g < hg or c < ag:
        return None
    return (hg > ag) or ((g - hg) > (c - ag))


def _context(ev: dict, *, lam_h: float | None, lam_a: float | None,
             mu_team: float, league_corners_mu: float) -> dict:
    """One pass over the sidecar; every input any family may read.

    Shrink (S1) happens HERE, once, on every team rate — so no family can
    read a raw 1-match rate by accident. ``leagueGoalsMu`` (stamped by
    run.py) is the league goals-per-MATCH; when absent the global fallback
    ``2 × mu_team`` is the same number the lambda chain would have used.
    """
    ev = ev or {}
    st = ev.get("stats") or {}
    mu = float(mu_team)
    lg_raw = _num(ev.get("leagueGoalsMu"))
    lg = float(lg_raw) if lg_raw and lg_raw > 0 else 2.0 * mu
    ctx: dict[str, Any] = {
        "ev": ev, "st": st, "mu": mu, "lg": lg, "share": FH_SHARE_DEFAULT,
        "lam_h": lam_h, "lam_a": lam_a,
        "lc_mu": float(league_corners_mu), "cards_mu": float(CARDS_MU),
    }
    rows = {t: _rows(st, t, None) for t in ("home", "away")}
    ctx["rows"] = rows
    ctx["venue_rows"] = {"home": _rows(st, "home", "home"),
                         "away": _rows(st, "away", "away")}
    ctx["rows_pooled"] = _dedupe(rows["home"] + rows["away"])

    sc_all = st.get("scoringConceding") or {}
    goals_all = st.get("goals") or {}
    ou_all = st.get("overunder") or {}
    xg_all = ev.get("xg") or {}
    table = st.get("standings") or {}
    for team in ("home", "away"):
        sc = sc_all.get(team) or {}
        g = goals_all.get(team) or {}
        n = _team_n(st, team, rows[team])
        scored = _num(g.get("avg_scored"))
        if scored is None:
            scored = _num(sc.get("scored_avg"))
        conceded = _num(g.get("avg_conceded"))
        if conceded is None:
            conceded = _num(sc.get("conceded_avg"))
        xg_side = xg_all.get(team)
        real = isinstance(xg_side, dict) and not is_proxy_xg_side(xg_side)
        xgf = _num(xg_side.get("xgf")) if real else None
        xga = _num(xg_side.get("xga")) if real else None
        scored_s = shrink(scored, n, mu) if scored is not None else None
        conceded_s = shrink(conceded, n, mu) if conceded is not None else None
        xgf_s = shrink(xgf, n, mu) if xgf is not None else None
        xga_s = shrink(xga, n, mu) if xga is not None else None
        ctx[f"n_{team}"] = n
        ctx[f"scored_{team}"], ctx[f"scored_s_{team}"] = scored, scored_s
        ctx[f"conceded_{team}"], ctx[f"conceded_s_{team}"] = conceded, conceded_s
        ctx[f"xgf_{team}"], ctx[f"xga_{team}"] = xgf, xga
        # the plan's blended lenses: season rate + real xG, both shrunk first
        ctx[f"attack_{team}"] = _mean([scored_s, xgf_s])
        ctx[f"leak_{team}"] = _mean([conceded_s, xga_s])
        # P(this team scores): the 1−fts_rate leg shrunk toward 1−e^(−mu);
        # the Poisson leg 1−e^(−attack) is derived at use.
        fts = _num(sc.get("failed_to_score_rate"))
        ctx[f"p_score_rate_{team}"] = (
            shrink(1.0 - fts, n, _exp_neg(mu)) if fts is not None else None)
        cs = _num(sc.get("clean_sheet_rate"))
        # [2026-10-08 WS4 review] The base for a CLEAN-SHEET rate is
        # P(concede nothing) = e^(−mu), NOT 1−e^(−mu). Shrinking cs toward
        # P(team scores) pushed every clean-sheet rate UP toward ~0.77 at the
        # global prior, which reads "most games are shutouts" and drags
        # ``1 − cs`` (F3/F4's P(other scores)) down toward 0.23 — a defence
        # made to look leak-proof by the prior alone. The mirror above
        # (``p_score_rate``, base 1−e^(−mu)) is correct because 1−fts IS
        # P(team scores).
        ctx[f"cs_rate_{team}"] = shrink(cs, n, math.exp(-mu)) if cs is not None else None
        ou = ou_all.get(team) or {}
        ctx[f"ou_{team}"] = {ln: _num(ou.get(k)) for ln, k in _RATE_PCT_KEYS.items()}
        ctx[f"ht_pct_{team}"] = {ln: _num(ou.get(k)) for ln, k in _HALF_PCT_KEYS.items()}
        ctx[f"h1_avg_{team}"] = _num(sc.get("goals_1h_avg"))
        ctx[f"h1s_rate_{team}"] = _num(sc.get("scoring_1h_rate"))
        pv = (st.get("possessionValue") or {}).get(team) or {}
        ctx[f"corners_avg_{team}"] = _num(pv.get("corners_avg"))
        ctx[f"sot_{team}"] = _num(pv.get("shots_on_target_avg"))
        ctx[f"rc_{team}"] = _num((st.get("recentCorners") or {}).get(team))
        ctx[f"rca_{team}"] = _num((st.get("recentCornersAgainst") or {}).get(team))
        disc = (st.get("disciplinary") or {}).get(team) or {}
        ctx[f"cards_avg_{team}"] = _num(disc.get("total_avg"))
        form = (st.get("form") or {}).get(team) or {}
        ctx[f"last5_{team}"] = str(form.get("last5") or "")
        ctx[f"pts_{team}"] = _points(form.get("last5"))
        ctx[f"pos_{team}"] = _num((table.get(team) or {}).get("pos"))

    # --- fixture-level context (F7/F10) ------------------------------------
    meetings = []
    for m in ((st.get("h2h") or {}).get("matches") or []):
        hg, ag = _num(m.get("home_goals")), _num(m.get("away_goals"))
        if hg is None or ag is None:
            continue
        meetings.append((str(m.get("home_team") or "").strip().lower(), hg, ag))
    ctx["h2h"] = meetings
    ctx["home_name"] = str(ev.get("home") or "").strip().lower()
    ctx["away_name"] = str(ev.get("away") or "").strip().lower()
    news = ev.get("newsIntel") or {}
    ctx["news_h"] = (_neg_availability(news.get("home"))
                     if isinstance(news, dict) and "home" in news else None)
    ctx["news_a"] = (_neg_availability(news.get("away"))
                     if isinstance(news, dict) and "away" in news else None)
    cong = st.get("congestion") or {}
    ctx["rest_h"] = _num((cong.get("home") or {}).get("rest_days"))
    ctx["rest_a"] = _num((cong.get("away") or {}).get("rest_days"))
    weather = ev.get("weather")
    wtext = json.dumps(weather, default=str).lower() if weather else ""
    ctx["weather_present"] = weather is not None
    ctx["weather"] = [k for k in WEATHER_MARKERS if k in wtext]
    ref = ev.get("referee")
    ref_cards = None
    if isinstance(ref, dict):
        for k in _REF_CARD_KEYS:
            ref_cards = _num(ref.get(k))
            if ref_cards is not None:
                break
    ctx["ref_cards"] = ref_cards
    high = detect_high_stakes(str(ev.get("home") or ""),
                              str(ev.get("away") or ""), st.get("standings"))
    ctx["derby"] = bool(high.get("high_stakes"))
    ctx["derby_reason"] = high.get("reason")
    return ctx


# --------------------------------------------------------------------------- #
# shared cell helpers
# --------------------------------------------------------------------------- #
def _fmt(v: float | None, spec: str = "{:.2f}") -> str:
    return spec.format(v) if v is not None else "n/a"


#: The "greater than a line" predicate the hit-rate helper defaults to. Kept
#: named so the under branch (``lambda v, l: v < l``) reads as its mirror.
def _GT(value: float, line: float) -> bool:
    return value > line


def _hit_rate(rows: list, extract, pred, line: float) -> tuple[int, int]:
    """``(hits, n_usable)`` over ``rows`` — every row whose extracted value is
    a number is a trial, so a half-missing column shrinks ``n`` instead of
    silently counting the gap as a miss (the §6 anti-hallucination law applied
    to denominators as well as numerators)."""
    hits = usable = 0
    for r in rows:
        v = _num(extract(r))
        if v is None:
            continue
        usable += 1
        hits += int(bool(pred(v, line)))
    return hits, usable


# --------------------------------------------------------------------------- #
# F1 / F2 — home/away attack (the P2 mirror pair: different columns, never
# the same p on a goals claim)
# --------------------------------------------------------------------------- #
def _make_attack_family(side: str) -> Callable[[dict, dict], tuple[float | None, str, dict]]:
    fam = "F1" if side == "home" else "F2"

    def f(ctx: dict, claim: dict) -> tuple[float | None, str, dict]:
        kind = claim["kind"]
        atk, n = ctx[f"attack_{side}"], ctx[f"n_{side}"]
        scored, xgf = ctx[f"scored_{side}"], ctx[f"xgf_{side}"]

        if kind == "goals":
            if atk is None:
                return None, "no data", {}
            line = claim["line"]
            p1 = _p_over(line, atk + ctx["mu"])
            metrics: list[float | None] = [p1]
            bits = [f"{side} attack {atk:.2f} (scored {_fmt(scored)}, "
                    f"xG {_fmt(xgf)}, n={n:.0f}) + mu {ctx['mu']:.2f} "
                    f"-> P(O{line:g})={p1:.2f}"]
            pct = ctx[f"ou_{side}"].get(line)
            if pct is not None:
                base = base_over_rate(line, ctx["lg"])
                p2 = shrink(pct, n, base)
                metrics.append(p2)
                bits.append(f"O{line:g} pct {pct:.0%} -> shrunk {p2:.2f} "
                            f"(n={n:.0f}, base {base:.2f})")
            p = _mean(metrics)
            sot = ctx[f"sot_{side}"]
            if sot is not None:
                adj = 0.03 if sot > 4.5 else (-0.03 if sot < 3.0 else 0.0)
                if adj and p is not None:
                    p = min(1.0, max(0.0, p + adj))
                    bits.append(f"SOT {sot:.1f} {adj:+.2f}")
            p_f = _flip(p, claim)
            return p_f, "; ".join(bits) + f", p_f {p_f:.2f}", {"p_f": p_f}

        if kind == "team_goals":
            if claim["team"] != side:
                return None, f"abstain ({fam} covers the {side} side only)", {}
            if atk is None:
                return None, "no data", {}
            line = claim["line"]
            p = _p_over(line, atk)
            p_f = _flip(p, claim)
            return p_f, (f"{side} attack {atk:.2f} (scored {_fmt(scored)}, "
                        f"n={n:.0f}) -> P(O{line:g})={p:.2f}, p_f {p_f:.2f}"), {"p_f": p_f}

        if kind in ("result", "either_half"):
            if atk is None:
                return None, "no data", {}
            gap = atk - ctx["mu"]
            p = _gap_p(gap, ATTACK_GAP, claim, side)
            return p, (f"{side} attack {atk:.2f} - mu {ctx['mu']:.2f} = {gap:+.2f} "
                       f"(n={n:.0f}, bar ±{ATTACK_GAP}) -> p_f {p:.2f}"), {"gap": gap}

        if kind == "btts":
            metrics, bits = [], []
            rate = ctx[f"p_score_rate_{side}"]
            if rate is not None:
                metrics.append(rate)
                bits.append(f"1-fts_rate {rate:.2f} (n={n:.0f})")
            if atk is not None:
                m2 = _exp_neg(atk)
                metrics.append(m2)
                bits.append(f"1-e^-{atk:.2f} = {m2:.2f}")
            if not metrics:
                return None, "no data", {}
            p = _mean(metrics)
            p_f = p if claim["side"] == "yes" else 1.0 - p
            return p_f, (f"{side} P(score) {p:.2f}: " + ", ".join(bits)
                         + f", p_f {p_f:.2f}"), {"p_f": p_f}

        if kind == "half_goals":
            lam = ctx["lam_h"] if side == "home" else ctx["lam_a"]
            if lam is None:
                return None, "no data", {}
            share = ctx["share"] if claim["half"] == "fh" else 1.0 - ctx["share"]
            mu_h = lam * share
            p = _p_over(claim["line"], mu_h)
            p_f = _flip(p, claim)
            return p_f, (f"lam_{side[0]} {lam:.2f} x {share:.2f} = {mu_h:.2f} "
                        f"-> P(O{claim['line']:g})={p:.2f}, p_f {p_f:.2f}"), {"mu_half": mu_h}

        if kind == "corners":
            own = _mean([ctx[f"rc_{side}"], ctx[f"corners_avg_{side}"]])
            if own is None:
                return None, "no data", {}
            half_base = ctx["lc_mu"] / 2.0
            own_s = shrink(own, n, half_base)
            lam_c = own_s + half_base
            p = _p_over(claim["line"], lam_c)
            p_f = _flip(p, claim)
            return p_f, (f"{side} corners-for {own:.2f} -> shrunk {own_s:.2f} "
                         f"(n={n:.0f}) + league {half_base:.2f} = {lam_c:.2f} -> "
                         f"P(O{claim['line']:g})={p:.2f}, p_f {p_f:.2f}"), {"lambda": lam_c}

        if kind == "cards":
            total = ctx[f"cards_avg_{side}"]
            if total is None:
                return None, "no data", {}
            half_base = ctx["cards_mu"] / 2.0
            own_s = shrink(total, n, half_base)
            lam_k = own_s + half_base
            p = _p_over(claim["line"], lam_k)
            p_f = _flip(p, claim)
            return p_f, (f"{side} cards {total:.2f}/g -> shrunk {own_s:.2f} "
                         f"(n={n:.0f}) + {half_base:.2f} = {lam_k:.2f} -> "
                         f"P(O{claim['line']:g})={p:.2f}, p_f {p_f:.2f}"), {"lambda": lam_k}

        return None, f"abstain ({fam} has no {kind} input in plan \u00a76)", {}

    f.__name__ = f"family_{fam}"
    return f


_f1 = _make_attack_family("home")
_f2 = _make_attack_family("away")


# --------------------------------------------------------------------------- #
# F3 / F4 — home/away defence weakness (the leak lens; gap favours the
# OPPONENT, so the claim-side orientation flips)
# --------------------------------------------------------------------------- #
def _make_defence_family(side: str) -> Callable[[dict, dict], tuple[float | None, str, dict]]:
    fam = "F3" if side == "home" else "F4"
    # The plan states each defence bar as what home's/away's LEAK means for
    # the other team: "home conceded − mu ≥ +0.35 → favours away". So the
    # team_goals gate is the OTHER side (home's leak prices away's goals).
    score_team = "away" if side == "home" else "home"
    favour = "away" if side == "home" else "home"

    def f(ctx: dict, claim: dict) -> tuple[float | None, str, dict]:
        kind = claim["kind"]
        leak, n = ctx[f"leak_{side}"], ctx[f"n_{side}"]
        conceded, xga = ctx[f"conceded_{side}"], ctx[f"xga_{side}"]

        if kind == "goals":
            if leak is None:
                return None, "no data", {}
            line = claim["line"]
            p = _p_over(line, leak + ctx["mu"])
            p_f = _flip(p, claim)
            return p_f, (f"{side} concedes {leak:.2f} (raw {_fmt(conceded)}, "
                        f"xGA {_fmt(xga)}, n={n:.0f}) + mu {ctx['mu']:.2f} -> "
                        f"P(O{line:g})={p:.2f}, p_f {p_f:.2f}"), {"p_f": p_f}

        if kind == "team_goals":
            if claim["team"] != score_team:
                return None, f"abstain ({fam} speaks to {score_team}'s goals)", {}
            if leak is None:
                return None, "no data", {}
            line = claim["line"]
            p = _p_over(line, leak)
            p_f = _flip(p, claim)
            return p_f, (f"{side} leak {leak:.2f} (conceded {_fmt(conceded)}, "
                        f"n={n:.0f}) -> {score_team} P(O{line:g})={p:.2f}, "
                        f"p_f {p_f:.2f}"), {"p_f": p_f}

        if kind in ("result", "either_half"):
            if leak is None:
                return None, "no data", {}
            gap = leak - ctx["mu"]
            p = _gap_p(gap, DEFENCE_GAP, claim, favour)
            return p, (f"{side} concedes {leak:.2f} - mu {ctx['mu']:.2f} = "
                       f"{gap:+.2f} (n={n:.0f}, bar ±{DEFENCE_GAP}, favours "
                       f"{favour}) -> p_f {p:.2f}"), {"gap": gap}

        if kind == "btts":
            cs = ctx[f"cs_rate_{side}"]
            if cs is None:
                return None, "no data", {}
            p = 1.0 - cs
            p_f = p if claim["side"] == "yes" else 1.0 - p
            return p_f, (f"{side} clean-sheet {cs:.2f} (n={n:.0f}) -> "
                        f"P(other scores) {p:.2f}, p_f {p_f:.2f}"), {"p_f": p_f}

        if kind == "half_goals":
            if leak is None:
                return None, "no data", {}
            share = ctx["share"] if claim["half"] == "fh" else 1.0 - ctx["share"]
            mu_h = leak * share
            p = _p_over(claim["line"], mu_h)
            p_f = _flip(p, claim)
            return p_f, (f"{side} leak {leak:.2f} x {share:.2f} = {mu_h:.2f} -> "
                        f"P(O{claim['line']:g})={p:.2f}, p_f {p_f:.2f}"), {"mu_half": mu_h}

        if kind == "corners":
            against = ctx[f"rca_{side}"]
            if against is None:
                return None, "no data", {}
            half_base = ctx["lc_mu"] / 2.0
            against_s = shrink(against, n, half_base)
            lam_c = against_s + half_base
            p = _p_over(claim["line"], lam_c)
            p_f = _flip(p, claim)
            return p_f, (f"{side} corners-against {against:.2f} -> shrunk "
                         f"{against_s:.2f} (n={n:.0f}) + league {half_base:.2f} = "
                         f"{lam_c:.2f} -> P(O{claim['line']:g})={p:.2f}, "
                         f"p_f {p_f:.2f}"), {"lambda": lam_c}

        if kind in ("cards",):
            return None, f"abstain ({fam} has no card input in plan \u00a76)", {}
        return None, f"abstain ({fam} has no {kind} input in plan \u00a76)", {}

    f.__name__ = f"family_{fam}"
    return f


_f3 = _make_defence_family("home")
_f4 = _make_defence_family("away")


# --------------------------------------------------------------------------- #
# F5 — venue splits (home team's HOME rows pooled with the away team's AWAY
# rows; no venue corner/card data exists, so those cells abstain)
# --------------------------------------------------------------------------- #
def _f5(ctx: dict, claim: dict) -> tuple[float | None, str, dict]:
    kind = claim["kind"]
    vh, va = ctx["venue_rows"]["home"], ctx["venue_rows"]["away"]

    if kind in ("goals", "btts"):
        pooled = vh + va
        n = len(pooled)
        if n < 4:
            return None, "no data", {"n": n}
        if kind == "goals":
            line = claim["line"]
            hits, n_ok = _hit_rate(
                pooled, lambda r: (_num(r["gf"]) or 0.0) + (_num(r["ga"]) or 0.0),
                _GT, line)
            base = base_over_rate(line, ctx["lg"])
            rate = hits / n_ok if n_ok else 0.0
            p = shrink(rate, n_ok, base)
            p_f = _flip(p, claim)
            return p_f, (f"venue rows O{line:g} {hits}/{n_ok} = {rate:.0%} -> "
                        f"shrunk {p:.2f} (base {base:.2f}), p_f {p_f:.2f}"), {"n": n_ok}
        hits = sum(1 for r in pooled
                   if (_num(r["gf"]) or 0) >= 1 and (_num(r["ga"]) or 0) >= 1)
        base = (1.0 - math.exp(-ctx["mu"])) ** 2
        rate = hits / n
        p = shrink(rate, n, base)
        p_f = p if claim["side"] == "yes" else 1.0 - p
        return p_f, (f"venue BTTS {hits}/{n} = {rate:.0%} -> shrunk {p:.2f} "
                     f"(base {base:.2f}), p_f {p_f:.2f}"), {"n": n}

    if kind in ("result", "either_half"):
        if len(vh) < VENUE_MIN_N or len(va) < VENUE_MIN_N:
            return None, "no data", {"n": (len(vh), len(va))}
        nh = sum((_num(r["gf"]) or 0) - (_num(r["ga"]) or 0) for r in vh) / len(vh)
        na = sum((_num(r["gf"]) or 0) - (_num(r["ga"]) or 0) for r in va) / len(va)
        gap = nh - na
        p = _gap_p(gap, VENUE_NET_GAP, claim, "home")
        return p, (f"venue net home {nh:+.2f} (n={len(vh)}) v away {na:+.2f} "
                   f"(n={len(va)}) = {gap:+.2f} (bar ±{VENUE_NET_GAP}) -> "
                   f"p_f {p:.2f}"), {"gap": gap}

    if kind == "team_goals":
        rows = vh if claim["team"] == "home" else va
        if len(rows) < VENUE_MIN_N:
            return None, "no data", {"n": len(rows)}
        line = claim["line"]
        hits, n_ok = _hit_rate(rows, lambda r: _num(r["gf"]), _GT, line)
        base = _p_over(line, ctx["mu"])
        rate = hits / n_ok if n_ok else 0.0
        p = shrink(rate, n_ok, base)
        p_f = _flip(p, claim)
        return p_f, (f"{claim['team']} venue O{line:g} {hits}/{n_ok} = {rate:.0%} "
                    f"-> shrunk {p:.2f} (base {base:.2f}), p_f {p_f:.2f}"), {"n": n_ok}

    if kind == "half_goals":
        pooled = vh + va
        fh = claim["half"] == "fh"
        share = ctx["share"] if fh else 1.0 - ctx["share"]
        value = _ht_total if fh else _sh_total
        line = claim["line"]
        hits, n_ok = _hit_rate(pooled, value, _GT, line)
        if n_ok < 4:
            return None, "no data", {"n": n_ok}
        base = _p_over(line, ctx["lg"] * share)
        rate = hits / n_ok
        p = shrink(rate, n_ok, base)
        p_f = _flip(p, claim)
        return p_f, (f"venue {'FH' if fh else 'SH'} O{line:g} {hits}/{n_ok} = "
                    f"{rate:.0%} -> shrunk {p:.2f} (base {base:.2f}), "
                    f"p_f {p_f:.2f}"), {"n": n_ok}

    return None, f"abstain (F5 has no {kind} input in plan \u00a76)", {}


# --------------------------------------------------------------------------- #
# F6 — league base rate (a prior, not a fixture signal: it never votes on a
# result claim — HFA is not a fixture signal)
# --------------------------------------------------------------------------- #
def _f6(ctx: dict, claim: dict) -> tuple[float | None, str, dict]:
    kind = claim["kind"]
    if kind == "goals":
        p = _p_over(claim["line"], ctx["lg"])
        p_f = _flip(p, claim)
        return p_f, (f"league {ctx['lg']:.2f} gpg -> P(O{claim['line']:g})={p:.2f}, "
                    f"p_f {p_f:.2f}"), {"p_f": p_f}
    if kind == "btts":
        p = (1.0 - math.exp(-ctx["mu"])) ** 2
        p_f = p if claim["side"] == "yes" else 1.0 - p
        return p_f, f"league mu {ctx['mu']:.2f} each -> P(both)={p:.2f}, p_f {p_f:.2f}", \
            {"p_f": p_f}
    if kind == "team_goals":
        p = _p_over(claim["line"], ctx["mu"])
        p_f = _flip(p, claim)
        return p_f, (f"league mu {ctx['mu']:.2f} -> P(O{claim['line']:g})={p:.2f}, "
                    f"p_f {p_f:.2f}"), {"p_f": p_f}
    if kind == "half_goals":
        share = ctx["share"] if claim["half"] == "fh" else 1.0 - ctx["share"]
        mu_h = ctx["lg"] * share
        p = _p_over(claim["line"], mu_h)
        p_f = _flip(p, claim)
        return p_f, (f"league {ctx['lg']:.2f} x {share:.2f} = {mu_h:.2f} -> "
                    f"P(O{claim['line']:g})={p:.2f}, p_f {p_f:.2f}"), {"mu_half": mu_h}
    if kind == "corners":
        p = _p_over(claim["line"], ctx["lc_mu"])
        p_f = _flip(p, claim)
        return p_f, (f"league corners {ctx['lc_mu']:.2f} -> "
                    f"P(O{claim['line']:g})={p:.2f}, p_f {p_f:.2f}"), {"p_f": p_f}
    if kind == "cards":
        p = _p_over(claim["line"], ctx["cards_mu"])
        p_f = _flip(p, claim)
        return p_f, (f"league cards {ctx['cards_mu']:.2f} -> "
                    f"P(O{claim['line']:g})={p:.2f}, p_f {p_f:.2f}"), {"p_f": p_f}
    return None, (f"abstain (league base carries no fixture signal for {kind}; "
                  f"league {ctx['lg']:.2f} gpg)"), {}


# --------------------------------------------------------------------------- #
# F7 — head-to-head (a tie-breaker by plan: G5 needs c − F7_voted ≥ 2, which
# WS5 applies to this list; the vote itself is honest)
# --------------------------------------------------------------------------- #
def _f7(ctx: dict, claim: dict) -> tuple[float | None, str, dict]:
    kind = claim["kind"]
    meetings = ctx["h2h"]
    n = len(meetings)

    if kind in ("goals", "btts"):
        if n < H2H_MIN_MEETINGS:
            return None, "no data", {"n": n}
        if kind == "goals":
            line = claim["line"]
            hits, n_ok = _hit_rate(meetings, lambda m: m[1] + m[2], _GT, line)
            base = base_over_rate(line, ctx["lg"])
            rate = hits / n_ok if n_ok else 0.0
            p = shrink(rate, n_ok, base)
            p_f = _flip(p, claim)
            return p_f, (f"H2H O{line:g} {hits}/{n_ok} = {rate:.0%} -> shrunk "
                        f"{p:.2f} (base {base:.2f}), p_f {p_f:.2f}"), {"n": n_ok}
        hits = sum(1 for _, hg, ag in meetings if hg >= 1 and ag >= 1)
        base = (1.0 - math.exp(-ctx["mu"])) ** 2
        rate = hits / n
        p = shrink(rate, n, base)
        p_f = p if claim["side"] == "yes" else 1.0 - p
        return p_f, (f"H2H BTTS {hits}/{n} = {rate:.0%} -> shrunk {p:.2f} "
                     f"(base {base:.2f}), p_f {p_f:.2f}"), {"n": n}

    if kind in ("result", "either_half"):
        # existing _b_h2h orientation: per-meeting home_team, never position
        hw = aw = oriented = 0
        for ht, hg, ag in meetings:
            if ht == ctx["home_name"]:
                ours, theirs = hg, ag
            elif ht == ctx["away_name"]:
                ours, theirs = ag, hg
            else:
                continue
            oriented += 1
            hw += int(ours > theirs)
            aw += int(theirs > ours)
        if oriented < H2H_MIN_MEETINGS:
            return None, "no data", {"n": oriented}
        gap = (hw - aw) / oriented
        p = _gap_p(gap, H2H_WIN_SHARE_GAP, claim, "home")
        return p, (f"H2H W {hw}-{aw} (n={oriented}) gap {gap:+.2f} "
                   f"(bar ±{H2H_WIN_SHARE_GAP}) -> p_f {p:.2f}"), {"gap": gap}

    if kind == "team_goals":
        team = claim["team"]
        name = ctx["home_name"] if team == "home" else ctx["away_name"]
        own = [(hg if ht == name else ag) for ht, hg, ag in meetings if ht in (ctx["home_name"], ctx["away_name"])]
        if len(own) < H2H_MIN_MEETINGS:
            return None, "no data", {"n": len(own)}
        line = claim["line"]
        hits = sum(1 for v in own if v > line)
        base = _p_over(line, ctx["mu"])
        rate = hits / len(own)
        p = shrink(rate, len(own), base)
        p_f = _flip(p, claim)
        return p_f, (f"H2H {team} O{line:g} {hits}/{len(own)} = {rate:.0%} -> "
                    f"shrunk {p:.2f} (base {base:.2f}), p_f {p_f:.2f}"), {"n": len(own)}

    return None, f"abstain (F7 has no {kind} input in plan \u00a76)", {}


# --------------------------------------------------------------------------- #
# F8 — recent form (last 5): all-venue rows pooled + the form strings
# --------------------------------------------------------------------------- #
def _f8(ctx: dict, claim: dict) -> tuple[float | None, str, dict]:
    kind = claim["kind"]
    pooled = ctx["rows_pooled"]

    if kind in ("goals", "btts"):
        n = len(pooled)
        if n < EMPIRICAL_MIN_N:
            return None, "no data", {"n": n}
        if kind == "goals":
            line = claim["line"]
            hits, n_ok = _hit_rate(
                pooled, lambda r: (_num(r["gf"]) or 0.0) + (_num(r["ga"]) or 0.0),
                _GT, line)
            base = base_over_rate(line, ctx["lg"])
            rate = hits / n_ok if n_ok else 0.0
            p = shrink(rate, n_ok, base)
            p_f = _flip(p, claim)
            return p_f, (f"last-5 O{line:g} {hits}/{n_ok} = {rate:.0%} -> shrunk "
                        f"{p:.2f} (base {base:.2f}), p_f {p_f:.2f}"), {"n": n_ok}
        hits = sum(1 for r in pooled
                   if (_num(r["gf"]) or 0) >= 1 and (_num(r["ga"]) or 0) >= 1)
        base = (1.0 - math.exp(-ctx["mu"])) ** 2
        rate = hits / n
        p = shrink(rate, n, base)
        p_f = p if claim["side"] == "yes" else 1.0 - p
        return p_f, (f"last-5 BTTS {hits}/{n} = {rate:.0%} -> shrunk {p:.2f} "
                     f"(base {base:.2f}), p_f {p_f:.2f}"), {"n": n}

    if kind in ("result", "either_half"):
        hp, ap = ctx["pts_home"], ctx["pts_away"]
        if hp is None or ap is None:
            return None, "no data", {}
        gap = hp - ap
        p = _gap_p(gap, FORM_POINTS_GAP, claim, "home")
        return p, (f"last5 pts home {hp:.0f} ({ctx['last5_home']}) v away "
                   f"{ap:.0f} ({ctx['last5_away']}) gap {gap:+.0f} "
                   f"(bar ±{FORM_POINTS_GAP:g}) -> p_f {p:.2f}"), {"gap": gap}

    if kind == "team_goals":
        rows = ctx["rows"][claim["team"]]
        if len(rows) < RECENT_MIN_N:
            return None, "no data", {"n": len(rows)}
        line = claim["line"]
        hits, n_ok = _hit_rate(rows, lambda r: _num(r["gf"]), _GT, line)
        base = _p_over(line, ctx["mu"])
        rate = hits / n_ok if n_ok else 0.0
        p = shrink(rate, n_ok, base)
        p_f = _flip(p, claim)
        return p_f, (f"last-5 {claim['team']} O{line:g} {hits}/{n_ok} = {rate:.0%} "
                    f"-> shrunk {p:.2f} (base {base:.2f}), p_f {p_f:.2f}"), {"n": n_ok}

    if kind == "half_goals":
        fh = claim["half"] == "fh"
        share = ctx["share"] if fh else 1.0 - ctx["share"]
        value = _ht_total if fh else _sh_total
        line = claim["line"]
        hits, n_ok = _hit_rate(pooled, value, _GT, line)
        if n_ok < EMPIRICAL_MIN_N:
            return None, "no data", {"n": n_ok}
        base = _p_over(line, ctx["lg"] * share)
        rate = hits / n_ok
        p = shrink(rate, n_ok, base)
        p_f = _flip(p, claim)
        return p_f, (f"last-5 {'FH' if fh else 'SH'} O{line:g} {hits}/{n_ok} = "
                    f"{rate:.0%} -> shrunk {p:.2f} (base {base:.2f}), "
                    f"p_f {p_f:.2f}"), {"n": n_ok}

    return None, f"abstain (F8 has no {kind} input in plan \u00a76)", {}


# --------------------------------------------------------------------------- #
# F9 — half tendency: FH/SH markets and the two half-shaped claims only
# --------------------------------------------------------------------------- #
def _f9(ctx: dict, claim: dict) -> tuple[float | None, str, dict]:
    kind = claim["kind"]

    if kind == "half_goals":
        if claim["half"] == "sh":
            return None, "abstain (sidecar carries FH metrics only)", {}
        line = claim["line"]
        share = ctx["share"]
        base = _p_over(line, ctx["lg"] * share)
        metrics: list[float | None] = []
        bits: list[str] = []
        key = _HALF_PCT_KEYS.get(line)
        if key is not None:
            pct_p = []
            for team in ("home", "away"):
                pct = ctx[f"ht_pct_{team}"].get(line)
                if pct is not None:
                    pct_p.append(shrink(pct, ctx[f"n_{team}"], base))
            if pct_p:
                m = _mean(pct_p)
                metrics.append(m)
                bits.append(f"ht_over{int(line * 10):02d}_pct mean {m:.2f} "
                            f"(base {base:.2f})")
        h1h, h1a = ctx["h1_avg_home"], ctx["h1_avg_away"]
        if h1h is not None and h1a is not None:
            mh = shrink(h1h, ctx["n_home"], ctx["mu"] * share)
            ma = shrink(h1a, ctx["n_away"], ctx["mu"] * share)
            mu_fh = mh + ma
            m = _p_over(line, mu_fh)
            metrics.append(m)
            bits.append(f"1H avg {mh:.2f}+{ma:.2f} = {mu_fh:.2f} -> {m:.2f}")
        if line == 0.5:
            scr = []
            for team in ("home", "away"):
                r = ctx[f"h1s_rate_{team}"]
                if r is not None:
                    scr.append(shrink(r, ctx[f"n_{team}"], _exp_neg(ctx["mu"] * share)))
            if scr:
                m = _mean(scr)
                metrics.append(m)
                bits.append(f"scoring_1h_rate mean {m:.2f}")
        if not metrics:
            return None, "no data", {}
        p = _mean(metrics)
        p_f = _flip(p, claim)
        return p_f, "; ".join(bits) + f", p_f {p_f:.2f}", {"p_f": p_f}

    if kind == "either_half":
        team = claim["team"]
        rows = ctx["rows"][team]
        vals = [w for r in rows if (w := _won_a_half(r)) is not None]
        if len(vals) < RECENT_MIN_N:
            return None, "no data", {"n": len(vals)}
        rate = sum(vals) / len(vals)
        p = shrink(rate, len(vals), 0.5)
        return p, (f"{team} won a half in {sum(vals)}/{len(vals)} = {rate:.0%} -> "
                   f"shrunk {p:.2f} (base 0.50), p_f {p:.2f}"), {"n": len(vals)}

    if kind == "htft":
        # F9 votes the HT side only (plan: "F9 on HT side, F1-F8 on FT side")
        a = claim["ht_side"]
        if a in ("home", "away"):
            rows = ctx["rows"][a]
            vals = [(_num(r.get("htGf")) or 0) > (_num(r.get("htGa")) or 0)
                    for r in rows if _num(r.get("htGf")) is not None]
            if len(vals) < RECENT_MIN_N:
                return None, "no data", {"n": len(vals)}
            rate = sum(vals) / len(vals)
            p = shrink(rate, len(vals), 0.5)
            return p, (f"{a} led at HT in {sum(vals)}/{len(vals)} = {rate:.0%} -> "
                       f"shrunk {p:.2f} (base 0.50), p_f {p:.2f}"), {"n": len(vals)}
        pooled = ctx["rows_pooled"]
        vals = [(_num(r.get("htGf")) or 0) == (_num(r.get("htGa")) or 0)
                for r in pooled if _num(r.get("htGf")) is not None]
        if len(vals) < EMPIRICAL_MIN_N:
            return None, "no data", {"n": len(vals)}
        rate = sum(vals) / len(vals)
        p = shrink(rate, len(vals), 0.5)
        return p, (f"HT draw in {sum(vals)}/{len(vals)} = {rate:.0%} -> shrunk "
                   f"{p:.2f} (base 0.50), p_f {p:.2f}"), {"n": len(vals)}

    if kind in ("goals", "btts", "corners", "cards", "result"):
        return None, f"abstain (F9 covers half markets only, not {kind})", {}
    return None, f"abstain (F9 has no {kind} input in plan \u00a76)", {}


# --------------------------------------------------------------------------- #
# F10 — referee / weather / context (the only family that reads weather,
# rest days, news counts and the referee together)
# --------------------------------------------------------------------------- #
def _f10(ctx: dict, claim: dict) -> tuple[float | None, str, dict]:
    kind = claim["kind"]

    if kind in ("goals", "team_goals", "corners"):
        if not ctx["weather_present"]:
            return None, "no data", {}
        if not ctx["weather"]:
            return None, ("abstain (weather present, no adverse-weather "
                          "keyword in rain/wind/snow)"), {}
        # plan: rain/wind/snow -> -1 for over, +1 for under. The stamp sits
        # in the contra band for overs; _flip mirrors it for unders.
        p_f = _flip(_STAMP_AGAINST if ctx["weather"] else None, claim) \
            if claim.get("side") in ("over", "under") else None
        if p_f is None:
            return None, "no data", {}
        return p_f, (f"weather {','.join(ctx['weather'])} -> P(over) "
                     f"{_STAMP_AGAINST:.2f} stamp, p_f {p_f:.2f}"), {"weather": ctx["weather"]}

    if kind in ("result", "either_half"):
        metrics: list[float | None] = []
        bits: list[str] = []
        hn, an = ctx["news_h"], ctx["news_a"]
        if hn is not None and an is not None and (hn + an) > 0:
            gap = float(an - hn)          # more AWAY negatives favours home
            m = _gap_p(gap, float(NEWS_NEG_GAP), claim, "home")
            metrics.append(m)
            bits.append(f"news neg H{hn}/A{an} gap {gap:+.0f} "
                        f"(bar ±{NEWS_NEG_GAP})")
        rh, ra = ctx["rest_h"], ctx["rest_a"]
        if rh is not None and ra is not None:
            gap = rh - ra                 # more REST favours home
            m = _gap_p(gap, REST_GAP, claim, "home")
            metrics.append(m)
            bits.append(f"rest {rh:.1f}d v {ra:.1f}d gap {gap:+.1f} "
                        f"(bar ±{REST_GAP:g})")
        if not metrics:
            return None, "no data", {}
        p = _mean(metrics)
        return p, "; ".join(bits) + f", p_f {p:.2f}", {"p_f": p}

    if kind == "cards":
        metrics, bits = [], []
        ref = ctx["ref_cards"]
        if ref is not None:
            if ref >= REFEREE_OVER:
                metrics.append(_STAMP_FOR)
                bits.append(f"ref {ref:.1f} >= {REFEREE_OVER}")
            elif ref <= REFEREE_UNDER:
                metrics.append(_STAMP_AGAINST)
                bits.append(f"ref {ref:.1f} <= {REFEREE_UNDER}")
            else:
                bits.append(f"ref {ref:.1f} neutral band {REFEREE_UNDER}-{REFEREE_OVER}")
        else:
            bits.append("referee absent")
        if ctx["derby"]:
            metrics.append(_STAMP_FOR)
            bits.append(f"derby ({ctx['derby_reason']})")
        else:
            bits.append("no derby")
        if not metrics:
            return None, ", ".join(bits), {}
        p = _mean(metrics)
        p_f = _flip(p, claim)
        return p_f, ", ".join(bits) + f", p_f {p_f:.2f}", {"p_f": p_f}

    if kind == "btts":
        return None, "abstain (key absences cut both ways for BTTS)", {}
    if kind == "half_goals":
        return None, "abstain (no half-time context input)", {}
    return None, f"abstain (F10 has no {kind} input in plan \u00a76)", {}


# --------------------------------------------------------------------------- #
# the registry
# --------------------------------------------------------------------------- #
_FAMILY_FNS: list[tuple[str, Callable[[dict, dict], tuple[float | None, str, dict]]]] = [
    ("F1", _f1), ("F2", _f2), ("F3", _f3), ("F4", _f4), ("F5", _f5),
    ("F6", _f6), ("F7", _f7), ("F8", _f8), ("F9", _f9), ("F10", _f10),
]


# --------------------------------------------------------------------------- #
# score_families — one pass, ten votes
# --------------------------------------------------------------------------- #
def _raw(ctx: dict, claim: dict) -> dict[str, tuple[float | None, str, dict]]:
    """Score every family on one (already-composed) claim."""
    return {fid: fn(ctx, claim) for fid, fn in _FAMILY_FNS}


def _entry(fid: str, p: float | None, evidence: str, inputs: dict) -> dict:
    return {"family": fid, "name": FAMILY_NAMES[fid], "vote": _vote(p),
            "p": p, "evidence": evidence, "inputs": inputs}


def score_families(ev: dict, claim: dict, *, lam_h: float | None,
                   lam_a: float | None, mu_team: float,
                   league_corners_mu: float) -> dict:
    """The §6 tally: ten families, one vote each, numeric evidence each.

    Returns ``{"claim", "c", "x", "greenFlagScore", "families", "blocks"}``
    where ``families`` is the full ten-row table (abstentions visible — never
    silent) and ``blocks`` is the report-compatible alias keyed on the family
    id, so ``report.build_green_flags`` and the renderer read directive tallies
    without a shape change.

    Compositions (plan §6): ``no_draw`` negates the draw votes, ``union``
    merges two sub-claim votes per family, ``htft`` splits F9 (HT side) from
    the rest (FT side) with supports-requiring-both semantics.
    """
    if claim is None:
        return {"claim": None, "c": 0, "x": 0, "greenFlagScore": 0,
                "families": [], "blocks": []}
    ctx = _context(ev, lam_h=lam_h, lam_a=lam_a, mu_team=mu_team,
                   league_corners_mu=league_corners_mu)
    kind = claim["kind"]

    if kind == "no_draw":
        # votes = negation of result(draw, win) — plan §6 verbatim.
        sub = _raw(ctx, result_claim("draw", "win"))
        rows = []
        for fid, (p, ev_s, inputs) in sub.items():
            p_neg = None if p is None else 1.0 - p
            rows.append(_entry(fid, p_neg,
                               f"negated draw: {ev_s} || negated p_f "
                               f"{_fmt(p_neg)}", inputs))
    elif kind == "union":
        # supports if +1 on EITHER sub-claim and -1 on neither; contradicts
        # only if -1 on both — plan §6 verbatim, per family.
        s_win = _raw(ctx, result_claim(claim["team"], "win"))
        s_ou = _raw(ctx, goals_claim(claim["side"], claim["line"]))
        rows = []
        for fid in FAMILY_NAMES:
            p1, e1, i1 = s_win[fid]
            p2, e2, i2 = s_ou[fid]
            v1, v2 = _vote(p1), _vote(p2)
            m = _mean([p for p in (p1, p2) if p is not None])
            if v1 == -1 and v2 == -1:
                # contradicts only if -1 on BOTH (plan §6) -- park the p in
                # the contra band so _vote reproduces the rule without
                # inventing a probability the rule did not ask for.
                vote_p: float | None = min(m, 0.3) if m is not None else None
            elif v1 == -1 or v2 == -1:
                # -1 on one side: neither supports (support forbids -1 on
                # either) nor contradicts (that needs both) -> abstain.
                vote_p = None if m is None else min(0.59, max(0.41, m))
            elif v1 == 1 or v2 == 1:
                # +1 on either and -1 on neither -> supports.
                vote_p = max(m if m is not None else 0.0, 0.6)
            else:
                vote_p = m
            rows.append(_entry(fid, vote_p,
                               f"win: {e1} || {claim['side'].upper()}"
                               f"{claim['line']:g}: {e2} || merged p_f "
                               f"{_fmt(vote_p)}", {**i1, **i2}))
    elif kind == "htft":
        # F9 votes the HT side, F1-F8/F10 the FT side; a family supports
        # only if every sub-claim it evaluates supports (single-side
        # families reduce to their side vote). F9's row comes from scoring
        # the ORIGINAL htft claim, not a result claim — _f9 has a dedicated
        # htft branch (per-team HT-lead rate) and abstains on plain result
        # claims, so routing it through result_claim would silence the one
        # family the plan assigns to the HT side.
        ht_own = _raw(ctx, claim)["F9"]
        ft_side = _raw(ctx, result_claim(claim["ft_side"], "win"))
        rows = []
        for fid in FAMILY_NAMES:
            if fid == "F9":
                p, ev_s, inputs = ht_own
                label = f"HT {claim['ht_side']}"
            else:
                p, ev_s, inputs = ft_side[fid]
                label = f"FT {claim['ft_side']}"
            rows.append(_entry(fid, p, f"{label}: {ev_s}", inputs))
    else:
        rows = [_entry(fid, p, ev_s, inputs)
                for fid, (p, ev_s, inputs) in _raw(ctx, claim).items()]

    c = sum(1 for r in rows if r["vote"] == 1)
    x = sum(1 for r in rows if r["vote"] == -1)
    blocks = [{"block": r["family"], "vote": r["vote"], "observed": r["evidence"]}
              for r in rows]
    return {"claim": claim, "c": c, "x": x, "greenFlagScore": c - x,
            "families": rows, "blocks": blocks}


# --------------------------------------------------------------------------- #
# empirical_rate — the pooled F5 ∪ F8 hit-rate (§4.7 D1 agreement check)
# --------------------------------------------------------------------------- #
def empirical_rate(ev: dict, claim: dict) -> float | None:
    """``p_empirical`` for the D1 agreement check: the pooled venue (F5) ∪
    last-5 (F8) hit-rate of the CLAIM, unshrunk (shrink belongs to a family
    vote, not to the yardstick the model is checked against).

    ``None`` when the pool has fewer than ``EMPIRICAL_MIN_N`` rows, when the
    claim is corners/cards (no result source), or for the compound claims
    (union/htft) the plan does not define a pooled rate for.
    """
    if claim is None:
        return None
    st = (ev or {}).get("stats") or {}
    kind = claim["kind"]
    if kind in ("corners", "cards", "union", "htft"):
        return None
    rows = _dedupe(_rows(st, "home", None) + _rows(st, "away", None))

    def need(n: int) -> bool:
        return n >= EMPIRICAL_MIN_N

    if kind == "goals":
        line = claim["line"]
        hits, n = _hit_rate(rows, lambda r: (_num(r["gf"]) or 0.0) + (_num(r["ga"]) or 0.0),
                            _GT, line)
        if claim["side"] == "under":
            hits, n = _hit_rate(
                rows, lambda r: (_num(r["gf"]) or 0.0) + (_num(r["ga"]) or 0.0),
                lambda v, l: v < l, line)
        return hits / n if need(n) else None
    if kind == "team_goals":
        side_rows = _rows(st, claim["team"], None)
        line = claim["line"]
        pred = _GT if claim["side"] == "over" else lambda v, l: v < l
        hits, n = _hit_rate(side_rows, lambda r: _num(r["gf"]), pred, line)
        return hits / n if need(n) else None
    if kind == "half_goals":
        fh = claim["half"] == "fh"
        value = _ht_total if fh else _sh_total
        line = claim["line"]
        pred = _GT if claim["side"] == "over" else lambda v, l: v < l
        hits, n = _hit_rate(rows, value, pred, line)
        return hits / n if need(n) else None
    if kind == "btts":
        hits = sum(1 for r in rows
                   if (_num(r["gf"]) or 0) >= 1 and (_num(r["ga"]) or 0) >= 1)
        n = len(rows)
        if not need(n):
            return None
        rate = hits / n
        return rate if claim["side"] == "yes" else 1.0 - rate
    if kind == "either_half":
        side_rows = _rows(st, claim["team"], None)
        vals = [w for r in side_rows if (w := _won_a_half(r)) is not None]
        return sum(vals) / len(vals) if need(len(vals)) else None
    if kind in ("result", "no_draw"):
        # pooled win (or not-lose) rate of the CLAIMED side; draw claims use
        # the pooled draw rate. no_draw is the negation of that.
        if kind == "no_draw":
            draws = sum(1 for r in rows
                        if (_num(r["gf"]) or -1) == (_num(r["ga"]) or -2))
            return (1.0 - draws / len(rows)) if need(len(rows)) else None
        side = claim.get("side")
        if side == "draw":
            draws = sum(1 for r in rows
                        if (_num(r["gf"]) or -1) == (_num(r["ga"]) or -2))
            return draws / len(rows) if need(len(rows)) else None
        side_rows = _rows(st, side, None)
        not_lose = claim.get("cover") == "not_lose"
        wins = sum(1 for r in side_rows
                   if ((_num(r["gf"]) or 0) > (_num(r["ga"]) or 0)
                       or (not_lose and (_num(r["gf"]) or 0) == (_num(r["ga"]) or 0))))
        return wins / len(side_rows) if need(len(side_rows)) else None
    return None


# --------------------------------------------------------------------------- #
# score_tally — THE mode dispatcher (directive → families, legacy → pre-WS4)
# --------------------------------------------------------------------------- #
def score_tally(ev: dict, claim: dict | None, *, lam_h: float | None = None,
                lam_a: float | None = None, lam_dc_h: float | None = None,
                mu_team: float | None = None,
                league_corners_mu: float | None = None) -> dict:
    """Every directive-mode tally in one place.

    ``legacy`` keeps the pre-WS4 path byte-for-byte: the eight-block
    ``evidence.score_candidate`` tally, plus the neutral
    ``UNCOMPUTABLE_SIGNALS`` path for claim kinds it cannot score (unreachable
    through the legacy claim table, which only yields the three scored kinds,
    so that branch is defensive).
    ``directive`` runs F1-F10 for EVERY claim kind — the interlock this
    replaces was explicitly temporary ("until WS4 scores them", plan §10.4).

    ``mu_team`` defaults from the event's ``leagueGoalsMu`` (run.py stamps
    the per-league baseline), else the global prior — same arithmetic
    ``directive_model.mu_team_for`` performs, without needing lake tables.
    """
    if claim is None:
        return {"claim": None, "c": 0, "x": 0, "greenFlagScore": 0,
                "blocks": [], "families": []}
    if selection_mode()[0] == "legacy":
        if needs_signal_families(claim):
            return {"claim": claim, "c": 0, "x": 0, "greenFlagScore": 0,
                    "blocks": [], "uncomputable": UNCOMPUTABLE_SIGNALS}
        return score_candidate(ev, claim, lam_h=lam_h, lam_a=lam_a,
                               lam_dc_h=lam_dc_h)
    if mu_team is None:
        lg = _num((ev or {}).get("leagueGoalsMu"))
        mu_team = lg / 2.0 if lg and lg > 0 else MU_TEAM_FALLBACK
    return score_families(ev, claim, lam_h=lam_h, lam_a=lam_a,
                          mu_team=mu_team,
                          league_corners_mu=(CORNER_MU if league_corners_mu is None
                                             else league_corners_mu))


