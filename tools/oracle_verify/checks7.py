"""§23 verifier checks: the seven booking slips.

Structural (slate + sidecar only; always run, also in safety-only mode): known
seven slip kinds, one leg per fixture, <= slips.max_legs[kind] legs, the leg
is an allowed market (NOT_ALLOWED_MARKET) with the A2 pick floor on the three
named ids (PICK_FLOOR), no analyst VETO (ANALYST_VETO), odds verbatim, kickoff > analysis_min_minutes away,
Shin fair of the sidecar two-way book, g = p_vote - fair with the §7.1 gates,
STRONG/SUPPORTED tier consistency, market set per slip, MORNING/EVENING
kickoff windows, Elite gates (all-green, p_vote/g floors, no thin/cup fixture,
no DOWNGRADE), slips_meta arithmetic.
Method (NORMAL mode, against the verifier's own derive): every slip's ordered
legs (SLIPS_MISMATCH), slips_meta products.
"""

from __future__ import annotations

from . import method as mt
from . import checks20 as c20
from . import slips7 as s7
from . import slips20 as s20
from .checks import _f, row_for_label
from .data import ladder_of, market_index, num, parse_iso
from .devig import fair_two_way, shin_two_way

TOL = 1e-9


def _rel_ok(a, b):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= 1e-9 * abs(b)


def seven_goal_rows_by_label():
    if not hasattr(seven_goal_rows_by_label, "_m"):
        seven_goal_rows_by_label._m = {(r["cat"], r["side"]): r for r in mt.seven_goal_rows()}
    return seven_goal_rows_by_label._m


def leg_row(leg, P, prof):
    """Universe row of a seven slip leg from its cat/side (or its type_key)."""
    cat, side = leg.get("cat"), leg.get("side")
    tk = str(leg.get("type_key") or "")
    if cat is None or side is None:
        for (c_, s_) in seven_goal_rows_by_label():
            if f"{c_} {s_}" == tk:
                cat, side = c_, s_
                break
        if cat is None:
            for row in s20.candidate_rows(P):
                if row["type_key"] == tk:
                    return row
            # [2026-10-21] A leg whose payload carries no `cat`/`side` still names
            # its market in the type_key. Split it against the known categories and
            # resolve through `row_for_label`, so an engine-priced rung is not
            # reported as an unknown market. Before this, `Asian Handicap Home
            # (-0.5)` — a live ladder rung the verifier CAN price — came back None
            # and every such leg was DROPped off the card (6 of the 11
            # SLIP_LEG_DROPs on 2026-10-21, lifting the disagreement share to 0.303).
            by_text = _row_by_label_text(tk, P, prof)
            if by_text is not None:
                return by_text
            return None
    row = seven_goal_rows_by_label().get((cat, side))
    if row is not None:
        return row
    for cand in s20.candidate_rows(P):
        if (cand["name"], "Over " + cand["sel"].split("Over ", 1)[-1]) == (cat, side) \
                or cand["type_key"] == tk:
            return cand
    return row_for_label(cat, side, P, prof)


def _known_categories(P):
    """Every display category the verifier can resolve a label for, longest first.

    Built from the universe itself (not a hand-typed list), so a category the
    contract adds is resolvable the moment its rows exist. Longest-first matters:
    "Asian Handicap" and "Asian Handicap Home (...)"-style labels must not be
    split at the shorter prefix.
    """
    cats = set()
    try:
        for rows in (mt.base_rows(True), mt.base_rows(False), mt.restricted_rows(),
                     mt.seven_universe_rows(), mt.seven_goal_rows(), s20.candidate_rows(P)):
            for row in rows:
                cat = row.get("cat") or row.get("name")
                if isinstance(cat, str) and cat:
                    cats.add(cat)
    except (AttributeError, TypeError):
        pass
    cats.update({"Asian Handicap", "Corners 1X2"})
    return sorted(cats, key=len, reverse=True)


