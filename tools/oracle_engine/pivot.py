"""Under -> Asian Handicap pivot (owner rule 2, R4 AMENDED 2026-10-03; plan §4.1).

An Under-goals signal never ships as an Under and is never discarded: it is
pivoted onto the Asian Handicap ladder of the side favoured by BOTH the
green-flag tally (C'/X', ``evidence.py``) and the 10-component strength score.

Ports (TS refs, ``packages/engine/src/marketsV3``):
  * ``underPivotTrigger`` / ``computeStrengthScore`` / ``planUnderPivot`` /
    ``PIVOT_*`` constants          -> ``selectionV3.ts`` ~131-420
  * ``ahPivotRungs`` (fixed partner rule) / ``buildUnderPivotCandidates``
                                   -> ``oracleBetMarketEngine.ts`` ~8101-8540
Amendments vs TS (``ed657b3`` priced only +0.5 / +1.0 / DNB):
  * full ladder -1.5 .. +1.5 for the favoured side, only lines actually offered;
  * side = tally AND strength; disagreement (or either neutral) -> no pivot;
  * rank key = EV_ship * (1 + 0.05C' - 0.05X'), C'/X' for THAT rung's claim;
  * odds floors: +0.5 >= 1.25, +1.0/+1.5 >= 1.30; 0 and below use the Value
    band 1.15-3.5 (every rung capped at 3.5).

Probability basis. Each rung is de-vigged (power method) against the OTHER SIDE
OF THE SAME LINE. On a push-capable (whole) line that two-way price quotes
P(win | no push), so the fair ``q``, the shipped ``p`` and the edge all live on
that conditional basis; the push share comes from the model only. Then
``EV = p_win*(odds-1) - p_loss`` (a push returns the stake).

Grid pricing is NOT here: the caller passes ``p_cover(line, side) ->
(p_win, p_push)`` for the side RECEIVING ``line``. Pure functions, no clock.
"""
from __future__ import annotations

import math
from typing import Any, Callable

from .core import devig_power
from .directive import PIVOT_LINES, selection_mode
from .staking import AH_ABS_LINE_BY_DIGITS
from .evidence import (contradiction_veto, meets_corroboration, rank_multiplier,
                       result_claim)
from .signal_families import score_tally

# --- constants (TS selectionV3.ts PIVOT_*) ------------------------------------
PIVOT_TRIGGER_MIN_P_UNDER25 = 0.58
PIVOT_TRIGGER_MAX_MU = 2.35
PIVOT_SIDE_BAR = 0.15
PIVOT_AH05_MIN_ODDS = 1.25
PIVOT_AH1_MIN_ODDS = 1.30          # +1.0 and +1.5
PIVOT_AH0_MIN_WIN_PROB = 0.45      # DNB: plain win probability bar (TS)
PIVOT_MIN_EXTRA_COMPONENTS = 3
PIVOT_Z_CLAMP = 2.0
PIVOT_STAKE_PCT = 0.25             # % of bank until the pivot ledger has n >= 50
PIVOT_LEDGER_N = 50
PIVOT_MAX_MODEL_WEIGHT = 0.40      # owner rule 5: the market is the prior

#: The rungs, as the line RECEIVED by the favoured side (0 = DNB).
PIVOT_LADDER = (-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5)

# Value track bars (owner rule 7).
VALUE_MIN_ODDS = 1.15
VALUE_MAX_ODDS = 3.5
VALUE_MIN_P = 0.50
VALUE_MIN_EDGE = 0.015
VALUE_MAX_MARGIN = 0.12

#: (id, weight, scale) — TS STRENGTH_COMPONENT_SPEC, plan order.
STRENGTH_COMPONENT_SPEC = (
    ("market-1x2-logit", 0.30, 1.0),
    ("xg-goal-difference", 0.15, 1.0),
    ("season-goal-diff", 0.12, 1.0),
    ("recent5-goal-diff", 0.10, 1.5),
    ("recent5-points", 0.08, 1.5),
    ("season-points", 0.07, 1.0),
    ("venue-split", 0.06, 1.0),
    ("shots-on-target", 0.05, 3.0),
    ("h2h-dominance", 0.04, 1.0),
    ("rest-days", 0.03, 3.0),
)

