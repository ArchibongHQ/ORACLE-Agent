"""[2026-10-09 W2] Scoreline grid, market probabilities and fair prices (spec §4-§5).

Plain English: for each family's expected goals this builds the table of every
score from 0-0 to 10-10 (the "grid"), reads each market's win / refund chance
off it, and compares that with the bookmaker's price after the margin is taken
out (the "fair" probability). Every selectable market of the method universe
(spec §4.8) is scored here, in the spec's canonical order, which is also the
final within-fixture tie-break.

Arithmetic mirrors ``session_scripts/myindep.py`` op for op (numpy masks,
``tril``/``triu``/``trace``) so the reference profile reproduces
``myindep.json`` exactly; see ``ORACLE_METHOD.md`` §11.6.
"""
from __future__ import annotations

import math
import numpy as np

from .directive import METHOD_PARAMS
from .source_families import RECENT, RESULTS_ONLY, SEASON, num

_G = METHOD_PARAMS["grid"]
_GATES = METHOD_PARAMS["gates"]
_CORN = METHOD_PARAMS["corners"]
_LADDER = METHOD_PARAMS["ah_ladder"]
_BLEND = METHOD_PARAMS["families"]["season_ou_rate_blend"]
EPS = 1e-9

N = _G["max_goals"] + 1
KS = np.arange(N)
LGF = np.array([math.lgamma(k + 1) for k in KS])
TOT = np.add.outer(KS, KS)
DIF = np.subtract.outer(KS, KS)


# ── grid (spec §4.1-§4.2) ────────────────────────────────────────────────────
def pois(lam):
    lam = max(lam, 1e-6)
    return np.exp(-lam + KS * math.log(lam) - LGF)


def grid(lh, la, rho):
    g = np.outer(pois(lh), pois(la))
    g[0, 0] *= 1 - lh * la * rho
    g[0, 1] *= 1 + lh * rho
    g[1, 0] *= 1 + la * rho
    g[1, 1] *= 1 - rho
    return g / g.sum()


def family_grids(lh, la, rho, sh):
    """(full time, first half, second half) grids for one family."""
    return (grid(lh, la, rho), grid(lh * sh, la * sh, rho), grid(lh * (1 - sh), la * (1 - sh), rho))


def p_side(g, side):
    return np.tril(g, -1).sum() if side == "home" else np.triu(g, 1).sum()


# ── event functions (spec §4.3-§4.5): fn(G, F, S) -> (W, Q) ──────────────────
def _over(L):
    whole = L == int(L)
    return lambda g, F, S: (g[TOT > L].sum(), g[TOT == L].sum() if whole else 0.0)


def _under(L):
    whole = L == int(L)
    return lambda g, F, S: (g[TOT < L].sum(), g[TOT == L].sum() if whole else 0.0)


def _team_over(side, L):
    ax = 1 if side == "home" else 0          # home goals are rows (i), away columns (j)
    return lambda g, F, S: (g.sum(axis=ax)[KS > L].sum(), 0.0)


def _team_under(side, L):
    ax = 1 if side == "home" else 0
    return lambda g, F, S: (g.sum(axis=ax)[KS < L].sum(), 0.0)


def _ah_whole(g, side, h):
    """W, Q for ``side`` receiving handicap ``h`` (whole or half line)."""
    adj = (DIF + h) if side == "home" else (-DIF + h)
    return g[adj > EPS].sum(), g[abs(adj) <= EPS].sum()


def ah_wq(g, side, h):
    """Any line; a quarter line splits the stake at h -/+ 0.25 (spec §4.4)."""
    if abs((abs(h) % 0.5) - 0.25) < EPS:
        w1, q1 = _ah_whole(g, side, h - 0.25)
        w2, q2 = _ah_whole(g, side, h + 0.25)
        return (w1 + w2) / 2, (q1 + q2) / 2
    return _ah_whole(g, side, h)


def _hoo(g, F, S):
    return p_side(g, "home") + g[(TOT > 2.5) & (DIF <= 0)].sum(), 0


