"""Stats-story engine (plan PR 3): one fixture's statistical story picks its single most likely in-band line.

Per fixture, from the PR 2 football-data features row (tools/football_data_features: venue_home / venue_away blocks
built only from matches before kickoff) and the fixture's priced v6 pool legs:

1. Expected metrics. Goals: lh / la = venue attack x opponent venue defence x league average (goals 50/50 with hybrid
   xG, shrunk by n/(n+6), rest factor capped +/-5%, then the Phase 2 injury/suspension factor of
   tools/hfpts_availability capped 0.90-1.10) -> the DC-DI grid (tools/hfpts_cs_model; fitted params when
   .tmp/cs_model.json exists, else M0). Counts (corners, cards / booking points x referee factor, shots, shots on
   target, fouls): negative-binomial means from won-vs-conceded venue rates; offsides only from the sidecar's
   specialsRecent block (football-data has no offsides column).
2. Chance of every leg, by grading it with its own settlement rule (tools/settlement/book_as_grade) on every grid
   cell: goals markets on the score grid (half markets on the half tensor), count markets on a home x away
   negative-binomial count grid. Push-aware: p_stats = P(win | no push), ev = odds * P(win) + P(push) - 1.
   A leg that cannot be priced carries `stats_skip_reason` and is never selected. Full-time result / handicap legs
   (1X2, double chance, draw no bet, handicap, to nil) also take the football-data Elo-implied 1X2 (owner 2026-11-29,
   elo_of / elo_grid): chance = (1 - w) * goals model + w * Elo, w = ELO_W * n / (n + ELO_SHRINK_N).
3. Twelve story scores (0-1): mean signal strength x consistency. A signal's league percentile is read two-sided,
   strength = max(pct, 1 - pct) (a story is strong when the fixture sits far from the league middle, either way);
   consistency = mean of max(share, 1 - share) over the story's venue patterns (0.5 when it has none).
4. Arbitration (owner decision 8): lead >= arbitration_lead -> top story; else the one of the top two whose best
   line has the larger delta_p. A story without an in-band line falls through to the next.
5. Line pick (decision 9): highest p_stats in the band (slips.band; Correct Score / Multiscore up to cs_leg_odds_max);
   within line_tie_pts the larger delta_p. CORRECT_SCORE uses hfpts_cs_model.cs_pick (research rule: power de-vig of
   the whole book, value score with a k*odds*se penalty) to rank cells; no value gate (owner 21 Nov), so a CS
   line exists whenever a cell is in band and within x1.5 of the market.
6. Combos and order-of-events markets are priced/logged only, never picked. Fewer than min_venue_n venue matches on
   either side -> NO BET "insufficient stats" (the caller runs the data fallbacks first; nothing here does I/O).

Public: analyse_fixture(event, legs, features_row, cfg, cs_params=None), story_of(leg), price_leg, coverage,
fit_refs (used by `python -m tools.hfpts_cs_model fit`).
"""
from __future__ import annotations

import math
import os
import re
from collections import defaultdict
from functools import cache

import numpy as np

from tools import hfpts_availability as availability
from tools import hfpts_cs_model as cs
from tools import hfpts_pool_v6 as pool
from tools import market_registry as registry
from tools import player_shots_model as psm
from tools.hfpts_devig import devig_market
from tools.hfpts_families import family_of_mid
from tools.hfpts_model_v7 import count_lambda, fit_dispersion, nb_pmf, shrunk_rate
from tools.settlement import grading

STORIES = ("GOALS", "BTTS", "TEAM_GOALS", "RESULT_HANDICAP", "HALVES", "CORRECT_SCORE", "CORNERS", "CARDS", "SHOTS",
           "FOULS", "OFFSIDES", "PLAYER_SHOTS")
DEFAULT_STATS = {"story_weights": {}, "arbitration_lead": 0.10, "line_tie_pts": 0.03, "badge_value_dp": 0.04,
                 "badge_ev_tiers": {"main": 0.03, "niche": 0.04, "player": 0.07}, "min_venue_n": 1,
                 "cs_model": "M2", "cs_k": 1.0, "live_stories": [], "availability_adjust": True,
                 "availability_cap": [0.90, 1.10],
                 # fix plan 2026-11-23 (PR 3): blend weight on the model chance, leg gate, min games, corner cap
                 "blend_w": 0.2, "gate_min_p": 0.60, "gate_max_edge": 0.15, "min_played": 5, "corner_cap": 0.90,
                 # owner 2026-11-23 (option B): these stories skip the gate_min_p floor, keep the edge cap
                 "gate_floor_exempt_stories": ["CORRECT_SCORE"],
                 # [owner 2026-11-28] "The market that reflects the data the most" - see line_pick below.
                 # "chance" (old, default here) = the highest-probability line in the story, which is always
                 # the shortest line on the ladder (Over 0.5 over Over 2.5, Team Over 0.5 over Over 2.5).
                 # "edge" = the line where our model disagrees most with the fair price, i.e. the market
                 # whose price still fails to reflect what the data says.
                 "line_pick": "chance",
                 # Combos ("Away or Over 2.5", "Team Or Over 2.5") were hard-wired to "priced and logged
                 # only, never picked" (see story_of). The owner's 2026-11-28 board is built from them.
                 "pick_combos": False}
DEFAULT_BAND = {"leg_odds_min": 1.26, "leg_odds_max": 5.00, "cs_mids": ["551"], "cs_leg_odds_max": 15.0}
TIER_OF = {"GOALS": "main", "BTTS": "main", "RESULT_HANDICAP": "main", "PLAYER_SHOTS": "player"}   # else niche
SIGNAL_CV = 0.25            # default league spread of a ratio signal (no fitted reference): pct = Phi((r - 1) / 0.25)
TOP_CELL_TYPICAL = 0.12     # typical top-score chance (CORRECT_SCORE concentration signal = top cell / this)
# count stats: (venue-block "for" key, "against" key); cards are SportyBet bookings (yellow 1, red 2)
COUNT_KEYS = {"corners": ("corners_for", "corners_against"), "shots": ("shots_for", "shots_against"),
              "shots_on_target": ("sot_for", "sot_against"), "fouls": ("fouls_committed", "fouls_drawn"),
              "cards": ("bookings_for", "bookings_against")}
KMAX = {"corners": 25, "cards": 12, "booking_points": 12, "shots": 45, "shots_on_target": 20, "fouls": 40,
        "offsides": 12}
HALF_SHARE = {"corners": 0.45, "cards": 0.40, "booking_points": 0.40}   # first-half share of a count (not fitted)
PLAYER_STAT_KEYS = {"shots": ("shots_against", "shots"), "sot": ("sot_against", "shots_on_target")}   # stat -> (block key, league avg key)
STORY_OF_STAT = {"corners": "CORNERS", "cards": "CARDS", "booking_points": "CARDS", "shots": "SHOTS",
                 "shots_on_target": "SHOTS", "fouls": "FOULS", "offsides": "OFFSIDES"}
#: head-to-head shares (row["h2h"]["share"], tools/stats_sidecar_features.h2h_of) counted in a story's consistency
H2H_SHARES_OF = {"GOALS": ("over_2_5",), "BTTS": ("btts",), "CORRECT_SCORE": ("over_2_5", "btts")}
SHARES_OF = {"GOALS": ("over_2_5",), "BTTS": ("btts",), "TEAM_GOALS": ("team_scored", "clean_sheet"),
             "RESULT_HANDICAP": ("win",), "HALVES": ("first_half_goals_over_0_5",), "CORRECT_SCORE": ("over_2_5", "btts"),
             "CORNERS": ("match_corners_over_9_5", "team_corners_over_4_5"),
             "CARDS": ("match_cards_over_3_5", "match_cards_over_4_5"), "SHOTS": (), "FOULS": (), "OFFSIDES": ()}
