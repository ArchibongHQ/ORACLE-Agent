"""ORACLE v6 pool (spec section A): every bookable, gradeable outcome of a de-viggable market, priced.

Per outcome ("leg"): p_mkt = proportional de-vig of its own market (k winners: 1, 2 for Double Chance,
len-1 for Excluded Goals), p_hat = the nightly per-family calibration map applied to p_mkt (BTTS and
Multiscore stay uncorrected; a missing or stale map file passes p_mkt through = "devig"), and
ev = p_hat * odds - 1. Shadow only: p_power / p_shin.

Refunds (owner decision 32): push-capable markets (Draw No Bet, No Bet, whole Asian handicap lines, whole
goal / corner lines) are IN the pool. p_mkt of such a leg is the two-way de-vigged chance of winning
GIVEN no refund, p_hat its calibrated version; tools.hfpts_push.push_probs(event, sels) supplies p_push
and then p_win = p_hat * (1 - p_push), p_notlose = p_win + p_push, ev = odds * p_win + p_push - 1. When
hfpts_push is importable but cannot price a push leg, the leg is excluded ('push_unpriced'); when the
module is not installed at all, push legs are priced as if no refund could happen (p_push = 0).

Public: price_event_v6, pool_event_v6, selections_v6, corner_sels_v6, multiscore_sels_v6, pool_ok,
pool_reason, fav_side, dog_or_draw, evidence_of, evidence_ok, cost_of, p_hat_of, set_probs, fixture_of.
Pure apart from the read-only engine import; nothing here reads files or the clock.
"""
import math
import os
import re
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache

from tools import hfpts_selection_engine as H
from tools.hfpts_calibration import apply_map
from tools.hfpts_devig import devig
from tools import market_registry as registry
from tools.hfpts_families import family_of_mid
from tools.settlement.book_as_goal_rules import OWNED as _GOAL_RULE_NAMES
from tools.settlement.book_as_grade import has_rule

IDENTITY_FAMILIES = frozenset({"btts", "multiscore"})       # decision 22 + Multiscore until it has its own map
EXCLUDED_MARKETS = frozenset({"1X2 - 1UP", "Next Goal"})   # decision 7
K2_MIDS = frozenset({"10", "63", "85"})                     # Double Chance: two outcomes win at once
EXCLUDED_GOALS_MIDS = frozenset({"450004", "810002"})       # '0','1',...,'N+': all but one win
OVERLAP_MIDS = frozenset({"450001", "450002", "450003", "548", "546", "547"})   # no partner: routing members only
LADDER_K = 0                                               # market_group k of a nested "N+" ladder (no de-vig)
OVERROUND_CAP = 1.25                                        # k < sum(1/odds) <= 1.25 k (as backtest_v6)
#: Per-market cap overrides. Multiscores (551, 11 outcomes) carries ~30% margin on every snapshot (1.30-1.32 on
#: 326 markets, 11-0x); spec C de-vigs it with no cap, so it gets a wider one rather than leaving the slip empty.
OVERROUND_CAP_BY_MID = {"551": 1.40}
#: Owner decision 32 (2026-11-11): push-capable markets are in the pool. False = Phase-2 spec default (excluded).
PUSH_IN_POOL = True
COST_BANDS = (1.0, 1.2, 1.3, 1.5, 1.8, 2.2, 3.0, math.inf)   # scoreboard BANDS
EVIDENCE_DEFAULT = {"rule": "v6-interim-1", "min_sources": 2}

RESULT_MIDS = frozenset({"1", "10", "11", "12", "13", "16", "33", "34", "48", "49", "50", "51", "60", "83", "63",
                         "85", "854", "855", "856", "857", "858", "859", "860", "861", "862", "35", "37", "546",
                         "547", "60200"})
_COMBO_WHO = {"854": "1", "855": "1", "856": "X", "857": "X", "858": "2", "859": "2",
              "860": "1", "861": "X", "862": "2"}


