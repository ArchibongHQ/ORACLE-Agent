"""Tests for tools/hfpts_pattern_signals.py (pattern signals v2, HFPTS_PS_*) and its four engine hooks.

Run: python -m pytest tools/test_hfpts_pattern_signals.py -q
The frozen tests use the read-only 2026-10-28 freeze and skip when it is absent.
"""
import hashlib
import json

import random
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_pattern_signals as PS  # noqa: E402
from tools import hfpts_selection_engine as H  # noqa: E402

FROZEN = Path(r'C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp\frozen\2026-10-28')
FROZEN_SNAP = FROZEN / 'sportybet_2026-10-28_20261028T053700Z_ece9083baaa5.json.gz'
NOW = '2026-10-28T05:36:59.704Z'
ENV = PS.FLAGS + ('HFPTS_PS_M', 'HFPTS_PS_TREND_W', 'HFPTS_PS_CAL_AB')


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    yield


def src(name, p, n, kind='freq', w=1.0, enrich=False):
    return {'name': name, 'p': p, 'raw': p, 'n': n, 'kind': kind, 'w': w, **({'enrich': True} if enrich else {})}


def row(srcs, p_mkt=0.70, p_comb=0.74, **kw):
    r = {'srcs': srcs, 'p_mkt': p_mkt, 'p_comb': p_comb, 'p_stats': p_comb, 'p_stats_raw': p_comb, 'sd': 0.05,
         'sd_stats': 0.05, 'fam': 'Goals O/U', 'key': '18|O|1.5', 'ev': 0.0, 'push': 0.0, 'odds': 1.4}
    r.update(kw)
    return r


STREAK = [src('Alpha last games', 1.0, 5), src('Beta last games', 1.0, 5)]                       # 10/10 in the last 5 games only
STABLE = [src('Gamma last games', 0.8, 5), src('Delta last games', 0.8, 5),
          src('home total O1.5', 0.80, 14), src('away total O1.5', 0.78, 14),
          src('home venue O1.5', 0.80, 7), src('away venue O1.5', 0.75, 7), src('league O-rate', 0.72, 200, w=0.6)]


# =====================================================================  windows / estimators
def test_window_classification():
    assert PS.window_of(src('Arsenal last games', .8, 5)) == 'recent'
    assert PS.window_of(src('H2H', .8, 4)) == 'h2h'
    assert PS.window_of(src('home total O2.5', .8, 12)) == 'season'
    assert PS.window_of(src('home venue U2.5', .2, 6)) == 'venue'
    assert PS.window_of(src('no-home venue BTTS', .2, 6)) == 'venue'
    assert PS.window_of(src('league O-rate', .7, 200)) == 'league'
    assert PS.window_of(src('no-league BTTS', .4, 200)) == 'league'
    assert PS.window_of(src('home games corners>9.5', .6, 14)) == 'long'
    assert PS.window_of(src('E:L25 home games corners>9.5', .6, 25, enrich=True)) == 'long25'
    assert PS.window_of(src('E:L5 home corners won>4.5', .6, 5, enrich=True)) == 'recent'
    assert PS.window_of(src('E:H2H last 5', .6, 5, enrich=True)) is None
    assert PS.window_of(src('score/concede pattern', .6, 10)) == 'sderived'
    assert PS.window_of(src('1H goal averages', .6, 10)) == 'sderived'
    assert PS.window_of(src('E:season-table model', .6, 12, kind='model', enrich=True)) == 'smodel'
    assert PS.window_of(src('xG model', .6, 20, kind='model')) is None


def test_eb_shrinks_a_five_game_streak_toward_the_market():
    r = row(STREAK, p_mkt=0.70)
    # 10 hits in 10 rows + 8 pseudo-games at 0.70 -> (10 + 5.6) / 18
    assert PS.f_eb(r) == pytest.approx(15.6 / 18)
    assert PS.deepest(r) == 'recent'
    assert PS.stability(r) == pytest.approx(15.6 / 18 - PS.STAB_PEN)     # one window only
    assert PS.trend(r) == 0.0                                            # no deeper window to compare with


def test_league_rate_enters_the_prior_and_the_season_window_is_the_deepest():
    r = row(STABLE, p_mkt=0.70)
    pr = 0.5 * 0.70 + 0.5 * 0.72
    assert PS.prior_of(r) == pytest.approx(pr)
    k = 0.80 * 14 + 0.78 * 14
    assert PS.deepest(r) == 'season'
    assert PS.f_eb(r) == pytest.approx((k + 8 * pr) / (28 + 8))
    w = PS.windows(r)
    assert set(x for x in w if not x.startswith('_')) == {'recent', 'season', 'venue'}
    assert PS.stability(r) == pytest.approx(min(w['recent'][0], w['season'][0], w['venue'][0]))


