"""Independent re-derivation of the ORACLE method (spec §2–§10).

Written from docs/method/ORACLE_METHOD.md and contract/method_params.json only.
Every constant is read from params; operation order follows the spec where it
says the order matters (q3 before offset, H outer / ρ / S inner, strict '<').
"""

from __future__ import annotations

import math
import re
import unicodedata

import numpy as np

from . import grid as gr
from .data import (
    ladder_keys, ladder_lookup, ladder_of, load_method_state, load_params, market_index, num, odds_num, parse_iso,
    resolve_profile,
)
from . import ev_gate_flip as _EFV
from . import slip_promotion as _SPV
from .devig import fair_sum2, fair_three_way, fair_two_way, shin_book, shin_two_way  # noqa: F401

#: §23.12 (2026-10-17.1, PR C WS7): SeasonVenue (own-venue GF/GA, E1) and
#: ShotsProxy (shots-on-target x league conversion, E6) are goal families,
#: built only on the normative profile (build_families ``wiring``), so the
#: reference replay cannot move whatever keys a sidecar carries.
FAMILY_ORDER = ("Season", "SeasonVenue", "Recent5", "xG(real)", "H2H", "Table", "ShotsProxy", "Context")
CLASS_FAMILIES = {
    "G": ("Season", "SeasonVenue", "Recent5", "xG(real)", "H2H", "ShotsProxy"),
    "R": FAMILY_ORDER,
}
DC_TRIO = ("Home or Draw", "Home or Away", "Draw or Away")
# §16.5: DC selection -> the two 1X2 outcomes it covers; DC market -> its 1X2 book.
DC_PARTS = {"Home or Draw": ("Home", "Draw"), "Home or Away": ("Home", "Away"), "Draw or Away": ("Draw", "Away")}
DC_BOOK = {"Double Chance": "1X2", "2nd Half - Double Chance": "2nd Half - 1X2"}
# §16.4 recalibration class "H" (half-time / 2nd-half markets): every universe row
# whose settlement reads a half grid (§4.3: Win Either Half, Both Halves Under, 2nd Half 1X2 / DC).
# WP1 (2026-10-13.1): 1st Half Over 0.5 (`fh_o05`, §4.8 row 33) reads the F grid too.
HALF_ROW_IDS = frozenset({"weh_h", "weh_a", "bhu15_no", "sh_d", "shdc_12", "shdc_1x", "shdc_x2", "fh_o05"})

#: WP1 (2026-10-13.1, spec §8.1): single picks that MUST NOT ship. The normative universe
#: no longer carries these rows (reference keeps them for W9); they stay eligible inside
#: slips that list them (INSURANCE).
BANNED_SINGLE_IDS = frozenset({"x12_d", "sh_d"})
#: The same ban matched on the display label (the normative universe has no rows to match,
#: so safety matches labels, not row ids).
BANNED_SINGLE_LABELS = frozenset({("1X2", "Draw"), ("2nd Half - 1X2", "Draw")})

CENSUS_KEYS = ("BETTING_CLOSED", "INSUFFICIENT_DATA", "STRONG", "SUPPORTED", "NO_BET")
#: §23.10 D4 (2026-10-15.2): fixture-level NO-BET status, live only (checked before scoring).
ENTITY_MISMATCH = "DATA_ENTITY_MISMATCH"
#: fixture-level statuses that carry no families, candidates or closest candidate.
FIXTURE_NO_BET = ("BETTING_CLOSED", "INSUFFICIENT_DATA", ENTITY_MISMATCH)


def q3(x: float) -> float:
    """§6.5 numpy round(x, 3): round-half-even of the double product x·1000."""
    return round(x * 1000) / 1000


def shrink(r, n, m, k):
    return (r * n + m * k) / (n + k)


def fmt_h(x: float) -> str:
    """§4.4 display: '0' for 0, '+%g' for x > 0, '%g' for x < 0."""
    if x == 0:
        return "0"
    if x > 0:
        return "+" + ("%g" % x)
    return "%g" % x


# ---------------------------------------------------------------------------
# Universe (§4.8)
# ---------------------------------------------------------------------------

def _two(name, spec, sel, partner, gb=None):
    return {"kind": "two", "name": name, "spec": spec, "sel": sel, "partner": partner, "gb": gb}


def _three(name, spec, sel):
    return {"kind": "three", "name": name, "spec": spec, "sel": sel}


def _sum2(name, spec, sel):
    return {"kind": "sum2", "name": name, "spec": spec, "sel": sel}


def _ou_over(L):
    return lambda g: gr.total_over(g["G"], L)


def _ou_under(L):
    return lambda g: gr.total_under(g["G"], L)


def _fh_over05(g):
    """WP1 §4.8 row 33: 1st Half Over 0.5 off the first-half grid (Q = 0: an x.5 line never pushes)."""
    return 1 - gr.le_total(g["F"], 0), 0.0


def _lspec(L):
    return "total=" + ("%g" % L)


def _row(cid, cat, side, cls, price, ev, rate=None, restricted=False, bind=None):
    return {"id": cid, "cat": cat, "side": side, "cls": cls, "price": price, "ev": ev,
            "rate": rate, "restricted": restricted, "bind": bind}


def base_rows(extra: bool) -> list:
    """Rows 1–18 in reference order; rows 19–30 when `extra` (normative)."""
    gb15 = ("Goal Bounds", "", "2-5+", "0-1") if extra else None
    gb25 = ("Goal Bounds", "", "3-5+", "0-2") if extra else None
    rows = [
        _row("ou_o15", "Over/Under", "Over 1.5", "G", _two("Over/Under", "total=1.5", "Over 1.5", "Under 1.5", gb15), _ou_over(1.5), rate=(1.5, "over")),
        _row("ou_o2", "Over/Under", "Over 2", "G", _two("Over/Under", "total=2", "Over 2", "Under 2"), _ou_over(2.0)),
        _row("ou_o25", "Over/Under", "Over 2.5", "G", _two("Over/Under", "total=2.5", "Over 2.5", "Under 2.5", gb25), _ou_over(2.5), rate=(2.5, "over")),
        _row("ou_o3", "Over/Under", "Over 3", "G", _two("Over/Under", "total=3", "Over 3", "Under 3"), _ou_over(3.0)),
        _row("orh25", "Home Team Or Over", "Home or Over 2.5", "G", _two("Home Team Or Over X.5", "total=2.5", "Yes", "No"),
             lambda g: (gr.or_over_yes(g["G"], "home", 2.5), 0.0), bind=("Home Team or Over 2.5", "Yes")),
        _row("ora25", "Away Team Or Over", "Away or Over 2.5", "G", _two("Away Team Or Over X.5", "total=2.5", "Yes", "No"),
             lambda g: (gr.or_over_yes(g["G"], "away", 2.5), 0.0), bind=("Away or Over 2.5", "Yes")),
        _row("weh_h", "Home To Win Either Half", "Yes", "R", _two("Home To Win Either Half", "", "Yes", "No"),
             lambda g: (1 - (1 - gr.Ph(g["F"])) * (1 - gr.Ph(g["S"])), 0.0), bind=("Win Either Half", "Yes")),
        _row("weh_a", "Away To Win Either Half", "Yes", "R", _two("Away To Win Either Half", "", "Yes", "No"),
             lambda g: (1 - (1 - gr.Pa(g["F"])) * (1 - gr.Pa(g["S"])), 0.0), bind=("Win Either Half", "Yes")),
        _row("bhu15_no", "Both Halves Under 1.5", "No", "G", _two("Both Halves Under X.5", "total=1.5", "No", "Yes"),
             lambda g: (1 - gr.le_total(g["F"], 1) * gr.le_total(g["S"], 1), 0.0), bind=("Both Halves Under 1.5", "No")),
        _row("dnb_h", "Draw No Bet", "Home", "R", _two("Draw No Bet", "", "Home", "Away"),
             lambda g: (gr.Ph(g["G"]), gr.Px(g["G"]))),
        _row("dnb_a", "Draw No Bet", "Away", "R", _two("Draw No Bet", "", "Away", "Home"),
             lambda g: (gr.Pa(g["G"]), gr.Px(g["G"]))),
        _row("x12_h", "1X2", "Home", "R", _three("1X2", "", "Home"), lambda g: (gr.Ph(g["G"]), 0.0)),
        _row("x12_d", "1X2", "Draw", "R", _three("1X2", "", "Draw"), lambda g: (gr.Px(g["G"]), 0.0)),
        _row("dc_1x", "Double Chance", "Home or Draw", "R", _sum2("Double Chance", "", "Home or Draw"), lambda g: (1 - gr.Pa(g["G"]), 0.0)),
        _row("dc_x2", "Double Chance", "Draw or Away", "R", _sum2("Double Chance", "", "Draw or Away"), lambda g: (1 - gr.Ph(g["G"]), 0.0)),
        _row("dc_12", "Double Chance", "Home or Away", "R", _sum2("Double Chance", "", "Home or Away"), lambda g: (1 - gr.Px(g["G"]), 0.0)),
        _row("sh_d", "2nd Half - 1X2", "Draw", "R", _three("2nd Half - 1X2", "", "Draw"), lambda g: (gr.Px(g["S"]), 0.0)),
        _row("shdc_12", "2nd Half - Double Chance", "Home or Away", "R", _sum2("2nd Half - Double Chance", "", "Home or Away"),
             lambda g: (1 - gr.Px(g["S"]), 0.0)),
    ]
    if not extra:
        return rows
    rows += [
        _row("ou_o35", "Over/Under", "Over 3.5", "G", _two("Over/Under", "total=3.5", "Over 3.5", "Under 3.5"), _ou_over(3.5), rate=(3.5, "over")),
        _row("shdc_1x", "2nd Half - Double Chance", "Home or Draw", "R", _sum2("2nd Half - Double Chance", "", "Home or Draw"),
             lambda g: (1 - gr.Pa(g["S"]), 0.0)),
        _row("shdc_x2", "2nd Half - Double Chance", "Draw or Away", "R", _sum2("2nd Half - Double Chance", "", "Draw or Away"),
             lambda g: (1 - gr.Ph(g["S"]), 0.0)),
    ]
    for team, nm, pre in (("home", "Home O/U", "tth"), ("away", "Away O/U", "tta")):
        for L in (1.5, 2.5, 3.5):
            # WP1 team-total Goal Bounds alts (the existing bands, which are open-ended:
            # `2-3+` = 2 or more = Over 1.5, `3+` = 3 or more = Over 2.5; §5.5 better-price rule).
            gb = None
            if L == 1.5:
                gb = (f"Goal Bounds - {'Home' if team == 'home' else 'Away'}", "", "2-3+", "0-1")
            elif L == 2.5:
                gb = (f"Goal Bounds - {'Home' if team == 'home' else 'Away'}", "", "3+", "0-2")
            rows.append(_row(f"{pre}_o{str(L).replace('.', '')}", nm, f"Over {L:g}", "G",
                             _two(nm, _lspec(L), f"Over {L:g}", f"Under {L:g}", gb),
                             (lambda t, l: lambda g: gr.team_over(g["G"], t, l))(team, L)))
    for team, nm, pre, gbn in (("home", "Home O/U", "tth", "Goal Bounds - Home"), ("away", "Away O/U", "tta", "Goal Bounds - Away")):
        rows.append(_row(f"{pre}_o05", nm, "Over 0.5", "G", _two(nm, "total=0.5", "Over 0.5", "Under 0.5", (gbn, "", "1-3+", "0")),
                         (lambda t: lambda g: gr.team_over(g["G"], t, 0.5))(team)))
    # WP1 (2026-10-13.1, §4.8 rows 32–35, normative only): 1st Half Over 0.5 (class H via
    # HALF_ROW_IDS), Total Over 0.5 (+ Goal Bounds `1-5+` alt), Under 3.5 / Under 4.5
    # (shippable, §8.1). Order matches the engine's canonical order (fh first); it is the
    # within-fixture tie-break, so the order itself is part of the contract. Row 32 is
    # `total_over05_row()` so the slip-only extension prices the identical row.
    # Draws ship no single picks (§8.1): x12_d / sh_d are not normative universe rows
    # (reference keeps them for W9); they stay eligible inside slips that list them.
    rows.append(_row("fh_o05", "1st Half - Over/Under", "Over 0.5", "G",
                     _two("1st Half - Over/Under", "total=0.5", "Over 0.5", "Under 0.5"), _fh_over05))
    rows.append(total_over05_row())
    rows.append(_row("ou_u35", "Over/Under", "Under 3.5", "G",
                     _two("Over/Under", "total=3.5", "Under 3.5", "Over 3.5"), _ou_under(3.5),
                     rate=(3.5, "under")))
    rows.append(_row("ou_u45", "Over/Under", "Under 4.5", "G",
                     _two("Over/Under", "total=4.5", "Under 4.5", "Over 4.5"), _ou_under(4.5),
                     rate=(4.5, "under")))
    rows = [r for r in rows if r["id"] not in BANNED_SINGLE_IDS]
    return rows


# §19.5 goal-rich Over floor markets are read from params ``gates.goalrich_over_markets`` (names such as
# ou_o1.5, total_o0.5, tth_o0.5, tta_o0.5, ou_o0.5, fh_o0.5), never hard-coded; this table is only the verifier's own spelling
# of a params name as a market id.
_GR_NAME_TO_ID = {"ou_o1.5": "ou_o15", "total_o0.5": "ou_o05", "tth_o0.5": "tth_o05", "tta_o0.5": "tta_o05",
                  "ou_o0.5": "ou_o05", "fh_o0.5": "fh_o05"}


def goalrich_over_ids(P) -> tuple:
    """Market ids of the §19.5 goal-rich Over floor, from ``P["gates"]["goalrich_over_markets"]``."""
    out = []
    for name in P["gates"].get("goalrich_over_markets", []):
        if name not in _GR_NAME_TO_ID:
            raise ValueError(f"unknown gates.goalrich_over_markets entry {name!r}")
        out.append(_GR_NAME_TO_ID[name])
    return tuple(out)


#: Default-params view for callers without a ``P`` in hand (checks.py); the run path uses ``goalrich_over_ids(P)``.
GOALRICH_OVER_IDS = goalrich_over_ids(load_params())


def total_over05_row():
    """WP1 §4.8 row 32: Total Over 0.5 (+ `Goal Bounds` `1-5+` alt price). The same row
    object serves the main universe and the slip-only extension (one definition)."""
    return _row("ou_o05", "Over/Under", "Over 0.5", "G",
                _two("Over/Under", "total=0.5", "Over 0.5", "Under 0.5", ("Goal Bounds", "", "1-5+", "0")),
                _ou_over(0.5))


def btts_yes_row():
    """§23 row 14: BTTS/GG (win iff home >= 1 and away >= 1)."""
    return _row("btts_yes", "GG/NG", "Yes", "G", _two("GG/NG", "", "Yes", "No"),
                lambda g: (gr.btts_yes(g["G"]), 0.0))


def _half_totals(G):
    """Marginal goal-count distribution of one half grid (index = goals)."""
    T = gr.masks(G)["T"]
    return [float(G[T == k].sum()) for k in range(int(T.max()) + 1)]


def _team_half_totals(G, side):
    X = gr.masks(G)["I"] if side == "home" else gr.masks(G)["J"]
    return [float(G[X == k].sum()) for k in range(int(X.max()) + 1)]


def _hsh_prob(which, side=None):
    """Highest-scoring-half probability over the two independent half grids."""
    def fn(g):
        p1 = _half_totals(g["F"]) if side is None else _team_half_totals(g["F"], side)
        p2 = _half_totals(g["S"]) if side is None else _team_half_totals(g["S"], side)
        if which == "1h":
            return sum(p1[a] * p2[b] for a in range(len(p1)) for b in range(a)), 0.0
        if which == "2h":
            return sum(p1[a] * p2[b] for b in range(len(p2)) for a in range(b)), 0.0
        return sum(p1[k] * p2[k] for k in range(min(len(p1), len(p2)))), 0.0
    return fn


def _cs(side):
    """Clean sheet: the opponent scores zero on the FT grid."""
    return ((lambda g: (gr.team_under(g["G"], "away", 0.5)[0], 0.0)) if side == "home"
            else (lambda g: (gr.team_under(g["G"], "home", 0.5)[0], 0.0)))


def _cs_half(side):
    """First-half clean sheet: the opponent's 1H goals are zero (F grid)."""
    return ((lambda g: (gr.team_under(g["F"], "away", 0.5)[0], 0.0)) if side == "home"
            else (lambda g: (gr.team_under(g["F"], "home", 0.5)[0], 0.0)))


def _wtn(side):
    """Win to nil: win AND the opponent scores zero (FT grid)."""
    if side == "home":
        return lambda g: (float(g["G"][1:, 0].sum()), 0.0)
    return lambda g: (float(g["G"][0, 1:].sum()), 0.0)


def _both_halves_over(L):
    return lambda g: (gr.total_over(g["F"], L)[0] * gr.total_over(g["S"], L)[0], 0.0)


def _both_halves_under(L):
    return lambda g: (gr.total_under(g["F"], L)[0] * gr.total_under(g["S"], L)[0], 0.0)


def _team_both_halves(side):
    return lambda g: (gr.team_over(g["F"], side, 0.5)[0] * gr.team_over(g["S"], side, 0.5)[0], 0.0)


def _wbh(side):
    if side == "home":
        return lambda g: (gr.Ph(g["F"]) * gr.Ph(g["S"]), 0.0)
    return lambda g: (gr.Pa(g["F"]) * gr.Pa(g["S"]), 0.0)


def _no_of(fn):
    return lambda g: (1 - fn(g)[0], 0.0)


