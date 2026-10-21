"""Selection policy v3 over priced candidates (plan §4.1 `selection.py`, §4.3,
§4.3a, owner rules 1, 2, 4, 7, 8).

Ported from ``packages/engine/src/marketsV3/selectionV3.ts`` (constants, S1
``passesS1``/``evaluateS1``, S2 ``substituteEquivalentExpressions``/
``expressionViewOf``, S4 ``rankKeyOf``/``fillBoardV3``, S6 via ``staking``)
and ``oracleBetMarketEngine.ts::runSelectionV3`` (the S1 -> S2 -> S4 -> S6
orchestration). The TS corroboration ``C`` is replaced by the direction-aware
tally C'/X' from ``evidence.py`` (§4.3).

NOT here (owned elsewhere): S3 Under -> AH pivot (``pivot.py`` emits pivot
legs as ordinary candidates with ``is_pivot=True``); S5 kickoff lead time,
DQS, G1-G7, news, VL-1..10 (``gates.py`` reports failures through
``gate_reasons``). No clock is read here.

CANONICAL CANDIDATE CONTRACT (shared with pivot.py, gates_policy.py,
report.py; one dict per priced market leg, extra keys carried through):
    fixture_id    str    fixture identity — the one-pick-per-fixture key
    market_type   str    contract MarketType (e.g. "over25", "dnb_home")
    label         str    human market label
    side          'home'|'away'|'draw'|'over'|'under'|'yes'|'no'|None
                         direction of the leg; part of the S2 claim key so
                         opposite sides (dc_1x vs dc_x2) never substitute.
                         None -> inferred from market_type.
    odds          float  offered decimal price
    q_fair        float  de-vigged fair prob of WIN conditional on no push,
                         from the same-market/same-line partner (0 < q < 1)
    p_ship        float  model P(win | no push) — directly comparable to
                         q_fair. For a market that cannot push this is P(win).
    p_push        float  model P(push) for DNB / whole-line AH (default 0.0)
    ev_ship       float  push-aware EV at the offered price (fraction):
                         (1 - p_push) * (p_ship*odds - 1)
    margin        float|None  market overround as a fraction (None/NaN =
                         unmeasurable -> flagged ``margin_unknown``, not vetoed)
    c, x          int    C' / X' tally for this leg's own direction
    dqs           float  data-quality score 0-100
    is_under      bool   True for any Under-goals leg — never ships (rule 2)
    is_pivot      bool   an S3 pivot leg (0.25% stake while ledger n < 50)
    gate_reasons  list[str]  rule-gate failures; non-empty means the leg is
                         ineligible for every tier
    kickoff_utc   str    ISO kickoff (carried; S5 lives in gates)
    track         str    ASSIGNED here: "value" | "banker" | "supported"
  Edge is ALWAYS ``p_ship - q_fair`` (both conditional on no push); any
  incoming ``edge`` key is ignored and overwritten on output.
  optional:
    p_model       float  raw model probability (1X2 last-resort bar; else p_ship)
    sample_n      {"home": int|None, "away": int|None}  Banker needs each >= 5
    data_sources  int    independent sources; Banker needs >= 2 (absent = 0)
    data_weight_positive bool  lambda carries fixture data (absent = True)
    league        str    league family for the <= 6 per family cap (absent =
                         not capped)

Result (``select_board``):
    {"status": "OK"|"NO_BET", "reason": str|None,
     "rows": [...Value/Banker rows, best first, <= ceiling...],
     "supported": [...§4.3a rows, stake 0...],
     "dropped": [{"fixture_id","label","reason","detail"}...],
     "census": {...counts...}}
Every output row (rows and supported) is a copy of its candidate with the
contract keys guaranteed present — fixture_id, market_type, label, side,
odds, p_ship, p_push, q_fair, edge, ev_ship, margin, c, x, dqs, is_under,
is_pivot, gate_reasons, kickoff_utc, track — plus ``tier``, ``rank_key``,
``ev_used``, ``margin_unknown``, ``stake_pct``, optionally ``alternative``
(S2 expressions it displaced).
"""
from __future__ import annotations

