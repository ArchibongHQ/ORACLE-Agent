"""Market-consistent goals model ("M") for the Sonnet verifier v5 (plan: docs/plans/2026-11-08_sonnet_verifier_v5_plan.md, M).

Fits one pair of Poisson goal rates (lambda_home, lambda_away) to the bookmaker's own de-vigged prices for one
fixture, then prices any goal-based selection of that fixture from the fitted score grid. Outputs per leg:
``p_mm`` (market-model probability), the fit quality (``fit_rmse``, probability units) and ``ev_mm``.

How
  1. Fit groups = real (non-synthetic) full-time goal markets with >= 2 priced outcomes whose outcomes split every
     scoreline cleanly (exactly one outcome wins, or all push). Double Chance, Excluded Goals and other overlapping
     markets fail that check: they are left out of the fit but still priced afterwards.
  2. Each group is de-vigged proportionally (tools/oracle_verify/devig.py). Push markets (whole-line AH / O/U, DNB)
     de-vig to the no-push probability and are compared against the model's no-push probability.
  3. Weighted least squares over (lh, la) in [0.1, 5.0]: weight 2 for 1X2 and for the main total-goals line (the
     O/U group whose de-vigged Over is nearest 0.5), 1 for every other group. scipy L-BFGS-B from the best point of
     a coarse grid; without scipy, a 0.05 grid then a 0.005 local grid.
  4. fit_rmse = sqrt(weighted mean squared error); inconsistent = fit_rmse > RMSE_MAX.
  5. Pricing. Full-time selections: 2-D grid, goals 0..10 per team, optional Dixon-Coles ``rho`` (tau on 0-0, 1-0,
     0-1, 1-1, renormalised). Half-time selections (``needs_half``): first-half goals ~ Poisson(h1_share * lambda),
     second-half ~ Poisson((1 - h1_share) * lambda), independent per team and half, each truncated 0..7. Dixon-Coles
     ``rho`` applies to the full-time grid only (the half grids have no low-score adjustment).
  6. Corners, cards, bookings and goal-order (``pred.seq``) selections are not priceable from a score grid: None.

Speed: each selection's win / push indicator masks are built once (vectorised over the grid, cached by
fam/key/group) and grids are cached per (lh, la), so a fixture costs one fit plus one dot product per selection.
The engine imports this module; it never imports the engine (no circular import).
"""
from __future__ import annotations

import functools
import itertools
import json
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

try:
    from tools.oracle_verify import devig as _dv, grid as _gr
except ImportError:                     # engine run as a script (tools/ on sys.path, not the repo root)
    from oracle_verify import devig as _dv, grid as _gr

try:
    from scipy.optimize import minimize as _minimize
except Exception:                       # scipy is optional: grid-search fallback
    _minimize = None

RMSE_MAX = 0.03           # fit_rmse above this (probability units) => inconsistent
H1_SHARE_DEFAULT = 0.45   # share of each team's goals expected in the first half

LAM_LO, LAM_HI = 0.1, 5.0
M_FT, M_HALF = 10, 7      # goals per team on the full-time grid / per team per half on the half grid
ROOT = Path(__file__).resolve().parents[1]
RHO_FILE = ROOT / '.tmp' / 'oracle_engine' / 'rho_by_league_fit.json'   # tools/fit_rho_byleague.py DEFAULT_OUT
_SKIP_FAMS = ('corner', 'card', 'booking')
_SKIP_MIDS = ('165', '166', '900300', '900301')                           # corner markets (corner_selections)
_EPS = 1e-9
_MASK_CAP = 20000

_FT_IDX = [(h, a) for h in range(M_FT + 1) for a in range(M_FT + 1)]                 # ravel order of outer(home, away)
_HALF_IDX = list(itertools.product(range(M_HALF + 1), repeat=4))                     # (h1, a1, h2, a2)
_FT_H = np.array([h for h, _ in _FT_IDX], float)
_FT_A = np.array([a for _, a in _FT_IDX], float)
_MASKS: dict = {}


