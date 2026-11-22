"""ORACLE v6 slip builders (ladder-v1), spec section C.

Pure functions over ``V6Leg`` dicts (spec section I). Nothing here reads files, the clock or the
environment, and nothing imports the engine: the caller passes the legs and the contract's
``slips.v6`` block as ``cfg``. Every builder returns ``(legs, reason)``; ``reason`` is a plain-English
sentence when the slip is empty or short, else ''.

Refunds (owner decision 32): a push-capable leg carries ``p_push``, ``p_win`` and
``p_notlose = p_win + p_push``. A refunded leg counts as odds 1.0 in an accumulator, so ranking and
slip survival use ``p_notlose``, and the average return is the exact product of
``p_win * odds + p_push`` per leg. Legs without these fields are read as non-push
(``p_win = p_notlose = p_hat``, ``p_push = 0``).
"""
import math
from datetime import datetime, timezone

from tools import sportybet_bonus

DEFAULTS = {
    "top_best": 40,
    "theme_max": 40,
    "nonsenior_max": 40,
    # decision 45: every themed slip (themes, Morning/Evening, non-senior) uses the Top best leg band
    "theme": {"leg_odds_min": 1.20, "leg_odds_max": 3.00},
    "multiscore": {"max_legs": 40, "n_outcomes": 11},
    # Top best (section 9, decisions 35-42): N / n until hfpts_flags fits them, passed in through cfg
    "top": {"leg_odds_min": 1.20, "leg_odds_max": 3.00, "max_legs": 40, "N": 20.0, "n": 10.0,
            "min_agree": 3, "max_red": 0, "pattern_min_p_win": 0.60},   # decision 47: Pattern 40 chance floor
    "odds3": {"target": 3.0, "lo": 2.85, "hi": 3.15, "min_legs": 3, "max_legs": 5, "pool": 200,
              "leg_odds_min": 1.26, "leg_odds_max": 1.80, "bucket": 0.05},   # owner 2026-11-22: >1.25 floor
}

THEMES = {
    "GOALS_ONLY": lambda r: _tf(r) in ("Goals O/U", "Team Goals", "Excluded Goals", "Goal Bounds"),
    "BTTS_GG": lambda r: _tf(r) == "BTTS",
    "CORNERS_OVER": lambda r: _tf(r) in ("Corners Total", "Team Corners", "Corner Handicap"),
    # same membership as the engine's SLIP_FAMILIES['HALVES']
    "HALVES": lambda r: _tf(r) in ("FH/SH Goals", "FH/SH Team Goals", "Halves Specials", "Win Either Half")
    or (_tf(r) == "FH/SH Result & BTTS" and _rep_key(r).split("|")[0] in ("60", "63", "75", "83", "85", "95")),
    "RESULTS": lambda r: _tf(r) in ("1X2", "Double Chance", "Asian Handicap", "Result/Goals Combos",
                                    "Win Either Half", "Clean Sheet / Win to Nil"),
}

EPS = 1e-12


# ------------------------------------------------------------------ helpers
def _tf(r):
    return r.get("theme_fam") or r.get("fam")


def _rep_key(r):
    route = r.get("route") or {}
    return route.get("rep_key") or r["key"]


def _sub(cfg, name):
    d = dict(DEFAULTS[name])
    d.update((cfg or {}).get(name) or {})
    return d


def _num(cfg, name):
    v = (cfg or {}).get(name)
    return int(DEFAULTS[name] if v is None else v)


def p_notlose(r):
    v = r.get("p_notlose")
    return float(r["p_hat"] if v is None else v)


def p_win(r):
    v = r.get("p_win")
    return float(r["p_hat"] if v is None else v)


def p_push(r):
    return float(r.get("p_push") or 0.0)


