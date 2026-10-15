"""[2026-10-11 W7] Results-tally panel for directive-mode boards. DISPLAY ONLY.

Everything here is a pure function over ledger rows (the rows `settle_daily.py`
writes) and slip reports. Nothing in this module changes a weight, a gate or a
threshold, at any sample size; `reweight_eligible` is a flag a human reads.

FORMULAS (y = 1 for a W row, 0 for an L row; P / V / U rows are excluded from the
probability scores because `p` is the NO-PUSH conditional win probability, spec
§4.7, and a half-settled quarter line has no 0/1 outcome)
--------------------------------------------------------------------------------
    brier(x)        = mean( (x - y)^2 )                      lower is better
    log_loss(x)     = mean( -[ y ln x + (1-y) ln(1-x) ] )    x clamped to [1e-9, 1-1e-9]
    brier_skill     = 1 - brier(p) / brier(fair)             > 0: ORACLE beat the
                                                             de-vigged market
    claimed_edge    = mean( p - fair )          what the board said it had
    realised_edge   = mean( y - fair )          what it actually got, same rows
    edge_gap        = realised_edge - claimed_edge
    realised_edge_se= stdev(y - fair) / sqrt(n)  (sample stdev; None for n < 2)
    roi             = mean( pnl )   over every settled row with a price (flat 1u,
                                    W/L/P/V/U all included)

`fair` is the de-vigged market probability of the selection (spec §5), `p` is the
slate-calibrated, de-biased ORACLE probability.

SAMPLE-SIZE RULES (owner instruction, W7)
-----------------------------------------
* a per-family hit rate with n < 20 decisive rows is shown as "too few";
* n < 50: display only - `reweight_eligible` is False and nothing may re-weight;
* n >= 50: `reweight_eligible` is True. This module still never acts on it.
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Optional

#: Below this many decisive rows a hit rate is not shown.
MIN_SHOW_N = 20
#: Below this many decisive rows no weight may ever be changed on the evidence.
MIN_REWEIGHT_N = 50

_EPS = 1e-9
#: Result letters that carry a 0/1 outcome.
_DECISIVE = ("W", "L")
_SETTLED = ("W", "L", "P", "V", "U")

SOURCE_FAMILIES: tuple[str, ...] = ("Season", "Recent5", "xG(real)", "H2H", "Table", "Context")

#: Window of the weekly headline (Brier skill + CLV).
HEADLINE_DAYS = 7


def _f(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _mean(xs: list[float]) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def _r(x: Optional[float], nd: int = 6) -> Optional[float]:
    return None if x is None else round(x, nd)


def brier(pairs: Iterable[tuple[float, int]]) -> Optional[float]:
    """Mean squared error of probability `x` against the 0/1 outcome `y`."""
    xs = [(x - y) ** 2 for x, y in pairs]
    return _mean(xs)


def log_loss(pairs: Iterable[tuple[float, int]]) -> Optional[float]:
    xs: list[float] = []
    for x, y in pairs:
        c = min(max(x, _EPS), 1.0 - _EPS)
        xs.append(-(y * math.log(c) + (1 - y) * math.log(1.0 - c)))
    return _mean(xs)


def hit_rate_label(wins: int, n: int) -> str:
    """`"62% (n=31)"`, or `"too few (n=7)"` below MIN_SHOW_N."""
    if n < MIN_SHOW_N:
        return f"too few (n={n})"
    return f"{round(100.0 * wins / n)}% (n={n})"


def _scored(rows: Iterable[dict]) -> list[tuple[dict, int, float, float]]:
    """`(row, y, p, fair)` for every W/L row with a usable p and fair."""
    out: list[tuple[dict, int, float, float]] = []
    for r in rows:
        if r.get("result") not in _DECISIVE:
            continue
        p = _f(r.get("p") if r.get("p") is not None else r.get("p_ship"))
        q = _f(r.get("fair") if r.get("fair") is not None else r.get("q"))
        if p is None or q is None:
            continue
        out.append((r, 1 if r["result"] == "W" else 0, p, q))
    return out


def calibration_block(rows: list[dict]) -> dict:
    """Brier / log-loss of p vs fair, and claimed vs realised edge."""
    sc = _scored(rows)
    n = len(sc)
    settled = [r for r in rows if r.get("result") in _SETTLED]
    pnls = [x for x in (_f(r.get("pnl")) for r in settled) if x is not None]
    out: dict[str, Any] = {
        "n": n,
        "n_excluded_push_or_half": sum(1 for r in settled if r["result"] not in _DECISIVE),
        "n_unsettled": sum(1 for r in rows if r.get("result") not in _SETTLED),
        "roi": _r(_mean(pnls)),
        "roi_n": len(pnls),
    }
    if not sc:
        out.update(
            brier_oracle=None, brier_market=None, brier_skill=None,
            logloss_oracle=None, logloss_market=None,
            claimed_edge=None, realised_edge=None, edge_gap=None, realised_edge_se=None,
            verdict="no settled rows",
        )
        return out
    mp = [(p, y) for _, y, p, _ in sc]
    mq = [(q, y) for _, y, _, q in sc]
    b_o, b_m = brier(mp), brier(mq)
    l_o, l_m = log_loss(mp), log_loss(mq)
    claimed = _mean([p - q for _, _, p, q in sc])
    diffs = [y - q for _, y, _, q in sc]
    realised = _mean(diffs)
    se: Optional[float] = None
    if n >= 2 and realised is not None:
        var = sum((d - realised) ** 2 for d in diffs) / (n - 1)
        se = math.sqrt(var / n)
    skill = (1.0 - b_o / b_m) if (b_m and b_o is not None) else None
    if n < MIN_SHOW_N:
        verdict = f"too few (n={n}) to call"
    elif b_o is not None and b_m is not None and b_o < b_m:
        verdict = "ORACLE beat the de-vigged market"
    elif b_o is not None and b_m is not None and b_o > b_m:
        verdict = "market beat ORACLE"
    else:
        verdict = "tied"
    out.update(
        brier_oracle=_r(b_o), brier_market=_r(b_m), brier_skill=_r(skill),
        logloss_oracle=_r(l_o), logloss_market=_r(l_m),
        claimed_edge=_r(claimed), realised_edge=_r(realised),
        edge_gap=_r(realised - claimed if realised is not None and claimed is not None else None),
        realised_edge_se=_r(se),
        verdict=verdict,
    )
    return out


def family_block(rows: list[dict], families: Iterable[str] = SOURCE_FAMILIES) -> dict[str, dict]:
    """Per data-source-family hit rates (display only).

    For family F, over decisive rows that carry `per_family[F]`:
      * `n`            rows where F was applicable and scored;
      * `green_*`      rows where F voted green, and how often the pick won;
      * `opposing_*`   rows where F voted against, and how often the pick won;
      * `brier`        of F's own de-biased probability against the outcome.
    A hit rate below MIN_SHOW_N shows `None` plus a "too few" label.
    """
    out: dict[str, dict] = {}
    for name in families:
        n = gw = gn = ow = on = 0
        pairs: list[tuple[float, int]] = []
        for r in rows:
            if r.get("result") not in _DECISIVE:
                continue
            pf = (r.get("per_family") or {}).get(name)
            if not isinstance(pf, dict):
                continue
            y = 1 if r["result"] == "W" else 0
            n += 1
            vote = pf.get("vote")
            if vote == "green":
                gn += 1
                gw += y
            elif vote == "opposing":
                on += 1
                ow += y
            x = _f(pf.get("p_debiased"))
            if x is not None:
                pairs.append((x, y))
        b = brier(pairs)
        out[name] = {
            "n": n,
            "green_n": gn,
            "green_wins": gw,
            "green_hit_rate": _r(gw / gn) if gn >= MIN_SHOW_N else None,
            "green_label": hit_rate_label(gw, gn),
            "opposing_n": on,
            "opposing_wins": ow,
            "opposing_hit_rate": _r(ow / on) if on >= MIN_SHOW_N else None,
            "opposing_label": hit_rate_label(ow, on),
            "brier": _r(b) if n >= MIN_SHOW_N else None,
            "status": "too few" if n < MIN_SHOW_N else ("display only" if n < MIN_REWEIGHT_N else "enough to review"),
            "reweight_eligible": n >= MIN_REWEIGHT_N,
        }
    return out


#: Top bucket of the green-group table: 4 means "4 or more".
GREEN_GROUP_TOP = 4


def n_green_groups(r: dict) -> Optional[int]:
    """How many evidence groups were green for this row, or None when the row cannot say.

    Reads, in order: `n_green_groups`, a `green_groups` list, a `groups` {name: vote} map
    (vote "green"), then the `green` family list of a reference-profile row."""
    v = r.get("n_green_groups")
    if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
        return v
    gg = r.get("green_groups")
    if isinstance(gg, list):
        return len(gg)
    groups = r.get("groups")
    if isinstance(groups, dict) and groups:
        return sum(1 for x in groups.values() if x == "green")
    g = r.get("green")
    if isinstance(g, list):
        return len(g)
    return None


def _outcome_y(r: dict) -> Optional[int]:
    """1 / 0 for a decisive row. Ledger rows carry `result` W/L, learning rows `outcome` 1/0."""
    res = r.get("result")
    if res in _DECISIVE:
        return 1 if res == "W" else 0
    o = r.get("outcome")
    if isinstance(o, bool):
        return None
    if o in (0, 1) and isinstance(o, int):
        return int(o)
    return None


def green_group_table(rows: Iterable[dict]) -> list[dict]:
    """[§17.4] Hit rate and realised edge by number of green groups (0, 1, 2, 3, 4+).

    One output row per bucket, always all five: `{groups, label, n, wins, hit_rate,
    realised_edge, hit_label}`. `n` counts decisive (win / loss) rows that say how many
    groups were green; pushes, voids and unsettled rows are excluded. `hit_rate` = wins / n.
    `realised_edge` = mean(y - fair) over the bucket's rows that carry `fair` (what the
    bucket really earned above the market price). Both are None below MIN_SHOW_N rows
    ("too few"). DISPLAY ONLY: nothing here changes ranking or any weight."""
    acc = {g: {"n": 0, "wins": 0, "edge": []} for g in range(GREEN_GROUP_TOP + 1)}
    for r in rows:
        g = n_green_groups(r)
        y = _outcome_y(r)
        if g is None or y is None:
            continue
        b = acc[min(g, GREEN_GROUP_TOP)]
        b["n"] += 1
        b["wins"] += y
        q = _f(r.get("fair") if r.get("fair") is not None else r.get("q"))
        if q is not None:
            b["edge"].append(y - q)
    out: list[dict] = []
    for g in range(GREEN_GROUP_TOP + 1):
        b = acc[g]
        n, wins = b["n"], b["wins"]
        ok = n >= MIN_SHOW_N
        out.append({
            "groups": g,
            "label": f"{g}+" if g == GREEN_GROUP_TOP else str(g),
            "n": n,
            "wins": wins,
            "hit_rate": _r(wins / n) if ok else None,
            "realised_edge": _r(_mean(b["edge"])) if ok and b["edge"] else None,
            "hit_label": hit_rate_label(wins, n),
        })
    return out


def _slip_day_verdict(day_rows: list[dict]) -> Optional[str]:
    """`won` / `lost` / `void` for one slip on one day, or None when it is not decided yet.

    The existing rule: ONE lost leg loses the slip (even when another leg is open); an open leg
    with no lost leg leaves it undecided; void legs (P) drop out of the product; a half result
    nets through `pnl`."""
    letters = [r.get("result") for r in day_rows]
    if "L" in letters:
        return "lost"
    if any(x not in _SETTLED for x in letters):
        return None
    if any(x in ("V", "U") for x in letters):
        prod = 1.0
        for r in day_rows:
            pnl = _f(r.get("pnl"))
            if r.get("result") in ("V", "U", "W") and pnl is None:
                return None
            prod *= 1.0 + (pnl or 0.0) if r.get("result") != "P" else 1.0
        return "won" if prod > 1.0 + _EPS else ("lost" if prod < 1.0 - _EPS else "void")
    return "won" if "W" in letters else "void"


def slip_table(rows: Iterable[dict], kinds: Optional[Iterable[str]] = None) -> list[dict]:
    """[§18.4] The table the owner reads to see which slips earn their place:
    slip -> n days, hit rate, average legs, market-fair joint chance.

    Built from ledger rows alone: a row's `slipKinds` (or `slips`) lists the slips it was a leg of,
    so for each slip and date the legs are the rows that name it. Per slip:
      * `days`            days with at least one leg;
      * `decided_days`    days that ended won or lost (a void day or an open day is not counted);
      * `wins`            days the slip won (every leg won; void legs drop out);
      * `hit_rate`        wins / decided_days, None below MIN_SHOW_N decided days (`hit_label`
                          then reads "too few (n=..)");
      * `avg_legs`        mean legs per day;
      * `fair_joint`      mean over days of the product of the legs' fair probabilities (the market's
                          own chance of the slip winning), over days where every leg has one;
      * `expected_hit`    the same mean restricted to decided days, to read beside `hit_rate`.
    DISPLAY ONLY. `kinds` fixes the row order (default: the reporting order of `directive.METHOD_SLIP_KINDS`,
    which holds the seven slips of METHOD_VERSION 2026-10-15.1 beside the older kinds; unknown kinds after)."""
    by: dict[str, dict[str, list[dict]]] = {}
    for r in rows:
        ks = r.get("slipKinds") if r.get("slipKinds") is not None else r.get("slips")
        if not isinstance(ks, (list, tuple)):
            continue
        d = str(r.get("date") or "")
        for k in ks:
            by.setdefault(str(k), {}).setdefault(d, []).append(r)
    from tools.settlement.directive import METHOD_SLIP_KINDS, SLIP_LABELS  # noqa: PLC0415 - report order + names, no cycle at import

    if kinds is None:
        kinds = METHOD_SLIP_KINDS
    order = [k for k in kinds if k in by]
    order += [k for k in by if k not in order]
    out: list[dict] = []
    for k in order:
        days = by[k]
        wins = decided = 0
        legs_n: list[int] = []
        fair_all: list[float] = []
        fair_dec: list[float] = []
        for _d, rs in days.items():
            legs_n.append(len(rs))
            fs = [_f(r.get("fair") if r.get("fair") is not None else r.get("q")) for r in rs]
            joint = None if any(x is None for x in fs) else math.prod(fs)  # type: ignore[arg-type]
            if joint is not None:
                fair_all.append(joint)
            v = _slip_day_verdict(rs)
            if v in ("won", "lost"):
                decided += 1
                wins += 1 if v == "won" else 0
                if joint is not None:
                    fair_dec.append(joint)
        out.append({
            "kind": k,
            "label": SLIP_LABELS.get(k, k),         # [§23] the seven slips read "Elite / Bankers", "Top best 39", ...
            "days": len(days),
            "decided_days": decided,
            "wins": wins,
            "hit_rate": _r(wins / decided) if decided >= MIN_SHOW_N else None,
            "hit_label": hit_rate_label(wins, decided),
            "avg_legs": _r(_mean([float(x) for x in legs_n]), 2),
            "fair_joint": _r(_mean(fair_all), 9),
            "expected_hit": _r(_mean(fair_dec), 9),
        })
    return out


def counts(rows: list[dict]) -> dict[str, int]:
    """W / L / voids(P) / half-wins(V) / half-losses(U) / unsettled."""
    c = {"W": 0, "L": 0, "P": 0, "V": 0, "U": 0, "unsettled": 0}
    for r in rows:
        res = r.get("result")
        if res in c:
            c[res] += 1
        else:
            c["unsettled"] += 1
    return c


def singles_phrase(rows: list[dict]) -> str:
    """`18W-6L-1V on singles` (V = voids/pushes); halves and unsettled only when present."""
    c = counts(rows)
    s = f"{c['W']}W-{c['L']}L-{c['P']}V"
    extra = []
    if c["V"]:
        extra.append(f"{c['V']} half-win")
    if c["U"]:
        extra.append(f"{c['U']} half-loss")
    if c["unsettled"]:
        extra.append(f"{c['unsettled']} unsettled")
    return s + (f" (+{', '.join(extra)})" if extra else "") + " on singles"


def slip_phrase(slip: dict) -> str:
    label = slip.get("label") or slip.get("kind")
    if slip.get("booked") is False:
        return f"{label} not booked"        # never bet: no verdict is reported for it
    v = slip.get("verdict")
    if v == "lost":
        n = slip.get("n_lost") or 0
        return f"{label} lost ({n} leg{'s' if n != 1 else ''})" if n else f"{label} lost"
    if v == "won":
        return f"{label} won"
    if v == "void":
        return f"{label} void"
    n = slip.get("n_unsettled") or 0
    return f"{label} unsettled ({n} leg{'s' if n != 1 else ''} open)"


def caption_line(board_rows: list[dict], slips: list[dict], label: str = "Yesterday") -> str:
    """One line: `Yesterday: 18W-6L-1V on singles; Bankers won; 39-acca lost (3 legs)`."""
    parts = [singles_phrase(board_rows)] + [slip_phrase(s) for s in slips if s.get("kind") != "supported"]
    return f"{label}: " + "; ".join(parts)


def clv_block(rows: Iterable[dict]) -> dict:
    """Closing-line value, the headline edge measure (spec §16.10): `clv = odds / closing_odds - 1`.

    A row's own `clv` is used when present, else recomputed from `odds` / `closing_odds`; a row
    with no closing price is COUNTED in `rows` but not averaged (missing is not zero), and a
    `clv_suspect` row (uncorroborated closing quote) is excluded. The result letter does not
    matter: CLV is known before the score is.

        mean_clv       = mean( odds / closing - 1 )
        pct_beating    = share of measured rows with clv > 0   (we beat the close)
    """
    vals: list[float] = []
    n_rows = 0
    for r in rows:
        n_rows += 1
        if r.get("clv_suspect"):
            continue
        v = _f(r.get("clv"))
        if v is None:
            o, c = _f(r.get("odds") if r.get("odds") is not None else r.get("odds_publish")), _f(r.get("closing_odds"))
            v = (o / c - 1.0) if (o and c and o > 0 and c > 1.0) else None
        if v is not None:
            vals.append(v)
    n = len(vals)
    return {
        "rows": n_rows,
        "n": n,
        "mean_clv": _r(_mean(vals)),
        "mean_clv_pct": _r(100.0 * _mean(vals), 3) if vals else None,
        "pct_beating_close": _r(100.0 * sum(1 for v in vals if v > 0) / n, 2) if n else None,
    }


def weekly_headline(rows: list[dict], days: int = HEADLINE_DAYS) -> dict:
    """The weekly headline: CLV (mean, % beating the close) BESIDE Brier skill vs the market.

    The window is the last `days` calendar days ending at the newest row `date`
    (`YYYY-MM-DD`); rows without a date are skipped."""
    from datetime import date as _date, timedelta  # noqa: PLC0415

    ds = []
    for r in rows:
        try:
            ds.append(_date.fromisoformat(str(r.get("date"))[:10]))
        except ValueError:
            continue
    if not ds:
        return {"window_days": days, "from": None, "to": None, "clv": clv_block([]),
                "brier_skill": None, "brier_n": 0, "line": "No dated rows yet - no weekly headline."}
    end = max(ds)
    start = end - timedelta(days=days - 1)
    win = []
    for r in rows:
        try:
            d = _date.fromisoformat(str(r.get("date"))[:10])
        except ValueError:
            continue
        if start <= d <= end:
            win.append(r)
    cb = clv_block(win)
    cal = calibration_block(win)
    skill = cal.get("brier_skill")
    clv_txt = (
        f"CLV {cb['mean_clv_pct']:+.2f}% mean, {cb['pct_beating_close']:.0f}% beat the close (n={cb['n']})"
        if cb["n"] else "CLV n/a (no closing prices)"
    )
    sk_txt = f"Brier skill {skill:+.3f} vs market (n={cal['n']})" if skill is not None else "Brier skill n/a"
    return {
        "window_days": days, "from": start.isoformat(), "to": end.isoformat(), "clv": cb,
        "brier_skill": skill, "brier_n": cal["n"],
        "line": f"Week {start.isoformat()}..{end.isoformat()}: {clv_txt}; {sk_txt}",
    }


#: DC12 draw-risk screen checks counted by the panel (C1-C9, engine-stamped).
DC12_CHECKS: tuple[str, ...] = ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9")


def dc12_screen_counts(rows: Iterable[dict]) -> dict[str, dict]:
    """Pass / fail / na tallies of the DC12 C1-C9 stamps carried by ledger rows.

    Reads each row's `dc12_screen` ({checks: {Ck: pass|fail|na}}) preserved by
    `directive.leg_spec`; rows without one are skipped. DISPLAY ONLY: the screen
    decides slip membership upstream, never the grade (a dc_12 draw is a loss).
    """
    out: dict[str, dict] = {k: {"pass": 0, "fail": 0, "na": 0, "n": 0} for k in DC12_CHECKS}
    for r in rows or []:
        scr = r.get("dc12_screen")
        if not isinstance(scr, dict):
            continue
        chk = scr.get("checks")
        if not isinstance(chk, dict):
            continue
        for k in DC12_CHECKS:
            v = chk.get(k)
            if v not in ("pass", "fail", "na"):
                continue
            out[k][v] += 1
            out[k]["n"] += 1
    return out


def build_panel(rows: list[dict], board_rows: Optional[list[dict]] = None) -> dict:
    """The panel for one population of ledger rows (`board_rows`: the delivered subset)."""
    out = {
        "all": calibration_block(rows),
        "families": family_block(rows),
        "by_green_groups": green_group_table(rows),
        "by_slip": slip_table(rows),
        "dc12": dc12_screen_counts(rows),
        "thresholds": {"min_show_n": MIN_SHOW_N, "min_reweight_n": MIN_REWEIGHT_N,
                       "note": "display only - nothing is re-weighted automatically"},
    }
    if board_rows is not None:
        out["board"] = calibration_block(board_rows)
    out["summary_line"] = summary_line(out["all"])
    out["clv"] = clv_block(rows)
    out["weekly"] = weekly_headline(rows)
    return out


def summary_line(block: dict) -> str:
    """`ORACLE Brier 0.231 vs market 0.244 (n=30): ORACLE beat the de-vigged market`."""
    if block.get("brier_oracle") is None:
        return "No settled rows yet - Brier / log-loss not available."
    return (
        f"ORACLE Brier {block['brier_oracle']:.3f} vs market {block['brier_market']:.3f} "
        f"(n={block['n']}); claimed edge {100 * block['claimed_edge']:+.1f}pp, "
        f"realised {100 * block['realised_edge']:+.1f}pp: {block['verdict']}"
    )