@dataclass
class FixtureFit:
    lh: float
    la: float
    rho: float | None
    h1_share: float
    fit_rmse: float
    inconsistent: bool
    n_groups: int
    devig_1x2: dict | None      # {'1':p,'X':p,'2':p} proportional
    shin_1x2: dict | None       # same, Shin method (logged only)


# =====================================================================  grids
def _clean_grid(G):
    G = np.maximum(G, 0.0)      # Dixon-Coles tau can go below 0 at high lambda * |rho|
    return G / G.sum(axis=(-2, -1), keepdims=True)


@functools.lru_cache(maxsize=2048)
def _ft_grid(lh, la, rho):
    """Full-time grid P(H, A), H/A 0..10, flattened (read-only: it is cached)."""
    g = _clean_grid(_gr.dc_grid(lh, la, rho or 0.0, M_FT)).ravel()
    g.setflags(write=False)
    return g


def _ft_grids(lh, la, rho):
    """Batch of flattened full-time grids, shape (N, 121)."""
    G = _gr.dc_grids_batch(np.asarray(lh, float), np.asarray(la, float), rho or 0.0, M_FT)
    return _clean_grid(G).reshape(len(lh), -1)


def _half_pmf(lam):
    v = _gr.pois_vec(lam, M_HALF)
    return v / v.sum()


@functools.lru_cache(maxsize=2048)
def _half_tensor(lh, la, s1):
    """P(h1, a1, h2, a2): independent Poisson per team and half, flattened in _HALF_IDX order."""
    t = np.einsum('a,b,c,d->abcd', _half_pmf(s1 * lh), _half_pmf(s1 * la),
                  _half_pmf((1 - s1) * lh), _half_pmf((1 - s1) * la)).ravel()
    t.setflags(write=False)
    return t


# =====================================================================  selection masks
def _unpriceable(sel):
    fam = str(sel.get('fam') or '').lower()
    pred = sel.get('pred')
    return (any(w in fam for w in _SKIP_FAMS) or str(sel.get('key') or '').split('|')[0] in _SKIP_MIDS
            or not callable(pred) or hasattr(pred, 'seq'))


def _to_wp(out):
    if any(r not in ('W', 'L', 'P') for r in out):
        return None
    return np.fromiter((r == 'W' for r in out), float, len(out)), np.fromiter((r == 'P' for r in out), float, len(out))


def _quarter_masks(key):
    """AH (16) / goals O/U (18) quarter lines: half the stake on each neighbouring line, so the masks are the
    average of the two neighbours' masks (W 0.5 + P 0.5 on a half-win cell)."""
    p = str(key).split('|')
    try:
        mid, side, x = p[0], p[1], float(p[2])
    except (IndexError, ValueError):
        return None
    if mid not in ('16', '18') or abs(math.fmod(abs(x), 0.5) - 0.25) > _EPS:
        return None

    def one(v):
        if mid == '16':
            d = (_FT_H - _FT_A) if side == 'home' else (_FT_A - _FT_H)
            m = d + v
        else:
            t = _FT_H + _FT_A
            m = (t - v) if side == 'O' else (v - t)
        return (m > _EPS).astype(float), (np.abs(m) <= _EPS).astype(float)
    (w1, p1), (w2, p2) = one(x - 0.25), one(x + 0.25)
    return 'ft', (w1 + w2) / 2, (p1 + p2) / 2


def _build_masks(sel):
    q = _quarter_masks(sel.get('key'))
    if q:
        return q
    pred = sel['pred']
    if not sel.get('needs_half'):
        try:                                   # a full-time pred must not read h1/a1; one that does is half-time
            wp = _to_wp([pred(h, a, None, None) for h, a in _FT_IDX])
            return None if wp is None else ('ft',) + wp
        except TypeError:
            pass
    wp = _to_wp([pred(h1 + h2, a1 + a2, h1, a1) for h1, a1, h2, a2 in _HALF_IDX])
    return None if wp is None else ('half',) + wp


