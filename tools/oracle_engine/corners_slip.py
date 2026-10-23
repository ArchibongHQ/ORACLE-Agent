"""[2026-10-12] The twelfth daily slip CORNERS, "Corners Only" (spec §20, METHOD_VERSION 2026-10-12.3).

Plain English: for every analysed fixture whose two teams average a lot of
corners ("corners rich"), price the corner Overs the bookmaker offers (match
total, home-team total, away-team total), let each corner data group (recent
5 matches, recent 10 matches when the scraper kept them, season averages) vote green when its own chance beats the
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
from .directive_model import shrink as dm_shrink
from .oracle_indep_model import CORNER_MU
from .source_families import num

_P = METHOD_PARAMS
_CS, _FL, _G = _P["corners"]["slip"], _P["flags"], _P["gates"]
KIND = "CORNERS"
DESCRIPTION = "Corners Only: corners-rich fixtures, the corner Over (total / home / away) with the most green groups"
GROUPS = ("Recent5", "Recent10", "SeasonTable")
#: §23.12 (2026-10-17.1) the Recent10 group's window: the first 10 rows (lastx matches 6-15) with corner counts.
RECENT10_N = 10
_MARKETS = (("T", "Corners - Over/Under", "cor_t_o", "total_lines"),
            ("H", "Home Team Total Corners", "cor_h_o", "team_lines"),
            ("A", "Away Team Total Corners", "cor_a_o", "team_lines"))


def _clamp(x: float) -> float:
    lo, hi = _P["corners"]["lambda_clamp"]
    return min(hi, max(lo, x))


def _fav_max() -> float:
    """§20.8 WP6 threshold: the backed team is a strong favorite at/above this 1X2 Shin fair."""
    try:
        corn = _P.get("corners") or {}
        if isinstance(corn.get("slip"), dict) and corn["slip"].get("fav_fair_max") is not None:
            return float(corn["slip"]["fav_fair_max"])
        return float(corn.get("fav_fair_max", 0.60))
    except (TypeError, ValueError):
        return 0.60


def corner_phi(state: dict | None = None) -> float:
    """§23.6 NB dispersion: fitted ``phi`` when ``state → corners_var_ratio``
    has ``n >= var_ratio_fit_min_n``, else ``corners.slip.var_ratio``, clamped
    to ``var_ratio_clamp``. Never raises (bad state → default).

    [2026-10-23 owner ruling: one shared core] This used to read
    ``contract/method_state.json`` off disk by itself, so the engine priced
    corners with the fitted ``phi`` (1.541213, n=246) even when the caller
    passed ``method_state=None`` — while the verifier's ``slips20.corner_phi``
    took the state as an argument and priced the same fixture at the contract
    default. Measured on ``cor_t_o85``: engine ``p_raw`` 0.7104 against the
    verifier's 0.7437, a 0.033 gap on the same book, and two tests stood red
    for it (`test_corners_wp6::test_verifier_parity`, and the 1.2 pin in
    `test_method_amendments_20`).

    The dispersion fit is an INPUT, not a global: the run loads
    ``method_state`` once (`directive_select.load_method_state`) and passes it
    down, exactly as the verifier does. Called without a state this is the
    contract default, which is what a reference run must get — so a run's
    numbers no longer depend on a file that nobody handed it.
    """
    try:
        slip = (_P.get("corners") or {}).get("slip") or {}
        default = float(slip.get("var_ratio", 1.20))
    except (TypeError, ValueError):
        default = 1.20
    try:
        clamp = tuple(((_P.get("corners") or {}).get("slip") or {}).get("var_ratio_clamp", [1.0, 2.0]))
        clo, chi = float(clamp[0]), float(clamp[1])
    except (TypeError, ValueError, IndexError):
        clo, chi = 1.0, 2.0
    try:
        need = int(((_P.get("corners") or {}).get("slip") or {}).get("var_ratio_fit_min_n", 200))
    except (TypeError, ValueError):
        need = 200
    phi = default
    try:
        cv = (state or {}).get("corners_var_ratio") or {}
        if isinstance(cv, dict) and cv.get("phi") is not None and int(cv.get("n") or 0) >= need:
            phi = float(cv["phi"])
    except (TypeError, ValueError, AttributeError):
        pass
    try:
        phi = float(phi)
    except (TypeError, ValueError):
        phi = default
    return min(chi, max(clo, phi))


#: Back-compat name: the pre-2026-10-23 call sites spelled it ``_phi()``.
_phi = corner_phi


def phi_source(state: dict | None = None) -> str:
    """``"fit"`` when the run's own state carries a usable fit, else ``"default"``.

    Stamped onto the record's corners block so a reader can tell a fitted
    dispersion from the contract prior without re-deriving the rule.
    """
    try:
        need = int(((_P.get("corners") or {}).get("slip") or {}).get("var_ratio_fit_min_n", 200))
    except (TypeError, ValueError):
        need = 200
    try:
        cv = (state or {}).get("corners_var_ratio") or {}
        if isinstance(cv, dict) and cv.get("phi") is not None and int(cv.get("n") or 0) >= need:
            return "fit"
    except (TypeError, ValueError, AttributeError):
        pass
    return "default"


def _distribution() -> str:
    """§23 (E8) ``corners.slip.distribution``: ``"poisson"`` prices corner
    Overs with Poisson; anything else (default ``"negbin"``) with NB."""
    try:
        d = str(((_P.get("corners") or {}).get("slip") or {}).get("distribution", "negbin")).lower()
    except (AttributeError, TypeError):
        d = "negbin"
    return "poisson" if d == "poisson" else "negbin"


def _over_p(lam: float, line: float, phi: float, dist: str) -> float:
    """P(Over line) under the configured corner distribution."""
    return pois_over(lam, line) if dist == "poisson" else nb_over(lam, line, phi)


def _ev_gate_applies() -> bool:
    """§19.3 normative ``benter.ev_gate_picks`` (corners are normative-only)."""
    try:
        return bool((_P.get("benter") or {}).get("ev_gate_picks", True))
    except (AttributeError, TypeError):
        return True


def _benter_c(p: float, f: float, alpha: float, beta: float) -> float:
    """§16.6 gate probability (same formula as ``directive_select.benter_c``)."""
    num_ = p ** alpha * f ** beta
    den = num_ + (1 - p) ** alpha * (1 - f) ** beta
    return num_ / den if den > 0 else 0.0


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
    """§20.2 ``{group: {lh, la, lt, w, n_home, n_away}}`` for the applicable corner groups.

    §23.11 D3 (2026-10-16.1): a thin season table is shrunk toward the league
    corners average, not dropped. With ``n = min(played_home, played_away)``:
    ``n >= min_samples`` keeps the raw season averages at full weight
    (``shrunk=False``); ``n >= season_shrink_min_played`` shrinks each team's
    average toward the per-team league mean ``CORNER_MU / 2`` (empirical-Bayes
    ``dm_shrink``, ``K = SMALL_SAMPLE_K``) and down-weights the group by
    ``n / min_samples`` (``shrunk=True``); below that the group still does not
    vote."""
    st = ev.get("stats") or {}
    out = {}
    rc, rca = st.get("recentCorners") or {}, st.get("recentCornersAgainst") or {}
    rg = st.get("recentGoals") or {}
    v = [num(rc.get("home")), num(rc.get("away")), num(rca.get("home")), num(rca.get("away"))]
    nh, na = num((rg.get("home") or {}).get("n")), num((rg.get("away") or {}).get("n"))
    if None not in v and nh is not None and na is not None and min(nh, na) >= _CS["min_samples"]:
        lh, la = _clamp((v[0] + v[3]) / 2), _clamp((v[1] + v[2]) / 2)
        out["Recent5"] = dict(lh=lh, la=la, lt=lh + la, w=_P["families"]["recent_weight"], n_home=nh, n_away=na)
    # §23.12 (WS8): Recent10 from lastx matches 6-15 (the first 10 countable rows of
    # ``recentMatchDetails_long``, which holds matches 6-30: the newest 5 are Recent5's
    # and are skipped at scrape time, so the two groups never share a match;
    # ``cf`` corners won, ``ca`` conceded, newest first). Same lambda convention as Recent5 (home = mean of the home side's
    # corners won and the away side's conceded, clamped); applicable only when BOTH
    # teams have 10 rows with corner counts. Absent key -> no group, so every
    # sidecar scraped before 2026-10-17 prices exactly as before.
    r10 = recent10_rows(ev)
    if r10 is not None:
        (hc, hl), (ac, al) = r10
        lh, la = _clamp((hc + al) / 2), _clamp((ac + hl) / 2)
        out["Recent10"] = dict(lh=lh, la=la, lt=lh + la, w=_CS["recent10_weight"],
                               n_home=RECENT10_N, n_away=RECENT10_N)
    pv, sd = st.get("possessionValue") or {}, st.get("standings") or {}
    ch, ca = num((pv.get("home") or {}).get("corners_avg")), num((pv.get("away") or {}).get("corners_avg"))
    # §23.12 (E4): the true corner sample is D5's ``possessionValue.matches``;
    # ``standings.played`` is the fallback when D5's sample is absent.
    ph, pa = num((pv.get("home") or {}).get("matches")), num((pv.get("away") or {}).get("matches"))
    if ph is None or pa is None:
        ph, pa = num((sd.get("home") or {}).get("played")), num((sd.get("away") or {}).get("played"))
    if None not in (ch, ca, ph, pa):
        n = min(ph, pa)
        if n >= _CS["min_samples"]:
            lh, la, w, shr = _clamp(ch), _clamp(ca), _CS["season_weight"], False
        elif n >= _CS["season_shrink_min_played"]:
            lg = league_corners_avg(ev)                           # §23.12 (E4) shrink target
            # [2026-10-18 audit] a 0 / negative league average is missing data,
            # not a target: only lg > 0 is used, else CORNER_MU / 2 (= 4.75).
            mu = (lg if lg is not None and lg > 0 else CORNER_MU) / 2   # per-team league mean
            lh, la = _clamp(dm_shrink(ch, ph, mu)), _clamp(dm_shrink(ca, pa, mu))
            w, shr = _CS["season_weight"] * n / _CS["min_samples"], True
        else:
            lh = None
        if lh is not None:
            out["SeasonTable"] = dict(lh=lh, la=la, lt=lh + la, w=w, n_home=ph, n_away=pa, shrunk=shr)
    return out


def recent10_rows(ev: dict) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """§23.12 (WS8) ``((home_won, home_conceded), (away_won, away_conceded))`` corner
    means over each side's first ``RECENT10_N`` rows of ``stats.recentMatchDetails_long``
    (lastx matches 6-30, so rows 6-15 once the countable ones are taken) that carry
    numeric ``cf`` and ``ca``; None unless BOTH sides have that many."""
    try:
        blk = (ev.get("stats") or {}).get("recentMatchDetails_long") or {}
    except AttributeError:
        return None
    if not isinstance(blk, dict):
        return None
    means = []
    for side in ("home", "away"):
        rows = [(num(r.get("cf")), num(r.get("ca"))) for r in (blk.get(side) or []) if isinstance(r, dict)]
        rows = [r for r in rows if r[0] is not None and r[1] is not None][:RECENT10_N]
        if len(rows) < RECENT10_N:
            return None
        means.append((sum(r[0] for r in rows) / RECENT10_N, sum(r[1] for r in rows) / RECENT10_N))
    return means[0], means[1]


def league_corners_avg(ev: dict) -> float | None:
    """§23.12 (E4) the LEAGUE corner average per match (``stats.league.corners_avg``), or None.

    D4 stores the whole league's corners-per-match average (one doc covers the
    league). ``corner_groups`` uses ``corners_avg / 2`` as the per-team shrink
    target of a thin SeasonTable sample (``CORNER_MU / 2`` when absent), and the
    ineligible reason text shows it; absent key → None and both are unchanged."""
    try:
        blk = (ev.get("stats") or {}).get("league") or {}
    except AttributeError:
        return None
    if not isinstance(blk, dict):
        return None
    return num(blk.get("corners_avg"))


def pois_over(lam: float, line: float) -> float:
    """§20.5 ``P(Poisson(lam) > line)`` for a half line (kept for history/tests)."""
    lam = max(lam, 1e-6)
    return 1 - sum(math.exp(-lam + c * math.log(lam) - math.lgamma(c + 1)) for c in range(int(math.floor(line)) + 1))


def nb_over(lam: float, line: float, phi: float) -> float:
    """§23 (2026-10-15.1) ``P(NB > line)`` for a half line.

    Negative-binomial with mean ``lam`` and variance ``phi * lam``
    (``phi`` = variance-to-mean ratio). ``phi <= 1 + 1e-9`` falls back to
    Poisson. Else ``r = lam / (phi - 1)``, ``q = 1 / phi``,
    ``P(X=c) = exp(lgamma(c+r) - lgamma(r) - lgamma(c+1) + r ln q + c ln(1-q))``,
    ``P(Over L) = 1 - sum_{c=0}^{floor(L)} P(X=c)``. ``phi == 1`` is
    bit-identical to :func:`pois_over` up to floating error."""
    lam = max(lam, 1e-6)
    try:
        phi = float(phi)
    except (TypeError, ValueError):
        return pois_over(lam, line)
    if not (phi > 1 + 1e-9):
        return pois_over(lam, line)
    r = lam / (phi - 1)
    q = 1 / phi
    try:
        logq, log1mq = math.log(q), math.log(1 - q)
    except ValueError:
        return pois_over(lam, line)
    total = 0.0
    for c in range(int(math.floor(line)) + 1):
        total += math.exp(math.lgamma(c + r) - math.lgamma(r) - math.lgamma(c + 1)
                          + r * logq + c * log1mq)
    return 1 - total


def _rows() -> list[tuple]:
    """§20.4 canonical order: (subject, market name, market_id, line)."""
    return [(s, name, f"{pre}{f'{L:g}'.replace('.', '')}", float(L))
            for s, name, pre, key in _MARKETS for L in sorted(_CS[key])]


def why_not(c: dict, eligible: bool) -> str | None:
    """§20.7 first failing letter, or None when the candidate qualifies.

    §23 (2026-10-15.1): the odds clause (b) is removed — no price gates live.
    Letters: a = fixture not corners-eligible; c = flag bar; d = g floor;
    e = veto gap."""
    if not eligible:
        return "a"
    if len(c["green_groups"]) < _CS["min_green_groups"] or len(c["opposing_groups"]) > _CS["max_opposing"]:
        return "c"
    if c["g"] < _CS["g_min"]:
        return "d"
    if abs(c["g"]) > _G["veto_abs_gap"]:
        return "e"
    return None


def score_corners(ev: dict, devig: str, recal_c: dict | None, w_c: float | None,
                  benter: dict | None = None, method_state: dict | None = None) -> dict:
    """§20.2-§20.7 record block ``corners`` for one analysed fixture.

    ``recal_c`` = the slate's class-C ``{a, b}`` (None = identity); ``w_c`` the
    §17.2 class-C shrink weight (None = no shrink, ``p = p_vote``); ``benter``
    = the run's §16.6 ``{alpha, beta}`` (``directive_select.benter_params``;

    ``method_state`` = the parsed ``contract/method_state.json`` the caller
    loaded (None = no learned overlay). It decides the NB dispersion
    (``corner_phi``) and nothing else, and it is passed rather than read so the
    engine and the verifier agree on the same fixture (2026-10-23).
    None = ``c`` None and ``ev_gate`` reads ``p``, as in ``run_method``).

    §23 (E10): every candidate also carries the general-candidate fields the
    live pool reads — ``push`` 0, ``cls``/``recal_class`` ``"C"``, Benter
    ``c``, ``ev_gate`` (display/staking only), ``ev_gate_applies``,
    ``floor_ok`` / ``sop_ok`` / ``sop_reasons`` / ``sop_detail`` (corners
    have no pick floor and no SOP rule beyond ``game_state_ok``),
    ``direction_ok`` True (corners are never total-goals legs) and
    ``analyst`` None (set by the review stage)."""
    grp = corner_groups(ev)
    E = sum(g["lt"] for g in grp.values()) / len(grp) if grp else None
    # §23.12 (E4): the reason text also shows the league corner average when D4
    # provides it (absent key → the reason string is unchanged).
    lg = league_corners_avg(ev)
    suffix = f" (league corners/match {lg:g})" if lg is not None else ""
    if not grp:
        reason = "no corner data" + suffix
    elif len(grp) < _CS["min_groups"]:
        reason = "corner data incomplete" + suffix
    elif _CS.get("require_non_recent_group", True) and "SeasonTable" not in grp:
        # Owner decision 2026-10-19 (D4): a Recent5/Recent10-only sample is not
        # enough; the pick needs one season-level group.
        reason = "needs a season-level corner group" + suffix
    elif E < _CS["rich_min_total"]:
        reason = "not corners rich" + suffix
    else:
        reason = None
    eligible = reason is None
    ab = (recal_c["a"], recal_c["b"]) if recal_c else (0.0, 1.0)
    am = MS.market_book(ev)
    phi = corner_phi(method_state)
    dist = _distribution()
    evg_applies = _ev_gate_applies()
    fav_home, fav_away = _fav_fairs(ev)
    fav_max = _fav_max()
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
                pr = _over_p(lam, L, phi, dist)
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
        cb = _benter_c(p_val, fair, benter["alpha"], benter["beta"]) if benter else None
        c.update(push=0, cls="C", recal_class="C", c=cb,
                 ev_gate=(cb if cb is not None else p_val) * o - 1,
                 ev_gate_applies=evg_applies, floor_ok=True, sop_ok=True, sop_reasons=[],
                 sop_detail={"note": "corner-passthrough"}, direction_ok=True, analyst=None)
        #: §23 (2026-10-15.1) game-state eligibility flag: a home/away
        #: team-corners candidate is ineligible (``game_state_ok=False``,
        #: reason ``GAME_STATE``) when the backed team's 1X2 Shin fair is
        #: at/above ``fav_fair_max``; no 1X2 book → na (ok). Total lines are
        #: always ok. The fixture's total-line Over then wins on ``K_c``.
        if subj == "H":
            c["game_state_ok"] = not (fav_home is not None and fav_home >= fav_max)
        elif subj == "A":
            c["game_state_ok"] = not (fav_away is not None and fav_away >= fav_max)
        else:
            c["game_state_ok"] = True
        c["game_state_reason"] = None if c["game_state_ok"] else GAME_STATE
        c["why_not"] = why_not(c, eligible)
        c["qualifies"] = c["why_not"] is None
        cands.append(c)
    if eligible and not cands:
        reason = "no corner market"
    fh, fa = fav_home, fav_away
    return dict(eligible=eligible, reason=reason, expected_total=E, groups=grp, candidates=cands,
                fav_fair_home=fh, fav_fair_away=fa, phi=phi, phi_source=phi_source(method_state),
                distribution=dist)



def k_c(c: dict) -> tuple:
    """§23 (2026-10-15.1) within-fixture key, descending (A3: no odds).

    ``K_c = (|green_groups|, group_share, g, p_vote)``."""
    return (len(c["green_groups"]), c["group_share"], c["g"], c["p_vote"])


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


__all__ = ["KIND", "DESCRIPTION", "GROUPS", "corner_groups", "pois_over", "nb_over", "why_not",
           "score_corners", "k_c", "corner_phi", "phi_source", "rank_key", "build_corners_slip",
           "GAME_STATE"]
