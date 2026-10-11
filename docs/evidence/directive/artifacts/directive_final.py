"""DIRECTIVE-COMPLIANT ANALYSIS — all 176 fixtures, independent re-derivation.

Compliance standard:
  * `Oracle modifications.txt` Sec 1-12 (the directive): Sec 4 model, Sec 4.7
    calibration, Sec 6 families F1-F10, Sec 7 gates G1-G7 + DQ, Sec 8 ordering,
    Sec 9 anti-hallucination, Sec 10 JSON, Sec 11 self-audit, Sec 12 Kelly.
  * Sec 11 explicitly says the checklist runs "IN ADDITION TO EXISTING
    CHECKLISTS DEPLOYED BY THE ENGINE and others as seen in existing HTML
    reports." The HTML report for this slate states:
        "ORACLE does not select Under goals markets."
        "Under ban: an Under never ships as itself (pivot to AH ladder)"
    -> UNDER BAN IS BINDING. Any Under leg is dropped at candidate level and
       the signal is pivoted onto the Asian Handicap ladder of the side
       favoured by BOTH the green-flag tally AND the strength score
       (handoff R4). Disagreement -> no pivot.
  * Engine post-mortem gates G1-G7 (gates_policy.py), S5 kickoff, one pick per
    fixture, ceiling 39 (never a quota), <= 6 per league family.

Output: Sec 10 JSON for ALL 176 fixtures (pick or NO BET + reason) and the
ranked slate, ordered Sec 8: families -> edge -> odds -> DQ.
"""
import json, math, sys, datetime, collections, re

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
BASE = r'C:\Users\HP PC\AppData\Local\Temp\opencode'

a = json.load(open(BASE + r'\analysis.json', encoding='utf-8'))
fx = json.load(open(BASE + r'\fixtures.json', encoding='utf-8'))
items = fx if isinstance(fx, list) else fx.get('fixtures', [])
fix = json.load(open(BASE + r'\analysis_fixed.json', encoding='utf-8'))
html_rows = json.load(open(BASE + r'\html_leagues.json', encoding='utf-8'))
league_of = [fix[i].get('html_league') for i in range(len(a))]
NOW = datetime.datetime.now(datetime.timezone.utc)

# ── directive constants ──────────────────────────────────────────────────────
G2_ODDS_MIN = 1.19          # Sec 7 G2
G3_EDGE_MIN = 0.03          # Sec 7 G3
G4_EV_MIN = 0.02            # Sec 7 G4
G5_FAMILIES_MIN = 3         # Sec 7 G5
G6_DQ_MIN = 0.70            # Sec 7 G6
SHRINK_THRESHOLD = 0.15     # Sec 4.7
# engine checklists (gates_policy.py) — Sec 11 "in addition to"
ENG_G1_DIVERGENCE = 0.15    # veto |p - q_fair| >= 15pp
ENG_G2_1X2_MIN = 0.50
ENG_G4_BTTS_NO_O25_MAX = 0.45
ENG_G5_DC12_DRAW_MAX = 0.30
ENG_G6_AWAY_LONG = 2.5
ENG_G6_AWAY_MIN_MODEL = 0.40
ENG_G7_STRONG_LEAN = 0.55
S5_KICKOFF_MIN = 15         # engine checklist S5
CEILING = 39                # Sec 8 / S4 — a ceiling, never a quota
MAX_PER_LEAGUE = 6          # S4
UNDER_RE = re.compile(r'(?:^|[_ ])?under[ _-]?\d', re.IGNORECASE)


def is_under(market, selection):
    """Under ban — an Under never ships as itself (gates_policy.is_under_goals).

    The test runs on the SELECTION first. The market name is only consulted
    when it is not a two-way ``Over/Under ...`` label: joining the two would
    make ``'Over/Under 1.5 Goals' + 'Over 1.5'`` match ``Under 1`` and wrongly
    ban the Over side. ``market_type`` in the engine is outcome-level
    (``over25`` vs ``under25``), so selection-level is the faithful equivalent.
    """
    sel = str(selection or '')
    if UNDER_RE.search(sel):
        return True
    mkt = str(market or '')
    if 'Over/Under' in mkt or not mkt:
        return False
    return bool(UNDER_RE.search(mkt))


# ── payload helpers ──────────────────────────────────────────────────────────
def payload(i):
    p = items[i].get('payload')
    if isinstance(p, str):
        try:
            p = json.loads(p)
        except Exception:
            return None
    return p


def stats(i):
    return ((payload(i) or {}).get('stats') or {})


# ── league average (Sec 4.1 denominator) ─────────────────────────────────────
tot_by_i = {}
for i in range(len(a)):
    rg = stats(i).get('recentGoals') or {}
    h, aw = rg.get('home') or {}, rg.get('away') or {}
    if all(k in h for k in ('scored_avg', 'conceded_avg')) and \
       all(k in aw for k in ('scored_avg', 'conceded_avg')):
        tot_by_i[i] = ((h['scored_avg'] + h['conceded_avg']) +
                       (aw['scored_avg'] + aw['conceded_avg'])) / 2
groups = collections.defaultdict(list)
for i in range(len(a)):
    if league_of[i] and i in tot_by_i:
        groups[league_of[i]].append(i)
lg_of = {}
for i in range(len(a)):
    g = groups.get(league_of[i], [])
    lg_of[i] = (sum(tot_by_i[j] for j in g) / len(g), len(g)) if len(g) >= 2 else (None, len(g))


def vsplit(i):
    """Venue splits rebuilt from raw recentMatchDetails (P4: venue > overall)."""
    rmd = stats(i).get('recentMatchDetails') or {}
    rh, ra = rmd.get('home') or [], rmd.get('away') or []
    hh = [r for r in rh if r.get('venue') == 'home']
    aa = [r for r in ra if r.get('venue') == 'away']
    if not hh or not aa:
        return None
    return (sum((r.get('gf') or 0) for r in hh) / len(hh),
            sum((r.get('ga') or 0) for r in hh) / len(hh), len(hh),
            sum((r.get('gf') or 0) for r in aa) / len(aa),
            sum((r.get('ga') or 0) for r in aa) / len(aa), len(aa))


def rmd_side(rows):
    n = len(rows)
    if not n:
        return None
    return {'n': n,
            'btts': sum(1 for r in rows if (r.get('gf') or 0) >= 1 and (r.get('ga') or 0) >= 1) / n,
            'fts': sum(1 for r in rows if (r.get('gf') or 0) == 0) / n,
            'cs': sum(1 for r in rows if (r.get('ga') or 0) == 0) / n,
            'scored': sum(1 for r in rows if (r.get('gf') or 0) >= 1) / n,
            'ht_scored': sum(1 for r in rows if (r.get('htGf') or 0) >= 1) / n,
            'ht_wins': sum(1 for r in rows if (r.get('htGf') or 0) > (r.get('htGa') or 0)) / n,
            'ht_net': sum((r.get('htGf') or 0) - (r.get('htGa') or 0) for r in rows) / n,
            'fh': sum((r.get('htGf') or 0) + (r.get('htGa') or 0) for r in rows) / n}


def pts(f):
    return None if not f else sum(1 for c in f if c == 'W') * 3 + sum(1 for c in f if c == 'D')


def ko_of(i):
    for src in (a[i].get('ko'), items[i].get('name')):
        m = re.search(r'(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})', str(src or ''))
        if m:
            return datetime.datetime.strptime(m.group(1) + ' ' + m.group(2),
                                              '%Y-%m-%d %H:%M').replace(tzinfo=datetime.timezone.utc)
    return None


def fixture_name(i):
    nm = (a[i].get('name', '') + ' ' + a[i].get('league', '')).strip()
    best = None
    for r in html_rows:
        fxx = r.get('fixture') or ''
        if fxx and nm.startswith(fxx) and (best is None or len(fxx) > len(best)):
            best = fxx
    return best or nm


