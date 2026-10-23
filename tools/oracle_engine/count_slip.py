"""§23.13 (2026-10-18.1, PR D WS9-C; owner activation 2026-10-21) count pricers.

Plain English: corner extras (total and team corner Unders, corner handicap,
corners 1X2, 1H corners) and the match specials (bookings, offsides, fouls,
shots, shots on target, booking points) are COUNTS, not scorelines, so the
Dixon-Coles goal grid cannot price them. Each side gets a Poisson-style rate
(``lambda``) shrunk toward the league mean, and the count distribution around
that rate is negative-binomial (see ``specials.py``). Each candidate's
``track`` comes from the contract's longest-prefix market status; the owner
activated the mapped/built families on 2026-10-21, so they now enter the live
pool (a family flipped back to shadow still cannot join a real slip, WS9-F).

Votes: the corner extras reuse the corner groups and the same per-group
Over/Under votes as the live corner Overs (``corners_slip.corner_groups``);
the specials vote on two data groups, ``Season`` (the season per-team averages
in ``stats.possessionValue``) and ``Recent5`` (the per-match averages in
``stats.specialsRecent``), each priced independently and shrunk toward the
league mean.

Normative source: ``docs/method/ORACLE_METHOD.md`` §23.13 and
``contract/method_params.json`` (``specials``, ``markets``, ``corners.slip``).
The verifier mirrors this file op for op (D20).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

from . import corners_slip as CS
from . import market_scorer as MS
from . import slate_calibration as SC
from . import specials as SP
from .directive import METHOD_PARAMS
from .source_families import num

#: The repository root (``tools/oracle_engine/count_slip.py`` -> repo).
ROOT = Path(__file__).resolve().parents[2]

_P = METHOD_PARAMS
_CS = _P["corners"]["slip"]
_FL, _G = _P["flags"], _P["gates"]

#: Legacy module default. Candidate track is now stamped per market from
#: ``market_scorer.market_track`` (live after the 2026-10-21 activation).
TRACK = "live"
#: The specials vote groups (§23.13): the season per-team averages and the
#: last-10 per-match averages from ``match_details``.
GROUPS = ("Season", "Recent5")
#: Corner extras reuse the live corner groups.
CORNER_GROUPS = CS.GROUPS

#: Count statistics that are priceable. ``recent`` = the ``specialsRecent``
#: per-match keys, ``season`` = the ``possessionValue`` per-team keys (summed).
_STAT_SRC: dict[str, dict] = {
    "corners":    dict(recent=("corners",), season=("corners_avg",)),
    "corners_1h": dict(recent=("corners_1h",), season=()),
    "cards":      dict(recent=("cards",), season=("yellow_cards_avg", "red_cards_avg")),
    "cards_1h":   dict(recent=("cards_1h",), season=()),
    "offsides":   dict(recent=("offsides",), season=("offsides_avg",)),
    "fouls":      dict(recent=("fouls",), season=()),
    "shots":      dict(recent=("shots",),
                       season=("shots_on_target_avg", "shots_off_target_avg", "shots_blocked_avg")),
    "sot":        dict(recent=("sot",), season=("shots_on_target_avg",)),
    "yellow":     dict(recent=("yellow",), season=("yellow_cards_avg",)),
    "red":        dict(recent=("red",), season=("red_cards_avg",)),
}

#: §23.13 the feed names of each count book. Several spellings are listed per
#: book because SportyBet's catalogue and its live feed differ ("Shots on
#: Target Over/Under" vs "Shots On Target Over/Under", "Offsides Over/Under"
#: vs "Home Offsides Over/Under"). Only names the fixture's book actually
#: carries are ever priced, so extra spellings are free.
#: The `x12` names are the most-count three-way books (WS9-B: offsides 1X2,
#: shots / SOT 1X2, plus the bookings/fouls equivalents the feed carries).
_X12_BOOKS: dict[str, tuple[str, ...]] = {
    "shots": ("Shots 1X2",),
    "sot": ("Shots on Target 1X2", "Shots On Target 1X2"),
    "offsides": ("Offsides 1X2",),
    "cards": ("Bookings 1X2",),
    "fouls": ("Fouls 1X2",),
}
_BOOKS: dict[str, dict[str, tuple[str, ...]]] = {
    "corners": dict(total=("Corners - Over/Under",),
                    home=("Home Team Total Corners",),
                    away=("Away Team Total Corners",)),
    "corners_1h": dict(total=("1st Half Corners - Over/Under", "1st Half - Total Corners"),
                       home=("1st Half - Home Total Corners", "1st Half Home Team Corners",
                             "1st Half - Home Team Total Corners"),
                       away=("1st Half - Away Total Corners", "1st Half Away Team Corners",
                             "1st Half - Away Team Total Corners")),
    "cards": dict(total=("Bookings - Over/Under", "Bookings Over/Under"),
                  home=("Home Team Total Bookings",),
                  away=("Away Team Total Bookings",)),
    "cards_1h": dict(total=("1st Half Bookings - Over/Under", "1st Half - Total Bookings"),
                     home=("1st Half - Home Total Bookings",),
                     away=("1st Half - Away Total Bookings",)),
    "offsides": dict(total=("Offsides Over/Under", "Offsides - Over/Under"),
                     home=("Home Offsides Over/Under", "Home Team Offsides Over/Under"),
                     away=("Away Offsides Over/Under", "Away Team Offsides Over/Under")),
    "fouls": dict(total=("Fouls Over/Under", "Fouls - Over/Under"),
                  home=("Home Team Fouls Over/Under",),
                  away=("Away Team Fouls Over/Under",)),
    "shots": dict(total=("Shots Over/Under", "Shots - Over/Under"),
                  home=("Home Team Shots Over/Under",),
                  away=("Away Team Shots Over/Under",)),
    "sot": dict(total=("Shots on Target Over/Under", "Shots On Target Over/Under",
                       "Shots on Target - Over/Under"),
                home=("Home Team Shots on Target Over/Under", "Home Team Shots on Target O/U"),
                away=("Away Team Shots on Target Over/Under", "Away Team Shots on Target O/U")),
    "points": dict(total=("Total Booking Points", "Booking Points - Over/Under",
                          "Booking Points Over/Under"), home=(), away=()),
}

#: Booking points per card colour (the feed's own convention).
POINTS_YELLOW = 10.0
POINTS_RED = 25.0

#: Corner-extras id families. The contract ``markets`` keys are these, matched
#: longest-prefix, so every line of a family shares one rollout status.
CORNER_ID = dict(t_u="cor_t_u", h_u="cor_h_u", a_u="cor_a_u", hcp="cor_hcp",
                 x12="cor_1x2", t1h_o="cor_1h_t_o", t1h_u="cor_1h_t_u",
                 h1h="cor_1h_h", a1h="cor_1h_a", hcp1h="cor_1h_hcp", x121h="cor_1h_1x2")

_HCP_NAMES = ("Corner Handicap",)
_HCP1H_NAMES = ("1st Half - Corner Handicap",)
_X12_NAMES = ("Corners 1X2", "Corner 1X2")
_X121H_NAMES = ("1st Half - Corner 1X2",)

#: The specials Over/Under stats (corners are handled by ``_corner_extras``).
_OU_STATS = ("cards", "cards_1h", "offsides", "fouls", "shots", "sot")

_CONV_KMAX = 80


# ── reading the sidecar ──────────────────────────────────────────────────────
def _sr(ev: dict) -> dict:
    return ((ev.get("stats") or {}).get("specialsRecent") or {})


def _sr_val(ev: dict, side: str, which: str, key: str):
    return num(((_sr(ev).get(side) or {}).get(which) or {}).get(key))


def _sr_n(ev: dict, side: str) -> float:
    v = (_sr(ev).get(side) or {}).get("n")
    return float(v) if isinstance(v, (int, float)) and v else 0.0


def _season_val(ev: dict, side: str, key: str):
    pv = ((ev.get("stats") or {}).get("possessionValue") or {}).get(side) or {}
    return num(pv.get(key))


def _sum_keys(vals) -> float | None:
    got = [v for v in vals if v is not None]
    return sum(got) if got else None


def _src_get(ev, stat, side, group, which):
    """One side's own ``for``/``against`` value for a stat and data group.

    ``Recent5`` reads ``stats.specialsRecent.<side>.<which>``; ``Season`` reads
    the season per-team average (which carries no for/against split, so the
    same value answers both — the documented proxy)."""
    src = _STAT_SRC.get(stat) or {}
    if group == "Recent5":
        return _sum_keys([_sr_val(ev, side, which, k) for k in (src.get("recent") or ())])
    keys = src.get("season") or ()
    if not keys:
        return None
    return _sum_keys([_season_val(ev, side, k) for k in keys])


def _group_n(ev, side, group):
    return _sr_n(ev, side) if group == "Recent5" else (_season_val(ev, side, "matches") or 0.0)


#: §23.13 the league baseline each stat needs, and the divisor that turns the
#: per-MATCH league average into a per-TEAM rate (a 1H stat divides by four:
#: half the match, split between two teams). Owner rule (close-out WP-3.5): a
#: missing league baseline is NOT-APPLICABLE, never a silent fallback to the two
#: teams' own recent averages.
_LEAGUE_KEY: dict[str, str] = {
    "corners": "corners_avg", "corners_1h": "corners_avg",
    "cards": "cards_avg", "cards_1h": "cards_avg",
    "offsides": "offsides_avg", "fouls": "fouls_avg",
    "shots": "shots_avg", "sot": "sot_avg",
    "yellow": "yellow_avg", "red": "red_avg",
}
_LEAGUE_DIV: dict[str, float] = {
    "corners": 2.0, "corners_1h": 4.0, "cards": 2.0, "cards_1h": 4.0,
    "offsides": 2.0, "fouls": 2.0, "shots": 2.0, "sot": 2.0, "yellow": 2.0, "red": 2.0,
}

#: The lake referee store is OPT-IN: without this env var the engine prices only
#: from the sidecar's own referee block, so the same sidecar yields the same board
#: on every machine. When set, the path and its sha256 are stamped in the method
#: file (``referee_store_sha256``) so a run is reproducible.
REFEREE_STORE_ENV = "ORACLE_REFEREE_STORE"
_STORE: dict | None = None
_STORE_SHA: str | None = None


def referee_store_sha256() -> str | None:
    """sha256 of the opt-in referee store last read, or None when not used."""
    return _STORE_SHA


def _referee_store() -> dict:
    """The opt-in lake store, read once per process; empty when unset/unreadable."""
    global _STORE, _STORE_SHA
    if _STORE is not None:
        return _STORE
    _STORE = {}
    raw_path = os.environ.get(REFEREE_STORE_ENV)
    if not raw_path:
        return _STORE
    try:
        import hashlib
        raw = Path(raw_path).read_bytes()
        loaded = json.loads(raw.decode("utf-8"))
        if isinstance(loaded, dict):
            _STORE = loaded
            _STORE_SHA = hashlib.sha256(raw).hexdigest()
    except Exception:  # noqa: BLE001 - a missing/unreadable store is not fatal
        _STORE = {}
    return _STORE


def _league_mean(ev: dict, stat: str) -> float | None:
    """Per-TEAM league mean of ``stat`` (the shrink prior), or None.

    ``stats.league.corners_avg`` / ``cards_avg`` are per-MATCH, so halved for
    a per-team rate (a quarter for the 1H corner total, half of the match
    total spread over two teams). Every other count stat has its own league
    key (``offsides_avg``, ``fouls_avg``, ``shots_avg``, ``sot_avg``,
    ``yellow_avg``, ``red_avg``) written by the scraper. When the key is
    absent the stat is not-applicable: the old fallback to the four
    ``specialsRecent`` values pretended league evidence that did not exist.
    """
    lg = (ev.get("stats") or {}).get("league") or {}
    if stat in ("corners", "corners_1h"):
        v = num(lg.get("corners_avg"))
    elif stat in ("cards", "cards_1h"):
        v = num(lg.get("cards_avg"))
    elif stat == "offsides":
        v = num(lg.get("offsides_avg"))
    elif stat == "fouls":
        v = num(lg.get("fouls_avg"))
    elif stat == "shots":
        v = num(lg.get("shots_avg"))
    elif stat == "sot":
        v = num(lg.get("sot_avg"))
    elif stat == "yellow":
        v = num(lg.get("yellow_avg"))
    elif stat == "red":
        v = num(lg.get("red_avg"))
    else:
        return None
    if not v:
        return None
    return v / _LEAGUE_DIV.get(stat, 2.0)


def league_reason(ev: dict, stat: str) -> str | None:
    """Why ``stat`` is not-applicable, or None when its league baseline exists."""
    key = _LEAGUE_KEY.get(stat)
    if not key:
        return f"{stat}: no league baseline key is defined for this stat"
    if not num(((ev.get("stats") or {}).get("league") or {}).get(key)):
        return f"{stat}: stats.league.{key} is missing from this sidecar"
    return None


def _referee_rate(ev: dict) -> tuple[float | None, int]:
    """``(cards per match, matches)`` of the fixture's referee, or (None, 0).

    Reads the sidecar's own ``referee`` block when it carries a computed rate
    (``cardsRate`` / ``rate`` plus ``matches`` / ``n``); else the lake store
    ``compute_referee_cards.py`` writes
    (``.tmp/oracle-store/referee_cards.json``, keyed ``league|normalised``).
    Absent everywhere → no referee blend (``cards_lambda`` then returns the
    team-only rate)."""
    ref = ev.get("referee")
    name = None
    if isinstance(ref, dict):
        rate = num(ref.get("cardsRate"))
        if rate is None:
            rate = num(ref.get("rate"))
        n = ref.get("matches", ref.get("n"))
        if rate is not None and isinstance(n, (int, float)) and n:
            return float(rate), int(n)
        name = ref.get("name")
    elif isinstance(ref, str):
        name = ref
    league = ev.get("league")
    if not name or not league:
        return None, 0
    store = _referee_store()
    entry = store.get(f"{league}|{_normalise_referee(str(name))}") if isinstance(store, dict) else None
    if not isinstance(entry, dict):
        return None, 0
    try:
        return float(entry["shrunkRate"]), int(entry.get("n") or 0)
    except (KeyError, TypeError, ValueError):
        return None, 0


def _normalise_referee(raw: str) -> str:
    """The same normalisation as ``compute_referee_cards.normalise_referee``:
    lowercase, non-alphanumerics to spaces, whitespace collapsed."""
    return " ".join("".join(ch if ch.isalnum() else " " for ch in str(raw or "").lower()).split())


def _lam_one(ev: dict, stat: str, side: str, group: str) -> float | None:
    """``lambda`` for one side from one data group, or None when unusable.

    ``count_lambda`` shrinks ``for_side x against_opp / league_mean`` toward
    the league mean, with ``n`` the sample behind the side's own rate."""
    mu = _league_mean(ev, stat)
    if mu is None:
        return None
    opp = "away" if side == "home" else "home"
    f = _src_get(ev, stat, side, group, "for")
    a = _src_get(ev, stat, opp, group, "against")
    if f is None and a is None:
        return None
    return SP.count_lambda(f, a, mu, _group_n(ev, side, group))


