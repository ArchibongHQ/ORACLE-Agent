"""[2026-10-10 W3] In-engine self-audit of the directive (method) board.

Plain English: after the method has chosen its picks and before the slate is
written, every pick is re-checked with plain arithmetic taken straight from the
sidecar - is the odds the real price, is the fair price right, is the edge
p - fair, does the tier match the green-flag counts, is it a banned market, is
there only one pick per fixture. A pick that fails any check is not shipped: it
becomes NO BET with reason ``AUDIT_FAIL(<check>)`` and is listed with the other
NO BET fixtures (``noBetFixtures`` on the slate). Constants come from
``contract/method_params.json`` via ``directive.METHOD_PARAMS``; the fair price
is recomputed here from the sidecar prices, not by calling the scorer's
``fair_of`` (an independent second path, spec §11.1 style).

Checks (names appear inside ``AUDIT_FAIL(...)``): ODDS, FAIR, EDGE, VETO, TIER,
RESTRICTED, ONE_PER_FIXTURE. CAP is a slip-level check (``caps.max_picks`` /
``max_same_market_per_slip`` / bankers ``max_legs``): excess tail legs are
trimmed from the slip, the picks themselves stay picks.
"""
from __future__ import annotations

import re
from typing import Any

from . import market_scorer as MS
from .directive import METHOD_PARAMS as P
from .source_families import num

_G, _FL, _CAPS = P["gates"], P["flags"], P["caps"]
_RESTRICTED = [(re.compile(r["category_pattern"], re.I), re.compile(r["side_pattern"], re.I))
               for r in P["restricted"]["markets"]]
TOL = 1e-9
CHECKS = ("ODDS", "FAIR", "EDGE", "VETO", "TIER", "RESTRICTED", "ONE_PER_FIXTURE")


def _fair_from_feed(ev: dict, row: dict, method: str) -> float | None:
    """Fair price recomputed from the sidecar prices of ``row``'s market and partner."""
    name, spec, sel, partner = row["src"]
    if name == "ahLadder":
        rung = MS.ladder_rung((ev.get("odds") or {}).get("ahLadder") or {}, spec)
        o, oo = num(rung.get(sel)), num(rung.get(partner))
        return (1 / o) / (1 / o + 1 / oo) if o and oo else None
    if method == "goal_bounds_complement":
        gname, gspec, gsel, gpartner = row["gb"]
        g = MS.market_book(ev).get((gname, gspec)) or {}
        return (1 / g[gsel]) / (1 / g[gsel] + 1 / g[gpartner]) if g.get(gsel) and g.get(gpartner) else None
    m = MS.market_book(ev).get((name, spec)) or {}
    if not m.get(sel):
        return None
    if method in ("sum2", "three_way"):
        inv = sum(1 / v for v in m.values() if v)
        return (2 if method == "sum2" else 1) * (1 / m[sel]) / inv
    return (1 / m[sel]) / (1 / m[sel] + 1 / m[partner]) if m.get(partner) else None


def _bound_price(ev: dict, pk: dict, row: dict) -> float | None:
    """The sidecar price of the outcome the pick is booked on (``book_as``)."""
    if row["src"][0] == "ahLadder":
        return num(MS.ladder_rung((ev.get("odds") or {}).get("ahLadder") or {}, row["src"][1]).get(row["src"][2]))
    b = pk["book_as"]
    return (MS.market_book(ev).get((b["market_name"], str(b["specifier"] or ""))) or {}).get(b["selection_desc"])


def check_pick(pk: dict, ev: dict | None, rows: dict[str, dict]) -> list[str]:
    """Names of the failed checks for one pick (empty list = clean). ONE_PER_FIXTURE is cross-pick."""
    if ev is None or pk["market_id"] not in rows:
        return ["ODDS"]                                   # cannot trace the pick to the sidecar
    row, fails = rows[pk["market_id"]], []
    bound = _bound_price(ev, pk, row)
    if bound is None or abs(bound - pk["odds"]) > TOL or abs(pk["book_as"]["odds"] - pk["odds"]) > TOL:
        fails.append("ODDS")
    fair = _fair_from_feed(ev, row, pk["fair_method"])
    if fair is None or abs(fair - pk["fair"]) > TOL:
        fails.append("FAIR")
    if abs(pk["edge"] - (pk["p"] - pk["fair"])) > TOL:
        fails.append("EDGE")
    if abs(pk["p"] - pk["fair"]) > _G["veto_abs_gap"]:
        fails.append("VETO")
    per = pk["per_family"]
    green = [k for k, v in per.items() if v["p_debiased"] >= pk["fair"] + _FL["green_margin"]]
    opp = [k for k, v in per.items() if v["p_debiased"] <= pk["fair"] - _FL["oppose_margin"]]
    g, a = len(pk["green"]), len(pk["applicable"])
    if pk["tier"] == "STRONG":
        tier_ok = g >= _G["strong_min_flags"] and len(pk["opposing"]) <= _G["strong_max_opposing"]
    elif pk["tier"] == "SUPPORTED":
        tier_ok = (a >= _G["supported_min_applicable"] and g == a and not pk["opposing"]
                   and g < _G["strong_min_flags"])
    else:
        tier_ok = False
    if (not tier_ok or green != pk["green"] or opp != pk["opposing"] or list(per) != pk["applicable"]
            or pk["edge"] < _G["edge_min"] or pk["p"] < _G["p_min"]):
        fails.append("TIER")
    if any(c.search(pk["cat"] or "") and s.search(pk["side"] or "") for c, s in _RESTRICTED):
        fails.append("RESTRICTED")
    return fails


