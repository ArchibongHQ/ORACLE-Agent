"""[2026-10-09 W2] The six data-source families of the ORACLE method (spec §3).

Plain English: each family is one independent data source (season table,
last-5 matches, real xG, head-to-head, league table points, rest/availability)
that turns the sidecar into its own pair of expected goals ``(lh, la)`` for a
fixture. Agreement between families is what a "green flag" counts (spec §7).

Normative source: ``docs/method/ORACLE_METHOD.md`` §2.5-§3.9 and
``contract/method_params.json`` (read through ``directive.METHOD_PARAMS``).
The arithmetic deliberately mirrors the reference script
``docs/evidence/directive/2026-10-09/session_scripts/myindep.py`` operation by
operation (numpy means, the same multiplication order) so the reference
profile reproduces ``myindep.json`` bit-for-bit (spec §11.6).

The F1-F10 names in ``signal_families.py`` are report wording only (D2); they
play no part in the method.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict
from datetime import datetime
from typing import Any

import numpy as np

from .directive import METHOD_PARAMS
from .ratings import adjust_rates as _ratings_adjust
from .ratings import is_enabled as _ratings_enabled
from .xg_source import is_proxy_xg_side

_FAM = METHOD_PARAMS["families"]
_MIN = METHOD_PARAMS["minimums"]

#: Family names exactly as spec §3 spells them (the TS V-1 vocabulary).
SEASON, RECENT, XG, H2H, TABLE, CONTEXT = "Season", "Recent5", "xG(real)", "H2H", "Table", "Context"
#: §23.12 (2026-10-17.1, PR C WS7) two new families. ``SeasonVenue`` is the
#: home side's OWN-venue GF/GA against the away side's own-venue GF/GA (the
#: home/away league table D1 brings in); ``ShotsProxy`` is shots-on-target x
#: league conversion, a lower-league stand-in for a real xG feed (never
#: labelled xG). Both are built only on the normative profile (``wiring``);
#: the reference profile never builds them, so the frozen 2026-10-09 reference
#: replay is byte-identical whatever keys a sidecar carries.
SEASON_VENUE, SHOTS_PROXY = "SeasonVenue", "ShotsProxy"
FAMILY_ORDER = (SEASON, SEASON_VENUE, RECENT, XG, H2H, TABLE, SHOTS_PROXY, CONTEXT)
#: Families that vote only on result (class R) markets (spec §3.10).
RESULTS_ONLY = frozenset((TABLE, CONTEXT))

_STOP = frozenset(METHOD_PARAMS["labels"]["h2h_name_stopwords"])


def _compile_senior(key: str, fallback: str) -> "re.Pattern":
    """§23 (2026-10-15.1, B6): compile a ``senior.*`` regex from the contract.

    The widened 2026-10-15.1 patterns (women/frauen/u-19/pokal/coppa/…,
    continental cups) live in ``contract/method_params.json``; a bad pattern
    falls back to the pre-widening default so import never fails."""
    try:
        pat = (METHOD_PARAMS.get("senior") or {}).get(key) or fallback
    except (AttributeError, TypeError):
        pat = fallback
    try:
        return re.compile(pat, re.IGNORECASE)
    except re.error:  # pragma: no cover - invalid params pattern falls back to the default
        return re.compile(fallback, re.IGNORECASE)


_THIN_LEAGUE = _compile_senior("non_senior_league_pattern",
                               "women|\\bw\\b|ladies|reserve|youth|junior|academy")
_CUP_LEAGUE = _compile_senior("cup_pattern", "cup|copa|trophy|shield")
#: §16.1: the team pattern is case-insensitive (normative); the 2026-10-09
#: reference never ran the team check (``reference_profile.team_name_senior_check``).
_THIN_TEAM = re.compile(METHOD_PARAMS["senior"]["non_senior_team_pattern"], re.IGNORECASE)


# ── helpers (spec §2.1 missing-value rule, §3.1) ─────────────────────────────
def num(x: Any) -> float | None:
    """A number, or None when absent / null / not convertible / non-finite."""
    if x is None or isinstance(x, bool):
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def stats_of(ev: dict) -> dict:
    return ev.get("stats") or {}


def shrink(r, n, m, k):
    """Pull rate ``r`` measured on ``n`` games toward prior ``m`` with weight ``k``."""
    return (r * n + m * k) / (n + k)


def lam_mult(ah, dh, aa, da, mu, hfa):
    floor = _FAM["lambda_floor"]
    return max(floor, ah * da / mu * hfa[0]), max(floor, aa * dh / mu * hfa[1])


def norm_name(s: Any) -> str:
    return re.sub(r"[^a-z0-9 ]", " ",
                  unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower())


def _tokens(s: Any) -> set[str]:
    return {t for t in norm_name(s).split() if len(t) > 2 and t not in _STOP}


def same_team(a: Any, b: Any) -> bool:
    return bool(_tokens(a) & _tokens(b))


def _full(s: Any) -> str:
    return " ".join(norm_name(s).split())


def h2h_orient(m_home: Any, m_away: Any, home: Any, away: Any) -> int:
    """§16.8 orientation of one past meeting against this fixture's (home, away).

    Returns +1 (meeting's home team is this fixture's home team), -1 (it is
    this fixture's away team) or 0 (skip). Step 1: exact match of the
    normalised full names (meeting home team first, then meeting away team).
    Step 2: tokens, where a token shared by both fixture names (e.g.
    "istanbul" in Galatasaray Istanbul v Kasimpasa Istanbul) is ignored rather
    than disqualifying: a meeting team is a side when it shares a distinctive
    token with that side and none with the other."""
    fh, fa = _full(home), _full(away)
    for name, sign in ((m_home, 1), (m_away, -1)):
        n = _full(name)
        if n and n == fh and n != fa:
            return sign
        if n and n == fa and n != fh:
            return -sign
    th, ta = _tokens(home), _tokens(away)
    shared = th & ta
    th, ta = th - shared, ta - shared
    for name, sign in ((m_home, 1), (m_away, -1)):
        t = _tokens(name) - shared
        if t & th and not t & ta:
            return sign
        if t & ta and not t & th:
            return -sign
    return 0


# ── labels (spec §2.5, §13.4e) ───────────────────────────────────────────────
def is_thin(ev: dict, *, team_check: bool = True) -> bool:
    """Not senior men's: league matches the non-senior pattern, or (normative,
    §13.4e) either team name matches the reserve/B-team pattern."""
    if _THIN_LEAGUE.search(str(ev.get("league") or "")):
        return True
    if team_check:
        return any(_THIN_TEAM.search(str(ev.get(s) or "")) for s in ("home", "away"))
    return False


# ── league mean (spec §3.2) ──────────────────────────────────────────────────
def league_key(ev: dict, group: str) -> Any:
    return ev.get("league") if group == "name" else ev.get("leagueId")


def direct_league_mu(events: list[dict], group: str) -> dict:
    """§23.12 (2026-10-17.1, E3) DIRECT league baselines ``{key: mu_L}``.

    D4 stores a league block on every fixture (``stats.league``: goals per game
    full time / first half / second half, over/under rates, BTTS, corner and
    card averages) read from ``stats_season_overunder.league.totals`` and
    ``stats_season_uniqueteamstats``. When that block is built on at least
    ``families.league_direct_min_matches`` matches, ``goals_ft_avg / 2`` IS the
    league's goals-per-team mean and replaces the slate estimate — a league
    with one fixture on the slate no longer gets a ``mu`` built from two teams.
    A key already claimed by an earlier event keeps the first value
    (deterministic; every fixture in a league carries the same block)."""
    try:
        need = float(_FAM["league_direct_min_matches"])
    except (KeyError, TypeError, ValueError):
        return {}
    out: dict = {}
    for e in events:
        blk = stats_of(e).get("league") or {}
        if not isinstance(blk, dict):
            continue
        matches, goals = num(blk.get("matches")), num(blk.get("goals_ft_avg"))
        if matches is None or goals is None or matches < need:
            continue
        key = league_key(e, group)
        if key is None or key in out:
            continue
        out[key] = goals / 2
    return out


def league_mu(events: list[dict], group: str, wiring: bool = True) -> tuple[dict, float, dict]:
    """``({key: mu_L}, GMU, {key: n_L})`` over EVERY sidecar event.

    ``group`` is ``"leagueId"`` (normative, §13.4a) or ``"name"`` (reference
    profile). An event with no group key still contributes to GMU but to no
    league (it then reads GMU).

    §23.12 (E3, normative only — ``wiring`` False on the reference profile): a
    league whose own ``stats.league`` block clears ``league_direct_min_matches``
    uses the DIRECT baseline and never the slate-based estimate; every other
    league keeps the estimator below."""
    lg: dict = defaultdict(list)
    loose: list[float] = []
    min_played = _FAM["league_mu_min_played"]
    for e in events:
        st = stats_of(e).get("standings") or {}
        key = league_key(e, group)
        for s in ("home", "away"):
            t = st.get(s) or {}
            played, gf, ga = num(t.get("played")) or 0, num(t.get("gf")), num(t.get("ga"))
            if played >= min_played and gf is not None and ga is not None:
                x = (t["gf"] + t["ga"]) / (2 * t["played"])
                (lg[key] if key is not None else loose).append(x)
    direct = direct_league_mu(events, group) if wiring else {}
    allmu = [v for vs in lg.values() for v in vs] + loose
    if not allmu and not direct:
        return {}, float("nan"), {}
    gmu = float(np.mean(allmu)) if allmu else float(np.mean(list(direct.values())))
    k = _FAM["league_mu_shrink_k"]
    mus = {key: (np.mean(v) * len(v) + gmu * k) / (len(v) + k) for key, v in lg.items()}
    mus.update(direct)
    return mus, gmu, {key: len(v) for key, v in lg.items()}


def _rated(ah, dh, aa, da, ev: dict, ratings: dict | None):
    """Opponent-ratings tilt (proposal ``docs/method/RATINGS_PROPOSAL.md`` §5).

    Identity — the SAME floats back, not a multiply by 1.0 — unless a store
    was passed AND the contract flag is on AND the store clears ``min_n``.
    With the flag off (the contract default) this is a no-op, so the legacy
    path below is byte-identical with or without a store argument.
    """
    if ratings is None or not _ratings_enabled():
        return ah, dh, aa, da
    return _ratings_adjust(ah, dh, aa, da, ev.get("home"), ev.get("away"), ratings)


# ── families (spec §3.3-§3.8) ────────────────────────────────────────────────
def fam_season(ev: dict, mu, ratings: dict | None = None,
               season_min: int | None = None, wiring: bool = True) -> dict | None:
    """Season family (§3.3). §23.12 hooks (normative only, ``wiring``): the
    league over/under prior on the Season rates (E3) and the own-venue PPG for
    Table (E1, see ``_table_ppg``)."""
    st = stats_of(ev).get("standings") or {}
    h, a = st.get("home") or {}, st.get("away") or {}
    nh, na = num(h.get("played")) or 0, num(a.get("played")) or 0
    nmin = season_min if season_min is not None else _MIN["season_games_min"]
    if nh < nmin or na < nmin:
        return None
    if None in (num(h.get("gf")), num(h.get("ga")), num(a.get("gf")), num(a.get("ga"))):
        return None
    nh, na = h["played"], a["played"]
    k = _FAM["season_shrink_k"]
    ah, dh = shrink(h["gf"] / nh, nh, mu, k), shrink(h["ga"] / nh, nh, mu, k)
    aa, da = shrink(a["gf"] / na, na, mu, k), shrink(a["ga"] / na, na, mu, k)
    ah, dh, aa, da = _rated(ah, dh, aa, da, ev, ratings)
    lh, la = lam_mult(ah, dh, aa, da, mu, _FAM["season_hfa"])
    ou = stats_of(ev).get("overunder") or {}
    rates = {}
    for line, key in ((1.5, "over15_pct"), (2.5, "over25_pct"), (3.5, "over35_pct")):
        vs = [(ou.get(s) or {}).get(key) for s in ("home", "away")]
        if all(num(v) is not None for v in vs):
            rates[line] = sum(vs) / 2
    if wiring:
        rates = league_rate_prior(ev, rates, min(nh, na))
    cap = _FAM["season_weight_cap_games"]
    w = min(nh, na, cap) / cap
    ppg, venue_ppg = _table_ppg(h, a, nh, na, wiring)
    return dict(lh=lh, la=la, w=w, rates=rates, n=min(nh, na), ppg=ppg, ppg_venue=venue_ppg)


def _table_ppg(h: dict, a: dict, nh, na, wiring: bool) -> tuple[tuple, bool]:
    """``((ppg_home, ppg_away), venue_used)`` for the Table family.

    Overall ``points / played`` exactly as before, unless (§23.12 E1, normative
    only) BOTH sides' own-venue blocks reach ``families.venue_min_played``: then
    the home side's HOME PPG against the away side's AWAY PPG. Those venue PPGs
    already contain home advantage, so ``fam_table`` then drops
    ``table_home_const`` (``venue_used`` True). Table still needs the overall
    points on both sides (unchanged applicability)."""
    ppg = (h["points"] / nh if num(h.get("points")) is not None else None,
           a["points"] / na if num(a.get("points")) is not None else None)
    if not wiring or None in ppg:
        return ppg, False
    vh, va = _venue_ppg(h, "home"), _venue_ppg(a, "away")
    if vh is None or va is None:
        return ppg, False
    return (vh, va), True


def league_rate_prior(ev: dict, rates: dict, n) -> dict:
    """§23.12 (2026-10-17.1, E3) the league over/under rates as the Season-rate prior.

    ``rates`` = ``{line: mean of the two teams' season over%}``. When D4's
    ``stats.league`` block clears ``families.league_direct_min_matches`` and
    carries ``over["<line>"]`` (a fraction), each team rate is shrunk toward it
    on the Season sample ``n`` with ``season_shrink_k``:
    ``(rate * n + league * k) / (n + k)``. Absent block → ``rates`` unchanged."""
    blk = stats_of(ev).get("league") or {}
    if not rates or not isinstance(blk, dict):
        return rates
    m, over = num(blk.get("matches")), blk.get("over")
    if m is None or m < _famf("league_direct_min_matches", 20) or not isinstance(over, dict):
        return rates
    k = _FAM["season_shrink_k"]
    out = dict(rates)
    for line, r in rates.items():
        prior = num(over.get(f"{line:g}"))
        if prior is not None:
            out[line] = shrink(r, n, prior, k)
    return out


def _venue_ppg(row: dict, venue: str) -> float | None:
    """§23.12 (E1) the side's OWN-venue points per game, or None.

    D1 stores ``standings.<side>.venue.{home,away}`` =
    ``{played,w,d,l,gf,ga,points,pos}``. None when the block is absent, has no
    points, or its sample is below ``families.venue_min_played``."""
    try:
        blk = (row.get("venue") or {}).get(venue) or {}
    except AttributeError:
        return None
    played, points = num(blk.get("played")), num(blk.get("points"))
    if played is None or points is None or played <= 0 or played < _FAM["venue_min_played"]:
        return None
    return points / played


def fam_season_venue(ev: dict, mu, ratings: dict | None = None) -> dict | None:
    """§23.12 (2026-10-17.1, E1) the home/away league-table family.

    The home side's HOME GF/GA against the away side's AWAY GF/GA — the venue
    halves of the table that D1 keeps — each shrunk with ``season_shrink_k`` to
    its venue-adjusted mean (home-team goals: A_h, D_a to ``mu*hfa_home``;
    away-team goals: A_a, D_h to ``mu*hfa_away``). Venue rates already CONTAIN home advantage, so the
    product is normalised by the venue-adjusted league means instead of
    applying ``season_hfa`` again:
    ``lh = A_h(home) * D_a(away) / (mu * hfa_home)`` and
    ``la = A_a(away) * D_h(home) / (mu * hfa_away)`` (floor ``lambda_floor``).
    Applicable only when BOTH venue samples reach ``families.venue_min_played``
    (3) and carry goals; the weight ramps to ``families.venue_weight`` at half
    of Season's cap game count. It shares Season's data source, so it never
    counts as an extra applicable family on its own (``market_scorer``)."""
    st = stats_of(ev).get("standings") or {}
    h, a = st.get("home") or {}, st.get("away") or {}
    try:
        bh = (h.get("venue") or {}).get("home") or {}
        ba = (a.get("venue") or {}).get("away") or {}
    except AttributeError:
        return None
    nh, na = num(bh.get("played")), num(ba.get("played"))
    vmin = _FAM["venue_min_played"]
    if nh is None or na is None or nh < vmin or na < vmin:
        return None
    if None in (num(bh.get("gf")), num(bh.get("ga")), num(ba.get("gf")), num(ba.get("ga"))):
        return None
    k, hfa, floor = _FAM["season_shrink_k"], _FAM["season_hfa"], _FAM["lambda_floor"]
    # Each venue rate shrinks to ITS venue-adjusted mean, not to ``mu``: the
    # home side's home GF and the away side's away GA are home-team goals
    # (prior mu*hfa_home); the away side's away GF and the home side's home GA
    # are away-team goals (prior mu*hfa_away). Shrinking all four to ``mu`` and
    # then dividing by mu*hfa reversed home advantage on small samples (audit
    # 2026-10-18: league-average sides at 3 games gave lh 1.337 < la 1.366).
    mh, ma = mu * hfa[0], mu * hfa[1]
    ah, dh = shrink(num(bh["gf"]) / nh, nh, mh, k), shrink(num(bh["ga"]) / nh, nh, ma, k)
    aa, da = shrink(num(ba["gf"]) / na, na, ma, k), shrink(num(ba["ga"]) / na, na, mh, k)
    ah, dh, aa, da = _rated(ah, dh, aa, da, ev, ratings)
    lh = max(floor, ah * da / (mu * hfa[0]))
    la = max(floor, aa * dh / (mu * hfa[1]))
    cap = _FAM["season_weight_cap_games"] / 2
    w = _FAM["venue_weight"] * min(nh, na, cap) / cap
    return dict(lh=lh, la=la, w=w, n=min(nh, na))


def fam_shots_proxy(ev: dict, mu) -> dict | None:
    """§23.12 (2026-10-17.1, E6) shots on target x league conversion, a lower-league vote.

    ``lh = shrink(SoT_h * conv * (GCA_a / mu) * hfa_home, n_h, mu*hfa_home, k)`` and
    ``la = shrink(SoT_a * conv * (GCA_h / mu) * hfa_away, n_a, mu*hfa_away, k)`` (floor
    ``lambda_floor``), where ``SoT`` = ``possessionValue.<side>.shots_on_target_avg``,
    ``GCA`` = the OPPONENT's ``possessionValue.<side>.goals_conceded_avg`` (its
    defence relative to the league mean), ``conv`` = ``stats.league.conversion``
    (league goals / league shots on target, ``scrape_fixtures._parse_league_baselines``),
    ``hfa`` = ``families.season_hfa`` and ``n`` = ``possessionValue.<side>.matches``.
    NEVER labelled xG. Applicable only when xG(real) is not (same test as
    ``fam_xg``), the league conversion exists, and BOTH sides have at least
    ``families.shots_proxy_min_matches`` matches. Weight
    ``families.shots_proxy_weight`` (below xG's)."""
    x = ev.get("xg") or {}
    if xg_side_pair(x.get("home")) is not None and xg_side_pair(x.get("away")) is not None:
        return None
    lg = stats_of(ev).get("league")
    conv = num(lg.get("conversion")) if isinstance(lg, dict) else None
    if conv is None or conv <= 0 or not mu or mu <= 0:
        return None
    pv = stats_of(ev).get("possessionValue") or {}
    nmin = _FAM["shots_proxy_min_matches"]
    rows = {}
    for side in ("home", "away"):
        row = pv.get(side) or {}
        sot, gca, n = (num(row.get("shots_on_target_avg")), num(row.get("goals_conceded_avg")),
                       num(row.get("matches")))
        if sot is None or gca is None or n is None or n < nmin:
            return None
        rows[side] = (sot, gca, n)
    k, floor, hfa = _FAM["season_shrink_k"], _FAM["lambda_floor"], _FAM["season_hfa"]
    raw_h = rows["home"][0] * conv * (rows["away"][1] / mu) * hfa[0]
    raw_a = rows["away"][0] * conv * (rows["home"][1] / mu) * hfa[1]
    # Shrink to the venue-adjusted mean mu*hfa (not mu), so a thin sample keeps
    # its home advantage instead of being squashed toward mu (audit 2026-10-18).
    lh = max(floor, shrink(raw_h, rows["home"][2], mu * hfa[0], k))
    la = max(floor, shrink(raw_a, rows["away"][2], mu * hfa[1], k))
    return dict(lh=lh, la=la, w=_FAM["shots_proxy_weight"],
                n=min(rows["home"][2], rows["away"][2]), conversion=conv)


def row_date(row: Any):
    """§23.10 (2026-10-15.2, D4) a recent row's calendar date: ``DD/MM/YY``
    (the scraper's spelling) or ISO ``YYYY-MM-DD``; None when absent/unparseable."""
    s = str((row or {}).get("date") or "").strip() if isinstance(row, dict) else ""
    for fmt in ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def drop_stale_recent(ev: dict, now: datetime, max_age_days: int) -> tuple[dict, int, int]:
    """§23.10 (D4): ``(ev', dropped, undated)`` — a copy of ``ev`` whose
    ``stats.recentMatchDetails`` rows dated more than ``max_age_days`` calendar
    days before NOW are removed BEFORE any last-5 window is cut (a row exactly
    ``max_age_days`` old is kept). Undated rows are kept and counted. ``ev`` is
    returned unchanged (same object) when nothing is dropped.

    §23.12 (WS8): the same age rule cleans ``stats.recentMatchDetails_long`` (the
    Recent10 corner rows) so a team coming off a long break cannot feed months-old
    corner counts into a "recent" group; those rows are NOT counted in
    ``dropped`` / ``undated`` (the census keeps counting Recent5 rows only)."""
    st = stats_of(ev)
    today = now.date()

    def _clean(rm: Any) -> tuple[Any, int, int]:
        dropped = undated = 0
        clean = {}
        for side, rows in rm.items():
            if not isinstance(rows, list):
                clean[side] = rows
                continue
            keep = []
            for r in rows:
                d = row_date(r)
                if d is None:
                    undated += 1
                    keep.append(r)
                elif (today - d).days > max_age_days:
                    dropped += 1
                else:
                    keep.append(r)
            clean[side] = keep
        return clean, dropped, undated

    rm, rml = st.get("recentMatchDetails"), st.get("recentMatchDetails_long")
    new_st, dropped, undated = dict(st), 0, 0
    changed = False
    if isinstance(rm, dict):
        clean, dropped, undated = _clean(rm)
        if dropped:
            new_st["recentMatchDetails"] = clean
            changed = True
    if isinstance(rml, dict):
        clean_l, dropped_l, _ = _clean(rml)
        if dropped_l:
            new_st["recentMatchDetails_long"] = clean_l
            changed = True
    if not changed:
        return ev, 0, undated
    return {**ev, "stats": new_st}, dropped, undated


#: §23.10 (D4, rule ``level_or_no_overlap``): name affixes and team-level marker words
#: (contract ``data_hygiene._entity_mismatch_doc``).
_ENTITY_AFFIX = frozenset(("fc", "fk", "sk", "ca", "jk", "cd", "ac", "sc", "afc", "club", "de", "the"))
_LEVEL_WORDS = frozenset(("reserve", "reserves", "res", "r", "youth", "women", "woman", "ladies"))
_YOUTH_TOKEN = re.compile(r"^u-?\d{2}$")


def _ascii_lower(name: Any) -> str:
    return unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii").lower()


def entity_level(name: Any) -> frozenset:
    """Team-level markers of a display name: reserve (reserve / reserves / res / res. and
    ``r.`` ONLY as the last word after another word, as in "S. L. de Almagro R."; a leading
    "R." is a name initial, e.g. "R. Charleroi"), youth (``youth``, ``U-nn`` / ``Unn``) and
    women (women / woman / ladies). "Juniors" is NOT a level marker (Boca Juniors)."""
    out = set()
    words = _ascii_lower(name).split()
    for i, raw in enumerate(words):
        t = raw.strip(".,;:()[]")
        if t in ("reserve", "reserves", "res") or (raw.rstrip(",;:)") == "r." and i == len(words) - 1 and i > 0):
            out.add("reserve")
        elif t == "youth" or _YOUTH_TOKEN.match(t):
            out.add("youth")
        elif t in ("women", "woman", "ladies"):
            out.add("women")
    return frozenset(out)


def entity_tokens(name: Any) -> list[str]:
    """Lower-case, accents stripped, punctuation -> space; affixes and level words dropped."""
    s = re.sub(r"[^a-z0-9]+", " ", _ascii_lower(name))
    return [t for t in s.split() if t not in _ENTITY_AFFIX and t not in _LEVEL_WORDS and not _YOUTH_TOKEN.match(t)]


def real_entity_mismatch(listed: Any, profile: Any) -> bool:
    """§23.10 (D4, ``data_hygiene.entity_mismatch_rule = level_or_no_overlap``): True when
    the listed team name and the stats-profile name are a REAL mismatch: (a) the team
    level differs (``entity_level``), or (b) the normalised names (``entity_tokens``) share
    no token of length >= 3 and neither contains the other. A missing name on either side
    is no evidence of a mismatch (False)."""
    if not listed or not profile:
        return False
    if entity_level(listed) != entity_level(profile):
        return True
    ta, tb = entity_tokens(listed), entity_tokens(profile)
    if {t for t in ta if len(t) >= 3} & {t for t in tb if len(t) >= 3}:
        return False
    ja, jb = " ".join(ta), " ".join(tb)
    return not (ja and jb and (ja in jb or jb in ja))


def recent_rows(ev: dict, side: str) -> list[dict]:
    rm = stats_of(ev).get("recentMatchDetails") or {}
    return list(rm.get(side) or [])[: _FAM["recent_n"]]


def fam_recent(ev: dict, mu, ratings: dict | None = None) -> dict | None:
    H, A = recent_rows(ev, "home"), recent_rows(ev, "away")
    rmin = _MIN["recent_records_min"]
    if len(H) < rmin or len(A) < rmin:
        return None
    vw = float(_FAM["recent_venue_weight"])

    def wavg(ms, side, key):
        # A row with a missing score is skipped (never counted as 0 goals);
        # mirrors tools/oracle_verify/method.py wavg. None when no row has it.
        tot = den = 0.0
        for m in ms:
            v = num(m.get(key))
            if v is None:
                continue
            w = vw if m.get("venue") == side else 1.0
            tot += v * w
            den += w
        return tot / den if den else None

    k = _FAM["recent_shrink_k"]
    avgs = (wavg(H, "home", "gf"), wavg(H, "home", "ga"), wavg(A, "away", "gf"), wavg(A, "away", "ga"))
    if None in avgs:
        return None
    ah, dh = shrink(avgs[0], len(H), mu, k), shrink(avgs[1], len(H), mu, k)
    aa, da = shrink(avgs[2], len(A), mu, k), shrink(avgs[3], len(A), mu, k)
    ah, dh, aa, da = _rated(ah, dh, aa, da, ev, ratings)
    lh, la = lam_mult(ah, dh, aa, da, mu, _FAM["recent_hfa"])
    return dict(lh=lh, la=la, w=_FAM["recent_weight"], n=min(len(H), len(A)))


def xg_side_real(side: Any) -> bool:
    """Spec §2.6: ``src`` present and non-empty, no ``proxy`` in it (also the
    shared ``xg_source`` proxy predicate), and both xgf/xga non-missing."""
    if not isinstance(side, dict) or not side.get("src"):
        return False
    if "proxy" in str(side["src"]) or is_proxy_xg_side(side):
        return False
    return side.get("xgf") is not None and side.get("xga") is not None


def xg_side_pair(side: Any) -> tuple[float, float] | None:
    """§23.12 (2026-10-17.1, E11) ``(attack, defence)`` for a real-xG side, or None.

    Non-penalty xG is preferred over xGF/xGA only when BOTH its attack and
    defence halves are present: attack ``npxgf`` (the scraper's spelling,
    ``scrape_fixtures._xg_for``; ``npxg`` also accepted) and defence ``npxga``.
    Mixing a non-penalty attack with a penalty-inclusive defence would bias the
    product, so a side with ``npxgf`` but no ``npxga`` (every side today: no
    producer writes ``npxga`` yet) uses xGF/xGA exactly as before. A ``proxy``
    src is never accepted."""
    if not isinstance(side, dict) or not side.get("src"):
        return None
    if "proxy" in str(side["src"]).lower() or is_proxy_xg_side(side):
        return None
    npa = num(side.get("npxgf")) if num(side.get("npxgf")) is not None else num(side.get("npxg"))
    npd = num(side.get("npxga"))
    if npa is not None and npd is not None:
        return npa, npd
    a, d = num(side.get("xgf")), num(side.get("xga"))
    if a is not None and d is not None:
        return a, d
    return None


def xg_pair_present(ev: dict) -> bool:
    """True when BOTH sides carry a numeric xGF/xGA pair, whatever the tier.

    Distinct from ``xg_side_pair`` (real xG only, proxies rejected): this is the
    "does this fixture have xG data at all" test the owner's XG_BACKED board
    slip asks for ("only fixture with xG data present"), so the proxy tiers
    (gismo-proxy / gismo-proxy-recent5 / google_ai) count as present. A side
    with only ``npxgf`` and no ``npxga`` still reads its xGF/xGA here — the
    stored xg object always carries both.
    """
    x = ev.get("xg") or {}
    for side in ("home", "away"):
        s = x.get(side)
        if not isinstance(s, dict):
            return False
        if num(s.get("xgf")) is None or num(s.get("xga")) is None:
            return False
    return True


def fam_xg(ev: dict, mu, wiring: bool = True) -> dict | None:
    """xG(real) family (§3.5). §23.12 (E11, normative only): npxG when both
    halves exist (``xg_side_pair``); ``wiring`` False = the legacy xGF/xGA read."""
    x = ev.get("xg") or {}
    if not wiring:
        h, a = x.get("home") or {}, x.get("away") or {}
        if not (xg_side_real(h) and xg_side_real(a)):
            return None
        lh, la = lam_mult(h["xgf"], h["xga"], a["xgf"], a["xga"], mu, _FAM["xg_hfa"])
        return dict(lh=lh, la=la, w=_FAM["xg_weight"], n=_FAM["xg_nominal_n"])
    hp, ap = xg_side_pair(x.get("home")), xg_side_pair(x.get("away"))
    if hp is None or ap is None:
        return None
    lh, la = lam_mult(hp[0], hp[1], ap[0], ap[1], mu, _FAM["xg_hfa"])
    return dict(lh=lh, la=la, w=_FAM["xg_weight"], n=_FAM["xg_nominal_n"])


def fam_h2h(ev: dict, mu, now: datetime, fixed: bool = False) -> dict | None:
    """H2H family (§3.6). ``fixed`` = the §16.8 orientation (normative)."""
    h = stats_of(ev).get("h2h") or {}
    gh = ga = n = 0
    window = _FAM["h2h_max_years"] * 365 * 86400
    ts = now.timestamp()
    for m in h.get("matches") or []:
        uts = m.get("uts")
        if not uts or (ts - uts) > window:
            continue
        if num(m.get("home_goals")) is None or num(m.get("away_goals")) is None:
            continue
        if fixed:
            o = h2h_orient(m.get("home_team"), m.get("away_team"), ev.get("home"), ev.get("away"))
            if o == 1:
                gh += m["home_goals"]; ga += m["away_goals"]; n += 1
            elif o == -1:
                gh += m["away_goals"]; ga += m["home_goals"]; n += 1
        elif same_team(m.get("home_team"), ev.get("home")) and not same_team(m.get("home_team"), ev.get("away")):
            gh += m["home_goals"]; ga += m["away_goals"]; n += 1
        elif same_team(m.get("away_team"), ev.get("home")) and not same_team(m.get("away_team"), ev.get("away")):
            gh += m["away_goals"]; ga += m["home_goals"]; n += 1
    if n < _FAM["h2h_min_meetings"]:
        return None
    k, (hh, ha) = _FAM["h2h_shrink_k"], _FAM["h2h_mu_hfa"]
    cap = _FAM["h2h_weight_cap_meetings"]
    return dict(lh=shrink(gh / n, n, mu * hh, k), la=shrink(ga / n, n, mu * ha, k),
                w=_FAM["h2h_weight_base"] * min(n, cap) / cap, n=n)


def fam_table(ev: dict, season: dict | None) -> dict | None:
    """Results-only: points per game + last-5 form points (spec §3.7). Uses the
    Season family's UNCALIBRATED lambdas, so call before calibration."""
    if not season or None in season["ppg"]:
        return None
    fm = stats_of(ev).get("form") or {}
    fp = []
    for s in ("home", "away"):
        t = fm.get(s) or {}
        fp.append(((num(t.get("w")) or 0) * 3 + (num(t.get("d")) or 0)) / 5 if t.get("last5") else None)
    # §23.12 (E1): own-venue PPGs already contain home advantage, so the home
    # constant is not added on top of them (season["ppg_venue"]).
    sup = (_FAM["table_ppg_coef"] * (season["ppg"][0] - season["ppg"][1])
           + (_FAM["table_form_coef"] * (fp[0] - fp[1]) if None not in fp else 0)
           + (0.0 if season.get("ppg_venue") else _FAM["table_home_const"]))
    T = season["lh"] + season["la"]
    floor = _FAM["table_lambda_floor"]
    return dict(lh=max(floor, (T + sup) / 2), la=max(floor, (T - sup) / 2), w=_FAM["table_weight"],
                n=season["n"], results_only=True)


def independent_sources(names) -> int:
    """§23.12 (E1) applicable families counted by DATA SOURCE: SeasonVenue and
    Season both read the league table, so together they count once."""
    return len({SEASON if n == SEASON_VENUE else n for n in names})


def _famf(key: str, default: float) -> float:
    """A numeric ``families.*`` threshold, or ``default`` when absent/mistyped."""
    try:
        return float(_FAM.get(key, default))
    except (TypeError, ValueError):
        return float(default)


def availability_side(ev: dict, side: str) -> dict:
    """§23.12 (2026-10-17.1, E7/D6) one side's availability, merged.

    D6 writes the gismo availability block to ``stats.availability.<side>``
    (``keyPlayerPresent``, ``missing``, ``doubtful``, ``missing_usual_starters``,
    ``missing_top_scorer``, ``formation``, ``confirmed_xi``); the older external
    table writes the event-level ``availability.<side>`` (``keyPlayerPresent``,
    ``idx``). D6 is primary, the external block the per-key fallback (plan D6
    merge order). A sidecar without ``stats.availability`` reads exactly the
    event-level block, as before."""
    out: dict = {}
    ext = (ev.get("availability") or {}) if isinstance(ev.get("availability"), dict) else {}
    gis = stats_of(ev).get("availability") or {}
    for blk in (ext.get(side), gis.get(side) if isinstance(gis, dict) else None):
        if isinstance(blk, dict):
            out.update({k: v for k, v in blk.items() if v is not None})
    return out


def context_signals(ev: dict) -> list[tuple[str, str]]:
    """``[(signal, favoured side)]`` for the votes-only Context family (§3.8).

    §23.12 (2026-10-17.1) adds the signals D1-D10 make possible: ``trend``
    (league-position move over the last 5 rounds, E5), ``missing_starters``
    (E7), ``rotation`` (a congested side's opponent, E8), ``travel`` and
    ``altitude`` (E9), ``dominance`` (possession, WS8), ``press`` (PPDA, E11),
    ``streak`` (form streak, WS8) and ``new_manager`` (WS8). A signal whose
    data is absent does not fire. NOT every older sidecar is silent: form
    ``streak`` and ``possession_pct_avg`` were already scraped (the 10-09
    sidecar carries them on 363 / 95 events), so ``streak`` / ``dominance`` can
    fire on historical normative replays. Context is normative-only and
    display/votes-only (w = 0, outside the evidence groups) until the owner
    approves these signals after >= 300 graded rows. Order is fixed."""
    out: list[tuple[str, str]] = []
    st = stats_of(ev)
    cg = st.get("congestion") or {}
    rh, ra = num((cg.get("home") or {}).get("rest_days")), num((cg.get("away") or {}).get("rest_days"))
    if rh is not None and ra is not None and abs(rh - ra) >= _FAM["context_rest_gap_days"]:
        out.append(("rest", "home" if rh > ra else "away"))
    avh, ava = availability_side(ev, "home"), availability_side(ev, "away")
    kh, ka = num(avh.get("keyPlayerPresent")), num(ava.get("keyPlayerPresent"))
    if kh is not None and ka is not None and (kh == 0) != (ka == 0):
        out.append(("key_player", "home" if ka == 0 else "away"))
    # E7: usual starters missing (D6 availability), a gap of >= context_missing_gap.
    mh, ma = num(avh.get("missing_usual_starters")), num(ava.get("missing_usual_starters"))
    if mh is not None and ma is not None and abs(mh - ma) >= _famf("context_missing_gap", 2):
        out.append(("missing_starters", "home" if mh < ma else "away"))
    # E5: D2 position history. trend_last5 = position 5 rounds ago - now.
    ph = st.get("positionHistory") or {}
    th = num((ph.get("home") or {}).get("trend_last5"))
    ta = num((ph.get("away") or {}).get("trend_last5"))
    if th is not None and ta is not None and abs(th - ta) >= _famf("context_trend_gap", 4):
        out.append(("trend", "home" if th > ta else "away"))
    # WS8: form streak (already kept by the parser, previously unused).
    fm = st.get("form") or {}
    fh_, fa_ = num((fm.get("home") or {}).get("streak")), num((fm.get("away") or {}).get("streak"))
    if fh_ is not None and fa_ is not None and abs(fh_ - fa_) >= _famf("context_streak_gap", 4):
        out.append(("streak", "home" if fh_ > fa_ else "away"))
    # E9: travel and altitude both favour the home side.
    cn = st.get("conditions") or {}
    travel = num(cn.get("travel_km"))
    if travel is not None and travel >= _famf("context_travel_km", 1500):
        out.append(("travel", "home"))
    alt, alt_away = num(cn.get("altitude_m")), num(cn.get("away_home_altitude_m"))
    if (alt is not None and alt_away is not None
            and alt >= _famf("context_altitude_m", 1500)
            and alt_away < _famf("context_altitude_low_m", 500)):
        out.append(("altitude", "home"))
    # WS8: possession dominance (10-point share gap).
    pv = st.get("possessionValue") or {}
    dh, da = num((pv.get("home") or {}).get("possession_pct_avg")), num((pv.get("away") or {}).get("possession_pct_avg"))
    if dh is not None and da is not None and abs(dh - da) >= _famf("context_possession_gap", 10.0):
        out.append(("dominance", "home" if dh > da else "away"))
    # E11: PPDA difference (D10), lower PPDA = more aggressive press.
    xg = ev.get("xg") or {}
    qh, qa = num((xg.get("home") or {}).get("ppda")), num((xg.get("away") or {}).get("ppda"))
    if qh is not None and qa is not None and abs(qh - qa) >= _famf("context_press_gap", 2.0):
        out.append(("press", "home" if qh < qa else "away"))
    # E8: a rotation-risky side (D7) tilts toward its opponent.
    for side, opp in (("home", "away"), ("away", "home")):
        if (cg.get(side) or {}).get("rotation_risk"):
            out.append(("rotation", opp))
    # WS8: a manager appointed within 30 days is a mild negative for that side.
    # The scraper writes the appointment age to stats.teamProfiles.<side>.manager_days
    # (and mirrors it to stats.teamInfo.<side>.manager_days, read as the fallback).
    tp, ti = st.get("teamProfiles") or {}, st.get("teamInfo") or {}
    for side, opp in (("home", "away"), ("away", "home")):
        days = num((tp.get(side) or {}).get("manager_days"))
        if days is None:
            days = num((ti.get(side) or {}).get("manager_days"))
        if days is not None and days <= _famf("new_manager_days", 30):
            out.append(("new_manager", opp))
    return out


def conditions_under_vote(ev: dict) -> bool:
    """§23.12 (2026-10-17.1, E9) the bad-weather Under / BTTS-No vote.

    ``True`` when D8's conditions block reports wind at/above
    ``families.context_wind_kmh`` (40 km/h) or heavy rain / snow / storm.
    This is a totals-direction vote only — it never casts a side vote. It is
    recorded in the Under screen's detail (``market_sop.screen``,
    ``detail["conditions_under_vote"]``) as a SUPPORTING vote for the analyst
    and the report: it NEVER changes a verdict (na stays na, fail stays fail;
    §23.12). WS9 (§23.13) added a shadow ``btts_no`` market, but its screen
    does not read this vote, so the BTTS-No half still has no consumer."""
    cn = stats_of(ev).get("conditions") or {}
    wind = num(cn.get("wind_kmh"))
    if wind is not None and wind >= _famf("context_wind_kmh", 40):
        return True
    code = str(cn.get("weather_code") or "").lower()
    return any(w in code for w in ("heavy rain", "snow", "storm"))


def fam_context(ev: dict, season_cal: dict | None) -> dict | None:
    """Votes-only family (w = 0) tilting the CALIBRATED Season lambdas toward the
    side favoured by rest / availability. Not applicable when no signal fires or
    the two signals disagree (spec §3.8, §13.4d)."""
    if not season_cal:
        return None
    sig = context_signals(ev)
    sides = {s for _, s in sig}
    if len(sides) != 1:
        return None
    t = 1 + _FAM["context_tilt"] * len(sig)
    lh, la = season_cal["lh"], season_cal["la"]
    lh, la = (lh * t, la / t) if sides == {"home"} else (lh / t, la * t)
    return dict(lh=lh, la=la, w=_FAM["context_weight"], n=len(sig), results_only=True,
                signals=[f"{name}->{side}" for name, side in sig])


def season_fh_share(ev: dict) -> float | None:
    """§23.12 (2026-10-17.1, E2) the season first-half share, or None.

    Source: the per-side season half totals
    ``stats.seasonHalves.<side>.{goals_p1, goals_p2, matches}``, pooled over both
    sides, when EACH side's sample reaches ``sop.season_rates_min_matches`` (5).
    Otherwise None and the caller keeps the original 5-row estimate (spec E2).
    The league block's half averages are deliberately not used: they describe
    the league, not these two teams."""
    st = stats_of(ev)
    try:
        need = float((METHOD_PARAMS.get("sop") or {}).get("season_rates_min_matches", 5))
    except (AttributeError, TypeError, ValueError):
        need = 5.0
    sh = st.get("seasonHalves") or {}
    if not isinstance(sh, dict):
        return None
    p1 = p2 = 0.0
    for side in ("home", "away"):
        row = sh.get(side) or {}
        g1, g2, n = num(row.get("goals_p1")), num(row.get("goals_p2")), num(row.get("matches"))
        if g1 is None or g2 is None or n is None or n < need:
            return None
        p1 += g1
        p2 += g2
    return p1 / (p1 + p2) if p1 + p2 > 0 else None


def fh_share(ev: dict, wiring: bool = True) -> float:
    """First-half share of goals (spec §3.9); all rows, no recent_n cut.

    §23.12 (E2, normative only — ``wiring``): a season half-split
    (``season_fh_share``) wins when it exists; otherwise the original 5-row
    estimate is used unchanged."""
    fh = season_fh_share(ev) if wiring else None
    if fh is not None:
        lo, hi = _FAM["fh_share_clamp"]
        return min(hi, max(lo, fh))
    rm = stats_of(ev).get("recentMatchDetails") or {}
    fh = ft = 0
    for s in ("home", "away"):
        for m in rm.get(s) or []:
            if m.get("htGf") is not None and m.get("htGa") is not None:
                fh += m["htGf"] + m["htGa"]
                ft += (num(m.get("gf")) or 0) + (num(m.get("ga")) or 0)
    lo, hi = _FAM["fh_share_clamp"]
    w = _FAM["fh_share_prior_weight"]
    return min(hi, max(lo, (_FAM["fh_share_prior"] * w + fh) / (w + ft)))


#: §23.12 (2026-10-17.1, WS8) statscoverage flag -> the family it starves, with the
#: data-quality phrase shown beside a family's not-applicable reason. The flags
#: are the event's own ``statscoverage`` (what Sportradar says the league
#: offers); the same flag->field promises are audited in
#: ``tools/audit_endpoint_coverage.py::COVERAGE_FLAG_TO_FIELD``. Only an explicit
#: ``False`` counts: an absent flag (every pre-10-17 sidecar) says nothing.
#: ``halftimetable`` / ``secondhalftables`` / ``overunderhalftime`` feed no
#: family (the season half-split is an auxiliary value, ``fh_share``), so they
#: have no reason slot and are deliberately not mapped.
COVERAGE_REASONS: dict[str, tuple[tuple[str, str], ...]] = {
    SEASON: (("leaguetable", "league has no league table"),),
    SEASON_VENUE: (("leaguetable", "league has no league table"),),
    TABLE: (("leaguetable", "league has no league table"), ("formtable", "league has no form table")),
    H2H: (("headtohead", "league has no head-to-head data"),),
    SHOTS_PROXY: (("complexstat", "league has no detailed team statistics"),),
}


def coverage_reason(ev: dict, family: str) -> str | None:
    """Data-quality phrase for ``family`` from the event's ``statscoverage`` flags
    that are explicitly False, or None (no flags / nothing starved)."""
    cov = ev.get("statscoverage") if isinstance(ev, dict) else None
    if not isinstance(cov, dict):
        return None
    hits = [why for flag, why in COVERAGE_REASONS.get(family, ()) if cov.get(flag) is False]
    return "; ".join(dict.fromkeys(hits)) or None


def build_families(ev: dict, mu, now: datetime, h2h_fix: bool = False,
                   ratings: dict | None = None, season_min: int | None = None,
                   wiring: bool = True) -> tuple[dict, dict]:
    """``(families, not_applicable_reasons)`` in FAMILY_ORDER (Context is added
    after calibration by the caller). Lambdas are UNCALIBRATED here. ``ratings``
    is the opponent-ratings store (proposal, default None = legacy exactly).
    ``season_min`` overrides ``P.minimums.season_games_min`` (the reference
    profile pins 5 for the 10-09 replay; normative reads the params).

    ``wiring`` (§23.12, PR C WS7) switches on every new data hook: SeasonVenue,
    ShotsProxy, the venue PPG of Table and the league over/under prior. The
    reference profile passes False, so its output cannot move whatever keys a
    sidecar carries (the frozen 10-09 replay stays byte-identical)."""
    se = fam_season(ev, mu, ratings, season_min, wiring)
    nmin = season_min if season_min is not None else _MIN["season_games_min"]
    fams = {SEASON: se, RECENT: fam_recent(ev, mu, ratings), XG: fam_xg(ev, mu, wiring),
            H2H: fam_h2h(ev, mu, now, h2h_fix)}
    fams[TABLE] = fam_table(ev, se)
    if wiring:
        fams[SEASON_VENUE] = fam_season_venue(ev, mu, ratings)
        fams[SHOTS_PROXY] = fam_shots_proxy(ev, mu)
    # Structural vs scrapable: a knockout cup whose endpoint returns no table
    # at all (scraper stamps standings_status=tables_empty) says so explicitly
    # instead of hiding inside the generic minimums wording. Detail-only: the
    # reason stays INSUFFICIENT_DATA and the frozen 10-09 sidecar (no status
    # flags) renders byte-identical reasons, so the reference replay is safe.
    _st_status = (ev.get("statscoverage") or {}).get("standings_status")
    if (se is None and _st_status == "tables_empty"
            and _CUP_LEAGUE.search(str(ev.get("league") or ""))):
        _season_why = "cup has no league table (knockout format)"
    else:
        _season_why = f"played < {nmin} or standings missing"
    reasons = {
        SEASON: _season_why,
        SEASON_VENUE: f"venue played < {_FAM['venue_min_played']} or venue table missing",
        RECENT: f"< {_MIN['recent_records_min']} recent match rows",
        XG: "no real xG on both sides (proxy or missing)",
        H2H: f"< {_FAM['h2h_min_meetings']} meetings within {_FAM['h2h_max_years']} years",
        TABLE: "Season not applicable or points missing",
        SHOTS_PROXY: (f"real xG present, or league conversion / shots on target / goals conceded "
                      f"missing, or < {_FAM['shots_proxy_min_matches']} matches on a side"),
    }
    if not wiring:
        reasons.pop(SEASON_VENUE)
        reasons.pop(SHOTS_PROXY)
    else:
        # §23.12 (WS8): say WHY the league cannot supply the data, from the
        # event's statscoverage flags (normative only — the reference profile's
        # reason strings are frozen).
        for k in list(reasons):
            if fams.get(k):
                continue
            dq = coverage_reason(ev, k)
            if dq:
                reasons[k] = f"{reasons[k]}; data quality: {dq}"
    return ({k: v for k, v in fams.items() if v},
            {k: why for k, why in reasons.items() if not fams.get(k)})


# ── WP3 goals-consistency rates (spec §4.10) ───────────────────────────────
# Pure row readers over ``recentMatchDetails`` rows (``{venue, gf, ga, htGf,
# htGa}``, newest first) plus the season-vs-recent gap. No params are read
# here: thresholds live in ``contract/method_params.json`` (`goals_consistency`)
# and are applied by the caller (``market_scorer``). A row with a missing
# score counts as a miss (not-scored / not-conceded), never as a pass — the
# same convention as the DC12 C7 screen — so short or scoreless data can only
# fail through the caller's explicit na gate, never through a None here.


def _window(rows: Any, window: int) -> list[dict]:
    """First-``window`` recent rows (newest first); non-list input -> []."""
    return list(rows or [])[:window] if isinstance(rows, list) else []


def scored_rate(rows: Any, window: int = 5, min_goals: int = 1) -> float | None:
    """Share of the first-``window`` rows with ``gf >= min_goals``.

    ``None`` only when there are no rows at all (the caller's ``<4 rows`` na
    gate maps short data to pass-through before this is ever judged)."""
    rs = _window(rows, window)
    if not rs:
        return None
    return sum(1 for m in rs if (num(m.get("gf")) or 0) >= min_goals) / len(rs)


def concede_rate(rows: Any, window: int = 5, min_goals: int = 1) -> float | None:
    """Share of the first-``window`` rows with ``ga >= min_goals`` (None when empty)."""
    rs = _window(rows, window)
    if not rs:
        return None
    return sum(1 for m in rs if (num(m.get("ga")) or 0) >= min_goals) / len(rs)


def clean_sheet_rate(rows: Any, window: int = 5) -> float | None:
    """Share of the first-``window`` rows with ``ga == 0`` (missing ga = not clean)."""
    rs = _window(rows, window)
    if not rs:
        return None
    return sum(1 for m in rs if num(m.get("ga")) == 0) / len(rs)


def fh_scored_rate(rows: Any, window: int = 5) -> float | None:
    """First-half equivalent of ``scored_rate``: share with ``htGf >= 1``."""
    rs = _window(rows, window)
    if not rs:
        return None
    return sum(1 for m in rs if (num(m.get("htGf")) or 0) >= 1) / len(rs)


def fh_concede_rate(rows: Any, window: int = 5) -> float | None:
    """First-half equivalent of ``concede_rate``: share with ``htGa >= 1``."""
    rs = _window(rows, window)
    if not rs:
        return None
    return sum(1 for m in rs if (num(m.get("htGa")) or 0) >= 1) / len(rs)


def season_recent_gap(ev: dict, window: int = 5) -> float | None:
    """Pooled season goals/game minus pooled recent goals/game (both teams).

    Season = ``(gf + ga of both standings sides) / (played_h + played_a)``;
    recent = ``sum(gf + ga) / n`` over the first-``window`` recent rows of both
    sides with numeric scores. ``None`` (gate na) when either standings side
    lacks ``played/gf/ga``, when either side has no recent rows at all, or
    when no recent row carries scores. Row-count shortness (``<4`` rows) is the
    caller's na gate; a side with 1-3 rows still returns a number here."""
    st = stats_of(ev).get("standings") or {}
    h, a = st.get("home") or {}, st.get("away") or {}
    ph, gh, ah = num(h.get("played")), num(h.get("gf")), num(h.get("ga"))
    pa, ga_, aa = num(a.get("played")), num(a.get("gf")), num(a.get("ga"))
    if None in (ph, gh, ah, pa, ga_, aa) or ph <= 0 or pa <= 0:
        return None
    rm = stats_of(ev).get("recentMatchDetails") or {}
    pool = []
    for s in ("home", "away"):
        for m in _window(rm.get(s), window):
            f, c = num(m.get("gf")), num(m.get("ga"))
            if f is not None and c is not None:
                pool.append(f + c)
    if not pool:
        return None
    return (gh + ah + ga_ + aa) / (ph + pa) - sum(pool) / len(pool)
