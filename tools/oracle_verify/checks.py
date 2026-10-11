"""Verifier checks (spec §11.2 safety, §11.3 method agreement, §11.4 version guard, D20e).

Input slate: per-pick fields from spec §12. Accepted shapes (extra fields tolerated):
  * {"METHOD_VERSION", "NOW"?, "records": [§12 record, ...]}  — picks are records with a non-null `pick`;
  * {"METHOD_VERSION", "picks": [flat pick, ...]}               — a flat pick carries `eventId` plus the §12 pick fields
                                                                  (a nested `pick` object is merged in too).
Optional: top-level `slips` {name: [leg, ...]} (leg = {eventId, type_key?} or an eventId string; otherwise
membership is read from each pick's `slips` list) and top-level `bookedLegs` [{eventId, slip?, sportyMarket,
selectionLabel, booked_at?}] (or per-pick `booking` {bound_market, bound_selection, booked_at?}).
"""

from __future__ import annotations

import re

from . import VERIFIER_METHOD_VERSION
from . import method as mt
from .data import (
    ladder_keys, ladder_lookup, ladder_of, load_method_state, market_index, num, odds_num, parse_iso, resolve_profile,
)
from .devig import fair_two_way

TOL = 1e-9
NUM_TOL = 1e-6  # engine-vs-verifier numeric agreement (JSON round-trip safe); gates keep TOL
REQUIRED = ("eventId", "cat", "side", "odds", "fair", "p", "edge", "tier", "green", "opposing", "applicable", "per_family")
MONEY_SLIPS = ("BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL")

# §10.7(3) observed SportyBet bindings, keyed by universe row id.
_OBSERVED_BIND = {
    "orh25": ("Home Team or Over 2.5", "Yes"),
    "ora25": ("Away or Over 2.5", "Yes"),
    "weh_h": ("Win Either Half", "Yes"),
    "weh_a": ("Win Either Half", "Yes"),
    "bhu15_no": ("Both Halves Under 1.5", "No"),
}

_AH_SIDE = re.compile(r"^(Home|Away) \(([+-]?\d+(?:\.\d+)?)\)$")


# ---------------------------------------------------------------------------
# Label -> universe row (§4.8, §4.4)
# ---------------------------------------------------------------------------

_LABELS = None


def _label_rows():
    global _LABELS
    if _LABELS is None:
        _LABELS = {}
        for row in mt.base_rows(True) + mt.restricted_rows():
            _LABELS.setdefault((row["cat"], row["side"]), row)
        corners = {"id": "cor75", "cat": "Corners - Over/Under", "cls": "C", "restricted": False}
        _LABELS[("Corners - Over/Under", "Over 7.5")] = dict(
            corners, side="Over 7.5",
            price={"kind": "two", "name": "Corners - Over/Under", "spec": "total=7.5", "sel": "Over 7.5", "partner": "Under 7.5", "gb": None})
    return _LABELS


def row_for_label(cat, side, P, prof=None):
    """Universe row for a display label, or None. AH labels map to the ladder key.
    Without the profile's extra markets (reference §13.1) there is no Goal Bounds alt price."""
    if cat == "Asian Handicap":
        m = _AH_SIDE.match(side or "")
        if not m:
            return None
        h = float(m.group(2))
        sd = m.group(1).lower()
        key = h if sd == "home" else -h
        if key == 0:
            key = 0.0
        return {"id": f"ah_{sd}_{key:g}", "cat": cat, "side": side, "cls": "R", "restricted": False,
                "price": {"kind": "ah", "key": key, "side": sd}}
    if cat == "Corners - Over/Under":
        L = P["corners"]["line"]
        if side != "Over %g" % L:
            return None
    row = _label_rows().get((cat, side))
    if row is not None and prof is not None and not prof["extra_markets"] and row["price"].get("gb"):
        row = dict(row, price=dict(row["price"], gb=None))
    return row


def expected_cap_type(row) -> str:
    if row["cat"] == "Asian Handicap":
        return "Asian Handicap"
    return f"{row['price']['name']}|{row['price']['spec']}"


# ---------------------------------------------------------------------------
# AH sign proof (§5.4)
# ---------------------------------------------------------------------------

def _hcp_value(desc, side):
    m = re.match(r"^" + side + r" \(([+-]?\d+(?:\.\d+)?)\)$", desc or "")
    return float(m.group(1)) if m else None