# ------------------------------------------------------------------ selections
def _stub_ctx(e):
    return {"e": e, "ou": {}, "sc": {}, "lg": {}, "s": {}, "r": {"home": [], "away": []},
            "rows_home": [], "rows_away": [], "long": {"home": [], "away": []}, "h2h": []}


def _sel(fam, key, label, m, desc, odds, group, push=False):
    return dict(fam=fam, key=key, label=label, odds=odds, pred=None, needs_half=False, group=group, extra=[],
                push=push, synthetic=False, book_as=H.book_as_of(m, desc, odds), mid=m.get("id"), mdesc=m.get("desc"))


def corner_sels_v6(e):
    """Corner selections with the engine's keys and book_as (H.corner_selections) but without its history
    requirement; whole lines are added as push-capable (decision 32)."""
    H_, A_ = e["home"], e["away"]
    mk, out = H.mk_index(e), []

    def two(mid, sp, m, first, second, key_of, lab_of, fam, line):
        oc = H.outcomes(m)
        if line is None or H.is_quarter(line) or len(oc) != 2:
            return
        pair = H.two_way(oc, first, second)
        if not pair:
            return
        for idx, (desc, o) in enumerate(pair):
            out.append(_sel(fam, key_of(idx), lab_of(idx), m, desc, o, f"{mid}|{sp}", push=H.is_whole(line)))

    for sp, m in mk.get("166", {}).items():
        L = H.spec_val(sp, "total")
        two("166", sp, m, "over", "under", lambda i, L=L: f"166|{'OU'[i]}|{L:g}",
            lambda i, L=L: f"Corners {('Over', 'Under')[i]} {L:g}", "Corners Total", L)
    for mid, nm in (("900300", H_), ("900301", A_)):
        for sp, m in mk.get(mid, {}).items():
            L = H.spec_val(sp, "total")
            two(mid, sp, m, "over", "under", lambda i, L=L, mid=mid: f"{mid}|{'OU'[i]}|{L:g}",
                lambda i, L=L, nm=nm: f"{nm} Corners {('Over', 'Under')[i]} {L:g}", "Team Corners", L)
    for sp, m in mk.get("165", {}).items():
        h = H.spec_val(sp, "hcp")
        if h is None:
            continue
        ha = -h if h else 0.0
        two("165", sp, m, "home", "away", lambda i, h=h, ha=ha: f"165|{('home', 'away')[i]}|{(h, ha)[i]:g}",
            lambda i, h=h, ha=ha: f"{(H_, A_)[i]} corners {(h, ha)[i]:+g}", "Corner Handicap", h)
    return out


def multiscore_sels_v6(e):
    """Market 551 (Multiscores) outcomes; key '551|<desc>', fam 'Multiscores'."""
    out = []
    for sp, m in H.mk_index(e).get("551", {}).items():
        for desc, o in H.outcomes(m):
            out.append(_sel("Multiscores", f"551|{desc}", f"Multiscore {desc}", m, desc, o, "551"))
    return out


def v7_markets_on():
    """v7 Phase 2 flag: ORACLE_V7_MARKETS=on adds every registry-gradeable market the engine does not price yet."""
    return os.environ.get("ORACLE_V7_MARKETS", "off").strip().lower() in ("on", "1", "true")


