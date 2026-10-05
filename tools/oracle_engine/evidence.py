"""Direction-aware corroboration tally (C' / X') — the "most green flags"
strategy, actually wired (plan §4.3).

Why this exists: the TS corroboration count ``C`` is per FIXTURE (never changes
which market wins), has no direction ("H2H unders" supported an Over) and
double-counts near-identical strings. Here every candidate carries a *claim*
(what it needs to be true) and each data BLOCK casts at most one vote on that
claim:

    +1  the block supports the claim        -> counts toward C'
    -1  the block supports the opposite      -> counts toward X'
     0  neutral / thin sample / not relevant

One vote per block means "O/U hit-rates" and "O/U hit-rates >60%" can never
both count. Blocks: season O/U rates, H2H, standings, form, xG (REAL only —
``gismo-proxy*`` is an OLS fit on the same goals inputs, not independent),
venue splits, recent goals, news.

Pure functions, no I/O, no clock reads. Self-contained on purpose (local
``_num``/``_mean``) so the P1 rename of the model module cannot break it.
"""
from __future__ import annotations

import math
from typing import Any

from .xg_source import is_proxy_xg_side

# --- tunables (all reviewed against the sidecar's units) -------------------
OU_RATE_EDGE = 0.10          # over-line rate must clear the line's BASE rate +/- this
GOALS_MARGIN = 0.30          # floor of the line-aware margin (see _goals_margin)
GOALS_MARGIN_PER_GOAL = 0.25  # margin grows with the line: max(0.30, 0.25*line)
# [2026-10-04 F] Engine prior (== oracle_indep_model.LEAGUE_MU, kept local on
# purpose, see the module doc). NOT the goals-vote reference any more: Poisson
# at 2.65 says 74.2% / 49.4% of games go over 1.5 / 2.5, but the sidecar's own
# team over/under blocks run hotter (review of PR #154).
LEAGUE_MU_TOTAL = 2.65
# [2026-10-04 F, review] EMPIRICAL base rates: the mean team over-line hit rate
# across the 368 `stats.overunder.{home,away}` blocks of the committed golden
# sidecar docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.trimmed.json.gz
# (224 events). Used when the run carries no per-league lake baseline.
EMP_OVER_RATE = {1.5: 0.7691, 2.5: 0.5759, 3.5: 0.3574}
_RATE_LINES = (1.5, 2.5, 3.5)
_RATE_KEYS = {1.5: "over15_pct", 2.5: "over25_pct", 3.5: "over35_pct"}
H2H_MIN_MEETINGS = 3
H2H_WIN_SHARE_GAP = 0.25
STANDINGS_MIN_PLAYED = 4      # a 2-game table is noise (plan §1.1: >=4 per side)
STANDINGS_PPG_GAP = 0.50
STANDINGS_GD_PG_GAP = 0.40
FORM_POINTS_GAP = 3.0        # last-5 points (max 15)
XG_NET_GAP = 0.50
VENUE_MIN_N = 2
VENUE_NET_GAP = 0.75
RECENT_MIN_N = 3
RECENT_NET_GAP = 0.75
NEWS_NEG_GAP = 2             # net fresh negative availability rows
NOT_LOSE_CONTRADICT_MULT = 1.5  # a not-lose claim needs a STRONGER opposite

BLOCKS = ("ou", "h2h", "standings", "form", "xg", "venue", "recent", "news", "doctrine")


def _num(v: Any) -> float | None:
    try:
        if v is None or isinstance(v, bool):
            return None
        f = float(v)
        return f if f == f and abs(f) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _mean(xs: list[float | None]) -> float | None:
    v = [x for x in xs if x is not None]
    return sum(v) / len(v) if v else None


# --- claims ----------------------------------------------------------------
def result_claim(side: str, cover: str = "win") -> dict:
    """side: home|away|draw. cover: 'win' (1X2, DNB, AH<=0) or 'not_lose'
    (DC 1X/X2, AH>=+0.5) — the latter is only contradicted by a stronger
    opposite signal."""
    if side not in ("home", "away", "draw") or cover not in ("win", "not_lose"):
        raise ValueError(f"bad result claim {side!r}/{cover!r}")
    return {"kind": "result", "side": side, "cover": cover}