def _stat_groups(ev: dict, stat: str) -> dict:
    """``{group: {"total": lt, "home": lh, "away": la}}`` for a specials stat.

    Cards blend the referee rate at ``specials.cards_referee_weight`` when the
    referee clears ``specials.cards_referee_min_matches``."""
    mu = _league_mean(ev, stat)
    if mu is None:
        return {}
    rr, rn = _referee_rate(ev)
    cards = stat in ("cards", "cards_1h")
    out: dict[str, dict] = {}
    for g in GROUPS:
        fh, ah = _src_get(ev, stat, "home", g, "for"), _src_get(ev, stat, "away", g, "against")
        fa, aa = _src_get(ev, stat, "away", g, "for"), _src_get(ev, stat, "home", g, "against")
        if fh is None and ah is None:
            continue
        if cards and rn:
            half = stat == "cards_1h"  # [2026-10-18 audit] 1H: referee full-match rate /4
            lh = SP.cards_lambda(fh, ah, mu, _group_n(ev, "home", g), rr, rn, half=half)
            la = SP.cards_lambda(fa, aa, mu, _group_n(ev, "away", g), rr, rn, half=half)
        else:
            lh = SP.count_lambda(fh, ah, mu, _group_n(ev, "home", g))
            la = SP.count_lambda(fa, aa, mu, _group_n(ev, "away", g))
        out[g] = dict(total=lh + la, home=lh, away=la)
    return out


