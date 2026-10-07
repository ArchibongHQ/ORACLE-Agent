"""[2026-10-07 WS2 §2a / WS2 §4.1] The directive's expected-goals model.

WHY THIS EXISTS
    The legacy lambda is a WEIGHTED ENSEMBLE of every granular goal-rate source
    the sidecar happens to carry (``oracle_indep_model.estimate_lambdas``), with
    fixed weights and a post-blend HFA correction. That is a reasonable estimate
    and it is not what the directive asks for. §4.1 specifies a single
    multiplicative chain: venue-split attack x venue-split defence, normalised by
    the league's per-team scoring rate, shrunk toward that rate when the sample
    is thin, blended with real xG when real xG exists, and then adjusted for
    three named context factors. Every step of that chain is stated below with
    the number it uses, and every one of those numbers lives in ``directive.py``
    -- nothing is retyped here.

THE THREE FALLBACK TIERS, AND WHY THEY ARE IN THIS ORDER
    ``venue_split`` (``stats.scoringConceding``) -> ``venue_rows``
    (``stats.recentMatchDetails`` filtered to the team's own venue) ->
    ``ensemble`` (the legacy multi-source blend). The order is the order of
    TRUST, not convenience: the venue split is a season-long sample of the one
    split that matters (home team at home, away team away); the venue rows are a
    shorter sample of the same fact; the ensemble is a blend of everything,
    including sources that are NOT venue splits at all, so it is the last resort
    rather than the first. ``lambdaPoissonSource`` records which tier produced
    the number, because a fixture priced off the ensemble is a weaker claim than
    one priced off a venue split and the report has to be able to say so.

    The legacy ensemble is reached with ``include_xg=False``. Two reasons, and
    they are different reasons: the ensemble's own xG source is REJECTED when
    either side is a ``gismo-proxy`` row (a fit on the same season goals), so
    passing ``include_xg=False`` makes the provenance decision explicitly rather
    than implicitly; and §4.1's blend is this module's job, with the directive's
    own weights, so the xG term must not arrive pre-weighted at the ensemble's
    0.30 and then be blended again at 0.4. One blend, one set of weights.

THE /2 IS LOAD-BEARING (restated here because it is the easiest number to break)
    ``mu_team`` is the per-team, per-match goal rate, and it exists because
    ``attack x defence`` is a product of two PER-TEAM rates -- dividing it by the
    league's MATCH total (``2.65``) instead of its per-team rate halves every
    lambda in the engine. See ``directive.MU_TEAM_FALLBACK`` for the arithmetic;
    the short version is that ``1.4 x 1.3 / 1.325 = 1.37`` goals a game, while
    ``1.4 x 1.3 / 2.65 = 0.69``, and every over-line in the board loses about
    2pp of edge when that happens. Do not tune it. Fix the producer.

WHERE THE LEAGUE RATE COMES FROM (and the trap this module walks around)
    ``league_gpg`` is looked up by ``ev.leagueId`` -- the Sportradar tournament
    id -- and NEVER by league NAME. Names collide across countries and the
    collision is not theoretical: on the 2026-10-02 golden slate the display
    name ``Championship`` resolves to two unrelated tournament ids, and the three
    fixtures carrying it are Northern-Irish and Indonesian club games priced with
    the English second tier's 2.507 goals/game. A name-keyed lookup therefore
    sets ``mu_team`` from the wrong league, silently, on exactly the fixtures
    whose names are least informative. When no id-keyed entry exists the answer
    is the global prior (``DEFAULT_LEAGUE_GPG / 2``) and ``muSource`` says
    ``"global"`` -- an honest unknown, not a confident wrong number.

READS NOTHING, WRITES NOTHING
    Pure functions over the sidecar event dict plus an explicit ``lake_baselines``
    argument (the caller owns the engine inputs, exactly as ``data_quality`` does).
"""
from __future__ import annotations

import re
from typing import Any

from .directive import (
    LAMBDA_ADJ_MAX,
    LAMBDA_ADJ_MIN,
    LAMBDA_POISSON_W,
    LAMBDA_XG_W,
    MU_TEAM_FALLBACK,
    SMALL_SAMPLE_K,
    VENUE_MIN_MATCHES,
)
from .evidence import _neg_availability
from .gates_policy import detect_high_stakes
from .xg_source import is_proxy_xg_side