PCover = Callable[[float, str], "tuple[float, float]"]


def _px(v: Any) -> float | None:
    """A usable decimal price (numeric strings coerced) or None."""
    try:
        if v is None or isinstance(v, bool):
            return None
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 1.0 else None


def _is_whole(line: float) -> bool:
    return abs(line - round(line)) < 1e-9


def _is_half(line: float) -> bool:
    return abs(line * 2 - round(line * 2)) < 1e-9 and not _is_whole(line)


# --- settlement ----------------------------------------------------------------
def settle(line: float, margin: int) -> tuple[float, float, float]:
    """(win, push, loss) stake fractions for a bet on a side receiving ``line``
    when that side finishes ``margin`` goals ahead (negative = behind).
    Quarter lines split the stake over the two neighbouring half/whole lines,
    so -0.75 won by exactly 1 is half win / half push."""
    if not _is_whole(line) and not _is_half(line):
        a = settle(line - 0.25, margin)
        b = settle(line + 0.25, margin)
        return tuple(0.5 * (x + y) for x, y in zip(a, b))  # type: ignore[return-value]
    d = margin + line
    if abs(d) < 1e-9:
        return (0.0, 1.0, 0.0)
    return (1.0, 0.0, 0.0) if d > 0 else (0.0, 0.0, 1.0)


def rung_split(line: float, side: str, p_cover: PCover) -> tuple[float, float, float]:
    """Model (p_win, p_push, p_loss) for ``side`` receiving ``line``. A quarter
    line is the average of its two halves (EV is linear in the split)."""
    if not _is_whole(line) and not _is_half(line):
        a = rung_split(line - 0.25, side, p_cover)
        b = rung_split(line + 0.25, side, p_cover)
        return tuple(0.5 * (x + y) for x, y in zip(a, b))  # type: ignore[return-value]
    pw, pp = p_cover(line, side)
    pw, pp = float(pw), (float(pp) if _is_whole(line) else 0.0)
    return pw, pp, max(0.0, 1.0 - pw - pp)


def push_aware_ev(p_win: float, p_push: float, odds: float) -> float:
    """EV per unit stake: win pays odds-1, push refunds, loss costs 1."""
    return p_win * (odds - 1.0) - (1.0 - p_win - p_push)


# --- trigger + side --------------------------------------------------------------
def under_pivot_trigger(trigger: dict) -> str | None:
    """'under_s1' | 'low_total' | None (TS underPivotTrigger)."""
    if trigger.get("under_passes_s1"):
        return "under_s1"
    pu, mu = trigger.get("p_under25"), trigger.get("mu")
    if pu is not None and pu >= PIVOT_TRIGGER_MIN_P_UNDER25 and mu is not None \
            and mu <= PIVOT_TRIGGER_MAX_MU:
        return "low_total"
    return None


def compute_strength_score(components: list[dict]) -> dict:
    """S = sum w_k * clamp(raw_k/scale_k, +-2), weights renormalised over the
    present components; needs the market anchor plus >= 3 others."""
    given = {c.get("id"): c.get("raw") for c in components or []}
    present, missing = [], []
    for cid, w, scale in STRENGTH_COMPONENT_SPEC:
        raw = given.get(cid)
        ok = isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw)
        (present if ok else missing).append((cid, w, scale, raw))
    used = [p[0] for p in present]
    sufficient = "market-1x2-logit" in used and len(present) >= 1 + PIVOT_MIN_EXTRA_COMPONENTS
    wt = sum(p[1] for p in present)
    if not sufficient or wt <= 0:
        return {"score": 0.0, "side": "both", "used": used, "sufficient": False,
                "missing": [m[0] for m in missing]}
    score = sum((w / wt) * max(-PIVOT_Z_CLAMP, min(PIVOT_Z_CLAMP, raw / scale))
                for _, w, scale, raw in present)
    side = ("home" if score > 0 else "away") if abs(score) >= PIVOT_SIDE_BAR else "both"
    return {"score": score, "side": side, "used": used, "sufficient": True,
            "missing": [m[0] for m in missing]}