def registry_sels_v6(e, have_mids, stats_story=False):
    """Selections for every market whose outcomes ALL have a settlement rule and whose id the base builders skipped
    (cards, shots, fouls, offsides, half corners, half results, odd/even, exact goals ...). Player and event-order
    markets never qualify (no rule). Keys are '<mid>|<specifier>|<outcome>'; the group is the market instance, so
    `market_group` still demands a complete, bounded market before a leg is pooled. Whole count lines are push-capable
    and pooled only when the push model prices them. stats_story=True (the stats-v1 engine only) also lets the
    player-shots ladders (776/777) in; they are never pooled otherwise."""
    out, done = [], set()
    for m in H.g(e, "odds", "allMarkets", default=[]) or []:
        mid = str(m.get("id"))
        if mid in have_mids or (mid, m.get("specifier")) in done:
            continue
        done.add((mid, m.get("specifier")))
        outs = [(o.get("desc"), H.fl(o.get("odds"))) for o in m.get("outcomes") or []]
        if len(outs) < 2 or any(not d or not (o and o > 1.0) for d, o in outs):
            continue
        sp = m.get("specifier") or ""
        if not all(_has_rule(m.get("name"), sp, d) for d, _ in outs):
            continue
        ent = registry.classify(mid, m.get("name") or "", graded=True, priced=True, stats_story=stats_story)
        if ent.get("hold"):
            continue                        # rule text unconfirmed (markets.*.promotion_hold): graded, never pooled
        line = H.spec_val(sp, "total")
        push = ent["kind"] == "count_total" and line is not None and H.is_whole(line)
        for d, o in outs:
            s = _sel(ent["family"], f"{mid}|{sp}|{d}", f"{m.get('name')} {d}", m, d, o, f"{mid}|{sp}", push=push)
            s["registry_family"], s["gradeable"] = ent["family"], True
            out.append(s)
    return out


def selections_v6(e):
    """The engine's build_selections on a stats-free context, plus corners and Multiscore."""
    base = H.build_selections(_stub_ctx(e)) + corner_sels_v6(e) + multiscore_sels_v6(e)
    if v7_markets_on():
        base += registry_sels_v6(e, {str(s.get("mid")) for s in base})
    return base


# ------------------------------------------------------------------ fixture facts
def _ts(s):
    if s is None:
        return None
    if isinstance(s, datetime):
        t = s
    else:
        try:
            t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except ValueError:
            return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def fav_side(e):
    """'home' / 'away': the side with the higher proportional-de-vigged 1X2 win chance; None without market 1."""
    for sp, m in H.mk_index(e).get("1", {}).items():
        oc = dict(H.outcomes(m))
        if all(k in oc for k in ("Home", "Draw", "Away")) and len(m.get("outcomes") or []) == 3:
            p = devig([oc["Home"], oc["Draw"], oc["Away"]], "proportional", 1)
            if p:
                return "home" if p[0] >= p[2] else "away"
    return None


def _nonempty(x):
    if isinstance(x, dict):
        return any(_nonempty(v) for v in x.values())
    if isinstance(x, (list, tuple, set)):
        return len(x) > 0
    return bool(x)


def _sources(e, fd):
    s = e.get("stats") or {}
    st, rm, xg = s.get("standings") or {}, s.get("recentMatchDetails") or {}, e.get("xg") or {}
    out = []
    if st.get("home") and st.get("away"):
        out.append("sr_standings")
    if len(rm.get("home") or []) >= 5 and len(rm.get("away") or []) >= 5:
        out.append("sr_form")
    if xg.get("home") and xg.get("away"):
        out.append("xg")
    if fd:
        out.append("fd")
    if _nonempty(e.get("liveInjuries")) or _nonempty(e.get("availability")):
        out.append("injuries")
    return out


def fixture_of(e, now_cut=None, banned=(), ctx=None, fd=None, evidence=None, desk=None):
    """Fixture facts shared by every leg of one event."""
    st = e.get("stats")
    lg, names = e.get("league") or "", f"{e.get('home', '')} {e.get('away', '')}"
    women = bool(H.WOMEN_RX.search(lg) or H.WOMEN_RX.search(names))
    volatile = bool(H.VOLATILE_LEAGUE_RX.search(lg) or H.VOLATILE_RX.search(names))
    no_stats = not st
    thin = True if no_stats else bool(H.thin_fixture(ctx if ctx is not None else {"s": st}))
    ko, cut = _ts(e.get("kickoff_utc")), _ts(now_cut)
    ev_cfg = dict(EVIDENCE_DEFAULT, **(evidence or {}))
    idx = {}
    for m in (e.get("odds") or {}).get("allMarkets") or []:
        idx[(str(m.get("id")), m.get("specifier") or "")] = m
    return {
        "eventId": str(e.get("eventId")), "home": e.get("home"), "away": e.get("away"), "league": e.get("league"),
        "tournament": e.get("leagueId"), "ko": e.get("kickoff_utc"),
        "women": women, "volatile": volatile, "thin": thin, "no_stats": no_stats,
        "senior": not (women or volatile or thin or no_stats),
        "tier": (ctx or {}).get("tier") or "C",
        "started": cut is not None and (ko is None or ko <= cut),     # no now_cut (replay): nothing has started
        "banned": str(e.get("eventId")) in {str(x) for x in banned},
        "entity": H.entity_gate(e) if st else None,
        "markets": idx, "fav": fav_side(e), "fd": fd or None,
        "sources": _sources(e, fd), "evidence_cfg": ev_cfg, "desk": desk, "push": None,
    }