def _masks(sel):
    """('ft'|'half', W, P) indicator vectors over that grid, or None when unpriceable. Cached by fam/key/group
    (build_selections derives a pred from exactly those)."""
    if _unpriceable(sel):
        return None
    ck = (sel.get('fam'), sel.get('key'), sel.get('group'), bool(sel.get('needs_half')))
    if sel.get('key') is not None and ck in _MASKS:
        return _MASKS[ck]
    try:
        m = _build_masks(sel)
    except Exception:
        m = None
    if sel.get('key') is not None:
        if len(_MASKS) >= _MASK_CAP:
            _MASKS.clear()
        _MASKS[ck] = m
    return m


# =====================================================================  fitting
def _odds(sel):
    try:
        o = float(sel.get('odds'))
    except (TypeError, ValueError):
        return None
    return o if math.isfinite(o) and o > 1.0 else None


def _target(ss, odds, devig_method_of):
    """De-vigged target of one fit group. Proportional unless ``devig_method_of(first selection)`` names another
    tools.hfpts_devig method (v7 plan 5.1: the method chosen per market family); any failure -> proportional."""
    if devig_method_of is not None:
        try:
            method = devig_method_of(ss[0])
            if method and method != 'proportional':
                try:
                    from tools import hfpts_devig as _hd
                except ImportError:
                    import hfpts_devig as _hd
                p = _hd.devig(odds, method, 1)
                if p is not None:
                    return np.array(p)
                DEVIG_FALLBACKS['unusable'] += 1
        except Exception:
            DEVIG_FALLBACKS['error'] += 1      # counted, never raised: one bad family must not lose the fixture
    return np.array(_dv.devig_proportional(odds))


DEVIG_FALLBACKS = {'unusable': 0, 'error': 0}   # groups that fell back to proportional (read by the v7 report)


def _fit_groups(sels, devig_method_of=None):
    """Groups usable for the fit: list of dicts with W, P (n x 121), target (de-vigged, no-push), fam, keys."""
    by = {}
    for s in sels or []:
        if isinstance(s, dict) and s.get('group') is not None:
            by.setdefault(s['group'], []).append(s)
    out = []
    for gid, ss in by.items():
        if len(ss) < 2 or any(s.get('synthetic') or s.get('needs_half') for s in ss):
            continue
        odds = [_odds(s) for s in ss]
        ms = [_masks(s) for s in ss]
        if any(o is None for o in odds) or any(m is None or m[0] != 'ft' for m in ms):
            continue
        W, P = np.stack([m[1] for m in ms]), np.stack([m[2] for m in ms])
        sw, sp, n = W.sum(0), P.sum(0), len(ss)
        if not np.all(((np.abs(sw - 1) < _EPS) & (sp < _EPS)) | ((sw < _EPS) & (np.abs(sp - n) < _EPS))):
            continue                           # not an exhaustive, mutually exclusive split of the scorelines
        out.append(dict(gid=gid, fam=ss[0].get('fam'), keys=[str(s.get('key')) for s in ss], W=W, P=P,
                        odds=odds, target=_target(ss, odds, devig_method_of)))
    return out


def _weights(groups):
    ou = [g for g in groups if g['fam'] == 'Goals O/U' and any(k.startswith('18|O|') for k in g['keys'])]
    main = None
    if ou:
        def over_p(g):
            return float(g['target'][[k.startswith('18|O|') for k in g['keys']].index(True)])
        main = min(ou, key=lambda g: abs(over_p(g) - 0.5))['gid']
    return [2.0 if (g['fam'] == '1X2' or g['gid'] == main) else 1.0 for g in groups]


def _losses(Gs, Wm, Pm, t, w):
    """Weighted MSE for a batch of flattened grids Gs (N, 121)."""
    pw, pp = Gs @ Wm.T, Gs @ Pm.T
    r = pw / np.maximum(1 - pp, 1e-9) - t
    return (r * r * w).sum(axis=1) / w.sum()


