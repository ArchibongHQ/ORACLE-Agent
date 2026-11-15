"""Refund (push) chance model for every push-capable market (ORACLE v6 Phase 2, Set 6, owner decision 32).

Interface (other builders code against it - keep exact):
    push_capable(sel) -> bool
    push_probs(event, sels) -> {sel_key: {"p_win": float, "p_push": float, "source": "grid" | "corners_nb" | "devig"}}

``p_win`` and ``p_push`` are UNCONDITIONAL and are *stake fractions*: p_win + p_push + p_lose = 1 and the expected return
of one unit staked is exactly ``odds * p_win + p_push - 1``. For whole lines they are plain chances. For a quarter line
the stake is two half-stakes on the two neighbouring lines (x - 0.25, x + 0.25), each settled on its own (penaltyblog,
grading.grade_asian_handicap / grade_asian_total). A half-win cell contributes 0.5 to p_win and 0.5 to p_push (half
the stake wins, half is refunded: return 0.5*odds + 0.5); a half-loss cell contributes 0.5 to p_push and 0.5 to p_lose
(return 0.5). So for quarter lines p_push is the expected refunded stake fraction, not a plain chance.

Selections are recognised by their key (``hfpts_selection_engine.build_selections`` / ``corner_selections`` grammar):
    11|home, 11|away                         Draw No Bet                       family dnb
    12|<desc>, 13|<desc>                     Home / Away No Bet                family no_bet
    16|<home|away>|<x>                       Asian handicap (x given to side)  ah_whole / ah_quarter
    18|<O|U>|<x>                             total goals                       total_*
    19|.., 20|..                             home / away team goals            team_total_*
    68|.., 90|..                             1st / 2nd half total goals        half_total_*
    69|.., 70|.., 91|.., 92|..               1st / 2nd half team goals         half_team_total_*
    166|..                                   total corners                     corners_total_*
    900300|.., 900301|..                     home / away corners               corners_team_*
Half lines (x.5) never refund: not push-capable.

Method
  Goals: the fixture's own goals grid, ``hfpts_market_model.fit_fixture`` on the event's selections (independent
  Poisson rates fitted to the de-vigged prices; Dixon-Coles rho from rho_for_league, default off). Refund chance = grid
  mass of the cells where the settled margin is exactly 0 (P(diff == -x), P(total == n), P(draw) for DNB). Half-time
  markets use the model's half tensor (first-half share h1_share). Source "grid".
  Fallback ("devig"): when the grid fit is missing or inconsistent (fit_rmse > RMSE_MAX), a selection that has a priced
  partner in its market is priced as p_push = the measured historical refund rate of that family and line
  (PUSH_RATE_TABLE, from ``validate``), p_win = de-vigged no-push chance * (1 - p_push). No table entry -> omitted.
  Corners: negative binomial with variance = phi * mean (Yip et al. 2024 report corner over-dispersion). phi per scope
  (total / team) is fitted by maximum likelihood on settled fixtures (``validate``) and stored in CORNER_PHI. The mean
  of each fixture is solved from that fixture's own corner over/under prices (all lines, de-vigged proportionally,
  least squares); fit rmse > CORNER_RMSE_MAX -> omitted. Source "corners_nb".
  No manufactured value: when the selection's market overround s is known, p_win is capped so that
  odds * p_win + p_push <= s (the expected return can exceed the fair, vig-free return by no more than the margin).
  Families not in ENABLED_FAMILIES (set from the real-data validation) are omitted.

CLI: ``python -m tools.hfpts_push validate [--archive DIR] [--results DIR] [--out .tmp/push_validation.json]``
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from tools import hfpts_market_model as MM
except ImportError:                     # run with tools/ on sys.path
    import hfpts_market_model as MM

try:
    from scipy.optimize import minimize_scalar as _minimize_scalar
except Exception:                       # pragma: no cover - scipy is installed on the box
    _minimize_scalar = None

_EPS = 1e-9
CORNER_RMSE_MAX = 0.03      # corner mean fit: rmse (probability units) above this -> unpriceable
CORNER_K_MAX = 60           # pmf support 0..60 corners
CORNER_MU_BOUNDS = (0.2, 30.0)
#: variance / mean of corner counts, fitted by validate() (MLE given the market-implied fixture means). 1.0 = Poisson.
CORNER_PHI = {'total': 1.2, 'team': 1.0}      # validate 2026-11-12: MLE 1.2 total (both folds), 1.0 (Poisson) team
#: Measured refund (stake-fraction) rate per family / home-perspective line, from validate(); used only by the devig
#: fallback. {family: {line_key: rate}}; line_key '' = the family's pooled rate.
PUSH_RATE_TABLE: dict = {        # validate 2026-11-12, 23 days, 4,465 fixtures; enabled whole-line families only
    'no_bet': {'12': 0.462, '13': 0.3087, '': 0.3854},
    'total_whole': {'18|1': 0.1715, '18|2': 0.234, '18|3': 0.2272, '18|4': 0.1527, '18|5': 0.1071, '18|6': 0.0748, '': 0.1788},
    'team_total_whole': {'19|1': 0.3224, '19|2': 0.251, '19|3': 0.1354, '19|4': 0.0792, '19|5': 0.0412, '19|6': 0.0541,
                         '20|1': 0.3429, '20|2': 0.2293, '20|3': 0.1019, '20|4': 0.0595, '20|5': 0.0437, '': 0.2228},
    'half_team_total_whole': {'69|1': 0.3571, '69|2': 0.1356, '69|3': 0.0424, '70|1': 0.3077, '70|2': 0.1033, '70|3': 0.0197,
                              '91|1': 0.3424, '91|2': 0.1734, '91|3': 0.0571, '92|1': 0.3325, '92|2': 0.1445, '92|3': 0.0352,
                              '': 0.2105},
}
#: Families push_probs prices (validation decides; see validate()).
#: Gate (validate 2026-11-12): >= 50 fixtures, fixture-clustered 95% CI of observed - predicted refund covers 0, Brier
#: <= the other-fold (family, line) base rate, and - where real priced legs exist - the realised - expected return CI
#: covers 0. Failed: dnb, ah_whole, half_total_whole (return over-stated: CI below 0), ah_quarter (refund under-predicted
#: 0.8 pt), corners_team_whole (refund over-predicted 1.2 pt). No validation rows (never offered, not generated):
#: team_total_quarter, half_total_quarter, half_team_total_quarter, corners_team_quarter.
ENABLED_FAMILIES = frozenset({'no_bet', 'total_whole', 'total_quarter', 'team_total_whole', 'half_team_total_whole',
                              'corners_total_whole', 'corners_total_quarter'})
DEFAULT_MAX_OVERROUND = 1.25

_TOT = {'18': ('ft', 't'), '19': ('ft', 'h'), '20': ('ft', 'a'), '68': ('h1', 't'), '90': ('h2', 't'),
        '69': ('h1', 'h'), '70': ('h1', 'a'), '91': ('h2', 'h'), '92': ('h2', 'a')}
_COR = {'166': 't', '900300': 'h', '900301': 'a'}
_TOT_FAM = {'18': 'total', '19': 'team_total', '20': 'team_total', '68': 'half_total', '90': 'half_total',
            '69': 'half_team_total', '70': 'half_team_total', '91': 'half_team_total', '92': 'half_team_total'}
ALL_FAMILIES = frozenset(['dnb', 'no_bet'] + [f'{b}_{k}' for b in ('ah', 'total', 'team_total', 'half_total',
                          'half_team_total', 'corners_total', 'corners_team') for k in ('whole', 'quarter')])


# =====================================================================  key grammar
def _line_kind(x):
    if abs(x - round(x)) < _EPS:
        return 'whole'
    if abs(x * 4 - round(x * 4)) < _EPS and abs(x * 2 - round(x * 2)) > _EPS:
        return 'quarter'
    return None


def _res_set(desc):
    t = str(desc).lower()
    return {c for w, c in (('home', '1'), ('draw', 'X'), ('away', '2')) if w in t}


def _parse(sel):
    """Parsed selection dict or None when the key is not a push-capable market."""
    if not isinstance(sel, dict):
        return None
    p = str(sel.get('key') or '').split('|')
    mid = p[0]
    try:
        if mid == '11' and len(p) >= 2 and p[1] in ('home', 'away'):
            return dict(mid=mid, kind='ah', scope='ft', side=p[1], x=0.0, lk='whole', family='dnb')
        if mid in ('12', '13') and len(p) >= 2:
            tgt = _res_set(p[1])
            void = '1' if mid == '12' else '2'
            if not tgt or void in tgt:
                return None
            return dict(mid=mid, kind='nobet', scope='ft', tgt=frozenset(tgt), void=void, lk='whole', family='no_bet')
        if mid == '16' and len(p) >= 3 and p[1] in ('home', 'away'):
            x = float(p[2]); lk = _line_kind(x)
            return dict(mid=mid, kind='ah', scope='ft', side=p[1], x=x, lk=lk, family=f'ah_{lk}') if lk else None
        if (mid in _TOT or mid in _COR) and len(p) >= 3 and p[1] in ('O', 'U'):
            x = float(p[2]); lk = _line_kind(x)
            if not lk or x < 0:
                return None
            if mid in _TOT:
                scope, who = _TOT[mid]
                return dict(mid=mid, kind='tot', scope=scope, who=who, side=p[1], x=x, lk=lk, family=f'{_TOT_FAM[mid]}_{lk}')
            who = _COR[mid]
            return dict(mid=mid, kind='cor', scope='ft', who=who, side=p[1], x=x, lk=lk,
                        family=f'corners_{"total" if who == "t" else "team"}_{lk}')
    except (ValueError, TypeError):
        return None
    return None


def push_capable(sel) -> bool:
    """True when the selection's market can refund (DNB / No Bet, whole or quarter handicap and total lines)."""
    return _parse(sel) is not None