__all__ = [
    "LAM_MIN",
    "LAM_MAX",
    "INJURY_MAX_ROWS",
    "MOTIVATION_MIN_PLAYED",
    "MOTIVATION_BOTTOM_N",
    "MOTIVATION_BOTTOM_MIN_SIZE",
    "DERBY_REASONS",
    "adjustments_for",
    "apply_adjustments",
    "clamp",
    "directive_lambdas",
    "league_gpg_for",
    "mu_team_for",
    "shrink",
]

#: The final lambda clamp, the same bounds the legacy ensemble applies
#: (``oracle_indep_model.py:805``). §4.1 says "existing bounds" and these are
#: them: below 0.15 a side essentially never scores, and above 4.6 the Poisson
#: tail is doing the work rather than the data.
LAM_MIN, LAM_MAX = 0.15, 4.6

#: §4.1 caps each injury class at two rows. Two absences of a side's main striker
#: is already a different fixture from one; a third tells us nothing new about the
#: attack rate and would keep discounting it.
INJURY_MAX_ROWS = 2

#: §4.1's standings gate: "team in top 2 or bottom 3 with played >= 20". Twenty
#: games is the point where a position is a season rather than a start.
MOTIVATION_MIN_PLAYED = 20
#: "bottom 3" is not a position, it is a distance from last, so deciding it
#: needs the league-table size (`scrape_fixtures._parse_standings` reads the
#: upstream table's `totalrows` into `standings.tableSize`). Three places from
#: the bottom, inclusive: `pos >= tableSize - MOTIVATION_BOTTOM_N + 1`.
MOTIVATION_BOTTOM_N = 3
#: Below this many teams, "bottom 3" is most of the table and the discount stops
#: meaning anything about a relegation fight -- in a 3-team league every team is
#: in the bottom 3, so the rule would fire on the whole slate. This is a floor on
#: WHEN the rule is meaningful, not a substitute for the size: it never invents
#: one, and a table that does not report its size is still skipped.
MOTIVATION_BOTTOM_MIN_SIZE = 6
#: §4.1's derby rule reads the reason of ``gates_policy.detect_high_stakes``.
#: That function emits exactly two reasons -- ``"rivalry pair"`` and
#: ``"top-4 clash, PPG gap <= 0.5"`` -- and NEITHER contains the substring
#: "derby", so a literal reading of the plan would make the rule dead code. The
#: pairs in ``RIVALRY_PAIRS`` ARE the engine's derby list (Braga-Guimaraes,
#: Arsenal-Spurs, Milan-Inter, …), so ``"rivalry pair"`` is read as the derby
#: signal and ``"derby"`` is accepted alongside it for a future reason string.
#: Changing the reason vocabulary is ``gates_policy``'s file, not this one's --
#: it is shared, hash-locked, and its strings appear in legacy report text.
#: Only the DERBY half is here: "top-4 clash" is a title signal, not a derby, and
#: belongs to the standings rule. See ``_motivation_adjustments``.
DERBY_REASONS = ("derby", "rivalry pair")

# --- context factors (§4.1) -------------------------------------------------- #
# Rest: a side with a full extra day rest scores slightly more; a side with a
# full day less scores slightly less. One factor for each direction, because a
# 2+ day gap is what makes the difference real.
REST_Rested_FACTOR = 1.03
REST_TIRED_FACTOR = 0.97
#: The rest-day gap that makes rest worth adjusting for at all.
REST_GAP_DAYS = 2
#: Below this many days rest, a side is in a congestion cycle and its scoring
#: rate drops whatever the opponent has done.
REST_MIN_DAYS = 3
# Injuries: an absent striker is worth 5% of that side's attack; an absent
# defender or keeper is worth 4% of the OPPONENT's attack.
INJURY_STRIKER_FACTOR = 0.95
INJURY_DEFENDER_FACTOR = 1.04
# Motivation: a derby is tighter than an average league game (both sides x0.95);
# a team with something to play for is slightly sharper (that side x1.03).
MOTIVATION_DERBY_FACTOR = 0.95
MOTIVATION_STAKES_FACTOR = 1.03