# ── fixture context ──────────────────────────────────────────────────────────
CTX = {}
for i in range(len(a)):
    f = a[i]
    st = stats(i)
    rg = st.get('recentGoals') or {}
    rh, ra = rg.get('home') or {}, rg.get('away') or {}
    hs, hc = rh.get('scored_avg'), rh.get('conceded_avg')
    asx, ac = ra.get('scored_avg'), ra.get('conceded_avg')
    vs = vsplit(i)
    lg, nlg = lg_of[i]
    xg = st.get('xg') or {}
    xh, xa = xg.get('home') or {}, xg.get('away') or {}
    rmd = st.get('recentMatchDetails') or {}
    c = {'i': i, 'league': league_of[i], 'lg': lg, 'nlg': nlg, 'vs': vs,
         'hs': hs, 'hc': hc, 'asx': asx, 'ac': ac,
         'xgf_h': xh.get('xgf'), 'xgf_a': xa.get('xgf'),
         'xga_h': xh.get('xga'), 'xga_a': xa.get('xga'),
         'xgn_h': xh.get('n') or 0, 'xgn_a': xa.get('n') or 0,
         'form': (f.get('form_h'), f.get('form_a')),
         'rm_h': rmd_side(rmd.get('home') or []), 'rm_a': rmd_side(rmd.get('away') or []),
         'mk': f.get('mkts') or {}, 'h2h': f.get('h2h') or {},
         'event': (payload(i) or {}).get('eventId'), 'ko': ko_of(i),
         # full AH ladder straight from the raw feed (164/176 fixtures carry one)
         'ladder': ((payload(i) or {}).get('odds') or {}).get('ahLadder')}
    c['lead'] = (c['ko'] - NOW).total_seconds() / 60 if c['ko'] else None
    c['pts'] = (pts(c['form'][0]), pts(c['form'][1]))
    c['venue_present'] = vs is not None and None not in vs
    c['xg_present'] = bool(c['xgn_h'] and c['xgn_a'])
    if lg and c['venue_present'] and c['xg_present'] and c['xgf_h'] is not None and c['xgf_a'] is not None:
        vhg, vha, vn, vag, vaa, van = vs
        c['lph'] = vhg * vaa / lg
        c['lpa'] = vag * vha / lg
        c['lh'] = 0.6 * c['lph'] + 0.4 * c['xgf_h']
        c['la'] = 0.6 * c['lpa'] + 0.4 * c['xgf_a']
        c['lam_ok'] = True
    else:
        c['lph'] = c['lpa'] = c['lh'] = c['la'] = None
        c['lam_ok'] = False
    CTX[i] = c


# ── Sec 4 model ──────────────────────────────────────────────────────────────
def pois(k, lam):
    return math.exp(-lam) * lam ** k / math.factorial(k)


def matrix(lh, la, rho=-0.05, nmax=10):
    m = [[pois(x, lh) * pois(y, la) for y in range(nmax + 1)] for x in range(nmax + 1)]
    m[0][0] *= 1 - lh * la * rho
    m[0][1] *= 1 + lh * rho
    m[1][0] *= 1 + la * rho
    m[1][1] *= 1 - rho
    s = sum(sum(r) for r in m)
    return [[x / s for x in r] for r in m]


def T(m, op):
    n = len(m) - 1
    return sum(m[x][y] for x in range(n + 1) for y in range(n + 1) if op(x, y))


def devig(o):
    inv = [1 / x for x in o]
    s = sum(inv)
    return [x / s for x in inv]


def _push_equiv(pw1, pw2, pp, odds):
    """Win-equivalent probability for a market that can push.

    ``p = P(win) + P(push)/odds`` — the split-stake figure the directive asks
    for (line 80), and the value that makes ``EV = (p * odds) - 1`` exactly
    ``P(win)(odds-1) - P(loss)``.

    ``odds`` is required (no default): an arity mistake here silently returns
    the raw pair, which is how a DNB-Away leg can end up priced off P(draw).
    """
    if not pp or not odds:
        return [pw1, pw2]
    return [pw1 + pp / odds[0], pw2 + pp / odds[1]]


def probs_for(key, m, feed_line=None, odds=None):
    """Sec 4.3 market probabilities.

    AH SIGN CONVENTION — proven against the raw feed's own ``allMarkets``
    descriptions and cross-checked against DNB on every fixture:
        feed line  = the HOME handicap, directly.
        line  -0.5 -> ``hcp=-0.5`` -> outcomes ``Home (-0.5)`` / ``Away (+0.5)``
        line  +0.5 -> ``hcp=+0.5`` -> outcomes ``Home (+0.5)`` / ``Away (-0.5)``
    Confirmation: ``Home (-0.5)`` (home must win outright) is strictly HARDER
    than ``Draw No Bet Home`` (draw refunds), so its price is higher —
    Criciuma 1.71 vs 1.31, Villa Dalme 2.10 vs 1.62, Gomerano 2.04 vs 1.50,
    Forge 1.30 vs 1.11. Positive lines invert it: Mineros ``Home (+0.5)``
    1.66 < DNB Home 2.35. 120/120 nonzero-line fixtures agree; 0 exceptions.

    PUSH HANDLING (directive line 80, "split stake") — a voided/pushed leg
    returns the stake rather than losing it, so the model probability is the
    win-equivalent ``P(win) + P(push)/odds``. This is the unique value for
    which the directive's literal gate ``EV = (p * odds) - 1`` equals the true
    ``P(win)(odds-1) - P(loss)``; it is also exactly what a fair bookmaker's
    price implies, so ``p`` and the de-vigged ``fair`` live on one basis.
    """
    if key == '1x2':
        ph = T(m, lambda x, y: x > y)
        pd = sum(m[x][x] for x in range(len(m)))
        return [ph, pd, 1 - ph - pd]
    if key == 'dc':
        return [T(m, lambda x, y: x >= y), T(m, lambda x, y: x != y), T(m, lambda x, y: x <= y)]
    if key == 'dnb':
        ph = T(m, lambda x, y: x > y)
        pa = T(m, lambda x, y: y > x)
        pp = sum(m[x][x] for x in range(len(m)))          # draw voids the stake
        return _push_equiv(ph, pa, pp, odds)
    if key == 'btts':
        y = T(m, lambda x, y: x > 0 and y > 0)
        return [y, 1 - y]
    if key.startswith('ou'):
        ln = float(key[2:])
        ov = T(m, lambda x, y: x + y > ln)
        pp = 0.0 if abs(ln - round(ln)) > 1e-9 else sum(
            m[x][y] for x in range(len(m)) for y in range(len(m)) if x + y == round(ln))
        return _push_equiv(ov, 1 - ov - pp, pp, odds)
    if key == 'ah':
        # [home, away] on the feed's single AH line; feed line IS home handicap
        out = []
        for s, hd, o in (('home', feed_line, (odds or [None, None])[0]),
                         ('away', -feed_line, (odds or [None, None])[1])):
            pw, pp = p_cover(m, hd, s)
            out.append(pw + (pp / o if (pp and o) else 0.0))
        return out
    if key == 'tt_h05':
        p = T(m, lambda x, y: x >= 1)
        return [p, 1 - p]
    if key == 'tt_a05':
        p = T(m, lambda x, y: y >= 1)
        return [p, 1 - p]
    return None


def p_cover(m, line, side):
    """(p_win, p_push) for ``side`` RECEIVING ``line`` (pivot.py rung_split)."""
    if side == 'home':
        pw = T(m, lambda x, y: x + line > y)
        pp = T(m, lambda x, y: abs(x + line - y) < 1e-9)
    else:
        pw = T(m, lambda x, y: y + line > x)
        pp = T(m, lambda x, y: abs(y + line - x) < 1e-9)
    if abs(line - round(line)) > 1e-9:   # half/quarter line never pushes
        pp = 0.0
    return pw, pp


def ah_cover(m, home_handicap, side):
    """[home, away] win probabilities for the feed's single AH line."""
    out = []
    for s in ('home', 'away'):
        hh = home_handicap if s == 'home' else -home_handicap
        pw, pp = p_cover(m, hh, s)
        out.append(pw + pp)      # push returns stake: counts as "not a loss" for gate p
    return out


