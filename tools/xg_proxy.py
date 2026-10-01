"""Apply the shot-less goals proxy (tools/out/xg_proxy_coeffs.json).

predict(team_gf, team_ga, opp_gf, opp_ga, venue) -> (xgf, xga) estimates.
Inputs are per-match GOALS averages (sidecar recentGoals), NOT xG — output
is a goals_proxy estimate, never real xG. Callers must tag src distinctly
(e.g. "gismo-proxy") so the funnel reports it separately.
"""
from __future__ import annotations

import json
from pathlib import Path

_COEFFS: dict | None = None


def load_coeffs(path: str | Path = "tools/out/xg_proxy_coeffs.json") -> dict:
    global _COEFFS
    if _COEFFS is None:
        _COEFFS = json.loads(Path(path).read_text(encoding="utf-8"))
    return _COEFFS


def predict(
    team_gf: float,
    team_ga: float,
    opp_gf: float,
    opp_ga: float,
    venue: str,
    coeffs: dict | None = None,
) -> tuple[float, float]:
    """Return (xgf, xga) proxy estimates for one side of a fixture."""
    c = coeffs or load_coeffs()
    ch = c["coef_home"] if venue == "home" else c["coef_away"]
    ca = c["coef_away"] if venue == "home" else c["coef_home"]
    feats = (team_gf, team_ga, opp_gf, opp_ga)
    xgf = ch["intercept"] + sum(ch[k] * v for k, v in zip(("own_gf", "own_ga", "opp_gf", "opp_ga"), feats))
    xga = ca["intercept"] + sum(ca[k] * v for k, v in zip(("own_gf", "own_ga", "opp_gf", "opp_ga"), (opp_gf, opp_ga, team_gf, team_ga)))
    return (round(max(0.05, xgf), 4), round(max(0.05, xga), 4))