def ah_sign_proof(ev, P) -> list:
    """Returns the list of failed §5.4 checks for this fixture (empty = proven)."""
    fails = []
    ladder = ladder_of(ev)
    mk = market_index(ev)
    # (1) label identity
    for (name, spec), sel in mk.items():
        if name != "Handicap" or not spec.startswith("hcp=") or ":" in spec:
            continue
        k = num(spec[4:])
        if k is None:
            continue
        ks, rung = ladder_lookup(ladder, k)
        if rung is None:
            continue
        for desc, o in sel.items():
            hv, av = _hcp_value(desc, "Home"), _hcp_value(desc, "Away")
            if hv is not None and hv == k and o != odds_num(rung.get("home")):
                fails.append(f"AH_LABEL_IDENTITY(hcp={spec[4:]} home {o} != ladder {rung.get('home')})")
            if av is not None and av == -k and o != odds_num(rung.get("away")):
                fails.append(f"AH_LABEL_IDENTITY(hcp={spec[4:]} away {o} != ladder {rung.get('away')})")
    # (2) DNB anchor
    _, r0 = ladder_lookup(ladder, 0.0)
    dnb = mk.get(("Draw No Bet", ""))
    if r0 is not None and dnb:
        lh, la = odds_num(r0.get("home")), odds_num(r0.get("away"))
        dh, da = dnb.get("Home"), dnb.get("Away")
        if lh and la and dh and da:
            if (lh < la) != (dh < da) or (lh == la) != (dh == da):
                fails.append("AH_DNB_ORDER(cheaper side differs)")
            gap = abs(fair_two_way(lh, la) - fair_two_way(dh, da))
            if gap > P["verify"]["ah_dnb_fair_tol"]:
                fails.append(f"AH_DNB_FAIR(gap {gap:.4f} > {P['verify']['ah_dnb_fair_tol']})")
    # (3) monotonicity
    prev = None
    for k in ladder_keys(ladder):
        _, rung = ladder_lookup(ladder, k)
        h, a = odds_num(rung.get("home")), odds_num(rung.get("away"))
        if h is None or a is None:
            continue
        if prev is not None and (h > prev[1] or a < prev[2]):
            fails.append(f"AH_MONOTONIC(key {prev[0]:g} -> {k:g})")
        prev = (k, h, a)
    return fails


# ---------------------------------------------------------------------------
# Slate normalisation
# ---------------------------------------------------------------------------

def _version_of(slate):
    for k in ("METHOD_VERSION", "method_version"):
        if slate.get(k):
            return slate[k]
    for r in slate.get("records") or []:
        if r.get("method_version"):
            return r["method_version"]
    for p in ([] if isinstance(slate.get("records"), list) else slate.get("picks") or []):
        if isinstance(p, dict) and p.get("method_version"):
            return p["method_version"]
    return None


def normalise_slate(slate: dict):
    """-> (picks, engine_no_bet_ids, slips{name: [eventId...]}, booked{(eventId): [leg...]})."""
    picks, nobet = [], set()
    if isinstance(slate.get("records"), list):
        for r in slate["records"]:
            if not isinstance(r, dict):
                continue
            if r.get("pick"):
                p = dict(r["pick"])
                for k in ("eventId", "home", "away", "kickoff_utc", "method_version"):
                    if k in r and k not in p:
                        p[k] = r[k]
                picks.append(p)
            elif r.get("eventId"):
                nobet.add(r["eventId"])
    for p in ([] if isinstance(slate.get("records"), list) else slate.get("picks") or []):
        if not isinstance(p, dict):
            continue
        q = dict(p)
        if isinstance(p.get("pick"), dict):
            q.update(p["pick"])
        picks.append(q)
    for p in picks:
        if "type_key" not in p and p.get("cat") is not None and p.get("side") is not None:
            p["type_key"] = f"{p['cat']} {p['side']}"
    slips: dict = {}
    if isinstance(slate.get("slips"), dict):
        for name, legs in slate["slips"].items():
            ids = []
            for leg in legs or []:
                ids.append(leg if isinstance(leg, str) else (leg or {}).get("eventId"))
            slips[name] = ids
    else:
        for p in picks:
            for name in p.get("slips") or []:
                slips.setdefault(name, []).append(p.get("eventId"))
    booked: dict = {}
    for leg in slate.get("bookedLegs") or []:
        if isinstance(leg, dict) and leg.get("eventId"):
            booked.setdefault(leg["eventId"], []).append(leg)
    for p in picks:
        b = p.get("booking")
        if isinstance(b, dict) and (b.get("bound_market") is not None or b.get("bound_selection") is not None):
            booked.setdefault(p.get("eventId"), []).append(
                {"eventId": p.get("eventId"), "sportyMarket": b.get("bound_market"),
                 "selectionLabel": b.get("bound_selection"), "booked_at": b.get("booked_at")})
    return picks, nobet, slips, booked


