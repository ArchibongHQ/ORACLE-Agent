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
EV, RESTRICTED, ONE_PER_FIXTURE. METHOD_VERSION 2026-10-11.1 (§16): FAIR is
recomputed with Shin (normative) or proportionally (reference), DC / 2H-DC from
the fixture's Shin 1X2 book when the pick says so; TIER re-derives the §16.3
evidence-group votes when the pick carries them; EV re-derives the §16.6 Benter
gate probability ``c`` and ``EV_gate`` at the booked odds. METHOD_VERSION
2026-10-12.1 (§17): the pick's ``p`` / ``edge`` are the VALUE probability
``p_val``; EDGE also re-derives ``p_val`` from ``p_raw``, ``fair`` and the stated
shrink weight ``w`` (logit shrink toward fair), the value gates (edge, p_min, EV)
read ``p_val`` and VETO reads the vote probability ``p_vote``. METHOD_VERSION
2026-10-12.2 (§18): TIER also re-derives the "Draw" evidence group of a DC12
pick from its stated screen checks (pass rule recomputed, C1 draw odds and C5
favourite fair re-read from the sidecar 1X2 book); every leg of the eleven
slips is traced to its record candidate and re-checked against its slip's
rule (LEG). CAP is a slip-level check (``caps.max_picks`` /
``max_same_market_per_slip`` / bankers ``max_legs``): excess tail legs are
trimmed from the slip, the picks themselves stay picks.
"""
from __future__ import annotations

import math
import re
from typing import Any

from . import market_scorer as MS
from .directive import METHOD_PARAMS as P
from .source_families import num

_G, _FL, _CAPS, _EG = P["gates"], P["flags"], P["caps"], P["evidence_groups"]
_RESTRICTED = [(re.compile(r["category_pattern"], re.I), re.compile(r["side_pattern"], re.I))
               for r in P["restricted"]["markets"]]
TOL = 1e-9
CHECKS = ("ODDS", "FAIR", "EDGE", "VETO", "TIER", "EV", "RESTRICTED", "ONE_PER_FIXTURE")
_DC_1X2 = {"Double Chance": "1X2", "2nd Half - Double Chance": "2nd Half - 1X2"}
_CLIP = P["recalibration"]["p_clip"]
_DC_PAIR = {"Home or Draw": ("Home", "Draw"), "Draw or Away": ("Draw", "Away"), "Home or Away": ("Home", "Away")}


def _shin_book(odds: list[float]) -> list[float]:
    """Shin fair probabilities of one book, solved independently of the scorer:
    bisection on the insider share z until ``sum fair(z)`` is 1 to 1e-15."""
    pi = [1.0 / o for o in odds]
    book = sum(pi)
    if book <= 1:
        return [x / book for x in pi]

    def fair(z: float) -> list[float]:
        return [((z * z + 4.0 * (1.0 - z) * x * x / book) ** 0.5 - z) / (2.0 * (1.0 - z)) for x in pi]

    lo, hi = 0.0, 1.0
    for _ in range(200):
        z = 0.5 * (lo + hi)
        tot = sum(fair(z))
        if abs(tot - 1.0) < 1e-15 or hi - lo < 1e-16:
            break
        lo, hi = (z, hi) if tot > 1.0 else (lo, z)
    return fair(z)


def _devig(odds: list[float], i: int, devig: str) -> float:
    if devig == "shin":
        return _shin_book(odds)[i]
    return (1 / odds[i]) / sum(1 / o for o in odds)


def _fair_from_feed(ev: dict, row: dict, method: str, devig: str = "proportional") -> float | None:
    """Fair price recomputed from the sidecar prices of ``row``'s market and partner."""
    name, spec, sel, partner = row["src"]
    if name == "ahLadder":
        rung = MS.ladder_rung((ev.get("odds") or {}).get("ahLadder") or {}, spec)
        o, oo = num(rung.get(sel)), num(rung.get(partner))
        return _devig([o, oo], 0, devig) if o and oo else None
    if method == "goal_bounds_complement":
        gname, gspec, gsel, gpartner = row["gb"]
        g = MS.market_book(ev).get((gname, gspec)) or {}
        return _devig([g[gsel], g[gpartner]], 0, devig) if g.get(gsel) and g.get(gpartner) else None
    book = MS.market_book(ev)
    m = book.get((name, spec)) or {}
    if not m.get(sel):
        return None
    if method == "dc_from_1x2":
        x = book.get((_DC_1X2.get(name, ""), "")) or {}
        legs = _DC_PAIR.get(sel)
        if not legs or not all(x.get(k) for k in ("Home", "Draw", "Away")):
            return None
        f = _shin_book([x["Home"], x["Draw"], x["Away"]])
        idx = {"Home": 0, "Draw": 1, "Away": 2}
        return f[idx[legs[0]]] + f[idx[legs[1]]]
    if method == "sum2":
        inv = sum(1 / v for v in m.values() if v)
        return 2 * (1 / m[sel]) / inv
    if method == "three_way":
        descs = [d for d, v in m.items() if v]
        return _devig([m[d] for d in descs], descs.index(sel), devig)
    return _devig([m[sel], m[partner]], 0, devig) if m.get(partner) else None


