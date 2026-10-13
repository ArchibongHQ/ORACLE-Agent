"""[2026-10-12] The twelfth daily slip CORNERS, "Corners Only" (spec §20, METHOD_VERSION 2026-10-12.3).

Plain English: for every analysed fixture whose two teams average a lot of
corners ("corners rich"), price the corner Overs the bookmaker offers (match
total, home-team total, away-team total), let each corner data group (recent
5 matches, season averages) vote green when its own chance beats the
bookmaker's fair chance by 2 points, keep the Over with the most green groups
(then the lowest odds) and pack up to 39 such legs into one slip. Corner
Unders are never priced or booked.

Team-vs-total game-state rule (WP6, §20.8): a home/away team-total Over ships
only when the backed team is not a strong favorite (its 1X2 Shin fair is below
``P.corners.fav_fair_max``); a favorite-backed team line reroutes to the
fixture's qualifying total-line Over (same line when offered, else nearest),
and a favorite with no qualifying total yields no leg (GAME_STATE).

Normative source: ``docs/method/ORACLE_METHOD.md`` §20 and
``contract/method_params.json`` (``corners.slip``). The reference profile
never reaches this module.
"""
from __future__ import annotations

import math

from . import market_scorer as MS
from . import slate_calibration as SC
from .directive import METHOD_PARAMS
from .source_families import num

_P = METHOD_PARAMS
_CS, _FL, _G = _P["corners"]["slip"], _P["flags"], _P["gates"]
KIND = "CORNERS"
DESCRIPTION = "Corners Only: corners-rich fixtures, the corner Over (total / home / away) with the most green groups"
GROUPS = ("Recent5", "SeasonTable")
_MARKETS = (("T", "Corners - Over/Under", "cor_t_o", "total_lines"),
            ("H", "Home Team Total Corners", "cor_h_o", "team_lines"),
            ("A", "Away Team Total Corners", "cor_a_o", "team_lines"))


def _clamp(x: float) -> float:
    lo, hi = _P["corners"]["lambda_clamp"]
    return min(hi, max(lo, x))


def _fav_max() -> float:
    """§20.8 WP6 threshold: the backed team is a strong favorite at/above this 1X2 Shin fair."""
    try:
        return float((_P.get("corners") or {}).get("fav_fair_max", 0.60))
    except (TypeError, ValueError):
        return 0.60


def _fav_fairs(ev: dict) -> tuple[float | None, float | None]:
    """§20.8 WP6 ``(home, away)`` 1X2 Shin fairs, or ``(None, None)`` when the
    1X2 book is missing a priced outcome (rule na: the team line stands)."""
    try:
        book = MS.market_book(ev).get(("1X2", "")) or {}
    except (AttributeError, TypeError):
        return None, None
    h, d, a = book.get("Home"), book.get("Draw"), book.get("Away")
    if not h or not d or not a:
        return None, None
    try:
        f = MS.shin([h, d, a])
    except (ValueError, ZeroDivisionError):
        return None, None
    return f[0], f[2]


def _nearest_total(qs: list[dict], line: float | None) -> dict | None:
    """§20.8 WP6 reroute target: the qualifying total-line Over at the same line
    when offered, else the nearest line (ties by ``K_c``, canonical first)."""
    tots = [c for c in qs if c.get("subject") == "T"]
    if not tots:
        return None
    try:
        base = float(line)
    except (TypeError, ValueError):
        return max(tots, key=k_c)
    gap = min(abs(float(c.get("line")) - base) for c in tots)
    near = [c for c in tots if abs(float(c.get("line")) - base) == gap]
    return max(near, key=k_c)                      # max keeps the first maximal row (canonical order)