def _to_no_bet(rec: dict, fails: list[str]) -> None:
    pk = rec["pick"]
    rec["status"], rec["pick"] = "NO_BET", None
    rec["no_bet"] = dict(
        reason=f"AUDIT_FAIL({fails[0]})", detail=f"self-audit failed: {', '.join(fails)}",
        closest_candidate=dict(cat=pk["cat"], side=pk["side"], type_key=pk["type_key"], odds=pk["odds"],
                               fair=pk["fair"], p=pk["p"], edge=pk["edge"], green=pk["green"],
                               opposing=pk["opposing"], applicable=pk["applicable"],
                               why_rejected=[f"AUDIT_FAIL({c})" for c in fails]))


def _leg_cap_type(leg: dict, rec: dict) -> str:
    """The LEG's own cap type: a GOALS-slip leg is the fixture's best goals candidate, not its pick, so
    it counts under its own market type. Source: ``leg['cap_type']``, else the record's candidate with
    the leg's ``type_key``, else the pick's (a leg that is the pick itself)."""
    if leg.get("cap_type"):
        return leg["cap_type"]
    tk = leg.get("type_key")
    if tk is not None and tk != rec["pick"].get("type_key"):
        for c in rec.get("candidates") or []:
            if c.get("type_key") == tk and c.get("cap_type"):
                return c["cap_type"]
    return rec["pick"]["cap_type"]


def _trim_slips(result: dict, by_id: dict) -> list[dict]:
    """CAP: drop tail legs beyond a slip's leg limit or the per-cap-type limit (FULL has no leg limit)."""
    limits = {"BANKERS": P["slips"]["bankers"]["max_legs"], "GOALS": _CAPS["max_picks"],
              "GOALRICH": _CAPS["max_picks"], "ACCA39": _CAPS["max_picks"], "FULL": None}
    out = []
    for name, legs in result["slips"].items():
        kept, n_type = [], {}
        for leg in legs:
            ct = _leg_cap_type(leg, by_id[leg["eventId"]])
            full = limits.get(name) is not None and len(kept) >= limits[name]
            if full or n_type.get(ct, 0) >= _CAPS["max_same_market_per_slip"]:
                out.append(dict(slip=name, eventId=leg["eventId"], check="CAP"))
                continue
            n_type[ct] = n_type.get(ct, 0) + 1
            kept.append(leg)
        result["slips"][name] = kept
    return out


def audit_method(result: dict, events: list[dict], profile: str = "normative") -> dict:
    """Audit every pick of a ``run_method`` result IN PLACE (before ``select_board``).

    Failing picks become NO BET ``AUDIT_FAIL(<check>)``, their slip legs are
    removed and ``result['census']`` is corrected. Returns
    ``{checked, passed, failed: [{eventId, checks}], slipTrims: [...]}`` and
    stores it as ``result['audit']``."""
    ev_by_id = {str(e.get("eventId")): e for e in events}
    rows_by_ev: dict[str, dict[str, dict]] = {}
    cen, failed, seen, checked = result["census"], [], set(), 0
    for rec in result["records"]:
        pk = rec["pick"]
        if not pk:
            continue
        checked += 1
        ev = ev_by_id.get(rec["eventId"])
        if ev is not None and rec["eventId"] not in rows_by_ev:
            rows_by_ev[rec["eventId"]] = {r["id"]: r for r in MS.universe(ev, reference=profile == "reference")}
        fails = check_pick(pk, ev, rows_by_ev.get(rec["eventId"], {}))
        if rec["eventId"] in seen or pk.get("eventId", rec["eventId"]) != rec["eventId"]:
            fails.append("ONE_PER_FIXTURE")
        seen.add(rec["eventId"])
        if fails:
            cen[pk["tier"]] -= 1
            cen["pivots"] -= int(pk.get("pivot") is not None)
            cen["NO_BET"] += 1
            cen["no_bet_reasons"]["AUDIT_FAIL"] = cen["no_bet_reasons"].get("AUDIT_FAIL", 0) + 1
            _to_no_bet(rec, fails)
            failed.append(dict(eventId=rec["eventId"], checks=fails))
    bad = {f["eventId"] for f in failed}
    for name, legs in result["slips"].items():
        result["slips"][name] = [leg for leg in legs if leg["eventId"] not in bad]
    by_id = {r["eventId"]: r for r in result["records"] if r["pick"]}
    trims = _trim_slips(result, by_id)
    result["audit"] = dict(checked=checked, passed=checked - len(failed), failed=failed, slipTrims=trims)
    return result["audit"]


def no_bet_fixtures(records: list[dict]) -> list[dict]:
    """The slate's ``noBetFixtures`` census: one entry per NO BET record (spec §8.3 reasons or AUDIT_FAIL)."""
    out: list[dict[str, Any]] = []
    for r in records:
        nb = r.get("no_bet")
        if not nb:
            continue
        c = nb.get("closest_candidate")
        out.append(dict(eventId=r["eventId"], home=r["home"], away=r["away"], league=r.get("league"),
                        kickoff_utc=r.get("kickoff_utc"), reason=nb["reason"],
                        closest=None if not c else dict(type_key=c["type_key"], why_rejected=list(c["why_rejected"]))))
    return out


__all__ = ["CHECKS", "audit_method", "check_pick", "no_bet_fixtures"]