def _logit(x: float) -> float:
    x = min(_CLIP[1], max(_CLIP[0], x))
    return math.log(x / (1.0 - x))


def _p_val(p_raw: float, fair: float, w: float) -> float:
    """§17.1 re-derived: ``logit p_val = logit fair + w (logit p_raw - logit fair)``."""
    lf = _logit(fair)
    return 1.0 / (1.0 + math.exp(-(lf + w * (_logit(p_raw) - lf))))


def _group_votes(per: dict, fair: float) -> tuple[list, list, list, dict]:
    """Family votes (non-display) and the §16.3 group votes recomputed from the stated per-family p."""
    app = [k for k, v in per.items() if v.get("vote") != "display"]
    green = [k for k in app if per[k]["p_debiased"] >= fair + _FL["green_margin"]]
    opp = [k for k in app if per[k]["p_debiased"] <= fair - _FL["oppose_margin"]]
    groups = {}
    for gr in _EG["groups"]:
        mem = [k for k in gr["members"] if k in app]
        if mem:
            groups[gr["name"]] = ("opposing" if any(k in opp for k in mem) else
                                  "green" if all(k in green for k in mem) else "neutral")
    return app, green, opp, groups


def _dc12_draw_vote(pk: dict, ev: dict, devig: str) -> str | None:
    """§18.5 Draw vote re-derived from the pick's stated checks, or None when C1 / C5 disagree with the
    sidecar or the pass flag is inconsistent (both make TIER fail)."""
    scr = pk["dc12_screen"]
    ch = scr["checks"]
    x = MS.market_book(ev).get(("1X2", "")) or {}
    d = num(x.get("Draw"))
    c1 = "na" if not d else ("pass" if d >= P["dc12"]["draw_odds_min"] else "fail")
    if all(x.get(k) for k in ("Home", "Draw", "Away")):
        o = [x["Home"], x["Draw"], x["Away"]]
        f = _shin_book(o) if devig == "shin" else [(1 / v) / sum(1 / w for w in o) for v in o]
        c5 = "pass" if max(f[0], f[2]) >= P["dc12"]["favourite_fair_min"] else "fail"
    else:
        c5 = "na"
    n_eval = sum(v != "na" for v in ch.values())
    passed = "fail" not in ch.values() and n_eval >= P["dc12"]["min_evaluable"]
    if ch.get("C1") != c1 or ch.get("C5") != c5 or bool(scr["passed"]) != passed:
        return None
    if passed:
        return "green"
    return "opposing" if any(ch.get(k) == "fail" for k in ("C1", "C2", "C3", "C4")) else "neutral"


def _bound_price(ev: dict, pk: dict, row: dict) -> float | None:
    """The sidecar price of the outcome the pick is booked on (``book_as``)."""
    if row["src"][0] == "ahLadder":
        return num(MS.ladder_rung((ev.get("odds") or {}).get("ahLadder") or {}, row["src"][1]).get(row["src"][2]))
    b = pk["book_as"]
    return (MS.market_book(ev).get((b["market_name"], str(b["specifier"] or ""))) or {}).get(b["selection_desc"])