def goals_claim(side: str, line: float) -> dict:
    if side not in ("over", "under"):
        raise ValueError(f"bad goals claim {side!r}")
    return {"kind": "goals", "side": side, "line": float(line)}


def btts_claim(side: str) -> dict:
    if side not in ("yes", "no"):
        raise ValueError(f"bad btts claim {side!r}")
    return {"kind": "btts", "side": side}


# --- vote helpers ------------------------------------------------------------
def _signed(value: float, thr: float, favours_claim_when_high: bool,
            contra_mult: float = 1.0) -> int:
    """+1 / -1 / 0 for a scalar that supports the claim when high (or low)."""
    s = value if favours_claim_when_high else -value
    if s >= thr:
        return 1
    if s <= -thr * contra_mult:
        return -1
    return 0


def _result_vote(adv_home: float | None, thr: float, claim: dict) -> int:
    """adv_home = (home - away) strength in the block's units; >0 favours home."""
    if adv_home is None:
        return 0
    side = claim["side"]
    if side == "draw":
        if abs(adv_home) <= thr * 0.5:
            return 1
        return -1 if abs(adv_home) >= thr * 2 else 0
    mult = NOT_LOSE_CONTRADICT_MULT if claim["cover"] == "not_lose" else 1.0
    return _signed(adv_home if side == "home" else -adv_home, thr, True, mult)


def _goals_margin(line: float) -> float:
    """[2026-10-04 F] Line-aware margin: a flat 0.30 let an ordinary 2.6-goal
    profile vote for Over 1.5 AND Over 3.5 alike; the bar now scales with the
    line (1.5 -> 0.375, 2.5 -> 0.625, 3.5 -> 0.875)."""
    return max(GOALS_MARGIN, GOALS_MARGIN_PER_GOAL * float(line))


def _pk(k: int, mu: float) -> float:
    return math.exp(-mu) * mu ** k / math.factorial(k)


def _p_over_poisson(line: float, mu: float) -> float:
    """Poisson P(over ``line``) at mean ``mu`` in the TS ``tLeg`` units
    (oracleBetMarketEngine.ts marketProbFromLambda): a whole line's push counts
    1/2, a quarter line is the average of its two half-stake legs -- the same
    settlement ``oracle_indep_model.tot_ou`` prices. Continuous in the line."""
    line = float(line)
    frac = line - math.floor(line)
    if abs(frac - 0.25) < 1e-9 or abs(frac - 0.75) < 1e-9:
        return 0.5 * _p_over_poisson(line - 0.25, mu) + 0.5 * _p_over_poisson(line + 0.25, mu)
    k = math.floor(line)
    p_le = sum(_pk(i, mu) for i in range(k + 1))
    if abs(frac) < 1e-9:                      # whole line: total == line pushes
        return 1.0 - p_le + 0.5 * _pk(k, mu)
    return 1.0 - p_le


def _implied_mu(rate: float, line: float) -> float:
    """The Poisson mean whose P(over ``line``) is ``rate`` (bisection)."""
    rate = min(0.98, max(0.02, float(rate)))
    lo, hi = 0.05, 10.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _p_over_poisson(line, mid) < rate:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _rate_mu(rates: dict, line: float) -> float | None:
    """Implied mean for ``line`` from the over-rates at the NEAREST rate line(s)
    (1.5/2.5/3.5; a tie such as 2.0 averages both neighbours). On a rate line
    it reproduces that rate exactly; between them it moves continuously."""
    avail = [x for x in _RATE_LINES if rates.get(x) is not None]
    if not avail:
        return None
    d = min(abs(x - line) for x in avail)
    near = [x for x in avail if abs(abs(x - line) - d) < 1e-9]
    return sum(_implied_mu(rates[x], x) for x in near) / len(near)


#: Mean match total implied by the empirical rates (~2.9): the "average fixture"
#: a goals block's expected total must beat to back an Over.
EMP_MU = sum(_implied_mu(r, x) for x, r in EMP_OVER_RATE.items()) / len(EMP_OVER_RATE)