def corner_groups(ev: dict) -> dict:
    """§20.2 ``{group: {lh, la, lt, w, n_home, n_away}}`` for the applicable corner groups."""
    st = ev.get("stats") or {}
    out = {}
    rc, rca = st.get("recentCorners") or {}, st.get("recentCornersAgainst") or {}
    rg = st.get("recentGoals") or {}
    v = [num(rc.get("home")), num(rc.get("away")), num(rca.get("home")), num(rca.get("away"))]
    nh, na = num((rg.get("home") or {}).get("n")), num((rg.get("away") or {}).get("n"))
    if None not in v and nh is not None and na is not None and min(nh, na) >= _CS["min_samples"]:
        lh, la = _clamp((v[0] + v[3]) / 2), _clamp((v[1] + v[2]) / 2)
        out["Recent5"] = dict(lh=lh, la=la, lt=lh + la, w=_P["families"]["recent_weight"], n_home=nh, n_away=na)
    pv, sd = st.get("possessionValue") or {}, st.get("standings") or {}
    ch, ca = num((pv.get("home") or {}).get("corners_avg")), num((pv.get("away") or {}).get("corners_avg"))
    ph, pa = num((sd.get("home") or {}).get("played")), num((sd.get("away") or {}).get("played"))
    if None not in (ch, ca, ph, pa) and min(ph, pa) >= _CS["min_samples"]:
        lh, la = _clamp(ch), _clamp(ca)
        out["SeasonTable"] = dict(lh=lh, la=la, lt=lh + la, w=_CS["season_weight"], n_home=ph, n_away=pa)
    return out


def pois_over(lam: float, line: float) -> float:
    """§20.5 ``P(Poisson(lam) > line)`` for a half line."""
    lam = max(lam, 1e-6)
    return 1 - sum(math.exp(-lam + c * math.log(lam) - math.lgamma(c + 1)) for c in range(int(math.floor(line)) + 1))


def _rows() -> list[tuple]:
    """§20.4 canonical order: (subject, market name, market_id, line)."""
    return [(s, name, f"{pre}{f'{L:g}'.replace('.', '')}", float(L))
            for s, name, pre, key in _MARKETS for L in sorted(_CS[key])]


def why_not(c: dict, eligible: bool) -> str | None:
    """§20.7 first failing letter, or None when the candidate qualifies."""
    if not eligible:
        return "a"
    if not (_CS["odds_min"] <= c["odds"] <= _G["odds_max"]):
        return "b"
    if len(c["green_groups"]) < _CS["min_green_groups"] or len(c["opposing_groups"]) > _CS["max_opposing"]:
        return "c"
    if c["g"] < _CS["g_min"]:
        return "d"
    if abs(c["g"]) > _G["veto_abs_gap"]:
        return "e"
    return None


def score_corners(ev: dict, devig: str, recal_c: dict | None, w_c: float | None) -> dict:
    """§20.2-§20.7 record block ``corners`` for one analysed fixture.

    ``recal_c`` = the slate's class-C ``{a, b}`` (None = identity); ``w_c`` the
    §17.2 class-C shrink weight (None = no shrink, ``p = p_vote``)."""
    grp = corner_groups(ev)
    E = sum(g["lt"] for g in grp.values()) / len(grp) if grp else None
    if not grp:
        reason = "no corner data"
    elif len(grp) < _CS["min_groups"]:
        reason = "corner data incomplete"
    elif E < _CS["rich_min_total"]:
        reason = "not corners rich"
    else:
        reason = None
    eligible = reason is None
    ab = (recal_c["a"], recal_c["b"]) if recal_c else (0.0, 1.0)
    am = MS.market_book(ev)
    cands = []
    for subj, name, mid, L in _rows():
        ls = f"{L:g}"
        book = am.get((name, f"total={ls}")) or {}
        o, ou = book.get(f"Over {ls}"), book.get(f"Under {ls}")
        if not o or not ou or not grp:
            continue
        fair = MS._two(o, ou, devig)
        per = {}
        for k in GROUPS:
            if k in grp:
                lam = grp[k]["lt"] if subj == "T" else grp[k]["lh"] if subj == "H" else grp[k]["la"]
                pr = pois_over(lam, L)
                pv = SC.recal(pr, ab)
                vote = ("green" if pv >= fair + _FL["green_margin"] else
                        "opposing" if pv <= fair - _FL["oppose_margin"] else "neutral")
                per[k] = dict(p_raw=pr, p_vote=pv, vote=vote)
        wsum = sum(grp[k]["w"] for k in per)
        p_raw = sum(per[k]["p_raw"] * grp[k]["w"] for k in per) / wsum
        p_vote = SC.recal(p_raw, ab)
        p_val = SC.shrink_to_market(p_raw, fair, w_c) if w_c is not None else p_vote
        groups = {k: v["vote"] for k, v in per.items()}
        green = [k for k in GROUPS if groups.get(k) == "green"]
        c = dict(market_id=mid, cat=name, side=f"Over {ls}", subject=subj, line=L, type_key=f"{name} Over {ls}",
                 cap_type=f"{name}|total={ls}", market_name=name, specifier=f"total={ls}",
                 selection_desc=f"Over {ls}",
                 book_as=dict(market_name=name, specifier=f"total={ls}", selection_desc=f"Over {ls}", odds=o),
                 odds=o, fair=fair, fair_prop=MS._two(o, ou, "proportional"), p_raw=p_raw, p_vote=p_vote, p=p_val,
                 g=p_vote - fair, ev=p_val * o - 1, per_group=per, groups=groups, green_groups=green,
                 opposing_groups=[k for k in GROUPS if groups.get(k) == "opposing"],
                 group_share=len(green) / len(per))
        c["why_not"] = why_not(c, eligible)
        c["qualifies"] = c["why_not"] is None
        cands.append(c)
    if eligible and not cands:
        reason = "no corner market"
    fh, fa = _fav_fairs(ev)
    return dict(eligible=eligible, reason=reason, expected_total=E, groups=grp, candidates=cands,
                fav_fair_home=fh, fav_fair_away=fa)


