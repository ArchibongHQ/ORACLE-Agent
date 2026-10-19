"""[2026-10-15.1 WS3] Per-market SOP screens (§23.6, plan §6.2).

Plain English: for each allowed goal/BTTS market, a checklist rule asks "does
the real record support this bet?" plus an empirical rule "does the real
record clearly contradict the price?". Each rule returns pass | fail | na;
na = short data (fewer than ``minimums.recent_records_min`` (4) recent rows
on either side, or a missing data piece such as an unpriced book) and passes
through. ``ok`` = no rule failed. Failing candidates stay scored with
``sop_reasons`` (for closest-candidate text) but are not eligible (WS4).

Inputs: ``c`` = scored candidate (``market_id``, ``fair``, ``p_raw``);
``ev`` = sidecar fixture (``stats.recentMatchDetails.{home,away}[:5]`` with
``{venue, gf, ga, htGf, htGa}``, ``stats.h2h``, ``stats.standings``);
``fairs`` = fixture Shin fairs ``{"home_1x2", "away_1x2", "over25"}``
(any missing → na for the rules that need it).

Thresholds are read from ``contract/method_params.json`` (``sop.*``,
``goals_consistency``, ``team_gates``, ``families.h2h_max_years``,
``minimums.recent_records_min``) via ``directive.METHOD_PARAMS``.
Pure functions: no I/O, no engine imports (``market_scorer`` imports this
module lazily inside ``score_fixture`` to avoid a cycle).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .directive import METHOD_PARAMS
from .source_families import conditions_under_vote, h2h_orient, num, recent_rows, stats_of

LOW_SCORING = "LOW_SCORING"
CONSISTENCY = "CONSISTENCY"
SLUMP = "SLUMP"
TEAM_BLANKS = "TEAM_BLANKS"
AWAY_FORM = "AWAY_FORM"
ROUTE_WEAK = "ROUTE_WEAK"
BTTS_FORM = "BTTS_FORM"
GAME_STATE = "GAME_STATE"
EMPIRICAL = "EMPIRICAL"
# §23.13 WS9-D: the specials short-data gate (not a fail, a pass-through).
SPECIALS_SHORT = "SPECIALS_SHORT"
# §23.15 (2026-10-19.2): Under 3.5 / 4.5 need a low-scoring environment.
LOW_ENV = "LOW_ENV"
UNDER_ENV_IDS = ("ou_u35", "ou_u45")


def _sop() -> dict:
    cfg = METHOD_PARAMS.get("sop") or {}
    return cfg if isinstance(cfg, dict) else {}


def _rmin() -> int:
    try:
        return int((METHOD_PARAMS.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError):
        return 4


def _home_away(ev: dict) -> tuple[list, list]:
    """First-5 recent rows per side (newest first)."""
    try:
        return list(recent_rows(ev, "home"))[:5], list(recent_rows(ev, "away"))[:5]
    except (AttributeError, TypeError):
        return [], []


def _season_cfg() -> tuple[bool, float]:
    """§23.12 (E2) ``(enabled, min_matches)`` for the season scoring block."""
    cfg = _sop()
    enabled = bool(cfg.get("season_rates", True))
    try:
        need = float(cfg.get("season_rates_min_matches", 5))
    except (TypeError, ValueError):
        need = 5.0
    return enabled, need


def _side_season_block(ev: dict, side: str) -> dict | None:
    """The side's D3 season scoring/conceding block for its own venue.

    D3 stores ``stats.scoringConceding.<side>`` with ``total`` / ``home`` /
    ``away`` sub-blocks. The home side reads its ``home`` block, the away side
    its ``away`` block. The flat pre-D3 shape (historical 10-13..10-15
    sidecars) is IGNORED, so those replays keep their old verdicts."""
    try:
        blk = (stats_of(ev).get("scoringConceding") or {}).get(side) or {}
    except (AttributeError, TypeError):
        return None
    if not isinstance(blk, dict):
        return None
    venue = "home" if side == "home" else "away"
    sub = blk.get(venue)
    return dict(sub) if isinstance(sub, dict) else None


def season_rates(ev: dict, side: str) -> tuple[float | None, float | None, float] | None:
    """§23.12 (E2) ``(scored_rate, concede_rate, n)`` from the season block, or None.

    The season block is the same quantity the recent rows measure, so its
    ``failed_to_score_rate`` maps to a scored rate (``1 - fts``) and its
    ``clean_sheet_rate`` to a concede rate (``1 - cs``), letting each screen
    apply its OWN existing bar to the extra evidence. None when the block is
    absent, disabled, or its sample is below ``season_rates_min_matches``."""
    enabled, need = _season_cfg()
    if not enabled:
        return None
    blk = _side_season_block(ev, side)
    if not blk:
        return None
    n = num(blk.get("matches"))
    if n is None or n < need:
        return None
    fts, cs = num(blk.get("failed_to_score_rate")), num(blk.get("clean_sheet_rate"))
    scored = None if fts is None else 1.0 - fts
    conceded = None if cs is None else 1.0 - cs
    if scored is None and conceded is None:
        return None
    return scored, conceded, n


def _pool(recent_rate: float | None, recent_n: int, season: float | None, season_n: float) -> float | None:
    """Pool a recent rate with the season evidence (same bar as the caller's).

    The scoringConceding block is a last-10 window (``/10``) that already
    CONTAINS the ``recent_n`` recent rows, so the season rate is weighted by its
    matches beyond them, ``max(season_n - recent_n, 0)`` — a 10-match block adds
    5 new matches to a 5-row window, a 5-match block adds nothing."""
    if season is None:
        return recent_rate
    extra = max(float(season_n) - recent_n, 0.0)
    if recent_rate is None:
        return season if extra > 0 else None
    if extra <= 0:
        return recent_rate
    return (recent_rate * recent_n + season * extra) / (recent_n + extra)


def _short(ev: dict) -> bool:
    """na gate: either side has fewer than ``recent_records_min`` (4) rows."""
    rh, ra = _home_away(ev)
    return len(rh) < _rmin() or len(ra) < _rmin()


def _scored(rows: list, need: int = 1) -> int:
    """Count of rows with ``gf >= need`` (missing score = miss, never pass)."""
    return sum(1 for m in rows if (num((m or {}).get("gf")) or 0) >= need)


def _conceded(rows: list, need: int = 1) -> int:
    return sum(1 for m in rows if (num((m or {}).get("ga")) or 0) >= need)


def _clean(rows: list) -> int:
    """Opponent clean sheets: rows with ``ga == 0`` (missing = not clean)."""
    return sum(1 for m in rows if num((m or {}).get("ga")) == 0)


def _scored_rate(rows: list) -> float | None:
    if not rows:
        return None
    return sum(1 for m in rows if (num((m or {}).get("gf")) or 0) >= 1) / len(rows)


def _concede_rate(rows: list) -> float | None:
    if not rows:
        return None
    return sum(1 for m in rows if (num((m or {}).get("ga")) or 0) >= 1) / len(rows)


def _now_ts(now: Any = None) -> float:
    """Run clock as a UNIX timestamp: ``now`` may be a datetime, a number or
    None (wall clock). The engine passes the run's NOW (``--now`` on replays)."""
    if now is None:
        return datetime.now(timezone.utc).timestamp()
    if isinstance(now, datetime):
        return (now if now.tzinfo else now.replace(tzinfo=timezone.utc)).timestamp()
    return float(now)


def _h2h_oriented(ev: dict, now: Any = None) -> list[tuple[float, float]]:
    """``[(fh, fa)]``: fixture-home / fixture-away goals per oriented meeting.

    Only meetings with numeric scores and a successful §16.8 orientation
    (``h2h_orient != 0``) count. Time window = ``families.h2h_max_years``
    before NOW (the run clock), exactly as ``source_families.fam_h2h`` and the
    verifier; meetings without a ``uts`` timestamp are skipped.
    """
    try:
        max_years = float((METHOD_PARAMS.get("families") or {}).get("h2h_max_years", 6))
    except (TypeError, ValueError):
        max_years = 6.0
    window = max_years * 365 * 86400
    ts = _now_ts(now)
    home = (ev or {}).get("home")
    away = (ev or {}).get("away")
    try:
        matches = (((ev or {}).get("stats") or {}).get("h2h") or {}).get("matches") or []
    except (AttributeError, TypeError):
        return []
    out: list[tuple[float, float]] = []
    for m in matches:
        if not isinstance(m, dict):
            continue
        hg, ag = num(m.get("home_goals")), num(m.get("away_goals"))
        if hg is None or ag is None:
            continue
        uts = num(m.get("uts"))
        if not uts or ts - uts > window:
            continue
        try:
            o = h2h_orient(m.get("home_team"), m.get("away_team"), home, away)
        except (AttributeError, TypeError):
            continue
        if o == 1:
            out.append((hg, ag))
        elif o == -1:
            out.append((ag, hg))
    return out


def _gc_cfg() -> dict:
    cfg = METHOD_PARAMS.get("goals_consistency") or {}
    if not isinstance(cfg, dict):
        cfg = {}
    def _int(key: str, default: int) -> int:
        try:
            return int(cfg.get(key, default))
        except (TypeError, ValueError):
            return default
    def _float(key: str, default: float) -> float:
        try:
            return float(cfg.get(key, default))
        except (TypeError, ValueError):
            return default
    return {"scored_min": _int("scored_min", 3), "concede_min": _int("concede_min", 3),
            "window_n": _int("window_n", 5), "slump_gap": _float("slump_gap", 0.8)}


def _tg_cfg() -> dict:
    cfg = METHOD_PARAMS.get("team_gates") or {}
    if not isinstance(cfg, dict):
        cfg = {}
    try:
        scored = int(float(cfg.get("away_over_min_scored", 3)))
    except (TypeError, ValueError):
        scored = 3
    return {"away_over_min_scored": scored}


def _season_recent_gap(ev: dict, window: int = 5) -> float | None:
    """Pooled season goals/game minus pooled recent goals/game (both teams)."""
    try:
        from .source_families import season_recent_gap as _gap
        return _gap(ev, window)
    except (ImportError, AttributeError, TypeError):
        return None


# ── specific rules (each returns "pass" | "fail" | "na") ─────────────────────

def _rule_over_low(ev: dict) -> str:
    """``ou_o15`` / ``ou_o2``: one side ≥ strong (0.8) AND the other ≥ 0.4."""
    if _short(ev):
        return "na"
    cfg = (_sop().get("over_low") or {})
    try:
        strong = float(cfg.get("strong_side_scored_rate_min", 0.8))
    except (TypeError, ValueError):
        strong = 0.8
    try:
        other = float(cfg.get("other_side_scored_rate_min", 0.4))
    except (TypeError, ValueError):
        other = 0.4
    rh, ra = _home_away(ev)
    h, a = _scored_rate(rh), _scored_rate(ra)
    if h is None or a is None:
        return "na"
    hi, lo = (h, a) if h >= a else (a, h)
    return "pass" if (hi >= strong and lo >= other) else "fail"


def _rule_match_over(ev: dict) -> str:
    """``ou_o25`` / ``ou_o3``: §4.10 rules 2+3 (both score ≥60%, a miser veto)."""
    if _short(ev):
        return "na"
    cfg = _gc_cfg()
    bar = cfg["scored_min"] / cfg["window_n"]
    rh, ra = _home_away(ev)
    for rows in (rh, ra):
        rate = _scored_rate(rows[:cfg["window_n"]])
        if rate is not None and rate < bar:
            return "fail"
    regular = []
    for rows in (rh, ra):
        n = sum(1 for m in rows[:cfg["window_n"]] if (num((m or {}).get("ga")) or 0) >= 1)
        regular.append(n >= cfg["concede_min"])
    return "pass" if any(regular) else "fail"


def _rule_under(ev: dict) -> str:
    """``ou_u35`` / ``ou_u45``: §4.10 rule 4 (false-unders guard).

    §23.12 (E9): the bad-weather vote (``conditions_under_vote``) never changes
    this verdict (no na/fail is converted); ``screen`` only records it in the
    detail as a supporting vote for the analyst and the report."""
    if _short(ev):
        return "na"
    cfg = _gc_cfg()
    gap = _season_recent_gap(ev, cfg["window_n"])
    if gap is None:
        return "na"
    return "fail" if gap > cfg["slump_gap"] else "pass"


def _under_env_cfg() -> tuple[bool, dict, dict]:
    """§23.15 ``(enabled, fair_min, family_total_max)`` from ``sop.under_env``."""
    cfg = _sop().get("under_env") or {}
    if not isinstance(cfg, dict):
        return False, {}, {}
    fmin = cfg.get("fair_min") if isinstance(cfg.get("fair_min"), dict) else {}
    tmax = cfg.get("family_total_max") if isinstance(cfg.get("family_total_max"), dict) else {}
    return bool(cfg.get("enabled", False)), fmin, tmax


def family_total(families: dict | None, name: str) -> float | None:
    """Expected match total ``lh + la`` of one built family, or None when absent."""
    f = (families or {}).get(name)
    if not isinstance(f, dict):
        return None
    lh, la = num(f.get("lh")), num(f.get("la"))
    return None if lh is None or la is None else lh + la


def _rule_under_env(c: dict, families: dict | None) -> tuple[str, dict | None]:
    """``ou_u35`` / ``ou_u45`` (§23.15): the game must look low-scoring.

    Fail when the market's de-vigged fair for the leg is below
    ``sop.under_env.fair_min[id]`` (the bookmaker does not see a low-scoring
    game), OR when the Season or the Recent5 family's expected total
    (``lh + la``) is above ``sop.under_env.family_total_max[id]``, OR when either
    family is missing (no evidence of a low-scoring game = no Under). Boundaries
    pass. na when the switch is off, the id has no threshold, or the caller
    passed no family view at all (``families is None``: direct unit callers; the
    live scorer always passes the fixture's families). Not gated on short data."""
    mid = (c or {}).get("market_id")
    enabled, fmin, tmax = _under_env_cfg()
    if not enabled or mid not in UNDER_ENV_IDS or mid not in fmin or mid not in tmax or families is None:
        return "na", None
    try:
        f_min, t_max = float(fmin[mid]), float(tmax[mid])
    except (TypeError, ValueError):
        return "na", None
    fair = num((c or {}).get("fair"))
    s_tot, r_tot = family_total(families, "Season"), family_total(families, "Recent5")
    why = []
    if fair is None or fair < f_min:
        why.append("fair")
    if s_tot is None or s_tot > t_max:
        why.append("Season")
    if r_tot is None or r_tot > t_max:
        why.append("Recent5")
    info = {"fair": fair, "fair_min": f_min, "season_total": s_tot, "recent5_total": r_tot,
            "family_total_max": t_max, "failed_on": why}
    return ("fail" if why else "pass"), info


def _rule_team_over05(ev: dict, market_id: str) -> str:
    """``tth_o05`` / ``tta_o05``: backed scored ≥4/5 AND opp clean ≤2/5.

    §23.12 (E2): the side's season block is then pooled in on each side of the
    same bar (backed scored, opponent clean). The bars are RATES over the
    5-match window (``need / window_n``, ``max_clean / window_n``), so a 4-row
    side is not held to 4/4 = 1.0 and more evidence cannot turn a pass that the
    rows support into a fail by a moving bar. The season evidence can only
    tighten the screen."""
    if _short(ev):
        return "na"
    cfg = (_sop().get("team_over05") or {})
    try:
        need = int(cfg.get("backed_scored_min", 4))
    except (TypeError, ValueError):
        need = 4
    try:
        max_clean = int(cfg.get("opp_clean_sheets_max", 2))
    except (TypeError, ValueError):
        max_clean = 2
    rh, ra = _home_away(ev)
    if market_id == "tth_o05":
        backed, opp, back_side, opp_side = rh, ra, "home", "away"
    elif market_id == "tta_o05":
        backed, opp, back_side, opp_side = ra, rh, "away", "home"
    else:
        return "na"
    if _scored(backed, 1) < need:
        return "fail"
    if _clean(opp) > max_clean:
        return "fail"
    win = _gc_cfg()["window_n"]
    s_back, s_opp = season_rates(ev, back_side), season_rates(ev, opp_side)
    if s_back is not None and s_back[0] is not None and backed:
        if _pool(_scored(backed, 1) / len(backed), len(backed), s_back[0], s_back[2]) < need / win:
            return "fail"
    if s_opp is not None and s_opp[1] is not None and opp:
        clean_season = 1.0 - s_opp[1]
        if _pool(_clean(opp) / len(opp), len(opp), clean_season, s_opp[2]) > max_clean / win:
            return "fail"
    return "pass"


def _rule_team_o15_home(ev: dict) -> str:
    """``tth_o15``: §4.10 rule 1 (home scores 2+ in ≥3 of last-5 at home)."""
    if _short(ev):
        return "na"
    cfg = _gc_cfg()
    rh, _ = _home_away(ev)
    venue_rows = [m for m in rh[:cfg["window_n"]] if (m or {}).get("venue") == "home"]
    if not venue_rows:
        return "na"
    hits = sum(1 for m in venue_rows if (num(m.get("gf")) or 0) >= 2)
    return "pass" if hits >= cfg["scored_min"] else "fail"


def _rule_team_o15_away(ev: dict) -> str:
    """``tta_o15``: §4.11 rule 1 (away form) only, no price bar.

    The vote-edge bar (rule 2, ``team_gates.away_over_min_edge``) is enforced
    after votes by ``market_scorer.team_gate_ok`` (``team_gate_ok``), not here.
    No away-venue rows = na.
    """
    if _short(ev):
        return "na"
    tcfg = _tg_cfg()
    _, ra = _home_away(ev)
    venue_rows = [m for m in ra[:5] if (m or {}).get("venue") == "away"]
    if not venue_rows:
        return "na"
    hits = sum(1 for m in venue_rows if (num(m.get("gf")) or 0) >= 2)
    return "pass" if hits >= tcfg["away_over_min_scored"] else "fail"


def _rule_or_over(ev: dict, market_id: str, fairs: dict | None) -> str:
    """``orh25`` / ``ora25``: side fair ≥0.40 OR Over-2.5 fair ≥0.50."""
    cfg = (_sop().get("or_over") or {})
    try:
        side_min = float(cfg.get("side_fair_min", 0.40))
    except (TypeError, ValueError):
        side_min = 0.40
    try:
        o25_min = float(cfg.get("over25_fair_min", 0.50))
    except (TypeError, ValueError):
        o25_min = 0.50
    f = fairs or {}
    side = f.get("home_1x2") if market_id == "orh25" else f.get("away_1x2") if market_id == "ora25" else None
    o25 = f.get("over25")
    try:
        side_f = float(side) if side is not None else None
    except (TypeError, ValueError):
        side_f = None
    try:
        o25_f = float(o25) if o25 is not None else None
    except (TypeError, ValueError):
        o25_f = None
    if side_f is None or o25_f is None:
        return "na"
    return "pass" if (side_f >= side_min or o25_f >= o25_min) else "fail"


def _rule_btts(ev: dict) -> str:
    """``btts_yes``: both score ≥0.6 AND both concede ≥0.6.

    §23.12 (E2): each side's season block is then added as extra evidence on
    both the scored and the conceded leg (same bars, sample-weighted pool). The
    season evidence can only TIGHTEN the screen: a leg the recent rows fail
    stays failed (same convention as ``_rule_team_over05``)."""
    if _short(ev):
        return "na"
    cfg = (_sop().get("btts") or {})
    try:
        smin = float(cfg.get("scored_rate_min", 0.6))
    except (TypeError, ValueError):
        smin = 0.6
    try:
        cmin = float(cfg.get("conceded_rate_min", 0.6))
    except (TypeError, ValueError):
        cmin = 0.6
    rh, ra = _home_away(ev)
    for side, rows in (("home", rh), ("away", ra)):
        if not rows:
            return "na"
        sr, cr = _scored_rate(rows), _concede_rate(rows)
        if sr is None or cr is None:
            return "na"
        if sr < smin or cr < cmin:
            return "fail"
        season = season_rates(ev, side)
        if season is not None:
            s_scored, s_conceded, s_n = season
            sr = _pool(sr, len(rows), s_scored, s_n)
            cr = _pool(cr, len(rows), s_conceded, s_n)
        if sr < smin or cr < cmin:
            return "fail"
    return "pass"


def _rule_btts_no(ev: dict) -> str:
    """``btts_no``: the mirror image of ``_rule_btts`` (audit 2026-10-18).

    The docs (§23.6 / §23.13 WS9-D) define no separate BTTS-No bar, so this is
    the exact complement of the Yes screen with every rate replaced by
    ``1 - rate`` and the Yes bars kept: BTTS-No wins when EITHER side blanks,
    and a side blanks on evidence that it fails to score (``1 - scored_rate``
    >= ``scored_rate_min``) AND its opponent keeps clean sheets
    (``1 - conceded_rate`` >= ``conceded_rate_min``). Pass when either blank
    route clears both bars, fail otherwise; na on short data. No season pooling
    (§23.12 E2 pools the season block into BTTS-Yes and team Over 0.5 only);
    the verifier mirror is ``tools/oracle_verify/sop.py``."""
    if _short(ev):
        return "na"
    cfg = (_sop().get("btts") or {})
    try:
        smin = float(cfg.get("scored_rate_min", 0.6))
    except (TypeError, ValueError):
        smin = 0.6
    try:
        cmin = float(cfg.get("conceded_rate_min", 0.6))
    except (TypeError, ValueError):
        cmin = 0.6
    rh, ra = _home_away(ev)
    if not rh or not ra:
        return "na"
    sh, sa, ch, ca = _scored_rate(rh), _scored_rate(ra), _concede_rate(rh), _concede_rate(ra)
    if None in (sh, sa, ch, ca):
        return "na"
    home_blanks = (1 - sh) >= smin and (1 - ca) >= cmin
    away_blanks = (1 - sa) >= smin and (1 - ch) >= cmin
    return "pass" if (home_blanks or away_blanks) else "fail"


# ── empirical rule ────────────────────────────────────────────────────────────

def _empirical_cfg() -> dict:
    cfg = (_sop().get("empirical") or {})
    try:
        k = float(cfg.get("k_prior", 4))
    except (TypeError, ValueError):
        k = 4.0
    try:
        margin = float(cfg.get("contradict_margin", 0.10))
    except (TypeError, ValueError):
        margin = 0.10
    try:
        min_rows = int(cfg.get("min_rows", 6))
    except (TypeError, ValueError):
        min_rows = 6
    return {"k": k, "margin": margin, "min_rows": min_rows}


def _totals(rows: list) -> list[float | None]:
    """``gf + ga`` per recent row (None when either score is missing)."""
    out = []
    for m in rows:
        f, a = num((m or {}).get("gf")), num((m or {}).get("ga"))
        out.append(f + a if f is not None and a is not None else None)
    return out


def empirical_counts(ev: dict, market_id: str, now: Any = None) -> tuple[int, int, str]:
    """``(hits, n, note)`` for the §6.2 empirical rule.

    ``note`` is ``"na-short"`` when either side has <4 recent rows (the
    caller passes through), else ``"ok"``. Rows with missing FT scores
    count as misses (in ``n``, never hits) except: Asian push totals are
    excluded from ``n``; ``bhu15_no`` rows missing HT scores are excluded.
    """
    rh, ra = _home_away(ev)
    if len(rh) < _rmin() or len(ra) < _rmin():
        return 0, 0, "na-short"
    h2h = _h2h_oriented(ev, now)
    h_tot = _totals(rh)
    a_tot = _totals(ra)

    if market_id == "ou_o15":
        h = n = 0
        for t in h_tot + a_tot:
            n += 1
            if t is not None and t >= 2:
                h += 1
        for fh, fa in h2h:
            n += 1
            if fh + fa >= 2:
                h += 1
        return h, n, "ok"
    if market_id == "ou_o2":
        h = n = 0
        for t in h_tot + a_tot:
            if t is None:
                n += 1
                continue
            if t == 2:
                continue
            n += 1
            if t >= 3:
                h += 1
        for fh, fa in h2h:
            t = fh + fa
            if t == 2:
                continue
            n += 1
            if t >= 3:
                h += 1
        return h, n, "ok"
    if market_id == "ou_o25":
        h = n = 0
        for t in h_tot + a_tot:
            n += 1
            if t is not None and t >= 3:
                h += 1
        for fh, fa in h2h:
            n += 1
            if fh + fa >= 3:
                h += 1
        return h, n, "ok"
    if market_id == "ou_o3":
        h = n = 0
        for t in h_tot + a_tot:
            if t is None:
                n += 1
                continue
            if t == 3:
                continue
            n += 1
            if t >= 4:
                h += 1
        for fh, fa in h2h:
            t = fh + fa
            if t == 3:
                continue
            n += 1
            if t >= 4:
                h += 1
        return h, n, "ok"
    if market_id in ("ou_u35", "ou_u45"):
        limit = 3 if market_id == "ou_u35" else 4
        h = n = 0
        for t in h_tot + a_tot:
            n += 1
            if t is not None and t <= limit:
                h += 1
        for fh, fa in h2h:
            n += 1
            if fh + fa <= limit:
                h += 1
        return h, n, "ok"
    if market_id in ("tth_o05", "tth_o15", "tta_o05", "tta_o15"):
        line = 0.5 if market_id.endswith("_o05") else 1.5
        backed_home = market_id.startswith("tth_")
        hits = n = 0
        backed_rows = rh if backed_home else ra
        opp_rows = ra if backed_home else rh
        for m in backed_rows:
            n += 1
            f = num((m or {}).get("gf"))
            if f is not None and f > line:
                hits += 1
        for m in opp_rows:
            n += 1
            a = num((m or {}).get("ga"))
            if a is not None and a > line:
                hits += 1
        for fh, fa in h2h:
            n += 1
            b = fh if backed_home else fa
            if b > line:
                hits += 1
        return hits, n, "ok"
    if market_id == "btts_yes":
        hits = n = 0
        for m in rh + ra:
            n += 1
            f, a = num((m or {}).get("gf")), num((m or {}).get("ga"))
            if f is not None and a is not None and f >= 1 and a >= 1:
                hits += 1
        for fh, fa in h2h:
            n += 1
            if fh >= 1 and fa >= 1:
                hits += 1
        return hits, n, "ok"
    if market_id == "bhu15_no":
        hits = n = 0
        for m in rh + ra:
            htgf, htga = num((m or {}).get("htGf")), num((m or {}).get("htGa"))
            if htgf is None or htga is None:
                continue
            f, a = num((m or {}).get("gf")), num((m or {}).get("ga"))
            n += 1
            first = htgf + htga >= 2
            if f is None or a is None:
                if first:
                    hits += 1
                continue
            second = (f - htgf) + (a - htga) >= 2
            if first or second:
                hits += 1
        return hits, n, "ok"
    if market_id in ("orh25", "ora25"):
        hits = n = 0
        home_wins = market_id == "orh25"
        for m in rh:
            n += 1
            f, a = num((m or {}).get("gf")), num((m or {}).get("ga"))
            if f is None or a is None:
                continue
            t = f + a
            if home_wins:
                if f > a or t >= 3:
                    hits += 1
            else:
                if a > f or t >= 3:
                    hits += 1
        for m in ra:
            n += 1
            f, a = num((m or {}).get("gf")), num((m or {}).get("ga"))
            if f is None or a is None:
                continue
            t = f + a
            if home_wins:
                if a > f or t >= 3:
                    hits += 1
            else:
                if f > a or t >= 3:
                    hits += 1
        for fh, fa in h2h:
            n += 1
            t = fh + fa
            if home_wins:
                if fh > fa or t >= 3:
                    hits += 1
            else:
                if fa > fh or t >= 3:
                    hits += 1
        return hits, n, "ok"
    return 0, 0, "na-unknown"


def _rule_empirical(ev: dict, c: dict, now: Any = None) -> tuple[str, dict]:
    """Empirical rule: fail iff ``n >= min_rows`` and ``emp <= fair-margin``.

    Returns ``(verdict, detail)`` with ``detail = {hits, n, emp, fair}``.
    na when short data, unknown market, or missing fair.
    """
    mid = (c or {}).get("market_id")
    fair = (c or {}).get("fair")
    try:
        fair_f = float(fair) if fair is not None else None
    except (TypeError, ValueError):
        fair_f = None
    if fair_f is None:
        return "na", {"hits": 0, "n": 0, "emp": None, "fair": None, "note": "na-no-fair"}
    hits, n, note = empirical_counts(ev, mid or "", now)
    cfg = _empirical_cfg()
    if note != "ok":
        return "na", {"hits": hits, "n": n, "emp": None, "fair": fair_f, "note": note}
    if n < cfg["min_rows"]:
        return "na", {"hits": hits, "n": n, "emp": None, "fair": fair_f, "note": "na-few-rows"}
    emp = (hits + cfg["k"] * fair_f) / (n + cfg["k"])
    detail = {"hits": hits, "n": n, "emp": emp, "fair": fair_f, "note": "ok"}
    if emp <= fair_f - cfg["margin"]:
        return "fail", detail
    return "pass", detail


# ── §23.13 WS9-D new-family rules ──────────────────────────────────────────

def _specials_min() -> int:
    """``specials.min_matches`` (5): both sides need this many specials matches."""
    try:
        return int((METHOD_PARAMS.get("specials") or {}).get("min_matches", 5))
    except (TypeError, ValueError):
        return 5


def _specials_n(ev: dict, side: str) -> int | None:
    """``specialsRecent.<side>.n`` or None."""
    try:
        return (stats_of(ev).get("specialsRecent") or {}).get(side, {}).get("n")
    except (AttributeError, TypeError):
        return None


def specials_ready(ev: dict) -> tuple[bool, dict]:
    """``(ready, detail)``: both sides carry ``specialsRecent.n >= min``."""
    need = _specials_min()
    hn, an = _specials_n(ev, "home"), _specials_n(ev, "away")
    detail = {"need": need, "home_n": hn, "away_n": an}
    try:
        ok = int(hn) >= need and int(an) >= need
    except (TypeError, ValueError):
        ok = False
    return ok, detail


def _rule_specials(ev: dict) -> str:
    """Specials markets: ``specialsRecent.n >= min`` both sides, else na."""
    ok, _ = specials_ready(ev)
    return "pass" if ok else "na"


def _rule_results_game_state(ev: dict, fairs: dict | None) -> str:
    """RESULTS markets: the corners game-state favourite check (§20.8 WP6).

    A leg on a strong favourite (1X2 Shin fair at/above
    ``corners.fav_fair_max``) is refused — favourites do not cover results
    prices. Missing 1X2 book = na (rule cannot be evaluated, passes through).
    """
    try:
        fav_max = float((METHOD_PARAMS.get("corners") or {}).get("fav_fair_max", 0.6))
    except (TypeError, ValueError):
        fav_max = 0.6
    f = fairs or {}
    try:
        hf = float(f.get("home_1x2")) if f.get("home_1x2") is not None else None
        af = float(f.get("away_1x2")) if f.get("away_1x2") is not None else None
    except (TypeError, ValueError):
        return "na"
    if hf is None or af is None:
        return "na"
    if max(hf, af) >= fav_max:
        return "fail"
    return "pass"


# ── entry point ───────────────────────────────────────────────────────────────

def screen(c: dict, ev: dict, fairs: dict | None, now: Any = None,
           families: dict | None = None) -> dict:
    """``{"ok", "reasons", "detail"}`` for one live goal/BTTS candidate.

    Each applicable rule returns pass | fail | na; na passes through.
    ``ok`` = no rule failed. Corner ids pass through here (``GAME_STATE``
    lives in ``corners_slip.score_corners`` as ``game_state_ok``).
    Unknown ids pass through. ``now`` = the run clock (datetime / UNIX ts /
    None = wall clock) anchoring the H2H window of the empirical rule.
    ``families`` = the fixture's built (calibrated) families ``{name: {lh, la,
    ...}}``, read by the §23.15 ``LOW_ENV`` Under rule (None = not supplied).
    """
    mid = (c or {}).get("market_id") or ""
    try:
        corner_prefixes = tuple((METHOD_PARAMS.get("allowed_markets") or {}).get("corner_prefixes") or ())
    except (AttributeError, TypeError):
        corner_prefixes = ()
    if corner_prefixes and mid.startswith(corner_prefixes):
        return {"ok": True, "reasons": [], "detail": {"note": "corner-passthrough"}}
    reasons: list[str] = []
    detail: dict[str, Any] = {}
    verdicts: dict[str, str] = {}

    def _apply(rule: str, reason: str, info: Any = None) -> None:
        verdicts[reason] = rule
        if info is not None:
            detail[reason] = info
        if rule == "fail":
            reasons.append(reason)

    if mid in ("ou_o15", "ou_o2"):
        _apply(_rule_over_low(ev), LOW_SCORING)
    elif mid in ("ou_o25", "ou_o3"):
        _apply(_rule_match_over(ev), CONSISTENCY)
    elif mid in ("ou_u35", "ou_u45"):
        _apply(_rule_under(ev), SLUMP)
        _v, _info = _rule_under_env(c or {}, families)    # §23.15 low-scoring environment
        _apply(_v, LOW_ENV, _info)
        if conditions_under_vote(ev):          # §23.12 (E9) supporting vote, shown
            detail["conditions_under_vote"] = True
    elif mid in ("tth_o05", "tta_o05"):
        _apply(_rule_team_over05(ev, mid), TEAM_BLANKS)
    elif mid == "tth_o15":
        _apply(_rule_team_o15_home(ev), CONSISTENCY)
    elif mid == "tta_o15":
        _apply(_rule_team_o15_away(ev), AWAY_FORM)
    elif mid in ("orh25", "ora25"):
        _apply(_rule_or_over(ev, mid, fairs), ROUTE_WEAK)
    elif mid == "btts_yes":
        _apply(_rule_btts(ev), BTTS_FORM)
    elif mid in ("ou_o05", "ou_o35", "fh_o05", "tth_o25", "tta_o25"):
        # §23.13 WS9-B re-enabled goal rows: same screens as their neighbours.
        if mid in ("ou_o05", "fh_o05"):
            _apply(_rule_over_low(ev), LOW_SCORING)
        else:
            _apply(_rule_match_over(ev), CONSISTENCY)
    elif mid in ("btts_no", "cs_h", "cs_a", "wtn_h", "wtn_a"):
        # §23.13 WS9-D defence: the mirrored BTTS form screen for BTTS-No
        # (``_rule_btts_no``), the match-over consistency for CS/WTN (a
        # favourite that ships goals cannot keep a clean sheet).
        if mid == "btts_no":
            _apply(_rule_btts_no(ev), BTTS_FORM)
        else:
            _apply(_rule_match_over(ev), CONSISTENCY)
    elif mid in ("x12_h", "x12_a", "dnb_h", "dnb_a", "dc_1x", "dc_x2", "dc_12") or mid.startswith("ah_"):
        # §23.13 WS9-D RESULTS: the corners game-state favourite check.
        _apply(_rule_results_game_state(ev, fairs), GAME_STATE)
    elif (mid.startswith(("cor_t_u", "cor_h_u", "cor_a_u", "cor_hcp", "cor_1x2", "cor_1h",
                          "cards_", "offsides_", "fouls_", "shots_", "sot_", "points_", "booking"))):
        # §23.13 WS9-D specials: the specialsRecent.n gate (na on short data).
        v = _rule_specials(ev)
        if v == "na":
            detail["specials_short"] = True
            verdicts[SPECIALS_SHORT] = "na"
        else:
            _apply(v, SPECIALS_SHORT)

    if mid in ("bhu15_no", "ou_o15", "ou_o2", "ou_o25", "ou_o3", "ou_u35",
               "ou_u45", "tth_o05", "tta_o05", "tth_o15", "tta_o15",
               "orh25", "ora25", "btts_yes"):
        v, info = _rule_empirical(ev, c or {}, now)
        _apply(v, EMPIRICAL, info)
    detail["verdicts"] = verdicts
    return {"ok": not reasons, "reasons": reasons, "detail": detail}


__all__ = ["screen", "empirical_counts", "LOW_SCORING", "CONSISTENCY", "SLUMP",
           "TEAM_BLANKS", "AWAY_FORM", "ROUTE_WEAK", "BTTS_FORM", "GAME_STATE",
           "EMPIRICAL", "SPECIALS_SHORT", "specials_ready", "LOW_ENV", "UNDER_ENV_IDS", "family_total"]