def _activation_rows() -> list:
    """§23 owner activation (2026-10-21): the formerly shadow/restricted rows the
    engine now admits, in engine canonical order. Kept separate so the verifier
    can mirror the live universe without changing the frozen reference rows."""
    return [
        _row("ou_1h_o15", "1st Half - Over/Under", "Over 1.5", "G",
             _two("1st Half - Over/Under", "total=1.5", "Over 1.5", "Under 1.5"),
             lambda g: gr.total_over(g["F"], 1.5)),
        _row("ou_1h_u15", "1st Half - Over/Under", "Under 1.5", "G",
             _two("1st Half - Over/Under", "total=1.5", "Under 1.5", "Over 1.5"),
             lambda g: gr.total_under(g["F"], 1.5)),
        # [2026-10-21] Booking-label mapping (audit tail). The feed does NOT use one
        # name for both halves: `1st Half - Over/Under` (scraper market 68) but
        # `2nd Half - Total` (market 90). The row label stays `2nd Half -
        # Over/Under` (the §23.1 universe name the pick's cat/side carry); the
        # `price.name` is the feed name, so the de-vig partner lookup and the §10.7(3)
        # booking triple resolve instead of dropping the pick as
        # LABEL_MISMATCH + FAIR_UNDEFINED.
        _row("ou_2h_o15", "2nd Half - Over/Under", "Over 1.5", "G",
             _two("2nd Half - Total", "total=1.5", "Over 1.5", "Under 1.5"),
             lambda g: gr.total_over(g["S"], 1.5)),
        _row("ou_2h_u15", "2nd Half - Over/Under", "Under 1.5", "G",
             _two("2nd Half - Total", "total=1.5", "Under 1.5", "Over 1.5"),
             lambda g: gr.total_under(g["S"], 1.5)),
        _row("tth_1h_o05", "1st Half - Home O/U", "Over 0.5", "G",
             _two("1st Half - Home O/U", "total=0.5", "Over 0.5", "Under 0.5"),
             lambda g: gr.team_over(g["F"], "home", 0.5)),
        _row("tta_1h_o05", "1st Half - Away O/U", "Over 0.5", "G",
             _two("1st Half - Away O/U", "total=0.5", "Over 0.5", "Under 0.5"),
             lambda g: gr.team_over(g["F"], "away", 0.5)),
        # [2026-10-21] Booking-label mapping (audit tail): the feed names the pair
        # `Both Halves Over X.5` / `Both Halves Under X.5` (scraper markets 58 / 59),
        # never `Both Halves Over 1.5`. The row labels stay the §23.1 universe names;
        # `price.name` is the feed name (`bhu15_no` already spelled it correctly), so
        # the de-vig partner and the §10.7(3) booking triple resolve.
        _row("bh_o05", "Both Halves Over 0.5", "Yes", "G",
             _two("Both Halves Over X.5", "total=0.5", "Yes", "No"), _both_halves_over(0.5)),
        _row("bh_o15", "Both Halves Over 1.5", "Yes", "G",
             _two("Both Halves Over X.5", "total=1.5", "Yes", "No"), _both_halves_over(1.5)),
        _row("bh_u15", "Both Halves Under 1.5", "Yes", "G",
             _two("Both Halves Under X.5", "total=1.5", "Yes", "No"), _both_halves_under(1.5)),
        _row("wtn_both_h", "Home To Score Both Halves", "Yes", "G",
             _two("Home To Score In Both Halves", "", "Yes", "No"), _team_both_halves("home")),
        _row("wtn_both_a", "Away To Score Both Halves", "Yes", "G",
             _two("Away To Score In Both Halves", "", "Yes", "No"), _team_both_halves("away")),
        _row("wbh_h", "Home To Win Both Halves", "Yes", "R",
             _two("Home To Win Both Halves", "", "Yes", "No"), _wbh("home")),
        _row("wbh_a", "Away To Win Both Halves", "Yes", "R",
             _two("Away To Win Both Halves", "", "Yes", "No"), _wbh("away")),
        _row("hsh_1h", "Highest Scoring Half - 1st", "1st half", "R",
             _three("Highest Scoring Half", "", "1st half"), _hsh_prob("1h")),
        _row("hsh_2h", "Highest Scoring Half - 2nd", "2nd half", "R",
             _three("Highest Scoring Half", "", "2nd half"), _hsh_prob("2h")),
        _row("hsh_eq", "Highest Scoring Half - Equal", "Equal", "R",
             _three("Highest Scoring Half", "", "Equal"), _hsh_prob("eq")),
        _row("btts_1h", "1st Half - GG/NG", "Yes", "G",
             _two("1st Half - GG/NG", "", "Yes", "No"), lambda g: (gr.btts_yes(g["F"]), 0.0)),
        _row("btts_2h", "2nd Half - GG/NG", "Yes", "G",
             _two("2nd Half - GG/NG", "", "Yes", "No"), lambda g: (gr.btts_yes(g["S"]), 0.0)),
        _row("cs_h", "Clean Sheet - Home", "Yes", "G",
             _two("Home Team Clean Sheet", "", "Yes", "No"), _cs("home")),
        _row("cs_a", "Clean Sheet - Away", "Yes", "G",
             _two("Away Team Clean Sheet", "", "Yes", "No"), _cs("away")),
        _row("tth_2h_o15", "2nd Half - Home Team Total", "Over 1.5", "G",
             _two("2nd Half - Home Team Total", "total=1.5", "Over 1.5", "Under 1.5"),
             lambda g: gr.team_over(g["S"], "home", 1.5)),
        _row("tta_2h_o15", "2nd Half - Away Team Total", "Over 1.5", "G",
             _two("2nd Half - Away Team Total", "total=1.5", "Over 1.5", "Under 1.5"),
             lambda g: gr.team_over(g["S"], "away", 1.5)),
        _row("cs_1h_h", "1st Half - Home Clean Sheet", "Yes", "G",
             _two("1st Half - Home Clean Sheet", "", "Yes", "No"), _cs_half("home")),
        _row("cs_1h_a", "1st Half - Away Clean Sheet", "Yes", "G",
             _two("1st Half - Away Clean Sheet", "", "Yes", "No"), _cs_half("away")),
        _row("hsh_home_1h", "Home Highest Scoring Half - 1st half", "1st half", "R",
             _three("Home Highest Scoring Half", "", "1st half"), _hsh_prob("1h", "home")),
        _row("hsh_home_2h", "Home Highest Scoring Half - 2nd half", "2nd half", "R",
             _three("Home Highest Scoring Half", "", "2nd half"), _hsh_prob("2h", "home")),
        _row("hsh_home_eq", "Home Highest Scoring Half - Equal", "Equal", "R",
             _three("Home Highest Scoring Half", "", "Equal"), _hsh_prob("eq", "home")),
        _row("hsh_away_1h", "Away Highest Scoring Half - 1st half", "1st half", "R",
             _three("Away Highest Scoring Half", "", "1st half"), _hsh_prob("1h", "away")),
        _row("hsh_away_2h", "Away Highest Scoring Half - 2nd half", "2nd half", "R",
             _three("Away Highest Scoring Half", "", "2nd half"), _hsh_prob("2h", "away")),
        _row("hsh_away_eq", "Away Highest Scoring Half - Equal", "Equal", "R",
             _three("Away Highest Scoring Half", "", "Equal"), _hsh_prob("eq", "away")),
        _row("wtn_h", "Win To Nil - Home", "Yes", "G",
             _two("Home Team to Win to Nil", "", "Yes", "No"), _wtn("home")),
        _row("wtn_a", "Win To Nil - Away", "Yes", "G",
             _two("Away Team to Win to Nil", "", "Yes", "No"), _wtn("away")),
        _row("btts_no", "GG/NG", "No", "G", _two("GG/NG", "", "No", "Yes"),
             _no_of(lambda g: (gr.btts_yes(g["G"]), 0.0))),
        _row("ou_u15", "Over/Under", "Under 1.5", "G",
             _two("Over/Under", "total=1.5", "Under 1.5", "Over 1.5"), _ou_under(1.5)),
        _row("ou_u25", "Over/Under", "Under 2.5", "G",
             _two("Over/Under", "total=2.5", "Under 2.5", "Over 2.5"), _ou_under(2.5)),
        _row("x12_a", "1X2", "Away", "R", _three("1X2", "", "Away"), lambda g: (gr.Pa(g["G"]), 0.0)),
        _row("ou_u2", "Over/Under", "Under 2", "G",
             _two("Over/Under", "total=2", "Under 2", "Over 2"), _ou_under(2.0)),
        _row("ou_u3", "Over/Under", "Under 3", "G",
             _two("Over/Under", "total=3", "Under 3", "Over 3"), _ou_under(3.0)),
    ] + [
        _row(f"tth_u{str(L).replace('.', '')}", "Home O/U", f"Under {L:g}", "G",
             _two("Home O/U", _lspec(L), f"Under {L:g}", f"Over {L:g}"),
             (lambda l: lambda g: gr.team_under(g["G"], "home", l))(L))
        for L in (0.5, 1.5, 2.5, 3.5)
    ] + [
        _row(f"tta_u{str(L).replace('.', '')}", "Away O/U", f"Under {L:g}", "G",
             _two("Away O/U", _lspec(L), f"Under {L:g}", f"Over {L:g}"),
             (lambda l: lambda g: gr.team_under(g["G"], "away", l))(L))
        for L in (0.5, 1.5, 2.5, 3.5)
    ] + [
        _row("orh25_no", "Home Team Or Over", "Home or Over 2.5 - No", "G",
             _two("Home Team Or Over X.5", "total=2.5", "No", "Yes"),
             _no_of(lambda g: (gr.or_over_yes(g["G"], "home", 2.5), 0.0))),
        _row("ora25_no", "Away Team Or Over", "Away or Over 2.5 - No", "G",
             _two("Away Team Or Over X.5", "total=2.5", "No", "Yes"),
             _no_of(lambda g: (gr.or_over_yes(g["G"], "away", 2.5), 0.0))),
        _row("ord25_no", "Draw Or Over", "Draw or Over 2.5 - No", "G",
             _two("Draw Or Over X.5", "total=2.5", "No", "Yes"),
             _no_of(lambda g: (gr.or_over_yes(g["G"], "draw", 2.5), 0.0))),
    ]


def seven_universe_rows() -> list:
    """§23.1 canonical universe order: the §4.8 normative rows in their own order,
    with §23 row 14 (BTTS Yes) placed right after the team Over 0.5 rows (the end
    of the extra-market block, before the WP1 rows 32–35), then the formerly
    shadow/restricted rows activated by the owner on 2026-10-21."""
    rows = []
    for r in base_rows(True):
        rows.append(r)
        if r["id"] == "tta_o05":
            rows.append(btts_yes_row())
    rows += _activation_rows()
    return rows


def seven_goal_rows(P=None) -> list:
    """§23 live goal universe: allowed ids only, in canonical universe order
    (§23.1; the last tie-break of R). No AH rungs, no restricted rows, no other
    markets. An allowed id the verifier has no row for is a contract error."""
    if not isinstance(P, dict):
        P = load_params()
    ids = allowed_ids(P)
    rows = seven_universe_rows()
    known = {r["id"] for r in rows}
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise ValueError(f"allowed_markets.ids has id(s) with no verifier universe row: {unknown}")
    want = set(ids)
    return [r for r in rows if r["id"] in want]


def allowed_ids(P) -> list:
    return list(((P.get("allowed_markets") or {}).get("ids")) or [])


def allowed_prefixes(P) -> list:
    AM = P.get("allowed_markets") or {}
    return list(AM.get("prefixes") or []) + list(AM.get("corner_prefixes") or [])


def is_allowed_id(market_id, P) -> bool:
    mid = market_id or ""
    if mid in allowed_ids(P):
        return True
    if mid.startswith(("ah_home_", "ah_away_")):
        return True
    return any(mid.startswith(p) for p in allowed_prefixes(P) if p)


def extension_rows() -> list:
    """§18.1 / §18.2 slips 3, 10 and 11 (DC12): rows scored with the low odds floor (slips10.low_odds_floor ≤ o <
    gates.odds_min) for the slip pool. (Total Over 0.5 is also WP1 row 32 of the single-pick
    universe; the same row object is re-scored here below gates.odds_min. DC12 joins the
    extension so sub-1.25 Home-or-Away legs reach the verifier's DC12 slip.)"""
    from .slips18 import EXTENSION_IDS
    rows = {r["id"]: r for r in base_rows(True)}
    return [rows[i] for i in EXTENSION_IDS]


def restricted_rows() -> list:
    rows = []
    # WP1 (2026-10-13.1, §8.1): Under 3.5 / Under 4.5 sides are shippable (§4.8 rows 34–35),
    # so the restricted Under rows stop at 3.0 (Over/Under) and 2.5 (team totals).
    for L in (1.5, 2.0, 2.5, 3.0):
        rate = (L, "under") if L in (1.5, 2.5) else None
        rows.append(_row(f"r_ou_u{L:g}", "Over/Under", f"Under {L:g}", "G",
                         _two("Over/Under", _lspec(L), f"Under {L:g}", f"Over {L:g}"), _ou_under(L), rate=rate, restricted=True))
    for team, nm in (("home", "Home O/U"), ("away", "Away O/U")):
        for L in (0.5, 1.5, 2.5):
            rows.append(_row(f"r_{team}_u{L:g}", nm, f"Under {L:g}", "G",
                             _two(nm, _lspec(L), f"Under {L:g}", f"Over {L:g}"),
                             (lambda t, l: lambda g: gr.team_under(g["G"], t, l))(team, L), restricted=True))
    rows.append(_row("r_btts_no", "GG/NG", "No", "G", _two("GG/NG", "", "No", "Yes"),
                     lambda g: (1 - gr.btts_yes(g["G"]), 0.0), restricted=True))
    for who, cat, mname in (("home", "Home Team Or Over", "Home Team Or Over X.5"),
                            ("away", "Away Team Or Over", "Away Team Or Over X.5"),
                            ("draw", "Draw Or Over", "Draw Or Over X.5")):
        rows.append(_row(f"r_{who}_or_over_no", cat, f"{who.capitalize()} or Over 2.5 - No", "G",
                         _two(mname, "total=2.5", "No", "Yes"),
                         (lambda w: lambda g: (1 - gr.or_over_yes(g["G"], w, 2.5), 0.0))(who), restricted=True))
    return rows


def ah_rows(ladder: dict, prof: dict, P: dict) -> list:
    rows = []

    def mk(side, k):
        lbl = ("Home (" + fmt_h(k) + ")") if side == "home" else ("Away (" + fmt_h(-k) + ")")
        return _row(f"ah_{side}_{k:g}", "Asian Handicap", lbl, "R",
                    {"kind": "ah", "key": k, "side": side},
                    (lambda s, kk: lambda g: gr.ah_event(g["G"], s, kk))(side, k))

    if prof["ah_rungs"] is not None:
        hk, ak = prof["ah_rungs"]
        return [mk("home", hk), mk("away", ak)]
    # Pre-2026-10-15.1 normative only (§23.3: seven builds no rungs); the
    # ladder window is the frozen reference_profile.ah_ladder copy.
    AL = P["reference_profile"]["ah_ladder"]
    lo, hi = AL["min"], AL["max"]
    keys = ladder_keys(ladder)
    for k in keys:
        if lo <= k <= hi:
            rows.append(mk("home", k))
    for k in sorted(keys, key=lambda x: -x):
        if lo <= -k <= hi:
            rows.append(mk("away", k))
    return rows


def _restricted_markets(P: dict, prof=None) -> list:
    """§23.3: the live (seven) profile has no restricted rows (every allowed id
    ships; anything else is NOT_ALLOWED_MARKET). Every other caller (reference
    profile, or no profile given) reads the frozen reference_profile.restricted
    (§13.1); the top-level block was retired in 2026-10-15.1."""
    if (prof or {}).get("seven"):
        return []
    return P["reference_profile"]["restricted"]["markets"]


def is_restricted(cat: str, side: str, P: dict, prof=None) -> bool:
    for r in _restricted_markets(P, prof):
        if re.search(r["category_pattern"], cat, re.IGNORECASE) and re.search(r["side_pattern"], side, re.IGNORECASE):
            return True
    return False


#: WP1 (2026-10-13.1, spec §8.1): an `Under 3.5` / `Under 4.5` side is an ordinary shippable
#: candidate wherever offered (§4.8 rows 34–35). The params Under rule is normative for
#: Under ≤ 3.0 only, so these two sides are carved out of every restriction test here
#: (selection, safety, slip structure). Forward-compatible: if the params pattern is ever
#: narrowed to match the spec text exactly, this carve-out is a no-op.
WP1_SHIPPABLE_UNDER_SIDES = frozenset({"Under 3.5", "Under 4.5"})


def is_restricted_wp1(cat: str, side: str, P: dict, prof=None) -> bool:
    """§8.1 restriction honouring the WP1 Under narrowing (see ``WP1_SHIPPABLE_UNDER_SIDES``)."""
    if (side or "") in WP1_SHIPPABLE_UNDER_SIDES:
        return False
    return is_restricted(cat, side, P, prof)


#: ── WP5 goal-slip gates (normative-only; reference profile never calls these) ──
#: Cup fixtures are ineligible for the goal slips OVER15 / GOALS_FAV / GOALRICH / GOALS
#: (still eligible elsewhere, still ranked, still reported with reason CUP_FIXTURE).
#: Over 3.5 ships there only through the asymmetric gate (else NO_ASYMMETRY).
WP5_GOAL_SLIP_KINDS = frozenset(("OVER15", "GOALS_FAV", "GOALRICH", "GOALS", "GOALS_RICH"))
CUP_FIXTURE = "CUP_FIXTURE"
NO_ASYMMETRY = "NO_ASYMMETRY"


def is_cup_fixture(league, P: dict) -> bool:
    """WP5 (a) mirror: league name matches ``senior.cup_pattern`` case-insensitive
    (same technique as the thin-league regex). Independently re-derived."""
    pat = (P.get("senior") or {}).get("cup_pattern") or "cup|copa|trophy|shield"
    try:
        return bool(re.search(pat, league or "", re.IGNORECASE))
    except re.error:
        return bool(re.search(r"cup|copa|trophy|shield", league or "", re.IGNORECASE))


def over35_asymmetry_ok(ev: dict, events, P: dict) -> bool:
    """WP5 (b) mirror: home attack (gf/played) top-3 AND away defence (ga/played)
    bottom-3 within the SAME leagueId group with >= min_teams standings teams.
    Independently re-derived; gate off (enabled false) returns True."""
    cfg = (P.get("gates") or {}).get("over35_asymmetric") or {}
    cfg = cfg if isinstance(cfg, dict) else {}
    if not cfg.get("enabled", True):
        return True
    try:
        min_teams = int(cfg.get("min_teams", 6))
    except (TypeError, ValueError):
        min_teams = 6
    lid = (ev or {}).get("leagueId")
    if not lid:
        return False
    teams: dict[str, tuple[float, float]] = {}
    for e in events or []:
        if (e or {}).get("leagueId") != lid:
            continue
        for side, name_key in (("home", "home"), ("away", "away")):
            team = str((e or {}).get(name_key) or "").strip().lower()
            if not team or team in teams:
                continue
            st = _g(e, "stats", "standings") or {}
            side_st = st.get(side) or {}
            played, gf, ga = num(side_st.get("played")), num(side_st.get("gf")), num(side_st.get("ga"))
            if played is None or gf is None or ga is None or played <= 0:
                continue
            teams[team] = (gf / played, ga / played)
    n = len(teams)
    if n < min_teams:
        return False
    home = str((ev or {}).get("home") or "").strip().lower()
    away = str((ev or {}).get("away") or "").strip().lower()
    if home not in teams or away not in teams:
        return False
    attack = sorted(teams.items(), key=lambda kv: (-kv[1][0], kv[0]))
    attack_rank = next(i for i, (t, _) in enumerate(attack) if t == home) + 1
    defence = sorted(teams.items(), key=lambda kv: (kv[1][1], kv[0]))
    defence_rank = next(i for i, (t, _) in enumerate(defence) if t == away) + 1
    return attack_rank <= 3 and defence_rank >= n - 2


def cap_type(row_or_cand: dict) -> str:
    """§9.4 / §13.4(c): (allMarkets name, specifier) of the PRICED market; every AH
    rung is the single type 'Asian Handicap'. A Goal Bounds booking counts under its
    O/U equivalent (§5.5 'one candidate under the O/U type key'), so the 12 cap
    cannot be dodged by booking Over 2.5 as Goal Bounds 3-5+."""
    if row_or_cand.get("cat") == "Asian Handicap":
        return "Asian Handicap"
    pr = row_or_cand.get("price") or {}
    return f"{pr.get('name')}|{pr.get('spec') or ''}"


# ---------------------------------------------------------------------------
# Pricing (§5)
# ---------------------------------------------------------------------------

def _shin_n_way(m: dict, sel, P):
    """§16.5 Shin over every priced outcome of an n-way book (needs ≥ 3), fair of `sel`."""
    priced = [(d, v) for d, v in m.items() if v]
    if len(priced) < 3 or not m.get(sel):
        return None
    dv = P["devig"] if P else {}
    r = shin_book([v for _, v in priced], dv.get("z_tol", 1e-12), dv.get("max_iter", 200))
    if r is None:
        return None
    return dict(zip([d for d, _ in priced], r[0]))[sel]


def price_row(row: dict, mk: dict, ladder: dict, devig: str = "proportional", P: dict | None = None):
    """Returns (odds, fair, fair_method, book_as, fair_prop) or None when fair undefined.

    devig "proportional" = §5 (reference); "shin" = §16.5 (normative). fair_prop is the
    §5 proportional value, kept for display (§16.5 "keep the proportional value")."""
    shin = devig == "shin"
    dv = (P or {}).get("devig") or {}
    zt, mi = dv.get("z_tol", 1e-12), dv.get("max_iter", 200)

    def two(a, b):
        return shin_two_way(a, b, zt, mi) if shin else fair_two_way(a, b)

    pr = row["price"]
    kind = pr["kind"]
    if kind == "ah":
        ks, rung = ladder_lookup(ladder, pr["key"])
        if rung is None:
            return None
        oh, oa = odds_num(rung.get("home")), odds_num(rung.get("away"))
        o, op = (oh, oa) if pr["side"] == "home" else (oa, oh)
        f = two(o, op)
        if f is None:
            return None
        return (o, f, "ah_ladder", {"market_name": "ahLadder", "specifier": ks, "selection_desc": pr["side"], "odds": o},
                fair_two_way(o, op))
    m = mk.get((pr["name"], pr["spec"])) or {}
    o = m.get(pr["sel"])
    if kind == "two":
        f = two(o, m.get(pr["partner"]))
        fp = fair_two_way(o, m.get(pr["partner"]))
        method = "two_way"
        book = {"market_name": pr["name"], "specifier": pr["spec"], "selection_desc": pr["sel"], "odds": o}
        gb = pr.get("gb")
        if gb is not None:
            gm = mk.get((gb[0], gb[1])) or {}
            ogb = gm.get(gb[2])
            if f is None:
                f = two(ogb, gm.get(gb[3]))
                fp = fair_two_way(ogb, gm.get(gb[3]))
                method = "goal_bounds_complement"
            if ogb is not None and (o is None or ogb > o):
                o = ogb
                book = {"market_name": gb[0], "specifier": gb[1], "selection_desc": gb[2], "odds": ogb}
        if f is None or o is None:
            return None
        return o, f, method, book, fp
    book = {"market_name": pr["name"], "specifier": pr["spec"], "selection_desc": pr["sel"], "odds": o}
    if kind == "three":
        fp = fair_three_way(o, list(m.values()))
        f = _shin_n_way(m, pr["sel"], P) if shin else fp
        return (o, f, "three_way", book, fp) if f is not None else None
    if kind == "sum2":
        trio = [v for d, v in m.items() if d in DC_TRIO]
        fp = fair_sum2(o, trio) if len(trio) == 3 else None
        if shin and o:
            # §16.5: fair(DC xy) = fair_x + fair_y of the Shin-de-vigged 1X2 (2H 1X2) book
            # of the same fixture when that book is offered; otherwise the §5.3 sum-2 rule.
            x12 = mk.get((DC_BOOK[pr["name"]], "")) or {}
            x, y = DC_PARTS[pr["sel"]]
            if all(x12.get(d) for d in ("Home", "Draw", "Away")):
                fx, fy = _shin_n_way(x12, x, P), _shin_n_way(x12, y, P)
                if fx is not None and fy is not None:
                    return o, fx + fy, "shin_1x2_sum", book, fp
        if len(trio) != 3:
            return None
        return (o, fp, "sum2", book, fp) if fp is not None else None
    raise ValueError(kind)


# ---------------------------------------------------------------------------
# Families (§3)
# ---------------------------------------------------------------------------

def _g(d, *path):
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    return d


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9 ]", " ", s)


def tokens(s: str, stop) -> set:
    return {w for w in norm_name(s).split() if len(w) > 2 and w not in stop}


def same_team(a, b, stop) -> bool:
    return bool(tokens(a, stop) & tokens(b, stop))


def full_name(s: str) -> str:
    """§16.8 'normalised full name': norm() with whitespace collapsed."""
    return " ".join(norm_name(s).split())


def h2h_orient(mh, ma, home, away, stop):
    """§16.8 orientation of one past meeting (mh v ma) against this fixture (home v away).

    Returns +1 (meeting's home team = this home team), −1 (reversed) or 0 (skip).
    1. Exact match of the normalised full names, in the §3.6 order (meeting home team
       first, then meeting away team).
    2. Otherwise token matching on DISTINCTIVE tokens only: a token in both fixture
       names (e.g. "istanbul") is ignored rather than disqualifying."""
    fh, fa = full_name(home), full_name(away)
    for name, sign in ((mh, 1), (ma, -1)):
        n = full_name(name)
        if n and n == fh and n != fa:
            return sign
        if n and n == fa and n != fh:
            return -sign
    th, ta = tokens(home, stop), tokens(away, stop)
    uh, ua = th - ta, ta - th
    for name, sign in ((mh, 1), (ma, -1)):
        t = tokens(name, stop)
        if t & uh and not t & ua:
            return sign
        if t & ua and not t & uh:
            return -sign
    return 0


def lam_mult(Ah, Dh, Aa, Da, mu, hfa, floor):
    return max(floor, Ah * Da / mu * hfa[0]), max(floor, Aa * Dh / mu * hfa[1])


def _direct_league_mu(events, P, group_by: str):
    """§23.12 (2026-10-17.1, E3) DIRECT league baselines ``{key: mu_L}``.

    D4 stores ``stats.league`` (``goals_ft_avg``, ``matches``) on every fixture
    read from ``stats_season_overunder.league.totals``. When that block is built
    on at least ``families.league_direct_min_matches`` matches, ``goals_ft_avg/2``
    IS the league goals-per-team mean and replaces the slate estimate. The first
    event to claim a key wins (every fixture in a league carries the same block)."""
    F = P["families"]
    out = {}
    for ev in events:
        blk = _g(ev, "stats", "league")
        if not isinstance(blk, dict):
            continue
        matches, goals = num(blk.get("matches")), num(blk.get("goals_ft_avg"))
        if matches is None or goals is None or matches < F["league_direct_min_matches"]:
            continue
        key = ev.get("league") if group_by == "name" else ev.get("leagueId")
        if key is None or key in out:
            continue
        out[key] = goals / 2
    return out


