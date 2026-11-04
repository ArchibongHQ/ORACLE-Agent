"""[2026-10-09 W2] Directive selection mode = the ORACLE method (green-flag-first).

Plain English: for every fixture ORACLE picks the market that the MOST
independent data families (season table, last-5 matches, real xG, head-to-head,
league points, rest/availability) rate above the bookmaker's fair price. Value
(edge) is only a filter; Under / BTTS-No / "X or Over - No" never ship and
re-route to the Asian Handicap ladder; every fixture without a pick gets a
stated reason plus the market that came closest.

Normative source: ``docs/method/ORACLE_METHOD.md`` (METHOD_VERSION in
``contract/method_params.json``). This module implements §2 eligibility, §7
flags/gates, §8 restricted markets + AH pivot + NO BET reasons, §9 ranking and
caps, §10 slip pools and the §12 output record. The arithmetic lives in
``source_families`` (§3), ``market_scorer`` (§4-§5) and ``slate_calibration``
(§6).

Two profiles:
  * ``normative`` (default) - the method as specified;
  * ``reference`` - the §13.1 overrides (``reference_profile`` in the params)
    that reproduce ``docs/evidence/directive/2026-10-09/session_outputs/
    myindep.json`` exactly (test_reproduce_20261009.py).

The 2026-10-07 attempt (G1-G7 vs vig-included 1/odds, F1-F10 tally with the
0.60 absolute support threshold, the market-anchored SHRINK, PIVOT_LINES
+-0.5/+-1, CONFLICTING_SIGNALS) is retired from directive mode: none of it is
read here. ``ORACLE_SELECTION_MODE=legacy`` never reaches this module.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from . import market_scorer as MS
from . import corners_slip as CS
from . import count_slip as _COUNTS
from . import directive_slips as DS
from . import ev_gate_flip as EF
from . import market_promotion as MP
from . import recommendations as RC
from . import selection_score as SS
from . import slate_calibration as SC
from . import source_families as SF
from .directive import KELLY_CAP, KELLY_MULTIPLIER, METHOD_PARAMS, METHOD_PARAMS_PATH, METHOD_VERSION
from .staking import push_aware_kelly

_P = METHOD_PARAMS
_G = _P["gates"]
_FL = _P["flags"]
_CAPS = _P["caps"]
_REF = _P["reference_profile"]
_EG = _P["evidence_groups"]
_BENTER = _P["benter"]
_SHRINK = _P["shrink"]
_AM = _P.get("allowed_markets") or {}
#: §16.3 evidence groups: (name, member families) in params order.
GROUPS = tuple((g["name"], tuple(g["members"])) for g in _EG["groups"])
#: §16.9 learned-state file (repo-relative path from the params).
METHOD_STATE_PATH = METHOD_PARAMS_PATH.parents[1] / _P["method_state"]["path"]
_DEFAULT_STATE = object()

PROFILES = ("normative", "reference")
CEILING = _CAPS["max_picks"]          # a CEILING, never a quota (D12)

#: §8.3 - the five reasons, in priority order, plus §23.10 (2026-10-15.2, D4)
#: ``DATA_ENTITY_MISMATCH`` (live only: sidecar stats flag a possible wrong-team match).
NO_BET_REASONS = ("BETTING_CLOSED", "INSUFFICIENT_DATA", "RESTRICTED_NO_PIVOT",
                  "DATA_DISAGREEMENT", "NO_MARKET_PASSES", "DATA_ENTITY_MISMATCH")
_HYG = _P.get("data_hygiene") or {}

#: §13.4f - the 2026-10-07 reason names mapped onto the five normative ones.
LEGACY_REASON_MAP = {"NO_MARKET_PASSED_GATES": "NO_MARKET_PASSES", "ODDS_TOO_LOW": "NO_MARKET_PASSES",
                     "NO_POSITIVE_EV": "NO_MARKET_PASSES", "CONFLICTING_SIGNALS": "NO_MARKET_PASSES",
                     "INSUFFICIENT_DATA": "INSUFFICIENT_DATA", "BETTING_CLOSED": "BETTING_CLOSED"}

#: Reference-profile goal-rich test (§13.2 #6): substring tokens on norm(league),
#: copied from myindep.py's GOALRICH list. Not in the params file because the
#: normative method never matches names; used ONLY under ``profile="reference"``
#: and it does not affect the picks.
REFERENCE_GOALRICH_TOKENS = ("eerste divisie", "eliteserien", "obos", "ligue 2", "bundesliga", "eredivisie",
                             "challenge league", "super league", "pro league", "a league", "mls", "besta",
                             "singapore", "malaysia", "new zealand")

#: §8.1 restricted rules: frozen at ``reference_profile.restricted`` (2026-10-15.1
#: retired the live list; allowed ids are never restricted, so the seven path
#: never consults ``is_restricted``).
_RESTRICTED_RULES = [(re.compile(r["category_pattern"], re.I), re.compile(r["side_pattern"], re.I), r["id"])
                     for r in _REF["restricted"]["markets"]]

#: Method market id -> contract market type (contract/market_types.json).
#: AH rungs and Goal Bounds bookings are resolved in ``contract_market_type``.
#: §23 (2026-10-15.1): btts_yes + corner ids (cor_t_o{d} / cor_h_o{d} /
#: cor_a_o{d} with {d} = %g(L) without the dot) resolve via functions below.
CONTRACT_TYPE = {
    "ou_o15": "over15", "ou_o2": "over20", "ou_o25": "over25", "ou_o3": "over30", "ou_o35": "over35",
    "orh25": "home_or_over25", "ora25": "away_or_over25",
    "weh_h": "home_either_half", "weh_a": "away_either_half", "bhu15_no": "bh_under15_no",
    "dnb_h": "dnb_home", "dnb_a": "dnb_away", "x12_h": "match_result", "x12_d": "match_result_draw",
    "dc_1x": "dc_1x", "dc_x2": "dc_x2", "dc_12": "dc_12",
    "sh_d": "sh_draw", "shdc_12": "sh_dc_12", "shdc_1x": "sh_dc_1x", "shdc_x2": "sh_dc_x2",
    "tth_o05": "team_home_over05", "tth_o15": "team_home_over15",
    "tta_o05": "team_away_over05", "tta_o15": "team_away_over15",
    "tth_o25": "team_home_over25", "tth_o35": "team_home_over35",
    "tta_o25": "team_away_over25", "tta_o35": "team_away_over35",
    "cor75": "corners_over_7_5", "ou_o05": "over05",
    "fh_o05": "fh_over05", "ou_u35": "under35", "ou_u45": "under45",
    "btts_yes": "btts_yes",
    # §23.13 (WS9-E): the shadow goal-grid ids need a grader vocabulary or the
    # nightly learning loop reads them as "no contract type" and never settles
    # them (n stays 0, so the WS9-F promotion bar can never be met).
    "x12_a": "match_result",
    "cs_h": "clean_sheet_home", "cs_a": "clean_sheet_away",
    "wtn_h": "win_to_nil_home", "wtn_a": "win_to_nil_away",
    "wbh_h": "wbh_home", "wbh_a": "wbh_away",
    "wtn_both_h": "team_scores_both_halves_home",
    "wtn_both_a": "team_scores_both_halves_away",
    "hsh_1h": "hsh_1h", "hsh_2h": "hsh_2h", "hsh_eq": "hsh_equal",
    "btts_1h": "fh_btts_yes", "btts_2h": "sh_btts_yes",
    "ou_1h_o15": "fh_over15", "ou_1h_u15": "fh_under15",
    "ou_2h_o15": "sh_over15", "ou_2h_u15": "sh_under15",
    "tth_1h_o05": "fh_team_home_over05", "tta_1h_o05": "fh_team_away_over05",
    "bh_o15": "bh_over15_yes", "bh_u15": "bh_under15_yes",
    # Close-out WP-3.2: the six newly priced markets. The count line is spelled
    # dot-separated ("over_1_5") so grading._count_line reads 1.5, not 15.
    "tth_2h_o15": "team_home_2h_over_1_5", "tta_2h_o15": "team_away_2h_over_1_5",
    "cs_1h_h": "cs_1h_h", "cs_1h_a": "cs_1h_a",
    "hsh_home_1h": "hsh_home_1h", "hsh_home_2h": "hsh_home_2h", "hsh_home_eq": "hsh_home_eq",
    "hsh_away_1h": "hsh_away_1h", "hsh_away_2h": "hsh_away_2h", "hsh_away_eq": "hsh_away_eq",
    # [2026-10-22 WP-1b] The allowed ids the table was still missing. Every one
    # of these is inside `allowed_markets.ids`, so `contract_market_type`
    # returning None for them would let the pre-ship audit quarantine a legal
    # pick as `unmapped_market` -- the same failure that removed two picks from
    # the 2026-10-22 board. Nine resolve to a row `contract/market_types.json`
    # already carries (the Under complements the two-way de-vig needs and the
    # 0.5/1.5 team ladders); the rest have no contract row at all, and their
    # name is the spelling the settlement grader already parses where it parses
    # one (`grading._team_line` for a team under, `_BH_RE` for
    # `bh_over05_yes`). `is_derived_contract_type` accepts the eight below that
    # the contract table does not carry, so the audit can still trace them.
    "btts_no": "btts_no",
    "ou_u15": "under15", "ou_u25": "under25", "ou_u2": "under20", "ou_u3": "under30",
    "tth_u05": "team_home_under05", "tth_u15": "team_home_under15",
    "tth_u25": "team_home_under25", "tth_u35": "team_home_under35",
    "tta_u05": "team_away_under05", "tta_u15": "team_away_under15",
    "tta_u25": "team_away_under25", "tta_u35": "team_away_under35",
    "bh_o05": "bh_over05_yes",
    "orh25_no": "home_or_over25_no", "ora25_no": "away_or_over25_no",
    "ord25_no": "draw_or_over25_no",
}


def _corner_contract_type(market_id: str) -> str | None:
    """§23 corner id -> contract type: ``cor_t_o{d}`` -> ``corners_over_{L}``,
    ``cor_h_o{d}`` -> ``corners_home_over_{L}``, ``cor_a_o{d}`` ->
    ``corners_away_over_{L}`` with ``{L}`` = the line with ``_`` for ``.``."""
    for pre, stem in (("cor_t_o", "corners_over"), ("cor_h_o", "corners_home_over"),
                      ("cor_a_o", "corners_away_over")):
        if market_id.startswith(pre):
            d = market_id[len(pre):]
            if d.isdigit():
                line = d[:-1] + "_" + d[-1:] if len(d) > 1 else d
                return f"{stem}_{line}"
    return None
_GB_TYPE = {("Goal Bounds", "3-5+"): "gb_match_3_5", ("Goal Bounds", "2-5+"): "gb_match_2_5",
            ("Goal Bounds", "1-5+"): "gb_match_1_5",
            ("Goal Bounds - Home", "1-3+"): "gb_home_1_3", ("Goal Bounds - Away", "1-3+"): "gb_away_1_3",
            ("Goal Bounds - Home", "2-3+"): "gb_home_2_3", ("Goal Bounds - Away", "2-3+"): "gb_away_2_3",
            ("Goal Bounds - Home", "3+"): "gb_home_3", ("Goal Bounds - Away", "3+"): "gb_away_3"}


# ── §23.13 count / specials families: the contract type is DERIVED ───────────
# [2026-10-22 WP-1b] The method names a count market ``<family>_<o|u><digits>``
# with the line's decimal point stripped (``cor_t_u95`` = corners total Under
# 9.5, ``sot_ou_o95`` = shots-on-target total Over 9.5), a team ladder
# ``<family>_team_<h|a>_<o|u><digits>``, a half ladder ``..._1h_...`` and a
# "most count" book ``<family>_1x2_<h|a|d>`` (``count_slip._stat_ids`` /
# ``_ou_cands`` build every one of them). The contract names the same market
# ``<stem>[_<home|away>]_{over|under}_<int>_<tenth>`` -- the spelling
# `corners_home_over_4_5` and the settlement grader (`grading._count_line`,
# which reads the ``over``/``under`` token and the ``_home_``/``_away_``
# qualifier) already use. So the type is DERIVED from the id, never listed per
# line: a hand table can only hold the lines somebody remembered to type.
#
# The 2026-10-22 board measured the cost of the hand table: `sot_ou_o95` and
# `cor_t_u95` both resolved to ``None``, so ``audit._row_findings`` quarantined
# both as ``unmapped_market`` and removed them from a five-pick board before the
# renderer ever saw them (.tmp/audit/a5-selfaudit.md §4.3).
#
# `allowed_markets.prefixes` (31 families) is the closed list this derivation
# must cover; `test_audit_gate.py` asserts that coverage one representative id
# per family rather than trusting this table.
#
# family -> (contract stem, team side). The stem carries the half scope as the
# ``fh_`` prefix the goal-half types already use, so a first-half count market
# settles on its OWN half count rather than the full-time one.
_COUNT_FAMILY = {
    "cor_t": ("corners", None), "cor_h": ("corners", "home"), "cor_a": ("corners", "away"),
    "cor_1h_t": ("fh_corners", None), "cor_1h_h": ("fh_corners", "home"),
    "cor_1h_a": ("fh_corners", "away"),
    "cards_ou": ("cards", None), "cards_team_h": ("cards", "home"), "cards_team_a": ("cards", "away"),
    "cards_1h_ou": ("fh_cards", None), "cards_1h_team_h": ("fh_cards", "home"),
    "cards_1h_team_a": ("fh_cards", "away"),
    "offsides_ou": ("offsides", None), "offsides_team_h": ("offsides", "home"),
    "offsides_team_a": ("offsides", "away"),
    "fouls_ou": ("fouls", None), "fouls_team_h": ("fouls", "home"), "fouls_team_a": ("fouls", "away"),
    "shots_ou": ("shots", None), "shots_team_h": ("shots", "home"), "shots_team_a": ("shots", "away"),
    "sot_ou": ("sot", None), "sot_team_h": ("sot", "home"), "sot_team_a": ("sot", "away"),
    "points_ou": ("booking_points", None),
}
#: family -> contract stem for the "most count" three-way books. The family is
#: the part BEFORE ``_1x2_`` (``cor_1x2_h`` -> ``cor``, ``cor_1h_1x2_h`` ->
#: ``cor_1h``), because the regex below strips ``_1x2_<side>`` itself.
_COUNT_X12_FAMILY = {"cor": "corners", "cor_1h": "fh_corners", "cards": "cards",
                     "offsides": "offsides", "fouls": "fouls", "shots": "shots",
                     "sot": "sot"}
#: ``<family>_<o|u><line digits>``; non-greedy so ``cards_ou_o25`` splits at the
#: last ``_o``/``_u`` before the digits, which is where the line starts.
_OU_ID = re.compile(r"^(?P<fam>[a-z0-9_]+?)_(?P<side>[ou])(?P<line>\d+)$")
_X12_ID = re.compile(r"^(?P<fam>[a-z0-9_]+?)_1x2_(?P<side>[had])$")
_HCP_ID = re.compile(r"^(?P<fam>cor_(?:1h_)?hcp)_(?P<sign>[mp])(?P<line>\d+)$")
_AH_ID = re.compile(r"^(?P<fam>ah_[ha])_(?P<line>[^_].*)$")


def _line_tokens(digits: str) -> str | None:
    """``95`` -> ``9_5``, ``125`` -> ``12_5``: the contract's dot-separated line.

    ``_count_line`` in the settlement grader parses exactly this spelling, so
    the derived type is settleable as well as traceable.
    """
    if len(digits) < 2 or not digits.isdigit():
        return None
    return f"{int(digits[:-1])}_{digits[-1]}"


def count_contract_type(market_id: str) -> str | None:
    """Contract type of a §23.13 count / specials market id, or None.

    Covers every count family in ``allowed_markets.prefixes`` (the corner Overs
    keep their own ``_corner_contract_type`` spelling, which this agrees with
    line for line).
    """
    mid = market_id or ""
    m = _OU_ID.match(mid)
    if m is not None:
        fam, line = _COUNT_FAMILY.get(m.group("fam")), _line_tokens(m.group("line"))
        if fam is not None and line is not None:
            stem, team = fam
            side = "over" if m.group("side") == "o" else "under"
            return f"{stem}{'_' + team if team else ''}_{side}_{line}"
    m = _X12_ID.match(mid)
    if m is not None:
        stem = _COUNT_X12_FAMILY.get(m.group("fam"))
        if stem:
            return f"{stem}_1x2_{m.group('side')}"
    m = _HCP_ID.match(mid)
    if m is not None:
        # Corner handicap: the id carries the line only (the side is the
        # selection), so the type records the market, not a side.
        stem = "fh_corners_hcp" if m.group("fam").startswith("cor_1h") else "corners_hcp"
        return f"{stem}_{'minus' if m.group('sign') == 'm' else 'plus'}{m.group('line')}"
    return None


def _ah_contract_type(market_id: str) -> str | None:
    """§4.3 AH ladder id (``ah_h_-0.5``) -> contract rung, or None.

    The live pipeline resolves an AH candidate from its ``cat`` / ``ah_side`` /
    ``ah_line``; this covers the bare id (the ladder key IS the line) through the
    one AH spelling table, ``market_map._ah_type``, so there is still exactly one
    spelling of ``ah_home_minus05`` in the engine.
    """
    m = _AH_ID.match(market_id or "")
    if m is None:
        return None
    key = m.group("line")
    if "," in key:                               # a split (quarter) feed key is not one rung
        return None
    try:
        line = float(key)
    except ValueError:
        return None
    from .market_map import _ah_type            # noqa: PLC0415 - one spelling table for AH
    return _ah_type("home" if m.group("fam") == "ah_h" else "away", line)


_COUNT_STEMS = frozenset({stem for stem, _ in _COUNT_FAMILY.values()}
                         | set(_COUNT_X12_FAMILY.values()))
_STEM_ALT = "|".join(sorted(_COUNT_STEMS, key=len, reverse=True))
_COUNT_TYPE_RE = re.compile(rf"^(?:{_STEM_ALT})(?:_home|_away)?_(?:over|under)_\d+_\d$")
_COUNT_X12_TYPE_RE = re.compile(rf"^(?:{_STEM_ALT})(?:_home|_away)?_1x2_[had]$")
_COUNT_HCP_TYPE_RE = re.compile(r"^(?:fh_corners|corners)_hcp_(?:minus|plus)\d+$")


def is_count_contract_type(market_type: str | None) -> bool:
    """True when `market_type` is a §23.13 count / specials type this module derives.

    ``contract/market_types.json`` enumerates the corner / shots / cards ladders
    line by line but has no row for the shots-on-target, offsides, fouls,
    booking-points, team or 1H count families -- and that file is GENERATED from
    ``packages/engine/src/marketsV3/marketTypes.ts``
    (``packages/engine/test/marketTypesContract.test.ts`` rewrites it and fails
    on any hand edit, and each new TS member needs a label/side/bucket/family
    entry there). So the closed grammar those families resolve to is stated
    HERE, next to the derivation that produces it, and ``audit.unmapped_market``
    accepts it.

    This is a grammar, not a wildcard: an arbitrary or missing market type still
    fails the audit's ``unmapped_market`` rule.
    """
    s = str(market_type or "")
    if not s:
        return False
    return bool(_COUNT_TYPE_RE.match(s) or _COUNT_X12_TYPE_RE.match(s)
                or _COUNT_HCP_TYPE_RE.match(s))


#: Contract-shaped types the engine derives that `contract/market_types.json`
#: does not enumerate: the extended team-under ladder (2.5 / 3.5 goals for one
#: side), the Both-Halves 0.5 ladder and the three "or Over - No" complements of
#: `allowed_markets.ids`. Named once, here, so the audit and the engine cannot
#: disagree about them.
EXTRA_DERIVED_TYPES = frozenset({
    "team_home_under25", "team_home_under35", "team_away_under25", "team_away_under35",
    "bh_over05_yes", "home_or_over25_no", "away_or_over25_no", "draw_or_over25_no",
})


def is_derived_contract_type(market_type: str | None) -> bool:
    """True when `market_type` is a type this engine derives but the contract
    table does not enumerate: a §23.13 count / specials type
    (``is_count_contract_type``) or one of ``EXTRA_DERIVED_TYPES``.

    Used by ``audit.unmapped_market``. NOT to be used for the Under ban: the
    team-under ladder IS a goals Under, while the count families are not, so
    that rule asks ``is_count_contract_type`` alone.
    """
    s = str(market_type or "")
    return bool(s) and (s in EXTRA_DERIVED_TYPES or is_count_contract_type(s))


# ── small helpers ────────────────────────────────────────────────────────────
def is_restricted(cat: str, side: str) -> bool:
    """§8.1: ANY params rule matches (category AND side patterns)."""
    return any(cp.search(cat or "") and sp.search(side or "") for cp, sp, _ in _RESTRICTED_RULES)


def _parse_utc(s: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _profile_cfg(profile: str) -> dict:
    if profile not in PROFILES:
        raise ValueError(f"unknown method profile {profile!r} (expected one of {PROFILES})")
    ref = profile == "reference"
    seven = (not ref) and bool(_P.get("seven"))
    return dict(
        profile=profile, reference=ref,
        seven=seven,
        league_mu_group=_REF["league_mu_group"] if ref else _P["families"]["league_mu_group"],
        context=not ref or bool(_REF["context_family"]),
        restricted_pivot=not ref or bool(_REF["restricted_pivot"]),
        rank_reference=ref and _REF["rank_key"] == "reference",
        supported_fill=not ref or bool(_REF["supported_fill"]),
        type_caps=not ref or bool(_REF["type_caps"]),
        team_name_senior=not ref or bool(_REF["team_name_senior_check"]),
        goal_rich_tokens=ref and _REF["goal_rich"] == "reference_tokens",
        # §16 switches: normative = on, reference = the 2026-10-09 behaviour.
        groups=not ref or bool(_REF["evidence_groups"]),
        recal="offsets" if ref and _REF["recalibration"] == "offsets" else "logit",
        devig=_REF["devig"] if ref else _P["devig"]["method"],
        coherent=bool(_REF["halves_coherent"]) if ref else bool(_P["halves"]["coherent"]),
        benter=not ref or bool(_REF["benter"]),
        ev_gate=not ref or bool(_REF["ev_gate"]),
        h2h_fix=not ref or bool(_REF["h2h_fix"]),
        # §2.4 (owner 2026-10-14): normative analyses from played>=1 (the
        # played<5 gate is removed); the reference profile pins 5 so the
        # 2026-10-09 replay stays bit-for-bit.
        season_min=int(_REF["season_games_min"]) if ref else int(_P["minimums"]["season_games_min"]),
        # §23.10 (2026-10-15.2, D1): live, a missing/thin Season table is not
        # applicable (the fixture is analysed on its other groups); only Recent5
        # is required. Reference keeps Season required.
        season_required=True if ref else bool(_P["minimums"].get("season_required", True)),
        # §23.10 (D4) data hygiene (live only).
        recent_max_age=(None if ref or _HYG.get("recent_max_age_days") is None
                        else int(_HYG["recent_max_age_days"])),
        block_entity=(not ref) and bool(_HYG.get("block_entity_mismatch")),
        entity_rule=None if ref else _HYG.get("entity_mismatch_rule"),
        # §23.10 (owner 2026-10-15, D3 amended): EV pick-gate probability source.
        ev_gate_source=None if ref else str(_BENTER.get("ev_gate_source") or "c"),
        # §23.11 D2: "auto" reads c only once the owner has approved the flip.
        ev_gate_flip_approved=(not ref) and bool(_BENTER.get("ev_gate_flip_approved")),
        # §23.14a (2026-10-18): automatic evidence-based flip + emergency override (live only).
        ev_gate_flip_mode="off" if ref else str(_BENTER.get("ev_gate_flip_mode") or "auto"),
        ev_gate_flip_auto=None if ref else _BENTER.get("ev_gate_flip_auto"),
        # §17 switches: p_val shrunk toward the market, the §17.2 class of an AH
        # rung, the §17.3 slip caps + slips_meta (normative only; reference
        # unchanged).
        shrink=not ref or bool(_REF["shrink_to_market"]),
        # [2026-10-23 owner ruling] AH rungs keep the class they were scored
        # with (R) instead of being forced into A. An AH rung is priced from the
        # goal-difference model and then calibrated with the class-R mapping
        # (`market_scorer` stamps `cls="R"`), so stamping A contradicted the
        # calibration it had just received and welded it to `w_cap_ah` 0.10 for
        # good: `method_state.n_by_class` has no A bucket, so no fit could ever
        # lift it. Live reads `shrink.ah_class`; the reference replay keeps
        # `reference_profile.ah_class` (already false).
        ah_class=(bool(_REF["ah_class"]) if ref else bool(_SHRINK.get("ah_class", False))),
        slips17=not ref,
        # §23 (2026-10-15.1): the live profile is ``P.seven``; the pre-2026-10-15
        # switches (caps.goal_markets_uncapped, slips.eleven / twelve, dc12) are
        # retired from the contract, so outside the reference profile they are off
        # and the reference profile reads only ``reference_profile.*``.
        goal_uncapped=False,
        # §18 switches: the eleven booking slips (replacing the five) and the DC12 screen / Draw group.
        eleven=ref and bool(_REF["eleven_slips"]) and not seven,
        dc12=ref and bool(_REF["dc12"]) and not seven,
        # §20 / §23: corner scoring is on for the seven profile; reference = no corners slip.
        corners_slip=seven or (ref and bool(_REF.get("corners_slip"))),
        # §19 switches (normative = params; reference = the 2026-10-09 behaviour).
        identity_votes=bool(_REF["identity_votes"]) if ref else _P["recalibration"].get("interim_source") == "identity",
        ev_gate_picks=bool(_REF["ev_gate_picks"]) if ref else bool(_BENTER.get("ev_gate_picks", True)),
        strength_gap=bool(_REF["strength_gap"]) if ref else True,
        odds_floor_goalrich_over=ref and bool(_REF["odds_floor_goalrich_over"]) and not seven,
        km_lowest_odds=(bool(_REF["km_lowest_odds"]) if ref else True) and not seven,
        kf_market_chance=(bool(_REF["kf_market_chance"]) if ref else True) and not seven,
        pick_edge_on_vote=bool(_REF["pick_edge_on_vote"]) if ref else _G.get("pick_edge_on") == "p_vote",
        display_only=(frozenset() if ref and _REF["context_votes"]
                      else frozenset(_EG["display_only_families"])),
    )


# ── §16.9 learned state ──────────────────────────────────────────────────────
def load_method_state(path: Path | str | None = None) -> tuple[dict | None, str | None]:
    """``(state, sha256)`` of ``contract/method_state.json``; ``(None, None)``
    when the file is absent (interim behaviour). An unreadable / non-object
    file still stamps its sha (so the verifier sees what was on disk) but is
    used as no state."""
    pth = Path(path) if path is not None else METHOD_STATE_PATH
    try:
        raw = pth.read_bytes()
    except OSError:
        return None, None
    sha = hashlib.sha256(raw).hexdigest()
    try:
        state = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, sha
    return (state if isinstance(state, dict) else None), sha


def benter_params(state: dict | None) -> dict:
    """§16.6 (alpha, beta): fitted values when ``n >= benter.outcomes_min_n``, else the defaults."""
    b = (state or {}).get("benter") or {}
    if (isinstance(b, dict) and b.get("alpha") is not None and b.get("beta") is not None
            and (b.get("n") or 0) >= _BENTER["outcomes_min_n"]):
        return dict(alpha=float(b["alpha"]), beta=float(b["beta"]), source="outcomes", n=int(b["n"]))
    return dict(alpha=_BENTER["alpha_default"], beta=_BENTER["beta_default"], source="default",
                n=int(b.get("n") or 0) if isinstance(b, dict) else 0)


def h2h_dropped(state: dict | None) -> bool:
    """§16.8 auto-drop: H2H Brier skill <= threshold over >= skill_min_n settled."""
    h = (state or {}).get("h2h") or {}
    if not isinstance(h, dict) or h.get("brier_skill") is None:
        return False
    return ((h.get("n") or 0) >= _P["h2h"]["skill_min_n"]
            and h["brier_skill"] <= _P["h2h"]["drop_if_brier_skill_le"])


def shrink_weights(state: dict | None) -> dict:
    """§17.2 ``{k: {w_used, source, n}}`` for every class in ``shrink.classes``.

    Interim: ``w_cap_ah`` for class A, else ``w_cap_default``. Learned
    (``method_state.shrink[k] = {w, se, n}`` with ``n >= shrink.outcomes_min_n``):
    ``w_fit = clamp(w, 0, 1)``; the cap is lifted (``w_used = w_fit``) only when
    ``w - 1.96 se > 0``, else ``w_used = min(w_fit, cap_k)``. A fit without
    ``se`` never lifts the cap."""
    fitted = (state or {}).get("shrink") or {}
    out = {}
    for k in _SHRINK["classes"]:
        cap = _SHRINK["w_cap_ah"] if k == "A" else _SHRINK["w_cap_default"]
        f = fitted.get(k) if isinstance(fitted, dict) else None
        f = f if isinstance(f, dict) else {}
        n = int(f.get("n") or 0)
        if f.get("w") is not None and n >= _SHRINK["outcomes_min_n"]:
            w = float(f["w"])
            w_fit = min(1.0, max(0.0, w))
            se = f.get("se")
            lifted = se is not None and w - 1.96 * float(se) > 0
            out[k] = dict(w_used=w_fit if lifted else min(w_fit, cap), source="outcomes", n=n)
        else:
            out[k] = dict(w_used=cap, source="interim", n=n)
    return out


def shrink_class(c: dict, ah_class: bool = True) -> str:
    """§17.2 value-path class: every Asian Handicap rung is class A when
    ``ah_class`` is on; every other candidate keeps its §16.4 recalibration
    class (R / G / H / C).

    [2026-10-23 owner ruling] The live profile now sets ``ah_class`` false
    (``contract/method_params.json → shrink.ah_class``), so a live AH rung
    keeps its R class: it was calibrated as R, and A is the bucket for a number
    that reached the value path WITHOUT a calibrated mapping. The helper keeps
    the override for the legacy/reference path and for the day a market really
    arrives uncalibrated."""
    return "A" if ah_class and c.get("cat") == "Asian Handicap" else c["recal_class"]


def benter_c(p: float, f: float, alpha: float, beta: float) -> float:
    """§16.6 gate probability ``c = p^a f^b / (p^a f^b + (1-p)^a (1-f)^b)``."""
    num_ = p ** alpha * f ** beta
    den = num_ + (1 - p) ** alpha * (1 - f) ** beta
    return num_ / den if den > 0 else 0.0


#: [R8] The closed vocabulary a board row's MarketType must appear in. Read
#: once: `contract/market_types.json` is the same file the TS pricer mirrors and
#: `contract/slate.schema.json` validates against, so a type outside this set
#: cannot be priced, labelled or settled. An unreadable file yields an empty set,
#: which drops every candidate — the loud failure, not a silent unwatched board.
try:
    from .contract import load_market_types as _load_market_types
    from .contract import is_under_market as _is_under_market
    _KNOWN_TYPES = frozenset(_load_market_types())
except Exception:  # noqa: BLE001 - fail closed, never half-open
    _KNOWN_TYPES = frozenset()
    _is_under_market = lambda _t: False  # noqa: E731 - guard is inert without the table


def family_of_under(t: str | None) -> str:
    """Family of one banned Under type, DERIVED from its own tokens.

    Never a list of lines: a hand table can only hold the lines somebody
    remembered to type (the defect ``_COUNT_FAMILY`` was fixed for). The
    precedence is quantity first, scope second — the same order
    ``tools/settlement/families.py::family_of`` uses, so the two
    readings bucket a leg the same way:

    * ``corners_*`` / ``fh_corners_*``                   -> ``corners``
    * ``cards_*`` / ``fh_cards_*``                       -> ``cards``
    * a half window (``fh_``/``sh_``/``bh_``/``1h_``/``2h_``/``hsh_``/
      ``wbh_``)                                          -> ``halves``
      (`bh_under15_yes` is a both-halves goals line: the window is what
      it claims, so it is a halves leg, not a full-time goals total)
    * ``team_home_*`` / ``team_away_*``                  -> ``team_totals``
    * ``under*`` / ``over*`` / ``*_or_under*`` / ``*_or_over*`` -> ``goals``
    * anything else (`shots_under_*`/`sot_*`/an unnamed type) -> ``other``

    [2026-10-24 Phase 2.1 audit artefact] Promoted from a nested helper of
    :func:`apply_boundary_guards` to module level, unchanged, so
    ``under_audit.family_of`` can IMPORT the one precedence rule instead of
    restating it: the census split (what got banned) and the audit records
    (what was priced) have to bucket a leg identically or Phase 2.2 would
    diagnose a family the counters never counted. Zero behaviour change — the
    body is the same object either way.
    """
    b = (t or "").strip().lower()
    if "corners" in b:
        return "corners"
    if "cards" in b:
        return "cards"
    if (b.startswith(("fh_", "sh_", "bh_", "1h_", "2h_", "hsh_", "wbh_"))
            or "_1h_" in b or "_2h_" in b):
        return "halves"
    if b.startswith(("team_home_", "team_away_", "team_")):
        return "team_totals"
    if b.startswith(("over", "under")) or "_or_under" in b or "_or_over" in b:
        return "goals"
    return "other"


def apply_boundary_guards(rec: dict, census: dict) -> None:
    """Drop candidates the contract cannot carry, ONCE, before any pick is made.

    [2026-10-22 audit R8/R9] These two rules are candidate *eligibility*, not a
    per-pass decoration, and the distinction is not cosmetic: `run_method`
    settles every fixture twice (a provisional pass feeds the analyst hook, then
    the real pass). Filtering inside `_settle` meant the analyst reviewed the
    provisional picks — including markets the contract refuses — while the board
    was decided from a different candidate list, so a VETO on the eventual board
    leg could not reach it. Measured: `test_analyst_stub_veto_recomputes_board`
    failed because the vetoed fixture's board leg was never in the review.

    R8 also stops the whole card dying: `contract/slate.schema.json` +
    `contractViolations` judge the slate as a unit, so one unmapped marketType
    or one banned Under leg costs every row. R9 covers owner rule 2 for the
    derived count families (Under 3.5 / 4.5 excepted). Both read the same
    `contract/market_types.json` the TS validator reads.
    """
    cands = rec.get("_cands") or []
    kept, unmapped = RC.unmapped_guard(cands, contract_market_type, _KNOWN_TYPES)
    kept, under = RC.under_leg_guard(kept, contract_market_type, _is_under_market)
    if not (unmapped or under):
        return
    rec["_cands"] = kept
    rec.setdefault("_low", []).extend(unmapped + under)
    if unmapped:
        census["unmapped_market"] += len(unmapped)
        for _u in unmapped:
            _t = str(_u.get("unmapped_type") or "(no type)")
            census["unmapped_types"][_t] = census["unmapped_types"].get(_t, 0) + 1
    if under:
        # [Phase 2.1 — under census, instrumentation only] The single
        # `under_leg_banned` total hid WHICH rule deleted what: the 2026-10-23
        # audit measured 2,162 banned Under legs/day split goals 1,258 ·
        # team totals 774 · halves 598 · corners 120 · cards 10, each dropped by
        # a different gate. The split below is ADDITIVE — `under_leg_banned` and
        # `under_leg_types` keep their exact values, so every existing reader
        # (`report.py`, `recommendations.carry_guard_counts`, the slate) is
        # unaffected and nothing about the kept/dropped lists moves.
        #
        # The bucketing itself lives in `family_of_under` (module level, imported
        # by `under_audit`), not in a closure: one precedence rule, two readers.
        by_family = census.get("under_leg_banned_by_family")
        if not isinstance(by_family, dict):
            # Created here with all six families at zero (a zero family is a
            # fact, not an omission), so a census that predates the split still
            # prints the full picture.
            by_family = {f: 0 for f in ("goals", "team_totals", "halves", "corners",
                                        "cards", "other")}
            census["under_leg_banned_by_family"] = by_family
        census["under_leg_banned"] += len(under)
        for _u in under:
            _t = str(_u.get("under_leg") or "(no type)")
            census["under_leg_types"][_t] = census["under_leg_types"].get(_t, 0) + 1
            _fam = family_of_under(_t)
            by_family[_fam] = by_family.get(_fam, 0) + 1


def contract_market_type(c: dict) -> str | None:
    """Contract type of the market actually booked (``book_as``), or None.

    [2026-10-22 WP-1b] Order matters: the id-shaped derivations run first
    (``_corner_contract_type`` for the corner Overs, ``count_contract_type`` for
    every §23.13 count / specials family, ``_ah_contract_type`` for a bare AH
    ladder id), then the Goal Bounds twins, then the AH rung from the
    candidate's own side/line, and only then the static 67-entry
    ``CONTRACT_TYPE`` table -- which is what returned ``None`` for
    ``sot_ou_o95`` / ``cor_t_u95`` on the 2026-10-22 board.
    """
    mid = c.get("market_id") or ""
    for derive in (_corner_contract_type, count_contract_type, _ah_contract_type):
        derived = derive(mid)
        if derived:
            return derived
    b = c.get("book_as") or {}
    gb = _GB_TYPE.get((b.get("market_name"), b.get("selection_desc")))
    if gb:
        return gb
    if c.get("cat") == "Asian Handicap":
        from .market_map import _ah_type          # noqa: PLC0415 - one spelling table for AH
        return _ah_type(c["ah_side"], c["ah_line"])
    return CONTRACT_TYPE.get(c.get("market_id"))


# ── §7 votes and gates (+ §16.3 evidence groups, §16.6 EV gate) ──────────────
def votes(c: dict, groups: bool = False) -> None:
    """Green / opposing per family (§7.1) over the applicable (non-display)
    families; with ``groups`` (§16.3) also the per-group votes."""
    f = c["fair"]
    app = c.get("app", list(c["per"]))
    c["applicable"] = list(app)
    c["green"] = [k for k in app if c["per"][k] >= f + _FL["green_margin"]]
    c["opposing"] = [k for k in app if c["per"][k] <= f - _FL["oppose_margin"]]
    c["share"] = len(c["green"]) / len(c["applicable"]) if c["applicable"] else 0.0
    if groups:
        gv = group_votes(c["applicable"], c["green"], c["opposing"])
        c["groups"] = gv
        c["green_groups"] = [k for k, v in gv.items() if v == "green"]
        c["opposing_groups"] = [k for k, v in gv.items() if v == "opposing"]
        c["group_share"] = len(c["green_groups"]) / len(gv) if gv else 0.0


def _add_draw_group(c: dict) -> None:
    """§18.5 evidence group "Draw" on a full-time DC12 candidate carrying a ``dc12_screen``."""
    gv = c["groups"]
    gv["Draw"] = DS.draw_vote(c["dc12_screen"])
    c["green_groups"] = [k for k, v in gv.items() if v == "green"]
    c["opposing_groups"] = [k for k, v in gv.items() if v == "opposing"]
    c["group_share"] = len(c["green_groups"]) / len(gv)


def group_votes(applicable: Iterable[str], green: Iterable[str], opposing: Iterable[str]) -> dict:
    """§16.3 ``{group: "green"|"opposing"|"neutral"}`` for the applicable groups
    (a group is applicable when any member family is). GREEN iff every
    applicable member is green; OPPOSING iff any applicable member opposes."""
    app, grn, opp = set(applicable), set(green), set(opposing)
    out = {}
    for name, members in GROUPS:
        m = [k for k in members if k in app]
        if not m:
            continue
        out[name] = ("opposing" if any(k in opp for k in m) else
                     "green" if all(k in grn for k in m) else "neutral")
    return out


def counts(c: dict) -> tuple[int, int, int, float]:
    """``(green, applicable, opposing, share)`` at the voting level in force:
    evidence groups (§16.3) when the candidate carries them, else families."""
    if "groups" in c:
        return len(c["green_groups"]), len(c["groups"]), len(c["opposing_groups"]), c["group_share"]
    return len(c["green"]), len(c["applicable"]), len(c["opposing"]), c["share"]


def gate_flags(c: dict) -> dict:
    edge, p = c["edge"], c["p"]                  # value: p_val under §17.1 (= p_vote otherwise)
    if c.get("gate_on") == "p_vote":             # §19.7: edge (= p_vote - fair) and floor on p_vote
        p = c["p_vote"]
    # §23.10 (2026-10-15.2): the pick gate reads ``ev_pick`` (EV on the source in force,
    # ``ev_gate_source``: p_vote until a fitted Benter calibration, then c) when present.
    evg = c["ev_pick"] if "ev_pick" in c else c.get("ev_gate")
    # §19.3: ``ev_gate_applies`` False (normative, benter.ev_gate_picks = false) -> c / ev_gate are
    # computed and shown but are no pass/fail test for picks or slips.
    return dict(edge=edge >= _G["edge_min"], veto=abs(c.get("edge_vote", edge)) <= _G["veto_abs_gap"],
                p=p >= _G["p_min"],
                ev=evg is None or not c.get("ev_gate_applies", True) or evg >= _G["ev_min"])


def _flags_strong(c: dict) -> bool:
    g, a, o, _ = counts(c)
    if "groups" in c:
        alt = g >= _EG["strong_alt_min_groups"] and (g == a or not _EG["strong_alt_requires_all_applicable_green"])
        return o <= _EG["strong_max_opposing"] and (g >= _EG["strong_min_groups"] or alt)
    return g >= _G["strong_min_flags"] and o <= _G["strong_max_opposing"]


def _flags_supported(c: dict) -> bool:
    """SUPPORTED flags. §23.10 (2026-10-15.2, D2) evidence groups: >=
    ``gates.supported_min_green`` green groups, 0 opposing, neutral groups
    allowed. Family level (reference profile): all applicable green, 0 opposing."""
    g, a, o, _ = counts(c)
    if "groups" in c:
        return (a >= _EG["supported_min_applicable"] and o == 0
                and g >= int(_G.get("supported_min_green", _EG["supported_min_applicable"])))
    return a >= _G["supported_min_applicable"] and g == a and o == 0


# ── intel (§4.5 of docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md) ──
# One exclusion and one downgrade. The *existing* one-pick-per-fixture rule then
# re-aims the fixture on its own, which is why "MODIFY to another market" needs no
# new pivot and no new selector (R1). Intel may only REMOVE a leg or re-rank one:
# it never touches p, fair, EV or stake (R5, R10), and a missing/short block is the
# same thing as no block — `None`, never 50 (§4.3).

def _intel_cfg() -> dict:
    """The ``intel`` contract block, read at CALL time so a params reload or a test
    monkeypatch of ``_P`` is visible without re-importing the module."""
    return _P.get("intel") or {}


def _intel_gate_on() -> bool:
    """§4.5: the veto is only live when the owner has flipped ``intel.gate``."""
    ic = _intel_cfg()
    return bool(ic.get("enabled")) and str(ic.get("gate") or "off") == "on"


def _intel_rank_on() -> bool:
    """§7 Phase 3: ``intel.rank = tiebreak`` appends support to ``k_f``."""
    ic = _intel_cfg()
    return bool(ic.get("enabled")) and str(ic.get("rank") or "off") == "tiebreak"


def _ic():
    """The ``intel_contract`` module, or ``None`` when it is not importable.

    One accessor, imported lazily, so this module (a) keeps importing on its own
    in script mode and (b) can be unit-tested with a stub contract.
    """
    try:
        from . import intel_contract as IC
        return IC
    except Exception:                                    # noqa: BLE001 - partial tree / script mode
        try:
            import intel_contract as IC                  # type: ignore[no-redef]
            return IC
        except Exception:                                # noqa: BLE001
            return None


def intel_block_of(rec: dict | None):
    """The parsed ``intel`` block for a record, or ``None``.

    Never raises: a malformed block, a missing module and an absent key all
    resolve to ``None``, because a raise here would turn a data outage into a
    board outage.
    """
    raw = (rec or {}).get("intel")
    if raw is None:
        raw = ((rec or {}).get("fixture") or {}).get("intel")
    if not isinstance(raw, dict):
        return None
    IC = _ic()
    if IC is None:
        return None
    try:
        return IC.parse_intel({"intel": raw})
    except Exception:                                    # noqa: BLE001
        return None


def _live_intel(raw, now):
    """§5.2: a block past its own TTL never enters the run.

    Staleness is decided ONCE, here, at the single point where a block enters the
    engine, from the **run's own clock** — not per consumer, and never from
    ``datetime.now()``, so two runs over the same slate agree about the same block.

    Why it matters: the plan names this the worst imaginable failure of the feature
    ("a yesterday's-lineup veto"), so a stale block is dropped outright rather than
    carried with a ``stale`` flag that some consumer might forget to read. Fail-open:
    an unreadable age, a missing contract module or an unparseable timestamp keeps the
    block, because an unmeasurable age is not evidence of decay (``is_stale``).
    """
    if not isinstance(raw, dict):
        return None
    IC = _ic()
    if IC is None:
        return raw
    try:
        checker = getattr(IC, "is_stale", None)
        block = IC.parse_intel({"intel": raw})
        if block is not None and checker is not None and checker(block, now):
            return None
    except Exception:                                    # noqa: BLE001 - never fail the run
        return raw
    return raw


def _intel_record_block(raw, now):
    """§7: nothing intel-shaped rides the record while the master flag is down.

    The raw block is third-party (and partly LLM-authored) text. Attaching it with the
    flags off would copy it into the delivered ``method_<date>.json`` — unvalidated by
    ``validate_intel``, unbounded in size — and is enough to make a same-date rerun
    archive the previous artifact and stamp ``supersedes`` on the replacement. Evidence
    the engine is required to ignore must not change the artifact it ships.
    """
    if not _intel_cfg().get("enabled"):
        return None
    return _live_intel(raw, now)


def _stamp_intel(rec: dict | None, cands: list[dict] | None) -> None:
    """Stamp ``intelSupport`` / ``intelContradicted`` / ``intelWeak`` on the pool.

    The single authority for the selection layer. ``candidates.build_fixture``
    stamps the *report* path; ``run_method`` scores through ``market_scorer``, so
    the board would otherwise never see a support value.

    Fail-open by construction: no block, a partial block, or a market the
    alignment does not speak to leaves the candidate exactly as it was.
    """
    ic = _intel_cfg()
    if not cands or not ic.get("enabled"):
        return
    blk = intel_block_of(rec)
    if blk is None or not blk.is_complete:               # §4.5 row 6: nothing happens
        return
    IC = _ic()
    if IC is None:
        return
    # [§4.5] `intelExcluded` is DERIVED within one decision pass, never evidence: the
    # rule re-derives it from the block every time it runs. It has to be cleared here
    # because `run_method` runs the choice more than once (the analyst's rebuild pass),
    # and a mark left over from pass 1 made pass 2 read the already-switched market as
    # "not contradicted, support unknown" — the recorded verdict then said KEEP while
    # `intelVerdictSource` still said INTEL_SWITCH and `intelTo` still named the target.
    # Measured 2026-10-26 (12 switch fixtures on one slate, all labelled KEEP).
    for c in cands:
        c.pop("intelExcluded", None)
    gate = _intel_gate_on()
    smin = float(ic.get("support_min", 60))
    for c in cands:
        mid = c.get("market_id")
        sup = IC.support_of(blk, mid)
        # §4.3: never impute a neutral 50 — an unknown market stays unknown. The keys
        # are written ONLY when the alignment speaks to the market, mirroring
        # `candidates._attach_intel`: an absent entry means unknown, and `intelSupport:
        # None` on a candidate would be a value the rank key and every report consumer
        # then has to interpret.
        if sup is not None:
            c["intelSupport"] = sup
        if IC.contradicted_of(blk, mid):
            c["intelContradicted"] = True
        c["intelAlignment"] = IC.alignment_status(blk, mid)
        if gate and sup is not None:
            c["intelWeak"] = bool(sup < smin and not IC.contradicted_of(blk, mid))


def _intel_veto(res: dict, detail: str) -> dict:
    """§4.5 row 5: the fixture goes to NO BET, and says so in its own words.

    ``closest`` rides along untouched so the report can still show what was refused —
    a veto without an explanation is indistinguishable from a crash.
    """
    out = dict(res)
    out.update(pick=None, tier=None, pivot=None, reason="INTEL_CONTRADICTION",
               detail=detail, intelVerdict="VETO",
               intelVerdictSource="INTEL_CONTRADICTION")
    return out


def _intel_price(cands: list[dict] | None, blk: "object | None", pick_mid: object) -> dict | None:
    """[§4.5 / I7] The shipped pick's price beside the best-supported market's price.

    Phase 5 asks the report to show the price comparison against the top-supported
    market. It is computed HERE, where the numbers are: the candidate pool carries
    both the market ids the alignment speaks in and the decimal odds. The report only
    formats what this returns — a renderer that re-derived it from labels would be
    guessing which priced row is which market.

    Nothing is imputed: a market with no support entry cannot be "the top-supported"
    market, and a pick with no support entry leaves the comparison out entirely
    rather than comparing against a made-up zero.
    """
    IC = _ic()
    if IC is None or not cands or pick_mid is None:
        return None
    pick = next((c for c in cands if c.get("market_id") == pick_mid), None)
    if pick is None:
        return None
    best: dict | None = None
    for c in cands:
        sup = IC.support_of(blk, c.get("market_id"))
        if sup is None:
            continue
        if best is None or sup > best["support"]:
            best = {"market": c.get("market_id"), "label": c.get("label") or c.get("market_type"),
                    "support": sup, "odds": c.get("odds")}
    if best is None:
        return None
    out = {
        "pick": {"market": pick_mid, "label": pick.get("label") or pick.get("market_type"),
                 "odds": pick.get("odds")},
        "topSupported": best,
    }
    # Implied probability in pp — arithmetic on two prices, not a model output.
    try:
        pick_odds, top_odds = float(pick["odds"]), float(best["odds"])
        if pick_odds > 0 and top_odds > 0:
            out["impliedPp"] = {
                "pick": round(100.0 / pick_odds, 2),
                "topSupported": round(100.0 / top_odds, 2),
                "delta": round(100.0 / pick_odds - 100.0 / top_odds, 2),
            }
    except (KeyError, TypeError, ValueError):
        pass
    return out


def _intel_rule(rec: dict | None, res: dict, cands: list[dict] | None,
                cfg: dict, labels: dict | None = None) -> dict:
    """§4.5 rows 1-6, applied to the pick the existing rule already made.

    The re-aim is **not** a second selector: it is the same ``_choose_seven`` run once
    more with the pick's market marked ``intelExcluded``, which is exactly "exclude the
    contradicted market and the existing one-pick rule books the alternative" (§4.5).

    Row 4 needs the delta test, so a contradicted market is excluded only when some
    other market *clears* ``support(pick) + switch_delta``. When none does, row 5 vetoes
    the fixture instead: booking the next-best market whatever its support is a looser
    rule than the plan's, and the difference is exactly the case this rule exists for.
    The loop is bounded by the pool — each pass excludes one market permanently, so an
    alternative that is itself contradicted re-enters the rule instead of being booked
    behind it.
    """
    out = _intel_rule_inner(rec, res, cands, cfg, labels)
    # [§7 Phase 5] The price comparison rides the same decision it describes — and the
    # same switch: with `intel.enabled` down there is no verdict, so there is nothing
    # for a price to describe, and the result must keep every key it had.
    if not _intel_cfg().get("enabled"):
        return out
    blk = intel_block_of(rec)
    pick = out.get("pick")
    price = None
    if blk is not None and pick is not None:
        price = _intel_price(cands, blk, pick.get("market_id"))
    if price is not None:
        out["intelPrice"] = price
    return out


def _intel_rule_inner(rec: dict | None, res: dict, cands: list[dict] | None,
                      cfg: dict, labels: dict | None = None) -> dict:
    ic = _intel_cfg()
    if not res or not ic.get("enabled"):
        return res
    blk = intel_block_of(rec)
    if blk is None or not blk.is_complete:
        res.setdefault("intelVerdict", "KEEP")
        res["intelVerdictSource"] = "INTEL_PARTIAL"
        return res
    IC = _ic()
    if IC is None:
        return res
    if not _intel_gate_on():
        # Phase 2/3: the evidence is published, no decision is taken. Naming a verdict
        # here would claim an act the engine did not perform.
        res.setdefault("intelVerdict", "KEEP")
        res["intelVerdictSource"] = None
        return res
    smin = float(ic.get("support_min", 60))
    delta = float(ic.get("switch_delta", 10))
    lab = labels if labels is not None else ((rec or {}).get("labels") or {})
    switched = False
    for _ in range(len(cands or ()) + 1):
        pick = res.get("pick")
        if not pick:
            return res if not switched else _intel_veto(res, "intel: every market was excluded")
        mid = pick.get("market_id")
        sup = IC.support_of(blk, mid)
        if not IC.contradicted_of(blk, mid):
            if switched:                                 # row 4 landed on this market
                # Precedence: the switch is the decision that moved the market, so it
                # is the verdict even when the new market is itself below support_min —
                # that weaker reading still acts (the tier stays SUPPORTED, because
                # `intelWeak` was stamped), it just does not rename the outcome.
                verdict, source, to = "SWITCH", "INTEL_SWITCH", pick.get("type_key")
            elif sup is None:                            # row 1: fail-open, logged
                verdict, source, to = "KEEP", "INTEL_NA", None
            elif sup < smin:                             # row 3: downgrade, never veto
                verdict, source, to = "DOWNGRADE", "INTEL_WEAK", None
            else:                                        # row 2: the pick stands
                verdict, source, to = "KEEP", None, None
            res["intelVerdict"], res["intelVerdictSource"] = verdict, source
            if to:
                res["intelTo"] = to
            return res
        alts = []
        for c in cands or ():
            if c is pick or c.get("intelExcluded") or c.get("intelContradicted"):
                continue
            if not is_eligible(c, rec or {}):
                continue
            sup_alt = IC.support_of(blk, c.get("market_id"))
            if sup is not None and sup_alt is not None and sup_alt >= sup + delta:
                alts.append(c)
        if not alts:                                     # row 5: nothing clears
            return _intel_veto(res, f"{mid} contradicted (support {sup}), no market "
                                    f"clears +{delta:g} over it")
        pick["intelExcluded"] = True
        switched = True
        res = _choose_seven(cands or [], cfg, lab, rec)
    return _intel_veto(res, "intel: exclusion did not converge")


def is_strong(c: dict) -> bool:
    # §4.5 row 3: a weak-but-not-contradicted market is DOWNGRADEd, never vetoed.
    # Forcing this predicate false is the whole downgrade: `is_supported` already
    # reads `not is_strong(c)`, and `_tier_rank_of` follows, so the existing
    # STRONG→SUPPORTED fallback in `choose` does the work.
    if c.get("intelWeak"):
        return False
    g = gate_flags(c)
    return _flags_strong(c) and g["edge"] and g["veto"] and g["p"] and g["ev"]


def is_supported(c: dict) -> bool:
    g = gate_flags(c)
    return not is_strong(c) and _flags_supported(c) and g["edge"] and g["veto"] and g["p"] and g["ev"]


def _is_corner_id(market_id: str | None) -> bool:
    return bool(market_id) and any(market_id.startswith(p) for p in _AM.get("corner_prefixes", ()))


def _is_allowed_id(market_id: str | None) -> bool:
    """True for an explicit ``allowed_markets.ids`` entry or an admitted
    dynamic prefix (AH ladder rungs, count markets, team unders, etc.)."""
    if not market_id:
        return False
    if market_id in set(_AM.get("ids", ())):
        return True
    return any(market_id.startswith(p) for p in (_AM.get("prefixes") or ()) if p)


def is_eligible(c: dict, rec: dict | None) -> bool:
    """§23 (2026-10-15.1, §7.1) the single eligible-leg definition for the
    board and every slip. ALL must hold:

    1. market_id in allowed_markets.ids, an allowed prefix, or a corner prefix;
    2. odds > 1.0, fair > 0 (kickoff is gated once at the record level);
    3. floor_ok (the A2 pick-time floor);
    4. |g| <= veto_abs_gap, g >= edge_min, p_vote >= p_min (g = edge_vote);
    5. STRONG or SUPPORTED with 0 opposing;
    6. goal ids: sop_ok and team_gate_ok; corner ids: game_state_ok (and selectable);
    7. direction_ok (§6.3);
    8. analyst action != VETO.
    """
    rec = rec or {}
    mid = c.get("market_id")
    if c.get("track") == "shadow":
        return False
    if not MS.market_is_live(mid):
        return False
    corner = _is_corner_id(mid)
    if not corner and not _is_allowed_id(mid):
        return False
    if c.get("restricted"):
        return False
    if not ((c.get("odds") or 0) > 1.0 and (c.get("fair") or 0) > 0):
        return False
    if c.get("selectable") is False:
        return False
    if c.get("floor_ok") is False:
        return False
    g = c.get("edge_vote", c.get("edge"))
    pv = c.get("p_vote", c.get("p"))
    if g is None or pv is None:
        return False
    if abs(g) > _G["veto_abs_gap"] or g < _G["edge_min"] or pv < _G["p_min"]:
        return False
    if not (is_strong(c) or is_supported(c)):
        return False
    if corner:
        if c.get("game_state_ok") is False:
            return False
    else:
        if c.get("sop_ok") is False:
            return False
        if c.get("team_gate_ok") is False:
            return False
    if c.get("direction_ok") is False:
        return False
    if (c.get("analyst") or {}).get("action") == "VETO":
        return False
    # [intel §4.5 rows 4-5] The pick's market, marked by `_intel_rule` once it has
    # proved that another market clears `support(pick) + switch_delta`. The mark lives
    # on the candidate rather than in a set so the re-choose sees it through the same
    # `is_eligible` every other exclusion goes through — and only `intel.gate = on` can
    # ever set it.
    if c.get("intelExcluded"):
        return False
    # [intel §4.5 row 5] A fixture the rule VETOED has no bookable market, but its
    # candidate pool is kept on the record (the report and the audit still have to show
    # what was refused). Without this line `directive_slips.build_slip` slotted an
    # eligible market from a pick-less fixture into TOP39 and `select_board` died on
    # `rec["pick"]["tier"]` — measured 2026-10-26 by `measure_intel_shadow.py` across
    # four slates with `gate` shadowed on. Only the intel rule can set the flag.
    if rec.get("intelVetoed"):
        return False
    return True


def _tier_rank_of(c: dict) -> int:
    return 2 if is_strong(c) else (1 if is_supported(c) else 0)


#: §23.15: the Under ids whose rank key drops the goal-rich bonus and caps g.
_UNDER_RANK_IDS = frozenset(("ou_u35", "ou_u45"))


def rank_R(rec: dict, c: dict, idx: int = 0) -> tuple:
    """§23 (2026-10-15.1, §7.3, A3) the single ascending rank key for the
    within-fixture choice, the board and every slip::

        R = (-tier_rank, -|green_groups|, -group_share, -g, -p_vote,
             -priority, -DQ, eventId, canonical_index)

    Odds appear in no live key.

    §23.15 (2026-10-19.2), Under 3.5 / Under 4.5 only (``_UNDER_RANK_IDS``):
    a goal-rich fixture gives the leg no extra priority, and when the vote gap
    ``g`` exceeds ``gates.under_gap_max`` the leg ranks at the cap: ``g`` is
    replaced by the cap and ``p_vote`` by the market-anchored ``fair + cap``,
    so a big disagreement with the market is not rewarded.
    """
    rec = rec or {}
    gg = c.get("green_groups") or []
    share = c.get("group_share", c.get("share", 0)) or 0
    g = c.get("edge_vote", c.get("edge"))
    pv = c.get("p_vote", c.get("p"))
    lab = rec.get("labels") or {}
    under = c.get("market_id") in _UNDER_RANK_IDS
    prio = 2 if (lab.get("goal_rich") and not under) else (
        1 if lab.get("senior", True) and not lab.get("thin") else 0)
    cap = _G.get("under_gap_max") if under else None
    if cap is not None and g is not None and g > float(cap) and c.get("fair") is not None:
        g = float(cap)
        pv = float(c["fair"]) + g
    dq = rec.get("dq")
    dq_score = dq.get("score") if isinstance(dq, dict) else dq
    try:
        dq_score = float(dq_score)
    except (TypeError, ValueError):
        dq_score = 0.0
    return (-_tier_rank_of(c), -len(gg), -share,
            -(g if g is not None else -1e9), -(pv if pv is not None else -1e9),
            -prio, -dq_score, str(rec.get("eventId") or ""), int(idx))


def _corner_as_candidate(rec: dict, cc: dict, eligible: bool = True, cls: str = "C") -> dict:
    """§23 (2026-10-15.1, §7.2) map a corner candidate (corners_slip shape) to
    the full general candidate shape. Corner votes are already computed in
    score_corners: the merged record must NOT pass through votes() /
    apply_recalibration again. ``selectable`` carries the §20.7 (a, c, d, e)
    verdict (fixture corners-eligible + qualifies); the game-state flag rides
    along for is_eligible item 6.

    §23.13 (WS9-C): the same mapper carries the count-market candidates,
    which pass ``cls="N"`` and their own ``track`` (from the contract's
    longest-prefix status) through untouched.
    """
    g = cc.get("g", (cc.get("p_vote") or 0) - (cc.get("fair") or 0))
    p_val = cc.get("p", cc.get("p_vote"))
    per = cc.get("per_group") or {}
    per_full = {k: dict(p_raw=(v.get("p_raw") if isinstance(v, dict) else v),
                        p_q3=(v.get("p_vote") if isinstance(v, dict) else v),
                        p_debiased=(v.get("p_vote") if isinstance(v, dict) else v),
                        vote=(v.get("vote") if isinstance(v, dict) else "neutral"))
                for k, v in per.items()}
    raw = {k: (v.get("p_raw") if isinstance(v, dict) else v) for k, v in per.items()}
    vot = {k: (v.get("p_vote") if isinstance(v, dict) else v) for k, v in per.items()}
    edge_val = (p_val or 0) - (cc.get("fair") or 0)
    return dict(market_id=cc.get("market_id"), cat=cc.get("market_name") or cc.get("cat") or "Corners",
                side=cc.get("side") or cc.get("selection_desc") or "",
                type_key=cc.get("type_key"), cap_type=cc.get("cap_type"),
                odds=cc.get("odds"), fair=cc.get("fair"), fair_prop=cc.get("fair_prop"),
                fair_method="two_way", p=p_val, p_raw=cc.get("p_raw"),
                p_vote=cc.get("p_vote"), edge=edge_val, edge_vote=g, gate_on="p_vote",
                push=cc.get("push", 0), ev=cc.get("ev", (p_val or 0) * (cc.get("odds") or 0) - 1),
                offset=0, per_raw=raw, per_q3=vot, per=vot,
                per_family=per_full, groups=dict(cc.get("groups") or {}),
                green_groups=list(cc.get("green_groups") or []),
                opposing_groups=list(cc.get("opposing_groups") or []),
                applicable=list((cc.get("groups") or {}).keys()),
                green=list(cc.get("green_groups") or []),
                opposing=list(cc.get("opposing_groups") or []),
                group_share=cc.get("group_share", 0),
                share=cc.get("group_share", 0),
                book_as=cc.get("book_as"), cls=cc.get("cls") or cls, recal_class=cc.get("cls") or cls,
                restricted=False, selectable=bool(eligible and cc.get("qualifies")),
                game_state_ok=cc.get("game_state_ok", True),
                line=cc.get("line"), subject=cc.get("subject"),
                per_group={k: (dict(v) if isinstance(v, dict) else v) for k, v in per.items()},
                market_name=cc.get("market_name"), specifier=cc.get("specifier"),
                selection_desc=cc.get("selection_desc"),
                c=cc.get("c"), ev_gate=cc.get("ev_gate"), ev_gate_applies=cc.get("ev_gate_applies"),
                track=cc.get("track"),
                **{k: cc[k] for k in ("floor_ok", "sop_ok", "sop_reasons", "sop_detail", "direction_ok",
                                      "analyst", "sop_error") if k in cc})


#: §23 (E10) per-candidate verdict fields every seven candidate carries (defaults
#: = "not refused"): pick floor, SOP screen, totals direction, corners game
#: state, Opus verdict.
_SEVEN_DEFAULTS = (("floor_ok", True), ("sop_ok", True), ("sop_reasons", list), ("sop_detail", dict),
                   ("direction_ok", True), ("game_state_ok", True), ("analyst", None))


def _seven_defaults(c: dict) -> None:
    for k, v in _SEVEN_DEFAULTS:
        if k not in c or (k in ("sop_reasons", "sop_detail") and c[k] is None):
            c[k] = v() if callable(v) else v


def k_m(c: dict) -> tuple:
    """Within-fixture key (§8.2; §16.3 green-group count + share), descending.
    §17.1: the rank reads the VOTE probability (``p_vote`` / ``edge_vote``).
    §19.2 (normative, a candidate carrying ``goal_pref``): ``(green, goal_pref,
    -odds, share, edge_vote, p_vote)`` - goal markets first in goal-rich
    fixtures, then the lowest odds."""
    g, _, _, share = counts(c)
    if "goal_pref" in c:
        return (g, c["goal_pref"], -c["odds"], share, c["edge_vote"], c["p_vote"])
    return (g, share, c.get("edge_vote", c["edge"]), c.get("p_vote", c["p"]))


def best_of(cands: list[dict]) -> dict | None:
    """``max`` by K_m; ``max`` keeps the FIRST maximal element, i.e. canonical
    order breaks ties (earlier wins), exactly as the reference."""
    return max(cands, key=k_m) if cands else None


def why_rejected(c: dict, labels: dict | None = None, banker: bool = True) -> list[str]:
    """Every failing check, fixed order (§8.3, then the §16.6 / §23.10 ``EV``,
    then the WP1 ``BANKER_*`` gates); first entry = headline. The reference
    profile passes ``banker=False`` (no banker gate there). §23 live (seven):
    SOP codes, ``PICK_FLOOR(<=1.25)``, ``DIRECTION``, ``GAME_STATE`` and
    ``ANALYST_VETO`` instead of any ``BANKER_*``.
    """
    out = []
    g, a, o, _ = counts(c)
    if o:
        out.append(f"OPPOSING({o})")
    if not (_flags_strong(c) or _flags_supported(c)):
        out.append(f"FLAGS({g} of {a})")
    gf = gate_flags(c)
    if not gf["edge"]:
        out.append(f"EDGE(<{_G['edge_min']:.2f})")
    if not gf["veto"]:
        out.append(f"VETO(|edge|>{_G['veto_abs_gap']:.2f})")
    if not gf["p"]:
        out.append(f"P(<{_G['p_min']:.2f})")
    if not gf["ev"]:
        out.append("EV")
    if c.get("floor_ok") is False:
        out.append("PICK_FLOOR(<=1.25)")
    for r in c.get("sop_reasons") or []:
        if r not in out:
            out.append(r)
    if c.get("direction_ok") is False and "DIRECTION" not in out:
        out.append("DIRECTION")
    if c.get("game_state_ok") is False and "GAME_STATE" not in out:
        out.append("GAME_STATE")
    if (c.get("analyst") or {}).get("action") == "VETO" and "ANALYST_VETO" not in out:
        out.append("ANALYST_VETO")
    if banker:
        out += banker_reasons(c, labels)
    return out


#: WP1 single-pick banker gate (normative; the reference profile bypasses it):
#: 1.25-1.65, or 1.15-1.25 iff goal-rich for the named low goal markets.
BANKER_LOW_IDS = frozenset(("ou_o15", "tth_o05", "tta_o05", "ou_o05", "fh_o05"))


#: WP1 banker window ``(odds_min, odds_max, p_min)`` and goal-rich low floor: the
#: params keys were retired 2026-10-15.1 (no live odds gates); the pre-seven
#: helpers keep their WP1 defaults for their tests and are never reached live.
_BANKER_WINDOW = (1.25, 1.65, 0.80)
_BANKER_LOW_FLOOR = 1.15


def _banker_window() -> tuple[float, float, float]:
    """``(odds_min, odds_max, p_min)`` - WP1 defaults (pre-seven only)."""
    return _BANKER_WINDOW


def _banker_low_floor() -> float:
    return _BANKER_LOW_FLOOR


def _banker_odds_ok(c: dict, labels: dict | None) -> bool:
    lo, hi, _ = _banker_window()
    o = c.get("odds")
    if o is None:
        return False
    if lo <= o <= hi:
        return True
    return bool((labels or {}).get("goal_rich") and c.get("market_id") in BANKER_LOW_IDS
                and _banker_low_floor() <= o < lo)


def banker_eligible(c: dict, labels: dict | None = None) -> bool:
    """WP1: odds in the banker window (goal-rich low-odds exception above),
    ``p_vote >= banker_p_min``, vote edge ``g = p_vote - fair >= edge_min``,
    ``|edge_vote|`` within the veto gap, 0 opposing."""
    _, _, p_min = _banker_window()
    if not _banker_odds_ok(c, labels):
        return False
    p_vote = c.get("p_vote", c.get("p"))
    if p_vote is None or p_vote < p_min:
        return False
    g = c.get("edge_vote", c.get("edge"))
    if g is None or g < _G["edge_min"]:
        return False
    if abs(c.get("edge_vote", g)) > _G["veto_abs_gap"]:
        return False
    return counts(c)[2] == 0


def banker_reasons(c: dict, labels: dict | None = None) -> list[str]:
    """Failing WP1 banker sub-gates (veto / opposing keep their VETO / OPPOSING
    entries). Shapes that were never scored (no odds or vote fields) predate the
    gate and report nothing."""
    if c.get("odds") is None or c.get("p_vote") is None or c.get("edge_vote") is None:
        return []
    out = []
    if not _banker_odds_ok(c, labels):
        out.append("BANKER_ODDS")
    _, _, p_min = _banker_window()
    p_vote = c.get("p_vote", c.get("p"))
    if p_vote is None or p_vote < p_min:
        out.append("BANKER_P")
    g = c.get("edge_vote", c.get("edge"))
    if g is None or g < _G["edge_min"]:
        out.append("BANKER_EDGE")
    return out


def _is_draw(c: dict) -> bool:
    """A Draw fallback the WP1 plain pivot pool must skip (x12_d / sh_d are
    already out of the normative universe; this is the belt-and-braces)."""
    return c.get("market_id") in ("x12_d", "sh_d") or (
        c.get("cat") == "1X2" and c.get("side") == "Draw")


def ah_best(cands: list[dict]) -> dict | None:
    """WP1: the lowest-odds rung among the max-green AH rungs (K_m breaks
    further ties, i.e. canonical order). Equivalent to ``best_of`` on an
    AH-only pool, stated explicitly for the pivot steps."""
    ahs = [c for c in cands if c.get("cat") == "Asian Handicap"]
    if not ahs:
        return None
    m = max(counts(c)[0] for c in ahs)
    return best_of([c for c in ahs if counts(c)[0] == m])


def _passes_ah_tripwire(c: dict, sib_fair: float | None) -> bool:
    """WP1 underdog tripwire: an AH rung priced below 50% stands only when it is
    all-green with ``edge_vote >= 0.05``, SeasonTable green, and within 3pts of
    the covering Double Chance fair (else it is dropped). Favourites, and shapes
    without vote/group fields (unevaluable), pass through."""
    if c.get("fair") is None or c["fair"] >= 0.50:
        return True
    if c.get("groups") is None or c.get("p_vote") is None or c.get("edge_vote") is None:
        return True
    g, a, _, _ = counts(c)
    return (g == a and a > 0 and c["edge_vote"] >= 0.05
            and "SeasonTable" in (c.get("green_groups") or [])
            and sib_fair is not None and abs(c["fair"] - sib_fair) <= 0.03)


def _banker_pool(sel: list[dict], lab: dict, dropped_ah: set) -> list[dict]:
    """WP1 normative filter: drop AH underdogs failing the tripwire (recorded in
    ``dropped_ah`` by type_key for the closest-candidate explanation), then keep
    only banker-eligible candidates for the STRONG / SUPPORTED pools."""
    sib = {c["market_id"]: c.get("fair") for c in sel if c.get("market_id") in ("dc_1x", "dc_x2")}
    kept = []
    for c in sel:
        if c["cat"] == "Asian Handicap":
            dc = sib.get("dc_1x" if c.get("ah_side") == "home" else "dc_x2")
            if not _passes_ah_tripwire(c, dc):
                dropped_ah.add(c["type_key"])
                continue
        if banker_eligible(c, lab):
            kept.append(c)
    return kept


# ── labels: senior / goal-rich / DQ (§2.5, §9.5, §9.6) ───────────────────────
def _tier_b_leagues(events: list[dict]) -> dict:
    """``{leagueId: mean t}`` for senior groups passing §9.5 Tier B."""
    groups: dict[str, list[float]] = {}
    names: dict[str, str] = {}
    mp = _P["families"]["league_mu_min_played"]
    for e in events:
        lid = e.get("leagueId")
        if not lid:
            continue
        names.setdefault(lid, str(e.get("league") or ""))
        st = SF.stats_of(e).get("standings") or {}
        h, a = st.get("home") or {}, st.get("away") or {}
        ph, pa = SF.num(h.get("played")) or 0, SF.num(a.get("played")) or 0
        vals = [SF.num(h.get("gf")), SF.num(h.get("ga")), SF.num(a.get("gf")), SF.num(a.get("ga"))]
        if ph >= mp and pa >= mp and None not in vals:
            t = ((vals[0] + vals[1]) / ph + (vals[2] + vals[3]) / pa) / 2
            groups.setdefault(lid, []).append(t)
    out = {}
    for lid, ts in groups.items():
        if SF._THIN_LEAGUE.search(names[lid]):
            continue
        if len(ts) >= _P["goal_rich"]["min_fixtures"]:
            m = sum(ts) / len(ts)
            if m >= _P["goal_rich"]["slate_mean_min"]:
                out[lid] = m
    return out


def labels_for(ev: dict, cfg: dict, tier_b: dict) -> dict:
    thin = SF.is_thin(ev, team_check=cfg["team_name_senior"])
    senior = not thin
    tier, reason = None, None
    if cfg["goal_rich_tokens"]:
        nl = SF.norm_name(ev.get("league"))
        hit = next((t for t in REFERENCE_GOALRICH_TOKENS if t in nl), None)
        if hit:
            tier, reason = "A", f"reference token {hit!r} in league name"
    elif senior:
        ids = {x["tournament_id"] for x in _P["goal_rich"]["leagues"]}
        lid = ev.get("leagueId")
        if lid and lid in ids:
            tier, reason = "A", f"leagueId {lid} on the named list"
        elif lid and lid in tier_b:
            tier, reason = "B", f"slate mean {tier_b[lid]:.3f} goals over >= {_P['goal_rich']['min_fixtures']} fixtures"
    return dict(senior=senior, thin=thin, goal_rich=tier is not None, goal_rich_tier=tier,
                goal_rich_reason=reason)


def dq_of(ev: dict, fams: dict, mu_has_sample: bool, wiring: bool = True) -> dict:
    d = _P["dq"]
    ded = []
    x = ev.get("xg") or {}
    has_x = any(isinstance(x.get(s), dict) and x.get(s) for s in ("home", "away"))
    if SF.XG not in fams:
        ded.append(("PROXY_XG", d["proxy_xg"], "xG exists but is a goals proxy / one-sided")
                   if has_x else ("NO_XG", d["no_real_xg"], "no xG record on either side"))
    st = SF.stats_of(ev).get("standings") or {}
    if any((SF.num((st.get(s) or {}).get("played")) or 0) < d["baseline_n"] for s in ("home", "away")):
        ded.append(("NO_BASELINE", d["no_baseline"], f"a team has played < {d['baseline_n']} games"))
    if SF.H2H not in fams:
        ded.append(("NO_H2H", d["no_h2h"], "head-to-head family not applicable"))
    for s in ("home", "away"):
        # §23.12 (D6, normative only): gismo stats.availability primary, the external
        # block the fallback; the reference profile reads the event block alone.
        av = SF.availability_side(ev, s) if wiring else ((ev.get("availability") or {}).get(s) or {})
        if SF.num(av.get("keyPlayerPresent")) == 0:
            ded.append(("KEY_PLAYER_OUT", d["key_player_out"], f"{s} key player absent"))
    if not mu_has_sample:
        ded.append(("NO_LEAGUE_MU", d["no_league_mu"], "league has no mu sample (uses the global mean)"))
    score = round(max(0.0, 1 - sum(a for _, a, _ in ded)), 6)
    return dict(score=score, deductions=[dict(code=c, amount=a, plain=p) for c, a, p in ded])


def data_reach(ev: dict, fams: dict, direct_mu: bool) -> dict:
    """§23.12 (WS8) which scraped data reached which selection consumer for one
    analysed fixture (compact: falsy entries omitted). Census only — it changes
    no number. ``consumers()`` flattens it into ``"<consumer>:<name>"`` labels."""
    from .analyst import soft_context                    # lazy: analyst is a leaf module
    from .market_sop import season_rates
    out: dict = {"families": [k for k in SF.FAMILY_ORDER if k in fams]}
    sig = [name for name, _ in SF.context_signals(ev)]
    if sig:
        out["context"] = sig
    sop_sides = [s for s in ("home", "away") if season_rates(ev, s) is not None]
    if sop_sides:
        out["sop_season_rates"] = sop_sides
    if SF.season_fh_share(ev) is not None:
        out["fh_season"] = True
    if direct_mu:
        out["league_mu_direct"] = True
    if CS.league_corners_avg(ev) is not None:
        out["corners_league_avg"] = True
    if SF.conditions_under_vote(ev):
        out["conditions_under_vote"] = True
    ctx = soft_context(ev)
    if ctx:
        out["analyst_context"] = sorted(ctx)
    return out


def reach_labels(reach: dict) -> list[str]:
    """``data_reach`` as consumer labels (``family:SeasonVenue``, ``context:trend``, ...)."""
    out = [f"family:{k}" for k in reach.get("families") or []]
    out += [f"context:{k}" for k in reach.get("context") or []]
    out += [f"analyst:{k}" for k in reach.get("analyst_context") or []]
    for flag, label in (("sop_season_rates", "screen:season_rates"), ("fh_season", "family:fh_share"),
                        ("league_mu_direct", "family:league_mu_direct"),
                        ("corners_league_avg", "corners:league_avg"),
                        ("conditions_under_vote", "screen:conditions_under_vote")):
        if reach.get(flag):
            out.append(label)
    return out


# ── the per-fixture choice (§8.2 / §8.3; §23 live: §7.4) ──────────────────────
def choose(cands: list[dict], cfg: dict, labels: dict | None = None, rec: dict | None = None) -> dict:
    """``{pick, tier, pivot, reason, detail, closest}`` for one analysed fixture.

    WP1 (normative, pre-seven): the pools hold only banker-eligible candidates, the plain
    pivot pool never falls back to a Draw, and AH underdogs must clear the
    tripwire (``AH_UNDERDOG_VETO``); the reference profile keeps §8.2 exactly.
    §23 live (seven): ``pool`` = eligible candidates (§7.1), pick = min by ``R``
    (§7.3); no banker pool, no AH tripwire, no pivot steps. Live NO-BET reasons:
    ``BETTING_CLOSED``, ``INSUFFICIENT_DATA``, ``DATA_DISAGREEMENT``,
    ``NO_MARKET_PASSES``.
    """
    if cfg.get("seven"):
        # §4.5: stamp support/contradiction on the pool BEFORE eligibility runs, take
        # the existing one-pick decision, then apply the rule to that pick (which may
        # exclude it and re-run the SAME choice once). Both are no-ops unless
        # `intel.enabled`; the exclusion additionally needs `intel.gate = on`.
        # The reference profile deliberately keeps the 2026-10-09 behaviour untouched.
        _stamp_intel(rec, cands)
        return _intel_rule(rec, _choose_seven(cands, cfg, labels, rec), cands, cfg, labels)
    sel = [c for c in cands if c["selectable"] and not c.get("ah_blocked")]
    lab = labels or {}
    ref = bool(cfg.get("reference"))
    pre, dropped_ah = sel, set()
    if not ref:
        # WP4+WP7: legs refused by the away-side bars leave the single pools
        # (they stay scored; the reason rides the closest record below).
        sel = [c for c in sel if c.get("team_gate_ok") is not False]
        sel = _banker_pool(sel, lab, dropped_ah)
    c_s = [c for c in sel if is_strong(c)]
    c_p = [c for c in sel if is_supported(c)]
    pool, tier = (c_s, "STRONG") if c_s else (c_p, "SUPPORTED")
    top = best_of(pool)
    if top is not None and not top["restricted"]:
        return dict(pick=top, tier=tier, pivot=None, reason=None, detail=None, closest=None)
    if top is not None:
        def ah(cs): return [c for c in cs if c["cat"] == "Asian Handicap"]
        def plain(cs):
            ps = [c for c in cs if c["cat"] != "Asian Handicap" and not c["restricted"]]
            if not ref:
                ps = [c for c in ps if not _is_draw(c)]
            return ps
        steps = (("a", ah(c_s), "STRONG"), ("b", plain(c_s), "STRONG"),
                 ("c", ah(c_p), "SUPPORTED"), ("d", plain(c_p), "SUPPORTED"))
        for step, cs, t in steps:
            b = (ah_best(cs) if step in ("a", "c") and not ref else best_of(cs))
            if b is not None:
                return dict(pick=b, tier=t, pivot=dict(from_type_key=top["type_key"], step=step),
                            reason=None, detail=None, closest=None)
        return dict(pick=None, tier=None, pivot=None, reason="RESTRICTED_NO_PIVOT",
                    detail=f"best-supported market {top['type_key']!r} is restricted and no AH rung or "
                           f"other market qualifies", closest=_closest(pre, lab, dropped_ah, not ref))
    closest = _closest(pre, lab, dropped_ah, not ref)
    if closest is None:
        return dict(pick=None, tier=None, pivot=None, reason="NO_MARKET_PASSES",
                    detail="no selectable candidate", closest=None)
    why = closest["why_rejected"]
    reason = "DATA_DISAGREEMENT" if why == [f"VETO(|edge|>{_G['veto_abs_gap']:.2f})"] else "NO_MARKET_PASSES"
    return dict(pick=None, tier=None, pivot=None, reason=reason,
                detail=f"closest {closest['cat']} {closest['side']}: {', '.join(why)}", closest=closest)


def group_n_for(fams: dict | None, groups) -> dict:
    """``{group: min member-family n}`` for one candidate (§23.14 WS10).

    The sample size behind a group is the WEAKEST applicable member family: a
    group is green only when every member is, so its evidence is only as deep as
    the thinnest member. Groups with no family behind them (``Recent10`` corner
    velocity, ``Season`` on the count pricers) fall back to
    ``selection.default_n`` in ``selection_score.group_n``.
    """
    members = dict(GROUPS)
    out = {}
    for g in (groups or {}):
        ms = members.get(g) or ()
        ns = []
        for m in ms:
            f = (fams or {}).get(m)
            if isinstance(f, dict) and f.get("n") is not None:
                try:
                    ns.append(float(f["n"]))
                except (TypeError, ValueError):
                    pass
        if ns:
            out[g] = min(ns)
    return out


def attach_group_n(fams: dict | None, cands: list[dict]) -> None:
    """Stamp ``group_n`` on every candidate before any selection (§23.14 WS10)."""
    for c in cands:
        if "groups" in c:
            c["group_n"] = group_n_for(fams, c.get("groups"))


def _choose_seven(cands: list[dict], cfg: dict, labels: dict | None, rec: dict | None) -> dict:
    """§23 (2026-10-15.1, §7.4) live choice: eligible pool, min by R.

    §23.14 (2026-10-19.1, WS10): when ``selection.mode == "two_objective"`` the
    pool is the eligible candidates that pass the weighted-support gate, and the
    pick maximises expected log-growth ``G × r_m`` (``selection_score``). A
    candidate with ``G <= 0`` can never be chosen. ``rank_R`` stays the key in
    ``shadow`` / ``rank_R`` modes, so the live behaviour is unchanged until the
    owner approves the backtest.
    """
    r = rec if rec is not None else {"labels": labels or {}, "eventId": "", "dq": None}
    pool = [c for c in cands if is_eligible(c, r)]
    if pool and SS.two_objective():
        top = SS.best_fixture(pool, r)
        if top is not None:
            tier = "STRONG" if is_strong(top) else "SUPPORTED"
            top["selection"] = SS.describe(r, top)
            return dict(pick=top, tier=tier, pivot=None, reason=None, detail=None, closest=None,
                        selection=top["selection"])
        pool = []
    if pool:
        scored = sorted(((rank_R(r, c, i), i, c) for i, c in enumerate(pool)), key=lambda x: x[0])
        _, _, top = scored[0]
        tier = "STRONG" if is_strong(top) else "SUPPORTED"
        return dict(pick=top, tier=tier, pivot=None, reason=None, detail=None, closest=None)
    allowed = [c for c in cands if _is_allowed_id(c.get("market_id")) or _is_corner_id(c.get("market_id"))]
    if not allowed:
        return dict(pick=None, tier=None, pivot=None, reason="NO_MARKET_PASSES",
                    detail="no selectable candidate", closest=None)
    scored = sorted(((rank_R(r, c, i), i, c) for i, c in enumerate(allowed)), key=lambda x: x[0])
    _, _, c = scored[0]
    why = why_rejected(c, labels, banker=False)
    tg = c.get("team_gate_reason")  # a team-gate refusal is never silent (WP4+WP7)
    if tg and tg not in why:
        why = list(why) + [tg]
    reason = "DATA_DISAGREEMENT" if why == [f"VETO(|edge|>{_G['veto_abs_gap']:.2f})"] else "NO_MARKET_PASSES"
    closest = dict(cat=c.get("cat"), side=c.get("side"), type_key=c.get("type_key"), odds=c.get("odds"),
                   fair=c.get("fair"), p=c.get("p"), edge=c.get("edge"),
                   green=list(c.get("green") or []), opposing=list(c.get("opposing") or []),
                   applicable=list(c.get("applicable") or []), why_rejected=why)
    if "groups" in c:
        closest.update(groups=dict(c["groups"]), green_groups=list(c.get("green_groups") or []))
    if c.get("p_vote") is not None:
        closest.update(p_vote=c.get("p_vote"), edge_vote=c.get("edge_vote"))
    if "ev_pick" in c:                                   # §23.10 (D3 amended)
        closest.update(ev_pick=c["ev_pick"], ev_gate_source=c["ev_gate_source"])
        if c.get("p_gate") is not None:                  # §23.11 (D1)
            closest["p_gate"] = c["p_gate"]
    return dict(pick=None, tier=None, pivot=None, reason=reason,
                detail=f"closest {closest['cat']} {closest['side']}: {', '.join(why)}", closest=closest)


def _closest(sel: list[dict], labels: dict | None = None, dropped_ah: set | None = None,
             banker: bool = True) -> dict | None:
    c = best_of([x for x in sel if not x["restricted"]])
    if c is None:
        return None
    out = dict(cat=c["cat"], side=c["side"], type_key=c["type_key"], odds=c["odds"], fair=c["fair"],
               p=c["p"], edge=c["edge"], green=list(c["green"]), opposing=list(c["opposing"]),
               applicable=list(c["applicable"]), why_rejected=why_rejected(c, labels, banker))
    if dropped_ah and c["type_key"] in dropped_ah:
        out["why_rejected"] = out["why_rejected"] + ["AH_UNDERDOG_VETO"]
    # WP4+WP7: a refused closest leg is never silent about it.
    tg = c.get("team_gate_reason")
    if tg and tg not in out["why_rejected"]:
        out["why_rejected"] = out["why_rejected"] + [tg]
    if "groups" in c:
        out.update(groups=dict(c["groups"]), green_groups=list(c["green_groups"]))
    if c.get("ev_gate") is not None:
        out.update(c=c["c"], ev=c["ev"], ev_gate=c["ev_gate"])
    if "w" in c:
        out.update(p_vote=c["p_vote"], edge_vote=c["edge_vote"], w=c["w"], shrink_class=c["shrink_class"])
    return out


# ── ranking + slips (§9.3-§10) ───────────────────────────────────────────────
def k_f(rec: dict, c: dict, cfg: dict) -> tuple:
    """Cross-fixture key, compared descending (§9.3); reference = ``rk``.

    §7 Phase 3 (intel): when ``intel.rank == "tiebreak"`` the candidate's
    ``intelSupport`` is appended LAST, so it can only separate keys that are
    otherwise exactly equal — it can never outrank ``g``, ``share``, ``prio``,
    ``edge``, ``p`` or DQ. The appended component is ``(1, support)`` for a candidate
    the alignment speaks to and ``(0, 0.0)`` for one it is silent about, so "no
    evidence" loses a tie it would have won and can never be confused with a real 0.
    (This docstring said ``None`` becomes ``-1.0`` until the review of 2026-10-26: the
    code had already been changed to the two-part component because a sentinel ranked an
    unscored market BELOW one scored 0.0.)
    """
    g, _, _, share = counts(c)
    edge, p = c.get("edge_vote", c["edge"]), c.get("p_vote", c["p"])      # §17.1 vote probability
    lab = rec["labels"]
    prio = 2 if lab["goal_rich"] else (1 if lab["senior"] else 0)
    if cfg["rank_reference"]:
        base = (g, share, edge, p)
    elif cfg.get("kf_market_chance"):            # §19.6: the market's chance before edge
        base = (g, share, prio, c["fair"], edge, p, rec["dq"]["score"])
    else:
        base = (g, share, prio, edge, p, rec["dq"]["score"])
    if not _intel_rank_on():
        return base
    sup = c.get("intelSupport")
    # §4.3: no evidence is not "support 0" and is certainly not -1. An imputed number
    # here would be exactly the failure the contract exists to prevent — a market the
    # matrix never spoke to would borrow a score it never earned. So the component
    # states the fact instead: evidence-bearing candidates are separated by their
    # support and sit above candidates the matrix is silent about, which tie with each
    # other. Still appended LAST, so nothing here outranks an earlier key.
    #
    # Known, deliberate bias, recorded in `docs/evidence/fixture_intel/PHASE_STATUS.md`:
    # an absence can lose a tie it would have won before intel existed. Phase 3's
    # acceptance ("≤2 picks change on a 39-board") is what decides whether that is
    # tolerable — the flag ships off until it is measured.
    if sup is None:
        return base + ((0, 0.0),)
    return base + ((1, float(sup)),)


def _rank(items: list[tuple[dict, dict]], cfg: dict) -> list[tuple[dict, dict]]:
    # sorted(reverse=True) is stable: equal keys keep sidecar order (§9.3).
    return sorted(items, key=lambda rc: k_f(rc[0], rc[1], cfg), reverse=True)


#: §19.5 params names -> market ids (retired ``gates`` list; WP1 spellings
#: ``ou_o0.5`` / ``fh_o0.5`` included, ``total_o0.5`` kept for 2026-10-12 params).
_GR_OVER_IDS = {"ou_o1.5": "ou_o15", "total_o0.5": "ou_o05", "ou_o0.5": "ou_o05", "fh_o0.5": "fh_o05",
                "tth_o0.5": "tth_o05", "tta_o0.5": "tta_o05"}


def _gr_id(m: str) -> str:
    return _GR_OVER_IDS.get(m, m.replace(".", ""))


#: Retired with the 2026-10-15.1 odds gates (the list is no longer in the contract).
GOALRICH_OVER: frozenset = frozenset()
_GOAL_MARKET = re.compile(r"^(ou_o|tth_o|tta_o|gb_)|^bhu15_no$")


def is_goal_market(market_id: str | None, book_name: str | None = None) -> bool:
    """§17.3 goal market (owner 2026-10-12): Over/Under Over lines, team-total Overs, Goal Bounds and
    Both Halves Under 1.5 - No. A Goal Bounds booking is the O/U candidate priced at the better
    Goal Bounds outcome (§5.5), so its ``market_id`` is the O/U row; ``book_name`` (the ``book_as``
    market name, "Goal Bounds"/"Goal Bounds - Home"/"- Away") and a ``gb_*`` id make it explicit."""
    if market_id and _GOAL_MARKET.search(market_id):
        return True
    return str(book_name or "").startswith("Goal Bounds")


#: ── WP5 goal-slip gates (normative-only) ─────────────────────────────────────
#: Cup fixtures are ineligible for the goal slips below (still eligible elsewhere,
#: still ranked, still reported with reason CUP_FIXTURE). Over 3.5 ships on those
#: slips only through the asymmetric gate (else NO_ASYMMETRY; the candidate stays
#: scored for closest/NO-BET reporting).
WP5_GOAL_SLIP_KINDS = frozenset(("GOALS", "GOALRICH", "GOALS_RICH", "OVER15", "GOALS_FAV"))
CUP_FIXTURE = "CUP_FIXTURE"
NO_ASYMMETRY = "NO_ASYMMETRY"
#: Sidecar events for the WP5 eleven-slip wrapper (set by run_method, normative only;
#: None = gate fail-open so direct build_slip calls in older tests keep working).
_WP5_EVENTS: list | None = None


def wp5_cup_excluded(rec: dict | None) -> bool:
    """WP5 (a): cup-fixture flag for goal-slip eligibility (calls the market_scorer helper)."""
    return MS.is_cup_fixture((rec or {}).get("league"))


def goal_slip_exclusion(kind: str | None, rec: dict | None, cand: dict | None,
                        events: list | None = None) -> str | None:
    """WP5 goal-slip eligibility (normative-only): reason a leg must not ship on a goal
    slip (``CUP_FIXTURE`` / ``NO_ASYMMETRY``), else None. Calls the market_scorer helpers."""
    if kind not in WP5_GOAL_SLIP_KINDS:
        return None
    if MS.is_cup_fixture((rec or {}).get("league")):
        return CUP_FIXTURE
    if (cand or {}).get("market_id") == "ou_o35":
        pool = events if events is not None else _WP5_EVENTS
        if pool:
            eid = str((rec or {}).get("eventId") or "")
            ev = next((e for e in pool if str((e or {}).get("eventId")) == eid), None)
            if ev is None or not MS.over35_asymmetry_ok(ev, pool):
                return NO_ASYMMETRY
    return None


#: ── WP4+WP7 away-side special bars (normative-only, pre-seven) ──────────────
#: Away Over 1.5/2.5, away DNB and underdog-side Double Chance legs ship as
#: single picks and on slips only through the §4.11/§8.4 bars (else
#: AWAY_FORM / DNB_HOME_FORM / H2_UNDERDOG). Refused legs stay scored with
#: their reason on the candidate record for closest/NO-BET reporting, never
#: dropped silently. The reference profile never sets the stash, so it keeps
#: the exact 2026-10-09 behaviour.
#: §23 (seven): the team-gate verdict rides the candidate (team_gate_ok) and
#: is read by is_eligible item 6; the DS.qualifies wrappers are deleted.


def team_gate_exclusion(ev: dict | None, cand: dict | None) -> str | None:
    """WP4+WP7 eligibility (normative-only): reason a candidate must not ship
    (``AWAY_FORM`` / ``DNB_HOME_FORM`` / ``H2_UNDERDOG``), else None. Calls the
    market_scorer gate fns with the voted candidate's edge/fair/odds and Table
    verdict; short data and ungated ids pass through."""
    if not isinstance(ev, dict) or not isinstance(cand, dict):
        return None
    mid = cand.get("market_id") or ""
    _, reason = MS.team_gate_ok(ev, mid, edge_vote=cand.get("edge_vote"), odds=cand.get("odds"),
                                fair=cand.get("fair"),
                                table_green=("Table" in (cand.get("green") or [])))
    return reason


def cap_walk(ranked: list[tuple[dict, dict]], limit: int | None, cfg: dict) -> list[tuple[dict, dict]]:
    """Walk the ranked legs up to ``limit``; ``reference_profile.type_cap`` per cap type
    (reference / pre-seven only; the seven slips have no per-type cap)."""
    out, counts = [], {}
    cap = _REF["type_cap"]
    for rec, c in ranked:
        if limit is not None and len(out) >= limit:
            break
        t = c["cap_type"]
        exempt = bool(cfg.get("goal_uncapped")
                      and is_goal_market(c.get("market_id"), (c.get("book_as") or {}).get("market_name")))
        if cfg["type_caps"] and not exempt and counts.get(t, 0) >= cap:
            continue
        if not exempt:                           # exempt legs do not use up their type's cap
            counts[t] = counts.get(t, 0) + 1
        out.append((rec, c))
    return out


def build_slips(records: list[dict], cfg: dict) -> dict:
    """Pre-reprice slip memberships (eventIds in slip order). Booking safety
    (§10.7) runs at booking time, outside the analysis engine."""
    strong = _rank([(r, r["pick"]) for r in records if r["pick"] and r["pick"]["tier"] == "STRONG"], cfg)
    supp = _rank([(r, r["pick"]) for r in records if r["pick"] and r["pick"]["tier"] == "SUPPORTED"], cfg)
    mx = _CAPS["max_picks"]
    bk = _REF["bankers"]
    bank = [(r, c) for r, c in strong if c["p"] >= bk["p_min"] and counts(c)[0] == counts(c)[1]
            and (r["labels"]["senior"] or not bk["senior_only"]) and c["odds"] <= bk["odds_max"]]
    bank = sorted(bank, key=lambda rc: (counts(rc[1])[0], rc[1].get("p_vote", rc[1]["p"])), reverse=True)
    goals = []
    for r in records:
        # WP5 (normative-only): cup fixtures never seed the GOALS slip (CUP_FIXTURE);
        # the reference profile keeps the exact 2026-10-09 behaviour.
        if not cfg.get("reference") and MS.is_cup_fixture(r.get("league")):
            continue
        gc = [c for c in r.get("_cands") or [] if c["selectable"] and not c["restricted"] and c["cls"] == "G"
              and is_strong(c)]
        # WP5 (normative-only): non-asymmetric ou_o35 never seeds a goal slip (NO_ASYMMETRY).
        if not cfg.get("reference"):
            gc = [c for c in gc
                  if not (c.get("market_id") == "ou_o35" and c.get("over35_ok") is False)]
        b = best_of(gc)
        if b is not None:
            goals.append((r, b))
    goals = _rank(goals, cfg)
    acca_pool = strong + (supp if cfg["supported_fill"] else [])
    lim = slip_limits(cfg)
    # WP5 (normative-only): GOALRICH excludes cup fixtures and non-asymmetric ou_o35.
    if cfg.get("reference"):
        gr_pool = [rc for rc in strong if rc[0]["labels"]["goal_rich"]]
    else:
        gr_pool = [rc for rc in strong
                   if rc[0]["labels"]["goal_rich"]
                   and not MS.is_cup_fixture(rc[0].get("league"))
                   and not (rc[1].get("market_id") == "ou_o35" and rc[1].get("over35_ok") is False)]
    slips = {
        "BANKERS": cap_walk(bank, bk["max_legs"], cfg),
        "GOALS": cap_walk(goals, lim["GOALS"], cfg),
        "GOALRICH": cap_walk(gr_pool, lim["GOALRICH"], cfg),
        "ACCA39": cap_walk(acca_pool, mx, cfg),
        "FULL": cap_walk(strong, None, cfg),
    }
    return {k: [dict(eventId=r["eventId"], type_key=c["type_key"], tier=c.get("tier") or "STRONG",
                     odds=c["odds"]) for r, c in v] for k, v in slips.items()}, strong, supp


def slip_limits(cfg_or_slips17: dict | bool) -> dict:
    """Leg limit per slip kind (None = unlimited). §17.3 (normative): GOALS and
    GOALRICH at ``reference_profile.slips.goals/goalrich.max_legs`` (39 = the booking-code
    limit, owner 2026-10-12); reference: ``caps.max_picks``."""
    s17 = cfg_or_slips17["slips17"] if isinstance(cfg_or_slips17, dict) else bool(cfg_or_slips17)
    mx = _CAPS["max_picks"]
    sl = _REF["slips"]
    return {"BANKERS": _REF["bankers"]["max_legs"],
            "GOALS": sl["goals"]["max_legs"] if s17 else mx,
            "GOALRICH": sl["goalrich"]["max_legs"] if s17 else mx,
            "ACCA39": mx, "FULL": None}


#: §17.3 slips that are reported but booked only on request (ORACLE_BOOK_LONG_SHOTS=on).
LONG_SHOT_SLIPS = ("ACCA39", "FULL")


def _leg_cand(rec: dict, type_key: str) -> dict | None:
    """The record's candidate a slip leg is booked on: the pick when its type
    matches (a GOALS leg may be a different candidate of the same fixture)."""
    pk = rec.get("pick")
    if pk and pk.get("type_key") == type_key:
        return pk
    return next((c for c in rec.get("candidates") or [] if c.get("type_key") == type_key), None)


def slips_meta(slips: dict, records: list[dict]) -> dict:
    """§17.3 ``{KIND: {max_legs, optional_long_shot, book_by_default, n_legs,
    odds_total, fair_joint, p_joint}}``: market-fair chance ``prod fair``, model
    chance ``prod p_val`` (the record's ``p``), total odds ``prod odds``; the
    three are None for an empty slip. Sibling of ``slips`` so the leg lists keep
    their shape."""
    by = {r["eventId"]: r for r in records}
    lim = slip_limits(True)
    ls = _REF["long_shots"]
    out = {}
    for kind, legs in slips.items():
        fj = pj = ot = 1.0
        for leg in legs:
            c = _leg_cand(by[leg["eventId"]], leg["type_key"])
            fj *= c["fair"]
            pj *= c["p"]
            ot *= leg["odds"]
        long_shot = kind in LONG_SHOT_SLIPS
        out[kind] = dict(max_legs=lim.get(kind), optional_long_shot=long_shot,
                         book_by_default=bool(ls["book_by_default"]) if long_shot else True,
                         n_legs=len(legs), odds_total=ot if legs else None,
                         fair_joint=fj if legs else None, p_joint=pj if legs else None)
    return out


# ── candidate record (§12) ───────────────────────────────────────────────────
def _vote(c: dict, k: str) -> str:
    if k not in c["applicable"]:
        return "display"                       # §16.2 / §16.8 display-only family
    return "green" if k in c["green"] else ("opposing" if k in c["opposing"] else "neutral")


def _cand_record(c: dict) -> dict:
    """§12 candidate record + the §16.10 learning fields (per-family p_raw,
    combined p, Shin fair + fair_prop, c, class, book_as)."""
    per = {k: dict(p_raw=c["per_raw"][k], p_q3=c["per_q3"][k], p_debiased=c["per"][k], vote=_vote(c, k))
           for k in c["per"]}
    out = dict(market_id=c["market_id"], cat=c["cat"], side=c["side"], type_key=c["type_key"],
               cap_type=c["cap_type"], cls=c["cls"], recal_class=c.get("recal_class"),
               market_name=c["market_name"], specifier=c["specifier"],
               selection_desc=c["selection_desc"], book_as=c["book_as"], odds=c["odds"], fair=c["fair"],
               fair_prop=c.get("fair_prop"), fair_method=c["fair_method"], p_raw=c["p_raw"],
               offset=c["offset"], recal=c.get("recal"), p=c["p"], push=c["push"],
               edge=c["edge"], ev=c["ev"], c=c.get("c"), ev_gate=c.get("ev_gate"), per_family=per,
               green=list(c["green"]), opposing=list(c["opposing"]), applicable=list(c["applicable"]),
               share=c["share"],
               selectable=c["selectable"], restricted=c["restricted"], ah_blocked=bool(c.get("ah_blocked")),
               contract_market_type=contract_market_type(c),
               track=c.get("track"),
               **({"line": c.get("line"), "subject": c.get("subject")} if c.get("cls") == "N" else {}),
               ah=(dict(ladder_key=c["src_key"], side=c["ah_side"], handicap=c["ah_line"],
                        label=f"Asian Handicap {c['side']}") if c["cat"] == "Asian Handicap" else None))
    # [2026-10-22 audit R1/R5] Provenance the board and the ledger can read:
    # which count stat this is, what claim the R1 gate withdrew, and the
    # candidate's own rejection codes. Absent = nothing applied (goals/AH keep
    # their existing records byte-identical).
    if c.get("stat"):
        out["stat"] = c["stat"]
    if c.get("edge_capped_from") is not None:
        out.update(edge_capped_from=c["edge_capped_from"], phi_fitted=c.get("phi_fitted"),
                   tier_cap=c.get("tier_cap"))
    if c.get("why_rejected"):
        out["why_rejected"] = list(c["why_rejected"])[:RC.WHY_MAX]
    # [intel §4.5] The intel stamps ride into the candidate RECORD, not just the pool.
    # Without this the exclusion was invisible in the shipped artifact: the rule marks
    # `c["intelExcluded"]` on a pool object and `_cand_record` rebuilt the dict without
    # it, so the Phase 4 audit ("every excluded candidate names a killerRow") had nothing
    # to audit and reported 0 of 0. Keys appear only when intel set them, so a flag-down
    # slate keeps every record byte-identical.
    if c.get("intelExcluded"):
        out["intelExcluded"] = True
    if c.get("intelSupport") is not None:
        out["intelSupport"] = c["intelSupport"]
    if c.get("intelContradicted"):
        out["intelContradicted"] = True
    if c.get("intelWeak") is not None:
        out["intelWeak"] = bool(c["intelWeak"])

    if "groups" in c:
        out.update(groups=dict(c["groups"]), green_groups=list(c["green_groups"]),
                   opposing_groups=list(c["opposing_groups"]), group_share=c["group_share"],
                   support=SS.weighted_support(c), p_sel=SS.p_sel(c),
                   growth=SS.growth(SS.p_sel(c), c.get("push") or 0, c.get("odds")),
                   r_m=SS.reliability(c.get("market_id")), group_n=dict(c.get("group_n") or {}))
    if "w" in c:                                # §17.1: p / edge above are the VALUE probability p_val
        out.update(p_vote=c["p_vote"], edge_vote=c["edge_vote"], w=c["w"], shrink_class=c["shrink_class"])
    elif c.get("cls") == "N":                   # §23.13 count candidates: no shrink w, but the
        out.update(p_vote=c.get("p_vote"), edge_vote=c.get("edge_vote"))  # pick gates still read the vote
    if "dc12_screen" in c:                      # §18.5
        out["dc12_screen"] = c["dc12_screen"]
    if "selection" in c:                        # §23.14 (WS10) pick stamp
        out["selection"] = dict(c["selection"])
    if "gate_on" in c:                          # §19.7
        out.update(gate_on=c["gate_on"], edge_val=c.get("edge_val"))
    if "goal_pref" in c:                        # §19.2 / §19.3
        out.update(goal_pref=c["goal_pref"], ev_gate_applies=c["ev_gate_applies"])
    elif "ev_gate_applies" in c:                # §23 (seven): EV gate display-only
        out["ev_gate_applies"] = c["ev_gate_applies"]
    if "ev_pick" in c:                          # §23.10 (D3 amended) + §23.11 (D1): the value the
        out.update(ev_pick=c["ev_pick"], ev_gate_source=c["ev_gate_source"])   # pick gate tests, and
        if c.get("p_gate") is not None:         # the probability it was derived from (stakes read it)
            out["p_gate"] = c["p_gate"]
    if c.get("slip_pool_only"):                 # §18.1: priced for the slip pool only (never a single pick)
        out["slip_pool_only"] = True
    if "over35_ok" in c:                          # WP5 (b): asymmetric-gate verdict for ou_o35 (normative only)
        out["over35_ok"] = c["over35_ok"]
    if c.get("goal_slip_exclusion"):              # WP5: CUP_FIXTURE / NO_ASYMMETRY (normative only)
        out["goal_slip_exclusion"] = c["goal_slip_exclusion"]
    if "team_gate_ok" in c:                       # WP4+WP7: away-side bar verdict (normative only)
        out["team_gate_ok"] = c["team_gate_ok"]
    if c.get("team_gate_reason"):                 # WP4+WP7: AWAY_FORM / DNB_HOME_FORM / H2_UNDERDOG
        out["team_gate_reason"] = c["team_gate_reason"]
    if "floor_ok" in c:                           # §23 (seven): A2 pick-time floor verdict
        out["floor_ok"] = c["floor_ok"]
    if "sop_ok" in c:                             # §23 (seven): SOP screen verdict + reasons
        out["sop_ok"] = c["sop_ok"]
        out["sop_reasons"] = list(c.get("sop_reasons") or [])
        out["sop_detail"] = c.get("sop_detail")
    if "direction_ok" in c:                       # §23 (seven): totals-direction verdict
        out["direction_ok"] = c["direction_ok"]
    if "game_state_ok" in c:                      # §23 (seven): corners game-state verdict
        out["game_state_ok"] = c["game_state_ok"]
    if "analyst" in c:                            # §23 (seven): Opus verdict {action, reason} | None
        out["analyst"] = c["analyst"]
    if c.get("sop_error"):                        # §23 (E7): SOP screen raised (pass-through)
        out["sop_error"] = True
    if c.get("cls") in ("C", "N") and "subject" in c:   # §23 (seven, E11): corner line/subject/per_group
        out.update(line=c.get("line"), subject=c.get("subject"), per_group=c.get("per_group"))
    if c.get("cls") == "N" and "line" in c:             # §23.13 (WS9-C): count-market line
        out["line"] = c.get("line")
    return out


# ── the run ──────────────────────────────────────────────────────────────────
#: §7.6 step 10 rebuilds the slips AFTER the review, from the vetoed candidate
#: pool (§23), so one pass can ship legs nobody was asked about — measured on the
#: frozen 2026-10-23 gate artifacts at 23/108 slip legs and 4/39 board rows
#: (gate evidence §7; plan §7.6 step 10). The review therefore runs again over
#: the REBUILT set while the rebuild keeps producing legs no verdict names, at
#: most ``REVIEW_PASSES`` times. This is cheap by construction: a leg already
#: reviewed is a cache hit inside `analyst.review_method_legs`, so a repeat pass
#: pays only for the legs the rebuild added. Whatever the cap still leaves
#: unreviewed is REPORTED (`analyst.unreviewed`), never silently recorded as a
#: kept pick.
REVIEW_PASSES = 2


def _leg_ids(slips: dict | None) -> list[str]:
    """``"<eventId>|<type_key>"`` for every leg of every slip, de-duplicated in
    slip order — the key space `analyst.review_method_legs` reviews in."""
    seen: set[str] = set()
    out: list[str] = []
    for _kind, legs in (slips or {}).items():
        for leg in legs or []:
            if not isinstance(leg, dict) or leg.get("eventId") is None or leg.get("type_key") is None:
                continue
            lid = f"{leg['eventId']}|{leg['type_key']}"
            if lid not in seen:
                seen.add(lid)
                out.append(lid)
    return out


def _review_off(result: dict) -> dict:
    """Default analyst hook: review off (no verdicts, unreviewed legs count as KEEP)."""
    return {"status": "off", "reviewed": 0, "verdicts": {}}


def apply_direction_rule(rec: dict) -> None:
    """§23 (§6.3) totals-direction rule, computed once on the final eligible
    set: among the fixture's final eligible candidates the best total-goals
    Over side and the best total-goals Under side are compared by R; every
    candidate on the lower-ranked side gets ``direction_ok = False``."""
    over_ids = set(_AM.get("total_over_ids") or ())
    under_ids = set(_AM.get("total_under_ids") or ())
    cands = rec.get("_cands") or []
    idx = {id(c): i for i, c in enumerate(cands)}
    elig = [c for c in cands if is_eligible(c, rec)]
    best_o = min([c for c in elig if c.get("market_id") in over_ids],
                 key=lambda c: rank_R(rec, c, idx[id(c)]), default=None)
    best_u = min([c for c in elig if c.get("market_id") in under_ids],
                 key=lambda c: rank_R(rec, c, idx[id(c)]), default=None)
    if best_o is None or best_u is None:
        return
    if rank_R(rec, best_o, idx[id(best_o)]) < rank_R(rec, best_u, idx[id(best_u)]):
        for c in cands:
            if c.get("market_id") in under_ids:
                c["direction_ok"] = False
    else:
        for c in cands:
            if c.get("market_id") in over_ids:
                c["direction_ok"] = False


def apply_analyst_verdicts(records: list[dict], verdicts: dict | None) -> None:
    """Stamp analyst verdicts onto the internal candidates by
    ``<eventId>|<type_key>``. Absent = KEEP; VETO = ineligible (§7.1 item 8);
    DOWNGRADE = Elite exclusion only (§7.5).

    [2026-10-21 owner ruling — Option C] SWITCH re-aims the fixture's pick at the
    verdict's `to` market when that market is a candidate of the SAME fixture and
    still passes `is_eligible`. A switch onto anything else is ignored, so the
    review can redirect a pick but never manufacture one.
    """
    verdicts = verdicts or {}
    for rec in records:
        for c in rec.get("_cands") or []:
            v = verdicts.get(f"{rec.get('eventId')}|{c.get('type_key')}")
            if isinstance(v, dict) and v.get("action") in ("KEEP", "DOWNGRADE", "VETO", "SWITCH"):
                c["analyst"] = {"action": v["action"], "reason": v.get("reason")}
                if v.get("action") == "SWITCH" and v.get("to"):
                    c["analyst"]["to"] = v["to"]
        pick = rec.get("_pick_cand")
        if not isinstance(pick, dict):
            continue
        avatar = pick.get("analyst") or {}
        if avatar.get("action") != "SWITCH" or not avatar.get("to"):
            continue
        target = next((c for c in rec.get("_cands") or []
                       if isinstance(c, dict) and c.get("type_key") == avatar["to"]), None)
        if target is None or target is pick:
            continue
        try:
            ok = is_eligible(target, rec)
        except Exception:  # noqa: BLE001 - a bad candidate must not break the run
            ok = False
        if ok:
            rec["analyst_switched_from"] = pick.get("type_key")
            rec["_pick_cand"] = target


def live_events(events: list[dict], now: datetime, profile: str = "normative") -> tuple[list[dict], dict]:
    """§23.10 (2026-10-15.2, D4) the events the live method reads: recent-form
    rows older than ``data_hygiene.recent_max_age_days`` removed (before any
    last-5 window). ``(events', {recent_rows_dropped_age, recent_undated,
    fixtures_with_stale_rows})``. Reference profile: ``events`` unchanged. Pure
    and idempotent (run.py hands the same list to the analyst and the audit)."""
    cfg = _profile_cfg(profile)
    info = dict(recent_rows_dropped_age=0, recent_undated=0, fixtures_with_stale_rows=0)
    if cfg["recent_max_age"] is None:
        return events, info
    now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    out = []
    for ev in events:
        ev2, dropped, undated = (SF.drop_stale_recent(ev, now, cfg["recent_max_age"]) if isinstance(ev, dict)
                                 else (ev, 0, 0))
        info["recent_rows_dropped_age"] += dropped
        info["recent_undated"] += undated
        info["fixtures_with_stale_rows"] += int(dropped > 0)
        out.append(ev2)
    return out, info


def _entity_mismatch(ev: dict, rule: str | None = None) -> bool:
    """§23.10 (D4): the sidecar stats carry a truthy ``entityMismatch`` and (rule
    ``level_or_no_overlap``) at least one flagged side (``entityMismatchSides``, else
    both) is a REAL mismatch between the listed name and ``stats.teamProfiles.<side>.name``
    (``SF.real_entity_mismatch``). ``rule`` None = the contract rule."""
    if not isinstance(ev, dict):
        return False
    st = SF.stats_of(ev)
    if not st.get("entityMismatch"):
        return False
    rule = rule if rule is not None else _HYG.get("entity_mismatch_rule")
    if rule != "level_or_no_overlap":
        return True
    prof = st.get("teamProfiles") or {}
    sides = [s for s in (st.get("entityMismatchSides") or ("home", "away")) if s in ("home", "away")]
    return any(SF.real_entity_mismatch(ev.get(s), (prof.get(s) or {}).get("name")) for s in sides)


def ev_gate_decision(cfg: dict, benter: dict | None,
                     state: dict | None = None) -> tuple[str | None, list[str]]:
    """§23.10 (D3 amended) + §23.14a: ``(source, reasons)`` for the EV pick gate.
    ``auto`` = c only once the Benter calibration is fitted (``benter.source ==
    "outcomes"``, i.e. n >= outcomes_min_n) **and** the flip is approved - by the
    stamped ``method_state.ev_gate_flip`` evidence (``ev_gate_flip.decide``), or by
    the manual override (``ev_gate_flip_mode = on`` / legacy
    ``ev_gate_flip_approved``); ``ev_gate_flip_mode = off`` forces p_vote. None when
    no EV gate (reference profile)."""
    src = cfg.get("ev_gate_source")
    if src is None or not cfg.get("ev_gate"):
        return None, []
    if src == "auto":
        fitted = (benter or {}).get("source") == "outcomes"
        return EF.decide(dict(ev_gate_flip_mode=cfg.get("ev_gate_flip_mode"),
                              ev_gate_flip_approved=bool(cfg.get("ev_gate_flip_approved")),
                              ev_gate_flip_auto=cfg.get("ev_gate_flip_auto"),
                              outcomes_min_n=_BENTER["outcomes_min_n"]), fitted, state)
    return ("p_vote" if src == "p_vote" else "c"), [f"benter.ev_gate_source = {src}"]


def ev_gate_source_used(cfg: dict, benter: dict | None, state: dict | None = None) -> str | None:
    """The source half of ``ev_gate_decision``."""
    return ev_gate_decision(cfg, benter, state)[0]


def _ev_pick(c: dict, source: str | None) -> None:
    """Stamp ``ev_pick`` = EV of the pick-gate probability at the booked odds,
    ``q (1-Q) odds + Q - 1`` with q = p_vote or c (``ev_gate_source``), and
    ``p_gate`` = q itself (§23.11 D1: the display stake's zero test and its
    Value half-Kelly read that same q, never a different probability)."""
    if source is None:
        return
    q = c.get("p_vote") if source == "p_vote" else c.get("c")
    if q is None:
        q = c.get("p")
    push = c.get("push") or 0
    c["ev_gate_source"] = source
    c["p_gate"] = q
    c["ev_pick"] = q * (1 - push) * c["book_as"]["odds"] + push - 1


def run_method(events: list[dict], now: datetime, *, profile: str = "normative",
               banned: Iterable[Any] = (), method_state: Any = _DEFAULT_STATE,
               method_state_sha256: str | None = None, date: str | None = None,
               review_fn=None) -> dict:
    """The whole method over one sidecar. No wall clock; the only I/O is the
    §16.9 learned-state read when ``method_state`` is not passed.

    ``method_state``: the parsed ``contract/method_state.json`` (None = absent
    -> interim behaviour); omitted -> read from ``METHOD_STATE_PATH``. The
    reference profile never reads it.

    Returns the §12 envelope: ``METHOD_VERSION``, ``NOW``, ``profile``,
    ``calibration``, ``offsets``, ``recalibration``, ``benter``,
    ``method_state_sha256``, ``census``, ``slips``, ``records`` (one per
    sidecar event, sidecar order)."""
    cfg = _profile_cfg(profile)
    seven = bool(cfg.get("seven"))
    raw_by_id = {str(e.get("eventId")): e for e in events if isinstance(e, dict)}
    events, hygiene = live_events(events, now, profile)      # §23.10 (D4); reference: unchanged
    global _WP5_EVENTS
    _WP5_EVENTS = None if cfg["reference"] else events
    if cfg["reference"]:
        state, state_sha = None, None
    elif method_state is _DEFAULT_STATE:
        state, state_sha = load_method_state()
    else:
        state, state_sha = method_state, method_state_sha256
    # §23.14 WS10: the auto-flip reads method_state.selection_backtest. The
    # reference profile keeps the pre-plan behaviour and never binds it.
    SS.configure(None if cfg["reference"] else state, benter_params(state) if cfg["benter"] else None)
    MP.configure(None if cfg["reference"] else state, _P)   # §23.13 auto-promotion overlay
    display_only = set(cfg["display_only"])
    if not cfg["reference"] and h2h_dropped(state):
        display_only.add(SF.H2H)
    display_only = frozenset(display_only)
    now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    banned_ids = {str(b.get("eventId") if isinstance(b, dict) else b) for b in banned}
    group = cfg["league_mu_group"]
    wire = not cfg["reference"]          # §23.12: every PR C data hook is normative-only
    mus, gmu, nsamp = SF.league_mu(events, group, wiring=wire)
    tier_b = {} if cfg["goal_rich_tokens"] else _tier_b_leagues(events)
    cutoff = now + timedelta(minutes=_P["kickoff"]["analysis_min_minutes"])

    records: list[dict] = []
    pre: list[tuple[dict, dict, dict]] = []      # (record, event, families)
    for ev in events:
        key = SF.league_key(ev, group)
        mu = mus.get(key, gmu) if key is not None else gmu
        rec = dict(method_version=METHOD_VERSION, eventId=str(ev.get("eventId")), home=ev.get("home"),
                   away=ev.get("away"), league=ev.get("league"), leagueId=ev.get("leagueId"),
                   kickoff_utc=ev.get("kickoff_utc"), labels=labels_for(ev, cfg, tier_b),
                   # [intel §4.2] The raw sidecar block rides the record so `_stamp_intel`
                   # can read it without re-loading the sidecar. `None` when the master
                   # flag is down, `None` when the block is past its own TTL (§5.2) — both
                   # decided here, against the run clock, so the whole run shares one
                   # verdict and the delivered artifact is unchanged while flags are off.
                   intel=_intel_record_block(ev.get("intel"), now),
                   # [2026-10-21] XG_BACKED ("xG backed") reads this: does the
                   # fixture carry an xG pair at all (any tier)? The raw event is
                   # the only place that knows — the families table drops the
                   # proxy tiers by design (fam_xg wants REAL xG).
                   xg_present=SF.xg_pair_present(ev),
                   xg_src=("/".join(str(((ev.get("xg") or {}).get(s) or {}).get("src") or "")
                                    for s in ("home", "away")).strip("/") or None),
                   status="NO_BET", mu_league=float(mu), gmu=gmu, fh_share=None, calibration=None,
                   families={}, dq=None, pick=None, no_bet=None, candidates=[])
        if not cfg["reference"]:
            # WP5 (a): cup flag for goal-slip eligibility (normative-only; reference unchanged).
            _cup = MS.is_cup_fixture(ev.get("league"))
            rec["labels"]["cup"] = _cup
            if _cup:
                rec["labels"]["cup_exclusion"] = CUP_FIXTURE
        records.append(rec)
        ko = _parse_utc(ev.get("kickoff_utc"))
        if rec["eventId"] in banned_ids:
            rec["no_bet"] = dict(reason="BETTING_CLOSED", detail="banned by owner",
                                 closest_candidate=dict(why_rejected=["BANNED"], cat=None, side=None, type_key="(no selection)",
                                                        # §17.4: every closest_candidate carries the vote fields,
                                                        # even the placeholder that says nothing was scored
                                                        green_groups=[], p_vote=None, edge_vote=None,
                                                        detail="owner-banned fixture"))
            continue
        if ko is None or ko <= cutoff:
            # [R5] a closed fixture still reports WHY, instead of leaving the
            # census with a bare NONE: the closest record names the clock.
            rec["no_bet"] = dict(reason="BETTING_CLOSED",
                                 detail="kickoff unparseable" if ko is None else
                                 f"kickoff within {_P['kickoff']['analysis_min_minutes']} min of NOW or started",
                                 closest_candidate=dict(
                                     why_rejected=["KICKOFF_UNPARSEABLE" if ko is None else "KICKOFF_PASSED"],
                                     cat=None, side=None, type_key="(no selection)",
                                     # §17.4: a placeholder still carries the vote fields (empty), so no
                                     # reader has to know which no_bet path it is looking at
                                     green_groups=[], p_vote=None, edge_vote=None,
                                     detail="fixture closed before analysis — no candidate was scored"))
            continue
        if cfg["block_entity"] and _entity_mismatch(ev, cfg["entity_rule"]):
            # §23.10 (D4): possible wrong-team stats -> no pick, never analysed (live only).
            sides = SF.stats_of(ev).get("entityMismatchSides") or []
            rec["no_bet"] = dict(reason="DATA_ENTITY_MISMATCH",
                                 detail="sidecar stats flag a possible wrong-team match"
                                        + (" (" + ", ".join(map(str, sides)) + ")" if sides else ""),
                                 closest_candidate=None)
            continue
        fams, why_not = SF.build_families(ev, mu, now, h2h_fix=cfg["h2h_fix"], wiring=wire,
                                              season_min=cfg["season_min"])
        # §23.12 (E3): a league with a DIRECT baseline (stats.league) has a mu
        # sample even when no slate team row fed the estimator (verifier: gkey in mus).
        rec["dq"] = dq_of(ev, fams, key is not None and key in mus, wire)
        required = (SF.SEASON, SF.RECENT) if cfg["season_required"] else (SF.RECENT,)
        if any(k not in fams for k in required):
            detail = "; ".join(f"{k}: {v}" for k, v in why_not.items() if k in required)
            if (SF.RECENT not in fams and cfg["recent_max_age"] is not None
                    and SF.fam_recent(raw_by_id.get(rec["eventId"]) or ev, mu) is not None):
                detail += f" (rows older than {cfg['recent_max_age']} days ignored)"
                hygiene["recent5_lost_by_age"] = hygiene.get("recent5_lost_by_age", 0) + 1
            rec["no_bet"] = dict(reason="INSUFFICIENT_DATA", detail=detail, closest_candidate=None)
            rec["families"] = _fam_view(fams, why_not)
            continue
        if SF.SEASON not in fams:
            # §23.10 (D1): SeasonTable group not applicable; analysed on the other groups.
            rec["season_applicable"] = False
        rec["_why_not"] = why_not
        pre.append((rec, ev, fams))

    # §6.2-§6.4 calibration over the analysed fixtures (Context not built yet;
    # display-only families never enter a combined p, so not the targets either).
    targets = []
    for rec, ev, fams in pre:
        t = SC.target_row(ev)
        if t is not None:
            fm = {k: v for k, v in fams.items() if k not in display_only}
            targets.append((fm, *t, SF.fh_share(ev, wire)))
    cal = SC.calibrate(targets, coherent=cfg["coherent"])
    if cal["H"] is None:      # empty target set: identity scaling, stated (spec is silent)
        cal.update(H=1.0, rho=_P["calibration"]["rho_grid"][0], S=1.0, note="no calibration targets; identity")
    kfit = None
    if cfg["strength_gap"]:
        # §19.4: (H, rho, S) at kappa = 1 (above), kappa against the market's home-away gap, refit.
        rows = []
        for rec, ev, fams in pre:
            f12 = DS._fair_1x2(ev, cfg["devig"])
            if f12 is not None:
                rows.append(({k: v for k, v in fams.items() if k not in display_only}, f12[0], f12[2],
                             SF.fh_share(ev, wire)))
        kfit = SC.fit_kappa(rows, cal, cfg["coherent"])
        for rec, ev, fams in pre:
            SC.apply_kappa(fams, kfit["kappa"])
        if kfit["kappa"] != 1.0:
            cal2 = SC.calibrate(targets, coherent=cfg["coherent"])   # targets share the (now widened) dicts
            if cal2["H"] is not None:
                cal = cal2
        cal["kappa"] = kfit["kappa"]
    for rec, ev, fams in pre:
        SC.apply_calibration(fams, cal)
        if cfg["context"]:
            ctx = SF.fam_context(ev, fams.get(SF.SEASON))
            if ctx:
                fams[SF.CONTEXT] = ctx
            else:
                rec["_why_not"][SF.CONTEXT] = "no Context signal fires, or the signals disagree"
    if seven:
        # §23.12 (WS8): per fixture, which scraped data reached which consumer.
        _direct = SF.direct_league_mu(events, group)
        for rec, ev, fams in pre:
            rec["data_reach"] = data_reach(ev, fams, SF.league_key(ev, group) in _direct)

    # §4 scoring (raw) for every analysed fixture.
    # §23 (seven): no odds window, no slip-pool-only rows, no single-pick floor
    # split — every scored row is a single-pick candidate; SOP + floor ride the
    # candidate record. Legacy (reference / pre-seven) keeps the §18 low-floor
    # pool below.
    all_cands: list[dict] = []
    low_cands: list[dict] = []
    for rec, ev, fams in pre:
        sh = SF.fh_share(ev, wire)
        rec["fh_share"] = sh
        grids = {k: MS.family_grids(v["lh"], v["la"], cal["rho"], sh, coherent=cfg["coherent"])
                 for k, v in fams.items()}
        if seven:
            cands = MS.score_fixture(ev, fams, grids, reference=False, devig=cfg["devig"],
                                     display_only=display_only, now=now)
            proof = MS.ah_sign_proof(ev)
            rec["ah_sign_proof"] = proof
            for c in cands:
                # §23: allowed ids are never restricted (is_restricted not consulted live).
                c["restricted"] = bool(c.get("restricted"))
                # §19.3/§19.7: the EV gate is display + staking only (never a
                # pick/slip test); the pick gates read p_vote.
                c["ev_gate_applies"] = cfg["ev_gate_picks"]
                _seven_defaults(c)
            if "lambda" not in rec:              # §23 (E11): goal model means for the analyst packet
                lam = DS.fixture_lambdas(fams, display_only)
                if lam is not None:
                    rec["lambda"] = {"home": lam["home"], "away": lam["away"], "total": lam["home"] + lam["away"]}
            rec["_cands"], rec["_low"] = cands, []
            all_cands.extend(cands)
            continue
        floor = _REF["slips"]["low_odds_floor"] if cfg["eleven"] else None
        cands = MS.score_fixture(ev, fams, grids, reference=cfg["reference"], devig=cfg["devig"],
                                 display_only=display_only, odds_floor=floor,
                                 slip_rows=cfg["eleven"] or cfg["odds_floor_goalrich_over"])
        proof = MS.ah_sign_proof(ev)
        rec["ah_sign_proof"] = proof
        lam = DS.fixture_lambdas(fams, display_only) if (cfg["eleven"] or cfg["dc12"]) else None
        if cfg["eleven"]:
            rec["lambda"] = lam
        scr = DS.dc12_screen(ev, lam, cfg["devig"], now) if cfg["dc12"] else None
        if not cfg["reference"]:
            # WP5 (b): Over 3.5 asymmetric verdict per candidate (normative-only; the
            # candidate stays scored for closest/NO-BET reporting).
            for c in cands:
                if c.get("market_id") == "ou_o35":
                    _ok = MS.over35_asymmetry_ok(ev, events)
                    c["over35_ok"] = _ok
                    if not _ok:
                        c["goal_slip_exclusion"] = NO_ASYMMETRY
        for c in cands:
            c["restricted"] = bool(c.get("restricted")) or is_restricted(c["cat"], c["side"])
            if c["cat"] == "Asian Handicap":
                c["ah_blocked"] = not (proof["label_ok"] and proof["monotone_ok"])
            if scr is not None and c["market_id"] == "dc_12":
                c["dc12_screen"] = scr
        gr_floor = cfg["odds_floor_goalrich_over"] and rec["labels"]["goal_rich"]
        # WP1: the goal-rich low floor (1.15; params key retired 2026-10-15.1).
        low_floor = _BANKER_LOW_FLOOR
        for c in cands:
            # §19.5 + WP1: goal-rich Overs enter the single pool from the low floor;
            # the sub-1.25 goal-rich Overs (ou_o05 / fh_o05) never enter it otherwise.
            if gr_floor and c["market_id"] in GOALRICH_OVER:
                c["_single"] = c["odds"] >= low_floor
            elif c["market_id"] in ("ou_o05", "fh_o05"):
                c["_single"] = False
            else:
                c["_single"] = not c.get("slip_only") and c["odds"] >= _REF["odds_min"]
            if cfg["km_lowest_odds"]:
                c["goal_pref"] = int(rec["labels"]["goal_rich"] and DS.is_goal_market_181(c["market_id"]))
                c["ev_gate_applies"] = cfg["ev_gate_picks"]
        main = [c for c in cands if c.pop("_single")] if cands else []
        main_ids = {id(c) for c in main}
        low = [c for c in cands if id(c) not in main_ids]
        for c in low:
            c["slip_pool_only"] = True
        rec["_cands"], rec["_low"] = main, low
        all_cands.extend(main)
        low_cands.extend(low)

    # §6.5 de-bias (reference) or §16.4 logit recalibration (normative), §7 /
    # §16.3 votes, §16.6 Benter gate probability + EV gate.
    offsets = SC.debias_offsets(all_cands)
    recal = (SC.fit_recalibration(all_cands, state, interim="identity" if cfg["identity_votes"] else "slate")
             if cfg["recal"] == "logit" else None)
    benter = benter_params(state) if cfg["benter"] else None
    ev_src, ev_why = ev_gate_decision(cfg, benter, state)   # §23.10 (D3 amended) + §23.14a
    shrink = shrink_weights(state) if cfg["shrink"] else None
    # §18.1 slip-pool-only candidates: a type is selectable when the whole scored
    # set (single-pick pool + slip pool) holds >= debias_min_n of it.
    union_n: dict[str, int] = {}
    for c in all_cands + low_cands:
        union_n[c["type_key"]] = union_n.get(c["type_key"], 0) + 1
    for c in all_cands + low_cands:
        if c.get("slip_pool_only"):
            c["selectable"] = union_n[c["type_key"]] >= _P["calibration"]["debias_min_n"]
            if recal is not None:
                SC.apply_recalibration(c, recal[c["recal_class"]])
            else:
                SC.apply_debias(c, None)
        else:
            o = offsets[c["type_key"]]
            c["selectable"] = o["selectable"]
            if recal is not None:
                SC.apply_recalibration(c, recal[c["recal_class"]])
            else:
                SC.apply_debias(c, o["offset"])
        votes(c, groups=cfg["groups"])
        if cfg["groups"] and "dc12_screen" in c:
            _add_draw_group(c)
        # §17.1: p_vote (flags, groups, veto, rank) = the §16.4 recalibrated p;
        # p_val (edge, p_min, c, EV, EV_gate, stakes, slips) = p_raw shrunk toward fair.
        c["p_vote"], c["edge_vote"] = c["p"], c["edge"]
        if shrink is not None:
            k = shrink_class(c, cfg["ah_class"])
            c["shrink_class"], c["w"] = k, shrink[k]["w_used"]
            c["p"] = SC.shrink_to_market(c["p_raw"], c["fair"], c["w"])
            c["edge"] = c["p"] - c["fair"]
            if cfg["pick_edge_on_vote"]:
                # §19.7: the pick gates read p_vote; ``edge`` = p_vote - fair, ``edge_val`` = p_val - fair.
                c["gate_on"], c["edge_val"], c["edge"] = "p_vote", c["edge"], c["edge_vote"]
        c["ev"] = c["p"] * (1 - c["push"]) * c["odds"] + c["push"] - 1
        c["c"] = c["ev_gate"] = None
        if benter is not None:
            c["c"] = benter_c(c["p"], c["fair"], benter["alpha"], benter["beta"])
        if cfg["ev_gate"]:
            cc = c["c"] if c["c"] is not None else c["p"]
            c["ev_gate"] = cc * (1 - c["push"]) * c["book_as"]["odds"] + c["push"] - 1
            _ev_pick(c, ev_src)

    if not cfg["reference"]:
        # WP4+WP7 (normative-only): the away-side bars over each fixture's scored
        # legs (votes now known). Refused legs stay scored; the verdict rides the
        # candidate for the single pools, the slip wrapper and closest reporting.
        for rec, ev, fams in pre:
            for c in rec["_cands"] + rec["_low"]:
                _ok, _reason = MS.team_gate_ok(
                    ev, c.get("market_id"), edge_vote=c.get("edge_vote"), odds=c.get("odds"),
                    fair=c.get("fair"), table_green=("Table" in (c.get("green") or [])))
                c["team_gate_ok"] = _ok
                c["team_gate_reason"] = _reason

    if cfg["corners_slip"]:                      # §20.2-§20.7 corner candidates per analysed fixture
        for rec, ev, fams in pre:
            rec["corners"] = CS.score_corners(ev, cfg["devig"], (recal or {}).get("C"),
                                              shrink["C"]["w_used"] if shrink else None,
                                              benter=benter, method_state=state)
    if seven:
        # §23 (§7.2, §7.6 step 6): corner candidates join the main pool (their
        # votes are already computed — never through votes()/recalibration).
        # Like goal candidates under §19.7, the pick gates read p_vote.
        for rec, ev, fams in pre:
            blk = rec.get("corners") or {}
            elig = bool(blk.get("eligible"))
            for cc in blk.get("candidates") or []:
                m = _corner_as_candidate(rec, cc, elig)
                # §23 (E10): Benter c / EV gate exactly as the goal candidates get
                # them (display + staking only; ev_gate_applies = ev_gate_picks).
                m["c"] = benter_c(m["p"], m["fair"], benter["alpha"], benter["beta"]) if benter is not None else None
                m["ev_gate"] = None
                if cfg["ev_gate"]:
                    _cc = m["c"] if m["c"] is not None else m["p"]
                    m["ev_gate"] = _cc * (1 - m["push"]) * m["book_as"]["odds"] + m["push"] - 1
                    _ev_pick(m, ev_src)
                m["ev_gate_applies"] = cfg["ev_gate_picks"]
                _seven_defaults(m)
                if shrink is not None:
                    m["shrink_class"], m["w"] = "C", shrink["C"]["w_used"]
                if cfg["pick_edge_on_vote"]:
                    m["gate_on"], m["edge_val"], m["edge"] = "p_vote", m["edge"], m["edge_vote"]
                rec["_cands"].append(m)

    if seven:
        # §23.13 (WS9-C, owner activation 2026-10-21): the count-market pool —
        # corner extras (Unders, handicap, corners 1X2, 1H corners) and the
        # match specials. Each candidate's track comes from the contract's
        # longest-prefix market status; live families are eligible, any
        # still-shadow family stays out of real slips (WS9-F).
        for rec, ev, fams in pre:
            blk = _COUNTS.score_counts(ev, cfg["devig"], (recal or {}).get("C"),
                                       shrink["C"]["w_used"] if shrink else None,
                                       benter=benter, method_state=state)
            rec["counts"] = blk
            for cc in blk.get("candidates") or []:
                m = _corner_as_candidate(rec, cc, True, cls="N")
                m["c"] = benter_c(m["p"], m["fair"], benter["alpha"], benter["beta"]) if benter is not None else None
                m["ev_gate"] = None
                if cfg["ev_gate"]:
                    _cc = m["c"] if m["c"] is not None else m["p"]
                    m["ev_gate"] = _cc * (1 - m["push"]) * m["book_as"]["odds"] + m["push"] - 1
                    _ev_pick(m, ev_src)
                m["ev_gate_applies"] = cfg["ev_gate_picks"]
                m["gate_on"], m["edge_val"], m["edge"] = "p_vote", m["edge"], m["edge_vote"]
                _seven_defaults(m)
                rec["_cands"].append(m)

    def _settle(rec, ev, fams, census):
        # [2026-10-22 audit R1, owner-approved] No count family sets the board
        # on a hand-set overdispersion constant. Edge above the cap is withdrawn
        # (not hidden: `edge_capped_from` keeps the claim) and the pick can no
        # longer be STRONG — the two facts the audit asked to be visible.
        _capped = RC.cap_unfitted_edges(rec["_cands"], RC.phi_fit_cached())
        if _capped:
            rec["edge_capped"] = _capped
        # [R5] every candidate carries up to three rejection codes, not just the
        # closest one — this is what makes "why was this not picked?" answerable
        # per candidate instead of per fixture.
        for _c in rec["_cands"]:
            if "why_rejected" not in _c:
                _c["why_rejected"] = RC.why_codes(
                    _c, lambda _x, _l=rec["labels"]: why_rejected(_x, _l, banker=False))
        ch = choose(rec["_cands"], cfg, rec["labels"], rec)
        if ch.get("pick") is not None and ch["pick"].get("tier_cap") == "SUPPORTED":
            ch["tier"] = "SUPPORTED"     # R1: an unfitted count stat cannot be STRONG
        # [§7 Phase 5] `choose` computes the intel verdict, but the record is what
        # `select_board` builds the board from — a verdict left on `ch` reaches the
        # slate, the report and the audit as nothing at all (it did not, until here:
        # `test_intel_verdict.py` saw it because it calls `choose` directly). Copied
        # only when present, which is exactly when `intel.enabled`: row 6 sets no
        # verdict, so a flag-down slate keeps every key it had.
        for _ik in ("intelVerdict", "intelVerdictSource", "intelTo", "intelPrice"):
            if ch.get(_ik) is not None:
                rec[_ik] = ch[_ik]
        # [R2] the goal-model gap, on every fixture, every day: the directive's
        # own total-goal lambda beside the total the sidecar's xG implies. The
        # audit found this disagreement only by hand (A3); from here it is a
        # field the board renders. Reporting, not blending — the blend is the
        # other half of R2 and needs a backtest.
        try:
            _lams = [v["lh"] + v["la"] for k, v in (fams or {}).items()
                     if isinstance(v, dict) and v.get("lh") is not None and v.get("la") is not None
                     and k != SF.SHOTS_PROXY]
            if _lams:
                rec["goalGap"] = RC.goal_gap(sum(_lams) / len(_lams), None,
                                             RC.xg_total_from_sidecar(ev))
        except (KeyError, TypeError, ZeroDivisionError):
            pass
        if "_why_not" in rec:    # analysed record: init families={} must be filled (once)
            rec["families"] = _fam_view(fams, rec.pop("_why_not"))
        rec["calibration"] = dict(H=cal["H"], rho=cal["rho"], S=cal["S"], target_n=cal["target_n"],
                                  **({"kappa": cal["kappa"]} if "kappa" in cal else {}))
        rec.pop("pick", None)
        rec["_pick_cand"] = None
        # [Phase 2.1 — pivot census, instrumentation only] `ch["pivot"]` is the
        # pivot the DECISION made: it is built in exactly one place,
        # `choose` -> directive_select.py:1256 (a restricted top forcing a step
        # onto the AH ladder / another market), and the live seven path
        # (`_choose_seven`, lines 1321/1328/1331/1352) returns `pivot=None`
        # unconditionally -- that is WHY `pivotLegs` read 0 on every board while
        # 4,048 Under legs were read. The candidate-building side of the same
        # pivot is switched off earlier still: candidates.py:778 sets
        # `fire_pivot = False` in directive mode, so `census["pivot"]` (the
        # board's `pivotLegs`) is structurally 0 there too.
        #
        # Counting here and not in the renderer keeps the number on the decision:
        # admission is the existing `census["pivots"]` line below (same value,
        # same veto recompute), and `pivot_candidates` counts the legs the pivot
        # could have landed on -- an AH rung or a Draw-No-Bet leg, the landing
        # zone `directive_slips.py` R4 and `pivot.py` both name. Derived from the
        # candidate's own market identity, never a line list.
        def _on_pivot_zone(c: dict) -> bool:
            if str(c.get("market_type") or "").startswith(("ah_", "dnb")):
                return True
            cat = str(c.get("cat") or "")
            return cat == "Asian Handicap" or cat.lower().startswith("draw no bet")

        census["pivot_candidates"] += sum(1 for _c in rec["_cands"] if _on_pivot_zone(_c))
        if ch["pick"] is not None:
            c = ch["pick"]
            c["tier"] = ch["tier"]
            c["_pivot"] = ch["pivot"]
            rec["status"] = "PICK"
            rec["pick"] = dict(_cand_record(c), tier=ch["tier"], pivot=ch["pivot"])
            rec["_pick_cand"] = c
            rec["no_bet"] = None
            census[ch["tier"]] += 1
            census["pivots"] += int(ch["pivot"] is not None)
        else:
            rec["status"] = "NO_BET"
            rec["pick"] = None
            rec["no_bet"] = dict(reason=ch["reason"], detail=ch["detail"], closest_candidate=ch["closest"])
            # [§4.5 row 5] The pool stays on the record (the report and the audit have to
            # show what was refused), so the slip builder has to be told the fixture is
            # out. It reads this through `is_eligible`, the same gate everything else
            # uses; without it a vetoed fixture still lands in TOP39 and `select_board`
            # raises on `rec["pick"]["tier"]`. Found by the Phase 4 measurement, not by a
            # test — which is what the acceptance was for.
            if ch.get("intelVerdict") == "VETO":
                rec["intelVetoed"] = True
            census["NO_BET"] += 1
            census["no_bet_reasons"][ch["reason"]] = census["no_bet_reasons"].get(ch["reason"], 0) + 1
            head = (ch["closest"]["why_rejected"][0].split("(")[0] if ch["closest"] and ch["closest"]["why_rejected"]
                    else "NONE")
            census["closest_headline"][head] = census["closest_headline"].get(head, 0) + 1
        rec["candidates"] = [_cand_record(c) for c in rec["_cands"] + rec.pop("_low", [])]

    def _fresh_census():
        return {"events": len(events), "BETTING_CLOSED": 0, "INSUFFICIENT_DATA": 0,
                **({"DATA_ENTITY_MISMATCH": 0} if cfg["block_entity"] else {}), "analysed": len(pre),
                "STRONG": 0, "SUPPORTED": 0, "NO_BET": 0, "no_bet_reasons": {}, "closest_headline": {},
                "unmapped_market": 0, "unmapped_types": {},
                "under_leg_banned": 0, "under_leg_types": {},
                # [Phase 2.1] the same removal, split by family, so the board can
                # say WHICH rule deleted what instead of one opaque 2,162. All six
                # keys always exist (a zero family is a fact: "nothing was removed
                # here"), the same convention `family_census` keeps.
                "under_leg_banned_by_family": {f: 0 for f in ("goals", "team_totals", "halves",
                                                              "corners", "cards", "other")},
                # [Phase 2.1] `pivots` has always been counted (below) and has
                # been 0 on every live board. `pivot_candidates` counts, at that
                # same decision point, how many legs sat on the pivot's landing
                # zone, so "0 pivots" can be read as "nothing to pivot onto" or
                # "plenty to pivot onto, no pivot step" -- the two are different
                # bugs. Admission stays `pivots` (one source of truth: the audit's
                # veto recompute in directive_audit.py decrements it).
                "pivot_candidates": 0,
                "pivots": 0}

    census = _fresh_census()
    # [R8/R9] Candidate eligibility is settled ONCE, before the analyst sees a
    # pick. Filtering inside `_settle` made the analyst review provisional picks
    # the board later discarded, so a VETO on the real board leg never landed.
    for rec, _ev, _fams in pre:
        apply_boundary_guards(rec, census)
    # §23.14 (2026-10-19.1, WS10): stamp every candidate's group sample size
    # before the first selection, then attach the shadow alternative after the
    # real pick so the census can compare rank_R with the two-objective key.
    for rec, _ev, fams in pre:
        attach_group_n(fams, rec.get("_cands") or [])
    for rec, ev, fams in pre:
        _settle(rec, ev, fams, census)
    analyst_out = {"status": "off", "reviewed": 0, "verdicts": {}}
    if seven:
        # §23 (§7.6 steps 7-10): provisional eligibility (items 1-6) is already
        # on the candidates; provisional board + seven slips feed the analyst
        # hook; verdicts (item 8) and the direction rule (§6.3, step 9) apply to
        # the final eligible set; the board and slips are rebuilt (step 10).
        #
        # [2026-10-23 gate] Step 10 rebuilds from the pool the review just
        # touched, so it can promote a candidate the review never saw. One pass
        # therefore is not enough for the review to be about what SHIPS: the pass
        # repeats over the rebuilt set while the rebuild keeps naming legs no
        # verdict covers (`REVIEW_PASSES` cap; earlier legs are cache hits).
        _prov_date = date or now.date().isoformat()
        hook = review_fn if review_fn is not None else _review_off
        _served: set[str] = set()
        for _pass in range(REVIEW_PASSES):
            _prov_slips = DS.build_seven(records, _prov_date)
            _prov_ids = set(_leg_ids(_prov_slips))
            if _pass and not (_prov_ids - _served):
                break                    # the rebuild shipped nothing new: no second pass to pay for
            _served |= _prov_ids
            _prov = dict(METHOD_VERSION=METHOD_VERSION, profile=profile, seven=True,
                         slips=_prov_slips, slips_meta=DS.slips_meta(_prov_slips),
                         records=records, analyst=analyst_out)
            try:
                got = hook(_prov)
            except Exception as err:     # a broken hook never takes the run down
                got = {"status": "unavailable", "reviewed": 0, "verdicts": {},
                       "reason": f"{type(err).__name__}: {err}"[:200]}
            if isinstance(got, dict):
                _was = analyst_out.get("status")
                _now = got.get("status", "off")
                # verdicts ACCUMULATE across passes: a second pass may only ever
                # add legs, and a leg reviewed in pass 1 keeps its verdict.
                analyst_out["verdicts"] = {**(analyst_out.get("verdicts") or {}),
                                           **(got.get("verdicts") or {})}
                # a pass that came back short never upgrades an earlier pass's
                # coverage claim (and vice versa): coverage is worst-of.
                analyst_out["status"] = ("partial" if _was in ("on", "partial")
                                         and _now in ("partial", "unavailable") else _now)
                analyst_out["reviewed"] = len(analyst_out["verdicts"])
                # why the review was short, and how many legs it was meant to read
                # (the report's "reviewed N of M" and "not available (reason)")
                for extra in ("reason", "shortlisted"):
                    if got.get(extra) is not None:
                        analyst_out[extra] = got[extra]
            apply_analyst_verdicts([r for r, _, _ in pre], analyst_out.get("verdicts"))
            if _P["sop"].get("direction_rule", True):      # §23 (E8): P.sop.direction_rule switch
                for rec, ev, fams in pre:
                    apply_direction_rule(rec)
            _prev_census = census
            census = _fresh_census()
            # [R8/R9] The reset above is deliberate (counters must not double). The
            # guard counters must not be thrown away with it: the provisional pass
            # already removed the unmapped and Under-leg markets.
            RC.carry_guard_counts(census, _prev_census)
            # [Phase 2.1] `GUARD_COUNTERS` carries `under_leg_banned` and
            # `under_leg_types`; the family split is the third counter the reset
            # must not zero, or the split would stop summing to the total beside
            # it (a receipt that under-counts is worse than none). `pivot_candidates`
            # is deliberately NOT carried: it is recomputed per fixture by the
            # `_settle` loop below, exactly like `pivots`/`STRONG`/`NO_BET`.
            _fam_prev = _prev_census.get("under_leg_banned_by_family") or {}
            _fam_now = census.setdefault("under_leg_banned_by_family", {})
            for _f, _n in _fam_prev.items():
                _fam_now[_f] = _fam_now.get(_f, 0) + int(_n or 0)
            for rec, ev, fams in pre:
                _settle(rec, ev, fams, census)
            if analyst_out["status"] in ("off", "replay", "unavailable"):
                break                    # nothing was reviewed: another pass cannot differ

    for rec in records:
        if rec["no_bet"] and rec["no_bet"]["reason"] in ("BETTING_CLOSED", "INSUFFICIENT_DATA",
                                                         "DATA_ENTITY_MISMATCH"):
            census[rec["no_bet"]["reason"]] += 1
    if seven:
        # §23.14 (WS10): the shadow alternative, logged next to the real pick so
        # the backfill backtest can compare rank_R with the two-objective key
        # without changing a single live pick (selection.mode = shadow).
        same = differ = none = 0
        for rec, _ev, _fams in pre:
            pool = [c for c in rec.get("_cands") or [] if is_eligible(c, rec)]
            alt = SS.best_fixture(pool, rec)
            pk = rec.get("pick")
            if alt is None:
                none += 1
                rec["selection_shadow"] = dict(mode=SS.mode(), choice=None)
                continue
            rec["selection_shadow"] = SS.describe(rec, alt)
            if pk is not None and rec["selection_shadow"]["type_key"] == pk.get("type_key"):
                same += 1
            elif pk is not None:
                differ += 1
        census["selection"] = dict(mode=SS.mode(), same=same, differ=differ, none=none)
    if seven:
        # §23 (E7): SOP screens that raised (pass-through, counted per run).
        census["sop_errors"] = sum(1 for rec in records for c in rec.get("_cands") or []
                                   if c.get("sop_error"))
        # §23.15: the Under 3.5 / 4.5 low-scoring-environment screen (LOW_ENV).
        _ue = dict(checked=0, failed=0, failed_fair=0, failed_season=0, failed_recent5=0)
        for rec in records:
            for c in rec.get("_cands") or []:
                info = (c.get("sop_detail") or {}).get("LOW_ENV")
                if not isinstance(info, dict):
                    continue
                why = info.get("failed_on") or []
                _ue["checked"] += 1
                _ue["failed"] += int(bool(why))
                _ue["failed_fair"] += int("fair" in why)
                _ue["failed_season"] += int("Season" in why)
                _ue["failed_recent5"] += int("Recent5" in why)
        census["under_env"] = _ue
        # §23.12 (WS8): fixtures per consumer that received data (counts; detail per record).
        reach: dict[str, int] = {}
        for rec, _, _ in pre:
            for label in reach_labels(rec.get("data_reach") or {}):
                reach[label] = reach.get(label, 0) + 1
        census["data_reach"] = dict(sorted(reach.items()))
        # §23.10 census: D1 rescues, D3 EV-gate kills, D4 hygiene.
        ev_fx = ev_cands = 0
        if cfg["ev_gate_picks"]:
            for rec, _, _ in pre:
                killed = 0
                for c in rec.get("_cands") or []:
                    evp = c["ev_pick"] if "ev_pick" in c else c.get("ev_gate")
                    if c.get("ev_gate_applies") and evp is not None and evp < _G["ev_min"]:
                        c["ev_gate_applies"] = False
                        killed += int(is_eligible(c, rec))
                        c["ev_gate_applies"] = True
                ev_cands += killed
                ev_fx += int(killed > 0 and rec.get("pick") is None)
        census["season_not_applicable"] = sum(1 for rec, _, _ in pre if rec.get("season_applicable") is False)
        census["season_not_applicable_picked"] = sum(1 for rec, _, _ in pre
                                                     if rec.get("season_applicable") is False and rec.get("pick"))
        census["ev_gate_killed_candidates"] = ev_cands
        census["ev_gate_killed_fixtures"] = ev_fx
        census["ev_gate_source_used"] = ev_src
        census["ev_gate_source_reasons"] = list(ev_why)    # §23.14a: why that source is live
        census["data_hygiene"] = dict(recent_max_age_days=cfg["recent_max_age"],
                                      recent_rows_dropped_age=hygiene["recent_rows_dropped_age"],
                                      recent_undated=hygiene["recent_undated"],
                                      fixtures_with_stale_rows=hygiene["fixtures_with_stale_rows"],
                                      recent5_lost_by_age=hygiene.get("recent5_lost_by_age", 0),
                                      entity_mismatch_blocked=census.get("DATA_ENTITY_MISMATCH", 0))

    # §9-§10: rank + slips (pre-reprice). §23 (seven): no build_slips /
    # cap_walk — the board IS the TOP39 slip legs.
    board = None
    board_pos = {}
    if seven:
        slips = DS.build_seven(records, date or now.date().isoformat())
        board = list(slips["TOP39"])
        board_pos = {leg["eventId"]: i + 1 for i, leg in enumerate(board)}
        strong = supp = []
        # [2026-10-23 gate] These are the slips that SHIP, built after the last
        # review pass — so the pass cap can still have left legs no verdict names
        # (measured: 23/108 legs, 4/39 rows, §7 of the gate evidence). State
        # that in the artifact instead of letting an unreviewed leg read as
        # "reviewed, kept". A status that claims full coverage ("on") is re-derived
        # from the shipped set; a hook's own vocabulary ("ok", "replay") is left
        # exactly as it came back.
        _shipped = _leg_ids(slips)
        _verdicts = analyst_out.get("verdicts") or {}
        analyst_out["unreviewed"] = [lid for lid in _shipped if lid not in _verdicts]
        analyst_out["reviewed"] = len(_verdicts)
        # how many review passes the shipped set took: 1 = the first pass already
        # covered it, 2 = the rebuild named legs the first pass never saw.
        analyst_out["passes"] = _pass + 1
        analyst_out.setdefault("shortlisted", len(_shipped))
        if analyst_out.get("status") in ("on", "partial"):
            analyst_out["status"] = ("on" if _shipped and not analyst_out["unreviewed"]
                                     else ("partial" if _verdicts else "unavailable"))
    else:
        for rec in records:
            if rec.get("_pick_cand") is not None:
                rec["pick"] = rec["_pick_cand"]      # temporarily the live candidate for ranking
        slips, strong, supp = build_slips(records, cfg)
        if cfg["eleven"]:
            # §18: the eleven slips replace the five; the single-pick board (39 ceiling) keeps the old
            # ACCA39 walk as ``board`` (not a slip, not booked) for the slate rows.
            board = slips["ACCA39"]
            slips = DS.build_eleven(records, date or now.date().isoformat())
            if cfg["corners_slip"]:              # §20.8-§20.9
                slips[CS.KIND] = CS.build_corners_slip(records)
    pos = {id(r): i + 1 for i, (r, _) in enumerate(strong + supp)}
    memberships: dict[str, list[str]] = {}
    for name, legs in slips.items():
        for leg in legs:
            memberships.setdefault(leg["eventId"], []).append(name)
    for rec in records:
        c = rec.pop("_pick_cand", None)
        rec.pop("_cands", None)
        if c is None:
            continue
        if seven:
            _idx = next((i for i, x in enumerate(rec.get("candidates") or [])
                         if x.get("type_key") == c.get("type_key")), 0)
            rec["pick"] = dict(_cand_record(c), eventId=rec["eventId"], tier=c["tier"], pivot=rec_pivot(rec, c),
                               rank=dict(key=list(rank_R(rec, c, _idx)),
                                         position=board_pos.get(rec["eventId"])),
                               slips=memberships.get(rec["eventId"], []),
                               booking=dict(live_odds=None, bound_market=None, bound_selection=None, dropped_from=[]))
            continue
        rec["pick"] = dict(_cand_record(c), eventId=rec["eventId"], tier=c["tier"], pivot=rec_pivot(rec, c),
                           rank=dict(key=list(k_f(rec, c, cfg)), position=pos.get(id(rec))),
                           slips=memberships.get(rec["eventId"], []),
                           booking=dict(live_odds=None, bound_market=None, bound_selection=None, dropped_from=[]))
    # §23.13 (WS9-C/F): the shadow pool — every priced-but-unpromoted market
    # candidate of the run, flat and ranked, for the Shadow picks section and
    # the promotion ledger. Never a pick, never a slip leg, stake 0.
    shadow: list[dict] = []
    if seven:
        for rec in records:
            for c in rec.get("candidates") or []:
                if c.get("track") != "shadow":
                    continue
                shadow.append(dict(
                    eventId=rec["eventId"], home=rec["home"], away=rec["away"], league=rec.get("league"),
                    kickoff_utc=rec.get("kickoff_utc"), market_id=c["market_id"], cat=c["cat"],
                    side=c["side"], type_key=c["type_key"], cls=c.get("cls"), line=c.get("line"),
                    odds=c["odds"], fair=c["fair"], p=c["p"], p_vote=c.get("p_vote"),
                    g=c.get("edge_vote", c.get("edge")), green=list(c["green"]),
                    opposing=list(c["opposing"]), applicable=list(c["applicable"]),
                    groups=dict(c.get("groups") or {}), green_groups=list(c.get("green_groups") or []),
                    opposing_groups=list(c.get("opposing_groups") or []), track="shadow"))
        shadow.sort(key=lambda r: (r["kickoff_utc"] or "", r["eventId"], r["market_id"], r["side"]))
        _by_market: dict[str, int] = {}
        for r in shadow:
            key = MS.market_family(r["market_id"]) or r["market_id"]
            _by_market[key] = _by_market.get(key, 0) + 1
        census["shadow"] = dict(sorted(_by_market.items()))
        census["shadow_total"] = len(shadow)
        census["shadow_markets"] = len(_by_market)
        shadow_block = dict(candidates=shadow, by_market=dict(sorted(_by_market.items())),
                            total=len(shadow), markets=len(_by_market))
    else:
        shadow_block = dict(candidates=[], by_market={}, total=0, markets=0)
    offsets_out = {k: dict(offset=v["offset"] if recal is None else None, n=v["n"], selectable=v["selectable"])
                   for k, v in offsets.items()}
    out = dict(METHOD_VERSION=METHOD_VERSION, NOW=now.isoformat().replace("+00:00", "Z"), profile=profile,
                league_mu_group=group, gmu=gmu,
                calibration=dict(H=cal["H"], rho=cal["rho"], S=cal["S"], target_n=cal["target_n"],
                                 market_means=cal.get("market_means"), model_means=cal.get("model_means"),
                                 **({"kappa": cal["kappa"], "kappa_fit": kfit} if kfit is not None else {})),
                offsets=offsets_out, recalibration=recal, benter=benter,
                method_state_sha256=state_sha,
                referee_store_sha256=_COUNTS.referee_store_sha256(),
                method=dict(devig=cfg["devig"], halves_coherent=cfg["coherent"], evidence_groups=cfg["groups"],
                            ev_gate=cfg["ev_gate"], h2h_fix=cfg["h2h_fix"], display_only=sorted(display_only),
                            recalibration=cfg["recal"]),
                census=census, slips=slips, records=records)
    if seven:                                    # §23 (§7.6 step 10 output)
        out["seven"] = True
        out["allowed_markets"] = {"ids": list(_AM.get("ids", ())),
                                  "prefixes": list(_AM.get("prefixes", ())),
                                  "corner_prefixes": list(_AM.get("corner_prefixes", ()))}
        out["analyst"] = analyst_out
        out["board"] = board
        out["shadow"] = shadow_block
        out["slips_meta"] = DS.slips_meta(slips)
        out["method"].update(seven=True, eleven_slips=False, dc12=False)
    if shrink is not None:                       # §17 stamps (normative only; reference envelope unchanged)
        out["shrink"] = shrink
        out["method"].update(shrink_to_market=True, ah_class=cfg["ah_class"])
    if cfg["eleven"]:                            # §18.4
        out["board"] = board
        out["slips_meta"] = DS.slips_meta(slips)
        out["method"].update(eleven_slips=True, dc12=cfg["dc12"])
        if cfg["corners_slip"]:
            out["method"]["corners_slip"] = True
    if not cfg["reference"]:                     # §19 switches in force
        out["method"].update(season_required=cfg["season_required"], season_games_min=cfg["season_min"],
                             supported_min_green=_G.get("supported_min_green"),
                             recent_max_age_days=cfg["recent_max_age"], block_entity_mismatch=cfg["block_entity"],
                             entity_mismatch_rule=cfg["entity_rule"], ev_gate_source=cfg["ev_gate_source"],
                             ev_gate_source_used=ev_src, ev_gate_source_reasons=list(ev_why),
                             ev_gate_flip_mode=cfg["ev_gate_flip_mode"])
        out["method"].update(identity_votes=cfg["identity_votes"], ev_gate_picks=cfg["ev_gate_picks"],
                             strength_gap=cfg["strength_gap"], odds_floor_goalrich_over=cfg["odds_floor_goalrich_over"],
                             km_lowest_odds=cfg["km_lowest_odds"], kf_market_chance=cfg["kf_market_chance"],
                             pick_edge_on_vote=cfg["pick_edge_on_vote"])
        DS.stamp_memberships(out)
    elif cfg["slips17"]:
        out["slips_meta"] = slips_meta(slips, records)
    return out


def rec_pivot(rec: dict, c: dict) -> dict | None:
    return c.get("_pivot")


def _fam_view(fams: dict, why_not: dict) -> dict:
    out = {}
    for k in SF.FAMILY_ORDER:
        if k in fams:
            v = fams[k]
            out[k] = dict(applicable=True, lh=v["lh"], la=v["la"], w=v["w"], n=v["n"], reason_if_not=None)
        elif k in why_not:
            out[k] = dict(applicable=False, lh=None, la=None, w=None, n=None, reason_if_not=why_not[k])
    return out


# ── adapter for run.py (directive branch) ────────────────────────────────────
def _contract_row(rec: dict, track: str) -> dict:
    """A ``selection._contract_row``-shaped row for ``report.rows_from_selection``."""
    pk = rec["pick"]
    # §23.11 (D1): the stake's zero test and its Value half-Kelly read the pick-gate
    # probability / EV (``p_gate`` / ``ev_pick``, §23.10 D3), not p_val and ev_gate.
    p_st = pk.get("p_gate", pk["p"])
    ev_st = pk.get("ev_pick", pk.get("ev_gate"))
    kelly = push_aware_kelly(p_st * (1 - pk["push"]), pk["push"], pk["odds"])
    stake = display_stake(p_st, pk["push"], pk["odds"], track, pk["pivot"] is not None, ev_st)
    return {
        "fixture_id": rec["eventId"], "market_type": pk["contract_market_type"],
        # "Over/Under Over 2.5" would read as an Under row to the audit's label
        # scan, so the full-time total is labelled by its side alone.
        "label": pk["side"] if pk["cat"] == "Over/Under" else f"{pk['cat']} {pk['side']}",
        "odds": pk["odds"], "p_ship": pk["p"], "p_blend": pk["p"], "q_fair": pk["fair"], "p_push": pk["push"],
        "edge": pk["edge"], "ev_ship": pk["ev"], "ev_used": pk["ev"], "margin": None,
        "dqs": rec["dq"]["score"] if rec.get("dq") else None, "kickoff_utc": rec["kickoff_utc"],
        "c": len(pk["green"]), "x": len(pk["opposing"]), "is_under": False,
        "is_pivot": pk["pivot"] is not None, "gate_reasons": [], "track": track, "tier": pk["tier"],
        "stake_pct": stake, "kelly_fraction": kelly, "side": pk["side"],
        "home": rec["home"], "away": rec["away"], "league": rec["league"],
        "method": dict(type_key=pk["type_key"], green=pk["green"], opposing=pk["opposing"],
                       applicable=pk["applicable"], rank=pk["rank"], slips=pk["slips"], pivot=pk["pivot"],
                       book_as=pk["book_as"], method_version=METHOD_VERSION,
                       # WP-2.1: the verifier re-derives the displayed stake from these
                       # two pick-gate fields, never from the stake value itself.
                       p_gate=p_st, ev_pick=ev_st,
                       **({"p_vote": pk["p_vote"], "p_val": pk["p"], "w": pk["w"], "shrink_class": pk["shrink_class"]}
                          if "w" in pk else {}),
                       **({"edge_val": pk["edge_val"]} if "edge_val" in pk else {})),
    }


#: Display-only stake (the method has no staking rule and gates nothing on it):
#: the slate schema's conventions (contract/slate.schema.json ``stakePct``):
#: Supported 0%, pivot 0.25%, Banker flat 0.5%, Value half-Kelly (5% Kelly cap)
#: shown at most 2%.
_P_STAKE_CAP_PCT = 2.0


def display_stake(p: float, push: float, odds: float, track: str, is_pivot: bool,
                  ev_gate: float | None = None) -> float:
    # §19.8 as amended by §23.11 (D1): the pick stays on the board, but no stake when
    # its staking EV (``ev_pick``, the EV of the probability the pick gate used —
    # p_vote or c, §23.10 D3) is below ``gates.ev_min``. ``p`` is that same
    # probability (``p_gate``), so the Value half-Kelly runs on the pick-gate value.
    # ``None`` (reference profile: no Benter gate) keeps the stake unchanged.
    if track == "supported" or (ev_gate is not None and ev_gate < _G["ev_min"]):
        return 0.0
    if is_pivot:
        return 0.25
    if track == "banker":
        return 0.5
    kelly = push_aware_kelly(p * (1 - push), push, odds)
    return min(_P_STAKE_CAP_PCT, 100.0 * min(KELLY_CAP, KELLY_MULTIPLIER * kelly))


def select_board(result: dict) -> dict:
    """``run_method`` result -> the ``select_board`` shape run.py consumes
    (``status``/``reason``/``rows``/``supported``/``dropped``/``census``/``no_bet``).
    ``rows`` = the STRONG legs of the 39-acca (track ``banker`` when also on the
    Bankers slip, else ``value``); ``supported`` = its SUPPORTED filler legs."""
    by_id = {r["eventId"]: r for r in result["records"]}
    if result.get("seven") or "TOP39" in (result.get("slips") or {}):
        # §23 (seven): the board IS the Top best 39 slip legs; banker track =
        # also on Elite / Bankers. STRONG/SUPPORTED split by each leg's tier.
        bankers = {leg["eventId"] for leg in result["slips"].get("ELITE_BANKERS") or []}
        acca = result["slips"]["TOP39"]
    else:
        # §18: the normative envelope has no BANKERS / ACCA39 slip; the board is ``result["board"]``.
        bankers = {leg["eventId"] for leg in result["slips"].get("BANKERS") or []}
        acca = result["slips"]["ACCA39"] if "ACCA39" in result["slips"] else (result.get("board") or [])
    rows, supported = [], []
    for leg in acca:
        rec = by_id[leg["eventId"]]
        if rec["pick"]["tier"] == "STRONG":
            rows.append(_contract_row(rec, "banker" if rec["eventId"] in bankers else "value"))
        else:
            supported.append(_contract_row(rec, "supported"))
    in_acca = {leg["eventId"] for leg in acca}
    dropped = [{"fixture_id": r["eventId"], "label": f"{r['pick']['cat']} {r['pick']['side']}",
                "reason": "slate_full", "detail": "39-acca ceiling or type cap (a ceiling, never a quota)"}
               for r in result["records"] if r["pick"] and r["eventId"] not in in_acca]
    no_bet = [{"fixture_id": r["eventId"], "fixture": f"{r['home']} v {r['away']}",
               "kickoff_utc": r["kickoff_utc"], "league": r["league"], "reason": r["no_bet"]["reason"],
               "detail": r["no_bet"]["detail"], "closest_candidate": r["no_bet"]["closest_candidate"]}
              for r in result["records"] if r["no_bet"]]
    cen = result["census"]
    census = {"analysed": cen["analysed"], "strong": cen["STRONG"], "supported": cen["SUPPORTED"],
              "rows": len(rows), "supported_rows": len(supported), "pivots": cen["pivots"],
              # [Phase 2.1] `pivots` (run.py's `pivotLegs`) stays as it was and now
              # reads beside the two numbers that explain it: how many legs sat on
              # the pivot's landing zone (`pivotCandidates`) and how many pivots
              # were admitted (`pivotAdmitted`, mirroring `pivots` so the audit's
              # veto recompute stays the single source of truth). "0 admitted
              # against N candidates" is a missing pivot step; "0 admitted against
              # 0 candidates" is a missing landing zone -- two different bugs.
              "pivotCandidates": int(cen.get("pivot_candidates") or 0),
              "pivotAdmitted": int(cen.get("pivots") or 0),
              # [R8/R9] the boundary guards' receipts. This dict is a hand-built
              # subset of the raw census, so a counter that is not listed here
              # never reaches the slate and the board reports "0 removed" while
              # having removed thousands (measured 2026-10-22: 5,747 + 590).
              "unmapped_market": int(cen.get("unmapped_market") or 0),
              "unmapped_types": dict(cen.get("unmapped_types") or {}),
              "under_leg_banned": int(cen.get("under_leg_banned") or 0),
              "under_leg_types": dict(cen.get("under_leg_types") or {}),
              # [Phase 2.1] the same removal split by family, beside the total it
              # sums to. All six families are printed even at zero: the point of
              # the split is to show which rule deleted what, and an omitted
              # family reads as "we looked" when it means "nothing was removed".
              "under_leg_banned_by_family": {
                  f: int((cen.get("under_leg_banned_by_family") or {}).get(f) or 0)
                  for f in ("goals", "team_totals", "halves", "corners", "cards", "other")},
              "no_bet": dict(sorted(cen["no_bet_reasons"].items())), "gated": {}}
    if rows:
        return {"status": "OK", "reason": None, "rows": rows, "supported": supported, "dropped": dropped,
                "census": census, "no_bet": no_bet}
    reasons = cen["no_bet_reasons"]
    reason = ("no fixtures analysed" if not cen["analysed"] else
              "no STRONG pick on any fixture" + (f" ({', '.join(f'{k}={v}' for k, v in sorted(reasons.items()))})"
                                                 if reasons else ""))
    return {"status": "NO_BET", "reason": reason, "rows": [], "supported": supported, "dropped": dropped,
            "census": census, "no_bet": no_bet}


__all__ = ["PROFILES", "CEILING", "NO_BET_REASONS", "LEGACY_REASON_MAP", "is_restricted", "run_method",
           "select_board", "choose", "why_rejected", "k_m", "k_f", "best_of", "is_strong", "is_supported",
           "is_eligible", "rank_R", "apply_direction_rule", "apply_analyst_verdicts",
           "cap_walk", "contract_market_type", "count_contract_type", "is_count_contract_type",
           "is_derived_contract_type", "EXTRA_DERIVED_TYPES", "group_votes", "counts", "benter_c",
           "benter_params",
           "h2h_dropped", "load_method_state", "GROUPS", "METHOD_STATE_PATH", "shrink_weights",
           "shrink_class", "slip_limits", "slips_meta", "LONG_SHOT_SLIPS", "is_goal_market",
           "banker_eligible", "banker_reasons", "ah_best", "BANKER_LOW_IDS", "GOALRICH_OVER"]
