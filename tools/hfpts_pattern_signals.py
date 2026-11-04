"""HFPTS pattern signals v2 (2026-11-04): pattern / highest-frequency / trend signals that read the WHOLE acquired history.

PLAIN ENGLISH
-------------
The pattern ranking (`pat_F` / `pat_score` in tools/hfpts_selection_engine.py) averages RAW hit frequencies with the sample
size capped at 10. On most market lines the only frequencies are the two teams' last 5 games, so a 5-from-5 streak scores
100% and wins the slip place. Five games is a coin-flip-sized sample: such streaks regress (winner's curse), which is one
reason the engine's stated probability runs ~3 points above the realised hit rate (docs/method/HFPTS_SHARP_BASELINE_2026-11-04.md).

This module turns every frequency the engine already prices into an EMPIRICAL-BAYES estimate (a "beta-binomial" posterior:
the observed hits plus `m` pseudo-games at a prior rate). The prior is the market's de-vigged probability, mixed with the
league's own base rate for that line when the feed has one. It groups the sources into history WINDOWS - last 5 games,
season (whole-season rates, or the season-table models where a market has no season rate), venue (home/away splits),
long corner history (14-25 games) - and builds the signals from those windows:

* HFPTS_PS_EB      - the pattern frequency is the shrunk estimate of the DEEPEST window (season > long > last 5), with H2H as
                     a half-weight prior, instead of the raw capped average.
* HFPTS_PS_STABLE  - a pattern that holds in every window ranks above a last-5-only streak: the frequency term becomes the
                     mean of the full-history estimate and the WEAKEST window; one window only = a 5-point penalty.
* HFPTS_PS_TREND   - adds trend_w x (last-5 estimate - full-history estimate) to the pattern score (both shrunk, so a
                     5-game swing moves little). Weight env HFPTS_PS_TREND_W (default +0.10; negative = fade the streak).
* HFPTS_PS_CAL     - the calibrated probability `cal_p` (ranking of the Core codes, the Core stop rule, slip P(all win))
                     becomes a fitted logistic map sigma(a + logit(p_mkt) + b*(logit(p_comb) - logit(p_mkt))) instead of
                     the fixed p_mkt + 0.25*(p_comb - p_mkt). (a, b) from env HFPTS_PS_CAL_AB="a,b", else CAL_AB below.

Every flag is default OFF and only changes RANKING (which pattern-qualified legs fill a slip first) or the Core / P(all win)
probability. Odds band, caps, allow-list, qualification (pat_ok) and every EV floor are untouched: the owner's 2026-11-04
decision is "do not tighten the EV floor; improve the signals". All functions are pure functions of one priced row (its
`srcs`, `p_mkt`, `p_comb`); no new data fetch and no change to pricing.
"""
from __future__ import annotations

import math
import os

#: Prior strength in pseudo-games (beta-binomial). 8 is the rel_k of the engine's own reliability curve n/(n+8); the backtest
#: (docs/method/HFPTS_PATTERN_SIGNALS_V2.md) also scores 4 and 16.
M_PRIOR = 8.0
LEAGUE_W = 0.5          # share of the league base rate in the prior when the row carries one (else the market alone)
H2H_W = 0.5             # an H2H meeting counts as half a game of evidence (different seasons / squads)
STAB_PEN = 0.05         # one history window only: the stability term sits this far under the full-history estimate
TREND_CLIP = 0.25
#: Fitted calibration map (a, b). Default (0, 1) = identity on p_comb. Set by the backtest's fit; see the doc.
CAL_AB = (0.0, 1.0)

FLAGS = ('HFPTS_PS_EB', 'HFPTS_PS_STABLE', 'HFPTS_PS_TREND', 'HFPTS_PS_CAL')


def _on(name):
    return (os.environ.get(name) or 'off').strip().lower() in ('on', '1', 'true', 'yes')


def eb_on():
    return _on('HFPTS_PS_EB')


def stable_on():
    return _on('HFPTS_PS_STABLE')


def trend_on():
    return _on('HFPTS_PS_TREND')


def cal_on():
    return _on('HFPTS_PS_CAL')


def any_on():
    return any(_on(f) for f in FLAGS)


def rank_on():
    """True when the pattern frequency term is replaced (EB and / or STABLE)."""
    return eb_on() or stable_on()


def m_prior():
    try:
        return max(0.5, float(os.environ.get('HFPTS_PS_M') or M_PRIOR))
    except ValueError:
        return M_PRIOR


