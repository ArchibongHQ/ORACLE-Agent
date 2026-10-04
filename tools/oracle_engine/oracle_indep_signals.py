"""ORACLE independent slate analysis — corroboration signal library.

Every candidate pick is scored on how many *independent* granular-sidecar data
fields agree with the selection. Each signal names the raw JSON path it came
from and the observed value, so the evidence is auditable and nothing is
fabricated.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .oracle_indep_model import (
    h2h_rates,
    mean,
    num,
    recent_rates,
    venue_split,
)

try:
    from .oracle_indep_hygiene import (
        anomaly_flags as _anomaly_flags,
        fixture_trim as _fixture_trim,
        null_census as _null_census,
    )
except ImportError:
    try:  # standalone use (module run directly, not as package)
        from oracle_indep_hygiene import (
            anomaly_flags as _anomaly_flags,
            fixture_trim as _fixture_trim,
            null_census as _null_census,
        )
    except ImportError:  # pragma: no cover - standalone use
        _fixture_trim = _null_census = _anomaly_flags = None


def _s(side: str) -> str:
    return "home" if side == "home" else "away"


def context(ev: dict, *, now: datetime | None = None) -> dict:
    """Pre-compute every raw-stat observation once per fixture."""
    st = ev.get("stats") or {}
    ctx: dict[str, Any] = {"ev": ev, "stats": st}

    rmd_raw = st.get("recentMatchDetails") or {}
    if _fixture_trim is not None:
        _trim = _fixture_trim(rmd_raw)
        rmd = {"home": _trim["home"], "away": _trim["away"]}
    else:
        _trim = {"excluded": [], "flagged": [], "affected": False,
                 "affected_reason": None}
        rmd = rmd_raw
    ctx["trim"] = {k: _trim[k] for k in ("excluded", "flagged", "affected", "affected_reason")}
    ctx["recent"] = {
        "home": recent_rates(rmd.get("home") or []),
        "away": recent_rates(rmd.get("away") or []),
    }
    ctx["halfsplit"] = {
        "home": half_split_rates(rmd.get("home") or []),
        "away": half_split_rates(rmd.get("away") or []),
    }
    ctx["venue"] = {
        "home": venue_split(rmd.get("home") or [], "home"),
        "away": venue_split(rmd.get("away") or [], "away"),
    }
    # [P1 §1.4 bug 7] `ours` lets `h2h_rates` ORIENT each meeting by the
    # per-meeting `home_team`. Without it the goal fields are summed
    # unoriented, reporting our team's average as the sum of its home and away
    # rates -- and the head-to-head draw count (which `draw_regime` reads) was
    # always 0 because it was never tallied.
    ctx["h2h"] = h2h_rates(st.get("h2h"), now=now, ours=(ev.get("home"), ev.get("away")))
    ctx["sc"] = st.get("scoringConceding") or {}
    ctx["ou"] = st.get("overunder") or {}
    ctx["st"] = st.get("standings") or {}
    ctx["form"] = st.get("form") or {}
    ctx["cong"] = st.get("congestion") or {}
    ctx["avail"] = ev.get("availability") or {}
    ctx["pv"] = st.get("possessionValue") or {}
    ctx["rc"] = st.get("recentCorners") or {}
    ctx["rca"] = st.get("recentCornersAgainst") or {}
    ctx["disc"] = st.get("disciplinary") or {}
    ctx["goals"] = st.get("goals") or {}
    ctx["rg"] = st.get("recentGoals") or {}

    xg = ev.get("xg") or {}
    ctx["xg"] = xg
    tot = None
    xh, xa = xg.get("home") or {}, xg.get("away") or {}
    if num(xh.get("xgf")) is not None and num(xa.get("xga")) is not None:
        tot = (num(xh.get("xgf")) or 0) + (num(xa.get("xga")) or 0)
    ctx["xg_total"] = tot
    # v4.2 item 3: previously-unmined granular blocks (modifiers, capped)
    ctx["topGoals"] = st.get("topGoals") or {}
    ctx["topAssists"] = st.get("topAssists") or {}
    ctx["squad"] = st.get("squadAverages") or {}
    ctx["commentary"] = st.get("commentary") or []
    ctx["venueRaw"] = st.get("venue") or {}
    ctx["profiles"] = st.get("teamProfiles") or {}
    return ctx


def _sig(label: str, value: Any, supports: bool | None) -> dict:
    return {"label": label, "value": value, "supports": supports}


def _cmp(value: float | None, thresh: float, higher_supports: bool) -> bool | None:
    if value is None:
        return None
    return (value >= thresh) if higher_supports else (value <= thresh)


def _cmp_margin(value: float | None, line: float, over: bool, margin: float | None = None) -> bool | None:
    """Line comparison that demands a real margin, so a low line (e.g. Over 0.5)
    is not 'confirmed' by a stat that is trivially above it."""
    if value is None or line is None:
        return None
    if margin is None:
        margin = max(0.25, 0.15 * line)
    return (value >= line + margin) if over else (value <= line - margin)


def half_split_rates(details: list[dict]) -> dict:
    """Per-team half goal rates computed directly from recentMatchDetails:
    1H goals = htGf/htGa, 2H goals = gf-htGf / ga-htGa."""
    n = h1f = h1a = h2f = h2a = ov1_15 = b1 = 0
    n15 = n05_1 = n05_2 = 0
    for m in details or []:
        gf, ga = num(m.get("gf")), num(m.get("ga"))
        hf, ha = num(m.get("htGf")), num(m.get("htGa"))
        if None in (gf, ga, hf, ha):
            continue
        n += 1
        h1f += hf
        h1a += ha
        h2f += gf - hf
        h2a += ga - ha
        if (hf + ha) > 0.5:
            n05_1 += 1
        if (hf + ha) > 1.5:
            ov1_15 += 1
        if (gf - hf) + (ga - ha) > 0.5:
            n05_2 += 1
        if hf >= 1 and ha >= 1:
            b1 += 1
    if not n:
        return {"n": 0}
    return {
        "n": n,
        "h1_total_avg": (h1f + h1a) / n,
        "h2_total_avg": (h2f + h2a) / n,
        "h1_own_avg": h1f / n,
        "h1_opp_avg": h1a / n,
        "h2_own_avg": h2f / n,
        "h2_opp_avg": h2a / n,
        "h1_over05": n05_1 / n,
        "h1_over15": ov1_15 / n,
        "h2_over05": n05_2 / n,
        "h1_btts": b1 / n,
    }


# ---------------------------------------------------------------------------
# goals family (total over/under, team totals, BTTS, halves)
# ---------------------------------------------------------------------------
def goals_signals(ctx: dict, lams: dict, side: str, line: float) -> list[dict]:
    """`side` is 'over' or 'under' relative to `line` total goals."""
    over = side == "over"
    out: list[dict] = []
    v, r = ctx["venue"], ctx["recent"]
    sc, ou, st = ctx["sc"], ctx["ou"], ctx["st"]

    # 1) venue-split recent goals (v4.1: needs n>=2 per side; thin pools
    # are reported, not counted — Huesca n=1 pooled 10.5 misled)
    vs = None
    vs_n = min(v["home"].get("n") or 0, v["away"].get("n") or 0)
    if v["home"].get("gf") is not None and v["away"].get("gf") is not None:
        vs = (v["home"]["gf"] or 0) + (v["away"]["gf"] or 0)
    out.append(_sig("venue-split goals scored (recentMatchDetails)",
                    _rnd(vs), _cmp_margin(vs, line, over) if vs_n >= 2 else None))

    # 2) venue-split concessions (same n>=2 gate)
    vc = None
    if v["home"].get("ga") is not None and v["away"].get("ga") is not None:
        vc = (v["home"]["ga"] or 0) + (v["away"]["ga"] or 0)
    out.append(_sig("venue-split goals conceded", _rnd(vc),
                    _cmp_margin(vc, line, over) if vs_n >= 2 else None))

    # 3) ensemble lambda total (model coherence context, not raw evidence)
    out.append(_sig("ensemble lambda total (context)", _rnd(lams["lh"] + lams["la"]), None))

    # 4) xG expected total
    out.append(_sig("xG for/against total", _rnd(ctx["xg_total"]), _cmp_margin(ctx["xg_total"], line, over)))

    # 5) season over-2.5 hit-rates (raw overunder block)
    oh, oa = ou.get("home") or {}, ou.get("away") or {}
    hit = mean([num(oh.get("over25_pct")), num(oa.get("over25_pct"))])
    hit_threshold = 0.5 if line <= 2.5 else 0.5
    out.append(_sig("season O2.5 hit-rate (both teams)", _pct(hit), _cmp(hit, hit_threshold, over)))

    # 6) recent scoreline over-2.5 rates (computed from recentMatchDetails)
    rec = mean([r["home"].get("over25"), r["away"].get("over25")])
    out.append(_sig("recent scoreline O2.5 rate", _pct(rec), _cmp(rec, 0.5, over)))

    # 6b) recent 1H / 2H over-0.5 rates (half-consistent raw evidence)
    hs = ctx["halfsplit"]
    h1r = mean([hs["home"].get("h1_over05"), hs["away"].get("h1_over05")])
    h2r = mean([hs["home"].get("h2_over05"), hs["away"].get("h2_over05")])
    out.append(_sig("recent 1H over-0.5 rate (half splits)", _pct(h1r),
                    _cmp(h1r, 0.5, over) if line <= 1.5 else None))
    out.append(_sig("recent 2H over-0.5 rate (half splits)", _pct(h2r),
                    _cmp(h2r, 0.5, over) if line <= 1.5 else None))

    # 7) H2H total-goals record (v4.1: >=3 meetings AND >=1 recent; stale
    # samples misled, e.g. Czechia v England)
    h = ctx["h2h"]
    h_ok = h.get("n", 0) >= 3 and h.get("n_recent", 0) >= 1
    out.append(_sig(f"H2H total goals avg (n={h.get('n', 0)}, recent={h.get('n_recent', 0)})", _rnd(h.get("avg_total")),
                    _cmp_margin(h.get("avg_total"), line, over) if h_ok else None))

    # 8) season goals-for per game (standings)
    sth, sta = st.get("home") or {}, st.get("away") or {}
    sgf = None
    if sth.get("played") and sta.get("played"):
        sgf = ((num(sth.get("gf")) or 0) + (num(sta.get("gf")) or 0)) / max(1, int(sth["played"]))
    out.append(_sig("standings goals-for per game", _rnd(sgf), _cmp_margin(sgf, line, over)))

    # 9) both-teams scoring rates (scoringConceding btts_rate)
    bh, ba = num((sc.get("home") or {}).get("btts_rate")), num((sc.get("away") or {}).get("btts_rate"))
    b = mean([bh, ba])
    out.append(_sig("season BTTS rate", _pct(b), _cmp(b, 0.5, over)))

    # 10) clean-sheet + failed-to-score rates (low-scoring evidence)
    cs = mean([num((sc.get("home") or {}).get("clean_sheet_rate")),
               num((sc.get("away") or {}).get("clean_sheet_rate"))])
    out.append(_sig("season clean-sheet rate", _pct(cs), _cmp(cs, 0.30, not over)))

    # 11) first-half goal rate (stabilises 1H lines; contextual for FT)
    h1 = mean([num((sc.get("home") or {}).get("goals_1h_avg")),
               num((sc.get("away") or {}).get("goals_1h_avg"))])
    out.append(_sig("season 1H goals avg (both)", _rnd(h1), None))

    # 12) rest days (fatigue suppresses goals)
    rest = mean([num((ctx["cong"].get("home") or {}).get("rest_days")),
                 num((ctx["cong"].get("away") or {}).get("rest_days"))])
    out.append(_sig("rest days since last match", _rnd(rest), _cmp(rest, 3.0, over)))

    # 13) availability index (missing key players suppress goals)
    ai = mean([num((ctx["avail"].get("home") or {}).get("idx")),
               num((ctx["avail"].get("away") or {}).get("idx"))])
    out.append(_sig("squad availability index", _rnd(ai), _cmp(ai, 0.5, over)))

    # 14) attacking shot volume (v4.1 half-credit: SOT volume preceded six
    # goalless losses on 09-29 — counts only at >=14 when feed anomaly present)
    sv = mean([_shot_volume(ctx["pv"].get("home")), _shot_volume(ctx["pv"].get("away"))])
    _sot_anom = any("SOT-" in f for f in (_anomaly_flags(ctx["ev"]) if _anomaly_flags else []))
    out.append(_sig("season shot volume (SoT+off+blocked)" + (" [half-credit]" if _sot_anom else ""),
                    _rnd(sv), _cmp(sv, 14.0 if _sot_anom else 12.0, over)))

    # 15) season goals block (avg scored + conceded)
    gh, ga = ctx["goals"].get("home") or {}, ctx["goals"].get("away") or {}
    gblk = None
    if gh and ga:
        vals = [num(gh.get("avg_scored")), num(gh.get("avg_conceded")),
                num(ga.get("avg_scored")), num(ga.get("avg_conceded"))]
        if None not in vals:
            gblk = (vals[0] + vals[1] + vals[2] + vals[3]) / 2.0
    out.append(_sig("season goals block avg total", _rnd(gblk), _cmp_margin(gblk, line, over)))
    return out


def half_total_signals(ctx: dict, lams: dict, half: str, line: float, over: bool) -> list[dict]:
    """1H/2H total-goals evidence built from raw half-split data
    (recentMatchDetails htGf/htGa and the overunder half hit-rates)."""
    hs = ctx["halfsplit"]
    sc = ctx["sc"]
    ou = ctx["ou"]
    out: list[dict] = []
    is_h1 = half == "1H"

    if is_h1:
        rawh = mean([num((sc.get(k) or {}).get("goals_1h_avg")) for k in ("home", "away")])
        out.append(_sig("season 1H goals avg per team (both)",
                        _rnd(rawh), _cmp_margin(rawh, line / 2.0, over)))
        hit05 = mean([num((ou.get(k) or {}).get("ht_over05_pct")) for k in ("home", "away")])
        out.append(_sig("season 1H over-0.5 hit-rate", _pct(hit05),
                        _cmp(hit05, 0.5, over) if line <= 1.0 else None))
        hit15 = mean([num((ou.get(k) or {}).get("ht_over15_pct")) for k in ("home", "away")])
        out.append(_sig("season 1H over-1.5 hit-rate", _pct(hit15),
                        _cmp(hit15, 0.5, over) if 1.0 < line <= 2.0 else None))
        r1 = mean([hs["home"].get("h1_total_avg"), hs["away"].get("h1_total_avg")])
        out.append(_sig(f"recent 1H total goals avg (n={hs['home'].get('n', 0)}/{hs['away'].get('n', 0)})",
                        _rnd(r1), _cmp_margin(r1, line, over)))
        rr = mean([hs["home"].get("h1_over05"), hs["away"].get("h1_over05")])
        out.append(_sig("recent 1H over-0.5 rate", _pct(rr),
                        _cmp(rr, 0.55, over) if line <= 1.0 else None))
        rr15 = mean([hs["home"].get("h1_over15"), hs["away"].get("h1_over15")])
        out.append(_sig("recent 1H over-1.5 rate", _pct(rr15),
                        _cmp(rr15, 0.4, over) if 1.0 < line <= 2.0 else None))
        share = lams["ht_share"]
        out.append(_sig("model 1H share of expected goals (context)", _rnd(share), None))
    else:
        r2 = mean([hs["home"].get("h2_total_avg"), hs["away"].get("h2_total_avg")])
        out.append(_sig(f"recent 2H total goals avg (n={hs['home'].get('n', 0)}/{hs['away'].get('n', 0)})",
                        _rnd(r2), _cmp_margin(r2, line, over)))
        rr = mean([hs["home"].get("h2_over05"), hs["away"].get("h2_over05")])
        out.append(_sig("recent 2H over-0.5 rate", _pct(rr),
                        _cmp(rr, 0.55, over) if line <= 1.0 else None))
        ft_tot = lams["lh"] + lams["la"]
        h1_est = (ft_tot) * lams["ht_share"]
        out.append(_sig("model 1H lambda total (context)", _rnd(h1_est), None))
        out.append(_sig("model 2H lambda total (context)", _rnd(ft_tot - h1_est), None))

    # shared context signals
    out.append(_sig("recent scoreline O2.5 rate",
                    _pct(mean([ctx["recent"]["home"].get("over25"), ctx["recent"]["away"].get("over25")])),
                    None))
    out.append(_sig("venue-split goals scored (recentMatchDetails)",
                    _rnd(None if (ctx["venue"]["home"].get("gf") is None or ctx["venue"]["away"].get("gf") is None)
                         else ctx["venue"]["home"]["gf"] + ctx["venue"]["away"]["gf"]),
                    _cmp_margin(None if (ctx["venue"]["home"].get("gf") is None or ctx["venue"]["away"].get("gf") is None)
                                else ctx["venue"]["home"]["gf"] + ctx["venue"]["away"]["gf"], line * 2.0, over)))
    return out


def half_scoring_signals(ctx: dict, lams: dict, side: str, want_both: bool) -> list[dict]:
    """Evidence for 'team to score in both halves' (Yes) or its No."""
    hs = ctx["halfsplit"]
    sc, ou = ctx["sc"], ctx["ou"]
    own = "home" if side == "home" else "away"
    opp = "away" if own == "home" else "home"
    h = hs[own]
    out: list[dict] = []
    out.append(_sig(f"{own} recent 1H goals avg", _rnd(h.get("h1_own_avg")),
                    _cmp(h.get("h1_own_avg"), 0.5, want_both)))
    out.append(_sig(f"{own} recent 2H goals avg", _rnd(h.get("h2_own_avg")),
                    _cmp(h.get("h2_own_avg"), 0.5, want_both)))
    out.append(_sig(f"{own} season 1H goals avg", _rnd(num((sc.get(own) or {}).get("goals_1h_avg"))),
                    _cmp(num((sc.get(own) or {}).get("goals_1h_avg")), 0.5, want_both)))
    out.append(_sig(f"{own} season 1H scoring rate", _pct(num((sc.get(own) or {}).get("scoring_1h_rate"))),
                    _cmp(num((sc.get(own) or {}).get("scoring_1h_rate")), 0.65, want_both)))
    out.append(_sig(f"{own} season goals scored avg", _rnd(num((sc.get(own) or {}).get("scored_avg"))),
                    _cmp(num((sc.get(own) or {}).get("scored_avg")), 1.4, want_both)))
    out.append(_sig(f"{own} failed-to-score rate", _pct(num((sc.get(own) or {}).get("failed_to_score_rate"))),
                    _cmp(num((sc.get(own) or {}).get("failed_to_score_rate")), 0.30, not want_both)))
    out.append(_sig(f"{own} 1H over-0.5 hit-rate", _pct(num((ou.get(own) or {}).get("ht_over05_pct"))),
                    _cmp(num((ou.get(own) or {}).get("ht_over05_pct")), 0.6, want_both)))
    out.append(_sig(f"{opp} season clean-sheet rate", _pct(num((sc.get(opp) or {}).get("clean_sheet_rate"))),
                    _cmp(num((sc.get(opp) or {}).get("clean_sheet_rate")), 0.30, not want_both)))
    out.append(_sig(f"{own} xG for per match", _rnd(num((ctx["xg"].get(own) or {}).get("xgf"))),
                    _cmp(num((ctx["xg"].get(own) or {}).get("xgf")), 1.3, want_both)))
    return out


def _shot_volume(d: dict | None) -> float | None:
    d = d or {}
    vals = [num(d.get(k)) for k in ("shots_on_target_avg", "shots_off_target_avg", "shots_blocked_avg")]
    vals = [v for v in vals if v is not None]
    return sum(vals) if vals else None


def _rnd(v: Any) -> Any:
    if isinstance(v, (int, float)):
        return round(float(v), 2)
    return v


def _pct(v: Any) -> str | None:
    if isinstance(v, (int, float)):
        return f"{round(v * 100)}%"
    return None


def btts_signals(ctx: dict, lams: dict, side: str) -> list[dict]:
    """`side` is 'yes' or 'no'."""
    yes = side == "yes"
    sc = ctx["sc"]
    out: list[dict] = []
    bh, ba = num((sc.get("home") or {}).get("btts_rate")), num((sc.get("away") or {}).get("btts_rate"))
    b = mean([bh, ba])
    out.append(_sig("season BTTS rate (scoringConceding)", _pct(b), _cmp(b, 0.5, yes)))
    rec = mean([ctx["recent"]["home"].get("btts"), ctx["recent"]["away"].get("btts")])
    out.append(_sig("recent scoreline BTTS rate", _pct(rec), _cmp(rec, 0.5, yes)))
    h = ctx["h2h"]
    h_ok = h.get("n", 0) >= 3 and h.get("n_recent", 0) >= 1
    out.append(_sig(f"H2H BTTS rate (n={h.get('n', 0)}, recent={h.get('n_recent', 0)})", _pct(h.get("btts")),
                    _cmp(h.get("btts"), 0.5, yes) if h_ok else None))
    fts = mean([num((sc.get("home") or {}).get("failed_to_score_rate")),
                num((sc.get("away") or {}).get("failed_to_score_rate"))])
    out.append(_sig("season failed-to-score rate", _pct(fts), _cmp(fts, 0.30, not yes)))
    cs = mean([num((sc.get("home") or {}).get("clean_sheet_rate")),
               num((sc.get("away") or {}).get("clean_sheet_rate"))])
    out.append(_sig("season clean-sheet rate", _pct(cs), _cmp(cs, 0.30, not yes)))
    sc_h, sc_a = num((sc.get("home") or {}).get("scored_avg")), num((sc.get("away") or {}).get("scored_avg"))
    both = (min(sc_h, sc_a) if (sc_h is not None and sc_a is not None) else None)
    out.append(_sig("min(season goals scored avg)", _rnd(both), _cmp(both, 0.9, yes)))
    xg = ctx["xg"]
    xgf_h, xgf_a = num((xg.get("home") or {}).get("xgf")), num((xg.get("away") or {}).get("xgf"))
    xmin = min(xgf_h, xgf_a) if (xgf_h is not None and xgf_a is not None) else None
    out.append(_sig("min(xG for)", _rnd(xmin), _cmp(xmin, 1.0, yes)))
    out.append(_sig("ensemble lambda min", _rnd(min(lams["lh"], lams["la"])),
                    _cmp(min(lams["lh"], lams["la"]), 0.95, yes)))
    sv = mean([_shot_volume(ctx["pv"].get("home")), _shot_volume(ctx["pv"].get("away"))])
    out.append(_sig("season shot volume (SoT+off+blocked)", _rnd(sv), _cmp(sv, 12.0, yes)))
    return out


def team_total_signals(ctx: dict, lams: dict, side: str, line: float, over: bool,
                       share: float = 1.0, half: str = "FT") -> list[dict]:
    """Team total goals over/under. `side` is 'home' or 'away'.

    `share` scales full-time season rates down to a single half when a 1H/2H
    team-total market is being priced, so comparisons stay like-for-like.
    """
    v, r, sc, st = ctx["venue"], ctx["recent"], ctx["sc"], ctx["st"]
    pv, rg = ctx["pv"], ctx["rg"]
    hs = ctx["halfsplit"]
    own = "home" if side == "home" else "away"
    opp = "away" if own == "home" else "home"
    out: list[dict] = []

    def g(block: dict, key: str):
        return num((block or {}).get(key))

    def kp(val):
        return None if val is None else val * share

    tag = "" if half == "FT" else f" [{half}-adjusted]"

    # --- rate-based evidence (dominant for low lines) ----------------------
    if half == "FT":
        rn = r[own].get("n") or 0
        rate = (1 - (r[own].get("failed_to_score") or 0)) if rn else None
        out.append(_sig(f"{own} recent matches scoring ({rn} games)", _pct(rate), _cmp(rate, 0.75, over)))
    else:
        h = hs[own]
        avg = h.get("h1_own_avg" if half == "1H" else "h2_own_avg")
        out.append(_sig(f"{own} recent {half} goals avg ({h.get('n', 0)} games)",
                        _rnd(avg), _cmp_margin(avg, line, over)))
        if half == "1H":
            out.append(_sig(f"{own} season 1H scoring rate", _pct(g(sc.get(own), "scoring_1h_rate")),
                            _cmp(g(sc.get(own), "scoring_1h_rate"), 0.60, over)))
        else:
            out.append(_sig(f"{own} recent 2H over-0.5 rate", _pct(h.get("h2_over05")),
                            _cmp(h.get("h2_over05"), 0.60, over) if line <= 1.0 else None))

    out.append(_sig(f"{own} season scored avg{tag}", _rnd(kp(g(sc.get(own), "scored_avg"))),
                    _cmp_margin(kp(g(sc.get(own), "scored_avg")), line, over)))
    out.append(_sig(f"{own} recent goals scored avg{tag}", _rnd(kp(g(rg.get(own), "scored_avg"))),
                    _cmp_margin(kp(g(rg.get(own), "scored_avg")), line, over)))
    out.append(_sig(f"{own} venue-split goals scored{tag}", _rnd(kp(v[own].get("gf"))),
                    _cmp_margin(kp(v[own].get("gf")), line, over) if half == "FT" else None))
    out.append(_sig(f"{own} xG for{tag}", _rnd(kp(g(ctx["xg"].get(own), "xgf"))),
                    _cmp_margin(kp(g(ctx["xg"].get(own), "xgf")), line, over)))
    out.append(_sig(f"{own} ensemble lambda{tag} (context)",
                    _rnd(kp(lams["lh"] if own == "home" else lams["la"])), None))
    out.append(_sig(f"{opp} season conceded avg{tag}", _rnd(kp(g(sc.get(opp), "conceded_avg"))),
                    _cmp_margin(kp(g(sc.get(opp), "conceded_avg")), line, over)))
    out.append(_sig(f"{opp} venue-split goals conceded{tag}", _rnd(kp(v[opp].get("ga"))),
                    _cmp_margin(kp(v[opp].get("ga")), line, over) if half == "FT" else None))
    out.append(_sig(f"{opp} clean-sheet rate", _pct(g(sc.get(opp), "clean_sheet_rate")),
                    _cmp(g(sc.get(opp), "clean_sheet_rate"), 0.30, not over)))
    out.append(_sig(f"{own} failed-to-score rate", _pct(g(sc.get(own), "failed_to_score_rate")),
                    _cmp(g(sc.get(own), "failed_to_score_rate"), 0.30, not over)
                    if g(sc.get(own), "failed_to_score_rate") is not None
                    else _cmp(r[own].get("failed_to_score"), 0.30, not over)))
    # note: sc-first, recent-derived fallback (v4.1 FTS priority); label keeps
    # the sc name with fallback marker when used
    if g(sc.get(own), "failed_to_score_rate") is None and r[own].get("failed_to_score") is not None:
        out[-1]["label"] = f"{own} failed-to-score rate [MD fallback]"
    gf, played = g(st.get(own), "gf"), g(st.get(own), "played")
    per_game = kp((gf / played) if (gf is not None and played) else None)
    out.append(_sig(f"{own} standings goals/game{tag}", _rnd(per_game),
                    _cmp_margin(per_game, line, over) if half == "FT" else None))
    out.append(_sig(f"{own} shot volume (SoT+off+blocked)", _rnd(_shot_volume(pv.get(own))),
                    _cmp(_shot_volume(pv.get(own)), 12.0, over)))
    ov15 = g(ctx["ou"].get(own), "over15_pct")
    out.append(_sig(f"{own} season O1.5 hit-rate", _pct(ov15),
                    _cmp(ov15, 0.60, over) if half == "FT" else None))
    h2 = ctx["h2h"]
    key = "home_goals_avg" if own == "home" else "away_goals_avg"
    h2_ok = h2.get("n", 0) >= 3 and h2.get("n_recent", 0) >= 1
    out.append(_sig(f"H2H {own} goals avg (n={h2.get('n', 0)}, recent={h2.get('n_recent', 0)})", _rnd(kp(h2.get(key))),
                    _cmp_margin(kp(h2.get(key)), line, over) if h2_ok else None))
    out.append(_sig(f"{own} rest days", _rnd(g(ctx["cong"].get(own), "rest_days")),
                    _cmp(g(ctx["cong"].get(own), "rest_days"), 3.0, over)))
    return out


def result_signals(ctx: dict, lams: dict, side: str) -> list[dict]:
    """1X2 / DC / DNB / AH directional evidence. `side` in home|away|draw."""
    st, form, sc = ctx["st"], ctx["form"], ctx["sc"]
    pv, h2h, cong, avail = ctx["pv"], ctx["h2h"], ctx["cong"], ctx["avail"]

    def per_game(block: dict, key: str):
        val, pl = num((block or {}).get(key)), num((block or {}).get("played"))
        return (val / pl) if (val is not None and pl) else None

    def form_pts(block: dict):
        s = (block or {}).get("last5")
        if not s:
            return None
        return float(sum(3 if ch == "W" else (1 if ch == "D" else 0) for ch in s))

    def g(block: dict, key: str):
        return num((block or {}).get(key))

    rows: list[tuple[str, Any, Any, float]] = [
        ("standings points-per-game", per_game(st.get("home"), "points"), per_game(st.get("away"), "points"), 0.25),
        ("standings goal-diff per game", per_game(st.get("home"), "diff"), per_game(st.get("away"), "diff"), 0.30),
        ("standings season goal difference", g(st.get("home"), "diff"), g(st.get("away"), "diff"), 2.0),
        ("form last-5 points", form_pts(form.get("home")), form_pts(form.get("away")), 2.0),
        ("venue-split goals scored", ctx["venue"]["home"].get("gf"), ctx["venue"]["away"].get("gf"), 0.35),
        ("venue-split goals conceded", ctx["venue"]["home"].get("ga"), ctx["venue"]["away"].get("ga"), 0.35),
        ("xG for", g((ctx["xg"] or {}).get("home"), "xgf"), g((ctx["xg"] or {}).get("away"), "xgf"), 0.30),
        ("ensemble lambda", lams["lh"], lams["la"], 0.30),
        ("season goals scored avg", g(sc.get("home"), "scored_avg"), g(sc.get("away"), "scored_avg"), 0.30),
        ("season goals conceded avg", g(sc.get("home"), "conceded_avg"), g(sc.get("away"), "conceded_avg"), 0.30),
        ("season clean-sheet rate", g(sc.get("home"), "clean_sheet_rate"), g(sc.get("away"), "clean_sheet_rate"), 0.25),
        ("shot volume (SoT+off+blocked)", _shot_volume(pv.get("home")), _shot_volume(pv.get("away")), 2.5),
        ("squad availability index", g(avail.get("home"), "idx"), g(avail.get("away"), "idx"), 0.15),
        ("rest days", g(cong.get("home"), "rest_days"), g(cong.get("away"), "rest_days"), 1.5),
        ("H2H win count", h2h.get("home_wins"), h2h.get("away_wins"), 0.5),
        ("possession share %", g(pv.get("home"), "possession_pct_avg"), g(pv.get("away"), "possession_pct_avg"), 4.0),
    ]

    out: list[dict] = []
    for label, hv, av, tol in rows:
        hvf, avf = num(hv), num(av)
        if hvf is None or avf is None:
            out.append(_sig(label, None, None))
            continue
        shown = f"H {_rnd(hvf)} / A {_rnd(avf)}"
        if side == "draw":
            ok = abs(hvf - avf) <= tol
        elif side == "home":
            ok = (hvf - avf) > tol * 0.5
        else:
            ok = (avf - hvf) > tol * 0.5
        out.append(_sig(label, shown, ok))
    return out


def corners_signals(ctx: dict, cm: dict, side: str, line: float | None = None) -> list[dict]:
    """Corner-market evidence. `side` in over|under|home|away."""
    rc, rca, pv = ctx["rc"], ctx["rca"], ctx["pv"]

    def g(block: dict, key: str):
        return num((block or {}).get(key))

    out: list[dict] = []
    h_for, a_for = g(rc, "home"), g(rc, "away")
    h_ag, a_ag = g(rca, "home"), g(rca, "away")
    if line is not None and side in ("over", "under"):
        over = side == "over"
        if h_for is not None and a_for is not None:
            out.append(_sig("recentCorners total", _rnd(h_for + a_for), _cmp(h_for + a_for, line, over)))
        if h_ag is not None and a_ag is not None:
            out.append(_sig("recentCornersAgainst total (opponent corners)",
                            _rnd(h_ag + a_ag), _cmp(h_ag + a_ag, line, over)))
        sh = g(pv.get("home"), "corners_avg")
        sa = g(pv.get("away"), "corners_avg")
        if sh is not None and sa is not None:
            out.append(_sig("season corners_avg total", _rnd(sh + sa), _cmp(sh + sa, line, over)))
        sv = mean([_shot_volume(pv.get("home")), _shot_volume(pv.get("away"))])
        out.append(_sig("season shot volume (corner proxy)", _rnd(sv), _cmp(sv, 12.0, over)))
        out.append(_sig("model corner lambda total", _rnd(cm["lh"] + cm["la"]),
                        _cmp(cm["lh"] + cm["la"], line, over)))
        return out

    own = side
    opp = "away" if own == "home" else "home"
    if h_for is not None and a_for is not None:
        out.append(_sig(f"recentCorners {own} vs {opp}",
                        f"{_rnd(g(rc, own))} vs {_rnd(g(rc, opp))}",
                        (g(rc, own) or 0) > (g(rc, opp) or 0)))
    if h_ag is not None and a_ag is not None:
        out.append(_sig(f"corners conceded by {opp}", _rnd(g(rca, opp)),
                        (g(rca, opp) or 0) > (g(rca, own) or 0)))
    sh = g(pv.get(own), "corners_avg")
    sa = g(pv.get(opp), "corners_avg")
    if sh is not None and sa is not None:
        out.append(_sig(f"season corners_avg {own} vs {opp}", f"{_rnd(sh)} vs {_rnd(sa)}", sh > sa))
    out.append(_sig(f"model corner lambda {own} vs {opp}",
                    f"{_rnd(cm['lh'] if own == 'home' else cm['la'])} vs "
                    f"{_rnd(cm['la'] if own == 'home' else cm['lh'])}",
                    (cm["lh"] if own == "home" else cm["la"]) > (cm["la"] if own == "home" else cm["lh"])))
    pv_own, pv_opp = g(pv.get(own), "possession_pct_avg"), g(pv.get(opp), "possession_pct_avg")
    if pv_own is not None and pv_opp is not None:
        out.append(_sig(f"possession {own} vs {opp}", f"{_rnd(pv_own)} vs {_rnd(pv_opp)}", pv_own > pv_opp))
    return out


def cards_signals(ctx: dict, cards: dict, side: str, line: float | None = None) -> list[dict]:
    """Card-market evidence from the disciplinary block (+ referee if present)."""
    yh, ya = ctx["disc"].get("home") or {}, ctx["disc"].get("away") or {}
    out: list[dict] = []
    if line is None:
        return out
    over = side == "over"
    th = (num(yh.get("yellow_avg")) or 0) + (num(ya.get("yellow_avg")) or 0)
    rh = (num(yh.get("red_avg")) or 0) + (num(ya.get("red_avg")) or 0)
    out.append(_sig("disciplinary total yellows avg", _rnd(th), _cmp(th, line, over)))
    out.append(_sig("disciplinary total reds avg", _rnd(rh), _cmp(rh, line * 0.15, over)))
    out.append(_sig("model cards lambda total", _rnd(cards["lam_total"]), _cmp(cards["lam_total"], line, over)))
    if ctx["disc"].get("home"):
        out.append(_sig("home total_avg cards", _rnd(num(yh.get("total_avg"))), None))
    if ctx["disc"].get("away"):
        out.append(_sig("away total_avg cards", _rnd(num(ya.get("total_avg"))), None))
    return out