_LEGACY_COUNT_NAMES = frozenset({"Corners - Over/Under", "Home Team Total Corners", "Away Team Total Corners", "Corner Handicap"})
_V7_ONLY_NAMES = _GOAL_RULE_NAMES | (frozenset(registry.COUNT_BY_NAME) - _LEGACY_COUNT_NAMES)


# ------------------------------------------------------------------ predicate
@lru_cache(maxsize=None)
def _has_rule_cached(mn, sp, desc):
    return has_rule({"market_name": mn, "specifier": sp, "selection_desc": desc})


def _has_rule(mn, sp, desc):
    if mn in _V7_ONLY_NAMES and not v7_markets_on():
        return False                        # settles fine, but stays out of the live pool until the flag is on
    return _has_rule_cached(mn, sp, desc)   # the flag is read per call, never frozen inside the cache


def _bookable(sel):
    ba = sel.get("book_as") or {}
    return bool(ba.get("market_name") and ba.get("selection_desc")) and not sel.get("synthetic")


def market_group(sel, fx):
    """(odds tuple of the full market, index of this outcome, k) or a reason string."""
    mid = str(sel.get("mid"))
    if mid in OVERLAP_MIDS:
        return "overlap_member"
    ba = sel.get("book_as") or {}
    m = fx["markets"].get((mid, ba.get("specifier") or ""))
    if m is None:
        return "no_partner"
    outs = m.get("outcomes") or []
    descs = [o.get("desc") for o in outs]
    odds = [H.fl(o.get("odds")) for o in outs]
    if mid in registry.PLAYER_SHOTS:     # an "N+" ladder of nested events: no complement to de-vig against
        if not outs or any(x is None or x <= 1.0 for x in odds) or ba.get("selection_desc") not in descs:
            return "no_partner"
        return tuple(odds), descs.index(ba["selection_desc"]), LADDER_K
    if len(outs) < 2 or any(x is None or x <= 1.0 for x in odds) or ba.get("selection_desc") not in descs:
        return "no_partner"
    k = 1
    if mid in K2_MIDS:
        k = 2
    elif mid in EXCLUDED_GOALS_MIDS:
        n = len(descs) - 1
        if descs != [str(i) for i in range(n)] + [f"{n}+"]:
            return "no_partner"
        k = n
    s = sum(1 / x for x in odds)
    if not (k < s <= OVERROUND_CAP_BY_MID.get(mid, OVERROUND_CAP) * k):
        return "no_partner"
    return tuple(odds), descs.index(ba["selection_desc"]), k


_BOUNDS_MIDS = frozenset({"450001", "450002", "450003"})
_BOUNDS_RX = re.compile(r"(\d+)(?:-(\d+))?(\+)?")


def _bounds(desc):
    """(lo, hi) goals of a Goal Bounds outcome: '0-2' -> (0, 2), '2-3+' / '3+' -> (2|3, None), '1' -> (1, 1)."""
    m = _BOUNDS_RX.fullmatch(str(desc or "").strip())
    if not m:
        return None
    lo = int(m.group(1))
    return (lo, None) if m.group(3) else (lo, int(m.group(2)) if m.group(2) else lo)


