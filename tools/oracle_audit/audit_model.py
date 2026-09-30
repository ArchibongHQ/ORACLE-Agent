"""ORACLE independent slate analysis — core model layer (2026-09-27).

Builds a single joint scoreline grid per fixture from the raw sidecar granular
stats (venue-split recent goals, season scoring/conceding, xG, over/under
hit-rates, H2H, standings, form) and prices the sidecar's own market catalog
off that one distribution, so every market quoted for a fixture is derived from
the same underlying lambda (cross-market consistency).

Read-only with respect to the sidecar.
"""
from __future__ import annotations

import math
from typing import Any, Iterable

try:
    from audit_hygiene import fixture_trim as _fixture_trim
except ImportError:  # pragma: no cover
    try:
        from tools.oracle_audit.audit_hygiene import fixture_trim as _fixture_trim
    except ImportError:
        _fixture_trim = None

# ---------------------------------------------------------------------------
# constants (project conventions: oracle-bet-candidates SKILL + marketsV3 engine)
# ---------------------------------------------------------------------------
LEAGUE_MU = 2.65          # league-average total goals prior
HFA = 1.10                # home-field adjustment when no real venue split used
RHO = -0.13               # Dixon-Coles low-score correlation
HALF_MAX = 8              # per-team per-half goal cap in the joint grid
SHRINK_K = 4.0            # Bayesian shrinkage constant for small samples
HT_SHARE_DEFAULT = 0.45   # default share of goals scored in the first half
CORNER_MU = 9.5           # league-average total corners prior
CARDS_MU = 4.2            # league-average total cards prior
CORNER_H1_SHARE = 0.46


def clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def num(v: Any) -> float | None:
    """Coerce sidecar numerics (float | int | numeric string) to float."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def mean(xs: Iterable[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    return sum(xs) / len(xs)


def stdev(xs: Iterable[float]) -> float:
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def shrunk(observed: float | None, n: float, prior: float, k: float = SHRINK_K) -> float | None:
    """Shrink a small-sample rate toward a prior."""
    if observed is None:
        return None
    n = max(0.0, float(n or 0.0))
    return (n * observed + k * prior) / (n + k)


def poisson_pmf(lam: float, kmax: int = HALF_MAX) -> list[float]:
    lam = clamp(lam, 1e-6, 12.0)
    ps = [math.exp(-lam) * lam ** k / math.factorial(k) for k in range(kmax + 1)]
    s = sum(ps)
    return [p / s for p in ps]


def dc_tau(hg: int, ag: int, lh: float, la: float, rho: float = RHO) -> float:
    if hg == 0 and ag == 0:
        return 1.0 - lh * la * rho
    if hg == 0 and ag == 1:
        return 1.0 + lh * rho
    if hg == 1 and ag == 0:
        return 1.0 + la * rho
    if hg == 1 and ag == 1:
        return 1.0 - rho
    return 1.0


# ---------------------------------------------------------------------------
# raw-stat aggregators
# ---------------------------------------------------------------------------
def venue_split(recent_matches: list[dict], side: str) -> dict:
    """Venue-split rates from recentMatchDetails (home team -> 'home' venue,
    away team -> 'away' venue)."""
    want = "home" if side == "home" else "away"
    gf, ga, htg, htga = [], [], [], []
    for m in recent_matches or []:
        if (m.get("venue") or "").lower() != want:
            continue
        g, a = num(m.get("gf")), num(m.get("ga"))
        if g is None or a is None:
            continue
        gf.append(g)
        ga.append(a)
        h, k = num(m.get("htGf")), num(m.get("htGa"))
        if h is not None and k is not None:
            htg.append(h)
            htga.append(k)
    return {"n": len(gf), "gf": mean(gf), "ga": mean(ga), "htgf": mean(htg), "htga": mean(htga)}


def h2h_rates(h2h: dict | None, require_recent: bool = True) -> dict:
    """Event-level H2H aggregates computed from the raw match list.

    v4.1: stale meetings (all older than 3 years) do not count toward the
    n>=2 gate — a 2008/2013-only sample misled Czechia v England (#10).
    """
    from datetime import datetime
    ms = (h2h or {}).get("matches") or []
    tot = ov25 = ov15 = btts = 0
    hg: list[float] = []
    ag: list[float] = []
    n = 0
    recent = 0
    now = datetime.now()
    for m in ms:
        h, a = num(m.get("home_goals")), num(m.get("away_goals"))
        if h is None or a is None:
            continue
        n += 1
        t = h + a
        tot += t
        ov25 += 1 if t > 2.5 else 0
        ov15 += 1 if t > 1.5 else 0
        btts += 1 if (h >= 1 and a >= 1) else 0
        hg.append(h)
        ag.append(a)
        for fmt in ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d"):
            try:
                d = datetime.strptime(str(m.get("date") or "").strip(), fmt)
                if (now - d).days <= 3 * 365:
                    recent += 1
                break
            except ValueError:
                continue
    if not n:
        return {"n": 0}
    if require_recent and recent == 0 and n >= 2:
        # stale sample: report n but gate consumers on n_recent
        pass
    return {
        "n": n,
        "n_recent": recent,
        "avg_total": tot / n,
        "over25": ov25 / n,
        "over15": ov15 / n,
        "btts": btts / n,
        "home_goals_avg": mean(hg),
        "away_goals_avg": mean(ag),
    }


def recent_rates(details: list[dict]) -> dict:
    """Over/BTTS/CS hit-rates computed directly from a team's recent scorelines."""
    tots: list[float] = []
    n = ov25 = ov15 = ov05 = btts = cs = fts = ht_ov05 = 0
    for m in details or []:
        g, a = num(m.get("gf")), num(m.get("ga"))
        if g is None or a is None:
            continue
        n += 1
        t = g + a
        tots.append(t)
        ov25 += 1 if t > 2.5 else 0
        ov15 += 1 if t > 1.5 else 0
        ov05 += 1 if t > 0.5 else 0
        btts += 1 if (g >= 1 and a >= 1) else 0
        cs += 1 if a == 0 else 0
        fts += 1 if g == 0 else 0
        hg, hga = num(m.get("htGf")), num(m.get("htGa"))
        if hg is not None and hga is not None:
            ht_ov05 += 1 if (hg + hga) > 0.5 else 0
    if not n:
        return {"n": 0}
    return {
        "n": n,
        "avg_total": mean(tots),
        "over25": ov25 / n,
        "over15": ov15 / n,
        "over05": ov05 / n,
        "btts": btts / n,
        "clean_sheet": cs / n,
        "failed_to_score": fts / n,
        "ht_over05": ht_ov05 / n,
    }


def _total_from_over25(p: float) -> float:
    """Invert P(total > 2.5) for a Poisson total (mu search)."""
    p = clamp(p, 0.02, 0.98)
    lo, hi = 0.3, 8.0
    for _ in range(50):
        mid = (lo + hi) / 2
        pmf = poisson_pmf(mid, 12)
        if (1 - sum(pmf[:3])) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _total_from_over15(p: float) -> float:
    p = clamp(p, 0.02, 0.98)
    lo, hi = 0.2, 8.0
    for _ in range(50):
        mid = (lo + hi) / 2
        pmf = poisson_pmf(mid, 12)
        if (1 - sum(pmf[:2])) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ---------------------------------------------------------------------------
# lambda ensemble
# ---------------------------------------------------------------------------
def _weighted_lambda(sources: dict[str, tuple[float, float, float, int]]) -> tuple[float, float]:
    tw = lh = la = 0.0
    for sh, sa, w, _n in sources.values():
        lh += sh * w
        la += sa * w
        tw += w
    if tw <= 0:
        return LEAGUE_MU / 2, LEAGUE_MU / 2
    return lh / tw, la / tw


def estimate_lambdas(ev: dict) -> dict:
    """Ensemble lambda from every independent granular goal-rate source.

    v4.1: recentMatchDetails is outlier-trimmed (>=12-total games excluded)
    before venue splits; trim/affected flags ride along for selection gates.
    """
    stats = ev.get("stats") or {}
    half_mu = LEAGUE_MU / 2.0
    sources: dict[str, tuple[float, float, float, int]] = {}

    rmd_raw = stats.get("recentMatchDetails") or {}
    if _fixture_trim is not None:
        _trim = _fixture_trim(rmd_raw)
        rmd = {"home": _trim["home"], "away": _trim["away"]}
    else:
        _trim = {"excluded": [], "flagged": [], "affected": False,
                 "affected_reason": None}
        rmd = rmd_raw

    def attack_defence(att, n_att, dfn, n_dfn, hfa):
        a = shrunk(att, n_att, half_mu)
        d = shrunk(dfn, n_dfn, half_mu)
        if a is None or d is None:
            return None
        return clamp((a / half_mu) * (d / half_mu) * half_mu * hfa, 0.15, 4.5)

    rhome = venue_split(rmd.get("home") or [], "home")
    raway = venue_split(rmd.get("away") or [], "away")
    venue_home_used = rhome["n"] >= 2
    venue_away_used = raway["n"] >= 2

    # S1 venue-split recent goals
    s1h = attack_defence(rhome["gf"], rhome["n"], raway["ga"], raway["n"], 1.0)
    s1a = attack_defence(raway["gf"], raway["n"], rhome["ga"], rhome["n"], 1.0)
    if s1h is not None and s1a is not None:
        w = 0.30 if (venue_home_used and venue_away_used) else 0.22
        sources["venue-split recent goals"] = (s1h, s1a, w, min(rhome["n"], raway["n"]))

    # S2 season scoringConceding
    sc = stats.get("scoringConceding") or {}
    sch, sca = sc.get("home") or {}, sc.get("away") or {}
    s2h = attack_defence(sch.get("scored_avg"), sch.get("matches", 0), sca.get("conceded_avg"), sca.get("matches", 0), HFA)
    s2a = attack_defence(sca.get("scored_avg"), sca.get("matches", 0), sch.get("conceded_avg"), sch.get("matches", 0), 1.0 / HFA)
    if s2h is not None and s2a is not None:
        n2 = int(min(sch.get("matches", 0) or 0, sca.get("matches", 0) or 0))
        sources["season scoring/conceding"] = (s2h, s2a, 0.22, n2)

    # S3 season goals block
    gb = stats.get("goals") or {}
    gbh, gba = gb.get("home") or {}, gb.get("away") or {}
    s3h = attack_defence(gbh.get("avg_scored"), 8, gba.get("avg_conceded"), 8, HFA)
    s3a = attack_defence(gba.get("avg_scored"), 8, gbh.get("avg_conceded"), 8, 1.0 / HFA)
    if s3h is not None and s3a is not None:
        sources["season goals block"] = (s3h, s3a, 0.10, 8)

    # S4 xG attack x defence
    xg = ev.get("xg") or {}
    xh, xa = xg.get("home") or {}, xg.get("away") or {}
    xgf_h = num(xh.get("venueXgf")) if venue_home_used else None
    xga_a = num(xa.get("venueXga")) if venue_away_used else None
    xgf_h = xgf_h if xgf_h is not None else num(xh.get("xgf"))
    xga_a = xga_a if xga_a is not None else num(xa.get("xga"))
    xgf_a, xga_h = num(xa.get("xgf")), num(xh.get("xga"))
    if None not in (xgf_h, xga_a, xgf_a, xga_h):
        sources["xG attack x defence"] = (
            clamp((xgf_h * xga_a) / LEAGUE_MU, 0.15, 4.5),
            clamp((xgf_a * xga_h) / LEAGUE_MU, 0.15, 4.5),
            0.30,
            int(xh.get("venueN") or 0),
        )

    # S5 recentGoals block (used only when no real venue split exists)
    rg = stats.get("recentGoals") or {}
    rg_h, rg_a = rg.get("home") or {}, rg.get("away") or {}
    if "venue-split recent goals" not in sources:
        n5 = int(min(rg_h.get("n") or 0, rg_a.get("n") or 0))
        s5h = attack_defence(rg_h.get("scored_avg"), n5, rg_a.get("conceded_avg"), n5, HFA)
        s5a = attack_defence(rg_a.get("scored_avg"), n5, rg_h.get("conceded_avg"), n5, 1.0 / HFA)
        if s5h is not None and s5a is not None:
            sources["recent goals (last 5)"] = (s5h, s5a, 0.16, n5)

    # S6 standings goals/game
    st = stats.get("standings") or {}
    sth, sta = st.get("home") or {}, st.get("away") or {}
    if sth.get("played") and sta.get("played"):
        n6 = int(min(sth.get("played"), sta.get("played")))
        s6h = attack_defence((num(sth.get("gf")) or 0) / n6, n6, (num(sta.get("ga")) or 0) / n6, n6, HFA)
        s6a = attack_defence((num(sta.get("gf")) or 0) / n6, n6, (num(sth.get("ga")) or 0) / n6, n6, 1.0 / HFA)
        if s6h is not None and s6a is not None:
            sources["standings goals/game"] = (s6h, s6a, 0.14, n6)

    # S7 H2H goal rates (v4.1: stale-only samples gated off)
    h2h = h2h_rates(stats.get("h2h"))
    if h2h.get("n", 0) >= 2 and h2h.get("n_recent", 0) >= 1:
        hga, aga = h2h.get("home_goals_avg") or 0.0, h2h.get("away_goals_avg") or 0.0
        share_h = (hga / (hga + aga)) if (hga + aga) > 0.2 else 0.5
        tot = h2h["avg_total"]
        sources["H2H goal rates"] = (
            clamp(tot * share_h, 0.15, 4.5),
            clamp(tot * (1 - share_h), 0.15, 4.5),
            0.10,
            h2h["n"],
        )

    # S8 over/under hit-rate total calibration applied to the existing blend
    if sources:
        ou = stats.get("overunder") or {}
        ouh, oua = ou.get("home") or {}, ou.get("away") or {}
        hit25 = mean([num(ouh.get("over25_pct")), num(oua.get("over25_pct"))])
        hit15 = mean([num(ouh.get("over15_pct")), num(oua.get("over15_pct"))])
        mu_hit = _total_from_over25(hit25) if hit25 is not None else (
            _total_from_over15(hit15) if hit15 is not None else None)
        if mu_hit is not None:
            base = sum(v[0] + v[1] for v in sources.values()) / len(sources)
            scale = clamp(mu_hit / max(0.6, base), 0.75, 1.35)
            ref = _weighted_lambda(sources)
            sources["O/U hit-rates"] = (ref[0] * scale, ref[1] * scale, 0.12, 0)

    if not sources:
        return {
            "lh": half_mu * HFA, "la": half_mu, "sources": {}, "agreement": 0.0,
            "mu": LEAGUE_MU, "ht_share": HT_SHARE_DEFAULT, "venue_split_used": False,
            "has_real_xg": False, "source_count": 0,
            "trim_excluded": len(_trim.get("excluded", [])),
            "trim_flagged": len(_trim.get("flagged", [])),
            "outlier_affected": bool(_trim.get("affected")),
            "outlier_reason": _trim.get("affected_reason"),
        }

    lh, la = _weighted_lambda(sources)
    if not (venue_home_used and venue_away_used):
        lh *= HFA
        la /= HFA
    lh, la = clamp(lh, 0.15, 4.6), clamp(la, 0.15, 4.6)
    agreement = 1.0 - clamp(stdev([v[0] + v[1] for v in sources.values()]) / 0.90, 0.0, 1.0)

    shares: list[float] = []
    for k in ("home", "away"):
        d = sc.get(k) or {}
        h1, full = num(d.get("goals_1h_avg")), num(d.get("scored_avg"))
        if h1 is not None and full and full > 0.3:
            shares.append(clamp(h1 / full, 0.25, 0.60))
        p15 = num((ou.get(k) or {}).get("ht_over15_pct")) if sources else None
        if p15 is not None:
            shares.append(clamp(_total_from_over15(p15) / max(0.6, LEAGUE_MU), 0.25, 0.60))
    ht_share = mean(shares) if shares else HT_SHARE_DEFAULT

    return {
        "lh": lh, "la": la, "sources": sources, "agreement": agreement, "mu": lh + la,
        "ht_share": clamp(ht_share, 0.36, 0.56),
        "venue_split_used": bool(venue_home_used and venue_away_used),
        "has_real_xg": "xG attack x defence" in sources,
        "source_count": len(sources),
        "trim_excluded": len(_trim.get("excluded", [])),
        "trim_flagged": len(_trim.get("flagged", [])),
        "outlier_affected": bool(_trim.get("affected")),
        "outlier_reason": _trim.get("affected_reason"),
    }


# ---------------------------------------------------------------------------
# joint scoreline grid + marginals
# ---------------------------------------------------------------------------
class Grid:
    """One fixture's single joint distribution over (1H home, 1H away, 2H home,
    2H away) goals. Every market family is priced off this object so all quotes
    share the same underlying lambdas."""

    __slots__ = ("cells", "ft", "h1", "h2", "htft", "lh", "la", "ht_share", "maxg")

    def __init__(self, lh: float, la: float, ht_share: float):
        self.lh, self.la, self.ht_share = lh, la, ht_share
        p1h = poisson_pmf(lh * ht_share)
        p1a = poisson_pmf(la * ht_share)
        p2h = poisson_pmf(lh * (1 - ht_share))
        p2a = poisson_pmf(la * (1 - ht_share))
        cells: list[tuple[int, int, int, int, float]] = []
        tot = 0.0
        for h1, ph1 in enumerate(p1h):
            for a1, pa1 in enumerate(p1a):
                b = ph1 * pa1
                if b <= 0:
                    continue
                for h2, ph2 in enumerate(p2h):
                    for a2, pa2 in enumerate(p2a):
                        w = b * ph2 * pa2 * dc_tau(h1 + h2, a1 + a2, lh, la)
                        if w > 0:
                            cells.append((h1, a1, h2, a2, w))
                            tot += w
        self.cells = [(h1, a1, h2, a2, w / tot) for h1, a1, h2, a2, w in cells]

        ft: dict[tuple[int, int], float] = {}
        h1d: dict[tuple[int, int], float] = {}
        h2d: dict[tuple[int, int], float] = {}
        htft: dict[tuple[int, int, int, int], float] = {}
        for hh1, aa1, hh2, aa2, w in self.cells:
            ft[(hh1 + hh2, aa1 + aa2)] = ft.get((hh1 + hh2, aa1 + aa2), 0.0) + w
            h1d[(hh1, aa1)] = h1d.get((hh1, aa1), 0.0) + w
            h2d[(hh2, aa2)] = h2d.get((hh2, aa2), 0.0) + w
            r1 = 0 if hh1 > aa1 else (1 if hh1 == aa1 else 2)
            r2 = 0 if (hh1 + hh2) > (aa1 + aa2) else (1 if (hh1 + hh2) == (aa1 + aa2) else 2)
            htft[(r1, r2)] = htft.get((r1, r2), 0.0) + w
        self.ft, self.h1, self.h2, self.htft = ft, h1d, h2d, htft
        self.maxg = max(max(k) for k in ft) if ft else 0


def build_grid(lams: dict) -> Grid:
    return Grid(lams["lh"], lams["la"], lams["ht_share"])


# ---- generic grid queries -------------------------------------------------
def _sel(grid: dict, fn) -> float:
    return sum(p for k, p in grid.items() if fn(k))


def res(g: dict) -> dict[int, float]:
    """Result probabilities on a (home, away) grid: 0=home, 1=draw, 2=away."""
    out = [0.0, 0.0, 0.0]
    for (i, j), p in g.items():
        out[0 if i > j else (1 if i == j else 2)] += p
    return {0: out[0], 1: out[1], 2: out[2]}


def tot_ou(g: dict, line: float) -> tuple[float, float, float]:
    """Over/Under for total goals on a grid -> (over, under, push)."""
    over = under = push = 0.0
    for (i, j), p in g.items():
        t = i + j
        if abs(line - round(line)) < 1e-9 and t == int(line):
            push += p
        elif t > line:
            over += p
        else:
            under += p
    return over, under, push


def team_ou(g: dict, side: int, line: float) -> tuple[float, float, float]:
    """Over/Under for one team's goals on a grid; side 0=home, 1=away."""
    over = under = push = 0.0
    for k, p in g.items():
        v = k[side]
        if abs(line - round(line)) < 1e-9 and v == int(line):
            push += p
        elif v > line:
            over += p
        else:
            under += p
    return over, under, push


def hcp2(g: dict, home_hcp: float, side: str) -> tuple[float, float]:
    """Two-way handicap: home handicap applied, returns (win, push) for `side`."""
    win = push = 0.0
    for (i, j), p in g.items():
        adj = (i + home_hcp) - j
        if abs(adj) < 1e-9:
            push += p
        elif (adj > 0) == (side == "home"):
            win += p
    return win, push


def hcp3(g: dict, home_hcp: float, away_hcp: float) -> tuple[float, float, float]:
    out = [0.0, 0.0, 0.0]
    for (i, j), p in g.items():
        adj = (i + home_hcp) - (j + away_hcp)
        out[0 if adj > 0 else (1 if abs(adj) < 1e-9 else 2)] += p
    return out[0], out[1], out[2]


def btts(g: dict) -> tuple[float, float]:
    yes = sum(p for (i, j), p in g.items() if i >= 1 and j >= 1)
    return yes, 1.0 - yes


def clean_sheet(g: dict, side: str) -> float:
    """P(team keeps a clean sheet)."""
    idx = 1 if side == "home" else 0
    return sum(p for k, p in g.items() if k[idx] == 0)


def win_to_nil(g: dict, side: str) -> float:
    home = side == "home"
    tot_ = 0.0
    for (i, j), p in g.items():
        if home and i > j and j == 0:
            tot_ += p
        if not home and j > i and i == 0:
            tot_ += p
    return tot_


# ---------------------------------------------------------------------------
# corners / cards sub-models (separate granular stat families)
# ---------------------------------------------------------------------------
def corner_model(ev: dict) -> dict:
    """Team corner lambdas from recentCorners / recentCornersAgainst /
    possessionValue.corners_avg, cross-checked against shot volume."""
    stats = ev.get("stats") or {}
    rc = stats.get("recentCorners") or {}
    rca = stats.get("recentCornersAgainst") or {}
    pv = stats.get("possessionValue") or {}

    def team_lam(side: str) -> tuple[float | None, int]:
        s = "home" if side == "home" else "away"
        o = "away" if side == "home" else "home"
        parts: list[float] = []
        n = 0
        for_val, against_opp = num(rc.get(s)), num(rca.get(o))
        if for_val is not None and against_opp is not None:
            # own corners for + opponent's corners conceded, averaged
            parts.append((for_val + against_opp) / 2.0)
            n += 1
        elif for_val is not None:
            parts.append(for_val)
        elif against_opp is not None:
            parts.append(against_opp)
        season = num((pv.get(s) or {}).get("corners_avg"))
        if season is not None:
            parts.append(season)
        if not parts:
            return None, 0
        return mean(parts), len(parts)

    lh, nh = team_lam("home")
    la, na = team_lam("away")
    have = lh is not None and la is not None
    if not have:
        total = CORNER_MU
        share = 0.53
        lh = lh if lh is not None else total * share
        la = la if la is not None else total * (1 - share)
    # shots proxy only as a sanity flag
    shots = {}
    for s in ("home", "away"):
        d = pv.get(s) or {}
        vals = [num(d.get(k)) for k in ("shots_on_target_avg", "shots_off_target_avg", "shots_blocked_avg")]
        vals = [v for v in vals if v is not None]
        shots[s] = sum(vals) if vals else None
    return {
        "lh": clamp(lh, 1.0, 12.0),
        "la": clamp(la, 1.0, 12.0),
        "n_evidence": nh + na,
        "shots": shots,
        "have_recent": bool(rc.get("home") is not None or rc.get("away") is not None),
    }


def cards_model(ev: dict) -> dict:
    """Card lambdas from the disciplinary block (+ referee assignment when
    present). Falls back to the league prior."""
    stats = ev.get("stats") or {}
    disc = stats.get("disciplinary") or {}
    vals = []
    for s in ("home", "away"):
        d = disc.get(s) or {}
        y, r = num(d.get("yellow_avg")), num(d.get("red_avg"))
        if y is None and r is None:
            continue
        vals.append((y or 0.0) + (r or 0.0))
    ref = ev.get("referee") or {}
    ref_cards = None
    if isinstance(ref, dict):
        for k in ("cards_per_game", "cards_avg", "yellow_avg", "avg_cards"):
            ref_cards = num(ref.get(k))
            if ref_cards is not None:
                break
    lam_total = None
    n_ev = len(vals)
    if vals:
        lam_total = max(1.6, sum(vals))
    if ref_cards is not None and lam_total is not None:
        lam_total = 0.65 * lam_total + 0.35 * ref_cards
    elif ref_cards is not None:
        lam_total = ref_cards
    if lam_total is None:
        lam_total = CARDS_MU
    return {
        "lam_total": clamp(lam_total, 1.6, 8.5),
        "per_team": [(v / max(1, len(vals))) if vals else CARDS_MU / 2 for v in (vals or [1, 1])],
        "n_evidence": n_ev,
        "referee": ref_cards,
    }


# ---------------------------------------------------------------------------
# market math helpers
# ---------------------------------------------------------------------------
def implied(odds: float) -> float:
    return 1.0 / odds if odds and odds > 1.0 else 0.0


def devig(odds_list: list[float]) -> tuple[list[float], float]:
    """ADDITIVE (Shin-equivalent for two-way) de-vig — the ENGINE'S convention.

    [C8 parity 2026-09-27 — this used to normalise PROPORTIONALLY]
    The engine strips the margin additively (equal share per side, in probability
    space) in `packages/engine/src/markets/devig.ts`, and that file documents why
    the choice is not arbitrary: proportional scaling spreads the margin in
    proportion to each side's implied probability, which assumes the margin is
    evenly *proportional* — contradicted by the observed favourite-longshot bias
    (short prices are underpriced, longshots overpriced, under proportional
    de-vig). Additive corrects that and is mathematically identical to Shin for
    two-way books; the engine uses it for its BTTS/DNB books.

    WHY THIS MUST MATCH RATHER THAN DIFFER
    The audit publishes `edge = modelProb − marketFair`, and the engine's
    divergence report publishes the same difference from ITS fair price. Two
    conventions would mean those edges were not the same quantity: on a skewed
    three-way book the method difference alone reaches ~5pp on the favourite —
    larger than the 2pp minimum-edge gate. A "divergence finding" would then be
    partly a statement about our arithmetic instead of about the book, which is
    the one thing this report must never be. This mirrors a DEFINITION (how to
    strip a margin), not the model: the audit still derives every probability
    itself, so independence is intact.

    Exact mirror of `devigTwoWay`/`devigThreeWay` for n=2/n=3 and the natural
    additive generalisation for n>3 (`p_i − margin/n`). The engine returns
    `undefined` when any leg is missing/invalid (<=1) — here that is an empty
    fair list at overround 0, which the runner refuses to price off (see the
    `overround <= 0` guard in audit_run.main). Returns (fair probs, overround),
    where overround is Σ implied — still the raw book margin, unchanged by the
    method.
    """
    imps = [implied(o) for o in odds_list]
    # `is not None or not isfinite` matters: a NaN quote passes every naive
    # comparison (`nan <= 1.0` is False), so without the finiteness test it would
    # reach the sum and produce a "fair" price from a non-price. The engine's own
    # `!oddsA` guard rejects NaN for the same reason.
    if not odds_list or any(
        o is None or not math.isfinite(float(o)) or float(o) <= 1.0 for o in odds_list
    ):
        return [0.0] * len(imps), 0.0
    s = sum(imps)
    if s <= 0 or not math.isfinite(s):
        return [0.0] * len(imps), 0.0
    share = (s - 1.0) / len(imps)
    return [p - share for p in imps], s


def ev_of(p_win: float, p_push: float, odds: float) -> float:
    """Expected value per unit stake including push refunds."""
    p_lose = max(0.0, 1.0 - p_win - p_push)
    return p_win * (odds - 1.0) + p_push * 0.0 - p_lose


def stability(grid_fn, lams: dict) -> float:
    """Forecast stability: mean |dp| of headline markets when lambda +/-0.25."""
    base = {}
    for name, fn in _STABILITY_MARKETS:
        base[name] = fn(grid_fn(lams))
    deltas = []
    for dh, da in ((0.25, 0.0), (-0.25, 0.0), (0.0, 0.25), (0.0, -0.25)):
        alt = dict(lams)
        alt["lh"] = clamp(lams["lh"] + dh, 0.15, 4.6)
        alt["la"] = clamp(lams["la"] + da, 0.15, 4.6)
        g = grid_fn(alt)
        for name, fn in _STABILITY_MARKETS:
            deltas.append(abs(fn(g) - base[name]))
    return mean(deltas) or 0.0


def _p_over25(g: Grid) -> float:
    return tot_ou(g.ft, 2.5)[0]


def _p_btts(g: Grid) -> float:
    return btts(g.ft)[0]


def _p_homewin(g: Grid) -> float:
    return res(g.ft)[0]


_STABILITY_MARKETS = (
    ("o25", _p_over25),
    ("btts", _p_btts),
    ("1", _p_homewin),
)
