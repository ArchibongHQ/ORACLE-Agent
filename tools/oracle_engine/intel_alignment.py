"""Fixture Intelligence — §4.4's driver table, turned into a per-market verdict.

Plan: `docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md`. **§4.4 is the normative
table**: every family's "driver rows that must point FOR" and its killer row come from there
and nowhere else; §4.3 defines the number this module produces. Frozen interface:
`docs/plans/FIXTURE_INTEL_INTERFACE_FREEZE.md` § `intel_alignment.py`.

**WHY THIS MODULE EXISTS.** "The matrix agrees with this bet" is a sentence, not a verdict.
§4.4 is the missing link between "a stats matrix" and a decision: one table saying which row
is a driver of which market, and which direction it must point. This module *is* that table,
mechanically. Without it, alignment is an adjective and `support%` is a number with no rows
behind it.

**TWO INVARIANTS** (each pinned by a test in `test_intel_alignment.py`):

1. **Neutral scores 0.** A row that does not speak to the market scores `0`, not `+1` (§4.4,
   property 1). A 17-row matrix of possession, shots, cards and travel must not manufacture
   17 votes for Over 2.5 — that is the whole reason a matrix is not a ballot.
2. **Partial cannot veto.** Fewer than `MIN_SCORED_ROWS` speaking rows, or fewer than two
   distinct sources, ⇒ `status == "partial"` ⇒ `contradicted` is **False** no matter what a
   killer row says (§4.4 property 2, §4.5 row 6). This mirrors `market_sop.py:3-9` ("na =
   short data … and passes through") so the two checklist systems cannot disagree about what
   short data means.

**`None`, never `50`** (§4.3). When no matrix row and no source speak to a market, `support`
is `None` and the market is labelled `intel: n/a`. An imputed mid-point is how a fabricated
number reaches a board and then a rank key.

**Fail-open by construction.** An unrecognised market id maps to no family, an unclassifiable
row scores `0`, an unreadable source contributes nothing, and nothing here raises. A data
outage must never become a board outage (§5.5). Every consumer must additionally be a no-op
while ``method_params.intel.enabled`` is false.

**Deterministic and pure.** No I/O, no clock, no `print()`. Sources are summed through
`math.fsum` over sorted keys, so the result does not depend on the order of the source list.

Consumers: `tools/fixture_intel/agent.py` (writes `alignment` into the block),
`directive_select.py` (tie-break §4.5 rows 2-3, gate §4.5 rows 4-5), `report.py` (the table).
"""

from __future__ import annotations

import math
import re
from typing import Any, Iterable, Mapping, Sequence

# §4.4 / freeze: the ONLY families this module knows. An id outside them is unmodelled ->
# `family_of` returns None -> no intel action (fail-open).
FAMILIES = (
    "over",
    "under",
    "team_home_over",
    "team_away_over",
    "btts",
    "both_halves_under_no",
    "corners_total",
    "corners_home",
    "corners_away",
    "team_or_over",
)

# ── thresholds, each traceable to §4.4 or to the plan's own rate band ───────────────────────
# §4.4 spells out two share thresholds ("≥ 61%", "< 50%") and the killer gaps. Where the table
# names a driver row but no number ("both attacks' scored rate"), the comparison uses a
# symmetric dead band around the market-implied pivot and says so: a split row is neutral, not
# a half-vote. No threshold here is a "neutral default" for a missing value — missing values
# are None and score 0.
_RATE_PIVOT = 0.50          # §4.4 killer wording: "over-rate below 50%"
_RATE_BAND = 0.11           # derived: 0.50 ± 0.11 == the plan's 39%..61% band
_RATE_FOR = _RATE_PIVOT + _RATE_BAND        # 0.61 — §4.4 "both scored rate ≥ 61%"
_RATE_AGAINST = _RATE_PIVOT - _RATE_BAND    # 0.39
_BTTS_KILL = 0.50           # §4.4 "either side's scored rate < 50%"
_RATE_KILL = 0.50           # §4.4 Over killer "both over-rates below 50%"
_GOAL_BAND = 0.25           # derived: a team-total line compared with a goals/game row
_TOTAL_BAND = 0.40          # derived: a match-total line compared with a combined rate / xG
_CORNER_BAND = 0.50         # derived: a corner line compared with corners/game
_XG_KILL_GAP = 0.60         # §4.4 "combined xG < line − 0.6"
_UNDER_KILL_GAP = 1.00      # §4.4 "either side's last-5 average total > line + 1.0"
_HOME_SHUT_KILL = 0.20      # §4.4 "home scored in ≤ 1 of last 5" == 20%
_AWAY_BLANK_KILL = 0.60     # §4.4 "away failed to score in ≥ 3 of last 5" == 60%
_HALVES_KILL = 0.60         # §4.4 "both halves under 1.5 in ≥ 3 of last 5" == 60%
_TEAM_ROUTE_PIVOT = 0.50    # §4.4 "team route plausible": a side scoring ~0.5/game
_TEAM_ROUTE_BAND = 0.25     # derived dead band around that pivot (alive ≥ 0.75, dead ≤ 0.25)

# §4.4 property 2 / method_params.minimums.recent_records_min. Kept here as a named constant
# rather than an import so this module stays pure (no engine import graph, no cycle).
MIN_SCORED_ROWS = 4
MIN_SOURCES = 2

DEFAULT_WEIGHTS = (0.40, 0.40, 0.20)                               # §4.3 — provisional
DEFAULT_ROW_WEIGHT = {"model": 1.0, "source": 0.7, "soft": 0.25}   # §4.3 evidence classes