def _aoo(g, F, S):
    return p_side(g, "away") + g[(TOT > 2.5) & (DIF >= 0)].sum(), 0


def _doo(g, F, S):
    return np.trace(g) + g[(TOT > 2.5) & (DIF != 0)].sum(), 0


def _no_of(fn):
    return lambda g, F, S: (1 - fn(g, F, S)[0], 0)


_BTTS_YES = lambda g, F, S: (g[1:, 1:].sum(), 0)  # noqa: E731

# ── the universe (spec §4.8), canonical order ────────────────────────────────
#: (id, cat, side, class, (feed name, specifier, selection, partner|3WAY|DC), fn, goal-bounds alt)
_REF_ROWS: list[tuple] = []
for _L in (1.5, 2.0, 2.5, 3.0):
    _ls = f"{_L:g}"
    _REF_ROWS.append((f"ou_o{_ls.replace('.', '')}", "Over/Under", f"Over {_ls}", "G",
                      ("Over/Under", f"total={_ls}", f"Over {_ls}", f"Under {_ls}"), _over(_L),
                      {1.5: ("Goal Bounds", "", "2-5+", "0-1"),
                       2.5: ("Goal Bounds", "", "3-5+", "0-2")}.get(_L)))
_REF_ROWS += [
    ("orh25", "Home Team Or Over", "Home or Over 2.5", "G", ("Home Team Or Over X.5", "total=2.5", "Yes", "No"), _hoo, None),
    ("ora25", "Away Team Or Over", "Away or Over 2.5", "G", ("Away Team Or Over X.5", "total=2.5", "Yes", "No"), _aoo, None),
    ("weh_h", "Home To Win Either Half", "Yes", "R", ("Home To Win Either Half", "", "Yes", "No"),
     lambda g, F, S: (1 - (1 - p_side(F, "home")) * (1 - p_side(S, "home")), 0), None),
    ("weh_a", "Away To Win Either Half", "Yes", "R", ("Away To Win Either Half", "", "Yes", "No"),
     lambda g, F, S: (1 - (1 - p_side(F, "away")) * (1 - p_side(S, "away")), 0), None),
    ("bhu15_no", "Both Halves Under 1.5", "No", "G", ("Both Halves Under X.5", "total=1.5", "No", "Yes"),
     lambda g, F, S: (1 - F[TOT <= 1].sum() * S[TOT <= 1].sum(), 0), None),
    ("dnb_h", "Draw No Bet", "Home", "R", ("Draw No Bet", "", "Home", "Away"),
     lambda g, F, S: (p_side(g, "home"), np.trace(g)), None),
    ("dnb_a", "Draw No Bet", "Away", "R", ("Draw No Bet", "", "Away", "Home"),
     lambda g, F, S: (p_side(g, "away"), np.trace(g)), None),
    ("x12_h", "1X2", "Home", "R", ("1X2", "", "Home", "3WAY"), lambda g, F, S: (p_side(g, "home"), 0), None),
    ("x12_d", "1X2", "Draw", "R", ("1X2", "", "Draw", "3WAY"), lambda g, F, S: (np.trace(g), 0), None),
    ("dc_1x", "Double Chance", "Home or Draw", "R", ("Double Chance", "", "Home or Draw", "DC"),
     lambda g, F, S: (1 - p_side(g, "away"), 0), None),
    ("dc_x2", "Double Chance", "Draw or Away", "R", ("Double Chance", "", "Draw or Away", "DC"),
     lambda g, F, S: (1 - p_side(g, "home"), 0), None),
    ("dc_12", "Double Chance", "Home or Away", "R", ("Double Chance", "", "Home or Away", "DC"),
     lambda g, F, S: (1 - np.trace(g), 0), None),
    ("sh_d", "2nd Half - 1X2", "Draw", "R", ("2nd Half - 1X2", "", "Draw", "3WAY"),
     lambda g, F, S: (np.trace(S), 0), None),
    ("shdc_12", "2nd Half - Double Chance", "Home or Away", "R", ("2nd Half - Double Chance", "", "Home or Away", "DC"),
     lambda g, F, S: (1 - np.trace(S), 0), None),
]
_EXTRA_ROWS: list[tuple] = [
    ("ou_o35", "Over/Under", "Over 3.5", "G", ("Over/Under", "total=3.5", "Over 3.5", "Under 3.5"), _over(3.5), None),
    ("shdc_1x", "2nd Half - Double Chance", "Home or Draw", "R", ("2nd Half - Double Chance", "", "Home or Draw", "DC"),
     lambda g, F, S: (1 - p_side(S, "away"), 0), None),
    ("shdc_x2", "2nd Half - Double Chance", "Draw or Away", "R", ("2nd Half - Double Chance", "", "Draw or Away", "DC"),
     lambda g, F, S: (1 - p_side(S, "home"), 0), None),
]
for _side, _cat in (("home", "Home O/U"), ("away", "Away O/U")):
    for _L in (1.5, 2.5, 3.5):
        _EXTRA_ROWS.append((f"tt{_side[0]}_o{_L:g}".replace(".", ""), _cat, f"Over {_L:g}", "G",
                            (_cat, f"total={_L:g}", f"Over {_L:g}", f"Under {_L:g}"), _team_over(_side, _L), None))