PHRASE = {"over_2_5": "saw over 2.5 goals", "btts": "saw both teams score", "team_scored": "scored",
          "clean_sheet": "kept a clean sheet", "win": "won", "first_half_goals_over_0_5": "saw a first-half goal",
          "match_corners_over_9_5": "saw over 9.5 corners", "team_corners_over_4_5": "won over 4.5 corners",
          "match_cards_over_3_5": "saw over 3.5 cards", "match_cards_over_4_5": "saw over 4.5 cards"}
#: [PR 4b] a story's recalibration map component (tools/stats_story_gate) is applied only from this many settled legs
CAL_MIN_N = 300
#: corners need about twice the games before a team's own rate is trusted (fix plan issue 9; other counts keep SHRINK_N)
CORNER_SHRINK_N = 12
GATE_REASON = "gate: blended p below the floor or model over the fair price by more than the edge cap"
#: [owner 2026-11-29] football-data.co.uk Elo-implied 1X2 counts in the analysis (it was shown only). Linear-pool weight
#: ELO_W, shrunk by the fewer games rated of the two sides, n / (n + ELO_SHRINK_N) (the n/(n+k) convention of the venue
#: rates); a side rated on fewer than ELO_MIN_N games gives no Elo input (data-integrity guard, not a chance gate).
ELO_W = 0.25
ELO_SHRINK_N = 10
ELO_MIN_N = 5
_HALF_RX = re.compile(r"1st Half|2nd Half|^HT\b|^1st H\b", re.IGNORECASE)
_TEAM_RX = re.compile(r"^(Home|Away)\b|Home Team|Away Team|- (Home|Away)\b", re.IGNORECASE)


# ------------------------------------------------------------------ config
def _cfg(cfg):
    cfg = cfg or {}
    if isinstance(cfg.get("slips"), dict):
        cfg = cfg["slips"]
    sc = dict(DEFAULT_STATS, **(cfg.get("stats") or {}))
    return sc, dict(DEFAULT_BAND, **(cfg.get("band") or {}))


def floor_key(leg):
    """The slips.band.market_floors key of a leg (fix plan issue 14, owner 2026-11-23), else None. Found by market id
    family (tools/hfpts_families) + specifier + side, never by name text: 'goals_over_1_5' = match total (id 18)
    Over 1.5, 'team_over_0_5' = Home / Away team total (ids 19 / 20) Over 0.5."""
    b = leg.get("book_as") or {}
    spec, side = str(b.get("specifier") or ""), str(b.get("selection_desc") or "").strip().lower()
    if not side.startswith("over"):
        return None
    fam = family_of_mid(leg.get("mid"))
    if fam == "totals" and spec == "total=1.5":
        return "goals_over_1_5"
    if fam == "team_totals" and spec == "total=0.5":
        return "team_over_0_5"
    return None


def band_of(leg, band):
    """(lo, hi) for a leg: Correct Score / Multiscore (cs_mids, the CORRECT_SCORE story, or any correct-score market
    by name, e.g. '1st Half - Correct Score' in HALVES; owner 21 Nov) up to cs_leg_odds_max; the floor is the leg's
    slips.band.market_floors entry when it has one (floor_key), else leg_odds_min. The one band rule of stats-v1:
    tools/hfpts_engine_v6.py (_band_of / _in_band / band_filter) calls this too. A missing cap means no cap."""
    mn = str((leg.get("book_as") or {}).get("market_name") or "")
    cs_leg = (str(leg.get("mid")) in {str(m) for m in band.get("cs_mids") or []} or leg.get("story") == "CORRECT_SCORE"
              or re.search(r"multiscore|correct score", mn, re.IGNORECASE) is not None)
    fk, floors = floor_key(leg), band.get("market_floors") or {}
    try:
        lo = float(floors[fk]) if fk in floors else float(band["leg_odds_min"])
    except (TypeError, ValueError):   # a null/text floor in the contract: use the general floor (TS loadPriceBand skips it too)
        lo = float(band["leg_odds_min"])
    return lo, float(band.get("cs_leg_odds_max" if cs_leg else "leg_odds_max") or float("inf"))


def in_band(leg, band):
    lo, hi = band_of(leg, band)
    try:
        return lo <= float(leg.get("odds")) <= hi
    except (TypeError, ValueError):
        return False


# ------------------------------------------------------------------ market -> story
def count_spec(market_name):
    """(stat, half) of a count market (registry COUNT_MARKETS, plus the corner odd/even markets), else None."""
    ent = registry.count_entry(market_name)
    if ent:
        return ent["stat"], ent["half"]
    if "corner" in str(market_name).lower():
        return "corners", "1h" if str(market_name).startswith("1st Half") else "ft"
    return None


def _combo_story(market_name):
    """The story a combined market belongs to.

    [owner 2026-11-28] A combo is two outcomes on one fixture. The story it
    expresses is the one carrying the uncertainty the model actually has an
    opinion about: a goals clause ("Away or Over 2.5") is a goals story, a
    both-teams clause is a BTTS story, and a bare result clause is a result
    story. Keyword order matters - the goals clause is tested first because
    that is the clause that moves the price.
    """
    mn = str(market_name or "")
    if re.search(r"\bOver\b|\bUnder\b|goals?", mn, re.IGNORECASE):
        return "GOALS"
    if re.search(r"both teams|btts", mn, re.IGNORECASE):
        return "BTTS"
    return "RESULT_HANDICAP"


def story_of(leg, combos=False):
    """(story, None), or (None, reason) for a market that is priced and logged only.

    `combos=True` (slips.stats.pick_combos) lets a combined market be chosen;
    the default keeps the 2026-11-25 behaviour so an older caller is unchanged.
    """
    b = leg.get("book_as") or {}
    mn = str(b.get("market_name") or "")
    fam = leg.get("registry_family") or registry.classify(leg.get("mid"), mn, graded=True)["family"]
    if fam == "combo" or "&" in mn or re.search(r"\bOr\b", mn):
        if combos:
            return _combo_story(mn), None
        return None, "combo: priced and logged only, never picked"
    if fam == "goal_order":
        return None, "order-of-events market: no event timeline to grade it"
    if fam in ("player_prop", "player_shots"):
        if re.search(r"shot|\bsot\b", mn, re.IGNORECASE):
            return "PLAYER_SHOTS", None
        return None, "player market: priced and logged only (D3)"
    spec = count_spec(mn)
    if spec:
        return STORY_OF_STAT[spec[0]], None
    if mn in ("Correct Score", "Multiscores"):
        return "CORRECT_SCORE", None
    if re.search(r"Win Either Half|Win Both Halves", mn):
        return "RESULT_HANDICAP", None
    if fam == "btts_halves":
        return "BTTS", None
    if _HALF_RX.search(mn) or fam in ("htft", "halves", "correct_score"):
        return "HALVES", None
    if fam == "clean_sheet":
        return ("RESULT_HANDICAP" if "to nil" in mn.lower() else "TEAM_GOALS"), None
    if mn == "Which Team To Score" or (fam in ("goals_totals", "goal_count", "odd_even") and _TEAM_RX.search(mn)):
        return "TEAM_GOALS", None
    if fam in ("goals_totals", "goal_count", "odd_even"):
        return "GOALS", None
    if fam in ("result", "handicap"):
        return "RESULT_HANDICAP", None
    return None, f"unrecognised market family {fam!r}: logged only"


# ------------------------------------------------------------------ recalibration (PR 4b)
def three_way(leg):
    """True for a 1X2 (three-way) leg: temperature-scaled; every other leg is two-way (isotonic)."""
    mn = str((leg.get("book_as") or {}).get("market_name") or "")
    return "1X2" in mn and "&" not in mn


def calibration_enabled():
    """True only when ORACLE_STATS_CALIBRATION=on. Default off: the 1-21 Nov 2026 walk-forward found no map that
    beats the de-vigged price, and the isotonic map was worse than the raw chance on log-loss
    (docs/method/stats_v1_calibration_2026-11.md), so a map must never switch on by itself at CAL_MIN_N."""
    return os.environ.get("ORACLE_STATS_CALIBRATION", "").strip().lower() == "on"


