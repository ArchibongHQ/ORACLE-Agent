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

from typing import Any

# --- tunables (all reviewed against the sidecar's units) -------------------
OU_RATE_EDGE = 0.10          # over25 rate must clear 0.5 +/- this to vote
GOALS_MARGIN = 0.30          # expected total must clear the line by this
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


def _over_vote(total: float | None, claim: dict, margin: float = GOALS_MARGIN) -> int:
    if total is None:
        return 0
    over = claim["side"] == "over"
    diff = total - claim["line"]
    return _signed(diff if over else -diff, margin, True)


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
    key = {1.5: "over15_pct", 2.5: "over25_pct", 3.5: "over35_pct"}.get(claim["line"])
    if key is None:
        return 0, None
    rate = _mean([_num((ou.get("home") or {}).get(key)), _num((ou.get("away") or {}).get(key))])
    if rate is None:
        return 0, None
    over = claim["side"] == "over"
    d = rate - 0.5
    return _signed(d if over else -d, OU_RATE_EDGE, True), f"{key} {rate:.0%}"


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
        return _over_vote(sum(h + a for _, h, a in rows) / n, claim), f"avg {sum(h + a for _, h, a in rows) / n:.2f} (n={n})"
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
        return _over_vote(tot, claim), f"table total {tot:.2f}"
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
    if not isinstance(side, dict):
        return None
    if str(side.get("src") or "").lower().startswith(("gismo-proxy", "proxy")):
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
        return _over_vote(tot, claim), f"xG total {tot:.2f}"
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
        return _over_vote(tot, claim), f"venue total {tot:.2f}"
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
        return _over_vote(tot, claim), f"recent total {tot:.2f}"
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

    GOALS claims abstain too. The A5 goals residual is mean last-5 goals-for
    minus lambda — the same last-5 rows `_b_recent` and `_b_venue` already turn
    into a goals vote — so a doctrine goals vote counted one observation three
    times (it lifted Supported Over-1.5 on the 10-02 golden day from 24 to 26
    rows). Side and BTTS residual votes stay: there the residual is a lambda-
    relative read the form/recent blocks do not make.

    Returns the block's `vote` as +1 / -1 / 0 so it counts once in `c` or `x`,
    matching the one-vote-per-block convention every other block here follows.
    """
    from .doctrine import doctrine_votes

    kind = claim.get("kind")
    if kind not in ("result", "btts"):
        # Goals: correlated with recent/venue (above). Anything else:
        # doctrine_votes raises; a block that cannot judge a claim abstains
        # rather than throwing inside a candidate build.
        return 0, None
    try:
        v = doctrine_votes(ev, claim, lam_h, lam_a, lam_dc_h)
    except (TypeError, ValueError, ZeroDivisionError, KeyError):
        return 0, None
    vote = int(v["vote"])
    obs = None
    if vote != 0:
        obs = f"doctrine residual {v['n_true']}/{v['n_false']}"
    elif v["cautions"]:
        obs = f"doctrine cautions: {','.join(v['cautions'])}"
    return vote, obs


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
