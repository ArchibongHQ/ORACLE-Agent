"""Venue-block features from the SportyBet / Sportradar gismo stats already in each sidecar event (stats-v1).

The stats-story engine (tools/hfpts_stats_story) reads a features row shaped like tools/football_data_features
(`venue_home` / `venue_away` blocks with `n`, `last10` means, `consistency` shares and `rest`). football-data.co.uk
(refreshed daily by the worker) covers its ~20 European leagues; every other fixture carries its own stats in the
sidecar (scraper blocks plus the gap-fill enrichments). `sidecar_row(event)` builds the same row shape from those
blocks, porting the legacy HFPTS engine's input rules (tools/hfpts_selection_engine DATA_LEDGER):

- goals: `recentMatchDetails` (5 rows) + `recentMatchDetails_goals_long` (rows 6-25), every row used (owner 22 Nov:
  no age cut, the legacy E10 120-day rule is NOT ported). Venue split as the directive asks: the home side's last 10
  HOME matches and the away side's last 10 AWAY matches when there are at least VENUE_SPLIT_MIN (5) of them, else its
  last 10 matches (`venue_split` false). A side with no match rows uses its season `scoringConceding` averages, else
  its table goals for / against (`standings`), so each team's own stats are always consumed.
- xG (E9 / E5): `event.xg`; npxG pair preferred; a real understat / fotmob pair blends with goals at the usual 0.5,
  a proxy pair at 0.25 and a mirrored proxy pair (home xgf == away xga) at 0.125 (the legacy 1.0 / 0.5 / 0.25 weights);
  venue xG (venueXgf / venueXga, venueN >= 3) replaces the season pair for a real pair.
- counts: `specialsRecent` (last 10 match details: corners, shots, sot, fouls, yellow, red, for and against), else
  corners from `recentMatchDetails_long` (cf / ca rows, last 10, no age cut) or `recentCorners(Against)`, shots /
  shots on target for from `possessionValue`, yellow / red for from `disciplinary`.
- pattern shares: from the rows used (goals, half-time goals, corners), else the season `overunder` /
  `scoringConceding` rates.
- league averages: `stats.league` (goals_ft_avg, corners_avg, shots_avg, sot_avg, fouls_avg, yellow / red / cards,
  offsides; all per match, halved to per team); first-half share (E7): `seasonHalves` when both sides have >= 5
  matches, else the league goals_p1_avg / goals_ft_avg (clamped 0.38-0.50, the legacy build_ctx rule).
- rest: `congestion.rest_days`. E12: a real entity mismatch (the stats belong to another team) refuses the row.

All of it is scraped before kickoff from matches already played (leakage-safe). Pure: no I/O.
`pick_row(fd_row, event, min_n)`: the sidecar row is the PRIMARY input for every fixture; the football-data.co.uk row
(local DB, refreshed daily, `tools/football_data_features`) is blended in when the fixture is matched there
(`merge_rows`: n-weighted rates and shares, the better-provenance xG pair, the FD league `div` for the fitted league
parameters, the FD empirical referee factor, the FD Elo ratings and Elo-implied 1X2; rest days stay the sidecar's
because the FD DB has no cup matches).
"""
from __future__ import annotations

import datetime as dt

REAL_XG = ("fotmob", "understat", "google_ai", "fbref", "real")
SHARE_MIN_N = 5
VENUE_WINDOW = 10
VENUE_SPLIT_MIN = 5                             # venue-only rows needed for a venue split
#: xG weight by provenance. mirrored (both figures equal the opponent's opposite figures) and copied (a gismo-proxy side
#: with one figure equal to the opponent's opposite figure) are derived, not measured: weight 0 (fix plan 2026-11-23, issue 5)
XG_W = {"real": 0.5, "proxy_shots": 0.25, "mirrored": 0.0, "copied": 0.0}
HOME_SHARE = 1.45 / (1.45 + 1.20)               # home share of league goals when stats.league has no venue split


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _d(x):
    return x if isinstance(x, dict) else {}


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return (round(sum(vals) / len(vals), 4), len(vals)) if vals else (None, 0)


def _date(s):
    """'29/09/26' / '29/09/2026' / ISO -> aware UTC datetime, else None (same formats as the legacy E10 parser)."""
    s = str(s or "").strip()
    for fmt in ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
    return None