def calibrate(p, leg, story_map):
    """(calibrated p, kind) from the story's map (tools/stats_story_gate), or None: the flag is off (default), no
    map, or the leg's component (two-way isotonic / 1X2 temperature) has fewer than CAL_MIN_N settled legs or
    cannot be read."""
    if not calibration_enabled():
        return None
    comp = (story_map or {}).get("three_way" if three_way(leg) else "two_way")
    if not isinstance(comp, dict) or int(comp.get("n") or 0) < CAL_MIN_N:
        return None
    try:
        if comp.get("kind") == "isotonic":
            from tools.hfpts_calibration import _eval_base
            q = float(_eval_base(comp, np.array([p], float))[0])
        elif comp.get("kind") == "temperature" and float(comp["T"]) > 0:
            z = math.log(min(max(p, 1e-6), 1 - 1e-6) / (1 - min(max(p, 1e-6), 1 - 1e-6)))
            q = 1 / (1 + math.exp(-z / float(comp["T"])))
        else:
            return None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return (min(max(q, 1e-4), 0.995), comp["kind"]) if math.isfinite(q) else None


# ------------------------------------------------------------------ blend + family map + gate (fix plan 2026-11-23, PR 3)
def _flag(name, default):
    v = os.environ.get(name, "").strip().lower()
    return default if v not in ("on", "off") else v == "on"


def blend_enabled():
    """ORACLE_STATS_BLEND=on|off (default on, after the 23 Nov replay gate): final chance = w * model + (1-w) * fair."""
    return _flag("ORACLE_STATS_BLEND", True)


def family_maps_enabled():
    """ORACLE_STATS_FAMILY_MAPS=on|off (default off: the 23 Nov replay gate decides; maps were fitted on price chances)."""
    return _flag("ORACLE_STATS_FAMILY_MAPS", False)


def blend_weight(sc):
    """Weight on the model chance: ORACLE_STATS_BLEND_W, else slips.stats.blend_w; clamped to [0, 1]."""
    try:
        w = float(os.environ.get("ORACLE_STATS_BLEND_W") or sc.get("blend_w", 0.2))
    except (TypeError, ValueError):
        w = 0.2
    return min(1.0, max(0.0, w))


def final_p(p, p_fair, family, maps, w):
    """(final chance given no push, p_blend, map_applied). Linear pool w * p + (1 - w) * p_fair, then the family map
    when on and loaded (fail-open: hfpts_calibration.apply_map returns its input on any problem). No p_fair -> p."""
    if p_fair is None:
        return p, None, False
    pb = w * p + (1 - w) * p_fair
    if maps is None or not family_maps_enabled():
        return pb, pb, False
    from tools.hfpts_calibration import apply_map
    q = apply_map(maps, family, pb)
    return (q if math.isfinite(q) else pb), pb, math.isfinite(q)


def gate_ok(leg, sc):
    """Leg gate (fix plan issue 2): a priced chance of at least gate_min_p and a model chance (before blend) no more
    than gate_max_edge above the fair price. A leg with no fair price (player shots) cannot be checked and fails,
    unless the gate is rolled back (gate_min_p <= 0 and gate_max_edge >= 1: then everything priced by the model
    passes, as before the gate). Stories in gate_floor_exempt_stories (Correct Score: exact scores win 10-25%) skip
    the floor and keep the edge cap."""
    p, pf = leg.get("p_stats"), leg.get("p_fair")
    if p is None:
        return False
    if pf is None:
        return float(sc["gate_min_p"]) <= 0 and float(sc["gate_max_edge"]) >= 1
    raw = leg.get("p_stats_raw") if leg.get("p_stats_raw") is not None else p
    floor_ok = leg.get("story") in (sc.get("gate_floor_exempt_stories") or ()) or p >= float(sc["gate_min_p"]) - 1e-12
    return floor_ok and raw - pf <= float(sc["gate_max_edge"]) + 1e-12


def played_min(row):
    """Fewest games behind either side's goals rates (gf_n / ga_n of the venue blocks; table sources carry n games)."""
    ns = [((row.get(s) or {}).get("last10") or {}).get(k) for s in ("venue_home", "venue_away") for k in ("gf_n", "ga_n")]
    return None if any(n is None for n in ns) else int(min(ns))


def xg_source(kinds):
    """'derived' when either side's xG is mirrored / copied / proxy, 'measured' when a side has real xG, else 'none'."""
    ks = [k for k in kinds if k]
    if any(k in ("mirrored", "copied", "proxy_shots") for k in ks):
        return "derived"
    return "measured" if "real" in ks else "none"


# ------------------------------------------------------------------ expected metrics
def _rate(block, key):
    """(mean, n) of one venue-block statistic; bookings = yellow + 2 * red."""
    lt = (block or {}).get("last10") or {}
    if key.startswith("bookings_"):
        side = key[len("bookings_"):]
        y = lt.get("yellow_" + side)
        return (None, 0) if y is None else (y + 2 * (lt.get("red_" + side) or 0.0), lt.get("yellow_" + side + "_n") or 0)
    return lt.get(key), lt.get(key + "_n") or 0


def count_means(row, avg, stat):
    """(mu_home, mu_away) for a count stat: shrunk own 'for' rate x opponent's 'against' rate / league rate. Both
    'for' rates are needed; a missing 'against' rate (a sidecar block with only the team's own counts) is taken as
    the league rate, i.e. an average opponent."""
    H, A = row.get("venue_home") or {}, row.get("venue_away") or {}
    fk, ak = COUNT_KEYS[stat]
    lg = avg[stat]
    vals = [_rate(H, fk), _rate(A, ak), _rate(A, fk), _rate(H, ak)]
    if vals[0][0] is None or vals[2][0] is None:
        return None
    vals = [v if v[0] is not None else (lg, 0) for v in vals]
    k = CORNER_SHRINK_N if stat == "corners" else cs.SHRINK_N
    hf, aa, af, ha = (shrunk_rate(v, n, lg, k) for v, n in vals)
    return count_lambda(hf, aa, lg), count_lambda(af, ha, lg)


def offsides_means(event, avg, min_n):
    """(mu_home, mu_away) from the sidecar's specialsRecent offsides, or (None, reason)."""
    sr = ((event or {}).get("stats") or {}).get("specialsRecent") or {}
    h, a = sr.get("home") or {}, sr.get("away") or {}
    vals = [((h.get("for") or {}).get("offsides"), h.get("n")), ((a.get("against") or {}).get("offsides"), a.get("n")),
            ((a.get("for") or {}).get("offsides"), a.get("n")), ((h.get("against") or {}).get("offsides"), h.get("n"))]
    if any(v is None or not n for v, n in vals):
        return None, "no offsides stats in the sidecar event"
    if min(h["n"], a["n"]) < min_n:
        return None, f"offsides from only {min(h['n'], a['n'])} sidecar matches (need {min_n})"
    lg = avg["offsides"]
    hf, aa, af, ha = (shrunk_rate(v, n, lg, cs.SHRINK_N) for v, n in vals)
    return (count_lambda(hf, aa, lg), count_lambda(af, ha, lg)), None


REF_SHRINK_N = 10                    # PR 9: a referee's own card rate counts fully only after ~10 games
REF_FACTOR_CLAMP = (0.75, 1.35)
FH_TABLE_MIN_PLAYED = 3


def referee_factor(row):
    """The CARDS referee factor. Default: the row's own factor (football-data empirical, else 1.0). With
    ORACLE_STATS_REFEREES=on (default off, fix plan PR 9) and no football-data factor, the SportyBet season referee
    record `row["sb_referee"]` gives 1 + g / (g + REF_SHRINK_N) * (cards_avg / league_cards_pm - 1), clamped: a
    referee with few games stays near the league. Needs games, cards_avg and league_cards_pm; the live gismo referee
    feed carries no card counts (2026-11-24), so today this returns the default."""
    ref = row.get("referee") or {}
    base = float(ref.get("factor") or 1.0)
    if not _flag("ORACLE_STATS_REFEREES", False) or (ref.get("ref_src") or "none") != "none":
        return base
    sb = row.get("sb_referee") or {}
    g, c, lg = sb.get("games"), sb.get("cards_avg"), sb.get("league_cards_pm")
    if not all(isinstance(x, (int, float)) and x > 0 for x in (g, c, lg)):
        return base
    f = 1.0 + g / (g + REF_SHRINK_N) * (c / lg - 1.0)
    return min(REF_FACTOR_CLAMP[1], max(REF_FACTOR_CLAMP[0], f))