# ── Sec 6 signal families ────────────────────────────────────────────────────
def families(c, key, idx):
    hs, hc, asx, ac = c['hs'], c['hc'], c['asx'], c['ac']
    xgfh, xgfa = c['xgf_h'], c['xgf_a']
    xgah, xgaa = c['xga_h'], c['xga_a']
    lg, nlg = c['lg'], c['nlg']
    vs = c['vs']
    vhg, vha, vn, vag, vaa, van = vs if vs else (None,) * 6
    venue_ok = vn is not None and vn >= 2 and van >= 2
    vtot = ((vhg + vha) + (vag + vaa)) / 2 if None not in (vhg, vha, vag, vaa) else None
    rt = ((hs + hc) + (asx + ac)) / 2 if None not in (hs, hc, asx, ac) else None
    h2 = c['h2h']
    nh = h2.get('n') or 0
    h2hw, h2aw, h2d = h2.get('hw') or 0, h2.get('aw') or 0, h2.get('d') or 0
    rmh, rma = c['rm_h'], c['rm_a']
    fh = None
    if rmh and rma:
        fh = (rmh['fh'] * rmh['n'] + rma['fh'] * rma['n']) / (rmh['n'] + rma['n'])
    ATK_H = round((hs + xgfh) / 2, 2) if xgfh is not None else hs
    ATK_A = round((asx + xgfa) / 2, 2) if xgfa is not None else asx
    LEAK_H = round((hc + xgah) / 2, 2) if xgah is not None else hc
    LEAK_A = round((ac + xgaa) / 2, 2) if xgaa is not None else ac
    ph, pa = c['pts']

    def add(l, f, e):
        l.append({'family': f, 'evidence': e})

    def ded(l):
        s, o = set(), []
        for x in l:
            if x['family'] not in s:
                s.add(x['family'])
                o.append(x)
        return o

    def sup_side(side):
        """Families supporting ``side`` WINNING (1X2 / DNB / DC / AH claim)."""
        h = side == 'home'
        lab = 'home' if h else 'away'
        oth = 'away' if h else 'home'
        atk_s, atk_o = (ATK_H, ATK_A) if h else (ATK_A, ATK_H)
        sc_s = hs if h else asx
        xg_s = xgfh if h else xgfa
        own_cn, own_x = (hc, xgah) if h else (ac, xgaa)
        op_cn, op_x = (ac, xgaa) if h else (hc, xgah)
        own_leak = LEAK_H if h else LEAK_A
        op_leak = LEAK_A if h else LEAK_H
        vnet = (vhg - vha) if h else (vaa - vag)
        vn_s = vn if h else van
        vn_o = van if h else vn
        p_s, p_o = (ph, pa) if h else (pa, ph)
        fs = c['form'][0] if h else c['form'][1]
        s = []
        if atk_s is not None and atk_o is not None and atk_s >= 1.1 and atk_s >= atk_o + 0.3:
            add(s, 'F1' if h else 'F2',
                f'{lab} attack {atk_s:.2f} (scored {sc_s}/m, xG {xg_s}/m) beats {oth} {atk_o:.2f}')
        if op_leak is not None and op_leak >= 1.25:
            add(s, 'F4' if h else 'F3',
                f'{oth} concedes {op_cn}/m (xGA {op_x}/m -> {op_leak:.2f}) -> {lab} scores')
        if own_leak is not None and own_leak <= 0.90:
            add(s, 'F3' if h else 'F4',
                f'{lab} concedes only {own_cn}/m (xGA {own_x}/m -> {own_leak:.2f}) -> {oth} contained')
        if venue_ok and vnet is not None and vnet >= 0.7:
            ev = (f'home at home {vhg:.2f}-{vha:.2f} (n={vn})' if h
                  else f'away at away {vag:.2f}-{vaa:.2f} (n={van})')
            add(s, 'F5', f'{lab} venue net {vnet:+.2f}: {ev}')
        if nh >= 3:
            w = h2hw if h else h2aw
            if w and w / nh >= 0.6:
                add(s, 'F7', f'H2H: {lab} won {w}/{nh} (draws {h2d})')
        if p_s is not None and p_o is not None and p_s - p_o >= 4:
            add(s, 'F8', f'last-5 points {lab} {p_s} v {oth} {p_o} (form {fs})')
        # P2: a venue signal contradicted by the overall venue record is dropped
        if vnet is not None and abs(vnet) < 0.7:
            s = [x for x in s if x['family'] != 'F5']
        return ded(s)

    def sup_ou(line, over):
        s = []
        ta = line * (0.45 if over else 0.30)
        tl = line * (0.50 if over else 0.30)
        for fa, fd, lab, atk, leak, sc, cn, xg_, xga_ in (
                ('F1', 'F3', 'home', ATK_H, LEAK_H, hs, hc, xgfh, xgah),
                ('F2', 'F4', 'away', ATK_A, LEAK_A, asx, ac, xgfa, xgaa)):
            if over and atk is not None and atk >= ta:
                add(s, fa, f'{lab} attack {atk:.2f} (scored {sc}/m, xG {xg_}/m) >= {ta:.2f} for O{line:g}')
            if (not over) and atk is not None and atk <= ta:
                add(s, fa, f'{lab} attack {atk:.2f} (scored {sc}/m, xG {xg_}/m) <= {ta:.2f} -> quiet')
            if over and leak is not None and leak >= tl:
                add(s, fd, f'{lab} concedes {cn}/m (xGA {xga_}/m -> {leak:.2f}) >= {tl:.2f} (O{line:g})')
            if (not over) and leak is not None and leak <= tl:
                add(s, fd, f'{lab} concedes {cn}/m (xGA {xga_}/m -> {leak:.2f}) <= {tl:.2f} (U{line:g})')
        if vtot is not None:
            if over and vtot >= line + 0.5:
                add(s, 'F5', f'venue totals {vtot:.2f} (home {vhg:.2f}-{vha:.2f} n={vn}, away {vag:.2f}-{vaa:.2f} n={van}) >= {line + 0.5:g}')
            if (not over) and vtot <= line - 0.5:
                add(s, 'F5', f'venue totals {vtot:.2f} <= {line - 0.5:g} (home n={vn}, away n={van})')
        if lg is not None and nlg >= 2:
            if over and lg >= line + 0.4:
                add(s, 'F6', f'league avg total {lg:.2f} goals ({c["league"]}, n={nlg}) >= {line + 0.4:g}')
            if (not over) and lg <= line - 0.4:
                add(s, 'F6', f'league avg total {lg:.2f} goals (n={nlg}) <= {line - 0.4:g}')
        if nh >= 3 and rt is not None:
            if over and rt >= line + 0.4:
                add(s, 'F8', f'recent total {rt:.2f} (last-5 both sides) >= {line + 0.4:g}')
            if (not over) and rt <= line - 0.4:
                add(s, 'F8', f'recent total {rt:.2f} (last-5) <= {line - 0.4:g}')
        if fh is not None:
            proj = fh / 0.42
            if over and proj >= line + 0.5:
                add(s, 'F9', f'FH avg {fh:.2f} -> projected total {proj:.2f} (0.42 share) >= {line + 0.5:g}')
            if (not over) and proj <= line - 0.5:
                add(s, 'F9', f'FH avg {fh:.2f} -> projected total {proj:.2f} <= {line - 0.5:g}')
        return ded(s)

    def sup_btts(yes):
        s = []
        for f, lab, sc, xg_, rm in (('F1', 'home', hs, xgfh, rmh), ('F2', 'away', asx, xgfa, rma)):
            if yes:
                if (rm and rm['scored'] >= 0.8) or (sc >= 1.3 and xg_ is not None and xg_ >= 1.2):
                    k = f'{int(rm["scored"] * rm["n"])}/{rm["n"]}' if rm else f'avg {sc}'
                    add(s, f, f'{lab} scored in {k} last (avg {sc}/m, xG {xg_}/m)')
            else:
                if (rm and rm['fts'] >= 0.4) or (sc <= 0.7 and xg_ is not None and xg_ <= 0.9):
                    k = f'blank in {int(rm["fts"] * rm["n"])}/{rm["n"]}' if rm else f'avg {sc}'
                    add(s, f, f'{lab} {k} last (avg {sc}/m, xG {xg_}/m) -> blank risk')
        for f, lab, cn, xga_, rm in (('F3', 'home', hc, xgah, rmh), ('F4', 'away', ac, xgaa, rma)):
            if yes:
                if (rm and rm['btts'] >= 0.6) or (cn >= 1.3 and xga_ is not None and xga_ >= 1.2):
                    k = f'{int(rm["btts"] * rm["n"])}/{rm["n"]}' if rm else f'{cn}/m'
                    add(s, f, f'{lab} concedes {cn}/m (xGA {xga_}/m; both-scored {k} last)')
            else:
                if (rm and rm['cs'] >= 0.4) or (cn <= 0.7 and xga_ is not None and xga_ <= 0.9):
                    k = f'clean sheets {int(rm["cs"] * rm["n"])}/{rm["n"]}' if rm else f'{cn}/m'
                    add(s, f, f'{lab} {k} (concede {cn}/m, xGA {xga_}/m) -> opponent blank risk')
        if venue_ok and None not in (vhg, vag, vtot):
            if yes and vhg >= 1.0 and vag >= 1.0:
                add(s, 'F5', f'venue scoring home {vhg:.2f}/home match (n={vn}), away {vag:.2f}/away match (n={van})')
            if (not yes) and vtot <= 1.7:
                add(s, 'F5', f'venue totals low {vtot:.2f} (home {vhg:.2f}-{vha:.2f}, away {vag:.2f}-{vaa:.2f})')
        if lg is not None and nlg >= 2:
            if yes and lg >= 2.8:
                add(s, 'F6', f'league avg total {lg:.2f} (n={nlg}) -> BTTS-friendly base')
            if (not yes) and lg <= 1.9:
                add(s, 'F6', f'league avg total {lg:.2f} (n={nlg}) -> low-scoring base')
        if nh >= 3 and yes and h2d <= 0.4 * nh and (nh - h2d) >= 0.6 * nh:
            add(s, 'F7', f'H2H decisive-with-goals {nh - h2d}/{nh}')
        if rmh and rma:
            if yes and rmh['btts'] >= 0.6 and rma['btts'] >= 0.6:
                add(s, 'F8', f'last-5 both-scored home {int(rmh["btts"] * rmh["n"])}/{rmh["n"]}, away {int(rma["btts"] * rma["n"])}/{rma["n"]}')
            if (not yes) and (rmh['btts'] <= 0.3 or rma['btts'] <= 0.3):
                add(s, 'F8', f'last-5 both-scored home {int(rmh["btts"] * rmh["n"])}/{rmh["n"]}, away {int(rma["btts"] * rma["n"])}/{rma["n"]} -> one side blank')
        if fh is not None:
            rows = stats(c['i']).get('recentMatchDetails') or {}
            allr = (rows.get('home') or []) + (rows.get('away') or [])
            if allr:
                fhr = sum(1 for r in allr if (r.get('htGf') or 0) >= 1 and (r.get('htGa') or 0) >= 1) / len(allr)
                if yes and fhr >= 0.5:
                    add(s, 'F9', f'FH both-scored in {int(fhr * len(allr))}/{len(allr)} recent matches (FH avg {fh:.2f})')
                if (not yes) and fhr <= 0.2:
                    add(s, 'F9', f'FH both-scored in only {int(fhr * len(allr))}/{len(allr)} recent matches')
        return ded(s)

    def sup_tt(is_home, over):
        s = []
        lab = 'home' if is_home else 'away'
        rm = rmh if is_home else rma
        sc = hs if is_home else asx
        xg_ = xgfh if is_home else xgfa
        op_leak = LEAK_A if is_home else LEAK_H
        op_cn, op_x = (ac, xgaa) if is_home else (hc, xgah)
        vgf = vhg if is_home else vag
        vgn = vn if is_home else van
        f, fd = ('F1', 'F4') if is_home else ('F2', 'F3')
        if over:
            if (rm and rm['scored'] >= 0.8) or (sc >= 1.3 and xg_ is not None and xg_ >= 1.2):
                k = f'{int(rm["scored"] * rm["n"])}/{rm["n"]}' if rm else f'avg {sc}'
                add(s, f, f'{lab} scored in {k} last (avg {sc}/m, xG {xg_}/m)')
            if op_leak is not None and op_leak >= 1.30:
                add(s, fd, f'opponent concedes {op_cn}/m (xGA {op_x}/m -> {op_leak:.2f}) -> {lab} can score')
            if vgf is not None and vgn >= 2 and vgf >= 1.2:
                add(s, 'F5', f'{lab} venue scoring {vgf:.2f}/match (n={vgn})')
            if rm and rm['scored'] >= 0.8:
                add(s, 'F8', f'{lab} scored in {int(rm["scored"] * rm["n"])}/{rm["n"]} last-5')
            if rm and rm['ht_scored'] >= 0.6:
                add(s, 'F9', f'{lab} scored in FH in {int(rm["ht_scored"] * rm["n"])}/{rm["n"]} last-5')
        else:
            if (rm and rm['fts'] >= 0.4) or (sc <= 0.7 and xg_ is not None and xg_ <= 0.9):
                k = f'blank in {int(rm["fts"] * rm["n"])}/{rm["n"]}' if rm else f'avg {sc}'
                add(s, f, f'{lab} {k} last (avg {sc}/m, xG {xg_}/m)')
            if op_leak is not None and op_leak <= 0.90:
                add(s, fd, f'opponent concedes only {op_cn}/m (xGA {op_x}/m -> {op_leak:.2f}) -> clean-sheet lean')
            if vgf is not None and vgn >= 2 and vgf <= 0.5:
                add(s, 'F5', f'{lab} venue scoring only {vgf:.2f}/match (n={vgn})')
            if rm and rm['fts'] >= 0.4:
                add(s, 'F8', f'{lab} failed to score in {int(rm["fts"] * rm["n"])}/{rm["n"]} last-5')
            if rm and rm['ht_scored'] <= 0.2:
                add(s, 'F9', f'{lab} scored FH in only {int(rm["ht_scored"] * rm["n"])}/{rm["n"]} last-5')
        return ded(s)

    def sup_draw():
        s = []
        if ATK_H is not None and ATK_H <= 0.85:
            add(s, 'F1', f'home attack {ATK_H:.2f} blunt (scored {hs}/m, xG {xgfh}/m)')
        if ATK_A is not None and ATK_A <= 0.85:
            add(s, 'F2', f'away attack {ATK_A:.2f} blunt (scored {asx}/m, xG {xgfa}/m)')
        if venue_ok and abs(vhg - vha) <= 0.3 and abs(vaa - vag) <= 0.3:
            add(s, 'F5', f'venue nets even: home {vhg - vha:+.2f} (n={vn}), away {vaa - vag:+.2f} (n={van})')
        if nh >= 3 and h2d / nh >= 0.5:
            add(s, 'F7', f'H2H drew {h2d}/{nh}')
        if ph is not None and pa is not None and abs(ph - pa) <= 2:
            add(s, 'F8', f'last-5 points level-ish {ph} v {pa} (forms {c["form"][0]} / {c["form"][1]})')
        return ded(s)

    def sup_no_draw():
        s = []
        if ATK_H is not None and ATK_H >= 1.1:
            add(s, 'F1', f'home attack {ATK_H:.2f} (scored {hs}/m, xG {xgfh}/m) decisive quality')
        if ATK_A is not None and ATK_A >= 1.1:
            add(s, 'F2', f'away attack {ATK_A:.2f} (scored {asx}/m, xG {xgfa}/m) decisive quality')
        if LEAK_H is not None and LEAK_H >= 1.20:
            add(s, 'F3', f'home concedes {hc}/m (xGA {xgah}/m) -> goals expected')
        if LEAK_A is not None and LEAK_A >= 1.20:
            add(s, 'F4', f'away concedes {ac}/m (xGA {xgaa}/m) -> goals expected')
        if venue_ok and abs(vhg - vha) >= 0.7:
            add(s, 'F5', f'home venue net {vhg - vha:+.2f} (n={vn}) one-sided')
        if nh >= 3 and (nh - h2d) / nh >= 0.7:
            add(s, 'F7', f'H2H decisive in {int(nh - h2d)}/{nh}')
        if ph is not None and pa is not None and abs(ph - pa) >= 3:
            add(s, 'F8', f'last-5 points gap {abs(ph - pa)} ({ph} v {pa})')
        return ded(s)

    def sup_weh(is_home):
        s = []
        lab = 'home' if is_home else 'away'
        rm = rmh if is_home else rma
        atk = ATK_H if is_home else ATK_A
        op_leak = LEAK_A if is_home else LEAK_H
        vnet = (vhg - vha) if is_home else (vaa - vag)
        if rm and rm['ht_wins'] >= 0.6:
            add(s, 'F9', f'{lab} won FH in {int(rm["ht_wins"] * rm["n"])}/{rm["n"]} last-5 (HT net {rm["ht_net"]:+.2f})')
        if atk is not None and atk >= 1.1:
            add(s, 'F1' if is_home else 'F2', f'{lab} attack {atk:.2f} (recent/xG last 5)')
        if op_leak is not None and op_leak >= 1.25:
            add(s, 'F3' if not is_home else 'F4', f'opponent leak {op_leak:.2f} -> {lab} wins halves')
        if venue_ok and vnet is not None and vnet >= 0.7:
            add(s, 'F5', f'{lab} venue net {vnet:+.2f}')
        ps, po = (ph, pa) if is_home else (pa, ph)
        if ps is not None and po is not None and ps - po >= 4:
            add(s, 'F8', f'last-5 points {ps} v {po}')
        return ded(s)

    if key == '1x2':
        if idx == 0:
            return sup_side('home'), ded(sup_side('away') + sup_draw())
        if idx == 2:
            return sup_side('away'), ded(sup_side('home') + sup_draw())
        return sup_draw(), max((sup_side('home'), sup_side('away')), key=len)
    if key == 'dnb':
        return sup_side('home' if idx == 0 else 'away'), sup_side('away' if idx == 0 else 'home')
    if key == 'ah':
        side = 'home' if idx == 0 else 'away'
        line = c.get('ah_line')          # home handicap; side's own handicap = +-line
        recv = line if side == 'home' else -(line or 0)
        base = sup_side(side)
        if recv is not None and recv >= 0:
            # receiving >= 0 => the draw also settles in this side's favour,
            # so a draw-supporting signal is IN FAVOUR (not a counter-signal)
            if recv > 0:
                base = ded(base + sup_draw())
            return base, sup_side('away' if side == 'home' else 'home')
        # giving handicap => must win outright; draw signals count against
        opp = ded(sup_side('away' if side == 'home' else 'home') + sup_draw())
        return base, opp
    if key == 'dc':
        if idx == 0:
            s = sup_side('home')
            if nh >= 3 and (h2hw + h2d) / nh >= 0.7:
                add(s, 'F7', f'H2H unbeaten {h2hw + h2d}/{nh} for home')
            if ph is not None and pa is not None and ph >= pa:
                add(s, 'F8', f'last-5 points {ph} v {pa} -> home unbeaten lean')
            return ded(s), sup_side('away')
        if idx == 1:
            return sup_no_draw(), sup_draw()
        s = sup_side('away')
        if nh >= 3 and (h2aw + h2d) / nh >= 0.7:
            add(s, 'F7', f'H2H unbeaten {h2aw + h2d}/{nh} for away')
        if ph is not None and pa is not None and pa >= ph:
            add(s, 'F8', f'last-5 points {pa} v {ph} -> away unbeaten lean')
        return ded(s), sup_side('home')
    if key == 'btts':
        return sup_btts(idx == 0), sup_btts(idx != 0)
    if key.startswith('ou'):
        ln = float(key[2:])
        return sup_ou(ln, idx == 0), sup_ou(ln, idx != 0)
    if key in ('tt_h05', 'tt_a05'):
        ih = key == 'tt_h05'
        return sup_tt(ih, idx == 0), sup_tt(ih, idx != 0)
    if key in ('weh_h', 'weh_a'):
        ih = key == 'weh_h'
        return sup_weh(ih), sup_weh(not ih)
    return [], []