_EXTRA_ROWS += [
    ("tth_o05", "Home O/U", "Over 0.5", "G", ("Home O/U", "total=0.5", "Over 0.5", "Under 0.5"),
     _team_over("home", 0.5), ("Goal Bounds - Home", "", "1-3+", "0")),
    ("tta_o05", "Away O/U", "Over 0.5", "G", ("Away O/U", "total=0.5", "Over 0.5", "Under 0.5"),
     _team_over("away", 0.5), ("Goal Bounds - Away", "", "1-3+", "0")),
]
CORNERS_ROW = ("cor75", "Corners - Over/Under", f"Over {_CORN['line']:g}", "C",
               ("Corners - Over/Under", f"total={_CORN['line']:g}", f"Over {_CORN['line']:g}",
                f"Under {_CORN['line']:g}"), None, None)
_RESTRICTED_ROWS: list[tuple] = []
for _L in (1.5, 2.0, 2.5, 3.0, 3.5):
    _ls = f"{_L:g}"
    _RESTRICTED_ROWS.append((f"ou_u{_ls.replace('.', '')}", "Over/Under", f"Under {_ls}", "G",
                             ("Over/Under", f"total={_ls}", f"Under {_ls}", f"Over {_ls}"), _under(_L), None))
for _side, _cat in (("home", "Home O/U"), ("away", "Away O/U")):
    for _L in (0.5, 1.5, 2.5, 3.5):
        _RESTRICTED_ROWS.append((f"tt{_side[0]}_u{_L:g}".replace(".", ""), _cat, f"Under {_L:g}", "G",
                                 (_cat, f"total={_L:g}", f"Under {_L:g}", f"Over {_L:g}"), _team_under(_side, _L), None))
_RESTRICTED_ROWS += [
    ("btts_no", "GG/NG", "No", "G", ("GG/NG", "", "No", "Yes"), _no_of(_BTTS_YES), None),
    ("orh25_no", "Home Team Or Over", "Home or Over 2.5 - No", "G", ("Home Team Or Over X.5", "total=2.5", "No", "Yes"),
     _no_of(_hoo), None),
    ("ora25_no", "Away Team Or Over", "Away or Over 2.5 - No", "G", ("Away Team Or Over X.5", "total=2.5", "No", "Yes"),
     _no_of(_aoo), None),
    ("ord25_no", "Draw Or Over", "Draw or Over 2.5 - No", "G", ("Draw Or Over X.5", "total=2.5", "No", "Yes"),
     _no_of(_doo), None),
]


