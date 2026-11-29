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
    out["referee"] = event.get("referee") or {}
    out["weather"] = event.get("weather") or {}
    out["commentary"] = s.get("commentary") or []
    out["coverage"] = event.get("statscoverage") or {}
    out["league"] = s.get("league") or {}
    return out


def central(ctx, event=None):
    """The fixture's central estimate from the combined data, and where each number came from.

    mu_home / mu_away are the weighted mean of every available goals model (xG, form-goals,
    venue-split). When the models are missing, the league table's own home/away splits are
    used instead, because that block is always present. Every other acquired block is folded
    in as its own signal (`blk`), so the story can cite form, splits, clean sheets, corners,
    injuries, congestion and conditions rather than only the goal models.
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

    # corners: prefer the dedicated recentCorners blocks, fall back to the long-form cf/ca rows
    corners_mu = corners_min = None
    if blk:
        per_side = []
        for sd in ("home", "away"):
            cf_, ca_ = _f(blk[sd].get("corners_for")), _f(blk[sd].get("corners_against"))
            if cf_ is not None and ca_ is not None:
                per_side.append(cf_ + ca_)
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

    # first-half share: the season halves block is exact; the league p1 share is the fallback
    s1 = _f(ctx.get("s1")) or 0.45
    if blk:
        p1 = sum(_f(blk[sd].get("goals_p1")) or 0.0 for sd in ("home", "away"))
        p2 = sum(_f(blk[sd].get("goals_p2")) or 0.0 for sd in ("home", "away"))
        if p1 > 0 and p2 > 0:          # both halves must have goals, else the share is an artefact
            s1 = p1 / (p1 + p2)

    out = {
        "mu_home": mu_h, "mu_away": mu_a,
        "mu_total": (mu_h + mu_a) if mu_h is not None and mu_a is not None else None,
        "gd": (mu_h - mu_a) if mu_h is not None and mu_a is not None else None,
        "mu_source": mu_src,
        "row_over25": row_over25, "btts_rows": btts_rows,
        "league_o25": league_o25,
        "h2h_total": _mean(h2h_totals),
        "h2h_home_w": h2h_home_w, "h2h_away_w": h2h_away_w, "h2h_draw": h2h_draw,
        "h2h_home_cs": h2h_home_cs, "h2h_away_cs": h2h_away_cs,
        "corners_mu": corners_mu, "corners_min": corners_min, "s1": s1,
        "tier": ctx.get("tier"),
        "sources": [getattr(m, "name", "model") for m in models],
        "blk": blk,
    }
    return out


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
            bits.append(f"{b['clean_sheets']} clean sheets in {b['pv_matches']}")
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
        base.append(f"Head to head averages {c['h2h_total']:.2f} goals")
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
        if gd > 0 and c["h2h_home_w"] is not None and c["h2h_home_w"] >= 0.6:
            ev.append(f"Head to head: {home} won {c['h2h_home_w']:.0%} of meetings")
        if gd < 0 and c["h2h_away_w"] is not None and c["h2h_away_w"] >= 0.6:
            ev.append(f"Head to head: {away} won {c['h2h_away_w']:.0%} of meetings")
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
            ns = ds + _strength(NIL_MU, weak, 0.30)
            why = [f"{away if gd > 0 else home} expected to score only {weak:.2f}"]
            if cs_h2h is not None and cs_h2h >= 0.5:
                why.append(f"kept a clean sheet in {cs_h2h:.0%} of meetings")
            out.append((("HOME_TO_NIL" if gd > 0 else "AWAY_TO_NIL"), round(ns, 4), ev + why))

    if c["corners_min"] is not None:
        cs = _strength(c["corners_min"], CORNERS_MU, 1.50)
        if cs is not None and cs >= 0:
            out.append(("CORNERS_HIGH", round(cs, 4),
                        [f"Corner data: {c['corners_mu']:.1f} total per game, weaker side {c['corners_min']:.1f}"]))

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
    "STATS_GOALS": ("GOALS_HIGH", "GOALS_LOW"),
    "LADDER_OVER15": ("GOALS_HIGH",),
    "LADDER_OVER25": ("GOALS_HIGH",),
    "LADDER_UNDER25": ("GOALS_LOW",),
    "BTTS_GG": ("BTTS_YES", "BTTS_NO"),
    "STATS_BTTS": ("BTTS_YES", "BTTS_NO"),
    "LADDER_BTTS_YES": ("BTTS_YES",),
    "CORNERS_OVER": ("CORNERS_HIGH",),
    "STATS_CORNERS": ("CORNERS_HIGH",),
    "RESULTS": ("HOME_TO_NIL", "AWAY_TO_NIL", "HOME_DOMINANT", "AWAY_DOMINANT"),
    "STATS_RESULT_HANDICAP": ("HOME_TO_NIL", "AWAY_TO_NIL", "HOME_DOMINANT", "AWAY_DOMINANT"),
    "HALVES": ("HALVES_HIGH", "HALVES_LOW"),
    "STATS_HALVES": ("HALVES_HIGH", "HALVES_LOW"),
    "STATS_TEAM_GOALS": ("HOME_DOMINANT", "AWAY_DOMINANT", "GOALS_HIGH"),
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
    return None, f"story {story} has no market mapping"


# ------------------------------------------------------------------ engine wiring (owner 2026-11-29)
#: the engine's own story family of each story the combined data can tell (SLIP builders and the nightly gate use these)
ENGINE_STORY = {
    "GOALS_HIGH": "GOALS", "GOALS_LOW": "GOALS", "BTTS_YES": "BTTS", "BTTS_NO": "BTTS",
    "HALVES_HIGH": "HALVES", "HALVES_LOW": "HALVES", "CORNERS_HIGH": "CORNERS",
    "HOME_DOMINANT": "RESULT_HANDICAP", "AWAY_DOMINANT": "RESULT_HANDICAP",
    "HOME_TO_NIL": "RESULT_HANDICAP", "AWAY_TO_NIL": "RESULT_HANDICAP",
}


def enabled():
    """ORACLE_STORY_MARKET=on|off (default on, owner 2026-11-29). off = the old line picker (stats-v1 `chosen`)."""
    import os
    return str(os.environ.get("ORACLE_STORY_MARKET", "on")).strip().lower() not in ("off", "0", "false", "no")


def apply_to_analysis(event, an, build_ctx, usable, live=None):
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
        return an
    ctx = build_ctx(event)
    c = central(ctx, event)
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
                         chosen_by=f"story-market: {story} - {why}", evidence_lines=list(evid)[:8])
    an["story_legs"] = sorted(seen.values(), key=lambda r: -r["story_strength"])
    top = next((r for r in an["story_legs"] if live is None or r["story"] in live), None)
    an["chosen"] = top
    if top is None:
        an["no_bet_reason"] = ("story: the combined data tells no marketable story on this fixture"
                               + (f" ({'; '.join(why_none[:2])})" if why_none else ""))
    return an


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
            if len(lst) >= min_n:
                below = sum(1 for v in vals if v < raw) + 0.5 * sum(1 for v in vals if v == raw)
                l["story_strength"] = round(below / len(vals), 4)
            else:
                l["story_strength"] = 0.5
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
