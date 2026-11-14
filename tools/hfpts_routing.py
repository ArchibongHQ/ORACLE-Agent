"""ORACLE v6 best-price routing (spec section B, owner decision 28a).

A routing CLASS is one result event (e.g. "home team scores at least once") that SportyBet sells under
several markets at different prices: Home Over 0.5, Away Team Clean Sheet No and Goal Bounds - Home 1-3+
all win on exactly the same scores. The class keeps ONE leg per fixture: its chance comes from the class
members that have a de-viggable market (mean of their p_mkt, calibrated with the representative's family
map) and it books the best-priced member.

A class is used only when it is in ENABLED. Test T-B1 (tools/test_hfpts_routing.py) grades every member
against the representative for every full-time score 0..6 x 0..6 and every half-time split through
`tools.settlement.book_as_grade._grade`; a class that fails must be removed from ENABLED.
"""
from tools import hfpts_pool_v6 as pool
from tools.hfpts_families import family_of_mid
from tools.settlement import book_as_grade, grading


def _classes():
    c = {
        "home_ge1": ("19|O|0.5", ("32|No", "450002|1-3+")),
        "home_eq0": ("19|U|0.5", ("32|Yes",)),
        "away_ge1": ("20|O|0.5", ("31|No", "450003|1-3+")),
        "away_eq0": ("20|U|0.5", ("31|Yes",)),
        "total_ge1": ("18|O|0.5", ("450004|0", "450001|1-5+")),
        "home_ge2": ("19|O|1.5", ("450002|2-3+",)),
        "away_ge2": ("20|O|1.5", ("450003|2-3+",)),
        "ht_total_ge1": ("68|O|0.5", ("810002|0",)),
        # wave 2 (spec B: enabled only when T-B1 is green on real book_as)
        "home_win": ("1|1", ("16|home|-0.5",)),
        "away_win": ("1|2", ("16|away|-0.5",)),
        "home_or_draw": ("10|1X", ("16|home|0.5",)),
        "draw_or_away": ("10|X2", ("16|away|0.5",)),
    }
    for n in (2, 3, 4):
        c[f"total_ge{n}"] = (f"18|O|{n - 0.5:g}", (f"450001|{n}-5+",))
    for n in (1, 2, 3, 4):
        c[f"total_le{n}"] = (f"18|U|{n + 0.5:g}", (f"450001|0-{n}",) + (("450004|5+",) if n == 4 else ()))
    for n in (1, 2):
        c[f"home_le{n}"] = (f"19|U|{n + 0.5:g}", (f"450002|0-{n}",))
        c[f"away_le{n}"] = (f"20|U|{n + 0.5:g}", (f"450003|0-{n}",))
    return c


CLASSES = _classes()
WAVE2 = ("home_win", "away_win", "home_or_draw", "draw_or_away")
#: Classes in use. All are green under T-B1 (run 2026-11-12), wave 2 included.
ENABLED = frozenset(CLASSES)

#: The representative's engine family: theme membership follows the rep whichever market is booked.
REP_FAM = {"18": "Goals O/U", "19": "Team Goals", "20": "Team Goals", "68": "FH/SH Goals",
           "1": "1X2", "10": "Double Chance"}

_MN = {"18": "Over/Under", "19": "Home O/U", "20": "Away O/U", "68": "1st Half - Over/Under",
       "31": "Home Team Clean Sheet", "32": "Away Team Clean Sheet", "450001": "Goal Bounds",
       "450002": "Goal Bounds - Home", "450003": "Goal Bounds - Away", "450004": "Excluded Goals",
       "810002": "Excluded Goals - 1st Half", "1": "1X2", "10": "Double Chance", "16": "Handicap"}


def book_as_of_key(key):
    """The SportyBet book_as a class key is booked as (same text the engine copies from allMarkets)."""
    p = key.split("|")
    mid, mn = p[0], _MN[p[0]]
    if mid in ("18", "19", "20", "68"):
        return {"market_name": mn, "specifier": f"total={p[2]}",
                "selection_desc": f"{'Over' if p[1] == 'O' else 'Under'} {p[2]}"}
    if mid == "1":
        return {"market_name": mn, "specifier": "", "selection_desc": {"1": "Home", "X": "Draw", "2": "Away"}[p[1]]}
    if mid == "10":
        return {"market_name": mn, "specifier": "",
                "selection_desc": {"1X": "Home or Draw", "X2": "Draw or Away", "12": "Home or Away"}[p[1]]}
    if mid == "16":
        h = float(p[2])
        home_hcp = h if p[1] == "home" else -h
        return {"market_name": mn, "specifier": f"hcp={home_hcp:g}", "selection_desc": f"{p[1].title()} ({h:+g})"}
    return {"market_name": mn, "specifier": "", "selection_desc": p[1]}


CLASS_OF_KEY = {k: name for name, (rep, mem) in CLASSES.items() for k in (rep,) + mem}