def base_over_rate(line: float, league_mu: float | None = None) -> float:
    """[2026-10-04 F, review] P(over ``line``) for an average fixture, for ANY
    line. Global: the empirical golden rates (exact on 1.5/2.5/3.5). With a
    per-league lake mean: the same empirical shape scaled by league_mu/EMP_MU."""
    mu = _rate_mu(EMP_OVER_RATE, float(line))
    if league_mu:
        mu *= float(league_mu) / EMP_MU
    return _p_over_poisson(line, mu)


def _league_mu(ev: dict) -> float | None:
    """Per-league goals/game from the engine inputs' ``lakeBaselines``, stamped
    on the event by run.py as ``leagueGoalsMu``. None => global empirical."""
    v = _num((ev or {}).get("leagueGoalsMu"))
    return v if v is not None and v > 0 else None


def _goals_support(total: float, side: str, line: float, margin: float, mu: float) -> bool:
    if side == "over":
        return total - line >= margin and total >= mu
    return line - total >= margin and total <= mu


def _over_vote(total: float | None, claim: dict, margin: float | None = None,
               mu: float | None = None) -> int:
    """[2026-10-04 F, review] A block backs a goals side only if its expected
    total clears the line by the line-aware margin AND sits on that side of the
    league mean (``mu``; default the empirical EMP_MU) -- a 2.0-goal profile is
    over the 1.5 line but below an average fixture, so it backs nothing. A
    contradiction is exactly support for the opposite side, so Over and Under
    votes are mirror images."""
    if total is None:
        return 0
    line = claim["line"]
    m = _goals_margin(line) if margin is None else margin
    ref = EMP_MU if mu is None else mu
    side = claim["side"]
    other = "under" if side == "over" else "over"
    if _goals_support(total, side, line, m, ref):
        return 1
    if _goals_support(total, other, line, m, ref):
        return -1
    return 0


def _btts_vote(rate_or_val: float | None, hi: float, lo: float, claim: dict) -> int:
    """hi/lo = values at/above/below which a team-pair clearly scores/doesn't."""
    if rate_or_val is None:
        return 0
    yes = claim["side"] == "yes"
    if rate_or_val >= hi:
        return 1 if yes else -1
    if rate_or_val <= lo:
        return -1 if yes else 1
    return 0


def _ppg(block: dict | None, key: str) -> float | None:
    v, p = _num((block or {}).get(key)), _num((block or {}).get("played"))
    return (v / p) if (v is not None and p) else None


# --- the eight blocks ----------------------------------------------------------
def _b_ou(ev: dict, claim: dict) -> tuple[int, str | None]:
    if claim["kind"] != "goals":
        return 0, None
    ou = (ev.get("stats") or {}).get("overunder") or {}
    rates = {x: _mean([_num((ou.get("home") or {}).get(k)), _num((ou.get("away") or {}).get(k))])
             for x, k in _RATE_KEYS.items()}
    line = claim["line"]
    mu_obs = _rate_mu(rates, line)
    if mu_obs is None:
        return 0, None
    # [2026-10-04 F, review] every line is voted (no 1.5/2.5/3.5-only lookup):
    # observed and base are both P(over line) in the same settlement units.
    obs = _p_over_poisson(line, mu_obs)
    base = base_over_rate(line, _league_mu(ev))
    d = obs - base
    over = claim["side"] == "over"
    return _signed(d if over else -d, OU_RATE_EDGE, True), f"over{line:g} {obs:.0%} vs base {base:.0%}"


def _mu_ref(ev: dict) -> float:
    return _league_mu(ev) or EMP_MU


def _norm(s: Any) -> str:
    return str(s or "").strip().lower()


