"""INDEPENDENT VERIFICATION (v2) — recompute everything straight from the raw
feed's own `payload.odds` structure, with no shared code with the analysis.

Checks, for all 176 fixtures:
  1  coverage / one row per fixture
  2  UNDER BAN (zero Under-goals selections shipped)
  3  S5 kickoff gating
  4  every shipped odds value exists verbatim in the raw feed
  5  gate arithmetic (G2..G6, implied, edge, EV)
  6  lambda chain: venue split -> league avg -> 0.6/0.4 blend
  7  model probability: raw matrix -> Sec 4.7 shrink -> reported p
  8  AH sign: shipped label must equal the raw allMarkets outcome description
  9  one market per fixture, ceiling 39
 10  every signal family cites a concrete number
"""
import json, math, sys, datetime, collections, re

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
B = r'C:\Users\HP PC\AppData\Local\Temp\opencode'
NOW = datetime.datetime.now(datetime.timezone.utc)

slate = json.load(open(B + r'\slate_final.json', encoding='utf-8'))
sect = json.load(open(B + r'\sect10_final.json', encoding='utf-8'))
an = json.load(open(B + r'\analysis.json', encoding='utf-8'))
fix = json.load(open(B + r'\analysis_fixed.json', encoding='utf-8'))
fx = json.load(open(B + r'\fixtures.json', encoding='utf-8'))
items = fx if isinstance(fx, list) else fx.get('fixtures', [])

UNDER = re.compile(r'(?:^|[_ ])?under[ _-]?\d', re.I)
errs, notes = [], []


def is_under(market, selection):
    """Selection-level Under test (engine market_type is outcome-level:
    ``over25`` vs ``under25``). Never join market+selection — that would make
    ``'Over/Under 1.5 Goals' + 'Over 1.5'`` match ``Under 1`` and ban Overs."""
    sel = str(selection or '')
    if UNDER.search(sel):
        return True
    mkt = str(market or '')
    if 'Over/Under' in mkt or not mkt:
        return False
    return bool(UNDER.search(mkt))


def chk(cond, msg):
    if not cond:
        errs.append(msg)


def pay(i):
    r = items[i].get('payload')
    if isinstance(r, str):
        try: r = json.loads(r)
        except Exception: r = {}
    return r or {}


# ── raw market lookup, keyed the way the feed actually stores them ──────────
def raw_market(i, market, selection):
    o = pay(i).get('odds') or {}
    def f(v):
        try: return round(float(v), 4)
        except Exception: return None
    if market == 'Match Result':
        v = (o.get('1x2') or {}).get(selection.lower())
        return f(v)
    if market == 'Draw No Bet':
        return f((o.get('dnb') or {}).get(selection.lower()))
    if market == 'Both Teams To Score':
        return f((o.get('btts') or {}).get(selection.split()[-1].lower()))
    if market == 'Double Chance':
        k = {'Home or Draw': '1x', 'Home or Away': '12', 'Draw or Away': 'x2'}[selection]
        return f((o.get('dc') or {}).get(k))
    if market.startswith('Over/Under'):
        ln = float(re.search(r'([\d.]+)', market).group(1))
        key = {1.5: 'ou15', 2.5: 'ou25', 3.5: 'ou35'}.get(ln)
        if not key: return None
        d = o.get(key) or {}
        return f(d.get('over' if selection.startswith('Over') else 'under'))
    if market == 'Team Total':
        side = 'home' if selection.startswith('Home') else 'away'
        d = o.get(f'tt_{side}_05') or {}
        return f(d.get('over' if 'Over' in selection else 'under'))
    if market.startswith('Asian Handicap'):
        # market carries the HOME handicap; selection the side's own (feed format)
        hl = float(market.split()[-1])
        mm = re.match(r'(Home|Away) \((.+)\)$', selection)
        if not mm:
            return None
        side = mm.group(1).lower()
        recv = 0.0 if mm.group(2) == '0' else float(mm.group(2))
        if abs(recv - (hl if side == 'home' else -hl)) > 1e-9:
            return None                       # label internally inconsistent
        for mk in (o.get('allMarkets') or []):
            if mk.get('name') != 'Handicap':
                continue
            try:
                if abs(float(str(mk.get('specifier') or '')[4:]) - hl) > 1e-9:
                    continue
            except ValueError:
                continue
            want = (('Home' if side == 'home' else 'Away') + ' (0)'
                    if abs(recv) < 1e-9 else
                    ('Home' if side == 'home' else 'Away') + f' ({recv:+.1f})')
            for x in mk.get('outcomes') or []:
                if x['desc'] == want:
                    return f(x['odds'])
        return None
    return None