def fh_table_signal(row):
    """HALVES signal from the SportyBet first-half table (ORACLE_STATS_FH_TABLE=on, default off, fix plan PR 9): the
    two sides' first-half goals (for + against) per game over twice the league's first-half goals per match; 1.0 =
    typical. None when the flag is off or either side has fewer than FH_TABLE_MIN_PLAYED games."""
    if not _flag("ORACLE_STATS_FH_TABLE", False):
        return None
    ft = row.get("fh_table") or {}
    lg = ft.get("league_fh_goals_pm")
    per = []
    for s in ("home", "away"):
        b = ft.get(s) or {}
        pl, gf, ga = b.get("fh_played"), b.get("fh_gf"), b.get("fh_ga")
        if not pl or pl < FH_TABLE_MIN_PLAYED or gf is None or ga is None:
            return None
        per.append((gf + ga) / pl)
    return (sum(per) / (2 * lg)) if lg and lg > 0 else None


def expected_metrics(row, event, avg, min_n=5):
    """{stat: (mu_home, mu_away) | None, "reasons": {stat: why}} for every count stat; cards x referee factor."""
    out, why = {}, {}
    for stat in COUNT_KEYS:
        out[stat] = count_means(row, avg, stat)
        if out[stat] is None:
            why[stat] = f"no {stat} rates in the venue blocks ({row.get('stats_src') or 'football-data'})"
    ref = referee_factor(row)
    if out["cards"]:
        out["cards"] = (out["cards"][0] * ref, out["cards"][1] * ref)
    out["booking_points"] = out["cards"]
    out["offsides"], w = offsides_means(event, avg, min_n)
    if w:
        why["offsides"] = w
    out["reasons"] = why
    return out


# ------------------------------------------------------------------ football-data Elo (owner 2026-11-29)
def elo_of(row):
    """The fixture's football-data Elo input, or None.

    {"p_home", "p_draw", "p_away", "elo_home", "elo_away", "n", "w"} from a features row carrying the
    tools/football_data_features keys (elo_p_* and fd_home / fd_away elo_n; the strict team join already happened
    there). w = ELO_W * n / (n + ELO_SHRINK_N), n = the fewer games rated of the two sides. None when a chance is
    missing or out of (0, 1), or a side has fewer than ELO_MIN_N rated games."""
    r = row or {}
    try:
        ps = [float(r[k]) for k in ("elo_p_home", "elo_p_draw", "elo_p_away")]
        n = min(int((r.get("fd_home") or {}).get("elo_n") or 0), int((r.get("fd_away") or {}).get("elo_n") or 0))
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(p) and 0 < p < 1 for p in ps) or n < ELO_MIN_N:
        return None
    t = sum(ps)
    return {"p_home": ps[0] / t, "p_draw": ps[1] / t, "p_away": ps[2] / t, "elo_home": r.get("elo_home"),
            "elo_away": r.get("elo_away"), "n": n, "w": round(ELO_W * n / (n + ELO_SHRINK_N), 4)}


def elo_text(elo):
    """Plain-English line for the board: 'Elo ratings (football-data): home 1612 v away 1488, implied win 52% / ...'."""
    eh, ea = elo.get("elo_home"), elo.get("elo_away")
    rat = f"home {float(eh):.0f} v away {float(ea):.0f}, " if isinstance(eh, (int, float)) and isinstance(ea, (int, float)) else ""
    return (f"Elo ratings (football-data): {rat}implied win {elo['p_home']:.0%} / draw {elo['p_draw']:.0%} / "
            f"loss {elo['p_away']:.0%} (weight {elo['w']:.0%} in the result chance, {elo['n']} games rated)")


def elo_grid(G, elo):
    """The score grid G with its home-win / draw / away-win regions rescaled to the Elo-implied 1X2: the Elo chance of
    each result, with the model's own score shape inside each result (so handicap and to-nil lines are priced too)."""
    i, j = np.indices(G.shape)
    out = np.array(G, dtype=float)
    for mask, p in ((i > j, elo["p_home"]), (i == j, elo["p_draw"]), (i < j, elo["p_away"])):
        s = float(out[mask].sum())
        if s > 0:
            out[mask] *= p / s
    return out / out.sum()


def elo_applies(leg):
    """True for a full-time result / handicap leg (1X2, double chance, draw no bet, handicap, to nil): the legs the
    Elo-implied 1X2 speaks about. Half markets, counts and player markets are left to the goals model."""
    if leg.get("story") != "RESULT_HANDICAP":
        return False
    b = leg.get("book_as") or {}
    if count_spec(b.get("market_name")) or registry.player_shots_entry(b.get("market_name")):
        return False
    return cs.goal_masks(b)[0] == "ft"


# ------------------------------------------------------------------ pricing
@cache
def _count_results(stat, half, kmax):
    out = []
    for i in range(kmax + 1):
        for j in range(kmax + 1):
            kw = {"home_goals": 0, "away_goals": 0}
            if stat == "corners":
                kw["corners_1h" if half == "1h" else "corners"] = (i, j)
            elif stat in ("cards", "booking_points"):       # bookings grid: all yellows (booking points = 10 x count)
                kw.update(yellow=(0, 0) if half == "1h" else (i, j), red=(0, 0))
                if half == "1h":
                    kw["cards_1h"] = (i, j)
            else:
                kw["sot" if stat == "shots_on_target" else stat] = (i, j)
            out.append(grading.MatchResult(**kw))
    return tuple(out)


def _nb_vec(mu, disp, kmax):
    v = np.array([nb_pmf(k, max(mu, 1e-6), disp) for k in range(kmax + 1)])
    return v / v.sum()


def price_leg(leg, ctx):
    """((p_win, p_push), None) unconditional, or (None, reason). ctx: grid, s1, metrics, disp."""
    b = leg.get("book_as") or {}
    ps = registry.player_shots_entry(b.get("market_name"))
    if ps:                                   # per-player Poisson (tools/player_shots_model.py); an N+ line never pushes
        det = {}
        pr, why = psm.price_player(b, ctx.get("player") or {}, ps["stat"], det)
        if pr is not None:
            leg["player_detail"] = det
        return pr, why
    spec = count_spec(b.get("market_name"))
    if not spec:
        return cs.price_goal(ctx["grid"], b, ctx["s1"])
    stat, half = spec
    mu = ctx["metrics"].get(stat)
    if mu is None:
        return None, ctx["metrics"]["reasons"].get(stat, f"no {stat} model")
    kmax, share = KMAX[stat], HALF_SHARE.get(stat, 0.45) if half == "1h" else 1.0
    W, P = cs.masks_by_grading(b, _count_results(stat, half, kmax), ("count", stat, half, kmax) + cs._book_key(b))
    if W is None:
        return None, P
    d = float((ctx.get("disp") or {}).get("cards" if stat == "booking_points" else stat) or 0.0)
    g = np.outer(_nb_vec(mu[0] * share, d, kmax), _nb_vec(mu[1] * share, d, kmax)).ravel()
    return (float(W @ g), float(P @ g)), None


def _market_index(event):
    return {(str(m.get("id")), m.get("specifier") or ""): m for m in ((event or {}).get("odds") or {}).get("allMarkets") or []}


def p_fair_of(leg, idx):
    """(p_fair, method): de-vig of the leg's own market (partner outcomes of the same market): proportional for
    two-way and multi-winner markets, Shin for three-way, power for many-way (hfpts_devig.devig_market)."""
    g = pool.market_group(leg, {"markets": idx})
    if isinstance(g, str):
        return None, None
    odds, i, k = g
    if k == pool.LADDER_K:                  # nested "N+" ladder (player shots): no complement, no de-vigged chance
        return None, None
    method = "proportional" if len(odds) == 2 or k != 1 else ("shin" if len(odds) == 3 else "power")
    fam = str(leg.get("registry_family") or "market")
    p, used = devig_market(list(odds), fam, {fam: method}, k)
    return (p[i], used) if p else (None, None)