def test_h2h_counts_half():
    base = row(STABLE)
    with_h = row(STABLE + [src('H2H', 0.0, 6, w=0.0)])
    pr = PS.prior_of(base)
    k = 0.80 * 14 + 0.78 * 14
    assert PS.f_eb(with_h) == pytest.approx((k + 0 + 8 * pr) / (28 + 3 + 8))
    assert PS.f_eb(with_h) < PS.f_eb(base)


def test_season_models_stand_in_when_a_market_has_no_season_rate():
    s = [src('A last games', 1.0, 5), src('B last games', 0.8, 5),
         src('E:season-table model', 0.60, 12, kind='model', enrich=True), src('E:opponent-quality model', 0.64, 10, kind='model', enrich=True)]
    r = row(s, p_mkt=0.62, fam='Double Chance', key='10|1X')
    w = PS.windows(r)
    assert PS.deepest(r) == 'season'
    assert w['season'][1] == pytest.approx(11.0)                         # averaged, never pooled
    assert w['season'][0] == pytest.approx((0.62 * 11 + 8 * 0.62) / 19)
    assert PS.trend(r) > 0                                               # last 5 above the season read


def test_m_prior_env(monkeypatch):
    monkeypatch.setenv('HFPTS_PS_M', '16')
    assert PS.f_eb(row(STREAK, p_mkt=0.70)) == pytest.approx((10 + 16 * 0.7) / 26)


# =====================================================================  engine hooks (synthetic rows)
def test_flags_off_engine_pattern_score_unchanged():
    r = row(STREAK)
    raw = (1.0 * 5 + 1.0 * 5) / 10
    assert H.pat_F(r) == raw
    assert H.pat_score(r) == 0.5 * raw + 0.2 * H.pat_agree(r) + 0.3 * r['p_stats_raw'] - 0.5 * H.pat_sd(r)
    assert '_ps_win' not in r                                            # nothing computed or cached when off


def test_flags_on_rank_the_stable_pattern_above_the_streak(monkeypatch):
    # streak: 10/10 in the last 5 games but 70% over 28 season games; stable: 80% recent, 76% over the season
    streak = row([src('A last games', 1.0, 5), src('B last games', 1.0, 5), src('home total O1.5', 0.70, 14),
                  src('away total O1.5', 0.70, 14)], p_comb=0.74)
    stable = row([src('C last games', 0.8, 5), src('D last games', 0.8, 5), src('home total O1.5', 0.76, 14),
                  src('away total O1.5', 0.76, 14)], p_comb=0.74)
    assert H.pat_score(streak) > H.pat_score(stable)                     # today: the 5-game streak wins the place
    monkeypatch.setenv('HFPTS_PS_EB', 'on')
    for r in (streak, stable):
        r.pop('_ps_key', None)
    assert H.pat_F(streak) == pytest.approx(PS.f_eb(streak))
    monkeypatch.setenv('HFPTS_PS_STABLE', 'on')
    assert H.pat_F(stable) == pytest.approx(0.5 * PS.f_eb(stable) + 0.5 * PS.stability(stable))
    assert H.pat_score(stable) > H.pat_score(streak)                     # v2: the pattern that holds in every window wins


def test_trend_term_sign_and_weight(monkeypatch):
    s = [src('A last games', 1.0, 5), src('B last games', 1.0, 5), src('home total O1.5', 0.6, 14), src('away total O1.5', 0.6, 14)]
    r = row(s)
    base = H.pat_score(r)
    monkeypatch.setenv('HFPTS_PS_TREND', 'on')
    t = PS.trend(r)
    assert t > 0
    assert H.pat_score(r) == pytest.approx(base + 0.10 * t)
    monkeypatch.setenv('HFPTS_PS_TREND_W', '-0.2')
    assert H.pat_score(r) == pytest.approx(base - 0.2 * t)


def test_cal_hook(monkeypatch):
    monkeypatch.setenv('HFPTS_ENRICH', 'on')
    monkeypatch.setenv('HFPTS_CALIB', 'on')
    r = row(STABLE, p_mkt=0.60, p_comb=0.72)
    assert H.cal_p(r) == pytest.approx(0.60 + 0.25 * 0.12)
    monkeypatch.setenv('HFPTS_PS_CAL', 'on')
    assert H.cal_p(r) == pytest.approx(0.72)                              # default map (0, 1) = identity on p_comb
    monkeypatch.setenv('HFPTS_PS_CAL_AB', '0,0')
    assert H.cal_p(r) == pytest.approx(0.60)                              # b = 0: the market
    monkeypatch.setenv('HFPTS_CALIB', 'off')
    assert H.cal_p(r) == 0.72                                             # calibration layer off: p_comb, as before