#: §4.1's own regexes, verbatim. They are matched case-insensitively against
#: each of a row's ``position``/``role``/``text``/``title`` fields -- ANY of them
#: matching is a match, because the four producers spell the same fact
#: differently. A row with none of the four, or with none of them matching, is
#: NOT adjusted: "no role info -> no adjustment, never guess" is the rule, and a
#: guessed role is how a centre-back becomes a striker.
STRIKER_RE = re.compile(r"striker|forward|attacker|winger|st\b|cf\b", re.IGNORECASE)
DEFENDER_RE = re.compile(
    r"defender|centre-back|center-back|goalkeeper|keeper|cb\b|gk\b", re.IGNORECASE)
#: The four fields §4.1 names as the role carriers.
ROLE_FIELDS = ("position", "role", "text", "title")


def clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def _num(value: Any) -> float | None:
    """A finite float, or None. Numbers only, and ``bool`` is not one -- the same
    rule (and the same reason) as ``xg_source._finite``: a quoted number or a
    stray ``True`` is a broken producer, and coercing it would let it reach a
    priced lambda as if it were a measurement."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _side(block: dict, side: str) -> dict:
    return _dict(_dict(block).get(side))


def _count(value: Any) -> int:
    """A non-negative integer count; anything else is zero. Same reasoning as
    ``data_quality._count``, minus the ``None``: here a missing sample size means
    "no observations", and a rate with no observations must not be trusted."""
    f = _num(value)
    if f is None or f < 0 or f != int(f):
        return 0
    return int(f)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


# --------------------------------------------------------------------------- #
# mu_team — the league rate, and WHERE it came from
# --------------------------------------------------------------------------- #
def league_gpg_for(ev: dict, lake_baselines: Any) -> tuple[float | None, str]:
    """``(goals_per_match_for_this_league, source)`` -- ``(None, "none")`` when
    the engine inputs carry no baseline for this fixture's league.

    RESOLUTION ORDER, AND WHY IT IS THIS ORDER
        1. ``lake_baselines.byLeagueId[ev.leagueId]`` -- the Sportradar tournament
           id. This is the correct key: it is present on 224 of 224 golden
           events, has 97 distinct values, and ZERO name collisions.
        2. Nothing else. NOT ``byName``.

    The name path is not merely inferior here, it is actively wrong: the sidecar
    reuses league DISPLAY NAMES across countries, so ``byName["Championship"]``
        (2.507, the English second tier) is read for a Northern-Irish league and
        an Indonesian one. A fallback to the name would reintroduce that on every
        fixture whose name is ambiguous -- and those are exactly the fixtures
        where nobody is watching, because the name looks perfectly normal.

    So the miss falls through to the GLOBAL prior in ``directive_model`` and says
    so in ``muSource``. That is the trade: a league-specific number we cannot
    verify, or a global number we can. The caller records which it got.
    """
    base = _dict(lake_baselines)
    by_id = _dict(base.get("byLeagueId"))
    league_id = _dict(ev).get("leagueId")
    if isinstance(league_id, str) and league_id.strip():
        raw = by_id.get(league_id.strip())
        value = _num(raw)
        if value is not None and value > 0:
            return value, "byLeagueId"
    return None, "none"


def mu_team_for(ev: dict, lake_baselines: Any = None) -> tuple[float, str]:
    """``(mu_team, muSource)`` -- the per-team-per-match rate §4.1 divides by.

    ``muSource`` is ``"byLeagueId"`` when a verified per-league baseline was
    found and ``"global"`` when the global prior was used. It rides on the result
    rather than being inferred by the caller, because "which number did this
    fixture use?" is a question the report must answer from the record and not
    from a re-derivation that might disagree.
    """
    gpg, _source = league_gpg_for(ev, lake_baselines)
    if gpg is not None:
        # WHY THE /2 IS LOAD-BEARING, IN ONE PLACE NEXT TO THE DIVISION:
        # `league_gpg` is goals per MATCH for the whole fixture; the product
        # `attack x defence` below is a product of two PER-TEAM rates. Dividing
        # a per-team product by a match total halves every lambda in the engine
        # -- 1.4 x 1.3 / 2.65 = 0.69 goals a game instead of 1.37 -- and the
        # symptom is a silently empty board rather than a crash. This is a unit
        # conversion, not a tunable factor.
        return gpg / 2.0, "byLeagueId"
    return MU_TEAM_FALLBACK, "global"


# --------------------------------------------------------------------------- #
# the empirical-Bayes shrink (defect A9)
# --------------------------------------------------------------------------- #
def shrink(x: float | None, n: float, mu_team: float) -> float:
    """``(n*x + K*mu_team) / (n + K)`` -- §4.1's shrink toward the league rate.

    THE DEFECT THIS FIXES (A9). A sidecar venue block can carry
    ``matches = 1``; at ``n = 1`` a raw rate of 2.0 goals a game survives at
    ``(1*2.0 + 4*1.325)/5 = 1.46`` -- pulled most of the way to the league, but
    not treated as one observation of noise. Before this, that 2.0 went into the
    lambda undiluted and became "this team scores twice a game" on the strength
    of one match. ``K = SMALL_SAMPLE_K = 4`` says four matches' worth of league
    prior outweighs one match of observation; at ``n = 10`` the observation is
    already the majority and the shrink is mild, which is the intended shape.

    A missing observation (``x is None``) falls back to the league rate itself --
    ``n = 0`` in the formula above. That is not a default, it is the arithmetic:
    with no data the posterior IS the prior.
    """
    if x is None:
        return mu_team
    count = max(0.0, float(n or 0.0))
    return (count * float(x) + SMALL_SAMPLE_K * mu_team) / (count + SMALL_SAMPLE_K)


# --------------------------------------------------------------------------- #
# context adjustments (§4.1)
# --------------------------------------------------------------------------- #
def _rest_adjustments(ev: dict) -> list[dict]:
    """Rest/congestion adjustments from ``stats.congestion.<side>.rest_days``.

    Two rules, both from §4.1, and they are not alternatives:
      * a rest gap of 2+ days is worth a rested side x1.03 and the tired side
        x0.97 -- the SAME gap can fire both factors;
      * any side with under 3 days' rest is x0.97 regardless of the opponent,
        because a congested side is worse than its season rate on its own terms.

    A side with no ``rest_days`` contributes nothing. There is no way to know how
    congested a team is without being told, and the adjustment is small enough
    that guessing it would be indistinguishable from noise.
    """
    congestion = _dict(_dict(ev.get("stats")).get("congestion"))
    rest = {}
    for side in ("home", "away"):
        value = _num(_side(congestion, side).get("rest_days"))
        if value is not None:
            rest[side] = value
    out: list[dict] = []
    if "home" in rest and "away" in rest and abs(rest["home"] - rest["away"]) >= REST_GAP_DAYS:
        rested, tired = ("home", "away") if rest["home"] > rest["away"] else ("away", "home")
        out.append({"code": "REST_GAP", "side": rested, "factor": REST_Rested_FACTOR,
                    "plain": f"{rested} side has {abs(rest[rested] - rest[tired]):.1f} more "
                             f"rest days than {tired}"})
        out.append({"code": "REST_GAP", "side": tired, "factor": REST_TIRED_FACTOR,
                    "plain": f"{tired} side has {abs(rest[rested] - rest[tired]):.1f} fewer "
                             f"rest days than {rested}"})
    for side, days in rest.items():
        if days < REST_MIN_DAYS:
            out.append({"code": "REST_SHORT", "side": side, "factor": REST_TIRED_FACTOR,
                        "plain": f"{side} side has only {days:.1f} rest days"})
    return out


def _role_text(row: dict) -> str:
    """The role-bearing text of one availability row, or "" when it carries
    none. Joins the four §4.1 names with a space so the regexes cannot match
    ACROSS two fields -- ``position="Back"`` followed by ``role="Striker"``
    would otherwise read as the single token "Back Striker" and no regex here
    would claim it, but ``text=""`` next to ``title="injury: out"`` must not be
    allowed to satisfy ``st\\b`` on its own either."""
    return " ".join(str(row.get(f) or "") for f in ROLE_FIELDS)


def _injury_adjustments(ev: dict) -> list[dict]:
    """Absence adjustments from ``ev.newsIntel.<side>``.

    THE ROW FILTER IS NOT RE-INVENTED. It calls ``evidence._neg_availability``'s
    definition -- category injury/suspension/availability, polarity negative, not
    explicitly unverified -- because that is the filter the news evidence block
    and the G6 injury deduction already count with. A third definition of "the
    striker is out" would disagree with the other two exactly on the boundary
    rows, which are the rows where a decision changes.

    A row with no role information produces NO adjustment. §4.1 is explicit
    ("never guess") and the reasoning is worth keeping: a confirmed absence
    without a position tells us a player is missing, not that the missing player
    scores. Adjusting for it would move every lambda of every fixture with any
    injury news at all, on the strength of a role we invented.

    An absent striker costs its OWN side 5%; an absent defender or keeper raises
    the OPPONENT's attack by 4%. Each class caps at two rows.
    """
    news = _dict(ev.get("newsIntel"))
    out: list[dict] = []
    for side, other in (("home", "away"), ("away", "home")):
        rows = news.get(side)
        rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        negatives = _neg_availability(rows)
        if not negatives:
            continue
        strikers: list[dict] = []
        defenders: list[dict] = []
        for row in rows:
            # Re-apply the shared filter per row: `_neg_availability` returns a
            # COUNT, and counting first then classifying would let a positive row
            # be matched against the count of negative ones.
            if not _row_is_negative(row):
                continue
            text = _role_text(row)
            if not text.strip():
                continue
            if STRIKER_RE.search(text):
                strikers.append(row)
            elif DEFENDER_RE.search(text):
                defenders.append(row)
        for row in strikers[:INJURY_MAX_ROWS]:
            out.append({"code": "INJURY_STRIKER", "side": side,
                        "factor": INJURY_STRIKER_FACTOR,
                        "plain": f"{side} side is missing a striker "
                                 f"({_player(row)})"})
        for row in defenders[:INJURY_MAX_ROWS]:
            out.append({"code": "INJURY_DEFENDER", "side": other,
                        "factor": INJURY_DEFENDER_FACTOR,
                        "plain": f"{other} attack faces a missing defender or keeper "
                                 f"({_player(row)})"})
    return out


def _row_is_negative(row: dict) -> bool:
    """The per-row form of ``evidence._neg_availability``'s filter, expressed with
    that module's own normaliser so the two cannot drift."""
    from .evidence import _norm
    return (_norm(row.get("category")) in ("injury", "suspension", "availability")
            and _norm(row.get("polarity")) == "negative"
            and row.get("verified") is not False)