def _b_h2h(ev: dict, claim: dict) -> tuple[int, str | None]:
    h2h = (ev.get("stats") or {}).get("h2h") or {}
    home, away = _norm(ev.get("home")), _norm(ev.get("away"))
    rows = []
    for m in h2h.get("matches") or []:
        hg, ag = _num(m.get("home_goals")), _num(m.get("away_goals"))
        if hg is None or ag is None:
            continue
        rows.append((_norm(m.get("home_team")), hg, ag))
    if len(rows) < H2H_MIN_MEETINGS:
        return 0, None
    n = len(rows)
    if claim["kind"] == "goals":
        return _over_vote(sum(h + a for _, h, a in rows) / n, claim, mu=_mu_ref(ev)), f"avg {sum(h + a for _, h, a in rows) / n:.2f} (n={n})"
    if claim["kind"] == "btts":
        rate = sum(1 for _, h, a in rows if h >= 1 and a >= 1) / n
        return _btts_vote(rate, 0.65, 0.35, claim), f"btts {rate:.0%} (n={n})"
    # result: orient every meeting by the per-meeting home_team (NOT by position)
    hw = aw = 0
    oriented = 0
    for ht, h, a in rows:
        if ht == home:
            ours_home, ours_away = h, a
        elif ht == away:
            ours_home, ours_away = a, h
        else:
            continue
        oriented += 1
        hw += ours_home > ours_away
        aw += ours_away > ours_home
    if oriented < H2H_MIN_MEETINGS:
        return 0, None
    gap = (hw - aw) / oriented
    return _result_vote(gap, H2H_WIN_SHARE_GAP, claim), f"W {hw}-{aw} (n={oriented})"


def _b_standings(ev: dict, claim: dict) -> tuple[int, str | None]:
    st = (ev.get("stats") or {}).get("standings") or {}
    h, a = st.get("home"), st.get("away")
    if min(_num((h or {}).get("played")) or 0, _num((a or {}).get("played")) or 0) < STANDINGS_MIN_PLAYED:
        return 0, None
    if claim["kind"] == "result":
        hp, ap = _ppg(h, "points"), _ppg(a, "points")
        hd, ad = _ppg(h, "diff"), _ppg(a, "diff")
        if hp is None or ap is None:
            return 0, None
        v = _result_vote(hp - ap, STANDINGS_PPG_GAP, claim)
        if v == 0 and hd is not None and ad is not None:
            v = _result_vote(hd - ad, STANDINGS_GD_PG_GAP, claim)
        return v, f"ppg {hp:.2f} v {ap:.2f}"
    if claim["kind"] == "goals":
        parts = [_ppg(h, "gf"), _ppg(h, "ga"), _ppg(a, "gf"), _ppg(a, "ga")]
        if None in parts:
            return 0, None
        tot = (parts[0] + parts[3] + parts[2] + parts[1]) / 2
        return _over_vote(tot, claim, mu=_mu_ref(ev)), f"table total {tot:.2f}"
    return 0, None


def _points(last5: Any) -> float | None:
    s = str(last5 or "")
    if not s:
        return None
    return float(sum(3 if c == "W" else 1 if c == "D" else 0 for c in s))


def _b_form(ev: dict, claim: dict) -> tuple[int, str | None]:
    if claim["kind"] != "result":
        return 0, None
    f = (ev.get("stats") or {}).get("form") or {}
    hp, ap = _points((f.get("home") or {}).get("last5")), _points((f.get("away") or {}).get("last5"))
    if hp is None or ap is None:
        return 0, None
    return _result_vote(hp - ap, FORM_POINTS_GAP, claim), f"L5 pts {hp:.0f} v {ap:.0f}"


def _real_xg(side: Any) -> tuple[float, float] | None:
    """(xgf, xga) when this side is real xG, else None.

    [2026-10-03 R2] The provenance test is the shared ``xg_source`` predicate
    (same one doctrine/gates_protocol/analyst/the lambda ensemble use), not a
    local copy of the exclusion tuple. This function keeps its own return
    contract: a PAIR, and it needs BOTH legs present.
    """
    if not isinstance(side, dict) or is_proxy_xg_side(side):
        return None
    f, a = _num(side.get("xgf")), _num(side.get("xga"))
    return (f, a) if f is not None and a is not None else None


def _b_xg(ev: dict, claim: dict) -> tuple[int, str | None]:
    xg = ev.get("xg") or {}
    h, a = _real_xg(xg.get("home")), _real_xg(xg.get("away"))
    if h is None or a is None:
        return 0, None
    if claim["kind"] == "result":
        return _result_vote((h[0] - h[1]) - (a[0] - a[1]), XG_NET_GAP, claim), f"xG net {h[0] - h[1]:+.2f} v {a[0] - a[1]:+.2f}"
    if claim["kind"] == "goals":
        tot = ((h[0] + a[1]) + (a[0] + h[1])) / 2
        return _over_vote(tot, claim, mu=_mu_ref(ev)), f"xG total {tot:.2f}"
    return _btts_vote(min(h[0], a[0]), 1.1, 0.8, claim), f"min xGF {min(h[0], a[0]):.2f}"