import math
import re
from typing import Any

from . import evidence_engine as _shipped_policy
from .evidence import (contradiction_veto, meets_corroboration, rank_multiplier,
                       supported_tier_eligible)
from .gates_policy import is_under_goals as _is_under_market
from .staking import is_push_capable_market, stake_pct_v3

# --- ONE POLICY, ENUMERATED DEROGATIONS -------------------------------------
#
# [2026-10-22 P1] There is ONE admission policy in this repo:
# ``evidence_engine.admission()`` (evidence-only; the shipped default via
# ``run.py``'s ``selection_mode()`` dispatch). This module is NOT a second copy
# of it -- it is a PORT of ``packages/engine/src/marketsV3/selectionV3.ts``, and
# its numbers are pinned on BOTH sides (``packages/engine/test/selectionV3.test.ts``,
# ``test_selection_staking.py``), so the legacy bars cannot be deleted to "match"
# the shipped policy without breaking the port. What can drift -- and did -- is
# the reader's ability to tell policy from derogation.
#
# So every gate is declared exactly ONCE, here, with the shipped-policy value it
# departs from (``shipped``; ``None`` when the shipped policy has no such gate at
# all) and why it exists. ``test_selection_gates.py`` pins the set CLOSED and
# re-checks every ``shipped`` entry against the live policy table, so a new
# divergent gate -- or a policy change nobody propagated -- fails the build
# instead of quietly becoming "policy".
#
# Where the two agree the number is READ FROM the policy, never re-typed.
SHIPPED_POLICY: dict[str, Any] = _shipped_policy.DEFAULT_PARAMS
SHIPPED_ADMISSION = "evidence_engine.admission()"

LEGACY_DEROGATIONS: dict[str, dict[str, Any]] = {
    "value_max_divergence_pp": {
        "value": 0.15, "shipped": None,
        "why": "the shipped policy has NO |p-fair| ceiling: a 15pp gap is a "
               "distrusted-but-shippable signal, not a red flag (admission() "
               "docstring: any edge ceiling is not an admission test)",
    },
    "value_min_edge_pp": {
        "value": 0.015, "shipped": float(SHIPPED_POLICY["minEdge"]),
        "why": "selectionV3.ts's 1.5pp value-edge floor; the shipped policy asks "
               "only for a positive edge (minEdge = 0.0)",
    },
    "value_ev_floor_bands": {
        "value": ((1.15, 1.4, 0.01), (1.4, 2.0, 0.02), (2.0, 3.5, 0.035)),
        "shipped": float(SHIPPED_POLICY["minEv"]),
        "why": "selectionV3.ts prices the EV floor BY ODDS BAND; the shipped "
               "policy has one flat floor (minEv = 0.0)",
    },
    "banker_min_edge_pp": {
        "value": 0.01, "shipped": float(SHIPPED_POLICY["minEdge"]),
        "why": "the legacy Banker track has no counterpart in the shipped "
               "policy at all; its edge floor is 1pp",
    },
    "banker_max_divergence_pp": {
        "value": 0.10, "shipped": None,
        "why": "as value_max_divergence_pp, tighter for the Banker track",
    },
    "value_max_market_margin": {
        "value": 0.12, "shipped": None,
        "why": "the shipped policy carries no overround ceiling; margin is "
               "reported, never an admission test",
    },
    "banker_max_market_margin": {
        "value": 0.10, "shipped": None,
        "why": "as value_max_market_margin, tighter for the Banker track",
    },
    "banker_min_prob": {
        "value": 0.78, "shipped": float(SHIPPED_POLICY["minP"]),
        "why": "the legacy Banker track's 78% model-probability bar",
    },
    "min_shippable_odds": {
        "value": 1.15, "shipped": float(SHIPPED_POLICY["minPrice"]),
        "why": "§23 (B7) removed this as a gate -- it survives only for the "
               "legacy reserves list (run.py:314)",
    },
    "s4_max_per_league_family": {
        "value": 6, "shipped": int(SHIPPED_POLICY["maxPerLeague"]),
        "why": "selectionV3.ts's family cap; the shipped board caps a league at 10",
    },
    "one_x_two_min_model_p": {
        "value": 0.50, "shipped": None,
        "why": "owner rule 4: 1X2 is a last resort -- it needs DQS >= 70 and a "
               "model probability the shipped policy does not ask for",
    },
    "one_x_two_min_dqs": {
        "value": 70.0, "shipped": None,
        "why": "as one_x_two_min_model_p",
    },
    "od1_banker_ev_tolerance": {
        "value": -0.005, "shipped": float(SHIPPED_POLICY["minEv"]),
        "why": "OD1 lets a Banker leg ship at a 0.5% NEGATIVE EV; the shipped "
               "policy's floor is 0.0 (which is already its loosest possible)",
    },
    "banker_min_corroboration_n": {
        "value": 5, "shipped": None,
        "why": "each scoring sample must carry n>=5; the shipped policy has no "
               "per-track corroboration bar",
    },
    "banker_min_data_sources": {
        "value": 2, "shipped": None,
        "why": "the shipped policy asks for independent evidence in aggregate, "
               "not two named sources on the leg",
    },
}