def tally_side(ev: dict, lam_h: float | None = None, lam_a: float | None = None,
               lam_dc_h: float | None = None, *, mu_team: float | None = None,
               league_corners_mu: float | None = None) -> dict:
    """The side the tally favours: higher net (c − x) on a plain win claim.
    Equal nets -> 'both' (no tally lean). ``lam_h``/``lam_a`` as in
    ``evaluate_rung`` (same tally the rungs are gated on).

    [2026-10-08 WS4 §6] Goes through ``score_tally``: directive mode reads
    F1-F10, legacy the pre-WS4 eight blocks — so the side agreement the D2
    pivot requires is decided by the same engine a candidate row is, never
    by two vocabularies in one decision."""
    h = score_tally(ev, result_claim("home", "win"), lam_h=lam_h, lam_a=lam_a,
                    lam_dc_h=lam_dc_h, mu_team=mu_team,
                    league_corners_mu=league_corners_mu)
    a = score_tally(ev, result_claim("away", "win"), lam_h=lam_h, lam_a=lam_a,
                    lam_dc_h=lam_dc_h, mu_team=mu_team,
                    league_corners_mu=league_corners_mu)
    nh, na = h["c"] - h["x"], a["c"] - a["x"]
    side = "home" if nh > na else "away" if na > nh else "both"
    return {"side": side, "home_net": nh, "away_net": na}


# --- rungs ------------------------------------------------------------------------
def ah_pivot_rungs(side: str, ah_ladder: dict | None, dnb: dict | None = None) -> list[dict]:
    """Offered rungs for ``side``. ``ah_ladder`` is keyed by the HOME handicap
    (str or number) -> {'home': odds, 'away': odds}; the side receiving ``L`` is
    home at key L, away at key -L. The partner is ALWAYS the other side of the
    SAME row (never the opposite line). DNB comes from key 0, else ``dnb``.
    A rung with no usable partner is absent (no derivable margin)."""
    other = "away" if side == "home" else "home"
    rows: dict[float, dict] = {}
    for k, row in (ah_ladder or {}).items():
        try:
            rows[round(float(str(k).replace("+", "")) * 4) / 4] = row or {}
        except (TypeError, ValueError):
            continue
    out = []
    # [2026-10-08 WS5 D2] Directive mode pivots over exactly PIVOT_LINES
    # (-1.0/-0.5/+0.5/+1.0, plan §2/WS5) — the legacy ±1.5 and DNB/0.0 rungs
    # (and their old 1.25/1.30 floors) are legacy-only; G2 does the odds work.
    lines = PIVOT_LADDER if selection_mode()[0] != "directive" else tuple(PIVOT_LINES)
    for line in lines:
        row = rows.get(line if side == "home" else (-line or 0.0))
        if line == 0.0 and (row is None or _px(row.get(side)) is None):
            row = dnb
        odds, partner = _px((row or {}).get(side)), _px((row or {}).get(other))
        if odds is None or partner is None:
            continue
        out.append({"side": side, "line": line, "odds": odds, "partner_odds": partner})
    return out


def rung_label(side: str, line: float) -> str:
    if line == 0:
        return f"DNB {side.capitalize()}"
    return f"AH {side.capitalize()} {line:+.1f}"


_AH_DIGITS_BY_ABS = {v: k for k, v in AH_ABS_LINE_BY_DIGITS.items()}