def bounds_pair(sel, fx):
    """(odds pair, 0, 1) de-vigging a Goal Bounds outcome against its exact complement in the same market
    ('2-3+' = 2 or more vs '0-1'), or None. Lets a routing class whose representative market SportyBet does not
    list (e.g. no 'Away O/U 1.5') still be priced from Goal Bounds itself."""
    mid = str(sel.get("mid"))
    ba = sel.get("book_as") or {}
    m = fx["markets"].get((mid, ba.get("specifier") or "")) if mid in _BOUNDS_MIDS else None
    me = _bounds(ba.get("selection_desc"))
    if m is None or me is None:
        return None
    lo, hi = me
    if hi is None and lo > 0:
        want = (0, lo - 1)
    elif lo == 0 and hi is not None:
        want = (hi + 1, None)
    else:
        return None
    odds = {_bounds(o.get("desc")): H.fl(o.get("odds")) for o in m.get("outcomes") or []}
    pair = (odds.get(me), odds.get(want))
    if any(x is None or x <= 1.0 for x in pair):
        return None
    s = sum(1 / x for x in pair)
    if not (1 < s <= OVERROUND_CAP_BY_MID.get(mid, OVERROUND_CAP)):
        return None
    return pair, 0, 1


def member_reason(sel, fx):
    """Pool items 1, 2 and 5 only (the test for a routing member). None = ok."""
    if not _bookable(sel):
        return "not_bookable"
    ba = sel["book_as"]
    if ba["market_name"] in EXCLUDED_MARKETS:
        return "excluded_market"
    if not _has_rule(ba["market_name"], ba.get("specifier") or "", ba["selection_desc"]):
        return "no_grade_rule"
    if not (H.fl(sel.get("odds")) or 0) > 1.0:
        return "suspended"
    if fx["banned"]:
        return "banned"
    if fx["started"]:
        return "started"
    if fx["entity"]:
        return "entity_mismatch"
    return None


def pool_reason(sel, fx):
    """None when the outcome is in the v6 pool, else the first failing rule (A items 1-5; item 6, senior,
    only splits the main pool from the women's/youth pool and never excludes)."""
    r = member_reason(sel, fx)
    if r:
        return r
    if sel.get("push"):
        if not PUSH_IN_POOL:
            return "push"
        if fx.get("push") is not None and sel["key"] not in fx["push"]:
            return "push_unpriced"
    g = market_group(sel, fx)
    return g if isinstance(g, str) else None


def pool_ok(sel, fx):
    return pool_reason(sel, fx) is None


# ------------------------------------------------------------------ underdog / draw (decision 28d)
def _res_set(tok):
    t = tok.lower()
    return {x for x, w in (("1", "home"), ("X", "draw"), ("2", "away")) if w in t}


def dog_or_draw(leg_or_key, fav):
    """True for a result-type leg that backs the draw or the non-favourite (any result-type leg when fav is
    None). 12 and favourite-or-draw Double Chance are allowed (open question 3 default)."""
    key = leg_or_key["key"] if isinstance(leg_or_key, dict) else str(leg_or_key)
    p = key.split("|")
    mid = p[0]
    if mid not in RESULT_MIDS:
        return False
    if fav is None:
        return True
    fv, dog = ("1", "2") if fav == "home" else ("2", "1")
    dog_side = "away" if fav == "home" else "home"

    def backs(s):
        return s == {"X"} or (dog in s and s != {"1", "2"})

    if mid in ("1", "10", "60", "83", "63", "85"):
        return backs(set(p[1]))
    if mid in ("11", "16"):
        return p[1] == dog_side
    if mid in ("12", "13"):                       # Home/Away No Bet: Draw, or the other side
        return backs(_res_set(p[1]))
    if mid in ("33", "48", "50"):
        return fav != "home" and p[-1] == "Yes"
    if mid in ("34", "49", "51"):
        return fav != "away" and p[-1] == "Yes"
    if mid in _COMBO_WHO:
        # "<dog|Draw> or ..." Yes backs the dog / draw; "<favourite> or ..." No says the favourite does not win
        return (p[-1] == "Yes" and _COMBO_WHO[mid] in ("X", dog)) or (p[-1] == "No" and _COMBO_WHO[mid] == fv)
    if mid == "60200":
        return p[1].lower() != fav
    if mid in ("35", "37", "546", "547"):
        left = p[1].split("&")[0].replace("/", " or ")
        return backs(_res_set(left))
    return False