def _xg_kind(src):
    s = str(src or "").strip().lower()
    if not s or s == "none":
        return "none"
    return "real" if any(s.startswith(r) for r in REAL_XG) else "proxy_shots"


# ------------------------------------------------------------------ goals rows
def _goal_rows(stats, side, now):
    rows = []
    for key in ("recentMatchDetails", "recentMatchDetails_goals_long"):
        for m in _d(stats.get(key)).get(side) or []:
            if not isinstance(m, dict):
                continue
            gf, ga = _f(m.get("gf")), _f(m.get("ga"))
            if gf is None or ga is None:
                continue
            hg, ha = _f(m.get("htGf")), _f(m.get("htGa"))
            rows.append({"venue": m.get("venue"), "gf": gf, "ga": ga, "date": m.get("date"),
                         "ht": None if hg is None or ha is None else hg + ha})
    return rows                                  # newest first (the scraper's order); no age cut (owner 22 Nov)


def _venue_rows(rows, venue):
    at = [r for r in rows if r.get("venue") == venue]
    if len(at) >= VENUE_SPLIT_MIN:
        return at[:VENUE_WINDOW], True
    return rows[:VENUE_WINDOW], False


def _corner_rows(stats, side, now):
    rows = [m for m in _d(stats.get("recentMatchDetails_long")).get(side) or []
            if isinstance(m, dict) and _f(m.get("cf")) is not None and _f(m.get("ca")) is not None]
    return rows[:VENUE_WINDOW]


# ------------------------------------------------------------------ shares
def _share(vals):
    vals = [v for v in vals if v is not None]
    return (round(sum(1.0 for v in vals if v) / len(vals), 3), len(vals)) if len(vals) >= SHARE_MIN_N else (None, len(vals))


def _shares(rows, crows, stats, side):
    fns = {"over_1_5": lambda r: r["gf"] + r["ga"] > 1.5, "over_2_5": lambda r: r["gf"] + r["ga"] > 2.5,
           "over_3_5": lambda r: r["gf"] + r["ga"] > 3.5, "btts": lambda r: r["gf"] > 0 and r["ga"] > 0,
           "clean_sheet": lambda r: r["ga"] == 0, "win": lambda r: r["gf"] > r["ga"],
           "team_scored": lambda r: r["gf"] > 0}
    share, n = {}, {}
    for k, fn in fns.items():
        share[k], n[k] = _share([fn(r) for r in rows])
    share["first_half_goals_over_0_5"], n["first_half_goals_over_0_5"] = _share(
        [None if r["ht"] is None else r["ht"] > 0.5 for r in rows])
    for k, line in (("match_corners_over_8_5", 8.5), ("match_corners_over_9_5", 9.5), ("match_corners_over_10_5", 10.5)):
        share[k], n[k] = _share([_f(c["cf"]) + _f(c["ca"]) > line for c in crows])
    share["team_corners_over_4_5"], n["team_corners_over_4_5"] = _share([_f(c["cf"]) > 4.5 for c in crows])
    ou, sc = _d(_d(stats.get("overunder")).get(side)), _d(_d(stats.get("scoringConceding")).get(side))
    sn = int(_f(sc.get("matches")) or 0)
    fts = _f(sc.get("failed_to_score_rate"))
    season = {"over_1_5": _f(ou.get("over15_pct")), "over_2_5": _f(ou.get("over25_pct")),
              "over_3_5": _f(ou.get("over35_pct")), "first_half_goals_over_0_5": _f(ou.get("ht_over05_pct")),
              "btts": _f(sc.get("btts_rate")), "clean_sheet": _f(sc.get("clean_sheet_rate")),
              "team_scored": None if fts is None else 1.0 - fts}
    for k, v in season.items():
        if share.get(k) is None and v is not None and 0.0 <= v <= 1.0:
            share[k], n[k] = round(v, 3), sn or SHARE_MIN_N
    return share, n


# ------------------------------------------------------------------ xG
def _copies_opponent(x, o):
    """True when one of the side's xG figures equals the opponent's opposite figure (xgf = opponent xga, or
    xga = opponent xgf): a per-number copy (fix plan finding A, 23 Nov: 74 one-direction copies vs 58 full mirrors)."""
    pairs = ((_f(x.get("xgf")), _f(o.get("xga"))), (_f(x.get("xga")), _f(o.get("xgf"))))
    return any(a is not None and b is not None and abs(a - b) < 1e-9 for a, b in pairs)