def _solve(Wm, Pm, t, w, rho):
    def grid_search(step, lo_h, hi_h, lo_a, hi_a):
        hs = np.arange(lo_h, hi_h + 1e-9, step)
        as_ = np.arange(lo_a, hi_a + 1e-9, step)
        H_, A_ = np.meshgrid(hs, as_, indexing='ij')
        L = _losses(_ft_grids(H_.ravel(), A_.ravel(), rho), Wm, Pm, t, w)
        i = int(np.argmin(L))
        return float(H_.ravel()[i]), float(A_.ravel()[i]), float(L[i])

    if _minimize is None:
        lh, la, _ = grid_search(0.05, LAM_LO, LAM_HI, LAM_LO, LAM_HI)
        lh, la, f = grid_search(0.005, max(LAM_LO, lh - 0.05), min(LAM_HI, lh + 0.05),
                                max(LAM_LO, la - 0.05), min(LAM_HI, la + 0.05))
        return lh, la, f
    lh, la, f0 = grid_search(0.25, LAM_LO, LAM_HI, LAM_LO, LAM_HI)

    def loss(x):
        return float(_losses(_ft_grids([x[0]], [x[1]], rho), Wm, Pm, t, w)[0])
    r = _minimize(loss, np.array([lh, la]), method='L-BFGS-B', bounds=[(LAM_LO, LAM_HI)] * 2,
                  options={'ftol': 1e-15, 'gtol': 1e-11, 'maxiter': 200})
    if r.fun <= f0:
        return float(r.x[0]), float(r.x[1]), float(r.fun)
    return lh, la, f0


def _devig_1x2(sels):
    """{'1','X','2'} proportional and Shin, from the real 1X2 market (None when it is not fully priced)."""
    oc = {}
    for s in sels or []:
        if isinstance(s, dict) and s.get('fam') == '1X2' and not s.get('synthetic'):
            code = str(s.get('key') or '').split('|')[-1]
            if code in ('1', 'X', '2') and _odds(s):
                oc[code] = _odds(s)
    if len(oc) != 3:
        return None, None
    codes = ('1', 'X', '2')
    odds = [oc[k] for k in codes]
    prop = dict(zip(codes, _dv.devig_proportional(odds)))
    try:
        shin = dict(zip(codes, _dv.devig_shin(odds)))
    except _dv.DevigInputError:
        shin = None
    return prop, shin


def fit_fixture(sels, *, rho=None, h1_share=None, devig_method_of=None) -> FixtureFit | None:
    """Fit (lh, la) to one fixture's real prices. None when there is too little data: the fit needs a 1X2 market or
    at least one total-goals O/U line, and at least two usable groups in all. ``devig_method_of`` (optional,
    selection -> method name) picks the margin-removal method per group; default = proportional, as before."""
    groups = _fit_groups(sels, devig_method_of)
    has_core = any(g['fam'] == '1X2' or g['fam'] == 'Goals O/U' for g in groups)
    if len(groups) < 2 or not has_core:
        return None
    rho = float(rho) if isinstance(rho, (int, float)) and math.isfinite(rho) else None
    s1 = float(h1_share) if isinstance(h1_share, (int, float)) and 0.05 <= h1_share <= 0.95 else H1_SHARE_DEFAULT
    Wm = np.vstack([g['W'] for g in groups])
    Pm = np.vstack([g['P'] for g in groups])
    t = np.concatenate([g['target'] for g in groups])
    w = np.concatenate([np.full(len(g['keys']), wt) for g, wt in zip(groups, _weights(groups))])
    lh, la, mse = _solve(Wm, Pm, t, w, rho)
    rmse = math.sqrt(max(mse, 0.0))
    prop, shin = _devig_1x2(sels)
    return FixtureFit(lh=lh, la=la, rho=rho, h1_share=s1, fit_rmse=rmse, inconsistent=rmse > RMSE_MAX,
                      n_groups=len(groups), devig_1x2=prop, shin_1x2=shin)


# =====================================================================  pricing
def price(fit, sel) -> tuple[float, float] | None:
    """(p_win, p_push), unconditional, from the fitted grid. None for corners / cards / goal-order / unpriceable."""
    if fit is None or not isinstance(sel, dict):
        return None
    m = _masks(sel)
    if m is None:
        return None
    kind, W, P = m
    g = _ft_grid(fit.lh, fit.la, fit.rho) if kind == 'ft' else _half_tensor(fit.lh, fit.la, fit.h1_share)
    return float(W @ g), float(P @ g)