# ------------------------------------------------------------------ evidence (section D)
def evidence_ok(ev, senior):
    """Gate decision for an evidence dict (rule switch: evidence.rule). Data present only: the fixture is senior or
    has stats, >= min_sources sources, one of them football-data or SportyBet form. Owner decision 40 (2026-11-13):
    it never depends on the calibration maps (stale or missing maps only make p_hat the plain de-vigged price)."""
    rule, n_min = ev.get("rule"), int(ev.get("min_sources", 2))
    src = ev.get("sources") or []
    interim = ((bool(senior) or bool(ev.get("stats_present"))) and len(src) >= n_min
               and ("fd" in src or "sr_form" in src))
    if rule == "v6-interim-1":
        return interim
    if rule == "v6-desk-1":
        d = ev.get("desk") or None
        return bool(interim and d and d.get("reviewed", True) and not d.get("hard_flags")
                    and (d.get("stats_n") or 0) >= 3 and (d.get("analysis_n") or 0) >= 1
                    and any(f.get("url_fetched") for f in d.get("facts") or []))
    return False


def evidence_of(fx, p_hat_source):
    """Leg evidence block: {rule, min_sources, p_hat_source, sources, n_sources, fd_matched, stats_present, desk}."""
    cfg = fx.get("evidence_cfg") or EVIDENCE_DEFAULT
    return {"rule": cfg.get("rule"), "min_sources": int(cfg.get("min_sources", 2)), "p_hat_source": p_hat_source,
            "sources": list(fx["sources"]), "n_sources": len(fx["sources"]), "fd_matched": bool(fx.get("fd")),
            "stats_present": not fx["no_stats"], "desk": fx.get("desk")}


# ------------------------------------------------------------------ numbers
def p_hat_of(maps, family, p_mkt):
    """(p_hat, source): identity for BTTS/Multiscore, the family map, or p_mkt when there are no maps."""
    if family in IDENTITY_FAMILIES:
        return p_mkt, "identity_family"
    if maps is None:
        return p_mkt, "devig"
    return apply_map(maps, family, p_mkt), "map"


def band_of(odds):
    for lo, hi in zip(COST_BANDS, COST_BANDS[1:]):
        if lo <= odds < hi:
            return f"[{lo:g},{hi:g})"
    return f"[{COST_BANDS[0]:g},{COST_BANDS[1]:g})"


def cost_of(costs, family, odds):
    """Measured realised flat return of the family's odds band: {band, ret, n, source}."""
    band = band_of(float(odds))
    if costs:
        cell = ((costs.get("families") or {}).get(family) or {}).get(band)
        if cell and cell.get("source", "own") == "own":
            return {"band": band, "ret": cell.get("ret"), "n": int(cell.get("n") or 0), "source": "own"}
        cell = (costs.get("pooled") or {}).get(band)
        if cell:
            return {"band": band, "ret": cell.get("ret"), "n": int(cell.get("n") or 0), "source": "pooled"}
    return {"band": band, "ret": None, "n": 0, "source": "none"}


def set_probs(leg, p_hat, source, p_push=0.0, push_source=None):
    """Write p_hat and every field derived from it (refund maths, ev, legacy aliases)."""
    p_push = float(p_push or 0.0)
    p_win = p_hat * (1 - p_push)
    # q: the chance the slip builder blends (section 9) - p_hat, or p_notlose for a refund-capable leg
    leg.update(p_hat=p_hat, p_hat_source=source, p_push=p_push, p_win=p_win, p_notlose=p_win + p_push,
               q=p_win + p_push if leg.get("push_capable") else p_hat,
               push_source=push_source, ev=leg["odds"] * p_win + p_push - 1,
               p_comb=p_hat, push=p_push, p_stats=leg["p_mkt"], score_cand=p_hat, score_acca=p_hat)
    return leg