def check_pick(pk: dict, ev: dict | None, rows: dict[str, dict], devig: str = "proportional",
               benter: dict | None = None) -> list[str]:
    """Names of the failed checks for one pick (empty list = clean). ONE_PER_FIXTURE is cross-pick.

    ``devig`` is the profile's de-vig (``shin`` normative); ``benter`` the slate's
    ``{alpha, beta}`` when the §16.6 EV gate is in force (None = reference)."""
    if ev is None or pk["market_id"] not in rows:
        return ["ODDS"]                                   # cannot trace the pick to the sidecar
    row, fails = rows[pk["market_id"]], []
    bound = _bound_price(ev, pk, row)
    if bound is None or abs(bound - pk["odds"]) > TOL or abs(pk["book_as"]["odds"] - pk["odds"]) > TOL:
        fails.append("ODDS")
    fair = _fair_from_feed(ev, row, pk["fair_method"], devig)
    prop_method = "sum2" if pk["fair_method"] == "dc_from_1x2" else pk["fair_method"]
    prop = _fair_from_feed(ev, row, prop_method, "proportional") if pk.get("fair_prop") is not None else None
    if (fair is None or abs(fair - pk["fair"]) > TOL
            or (pk.get("fair_prop") is not None and (prop is None or abs(prop - pk["fair_prop"]) > TOL))):
        fails.append("FAIR")
    on_vote = pk.get("gate_on") == "p_vote"              # §19.7: edge = p_vote - fair, edge_val = p_val - fair
    if abs(pk["edge"] - ((pk["p_vote"] if on_vote else pk["p"]) - pk["fair"])) > TOL or (
            on_vote and abs(pk["edge_val"] - (pk["p"] - pk["fair"])) > TOL):
        fails.append("EDGE")
    elif "w" in pk and (abs(pk["p"] - _p_val(pk["p_raw"], pk["fair"], pk["w"])) > TOL
                        or abs(pk["edge_vote"] - (pk["p_vote"] - pk["fair"])) > TOL):
        fails.append("EDGE")                              # §17.1 p_val / edge_vote re-derived
    if abs(pk.get("p_vote", pk["p"]) - pk["fair"]) > _G["veto_abs_gap"]:     # §17.1 veto on p_vote
        fails.append("VETO")
    per = pk["per_family"]
    app, green, opp, groups = _group_votes(per, pk["fair"])
    draw_ok = True
    if "groups" in pk and pk.get("dc12_screen") is not None:   # §18.5 Draw group (DC12 only)
        dv = _dc12_draw_vote(pk, ev, devig)
        draw_ok = dv is not None
        if dv is not None:
            groups["Draw"] = dv
    if "groups" in pk:                                   # §16.3 evidence groups
        g, a = sum(v == "green" for v in groups.values()), len(groups)
        o = sum(v == "opposing" for v in groups.values())
        strong = o <= _EG["strong_max_opposing"] and (
            g >= _EG["strong_min_groups"]
            or (g >= _EG["strong_alt_min_groups"] and (g == a or not _EG["strong_alt_requires_all_applicable_green"])))
        supported = a >= _EG["supported_min_applicable"] and g == a and o == 0
        groups_ok = groups == pk["groups"]
    else:
        g, a, o = len(green), len(app), len(opp)
        strong = g >= _G["strong_min_flags"] and o <= _G["strong_max_opposing"]
        supported = a >= _G["supported_min_applicable"] and g == a and o == 0
        groups_ok = True
    tier_ok = strong if pk["tier"] == "STRONG" else (supported and not strong) if pk["tier"] == "SUPPORTED" else False
    if (not tier_ok or not groups_ok or not draw_ok or green != pk["green"] or opp != pk["opposing"] or app != pk["applicable"]
            or pk["edge"] < _G["edge_min"] or (pk["p_vote"] if on_vote else pk["p"]) < _G["p_min"]):
        fails.append("TIER")
    if benter is not None:                               # §16.6 Benter c + EV gate at the booked odds
        p, f, al, be = pk["p"], pk["fair"], benter["alpha"], benter["beta"]
        c = p ** al * f ** be / (p ** al * f ** be + (1 - p) ** al * (1 - f) ** be)
        q = pk["push"]
        evg = c * (1 - q) * pk["book_as"]["odds"] + q - 1
        if (pk.get("c") is None or pk.get("ev_gate") is None or abs(c - pk["c"]) > TOL
                or abs(evg - pk["ev_gate"]) > TOL
                or (pk.get("ev_gate_applies", True) and evg < _G["ev_min"])):   # §19.3 gate off for picks
            fails.append("EV")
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
    if not rec.get("pick"):
        return next((c["cap_type"] for c in rec.get("candidates") or [] if c.get("type_key") == leg.get("type_key")),
                    leg.get("type_key"))
    tk = leg.get("type_key")
    if tk is not None and tk != rec["pick"].get("type_key"):
        for c in rec.get("candidates") or []:
            if c.get("type_key") == tk and c.get("cap_type"):
                return c["cap_type"]
    return rec["pick"]["cap_type"]