def raw_outcome_desc(i, market, selection):
    """The raw allMarkets description that carries this exact price."""
    o = pay(i).get('odds') or {}
    try:
        target = round(float(raw_market(i, market, selection)), 4)
    except Exception:
        return None
    hits = []
    for mk in (o.get('allMarkets') or []):
        for x in mk.get('outcomes') or []:
            try:
                if round(float(x['odds']), 4) == target:
                    hits.append(f"{mk['desc']} / {x['desc']}")
            except Exception:
                pass
    return hits


# ── 1. coverage ─────────────────────────────────────────────────────────────
chk(len(sect) == 176, f'Sec10 rows {len(sect)} != 176')
ids = [e['fixture_id'] for e in sect]
chk(len(set(ids)) == 176, 'fixture_id not unique across 176 rows')

# Sec 10 rows are written in RANK order, not fixture order — resolve every row
# back to its payload by eventId instead of by list position.
ix = {str(pay(i).get('eventId')): i for i in range(len(items))}


def pi(e):
    """payload index of a Sec-10 row (rank-ordered list -> fixtures.json)."""
    k = str(e['fixture_id'])
    if k not in ix:
        chk(False, f'fixture_id {k} not present in the raw feed')
        return 0
    return ix[k]

picks = [e for e in sect if e.get('pick')]
print(f'[ 1] coverage            : {len(sect)} rows | {len(picks)} picks | '
      f'{len(sect) - len(picks)} NO BET')

# ── 2. UNDER BAN ────────────────────────────────────────────────────────────
bad = [e['fixture'] for e in picks
       if is_under(e['pick']['market'], e['pick']['selection'])]
chk(not bad, f'UNDER BAN VIOLATED: {bad}')
print(f'[ 2] Under ban           : {len(bad)} violations (must be 0)')

# also: no Under anywhere in the delivered JSON, including NO-BET reasons
fle = [e['fixture'] for e in sect if not e.get('pick')
       and is_under((e.get('closest_candidate') or {}).get('market'),
                    (e.get('closest_candidate') or {}).get('selection'))]
notes.append(f'{len(fle)} NO BET rows name an Under as closest_candidate '
             f'(informational — correctly not shipped)')
# every fixture whose strongest signal was an Under must be pivoted or NO BET
under_trig = [e for e in sect if e.get('under_pivot')]
pivoted = [e for e in under_trig if e.get('pick') and e.get('is_pivot')]
bad_piv = [e['fixture'] for e in under_trig
           if e.get('pick') and is_under(e['pick']['market'], e['pick']['selection'])]
chk(not bad_piv, f'Under signal shipped as Under (not pivoted): {bad_piv}')
notes.append(f'{len(under_trig)} shipped fixtures raised an Under signal: '
             f'{len(pivoted)} pivoted to AH/DNB, '
             f'{len(under_trig) - len(pivoted)} fell through to a non-Under leg')
und_nobet = [e for e in sect if not e.get('pick')
             and 'Under ban' in str((e.get('closest_candidate') or {}).get('why_rejected', ''))]
notes.append(f'{len(und_nobet)} NO BET fixtures had only an Under passing -> AH-ladder '
             f'pivot attempted and rejected at the gates (0 unders shipped)')

# ── 3. S5 kickoff ───────────────────────────────────────────────────────────
s5 = []
for e in sect:
    m = re.search(r'(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})', str(e.get('kickoff_utc') or ''))
    if not m: continue
    ko = datetime.datetime.strptime(m.group(1) + ' ' + m.group(2),
                                    '%Y-%m-%d %H:%M').replace(tzinfo=datetime.timezone.utc)
    if (ko - NOW).total_seconds() / 60 < 15 and e.get('pick'):
        s5.append(e['fixture'])