# ── row-key vocabulary ──────────────────────────────────────────────────────────────────────
# Row keys are §4.2-style dotted ids (`goals.scored.pg`, `corners.taken.pg`, `xg.away.xga`).
# They are classified by TOKEN, not by an exact key list, because `tools/fixture_intel/matrix.py`
# is free to add rows: an unknown token falls through to `context`, which scores 0 everywhere.
_TOKEN_RE = re.compile(r"[a-z]+|\d+")
# A line's digits are never followed by a letter: "over25" -> 25 is a line, while the "2" inside
# "h2h" is not. Getting this wrong silently rejects a row that speaks, so it is stated here once.
_LINE_RE = re.compile(r"\d+(?![a-z])")
_SHARE_TOKENS = frozenset({"rate", "pct", "percent", "share", "ratio"})
_AGAINST_TOKENS = frozenset(
    {"against", "conceded", "conceding", "concede", "ga", "allowed", "allow", "opp",
     "opponent", "faced"}
)
_CORNER_AGAINST = frozenset({"conceded", "against", "allow", "allowed", "opp", "opponent"})
_CONTEXT_TOKENS = frozenset(
    {
        "possession", "shots", "shot", "sot", "cards", "card", "fouls", "foul", "offsides",
        "offside", "ppg", "position", "form", "table", "hcp", "handicap", "distance", "travel",
        "weather", "referee", "attendance", "streak",
    }
)


