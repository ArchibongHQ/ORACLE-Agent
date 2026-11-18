"""ORACLE v7 Multiscore model (owner decision 17 Nov): one score grid per fixture from all the combined data on the
fixture's priced legs, proposed score groups and a proposed exact score, value reported honestly.

Market 551 (SportyBet "Multiscores") has 11 outcomes, each a group of exact full-time scores (labels and grading in
tools/settlement/grading.py MULTISCORE_LABELS / grade_multiscore; every score falls in exactly one group). The book
keeps about 24-30% margin on it, against about 5-8% on 1X2 and Over/Under, so its own prices are the noisiest view
of the score. Design note: .tmp/multiscore_design.md (plan, sources, plain-English glossary).

Per fixture (all 11 outcomes priced, labels recognised):
  1. price chance per group  = power de-vig of the 11 Multiscore prices (removes the margin; the power method takes
     more off long shots, the favourite-longshot bias found in exact-score odds).
  2. goals grid              = Dixon-Coles Poisson grid (goals 0..10 a side) whose (home rate, away rate, rho) best
     reproduce the fixture's goals legs: 1X2, total Over/Under, home / away team Over/Under, BTTS (half lines only).
     Each leg's target is its model chance ``fair_chance`` when Phase 3 wrote one (xG, form, injuries enter here),
     else its power de-vigged price ``p_power``, else ``p_mkt``.
  3. pooled chance           = log-linear pool  p ~ price^(1-w) * grid^w,  w = Multiscore margin / (Multiscore margin
     + goals margin), at most W_MAX: the noisier the Multiscore price, the more the low-margin goals markets count.
  4. capped chance           = price + t * (pooled - price), with the largest t in [0, 1] that keeps every group
     within CAP (6 percentage points) of its price chance; the 11 chances still sum to 1.
  5. exact scores            = each group's capped chance spread over its scores in the goals grid's proportions;
     the likeliest cell is the proposed match score.
  6. value                   = edge = chance * odds - 1; uncertainty = odds * standard error of the chance (spread of
     the three de-vig methods, the goals fit error and half the grid-vs-price disagreement, floor SE_FLOOR); value
     only when edge >= max(0, k_required * uncertainty). With this margin most groups show none: reported as such.
Without usable goals legs (or a goals fit worse than RMSE_MAX) the chance is the price chance (no move) and the
exact-score shape comes from a Poisson grid fitted to the 11 group prices themselves.

Pure functions: no file reads, no clock, no network, no randomness. Every number written is finite (method files
are written with allow_nan=False).

Public: fixture_model(legs_of_one_fixture, cfg) -> dict | None, annotate(legs, cfg) -> legs, slip_reason(out, reason).
"""
import math

from tools.hfpts_devig import devig
from tools.settlement.grading import MULTISCORE_LABELS, grade_multiscore

MID = "551"
NG = 11                                  # goals 0..10 per team on the grid
CAP = 0.06                               # max move of any group chance from its price chance (plan: +/-6 pts)
W_MAX = 0.8                              # most weight the goals grid can get in the pool
RMSE_MAX = 0.05                          # goals fit worse than this (probability units) is not used
RHOS = (-0.15, -0.10, -0.05, 0.0)        # Dixon-Coles low-score dependence tried (the fit picks one)
SE_FLOOR = 0.005                         # floor on the standard error of a group chance
MIN_TARGETS = 3                          # goals legs needed for a goals fit
LAM_LO, LAM_HI = 0.05, 6.0
GOAL_MIDS = ("1", "18", "19", "20", "29")
EPS = 1e-12

_LABELS = {" ".join(lab.split()).lower(): lab for lab in MULTISCORE_LABELS}


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _cell_groups():
    """Group index (into MULTISCORE_LABELS) of every grid cell, from the grading rule itself."""
    out = []
    for h in range(NG):
        for a in range(NG):
            hit = [i for i, lab in enumerate(MULTISCORE_LABELS) if grade_multiscore(h, a, lab) == "win"]
            if len(hit) != 1:
                raise ValueError(f"score {h}:{a} falls in {len(hit)} Multiscore groups")
            out.append(hit[0])
    return tuple(out)


CELL_GROUP = _cell_groups()
CELLS = tuple((h, a) for h in range(NG) for a in range(NG))


def label_of(leg):
    """The canonical Multiscore label of a 551 leg, or None."""
    desc = (leg.get("book_as") or {}).get("selection_desc")
    if not desc:
        k = str(leg.get("key") or "")
        desc = k.split("|", 1)[1] if "|" in k else None
    return _LABELS.get(" ".join(str(desc or "").split()).lower())