def _row_by_label_text(tk, P, prof):
    """The universe row for a `"<cat> <side>"` type_key, or None.

    `Asian Handicap Home (-0.5)` -> row_for_label("Asian Handicap", "Home (-0.5)").
    A category the universe has no row for (`Corners 1X2 Away` today) returns None
    and stays `LABEL_UNKNOWN` — an honest "the verifier cannot price this yet",
    which ships soft rather than deleting the leg.
    """
    text = str(tk or "")
    for cat in _known_categories(P):
        if text.startswith(cat + " "):
            row = row_for_label(cat, text[len(cat) + 1:], P, prof)
            if row is not None:
                return row
    return None


def _corner_row_of(tk, P):
    for row in s20.candidate_rows(P):
        if row["type_key"] == tk:
            return row
    return None


def structural(slate, events, P, prof, now):
    """-> (leg verdict rows [{slip, index, eventId, type_key, reasons}], slate-level failures [str])."""
    kinds = s7.kinds(P)
    raw = slate.get("slips") if isinstance(slate.get("slips"), dict) else {}
    fails = []
    for k in kinds:
        if k not in raw:
            fails.append(f"SLIP_KIND_MISSING({k})")
    for k in raw:
        if k not in kinds:
            fails.append(f"SLIP_KIND_UNEXPECTED({k})")
    rows = []
    vetoed = _vetoed_keys(slate)
    for kind, legs in raw.items():
        if kind not in kinds:
            continue
        lim = s7.max_legs(P, kind)
        seen = set()
        for i, leg in enumerate(legs or []):
            leg = leg if isinstance(leg, dict) else {"eventId": leg}
            eid = leg.get("eventId")
            reasons = []
            if eid in seen:
                reasons.append(f"SLIP_DUPLICATE_FIXTURE({kind})")
            seen.add(eid)
            if i >= lim:
                reasons.append(f"SLIP_OVER_LIMIT({kind} > {lim})")
            # §23.7: an analyst VETO makes the leg ineligible (every slip; also
            # in SAFETY_ONLY mode, where no derive runs).
            an = leg.get("analyst") if isinstance(leg.get("analyst"), dict) else {}
            if (an.get("action") or "KEEP") == "VETO" or f"{eid}|{leg.get('type_key')}" in vetoed:
                reasons.append(f"ANALYST_VETO({kind})")
            ev = events.get(eid)
            if ev is None:
                reasons.append("UNKNOWN_EVENT")
                rows.append({"slip": kind, "index": i, "eventId": eid,
                             "type_key": leg.get("type_key"), "odds": _f(leg.get("odds")),
                             "reasons": reasons})
                continue
            if _corner_row_of(str(leg.get("type_key") or ""), P) is not None:
                # Corner legs anywhere (CORNERS_OVER or any other slip): the
                # corner structural (odds verbatim, no odds floor, Shin fair,
                # gates, game-state flag) plus the slip's market set.
                #
                # [2026-10-22 WP-2] The §20 SLIP POLICY in checks20 is scoped to
                # the §20 slip, which is the guard checks18.py:104 already had:
                # passing `kind` makes `corners.slip.require_tier` apply only to a
                # CORNERS leg. Before this, a `CORNERS`-slip rule judged every
                # corner leg of every kind — the comment above said so out loud —
                # and on 2026-10-22 deleted CORNERS_OVER and XG_BACKED legs for a
                # tier preference. `CORNERS_OVER` eligibility is corner-market
                # membership only (slips7.py:397-398, directive_slips.py:504-505).
                reasons.extend(c20.leg_structural(leg, ev, P, prof, now, slip_kind=kind))
                _kind_market(kind, leg, ev, P, reasons)
                rows.append({"slip": kind, "index": i, "eventId": eid,
                             "type_key": leg.get("type_key"), "odds": _f(leg.get("odds")),
                             "reasons": reasons})
                continue
            row = leg_row(leg, P, prof)
            o = _f(leg.get("odds"))
            if row is None:
                reasons.append(f"LABEL_UNKNOWN({leg.get('type_key')})")
            else:
                mid = row.get("market_id") or leg.get("market_id")
                if not mt.is_allowed_id(mid, P):
                    reasons.append(f"NOT_ALLOWED_MARKET({kind}: {leg.get('type_key')})")
                pr = mt.price_row(row, market_index(ev), ladder_of(ev), prof["devig"], P) \
                    if row.get("price") else None
                feed = pr[0] if pr else None
                if feed is None:
                    reasons.append("LABEL_MISSING")
                elif o is not None and o != feed:
                    reasons.append(f"ODDS_NOT_VERBATIM(leg {o} vs sidecar {feed})")
                o = feed if feed is not None else o
                reasons.extend(_pick_floor(leg, mid, o, P))
                try:
                    ko = parse_iso(ev.get("kickoff_utc")).timestamp()
                except (TypeError, ValueError, AttributeError):
                    ko = None
                if ko is None or ko <= now.timestamp() + P["kickoff"]["analysis_min_minutes"] * 60:
                    reasons.append("KICKOFF_TOO_CLOSE")
                reasons.extend(_leg_gates(leg, ev, P, prof, feed))
                _kind_market(kind, leg, ev, P, reasons)
            rows.append({"slip": kind, "index": i, "eventId": eid,
                         "type_key": leg.get("type_key"), "odds": o, "reasons": reasons})
    fails.extend(_meta_structural(slate, raw, rows, P, tuple(k for k in kinds if k in raw)))
    return rows, fails