def _leg_market_id(leg: dict, rec: dict) -> str | None:
    """``market_id`` of the candidate the leg is booked on (the pick, else the record's candidate
    with the leg's ``type_key``)."""
    if leg.get("market_id"):
        return leg["market_id"]
    pk = rec.get("pick") or {}
    if pk and leg.get("type_key") in (None, pk.get("type_key")):
        return pk.get("market_id")
    c = next((c for c in rec.get("candidates") or [] if c.get("type_key") == leg["type_key"]), None)
    return (c or {}).get("market_id")


def _trim_slips(result: dict, by_id: dict, profile: str = "normative", ev_by_id: dict | None = None) -> list[dict]:
    """CAP: drop tail legs beyond a slip's leg limit or the per-cap-type limit (FULL has no leg limit).
    §17.3 (normative): GOALS / GOALRICH at ``slips.goals/goalrich.max_legs``; goal markets are exempt
    from the per-type cap when ``caps.goal_markets_uncapped``."""
    from .directive_select import is_goal_market   # noqa: PLC0415 - avoid an import cycle at load
    from . import directive_slips as DS             # noqa: PLC0415
    if set(result["slips"]) == set(DS.KINDS):       # §18: eleven slips, 39 legs each, §18.1 exemptions
        return _trim_eleven(result, by_id, DS, ev_by_id)
    s17 = profile != "reference"
    goal_free = s17 and bool(_CAPS.get("goal_markets_uncapped"))
    limits = {"BANKERS": P["slips"]["bankers"]["max_legs"],
              "GOALS": P["slips"]["goals"]["max_legs"] if s17 else _CAPS["max_picks"],
              "GOALRICH": P["slips"]["goalrich"]["max_legs"] if s17 else _CAPS["max_picks"],
              "ACCA39": _CAPS["max_picks"], "FULL": None}
    out = []
    for name, legs in result["slips"].items():
        kept, n_type = [], {}
        for leg in legs:
            ct = _leg_cap_type(leg, by_id[leg["eventId"]])
            full = limits.get(name) is not None and len(kept) >= limits[name]
            exempt = goal_free and is_goal_market(_leg_market_id(leg, by_id[leg["eventId"]]))
            if full or (not exempt and n_type.get(ct, 0) >= _CAPS["max_same_market_per_slip"]):
                out.append(dict(slip=name, eventId=leg["eventId"], check="CAP"))
                continue
            if not exempt:
                n_type[ct] = n_type.get(ct, 0) + 1
            kept.append(leg)
        result["slips"][name] = kept
    return out


def _leg_fails(kind: str, leg: dict, rec: dict, DS) -> bool:
    """LEG: the leg traces to a candidate of its fixture with the same odds / fair / p_val / p_vote,
    ``g == p_vote - fair``, and that candidate satisfies the slip's pool and rule."""
    c = next((c for c in rec.get("candidates") or [] if c.get("type_key") == leg.get("type_key")), None)
    if c is None or "edge_vote" not in c:
        return True
    same = all(abs(leg[k] - c[k]) <= TOL for k in ("odds", "fair", "p", "p_vote"))
    if not same or abs(leg["g"] - (c["p_vote"] - c["fair"])) > TOL:
        return True
    return not (DS.in_pool(c, kind) and DS.qualifies(kind, c, rec))