def family_of(sel):
    q = _parse(sel)
    return q['family'] if q else None


def _sub_lines(x, lk):
    return (x,) if lk == 'whole' else (x - 0.25, x + 0.25)


def _wp_from_margin(margin_fn, q):
    """(W, P) stake-fraction arrays: average over the sub-lines of 1[margin > 0], 1[margin == 0]."""
    subs = _sub_lines(q['x'], q['lk'])
    W = P = 0.0
    for v in subs:
        m = margin_fn(v)
        W = W + (m > _EPS).astype(float)
        P = P + (np.abs(m) <= _EPS).astype(float)
    return W / len(subs), P / len(subs)


def outcome_wp(q, H, A, h1=None, a1=None):
    """(W, P) stake fractions of parsed selection q on score arrays (or scalars). Half scopes need h1/a1."""
    H = np.asarray(H, float); A = np.asarray(A, float)
    if q['kind'] == 'nobet':
        r = np.where(H > A, '1', np.where(A > H, '2', 'X'))
        P = (r == q['void']).astype(float)
        W = np.isin(r, list(q['tgt'])).astype(float) * (1 - P)
        return W, P
    if q['kind'] == 'ah':
        d = (H - A) if q['side'] == 'home' else (A - H)
        return _wp_from_margin(lambda v: d + v, q)
    if q['scope'] == 'ft':
        x_, y_ = H, A
    else:
        h1 = np.asarray(h1, float); a1 = np.asarray(a1, float)
        x_, y_ = (h1, a1) if q['scope'] == 'h1' else (H - h1, A - a1)
    c = x_ + y_ if q['who'] == 't' else (x_ if q['who'] == 'h' else y_)
    return _wp_from_margin(lambda v: (c - v) if q['side'] == 'O' else (v - c), q)