def league_mu(events, P, group_by: str, wiring=True):
    F = P["families"]
    groups: dict = {}
    allx = []
    for ev in events:
        st = _g(ev, "stats", "standings")
        if not isinstance(st, dict):
            continue
        key = ev.get("league") if group_by == "name" else ev.get("leagueId")
        for s in ("home", "away"):
            r = st.get(s) or {}
            pl, gf, ga = num(r.get("played")), num(r.get("gf")), num(r.get("ga"))
            if pl is None or gf is None or ga is None or pl < F["league_mu_min_played"]:
                continue
            x = (gf + ga) / (2 * pl)
            allx.append(x)
            if key is not None:
                groups.setdefault(key, []).append(x)
    direct = _direct_league_mu(events, P, group_by) if wiring else {}
    if allx:
        gmu = sum(allx) / len(allx)
    elif direct:
        gmu = sum(direct.values()) / len(direct)
    else:
        gmu = 1.0
    mus = {}
    for k, xs in groups.items():
        mus[k] = shrink(sum(xs) / len(xs), len(xs), gmu, F["league_mu_shrink_k"])
    # §23.12 (E3): a league with a direct block uses it and never the estimator.
    mus.update(direct)
    return gmu, mus


#: §23.10 D4 entity rule: affixes dropped before the token comparison (contract _entity_mismatch_doc).
ENTITY_AFFIXES = frozenset({"fc", "fk", "sk", "ca", "jk", "cd", "ac", "sc", "afc", "club", "de", "the"})
_LEVEL_WORDS = frozenset({"reserve", "reserves", "res", "r", "youth", "women", "woman", "ladies"})
_YOUTH_RE = re.compile(r"^u-?\d{2}$")


def _ascii_lower(name) -> str:
    return unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii").lower()


def entity_level(name) -> frozenset:
    """Team-level markers of a display name: reserve (reserve / reserves / res / res. / r.),
    youth (youth, U-nn / Unn) and women. "r." counts only as the LAST word (suffix, as in
    "S. L. de Almagro R."); a leading "R." is a name initial (e.g. "R. Charleroi" = Royal)."""
    out = set()
    words = _ascii_lower(name).split()
    for i, raw in enumerate(words):
        t = raw.strip(".,;:()[]")
        if t in ("reserve", "reserves", "res") or (raw.rstrip(",;:)") == "r." and i == len(words) - 1 and i > 0):
            out.add("reserve")
        elif t == "youth" or _YOUTH_RE.match(t):
            out.add("youth")
        elif t in ("women", "woman", "ladies"):
            out.add("women")
    return frozenset(out)


def entity_norm_tokens(name) -> list:
    """Lower-case, accents and punctuation stripped (punctuation -> space), affixes and
    level markers dropped."""
    s = re.sub(r"[^a-z0-9]+", " ", _ascii_lower(name))
    return [t for t in s.split() if t not in ENTITY_AFFIXES and t not in _LEVEL_WORDS and not _YOUTH_RE.match(t)]


def entity_pair_real(listed, profile) -> bool:
    """True = a REAL mismatch: (a) the level differs, or (b) no shared normalised token of
    length >= 3 and neither normalised name contains the other."""
    if entity_level(listed) != entity_level(profile):
        return True
    a, b = entity_norm_tokens(listed), entity_norm_tokens(profile)
    if {t for t in a if len(t) >= 3} & {t for t in b if len(t) >= 3}:
        return False
    sa, sb = " ".join(a), " ".join(b)
    return not (sa and sb and (sa in sb or sb in sa))


def entity_mismatch_real(ev, rule) -> bool:
    """§23.10 D4: a truthy stats.entityMismatch blocks the fixture. With rule
    "level_or_no_overlap" it blocks only when a flagged side (stats.entityMismatchSides,
    else both) is a real mismatch of the listed name vs stats.teamProfiles.<side>.name;
    a side without a listed or profile name is no evidence of a real mismatch (not blocked)."""
    if not _g(ev, "stats", "entityMismatch"):
        return False
    if rule != "level_or_no_overlap":
        return True
    sides = _g(ev, "stats", "entityMismatchSides")
    sides = [s for s in sides if s in ("home", "away")] if isinstance(sides, list) and sides else ["home", "away"]
    for s in sides:
        prof_name = _g(ev, "stats", "teamProfiles", s, "name")
        if prof_name and ev.get(s) and entity_pair_real(ev.get(s), prof_name):
            return True
    return False


def recent_row_date(row):
    """§23.10 D4: a recent row's calendar date. The scraper writes ``DD/MM/YY``
    (Sportradar ``time.date``); ISO ``YYYY-MM-DD`` and ``DD/MM/YYYY`` are read too.
    None when absent or unparseable (the row is then undated and kept)."""
    from datetime import datetime as _dt
    if not isinstance(row, dict):
        return None
    s = str(row.get("date") or "").strip()
    if not s:
        return None
    for fmt in ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return _dt.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def hygiene_event(ev, now_date, max_age_days):
    """§23.10 D4: ``(ev', stale, undated)``. Rows of ``stats.recentMatchDetails``
    whose calendar age ``(NOW date - row date).days`` exceeds ``max_age_days`` are
    removed BEFORE any last-n window is cut (age exactly ``max_age_days`` kept);
    undated rows are kept and counted. ``ev`` itself is never mutated.

    §23.12 (WS8): ``stats.recentMatchDetails_long`` (the Recent10 corner rows) is
    cleaned by the same age rule but is not counted in ``stale`` / ``undated``."""
    st = ev.get("stats") if isinstance(ev.get("stats"), dict) else None
    rm = (st or {}).get("recentMatchDetails")
    rml = (st or {}).get("recentMatchDetails_long")
    if not isinstance(rm, dict) and not isinstance(rml, dict):
        return ev, 0, 0

    def clean_block(block):
        stale = undated = 0
        clean = {}
        for side, rows in block.items():
            if not isinstance(rows, list):
                clean[side] = rows
                continue
            keep = []
            for row in rows:
                d = recent_row_date(row)
                if d is None:
                    undated += 1
                    keep.append(row)
                elif (now_date - d).days > max_age_days:
                    stale += 1
                else:
                    keep.append(row)
            clean[side] = keep
        return clean, stale, undated

    new_st = dict(st)
    stale = undated = 0
    if isinstance(rm, dict):
        new_st["recentMatchDetails"], stale, undated = clean_block(rm)
    if isinstance(rml, dict):
        new_st["recentMatchDetails_long"] = clean_block(rml)[0]
    return dict(ev, stats=new_st), stale, undated


def recent_rows(ev, side, n):
    rows = _g(ev, "stats", "recentMatchDetails", side)
    return list(rows[:n]) if isinstance(rows, list) else []


def wavg(rows, key, role, vw):
    num_, den = 0.0, 0.0
    for r in rows:
        v = num(r.get(key))
        if v is None:
            continue
        w = vw if r.get("venue") == role else 1.0
        num_ += v * w
        den += w
    return num_ / den if den else None


def xg_real(rec) -> bool:
    if not isinstance(rec, dict):
        return False
    src = rec.get("src")
    if src is None or str(src) == "" or "proxy" in str(src):
        return False
    return num(rec.get("xgf")) is not None and num(rec.get("xga")) is not None


def xg_pair(rec):
    """§23.12 (2026-10-17.1, E11) ``(attack, defence)`` for a real-xG side, or None.

    Non-penalty xG wins only when BOTH halves exist: attack ``npxgf`` (scraper
    spelling; ``npxg`` accepted) and defence ``npxga``. Otherwise xGF/xGA. A
    ``proxy`` ``src`` (any case) is never accepted."""
    if not isinstance(rec, dict):
        return None
    src = rec.get("src")
    if src is None or str(src) == "" or "proxy" in str(src).lower():
        return None
    a = num(rec.get("npxgf"))
    if a is None:
        a = num(rec.get("npxg"))
    d = num(rec.get("npxga"))
    if a is not None and d is not None:
        return a, d
    a, d = num(rec.get("xgf")), num(rec.get("xga"))
    if a is not None and d is not None:
        return a, d
    return None


def availability(ev, side):
    """§23.12 (D6) one side's availability: event-level ``availability.<side>``
    overlaid by the gismo ``stats.availability.<side>`` (primary), key by key."""
    out = {}
    for blk in (_g(ev, "availability", side), _g(ev, "stats", "availability", side)):
        if isinstance(blk, dict):
            for k, v in blk.items():
                if v is not None:
                    out[k] = v
    return out


def _famf(F, key, default):
    """A numeric ``families.*`` threshold, or ``default`` when absent/mistyped."""
    v = F.get(key, default)
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _venue_ppg(row, venue, vmin):
    """§23.12 (E1) the side's OWN-venue points per game, or None (D1 venue block
    absent, no points, or fewer than ``vmin`` = families.venue_min_played games)."""
    blk = _g(row, "venue", venue)
    if not isinstance(blk, dict):
        return None
    played, points = num(blk.get("played")), num(blk.get("points"))
    if played is None or points is None or played <= 0 or played < vmin:
        return None
    return points / played


def season_fh_share(ev, P):
    """§23.12 (2026-10-17.1, E2) the season first-half share, or None.

    ``stats.seasonHalves.<side>.{goals_p1,goals_p2,matches}`` pooled over both
    sides when EACH side clears ``sop.season_rates_min_matches``; None keeps the
    5-row estimate (spec E2 — the league half averages are not used)."""
    need = (P.get("sop") or {}).get("season_rates_min_matches", 5)
    sh = _g(ev, "stats", "seasonHalves")
    if not isinstance(sh, dict):
        return None
    p1 = p2 = 0.0
    for side in ("home", "away"):
        row = sh.get(side) if isinstance(sh.get(side), dict) else {}
        g1, g2, n = num(row.get("goals_p1")), num(row.get("goals_p2")), num(row.get("matches"))
        if g1 is None or g2 is None or n is None or n < need:
            return None
        p1 += g1
        p2 += g2
    return p1 / (p1 + p2) if p1 + p2 > 0 else None


def build_families(ev, mu, P, now_ts, h2h_fix=False, season_min=None, wiring=True):
    """Uncalibrated families (§3.3–§3.7). Returns (fams, aux). ``season_min``
    overrides ``P.minimums.season_games_min`` (reference profile pins 5).
    ``wiring`` (§23.12) switches on the PR C data hooks (league over/under prior,
    SeasonVenue, npxG, venue PPG, ShotsProxy, season half-split); the reference
    profile passes False so it cannot move whatever keys the sidecar carries."""
    F = P["families"]
    floor = F["lambda_floor"]
    fams = {}
    aux = {}
    st = _g(ev, "stats", "standings") or {}
    sh_, sa_ = st.get("home") or {}, st.get("away") or {}
    nh, na = num(sh_.get("played")), num(sa_.get("played"))
    gfh, gah, gfa, gaa = num(sh_.get("gf")), num(sh_.get("ga")), num(sa_.get("gf")), num(sa_.get("ga"))
    smin = season_min if season_min is not None else P["minimums"]["season_games_min"]

    # Season
    if None not in (nh, na, gfh, gah, gfa, gaa) and nh >= smin and na >= smin:
        k = F["season_shrink_k"]
        Ah = shrink(gfh / nh, nh, mu, k)
        Dh = shrink(gah / nh, nh, mu, k)
        Aa = shrink(gfa / na, na, mu, k)
        Da = shrink(gaa / na, na, mu, k)
        lh, la = lam_mult(Ah, Dh, Aa, Da, mu, F["season_hfa"], floor)
        cap = F["season_weight_cap_games"]
        fams["Season"] = {"lh": lh, "la": la, "w": min(nh, na, cap) / cap, "n": min(nh, na)}
    # Season O/U rates
    rates = {}
    ou = _g(ev, "stats", "overunder") or {}
    for L, key in ((1.5, "over15_pct"), (2.5, "over25_pct"), (3.5, "over35_pct")):
        a, b = num(_g(ou, "home", key)), num(_g(ou, "away", key))
        if a is not None and b is not None:
            rates[L] = (a + b) / 2
    # §23.12 (E3): the league over/under rates are the prior of the Season rates
    # (shrunk on the Season sample with season_shrink_k) when stats.league clears
    # league_direct_min_matches.
    lblk = _g(ev, "stats", "league")
    lover = lblk.get("over") if isinstance(lblk, dict) else None
    if (wiring and rates and isinstance(lover, dict) and nh is not None and na is not None
            and num(lblk.get("matches")) is not None
            and num(lblk.get("matches")) >= F["league_direct_min_matches"]):
        n_s = min(nh, na)
        for L in list(rates):
            prior = num(lover.get(f"{L:g}"))
            if prior is not None:
                rates[L] = shrink(rates[L], n_s, prior, F["season_shrink_k"])
    aux["rates"] = rates

    # SeasonVenue (§23.12 E1): own-venue GF/GA shrunk to mu*hfa; venue rates already
    # contain home advantage, so normalise by the venue-adjusted means mu*hfa
    # (lh = Ah*Da/(mu*hfa_h), la = Aa*Dh/(mu*hfa_a)) instead of applying hfa again.
    bh = _g(sh_, "venue", "home") or {}
    ba = _g(sa_, "venue", "away") or {}
    nph, npa = num(bh.get("played")), num(ba.get("played"))
    if (wiring and nph is not None and npa is not None
            and nph >= F["venue_min_played"] and npa >= F["venue_min_played"]
            and None not in (num(bh.get("gf")), num(bh.get("ga")), num(ba.get("gf")), num(ba.get("ga")))):
        k, hfa = F["season_shrink_k"], F["season_hfa"]
        # Shrink each venue rate to its venue-adjusted mean: home-team goals
        # (Ah, Da) to mu*hfa_h, away-team goals (Aa, Dh) to mu*hfa_a. Shrinking
        # to mu reversed home advantage on small samples (audit 2026-10-18).
        Ah = shrink(num(bh["gf"]) / nph, nph, mu * hfa[0], k)
        Dh = shrink(num(bh["ga"]) / nph, nph, mu * hfa[1], k)
        Aa = shrink(num(ba["gf"]) / npa, npa, mu * hfa[1], k)
        Da = shrink(num(ba["ga"]) / npa, npa, mu * hfa[0], k)
        lh, la = max(floor, Ah * Da / (mu * hfa[0])), max(floor, Aa * Dh / (mu * hfa[1]))
        vcap = F["season_weight_cap_games"] / 2
        fams["SeasonVenue"] = {"lh": lh, "la": la,
                               "w": F["venue_weight"] * min(nph, npa, vcap) / vcap, "n": min(nph, npa)}

    # Recent5
    rn = F["recent_n"]
    Rh, Ra = recent_rows(ev, "home", rn), recent_rows(ev, "away", rn)
    if len(Rh) >= P["minimums"]["recent_records_min"] and len(Ra) >= P["minimums"]["recent_records_min"]:
        k = F["recent_shrink_k"]
        vw = F["recent_venue_weight"]
        nrh, nra = len(Rh), len(Ra)
        a1, d1 = wavg(Rh, "gf", "home", vw), wavg(Rh, "ga", "home", vw)
        a2, d2 = wavg(Ra, "gf", "away", vw), wavg(Ra, "ga", "away", vw)
        if None not in (a1, d1, a2, d2):
            Ah = shrink(a1, nrh, mu, k)
            Dh = shrink(d1, nrh, mu, k)
            Aa = shrink(a2, nra, mu, k)
            Da = shrink(d2, nra, mu, k)
            lh, la = lam_mult(Ah, Dh, Aa, Da, mu, F["recent_hfa"], floor)
            fams["Recent5"] = {"lh": lh, "la": la, "w": F["recent_weight"], "n": min(nrh, nra)}

    # xG(real) — §23.12 (E11): npxG/npxGA preferred over xGF/xGA when both present.
    xg = ev.get("xg") if isinstance(ev.get("xg"), dict) else None
    xh, xa = (xg or {}).get("home"), (xg or {}).get("away")
    if wiring:
        hp, ap_ = xg_pair(xh), xg_pair(xa)
    else:   # legacy read (reference profile): xgf/xga of two real sides
        hp = (num(xh["xgf"]), num(xh["xga"])) if xg_real(xh) else None
        ap_ = (num(xa["xgf"]), num(xa["xga"])) if xg_real(xa) else None
    if hp is not None and ap_ is not None:
        lh, la = lam_mult(hp[0], hp[1], ap_[0], ap_[1], mu, F["xg_hfa"], floor)
        fams["xG(real)"] = {"lh": lh, "la": la, "w": F["xg_weight"], "n": F["xg_nominal_n"]}
    aux["xg_any"] = bool(xg) and (bool(xh) or bool(xa))

    # H2H
    stop = set(P["labels"]["h2h_name_stopwords"])
    home, away = ev.get("home") or "", ev.get("away") or ""
    gh = ga = 0.0
    n = 0
    window = F["h2h_max_years"] * 365 * 86400
    for m in _g(ev, "stats", "h2h", "matches") or []:
        uts = num(m.get("uts"))
        if uts is None or now_ts - uts > window:
            continue
        hg, ag = num(m.get("home_goals")), num(m.get("away_goals"))
        if hg is None or ag is None:
            continue
        if h2h_fix:
            o = h2h_orient(m.get("home_team"), m.get("away_team"), home, away, stop)
            if o == 1:
                gh += hg
                ga += ag
                n += 1
            elif o == -1:
                gh += ag
                ga += hg
                n += 1
        elif same_team(m.get("home_team"), home, stop) and not same_team(m.get("home_team"), away, stop):
            gh += hg
            ga += ag
            n += 1
        elif same_team(m.get("away_team"), home, stop) and not same_team(m.get("away_team"), away, stop):
            gh += ag
            ga += hg
            n += 1
    aux["h2h_n"] = n
    if n >= F["h2h_min_meetings"]:
        k = F["h2h_shrink_k"]
        hh, ha = F["h2h_mu_hfa"]
        cap = F["h2h_weight_cap_meetings"]
        fams["H2H"] = {"lh": shrink(gh / n, n, mu * hh, k), "la": shrink(ga / n, n, mu * ha, k),
                       "w": F["h2h_weight_base"] * min(n, cap) / cap, "n": n}

    # Table
    if "Season" in fams:
        ph_ = num(sh_.get("points"))
        pa_ = num(sa_.get("points"))
        if ph_ is not None and pa_ is not None:
            # §23.12 (E1): own-venue PPG (home side's home, away side's away) is
            # used only when BOTH venue samples reach venue_min_played; it already
            # contains home advantage, so table_home_const is then not added.
            vph, vpa = (_venue_ppg(sh_, "home", F["venue_min_played"]),
                        _venue_ppg(sa_, "away", F["venue_min_played"])) if wiring else (None, None)
            venue_ppg = vph is not None and vpa is not None
            ppg_h, ppg_a = (vph, vpa) if venue_ppg else (ph_ / nh, pa_ / na)

            def fp(side):
                f = _g(ev, "stats", "form", side) or {}
                if not f.get("last5"):
                    return None
                w = num(f.get("w")) or 0.0
                d = num(f.get("d")) or 0.0
                return (3 * w + d) / 5

            fh_, fa_ = fp("home"), fp("away")
            sup = F["table_ppg_coef"] * (ppg_h - ppg_a)
            if fh_ is not None and fa_ is not None:
                sup = sup + F["table_form_coef"] * (fh_ - fa_)
            if not venue_ppg:
                sup = sup + F["table_home_const"]
            T = fams["Season"]["lh"] + fams["Season"]["la"]
            tf = F["table_lambda_floor"]
            fams["Table"] = {"lh": max(tf, (T + sup) / 2), "la": max(tf, (T - sup) / 2),
                             "w": F["table_weight"], "n": fams["Season"]["n"]}

    # ShotsProxy (§23.12 E6): lh = shrink(SoT_h*conv*(GCA_a/mu)*hfa_h, n_h, mu*hfa_h, k),
    # la mirrored; conv = stats.league.conversion (league goals / league SoT);
    # GCA = the opponent's goals_conceded_avg. Never xG; not applicable with xG(real).
    lconv = num(_g(ev, "stats", "league", "conversion"))
    if wiring and "xG(real)" not in fams and lconv is not None and lconv > 0 and mu and mu > 0:
        pv = _g(ev, "stats", "possessionValue") or {}
        rows = {}
        for side in ("home", "away"):
            row = pv.get(side) if isinstance(pv.get(side), dict) else {}
            sot, gca, n_s = (num(row.get("shots_on_target_avg")), num(row.get("goals_conceded_avg")),
                             num(row.get("matches")))
            if sot is None or gca is None or n_s is None or n_s < F["shots_proxy_min_matches"]:
                rows = None
                break
            rows[side] = (sot, gca, n_s)
        if rows:
            k, hfa = F["season_shrink_k"], F["season_hfa"]
            rh_ = rows["home"][0] * lconv * (rows["away"][1] / mu) * hfa[0]
            ra_ = rows["away"][0] * lconv * (rows["home"][1] / mu) * hfa[1]
            # shrink target mu*hfa (not mu) keeps a thin sample's home edge (audit 2026-10-18)
            fams["ShotsProxy"] = {"lh": max(floor, shrink(rh_, rows["home"][2], mu * hfa[0], k)),
                                  "la": max(floor, shrink(ra_, rows["away"][2], mu * hfa[1], k)),
                                  "w": F["shots_proxy_weight"], "n": min(rows["home"][2], rows["away"][2])}

    # §23.12 (WS8): the data-quality reason for each absent family, from the
    # event's statscoverage flags that are explicitly False (normative only).
    if wiring:
        cov = ev.get("statscoverage") if isinstance(ev.get("statscoverage"), dict) else {}
        starved = {"Season": ("leaguetable",), "SeasonVenue": ("leaguetable",),
                   "Table": ("leaguetable", "formtable"), "H2H": ("headtohead",),
                   "ShotsProxy": ("complexstat",)}
        phrase = {"leaguetable": "league has no league table", "formtable": "league has no form table",
                  "headtohead": "league has no head-to-head data",
                  "complexstat": "league has no detailed team statistics"}
        aux["na_reasons"] = {fam: "; ".join(phrase[f] for f in flags if cov.get(f) is False)
                             for fam, flags in starved.items()
                             if fam not in fams and any(cov.get(f) is False for f in flags)}

    # first-half share (§3.9) — §23.12 (E2): a season half-split wins when present.
    W = F["fh_share_prior_weight"]
    lo, hi = F["fh_share_clamp"]
    sfh = season_fh_share(ev, P) if wiring else None
    if sfh is not None:
        aux["fh"] = min(hi, max(lo, sfh))
        return fams, aux
    fh = ft = 0.0
    for side in ("home", "away"):
        for r in _g(ev, "stats", "recentMatchDetails", side) or []:
            a, b, c, d = num(r.get("htGf")), num(r.get("htGa")), num(r.get("gf")), num(r.get("ga"))
            if a is None or b is None or c is None or d is None:
                continue
            fh += a + b
            ft += c + d
    aux["fh"] = min(hi, max(lo, (F["fh_share_prior"] * W + fh) / (W + ft)))
    return fams, aux


