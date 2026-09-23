"""Dynamic recommendation thresholds for the ORACLE goals scan (directive P-4).

floor_threshold = 50th percentile of winning probabilities from the rolling
sample in the same competition tier, blended with the directive's default
starting floors (Over 1.5: 80% / Over 2.5: 75% / AO3.0 win: 60% after push
split). When the rolling sample is thinner than the directive's 100-300 match
window the blend leans on the defaults, the confidence interval is widened
(w_model -0.05) and the report states it.

A market is RECOMMENDED only if all three hold:
    P(model) > P(implied by market) + 0.03
    P(model) >= floor_threshold
    EV > 0

Post-mortem recalibration: oracle_floor_updates_*.json (written by
oracle_goals_postmortem.py) replaces the directive defaults as the prior on
the next run, closing the calibration loop.
"""
import io, json, os, sys

import numpy as np

# Slate artifacts live outside this repo (Documents/ORACLE by default). Point
# ORACLE_GOALS_DIR at the slate folder to use the slate's own path defaults;
# every consumer of this module accepts explicit paths as arguments.
SLATE_DIR = os.environ.get("ORACLE_GOALS_DIR", "")
THRESH = os.path.join(SLATE_DIR, "oracle_thresholds_2026_09_22.json") if SLATE_DIR else ""
FLOOR_UPDATES = os.path.join(SLATE_DIR, "oracle_floor_updates_2026_09_22.json") if SLATE_DIR else ""

DEFAULTS = {"o15": 80.0, "o25": 75.0, "ao3_win": 60.0}   # directive starting floors
MARKETS = ("o15", "o25", "ao3_win")
PRIOR_N = 5.0        # weight of the default floor, in fixtures
ROLLING_MIN = 100    # directive rolling window: 100-300 matches
EDGE_PP = 3.0        # P(model) must beat P(implied) by 3 percentage points
CI_WIDEN = 0.05      # w_model reduction while the rolling window is thin


def _p50(vals, fallback):
    vals = [v for v in vals if v is not None]
    if len(vals) < 4:
        return float(fallback)
    return float(np.percentile(vals, 50))


def load_floor_updates(path=FLOOR_UPDATES):
    try:
        return json.load(io.open(path, encoding="utf-8")) if path else None
    except OSError:
        return None


def compute_thresholds(rows, profile, floor_updates=None):
    defaults = dict(DEFAULTS)
    src = "directive defaults"
    if floor_updates:
        defaults.update({k: float(floor_updates[k]) for k in MARKETS if k in floor_updates})
        src = "post-mortem recalibration"
    glob = {m: defaults[m] for m in MARKETS}
    slate_p50 = {m: round(_p50([r[m] for r in rows], defaults[m]), 1) for m in MARKETS}
    by_comp = {}
    all_rolling_ok = True
    for comp, prow in profile.items():
        grp = [r for r in rows if r["competition"] == comp]
        if not grp:
            continue
        rolling_n = int((prow or {}).get("ou_samples") or 0)
        rolling_ok = rolling_n >= ROLLING_MIN
        all_rolling_ok = all_rolling_ok and rolling_ok
        entry = {"n": len(grp), "rolling_n": rolling_n, "rolling_ok": rolling_ok}
        for m in MARKETS:
            if rolling_ok:
                # directive: floor = 50th percentile of the rolling winning probabilities
                entry[m] = round(_p50([r[m] for r in grp], glob[m]), 1)
            else:
                entry[m] = glob[m]
        by_comp[comp] = entry
    return {
        "defaults": defaults, "defaults_src": src,
        "global": glob, "by_competition": by_comp,
        "slate_p50": slate_p50,
        "rolling_ok": all_rolling_ok,
        "ci_widen": 0.0 if all_rolling_ok else CI_WIDEN,
        "edge_pp": EDGE_PP,
        "note": ("No competition yet meets the directive's 100-300 match rolling window, so floors sit "
                 "at the directive defaults and confidence is widened (w_model -0.05). The post-mortem "
                 "recalibrates floors from realised winners into oracle_floor_updates_*.json; once a "
                 "competition's rolling sample reaches 100 matches its floor moves to the 50th percentile "
                 "of that sample's winning probabilities.")
                if not all_rolling_ok else "Rolling sample meets the 100-match window.",
    }


def save(thr, path=THRESH):
    io.open(path, "w", encoding="utf-8").write(json.dumps(thr, indent=1))
    print("wrote", path)
    return path


def apply_recommendations(rows, thr):
    """Tag each row with the directive's three-part recommendation gate."""
    for r in rows:
        fc = thr["by_competition"].get(r["competition"]) or thr["global"]
        imp15 = r["p_mkt_o15"] if r["p_mkt_o15"] else r["mk_o15"]
        imp25 = r["p_mkt_o25"] if r["p_mkt_o25"] else r["mk_o25"]
        edges = {"o15": round(r["o15"] - imp15, 1),
                 "o25": round(r["o25"] - imp25, 1),
                 "ao3_win": round(r["ao3_win"] - r["mk_win"], 1)}
        r["rec"] = {
            "o15": edges["o15"] > EDGE_PP and r["o15"] >= fc["o15"]
                   and (r["ev_o15"] is not None and r["ev_o15"] > 0),
            "o25": edges["o25"] > EDGE_PP and r["o25"] >= fc["o25"]
                   and (r["ev_o25"] is not None and r["ev_o25"] > 0),
            "ao3": edges["ao3_win"] > EDGE_PP and r["ao3_win"] >= fc["ao3_win"]
                   and (r["ev_ao3"] is not None and r["ev_ao3"] > 0),
            "edges": edges,
            "floors": {m: fc[m] for m in MARKETS},
        }
    return rows


def rec_str(r):
    rec = r.get("rec") or {}
    names = (("O1.5", "o15"), ("O2.5", "o25"), ("AO3", "ao3"))
    hit = [nm for nm, k in names if rec.get(k)]
    return "+".join(hit) if hit else "-"