# ------------------------------------------------------------------ player shots context
def _names(entries):
    out = []
    for x in entries or []:
        n = x.get("name") if isinstance(x, dict) else x
        if isinstance(n, str) and n.strip():
            out.append(n.split("\t")[0].strip())
    return out


def player_ctx(event, row, avg):
    """The per-player pricing context (tools/player_shots_model): the fixture's pre-match rates (row["player_rates"],
    attached by the engine from tools/fetch_player_rates.py), the opponent shots-conceded factors from the venue
    blocks, the announced XI and the ruled-out players from the sidecar event."""
    e = event or {}
    pr = row.get("player_rates") if isinstance(row.get("player_rates"), dict) else {}
    players = [p for p in pr.get("players") or [] if isinstance(p, dict)]
    H, A = row.get("venue_home") or {}, row.get("venue_away") or {}
    opp = {}
    for side, block in (("home", A), ("away", H)):         # a side's players face the other side's venue block
        opp[side] = {}
        for stat, (key, lg_key) in PLAYER_STAT_KEYS.items():
            v, n = _rate(block, key)
            lg = avg.get(lg_key)
            if v is not None and lg:
                f = shrunk_rate(v, n, lg, cs.SHRINK_N) / lg
                opp[side][stat] = min(max(f, psm.OPP_CLAMP[0]), psm.OPP_CLAMP[1])
    lu = (e.get("stats") or {}).get("lineup") or {}
    lineup = {s: _names((lu.get(s) or {}).get("players")) for s in ("home", "away")}
    out = {"home": [], "away": [], "": []}
    for s in ("home", "away"):
        out[s] += _names(((lu.get("didnotplay") or {}).get(s)))
        out[s] += _names([p for p in ((e.get("liveInjuries") or {}).get(s) or {}).get("players") or []
                          if isinstance(p, dict) and p.get("type") == "out"])
    return {"players": players, "players_reason": pr.get("reason") or "no per-player rates for this fixture",
            "home": e.get("home"), "away": e.get("away"), "opp": opp, "lineup": lineup, "out": out}


# ------------------------------------------------------------------ story scores
def _ratio(num, den):
    return None if num is None or not den else num / den


def _sum(*xs):
    return None if any(x is None for x in xs) else sum(xs)


def story_signals(row, avg, top_p, h1_share, offsides=None, player=None):
    """{story: {signal: ratio to the league-typical value (1.0 = typical)}} (None = no data)."""
    H, A = row.get("venue_home") or {}, row.get("venue_away") or {}
    gh, ga = avg["goals_home"], avg["goals_away"]
    ah, dh = cs.blended(H, "gf", "xg_for")[0], cs.blended(H, "ga", "xg_against")[0]
    aa, da = cs.blended(A, "gf", "xg_for")[0], cs.blended(A, "ga", "xg_against")[0]
    r = lambda b, k: _rate(b, k)[0]
    shots = _ratio(_sum(r(H, "shots_for"), r(A, "shots_for")), 2 * avg["shots"])
    combined = _ratio(_sum(ah, aa), gh + ga)
    fouls_c = _ratio(_sum(r(H, "fouls_committed"), r(A, "fouls_committed")), 2 * avg["fouls"])
    goals_ok = None not in (ah, dh, aa, da)
    halves = {"goal_volume": combined, "first_half_share": h1_share / cs.H1_SHARE}
    fh = fh_table_signal(row)              # PR 9, flagged off: absent (not None) so the flag-off signals are unchanged
    if fh is not None:
        halves["fh_table"] = fh
    return {
        "GOALS": {"combined_xg": combined, "xga_weakness": _ratio(_sum(dh, da), gh + ga), "shot_pace": shots},
        "BTTS": {"both_xg": min(ah / gh, aa / ga) if goals_ok else None,
                 "both_concede": min(dh / ga, da / gh) if goals_ok else None},
        "TEAM_GOALS": {"side_edge": max(ah * da / gh ** 2, aa * dh / ga ** 2) if goals_ok else None},
        "RESULT_HANDICAP": {"xg_diff": 1 + ((ah - dh) - (aa - da)) / (gh + ga) if goals_ok else None,
                            "home_defence": _ratio(ga, dh),
                            # legacy E-signals (d): points per game gap from the table (3 pts = a full win apart)
                            "table_edge": (1 + ((row.get("ppg") or {}).get("diff")) / 3.0)
                            if isinstance((row.get("ppg") or {}).get("diff"), (int, float)) else None},
        "HALVES": halves,
        "CORRECT_SCORE": {"top_cell": top_p / TOP_CELL_TYPICAL},
        "CORNERS": {"corners_volume": _ratio(_sum(r(H, "corners_for"), r(H, "corners_against"), r(A, "corners_for"),
                                                  r(A, "corners_against")), 4 * avg["corners"]), "shot_volume": shots},
        "CARDS": {"fouls": fouls_c, "card_rate": _ratio(_sum(r(H, "bookings_for"), r(A, "bookings_for")), 2 * avg["cards"]),
                  "referee": referee_factor(row)},
        "SHOTS": {"shots": shots, "sot": _ratio(_sum(r(H, "sot_for"), r(A, "sot_for")), 2 * avg["shots_on_target"])},
        "FOULS": {"fouls": _ratio(_sum(r(H, "fouls_committed"), r(H, "fouls_drawn"), r(A, "fouls_committed"),
                                       r(A, "fouls_drawn")), 4 * avg["fouls"])},
        "OFFSIDES": {"offsides": _ratio(sum(offsides), 2 * avg["offsides"]) if offsides else None},
        "PLAYER_SHOTS": dict(player or {}),          # tools/player_shots_model.story_signal_values
    }


def percentile(value, ref=None):
    """League percentile of a ratio signal: empirical from a fitted reference (sorted quantiles), else a normal
    approximation around 1.0 with SIGNAL_CV spread."""
    if ref and len(ref) >= 2:
        return float(np.interp(value, ref, np.linspace(0.0, 1.0, len(ref))))
    return 0.5 * (1.0 + math.erf((value - 1.0) / (SIGNAL_CV * math.sqrt(2.0))))


def consistency(row, story):
    """Mean of max(share, 1 - share) over the story's venue patterns (both sides) and its head-to-head patterns (the
    legacy E-signals (b) meetings); 0.5 when none is known."""
    vals = []
    for side in ("venue_home", "venue_away"):
        sh = (((row.get(side) or {}).get("consistency") or {}).get("share") or {})
        vals += [max(sh[k], 1 - sh[k]) for k in SHARES_OF.get(story, ()) if sh.get(k) is not None]
    hh = ((row.get("h2h") or {}).get("share") or {})
    vals += [max(hh[k], 1 - hh[k]) for k in H2H_SHARES_OF.get(story, ()) if hh.get(k) is not None]
    return sum(vals) / len(vals) if vals else 0.5


def story_scores(signals, row, refs, weights):
    """({story: score}, {story: reason}) for every story; refs: {"STORY.signal": quantiles} of the league."""
    scores, unscored = {}, {}
    for story in STORIES:
        sig = {k: v for k, v in (signals.get(story) or {}).items() if v is not None}
        if not sig:
            unscored[story] = "no data for its signals"
            continue
        w = weights.get(story) if isinstance(weights.get(story), dict) else {}
        tot = sum(float(w.get(k, 1.0)) for k in sig)
        if tot <= 0:
            unscored[story] = "all signal weights are zero"
            continue
        strength = sum(float(w.get(k, 1.0)) * max(p, 1 - p)
                       for k, p in ((k, percentile(v, (refs or {}).get(f"{story}.{k}"))) for k, v in sig.items())) / tot
        scores[story] = round(strength * consistency(row, story), 4)
    return scores, unscored