# =====================================================================  goals grid
_HI = np.array(MM._HALF_IDX, float)
_HALF_H, _HALF_A, _HALF_H1, _HALF_A1 = _HI[:, 0] + _HI[:, 2], _HI[:, 1] + _HI[:, 3], _HI[:, 0], _HI[:, 1]
_GMASK: dict = {}


def _goal_masks(q):
    ck = tuple(sorted((k, str(v)) for k, v in q.items()))
    m = _GMASK.get(ck)
    if m is None:
        if q['scope'] == 'ft':
            m = ('ft',) + outcome_wp(q, MM._FT_H, MM._FT_A)
        else:
            m = ('half',) + outcome_wp(q, _HALF_H, _HALF_A, _HALF_H1, _HALF_A1)
        if len(_GMASK) > 5000:
            _GMASK.clear()
        _GMASK[ck] = m
    return m


def grid_wp(fit, q):
    """(p_win, p_push) of parsed goal selection q from a FixtureFit (same grids as hfpts_market_model.price)."""
    kind, W, P = _goal_masks(q)
    g = MM._ft_grid(fit.lh, fit.la, fit.rho) if kind == 'ft' else MM._half_tensor(fit.lh, fit.la, fit.h1_share)
    return float(W @ g), float(P @ g)


# =====================================================================  corners: negative binomial
def nb_pmf(mu, phi, kmax=CORNER_K_MAX):
    """pmf 0..kmax of a count with mean mu and variance phi*mu (NB; Poisson when phi <= 1). Renormalised on 0..kmax."""
    k = np.arange(kmax + 1, dtype=float)
    mu = max(float(mu), 1e-9)
    if phi <= 1 + 1e-9:
        lp = -mu + k * math.log(mu) - np.array([math.lgamma(v + 1) for v in k])
    else:
        r = mu / (phi - 1)              # size
        p = 1 / phi                     # success prob (scipy nbinom(n=r, p) convention)
        lg = np.array([math.lgamma(v + r) - math.lgamma(v + 1) for v in k]) - math.lgamma(r)
        lp = lg + r * math.log(p) + k * math.log1p(-p)
    f = np.exp(lp)
    return f / f.sum()


