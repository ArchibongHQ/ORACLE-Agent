"""stats-v1 slip builders (plan PR 4): pure functions over the stats-story engine's chosen legs.

Input: the `chosen` leg of each fixture from tools.hfpts_stats_story.analyse_fixture (at most one per fixture, already
inside slips.band). `view` moves the stats chance into the v6 chance fields (p_win / p_notlose / p_push) so the v6 slip
maths and the renderer read the stats model, never the price, and puts the per-leg report in a `stats` sub-object.

Slips (owner decision 5; never padded, an empty slip carries its reason):
- STATS_BEST: every chosen leg of a live story, ranked by p_stats then delta_p; up to max_legs (Top 5 / Top 10 rungs).
- STATS_<STORY>: the chosen legs of one story, same order; up to max_legs. Built for every story; booked only when
  the story is in slips.stats.live_stories (the caller decides booking).
- MORNING_KO / EVENING_KO: STATS_BEST split at the median kickoff (at or before / after).
- LADDER_OVER15 / LADDER_OVER25 / LADDER_WEH (fix plan issue 13): build_market_ladder over
  EVERY analysed leg (not only `chosen`), one exact market, one leg per fixture, up to slips.stats.ladder_max (20).
- STATS_TOP20 / STATS_ODDS100 / STATS_ODDS1000 (owner 2026-11-29): standing slips from the story pool
  (standing_pool: usable, min games, live story, one leg per fixture, ranked by story conviction - rank_key); no
  agreement / chance / edge gate. TOP20 = the 20 most convicted fixtures, ODDS = greedy until the product of odds
  first reaches 100 / 1000 (at most 40 legs), never padded.
TOP39 stays the v6 price-only list (hfpts_slips_v6.build_top_price_only); the caller builds it.
"""
from __future__ import annotations

from tools import hfpts_slips_v6 as S6
from tools.hfpts_families import family_of_mid
from tools.hfpts_stats_story import DEFAULT_STATS, STORIES, gate_ok, in_band

KIND_OF = {s: f"STATS_{s}" for s in STORIES}
STORY_OF_KIND = {k: s for s, k in KIND_OF.items()}
STORY_KINDS = tuple(KIND_OF.values())
DEFAULT_MAX = 40
REPORT_KEYS = ("story", "p_stats", "p_stats_win", "p_stats_push", "p_fair", "devig_method", "delta_p", "ev",
               "badge_value", "badge_ev", "story_scores", "story_lead", "chosen_by", "evidence_lines", "data_version",
               "xg_src", "stats_src", "data_tier", "cs_score", "cs_se", "p_stats_raw", "calibration",
               # fix plan 2026-11-23 (PR 3): raw vs final chance, xG provenance, games behind the rates, caps
               "p_blend", "blend_w", "calib_family", "uncalibrated", "cap", "xg_kind", "xg_source", "played_min", "tier")
MIN_PLAYED = 5


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def view(r):
    """The chosen leg with the stats chance in the v6 chance fields and its `stats` report dict."""
    win, push = float(r["p_stats_win"]), float(r.get("p_stats_push") or 0.0)
    return dict(r, odds=_f(r.get("odds")), p_win=win, p_notlose=min(1.0, win + push), p_push=push,
                p_hat=float(r["p_stats"]), stats={k: r.get(k) for k in REPORT_KEYS if k in r})


def rank_key(r):
    """Fixtures whose sides have full match rows first (data_tier 0, then 1 = season averages, 2 = table goals; owner
    22 Nov), then the highest stats chance, then the larger delta_p, then a stable tie-break."""
    dp = r.get("delta_p")
    if r.get("story_strength") is not None:    # story-market (owner 2026-11-29): the strongest story first, never the safest bet
        return (int(r.get("data_tier") or 0), -float(r["story_strength"]), -float(r["p_stats"]), str(r["eventId"]),
                r["key"])
    return (int(r.get("data_tier") or 0), -float(r["p_stats"]), -(dp if dp is not None else -1.0), str(r["eventId"]),
            r["key"])