# ------------------------------------------------------------------ evidence lines
def _share_line(team, block, key, venue):
    c = (block or {}).get("consistency") or {}
    s, n = (c.get("share") or {}).get(key), (c.get("share_n") or {}).get(key)
    if s is None or not n:
        return None
    where = f"{venue} " if (block or {}).get("venue_split", True) else ""
    return f"{team} {PHRASE[key]} in {round(s * n)} of last {n} {where}games"


def evidence_lines(story, row, event, lam, metrics, G):
    home, away = (event or {}).get("home") or "Home", (event or {}).get("away") or "Away"
    out = [x for key in SHARES_OF.get(story, ()) for x in (_share_line(home, row.get("venue_home"), key, "home"),
                                                             _share_line(away, row.get("venue_away"), key, "away")) if x]
    hh = row.get("h2h") or {}
    for key in H2H_SHARES_OF.get(story, ()) if story != "CORRECT_SCORE" else ():
        s, n = (hh.get("share") or {}).get(key), hh.get("n") or 0
        if s is not None and n:
            out.append(f"Head to head: {PHRASE[key].replace('saw ', '')} in {round(s * n)} of the last {n} meetings")
    if story == "RESULT_HANDICAP" and isinstance((row.get("ppg") or {}).get("diff"), (int, float)):
        p = row["ppg"]
        out.append(f"Table: {home} {p['home']:.2f} pts/game, {away} {p['away']:.2f}")
    if story in ("GOALS", "BTTS", "TEAM_GOALS", "RESULT_HANDICAP", "HALVES"):
        out.append(f"Expected goals: {home} {lam[0]:.2f}, {away} {lam[1]:.2f}")
    elif story == "CORRECT_SCORE":
        i, j = np.unravel_index(int(np.argmax(G)), G.shape)
        out.append(f"Most likely score {i}-{j} ({G[i, j]:.0%})")
    else:
        stat = {"CORNERS": "corners", "CARDS": "cards", "SHOTS": "shots", "FOULS": "fouls", "OFFSIDES": "offsides"}.get(story)
        mu = metrics.get(stat) if stat else None
        if mu:
            out.append(f"Expected {stat}: {home} {mu[0]:.1f}, {away} {mu[1]:.1f}")
        ref = row.get("referee") or {}
        if story == "CARDS" and ref.get("ref_src") not in (None, "none"):
            out.append(f"Referee {ref.get('referee')}: card factor {float(ref.get('factor') or 1.0):.2f}")
    av_line = availability.evidence_text(metrics.get("availability"), home, away) \
        if story in ("GOALS", "BTTS", "TEAM_GOALS", "RESULT_HANDICAP", "HALVES", "CORRECT_SCORE") else None
    if av_line:
        out.append(av_line)
    return out


# ------------------------------------------------------------------ coverage census
def coverage(event, legs):
    """Every market id in the event's odds -> scored (story) or logged_only (reason); totals add up to the event's
    distinct market-id count (market_registry.registry_report)."""
    by_mid = defaultdict(list)
    for leg in legs:
        by_mid[str(leg.get("mid"))].append(leg)
    rep = registry.registry_report([event or {}], probe_graded=lambda m: m in by_mid,
                                   priced_mids={m: len(v) for m, v in by_mid.items()})
    scored, logged = {}, {}
    for r in rep["rows"]:
        ls = by_mid.get(r["mid"], [])
        ok = [x for x in ls if x.get("p_stats") is not None and not x.get("stats_skip_reason")]
        if ok:
            scored[r["mid"]] = ok[0]["story"]
        else:
            logged[r["mid"]] = (ls[0].get("stats_skip_reason") if ls else None) or r.get("skip_reason") \
                or r.get("reason") or "not in the v6 pool"
    return {"total": rep["total"], "n_scored": len(scored), "n_logged_only": len(logged), "scored": scored,
            "logged_only": logged}


# ------------------------------------------------------------------ line pick and arbitration
def best_line(cands, tie, mode="chance"):
    """The line that best expresses the story.

    mode="chance" (old): highest p_stats; among lines within `tie` of it, the
    larger delta_p. This always returns the SHORTEST line on the ladder - on a
    3.2-goal fixture it picks Over 0.5, because that line has the highest
    probability - so a goals story can never be expressed as Over 2.5.

    mode="edge" (owner 2026-11-28): the line where the model's expected return
    (p_stats x odds - 1) is highest, i.e. the market whose price still fails to
    reflect the data. Ties fall back to the higher chance.

    Why EV and not delta_p: delta_p is an ABSOLUTE probability gap, so it always
    favours the shortest line on the ladder - a 1.18 line with p 0.854 vs fair
    0.815 has a 3.9-point gap, a 1.83 line with p 0.557 vs fair 0.528 has 2.9,
    so the 1.18 line wins even though the 1.83 line returns more per stake. On
    the 2026-11-28 slate delta_p still left 18.7% of picks under 1.26 and a
    median of 1.50; EV leaves 12.6% under 1.26 with a median of 1.72, which is
    the owner's 1.25-1.96 board range.
    """
    if not cands:
        return None
    if mode == "edge":
        def _ev(c):
            p, o = c.get("p_stats"), c.get("odds")
            try:
                return float(p) * float(o) - 1.0
            except (TypeError, ValueError):
                return None
        return max(cands, key=lambda c: (_ev(c) if _ev(c) is not None else -9.0,
                                         c["delta_p"] if c.get("delta_p") is not None else -9.0,
                                         c["p_stats"]))
    top = max(c["p_stats"] for c in cands)
    near = [c for c in cands if top - c["p_stats"] <= tie + 1e-12]
    return max(near, key=lambda c: (c["delta_p"] if c.get("delta_p") is not None else -1.0, c["p_stats"]))


def _cs_line(legs, event, G, s1, band, k):
    """CORRECT_SCORE line: cs_pick over each correct-score book of the event (whole book from the event's odds),
    mapped back to its priced pool leg. (leg, None) or (None, reason)."""
    idx, why = _market_index(event), None
    cands = []
    for grp in {(str(l["mid"]), (l.get("book_as") or {}).get("specifier") or "") for l in legs}:
        m = idx.get(grp) or {}
        book = [{"odds": o.get("odds"), "book_as": {"market_name": m.get("name"), "specifier": grp[1],
                                                     "selection_desc": o.get("desc")}} for o in m.get("outcomes") or []]
        lo, hi = band_of({"mid": grp[0], "story": "CORRECT_SCORE"}, band)
        allowed = {(l.get("book_as") or {}).get("selection_desc") for l in legs if str(l["mid"]) == grp[0]
                   and ((l.get("book_as") or {}).get("specifier") or "") == grp[1]}
        pick, why = (cs.cs_pick(G, book, k, lo, hi, s1, allowed) if book
                     else (None, "no value: correct-score book not in the odds"))
        if pick:
            desc = pick["book_as"]["selection_desc"]
            leg = next((l for l in legs if str(l["mid"]) == grp[0]
                        and ((l.get("book_as") or {}).get("specifier") or "") == grp[1]
                        and (l.get("book_as") or {}).get("selection_desc") == desc), None)
            if leg:
                leg["cs_score"], leg["cs_se"] = round(pick["cs_score"], 6), round(pick["cs_se"], 6)
                cands.append(leg)
    if cands:
        return max(cands, key=lambda l: (l["cs_score"], l["p_stats"])), None
    return None, why or "no value"


def arbitrate(ranked, lead, lines, lead_min):
    """Story order (owner decision 8): stories by score; on a close call (lead < lead_min) the second story goes first
    when its best line has the larger delta_p. The caller takes the first story in the order that has a line."""
    order = list(ranked)
    if len(order) >= 2 and lead is not None and lead < lead_min:
        dp = lambda s: (lines.get(s) or {}).get("delta_p")
        d0, d1 = dp(order[0]), dp(order[1])
        if d1 is not None and (d0 is None or d1 > d0):
            order[0], order[1] = order[1], order[0]
    return order