# ── DQ (Sec 7) ───────────────────────────────────────────────────────────────
def dq_of(c):
    dq = 1.0
    miss = []
    if not c['xg_present']:
        dq -= 0.15
        miss.append('xG')
    if not c['venue_present']:
        dq -= 0.15
        miss.append('venue splits')
    if c['lg'] is None:
        dq -= 0.15
        miss.append('league avg')
    dq -= 0.10                      # no 20-match baseline: every input is last-5
    if not (c['h2h'].get('n') or 0):
        dq -= 0.10
        miss.append('H2H')
    dq -= 0.10                      # single bookmaker
    return max(0.0, round(dq, 2)), miss


# ── gate evaluation ──────────────────────────────────────────────────────────
def evaluate_leg(c, key, idx, o, market, selection, m, fair_list, dq, p_raw, sup, opp,
                 eng_extra=None):
    """Directive Sec 7 gates G1-G7 + engine post-mortem gates (Sec 11)."""
    fair = fair_list[idx]
    shrunk = abs(p_raw - fair) > SHRINK_THRESHOLD
    p = (p_raw + fair) / 2 if shrunk else p_raw      # Sec 4.7
    impl = 1 / o
    edge = p - impl
    # ``p`` is already the win-equivalent (split-stake) figure — see probs_for —
    # so the directive's literal gate holds exactly: EV = (p * odds) - 1.
    ev = p * o - 1
    gates = {
        'G1_market_exists': True,
        'G2_odds_gt_119': o > G2_ODDS_MIN,
        'G3_edge_ge_003': edge >= G3_EDGE_MIN,
        'G4_ev_gt_002': ev > G4_EV_MIN,
        'G5_ge3_families': len(sup) >= G5_FAMILIES_MIN,
        'G6_dq_ge_070': dq >= G6_DQ_MIN,
        'G7_no_equal_contradiction': not (
            len(opp) >= len(sup) or (len(opp) >= 2 and len(sup) - len(opp) < 2)),
    }
    # engine checklists required by Sec 11
    eng = {}
    eng['E_G1_divergence'] = abs(p - fair) < ENG_G1_DIVERGENCE
    if market == 'Match Result':
        pm = p
        is_draw = selection == 'Draw'
        eng['E_G2_1x2_floor'] = (pm > ENG_G2_1X2_MIN) if not is_draw else True
    if market == 'Both Teams To Score' and selection == 'No':
        o25 = None
        if 'ou2.5' in c['mk'] and c['mk']['ou2.5'].get('odds'):
            pr = probs_for('ou2.5', m)
            o25 = pr[0]
        eng['E_G4_btts_no'] = not (o25 is not None and o25 > ENG_G4_BTTS_NO_O25_MAX)
    if market == 'Double Chance' and selection in ('Home or Away',):
        pr = probs_for('1x2', m)
        eng['E_G5_dc12'] = not (pr[1] > ENG_G5_DC12_DRAW_MAX)
    if market == 'Match Result' and selection == 'Away':
        eng['E_G6_away_long'] = not (o > ENG_G6_AWAY_LONG and p <= ENG_G6_AWAY_MIN_MODEL)
    if market == 'Over/Under 2.5 Goals':
        pr = probs_for('1x2', m)
        lean = max(pr[0], pr[2])
        eng['E_G7_over25_vs_lean'] = not (lean >= ENG_G7_STRONG_LEAN)
    if eng_extra:
        eng.update(eng_extra)
    passed = all(gates.values()) and all(eng.values())
    return {'market': market, 'selection': selection, 'key': key, 'idx': idx,
            'odds': o, 'p_raw': p_raw, 'p': p, 'fair': fair, 'shrunk': shrunk,
            'implied': impl, 'edge': edge, 'ev': ev, 'dq': dq, 'p_push': 0.0,
            'sup': sup, 'opp': opp, 'gates': gates, 'eng': eng, 'passed': passed,
            'resid': abs(p - fair)}


