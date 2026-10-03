"""Independent lambda estimation + goals pricing for the ORACLE 2026-09-22 slate."""
import io, json, math, os, sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_lib import devig_over, fit_ladder, ladder_points, nb_probs, price_over
from oracle_goals_lib2 import observed_over, team_rates, weighted_rate, _num
from oracle_goals_lib3 import comp_type, dead_rubber_or_sixpointer, devig_1x2, supremacy, team_is_women

SHRINK_M = 5.0
FIX = r"C:\Users\HP PC\Documents\ORACLE\oracle_fixtures_2026_09_22.json"
PROF = r"C:\Users\HP PC\Documents\ORACLE\oracle_league_profile_2026_09_22.json"
OUT = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"


def shrunk_index(rate, ref, n):
    if rate is None or ref <= 0:
        return None, 0.0
    raw = rate / ref
    return (n * raw + SHRINK_M) / (n + SHRINK_M), n


def h2h_rates(fx):
    h = fx["stats"].get("h2h") or {}
    ms = h.get("matches") or []
    tot, n = 0, 0
    for m in ms:
        g, a = _num(m.get("home_goals")), _num(m.get("away_goals"))
        if g is None or a is None:
            continue
        tot += g + a
        n += 1
    return (tot / n if n else None), n