def _vetoed_keys(slate) -> set:
    """"<eventId>|<type_key>" keys whose stated analyst verdict is VETO (top-level
    `analyst.verdicts` or `method.analyst.verdicts`; input data, §23.7)."""
    out = set()
    meth = slate.get("method") if isinstance(slate.get("method"), dict) else {}
    for container in (slate.get("analyst"), meth.get("analyst")):
        vs = container.get("verdicts") if isinstance(container, dict) else None
        if isinstance(vs, dict):
            for k, v in vs.items():
                if isinstance(v, dict) and v.get("action") == "VETO":
                    out.add(str(k))
    return out


def _pick_floor(leg, market_id, o, P):
    """A2 pick-time floor on the analysed (book_as, else leg) odds, strict >."""
    floors = ((P.get("allowed_markets") or {}).get("pick_odds_floor_exclusive") or {})
    if market_id not in floors:
        return []
    ba = leg.get("book_as") if isinstance(leg.get("book_as"), dict) else {}
    ob = _f(ba.get("odds"))
    ob = ob if ob is not None else o
    if ob is None:
        return []
    try:
        fl = float(floors[market_id])
    except (TypeError, ValueError):
        return []
    if ob <= fl:
        return [f"PICK_FLOOR({market_id}: analysed odds {ob} <= {fl})"]
    return []


def _leg_gates(leg, ev, P, prof, feed):
    """Shin fair recompute + §7.1 value gates + tier consistency from stated fields."""
    out = []
    tk = str(leg.get("type_key") or "")
    row = _corner_row_of(tk, P) if tk[:7] in ("Corners", "Home Te", "Away Te") else None
    mk = market_index(ev)
    fair_v = None
    if row is not None:
        m = mk.get((row["name"], row["spec"])) or {}
        a, b = m.get(row["sel"]), m.get(row["partner"])
        if a and b:
            fair_v = shin_two_way(a, b, P["devig"]["z_tol"], P["devig"]["max_iter"]) \
                if prof["devig"] == "shin" else fair_two_way(a, b)
    else:
        lr = leg_row(leg, P, prof)
        if lr is not None and lr.get("price"):
            pr = mt.price_row(lr, mk, ladder_of(ev), prof["devig"], P)
            fair_v = pr[1] if pr else None
    fair_s, pv, g = num(leg.get("fair")), num(leg.get("p_vote")), num(leg.get("g"))
    if fair_s is None or fair_v is None or abs(fair_s - fair_v) > TOL:
        out.append(f"FAIR_MISMATCH(slate {fair_s} vs recomputed {prof['devig']} {fair_v})")
    if g is None or pv is None or fair_s is None or abs(g - (pv - fair_s)) > TOL:
        out.append(f"EDGE_VOTE_ARITH(g {g} vs p_vote - fair)")
    G_ = P["gates"]
    if g is None or g < G_["edge_min"]:
        out.append(f"EDGE_GATE(g {g} < {G_['edge_min']})")
    if g is None or abs(g) > G_["veto_abs_gap"]:
        out.append(f"VETO_GATE(|g| {g} > {G_['veto_abs_gap']})")
    if pv is None or pv < G_["p_min"]:
        out.append(f"P_GATE(p_vote {pv} < {G_['p_min']})")
    gg = leg.get("green_groups")
    og = leg.get("opposing_groups")
    ag = leg.get("applicable_groups")
    if isinstance(gg, list) and isinstance(ag, list):
        vg, va = len(gg), len(ag)
        vo = len(og) if isinstance(og, list) else 0
        # §16.3 / §23.10 D2 (live SUPPORTED: >= supported_min_green green, 0 opposing).
        strong, supp = mt.flag_tiers(vg, vo, va, P, True)
        tier = leg.get("tier")
        if tier == "STRONG" and not strong:
            out.append(f"TIER_GROUPS(STRONG with {vg} of {va} groups green, {vo} opposing)")
        elif tier == "SUPPORTED" and not supp:
            out.append(f"TIER_GROUPS(SUPPORTED with {vg} of {va} groups green, {vo} opposing)")
        elif tier not in ("STRONG", "SUPPORTED"):
            out.append(f"TIER_UNKNOWN({tier})")
    return out