# ---------------------------------------------------------------------------
# Per-pick safety (§11.2)
# ---------------------------------------------------------------------------

def _feed_triple(p, row):
    """The (name, specifier, desc) the pick claims it is booked at."""
    ba = p.get("book_as") if isinstance(p.get("book_as"), dict) else None
    if ba and ba.get("market_name") is not None:
        return ba.get("market_name"), ba.get("specifier") or "", ba.get("selection_desc")
    if p.get("market_name") is not None:
        return p.get("market_name"), p.get("specifier") or "", p.get("selection_desc")
    if row is None:
        return None
    pr = row["price"]
    if pr["kind"] == "ah":
        return "ahLadder", None, pr["side"]
    return pr["name"], pr["spec"], pr["sel"]


def _ah_book_as_check(ba, key, side):
    """book_as must be the Handicap outcome at the same home-handicap key and side.

    Ladder keys are the HOME handicap (spec §5.4), so hcp=<key>; the away side's
    own handicap is -key.
    """
    out = []
    if ba.get("market_name") not in ("Handicap", "Asian Handicap"):
        out.append(f"BOOK_AS_MISMATCH(AH booked as {ba.get('market_name')})")
        return out
    spec = str(ba.get("specifier") or "")
    hcp = num(spec.split("=", 1)[1]) if "=" in spec else num(spec)
    if hcp is None or abs(hcp - key) > 1e-9:
        out.append(f"AH_SIGN(book_as {spec} != ladder key {key:g})")
    desc = str(ba.get("selection_desc") or "").lower()
    if not desc.startswith(side):
        out.append(f"AH_SIGN(book_as selection {ba.get('selection_desc')} is not the {side} side)")
    return out


def _expected_triples(row):
    pr = row["price"]
    if pr["kind"] == "ah":
        return None
    out = [(pr["name"], pr["spec"], pr["sel"])]
    if pr.get("gb"):
        out.append((pr["gb"][0], pr["gb"][1], pr["gb"][2]))
    return out


def _f(x):
    return num(x)


def _close(a, b):
    return a is not None and b is not None and abs(a - b) <= NUM_TOL