# --- S1 constants (selectionV3.ts; owner rule 7) ----------------------------
OD1_BANKER_EV_TOLERANCE = LEGACY_DEROGATIONS["od1_banker_ev_tolerance"]["value"]
# §23 (2026-10-15.1, B7): the Value 1.15-3.5 and Banker 1.15-1.45 odds bands are
# removed (owner); MIN_SHIPPABLE_ODDS stays only for the legacy reserves list.

VALUE_MIN_PROB = float(SHIPPED_POLICY["minP"])   # SHARED with the shipped policy
VALUE_MIN_EDGE_PP = LEGACY_DEROGATIONS["value_min_edge_pp"]["value"]
VALUE_MAX_MARKET_MARGIN = LEGACY_DEROGATIONS["value_max_market_margin"]["value"]
VALUE_MAX_DIVERGENCE_PP = LEGACY_DEROGATIONS["value_max_divergence_pp"]["value"]
VALUE_EV_FLOOR_BANDS = LEGACY_DEROGATIONS["value_ev_floor_bands"]["value"]

BANKER_MIN_PROB = LEGACY_DEROGATIONS["banker_min_prob"]["value"]
BANKER_MIN_EDGE_PP = LEGACY_DEROGATIONS["banker_min_edge_pp"]["value"]
BANKER_MAX_MARKET_MARGIN = LEGACY_DEROGATIONS["banker_max_market_margin"]["value"]
BANKER_MAX_DIVERGENCE_PP = LEGACY_DEROGATIONS["banker_max_divergence_pp"]["value"]
BANKER_MIN_CORROBORATION_N = LEGACY_DEROGATIONS["banker_min_corroboration_n"]["value"]
BANKER_MIN_DATA_SOURCES = LEGACY_DEROGATIONS["banker_min_data_sources"]["value"]

MIN_SHIPPABLE_ODDS = LEGACY_DEROGATIONS["min_shippable_odds"]["value"]
# Unmeasurable margin is FLAGGED, not vetoed (TS default). NB the TS guard is
# written `!marginUnknown && FAILS_CLOSED` (inverted, inert at false); this
# port implements the documented intent.
MARGIN_UNKNOWN_FAILS_CLOSED = False

# --- S4 constants -----------------------------------------------------------
# SHARED: 39 is the shipped policy's ``maxBoard`` too -- a CEILING, never a quota.
S4_BOARD_CEILING = int(SHIPPED_POLICY["maxBoard"])
S4_MAX_PER_LEAGUE_FAMILY = LEGACY_DEROGATIONS["s4_max_per_league_family"]["value"]

