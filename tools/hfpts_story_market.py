"""Story -> market selection (owner 2026-11-29).

Replaces `line_pick` ("chance" picked the shortest line, "edge" picked the highest EV).
Both were wrong for the same reason: neither looked at what the fixture's combined data
says. "chance" returns Over 0.5 on every goals fixture; "edge" returns whatever line the
price is most wrong about, which on a thin market is a longshot. The owner's rule is
different:

    analyse all the acquired combined data (team form, GF/GA, xG, H2H, splits, corners),
    map the fixture to the story the data tells, then select the market that matches it.

So the line is chosen by DISTANCE FROM THE STORY'S CENTRAL ESTIMATE, not by probability
and not by price. A fixture whose combined data says 3.2 goals is expressed as Over 2.5 -
the line just below 3.2 - never as Over 0.5 (says nothing) and never as Over 4.5 (a
longshot the data does not support). A fixture whose data says 2.0 goals against a leaky
attack is expressed as Under 3.5, not Under 1.5.

Inputs are the reference context built by `sfpt_reference.build_ctx` (or the engine's
`build_ctx`), which already carries every combined-data block:
    c['models']   xG model, form-goals model, venue-split model - each with .lh/.la
    c['rows_home'], c['rows_away']   last-N rows as (gf, ga, htGf, htGa), away flipped
    c['lg']       league base rates: goals_ft_avg, over[line], matches
    c['ou']       per-side over rates at total and venue scope
    c['sc']       scoringConceding venue splits (scored_avg / conceded_avg / matches)
    c['h2h']      head-to-head (home_goals, away_goals)
    c['long']     per-side corner for/against (cf, ca)
    c['s1']       first-half share

Public:
    central(ctx)                    -> {mu_home, mu_away, mu_total, corners_mu, ...}
    story_of(ctx, central=None)     -> (story, evidence lines) or (None, reason)
    match_market(story, central, rows) -> (row, reason) or (None, reason)
    verdict(listed_row, chosen_row) -> (verdict, reason) KEEP / MODIFY / REMOVE
"""

import math
import re
from pathlib import Path

#: goals story thresholds, in expected total goals
GOALS_HIGH_MU = 2.90          # at or above this the totals story is an Over
GOALS_LOW_MU = 2.20           # at or below this the totals story is an Under
#: the row-frequency confirmation band (share of last games clearing 2.5 goals)
GOALS_HIGH_ROWS = 0.60
GOALS_LOW_ROWS = 0.35
#: dominance thresholds, in expected goal difference
DOMINANT_GD = 0.90
STRONG_GD = 1.50
#: a side that is not expected to score this much makes "win to nil" the honest market
NIL_MU = 0.80
#: corners story threshold, expected total corners
CORNERS_MU = 9.50
#: the lines the totals/corners rules may choose, ascending
GOAL_LINES = (0.5, 1.5, 2.5, 3.5, 4.5, 5.5)
CORNER_LINES = (7.5, 8.5, 9.5, 10.5, 11.5, 12.5)


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def blocks(event):
    """Every data block acquired for the fixture, normalised per side.

    The sidecar carries 27 stat blocks per fixture (see .tmp/fixtures/sportybet_today.json)
    and the reference context only reads 9 of them. This reads the rest: form strings,
    season goals, the league table and its home/away splits, position trend, first/second
    half goals, recent corners for and against, the specials block (shots, corners, cards,
    fouls, offsides), possession value (clean sheets, conversion), congestion (rest days,
    rotation risk), discipline, confirmed availability, pitch conditions, live injuries,
    the referee and the commentary facts. A missing block stays None; nothing is invented.
    """
    s = event.get("stats") or {}

    def side(name, sd):
        v = (s.get(name) or {})
        return (v.get(sd) if isinstance(v, dict) else None) or {}

    out = {}
    for sd in ("home", "away"):
        f, g, st = side("form", sd), side("goals", sd), side("standings", sd)
        ph, sh, pv = side("positionHistory", sd), side("seasonHalves", sd), side("possessionValue", sd)
        sp, cg, dc = side("specialsRecent", sd), side("congestion", sd), side("disciplinary", sd)
        av, sc = side("availability", sd), side("scoringConceding", sd)
        venue = (st.get("venue") or {}).get(sd) or {}
        out[sd] = {
            "last5": f.get("last5"), "form_w": f.get("w"), "form_d": f.get("d"), "form_l": f.get("l"),
            "streak": f.get("streak"),
            "gf": st.get("gf"), "ga": st.get("ga"), "pos": st.get("pos"), "points": st.get("points"),
            "played": st.get("played"), "diff": st.get("diff"),
            "venue": venue, "venue_gf": venue.get("gf"), "venue_ga": venue.get("ga"),
            "venue_played": venue.get("played"), "venue_points": venue.get("points"),
            "trend": ph.get("trend"), "trend_last5": ph.get("trend_last5"), "table_size": ph.get("tableSize"),
            "goals_p1": sh.get("goals_p1"), "goals_p2": sh.get("goals_p2"), "half_matches": sh.get("matches"),
            "clean_sheets": pv.get("clean_sheets"), "pv_matches": pv.get("matches"),
            "conversion": pv.get("conversion"), "possession": pv.get("possession_pct_avg"),
            "corners_for": (s.get("recentCorners") or {}).get(sd),
            "corners_against": (s.get("recentCornersAgainst") or {}).get(sd),
            "specials": sp, "rest_days": cg.get("rest_days"), "rotation_risk": cg.get("rotation_risk"),
            "yellow_avg": dc.get("yellow_avg"), "red_avg": dc.get("red_avg"),
            "key_present": av.get("keyPlayerPresent"), "formation": av.get("formation"),
            "confirmed_xi": av.get("confirmed_xi"),
            "btts_rate": sc.get("btts_rate"), "cs_rate": sc.get("clean_sheet_rate"),
            "fts_rate": sc.get("failed_to_score_rate"),
            "goals_1h": sc.get("goals_1h_avg"), "goals_2h": sc.get("goals_2h_avg"),
            "goals_block": g,
        }
    out["conditions"] = s.get("conditions") or {}
    out["injuries"] = event.get("liveInjuries") or {}
    out["referee"] = _referee_block(event)
    # the scrape stores the forecast in stats.conditions (wind_kmh / precip_mm / temp_c); event.weather is the legacy key
    out["weather"] = event.get("weather") if isinstance(event.get("weather"), dict) and event.get("weather") \
        else {k: out["conditions"][k] for k in ("wind_kmh", "precip_mm", "temp_c") if k in out["conditions"]}
    out["commentary"] = s.get("commentary") or []
    out["coverage"] = event.get("statscoverage") or {}
    out["league"] = s.get("league") or {}
    return out


def _referee_block(event):
    """{"name", "id", "factor", "ref_src"} - stats.conditions.referee is read when event.referee is absent (2026-11-29);
    the card factor comes from the lake referee table (tools/compute_referee_cards), 1.0 when unknown."""
    from tools.stats_sidecar_features import referee_of
    ref = referee_of(event)
    if not ref:
        return {}
    from tools.football_data_features import event_referee_factor
    rf = event_referee_factor(event)
    out = dict(ref, factor=float(rf.get("factor") or 1.0), ref_src=rf.get("ref_src") or "none")
    yel = _aimode_yellow_avg(event, ref.get("name"))
    if yel is not None:
        out["avg_yellow"] = yel
    return out


def _fold_name(s):
    import unicodedata
    return re.sub(r"[^a-z ]", "", unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()).strip()


def _aimode_yellow_avg(event, name, path=None):
    """The referee's yellow cards per match from the Google AI Mode lookup (referee_assignments.json avgYellowCards).

    The cards table only covers some competitions, so these referees used to read "no card record on file" although
    a yellow-card average was on file. This is shown on the board only; it does not change the bookings estimate."""
    import json
    p = path or (Path(__file__).resolve().parent.parent / ".tmp" / "oracle-store" / "referee_assignments.json")
    try:
        data = json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    want = _fold_name(name)
    if not want:
        return None
    for a in data.get("assignments") or []:
        if _fold_name(a.get("referee")) == want and _fold_name(a.get("home")) == _fold_name(event.get("home")):
            v = _f(a.get("avgYellowCards"))
            if v is not None and 0 < v < 12:
                return v
    return None


def _pois(k, mu):
    return math.exp(-mu) * mu ** k / math.factorial(k)


def outcome_probs(mu_h, mu_a, n=10):
    """(P home, P draw, P away) from independent Poisson goals with the central estimates."""
    ph = pd = pa = 0.0
    for i in range(n + 1):
        for j in range(n + 1):
            p = _pois(i, mu_h) * _pois(j, mu_a)
            if i > j:
                ph += p
            elif i == j:
                pd += p
            else:
                pa += p
    t = ph + pd + pa
    return (ph / t, pd / t, pa / t) if t else (None, None, None)


#: story thresholds for the markets beyond goals / BTTS / corners (owner 2026-11-29: Win Either Half, Double Chance,
#: DNB, "side or Over 2.5", Both Halves Under No, 1H Excluded Goals, team totals, handicap cover)
WEH_GD = 0.50              # expected goal difference at which a favourite is "to win either half"
NO_DRAW_P = 0.18           # draw chance at or below this: either side wins (Double Chance 12)
DNB_MIN_P, DNB_MAX_P, DNB_LEAD = 0.40, 0.55, 0.10
FAV_OVER_GD, FAV_OVER_MU = 0.30, 2.60
BH_NO_MU = 2.50            # at or above this some half has 2+ goals (Both Halves Under 1.5: No)
EXCL_1H_P = 0.26           # first-half goal count with at most this chance is the one to exclude
EXCL_1H_MU = 1.50          # only a goal-rich first half makes "not exactly 1" a story (a quiet one makes every N look unlikely)
TEAM_OVER_MU, TEAM_UNDER_MU = 1.60, 1.20   # a side expected to score at least / at most this many goals tells a team-total story
TEAM_OVER_MARGIN, TEAM_UNDER_MARGIN = 0.45, 0.60   # the line is chosen by distance from the side's own expected goals
TEAM_LINES = (0.5, 1.5, 2.5, 3.5)
COVER_GD_LO, COVER_GD_HI = 0.50, 1.40
RESERVE_RX = re.compile(r"\b(Castilla|Futuro|Next Gen|Jong|Jeugd|Youth|Women|Womens|Ladies|Primavera|Academy|Reserves?)\b|\(R\)|\sB$|\sII$|\sW$|\bU-?(15|16|17|18|19|20|21|23)\b", re.I)


def classify_fixture(event):
    """(class, review_reason): 'senior' / 'development' / 'women_senior' from the competition (owner 2026-12-01; no
    fixture is excluded by class). The rules live in tools/non_senior_rules."""
    from tools.non_senior_rules import classify as _rule
    return _rule(event)