# ── tolerant casts (never raise: an outage is not a board change) ───────────────────────────
def _num(value: Any) -> float | None:
    """A finite float, or None. ``bool`` and numeric strings are NOT numbers here (§4.3)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _clamp(value: float, low: float, high: float) -> float:
    """Clamp a share into range. Defence against a caller passing 110 or −5, not a rescale."""
    return low if value < low else high if value > high else value


def _weights(weights: Any) -> tuple[float, float, float]:
    """§4.3 blend weights as ``(a, b, c)``; anything malformed falls back to the defaults."""
    seq = weights if isinstance(weights, (tuple, list)) and len(weights) == 3 else None
    if seq is None:
        return DEFAULT_WEIGHTS
    vals = [_num(w) for w in seq]
    if any(v is None or v < 0.0 for v in vals):
        return DEFAULT_WEIGHTS
    return (vals[0], vals[1], vals[2])          # type: ignore[return-value]


def _row_weight_map(row_weight: Any) -> dict[str, float]:
    out = dict(DEFAULT_ROW_WEIGHT)
    if isinstance(row_weight, Mapping):
        for cls, w in row_weight.items():
            num = _num(w)
            if isinstance(cls, str) and num is not None and num >= 0.0:
                out[cls.strip().lower()] = num
    return out


def _key_of(row: Mapping[str, Any]) -> str:
    for field in ("key", "label"):
        raw = row.get(field)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return ""


def _tokens(key: str) -> frozenset[str]:
    return frozenset(_TOKEN_RE.findall(key.lower()))


def _sides(row: Mapping[str, Any]) -> dict[str, float | None]:
    """The two comparable values a §4.2 row carries: ``home`` and ``away``."""
    return {"home": _num(row.get("home")), "away": _num(row.get("away"))}


def _value(row: Mapping[str, Any]) -> float | None:
    """A match-level single value (an H2H over-rate, a context flag), when the row has one."""
    for field in ("value", "match", "total", "overall"):
        num = _num(row.get(field))
        if num is not None:
            return num
    return None


def _present(nums: Iterable[float | None]) -> list[float]:
    return [n for n in nums if n is not None]


def _combined(sides: Mapping[str, float | None]) -> float | None:
    """home + away — the match-total reading of a per-side row. Both sides or nothing.

    A one-sided sum silently halves the quantity, which is the kind of quiet error §4.3
    refuses: a missing side means "this row does not speak", never "use what we have".
    """
    home, away = sides.get("home"), sides.get("away")
    return None if home is None or away is None else home + away


def _flag(row: Mapping[str, Any], sides: Mapping[str, float | None]) -> bool | None:
    """A truthy/falsy context row (``low_env``), or None when it carries no signal."""
    vals = [v for v in (_value(row), sides.get("home"), sides.get("away")) if v is not None]
    if not vals:
        return None
    return any(v != 0.0 for v in vals)


def _band_sign(values: Sequence[float], pivot: float, band: float) -> int:
    """+1 when EVERY value clears ``pivot + band``, -1 when every value clears it downward.

    §4.4 says "both attacks", "both sides": a split row (one side up, one down) is neutral
    rather than a half-vote, which is what keeps a matrix from manufacturing agreement.
    """
    vals = list(values)
    if not vals:
        return 0
    if all(v >= pivot + band for v in vals):
        return 1
    if all(v <= pivot - band for v in vals):
        return -1
    return 0


def _share_sign(
    values: Sequence[float],
    *,
    for_thr: float,
    against_thr: float,
    against_any: bool = False,
) -> int:
    """Share-row vote against an explicit FOR threshold and an explicit AGAINST threshold.

    Used where §4.4 states the number ("≥ 61%", "either side < 50%"), so the two sides are
    deliberately asymmetric: a FOR needs *all* the sides §4.4 names, while a killer may fire
    on *either* one — the table's own wording.
    """
    vals = list(values)
    if not vals:
        return 0
    if all(v >= for_thr for v in vals):
        return 1
    hit = any(v < against_thr for v in vals) if against_any else all(v < against_thr for v in vals)
    return -1 if hit else 0


# ── what a matrix row measures ──────────────────────────────────────────────────────────────
def _metric(row: Mapping[str, Any]) -> str:
    """Classify a §4.2 row into the one quantity it measures.

    Returns ``"context"`` for anything the §4.4 table never names (possession, shots, cards,
    travel, PPG, table position, an unknown key). Context rows are neutral in every family by
    construction — that is invariant 1, not an omission.
    """
    raw = _key_of(row).lower()
    toks = _tokens(raw)
    share = bool(toks & _SHARE_TOKENS)
    if any(t.startswith("corner") for t in toks):
        if toks & _CORNER_AGAINST:
            return "corners_against"
        return "corners_for"                     # "corners taken / game", "corner totals"
    if "xga" in toks or ("xg" in toks and (toks & _AGAINST_TOKENS)):
        return "xg_against"
    if "xg" in toks:
        return "xg_for"
    if "btts" in toks or ({"both", "teams"} <= toks and bool(toks & {"scored", "score"})):
        return "btts_rate"
    if "half" in toks or "halves" in toks:
        if "under" in toks:
            return "half_under_rate"
        return "half_over_rate" if "over" in toks else "half_goals"
    if "clean" in toks or "cleansheet" in toks:
        return "clean_sheet_rate"
    if "blank" in toks or (bool(toks & {"failed", "fail"}) and bool(toks & {"score", "scored"})):
        return "blank_rate"
    if "over" in toks and share:
        return "over_rate"
    if "under" in toks and share:
        return "under_rate"
    if "low_env" in _norm(raw) or "low_scoring" in _norm(raw):
        return "low_env"
    if toks & {"goals", "goal", "scored", "scoring", "conceded", "conceding", "concede"}:
        if toks & _AGAINST_TOKENS:
            return "conceded_rate" if share else "goals_against"
        if "total" in toks:
            return "total_goals"
        return "scored_rate" if share else "goals_for"
    if toks & _CONTEXT_TOKENS:
        return "context"                         # declared neutral vocabulary, not a guess
    return "context"


# ── market id -> family (§4.4), and the line an id carries ─────────────────────────────────
_OU_RE = re.compile(r"^ou_([ou])(\d+)$")            # ou_o25, ou_u45, ou_o2, ou_u3
_TEAM_TOTAL_RE = re.compile(r"^(tth|tta)_o(\d+)$")  # tth_o15, tta_o05
_CORNER_RE = re.compile(r"^cor_(t|h|a)_o(\d+)$")    # cor_t_o95, cor_h_o105, cor_a_o85
_CORNER_FAMILY = {"t": "corners_total", "h": "corners_home", "a": "corners_away"}
_TEAM_OR_OVER = frozenset({"orh25", "ora25"})       # `Home/Away or Over 2.5` (§4.4 last row)


def _family_of_one(market_id: Any) -> str | None:
    if not isinstance(market_id, str):
        return None
    mid = market_id.strip().lower()
    if not mid:
        return None
    hit = _OU_RE.match(mid)
    if hit:
        return "over" if hit.group(1) == "o" else "under"
    hit = _TEAM_TOTAL_RE.match(mid)
    if hit:
        return "team_home_over" if hit.group(1) == "tth" else "team_away_over"
    hit = _CORNER_RE.match(mid)
    if hit:
        return _CORNER_FAMILY[hit.group(1)]
    if mid in _TEAM_OR_OVER:
        return "team_or_over"
    if mid == "bhu15_no":
        return "both_halves_under_no"
    if mid == "btts_yes":
        return "btts"
    return None


def family_of(market_id: str | None, key: str | None = None) -> str | None:
    """Map an allowed-markets id to a §4.4 family; ``None`` for anything unmodelled.

    ``None`` is the fail-open answer (§4.5 row 1): no family means no alignment entry, which
    means no intel action. Deliberately unmapped ids, each for a stated reason:

    * ``btts_no`` / ``bh_u15`` / ``orh25_no`` / ``ora25_no`` / ``ord25_no`` — the **complement**
      of a modelled family. The frozen FAMILIES tuple carries one direction per family, and
      scoring the complement as if it were the family would invert every sign;
    * ``fh_o05`` / ``ou_1h_*`` / ``ou_2h_*`` / ``tth_1h_*`` / ``tta_2h_*`` / ``btts_1h`` /
      ``btts_2h`` — the frozen tuple has no half-goals family, and match-total rows must never
      be scored against a half line;
    * ``cs_*`` / ``dc_*`` / ``dnb_*`` / ``x12_*`` / ``shdc_*`` / ``weh_*`` / ``wbh_*`` /
      ``wtn_*`` / ``hsh_*`` — 1X2-shaped markets, which §7 Phase 7 leaves out;
    * ``tth_u*`` / ``tta_u*`` — team **unders**: FAMILIES only carries team *over*.

    ``key`` is accepted so a caller holding a prefix id (or a dict key that carries the line)
    can still resolve.
    """
    for candidate in (market_id, key):
        family = _family_of_one(candidate)
        if family is not None:
            return family
    return None


def _digits_to_line(digits: str) -> float | None:
    """``"25" -> 2.5``, ``"105" -> 10.5``, ``"2" -> 2.0`` — the repo's own line convention."""
    if not digits or not digits.isdigit():
        return None
    if len(digits) == 1:
        return float(int(digits))
    return int(digits[:-1]) + int(digits[-1]) / 10.0


def line_of(market_id: str | None, key: str | None = None) -> float | None:
    """The line a market id names (``ou_o25 -> 2.5``, ``cor_t_o95 -> 9.5``), else ``None``.

    Needed because the frozen `align_market` signature receives a *family*, and Over 1.5 and
    Over 2.5 share one family. An id with no digits has no line, and a line-less market then
    scores only its line-free rows (fail-open — never an imputed line).
    """
    for candidate in (market_id, key):
        if not isinstance(candidate, str):
            continue
        runs = _LINE_RE.findall(candidate)
        if runs:
            line = _digits_to_line(runs[-1])
            if line is not None:
                return line
    return None