def _venue_rows(ev: dict, team: str, venue: str | None) -> list[tuple[float, float]]:
    rmd = (ev.get("stats") or {}).get("recentMatchDetails") or {}
    out = []
    for m in rmd.get(team) or []:
        if venue and _norm(m.get("venue")) != venue:
            continue
        g, c = _num(m.get("gf")), _num(m.get("ga"))
        if g is not None and c is not None:
            out.append((g, c))
    return out


def _avg(rows: list[tuple[float, float]], i: int) -> float:
    return sum(r[i] for r in rows) / len(rows)


def _b_venue(ev: dict, claim: dict) -> tuple[int, str | None]:
    h, a = _venue_rows(ev, "home", "home"), _venue_rows(ev, "away", "away")
    if len(h) < VENUE_MIN_N or len(a) < VENUE_MIN_N:
        return 0, None
    if claim["kind"] == "result":
        net = (_avg(h, 0) - _avg(h, 1)) - (_avg(a, 0) - _avg(a, 1))
        return _result_vote(net, VENUE_NET_GAP, claim), f"venue net {net:+.2f} (n={len(h)}/{len(a)})"
    if claim["kind"] == "goals":
        tot = ((_avg(h, 0) + _avg(a, 1)) + (_avg(a, 0) + _avg(h, 1))) / 2
        return _over_vote(tot, claim, mu=_mu_ref(ev)), f"venue total {tot:.2f}"
    both = min(_avg(h, 0), _avg(a, 0))
    return _btts_vote(both, 1.2, 0.8, claim), f"venue min GF {both:.2f}"


def _b_recent(ev: dict, claim: dict) -> tuple[int, str | None]:
    h, a = _venue_rows(ev, "home", None), _venue_rows(ev, "away", None)
    if len(h) < RECENT_MIN_N or len(a) < RECENT_MIN_N:
        return 0, None
    if claim["kind"] == "result":
        net = (_avg(h, 0) - _avg(h, 1)) - (_avg(a, 0) - _avg(a, 1))
        return _result_vote(net, RECENT_NET_GAP, claim), f"recent net {net:+.2f}"
    if claim["kind"] == "goals":
        tot = _mean([_avg(h, 0) + _avg(h, 1), _avg(a, 0) + _avg(a, 1)])
        return _over_vote(tot, claim, mu=_mu_ref(ev)), f"recent total {tot:.2f}"
    rate = _mean([sum(1 for g, c in rows if g >= 1 and c >= 1) / len(rows) for rows in (h, a)])
    return _btts_vote(rate, 0.65, 0.35, claim), f"recent btts {rate:.0%}"


def _neg_availability(rows: list[dict]) -> int:
    n = 0
    for r in rows or []:
        cat = _norm(r.get("category"))
        if cat in ("injury", "suspension", "availability") and \
                _norm(r.get("polarity")) == "negative" and r.get("verified") is not False:
            n += 1
    return n


def _b_news(ev: dict, claim: dict) -> tuple[int, str | None]:
    if claim["kind"] != "result":
        return 0, None  # key-player absence cuts both ways for totals / BTTS
    news = ev.get("newsIntel") or {}
    hn, an = _neg_availability(news.get("home")), _neg_availability(news.get("away"))
    if hn + an == 0:
        return 0, None
    # more away absences => favours home, so advantage = away_neg - home_neg
    return _result_vote(float(an - hn), float(NEWS_NEG_GAP), claim), f"neg availability H{hn}/A{an}"