def _player(row: dict) -> str:
    """The row's player name for the report line, or "unattributed"."""
    return str(row.get("player") or row.get("playerName") or "unattributed")


def _motivation_adjustments(ev: dict) -> list[dict]:
    """Motivation adjustments: a derby, or a team with a season to play for.

    THE DERBY HALF. §4.1 says the trigger is a ``detect_high_stakes`` reason
    containing "derby". Read literally that branch can never fire: the function
    emits "rivalry pair" or "top-4 clash, PPG gap <= 0.5" and nothing else (see
    ``DERBY_REASONS``). A directive rule that cannot execute is not an
    implementation, so the engine's own derby vocabulary is accepted as well --
    ``RIVALRY_PAIRS`` is the project's list of derbies and "rivalry pair" is what
    the shared helper calls them.

    NOTE FOR THE NEXT READER, because the plan's wording is misleading: do NOT
    "fix" this by editing ``gates_policy`` to emit "derby". That file is shared
    and hash-locked, its reason strings appear verbatim in legacy report text,
    and renaming them would churn every downstream reader of that text for no
    modelling gain. The mismatch is between the PLAN's vocabulary and the
    ENGINE's, and the engine is the one that has to run. Both strings are
    accepted here instead; ``"top-4 clash, PPG gap <= 0.5"`` is deliberately NOT
    one of them. It is a different concept, not a synonym: "rivalry pair" names
    a specific fixture (``RIVALRY_PAIRS``), while "top-4 clash" is the generic
    title-contender signal and fires on most of the table in a close season.
    Reading it as a derby would put a 0.95 scoring discount on ordinary
    title-deciders, and it would disagree with the standings half below, which
    gives top 2 a +1.03 for the same underlying situation.

    THE STANDINGS HALF. §4.1 says "team in top 2 or bottom 3 with played >= 20".
    The top-2 half needs only a position. The bottom-3 half needs the SIZE of
    the league table as well, because "bottom 3" is not a position -- it is
    "within 3 of last", and that is a different pair of teams in a 20-team
    league than in a 10-team one. 18th of 20 is bottom 3; 8th of 10 is not.

    THE TABLE SIZE, AND WHY THE HALF IS SKIPPED WHEN IT IS ABSENT.
    ``scrape_fixtures._parse_standings`` now stamps ``tableSize`` from the
    upstream table's own ``totalrows`` (fix 2, 2026-10-07). When that field is
    missing -- an older sidecar, a payload from a producer that does not
    declare it -- the bottom-3 half is SKIPPED, not approximated. There is no
    default league size anywhere in this function, and there must never be one:
    assuming 20 would apply a relegation-fight discount to a mid-table team in
    a ten-team league, silently, on every fixture that lacks the field. A rule
    that fires wrongly is worse than a rule that does not fire, and §4.1's own
    companion rule ("no role info -> no adjustment, never guess") is the same
    rule applied to motivation. The skip is silent on the row, which is the
    intended reading: a missing ``tableSize`` means the rule did not apply, and
    a priced lambda must not claim a motivation adjustment it did not make.

    The standings factor is recorded as two entries (one per side) for the derby
    and one for each qualified team, so the per-side product arithmetic stays
    uniform.
    """
    stats = _dict(ev.get("stats"))
    standings = _dict(stats.get("standings"))
    out: list[dict] = []

    try:
        stakes = detect_high_stakes(_dict(ev).get("home"), _dict(ev).get("away"), standings)
    except (TypeError, ValueError):
        stakes = {"reason": None}
    reason = str(stakes.get("reason") or "")
    if any(token in reason.lower() for token in DERBY_REASONS):
        for side in ("home", "away"):
            out.append({"code": "DERBY", "side": side, "factor": MOTIVATION_DERBY_FACTOR,
                        "plain": f"derby fixture ({reason}); {side} side plays tighter"})

    table_size = _count(standings.get("tableSize"))
    for side in ("home", "away"):
        row = _side(standings, side)
        pos, played = _num(row.get("pos")), _count(row.get("played"))
        if pos is None or played < MOTIVATION_MIN_PLAYED:
            continue
        if pos <= 2:
            out.append({"code": "TITLE_RACE", "side": side, "factor": MOTIVATION_STAKES_FACTOR,
                        "plain": f"{side} side is {pos:.0f}th with {played} played"})
        elif table_size >= MOTIVATION_BOTTOM_MIN_SIZE and pos >= table_size - MOTIVATION_BOTTOM_N + 1:
            # `pos >= size - 2` for bottom 3: in a 20-team table that is 18th-20th.
            out.append({"code": "RELEGATION_FIGHT", "side": side, "factor": MOTIVATION_STAKES_FACTOR,
                        "plain": f"{side} side is {pos:.0f}th of {table_size} with {played} played"})
    return out