def push_probs_of(e, sels):
    """{key: {...}} from tools.hfpts_push, None when that module is not installed. A failing call prices nothing."""
    try:
        from tools import hfpts_push
    except ImportError:
        return None
    if not any(s.get("push") for s in sels):
        return {}
    try:                                    # all selections: the goals grid is fitted on the whole event
        return dict(hfpts_push.push_probs(e, sels) or {})
    except Exception:
        return {}


def _leg(sel, fx, grp, maps, costs):
    odds_t, i, k = grp
    if k == LADDER_K:                   # player-shots ladder: the raw implied chance, no partner to de-vig
        p_mkt, pw, sh = 1.0 / odds_t[i], None, None
    else:
        p_mkt = devig(list(odds_t), "proportional", k)[i]
        pw, sh = devig(list(odds_t), "power", k), devig(list(odds_t), "shin", k)
    family = family_of_mid(sel["mid"])
    odds = float(sel["odds"])
    leg = {
        "eventId": fx["eventId"], "key": sel["key"], "fam": sel["fam"], "theme_fam": sel["fam"], "family": family,
        "mid": str(sel["mid"]), "selection": sel.get("label"), "label": sel.get("label"), "group": sel.get("group"),
        "needs_half": sel.get("needs_half", False), "odds": odds, "book_as": dict(sel["book_as"]),
        "p_mkt": p_mkt, "p_power": pw[i] if pw else None, "p_shin": sh[i] if sh else None,
        "route": None, "home": fx["home"], "away": fx["away"], "league": fx["league"],
        "tournament": fx["tournament"], "ko": fx["ko"], "women": fx["women"], "volatile": fx["volatile"],
        "thin": fx["thin"], "no_stats": fx["no_stats"], "senior": fx["senior"], "fav": fx["fav"], "fd": fx["fd"],
        "srcs": [], "W": 0.0, "sd": 0.0, "n_src": 0, "tier": fx["tier"], "synthetic": False,
        "push_capable": bool(sel.get("push")),
        "registry_family": sel.get("registry_family") or registry.classify(sel["mid"], sel["book_as"].get("market_name"), graded=True)["family"],
        "gradeable": True,                   # only legs with a settlement rule reach the pool (member_reason)
    }
    p_hat, src = p_hat_of(maps, family, p_mkt)
    pp = (fx.get("push") or {}).get(sel["key"]) if sel.get("push") else None
    set_probs(leg, p_hat, src, p_push=(pp or {}).get("p_push", 0.0), push_source=(pp or {}).get("source"))
    leg["cost"] = cost_of(costs, family, odds)
    leg["dog_or_draw"] = dog_or_draw(leg["key"], fx["fav"])
    leg["evidence"] = evidence_of(fx, src)
    leg["evidence_ok"] = evidence_ok(leg["evidence"], fx["senior"])
    return leg


def pool_event_v6(e, sels=None, maps=None, now_cut=None, *, costs=None, ctx=None, fd=None, banned=(),
                  evidence=None, desk=None, push=None, excluded=None):
    """(legs, members, excluded): priced pool legs, the routing-member candidates (bookable, gradeable,
    not started, no de-vig partner) and a Counter of exclusion reasons. `push` overrides the push_probs
    lookup (a dict, or False for 'module not installed')."""
    sels = selections_v6(e) if sels is None else sels
    fx = fixture_of(e, now_cut, banned, ctx, fd, evidence, desk)
    fx["push"] = push_probs_of(e, sels) if push is None else (None if push is False else push)
    exc = Counter() if excluded is None else excluded
    legs, members, pairs = [], [], []
    for s in sels:
        why = pool_reason(s, fx)
        if why is None:
            legs.append(_leg(s, fx, market_group(s, fx), maps, costs))
            continue
        if why == "overlap_member" and not s.get("push"):
            grp = bounds_pair(s, fx)
            if grp:
                pairs.append((s, grp))
        exc[why] += 1
        if why in ("overlap_member", "no_partner") and not s.get("push"):
            members.append({"eventId": fx["eventId"], "key": s["key"], "odds": float(s["odds"]),
                            "book_as": dict(s["book_as"]), "mid": str(s["mid"]), "fam": s["fam"],
                            "selection": s.get("label"), "label": s.get("label"), "group": s.get("group")})
    if pairs:     # a routing class with no priced leg (its O/U line not listed): price it from its Goal Bounds pair
        from tools.hfpts_routing import CLASS_OF_KEY
        have = {CLASS_OF_KEY.get(x["key"]) for x in legs}
        for s, grp in pairs:
            c = CLASS_OF_KEY.get(s["key"])
            if c is None or c in have:
                continue
            have.add(c)
            legs.append(_leg(s, fx, grp, maps, costs))
            members = [m for m in members if m["key"] != s["key"]]
            exc["overlap_member"] -= 1
            exc["bounds_pair"] += 1
    return legs, members, exc