def hcp_label(side: str, h: float) -> str:
    """Feed label of a ``Handicap`` outcome: ``Home (-1.0)``, ``Away (+0.5)``, ``Home (0)``,
    ``Home (+0.25)``. Whole/half lines keep the feed's one-decimal spelling; quarter
    lines are printed exactly (``:+.1f`` would round 0.25 to "+0.2")."""
    if not h:
        return f"{side.title()} (0)"
    return f"{side.title()} ({h:+.1f})" if (2 * h) % 1 == 0 else f"{side.title()} ({h:+g})"


def fmt_hcp(x: float) -> str:
    """Spec §4.4 display: '0', '+%g' for x > 0, '%g' for x < 0."""
    if x == 0:
        return "0"
    return f"+{x:g}" if x > 0 else f"{x:g}"


# ── fair prices (spec §5) ────────────────────────────────────────────────────
def market_book(ev: dict) -> dict:
    """``{(name, specifier or ''): {desc: odds or None}}``; last occurrence wins."""
    return {(m.get("name"), str(m.get("specifier") or "")): {x.get("desc"): num(x.get("odds")) or None
                                                            for x in m.get("outcomes") or []}
            for m in (ev.get("odds") or {}).get("allMarkets") or []}


def fair_of(am: dict, name: str, spec: str, sel: str, partner: str) -> tuple[float | None, float | None, str]:
    """``(fair, odds, method)``: two-way, proportional 3-way, or DC sum-2."""
    o = am.get((name, spec))
    if not o or not o.get(sel):
        return None, None, ""
    if partner in ("DC", "3WAY"):
        vals = [v for v in o.values() if v]
        if len(vals) < 3:
            return None, o[sel], ""
        inv = sum(1 / v for v in vals)
        return ((2 if partner == "DC" else 1) * (1 / o[sel]) / inv), o[sel], ("sum2" if partner == "DC" else "three_way")
    if not o.get(partner):
        return None, o[sel], ""
    a, b = 1 / o[sel], 1 / o[partner]
    return a / (a + b), o[sel], "two_way"


def ladder_rung(ladder: dict, key: str) -> dict:
    return ladder.get(key) or ladder.get(key + ".0") or {}


def ladder_keys(ladder: dict) -> list[tuple[float, str]]:
    """Distinct ladder keys as ``(value, feed string)`` ascending; on a duplicate
    value ("1" and "1.0") the exact ``%g`` spelling wins (spec §5.4)."""
    out: dict[float, str] = {}
    for k in ladder:
        v = num(k)
        if v is None:
            continue
        if v not in out or k == f"{v:g}":
            out[v] = k
    return sorted(out.items())


def ah_sign_proof(ev: dict) -> dict:
    """Spec §5.4 checks (1) label identity and (3) monotonicity for one fixture.
    ``{"label_ok", "monotone_ok", "detail"}``; (2) DNB anchor is informational."""
    ladder = (ev.get("odds") or {}).get("ahLadder") or {}
    am = market_book(ev)
    bad = []
    for v, k in ladder_keys(ladder):
        mk = am.get(("Handicap", f"hcp={k}"))
        if not mk:
            continue
        rung = ladder[k]
        if (mk.get(hcp_label("home", v)) != num(rung.get("home"))
                or mk.get(hcp_label("away", -v)) != num(rung.get("away"))):
            bad.append(f"label hcp={k}")
    rows = [(num(ladder[k].get("home")), num(ladder[k].get("away"))) for _, k in ladder_keys(ladder)]
    mono = all((a[0] is None or b[0] is None or b[0] <= a[0]) and (a[1] is None or b[1] is None or b[1] >= a[1])
               for a, b in zip(rows, rows[1:]))
    return {"label_ok": not bad, "monotone_ok": mono,
            "detail": "; ".join(bad) + ("" if mono else "; ladder not monotone")}