def trend_w():
    try:
        return float(os.environ.get('HFPTS_PS_TREND_W') or 0.10)
    except ValueError:
        return 0.10


def cal_ab():
    v = (os.environ.get('HFPTS_PS_CAL_AB') or '').strip()
    if v:
        try:
            a, b = (float(x) for x in v.split(','))
            return a, b
        except ValueError:
            pass
    return CAL_AB


# ---------------------------------------------------------------------------------------------- windows
SEASON_MODELS = ('venue-split model', 'E:season-table model', 'E:season-venue model', 'E:opponent-quality model')
VENUE_MODELS = ('venue-split model', 'E:season-venue model')


def window_of(s):
    """History window of one priced source, or None (not team evidence / a duplicate of another window).
    recent = last-5 goal rows / L5 corner rows; long = corner history rows (14, or 25 for E:L25); season = whole-season rates;
    venue = home/away season splits; h2h = meetings; league = the league base rate (used as the prior, not as evidence);
    smodel = season-level Poisson models (a season window for markets with no season rate)."""
    n = str(s.get('name') or '')
    kind = s.get('kind')
    if kind == 'model':
        if n in VENUE_MODELS:
            return 'vmodel' if n == 'E:season-venue model' else 'vmodel_base'
        return 'smodel' if n in SEASON_MODELS else None
    if n.startswith('E:'):
        if n.startswith('E:L25 '):
            return 'long25'
        if n.startswith('E:L5 ') and 'corner' in n:
            return 'recent'
        return None                       # E:L10, E:H2H split, first-goal rows: copies of base windows
    if n.endswith(' last games'):
        return 'recent'
    if n == 'H2H':
        return 'h2h'
    if n.startswith('league') or n.startswith('no-league'):
        return 'league'
    if ' venue ' in n or n.startswith('no-home venue') or n.startswith('no-away venue'):
        return 'venue'
    if 'corner' in n:
        return 'long'
    if 'pattern' in n or 'averages' in n or ' avg' in n:
        return 'sderived'                 # derived from the same season matches as the direct rates (never counted twice)
    return 'season'


def _post(k, n, prior, m):
    return (k + m * prior) / (n + m)


def _counts(srcs, win):
    """Pooled (hits, games) of the sources in one window; model sources count as p*n pseudo-games."""
    k = n = 0.0
    for s in srcs:
        if window_of(s) != win:
            continue
        p = s.get('raw', s.get('p'))
        nn = s.get('n') or 0
        if p is None or nn <= 0:
            continue
        k += float(p) * nn
        n += nn
    return k, n


def prior_of(r):
    """Prior rate: the de-vigged market, mixed LEAGUE_W with the league's own rate for this line when the row has one."""
    pm = r['p_mkt']
    lg = [s for s in r.get('srcs') or [] if window_of(s) == 'league' and s.get('raw', s.get('p')) is not None]
    if not lg:
        return pm
    lr = sum(float(s.get('raw', s['p'])) for s in lg) / len(lg)
    return (1 - LEAGUE_W) * pm + LEAGUE_W * lr


def windows(r):
    """{window: (posterior, games)} for the evidence windows of one priced row (cached on the row)."""
    m = m_prior()
    ck = ('_ps_win', m)
    if r.get('_ps_key') == ck:
        return r['_ps_win']
    srcs = r.get('srcs') or []
    pr = prior_of(r)
    out = {}
    for win in ('recent', 'season', 'venue', 'long', 'long25'):
        k, n = _counts(srcs, win)
        if n > 0:
            out[win] = (_post(k, n, pr, m), n)
    # no direct season RATE for this market: a derived season average, else the season-level models stand in. Several
    # models read the SAME season, so they are averaged (mean p at mean n), never pooled.
    for win, alt in (('season', ('sderived', 'smodel')), ('venue', ('vmodel', 'vmodel_base'))):
        for a_ in alt:
            if win in out:
                break
            ms = [s for s in srcs if window_of(s) == a_ and s.get('raw', s.get('p')) is not None and (s.get('n') or 0) > 0]
            if ms:
                p = sum(float(s.get('raw', s['p'])) for s in ms) / len(ms)
                n = sum(float(s['n']) for s in ms) / len(ms)
                out[win] = (_post(p * n, n, pr, m), n)
    if 'long25' in out:                            # the 25-row history is a superset of the 14-row one
        out['long'] = out.pop('long25')
    hk, hn = _counts(srcs, 'h2h')
    out['_h2h'] = (hk * H2H_W, hn * H2H_W)
    out['_prior'] = (pr, m)
    r['_ps_key'], r['_ps_win'] = ck, out
    return out


