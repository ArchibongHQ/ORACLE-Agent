"""[2026-10-08 WS5] The DIRECTIVE selection policy (plan §2 G1-G7 + §8 board rules).

D7 ("pattern-first"): ``c`` (the F1-F10 family tally) LEADS, and within a
``c``-tier p_ship, edge, odds and DQ are mere tiebreakers — the legacy
``EV_ship * (1 + 0.05C' - 0.05X')`` key is retired here because it only
multiplies a *tie* by the tally while an EV-rich leg with 3 families could
still outrank a 5-family one. Senior men's fixtures get ``+SENIOR_PRIORITY_BOOST``
in the key ONLY — never in a gate (plan §8 D7).

``ORACLE_SELECTION_MODE=legacy`` does NOT come through this module: ``run.py``
dispatches to ``selection.select_board`` for that, and the legacy board stays
byte-for-byte (plan §6 criterion 7). This module is default-mode code.

Board shape (§8):
  * one pick per analysed fixture, best candidate by the pattern key;
  * NO BET enum + ``closest_candidate.why_rejected`` for every fixture with no
    pick (``no_bet`` list on the result — plan WS6 renders it);
  * no league-family cap (removed D6), ceiling ``CEILING`` = 39 never padded;
  * opposite-side ties -> keep the side with >= 2 more families, else NO BET
    ``CONFLICTING_SIGNALS``; §8 near-tie tolerances -> ``CONFLICTING_SIGNALS``;
  * Under legs never ship (hard rule; they are pivoted upstream in
    ``candidates.build_fixture`` via ``pivot.py`` — D2).

Stake is half-Kelly capped at 5% of bankroll (plan §4.1 amendments: the legacy
S6 bands — banker 0.5%, pivot 0.25%, value quarter-Kelly capped 2% — are a
legacy-mode policy only). Confidence, union gate and the senior marker reuse
the §2 constants from ``directive.py``.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Iterable

from . import claims
from .directive import (AGREEMENT_MAX_GAP, DQ_MIN, EDGE_MIN, EV_MIN_EXCLUSIVE,
                        KELLY_CAP, KELLY_MULTIPLIER, MIN_FAMILIES, MIN_FAMILY_MARGIN,
                        ODDS_MIN_EXCLUSIVE, TIE_DQ, TIE_EDGE, TIE_ODDS, TIE_P,
                        UNION_OVER_MIN_P, UNION_SIDE_MIN_P)
from .evidence import contradiction_veto
from .gates_policy import KICKOFF_HARD_BUFFER_MINUTES, is_under_goals, minutes_to_kickoff
from .selection import _contract_row, side_of
from .staking import push_aware_kelly

CEILING = 39                 # a CEILING, never a quota (rule 1 / D7)

#: [2026-10-08 WS5] D7: senior men's fixtures rank ``c + 2`` (rank only).
SENIOR_PRIORITY_BOOST = 2

#: D7 amendment: the legacy ``_WOMEN_YOUTH`` marker (report.py) plus the
#: youth-band spellings the feed uses for U18-U23 / "Under NN" leagues.
_NON_SENIOR_RES = re.compile(
    r"\b(women'?s?|ladies|female|girls|youth|juniors?|academy|reserves?"
    r"|u1[89]|u2[0-3]|under\s?\d{1,2})\b", re.IGNORECASE)

#: G2-G7 only — the trigger for the D2 pivot deliberately ignores the Under
#: ban (an Under leg is exactly what can trigger it).
_TRIGGER_GATES = ("G2", "G3", "G4", "G5", "G6", "G7")

#: Opposite sides of one market line (the §8 conflict rule). Draw is not a
#: side with an opposite in a two-way sense — dc_1x/dc_x2 carry home/away.
_OPPOSITES = (("home", "away"), ("over", "under"), ("yes", "no"))

#: The §2 NO BET enum (plan WS5 table). Any new failure must be added here.
NO_BET_REASONS = ("NO_MARKET_PASSED_GATES", "ODDS_TOO_LOW", "NO_POSITIVE_EV",
                  "INSUFFICIENT_DATA", "CONFLICTING_SIGNALS", "BETTING_CLOSED")


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _dq_norm(v: Any) -> float:
    """DQ as 0..1. The engine stamps DQ on the 0-100 scale (``data_quality_score``),
    the directive gates read 0..1 (DQ_MIN = 0.70); values <= 1.5 are already
    normalised (hand-built tests), everything else is divided by 100."""
    f = _num(v)
    if f is None:
        return 0.0                     # absent DQ fails G6 (fail-closed)
    return f / 100.0 if f > 1.5 else f


def _implied(odds: float | None) -> float | None:
    """G3/G4 reference: ``1/odds``, vig INCLUDED (plan §2 — not the de-vigged fair)."""
    if odds is None or odds <= 1.0:
        return None
    return 1.0 / odds


def _p_push(cand: dict) -> float:
    pp = _num(cand.get("p_push")) or 0.0
    return min(1.0, max(0.0, pp))


def _push_aware_ev(cand: dict) -> float | None:
    """``(1 - p_push) * (p_ship*odds - 1)`` — recomputed from the canonical
    contract fields, never trusted from a payload key (same rule as §4.7)."""
    p, odds = _num(cand.get("p_ship")), _num(cand.get("odds"))
    if p is None or odds is None:
        return None
    return (1.0 - _p_push(cand)) * (p * odds - 1.0)


def edge_vs_implied(cand: dict) -> float | None:
    """G3 edge: ``p_ship - 1/odds`` (both the gate and the pattern key use this
    basis — deliberately NOT ``p_ship - q_fair``, which is the legacy S1 edge)."""
    p, imp = _num(cand.get("p_ship")), _implied(_num(cand.get("odds")))
    if p is None or imp is None:
        return None
    return p - imp


# --- D7 senior marker -----------------------------------------------------------
def is_senior_mens(league: Any = None, home: Any = None, away: Any = None) -> bool:
    """D7: NO boost for women's / youth fixtures — every string checked, so a
    "Women's Super League" league name AND an "U21" team name both disqualify."""
    return not any(_NON_SENIOR_RES.search(str(s)) for s in (league, home, away) if s)


def senior_mens_boost(cand: dict) -> int:
    fx = cand.get("fixture") or {}
    return SENIOR_PRIORITY_BOOST if is_senior_mens(
        cand.get("league") or fx.get("league"),
        cand.get("home") or fx.get("home"),
        cand.get("away") or fx.get("away")) else 0


# --- G1-G7 (plan §2) -------------------------------------------------------------
GATE_ORDER = ("G1", "G2", "G3", "G4", "G5", "G6", "G7")

GATE_TEXT = {
    "G1": "market exists (id, partner fair, usable odds)",
    "G2": f"odds > {ODDS_MIN_EXCLUSIVE} (exclusive)",
    "G3": f"edge p - 1/odds >= {EDGE_MIN}",
    "G4": f"push-aware EV > {EV_MIN_EXCLUSIVE} (exclusive)",
    "G5": f">= {MIN_FAMILIES} independent families vote +1 (F7 tie-breaker cannot be one of the required three)",
    "G6": f"data quality >= {DQ_MIN}",
    "G7": "no equal-or-stronger contradiction (C' - X' >= 2)",
}


def _f7_voted_plus1(cand: dict) -> bool:
    """Did F7 (H2H) cast a +1 vote on THIS leg's tally? Directive P5: F7 is a
    tiebreaker, so G5 needs ``c - [F7] >= 2`` — the required three can never be
    padded by H2H alone (plan §2 G5, §7 S7)."""
    for r in (cand.get("tally") or {}).get("families") or []:
        if str(r.get("family")) == "F7":
            return r.get("vote") == 1
    return False


def gate_candidate(cand: dict) -> dict:
    """Evaluate G1-G7 for one candidate -> ``{"G1": {"ok": bool, "detail": str|None}, ...}``.

    Pure and clock-free: the kickoff / Under-ban / uncomputable / unsettleable
    hard rules live in ``hard_rule_reason`` (they are NOT part of G1-G7 — plan
    §2 lists the four hard rules separately from the seven gates)."""
    odds = _num(cand.get("odds"))
    q = _num(cand.get("q_fair"))
    p = _num(cand.get("p_ship"))
    c = int(cand.get("c") or 0)
    x = int(cand.get("x") or 0)
    dq = _dq_norm(cand.get("dqs"))
    imp = _implied(odds)
    edge = None if (p is None or imp is None) else p - imp
    ev = _push_aware_ev(cand)
    f7 = _f7_voted_plus1(cand)

    g: dict[str, dict] = {}
    ok1 = bool(cand.get("market_id")) and odds is not None and odds > 1.0 \
        and q is not None and 0.0 < q < 1.0
    g["G1"] = {"ok": ok1,
               "detail": None if ok1 else
               f"market_id={cand.get('market_id')!r} odds={odds} q_fair={q}"}
    ok2 = odds is not None and odds > ODDS_MIN_EXCLUSIVE
    g["G2"] = {"ok": ok2, "detail": None if ok2 else f"odds {odds} <= {ODDS_MIN_EXCLUSIVE}"}
    ok3 = edge is not None and edge >= EDGE_MIN
    g["G3"] = {"ok": ok3, "detail": None if ok3 else
               f"edge {(edge if edge is not None else float('nan')):+.4f} < {EDGE_MIN} "
               f"vs implied {imp if imp is not None else 'n/a'}"}
    ok4 = ev is not None and ev > EV_MIN_EXCLUSIVE
    g["G4"] = {"ok": ok4, "detail": None if ok4 else
               f"EV {(ev if ev is not None else float('nan')):+.4f} <= {EV_MIN_EXCLUSIVE} (push-aware)"}
    # G5 amended (§7 S7): BOTH bars — at least MIN_FAMILIES votes in total AND
    # at least 2 of them from outside F7, so H2H can vote but can never BE one
    # of the required three (c=2 with an F7 vote must still fail).
    ok5 = c >= MIN_FAMILIES and (c - f7) >= 2
    g["G5"] = {"ok": ok5, "detail": None if ok5 else
               f"C'={c}{' minus F7' if f7 else ''} needs >= {MIN_FAMILIES} families "
               f"and >= 2 non-F7 votes"}
    ok6 = dq >= DQ_MIN
    g["G6"] = {"ok": ok6, "detail": None if ok6 else f"DQ {dq:.2f} < {DQ_MIN}"}
    ok7 = not contradiction_veto(c, x)
    g["G7"] = {"ok": ok7, "detail": None if ok7 else f"C'={c} X'={x}: contradiction >= support"}
    return g


def passes_all_gates(gates: dict) -> bool:
    return all(gates[k]["ok"] for k in GATE_ORDER if k in gates)


def hard_rule_reason(cand: dict, *, now: datetime | None = None) -> str | None:
    """The four hard rules that stop a pick (D6, plan §2 WS5) — everything else
    is a *risk*, never a veto. Checked per candidate; the fixture-level mirror
    (banned / no book / already started) lives in ``select_board``."""
    if is_under_goals(cand.get("market_type")) or bool(cand.get("is_under")):
        return "under_never_ships: an Under never ships as itself (AH pivot owns it)"
    if (cand.get("tally") or {}).get("uncomputable"):
        return claims.UNCOMPUTABLE_SIGNALS
    if claims.settle_gate_reason(cand.get("market_type")):
        return claims.UNSETTLEABLE_MARKET
    if now is not None:
        m = minutes_to_kickoff(cand.get("kickoff_utc"), now)
        if m is None:
            return (f"betting_closed: kickoff unparseable "
                    f"({KICKOFF_HARD_BUFFER_MINUTES}-min buffer unverifiable)")
        if m <= 0:
            return "betting_closed: kickoff passed"
        if m < KICKOFF_HARD_BUFFER_MINUTES:
            return (f"betting_closed: kickoff inside {KICKOFF_HARD_BUFFER_MINUTES}-min "
                    f"hard buffer ({m:.0f} min)")
    return None


# --- union rule (§5 D4) -----------------------------------------------------------
def union_gate(cand: dict) -> tuple[bool, str | None]:
    """D4 for ``(home|away)_or_over25``: ``p_side >= 0.60 AND p_O2.5 >= 0.62 AND
    p_side > p_other`` — all three from the model 1X2/O2.5 the fixture stamped
    (``cand["probs"]``). Non-union legs pass untouched."""
    mt = str(cand.get("market_type") or "")
    if not mt.endswith("_or_over25"):
        return True, None
    side = side_of(cand)
    probs = cand.get("probs") or {}
    if side not in ("home", "away"):
        return False, "union gate: side unresolved"
    p_side = _num(probs.get(side))
    p_other = _num(probs.get("away" if side == "home" else "home"))
    p_over = _num(probs.get("over25"))
    if p_side is None or p_other is None or p_over is None:
        return False, "union gate: fixture P(team)/P(other)/P(O2.5) missing"
    if p_side < UNION_SIDE_MIN_P:
        return False, f"union: P({side}) {p_side:.3f} < {UNION_SIDE_MIN_P}"
    if p_over < UNION_OVER_MIN_P:
        return False, f"union: P(O2.5) {p_over:.3f} < {UNION_OVER_MIN_P}"
    if p_side <= p_other:
        return False, f"union: P({side}) {p_side:.3f} <= P(other) {p_other:.3f}"
    return True, None


# --- D7 pattern-first key + §8 ties -----------------------------------------------
def pattern_key(cand: dict, *, boost: int | None = None) -> tuple:
    """``(-(c + boost), -p_ship, -edge, -odds, -dq)`` (plan §8 D7) — smaller sorts
    first (``sorted`` ascending). ``boost`` defaults to the senior-men's D7
    boost; pass 0 to compare raw-tally ranks (e.g. the D2 trigger)."""
    b = senior_mens_boost(cand) if boost is None else boost
    edge = edge_vs_implied(cand)
    return (-(int(cand.get("c") or 0) + b),
            -(_num(cand.get("p_ship")) or 0.0),
            -(edge if edge is not None else -math.inf),
            -(_num(cand.get("odds")) or 0.0),
            -_dq_norm(cand.get("dqs")))


def tied(a: dict, b: dict) -> bool:
    """§8 tie: same C' AND every field within tolerance — the fixture has no
    defensible single pick, so it becomes NO BET CONFLICTING_SIGNALS."""
    if int(a.get("c") or 0) != int(b.get("c") or 0):
        return False
    pa, pb = _num(a.get("p_ship")) or 0.0, _num(b.get("p_ship")) or 0.0
    ea, eb = edge_vs_implied(a), edge_vs_implied(b)
    ea = ea if ea is not None else 0.0
    eb = eb if eb is not None else 0.0
    oa, ob = _num(a.get("odds")) or 0.0, _num(b.get("odds")) or 0.0
    da, db = _dq_norm(a.get("dqs")), _dq_norm(b.get("dqs"))
    return (abs(pa - pb) <= TIE_P and abs(ea - eb) <= TIE_EDGE
            and abs(oa - ob) <= TIE_ODDS and abs(da - db) <= TIE_DQ)


def _line_key(cand: dict) -> tuple:
    return (str(cand.get("fixture_id")), str(cand.get("market_id")),
            str(cand.get("specifier")))


def opposite_side_pair(a: dict, b: dict) -> bool:
    """Two passing legs on opposite sides of the SAME market line (§8 conflict
    rule): same fixture + market id + specifier, complementary ``side``."""
    if _line_key(a) != _line_key(b):
        return False
    sa, sb = side_of(a), side_of(b)
    return any((sa, sb) == pair or (sb, sa) == pair for pair in _OPPOSITES)


# --- §10 shared helpers (WS6 reads these too) -------------------------------------
def confidence_of(cand: dict) -> float:
    """``0.5*p_ship + 0.3*min(1, c/6) + 0.2*dq`` (plan §6/§10) clamped to [0, 1]."""
    p = min(1.0, max(0.0, _num(cand.get("p_ship")) or 0.0))
    c = min(1.0, max(0.0, float(int(cand.get("c") or 0)) / 6.0))
    dq = min(1.0, max(0.0, _dq_norm(cand.get("dqs"))))
    return min(1.0, max(0.0, 0.5 * p + 0.3 * c + 0.2 * dq))


def stake_pct_of(cand: dict) -> float:
    """Directive stake, PERCENT of bankroll: ``100 * min(KELLY_MULTIPLIER *
    kelly, KELLY_CAP)`` — half-Kelly, hard 5% cap (plan §4.1 amendments). The
    push-aware Kelly is ``staking.push_aware_kelly`` (a push refunds, so
    ``p_win`` here is the UNCONDITIONAL ``p_ship * (1 - p_push)``)."""
    odds = _num(cand.get("odds"))
    p = _num(cand.get("p_ship")) or 0.0
    pp = _p_push(cand)
    if odds is None:
        return 0.0
    kelly = push_aware_kelly(p * (1.0 - pp), pp, odds)
    return 100.0 * min(KELLY_MULTIPLIER * kelly, KELLY_CAP)


def kelly_fraction_of(cand: dict) -> float:
    """The FULL push-aware Kelly fraction (§10 ``pick.kelly_fraction``)."""
    odds = _num(cand.get("odds"))
    p = _num(cand.get("p_ship")) or 0.0
    pp = _p_push(cand)
    return 0.0 if odds is None else push_aware_kelly(p * (1.0 - pp), pp, odds)


def track_of(cand: dict) -> str:
    """The row's ``track`` label ONLY (the schema enum is value|banker|supported
    and report.py keys on it). In directive mode the Value/Banker *bands* are
    retired (D6) — this is the §10 presentation label: short odds + high p reads
    "banker", everything else "value". Never gates, never stakes."""
    return ("banker" if (_num(cand.get("odds")) or math.inf) <= 1.45
            and (_num(cand.get("p_ship")) or 0.0) >= 0.78 else "value")


# --- why rejected / NO BET ---------------------------------------------------------
def why_rejected(cand: dict, gates: dict | None = None) -> str:
    """Plain-English first failure in G1..G7 order with the actual numbers."""
    g = gates if gates is not None else gate_candidate(cand)
    for k in GATE_ORDER:
        if not g[k]["ok"]:
            return f"{k} failed: {g[k]['detail']} ({GATE_TEXT[k]})"
    if is_under_goals(cand.get("market_type")) or bool(cand.get("is_under")):
        return "Under never ships as itself (AH pivot owns it)"
    return "passed G1-G7 but lost the fixture to a higher-ranked leg"


def _rank_all(cands: Iterable[dict]) -> list[dict]:
    return sorted(cands, key=lambda c: (pattern_key(c), str(c.get("market_type"))))


def closest_candidate(cands: Iterable[dict]) -> dict | None:
    """The fixture's closest candidate: best by the pattern key *ignoring the
    value gates* (G2/G3/G4) — i.e. rank everything that survives the non-value
    gates G1/G5/G6/G7 first, falling back to the whole pool."""
    cl = list(cands)
    if not cl:
        return None
    non_value = [c for c in cl
                 if all(gate_candidate(c)[k]["ok"] for k in ("G1", "G5", "G6", "G7"))]
    return _rank_all(non_value or cl)[0]


def _no_bet_from_gates(cand: dict | None) -> tuple[str, str, dict]:
    """(enum, detail, closest_candidate) for a fixture with candidates but no
    passing pick. Enum mapping follows the plan's NO BET table: G2 alone ->
    ODDS_TOO_LOW; G3 or G4 -> NO_POSITIVE_EV; G7 (or an agreement break) ->
    CONFLICTING_SIGNALS; G6 -> INSUFFICIENT_DATA; anything else ->
    NO_MARKET_PASSED_GATES."""
    if cand is None:
        return ("NO_MARKET_PASSED_GATES", "no priced market on this fixture",
                {"market": None, "why_rejected": "no priced market"})
    g = gate_candidate(cand)
    failed = [k for k in GATE_ORDER if not g[k]["ok"]]
    detail = "; ".join(g[k]["detail"] or GATE_TEXT[k] for k in failed)
    label = str(cand.get("label") or cand.get("market_type"))
    closest = {"market": label, "why_rejected": why_rejected(cand, g)}
    if not failed:
        # Gates passed yet nothing shipped: agreement break (§4.7 D1) or the
        # G7-level conflict/tie handled by the caller — report what we know.
        if cand.get("agreement_ok") is False:
            return ("CONFLICTING_SIGNALS",
                    f"model/empirical agreement break: |p_model - p_empirical| > {AGREEMENT_MAX_GAP}",
                    closest)
        return ("NO_MARKET_PASSED_GATES", "gates passed but the fixture was not crowned", closest)
    if failed == ["G2"]:
        return ("ODDS_TOO_LOW", detail, closest)
    if "G3" in failed or "G4" in failed:
        return ("NO_POSITIVE_EV", detail, closest)
    if failed == ["G7"]:
        return ("CONFLICTING_SIGNALS", detail, closest)
    if failed == ["G6"]:
        return ("INSUFFICIENT_DATA", detail, closest)
    return ("NO_MARKET_PASSED_GATES", detail, closest)


# --- per-fixture judging ------------------------------------------------------------
def _no_bet_entry(fid: str, fx: dict, enum: str, detail: str,
                  closest: dict | None = None, *, reserve: dict | None = None) -> dict:
    home, away = fx.get("home"), fx.get("away")
    e = {"fixture_id": fid,
         "fixture": f"{home} v {away}" if home and away else str(fid),
         "kickoff_utc": fx.get("kickoffUtc") or fx.get("kickoff_utc"),
         "league": fx.get("league"),
         "reason": enum, "detail": detail,
         "closest_candidate": closest or {"market": None, "why_rejected": detail}}
    if reserve is not None:
        e["reserve"] = reserve          # board-ceiling case: pick shown as reserve
    return e


def _judge_fixture(fid: str, fx: dict, cands: list[dict], *, now: datetime) -> dict:
    """-> ``{"pick": dict|None, "no_bet": entry|None, "census": {...}}`` after the
    fixture pre-gates (D6), the four hard rules, the union gate, G1-G7, the §8
    opposite-side conflict and the §8 tie rule."""
    census: dict[str, int] = {}
    status = str(fx.get("status") or "ANALYZED")

    if status == "BANNED":
        return {"pick": None, "no_bet": _no_bet_entry(
            fid, fx, "BETTING_CLOSED", "banned by owner (bannedEventIds)",
            {"market": None, "why_rejected": "fixture banned by owner; never booked"}),
            "supported": None, "census": census}
    # fixture pre-gates — plan §11: NO BET lines, never silent skips.
    if status == "SKIPPED_STARTED":
        d = "betting closed: kickoff within 10 min or already started"
        return {"pick": None, "no_bet": _no_bet_entry(
            fid, fx, "BETTING_CLOSED", d, {"market": None, "why_rejected": d}),
            "supported": None, "census": census}
    if status in ("INSUFFICIENT_DATA", "NO_GRANULAR"):
        d = ("no bookmaker markets scraped (feed empty)" if status == "INSUFFICIENT_DATA"
             else "no granular goals data in feed (thin-data fixture analysed but unpriceable)")
        return {"pick": None, "no_bet": _no_bet_entry(
            fid, fx, "INSUFFICIENT_DATA", d, {"market": None, "why_rejected": d}),
            "supported": None, "census": census}
    ko = fx.get("kickoffUtc") or fx.get("kickoff_utc")
    if ko is not None:
        m = minutes_to_kickoff(ko, now)
        if m is None or m < KICKOFF_HARD_BUFFER_MINUTES:
            d = ("betting closed: kickoff unparseable (10-min buffer unverifiable)" if m is None
                 else "betting closed: kickoff within 10 min or already started" if m <= 0
                 else f"betting closed: kickoff {m:.0f} min away (< 10)")
            return {"pick": None, "no_bet": _no_bet_entry(
                fid, fx, "BETTING_CLOSED", d, {"market": None, "why_rejected": d}),
                "supported": None, "census": census}

    # candidate-level: hard rules -> union -> G1..G7
    passing: list[dict] = []
    for c in cands:
        hard = hard_rule_reason(c, now=now)
        if hard is not None:
            key = hard.split(":")[0].strip()
            census[key] = census.get(key, 0) + 1
            continue
        ok, _why = union_gate(c)
        if not ok:
            census["UNION_WEAK"] = census.get("UNION_WEAK", 0) + 1
            continue
        g = gate_candidate(c)
        if passes_all_gates(g):
            passing.append(c)
        else:
            for k in GATE_ORDER:
                if not g[k]["ok"]:
                    census[k] = census.get(k, 0) + 1
    # §8 opposite-side conflict: keep the side with >= 2 more families, else NO BET.
    if passing:
        drop_ids: set[int] = set()
        for i, a in enumerate(passing):
            for j, b in enumerate(passing):
                if j <= i or id(a) in drop_ids or id(b) in drop_ids:
                    continue
                if not opposite_side_pair(a, b):
                    continue
                ca, cb = int(a.get("c") or 0), int(b.get("c") or 0)
                if ca >= cb + MIN_FAMILY_MARGIN:
                    drop_ids.add(id(b))
                elif cb >= ca + MIN_FAMILY_MARGIN:
                    drop_ids.add(id(a))
                else:
                    census["CONFLICT"] = census.get("CONFLICT", 0) + 1
                    return {"pick": None, "no_bet": _no_bet_entry(
                        fid, fx, "CONFLICTING_SIGNALS",
                        f"both sides of {a.get('label')!r} pass gates but neither leads by "
                        f"{MIN_FAMILY_MARGIN}+ families (C' {ca} v {cb})",
                        {"market": str(a.get("label")), "why_rejected":
                         "opposite-side conflict: keep the side with >= 2 more families, else NO BET"}),
                        "supported": None, "census": census}
        passing = [c for c in passing if id(c) not in drop_ids]

    if not passing:
        enum, detail, cl = _no_bet_from_gates(closest_candidate(cands))
        return {"pick": None, "no_bet": _no_bet_entry(fid, fx, enum, detail, cl),
                "supported": None, "census": census}

    ranked = _rank_all(passing)
    if len(ranked) >= 2 and tied(ranked[0], ranked[1]):
        census["TIE"] = census.get("TIE", 0) + 1
        a, b = ranked[0], ranked[1]
        return {"pick": None, "no_bet": _no_bet_entry(
            fid, fx, "CONFLICTING_SIGNALS",
            f"{a.get('label')} v {b.get('label')}: C'={a.get('c')} tied within §8 tolerance "
            f"(p ±{TIE_P}, edge ±{TIE_EDGE}, odds ±{TIE_ODDS}, dq ±{TIE_DQ}) — no defensible pick",
            {"market": str(a.get("label")), "why_rejected": why_rejected(a)}),
            "supported": None, "census": census}
    return {"pick": ranked[0], "no_bet": None, "supported": None, "census": census}

# --- the board (§8) -----------------------------------------------------------------
def _row(cand: dict, *, track: str, tier: str) -> dict:
    """A contract row (report.py adapts it) plus the directive evidence: the
    pattern key, the seven gates, the risk lines, half-Kelly stake, confidence."""
    return _contract_row(
        cand,
        track=track, tier=tier,
        pattern_key=pattern_key(cand),
        stake_pct=0.0 if track == "supported" else stake_pct_of(cand),
        kelly_fraction=kelly_fraction_of(cand),
        confidence=confidence_of(cand),
        edge_implied=edge_vs_implied(cand),
        implied=_implied(_num(cand.get("odds"))),
        gates=gate_candidate(cand),
        risks=list(cand.get("risks") or cand.get("policy_risks") or []),
        ev_used=_push_aware_ev(cand),
        margin_unknown=_num(cand.get("margin")) is None,
    )


def select_board(candidates: Iterable[dict], *, fixtures: Iterable[dict] | None = None,
                 banned: Iterable[Any] | None = None, now: datetime | None = None,
                 ceiling: int = CEILING, ledger_n: int = 0) -> dict:
    """Directive mode's ``select_board`` — same return shape as the legacy one
    (``status``/``reason``/``rows``/``supported``/``dropped``/``census``) PLUS
    ``no_bet``: one entry per fixture without a pick (plan §11 — every analysed
    fixture appears with a pick OR a reason + closest candidate).

    ``fixtures`` is the run's fixture list (carrying ``status``), ``banned`` the
    owner's bannedEventIds (ids or fixture dicts). ``ledger_n`` is accepted for
    call-site parity with the legacy signature; the directive stake is Kelly
    from the first settled leg (no pivot flat-stake window)."""
    now = now if now is not None else datetime.now(timezone.utc)
    fx_list = [f for f in (fixtures or [])]
    fx_by: dict[str, dict] = {str(f.get("eventId")): f for f in fx_list}
    order: list[str] = [str(f.get("eventId")) for f in fx_list]
    by_fx: dict[str, list[dict]] = {}
    for c in candidates or []:
        fid = str(c.get("fixture_id"))
        by_fx.setdefault(fid, []).append(c)
        if fid not in fx_by:
            fx_by.setdefault(fid, {})
        if fid not in order:
            order.append(fid)
    banned_ids: set[str] = set()
    for b in banned or []:
        if isinstance(b, dict):
            fid = str(b.get("eventId"))
            fx_by.setdefault(fid, {**b, "status": "BANNED"})
        else:
            fid = str(b)
            fx_by.setdefault(fid, {"eventId": fid, "status": "BANNED"})
        banned_ids.add(fid)
        if fid not in order:
            order.append(fid)


    gated: dict[str, int] = {}
    flags: dict[str, int] = {}          # conflict/tie/union outcomes — NOT gates
    no_bet: list[dict] = []
    judged: list[tuple[str, dict, dict]] = []
    for fid in order:
        fx = fx_by.get(fid) or {}
        if fid in banned_ids:
            fx = {**fx, "status": "BANNED"}
        j = _judge_fixture(fid, fx, by_fx.get(fid, []), now=now)
        for k, v in (j.get("census") or {}).items():
            if k in ("CONFLICT", "TIE", "UNION_WEAK"):
                flags[k] = flags.get(k, 0) + v
            else:
                gated[k] = gated.get(k, 0) + v
        judged.append((fid, fx, j))

    crowned = [(fid, fx, j) for fid, fx, j in judged if j.get("pick")]
    crowned.sort(key=lambda t: (pattern_key(t[2]["pick"]), t[0]))

    rows: list[dict] = []
    no_bet_enum: dict[str, int] = {}
    ceiling_cut = 0
    ceiling_dropped: list[dict] = []
    for n, (fid, fx, j) in enumerate(crowned):
        cand = j["pick"]
        track = track_of(cand)
        row = _row(cand, track=track, tier=track)
        if n < ceiling:
            rows.append(row)
            j["row"] = row
            continue
        # Never padded: the pick beyond 39 shows as a reserve on a NO BET entry
        # whose enum is the catch-all (plan §11 NO BET table).
        ceiling_cut += 1
        e = _no_bet_entry(fid, fx, "NO_MARKET_PASSED_GATES",
                          f"board ceiling {ceiling} reached (a ceiling, never a quota) — "
                          f"pick shown as reserve",
                          {"market": str(cand.get("label")), "why_rejected": why_rejected(cand)},
                          reserve=row)
        no_bet.append(e)
        no_bet_enum[e["reason"]] = no_bet_enum.get(e["reason"], 0) + 1
        ceiling_dropped.append({"fixture_id": fid, "label": cand.get("label"),
                                "reason": "slate_full",
                                "detail": f"board ceiling {ceiling} reached (never padded)"})

    # supported tier (§4.3a + plan WS5): fixtures WITHOUT a money pick whose best
    # candidate has C' >= 5, X' = 0 and passes G1/G2/G6 — stake 0, never gates.
    supported: list[dict] = []
    for fid, fx, j in judged:
        if j.get("pick"):
            continue
        if j.get("no_bet") and j["no_bet"]["reason"] == "BETTING_CLOSED":
            if j["no_bet"]:
                no_bet.append(j["no_bet"])
                no_bet_enum[j["no_bet"]["reason"]] = no_bet_enum.get(j["no_bet"]["reason"], 0) + 1
            continue                       # closed fixtures carry no rows at all
        for c in _rank_all(by_fx.get(fid, [])):
            if hard_rule_reason(c, now=now) is not None:
                continue
            if int(c.get("c") or 0) < 5 or int(c.get("x") or 0) != 0:
                continue
            g = gate_candidate(c)
            if not all(g[k]["ok"] for k in ("G1", "G2", "G6")):
                continue
            supported.append(_row(c, track="supported", tier="supported"))
            break
        if j.get("no_bet"):
            no_bet.append(j["no_bet"])
            no_bet_enum[j["no_bet"]["reason"]] = no_bet_enum.get(j["no_bet"]["reason"], 0) + 1
    supported = supported[:max(0, ceiling - len(rows))]

    census = {"analysed": len(order), "crowned": len(crowned), "rows": len(rows),
              "supported": len(supported), "ceiling_cut": ceiling_cut,
              "senior_boosted": sum(1 for _, _, j in crowned if senior_mens_boost(j["pick"])),
              "gated": dict(sorted(gated.items())),
              "flags": dict(sorted(flags.items())),
              "no_bet": dict(sorted(no_bet_enum.items()))}
    if rows:
        return {"status": "OK", "reason": None, "rows": rows, "supported": supported,
                "dropped": ceiling_dropped, "census": census, "no_bet": no_bet}
    if ceiling_cut:
        reason = (f"no market passed G1-G7 on any fixture within the board ceiling {ceiling} "
                  f"(a ceiling, never a quota)")
    elif no_bet:
        dom = sorted(no_bet_enum.items(),
                     key=lambda kv: (-kv[1], NO_BET_REASONS.index(kv[0])
                                     if kv[0] in NO_BET_REASONS else 99))[0][0]
        first = next(e for e in no_bet if e["reason"] == dom)
        reason = f"{dom}: {first['detail']}"
    else:
        reason = "no fixtures analysed"
    return {"status": "NO_BET", "reason": reason, "rows": [], "supported": supported,
            "dropped": [], "census": census, "no_bet": no_bet}