def _points_groups(ev: dict) -> dict:
    """Booking points (10 x yellow + 25 x red) per group, or ``{}``."""
    out: dict[str, dict] = {}
    for g in GROUPS:
        yh, ya = _lam_one(ev, "yellow", "home", g), _lam_one(ev, "yellow", "away", g)
        rh, ra = _lam_one(ev, "red", "home", g), _lam_one(ev, "red", "away", g)
        if None in (yh, ya) and None in (rh, ra):
            continue
        yh, ya = (yh or 0.0), (ya or 0.0)
        rh, ra = (rh or 0.0), (ra or 0.0)
        lh = yh * POINTS_YELLOW + rh * POINTS_RED
        la = ya * POINTS_YELLOW + ra * POINTS_RED
        out[g] = dict(total=lh + la, home=lh, away=la)
    return out


def _vote(p: float, fair: float) -> str:
    if p >= fair + _FL["green_margin"]:
        return "green"
    if p <= fair - _FL["oppose_margin"]:
        return "opposing"
    return "neutral"


def _spec_float(spec, prefix: str):
    s = str(spec or "")
    return num(s[len(prefix):]) if s.startswith(prefix) else None


def _book_index(am: dict) -> dict:
    """``{name: [(spec, outcomes)]}`` from the fixture's market book."""
    idx: dict[str, list] = {}
    for (name, spec), outs in am.items():
        idx.setdefault(name, []).append((spec, outs))
    return idx


