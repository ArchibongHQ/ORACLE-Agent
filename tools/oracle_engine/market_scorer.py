"""[2026-10-09 W2] Scoreline grid, market probabilities and fair prices (spec §4-§5).

Plain English: for each family's expected goals this builds the table of every
score from 0-0 to 10-10 (the "grid"), reads each market's win / refund chance
off it, and compares that with the bookmaker's price after the margin is taken
out (the "fair" probability). Every selectable market of the method universe
(spec §4.8) is scored here, in the spec's canonical order, which is also the
final within-fixture tie-break.

Arithmetic mirrors ``session_scripts/myindep.py`` op for op (numpy masks,
``tril``/``triu``/``trace``) so the reference profile reproduces
``myindep.json`` exactly; see ``ORACLE_METHOD.md`` §11.6.
"""
from __future__ import annotations

import math
import re
import sys

import numpy as np

from . import market_promotion as MP
from .directive import METHOD_PARAMS
from .source_families import RECENT, RESULTS_ONLY, SEASON, independent_sources, num, recent_rows
from .source_families import scored_rate as _scored_rate
from .source_families import season_recent_gap as _season_recent_gap

_G = METHOD_PARAMS["grid"]
_GATES = METHOD_PARAMS["gates"]
_CORN = METHOD_PARAMS["corners"]
#: §23 (2026-10-15.1): the live profile never builds AH rungs or the single
#: ``cor75`` row, so ``_LADDER`` / the corners line read ``reference_profile.*``
#: only (the top-level ``ah_ladder`` / ``corners.line`` keys are deleted;
#: import must never fail). Reference behaviour is unchanged (it hard-codes
#: rungs 1/-1 and never scores corners).
_REF_PROFILE = METHOD_PARAMS.get("reference_profile") or {}
_LADDER = _REF_PROFILE.get("ah_ladder") or {"min": -2.5, "max": 2.5}
try:
    _CORN_LINE_REF = float(_REF_PROFILE.get("corners_line", 7.5))
except (TypeError, ValueError):
    _CORN_LINE_REF = 7.5
_BLEND = METHOD_PARAMS["families"]["season_ou_rate_blend"]
EPS = 1e-9


# ── WP5 goal-slip gates (normative-only; reference profile never calls these) ─
_CUP_PATTERN = (METHOD_PARAMS.get("senior", {}).get("cup_pattern")
                or "cup|copa|trophy|shield")
try:
    _CUP_RE = re.compile(_CUP_PATTERN, re.IGNORECASE)
except re.error:  # pragma: no cover - invalid params pattern falls back to the default
    _CUP_RE = re.compile(r"cup|copa|trophy|shield", re.IGNORECASE)


def is_cup_fixture(league) -> bool:
    """WP5 (a): True when the league name matches ``senior.cup_pattern`` (case-insensitive,
    same technique as the thin-league regex). Cup fixtures are ineligible for the goal
    slips (OVER15 / GOALS_FAV / GOALRICH / GOALS) but stay eligible elsewhere."""
    return bool(_CUP_RE.search(str(league or "")))


def _over35_cfg() -> dict:
    cfg = METHOD_PARAMS.get("gates", {}).get("over35_asymmetric") or {}
    return cfg if isinstance(cfg, dict) else {}


def over35_asymmetry_ok(ev: dict, events) -> bool:
    """WP5 (b): Over 3.5 asymmetric gate (normative-only, display-only refusal).

    ``ou_o35`` ships only when, within the SAME ``leagueId`` group with ``>= min_teams``
    (default 6) distinct teams having standings (played/gf/ga), the home side's attack
    (goals scored per game ``gf/played``) ranks <= 3 AND the away side's defence (goals
    conceded per game ``ga/played``) ranks in the bottom 3 (``>= n-2`` 1-indexed).
    Anything else (missing leagueId/standings, short group, ranks miss) returns False
    (refused with reason NO_ASYMMETRY; the candidate stays scored for closest/NO-BET
    reporting). Gate off (``enabled: false``) returns True."""
    if not _over35_cfg().get("enabled", True):
        return True
    try:
        min_teams = int(_over35_cfg().get("min_teams", 6))
    except (TypeError, ValueError):
        min_teams = 6
    lid = (ev or {}).get("leagueId")
    if not lid:
        return False
    teams: dict[str, tuple[float, float]] = {}
    for e in events or []:
        if (e or {}).get("leagueId") != lid:
            continue
        for side, name_key in (("home", "home"), ("away", "away")):
            team = str((e or {}).get(name_key) or "").strip().lower()
            if not team:
                continue
            if team in teams:
                continue
            st = (((e or {}).get("stats") or {}).get("standings") or {}).get(side) or {}
            played, gf, ga = num(st.get("played")), num(st.get("gf")), num(st.get("ga"))
            if played is None or gf is None or ga is None or played <= 0:
                continue
            teams[team] = (gf / played, ga / played)
    n = len(teams)
    if n < min_teams:
        return False
    home = str((ev or {}).get("home") or "").strip().lower()
    away = str((ev or {}).get("away") or "").strip().lower()
    if home not in teams or away not in teams:
        return False
    attack = sorted(teams.items(), key=lambda kv: (-kv[1][0], kv[0]))
    attack_rank = next(i for i, (t, _) in enumerate(attack) if t == home) + 1
    defence = sorted(teams.items(), key=lambda kv: (kv[1][1], kv[0]))
    defence_rank = next(i for i, (t, _) in enumerate(defence) if t == away) + 1
    return attack_rank <= 3 and defence_rank >= n - 2


# ── WP3 goals-consistency screen (normative-only; reference profile never calls these) ─
#: Reason codes travelling on refused goals candidates (closest/NO-BET
#: reporting, never silent): CONSISTENCY = the backed side(s) do not score /
#: concede like an Over needs; SLUMP = the false-unders guard fired.
CONSISTENCY = "CONSISTENCY"
SLUMP = "SLUMP"
#: §4.10 market ids judged by the screen; every other candidate passes through untouched.
_WP3_GATED_IDS = frozenset(("tth_o15", "tta_o15", "ou_o25", "ou_o35", "ou_u35", "ou_u45"))


def _gc_cfg() -> dict:
    cfg = METHOD_PARAMS.get("goals_consistency") or {}
    if not isinstance(cfg, dict):
        return {"scored_min": 3, "concede_min": 3, "window_n": 5, "slump_gap": 0.8}
    return {"scored_min": int(cfg.get("scored_min", 3)), "concede_min": int(cfg.get("concede_min", 3)),
            "window_n": int(cfg.get("window_n", 5)), "slump_gap": float(cfg.get("slump_gap", 0.8))}


def _gc_sides(ev: dict, window: int) -> tuple[list, list]:
    """``(home_rows, away_rows)``: first-``window`` recent rows per side."""
    return list(recent_rows(ev, "home"))[:window], list(recent_rows(ev, "away"))[:window]