def _ts(ko):
    if isinstance(ko, datetime):
        t = ko
    else:
        t = datetime.fromisoformat(str(ko).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _ratio(r):
    """Measured cost per unit of payout: -ln(p_notlose) / ln(odds). Lower is better."""
    p = p_notlose(r)
    if p <= 0 or r["odds"] <= 1:
        return math.inf
    return -math.log(p) / math.log(r["odds"])


def _total_key(r):
    return (str(r["eventId"]), r["key"])


# ------------------------------------------------------------------ ranking
def rank_key_v6(r):
    """Most likely not to lose first; ties at 3 dp to the higher price, then the lower measured cost."""
    ret = (r.get("cost") or {}).get("ret")
    return (-round(p_notlose(r), 3), -r["odds"], -(ret if ret is not None else -1), str(r["eventId"]), r["key"])


def best_per_fixture(legs, pred, allow_dog=False):
    """The best rank_key_v6 leg per fixture among legs with pred(leg) true (and not dog_or_draw unless
    allow_dog), sorted by rank_key_v6."""
    best = {}
    for r in legs:
        if not pred(r) or (r.get("dog_or_draw") and not allow_dog):
            continue
        e = str(r["eventId"])
        if e not in best or rank_key_v6(r) < rank_key_v6(best[e]):
            best[e] = r
    return sorted(best.values(), key=rank_key_v6)


def _short(name, legs, mx, what):
    if not legs:
        return f"{name}: no {what}"
    if len(legs) < mx:
        return f"{name}: {len(legs)} of max {mx} - only {len(legs)} fixtures have {what}; never padded"
    return ""


# ------------------------------------------------------------------ Top best (section 9, decisions 35-42)
def blend(q, d, r, N=20.0, n=10.0):
    """Blended chance: price chance q and data chance d, data weighted by richness r (0-1).
    p = (N*q + n*r*d) / (N + n*r). With r = 0 (no data) p = q."""
    if d is None or not r:
        return float(q)
    return (N * q + n * r * d) / (N + n * r)


def _in_band(r, tc):
    return float(tc["leg_odds_min"]) <= r["odds"] <= float(tc["leg_odds_max"])


def top_key(r):
    """Top best rank: blended chance p, ties to higher value, then higher richness, then higher odds."""
    return (-r["p"], -r["value"], -r["r"], -r["odds"], str(r["eventId"]), r["key"])


def win_key(r):
    """Decision 44 rank for the Top best 40: chance to WIN OUTRIGHT (a refund is not a win), ties at 3 dp
    to the higher price, then the lower measured cost."""
    ret = (r.get("cost") or {}).get("ret")
    return (-round(p_win(r), 3), -r["odds"], -(ret if ret is not None else -1), str(r["eventId"]), r["key"])


def score_leg(r, tc):
    """The leg with its section-9 display fields (q, d, r, p, value, n_agree, n_red, flags) added, or None
    when the leg has no data chance. Decision 44: q = the price chance to win outright (p_win; a refund is
    not a win), p = blend(q, d, r) is a win chance, value = p * odds + p_push - 1."""
    q = p_win(r)
    d, rich = r.get("d"), float(r.get("r") or 0.0)
    if d is None or rich <= 0:
        return None
    p = blend(q, float(d), rich, float(tc["N"]), float(tc["n"]))
    value = p * r["odds"] + p_push(r) - 1
    return dict(r, q=q, d=float(d), r=rich, p=p, value=value, n_agree=int(r.get("n_agree") or 0),
                n_red=int(r.get("n_red") or 0), flags=list(r.get("flags") or []))


def build_top(legs, cfg=None, selection_k=1.0):
    """PATTERN40 (section 9, decision 43; TOP39 is now build_top_price_only): every fixture (women's/youth/reserve too when data is present,
    r > 0), legs priced within top.leg_odds_min-max, no underdog/draw legs, a data chance d present,
    >= top.min_agree agreeing flags, <= top.max_red red flags, and value >= the leg's measured cost floor
    (cost.ret; no floor -> no check). One leg per fixture, ranked by top_key, up to top.max_legs (a maximum,
    not a quota). Returned legs are copies carrying q, d, r, p, value, n_agree, n_red, flags.
    Decision 47: a leg whose corrected win chance 1 - k(1 - p) is below top.pattern_min_p_win (0.60) is out."""
    tc = _sub(cfg, "top")
    mx = int(tc["max_legs"])
    min_p = float(tc.get("pattern_min_p_win") or 0.0)
    k = float(selection_k or 1.0)
    best = {}
    for leg in legs:
        if leg.get("dog_or_draw") or not _in_band(leg, tc) or leg.get("thin") or leg.get("no_stats"):
            continue                                  # decision 37: thin / no-data fixtures stay out
        r = score_leg(leg, tc)
        if r is None or r["n_agree"] < int(tc["min_agree"]) or r["n_red"] > int(tc["max_red"]):
            continue
        if 1.0 - k * (1.0 - r["p"]) < min_p - EPS:
            continue
        floor = (r.get("cost") or {}).get("ret")
        if floor is not None and r["value"] < floor - EPS:
            continue
        e = str(r["eventId"])
        if e not in best or top_key(r) < top_key(best[e]):
            best[e] = r
    out = sorted(best.values(), key=top_key)[:mx]
    band = f"{float(tc['leg_odds_min']):.2f}-{float(tc['leg_odds_max']):.2f}"
    return out, _short("Top best", out, mx, f"a leg in {band} with data, {tc['min_agree']}+ agreeing flags, "
                                            f"no red flag, a win chance of {min_p:.0%}+ and a passing value check")


def build_top_price_only(legs, cfg=None):
    """TOP39 "Top best 40" (decisions 35, 43, 44): senior legs in the Top best price band, not thin or
    no-stats, no underdog/draw, one per fixture, ranked by win_key (calibrated chance to win outright, ties
    to the higher price), up to top.max_legs. No data, flag or value check."""
    tc = _sub(cfg, "top")
    mx = int(tc["max_legs"])
    best = {}
    for r in legs:
        if (r.get("dog_or_draw") or not r.get("senior") or not _in_band(r, tc) or r.get("thin")
                or r.get("no_stats")):
            continue
        e = str(r["eventId"])
        if e not in best or win_key(r) < win_key(best[e]):
            best[e] = r
    out = sorted(best.values(), key=win_key)[:mx]
    return out, _short("Top best (price only)", out, mx, "an eligible senior leg in the Top best price band")


def _theme_band(cfg):
    """Decision 45: themed-slip legs priced within theme.leg_odds_min-max (default 1.20-3.00)."""
    tc = _sub(cfg, "theme")
    lo, hi = float(tc["leg_odds_min"]), float(tc["leg_odds_max"])
    return lambda r: lo <= r["odds"] <= hi


def build_theme(legs, kind, cfg=None):
    """A themed slip: the first theme_max of best_per_fixture(senior and theme(theme_fam))."""
    theme = THEMES[kind]
    mx = _num(cfg, "theme_max")
    band = _theme_band(cfg)
    out = best_per_fixture(legs, lambda r: r.get("senior") and theme(r) and band(r))[:mx]
    return out, _short(kind, out, mx, "an eligible senior leg in this theme")


def median_ko(kickoffs):
    """The median kickoff of the given fixtures (the lower middle one for an even count, so the median
    is a real kickoff). The caller decides which fixtures; returns None for none."""
    ks = sorted({str(k) for k in kickoffs if k}, key=lambda k: (_ts(k), k))
    if not ks:
        return None
    ts = sorted(_ts(k) for k in kickoffs if k)
    mid = ts[(len(ts) - 1) // 2]
    return next(k for k in ks if _ts(k) == mid)


def build_ko(legs, kind, median, cfg=None):
    """MORNING_KO (ko <= median) or EVENING_KO (ko > median), each ranked on its own from senior legs."""
    if median is None:
        return [], f"{kind}: no median kickoff (no analysed fixtures)"
    m = _ts(median)
    morning = kind == "MORNING_KO"
    mx = _num(cfg, "top_best")
    band = _theme_band(cfg)
    out = best_per_fixture(legs, lambda r: r.get("senior") and r.get("ko") and band(r)
                           and ((_ts(r["ko"]) <= m) == morning))[:mx]
    side = "at or before" if morning else "after"
    return out, _short(kind, out, mx, f"an eligible senior leg kicking off {side} the median {median}")


def build_nonsenior(legs, cfg=None):
    """NONSENIOR: the first 40 of best_per_fixture(not senior) - women, youth, reserve, thin and no-stats."""
    mx = _num(cfg, "nonsenior_max")
    band = _theme_band(cfg)
    out = best_per_fixture(legs, lambda r: not r.get("senior") and band(r))[:mx]
    return out, _short("Women's, youth & reserve", out, mx, "an eligible non-senior leg")


def build_multiscore(legs, cfg=None):
    """MULTISCORE (decision 14): per senior fixture whose market 551 has all n_outcomes priced legs, the
    likeliest score group (ties to the higher price). Exempt from the underdog/draw exclusion. Fixtures
    ranked by that chance, max 40."""
    mc = _sub(cfg, "multiscore")
    groups = {}
    for r in legs:
        if str(r.get("mid")) == "551" and r.get("senior") and r["odds"] > 1:
            groups.setdefault(str(r["eventId"]), []).append(r)
    picks = []
    for e, g in groups.items():
        if len(g) != int(mc["n_outcomes"]):
            continue
        picks.append(min(g, key=lambda r: (-p_notlose(r), -r["odds"], r["key"])))
    picks.sort(key=lambda r: (-p_notlose(r), -r["odds"], str(r["eventId"]), r["key"]))
    mx = int(mc["max_legs"])
    out = picks[:mx]
    return out, _short("Multiscore", out, mx, f"a complete {mc['n_outcomes']}-outcome Multiscore market")


# ------------------------------------------------------------------ Lottery (decision 38: now the price-only shadow)
LOTTERY_META = {"book_by_default": False,
                "description": "Price-only Top best (shadow comparison for the Top best, decision 35); not booked"}


def build_lottery(legs, cfg=None):
    """LOTTERY after decision 38: the same shape as the Top best with no total-odds band, so it is the
    price-only comparison (build_top_price_only). Not booked by default: see LOTTERY_META."""
    return build_top_price_only(legs, cfg)


def _evidenced(legs):
    return [r for r in legs if r.get("senior") and r.get("evidence_ok") and not r.get("dog_or_draw")
            and r["odds"] > 1 and p_notlose(r) > 0]


# ------------------------------------------------------------------ 3-odds (decision 26)
def build_odds3(legs, cfg=None):
    """ODDS3: the 3-5 legs (one per fixture, evidenced only, from the pool best by cost ratio) whose odds
    multiply into [lo, hi] with the highest joint not-lose chance; ties to the higher product.
    Exact branch-and-bound search (no rounding of log-odds)."""
    oc = _sub(cfg, "odds3")
    lo, hi = math.log(float(oc["lo"])), math.log(float(oc["hi"]))
    kmin, kmax = int(oc["min_legs"]), int(oc["max_legs"])
    ev = _evidenced(legs)
    if not ev:
        return [], "3-odds: no senior leg passes the evidence gate"
    # candidate pool: only prices from which 3-5 legs can reach the band (leg_odds_min-max), spread over
    # odds buckets so a card full of very short prices still offers every price level; within a bucket the
    # likeliest legs (rank_key_v6) come first. The exact search below then picks the best combination.
    lo_o, hi_o, width = float(oc["leg_odds_min"]), float(oc["leg_odds_max"]), float(oc["bucket"])
    buckets = {}
    for r in ev:
        if lo_o <= r["odds"] <= hi_o:
            buckets.setdefault(int((r["odds"] - lo_o) / width + EPS), []).append(r)
    per = max(1, math.ceil(int(oc["pool"]) / max(1, len(buckets))))
    pool = [r for b in sorted(buckets) for r in sorted(buckets[b], key=rank_key_v6)[:per]]
    c = sorted(pool, key=lambda r: (-math.log(p_notlose(r)), -r["odds"], str(r["eventId"]), r["key"]))
    w = [math.log(p_notlose(r)) for r in c]         # <= 0, non-increasing
    lg = [math.log(r["odds"]) for r in c]           # > 0
    n = len(c)
    sufmax = [0.0] * (n + 1)
    rmin = [math.inf] * (n + 1)                     # cheapest chance lost per unit of log-odds among legs i..n-1
    for i in range(n - 1, -1, -1):
        sufmax[i] = max(lg[i], sufmax[i + 1])
        rmin[i] = min(-w[i] / lg[i], rmin[i + 1])
    best = [None]                                    # (score, lsum, tie-key, idx tuple)

    def better(score, lsum, idx):
        b = best[0]
        if b is None:
            return True
        if score > b[0] + EPS:
            return True
        if score < b[0] - EPS:
            return False
        if lsum > b[1] + EPS:
            return True
        if lsum < b[1] - EPS:
            return False
        return sorted(_total_key(c[i]) for i in idx) < b[2]

    def dfs(start, idx, score, lsum, events):
        k = len(idx)
        if k >= kmin and lo - EPS <= lsum <= hi + EPS and better(score, lsum, idx):
            best[0] = (score, lsum, sorted(_total_key(c[i]) for i in idx), tuple(idx))
        if k == kmax:
            return
        # any feasible completion adds at least (lo - lsum) log-odds, costing at least rmin per unit
        if best[0] is not None and score - rmin[start] * max(0.0, lo - lsum) < best[0][0] - EPS:
            return
        for j in range(start, n):
            need = max(0, kmin - k - 1)
            if best[0] is not None and score + w[j] * (1 + need) < best[0][0] - EPS:
                return                                # w is non-increasing: no later j can do better
            if lsum + (kmax - k) * sufmax[j] < lo - EPS:
                return
            e = str(c[j]["eventId"])
            if e in events or lsum + lg[j] > hi + EPS:
                continue
            if best[0] is not None and (score + w[j] - rmin[j + 1] * max(0.0, lo - lsum - lg[j])
                                        < best[0][0] - EPS):
                continue
            events.add(e)
            idx.append(j)
            dfs(j + 1, idx, score + w[j], lsum + lg[j], events)
            idx.pop()
            events.discard(e)

    # incumbent from the spec's group knapsack (log-odds in 0.005 units, one leg per fixture), so the exact
    # search below starts with a tight bound; the search then proves or improves it
    unit = 0.005
    umax = int(hi / unit) + kmax + 1
    cells = {(0, 0): (0.0, ())}
    groups = {}
    for i in range(n):
        groups.setdefault(str(c[i]["eventId"]), []).append(i)
    for e in sorted(groups):
        nxt = dict(cells)
        for (k, u), (sc, idx) in cells.items():
            if k == kmax:
                continue
            for i in groups[e]:
                u2 = u + int(round(lg[i] / unit))
                if u2 > umax:
                    continue
                cand = (sc + w[i], idx + (i,))
                old = nxt.get((k + 1, u2))
                if old is None or cand[0] > old[0] + EPS:
                    nxt[(k + 1, u2)] = cand
        cells = nxt
    for (k, u), (sc, idx) in sorted(cells.items()):
        ls = sum(lg[i] for i in idx)
        if k >= kmin and lo - EPS <= ls <= hi + EPS and better(sc, ls, idx):
            best[0] = (sc, ls, sorted(_total_key(c[i]) for i in idx), tuple(idx))
    dfs(0, [], 0.0, 0.0, set())
    if best[0] is None:
        return [], (f"3-odds: no {kmin}-{kmax} evidenced legs (one per fixture, each {lo_o:.2f}-{hi_o:.2f}) "
                    f"multiply to {oc['lo']}-{oc['hi']} ({len(pool)} evidenced legs tried)")
    return sorted((c[i] for i in best[0][3]), key=rank_key_v6), ""


# ------------------------------------------------------------------ maths and the honest note
# which chance each slip's maths uses: the Top best quotes its blended chance p (section 9); others p_notlose
MATHS_P_FIELD = {"PATTERN40": "p"}


def selection_k_of(maps, kind):
    """Decision 46 selection-bias factor for a slip kind: maps["selection_k"][kind], else 1.0. A rung
    (e.g. TOP39_TOP10) uses its base kind's factor when it has none of its own."""
    try:
        tab = (maps or {}).get("selection_k") or {}
        base = kind.split("_TOP")[0] if "_TOP" in kind and kind not in tab else kind
        k = tab.get(kind, tab.get(base))
        if isinstance(k, dict):         # the fitter writes {k, k_raw, n, ...} per kind
            k = k.get("k")
        return float(k) if k is not None else 1.0
    except Exception:
        return 1.0


def leg_chances(r, p_field="p_notlose", selection_k=1.0):
    """(not-lose, win) chance of one slip leg, after the decision-46 selection correction
    q' = 1 - k * (1 - q) applied to the not-lose chance; the win chance keeps the same refund share
    (win' = max(0, not-lose' - p_push)). k = 1 leaves both unchanged. Use it for the displayed chance."""
    push = p_push(r)
    nl, win = (float(r["p"]) + push, float(r["p"])) if p_field == "p" else (p_notlose(r), p_win(r))
    if selection_k != 1.0:
        nl = min(1.0, max(0.0, 1.0 - selection_k * (1.0 - nl)))
        win = max(0.0, nl - push)
    return nl, win


def slip_maths_v6(legs, p_field="p_notlose", selection_k=1.0):
    """p_joint = product of each leg's not-lose chance (a refunded leg keeps the slip alive); fair_joint =
    product of p_mkt; total_odds = full-win payout; avg_return = exact product of (win * odds + p_push), no
    bonus. p_field "p_notlose" (default) reads p_notlose / p_win; "p" reads the blended WIN chance p from
    build_top (decision 44: win = p, not-lose = p + p_push). Callers pick it with MATHS_P_FIELD.get(kind, "p_notlose").
    selection_k (decision 46, from selection_k_of(maps, kind)) corrects each leg's chance for selection bias
    via leg_chances; it does not change any ranking. The k used is recorded as "selection_k".

    Multi-bet bonus (tools/sportybet_bonus): bonus_rate / bonus_multiplier are for the slip as booked
    (every leg winning). avg_return_with_bonus = avg_return * bonus_multiplier. Exact when no leg can be
    refunded. With refunds it is an approximation: a refunded leg settles at odds 1.0, which does not
    qualify, so the real bonus on that outcome is smaller (fewer qualifying legs, smaller product); the
    figure applies the full-slip multiplier to the refund outcomes too and so slightly overstates."""
    if p_field not in ("p_notlose", "p"):
        raise ValueError(f"p_field must be 'p_notlose' or 'p', not {p_field!r}")
    if not legs:
        return {"p_joint": None, "fair_joint": None, "total_odds": None, "avg_return": None,
                "maths_source": "engine-v6", "n_push_legs": 0, "bonus_rate": 0.0, "bonus_multiplier": 1.0,
                "payout_with_bonus": None, "avg_return_with_bonus": None, "p_field": p_field,
                "selection_k": float(selection_k)}
    pj = fj = to = ar = 1.0
    for r in legs:
        nl, win = leg_chances(r, p_field, float(selection_k))
        pj *= nl
        fj *= float(r["p_mkt"])
        to *= float(r["odds"])
        ar *= win * float(r["odds"]) + p_push(r)
    bl = [{"odds": float(r["odds"]), "tournament": r.get("tournament")} for r in legs]
    rate, mult = sportybet_bonus.bonus_rate(bl), sportybet_bonus.bonus_multiplier(bl)
    return {"p_joint": pj, "fair_joint": fj, "total_odds": to, "avg_return": ar,
            "maths_source": "engine-v6", "n_push_legs": sum(1 for r in legs if p_push(r) > 0),
            "bonus_rate": rate, "bonus_multiplier": mult, "payout_with_bonus": to * mult,
            "avg_return_with_bonus": ar * mult, "p_field": p_field, "selection_k": float(selection_k)}


def honest_note(maths):
    """Decision 24 sentence for a slip's meta; '' for an empty slip. Quotes the with-bonus figures when the
    slip earns a multi-bet bonus."""
    if not maths or not maths.get("p_joint"):
        return ""
    if maths.get("bonus_rate"):
        pays = maths["payout_with_bonus"]
        ret = (f"average return {maths['avg_return_with_bonus'] - 1:+.0%} of the stake with the "
               f"{maths['bonus_rate']:.0%} multi-bet bonus ({maths['avg_return'] - 1:+.0%} without)")
    else:
        pays, ret = maths["total_odds"], f"average return {maths['avg_return'] - 1:+.0%} of the stake"
    s = f"pays ~{pays:.1f}x · wins about 1 day in {max(1, round(1 / maths['p_joint']))} · {ret}"
    if maths.get("n_push_legs"):
        s += " · a refunded leg counts as odds 1.0, so a refund shortens the payout"
    return s