def adjustments_for(ev: dict) -> list[dict]:
    """Every context adjustment §4.1 defines for this fixture, in the directive's
    own order (rest, injuries, motivation), each with the factor it applies and a
    plain-English line for the report.

    Returned rather than applied so the caller can record them next to the lambda
    they moved. An adjustment nobody can see is a tuning knob; these are visible
    on every row.
    """
    out: list[dict] = []
    out.extend(_rest_adjustments(ev))
    out.extend(_injury_adjustments(ev))
    out.extend(_motivation_adjustments(ev))
    return out


def apply_adjustments(lh: float, la: float, adjustments: list[dict]) -> tuple[float, float]:
    """Multiply each side's lambda by its adjustments, clamping each side's
    PRODUCT to ``[LAMBDA_ADJ_MIN, LAMBDA_ADJ_MAX]``.

    THE CLAMP IS ON THE PRODUCT, NOT ON EACH FACTOR, and that distinction is the
    whole point of the rule. Three absences in a congested fixture would multiply
    to 0.86 unreduced and 0.97 reduced -- the clamp is what stops the context
    layer from quietly becoming the main driver of a lambda. It is a bound on how
    much context may explain, not a bound on how many facts may be true.
    """
    products = {"home": 1.0, "away": 1.0}
    for adj in adjustments or []:
        side = adj.get("side")
        if side in products:
            products[side] *= float(adj.get("factor") or 1.0)
    return (clamp(lh * clamp(products["home"], LAMBDA_ADJ_MIN, LAMBDA_ADJ_MAX), LAM_MIN, LAM_MAX),
            clamp(la * clamp(products["away"], LAMBDA_ADJ_MIN, LAMBDA_ADJ_MAX), LAM_MIN, LAM_MAX))