def _kind_market(kind, leg, ev, P, reasons):
    """Market set per slip + kickoff windows + Elite gates (§7.5 table)."""
    S7 = P.get("slips") or {}
    AM = P.get("allowed_markets") or {}
    tk = str(leg.get("type_key") or "")
    mid = leg.get("market_id")
    if mid is None:
        row = _corner_row_of(tk, P) or leg_row(leg, P, None)
        mid = (row or {}).get("market_id")
    if kind == "BTTS_GG":
        if mid != "btts_yes":
            reasons.append(f"WRONG_MARKET_FOR_SLIP({kind}: {tk})")
        if ((S7.get("btts_gg") or {}).get("exclude_cup", False)) and mt.is_cup_fixture(ev.get("league"), P):
            reasons.append(f"CUP_FIXTURE({kind})")
    elif kind == "GOALS_ONLY":
        if mid not in (AM.get("goal_ids") or []):
            reasons.append(f"WRONG_MARKET_FOR_SLIP({kind}: {tk})")
        if ((S7.get("goals") or {}).get("exclude_cup", False)) and mt.is_cup_fixture(ev.get("league"), P):
            reasons.append(f"CUP_FIXTURE({kind})")
    elif kind == "CORNERS_OVER":
        pfx = AM.get("corner_prefixes") or []
        if not any((mid or "").startswith(p) for p in pfx):
            reasons.append(f"WRONG_MARKET_FOR_SLIP({kind}: {tk})")
    elif kind in ("MORNING_KO", "EVENING_KO"):
        hm = s7.kickoff_hm(ev)
        if kind == "MORNING_KO":
            M = S7.get("morning") or {}
            ok = hm is not None and s7._hm(M.get("start_utc", "10:00")) <= hm < s7._hm(M.get("end_utc", "14:00"))
        else:
            E = S7.get("evening") or {}
            ok = hm is not None and hm >= s7._hm(E.get("start_utc", "14:00"))
        if not ok:
            reasons.append(f"WRONG_KICKOFF_WINDOW({kind}: {ev.get('kickoff_utc')})")
    elif kind == "ELITE_BANKERS":
        E = S7.get("elite") or {}
        pv, g = num(leg.get("p_vote")), num(leg.get("g"))
        try:
            p_min = float(E.get("p_vote_min", 0.70))
        except (TypeError, ValueError):
            p_min = 0.70
        try:
            g_min = float(E.get("g_min", 0.05))
        except (TypeError, ValueError):
            g_min = 0.05
        gg = leg.get("green_groups")
        ag = leg.get("applicable_groups")
        og = leg.get("opposing_groups")
        if not (isinstance(gg, list) and isinstance(ag, list) and len(gg) == len(ag)
                and len(ag) >= int(E.get("min_applicable", 2)) and not (og or [])):
            reasons.append(f"ELITE_FLAGS({kind}: not all applicable groups green)")
        if pv is None or pv < p_min:
            reasons.append(f"ELITE_P({kind}: p_vote {pv} < {p_min})")
        if g is None or g < g_min:
            reasons.append(f"ELITE_EDGE({kind}: g {g} < {g_min})")
        if E.get("exclude_thin", True) and s7.is_thin(ev, P):
            reasons.append(f"THIN_FIXTURE({kind})")
        if E.get("exclude_cup", True) and mt.is_cup_fixture(ev.get("league"), P):
            reasons.append(f"CUP_FIXTURE({kind})")
        an = leg.get("analyst") if isinstance(leg.get("analyst"), dict) else {}
        if E.get("exclude_downgraded", True) and (an.get("action") or "KEEP") == "DOWNGRADE":
            reasons.append(f"ANALYST_DOWNGRADE({kind})")
    # TOP39: any eligible leg; ELITE leg markets are unrestricted beyond the gates.