def _r4(x):
    return None if x is None else round(float(x), 4)


def leg_block(fit, sel, odds, p_stats, p_mkt, source='snapshot') -> dict | None:
    """The packet's ``market_model`` block for one leg. p_mm is conditional on no push (the engine's p_comb
    convention); ev_mm = odds * p_win + push - 1. None when the selection cannot be priced."""
    pr = price(fit, sel)
    if pr is None:
        return None
    p_win, push = pr
    if push >= 1 - 1e-12:
        return None
    p_mm = p_win / (1 - push)
    try:
        ev = float(odds) * p_win + push - 1
    except (TypeError, ValueError):
        ev = None
    gap = (lambda p: None if p is None else p - p_mm)
    return {'lh': _r4(fit.lh), 'la': _r4(fit.la), 'fit_rmse': _r4(fit.fit_rmse), 'inconsistent': bool(fit.inconsistent),
            'source': source, 'p_mm': _r4(p_mm), 'p_win_mm': _r4(p_win), 'push_mm': _r4(push), 'ev_mm': _r4(ev),
            'gap_stats_mm': _r4(gap(p_stats)), 'gap_mkt_mm': _r4(gap(p_mkt))}


def fixture_models(ctx_sels_by_eid: dict, rho_fn=None, h1_share=None) -> dict:
    """{eventId: FixtureFit | None}. Each value is a selection list, or a (ctx, selections) tuple from the engine
    (ctx gives the league for rho_for_league and the league first-half share ``s1``). ``rho_fn(eventId)``, when
    given, replaces the rho_for_league lookup. Never raises: a failing fixture is logged to stderr and gets None."""
    out = {}
    try:
        items = list(ctx_sels_by_eid.items())
    except Exception as exc:
        print(f'[market-model] bad input: {type(exc).__name__}: {exc}', file=sys.stderr)
        return out
    for eid, v in items:
        try:
            ctx, sels = (v[0], v[1]) if isinstance(v, tuple) and len(v) == 2 else (None, v)
            ctx = ctx if isinstance(ctx, dict) else {}
            e = ctx.get('e') if isinstance(ctx.get('e'), dict) else {}
            rho = rho_fn(eid) if rho_fn else rho_for_league(e.get('leagueId'), e.get('league'))
            s1 = h1_share if h1_share is not None else ctx.get('s1')
            out[eid] = fit_fixture(sels if isinstance(sels, (list, tuple)) else [], rho=rho, h1_share=s1)
        except Exception as exc:
            print(f'[market-model] {eid}: {type(exc).__name__}: {exc}', file=sys.stderr)
            out[eid] = None
    return out


# =====================================================================  Dixon-Coles rho per league
_RHO_CACHE: dict = {}


def _rho_table():
    try:
        mt = RHO_FILE.stat().st_mtime
    except OSError:
        return {}
    hit = _RHO_CACHE.get(str(RHO_FILE))
    if hit and hit[0] == mt:
        return hit[1]
    try:
        tab = json.loads(RHO_FILE.read_text(encoding='utf-8')).get('rhoByLeague') or {}
    except Exception as exc:
        print(f'[market-model] rho file unreadable: {exc}', file=sys.stderr)
        tab = {}
    _RHO_CACHE[str(RHO_FILE)] = (mt, tab)
    return tab


def rho_for_league(league_id, league_name=None) -> float | None:
    """Per-league Dixon-Coles rho from tools/fit_rho_byleague.py's output (``rhoByLeague``, keys = lowercased league
    name). Only when HFPTS_MM_DC=on (default off -> None). Missing file / league -> None."""
    if (os.environ.get('HFPTS_MM_DC') or 'off').strip().lower() != 'on':
        return None
    tab = _rho_table()
    for k in (league_name, league_id):
        if k:
            v = tab.get(str(k).strip().lower())
            if isinstance(v, (int, float)) and math.isfinite(v):
                return float(v)
    return None