# ── candidate construction ───────────────────────────────────────────────────
def _assemble(mid: str, name: str, spec: str, sel: str, odds: float, fair: float,
              fair_prop: float, per: dict, push: float, line: float, side: str,
              ab: tuple[float, float], w_c: float | None, weights: dict | None,
              benter: dict | None) -> dict:
    """One count candidate from a completed ``per`` group vote map (votes taken
    against ``fair``)."""
    weights = weights or {}
    if len(per) == 1:
        p_raw = next(iter(per.values()))["p_raw"]
    else:
        wsum = sum(weights.get(g, 1.0) for g in per)
        p_raw = sum(per[g]["p_raw"] * weights.get(g, 1.0) for g in per) / wsum
    p_vote = SC.recal(p_raw, ab)
    p_val = SC.shrink_to_market(p_raw, fair, w_c) if w_c is not None else p_vote
    groups = {g: v["vote"] for g, v in per.items()}
    green = [g for g in per if groups[g] == "green"]
    c = dict(market_id=mid, cat=name, side=sel, type_key=f"{name} {sel}", cap_type=f"{name}|{spec}",
             market_name=name, specifier=spec, selection_desc=sel,
             book_as=dict(market_name=name, specifier=spec, selection_desc=sel, odds=odds),
             odds=odds, fair=fair, fair_prop=fair_prop, p_raw=p_raw, p_vote=p_vote, p=p_val,
             g=p_vote - fair, ev=_push_aware_ev(p_val, push, odds), per_group=per, groups=groups,
             green_groups=green, opposing_groups=[g for g in per if groups[g] == "opposing"],
             group_share=len(green) / len(per), push=push, cls="N", recal_class="N",
             track=MS.market_track(mid),
             floor_ok=True, sop_ok=True, sop_reasons=[], sop_detail={"note": "count-market"},
             direction_ok=True, analyst=None, game_state_ok=True, line=line, spec=spec)
    cb = _benter_c(p_val, fair, benter)
    c.update(c=cb, ev_gate=(cb if cb is not None else p_val) * odds - 1,
             ev_gate_applies=bool((_P.get("benter") or {}).get("ev_gate_picks", False)))
    c["why_not"] = _why_not(c)
    c["qualifies"] = c["why_not"] is None
    return c