def _meta_structural(slate, raw, rows, P, kinds):
    meta = slate.get("slips_meta")
    if not isinstance(meta, dict):
        return ["SLIPS_META_MISSING"]
    out = []
    by = {}
    for x in rows:
        by.setdefault(x["slip"], []).append(x)
    for k in kinds:
        m = meta.get(k)
        if not isinstance(m, dict):
            out.append(f"SLIPS_META_MISMATCH({k}: missing)")
            continue
        legs = raw.get(k) or []
        if m.get("max_legs") != s7.max_legs(P, k):
            out.append(f"SLIPS_META_MISMATCH({k}.max_legs: slate {m.get('max_legs')} vs {s7.max_legs(P, k)})")
        n = m.get("legs")
        n = len(n) if isinstance(n, list) else n
        if n != len(legs):
            out.append(f"SLIPS_META_MISMATCH({k}.legs: slate {m.get('legs')} vs {len(legs)})")
        os_ = [x["odds"] for x in by.get(k, [])]
        if os_ and all(v is not None for v in os_):
            t = 1.0
            for v in os_:
                t *= v
            if not _rel_ok(_f(m.get("total_odds")), t):
                out.append(f"SLIPS_META_MISMATCH({k}.total_odds: slate {m.get('total_odds')} vs {t})")
        elif not legs and m.get("total_odds") not in (None, 1, 1.0):
            out.append(f"SLIPS_META_MISMATCH({k}.total_odds: slate {m.get('total_odds')} for an empty slip)")
    return out