P_COMB_TOL = 1e-6
_KNOWN_SOURCES = ("identity_family", "devig", "map")


def p_comb_defect(leg, maps):
    """Independent recompute of a v6 leg's price chance from its own inputs (p_mkt, family) and the loaded maps,
    compared with the stored p_hat / p_comb / p_cal-source. Returns None when consistent, "unchecked" when the leg's
    p_hat_source is not one this recompute models (counted by the caller, never a silent pass), else the defect text.
    Plain English: p_comb is written as p_hat and p_hat is mapped(p_mkt); this redoes map(p_mkt) from the maps file
    and the raw market price, so a corrupted or stale p_comb can no longer agree with itself."""
    src = leg.get("p_hat_source")
    if src not in _KNOWN_SOURCES:
        return "unchecked"
    want, want_src = p_hat_of(maps, leg.get("family"), leg.get("p_mkt"))
    if src != want_src:
        return f"p_hat_source {src!r} but the maps loaded now imply {want_src!r}"
    for k in ("p_comb", "p_hat"):
        v = leg.get(k)
        if not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v - want) > P_COMB_TOL:
            return f"{k} {v} != recomputed {want:.6f} ({want_src} of p_mkt {leg.get('p_mkt')})"
    return None


def price_event_v6(e, sels=None, maps=None, now_cut=None, *, routing=True, costs=None, ctx=None, fd=None,
                   banned=(), evidence=None, desk=None, push=None, excluded=None):
    """The fixture's v6 pool legs (V6Leg dicts), best-price routed unless routing=False. Every returned leg is
    re-derived with p_comb_defect: a mismatch DROPS the leg (excluded['p_comb_mismatch']); a leg whose source the
    recompute cannot model is kept, tagged p_comb_check='unchecked' and counted in excluded['p_comb_unchecked']."""
    exc = Counter() if excluded is None else excluded
    legs, members, _ = pool_event_v6(e, sels, maps, now_cut, costs=costs, ctx=ctx, fd=fd, banned=banned,
                                     evidence=evidence, desk=desk, push=push, excluded=exc)
    if routing:
        from tools import hfpts_routing
        legs = hfpts_routing.route(legs, members, maps=maps, costs=costs)
    out = []
    for leg in legs:
        d = p_comb_defect(leg, maps)
        if d == "unchecked":
            exc["p_comb_unchecked"] += 1
            leg["p_comb_check"] = "unchecked"
        elif d:
            exc["p_comb_mismatch"] += 1
            continue
        else:
            leg["p_comb_check"] = "ok"
        out.append(leg)
    return out


def reprice(leg, maps, costs=None):
    """Re-apply new maps / costs to a priced leg (walk-forward replay), keeping its refund chance."""
    p_hat, src = p_hat_of(maps, leg["family"], leg["p_mkt"])
    set_probs(leg, p_hat, src, leg.get("p_push", 0.0), leg.get("push_source"))
    leg["cost"] = cost_of(costs, leg["family"], leg["odds"])
    leg["evidence"] = dict(leg["evidence"], p_hat_source=src)
    leg["evidence_ok"] = evidence_ok(leg["evidence"], leg["senior"])
    return leg