#: owner 22 Nov: sides with full match rows rank before sides on season averages, before sides on table goals
DATA_TIER = {"matches": 0, "season scoringConceding": 1, "season standings": 2}


def data_tier(row):
    """0 = both sides' goals come from match rows (football-data rows count as match rows), 1 = a side uses its season
    averages, 2 = a side uses its table goals for / against."""
    return max(DATA_TIER.get((row.get(s) or {}).get("goals_src") or "matches", 2) for s in ("venue_home", "venue_away"))


def _fitted(cs_params, div):
    return str(div) in (((cs_params or {}).get("leagues")) or {})


def _avg_of(cs_params, row):
    """League averages: the fit file's league entry; for a league it has not fitted, the row's own league block
    (the sidecar's stats.league, tools/stats_sidecar_features) over the defaults."""
    avg = cs.league_avg(cs_params, row.get("div"))
    if not _fitted(cs_params, row.get("div")) and isinstance(row.get("league_avg"), dict):
        avg.update({k: float(v) for k, v in row["league_avg"].items() if k in avg and isinstance(v, (int, float)) and v > 0})
    return avg


def _h1_of(cs_params, row):
    """First-half share: the fit file's league value; for an unfitted league the row's own (E7 seasonHalves / league
    p1 over ft), else the default."""
    if not _fitted(cs_params, row.get("div")) and isinstance(row.get("h1_share"), (int, float)) \
            and 0.2 <= row["h1_share"] <= 0.7:
        return float(row["h1_share"])
    return cs.h1_share_for(cs_params, row.get("div"))


def _r6(x):
    return None if x is None else round(float(x), 6)


def analyse_fixture(event, legs, features_row, cfg, cs_params=None, calib=None, maps=None):
    """{"chosen", "no_bet_reason", "story_scores", "story_unscored", "story_lead", "coverage", "legs", ...} for one
    fixture. `legs` are its priced v6 pool legs (pool.price_event_v6); they are returned as annotated copies.
    `calib` = {story: map} (tools/stats_story_gate.load_calibration): p_stats is recalibrated (p_stats_raw kept)
    where the leg's map component has >= CAL_MIN_N settled legs; None = no change.
    `maps` = the per-family calibration maps (tools/hfpts_calibration.load_maps), used when ORACLE_STATS_FAMILY_MAPS=on.
    Fix plan 2026-11-23 (PR 3): CORNERS legs capped at corner_cap, the chance blended with the fair price
    (ORACLE_STATS_BLEND), legs failing gate_ok never chosen, played_min stamped (slips need min_played)."""
    sc, band = _cfg(cfg)
    row = features_row or {}
    H, A = row.get("venue_home") or {}, row.get("venue_away") or {}
    xg_src = {"home": ((H.get("last10") or {}).get("xg_src")), "away": ((A.get("last10") or {}).get("xg_src"))}
    xg_kind = {"home": ((H.get("last10") or {}).get("xg_kind")), "away": ((A.get("last10") or {}).get("xg_kind"))}
    pmin = played_min(row)
    stamp = {"data_version": row.get("data_version"), "xg_src": xg_src, "stats_src": row.get("stats_src"),
             "data_tier": data_tier(row), "xg_kind": xg_kind,
             "xg_source": xg_source([xg_kind["home"] or xg_src["home"], xg_kind["away"] or xg_src["away"]]),
             "played_min": pmin}
    if pmin is None or pmin < int(sc.get("min_played") or 0):
        stamp["tier"] = "market-only"
    out_legs = []
    for leg in legs:
        # the pool's own p_stats / ev are price-based (p_stats = p_mkt): reset so only this model's numbers remain
        leg = dict(leg, **stamp, p_stats=None, p_fair=None, delta_p=None, ev=None, badge_value=False, badge_ev=False)
        leg["story"], why = story_of(leg, bool(sc.get("pick_combos", False)))
        if why:
            leg["stats_skip_reason"] = why
        out_legs.append(leg)
    result = {"eventId": str((event or {}).get("eventId")), "chosen": None, "no_bet_reason": None, "story_scores": {},
              "story_unscored": {}, "story_lead": None, "legs": out_legs, "metrics": None, **stamp}
    nh, na, min_n = H.get("n") or 0, A.get("n") or 0, int(sc["min_venue_n"])
    div = row.get("div")
    avg = _avg_of(cs_params, row)
    lam_s = cs.stats_lambdas(row, avg) if min(nh, na) >= min_n else None
    if lam_s is None:
        reason = (row.get("no_stats_reason") or (
            f"insufficient stats: venue matches home {nh}, away {na} (need {min_n})" if min(nh, na) < min_n
            else "insufficient stats: no goals rates in the venue blocks"))
        for leg in out_legs:
            leg.setdefault("stats_skip_reason", reason)
        result.update(no_bet_reason=reason, coverage=coverage(event, out_legs))
        return result
    # Phase 2: injuries / suspensions as a small capped factor on each expected-goals rate (tools/hfpts_availability)
    avail = availability.availability_factors(event, sc.get("availability_cap")) \
        if sc.get("availability_adjust", True) else {"applied": False, "off": True}
    if avail.get("applied"):
        avail["goals_before"] = [round(lam_s[0], 4), round(lam_s[1], 4)]
        lam_s = (lam_s[0] * avail["home"], lam_s[1] * avail["away"], lam_s[2])
    G, lam = cs.grid_for(lam_s[0], lam_s[1], cs.params_for(cs_params, div, sc["cs_model"]))
    s1 = _h1_of(cs_params, row)
    metrics = expected_metrics(row, event, avg, min_n)
    metrics.update(goals=lam, goals_stats=lam_s[:2], rest=lam_s[2], cs_model=sc["cs_model"], h1_share=s1,
                   availability=avail)
    pctx = player_ctx(event, row, avg)
    ctx = {"grid": G, "s1": s1, "metrics": metrics, "disp": (cs_params or {}).get("count_disp") or {}, "player": pctx}
    idx = _market_index(event)
    w_blend = blend_weight(sc)
    elo = elo_of(row)
    G_elo = elo_grid(G, elo) if elo else None
    if elo:
        result["elo"] = elo
    for leg in out_legs:
        if leg.get("stats_skip_reason"):
            continue
        pr, why = price_leg(leg, ctx)
        if pr is None or pr[1] >= 1 - 1e-9:
            leg["stats_skip_reason"] = f"unpriced: {why or 'always refunded'}"
            continue
        p_win, p_push = pr
        if G_elo is not None and elo_applies(leg):   # [owner 2026-11-29] the Elo-implied result chance counts
            pe, _ = cs.price_goal(G_elo, leg.get("book_as") or {}, s1)
            if pe is not None and pe[1] < 1 - 1e-9:
                we = elo["w"]
                leg.update(p_elo=_r6(pe[0] / (1 - pe[1])), elo_w=we, p_model_goals=_r6(p_win / (1 - p_push)))
                p_win, p_push = (1 - we) * p_win + we * pe[0], (1 - we) * p_push + we * pe[1]
        try:
            odds = float(leg["odds"])
        except (KeyError, TypeError, ValueError):
            odds = None
        if odds is None or not odds > 1.0:
            leg["stats_skip_reason"] = "unpriced: unusable odds"
            continue
        p_stats = p_win / (1 - p_push)
        cal = calibrate(p_stats, leg, (calib or {}).get(leg.get("story"))) if calib else None
        if cal is not None:               # [PR 4b] the story's nightly map; the model's own chance stays as p_stats_raw
            leg.update(p_stats_raw=_r6(p_stats), calibration=cal[1])
            p_stats, p_win = cal[0], cal[0] * (1 - p_push)
        p_fair, method = p_fair_of(leg, idx)
        if leg.get("story") == "CORNERS" and p_stats > float(sc["corner_cap"]):   # issue 9: until corner maps settle
            if leg.get("p_stats_raw") is None:
                leg["p_stats_raw"] = _r6(p_stats)
            leg["cap"] = f"corner_{float(sc['corner_cap']):.2f}"
            p_stats, p_win = float(sc["corner_cap"]), float(sc["corner_cap"]) * (1 - p_push)
        if blend_enabled():               # issue 1: linear pool with the fair price, then the family map (flagged)
            fam = family_of_mid(leg.get("mid"))
            q, pb, mapped = final_p(p_stats, p_fair, fam, maps, w_blend)
            if leg.get("p_stats_raw") is None:
                leg["p_stats_raw"] = _r6(p_stats)
            leg.update(p_blend=_r6(pb), blend_w=w_blend if pb is not None else None,
                       calib_family=fam if mapped else None)
            if pb is None:
                leg["uncalibrated"] = "no price"
            p_stats, p_win = q, q * (1 - p_push)
        leg.update(p_stats=_r6(p_stats), p_stats_win=_r6(p_win), p_stats_push=_r6(p_push), p_fair=_r6(p_fair),
                   devig_method=method, delta_p=_r6(None if p_fair is None else p_stats - p_fair),
                   ev=_r6(odds * p_win + p_push - 1))
    refs = ((((cs_params or {}).get("leagues") or {}).get(str(div)) or {}).get("ref")) or {}
    signals = story_signals(row, avg, float(G.max()), s1, metrics.get("offsides"), psm.story_signal_values(pctx))
    scores, unscored = story_scores(signals, row, refs, sc.get("story_weights") or {})
    if "OFFSIDES" in unscored and metrics["reasons"].get("offsides"):
        unscored["OFFSIDES"] = metrics["reasons"]["offsides"]
    if "PLAYER_SHOTS" in unscored:
        unscored["PLAYER_SHOTS"] = pctx["players_reason"]
    for leg in out_legs:
        if leg.get("story") in unscored and not leg.get("stats_skip_reason"):
            leg["stats_skip_reason"] = f"story {leg['story']} unscored: {unscored[leg['story']]}"
    ranked = sorted(scores, key=lambda s: (-scores[s], STORIES.index(s)))
    lead = round(scores[ranked[0]] - scores[ranked[1]], 4) if len(ranked) >= 2 else None
    tie, lines, no_line = float(sc["line_tie_pts"]), {}, {}
    gated = 0
    for s in ranked:
        in_b = [l for l in out_legs if l.get("story") == s and l.get("p_stats") is not None
                and not l.get("stats_skip_reason") and in_band(l, band)]
        cands = []
        for l in in_b:                    # issue 2: a failing line is replaced by the next line, never chosen
            if gate_ok(l, sc):
                cands.append(l)
            else:
                l["gate_fail"] = True
                gated += 1
        if in_b and not cands:
            lines[s], no_line[s] = None, GATE_REASON
        elif s == "CORRECT_SCORE":
            lines[s], no_line[s] = _cs_line(cands, event, G, s1, band, float(sc.get("cs_k", 1.0))) if cands \
                else (None, "no priced correct-score leg in band")
        else:
            lines[s] = best_line(cands, tie, str(sc.get("line_pick") or "chance"))
            no_line[s] = None if lines[s] else "no priced line in band"
    order = arbitrate(ranked, lead, lines, float(sc["arbitration_lead"]))
    chosen_story = next((s for s in order if lines[s]), None)
    ev_bars = sc["badge_ev_tiers"]
    story_ev = {s: evidence_lines(s, row, event, lam, metrics, G) for s in STORIES}
    if elo:
        story_ev["RESULT_HANDICAP"].append(elo_text(elo))
    for leg in out_legs:
        leg.update(story_scores=scores, story_lead=lead)
        if leg.get("p_stats") is None:
            continue
        s = leg["story"]
        # +VALUE = the MODEL chance beats the fair price by badge_value_dp (raw edge). delta_p is now the blended
        # edge (w * raw edge), which the gate's 0.15 cap kept below the 0.04 / w bar, so the badge never fired.
        raw_edge = (leg["p_stats_raw"] - leg["p_fair"]) if leg.get("p_stats_raw") is not None and leg.get("p_fair") is not None else leg.get("delta_p")
        leg.update(badge_value=raw_edge is not None and raw_edge >= float(sc["badge_value_dp"]),
                   badge_ev=leg["ev"] >= float(ev_bars.get(TIER_OF.get(s, "niche"), 0.04)),
                   evidence_lines=story_ev.get(s, []) + _player_line(leg.get("player_detail")))
    result.update(story_scores=scores, story_unscored=unscored, story_lead=lead, metrics=_metrics_out(metrics),
                  story_order=order, story_no_line={s: no_line[s] for s in order if no_line.get(s)},
                  coverage=coverage(event, out_legs), gate_failed_legs=gated)
    if chosen_story is None:
        tried = "; ".join(f"{s}: {no_line[s]}" for s in order) or "no story could be scored"
        gate = any(no_line.get(s) == GATE_REASON for s in order)
        result["no_bet_reason"] = (f"gate: no line passes p >= {float(sc['gate_min_p']):.2f} and edge <= "
                                   f"{float(sc['gate_max_edge']):.2f} ({tried})") if gate else f"no in-band line ({tried})"
        return result
    if chosen_story != order[0]:
        how = "fallback: higher stories had no in-band line"
    elif lead is None or lead >= float(sc["arbitration_lead"]):
        how = "lead"
    else:
        how = "close call: larger delta_p" if order[0] != ranked[0] else "close call: top story kept (delta_p not larger)"
    result["chosen"] = dict(lines[chosen_story], chosen_by=how)
    return result


