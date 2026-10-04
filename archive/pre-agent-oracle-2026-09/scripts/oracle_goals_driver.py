"""Driver: run the ORACLE goals engine over the whole slate and emit results."""
import io, json, math, os, sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_lib2 import _num
from oracle_goals_run import FIX, PROF, OUT
from oracle_goals_market import (btts_market, corner_expectation, commentary_signals,
                                 model_btts, team_total_split)
from oracle_goals_model import enrich
from oracle_goals_build import build
from oracle_goals_flags import slate_percentiles
from oracle_goals_thresholds import (apply_recommendations, compute_thresholds,
                                     load_floor_updates, save as save_thresholds)


def move_tag(r):
    """Move tag relative to the market baseline (probability points)."""
    d25 = r["o25"] - r["mk_o25"]
    dwin = r["ao3_win"] - r["mk_win"]
    d = max(d25, dwin)
    tags = []
    if r["lam_mkt"] is None:
        return "new", d
    if abs(r["lam"] - 3.0) <= 0.30:
        tags.append("push-risk")
    attractive = r["mk_o25"] >= 60.0 or r["mk_win"] >= 50.0
    has_ev = any(v is not None and v > 0 for v in (r["ev_o15"], r["ev_o25"], r["ev_ao3"]))
    if d <= -5.0 and attractive:
        tags.insert(0, "trap")
    elif (r["lam_mkt"] - (r["profile"]["market_lam_raw"] or r["lam_mkt"])) >= 0.30 and d >= 2.0:
        tags.insert(0, "steam")
    elif d >= 3.0 and r["o25"] >= 62.0 and r["quality"] >= 0.5 and has_ev:
        tags.insert(0, "=core")
    elif d <= -2.0:
        tags.insert(0, "-%d" % round(abs(d25)))
    elif d >= 2.0:
        tags.insert(0, "+%d" % round(d25))
    if not tags:
        tags.append("held")
    return " / ".join(tags), d


def main():
    fixtures = json.load(io.open(FIX, encoding="utf-8"))
    lp = json.load(io.open(PROF, encoding="utf-8"))
    profile, slate = lp["profile"], {"lam": lp["slate_lam"], "share": lp["slate_share"], "k": lp["slate_k"]}

    sots = []
    for f in fixtures:
        pv = f["stats"].get("possessionValue") or {}
        vals = [_num((pv.get(s) or {}).get("shots_on_target_avg")) for s in ("home", "away")]
        vals = [v for v in vals if v is not None]
        if len(vals) == 2:
            sots.append(sum(vals) / 2.0)
    slate["sot_median"] = float(np.median(sots)) if sots else None
    print("slate median shots-on-target:", slate["sot_median"], "n:", len(sots))

    rows = []
    for f in fixtures:
        e = enrich(f)
        pr = profile.get(f["competition"]) or {"n": 1, "lam": slate["lam"], "share": slate["share"],
                                              "k": slate["k"], "ou25_obs": None, "ou35_obs": None,
                                              "btts_obs": None, "ou_samples": 0, "market_lam_raw": slate["lam"]}
        r = build(f, e, pr, slate)
        r["_f"], r["_e"], r["_p"] = f, e, pr
        rows.append(r)

    # ---- dynamic thresholds (directive: calibrate, never fixed) ----------
    slate.update(slate_percentiles(fixtures))
    thr = compute_thresholds(rows, profile, load_floor_updates())
    save_thresholds(thr)
    print(f"floors: O1.5 {thr['global']['o15']} / O2.5 {thr['global']['o25']} / "
          f"AO3win {thr['global']['ao3_win']}  (rolling_ok={thr['rolling_ok']}, "
          f"ci_widen={thr['ci_widen']})")

    # ---- level calibration: the team-rate model supplies the cross-section,
    #      the competition's own market supplies the level -------------------
    calib = {}
    sums = defaultdict(list)
    for r in rows:
        sums[r["competition"]].append((math.log(max(r["lam_model"], 0.05)), math.log(max(r["lam_mkt"], 0.05))))
    glob = [x for v in sums.values() for x in v]
    glob_c = float(np.mean([a - b for a, b in glob]))
    for name, v in sums.items():
        c = float(np.mean([a - b for a, b in v])) if len(v) >= 4 else glob_c
        # correction = exp(-c): lift the model to the competition's own market level
        calib[name] = float(min(0.30, max(-0.30, -c)))
    print(f"model level bias (ln units): {glob_c:+.4f}  -> slate lift x{math.exp(-glob_c):.4f}")
    rows = []
    for f in fixtures:
        e = enrich(f)
        pr = profile.get(f["competition"])
        cf = calib.get(f["competition"], -glob_c)
        # ---- market blocks that were not in the first pass ----------------
        lh_tt, la_tt, tot_tt, tt_info = team_total_split(f["odds"], e["k_mkt"] or slate["k"])
        bt_mkt = btts_market(f["odds"])
        r = build(f, e, pr, slate, calib=math.exp(cf), ci_widen=thr["ci_widen"])
        r["_f"] = f
        r["calib"] = round(cf, 4)
        r["tt_split"] = {"lam_h": round(lh_tt, 3) if lh_tt else None,
                         "lam_a": round(la_tt, 3) if la_tt else None,
                         "lam_total": round(tot_tt, 3) if tot_tt else None,
                         "p_home": round(tt_info["p_home"], 3) if tt_info else None,
                         "p_away": round(tt_info["p_away"], 3) if tt_info else None}
        r["btts_mkt"] = round(bt_mkt, 3) if bt_mkt else None
        if lh_tt and la_tt:
            r["btts_model"] = round(model_btts(lh_tt, la_tt, e["k_mkt"] or slate["k"]), 3)
        else:
            r["btts_model"] = None
        r["corners_exp"] = corner_expectation(f["stats"])
        r["commentary"] = commentary_signals(f)
        r["move"], r["delta"] = move_tag(r)
        rows.append(r)
    apply_recommendations(rows, thr)
    io.open(OUT, "w", encoding="utf-8").write(json.dumps(rows, indent=1))
    print("wrote", OUT, len(rows))

    g = thr["global"]
    q15 = [r for r in rows if r["o15"] >= g["o15"]]
    q25 = [r for r in rows if r["o25"] >= g["o25"]]
    qao = [r for r in rows if (r["ao3_win"] + r["ao3_push"]) >= 75.0]
    qtri = [r for r in rows if r["o15"] >= g["o15"] and r["o25"] >= g["o25"]
            and (r["ao3_win"] + r["ao3_push"]) >= 75.0]
    print(f"O1.5>=floor {g['o15']}: {len(q15)} | O2.5>=floor {g['o25']}: {len(q25)} | "
          f"AO3 W+P>=75: {len(qao)} | triple: {len(qtri)}")
    print("AO3 win>=75:", len([r for r in rows if r["ao3_win"] >= 75.0]))
    recs = [sum(1 for r in rows if (r.get("rec") or {}).get(k)) for k in ("o15", "o25", "ao3")]
    print(f"directive recs (edge>3pp & P>=floor & EV>0): O1.5 {recs[0]} | O2.5 {recs[1]} | AO3 {recs[2]}")
    for r in sorted(rows, key=lambda x: -x["lam"])[:8]:
        print(f"{r['lam']:.2f} {r['fixture'][:40]:42s} O15 {r['o15']:5.1f} O25 {r['o25']:5.1f} "
              f"W/P/L {r['ao3_win']:4.1f}/{r['ao3_push']:4.1f}/{r['ao3_loss']:4.1f} {r['move']}")


if __name__ == "__main__":
    main()