def method(slate, d, P):
    """Compare every seven slip with the verifier's derive.

    Returns ``(failures, notes, {(slip, index): [reasons]})``.

    [2026-10-22 owner audit] The comparison used to demand that the engine's slip
    and the verifier's slip hold the SAME legs in the SAME order, and its
    messages named the two sides backwards ("N verifier leg(s) missing from the
    engine slip" listed legs the ENGINE had). Both engines are one-leg-per-fixture
    by contract, so when they rank two eligible legs of one fixture differently
    the sets can never be equal — the card then showed 6 SLIPS_MISMATCH warnings
    and a red banner on a board where every leg was checkable and every fixture
    was covered. The comparison is now what the invariant actually is:

    * coverage  — the same FIXTURES must be in both slips (a real disagreement);
    * leg count — never above the slip's own maximum (a real failure);
    * the leg   — when the same fixture is in both, a different MARKET is a
                  labelled choice disagreement, not a missing leg;
    * order     — irrelevant for a slip. A permutation is a note, not a failure.
    """
    raw = slate.get("slips") if isinstance(slate.get("slips"), dict) else {}
    mine = d["slips"] or {}
    fails, notes, per = [], [], {}
    # [2026-10-21] A contract slip this verifier has no rule for (slip 12
    # `XG_BACKED`) cannot be compared: an empty `ours` would report every engine
    # leg as a SLIPS_MISMATCH, i.e. invent a disagreement. Label instead.
    unmodelled = set(d.get("unmodelled_slips") or ())
    # [2026-10-21 owner ruling #2] Kinds the contract marks display-only are
    # drawn on the board and never issue a code. Their leg parity is not a
    # correctness question — a slip that can never book cannot mis-ship money —
    # so comparing membership only manufactures the SLIPS_MISMATCH(XG_BACKED)
    # noise the owner asked us to stop printing.
    display_only = set(((P or {}).get("slips") or {}).get("display_only", {}).get("kinds") or ())
    for k in s7.kinds(P):
        if k in unmodelled or k in display_only:
            tag = (f"SLIP_DISPLAY_ONLY({k}: shown on the board, never booked — leg parity not required)"
                   if k in display_only
                   else f"SLIP_UNMODELLED({k}: verifier has no rule for this slip kind)")
            for i, _ in enumerate(raw.get(k) or []):
                per.setdefault((k, i), []).append(tag)
            continue
        engine = [x if isinstance(x, dict) else {"eventId": x} for x in raw.get(k) or []]
        theirs = [(x.get("eventId"), x.get("type_key")) for x in engine]
        ours = [(x["eventId"], x["type_key"]) for x in mine.get(k) or []]
        max_legs = s7.max_legs(P, k)
        if len(engine) > max_legs:
            fails.append(f"SLIP_OVER_CAP({k}: {len(engine)} legs, limit {max_legs})")
        if theirs == ours:
            # [§23.7] Same legs: each leg's own numbers must match the verifier's too
            # (a self-consistent p_vote/g edit keeps the joints but is still wrong).
            for i, (leg, x) in enumerate(zip(engine, mine.get(k) or [])):
                if not isinstance(leg, dict):
                    continue
                rs = [f"SLIP_LEG_MISMATCH({k}.{f}: slate {leg.get(f)} vs verifier {x.get(f)})"
                      for f in ("fair", "p_vote", "g", "p")
                      if f in leg and x.get(f) is not None and not _rel_ok(_f(leg.get(f)), x.get(f))]
                if "odds" in leg and _f(leg.get("odds")) != x.get("odds"):
                    rs.append(f"SLIP_LEG_MISMATCH({k}.odds: slate {leg.get('odds')} vs verifier {x.get('odds')})")
                for f in ("tier", "green_groups"):
                    if f in leg and (list(leg[f]) if isinstance(leg[f], list) else leg[f]) != x.get(f):
                        rs.append(f"SLIP_LEG_MISMATCH({k}.{f}: slate {leg.get(f)} vs verifier {x.get(f)})")
                if rs:
                    per.setdefault((k, i), []).extend(rs)
            m, mm = (slate.get("slips_meta") or {}).get(k) or {}, (d.get("slips_meta") or {}).get(k) or {}
            for f in ("fair_joint", "p_joint", "total_odds"):
                if f in m and not _rel_ok(_f(m.get(f)), mm.get(f)):
                    fails.append(f"SLIPS_META_MISMATCH({k}.{f}: slate {m.get(f)} vs verifier {mm.get(f)})")
            continue
        eng_fx = [e for e, _ in theirs]
        ver_fx = [e for e, _ in ours]
        engine_only = [e for e in eng_fx if e not in set(ver_fx)]
        verifier_only = [e for e in ver_fx if e not in set(eng_fx)]
        if engine_only or verifier_only:
            notes.append(
                f"SLIPS_FIXTURES_DIFFER({k}: engine only {engine_only[:5]}; "
                f"verifier only {verifier_only[:5]} — the two engines ranked different "
                f"matches; this is the same fact as METHOD_DISAGREEMENT, not a missing leg)")
        # Same fixture, different leg: the two engines ranked different eligible
        # markets of one match. Labelled on the leg, never a missing leg.
        ver_by = dict(ours)
        for i, (eid, tkey) in enumerate(theirs):
            v_tkey = ver_by.get(eid)
            if v_tkey is not None and v_tkey != tkey:
                per.setdefault((k, i), []).append(
                    f"SLIP_LEG_CHOICE({k}: engine {tkey}, verifier {v_tkey} — same match, different market)")
        if set(theirs) == set(ours):
            notes.append(f"SLIP_ORDER_INFO({k}: same legs, different order — order is not a slip invariant)")
    return fails, notes, per