def _xg(event, side):
    """(xg_for, xg_against, n, kind, weight) for one side (E9 provenance, E5 venue xG)."""
    x, o = _d(_d(event.get("xg")).get(side)), _d(_d(event.get("xg")).get("away" if side == "home" else "home"))
    xf = _f(x.get("npxg") if x.get("npxg") is not None else x.get("npxgf"))
    xa = _f(x.get("npxga"))
    if xf is None or xa is None:
        xf, xa = _f(x.get("xgf")), _f(x.get("xga"))
    if xf is None or xa is None:
        return None, None, 0, "none", 0.0
    kind = _xg_kind(x.get("src"))
    if kind == "real" and _xg_kind(o.get("src")) != "real":
        kind = "proxy_shots"
    mirrored = (_f(x.get("xgf")) is not None and _f(o.get("xga")) is not None and _f(x.get("xga")) is not None
                and _f(o.get("xgf")) is not None and abs(_f(x["xgf"]) - _f(o["xga"])) < 1e-9
                and abs(_f(x["xga"]) - _f(o["xgf"])) < 1e-9)
    if mirrored and kind != "real":
        kind = "mirrored"
    elif str(x.get("src") or "").strip().lower().startswith("gismo-proxy") and _copies_opponent(x, o):
        kind = "copied"
    n = int(_f(x.get("n")) or 0)
    vf, va, vn = _f(x.get("venueXgf")), _f(x.get("venueXga")), _f(x.get("venueN"))
    if kind == "real" and None not in (vf, va, vn) and vn >= 3:
        xf, xa, n = vf, va, int(vn)
    return xf, xa, n or VENUE_WINDOW, kind, XG_W.get(kind, 0.0)


# ------------------------------------------------------------------ blocks
def _block(event, side, now, min_n=1):
    st = _d(event.get("stats"))
    rows, split = _venue_rows(_goal_rows(st, side, now), side)
    n = len(rows)
    lt = {}
    lt["gf"], lt["gf_n"] = _mean([r["gf"] for r in rows])
    lt["ga"], lt["ga_n"] = _mean([r["ga"] for r in rows])
    goals_src = "matches"
    if lt["gf"] is None or lt["ga"] is None:      # no match rows: the team's own season figures
        sc = _d(_d(st.get("scoringConceding")).get(side))
        sd = _d(_d(st.get("standings")).get(side))
        scn, pl = int(_f(sc.get("matches")) or 0), _f(sd.get("played"))
        if scn and _f(sc.get("scored_avg")) is not None and _f(sc.get("conceded_avg")) is not None:
            lt.update(gf=_f(sc["scored_avg"]), gf_n=scn, ga=_f(sc["conceded_avg"]), ga_n=scn)
            n, goals_src = scn, "season scoringConceding"
        elif pl and pl > 0 and _f(sd.get("gf")) is not None and _f(sd.get("ga")) is not None:
            lt.update(gf=round(_f(sd["gf"]) / pl, 4), gf_n=int(pl), ga=round(_f(sd["ga"]) / pl, 4), ga_n=int(pl))
            n, goals_src = int(pl), "season standings"
    xf, xa, xn, kind, w = _xg(event, side)
    lt.update(xg_for=xf, xg_for_n=xn if xf is not None else 0, xg_against=xa, xg_against_n=xn if xa is not None else 0,
              xg_src="none" if kind == "none" else ("proxy_shots" if kind in ("mirrored", "copied") else kind),
              xg_kind=kind, xg_w=w)
    sp = _d(_d(st.get("specialsRecent")).get(side))
    spn, spf, spa = int(_f(sp.get("n")) or 0), _d(sp.get("for")), _d(sp.get("against"))
    pv = _d(_d(st.get("possessionValue")).get(side))
    dis = _d(_d(st.get("disciplinary")).get(side))
    crows = _corner_rows(st, side, now)
    cf_l, cn = _mean([_f(c["cf"]) for c in crows])
    ca_l, _ = _mean([_f(c["ca"]) for c in crows])
    rc, rca = _d(st.get("recentCorners")), _d(st.get("recentCornersAgainst"))

    def put(key, sp_dict, sp_key, *alts):
        v = _f(sp_dict.get(sp_key)) if spn else None
        if v is not None:
            lt[key], lt[key + "_n"] = v, spn
            return
        for val, vn in alts:
            if val is not None and vn:
                lt[key], lt[key + "_n"] = val, vn
                return
        lt[key], lt[key + "_n"] = None, 0
    on, off, blk = _f(pv.get("shots_on_target_avg")), _f(pv.get("shots_off_target_avg")), _f(pv.get("shots_blocked_avg"))
    pv_shots = None if on is None or off is None else on + off + (blk or 0.0)
    rn = len(_d(st.get("recentMatchDetails")).get(side) or []) or SHARE_MIN_N
    put("corners_for", spf, "corners", (cf_l, cn), (_f(rc.get(side)), rn))
    put("corners_against", spa, "corners", (ca_l, cn), (_f(rca.get(side)), rn))
    put("shots_for", spf, "shots", (pv_shots, rn))
    put("shots_against", spa, "shots")
    put("sot_for", spf, "sot", (on, rn))
    put("sot_against", spa, "sot")
    put("fouls_committed", spf, "fouls")
    put("fouls_drawn", spa, "fouls")
    put("yellow_for", spf, "yellow", (_f(dis.get("yellow_avg")), rn))
    put("red_for", spf, "red", (_f(dis.get("red_avg")), rn))
    put("yellow_against", spa, "yellow")
    put("red_against", spa, "red")
    share, share_n = _shares(rows, crows, st, side)
    rest = _d(_d(st.get("congestion")).get(side))
    dates = [_date(r.get("date")) for r in rows]
    latest = max((d for d in dates if d), default=None)
    return {"venue": side, "n": n, "src": "sidecar", "venue_split": split, "goals_src": goals_src, "last10": lt,
            "consistency": {"n": n, "min_n": SHARE_MIN_N, "share": share, "share_n": share_n},
            "rest": {"days_since_last": _f(rest.get("rest_days")), "matches_prev_14d": None,
                     "note": "sidecar congestion block"},
            "last_match_date": latest.date().isoformat() if latest else None}