# --- rule 4: 1X2 last resort --------------------------------------------------
ONE_X_TWO_TYPES = frozenset({"match_result", "match_result_draw"})
ONE_X_TWO_MIN_DQS = LEGACY_DEROGATIONS["one_x_two_min_dqs"]["value"]
ONE_X_TWO_MIN_MODEL_P = LEGACY_DEROGATIONS["one_x_two_min_model_p"]["value"]

#: Market families this legacy board prices that the shipped policy CANNOT
#: adjudicate. ``evidence_engine.LABEL`` is 13 goals / team-goals / BTTS kinds
#: only; ``evidence_engine.SPEC``'s own comment says the lambda split "cannot
#: price 1X2 / AH / DC honestly". So ``admission()`` answers
#: ``market_not_allowed`` for every one of these, which is exactly why it cannot
#: be wired in here as a hard gate: it would empty every DC / DNB / AH / 1X2 row
#: rather than tighten the board. Pinned by
#: ``test_selection_gates.py::test_shipped_policy_is_silent_on_dc_dnb_ah_1x2``.
POLICY_MARKET_GAP: dict[str, tuple[str, ...]] = {
    "double_chance": ("dc_1x", "dc_x2", "dc_12", "dc12_and_over25"),
    "draw_no_bet": ("dnb_home", "dnb_away"),
    "asian_handicap": ("ah_home_plus05", "ah_away_plus05", "ah_home_plus1",
                       "ah_away_plus1", "ah_home_minus1", "ah_away_minus1"),
    "match_result": ("match_result", "match_result_draw", "1x2_home", "1x2_away"),
}

_TRACK_ORDER = {"value": 0, "banker": 1}


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def is_one_x_two(market_type: str) -> bool:
    mt = str(market_type or "").lower()
    return mt in ONE_X_TWO_TYPES or mt.startswith("1x2")


def is_under_goals(cand: dict) -> bool:
    """Belt and braces: the caller's flag OR an Under MarketType per
    ``gates_policy.is_under_goals`` (matches bh_under15_yes/no, fh_under05,
    home_or_under25, ...)."""
    return bool(cand.get("is_under")) or _is_under_market(cand.get("market_type"))


def value_ev_floor_for(odds: float) -> float:
    for lo, hi, floor in VALUE_EV_FLOOR_BANDS:
        if lo <= odds < hi:
            return floor
    return VALUE_EV_FLOOR_BANDS[-1][2] if odds >= VALUE_EV_FLOOR_BANDS[-1][1] else math.inf


def _p_push(cand: dict) -> float:
    """Contract P(push); 0 on a leg that cannot push or when absent."""
    if not is_push_capable_market(cand.get("market_type")):
        return 0.0
    pp = _num(cand.get("p_push"))
    return 0.0 if pp is None else min(1.0, max(0.0, pp))


def ship_ev(cand: dict) -> float:
    """The EV S1 gates and ranks on. p_ship is P(win | no push), so the
    push-aware EV is ``(1 - p_push) * (p_ship*odds - 1)``. Uses ``ev_ship``;
    on a push-capable leg it is never allowed to exceed that computed value
    (a payload can never LOOSEN the gate). Missing ``ev_ship`` -> computed."""
    p, odds = _num(cand.get("p_ship")) or 0.0, _num(cand.get("odds")) or 0.0
    computed = (1 - _p_push(cand)) * (p * odds - 1)
    ev = _num(cand.get("ev_ship"))
    if ev is None:
        return computed
    return min(computed, ev) if is_push_capable_market(cand.get("market_type")) else ev


def _edge(cand: dict) -> float | None:
    """Edge = p_ship - q_fair, both P(win | no push). Always recomputed — a
    stale/unconditional ``edge`` key on the payload is ignored."""
    p, q = _num(cand.get("p_ship")), _num(cand.get("q_fair"))
    return None if p is None or q is None else p - q