# ------------------------------------------------------------------ grid
def _pmf(lam):
    p = [math.exp(-lam)]
    for k in range(1, NG):
        p.append(p[-1] * lam / k)
    return p


def grid(lh, la, rho=0.0):
    """Flat Dixon-Coles grid (row = home goals) normalised to sum to 1 over 0..10 a side."""
    ph, pa = _pmf(lh), _pmf(la)
    g = [ph[h] * pa[a] for h, a in CELLS]
    tau = {(0, 0): 1 - lh * la * rho, (0, 1): 1 + lh * rho, (1, 0): 1 + la * rho, (1, 1): 1 - rho}
    for (h, a), t in tau.items():
        g[h * NG + a] *= max(t, 0.0)
    s = sum(g)
    return [x / s for x in g]


def group_sums(g):
    out = [0.0] * len(MULTISCORE_LABELS)
    for i, x in enumerate(g):
        out[CELL_GROUP[i]] += x
    return out


# ------------------------------------------------------------------ goals targets
def _half_line(x):
    return x is not None and abs(x - math.floor(x) - 0.5) < 1e-9


def _mask(pred):
    return tuple(i for i, (h, a) in enumerate(CELLS) if pred(h, a))


def _target_of(leg):
    """(mask, target chance, from_model) for one goals leg, or None."""
    mid, key = str(leg.get("mid")), str(leg.get("key") or "")
    parts = key.split("|")
    pred = None
    if mid == "1" and len(parts) == 2:
        pred = {"1": lambda h, a: h > a, "X": lambda h, a: h == a, "2": lambda h, a: h < a}.get(parts[1])
    elif mid in ("18", "19", "20") and len(parts) == 3 and parts[1] in ("O", "U"):
        line = _f(parts[2])
        if _half_line(line):
            goals = {"18": lambda h, a: h + a, "19": lambda h, a: h, "20": lambda h, a: a}[mid]
            pred = (lambda h, a: goals(h, a) > line) if parts[1] == "O" else (lambda h, a: goals(h, a) < line)
    elif mid == "29" and len(parts) == 2 and parts[1] in ("Yes", "No"):
        pred = (lambda h, a: h > 0 and a > 0) if parts[1] == "Yes" else (lambda h, a: h == 0 or a == 0)
    if pred is None:
        return None
    fc = _f(leg.get("fair_chance"))
    if fc is not None and 0.0 < fc < 1.0:
        return _mask(pred), fc, True
    for k in ("p_power", "p_mkt"):
        p = _f(leg.get(k))
        if p is not None and 0.0 < p < 1.0:
            return _mask(pred), p, False
    return None


def _margin(leg):
    o, p = _f(leg.get("odds")), _f(leg.get("p_mkt"))
    if o is None or p is None or o <= 1 or p <= 0:
        return None
    return 1.0 / (o * p) - 1.0


# ------------------------------------------------------------------ fit
def _loss(lh, la, rho, targets):
    g = grid(lh, la, rho)
    return sum((sum(g[i] for i in m) - t) ** 2 for m, t in targets)


def fit(targets):
    """(lh, la, rho, rmse): least squares over the targets [(mask, chance)], pattern search per rho, deterministic."""
    best = None
    for rho in RHOS:
        x, y, step = 1.3, 1.1, 0.5
        cur = _loss(x, y, rho, targets)
        while step > 5e-4:
            moved = False
            for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step)):
                nx, ny = min(LAM_HI, max(LAM_LO, x + dx)), min(LAM_HI, max(LAM_LO, y + dy))
                v = _loss(nx, ny, rho, targets)
                if v < cur - 1e-15:
                    x, y, cur, moved = nx, ny, v, True
                    break
            if not moved:
                step /= 2
        if best is None or cur < best[3] - 1e-15:
            best = (x, y, rho, cur)
    x, y, rho, sse = best
    return x, y, rho, math.sqrt(sse / max(1, len(targets)))


# ------------------------------------------------------------------ fixture model
def _cfgv(cfg, k, d):
    v = _f((cfg or {}).get(k))
    return d if v is None else v