def _corner_leg_fails(leg: dict, rec: dict, ev: dict | None, devig: str) -> bool:
    """§20.11 LEG for a CORNERS leg, re-derived from the sidecar: the record's corner candidate with the
    leg's ``type_key``, its Over price (= leg odds = book_as odds), two-way fair, ``g = p_vote - fair``,
    group votes from the stated per-group ``p_vote`` and the §20.7 rule."""
    cs = P["corners"]["slip"]
    blk = rec.get("corners") or {}
    c = next((c for c in blk.get("candidates") or [] if c.get("type_key") == leg.get("type_key")), None)
    if ev is None or c is None or not blk.get("eligible") or not c.get("side", "").startswith("Over "):
        return True
    b = c["book_as"]
    m = MS.market_book(ev).get((b["market_name"], b["specifier"])) or {}
    o, ou = m.get(b["selection_desc"]), m.get("Under " + b["selection_desc"][len("Over "):])
    if not o or not ou or abs(o - leg["odds"]) > TOL or abs(b["odds"] - o) > TOL or abs(c["odds"] - o) > TOL:
        return True
    fair = _devig([o, ou], 0, devig)
    if abs(fair - c["fair"]) > TOL or abs(fair - leg["fair"]) > TOL:
        return True
    if any(abs(leg[k] - c[k]) > TOL for k in ("p", "p_vote")) or abs(leg["g"] - (c["p_vote"] - fair)) > TOL:
        return True
    green = [k for k, v in c["per_group"].items() if v["p_vote"] >= fair + _FL["green_margin"]]
    opp = [k for k, v in c["per_group"].items() if v["p_vote"] <= fair - _FL["oppose_margin"]]
    g = c["p_vote"] - fair
    return not (sorted(green) == sorted(c["green_groups"]) and sorted(opp) == sorted(c["opposing_groups"])
                and len(green) >= cs["min_green_groups"] and len(opp) <= cs["max_opposing"]
                and cs["odds_min"] <= o <= _G["odds_max"] and g >= cs["g_min"] and abs(g) <= _G["veto_abs_gap"])


def _trim_eleven(result: dict, by_id: dict, DS, ev_by_id: dict | None = None) -> list[dict]:
    """§18.1: LEG trace, one leg per fixture, <= slips.max_legs, <= max_same_market_per_slip per cap
    type except the exempt slips / markets (``directive_slips.type_cap_exempt``). §20.11: CORNERS
    legs are traced by ``_corner_leg_fails``."""
    out = []
    devig = (result.get("method") or {}).get("devig") or P["devig"]["method"]
    for name, legs in result["slips"].items():
        kept, n_type, seen = [], {}, set()
        for leg in legs:
            rec = by_id.get(leg["eventId"])
            if name == "CORNERS":
                bad = rec is None or _corner_leg_fails(leg, rec, (ev_by_id or {}).get(leg["eventId"]), devig)
            else:
                bad = rec is None or _leg_fails(name, leg, rec, DS)
            if bad:
                out.append(dict(slip=name, eventId=leg["eventId"], check="LEG"))
                continue
            ct = _leg_cap_type(leg, rec)
            exempt = DS.type_cap_exempt(name, _leg_market_id(leg, rec))
            if (leg["eventId"] in seen or len(kept) >= P["slips"]["max_legs"]
                    or (not exempt and n_type.get(ct, 0) >= _CAPS["max_same_market_per_slip"])):
                out.append(dict(slip=name, eventId=leg["eventId"], check="CAP"))
                continue
            seen.add(leg["eventId"])
            if not exempt:                           # exempt legs do not use up their type's cap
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
    devig = (result.get("method") or {}).get("devig") or ("proportional" if profile == "reference"
                                                           else P["devig"]["method"])
    benter = result.get("benter")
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
        fails = check_pick(pk, ev, rows_by_ev.get(rec["eventId"], {}), devig, benter)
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
    if result.get("board") is not None:                  # §18 single-pick board (not a slip)
        result["board"] = [leg for leg in result["board"] if leg["eventId"] not in bad]
    from . import directive_slips as DS                 # noqa: PLC0415 - avoid an import cycle at load
    eleven = set(result["slips"]) == set(DS.KINDS)
    by_id = {r["eventId"]: r for r in result["records"] if r["pick"] or eleven}
    trims = _trim_slips(result, by_id, profile, ev_by_id)
    if eleven:                                           # §18.4 meta + memberships follow the audited slips
        result["slips_meta"] = DS.slips_meta(result["slips"])
        DS.stamp_memberships(result)
    elif "slips_meta" in result:                         # §17.3 joint chances follow the trimmed slips
        from .directive_select import slips_meta        # noqa: PLC0415 - avoid an import cycle at load
        result["slips_meta"] = slips_meta(result["slips"], result["records"])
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