def league_avg_of(stats):
    """Per-team league averages (hfpts_cs_model.LEAGUE_DEFAULTS keys) from `stats.league` (per-match figures), only
    the keys it carries."""
    lg = _d(stats.get("league"))
    out = {}
    g = _f(lg.get("goals_ft_avg"))
    if g and g > 0:
        out["goals_home"], out["goals_away"] = round(g * HOME_SHARE, 4), round(g * (1 - HOME_SHARE), 4)
    for key, src in (("corners", "corners_avg"), ("shots", "shots_avg"), ("shots_on_target", "sot_avg"),
                     ("fouls", "fouls_avg"), ("offsides", "offsides_avg")):
        v = _f(lg.get(src))
        if v and v > 0:
            out[key] = round(v / 2, 4)
    y, r = _f(lg.get("yellow_avg")), _f(lg.get("red_avg"))
    cards = (y + 2 * (r or 0.0)) if y is not None else _f(lg.get("cards_avg"))
    if cards and cards > 0:
        out["cards"] = round(cards / 2, 4)
    return out


def h1_share_of(stats):
    """E7 first-half share: seasonHalves (both sides >= 5 matches, clamped 0.40-0.50), else league p1/ft (0.38-0.50)."""
    sh = _d(stats.get("seasonHalves"))
    h, a = _d(sh.get("home")), _d(sh.get("away"))
    if min(_f(h.get("matches")) or 0, _f(a.get("matches")) or 0) >= 5:
        p1 = (_f(h.get("goals_p1")) or 0) + (_f(a.get("goals_p1")) or 0)
        p2 = (_f(h.get("goals_p2")) or 0) + (_f(a.get("goals_p2")) or 0)
        if p1 + p2 > 0:
            return round(min(0.50, max(0.40, p1 / (p1 + p2))), 4)
    lg = _d(stats.get("league"))
    p1, ft = _f(lg.get("goals_p1_avg")), _f(lg.get("goals_ft_avg"))
    return round(min(0.50, max(0.38, p1 / ft)), 4) if p1 and ft else None


H2H_YEARS, H2H_MAX = 6, 5                        # legacy E11 (meetings older than 6 years dropped), E-signals (b)