def context_family(ev, season_cal, P):
    """§3.8 (normative only). Built from the CALIBRATED Season λ pair.

    §23.12 (2026-10-17.1): the same signals the engine's ``context_signals``
    emits, in the same order — trend (E5), missing starters (E7), rotation (E8),
    travel/altitude (E9), dominance/press/streak/new_manager (WS8/E11). A signal
    whose data is absent does not fire; form streak and possession already exist
    in older sidecars, so streak/dominance can fire on historical normative
    replays. Display/votes-only (w = 0) until the owner approves them."""
    F = P["families"]
    fav = []
    rh, ra = num(_g(ev, "stats", "congestion", "home", "rest_days")), num(_g(ev, "stats", "congestion", "away", "rest_days"))
    if rh is not None and ra is not None and abs(rh - ra) >= F["context_rest_gap_days"]:
        fav.append("home" if rh > ra else "away")
    avh, ava = availability(ev, "home"), availability(ev, "away")
    kh, ka = num(avh.get("keyPlayerPresent")), num(ava.get("keyPlayerPresent"))
    if kh is not None and ka is not None and ((kh == 0) != (ka == 0)):
        fav.append("home" if ka == 0 else "away")
    # E7: usual starters missing (D6 availability).
    mh, ma = num(avh.get("missing_usual_starters")), num(ava.get("missing_usual_starters"))
    if mh is not None and ma is not None and abs(mh - ma) >= _famf(F, "context_missing_gap", 2):
        fav.append("home" if mh < ma else "away")
    # E5: D2 position history (trend_last5 = position 5 rounds ago - now).
    th, ta = num(_g(ev, "stats", "positionHistory", "home", "trend_last5")), num(_g(ev, "stats", "positionHistory", "away", "trend_last5"))
    if th is not None and ta is not None and abs(th - ta) >= _famf(F, "context_trend_gap", 4):
        fav.append("home" if th > ta else "away")
    # WS8: form streak (kept, previously unused).
    fhs, fas = num(_g(ev, "stats", "form", "home", "streak")), num(_g(ev, "stats", "form", "away", "streak"))
    if fhs is not None and fas is not None and abs(fhs - fas) >= _famf(F, "context_streak_gap", 4):
        fav.append("home" if fhs > fas else "away")
    # E9: travel and altitude both favour the home side.
    travel = num(_g(ev, "stats", "conditions", "travel_km"))
    if travel is not None and travel >= _famf(F, "context_travel_km", 1500):
        fav.append("home")
    alt, alt_away = num(_g(ev, "stats", "conditions", "altitude_m")), num(_g(ev, "stats", "conditions", "away_home_altitude_m"))
    if (alt is not None and alt_away is not None
            and alt >= _famf(F, "context_altitude_m", 1500)
            and alt_away < _famf(F, "context_altitude_low_m", 500)):
        fav.append("home")
    # WS8: possession dominance (10-point share gap).
    dh, da = num(_g(ev, "stats", "possessionValue", "home", "possession_pct_avg")), num(_g(ev, "stats", "possessionValue", "away", "possession_pct_avg"))
    if dh is not None and da is not None and abs(dh - da) >= _famf(F, "context_possession_gap", 10.0):
        fav.append("home" if dh > da else "away")
    # E11: PPDA difference (D10), lower PPDA = more aggressive press.
    qh, qa = num(_g(ev, "xg", "home", "ppda")), num(_g(ev, "xg", "away", "ppda"))
    if qh is not None and qa is not None and abs(qh - qa) >= _famf(F, "context_press_gap", 2.0):
        fav.append("home" if qh < qa else "away")
    # E8: a rotation-risky side tilts toward its opponent.
    for side, opp in (("home", "away"), ("away", "home")):
        if _g(ev, "stats", "congestion", side, "rotation_risk"):
            fav.append(opp)
    # WS8: a manager appointed within 30 days is a mild negative for that side.
    for side, opp in (("home", "away"), ("away", "home")):
        days = num(_g(ev, "stats", "teamProfiles", side, "manager_days"))
        if days is None:                                 # stats.teamInfo mirror (fallback)
            days = num(_g(ev, "stats", "teamInfo", side, "manager_days"))
        if days is not None and days <= 30:
            fav.append(opp)
    if not fav or len(set(fav)) > 1:
        return None
    t = F["context_tilt"] * len(fav)
    lh, la = season_cal["lh"], season_cal["la"]
    if fav[0] == "home":
        lh, la = lh * (1 + t), la / (1 + t)
    else:
        lh, la = lh / (1 + t), la * (1 + t)
    return {"lh": lh, "la": la, "w": F["context_weight"], "n": len(fav), "signals": fav}


def conditions_under_vote(ev, P):
    """§23.12 (2026-10-17.1, E9) the bad-weather Under / BTTS-No vote.

    True when D8's conditions block reports wind at/above
    ``families.context_wind_kmh`` (40 km/h) or heavy rain / snow / storm. This
    is a totals-direction vote only — never a side vote — and only SUPPORTS the
    Under screen: it is recorded in the screen detail and never clears a SLUMP
    fail (§23.12)."""
    F = P["families"]
    wind = num(_g(ev, "stats", "conditions", "wind_kmh"))
    if wind is not None and wind >= _famf(F, "context_wind_kmh", 40):
        return True
    code = str(_g(ev, "stats", "conditions", "weather_code") or "").lower()
    return any(w in code for w in ("heavy rain", "snow", "storm"))


# ---------------------------------------------------------------------------
# Derivation
# ---------------------------------------------------------------------------

def _thin(ev, P, prof) -> bool:
    if re.search(P["senior"]["non_senior_league_pattern"], ev.get("league") or "", re.IGNORECASE):
        return True
    if prof["team_name_senior_check"]:
        pat = P["senior"]["non_senior_team_pattern"]
        # §16.1: the team-name pattern is case-insensitive from 2026-10-11.1.
        fl = 0 if prof.get("reserve_pattern") == "2026-10-09" else re.IGNORECASE
        if re.search(pat, ev.get("home") or "", fl) or re.search(pat, ev.get("away") or "", fl):
            return True
    return False


def km(c):
    """K_m (§8.2); vote units are families (reference) or evidence groups (§16.3).
    §17.1: ranking reads the vote probability (edge_vote = p_vote − fair, p_vote); without
    the §17 shrink both equal edge / p, so the reference order is unchanged."""
    g = c["vg"]
    if c.get("km19"):
        # §19.2: (|grn|, gp, −odds, |grn|/|app|, edge_vote, p_vote)
        return (g, c["gp"], -c["odds"], g / c["va"], c["edge_vote"], c["p_vote"])
    return (g, g / c["va"], c["edge_vote"], c["p_vote"])


def best_km(cands):
    best = None
    for c in cands:  # canonical order: replace only on strictly greater K_m
        if best is None or km(c) > km(best):
            best = c
    return best


def display_only_families(P, prof, state) -> tuple:
    """§16.2 / §16.8: families that are computed and reported but never vote, never
    count as applicable and never enter the combined p. Returns (set, h2h_drop_info)."""
    out = set()
    if not prof["context_votes"]:
        out |= set((P.get("evidence_groups") or {}).get("display_only_families") or ["Context"])
    drop = None
    if prof.get("method_state") and isinstance(state, dict):
        h = state.get("h2h") if isinstance(state.get("h2h"), dict) else {}
        bs, n = num(h.get("brier_skill")), num(h.get("n"))
        if bs is not None and n is not None and n >= P["h2h"]["skill_min_n"] and bs <= P["h2h"]["drop_if_brier_skill_le"]:
            out.add("H2H")
            drop = {"brier_skill": bs, "n": n}
    return out, drop


def benter_params(P, prof, state) -> dict:
    """§16.6 (α, β): fitted values from method_state when n ≥ outcomes_min_n, else the defaults."""
    B = P["benter"]
    if prof.get("method_state") and isinstance(state, dict) and isinstance(state.get("benter"), dict):
        b = state["benter"]
        a, be, n = num(b.get("alpha")), num(b.get("beta")), num(b.get("n"))
        if a is not None and be is not None and n is not None and n >= B["outcomes_min_n"]:
            return {"alpha": a, "beta": be, "source": "outcomes", "n": n}
    return {"alpha": B["alpha_default"], "beta": B["beta_default"], "source": "default", "n": None}


def ev_gate_on_vote(prof, bent) -> bool:
    """§23.10 D3 (2026-10-15.2): True when the EV gate reads p_vote instead of c.
    "auto": p_vote until the Benter calibration is fitted from method_state
    (benter_params source "outcomes", i.e. n >= outcomes_min_n) AND the owner has
    approved the flip (§23.14a: the stamped ev_gate_flip evidence, or the manual
    override ev_gate_flip_mode on / ev_gate_flip_approved; mode off = never); "p_vote": always;
    anything else ("c"): never."""
    src = (prof or {}).get("ev_gate_source", "c")
    if src == "p_vote":
        return True
    if src == "auto":
        fitted = isinstance(bent, dict) and bent.get("source") == "outcomes"
        # §23.14a: evidence (derive() stamps prof["ev_gate_flip_evidence"] from the state block)
        # or the manual override (ev_gate_flip_mode on / legacy ev_gate_flip_approved); off = p_vote.
        return not _EFV.flip_wanted(prof, fitted, bool((prof or {}).get("ev_gate_flip_evidence")))
    return False


def benter_c(p, f, alpha, beta):
    """§16.6 c = p^α f^β / (p^α f^β + (1−p)^α (1−f)^β)."""
    if p <= 0 or f <= 0:
        return 0.0
    if p >= 1 or f >= 1:
        return 1.0
    a = p ** alpha * f ** beta
    b = (1 - p) ** alpha * (1 - f) ** beta
    return a / (a + b)


def _clip(x, lo, hi):
    return min(hi, max(lo, x))


def logit(x):
    return math.log(x / (1 - x))


def sigmoid(y):
    if y >= 0:
        return 1 / (1 + math.exp(-y))
    e = math.exp(y)
    return e / (1 + e)


def fit_ols(xs, ys):
    """Ordinary least squares y = a + b·x. Returns (a, b); b = 1, a = 0 when var(x) = 0."""
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sxy = 0.0
    for x, y in zip(xs, ys):
        sxx += (x - mx) * (x - mx)
        sxy += (x - mx) * (y - my)
    if sxx == 0:
        return 0.0, 1.0
    b = sxy / sxx
    return my - b * mx, b


def recal_class(c) -> str:
    """§16.4 class: C corners, H half-time / 2nd-half markets, else the §3.10 class (R / G)."""
    if c["cls"] == "C":
        return "C"
    if c["market_id"] in HALF_ROW_IDS:
        return "H"
    return c["cls"]


def fit_recalibration(cands, P, prof, state) -> dict:
    """§16.4: (a_k, b_k, source, n) per class. Outcome fit from method_state when its
    n ≥ outcomes_min_n; otherwise the interim slate OLS of logit(fair) on logit(p_raw)
    over the class's non-restricted candidates (n ≥ slate_min_n), else identity.
    b is clamped to b_clamp; for a slate fit the intercept is the least-squares
    intercept given the clamped slope (a = ȳ − b·x̄)."""
    R = P["recalibration"]
    lo, hi = R["p_clip"]
    blo, bhi = R["b_clamp"]
    st = (state or {}).get("recalibration") if prof.get("method_state") and isinstance(state, dict) else None
    out = {}
    for k in R["classes"]:
        xs, ys = [], []
        for c in cands:
            if c["rcls"] != k or c["restricted"]:
                continue
            xs.append(logit(_clip(c["p_raw"], lo, hi)))
            ys.append(logit(_clip(c["fair"], lo, hi)))
        n = len(xs)
        sk = st.get(k) if isinstance(st, dict) and isinstance(st.get(k), dict) else None
        if sk is not None and num(sk.get("a")) is not None and num(sk.get("b")) is not None \
                and num(sk.get("n")) is not None and num(sk.get("n")) >= R["outcomes_min_n"]:
            out[k] = {"a": 0.0, "b": _clip(num(sk["b"]), blo, bhi), "source": "outcomes", "n": num(sk["n"])}
            continue
        if prof.get("identity_votes"):
            # §19.1: interim source is identity (b = interim_b = 1, a = 0) until an outcomes fit exists.
            out[k] = {"a": 0.0, "b": float(R.get("interim_b", 1.0)), "source": "identity", "n": n}
            continue
        if n >= R["slate_min_n"]:
            # Symmetric (complement-paired) least squares: line through the origin,
            # so complementary outcomes keep summing to 1 after recalibration.
            sxx = sum(x * x for x in xs)
            b = sum(x * y for x, y in zip(xs, ys)) / sxx if sxx > 0 else 1.0
            out[k] = {"a": 0.0, "b": _clip(b, blo, bhi), "source": "slate", "n": n, "b_unclamped": b}
        else:
            out[k] = {"a": 0.0, "b": 1.0, "source": "identity", "n": n}
    return out


def recal_fn(fit, P):
    lo, hi = P["recalibration"]["p_clip"]
    a, b = fit["a"], fit["b"]
    return lambda x: sigmoid(a + b * logit(_clip(x, lo, hi)))


def shrink_class(c, prof) -> str:
    """§17.2 value-path class: every Asian Handicap rung is class A (when the profile has
    `ah_class`); otherwise the §16.4 class (its p_vote recalibration class is unchanged)."""
    if prof.get("ah_class") and c["cat"] == "Asian Handicap":
        return "A"
    return c["rcls"]


def shrink_weights(P, prof, state):
    """§17.2 w_k per class, or None when the profile has no shrink (reference).

    Interim: w_cap_ah for class A, w_cap_default otherwise. Learned (method_state.shrink[k]
    = {w, se, n} with n ≥ outcomes_min_n): w_fit = clamp(w, 0, 1); cap lifted (w_k = w_fit)
    when w − 1.96·se > 0, else w_k = min(w_fit, w_cap_k). Stamp {k: {w_used, source, n}}."""
    if not prof.get("shrink_to_market"):
        return None
    S = P["shrink"]
    st = {}
    if prof.get("method_state") and isinstance(state, dict) and isinstance(state.get("shrink"), dict):
        st = state["shrink"]
    out = {}
    for k in S["classes"]:
        cap = S["w_cap_ah"] if k == "A" else S["w_cap_default"]
        sk = st.get(k) if isinstance(st.get(k), dict) else {}
        w, se, n = num(sk.get("w")), num(sk.get("se")), num(sk.get("n"))
        if w is not None and n is not None and n >= S["outcomes_min_n"]:
            w_fit = _clip(w, 0.0, 1.0)
            lifted = se is not None and w - 1.96 * se > 0
            out[k] = {"w_used": w_fit if lifted else min(w_fit, cap), "source": "outcomes", "n": n}
        else:
            out[k] = {"w_used": cap, "source": "interim", "n": n}
    return out


def shrink_value(p_raw, fair, w, P):
    """§17.1 logit(p_val) = logit(fair) + w·(logit(p_raw) − logit(fair)), both logits clipped
    to recalibration.p_clip."""
    lo, hi = P["recalibration"]["p_clip"]
    lf = logit(_clip(fair, lo, hi))
    return sigmoid(lf + w * (logit(_clip(p_raw, lo, hi)) - lf))


def single_window(r, row, P, lo_gr, gro, prof=None):
    """WP1 single-pool split for the main candidate loop (mirrors the engine's ``_single``).

    Returns the ``(lo, hi, inclusive)`` odds window scoring the row into ``r["cands"]``,
    or ``None`` when the row is slip-pool-only (Total / 1st Half Over 0.5 outside the
    goal-rich low floor: scored with the low odds floor below, never for single picks).
    The reference profile reads its window from reference_profile (§13.1)."""
    if row["id"] in ("ou_o05", "fh_o05") and not (r.get("goal_rich") and row["id"] in gro):
        return None
    if r.get("goal_rich") and row["id"] in gro:
        if (prof or {}).get("name") == "reference":
            return (lo_gr, P["reference_profile"]["odds_max"], True)
        return (lo_gr, P["gates"]["odds_max"], True)
    if (prof or {}).get("name") == "reference":
        rp = P["reference_profile"]
        return (rp["odds_min"], rp["odds_max"], True)
    return (P["gates"]["odds_min"], P["gates"]["odds_max"], True)


def ah_ladder_blocked(ev) -> bool:
    """WP1 selection mirror of spec §5.4 checks (1) label identity and (3) monotonicity
    (the DNB anchor is informational): True blocks every AH rung of the fixture.
    Independent re-derivation (method must not import checks); ladder keys are HOME
    handicap units, the Away side's own handicap is ``-key``."""
    ladder = ladder_of(ev)
    mk = market_index(ev)
    prev = None
    for k in ladder_keys(ladder):
        ks, rung = ladder_lookup(ladder, k)
        h, a = odds_num(rung.get("home")), odds_num(rung.get("away"))
        m = mk.get(("Handicap", f"hcp={ks}")) or {}

        def lbl(side, v):
            if v == 0:
                return f"{side} (0)"
            return f"{side} ({v:+.1f})" if (2 * v) % 1 == 0 else f"{side} ({v:+g})"

        if m and (m.get(lbl("Home", k)) != h or m.get(lbl("Away", -k)) != a):
            return True
        if h is not None and a is not None:
            if prev is not None and (h > prev[0] or a < prev[1]):
                return True
            prev = (h, a)
    return False


def engine_universe(universe) -> dict:
    """[2026-10-21] Normalise the engine's per-fixture CANDIDATE UNIVERSE.

    ``universe`` is ``{eventId: [market_id, ...]}`` taken from the method/slate file's
    ``records[*].candidates`` — the markets the engine actually generated for that
    fixture (§23.1 universe restricted to what the feed offers). It is a statement
    about the MARKET POLICY and the feed's availability, never about the pick: the
    engine's candidate list carries every scored row, including the ones it rejects
    (negative edge, no flags, failed gates), so the verifier still decides
    eligibility and rank itself and still fails when a number is wrong.

    A fixture whose list is empty is NOT a "nothing may be selected" statement (the
    engine produced no candidates at all: betting closed, insufficient data), so it
    is dropped here and the fixture keeps the verifier's own universe.
    """
    out: dict = {}
    if not isinstance(universe, dict):
        return out
    for eid, mids in universe.items():
        ids = {str(m) for m in (mids or []) if m}
        if eid and ids:
            out[str(eid)] = ids
    return out


def _restrict_cands(analysed, uni: dict) -> dict:
    """[2026-10-21] §11.3 pick-level parity: keep only candidates the engine also
    generated for that fixture, and remember which engine markets the verifier has
    no row for (they are reported as ``METHOD_UNMODELLED`` by checks.py, a
    knowledge gap, never as a disagreement).

    Runs AFTER every candidate is scored and finished and after the §6.5
    recalibration fit, so the arithmetic (fair, p, edge, votes, tiers) is untouched:
    only the pool the selection step may draw from changes.
    """
    stats = {"fixtures": 0, "dropped_candidates": 0, "dropped_fixtures": 0, "unmodelled": {}}
    if not uni:
        return stats
    for r in analysed:
        ids = uni.get(r["eventId"])
        if ids is None:
            continue
        stats["fixtures"] += 1
        ours = {c.get("market_id") for c in r.get("cands") or []}
        unmodelled = sorted(ids - ours)
        r["unmodelled_mids"] = unmodelled
        if unmodelled:
            stats["unmodelled"][r["eventId"]] = unmodelled
        keep = [c for c in r.get("cands") or [] if c.get("market_id") in ids]
        if len(keep) != len(r.get("cands") or []):
            stats["dropped_candidates"] += len(r.get("cands") or []) - len(keep)
            r["cands"] = keep
    return stats