def _gc_short(ev: dict, window: int) -> bool:
    """Missing/short-data na gate: either side has fewer than
    ``minimums.recent_records_min`` (4) recent rows -> every WP3 gate passes through."""
    try:
        rmin = int((METHOD_PARAMS.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError):
        rmin = 4
    rh, ra = _gc_sides(ev, window)
    return len(rh) < rmin or len(ra) < rmin


def team_o15_ok(ev: dict, side: str) -> bool:
    """WP3 rule 1: the backed side scored 2+ in >= scored_min of its last window_n
    games AT ITS VENUE (home team's home rows / away team's away rows), strictly
    venue-split. Short data (<4 rows a side) or no venue-split rows at all = na (True)."""
    cfg = _gc_cfg()
    rh, ra = _gc_sides(ev, cfg["window_n"])
    if _gc_short(ev, cfg["window_n"]):
        return True
    rows = rh if side == "home" else ra
    venue_rows = [m for m in rows if (m or {}).get("venue") == side]
    if not venue_rows:
        return True
    hits = sum(1 for m in venue_rows if (num(m.get("gf")) or 0) >= 2)
    return hits >= cfg["scored_min"]


def match_scored_ok(ev: dict) -> bool:
    """WP3 rule 2: both teams' scored-rate (gf>=1 over last-window_n, all venues)
    >= scored_min/window_n (3/5 = 60%). Short data = na (True)."""
    cfg = _gc_cfg()
    if _gc_short(ev, cfg["window_n"]):
        return True
    bar = cfg["scored_min"] / cfg["window_n"]
    rh, ra = _gc_sides(ev, cfg["window_n"])
    for rows in (rh, ra):
        rate = _scored_rate(rows, cfg["window_n"])
        if rate is not None and rate < bar:
            return False
    return True


def match_concede_ok(ev: dict) -> bool:
    """WP3 rule 3 (miser-veto): an Over 2.5 needs at least one side that concedes
    regularly (ga>=1 in >= concede_min of last-window_n). Refused (False) only when
    BOTH sides conceded in fewer than concede_min (both rates <= 40% at 3-of-5).
    Short data = na (True)."""
    cfg = _gc_cfg()
    if _gc_short(ev, cfg["window_n"]):
        return True
    rh, ra = _gc_sides(ev, cfg["window_n"])
    regular = []
    for rows in (rh, ra):
        n = sum(1 for m in rows if (num(m.get("ga")) or 0) >= 1)
        regular.append(n >= cfg["concede_min"])
    return any(regular)


def match_over_ok(ev: dict) -> bool:
    """WP3 rules 2+3 for ou_o25/ou_o35: both Scoring (rule 2) and concession (rule 3) hold."""
    return match_scored_ok(ev) and match_concede_ok(ev)


def slump_fires(ev: dict) -> bool:
    """WP3 rule 4 (false-unders guard): pooled season goals/game exceeds pooled
    recent goals/game by more than slump_gap -> the fixture's shippable Unders
    (ou_u35/ou_u45) are vetoed and the Over ranks first instead. Short data or
    missing standings = na (False, never vetoes)."""
    cfg = _gc_cfg()
    if _gc_short(ev, cfg["window_n"]):
        return False
    gap = _season_recent_gap(ev, cfg["window_n"])
    return gap is not None and gap > cfg["slump_gap"]


def goals_consistency_ok(ev: dict, market_id: str) -> tuple[bool, str | None]:
    """``(ok, reason)`` for one market id: CONSISTENCY (rules 1-3) or SLUMP (rule 4),
    else ``(True, None)`` (pass-through for ungated ids and short data)."""
    if market_id in ("tth_o15", "tta_o15"):
        ok = team_o15_ok(ev, "home" if market_id == "tth_o15" else "away")
        return (ok, None if ok else CONSISTENCY)
    if market_id in ("ou_o25", "ou_o35"):
        ok = match_over_ok(ev)
        return (ok, None if ok else CONSISTENCY)
    if market_id in ("ou_u35", "ou_u45"):
        veto = slump_fires(ev)
        return (not veto, SLUMP if veto else None)
    return True, None


# ── WP4+WP7 away-side special bars (normative-only; reference profile never calls these) ─
#: Reason codes travelling on refused away-side candidates (closest/NO-BET
#: reporting, never silent): AWAY_FORM = an away Over 1.5/2.5 without the away
#: scoring form, the vote edge, or the price bar; DNB_HOME_FORM = an away DNB
#: without Table agreement or against a home side that recently won;
#: H2_UNDERDOG = a Double Chance leg on the underdog side without the vote edge.
AWAY_FORM = "AWAY_FORM"
DNB_HOME_FORM = "DNB_HOME_FORM"
H2_UNDERDOG = "H2_UNDERDOG"
#: §4.11 market ids judged by the away-Over bar; every other candidate passes through untouched.
_WP4_GATED_IDS = frozenset(("tta_o15", "tta_o25"))
#: §8.4 market ids judged by the 2H/DC underdog bar (full-time DC + 2nd-half DC).
_WP7_H2_IDS = frozenset(("shdc_1x", "shdc_x2", "shdc_12", "dc_12", "dc_1x", "dc_x2"))


def _tg_cfg() -> dict:
    cfg = METHOD_PARAMS.get("team_gates") or {}
    if not isinstance(cfg, dict):
        cfg = {}
    def _num(key, default):
        try:
            return float(cfg.get(key, default))
        except (TypeError, ValueError):
            return float(default)
    try:
        winless_n = int(cfg.get("dnb_away_home_winless_n", 3))
    except (TypeError, ValueError):
        winless_n = 3
    return {"away_over_min_scored": int(_num("away_over_min_scored", 3)),
            "away_over_min_edge": _num("away_over_min_edge", 0.05),
            "dnb_away_table_agree": bool(cfg.get("dnb_away_table_agree", True)),
            "dnb_away_home_winless_n": winless_n,
            "h2_underdog_min_edge": _num("h2_underdog_min_edge", 0.05)}


def _tg_short(ev: dict) -> bool:
    """Missing/short-data na gate: either side has fewer than
    ``minimums.recent_records_min`` (4) recent rows -> every WP4/WP7 gate passes through."""
    try:
        rmin = int((METHOD_PARAMS.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError):
        rmin = 4
    rh = list(recent_rows(ev, "home"))[:5]
    ra = list(recent_rows(ev, "away"))[:5]
    return len(rh) < rmin or len(ra) < rmin


def away_over_form_ok(ev: dict) -> bool:
    """WP4 form leg: the away side scored 2+ in >= ``away_over_min_scored`` (3) of
    its last-5 AWAY-venue rows (``recent_rows(ev, "away")[:5]`` filtered to
    ``venue == "away"``). Short data (<4 rows a side) or no away-venue rows at
    all = na (True). A row with a missing score counts as a miss, never a pass."""
    cfg = _tg_cfg()
    if _tg_short(ev):
        return True
    venue_rows = [m for m in list(recent_rows(ev, "away"))[:5] if (m or {}).get("venue") == "away"]
    if not venue_rows:
        return True
    hits = sum(1 for m in venue_rows if (num(m.get("gf")) or 0) >= 2)
    return hits >= cfg["away_over_min_scored"]


def away_over_ok(ev: dict, market_id: str, edge_vote: float | None = None,
                 odds: float | None = None) -> tuple[bool, str | None]:
    """WP4 full bar for ``tta_o15`` / ``tta_o25``: away scoring form (§4.11 leg 1)
    AND vote edge ``edge_vote >= away_over_min_edge`` (0.05), else
    ``(False, AWAY_FORM)``. §23 (2026-10-15.1): price rule 3
    (``odds <= away_over_odds_max`` 2.20) is dropped — the ``odds`` argument is
    accepted for call-site compatibility but ignored. Ungated ids (home Overs
    and everything else) and short data pass through ``(True, None)``.
    A missing edge/table verdict never meets the bar (fail, not na)."""
    if market_id not in _WP4_GATED_IDS:
        return True, None
    if _tg_short(ev):
        return True, None
    cfg = _tg_cfg()
    if not away_over_form_ok(ev):
        return False, AWAY_FORM
    if edge_vote is None or not (edge_vote >= cfg["away_over_min_edge"]):
        return False, AWAY_FORM
    return True, None


def dnb_home_winless_ok(ev: dict) -> bool:
    """WP7 home-low-block read: the home side is winless (no row with ``gf > ga``)
    across its last ``dnb_away_home_winless_n`` (3) recent rows, any venue or
    competition. Short data (<4 rows a side) = na (True). A row with a missing
    score cannot prove a win, so it counts as winless-continuing, never as a win."""
    cfg = _tg_cfg()
    if _tg_short(ev):
        return True
    rows = list(recent_rows(ev, "home"))[:max(cfg["dnb_away_home_winless_n"], 0)]
    for m in rows:
        gf, ga = num((m or {}).get("gf")), num((m or {}).get("ga"))
        if gf is not None and ga is not None and gf > ga:
            return False
    return True


def dnb_away_ok(ev: dict, market_id: str, table_green: bool | None = None) -> tuple[bool, str | None]:
    """WP7 away-DNB bar for ``dnb_a``: the Table family is green on the fixture
    (when ``dnb_away_table_agree``) AND the home side is winless (§8.4 leg 2),
    else ``(False, DNB_HOME_FORM)``. Any other market id and short data pass
    through ``(True, None)``. A missing/False Table verdict never meets the bar."""
    if market_id != "dnb_a":
        return True, None
    if _tg_short(ev):
        return True, None
    cfg = _tg_cfg()
    if cfg["dnb_away_table_agree"] and not table_green:
        return False, DNB_HOME_FORM
    if not dnb_home_winless_ok(ev):
        return False, DNB_HOME_FORM
    return True, None


def h2_underdog_ok(market_id: str, fair: float | None = None,
                   edge_vote: float | None = None) -> tuple[bool, str | None]:
    """WP7 2H/DC underdog bar: a Double Chance leg on the underdog side (one of
    ``shdc_1x`` / ``shdc_x2`` / ``shdc_12`` / ``dc_12`` / ``dc_1x`` / ``dc_x2``
    with ``fair < 0.5``) needs vote edge ``>= h2_underdog_min_edge`` (0.05),
    else ``(False, H2_UNDERDOG)``. Favourite-side legs (``fair >= 0.5``),
    unevaluable fair (None), and every other market id pass through ``(True,
    None)``. A missing edge on a gated underdog leg never meets the bar."""
    if market_id not in _WP7_H2_IDS:
        return True, None
    if fair is None or not (fair < 0.5):
        return True, None
    cfg = _tg_cfg()
    if edge_vote is None or not (edge_vote >= cfg["h2_underdog_min_edge"]):
        return False, H2_UNDERDOG
    return True, None


def team_gate_ok(ev: dict, market_id: str | None, *, edge_vote: float | None = None,
                 odds: float | None = None, fair: float | None = None,
                 table_green: bool | None = None) -> tuple[bool, str | None]:
    """WP4+WP7 dispatcher: ``(ok, reason)`` for one market id, first failing bar
    wins (away-Over, then away-DNB, then 2H/DC underdog), else ``(True, None)``
    (pass-through for ungated ids, favourite-side legs and short data)."""
    ok, reason = away_over_ok(ev, market_id or "", edge_vote, odds)
    if not ok:
        return ok, reason
    ok, reason = dnb_away_ok(ev, market_id or "", table_green)
    if not ok:
        return ok, reason
    return h2_underdog_ok(market_id or "", fair, edge_vote)

N = _G["max_goals"] + 1
KS = np.arange(N)
LGF = np.array([math.lgamma(k + 1) for k in KS])
TOT = np.add.outer(KS, KS)
DIF = np.subtract.outer(KS, KS)


# ── grid (spec §4.1-§4.2, §16.7) ─────────────────────────────────────────────
_MASKS: dict[int, tuple] = {N: (KS, TOT, DIF)}


def masks(g) -> tuple:
    """``(KS, TOT, DIF)`` for a square grid of any size. The 11x11 full-time grid
    reads the module arrays (bit-identical to the reference); the §16.7
    convolved grid is (2M+1) x (2M+1)."""
    n = g.shape[0]
    m = _MASKS.get(n)
    if m is None:
        ks = np.arange(n)
        m = _MASKS[n] = (ks, np.add.outer(ks, ks), np.subtract.outer(ks, ks))
    return m


def pois(lam):
    lam = max(lam, 1e-6)
    return np.exp(-lam + KS * math.log(lam) - LGF)


def grid(lh, la, rho):
    g = np.outer(pois(lh), pois(la))
    g[0, 0] *= 1 - lh * la * rho
    g[0, 1] *= 1 + lh * rho
    g[1, 0] *= 1 + la * rho
    g[1, 1] *= 1 - rho
    return g / g.sum()


_CONV_N = 2 * N - 1
_A, _B = KS[:, None, None, None], KS[None, :, None, None]
_C, _D = KS[None, None, :, None], KS[None, None, None, :]
#: flat (i, j) cell of every (a, b, c, d) pair: i = a + c, j = b + d.
_CONV_IDX = ((_A + _C) * _CONV_N + (_B + _D)).ravel()


def convolve_halves(F, S):
    """§16.7: ``G(i, j) = sum_{a,b} F(a, b) * S(i - a, j - b)`` over the full
    (2M+1) x (2M+1) support (no truncation, so G sums to exactly the product of
    the half masses = 1 and its half marginals are F's and S's)."""
    w = np.multiply.outer(F, S).ravel()          # index order (a, b, c, d)
    return np.bincount(_CONV_IDX, weights=w, minlength=_CONV_N * _CONV_N).reshape(_CONV_N, _CONV_N)


def family_grids(lh, la, rho, sh, coherent: bool = False):
    """(full time, first half, second half) grids for one family. ``coherent``
    (§16.7, normative) makes full time the convolution of the two halves."""
    F, S = grid(lh * sh, la * sh, rho), grid(lh * (1 - sh), la * (1 - sh), rho)
    return (convolve_halves(F, S) if coherent else grid(lh, la, rho)), F, S


def p_side(g, side):
    return np.tril(g, -1).sum() if side == "home" else np.triu(g, 1).sum()


# ── event functions (spec §4.3-§4.5): fn(G, F, S) -> (W, Q) ──────────────────
def _over(L):
    whole = L == int(L)

    def fn(g, F, S):
        tot = masks(g)[1]
        return g[tot > L].sum(), g[tot == L].sum() if whole else 0.0
    return fn


def _under(L):
    whole = L == int(L)

    def fn(g, F, S):
        tot = masks(g)[1]
        return g[tot < L].sum(), g[tot == L].sum() if whole else 0.0
    return fn


def _fh_over05(g, F, S):
    """WP1 first-half Over 0.5: ``1 - P(F scoreless)`` off the F grid (Q = 0)."""
    tot = masks(F)[1]
    return F[tot > 0.5].sum(), 0.0


def _team_over(side, L):
    ax = 1 if side == "home" else 0          # home goals are rows (i), away columns (j)
    return lambda g, F, S: (g.sum(axis=ax)[masks(g)[0] > L].sum(), 0.0)


def _team_under(side, L):
    ax = 1 if side == "home" else 0
    return lambda g, F, S: (g.sum(axis=ax)[masks(g)[0] < L].sum(), 0.0)


def _ah_whole(g, side, h):
    """W, Q for ``side`` receiving handicap ``h`` (whole or half line)."""
    dif = masks(g)[2]
    adj = (dif + h) if side == "home" else (-dif + h)
    return g[adj > EPS].sum(), g[abs(adj) <= EPS].sum()


def ah_wq(g, side, h):
    """Any line; a quarter line splits the stake at h -/+ 0.25 (spec §4.4)."""
    if abs((abs(h) % 0.5) - 0.25) < EPS:
        w1, q1 = _ah_whole(g, side, h - 0.25)
        w2, q2 = _ah_whole(g, side, h + 0.25)
        return (w1 + w2) / 2, (q1 + q2) / 2
    return _ah_whole(g, side, h)


def _hoo(g, F, S):
    _, tot, dif = masks(g)
    return p_side(g, "home") + g[(tot > 2.5) & (dif <= 0)].sum(), 0


def _aoo(g, F, S):
    _, tot, dif = masks(g)
    return p_side(g, "away") + g[(tot > 2.5) & (dif >= 0)].sum(), 0


def _doo(g, F, S):
    _, tot, dif = masks(g)
    return np.trace(g) + g[(tot > 2.5) & (dif != 0)].sum(), 0


def _no_of(fn):
    return lambda g, F, S: (1 - fn(g, F, S)[0], 0)


_BTTS_YES = lambda g, F, S: (g[1:, 1:].sum(), 0)  # noqa: E731

#: §16.4 recalibration class "H": markets read off the half grids (half-time /
#: 2nd-half markets). Every other row keeps its §3.10 class (R / G / C).
#:
#: [2026-10-23 gate §8, WP1 landed] `fh_o05` (1st Half - Over/Under Over 0.5) is
#: class H, not G: its settlement reads the F grid (`_fh_over05` above, spec §4.8
#: row 33 declared H) and WP1 (METHOD_VERSION 2026-10-13.1) moved it on the
#: verifier while the engine kept the G curve — the only divergence the parity
#: harness found, on exactly 106 candidates (`p_vote`, and with it `edge`).
HALF_MARKET_IDS = frozenset(("weh_h", "weh_a", "bhu15_no", "sh_d", "shdc_12", "shdc_1x", "shdc_x2",
                             "fh_o05"))



def recal_class(market_id: str, cls: str) -> str:
    return "H" if market_id in HALF_MARKET_IDS else cls

# ── the universe (spec §4.8), canonical order ────────────────────────────────
#: (id, cat, side, class, (feed name, specifier, selection, partner|3WAY|DC), fn, goal-bounds alt)
_REF_ROWS: list[tuple] = []
for _L in (1.5, 2.0, 2.5, 3.0):
    _ls = f"{_L:g}"
    _REF_ROWS.append((f"ou_o{_ls.replace('.', '')}", "Over/Under", f"Over {_ls}", "G",
                      ("Over/Under", f"total={_ls}", f"Over {_ls}", f"Under {_ls}"), _over(_L),
                      {1.5: ("Goal Bounds", "", "2-5+", "0-1"),
                       2.5: ("Goal Bounds", "", "3-5+", "0-2")}.get(_L)))
_REF_ROWS += [
    ("orh25", "Home Team Or Over", "Home or Over 2.5", "G", ("Home Team Or Over X.5", "total=2.5", "Yes", "No"), _hoo, None),
    ("ora25", "Away Team Or Over", "Away or Over 2.5", "G", ("Away Team Or Over X.5", "total=2.5", "Yes", "No"), _aoo, None),
    ("weh_h", "Home To Win Either Half", "Yes", "R", ("Home To Win Either Half", "", "Yes", "No"),
     lambda g, F, S: (1 - (1 - p_side(F, "home")) * (1 - p_side(S, "home")), 0), None),
    ("weh_a", "Away To Win Either Half", "Yes", "R", ("Away To Win Either Half", "", "Yes", "No"),
     lambda g, F, S: (1 - (1 - p_side(F, "away")) * (1 - p_side(S, "away")), 0), None),
    ("bhu15_no", "Both Halves Under 1.5", "No", "G", ("Both Halves Under X.5", "total=1.5", "No", "Yes"),
     lambda g, F, S: (1 - F[masks(F)[1] <= 1].sum() * S[masks(S)[1] <= 1].sum(), 0), None),
    ("dnb_h", "Draw No Bet", "Home", "R", ("Draw No Bet", "", "Home", "Away"),
     lambda g, F, S: (p_side(g, "home"), np.trace(g)), None),
    ("dnb_a", "Draw No Bet", "Away", "R", ("Draw No Bet", "", "Away", "Home"),
     lambda g, F, S: (p_side(g, "away"), np.trace(g)), None),
    ("x12_h", "1X2", "Home", "R", ("1X2", "", "Home", "3WAY"), lambda g, F, S: (p_side(g, "home"), 0), None),
    ("x12_d", "1X2", "Draw", "R", ("1X2", "", "Draw", "3WAY"), lambda g, F, S: (np.trace(g), 0), None),
    ("dc_1x", "Double Chance", "Home or Draw", "R", ("Double Chance", "", "Home or Draw", "DC"),
     lambda g, F, S: (1 - p_side(g, "away"), 0), None),
    ("dc_x2", "Double Chance", "Draw or Away", "R", ("Double Chance", "", "Draw or Away", "DC"),
     lambda g, F, S: (1 - p_side(g, "home"), 0), None),
    ("dc_12", "Double Chance", "Home or Away", "R", ("Double Chance", "", "Home or Away", "DC"),
     lambda g, F, S: (1 - np.trace(g), 0), None),
    ("sh_d", "2nd Half - 1X2", "Draw", "R", ("2nd Half - 1X2", "", "Draw", "3WAY"),
     lambda g, F, S: (np.trace(S), 0), None),
    ("shdc_12", "2nd Half - Double Chance", "Home or Away", "R", ("2nd Half - Double Chance", "", "Home or Away", "DC"),
     lambda g, F, S: (1 - np.trace(S), 0), None),
]
_EXTRA_ROWS: list[tuple] = [
    ("ou_o35", "Over/Under", "Over 3.5", "G", ("Over/Under", "total=3.5", "Over 3.5", "Under 3.5"), _over(3.5), None),
    ("shdc_1x", "2nd Half - Double Chance", "Home or Draw", "R", ("2nd Half - Double Chance", "", "Home or Draw", "DC"),
     lambda g, F, S: (1 - p_side(S, "away"), 0), None),
    ("shdc_x2", "2nd Half - Double Chance", "Draw or Away", "R", ("2nd Half - Double Chance", "", "Draw or Away", "DC"),
     lambda g, F, S: (1 - p_side(S, "home"), 0), None),
]
#: WP1 Goal Bounds equivalents for the team-total Overs (the match bands 2-5+ /
#: 3-5+ already live on the ou_o15 / ou_o25 rows above; o35 has no equivalent:
#: home/away bands are 1-3+ (= Over 0.5), 2-3+ (= Over 1.5), 3+ (= Over 2.5)).
_GB_TEAM_OVER = {1.5: ("2-3+", "0-1"), 2.5: ("3+", "0-2")}
for _side, _cat in (("home", "Home O/U"), ("away", "Away O/U")):
    for _L in (1.5, 2.5, 3.5):
        _gb = None
        if _L in _GB_TEAM_OVER:
            _gsel, _gpart = _GB_TEAM_OVER[_L]
            _gb = (f"Goal Bounds - {_side.title()}", "", _gsel, _gpart)
        _EXTRA_ROWS.append((f"tt{_side[0]}_o{_L:g}".replace(".", ""), _cat, f"Over {_L:g}", "G",
                            (_cat, f"total={_L:g}", f"Over {_L:g}", f"Under {_L:g}"), _team_over(_side, _L), _gb))
_EXTRA_ROWS += [
    ("tth_o05", "Home O/U", "Over 0.5", "G", ("Home O/U", "total=0.5", "Over 0.5", "Under 0.5"),
     _team_over("home", 0.5), ("Goal Bounds - Home", "", "1-3+", "0")),
    ("tta_o05", "Away O/U", "Over 0.5", "G", ("Away O/U", "total=0.5", "Over 0.5", "Under 0.5"),
     _team_over("away", 0.5), ("Goal Bounds - Away", "", "1-3+", "0")),
    #: §23 (2026-10-15.1) row 14: BTTS Yes = both teams score, i.e.
    #: ``g[1:, 1:].sum()`` on the coherent half-convolved grid (Q = 0).
    ("btts_yes", "GG/NG", "Yes", "G", ("GG/NG", "", "Yes", "No"), _BTTS_YES, None),
]
CORNERS_ROW = ("cor75", "Corners - Over/Under", f"Over {_CORN_LINE_REF:g}", "C",
               ("Corners - Over/Under", f"total={_CORN_LINE_REF:g}", f"Over {_CORN_LINE_REF:g}",
                f"Under {_CORN_LINE_REF:g}"), None, None)
_RESTRICTED_ROWS: list[tuple] = []
for _L in (1.5, 2.0, 2.5, 3.0):  # WP1: ou_u35 moved to _NORM_ROWS (before the AH rungs)
    _ls = f"{_L:g}"
    _RESTRICTED_ROWS.append((f"ou_u{_ls.replace('.', '')}", "Over/Under", f"Under {_ls}", "G",
                             ("Over/Under", f"total={_ls}", f"Under {_ls}", f"Over {_ls}"), _under(_L), None))
for _side, _cat in (("home", "Home O/U"), ("away", "Away O/U")):
    for _L in (0.5, 1.5, 2.5, 3.5):
        _RESTRICTED_ROWS.append((f"tt{_side[0]}_u{_L:g}".replace(".", ""), _cat, f"Under {_L:g}", "G",
                                 (_cat, f"total={_L:g}", f"Under {_L:g}", f"Over {_L:g}"), _team_under(_side, _L), None))
_RESTRICTED_ROWS += [
    ("btts_no", "GG/NG", "No", "G", ("GG/NG", "", "No", "Yes"), _no_of(_BTTS_YES), None),
    ("orh25_no", "Home Team Or Over", "Home or Over 2.5 - No", "G", ("Home Team Or Over X.5", "total=2.5", "No", "Yes"),
     _no_of(_hoo), None),
    ("ora25_no", "Away Team Or Over", "Away or Over 2.5 - No", "G", ("Away Team Or Over X.5", "total=2.5", "No", "Yes"),
     _no_of(_aoo), None),
    ("ord25_no", "Draw Or Over", "Draw or Over 2.5 - No", "G", ("Draw Or Over X.5", "total=2.5", "No", "Yes"),
     _no_of(_doo), None),
]


def hcp_label(side: str, h: float) -> str:
    """Feed label of a ``Handicap`` outcome: ``Home (-1.0)``, ``Away (+0.5)``, ``Home (0)``,
    ``Home (+0.25)``. Whole/half lines keep the feed's one-decimal spelling; quarter
    lines are printed exactly (``:+.1f`` would round 0.25 to "+0.2")."""
    if not h:
        return f"{side.title()} (0)"
    return f"{side.title()} ({h:+.1f})" if (2 * h) % 1 == 0 else f"{side.title()} ({h:+g})"


def fmt_hcp(x: float) -> str:
    """Spec §4.4 display: '0', '+%g' for x > 0, '%g' for x < 0."""
    if x == 0:
        return "0"
    return f"+{x:g}" if x > 0 else f"{x:g}"


# ── fair prices (spec §5) ────────────────────────────────────────────────────
def market_book(ev: dict) -> dict:
    """``{(name, specifier or ''): {desc: odds or None}}``; last occurrence wins."""
    return {(m.get("name"), str(m.get("specifier") or "")): {x.get("desc"): num(x.get("odds")) or None
                                                            for x in m.get("outcomes") or []}
            for m in (ev.get("odds") or {}).get("allMarkets") or []}


_DEVIG = METHOD_PARAMS["devig"]

#: Which 1X2 book a Double Chance market is derived from (§16.5) and which
#: two 1X2 outcomes each DC selection covers.
DC_SOURCE = {"Double Chance": "1X2", "2nd Half - Double Chance": "2nd Half - 1X2"}
DC_LEGS = {"Home or Draw": ("Home", "Draw"), "Draw or Away": ("Draw", "Away"), "Home or Away": ("Home", "Away")}


def shin(odds: list[float]) -> list[float]:
    """§16.5 Shin de-vig of one book (two-way or n-way).

    ``pi_i = 1/o_i``, ``B = sum pi``; bisection on ``z in [0, 1)`` until the
    bracket is below ``devig.z_tol`` (or ``devig.max_iter`` halvings) so that
    ``sum fair_i(z) = 1`` with
    ``fair_i = (sqrt(z^2 + 4(1-z) pi_i^2 / B) - z) / (2(1-z))``.
    A book with no overround (``B <= 1``) has no insider share to remove; it
    is returned proportionally (``pi / B``)."""
    pi = [1 / o for o in odds]
    B = sum(pi)
    if B <= 1:
        return [x / B for x in pi]

    def at(z):
        return [(math.sqrt(z * z + 4 * (1 - z) * x * x / B) - z) / (2 * (1 - z)) for x in pi]

    lo, hi = 0.0, 1.0
    for _ in range(_DEVIG["max_iter"]):
        if hi - lo <= _DEVIG["z_tol"]:
            break
        mid = (lo + hi) / 2
        if sum(at(mid)) > 1:
            lo = mid
        else:
            hi = mid
    return at((lo + hi) / 2)


def _two(a: float, b: float, devig: str) -> float:
    if devig == "shin":
        return shin([a, b])[0]
    a, b = 1 / a, 1 / b
    return a / (a + b)


def fair_of(am: dict, name: str, spec: str, sel: str, partner: str,
            devig: str = "proportional") -> tuple[float | None, float | None, str, float | None]:
    """``(fair, odds, method, fair_prop)``: two-way, 3-way, or DC.

    ``devig="proportional"`` is §5.1-§5.3 (``fair == fair_prop``). ``"shin"``
    is §16.5: Shin on the same book, and DC / 2H-DC = the sum of the two Shin
    fair outcomes of the fixture's 1X2 (2H 1X2) book when all three are priced
    (method ``dc_from_1x2``), else the §5.3 sum-2 rule. ``fair_prop`` is always
    the proportional value (display only)."""
    o = am.get((name, spec))
    if not o or not o.get(sel):
        return None, None, "", None
    if partner in ("DC", "3WAY"):
        vals = [v for v in o.values() if v]
        if len(vals) < 3:
            return None, o[sel], "", None
        inv = sum(1 / v for v in vals)
        prop = (2 if partner == "DC" else 1) * (1 / o[sel]) / inv
        method = "sum2" if partner == "DC" else "three_way"
        if devig != "shin":
            return prop, o[sel], method, prop
        if partner == "3WAY":
            descs = [d for d, v in o.items() if v]
            return shin([o[d] for d in descs])[descs.index(sel)], o[sel], method, prop
        x12 = am.get((DC_SOURCE.get(name, ""), "")) or {}
        legs = DC_LEGS.get(sel)
        if legs and all(x12.get(k) for k in ("Home", "Draw", "Away")):
            f = dict(zip(("Home", "Draw", "Away"), shin([x12["Home"], x12["Draw"], x12["Away"]])))
            return f[legs[0]] + f[legs[1]], o[sel], "dc_from_1x2", prop
        return prop, o[sel], method, prop
    if not o.get(partner):
        return None, o[sel], "", None
    return _two(o[sel], o[partner], devig), o[sel], "two_way", _two(o[sel], o[partner], "proportional")


def ladder_rung(ladder: dict, key: str) -> dict:
    return ladder.get(key) or ladder.get(key + ".0") or {}


def ladder_keys(ladder: dict) -> list[tuple[float, str]]:
    """Distinct ladder keys as ``(value, feed string)`` ascending; on a duplicate
    value ("1" and "1.0") the exact ``%g`` spelling wins (spec §5.4)."""
    out: dict[float, str] = {}
    for k in ladder:
        v = num(k)
        if v is None:
            continue
        if v not in out or k == f"{v:g}":
            out[v] = k
    return sorted(out.items())


def ah_sign_proof(ev: dict) -> dict:
    """Spec §5.4 checks (1) label identity and (3) monotonicity for one fixture.
    ``{"label_ok", "monotone_ok", "detail"}``; (2) DNB anchor is informational."""
    ladder = (ev.get("odds") or {}).get("ahLadder") or {}
    am = market_book(ev)
    bad = []
    for v, k in ladder_keys(ladder):
        mk = am.get(("Handicap", f"hcp={k}"))
        if not mk:
            continue
        rung = ladder[k]
        if (mk.get(hcp_label("home", v)) != num(rung.get("home"))
                or mk.get(hcp_label("away", -v)) != num(rung.get("away"))):
            bad.append(f"label hcp={k}")
    rows = [(num(ladder[k].get("home")), num(ladder[k].get("away"))) for _, k in ladder_keys(ladder)]
    mono = all((a[0] is None or b[0] is None or b[0] <= a[0]) and (a[1] is None or b[1] is None or b[1] >= a[1])
               for a, b in zip(rows, rows[1:]))
    return {"label_ok": not bad, "monotone_ok": mono,
            "detail": "; ".join(bad) + ("" if mono else "; ladder not monotone")}


#: WP1: ou_o05 left the slip-only pool and is a regular normative row below (it
#: still reaches the single pool only via the goal-rich low floor, as before).
SLIP_ONLY_ROWS: list[tuple] = []


#: WP1 normative-only rows: after the corners row (row 30), before the AH rungs.
#: Canonical order below is the within-fixture tie-break. The reference profile
#: never sees these (``universe`` returns early for it).
_NORM_ROWS: list[tuple] = [
    ("fh_o05", "1st Half - Over/Under", "Over 0.5", "G",
     ("1st Half - Over/Under", "total=0.5", "Over 0.5", "Under 0.5"), _fh_over05, None),
    ("ou_o05", "Over/Under", "Over 0.5", "G",
     ("Over/Under", "total=0.5", "Over 0.5", "Under 0.5"), _over(0.5),
     ("Goal Bounds", "", "1-5+", "0")),
    ("ou_u35", "Over/Under", "Under 3.5", "G",
     ("Over/Under", "total=3.5", "Under 3.5", "Over 3.5"), _under(3.5), None),
    ("ou_u45", "Over/Under", "Under 4.5", "G",
     ("Over/Under", "total=4.5", "Under 4.5", "Over 4.5"), _under(4.5), None),
]


# ── §23.13 WS9-C shadow event functions (must precede _WS9_SHADOW_ROWS) ──────
def _half_over(L):
    def fn(g, F, S):
        return F[masks(F)[1] > L].sum(), 0.0
    return fn


def _half_under(L):
    def fn(g, F, S):
        return F[masks(F)[1] < L].sum(), 0.0
    return fn


def _half_team_over(side, L):
    ax = 1 if side == "home" else 0
    return lambda g, F, S: (F.sum(axis=ax)[masks(F)[0] > L].sum(), 0.0)


def _team_both_halves(side):
    ax = 1 if side == "home" else 0

    def fn(g, F, S):
        pf = F.sum(axis=ax)[masks(F)[0] > 0.5].sum()
        ps = S.sum(axis=ax)[masks(S)[0] > 0.5].sum()
        return pf * ps, 0.0
    return fn


def _wbh(side):
    def fn(g, F, S):
        return p_side(F, side) * p_side(S, side), 0.0
    return fn


def _half_totals(F) -> "np.ndarray":
    """Marginal goal-count distribution of one half grid (index = goals)."""
    tot = masks(F)[1]
    n = int(tot.max()) + 1
    return np.array([F[tot == k].sum() for k in range(n)])


def _hsh_prob(which: str):
    """Highest-scoring-half probability over the two independent half grids.

    The earlier "has goals" shortcut priced P(1H scores) x P(2H doesn't), which
    is not the same event as "1H has more goals than 2H". Compare the totals.
    """
    def fn(g, F, S):
        p1, p2 = _half_totals(F), _half_totals(S)
        if which == "1h":
            return sum(p1[a] * p2[b] for a in range(len(p1)) for b in range(a)), 0.0
        if which == "2h":
            return sum(p1[a] * p2[b] for b in range(len(p2)) for a in range(b)), 0.0
        return sum(p1[k] * p2[k] for k in range(min(len(p1), len(p2)))), 0.0
    return fn


def _cs(side):
    """Clean sheet for ``side``: the OPPONENT scores 0 (FT grid).

    ``cs_h`` = P(away goals = 0) = column 0; ``cs_a`` = P(home goals = 0) = row 0.
    """
    return (lambda g, F, S: (g[:, 0].sum(), 0.0)) if side == "home" \
        else (lambda g, F, S: (g[0, :].sum(), 0.0))


def _wtn(side):
    """Win to nil for ``side``: win AND the opponent scores 0 (FT grid)."""
    if side == "home":
        return lambda g, F, S: (g[1:, 0].sum(), 0.0)
    return lambda g, F, S: (g[0, 1:].sum(), 0.0)


def _half_team_over_2h(side, L):
    """2nd-half team total: the same marginal read, on the S (2H) grid."""
    ax = 1 if side == "home" else 0
    return lambda g, F, S: (S.sum(axis=ax)[masks(S)[0] > L].sum(), 0.0)


def _cs_half(side):
    """First-half clean sheet: the OPPONENT's 1H goals are zero (F grid)."""
    return (lambda g, F, S: (F[:, 0].sum(), 0.0)) if side == "home" \
        else (lambda g, F, S: (F[0, :].sum(), 0.0))


def _team_hsh(side, which):
    """One team's highest-scoring half: its own 1H vs 2H marginal, not the match total."""
    ax = 1 if side == "home" else 0

    def fn(g, F, S):
        p1, p2 = F.sum(axis=ax), S.sum(axis=ax)
        if which == "1h":
            return sum(p1[a] * p2[b] for a in range(len(p1)) for b in range(a)), 0.0
        if which == "2h":
            return sum(p1[a] * p2[b] for b in range(len(p2)) for a in range(b)), 0.0
        return sum(p1[k] * p2[k] for k in range(min(len(p1), len(p2)))), 0.0
    return fn


#: §23.13 (WS9-B/WS9-C) rows formerly gated as shadow: goal-grid ports of the
#: IM pricers onto the same Dixon-Coles grid / fh_share as the allowed markets.
#: The owner activated every mapped/built market on 2026-10-21, so these now
#: carry live status; the table name is kept to avoid churning callers/tests.
#: Canonical order below is the within-fixture tie-break.
#: [2026-10-18 audit] ``tth_o25`` / ``tta_o25`` are NOT repeated here: they are
#: already built by the ``_EXTRA_ROWS`` team-total loop, and a second row doubled
#: each fixture's candidate (and settled n).
_WS9_SHADOW_ROWS: list[tuple] = [
    ("ou_1h_o15", "1st Half - Over/Under", "Over 1.5", "G",
     ("1st Half - Over/Under", "total=1.5", "Over 1.5", "Under 1.5"), _half_over(1.5), None),
    ("ou_1h_u15", "1st Half - Over/Under", "Under 1.5", "G",
     ("1st Half - Over/Under", "total=1.5", "Under 1.5", "Over 1.5"), _half_under(1.5), None),
    ("ou_2h_o15", "2nd Half - Over/Under", "Over 1.5", "G",
     ("2nd Half - Over/Under", "total=1.5", "Over 1.5", "Under 1.5"),
     lambda g, F, S: (S[masks(S)[1] > 1.5].sum(), 0.0), None),
    ("ou_2h_u15", "2nd Half - Over/Under", "Under 1.5", "G",
     ("2nd Half - Over/Under", "total=1.5", "Under 1.5", "Over 1.5"),
     lambda g, F, S: (S[masks(S)[1] < 1.5].sum(), 0.0), None),
    ("tth_1h_o05", "1st Half - Home O/U", "Over 0.5", "G",
     ("1st Half - Home O/U", "total=0.5", "Over 0.5", "Under 0.5"), _half_team_over("home", 0.5), None),
    ("tta_1h_o05", "1st Half - Away O/U", "Over 0.5", "G",
     ("1st Half - Away O/U", "total=0.5", "Over 0.5", "Under 0.5"), _half_team_over("away", 0.5), None),
    #: Feed vocabulary (verified against the SportyBet catalogue): the book is
    #: named "Both Halves Over 1.5" and only the 1.5 line is offered, so
    #: ``bh_o05`` never finds a book and never produces a candidate.
    ("bh_o05", "Both Halves Over 0.5", "Yes", "G",
     ("Both Halves Over 0.5", "total=0.5", "Yes", "No"),
     lambda g, F, S: (F[masks(F)[1] > 0.5].sum() * S[masks(S)[1] > 0.5].sum(), 0.0), None),
    ("bh_o15", "Both Halves Over 1.5", "Yes", "G",
     ("Both Halves Over 1.5", "total=1.5", "Yes", "No"),
     lambda g, F, S: (F[masks(F)[1] > 1.5].sum() * S[masks(S)[1] > 1.5].sum(), 0.0), None),
    ("bh_u15", "Both Halves Under 1.5", "Yes", "G",
     ("Both Halves Under 1.5", "total=1.5", "Yes", "No"),
     # Both halves under: each half independently fails to reach 2 goals.
     lambda g, F, S: ((1 - F[masks(F)[1] > 1.5].sum()) * (1 - S[masks(S)[1] > 1.5].sum()), 0.0), None),
    ("wtn_both_h", "Home To Score Both Halves", "Yes", "G",
     ("Home To Score In Both Halves", "", "Yes", "No"), _team_both_halves("home"), None),
    ("wtn_both_a", "Away To Score Both Halves", "Yes", "G",
     ("Away To Score In Both Halves", "", "Yes", "No"), _team_both_halves("away"), None),
    ("wbh_h", "Home To Win Both Halves", "Yes", "R",
     ("Home To Win Both Halves", "", "Yes", "No"), _wbh("home"), None),
    ("wbh_a", "Away To Win Both Halves", "Yes", "R",
     ("Away To Win Both Halves", "", "Yes", "No"), _wbh("away"), None),
    #: Highest Scoring Half is a 3-way book ("1st half" / "2nd half" / "Equal");
    #: ``partner="3WAY"`` de-vigs the whole book, as the 1X2 rows do.
    ("hsh_1h", "Highest Scoring Half - 1st", "1st half", "R",
     ("Highest Scoring Half", "", "1st half", "3WAY"), _hsh_prob("1h"), None),
    ("hsh_2h", "Highest Scoring Half - 2nd", "2nd half", "R",
     ("Highest Scoring Half", "", "2nd half", "3WAY"), _hsh_prob("2h"), None),
    ("hsh_eq", "Highest Scoring Half - Equal", "Equal", "R",
     ("Highest Scoring Half", "", "Equal", "3WAY"), _hsh_prob("eq"), None),
    ("btts_1h", "1st Half - GG/NG", "Yes", "G",
     ("1st Half - GG/NG", "", "Yes", "No"),
     lambda g, F, S: (F[1:, 1:].sum(), 0.0), None),
    ("btts_2h", "2nd Half - GG/NG", "Yes", "G",
     ("2nd Half - GG/NG", "", "Yes", "No"),
     lambda g, F, S: (S[1:, 1:].sum(), 0.0), None),
    ("cs_h", "Clean Sheet - Home", "Yes", "G",
     ("Home Team Clean Sheet", "", "Yes", "No"), _cs("home"), None),
    ("cs_a", "Clean Sheet - Away", "Yes", "G",
     ("Away Team Clean Sheet", "", "Yes", "No"), _cs("away"), None),
    # ── Close-out WP-3.2: the six graded-but-unpriced markets ────────────────
    # Real feed names/outcomes read from the 2026-10-18 archive:
    # "2nd Half - Home|Away Team Total" (91/92, total=N, Over/Under),
    # "1st Half - Home|Away Clean Sheet" (76/77, Yes/No),
    # "Home|Away Highest Scoring Half" (53/54, 1st half/2nd half/Equal).
    ("tth_2h_o15", "2nd Half - Home Team Total", "Over 1.5", "G",
     ("2nd Half - Home Team Total", "total=1.5", "Over 1.5", "Under 1.5"),
     _half_team_over_2h("home", 1.5), None),
    ("tta_2h_o15", "2nd Half - Away Team Total", "Over 1.5", "G",
     ("2nd Half - Away Team Total", "total=1.5", "Over 1.5", "Under 1.5"),
     _half_team_over_2h("away", 1.5), None),
    ("cs_1h_h", "1st Half - Home Clean Sheet", "Yes", "G",
     ("1st Half - Home Clean Sheet", "", "Yes", "No"), _cs_half("home"), None),
    ("cs_1h_a", "1st Half - Away Clean Sheet", "Yes", "G",
     ("1st Half - Away Clean Sheet", "", "Yes", "No"), _cs_half("away"), None),
    ("hsh_home_1h", "Home Highest Scoring Half - 1st half", "1st half", "R",
     ("Home Highest Scoring Half", "", "1st half", "3WAY"), _team_hsh("home", "1h"), None),
    ("hsh_home_2h", "Home Highest Scoring Half - 2nd half", "2nd half", "R",
     ("Home Highest Scoring Half", "", "2nd half", "3WAY"), _team_hsh("home", "2h"), None),
    ("hsh_home_eq", "Home Highest Scoring Half - Equal", "Equal", "R",
     ("Home Highest Scoring Half", "", "Equal", "3WAY"), _team_hsh("home", "eq"), None),
    ("hsh_away_1h", "Away Highest Scoring Half - 1st half", "1st half", "R",
     ("Away Highest Scoring Half", "", "1st half", "3WAY"), _team_hsh("away", "1h"), None),
    ("hsh_away_2h", "Away Highest Scoring Half - 2nd half", "2nd half", "R",
     ("Away Highest Scoring Half", "", "2nd half", "3WAY"), _team_hsh("away", "2h"), None),
    ("hsh_away_eq", "Away Highest Scoring Half - Equal", "Equal", "R",
     ("Away Highest Scoring Half", "", "Equal", "3WAY"), _team_hsh("away", "eq"), None),
    ("wtn_h", "Win To Nil - Home", "Yes", "G",
     ("Home Team to Win to Nil", "", "Yes", "No"), _wtn("home"), None),
    ("wtn_a", "Win To Nil - Away", "Yes", "G",
     ("Away Team to Win to Nil", "", "Yes", "No"), _wtn("away"), None),
    ("btts_no", "GG/NG", "No", "G", ("GG/NG", "", "No", "Yes"), _no_of(_BTTS_YES), None),
    ("ou_u15", "Over/Under", "Under 1.5", "G",
     ("Over/Under", "total=1.5", "Under 1.5", "Over 1.5"), _under(1.5), None),
    ("ou_u25", "Over/Under", "Under 2.5", "G",
     ("Over/Under", "total=2.5", "Under 2.5", "Over 2.5"), _under(2.5), None),
    #: §23.13 WS9-B: the Away leg of 1X2 was the one RESULTS row still missing
    #: (the contract declares `x12_a`; without a row the key was unreachable).
    ("x12_a", "1X2", "Away", "R", ("1X2", "", "Away", "3WAY"),
     lambda g, F, S: (p_side(g, "away"), 0), None),
]


# ── universe per profile ─────────────────────────────────────────────────────
def _seven_live(reference: bool) -> bool:
    """§23 live branch: the normative profile with the ``seven`` switch on.

    ``True`` when ``reference`` is False and ``METHOD_PARAMS["seven"]`` is
    truthy. The reference branch (``reference=True``) is always the frozen
    2026-10-09 behaviour, bit-exact."""
    try:
        return (not reference) and bool(METHOD_PARAMS.get("seven"))
    except (AttributeError, TypeError):
        return False


def _allowed_ids() -> frozenset:
    try:
        ids = (METHOD_PARAMS.get("allowed_markets") or {}).get("ids") or []
        return frozenset(ids)
    except (AttributeError, TypeError):
        return frozenset()


def _allowed_prefixes() -> tuple[str, ...]:
    """§23 owner activation (2026-10-21): dynamic market-id families admitted
    by ``allowed_markets.prefixes`` (AH ladder rungs, count markets, team
    unders, 2H team totals, 1H clean sheets, team highest-scoring half)."""
    try:
        pfx = (METHOD_PARAMS.get("allowed_markets") or {}).get("prefixes") or []
        return tuple(str(p) for p in pfx if p)
    except (AttributeError, TypeError):
        return ()


def _is_allowed_id(market_id: str | None) -> bool:
    """True when ``market_id`` is in the explicit id list, an admitted dynamic
    prefix, or a corner-Overs family (the three forms the contract uses)."""
    if not market_id:
        return False
    if market_id in _allowed_ids():
        return True
    if market_id.startswith(("ah_home_", "ah_away_")):  # verifier's AH spelling
        return True
    if any(market_id.startswith(p) for p in _allowed_prefixes()):
        return True
    try:
        cp = (METHOD_PARAMS.get("allowed_markets") or {}).get("corner_prefixes") or ()
    except (AttributeError, TypeError):
        cp = ()
    return any(market_id.startswith(p) for p in cp if p)


def _status_from(blk, market_id: str | None) -> str | None:
    """Contract status for one market id, exact key first then the longest
    matching family prefix (``cards_ou_o25`` -> ``cards``, ``cor_t_o95`` ->
    ``cor_t_o``). ``None`` when no key matches."""
    if not market_id or not isinstance(blk, dict):
        return None
    exact = blk.get(market_id)
    if isinstance(exact, dict) and exact.get("status") in ("live", "shadow", "excluded"):
        return exact["status"]
    best_len, best = -1, None
    for key, cfg in blk.items():
        if key.startswith("_") or not isinstance(cfg, dict):
            continue
        st = cfg.get("status")
        if st not in ("live", "shadow", "excluded"):
            continue
        if market_id.startswith(key) and len(key) > best_len:
            best_len, best = len(key), st
    return best


def _family_from(blk, market_id: str | None) -> str | None:
    """Contract key of one market id: exact key first, then the longest family
    prefix (``cards_ou_o25`` -> ``cards``, ``cor_t_o95`` -> ``cor_t_o``)."""
    if not market_id or not isinstance(blk, dict):
        return None
    if isinstance(blk.get(market_id), dict):
        return market_id
    best = None
    for key, cfg in blk.items():
        if key.startswith("_") or not isinstance(cfg, dict):
            continue
        if market_id.startswith(key) and (best is None or len(key) > len(best)):
            best = key
    return best


def market_family(market_id: str | None) -> str | None:
    """§23.13 (WS9-F): the contract market key a concrete id belongs to."""
    try:
        blk = METHOD_PARAMS.get("markets") or {}
    except (AttributeError, TypeError):
        blk = {}
    return _family_from(blk, market_id)


def _market_status(market_id: str | None) -> str:
    """§23.13 (WS9-F) rollout status of one market id (pre-WS9 ids default live)."""
    try:
        blk = MP.apply(METHOD_PARAMS.get("markets") or {})   # §23.13 auto-promotion overlay
    except (AttributeError, TypeError):
        blk = {}
    st = _status_from(blk, market_id)
    if st is not None:
        # A live family key only admits concrete ids in the explicit list or an
        # admitted prefix; an unknown suffix (``cards_unknown``) stays shadow.
        if st == "live" and not _is_allowed_id(market_id):
            return "shadow"
        return st
    if _is_allowed_id(market_id):
        return "live"
    # Fail closed: an id the contract does not know can never enter a real slip.
    return "shadow"


def market_is_live(market_id: str | None) -> bool:
    """§23.13 (WS9-F): True when a market may enter real slips (status live)."""
    return _market_status(market_id) == "live"


def market_track(market_id: str | None) -> str:
    """§23.13 (WS9-F): 'shadow' for shadow-status markets, else 'live'."""
    return "shadow" if _market_status(market_id) == "shadow" else "live"


def _shadow_ids() -> frozenset:
    """§23.13 (WS9-F) market ids whose contract status is shadow."""
    try:
        blk = MP.apply(METHOD_PARAMS.get("markets") or {})
    except (AttributeError, TypeError):
        return frozenset()
    if not isinstance(blk, dict):
        return frozenset()
    return frozenset(mid for mid, cfg in blk.items()
                     if isinstance(cfg, dict) and cfg.get("status") == "shadow")


def universe(ev: dict, *, reference: bool, slip_rows: bool = False) -> list[dict]:
    """Market rows for one fixture in canonical order (spec §4.8 / §13.1).
    ``slip_rows`` (§18, normative) appends the slip-only rows (``slip_only=True``).

    §23 (2026-10-15.1, owner activation 2026-10-21): the live branch
    (``seven`` on, ``reference`` off) builds the goal rows, the AH ladder rungs
    and the formerly restricted/WS9 rows, then keeps the allowed ids and any
    still-shadow rows in canonical order. It never appends ``CORNERS_ROW``
    (corner families are built by ``corners_slip``). The reference branch is
    unchanged."""
    def row(t, restricted=False):
        mid, cat, side, cls, src, fn, gb = t
        return dict(id=mid, cat=cat, side=side, cls=cls, src=src, fn=fn, gb=None if reference else gb,
                    restricted=restricted)

    rows = [row(t) for t in _REF_ROWS]
    ladder = (ev.get("odds") or {}).get("ahLadder") or {}
    if reference:
        for k, side in (("1", "home"), ("-1", "away")):
            v = 1.0
            rows.append(dict(id=f"ah_{side[0]}_{k}", cat="Asian Handicap", side=f"{side.title()} (+1)", cls="R",
                             src=("ahLadder", k, side, "away" if side == "home" else "home"),
                             fn=(lambda s, h: lambda g, F, S: _ah_whole(g, s, h))(side, v), gb=None,
                             restricted=False, rung=ladder_rung(ladder, k)))
        return rows
    if _seven_live(reference):
        rows = [r for r in rows if r["id"] not in ("x12_d", "sh_d")]  # WP1 draws out
        rows += [row(t) for t in _EXTRA_ROWS] + [row(t) for t in _NORM_ROWS]
        keys = ladder_keys(ladder)
        lo, hi = _LADDER["min"], _LADDER["max"]
        for v, k in keys:
            if lo <= v <= hi:
                mid = f"ah_h_{k}"
                rows.append(dict(id=mid, cat="Asian Handicap", side=f"Home ({fmt_hcp(v)})", cls="R",
                                 src=("ahLadder", k, "home", "away"), gb=None,
                                 restricted=not market_is_live(mid), rung=ladder[k],
                                 fn=(lambda h: lambda g, F, S: ah_wq(g, "home", h))(v)))
        for v, k in sorted(keys, key=lambda vk: -vk[0]):
            if lo <= -v <= hi:
                mid = f"ah_a_{k}"
                rows.append(dict(id=mid, cat="Asian Handicap", side=f"Away ({fmt_hcp(-v)})", cls="R",
                                 src=("ahLadder", k, "away", "home"), gb=None,
                                 restricted=not market_is_live(mid), rung=ladder[k],
                                 fn=(lambda h: lambda g, F, S: ah_wq(g, "away", h))(-v + 0.0)))
        rows += [row(t, restricted=not market_is_live(t[0])) for t in _WS9_SHADOW_ROWS]
        rows += [row(t, restricted=not market_is_live(t[0])) for t in _RESTRICTED_ROWS]
        # Deduplicate ids (ou_u15 / ou_u25 / btts_no appear in both the WS9 and
        # restricted tables); the first occurrence keeps canonical order.
        seen: set[str] = set()
        deduped = []
        for r in rows:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            deduped.append(r)
        rows = deduped
        allowed = _allowed_ids()
        if allowed or _allowed_prefixes():
            rows = [r for r in rows if _is_allowed_id(r["id"]) or market_track(r["id"]) == "shadow"]
        return rows
    rows = [r for r in rows if r["id"] not in ("x12_d", "sh_d")]  # WP1: Draws out, normatively
    rows += [row(t) for t in _EXTRA_ROWS] + [row(CORNERS_ROW)] + [row(t) for t in _NORM_ROWS]
    keys = ladder_keys(ladder)
    lo, hi = _LADDER["min"], _LADDER["max"]
    for v, k in keys:
        if lo <= v <= hi:
            rows.append(dict(id=f"ah_h_{k}", cat="Asian Handicap", side=f"Home ({fmt_hcp(v)})", cls="R",
                             src=("ahLadder", k, "home", "away"), gb=None, restricted=False, rung=ladder[k],
                             fn=(lambda h: lambda g, F, S: ah_wq(g, "home", h))(v)))
    for v, k in sorted(keys, key=lambda vk: -vk[0]):
        if lo <= -v <= hi:
            rows.append(dict(id=f"ah_a_{k}", cat="Asian Handicap", side=f"Away ({fmt_hcp(-v)})", cls="R",
                             src=("ahLadder", k, "away", "home"), gb=None, restricted=False, rung=ladder[k],
                             fn=(lambda h: lambda g, F, S: ah_wq(g, "away", h))(-v + 0.0)))
    rows += [row(t, restricted=True) for t in _RESTRICTED_ROWS]
    if slip_rows:
        rows += [dict(row(t), slip_only=True) for t in SLIP_ONLY_ROWS]
    return rows


#: [2026-10-18 audit] Real SportyBet ``name`` of a shadow book whose engine name
#: never matched the feed (confirmed against the live sidecar
#: ``.tmp/fixtures/sportybet_today.json``: e.g. id 58 name "Both Halves Over X.5",
#: desc "Both Halves Over 1.5"). Used only when the engine name is absent from
#: the book, so the old names keep working.
_BOOK_ALIASES: dict[tuple[str, str], str] = {
    ("Both Halves Over 1.5", "total=1.5"): "Both Halves Over X.5",
    ("Both Halves Under 1.5", "total=1.5"): "Both Halves Under X.5",
    ("2nd Half - Over/Under", "total=1.5"): "2nd Half - Total",
    ("Home Team to Win to Nil", ""): "Home Team Win To Nil",
    ("Away Team to Win to Nil", ""): "Away Team Win To Nil",
}


def price_row(am: dict, r: dict, devig: str = "proportional") -> dict | None:
    """Fair, booked odds and booking triple for one universe row, or None when
    fair is undefined / zero or the selection is unpriced (spec §4.9(1), §5,
    §16.5). ``fair_prop`` is the proportional fair (display only)."""
    name, spec, sel, partner = r["src"]
    if (name, spec) not in am and (name, spec) in _BOOK_ALIASES:
        name = _BOOK_ALIASES[(name, spec)]
    if name == "ahLadder":
        rung = r.get("rung") or {}
        o, oo = num(rung.get(sel)) or None, num(rung.get(partner)) or None
        if not o or not oo:
            return None
        return dict(fair=_two(o, oo, devig), fair_prop=_two(o, oo, "proportional"), odds=o,
                    fair_method="ah_ladder", market_name="ahLadder", specifier=spec, selection_desc=sel,
                    book_as=dict(market_name="Handicap", specifier=f"hcp={spec}",
                                 selection_desc=hcp_label(sel, float(spec) if sel == "home" else -float(spec)),
                                 odds=o))
    fair, o, method, prop = fair_of(am, name, spec, sel, partner, devig)
    book = dict(market_name=name, specifier=spec, selection_desc=sel, odds=o)
    if r.get("gb"):
        gname, gspec, gsel, gpartner = r["gb"]
        gbk = am.get((gname, gspec)) or {}
        o_gb = gbk.get(gsel)
        if fair is None and o_gb and gbk.get(gpartner):
            fair, prop = _two(o_gb, gbk[gpartner], devig), _two(o_gb, gbk[gpartner], "proportional")
            method = "goal_bounds_complement"
        if o_gb and (not o or o_gb > o):
            o, book = o_gb, dict(market_name=gname, specifier=gspec, selection_desc=gsel, odds=o_gb)
    if not fair or not o:
        return None
    return dict(fair=fair, fair_prop=prop, odds=o, fair_method=method, market_name=name, specifier=spec,
                selection_desc=sel, book_as=book)


# ── corners (spec §4.6) ──────────────────────────────────────────────────────
def corner_families(ev: dict) -> dict:
    st = ev.get("stats") or {}
    rc, rca = st.get("recentCorners") or {}, st.get("recentCornersAgainst") or {}
    vals = [num(rc.get("home")), num(rc.get("away")), num(rca.get("home")), num(rca.get("away"))]
    if None in vals:
        return {}
    lo, hi = _CORN["lambda_clamp"]
    clamp = lambda x: min(hi, max(lo, x))  # noqa: E731
    ch, ca = clamp((vals[0] + vals[3]) / 2), clamp((vals[1] + vals[2]) / 2)
    fams = {RECENT: dict(lc=ch + ca, w=METHOD_PARAMS["families"]["recent_weight"])}
    pv = st.get("possessionValue") or {}
    sh_, sa_ = num((pv.get("home") or {}).get("corners_avg")), num((pv.get("away") or {}).get("corners_avg"))
    if sh_ is not None and sa_ is not None:
        fams[SEASON] = dict(lc=sh_ + sa_, w=1.0)
    return fams if len(fams) >= 2 else {}


def corner_over_p(lc: float, line: float) -> float:
    lc = max(lc, 1e-6)
    return 1 - sum(math.exp(-lc + c * math.log(lc) - math.lgamma(c + 1)) for c in range(int(math.floor(line)) + 1))


# ── scoring (spec §4.7, §4.9) ────────────────────────────────────────────────
#: §23 (E7) process-wide count of ``market_sop.screen`` exceptions. A failing
#: screen still passes through (``sop_ok=True``) but is logged to stderr, the
#: candidate carries ``sop_error=True`` and this counter feeds the run census.
SOP_ERRORS = 0


def _floor_map() -> dict:
    """``{market_id: floor}`` for the §23 pick-time floor (strict ``>``)."""
    try:
        m = (METHOD_PARAMS.get("allowed_markets") or {}).get("pick_odds_floor_exclusive") or {}
        return {str(k): float(v) for k, v in m.items()} if isinstance(m, dict) else {}
    except (AttributeError, TypeError, ValueError):
        return {}


def _sop_fairs(ev: dict, am: dict) -> dict:
    """Fixture Shin fairs for the SOP ``orh25``/``ora25`` route check.

    ``{"home_1x2", "away_1x2", "over25"}``; any missing entry is None (the
    rule then returns na). Always Shin, regardless of the scoring ``devig``.
    """
    out: dict[str, float | None] = {"home_1x2": None, "away_1x2": None, "over25": None}
    try:
        book = am.get(("1X2", "")) or {}
        h, d, a = book.get("Home"), book.get("Draw"), book.get("Away")
        if h and d and a:
            f = shin([h, d, a])
            out["home_1x2"], out["away_1x2"] = f[0], f[2]
    except (AttributeError, TypeError, ValueError, ZeroDivisionError):
        pass
    try:
        book25 = am.get(("Over/Under", "total=2.5")) or {}
        o, u = book25.get("Over 2.5"), book25.get("Under 2.5")
        if o and u:
            out["over25"] = _two(o, u, "shin")
    except (AttributeError, TypeError, ValueError, ZeroDivisionError):
        pass
    return out


def score_fixture(ev: dict, fams: dict, grids: dict, *, reference: bool, devig: str = "proportional",
                  display_only: frozenset | tuple = (), odds_floor: float | None = None,
                  slip_rows: bool = False, now=None) -> list[dict]:
    """Every admitted candidate for one fixture, in canonical order, with raw
    (pre-de-bias) combined p, push and per-family conditional p.

    ``display_only`` (§16.2/§16.8) families are scored and reported in
    ``per_raw`` but never count as applicable and never enter p / push.
    ``odds_floor`` (§18.1) replaces ``gates.odds_min`` as the lower odds bound
    and ``slip_rows`` adds the slip-only rows (both for the §18 slip pool; the
    caller keeps sub-floor and slip-only candidates out of single picks).

    §23 (2026-10-15.1): the live branch (``seven`` on, ``reference`` off)
    admits when ``odds > 1.0`` and ``fair > 0`` (no odds window), stamps the
    pick-time ``floor_ok`` (strict ``>`` for
    ``allowed_markets.pick_odds_floor_exclusive`` ids) and calls
    ``market_sop.screen`` for every live goal candidate (``sop_ok`` /
    ``sop_reasons`` / ``sop_detail``). The reference branch reads its window
    from ``reference_profile.odds_min/max`` and is otherwise unchanged.
    ``now`` (datetime / UNIX ts; None = wall clock) is the run clock passed to
    ``market_sop.screen`` (anchors the empirical rule's H2H window)."""
    global SOP_ERRORS
    am = market_book(ev)
    out = []
    corner_fams = None
    seven = _seven_live(reference)
    lo_ref = hi_ref = lo = hi = None
    if reference:
        # §23: the frozen 2026-10-09 window lives ONLY at reference_profile.odds_min/max.
        lo_ref, hi_ref = float(_REF_PROFILE["odds_min"]), float(_REF_PROFILE["odds_max"])
    elif not seven:
        # Pre-§23 normative ("eleven") branch: unreachable under the 2026-10-15.1
        # contract (gates.odds_min/max deleted). Kept for history; never raises.
        lo = _GATES.get("odds_min") if odds_floor is None else odds_floor
        hi = _GATES.get("odds_max")
    floors = _floor_map() if seven else {}
    fairs = _sop_fairs(ev, am) if seven else {}
    for r in universe(ev, reference=reference, slip_rows=slip_rows):
        price = price_row(am, r, devig)
        if price is None:
            continue
        o = price["odds"]
        if seven:
            if not (o and o > 1.0):
                continue
            try:
                fair_v = float(price.get("fair") or 0)
            except (TypeError, ValueError):
                fair_v = 0
            if not fair_v > 0:
                continue
        elif reference:
            if o < lo_ref or o > hi_ref:
                continue
        else:
            if (lo is not None and o < lo) or (hi is not None and o > hi):
                continue
        per: dict[str, tuple] = {}
        wts: dict[str, float] = {}
        if r["cls"] == "C":
            if corner_fams is None:
                corner_fams = corner_families(ev)
            line = _CORN_LINE_REF                    # pre-§23 cor75 row only (never live/reference)
            for k, v in corner_fams.items():
                w = corner_over_p(v["lc"], line)
                per[k], wts[k] = (w, w, 0.0), v["w"]
            if len(per) < _GATES["candidate_min_applicable"]:
                continue
        else:
            goals = r["cls"] != "R"
            for k, (g, F, S) in grids.items():
                if k in RESULTS_ONLY and goals:
                    continue
                w, q = r["fn"](g, F, S)
                pc = w / (1 - q) if q < _G["push_cap"] else 0
                if k == SEASON and r["cat"] == "Over/Under":
                    words = r["side"].split()
                    line = float(words[1])
                    rate = fams[SEASON]["rates"].get(line)
                    if rate is not None:
                        pc = (1 - _BLEND) * pc + _BLEND * (rate if words[0] == "Over" else 1 - rate)
                per[k], wts[k] = (pc, w, q), fams[k]["w"]
            # §23.12 (E1): SeasonVenue shares Season's data source (the league
            # table), so the two count as ONE applicable source here.
            if independent_sources(k for k in per if wts[k] > 0
                                   and k not in display_only) < _GATES["candidate_min_applicable"]:
                continue
        voting = [k for k in per if wts[k] > 0 and k not in display_only]
        wsum = sum(wts[k] for k in voting)
        p_raw = sum(per[k][0] * wts[k] for k in voting) / wsum
        push = sum(per[k][2] * wts[k] for k in voting) / wsum
        out.append(dict(market_id=r["id"], cat=r["cat"], side=r["side"], cls=r["cls"], goals=r["cls"] != "R",
                        recal_class=recal_class(r["id"], r["cls"]),
                        restricted=r["restricted"], type_key=f"{r['cat']} {r['side']}",
                        cap_type=("Asian Handicap" if r["cat"] == "Asian Handicap"
                                  else f"{r['src'][0]}|{r['src'][1]}"),
                        track=market_track(r["id"]),
                        **price, p_raw=p_raw, push=push,
                        per_raw={k: v[0] for k, v in per.items()},
                        app=[k for k in per if k not in display_only]))
        if r.get("slip_only"):
            out[-1]["slip_only"] = True
        if seven:
            try:
                b_odds = float((price.get("book_as") or {}).get("odds") or price.get("odds") or 0)
            except (TypeError, ValueError):
                b_odds = 0
            fl = floors.get(r["id"])
            out[-1]["floor_ok"] = (b_odds > fl) if fl is not None else True
            try:
                from . import market_sop as _SOP
                _res = _SOP.screen(
                    {"market_id": r["id"], "fair": price.get("fair"), "p_raw": p_raw,
                     "odds": price.get("odds")},
                    ev, fairs, now, families=fams)
            except Exception as exc:  # noqa: BLE001 - pass-through, but counted + logged (E7)
                SOP_ERRORS += 1
                print(f"[market_sop] screen error on {ev.get('eventId')} {r['id']}: "
                      f"{type(exc).__name__}: {exc}", file=sys.stderr)
                _res = {"ok": True, "reasons": [], "detail": {"note": "sop-unavailable"}}
                out[-1]["sop_error"] = True
            out[-1]["sop_ok"] = bool(_res.get("ok", True))
            out[-1]["sop_reasons"] = list(_res.get("reasons") or [])
            out[-1]["sop_detail"] = dict(_res.get("detail") or {})
        elif not reference and r["id"] in _WP3_GATED_IDS:
            # WP3 §4.10 (normative-only): annotate the judged goals candidates with
            # their consistency verdict. Refused candidates stay scored and carry
            # their reason (CONSISTENCY / SLUMP) via the existing WP5 passthrough
            # (`goal_slip_exclusion`, kept by directive_select._cand_record) for
            # closest/NO-BET reporting -- never dropped silently. Reference output
            # is untouched (the block is skipped, so W9 stays byte-identical).
            _ok, _reason = goals_consistency_ok(ev, r["id"])
            out[-1]["consistency_ok"] = _ok
            out[-1]["consistency_reason"] = _reason
            if not _ok:
                out[-1]["goal_slip_exclusion"] = _reason
        if r["src"][0] == "ahLadder":
            k = float(r["src"][1])
            out[-1].update(ah_side=r["src"][2], ah_line=(k if r["src"][2] == "home" else -k) + 0.0,
                           src_key=r["src"][1])
    return out


__all__ = ["grid", "family_grids", "convolve_halves", "masks", "shin", "recal_class", "HALF_MARKET_IDS", "p_side", "ah_wq", "fair_of", "market_book", "universe", "price_row",
           "score_fixture", "SOP_ERRORS", "ah_sign_proof", "fmt_hcp", "hcp_label", "ladder_keys", "corner_families", "corner_over_p",
           "is_cup_fixture", "over35_asymmetry_ok",
           "CONSISTENCY", "SLUMP", "team_o15_ok", "match_scored_ok", "match_concede_ok", "match_over_ok",
           "slump_fires", "goals_consistency_ok",
           "AWAY_FORM", "DNB_HOME_FORM", "H2_UNDERDOG", "away_over_form_ok", "away_over_ok",
           "dnb_home_winless_ok", "dnb_away_ok", "h2_underdog_ok", "team_gate_ok"]