def usable(r, band=None):
    """A chosen leg a slip may carry: modelled, priced, inside the band (checked again here)."""
    return (r.get("p_stats") is not None and r.get("p_stats_win") is not None and not r.get("stats_skip_reason")
            and (_f(r.get("odds")) or 0) > 1.0 and (band is None or in_band(r, band)))


def ranked_ok(r, cfg=None):
    """Fix plan issue 6: a leg enters a ranked slip only when both sides have at least slips.stats.min_played games
    behind their goals rates; thinner legs stay in the fixture report as tier 'market-only'."""
    v = (cfg or {}).get("min_played")
    need = MIN_PLAYED if v is None else int(v)
    pm = r.get("played_min")
    return need <= 0 or (pm is not None and int(pm) >= need)


def _mx(cfg):
    v = (cfg or {}).get("max_legs")
    return int(DEFAULT_MAX if v is None else v)


def _one_per_fixture(legs):
    best = {}
    for r in legs:
        e = str(r["eventId"])
        if e not in best or rank_key(r) < rank_key(best[e]):
            best[e] = r
    return sorted(best.values(), key=rank_key)


def _ranked(legs, pred, band, mx, cfg=None):
    return [view(r) for r in _one_per_fixture([r for r in legs if usable(r, band) and ranked_ok(r, cfg)
                                               and pred(r)])[:mx]]


def build_best(chosen, live, cfg=None, band=None):
    """STATS_BEST from the chosen legs whose story is live."""
    mx = _mx(cfg)
    if not live:
        return [], "Stats Best: no story is live yet (slips.stats.live_stories is empty); never filled from the price"
    # D4 (owner 2026-11-30): the model's 'lean' fallback stays on the board but never enters the Top 40
    out = _ranked(chosen, lambda r: r.get("story") in live and not r.get("lean"), band, mx, cfg)
    return out, S6._short("Stats Best", out, mx, "a chosen in-band leg of a live story")


def build_story(chosen, story, cfg=None, band=None):
    """STATS_<STORY>: the chosen legs of one story (built whether or not the story is live)."""
    mx = _mx(cfg)
    out = _ranked(chosen, lambda r: r.get("story") == story, band, mx, cfg)
    if not out:
        return [], f"{KIND_OF[story]}: no fixture picked the {story} story today"
    return out, S6._short(KIND_OF[story], out, mx, f"a chosen {story} leg")


#: Owner 2026-11-30: women's, youth and reserve fixtures get their own booked slip (a cap, never a quota).
NONSENIOR_MAX = 50


def nonsenior_max(cfg=None):
    v = (cfg or {}).get("nonsenior_max")
    return int(NONSENIOR_MAX if v is None else v)


def build_nonsenior(chosen, live, cfg=None, band=None):
    """NONSENIOR: each women's / youth / reserve fixture's story pick (the engine keeps these out of every senior
    pool), with the same guards and order as a story slip (usable, min games, live story, rank_key = story
    conviction), one leg per fixture, up to slips.stats.nonsenior_max (50), never padded."""
    mx = nonsenior_max(cfg)
    if not live:
        return [], "NONSENIOR: no story is live yet; never filled from the price"
    out = _ranked(chosen, lambda r: r.get("story") in live, band, mx, cfg)
    if not out:
        return [], "NONSENIOR: no women's, youth or reserve fixture has a usable story pick today"
    return out, S6._short("NONSENIOR", out, mx, "a women's, youth or reserve story pick")


#: Fix plan issue 13 (owner 2026-11-23): goals-ladder slips, one exact market each, found by market id family
#: (tools/hfpts_families) + specifier + side, never by name text. kind -> (family, specifier, side prefix, story)
LADDER_MARKETS = {"LADDER_OVER15": ("totals", "total=1.5", "over", "GOALS"),
                  "LADDER_OVER25": ("totals", "total=2.5", "over", "GOALS"),
                  # owner 2026-11-29: "mid:50,51" = the home / away Win Either Half markets (no family id exists for them);
                  # one leg per fixture, so each fixture offers whichever side the blended chance prefers
                  "LADDER_WEH": ("mid:50,51", "", "yes", "HALVES")}