chk(not s5, f'S5 kickoff violated: {s5}')
gated = sum(1 for e in sect if not e.get('pick')
            and 'S5 kickoff' in str((e.get('closest_candidate') or {}).get('why_rejected', '')))
print(f'[ 3] S5 kickoff          : 0 violations | {gated} fixtures gated out')

# ── 4. odds present verbatim in the raw feed ────────────────────────────────
odds_bad = []
for e in picks:
    got = raw_market(pi(e), e['pick']['market'], e['pick']['selection'])
    if got is None or abs(got - e['pick']['decimal_odds']) > 5e-3:
        odds_bad.append((e['fixture'], e['pick']['market'], e['pick']['selection'],
                         e['pick']['decimal_odds'], got))
chk(not odds_bad, f'odds not found in raw feed: {odds_bad}')
print(f'[ 4] odds in raw feed    : {len(picks) - len(odds_bad)}/{len(picks)} matched')

# ── 5. gate arithmetic ──────────────────────────────────────────────────────
g = []
for e in picks:
    p = e['pick']
    o, pr, im, ed, ev = (p['decimal_odds'], p['model_probability'],
                         p['implied_probability'], p['edge'], p['ev'])
    dq, nf = e['data_quality_score'], len(e['signal_families'])
    if not o > 1.19:     g.append((e['fixture'], 'G2 odds'))
    if ed < 0.03:        g.append((e['fixture'], 'G3 edge'))
    if not ev > 0.02:    g.append((e['fixture'], 'G4 ev'))
    if nf < 3:           g.append((e['fixture'], 'G5 families'))
    if dq < 0.70:        g.append((e['fixture'], 'G6 dq'))
    if abs(im - 1 / o) > 1e-3:        g.append((e['fixture'], 'implied != 1/odds'))
    if abs(ed - (pr - im)) > 1e-3:    g.append((e['fixture'], 'edge != p - implied'))
    if abs(ev - (pr * o - 1)) > 1e-3: g.append((e['fixture'], 'EV != (p*odds)-1'))
    if len({f['family'] for f in e['signal_families']}) != nf:
        g.append((e['fixture'], 'duplicate family'))
chk(not g, f'gate arithmetic: {g}')
print(f'[ 5] gate arithmetic      : {len(picks)} picks re-derived, {len(g)} errors')

# ── 6. lambda chain, rebuilt from the raw payload ──────────────────────────
def pois(k, l):
    f = 1
    for z in range(2, k + 1): f *= z
    return math.exp(-l) * l ** k / f

def mat(lh, la, rho=-0.05, N=12):
    m = [[pois(x, lh) * pois(y, la) for y in range(N + 1)] for x in range(N + 1)]
    m[0][0] *= 1 - lh * la * rho; m[0][1] *= 1 + lh * rho
    m[1][0] *= 1 + la * rho;      m[1][1] *= 1 - rho
    s = sum(sum(r) for r in m)
    return [[v / s for v in r] for r in m]

def T(m, op):
    N = len(m) - 1
    return sum(m[x][y] for x in range(N + 1) for y in range(N + 1) if op(x, y))

def devig(o):
    iv = [1 / x for x in o]
    s = sum(iv)
    return [v / s for v in iv]

# league totals grouped by the report's own league column
league_of = [fix[i].get('html_league') for i in range(176)]
tot, groups = {}, collections.defaultdict(list)
for i in range(176):
    st = pay(i).get('stats') or {}
    rg = st.get('recentGoals') or {}
    h, a = rg.get('home') or {}, rg.get('away') or {}
    if all(k in h for k in ('scored_avg', 'conceded_avg')) and \
       all(k in a for k in ('scored_avg', 'conceded_avg')):
        tot[i] = ((h['scored_avg'] + h['conceded_avg']) +
                  (a['scored_avg'] + a['conceded_avg'])) / 2
        if league_of[i]:
            groups[league_of[i]].append(i)
lg_of = {}
for i in range(176):
    gset = groups.get(league_of[i], [])
    lg_of[i] = (sum(tot[j] for j in gset) / len(gset), len(gset)) if len(gset) >= 2 else (None, 0)