def _row_line(row: Mapping[str, Any]) -> float | None:
    """A line stated by the row itself (``over.rate.25``, or an explicit ``line``), else None.

    ``total`` is deliberately NOT read here: §4.2 rows use it for a match-level *value*, and
    mistaking a value for a line would reject a row that speaks.
    """
    num = _num(row.get("line"))
    if num is not None:
        return num
    runs = _LINE_RE.findall(_key_of(row))
    return _digits_to_line(runs[-1]) if runs else None


def _line_ok(row: Mapping[str, Any], line: float | None) -> bool:
    """A row naming its own line speaks only to that line.

    An over-1.5 rate is not an over-2.5 rate. Tolerance 0.26 keeps a 2.5 row paired with a 2.5
    market while 1.5 versus 2.5 is a different market.
    """
    row_line = _row_line(row)
    if row_line is None or line is None:
        return True
    return abs(row_line - line) <= 0.26



# ── §4.4 row -> vote, per family ────────────────────────────────────────────────────────────
def _rate_values(row: Mapping[str, Any], sides: Mapping[str, float | None]) -> list[float]:
    """The share values a rate row carries: per side when it has both, else its single value."""
    vals = _present([sides.get("home"), sides.get("away")])
    if vals:
        return vals
    single = _value(row)
    return [] if single is None else [single]


def _row_xg_total(row: Mapping[str, Any], sides: Mapping[str, float | None]) -> float | None:
    """Combined xG for the fixture, when this row states it (§4.4 "combined xG")."""
    for field in ("xgTotal", "xg_total"):
        num = _num(row.get(field))
        if num is not None:
            return num
    return _combined(sides) if _metric(row) == "xg_for" else None


def _row_over_rates(row: Mapping[str, Any], sides: Mapping[str, float | None]) -> list[float]:
    """The over-rates this row states (§4.4 "both over-rates below 50%")."""
    vals: list[float] = []
    extra = row.get("overRate", row.get("over_rate"))
    if isinstance(extra, Mapping):
        vals += _present([_num(extra.get("home")), _num(extra.get("away"))])
    else:
        single = _num(extra)
        if single is not None:
            vals.append(single)
    if _metric(row) == "over_rate":
        vals += _rate_values(row, sides)
    return vals


def _corners_value(
    family: str, metric: str, sides: Mapping[str, float | None]
) -> float | None:
    """Corners expectation for the backed side, read the two ways §4.4 counts them: corners the
    backed side takes, and corners its opponent concedes."""
    if family == "corners_total":
        return _combined(sides)
    backed, other = ("home", "away") if family == "corners_home" else ("away", "home")
    return sides.get(backed) if metric == "corners_for" else sides.get(other)


def _score_over(
    metric: str, row: Mapping[str, Any], sides: Mapping[str, float | None], line: float | None
) -> int:
    """§4.4 Over 1.5 / Over 2.5 / Asian Over 2-3 drivers: both attacks' scored rate, combined
    xG, H2H over-rate."""
    if metric in ("goals_for", "xg_for"):
        total = _combined(sides)
        if total is None or line is None:
            return 0
        return _band_sign([total], line, _TOTAL_BAND)
    if metric == "over_rate":
        if not _line_ok(row, line):
            return 0
        return _share_sign(_rate_values(row, sides), for_thr=_RATE_FOR, against_thr=_RATE_KILL)
    if metric == "scored_rate":
        # §4.4 names "both attacks' scored rate"; a share row is that rate in its share form.
        return _share_sign(_rate_values(row, sides), for_thr=_RATE_FOR, against_thr=_RATE_AGAINST)
    return 0


def _score_under(
    metric: str, row: Mapping[str, Any], sides: Mapping[str, float | None], line: float | None
) -> int:
    """§4.4 Under 3.5 / 4.5 drivers: conceded rates low, recent totals low, low-scoring
    context (`LOW_ENV`)."""
    if metric == "goals_against":
        total = _combined(sides)
        if total is None or line is None:
            return 0
        return -_band_sign([total], line, _TOTAL_BAND)
    if metric == "conceded_rate":
        # §4.4 "conceded rates low": a share row is that rate in its share form.
        return -_share_sign(
            _rate_values(row, sides), for_thr=_RATE_FOR, against_thr=_RATE_AGAINST
        )
    if metric == "total_goals":
        vals = _present([sides.get("home"), sides.get("away")]) or _rate_values(row, sides)
        if not vals or line is None:
            return 0
        return -_band_sign(vals, line, _TOTAL_BAND)
    if metric == "low_env":
        flag = _flag(row, sides)
        return 0 if flag is None else (1 if flag else -1)
    return 0


def _score_team(
    metric: str, sides: Mapping[str, float | None], line: float | None, *, side: str
) -> int:
    """§4.4 Home/Away Over 0.5 / 1.5 drivers: the backed side's venue scored rate and the
    opponent's clean-sheet rate."""
    other = "away" if side == "home" else "home"
    if metric in ("goals_for", "xg_for"):
        value = sides.get(side)
        if value is None or line is None:
            return 0
        return _band_sign([value], line, _GOAL_BAND)
    if metric == "scored_rate":
        value = sides.get(side)
        return 0 if value is None else _band_sign([value], _RATE_PIVOT, _RATE_BAND)
    if metric == "clean_sheet_rate":
        value = sides.get(other)
        if value is None:
            return 0
        # §4.4 driver: the OPPONENT's clean-sheet rate. Few clean sheets ⇒ the backed side
        # scores. 1 − 0.61 = 0.39 is the same rate band, mirrored.
        return -_band_sign([value], 1.0 - _RATE_FOR, _RATE_BAND)
    return 0