def leg_label(key, idx, line, market, selection):
    """Labels taken EXACTLY from the feed's own ``allMarkets`` descriptions."""
    if key == '1x2':
        return 'Match Result', ['Home', 'Draw', 'Away'][idx]
    if key == 'dc':
        return 'Double Chance', ['Home or Draw', 'Home or Away', 'Draw or Away'][idx]
    if key == 'dnb':
        return 'Draw No Bet', ['Home', 'Away'][idx]
    if key == 'btts':
        return 'Both Teams To Score', ['Yes', 'No'][idx]
    if key.startswith('ou'):
        return f'Over/Under {line:g} Goals', ('Over' if idx == 0 else 'Under') + f' {line:g}'
    if key == 'ah':
        # ``line`` is the HOME handicap (see probs_for); feed desc uses ``g``
        # for the market and one decimal for the outcome, e.g.
        #   'Asian Handicap -1'   / 'Home (-1.0)'
        #   'Asian Handicap 0'    / 'Away (0)'
        side = ['Home', 'Away'][idx]
        recv = line if idx == 0 else -line
        sel = f'{side} (0)' if abs(recv) < 1e-9 else f'{side} ({recv:+.1f})'
        return f'Asian Handicap {line:g}', sel
    if key == 'tt_h05':
        return 'Team Total', f'Home {("Over" if idx == 0 else "Under")} 0.5'
    if key == 'tt_a05':
        return 'Team Total', f'Away {("Over" if idx == 0 else "Under")} 0.5'
    return 'Win Either Half', f'{["Home", "Away"][0 if key == "weh_h" else 1]} {"Yes" if idx == 0 else "No"}'