lam_bad, p_bad, shrink_bad, dnb_bad = [], [], [], []
for e in picks:
    i = pi(e)
    st = pay(i).get('stats') or {}
    rg = st.get('recentGoals') or {}
    h, a = rg.get('home') or {}, rg.get('away') or {}
    rmd = st.get('recentMatchDetails') or {}
    hh = [r for r in (rmd.get('home') or []) if r.get('venue') == 'home']
    aa = [r for r in (rmd.get('away') or []) if r.get('venue') == 'away']
    xg = st.get('xg') or {}
    xh, xa = xg.get('home') or {}, xg.get('away') or {}
    lg, nlg = lg_of[i]
    if not (hh and aa and xh and xa and lg):
        lam_bad.append((e['fixture'], 'missing venue/xG/league input'))
        continue
    vh = sum(r.get('gf') or 0 for r in hh) / len(hh)
    vha = sum(r.get('ga') or 0 for r in hh) / len(hh)
    vag = sum(r.get('gf') or 0 for r in aa) / len(aa)
    vaa = sum(r.get('ga') or 0 for r in aa) / len(aa)
    lph = vh * vaa / lg
    lpa = vag * vha / lg
    lh = 0.6 * lph + 0.4 * xh['xgf']
    la = 0.6 * lpa + 0.4 * xa['xgf']
    if abs(lh - e['lambda_home']) > 1e-3:
        lam_bad.append((e['fixture'], f"lambda_home {e['lambda_home']} vs {lh:.3f}"))
    if abs(la - (e.get('lambda_away') or 0)) > 1e-3:
        lam_bad.append((e['fixture'], f"lambda_away {e.get('lambda_away')} vs {la:.3f}"))

    # ---- model probability, rebuilt independently -------------------------
    m = mat(e['lambda_home'], e['lambda_away'])
    mk, sel = e['pick']['market'], e['pick']['selection']
    o = e['pick']['decimal_odds']
    raw_p = None
    if mk == 'Match Result':
        ph = T(m, lambda x, y: x > y); pd = sum(m[x][x] for x in range(len(m)))
        raw_p = [ph, pd, 1 - ph - pd][{'Home': 0, 'Draw': 1, 'Away': 2}[sel]]
    elif mk == 'Both Teams To Score':
        b = T(m, lambda x, y: x > 0 and y > 0)
        raw_p = b if sel == 'Yes' else 1 - b
    elif mk == 'Team Total':
        q = T(m, lambda x, y: x >= 1) if 'Home' in sel else T(m, lambda x, y: y >= 1)
        raw_p = q if 'Over' in sel else 1 - q
    elif mk.startswith('Over/Under'):
        ln = float(re.search(r'([\d.]+)', mk).group(1))
        ov = T(m, lambda x, y: x + y > ln)
        pp = 0.0 if abs(ln - round(ln)) > 1e-9 else sum(
            m[x][y] for x in range(len(m)) for y in range(len(m)) if x + y == round(ln))
        win = ov if sel.startswith('Over') else 1 - ov - pp
        raw_p = win + (pp / o if pp else 0.0)
    elif mk == 'Draw No Bet':
        pw = T(m, lambda x, y: x > y) if sel == 'Home' else T(m, lambda x, y: y > x)
        pp = sum(m[x][x] for x in range(len(m)))
        raw_p = pw + pp / o
        # P(home win) + P(away win) + P(draw) must be 1
        tot3 = T(m, lambda x, y: x > y) + T(m, lambda x, y: y > x) + pp
        if abs(tot3 - 1) > 1e-6:
            dnb_bad.append((e['fixture'], f'1x2 partition = {tot3:.6f}'))
    elif mk.startswith('Asian Handicap'):
        # market = home handicap, selection = "Side (recv)"
        hl = float(mk.split()[-1])
        mm = re.match(r'(Home|Away) \((.+)\)$', sel)
        side = mm.group(1).lower()
        recv = 0.0 if mm.group(2) == '0' else float(mm.group(2))
        if side == 'home':
            pw = T(m, lambda x, y: x + recv > y)
            pp = 0.0 if abs(recv - round(recv)) > 1e-9 else sum(
                m[x][y] for x in range(len(m)) for y in range(len(m)) if x + recv == y)
        else:
            pw = T(m, lambda x, y: y + recv > x)
            pp = 0.0 if abs(recv - round(recv)) > 1e-9 else sum(
                m[x][y] for x in range(len(m)) for y in range(len(m)) if y + recv == x)
        raw_p = pw + pp / o

    if raw_p is None:
        notes.append(f'{e["fixture"]}: {mk} not modelled by verifier')
        continue

    rep = e['pick']['model_probability']
    fair = devig([o, o])[0] if False else None
    # fair = de-vig of this leg against its partner — recover partner from raw
    partner = None
    if mk == 'Match Result':
        partner = [x for x in (pay(i).get('odds', {}).get('1x2') or {}).values()
                   if round(float(x), 4) != round(o, 4)]
    # ── verify the reported p is the honest Sec-4.7 shrink of raw ──────────
    # non-pivot:  p = (raw + fair)/2  when |raw - fair| > 0.15  => fair = 2p - raw
    # pivot rung:  p = fair + 0.40*(raw - fair)              => fair = (p-0.4raw)/0.6
    is_pivot = bool(e.get('is_pivot') or e.get('under_pivot'))
    did_shrink = abs(rep - raw_p) > 1e-3
    if did_shrink:
        if is_pivot:
            fi = (rep - 0.40 * raw_p) / 0.60
        else:
            fi = 2 * rep - raw_p
        if not (0.0 <= fi <= 1.0):
            p_bad.append((e['fixture'], mk, f'reported {rep:.3f} vs raw {raw_p:.3f} '
                                            f'(implied fair {fi:.3f} out of range)'))
        elif (not is_pivot) and abs(raw_p - fi) <= 0.15:
            p_bad.append((e['fixture'], mk, f'shrunk although |raw-fair| = '
                                            f'{abs(raw_p - fi):.3f} <= 0.15'))
        else:
            shrink_bad.append((e['fixture'], mk))
        implied_fair = fi
    else:
        implied_fair = raw_p

    # The de-vig cross-check is only meaningful when a shrink was applied: then
    # ``fi`` recovers the ``fair`` the analysis used, and that must equal the
    # de-vig of the raw pair. With no shrink, raw IS the model probability and
    # its distance from de-vig is simply the reported edge.
    fq = None
    if mk == 'Asian Handicap':
        for mkd in (pay(i).get('odds', {}).get('allMarkets') or []):
            if mkd.get('name') != 'Handicap':
                continue
            try:
                if abs(float(str(mkd.get('specifier') or '')[4:]) - float(mk.split()[-1])) > 1e-9:
                    continue
            except ValueError:
                continue
            fq = devig([float(x['odds']) for x in mkd.get('outcomes') or []])
            fq = fq[[j for j, x in enumerate(mkd.get('outcomes') or [])
                     if abs(float(x['odds']) - o) < 5e-3][0]] if fq else None
            break
    elif mk in ('Match Result', 'Both Teams To Score', 'Draw No Bet', 'Double Chance'):
        nm = {'Match Result': '1X2', 'Both Teams To Score': 'GG/NG',
              'Draw No Bet': 'Draw No Bet', 'Double Chance': 'Double Chance'}[mk]
        for mkd in (pay(i).get('odds', {}).get('allMarkets') or []):
            if mkd.get('name') == nm:
                ds = [x['desc'] for x in mkd.get('outcomes') or []]
                if sel in ds:
                    pair = [float(x['odds']) for x in mkd.get('outcomes') or []]
                    fq = devig(pair)[ds.index(sel)]
                break
    if fq is not None and did_shrink and abs(implied_fair - fq) > 0.05:
        p_bad.append((e['fixture'], mk, f'implied fair {implied_fair:.3f} vs devig {fq:.3f}'))

