"""Per-player shots / shots-on-target model for the stats-v1 PLAYER_SHOTS story (pure: no I/O, nothing raises).

Market: SportyBet "Player shots" (776) / "Player shots on goal" (777), outcomes "<Name> (<Team>) <N>+" (at least N),
specifier "variant=pre:playerprops:<event>:<player>". Count ~ Poisson(mu):

    mu = shrunk per-90 rate x expected minutes / 90 x opponent factor

* per-90 rate: the player's season shots (or SoT) per 90 from the pre-match rates the engine attaches to the
  features row (row["player_rates"], tools/fetch_player_rates.py: sidecar events carry no per-player shots data),
  lightly shrunk toward the mean of the same team's listed players with K = SHRINK_NINETIES full matches of weight
  (a player with few minutes leans on his team, a regular barely moves).
* expected minutes: season minutes / the team's matches played (what he actually gets per team match, availability
  and rotation included), capped at 90. No minutes or no team matches -> unpriced, never guessed.
* opponent factor: opponent venue shots (or SoT) conceded / league average, shrunk by cs.SHRINK_N, clamped to
  OPP_CLAMP. Missing -> 1.0.
* an announced lineup that omits the player, a did-not-play or "out" injury entry -> unpriced.

Public: parse_outcome, match_player, side_of_team, price_player(leg-book, ctx, stat) -> ((p_win, 0.0), None) | (None,
reason), story_signal_values(ctx, shots_stat).
"""
from __future__ import annotations

import math
import re
import unicodedata

SHRINK_NINETIES = 2.0        # prior weight in full 90s of minutes
MIN_NINETIES = 3.0           # fewer 90s of season minutes than this = unpriced
OPP_CLAMP = (0.80, 1.25)
TYPICAL_TOP_SHOTS_P90 = 3.0  # a front-line attacker's shots per 90: PLAYER_SHOTS "top_shots" signal = best / this
STAT_KEY = {"shots": "shots_p90", "sot": "sot_p90"}
_OUT_RX = re.compile(r"^(?P<name>.+?)\s*\((?P<team>[^()]*)\)\s*(?P<n>\d+)\+\s*$")


def _fold(s):
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()


def tokens(name):
    """Lower-case ascii tokens of a name; 'Surname, First' and 'First Surname' give the same set."""
    return {t for t in re.split(r"[^a-z0-9]+", _fold(name)) if t}


def _covers(a, b):
    """Every token of the smaller set appears in the larger, a single letter standing for a name it starts."""
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    if not small:
        return False
    full = 0
    for t in small:
        if t in big:
            full += len(t) > 1
        elif len(t) == 1 and any(u.startswith(t) for u in big):
            continue
        else:
            return False
    return full >= 1


def parse_outcome(desc):
    """(name, team, n) of '<Name> (<Team>) <N>+', else None."""
    m = _OUT_RX.match(str(desc or "").strip())
    return (m.group("name").strip(), m.group("team").strip(), int(m.group("n"))) if m else None


def side_of_team(team, home, away):
    """'home' / 'away' when the team name is (inside) one side's name, else None."""
    t, h, a = _fold(team).strip(), _fold(home).strip(), _fold(away).strip()
    ih = bool(t) and (t == h or t in h or h in t)
    ia = bool(t) and (t == a or t in a or a in t)
    return "home" if ih and not ia else "away" if ia and not ih else None


def match_player(name, side, players):
    """(record, None) for the one rates record the outcome's name matches (same side preferred), else (None, reason)."""
    want = tokens(name)
    hits = [p for p in players or [] if _covers(want, tokens(p.get("name")))]
    if side:
        same = [p for p in hits if p.get("side") in (side, None)]
        hits = same or hits
    if not hits:
        return None, f"unknown player {name!r}: no per-90 rates"
    if len({frozenset(tokens(p.get("name"))) for p in hits}) > 1:
        return None, f"ambiguous player {name!r}: {len(hits)} rates records"
    return hits[0], None


def _blocked(name, side, ctx):
    """Why the player is not expected to play (announced lineup without him, did-not-play, injured out), else None."""
    want = tokens(name)
    for p in (ctx.get("out") or {}).get(side or "", []) + (ctx.get("out") or {}).get("", []):
        if _covers(want, tokens(p)):
            return "ruled out: injured / did not play"
    xi = (ctx.get("lineup") or {}).get(side or "")
    if xi and len(xi) >= 11 and not any(_covers(want, tokens(p)) for p in xi):
        return "not in the announced squad"
    return None