def _score_btts(metric: str, row: Mapping[str, Any], sides: Mapping[str, float | None]) -> int:
    """§4.4 BTTS Yes drivers: "both scored rate ≥ 61%, both concede rate ≥ 61%".

    Note the asymmetry, which is the table's own wording: a FOR needs *every* side, while the
    killer fires on *either* side below 50%.
    """
    if metric in ("scored_rate", "conceded_rate", "btts_rate"):
        return _share_sign(
            _rate_values(row, sides), for_thr=_RATE_FOR, against_thr=_BTTS_KILL, against_any=True
        )
    return 0


def _score_both_halves(
    metric: str, row: Mapping[str, Any], sides: Mapping[str, float | None]
) -> int:
    """§4.4 `Both Halves Under 1.5 – No`.

    §4.4 names "half-goal distribution, early/late goal share" as drivers but states no
    threshold for either, so only the half-under RATE rows speak. Those other rows stay
    neutral rather than get an invented cut-off (§4.3: never an imputed middle).
    """
    if metric != "half_under_rate":
        return 0
    vals = _rate_values(row, sides)
    return -_share_sign(vals, for_thr=_HALVES_KILL, against_thr=_RATE_AGAINST)


def _score_corners(
    family: str, metric: str, sides: Mapping[str, float | None], line: float | None
) -> int:
    """§4.4 Total / Home / Away Corners Over drivers: corners taken per game and opponent
    corners conceded per game."""
    if metric not in ("corners_for", "corners_against") or line is None:
        return 0
    value = _corners_value(family, metric, sides)
    return 0 if value is None else _band_sign([value], line, _CORNER_BAND)


def _score_team_or_over(
    metric: str, row: Mapping[str, Any], sides: Mapping[str, float | None], line: float | None
) -> int:
    """§4.4 `X or Over 2.5`: "both routes plausible (team route **and** goals route)".

    A single row carries ONE route, so it votes for its own route and is neutral otherwise; the
    AND that makes a FOR real lives in `_killer_rows` (either route dead kills). The frozen
    family collapses home/away, so the team route is read from the fixture's best attack — the
    conservative reading (a dead best attack is a dead route).
    """
    if metric == "goals_for":
        best = _present([sides.get("home"), sides.get("away")])
        if not best:
            return 0
        return _band_sign([max(best)], _TEAM_ROUTE_PIVOT, _TEAM_ROUTE_BAND)
    if metric in ("xg_for", "over_rate"):
        return _score_over(metric, row, sides, line)
    return 0


def row_score(family: str, row: Mapping[str, Any], line: float | None) -> int:
    """How one matrix row votes on one §4.4 family: ``+1`` for, ``-1`` against, ``0`` neutral.

    Neutral is a first-class answer (invariant 1): a possession, shots, cards, travel or PPG
    row scores ``0`` for every goal market, and an unclassifiable key scores ``0`` everywhere.
    """
    if family not in FAMILIES or not isinstance(row, Mapping):
        return 0
    metric = _metric(row)
    sides = _sides(row)
    if family == "over":
        return _score_over(metric, row, sides, line)
    if family == "under":
        return _score_under(metric, row, sides, line)
    if family == "team_home_over":
        return _score_team(metric, sides, line, side="home")
    if family == "team_away_over":
        return _score_team(metric, sides, line, side="away")
    if family == "btts":
        return _score_btts(metric, row, sides)
    if family == "both_halves_under_no":
        return _score_both_halves(metric, row, sides)
    if family in ("corners_total", "corners_home", "corners_away"):
        return _score_corners(family, metric, sides, line)
    if family == "team_or_over":
        return _score_team_or_over(metric, row, sides, line)
    return 0


# ── §4.4 killer column: a single row that means "contradicted" ──────────────────────────────
def is_killer_row(family: str, row: Mapping[str, Any], line: float | None) -> bool:
    """True when this row, ALONE, is the pick's own stated driver pointing the other way.

    Transcribed from the §4.4 killer column, one branch per family:

    * corners → the backed side's own taken-per-game **≤ the line** (for `corners_total`,
      the combined taken-per-game — "the backed side" of a total is both of them);
    * btts → either side's scored rate **< 50%**;
    * over → combined xG **< line − 0.6** *and* both over-rates **< 50%** — both conditions or
      nothing, so a low xG row alone (`is_killer_row("over", xg_row, 2.5)`) must be False;
    * under → either side's last-5 average total **> line + 1.0**;
    * team_home_over → home scored in **≤ 1 of last 5** (rate ≤ 0.20);
    * team_away_over → away failed to score in **≥ 3 of last 5** (blank rate ≥ 0.60);
    * both_halves_under_no → both halves under 1.5 in **≥ 3 of last 5** (rate ≥ 0.60);
    * team_or_over → either route dead (the team route on its own row, or the §4.4 Over killer
      for the goals route).
    """
    if family not in FAMILIES or not isinstance(row, Mapping):
        return False
    metric = _metric(row)
    sides = _sides(row)
    if family in ("corners_total", "corners_home", "corners_away"):
        if metric != "corners_for" or line is None:
            return False
        value = _corners_value(family, metric, sides)
        return value is not None and value <= line
    if family == "btts":
        if metric != "scored_rate":
            return False
        return any(v < _BTTS_KILL for v in _rate_values(row, sides))
    if family == "under":
        if metric != "total_goals" or line is None:
            return False
        vals = _present([sides.get("home"), sides.get("away")]) or _rate_values(row, sides)
        return any(v > line + _UNDER_KILL_GAP for v in vals)
    if family == "team_home_over":
        if metric != "scored_rate":
            return False
        value = sides.get("home")
        return value is not None and value <= _HOME_SHUT_KILL
    if family == "team_away_over":
        value = sides.get("away")
        if metric == "blank_rate":
            return value is not None and value >= _AWAY_BLANK_KILL
        if metric == "scored_rate":
            return value is not None and value <= 1.0 - _AWAY_BLANK_KILL
        return False
    if family == "both_halves_under_no":
        if metric != "half_under_rate":
            return False
        return any(v >= _HALVES_KILL for v in _rate_values(row, sides))
    if family in ("over", "team_or_over"):
        if family == "team_or_over" and metric == "goals_for":
            best = _present([sides.get("home"), sides.get("away")])
            return bool(best) and max(best) <= _TEAM_ROUTE_PIVOT - _TEAM_ROUTE_BAND
        if line is None:
            return False
        xg_total = _row_xg_total(row, sides)
        rates = _row_over_rates(row, sides)
        if xg_total is None or not rates:
            return False
        # BOTH stated conditions, exactly as the table writes them with "and".
        return xg_total < line - _XG_KILL_GAP and all(r < _RATE_KILL for r in rates)
    return False