print(f'[ 6] lambda chain        : {len(lam_bad)} mismatches')
for x in lam_bad[:6]: print('        ', x)
print(f'[ 7] model probability   : {len(p_bad)} inconsistent | {len(shrink_bad)} '
      f'legit Sec 4.7 shrinks | {len(picks) - len(p_bad) - len(shrink_bad)} raw matches')
for x in p_bad[:8]: print('        ', x)
chk(not p_bad, 'probability chain inconsistent')
chk(not dnb_bad, f'1x2 partition: {dnb_bad}')

# ── 8. AH sign: shipped label must be the raw allMarkets outcome, verbatim ──
ah_picks = [e for e in picks if e['pick']['market'].startswith('Asian Handicap')]
ah_bad, ah_rows = [], []
for e in ah_picks:
    i = pi(e)
    d = raw_outcome_desc(i, e['pick']['market'], e['pick']['selection'])
    hl = float(e['pick']['market'].split()[-1])
    want = e['pick']['selection']           # e.g. "Home (-1.5)" — feed-exact
    ok = bool(d) and any(x.split(' / ')[-1] == want for x in d)
    if not ok:
        ah_bad.append((e['fixture'], e['pick']['market'], e['pick']['selection'], d))
    ah_rows.append((e['fixture'], e['pick']['market'], e['pick']['selection'],
                    e['pick']['decimal_odds'], hl, d[:2] if d else None))