def event_class(book_as_or_key):
    """Routing class of a selection key ('19|O|0.5') or a book_as dict; None when it is in no enabled class."""
    if isinstance(book_as_or_key, dict):
        ba = book_as_or_key
        key = next((k for k in CLASS_OF_KEY
                    if {f: book_as_of_key(k)[f] for f in ("market_name", "selection_desc")}
                    == {f: ba.get(f) for f in ("market_name", "selection_desc")}
                    and (book_as_of_key(k)["specifier"] or "") == (ba.get("specifier") or "")), None)
    else:
        key = book_as_or_key
    name = CLASS_OF_KEY.get(key)
    return name if name in ENABLED else None


def score_grid(max_goals=6):
    """Every full-time score 0..max x 0..max with every half-time split, as grading.MatchResult."""
    for h in range(max_goals + 1):
        for a in range(max_goals + 1):
            for h1 in range(h + 1):
                for a1 in range(a + 1):
                    yield grading.MatchResult(home_goals=h, away_goals=a, home_goals_ht=h1, away_goals_ht=a1,
                                              corners=(5, 4))


def class_mismatches(name, book_as_by_key=None):
    """[(member key, score, rep outcome, member outcome)] where a member grades differently from the rep."""
    rep, mem = CLASSES[name]
    ba = book_as_by_key or {}
    out = []
    for r in score_grid():
        want = book_as_grade._grade(ba.get(rep) or book_as_of_key(rep), r)
        for k in mem:
            got = book_as_grade._grade(ba.get(k) or book_as_of_key(k), r)
            if got != want:
                out.append((k, (r.home_goals, r.away_goals, r.home_goals_ht, r.away_goals_ht), want, got))
    return out


def route(legs, members=(), maps=None, costs=None, enabled=None):
    """Collapse each fixture's class members into one leg booked at the best price.

    legs: priced V6Legs (pool members with a de-viggable market). members: extra bookable, gradeable,
    not-started selections without a de-vig partner (Goal Bounds), as V6Leg-like dicts with eventId/key/
    odds/book_as/mid/fam. Legs outside every enabled class pass through unchanged. A class with no priced
    leg is dropped (its members never enter alone)."""
    en = ENABLED if enabled is None else frozenset(enabled)
    groups, order, out = {}, [], []
    for x in list(legs) + [dict(m, _member=True) for m in members]:
        name = CLASS_OF_KEY.get(x["key"])
        if name not in en:
            if not x.get("_member"):
                out.append((len(order), x))
                order.append(None)
            continue
        gk = (str(x["eventId"]), name)
        if gk not in groups:
            groups[gk] = []
            order.append(gk)
            out.append((len(order) - 1, gk))
        groups[gk].append(x)
    res = []
    for _, item in out:
        if isinstance(item, tuple):
            leg = _collapse(item[1], groups[item], maps, costs)
            if leg is not None:
                res.append(leg)
        else:
            res.append(item)
    return res


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _collapse(name, group, maps, costs):
    rep_key, _ = CLASSES[name]
    priced = [x for x in group if not x.get("_member") and x.get("p_mkt") is not None]
    if not priced:
        return None
    chosen = min(group, key=lambda x: (-float(x["odds"]), 0 if x["key"] == rep_key else 1, x["key"]))
    base = next((x for x in priced if x["key"] == rep_key), priced[0])
    rep = next((x for x in group if x["key"] == rep_key), None)
    rep_mid = rep_key.split("|")[0]
    family = family_of_mid(rep_mid)
    p_mkt = _mean([x["p_mkt"] for x in priced])
    p_hat, src = pool.p_hat_of(maps, family, p_mkt)
    leg = dict(base)
    leg.pop("_member", None)
    odds = float(chosen["odds"])
    for f in ("key", "book_as", "fam", "mid", "selection", "label", "group"):
        if f in chosen:
            leg[f] = chosen[f]
    leg.update(odds=odds, theme_fam=REP_FAM[rep_mid], family=family, p_mkt=p_mkt,
               p_power=_mean([x.get("p_power") for x in priced]), p_shin=_mean([x.get("p_shin") for x in priced]))
    pool.set_probs(leg, p_hat, src, p_push=0.0, push_source=None)
    leg["cost"] = pool.cost_of(costs, family, odds)
    leg["dog_or_draw"] = pool.dog_or_draw(leg["key"], leg.get("fav"))
    leg["evidence"] = dict(leg.get("evidence") or {}, p_hat_source=src)
    leg["evidence_ok"] = pool.evidence_ok(leg["evidence"], leg.get("senior"))
    leg["route"] = {"class": name, "rep_key": rep_key, "chosen_key": chosen["key"],
                    "members": sorted(({"key": x["key"], "odds": float(x["odds"]), "mid": str(x.get("mid"))}
                                       for x in group), key=lambda m: m["key"]),
                    "odds_gain": (odds / float(rep["odds"]) - 1) if rep else None}
    return leg