def _why_not(c: dict) -> str | None:
    """Shadow qualification: the §20.7 bar with the corner "corners rich"
    precondition dropped (an Under bets on a LOW count, so a rich-fixture
    precondition would invert its own premise) and the green-group bar scaled
    to the number of applicable groups (1H corners carry one).

    D4 (2026-10-19.3): a full-time corner extra also needs one season-level
    group (``SeasonTable``); code ``f`` means only recent corner rows voted.
    """
    need = min(_CS["min_green_groups"], len(c["groups"]))
    mid = str(c.get("market_id") or "")
    if mid.startswith("cor_") and not mid.startswith("cor_1h"):
        # [2026-10-18 audit] full-time corner extras read the SAME groups as the
        # live corner Overs, so they need the same green-group bar (a lone shrunk
        # SeasonTable must not qualify an Under the Overs call "incomplete").
        # Only 1H extras keep the scaled bar: they carry a single group.
        need = _CS["min_green_groups"]
        if _CS.get("require_non_recent_group", True) and "SeasonTable" not in c["groups"]:
            return "f"
    if len(c["green_groups"]) < need or len(c["opposing_groups"]) > _CS["max_opposing"]:
        return "c"
    if c["g"] < _CS["g_min"]:
        return "d"
    if abs(c["g"]) > _G["veto_abs_gap"]:
        return "e"
    return None


def _benter_c(p: float, fair: float, benter: dict | None):
    if not benter:
        return None
    from .directive_select import benter_c
    return benter_c(p, fair, benter["alpha"], benter["beta"])


def _push_aware_ev(p_win: float, p_push: float, odds: float) -> float:
    """EV per unit stake: win pays odds-1, push refunds, loss costs 1 (P.pivot)."""
    return p_win * (odds - 1.0) - (1.0 - p_win - p_push)


def _nb_ou(lam: float, line: float, side: str, phi: float) -> tuple[float, float]:
    """``(p, push)`` for one count line and one side (whole lines push)."""
    whole = abs(line - round(line)) < 1e-9
    push = SP.nb_pmf(int(round(line)), lam, phi) if whole else 0.0
    over = SP.nb_over(lam, line, phi)
    # Over excludes the exact-hit mass; Under is the complement of both Over
    # and the push. Subtracting only ``over`` would count a whole-line push as
    # an Under win (the same rule as ``specials.price_count_market``).
    under = max(0.0, 1 - over - push)
    return (over if side == "over" else under), push