def test_fit_cal_recovers_no_information():
    rnd = random.Random(3)
    rows = []
    for _ in range(4000):
        pm = rnd.uniform(0.5, 0.85)
        pc = min(0.97, max(0.3, pm + rnd.uniform(-0.12, 0.20)))          # an over-confident model with no extra information
        rows.append((pc, pm, int(rnd.random() < pm)))
    a, b = PS.fit_cal(rows, l2=0.0)
    assert abs(b) < 0.35 and abs(a) < 0.15
    rows2 = [(pc, pm, int(rnd.random() < pc)) for pc, pm, _ in rows]       # outcomes drawn from the model: b near 1
    a2, b2 = PS.fit_cal(rows2, l2=0.0)
    assert 0.6 < b2 < 1.4


def test_cal_map_bounds():
    assert PS.cal_map(0.7, 0.7, (0.0, 1.0)) == pytest.approx(0.7)
    assert 0 < PS.cal_map(0.999, 0.001, (5.0, 3.0)) < 1


def test_packet_only_when_a_flag_is_on(monkeypatch):
    r = row(STABLE)
    r.update(selection='Over 1.5', W=2.0, n_src=7, p_win=0.74, tier='A', volatile=False, women=False)
    assert 'ps' not in H.sfpt_obj(r)
    monkeypatch.setenv('HFPTS_PS_STABLE', 'on')
    pk = H.sfpt_obj(r)['ps']
    assert pk['deepest'] == 'season' and pk['flags'] == ['HFPTS_PS_STABLE']
    assert set(pk['windows']) == {'recent', 'season', 'venue'}


# =====================================================================  frozen slate
@pytest.fixture(scope='module')
def frozen_pool():
    if not FROZEN_SNAP.is_file():
        pytest.skip('frozen 10-28 snapshot absent')
    evs, _ = H.load_snapshots([str(FROZEN_SNAP)])
    evs = sorted(evs, key=lambda e: str(e.get('eventId')))[:120]
    H.prepare_enrichment(evs, H.parse_ts(NOW), None)
    pool = []
    for e in evs:
        if not e.get('stats') or H.parse_ts(e['kickoff_utc']) <= H.parse_ts(NOW):
            continue
        c = H.build_ctx(e)
        for r in H.price_fixture(c, H.CFG['min_odds'], H.CFG['max_odds']):
            r['xg_real'] = c.get('xg_real'); r['xg_kind'] = (c.get('xg_info') or {}).get('kind')
            if H.passes(r, H.CFG['min_odds'], H.CFG['max_odds']):
                pool.append(r)
    assert len(pool) > 100
    return pool


def _board(pool):
    for r in pool:
        for k in ('pat_z', '_ps_key', '_ps_win'):
            r.pop(k, None)
        r['score_cand'] = H.score(r, 'candidates'); r['score_acca'] = H.score(r, 'acca')
    slips, cores, reasons = H.build_slips(pool, H.load_slip_params())
    doc = {k: [H.leg_of(r) for r in v] for k, v in slips.items()}
    doc['_cores'] = {k: [H.leg_id(r) for r in v] for k, v in cores.items()}
    doc['_reasons'] = reasons
    return hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode()).hexdigest(), slips


def test_frozen_flags_off_byte_identical(frozen_pool, monkeypatch):
    """Flags unset == every flag explicitly 'off' == the engine with the PS module replaced by a stub that answers 'off' and
    raises on any other call (so flags-off output cannot depend on this module)."""
    h0, _ = _board(frozen_pool)
    for f in PS.FLAGS:
        monkeypatch.setenv(f, 'off')
    h1, _ = _board(frozen_pool)

    def boom(*a, **k):
        raise AssertionError('pattern-signals code reached with every flag off')
    stub = types.SimpleNamespace(rank_on=lambda: False, trend_on=lambda: False, cal_on=lambda: False, any_on=lambda: False,
                                 rank_F=boom, score_adj=boom, cal_p=boom, packet=boom)
    monkeypatch.setattr(H, 'PS', stub)
    h2, _ = _board(frozen_pool)
    assert h0 == h1 == h2


def test_frozen_flags_on_every_slip_still_fills_and_packets_present(frozen_pool, monkeypatch):
    _, base = _board(frozen_pool)
    for f in ('HFPTS_PS_EB', 'HFPTS_PS_STABLE'):
        monkeypatch.setenv(f, 'on')
    h, v2 = _board(frozen_pool)
    for k, legs in base.items():
        assert len(v2[k]) >= len(legs) - 1, k                  # ranking only: qualification untouched, so slips fill alike
        assert len({r['eventId'] for r in v2[k]}) == len(v2[k])
    leg = next(r for k in v2 for r in v2[k])
    assert 'ps' in H.leg_of(leg)['sfpt']
    assert all(0 < PS.f_eb(r) < 1 for r in frozen_pool)