def _rows_of(matrix: Any) -> list[Mapping[str, Any]]:
    if not isinstance(matrix, Mapping):
        return []
    rows = matrix.get("rows")
    if not isinstance(rows, (list, tuple)):
        return []
    return [row for row in rows if isinstance(row, Mapping)]


def _killer_rows(family: str, rows: Sequence[Mapping[str, Any]], line: float | None) -> list[str]:
    """The `killerRows` list for one market: per-row killers, plus the §4.4 cross-row ANDs.

    §4.4's Over killer is written across TWO quantities ("combined xG < line − 0.6 **and** both
    over-rates < 50%"), and a matrix row carries one quantity, so the AND is assembled here.
    Neither half alone may fire it — that is the whole point of writing it as a conjunction.
    The synthesised entry is named ``<xg row>+<rate row>`` so the audit trail shows both halves.
    """
    out: list[str] = []
    for row in rows:
        if is_killer_row(family, row, line):
            key = _key_of(row) or "row"
            if key not in out:
                out.append(key)
    if family in ("over", "team_or_over") and line is not None:
        xg_keys: list[str] = []
        rate_keys: list[str] = []
        xg_total: float | None = None
        rates: list[float] = []
        for row in rows:
            sides = _sides(row)
            total = _row_xg_total(row, sides)
            if total is not None:
                xg_keys.append(_key_of(row) or "row")
                if xg_total is None:
                    xg_total = total
            row_rates = _row_over_rates(row, sides)
            if row_rates:
                rate_keys.append(_key_of(row) or "row")
                rates.extend(row_rates)
        if (
            xg_total is not None
            and rates
            and xg_total < line - _XG_KILL_GAP
            and all(r < _RATE_KILL for r in rates)
        ):
            parts = [k for k in (xg_keys[:1] + rate_keys[:1]) if k]
            signature = "+".join(dict.fromkeys(parts))
            if signature and signature not in out:
                out.append(signature)
    return out


# ── source consensus, `b` (§4.3) ───────────────────────────────────────────────────────────
def _norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")


def _claim_family(claim: Mapping[str, Any]) -> str | None:
    """Which family a source CLAIM is about, or None when it is about something unmodelled.

    A claim names its market in prose ("Away Corners Over 3.5", "Прогноз Тотал больше 2.5"),
    so this is a tolerant reading of the same §4.4 table `family_of` applies to ids. Anything
    it cannot place stays None: an unplaceable claim adds no vote.
    """
    for field in ("market", "marketId", "market_id", "bet"):
        family = family_of(claim.get(field))
        if family is not None:
            return family
    text = _norm(
        claim.get("market") or claim.get("marketId") or claim.get("market_id") or claim.get("bet")
    )
    if not text:
        return None
    half = any(token in text for token in ("_1h", "1h_", "half", "halves"))
    if "corner" in text:
        if half:
            return None
        if "away" in text:
            return "corners_away"
        return "corners_home" if "home" in text else "corners_total"
    if "both_halves" in text or "bhu" in text:
        return "both_halves_under_no" if "no" in text.split("_") else None
    if "btts" in text or "both_teams" in text or text == "gg":
        return None if half or "no" in text.split("_") else "btts"
    if "or_over" in text or "win_or" in text:
        return "team_or_over"
    if "under" in text:
        return None if half else "under"
    if "over" in text:
        if half:
            return None
        if "home_over" in text or "team_home_over" in text:
            return "team_home_over"
        if "away_over" in text or "team_away_over" in text:
            return "team_away_over"
        return "over"
    return None


_STATS_ONLY_KINDS = frozenset({"stats", "stat", "matrix", "statistics"})


def _source_spec(source: Mapping[str, Any]) -> tuple[str, str, float] | None:
    """``(source id, independence group, weight)``, or None for a source that cannot vote.

    A stats-only source (``kind: "stats"``) feeds the MATRIX, i.e. `a`, and never `b`: §4.4
    weighs evidence by class, and counting a stats page as a prediction claim would make one
    page agree with itself. A ``model`` / aggregator source does vote (it states a claim), and
    reads as a *weak* one through its panel weight (§6.1 P4).

    Both spellings of the group key are read: §4.2 writes ``independenceGroup`` into the block,
    `tools/fixture_intel/sources.py` carries ``independence_group``. Reading only one would
    silently uncap the echo chamber §6.3 exists to stop.
    """
    if _norm(source.get("kind")) in _STATS_ONLY_KINDS:
        return None
    raw_id = source.get("id") or source.get("name") or source.get("url")
    if not isinstance(raw_id, str) or not raw_id.strip():
        return None
    sid = raw_id.strip().lower()
    group = (
        source.get("independenceGroup")
        or source.get("independence_group")
        or source.get("group")
        or source.get("id")
        or sid
    )
    weight = _num(source.get("weight"))
    return sid, _norm(group) or sid, 1.0 if weight is None else _clamp(weight, 0.0, 1.0)


