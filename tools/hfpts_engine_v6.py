"""ORACLE v6 engine run (ladder-v1), spec sections C, E.3, I.

Reached only through hfpts_selection_engine.run_pipeline when HFPTS_RANK=v6 AND contract slips.layout=ladder-v1.
Prices every fixture with the v6 pool (tools/hfpts_pool_v6), scores the Top best legs with the flags module
(tools/hfpts_flags, optional), builds every ladder-v1 slip (tools/hfpts_slips_v6) and writes the same three
outputs as the legacy body (method_<date>.json, slate_<date>.json) through the engine's own helpers.
No LLM changes the board; in story mode (stats-v1 + story selector) the Sonnet verifier reviews every booked leg and
its verdicts are recorded, advisory (owner 2026-12-01; ORACLE_ANALYST=off stops it). Stale or missing calibration maps never skip a slip:
the plain de-vigged price is used and method.v6.calibration.fresh is false.
"""
import collections
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

from tools import hfpts_pool_v6 as pool
from tools import market_registry as registry
from tools import hfpts_cs_model as CSM
from tools import hfpts_sanity as SAN
from tools import hfpts_selection_engine as H
from tools import hfpts_slips_stats as SS
from tools import hfpts_slips_v6 as S
from tools import hfpts_slips_v7 as S7
from tools import hfpts_stats_story as STY
from tools import hfpts_story_market as SM
from tools import hfpts_market_coverage as MC
from tools import non_senior_rules as NSR
from tools import hfpts_story_board as SB
from tools import stats_sidecar_features as SSF
from tools import stats_story_gate as SG
from tools import hfpts_verifier_v7 as V
from tools.hfpts_calibration import MAPS_PATH, load_maps

try:                                     # [v7 phase 4] the Phase 3 model; evidence-v1 only, never on ladder-v1
    from tools import hfpts_model_v7 as M
except ImportError:                      # pragma: no cover - the module ships with the repo
    M = None
#: The nightly fit writes here (apps/worker/src/learningLoop.ts, ORACLE_V7_MODEL_FIT=on).
MODEL_PATH = H.ROOT / '.tmp' / 'hfpts_model_v7.json'

try:                                   # written by another set; every leg gets no data chance without it
    from tools import hfpts_flags as _F
except ImportError:
    _F = None

ENGINE_VERSION = 'hfpts-v6'
LAYOUT = 'ladder-v1'
#: PATTERN40 retired 17 Nov 2026 (owner, v7 plan D2: on 20 backfilled replay days it won 77.9% vs price-only 79.9%,
#: -4.8% vs -3.9% per leg). Its builder and labels stay so older method files still settle and render.
LADDER_KINDS = ['TOP39', 'BTTS_GG', 'GOALS_ONLY', 'CORNERS_OVER', 'MORNING_KO', 'EVENING_KO', 'HALVES', 'RESULTS',
                'MULTISCORE', 'LOTTERY', 'ODDS3', 'NONSENIOR']
THEME_KINDS = ('GOALS_ONLY', 'BTTS_GG', 'CORNERS_OVER', 'HALVES', 'RESULTS')
#: Decisions 43/44: TOP39 and PATTERN40 rank by the chance to WIN OUTRIGHT (a refund is not a win).
WIN_KINDS = ('TOP39', 'PATTERN40')
NO_FLAGS = {'d': None, 'r': 0.0, 'flags': [], 'n_agree': 0, 'n_red': 0}
DESC = {
    'TOP39': 'Top best {n}: senior fixtures, one leg per fixture priced {lo:.2f}-{hi:.2f}, favourite side only, ranked by '
             'the calibrated price chance to win outright (a refund is not a win); flags shown, not used; up to {n}, never padded',
    'PATTERN40': 'Pattern {n}: every fixture with data, one leg per fixture priced {lo:.2f}-{hi:.2f}, favourite side only, blended '
                 'chance p = (N*q + n*r*d)/(N + n*r), {ag}+ agreeing flags and no red flag, value check; ranked by p (a chance to win outright); up to {n}, never padded',
    'GOALS_ONLY': 'Goals: goal lines, team goals, goal bounds and excluded goals (Overs and Unders), senior fixtures, most likely first; up to {n}',
    'BTTS_GG': 'BTTS/GG: full-time both-teams-to-score, senior fixtures, most likely first; up to {n}',
    'CORNERS_OVER': 'Corners: corner totals, team corners and corner handicaps, senior fixtures, most likely first; up to {n}',
    'HALVES': 'Halves: half-time / second-half goal lines and half specials, senior fixtures, most likely first; up to {n}',
    'RESULTS': 'Defence & Results: 1X2, double chance, handicaps, result-or-goals, win either half, clean sheet / win to nil '
               '(favourite side only), most likely first; up to {n}',
    'MORNING_KO': 'Morning KO: senior fixtures kicking off at or before the median kickoff {med}, ranked on their own; up to {n}',
    'EVENING_KO': 'Evening KO: senior fixtures kicking off after the median kickoff {med}, ranked on their own; up to {n}',
    'MULTISCORE': "Multiscore: each senior fixture's likeliest score group (market 551), ranked by that chance; the full list is "
                  'not booked, only its Top 2/3/5',
    'LOTTERY': S.LOTTERY_META['description'],
    'ODDS3': '3-odds: 3-5 evidenced legs (one per fixture) whose odds multiply to about 3.00, highest joint chance',
    'NONSENIOR': "Women's, youth & reserve: women's, youth, reserve, thin and no-stats fixtures, most likely first; heavier "
                 'bookmaker margin than senior fixtures; up to {n}',
}
#: [v7 phase 4] evidence-v1 descriptions (read only when the layout is evidence-v1); kinds not listed keep DESC.
DESC_V7 = {
    'EVIDENCE40': 'Evidence Top {n}: one leg per senior fixture, the market with the strongest weighted evidence that passes the value test '
                  '(edge at least the required edge for its uncertainty), any price, no market family above 30% of the slip; ordered by '
                  'chance to win; up to {n}, never padded',
    'TOP39': 'Top best {n} (price only): the v6 price-ranked list, booked beside the Evidence Top 40 until the proving test is passed',
    'MULTISCORE': "Multiscore: each senior fixture's likeliest score group (market 551); margin about 24%; the full list is not booked, only its Top 3",
    'ODDS3': '3-odds: 3-5 value-qualified legs (one per fixture) whose odds multiply to about 3.00, highest joint chance',
    'NONSENIOR': "Women's, youth & reserve: kept apart from the senior data; same evidence-and-value rule; up to {n}",
}
for _k in ('GOALS_ONLY', 'BTTS_GG', 'CORNERS_OVER', 'HALVES', 'RESULTS', 'MORNING_KO', 'EVENING_KO'):
    DESC_V7[_k] = DESC[_k].split(':')[0] + ': evidence-and-value rule inside this theme, senior fixtures, any price, ordered by chance to win; up to {n}'
DESC_V7['CORNERS_OVER'] = 'Corners & match stats: corners, cards, shots, fouls and offsides; evidence-and-value rule, senior fixtures, any price; up to {n}'
DESC_V7['RESULTS'] = 'Results & handicaps: double chance, draw-no-bet, handicaps and result combos; evidence-and-value rule, senior fixtures, any price; up to {n}'
#: [stats-v1] descriptions (read only when the layout is stats-v1); TOP39 is the price-only benchmark (owner decision 4).
DESC_STATS = {
    'STATS_BEST': "Stats Best {n}: each fixture's single most likely line from its statistical story (venue form, hybrid xG, "
                  'Dixon-Coles / negative-binomial chances, never the price), priced {lo:.2f}-{hi:.2f}, ranked by stats chance '
                  'then edge over the de-vigged book; live stories only; up to {n}, never padded',
    'TOP39': 'Top best {n} (price only): the v6 price-ranked list, priced {lo:.2f}-{hi:.2f}; built and graded as the benchmark, not booked',
    'MORNING_KO': 'Morning KO: Stats Best legs kicking off at or before the median kickoff {med}; up to {n}',
    'EVENING_KO': 'Evening KO: Stats Best legs kicking off after the median kickoff {med}; up to {n}',
}
for _s, _k in SS.KIND_OF.items():
    DESC_STATS[_k] = (f'{_s.replace("_", " ").title()} story: fixtures whose statistical story is {_s}, the most likely line '
                      'of that story in the band (Correct Score up to 15.00), ranked by stats chance; up to {n}, never padded')
#: fix plan issue 13: goals-ladder slips (the best fixtures for one market, not the best bet per fixture)
for _k, _name in (('LADDER_OVER15', 'Over 1.5 goals'), ('LADDER_OVER25', 'Over 2.5 goals'),
                  ('LADDER_WEH', 'Either team to win a half')):
    DESC_STATS[_k] = (f'{_name} ladder: every analysed fixture priced in the band for this one market, gated and with '
                      'enough games, one leg per fixture, ranked by blended chance; up to {n}, never padded'
                      + ('; Goal Bounds 3-5+ shown beside a leg when it pays more' if _k == 'LADDER_OVER25' else ''))
