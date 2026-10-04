"""ORACLE independent slate analysis — market pricers (2026-09-27).

Maps the sidecar's own market catalog (id + specifier + outcome descriptions)
onto the joint scoreline / corner / card distributions produced by
oracle_indep_model, so each candidate carries a model probability that comes
from the same underlying lambdas as every other candidate on the fixture.

Only markets whose settlement rules are unambiguous are priced. Everything else
is reported as unsupported rather than guessed.
"""
from __future__ import annotations

from typing import Any

from .oracle_indep_model import (
    Grid,
    btts,
    clean_sheet,
    clamp,
    hcp2,
    hcp3,
    poisson_pmf,
    res,
    team_ou,
    tot_ou,
    win_to_nil,
)

HOME, DRAW, AWAY = 0, 1, 2
RN = {0: "home", 1: "draw", 2: "away"}


def spec_map(spec: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (spec or "").split("|"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _f(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _ah_line(d: dict, line: float | None) -> float | None:
    """The handicap to price a two-way Asian handicap market against.

    [P1 §1.4 bug 1 — "AH is never priced".] For markets 16 / 66 / 88 the
    sidecar carries the handicap in the `hcp` field as `home:away`, e.g.
    `hcp=-0.5:0.5`. The pricers were reading `spec["total"]` — the GOALS line —
    so `line` was None for every AH market and the pricer returned None. The
    market was silently UNPRICED: no candidate, no audit note, no error.

    Plain English: an AH line says how many goals one side gives away. Read the
    wrong field and you have no number at all, so the engine quietly drops the
    market instead of pricing it wrongly — which is the worse failure, because
    a wrong price looks like a finding.

    [P1 follow-up 2026-10-04] The first fix assumed a `home:away` form
    (`hcp=-0.5:0.5`) that the sidecar never emits, so it still priced 0 of the
    1,098 AH markets on the 2026-10-02 golden day. The REAL specifier for
    16/66/88 is a single signed number that is the HOME handicap: `hcp=-0.5`
    has outcomes "Home (-0.5)" / "Away (+0.5)", `hcp=0.5` has "Home (+0.5)" /
    "Away (-0.5)". The away leg is the mirror, which `hcp2(.., "away")` already
    settles. A colon form is the European 3-way handicap of markets 14/65/87
    (`hcp=0:1` = goals ADDED to each side) and is refused here rather than
    misread as an Asian line.

    Quarter lines (±0.25, ±0.75) split the stake across two lines; `hcp2`
    settles whole/half lines only, so they are refused (unpriced) rather than
    priced as a full win/loss. `total` is still honoured when present.
    """
    if line is not None:
        return line
    hc = d.get("hcp", "")
    if ":" in hc:
        return None
    v = _f(hc)
    if v is None or abs(v * 2 - round(v * 2)) > 1e-9:
        return None
    return v


# ---------------------------------------------------------------------------
# corner grid
# ---------------------------------------------------------------------------
def corner_grids(cm: dict, kmax: int = 22) -> tuple[list[list[float]], list[list[float]], list[list[float]]]:
    """Return (full-grid, 1H-grid, 2H-grid) over home x away corners."""
    ph = poisson_pmf(cm["lh"], kmax)
    pa = poisson_pmf(cm["la"], kmax)
    full = [[ph[i] * pa[j] for j in range(kmax + 1)] for i in range(kmax + 1)]
    h1 = poisson_pmf(cm["lh"] * 0.46, kmax)
    a1 = poisson_pmf(cm["la"] * 0.46, kmax)
    g1 = [[h1[i] * a1[j] for j in range(kmax + 1)] for i in range(kmax + 1)]
    h2 = poisson_pmf(cm["lh"] * 0.54, kmax)
    a2 = poisson_pmf(cm["la"] * 0.54, kmax)
    g2 = [[h2[i] * a2[j] for j in range(kmax + 1)] for i in range(kmax + 1)]
    return full, g1, g2


def _cg_ou(g: list[list[float]], line: float, side: str) -> tuple[float, float]:
    """Corners over/under on a 2-D grid. side in {'total','home','away'}."""
    over = push = 0.0
    for i, row in enumerate(g):
        for j, p in enumerate(row):
            v = (i + j) if side == "total" else (i if side == "home" else j)
            if abs(line - round(line)) < 1e-9 and v == int(line):
                push += p
            elif v > line:
                over += p
    return over, push


def _cg_res(g: list[list[float]], outcome: str) -> float:
    tot = 0.0
    for i, row in enumerate(g):
        for j, p in enumerate(row):
            r = HOME if i > j else (DRAW if i == j else AWAY)
            if RN[r] == outcome.lower():
                tot += p
    return tot


def _range_p(start: float, end: float | None, t: int) -> bool:
    if end is None:
        return t >= start
    return start <= t <= end


def parse_range(label: str) -> tuple[float, float | None] | None:
    """'3-4' -> (3,4); '7+' -> (7,None); '0-2' -> (0,2)."""
    s = (label or "").strip()
    if s.endswith("+"):
        v = _f(s[:-1])
        return (v, None) if v is not None else None
    if "-" in s:
        a, _, b = s.partition("-")
        fa, fb = _f(a), _f(b)
        if fa is not None and fb is not None:
            return (fa, fb)
    return None


# ---------------------------------------------------------------------------
# pricing helpers
# ---------------------------------------------------------------------------
def _ou_dict(descs, over: float, under: float, push: float) -> dict:
    out: dict[str, tuple[float, float]] = {}
    for desc in descs:
        dl = desc.strip().lower()
        if dl.startswith("over"):
            out[desc] = (over, push)
        elif dl.startswith("under"):
            out[desc] = (under, push)
    return out


def _side_dict(descs, homes: float, aways: float, push: float = 0.0) -> dict:
    out: dict[str, tuple[float, float]] = {}
    for desc in descs:
        dl = desc.strip().lower()
        if dl.startswith("home"):
            out[desc] = (homes, push)
        elif dl.startswith("away"):
            out[desc] = (aways, push)
    return out


def _yes_no(descs, yes: float) -> dict:
    no = max(0.0, 1.0 - yes)
    out = {}
    for d in descs:
        out[d] = (yes, 0.0) if d.strip().lower().startswith("y") else (no, 0.0)
    return out


def _match_dict(descs, probs: dict[str, float]) -> dict:
    """Match outcome descriptions onto probabilities by longest keyword match."""
    out: dict[str, tuple[float, float]] = {}
    for desc in descs:
        dl = desc.strip().lower()
        best = None
        for key in probs:
            if dl == key or dl.startswith(key) or key in dl:
                if best is None or len(key) > len(best):
                    best = key
        if best is not None:
            out[desc] = (probs[best], 0.0)
    return out


def _res_dict(descs, triple: tuple[float, float, float]) -> dict:
    return _match_dict(descs, {"home": triple[0], "draw": triple[1], "away": triple[2]})


def _grid_odds(grid: dict, lo: int, hi: int | None, idx: int) -> float:
    tot = 0.0
    for k, p in grid.items():
        v = k[idx]
        if hi is None:
            if v >= lo:
                tot += p
        elif lo <= v <= hi:
            tot += p
    return tot


def _result_of(grid: dict) -> tuple[float, float, float]:
    r = res(grid)
    return r[0], r[1], r[2]


MULTISCORE_BUCKETS = {
    "0:1, 0:2 or 0:3": lambda i, j: i == 0 and 1 <= j <= 3,
    "0:4, 0:5 or 0:6": lambda i, j: i == 0 and 4 <= j <= 6,
    "1:0, 2:0 or 3:0": lambda i, j: j == 0 and 1 <= i <= 3,
    "1:2, 1:3 or 1:4": lambda i, j: i == 1 and 2 <= j <= 4,
    "2:1, 3:1 or 4:1": lambda i, j: j == 1 and 2 <= i <= 4,
    "2:3, 2:4, 3:4 or 1:5": lambda i, j: (i == 2 and 3 <= j <= 4) or (i == 3 and j == 4) or (i == 1 and j == 5),
    "3:2, 4:2, 4:3 or 5:1": lambda i, j: (j == 2 and 3 <= i <= 4) or (i == 4 and j == 3) or (i == 5 and j == 1),
    "4:0, 5:0 or 6:0": lambda i, j: j == 0 and 4 <= i <= 6,
    "Draw": lambda i, j: i == j,
}


# ---------------------------------------------------------------------------
# goals-family pricers (all off the single joint grid)
# ---------------------------------------------------------------------------
def price_goal_market(mid: str, spec: str | None, descs, g: Grid) -> dict | None:
    d = spec_map(spec)
    line = _f(d.get("total")) if "total" in d else None
    ft, h1g, h2g = g.ft, g.h1, g.h2

    if mid == "1":
        return _res_dict(descs, _result_of(ft))
    if mid == "10":
        h, dr, a = _result_of(ft)
        return _match_dict(descs, {"home or draw": h + dr, "home or away": h + a, "draw or away": dr + a})
    if mid == "11":
        h, dr, a = _result_of(ft)
        return _match_dict(descs, {"home": h / (h + a), "away": a / (h + a)}) if (h + a) > 0 else None
    if mid == "12":
        h, dr, a = _result_of(ft)
        return _match_dict(descs, {"draw": dr / (dr + a), "away": a / (dr + a)}) if (dr + a) > 0 else None
    if mid == "13":
        h, dr, a = _result_of(ft)
        return _match_dict(descs, {"home": h / (h + dr), "draw": dr / (h + dr)}) if (h + dr) > 0 else None
    if mid == "14":
        hc = d.get("hcp", "")
        if ":" not in hc:
            return None
        hs, _, as_ = hc.partition(":")
        hh, aa = _f(hs), _f(as_)
        if hh is None or aa is None:
            return None
        return _res_dict(descs, hcp3(ft, hh, aa))
    if mid == "16":
        ah = _ah_line(d, line)
        if ah is None:
            return None
        hw, push = hcp2(ft, ah, "home")
        aw, _ = hcp2(ft, ah, "away")
        return _side_dict(descs, hw, aw, push)
    if mid == "15":
        out: dict[str, tuple[float, float]] = {}
        for desc in descs:
            dl = desc.lower().replace(" ", "")
            val = 0.0
            for (i, j), p in ft.items():
                m = i - j
                if dl == "draw" and m == 0:
                    val += p
                elif dl.startswith("homeby"):
                    k = 3 if dl.endswith("3+") else int(dl[-1])
                    if (k == 3 and m >= 3) or (k < 3 and m == k):
                        val += p
                elif dl.startswith("awayby"):
                    k = 3 if dl.endswith("3+") else int(dl[-1])
                    if (k == 3 and -m >= 3) or (k < 3 and -m == k):
                        val += p
            out[desc] = (val, 0.0)
        return out
    if mid in ("18", "19", "20", "68", "69", "70", "90", "91", "92"):
        grid = {"18": ft, "68": h1g, "90": h2g, "19": ft, "69": h1g, "91": h2g,
                "20": ft, "70": h1g, "92": h2g}[mid]
        team = None
        if mid in ("19", "69", "91"):
            team = 0
        if mid in ("20", "70", "92"):
            team = 1
        if line is None:
            return None
        o, u, p = tot_ou(grid, line) if team is None else team_ou(grid, team, line)
        return _ou_dict(descs, o, u, p)
    if mid in ("23", "24"):
        idx = 0 if mid == "23" else 1
        out = {}
        for desc in descs:
            rng = parse_range(desc)
            if rng is None:
                continue
            out[desc] = (_grid_odds(ft, int(rng[0]), int(rng[1]) if rng[1] is not None else None, idx), 0.0)
        return out or None
    if mid == "26":
        odd = sum(p for (i, j), p in ft.items() if (i + j) % 2 == 1)
        return _match_dict(descs, {"odd": odd, "even": 1 - odd})
    if mid in ("27", "28", "74", "94"):
        grid = {"27": ft, "28": ft, "74": h1g, "94": h2g}[mid]
        idx = 1 if mid == "28" else 0
        if mid in ("74", "94"):
            odd = sum(p for (i, j), p in grid.items() if (i + j) % 2 == 1)
        else:
            odd = sum(p for k, p in grid.items() if k[idx] % 2 == 1)
        return _match_dict(descs, {"odd": odd, "even": 1 - odd})
    if mid in ("29", "75", "95"):
        grid = {"29": ft, "75": h1g, "95": h2g}[mid]
        yes, no = btts(grid)
        return _match_dict(descs, {"yes": yes, "no": no})
    if mid == "30":
        m = {
            "both teams": sum(p for (i, j), p in ft.items() if i and j),
            "only home": sum(p for (i, j), p in ft.items() if i and not j),
            "only away": sum(p for (i, j), p in ft.items() if j and not i),
            "none": sum(p for (i, j), p in ft.items() if not i and not j),
        }
        return _match_dict(descs, m)
    if mid in ("31", "76"):
        return _yes_no(descs, clean_sheet(h1g if mid == "76" else ft, "home"))
    if mid in ("32", "77"):
        return _yes_no(descs, clean_sheet(h1g if mid == "77" else ft, "away"))
    if mid == "33":
        return _yes_no(descs, win_to_nil(ft, "home"))
    if mid == "34":
        return _yes_no(descs, win_to_nil(ft, "away"))
    return None


def _cells_prob(g: Grid, fn) -> float:
    return sum(w for (h1, a1, h2, a2, w) in g.cells if fn(h1, a1, h2, a2))


def _half_hcp(mid: str, spec: str | None, descs, g: Grid) -> dict | None:
    d = spec_map(spec)
    line = _f(d.get("total")) if "total" in d else None
    if mid in ("65", "87"):
        hc = d.get("hcp", "")
        if ":" not in hc:
            return None
        hs, _, as_ = hc.partition(":")
        hh, aa = _f(hs), _f(as_)
        if hh is None or aa is None:
            return None
        return _res_dict(descs, hcp3(g.h1 if mid == "65" else g.h2, hh, aa))
    if mid in ("66", "88"):
        ah = _ah_line(d, line)
        if ah is None:
            return None
        grid = g.h1 if mid == "66" else g.h2
        hw, push = hcp2(grid, ah, "home")
        aw, _ = hcp2(grid, ah, "away")
        return _side_dict(descs, hw, aw, push)
    return None


def price_extra_market(mid: str, spec: str | None, descs, g: Grid) -> dict | None:
    """Half-split, HT/FT, combo, correct-score and multigoal pricers."""
    d = spec_map(spec)
    line = _f(d.get("total")) if "total" in d else None
    ft, h1g, h2g = g.ft, g.h1, g.h2

    if mid in ("60", "83"):
        return _res_dict(descs, _result_of(h1g if mid == "60" else h2g))
    if mid in ("63", "85"):
        h, dr, a = _result_of(h1g if mid == "63" else h2g)
        return _match_dict(descs, {"home or draw": h + dr, "home or away": h + a, "draw or away": dr + a})
    if mid in ("64", "86"):
        h, dr, a = _result_of(h1g if mid == "64" else h2g)
        return _match_dict(descs, {"home": h / (h + a), "away": a / (h + a)}) if (h + a) > 0 else None
    if mid in ("65", "66", "87", "88"):
        return _half_hcp(mid, spec, descs, g)
    if mid == "78":
        probs = {}
        for rname, r in (("home", 0), ("draw", 1), ("away", 2)):
            p_r = sum(p for (i, j), p in h1g.items() if (0 if i > j else (1 if i == j else 2)) == r)
            p_yes = sum(p for (i, j), p in h1g.items() if (0 if i > j else (1 if i == j else 2)) == r and i and j)
            probs[f"{rname} & yes"] = p_yes
            probs[f"{rname} & no"] = p_r - p_yes
        return _match_dict(descs, probs)
    if mid == "79":
        if line is None:
            return None
        probs = {}
        for rname, r in (("home", 0), ("draw", 1), ("away", 2)):
            for tag, cond in (("over", lambda i, j: (i + j) > line), ("under", lambda i, j: (i + j) < line)):
                probs[f"{rname} & {tag}"] = sum(
                    p for (i, j), p in h1g.items()
                    if (0 if i > j else (1 if i == j else 2)) == r and cond(i, j))
        return _match_dict(descs, probs)
    if mid == "47":
        return _match_dict(descs, {f"{RN[r1]}/{RN[r2]}": p for (r1, r2), p in g.htft.items()})
    if mid == "48":
        return _yes_no(descs, _cells_prob(g, lambda h1, a1, h2, a2: h1 > a1 and h2 > a2))
    if mid == "50":
        return _yes_no(descs, _cells_prob(g, lambda h1, a1, h2, a2: h1 > a1 or h2 > a2))
    if mid == "51":
        return _yes_no(descs, _cells_prob(g, lambda h1, a1, h2, a2: a1 > h1 or a2 > h2))
    if mid == "52":
        first = _cells_prob(g, lambda h1, a1, h2, a2: (h1 + a1) > (h2 + a2))
        second = _cells_prob(g, lambda h1, a1, h2, a2: (h2 + a2) > (h1 + a1))
        return _match_dict(descs, {"1st half": first, "2nd half": second,
                                   "equal": max(0.0, 1 - first - second)})
    if mid == "55":
        probs = {}
        for a_tag, a_cond in (("yes", True), ("no", False)):
            for b_tag, b_cond in (("yes", True), ("no", False)):
                probs[f"{a_tag}/{b_tag}"] = _cells_prob(
                    g, lambda h1, a1, h2, a2, ac=a_cond, bc=b_cond:
                    ((h1 >= 1 and a1 >= 1) == ac) and ((h2 >= 1 and a2 >= 1) == bc))
        return _match_dict(descs, probs)
    if mid == "56":
        return _yes_no(descs, _cells_prob(g, lambda h1, a1, h2, a2: h1 >= 1 and h2 >= 1))
    if mid == "57":
        return _yes_no(descs, _cells_prob(g, lambda h1, a1, h2, a2: a1 >= 1 and a2 >= 1))
    if mid == "45":
        named = {}
        for desc in descs:
            if ":" not in desc:
                continue
            hs, _, as_ = desc.partition(":")
            hh, aa = _f(hs), _f(as_)
            if hh is None or aa is None:
                continue
            named[desc] = ft.get((int(hh), int(aa)), 0.0)
        known = sum(named.values())
        out = {k: (v, 0.0) for k, v in named.items()}
        for desc in descs:
            if desc not in out:
                out[desc] = (max(0.0, 1.0 - known), 0.0)
        return out
    if mid in ("548", "549", "550", "552", "553"):
        idx = {"549": 0, "550": 1}.get(mid)
        grid = h2g if mid == "553" else (h1g if mid == "552" else ft)
        out = {}
        for desc in descs:
            if desc.strip().lower() in ("no goal", "no goals"):
                val = (grid.get((0, 0), 0.0) if idx is None
                       else sum(p for k, p in grid.items() if k[idx] == 0))
            else:
                rng = parse_range(desc)
                if rng is None:
                    continue
                if idx is None:
                    val = sum(p for (i, j), p in grid.items()
                              if (i + j) >= rng[0] and (rng[1] is None or (i + j) <= rng[1]))
                else:
                    val = sum(p for k, p in grid.items()
                              if k[idx] >= rng[0] and (rng[1] is None or k[idx] <= rng[1]))
            out[desc] = (val, 0.0)
        return out or None
    if mid == "551":
        out = {}
        for desc in descs:
            fn = MULTISCORE_BUCKETS.get(desc)
            if fn is not None:
                out[desc] = (sum(p for (i, j), p in ft.items() if fn(i, j)), 0.0)
        named = sum(v[0] for k, v in out.items())
        for desc in descs:
            if desc in ("Other Awaywin", "Other Homewin"):
                base = sum(p for (i, j), p in ft.items() if (j > i if desc == "Other Awaywin" else i > j))
                out[desc] = (max(0.0, base - named), 0.0)
        return out or None
    return None


COMBO_UNION = {
    "854": ("home", "over"),
    "855": ("home", "under"),
    "856": ("draw", "over"),
    "857": ("draw", "under"),
    "858": ("away", "over"),
    "859": ("away", "under"),
    "860": ("home", "gg"),
    "861": ("draw", "gg"),
    "862": ("away", "gg"),
}


def price_union_market(mid: str, spec: str | None, descs, g: Grid) -> dict | None:
    """Combo markets whose rule is 'result X or goals condition Y' (union)."""
    if mid not in COMBO_UNION:
        return None
    d = spec_map(spec)
    line = _f(d.get("total")) if "total" in d else None
    side, cond = COMBO_UNION[mid]
    if cond in ("over", "under") and line is None:
        return None
    hit = 0.0
    for (i, j), p in g.ft.items():
        r = "home" if i > j else ("draw" if i == j else "away")
        ok = r == side
        if not ok:
            if cond == "over":
                ok = (i + j) > line
            elif cond == "under":
                ok = (i + j) < line
            else:
                ok = i >= 1 and j >= 1
        if ok:
            hit += p
    return _yes_no(descs, hit)


# ---------------------------------------------------------------------------
# corners
# ---------------------------------------------------------------------------
def price_corner_market(mid: str, spec: str | None, descs, cm: dict, grids) -> dict | None:
    d = spec_map(spec)
    line = _f(d.get("total")) if "total" in d else None
    full, g1, g2 = grids

    if mid == "166":
        if line is None:
            return None
        o, push = _cg_ou(full, line, "total")
        return _ou_dict(descs, o, max(0.0, 1 - o - push), push)
    if mid in ("900300", "900301"):
        if line is None:
            return None
        side = "home" if mid == "900300" else "away"
        o, push = _cg_ou(full, line, side)
        return _ou_dict(descs, o, max(0.0, 1 - o - push), push)
    if mid == "177":
        if line is None:
            return None
        o, push = _cg_ou(g1, line, "total")
        return _ou_dict(descs, o, max(0.0, 1 - o - push), push)
    if mid in ("900302", "900303"):
        if line is None:
            return None
        side = "home" if mid == "900302" else "away"
        o, push = _cg_ou(g1, line, side)
        return _ou_dict(descs, o, max(0.0, 1 - o - push), push)
    if mid in ("162", "173"):
        grid = full if mid == "162" else g1
        return _match_dict(descs, {
            "home": _cg_res(grid, "home"), "draw": _cg_res(grid, "draw"), "away": _cg_res(grid, "away")})
    if mid == "165":
        hc = _f(d.get("hcp"))
        if hc is None:
            return None
        hw = push = aw = 0.0
        for i, row in enumerate(full):
            for j, p in enumerate(row):
                adj = (i + hc) - j
                if abs(adj) < 1e-9:
                    push += p
                elif adj > 0:
                    hw += p
                else:
                    aw += p
        return _side_dict(descs, hw, aw, push)
    if mid == "172":
        odd = 0.0
        for i, row in enumerate(full):
            for j, p in enumerate(row):
                if (i + j) % 2 == 1:
                    odd += p
        return _match_dict(descs, {"odd": odd, "even": 1 - odd})
    if mid in ("169", "170", "171"):
        grid = full
        if mid == "170":
            series = [i for i, _ in enumerate(grid)]
        elif mid == "171":
            series = [j for j, _ in enumerate(grid)]
        else:
            series = None
        out = {}
        for desc in descs:
            rng = parse_range(desc)
            if rng is None:
                continue
            lo, hi = rng
            if series is None:
                val = sum(p for i, row in enumerate(grid) for j, p in enumerate(row)
                          if (i + j) >= lo and (hi is None or (i + j) <= hi))
            elif mid == "170":
                val = sum(grid[i][j] for i in range(len(grid)) if i >= lo and (hi is None or i <= hi)
                          for j in range(len(grid[0])))
            else:
                val = sum(grid[i][j] for i in range(len(grid)) for j in range(len(grid[0]))
                          if j >= lo and (hi is None or j <= hi))
            out[desc] = (val, 0.0)
        return out or None
    if mid in ("163", "164"):
        tot = cm["lh"] + cm["la"]
        return _match_dict(descs, {"home": cm["lh"] / tot, "away": cm["la"] / tot, "none": 0.0})
    return None


# ---------------------------------------------------------------------------
# cards
# ---------------------------------------------------------------------------
def _over_k(lam: float, kmax: int, k: int) -> float:
    ps = poisson_pmf(lam, max(kmax, k + 4))
    return max(0.0, 1.0 - sum(ps[:k]))


def price_card_market(mid: str, spec: str | None, descs, cards: dict, teams: tuple[str, str]) -> dict | None:
    lam = cards["lam_total"]
    home_name, away_name = teams
    out: dict[str, tuple[float, float]] = {}
    if mid in ("800063", "800064", "800065"):
        scale = {"800063": 1.0, "800064": 0.42, "800065": 0.58}[mid]
        for desc in descs:
            rng = parse_range(desc)
            if rng is None:
                continue
            k = int(rng[0])
            out[desc] = (_over_k(lam * scale, 14, k), 0.0)
        return out or None
    if mid in ("800060", "800061", "800062"):
        scale = {"800060": 1.0, "800061": 0.42, "800062": 0.58}[mid]
        per = cards.get("per_team") or [lam / 2, lam / 2]
        per = per + [lam / 2] * (2 - len(per))
        for desc in descs:
            dl = desc.lower()
            team_lam = per[0] if home_name.lower() in dl else (per[1] if away_name.lower() in dl else None)
            if team_lam is None:
                continue
            rng = parse_range(desc.split()[-1])
            if rng is None:
                continue
            out[desc] = (_over_k(team_lam * scale, 14, int(rng[0])), 0.0)
        return out or None
    return None


# ---------------------------------------------------------------------------
# dispatcher
# ---------------------------------------------------------------------------
GOAL_IDS = {
    "1", "10", "11", "12", "13", "14", "15", "16", "18", "19", "20", "23", "24",
    "26", "27", "28", "29", "30", "31", "32", "33", "34", "68", "69", "70", "74",
    "75", "76", "77", "90", "91", "92", "94", "95",
}
EXTRA_IDS = {
    "45", "47", "48", "50", "51", "52", "55", "56", "57", "60", "63", "64",
    "65", "66", "78", "79", "83", "85", "86", "87", "88", "548", "549", "550",
    "551", "552", "553",
}
CORNER_IDS = {"162", "163", "164", "165", "166", "169", "170", "171", "172", "173",
              "177", "900300", "900301", "900302", "900303"}
CARD_IDS = {"800060", "800061", "800062", "800063", "800064", "800065"}
SUPPORTED_IDS = GOAL_IDS | EXTRA_IDS | CORNER_IDS | CARD_IDS | set(COMBO_UNION)


def price_market(mid: str, spec, descs, g: Grid, corner_model_: dict, corner_grids, cards: dict,
                 team_names: tuple[str, str]) -> dict | None:
    """Return {outcome_desc: (p_win, p_push)} for a supported market, else None."""
    try:
        if mid in GOAL_IDS:
            return price_goal_market(mid, spec, descs, g)
        if mid in EXTRA_IDS:
            return price_extra_market(mid, spec, descs, g)
        if mid in COMBO_UNION:
            return price_union_market(mid, spec, descs, g)
        if mid in CORNER_IDS:
            return price_corner_market(mid, spec, descs, corner_model_, corner_grids)
        if mid in CARD_IDS:
            return price_card_market(mid, spec, descs, cards, team_names)
    except (ZeroDivisionError, ValueError, TypeError, KeyError):
        return None
    return None