def _b_doctrine(ev: dict, claim: dict, lam_h=None, lam_a=None, lam_dc_h=None) -> tuple[int, str | None]:
    """[2026-10-04] The BTB doctrine layer's block vote.

    `doctrine_votes` has existed since P3 with a docstring promising "ONE block
    vote for evidence.py's tally (`doctrine` block)" — and the block was never
    added to `BLOCKS`, so the function had zero production callers. It is called
    from exactly one place now, which is the one it was written for.

    ABSTAINS BY DESIGN, and that is not a stub. Of the layer's five signals only
    the A5 residual is directional; competition reliability, forecastability,
    model disagreement and market dispersion describe HOW MUCH to trust a
    fixture, not WHICH WAY it goes, so they return `supports=None` and surface
    through `cautions` / `consensus_adj` instead of as free +1 votes. With no
    lambdas supplied the residual is neutral too, and the block votes 0 — an
    honest "no opinion", recorded as observed=None, not a fabricated zero read as
    a real abstention elsewhere.

    It abstains on EVERY claim kind, the A5 residual included. The residual is
    mean last-5 goals-for minus lambda: its DIRECTION comes from the same last-5
    rows `_b_recent` and `_b_venue` already vote on, and the lambda only sets the
    threshold. A doctrine vote therefore counted one observation a third time —
    on goals it lifted the 10-02 golden board from 24 to 26 rows, and on BTTS Yes
    (venue +1, recent +1, doctrine +1) it could turn a C'=2 value pick into a
    C'=3 banker. The layer's cautions stay visible in ``observed``; they never
    vote. The block is kept in `BLOCKS` so the tally records that the doctrine
    layer was consulted and what it cautioned.

    Returns ``(0, observed)``.
    """
    from .doctrine import doctrine_votes

    if claim.get("kind") not in ("result", "goals", "btts"):
        # doctrine_votes raises on anything else.
        return 0, None
    try:
        v = doctrine_votes(ev, claim, lam_h, lam_a, lam_dc_h)
    except (TypeError, ValueError, ZeroDivisionError, KeyError):
        return 0, None
    if v["cautions"]:
        return 0, f"doctrine cautions: {','.join(v['cautions'])}"
    return 0, None


_BLOCK_FNS = {"ou": _b_ou, "h2h": _b_h2h, "standings": _b_standings, "form": _b_form,
              "xg": _b_xg, "venue": _b_venue, "recent": _b_recent, "news": _b_news,
              "doctrine": _b_doctrine}


# --- public API ---------------------------------------------------------------------
def score_candidate(ev: dict, claim: dict, *, lam_h=None, lam_a=None, lam_dc_h=None) -> dict:
    """Vote every block on `claim`. Returns the tally AND ``greenFlagScore`` in
    one object, so nothing downstream can rank before it exists (the TS stamped
    it AFTER the re-ranks that read it, so they always saw 0).

    [2026-10-04] `lam_h`/`lam_a`/`lam_dc_h` are the fixture's blended and
    pure-Dixon-Coles lambdas, threaded through for the doctrine block's A5
    residual and A12 disagreement. Optional, and the doctrine block abstains
    without them, so every existing caller keeps its current tally.
    """
    votes = []
    for name in BLOCKS:
        if name == "doctrine":
            v, obs = _b_doctrine(ev, claim, lam_h, lam_a, lam_dc_h)
        else:
            v, obs = _BLOCK_FNS[name](ev, claim)
        votes.append({"block": name, "vote": v, "dir": claim.get("side"), "observed": obs})
    c = sum(1 for x in votes if x["vote"] > 0)
    x = sum(1 for x in votes if x["vote"] < 0)
    return {"claim": claim, "c": c, "x": x, "greenFlagScore": c - x, "blocks": votes}


def meets_corroboration(track: str, c: int) -> bool:
    """Value needs C' >= 2, Banker C' >= 3 (owner rule 7)."""
    return c >= {"value": 2, "banker": 3}[track]


def contradiction_veto(c: int, x: int) -> bool:
    """`tally_contradiction`: X' >= 2 or X' > C'."""
    return x >= 2 or x > c


def rank_multiplier(c: int, x: int) -> float:
    """EV_ship * (1 + 0.05*C' - 0.05*X')."""
    return 1.0 + 0.05 * c - 0.05 * x


def supported_tier_eligible(c: int, x: int) -> bool:
    """§4.3a: C' >= 5 and X' = 0 (the caller still checks every non-value gate)."""
    return c >= 5 and x == 0