def _diff_dist(lh: float, la: float, phi: float) -> tuple[list[float], int]:
    """``P(home - away = d)`` indexed by ``d + kmax`` (independent NB folds)."""
    kmax = _CONV_KMAX
    ph = [SP.nb_pmf(k, lh, phi) for k in range(kmax + 1)]
    pa = [SP.nb_pmf(k, la, phi) for k in range(kmax + 1)]
    out = [0.0] * (2 * kmax + 1)
    for i, pi in enumerate(ph):
        if pi <= 0:
            continue
        for j, pj in enumerate(pa):
            if pj > 0:
                out[i - j + kmax] += pi * pj
    return out, kmax


def _stat_ids(stat: str, kind: str) -> dict:
    """``{"over": id, "under": id}`` for one stat/kind line ladder."""
    if stat in ("corners", "corners_1h"):
        pre = "cor" if stat == "corners" else "cor_1h"
        base = f"{pre}_{'t' if kind == 'total' else ('h' if kind == 'home' else 'a')}"
    else:
        pre = {"cards": "cards", "cards_1h": "cards_1h", "offsides": "offsides",
               "fouls": "fouls", "shots": "shots", "sot": "sot", "points": "points"}[stat]
        base = f"{pre}_ou" if kind == "total" else f"{pre}_team_{'h' if kind == 'home' else 'a'}"
    return dict(over=f"{base}_o", under=f"{base}_u")


# ── Over/Under families ──────────────────────────────────────────────────────
def _ou_cands(stat: str, kind: str, groups: dict, phi: float, ab, w_c, devig,
              idx: dict, am: dict, benter, weights, ids: dict | None = None,
              sides=("over", "under")) -> list[dict]:
    """Every Over/Under line of one count book (``kind`` = total/home/away)."""
    out = []
    ids = ids or _stat_ids(stat, kind)
    for name in _BOOKS.get(stat, {}).get(kind, ()):
        for spec, outs in sorted(idx.get(name, []), key=lambda t: str(t[0])):
            line = _spec_float(spec, "total=")
            if line is None:
                continue
            ls = f"{line:g}"
            over_sel, under_sel = f"Over {ls}", f"Under {ls}"
            o, u = outs.get(over_sel), outs.get(under_sel)
            if not o or not u:
                continue
            fair = MS._two(o, u, devig)
            if not fair:
                continue
            fair_prop = MS._two(o, u, "proportional")
            for side, sel, od in (("over", over_sel, o), ("under", under_sel, u)):
                if side not in sides:
                    continue
                per = {}
                push = 0.0
                for g, lam_by_kind in groups.items():
                    pr, pu = _nb_ou(lam_by_kind[kind], line, side, phi)
                    push = pu
                    pv = SC.recal(pr, ab)
                    per[g] = dict(p_raw=pr, p_vote=pv, vote=_vote(pv, fair))
                if not per:
                    continue
                mid = f"{ids[side]}{ls.replace('.', '')}"
                out.append(_assemble(mid, name, spec, sel, od, fair, fair_prop, per, push,
                                     line, side, ab, w_c, weights, benter))
    return out


# ── corner extras ────────────────────────────────────────────────────────────
def _corner_groups(ev: dict) -> dict:
    """``{group: {"total","home","away"}}`` from the live corner groups (the
    same groups the corner Overs use, so the votes match)."""
    return {g: dict(total=v["lt"], home=v["lh"], away=v["la"])
            for g, v in CS.corner_groups(ev).items()}


def _corner_weights(ev: dict) -> dict:
    return {g: v.get("w", 1.0) for g, v in CS.corner_groups(ev).items()}