def _group_total(sums: Mapping[str, Sequence[float]]) -> float:
    """§6.3 rule 2: same ``independenceGroup`` ⇒ max weight 1.0 total, however many pages it
    owns. Ten copies of one claim add nothing. Summed over sorted keys so the result cannot
    depend on source-list order.
    """
    return math.fsum(min(1.0, math.fsum(sums[key])) for key in sorted(sums))


def _consensus(family: str, sources: Any) -> tuple[float | None, int]:
    """`b` (§4.3) over SOURCE claims: ``0.5 + 0.5·(for − against)/(for + against)``.

    Returns ``(None, 0)`` when no source speaks to the family — which makes `support` None and
    the market `intel: n/a`, never a neutral 50 (§4.3).
    """
    for_sums: dict[str, list[float]] = {}
    against_sums: dict[str, list[float]] = {}
    speaking: set[str] = set()
    seen: set[tuple[str, str, str]] = set()
    for source in sources if isinstance(sources, (list, tuple)) else ():
        if not isinstance(source, Mapping):
            continue
        spec = _source_spec(source)
        if spec is None:
            continue
        sid, group, weight = spec
        claims = source.get("claims")
        if not isinstance(claims, (list, tuple)):
            continue
        for claim in claims:
            if not isinstance(claim, Mapping) or _claim_family(claim) != family:
                continue
            side = _norm(claim.get("side"))
            if side not in ("for", "against"):
                continue
            claim_weight = _num(claim.get("weight"))
            w = weight if claim_weight is None else _clamp(claim_weight, 0.0, 1.0)
            claim_group = _norm(claim.get("independence_group") or claim.get("independenceGroup"))
            dedup = (sid, side, _norm(claim.get("quote")) or _norm(claim.get("fact")))
            if dedup in seen:
                continue
            seen.add(dedup)
            speaking.add(sid)
            bucket = for_sums if side == "for" else against_sums
            bucket.setdefault(claim_group or group, []).append(w)
    total_for = _group_total(for_sums)
    total_against = _group_total(against_sums)
    if total_for + total_against <= 0.0:
        return None, len(speaking)
    share = 0.5 + 0.5 * (total_for - total_against) / (total_for + total_against)
    return _clamp(share, 0.0, 1.0), len(speaking)


# ── `support%` (§4.3) ──────────────────────────────────────────────────────────────────────
def support_from(
    a: float | None, b: float | None, c: float | None, weights: Any = DEFAULT_WEIGHTS
) -> float | None:
    """``100·(0.40·a + 0.40·b + 0.20·c)``, or ``None`` when the evidence does not exist.

    **THE ASYMMETRY, stated once.** ``a`` is None when no matrix row speaks and ``b`` is None
    when no source speaks; either makes ``support`` None, because "nothing was observed" is
    not 50% (§4.3, "`None`, never `50`"). ``c`` is different: it is the share of the ENGINE's
    own evidence groups (``green``/``applicable``), so "no groups were applicable" is a stated
    zero out of zero — a defined absence, not a missing observation. `c=None` therefore
    contributes ``0.0``, and only because ``a`` and ``b`` are both defined by that point. A
    matrix + source consensus is not thrown away because the engine's group gate was off.
    """
    a_num, b_num = _num(a), _num(b)
    if a_num is None or b_num is None:
        return None
    wa, wb, wc = _weights(weights)
    c_num = _num(c)
    c_val = 0.0 if c_num is None else _clamp(c_num, 0.0, 1.0)
    return 100.0 * (wa * _clamp(a_num, 0.0, 1.0) + wb * _clamp(b_num, 0.0, 1.0) + wc * c_val)


def _row_weight(row: Mapping[str, Any], row_weight: Any) -> float:
    """§4.3 "weights by evidence class, not by site count".

    Order: an explicit numeric ``row["weight"]`` (§4.2 rows carry one) → the row's declared
    class → the class implied by its ``source`` (``sidecar.*`` is the engine's own model data)
    → the softest weight. An unattributed row gets the softest weight on purpose: an unknown
    class must never outvote a model row.
    """
    explicit = _num(row.get("weight"))
    if explicit is not None and explicit >= 0.0:
        return explicit
    table = _row_weight_map(row_weight)
    declared = _norm(row.get("class") or row.get("kind") or row.get("evidenceClass"))
    if declared in table:
        return table[declared]
    source = _norm(row.get("source"))
    if source.startswith("sidecar") or source in ("model", "engine", "xg"):
        return table["model"]
    if source:
        return table["source"]
    return table["soft"]


def _scored(
    rows: Sequence[Mapping[str, Any]], family: str, line: float | None, row_weight: Any
) -> tuple[dict[str, int], float, float]:
    """Count and weight the votes: ``({agree, contradict, neutral}, weighted_for, weighted_any)``.

    ``a`` (§4.3) = ``weighted_for / weighted_any`` — the weight-aligned share of the rows that
    actually speak. Neutral rows are counted (the audit needs the total) but carry no weight.
    """
    counts = {"agree": 0, "contradict": 0, "neutral": 0}
    for_weights: list[float] = []
    any_weights: list[float] = []
    for row in rows:
        score = row_score(family, row, line)
        weight = _row_weight(row, row_weight)
        if score > 0:
            counts["agree"] += 1
            for_weights.append(weight)
            any_weights.append(weight)
        elif score < 0:
            counts["contradict"] += 1
            any_weights.append(weight)
        else:
            counts["neutral"] += 1
    # `math.fsum` (correctly rounded, order-free) so a re-ordered matrix cannot move `a`.
    return counts, math.fsum(for_weights), math.fsum(any_weights)


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = int(value)
    return out if out >= 0 else None