def deepest(r):
    """Name of the deepest history window of the row: season > long > recent (None when the row has no frequency)."""
    w = windows(r)
    for win in ('season', 'long', 'recent'):
        if win in w:
            return win
    return None


def f_eb(r):
    """Full-history pattern frequency: the deepest window's pooled hits, plus H2H at half weight, shrunk M_PRIOR pseudo-games
    toward the prior. Falls back to the prior itself when the row has no team frequency."""
    w = windows(r)
    d = deepest(r)
    pr, m = w['_prior']
    hk, hn = w['_h2h']
    if d is None:
        return _post(hk, hn, pr, m)
    post, n = w[d]
    k = post * (n + m) - m * pr                   # back to raw hits of the window
    return _post(k + hk, n + hn, pr, m)


def stability(r):
    """Weakest window estimate (recent / season / venue / long); a single window = f_eb - STAB_PEN."""
    w = windows(r)
    ests = [w[x][0] for x in ('recent', 'season', 'venue', 'long') if x in w]
    if len(ests) < 2:
        return f_eb(r) - STAB_PEN
    return min(ests)


def trend(r):
    """Last-5 estimate minus the full-history estimate (both shrunk), clipped; 0 when there is no deeper window."""
    w = windows(r)
    d = deepest(r)
    if 'recent' not in w or d in (None, 'recent'):
        return 0.0
    return max(-TREND_CLIP, min(TREND_CLIP, w['recent'][0] - f_eb(r)))


def rank_F(r):
    """The pattern-frequency term under the flags: EB -> f_eb; STABLE -> mean of (f_eb, weakest window)."""
    f = f_eb(r)
    if stable_on():
        return 0.5 * f + 0.5 * stability(r)
    return f


def score_adj(r):
    """Additive pattern-score term (HFPTS_PS_TREND); 0.0 when off."""
    return trend_w() * trend(r) if trend_on() else 0.0


# ---------------------------------------------------------------------------------------------- calibration
def _logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def cal_map(p_comb, p_mkt, ab=None):
    a, b = ab or cal_ab()
    z = max(-9.0, min(9.0, a + _logit(p_mkt) + b * (_logit(p_comb) - _logit(p_mkt))))
    return 1.0 / (1.0 + math.exp(-z))


def cal_p(r):
    return cal_map(r['p_comb'], r['p_mkt'])


def fit_cal(rows, l2=1.0, iters=60, b0=0.0):
    """(a, b) maximising the Bernoulli log-likelihood of sigma(a + logit(p_mkt) + b*d), d = logit(p_comb) - logit(p_mkt)
    (logit(p_mkt) is an offset: the market is the base forecast). Newton steps with a small ridge l2 pulling a to 0 and b
    to b0 (default 0 = trust the market until the data show the engine's deviation carries information; b0=1 = identity
    on p_comb). rows: iterable of (p_comb, p_mkt, hit 0/1)."""
    data = [(_logit(pm), _logit(pc) - _logit(pm), y) for pc, pm, y in rows]
    a, b = 0.0, b0
    for _ in range(iters):
        ga = gb = haa = hab = hbb = 0.0
        for off, d, y in data:
            p = 1.0 / (1.0 + math.exp(-(a + off + b * d)))
            e = y - p
            v = p * (1 - p)
            ga += e; gb += e * d
            haa += v; hab += v * d; hbb += v * d * d
        ga -= l2 * a; gb -= l2 * (b - b0)
        haa += l2; hbb += l2
        det = haa * hbb - hab * hab
        if det <= 1e-12:
            break
        da = (hbb * ga - hab * gb) / det
        db = (haa * gb - hab * ga) / det
        a += da; b += db
        if abs(da) + abs(db) < 1e-9:
            break
    return a, b


# ---------------------------------------------------------------------------------------------- packet
def packet(r):
    """`sfpt.ps` evidence block (only emitted when a flag is on, so flags-off output is byte-identical)."""
    w = windows(r)
    return {'f_eb': round(f_eb(r), 4), 'stability': round(stability(r), 4), 'trend': round(trend(r), 4),
            'deepest': deepest(r), 'prior': round(w['_prior'][0], 4), 'm': w['_prior'][1],
            'windows': {k: [round(v[0], 4), round(v[1], 2)] for k, v in w.items() if not k.startswith('_')},
            'p_cal_ps': round(cal_p(r), 4), 'flags': [f for f in FLAGS if _on(f)]}