def passes_track(cand: dict, track: str) -> tuple[bool, str]:
    """S1 for one track (``passesS1``). C' replaces the TS C; the TS
    "any contradicting source" refusal is replaced by the X' veto, which the
    caller applies before this."""
    q = _num(cand.get("q_fair"))
    if q is None or not 0 < q < 1:
        return False, "no de-vigged fair — edge cannot be measured"
    margin = _num(cand.get("margin"))
    margin_unknown = margin is None
    if margin_unknown and MARGIN_UNKNOWN_FAILS_CLOSED:
        return False, "market margin unknown — margin bar is fail-closed"
    odds = _num(cand.get("odds")) or 0.0
    p = _num(cand.get("p_ship")) or 0.0
    ev = ship_ev(cand)
    edge = _edge(cand)
    c = int(cand.get("c") or 0)
    # §23 (2026-10-15.1, B7): the MIN_SHIPPABLE_ODDS floor is removed (owner);
    # legs book at whatever live price exists. Constant kept for imports.
    if edge is None:
        return False, "edge unmeasurable"
    dw_ok = cand.get("data_weight_positive", True) is not False
    if track == "value":
        # §23 (B7): the Value odds band is removed (owner).
        if p < VALUE_MIN_PROB:
            return False, f"p {p:.1%} below {VALUE_MIN_PROB:.0%}"
        floor = value_ev_floor_for(odds)
        if ev < floor:
            return False, f"EV {ev:.2%} below the +{floor:.1%} floor"
        if edge < VALUE_MIN_EDGE_PP:
            return False, f"edge {edge * 100:.2f}pp below +1.5pp"
        if not meets_corroboration("value", c):
            return False, f"C'={c} below 2"
        if not margin_unknown and not margin <= VALUE_MAX_MARKET_MARGIN:
            return False, f"margin {margin:.1%} above 12%"
        if not dw_ok:
            return False, "lambda data weight is zero"
        if abs(p - q) > VALUE_MAX_DIVERGENCE_PP:
            return False, f"|p-q| {abs(p - q) * 100:.1f}pp above 15pp"
        return True, "value"
    # §23 (B7): the Banker odds band is removed (owner).
    if p < BANKER_MIN_PROB:
        return False, f"p {p:.1%} below {BANKER_MIN_PROB:.0%}"
    if ev < OD1_BANKER_EV_TOLERANCE:
        return False, f"EV {ev:.2%} below the banker tolerance"
    if edge < BANKER_MIN_EDGE_PP:
        return False, f"edge {edge * 100:.2f}pp below +1.0pp"
    if not meets_corroboration("banker", c):
        return False, f"C'={c} below 3"
    n = cand.get("sample_n") or {}
    if (n.get("home") or 0) < BANKER_MIN_CORROBORATION_N or \
            (n.get("away") or 0) < BANKER_MIN_CORROBORATION_N:
        return False, "a scoring sample is thinner than n>=5"
    if not margin_unknown and not margin <= BANKER_MAX_MARKET_MARGIN:
        return False, f"margin {margin:.1%} above 10%"
    if not dw_ok:
        return False, "lambda data weight is zero"
    if int(cand.get("data_sources") or 0) < BANKER_MIN_DATA_SOURCES:
        return False, f"{int(cand.get('data_sources') or 0)} independent data source(s), need 2"
    if abs(p - q) > BANKER_MAX_DIVERGENCE_PP:
        return False, f"|p-q| {abs(p - q) * 100:.1f}pp above 10pp"
    return True, "banker"