def h2h_of(event, now=None):
    """{"n", "share": {over_2_5, btts}} over the last H2H_MAX meetings within H2H_YEARS of now, or {} (too few)."""
    ms = [m for m in (_d(_d(event.get("stats")).get("h2h")).get("matches") or []) if isinstance(m, dict)
          and _f(m.get("home_goals")) is not None and _f(m.get("away_goals")) is not None]
    if now is not None:
        cut = now - dt.timedelta(days=365.25 * H2H_YEARS)

        def when(m):
            u = _f(m.get("uts"))
            if u:
                try:   # epoch + timedelta, not fromtimestamp: that raises OSError on Windows for pre-1970 (negative) uts
                    return dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=u)
                except (OverflowError, ValueError):  # junk uts (ms epoch): fall back to the date string
                    pass
            return _date(m.get("date"))
        ms = [m for m in ms if (when(m) or now) >= cut and (when(m) or now) <= now]
    ms = ms[:H2H_MAX]
    if len(ms) < 3:
        return {}
    tot = [_f(m["home_goals"]) + _f(m["away_goals"]) for m in ms]
    both = [_f(m["home_goals"]) > 0 and _f(m["away_goals"]) > 0 for m in ms]
    return {"n": len(ms), "share": {"over_2_5": round(sum(t > 2.5 for t in tot) / len(ms), 3),
                                    "btts": round(sum(both) / len(ms), 3)}}


def ppg_of(event):
    """{"home", "away", "diff"} points per game from the standings (both sides >= 3 played; legacy E-signals d), or {}."""
    sd = _d(_d(event.get("stats")).get("standings"))
    h, a = _d(sd.get("home")), _d(sd.get("away"))
    ph, pa, xh, xa = _f(h.get("played")), _f(a.get("played")), _f(h.get("points")), _f(a.get("points"))
    if None in (ph, pa, xh, xa) or ph < 3 or pa < 3:
        return {}
    return {"home": round(xh / ph, 3), "away": round(xa / pa, 3), "diff": round(xh / ph - xa / pa, 3)}


def extras(event, now=None):
    """Fixture-level inputs every row gets, whatever fed its venue blocks: head-to-head and the table."""
    e = event if isinstance(event, dict) else {}
    return {"h2h": h2h_of(e, now), "ppg": ppg_of(e)}


def gismo_extra_of(stats):
    """[fix plan 2026-11-23 PR 9] The extra gismo blocks as flat row fields (only those present, so a sidecar without
    them gives the old row). Logged only, except two flagged hooks in tools/hfpts_stats_story: `sb_referee`
    (ORACLE_STATS_REFEREES, CARDS) and `fh_table` (ORACLE_STATS_FH_TABLE, HALVES); both default off until the PR 8
    replay bar passes."""
    st = _d(stats)
    out = {}
    ref, ls = _d(st.get("referees")), _d(st.get("leagueSummary"))
    if ref:
        y, r = _f(ls.get("yellow_pm")), _f(ls.get("red_pm"))
        out["sb_referee"] = {"referee_id": ref.get("referee_id"), "on_roster": ref.get("on_roster"),
                             # the feed has no per-referee card counts today (live 2026-11-24): None until a source adds them
                             "games": _f(ref.get("referee_games")), "cards_avg": _f(ref.get("referee_cards_avg")),
                             "league_cards_pm": None if y is None else round(y + (r or 0.0), 4)}
    ft = _d(st.get("formtable"))
    if ft:
        out["fh_table"] = {"league_fh_goals_pm": _f(ft.get("league_fh_goals_pm")),
                           **{s: {k: _f(_d(ft.get(s)).get(k)) for k in ("fh_played", "fh_gf", "fh_ga", "fh_pos")}
                              for s in ("home", "away") if ft.get(s)}}
    if ls:
        out["sb_league_summary"] = {k: _f(ls.get(k)) for k in ("matches", "goals_pm", "over25_rate", "btts_rate",
                                                               "yellow_pm", "red_pm")}
    tc = _d(st.get("topCards"))
    if tc:
        out["sb_top_cards"] = {s: _f(_d(tc.get(s)).get("yellow_total")) for s in ("home", "away")}
    meta = _d(st.get("seasonMeta"))
    if meta:
        out["sb_season_meta"] = {"cup": meta.get("cup"), "season_name": meta.get("season_name")}
    ins = st.get("matchInsights")
    if isinstance(ins, list) and ins:
        out["sb_insights"] = [x.get("insight") for x in ins if isinstance(x, dict)]
    mg = _d(st.get("matchGet"))
    if mg:
        out["sb_match_get"] = {"neutralground": mg.get("neutralground"), "round": mg.get("round")}
    tt = _d(st.get("teamTransfers"))
    if tt:
        out["sb_transfers_recent"] = {s: (_f(_d(tt.get(s)).get("in_recent")), _f(_d(tt.get(s)).get("out_recent")))
                                      for s in ("home", "away") if tt.get(s)}
    return out