def derive(sidecar: dict, P: dict, profile: str, now_iso: str, state_path=None,
           analyst_verdicts=None, universe=None) -> dict:
    """analyst_verdicts: {"<eventId>|<type_key>": {action, reason}} read as input
    data from the engine's method file (§9/§23.7; seven path only).

    universe: [2026-10-21] the engine's candidate universe ``{eventId: [market_id]}``
    (see `engine_universe`). When given, selection is restricted to the markets the
    engine also generated for that fixture, so the two sides cannot diverge on
    market policy any more; every number is still re-derived here.
    """
    prof = resolve_profile(P, profile)
    seven = bool(prof.get("seven"))
    # [2026-10-21] §11.3 pick-level parity: the engine's per-fixture candidate
    # universe (empty when the caller passed none, i.e. `derive` from the CLI).
    uni = engine_universe(universe)
    uni_stats: dict = {"applied": bool(uni), "fixtures": 0, "dropped_candidates": 0, "unmodelled": {}}
    state, state_sha = load_method_state(P, state_path)  # sha always stamped; state read only when the profile uses it
    # §23.14 WS10: the verifier's auto-flip reads the same backtest block.
    from .selection_score import configure as _sel_configure  # noqa: PLC0415 - leaf module
    _sel_configure(state if prof.get("method_state") else None)
    # §23.14a: read (never re-fit) the stamped auto-flip block; recompute its approval.
    flip_check = _EFV.check_block(P, state) if prof.get("method_state") else None
    prof = dict(prof, ev_gate_flip_evidence=bool(flip_check and flip_check.get("ok")))
    # D3 (2026-10-19.4): re-check the slip_promotion stamp the nightly writer left.
    slip_check = _SPV.check_block(P, state) if prof.get("method_state") else None
    from .market_promotion import configure as _mp_configure  # noqa: PLC0415 - leaf module
    _mp_configure(state if prof.get("method_state") else None)
    disp, h2h_drop = display_only_families(P, prof, state)
    now = parse_iso(now_iso)
    now_ts = now.timestamp()
    M = P["grid"]["max_goals"]
    G_ = P["gates"]
    F = P["families"]
    events = sidecar.get("events") or []

    wire = prof.get("name") != "reference"      # §23.12: PR C data hooks are normative-only
    gmu, mus = league_mu(events, P, prof["league_mu_group"], wire)
    cut = now_ts + P["kickoff"]["analysis_min_minutes"] * 60

    fx = []  # one entry per event, sidecar order
    hyg_counts = {"recent_stale": 0, "recent_undated": 0}
    for idx, ev in enumerate(events):
        rec = {"idx": idx, "ev": ev, "eventId": ev.get("eventId"), "status": None}
        ko = ev.get("kickoff_utc")
        try:
            ko_ts = parse_iso(ko).timestamp() if ko else None
        except ValueError:
            ko_ts = None
        if ko_ts is None or ko_ts <= cut:
            rec["status"] = "BETTING_CLOSED"
            fx.append(rec)
            continue
        if prof.get("block_entity_mismatch") and entity_mismatch_real(ev, prof.get("entity_mismatch_rule")):
            # §23.10 D4: possible wrong-team match -> NO BET before scoring.
            rec["status"] = ENTITY_MISMATCH
            fx.append(rec)
            continue
        if prof.get("recent_max_age_days") is not None:
            # §23.10 D4: stale recent rows leave every live reader (Recent5, SOP,
            # team gates, first-half share) — the filtered copy replaces ev.
            ev, n_stale, n_undated = hygiene_event(ev, now.date(), prof["recent_max_age_days"])
            rec["ev"] = ev
            hyg_counts["recent_stale"] += n_stale
            hyg_counts["recent_undated"] += n_undated
        gkey = ev.get("league") if prof["league_mu_group"] == "name" else ev.get("leagueId")
        mu = mus.get(gkey, gmu) if gkey is not None else gmu
        rec["mu"] = mu
        rec["mu_sampled"] = gkey in mus
        fams, aux = build_families(ev, mu, P, now_ts, prof["h2h_fix"],
                                     season_min=prof["season_games_min"], wiring=wire)
        rec["wiring"] = wire
        rec["fams_raw"] = fams
        rec["aux"] = aux
        # §23.10 D1: live (season_required false) only Recent5 is required; a
        # missing/thin table just leaves the SeasonTable group non-applicable.
        if "Recent5" not in fams or (prof.get("season_required", True) and "Season" not in fams):
            rec["status"] = "INSUFFICIENT_DATA"
        else:
            rec["status"] = "ANALYSED"
        fx.append(rec)
    analysed = [r for r in fx if r["status"] == "ANALYSED"]
    for r in analysed:
        r["mk"] = market_index(r["ev"])
        r["ladder"] = ladder_of(r["ev"])

    excl = disp | {"Context"}
    cal = calibrate(analysed, P, M, coherent=prof["halves_coherent"], exclude=excl)
    kappa, kinfo = 1.0, None
    if prof.get("strength_gap"):
        # §19.4: (1) fit with κ = 1, (2) choose κ on the 1X2 strength gap, (3) refit (H, ρ, S) with κ.
        kappa, kinfo = select_kappa(analysed, P, M, cal, prof["halves_coherent"], excl)
        if kappa != 1:
            cal = calibrate(analysed, P, M, coherent=prof["halves_coherent"], exclude=excl, kappa=kappa)
        cal["kappa"] = kappa
        cal["kappa_fit"] = kinfo
    H, rho, S = cal["H"], cal["rho"], cal["S"]

    # §6.4 apply calibration, then Context (normative), then grids
    for r in analysed:
        fams = {}
        for name in FAMILY_ORDER:
            f = r["fams_raw"].get(name)
            if f is None:
                continue
            lh0, la0 = kappa_split(f["lh"], f["la"], kappa)
            fams[name] = dict(f, lh=lh0 * S * H, la=la0 * S / H)
        if prof["context_family"] and "Season" in fams:  # §3.8: built from Season λ
            cf = context_family(r["ev"], fams["Season"], P)
            if cf is not None:
                fams["Context"] = cf
        r["fams"] = fams
        sh = r["aux"]["fh"]
        r["grids"] = {}
        for n, f in fams.items():
            Fg = gr.dc_grid(sh * f["lh"], sh * f["la"], rho, M)
            Sg = gr.dc_grid((1 - sh) * f["lh"], (1 - sh) * f["la"], rho, M)
            # §16.7: the full-time grid is the convolution of the two half grids.
            Gg = gr.convolve_halves(Fg, Sg) if prof["halves_coherent"] else gr.dc_grid(f["lh"], f["la"], rho, M)
            r["grids"][n] = {"G": Gg, "F": Fg, "S": Sg}

    # §18.5 DC12 draw-risk screen (fixture level; attached to the full-time DC "Home or Away" candidate)
    if prof.get("dc12"):
        from .slips18 import dc12_screen
        for r in analysed:
            r["dc12"] = dc12_screen(r, P, now_ts, disp, prof["devig"])

    # labels first: §19.2 goal preference and the goal-rich low floor read goal-rich (§9.5 depends on the sidecar only)
    goal_rich_labels(fx, P, prof)
    from .slips18 import is_goal_over
    gro = set(goalrich_over_ids(P)) if prof.get("odds_floor_goalrich_over") else set()
    # WP1: the goal-rich low floor lived at gates.goalrich_low_floor (1.15); read
    # only by the pre-2026-10-15.1 normative profile (never seven / reference).
    lo_gr = G_.get("goalrich_low_floor", G_.get("odds_min_goalrich_over")) if gro else None

    # §6.5 step 1: score every candidate
    rows_fixed = base_rows(prof["extra_markets"])
    rrows = restricted_rows() if prof["restricted_pivot"] else []
    all_cands = []
    if seven:
        # §23.6 step 2 (§7.6): the allowed goal universe only — no odds window
        # (score_row's seven branch admits odds > 1.0), no AH/restricted rows.
        # The A2 pick-time floor rides on each candidate (floor_ok), not here.
        from . import sop as _sop
        srows = seven_goal_rows(P)
        for r in analysed:
            cands = []
            for row in srows:
                c = score_row(r, row, P, prof, disp)
                if c is None:
                    continue
                # canonical_index = position in the fixture's candidate list
                # (goal rows in universe order; corners appended after, §23.1).
                c["order"] = len(cands)
                c["floor_ok"] = _sop.floor_ok(row["id"], (c.get("book_as") or {}).get("odds"), P)
                cands.append(c)
            if is_cup_fixture(r["ev"].get("league"), P):
                r["cup"] = True
            r["cands"] = cands
            all_cands.extend(cands)
    else:
        for r in analysed:
            rows = list(rows_fixed) + ah_rows(r["ladder"], prof, P) + rrows
            cands = []
            for order, row in enumerate(rows):
                win = single_window(r, row, P, lo_gr, gro, prof)
                if win is None:
                    continue  # WP1 slip-pool-only (ou_o05 / fh_o05): scored with the low floor below
                c = score_row(r, row, P, prof, disp, window=win)
                if c is not None:
                    c["order"] = order
                    if prof.get("km_lowest_odds"):
                        c["km19"] = True
                        c["gp"] = 1 if (r.get("goal_rich") and is_goal_over(c)) else 0
                    if c["market_id"] == "dc_12" and r.get("dc12") is not None:
                        c["dc12_screen"] = r["dc12"]
                    cands.append(c)
            if prof["extra_markets"]:
                c = score_corners(r, P, prof)
                if c is not None:
                    c["order"] = len(rows_fixed) - 0.5  # §4.8 row 30: after row 29, before the AH rungs
                    if prof.get("km_lowest_odds"):
                        c["km19"], c["gp"] = True, 0
                    cands.append(c)
                    cands.sort(key=lambda x: x["order"])
            r["cands"] = cands
            all_cands.extend(cands)
            if ah_ladder_blocked(r["ev"]):
                # WP1: the fixture's AH ladder fails spec §5.4 (label identity / monotonicity);
                # every AH rung is blocked from the single pools and the slips (choose + in_pool).
                for c in cands:
                    if c["cat"] == "Asian Handicap":
                        c["ah_blocked"] = True

    # WP5 (normative-only): cup flag + Over 3.5 asymmetric verdicts. The candidates stay
    # scored for closest/NO-BET reporting; the goal slips filter on these below.
    if prof.get("name") != "reference":
        for r in analysed:
            if is_cup_fixture(r["ev"].get("league"), P):
                r["cup"] = True
            for c in r["cands"]:
                if c.get("market_id") == "ou_o35":
                    _ok = over35_asymmetry_ok(r["ev"], events, P)
                    c["over35_ok"] = _ok
                    if not _ok:
                        c["goal_slip_exclusion"] = NO_ASYMMETRY

    # §6.5 steps 2–4
    by_type: dict = {}
    for c in all_cands:
        by_type.setdefault(c["type_key"], []).append(c["p_raw"] - c["fair"])
    offsets = {}
    use_offsets = prof["recalibration"] == "offsets"
    for t, xs in by_type.items():
        # §6.5 step 3 (n_τ ≥ debias_min_n -> selectable) is kept in the normative profile;
        # §16.4 only removes the offsets themselves.
        offsets[t] = {"offset": (sum(xs) / len(xs)) if use_offsets else None, "n": len(xs),
                      "selectable": len(xs) >= P["calibration"]["debias_min_n"]}
    for c in all_cands:
        c["rcls"] = recal_class(c)
    recal = None if use_offsets else fit_recalibration(all_cands, P, prof, state)
    fns = {} if recal is None else {k: recal_fn(v, P) for k, v in recal.items()}
    bent = benter_params(P, prof, state)
    shr = shrink_weights(P, prof, state)
    for c in all_cands:
        o = offsets[c["type_key"]]
        c["selectable"] = o["selectable"]
        c["offset"] = o["offset"]
        finish_candidate(c, P, prof, fns.get(c["rcls"]), bent, shr)
    # §23.14 (2026-10-19.1, WS10): stamp the sample size behind every group so
    # the verifier's selection_score twin reads the same n as the engine.
    from .selection_score import group_n_for  # noqa: PLC0415 - leaf module
    for r in analysed:
        for c in r.get("cands") or []:
            c["group_n"] = group_n_for(P, r.get("fams"), c.get("groups"))

    # labels, DQ, priority (§2.5, §9.5, §9.6); goal-rich labels were set before
    # scoring. The seven path's provisional slips (analyst shortlist) and
    # choose() rank by R, which reads priority/DQ, and the Elite slip reads the
    # thin label, so labels are stamped before any selection in every profile
    # (they read the sidecar and the families only).
    for r in fx:
        r["thin"] = _thin(r["ev"], P, prof)
        r["senior"] = not r["thin"]
        if r["status"] in ("ANALYSED",):
            r["dq"] = dq_of(r, P)
        r["priority"] = 2 if r.get("goal_rich") else (1 if r["senior"] else 0)

    if seven:
        # §7.6 steps 2 (SOP + floor flags already on the candidates), 4–9:
        # team gates (no price bar), corner scoring + merge, provisional
        # eligibility, analyst verdicts, direction rule — all in one place.
        from . import slips20 as _s20
        from . import slips7 as _s7
        from . import sop as _sop2
        for r in analysed:
            for c in r["cands"]:
                s = _sop2.screen(c, r["ev"], P, now_ts, families=r.get("fams") or {})
                c["sop_ok"] = s["ok"]
                c["sop_reasons"] = s["reasons"]
                c["sop_detail"] = s["detail"]
                ok, reason = team_gate_ok(r["ev"], c.get("market_id"), c.get("edge_vote"),
                                         c.get("odds"), c.get("fair"),
                                         "Table" in (c.get("green") or []), P, use_price=False)
                c["team_gate_ok"] = ok
                c["team_gate_reason"] = reason
        # §7.6 step 5: corners need recal["C"] + shrink["C"] (fit above on the
        # goal slate, so C is identity interim unless method_state fits it).
        f_c = fns.get("C") or recal_fn({"a": 0.0, "b": 1.0}, P)
        w_c = shr["C"]["w_used"] if shr and "C" in shr else None
        phi = _s20.corner_phi(P, state)
        for r in analysed:
            cr = _s20.score_fixture({"eventId": r["eventId"], "ev": r["ev"], "mk": r["mk"]},
                                    P, prof["devig"], f_c, w_c, phi=phi, seven=True)
            base = len(r["cands"])
            for cc in cr["candidates"]:
                mc = seven_corner_candidate(r, cc, P, base, bent, prof)
                mc["w"] = w_c
                mc["corners_eligible"] = bool(cr["eligible"])
                r["cands"].append(mc)
        # [2026-10-21] §11.3 parity: the pool the rest of the seven path reads (prov
        # eligibility, analyst shortlist, direction rule, slips, choose) is the engine's
        # candidate universe. The scoring above already ran on the verifier's own rows,
        # so this changes the SELECTION pool only.
        _st = _restrict_cands(analysed, uni)
        uni_stats.update(_st)
        # §7.6 steps 7–8: provisional eligibility (items 1–6 of §7.1), then the
        # provisional seven slips define the analyst shortlist.
        for r in analysed:
            for c in r["cands"]:
                c["direction_ok"] = True
                c["analyst"] = None
                c["prov_eligible"] = _s7.is_eligible(c, r, P)
        _prov_slips, _ = _s7.build_seven(analysed, P, [])
        shortlist = set()
        for legs in _prov_slips.values():
            for leg in legs:
                shortlist.add(str(leg["eventId"]) + "|" + leg["type_key"])
        apply_analyst_verdicts(analysed, shortlist, analyst_verdicts, P)
        # §7.6 step 9: direction rule on the final eligible set, computed once.
        for r in analysed:
            _sop2.apply_direction(r["cands"], r, P)

    if prof.get("eleven_slips"):
        # §18.1: slips 3 and 10 lower the odds floor. Those candidates are scored here with the same
        # machinery (recalibration map, shrink, flags of their class) but stay out of the single-pick
        # universe, the recalibration fit and the main type counts. Selectability uses the type's
        # count over main + extension candidates (§6.5 step 3).
        xrows = extension_rows()
        ext = []
        for r in analysed:
            r["xcands"] = []
            for row in xrows:
                # Below the single-pick floor of this row in this fixture. WP1: Total / 1st Half
                # Over 0.5 live here whenever they are not single-pool (goal-rich: below the 1.15
                # low floor, which the main loop takes inclusively; otherwise up to the ceiling,
                # since only the slip gates re-apply there).
                if row["id"] in ("ou_o05", "fh_o05"):
                    if r.get("goal_rich") and row["id"] in gro:
                        window = (P["slips"]["low_odds_floor"], lo_gr)
                    else:
                        window = (P["slips"]["low_odds_floor"], G_["odds_max"], True)
                else:
                    top = lo_gr if (r.get("goal_rich") and row["id"] in gro) else G_["odds_min"]
                    window = (P["slips"]["low_odds_floor"], top)
                c = score_row(r, row, P, prof, disp, window=window)
                if c is not None:
                    c["low_odds_extension"] = True
                    if c["market_id"] == "dc_12" and r.get("dc12") is not None:
                        c["dc12_screen"] = r["dc12"]
                    if prof.get("km_lowest_odds"):
                        c["km19"] = True
                        c["gp"] = 1 if (r.get("goal_rich") and is_goal_over(c)) else 0
                    r["xcands"].append(c)
                    ext.append(c)
        xn: dict = {}
        for c in ext:
            xn[c["type_key"]] = xn.get(c["type_key"], 0) + 1
        for c in ext:
            n = xn[c["type_key"]] + (offsets.get(c["type_key"]) or {}).get("n", 0)
            c["selectable"] = n >= P["calibration"]["debias_min_n"]
            c["offset"] = None
            c["rcls"] = recal_class(c)
            finish_candidate(c, P, prof, fns.get(c["rcls"]), bent, shr)

    if seven:
        # §8 selection per fixture (§7.4).
        for r in analysed:
            seven_choose(r, P)
    else:
        # [2026-10-21] §11.3 parity, non-seven path: same restriction, applied after the
        # extension candidates are scored (they re-enter `cands` only via build_slips).
        uni_stats.update(_restrict_cands(analysed, uni))
        # §8 selection per fixture
        for r in analysed:
            select_fixture(r, P, prof)

    picks = [r for r in analysed if r.get("pick")]
    # Contract slip kinds the verifier has no rule for (owner-added slip 12).
    unmodelled_slips: list = []
    if seven:
        ranked = seven_ranked(analysed, P)
    else:
        ranked = rank(picks, prof)
    for pos, r in enumerate(ranked):
        r["rank_pos"] = pos + 1
    if seven:
        from . import slips7 as _s7b
        slips, slips_meta = _s7b.build_seven(analysed, P, unmodelled_slips)
        analyst_info = {"status": "input" if isinstance(analyst_verdicts, dict) and analyst_verdicts else "off",
                        "reviewed": len(analyst_verdicts) if isinstance(analyst_verdicts, dict) else 0,
                        "verdicts": analyst_verdicts if isinstance(analyst_verdicts, dict) else {}}
    elif prof.get("corners_slip"):
        # §20: corner candidates per analysed fixture (class-C vote map and shrink weight)
        from .slips20 import score_fixture
        f_c = fns.get("C") or recal_fn({"a": 0.0, "b": 1.0}, P)
        w_c = shr["C"]["w_used"] if shr and "C" in shr else None
        for r in analysed:
            r["corners"] = score_fixture(r, P, prof["devig"], f_c, w_c)
        if prof.get("eleven_slips"):
            from .slips18 import build_eleven
            slips, slips_meta = build_eleven(analysed, P, prof, now_iso, disp)
        else:
            slips, slips_meta = build_slips(analysed, ranked, P, prof)
    elif prof.get("eleven_slips"):
        from .slips18 import build_eleven
        slips, slips_meta = build_eleven(analysed, P, prof, now_iso, disp)
    else:
        slips, slips_meta = build_slips(analysed, ranked, P, prof)

    census = {k: 0 for k in CENSUS_KEYS}
    if prof.get("block_entity_mismatch"):
        census[ENTITY_MISMATCH] = 0
    if prof.get("recent_max_age_days") is not None:
        census.update(hyg_counts)
    for r in fx:
        if r["status"] in FIXTURE_NO_BET:
            census[r["status"]] += 1
        elif r.get("pick"):
            census[r["pick"]["tier"]] += 1
        else:
            census["NO_BET"] += 1
    census["ANALYSED"] = len(analysed)

    out = {
        "METHOD_VERSION": P["METHOD_VERSION"],
        "NOW": now_iso,
        "profile": prof["name"],
        "seven": seven,
        "calibration": {k: cal[k] for k in ("H", "rho", "S", "target_n", "M_H", "M_D", "M_O", "model_H", "model_D", "model_O",
                                            "kappa", "kappa_fit") if k in cal},
        "gmu": gmu,
        "offsets": offsets,
        "recalibration": recal,
        "benter": bent if prof["benter"] else None,
        "shrink": shr,
        "devig": prof["devig"],
        "display_only_families": sorted(disp),
        "h2h_auto_drop": h2h_drop,
        "method_state_sha256": state_sha,
        "ev_gate_flip": flip_check,
        "slip_promotion": slip_check,
        "engine_universe": uni_stats,
        "census": census,
        "fixtures": fx,
        "ranked": ranked,
        "slips": slips,
        "slips_meta": slips_meta,
    }
    if seven:
        AM = P.get("allowed_markets") or {}
        out["allowed_markets"] = {"ids": list(AM.get("ids") or []),
                                  "prefixes": list(AM.get("prefixes") or []),
                                  "corner_prefixes": list(AM.get("corner_prefixes") or [])}
        out["analyst"] = analyst_info
        # [2026-10-21] Slip kinds in the contract that this verifier cannot rank
        # (slip 12 `XG_BACKED`). checks7 labels their legs `SLIP_UNMODELLED`
        # instead of calling them a mismatch — a knowledge gap, not disagreement.
        out["unmodelled_slips"] = list(unmodelled_slips)
    return out


def kappa_split(lh, la, kappa):
    """§19.4 strength-gap factor: T kept, r = ln(λh/λa) widened to κ·r. κ = 1 is the identity
    (returned unchanged, no float round trip)."""
    if kappa == 1:
        return lh, la
    T = lh + la
    r = math.log(lh / la)
    h = T / (1 + math.exp(-kappa * r))
    return h, T - h


def select_kappa(analysed, P, M, cal1, coherent, exclude):
    """§19.4 step 2: κ minimising |D_model(κ) − D_mkt| (strict '<', first minimum) over the fixtures
    with a 1X2 book; D = mean |P(Home) − P(Away)|, market side from Shin fair. Returns (κ, info)."""
    C_ = P["calibration"]
    H, rho, S = cal1["H"], cal1["rho"], cal1["S"]
    dv = P["devig"]
    rows = []
    for r in analysed:
        x = r["mk"].get(("1X2", "")) or {}
        if not all(x.get(d) for d in ("Home", "Draw", "Away")):
            continue
        f, _ = shin_book([x["Home"], x["Draw"], x["Away"]], dv["z_tol"], dv["max_iter"])
        fl = [(r["fams_raw"][n]["lh"], r["fams_raw"][n]["la"], r["fams_raw"][n]["w"])
              for n in FAMILY_ORDER if n in r["fams_raw"] and n not in exclude and r["fams_raw"][n]["w"] > 0]
        if fl:
            rows.append((abs(f[0] - f[2]), fl, r["aux"]["fh"]))
    n = len(rows)
    if n < C_["kappa_min_n"]:
        return 1.0, {"n": n, "D_mkt": None, "D_model": None}
    d_mkt = sum(t[0] for t in rows) / n
    best = None
    dmods = {}
    for kappa in C_["kappa_grid"]:
        lh, la, sh, w = [], [], [], []
        for _, fl, s in rows:
            for a, b, ww in fl:
                a2, b2 = kappa_split(a, b, kappa)
                lh.append(a2 * S * H)
                la.append(b2 * S / H)
                sh.append(s)
                w.append(ww)
        lh, la, sh = np.array(lh), np.array(la), np.array(sh)
        if coherent:
            Fs = gr.dc_grids_batch(sh * lh, sh * la, rho, M)
            Ss = gr.dc_grids_batch((1 - sh) * lh, (1 - sh) * la, rho, M)
            phs, pds, _ = gr.coherent_batch_probs(Fs, Ss, M)
        else:
            c = gr._consts(M)
            Gs = gr.dc_grids_batch(lh, la, rho, M)
            phs = Gs[:, c["D"] > 0].sum(axis=1)
            pds = Gs[:, c["D"] == 0].sum(axis=1)
        tot = 0.0
        i = 0
        for _, fl, _s in rows:
            a_ = d_ = dw = 0.0
            for j in range(len(fl)):
                ww = w[i + j]
                a_ += ww * phs[i + j]
                d_ += ww * pds[i + j]
                dw += ww
            pH = a_ / dw
            pA = 1 - pH - d_ / dw
            tot += abs(pH - pA)
            i += len(fl)
        dm = tot / n
        dmods[kappa] = float(dm)
        if best is None or abs(dm - d_mkt) < best[0]:
            best = (abs(dm - d_mkt), kappa)
    return best[1], {"n": n, "D_mkt": d_mkt, "D_model": dmods}