def rule_block(cand: dict) -> tuple[str, str] | None:
    """Reasons a candidate is ineligible for EVERY tier (value, banker,
    supported): Under goals, a failed rule gate, the tally veto, the 1X2
    last-resort bars. Returns (reason, detail) or None."""
    if is_under_goals(cand):
        return "under_never_ships", "Under goals never ship (pivoted upstream)"
    reasons = list(cand.get("gate_reasons") or [])
    if reasons:
        return "gate", "; ".join(str(r) for r in reasons)
    c, x = int(cand.get("c") or 0), int(cand.get("x") or 0)
    if contradiction_veto(c, x):
        return "tally_contradiction", f"X'={x} vs C'={c}"
    if is_one_x_two(cand.get("market_type")):
        dqs = _num(cand.get("dqs"))
        pm = _num(cand.get("p_model"))
        pm = _num(cand.get("p_ship")) if pm is None else pm
        if dqs is None or dqs < ONE_X_TWO_MIN_DQS or pm is None or pm < ONE_X_TWO_MIN_MODEL_P:
            return "one_x_two_last_resort", f"1X2 needs DQS>=70 and model>=50% (dqs={dqs}, p={pm})"
    return None


def evaluate(cand: dict) -> dict:
    """S1 verdict for one candidate: {track, reason, detail, ev}."""
    blocked = rule_block(cand)
    if blocked:
        return {"track": None, "reason": blocked[0], "detail": blocked[1], "ev": ship_ev(cand)}
    v_ok, v_why = passes_track(cand, "value")
    b_ok, b_why = passes_track(cand, "banker")
    track = "value" if v_ok else "banker" if b_ok else None
    return {"track": track, "reason": None if track else "no_s1_track",
            "detail": None if track else f"value: {v_why} | banker: {b_why}",
            "ev": ship_ev(cand)}


def rank_key(ev: float, c: int, x: int) -> float:
    """EV_ship * (1 + 0.05C' - 0.05X'). Value-before-Banker ties are broken
    in the sort key, not by an epsilon."""
    return ev * rank_multiplier(c, x)


def expression_view_of(market_type: str) -> str:
    """S2 claim groups (``expressionViewOf``)."""
    mt = str(market_type or "").lower()
    if re.match(r"^(over1[05]|over20|over175|over225|over275)", mt):
        return "goals-at-least-2"
    if re.match(r"^(home_or_over25|away_or_over25|gb_(home|away)_1_3)$", mt):
        return "goals-at-least-2"
    if re.match(r"^team_(home|away)_over(05|15)$", mt):
        return "goals-at-least-2"
    if mt in ("dc_1x", "dc_x2", "dnb_home", "dnb_away", "ah_home_plus05", "ah_away_plus05"):
        return "side-not-losing"
    if mt in ("ah_home_plus1", "ah_away_plus1"):
        return "side-within-1"
    if mt in ("dc_12", "dc12_and_over25"):
        return "no-draw"
    if re.match(r"^(fh_|sh_|bh_)", mt):
        return "goals-in-a-half"
    return "ungrouped"


_SIDE_RULES = ((re.compile(r"home|(^|_)1x($|_)"), "home"), (re.compile(r"away|(^|_)x2($|_)"), "away"),
               (re.compile(r"draw"), "draw"), (re.compile(r"(^|_)under"), "under"),
               (re.compile(r"(^|_)over"), "over"), (re.compile(r"_yes$"), "yes"),
               (re.compile(r"_no$"), "no"))


def side_of(cand: dict) -> str | None:
    """Contract ``side``; when absent, inferred from market_type (first rule
    wins, so "home_or_over25" -> home, "dc_x2" -> away, "dc_12" -> None)."""
    s = cand.get("side")
    if s:
        return str(s).lower()
    mt = str(cand.get("market_type") or "").lower()
    for rx, side in _SIDE_RULES:
        if rx.search(mt):
            return side
    return None