#: [owner 2026-11-30] with the story-market selector on, the slips are ranked by story conviction, not by stats chance or
#: edge, and the Top 40 floor is slips.stats.top_min_odds (1.19); the stats-v1 wording above described the old picker
DESC_STORY = {
    'STATS_BEST': ("Top {n}: each fixture's strongest story from the combined team data, matched to the market that "
                   'tells it (Under / BTTS-No moved to the handicap of the side the data backs where one is priced), '
                   'priced 1.19-5.00, ranked by story conviction; live stories only; up to {n}, never padded'),
    'MORNING_KO': 'Morning KO: each fixture\'s story pick kicking off at or before the median kickoff {med}, ranked by story conviction; up to {n}',
    'EVENING_KO': 'Evening KO: each fixture\'s story pick kicking off after the median kickoff {med}, ranked by story conviction; up to {n}',
    'NONSENIOR': ("Women's, youth & reserve: each women's, youth or reserve fixture's story pick, selected exactly like "
                  'a senior fixture (same data guards, Under / BTTS-No moved to the handicap) but kept off every senior '
                  'slip; one leg per fixture, ranked by story conviction; up to {n}, never padded'),
}
for _s, _k in SS.KIND_OF.items():
    DESC_STORY[_k] = (f'{_s.replace("_", " ").title()}: every fixture whose combined data tells a {_s.replace("_", " ").lower()} '
                      'story, the market that tells it, ranked by story conviction; up to {n}, never padded')
#: standing slips (owner 2026-11-29): the story pool ranked by story conviction, one leg per fixture, no agreement gate
_STORY = 'story legs of a live story (modelled, priced, in the band, enough games), one leg per fixture'
DESC_STATS['STATS_TOP20'] = f'Top 20: the {{n}} most convicted {_STORY}; never padded'
for _k, _t in (('STATS_ODDS100', 100), ('STATS_ODDS1000', 1000)):
    DESC_STATS[_k] = (f'{_t} odds: the most convicted {_STORY}, added until the total odds first reach {_t} (up to '
                      '{n} legs); never padded (a short pool ships the shorter slip and says how far it got)')


# ------------------------------------------------------------------ inputs
def fd_features_path(date):
    return os.environ.get('HFPTS_FD_FEATURES') or str(H.ROOT / '.tmp' / 'football_data_uk' / f'features_{date}.json')


def load_fd_features(date, warnings=None, path=None):
    """{eventId: football-data features} for the day; {} (plus a warning) when the file is missing or corrupt."""
    p = path or fd_features_path(date)
    try:
        with open(p, encoding='utf-8') as f:
            doc = json.load(f)
        feats = doc.get('features') if isinstance(doc, dict) else None
        if not isinstance(feats, dict):
            raise ValueError('no features map')
        rs = doc.get('refusals')
        if warnings is not None and isinstance(rs, dict) and rs.get('by_reason'):  # one line per run, not per event
            by = ', '.join(f'{k} {v}' for k, v in rs['by_reason'].items())
            sk = ' '.join(f'{k}={v}' for k, v in (rs.get('skipped_rows') or {}).items() if v)
            warnings.append(f'football-data: {len(feats)} fixtures matched; refused {sum(rs["by_reason"].values())} ({by})'
                            + (f'; rows skipped {sk}' if sk else '') + (f'; {rs["load"]}' if rs.get('load') else ''))
        return {str(k): v for k, v in feats.items()}
    except Exception as err:
        if warnings is not None:
            warnings.append(f'football-data features not used ({type(err).__name__}: {p}); fd = none: no football-data input (Elo, rates) for any fixture')
        return {}


def fd_data_root():
    return os.environ.get('HFPTS_FD_DATA_ROOT') or str(H.ROOT / '.tmp')


def fd_db_staleness(root, max_age_h=48.0, now=None):
    """'' when the football-data fetch ran within `max_age_h` hours (<data_root>/football_data_uk/last_run.json, written
    by tools.fetch_football_data_uk on every run), else a plain sentence for the run's warnings (2026-11-29: the 05:30
    fetch was skipped for days while the box was off and the engine analysed on a week-old copy without saying so)."""
    try:
        with open(Path(root) / 'football_data_uk' / 'last_run.json', encoding='utf-8') as f:
            at = dt.datetime.fromisoformat(str(json.load(f).get('at')))
    except Exception:
        return 'no fetch stamp (last_run.json missing or unreadable)'
    age = ((now or dt.datetime.now(dt.timezone.utc)) - at).total_seconds() / 3600.0
    return '' if age < max_age_h else f'last fetch {age:.0f} h ago'


def fd_features_local(events, date, have, warnings=None, data_root=None):
    """{eventId: features} built in-process from the LOCAL football-data.co.uk DB (<data_root>/football_data_uk/
    matches.jsonl.gz, refreshed daily by the worker's 05:30 WAT fetch; nothing is downloaded here) for the events the
    day's features file does not cover (`have`). The same leakage-safe builder as `python -m tools.football_data_features`
    (only matches strictly before each kickoff). {} (plus one warning) when the DB is missing."""
    todo = [e for e in events if str(e.get('eventId')) not in have]
    if not todo:
        return {}
    root = data_root or fd_data_root()
    try:
        from tools import football_data_features as FDF
        matches, note = FDF.load_matches_safe(root)
        if not matches:
            if warnings is not None:
                warnings.append(f'football-data local DB not used ({note or "no matches"}: {root}/football_data_uk)')
            return {}
        stale = fd_db_staleness(root)
        if stale and warnings is not None:
            warnings.append(f'football-data local DB is stale: {stale}')
        table = FDF.build_team_table(matches, date)
        team_map = FDF.load_team_map_file(Path(root) / 'football_data_uk' / 'team_map.json')
        ctx = FDF.build_context(matches, date, root)
        feats = FDF.features_for_slate(todo, table, {}, team_map, ctx)
    except Exception as err:                 # the local DB is an extra input: a failure never stops the run
        if warnings is not None:
            warnings.append(f'football-data local DB not used ({type(err).__name__}: {str(err)[:80]})')
        return {}
    if warnings is not None:
        warnings.append(f'football-data local DB: {len(feats)} of {len(todo)} fixtures not in the features file matched '
                        f'in-process ({root}/football_data_uk)')
    return {str(k): v for k, v in feats.items()}


CS_MARKET_RX = re.compile(r'multiscore|correct score', re.IGNORECASE)   # same rule as reprice.ts CS_MARKET_RX


def _band_of(band, mid, market_name=''):
    """(lo, hi) for a market with no leg in hand (base floor): tools.hfpts_stats_story.band_of, the one band rule."""
    return STY.band_of({'mid': mid, 'book_as': {'market_name': market_name or ''}}, band)


def _in_band(r, band):
    """A leg inside slips.band: tools.hfpts_stats_story.in_band (per-market floors, Correct Score cap; fix plan issue
    14), so the pool filter and the story engine cannot disagree."""
    if not (r.get('book_as') or {}).get('market_name') and r.get('market_name'):
        r = dict(r, book_as=dict(r.get('book_as') or {}, market_name=r['market_name']))
    return STY.in_band(r, band)


def band_filter(legs, band, whole_market_mids=()):
    """Owner directive 2026-11-21: every slip leg is priced within contract slips.band (>1.25-5.00; Correct Score /
    Multiscore up to 15.00). Legs of ``whole_market_mids`` (a builder needs the complete market, e.g. Multiscore) are
    kept here and banded on the slip instead. Returns the kept legs and {lo, hi, dropped} (None when no band is set
    or nothing was dropped)."""
    if not isinstance(band, dict) or band.get('leg_odds_min') is None:
        return legs, None
    whole = {str(m) for m in whole_market_mids}
    keep = [r for r in legs if str(r.get('mid')) in whole or _in_band(r, band)]
    n = len(legs) - len(keep)
    lo, hi = _band_of(band, None)
    return keep, ({'lo': lo, 'hi': hi, 'dropped': n} if n else None)


def v6_cfg(P):
    """The contract's slips.v6 block, with the flags module's fitted blend weights when it has them."""
    cfg = json.loads(json.dumps(P.get('v6') or {}))
    cfg.pop('_doc', None)
    blend = getattr(_F, 'BLEND', None) if _F is not None else None
    if blend:
        N, n = (blend.get('N'), blend.get('n')) if isinstance(blend, dict) else tuple(blend)[:2]
        cfg['top'] = dict(cfg.get('top') or {}, N=float(N), n=float(n))
    return cfg


def _flags_of(e, leg, fd, stats):
    try:
        f = _F.flags_for_leg(e, leg, fd=fd)
        return {'d': f.get('d'), 'r': float(f.get('r') or 0.0), 'flags': list(f.get('flags') or []),
                'n_agree': int(f.get('n_agree') or 0), 'n_red': int(f.get('n_red') or 0)}
    except Exception as err:
        stats['errors'] += 1
        stats['last_error'] = f'{type(err).__name__}: {str(err)[:80]}'
        return dict(NO_FLAGS)


