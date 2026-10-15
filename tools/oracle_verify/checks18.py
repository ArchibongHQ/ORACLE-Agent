"""§18 verifier checks: the eleven booking slips and the DC12 draw-risk screen.

Structural (slate + sidecar only; always run, also in safety-only mode): known slip kinds, one leg per
fixture, <= caps.max_picks legs, per-type cap with the §18.1 exemptions, odds verbatim, odds floor / window
per slip (the 1.01 floor only for OVER15 and GOALS_FAV), market set per slip, MORNING / EVENING kickoff
window, kickoff > analysis_min_minutes away, restricted markets, slips_meta arithmetic.
Method (NORMAL mode, against the verifier's own derive): every slip's ordered legs (SLIPS_MISMATCH;
RANDOM_DRAW_MISMATCH for RANDOM), slips_meta products, and every stated dc12_screen.

LEGACY (2026-10-15.1): the pre-§23 normative eleven-slip path. Neither live
profile reaches it (seven -> slips7/checks7; reference -> method.build_slips),
and the 2026-10-15.1 contract no longer carries the keys it reads (old `slips`
block, `dc12`, gates odds window, `caps.max_same_market_per_slip`); nothing here
runs at import time.
"""

from __future__ import annotations

from . import method as mt
from . import checks20 as c20
from . import slips18 as s18
from . import slips20 as s20
from .checks import _f, row_for_label
from .data import ladder_of, market_index, parse_iso

_EXT = None


def _ext_rows():
    global _EXT
    if _EXT is None:
        _EXT = {r["type_key"] if "type_key" in r else r["cat"] + " " + r["side"]: r for r in mt.extension_rows()}
    return _EXT


def leg_row(leg, P, prof):
    """Universe row of a slip leg from its cat/side (or its type_key)."""
    cat, side = leg.get("cat"), leg.get("side")
    if cat is None or side is None:
        tk = str(leg.get("type_key") or "")
        if tk.startswith("Asian Handicap "):
            cat, side = "Asian Handicap", tk[len("Asian Handicap "):]
        else:
            for (c_, s_), row in _all_labels().items():
                if f"{c_} {s_}" == tk:
                    cat, side = c_, s_
                    break
    if cat is None:
        return None
    row = row_for_label(cat, side, P, prof)
    if row is None:
        row = _ext_rows().get(f"{cat} {side}")
    return row


def _all_labels():
    from .checks import _label_rows
    d = dict(_label_rows())
    for r in mt.extension_rows():
        d.setdefault((r["cat"], r["side"]), r)
    return d


def _rel_ok(a, b):
    """Relative agreement (products span 1e-15 .. 1e8)."""
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= 1e-9 * abs(b)


def structural(slate, events, P, prof, now):
    """-> (leg verdict rows [{slip, index, eventId, type_key, reasons}], slate-level failures [str])."""
    lim = P["caps"]["max_picks"]
    cmax = P["caps"]["max_same_market_per_slip"]
    kinds = s18.kinds(P)
    raw = slate.get("slips") if isinstance(slate.get("slips"), dict) else {}
    fails = []
    from .checks import _version_of
    # §20 / §11.4: a slate stamped before 2026-10-12.3 has no CORNERS slip (safety-only run, not a failure).
    old = str(_version_of(slate) or "") < c20.FIRST_VERSION
    for k in kinds:
        if k not in raw and not (k == s20.KIND and old):
            fails.append(f"SLIP_KIND_MISSING({k})")
    for k in raw:
        if k not in kinds:
            fails.append(f"SLIP_KIND_UNEXPECTED({k})")
    rows = []
    for kind, legs in raw.items():
        seen, counts = set(), {}
        for i, leg in enumerate(legs or []):
            leg = leg if isinstance(leg, dict) else {"eventId": leg}
            eid = leg.get("eventId")
            reasons = []
            if eid in seen:
                reasons.append(f"SLIP_DUPLICATE_FIXTURE({kind})")
            seen.add(eid)
            if i >= lim:
                reasons.append(f"SLIP_OVER_LIMIT({kind} > {lim})")
            ev = events.get(eid)
            row = leg_row(leg, P, prof)
            o = _f(leg.get("odds"))
            if ev is None:
                reasons.append("UNKNOWN_EVENT")
            elif kind == s20.KIND:  # §20: corner Over rows outside the §4.8 universe; no per-type cap
                reasons.extend(c20.leg_structural(leg, ev, P, prof, now))
                o = _f(leg.get("odds"))
            elif row is None:
                reasons.append(f"LABEL_UNKNOWN({leg.get('type_key')})")
            else:
                if row.get("restricted") or mt.is_restricted_wp1(row["cat"], row["side"], P):
                    reasons.append("RESTRICTED_MARKET")
                pr = mt.price_row(row, market_index(ev), ladder_of(ev), prof["devig"], P)
                feed = pr[0] if pr else None
                if feed is None:
                    reasons.append("LABEL_MISSING")
                elif o is not None and o != feed:
                    reasons.append(f"ODDS_NOT_VERBATIM(leg {o} vs sidecar {feed})")
                o = feed if feed is not None else o
                try:
                    ko = parse_iso(ev.get("kickoff_utc")).timestamp()
                except (TypeError, ValueError, AttributeError):
                    ko = None
                if ko is None or ko <= now.timestamp() + P["kickoff"]["analysis_min_minutes"] * 60:
                    reasons.append("KICKOFF_TOO_CLOSE")
                reasons.extend(_kind_rules(kind, row, ev, o, P))
                if prof["type_caps"] and kind in kinds:
                    c = {"cat": row["cat"], "side": row["side"], "market_id": row["id"],
                         "book_as": {"market_name": (leg.get("book_as") or {}).get("market_name") if isinstance(leg.get("book_as"), dict) else None}}
                    if not s18.cap_exempt(kind, c, P):
                        ct = "Asian Handicap" if row["cat"] == "Asian Handicap" else f"{row['price']['name']}|{row['price']['spec']}"
                        counts[ct] = counts.get(ct, 0) + 1
                        if counts[ct] > cmax:
                            reasons.append(f"SLIP_TYPE_CAP({kind}: {ct} > {cmax})")
            rows.append({"slip": kind, "index": i, "eventId": eid, "type_key": leg.get("type_key"), "odds": o,
                         "reasons": reasons})
    fails.extend(_meta_structural(slate, raw, rows, P, tuple(k for k in kinds if k in raw or not (k == s20.KIND and old))))
    return rows, fails