def _player_line(d):
    if not d:
        return []
    return [f"{d['player']}: {d['rate']:.2f} {'shots on target' if d['stat'] == 'sot' else 'shots'} per 90 x "
            f"{d['minutes']:.0f} expected minutes (opponent factor {d['opp']:.2f}) = {d['mu']:.2f} expected"]


def _metrics_out(m):
    rnd = lambda v: [round(float(x), 4) for x in v] if isinstance(v, (tuple, list)) else v
    return {k: (rnd(v) if k != "reasons" and k != "rest" else v) for k, v in m.items()}


# ------------------------------------------------------------------ references for `hfpts_cs_model fit`
_DISP_COLS = {"corners": ("hc", "ac"), "shots": ("hs", "as_"), "shots_on_target": ("hst", "ast"), "fouls": ("hf", "af"),
              "cards": ("hy", "hr", "ay", "ar")}


def fit_refs(rows, as_of, fits, min_n=5, min_values=50):
    """({div: {"STORY.signal": 21 quantiles}}, {stat: NB dispersion}) from history rows (hfpts_cs_model.history_rows)
    dated before as_of: the last LEAGUE_WINDOW analysable fixtures per league."""
    cut = str(cs._as_of(as_of))
    by = defaultdict(list)
    for m, row in rows:
        if m["date"] < cut and min(row["venue_home"]["n"], row["venue_away"]["n"]) >= min_n:
            by[row["div"]].append((m, row))
    refs, acts, means = {}, defaultdict(list), defaultdict(list)
    for div, rs in by.items():
        vals = defaultdict(list)
        for m, row in rs[-cs.LEAGUE_WINDOW:]:
            avg = row["league_avg"]
            lam = cs.stats_lambdas(row, avg)
            if lam is None:
                continue
            G, _ = cs.grid_for(lam[0], lam[1], cs.params_for(fits, div, "M2"))
            for story, d in story_signals(row, avg, float(G.max()), cs.h1_share_for(fits, div)).items():
                for k, v in d.items():
                    if v is not None:
                        vals[f"{story}.{k}"].append(v)
            for stat, cols in _DISP_COLS.items():
                mu = count_means(row, avg, stat)
                act = [m.get(c) for c in cols]
                if mu and None not in act:
                    acts[stat] += act if stat != "cards" else [act[0] + 2 * act[1], act[2] + 2 * act[3]]
                    means[stat] += list(mu)
        refs[div] = {k: [round(float(q), 4) for q in np.quantile(v, np.linspace(0, 1, 21))]
                     for k, v in vals.items() if len(v) >= min_values}
    return refs, {s: round(fit_dispersion(acts[s], means[s]), 5) for s in acts}