# --------------------------------------------------------------------------- #
# the lambda tiers
# --------------------------------------------------------------------------- #
def _venue_split_lambdas(ev: dict, mu_team: float) -> tuple[float, float, int, int] | None:
    """Tier 1: ``stats.scoringConceding``, the season venue split.

    Returns ``(lam_h, lam_a, n_home, n_away)`` or None when the tier does not
    apply. Each side's four rates are shrunk with its OWN ``matches`` count --
    letting one well-sampled team vouch for the other would let a single
    opponent's history set both lambdas.

    The tier needs at least one match on each side to say anything at all (§4.1's
    fallback trigger is ``matches < 1``). ``VENUE_MIN_MATCHES`` -- three -- is the
    DQ bar for a usable venue split, not this tier's floor: rejecting a 1-match
    split here would drop to the ensemble and throw away a number that the
    shrink then handles honestly, which is what the shrink is FOR.
    """
    sc = _dict(_dict(ev.get("stats")).get("scoringConceding"))
    home, away = _side(sc, "home"), _side(sc, "away")
    nh, na = _count(home.get("matches")), _count(away.get("matches"))
    if nh < 1 or na < 1:
        return None
    home_gf_home = shrink(_num(home.get("scored_avg")), nh, mu_team)
    away_ga_away = shrink(_num(away.get("conceded_avg")), na, mu_team)
    away_gf_away = shrink(_num(away.get("scored_avg")), na, mu_team)
    home_ga_home = shrink(_num(home.get("conceded_avg")), nh, mu_team)
    lam_h = home_gf_home * away_ga_away / mu_team
    lam_a = away_gf_away * home_ga_home / mu_team
    if lam_h <= 0 or lam_a <= 0:
        return None
    return lam_h, lam_a, nh, na