def _kind_rules(kind, row, ev, o, P):
    G_ = P["gates"]
    S = P["slips"]
    out = []
    if o is None:
        return out
    lo = S["low_odds_floor"] if kind in s18.LOW_FLOOR_KINDS else G_["odds_min"]
    if o < lo:
        out.append(f"ODDS_FLOOR_MISUSE({kind}: odds {o} < {lo}; the {S['low_odds_floor']} floor is for OVER15/GOALS_FAV only)")
    if o > G_["odds_max"]:
        out.append(f"ODDS_WINDOW({kind}: odds {o} > {G_['odds_max']})")
    mid, cat, side = row["id"], row["cat"], row["side"]
    bad_market = False
    if kind == "ELITE" and o > S["elite"]["odds_max"]:
        out.append(f"ODDS_WINDOW(ELITE: odds {o} > {S['elite']['odds_max']})")
    elif kind == "LONGSHOTS" and o < S["longshots"]["odds_min"]:
        out.append(f"ODDS_WINDOW(LONGSHOTS: odds {o} < {S['longshots']['odds_min']})")
    elif kind == "GOALS_FAV" and o >= S["goals_fav"]["odds_max_exclusive"]:
        out.append(f"ODDS_WINDOW(GOALS_FAV: odds {o} >= {S['goals_fav']['odds_max_exclusive']})")
    elif kind == "DC12" and o <= P["dc12"]["odds_min_exclusive"]:
        out.append(f"ODDS_WINDOW(DC12: odds {o} <= {P['dc12']['odds_min_exclusive']})")
    if kind == "GOALS_RICH":
        c = {"cat": cat, "side": side}
        bad_market = ((mid not in s18.LOW_GOALRICH_OVER_IDS and not s18.is_goal_over(c))
                      or (cat == "Over/Under" and mid not in s18.LOW_GOALRICH_OVER_IDS
                          and s18._line(side) not in [float(x) for x in S["goals_rich"]["over_lines"]]))
    elif kind == "OVER15":
        bad_market = mid not in s18.OVER15_IDS and mid not in s18.LOW_GOALRICH_OVER_IDS
    elif kind == "AH":
        bad_market = cat != "Asian Handicap"
    elif kind == "INSURANCE":
        bad_market = mid not in s18.INSURANCE_IDS
    elif kind == "GOALS_FAV":
        bad_market = mid not in ("ou_o15", "ou_o05", "tth_o05", "tta_o05")
    elif kind == "DC12":
        bad_market = mid != "dc_12"
    elif kind == "BHU15_NO":
        # §18.6: the slip holds only Both Halves Under 1.5 / No legs.
        bad_market = mid != "bhu15_no"
    if bad_market:
        out.append(f"WRONG_MARKET_FOR_SLIP({kind}: {cat} {side})")
    if kind in ("MORNING", "EVENING"):
        hm = s18.kickoff_hm(ev)
        if kind == "MORNING":
            ok = hm is not None and s18._hm(S["morning"]["start_utc"]) <= hm < s18._hm(S["morning"]["end_utc"])
        else:
            ok = hm is not None and hm >= s18._hm(S["evening"]["start_utc"])
        if not ok:
            out.append(f"WRONG_KICKOFF_WINDOW({kind}: {ev.get('kickoff_utc')})")
    return out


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
        if k == s20.KIND:
            out.extend(c20.meta_structural(m, len(legs)))
        if m.get("max_legs") != P["caps"]["max_picks"]:
            out.append(f"SLIPS_META_MISMATCH({k}.max_legs: slate {m.get('max_legs')} vs {P['caps']['max_picks']})")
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


