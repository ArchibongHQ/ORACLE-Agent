
import math

import numpy as np

from oracle_goals_lib2 import _num


# ------------------------------------------------- market-derived home share
def devig_1x2(odds):
    d = odds.get("1x2") or {}
    try:
        h, dr, a = float(d["home"]), float(d["draw"]), float(d["away"])
    except (TypeError, ValueError, KeyError):
        return None
    if min(h, dr, a) <= 1.0:
        return None
    inv = np.array([1.0 / h, 1.0 / dr, 1.0 / a])
    return inv / inv.sum()


def supremacy(lam_total, p1x2, step=0.02):
    """Goal-difference split that reproduces the de-vigged 1X2 under two Poissons."""
    if p1x2 is None or lam_total is None or lam_total <= 0:
        return None
    n = 12
    k = np.arange(n + 1)
    grid = np.arange(-3.0, 3.0 + step / 2, step)
    best, bs = None, 1e9
    for s in grid:
        lh = max(0.05, (lam_total + s) / 2.0)
        la = max(0.05, (lam_total - s) / 2.0)
        ph = np.exp(-lh) * lh ** k / np.array([math.factorial(int(i)) for i in k])
        pa = np.exp(-la) * la ** k / np.array([math.factorial(int(i)) for i in k])
        m = np.outer(ph, pa)
        pw = np.tril(m, -1).sum()
        pd = np.trace(m)
        pl = np.triu(m, 1).sum()
        e = (pw - p1x2[0]) ** 2 + (pd - p1x2[1]) ** 2 + (pl - p1x2[2]) ** 2
        if e < bs:
            bs, best = e, s
    return best


# ------------------------------------------------------------ competition type
CUP_WORDS = ("cup", "trophy", "beker", "copa", "cupen", "playoff", "play-off",
             "qualif", "championship, playoffs", "knockout", "coupe", "pokal")
YOUTH_WORDS = ("u19", "u20", "u21", "u23", "u18", "u17", "youth", "next gen",
               "professional development")


def comp_type(comp):
    c = (comp or "").lower()
    cup = any(w in c for w in CUP_WORDS)
    youth = any(w in c for w in YOUTH_WORDS)
    women = ("women" in c) or c.endswith(" w") or " wfc" in c or "femin" in c
    return {"cup": cup, "youth": youth, "women": women}


def team_is_women(fx, side):
    nm = ((fx["stats"].get("teamProfiles") or {}).get(side) or {}).get("name") or ""
    full = fx["teams"].split(" v ")[0 if side == "home" else -1]
    blob = f"{nm} {full}".lower()
    return any(w in blob for w in ("women", " w ", "wfc", "(w)", "femin", "fem."))


def dead_rubber_or_sixpointer(fx):
    """Motivation proxy from the season table rows when the feed supplies them."""
    st = (fx["stats"].get("standings") or {})
    hs, as_ = st.get("home") or {}, st.get("away") or {}
    flags = {}
    played = _num(hs.get("played")) or 0
    if played < 5:
        return flags
    pts = [(_num(hs.get("points")) or 0), (_num(as_.get("points")) or 0)]
    pos = [(_num(hs.get("pos")), _num(as_.get("pos")))]
    if all(p is not None for p in pos[0]) and max(pos[0]) >= 18 and abs(pos[0][0] - pos[0][1]) <= 3:
        flags["relegation_battle"] = True
    if min(pts) and max(pts) - min(pts) >= 25:
        flags["mismatch"] = True
    if played >= 20 and min(pts) / (played * 3.0) < 0.20:
        flags["dead_rubber_risk"] = True
    return flags