def rung_market_type(side: str, line: float) -> str:
    """Contract MarketType for ``side`` receiving ``line`` (``ah_home_minus1``,
    ``ah_away_plus05``, ``dnb_home``) — the zero-padded-decimal spelling of
    ``contract/market_types.json`` (0.5 -> "05", 1.0 -> "1", 1.5 -> "15")."""
    if line == 0:
        return f"dnb_{side}"
    a = abs(line)
    digits = _AH_DIGITS_BY_ABS.get(round(a, 2))
    if digits is None:
        raise ValueError(f"no contract AH type for line {line:+g}")  # e.g. 2.75 has no digit code
    return f"ah_{side}_{'plus' if line > 0 else 'minus'}{digits}"


def _odds_floor(line: float) -> float:
    if line >= 1.0:
        return PIVOT_AH1_MIN_ODDS
    if line >= 0.5:
        return PIVOT_AH05_MIN_ODDS
    return VALUE_MIN_ODDS


def evaluate_rung(rung: dict, ev: dict, p_cover: PCover,
                  model_weight: float = PIVOT_MAX_MODEL_WEIGHT, *,
                  lam_h: float | None = None, lam_a: float | None = None,
                  lam_dc_h: float | None = None,
                  mu_team: float | None = None,
                  league_corners_mu: float | None = None) -> dict:
    """Price, gate and score one rung. Returns the rung dict extended with the
    numbers and ``reasons`` (empty => it passes every bar).

    [2026-10-04] ``lam_h``/``lam_a`` are the fixture's lambdas, passed to the
    tally so the rung is gated on the SAME tally ``build_fixture`` displays
    for it. [2026-10-08 WS4] the tally itself comes from ``score_tally`` —
    directive mode reads F1-F10 families, legacy the eight blocks."""
    side, line, odds, partner = rung["side"], rung["line"], rung["odds"], rung["partner_odds"]
    w = max(0.0, min(PIVOT_MAX_MODEL_WEIGHT, model_weight))
    q = devig_power([odds, partner])[0]
    margin = 1.0 / odds + 1.0 / partner - 1.0
    pw, pp, pl = rung_split(line, side, p_cover)
    settles = pw + pl
    c_model = pw / settles if settles > 0 else 0.0
    p_ship = q + w * (c_model - q)              # blend toward the market fair
    p_win, p_loss = p_ship * (1.0 - pp), (1.0 - p_ship) * (1.0 - pp)
    ev_ship = push_aware_ev(p_win, pp, odds)
    claim = result_claim(side, "not_lose" if line >= 0.5 else "win")
    t = score_tally(ev, claim, lam_h=lam_h, lam_a=lam_a, lam_dc_h=lam_dc_h,
                    mu_team=mu_team, league_corners_mu=league_corners_mu)
    reasons = []
    if selection_mode()[0] != "directive":
        # [2026-10-08 WS5 D2] LEGACY ONLY, byte-for-byte. The odds floors
        # 1.25/1.30, the Value-band floors, the per-band EV floor, the 15pp
        # divergence bar and the C'>=2 corroboration check are all retired in
        # directive mode: every rung is priced here and then gated by
        # `directive_select.gate_candidate` G1-G7 like any other candidate, so
        # there must be exactly ONE gate vocabulary per mode (two would split
        # the meaning of "passed" between the rung and the row it becomes).
        floor = _odds_floor(line)
        if not (floor <= odds <= VALUE_MAX_ODDS):
            reasons.append(f"odds {odds:.2f} outside {floor:.2f}-{VALUE_MAX_ODDS:.2f}")
        if line == 0.0 and pw < PIVOT_AH0_MIN_WIN_PROB:
            reasons.append(f"DNB win prob {pw:.3f} < {PIVOT_AH0_MIN_WIN_PROB}")
        if p_ship < VALUE_MIN_P:
            reasons.append(f"p {p_ship:.3f} < {VALUE_MIN_P}")
        if p_ship - q < VALUE_MIN_EDGE:
            reasons.append(f"edge {(p_ship - q) * 100:+.2f}pp < +{VALUE_MIN_EDGE * 100:.1f}pp")
        if margin > VALUE_MAX_MARGIN:
            reasons.append(f"margin {margin:.1%} > {VALUE_MAX_MARGIN:.0%}")
        # Selection's per-band EV floor and divergence bar, applied HERE so the
        # winning rung is one S1 will actually ship (else the fixture is lost).
        from .selection import VALUE_MAX_DIVERGENCE_PP, value_ev_floor_for
        ev_floor = value_ev_floor_for(odds)
        if ev_ship <= 0:
            reasons.append(f"EV {ev_ship:+.3f} <= 0")
        elif ev_ship < ev_floor:
            reasons.append(f"EV {ev_ship:.2%} below the +{ev_floor:.1%} floor at {odds:.2f}")
        if abs(p_ship - q) > VALUE_MAX_DIVERGENCE_PP:
            reasons.append(f"|p-q| {abs(p_ship - q) * 100:.1f}pp above "
                           f"{VALUE_MAX_DIVERGENCE_PP * 100:.0f}pp")
        if not meets_corroboration("value", t["c"]):
            reasons.append(f"C'={t['c']} < 2")
        if contradiction_veto(t["c"], t["x"]):
            reasons.append(f"tally_contradiction C'={t['c']} X'={t['x']}")
    # Contract keys: p_ship = P(win | no push) (same basis as q_fair), p_push
    # the model push share, ev_ship push-aware. ``market``/``fair`` are aliases.
    label = rung_label(side, line)
    return {**rung, "market_type": rung_market_type(side, line), "label": label,
            "q_fair": q, "market": label, "fair": q, "margin": margin,
            "p_model_win": pw, "p_push": pp, "p_win": p_win, "p_loss": p_loss,
            "p_ship": p_ship, "edge": p_ship - q, "ev_ship": ev_ship,
            "c": t["c"], "x": t["x"], "claim": claim,
            "rank_key": ev_ship * rank_multiplier(t["c"], t["x"]), "reasons": reasons}