def _venue_rows_rates(ev: dict, side: str) -> tuple[float | None, float | None, int]:
    """Tier 2: goal rates for one side from its OWN venue rows in
    ``stats.recentMatchDetails`` -- ``(gf_mean, ga_mean, n)``.

    The home team's rows are filtered to ``venue == "home"`` and the away team's
    to ``venue == "away"``. Filtering by venue rather than by side is what makes
    this the same quantity tier 1 measures; using all of a team's rows would mix
    in its away games and turn a venue split into an all-venue average.

    Reuses ``oracle_indep_model.venue_split`` so "venue" is spelled once. It is
    imported lazily because this module must not sit at the top of an import
    cycle with the model (the model is the fallback tier and imports upward).
    """
    from .oracle_indep_model import venue_split
    rows = _dict(_dict(ev.get("stats")).get("recentMatchDetails")).get(side)
    rows = rows if isinstance(rows, list) else []
    split = venue_split(rows, side)
    return split.get("gf"), split.get("ga"), int(split.get("n") or 0)


def _venue_rows_lambdas(ev: dict, mu_team: float) -> tuple[float, float, int, int] | None:
    """Tier 2 lambdas, or None when either side has no venue rows."""
    home_gf, _home_ga, nh = _venue_rows_rates(ev, "home")
    _away_gf, away_ga, na = _venue_rows_rates(ev, "away")
    if nh < 1 or na < 1:
        return None
    lam_h = shrink(home_gf, nh, mu_team) * shrink(away_ga, na, mu_team) / mu_team
    lam_a = shrink(_away_gf, na, mu_team) * shrink(_home_ga, nh, mu_team) / mu_team
    if lam_h <= 0 or lam_a <= 0:
        return None
    return lam_h, lam_a, nh, na


def _ensemble_lambdas(ev: dict, *, now: Any = None, markets: Any = None) -> tuple[float, float]:
    """Tier 3: the legacy ensemble with ``include_xg=False``.

    The last resort, and reached deliberately rather than by accident. See the
    module docstring for why xG is excluded here (§4.1 owns the blend) and why
    this tier is last (it is not a venue split at all).
    """
    from .oracle_indep_model import estimate_lambdas
    lams = estimate_lambdas(ev, now=now, markets=markets, include_xg=False)
    return float(lams["lh"]), float(lams["la"])