# ------------------------------------------------------------------ outputs
def _v6_fields(r, top=False, win=False, k=1.0):
    """Per-leg display fields (method file `v6` sub-object). top = a PATTERN40 copy (carries p, value); win = a
    TOP39 / PATTERN40 leg, whose q is the chance to win outright (decision 44). p_win / p_notlose are the displayed
    chances from leg_chances with the slip's p_field and selection factor k (decision 46; k = 1 changes nothing,
    the uncorrected values are kept as *_raw otherwise). fair_odds = the break-even price at that chance."""
    out = {k: r.get(k) for k in ('q', 'd', 'r', 'n_agree', 'n_red', 'p_mkt', 'p_power', 'p_shin', 'p_hat', 'p_hat_source',
                                 'p_push', 'p_win', 'p_notlose', 'family', 'theme_fam', 'ev', 'cost', 'route', 'evidence',
                                 'evidence_ok', 'dog_or_draw', 'senior', 'women', 'volatile', 'thin', 'no_stats', 'fd')}
    out['flags'] = list(r.get('flags') or [])
    if r.get('v7'):                       # [v7 phase 4] the per-leg report (evidence-v1 slips only)
        out['v7'] = r['v7']
    if r.get('stats'):                    # [stats-v1] the per-leg story report (stats slips only)
        out['stats'] = r['stats']
    if win:
        out['q'] = S.p_win(r)
    if top:
        out.update(p=r['p'], value=r['value'])
    nl, pw = S.leg_chances(r, 'p' if top else 'p_notlose', k)
    if k != 1.0:
        out.update(p_notlose_raw=out['p_notlose'], p_win_raw=out['p_win'])
    out.update(p_notlose=nl, p_win=pw, selection_k=k)
    fair = (1 if top else 1 - S.p_push(r)) / pw if pw > 0 else None
    out['fair_odds'] = round(fair, 4) if fair else None
    return out


def leg_v6(r, top=False, win=False, k=1.0, analyst=None):
    d = H.leg_of(r, analyst)
    d['v6'] = _v6_fields(r, top, win, k)
    if r.get('v7'):                       # [v7 phase 4] the renderer reads the per-leg report at slip-leg level
        d['v7'] = r['v7']
    if r.get('stats'):                    # [stats-v1] likewise the story report
        d['stats'] = r['stats']
    return d


def pick_v6(r, position=None, kinds=None, top=False, win=False, k=1.0, analyst=None):
    d = H.pick_of(r, position, kinds, analyst or {}) if position is not None else H.pick_of(r)
    d['v6'] = _v6_fields(r, top, win, k)
    return d


def _maths(key, legs, maps):
    """Slip maths with the base kind's p_field and the key's selection factor k (decision 46; recorded in meta)."""
    base = key.split('_TOP')[0]
    return S.slip_maths_v6(legs, S.MATHS_P_FIELD.get(base, 'p_notlose'), S.selection_k_of(maps, key))


def _market_coverage(events, analyses):
    """The coverage gate (owner 2026-11-29): every acquired market of every analysed fixture is priced or has a reason."""
    try:
        per = {str(e.get('eventId')): MC.fixture_coverage(e, (analyses.get(str(e.get('eventId'))) or {}).get('legs'))
               for e in events if str(e.get('eventId')) in analyses}
        return MC.summarise(per)
    except Exception as err:                      # reported, never silent, never fatal
        return {'error': f'{type(err).__name__}: {str(err)[:100]}', 'silent_drops': None}


def _story_usable(leg, band, cfg_s):
    """The data-integrity guards of the story-market path (owner 2026-11-29): the leg is modelled and priced, its
    price is above 1.00 and inside the band ceiling, and it carries no skip reason. No chance floor, edge cap,
    odds floor above 1.00 or family cap applies; the min-games guard is applied when the slips are built."""
    if leg.get('p_stats') is None or leg.get('stats_skip_reason'):
        return False
    try:
        o = float(leg.get('odds'))
    except (TypeError, ValueError):
        return False
    return o > 1.0 and STY.in_band(leg, band)


def _player_rates_of(e, date):
    """{"players": [...], "reason": str} for a fixture that lists player-shots markets (776/777); fail-open."""
    try:
        if not any(str(m.get('id')) in registry.PLAYER_SHOTS for m in H.g(e, 'odds', 'allMarkets', default=[]) or []):
            return {'players': [], 'reason': 'fixture lists no player-shots market'}
        from tools.fetch_player_rates import fetch_player_rates
        players, why = fetch_player_rates(e.get('home') or '', e.get('away') or '', str(date), e.get('eventId'))
        return {'players': players, 'reason': why}
    except Exception as err:
        return {'players': [], 'reason': f'player rates failed: {type(err).__name__}: {str(err)[:80]}'}


def analyst_mode_of(analyst_mode):
    """The verifier mode for this run. ORACLE_ANALYST=off always wins (the switch the TS seam maps to --analyst off);
    else the caller's mode (on / off / replay), anything unknown = off."""
    if str(os.environ.get('ORACLE_ANALYST') or '').strip().lower() == 'off':
        return 'off'
    return analyst_mode if analyst_mode in ('on', 'off', 'replay') else 'off'


def story_analyst(slips, kinds, events, mode, out, date, call_fn=None, snapshot_age_h=None):
    """[owner 2026-12-01] The second-engine verifier (hfpts_selection_engine.run_verifier, the Sonnet review) over every
    unique leg of the booked story-mode slips. Returns (analyst block, {leg_id: verdict}, warnings). Never raises:
    any failure is status 'unavailable' with the reason, and the board ships unchanged. Verdicts are recorded on the
    legs, not applied (advisory until the owner decides whether a REMOVE / MODIFY changes the story board)."""
    legs = collections.OrderedDict((H.leg_id(r), r) for k in kinds for r in slips.get(k) or [])
    try:
        by_eid = {str(e.get('eventId')): e for e in events}
        ctx, skipped = {}, []
        for lid, r in list(legs.items()):
            eid = r['eventId']
            if eid in ctx:
                continue
            try:
                ctx[eid] = H.build_ctx(by_eid[str(eid)])
            except Exception as err:      # one unreadable fixture is not reviewed; the others still are
                skipped.append(f'{eid}: {type(err).__name__}')
        todo = [r for r in legs.values() if r['eventId'] in ctx]
        rows = collections.defaultdict(list)
        for r in todo:
            rows[r['eventId']].append(r)
        final, block, warns, _det = H.run_verifier(todo, ctx, rows, mode, out, call_fn=call_fn,
                                                   min_odds=H.CFG['min_odds'], max_odds=H.CFG['max_odds'],
                                                   snapshot_age_h=snapshot_age_h)
        if skipped:
            lost = [lid for lid, r in legs.items() if r['eventId'] not in ctx]
            block['unreviewed'] = list(block.get('unreviewed') or []) + lost
            block['shortlisted'] = (block.get('shortlisted') or 0) + len(lost)
            if block.get('status') == 'on':
                block['status'] = 'partial'
            why = f"no fixture context for {len(skipped)} fixture(s) ({'; '.join(skipped[:3])})"
            block['reason'] = '; '.join(x for x in (block.get('reason'), why) if x)[:300]
            warns.append(f'analyst partial: {len(lost)} story leg(s) not reviewed: {why}')
        block['scope'] = 'story-mode booked slips (advisory: verdicts recorded, the board is unchanged)'
        flagged = sum(1 for v in final.values() if v.get('verdict') != 'KEEP')
        if flagged:
            warns.append(f'analyst note: {flagged} story leg(s) marked REMOVE / MODIFY by the verifier (advisory: '
                         'the board is unchanged)')
        if mode == 'on' and final:
            try:
                H.write_verdict_log(Path(out) / f'verifier_verdict_log_{date}.jsonl', date, final, legs)
            except Exception as err:          # the log is an extra; a failure never costs the board
                warns.append(f'verdict log not written ({type(err).__name__})')
        block['verdicts'] = {lid: H.public_verdict(v) for lid, v in final.items()}
        return block, final, warns
    except Exception as err:                  # the verifier is an extra: it never crashes the run or drops the board
        why = f'verifier failed: {type(err).__name__}: {str(err)[:120]}'
        return ({'status': 'unavailable', 'verdicts': {}, 'unreviewed': list(legs), 'reason': why, 'resumed': False,
                 'reviewer': H.VERIFIER_NAME, 'shortlisted': len(legs), 'reviewed': 0}, {}, [f'analyst unavailable: {why}'])