def central(ctx, event=None, price_blend=None):
    """The fixture's central estimate from the combined data, and where each number came from.

    mu_home / mu_away are the weighted mean of every available goals model (xG, form-goals,
    venue-split). When the models are missing, the league table's own home/away splits are
    used instead, because that block is always present. Every other acquired block is folded
    in as its own signal (`blk`), so the story can cite form, splits, clean sheets, corners,
    injuries, congestion and conditions rather than only the goal models.

    Scraped-data wiring (owner 2026-11-29, each bounded and a no-op when its block is missing): injuries / suspensions
    (hfpts_availability, 0.90-1.10), bad weather (x0.97 per rain / wind flag), head to head (total pulled toward the
    meetings' average with weight n/(n+20), >= 4 meetings), specialsRecent corners (n >= 6), the first-half share
    (>= 5 matches a side; E7 clamp 0.40-0.50, widened to 0.33-0.60 from 8 matches), and expected bookings with the referee factor (`cards_mu`). Each applied change is listed in `adjustments`.

    ctx["elo"] (owner 2026-11-29; tools/hfpts_stats_story.elo_of, set by apply_to_analysis when the fixture is matched
    in the football-data DB) blends the Elo-implied 1X2 in with its shrunk weight w: the expected goal difference
    becomes (1 - w) x the models' + w x the Elo one (elo_gd), the total is unchanged, and win / draw / loss become
    (1 - w) x the goals model's + w x Elo's. So Elo moves the result stories (dominance, win either half, draw no bet,
    no draw, cover), the team totals and the handicap pivot's side and line.

    D1 (owner 2026-11-30): the event's de-vigged price (`price_of`: 1X2 + the main goals line) then pools the total and
    the goal difference with weight W_PRICE, last, so every adjustment above still counts. D1 is in SHADOW (owner
    2026-11-30): price_blend=None follows d1_monitor.blend_enabled() (read once per process; OFF unless promoted), so
    live output carries no 'Price blend' line; apply_to_analysis computes the blended pick with price_blend=True only to
    log it. False / True force it; no price = no-op. `price` is returned either way (the D5 Over cap reads it).
    """
    models = ctx.get("models") or []
    wsum = sum(max(float(getattr(m, "w", 1.0)), 1e-9) for m in models) or 0.0
    mu_h = mu_a = None
    if models and wsum:
        mu_h = sum(getattr(m, "lh") * max(float(getattr(m, "w", 1.0)), 1e-9) for m in models) / wsum
        mu_a = sum(getattr(m, "la") * max(float(getattr(m, "w", 1.0)), 1e-9) for m in models) / wsum
    blk = blocks(event) if event else None
    mu_src = "models" if mu_h is not None else None
    if mu_h is None and blk:
        # no goals model: the table's venue splits are the next best combined-data estimate
        hv, av = blk["home"].get("venue") or {}, blk["away"].get("venue") or {}
        hgf, hga = _f(hv.get("gf")), _f(hv.get("ga"))
        agf, aga = _f(av.get("gf")), _f(av.get("ga"))
        hp, ap = _f(hv.get("played")), _f(av.get("played"))
        if hgf is not None and hga is not None and agf is not None and aga is not None and hp and ap:
            mu_h = (hgf / hp + aga / ap) / 2
            mu_a = (agf / ap + hga / hp) / 2
            mu_src = "venue splits"
    rh, ra = ctx.get("rows_home") or [], ctx.get("rows_away") or []
    # rows_away is flipped: (goals conceded by away, goals scored by away). Totals work either way.
    row_totals = [r[0] + r[1] for r in rh] + [r[0] + r[1] for r in ra]
    row_over25 = (sum(1 for t in row_totals if t >= 3) / len(row_totals)) if row_totals else None
    btts_rows = None
    if rh and ra:
        both = [1 if (r[0] > 0 and r[1] > 0) else 0 for r in rh] + \
               [1 if (r[0] > 0 and r[1] > 0) else 0 for r in ra]
        btts_rows = sum(both) / len(both)
    lg = ctx.get("lg") or {}
    league_o25 = _f(lg.get("over", {}).get("2.5")) if isinstance(lg.get("over"), dict) else None
    h2h = ctx.get("h2h") or []
    h2h_totals = [x[0] + x[1] for x in h2h]
    h2h_home_w = h2h_away_w = h2h_draw = h2h_home_cs = h2h_away_cs = None
    if h2h:
        h2h_home_w = sum(1 for x in h2h if x[0] > x[1]) / len(h2h)
        h2h_away_w = sum(1 for x in h2h if x[1] > x[0]) / len(h2h)
        h2h_draw = sum(1 for x in h2h if x[0] == x[1]) / len(h2h)
        h2h_home_cs = sum(1 for x in h2h if x[1] == 0) / len(h2h)
        h2h_away_cs = sum(1 for x in h2h if x[0] == 0) / len(h2h)

    # corners: specialsRecent (n >= SPECIALS_CORNERS_N) per side, else the dedicated recentCorners blocks, else the
    # long-form cf/ca rows
    corners_mu = corners_min = None
    if blk:
        per_side = [v for v in (_side_corners(blk[sd]) for sd in ("home", "away")) if v is not None]
        if per_side:
            corners_mu = sum(per_side) / len(per_side)
            corners_min = min(per_side)
    if corners_mu is None:
        long_ = ctx.get("long") or {}
        c_tot = [cf + ca for sd in ("home", "away") for cf, ca in (long_.get(sd) or [])]
        corners_mu = _mean(c_tot)
        side_corner = {sd: _mean([cf + ca for cf, ca in (long_.get(sd) or [])]) for sd in ("home", "away")}
        have_sides = [v for v in side_corner.values() if v is not None]
        corners_min = min(have_sides) if have_sides else None

    # first-half share: the season halves block (E7 rule: both sides >= 5 matches, clamped); the league p1 share is
    # the fallback
    s1 = _season_halves_s1(blk) or _f(ctx.get("s1")) or 0.45

    # wire-scraped-data (owner 2026-11-29): every scraped block that bears on expected goals moves it, each capped;
    # `adj` carries one plain-English line per applied adjustment for the board
    adj = []
    if mu_h is not None and mu_a is not None:
        mu_h, mu_a = _adjust_availability(event, mu_h, mu_a, adj)
        mu_h, mu_a = _adjust_weather(blk, mu_h, mu_a, adj)
        mu_h, mu_a = _adjust_h2h(ctx.get("h2h") or [], mu_h, mu_a, adj)
    cards = _cards_estimate(blk)

    p_home = p_draw = p_away = None
    if mu_h is not None and mu_a is not None:
        p_home, p_draw, p_away = outcome_probs(mu_h, mu_a)
    elo, gd_model, gd_elo = ctx.get("elo"), None, None
    if elo and mu_h is not None and mu_a is not None:
        # [owner 2026-11-29] the football-data Elo-implied 1X2 counts: a linear pool with weight elo["w"] on the side
        # strength (expected goal difference) and on the win / draw / loss chances. The total stays the goals models'.
        w = float(elo["w"])
        gd_model, gd_elo = mu_h - mu_a, elo_gd(mu_h + mu_a, elo["p_home"] - elo["p_away"])
        gd = (1 - w) * gd_model + w * gd_elo
        mu_h, mu_a = (mu_h + mu_a + gd) / 2, (mu_h + mu_a - gd) / 2
        p_home, p_draw, p_away = ((1 - w) * p_home + w * elo["p_home"], (1 - w) * p_draw + w * elo["p_draw"],
                                  (1 - w) * p_away + w * elo["p_away"])
    price = price_of(event) if event and mu_h is not None and mu_a is not None else None
    blend = None
    if price and (blend_on() if price_blend is None else price_blend):
        # [D1, owner 2026-11-30] the de-vigged price counts as evidence: total and goal difference pooled toward what
        # the 1X2 and the main goals line imply, after Elo / availability / weather / head to head (see W_PRICE)
        w, tot0, gd0 = W_PRICE, mu_h + mu_a, mu_h - mu_a
        tot, gd = (1 - w) * tot0 + w * price["total"], (1 - w) * gd0 + w * price["gd"]
        mu_h, mu_a = (tot + gd) / 2, (tot - gd) / 2
        p_home, p_draw, p_away = ((1 - w) * p_home + w * price["p_home"], (1 - w) * p_draw + w * price["p_draw"],
                                  (1 - w) * p_away + w * price["p_away"])
        adj.append(f"Price blend: the bookmaker's prices imply {price['total']:.2f} goals and a {price['gd']:+.2f} goal "
                   f"difference; expected goals {tot0:.2f} ({gd0:+.2f}) -> {tot:.2f} ({gd:+.2f}) at {w:.0%} weight")
        blend = {"w": w, "total_before": tot0, "gd_before": gd0}
    out = {
        "p_home": p_home, "p_draw": p_draw, "p_away": p_away,
        "mu_home": mu_h, "mu_away": mu_a,
        "mu_total": (mu_h + mu_a) if mu_h is not None and mu_a is not None else None,
        "gd": (mu_h - mu_a) if mu_h is not None and mu_a is not None else None,
        "mu_source": mu_src,
        "row_over25": row_over25, "btts_rows": btts_rows,
        "league_o25": league_o25,
        "h2h_total": _mean(h2h_totals),
        "h2h_n": len(h2h),
        "h2h_home_w": h2h_home_w, "h2h_away_w": h2h_away_w, "h2h_draw": h2h_draw,
        "h2h_home_cs": h2h_home_cs, "h2h_away_cs": h2h_away_cs,
        "corners_mu": corners_mu, "corners_min": corners_min, "s1": s1,
        "tier": ctx.get("tier"),
        "sources": [getattr(m, "name", "model") for m in models],
        "blk": blk,
        "adjustments": adj, **cards,
    }
    if gd_elo is not None:
        out.update(elo=elo, gd_model=gd_model, gd_elo=gd_elo)
    out.update(price=price, price_blend=blend)
    out["bh"] = halves_estimate(ctx, s1, out["mu_total"])
    return out


# ------------------------------------------------------------------ D1 price blend (owner 2026-11-30)
#: weight of the de-vigged price in the expected goals. 2026-11-29 slate, 467 graded fixtures
#: (docs/evidence/engine_validation_2026-11-29.md, refit in the PR): every metric improves monotonically toward the
#: price - total-goals error 1.386 -> 1.363 at 0.5 (1.360 at 1.0), Over 2.5 Brier 0.245 -> 0.240 (0.238), 1X2 log loss
#: 1.029 -> 0.996 (0.981), mean home goal difference +0.13 -> +0.19 (price +0.25, actual +0.29). 0.5 takes 70-90% of
#: the one-day gain while the team data keeps half the say; one day is too little to hand the price the whole estimate.
W_PRICE = 0.50
#: goals-total lines the price total is read from; the one whose fair Over chance is nearest 50% is the main line
PRICE_TOTAL_KEYS = (("ou15", 1.5), ("ou25", 2.5), ("ou35", 3.5))
_BLEND_ON = None


def blend_on():
    """The D1 switch, read once per process (tools/d1_monitor.blend_enabled: ORACLE_D1_BLEND, else the state file's
    "promoted"; OFF by default - shadow mode, owner 2026-11-30)."""
    global _BLEND_ON
    if _BLEND_ON is None:
        from tools import d1_monitor
        _BLEND_ON = d1_monitor.blend_enabled()
    return _BLEND_ON


def price_of(event):
    """{"total", "gd", "p_home", "p_draw", "p_away", "line"}: what the de-vigged 1X2 (Shin) and the main goals-total
    line (proportional) imply on the goals scale (Poisson inversion: evidence_engine.implied_total, elo_gd), or None
    when either price is missing or unusable."""
    from tools.hfpts_devig import devig
    from tools.oracle_engine.evidence_engine import implied_total
    o = (event or {}).get("odds") or {}
    x = o.get("1x2") or {}
    odds3 = [_f(x.get(k)) for k in ("home", "draw", "away")]
    if not all(v and v > 1 for v in odds3):
        return None
    p3 = devig(odds3, "shin") or devig(odds3)
    best = None
    for key, line in PRICE_TOTAL_KEYS:
        ou = o.get(key) or {}
        two = [_f(ou.get("over")), _f(ou.get("under"))]
        p2 = devig(two) if all(v and v > 1 for v in two) else None
        if p2 and (best is None or abs(p2[0] - 0.5) < abs(best[1][0] - 0.5)):
            best = (line, p2)
    if not p3 or best is None:
        return None
    total = implied_total(best[0], best[1][1])
    return {"total": total, "gd": elo_gd(total, p3[0] - p3[2]), "p_home": p3[0], "p_draw": p3[1], "p_away": p3[2],
            "line": best[0]}


# ------------------------------------------------------------------ scraped-data wiring (owner 2026-11-29)
#: bounded weights; every helper returns its input unchanged when its block is missing
SPECIALS_CORNERS_N = 6          # specialsRecent corners for+against replace the 5-game recentCorners average from 6 games
HALVES_MIN_N, HALVES_CLAMP = 5, (0.40, 0.50)     # E7 first-half share rule (stats_sidecar_features.h1_share_of)
#: with >= 8 season matches a side (typically 40-80 goals between the pair) the share is real data, not an artefact:
#: the 2026-11-29 slate's n>=8 pairs run 0.33 (5th pct) to 0.54 (95th), max 0.65; the 9 HALVES_HIGH fixtures of the
#: old selector sat at 0.54-0.60. The wide band keeps those and trims only the tails (Everton v Liverpool 0.31 -> 0.33).
HALVES_WIDE_N, HALVES_WIDE = 8, (0.33, 0.60)
WEATHER_RAIN_MM, WEATHER_WIND_KMH = 2.0, 30.0    # hfpts_model_v7 bad-weather thresholds
WEATHER_DAMP = 0.97             # each bad-weather flag (rain, wind) takes 3% off both sides' expected goals
H2H_MIN_N, H2H_PRIOR_N = 4, 20  # the total moves toward the meetings' average with weight n / (n + 20)


def h2h_count_text(n):
    """Display only (the model is untouched): the meeting count, and below H2H_MIN_N the plain statement that the
    meetings are not used in the estimate."""
    n = int(n or 0)
    if n >= H2H_MIN_N:
        return f"{n} meetings"
    return "one meeting only, not used in the estimate" if n == 1 else f"{n} meetings only, not used in the estimate"
ROTATION_SCALE = 0.80           # a favourite at rotation risk: dominant / to-nil stories at 80% strength
FORM_NUDGE = 0.05               # form direction: +-0.05 on win-either-half / draw-no-bet strength
FORM_TREND_MIN, FORM_POINTS_MIN = 3, 4           # table places over the last 5 rounds / last-5 points gap that count
CARDS_SPECIALS_N = 4            # specialsRecent bookings need this many games, else disciplinary (own bookings only)
CARDS_HIGH_MU = 4.80            # expected match bookings (yellow 1, red 2) at or above which cards is a story
CARDS_HIGH_LG = 1.10            # ... and at least 10% above the league's own bookings average when it is known
CARDS_MARGIN = 0.60             # the Over line must sit this far under the expected bookings


def _side_corners(b):
    """Corners in a side's games (for + against): specialsRecent when n >= SPECIALS_CORNERS_N, else recentCorners."""
    sp = (b or {}).get("specials") or {}
    if (_f(sp.get("n")) or 0) >= SPECIALS_CORNERS_N:
        cf, ca = _f((sp.get("for") or {}).get("corners")), _f((sp.get("against") or {}).get("corners"))
        if cf is not None and ca is not None:
            return cf + ca
    cf, ca = _f((b or {}).get("corners_for")), _f((b or {}).get("corners_against"))
    return cf + ca if cf is not None and ca is not None else None


def _season_halves_s1(blk):
    """First-half share from seasonHalves: None below HALVES_MIN_N matches a side, the E7 clamp (0.40-0.50) from
    HALVES_MIN_N, the wide data band (0.33-0.60) from HALVES_WIDE_N matches a side."""
    if not blk:
        return None
    n = min(_f(blk[sd].get("half_matches")) or 0 for sd in ("home", "away"))
    if n < HALVES_MIN_N:
        return None
    p1 = sum(_f(blk[sd].get("goals_p1")) or 0.0 for sd in ("home", "away"))
    p2 = sum(_f(blk[sd].get("goals_p2")) or 0.0 for sd in ("home", "away"))
    if p1 + p2 <= 0:
        return None
    lo, hi = HALVES_WIDE if n >= HALVES_WIDE_N else HALVES_CLAMP
    return min(hi, max(lo, p1 / (p1 + p2)))


# ------------------------------------------------------------------ Both Halves Under 1.5 - No, measured (audit 2026-12-01)
#: The story used to assert "some half reaches 2 goals" from the expected total alone. It now rests on the measured
#: share of each side's recent games in which a half had 2+ goals (goals for + against in that half), from the
#: half-time scores in the sidecar rows (recentMatchDetails + recentMatchDetails_goals_long: gf, ga, htGf, htGa).
#: Half model (stated): the two halves' goal counts are independent Poisson with means s1 x mu and (1 - s1) x mu, so
#: P(some half has 2+) = 1 - P(N1 <= 1) x P(N2 <= 1). Each side's rate is shrunk toward the league's rate under that
#: model: (hits + K x league) / (n + K) - empirical-Bayes "regression to the mean" with a prior worth K games.
BH_RATE_K = 10            # prior weight in games: a side with n < 10 games keeps under half its own data's say
BH_RATE_MIN_N = 3         # fewer games with half-time scores on either side = the rate is not computable
BH_RATE_W = 0.50          # weight of the measured rate in the story chance; 1 - w on the total-based Poisson estimate
#: story threshold and span on the blended chance: the Poisson equivalents (s1 = 0.45) of the old 2.50-goal trigger
#: (P = 0.586) and its 0.6-goal span (2.50 -> 3.10 goals moves P by 0.122)
BH_NO_P, BH_NO_P_SPAN = 0.59, 0.12
BH_LEAGUE_DEFAULT = (1.20, 1.50)     # first / second-half goals per match when the league block has neither
BH_MISSING = "Both Halves: half-time scores not available"


def two_goal_half_p(mu1, mu2):
    """P(at least one half has 2+ goals) for independent Poisson half counts with means mu1, mu2."""
    return 1.0 - math.exp(-mu1) * (1.0 + mu1) * math.exp(-mu2) * (1.0 + mu2)


def _half_hits(rows):
    """(games with a 2+-goal half, games with usable half-time scores) of rows (gf, ga, htGf, htGa) in any order of
    for / against (the per-half totals are the same either way). A row missing a half-time score is skipped."""
    k = n = 0
    for row in rows:
        v = [_f(x) for x in tuple(row)[:4]]
        if len(v) < 4 or None in v or min(v) < 0 or v[2] > v[0] or v[3] > v[1]:
            continue
        n += 1
        k += 1 if (v[2] + v[3] >= 2 or (v[0] - v[2]) + (v[1] - v[3]) >= 2) else 0
    return k, n