# --- the pivot ----------------------------------------------------------------------
def plan_under_pivot(ev: dict, trigger: dict, strength_components: list[dict],
                     ah_ladder: dict | None, p_cover: PCover, dnb: dict | None = None,
                     model_weight: float = PIVOT_MAX_MODEL_WEIGHT, *,
                     lam_h: float | None = None, lam_a: float | None = None,
                     lam_dc_h: float | None = None,
                     mu_team: float | None = None,
                     league_corners_mu: float | None = None) -> dict | None:
    """Trigger -> side (tally AND strength) -> offered ladder -> bars -> best
    rank_key. None when the trigger does not fire; otherwise a decision dict
    with ``winner`` (or None + ``no_pick_reason``) and every ``ranked`` rung."""
    clause = under_pivot_trigger(trigger)
    if clause is None:
        return None
    strength = compute_strength_score(strength_components)
    tally = tally_side(ev, lam_h, lam_a, lam_dc_h, mu_team=mu_team,
                       league_corners_mu=league_corners_mu)
    base = {"clause": clause, "strength": strength, "tally": tally, "side": None,
            "ranked": [], "winner": None, "no_pick_reason": None}
    if not strength["sufficient"]:
        return {**base, "no_pick_reason":
                f"strength score unusable ({len(strength['used'])}/10 components) - no pivot"}
    if strength["side"] == "both" or tally["side"] == "both" or strength["side"] != tally["side"]:
        return {**base, "no_pick_reason":
                f"side disagreement: strength={strength['side']} "
                f"({strength['score']:+.2f}), tally={tally['side']} - no pivot"}
    side = strength["side"]
    if selection_mode()[0] == "directive":
        # [2026-10-08 WS5 D2] Side agreement is BOTH the 10-component strength
        # score and the F1-F10 family tally — and the tally's net on that side's
        # not_lose claim must be >= 2 (plan §WS5). `score_tally` reads F1-F10 in
        # directive mode (WS4), the same vocabulary a row's tally uses; failing
        # this bar means no pivot, and the fixture falls through to its next
        # non-Under candidate (never forced onto the ladder).
        tal = score_tally(ev, result_claim(side, "not_lose"),
                          lam_h=lam_h, lam_a=lam_a, lam_dc_h=lam_dc_h,
                          mu_team=mu_team, league_corners_mu=league_corners_mu)
        if tal["c"] - tal["x"] < 2:
            return {**base, "no_pick_reason":
                    f"family tally {side} not_lose: C'={tal['c']} X'={tal['x']} net < 2 - no pivot"}
    ranked = [evaluate_rung(r, ev, p_cover, model_weight, lam_h=lam_h, lam_a=lam_a,
                            lam_dc_h=lam_dc_h, mu_team=mu_team,
                            league_corners_mu=league_corners_mu)
              for r in ah_pivot_rungs(side, ah_ladder, dnb)]
    ranked.sort(key=lambda r: (bool(r["reasons"]), -r["rank_key"], r["odds"]))
    winner = ranked[0] if ranked and not ranked[0]["reasons"] else None
    reason = None
    if winner is None:
        reason = (f"{len(ranked)} AH rung(s) offered for {side}, none cleared the Value bars"
                  " - no pick for this fixture (valid outcome, never padding)")
    return {**base, "side": side, "ranked": ranked, "winner": winner, "no_pick_reason": reason}