def safety_checks(p, ev, P, now, prof, bent=None) -> list:
    """Returns the failure reasons (empty = pass) for checks 1-4, 7, 8 and 9 of §11.2."""
    reasons = []
    G_ = P["gates"]
    cat, side = p.get("cat"), p.get("side")
    row = row_for_label(cat, side, P, prof) if cat is not None else None

    # 4. restricted (label and the booked triple)
    if cat is not None and (mt.is_restricted(cat, side or "", P) or (row is not None and row.get("restricted"))):
        reasons.append("RESTRICTED_MARKET")
    trip = _feed_triple(p, row)
    if trip is not None and trip[0] not in (None, "ahLadder") and mt.is_restricted(trip[0], trip[2] or "", P):
        if "RESTRICTED_MARKET" not in reasons:
            reasons.append("RESTRICTED_MARKET")

    # 2. label match
    if row is None:
        reasons.append(f"LABEL_UNKNOWN({cat} / {side})")
        return reasons
    mk = market_index(ev)
    ladder = ladder_of(ev)
    feed_price = None
    if row["price"]["kind"] == "ah":
        key = row["price"]["key"]
        # Price triple: the ladder rung the pick was priced on (book_as is the
        # SportyBet "Handicap" outcome it books at, checked separately below).
        if p.get("market_name") is not None:
            trip = (p.get("market_name"), p.get("specifier") or "", p.get("selection_desc"))
        ba = p.get("book_as") if isinstance(p.get("book_as"), dict) else None
        if ba and ba.get("market_name") not in (None, "ahLadder"):
            reasons.extend(_ah_book_as_check(ba, key, row["price"]["side"]))
        if trip[0] != "ahLadder":
            reasons.append(f"LABEL_MISMATCH(AH label booked as {trip[0]})")
        else:
            if trip[1] not in (None, "") and num(trip[1]) != key:
                reasons.append(f"AH_SIGN(label {side} = key {key:g}, pick uses key {trip[1]})")
            if (trip[2] or "").lower() != row["price"]["side"]:
                reasons.append(f"AH_SIGN(label {side} is the {row['price']['side']} side, pick uses {trip[2]})")
        ks, rung = ladder_lookup(ladder, key)
        if rung is None:
            reasons.append(f"LABEL_MISSING(ahLadder key {key:g})")
        else:
            feed_price = odds_num(rung.get(row["price"]["side"]))
        # 3. AH sign proof
        reasons.extend(ah_sign_proof(ev, P))
    else:
        exp = _expected_triples(row)
        if trip not in exp:
            reasons.append(f"LABEL_MISMATCH({cat} / {side} cannot be booked as {trip})")
        else:
            m = mk.get((trip[0], trip[1]))
            if m is None or trip[2] not in m:
                reasons.append(f"LABEL_MISSING({trip} not in allMarkets)")
            else:
                feed_price = m.get(trip[2])

    # 1. odds verbatim
    o = _f(p.get("odds"))
    if feed_price is None or o is None or o != feed_price:
        reasons.append(f"ODDS_NOT_VERBATIM(slate {p.get('odds')} vs sidecar {feed_price})")
    ba = p.get("book_as") if isinstance(p.get("book_as"), dict) else None
    if ba and ba.get("odds") is not None and _f(ba.get("odds")) != feed_price:
        reasons.append(f"ODDS_NOT_VERBATIM(book_as {ba.get('odds')} vs sidecar {feed_price})")

    # 7. kickoff
    ko = ev.get("kickoff_utc")
    try:
        ko_ts = parse_iso(ko).timestamp()
    except (TypeError, ValueError, AttributeError):
        ko_ts = None
    if ko_ts is None or ko_ts <= now.timestamp() + P["kickoff"]["analysis_min_minutes"] * 60:
        reasons.append("KICKOFF_TOO_CLOSE")

    # 8. arithmetic
    # §5 / §16.5: fair recomputed with the profile's de-vig (Shin in the normative profile).
    priced = mt.price_row(row, mk, ladder, prof["devig"], P)
    fair_s, p_s, edge_s = _f(p.get("fair")), _f(p.get("p")), _f(p.get("edge"))
    if priced is None:
        reasons.append("FAIR_UNDEFINED")
    else:
        o_v, fair_v, _, _, fprop_v = priced
        if not _close(fair_v, fair_s):
            reasons.append(f"FAIR_MISMATCH(slate {fair_s} vs recomputed {prof['devig']} {fair_v})")
        fp_s = _f(p.get("fair_prop"))
        if fp_s is not None and not _close(fprop_v, fp_s):
            reasons.append(f"FAIR_PROP_MISMATCH(slate {fp_s} vs recomputed {fprop_v})")
        if o is not None and o_v != o:
            reasons.append(f"BOOKED_PRICE_NOT_BEST(slate {o} vs {o_v})")
    if p_s is not None and fair_s is not None and not _close(edge_s, p_s - fair_s):
        reasons.append(f"EDGE_ARITH(edge {edge_s} != p - fair {p_s - fair_s if p_s is not None else None})")
    if edge_s is None or edge_s < G_["edge_min"] - TOL:
        reasons.append(f"EDGE_GATE(edge {edge_s} < {G_['edge_min']})")
    if edge_s is None or abs(edge_s) > G_["veto_abs_gap"] + TOL:
        reasons.append(f"VETO_GATE(|edge| {edge_s} > {G_['veto_abs_gap']})")
    if p_s is None or p_s < G_["p_min"] - TOL:
        reasons.append(f"P_GATE(p {p_s} < {G_['p_min']})")
    ev_s = _f(p.get("ev"))
    if ev_s is not None and p_s is not None and o is not None:
        q = _f(p.get("push")) or 0.0
        if not _close(ev_s, p_s * (1 - q) * o + q - 1):
            reasons.append(f"EV_ARITH(ev {ev_s} != {p_s * (1 - q) * o + q - 1})")
    if prof["ev_gate"]:
        reasons.extend(ev_gate_check(p, P, prof, bent, fair_s, p_s, o))
    pf = p.get("per_family")
    app = list(p.get("applicable") or [])
    if isinstance(pf, dict) and fair_s is not None:
        gthr = fair_s + P["flags"]["green_margin"]
        othr = fair_s - P["flags"]["oppose_margin"]
        grn, opp = [], []
        for n in app:
            v = pf.get(n)
            v = _family_p(v)
            if v is None:
                reasons.append(f"FLAG_INPUT_MISSING({n})")
                continue
            if v >= gthr:
                grn.append(n)
            elif v <= othr:
                opp.append(n)
        if set(grn) != set(p.get("green") or []):
            reasons.append(f"GREEN_RECOMPUTE(slate {sorted(p.get('green') or [])} vs {sorted(grn)})")
        if set(opp) != set(p.get("opposing") or []):
            reasons.append(f"OPPOSING_RECOMPUTE(slate {sorted(p.get('opposing') or [])} vs {sorted(opp)})")
    tier = p.get("tier")
    if prof["evidence_groups"]:
        reasons.extend(group_tier_check(p, P))
    else:
        g, a, op = len(p.get("green") or []), len(app), len(p.get("opposing") or [])
        if tier == "STRONG":
            if not (g >= G_["strong_min_flags"] and op <= G_["strong_max_opposing"]):
                reasons.append(f"TIER_FLAGS(STRONG with {g} green, {op} opposing)")
        elif tier == "SUPPORTED":
            if not (a >= G_["supported_min_applicable"] and g == a and op == 0):
                reasons.append(f"TIER_FLAGS(SUPPORTED with {g} of {a} green, {op} opposing)")
        else:
            reasons.append(f"TIER_UNKNOWN({tier})")
    return reasons