def corner_quotes(event, who):
    """[(line, target_cond_over)] from the event's corner over/under markets for who in t/h/a (proportional de-vig;
    whole lines give the no-push Over chance). Markets with overround outside (1, 1.25] are skipped."""
    mid = {'t': '166', 'h': '900300', 'a': '900301'}[who]
    out = []
    for m in ((event or {}).get('odds') or {}).get('allMarkets') or []:
        if str(m.get('id')) != mid:
            continue
        sp = str(m.get('specifier') or '')
        try:
            L = float(sp.split('total=')[1].split('|')[0])
        except (IndexError, ValueError):
            continue
        ov = un = None
        for o in m.get('outcomes') or []:
            try:
                od = float(o.get('odds'))
            except (TypeError, ValueError):
                continue
            d = str(o.get('desc') or '').lower()
            if od > 1 and d.startswith('over'):
                ov = od
            elif od > 1 and d.startswith('under'):
                un = od
        if not ov or not un:
            continue
        s = 1 / ov + 1 / un
        if not (1.0 < s <= DEFAULT_MAX_OVERROUND) or _line_kind(L) == 'quarter':
            continue
        out.append((L, (1 / ov) / s))
    return sorted(out)


def _model_cond_over(f, L):
    k = np.arange(len(f))
    if _line_kind(L) == 'whole':
        n = int(round(L))
        pu = f[n] if n < len(f) else 0.0
        return float(f[k > n].sum() / max(1 - pu, 1e-12))
    return float(f[k > L].sum())


def fit_corner_mean(quotes, phi):
    """(mu, rmse) least-squares fit of the NB mean to [(line, cond_over)]; None when no quotes / no scipy."""
    if not quotes or _minimize_scalar is None:
        return None

    def loss(mu):
        f = nb_pmf(mu, phi)
        return sum((_model_cond_over(f, L) - t) ** 2 for L, t in quotes) / len(quotes)
    r = _minimize_scalar(loss, bounds=CORNER_MU_BOUNDS, method='bounded', options={'xatol': 1e-7})
    return float(r.x), math.sqrt(max(float(r.fun), 0.0))


def corner_wp(mu, phi, q):
    f = nb_pmf(mu, phi)
    k = np.arange(len(f))
    W, P = _wp_from_margin(lambda v: (k - v) if q['side'] == 'O' else (v - k), q)
    return float(W @ f), float(P @ f)


# =====================================================================  helpers
def _odds(sel):
    try:
        o = float(sel.get('odds'))
    except (TypeError, ValueError):
        return None
    return o if math.isfinite(o) and o > 1 else None


def _group_overround(sel, sels):
    """(overround s, de-vigged share of sel) of sel's market group, or (None, None) without a priced partner."""
    g = sel.get('group')
    if g is None:
        return None, None
    ss = [s for s in sels if isinstance(s, dict) and s.get('group') == g and _odds(s) and not s.get('synthetic')]
    if len(ss) < 2 or not _odds(sel):
        return None, None
    s = sum(1 / _odds(x) for x in ss)
    return s, (1 / _odds(sel)) / s


def _line_key(q):
    """Home-perspective line key of the refund event (both sides of one market share it)."""
    if q['kind'] == 'ah':
        x = (q['x'] if q['side'] == 'home' else -q['x']) + 0.0      # + 0.0: no '-0' key
        return f"{q['mid']}|{x:g}"
    if q['kind'] == 'nobet':
        return q['mid']
    return f"{q['mid']}|{q['x']:g}"


def _clamp(pw, pp, odds, s):
    """No manufactured value: odds * p_win + p_push <= s (market overround). Also p_win + p_push <= 1."""
    pp = min(max(pp, 0.0), 1.0)
    pw = min(max(pw, 0.0), 1.0 - pp)
    if odds and s:
        pw = min(pw, max(0.0, (s - pp) / odds))
    return pw, pp