def _corner_extras(ev, am, idx, devig, ab, w_c, benter, method_state=None) -> list[dict]:
    """Corner Unders (FT total + team), 1H corners (total + team, Over and
    Under), corner handicap and corners 1X2.

    ``method_state`` is the run's parsed state (`score_counts` already receives
    it): it decides the NB dispersion, passed down to `CS.corner_phi` so the
    count families use the same phi the corner Overs use (2026-10-23).
    """
    out: list[dict] = []
    ft = _corner_groups(ev)
    if ft:
        phi = CS.corner_phi(method_state)
        wts = _corner_weights(ev)
        for kind, ids in (("total", dict(over="cor_t_o", under=CORNER_ID["t_u"])),
                          ("home", dict(over="cor_h_o", under=CORNER_ID["h_u"])),
                          ("away", dict(over="cor_a_o", under=CORNER_ID["a_u"]))):
            # §23.13: only the UNDER side is a new market here — the live
            # CORNERS slip already prices and books the corner Overs.
            out += _ou_cands("corners", kind, ft, phi, ab, w_c, devig, idx, am, benter, wts,
                             ids=ids, sides=("under",))
        out += _hcp_cands(ft, phi, devig, idx, am, benter, ab, w_c, wts, _HCP_NAMES, CORNER_ID["hcp"])
        out += _x12_cands(ft, phi, devig, idx, am, benter, ab, w_c, wts, _X12_NAMES, CORNER_ID["x12"])
    h1 = _stat_groups(ev, "corners_1h")
    if h1:
        phi1 = SP.phi_for("corners", method_state)
        for kind in ("total", "home", "away"):
            out += _ou_cands("corners_1h", kind, h1, phi1, ab, w_c, devig, idx, am, benter, {})
        out += _hcp_cands(h1, phi1, devig, idx, am, benter, ab, w_c, {}, _HCP1H_NAMES, CORNER_ID["hcp1h"])
        out += _x12_cands(h1, phi1, devig, idx, am, benter, ab, w_c, {}, _X121H_NAMES, CORNER_ID["x121h"])
    return out


def _hcp_cands(groups, phi, devig, idx, am, benter, ab, w_c, weights, names, id_pre) -> list[dict]:
    """Corner handicap: the home side of each ``hcp=`` line, de-vigged two-way
    against the feed's own Away label."""
    out = []
    for opt in names:
        for spec, outs in sorted(idx.get(opt, []), key=lambda t: str(t[0])):
            h = _spec_float(spec, "hcp=")
            if h is None:
                continue
            sel_h, sel_a = MS.hcp_label("home", h), MS.hcp_label("away", -h)
            o_h, o_a = outs.get(sel_h), outs.get(sel_a)
            if not o_h or not o_a:
                continue
            fair = MS._two(o_h, o_a, devig)
            if not fair:
                continue
            fair_prop = MS._two(o_h, o_a, "proportional")
            whole = abs(h - round(h)) < 1e-9
            per = {}
            push = 0.0
            for g, lam in groups.items():
                dist, kmax = _diff_dist(lam["home"], lam["away"], phi)
                i = kmax + math.floor(-h)
                over = min(1.0, sum(dist[i + 1:]))
                if whole:
                    j = kmax + int(round(-h))
                    push = dist[j] if 0 <= j < len(dist) else 0.0
                pv = SC.recal(over, ab)
                per[g] = dict(p_raw=over, p_vote=pv, vote=_vote(pv, fair))
            if not per:
                continue
            mid = f"{id_pre}_{('m' if h < 0 else 'p')}{f'{abs(h):g}'.replace('.', '')}"
            out.append(_assemble(mid, opt, spec, sel_h, o_h, fair, fair_prop, per, push,
                                 h, "home", ab, w_c, weights, benter))
    return out


def _x12_cands(groups, phi, devig, idx, am, benter, ab, w_c, weights, names, id_pre) -> list[dict]:
    """Corners 1X2 (most corners): the Home and Away legs, de-vigged over the
    full three-way book (the Equal leg is priced into the fair but not shipped
    as its own market line)."""
    out = []
    for opt in names:
        for spec, outs in sorted(idx.get(opt, []), key=lambda t: str(t[0])):
            if outs.get("Home") is None or outs.get("Away") is None:
                continue
            for side, sel in (("home", "Home"), ("away", "Away")):
                fair, _o, _m, fair_prop = MS.fair_of(am, opt, spec, sel, "3WAY", devig)
                if fair is None:
                    continue
                per = {}
                for g, lam in groups.items():
                    dist, kmax = _diff_dist(lam["home"], lam["away"], phi)
                    p = min(1.0, sum(dist[kmax + 1:])) if side == "home" else min(1.0, sum(dist[:kmax]))
                    pv = SC.recal(p, ab)
                    per[g] = dict(p_raw=p, p_vote=pv, vote=_vote(pv, fair))
                if not per:
                    continue
                out.append(_assemble(f"{id_pre}_{'h' if side == 'home' else 'a'}", opt, spec, sel,
                                     outs[sel], fair, fair_prop, per, 0.0, 0.0, side, ab, w_c,
                                     weights, benter))
    return out