def _family_p(v):
    """The family probability flags are decided on: §6.5 p_debiased (reference) or the
    §16.4 recalibrated value (accepted under any of the names below)."""
    if isinstance(v, dict):
        for k in ("p_debiased", "p_recal", "p_cal", "p"):
            if _f(v.get(k)) is not None:
                return _f(v.get(k))
        return None
    return _f(v)


def group_tier_check(p, P) -> list:
    """§16.3 group-tier consistency: evidence-group votes rebuilt from the pick's family
    green / opposing / applicable lists must support the stated tier; group lists or
    counts the slate states must match the rebuilt ones."""
    out = []
    gv = mt.group_votes(p.get("applicable") or [], p.get("green") or [], p.get("opposing") or [], P)
    grn = [g["group"] for g in gv if g["vote"] == "green"]
    opp = [g["group"] for g in gv if g["vote"] == "opposing"]
    app = [g["group"] for g in gv]
    for key, mine in (("green_groups", grn), ("opposing_groups", opp), ("applicable_groups", app)):
        st = p.get(key)
        if st is None:
            continue
        if isinstance(st, (int, float)) and not isinstance(st, bool):
            if int(st) != len(mine):
                out.append(f"GROUP_RECOMPUTE({key}: slate {st} vs {len(mine)})")
        elif set(st) != set(mine):
            out.append(f"GROUP_RECOMPUTE({key}: slate {sorted(st)} vs {sorted(mine)})")
    strong, supp = mt.flag_tiers(len(grn), len(opp), len(app), P, True)
    tier = p.get("tier")
    if tier == "STRONG" and not strong:
        out.append(f"TIER_GROUPS(STRONG with {len(grn)} of {len(app)} groups green, {len(opp)} opposing)")
    elif tier == "SUPPORTED" and not supp:
        out.append(f"TIER_GROUPS(SUPPORTED with {len(grn)} of {len(app)} groups green, {len(opp)} opposing)")
    elif tier not in ("STRONG", "SUPPORTED"):
        out.append(f"TIER_UNKNOWN({tier})")
    return out


