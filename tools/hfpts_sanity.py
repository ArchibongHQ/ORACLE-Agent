"""Slate sanity gates and verdict summary for the Python (HFPTS v6) slate writer.

Pure functions over slate rows (the dicts `hfpts_selection_engine.slate_row` builds). Same thresholds as the
TypeScript tripwires in packages/engine/src/marketsV3/oracleBetMarketEngine.ts (cap-rate > 0.25, direction skew
> 0.7, side skew > 0.7 with at least 8 side rows). Thresholds live in contract/method_params.json
`slate_sanity`; the defaults below are only used when that block is absent.
"""
import json
import re
from pathlib import Path

DEFAULTS = {'cap_rate_max': 0.25, 'direction_skew_max': 0.7, 'side_skew_max': 0.7, 'side_min_rows': 8,
            'family_cap': 5, 'confidence_high': 0.75, 'confidence_medium': 0.65}
_CONTRACT = Path(__file__).resolve().parent.parent / 'contract'
# The LAST direction word decides: 'Corners - Over/Under Under 10.5' is Under, 'Both Halves Over 1.5 No' is No.
_DIR = re.compile(r'\b(over|under|yes|no)\b', re.I)
_SIDE = None


def load_params(path=None):
    """DEFAULTS overlaid with contract/method_params.json `slate_sanity` (the JSON is never written)."""
    try:
        with open(path or (_CONTRACT / 'method_params.json'), encoding='utf-8') as f:
            block = (json.load(f) or {}).get('slate_sanity') or {}
    except Exception:
        block = {}
    return {**DEFAULTS, **{k: v for k, v in block.items() if k in DEFAULTS}}


def _label(r):
    return f"{r.get('home')} v {r.get('away')} | {r.get('market')}"


def _side_of(market_type):
    global _SIDE
    if _SIDE is None:
        try:
            with open(_CONTRACT / 'market_types.json', encoding='utf-8') as f:
                _SIDE = {t['type']: t['side'] for t in json.load(f).get('marketTypes') or []}
        except Exception:
            return 'neutral'  # not cached: the next call retries the read
    return _SIDE.get(market_type, 'neutral')


def _is_over(r):
    words = _DIR.findall(str(r.get('market') or ''))
    return bool(words) and words[-1].lower() in ('over', 'yes')


def cap_rate(rows, family_cap=DEFAULTS['family_cap']):
    """Share of legs sitting beyond the per-family exposure cap (legs in a family above `family_cap`)."""
    if not rows:
        return 0.0
    counts = {}
    for r in rows:
        counts[r.get('family')] = counts.get(r.get('family'), 0) + 1
    return sum(max(0, n - family_cap) for n in counts.values()) / len(rows)


def direction_skew(rows):
    """Share of the majority direction, Over/Yes legs against everything else (Under/No/other)."""
    if not rows:
        return 0.0
    over = sum(1 for r in rows if _is_over(r))
    return max(over, len(rows) - over) / len(rows)


def side_skew(rows, min_rows=DEFAULTS['side_min_rows']):
    """(skew, home_count, away_count) over rows whose market type names a side; skew 0 below `min_rows` side rows."""
    sides = [_side_of(r.get('marketType')) for r in rows]
    home, away = sides.count('home'), sides.count('away')
    n = home + away
    return (max(home, away) / n if n >= min_rows else 0.0), home, away


def sanity_gates(rows, p=None):
    p = {**DEFAULTS, **(p or {})}
    cr, ds = cap_rate(rows, p['family_cap']), direction_skew(rows)
    ss, home, away = side_skew(rows, p['side_min_rows'])
    notes = []
    if cr > p['cap_rate_max']:
        notes.append(f'cap-rate {cr * 100:.0f}% > {p["cap_rate_max"] * 100:.0f}% of legs sit beyond the per-family cap of {p["family_cap"]}')
    if ds > p['direction_skew_max']:
        notes.append(f'direction skew {ds * 100:.0f}% one-sided (Over/Yes vs the rest) - check for stale baselines before trusting')
    if ss > p['side_skew_max']:
        notes.append(f'side skew {ss * 100:.0f}% one-sided ({away} away / {home} home side legs)')
    return {'capRate': round(cr, 4), 'capRateTripped': cr > p['cap_rate_max'],
            'directionSkew': round(ds, 4), 'directionSkewTripped': ds > p['direction_skew_max'],
            'sideSkew': round(ss, 4), 'sideSkewTripped': ss > p['side_skew_max'],
            'sideAwayCount': away, 'sideHomeCount': home, 'note': '; '.join(notes) or 'clean'}


def verdict_summary(rows, degraded=False, p=None):
    p = {**DEFAULTS, **(p or {})}
    if not rows:
        return {'bestSupported': 'N/A', 'userSelected': '', 'biggestRisk': 'No qualifying candidates', 'confidence': 'Low'}
    gap = lambda r: float(r.get('pVote') or 0) - float(r.get('marketFair') or 0)
    worst = max(rows, key=gap)
    thin = next((r for r in rows if r.get('dataTier') == 'C'), None)
    if gap(worst) > 0:
        risk = (f"{_label(worst)}: stats chance {float(worst.get('pVote') or 0) * 100:.0f}% "
                f"vs market {float(worst.get('marketFair') or 0) * 100:.0f}% (largest model-over-market gap)")
    elif thin:
        risk = f'{_label(thin)}: thinnest data tier (C)'
    else:
        risk = 'No standout risk'
    avg = sum(float(r.get('modelProb') or 0) for r in rows) / len(rows)
    degraded = degraded or thin is not None
    conf = 'High' if avg >= p['confidence_high'] and not degraded else 'Medium' if avg >= p['confidence_medium'] else 'Low'
    return {'bestSupported': _label(rows[0]), 'userSelected': '', 'biggestRisk': risk, 'confidence': conf}