def calibrate(analysed, P, M, coherent=False, exclude=frozenset({"Context"}), kappa=1.0):
    """§6.2–§6.3. With `coherent` (§16.7) the model G of each family is the convolution
    of its half grids. Families in `exclude` (Context, display-only) are left out.
    §19.4: family λ pairs are κ-split before the (H, S) scaling."""
    targets = []
    for r in analysed:
        x = r["mk"].get(("1X2", "")) or {}
        ou = r["mk"].get(("Over/Under", "total=2.5")) or {}
        oh, od, oa = x.get("Home"), x.get("Draw"), x.get("Away")
        oo, ouu = ou.get("Over 2.5"), ou.get("Under 2.5")
        if not (oh and od and oa and oo and ouu):
            continue
        s = 1 / oh + 1 / od + 1 / oa
        mh, md = (1 / oh) / s, (1 / od) / s
        mo = fair_two_way(oo, ouu)
        sh = r["aux"]["fh"]
        fl = [kappa_split(r["fams_raw"][n]["lh"], r["fams_raw"][n]["la"], kappa) + (r["fams_raw"][n]["w"], sh)
              for n in FAMILY_ORDER if n in r["fams_raw"] and n not in exclude and r["fams_raw"][n]["w"] > 0]
        targets.append((mh, md, mo, fl))
    n = len(targets)
    if n == 0:
        # Spec gap (§6.3 is silent on an empty target set): every err would be equal,
        # and strict '<' keeps the first-visited triple, so that is what we return.
        C_ = P["calibration"]
        return {"H": C_["H_grid"][0], "rho": C_["rho_grid"][0], "S": C_["S_grid"][0], "target_n": 0, "err": None,
                "M_H": None, "M_D": None, "M_O": None, "model_H": None, "model_D": None, "model_O": None}
    MH = sum(t[0] for t in targets) / n
    MD = sum(t[1] for t in targets) / n
    MO = sum(t[2] for t in targets) / n
    lh = np.array([f[0] for t in targets for f in t[3]])
    la = np.array([f[1] for t in targets for f in t[3]])
    shs = np.array([f[3] for t in targets for f in t[3]])
    cnt = [len(t[3]) for t in targets]
    c = gr._consts(M)
    mD, mT = c["D"], c["T"]
    best = None
    for H in P["calibration"]["H_grid"]:
        for rho in P["calibration"]["rho_grid"]:
            for S in P["calibration"]["S_grid"]:
                if coherent:
                    lhs, las = lh * S * H, la * S / H
                    Fs = gr.dc_grids_batch(shs * lhs, shs * las, rho, M)
                    Ss = gr.dc_grids_batch((1 - shs) * lhs, (1 - shs) * las, rho, M)
                    phs, pds, pos = gr.coherent_batch_probs(Fs, Ss, M)
                else:
                    Gs = gr.dc_grids_batch(lh * S * H, la * S / H, rho, M)
                    phs = Gs[:, mD > 0].sum(axis=1)
                    pds = Gs[:, mD == 0].sum(axis=1)
                    pos = Gs[:, mT > 2.5].sum(axis=1)
                sph = spd = spo = 0.0
                i = 0
                for t, k in zip(targets, cnt):
                    nw = dw = 0.0
                    a = b = cc = 0.0
                    for j, f in enumerate(t[3]):
                        w = f[2]
                        a += w * phs[i + j]
                        b += w * pds[i + j]
                        cc += w * pos[i + j]
                        dw += w
                    sph += a / dw
                    spd += b / dw
                    spo += cc / dw
                    i += k
                ph_, pd_, po_ = sph / n, spd / n, spo / n
                err = (ph_ - MH) ** 2 + (pd_ - MD) ** 2 + (po_ - MO) ** 2
                if best is None or err < best[0]:
                    best = (err, H, rho, S, ph_, pd_, po_)
    return {"H": best[1], "rho": best[2], "S": best[3], "target_n": n, "err": best[0],
            "M_H": MH, "M_D": MD, "M_O": MO, "model_H": float(best[4]), "model_D": float(best[5]), "model_O": float(best[6])}


def score_row(r, row, P, prof=None, disp=frozenset(), window=None):
    priced = price_row(row, r["mk"], r["ladder"], (prof or {}).get("devig", "proportional"), P)
    if priced is None:
        return None
    o, fair, method, book, fair_prop = priced
    if not fair:
        return None
    G_ = P["gates"]
    if window is not None:  # §18 low-odds extension: lo <= o < hi; §19.5 floor: lo <= o <= hi
        inside = (window[0] <= o <= window[1]) if len(window) > 2 and window[2] else (window[0] <= o < window[1])
        if not inside:
            return None
    elif (prof or {}).get("seven"):
        # §23: no odds window live; the row is scored when priced above evens.
        # The A2 pick-time floor is applied at selection (floor_ok), not here.
        if o is None or not o > 1.0:
            return None
    elif (prof or {}).get("name") == "reference":
        rp = P["reference_profile"]
        if not (rp["odds_min"] <= o <= rp["odds_max"]):
            return None
    elif not (G_["odds_min"] <= o <= G_["odds_max"]):
        return None
    allowed = CLASS_FAMILIES[row["cls"]]
    present = [n for n in FAMILY_ORDER if n in r["fams"] and n in allowed]
    app = [n for n in present if n not in disp]
    shown = [n for n in present if n in disp]  # §16.2 display-only: computed, never voting
    wpos = [n for n in app if r["fams"][n]["w"] > 0]
    # §23.12 (E1): SeasonVenue and Season share one data source (the league table)
    # and count as ONE applicable family for the minimum.
    if len({"Season" if n == "SeasonVenue" else n for n in wpos}) < G_["candidate_min_applicable"]:
        return None
    per = {}
    pushes = {}
    beta = P["families"]["season_ou_rate_blend"]
    cap = P["grid"]["push_cap"]
    for n in app + shown:
        W, Q = row["ev"](r["grids"][n])
        if Q == 0:
            p = W
        else:
            p = W / (1 - Q) if Q < cap else 0.0
        if n == "Season" and row["rate"] is not None and row["rate"][0] in r["aux"]["rates"]:
            rate = r["aux"]["rates"][row["rate"][0]]
            p = (1 - beta) * p + beta * (rate if row["rate"][1] == "over" else 1 - rate)
        per[n] = p
        pushes[n] = Q
    num_ = den = qn = 0.0
    for n in wpos:
        w = r["fams"][n]["w"]
        num_ += w * per[n]
        qn += w * pushes[n]
        den += w
    restricted = (row["restricted"] or is_restricted_wp1(row["cat"], row["side"], P, prof))
    c = {"market_id": row["id"], "cat": row["cat"], "side": row["side"], "type_key": row["cat"] + " " + row["side"],
         "cls": row["cls"], "restricted": restricted, "odds": o, "fair": fair, "fair_method": method,
         "fair_prop": fair_prop, "book_as": book, "p_raw": num_ / den, "push": qn / den,
         "per": {n: per[n] for n in app}, "per_display": {n: per[n] for n in shown}, "applicable": app,
         "bind": row.get("bind"), "price": row["price"]}
    c["cap_type"] = cap_type(c)
    return c


def score_corners(r, P, prof=None):
    """§4.6, Over 7.5 only (pre-2026-10-15.1 normative profile; never seven, never
    reference). Line and odds window from the frozen reference_profile copies."""
    C = P["corners"]
    rp = P["reference_profile"]
    L = rp["corners_line"]
    m = r["mk"].get(("Corners - Over/Under", "total=" + ("%g" % L))) or {}
    o, ou = m.get("Over %g" % L), m.get("Under %g" % L)
    if not o or not ou:
        return None
    ev = r["ev"]
    rc = _g(ev, "stats", "recentCorners") or {}
    rca = _g(ev, "stats", "recentCornersAgainst") or {}
    vals = [num(rc.get("home")), num(rc.get("away")), num(rca.get("home")), num(rca.get("away"))]
    pv_h, pv_a = num(_g(ev, "stats", "possessionValue", "home", "corners_avg")), num(_g(ev, "stats", "possessionValue", "away", "corners_avg"))
    if None in vals or pv_h is None or pv_a is None:
        return None
    lo, hi = C["lambda_clamp"]
    ch = min(hi, max(lo, (vals[0] + vals[3]) / 2))
    ca = min(hi, max(lo, (vals[1] + vals[2]) / 2))
    fams = {"Recent5": (ch + ca, P["families"]["recent_weight"]), "Season": (pv_h + pv_a, 1.0)}
    fair_prop = fair_two_way(o, ou)
    if (prof or {}).get("devig") == "shin":
        fair = shin_two_way(o, ou, P["devig"]["z_tol"], P["devig"]["max_iter"])
    else:
        fair = fair_prop
    if not fair or not (rp["odds_min"] <= o <= rp["odds_max"]):
        return None
    per = {n: gr.corners_over(lam, L) for n, (lam, _) in fams.items()}
    num_ = den = 0.0
    app = ["Season", "Recent5"]
    for n in app:
        w = fams[n][1]
        num_ += w * per[n]
        den += w
    side = "Over %g" % L
    c = {"market_id": "cor75", "cat": "Corners - Over/Under", "side": side, "type_key": "Corners - Over/Under " + side,
         "cls": "C", "restricted": False, "odds": o, "fair": fair, "fair_method": "two_way", "fair_prop": fair_prop,
         "book_as": {"market_name": "Corners - Over/Under", "specifier": "total=%g" % L, "selection_desc": side, "odds": o},
         "p_raw": num_ / den, "push": 0.0, "per": per, "per_display": {}, "applicable": app, "bind": None,
         "price": {"kind": "two", "name": "Corners - Over/Under", "spec": "total=%g" % L, "sel": side, "partner": "Under %g" % L, "gb": None}}
    c["cap_type"] = cap_type(c)
    return c


def group_votes(applicable, green, opposing, P) -> list:
    """§16.3 evidence-group votes: [{group, members (applicable ones), vote}] for the
    applicable groups only. GREEN iff every applicable member is green; OPPOSING iff any
    applicable member is opposing; else NEUTRAL."""
    app, grn, opp = set(applicable), set(green), set(opposing)
    out = []
    for g in P["evidence_groups"]["groups"]:
        mem = [m for m in g["members"] if m in app]
        if not mem:
            continue
        if any(m in opp for m in mem):
            vote = "opposing"
        elif all(m in grn for m in mem):
            vote = "green"
        else:
            vote = "neutral"
        out.append({"group": g["name"], "members": mem, "vote": vote})
    return out


def flag_tiers(vg, vo, va, P, groups: bool):
    """Flag part of STRONG / SUPPORTED (value and EV gates excluded).
    Families (§7.4/§7.5) or evidence groups (§16.3)."""
    if groups:
        E = P["evidence_groups"]
        alt = vg >= E["strong_alt_min_groups"] and (vg == va or not E.get("strong_alt_requires_all_applicable_green", True))
        strong = vo <= E["strong_max_opposing"] and (vg >= E["strong_min_groups"] or alt)
        if P.get("seven") and P["gates"].get("supported_min_green") is not None:
            # §23.10 D2 (2026-10-15.2, live): >= supported_min_green green groups,
            # 0 opposing; neutral groups allowed.
            supp = vg >= P["gates"]["supported_min_green"] and vo == 0
        else:
            supp = va >= E["supported_min_applicable"] and vg == va and vo == 0
        return strong, supp
    G_ = P["gates"]
    return (vg >= G_["strong_min_flags"] and vo <= G_["strong_max_opposing"],
            va >= G_["supported_min_applicable"] and vg == va and vo == 0)


def finish_candidate(c, P, prof=None, recal=None, bent=None, shr=None):
    """Offsets (§6.5, reference) or logit recalibration (§16.4, normative), then §7 votes,
    §16.3 groups, §7.3 value gates and the §16.6 EV gate.

    §17.1 (when `shr` is given): p_vote = the recalibrated combined p (flags, groups, veto,
    rank); p = p_val = p_raw shrunk toward fair with w_k (edge, p_min, Benter c, EV_gate,
    EV, slip legs). Without `shr`, p_vote == p and edge_vote == edge."""
    prof = prof or {"evidence_groups": False, "ev_gate": False, "benter": False}
    G_ = P["gates"]
    Fl = P["flags"]
    if recal is None:
        off = c["offset"]
        c["p"] = c["p_raw"] - off
        c["p_hat"] = {n: q3(v) - off for n, v in c["per"].items()}
    else:
        # §16.4: the same class map is applied to every family p and to the combined p.
        c["p"] = recal(c["p_raw"])
        c["p_hat"] = {n: recal(v) for n, v in c["per"].items()}
        c["p_hat_display"] = {n: recal(v) for n, v in c.get("per_display", {}).items()}
    c["p_vote"] = c["p"]
    c["edge_vote"] = c["p_vote"] - c["fair"]
    if shr is not None:
        k = shrink_class(c, prof)
        c["shrink_class"] = k
        c["w"] = shr[k]["w_used"]
        c["p"] = shrink_value(c["p_raw"], c["fair"], c["w"], P)
    c["edge"] = c["p"] - c["fair"]
    gthr = c["fair"] + Fl["green_margin"]
    othr = c["fair"] - Fl["oppose_margin"]
    c["green"] = [n for n in c["applicable"] if c["p_hat"][n] >= gthr]
    c["opposing"] = [n for n in c["applicable"] if c["p_hat"][n] <= othr]
    c["ev"] = c["p"] * (1 - c["push"]) * c["odds"] + c["push"] - 1
    vote_src = ev_gate_on_vote(prof, bent)
    if prof["evidence_groups"]:
        gv = group_votes(c["applicable"], c["green"], c["opposing"], P)
        if prof.get("dc12") and c.get("dc12_screen") is not None:
            from .slips18 import draw_vote  # §18.5 group "Draw", DC12 candidates only
            gv.append({"group": "Draw", "members": ["dc12_screen"], "vote": draw_vote(c["dc12_screen"])})
        c["groups"] = gv
        c["green_groups"] = [g["group"] for g in gv if g["vote"] == "green"]
        c["opposing_groups"] = [g["group"] for g in gv if g["vote"] == "opposing"]
        c["applicable_groups"] = [g["group"] for g in gv]
        g, o, a = len(c["green_groups"]), len(c["opposing_groups"]), len(c["applicable_groups"])
    else:
        g, o, a = len(c["green"]), len(c["opposing"]), len(c["applicable"])
    c["vg"], c["vo"], c["va"] = g, o, a
    if prof.get("pick_edge_on_vote"):
        # §19.7: reported edge = p_vote − fair (the gate), edge_val = p_val − fair shown separately;
        # p stays p_val (stakes, c, ev_gate, EV display).
        c["edge_val"] = c["edge"]
        c["edge"] = c["edge_vote"]
        c["gate_p"] = c["p_vote"] >= G_["p_min"]
    else:
        c["gate_p"] = c["p"] >= G_["p_min"]
    c["gate_edge"] = c["edge"] >= G_["edge_min"]
    c["gate_veto"] = abs(c["edge_vote"]) <= G_["veto_abs_gap"]  # §17.1: veto on p_vote
    gates = c["gate_edge"] and c["gate_veto"] and c["gate_p"]
    if prof["ev_gate"]:
        # §16.6: c from the conditional combined p and the Shin fair; EV_gate at the booked odds.
        a_, b_ = (bent["alpha"], bent["beta"]) if (prof["benter"] and bent) else (1.0, 0.0)
        c["c"] = benter_c(c["p"], c["fair"], a_, b_)
        o_book = (c.get("book_as") or {}).get("odds") or c["odds"]
        c["ev_gate"] = c["c"] * (1 - c["push"]) * o_book + c["push"] - 1  # §16.6 EV on c (display)
        # §23.10 D3 (amended): the pick gate tests ev_pick = EV on p_vote while Benter is
        # unfitted ("auto"), else EV on c (then ev_pick == ev_gate).
        q_gate = c["p_vote"] if vote_src else c["c"]
        c["ev_gate_source"] = "p_vote" if vote_src else "c"
        c["p_gate"] = q_gate                      # §23.11 (D1): the staking probability
        c["ev_pick"] = q_gate * (1 - c["push"]) * o_book + c["push"] - 1
        c["gate_ev"] = c["ev_pick"] >= G_["ev_min"]
        if prof.get("ev_gate_picks", True):  # §19.3: computed + displayed, not a pick gate when off
            gates = gates and c["gate_ev"]
    fs, fp = flag_tiers(g, o, a, P, prof["evidence_groups"])
    c["strong"] = fs and gates
    c["supported"] = (not c["strong"]) and fp and gates
    why = []
    if o > 0:
        why.append(f"OPPOSING({o})")
    # count part only (opposing is its own entry). §8.3 live (seven, 2026-10-15.2): FLAGS when the
    # candidate is neither STRONG- nor SUPPORTED-flagged, opposing groups included (an opposing
    # group voids both flag sets), matching "not STRONG-flagged" literally.
    fs0, fp0 = flag_tiers(g, o if prof.get("seven") else 0, a, P, prof["evidence_groups"])
    if not fs0 and not fp0:
        why.append(f"FLAGS({g} of {a})")
    if not c["gate_edge"]:
        why.append(f"EDGE(<{G_['edge_min']:g})")
    if not c["gate_veto"]:
        why.append(f"VETO(|edge|>{G_['veto_abs_gap']:g})")
    if not c["gate_p"]:
        why.append(f"P(<{G_['p_min']:.2f})")
    if prof["ev_gate"] and prof.get("ev_gate_picks", True) and not c["gate_ev"]:
        why.append("EV" if prof.get("seven") else "EV_NEGATIVE")  # §23.10 D3 live code
    c["why_rejected"] = why


def wp1_applies(prof) -> bool:
    """WP1 normative behaviour (draw ban, banker pools, AH tripwire, single-pool split).
    The reference profile keeps the 2026-10-09 behaviour so the W9 reproduction stays exact."""
    return (prof or {}).get("name", "normative") != "reference"


def _is_draw_cand(c) -> bool:
    """A Draw fallback the WP1 pivot pool must skip (mirrors the engine's belt-and-braces)."""
    return c.get("market_id") in BANNED_SINGLE_IDS or (
        c.get("cat") == "1X2" and c.get("side") == "Draw")


def selection_pool(r, P, prof):
    """``(pool, dropped_ah)`` for single-pick selection: WP1 normative pools hold only
    banker-eligible candidates, with AH underdogs failing the tripwire dropped (recorded
    for the closest-candidate note); the reference profile returns every selectable,
    unblocked candidate."""
    C = [c for c in r["cands"] if c["selectable"] and not c.get("ah_blocked")]
    if not wp1_applies(prof):
        return list(C), set()
    lab = {"goal_rich": bool(r.get("goal_rich"))}
    sib = {c["market_id"]: c["fair"] for c in C if c["market_id"] in ("dc_1x", "dc_x2")}
    dropped, pool = set(), []
    for c in C:
        if c["cat"] == "Asian Handicap":
            home = c["market_id"].startswith("ah_home_")
            if not ah_tripwire_passes(c, sib.get("dc_1x" if home else "dc_x2"), P):
                dropped.add(c["type_key"])
                continue
        if banker_eligible(lab, c, P):
            pool.append(c)
    return pool, dropped


def select_fixture(r, P, prof):
    C = [c for c in r["cands"] if c["selectable"] and not c.get("ah_blocked")]
    norm = wp1_applies(prof)
    pool, dropped_ah = selection_pool(r, P, prof)
    CS = [c for c in pool if c["strong"]]
    CP = [c for c in pool if c["supported"]]
    r["pick"] = None
    r["no_bet"] = None
    pool_t, tier = (CS, "STRONG") if CS else (CP, "SUPPORTED")
    pick = None
    pivot = None
    if pool_t:
        top = best_km(pool_t)
        if not top["restricted"]:
            pick = top
        else:
            def plain(cs):
                ps = [c for c in cs if c["cat"] != "Asian Handicap" and not c["restricted"]]
                if norm:
                    ps = [c for c in ps if not _is_draw_cand(c)]
                return ps

            steps = [
                ("a", [c for c in CS if c["cat"] == "Asian Handicap"], "STRONG"),
                ("b", plain(CS), "STRONG"),
                ("c", [c for c in CP if c["cat"] == "Asian Handicap"], "SUPPORTED"),
                ("d", plain(CP), "SUPPORTED"),
            ]
            for step, cs, t in steps:
                if cs:
                    # WP1 (normative): AH pivot steps take the lowest-odds rung among the
                    # max-green rungs, not the K_m best.
                    pick, tier = (ah_best(cs) if step in ("a", "c") and norm else best_km(cs)), t
                    pivot = {"from_type_key": top["type_key"], "step": step}
                    break
    if pick is not None:
        r["pick"] = dict(pick, tier=tier, pivot=pivot)
        return
    closest = best_km([c for c in C if not c["restricted"]])
    if norm and closest is not None:
        # WP1: the closest-candidate record carries the banker sub-gates (and the AH
        # underdog veto when the closest itself was tripwire-dropped).
        lab = {"goal_rich": bool(r.get("goal_rich"))}
        why = list(closest["why_rejected"]) + banker_reasons(closest, lab, P)
        if closest["type_key"] in dropped_ah:
            why = why + ["AH_UNDERDOG_VETO"]
        closest = dict(closest, why_rejected=why)
    if pool_t:
        reason = "RESTRICTED_NO_PIVOT"
    elif closest is not None and closest["why_rejected"] == [f"VETO(|edge|>{P['gates']['veto_abs_gap']:.2f})"]:
        reason = "DATA_DISAGREEMENT"
    else:
        reason = "NO_MARKET_PASSES"
    r["no_bet"] = {"reason": reason, "closest": closest}


