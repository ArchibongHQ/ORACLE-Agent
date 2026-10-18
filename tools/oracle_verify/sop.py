"""§23.6 (METHOD_VERSION 2026-10-15.1) per-market SOP screens + totals-direction rule.

Independent re-derivation from docs/method/ORACLE_METHOD.md §23.6 and
contract/method_params.json (`sop`, `allowed_markets`, `minimums`,
`families`, `senior`, `devig`) only. Never imports tools/oracle_engine (D20);
it may use tools/oracle_verify.method helpers (same program).

Each rule returns pass | fail | na; na = short data (fewer than
`minimums.recent_records_min` recent rows on either side; missing scores
count as a miss) -> pass-through. `screen()["ok"]` = no rule failed.
Failing candidates stay scored with `sop_reasons` but are not eligible.
"""

from __future__ import annotations

from . import method as mt
from .data import num
from .devig import shin_two_way

LOW_SCORING = "LOW_SCORING"
CONSISTENCY = "CONSISTENCY"
SLUMP = "SLUMP"
TEAM_BLANKS = "TEAM_BLANKS"
AWAY_FORM = "AWAY_FORM"
ROUTE_WEAK = "ROUTE_WEAK"
BTTS_FORM = "BTTS_FORM"
GAME_STATE = "GAME_STATE"
EMPIRICAL = "EMPIRICAL"
DIRECTION = "DIRECTION"
# §23.13 WS9-D: the specials short-data gate (pass-through, never a fail).
SPECIALS_SHORT = "SPECIALS_SHORT"
ANALYST_VETO = "ANALYST_VETO"
PICK_FLOOR = "PICK_FLOOR"
NOT_ALLOWED_MARKET = "NOT_ALLOWED_MARKET"
# §23.15 (2026-10-19.2): Under 3.5 / 4.5 need a low-scoring environment.
LOW_ENV = "LOW_ENV"
UNDER_ENV_IDS = ("ou_u35", "ou_u45")


def _fam_total(families, name):
    """lh + la of one built family, or None when the family is absent."""
    f = (families or {}).get(name)
    if not isinstance(f, dict):
        return None
    lh, la = num(f.get("lh")), num(f.get("la"))
    return None if lh is None or la is None else lh + la


def under_env(c, P, families):
    """§23.15 LOW_ENV for ou_u35 / ou_u45: ``(verdict, detail)``.

    fail when the leg's de-vigged fair < sop.under_env.fair_min[id], or the
    Season or Recent5 family total (lh + la) > sop.under_env.family_total_max[id],
    or either family is missing; boundaries pass. na when the switch is off, the
    id has no threshold, or no family view was supplied (families is None).
    Independent of the short-data gate."""
    mid = (c or {}).get("market_id")
    U = (P.get("sop") or {}).get("under_env") or {}
    if not isinstance(U, dict) or not U.get("enabled", False) or mid not in UNDER_ENV_IDS or families is None:
        return "na", None
    fmin, tmax = U.get("fair_min") or {}, U.get("family_total_max") or {}
    if not isinstance(fmin, dict) or not isinstance(tmax, dict) or mid not in fmin or mid not in tmax:
        return "na", None
    try:
        f_min, t_max = float(fmin[mid]), float(tmax[mid])
    except (TypeError, ValueError):
        return "na", None
    fair = num((c or {}).get("fair"))
    s, r = _fam_total(families, "Season"), _fam_total(families, "Recent5")
    why = []
    if fair is None or fair < f_min:
        why.append("fair")
    if s is None or s > t_max:
        why.append("Season")
    if r is None or r > t_max:
        why.append("Recent5")
    d = {"fair": fair, "fair_min": f_min, "season_total": s, "recent5_total": r,
         "family_total_max": t_max, "failed_on": why}
    return ("fail" if why else "pass"), d


def _recent(ev, side, n=5):
    try:
        return list(mt.recent_rows(ev, side, n))
    except Exception:
        return []