def entity_mismatch(event):
    """E12 (legacy tools.hfpts_selection_engine.entity_gate): the reason when a side's stats belong to another
    entity, else None."""
    if not _d(event.get("stats")).get("entityMismatch"):
        return None
    from tools.hfpts_selection_engine import entity_gate      # lazy: the engine module is large
    return entity_gate(event)


def referee_of(event):
    """{"name", "id", "cardsRate"} of the fixture's referee, or {} (wire-scraped-data, owner 2026-11-29).

    The gismo scrape stores the referee at `stats.conditions.referee` ({name, id}; 124 of 623 events on 2026-11-29),
    the premierleague.com merge at top-level `event.referee` (5 of 623). Every reader used to look only at the latter.
    Order: event.referee, stats.conditions.referee, stats.referee. Sportradar writes "Surname, First"; it is turned
    into "First Surname" so tools.compute_referee_cards.normalise_referee keys it like football-data's "M Oliver"."""
    # [board fact-check 2026-11-30] a non-person name ("The Football Kenya Federation") is skipped, and a scraped
    # cardsRate is kept only when the cards table covers this tournament id: sidecars written before the fix carry the
    # English Premier League mean on Israeli/Kenyan "Premier League" fixtures (cardsRateSrc league_mean_fallback)
    from tools.compute_referee_cards import is_person_name, league_for_tournament
    e = event if isinstance(event, dict) else {}
    st = _d(e.get("stats"))
    covered = league_for_tournament(e.get("leagueId")) is not None
    for ref in (e.get("referee"), _d(st.get("conditions")).get("referee"), st.get("referee")):
        if isinstance(ref, str):
            ref = {"name": ref}
        if isinstance(ref, dict) and is_person_name(ref.get("name")):
            name = ref["name"].strip()
            if name.count(",") == 1:
                last, first = (p.strip() for p in name.split(","))
                name = f"{first} {last}".strip()
            return {"name": name, "id": ref.get("id"), "cardsRate": _f(ref.get("cardsRate")) if covered else None}
    return {}


def sidecar_row(event, scraped_at=None, now=None, min_n=5):
    """A features row (football_data_features shape) from the event's own stats, or None when it has no recent
    matches on either side or its stats belong to another entity (E12)."""
    e = event if isinstance(event, dict) else {}
    if entity_mismatch(e):
        return None
    st = _d(e.get("stats"))
    h, a = _block(e, "home", now, min_n), _block(e, "away", now, min_n)
    if not (h["n"] or a["n"]):
        return None
    latest = max((d for d in (h["last_match_date"], a["last_match_date"]) if d), default=None)
    from tools.football_data_features import event_referee_factor     # lazy: reads the referee-cards table once
    return {"div": f"sb:{e.get('leagueId') or e.get('league') or 'unknown'}", "stats_src": "sidecar",
            "venue_home": h, "venue_away": a, "league_avg": league_avg_of(st), "h1_share": h1_share_of(st),
            "referee": event_referee_factor(e),
            "data_version": f"sidecar:{scraped_at or 'unknown'}@{latest}", **gismo_extra_of(st)}


def _n(row):
    r = row or {}
    return min(int((r.get("venue_home") or {}).get("n") or 0), int((r.get("venue_away") or {}).get("n") or 0))


XG_RANK = {"real": 3, "proxy_shots": 2, "mirrored": 1, "copied": 1, "none": 0}


def _blend(a, na, b, nb):
    """n-weighted mean of two rates (either may be missing); n = the larger sample (the two overlap)."""
    if a is None:
        return b, nb
    if b is None or not (na or nb):
        return a, na
    return round((a * na + b * nb) / (na + nb), 4), max(na, nb)