# =====================================================================  public
def push_probs(event, sels, *, enabled=None, corner_phi=None, fit=None) -> dict:
    """{sel_key: {"p_win", "p_push", "source"}} for every push-capable selection of ``sels`` that can be priced.
    ``enabled`` (default ENABLED_FAMILIES), ``corner_phi`` (default CORNER_PHI) and a pre-computed goals ``fit`` are
    for validation / tests. Never raises."""
    enabled = ENABLED_FAMILIES if enabled is None else enabled
    phi = CORNER_PHI if corner_phi is None else corner_phi
    sels = [s for s in (sels or []) if isinstance(s, dict)]
    out = {}
    todo = [(s, _parse(s)) for s in sels]
    todo = [(s, q) for s, q in todo if q and q['family'] in enabled]
    if not todo:
        return out
    gfit, cfit = fit, {}
    need_goals = any(q['kind'] != 'cor' for _, q in todo)
    if need_goals and gfit is None:
        try:
            gfit = MM.fit_fixture(sels, rho=MM.rho_for_league((event or {}).get('leagueId'), (event or {}).get('league')))
        except Exception as exc:
            print(f'[push] grid fit failed: {type(exc).__name__}: {exc}', file=sys.stderr)
            gfit = None
    grid_ok = gfit is not None and not gfit.inconsistent
    for s, q in todo:
        try:
            res = None
            s_over, share = _group_overround(s, sels)
            if q['kind'] == 'cor':
                scope = 'total' if q['who'] == 't' else 'team'
                if q['who'] not in cfit:
                    cfit[q['who']] = fit_corner_mean(corner_quotes(event, q['who']), phi[scope])
                cf = cfit[q['who']]
                if cf and cf[1] <= CORNER_RMSE_MAX:
                    res = corner_wp(cf[0], phi[scope], q) + ('corners_nb',)
            elif grid_ok:
                res = grid_wp(gfit, q) + ('grid',)
            elif share is not None:
                tab = PUSH_RATE_TABLE.get(q['family']) or {}
                rate = tab.get(_line_key(q), tab.get(''))
                if rate is not None and q['lk'] == 'whole':   # quarter lines: the refund mass is side-dependent
                    res = (share * (1 - rate), rate, 'devig')
            if res is None:
                continue
            pw, pp = _clamp(res[0], res[1], _odds(s), s_over)
            if not (math.isfinite(pw) and math.isfinite(pp)):
                continue
            out[str(s.get('key'))] = {'p_win': pw, 'p_push': pp, 'source': res[2]}
        except Exception as exc:
            print(f"[push] {s.get('key')}: {type(exc).__name__}: {exc}", file=sys.stderr)
    return out


# =====================================================================  validation (real data, read-only)
PROD_TMP = Path(r'C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp')
BANDS = [0.0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 1.0001]


def _hyp_sels(event):
    """Hypothetical push-capable keys used only to validate families SportyBet does not offer: team / half-team whole
    goal lines and corner whole lines next to each offered half line, quarter lines next to the main AH / total line."""
    keys = set()
    main = {}
    for m in ((event.get('odds') or {}).get('allMarkets') or []):
        mid = str(m.get('id')); sp = str(m.get('specifier') or '')
        try:
            L = float(sp.split('=')[1].split('|')[0]) if '=' in sp else None
        except ValueError:
            continue
        if L is None or _line_kind(L) is not None:
            continue                                                  # half lines only
        if mid in ('19', '20', '69', '70', '91', '92', '166', '900300', '900301'):
            for n in (L - 0.5, L + 0.5):
                if n >= 1:
                    keys.add(f'{mid}|O|{n:g}')
        if mid in ('16', '18', '166'):
            od = [float(o['odds']) for o in m.get('outcomes') or [] if o.get('odds') and float(o['odds']) > 1]
            if len(od) == 2:
                gap = abs(1 / od[0] / (1 / od[0] + 1 / od[1]) - 0.5)
                if mid not in main or gap < main[mid][0]:
                    main[mid] = (gap, L)
    for mid, (_, L) in main.items():
        for x in (L - 0.25, L + 0.25):
            keys.add(f'16|home|{x:g}' if mid == '16' else f'{mid}|O|{x:g}')
    return [{'key': k, 'hyp': True} for k in sorted(keys)]


def _load_results(results_dir):
    res = {}
    for f in sorted(Path(results_dir).glob('results_*.json')):
        try:
            d = json.loads(f.read_text(encoding='utf-8'))
        except Exception:
            continue
        for r in d.get('results') or []:
            if r.get('event_id') and isinstance(r.get('home_goals'), int) and isinstance(r.get('away_goals'), int):
                res[r['event_id']] = r
    return res