def ev_gate_check(p, P, prof, bent, fair_s, p_s, o) -> list:
    """§16.6 EV-gate recomputation: c from the pick's p and fair with (α, β), EV_gate at
    the booked odds (book_as.odds, else odds). DROP when EV_gate < ev_min; a stated c or
    ev_gate must match the recomputation."""
    if fair_s is None or p_s is None:
        return ["EV_GATE_INPUT_MISSING"]
    ba = p.get("book_as") if isinstance(p.get("book_as"), dict) else {}
    ob = _f(ba.get("odds")) or o
    if ob is None:
        return ["EV_GATE_INPUT_MISSING(odds)"]
    q = _f(p.get("push")) or 0.0
    a, b = (bent["alpha"], bent["beta"]) if (prof["benter"] and bent) else (1.0, 0.0)
    c = mt.benter_c(p_s, fair_s, a, b)
    evg = c * (1 - q) * ob + q - 1
    out = []
    c_s, evg_s = _f(p.get("c")), _f(p.get("ev_gate"))
    if c_s is not None and not _close(c_s, c):
        out.append(f"BENTER_C_ARITH(c {c_s} != {c})")
    if evg_s is not None and not _close(evg_s, evg):
        out.append(f"EV_GATE_ARITH(ev_gate {evg_s} != {evg})")
    if evg < P["gates"]["ev_min"] - TOL:
        out.append(f"EV_GATE(ev_gate {evg:.6f} < {P['gates']['ev_min']})")
    return out


def bound_market_check(p, row, legs, P) -> list:
    """§10.7(3) for every booked leg of this pick."""
    reasons = []
    if row is None:
        return reasons
    pr = row["price"]
    if row["id"] in _OBSERVED_BIND:
        exp_m, exp_s = _OBSERVED_BIND[row["id"]]
    elif pr["kind"] == "ah":
        exp_m, exp_s = "Handicap", row["side"]
    else:
        trip = _feed_triple(p, row)
        exp_m, exp_s = trip[0], trip[2]
    for leg in legs:
        bm, bs = leg.get("sportyMarket"), leg.get("selectionLabel")
        ok_m = bm == exp_m
        if pr["kind"] == "ah":
            # AH binding not yet observed (spec §10.7(3)); accept the allMarkets label of the same handicap value.
            h = _hcp_value(bs or "", row["price"]["side"].capitalize())
            sh = _hcp_value(row["side"], row["price"]["side"].capitalize())
            ok_s = h is not None and sh is not None and h == sh
            ok_m = bm in ("Handicap", "Asian Handicap")
        else:
            ok_s = bs == exp_s
        if not (ok_m and ok_s):
            reasons.append(f"WRONG_MARKET_BOUND(bound {bm} / {bs}, expected {exp_m} / {exp_s})")
        bat = leg.get("booked_at")
        if bat:
            try:
                ko = parse_iso(p.get("kickoff_utc") or "").timestamp()
                if ko - parse_iso(bat).timestamp() < P["kickoff"]["booking_min_minutes"] * 60:
                    reasons.append("BOOKED_TOO_CLOSE_TO_KICKOFF")
            except (TypeError, ValueError, AttributeError):
                pass
    return reasons


def slip_checks(slips, picks_by_id, P, prof) -> dict:
    """§11.2(6). Returns {eventId: [reasons]} for legs that break a slip limit."""
    out: dict = {}
    lim = P["caps"]["max_picks"]
    cmax = P["caps"]["max_same_market_per_slip"]
    bmax = P["slips"]["bankers"]["max_legs"]
    for name, ids in slips.items():
        limit = None if name == "FULL" else (min(bmax, lim) if name == "BANKERS" else lim)
        counts: dict = {}
        seen = set()
        for i, eid in enumerate(ids):
            if eid in seen:
                out.setdefault(eid, []).append(f"SLIP_DUPLICATE_FIXTURE({name})")
                continue
            seen.add(eid)
            if limit is not None and i >= limit:
                out.setdefault(eid, []).append(f"SLIP_OVER_LIMIT({name} > {limit})")
            p = picks_by_id.get(eid)
            if p is None:
                out.setdefault(eid, []).append(f"SLIP_LEG_NOT_A_PICK({name})")
                continue
            if name in MONEY_SLIPS and prof["type_caps"]:
                row = row_for_label(p.get("cat"), p.get("side"), P, prof)
                if row is not None:
                    ct = expected_cap_type(row)
                    counts[ct] = counts.get(ct, 0) + 1
                    if counts[ct] > cmax:
                        out.setdefault(eid, []).append(f"SLIP_TYPE_CAP({name}: {ct} > {cmax})")
    return out