def _short(ev, P) -> bool:
    """na gate: either side below minimums.recent_records_min rows."""
    try:
        rmin = int((P.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError, AttributeError):
        rmin = 4
    return len(_recent(ev, "home")) < rmin or len(_recent(ev, "away")) < rmin


def _gf(row):
    try:
        return num((row or {}).get("gf"))
    except Exception:
        return None


def _ga(row):
    try:
        return num((row or {}).get("ga"))
    except Exception:
        return None


def scored_rate(rows) -> float:
    """Share of rows with gf >= 1 (all venues); missing scores count as a miss."""
    if not rows:
        return 0.0
    return sum(1 for m in rows if (_gf(m) is not None and _gf(m) >= 1)) / len(rows)


def conceded_rate(rows) -> float:
    """Share of rows with ga >= 1; missing scores count as a miss."""
    if not rows:
        return 0.0
    return sum(1 for m in rows if (_ga(m) is not None and _ga(m) >= 1)) / len(rows)


def _season_cfg(P):
    """§23.12 (E2) ``(enabled, min_matches)`` for the season scoring block."""
    S = P.get("sop") or {}
    enabled = bool(S.get("season_rates", True))
    try:
        need = float(S.get("season_rates_min_matches", 5))
    except (TypeError, ValueError, AttributeError):
        need = 5.0
    return enabled, need


def _side_season_block(ev, side):
    """The side's D3 ``stats.scoringConceding.<side>`` block for its own venue.

    Reads the ``home`` sub-block for the home side and the ``away`` sub-block for
    the away side. The flat pre-D3 shape is ignored (historical sidecars keep
    their old verdicts)."""
    blk = mt._g(ev, "stats", "scoringConceding", side)
    if not isinstance(blk, dict):
        return None
    venue = "home" if side == "home" else "away"
    sub = blk.get(venue)
    return dict(sub) if isinstance(sub, dict) else None


def season_rates(ev, side, P):
    """§23.12 (E2) ``(scored_rate, concede_rate, n)`` from the season block, or None.

    The season block measures the same quantity as the recent rows, so its
    ``failed_to_score_rate`` maps to a scored rate (``1 - fts``) and its
    ``clean_sheet_rate`` to a concede rate (``1 - cs``), letting each screen apply
    its OWN bar. None when the block is absent, disabled, or under-sampled."""
    enabled, need = _season_cfg(P)
    if not enabled:
        return None
    blk = _side_season_block(ev, side)
    if not blk:
        return None
    n = num(blk.get("matches"))
    if n is None or n < need:
        return None
    fts, cs = num(blk.get("failed_to_score_rate")), num(blk.get("clean_sheet_rate"))
    scored = None if fts is None else 1.0 - fts
    conceded = None if cs is None else 1.0 - cs
    if scored is None and conceded is None:
        return None
    return scored, conceded, n


def _pool(recent_rate, recent_n, season, season_n):
    """Pool a recent rate with the season evidence. The /10 block already holds
    the recent rows, so the season rate weighs only its matches beyond them:
    max(season_n - recent_n, 0)."""
    if season is None:
        return recent_rate
    extra = max(float(season_n) - recent_n, 0.0)
    if recent_rate is None:
        return season if extra > 0 else None
    if extra <= 0:
        return recent_rate
    return (recent_rate * recent_n + season * extra) / (recent_n + extra)


def _h2h_oriented(ev, P, now_ts=None):
    """Oriented H2H (upcoming-home, upcoming-away) goal pairs within the window."""
    import time
    F = P.get("families") or {}
    try:
        window = int(F.get("h2h_max_years", 6)) * 365 * 86400
    except (TypeError, ValueError, AttributeError):
        window = 6 * 365 * 86400
    if now_ts is None:
        now_ts = time.time()
    stop = set((P.get("labels") or {}).get("h2h_name_stopwords") or [])
    home, away = ev.get("home") or "", ev.get("away") or ""
    out = []
    for m in mt._g(ev, "stats", "h2h", "matches") or []:
        uts = num(m.get("uts"))
        if uts is None or now_ts - uts > window:
            continue
        hg, ag = num(m.get("home_goals")), num(m.get("away_goals"))
        if hg is None or ag is None:
            continue
        o = mt.h2h_orient(m.get("home_team"), m.get("away_team"), home, away, stop)
        if o == 1:
            out.append((hg, ag))
        elif o == -1:
            out.append((ag, hg))
    return out


def _ht(row):
    """(htGf, htGa) or (None, None) when half-time scores are missing."""
    try:
        a, b = num((row or {}).get("htGf")), num((row or {}).get("htGa"))
    except Exception:
        a, b = None, None
    return a, b


def _empirical_rows(ev, P, market_id, backed_side=None, now_ts=None):
    """(rows, test) for the empirical rule. rows = list of opaque row values the
    test maps to hit True/False/None (None = excluded from n)."""
    rh, ra = _recent(ev, "home"), _recent(ev, "away")
    h2h = _h2h_oriented(ev, P, now_ts)
    L = _line_of(market_id)
    if market_id in ("ou_o15", "ou_o2", "ou_o25", "ou_o3", "ou_u35", "ou_u45"):
        rows = [("t", _gf(m), _ga(m)) for m in rh + ra] + [("t", a, b) for a, b in h2h]
        return rows, ("total", market_id)
    if market_id in ("tth_o05", "tth_o15", "tta_o05", "tta_o15"):
        assert backed_side in ("home", "away")
        mine = rh if backed_side == "home" else ra
        theirs = ra if backed_side == "home" else rh
        rows = ([("mine", _gf(m), _ga(m)) for m in mine]
                + [("theirs", _gf(m), _ga(m)) for m in theirs]
                + [("h2h", a, b) for a, b in h2h])
        return rows, ("team", L, backed_side)
    if market_id == "btts_yes":
        rows = [("t", _gf(m), _ga(m)) for m in rh + ra] + [("t", a, b) for a, b in h2h]
        return rows, ("btts",)
    if market_id == "bhu15_no":
        rows = [("h", m) for m in rh + ra]
        return rows, ("bhu",)
    if market_id in ("orh25", "ora25"):
        rows = ([("mine", _gf(m), _ga(m)) for m in (rh if market_id == "orh25" else ra)]
                + [("theirs", _gf(m), _ga(m)) for m in (ra if market_id == "orh25" else rh)]
                + [("h2h", a, b) for a, b in h2h])
        return rows, ("or_over", market_id)
    return [], ("none",)


def _line_of(market_id):
    if market_id in ("tth_o05", "tta_o05"):
        return 0.5
    if market_id in ("tth_o15", "tta_o15"):
        return 1.5
    return None


def _emp_hit(kind, row):
    """True / False / None (excluded). Missing scores count as a miss (False),
    except where the spec excludes the row (bhu missing HT, Asian pushes)."""
    tag = kind[0]
    if tag == "total":
        _, mid = kind
        _, f, c = row
        if f is None or c is None:
            return False
        T = f + c
        if mid == "ou_o15":
            return T >= 2
        if mid == "ou_o25":
            return T >= 3
        if mid == "ou_o2":
            return None if T == 2 else T >= 3
        if mid == "ou_o3":
            return None if T == 3 else T >= 4
        if mid == "ou_u35":
            return T <= 3
        if mid == "ou_u45":
            return T <= 4
        return False
    if tag == "team":
        _, L, _ = kind
        who, f, c = row
        if who == "mine":
            return False if f is None else f > L
        if who == "theirs":
            return False if c is None else c > L
        # H2H rows hit when the backed team's goals > L: (a, b) is
        # (upcoming-home, upcoming-away); backed side decides the index.
        a, b = f, c
        g = a if kind[2] == "home" else b
        return g > L
    if tag == "btts":
        _, f, c = row
        if f is None or c is None:
            return False
        return f >= 1 and c >= 1
    if tag == "bhu":
        m = row[1]
        a, b = _ht(m)
        f, c = _gf(m), _ga(m)
        if a is None or b is None:
            return None  # rows missing half-time scores are excluded from n
        if a + b >= 2:
            return True  # first half had 2+: a hit whatever the full-time record
        if f is None or c is None:
            return False
        return (f - a) + (c - b) >= 2
    if tag == "or_over":
        _, mid = kind
        who, f, c = row
        if f is None or c is None:
            return False
        if who == "mine":
            return (f > c) or (f + c >= 3)
        if who == "theirs":
            return (c > f) or (f + c >= 3)
        # H2H (a, b) = (upcoming-home, upcoming-away) goals.
        if mid == "orh25":
            return (f > c) or (f + c >= 3)
        return (c > f) or (f + c >= 3)
    return False


def empirical(ev, market_id, fair, P, backed_side=None, now_ts=None) -> dict:
    """emp = (hits + k·fair) / (n + k); fail iff n >= min_rows and emp <= fair - margin."""
    E = (P.get("sop") or {}).get("empirical") or {}
    try:
        k = float(E.get("k_prior", 4))
    except (TypeError, ValueError):
        k = 4.0
    try:
        margin = float(E.get("contradict_margin", 0.10))
    except (TypeError, ValueError):
        margin = 0.10
    try:
        min_rows = int(E.get("min_rows", 6))
    except (TypeError, ValueError):
        min_rows = 6
    rows, kind = _empirical_rows(ev, P, market_id, backed_side, now_ts)
    hits = n = 0
    for r in rows:
        h = _emp_hit(kind, r)
        if h is None:
            continue
        n += 1
        hits += 1 if h else 0
    emp = (hits + k * fair) / (n + k) if (n + k) > 0 else fair
    fail = bool(n >= min_rows and emp <= fair - margin)
    return {"hits": hits, "n": n, "emp": emp, "fair": fair, "fail": fail}


def _fair_two(mk, name, spec, sel, partner, P):
    """Shin two-way fair of a named book, or None when unpriced."""
    m = mk.get((name, spec)) or {}
    o, u = m.get(sel), m.get(partner)
    if not o or not u:
        return None
    try:
        dv = P.get("devig") or {}
        return shin_two_way(o, u, dv.get("z_tol", 1e-12), dv.get("max_iter", 200))
    except Exception:
        return None


def specials_ready(ev, P):
    """§23.13 WS9-D ``(ready, detail)``: specialsRecent.n >= min both sides."""
    try:
        need = int((P.get("specials") or {}).get("min_matches", 5))
    except (TypeError, ValueError, AttributeError):
        need = 5
    try:
        sr = mt._g(ev, "stats", "specialsRecent") or {}
        hn = (sr.get("home") or {}).get("n")
        an = (sr.get("away") or {}).get("n")
    except Exception:
        hn = an = None
    try:
        ok = int(hn) >= need and int(an) >= need
    except (TypeError, ValueError):
        ok = False
    return ok, {"need": need, "home_n": hn, "away_n": an}


def results_game_state(ev, P, fairs=None) -> str:
    """§23.13 WS9-D: the corners game-state favourite check (pass/fail/na)."""
    try:
        fav_max = float((P.get("corners") or {}).get("fav_fair_max", 0.6))
    except (TypeError, ValueError, AttributeError):
        fav_max = 0.6
    f = fairs or {}
    try:
        hf = float(f.get("home_1x2")) if f.get("home_1x2") is not None else None
        af = float(f.get("away_1x2")) if f.get("away_1x2") is not None else None
    except (TypeError, ValueError):
        return "na"
    if hf is None or af is None:
        return "na"
    return "fail" if max(hf, af) >= fav_max else "pass"


def screen(c, ev, P, now_ts=None, families=None) -> dict:
    """SOP screen for one live goal candidate. `c` needs market_id and fair.
    `families` = the fixture's calibrated families (read by §23.15 LOW_ENV only).
    Returns {"ok", "reasons", "detail"}."""
    mid = c.get("market_id")
    fair = c.get("fair")
    reasons, detail = [], {}
    env_v, env_d = under_env(c, P, families)
    if _short(ev, P):
        # §23.15: LOW_ENV does not depend on the recent rows, so it still binds.
        if env_v == "fail":
            return {"ok": False, "reasons": [LOW_ENV], "detail": {"na": "short_data", "under_env": env_d}}
        return {"ok": True, "reasons": [], "detail": {"na": "short_data"}}
    rh, ra = _recent(ev, "home"), _recent(ev, "away")
    S = P.get("sop") or {}

    def emp(backed=None):
        d = empirical(ev, mid, fair, P, backed, now_ts)
        detail["empirical"] = d
        if d["fail"]:
            reasons.append(EMPIRICAL)

    if mid in ("ou_o15", "ou_o2"):
        th = S.get("over_low") or {}
        try:
            s_min = float(th.get("strong_side_scored_rate_min", 0.8))
        except (TypeError, ValueError):
            s_min = 0.8
        try:
            o_min = float(th.get("other_side_scored_rate_min", 0.4))
        except (TypeError, ValueError):
            o_min = 0.4
        a, b = scored_rate(rh), scored_rate(ra)
        detail.update(scored_home=a, scored_away=b)
        if not (max(a, b) >= s_min and min(a, b) >= o_min):
            reasons.append(LOW_SCORING)
        emp()
    elif mid in ("ou_o25", "ou_o3"):
        ok = mt.match_scored_ok(ev, P) and mt.match_concede_ok(ev, P)
        if not ok:
            reasons.append(CONSISTENCY)
        emp()
    elif mid in ("ou_u35", "ou_u45"):
        # §23.12 (E9): severe conditions are a SUPPORTING Under vote only — they
        # never override the false-unders guard (a fired SLUMP still fails).
        if mt.conditions_under_vote(ev, P):
            detail["conditions_under_vote"] = True
        if mt.slump_fires(ev, P):
            reasons.append(SLUMP)
        if env_d is not None:
            detail["under_env"] = env_d
        if env_v == "fail":
            reasons.append(LOW_ENV)
        emp()
    elif mid in ("tth_o05", "tta_o05"):
        T = S.get("team_over05") or {}
        try:
            need = int(T.get("backed_scored_min", 4))
        except (TypeError, ValueError):
            need = 4
        try:
            max_cs = int(T.get("opp_clean_sheets_max", 2))
        except (TypeError, ValueError):
            max_cs = 2
        backed = "home" if mid == "tth_o05" else "away"
        other = "away" if backed == "home" else "home"
        mine = rh if backed == "home" else ra
        theirs = ra if backed == "home" else rh
        scored = sum(1 for m in mine if (_gf(m) is not None and _gf(m) >= 1))
        clean = sum(1 for m in theirs if (_ga(m) is not None and _ga(m) == 0))
        detail.update(backed_scored=scored, opp_clean_sheets=clean)
        fail = not (scored >= need and clean <= max_cs)
        # §23.12 (E2): the side's season block is one extra observation per side.
        s_back, s_opp = season_rates(ev, backed, P), season_rates(ev, other, P)
        # Rate bars over the 5-match window (need/window_n, max_cs/window_n), not
        # over the row count, so a 4-row side is not held to 4/4.
        try:
            win = int((P.get("goals_consistency") or {}).get("window_n", 5))
        except (TypeError, ValueError):
            win = 5
        if not fail and s_back is not None and s_back[0] is not None and mine:
            if _pool(scored / len(mine), len(mine), s_back[0], s_back[2]) < need / win:
                fail = True
        if not fail and s_opp is not None and s_opp[1] is not None and theirs:
            clean_season = 1.0 - s_opp[1]
            if _pool(clean / len(theirs), len(theirs), clean_season, s_opp[2]) > max_cs / win:
                fail = True
        if fail:
            reasons.append(TEAM_BLANKS)
        emp(backed)
    elif mid == "tth_o15":
        if not mt.team_o15_ok(ev, "home", P):
            reasons.append(CONSISTENCY)
        emp("home")
    elif mid == "tta_o15":
        # §23.6 AWAY_FORM = the §4.11 form rule only. The vote-edge bar
        # (edge_vote >= team_gates.away_over_min_edge) is enforced by the team
        # gate (method.team_gate_ok -> away_over_ok, team_gate_ok flag), not here.
        if not mt.away_over_form_ok(ev, P):
            reasons.append(AWAY_FORM)
        emp("away")
    elif mid in ("orh25", "ora25"):
        O = S.get("or_over") or {}
        try:
            s_min = float(O.get("side_fair_min", 0.40))
        except (TypeError, ValueError):
            s_min = 0.40
        try:
            o_min = float(O.get("over25_fair_min", 0.50))
        except (TypeError, ValueError):
            o_min = 0.50
        mk = mt.market_index(ev)
        side = "home" if mid == "orh25" else "away"
        x = mk.get(("1X2", "")) or {}
        from .devig import shin_book
        try:
            dv = P.get("devig") or {}
            f = shin_book([x["Home"], x["Draw"], x["Away"]],
                          dv.get("z_tol", 1e-12), dv.get("max_iter", 200))
            side_fair = f[0][0] if side == "home" else f[0][2]
        except Exception:
            side_fair = None
        over25 = _fair_two(mk, "Over/Under", "total=2.5", "Over 2.5", "Under 2.5", P)
        detail.update(side_fair=side_fair, over25_fair=over25)
        if side_fair is None or over25 is None:
            detail["na"] = "unpriced_route"
        elif not (side_fair >= s_min or over25 >= o_min):
            reasons.append(ROUTE_WEAK)
        emp()
    elif mid == "btts_yes":
        B = S.get("btts") or {}
        try:
            s_min = float(B.get("scored_rate_min", 0.6))
        except (TypeError, ValueError):
            s_min = 0.6
        try:
            c_min = float(B.get("conceded_rate_min", 0.6))
        except (TypeError, ValueError):
            c_min = 0.6
        sh, sa = scored_rate(rh), scored_rate(ra)
        ch, ca = conceded_rate(rh), conceded_rate(ra)
        detail.update(scored_home=sh, scored_away=sa, conceded_home=ch, conceded_away=ca)
        fail = not (min(sh, sa) >= s_min and min(ch, ca) >= c_min)
        # §23.12 (E2): the side's season block is then pooled in as extra evidence
        # on both legs (same bars, sample-weighted); it can only tighten the screen.
        if not fail:
            s_h, s_a = season_rates(ev, "home", P), season_rates(ev, "away", P)
            if s_h is not None:
                sh = _pool(sh, len(rh), s_h[0], s_h[2])
                ch = _pool(ch, len(rh), s_h[1], s_h[2])
            if s_a is not None:
                sa = _pool(sa, len(ra), s_a[0], s_a[2])
                ca = _pool(ca, len(ra), s_a[1], s_a[2])
            fail = not (min(sh, sa) >= s_min and min(ch, ca) >= c_min)
        if fail:
            reasons.append(BTTS_FORM)
        emp()
    elif mid == "bhu15_no":
        emp()
    elif mid in ("ou_o05", "ou_o35", "fh_o05", "tth_o25", "tta_o25"):
        # §23.13 WS9-B re-enabled goal rows mirror their neighbours.
        if mid in ("ou_o05", "fh_o05"):
            a, b = scored_rate(rh), scored_rate(ra)
            S_o = P.get("sop") or {}
            O_ = S_o.get("over_low") or {}
            try:
                s_min = float(O_.get("strong_side_scored_rate_min", 0.8))
            except (TypeError, ValueError):
                s_min = 0.8
            try:
                o_min = float(O_.get("other_side_scored_rate_min", 0.4))
            except (TypeError, ValueError):
                o_min = 0.4
            if not (max(a, b) >= s_min and min(a, b) >= o_min):
                reasons.append(LOW_SCORING)
        else:
            if not (mt.match_scored_ok(ev, P) and mt.match_concede_ok(ev, P)):
                reasons.append(CONSISTENCY)
        emp()
    elif mid in ("btts_no", "cs_h", "cs_a", "wtn_h", "wtn_a"):
        # §23.13 WS9-D defence: BTTS-No reads the MIRRORED BTTS form screen,
        # CS/WTN the match-over consistency (a side that ships goals keeps no
        # clean sheet). Mirror (audit 2026-10-18; the docs define no separate
        # bar): every Yes rate becomes 1 - rate with the Yes bars kept; pass when
        # EITHER side blanks = its failed-to-score rate >= scored_rate_min AND the
        # opponent's clean-sheet rate >= conceded_rate_min. No season pooling
        # (§23.12 E2 pools into BTTS-Yes / team Over 0.5 only); engine mirror is
        # tools/oracle_engine/market_sop.py::_rule_btts_no.
        if mid == "btts_no":
            B = S.get("btts") or {}
            try:
                s_min = float(B.get("scored_rate_min", 0.6))
            except (TypeError, ValueError):
                s_min = 0.6
            try:
                c_min = float(B.get("conceded_rate_min", 0.6))
            except (TypeError, ValueError):
                c_min = 0.6
            sh, sa = scored_rate(rh), scored_rate(ra)
            ch, ca = conceded_rate(rh), conceded_rate(ra)
            home_blanks = (1 - sh) >= s_min and (1 - ca) >= c_min
            away_blanks = (1 - sa) >= s_min and (1 - ch) >= c_min
            if not (home_blanks or away_blanks):
                reasons.append(BTTS_FORM)
        else:
            if not (mt.match_scored_ok(ev, P) and mt.match_concede_ok(ev, P)):
                reasons.append(CONSISTENCY)
        emp()
    elif mid in ("x12_h", "x12_a", "dnb_h", "dnb_a", "dc_1x", "dc_x2", "dc_12") or (mid or "").startswith("ah_"):
        # §23.13 WS9-D RESULTS: the corners game-state favourite check. The
        # 1X2 fairs ride on the candidate in the engine path; here they are
        # recomputed from the 1X2 book when present (na when unpriced).
        fairs = None
        try:
            mk = mt.market_index(ev)
            x = mk.get(("1X2", "")) or {}
            from .devig import shin_book
            dv = P.get("devig") or {}
            f = shin_book([x["Home"], x["Draw"], x["Away"]],
                          dv.get("z_tol", 1e-12), dv.get("max_iter", 200))
            fairs = {"home_1x2": f[0][0], "away_1x2": f[0][2]}
        except Exception:
            fairs = None
        v = results_game_state(ev, P, fairs)
        if v == "fail":
            reasons.append(GAME_STATE)
        emp()
    elif (mid or "").startswith(("cor_t_u", "cor_h_u", "cor_a_u", "cor_hcp", "cor_1x2", "cor_1h",
                                 "cards_", "offsides_", "fouls_", "shots_", "sot_", "points_",
                                 "booking")):
        # cor_1h / points_ match the engine (market_sop.screen) and the
        # verifier's own SPECIALS slip prefixes (slips7._SPECIALS_PREFIXES):
        # 1H corner extras and booking points are WS9 specials (§23.13).
        # §23.13 WS9-D specials: the specialsRecent.n gate (na on short data).
        ok, info = specials_ready(ev, P)
        detail["specials"] = info
        if ok:
            emp()
        else:
            detail["na"] = "specials_short"
    else:
        # Non-goal / unknown ids pass through here (corners use the game-state flag).
        detail["na"] = "not_a_goal_market"
    return {"ok": not reasons, "reasons": reasons, "detail": detail}


def floor_ok(market_id, book_odds, P) -> bool:
    """A2 pick-time floor: strict > for the three named ids, else True."""
    floors = ((P.get("allowed_markets") or {}).get("pick_odds_floor_exclusive") or {})
    if market_id not in floors:
        return True
    try:
        fl = float(floors[market_id])
    except (TypeError, ValueError):
        return True
    return book_odds is not None and book_odds > fl


def apply_direction(cands, r, P) -> None:
    """§6.3 totals-direction rule, in place: among the fixture's final eligible
    candidates (after SOP, floors, analyst vetoes) the best total-Over side and
    the best total-Under side by R meet; every candidate on the lower-ranked
    side gets direction_ok = False (reason DIRECTION). Computed once."""
    from .slips7 import rank_key
    if not ((P.get("sop") or {}).get("direction_rule", True)):
        for c in cands:
            c["direction_ok"] = True
        return
    AM = P.get("allowed_markets") or {}
    overs = set(AM.get("total_over_ids") or [])
    unders = set(AM.get("total_under_ids") or [])
    pool = [c for c in cands if c.get("eligible_pre_direction")]
    best_o = best_u = None
    for c in pool:
        if c.get("market_id") in overs and (best_o is None or rank_key(r, c) < rank_key(r, best_o)):
            best_o = c
        if c.get("market_id") in unders and (best_u is None or rank_key(r, c) < rank_key(r, best_u)):
            best_u = c
    lose = set()
    if best_o is not None and best_u is not None:
        if rank_key(r, best_o) <= rank_key(r, best_u):
            lose = unders
        else:
            lose = overs
    for c in cands:
        if c.get("market_id") in lose and c.get("eligible_pre_direction"):
            c["direction_ok"] = False
            c["direction_reason"] = DIRECTION
        else:
            c["direction_ok"] = True