def expected_minutes(rec):
    """(minutes per team match capped at 90, total 90s) or (None, reason)."""
    mins, matches = rec.get("minutes"), rec.get("matches")
    if not isinstance(mins, (int, float)) or not isinstance(matches, (int, float)) or mins <= 0 or matches <= 0:
        return None, "unknown expected minutes (no season minutes / team matches)"
    if mins / 90.0 < MIN_NINETIES:
        return None, f"too few minutes ({mins / 90.0:.1f} x 90 < {MIN_NINETIES:g})"
    return min(90.0, mins / matches), mins / 90.0


def team_mean(players, side, key):
    xs = [p[key] for p in players or [] if p.get("side") == side and isinstance(p.get(key), (int, float))]
    return sum(xs) / len(xs) if len(xs) >= 3 else None


def player_mean(rec, stat, ctx, side):
    """(mu, detail) or (None, reason): Poisson mean of the player's count for the match."""
    key = STAT_KEY[stat]
    rate = rec.get(key)
    if not isinstance(rate, (int, float)) or rate < 0:
        return None, f"no {stat} per 90 for {rec.get('name')!r}"
    mins, n90 = expected_minutes(rec)
    if mins is None:
        return None, n90
    prior = team_mean(ctx.get("players"), side, key)
    if prior is not None:
        rate = (rate * n90 + prior * SHRINK_NINETIES) / (n90 + SHRINK_NINETIES)
    f = ((ctx.get("opp") or {}).get(side or "") or {}).get(stat) or 1.0
    return rate * mins / 90.0 * f, {"rate": rate, "minutes": mins, "opp": f}


def poisson_sf(n, mu):
    """P(X >= n) for X ~ Poisson(mu)."""
    if n <= 0:
        return 1.0
    mu = max(float(mu), 1e-9)
    term = cdf = math.exp(-mu)
    for k in range(1, n):
        term *= mu / k
        cdf += term
    return max(0.0, 1.0 - cdf)


def price_player(book, ctx, stat, detail=None):
    """((p_win, 0.0), None) for an 'N+' outcome of a player-shots market, or (None, reason). A push is impossible.
    `detail` (a dict) receives the inputs of a priced leg for its evidence line."""
    po = parse_outcome(book.get("selection_desc"))
    if po is None:
        return None, f"unparseable player outcome {book.get('selection_desc')!r}"
    name, team, n = po
    if not ctx.get("players"):
        return None, ctx.get("players_reason") or "no per-player rates for this fixture"
    side = side_of_team(team, ctx.get("home"), ctx.get("away"))
    why = _blocked(name, side, ctx)
    if why:
        return None, why
    rec, why = match_player(name, side, ctx["players"])
    if rec is None:
        return None, why
    mu, det = player_mean(rec, stat, ctx, rec.get("side") or side)
    if mu is None:
        return None, det
    if detail is not None:
        detail.update(det, player=name, stat=stat, n=n, mu=mu)
    return (poisson_sf(n, mu), 0.0), None


def story_signal_values(ctx, stat="shots"):
    """{signal: ratio} of the PLAYER_SHOTS story (empty when no usable player): top_shots = the best listed attacker's
    shots per 90 over TYPICAL_TOP_SHOTS_P90, minutes = 1 + 0.5 x his expected minutes / 90, opp_conceded = the mean
    opponent shots-conceded ratio. One-directional (>= 1): a weak value gives no edge, it never scores as 'strong'."""
    best = None
    for p in ctx.get("players") or []:
        r = p.get("shots_p90")
        mins, _ = expected_minutes(p)
        if mins is not None and isinstance(r, (int, float)) and (best is None or r > best[0]):
            best = (r, mins)
    if best is None:
        return {}
    opp = [v.get(stat) for v in (ctx.get("opp") or {}).values() if v.get(stat)]
    out = {"top_shots": max(best[0] / TYPICAL_TOP_SHOTS_P90, 1.0), "minutes": 1.0 + 0.5 * min(best[1] / 90.0, 1.0)}
    if opp:
        out["opp_conceded"] = max(sum(opp) / len(opp), 1.0)
    return out
