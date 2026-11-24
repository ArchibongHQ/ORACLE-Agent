"""stats-v1 slip builders (plan PR 4): pure functions over the stats-story engine's chosen legs.

Input: the `chosen` leg of each fixture from tools.hfpts_stats_story.analyse_fixture (at most one per fixture, already
inside slips.band). `view` moves the stats chance into the v6 chance fields (p_win / p_notlose / p_push) so the v6 slip
maths and the renderer read the stats model, never the price, and puts the per-leg report in a `stats` sub-object.

Slips (owner decision 5; never padded, an empty slip carries its reason):
- STATS_BEST: every chosen leg of a live story, ranked by p_stats then delta_p; up to max_legs (Top 5 / Top 10 rungs).
- STATS_<STORY>: the chosen legs of one story, same order; up to max_legs. Built for every story; booked only when
  the story is in slips.stats.live_stories (the caller decides booking).
- MORNING_KO / EVENING_KO: STATS_BEST split at the median kickoff (at or before / after).
TOP39 stays the v6 price-only list (hfpts_slips_v6.build_top_price_only); the caller builds it.
"""
from __future__ import annotations

from tools import hfpts_slips_v6 as S6
from tools.hfpts_stats_story import STORIES, in_band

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
    out = _ranked(chosen, lambda r: r.get("story") in live, band, mx, cfg)
    return out, S6._short("Stats Best", out, mx, "a chosen in-band leg of a live story")


def build_story(chosen, story, cfg=None, band=None):
    """STATS_<STORY>: the chosen legs of one story (built whether or not the story is live)."""
    mx = _mx(cfg)
    out = _ranked(chosen, lambda r: r.get("story") == story, band, mx, cfg)
    if not out:
        return [], f"{KIND_OF[story]}: no fixture picked the {story} story today"
    return out, S6._short(KIND_OF[story], out, mx, f"a chosen {story} leg")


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
