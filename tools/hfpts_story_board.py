"""HTML 2 board data (owner 2026-11-29): every fixture the run analysed, its story-market selection, a plain-English
rationale and the numbers behind it, ranked by DATA CONVICTION (story strength percentile, then data quality, then
model chance), the Top 40 first, then one section per story family, then the fixtures with no selection and why.

`build(...)` returns the JSON the renderer (tools/render_story_board.py) turns into the second Telegram document.
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict

from tools import hfpts_story_market as SM

log = logging.getLogger(__name__)
RANK_RULE = "data conviction"
BAND_ORDER = {"Strong": 0, "Medium": 1, "Lean": 2}


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _selection_text(leg):
    b = leg.get("book_as") or {}
    name = str(b.get("market_name") or "").strip()
    sel = str(b.get("selection_desc") or "").strip()
    spec = str(b.get("specifier") or "").replace("total=", "").replace("hcp=", "").strip()
    return {"market": name, "selection": str(leg.get("selection") or "").strip() or f"{sel} {spec}".strip(),
            "outcome": sel, "specifier": spec}


def _entry(event, leg, alts, slips_of):
    pm, pf = _f(leg.get("p_stats")), _f(leg.get("p_fair"))
    od = _f(leg.get("odds"))
    p_raw = round(1 / od, 4) if od and od > 0 else None     # the bettor's break-even: 1 / odds, margin included
    pw, pp = _f(leg.get("p_stats_win")), _f(leg.get("p_stats_push")) or 0.0
    # expected return per 1 staked; a refund market (DNB, level handicap) returns the stake on a push, so its win
    # chance is the unconditional one: odds * P(win) + P(push) - 1 (the same figure the engine stores as `ev`)
    ev_pct = (None if pm is None or not od else
              round(100 * (od * pw + pp - 1), 1) if pw is not None else round(100 * (pm * od - 1), 1))
    pct = _f(leg.get("story_strength"))
    band = SM.strength_band(pct)
    s = _selection_text(leg)
    runner = None
    for a in alts:
        if a is not leg and a.get("story_name") != leg.get("story_name"):
            runner = {"selection": str(a.get("selection") or ""), "odds": _f(a.get("odds")),
                      "story": a.get("story_label"), "market": (a.get("book_as") or {}).get("market_name")}
            break
    return {
        "eventId": str(event.get("eventId")), "home": event.get("home"), "away": event.get("away"),
        "league": event.get("league"), "kickoff_utc": event.get("kickoff_utc"),
        "market": s["market"], "selection": s["selection"], "odds": _f(leg.get("odds")), "key": leg.get("key"),
        "family": leg.get("story"), "family_label": SM.FAMILY_LABEL.get(leg.get("story"), leg.get("story")),
        "story": leg.get("story_name"), "story_label": leg.get("story_label"),
        "strength_pct": pct, "strength_raw": _f(leg.get("story_strength_raw")), "band": band,
        "p_win": pw, "p_refund": pp or None, "p_model": pm, "p_price": pf, "p_raw": p_raw, "ev_pct": ev_pct, "gap_pts": None if pm is None or pf is None else round(100 * (pm - pf), 1),
        "data_tier": int(leg.get("data_tier") or 0), "played_min": leg.get("played_min"),
        "rationale": leg.get("rationale"), "key_data": leg.get("key_data") or {}, "caveats": leg.get("caveats") or [],
        "runner_up": runner, "slips": sorted(slips_of.get((str(event.get("eventId")), leg.get("key")), [])),
        # owner 2026-11-29/30: an Under / BTTS-No that moved to the handicap says so; one that stayed says why
        "pivot_from": leg.get("pivot_from"), "pivot_note": leg.get("pivot_note"),
    }


def _rank_key(e):
    return (e["data_tier"], -(e["strength_pct"] if e["strength_pct"] is not None else -1.0),
            -(e["p_model"] or 0.0), e["eventId"])


def reason_group(status, reason):
    r = str(reason or "").lower()
    if status == "BETTING_CLOSED":
        return "Already kicked off"
    if r.startswith("a story was found but no slip took it"):
        return "A story was found, no slip took it"
    if r.startswith("no priced markets"):
        return "Markets not scraped (no odds reached the engine)"
    if r.startswith("story") or "no marketable story" in r or r.startswith("no in-band") or "no priced line" in r:
        return "No marketable story in the combined data"
    if "insufficient stats" in r or "no stats" in r:
        return "Too little data"
    if "entity mismatch" in r or "e12" in r:
        return "Wrong-team data (entity mismatch)"
    return "Other"


TOP_PLANNED = {"STATS_BEST": 40}     # slip kind -> planned leg count, for the reconciliation check


def reconcile(analysed, selected, no_bet, story_mix=None, slip_legs=None, planned=None, nonsenior=0):
    """Count checks every board and page must pass; returns the list of mismatch sentences (empty = consistent).
    analysed = selected + nonsenior + no_bet; the story-mix counts add up to selected; no slip has more legs than planned.
    Never raises and never blocks an export (owner decision pending): the caller shows and logs the sentences."""
    bad = []
    if analysed != selected + nonsenior + no_bet:
        extra = f" + non-senior {nonsenior}" if nonsenior else ""
        bad.append(f"analysed {analysed} is not selected {selected}{extra} + no bet {no_bet}")
    if story_mix is not None and sum(story_mix.values()) != selected:
        bad.append(f"story mix adds up to {sum(story_mix.values())}, selected is {selected}")
    for kind, n in (slip_legs or {}).items():
        cap = (planned or {}).get(kind)
        if cap is not None and n > cap:
            bad.append(f"slip {kind} has {n} legs, planned {cap}")
    return bad


def build(date, now_iso, events, analyses, status, slips, method_version, live=None, analyst_status="off"):
    """events: engine events; analyses: eventId -> analyse result (with story_legs / chosen / best_leg);
    status: eventId -> (code, bet_status, detail); slips: kind -> [slip legs]."""
    slips_of = defaultdict(list)
    for kind, legs in (slips or {}).items():
        for l in legs or []:
            k = ((l.get("sfpt") or {}).get("key")) or l.get("key")
            slips_of[(str(l.get("eventId")), k)].append(kind)
    ev_by = {str(e.get("eventId")): e for e in events}
    selected, none, nonsenior = [], [], []
    index = {}
    class_of, review = {}, []          # owner 2026-12-01: every fixture's class; the unplaceable ones listed for review
    for eid, e in ev_by.items():
        fc, why = SM.classify_fixture(e)
        class_of[eid] = fc
        if why:
            review.append({"eventId": eid, "home": e.get("home"), "away": e.get("away"), "league": e.get("league"),
                           "kickoff_utc": e.get("kickoff_utc"), "provisional_class": fc, "reason": why})
    for eid, e in ev_by.items():
        an = analyses.get(eid) or {}
        leg = an.get("chosen")
        if leg and leg.get("rationale"):
            ent = dict(_entry(e, leg, an.get("story_legs") or [], slips_of), fixture_class=class_of[eid])
            # owner 2026-11-30: women's / youth / reserve picks get their own section, off the senior ranking
            # (an["non_senior"]: the engine set it from the fixture's class, development or women_senior)
            index[(eid, leg.get("key"))] = ent
            if not ent["slips"]:       # owner 2026-12-01: a pick no slip took is a NO BET (the picks page's rule), not a selection
                code, _bs, detail = (status.get(eid) or ("", None, ""))
                reason = "a story was found but no slip took it (priced markets existed, none passed the slip rules)"
                none.append({"eventId": eid, "home": e.get("home"), "away": e.get("away"), "league": e.get("league"),
                             "kickoff_utc": e.get("kickoff_utc"), "status": code or "NO_BET",
                             "group": reason_group(code, reason), "reason": reason[:160], "fixture_class": class_of[eid]})
            else:
                (nonsenior if an.get("non_senior") else selected).append(ent)
            for a in an.get("story_legs") or []:
                if (eid, a.get("key")) not in index:
                    index[(eid, a.get("key"))] = dict(_entry(e, a, an.get("story_legs") or [], slips_of),
                                                      fixture_class=class_of[eid])
        else:
            code, _bs, detail = (status.get(eid) or ("", None, ""))
            reason = (an.get("no_bet_reason") or detail or code or "")
            none.append({"eventId": eid, "home": e.get("home"), "away": e.get("away"), "league": e.get("league"),
                         "kickoff_utc": e.get("kickoff_utc"), "status": code or "NO_BET",
                         "group": reason_group(code, reason), "reason": str(reason)[:160],
                         "fixture_class": class_of[eid]})
    selected.sort(key=_rank_key)
    for i, ent in enumerate(selected, 1):
        ent["rank_overall"] = i
    nonsenior.sort(key=_rank_key)
    for i, ent in enumerate(nonsenior, 1):
        ent["rank_nonsenior"] = i
    fam = defaultdict(list)
    for ent in selected:
        fam[ent["family"]].append(ent)
    for lst in fam.values():
        for i, ent in enumerate(lst, 1):
            ent["rank_family"] = i
    top = []
    for l in (slips or {}).get("STATS_BEST") or []:
        k = ((l.get("sfpt") or {}).get("key")) or l.get("key")
        ent = index.get((str(l.get("eventId")), k))
        if ent:
            top.append(dict(ent, top_rank=len(top) + 1))
    families = [{"family": f, "label": SM.FAMILY_LABEL.get(f, f), "count": len(fam[f]), "fixtures": fam[f]}
                for f in SM.FAMILY_ORDER if fam.get(f)]
    # owner 2026-11-30: every Under / BTTS-No the pivot could not move, whether or not it is the fixture's main pick,
    # listed with the honest reason and the slips it is on (per-story slips also draw from non-chosen story legs)
    kept = []
    for (eid, _k), ent in index.items():
        if ent.get("pivot_note"):
            kept.append({k: ent.get(k) for k in ("eventId", "home", "away", "league", "kickoff_utc", "market",
                                                 "selection", "odds", "story_label", "pivot_note", "slips")})
    kept.sort(key=lambda n: (not n["slips"], str(n["kickoff_utc"]), n["eventId"]))
    groups = Counter(n["group"] for n in none)
    by_class = defaultdict(Counter)
    for n in none:
        by_class[n["fixture_class"]][n["group"]] += 1
    warnings = reconcile(len(ev_by), len(selected), len(none), {f["label"]: f["count"] for f in families},
                         {"STATS_BEST": len(top)}, TOP_PLANNED, nonsenior=len(nonsenior))
    for w in warnings:
        log.warning("story board %s count mismatch: %s", date, w)
    return {
        "count_warnings": warnings,
        # the second engine (the analyst) did not check this board unless engineMeta.analystStatus is 'on'
        "unverified": analyst_status != "on", "analyst_status": analyst_status,
        "schema": "story-board-1", "date": date, "generated_at": now_iso, "method_version": method_version,
        "rank_rule": RANK_RULE,
        "rank_text": ("Ranked by data conviction: how strongly the combined data tells the story (against the same story "
                      "on the rest of the slate), then data quality (full match rows first), then our model chance."),
        "counts": {"fixtures": len(ev_by), "selected": len(selected), "no_selection": len(none),
                   "top": len(top), "by_family": {f["label"]: f["count"] for f in families},
                   "no_selection_by_group": dict(groups), "pivot_kept": len(kept), "nonsenior": len(nonsenior),
                   "counts_by_class": dict(Counter(class_of.values())),
                   "no_selection_by_class": {k: dict(v) for k, v in by_class.items()},
                   "review_queue": len(review)},
        "top": top, "families": families, "nonsenior": nonsenior, "pivot_kept": kept, "no_selection": sorted(none, key=lambda n: (n["group"], str(n["kickoff_utc"]))),
        "review_queue": review,
    }