# ── universe per profile ─────────────────────────────────────────────────────
def universe(ev: dict, *, reference: bool) -> list[dict]:
    """Market rows for one fixture in canonical order (spec §4.8 / §13.1)."""
    def row(t, restricted=False):
        mid, cat, side, cls, src, fn, gb = t
        return dict(id=mid, cat=cat, side=side, cls=cls, src=src, fn=fn, gb=None if reference else gb,
                    restricted=restricted)

    rows = [row(t) for t in _REF_ROWS]
    ladder = (ev.get("odds") or {}).get("ahLadder") or {}
    if reference:
        for k, side in (("1", "home"), ("-1", "away")):
            v = 1.0
            rows.append(dict(id=f"ah_{side[0]}_{k}", cat="Asian Handicap", side=f"{side.title()} (+1)", cls="R",
                             src=("ahLadder", k, side, "away" if side == "home" else "home"),
                             fn=(lambda s, h: lambda g, F, S: _ah_whole(g, s, h))(side, v), gb=None,
                             restricted=False, rung=ladder_rung(ladder, k)))
        return rows
    rows += [row(t) for t in _EXTRA_ROWS] + [row(CORNERS_ROW)]
    keys = ladder_keys(ladder)
    lo, hi = _LADDER["min"], _LADDER["max"]
    for v, k in keys:
        if lo <= v <= hi:
            rows.append(dict(id=f"ah_h_{k}", cat="Asian Handicap", side=f"Home ({fmt_hcp(v)})", cls="R",
                             src=("ahLadder", k, "home", "away"), gb=None, restricted=False, rung=ladder[k],
                             fn=(lambda h: lambda g, F, S: ah_wq(g, "home", h))(v)))
    for v, k in sorted(keys, key=lambda vk: -vk[0]):
        if lo <= -v <= hi:
            rows.append(dict(id=f"ah_a_{k}", cat="Asian Handicap", side=f"Away ({fmt_hcp(-v)})", cls="R",
                             src=("ahLadder", k, "away", "home"), gb=None, restricted=False, rung=ladder[k],
                             fn=(lambda h: lambda g, F, S: ah_wq(g, "away", h))(-v + 0.0)))
    rows += [row(t, restricted=True) for t in _RESTRICTED_ROWS]
    return rows


def price_row(am: dict, r: dict) -> dict | None:
    """Fair, booked odds and booking triple for one universe row, or None when
    fair is undefined / zero or the selection is unpriced (spec §4.9(1), §5)."""
    name, spec, sel, partner = r["src"]
    if name == "ahLadder":
        rung = r.get("rung") or {}
        o, oo = num(rung.get(sel)) or None, num(rung.get(partner)) or None
        if not o or not oo:
            return None
        return dict(fair=(1 / o) / (1 / o + 1 / oo), odds=o, fair_method="ah_ladder",
                    market_name="ahLadder", specifier=spec, selection_desc=sel,
                    book_as=dict(market_name="Handicap", specifier=f"hcp={spec}",
                                 selection_desc=hcp_label(sel, float(spec) if sel == "home" else -float(spec)),
                                 odds=o))
    fair, o, method = fair_of(am, name, spec, sel, partner)
    book = dict(market_name=name, specifier=spec, selection_desc=sel, odds=o)
    if r.get("gb"):
        gname, gspec, gsel, gpartner = r["gb"]
        gbk = am.get((gname, gspec)) or {}
        o_gb = gbk.get(gsel)
        if fair is None and o_gb and gbk.get(gpartner):
            a, b = 1 / o_gb, 1 / gbk[gpartner]
            fair, method = a / (a + b), "goal_bounds_complement"
        if o_gb and (not o or o_gb > o):
            o, book = o_gb, dict(market_name=gname, specifier=gspec, selection_desc=gsel, odds=o_gb)
    if not fair or not o:
        return None
    return dict(fair=fair, odds=o, fair_method=method, market_name=name, specifier=spec,
                selection_desc=sel, book_as=book)