def _half_rows(ctx, sd):
    """(rows, where): the side's games at the fixture venue from build_ctx's per-side match dicts (ctx['r']: the home
    side's home games, the away side's away games); without them the reference rows_home / rows_away at all venues."""
    r = (ctx or {}).get("r")
    if isinstance(r, dict):
        rows = [(m.get("gf"), m.get("ga"), m.get("htGf"), m.get("htGa")) for m in (r.get(sd) or [])
                if isinstance(m, dict) and m.get("venue") == sd]
        return rows, ("home games" if sd == "home" else "away games")
    return [tuple(x) for x in ((ctx or {}).get("rows_home" if sd == "home" else "rows_away") or [])], "games"


def _mu_of_rate(p, s1):
    """The match total whose two-goal-half chance under the half model is p (bisection; the chance rises with mu)."""
    lo, hi = 0.0, 15.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if two_goal_half_p(s1 * mid, (1 - s1) * mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def halves_rate(ctx, s1):
    """The measured two-goal-half rate of the fixture: {"rate", "league", "home", "away", "missing"}.

    Per side: hits / n over its games with half-time scores, shrunk to (hits + K x league) / (n + K). The two shrunk
    rates are combined on the goals scale: each is turned into the match total that gives it under the half model,
    the two totals are averaged (as the goal models average a side's games), and the average is turned back into a
    chance. `rate` is None and `missing` names the gap when either side has fewer than BH_RATE_MIN_N games."""
    s1 = _f(s1) or 0.45
    lg = (ctx or {}).get("lg") or {}
    p1, p2 = _f(lg.get("goals_p1_avg")), _f(lg.get("goals_p2_avg"))
    if not (p1 and p2):
        ft = _f(lg.get("goals_ft_avg"))
        p1, p2 = (ft * 0.45, ft * 0.55) if ft else BH_LEAGUE_DEFAULT
    league = two_goal_half_p(p1, p2)
    out = {"rate": None, "league": league, "k": BH_RATE_K}
    for sd in ("home", "away"):
        rows, where = _half_rows(ctx, sd)
        k, n = _half_hits(rows)
        out[sd] = {"hits": k, "n": n, "where": where, "raw": (k / n) if n else None,
                   "rate": (k + BH_RATE_K * league) / (n + BH_RATE_K)}
    short = [sd for sd in ("home", "away") if out[sd]["n"] < BH_RATE_MIN_N]
    if short:
        out["missing"] = (f"{BH_MISSING} (" + ", ".join(f"{sd} side {out[sd]['n']} {out[sd]['where']}" for sd in short)
                          + f" with half-time scores, need {BH_RATE_MIN_N})")
        return out
    mu = (_mu_of_rate(out["home"]["rate"], s1) + _mu_of_rate(out["away"]["rate"], s1)) / 2
    out["rate"] = two_goal_half_p(s1 * mu, (1 - s1) * mu)
    return out


def halves_estimate(ctx, s1, mu_total):
    """halves_rate plus the total-based estimate and the blend the story uses: p = W x rate + (1 - W) x p_total, where
    p_total is the half model on the central expected total. p is None when the rate is not computable."""
    out = halves_rate(ctx, s1)
    s1 = _f(s1) or 0.45
    out["p_total"] = two_goal_half_p(s1 * mu_total, (1 - s1) * mu_total) if mu_total is not None else None
    out["w"] = BH_RATE_W
    out["p"] = (BH_RATE_W * out["rate"] + (1 - BH_RATE_W) * out["p_total"]
                if out["rate"] is not None and out["p_total"] is not None else None)
    return out


def halves_line(bh):
    """'71% measured (home side 6 of 8 home games, away side 4 of 6 away games; league 61%, shrunk over 10 games);
    total-based 64%; blended 68% (50% measured)' - or the missing-data reason."""
    if not bh:
        return None
    if bh.get("rate") is None:
        return bh.get("missing") or BH_MISSING
    h, a = bh["home"], bh["away"]
    s = (f"{bh['rate']:.0%} measured (home side {h['hits']} of {h['n']} {h['where']}, away side {a['hits']} of "
         f"{a['n']} {a['where']} had a half with 2+ goals; league {bh['league']:.0%}, shrunk over {bh['k']} games)")
    if bh.get("p") is not None:
        s += f"; total-based {bh['p_total']:.0%}; blended {bh['p']:.0%} ({bh['w']:.0%} measured)"
    return s


def _adjust_availability(event, mu_h, mu_a, adj):
    """Injuries / suspensions: the capped factors the stats engine applies (tools/hfpts_availability, 0.90-1.10)."""
    if not event:
        return mu_h, mu_a
    from tools import hfpts_availability as AV
    av = AV.availability_factors(event)
    if not av.get("applied"):
        return mu_h, mu_a
    adj.append(AV.evidence_text(av, event.get("home", "Home"), event.get("away", "Away")))
    return mu_h * av["home"], mu_a * av["away"]


def _bad_weather(blk):
    """[plain-English reasons] for rain >= 2 mm and wind >= 30 km/h in the scraped forecast."""
    w = (blk or {}).get("weather") or {}
    rain, wind = _f(w.get("precip_mm")), _f(w.get("wind_kmh"))
    out = []
    if rain is not None and rain >= WEATHER_RAIN_MM:
        out.append(f"rain {rain:g} mm")
    if wind is not None and wind >= WEATHER_WIND_KMH:
        out.append(f"wind {wind:g} km/h")
    return out


def _adjust_weather(blk, mu_h, mu_a, adj):
    bad = _bad_weather(blk)
    if not bad:
        return mu_h, mu_a
    k = WEATHER_DAMP ** len(bad)
    adj.append(f"Weather: {' and '.join(bad)} forecast, expected goals x{k:.2f}")
    return mu_h * k, mu_a * k


def _adjust_h2h(h2h, mu_h, mu_a, adj):
    """Shrink the expected total toward the head-to-head average (>= H2H_MIN_N meetings, weight n / (n + 20)); the
    home / away split is kept."""
    n = len(h2h)
    if n < H2H_MIN_N or mu_h + mu_a <= 0:
        return mu_h, mu_a
    avg = sum(x[0] + x[1] for x in h2h) / n
    w = n / (n + H2H_PRIOR_N)
    tot = mu_h + mu_a
    new = (1 - w) * tot + w * avg
    adj.append(f"Head to head: {n} meetings averaging {avg:.2f} goals pull the total {tot:.2f} -> {new:.2f}")
    return mu_h * new / tot, mu_a * new / tot


def _side_bookings(b, which):
    """A side's bookings per game (yellow 1, red 2) from specialsRecent `which` ("for" / "against"), or None."""
    sp = (b or {}).get("specials") or {}
    if (_f(sp.get("n")) or 0) < CARDS_SPECIALS_N:
        return None
    x = sp.get(which) or {}
    y, r = _f(x.get("yellow")), _f(x.get("red"))
    if y is not None:
        return y + 2 * (r or 0.0)
    return _f(x.get("cards"))


def _cards_estimate(blk):
    """{"cards_mu", "cards_league", "ref_factor", "cards_src"}: expected match bookings from each side's own bookings
    (specialsRecent, else disciplinary) averaged with what its opponent's opponents collect, times the referee factor.
    All None when a side has no bookings data."""
    none = {"cards_mu": None, "cards_league": None, "ref_factor": None, "cards_src": None}
    if not blk:
        return none
    per = []
    src = "specialsRecent"
    for sd, od in (("home", "away"), ("away", "home")):
        own = _side_bookings(blk[sd], "for")
        if own is None:
            y = _f(blk[sd].get("yellow_avg"))
            own = y + 2 * (_f(blk[sd].get("red_avg")) or 0.0) if y is not None else None
            src = "disciplinary"
        if own is None:
            return none
        opp = _side_bookings(blk[od], "against")
        per.append(own if opp is None else (own + opp) / 2)
    ref = blk.get("referee") or {}
    rf = float(ref.get("factor") or 1.0)
    lg = blk.get("league") or {}
    ly = _f(lg.get("yellow_avg"))
    league = ly + 2 * (_f(lg.get("red_avg")) or 0.0) if ly is not None else None
    return {"cards_mu": sum(per) * rf, "cards_league": league, "ref_factor": rf, "cards_src": src}


def _momentum(blk, fav_sd):
    """(+1 | -1 | 0, reason): is the favourite's form going the right way against the other side's?"""
    if not blk:
        return 0, None
    opp = "away" if fav_sd == "home" else "home"
    score, why = 0, []
    tf, to = _f(blk[fav_sd].get("trend_last5")), _f(blk[opp].get("trend_last5"))
    if tf is not None and to is not None and abs(tf - to) >= FORM_TREND_MIN:
        score += 1 if tf > to else -1
        why.append(f"table places over 5 rounds {tf:+g} v {to:+g}")
    pf, po = form_points(blk, fav_sd), form_points(blk, opp)
    if pf is not None and po is not None and abs(pf - po) >= FORM_POINTS_MIN:
        score += 1 if pf > po else -1
        why.append(f"last-5 points {pf} v {po}")
    return (0, None) if score == 0 else ((1 if score > 0 else -1), "; ".join(why))

#: the largest expected goal difference elo_gd may return, as a share of the total (each side keeps some goals)
ELO_GD_CAP = 0.95


def elo_gd(mu_t, diff):
    """The expected goal difference that gives P(home) - P(away) = `diff` with `mu_t` total goals under independent
    Poisson (outcome_probs): how the Elo-implied result reads on the goals scale. Bisection; capped at +/- ELO_GD_CAP
    x the total so neither side's expectation reaches zero."""
    lim = ELO_GD_CAP * mu_t
    lo, hi = -lim, lim

    def f(g):
        ph, _, pa = outcome_probs((mu_t + g) / 2, (mu_t - g) / 2)
        return ph - pa - diff
    if f(hi) <= 0:
        return hi
    if f(lo) >= 0:
        return lo
    for _ in range(40):
        mid = (lo + hi) / 2
        if f(mid) < 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def form_points(blk, sd):
    """Points from the last-5 form string (W=3, D=1), or None."""
    last5 = (blk or {}).get(sd, {}).get("last5") if blk else None
    if not last5:
        return None
    return sum({"W": 3, "D": 1, "L": 0}.get(ch, 0) for ch in str(last5).upper())


def _near_below(mu, lines):
    """The largest line not above `mu` (the line the data actually clears)."""
    ok = [x for x in lines if x <= mu + 1e-9]
    return max(ok) if ok else min(lines)


def _near_above(mu, lines, cushion=0.0):
    """The smallest line at least `mu + cushion` above (the line the data stays under)."""
    ok = [x for x in lines if x >= mu + cushion - 1e-9]
    return min(ok) if ok else max(lines)


#: the goals story is expressed on the 2.5 ladder and above. Over 1.5 is a near-certainty
#: that says nothing about the data, and it is not what any of the owner's goals picks use.
GOALS_FLOOR_LINE = 2.5
GOALS_CAP_LINE = 3.5
#: ladders the goals story may use (owner 2026-11-29: his own picks run Over 2 .. Over 3 and Under 3.5): an Over below
#: 2 or above 3.5, and an Under below 2.5 or above 4.5, is never the market that reflects a goals story
GOALS_OVER_MIN = 2.0
GOALS_UNDER_MIN = 2.5
GOALS_UNDER_MAX = 4.5
#: a line must sit this far under the central estimate to be "cleared" rather than "hoped for"
CLEAR_MARGIN = 0.60
UNDER_CUSHION = 0.80
CORNER_MARGIN = 1.00


def _strength(value, edge, span):
    """How far `value` sits beyond `edge`, in units of `span`. Negative means the story does not fire."""
    return (value - edge) / span if value is not None else None


def block_lines(c, ctx):
    """The combined-data facts a pick can cite, in the order the owner's own reviews use them."""
    blk = c.get("blk")
    if not blk:
        return []
    home, away = (ctx.get("e") or {}).get("home", "Home"), (ctx.get("e") or {}).get("away", "Away")
    out = []
    for sd, nm in (("home", home), ("away", away)):
        b = blk.get(sd) or {}
        bits = []
        if b.get("last5"):
            pts = form_points(blk, sd)
            bits.append(f"last 5 {b['last5']}" + (f" ({pts} pts)" if pts is not None else ""))
        if b.get("pos") is not None and b.get("gf") is not None:
            bits.append(f"{b['pos']}th, {b['gf']}/{b['ga']}")
        if b.get("venue_gf") is not None and b.get("venue_ga") is not None and b.get("venue_played"):
            bits.append(f"{sd} split {b['venue_gf']}/{b['venue_ga']} in {b['venue_played']}")
        if b.get("clean_sheets") is not None and b.get("pv_matches"):
            bits.append(f"{b['clean_sheets']} clean sheet{'' if b['clean_sheets'] == 1 else 's'} in the last {b['pv_matches']} tracked games")
        if bits:
            out.append(f"{nm}: " + ", ".join(bits))
    cond = blk.get("conditions") or {}
    if cond.get("altitude_m"):
        out.append(f"Altitude {cond['altitude_m']}m")
    if cond.get("travel_km"):
        out.append(f"Travel {cond['travel_km']}km")
    inj = blk.get("injuries") or {}
    n_out = sum((inj.get(sd) or {}).get("count") or 0 for sd in ("home", "away"))
    if n_out:
        out.append(f"{n_out} player(s) out")
    ref = blk.get("referee") or {}
    if ref.get("name") or ref.get("referee"):
        out.append(f"Referee {ref.get('name') or ref.get('referee')}")
    for line in (blk.get("commentary") or [])[:2]:
        if isinstance(line, str) and line:
            out.append(line)
    return out


def stories_of(ctx, c=None):
    """[(story, strength, evidence)] - every story the combined data tells, strongest first.

    A fixture rarely tells one story. Al-Hilal away at Al-Ettifaq is both a high-total
    fixture (3.2 goals) and a two-goal dominance, and the owner's pick is the handicap -
    so the engine must not impose a global priority. Each story is scored on how far the
    data sits beyond the point where the story starts, and the SLIP decides which family
    it is allowed to draw from (see SLIP_STORIES / match_for_slip).
    """
    c = c or central(ctx)
    home, away = (ctx.get("e") or {}).get("home", "Home"), (ctx.get("e") or {}).get("away", "Away")
    mu_t, mu_h, mu_a, gd = c["mu_total"], c["mu_home"], c["mu_away"], c["gd"]
    base = []
    if mu_t is not None:
        base.append(f"Expected goals {home} {mu_h:.2f} + {away} {mu_a:.2f} = {mu_t:.2f}")
    if c["row_over25"] is not None:
        base.append(f"Last games clearing 2.5 goals: {c['row_over25']:.0%}")
    if c["league_o25"] is not None:
        base.append(f"League over 2.5 rate {c['league_o25']:.0%}")
    if c["h2h_total"] is not None:
        base.append(f"Head to head ({h2h_count_text(c.get('h2h_n'))}) averages {c['h2h_total']:.2f} goals")
    base += block_lines(c, ctx)

    if mu_t is None:
        return []

    out = []
    s = _strength(mu_t, GOALS_HIGH_MU, 0.60)
    if s is not None and s >= 0:
        ev = list(base)
        if c["row_over25"] is not None and c["row_over25"] >= GOALS_HIGH_ROWS:
            ev.append(f"{c['row_over25']:.0%} of recent games cleared 2.5 goals, confirming the total")
        out.append(("GOALS_HIGH", round(s, 4), ev))
    s = _strength(GOALS_LOW_MU, mu_t, 0.60)
    if s is not None and s >= 0:
        ev = list(base)
        if c["row_over25"] is not None and c["row_over25"] <= GOALS_LOW_ROWS:
            ev.append(f"only {c['row_over25']:.0%} of recent games reached 3 goals")
        out.append(("GOALS_LOW", round(s, 4), ev))

    if gd is not None and abs(gd) >= DOMINANT_GD:
        side = home if gd > 0 else away
        weak = mu_a if gd > 0 else mu_h
        ds = _strength(abs(gd), DOMINANT_GD, 0.50)
        ev = list(base) + [f"Expected goal difference {gd:+.2f} in {side}'s favour"]
        if gd > 0 and c["h2h_home_w"] is not None and c["h2h_home_w"] >= 0.6 and (c.get("h2h_n") or 0) >= 3:
            ev.append(f"Head to head: {home} won {c['h2h_home_w']:.0%} of {h2h_count_text(c.get('h2h_n'))}")
        if gd < 0 and c["h2h_away_w"] is not None and c["h2h_away_w"] >= 0.6 and (c.get("h2h_n") or 0) >= 3:
            ev.append(f"Head to head: {away} won {c['h2h_away_w']:.0%} of {h2h_count_text(c.get('h2h_n'))}")
        # congestion (owner 2026-11-29): a favourite likely to rotate tells a weaker dominance / to-nil story
        rot = ((c.get("blk") or {}).get("home" if gd > 0 else "away") or {}).get("rotation_risk") in (True, "high", "High")
        if rot:                                     # same test as caveats_of
            ds *= ROTATION_SCALE
            ev.append(f"{side} may rotate (congested schedule): story strength x{ROTATION_SCALE:g}")
        out.append(("HOME_DOMINANT" if gd > 0 else "AWAY_DOMINANT", round(ds, 4), ev))
        # "win to nil" is a different claim from "wins": it needs clean-sheet evidence, not
        # just a weak opponent. Al-Hilal at a 2.6 v 0.6 fixture took the handicap; Inter,
        # who had blanked Genoa in three of four meetings, took the nil.
        cs_h2h = c.get("h2h_home_cs") if gd > 0 else c.get("h2h_away_cs")
        cs_rate = None
        if c.get("blk"):
            cs_rate = (c["blk"].get("home" if gd > 0 else "away") or {}).get("cs_rate")
        if weak is not None and weak <= NIL_MU and ((cs_h2h is not None and cs_h2h >= 0.5)
                                                   or (cs_rate is not None and cs_rate >= 0.4)):
            ns = ds + _strength(NIL_MU, weak, 0.30) * (ROTATION_SCALE if rot else 1.0)
            why = [f"{away if gd > 0 else home} expected to score only {weak:.2f}"]
            if cs_h2h is not None and cs_h2h >= 0.5:
                why.append(f"kept a clean sheet in {cs_h2h:.0%} of meetings")
            out.append((("HOME_TO_NIL" if gd > 0 else "AWAY_TO_NIL"), round(ns, 4), ev + why))

    if c["corners_min"] is not None:
        cs = _strength(c["corners_min"], CORNERS_MU, 1.50)
        if cs is not None and cs >= 0:
            out.append(("CORNERS_HIGH", round(cs, 4),
                        [f"Corner data: {c['corners_mu']:.1f} total per game, weaker side {c['corners_min']:.1f}"]))

    cm = c.get("cards_mu")
    if cm is not None:
        lg_c = c.get("cards_league")
        edge = max(CARDS_HIGH_MU, CARDS_HIGH_LG * lg_c) if lg_c else CARDS_HIGH_MU
        ks = _strength(cm, edge, 1.0)
        if ks >= 0:
            out.append(("CARDS_HIGH", round(ks, 4), [cards_line(c)]))

    if c["btts_rows"] is not None:
        ev = [f"Both teams scored in {c['btts_rows']:.0%} of last games"]
        s = _strength(c["btts_rows"], 0.65, 0.15)
        if s is not None and s >= 0 and mu_h >= 1.2 and mu_a >= 1.2:
            out.append(("BTTS_YES", round(s, 4), ev))
        s = _strength(0.40, c["btts_rows"], 0.15)
        if s is not None and s >= 0:
            out.append(("BTTS_NO", round(s, 4), ev))

    fh = mu_t * (c["s1"] or 0.45)
    s = _strength(fh, 1.35, 0.50)
    if s is not None and s >= 0:
        out.append(("HALVES_HIGH", round(s, 4), [f"First-half share {c['s1']:.2f} gives {fh:.2f} first-half goals"]))
    s = _strength(0.70, fh, 0.50)
    if s is not None and s >= 0:
        out.append(("HALVES_LOW", round(s, 4), [f"First-half share {c['s1']:.2f} gives {fh:.2f} first-half goals"]))

    # ---- stories beyond goals / BTTS / corners (owner 2026-11-29)
    ph, pdr, pa_ = c.get("p_home"), c.get("p_draw"), c.get("p_away")
    if gd is not None and ph is not None:
        agd = abs(gd)
        fav = "HOME" if gd > 0 else "AWAY"
        favn, weakn = (home, away) if gd > 0 else (away, home)
        pf, po = (ph, pa_) if gd > 0 else (pa_, ph)
        gd_line = f"Expected goal difference {gd:+.2f} ({home} {mu_h:.2f}, {away} {mu_a:.2f})"
        mom, mom_why = _momentum(c.get("blk"), "home" if gd > 0 else "away")
        nudge = FORM_NUDGE * mom
        mom_ev = [f"Form direction {'favours' if mom > 0 else 'is against'} {favn} ({mom_why})"] if mom else []
        if WEH_GD <= agd < DOMINANT_GD:
            out.append((f"{fav}_WEH", round(max(0.0, _strength(agd, WEH_GD, 0.5) + nudge), 4),
                        [gd_line, f"{favn} are the clearer side but not a runaway, so winning one half is likelier than winning the match"] + mom_ev))
        if DNB_MIN_P <= pf <= DNB_MAX_P and pf - po >= DNB_LEAD:
            out.append((f"{fav}_DNB", round(max(0.0, _strength(pf - po, DNB_LEAD, 0.15) + nudge), 4),
                        [f"{favn} win chance {pf:.0%} against {po:.0%} for {weakn}, with a {pdr:.0%} draw risk the stake is refunded on"] + mom_ev))
        if pdr <= NO_DRAW_P:
            out.append(("NO_DRAW", round(_strength(NO_DRAW_P, pdr, 0.04) * 0.5, 4),
                        [f"Draw chance only {pdr:.0%} in the goals model: one of the two sides wins"]))
        if agd >= FAV_OVER_GD and mu_t >= FAV_OVER_MU:
            s = min(_strength(mu_t, FAV_OVER_MU, 0.6), _strength(agd, FAV_OVER_GD, 0.5))
            out.append((f"{fav}_OR_OVER", round(s, 4),
                        [f"{favn} favoured ({gd_line}) in a {mu_t:.2f}-goal fixture: the win alone, or 3+ goals, lands it"]))
        if COVER_GD_LO <= agd <= COVER_GD_HI:
            out.append((("AWAY" if gd > 0 else "HOME") + "_COVER", round(_strength(1.5 - agd, 0.30, 0.5), 4),
                        [gd_line, f"{weakn} only need to lose by one goal or avoid defeat to cover the handicap"]))
        for sd, nm, mu in (("HOME", home, mu_h), ("AWAY", away, mu_a)):
            if mu >= TEAM_OVER_MU:   # raw strength keeps its old 1.90 / 0.80 reference points: a wider trigger must not outrank a told story
                out.append((f"{sd}_TEAM_OVER", round(max(0.05, _strength(mu, 1.90, 0.5)), 4),
                            [f"{nm} expected {mu:.2f} goals from the combined data"]))
            if mu <= TEAM_UNDER_MU:
                out.append((f"{sd}_TEAM_UNDER", round(max(0.05, _strength(0.80, mu, 0.3)), 4),
                            [f"{nm} expected only {mu:.2f} goals from the combined data"]))
    # audit 2026-12-01: the measured two-goal-half rate is the primary evidence (halves_estimate); no rate, no story
    bh = c.get("bh") or {}
    if mu_t is not None and bh.get("p") is not None and bh["p"] >= BH_NO_P:
        out.append(("BH_UNDER_NO", round(_strength(bh["p"], BH_NO_P, BH_NO_P_SPAN) * 0.6, 4),
                    [f"Two-goal halves: {halves_line(bh)}",
                     f"{mu_t:.2f} goals expected (the total-based part of the estimate)"]))
    if mu_t is not None:
        mu1 = mu_t * (c["s1"] or 0.45)
        best = (1, _pois(1, mu1))
        if mu1 >= EXCL_1H_MU and best[1] <= EXCL_1H_P:
            out.append((f"EXCLUDED_1H_{best[0]}", round(_strength(0.30, best[1], 0.10) * 0.5, 4),
                        [f"First-half goals expected {mu1:.2f}: exactly {best[0]} has only a {best[1]:.0%} chance"]))

    out.sort(key=lambda x: (-x[1], x[0]))
    return out


def story_of(ctx, c=None):
    """(story, evidence) of the strongest story, or (None, reason)."""
    got = stories_of(ctx, c)
    if not got:
        return None, "no goals model (xG, form and venue splits all missing)"
    return got[0][0], got[0][2]


#: which stories a slip kind is allowed to draw from. The slip declares the family; the
#: combined data chooses the line and the side. None = any story (the open slips).
SLIP_STORIES = {
    "GOALS_ONLY": ("GOALS_HIGH", "GOALS_LOW"),
    "STATS_GOALS": ("GOALS_HIGH", "GOALS_LOW", "HOME_OR_OVER", "AWAY_OR_OVER"),
    "LADDER_OVER15": ("GOALS_HIGH",),
    "LADDER_OVER25": ("GOALS_HIGH",),
    "LADDER_WEH": ("HOME_WEH", "AWAY_WEH"),
    "BTTS_GG": ("BTTS_YES", "BTTS_NO"),
    "STATS_BTTS": ("BTTS_YES", "BTTS_NO"),
    "CORNERS_OVER": ("CORNERS_HIGH",),
    "STATS_CORNERS": ("CORNERS_HIGH",),
    "RESULTS": ("HOME_TO_NIL", "AWAY_TO_NIL", "HOME_DOMINANT", "AWAY_DOMINANT"),
    "STATS_RESULT_HANDICAP": ("HOME_TO_NIL", "AWAY_TO_NIL", "HOME_DOMINANT", "AWAY_DOMINANT", "HOME_WEH", "AWAY_WEH",
                              "HOME_DNB", "AWAY_DNB", "NO_DRAW", "HOME_COVER", "AWAY_COVER"),
    "HALVES": ("HALVES_HIGH", "HALVES_LOW"),
    "STATS_HALVES": ("HALVES_HIGH", "HALVES_LOW", "BH_UNDER_NO", "EXCLUDED_1H_1", "EXCLUDED_1H_2"),
    "STATS_TEAM_GOALS": ("HOME_TEAM_OVER", "AWAY_TEAM_OVER", "HOME_TEAM_UNDER", "AWAY_TEAM_UNDER"),
    "STATS_CARDS": ("CARDS_HIGH",),
    "ELITE_BANKERS": None, "STATS_BEST": None, "TOP39": None, "LOWCONF": None,
    "RANDOM_25": None, "MORNING_KO": None, "EVENING_KO": None,
}


def match_for_slip(slip_kind, ctx, rows, c=None):
    """(row, story, reason) - the market that matches the story this slip is allowed to tell."""
    c = c or central(ctx)
    allowed = SLIP_STORIES.get(slip_kind, None)
    got = [g for g in stories_of(ctx, c) if allowed is None or g[0] in allowed]
    for story, _s, ev in got:
        row, why = match_market(story, c, rows, ctx)
        if row is not None:
            return row, story, "; ".join([why] + ev[:3])
    if not got:
        return None, None, f"the combined data tells no {slip_kind} story on this fixture"
    return None, got[0][0], f"story {got[0][0]} found but its market is not priced"


# ------------------------------------------------------------------ story -> market
def _rows_of(rows, fam_kw):
    return [r for r in rows if fam_kw in str(r.get("fam") or r.get("family") or "").lower()]


def _side_line(text):
    """("over"|"under", line) parsed from a selection like "Over 2 Goals" / "Corners Over 8.5"."""
    t = str(text or "")
    low = t.lower()
    side = "over" if "over" in low else ("under" if "under" in low else None)
    m = re.search(r"(\d+(?:\.\d+)?)", t)
    return side, (float(m.group(1)) if m else None)


def _pick_line(rows, fam_kw, side, mu, margin, lo=None, hi=None):
    """The priced line on `side` that the central estimate clears (over) or stays under (under).

    `lo` / `hi` bound the ladder the story may be expressed on (owner's own picks never use Over 0.5/1.5 or Over 4.5+
    for a goals story, and "Under 0.5" says nothing about a fixture): a line outside it is not a candidate."""
    cands = []
    for r in _rows_of(rows, fam_kw):
        sd, line = _side_line(r.get("selection"))
        if sd == side and line is not None and (lo is None or line >= lo) and (hi is None or line <= hi):
            cands.append((line, r))
    if not cands:
        return None
    if side == "over":
        ok = [x for x in cands if x[0] <= mu - margin + 1e-9]
        return (max(ok, key=lambda x: x[0])[1] if ok else min(cands, key=lambda x: x[0])[1])
    ok = [x for x in cands if x[0] >= mu + margin - 1e-9]
    return (min(ok, key=lambda x: x[0])[1] if ok else max(cands, key=lambda x: x[0])[1])


def _team_row(rows, fam_kw, team, kind, handicap=None):
    """A row in `fam_kw` whose selection names `team`; `kind` = "win" | "nil" | "ah"."""
    for r in _rows_of(rows, fam_kw):
        sel = str(r.get("selection") or "")
        low = sel.lower()
        if team.lower() not in low:
            continue
        if kind == "win" and "to win" in low:
            return r
        if kind == "nil" and "win to nil" in low and "no" not in low.split("-")[-1].strip().lower():
            return r
        if kind == "ah" and handicap is not None and f"{handicap:g}" in sel.replace("+", ""):
            return r
    return None


def match_market(story, c, rows, ctx=None):
    """(row, reason) - the priced market that matches the story, or (None, reason).

    The choice is by DISTANCE FROM THE CENTRAL ESTIMATE against the lines the bookmaker
    actually prices, so the price is never consulted. Lines are parsed from the selection
    text because SportyBet mixes whole lines ("Over 2 Goals") with half lines ("Over 2.5").
    """
    if story is None:
        return None, "no story to match"
    e = (ctx or {}).get("e") or {}
    home, away = e.get("home", "Home"), e.get("away", "Away")
    mu_t, mu_h, mu_a = c["mu_total"], c["mu_home"], c["mu_away"]

    if story == "GOALS_HIGH":
        r = _pick_line(rows, "goals o/u", "over", mu_t, CLEAR_MARGIN, lo=GOALS_OVER_MIN, hi=GOALS_CAP_LINE)
        return (r, f"data says {mu_t:.2f} goals; {r.get('selection')} is the line it clears") if r \
            else (None, "no totals Over line priced")
    if story == "GOALS_LOW":
        r = _pick_line(rows, "goals o/u", "under", mu_t, UNDER_CUSHION, lo=GOALS_UNDER_MIN, hi=GOALS_UNDER_MAX)
        return (r, f"data says {mu_t:.2f} goals; {r.get('selection')} is the line it stays under") if r \
            else (None, "no totals Under line priced")
    if story in ("HOME_TO_NIL", "AWAY_TO_NIL"):
        team, opp_mu = (home, mu_a) if story == "HOME_TO_NIL" else (away, mu_h)
        r = _team_row(rows, "win to nil", team, "nil") or _team_row(rows, "1x2", team, "win")
        return (r, f"{opp_mu and f'{opp_mu:.2f}'} expected for the opponent; {team} winning without conceding") if r \
            else (None, f"no {team} win-to-nil or win priced")
    if story in ("HOME_DOMINANT", "AWAY_DOMINANT"):
        is_home = story == "HOME_DOMINANT"
        team = home if is_home else away
        if abs(c["gd"]) >= STRONG_GD:
            r = _team_row(rows, "asian handicap", team, "ah", handicap=-1.0)
            if r:
                return r, f"goal difference {c['gd']:+.2f}; a one-goal {team} win is a push, not a loss"
        r = _team_row(rows, "1x2", team, "win")
        return (r, f"goal difference {c['gd']:+.2f} for {team}") if r else (None, f"no {team} 1X2 price")
    if story == "CORNERS_HIGH":
        base = c["corners_min"] if c.get("corners_min") is not None else c["corners_mu"]
        r = _pick_line(rows, "corners total", "over", base, CORNER_MARGIN)
        return (r, f"the weaker side's corner split is {base:.1f}; {r.get('selection')} is the line both clear") if r \
            else (None, "no corners Over line priced")
    if story == "CARDS_HIGH":
        r = _pick_bookings_over(rows, c["cards_mu"])
        return (r, f"the data says {c['cards_mu']:.1f} bookings; {r.get('selection')} is the line it clears") if r \
            else (None, "no bookings Over line priced")
    if story in ("BTTS_YES", "BTTS_NO"):
        want = "yes" if story == "BTTS_YES" else "no"
        for r in _rows_of(rows, "btts"):
            if want in str(r.get("selection") or "").lower():
                return r, f"both teams scored in {c['btts_rows']:.0%} of last games"
        return None, "no BTTS price"
    if story in ("HALVES_HIGH", "HALVES_LOW"):
        fh = (mu_t or 0.0) * (c["s1"] or 0.45)
        side = "over" if story == "HALVES_HIGH" else "under"
        r = _pick_line(rows, "fh/sh goals", side, fh, CLEAR_MARGIN)
        return (r, f"first-half expectation {fh:.2f}; {r.get('selection')}") if r else (None, "no first-half line priced")
    return _match_extra(story, c, rows, home, away)


BOOKINGS_OU = "Bookings - Over/Under"


def _pick_bookings_over(rows, mu):
    """The match-bookings Over line the expected bookings clear by CARDS_MARGIN (the lowest Over when none does,
    mirroring corners). Only the full-time match total (market 139): its selection reads 'Bookings - Over/Under
    Over 4.5', so the side is parsed from the text after the market name."""
    cands = []
    for r in rows:
        sel = str(r.get("selection") or "")
        if not sel.startswith(BOOKINGS_OU + " "):
            continue
        side, line = _side_line(sel[len(BOOKINGS_OU):])
        if side == "over" and line is not None:
            cands.append((line, r))
    if not cands:
        return None
    ok = [x for x in cands if x[0] <= mu - CARDS_MARGIN + 1e-9]
    return (max(ok, key=lambda x: x[0]) if ok else min(cands, key=lambda x: x[0]))[1]


def cards_line(c):
    """One plain sentence on the bookings estimate and what fed it."""
    s = f"Bookings data: {c['cards_mu']:.1f} expected (each side's own bookings with what its opponents collect, " \
        f"{c.get('cards_src')})"
    if c.get("cards_league"):
        s += f"; league average {c['cards_league']:.1f}"
    if c.get("ref_factor") not in (None, 1.0):
        s += f"; referee card rate x{c['ref_factor']:.2f}"
    return s


def _sel_rows(rows, fam_kw, test):
    return [r for r in _rows_of(rows, fam_kw) if test(str(r.get("selection") or ""))]


def _match_extra(story, c, rows, home, away):
    """Markets of the stories beyond goals / BTTS / corners / results (owner 2026-11-29)."""
    def team_of(sd):
        return home if sd == "HOME" else away

    if story.endswith("_WEH"):
        t = team_of(story.split("_")[0]).lower()
        got = _sel_rows(rows, "win either half", lambda s: t in s.lower() and s.lower().endswith("- yes"))
        return (got[0], f"{team_of(story.split('_')[0])} to win either half") if got else (None, "no win-either-half price")
    if story.endswith("_DNB"):
        t = team_of(story.split("_")[0]).lower()
        got = _sel_rows(rows, "dnb", lambda s: t in s.lower() and s.lower().endswith("draw no bet"))
        return (got[0], f"{team_of(story.split('_')[0])} draw no bet") if got else (None, "no draw-no-bet price")
    if story == "NO_DRAW":
        got = _sel_rows(rows, "double chance", lambda s: "(12)" in s)
        return (got[0], f"draw chance {c['p_draw']:.0%}; home or away") if got else (None, "no home-or-away double chance price")
    if story.endswith("_OR_OVER"):
        sd = story.split("_")[0]
        t = team_of(sd).lower()
        got = _sel_rows(rows, "result/goals combos", lambda s: t in s.lower() and " or over 2.5 - yes" in s.lower())
        return (got[0], f"{team_of(sd)} or Over 2.5") if got else (None, "no side-or-over-2.5 price")
    if story == "BH_UNDER_NO":
        got = _sel_rows(rows, "halves specials", lambda s: s.lower() == "both halves under 1.5 - no")
        p = (c.get("bh") or {}).get("p")
        why = f"a half with 2+ goals {p:.0%} likely (measured rate blended with the total)" if p is not None \
            else f"{c['mu_total']:.2f} goals: one half gets 2+"
        return (got[0], why) if got else (None, "no both-halves-under price")
    if story.startswith("EXCLUDED_1H_"):
        n = story.rsplit("_", 1)[1]
        got = _sel_rows(rows, "excluded goals", lambda s: s == f"1H Total goals NOT {n}")
        return (got[0], f"first-half goals not exactly {n}") if got else (None, "no first-half excluded-goals price")
    if story.endswith("_TEAM_OVER") or story.endswith("_TEAM_UNDER"):
        sd = story.split("_")[0]
        team = team_of(sd)
        over = story.endswith("OVER")
        mu = c["mu_home"] if sd == "HOME" else c["mu_away"]
        cands = []
        for r in _rows_of(rows, "team goals"):
            sel = str(r.get("selection") or "")
            if not sel.startswith(team + " "):
                continue
            side, line = _side_line(sel[len(team):])
            if line is not None and line in TEAM_LINES and side == ("over" if over else "under"):
                cands.append((line, r))
        if not cands:
            return None, "no team total price"
        if over:
            ok = [x for x in cands if x[0] <= mu - TEAM_OVER_MARGIN + 1e-9]
            pick = max(ok, key=lambda x: x[0]) if ok else None
        else:
            ok = [x for x in cands if x[0] >= mu + TEAM_UNDER_MARGIN - 1e-9 and x[0] >= 1.5]
            pick = min(ok, key=lambda x: x[0]) if ok else None
        if pick is None:
            return None, f"no team total line fits {team}'s {mu:.2f} expected goals"
        return pick[1], f"{team} expected {mu:.2f} goals; {pick[1].get('selection')} is the line that fits"
    if story.endswith("_COVER"):
        sd = story.split("_")[0]
        t = team_of(sd)
        for h in ("+1", "+1.5"):
            got = _sel_rows(rows, "asian handicap", lambda s, h=h: s == f"{t} {h}")
            if got:
                return got[0], f"{t} {h} handicap"
        return None, "no +1 / +1.5 handicap price"
    return None, f"story {story} has no market mapping"


# ------------------------------------------------------------------ the model's lean (owner 2026-11-29)
LEAN_GOALS_LINE = 2.55      # a total above this leans Over, below it leans Under
LEAN_SCALE = 0.30           # a lean never outranks a told story: its percentile is scaled into the "Lean" band


def lean_stories(c, ctx):
    """[(story, strength, evidence)] - what the central estimate leans to when no story clears its own bar.

    Mid-range fixtures (neither a high nor a low total, no runaway side) still have a best-supported direction: the
    totals side of the expected goals, whether both sides score, and which side the goal model prefers. Each lean is
    a plain reading of the same combined data, never a price judgement."""
    out = []
    e = (ctx or {}).get("e") or {}
    home, away = e.get("home", "Home"), e.get("away", "Away")
    mu_t, mu_h, mu_a = c.get("mu_total"), c.get("mu_home"), c.get("mu_away")
    if mu_t is None or mu_h is None or mu_a is None:
        return out
    base = f"Expected goals {home} {mu_h:.2f} + {away} {mu_a:.2f} = {mu_t:.2f}"
    out.append(("LEAN_GOALS", min(1.0, abs(mu_t - LEAN_GOALS_LINE) / 0.90),
                [base, "No total is clearly high or low, so this is the side of the goals line the data leans to"]))
    pb = (1 - math.exp(-mu_h)) * (1 - math.exp(-mu_a))
    out.append(("LEAN_BTTS", min(1.0, abs(pb - 0.5) / 0.25),
                [base, f"Goal model gives both sides scoring a {pb:.0%} chance"]))
    ph, pa_ = c.get("p_home"), c.get("p_away")
    if ph is not None and pa_ is not None and abs(ph - pa_) >= 0.08:
        fav, po, pf = (home, pa_, ph) if ph > pa_ else (away, ph, pa_)
        out.append(("LEAN_RESULT", min(1.0, (pf - po) / 0.40),
                    [base, f"Goal model gives {fav} a {pf:.0%} win chance against {po:.0%}: the side the data prefers"]))
    return sorted(out, key=lambda x: -x[1])


def match_lean(story, c, rows, ctx=None):
    """(row, reason) for a lean story: the priced line nearest the estimate, on the side the data leans to."""
    e = (ctx or {}).get("e") or {}
    home, away = e.get("home", "Home"), e.get("away", "Away")
    mu_t, mu_h, mu_a = c["mu_total"], c["mu_home"], c["mu_away"]
    live = [r for r in rows if "derived" not in str(r.get("selection") or "").lower()]
    if story == "LEAN_GOALS":
        if mu_t >= LEAN_GOALS_LINE:
            r = _pick_line(live, "goals o/u", "over", mu_t, 0.30, lo=1.5, hi=GOALS_CAP_LINE)
            ok = r is not None and _side_line(r.get("selection"))[1] <= mu_t
            return (r, f"data says {mu_t:.2f} goals; {r.get('selection')} sits under it") if ok else (None, "no totals Over line fits")
        r = _pick_line(live, "goals o/u", "under", mu_t, 0.30, lo=GOALS_UNDER_MIN, hi=GOALS_UNDER_MAX)
        ok = r is not None and _side_line(r.get("selection"))[1] >= mu_t
        return (r, f"data says {mu_t:.2f} goals; {r.get('selection')} sits above it") if ok else (None, "no totals Under line fits")
    if story == "LEAN_BTTS":
        pb = (1 - math.exp(-mu_h)) * (1 - math.exp(-mu_a))
        want = "yes" if pb >= 0.5 else "no"
        for r in _rows_of(live, "btts"):
            if want in str(r.get("selection") or "").lower():
                return r, f"goal model gives both teams scoring {pb:.0%}"
        return None, "no BTTS price"
    if story == "LEAN_RESULT":
        ph, pa_ = c["p_home"], c["p_away"]
        team, code = (home, "1X") if ph > pa_ else (away, "X2")
        dc = _sel_rows(live, "double chance", lambda s: s.endswith(f"({code})"))
        if dc:
            return dc[0], f"{team} are the side the goal model prefers; the draw is covered"
        nb = _sel_rows(live, "dnb", lambda s: s.lower().startswith(team.lower()) and s.lower().endswith("draw no bet"))
        if nb:
            return nb[0], f"{team} are the side the goal model prefers"
        w = _team_row(live, "1x2", team, "win")
        return (w, f"{team} are the side the goal model prefers") if w else (None, f"no {team} result price")
    return None, f"story {story} has no market mapping"


# ------------------------------------------------------------------ Under / BTTS-No -> Asian handicap pivot (owner 2026-11-29)
#: the side's expected goal difference plus its handicap must clear zero by this much. Owner 2026-11-30: lowered from
#: 0.35 to PIVOT_MIN_GD, so the D3 "clear side" threshold and the line test agree - a side backed by 0.25-0.35 goals
#: now reaches its 0 line (handicap 0 / Draw No Bet) instead of being declined at the line after passing the side test.
AH_CUSHION = 0.25
AH_LINES = tuple(x / 2 for x in range(-6, 7))      # -3 ... +3 in half goals, whole lines included (owner 2026-11-29)
#: D3 (owner 2026-11-30): pivot only when the expected goal difference backs the pivoted side by at least this much;
#: below it the Under / BTTS-No is kept (29 Nov: |gd| < 0.25 pivots went 10 W / 13 L, a clear side 5 W / 2 L)
PIVOT_MIN_GD = 0.25
#: combined side score (owner 2026-11-30): below PIVOT_MIN_GD the side is chosen by the combined data, not the goal
#: difference alone. Each factor votes HOME or AWAY with a capped weight (missing data = no vote). The net score must
#: reach SIDE_MARGIN (two full-weight factors net, e.g. better defence + better form, with nothing against them).
SIDE_MARGIN = 2.0
#: the score is turned into goals for the line test at SIDE_GD_PER_POINT per net point, capped at SIDE_GD_CAP. Not a
#: fitted value: it is set so the combined path can reach at most the 0 line (edge < 0.25 + 0.30 < 0.75, the -0.5
#: line's need), i.e. Draw No Bet / handicap 0 on a strong score and the +0.5 line (win or draw) on a weaker one.
SIDE_GD_PER_POINT, SIDE_GD_CAP = 0.10, 0.30
#: per-factor thresholds: a gap smaller than these is no vote
SIDE_DEF_GAP, SIDE_ATT_GAP, SIDE_CS_GAP, SIDE_PPG_GAP, SIDE_H2H_GAP = 0.30, 0.30, 0.15, 0.50, 0.30
SIDE_RECENT_N, SIDE_STARTERS_GAP = 4, 2


def _per_game(x, n):
    x, n = _f(x), _f(n)
    return x / n if x is not None and n else None


def _vote(out, name, gap_home, need, weight, text):
    """Append one factor's vote: gap_home > 0 favours HOME. A gap under `need` (or missing) is no vote."""
    if gap_home is None or abs(gap_home) < need - 1e-9:
        return
    out.append({"factor": name, "side": "HOME" if gap_home > 0 else "AWAY", "w": float(weight), "text": text})


def side_score(c, ctx, event=None):
    """{"net", "side", "factors": [{"factor", "side", "w", "text"}]} - which side the COMBINED data backs.

    net > 0 = HOME. Every factor reads only data that exists (missing = no vote) and votes with a capped weight:
      defence 1.0      goals conceded per game, venue split (home at home v away away; >= 3 games), else the season
      attack 0.75      goals scored per game, same source
      recent def. 0.5  goals conceded in the recent match rows (>= 4 a side)
      clean sheets 0.5 possessionValue clean sheets per game (>= 5 games)
      form 1.0         last-5 points (W 3, D 1), gap >= FORM_POINTS_MIN
      momentum 0.5     table places gained over the last 5 rounds, gap >= FORM_TREND_MIN
      table 0.75       points per game in the league table (>= 5 games)
      rotation 0.5     one side at rotation risk (congested schedule), the other not
      availability .75 usual starters missing (gap >= 2) or the top scorer listed out on one side only
      Elo 1.0          football-data Elo goal difference (c["gd_elo"]), >= 0.25 goals
      head to head .5  >= 4 meetings, win-share gap >= 0.30
      goal models      the models' expected goal difference, weight |gd| / PIVOT_MIN_GD (capped at 1, from 0.05)
    Referee and weather move the total, not a side, so they do not vote (they stay in the expected goals)."""
    blk = c.get("blk") or {}
    e = (ctx or {}).get("e") or {}
    ev = event or e
    home, away = ev.get("home", "Home"), ev.get("away", "Away")
    hb, ab = blk.get("home") or {}, blk.get("away") or {}
    f = []
    # defence / attack: venue split when both have >= 3 games there, else the season table
    hv, av_ = _f(hb.get("venue_played")) or 0, _f(ab.get("venue_played")) or 0
    if hv >= 3 and av_ >= 3:
        hga, aga = _per_game(hb.get("venue_ga"), hv), _per_game(ab.get("venue_ga"), av_)
        hgf, agf = _per_game(hb.get("venue_gf"), hv), _per_game(ab.get("venue_gf"), av_)
        where = f"{home} at home, {away} away"
    else:
        hga, aga = _per_game(hb.get("ga"), hb.get("played")), _per_game(ab.get("ga"), ab.get("played"))
        hgf, agf = _per_game(hb.get("gf"), hb.get("played")), _per_game(ab.get("gf"), ab.get("played"))
        where = "season"
    if hga is not None and aga is not None:
        better = home if hga < aga else away
        _vote(f, "defence", aga - hga, SIDE_DEF_GAP, 1.0,
              f"{better} better defence ({min(hga, aga):.1f} v {max(hga, aga):.1f} conceded per game, {where})")
    if hgf is not None and agf is not None:
        better = home if hgf > agf else away
        _vote(f, "attack", hgf - agf, SIDE_ATT_GAP, 0.75,
              f"{better} stronger attack ({max(hgf, agf):.1f} v {min(hgf, agf):.1f} scored per game, {where})")
    rh, ra = (ctx or {}).get("rows_home") or [], (ctx or {}).get("rows_away") or []
    if len(rh) >= SIDE_RECENT_N and len(ra) >= SIDE_RECENT_N:
        hc, ac = sum(r[1] for r in rh) / len(rh), sum(r[0] for r in ra) / len(ra)   # rows_away is flipped
        better = home if hc < ac else away
        _vote(f, "recent defence", ac - hc, SIDE_DEF_GAP, 0.5,
              f"{better} conceding less lately ({min(hc, ac):.1f} v {max(hc, ac):.1f} per game in the recent matches)")
    hcs, acs = None, None
    if (_f(hb.get("pv_matches")) or 0) >= 5 and (_f(ab.get("pv_matches")) or 0) >= 5:
        hcs, acs = _per_game(hb.get("clean_sheets"), hb.get("pv_matches")), _per_game(ab.get("clean_sheets"), ab.get("pv_matches"))
    if hcs is not None and acs is not None:
        better = home if hcs > acs else away
        _vote(f, "clean sheets", hcs - acs, SIDE_CS_GAP, 0.5,
              f"{better} keep more clean sheets ({max(hcs, acs):.0%} v {min(hcs, acs):.0%} of games)")
    ph, pa = form_points(blk, "home"), form_points(blk, "away")
    if ph is not None and pa is not None:
        sd = "home" if ph > pa else "away"
        wins = str(blk[sd].get("last5") or "").upper().count("W")
        _vote(f, "form", ph - pa, FORM_POINTS_MIN, 1.0,
              f"{home if sd == 'home' else away} won {wins} of last 5 ({max(ph, pa)} v {min(ph, pa)} points; "
              f"{hb.get('last5')} v {ab.get('last5')})")
    th, ta = _f(hb.get("trend_last5")), _f(ab.get("trend_last5"))
    if th is not None and ta is not None:
        better = home if th > ta else away
        _vote(f, "momentum", th - ta, FORM_TREND_MIN, 0.5,
              f"{better} rising (table places gained over 5 rounds {max(th, ta):+g} v {min(th, ta):+g})")
    if (_f(hb.get("played")) or 0) >= 5 and (_f(ab.get("played")) or 0) >= 5:
        hp, ap = _per_game(hb.get("points"), hb.get("played")), _per_game(ab.get("points"), ab.get("played"))
        if hp is not None and ap is not None:
            better = home if hp > ap else away
            _vote(f, "table", hp - ap, SIDE_PPG_GAP, 0.75,
                  f"{better} higher in the table ({max(hp, ap):.2f} v {min(hp, ap):.2f} points per game)")
    rot = {sd: (blk.get(sd) or {}).get("rotation_risk") in (True, "high", "High") for sd in ("home", "away")}
    have_rot = all((blk.get(sd) or {}).get("rotation_risk") is not None for sd in ("home", "away"))
    if have_rot and rot["home"] != rot["away"]:
        rotating = away if rot["away"] else home
        _vote(f, "rotation", 1 if rot["away"] else -1, 1, 0.5, f"{rotating} may rotate (congested schedule)")
    if ev.get("stats") is not None or ev.get("availability") is not None:
        from tools import hfpts_availability as AV
        si = {sd: AV.side_inputs(ev, sd) for sd in ("home", "away")}
        if si["home"]["src"] and si["away"]["src"]:
            mh, ma = si["home"]["missing_usual_starters"], si["away"]["missing_usual_starters"]
            th_, ta_ = bool(si["home"]["missing_top_scorer"]), bool(si["away"]["missing_top_scorer"])
            if mh is not None and ma is not None and abs(mh - ma) >= SIDE_STARTERS_GAP:
                short = away if ma > mh else home
                _vote(f, "availability", ma - mh, SIDE_STARTERS_GAP, 0.75,
                      f"{short} missing more usual starters ({max(mh, ma)} v {min(mh, ma)})")
            elif th_ != ta_:
                _vote(f, "availability", 1 if ta_ else -1, 1, 0.75, f"{away if ta_ else home} top scorer listed out")
    if c.get("gd_elo") is not None:
        g = float(c["gd_elo"])
        _vote(f, "Elo", g, PIVOT_MIN_GD, 1.0, f"{home if g > 0 else away} rated higher by Elo (goal difference {g:+.2f})")
    hw, aw, n = c.get("h2h_home_w"), c.get("h2h_away_w"), len((ctx or {}).get("h2h") or [])
    if hw is not None and aw is not None and n >= H2H_MIN_N:
        better = home if hw > aw else away
        _vote(f, "head to head", hw - aw, SIDE_H2H_GAP, 0.5,
              f"{better} won more meetings ({max(hw, aw):.0%} v {min(hw, aw):.0%} of {n})")
    g = c.get("gd_model") if c.get("gd_model") is not None else c.get("gd")
    if g is not None and abs(g) >= 0.05:
        _vote(f, "goal models", g, 0.05, min(1.0, abs(g) / PIVOT_MIN_GD),
              f"goal models lean {home if g > 0 else away} (expected goal difference {g:+.2f})")
    net = sum(x["w"] if x["side"] == "HOME" else -x["w"] for x in f)
    side = "HOME" if net > 0 else ("AWAY" if net < 0 else None)
    return {"net": net, "side": side, "factors": f}


def side_text(ss, home, away, side=None):
    """'Home backed: better defence (...), away rotating, ...' - the factors for `side`, then any against it."""
    side = side or ss.get("side")
    if not side:
        return "no side backed by the combined data"
    team = home if side == "HOME" else away
    pro = [x["text"] for x in sorted(ss["factors"], key=lambda x: -x["w"]) if x["side"] == side]
    con = [x["text"] for x in ss["factors"] if x["side"] != side]
    s = f"{team} backed (combined score {abs(ss['net']):.2f}): " + ("; ".join(pro) if pro else "no factor")
    return s + (f". Against: {'; '.join(con)}" if con else "")


def pivot_enabled():
    """ORACLE_AH_PIVOT=on|off (default on, owner 2026-11-29). off = keep the Under / BTTS-No selection as it is."""
    import os
    return str(os.environ.get("ORACLE_AH_PIVOT", "on")).strip().lower() not in ("off", "0", "false", "no")


def is_pivot_selection(story_name, selection):
    """True for a 'Both teams to score - No' selection or any Under-family selection (totals, team totals, halves).

    'Both Halves Under 1.5 - No' is the opposite claim (a half with 2+ goals), so it is not pivoted."""
    if str(story_name or "") == "BH_UNDER_NO":
        return False
    low = str(selection or "").lower().replace("over/under", "")    # a market name ('Bookings - Over/Under Over 4.5')
    if "both halves under" in low:
        return False
    return bool(re.search(r"\bunder\b", low)) or str(story_name or "") in ("BTTS_NO", "LEAN_BTTS_NO") or bool(
        re.search(r"(btts|gg/ng|both teams to score)\W*(-|:)?\s*no\b", low))


def _ah_rows_of(rows, team):
    """[(line, row)] of the Asian handicap rows that name `team`, e.g. 'Foo -1.5' / 'Foo +1', plus the team's Draw No
    Bet as the 0 line (owner 2026-11-29: DNB is a valid pivot). SportyBet's Asian handicap market seldom prices the
    0 line and lists the favourite's half line only as the other side's +0.5 (30 Nov: 8 of 16 kept Unders had a
    priced DNB on the backed side and no AH row it could clear), so without the DNB row the pivot declined wrongly."""
    out = []
    for r in _rows_of(rows, "asian handicap"):
        sel = str(r.get("selection") or "").strip()
        if not sel.startswith(team + " "):
            continue
        m = re.search(r"([+-]\d+(?:\.\d+)?)\s*$", sel)
        if m and float(m.group(1)) in AH_LINES:
            out.append((float(m.group(1)), r))
    if not any(x == 0 for x, _ in out):
        dnb = _sel_rows(rows, "dnb", lambda s: s.strip().lower() == f"{team} draw no bet".lower())
        if dnb:
            out.append((0.0, dnb[0]))
    return out


def pivot_ah(c, rows, ctx, ss=None, event=None):
    """(row, reason, side) - the Asian handicap of the side the combined data backs, or (None, reason, side).

    Clear side (|gd| >= PIVOT_MIN_GD): the side with the higher expected goal difference, unless the combined side
    score (side_score, without the goal-model vote) clearly backs the other side (net >= SIDE_MARGIN): a data
    conflict, resolved (owner 2026-11-30) in favour of the combined data - the pivot goes to the side the other factors back. No clear side (owner 2026-11-30): the combined side score chooses the side when its
    net reaches SIDE_MARGIN, and the line is tested on the side's goal difference plus SIDE_GD_PER_POINT x net (capped
    at SIDE_GD_CAP). Either way the line is the hardest one the side still clears by AH_CUSHION: a clear favourite
    takes a negative line, a narrow edge a positive one. `ss` is side_score(c, ctx, event) (computed when None)."""
    e = (ctx or {}).get("e") or {}
    home, away = e.get("home", "Home"), e.get("away", "Away")
    gd = c.get("gd")
    if gd is None:
        return None, "no expected goal difference", None
    ss = ss if ss is not None else side_score(c, ctx, event)
    other = sum((x["w"] if x["side"] == "HOME" else -x["w"]) for x in ss["factors"] if x["factor"] != "goal models")
    if abs(gd) >= PIVOT_MIN_GD:
        sd, team, edge = ("HOME", home, gd) if gd > 0 else ("AWAY", away, -gd)
        if (other if sd == "HOME" else -other) <= -SIDE_MARGIN:
            # data conflict (owner 2026-11-30, option B): the goal models back one side but every other factor backs the
            # other. The combined data decides: the pivot goes to the side the other factors back, tested on its goal
            # difference (negative here) plus SIDE_GD_PER_POINT x the other factors' net, capped. Only a protective
            # positive line can clear; with none priced the Under / BTTS-No is kept with the reason.
            sd = "AWAY" if sd == "HOME" else "HOME"
            team = home if sd == "HOME" else away
            adj = min(SIDE_GD_CAP, SIDE_GD_PER_POINT * abs(other))
            eff = -edge + adj
            basis = (f"the goal models back {away if sd == 'HOME' else home} by {edge:.2f} but the other data backs {team}: "
                     f"expected goal difference {-edge:+.2f} for {team} plus {adj:.2f} from the other factors = {eff:+.2f}")
        else:
            eff, basis = edge, f"expected goals {c['mu_home']:.2f} v {c['mu_away']:.2f} (difference {edge:+.2f})"
    else:
        sd = ss.get("side")
        if sd is None or abs(ss["net"]) < SIDE_MARGIN - 1e-9:
            return None, (f"no clear side (expected goal difference {gd:+.2f}, pivot needs {PIVOT_MIN_GD:g}; combined "
                          f"score {ss['net']:+.2f}, needs {SIDE_MARGIN:g}: {side_text(ss, home, away)})"), sd
        team = home if sd == "HOME" else away
        edge = gd if sd == "HOME" else -gd
        adj = min(SIDE_GD_CAP, SIDE_GD_PER_POINT * abs(ss["net"]))
        eff, basis = edge + adj, (f"expected goal difference {edge:+.2f} for {team} plus {adj:.2f} from the combined "
                                  f"score = {edge + adj:+.2f}")
    cands = [(x, r) for x, r in _ah_rows_of(rows, team) if "derived" not in str(r.get("selection") or "").lower()]
    ok = [(x, r) for x, r in cands if eff + x >= AH_CUSHION - 1e-9]
    if not ok:
        return None, (f"no priced handicap line fits {team}'s {eff:+.2f} ({basis}); {side_text(ss, home, away, sd)}"), sd
    x, r = min(ok, key=lambda t: t[0])             # the most negative line still cleared with the cushion
    return r, (f"{team} are the side the data backs: {basis}; handicap {x:+g} still clears by {eff + x:.2f}. "
               f"{side_text(ss, home, away, sd)}"), sd


def apply_pivot(event, seen, c, ctx, legs):
    """Replace every Under / BTTS-No leg in `seen` (one leg per engine family) by the handicap pivot, in place.

    A leg whose pivot cannot be priced keeps its original market (a fixture is never left empty for an unpriced pivot).
    The pivot inherits the original story's strength, so the conviction ranking is unchanged. Returns the changes."""
    done = []
    ss = None
    e = (ctx or {}).get("e") or {}
    home, away = e.get("home", event.get("home", "Home")), e.get("away", event.get("away", "Away"))
    for fam in list(seen):
        leg = seen[fam]
        if not is_pivot_selection(leg.get("story_name"), leg.get("selection")):
            continue
        ss = ss if ss is not None else side_score(c, ctx, event)
        row, why, sd = pivot_ah(c, legs, ctx, ss=ss, event=event)
        side_kd = {"Side backed": side_text(ss, home, away, sd) if sd else side_text(ss, home, away)}
        if row is None:
            leg["pivot_note"] = f"Under / BTTS-No kept: {why}"
            leg["key_data"] = dict(leg.get("key_data") or {}, **side_kd)
            continue
        story = f"{sd}_AH"
        target = ENGINE_STORY[story]
        new = dict(row, story=target, story_name=story, story_strength=float(leg["story_strength"]),
                   chosen_by=f"story-market: {story} - pivot from {leg.get('selection')} - {why}",
                   evidence_lines=list(leg.get("evidence_lines") or [])[:6] + [why],
                   story_label=STORY_LABEL.get(story, story), pivot_from=leg.get("selection"), lean=leg.get("lean"),
                   rationale=explain(event, ctx, c, story, row, [why] + list(leg.get("evidence_lines") or [])),
                   key_data=dict(leg.get("key_data") or {}, **side_kd), caveats=leg.get("caveats"),
                   side_factors=[dict(x) for x in ss["factors"]], side_net=round(ss["net"], 3))
        del seen[fam]
        if target not in seen or float(seen[target]["story_strength"]) < float(new["story_strength"]):
            seen[target] = new          # the fixture's own result/handicap story stays only when it is the stronger one
        done.append((fam, leg.get("selection"), row.get("selection")))
    return done


# ------------------------------------------------------------------ engine wiring (owner 2026-11-29)
#: the engine's own story family of each story the combined data can tell (SLIP builders and the nightly gate use these)
ENGINE_STORY = {
    "GOALS_HIGH": "GOALS", "GOALS_LOW": "GOALS", "BTTS_YES": "BTTS", "BTTS_NO": "BTTS",
    "HALVES_HIGH": "HALVES", "HALVES_LOW": "HALVES", "CORNERS_HIGH": "CORNERS", "CARDS_HIGH": "CARDS",
    "HOME_DOMINANT": "RESULT_HANDICAP", "AWAY_DOMINANT": "RESULT_HANDICAP",
    "HOME_TO_NIL": "RESULT_HANDICAP", "AWAY_TO_NIL": "RESULT_HANDICAP",
    # owner 2026-11-29: the markets his own pick lists use
    "HOME_WEH": "RESULT_HANDICAP", "AWAY_WEH": "RESULT_HANDICAP", "HOME_DNB": "RESULT_HANDICAP",
    "AWAY_DNB": "RESULT_HANDICAP", "NO_DRAW": "RESULT_HANDICAP", "HOME_COVER": "RESULT_HANDICAP",
    "AWAY_COVER": "RESULT_HANDICAP", "HOME_OR_OVER": "GOALS", "AWAY_OR_OVER": "GOALS",
    "BH_UNDER_NO": "HALVES", "EXCLUDED_1H_1": "HALVES", "EXCLUDED_1H_2": "HALVES",
    "HOME_TEAM_OVER": "TEAM_GOALS", "AWAY_TEAM_OVER": "TEAM_GOALS",
    "HOME_TEAM_UNDER": "TEAM_GOALS", "AWAY_TEAM_UNDER": "TEAM_GOALS",
    # owner 2026-11-29: no fixture with a priced pool is left without a selection - the model's own lean
    "LEAN_GOALS": "GOALS", "LEAN_BTTS": "BTTS", "LEAN_RESULT": "RESULT_HANDICAP",
    # owner 2026-11-29: an Under / BTTS-No selection pivots to the Asian handicap of the side the data backs
    "HOME_AH": "RESULT_HANDICAP", "AWAY_AH": "RESULT_HANDICAP",
}


def enabled():
    """ORACLE_STORY_MARKET=on|off (default on, owner 2026-11-29). off = the old line picker (stats-v1 `chosen`)."""
    import os
    return str(os.environ.get("ORACLE_STORY_MARKET", "on")).strip().lower() not in ("off", "0", "false", "no")


def apply_to_analysis(event, an, build_ctx, usable, live=None, top_min_odds=None):
    """Replace the fixture's analysed `chosen` leg by the market its combined data selects.

    `an` is STY.analyse_fixture's result; `build_ctx(event)` is the reference context builder; `usable(leg)` is the
    data-integrity test (priced, modelled, in the price band). Every story the data tells and the engine can market is
    matched to ONE leg (the market that reflects it); `an["story_legs"]` carries them all (the per-story slips draw
    from them), `an["chosen"]` is the strongest story that is `live`. The old pick stays in `an["chosen_old"]`.
    A fixture whose data tells no marketable story keeps no chosen leg: it is NO BET with the reason, never padded.
    """
    legs = [l for l in (an.get("legs") or []) if usable(l)]
    an["chosen_old"] = an.get("chosen")
    an["story_legs"] = []
    if not legs:
        # the old line picker's "no in-band line" says nothing about the data: there was simply nothing priced to read
        if not an.get("no_bet_reason") or str(an["no_bet_reason"]).startswith(("no in-band", "gate:")):
            an["no_bet_reason"] = "no priced markets reached the engine for this fixture (the scrape returned no odds)"
        return an                               # "insufficient stats ..." and the like are already the true reason
    ctx = build_ctx(event)
    if an.get("elo"):                            # football-data Elo (tools/hfpts_stats_story.elo_of) counts in central()
        ctx = dict(ctx, elo=an["elo"])
    c = central(ctx, event)
    if c.get("mu_total") is None:
        # priced markets exist but no goals model or venue split could be built: say so, do not call it "no story"
        an["chosen"], an["best_leg"] = None, None
        an["no_bet_reason"] = "insufficient stats: no expected-goals estimate (no goals model or venue split in the combined data)"
        return an
    an["story_legs"], top, an["best_leg"], why_none = _select(event, ctx, c, legs, live, top_min_odds)
    an["chosen"] = top
    if (c.get("bh") or {}).get("missing"):       # audit 2026-12-01: why Both Halves was not selectable here
        an["halves_note"] = c["bh"]["missing"]
    if top is None:
        an["no_bet_reason"] = ("story: the combined data tells no marketable story on this fixture"
                               + (f" ({'; '.join(why_none[:2])})" if why_none else ""))
    # D1 shadow (owner 2026-11-30): the price blend is evaluated every run against the live pick, never shown unless
    # promoted (d1_monitor.blend_enabled). Logged pair: the unblended pick and the blended pick, either one live.
    if c.get("price"):
        from tools import d1_monitor
        if c.get("price_blend"):            # promoted: the blend is live, the unblended pick is the counterfactual
            blended, unblended = top, _select(event, ctx, central(ctx, event, price_blend=False), legs, live, top_min_odds)[1]
        else:
            unblended = top
            blended = _select(event, ctx, central(ctx, event, price_blend=True), legs, live, top_min_odds)[1]
        an["chosen_unblended"], an["chosen_blended"] = unblended, blended
        d1_monitor.log_pick(event, unblended, blended, blend_live=bool(c.get("price_blend")))
    # D6 shadow (owner 2026-11-30): log the cards / congestion / injuries would-be effect next to the live pick; a
    # factor changes the pick only when its ORACLE_D6_* switch is on (default off). Fail-open: never blocks the board.
    try:
        from tools import d6_monitor
        d6_monitor.on_fixture(event, an, c, legs)
    except Exception as err:  # noqa: BLE001
        import sys
        print(f"[d6-monitor] warn: {event.get('eventId')}: {type(err).__name__}: {str(err)[:120]}", file=sys.stderr)
    return an


def _select(event, ctx, c, legs, live, top_min_odds):
    """(story_legs, chosen, best_leg, why_none) for one central estimate: every told story matched to its market (the
    model's lean when none can be priced), then the Under / BTTS-No pivot."""
    seen = {}
    why_none = []
    for story, strength, evid in stories_of(ctx, c):
        row, why = match_market(story, c, legs, ctx)
        if row is None:
            why_none.append(f"{story}: {why}")
            continue
        fam = ENGINE_STORY.get(story)
        if fam is None or fam in seen:          # the strongest story of each engine family wins its slip
            continue
        seen[fam] = dict(row, story=fam, story_name=story, story_strength=float(strength),
                         chosen_by=f"story-market: {story} - {why}", evidence_lines=list(evid)[:8],
                         story_label=STORY_LABEL.get(story, story),
                         rationale=explain(event, ctx, c, story, row, evid),
                         key_data=key_data(c, c.get("blk")), caveats=caveats_of(c, c.get("blk"), event))
        if story == "BH_UNDER_NO":                # audit 2026-12-01: the card shows the measured rate and its n
            seen[fam]["key_data"]["Two-goal halves rate"] = halves_line(c.get("bh"))
    if (c.get("bh") or {}).get("missing"):        # the fixture's reason names the missing half-time data
        why_none.append(c["bh"]["missing"])
    if not seen:                                  # no told story could be priced: fall back to the model's own lean
        for story, strength, evid in lean_stories(c, ctx):
            row, why = match_lean(story, c, legs, ctx)
            fam = ENGINE_STORY.get(story)
            if row is None or fam in seen:
                continue
            seen[fam] = dict(row, story=fam, story_name=story, story_strength=float(strength), lean=True,
                             chosen_by=f"story-market: {story} - {why}", evidence_lines=list(evid)[:8],
                             story_label=STORY_LABEL.get(story, story),
                             rationale=explain(event, ctx, c, story, row, evid),
                             key_data=key_data(c, c.get("blk")), caveats=caveats_of(c, c.get("blk"), event))
    if seen and pivot_enabled():                  # owner 2026-11-29: Under / BTTS-No -> handicap of the side the data backs
        apply_pivot(event, seen, c, ctx, legs)
    for leg in seen.values():                     # D5: an Over far above the price's total is never Strong
        if over_capped(c, leg):
            leg["over_capped"] = True
    if value_gate_shadow_on():                    # SHADOW: annotates only; no pick, rank, slip or label reads it
        for leg in seen.values():
            vg = value_gate(leg)
            leg["value_gate"] = vg
            leg["wouldDropReason"] = vg["reason"] if vg["would_block"] else None
    story_legs = sorted(seen.values(), key=lambda r: -r["story_strength"])
    top = next((r for r in story_legs if live is None or r["story"] in live), None)
    # the Top 40 only (owner 2026-11-29): the best story whose price is at least `top_min_odds` (1.19), so a near-certain
    # 1.03 price cannot take a top slot; the other slips keep `chosen`
    best = next((r for r in story_legs if (live is None or r["story"] in live)
                 and (top_min_odds is None or (_f(r.get("odds")) or 0) >= float(top_min_odds))), None)
    return story_legs, top, best, why_none


#: D5 (owner 2026-11-30): an Over goals selection whose expected total sits more than OVER_CAP_GAP above the
#: price-implied total is at most Medium (OVER_CAP_STRENGTH, just under strength_band's Strong cut), in both D1 states.
#: With the D1 blend on the gap is already halved, so the cap only fires on a raw gap above 1 goal.
OVER_CAP_GAP = 0.50
OVER_CAP_STRENGTH = 0.7499


def over_capped(c, leg):
    """True for a goals-family Over selection when c's expected total exceeds the price-implied total by OVER_CAP_GAP."""
    price, mu_t = c.get("price"), c.get("mu_total")
    if not price or mu_t is None or ENGINE_STORY.get(leg.get("story_name")) != "GOALS":
        return False
    return _side_line(leg.get("selection"))[0] == "over" and mu_t - price["total"] > OVER_CAP_GAP


# ------------------------------------------------------------------ shadow value gate (audit 2026-12-01)
#: A leg "would be blocked" when the model's chance beats the de-vigged price by less than this many percentage points:
#: edge_pp = (p_model - p_fair) x 100, p_model = the leg's p_stats, p_fair = its single existing de-vig (hfpts_stats_story
#: p_fair_of). 2 points is the audit's own "edge >= 2 points" bar (7 of 40 shipped 30 Nov top picks cleared it).
#: SHADOW ONLY: the result is written to leg["value_gate"] / leg["wouldDropReason"] (the learning ledger's field) and
#: counted on the board; nothing selects, ranks, books or labels on it.
VALUE_GATE_MIN_EDGE_PP = 2.0


def value_gate_shadow_on():
    """ORACLE_VALUE_GATE_SHADOW=on|off (default on). off = no annotation at all (the identical-output test's switch)."""
    import os
    return str(os.environ.get("ORACLE_VALUE_GATE_SHADOW", "on")).strip().lower() not in ("off", "0", "false", "no")


def value_gate(leg):
    """{"edge_pp", "ev", "would_block", "reason"} for one selected leg; ev = p_model x odds - 1. A leg without a model
    chance, a fair price or usable odds has no measured edge, so a value gate could not pass it: would_block True."""
    pm, pf, odds = _f(leg.get("p_stats")), _f(leg.get("p_fair")), _f(leg.get("odds"))
    ev = round(pm * odds - 1, 4) if pm is not None and odds is not None and odds > 1 else None
    if pm is None or pf is None or ev is None:
        miss = ", ".join(n for n, v in (("model chance", pm), ("fair price", pf), ("odds", ev)) if v is None)
        return {"edge_pp": None, "ev": ev, "would_block": True,
                "reason": f"value_gate_shadow: no measured edge (missing {miss})"}
    edge = round((pm - pf) * 100, 2)
    block = edge < VALUE_GATE_MIN_EDGE_PP
    return {"edge_pp": edge, "ev": ev, "would_block": block,
            "reason": (f"value_gate_shadow: edge {edge:+.1f} pts < {VALUE_GATE_MIN_EDGE_PP:g} pts "
                       f"(model {pm:.1%} v fair {pf:.1%}, EV {ev:+.1%})") if block else None}


def add_value_gate_count(board, analyses):
    """Board counts gain 'would_block_under_value_gate': 'N of M' over the board's selected legs (each fixture's
    chosen leg with a rationale, the same set hfpts_story_board counts as selected). Returns the board."""
    legs = [a["chosen"] for a in (analyses or {}).values()
            if (a or {}).get("chosen") and a["chosen"].get("rationale") and a["chosen"].get("value_gate")]
    n = sum(1 for l in legs if l["value_gate"].get("would_block"))
    board.setdefault("counts", {})["would_block_under_value_gate"] = f"{n} of {len(legs)}"
    return board


def normalise_strengths(legs, min_n=5):
    """Rank-normalise story strengths so different stories can share one board.

    Raw strengths sit on different scales (goals in 0.6-goal spans, corners in 1.5-corner spans, BTTS in 15-pt
    spans), so ranking them directly lets one story take the whole Stats Best. Each leg's `story_strength` becomes its
    percentile among the slate's legs of the same story_name (0..1, stronger = higher); the raw value is kept in
    `story_strength_raw`. A story with fewer than `min_n` legs keeps a mid-scale 0.5 (too few peers to rank against)."""
    groups = {}
    for l in legs:
        groups.setdefault(l.get("story_name"), []).append(l)
    for lst in groups.values():
        vals = sorted(float(l["story_strength"]) for l in lst)
        for l in lst:
            raw = float(l["story_strength"])
            l["story_strength_raw"] = raw
            scale = LEAN_SCALE if l.get("lean") else 1.0
            if len(lst) >= min_n:
                below = sum(1 for v in vals if v < raw) + 0.5 * sum(1 for v in vals if v == raw)
                l["story_strength"] = round(scale * below / len(vals), 4)
            else:
                l["story_strength"] = round(scale * 0.5, 4)
            if l.get("over_capped"):                  # D5: at most Medium
                l["story_strength"] = min(l["story_strength"], OVER_CAP_STRENGTH)
    return legs


def verdict(listed, chosen):
    """(verdict, reason) for a listed market against the market that matches the story.

    KEEP when they are the same market, MODIFY when the story selects a different one,
    REMOVE when the story selects nothing (the data does not support the listed bet and
    offers no honest alternative).
    """
    if chosen is None:
        return "REMOVE", "the combined data supports no market on this fixture"
    if str(listed.get("key")) == str(chosen.get("key")):
        return "KEEP", "listed market is the one the data selects"
    return "MODIFY", (f"data selects {chosen.get('selection')} @{float(chosen.get('odds') or 0):.2f} "
                      f"instead of {listed.get('selection')} @{float(listed.get('odds') or 0):.2f}")


# ------------------------------------------------------------------ plain-English rationale + HTML 2 board data (owner 2026-11-29)
STORY_LABEL = {
    "GOALS_HIGH": "High-scoring game", "GOALS_LOW": "Low-scoring game", "BTTS_YES": "Both teams to score",
    "BTTS_NO": "One side may not score", "HALVES_HIGH": "Early goals", "HALVES_LOW": "Quiet half",
    "CORNERS_HIGH": "Corner-heavy game", "CARDS_HIGH": "Card-heavy game", "HOME_DOMINANT": "Home side dominant", "AWAY_DOMINANT": "Away side dominant",
    "HOME_TO_NIL": "Home win without conceding", "AWAY_TO_NIL": "Away win without conceding",
    "HOME_WEH": "Home side to win a half", "AWAY_WEH": "Away side to win a half",
    "HOME_DNB": "Home favourite, draw covered", "AWAY_DNB": "Away favourite, draw covered",
    "NO_DRAW": "Decisive result likely", "HOME_COVER": "Home side stays close", "AWAY_COVER": "Away side stays close",
    "HOME_OR_OVER": "Home side or goals", "AWAY_OR_OVER": "Away side or goals", "BH_UNDER_NO": "A half with 2+ goals",
    "EXCLUDED_1H_1": "First-half goal count not 1", "EXCLUDED_1H_2": "First-half goal count not 2",
    "HOME_TEAM_OVER": "Home side to beat its goal line", "AWAY_TEAM_OVER": "Away side to beat its goal line",
    "HOME_TEAM_UNDER": "Home side held low", "AWAY_TEAM_UNDER": "Away side held low",
    "HOME_AH": "Handicap on the home side the data backs", "AWAY_AH": "Handicap on the away side the data backs",
    "LEAN_GOALS": "Model lean: goals", "LEAN_BTTS": "Model lean: both teams to score", "LEAN_RESULT": "Model lean: result",
}
FAMILY_LABEL = {"GOALS": "Goals", "BTTS": "Both teams to score", "HALVES": "Halves", "CORNERS": "Corners",
                "RESULT_HANDICAP": "Result and handicap", "TEAM_GOALS": "Team goals", "CARDS": "Cards"}
FAMILY_ORDER = ("GOALS", "BTTS", "HALVES", "CORNERS", "CARDS", "RESULT_HANDICAP", "TEAM_GOALS")


def _ord(n):
    n = int(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _fmt(v, nd=1):
    v = _f(v)
    return None if v is None else (f"{v:.{nd}f}".rstrip("0").rstrip(".") if nd else f"{v:.0f}")


def team_line(blk, sd, name):
    """One plain sentence about a side from the acquired blocks; only facts that exist are stated."""
    b = (blk or {}).get(sd) or {}
    bits = []
    if b.get("pos") is not None:
        rec = f"{_ord(b['pos'])} in the table"
        if b.get("gf") is not None and b.get("ga") is not None and b.get("played"):
            rec += f" ({b['gf']} scored, {b['ga']} conceded in {b['played']})"
        bits.append(rec)
    if b.get("last5"):
        bits.append(f"last five {b['last5']}")
    if b.get("venue_gf") is not None and b.get("venue_ga") is not None and b.get("venue_played"):
        vp = _f(b["venue_played"]) or 0
        if vp:
            bits.append(f"{'at home' if sd == 'home' else 'away'} {_fmt(_f(b['venue_gf']) / vp, 2)} scored and "
                        f"{_fmt(_f(b['venue_ga']) / vp, 2)} conceded per game")
    if b.get("clean_sheets") is not None and b.get("pv_matches"):
        bits.append(f"{b['clean_sheets']} clean sheet{'' if b['clean_sheets'] == 1 else 's'} in the last {b['pv_matches']} tracked games")
    return f"{name}: " + ", ".join(bits) + "." if bits else ""


def key_data(c, blk):
    """The numbers behind a pick, for the board's data table."""
    out = {"Expected goals": None, "Win / draw / lose": None, "First-half share": None, "Recent games over 2.5": None,
           "Both scored (recent)": None, "Corners per game": None, "Head to head goals": None}
    if c.get("mu_total") is not None:
        out["Expected goals"] = f"{_fmt(c['mu_home'], 2)} + {_fmt(c['mu_away'], 2)} = {_fmt(c['mu_total'], 2)}"
    if c.get("p_home") is not None:
        out["Win / draw / lose"] = f"{c['p_home']:.0%} / {c['p_draw']:.0%} / {c['p_away']:.0%}"
    if c.get("s1") is not None:
        out["First-half share"] = f"{c['s1']:.0%}"
    if c.get("row_over25") is not None:
        out["Recent games over 2.5"] = f"{c['row_over25']:.0%}"
    if c.get("btts_rows") is not None:
        out["Both scored (recent)"] = f"{c['btts_rows']:.0%}"
    if c.get("corners_mu") is not None:
        out["Corners per game"] = f"{_fmt(c['corners_mu'], 1)} (weaker side {_fmt(c.get('corners_min'), 1)})"
    if c.get("h2h_total") is not None:
        out["Head to head goals"] = f"{_fmt(c['h2h_total'], 2)} per game ({h2h_count_text(c.get('h2h_n'))})"
    # wire-scraped-data (owner 2026-11-29): which other scraped blocks were read, in plain English
    if c.get("cards_mu") is not None:
        out["Bookings per game"] = f"{_fmt(c['cards_mu'], 1)} expected" + (
            f" (league {_fmt(c['cards_league'], 1)})" if c.get("cards_league") else "")
    ref = (blk or {}).get("referee") or {}
    if ref.get("name"):
        out["Referee"] = ref["name"] + (
            f" (cards x{float(ref['factor']):.2f} v league)" if ref.get("ref_src") == "empirical"
            else f" (averages {_fmt(ref['avg_yellow'], 1)} yellow cards a match, from a web lookup)" if ref.get("avg_yellow")
            else " (no card record on file)")
    w = (blk or {}).get("weather") or {}
    if any(w.get(k) is not None for k in ("precip_mm", "wind_kmh", "temp_c")):
        out["Weather"] = ", ".join(t for t in (
            f"rain {_fmt(w.get('precip_mm'), 1)} mm" if w.get("precip_mm") is not None else "",
            f"wind {_fmt(w.get('wind_kmh'), 0)} km/h" if w.get("wind_kmh") is not None else "",
            f"{_fmt(w.get('temp_c'), 0)} C" if w.get("temp_c") is not None else "") if t)
    if c.get("adjustments"):
        out["Adjusted for"] = "; ".join(c["adjustments"])

    if c.get("elo"):
        out["Elo ratings (football-data)"] = elo_line(c)
    return {k: v for k, v in out.items() if v}


def elo_line(c):
    """'home 1612 v away 1488, implied win 52% / draw 25% / loss 23% (weight 21%; goal difference +0.62 from Elo)'."""
    e = c["elo"]
    eh, ea = _f(e.get("elo_home")), _f(e.get("elo_away"))
    rat = f"home {eh:.0f} v away {ea:.0f}, " if eh is not None and ea is not None else ""
    return (f"{rat}implied win {e['p_home']:.0%} / draw {e['p_draw']:.0%} / loss {e['p_away']:.0%} "
            f"(weight {float(e['w']):.0%}; goal difference {c['gd_elo']:+.2f} from Elo, {c['gd_model']:+.2f} from the goal models)")


def caveats_of(c, blk, event):
    """Things that could undo the pick, from the injuries, congestion, conditions and data-depth blocks."""
    out = []
    inj = (blk or {}).get("injuries") or {}
    for sd, nm in (("home", event.get("home")), ("away", event.get("away"))):
        n = ((inj.get(sd) or {}).get("count")) if isinstance(inj.get(sd), dict) else None
        if n:
            out.append(f"{n} {nm} player(s) listed out")
        b = (blk or {}).get(sd) or {}
        if b.get("rotation_risk") in (True, "high", "High"):
            out.append(f"{nm} may rotate (congested schedule)")
        if b.get("rest_days") is not None and _f(b["rest_days"]) is not None and _f(b["rest_days"]) <= 3:
            out.append(f"{nm} on {int(_f(b['rest_days']))} days' rest")
    cond = (blk or {}).get("conditions") or {}
    if cond.get("altitude_m"):
        out.append(f"altitude {cond['altitude_m']} m")
    if cond.get("travel_km") and _f(cond["travel_km"]) and _f(cond["travel_km"]) >= 800:
        out.append(f"long trip ({int(_f(cond['travel_km']))} km)")
    bad = _bad_weather(blk)
    if bad:
        out.append(f"bad weather forecast ({', '.join(bad)})")
    if c.get("mu_source") and c["mu_source"] != "models":
        out.append("no xG / form model: estimate rests on the league table's venue splits")
    return out


def explain(event, ctx, c, story, row, evid):
    """The plain-English rationale for one pick, in the owner's review style: the story first, then each side's facts,
    then the head-to-head, then what the price implies."""
    home, away = event.get("home", "Home"), event.get("away", "Away")
    blk = c.get("blk")
    sel = str(row.get("selection") or "").strip()
    odds = _f(row.get("odds"))
    head = f"{home} v {away}: {sel}" + (f" ({odds:.2f})" if odds else "") + f". {STORY_LABEL.get(story, story)}."
    lead = (evid[0] if evid else "")
    parts = [head]
    if lead:
        parts.append(lead + ".")
    for sd, nm in (("home", home), ("away", away)):
        t = team_line(blk, sd, nm)
        if t:
            parts.append(t)
    if c.get("h2h_total") is not None:
        n_h = c.get("h2h_n") or 0
        if n_h >= H2H_MIN_N:
            h = f"Head to head ({n_h} meetings) averages {_fmt(c['h2h_total'], 1)} goals"
            if c.get("h2h_home_w") is not None:
                h += f", {home} winning {c['h2h_home_w']:.0%} of them"
        else:   # 1-2 meetings are an anecdote, not a trend (30 Nov: one 5-6 game read "11 goals, 100% wins")
            h = (f"Head to head: {h2h_count_text(n_h)} ({_fmt(c['h2h_total'], 1)} goals a game), "
                 "too few to count as a trend")
        parts.append(h + ".")
    for a in c.get("adjustments") or []:          # injuries, weather, head-to-head pull on the expected goals
        parts.append(a + ".")
    extra =[e for e in (evid[1:4] if len(evid) > 1 else []) if e and e not in parts]
    parts += [e + "." for e in extra if not str(e).endswith(".")]
    if c.get("elo") and ENGINE_STORY.get(story) in ("RESULT_HANDICAP", "TEAM_GOALS"):
        parts.append(f"Elo ratings (football-data): {elo_line(c)}.")
    pm, pf = _f(row.get("p_stats")), _f(row.get("p_fair"))
    if pm is not None and pf is not None:
        parts.append(f"Our blended chance is {pm:.0%} against {pf:.0%} implied by the price.")
    return " ".join(p for p in parts if p)


def strength_band(pct):
    return "Strong" if pct is not None and pct >= 0.75 else ("Medium" if pct is not None and pct >= 0.40 else "Lean")