GOALS_LADDER_KINDS = tuple(LADDER_MARKETS)   # not hfpts_engine_v6.LADDER_KINDS (the ladder-v1 layout)
LADDER_MAX = 20
GOAL_BOUNDS_MID, GOAL_BOUNDS_3_PLUS = "450001", "3-5+"   # Goal Bounds 3-5+: the same bet as Over 2.5, its own market


def is_ladder_market(r, kind):
    """True when leg r is exactly the ladder kind's market (id family + specifier + side)."""
    fam, spec, side, _ = LADDER_MARKETS[kind]
    b = r.get("book_as") or {}
    in_family = (str(r.get("mid")) in fam[4:].split(",")) if fam.startswith("mid:") else family_of_mid(r.get("mid")) == fam
    return (in_family and str(b.get("specifier") or "") == spec
            and str(b.get("selection_desc") or "").strip().lower().startswith(side))


def p_all_legs(legs):
    """Chance every leg wins: product of the legs' blended win chances (legs assumed independent); None when empty."""
    if not legs:
        return None
    p = 1.0
    for r in legs:
        p *= float(r["p_stats_win"])
    return p


def chance_sentence(legs):
    p = p_all_legs(legs)
    return None if p is None else f"chance every leg wins: {p * 100:.2f}% (legs treated as independent)"


def _goal_bounds_alt(fixture_legs, over):
    """Goal Bounds 3-5+ of the same fixture when its price beats the Over 2.5 leg (shown, never merged)."""
    alt = next((l for l in fixture_legs if str(l.get("mid")) == GOAL_BOUNDS_MID
                and str((l.get("book_as") or {}).get("selection_desc") or "").strip() == GOAL_BOUNDS_3_PLUS), None)
    if alt is None or (_f(alt.get("odds")) or 0) <= (_f(over.get("odds")) or 0):
        return None
    b = alt.get("book_as") or {}
    return {"market_name": b.get("market_name"), "specifier": b.get("specifier") or "",
            "selection_desc": b.get("selection_desc"), "odds": _f(alt.get("odds"))}


def build_market_ladder(legs_all, kind, cfg=None, band=None, sc=None):
    """LADDER_<MARKET>: the best fixtures for one exact market (not the best bet per fixture). Pool = every priced,
    in-band leg of each fixture's analysed `legs` (not only `chosen`) that passes usable, gate_ok (sc = the stats
    config with defaults) and ranked_ok; one leg per fixture, ranked like every stats slip (rank_key: data tier, then
    the blended chance); up to slips.stats.ladder_max (20), never padded. Over 2.5 legs carry the fixture's Goal
    Bounds 3-5+ as `stats.alt` when its price is better."""
    v = (cfg or {}).get("ladder_max")
    mx = LADDER_MAX if v is None else int(v)
    pool = [r for r in legs_all if is_ladder_market(r, kind) and usable(r, band) and ranked_ok(r, cfg)
            and gate_ok(r, dict(DEFAULT_STATS, **(sc or {})))]
    out = []
    by_eid = {}
    if kind == "LADDER_OVER25":
        for r in legs_all:
            by_eid.setdefault(str(r.get("eventId")), []).append(r)
    for r in _one_per_fixture(pool)[:mx]:
        lv = view(r)
        alt = _goal_bounds_alt(by_eid.get(str(r["eventId"]), []), r) if kind == "LADDER_OVER25" else None
        if alt:
            lv["stats"] = dict(lv["stats"], alt=alt)
        out.append(lv)
    if not out:
        return [], f"{kind}: no fixture has a priced, in-band leg of this market that passes the gate today"
    return out, S6._short(kind, out, mx, "a gated in-band leg of this market")