# ---------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------

def _method_diff(p, vp) -> list:
    """Compare an engine pick with the verifier's pick for the same fixture."""
    if vp is None:
        return ["METHOD_DISAGREE(verifier: NO BET)"]
    diffs = []
    if p.get("type_key") != vp["type_key"]:
        diffs.append(f"METHOD_DISAGREE(market: engine {p.get('type_key')}, verifier {vp['type_key']})")
    elif p.get("tier") != vp["tier"]:
        diffs.append(f"METHOD_DISAGREE(tier: engine {p.get('tier')}, verifier {vp['tier']})")
    else:
        for k_e, k_v in (("green", "green"), ("opposing", "opposing"), ("applicable", "applicable")):
            if list(p.get(k_e) or []) != list(vp[k_v]) and set(p.get(k_e) or []) != set(vp[k_v]):
                diffs.append(f"METHOD_DISAGREE({k_e}: engine {p.get(k_e)}, verifier {vp[k_v]})")
        for k in ("fair", "p", "edge"):
            if not _close(_f(p.get(k)), vp[k]):
                diffs.append(f"METHOD_DISAGREE({k}: engine {p.get(k)}, verifier {vp[k]})")
    return diffs


def _sha_of(slate):
    """The engine's stamped method_state sha256 (top level, else the first record that
    carries it); null or absent -> None."""
    if "method_state_sha256" in slate:
        return slate.get("method_state_sha256") or None
    for r in slate.get("records") or []:
        if isinstance(r, dict) and "method_state_sha256" in r:
            return r.get("method_state_sha256") or None
    return None