def method(slate, d, P, rows):
    """Compare every slip with the verifier's derive; returns (failures, {(slip, index): [reasons]})."""
    raw = slate.get("slips") if isinstance(slate.get("slips"), dict) else {}
    mine = d["slips"] or {}
    fails, per = [], {}
    for k in s18.kinds(P):
        theirs = [((x if isinstance(x, dict) else {"eventId": x}).get("eventId"),
                   (x if isinstance(x, dict) else {}).get("type_key")) for x in raw.get(k) or []]
        ours = [(x["eventId"], x["type_key"]) for x in mine.get(k) or []]
        lab = "RANDOM_DRAW_MISMATCH" if k == "RANDOM" else "SLIPS_MISMATCH"
        if k == s20.KIND:
            for i, rs in c20.method(slate, d).items():
                per.setdefault((k, i), []).extend(rs)
        if theirs == ours:
            m, mm = (slate.get("slips_meta") or {}).get(k) or {}, (d.get("slips_meta") or {}).get(k) or {}
            for f in ("fair_joint", "p_joint", "total_odds"):
                if f in m and not _rel_ok(_f(m.get(f)), mm.get(f)):
                    fails.append(f"SLIPS_META_MISMATCH({k}.{f}: slate {m.get(f)} vs verifier {mm.get(f)})")
            continue
        so = set(ours)
        for i, t in enumerate(theirs):
            if t not in so:
                per.setdefault((k, i), []).append(f"{lab}({k}: leg {t[0]} {t[1]} not in the verifier's slip)")
        extra = [t for t in ours if t not in set(theirs)]
        if extra:
            fails.append(f"{lab}({k}: {len(extra)} verifier leg(s) missing from the engine slip: "
                         f"{[f'{a} {b}' for a, b in extra[:5]]})")
        if not extra and all(t in so for t in theirs) and theirs != ours:
            fails.append(f"{lab}({k}: same legs, different order)")
    return fails, per


def dc12_screen_diff(stated, mine) -> list:
    if not isinstance(stated, dict):
        return ["DC12_SCREEN_MISSING"]
    out = []
    sc = stated.get("checks") or {}
    for k, v in mine["checks"].items():
        if sc.get(k) != v:
            out.append(f"DC12_SCREEN_MISMATCH({k}: slate {sc.get(k)} vs {v})")
    if bool(stated.get("passed")) != mine["passed"]:
        out.append(f"DC12_SCREEN_MISMATCH(passed: slate {stated.get('passed')} vs {mine['passed']})")
    return out


def dc12_screens(slate, d):
    """Every stated dc12_screen (record picks, record candidates, DC12 slip legs) vs the verifier's."""
    fx = {r["eventId"]: r for r in d["fixtures"]}
    fails = []
    items = []
    for r in slate.get("records") or []:
        if not isinstance(r, dict):
            continue
        for c in ([r["pick"]] if isinstance(r.get("pick"), dict) else []) + list(r.get("candidates") or []):
            if c.get("cat") == "Double Chance" and c.get("side") == "Home or Away" and "dc12_screen" in c:
                items.append((r.get("eventId"), c["dc12_screen"]))
    for leg in (slate.get("slips") or {}).get("DC12") or []:
        if isinstance(leg, dict) and "dc12_screen" in leg:
            items.append((leg.get("eventId"), leg["dc12_screen"]))
    for eid, st in items:
        mine = (fx.get(eid) or {}).get("dc12")
        if mine is None:
            fails.append(f"DC12_SCREEN_MISMATCH({eid}: verifier has no DC12 screen for this fixture)")
            continue
        for x in dc12_screen_diff(st, mine):
            fails.append(f"{x[:-1]}; {eid})")
    return sorted(set(fails))