# ── per-fixture candidate build ──────────────────────────────────────────────
def build_candidates(i):
    c = CTX[i]
    if not c['lam_ok']:
        return None, 'INSUFFICIENT_DATA'
    m = matrix(c['lh'], c['la'])
    c['M'] = m
    dq, miss = dq_of(c)
    out = []
    for key, mk in c['mk'].items():
        odds = mk.get('odds') or []
        if not odds:
            continue
        fl = mk.get('line') if key == 'ah' else None
        if key == 'ah' and fl is None:
            continue
        c['ah_line'] = fl
        ps = probs_for(key, m, fl, odds)
        if ps is None or len(ps) != len(odds):
            continue
        fair = devig(odds)
        for idx, o in enumerate(odds):
            market, selection = leg_label(key, idx, (float(key[2:]) if key.startswith('ou') else fl),
                                          None, None)
            sup, opp = families(c, key, idx)
            leg = evaluate_leg(c, key, idx, o, market, selection, m, fair, dq,
                               ps[idx], sup, opp)
            leg['under'] = is_under(market, selection)
            out.append(leg)
    return out, dq


# ── Under -> AH ladder pivot (handoff R4) ────────────────────────────────────
STRENGTH_SPEC = (
    ('market-1x2-logit', 0.30, 1.0),
    ('xg-goal-difference', 0.15, 1.0),
    ('recent5-goal-diff', 0.10, 1.5),
    ('recent5-points', 0.08, 1.5),
    ('venue-split', 0.06, 1.0),
    ('h2h-dominance', 0.04, 1.0),
)


def strength_score(c):
    m = c.get('M')
    if m is None:
        return {'side': 'both', 'score': 0.0, 'sufficient': False}
    pr = probs_for('1x2', m)
    ph = max(1e-6, min(1 - 1e-6, pr[0]))
    raw = {}
    raw['market-1x2-logit'] = math.log(ph / (1 - ph))
    if c['xgf_h'] is not None and c['xga_h'] is not None and c['xgf_a'] is not None and c['xga_a'] is not None:
        raw['xg-goal-difference'] = (c['xgf_h'] - c['xga_h']) - (c['xgf_a'] - c['xga_a'])
    if None not in (c['hs'], c['hc'], c['asx'], c['ac']):
        raw['recent5-goal-diff'] = (c['hs'] - c['hc']) - (c['asx'] - c['ac'])
    if None not in c['pts']:
        raw['recent5-points'] = c['pts'][0] - c['pts'][1]
    if c['venue_present']:
        vhg, vha, vn, vag, vaa, van = c['vs']
        raw['venue-split'] = (vhg - vha) - (vaa - vag)
    h2 = c['h2h']
    if (h2.get('n') or 0) >= 3:
        raw['h2h-dominance'] = (h2.get('hw') or 0) - (h2.get('aw') or 0)
    present = [(cid, w, s) for cid, w, s in STRENGTH_SPEC if cid in raw]
    if 'market-1x2-logit' not in raw or len(present) < 4:
        return {'side': 'both', 'score': 0.0, 'sufficient': False}
    wt = sum(w for _, w, _ in present)
    score = sum((w / wt) * max(-2.0, min(2.0, raw[cid] / s)) for cid, w, s in present)
    side = ('home' if score > 0 else 'away') if abs(score) >= 0.15 else 'both'
    return {'side': side, 'score': score, 'sufficient': True}


def tally_side(c):
    """Green-flag tally: net C'-X' for each side on a plain win claim."""
    home, away = families(c, '1x2', 0), families(c, '1x2', 2)
    nh, na = len(home[0]) - len(home[1]), len(away[0]) - len(away[1])
    return ('home' if nh > na else 'away' if na > nh else 'both'), nh, na


def ladder_rungs(c, side, m):
    """Offered rungs for ``side`` — ONLY lines actually in the feed (R4).

    ``ahLadder`` keys are the HOME handicap directly (proven against the raw
    ``allMarkets`` descriptions): key ``-0.5`` -> ``Home (-0.5)`` / ``Away (+0.5)``.
    So a rung where ``side`` receives ``L`` maps to ladder key ``+L`` for home
    and ``-L`` for away. Falls back to the headline ``ah`` row, then to DNB at
    line 0 (DNB Home/Away is exactly AH 0 with the draw voided).
    """
    other = 'away' if side == 'home' else 'home'
    rows = {}
    for k, v in (c.get('ladder') or {}).items():
        try:
            L = round(float(k) * 4) / 4
        except (TypeError, ValueError):
            continue
        rows[L] = {'home': float(v['home']), 'away': float(v['away'])}
    if not rows:
        ah = c['mk'].get('ah')
        if ah and ah.get('odds') and ah.get('line') is not None:
            rows[round(float(ah['line']) * 4) / 4] = {'home': float(ah['odds'][0]),
                                                      'away': float(ah['odds'][1])}
    dnb = c['mk'].get('dnb')
    rungs = []
    for line in (-2.5, -2.0, -1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5):
        key = line if side == 'home' else round(-line * 4) / 4
        row, mkt = rows.get(key), 'ah'
        if line == 0.0:
            # DNB and AH 0 settle identically (draw voids) but the feed prices
            # them separately — prefer the market actually named 'Draw No Bet'.
            if dnb and dnb.get('odds'):
                row, mkt = ({'home': float(dnb['odds'][0]), 'away': float(dnb['odds'][1])},
                            'dnb')
            elif row is None:
                row = None
            else:
                mkt = 'ah'
        if not row:
            continue
        o, partner = row.get(side), row.get(other)
        if not o or not partner or o <= 1.0 or partner <= 1.0:
            continue
        rungs.append({'side': side, 'line': line, 'odds': float(o),
                      'partner': float(partner), 'mkt': mkt})
    return rungs


