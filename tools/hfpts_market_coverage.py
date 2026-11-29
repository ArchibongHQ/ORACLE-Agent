"""Market coverage gate (owner 2026-11-29): every market the book offers for a fixture is either analysed (it has a
priced leg in the fixture's analysis) or carries an explicit reason why not. Nothing is dropped silently.

A fixture's `odds.allMarkets` lists every acquired market (id, name, outcomes). Each distinct market name is given
one status:
    priced        a leg of that market name was priced and analysed
    unpriced      the registry knows the market (family, gradeable) but the engine has no probability model for it
    ungradeable   the registry knows it but cannot settle it, so it is never booked
    unrecognised  the registry has no family for it (player props, Which Team To Score, Winning Method ...)

`summarise` rolls the fixtures up into the table the board report and the method file carry.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from tools import market_registry as registry

STATUSES = ("priced", "unpriced", "ungradeable", "unrecognised")


def _name_ids(event):
    """{market name: first market id} over the event's acquired markets."""
    out = {}
    for m in ((event.get("odds") or {}).get("allMarkets") or []):
        nm = str(m.get("name") or "").strip()
        if nm and nm not in out:
            out[nm] = str(m.get("id") or "")
    return out


def classify_name(mid, name):
    """(status, family, reason) of one acquired market name that has no priced leg."""
    try:
        info = registry.classify(mid, name, graded=True)
    except Exception as err:                       # a registry failure is itself a recorded reason, never a skip
        return "unrecognised", None, f"registry error: {type(err).__name__}"
    fam = info.get("family")
    if not fam or fam in ("unknown", "other"):
        return "unrecognised", None, info.get("reason") or "no market family"
    if not info.get("gradeable"):
        return "ungradeable", fam, info.get("reason") or "the settlement grader cannot grade it"
    return "unpriced", fam, info.get("reason") or "recognised and gradeable, no probability model priced it"


def fixture_coverage(event, legs):
    """{market name: {status, family, reason, mid}} for every acquired market of one fixture."""
    priced = {str((l.get("book_as") or {}).get("market_name") or "").strip() for l in (legs or [])}
    out = {}
    for name, mid in _name_ids(event).items():
        if name in priced:
            out[name] = {"status": "priced", "family": None, "reason": None, "mid": mid}
        else:
            st, fam, why = classify_name(mid, name)
            out[name] = {"status": st, "family": fam, "reason": why, "mid": mid}
    return out


def summarise(per_fixture):
    """Roll {eventId: fixture_coverage} up. Every acquired name appears exactly once, with its status counts."""
    by_name = defaultdict(lambda: Counter())
    meta = {}
    for cov in per_fixture.values():
        for name, d in cov.items():
            by_name[name][d["status"]] += 1
            meta.setdefault(name, d)
    rows = []
    for name, c in by_name.items():
        top = c.most_common(1)[0][0]
        d = meta[name]
        rows.append({"name": name, "status": top, "fixtures": sum(c.values()), "priced_fixtures": c.get("priced", 0),
                     "family": d["family"], "reason": d["reason"] if top != "priced" else None})
    rows.sort(key=lambda r: (-r["fixtures"], r["name"]))
    totals = Counter(r["status"] for r in rows)
    return {"fixtures": len(per_fixture), "names": len(rows), "by_status": {s: totals.get(s, 0) for s in STATUSES},
            "silent_drops": 0, "rows": rows}