def _collect(archive, results_dir, log, only_days=None):
    """Per fixture: goal-grid predictions (all families, phi irrelevant), corner quotes and the observed result."""
    os.environ.setdefault('HFPTS_ENRICH', 'off')
    try:
        from tools import hfpts_selection_engine as H
    except ImportError:
        import hfpts_selection_engine as H
    from tools.settlement import book_as_grade as BG, grading as GR
    results = _load_results(results_dir)
    days = sorted({p.name[len('sportybet_'):len('sportybet_') + 10] for p in Path(archive).glob('sportybet_*.json.gz')})
    fx = {}
    disagree = [0, 0]
    import gc
    for day in days:
        if only_days and day not in only_days:
            continue
        evs = None
        gc.collect()
        p = Path(archive) / f'sportybet_{day}.json.gz'
        if not p.exists():
            continue
        try:
            with gzip.open(p, 'rt', encoding='utf-8') as fh:
                evs = json.load(fh).get('events') or []
        except Exception as exc:
            log(f'{day}: unreadable {type(exc).__name__} {exc}')
            continue
        n0 = 0
        for e in evs:
            r = results.get(e.get('eventId'))
            if not r:
                continue
            try:
                sels = H.build_selections({'e': e, 'ou': {}, 'sc': {}, 'lg': {}})
            except Exception as exc:
                log(f"{e.get('eventId')}: build_selections {type(exc).__name__}")
                continue
            fit = MM.fit_fixture(sels)
            real = [s for s in sels if push_capable(s)]
            hyp = _hyp_sels(e)
            pr = push_probs(e, real + hyp, enabled=ALL_FAMILIES - {f for f in ALL_FAMILIES if f.startswith('corners')},
                            fit=fit) if fit and not fit.inconsistent else {}
            H_, A_ = r['home_goals'], r['away_goals']
            h1, a1 = r.get('home_goals_ht'), r.get('away_goals_ht')
            cor = r.get('corners') or {}
            rows = []
            for s in real + hyp:
                q = _parse(s)
                if not q:
                    continue
                if q['scope'] != 'ft' and not (isinstance(h1, int) and isinstance(a1, int)):
                    continue
                if q['kind'] == 'cor':
                    if not (isinstance(cor.get('home'), int) and isinstance(cor.get('away'), int)):
                        continue
                    ch, ca = cor['home'], cor['away']
                    yw, yp = outcome_wp(dict(q, kind='tot', scope='ft'), ch, ca)
                else:
                    yw, yp = outcome_wp(q, H_, A_, h1 if h1 is not None else 0, a1 if a1 is not None else 0)
                k = str(s['key'])
                row = dict(key=k, fam=q['family'], lkey=_line_key(q), real=not s.get('hyp'),
                           odds=_odds(s), yw=float(yw), yp=float(yp))
                if k in pr:
                    row.update(pw=pr[k]['p_win'], pp=pr[k]['p_push'])
                if row['real'] and s.get('book_as') and q['kind'] != 'cor':
                    mr = GR.MatchResult(home_goals=H_, away_goals=A_, home_goals_ht=h1, away_goals_ht=a1)
                    g, _ = BG.grade_book_as(s['book_as'], mr, row['odds'])
                    if g is not None:
                        frac = {'win': (1, 0), 'half-win': (0.5, 0.5), 'push': (0, 1), 'half-loss': (0, 0.5), 'loss': (0, 0)}[g.outcome]
                        disagree[0] += 1
                        disagree[1] += int(abs(frac[0] - yw) > 1e-9 or abs(frac[1] - yp) > 1e-9)
                rows.append(row)
            fx[e['eventId']] = dict(day=day, league=e.get('league'), rows=rows,
                                    fit=None if fit is None else [fit.lh, fit.la, fit.fit_rmse, bool(fit.inconsistent)],
                                    cq={w: corner_quotes(e, w) for w in ('t', 'h', 'a')},
                                    cor=[cor.get('home'), cor.get('away')])
            n0 += 1
        log(f'{day}: {len(evs)} events, {n0} with results')
    return fx, disagree


def _fit_phi(fxs, scope, grid=None):
    """MLE of phi given each fixture's market-implied mean (mean refitted per phi)."""
    grid = grid or [1.0, 1.05, 1.1, 1.15, 1.2, 1.25, 1.3, 1.4, 1.5, 1.7]
    best = None
    whos = ('t',) if scope == 'total' else ('h', 'a')
    for phi in grid:
        ll, n = 0.0, 0
        for f in fxs:
            if not all(isinstance(c, int) for c in f['cor']):
                continue
            for w in whos:
                cf = fit_corner_mean(f['cq'][w], phi)
                if not cf or cf[1] > CORNER_RMSE_MAX:
                    continue
                y = f['cor'][0] + f['cor'][1] if w == 't' else f['cor'][0 if w == 'h' else 1]
                pm = nb_pmf(cf[0], phi)
                ll += math.log(max(pm[min(y, CORNER_K_MAX)], 1e-300)); n += 1
        if n and (best is None or ll > best[1]):
            best = (phi, ll, n)
    return best