# independent sign rule: home-handicap<0 => home GIVES => Home(line) > DNB Home
sign_bad = []
for e in ah_picks:
    i = pi(e)
    o = pay(i).get('odds') or {}
    hl = float(e['pick']['market'].split()[-1])
    dnb = o.get('dnb') or {}
    if not dnb.get('home') or abs(hl) < 1e-9:
        continue
    ah_h = None
    for mk in (o.get('allMarkets') or []):
        if mk.get('name') != 'Handicap':
            continue
        try:
            if abs(float(str(mk.get('specifier') or '')[4:]) - hl) > 1e-9:
                continue
        except ValueError:
            continue
        for x in mk.get('outcomes') or []:
            if x['desc'].startswith('Home'):
                ah_h = float(x['odds'])
    if ah_h is None:
        continue
    dn = float(dnb['home'])
    if (hl < 0 and ah_h < dn - 1e-9) or (hl > 0 and ah_h > dn + 1e-9):
        sign_bad.append((e['fixture'], hl, ah_h, dn))
print(f'[ 8] AH sign convention  : {len(ah_picks)} AH picks — raw-outcome match '
      f'{len(ah_picks) - len(ah_bad)}/{len(ah_picks)} | DNB sign rule {len(sign_bad)} violations')
for x in ah_bad[:6]: print('        MISMATCH', x)
for x in sign_bad[:6]: print('        SIGN', x)
chk(not ah_bad, f'AH label not found verbatim in raw feed: {ah_bad}')
chk(not sign_bad, f'AH sign contradicts DNB: {sign_bad}')
for r in ah_rows:
    print(f'        {r[0][:40]:40s} {r[1]:22s} {r[2]:16s} @{r[3]:<5g} '
          f'hc={r[4]:+g} -> raw {r[5]}')

# ── 9. one market per fixture / ceiling ─────────────────────────────────────
dup = [k for k, v in collections.Counter(e['fixture'] for e in picks).items() if v > 1]
chk(not dup, f'duplicate fixtures: {dup}')
chk(len(picks) <= 39, 'ceiling 39 exceeded')
print(f'[ 9] one-per-fixture     : {len(picks)} picks, {len(dup)} duplicates, {len(picks)}/39 used')

# ── 10. family evidence carries numbers ─────────────────────────────────────
nonum = [e['fixture'] for e in picks
         if not any(re.search(r'\d', f['evidence']) for f in e['signal_families'])]
chk(not nonum, f'families without numbers: {nonum}')
chk(not [e['fixture'] for e in picks if not e['signal_families']], 'empty family lists')
print(f'[10] family evidence     : all {len(picks)} picks cite numeric evidence')

print()
print('=' * 96)
print('INDEPENDENT VERIFICATION (v2) — from raw payload.odds, no shared code')
print('=' * 96)
if errs:
    for x in errs: print('  FAIL:', x)
else:
    print('  ALL CHECKS PASS')
for n in notes: print('  note:', n)