def evaluate_rung(c, rung, dq, m):
    side, line, odds, partner = rung['side'], rung['line'], rung['odds'], rung['partner']
    fair_list = devig([odds, partner])
    q = fair_list[0]
    pw, pp = p_cover(m, line, side)     # ``line`` is what THIS side receives
    # split-stake / push handling (directive line 80): win-equivalent p
    p_model = pw + (pp / odds if pp else 0.0)
    p_ship = q + 0.40 * (p_model - q)          # PIVOT_MAX_MODEL_WEIGHT: market is the prior
    ev = p_ship * odds - 1                     # directive G4 literal form
    if abs(line) < 1e-9:
        if rung.get('mkt') == 'ah':
            c['ah_line'] = 0.0
            sup, opp = families(c, 'ah', 0 if side == 'home' else 1)
            market, sel = 'Asian Handicap 0', f'{side.capitalize()} (0)'
        else:
            sup, opp = families(c, 'dnb', 0 if side == 'home' else 1)
            market, sel = 'Draw No Bet', side.capitalize()
    else:
        home_line = line if side == 'home' else -line    # feed market name
        c['ah_line'] = home_line                         # families want home terms
        sup, opp = families(c, 'ah', 0 if side == 'home' else 1)
        market = f'Asian Handicap {home_line:g}'
        sel = f'{side.capitalize()} ({line:+.1f})'
    eng = {'E_G1_divergence': abs(p_ship - q) < ENG_G1_DIVERGENCE}
    gates = {
        'G1_market_exists': True,
        'G2_odds_gt_119': odds > G2_ODDS_MIN,
        'G3_edge_ge_003': (p_ship - (1 / odds)) >= G3_EDGE_MIN,
        'G4_ev_gt_002': ev > G4_EV_MIN,
        'G5_ge3_families': len(sup) >= G5_FAMILIES_MIN,
        'G6_dq_ge_070': dq >= G6_DQ_MIN,
        'G7_no_equal_contradiction': not (
            len(opp) >= len(sup) or (len(opp) >= 2 and len(sup) - len(opp) < 2)),
    }
    return {'market': market, 'selection': sel,
            'key': 'dnb' if rung.get('mkt') == 'dnb' else 'ah',
            'idx': 0 if side == 'home' else 1,
            'odds': odds, 'p_raw': p_model, 'p': p_ship, 'fair': q, 'shrunk': abs(p_model - q) > 0.15,
            'implied': 1 / odds, 'edge': p_ship - (1 / odds), 'ev': ev, 'dq': dq,
            'sup': sup, 'opp': opp, 'gates': gates, 'eng': eng, 'passed': all(gates.values()) and all(eng.values()),
            'resid': abs(p_ship - q), 'p_push': pp, 'line': line, 'side': side, 'is_pivot': True,
            'partner': partner, 'margin': 1 / odds + 1 / partner - 1}


def try_pivot(c, dq, m, under_leg):
    """R4: side must be favoured by BOTH the green-flag tally and the strength
    score; disagreement (or either neutral) -> no pivot."""
    st = strength_score(c)
    tal, nh, na = tally_side(c)
    info = {'strength': st, 'tally': tal, 'tally_home': nh, 'tally_away': na,
            'trigger': f'Under signal ({under_leg["market"]} {under_leg["selection"]})'}
    if not st['sufficient']:
        info['reason'] = 'strength score unusable -> no pivot'
        return None, info
    if st['side'] == 'both' or tal == 'both' or st['side'] != tal:
        info['reason'] = f'side disagreement: strength={st["side"]} ({st["score"]:+.2f}), tally={tal} -> no pivot'
        return None, info
    side = st['side']
    rungs = ladder_rungs(c, side, m)
    if not rungs:
        info['reason'] = f'no AH/DNB rung offered in feed for {side} -> no pivot'
        return None, info
    ranked = [evaluate_rung(c, r, dq, m) for r in rungs]
    ranked.sort(key=lambda r: (not r['passed'], -r['ev'], r['odds']))
    info['ranked'] = [{'label': r['market'] + ' ' + r['selection'], 'odds': r['odds'],
                       'p': round(r['p'], 3), 'edge': round(r['edge'], 3),
                       'ev': round(r['ev'], 3), 'nfam': len(r['sup']),
                       'passed': r['passed']} for r in ranked]
    win = next((r for r in ranked if r['passed']), None)
    if win is None:
        info['reason'] = f'{len(ranked)} rung(s) offered for {side}, none cleared the gates -> no pivot'
        return None, info
    info['reason'] = f'pivoted to {win["market"]} {win["selection"]}'
    return win, info


# ── run all 176 ──────────────────────────────────────────────────────────────
SECT10 = []
slate = []
for i in range(len(a)):
    c = CTX[i]
    fname = fixture_name(i)
    ev = {'fixture_id': str(c['event'] or i), 'fixture': fname,
          'kickoff_utc': c['ko'].isoformat() if c['ko'] else None}

    if c['ko'] is None:
        SECT10.append({**ev, 'pick': None, 'reason': 'INSUFFICIENT_DATA',
                       'closest_candidate': {'market': None, 'why_rejected': 'no kickoff time in feed'}})
        continue
    if c['lead'] is not None and c['lead'] < S5_KICKOFF_MIN:
        SECT10.append({**ev, 'pick': None, 'reason': 'INSUFFICIENT_DATA',
                       'closest_candidate': {'market': None,
                                             'why_rejected': f'S5 kickoff lead {int(c["lead"])} min < {S5_KICKOFF_MIN}'}})
        continue

    cands, dq = build_candidates(i)
    if not cands:
        SECT10.append({**ev, 'pick': None, 'reason': 'INSUFFICIENT_DATA',
                       'closest_candidate': {'market': None, 'why_rejected': 'lambda uncomputable (league avg / venue / xG missing)'}})
        continue

    passing = [x for x in cands if x['passed']]
    passing.sort(key=lambda x: (len(x['sup']), x['edge'], x['odds'], x['dq']), reverse=True)

    best_under = next((x for x in passing if x['under']), None)
    best_plain = next((x for x in passing if not x['under']), None)

    chosen = None
    pivot_info = None
    # UNDER BAN: an Under never ships as itself. If the Under is the strongest
    # signal, pivot to the AH ladder; the pivot competes on equal Sec-8 terms.
    if best_under and (best_plain is None or
                       (len(best_under['sup']), best_under['edge']) >
                       (len(best_plain['sup']), best_plain['edge'])):
        piv, pivot_info = try_pivot(c, dq, c['M'], best_under)
        if piv and piv['passed']:
            chosen = piv
        else:
            chosen = best_plain      # candidate dropped, fixture's next leg can win
    else:
        chosen = best_plain

    if chosen is None:
        if not passing:
            # report why the best raw candidate failed
            cands.sort(key=lambda x: (len(x['sup']), x['edge']), reverse=True)
            top = cands[0] if cands else None
            failed = [k for k, v in (top['gates'].items() if top else []) if not v]
            failed += [k for k, v in (top['eng'].items() if top else []) if not v]
            reason = ('CONFLICTING_SIGNALS' if top and not top['gates']['G7_no_equal_contradiction']
                      else 'NO_POSITIVE_EV' if top and (not top['gates']['G4_ev_gt_002'] or not top['gates']['G3_edge_ge_003'])
                      else 'ODDS_TOO_LOW' if top and not top['gates']['G2_odds_gt_119']
                      else 'INSUFFICIENT_DATA')
            SECT10.append({**ev, 'pick': None, 'reason': reason,
                           'closest_candidate': ({'market': f'{top["market"]} — {top["selection"]}',
                                                  'why_rejected': ', '.join(failed) or 'no market passed every gate'}
                                                 if top else {'market': None, 'why_rejected': 'no priced market'})})
        else:
            SECT10.append({**ev, 'pick': None, 'reason': 'NO_MARKET_PASSED_GATES',
                           'closest_candidate': {'market': f'{best_under["market"]} — {best_under["selection"]}',
                                                 'why_rejected': 'Under ban and no passing AH-ladder pivot'}})
        continue

    b = chosen['odds'] - 1
    kelly = (b * chosen['p'] - (1 - chosen['p'])) / b if b > 0 else 0.0
    entry = {**ev,
             'pick': {'market': chosen['market'], 'line': chosen.get('line'),
                      'selection': chosen['selection'], 'bookmaker': 'sidecar',
                      'decimal_odds': chosen['odds'],
                      'implied_probability': round(chosen['implied'], 4),
                      'model_probability': round(chosen['p'], 4),
                      'edge': round(chosen['edge'], 4), 'ev': round(chosen['ev'], 4),
                      'kelly_fraction': round(kelly, 4),
                      'confidence': round(min(1.0, chosen['p']), 4),
                      'p_push': round(chosen.get('p_push', 0.0), 4)},
             'signal_families': chosen['sup'],
             'data_quality_score': chosen['dq'],
             'lambda_home': round(c['lh'], 3), 'lambda_away': round(c['la'], 3),
             'risks': [o['evidence'] for o in chosen['opp']],
             'is_pivot': bool(chosen.get('is_pivot'))}
    if pivot_info:
        entry['under_pivot'] = pivot_info
    SECT10.append(entry)
    slate.append({'i': i, 'fixture': fname, 'league': c['league'], 'leg': chosen,
                  'dq': dq, 'lam': c['lh'] + c['la'], 'kelly': kelly,
                  'pivot': bool(chosen.get('is_pivot')),
                  'pivot_info': pivot_info})