def build_under_pivot_candidates(ev: dict, trigger: dict, strength_components: list[dict],
                                 ah_ladder: dict | None, p_cover: PCover,
                                 dnb: dict | None = None,
                                 model_weight: float = PIVOT_MAX_MODEL_WEIGHT, *,
                                 lam_h: float | None = None,
                                 lam_a: float | None = None,
                                 lam_dc_h: float | None = None,
                                 mu_team: float | None = None,
                                 league_corners_mu: float | None = None) -> list[dict]:
    """[] or [one pivot pick]. The pick is flagged ``stake_pct`` 0.25
    (pivot ledger n < 50; staking.py owns the switch). ``lam_h``/``lam_a``:
    see ``evaluate_rung``."""
    d = plan_under_pivot(ev, trigger, strength_components, ah_ladder, p_cover, dnb, model_weight,
                         lam_h=lam_h, lam_a=lam_a, lam_dc_h=lam_dc_h,
                         mu_team=mu_team, league_corners_mu=league_corners_mu)
    if not d:
        return []
    # [2026-10-08 WS5 D2] Directive: return EVERY rung that carries no local bar
    # failure (in directive mode `evaluate_rung` applies none — G1-G7 live in
    # `directive_select`), so the pattern-first key picks among passing rungs
    # like any other candidate. Legacy: the single legacy-key winner, exactly
    # as before (plan §6 criterion 7). Both modes return [] when the strength
    # score or the family tally refused the pivot — the fixture then falls
    # through to its next non-Under candidate (never forced onto the ladder).
    if selection_mode()[0] == "directive":
        winners = [r for r in d.get("ranked") or [] if not r.get("reasons")]
    else:
        winners = [d["winner"]] if d.get("winner") is not None else []
    if not winners:
        return []
    home, away = ev.get("home"), ev.get("away")
    fixture_id = ev.get("eventId") or ev.get("fixture_id") or f"{home}|{away}"
    out: list[dict] = []
    for win in winners:
        w = {k: v for k, v in win.items() if k != "reasons"}
        out.append({**w, "fixture_id": str(fixture_id), "home": home, "away": away,
                    "dqs": ev.get("dqs"),
                    "kickoff_utc": ev.get("kickoff_utc") or ev.get("kickoffUtc"),
                    "is_under": False, "is_pivot": True, "gate_reasons": [], "track": "value",
                    "regime": "pivot", "pivoted_from": trigger.get("under_label"),
                    "pivot_clause": d["clause"], "strength_score": d["strength"]["score"],
                    "stake_pct": PIVOT_STAKE_PCT})
    return out