def k_c(c: dict) -> tuple:
    """§20.8 within-fixture key, descending."""
    return (len(c["green_groups"]), c["group_share"], -c["odds"], c["p_vote"])


def rank_key(c: dict, event_id: str) -> tuple:
    """§20.9 cross-fixture key, ascending."""
    return (-len(c["green_groups"]), -c["group_share"], c["odds"], -c["g"], -c["p_vote"], event_id)


def build_corners_slip(records: list[dict]) -> list[dict]:
    """§20.8-§20.9 one leg per fixture, ranked, at most ``caps.max_picks``.

    WP6 team-vs-total rule: when the winning candidate is a home/away team
    line backed by a strong favorite (that team's 1X2 Shin fair at/above
    ``P.corners.fav_fair_max``), the fixture ships its qualifying total-line
    Over (same line when offered, else nearest) instead; a favorite with no
    qualifying total yields no leg (``team_vs_total.reason = GAME_STATE`` on
    the record's corners block). A missing 1X2 book leaves the team line
    standing (rule na), as do records without stored fairs."""
    best = []
    for rec in records:
        blk = rec.get("corners") or {}
        qs = [c for c in blk.get("candidates") or [] if c["qualifies"]]
        if not qs:
            continue
        c = max(qs, key=k_c)                       # max keeps the first maximal row (canonical order)
        rerouted_from = None
        if c.get("subject") in ("H", "A"):
            fav = blk.get("fav_fair_home") if c["subject"] == "H" else blk.get("fav_fair_away")
            if fav is not None and fav >= _fav_max():
                alt = _nearest_total(qs, c.get("line"))
                if alt is None:
                    blk["team_vs_total"] = dict(decision="GAME_STATE", reason="GAME_STATE",
                                                backed=c["subject"], fav_fair=fav,
                                                fav_fair_max=_fav_max(), line=c.get("line"))
                    continue
                rerouted_from = c["type_key"]
                blk["team_vs_total"] = dict(decision="REROUTED_TO_TOTAL", backed=c["subject"],
                                            fav_fair=fav, fav_fair_max=_fav_max(),
                                            from_type_key=rerouted_from, to_type_key=alt["type_key"])
                c = alt
        best.append((rank_key(c, rec["eventId"]), rec, c, rerouted_from))
    best.sort(key=lambda x: x[0])
    out = []
    for _, rec, c, rerouted_from in best[: _P["caps"]["max_picks"]]:
        leg = dict(eventId=rec["eventId"], type_key=c["type_key"], market_id=c["market_id"], cap_type=c["cap_type"],
                   tier="STRONG", odds=c["odds"], fair=c["fair"], p=c["p"], p_vote=c["p_vote"], g=c["g"],
                   kickoff_utc=rec.get("kickoff_utc"), book_as=dict(c["book_as"]), green_groups=list(c["green_groups"]),
                   expected_total=rec["corners"]["expected_total"])
        if rerouted_from is not None:
            leg["rerouted_from"] = rerouted_from
        out.append(leg)
    return out


#: §20.8 WP6 drop reason, reported on the record's corners block when a
#: favorite-backed team line has no qualifying total-line Over to reroute to.
GAME_STATE = "GAME_STATE"


__all__ = ["KIND", "DESCRIPTION", "GROUPS", "corner_groups", "pois_over", "why_not", "score_corners", "k_c",
           "rank_key", "build_corners_slip", "GAME_STATE"]