def _merge_block(sc, fd):
    """The sidecar block (primary) with the football-data block blended in."""
    out = dict(sc)
    lt_s, lt_f = dict(sc.get("last10") or {}), fd.get("last10") or {}
    for k in [k for k in lt_f if k + "_n" in lt_f and not k.startswith("xg_")]:
        lt_s[k], lt_s[k + "_n"] = _blend(lt_s.get(k), lt_s.get(k + "_n") or 0, lt_f.get(k), lt_f.get(k + "_n") or 0)
    ks = lt_s.get("xg_kind") or ("none" if lt_s.get("xg_src", "none") == "none" else lt_s.get("xg_src"))
    kf = lt_f.get("xg_src") or "none"
    if XG_RANK.get(kf, 0) > XG_RANK.get(ks, 0) and lt_f.get("xg_for") is not None:   # the better-provenance xG pair
        for k in ("xg_for", "xg_for_n", "xg_against", "xg_against_n"):
            lt_s[k] = lt_f.get(k)
        lt_s.update(xg_src=kf, xg_kind=kf, xg_w=XG_W.get(kf, 0.5))
    out["last10"] = lt_s
    cs_, cf = sc.get("consistency") or {}, fd.get("consistency") or {}
    sh, sn = dict(cs_.get("share") or {}), dict(cs_.get("share_n") or {})
    for k, v in (cf.get("share") or {}).items():
        sh[k], sn[k] = _blend(sh.get(k), sn.get(k) or 0, v, (cf.get("share_n") or {}).get(k) or 0)
    out["consistency"] = dict(cs_, share=sh, share_n=sn)
    out["n"] = max(int(sc.get("n") or 0), int(fd.get("n") or 0))
    out["venue_split"] = bool(sc.get("venue_split") or fd.get("n"))
    if (sc.get("rest") or {}).get("days_since_last") is None:
        out["rest"] = fd.get("rest")
    out["src"] = "sidecar+football-data"
    return out


#: football-data Elo keys carried onto every merged row (owner 2026-11-29: the Elo-implied 1X2 counts in the analysis,
#: tools/hfpts_stats_story.elo_of); fd_home / fd_away hold each side's elo_n (games rated) for the shrinkage
FD_ELO_KEYS = ("elo_home", "elo_away", "elo_p_home", "elo_p_draw", "elo_p_away", "fd_home", "fd_away")


def merge_rows(sc, fd):
    """Sidecar row primary, football-data row blended in (its league `div` so the league fit applies, its empirical
    referee factor, its Elo keys). Either may be None."""
    elo = {k: fd[k] for k in FD_ELO_KEYS if k in fd} if fd else {}
    if not fd or not (fd.get("venue_home") and fd.get("venue_away")):
        return dict(sc, **elo) if sc and elo else sc
    if not sc:
        return dict(fd, stats_src="football-data")
    ref = fd.get("referee") if ((fd.get("referee") or {}).get("ref_src") or "none") != "none" else sc.get("referee")
    return dict(sc, **elo, div=fd.get("div") or sc.get("div"), stats_src="sidecar+football-data", referee=ref,
                venue_home=_merge_block(sc["venue_home"], fd["venue_home"]),
                venue_away=_merge_block(sc["venue_away"], fd["venue_away"]),
                data_version=f"{sc.get('data_version')}+fd:{fd.get('data_version')}",
                fd_match_how=fd.get("match_how"))


def pick_row(fd_row, event, min_n=5, scraped_at=None, now=None):
    """(row, src): the fixture's own sidecar stats are the primary input and the football-data.co.uk row (the local DB,
    refreshed daily) is blended in when the fixture is matched there. src is "sidecar+football-data", "sidecar",
    "football-data" (the sidecar has nothing usable) or "entity_mismatch" / "none" (no stats; the engine says why)."""
    em = entity_mismatch(event if isinstance(event, dict) else {})
    sc = None if em else sidecar_row(event, scraped_at, now, min_n)
    row = merge_rows(sc, fd_row)
    if row:
        return row, row.get("stats_src") or "sidecar"
    if em:
        return {"stats_src": "none", "no_stats_reason": f"entity mismatch (E12): {em}"}, "entity_mismatch"
    return fd_row, "football-data" if fd_row else "none"