def fixture_model(legs, cfg=None):
    """The Multiscore model of ONE fixture from all its legs, or None when its 11 Multiscore outcomes are not all
    priced with recognised labels (the caller then keeps the price rule)."""
    ms = {}
    for r in legs:
        if str(r.get("mid")) == MID:
            lab, o = label_of(r), _f(r.get("odds"))
            if lab is None or o is None or o <= 1 or lab in ms:
                return None
            ms[lab] = r
    if len(ms) != len(MULTISCORE_LABELS):
        return None
    odds = [float(ms[lab]["odds"]) for lab in MULTISCORE_LABELS]
    p_price = devig(odds, "power", 1) or devig(odds, "proportional", 1)
    if p_price is None:
        return None
    alt = [p for p in (devig(odds, m, 1) for m in ("proportional", "shin")) if p] + [p_price]
    m551 = sum(1 / o for o in odds) - 1

    tg = [t for t in (_target_of(r) for r in legs if str(r.get("mid")) in GOAL_MIDS) if t]
    margins = [m for m in (_margin(r) for r in legs if str(r.get("mid")) in GOAL_MIDS and _target_of(r)) if m is not None]
    goals = None
    if len(tg) >= MIN_TARGETS:
        lh, la, rho, rmse = fit([(m, t) for m, t, _ in tg])
        if rmse <= RMSE_MAX:
            goals = (lh, la, rho, rmse)
    if goals:
        lh, la, rho, rmse = goals
        shape = grid(lh, la, rho)
        p_grid = group_sums(shape)
        mg = max(1e-3, sum(margins) / len(margins)) if margins else 0.06
        w = min(_cfgv(cfg, "w_max", W_MAX), m551 / (m551 + mg)) if m551 > 0 else 0.0
        lp = [math.exp((1 - w) * math.log(max(p, EPS)) + w * math.log(max(q, EPS))) for p, q in zip(p_price, p_grid)]
        s = sum(lp)
        pooled = [x / s for x in lp]
    else:                                     # no usable goals data: chance = price, shape fitted to the 11 prices
        lh, la, rho, rmse = fit([(_mask(lambda h, a, i=i: CELL_GROUP[h * NG + a] == i), p)
                                 for i, p in enumerate(p_price)])
        shape = grid(lh, la, rho)
        p_grid, pooled, w, mg = None, list(p_price), 0.0, None
    cap = _cfgv(cfg, "cap", CAP)
    dmax = max(abs(q - p) for p, q in zip(p_price, pooled))
    t = 1.0 if dmax <= cap else cap / dmax
    chance = [p + t * (q - p) for p, q in zip(p_price, pooled)]
    s = sum(chance)
    chance = [c / s for c in chance]

    shape_g = group_sums(shape)
    cells = [chance[CELL_GROUP[i]] * shape[i] / shape_g[CELL_GROUP[i]] for i in range(len(CELLS))]
    cells_price = [p_price[CELL_GROUP[i]] * shape[i] / shape_g[CELL_GROUP[i]] for i in range(len(CELLS))]
    top = sorted(range(len(CELLS)), key=lambda i: (-round(cells[i], 9), i))[:3]
    k_req = _cfgv(cfg, "k_required", 1.0)
    groups = []
    for i, lab in enumerate(MULTISCORE_LABELS):
        o = odds[i]
        se_dv = (max(p[i] for p in alt) - min(p[i] for p in alt)) / 2
        se = math.sqrt(se_dv ** 2 + (rmse ** 2 + ((p_grid[i] - p_price[i]) / 2) ** 2 if goals else 0.0))
        se = max(_cfgv(cfg, "se_floor", SE_FLOOR), se)
        edge, unc = chance[i] * o - 1, o * se
        groups.append({"label": lab, "key": ms[lab].get("key"), "odds": o, "p_price": p_price[i],
                       "p_grid": p_grid[i] if goals else None, "chance": chance[i], "edge": edge,
                       "uncertainty": unc, "required_edge": k_req * unc,
                       "value_ok": edge >= max(0.0, k_req * unc) - 1e-12})
    return {
        "source": "grid+goals" if goals else "price", "lam_home": lh, "lam_away": la, "rho": rho,
        "fit_rmse": rmse, "w_grid": w, "t_cap": t, "margin_551": m551, "margin_goals": mg,
        "n_targets": len(tg) if goals else 0, "n_model_targets": sum(1 for x in tg if x[2]) if goals else 0,
        "groups": groups,
        "scores": [{"score": f"{CELLS[i][0]}-{CELLS[i][1]}", "chance": cells[i], "price": cells_price[i],
                    "group": MULTISCORE_LABELS[CELL_GROUP[i]]} for i in top],
    }


# ------------------------------------------------------------------ leg annotation
def _pct(x):
    return f"{100 * x:.0f}%"