def run_pipeline_v6(date, inputs_path, sidecars, now_str, out_dir, analyst_mode='on', workers=1, call_fn=None,
                    slip_params_path=None, clock=None, maps_path=None, fd_path=None, model_path=None, cs_path=None):
    """Same arguments and return value as hfpts_selection_engine.run_pipeline: (slate path, slate, method)."""
    clock = clock or time.monotonic
    t_start = clock()
    now = H.parse_ts(now_str)
    cutoff = now + dt.timedelta(minutes=H.CFG['buffer_min'])
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    warnings = []
    amode = analyst_mode_of(analyst_mode)  # [owner 2026-12-01] story mode runs the verifier; ORACLE_ANALYST=off stops it
    # ---- inputs (lenient, as the legacy body)
    inputs, inputs_bytes = {}, b''
    if inputs_path:
        inputs_bytes = Path(inputs_path).read_bytes()
        try:
            inputs = json.loads(inputs_bytes.decode('utf-8')) or {}
        except ValueError:
            warnings.append('inputs: unreadable JSON, ignored')
    if not isinstance(inputs, dict):
        inputs = {}
    cv = str(inputs.get('contractVersion') or '1.0.0')
    schema_version = cv if H.SEMVER_RX.match(cv) else '1.0.0'
    inputs_hash = hashlib.sha256(inputs_bytes).hexdigest()[:16] if inputs_bytes else 'no-inputs'
    banned = {str(x) for x in (inputs.get('bannedEventIds') or [])}
    dups = []
    events, meta = H.load_snapshots(sidecars, dups)
    scraped = max((s for _, s, _ in meta if s), default=None)
    age_h = (now - H.parse_ts(scraped)).total_seconds() / 3600 if scraped else None
    if age_h is not None and age_h > H.CFG['stale_hours']:
        warnings.append(f'snapshot stale: odds are {age_h:.1f}h old - re-check live prices before staking')
    P = H.load_slip_params(slip_params_path)
    cfg = v6_cfg(P)
    layout = P.get('layout') or LAYOUT
    evid = layout == 'evidence-v1'
    stats = layout == 'stats-v1'          # [stats-v1] the stats-story engine picks each fixture's line
    cfg_s = {k: v for k, v in (P.get('stats') or {}).items() if k != '_doc'}
    live = [s for s in (cfg_s.get('live_stories') or []) if s in STY.STORIES]
    # [PR 4b] the nightly gate (tools/stats_story_gate) suspends stories in .tmp/stats_story_state.json; the
    # contract is never edited: a suspended story leaves `live` here, so its slip is built but not booked
    st_path = str(os.environ.get('HFPTS_STATS_STATE') or SG.STATE_PATH)
    st_state = SG.load_state(st_path, today=date) if stats else None
    suspended = {s: str((v or {}).get('reason') or '') for s, v in ((st_state or {}).get('suspended') or {}).items()
                 if s in live}
    if stats and SM.enabled() and suspended:      # [story-market, owner 2026-11-29] the nightly gate measures how well the
        warnings.append('stats-v1: nightly gate suspensions ignored by the story-market selector: '    # old chance model was
                        + ', '.join(sorted(suspended)))                                                 # calibrated; selection no
        suspended = {}                                                                                  # longer rests on it
    live = [s for s in live if s not in suspended]
    cal_path = str(os.environ.get('HFPTS_STATS_CALIBRATION') or SG.CALIB_PATH)
    story_cal = SG.load_calibration(cal_path, today=date) if stats else None
    cfg7 = {k: v for k, v in (P.get('v7') or {}).items() if k != '_doc'}
    tc = S._sub(cfg, 'top')
    # ---- calibration maps (stale / missing -> plain de-vigged price, never a skipped slip)
    mpath = maps_path or MAPS_PATH
    maps = load_maps(mpath, today=date)
    costs = (maps or {}).get('costs')
    calibration = {'as_of': (maps or {}).get('as_of'), 'n_days': (maps or {}).get('n_days'), 'fresh': maps is not None,
                   'path': str(mpath), 'kind': 'v6'}
    if maps is None:
        warnings.append('calibration maps missing or stale: q = the plain de-vigged price today (method.v6.calibration.fresh=false)')
    fdp = fd_path or fd_features_path(date)
    fd = load_fd_features(date, warnings, fdp)
    if stats:                             # [stats-v1] the local football-data DB for fixtures the features file misses
        fd.update(fd_features_local(events, date, set(fd), warnings))
    # ---- v7 model (evidence-v1 only): None = priors only (no reliability table, no selection correction)
    model, mpath7 = None, str(model_path or MODEL_PATH)
    if evid:
        if M is None:
            warnings.append('evidence-v1: tools.hfpts_model_v7 missing, no leg gets a model chance')
        else:
            model = M.load_model(mpath7, today=date)
            if model is None:
                warnings.append(f'evidence-v1: v7 model file missing or stale ({mpath7}): priors only')
    cs_params, cs_file = None, str(cs_path or os.environ.get('HFPTS_CS_MODEL') or CSM.DEFAULT_OUT)
    if stats:                             # [stats-v1] the DC-DI fit; missing -> M0 (Dixon-Coles, rho -0.13)
        cs_params = CSM.load_params(cs_file)
        if cs_params is None:
            warnings.append(f'stats-v1: correct-score model file missing ({cs_file}): M0 grid and default league averages')
    # ---- status + pool
    status, legs, exc = {}, [], collections.Counter()
    analyses, chosen = {}, []             # [stats-v1] eventId -> analyse_fixture result; the chosen leg of each fixture
    story_pool = []                       # [story-market] every fixture's matched leg per story family (the story slips)
    best_pool = []                        # [story-market] each fixture's best story leg priced at the Top 40 floor (top_min_odds)
    ns_chosen, ns_story = [], []          # [owner 2026-11-30] women's / youth / reserve: the NONSENIOR slip only
    story_on = stats and SM.enabled()
    band_s0 = STY._cfg(P)[1] if stats else {}
    stats_src = collections.Counter()     # [stats-v1] which source fed each fixture's venue blocks
    fstats = {'status': 'on' if _F is not None else 'module missing', 'scored': 0, 'errors': 0}
    for e in events:
        eid = str(e.get('eventId'))
        try:
            ko = H.parse_ts(e['kickoff_utc'])
        except Exception:
            status[eid] = ('BAD_KICKOFF', 'BETTING_CLOSED', 'kickoff missing or unparseable'); continue
        if eid in banned:
            status[eid] = ('GATE_VETOED', 'BETTING_CLOSED', 'banned by owner'); continue
        if ko <= cutoff:
            status[eid] = ('SKIPPED_STARTED', 'BETTING_CLOSED', f'kicks off within {H.CFG["buffer_min"]:g} min of now or has started'); continue
        status[eid] = ('ANALYZED', None, None)
        sels, xkeys = None, set()
        if stats:      # stats-v1 scores every registry-gradeable market (cards, shots, fouls ...), whatever ORACLE_V7_MARKETS says
            sels = pool.selections_v6(e)
            extra = pool.registry_sels_v6(e, {str(s.get('mid')) for s in sels}, stats_story=True)   # v7 on: only the not-yet-pooled (player shots) are new
            xkeys = {s['key'] for s in extra}
            sels += extra
        try:
            ev = pool.price_event_v6(e, sels=sels, maps=maps, now_cut=cutoff, costs=costs, fd=fd.get(eid), banned=banned,
                                     evidence=cfg.get('evidence'), excluded=exc)
        except Exception as err:      # one malformed fixture prices to nothing; it never aborts the run
            warnings.append(f'fixture {eid} not priced: {type(err).__name__}: {str(err)[:80]}')
            if stats:                     # [owner 2026-12-01] every fixture gets a specific reason on the board
                analyses[eid] = {'chosen': None, 'no_bet_reason': f'no priced markets: its odds could not be priced '
                                                                  f'({type(err).__name__}: {str(err)[:80]})'}
            continue
        if evid and M is not None:     # mutates in place, never raises; unmodelled legs carry model_skip_reason
            M.annotate_legs(e, ev, model)
        for leg in ev:
            if _F is not None:              # decision 43: every leg carries its flags (shown on the Top best, gate on Pattern 40)
                leg.update(_flags_of(e, leg, fd.get(eid), fstats))
                fstats['scored'] += 1
            else:
                leg.update(NO_FLAGS)
        for leg in ev:                    # the TOP39 benchmark keeps the market set it has under evidence-v1
            if leg['key'] in xkeys:
                leg['stats_only'] = True
        legs += ev
        if stats:                         # pure, per fixture; a failure leaves that fixture NO BET with the reason
            row, src = SSF.pick_row(fd.get(eid), e, int(cfg_s.get('min_venue_n') or 5), scraped, ko)
            row = dict(row or {}, **SSF.extras(e, ko))
            row['player_rates'] = _player_rates_of(e, date)   # pre-match per-player shots/90 (cache, or live Google AI Mode when ORACLE_PLAYER_RATES=on)
            stats_src[src] += 1
            # [owner 2026-11-30] youth / women / reserve: analysed and selected exactly like a senior fixture, but its
            # legs go only to the NONSENIOR slip (ns_*), never to a senior pool. [owner 2026-12-01] the class comes
            # from the competition (senior / development / women_senior); no class is excluded
            fclass, class_review = SM.classify_fixture(e)
            ns = story_on and fclass in NSR.NONSENIOR_CLASSES
            try:
                an = STY.analyse_fixture(e, ev, row, P, cs_params, story_cal, maps)
                an['stats_src'] = src
                if story_on and an.get('legs'):    # [owner 2026-11-29] the combined data picks the market, not the line picker
                    try:
                        SM.apply_to_analysis(e, an, H.build_ctx, lambda l: _story_usable(l, band_s0, cfg_s), live,
                                         top_min_odds=cfg_s.get('top_min_odds', 1.19))
                    except Exception as err:       # the old pick stands; the failure is reported, never silent
                        warnings.append(f'fixture {eid}: story-market failed ({type(err).__name__}: {str(err)[:80]}); old pick kept')
            except Exception as err:
                an = {'chosen': None, 'no_bet_reason': f'stats engine failed: {type(err).__name__}: {str(err)[:80]}'}
                warnings.append(f'fixture {eid}: {an["no_bet_reason"]}')
            an['fixture_class'], an['class_review'] = fclass, class_review
            cav = NSR.CLASS_CAVEAT.get(fclass)
            if cav:                       # a data-quality caveat on every story leg of a development / women's fixture
                for l in [*(an.get('story_legs') or []), an.get('chosen') or {}]:
                    if isinstance(l.get('caveats'), list) and cav not in l['caveats']:
                        l['caveats'].append(cav)
                    elif l and l.get('caveats') is None:
                        l['caveats'] = [cav]
            analyses[eid] = an
            if ns:
                an['non_senior'] = True
                for l in an.get('story_legs') or []:
                    l['nonsenior'] = True
                if an.get('chosen'):
                    an['chosen']['nonsenior'] = True
                    ns_chosen.append(an['chosen'])
                ns_story.extend(an.get('story_legs') or [])
                continue
            if an.get('chosen'):
                chosen.append(an['chosen'])
            story_pool.extend(an.get('story_legs') or [])
            if an.get('best_leg'):
                best_pool.append(an['best_leg'])
    if story_on and story_pool:           # one scale for every story, so the board mixes stories instead of one taking all
        SM.normalise_strengths(story_pool)
    if ns_story:                          # their own scale, so the senior percentiles stay exactly as they were
        SM.normalise_strengths(ns_story)
    if fstats['errors']:
        warnings.append(f"flags failed on {fstats['errors']} legs ({fstats.pop('last_error', '')}); those legs have no data chance")
    fstats.pop('last_error', None)
    if _F is None:
        warnings.append('flags module missing: no leg has a data chance, Pattern 40 is empty')
    band = P.get('band')
    legs, band_out = band_filter(legs, band, whole_market_mids=('551',))
    if band_out:
        mf = (band or {}).get('market_floors') or {}
        floors_txt = f" ({min(mf.values()):.2f} for the markets in slips.band.market_floors)" if mf else ''
        warnings.append(f"price band {band_out['lo']:.2f}-{band_out['hi']:.2f}{floors_txt}: {band_out['dropped']} legs out of band "
                        f"left out of every slip (owner directive 2026-11-21)")
    analysed = [e for e in events if status.get(str(e.get('eventId')), ('',))[0] == 'ANALYZED']
    med = S.median_ko([e.get('kickoff_utc') for e in analysed])
    # ---- slips
    slips, reasons = {}, {}
    # top.value_check false: Pattern 40 skips the measured-cost value floor (owner may switch it after a measured result)
    top_legs = legs if tc.get('value_check', True) else [dict(r, cost=dict(r.get('cost') or {}, ret=None)) for r in legs]
    builders = {'TOP39': lambda: S.build_top_price_only(legs, cfg), 'PATTERN40': lambda: S.build_top(top_legs, cfg, S.selection_k_of(maps, 'PATTERN40')), 'MORNING_KO': lambda: S.build_ko(legs, 'MORNING_KO', med, cfg),
                'EVENING_KO': lambda: S.build_ko(legs, 'EVENING_KO', med, cfg), 'MULTISCORE': lambda: S.build_multiscore(legs, cfg),
                'LOTTERY': lambda: S.build_lottery(legs, cfg), 'ODDS3': lambda: S.build_odds3(legs, cfg),
                'NONSENIOR': lambda: S.build_nonsenior(legs, cfg)}
    builders.update({k: (lambda k=k: S.build_theme(legs, k, cfg)) for k in THEME_KINDS})
    if evid:                              # [v7 phase 4] evidence-v1: model-chance builders; TOP39 stays the price-only list
        builders = {'EVIDENCE40': lambda: S7.build_evidence40(legs, cfg7), 'TOP39': builders['TOP39'],
                    'MORNING_KO': lambda: S7.build_ko(legs, 'MORNING_KO', med, cfg7),
                    'EVENING_KO': lambda: S7.build_ko(legs, 'EVENING_KO', med, cfg7),
                    'MULTISCORE': lambda: S7.build_multiscore(legs, cfg7), 'ODDS3': lambda: S7.build_odds3(legs, cfg7),
                    'NONSENIOR': lambda: S7.build_nonsenior(legs, cfg7)}
        builders.update({k: (lambda k=k: S7.build_theme(legs, k, cfg7)) for k in THEME_KINDS})
    arm = 'engine'                        # owner 2026-11-29: the story selector always drives selection; no arm switch
    if stats:                             # [stats-v1] one leg per fixture from its story; TOP39 = the price-only benchmark
        # fix plan issue 13: goals-ladder slips read EVERY analysed leg of each fixture, not only its chosen one
        ladder_pool = [l for an in analyses.values() if not an.get('non_senior') for l in (an.get('legs') or [])]
        sc_full, band_s = STY._cfg(P)
        # owner 2026-11-29: the standing slips read the story pool (every story leg, ranked by story conviction, one
        # per fixture) with no agreement gate; story mode off = each fixture's chosen leg
        std_pool = SS.standing_pool(story_pool if story_on else chosen, cfg_s, band, live)
        best_src = best_pool if story_on else chosen
        ko_src = chosen
        story_src = story_pool if story_on else chosen
        builders = {'STATS_BEST': lambda: SS.build_best(best_src, live, cfg_s, band),
                    'TOP39': lambda: S.build_top_price_only([r for r in legs if not r.get('stats_only')], cfg),
                    'MORNING_KO': lambda: SS.build_ko(ko_src, 'MORNING_KO', med, live, cfg_s, band),
                    'EVENING_KO': lambda: SS.build_ko(ko_src, 'EVENING_KO', med, live, cfg_s, band)}
        # [story-market] a story slip draws from every fixture whose data tells that story, not only from the
        # fixtures whose top story it is; the slip declares the family, the data chose the line and side
        builders.update({k: (lambda s=s: SS.build_story(story_src, s, cfg_s, band)) for s, k in SS.KIND_OF.items()})
        builders.update({k: (lambda k=k: SS.build_market_ladder(ladder_pool, k, cfg_s, band_s, sc_full))
                         for k in SS.GOALS_LADDER_KINDS})
        builders['STATS_TOP20'] = lambda: SS.build_top20(std_pool, cfg_s)
        builders['NONSENIOR'] = lambda: SS.build_nonsenior(ns_chosen, live, cfg_s, band)
        builders.update({k: (lambda k=k: SS.build_target_odds(std_pool, k, cfg_s)) for k in SS.STANDING_TARGETS})
    kinds = [k for k in ((P.get('kinds_by_layout') or {}).get(layout) or LADDER_KINDS) if k in builders]
    for kind in kinds:
        try:
            slips[kind], reasons[kind] = builders[kind]()
        except Exception as err:
            slips[kind], reasons[kind] = [], f'{kind}: builder failed ({type(err).__name__}: {str(err)[:80]})'
            warnings.append(reasons[kind])
    if isinstance(band, dict) and band.get('leg_odds_min') is not None:   # Multiscore legs, banded on the slip
        for kind in kinds:
            kept = [r for r in slips[kind] if _in_band(r, band)]
            if len(kept) < len(slips[kind]):
                n = len(slips[kind]) - len(kept)
                slips[kind] = kept
                reasons[kind] = (reasons[kind] + '; ' if reasons[kind] else '') + f'{n} legs outside the price band left out'
    vmode, verifier = (os.environ.get('HFPTS_VERIFIER') or 'off').strip().lower(), V.empty_report('off')
    if vmode != 'off':                 # Phase 5: web check on the shortlist; legs leave only on hard facts
        slips, verifier = V.verify_shortlist(slips, now=now, date=date, mode=vmode)
        if verifier['removals']:
            warnings.append(f"verifier {verifier['mode']}: {len(verifier['removals'])} fixture(s) "
                            f"{'would be ' if verifier['mode'] == 'dry' else ''}removed on hard facts")
    full_not_booked = set(((P.get('derived') or {}).get(layout) or {}).get('full_not_booked') or []) | (
        set() if S.LOTTERY_META.get('book_by_default', True) else {'LOTTERY'})
    if stats:                             # a story slip is booked only once its story is live (slips.stats.live_stories)
        full_not_booked |= {k for s, k in SS.KIND_OF.items() if s not in live} | (
            set() if live else {'STATS_BEST', 'MORNING_KO', 'EVENING_KO', 'NONSENIOR', *SS.STANDING_KINDS}) | {
            k for k, m in SS.LADDER_MARKETS.items() if m[3] not in live}   # a ladder books while its story is live
    analyst = {'status': 'off', 'verdicts': {}, 'unreviewed': [], 'reason': 'no LLM touches the v6 board outside story mode'}
    a_final = {}
    if stats and story_on and amode in ('on', 'replay'):    # [owner 2026-12-01] the verifier reads every booked story leg
        analyst, a_final, a_warn = story_analyst(slips, [k for k in kinds if k not in full_not_booked], events, amode, out,
                                                 date, call_fn=call_fn, snapshot_age_h=age_h)
        warnings.extend(a_warn)
    elif stats and story_on:
        analyst['reason'] = 'ORACLE_ANALYST=off' if amode == 'off' and analyst_mode != 'off' else 'analyst mode off'
    elif amode == 'on':
        warnings.append('analyst off: no LLM touches the v6 board outside story mode')

    def a_of(r):
        """The public verdict of a reviewed leg (recorded on the leg; advisory), else None."""
        v = a_final.get(H.leg_id(r))
        return H.public_verdict(v) if v else None
    mx_of ={'TOP39': int(tc['max_legs']), 'PATTERN40': int(tc['max_legs']), 'MORNING_KO': S._num(cfg, 'top_best'), 'EVENING_KO': S._num(cfg, 'top_best'),
             'MULTISCORE': int(S._sub(cfg, 'multiscore')['max_legs']), 'LOTTERY': int(tc['max_legs']),
             'ODDS3': int(S._sub(cfg, 'odds3')['max_legs']), 'NONSENIOR': S._num(cfg, 'nonsenior_max'),
             **{k: S._num(cfg, 'theme_max') for k in THEME_KINDS}}
    if evid:                              # the same settings the v7 builders read (contract over S7.DEFAULTS)
        mx7 = int(S7._cfg(cfg7, 'max_legs'))
        mx_of.update({'EVIDENCE40': mx7, 'MULTISCORE': int(S7._cfg(cfg7, 'multiscore')['max_legs']),
                      'ODDS3': int(S7._cfg(cfg7, 'odds3')['max_legs']),
                      **{k: mx7 for k in ('MORNING_KO', 'EVENING_KO', 'NONSENIOR', *THEME_KINDS)}})
    if stats:
        mxs = int(cfg_s.get('max_legs') or SS.DEFAULT_MAX)
        mx_of.update({k: mxs for k in ('STATS_BEST', 'MORNING_KO', 'EVENING_KO', *SS.STORY_KINDS)})
        lmx = cfg_s.get('ladder_max')
        mx_of.update({k: int(SS.LADDER_MAX if lmx is None else lmx) for k in SS.GOALS_LADDER_KINDS})
        std = SS._standing(cfg_s)
        mx_of.update({'STATS_TOP20': int(std['top_max']),
                      **{k: int(std['odds_max_legs']) for k in SS.STANDING_TARGETS},
                      'NONSENIOR': SS.nonsenior_max(cfg_s)})
    m_slips, slips_meta, order, shipped = {}, {}, [], collections.OrderedDict()
    for kind in kinds:
        lab = (cfg7.get('labels') or {}).get(kind) if evid else (cfg_s.get('labels') or {}).get(kind) if stats else None
        lab = lab or P['labels'].get(kind, kind)
        mx = mx_of[kind]
        top, win = kind == 'PATTERN40', kind in WIN_KINDS      # PATTERN40 legs carry the blended win chance p and value
        full = slips[kind]
        for r in full:
            k = H.leg_id(r)
            # the Pattern 40 copy carries the blended-chance fields; the price-only TOP39 leg beats an evidence-v1
            # model-chance view of the same leg, so its record pick matches its price-only slate row
            # stats-v1: the stats view of a leg (its `stats` report) beats the price-only TOP39 copy
            if k not in shipped or top or (evid and kind == 'TOP39') or (stats and r.get('stats') is not None):
                shipped[k] = (r, top)
        bbd = kind not in full_not_booked
        maths = _maths(kind, full, maps)
        desc = (DESC_V7.get(kind) if evid else ((story_on and DESC_STORY.get(kind)) or DESC_STATS.get(kind)) if stats
                else None) or DESC[kind]
        desc = desc.format(n=mx, lo=float(tc['leg_odds_min']), hi=float(tc['leg_odds_max']), ag=tc['min_agree'], med=med)
        m_slips[kind] = [leg_v6(r, top, win, maths['selection_k'], a_of(r)) for r in full]
        slips_meta[kind] = dict(label=lab, max_legs=mx, legs=len(full), n_legs=len(full), **maths,
                                honest_note=S.honest_note(maths), description=desc, reason=reasons.get(kind) or None,
                                book_by_default=bbd, booked=bbd)
        if stats and kind in SS.LADDER_MARKETS:   # issue 13: the card's own all-legs chance, in plain words
            pa, sent = SS.p_all_legs(full), SS.chance_sentence(full)
            slips_meta[kind].update(p_all_legs=pa, chance_sentence=sent)
            if sent:
                slips_meta[kind]['honest_note'] = ' '.join(x for x in (sent[0].upper() + sent[1:] + '.',
                                                                       slips_meta[kind]['honest_note']) if x)
        if stats and kind in SS.STANDING_KINDS:   # issue 7: the real all-legs chance and the odds reached, in plain words
            pa = SS.p_all_legs(full)
            tot = SS.total_odds(full) if full else None
            tgt = SS.STANDING_TARGETS.get(kind)
            slips_meta[kind].update(p_all_legs=pa, total_odds=tot, target_odds=tgt,
                                    target_reached=None if tgt is None else bool(tot is not None and tot >= tgt - 1e-9),
                                    chance_sentence=None if pa is None else
                                    f'chance every leg wins: {pa * 100:.2f}% (independent legs assumed)')
            if pa is not None:
                head = f'Chance every leg wins: {pa * 100:.2f}% (independent legs assumed).'
                if tgt is not None and not slips_meta[kind]['target_reached']:
                    head += f' Reached {tot:.2f} of {tgt:g} odds.'
                slips_meta[kind]['honest_note'] = ' '.join(x for x in (head, slips_meta[kind]['honest_note']) if x)
        if bbd:
            order.append(kind)
        dropped = []
        for sfx, rule in H.derived_keys(kind, P):
            if rule == 'core_of':
                continue
            n = rule['first']
            # a rung as long as the full slip would duplicate it: no code; in evidence-v1 an unbooked full slip
            # (Multiscore) keeps its rung, else a short list books nothing
            if n >= len(full) and (bbd or not evid or not full):
                dropped.append(f'{kind}_{sfx}')
                continue
            key, dl = f'{kind}_{sfx}', full[:n]
            dm = _maths(key, dl, maps)
            m_slips[key] = [leg_v6(r, top, win, dm['selection_k'], a_of(r)) for r in dl]
            slips_meta[key] = dict(label=f'{lab} (Top {n})', max_legs=n, legs=len(dl), n_legs=len(dl), **dm,
                                   honest_note=S.honest_note(dm),
                                   description=f'Top {n} of {lab}: the first {n} legs of the full slip, in its rank order',
                                   reason=None if dl else 'the full slip is empty', book_by_default=True, booked=True,
                                   derived_of=kind, derived_rule=rule)
            order.append(key)
        slips_meta[kind]['rungs_dropped'] = dropped
    # ---- records (one per snapshot event, duplicates included)
    by_eid = collections.defaultdict(list)
    for r in legs:
        by_eid[str(r['eventId'])].append(r)
    kinds_of = collections.defaultdict(list)
    for kind in kinds:
        for r in slips[kind]:
            kinds_of[H.leg_id(r)].append(kind)
    ship_by_eid = collections.defaultdict(list)
    for lid, (r, top) in shipped.items():
        ship_by_eid[str(r['eventId'])].append((r, top))
    lead = 'STATS_BEST' if stats else 'TOP39'     # record positions follow the lead slip
    top_eids = [str(r['eventId']) for r in slips.get(lead) or []]
    top_lids = {H.leg_id(r) for r in slips.get(lead) or []}
    pick_rows = {}
    chosen_ids = {H.leg_id(c) for c in chosen + ns_chosen}
    for eid, rs in ship_by_eid.items():
        t = next(((r, tp) for r, tp in rs if H.leg_id(r) in top_lids), None)      # the Top best leg, else the best shipped
        if stats:                         # stats-v1: the fixture's chosen stats leg is its pick; TOP39 alone is no pick
            # (a goals-ladder leg that is not the fixture's chosen leg never becomes its pick; issue 13)
            t = next(((r, tp) for r, tp in rs if r.get('stats') is not None and H.leg_id(r) in chosen_ids), None)
            if t is None:
                continue
        pick_rows[eid] = t or min(rs, key=lambda x: S.rank_key_v6(x[0]))
    pos_order = top_eids + sorted((e for e in pick_rows if e not in set(top_eids)), key=lambda e: S.rank_key_v6(pick_rows[e][0]))
    position = {e: i + 1 for i, e in enumerate(pos_order)}
    records, reports, nobet = [], [], []

    def k_of(r, top):
        """A record leg's selection factor: PATTERN40's for its Pattern copy, else its first slip's."""
        ks = ['PATTERN40'] if top else [k for k in kinds_of[H.leg_id(r)] if k != 'PATTERN40'][:1]
        return S.selection_k_of(maps, ks[0]) if ks else 1.0
    dup_of = {id(e): kept for e, kept in dups}
    for e in events + [e for e, _ in dups]:
        eid = str(e.get('eventId'))
        lg = e.get('league') or ''
        vol = bool(H.VOLATILE_LEAGUE_RX.search(lg) or H.VOLATILE_RX.search(f"{e.get('home', '')} {e.get('away', '')}"))
        wom = bool(H.WOMEN_RX.search(lg) or H.WOMEN_RX.search(f"{e.get('home', '')} {e.get('away', '')}"))
        xh, xa = H.g(e, 'xg', 'home') or {}, H.g(e, 'xg', 'away') or {}
        is_dup = id(e) in dup_of
        fl = by_eid.get(eid, []) if not is_dup else []
        rec = {'method_version': H.METHOD_VERSION, 'eventId': eid, 'home': e.get('home'), 'away': e.get('away'),
               'league': e.get('league'), 'leagueId': e.get('leagueId'), 'kickoff_utc': e.get('kickoff_utc'),
               'labels': {'senior': bool(fl[0]['senior']) if fl else (not vol and not wom), 'thin': bool(fl and fl[0]['thin']),
                          'goal_rich': False, 'goal_rich_tier': None, 'goal_rich_reason': None,
                          'cup': bool(H.CUP_RX.search(lg)), 'women': wom, 'volatile': vol},
               'xg_present': bool(xh and xa), 'xg_src': f"{xh.get('src') or ''}/{xa.get('src') or ''}" if xh or xa else None,
               'v6': {'legs': len(fl), 'fd_matched': eid in fd, 'sources': list((fl[0].get('evidence') or {}).get('sources') or [])
                      if fl else []},
               'candidates': [], 'pick': None, 'no_bet': None}
        rep_status, rec_status, why = status.get(eid, ('ANALYZED', None, None))
        if is_dup:
            rep_status, rec_status, why = 'GATE_VETOED', 'DATA_ENTITY_MISMATCH', f'duplicate of {dup_of[id(e)]} (same teams and kick-off)'
        if not is_dup:
            cand, seen = [], set()
            for r, top in ship_by_eid.get(eid, []):
                seen.add(H.leg_id(r))
                cand.append(pick_v6(r, top=top, win=any(k in WIN_KINDS for k in kinds_of[H.leg_id(r)]),
                                    k=k_of(r, top)))
            for r in sorted(fl, key=S.rank_key_v6)[:5]:
                if H.leg_id(r) not in seen:
                    seen.add(H.leg_id(r))
                    cand.append(pick_v6(r))
            rec['candidates'] = cand
        if stats and eid in analyses:     # [stats-v1] the per-fixture story report and coverage census
            an = analyses[eid]
            ch = an.get('chosen') or {}
            rec['stats'] = {k: an.get(k) for k in ('story_scores', 'story_lead', 'story_order', 'story_unscored',
                                                   'story_no_line', 'no_bet_reason', 'metrics', 'data_version',
                                                   'xg_src', 'xg_kind', 'xg_source', 'played_min', 'coverage',
                                                   'stats_src')}
            rec['stats']['chosen'] = ({k: ch.get(k) for k in ('story', 'key', 'odds', 'p_stats', 'delta_p', 'ev',
                                                              'chosen_by')} if ch else None)
        if eid in pick_rows and rec_status is None and not is_dup:
            r, top = pick_rows[eid]
            rec['status'] = 'PICK'
            rec['pick'] = pick_v6(r, position[eid], kinds_of[H.leg_id(r)], top,
                                  any(k in WIN_KINDS for k in kinds_of[H.leg_id(r)]), k_of(r, top), a_of(r))
        else:
            if rec_status is None:
                rec_status = 'NO_BET'
                why = ('priced legs exist but none entered a slip' if fl else
                       'no market passed the v6 pool rules (bookable, gradeable, de-viggable, not started)')
                if stats and (analyses.get(eid) or {}).get('no_bet_reason'):
                    why = analyses[eid]['no_bet_reason']
            rec['status'] = 'NO_BET' if rec_status == 'NO_BET' else rec_status
            reason = {'BETTING_CLOSED': 'BETTING_CLOSED', 'INSUFFICIENT_DATA': 'INSUFFICIENT_DATA',
                      'DATA_ENTITY_MISMATCH': 'DATA_ENTITY_MISMATCH'}.get(rec_status, 'NO_MARKET_PASSES')
            best = min(fl, key=S.rank_key_v6) if fl else None
            closest = {'type_key': H.market_names(best)[2], 'why_rejected': ['NOT_SELECTED']} if best else None
            rec['no_bet'] = {'reason': reason, 'detail': why, 'closest_candidate': closest}
            nobet.append({'eventId': eid, 'home': str(e.get('home') or ''), 'away': str(e.get('away') or ''),
                          'league': e.get('league'), 'kickoff_utc': e.get('kickoff_utc'), 'reason': reason, 'closest': closest})
        records.append(rec)
        reports.append({'key': eid, 'fixture': f"{e.get('home')} v {e.get('away')}", 'tier': None, 'league': e.get('league'),
                        'status': rep_status, 'suppressions': [why] if why and rep_status != 'ANALYZED' else []})
    # ---- census + method
    st_counts = collections.Counter(r['status'] for r in records)
    # [2026-11-26 board audit] Same fix as hfpts_selection_engine.py: count what
    # the legs carry instead of asserting that every PICK is STRONG.
    tier_counts = collections.Counter(r.get('tier') for r in legs if r.get('tier'))
    routed = [r['route'] for r in legs if r.get('route')]
    gains = [x.get('odds_gain') for x in routed if x.get('odds_gain') is not None]
    census = {'events': len(records), 'analysed': len(analysed), 'priced': len(legs), 'gated': len(legs), 'duplicates': len(dups),
              'banned': sum(1 for e in events if str(e.get('eventId')) in banned),
              **{k: st_counts.get(k, 0) for k in ('PICK', 'NO_BET', 'BETTING_CLOSED', 'INSUFFICIENT_DATA', 'DATA_ENTITY_MISMATCH')},
              'STRONG': tier_counts.get('STRONG', 0), 'SUPPORTED': tier_counts.get('SUPPORTED', 0),
              'PRICE_ONLY': tier_counts.get('PRICE_ONLY', 0),
              'no_bet_reasons': dict(collections.Counter(n['reason'] for n in nobet)),
              'selectionMode': 'directive', 'engine': H.ENGINE_ID, 'slips': {k: len(slips[k]) for k in kinds}, 'cores': {},
              'snapshot': {'scraped_at': scraped, 'age_h': age_h, 'stale': bool(age_h is not None and age_h > H.CFG['stale_hours'])},
              'families_gated': dict(collections.Counter(r['fam'] for r in legs)), 'enrich': False}
    v6 = {'calibration': calibration,
          'fd': {'path': str(fdp), 'fixtures': len(analysed), 'matched': sum(1 for e in analysed if str(e.get('eventId')) in fd)},
          'pool': {'fixtures': len({str(r['eventId']) for r in legs}), 'legs': len(legs), 'excluded': dict(exc)},
          'routing': {'routed': len(routed), 'mean_gain': (sum(gains) / len(gains)) if gains else None},
          'flags': fstats, 'evidence_rule': (cfg.get('evidence') or {}).get('rule') or pool.EVIDENCE_DEFAULT['rule'],
          'median_ko': med, 'top': dict({k: tc[k] for k in ('leg_odds_min', 'leg_odds_max', 'max_legs', 'N', 'n', 'min_agree', 'max_red')},
                      value_check=bool(tc.get('value_check', True)), blend_from_flags=bool(getattr(_F, 'BLEND', None)))}
    now_iso = H.iso_z(now)
    method = {
        'METHOD_VERSION': H.METHOD_VERSION, 'NOW': now_iso, 'engine': H.ENGINE_ID, 'engineId': H.ENGINE_ID,
        'engineVersion': ENGINE_VERSION, 'profile': 'hfpts', 'seven': True, 'calibration': calibration,
        'method': {'seven': True, 'engine': H.ENGINE_ID, 'selection': 'v6', 'min_odds': float(tc['leg_odds_min']),
                   'max_odds': float(tc['leg_odds_max']), 'buffer_min': H.CFG['buffer_min'], 'slip_layout': layout},
        'census': census, 'slips': m_slips, 'slips_meta': slips_meta, 'coverage_floor': None,
        'slip_layout': layout, 'slip_order': order,
        'slip_policy': {'fill_order': list(kinds), 'extra_kinds': list(P.get('extra_kinds') or []),
                        'derived': json.loads(json.dumps(P['derived']))},
        'records': records, 'analyst': analyst, 'board': m_slips.get('STATS_BEST' if stats else 'TOP39') or [], 'v6': v6,
    }
    if evid:                              # [v7 phase 4] run-level counts for the report header
        n_ev = sum(1 for r in legs if S7.has_evidence(r))
        method['v7'] = {'layout': layout, 'rule': 'value-test-no-price-band',
                        'counts': {'priced': len(legs), 'with_model_chance': n_ev, 'searched': len(legs),
                                   'skipped': sum(exc.values()), 'skipped_by_reason': dict(exc),
                                   'unknown_market_names': int(exc.get('unknown_market', 0))},
                        'model': {'module': M is not None, 'loaded': model is not None, 'path': mpath7,
                                  'as_of': (model or {}).get('as_of'), 'n_days': (model or {}).get('n_days'),
                                  'modelled_legs': n_ev}}
        if not n_ev:
            warnings.append('evidence-v1: no leg carries the v7 model fields, so every evidence slip is empty (never filled from the price)')
    stats_cal = None
    if stats:                             # [stats-v1] run-level counts for the report header
        nb = collections.Counter((a.get('no_bet_reason') or '').split(':')[0] for a in analyses.values()
                                 if not a.get('chosen'))
        sc_eff = {**STY.DEFAULT_STATS, **cfg_s}
        stats_cal = {'blend': STY.blend_enabled(), 'blend_w': STY.blend_weight(cfg_s),
                     'family_maps': STY.family_maps_enabled(), 'maps_as_of': (maps or {}).get('as_of'),
                     'applied_legs': sum(1 for r in chosen if r.get('p_blend') is not None),
                     'skipped_legs': sum(1 for r in chosen if r.get('uncalibrated')),
                     'mapped_legs': sum(1 for r in chosen if r.get('calib_family')),
                     'corner_capped_legs': sum(1 for r in chosen if r.get('cap')),
                     'gate': {'min_p': float(sc_eff['gate_min_p']), 'max_edge': float(sc_eff['gate_max_edge']),
                              'failed_legs': sum(int(a.get('gate_failed_legs') or 0) for a in analyses.values()),
                              'no_bet_fixtures': nb.get('gate', 0)},
                     'market_only_chosen': sum(1 for r in chosen if r.get('tier') == 'market-only'),
                     'min_played': int(sc_eff['min_played'])}
        cov = [a['coverage'] for a in analyses.values() if a.get('coverage')]
        method['stats'] = {
            'layout': layout, 'rule': 'stats-story-one-line-per-fixture', 'live_stories': live,
            'story_market': story_on, 'market_coverage': _market_coverage(events, analyses),
            'cs_model': {'path': cs_file, 'loaded': cs_params is not None, 'rung': cfg_s.get('cs_model'),
                         'as_of': (cs_params or {}).get('as_of')},
            'counts': {'analysed': len(analyses), 'chosen': len(chosen), 'nonsenior_chosen': len(ns_chosen),
                       'no_bet': sum(nb.values()),
                       'no_bet_by_reason': dict(nb), 'story_mix': dict(collections.Counter(r['story'] for r in chosen)),
                       'badge_value': sum(1 for r in chosen if r.get('badge_value')),
                       'badge_ev': sum(1 for r in chosen if r.get('badge_ev'))},
            'stats_src': dict(stats_src),
            'gate': {'state_path': st_path, 'state_as_of': (st_state or {}).get('as_of'), 'suspended': suspended,
                     'calibration_path': cal_path, 'calibration_loaded': story_cal is not None,
                     'calibration_enabled': STY.calibration_enabled(),
                     'calibrated_legs': sum(1 for r in chosen if r.get('p_stats_raw') is not None)},
            # fix plan 2026-11-23 (PR 3): what the blend / map / gate / min-games rules did on this run
            'calibration': stats_cal,
            'coverage': {'market_ids': sum(c['total'] for c in cov), 'scored': sum(c['n_scored'] for c in cov),
                         'logged_only': sum(c['n_logged_only'] for c in cov)}}
        if suspended:
            warnings.append(f"stats-v1: {len(suspended)} stor{'y' if len(suspended) == 1 else 'ies'} suspended by the "
                            f"PR 4b gate (state {(st_state or {}).get('as_of')}): "
                            + '; '.join(f'{s} ({r})' for s, r in sorted(suspended.items())))
        if not live:
            warnings.append('stats-v1: slips.stats.live_stories is empty, so no stats slip is booked (shadow only)')
        method['stats']['selection_arm'] = {'arm': arm, 'source': 'story selector (owner 2026-11-29)'}
    method['verifier'] = verifier
    rows = []
    for r in slips.get('STATS_BEST' if stats else 'TOP39') or []:
        row = H.slate_row(r, a_final.get(H.leg_id(r)))
        row['stakePct'] = 0.0              # decision 15: no stake on the v6 board
        rows.append(row)
    em_method = {k: v for k, v in method.items() if k != 'records'}
    sidecar_sha = inputs.get('sidecarSha256') or (H._sha256_file(sidecars[0]) if sidecars else None)
    engine_meta = {'engine': 'python', 'engineId': H.ENGINE_ID, 'engineVersion': ENGINE_VERSION, 'schemaVersion': schema_version,
                   'analystStatus': analyst.get('status') or 'off', 'analystResumed': bool(analyst.get('resumed')),
                   'analystUnreviewed': len(analyst.get('unreviewed') or []), 'inputsHash': inputs_hash,
                   'sidecar': os.path.basename(str(sidecars[0])) if sidecars else None, 'sidecarSha256': sidecar_sha,
                   'webGateBlocked': bool(inputs.get('webGateBlocked')), 'ledgerN': inputs.get('ledgerN', 0),
                   # stats-v1: what the blend/map step did (fix plan PR 3); other layouts: the TS input as before
                   'calibrationFactor': (dict(stats_cal, ts_factor=inputs.get('calibrationFactor')) if stats_cal
                                         else inputs.get('calibrationFactor')),
                   'enrichmentInputs': {'newsByTeam': inputs.get('newsByTeam') or {}, 'lakeBaselines': inputs.get('lakeBaselines'),
                                        'calibrationFactor': inputs.get('calibrationFactor')},
                   'census': census, 'warnings': warnings, 'method': em_method, 'elapsedSec': round(clock() - t_start, 1),
                   'selectionArm': arm}   # fix plan issue 8: always stamped ('engine' outside stats-v1)
    slate = {'schemaVersion': schema_version, 'engine': 'python', 'date': date, 'nowUtc': now_iso, 'engineMeta': engine_meta,
             'boardCounts': {'ceiling': int(tc['max_legs']), 'selectedRows': len(rows), 'quarantinedRows': 0,
                             'fixtureReports': len(reports)},
             'fixturesAnalyzed': len(analysed), 'viableCount': len(legs), 'fixtureCount': len({r['eventId'] for r in rows}),
             'top39': rows, 'selectedTop39': json.loads(json.dumps(rows)), 'reserves': [], 'noBet': not rows,
             'generatedAt': now_iso, 'fixtureReports': reports, 'noBetFixtures': nobet}
    san_p = SAN.load_params(slip_params_path)
    slate['sanityGates'] = SAN.sanity_gates(rows, san_p)
    slate['verdictSummary'] = SAN.verdict_summary(rows, bool(census['snapshot']['stale']), san_p)
    if not rows:
        slate['noBetCause'] = reasons.get('STATS_BEST' if stats else 'TOP39') or 'no Top best leg qualified'
    errs = H.validate_slate(slate)
    if errs:
        raise H.SchemaViolation('; '.join(errs))
    if stats and story_on:                # [HTML 2 board, owner 2026-11-29] the data the second Telegram board renders
        try:
            H._atomic_write(out / f'story_board_{date}.json',
                            SM.add_value_gate_count(SB.build(date, now_iso, events, analyses, status, m_slips,
                                                             H.METHOD_VERSION, live, analyst_status=analyst.get('status') or 'off'), analyses))
        except Exception as err:         # the board is an extra deliverable: never block the slate on it
            print(f'warning: story board data not written: {type(err).__name__}: {str(err)[:120]}', file=sys.stderr)
    H.write_method(out / f'method_{date}.json', method)
    spath = out / f'slate_{date}.json'
    H._atomic_write(spath, slate)
    return spath, slate, method