# ── corners (spec §4.6) ──────────────────────────────────────────────────────
def corner_families(ev: dict) -> dict:
    st = ev.get("stats") or {}
    rc, rca = st.get("recentCorners") or {}, st.get("recentCornersAgainst") or {}
    vals = [num(rc.get("home")), num(rc.get("away")), num(rca.get("home")), num(rca.get("away"))]
    if None in vals:
        return {}
    lo, hi = _CORN["lambda_clamp"]
    clamp = lambda x: min(hi, max(lo, x))  # noqa: E731
    ch, ca = clamp((vals[0] + vals[3]) / 2), clamp((vals[1] + vals[2]) / 2)
    fams = {RECENT: dict(lc=ch + ca, w=METHOD_PARAMS["families"]["recent_weight"])}
    pv = st.get("possessionValue") or {}
    sh_, sa_ = num((pv.get("home") or {}).get("corners_avg")), num((pv.get("away") or {}).get("corners_avg"))
    if sh_ is not None and sa_ is not None:
        fams[SEASON] = dict(lc=sh_ + sa_, w=1.0)
    return fams if len(fams) >= 2 else {}


def corner_over_p(lc: float, line: float) -> float:
    lc = max(lc, 1e-6)
    return 1 - sum(math.exp(-lc + c * math.log(lc) - math.lgamma(c + 1)) for c in range(int(math.floor(line)) + 1))


# ── scoring (spec §4.7, §4.9) ────────────────────────────────────────────────
def score_fixture(ev: dict, fams: dict, grids: dict, *, reference: bool) -> list[dict]:
    """Every admitted candidate for one fixture, in canonical order, with raw
    (pre-de-bias) combined p, push and per-family conditional p."""
    am = market_book(ev)
    out = []
    corner_fams = None
    for r in universe(ev, reference=reference):
        price = price_row(am, r)
        if price is None:
            continue
        o = price["odds"]
        if o < _GATES["odds_min"] or o > _GATES["odds_max"]:
            continue
        per: dict[str, tuple] = {}
        wts: dict[str, float] = {}
        if r["cls"] == "C":
            if corner_fams is None:
                corner_fams = corner_families(ev)
            line = _CORN["line"]
            for k, v in corner_fams.items():
                w = corner_over_p(v["lc"], line)
                per[k], wts[k] = (w, w, 0.0), v["w"]
            if len(per) < _GATES["candidate_min_applicable"]:
                continue
        else:
            goals = r["cls"] != "R"
            for k, (g, F, S) in grids.items():
                if k in RESULTS_ONLY and goals:
                    continue
                w, q = r["fn"](g, F, S)
                pc = w / (1 - q) if q < _G["push_cap"] else 0
                if k == SEASON and r["cat"] == "Over/Under":
                    words = r["side"].split()
                    line = float(words[1])
                    rate = fams[SEASON]["rates"].get(line)
                    if rate is not None:
                        pc = (1 - _BLEND) * pc + _BLEND * (rate if words[0] == "Over" else 1 - rate)
                per[k], wts[k] = (pc, w, q), fams[k]["w"]
            if sum(1 for k in per if wts[k] > 0) < _GATES["candidate_min_applicable"]:
                continue
        voting = [k for k in per if wts[k] > 0]
        wsum = sum(wts[k] for k in voting)
        p_raw = sum(per[k][0] * wts[k] for k in voting) / wsum
        push = sum(per[k][2] * wts[k] for k in voting) / wsum
        out.append(dict(market_id=r["id"], cat=r["cat"], side=r["side"], cls=r["cls"], goals=r["cls"] != "R",
                        restricted=r["restricted"], type_key=f"{r['cat']} {r['side']}",
                        cap_type=("Asian Handicap" if r["cat"] == "Asian Handicap"
                                  else f"{r['src'][0]}|{r['src'][1]}"),
                        **price, p_raw=p_raw, push=push,
                        per_raw={k: v[0] for k, v in per.items()}, app=list(per)))
        if r["src"][0] == "ahLadder":
            k = float(r["src"][1])
            out[-1].update(ah_side=r["src"][2], ah_line=(k if r["src"][2] == "home" else -k) + 0.0,
                           src_key=r["src"][1])
    return out


__all__ = ["grid", "family_grids", "p_side", "ah_wq", "fair_of", "market_book", "universe", "price_row",
           "score_fixture", "ah_sign_proof", "fmt_hcp", "hcp_label", "ladder_keys", "corner_families", "corner_over_p"]