def verify(slate: dict, sidecar: dict, P: dict, now_iso: str, profile: str = "normative", derived=None,
           state_path=None) -> dict:
    prof = resolve_profile(P, profile)
    now = parse_iso(now_iso)
    events = {e.get("eventId"): e for e in sidecar.get("events") or []}
    picks, nobet, slips, booked = normalise_slate(slate)
    alerts = []

    eng_ver = _version_of(slate)
    safety_only = eng_ver != VERIFIER_METHOD_VERSION or eng_ver != P["METHOD_VERSION"] \
        or VERIFIER_METHOD_VERSION != P["METHOD_VERSION"]
    so_reason = "VERSION_MISMATCH"
    if safety_only:
        alerts.append(f"VERSION_MISMATCH: engine {eng_ver!r}, verifier {VERIFIER_METHOD_VERSION!r}, "
                      f"params {P['METHOD_VERSION']!r} -> safety checks only, no method veto (§11.4)")
    state, my_sha = load_method_state(P, state_path)
    bent = mt.benter_params(P, prof, state)
    if prof.get("method_state"):
        # §16.9: a learned-state sha mismatch is treated like a METHOD_VERSION mismatch (§11.4).
        eng_sha = _sha_of(slate)
        if eng_sha != my_sha:
            safety_only, so_reason = True, ("METHOD_STATE_MISMATCH" if not safety_only else "VERSION_MISMATCH")
            alerts.append(f"METHOD_STATE_MISMATCH: engine method_state_sha256 {eng_sha!r}, verifier {my_sha!r} "
                          f"-> safety checks only, no method veto (§16.9, §11.4)")

    per = []  # [pick, reasons_safety, reasons_info]
    count_by_id: dict = {}
    for p in picks:
        count_by_id[p.get("eventId")] = count_by_id.get(p.get("eventId"), 0) + 1
    picks_by_id = {p.get("eventId"): p for p in picks}
    slip_fail = slip_checks(slips, picks_by_id, P, prof)

    for p in picks:
        eid = p.get("eventId")
        safety, info = [], []
        missing = [k for k in REQUIRED if p.get(k) is None]
        if missing:
            info.append(f"MISSING_FIELDS({', '.join(missing)})")
        ev = events.get(eid)
        if ev is None:
            safety.append("UNKNOWN_EVENT")
        else:
            if p.get("kickoff_utc") is None:
                p["kickoff_utc"] = ev.get("kickoff_utc")
            safety.extend(safety_checks(p, ev, P, now, prof, bent))
            row = row_for_label(p.get("cat"), p.get("side"), P, prof)
            safety.extend(bound_market_check(p, row, booked.get(eid, []), P))
        if count_by_id.get(eid, 0) > 1:
            safety.append("DUPLICATE_FIXTURE")
        safety.extend(slip_fail.get(eid, []))
        per.append([p, safety, info])

    # §11.3 method agreement
    mode = "SAFETY_ONLY" if safety_only else "NORMAL"
    disagree_ids: dict = {}
    share = None
    verifier_only = []
    if not safety_only:
        d = derived if derived is not None else mt.derive(sidecar, P, profile, now_iso, state_path)
        vpicks = {}
        for r in d["fixtures"]:
            if r.get("pick"):
                c = r["pick"]
                vpicks[r["eventId"]] = {"type_key": c["type_key"], "tier": c["tier"], "green": c["green"],
                                        "opposing": c["opposing"], "applicable": c["applicable"],
                                        "fair": c["fair"], "p": c["p"], "edge": c["edge"]}
        eng_ids = set()
        for p, _, info in per:
            if any(x.startswith("MISSING_FIELDS") for x in info):
                continue
            eid = p.get("eventId")
            eng_ids.add(eid)
            diffs = _method_diff(p, vpicks.get(eid))
            if diffs:
                disagree_ids[eid] = diffs
        for eid in vpicks:
            if eid not in eng_ids and eid not in picks_by_id:
                verifier_only.append(eid)
        either = eng_ids | set(vpicks)
        n_dis = len(disagree_ids) + len(verifier_only)
        share = (n_dis / len(either)) if either else 0.0
        if share > P["disagreement"]["engine_mismatch_share"]:
            mode = "ENGINE_MISMATCH"
            alerts.append(f"ENGINE_MISMATCH: disagreement share {share:.3f} > {P['disagreement']['engine_mismatch_share']} "
                          f"({n_dis} of {len(either)} fixtures); safety-passing picks ship labelled ENGINE_MISMATCH (§11.3)")
        elif n_dis:
            alerts.append(f"METHOD_DISAGREEMENT: {n_dis} fixture(s) disagree (share {share:.3f}); engine picks dropped: "
                          f"{sorted(disagree_ids)}; verifier-only picks: {sorted(verifier_only)}")

    out = []
    for p, safety, info in per:
        eid = p.get("eventId")
        reasons = list(safety)
        if safety:
            verdict = "DROP"
        elif mode == "SAFETY_ONLY":
            verdict, reasons = "SAFETY_ONLY", [so_reason] + info
        elif info:
            verdict, reasons = "SAFETY_ONLY", info
        elif mode == "ENGINE_MISMATCH":
            verdict, reasons = "SAFETY_ONLY", ["ENGINE_MISMATCH"] + disagree_ids.get(eid, [])
        elif eid in disagree_ids:
            verdict, reasons = "DROP", disagree_ids[eid]
        else:
            verdict = "PASS"
        if safety and info:
            reasons += info
        out.append({"eventId": eid, "market": p.get("type_key"), "verdict": verdict, "reasons": reasons})

    drops = [o for o in out if o["verdict"] == "DROP" and not o["reasons"][0].startswith("METHOD_DISAGREE")]
    if drops:
        alerts.append(f"SAFETY_DROP: {len(drops)} pick(s) failed §11.2 safety checks: {sorted(str(o['eventId']) for o in drops)}")
    summary = {"total": len(out), "PASS": 0, "DROP": 0, "SAFETY_ONLY": 0}
    for o in out:
        summary[o["verdict"]] += 1
    all_pass = summary["PASS"] == summary["total"] and not verifier_only and mode == "NORMAL"
    return {
        "verifier": "oracle_verify",
        "METHOD_VERSION": VERIFIER_METHOD_VERSION,
        "engine_METHOD_VERSION": eng_ver,
        "NOW": now_iso,
        "profile": prof["name"],
        "mode": mode,
        "disagreement": {"share": share, "threshold": P["disagreement"]["engine_mismatch_share"],
                         "engine_picks_disagreeing": sorted(disagree_ids), "verifier_only_picks": sorted(verifier_only)},
        "picks": out,
        "summary": summary,
        "alerts": alerts,
        "all_checks_pass": all_pass,
    }