#: Standing slips (owner 2026-11-29, supersedes fix plan issues 7-8): built from the story pool and ranked by story
#: conviction (rank_key). Only the data-integrity guards apply (usable: modelled, priced, in band; ranked_ok: min games
#: played) plus the live-story filter every booked stats slip uses; no agreement, chance floor or edge cap.
STANDING_KINDS = ("STATS_TOP20", "STATS_ODDS100", "STATS_ODDS1000")
STANDING_TARGETS = {"STATS_ODDS100": 100.0, "STATS_ODDS1000": 1000.0}
STANDING = {"top_max": 20, "odds_max_legs": 40}


def _standing(cfg):
    return dict(STANDING, **((cfg or {}).get("standing") or {}))


def standing_pool(legs, cfg=None, band=None, live=None):
    """The standing slips' pool: the most convicted usable leg of each fixture (rank_key), in rank_key order. live =
    the live stories (None = any story). Raw legs (not views). 'lean' fallback legs are left out (D4, owner
    2026-11-30: 55.4% hit / -10.5% on 29 Nov; they stay on the board, labelled)."""
    return _one_per_fixture([r for r in legs if usable(r, band) and ranked_ok(r, cfg) and not r.get("lean")
                             and (live is None or r.get("story") in live)])


def build_top20(pool, cfg=None):
    """STATS_TOP20: the top_max (20) most convicted fixtures of the standing pool; never padded."""
    mx = int(_standing(cfg)["top_max"])
    out = [view(r) for r in pool[:mx]]
    if not out:
        return [], "STATS_TOP20: no fixture has a usable story leg today"
    return out, S6._short("STATS_TOP20", out, mx, "a usable story leg")


def build_target_odds(pool, kind, cfg=None):
    """STATS_ODDS100 / STATS_ODDS1000: standing-pool legs added greedily by story conviction until the product of
    their odds first reaches the target (at most odds_max_legs); never padded. A pool that runs out (or hits the cap)
    ships the shorter slip, saying how far it got."""
    target, mx = STANDING_TARGETS[kind], int(_standing(cfg)["odds_max_legs"])
    out, tot = [], 1.0
    for r in pool:
        if len(out) >= mx or tot >= target:
            break
        out.append(view(r))
        tot *= float(r["odds"])
    if not out:
        return [], f"{kind}: no fixture has a usable story leg today; reached 0 of {target:g}"
    ident = lambda rows: {(r["eventId"], r.get("key")) for r in rows}      # noqa: E731
    if ident(pool[:len(out)]) == ident(pool[:int(_standing(cfg)["top_max"])]):
        # the same legs as STATS_TOP20 (the pool ran out inside its 20): one product, not two under two names
        return [], f"{kind}: the same {len(out)} legs as STATS_TOP20 (total {tot:.2f}), so not issued as a second slip"
    if tot < target - 1e-9:
        why = "the leg cap was reached" if len(out) >= mx else "the story pool ran out"
        return out, f"{kind}: reached {tot:.2f} of {target:g} with {len(out)} legs ({why}); never padded"
    return out, ""


def total_odds(legs):
    p = 1.0
    for r in legs:
        p *= float(r["odds"])
    return p


def build_ko(chosen, kind, median, live, cfg=None, band=None):
    """MORNING_KO (kickoff at or before the median) / EVENING_KO (after), from the live chosen legs."""
    if median is None:
        return [], f"{kind}: no median kickoff (no analysed fixtures)"
    if not live:
        return [], f"{kind}: no story is live yet; never filled from the price"
    m, morning, mx = S6._ts(median), kind == "MORNING_KO", _mx(cfg)
    out = _ranked(chosen, lambda r: r.get("story") in live and r.get("ko")
                  and ((S6._ts(r["ko"]) <= m) == morning), band, mx, cfg)
    side = "at or before" if morning else "after"
    return out, S6._short(kind, out, mx, f"a chosen leg kicking off {side} the median {median}")