def _contract_row(cand: dict, **extra: Any) -> dict:
    """Copy of ``cand`` with every contract key present (report.py adapts
    these), the conditional edge recomputed, then ``extra`` applied."""
    p, q = _num(cand.get("p_ship")), _num(cand.get("q_fair"))
    row = {**cand,
           "side": side_of(cand),
           "p_push": _p_push(cand),
           "edge": None if p is None or q is None else p - q,
           "ev_ship": _num(cand.get("ev_ship")) if _num(cand.get("ev_ship")) is not None
           else ship_ev(cand),
           "c": int(cand.get("c") or 0), "x": int(cand.get("x") or 0),
           "is_under": is_under_goals(cand),
           "is_pivot": bool(cand.get("is_pivot")),
           "gate_reasons": list(cand.get("gate_reasons") or [])}
    for k in ("fixture_id", "market_type", "label", "odds", "p_ship", "q_fair", "margin",
              "dqs", "kickoff_utc"):
        row.setdefault(k, None)
    row.update(extra)
    return row


def _sort_key(r: dict) -> tuple:
    """Best first: 1X2 last (rule 4), rank desc, Value before Banker, lower
    odds, then a deterministic identity tie-break."""
    return (is_one_x_two(r.get("market_type")), -r["rank_key"], _TRACK_ORDER[r["track"]],
            r.get("odds") or 0.0, str(r.get("fixture_id")), str(r.get("label")))