def goal_rich_labels(fx, P, prof):
    GRp = P["goal_rich"]
    ids = {e["tournament_id"] for e in GRp["leagues"]}
    pat = P["senior"]["non_senior_league_pattern"]
    mn = P["families"]["league_mu_min_played"]
    groups: dict = {}
    for r in fx:
        ev = r["ev"]
        lid = ev.get("leagueId")
        if not lid:
            continue
        g = groups.setdefault(lid, {"t": [], "senior": True})
        if re.search(pat, ev.get("league") or "", re.IGNORECASE):
            g["senior"] = False
        st = _g(ev, "stats", "standings") or {}
        a, b = st.get("home") or {}, st.get("away") or {}
        vals = [num(a.get(k)) for k in ("played", "gf", "ga")] + [num(b.get(k)) for k in ("played", "gf", "ga")]
        if None in vals or vals[0] < mn or vals[3] < mn:
            continue
        g["t"].append(((vals[1] + vals[2]) / vals[0] + (vals[4] + vals[5]) / vals[3]) / 2)
    tier_b = {lid for lid, g in groups.items()
              if g["senior"] and len(g["t"]) >= GRp["min_fixtures"] and sum(g["t"]) / len(g["t"]) >= GRp["slate_mean_min"]}
    for r in fx:
        lid = r["ev"].get("leagueId")
        senior = not _thin(r["ev"], P, prof)
        tier = None
        if senior and lid in ids:
            tier = "A"
        elif senior and lid in tier_b:
            tier = "B"
        r["goal_rich"] = tier is not None
        r["goal_rich_tier"] = tier
    return tier_b


def dq_of(r, P):
    D = P["dq"]
    ded = []
    fams = r["fams_raw"]
    if not r["aux"]["xg_any"]:
        ded.append(("NO_XG", D["no_real_xg"]))
    elif "xG(real)" not in fams:
        ded.append(("PROXY_XG", D["proxy_xg"]))
    st = _g(r["ev"], "stats", "standings") or {}
    pls = [num(_g(st, s, "played")) for s in ("home", "away")]
    if any(p is None or p < D["baseline_n"] for p in pls):
        ded.append(("NO_BASELINE", D["no_baseline"]))
    if "H2H" not in fams:
        ded.append(("NO_H2H", D["no_h2h"]))
    for s in ("home", "away"):
        av = availability(r["ev"], s) if r.get("wiring", True) else (_g(r["ev"], "availability", s) or {})
        if num(av.get("keyPlayerPresent")) == 0:
            ded.append(("KEY_PLAYER_OUT", D["key_player_out"]))
    if not r.get("mu_sampled"):
        ded.append(("NO_LEAGUE_MU", D["no_league_mu"]))
    tot = 0.0
    for _, a in ded:
        tot += a
    return {"score": round(max(0.0, 1 - tot), 6), "deductions": [{"code": c, "amount": a} for c, a in ded]}


def kf_of(c, r, prof):
    """§9.3 K_f; §17.1: edge and p of the rank key are the vote values."""
    g = c["vg"]
    share = g / c["va"]
    if prof["rank_key"] == "reference":
        return (g, share, c["edge_vote"], c["p_vote"])
    if prof.get("kf_market_chance"):  # §19.6: the market's chance (fair) ranks ahead of edge
        return (g, share, r["priority"], c["fair"], c["edge_vote"], c["p_vote"], r["dq"]["score"])
    return (g, share, r["priority"], c["edge_vote"], c["p_vote"], r["dq"]["score"])


def rank(picks, prof):
    return sorted(picks, key=lambda r: tuple(-x for x in kf_of(r["pick"], r, prof)))


GOAL_TOTAL_CATS = ("Over/Under", "Home O/U", "Away O/U")


def is_goal_market(cat, side, market_id=None, book_name=None) -> bool:
    """§17.3 goal markets exempt from the per-type cap: Over/Under Over lines, team-total
    Overs, Goal Bounds, Both Halves Under 1.5 – No. ("Home/Away or Over" and corners are not.)

    WP1 note: BHU legs stay goal markets here (as in the engine); the BHU15_NO slip itself
    always counts the per-type cap (see `slips18.cap_exempt`, mirroring the engine's
    `type_cap_exempt`)."""
    if cat in GOAL_TOTAL_CATS and str(side or "").startswith("Over"):
        return True
    if market_id == "bhu15_no" or (cat == "Both Halves Under 1.5" and side == "No"):
        return True
    return str(book_name or "").startswith("Goal Bounds") or str(cat or "").startswith("Goal Bounds")


def goal_cap_exempt(P, prof) -> bool:
    """§17.3 (normative): caps.goal_markets_uncapped lifts the per-type cap for goal markets."""
    return bool(prof.get("shrink_to_market") and P["caps"].get("goal_markets_uncapped"))


def cap_walk(entries, limit, caps_on, cap_max, exempt=False):
    out, counts = [], {}
    for r, c in entries:
        if limit is not None and len(out) >= limit:
            break
        ct = c["cap_type"]
        free = exempt and is_goal_market(c["cat"], c["side"], c.get("market_id"), (c.get("book_as") or {}).get("market_name"))
        if caps_on and not free and counts.get(ct, 0) >= cap_max:
            continue
        counts[ct] = counts.get(ct, 0) + 1
        out.append((r, c))
    return out


#: WP1 single-pick banker gate (normative; the reference profile bypasses it):
#: 1.25–1.65, or 1.15–1.25 iff goal-rich for the named low goal markets.
#: Re-derived independently; the set equals `gates.goalrich_over_markets`.
BANKER_LOW_IDS = frozenset(("ou_o15", "tth_o05", "tta_o05", "ou_o05", "fh_o05"))


def _banker_window(P) -> tuple:
    """``(odds_min, odds_max, p_min)`` from the params, WP1 defaults."""
    G_ = P["gates"]
    return (G_.get("banker_odds_min", 1.25), G_.get("banker_odds_max", 1.65),
            G_.get("banker_p_min", 0.80))


def _banker_low_floor(P) -> float:
    G_ = P["gates"]
    return G_.get("goalrich_low_floor", G_.get("odds_min_goalrich_over", 1.15))


def _banker_odds_ok(labels, c, P) -> bool:
    lo, hi, _ = _banker_window(P)
    o = c.get("odds")
    if o is None:
        return False
    if lo <= o <= hi:
        return True
    return bool((labels or {}).get("goal_rich") and c.get("market_id") in BANKER_LOW_IDS
                and _banker_low_floor(P) <= o < lo)


def banker_eligible(labels, c, P) -> bool:
    """WP1 banker gate for the single-pick pools (normative), re-derived independently:
    odds in the banker window (goal-rich low-odds exception above), ``p_vote >=
    banker_p_min``, vote edge ``g >= edge_min``, ``|edge_vote|`` within the veto gap,
    0 opposing."""
    G_ = P["gates"]
    if not _banker_odds_ok(labels, c, P):
        return False
    p_vote = c.get("p_vote", c.get("p"))
    if p_vote is None or p_vote < _banker_window(P)[2]:
        return False
    g = c.get("edge_vote", c.get("edge"))
    if g is None or g < G_["edge_min"]:
        return False
    if abs(c.get("edge_vote", g)) > G_["veto_abs_gap"]:
        return False
    vo = c.get("vo")
    if vo is None:
        vo = len(c.get("opposing") or [])
    return vo == 0


def banker_reasons(c, labels, P) -> list:
    """Failing WP1 banker sub-gates (veto / opposing keep their VETO / OPPOSING entries).
    Shapes that were never scored (no odds or vote fields) predate the gate and report nothing."""
    if c.get("odds") is None or c.get("p_vote") is None or c.get("edge_vote") is None:
        return []
    out = []
    if not _banker_odds_ok(labels, c, P):
        out.append("BANKER_ODDS")
    p_min = _banker_window(P)[2]
    p_vote = c.get("p_vote", c.get("p"))
    if p_vote is None or p_vote < p_min:
        out.append("BANKER_P")
    g = c.get("edge_vote", c.get("edge"))
    if g is None or g < P["gates"]["edge_min"]:
        out.append("BANKER_EDGE")
    return out


def ah_tripwire_passes(c, sib_fair, P) -> bool:
    """WP1 AH underdog tripwire, re-derived independently: an AH rung priced below 50%
    stands only when it is all-green with ``edge_vote >= 0.05``, SeasonTable green, and
    within 3pts of the covering Double Chance fair (else it is dropped from the pools).
    Favourites, and shapes without vote/group fields (unevaluable), pass through."""
    if c.get("fair") is None or c["fair"] >= 0.50:
        return True
    if c.get("groups") is None or c.get("p_vote") is None or c.get("edge_vote") is None:
        return True
    return (c.get("vg") == c.get("va") and (c.get("va") or 0) > 0 and c["edge_vote"] >= 0.05
            and "SeasonTable" in (c.get("green_groups") or [])
            and sib_fair is not None and abs(c["fair"] - sib_fair) <= 0.03)


def ah_best(cs):
    """WP1: the lowest-odds rung among the max-green AH rungs (canonical order breaks
    further ties). Stated explicitly for the pivot steps (normative)."""
    ahs = [c for c in cs if c.get("cat") == "Asian Handicap"]
    if not ahs:
        return None
    m = max(c["vg"] for c in ahs)
    return best_km([c for c in ahs if c["vg"] == m])


def _ref_slips_block(P):
    """reference_profile: the frozen copies of the replay keys (§13.1): type_cap,
    bankers, long_shots, slips (the pre-2026-10-15.1 slip block), ..."""
    return P["reference_profile"]


def build_slips(analysed, ranked, P, prof):
    caps_on = prof["type_caps"]
    if prof.get("name") == "reference":
        cmax = _ref_slips_block(P)["type_cap"]
    else:
        cmax = P["caps"]["max_same_market_per_slip"]
    lim = P["caps"]["max_picks"]
    if prof.get("name") == "reference":
        B = _ref_slips_block(P)["bankers"]
        agree = True
    else:
        B = P["slips"]["bankers"]
        agree = P["slips"].get("bankers_require_all_families_agree", True)
    strong = [(r, r["pick"]) for r in ranked if r["pick"]["tier"] == "STRONG"]
    supported = [(r, r["pick"]) for r in ranked if r["pick"]["tier"] == "SUPPORTED"]
    bk = []
    for r, c in strong:
        if c["p"] < B["p_min"] or c["odds"] > B["odds_max"]:
            continue
        # all applicable groups green <=> all applicable (voting) families green (§16.3 GREEN rule)
        if agree and len(c["green"]) != len(c["applicable"]):
            continue
        if B["senior_only"] and not r["senior"]:
            continue
        bk.append((r, c))
    bk.sort(key=lambda rc: (-rc[1]["vg"], -rc[1]["p"]))
    goals = []
    for r in analysed:
        # WP5 (normative-only): cup fixtures never seed the GOALS slip (CUP_FIXTURE).
        if prof.get("name") != "reference" and is_cup_fixture(r["ev"].get("league"), P):
            continue
        gc = [c for c in r["cands"] if c["selectable"] and not c["restricted"] and c["cls"] == "G" and c["strong"]]
        # WP5 (normative-only): non-asymmetric ou_o35 never seeds a goal slip (NO_ASYMMETRY).
        if prof.get("name") != "reference":
            gc = [c for c in gc if not (c.get("market_id") == "ou_o35" and c.get("over35_ok") is False)]
        b = best_km(gc)
        if b is not None:
            goals.append((r, b))
    goals.sort(key=lambda rc: tuple(-x for x in kf_of(rc[1], rc[0], prof)))
    acca = strong + (supported if prof["supported_fill"] else [])
    lims = slip_limits(P, prof)
    ex = goal_cap_exempt(P, prof)
    if prof.get("name") != "reference":
        _gr = [(r, c) for r, c in strong if r.get("goal_rich")
               and not is_cup_fixture(r["ev"].get("league"), P)
               and not (c.get("market_id") == "ou_o35" and c.get("over35_ok") is False)]
    else:
        _gr = [(r, c) for r, c in strong if r.get("goal_rich")]
    slips = {
        "BANKERS": cap_walk(bk, lims["BANKERS"], caps_on, cmax, ex),
        "GOALS": cap_walk(goals, lims["GOALS"], caps_on, cmax, ex),
        "GOALRICH": cap_walk(_gr, lims["GOALRICH"], caps_on, cmax, ex),
        "ACCA39": cap_walk(acca, lims["ACCA39"], caps_on, cmax, ex),
        "FULL": cap_walk(strong, lims["FULL"], caps_on, cmax, ex),
    }
    out = {k: [{"eventId": r["eventId"], "type_key": c["type_key"], "cap_type": c["cap_type"]} for r, c in v]
           for k, v in slips.items()}
    meta = None
    if prof.get("shrink_to_market"):
        meta = {k: slip_meta(k, [c for _, c in v], P, prof) for k, v in slips.items()}
    return out, meta


LONG_SHOT_SLIPS = ("ACCA39", "FULL")


def slip_limits(P, prof) -> dict:
    """Leg limits per slip: §9.4/§10 (reference) and §17.3 GOALS/GOALRICH = slips.<kind>.max_legs
    (39 = caps.max_picks since the owner change of 2026-10-12), never above caps.max_picks.
    The reference profile reads its bankers copy from reference_profile (§13.1)."""
    lim = P["caps"]["max_picks"]
    if prof.get("name") == "reference":
        rp = _ref_slips_block(P)
        S = dict(rp["slips"], bankers=rp["bankers"])
    else:
        S = P["slips"]
    v17 = prof.get("shrink_to_market")
    return {
        "BANKERS": min(S["bankers"]["max_legs"], lim),
        "GOALS": min(S["goals"]["max_legs"], lim) if v17 else lim,
        "GOALRICH": min(S["goalrich"]["max_legs"], lim) if v17 else lim,
        "ACCA39": lim,
        "FULL": None,
    }


def slip_meta(kind, legs, P, prof) -> dict:
    """§17.3 per-slip report values: max_legs, optional long shot flag, booked by default,
    fair_joint = Π fair, p_joint = Π p_val (None for an empty slip)."""
    long_shot = kind in LONG_SHOT_SLIPS
    fj = pj = None
    if legs:
        fj = pj = 1.0
        for c in legs:
            fj *= c["fair"]
            pj *= c["p"]
    if prof.get("name") == "reference":
        ls = _ref_slips_block(P)["long_shots"]
    else:
        ls = P["slips"]["long_shots"]
    return {"max_legs": slip_limits(P, prof)[kind], "optional_long_shot": long_shot,
            "book_by_default": bool(ls.get("book_by_default")) if long_shot else True,
            "fair_joint": fj, "p_joint": pj}


# ---------------------------------------------------------------------------
# Serialisation (§12 shape)
# ---------------------------------------------------------------------------

def cand_record(c, with_rows=True):
    out = {
        "market_id": c["market_id"], "cat": c["cat"], "side": c["side"], "type_key": c["type_key"],
        "cap_type": c["cap_type"], "market_name": c["book_as"]["market_name"] if c["price"]["kind"] == "ah" else c["price"]["name"],
        "specifier": c["book_as"]["specifier"] if c["price"]["kind"] == "ah" else c["price"]["spec"],
        "selection_desc": c["book_as"]["selection_desc"] if c["price"]["kind"] == "ah" else c["price"]["sel"],
        "book_as": c["book_as"], "odds": c["odds"], "fair": c["fair"], "fair_method": c["fair_method"],
        "p_raw": c["p_raw"], "offset": c["offset"], "p": c["p"], "push": c["push"], "edge": c["edge"], "ev": c["ev"],
        "per_family": {n: {"p_raw": c["per"][n], "p_q3": q3(c["per"][n]), "p_debiased": c["p_hat"][n],
                           "vote": "green" if n in c["green"] else ("opposing" if n in c["opposing"] else "neutral")}
                       for n in c["applicable"]},
        "green": c["green"], "opposing": c["opposing"], "applicable": c["applicable"],
        "share": c["vg"] / c["va"], "restricted": c["restricted"], "selectable": c["selectable"],
    }
    if "fair_prop" in c:
        out["fair_prop"] = c["fair_prop"]
    for n, v in (c.get("per_display") or {}).items():  # §16.2 display-only families
        out["per_family"][n] = {"p_raw": v, "p_debiased": (c.get("p_hat_display") or {}).get(n), "vote": "display"}
    if "groups" in c:
        out.update(recal_class=c["rcls"], groups=c["groups"], green_groups=c["green_groups"],
                   opposing_groups=c["opposing_groups"], applicable_groups=c["applicable_groups"])
    if "ev_gate" in c:
        out.update(c=c["c"], ev_gate=c["ev_gate"])
    if "ev_pick" in c:  # §23.10 D3 (amended): the value the pick gate tests
        out.update(ev_pick=c["ev_pick"], ev_gate_source=c["ev_gate_source"])
        if c.get("p_gate") is not None:  # §23.11 (D1): the probability it came from
            out["p_gate"] = c["p_gate"]
    if "dc12_screen" in c:
        out["dc12_screen"] = c["dc12_screen"]
    if c.get("low_odds_extension"):
        out["low_odds_extension"] = True
    if "shrink_class" in c:  # §17.1: `p` above is p_val; the vote probability rides alongside
        out.update(p_vote=c["p_vote"], edge_vote=c["edge_vote"], w=c["w"], shrink_class=c["shrink_class"])
    if "edge_val" in c:
        out["edge_val"] = c["edge_val"]
    if "over35_ok" in c:  # WP5 (b): asymmetric-gate verdict for ou_o35 (normative only)
        out["over35_ok"] = c["over35_ok"]
    if c.get("goal_slip_exclusion"):  # WP5: CUP_FIXTURE / NO_ASYMMETRY (normative only)
        out["goal_slip_exclusion"] = c["goal_slip_exclusion"]
    # §23 (2026-10-15.1) seven fields: pick floor, SOP, team gate, direction,
    # game state, analyst verdict. Present on seven candidates only.
    for k in ("floor_ok", "sop_ok", "sop_reasons", "sop_detail", "team_gate_ok", "team_gate_reason",
              "direction_ok", "direction_reason", "game_state_ok", "game_state_reason",
              "corners_eligible", "prov_eligible", "eligible_pre_direction"):
        if k in c:
            out[k] = c[k]
    if c.get("analyst") is not None:
        out["analyst"] = c["analyst"]
    return out


def seven_rank_list(r, c, prof) -> list:
    """R as a JSON-safe list (eventId str + canonical index travel along)."""
    from .slips7 import rank_key
    return list(rank_key(r, c))


def to_output(d: dict, P: dict, include_candidates: bool = True) -> dict:
    slip_of: dict = {}
    for name, legs in d["slips"].items():
        for leg in legs:
            slip_of.setdefault((leg["eventId"], leg["type_key"]), []).append(name)
    prof = resolve_profile(P, d["profile"])
    seven = bool(prof.get("seven"))
    recs = []
    for r in d["fixtures"]:
        ev = r["ev"]
        rec = {"method_version": d["METHOD_VERSION"], "eventId": r["eventId"], "home": ev.get("home"), "away": ev.get("away"),
               "league": ev.get("league"), "leagueId": ev.get("leagueId"), "kickoff_utc": ev.get("kickoff_utc"),
               "labels": {"senior": r["senior"], "thin": r["thin"], "goal_rich": r.get("goal_rich", False),
                          "goal_rich_tier": r.get("goal_rich_tier")},
               "status": "PICK" if r.get("pick") else "NO_BET"}
        if r.get("cup"):  # WP5 (a): cup flag (normative only; reference never sets r["cup"])
            rec["labels"]["cup"] = True
            rec["labels"]["cup_exclusion"] = CUP_FIXTURE
        if r["status"] in FIXTURE_NO_BET:
            rec["no_bet"] = {"reason": r["status"], "detail": None, "closest_candidate": None}
            rec["pick"] = None
            recs.append(rec)
            continue
        rec.update({"mu_league": r["mu"], "gmu": d["gmu"], "fh_share": r["aux"]["fh"],
                    "calibration": {k: d["calibration"][k] for k in ("H", "rho", "S", "target_n", "kappa")
                                    if k in d["calibration"]},
                    "families": {n: {"applicable": True, "lh": f["lh"], "la": f["la"], "w": f["w"], "n": f["n"]}
                                 for n, f in r["fams"].items()},
                    "dq": r["dq"]})
        if r.get("pick"):
            c = r["pick"]
            pr = cand_record(c)
            pr["tier"] = c["tier"]
            if seven:
                pr["rank"] = {"key": seven_rank_list(r, c, prof), "position": r.get("rank_pos")}
            else:
                pr["pivot"] = c["pivot"]
                pr["rank"] = {"key": list(kf_of(c, r, prof)), "position": r.get("rank_pos")}
            pr["slips"] = slip_of.get((r["eventId"], c["type_key"]), [])
            rec["pick"] = pr
            rec["no_bet"] = None
        else:
            rec["pick"] = None
            cl = r["no_bet"]["closest"]
            cc = None if cl is None else {
                k: cl[k] for k in ("cat", "side", "odds", "fair", "p", "edge", "green", "opposing", "applicable",
                                   "p_vote", "w", "shrink_class", "edge_val",
                                   "green_groups", "opposing_groups", "applicable_groups", "ev_gate",
                                   "ev_pick", "ev_gate_source", "p_gate",
                                   "why_rejected") if k in cl}
            if seven and cl is not None:
                # seven_choose already stored why_rejected + the §7.4 closest
                # codes; here only the identifying flags travel along.
                cc.update({k: cl[k] for k in ("market_id", "floor_ok", "sop_ok", "sop_reasons",
                                             "direction_ok", "game_state_ok", "analyst") if k in cl})
            rec["no_bet"] = {"reason": r["no_bet"]["reason"], "detail": None,
                             "closest_candidate": cc}
        if include_candidates:
            rec["candidates"] = [cand_record(c) for c in list(r["cands"]) + list(r.get("xcands") or [])]
        if r.get("corners") is not None:
            from .slips20 import record_out
            rec["corners"] = record_out(r["corners"], include_candidates)
        recs.append(rec)
    top = {
        "METHOD_VERSION": d["METHOD_VERSION"], "NOW": d["NOW"], "profile": d["profile"], "engine": "oracle_verify",
        "seven": seven,
        "calibration": d["calibration"], "offsets": d["offsets"], "census": d["census"],
        "recalibration": d["recalibration"], "benter": d["benter"], "shrink": d["shrink"], "devig": d["devig"],
        "display_only_families": d["display_only_families"], "h2h_auto_drop": d["h2h_auto_drop"],
        "method_state_sha256": d["method_state_sha256"],
        "picks": [{"eventId": r["eventId"], "type_key": r["pick"]["type_key"], "tier": r["pick"]["tier"],
                   "rank": seven_rank_list(r, r["pick"], prof) if seven else list(kf_of(r["pick"], r, prof))}
                  for r in d["ranked"]],
        "slips": d["slips"],
        "slips_meta": d["slips_meta"],
        "records": recs,
    }
    if seven:
        AM = P.get("allowed_markets") or {}
        top["allowed_markets"] = {"ids": list(AM.get("ids") or []),
                                  "prefixes": list(AM.get("prefixes") or []),
                                  "corner_prefixes": list(AM.get("corner_prefixes") or [])}
        top["analyst"] = d.get("analyst") or {"status": "off", "reviewed": 0, "verdicts": {}}
    return top