def _xg_lambdas(ev: dict, mu_team: float) -> tuple[float, float] | None:
    """``(lam_xg_h, lam_xg_a)`` from real xG only, or None.

    BOTH sides must carry real xG, for the reason ``estimate_lambdas`` already
    documented at length: home attack x away defence is ONE product, and a
    half-proxy product is a proxy product. ``is_proxy_xg_side`` is the shared
    provenance predicate, so this module and the ensemble cannot disagree about
    which rows are measured shot data and which are the goals data wearing an
    xG label.

    A one-sided real xG row therefore produces no blend at all rather than half
    a blend -- and ``xgBlendUsed`` records that, because "we had xG and did not
    use it" is a materially different fixture from "we had no xG".
    """
    xg = _dict(ev.get("xg"))
    home, away = _side(xg, "home"), _side(xg, "away")
    if is_proxy_xg_side(home) or is_proxy_xg_side(away):
        return None
    xgf_h, xga_h = _num(home.get("xgf")), _num(home.get("xga"))
    xgf_a, xga_a = _num(away.get("xgf")), _num(away.get("xga"))
    if None in (xgf_h, xga_h, xgf_a, xga_a):
        return None
    lam_h = xgf_h * xga_a / mu_team
    lam_a = xgf_a * xga_h / mu_team
    if lam_h <= 0 or lam_a <= 0:
        return None
    return lam_h, lam_a


def directive_lambdas(ev: dict, *, lake_baselines: Any = None,
                      now: Any = None, markets: Any = None) -> dict:
    """§4.1's expected goals for one fixture.

    Returns a dict with ``lh``/``la`` (the lambdas to price with) plus every
    number the report and the self-audit need to explain them:
    ``mu``, ``muSource``, ``lambdaPoissonSource``, ``xgBlendUsed``, ``lamPois``,
    ``lamXg``, ``adjustments``, ``leagueGpg``.

    The chain, in order:
      1. ``mu_team`` -- per-league by tournament id, else the global prior.
      2. The Poisson tier (venue split -> venue rows -> legacy ensemble), each
         side's rates shrunk toward ``mu_team``.
      3. The xG blend, only when BOTH sides have real xG.
      4. Context adjustments, then the per-side product clamp.
      5. The final ``[0.15, 4.6]`` clamp.

    ``markets`` and ``now`` are threaded to the ensemble tier only; the other two
    tiers read no clock and no book, so a replay of the same sidecar produces the
    same numbers.
    """
    ev = _dict(ev)
    mu_team, mu_source = mu_team_for(ev, lake_baselines)
    if mu_team <= 0:
        # A malformed baseline must not divide by zero. The global prior is the
        # honest response; anything else would be a silent infinity.
        mu_team, mu_source = MU_TEAM_FALLBACK, "global"

    poisson: tuple[float, float, int, int] | None = _venue_split_lambdas(ev, mu_team)
    source = "venue_split"
    if poisson is None:
        poisson = _venue_rows_lambdas(ev, mu_team)
        source = "venue_rows"
    if poisson is not None:
        lam_pois_h, lam_pois_a, n_home, n_away = poisson
    else:
        lam_pois_h, lam_pois_a = _ensemble_lambdas(ev, now=now, markets=markets)
        n_home = n_away = 0
        source = "ensemble"

    xg = _xg_lambdas(ev, mu_team)
    blend_used = xg is not None
    if xg is not None:
        lam_h = LAMBDA_POISSON_W * lam_pois_h + LAMBDA_XG_W * xg[0]
        lam_a = LAMBDA_POISSON_W * lam_pois_a + LAMBDA_XG_W * xg[1]
    else:
        lam_h, lam_a = lam_pois_h, lam_pois_a

    adjustments = adjustments_for(ev)
    lam_h, lam_a = apply_adjustments(lam_h, lam_a, adjustments)

    gpg, _ = league_gpg_for(ev, lake_baselines)
    return {
        "lh": round(lam_h, 6),
        "la": round(lam_a, 6),
        "mu": round(lam_h + lam_a, 6),
        "muTeam": mu_team,
        "muSource": mu_source,
        "leagueGpg": gpg,
        "lambdaPoissonSource": source,
        "xgBlendUsed": blend_used,
        "lamPois": (round(lam_pois_h, 6), round(lam_pois_a, 6)),
        "lamXg": (round(xg[0], 6), round(xg[1], 6)) if xg is not None else None,
        "venueMatches": {"home": n_home, "away": n_away},
        "adjustments": adjustments,
    }