def _substitute(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """S2 — per (fixture, view, side) keep the best expression by rank_key
    (EV*(1+0.05C'-0.05X'); ties: higher p, lower odds). ``side`` is in the key
    so opposite sides of a claim (dc_1x vs dc_x2, ah_home_plus1 vs
    ah_away_plus1) are NEVER substituted for each other — S4 later keeps one
    per fixture by rank. The displaced ones ride on the winner as
    ``alternative``."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        key = (str(r.get("fixture_id")), expression_view_of(r.get("market_type")), str(r.get("side")))
        groups.setdefault(key, []).append(r)
    kept, dropped = [], []
    for key in sorted(groups):
        b = sorted(groups[key], key=lambda r: (-r["rank_key"], -(r.get("p_ship") or 0),
                                               r.get("odds") or 0, str(r.get("label"))))
        win, rest = b[0], b[1:]
        if rest:
            win = {**win, "alternative": [
                {"label": d.get("label"), "market_type": d.get("market_type"), "odds": d.get("odds"),
                 "ev": d["ev_used"], "margin": d.get("margin")} for d in rest]}
            dropped.extend(rest)
        kept.append(win)
    return kept, dropped


def _supported_key(r: dict) -> tuple:
    m = _num(r.get("margin"))
    return (-int(r.get("c") or 0), m if m is not None else math.inf, -ship_ev(r),
            r.get("odds") or 0.0, str(r.get("fixture_id")), str(r.get("label")))


def select_board(candidates: list[dict], ceiling: int = S4_BOARD_CEILING,
                 max_per_league_family: int = S4_MAX_PER_LEAGUE_FAMILY,
                 ledger_n: int = 0) -> dict:
    """S1 -> S2 -> S4 -> §4.3a Supported -> S6. Pure and order-independent.

    * A rule block (Under, gate, ``tally_contradiction``, 1X2 bars) drops the
      CANDIDATE, never the fixture: the fixture's next-best leg can still win.
    * One pick per fixture, <= ``ceiling`` combined (Value/Banker + Supported),
      Value/Banker seated first, never padded; 0 rows -> ``NO_BET``.
    """
    dropped: list[dict] = []
    census: dict[str, int] = {}

    def drop(c: dict, reason: str, detail: str | None) -> None:
        census[reason] = census.get(reason, 0) + 1
        dropped.append({"fixture_id": c.get("fixture_id"), "label": c.get("label"),
                        "reason": reason, "detail": detail})

    # S1
    s1: list[dict] = []
    for cand in candidates:
        v = evaluate(cand)
        if v["track"] is None:
            drop(cand, v["reason"], v["detail"])
            continue
        c, x = int(cand.get("c") or 0), int(cand.get("x") or 0)
        m = _num(cand.get("margin"))
        s1.append(_contract_row(cand, track=v["track"], tier=v["track"], ev_used=v["ev"],
                                rank_key=rank_key(v["ev"], c, x), margin_unknown=m is None))
    # S2
    kept, subst = _substitute(s1)
    for r in subst:
        drop(r, "expression_substituted", "lower EV expression of the same claim")
    # S4 — crown one per fixture
    by_fx: dict[str, list[dict]] = {}
    for r in kept:
        by_fx.setdefault(str(r.get("fixture_id")), []).append(r)
    crowned = []
    for fx in sorted(by_fx):
        b = sorted(by_fx[fx], key=_sort_key)
        crowned.append(b[0])
        for loser in b[1:]:
            drop(loser, "fixture_cap", f"fixture crowned by {b[0].get('label')}")
    crowned.sort(key=lambda r: _sort_key(r)[1:])
    rows: list[dict] = []
    fam_n: dict[str, int] = {}
    for r in crowned:
        if len(rows) >= ceiling:
            drop(r, "slate_full", f"board ceiling {ceiling} reached (a ceiling, never a quota)")
            continue
        fam = r.get("league")
        if fam and fam_n.get(fam, 0) >= max_per_league_family:
            drop(r, "league_family_cap", f"league family {fam} already carries {max_per_league_family}")
            continue
        rows.append(r)
        if fam:
            fam_n[fam] = fam_n.get(fam, 0) + 1
    # S6
    for r in rows:
        # p_ship = P(win | no push); p_push is the contract field (default 0).
        r["stake_pct"] = stake_pct_v3(r["track"], r["p_ship"], r["odds"],
                                      is_pivot=r["is_pivot"], ledger_n=ledger_n, p_push=r["p_push"])

    # §4.3a Supported — fixtures with NO S1 pass at all (a fixture whose
    # Value/Banker leg was cut by the league-family cap / ceiling / S4 is not
    # re-admitted through the back door); C'>=5, X'=0; every rule gate passed
    # (value bars excepted); stake 0; seats left after the board.
    s1_fixtures = {str(r.get("fixture_id")) for r in s1}
    sup_by_fx: dict[str, list[dict]] = {}
    for cand in candidates:
        fx = str(cand.get("fixture_id"))
        if fx in s1_fixtures:
            continue
        c, x = int(cand.get("c") or 0), int(cand.get("x") or 0)
        if not supported_tier_eligible(c, x) or rule_block(cand) is not None:
            continue
        # §23 (B7): MIN_SHIPPABLE_ODDS removed (owner).
        sup_by_fx.setdefault(fx, []).append(cand)
    sup_pool = [sorted(v, key=_supported_key)[0] for _, v in sorted(sup_by_fx.items())]
    sup_pool.sort(key=_supported_key)
    seats = max(0, ceiling - len(rows))
    supported = []
    for cand in sup_pool[:seats]:
        supported.append(_contract_row(cand, track="supported", tier="supported",
                                       ev_used=ship_ev(cand), rank_key=None,
                                       margin_unknown=_num(cand.get("margin")) is None,
                                       stake_pct=stake_pct_v3("supported", 0.0, 0.0)))
    census["supported_cut_by_ceiling"] = max(0, len(sup_pool) - seats)

    census.update(seen=len(candidates), s1_passed=len(s1), board=len(rows),
                  value=sum(r["track"] == "value" for r in rows),
                  banker=sum(r["track"] == "banker" for r in rows),
                  supported=len(supported), ceiling=ceiling)
    status = "OK" if rows else "NO_BET"
    reason = None if rows else (
        f"0 of {len(candidates)} candidates cleared Selection v3 across "
        f"{len({str(c.get('fixture_id')) for c in candidates})} fixture(s) — "
        "NO BET is a valid outcome; the board is never padded")
    return {"status": status, "reason": reason, "rows": rows, "supported": supported,
            "dropped": dropped, "census": census}