def _cluster_ci(vals_by_fx):
    """mean and fixture-clustered 95% CI of per-row values: {eid: [values]}."""
    tot = sum(sum(v) for v in vals_by_fx.values()); n = sum(len(v) for v in vals_by_fx.values())
    G = len(vals_by_fx)
    if n == 0:
        return None, None, None
    m = tot / n
    if G < 2:
        return m, None, None
    var = sum((sum(v) - m * len(v)) ** 2 for v in vals_by_fx.values()) / n ** 2 * G / (G - 1)
    se = math.sqrt(var)
    return m, m - 1.96 * se, m + 1.96 * se


def _r(x, d=4):
    return None if x is None else round(x, d)


def _analyse(fx):
    eids = sorted(fx)
    days = sorted({fx[e]['day'] for e in eids})
    half = days[len(days) // 2]
    fold = {e: int(fx[e]['day'] >= half) for e in eids}
    # corners: phi cross-fitted on the other fold, then corner predictions per row
    phi_fold = {}
    for k in (0, 1):
        other = [fx[e] for e in eids if fold[e] != k]
        phi_fold[k] = {sc: (_fit_phi(other, sc) or (1.0,))[0] for sc in ('total', 'team')}
    phi_all = {sc: _fit_phi([fx[e] for e in eids], sc) for sc in ('total', 'team')}
    for e in eids:
        f = fx[e]; ph = phi_fold[fold[e]]; cache = {}
        for row in f['rows']:
            if not row['fam'].startswith('corners'):
                continue
            q = _parse({'key': row['key']}); sc = 'total' if q['who'] == 't' else 'team'
            if q['who'] not in cache:
                cache[q['who']] = fit_corner_mean(f['cq'][q['who']], ph[sc])
            cf = cache[q['who']]
            if cf and cf[1] <= CORNER_RMSE_MAX:
                row['pw'], row['pp'] = corner_wp(cf[0], ph[sc], q)
    # refund rows: one per (fixture, refund event)
    ref = {}
    for e in eids:
        seen = set()
        for row in fx[e]['rows']:
            if 'pp' not in row:
                continue
            k = (row['fam'], row['lkey'])
            if k in seen:
                continue
            seen.add(k)
            ref.setdefault(row['fam'], []).append((e, row))
    # baseline: refund rate of the same (family, line) in the other fold, else the family's other-fold rate
    base = {}
    for fam, rs in ref.items():
        for k in (0, 1):
            other = [r for e, r in rs if fold[e] != k]
            by = {}
            for r in other:
                by.setdefault(r['lkey'], []).append(r['yp'])
            fam_rate = sum(r['yp'] for r in other) / len(other) if other else None
            base[(fam, k)] = ({lk: sum(v) / len(v) for lk, v in by.items() if len(v) >= 20}, fam_rate)
    table = {}
    for fam in sorted(ref):
        rs = ref[fam]
        pred, obs, dif, bm, bb, bd, cal = {}, {}, {}, {}, {}, {}, {}
        for e, r in rs:
            tab, fr = base[(fam, fold[e])]
            b = tab.get(r['lkey'], fr)
            if b is None:
                continue
            pred.setdefault(e, []).append(r['pp']); obs.setdefault(e, []).append(r['yp'])
            dif.setdefault(e, []).append(r['yp'] - r['pp'])
            bm.setdefault(e, []).append((r['pp'] - r['yp']) ** 2); bb.setdefault(e, []).append((b - r['yp']) ** 2)
            bd.setdefault(e, []).append((r['pp'] - r['yp']) ** 2 - (b - r['yp']) ** 2)
            i = next(j for j in range(len(BANDS) - 1) if BANDS[j] <= r['pp'] < BANDS[j + 1])
            c = cal.setdefault(i, [0, 0.0, 0.0, set()]); c[0] += 1; c[1] += r['pp']; c[2] += r['yp']; c[3].add(e)
        n = sum(len(v) for v in pred.values())
        if not n:
            continue
        d_m, d_lo, d_hi = _cluster_ci(dif)
        b_m, b_lo, b_hi = _cluster_ci(bd)
        real_n = sum(1 for e, r in rs if r['real'])
        table[fam] = dict(n=n, n_fixtures=len(pred), n_real_lines=real_n, n_hypothetical_lines=n - real_n,
                          pred_refund=_r(sum(map(sum, pred.values())) / n), obs_refund=_r(sum(map(sum, obs.values())) / n),
                          obs_minus_pred=_r(d_m), obs_minus_pred_ci95=[_r(d_lo), _r(d_hi)],
                          brier_model=_r(_cluster_ci(bm)[0], 5), brier_baseline=_r(_cluster_ci(bb)[0], 5),
                          brier_diff=_r(b_m, 5), brier_diff_ci95=[_r(b_lo, 5), _r(b_hi, 5)],
                          calibration=[dict(band=f'{BANDS[i]:.2f}-{min(BANDS[i + 1], 1):.2f}', n=c[0], fixtures=len(c[3]),
                                            pred=_r(c[1] / c[0]), obs=_r(c[2] / c[0])) for i, c in sorted(cal.items())])
    # expected vs realised return of real priced push legs (both sides)
    er = {}
    for e in eids:
        for r in fx[e]['rows']:
            if r['real'] and r.get('odds') and 'pp' in r:
                er.setdefault(r['fam'], {}).setdefault(e, []).append(
                    (r['odds'] * r['pw'] + r['pp'] - 1, r['odds'] * r['yw'] + r['yp'] - 1))
    for fam, by in er.items():
        pe = {e: [a for a, _ in v] for e, v in by.items()}
        re_ = {e: [b for _, b in v] for e, v in by.items()}
        df = {e: [b - a for a, b in v] for e, v in by.items()}
        d = _cluster_ci(df)
        table.setdefault(fam, {})['expected_return'] = dict(
            legs=sum(len(v) for v in by.values()), fixtures=len(by), expected=_r(_cluster_ci(pe)[0]),
            realised=_r(_cluster_ci(re_)[0]), realised_minus_expected=_r(d[0]), ci95=[_r(d[1]), _r(d[2])])
    # enable rule (fixed before looking): >= 50 fixtures, obs-pred CI covers 0, Brier not above baseline
    for fam, t in table.items():
        ci = t.get('obs_minus_pred_ci95') or [None, None]
        ok = (t.get('n_fixtures', 0) >= 50 and ci[0] is not None and ci[0] <= 0 <= ci[1]
              and t.get('brier_diff') is not None and t['brier_diff'] <= 0)
        er_ci = (t.get('expected_return') or {}).get('ci95')
        if er_ci and er_ci[0] is not None and not (er_ci[0] <= 0 <= er_ci[1]):
            ok = False      # added after the first run (conservative): priced legs' return must match the model's
        t['enabled'] = bool(ok)
    # measured push-rate table for the devig fallback (pooled over all fixtures; real + hypothetical rows)
    rate = {}
    for fam, rs in ref.items():
        by = {}
        for e, r in rs:
            by.setdefault(r['lkey'], []).append(r['yp'])
        rate[fam] = {lk: _r(sum(v) / len(v)) for lk, v in by.items() if len(v) >= 30}
        rate[fam][''] = _r(sum(r['yp'] for _, r in rs) / len(rs))
    return dict(days=days, fold_split=half, fixtures=len(eids), corner_phi_cv=phi_fold,
                corner_phi_all={k: (None if v is None else dict(phi=v[0], loglik=_r(v[1], 2), n=v[2])) for k, v in phi_all.items()},
                families=table, push_rate_table=rate)


def validate(archive=None, results=None, out=None, days=None):
    archive = Path(archive or PROD_TMP / 'fixtures' / 'archive')
    results = Path(results or PROD_TMP / 'results')
    out = Path(out or Path(__file__).resolve().parents[1] / '.tmp' / 'push_validation.json')
    out.parent.mkdir(parents=True, exist_ok=True)
    cache = out.with_suffix('.cache.json')

    def log(msg):
        print(msg, flush=True)
    if cache.exists():
        fx = json.loads(cache.read_text(encoding='utf-8')); dis = fx.pop('__disagree__')
        if days:                                   # add / refresh only these days (a later snapshot day wins)
            add, d2 = _collect(archive, results, log, only_days=set(days))
            for k, v in add.items():
                if k not in fx or fx[k]['day'] <= v['day']:
                    fx[k] = v
            dis = [dis[0] + d2[0], dis[1] + d2[1]]
            cache.write_text(json.dumps(dict(fx, __disagree__=dis)), encoding='utf-8')
    else:
        fx, dis = _collect(archive, results, log)
        cache.write_text(json.dumps(dict(fx, __disagree__=dis)), encoding='utf-8')
    rep = _analyse(fx)
    rep['settlement_check'] = dict(legs_graded_by_book_as=dis[0], disagreements=dis[1])
    out.write_text(json.dumps(rep, indent=1), encoding='utf-8')
    log(f'wrote {out}')
    return rep


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['validate'])
    ap.add_argument('--archive'); ap.add_argument('--results'); ap.add_argument('--out'); ap.add_argument('--days', nargs='*')
    a = ap.parse_args()
    validate(a.archive, a.results, a.out, a.days)