# ── specials ─────────────────────────────────────────────────────────────────
def _specials_ready(ev: dict) -> bool:
    """§23.13 WS9-D: both sides carry ``specialsRecent.n >= specials.min_matches``.
    A fixture without the WS9-A history produces no specials candidates at all
    (the shadow pool then carries only the corner extras)."""
    try:
        need = int((_P.get("specials") or {}).get("min_matches", 5))
    except (TypeError, ValueError):
        need = 5
    try:
        return _sr_n(ev, "home") >= need and _sr_n(ev, "away") >= need
    except (AttributeError, TypeError, ValueError):
        return False


def _count_x12_cands(stat: str, groups: dict, phi: float, devig, idx, am, benter,
                     ab, w_c) -> list[dict]:
    """Most-count 1X2 for one stat: Home/Away legs on the NB difference."""
    out: list[dict] = []
    for name in _X12_BOOKS.get(stat, ()):
        for spec, outs in sorted(idx.get(name, []), key=lambda t: str(t[0])):
            if outs.get("Home") is None or outs.get("Away") is None:
                continue
            for side, sel in (("home", "Home"), ("away", "Away")):
                fair, _o, _m, fair_prop = MS.fair_of(am, name, spec, sel, "3WAY", devig)
                if fair is None:
                    continue
                per = {}
                for g, lam in groups.items():
                    dist, kmax = _diff_dist(lam["home"], lam["away"], phi)
                    p = min(1.0, sum(dist[kmax + 1:])) if side == "home" else min(1.0, sum(dist[:kmax]))
                    pv = SC.recal(p, ab)
                    per[g] = dict(p_raw=p, p_vote=pv, vote=_vote(pv, fair))
                if not per:
                    continue
                mid = f"{stat}_1x2_{'h' if side == 'home' else 'a'}"
                out.append(_assemble(mid, name, spec, sel, outs[sel], fair, fair_prop, per,
                                     0.0, 0.0, side, ab, w_c, {}, benter))
    return out


def _specials(ev, am, idx, devig, benter) -> tuple[list[dict], list[dict]]:
    out: list[dict] = []
    na: list[dict] = []
    if not _specials_ready(ev):
        return out, [{"stat": "all", "reason": "the fixture is not specials-ready (no specialsRecent)"}]
    ab = (0.0, 1.0)   # no fitted count-market class yet: identity
    for stat in _OU_STATS:
        why = league_reason(ev, stat)
        if why:
            na.append({"stat": stat, "reason": why})
            continue
        groups = _stat_groups(ev, stat)
        if not groups:
            na.append({"stat": stat, "reason": f"{stat}: no team-level count data in this sidecar"})
            continue
        phi = SP.phi_for("corners" if stat == "corners_1h" else stat)
        for kind in ("total", "home", "away"):
            out += _ou_cands(stat, kind, groups, phi, ab, None, devig, idx, am, benter, {})
        out += _count_x12_cands(stat, groups, phi, devig, idx, am, benter, ab, None)
    groups = _points_groups(ev)
    if groups:
        out += _ou_cands("points", "total", groups, SP.phi_for("cards"), ab, None, devig,
                         idx, am, benter, {})
    else:
        why = league_reason(ev, "yellow") or league_reason(ev, "red")
        na.append({"stat": "points",
                   "reason": why or "points: no yellow/red league baseline in this sidecar"})
    return out, na


def score_counts(ev: dict, devig: str, recal_c: dict | None, w_c: float | None,
                 benter: dict | None = None, method_state: dict | None = None) -> dict:
    """§23.13 the shadow count-market candidates of one fixture.

    ``recal_c`` = the slate's class-C ``{a, b}`` (the corner calibration, the
    only fitted class the count markets reuse); ``w_c`` the class-C shrink
    weight. The specials have no fitted class yet, so they recalibrate and
    shrink with the identity — a documented deviation to be closed once the
    shadow ledger has settled evidence per market (WS9-F).

    Returns ``{"candidates": [...]}``; the merge site in ``directive_select``
    maps each entry with ``_corner_as_candidate`` (``cls`` reads ``"N"``)."""
    am = MS.market_book(ev)
    idx = _book_index(am)
    ab = (recal_c["a"], recal_c["b"]) if recal_c else (0.0, 1.0)
    cands: list[dict] = []
    cands += _corner_extras(ev, am, idx, devig, ab, w_c, benter, method_state)
    specials, na = _specials(ev, am, idx, devig, benter)
    cands += specials
    return dict(candidates=cands, not_applicable=na)


__all__ = ["TRACK", "GROUPS", "CORNER_GROUPS", "CORNER_ID", "score_counts",
           "referee_store_sha256", "league_reason"]