def _lines(fm, g):
    best = fm["scores"][0]
    out = [{"label": "Proposed score", "weight": 1.0, "n": 1,
            "text": f"proposed score {best['score']} ({_pct(best['chance'])} model, {_pct(best['price'])} price)"
                    + "".join(f"; next {s['score']} ({_pct(s['chance'])})" for s in fm["scores"][1:])},
           {"label": "Score group", "weight": 1.0, "n": 1,
            "text": f"{g['label']}: {_pct(g['chance'])} model vs {_pct(g['p_price'])} price "
                    f"(odds {g['odds']:.2f}, the Multiscore market keeps {_pct(fm['margin_551'])} margin)"}]
    if fm["source"] == "grid+goals":
        n_m = fm["n_model_targets"]
        out.append({"label": "Goals markets", "weight": round(fm["w_grid"], 4), "n": fm["n_targets"],
                    "text": f"expected goals {fm['lam_home']:.2f}-{fm['lam_away']:.2f} fitted to {fm['n_targets']} goals "
                            f"prices (1X2, Over/Under, BTTS{f'; {n_m} carry ORACLE model chances' if n_m else ''}), "
                            f"fit error {100 * fm['fit_rmse']:.1f} pts; grid weight {fm['w_grid']:.2f}"
                            + ("" if fm["t_cap"] >= 1 else f", move capped at {100 * CAP:.0f} pts")})
    else:
        out.append({"label": "Goals markets", "weight": 0.0, "n": 0,
                    "text": "no usable goals prices: chance is the Multiscore price after removing the margin"})
    verdict = (f"value: edge {100 * g['edge']:+.1f}% clears the required {100 * g['required_edge']:+.1f}%"
               if g["value_ok"] else
               f"no value: edge {100 * g['edge']:+.1f}% (required {100 * max(0.0, g['required_edge']):+.1f}%) "
               f"- listed as a score proposal, not a value bet")
    out.append({"label": "Value", "weight": 1.0, "n": 1, "text": verdict})
    return out


def _r(x, nd=6):
    v = _f(x)
    return None if v is None else round(v, nd)


def annotate(legs, cfg=None):
    """A new list: every 551 leg of a fixture the model can price is replaced by a copy carrying the v7 fields
    (fair_chance, fair_source='grid', edge, uncertainty, evidence_lines, input_moves, ms_report); other legs are the
    same objects. A fixture whose model raises keeps its original legs (the price rule)."""
    by = {}
    for r in legs:
        by.setdefault(str(r.get("eventId")), []).append(r)
    new = {}
    for e in sorted(by):
        if not any(str(r.get("mid")) == MID for r in by[e]):
            continue
        try:
            fm = fixture_model(by[e], cfg)
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            fm = None
        if fm is None:
            continue
        rep = {"source": fm["source"], "lam_home": _r(fm["lam_home"], 4), "lam_away": _r(fm["lam_away"], 4),
               "rho": _r(fm["rho"], 3), "fit_rmse": _r(fm["fit_rmse"]), "w_grid": _r(fm["w_grid"], 4),
               "margin_551": _r(fm["margin_551"]), "proposed_score": fm["scores"][0]["score"],
               "scores": [{k: (_r(v) if k in ("chance", "price") else v) for k, v in s.items()} for s in fm["scores"]]}
        for g in fm["groups"]:
            pts = round(100 * (g["chance"] - g["p_price"]), 2)
            new[(e, g["key"])] = {
                "fair_chance": g["chance"], "fair_source": "grid", "edge": g["edge"], "uncertainty": g["uncertainty"],
                "ms_p_price": g["p_price"], "ms_value_ok": bool(g["value_ok"]),
                "evidence_lines": _lines(fm, g),
                "input_moves": [{"input": "goals markets grid", "pts": pts}] if abs(pts) >= 0.01 else [],
                "ms_report": rep}
    if not new:
        return list(legs)
    return [dict(r, **new[(str(r.get("eventId")), r.get("key"))])
            if str(r.get("mid")) == MID and (str(r.get("eventId")), r.get("key")) in new else r for r in legs]


def slip_reason(out, reason=""):
    """The honest slip reason: when no listed group shows value, say the list is score proposals by model chance."""
    if not out:
        return reason
    n_val = sum(1 for r in out if r.get("ms_value_ok"))
    n_mod = sum(1 for r in out if r.get("fair_source") == "grid" and "ms_report" in r)
    if n_val:
        head = f"Multiscore: {n_val} of {len(out)} listed groups show value (edge >= required edge)"
    else:
        head = (f"Multiscore: score proposals ranked by model chance ({n_mod} of {len(out)} from the score grid); "
                f"no listed group shows value after the bookmaker margin - price-only / negative value, not a value bet")
    return f"{head}; {reason}" if reason else head