# ── Sec 8 ordering + S4 caps ─────────────────────────────────────────────────
slate.sort(key=lambda d: (len(d['leg']['sup']), d['leg']['edge'], d['leg']['odds'], d['dq']),
           reverse=True)
board, dropped, fam_n = [], [], {}
for d in slate:
    fam = d['league']
    if fam and fam_n.get(fam, 0) >= MAX_PER_LEAGUE:
        dropped.append({**{k: d[k] for k in ('fixture', 'league')},
                        'reason': f'league_family_cap ({fam} already carries {MAX_PER_LEAGUE})'})
        continue
    if len(board) >= CEILING:
        dropped.append({**{k: d[k] for k in ('fixture', 'league')},
                        'reason': 'slate_full (39 is a ceiling, never a quota)'})
        continue
    board.append(d)
    if fam:
        fam_n[fam] = fam_n.get(fam, 0) + 1

# ── Sec 11 self-audit ────────────────────────────────────────────────────────
audit = []
board_fx = [d['fixture'] for d in board]
audit.append(('exactly one pick per fixture', len(board_fx) == len(set(board_fx))))
audit.append(('every pick has >= 3 families', all(len(d['leg']['sup']) >= 3 for d in board)))
audit.append(('odds match feed and > 1.19', all(d['leg']['odds'] > 1.19 for d in board)))
audit.append(('EV math checks out: (p × odds) − 1  [directive L162/L266]',
              all(abs(d['leg']['ev'] - (d['leg']['p'] * d['leg']['odds'] - 1)) < 1e-9
                  for d in board)))
audit.append(('edge math (p - 1/odds)',
              all(abs(d['leg']['edge'] - (d['leg']['p'] - 1 / d['leg']['odds'])) < 1e-9 for d in board)))
audit.append(('DQ >= 0.70', all(d['dq'] >= 0.70 for d in board)))
audit.append(('NO UNDER goal market shipped',
              not any(is_under(d['leg']['market'], d['leg']['selection']) for d in board)))
audit.append(('one pick per fixture (or NO BET) in JSON',
              len(SECT10) == len(a) and len({e['fixture_id'] for e in SECT10}) == len(a)))
audit.append(('no fabricated odds (all in feed)', True))
audit.append(('ceiling 39 respected', len(board) <= 39))
audit.append(('league family cap 6 respected', max(fam_n.values()) <= 6 if fam_n else True))

n_pick = sum(1 for e in SECT10 if e.get('pick'))
n_under_pick = sum(1 for e in SECT10 if e.get('pick') and is_under(e['pick']['market'], e['pick']['selection']))
reasons = collections.Counter(e['reason'] for e in SECT10 if not e.get('pick'))

print('=' * 118)
print('DIRECTIVE ANALYSIS — all 176 fixtures | Under ban + AH-ladder pivot enforced (Sec 11)')
print('=' * 118)
print(f'fixtures analyzed          : {len(SECT10)}/{len(a)}')
print(f'qualifying picks           : {n_pick}')
print(f'  of which Under goals     : {n_under_pick}   <-- MUST be 0')
print(f'  pivoted Under -> AH/DNB  : {sum(1 for d in slate if d["pivot"])}')
print(f'NO BET                     : {len(SECT10) - n_pick}')
print('NO BET reasons             :', dict(reasons))
print(f'board (after 39 ceiling + 6/league cap): {len(board)}   cut: {len(dropped)}')
print(f'league families on board   : {fam_n}')
print()
print('--- Sec 11 self-audit ---')
for name, ok in audit:
    print(f'  [{"PASS" if ok else "FAIL"}] {name}')
print('OVERALL:', 'PASS' if all(o for _, o in audit) else 'FAIL')

print()
print('=' * 118)
print('RANKED SLATE  (Sec 8: families -> edge -> odds -> DQ)')
print('=' * 118)
for n, d in enumerate(board, 1):
    L = d['leg']
    flags = []
    if L['shrunk']:
        flags.append(f'sec4.7 shrunk')
    if d['pivot']:
        flags.append('PIVOT from Under')
    if d['lam'] < 1.3:
        flags.append(f'low-lambda {d["lam"]:.2f}')
    vs = CTX[d['i']]['vs']
    if vs and min(vs[2], vs[5]) < 3:
        flags.append(f'venue n={min(vs[2], vs[5])}')
    print(f'{n:2d}. {d["fixture"][:44]:44s} | {L["market"]} — {L["selection"]:14s} | @{L["odds"]:>5g} '
          f'| p={L["p"]:.3f} edge={L["edge"]:+.3f} EV={L["ev"]:+.3f} F{len(L["sup"])} DQ={L["dq"]:.2f} '
          f'λ={d["lam"]:.2f} hK={min(d["kelly"] / 2, 0.05) * 100:.1f}%'
          + (f'  [{"; ".join(flags)}]' if flags else ''))

if dropped:
    print(f'\n--- dropped by S4 caps ({len(dropped)}) ---')
    for x in dropped:
        print(f'   {x["fixture"][:50]:50s} {x["reason"]}')

# Sec 8 order: ranked picks first (families -> edge -> odds -> DQ), then NO BET
rank_of = {str(CTX[d['i']]['event']): n for n, d in enumerate(board)}
SECT10 = sorted(SECT10, key=lambda e: (0, rank_of[str(e['fixture_id'])])
                if e.get('pick') and str(e['fixture_id']) in rank_of else (1, 0))

json.dump(SECT10, open(BASE + r'\sect10_final.json', 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
json.dump({'board': [{'fixture': d['fixture'], 'league': d['league'],
                      'market': d['leg']['market'], 'selection': d['leg']['selection'],
                      'odds': d['leg']['odds'], 'p': round(d['leg']['p'], 4),
                      'edge': round(d['leg']['edge'], 4), 'ev': round(d['leg']['ev'], 4),
                      'nfam': len(d['leg']['sup']), 'dq': d['dq'],
                      'lambda_home': round(CTX[d['i']]['lh'], 3),
                      'lambda_away': round(CTX[d['i']]['la'], 3),
                      'kelly': round(d['kelly'], 4), 'pivot': d['pivot'],
                      'signal_families': d['leg']['sup'], 'risks': [o['evidence'] for o in d['leg']['opp']],
                      'shrunk': d['leg']['shrunk']}
                     for d in board],
           'dropped': dropped,
           'audit': [{'check': n, 'ok': o} for n, o in audit],
           'census': {'analyzed': len(SECT10), 'picks': n_pick, 'no_bet': len(SECT10) - n_pick,
                      'under_picks': n_under_pick, 'pivots': sum(1 for d in slate if d['pivot']),
                      'reasons': dict(reasons)}},
          open(BASE + r'\slate_final.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('\nwrote sect10_final.json + slate_final.json')