# ── WP3 goals-consistency screen (normative-only mirrors) ────────────────────
#: §4.10 market ids judged by the screen; every other candidate passes through.
#: Independently re-derived from docs/method/ORACLE_METHOD.md §4.10 and
#: contract/method_params.json (never imported from tools/oracle_engine: D20).
WP3_GATED_IDS = frozenset(("tth_o15", "tta_o15", "ou_o25", "ou_o35", "ou_u35", "ou_u45"))
CONSISTENCY = "CONSISTENCY"
SLUMP = "SLUMP"


def _wp3_cfg(P: dict) -> dict:
    cfg = (P.get("goals_consistency") or {}) if isinstance(P, dict) else {}
    cfg = cfg if isinstance(cfg, dict) else {}
    try:
        return {"scored_min": int(cfg.get("scored_min", 3)), "concede_min": int(cfg.get("concede_min", 3)),
                "window_n": int(cfg.get("window_n", 5)), "slump_gap": float(cfg.get("slump_gap", 0.8))}
    except (TypeError, ValueError):
        return {"scored_min": 3, "concede_min": 3, "window_n": 5, "slump_gap": 0.8}


def _wp3_rows(ev, P: dict):
    """``(home_rows, away_rows)``: first-window_n recent rows per side (own reader per D20)."""
    cfg = _wp3_cfg(P)
    return recent_rows(ev, "home", cfg["window_n"]), recent_rows(ev, "away", cfg["window_n"])


def _wp3_short(ev, P: dict) -> bool:
    """Missing/short-data na gate: either side below minimums.recent_records_min rows."""
    try:
        rmin = int((P.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError, AttributeError):
        rmin = 4
    rh, ra = _wp3_rows(ev, P)
    return len(rh) < rmin or len(ra) < rmin


def team_o15_ok(ev, side: str, P: dict) -> bool:
    """WP3 rule 1 mirror: backed side scored 2+ in >= scored_min of its last
    window_n games at its venue, strictly venue-split; short/no-venue data = na (True)."""
    cfg = _wp3_cfg(P)
    if _wp3_short(ev, P):
        return True
    rh, ra = _wp3_rows(ev, P)
    venue_rows = [m for m in (rh if side == "home" else ra) if (m or {}).get("venue") == side]
    if not venue_rows:
        return True
    try:
        need = int(cfg["scored_min"])
    except (TypeError, ValueError):
        need = 3
    hits = 0
    for m in venue_rows:
        try:
            g = num((m or {}).get("gf"))
        except Exception:
            g = None
        if g is not None and g >= 2:
            hits += 1
    return hits >= need


def match_scored_ok(ev, P: dict) -> bool:
    """WP3 rule 2 mirror: both scored-rates (gf>=1, all venues) >= scored_min/window_n."""
    cfg = _wp3_cfg(P)
    if _wp3_short(ev, P):
        return True
    bar = cfg["scored_min"] / cfg["window_n"]
    for rows in _wp3_rows(ev, P):
        if not rows:
            continue
        hits = 0
        for m in rows:
            try:
                g = num((m or {}).get("gf"))
            except Exception:
                g = None
            if g is not None and g >= 1:
                hits += 1
        if hits / len(rows) < bar:
            return False
    return True


def match_concede_ok(ev, P: dict) -> bool:
    """WP3 rule 3 mirror (miser-veto): at least one side conceded (ga>=1) in
    >= concede_min of last-window_n; both below -> False."""
    cfg = _wp3_cfg(P)
    if _wp3_short(ev, P):
        return True
    try:
        need = int(cfg["concede_min"])
    except (TypeError, ValueError):
        need = 3
    for rows in _wp3_rows(ev, P):
        n = 0
        for m in rows:
            try:
                g = num((m or {}).get("ga"))
            except Exception:
                g = None
            if g is not None and g >= 1:
                n += 1
        if n >= need:
            return True
    return False


def match_over_ok(ev, P: dict) -> bool:
    """WP3 rules 2+3 mirror for ou_o25/ou_o35."""
    return match_scored_ok(ev, P) and match_concede_ok(ev, P)


def _wp3_gap(ev, P: dict):
    """Pooled season gpg minus pooled recent gpg, or None when missing/short."""
    cfg = _wp3_cfg(P)
    st = _g(ev, "stats", "standings") or {}
    vals = []
    for s in ("home", "away"):
        r = st.get(s) or {}
        try:
            vals += [num(r.get("played")), num(r.get("gf")), num(r.get("ga"))]
        except Exception:
            return None
    if any(v is None for v in vals) or vals[0] <= 0 or vals[3] <= 0:
        return None
    pool = []
    for side in ("home", "away"):
        for m in recent_rows(ev, side, cfg["window_n"]):
            try:
                f, c = num((m or {}).get("gf")), num((m or {}).get("ga"))
            except Exception:
                f, c = None, None
            if f is not None and c is not None:
                pool.append(f + c)
    if not pool:
        return None
    return (vals[1] + vals[2] + vals[4] + vals[5]) / (vals[0] + vals[3]) - sum(pool) / len(pool)


def slump_fires(ev, P: dict) -> bool:
    """WP3 rule 4 mirror: season exceeds recent by more than slump_gap (strict);
    short/missing data = na (False)."""
    cfg = _wp3_cfg(P)
    if _wp3_short(ev, P):
        return False
    try:
        gap_need = float(cfg["slump_gap"])
    except (TypeError, ValueError):
        gap_need = 0.8
    try:
        gap = _wp3_gap(ev, P)
    except Exception:
        return False
    return gap is not None and gap > gap_need


def goals_consistency_ok(ev, market_id: str, P: dict) -> tuple:
    """WP3 dispatcher mirror: ``(ok, reason)`` with CONSISTENCY (rules 1-3) /
    SLUMP (rule 4), else ``(True, None)``."""
    if market_id in ("tth_o15", "tta_o15"):
        ok = team_o15_ok(ev, "home" if market_id == "tth_o15" else "away", P)
        return (ok, None if ok else CONSISTENCY)
    if market_id in ("ou_o25", "ou_o35"):
        ok = match_over_ok(ev, P)
        return (ok, None if ok else CONSISTENCY)
    if market_id in ("ou_u35", "ou_u45"):
        veto = slump_fires(ev, P)
        return (not veto, SLUMP if veto else None)
    return True, None


# ── WP4+WP7 away-side special bars (normative-only mirrors) ─────────────────
#: §4.11 / §8.4 market ids judged by the bars; every other candidate passes through.
#: Independently re-derived from docs/method/ORACLE_METHOD.md §§4.11/8.4 and
#: contract/method_params.json (never imported from tools/oracle_engine: D20).
WP4_GATED_IDS = frozenset(("tta_o15", "tta_o25"))
WP7_H2_IDS = frozenset(("shdc_1x", "shdc_x2", "shdc_12", "dc_12", "dc_1x", "dc_x2"))
AWAY_FORM = "AWAY_FORM"
DNB_HOME_FORM = "DNB_HOME_FORM"
#: §4.11 rule 3 price bar of the pre-2026-10-15.1 profile (retired live, §23).
LEGACY_AWAY_OVER_ODDS_MAX = 2.20
H2_UNDERDOG = "H2_UNDERDOG"


def _tg_cfg(P: dict) -> dict:
    cfg = (P.get("team_gates") or {}) if isinstance(P, dict) else {}
    cfg = cfg if isinstance(cfg, dict) else {}

    def _num(key, default):
        try:
            return float(cfg.get(key, default))
        except (TypeError, ValueError):
            return float(default)
    try:
        winless_n = int(cfg.get("dnb_away_home_winless_n", 3))
    except (TypeError, ValueError):
        winless_n = 3
    return {"away_over_min_scored": int(_num("away_over_min_scored", 3)),
            "away_over_min_edge": _num("away_over_min_edge", 0.05),
            "dnb_away_table_agree": bool(cfg.get("dnb_away_table_agree", True)),
            "dnb_away_home_winless_n": winless_n,
            "h2_underdog_min_edge": _num("h2_underdog_min_edge", 0.05)}


def _tg_short(ev, P: dict) -> bool:
    """Missing/short-data na gate mirror: either side below minimums.recent_records_min rows."""
    try:
        rmin = int((P.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError, AttributeError):
        rmin = 4
    try:
        rh = list(recent_rows(ev, "home", 5))
    except Exception:
        rh = []
    try:
        ra = list(recent_rows(ev, "away", 5))
    except Exception:
        ra = []
    return len(rh) < rmin or len(ra) < rmin


def away_over_form_ok(ev, P: dict) -> bool:
    """WP4 form-leg mirror: away side scored 2+ in >= away_over_min_scored of its
    last-5 away-venue rows; short/no-venue data = na (True)."""
    if _tg_short(ev, P):
        return True
    try:
        rows = [m for m in recent_rows(ev, "away", 5) if (m or {}).get("venue") == "away"]
    except Exception:
        return True
    if not rows:
        return True
    cfg = _tg_cfg(P)
    hits = 0
    for m in rows:
        try:
            g = num((m or {}).get("gf"))
        except Exception:
            g = None
        if g is not None and g >= 2:
            hits += 1
    try:
        need = int(cfg["away_over_min_scored"])
    except (TypeError, ValueError):
        need = 3
    return hits >= need


def away_over_ok(ev, market_id: str, edge_vote, odds, P: dict, use_price: bool = True) -> tuple:
    """WP4 full-bar mirror for tta_o15/tta_o25, else ``(True, None)``.

    §23 (seven): rule 3 of §4.11 (booked odds <= away_over_odds_max) is dropped,
    so the live path calls this with use_price=False (form + edge only)."""
    if market_id not in WP4_GATED_IDS:
        return True, None
    if _tg_short(ev, P):
        return True, None
    cfg = _tg_cfg(P)
    if not away_over_form_ok(ev, P):
        return False, AWAY_FORM
    try:
        edge_ok = edge_vote is not None and edge_vote >= float(cfg["away_over_min_edge"])
    except (TypeError, ValueError):
        edge_ok = False
    if not edge_ok:
        return False, AWAY_FORM
    if use_price:
        # Pre-2026-10-15.1 normative only (rule 3 of §4.11; the contract key
        # team_gates.away_over_odds_max was retired, so the 2.20 bar is frozen here).
        if odds is None or not odds <= LEGACY_AWAY_OVER_ODDS_MAX:
            return False, AWAY_FORM
    return True, None


def dnb_home_winless_ok(ev, P: dict) -> bool:
    """WP7 home-low-block mirror: no home win (gf > ga) in the last
    dnb_away_home_winless_n recent home rows, any venue/comp; short = na (True)."""
    cfg = _tg_cfg(P)
    if _tg_short(ev, P):
        return True
    try:
        n = int(cfg["dnb_away_home_winless_n"])
    except (TypeError, ValueError):
        n = 3
    try:
        rows = list(recent_rows(ev, "home", 5))[:max(n, 0)]
    except Exception:
        return True
    for m in rows:
        try:
            gf, ga = num((m or {}).get("gf")), num((m or {}).get("ga"))
        except Exception:
            gf, ga = None, None
        if gf is not None and ga is not None and gf > ga:
            return False
    return True


def dnb_away_ok(ev, market_id: str, table_green, P: dict) -> tuple:
    """WP7 away-DNB mirror for dnb_a, else ``(True, None)``."""
    if market_id != "dnb_a":
        return True, None
    if _tg_short(ev, P):
        return True, None
    cfg = _tg_cfg(P)
    if cfg["dnb_away_table_agree"] and not table_green:
        return False, DNB_HOME_FORM
    if not dnb_home_winless_ok(ev, P):
        return False, DNB_HOME_FORM
    return True, None


def h2_underdog_ok(market_id: str, fair, edge_vote, P: dict) -> tuple:
    """WP7 2H/DC underdog mirror: gated ids with fair < 0.5 need vote edge >=
    h2_underdog_min_edge, else ``(False, H2_UNDERDOG)``."""
    if market_id not in WP7_H2_IDS:
        return True, None
    try:
        underdog = fair is not None and fair < 0.5
    except TypeError:
        underdog = False
    if not underdog:
        return True, None
    cfg = _tg_cfg(P)
    try:
        ok = edge_vote is not None and edge_vote >= float(cfg["h2_underdog_min_edge"])
    except (TypeError, ValueError):
        ok = False
    return (True, None) if ok else (False, H2_UNDERDOG)


def team_gate_ok(ev, market_id: str | None, edge_vote, odds, fair, table_green, P: dict,
                 use_price: bool = True) -> tuple:
    """WP4+WP7 dispatcher mirror: first failing bar wins, else ``(True, None)``.

    §23 (seven): the price bar is dropped live (use_price=False)."""
    ok, reason = away_over_ok(ev, market_id or "", edge_vote, odds, P, use_price)
    if not ok:
        return ok, reason
    ok, reason = dnb_away_ok(ev, market_id or "", table_green, P)
    if not ok:
        return ok, reason
    return h2_underdog_ok(market_id or "", fair, edge_vote, P)


# ── §23 seven-path selection (METHOD_VERSION 2026-10-15.1) ──────────────────
# Independent re-derivation of §7.1–§7.6 (no engine imports). The live path
# scores the allowed universe only, screens every goal candidate (SOP + floor),
# merges corner candidates into the main pool, applies analyst verdicts read as
# input data, settles the totals-direction rule once, then chooses by R.

def seven_corner_candidate(r, cc, P, order_base, bent=None, prof=None) -> dict:
    """§7.2: map a slips20 corner candidate to the full general-candidate shape."""
    G_ = P["gates"]
    prof = prof or {}
    app = list(cc.get("per_group") or {})
    per = {k: cc["per_group"][k]["p_raw"] for k in app}
    phat = {k: cc["per_group"][k]["p_vote"] for k in app}
    green = list(cc.get("green_groups") or [])
    opp = list(cc.get("opposing_groups") or [])
    vg, vo, va = len(green), len(opp), len(app)
    p_val, p_vote, g = cc["p"], cc["p_vote"], cc["g"]
    gate_p = p_vote >= G_["p_min"]
    gate_edge = g >= G_["edge_min"]
    gate_veto = abs(g) <= G_["veto_abs_gap"]
    gates = gate_p and gate_edge and gate_veto
    cc_map = {"c": None, "ev_gate": None, "gate_ev": True, "p_gate": None}
    if prof.get("ev_gate"):
        # §16.6/§17.1: c from the value probability and the Shin fair, EV_gate at
        # the booked odds; a pick gate only with benter.ev_gate_picks (§19.3).
        a_, b_ = (bent["alpha"], bent["beta"]) if (prof.get("benter") and bent) else (1.0, 0.0)
        cc_map["c"] = benter_c(p_val, cc["fair"], a_, b_)
        o_book = (cc.get("book_as") or {}).get("odds") or cc["odds"]
        vote_src = ev_gate_on_vote(prof, bent)  # §23.10 D3 (push 0 on corner lines)
        cc_map["ev_gate"] = cc_map["c"] * o_book - 1  # §16.6 EV on c (display)
        cc_map["p_gate"] = p_vote if vote_src else cc_map["c"]  # §23.11 (D1) staking probability
        cc_map["ev_pick"] = cc_map["p_gate"] * o_book - 1
        cc_map["ev_gate_source"] = "p_vote" if vote_src else "c"
        cc_map["gate_ev"] = cc_map["ev_pick"] >= G_["ev_min"]
        if prof.get("ev_gate_picks", True):
            gates = gates and cc_map["gate_ev"]
    fs, fp = flag_tiers(vg, vo, va, P, True)
    strong, supported = (fs and gates), ((not (fs and gates)) and fp and gates)
    why = []
    if vo > 0:
        why.append(f"OPPOSING({vo})")
    fs0, fp0 = (fs, fp) if prof.get("seven") else flag_tiers(vg, 0, va, P, True)  # §8.3 live: see finish_candidate
    if not fs0 and not fp0:
        why.append(f"FLAGS({vg} of {va})")
    if not gate_edge:
        why.append(f"EDGE(<{G_['edge_min']:g})")
    if not gate_veto:
        why.append(f"VETO(|edge|>{G_['veto_abs_gap']:g})")
    if not gate_p:
        why.append(f"P(<{G_['p_min']:.2f})")
    if prof.get("ev_gate") and prof.get("ev_gate_picks", True) and not cc_map["gate_ev"]:
        why.append("EV" if prof.get("seven") else "EV_NEGATIVE")  # §23.10 D3 live code
    c = {"market_id": cc["market_id"], "cat": cc["cat"], "side": cc["side"],
         "type_key": cc["type_key"], "cap_type": cc["cap_type"], "cls": "C",
         "restricted": False, "odds": cc["odds"], "fair": cc["fair"],
         "fair_method": "two_way", "fair_prop": cc.get("fair_prop"),
         "book_as": dict(cc["book_as"]), "p_raw": cc["p_raw"], "offset": None,
         "p": p_val, "push": 0.0, "p_vote": p_vote, "edge_vote": g, "edge": g,
         "edge_val": p_val - cc["fair"], "ev": cc["ev"],
         "per": per, "p_hat": phat, "per_display": {},
         "applicable": app, "green": green, "opposing": opp,
         "groups": [{"group": k, "members": [k], "vote": cc["per_group"][k]["vote"]} for k in app],
         "green_groups": green, "opposing_groups": opp, "applicable_groups": app,
         "vg": vg, "vo": vo, "va": va,
         "gate_p": gate_p, "gate_edge": gate_edge, "gate_veto": gate_veto,
         "strong": strong, "supported": supported, "why_rejected": why,
         "rcls": "C", "shrink_class": "C", "w": None,
         "selectable": True,  # §6.5 counts bind goal ids only; corners exempt
         "floor_ok": True, "sop_ok": True, "sop_reasons": [], "sop_detail": {"corner": True},
         "team_gate_ok": True, "team_gate_reason": None,
         "game_state_ok": bool(cc.get("game_state_ok", True)),
         "game_state_reason": cc.get("game_state_reason"),
         "corners_eligible": True, "direction_ok": True, "analyst": None,
         "order": order_base + cc.get("order", 0), "gate_on": "p_vote", "bind": None,
         "price": {"kind": "two", "name": cc["market_name"], "spec": cc["specifier"],
                   "sel": cc["selection_desc"],
                   "partner": "Under " + str(cc["selection_desc"])[len("Over "):]
                   if str(cc["selection_desc"]).startswith("Over ") else None, "gb": None}}
    if prof.get("ev_gate"):
        c.update(c=cc_map["c"], ev_gate=cc_map["ev_gate"], ev_pick=cc_map["ev_pick"],
                 ev_gate_source=cc_map["ev_gate_source"], p_gate=cc_map["p_gate"])
    return c


def seven_why_extra(c) -> list:
    """§7.4 closest-candidate codes on top of the gate why_rejected (no BANKER_* live)."""
    out = []
    if not c.get("floor_ok", True):
        out.append("PICK_FLOOR(<=1.25)")
    out.extend(c.get("sop_reasons") or [])
    if not c.get("direction_ok", True):
        out.append("DIRECTION")
    if not c.get("game_state_ok", True):
        out.append("GAME_STATE")
    an = c.get("analyst") if isinstance(c.get("analyst"), dict) else {}
    if (an.get("action") or "KEEP") == "VETO":
        out.append("ANALYST_VETO")
    return out


def seven_choose(r, P):
    """§7.4 choose(): pool = eligible by §7.1; pick = min by R. Live NO-BET
    reasons: BETTING_CLOSED / INSUFFICIENT_DATA (fixture level) here only
    DATA_DISAGREEMENT / NO_MARKET_PASSES."""
    from .slips7 import is_eligible, rank_key
    pool = [c for c in r["cands"] if is_eligible(c, r, P)]
    r["pick"], r["no_bet"] = None, None
    if pool:
        top = min(pool, key=lambda c: rank_key(r, c))
        r["pick"] = dict(top, tier="STRONG" if top.get("strong") else "SUPPORTED")
        return
    allowed = [c for c in r["cands"] if is_allowed_id(c.get("market_id"), P)]
    closest = min(allowed, key=lambda c: rank_key(r, c)) if allowed else None
    if closest is not None:
        closest = dict(closest, why_rejected=list(closest.get("why_rejected") or [])
                       + seven_why_extra(closest))
    if closest is not None and closest["why_rejected"] == [f"VETO(|edge|>{P['gates']['veto_abs_gap']:g})"]:
        reason = "DATA_DISAGREEMENT"
    else:
        reason = "NO_MARKET_PASSES"
    r["no_bet"] = {"reason": reason, "closest": closest}


def seven_ranked(analysed, P):
    """Board order: R over the fixture picks."""
    from .slips7 import rank_key
    picks = [r for r in analysed if r.get("pick")]
    return sorted(picks, key=lambda r: rank_key(r, r["pick"]))


def apply_analyst_verdicts(analysed, shortlist, verdicts, P):
    """§7.6 step 8: verdicts keyed "<eventId>|<type_key>" read as input data.
    VETO = ineligible; DOWNGRADE = Elite exclusion only. Unreviewed, unknown or
    analyst-unavailable legs count as KEEP; a verdict for a leg outside the
    provisional shortlist (ineligible or never shortlisted) is ignored."""
    verdicts = verdicts if isinstance(verdicts, dict) else {}
    for r in analysed:
        for c in r["cands"]:
            key = str(r["eventId"]) + "|" + c["type_key"]
            v = verdicts.get(key) if key in shortlist else None
            if isinstance(v, dict) and v.get("action") in ("KEEP", "DOWNGRADE", "VETO"):
                c["analyst"] = {"action": v["action"], "reason": v.get("reason")}
            else:
                c["analyst"] = None
            an_ok = (c["analyst"] or {}).get("action", "KEEP") != "VETO"
            c["eligible_pre_direction"] = bool(c.get("prov_eligible") and an_ok)