# ── the verdict for one market ─────────────────────────────────────────────────────────────
def align_market(
    family: str,
    matrix: Mapping[str, Any],
    sources: Any,
    *,
    coverage_n: int,
    green: int = 0,
    applicable: int = 0,
    weights: Any = DEFAULT_WEIGHTS,
    row_weight: Any = None,
    support_min: float = 60.0,
    line: float | None = None,
) -> dict[str, Any]:
    """One market's §4.3/§4.4 record:

    ``{"agree", "contradict", "neutral", "killerRows", "support", "contradicted", "status"}``.

    * ``a`` — weight-aligned share of the rows that speak (§4.3);
    * ``b`` — source consensus share, independence-group capped (§6.3 rule 2);
    * ``c`` — ``green / applicable``, or None when the engine supplied no applicable group;
    * ``status`` — ``"partial"`` when fewer than `MIN_SCORED_ROWS` rows speak, fewer than
      `MIN_SOURCES` sources speak, or ``a``/``b`` is undefined (§4.4 property 2);
    * ``contradicted`` — one killer row and a COMPLETE alignment. **A partial alignment can
      never veto** (§4.5 row 6), so a killer row on thin data is recorded in ``killerRows`` and
      ignored by `contradicted` — visible, never decisive.

    ``line`` is an ADDITIVE keyword over the frozen signature: the family alone cannot tell
    Over 1.5 from Over 2.5, and refusing a line would silently score every total market as
    neutral. Every frozen call site stays valid (default ``None`` ⇒ line-free rows only).

    ``coverage_n`` and ``support_min`` are carried, not applied: the matrix depth and the
    §4.5 gate threshold belong to the caller (§4.5 rows 2-3), so the threshold is stated in one
    place and `support` here is always the raw number.
    """
    del coverage_n, support_min          # carried for the caller; see the docstring above
    line_value = _num(line)
    rows = _rows_of(matrix)
    counts, weighted_for, weighted_any = _scored(rows, family, line_value, row_weight)
    a = (weighted_for / weighted_any) if weighted_any > 0.0 else None
    b, speaking_sources = _consensus(family, sources)
    green_n = _int_or_none(green) or 0
    applicable_n = _int_or_none(applicable) or 0
    c = (green_n / applicable_n) if applicable_n > 0 else None
    support = support_from(a, b, c, weights)
    killers = _killer_rows(family, rows, line_value)
    complete = (
        support is not None
        and (counts["agree"] + counts["contradict"]) >= MIN_SCORED_ROWS
        and speaking_sources >= MIN_SOURCES
    )
    return {
        "agree": counts["agree"],
        "contradict": counts["contradict"],
        "neutral": counts["neutral"],
        "killerRows": killers,
        "support": None if support is None else round(support, 1),
        "contradicted": bool(killers) and complete,
        "status": "complete" if complete else "partial",
    }


def _market_ids(market_ids: Any) -> list[str]:
    """Order-stable, de-duplicated ids: the same input always produces the same dict."""
    out: list[str] = []
    for market_id in market_ids if isinstance(market_ids, (list, tuple)) else ():
        if isinstance(market_id, str) and market_id not in out:
            out.append(market_id)
    return out


def _per_market(value: Any, market_id: str, default: Any) -> Any:
    """A build-wide value, or a per-market override from a mapping."""
    if isinstance(value, Mapping):
        return value.get(market_id, default)
    return default if value is None else value


def build_alignment(
    matrix: Mapping[str, Any], sources: Any, market_ids: Any, **kw: Any
) -> dict[str, dict[str, Any]]:
    """``{market_id: align_market(...)}`` for every id that maps to a §4.4 family (§4.4, last
    paragraph of the freeze entry).

    * ids whose `family_of` is None are SKIPPED — an unmodelled market gets no entry, so
      `intel_contract.support_of` answers None and §4.5 row 1 applies (fail-open, no action);
    * order-stable and de-duplicated, and every source sum runs over sorted keys, so the same
      input yields the same dict regardless of source-list order;
    * ``kw`` accepts ``weights``, ``row_weight``, ``support_min``, ``green``, ``applicable``
      and ``lines``/``line`` — each may be a scalar or a per-market-id mapping.
    """
    lines = kw.get("lines")
    row_weight = kw.get("row_weight")
    weights = kw.get("weights", DEFAULT_WEIGHTS)
    support_min = kw.get("support_min", 60.0)
    green = kw.get("green", 0)
    applicable = kw.get("applicable", 0)
    matrix_obj = matrix if isinstance(matrix, Mapping) else {}
    coverage = _int_or_none(matrix_obj.get("coverageN"))
    coverage_n = coverage if coverage is not None else len(_rows_of(matrix_obj))
    out: dict[str, dict[str, Any]] = {}
    for market_id in _market_ids(market_ids):
        family = family_of(market_id)
        if family is None:
            continue
        line = _num(_per_market(lines, market_id, None))
        if line is None:
            line = _num(kw.get("line"))
        if line is None:
            line = line_of(market_id)
        out[market_id] = align_market(
            family,
            matrix_obj,
            sources,
            coverage_n=coverage_n,
            green=_per_market(green, market_id, 0),
            applicable=_per_market(applicable, market_id, 0),
            weights=weights,
            row_weight=row_weight,
            support_min=support_min,
            line=line,
        )
    return out

