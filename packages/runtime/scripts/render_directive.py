"""Directive-mode (green-flag-first) daily report for ORACLE.

[W6, owner decision D18] `render_top39_html.py` hands a directive board to this
module. A directive board is one that the Python method engine wrote: the slate
`slate_{date}.json` plus the per-fixture method records `method_{date}.json`
(spec: docs/method/ORACLE_METHOD.md section 12) and, optionally, the verifier
verdict `verify_{date}.json` and a booking file with the slip codes.

Plain English: the old report grew around a different engine. This module draws
the new board for a reader who is not technical. It shows what was picked, why
(which data sources agreed), what was refused and why, and whether the second,
independent checker agreed.

Design rules:
  - Every count and number on the page is computed from the JSON. Nothing is
    typed in by hand, so the page cannot disagree with the data.
  - Thresholds (edge limits, caps, kickoff buffer) come from
    contract/method_params.json, the same file the engines read.
  - The page needs no network: one HTML file, inline CSS, inline vanilla JS.
    Without JavaScript every section still shows. JavaScript adds filters,
    column sorting and expand / collapse.
  - Each fixture is drawn once: one summary row, one card.
"""
from __future__ import annotations

import html as _html
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone

#: Stamped into the page and the QC file for every directive board.
RENDERER_VERSION = "directive-5"

SLIP_ORDER = ("BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL")
#: [§17.3] Reported but not booked unless ORACLE_BOOK_LONG_SHOTS is on.
LONG_SHOT_SLIPS = ("ACCA39", "FULL")
#: [§16.11] Display name of the BANKERS slip. The data key stays BANKERS.
BANKERS_LABEL = "Shortest-priced, all sources agree"
SLIP_LABELS = {
    "BANKERS": BANKERS_LABEL,
    "GOALS": "Goals",
    "GOALRICH": "Goal-rich",
    "ACCA39": "39-acca",
    "FULL": "Full board",
}
#: [§18, METHOD_VERSION 2026-10-12.2] The daily slips (the eleven plus CORNERS and
#: [WP1] BHU15_NO), in delivery order. A
#: method file is read as an eleven-slip file when it holds any of these keys; a file from before
#: CORNERS has no such key and shows that slip empty. The older five (above) stay for the reference
#: profile.
SLIP_ORDER_ELEVEN = (
    "ELITE",
    "GOALS_RICH",
    "OVER15",
    "AH",
    "INSURANCE",
    "MORNING",
    "EVENING",
    "LONGSHOTS",
    "RANDOM",
    "GOALS_FAV",
    "DC12",
    "CORNERS",
    "BHU15_NO",
)
SLIP_LABELS_ELEVEN = {
    "ELITE": "Elite Gate",
    "GOALS_RICH": "Goals rich",
    "OVER15": "Over 1.5",
    "AH": "Asian Handicap",
    "INSURANCE": "Insurance",
    "MORNING": "Morning kickoffs 10:00-14:00 UTC",
    "EVENING": "Evening kickoffs 14:00+ UTC",
    "LONGSHOTS": "Long shots, odds 1.60+",
    "RANDOM": "Random draw",
    "GOALS_FAV": "Goals favourites, odds under 1.20",
    "DC12": "Double Chance Home or Away",
    "CORNERS": "Corners Only",
    "BHU15_NO": "Both Halves Under 1.5 No",
}
#: [HFPTS 2026-10-29] Booking-code key of a slip's Core code: `<KIND>_CORE` (the top legs of the
#: slip until P(all win) < 5% or 15 legs). The Full code keeps the plain `<KIND>` key.
CORE_SUFFIX = "_CORE"
#: Label of the TOP39 slip under the HFPTS engine (the kind key stays TOP39; 40 legs).
TOP40_LABEL = "Top best 40"
#: Slips that may hold a leg below the usual odds floor (§18.1: `slips.low_odds_floor`).
LOW_FLOOR_SLIPS = ("OVER15", "GOALS_FAV")
#: [§23, METHOD_VERSION 2026-10-15.1 + §23.13, METHOD_VERSION 2026-10-18.1 PR D WS9-G] The seven
#: slips, in the owner's order, followed by the four themed slips of the market expansion. This
#: tuple is now only the FALLBACK order: `slip_kinds` reads the engine's own `slips` keys first and
#: `contract/method_params.json` `slips.kinds` second, so a board that ships one slip more draws it
#: without a renderer change. The thirteen older keys above stay only so that older method files
#: draw as they did.
SLIP_ORDER_SEVEN = (
    "ELITE_BANKERS",
    "TOP39",
    "BTTS_GG",
    "GOALS_ONLY",
    "CORNERS_OVER",
    "MORNING_KO",
    "EVENING_KO",
    "HALVES",
    "DEFENCE",
    "RESULTS",
    "SPECIALS",
    "XG_BACKED",
)
#: The §23.5 seven slips alone: the keys that mark a method file as a seven-slip file.
SLIP_KEYS_SEVEN = SLIP_ORDER_SEVEN[:7]
#: [§23.13, WS9-G] The four themed slips. Each draws only the markets whose contract
#: `markets.<id>.slip_eligible` names it, and each waits on a market promotion while those markets
#: are still `shadow`.
THEMED_SLIPS = SLIP_ORDER_SEVEN[7:]
SLIP_LABELS_SEVEN = {
    "ELITE_BANKERS": "Elite / Bankers",
    "TOP39": "Top best 39",
    "BTTS_GG": "BTTS/GG",
    "GOALS_ONLY": "Goals",
    "CORNERS_OVER": "Corners",
    "MORNING_KO": "Morning kickoffs",
    "EVENING_KO": "Evening kickoffs",
    "HALVES": "Halves",
    "DEFENCE": "Defence",
    "RESULTS": "Results",
    "SPECIALS": "Specials",
    "XG_BACKED": "xG backed",
    "RANDOM_25": "Random 25",
}
#: [HFPTS 2026-11-02] The ten slips of the HFPTS engine, in the order the report draws them. Used
#: when the method file carries RANDOM_25 (the marker of the ten-slip engine); every slip also has a
#: `<KIND>_CORE` code. DEFENCE / SPECIALS / XG_BACKED are gone from that engine and stay in the
#: tuples above only so that older method files draw as they did.
SLIP_ORDER_HFPTS = (
    "ELITE_BANKERS",
    "TOP39",
    "BTTS_GG",
    "GOALS_ONLY",
    "CORNERS_OVER",
    "HALVES",
    "RESULTS",
    "RANDOM_25",
    "MORNING_KO",
    "EVENING_KO",
    "LOWCONF",   # [2026-11-04 owner decision Q5] the Lower confidence code, drawn last
)
SLIP_LABELS_HFPTS = {
    "ELITE_BANKERS": "Bankers Core",
    "TOP39": "Top best 40",
    "BTTS_GG": "BTTS/GG",
    "GOALS_ONLY": "Goals",
    "CORNERS_OVER": "Corners",
    "HALVES": "Halves",
    "RESULTS": "Defence & Results",
    "RANDOM_25": "Random 25",
    "MORNING_KO": "Morning KO",
    "EVENING_KO": "Evening KO",
    "LOWCONF": "Lower confidence",
}
#: Source-agreement bar of the HFPTS engine (`pat_agree_min`) and its minimum stats-over-price gap
#: (`min_gap`): stats must beat the de-vigged price by 2 points; the Bankers slip asks for 5.
#: Owner decision 2026-11-04: 80% -> 70%. The method file's own `method.cfg.pat_agree_min` wins (hfpts_agree_min), so an
#: HFPTS_PAT_AGREE override in the engine never turns this page's self-audit red.
HFPTS_AGREE_MIN = 0.70
HFPTS_MIN_GAP = 0.02
HFPTS_ELITE_GAP = 0.05
#: [§23.13, WS9-F] The promotion bar, used only when the contract lacks a key (it pins all three).
DEFAULT_MARKETS_PROMOTION = {"min_n": 150, "require_logloss_beats_market": True, "min_roi": 0.0}
#: The market ids a seven-slip file may show (mirror of `contract/method_params.json`
#: `allowed_markets`; the file wins when it is readable).
ALLOWED_IDS_SEVEN = (
    "ou_o15", "ou_o2", "ou_o25", "ou_o3", "ou_u35", "ou_u45", "tth_o05", "tta_o05",
    "tth_o15", "tta_o15", "orh25", "ora25", "bhu15_no", "btts_yes",
)
CORNER_PREFIXES_SEVEN = ("cor_t_o", "cor_h_o", "cor_a_o")
#: [audit 2026-10-22, WP-1a] The machine reason a row is off the page. Every entry of
#: `m["hidden_not_allowed"]` carries one, so the self-audit can name WHY a row was hidden
#: instead of printing a display string the reader has to interpret.
HIDDEN_MARKET_NOT_ALLOWED = "MARKET_NOT_ALLOWED"


def is_seven_method(method) -> bool:
    """True when the method file is a seven-slip file (`seven` stamp, or any of the seven keys,
    or any of the four §23.13 themed keys that only that family carries)."""
    if not isinstance(method, dict):
        return False
    if method.get("seven") is True or (method.get("method") or {}).get("seven") is True:
        return True
    return any(
        isinstance(src, dict) and any(k in src for k in SLIP_ORDER_SEVEN + SLIP_ORDER_HFPTS)
        for src in (method.get("slips"), method.get("slips_meta"))
    )


def _slip_layout(method) -> str:
    """[v6 phase 1] The slip layout of a method file: its `slip_layout` marker (top level, then
    `method.slip_layout`); without one, "core-v1" when `slips` / `slips_meta` carry RANDOM_25 (the
    slip no older engine wrote), else "" (the older layouts)."""
    if not isinstance(method, dict):
        return ""
    for src in (method, method.get("method")):
        if isinstance(src, dict) and isinstance(src.get("slip_layout"), str) and src["slip_layout"]:
            return src["slip_layout"]
    has = any(isinstance(src, dict) and "RANDOM_25" in src for src in (method.get("slips"), method.get("slips_meta")))
    return "core-v1" if has else ""


def _meta_maths(method) -> bool:
    """True when the layout is ladder-v1 or later (or evidence-v1 / stats-v1 or later, its siblings): slip maths
    then come from `slips_meta`."""
    m = re.fullmatch(r"(?:ladder|evidence|stats)-v(\d+)", _slip_layout(method))
    return bool(m) and int(m.group(1)) >= 1


def is_ten_slip(method) -> bool:
    """True for a method file of the ten-slip HFPTS engine: it carries a `slip_layout` marker or its
    `slips` / `slips_meta` carry RANDOM_25. Older HFPTS-stamped files keep the legacy seven-plus layout."""
    return bool(_slip_layout(method))


def _derived_base(key, meta, bases) -> str | None:
    """The base kind of a derived slip key (`TOP39_CORE`, `TOP39_TOP3`): `slips_meta[key].derived_of`
    when it names a base kind present in the file, else the suffix `_CORE` / `_TOP<n>` on a base kind."""
    d = meta.get(key, {}).get("derived_of") if isinstance(meta, dict) and isinstance(meta.get(key), dict) else None
    if isinstance(d, str) and d in bases:
        return d
    m = re.fullmatch(r"(.+)_(?:CORE|TOP\d+)", str(key))
    return m.group(1) if m and m.group(1) in bases else None


#: [v6 phase 2] Fallback labels of the four ladder-v1 kinds (the method's `slips_meta[k].label` wins).
SLIP_LABELS_V6 = {
    "PATTERN40": "Pattern 40",
    "MULTISCORE": "Multiscore",
    "LOTTERY": "Lottery — 40 legs",
    "ODDS3": "3-odds",
    "NONSENIOR": "Women's, youth & reserve",
    "EVIDENCE40": "Evidence Top 40",   # [v7 phase 4] evidence-v1
    # [stats-v1] Stats Best plus one slip per story
    "STATS_BEST": "Stats Best 40",
    "STATS_GOALS": "Stats: Goals",
    "STATS_BTTS": "Both teams to score (BTTS)",
    "STATS_TEAM_GOALS": "Stats: Team goals",
    "STATS_RESULT_HANDICAP": "Stats: Result & handicap",
    "STATS_HALVES": "Stats: Halves",
    "STATS_CORRECT_SCORE": "Stats: Correct score",
    "STATS_CORNERS": "Stats: Corners",
    "STATS_CARDS": "Stats: Cards",
    "STATS_SHOTS": "Stats: Shots",
    "STATS_FOULS": "Stats: Fouls",
    "STATS_OFFSIDES": "Stats: Offsides",
    "STATS_PLAYER_SHOTS": "Stats: Player shots",
    # fix plan issue 13: goals-ladder slips
    "LADDER_OVER15": "Ladder: Over 1.5 goals",
    "LADDER_OVER25": "Ladder: Over 2.5 goals",
    "LADDER_WEH": "Ladder: Either team to win a half",
    "STATS_TOP20": "Top 20",
    "STATS_ODDS100": "100 odds",
    "STATS_ODDS1000": "1000 odds",
}
#: [audit 2026-12-01] The planned total of each odds-target slip, and how far the reached total may sit from it.
ODDS_TARGETS = {"STATS_ODDS100": 100.0, "STATS_ODDS1000": 1000.0}
ODDS_TARGET_BAND = 0.10


def odds_target_label(kind: str, legs: list) -> tuple:
    """(label, extra note) of an odds-target slip from the total its legs really reach. Within 10% of the plan the
    name keeps the plan and adds the reached total; further off, the name IS the reached total (835 odds) and the plan
    appears only as a secondary note."""
    planned, total = ODDS_TARGETS[kind], 1.0
    for l in legs:
        total *= float(l.get("odds") or 1.0)
    if abs(total / planned - 1) > ODDS_TARGET_BAND:
        return f"{total:,.0f} odds", f"Planned total {planned:,.0f}; this slip reached {total:,.2f}."
    return f"{planned:,.0f} odds (total {total:,.0f})", ""


#: [v7 phase 4] Fallback labels used only in an evidence-v1 file (the method's `slips_meta[k].label` wins).
SLIP_LABELS_EVIDENCE = {
    "TOP39": "Top best 40 (price only)",
    "CORNERS_OVER": "Corners & match stats",
}


def _ladder_kinds(method: dict, keys: tuple) -> tuple:
    """[v6 phase 2] The slip keys of a ladder-v1 file: each base slip in the order its base (or its first
    rung) appears in `slip_order`, followed by its rungs in `slip_order` order. A base that is not booked
    (MULTISCORE) is still drawn, before its rungs. Only keys present in `slips` are returned."""
    meta = method.get("slips_meta") if isinstance(method.get("slips_meta"), dict) else {}
    order = [str(k) for k in method.get("slip_order") or []]
    present = set(keys)
    bases: list = []
    groups: dict = {}
    for k in order + [k for k in keys if k not in order]:
        b = _derived_base(k, meta, present) or k
        if b not in groups:
            bases.append(b)
            groups[b] = []
        if k != b and k not in groups[b]:
            groups[b].append(k)
    out = []
    for b in bases:
        out += [k for k in [b, *groups[b]] if k in present]
    return tuple(out)


def _seven_kinds(method, P: dict | None) -> tuple:
    """The slip keys of a seven-family file, in the order the ENGINE wrote them.

    The engine's `slips` dict is the authority (§23.13 WS9-G added four slips without a spec bump of
    this renderer). It is used when it names the whole §23.5 core; otherwise the contract's
    `slips.kinds`; otherwise the fallback tuple."""
    src = method.get("slips") if isinstance(method, dict) else None
    keys = tuple(str(k) for k in src) if isinstance(src, dict) else ()
    if _meta_maths(method) and isinstance(method.get("slip_order"), list):
        return _ladder_kinds(method, keys)
    if is_ten_slip(method):
        # [HFPTS 2026-11-02] the ten-slip engine: the report's own order, then any other plain kind
        known = tuple(k for k in SLIP_ORDER_HFPTS if k in keys)
        meta = method.get("slips_meta") if isinstance(method.get("slips_meta"), dict) else {}
        extra = tuple(
            k for k in keys
            if k not in SLIP_ORDER_HFPTS and not k.endswith(CORE_SUFFIX)
            and (meta.get(k) or {}).get("derived_rule") != "core_of"
        )
        return known + extra
    core = tuple(k for k in keys if k in SLIP_ORDER_SEVEN)
    if len(core) >= len(SLIP_KEYS_SEVEN):
        return core
    contract = _pget(P or {}, "slips.kinds", None)
    if isinstance(contract, (list, tuple)) and contract:
        return tuple(str(k) for k in contract)
    return SLIP_ORDER_SEVEN


def slip_kinds(method, P: dict | None = None) -> tuple:
    """The slip keys of a method file: the engine's own when it is a seven-family file (falling back
    to the contract's `slips.kinds`, then the seven plus the four themed slips), the eleven when it
    holds any of their keys, else the five."""
    if is_seven_method(method):
        return _seven_kinds(method, P)
    if isinstance(method, dict):
        for src in (method.get("slips"), method.get("slips_meta")):
            if isinstance(src, dict) and any(k in src for k in SLIP_ORDER_ELEVEN):
                return SLIP_ORDER_ELEVEN
    return SLIP_ORDER


def slip_labels_of(kinds, P: dict | None = None) -> dict:
    """The display name of every slip. The contract's `slips.labels` wins when it names the key."""
    contract = _pget(P or {}, "slips.labels", {}) or {}
    return {
        k: (
            contract.get(k)
            or SLIP_LABELS_SEVEN.get(k)
            or SLIP_LABELS_ELEVEN.get(k)
            or SLIP_LABELS.get(k)
            or k
        )
        for k in kinds
    }


def allowed_markets_of(P: dict) -> tuple:
    """`((ids), (prefixes), (corner_prefixes))` a seven-slip file may show, from the params file.

    [audit 2026-10-22, WP-1a] The contract ships three lists
    (`contract/method_params.json` -> `allowed_markets`) and `directiveGuard.ts:202-217` enforces
    all three. This reader used to drop `prefixes` (31 entries) on the floor, so every legal
    prefixed market -- `sot_ou_o95`, `cor_t_u95`, the whole shots/cards/fouls/offsides families --
    read as forbidden and was hidden from a board that then reported itself as broken. The ids and
    the corner prefixes keep their SEVEN fallbacks; the general prefixes have none, because a
    mirror of 31 contract entries would drift and an absent list is exactly the old behaviour.
    """
    am = _pget(P, "allowed_markets", {}) or {}
    ids = tuple(am.get("ids") or ALLOWED_IDS_SEVEN)
    pre = tuple(am.get("prefixes") or ())
    corner = tuple(am.get("corner_prefixes") or CORNER_PREFIXES_SEVEN)
    return ids, pre, corner


def market_id_allowed(mid, P: dict) -> bool:
    """True when a market id is one of the contract's ids or carries one of its prefixes."""
    ids, pre, corner = allowed_markets_of(P)
    s = str(mid or "")
    return bool(s) and (s in ids or s.startswith(pre + corner))


def _rule_values(P: dict) -> dict:
    """Rule numbers from method_params.json, formatted for prose."""
    bank = _pget(P, "slips.bankers", {})
    return {
        "edge_min": f"{_pget(P, 'gates.edge_min', 0.03) * 100:.0f}",
        "veto": f"{_pget(P, 'gates.veto_abs_gap', 0.15) * 100:.0f}",
        "p_min": f"{_pget(P, 'gates.p_min', 0.5) * 100:.0f}",
        "margin": f"{_pget(P, 'flags.green_margin', 0.02) * 100:.0f}",
        "strong_min": str(_pget(P, "gates.strong_min_flags", 3)),
        "sup_min": str(_pget(P, "gates.supported_min_applicable", 2)),
        "max_picks": str(_pget(P, "caps.max_picks", 39)),
        "cap_n": str(_pget(P, "caps.max_same_market_per_slip", 12)),
        "bank_p": f"{bank.get('p_min', 0.7) * 100:.0f}",
        "gr_mean": f"{_pget(P, 'goal_rich.slate_mean_min', 2.9):.2f}",
        "min_n": str(_pget(P, "calibration.debias_min_n", 15)),
        "ev_min": f"{_pget(P, 'gates.ev_min', 0.0) * 100:.0f}",
    }


def slip_notes_eleven(P: dict) -> dict:
    """Plain words for each of the slips (§18.2 plus CORNERS and BHU15_NO). Numbers come from the params file."""
    sl = _pget(P, "slips", {})
    gate = f"{_pget(P, 'slips.gate_g_min', 0.03) * 100:.0f}"
    elite = sl.get("elite", {}) if isinstance(sl, dict) else {}
    bhu = sl.get("bhu15_no", {}) if isinstance(sl, dict) else {}
    bhu_gate = f"{bhu.get('g_min', _pget(P, 'slips.gate_g_min', 0.03)) * 100:.0f}"
    o15 = sl.get("over15", {}) if isinstance(sl, dict) else {}
    o15_floor = o15.get("floor", 1.20)
    o15_ceiling = o15.get("ceiling", 1.50)
    return {
        "ELITE": (
            f"Every group of sources gives a green flag and no group is against. The probability is {elite.get('p_vote_min', 0.7) * 100:.0f}% or more, "
            f"the edge is {elite.get('g_min', 0.05) * 100:.0f} points or more and the odds are {elite.get('odds_max', 1.65):.2f} or less."
        ),
        "GOALS_RICH": f"These are goal markets in leagues with many goals. The edge is {gate} points or more.",
        "OVER15": f"These are Over 1.5 and Asian Over 2.0 in leagues with many goals. The edge is 0 or more. The odds are {o15_floor:.2f} to {o15_ceiling:.2f}.",
        "AH": f"These are Asian Handicap lines. The edge is {gate} points or more.",
        "INSURANCE": f"These are markets that cover more than 1 result, such as Double Chance and Draw No Bet. The edge is {gate} points or more.",
        "MORNING": f"These are matches that start from 10:00 to 14:00 Coordinated Universal Time (UTC). The edge is {gate} points or more.",
        "EVENING": f"These are matches that start from 14:00 Coordinated Universal Time (UTC). The edge is {gate} points or more.",
        "LONGSHOTS": f"These are selections with odds of 1.60 or more. The edge is {gate} points or more.",
        "RANDOM": "These are selections drawn by chance. A selection with a higher fair probability and more green groups has a better chance to be drawn. The edge is 0 or more.",
        "GOALS_FAV": "These are low odds on goals in matches where the favourite scores many goals, with Over 1.5 and Over 2.0 below 1.20. The odds are less than 1.20 and the edge is 0 or more.",
        "DC12": "These are Double Chance Home or Away selections that pass the draw-risk screen. The match with the smallest chance of a draw comes first.",
        "CORNERS": f"These are Over corner markets for the home team, the away team or both teams. Each match has the corner market that has the most green flags. The edge is {gate} points or more.",
        "BHU15_NO": (
            "These are Both Halves Under 1.5 - No selections. The selection wins when at least 1 half has 2 or more goals. "
            f"The edge is {bhu_gate} points or more."
        ),
    }


def elite_keys_here(method: dict) -> list:
    """The `<eventId>|<type_key>` key of every leg in the Elite slip, which is the only slip
    whose plain line speaks about the Opus review. Read from `method["slips"]["ELITE_BANKERS"]`,
    the same rows the slip table renders, so the sentence and the table cannot drift apart."""
    slips = method.get("slips") if isinstance(method.get("slips"), dict) else {}
    legs = slips.get("ELITE_BANKERS") if isinstance(slips.get("ELITE_BANKERS"), list) else []
    out = []
    for leg in legs:
        if isinstance(leg, dict) and leg.get("eventId") and leg.get("type_key"):
            out.append(f"{leg['eventId']}|{leg['type_key']}")
    return out


def slip_notes_seven(P: dict, analyst: dict | None = None, elite_keys=None, reviewer: str = "Opus review") -> dict:
    """[§23] One plain line for each of the seven slips. Numbers come from the params file.
    No line names an odds limit: the seven slips have none. The Elite line claims the Opus review
    only when the review read at least 1 leg (`analyst.reviewed`)."""
    reviewed = (analyst or {}).get("reviewed")
    _ = reviewed  # kept for the docstring's history; the note is counted, not inferred
    #: [2026-10-22 audit finding a2 §4] The old line said "The Opus review did not lower it."
    #: as soon as `reviewed > 0`, and `reviewed > 0` only proves the review READ the legs: the
    #: x0.5 lives in analyst.apply_verdicts, which the method path never enters (run.py:680-684),
    #: so nothing checked the claim against an action. It is now counted from `analyst.verdicts`
    #: (key `<eventId>|<type_key>`), so it cannot be false: no verdict on these legs reads "did not
    #: run", any DOWNGRADE or VETO is named with its count, and a read-with-no-change says so.
    verdicts = (analyst or {}).get("verdicts") or {}
    keys_ = [k for k in (elite_keys or []) if isinstance(k, str)]
    # review 2026-11-04: a rule-only verdict (`source: deterministic`) is written for every shipped leg; it is not a Sonnet review
    read_here = [k for k in keys_ if isinstance(verdicts.get(k), dict) and verdicts[k].get("source") != "deterministic"]
    lowered = [
        k for k in read_here
        if str((verdicts.get(k) or {}).get("action")) in ("DOWNGRADE", "VETO", "REMOVE")
        or str((verdicts.get(k) or {}).get("verdict")) == "REMOVE"
    ]
    # `reviewer` is "Opus review" (older slates) or "Sonnet verifier" (HFPTS output)
    who = f"The {reviewer}"
    if lowered:
        opus_note = (
            f"{who} read {len(read_here)} of the {len(keys_)} legs here "
            f"and lowered {len(lowered)} of them."
        )
    elif read_here:
        opus_note = f"{who} read {len(read_here)} of the {len(keys_)} legs here and lowered none."
    else:
        # a partial run (session limit) reviewed other legs: say so instead of "did not run"
        opus_note = (
            f"{who} reviewed other legs on this board but did not reach these {len(keys_)}."
            if verdicts
            else f"{who} did not run on these legs."
        )
    s7 = _slips_params(P)
    elite = s7.get("elite", {}) if isinstance(s7, dict) else {}
    mx = s7.get("max_legs", {}) if isinstance(s7, dict) else {}
    morning = s7.get("morning", {}) if isinstance(s7, dict) else {}
    evening = s7.get("evening", {}) if isinstance(s7, dict) else {}
    m_lo, m_hi = morning.get("start_utc", "10:00"), morning.get("end_utc", "14:00")
    e_lo = evening.get("start_utc", "14:00")
    return {
        "ELITE_BANKERS": (
            f"Every group of sources gives a green flag and none is against. The probability is {elite.get('p_vote_min', 0.7) * 100:.0f}% or more, "
            f"the edge is {elite.get('g_min', 0.05) * 100:.0f} points or more and the league is for male players. "
            f"The slip has {mx.get('ELITE_BANKERS', 15)} legs at most. "
            + opus_note
        ),
        "TOP39": f"These are the best selections of all, with the most green flags first. The slip has {mx.get('TOP39', 39)} legs at most.",
        "BTTS_GG": "These are Both Teams To Score Yes selections.",
        "GOALS_ONLY": "These are goal markets only.",
        "CORNERS_OVER": "These are Over corner markets for both teams, the home team or the away team.",
        "MORNING_KO": f"These are matches that start from {m_lo} to {m_hi} Coordinated Universal Time (UTC), in any allowed market.",
        "EVENING_KO": f"These are matches that start from {e_lo} Coordinated Universal Time (UTC), in any allowed market.",
        "HALVES": "These are the markets of the 2 halves: the goals of the first half and of the second half, and the 2 halves of 1 team.",
        "DEFENCE": "These are the markets on defence: a clean sheet, a low total, or a no on both teams to score.",
        "RESULTS": "These are the markets on the result of the match.",
        "SPECIALS": "These are the other markets: the corners, the cards, the shots and the shots on target of each match.",
        "XG_BACKED": (
            "These are fixtures where both teams carry expected goals (xG) data, in any allowed market. "
            f"The slip has {mx.get('XG_BACKED', 39)} legs at most. It is for information only, and no code is made for it."
        ),
    }


def hfpts_agree_min(src: dict | None = None) -> float:
    """The engine's source-agreement bar: a model's `_agree_min` (set from the method file), a method file's
    `method.cfg.pat_agree_min`, else HFPTS_AGREE_MIN."""
    src = src if isinstance(src, dict) else {}
    v = src.get("_agree_min")
    if not _is_num(v):
        v = (((src.get("method") or {}) if isinstance(src.get("method"), dict) else {}).get("cfg") or {}).get("pat_agree_min")
    return float(v) if _is_num(v) and 0 < v <= 1 else HFPTS_AGREE_MIN


def slip_notes_hfpts(base: dict, meta: dict | None, P: dict | None = None, agree_min: float | None = None,
                     cfg: dict | None = None) -> dict:
    """[HFPTS 2026-11-02] One plain line for each of the ten slips of the HFPTS engine. The limit of
    each slip is read from `slips_meta.<KIND>.max_legs`, so the line cannot drift from the engine.
    The Bankers line keeps the verifier sentence of the base note. [2026-11-09 review P1-4] The Lower
    confidence odds band and its youth / reserve rule are read from the engine's `method.cfg`."""
    meta = meta if isinstance(meta, dict) else {}
    cfg = cfg if isinstance(cfg, dict) else {}
    lo = cfg.get("min_odds") if _is_num(cfg.get("min_odds")) else 1.25
    hi = cfg.get("max_odds") if _is_num(cfg.get("max_odds")) else 2.5
    youth = ("no women's matches; youth and reserve matches only here, labelled" if cfg.get("lowconf_nonsenior") is True
             else "no women's or youth matches")

    def mx(k, d):
        v = (meta.get(k) or {}).get("max_legs") if isinstance(meta.get(k), dict) else None
        return int(v) if _is_num(v) else d

    tail = (base.get("ELITE_BANKERS") or "").split("legs at most. ", 1)
    tail = tail[1] if len(tail) == 2 else ""
    out = {
        "ELITE_BANKERS": (
            f"These are tier A selections that hit 70% of the time or more, with no push line. "
            f"The probability from the data beats the price by {HFPTS_ELITE_GAP * 100:.0f} points or more and {(agree_min or HFPTS_AGREE_MIN) * 100:.0f}% of the sources agree. "
            f"The slip has {mx('ELITE_BANKERS', 15)} legs at most. " + tail
        ).strip(),
        "TOP39": f"These are the best selections of all, 1 for each match. The slip has {mx('TOP39', 40)} legs at most.",
        "BTTS_GG": f"These are Both Teams To Score Yes selections for the full match only. The slip has {mx('BTTS_GG', 40)} legs at most.",
        "GOALS_ONLY": (
            "These are goal markets only, in matches that have a real expected goals (xG) feed. "
            f"The slip has {mx('GOALS_ONLY', 50)} legs at most."
        ),
        "CORNERS_OVER": f"These are corner markets. The slip has {mx('CORNERS_OVER', 40)} legs at most.",
        "HALVES": f"These are the markets of the 2 halves. The slip has {mx('HALVES', 40)} legs at most.",
        "RESULTS": (
            "These are the markets on defence and on the result of the match, such as Draw No Bet, Double Chance and handicaps. "
            f"The slip has {mx('RESULTS', 40)} legs at most."
        ),
        "RANDOM_25": f"These are {mx('RANDOM_25', 25)} selections drawn by chance from the Top best 40 legs outside its Core, one market line never above a quarter of the draw. The same Top best list always gives the same draw.",
        "MORNING_KO": (
            "These are the earlier half, by kickoff, of the legs of Top best 40. "
            f"The slip has {mx('MORNING_KO', 40)} legs at most."
        ),
        "EVENING_KO": (
            "These are the later half, by kickoff, of the legs of Top best 40. "
            f"The slip has {mx('EVENING_KO', 40)} legs at most."
        ),
        "LOWCONF": (
            "LOWER CONFIDENCE. Every leg here failed one or more of the selection rules (too little data, stats not above the price, "
            "or the pattern test); the model's own value is about zero or negative. One market for each analysed match that no other "
            f"slip took, odds {lo:g} to {hi:.2f}, {youth}, no Core code. The slip has {mx('LOWCONF', 40)} legs at most."
        ),
    }
    return out


def slip_notes(P: dict) -> dict:
    v = _rule_values(P)
    return {
        "BANKERS": f"All sources agree on these legs. The probability is {v['bank_p']}% or more and the odds are low.",
        "GOALS": "These are goal markets only.",
        "GOALRICH": "These are the best selections in leagues with many goals.",
        "ACCA39": f"These are the {v['max_picks']} best selections. Weaker selections fill the empty places last.",
        "FULL": "These are all strong selections. Only the limit for each market type applies.",
    }


NO_BET_ORDER = (
    "NO_MARKET_PASSES",
    "RESTRICTED_NO_PIVOT",
    "DATA_DISAGREEMENT",
    "INSUFFICIENT_DATA",
    "DATA_ENTITY_MISMATCH",
    "BETTING_CLOSED",
)
NO_BET_PLAIN = {
    "NO_MARKET_PASSES": "No market met all rules.",
    "RESTRICTED_NO_PIVOT": "The best market is not allowed. No Asian Handicap line took its place.",
    "DATA_DISAGREEMENT": "Our numbers and the market are too far apart to trust.",
    "INSUFFICIENT_DATA": "The data for the match is not enough.",
    "DATA_ENTITY_MISMATCH": "The data for the match can be about a different team.",
    "BETTING_CLOSED": "The match starts soon or is in play.",
}
#: NO-BET reasons decided before any market is analysed (listed apart from the closest-market table).
_PRE_ANALYSIS = ("INSUFFICIENT_DATA", "DATA_ENTITY_MISMATCH", "BETTING_CLOSED")
PIVOT_STEP_PLAIN = {
    "a": "Asian Handicap line with 3 green flags or more",
    "b": "other allowed market with 3 green flags or more",
    "c": "Asian Handicap line where all sources agree",
    "d": "other allowed market where all sources agree",
}
FAMILY_PLAIN = {
    "Season": "goal rates of the season",
    "Recent5": "the last 5 matches",
    "xG(real)": "expected goals from real shot data",
    "H2H": "past meetings of the 2 teams",
    "Table": "form in the league table",
    "Context": "rest days and missing players",
}

#: [[X]] marks a technical name (STRONG, EV). It becomes a badge, so the language
#: gate reads it as a name and not as an abbreviation inside a sentence.
def _glossary_seven(P: dict) -> tuple:
    """[§23] The glossary of a seven-slip file: the shared terms, without the terms of the removed
    features (Asian Handicap pivot, restricted markets, draw-risk screen, banker odds window, type limit),
    plus the terms of the Opus review, the booked price and the rule checks."""
    drop = {
        "Elite Gate", "Double Chance Home or Away", "Draw-risk screen", "[[Banker selection]]",
        "Pivot", "Restricted market", "Asian Handicap", "Market type", "Strength-gap factor",
    }
    out = [row for row in glossary(P, True) if row[0] not in drop]
    out = [
        (t, "A push is a refund. It occurs, for example, when a match ends with exactly 2 goals and the selection is Asian Over 2.")
        if t == "Push"
        else (t, d)
        for t, d in out
    ]
    s7 = _slips_params(P)
    elite = s7.get("elite", {}) if isinstance(s7, dict) else {}
    extra = (
        (
            "Elite / Bankers",
            "The Elite / Bankers slip holds the selections where every group of sources gives a green flag and none is against. "
            f"The probability is {elite.get('p_vote_min', 0.7) * 100:.0f}% or more and the edge is {elite.get('g_min', 0.05) * 100:.0f} points or more. "
            "The league is for male players and the match is a league match.",
        ),
        (
            "Opus review",
            "Opus is a second reader of the data. It looks at each leg of each slip. "
            "For each leg it says keep, lower or veto, and it states a reason. A veto removes the leg. "
            "A lower verdict removes the leg from the Elite / Bankers slip only. Opus never adds a leg.",
        ),
        (
            "Rule check",
            "Each goal market has its own rule check. The check asks if the recent matches support the selection. "
            "A selection that fails a rule check does not ship. The report shows the failed rule for a match with no selection.",
        ),
        (
            "Booked price and price change",
            "The booked price is the price that SportyBet gave when ORACLE booked the slip. "
            "The price change is the booked price divided by the price at analysis, minus 1. "
            "A change below 0 means that the price fell. ORACLE books the leg at the booked price and does not drop it.",
        ),
    )
    out.extend(extra)
    return tuple(out)


def glossary(P: dict, eleven: bool = False, seven: bool = False) -> tuple:
    """The glossary. With `eleven` (a 2026-10-12.2 method file) the five-slip wording is left out
    and the terms of the eleven slips are added. With `seven` (a 2026-10-15.1 file) the terms of the
    seven slips are used."""
    if seven:
        return _glossary_seven(P)
    base = _glossary_five(P)
    if not eleven:
        return base
    v = _rule_values(P)
    drop = {"Optional long shot", "[[SUPPORTED]]", "Vote probability", "Value probability"}
    out = [row for row in base if row[0] not in drop]
    out.insert(
        next(i for i, r in enumerate(out) if r[0] == "Chance to win a slip") + 1,
        (
            "Vote probability",
            "The [[vote]] probability is our own probability after the line for its kind of market. "
            "It decides the green flags, the veto, the edge, the probability test and the rank.",
        ),
    )
    out.insert(
        next(i for i, r in enumerate(out) if r[0] == "Vote probability") + 1,
        (
            "Value probability",
            "The value probability is the [[vote]] probability moved toward the fair probability. "
            "It decides the edge and the chance of a slip. The value test and the stakes use the same probability as the selection test.",
        ),
    )
    sup = (
        "[[SUPPORTED]]",
        f"In a supported selection, all families that rate the match give green flags. There are {v['sup_min']} or more of them. "
        "No family is against it. It also meets the rules for edge and probability. It has no stake.",
    )
    out.insert(next(i for i, r in enumerate(out) if r[0] == "[[STRONG]]") + 1, sup)
    elite = _pget(P, "slips.elite", {}) or {}
    dc = _pget(P, "dc12", {}) or {}
    bank_lo, bank_hi, bank_p = _banker_window(P)
    extra = (
        (
            "Elite Gate",
            "The Elite Gate slip holds the selections where every group of sources gives a green flag and none is against. "
            f"The probability is {elite.get('p_vote_min', 0.7) * 100:.0f}% or more, the edge is {elite.get('g_min', 0.05) * 100:.0f} points or more "
            f"and the odds are {elite.get('odds_max', 1.65):.2f} or less.",
        ),
        (
            "Double Chance Home or Away",
            "This market wins when the home team wins or the away team wins. It loses when the match ends in a draw.",
        ),
        (
            "Draw-risk screen",
            "The draw-risk screen has 9 checks for a Double Chance Home or Away selection. "
            f"C1 needs draw odds of {dc.get('draw_odds_min', 3.6):.2f} or more. "
            f"C2 needs more than {dc.get('total_lambda_min', 2.5)} goals in the match. "
            f"C3 and C4 need {dc.get('h2h_draws_max', 1)} draw or fewer in the last {dc.get('h2h_last_n', 5)} meetings "
            f"and in the last 5 matches of each team. "
            f"C5 needs 1 team with a fair probability of {dc.get('favourite_fair_min', 0.5) * 100:.0f}% or more. "
            f"The screen passes when no check fails and {dc.get('min_evaluable', 3)} checks or more have data."
            "\n\n"
            f"C6 needs {dc.get('recent_goals_min', 2.5)} goals or more across recent matches of both teams. "
            # C7 is not parameterised in method_params.json: 3 of the last 5 mirrors the engine.
            "C7 needs each team to score in 3 or more of its last 5 matches and to concede in 3 or more. "
            f"C8 needs {dc.get('combined_draws_max', 2)} draws or fewer in the last 5 matches of both teams "
            "and no draw in the last 5 meetings. "
            f"C9 needs a fair draw chance of {dc.get('draw_fair_max', 0.28) * 100:.0f}% or less "
            f"and each team with a fair chance of {dc.get('fav_fair_max', 0.62) * 100:.0f}% or less.",
        ),
        (
            "Strength-gap factor",
            "The strength-gap factor makes the gap between a strong team and a weak team larger in the model. "
            "The total number of goals does not change. It corrects a model that makes the 2 teams look too equal.",
        ),
        (
            "[[Banker selection]]",
            "A banker selection is a selection with our probability of "
            f"{bank_p * 100:.0f}% or more and odds of {bank_lo:g} or more "
            f"and {bank_hi:g} or less.",
        ),
        (
            "[[Identity votes]]",
            "With [[identity votes]], the [[vote]] probability is the probability of our model with no pull toward 50%. "
            "The pull returns for a kind of market only after enough settled results prove it.",
        ),
        (
            "[[Both Halves Under 1.5 No]]",
            "This market wins when at least 1 half has 2 or more goals. It has its own slip.",
        ),
    )
    out.extend(extra)
    return tuple(out)


def _glossary_five(P: dict) -> tuple:
    v = _rule_values(P)
    return (
    ("Fixture", "This is a match between 2 teams."),
    ("Family", "A family is a source of data: Season, Recent5, xG(real), H2H, Table or Context. Each family gives its own probability for the selection."),
    ("Green flag", f"A family gives a green flag when its probability is {v['margin']} points or more above the fair probability."),
    ("Flag against", f"A family gives a flag against when its probability is {v['margin']} points or more below the fair probability."),
    ("Neutral", f"A family is neutral when its probability is less than {v['margin']} points from the fair probability. It does not count."),
    ("Family that rates", "A family rates a match when it has enough data and can rate that type of market."),
    ("Share", "The share is the number of green families divided by the number of families that rate the match. A match with 3 green families of 4 has a share of 0.75."),
    ("[[STRONG]]", f"A strong selection has {v['strong_min']} green flags or more and no family against it. It also meets the rules for edge and probability."),
    ("[[SUPPORTED]]", f"In a supported selection, all families that rate the match give green flags. There are {v['sup_min']} or more of them. No family is against it. It also meets the rules for edge and probability. It fills empty places in the {v['max_picks']}-acca only."),
    ("Group", "A group is a set of data sources that share their data. Season and Table form 1 group. Recent5, H2H and xG(real) each form 1 group. A group gives a green flag when all of its sources that rate the match give green flags."),
    ("Fair probability", "The fair probability comes from the odds after we remove the margin of the bookmaker. The method of Shin does this. The report also shows the simple method, which divides each probability of the odds by their sum."),
    ("Edge", f"The edge is our probability minus the fair probability. It must be {v['edge_min']} points or more and {v['veto']} points or less."),
    ("Veto", f"A veto stops a selection when the edge is more than {v['veto']} points. The data and the market disagree too much to trust."),
    ("[[EV]]", "Expected value is the average gain for each unit of stake at the real odds. The report shows it for our probability."),
    ("[[EV gate]]", f"The [[vote]] probability is the input of this test until you approve the calibrated probability. It is the same probability as the selection test. This test is not a rank. A selection needs a gate value of {v['ev_min']}% or more at the real odds."),
    ("Gate probability", "The gate probability [[c]] is between our probability and the fair probability. The [[EV gate]] uses it only after you approve it."),
    ("Recalibration", "Recalibration moves every probability of 1 kind of market along a line. The model then cannot beat the market by chance alone."),
    ("Chance to win a slip", "The chance to win a slip is the product of the chances of all its legs. The market chance uses the fair probabilities. The value chance uses our value probabilities."),
    ("Vote probability", "The [[vote]] probability is our own probability after the line for its kind of market. It decides the green flags, the veto and the rank."),
    ("Value probability", "The value probability is the [[vote]] probability moved toward the fair probability. It decides the edge and the chance of a slip. The value test and the stakes use the same probability as the selection test."),
    ("Weight on our numbers", "This weight says how much ORACLE trusts its own numbers over the price of the bookmaker. 0 means not at all. 1 means fully."),
    ("Optional long shot", "A long shot is a slip that needs very many legs to win. The 39-acca and the full board are optional long shots. They are on the report. ORACLE books them only when you switch them on."),
    ("Correction ([[offset]])", "For 1 type of market, the correction is the average gap between the model and the market today. ORACLE removes it, so an error of the model does not look like an edge."),
    ("Calibration", "Calibration has 3 settings for the whole day. They make the model match the market on average."),
    ("Lambda", "Lambda is the number of goals that we expect from a team in this match."),
    ("[[DQ]]", "Data quality is a score from 0 to 1. It only breaks ties."),
    ("Asian Handicap", "A team starts with a goal lead or a goal loss. If the result is level after that, the bookmaker returns the stake."),
    ("Pivot", "A pivot occurs when the best market is not allowed. ORACLE then uses the best Asian Handicap line."),
    ("Restricted market", "The restricted markets are Under, Both Teams To Score No and the Over No markets. The ORACLE engine never places these markets."),
    ("[[NO BET]]", "The report gives a reason for each match with no selection."),
    ("Closest market", "This is the market with the best score of all the markets that failed. The report shows why it failed."),
    ("[[Goal-rich]]", f"This league has many goals. It is on the named list, or it has {v['gr_mean']} goals or more for each match today. This moves a selection up the rank. It never changes a rule."),
    ("[[Senior]] and [[thin]]", "Senior means the league is for male players. Thin means the league is for female players, young players or reserve teams."),
    ("Slip", "A slip is a set of selections that you book as 1 accumulator with 1 SportyBet code."),
    ("Market type", f"The market type is the kind of market that the limit of {v['cap_n']} legs in a slip counts. A goal market has no such limit."),
    ("Push", "A push is a refund. It occurs, for example, when a Draw No Bet match ends in a draw."),
    ("Verifier", "The Verifier is a second engine. It works out each selection again from the raw data before the report is sent."),
)

_ZERO_TOL = 1e-9


# ───────────────────────────── small helpers ──────────────────────────────


def esc(v) -> str:
    return _html.escape("" if v is None else str(v), quote=True)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


_BADGE = re.compile(r"\[\[(.+?)\]\]")


def _prose(text) -> str:
    """Escape `text`; turn [[NAME]] into a badge (a technical name, not prose)."""
    return _BADGE.sub(lambda mo: f'<span class="badge">{mo.group(1)}</span>', esc(text))


def num(v, dp=2, dash="—") -> str:
    return f"{v:.{dp}f}" if _is_num(v) else dash


def pct(v, dp=1, dash="—") -> str:
    return f"{v * 100:.{dp}f}%" if _is_num(v) else dash


def pts(v, dp=1, dash="—") -> str:
    """A probability gap as signed percentage points."""
    if not _is_num(v):
        return dash
    return f"{v * 100:+.{dp}f}"


def spct(v, dp=1, dash="—") -> str:
    """A fraction as a signed percentage, e.g. +9.7%."""
    if not _is_num(v):
        return dash
    return f"{v * 100:+.{dp}f}%"


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def parse_iso(s):
    if not isinstance(s, str) or not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def fmt_ko(iso) -> str:
    d = parse_iso(iso)
    if d is None:
        return "—"
    wat = d + timedelta(hours=1)
    return f"{d:%H:%M} UTC / {wat:%H:%M} WAT"


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _repo_root() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", "..", ".."))


def load_params(path=None) -> dict:
    p = _load_json(path or os.path.join(_repo_root(), "contract", "method_params.json"))
    return p if isinstance(p, dict) else {}


def _pget(P: dict, dotted: str, default):
    cur = P
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _slips_params(P: dict) -> dict:
    """The seven-slip params block: `slips` (the contract since 2026-10-15), else the retired `slips7`
    that older method files carry."""
    return _pget(P, "slips", None) or _pget(P, "slips7", {}) or {}


# ───────────────────────────── input discovery ────────────────────────────


def pop_cli_options(argv: list) -> dict:
    """Remove `--method P`, `--verify P`, `--booking P` (or `--x=P`) from argv.

    The TS caller passes three positional arguments. These flags are optional
    extras, so they are stripped before the old positional parser runs.
    """
    opts: dict = {}
    i = 1
    while i < len(argv):
        tok = argv[i]
        name = None
        for key in ("method", "verify", "booking", "stakes", "outcomes"):
            if tok == f"--{key}":
                if i + 1 < len(argv):
                    opts[key] = argv[i + 1]
                    del argv[i : i + 2]
                else:
                    del argv[i]
                name = key
                break
            if tok.startswith(f"--{key}="):
                opts[key] = tok.split("=", 1)[1]
                del argv[i]
                name = key
                break
        if name is None:
            i += 1
    return opts


def is_directive_slate(data) -> bool:
    """True when the Python method engine in directive mode wrote this slate."""
    if not isinstance(data, dict):
        return False
    meta = data.get("engineMeta")
    if not isinstance(meta, dict):
        return False
    census = meta.get("census") if isinstance(meta.get("census"), dict) else {}
    method = meta.get("method") if isinstance(meta.get("method"), dict) else {}
    return census.get("selectionMode") == "directive" or bool(method.get("METHOD_VERSION"))


def _candidate_dirs(src: str) -> list:
    base = os.path.dirname(os.path.abspath(src))
    dirs = [base, os.path.join(base, "oracle_engine"), os.path.join(".tmp", "oracle_engine"), ".tmp"]
    seen, out = set(), []
    for d in dirs:
        d = os.path.abspath(d)
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def find_sibling(name: str, src: str, explicit=None):
    """Path of `name` (explicit path, else beside the slate or in .tmp), or None."""
    if explicit:
        return explicit if os.path.exists(explicit) else None
    for d in _candidate_dirs(src):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


def find_stakes(date: str, src: str, explicit=None):
    """Path of `stakes_<date>.json` (tools/staking/plan.py output): explicit path, else beside
    the slate, in `<dir>/staking`, or in `.tmp/staking`. None when it was not generated."""
    name = f"stakes_{date}.json"
    if explicit:
        return explicit if os.path.exists(explicit) else None
    for d in _candidate_dirs(src):
        for p in (os.path.join(d, name), os.path.join(d, "staking", name)):
            if os.path.exists(p):
                return p
    return None


# ───────────────────────────── slip codes ─────────────────────────────────


def slip_key_seven(text) -> str | None:
    """[§23] Map a slip key or a label of the seven slips (`Elite / Bankers (12)`) to its key."""
    exact = str(text or "").strip()
    if exact in SLIP_ORDER_SEVEN or exact in SLIP_ORDER_HFPTS:
        return exact
    # [HFPTS 2026-10-29] `<KIND>_CORE` is the Core code of a slip: resolve the kind first, or the
    # fuzzy needles below would fold it into the Full slip and swallow its code.
    core = re.fullmatch(r"(.+?)[\s_-]*core", exact, re.I)
    if core:
        base = slip_key_seven(core.group(1))
        return base + CORE_SUFFIX if base else None
    t = re.sub(r"[^a-z0-9]", "", exact.lower())
    if not t:
        return None
    for needle, key in (
        # [HFPTS 2026-11-02] the merged slip and the seeded draw resolve before the single words
        ("defenceresults", "RESULTS"),
        ("defenseresults", "RESULTS"),
        ("random", "RANDOM_25"),
        ("lowerconfidence", "LOWCONF"),
        ("lowconf", "LOWCONF"),
        ("elite", "ELITE_BANKERS"),
        ("bankers", "ELITE_BANKERS"),
        ("btts", "BTTS_GG"),
        ("corner", "CORNERS_OVER"),
        ("morning", "MORNING_KO"),
        ("evening", "EVENING_KO"),
        ("halves", "HALVES"),
        ("defence", "DEFENCE"),
        ("defense", "DEFENCE"),
        ("results", "RESULTS"),
        ("specials", "SPECIALS"),
        # [2026-10-21, twelfth slip] XG_BACKED is label-only (book_by_default
        # false) but it is still one of the seven-profile slips, so its own
        # label must resolve — `test_slip_key_reads_the_seven_names_and_labels`
        # reads it back by name. Kept last: "xgbacked" is unambiguous and no
        # other needle above can swallow it.
        ("xgbacked", "XG_BACKED"),
        ("top", "TOP39"),
        ("goal", "GOALS_ONLY"),
    ):
        if needle in t:
            return key
    return None


def slip_key(text, seven: bool = False) -> str | None:
    if seven:
        return slip_key_seven(text)
    exact = str(text or "").strip()
    if exact in SLIP_ORDER_ELEVEN or exact in SLIP_ORDER or exact in SLIP_ORDER_SEVEN:
        return exact
    t = re.sub(r"[^a-z0-9]", "", str(text or "").lower())
    if not t:
        return None
    # [§18] the eleven first: their names are checked before the old five
    for needle, key in (
        ("elite", "ELITE"),
        ("goalsrich", "GOALS_RICH"),
        ("goalsfav", "GOALS_FAV"),
        ("over15", "OVER15"),
        ("asianhandicap", "AH"),
        ("insurance", "INSURANCE"),
        ("morning", "MORNING"),
        ("evening", "EVENING"),
        ("longshots", "LONGSHOTS"),
        ("random", "RANDOM"),
        ("doublechance", "DC12"),
        ("dc12", "DC12"),
        ("corner", "CORNERS"),
        ("bhu15", "BHU15_NO"),
        ("bothhalves", "BHU15_NO"),
    ):
        if needle in t:
            return key
    if "goalrich" in t:
        return "GOALRICH"
    if "banker" in t:
        return "BANKERS"
    if "acca" in t or "39" in t:
        return "ACCA39"
    if "full" in t:
        return "FULL"
    if "goal" in t:
        return "GOALS"
    return None


def _code_entry(raw) -> dict:
    if isinstance(raw, str):
        return {"code": raw.strip(), "legs": None, "legCount": None, "total": None, "event_ids": None, "leg_info": None}
    if isinstance(raw, dict):
        legs = raw.get("legCount", raw.get("legs"))
        ids = None
        # [§18.4] the booked legs, so a slip's chance can be computed on them
        if isinstance(raw.get("legs"), list):
            ids = [str(l["eventId"]) for l in raw["legs"] if isinstance(l, dict) and l.get("eventId")] or None
        if isinstance(legs, list):
            legs = len(legs)
        total = raw.get("totalOdds", raw.get("total_odds", raw.get("total")))
        code = raw.get("code") or raw.get("bookingCode") or ""
        # [§23] the booked price of each leg (`oddsAnalysed`, `oddsLive`, `drift`), by event id
        info = None
        if isinstance(raw.get("legs"), list):
            info = {}
            for l in raw["legs"]:
                if isinstance(l, dict) and l.get("eventId") and any(k in l for k in ("oddsLive", "oddsAnalysed", "drift")):
                    info.setdefault(str(l["eventId"]), []).append(l)
            info = info or None
        return {
            "code": str(code).strip(),
            "legs": legs if isinstance(legs, int) else None,
            # [audit 2026-10-22, WP-1a] the booking file's own field name, kept beside `legs` so a
            # check can speak in the artifact's words ("a code holds legCount legs")
            "legCount": legs if isinstance(legs, int) else None,
            "total": float(total) if _is_num(total) or (isinstance(total, str) and re.fullmatch(r"[\d.]+", total)) else None,
            "event_ids": ids,
            "leg_info": info,
        }
    return {"code": "", "legs": None, "legCount": None, "total": None, "event_ids": None, "leg_info": None}


def collect_codes(slate: dict, booking, seven: bool = False, keys=None) -> dict:
    """Map slip key to {code, legs, total}. Reads every shape the pipeline wrote.
    [v6 phase 2] `keys` (ladder-v1 only): a name that IS one of the file's slip keys maps to itself, so a
    rung (`TOP39_TOP3`, `MULTISCORE_TOP2`) is never folded into a base slip by the fuzzy names."""
    out: dict = {}
    exact = set(keys or ())

    def key_of(text, seven=False):
        t = str(text or "").strip()
        return t if t in exact else slip_key(text, seven)

    def add(key, raw):
        entry = _code_entry(raw)
        if key and entry["code"] and key not in out:
            out[key] = entry
        elif key and key in out and entry["code"] == out[key]["code"]:
            # the same code seen in a second shape: keep the first, fill what it lacks
            for fld in ("legs", "legCount", "total", "event_ids", "leg_info"):
                if out[key][fld] is None and entry[fld] is not None:
                    out[key][fld] = entry[fld]

    def walk(container):
        if isinstance(container, dict):
            for k, v in container.items():
                add(key_of(k, seven), v)
        elif isinstance(container, list):
            for item in container:
                if isinstance(item, dict):
                    k = item.get("slip") or item.get("kind") or item.get("label") or item.get("name")
                    add(key_of(k, seven), item)

    sources = []
    if isinstance(booking, dict):
        sources += [booking.get("codes"), booking.get("slips"), booking.get("tickets")]
    sources += [slate.get("slipCodes"), (slate.get("engineMeta") or {}).get("slipCodes")]
    for s in sources:
        walk(s)
    return out


def is_hfpts(method, codes=None) -> bool:
    """True for output of the HFPTS engine: any `<KIND>_CORE` code or slip key, an `sfpt` object on a
    pick, or the engine stamping itself. Every HFPTS-only line is gated on this, so a slate from the
    older engine renders exactly as before."""
    if not isinstance(method, dict):
        return False
    if str(method.get("engineId") or method.get("engine") or "").lower() == "hfpts":
        return True
    if any(str(k).endswith(CORE_SUFFIX) for k in (codes or {})):
        return True
    for src in (method.get("slips"), method.get("slips_meta")):
        if isinstance(src, dict) and any(str(k).endswith(CORE_SUFFIX) for k in src):
            return True
    return any(
        isinstance(r, dict) and isinstance(r.get("pick"), dict) and isinstance(r["pick"].get("sfpt"), dict)
        for r in (method.get("records") or [])
    )


#: [stats-v1 display] One honest footnote per slip card (Telegram-safe ASCII). The stats number is the model's own
#: read, never a win probability: 1-21 Nov 2026 replay, legs rated 80%+ won about 68%, in line with the book.
STATS_FOOTNOTE = ("Stats estimate is the model's own read, not a win probability. In 1-21 Nov replay, legs it rated "
                  "80%+ won about 68% of the time, in line with the book. No proven edge over the price.")


def _is_stats_layout(m) -> bool:
    """True for a stats-v1 (or later stats) method file: its numbers are labelled "Stats estimate", never a win chance."""
    meth = m.get("method") if isinstance(m, dict) else None
    return isinstance(meth, dict) and _slip_layout(meth).startswith("stats-")


def sfpt_chip(*rows, stats: bool = False) -> str:
    """`stats X% vs odds Y%` from the first row that carries an `sfpt` object with `p_stats` and
    `p_mkt`; "" when none does (older engines)."""
    for r in rows:
        f = (r or {}).get("sfpt") if isinstance(r, dict) else None
        if isinstance(f, dict) and _is_num(f.get("p_stats")) and _is_num(f.get("p_mkt")):
            lab, vs = ("Stats estimate", "Book") if stats else ("stats", "odds")
            return f'<span class="mut cell sfpt">{lab} {pct(f["p_stats"], 0)} vs {vs} {pct(f["p_mkt"], 0)}{esc(book_model_text(f))}</span>'
    return ""


def book_model_text(f) -> str:
    """`, book model Z% (EV +E%)` from an object carrying `p_mm` (and `ev_mm`); "" when `p_mm` is absent."""
    if not isinstance(f, dict) or not _is_num(f.get("p_mm")):
        return ""
    return f", book model {pct(f['p_mm'], 0)}" + (f" (EV {spct(f['ev_mm'])})" if _is_num(f.get("ev_mm")) else "")


def sfpt_gap(*rows):
    """The stats-over-price gap `p_stats - p_mkt` of the first row that carries both, else None."""
    for r in rows:
        f = (r or {}).get("sfpt") if isinstance(r, dict) else None
        if isinstance(f, dict) and _is_num(f.get("p_stats")) and _is_num(f.get("p_mkt")):
            return f["p_stats"] - f["p_mkt"]
    return None


def sfpt_agree(*rows):
    """Source agreement of a leg, as the engine's `pat_agree` computes it: the share of the base sources
    (no `enrich` source; a team-form source or a source with weight over 0.2) whose own raw probability is
    0.60 or more. None when the row carries no `sfpt.srcs`."""
    for r in rows:
        f = (r or {}).get("sfpt") if isinstance(r, dict) else None
        srcs = f.get("srcs") if isinstance(f, dict) else None
        if not isinstance(srcs, list):
            continue
        base = [
            x for x in srcs
            if isinstance(x, dict) and not x.get("enrich")
            and (x.get("kind") == "freq" or (_is_num(x.get("w")) and x["w"] > 0.2))
        ]
        if base:
            return sum(1 for x in base if _is_num(x.get("raw")) and x["raw"] >= 0.6) / len(base)
        return 0.0
    return None


def is_full_time_btts(leg, mid: str) -> bool:
    """A BTTS/GG leg is a full-time BTTS selection: the engine's `sfpt.fam` is BTTS (half-time BTTS lives
    in the Halves slip); without `sfpt`, the market id `btts_yes`."""
    f = leg.get("sfpt") if isinstance(leg, dict) else None
    if isinstance(f, dict) and f.get("fam"):
        return str(f["fam"]).upper() == "BTTS"
    return mid == "btts_yes"


# ───────────────────────────── the data model ─────────────────────────────


def _restricted(P: dict, cat, side) -> bool:
    rules = _pget(P, "restricted.markets", None) or [
        {"category_pattern": ".*", "side_pattern": r"^Under\b"},
        {"category_pattern": r"^(Both Teams To Score|BTTS|GG/NG)\b", "side_pattern": r"^(No|NG)$"},
        {"category_pattern": r"^(Home|Away|Draw)( Team)? or Over\b", "side_pattern": r"(^|[\s-])No$"},
    ]
    for rule in rules:
        try:
            if re.search(rule["category_pattern"], str(cat or ""), re.I) and re.search(
                rule["side_pattern"], str(side or ""), re.I
            ):
                return True
        except re.error:
            continue
    return False


def slip_value(legs: list, leg_candidate, total, meta=None, meta_first=False) -> dict:
    """[§17.3] What a slip is worth under the market and under the model.

    `p_market` = product of the fair probabilities of the legs (market chance to win).
    `p_model` = product of the leg probabilities `p` (value probability, §17.1).
    The method's own `slips_meta` (`fair_joint`, `p_joint`) is used when present; a leg
    without the number makes that side unknown (None), never a guess. No return
    multiple is computed: it only restates the odds times a chance."""
    out = {"p_model": None, "p_market": None, "one_in_market": None, "one_in_model": None}
    meta = meta if isinstance(meta, dict) else {}
    if legs and _is_num(total) and not (meta_first and _is_num(meta.get("p_joint")) and _is_num(meta.get("fair_joint"))):
        cands = [leg_candidate(l) for l in legs]
        ps = [c.get("p") for c in cands]
        fs = [c.get("fair") for c in cands]
        if all(_is_num(x) for x in ps):
            out["p_model"] = math.prod(ps)
        if all(_is_num(x) for x in fs):
            out["p_market"] = math.prod(fs)
    if out["p_model"] is None and legs and _is_num(meta.get("p_joint")):
        out["p_model"] = meta["p_joint"]
    if out["p_market"] is None and legs and _is_num(meta.get("fair_joint")):
        out["p_market"] = meta["fair_joint"]
    for src, dst in (("p_model", "one_in_model"), ("p_market", "one_in_market")):
        v = out[src]
        out[dst] = 1 / v if _is_num(v) and v > 0 else None
    return out


# ─────────────────── §23.13 market rollout (PR D WS9-F/G) ─────────────────
#
# The contract names every priced market and its rollout status. A `shadow` market is priced,
# screened, logged and settled from day one with a stake of 0: it is never a board pick and never a
# slip leg. It becomes `live` only when a PR flips the status after `promotion_report.py` shows the
# bar is met. The four themed slips (HALVES / DEFENCE / RESULTS / SPECIALS) draw only the markets
# whose `slip_eligible` names them, so while those markets are shadow the slip has nothing to book
# and the report shows its promotion bar instead: `awaiting promotion: n/150 settled`.


def markets_block(P: dict) -> dict:
    """`{market_id: {status, slip_eligible, excluded_reason}}` from the contract's `markets`,
    skipping the block's own `_doc` keys. A market absent from the block reports no status."""
    src = _pget(P, "markets", {}) or {}
    out: dict = {}
    if not isinstance(src, dict):
        return out
    for mid, v in src.items():
        if str(mid).startswith("_") or not isinstance(v, dict):
            continue
        out[str(mid)] = {
            "status": v.get("status"),
            "slip_eligible": [str(s) for s in (v.get("slip_eligible") or []) if s],
            "excluded_reason": v.get("excluded_reason"),
        }
    return out


def promotion_cfg(P: dict) -> dict:
    """`{min_n, require_logloss_beats_market, min_roi}` from `markets_promotion`, falling back to
    `DEFAULT_MARKETS_PROMOTION` for a missing or junk key (the contract pins all three)."""
    src = _pget(P, "markets_promotion", {}) or {}
    src = src if isinstance(src, dict) else {}
    min_n = src.get("min_n", DEFAULT_MARKETS_PROMOTION["min_n"])
    if isinstance(min_n, bool) or not isinstance(min_n, int):
        min_n = DEFAULT_MARKETS_PROMOTION["min_n"]
    roi = src.get("min_roi", DEFAULT_MARKETS_PROMOTION["min_roi"])
    return {
        "min_n": min_n,
        "require_logloss_beats_market": bool(
            src.get("require_logloss_beats_market", DEFAULT_MARKETS_PROMOTION["require_logloss_beats_market"])
        ),
        "min_roi": roi if _is_num(roi) else DEFAULT_MARKETS_PROMOTION["min_roi"],
    }


def slip_member_markets(m: dict, slip: str) -> list:
    """The market ids whose contract `slip_eligible` names `slip`, in contract order."""
    return [mid for mid, blk in (m.get("markets") or {}).items()
            if isinstance(blk, dict) and slip in (blk.get("slip_eligible") or [])]


def slip_is_shadow(m: dict, slip: str) -> bool:
    """True when a slip must wait on a promotion: it is one of the four themed slips and at least 1
    of its member markets is still `shadow`."""
    if slip not in THEMED_SLIPS:
        return False
    members = slip_member_markets(m, slip)
    return bool(members) and any(
        (m.get("markets") or {}).get(mid, {}).get("status") == "shadow" for mid in members
    )


#: A learning row is SETTLED when it carries an outcome of any kind (§23.13). The words are the
#: grader vocabulary of `tools/settlement/grading.py`; the letters are the ledger spelling.
_SETTLED_OUTCOMES = frozenset(
    {"win", "loss", "push", "half_win", "half-win", "half_loss", "half-loss", "w", "l", "p", "v", "u"}
)


def outcome_is_settled(outcome) -> bool:
    """True when a learning row carries a settled outcome (a win, a loss, a push or a half result)."""
    if outcome is None or isinstance(outcome, bool):
        return False
    if isinstance(outcome, (int, float)):
        return outcome in (0, 1)
    return str(outcome).strip().lower() in _SETTLED_OUTCOMES


def learning_market_key(row: dict):
    """The market a learning row belongs to: `market_id` when the row carries one, else `type_key`
    (the engine's own market id, the same spelling `markets` uses). None when the row has neither."""
    for k in ("market_id", "type_key"):
        v = row.get(k)
        if v:
            return str(v)
    return None


def settled_counts(rows) -> dict:
    """`{market key: settled rows}` from the learning store's rows. A row with no market key is
    dropped: it is never credited to a neighbour."""
    out: dict = {}
    for row in rows or []:
        if not isinstance(row, dict) or not outcome_is_settled(row.get("outcome")):
            continue
        key = learning_market_key(row)
        if key:
            out[key] = out.get(key, 0) + 1
    return out


def settled_counts_of(m: dict) -> dict:
    """The settled count for each market, computed once from the learning rows the run loaded."""
    cached = m.get("_settled_counts")
    if isinstance(cached, dict):
        return cached
    counts = settled_counts(m.get("outcomes") or [])
    m["_settled_counts"] = counts
    return counts


def slip_promotion(m: dict, slip: str):
    """`{n, min_n, markets}` for a themed slip that is waiting on a promotion, else None.

    `n` is the slip's own evidence: the settled learning rows of every market whose `slip_eligible`
    names the slip. The store is the one the repo already writes; a missing store degrades to 0."""
    if not slip_is_shadow(m, slip):
        return None
    members = slip_member_markets(m, slip)
    counts = settled_counts_of(m)
    markets = m.get("markets") if isinstance(m.get("markets"), dict) else {}
    n = sum(cnt for key, cnt in counts.items() if _market_family(markets, key) in members)
    cfg = m.get("promotion") or promotion_cfg(m.get("P") or {})
    return {
        "n": n,
        "min_n": cfg["min_n"],
        "markets": members,
    }


def awaiting_promotion_text(prom: dict) -> str:
    """The row text of a slip that waits on a promotion: `awaiting promotion: n/150 settled`."""
    return f"awaiting promotion: {prom['n']}/{prom['min_n']} settled"


def shadow_candidates(m: dict) -> list:
    """Every candidate of the engine's shadow envelope, as a list of dicts (never None)."""
    sh = m.get("shadow") if isinstance(m.get("shadow"), dict) else {}
    return [c for c in (sh.get("candidates") or []) if isinstance(c, dict)]


def has_shadow(m: dict) -> bool:
    """True when the page draws a Shadow picks section: any candidate, any per-market count or a
    run total. An absent or empty `shadow` block draws nothing at all."""
    if shadow_candidates(m):
        return True
    sh = m.get("shadow") if isinstance(m.get("shadow"), dict) else {}
    if isinstance(sh.get("by_market"), dict) and sh["by_market"]:
        return True
    if isinstance(sh.get("total"), int) and not isinstance(sh.get("total"), bool):
        return True
    cen = m.get("census") if isinstance(m.get("census"), dict) else {}
    for k in ("shadow", "shadow_total", "shadow_markets"):
        v = cen.get(k)
        if (isinstance(v, dict) and v) or (isinstance(v, int) and not isinstance(v, bool)):
            return True
    return False


def _market_family(blk: dict, market_id: str) -> str:
    """Contract family of a concrete id: exact key, else the longest prefix."""
    if market_id in blk:
        return market_id
    best = None
    for key, cfg in blk.items():
        if str(key).startswith("_") or not isinstance(cfg, dict):
            continue
        if market_id.startswith(key) and (best is None or len(key) > len(best)):
            best = key
    return best or market_id


def shadow_market_rows(m: dict) -> list:
    """`[{market, status, slips, n, candidates}]`, the shadow market ids first by count, then by id.
    The count is the engine's own `by_market` when it wrote one, else the candidates seen.
    Candidates are grouped by their CONTRACT FAMILY (`cards_ou_o35` -> `cards`) so a line id
    never becomes a row with no status/slips."""
    sh = m.get("shadow") if isinstance(m.get("shadow"), dict) else {}
    by_market = sh.get("by_market") if isinstance(sh.get("by_market"), dict) else {}
    cen = m.get("census") if isinstance(m.get("census"), dict) else {}
    cen_by = cen.get("shadow") if isinstance(cen.get("shadow"), dict) else {}
    markets = m.get("markets") if isinstance(m.get("markets"), dict) else {}
    groups: dict = {}
    for c in shadow_candidates(m):
        mid = str(c.get("market_id") or "")
        if mid:
            groups.setdefault(_market_family(markets, mid), []).append(c)
    ids = list(dict.fromkeys([*by_market, *cen_by, *groups]))
    rows = []
    for mid in ids:
        blk = markets.get(mid) or {}
        n = by_market.get(mid, cen_by.get(mid, len(groups.get(mid, []))))
        rows.append(
            {
                "market": mid,
                "status": blk.get("status"),
                "slips": list(blk.get("slip_eligible") or []),
                "n": n if isinstance(n, int) and not isinstance(n, bool) else len(groups.get(mid, [])),
                "candidates": groups.get(mid, []),
            }
        )
    rows.sort(key=lambda r: (-r["n"], r["market"]))
    return rows


def shadow_totals(m: dict) -> dict:
    """The run totals of the shadow track: the census counts when the engine wrote them, else the
    counts of the block itself."""
    sh = m.get("shadow") if isinstance(m.get("shadow"), dict) else {}
    by_market = sh.get("by_market") if isinstance(sh.get("by_market"), dict) else {}
    cen = m.get("census") if isinstance(m.get("census"), dict) else {}
    rows = shadow_market_rows(m)

    def pick(v, default):
        return v if isinstance(v, int) and not isinstance(v, bool) else default

    return {
        "total": pick(cen.get("shadow_total"), pick(sh.get("total"), sum(r["n"] for r in rows))),
        "markets": pick(cen.get("shadow_markets"), len(by_market) or len(rows)),
    }


def build_model(slate: dict, method: dict, verify, booking, P: dict, date: str) -> dict:
    """Derive everything the page shows. Pure: no I/O, no HTML."""
    records = [r for r in (method.get("records") or []) if isinstance(r, dict)]
    by_event = {r.get("eventId"): r for r in records}
    picks = sorted(
        (r for r in records if r.get("status") == "PICK" and isinstance(r.get("pick"), dict)),
        key=lambda r: (r["pick"].get("rank") or {}).get("position") or 10**9,
    )
    nobets = [r for r in records if r.get("status") != "PICK"]

    slips_raw = method.get("slips") or {}
    kinds = slip_kinds(method, P)
    # [§23.13 PR D WS9-G] `seven` is the seven-slip FAMILY (the §23.5 keys plus the four themed
    # slips the engine added), not one exact tuple: a pre-WS9 file with 7 keys and a WS9 file with
    # 11 both draw as the seven-slip report.
    seven = is_seven_method(method)
    eleven = kinds == SLIP_ORDER_ELEVEN or seven
    labels = slip_labels_of(kinds, P)
    slips = {k: [l for l in (slips_raw.get(k) or []) if isinstance(l, dict)] for k in kinds}
    # [v6 phase 2] ladder-v1: slip maths, labels and notes come from `slips_meta`; codes match keys exactly
    ladder = seven and _meta_maths(method) and isinstance(method.get("slip_order"), list)
    codes = collect_codes(slate, booking, seven, kinds) if ladder else collect_codes(slate, booking, seven)
    # [HFPTS 2026-10-29] The Top best 40 label, the Core + Full code layout and the stats-vs-odds
    # line appear only for HFPTS output (or a TOP39 slip that is really 40 legs).
    hfpts = seven and is_hfpts(method, codes)
    notes = slip_notes_seven(
        P, method.get("analyst"), elite_keys_here(method),
        VERIFIER_NAME if verifier_mode({"analyst": method.get("analyst"), "hfpts": hfpts}) else "Opus review",
    ) if seven else slip_notes_eleven(P) if eleven else slip_notes(P)
    if seven and is_ten_slip(method):
        # [HFPTS 2026-11-02] ten slips: the engine's labels and one plain note per slip
        labels.update({k: SLIP_LABELS_HFPTS[k] for k in kinds if k in SLIP_LABELS_HFPTS})
        # [v6 phase 1] a key the renderer does not know is named by its meta label, else by its base kind
        smeta = method.get("slips_meta") if isinstance(method.get("slips_meta"), dict) else {}
        for k in kinds:
            if labels.get(k) == k:
                lab = (smeta.get(k) or {}).get("label") if isinstance(smeta.get(k), dict) else None
                base = _derived_base(k, smeta, kinds)
                sfx = k[len(base) + 1:] if base and k.startswith(base + "_") else ""
                tag = "Core" if sfx == "CORE" else f"Top {sfx[3:]}" if re.fullmatch(r"TOP\d+", sfx) else sfx
                labels[k] = lab if isinstance(lab, str) and lab else (
                    f"{labels.get(base, base)} ({tag})" if base else k)
        notes.update(slip_notes_hfpts(notes, method.get("slips_meta"), P, hfpts_agree_min(method),
                                      ((method.get("method") or {}) if isinstance(method.get("method"), dict) else {}).get("cfg")))
    lmeta = method.get("slips_meta") if isinstance(method.get("slips_meta"), dict) else {}
    rung_of: dict = {}
    if ladder:
        for k in kinds:
            mk = lmeta.get(k) if isinstance(lmeta.get(k), dict) else {}
            base = _derived_base(k, lmeta, kinds)
            if base and base != k:
                rung_of[k] = base
            lab = mk.get("label")
            fb = {**SLIP_LABELS_V6, **(SLIP_LABELS_EVIDENCE if _slip_layout(method).startswith(("evidence-", "stats-")) else {})}
            labels[k] = lab if isinstance(lab, str) and lab else fb.get(k, labels.get(k, k))
            note = " ".join(x for x in (mk.get("description"), mk.get("honest_note")) if isinstance(x, str) and x)
            notes[k] = note or notes.get(k, "")
    for k in ODDS_TARGETS:      # [audit 2026-12-01] an odds-target slip is named by the total it really reached
        if k in labels and slips.get(k):
            labels[k], extra = odds_target_label(k, slips[k])
            if extra:
                notes[k] = " ".join(x for x in (notes.get(k, ""), extra) if x)
    top_meta =(method.get("slips_meta") or {}).get("TOP39")
    top40 = seven and "TOP39" in labels and (
        hfpts or len(slips.get("TOP39") or []) > 39
        or (isinstance(top_meta, dict) and top_meta.get("max_legs") == 40)
    )
    if top40 and not ladder:
        labels["TOP39"] = TOP40_LABEL
        top_max = top_meta.get("max_legs") if isinstance(top_meta, dict) and _is_num(top_meta.get("max_legs")) else 40
        notes["TOP39"] = notes.get("TOP39", "").replace("39 legs at most", f"{max(int(top_max), 40)} legs at most")
    # [§23] A seven-slip file shows allowed markets only. A pick or a slip leg of any other market is
    # kept out of every table and named in the self-audit, so a bad file cannot pass in silence.
    # [audit 2026-10-22, WP-1a] Each hidden row now carries its market id and a reason CODE, not
    # only a display string: the self-audit must be able to say why a row is off the page, and the
    # page-vs-artifact check counts them as rows the slate ledger accounts for.
    hidden: list = []
    # [HFPTS] The new engine writes its own market ids (`sfpt_*`, `ou_2h_o05`, ...) that the older
    # allowed list does not hold; an HFPTS board shows every PICK record, so the filter is skipped.
    mid_ok = (lambda _mid: True) if hfpts else (lambda mid: market_id_allowed(mid, P))
    if seven:
        keep_picks = []
        for r in picks:
            if mid_ok(r["pick"].get("market_id")):
                keep_picks.append(r)
            else:
                hidden.append(
                    {
                        "kind": "pick",
                        "slip": None,
                        "event_id": r.get("eventId"),
                        "market_id": str(r["pick"].get("market_id") or ""),
                        "type_key": r["pick"].get("type_key"),
                        "reason": HIDDEN_MARKET_NOT_ALLOWED,
                        "label": f"{r.get('home')} v {r.get('away')} {r['pick'].get('type_key')}",
                    }
                )
        picks = keep_picks
        for k in kinds:
            ok_legs = []
            for l in slips[k]:
                if mid_ok(l.get("market_id")):
                    ok_legs.append(l)
                else:
                    hidden.append(
                        {
                            "kind": "slip_leg",
                            "slip": k,
                            "event_id": l.get("eventId"),
                            "market_id": str(l.get("market_id") or ""),
                            "type_key": l.get("type_key"),
                            "reason": HIDDEN_MARKET_NOT_ALLOWED,
                            "label": f"{labels[k]}: {l.get('type_key')}",
                        }
                    )
            slips[k] = ok_legs

    def leg_candidate(leg):
        rec = by_event.get(leg.get("eventId")) or {}
        tk = leg.get("type_key")
        p = rec.get("pick") or {}
        if p.get("type_key") == tk:
            return p
        for c in rec.get("candidates") or []:
            if c.get("type_key") == tk:
                return c
        # [PR #184 F2] CORNERS candidates live only under rec["corners"]["candidates"].
        for c in (rec.get("corners") or {}).get("candidates") or []:
            if isinstance(c, dict) and c.get("type_key") == tk:
                return c
        return {}

    slip_rows = []
    for k in kinds:
        legs = slips[k]
        c = codes.get(k) or {}
        meta = (method.get("slips_meta") or {}).get(k)
        meta = meta if isinstance(meta, dict) else {}
        # [audit 2026-10-12, §18.4] A slip's chance is computed on the legs that were BOOKED when a
        # code exists, not on the planned legs: a leg dropped at booking time must not stay in it.
        ids = set(c.get("event_ids") or [])
        if c.get("code") and ids:
            basis_legs = [l for l in legs if str(l.get("eventId")) in ids]
            basis = "booked"
        else:
            basis_legs = legs
            # a code with fewer legs than planned and no leg list: the booked legs are not known
            basis = "booked" if c.get("code") and c.get("legs") in (None, len(legs)) else "planned"
        total = 1.0
        for l in basis_legs:
            if _is_num(l.get("odds")):
                total *= l["odds"]
        # the method's own joint chances belong to the planned legs only
        same = len(basis_legs) == len(legs)
        value = slip_value(basis_legs, leg_candidate, total if basis_legs else None, meta if same else None, _meta_maths(method))
        core = None
        cc = codes.get(k + CORE_SUFFIX) if hfpts else None
        if cc and cc.get("code"):
            cmeta = (method.get("slips_meta") or {}).get(k + CORE_SUFFIX)
            cmeta = cmeta if isinstance(cmeta, dict) else {}
            cids = set(cc.get("event_ids") or [])
            if not cids:
                # the booking names no legs: the Core slip the engine wrote names them
                cids = {str(l.get("eventId")) for l in (slips_raw.get(k + CORE_SUFFIX) or []) if isinstance(l, dict) and l.get("eventId")}
            n_core = cc.get("legs")
            if not isinstance(n_core, int):
                n_core = len(cids) or len(slips_raw.get(k + CORE_SUFFIX) or []) or cmeta.get("n_legs")
            core_legs = [l for l in legs if str(l.get("eventId")) in cids] if cids else (
                legs[:n_core] if isinstance(n_core, int) else []
            )
            ctotal = 1.0
            for l in core_legs:
                if _is_num(l.get("odds")):
                    ctotal *= l["odds"]
            cvalue = slip_value(core_legs, leg_candidate, ctotal if core_legs else None, cmeta, _meta_maths(method))
            core = {
                "code": cc["code"],
                "legs": n_core if isinstance(n_core, int) else len(core_legs),
                "event_ids": cids,
                "booked_total": cc.get("total"),
                "total_odds": ctotal if core_legs else None,
                "p_model": cvalue["p_model"],
                "p_market": cvalue["p_market"],
            }
        long_shot = bool(meta.get("optional_long_shot", k in LONG_SHOT_SLIPS))
        # [HFPTS 2026-11-02] the engine's own figures for the slip: legs, P(all win), combined odds and
        # the average odds of a leg (the combined odds to the power 1 / legs)
        n_meta, pj, to = meta.get("n_legs", meta.get("legs")), meta.get("p_joint"), meta.get("total_odds")
        meta_stats = None
        if hfpts and isinstance(n_meta, int) and n_meta > 0 and _is_num(pj) and _is_num(to) and to > 0:
            meta_stats = {"n_legs": n_meta, "p_joint": pj, "total_odds": to, "mean_odds": to ** (1.0 / n_meta)}
        slip_rows.append(
            {
                "key": k,
                "label": labels[k],
                "note": notes.get(k, ""),
                "code": c.get("code") or "",
                "legs": len(legs),
                "booked_legs": c.get("legs"),
                "chance_legs": len(basis_legs),
                "basis": basis,
                "total_odds": total if basis_legs else None,
                "booked_total": c.get("total"),
                "core": core,
                "meta_stats": meta_stats,
                "long_shot": long_shot,
                "book_by_default": bool(meta.get("book_by_default", not long_shot)),
                **value,
                # [v6 phase 2] ladder-v1: the engine's slip maths and bonus, the base of a rung
                **({"rung_of": rung_of.get(k), "lmeta": meta} if ladder else {}),
            }
        )

    verdicts = {}
    if isinstance(verify, dict):
        for v in verify.get("picks") or []:
            if isinstance(v, dict):
                verdicts[v.get("eventId")] = v

    census = method.get("census") or {}
    return {
        "date": date,
        "slate": slate,
        "method": method,
        "verify": verify if isinstance(verify, dict) else None,
        "P": P,
        "markets": markets_block(P),
        "promotion": promotion_cfg(P),
        "shadow": method.get("shadow") if isinstance(method.get("shadow"), dict) else None,
        "records": records,
        "by_event": by_event,
        "picks": picks,
        # Close-out WP-6.1: a big board (402 picks) was 4.2 MB because every
        # shadow pick carried all four audit tables. Above this many picks a
        # pick that is in NO booked slip gets the compact body (Rules + booking
        # facts); a booked pick keeps the full card. Small boards are untouched.
        "compact_shadow_cards": len(picks) > 60,
        "nobets": nobets,
        "slips": slips,
        "slip_order": kinds,
        "slip_labels": labels,
        **(
            {
                "ladder": True,
                "odds_as_at": _as_at(method.get("scraped_at") or method.get("NOW")),
                "evidence_rule": ((method.get("v6") or {}) if isinstance(method.get("v6"), dict) else {}).get(
                    "evidence_rule"
                ),
            }
            if ladder
            else {}
        ),
        "eleven": eleven,
        "seven": seven,
        "hfpts": hfpts,
        "_agree_min": hfpts_agree_min(method),
        "hidden_not_allowed": hidden,
        "allowed_type_keys": (
            {
                c.get("type_key")
                for r in records
                for c in [*(r.get("candidates") or []), *((r.get("corners") or {}).get("candidates") or [])]
                if isinstance(c, dict) and mid_ok(c.get("market_id"))
            }
            if seven
            else None
        ),
        "analyst": method.get("analyst") if isinstance(method.get("analyst"), dict) else {},
        "codes": codes,
        "slip_rows": slip_rows,
        "leg_candidate": leg_candidate,
        "verdicts": verdicts,
        # [2026-10-22 audit R4] Money rows the diversity guard refused, named
        # with the rule that refused them. Read from boardPolicyCensus — the
        # slate's top level is additionalProperties:false.
        "diversity_dropped": ((slate.get("boardPolicyCensus") or {}).get("diversityDropped") or []),
        # [R8] markets the contract cannot name, dropped before selection
        "unmapped_dropped": ((slate.get("boardPolicyCensus") or {}).get("unmappedDropped") or {}),
        # [R9] Under legs removed before selection (owner rule 2)
        "under_leg_banned": ((slate.get("boardPolicyCensus") or {}).get("underLegBanned") or {}),
        "census": census,
        "now": parse_iso(method.get("NOW")),
        "board_count": (slate.get("boardCounts") or {}).get(
            "selectedRows", len(slips["TOP39"]) if seven else len(slips["ACCA39"]) if "ACCA39" in slips else len(picks)
        ),
        # [HFPTS 2026-10-29] The board is the TOP39 slip, which is 40 legs under the HFPTS engine: its
        # ceiling is the larger of the contract cap, the slip's own `max_legs` and 40. Every other
        # slip keeps its own `max_legs` / the contract cap; an older slate keeps the contract cap.
        "ceiling": max(
            _pget(P, "caps.max_picks", (slate.get("boardCounts") or {}).get("ceiling", 39)),
            *(
                [top_meta["max_legs"] if isinstance(top_meta, dict) and _is_num(top_meta.get("max_legs")) else 0, 40]
                if top40
                else [0]
            ),
        ),
        # [2026-10-21 owner] Fixture keys with xG for both sides (the xG panel is gone, 2026-11-02;
        # the key stays for the older audit rule on an XG_BACKED slip).
        "xg_backed": xg_backed_fixtures(slate),
    }


# ───────────────────────────── self audit ─────────────────────────────────


_GOAL_MARKET_TYPE = re.compile(r"^((fh_|sh_)?(team_(home|away)_)?over_?[0-9]+(_[0-9]+)?|gb_.+|bh_under15_no)$", re.I)


def _gate_p(p: dict):
    """The probability the single-pick gates read: the vote probability when the engine says the
    gates run on it (`gate_on` = "p_vote", §19.7: edge = p_vote - fair), else the value probability."""
    if p.get("gate_on") == "p_vote" and _is_num(p.get("p_vote")):
        return p["p_vote"]
    return p.get("p")


def is_goal_market(cand) -> bool:
    """[§17.3] Goal markets (Over lines, team-total Overs, Goal Bounds, Both Halves Under 1.5 No)
    have no limit for each market type in a slip (caps.goal_markets_uncapped)."""
    return bool(_GOAL_MARKET_TYPE.match(str((cand or {}).get("contract_market_type") or "")))


def _slip_rule_items(m: dict, add) -> None:
    """[§18.2] Each leg of each of the eleven slips meets the rule of its slip: the edge gate and the odds window.
    The edge is the vote edge `g` the engine wrote on the leg."""
    P, slips, labels = m["P"], m["slips"], m["slip_labels"]
    sl = _pget(P, "slips", {}) or {}
    gate = _pget(P, "slips.gate_g_min", 0.03)
    gates = {
        "ELITE": (sl.get("elite") or {}).get("g_min", 0.05),
        "OVER15": (sl.get("over15") or {}).get("g_min", 0.0),
        "RANDOM": (sl.get("random") or {}).get("g_min", 0.0),
        "GOALS_FAV": (sl.get("goals_fav") or {}).get("g_min", 0.0),
        "DC12": _pget(P, "dc12.g_min", 0.0),
        "CORNERS": _pget(P, "corners.slip.g_min", gate),
    }
    low = _pget(P, "slips.low_odds_floor", 1.01)
    odds_min = _pget(P, "gates.odds_min", 1.25)
    odds_max = _pget(P, "gates.odds_max", 3.2)
    bad = []
    n = 0
    for k in m["slip_order"]:
        need = gates.get(k, gate)
        floor = low if k in LOW_FLOOR_SLIPS else odds_min
        for leg in slips[k]:
            n += 1
            c = m["leg_candidate"](leg)
            g = leg.get("g") if _is_num(leg.get("g")) else c.get("edge_vote")
            o = leg.get("odds")
            if (
                not _is_num(g)
                or g < need - _ZERO_TOL
                or not _is_num(o)
                or o < floor - _ZERO_TOL
                or o > odds_max + _ZERO_TOL
            ):
                bad.append(f"{labels[k]}: {leg.get('type_key')}")
    add(
        "slip_rules",
        "Each leg of each slip meets the rules of its slip.",
        "Each slip has its own edge limit and odds limits. The edge here is our probability minus the fair probability.",
        bad,
        f"{n} slip legs",
    )
    dc = [l for l in slips.get("DC12", [])]
    bad = []
    for leg in dc:
        c = m["leg_candidate"](leg)
        scr = c.get("dc12_screen") or {}
        if not scr.get("passed") or not (_is_num(leg.get("odds")) and leg["odds"] > _pget(P, "dc12.odds_min_exclusive", 1.25)):
            bad.append(str(leg.get("type_key")))
    add(
        "dc12_screen",
        "Each Double Chance Home or Away leg passes the draw-risk screen.",
        "The screen looks for a high chance of a draw. A leg with a high chance of a draw must not be in the slip.",
        bad,
        f"{len(dc)} legs of that slip",
    )
    return []


def _ko_minutes(iso):
    d = parse_iso(iso)
    return None if d is None else d.hour * 60 + d.minute


def _hm_minutes(text, default: int) -> int:
    try:
        h, mi = str(text).split(":")
        return int(h) * 60 + int(mi)
    except (ValueError, TypeError):
        return default


def _seven_rule_items(m: dict, add) -> None:
    """[§23] Each leg of each of the seven slips meets the rule of its slip (market group, Elite bars,
    kickoff window), the Top best 39 slip is the board, and no match holds a goal total on both sides.
    There is no odds check: the seven slips have no odds limit."""
    P, slips, labels = m["P"], m["slips"], m["slip_labels"]
    am = _pget(P, "allowed_markets", {}) or {}
    goal_ids = set(am.get("goal_ids") or ALLOWED_IDS_SEVEN)
    over_ids = set(am.get("total_over_ids") or ("ou_o15", "ou_o2", "ou_o25", "ou_o3"))
    under_ids = set(am.get("total_under_ids") or ("ou_u35", "ou_u45"))
    _ids, _pre, corner_pre = allowed_markets_of(P)
    s7 = _slips_params(P)
    elite = s7.get("elite", {}) if isinstance(s7, dict) else {}
    p_min, g_min = elite.get("p_vote_min", 0.7), elite.get("g_min", 0.05)
    lo = _hm_minutes((s7.get("morning") or {}).get("start_utc", "10:00"), 600)
    hi = _hm_minutes((s7.get("morning") or {}).get("end_utc", "14:00"), 840)
    ev_lo = _hm_minutes((s7.get("evening") or {}).get("start_utc", "14:00"), 840)
    bad = []
    n = 0
    hf = bool(m.get("hfpts"))
    top_keys = {(l.get("eventId"), l.get("type_key")) for l in slips.get("TOP39", [])}

    def _ko_of(l):
        return parse_iso(l.get("kickoff_utc") or (m["by_event"].get(l.get("eventId")) or {}).get("kickoff_utc"))

    _mo = [t for t in map(_ko_of, slips.get("MORNING_KO", [])) if t is not None]
    _ev = [t for t in map(_ko_of, slips.get("EVENING_KO", [])) if t is not None]
    mo_last = max(_mo) if _mo else None
    ev_first = min(_ev) if _ev else None
    for k in m["slip_order"]:
        for leg in slips[k]:
            n += 1
            c = m["leg_candidate"](leg)
            rec = m["by_event"].get(leg.get("eventId")) or {}
            mid = str(leg.get("market_id") or c.get("market_id") or "")
            why = None
            if k == "ELITE_BANKERS":
                gg, op, ap = leg.get("green_groups"), leg.get("opposing_groups"), leg.get("applicable_groups")
                pv = leg.get("p_vote") if _is_num(leg.get("p_vote")) else c.get("p_vote")
                g = leg.get("g") if _is_num(leg.get("g")) else c.get("edge_vote")
                lab = rec.get("labels") or {}
                if hf:
                    # [HFPTS 2026-11-02] source agreement replaces "no group against"; the 5-point
                    # stats-over-price gap replaces the edge bar
                    agree, gap = sfpt_agree(leg, c), sfpt_gap(leg, c)
                    if (
                        (agree is not None and agree < hfpts_agree_min(m) - _ZERO_TOL)
                        or (gap is not None and gap < HFPTS_ELITE_GAP - _ZERO_TOL)
                        or not _is_num(pv) or pv < p_min - _ZERO_TOL
                        or (opus_verdict(m, leg.get("eventId"), leg.get("type_key"), leg) or {}).get("action") == "DOWNGRADE"
                    ):
                        why = "Elite bars"
                elif (
                    not isinstance(gg, list) or not isinstance(ap, list) or len(ap) < 2 or len(gg) != len(ap) or op
                    or not _is_num(pv) or pv < p_min - _ZERO_TOL
                    or not _is_num(g) or g < g_min - _ZERO_TOL
                    or lab.get("thin") or lab.get("cup") or lab.get("senior") is False
                    or (opus_verdict(m, leg.get("eventId"), leg.get("type_key"), leg) or {}).get("action") == "DOWNGRADE"
                ):
                    why = "Elite bars"
            elif k == "BTTS_GG" and (not is_full_time_btts(leg, mid) if hf else mid != "btts_yes"):
                why = "not BTTS"
            elif hf and k in ("GOALS_ONLY", "CORNERS_OVER", "HALVES", "RESULTS", "RANDOM_25", "TOP39", "LOWCONF"):
                pass  # the engine writes its own market ids (`sfpt_*`); the allowed-id lists do not apply
            elif k == "GOALS_ONLY" and mid not in goal_ids:
                why = "not a goal market"
            elif k == "CORNERS_OVER" and not mid.startswith(corner_pre):
                why = "not a corner market"
            elif hf and k in ("MORNING_KO", "EVENING_KO"):
                # [HFPTS 2026-11-02] the two slips split Top best 40 at the median kickoff: every Morning
                # leg kicks off no later than every Evening leg, and both hold Top best 40 legs only
                t = parse_iso(leg.get("kickoff_utc") or rec.get("kickoff_utc"))
                if t is None:
                    why = "kickoff window"
                elif (k == "MORNING_KO" and ev_first is not None and t > ev_first) or (
                    k == "EVENING_KO" and mo_last is not None and t < mo_last
                ):
                    why = "kickoff order"
                elif not m.get("ladder") and (leg.get("eventId"), leg.get("type_key")) not in top_keys:
                    # [v6 phase 2] ladder-v1 ranks Morning / Evening on their own (not cut from Top best 40)
                    why = "not in Top best 40"
            elif k in ("MORNING_KO", "EVENING_KO"):
                t = _ko_minutes(leg.get("kickoff_utc") or rec.get("kickoff_utc"))
                if t is None or (k == "MORNING_KO" and not lo <= t < hi) or (k == "EVENING_KO" and t < ev_lo):
                    why = "kickoff window"
            elif k == "XG_BACKED":
                # [2026-10-22 owner audit] This slip's rule is its own: an xG
                # fixture, a bet (never an Under), and a price inside the band.
                # The generic market-list test read `markets.<id>.slip_eligible`,
                # which names the seven themed slips and never XG_BACKED, so a
                # correct slip failed the audit on 10 legs.
                lo = _pget(P, "slips.xg_backed.odds_min", 1.5)
                hi = _pget(P, "slips.xg_backed.odds_max", 6.0)
                odds = leg.get("odds")
                side = str((leg.get("book_as") or {}).get("selection_desc") or (c or {}).get("side") or "")
                if not rec.get("xg_present"):
                    why = "no xG pair"
                elif side.strip().lower().startswith("under") or "_u" in mid:
                    why = "Under leg"
                elif not _is_num(odds) or not (lo - _ZERO_TOL <= float(odds) <= hi + _ZERO_TOL):
                    why = f"odds outside {lo:.2f}-{hi:.2f}"
            elif k in THEMED_SLIPS:
                # [§23.13 WS9-G] a themed slip draws only the markets the contract names for it
                blk = (m.get("markets") or {}).get(mid)
                if blk is not None and blk["slip_eligible"] and k not in blk["slip_eligible"]:
                    why = "not a market of this slip"
            if why:
                bad.append(f"{labels[k]}: {leg.get('type_key')} ({why})")
    add(
        "slip_rules",
        "Each leg of each slip meets the rules of its slip.",
        "Each slip has its own group of markets, its own start times or its own limits. The 7 slips have no odds limit.",
        bad,
        f"{n} slip legs",
    )
    # the board is the Top best 39 slip: each of its legs is the selection of its match
    picks_by = {r.get("eventId"): r["pick"].get("type_key") for r in m["picks"]}
    # [2026-11-30 owner] on a story board the picks come from the story selector and TOP39 is only the
    # price-only benchmark, so comparing them printed "40 failures" for a board that broke no rule
    story_board = any(r["pick"].get("tier") == "STORY" for r in m["picks"])
    off = [] if story_board else [
        f"{labels['TOP39']}: {l.get('type_key')}"
        for l in slips.get("TOP39", [])
        if picks_by.get(l.get("eventId")) != l.get("type_key")
    ]
    add(
        "board_is_top39",
        "Each leg of the Top best 39 slip is the selection of its match.",
        "The board and the Top best 39 slip use the same rule. They must name the same selection for a match.",
        off,
        f"{len(slips.get('TOP39', []))} board legs",
    )
    both = []
    for r in m["records"]:
        eid = r.get("eventId")
        mids = {str(l.get("market_id") or "") for k in m["slip_order"] for l in slips[k] if l.get("eventId") == eid}
        if mids & over_ids and mids & under_ids:
            both.append(f"{r.get('home')} v {r.get('away')}")
    add(
        "direction",
        "No match has an Over and an Under on the goal total.",
        "An Over and an Under on the same match win together only when the total sits between them.",
        both,
        "matches",
    )


def _hidden_line(h) -> str:
    """One hidden row as a sentence for the self-audit detail: what it was, its market, its reason.

    [audit 2026-10-22, WP-1a] `hidden_not_allowed` holds dicts, not display strings, so the reason
    is a machine code the reader (and a test) can match on.
    """
    if not isinstance(h, dict):
        return str(h)
    label = h.get("label") or h.get("type_key") or h.get("event_id") or "a row"
    return f"{label} (market {h.get('market_id') or 'unknown'}, {h.get('reason') or 'NO_REASON'})"


def self_audit(m: dict) -> list:
    """Checklist computed from the data. Each item: id, title, ok, detail, why."""
    P, picks, slips = m["P"], m["picks"], m["slips"]
    order, labels, eleven = m["slip_order"], m["slip_labels"], m["eleven"]
    seven = m.get("seven", False)
    edge_min = _pget(P, "gates.edge_min", 0.03)
    veto = _pget(P, "gates.veto_abs_gap", 0.15)
    p_min = _pget(P, "gates.p_min", 0.5)
    strong_min = _pget(P, "gates.strong_min_flags", 3)
    strong_opp = _pget(P, "gates.strong_max_opposing", 0)
    sup_min = _pget(P, "gates.supported_min_applicable", 2)
    cap_n = _pget(P, "caps.max_same_market_per_slip", 12)
    goals_free = bool(_pget(P, "caps.goal_markets_uncapped", False))
    max_picks = m["ceiling"]
    buf_min = _pget(P, "kickoff.analysis_min_minutes", 25)
    book_min = _pget(P, "kickoff.booking_min_minutes", 10)
    bank = _pget(P, "slips.bankers", {})
    bank_legs = bank.get("max_legs", 6)
    bank_p = bank.get("p_min", 0.7)
    bank_odds = bank.get("odds_max", 1.65)
    items = []

    def name(rec):
        return f"{rec.get('home')} v {rec.get('away')}"

    def add(cid, title, why, bad, total_label):
        items.append(
            {
                "id": cid,
                "title": title,
                "why": why,
                "ok": not bad,
                "violations": len(bad),
                "detail": (
                    f"All {total_label} pass."
                    if not bad
                    else f"{plural(len(bad), 'failure')}: " + "; ".join(bad[:5]) + (" ..." if len(bad) > 5 else "")
                ),
            }
        )

    def cint(block, key):
        """A count out of a block, or None when the block does not name one (never a guess).

        [audit 2026-10-22, WP-1a] The census and the slate ledger both carry counts; a missing or
        non-integer count must read as "not stated", so a check can say so instead of comparing to 0.
        """
        v = (block or {}).get(key) if isinstance(block, dict) else None
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    # 1. no restricted bet shipped (board picks and every slip leg)
    bad = []
    n_legs = sum(len(v) for v in slips.values())
    if seven:
        # [§23] allowed markets only: the rows the report hid are named here
        # [audit 2026-10-22, WP-1a] each row is named with its market id and its reason CODE, so a
        # failure says WHY the row was hidden, not only what it was
        add(
            "allowed_markets",
            "The board and every slip hold allowed markets only.",
            "ORACLE picks the allowed markets only. A row of any other market is not shown and fails this check.",
            [_hidden_line(h) for h in (m.get("hidden_not_allowed") or [])],
            f"{len(picks)} picks and {n_legs} slip legs",
        )
    else:
        for r in picks:
            p = r["pick"]
            if _restricted(P, p.get("cat"), p.get("side")):
                bad.append(f"{name(r)} {p.get('type_key')}")
        for k in order:
            for leg in slips[k]:
                c = m["leg_candidate"](leg)
                if c and _restricted(P, c.get("cat"), c.get("side")):
                    bad.append(f"{labels[k]}: {leg.get('type_key')}")
        add(
            "restricted",
            "The board has no Under selection and no other restricted selection.",
            "These markets never ship. A restricted best market moves to an Asian Handicap line.",
            bad,
            f"{len(picks)} picks and {n_legs} slip legs",
        )

    # 2. one pick per fixture (board and each slip)
    ids = [r.get("eventId") for r in picks]
    bad = [f"{e} appears {ids.count(e)} times" for e in sorted({i for i in ids if ids.count(i) > 1})]
    for k in order:
        seen = [l.get("eventId") for l in slips[k]]
        for e in sorted({i for i in seen if seen.count(i) > 1}):
            bad.append(f"{labels[k]} repeats {e}")
    add(
        "one_per_fixture",
        "Each match has 1 selection at most.",
        "A slip cannot hold 2 legs from the same match.",
        bad,
        f"{len(picks)} fixtures",
    )

    # 3. slip sizes
    bad = []
    if seven:
        # [§23] each slip has its own maximum (slips_meta.max_legs, else the params file)
        mx = _slips_params(P).get("max_legs") or {}
        for k in order:
            lim = ((m["method"].get("slips_meta") or {}).get(k) or {}).get("max_legs", mx.get(k, max_picks))
            if len(slips[k]) > lim:
                bad.append(f"{labels[k]} has {len(slips[k])} legs (limit {lim})")
        add(
            "slip_sizes",
            "Each slip has its maximum of legs or fewer.",
            "The maximum is not a target. A slip with no leg that meets its rules has no code.",
            bad,
            "slip sizes",
        )
    elif eleven:
        for k in order:
            if len(slips[k]) > max_picks:
                bad.append(f"{labels[k]} has {len(slips[k])} legs (limit {max_picks})")
        add(
            "slip_sizes",
            f"Each slip has {max_picks} legs or fewer.",
            f"{max_picks} is a maximum, not a target. A slip with no leg that meets its rules has no code.",
            bad,
            "slip sizes",
        )
    else:
        for k in ("GOALS", "GOALRICH", "ACCA39"):
            if len(slips[k]) > max_picks:
                bad.append(f"{SLIP_LABELS[k]} has {len(slips[k])} legs (limit {max_picks})")
        if len(slips["BANKERS"]) > bank_legs:
            bad.append(f"{BANKERS_LABEL} has {len(slips['BANKERS'])} legs (limit {bank_legs})")
        add(
            "slip_sizes",
            f"The 39-acca has {max_picks} legs or fewer.",
            f"{max_picks} is a maximum, not a target. The slip named {BANKERS_LABEL} has {bank_legs} legs or fewer. The full board has no limit on legs.",
            bad,
            "slip sizes",
        )

    # 4. cap per bet type
    bad = []
    for k in order:
        counts: dict = {}
        for leg in slips[k]:
            c = m["leg_candidate"](leg)
            if goals_free and is_goal_market(c):
                continue
            if eleven and (k in LOW_FLOOR_SLIPS or k in ("AH", "CORNERS") or leg.get("market_id") == "dc_12" or c.get("contract_market_type") == "dc_12"):
                continue  # §18.1: these have no limit for each market type
            ct = c.get("cap_type") or leg.get("type_key")
            counts[ct] = counts.get(ct, 0) + 1
        for ct, n in sorted(counts.items()):
            if n > cap_n:
                bad.append(f"{labels[k]}: {ct} x{n}")
    if not seven:  # [§23] the seven slips have no limit for each market type
        add(
            "cap_per_type",
            f"A slip has {cap_n} legs or fewer of each market type.",
            (
                "This limits each market type in a slip. A goal market, the Asian Handicap slip, the Corners Only slip and the Double Chance Home or Away market have no such limit."
                if eleven
                else "This limits each market type in a slip. A goal market has no such limit."
            )
            if goals_free
            else "This limits each market type in a slip.",
            bad,
            f"{len(order)} slips",
        )

    # 5. flags rule (groups of data sources when the engine wrote them, else families)
    grp_min = _pget(P, "evidence_groups.strong_min_groups", strong_min)
    grp_alt = _pget(P, "evidence_groups.strong_alt_min_groups", 2)
    grp_sup = _pget(P, "gates.supported_min_green", sup_min)
    bad = []
    v6_board = bool(m.get("ladder"))   # [v7 18 Nov] a v6/v7 board ranks on price: no source list, no data-vs-price gap to judge
    if v6_board:
        picks_for_flags = []
    elif m.get("hfpts"):
        # [HFPTS 2026-11-02] "no group against" is replaced by source agreement: the share of the
        # sources whose own probability is 60% or more (the engine's `pat_agree`) is at least the engine's pat_agree_min (70% since 2026-11-04).
        # A pick with no source list is not judged (the engine did not write one).
        for r in picks:
            ag = sfpt_agree(r["pick"])
            sf_ = r["pick"].get("sfpt") if isinstance(r["pick"], dict) else None
            bar = 0.60 if isinstance(sf_, dict) and sf_.get("fam") in ("1UP", "DNB / No Bet", "First Goal") else hfpts_agree_min(m)   # coverage-slot markets: engine pat_ok_cov bar
            if ag is not None and ag < bar - _ZERO_TOL:
                bad.append(f"{name(r)} ({ag * 100:.0f}% of the sources agree)")
        add(
            "flags",
            f"At least {hfpts_agree_min(m) * 100:.0f}% of the sources agree with each selection.",
            "A source agrees when its own probability for the selection is 60% or more. A group of sources that is against does not fail a selection by itself.",
            bad,
            f"{len(picks)} picks",
        )
        picks_for_flags = []
    else:
        picks_for_flags = picks
    for r in picks_for_flags:
        p = r["pick"]
        g, o, a, by_group = flag_counts(p)
        if by_group:
            strong_ok = o <= strong_opp and (g >= grp_min or (g >= grp_alt and g == a))
        else:
            strong_ok = g >= strong_min and o <= strong_opp
        # [2026-10-22 owner audit] The SUPPORTED test used to demand EVERY
        # applicable group green (`g == a`), the 2026-10-11 family-level rule.
        # The engine moved to evidence groups on 2026-10-15.2 (D2) where a
        # neutral group is allowed: `supported_min_applicable` groups must rate
        # the selection, `supported_min_green` of them must be green, 0 opposing
        # (directive_select._flags_supported). AC Omonia v Benfica (2 green, 1
        # neutral, 3 applicable) shipped SUPPORTED and this check called the
        # board wrong. The audit now reads the same contract the engine reads.
        support_ok = (p.get("tier") == "SUPPORTED" and a >= sup_min and o == 0
                      and g >= grp_sup)
        if not (strong_ok or support_ok):
            bad.append(f"{name(r)} ({g} green, {o} opposing, {a} applicable)")
    if m.get("hfpts") or v6_board:
        pass
    elif any(flag_counts(r["pick"])[3] for r in picks):
        add(
            "flags",
            f"Each selection has {grp_min} green groups or more and none against, or {grp_sup} green groups at the supported tier.",
            "A group is a set of data sources that share their data. A supported selection needs 2 groups that rate it, 2 of them green, and none against.",
            bad,
            f"{len(picks)} picks",
        )
    else:
        add(
            "flags",
            f"Each selection has {strong_min} green flags or more and none against, or all families that rate it agree.",
            (
                "A selection can have fewer green flags only when all families that rate it agree."
                if eleven
                else "Only the 39-acca can hold a selection that rests on full agreement and fewer green flags."
            ),
            bad,
            f"{len(picks)} picks",
        )

    # 6. value gates
    bad = []
    if v6_board:
        pass                           # directive-method gates; the v6/v7 board has its own value rule in the engine
    elif m.get("hfpts"):
        # [HFPTS 2026-11-02] the 2-point gap rule: the stats probability beats the de-vigged price by
        # 2 points or more (`min_gap`). A larger gap is clipped by the engine, not refused.
        for r in picks:
            p = r["pick"]
            gap, pp = sfpt_gap(p), _gate_p(p)
            if gap is None:
                continue  # no stats probability written: nothing to judge
            fam_ = (p.get("sfpt") or {}).get("fam") if isinstance(p.get("sfpt"), dict) else None
            sf_ = p.get("sfpt") if isinstance(p.get("sfpt"), dict) else {}
            if _is_num(sf_.get("p_stats")):
                # 2026-11-04: the probability floor reads the probability FROM THE DATA, as the engine's own pattern rule does
                # (stats hit >= 60%); the blended `p` sits under 50% by design for a long price (Over 2.5 @ 2.10: market 45%,
                # pinned by test_pattern_qualifier_reads_the_unclipped_stats_probability) and for a refund line (DNB: win 49%)
                pp = sf_["p_stats"]
            # review 2026-11-04: total corners are exempt from the 2-point gap (stats must still not sit below the price)
            need = 0.0 if fam_ == "Corners Total" and os.environ.get("HFPTS_CORNER_GAP", "waive").lower() != "on" else HFPTS_MIN_GAP
            if gap < need - _ZERO_TOL or (_is_num(pp) and pp < p_min - _ZERO_TOL):
                bad.append(f"{name(r)} (gap {pts(gap)}, p {pct(pp)})")
        add(
            "value_gates",
            f"Each probability from the data beats the price by {HFPTS_MIN_GAP * 100:.0f} points or more and each probability from the data is {p_min * 100:.0f}% or more.",
            "The gap is the probability from the data minus the probability in the price. A gap under 2 points is noise.",
            bad,
            f"{len(picks)} picks",
        )
    else:
        for r in picks:
            p = r["pick"]
            e, pp = p.get("edge"), _gate_p(p)
            if not (_is_num(e) and _is_num(pp)) or e < edge_min - _ZERO_TOL or abs(e) > veto + _ZERO_TOL or pp < p_min - _ZERO_TOL:
                bad.append(f"{name(r)} (edge {pts(e)}, p {pct(pp)})")
        add(
            "value_gates",
            f"Each edge is from {edge_min * 100:.0f} to {veto * 100:.0f} points and each probability is {p_min * 100:.0f}% or more.",
            "A small edge is noise. A very large edge means the data and the market disagree too much.",
            bad,
            f"{len(picks)} picks",
        )

    # 6b. EV gate (METHOD section 16.6): present only when the engine wrote it, and not a test
    # for picks when the engine turned it off (section 19.3: it is shown, not applied)
    ev_applies = (m["method"].get("method") or {}).get("ev_gate_picks") is not False and not seven
    if ev_applies and any(_is_num(r["pick"].get("ev_gate")) for r in picks):
        ev_min = _pget(P, "gates.ev_min", 0.0)
        bad = []
        for r in picks:
            eg = r["pick"].get("ev_gate")
            if not _is_num(eg) or eg < ev_min - _ZERO_TOL:
                bad.append(f"{name(r)} (EV gate {spct(eg)})")
        add(
            "ev_gate",
            f"Each selection passes the gate for value at the real odds.",
            f"The gate needs a value of {ev_min * 100:.0f}% or more. A value below that means that the odds are too low for the chance.",
            bad,
            f"{len(picks)} picks",
        )

    # 7. kickoff buffer
    bad = []
    now = m["now"]
    if now is not None:
        for r in picks:
            ko = parse_iso(r.get("kickoff_utc"))
            if ko is None or (ko - now) <= timedelta(minutes=buf_min):
                bad.append(f"{name(r)} kicks off {fmt_ko(r.get('kickoff_utc'))}")
    else:
        bad.append("analysis clock missing")
    add(
        "kickoff",
        f"Each match starts more than {buf_min} minutes after the analysis time.",
        f"A price can change for a match that starts soon. The slip needs a margin of {book_min} more minutes before the start.",
        bad,
        f"{len(picks)} picks",
    )

    if seven:
        _seven_rule_items(m, add)
    elif eleven:
        items.extend(_slip_rule_items(m, add))
    else:
        # 8. SUPPORTED only in the 39-acca
        bad = []
        for k in order:
            if k == "ACCA39":
                continue
            for leg in slips[k]:
                if leg.get("tier") == "SUPPORTED":
                    bad.append(f"{SLIP_LABELS[k]}: {leg.get('type_key')}")
        add(
            "supported_scope",
            "Only the 39-acca holds weaker selections.",
            "All other slips hold strong selections only.",
            bad,
            "slips",
        )

        # 9. bankers
        bad = []
        for leg in slips["BANKERS"]:
            c = m["leg_candidate"](leg)
            rec = m["by_event"].get(leg.get("eventId")) or {}
            if (
                not (_is_num(c.get("p")) and c["p"] >= bank_p - _ZERO_TOL)
                or not (_is_num(leg.get("odds")) and leg["odds"] <= bank_odds + _ZERO_TOL)
                or len(c.get("green") or []) != len(c.get("applicable") or [None])
                or (bank.get("senior_only", True) and not (rec.get("labels") or {}).get("senior"))
            ):
                bad.append(f"{rec.get('home')} v {rec.get('away')}")
        add(
            "bankers",
            f"Each leg of the slip named {BANKERS_LABEL} meets its rules.",
            f"The rules are a probability of {bank_p * 100:.0f}% or more, odds of {bank_odds:.2f} or less and full agreement among the families.",
            bad,
            f"{len(slips['BANKERS'])} legs of that slip",
        )

    # 10. the census is a partition of the records, not a recount of the page
    #
    # [audit 2026-10-22, WP-1a, D5] This check used to compare the RENDERED board with the engine's
    # census: 3 rows survived the market filter, `census.STRONG` was 5, and the page told the owner
    # "Do not use this board" about a board that was correct. The census is a partition of the match
    # records -- every record is analysed or it is not, and every analysed record is a pick or a no
    # bet -- so it is checked against the records, which are the thing it counted.
    # Two shapes are in the wild and the numbers below are read from the records, so both are exact:
    # METHOD 2026-10-11.1 counted EVERY non-PICK record in `census.NO_BET` (the rows that never
    # reached an analysis included), 2026-10-19.3 counts the analysed no-bets only. The third
    # comparison (NO BET) used to be hardwired to `want=None` and could never fail; it is live.
    cen = m["census"] if isinstance(m["census"], dict) else {}
    recs = m["records"]
    pairs = [r for r in recs if r.get("status") != "PICK" and isinstance(r.get("no_bet"), dict)]
    n_all = len(pairs)
    n_an = sum(1 for r in pairs if r["no_bet"].get("reason") not in _NOT_ANALYSED)
    n_pick = sum(1 for r in recs if r.get("status") == "PICK")
    ev, an, strong, sup, nob = (cint(cen, k) for k in ("events", "analysed", "STRONG", "SUPPORTED", "NO_BET"))
    bc = cint(cen, "BETTING_CLOSED") or 0
    ins = cint(cen, "INSUFFICIENT_DATA") or 0
    dem = cint(cen, "DATA_ENTITY_MISMATCH") or 0
    bad = []
    if nob is None:
        bad.append("NO BET: the census does not count it")
    elif nob not in (n_an, n_all):
        bad.append(f"NO BET: records {n_an} analysed ({n_all} in all), census {nob}")
    if an is None or ev is None:
        bad.append("the census does not name its events and its analysed count")
    else:
        if strong is None or sup is None:
            bad.append("the census does not count STRONG and SUPPORTED")
        elif strong + sup != n_pick:
            bad.append(f"STRONG + SUPPORTED: records {n_pick} picks, census {strong + sup}")
        # the 2026-10-11.1 shape: NO_BET is the whole non-PICK population, so the not-analysed
        # rows sit outside `analysed` and must be added back to reach `events`
        whole = nob is not None and nob == n_all and n_all != n_an
        # [2026-10-22 owner audit] The 2026-10-19.3 shape counts the three
        # pre-analysis buckets separately (BETTING_CLOSED, INSUFFICIENT_DATA,
        # DATA_ENTITY_MISMATCH) and `analysed` already excludes all three. The
        # old check added INSUFFICIENT_DATA + DATA_ENTITY_MISMATCH to `analysed`
        # AND left them out of `events`, so a correct census (116 = 87 + 16 + 12
        # + 1) was reported as two failures. Both identities now match the
        # engine's own partition, and DATA_ENTITY_MISMATCH joins the
        # not-analysed set for the record-side count above.
        extra = ins + dem
        if whole:
            if an != (strong or 0) + (sup or 0) + n_an:
                bad.append(f"ANALYSED: records {n_pick} picks and {n_an} no bets, census {an}")
        else:
            if an != (strong or 0) + (sup or 0) + (nob or 0):
                bad.append(
                    f"ANALYSED: STRONG {strong} + SUPPORTED {sup} + NO BET {nob}, census {an}"
                )
        if ev != an + bc + extra:
            bad.append(f"EVENTS: analysed {an} + {bc} closed + {ins} without data + {dem} mismatch, census {ev}")
    add(
        "census",
        "The census counts equal the counts of the match records.",
        "Every record ends as a selection, as no selection, or as a match that never reached the analysis. The counts must add up and name what the records hold.",
        bad,
        "census counts",
    )
    # 11. the page is cross-checked against the artifacts, never against its own filter
    #
    # [audit 2026-10-22, WP-1a, D5] `boardCounts.selectedRows` counts the board rows the audit gate
    # KEPT, and the same block counts the rows it quarantined. A row the slate names is either drawn
    # on the page or in `hidden_not_allowed` with its reason; it is never silently lost. The second
    # half is the code file: every booked leg of a code must be drawn. On the 2026-10-22 board
    # `UNB9DG` held 4 legs and the page drew 3 of them.
    bad = []
    lid = (m.get("slate") or {}).get("boardCounts") or {}
    sel = cint(lid, "selectedRows")
    hidden_picks = [h for h in (m.get("hidden_not_allowed") or []) if h.get("kind") == "pick"]
    if sel is not None:
        if seven:
            # `selectedRows` counts the rows the audit gate KEPT; its quarantined rows stay in the
            # method records, so kept + quarantined is the number of picks the engine made. The
            # page must never show fewer rows than that, and it may show more (a seven-slip file
            # rendered against a slate written for an older slip family), so the count is a floor,
            # not an equality; identity is checked row by row below.
            ledger = sel + (cint(lid, "quarantinedRows") or 0)
            shown = len(picks) + len(hidden_picks)
            if ledger > shown:
                bad.append(f"BOARD ROWS: the slate names {ledger} rows, the page shows {shown}")
            rows = (m.get("slate") or {}).get("selectedTop39")
            on_page = {str(r.get("eventId")) for r in picks} | {str(h.get("event_id")) for h in hidden_picks}
            for row in rows if isinstance(rows, list) else []:
                eid = str((row or {}).get("eventId") or "")
                if eid and eid not in on_page:
                    bad.append(f"BOARD ROWS: the slate names {eid}, the page shows no row for it")
        else:
            rows = (m.get("slate") or {}).get("selectedTop39")
            if isinstance(rows, list) and len(rows) != sel:
                bad.append(f"BOARD ROWS: the slate lists {len(rows)} rows, its ledger names {sel}")
    for k, c in (m.get("codes") or {}).items():
        want = c.get("legCount")
        if not isinstance(want, int) or isinstance(want, bool):
            continue
        drawn = slips.get(k) or []
        booked = {str(i) for i in (c.get("event_ids") or [])}
        have = sum(1 for l in drawn if str(l.get("eventId")) in booked) if booked else len(drawn)
        # with the booked legs named, every one of them must be drawn (and no more); with none
        # named, the page must not draw fewer legs than the code holds
        wrong = have != want if booked else have < want
        if wrong:
            bad.append(f"{labels.get(k, k)}: {c.get('code')} holds {want} legs, the page draws {have}")
    add(
        "page_vs_artifacts",
        "The page shows every row that the slate and the code file count.",
        "The slate counts the board rows the audit kept and the rows it took out. The code file counts the legs of each code. A row that is not on the page must carry its reason.",
        bad,
        "page counts",
    )



    # 12. the slate board is the 39-acca (the older five-slip files only)
    if not eleven:
        slate_rows = m["slate"].get("selectedTop39") or []
        a = sorted(str(r.get("eventId")) for r in slate_rows)
        b = sorted(str(l.get("eventId")) for l in slips["ACCA39"])
        add(
            "board_is_acca",
            "The board on the slate is the 39-acca.",
            "The slate and the method records must name the same matches.",
            [] if a == b else [f"slate has {len(a)} rows, 39-acca has {len(b)} legs, or the matches differ"],
            f"{len(b)} board rows",
        )
    return items


# ───────────────────────────── scorelines ─────────────────────────────────


def score_grid(lh: float, la: float, rho: float, max_goals: int = 10):
    """Dixon-Coles score grid (method spec 4.1)."""

    def pois(lam):
        lam = max(lam, 1e-6)
        return [math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1)) for k in range(max_goals + 1)]

    ph, pa = pois(lh), pois(la)
    g = [[ph[i] * pa[j] for j in range(max_goals + 1)] for i in range(max_goals + 1)]
    g[0][0] *= 1 - lh * la * rho
    g[0][1] *= 1 + lh * rho
    g[1][0] *= 1 + la * rho
    g[1][1] *= 1 - rho
    s = sum(sum(row) for row in g)
    return [[v / s for v in row] for row in g]


def score_grid_ft(lh: float, la: float, rho: float, sh=None, coherent: bool = False, max_goals: int = 10):
    """Full-time score grid. With `coherent` (METHOD section 16.7) it is the
    convolution of the first-half grid and the second-half grid, each built with
    the same rho; `sh` is the first-half share of the goals. The grid then has
    (2 * max_goals + 1) cells per side. Without it, the single grid of 4.1."""
    if not (coherent and _is_num(sh)):
        return score_grid(lh, la, rho, max_goals)
    F = score_grid(lh * sh, la * sh, rho, max_goals)
    S = score_grid(lh * (1 - sh), la * (1 - sh), rho, max_goals)
    n = max_goals + 1
    m = 2 * max_goals + 1
    out = [[0.0] * m for _ in range(m)]
    for a in range(n):
        for b in range(n):
            f = F[a][b]
            if f == 0.0:
                continue
            for c in range(n):
                row = out[a + c]
                Sc = S[c]
                for d in range(n):
                    row[b + d] += f * Sc[d]
    return out


def combined_rates(rec: dict):
    """Weighted goal rates over the families that vote on the pick (method spec 4.7)."""
    pick = rec.get("pick") or {}
    voting = pick.get("per_family") or {}
    fams = rec.get("families") or {}
    sw = lh = la = 0.0
    used = []
    for k, f in fams.items():
        if not isinstance(f, dict) or not f.get("applicable") or k not in voting:
            continue
        w = f.get("w")
        if not (_is_num(w) and w > 0 and _is_num(f.get("lh")) and _is_num(f.get("la"))):
            continue
        sw += w
        lh += w * f["lh"]
        la += w * f["la"]
        used.append((k, w, f["lh"], f["la"]))
    if sw <= 0:
        return None
    return {"lh": lh / sw, "la": la / sw, "families": used}


def top_scorelines(rec: dict, n: int = 3, max_goals: int = 10, coherent: bool = False):
    """Most likely scores: the weight-mixed grid of the voting families."""
    pick = rec.get("pick") or {}
    given = pick.get("top_scorelines") or rec.get("top_scorelines")
    if isinstance(given, list) and given:
        return given[:n]
    cal = rec.get("calibration") or {}
    rho = cal.get("rho")
    cr = combined_rates(rec)
    if cr is None or not _is_num(rho) or pick.get("cls") == "C":
        return []
    sw = sum(w for _, w, _, _ in cr["families"])
    sh = rec.get("fh_share")
    size = 2 * max_goals + 1 if coherent and _is_num(sh) else max_goals + 1
    mix = [[0.0] * size for _ in range(size)]
    for _, w, lh, la in cr["families"]:
        g = score_grid_ft(lh, la, rho, sh, coherent, max_goals)
        for i in range(size):
            for j in range(size):
                mix[i][j] += w * g[i][j] / sw
    cells = sorted(((mix[i][j], i, j) for i in range(size) for j in range(size)), reverse=True)
    return [{"home": i, "away": j, "p": p} for p, i, j in cells[:n]]


# ───────────────────────────── plain-English text ─────────────────────────


def plain_type(type_key) -> str:
    return str(type_key or "").replace("Over/Under ", "").strip() or "—"


#: [WP1] Banker badge: the single-pick banker gate, read off the params the way
#: the engine reads it (`gates.banker_odds_min/max`, `gates.banker_p_min`, with
#: the goal-rich low-odds exception at `gates.goalrich_low_floor` for the named
#: low goal markets). A pick already passed the edge/veto/flags gates, so the
#: badge checks the probability and the odds band only.
BANKER_LOW_IDS = ("ou_o15", "tth_o05", "tta_o05", "ou_o05", "fh_o05")


def _banker_window(P: dict) -> tuple:
    g = _pget(P, "gates", {}) or {}
    return (
        g.get("banker_odds_min", 1.25),
        g.get("banker_odds_max", 1.65),
        g.get("banker_p_min", 0.80),
    )


def _banker_low_floor(P: dict) -> float:
    g = _pget(P, "gates", {}) or {}
    return g.get("goalrich_low_floor", g.get("odds_min_goalrich_over", 1.15))


def _banker_odds_ok(p: dict, rec: dict, P: dict) -> bool:
    lo, hi, _ = _banker_window(P)
    o = p.get("odds")
    if not _is_num(o):
        return False
    if lo <= o <= hi:
        return True
    gr = bool((rec.get("labels") or {}).get("goal_rich"))
    return bool(gr and p.get("market_id") in BANKER_LOW_IDS and _banker_low_floor(P) <= o < lo)


def banker_chip(p: dict, rec: dict, P: dict) -> str:
    """A `banker` chip for a pick inside the banker band, else ""."""
    _, _, p_min = _banker_window(P)
    pv = p.get("p_vote") if _is_num(p.get("p_vote")) else p.get("p")
    if _is_num(pv) and pv >= p_min and _banker_odds_ok(p, rec, P):
        return _chip("banker", "good", data=True)
    return ""


#: [WP1] Short display labels for markets the engine scores from WP1 on. Anything
#: not named here renders as its own type key, so a new market is never blank.
MARKET_LABELS = {
    "1st Half - Over/Under Over 0.5": "FH Over 0.5",
    "Over/Under Under 3.5": "Under 3.5",
    "Over/Under Under 4.5": "Under 4.5",
}
#: Goal Bounds alternative bands (mirror the `gb` column of market_scorer): the
#: report shows the band, not the raw feed selection.
GB_ALT_LABELS = {
    "2-5+": "GB 2-5+",
    "3-5+": "GB 3-5+",
    "1-5+": "GB 1-5+",
    "1-3+": "GB 1-3+",
    "2-3+": "GB 2-3+",
    "3+": "GB 3+",
    "0-1": "GB 0-1",
    "0-2": "GB 0-2",
    "0": "GB 0",
}


#: [§23] Display labels of the allowed markets in a seven-slip file (exact type keys).
MARKET_LABELS_SEVEN = {
    "GG/NG Yes": "BTTS / GG",
    "Over/Under Over 2": "Asian Over 2",
    "Over/Under Over 3": "Asian Over 3",
    "Over/Under Over 2.0": "Asian Over 2",
    "Over/Under Over 3.0": "Asian Over 3",
    "Over/Under Under 3.5": "Under 3.5",
    "Over/Under Under 4.5": "Under 4.5",
}
_SEVEN_LABEL_RES = (
    (re.compile(r"^Over/Under Over ([\d.]+)$"), lambda m: f"Over {m.group(1)}"),
    (re.compile(r"^(Home|Away) O/U Over ([\d.]+)$"), lambda m: f"{m.group(1)} Over {m.group(2)}"),
    (re.compile(r"^(?:Home|Away) Team Or Over (Home|Away) or Over ([\d.]+)$"), lambda m: f"{m.group(1)} or Over {m.group(2)}"),
    (re.compile(r"^Corners - Over/Under Over ([\d.]+)$"), lambda m: f"Total Corners Over {m.group(1)}"),
    (re.compile(r"^Home Team Total Corners Over ([\d.]+)$"), lambda m: f"Home Corners Over {m.group(1)}"),
    (re.compile(r"^Away Team Total Corners Over ([\d.]+)$"), lambda m: f"Away Corners Over {m.group(1)}"),
)


def market_label(type_key, seven: bool = False) -> str:
    """Short display label for a selection's type key (new markets first). With `seven` the labels of
    the allowed markets are used (BTTS / GG, Asian Over 2, corner lines)."""
    t = str(type_key or "")
    if seven:
        if t in MARKET_LABELS_SEVEN:
            return MARKET_LABELS_SEVEN[t]
        for rx, fn in _SEVEN_LABEL_RES:
            mo = rx.match(t)
            if mo:
                return fn(mo)
        return t
    if t in MARKET_LABELS:
        return MARKET_LABELS[t]
    m = re.match(r"^1st Half - Over/Under Over ([\d.]+)$", t)
    if m:
        return f"FH Over {m.group(1)}"
    m = re.match(r"^Over/Under (Under (?:3\.5|4\.5))$", t)
    if m:
        return m.group(1)
    m = re.match(r"^Goal Bounds( - (Home|Away))? (.+)$", t)
    if m and m.group(3) in GB_ALT_LABELS:
        who = f" {m.group(2)}" if m.group(2) else ""
        return f"GB{who} {m.group(3)}"
    return t


#: [§23] Plain words for the codes that only a seven-slip file carries (rule checks and pick rules).
SEVEN_WHY_PLAIN = {
    "LOW_SCORING": "the recent matches have too few goals for this Over",
    "CONSISTENCY": "the recent matches do not show the goals that this Over needs",
    "SLUMP": "the recent matches show too many goals for this Under",
    "LOW_ENV": "the bookmaker and the season and recent form do not show a low-scoring match for this Under",
    "TEAM_BLANKS": "the team often fails to score",
    "AWAY_FORM": "the form of the away team is weak",
    "ROUTE_WEAK": "one of the two ways to win is weak",
    "BTTS_FORM": "the recent matches do not show both teams scoring",
    "EMPIRICAL": "past matches of the same kind do not support the price",
    "GAME_STATE": "the team is a strong favourite, so its corner count may fall",
    "DIRECTION": "the match has a selection on the other side of the goal total",
    "ANALYST_VETO": "the Opus review vetoed it",
    "ANALYST_REMOVE": "the Sonnet verifier removed it",
}


def why_plain(code: str, P: dict, seven: bool = False) -> str:
    if seven:
        if code in SEVEN_WHY_PLAIN:
            return SEVEN_WHY_PLAIN[code]
        if code.startswith("PICK_FLOOR"):
            return "this market is picked only when the odds are above 1.25"
    edge_min = _pget(P, "gates.edge_min", 0.03) * 100
    veto = _pget(P, "gates.veto_abs_gap", 0.15) * 100
    p_min = _pget(P, "gates.p_min", 0.5) * 100
    m = re.match(r"OPPOSING\((\d+)\)", code)
    if m:
        n = int(m.group(1))
        return f"{plural(n, 'source')} rated it against the bet" if n == 1 else f"{n} sources rated it against the bet"
    m = re.match(r"FLAGS\((\d+) of (\d+)\)", code)
    if m:
        return f"only {m.group(1)} of {m.group(2)} sources agree"
    if code == "EV_NEGATIVE":
        return "the value test is negative at these odds"
    if code.startswith("EDGE"):
        return f"edge is under {edge_min:.0f} points"
    if code.startswith("VETO"):
        return f"gap to the market is over {veto:.0f} points"
    if code.startswith("P("):
        return f"our chance is under {p_min:.0f}%"
    if code == "BANKER_ODDS":
        lo = _pget(P, "gates.banker_odds_min", 1.25)
        hi = _pget(P, "gates.banker_odds_max", 1.65)
        return f"odds are outside {lo:g} to {hi:g}"
    if code == "BANKER_P":
        return f"our chance is under {_pget(P, 'gates.banker_p_min', 0.8) * 100:.0f}%"
    if code == "BANKER_EDGE":
        return f"edge is under {edge_min:.0f} points"
    if code == "AH_UNDERDOG_VETO":
        return "the Asian Handicap underdog line failed the safety check"
    return code


def pivot_note(p: dict) -> str:
    pv = p.get("pivot")
    if not isinstance(pv, dict):
        return ""
    step = PIVOT_STEP_PLAIN.get(pv.get("step"), "")
    note = f"ORACLE does not allow {plain_type(pv.get('from_type_key'))}. ORACLE used {p.get('type_key')} instead"
    return note + (f" ({step})." if step else ".")


# ───────────────────────────── HTML parts ─────────────────────────────────

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#14181f;--mut:#566070;--line:#d9dee6;--acc:#0b5fff;
--good:#0a7a3d;--goodbg:#e3f5ea;--bad:#b3261e;--badbg:#fdeceb;--warn:#8a5a00;--warnbg:#fff4d6;--chip:#eef1f6}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#0f1218;--card:#171b23;--ink:#e8ecf2;--mut:#9aa6b8;--line:#2a3140;--acc:#6aa0ff;
--good:#5fd68e;--goodbg:#12301f;--bad:#ff8a80;--badbg:#3a1714;--warn:#f2c14e;--warnbg:#33290d;--chip:#222836}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:16px}
h1{font-size:1.5rem;margin:.2em 0}
h2{font-size:1.2rem;margin:0 0 .5em}
h3{font-size:1rem;margin:.9em 0 .4em}
p{margin:.4em 0}
a{color:var(--acc)}
.sub{color:var(--mut);margin:0 0 .6em}
nav.toc{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}
nav.toc a{background:var(--chip);border-radius:999px;padding:3px 10px;text-decoration:none;font-size:.85rem;color:var(--ink)}
section.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:14px 0}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;margin:10px 0}
.kpi{background:var(--chip);border-radius:8px;padding:8px 10px}
.kpi b{display:block;font-size:1.25rem}
.kpi span{color:var(--mut);font-size:.8rem}
.tblwrap{overflow:auto;max-height:70vh;-webkit-overflow-scrolling:touch}
@media (max-width:640px){.cols{grid-template-columns:1fr}.pick-card>summary{gap:4px}}
.book{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 12px;margin:10px 0}
.book-line{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 10px;padding:5px 0;border-bottom:1px solid var(--line)}
.book-line:last-child{border-bottom:0}
.book-line .code{font-size:1.05rem;user-select:all}
table{border-collapse:collapse;width:100%;font-size:.88rem}
th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{background:var(--chip);font-weight:600;white-space:nowrap}
thead th{position:sticky;top:0;z-index:1}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
th button{all:unset;cursor:pointer;font-weight:600}
th button:after{content:" \\2195";color:var(--mut);font-size:.8em}
th[aria-sort=ascending] button:after{content:" \\2191";color:var(--acc)}
th[aria-sort=descending] button:after{content:" \\2193";color:var(--acc)}
.chip{display:inline-block;background:var(--chip);border-radius:999px;padding:1px 8px;font-size:.75rem;margin:1px 2px 1px 0;white-space:nowrap}
.chip.good{background:var(--goodbg);color:var(--good)}
.chip.bad{background:var(--badbg);color:var(--bad)}
.chip.warn{background:var(--warnbg);color:var(--warn)}
.ok{color:var(--good);font-weight:600}
.no{color:var(--bad);font-weight:600}
.na{color:var(--mut);font-weight:600}
.mut{color:var(--mut)}
.mono{font-family:ui-monospace,Consolas,monospace}
.code{font-family:ui-monospace,Consolas,monospace;font-weight:700;letter-spacing:.04em}
.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:8px 0}
.controls select,.controls input[type=search],.controls button{font:inherit;padding:4px 8px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--ink)}
.controls button{cursor:pointer}
details.pick-card{border:1px solid var(--line);border-radius:8px;margin:8px 0;background:var(--card)}
details.pick-card>summary{cursor:pointer;padding:8px 10px;list-style:none;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
details.pick-card>summary::-webkit-details-marker{display:none}
details.pick-card>summary:before{content:"\\25B8";color:var(--mut)}
details.pick-card[open]>summary:before{content:"\\25BE"}
.card-body{padding:4px 12px 12px;border-top:1px solid var(--line)}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:12px}
.cols>div{min-width:0}
.mono,td,dd{overflow-wrap:anywhere}
.vote{font-weight:700}
.vote.green{color:var(--good)}
.vote.opposing{color:var(--bad)}
.vote.neutral{color:var(--mut)}
.banner{border-radius:8px;padding:8px 12px;margin:8px 0}
.banner.good{background:var(--goodbg);color:var(--good)}
.banner.bad{background:var(--badbg);color:var(--bad)}
.banner.warn{background:var(--warnbg);color:var(--warn)}
dl.gloss{display:grid;grid-template-columns:minmax(120px,220px) 1fr;gap:4px 14px;margin:0}
dl.gloss dt{font-weight:600}
dl.gloss dd{margin:0}
dl.gloss dd+dd{grid-column:2}
footer{color:var(--mut);font-size:.8rem;margin:18px 0}
[hidden]{display:none!important}
@media (max-width:640px){
 .wrap{padding:12px 16px}
 table.stack thead{display:none}
 table.stack tr{display:block;border:1px solid var(--line);border-radius:8px;margin:8px 0;padding:4px 8px}
 table.stack td{display:flex;justify-content:space-between;gap:10px;border:0;padding:3px 0;text-align:right}
 table.stack td:before{content:attr(data-label);color:var(--mut);text-align:left}
 table.plain td{display:block;text-align:left}
 table.plain td:before{content:none}
 .card-body .tblwrap table{min-width:0;max-width:100%}
 details.slip-legs table.stack tr{display:flex;flex-wrap:wrap;gap:2px 10px;padding:4px 8px;margin:4px 0}
 details.slip-legs table.stack td{display:none;padding:0}
 details.slip-legs table.stack td[data-label=Match],details.slip-legs table.stack td[data-label=Selection],details.slip-legs table.stack td[data-label=Odds]{display:block;text-align:left}
 details.slip-legs table.stack td[data-label=Match]{flex:1 1 100%}
 details.slip-legs table.stack td[data-label=Match] .lg{display:none}
 details.slip-legs table.stack td:before{content:none}
 table.stack td:first-child{display:block;text-align:left}
 table.stack td:first-child:before{content:none}
 dl.gloss{grid-template-columns:1fr}
 dl.gloss dd+dd{grid-column:1}
 table.facts,table.facts tbody,table.facts tr,table.facts th,table.facts td{display:block;width:100%}
 table.facts th{background:none;border:0;padding-bottom:0;color:var(--mut);white-space:normal}
 .chip{white-space:normal}
}
"""

JS = """
(function(){
  var $=function(s,r){return (r||document).querySelector(s)};
  var $$=function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  var slip=$('#f-slip'),tier=$('#f-tier'),gr=$('#f-gr'),q=$('#f-q'),out=$('#f-count');
  function apply(){
    var s=slip?slip.value:'',t=tier?tier.value:'',g=gr&&gr.checked,k=q?q.value.toLowerCase():'';
    var shown=0,total=0;
    $$('[data-pick]').forEach(function(el){
      var ok=true;
      if(s&&(' '+(el.getAttribute('data-slips')||'')+' ').indexOf(' '+s+' ')<0)ok=false;
      if(t&&el.getAttribute('data-tier')!==t)ok=false;
      if(g&&el.getAttribute('data-gr')!=='1')ok=false;
      if(k&&(el.getAttribute('data-name')||'').indexOf(k)<0)ok=false;
      el.hidden=!ok;
      if(el.tagName==='TR'){total++;if(ok)shown++;}
    });
    if(out)out.textContent=shown+' of '+total;
  }
  [slip,tier,gr,q].forEach(function(el){if(el){el.addEventListener('input',apply);el.addEventListener('change',apply);}});
  var reset=$('#f-reset');
  if(reset)reset.addEventListener('click',function(){
    if(slip)slip.value='';if(tier)tier.value='';if(gr)gr.checked=false;if(q)q.value='';apply();
  });
  var tb=$('#summary-table tbody');
  $$('#summary-table th[data-sort]').forEach(function(th,idx){
    var btn=$('button',th);
    if(!btn)return;
    btn.addEventListener('click',function(){
      var dir=th.getAttribute('aria-sort')==='ascending'?-1:1;
      $$('#summary-table th').forEach(function(o){o.removeAttribute('aria-sort');});
      th.setAttribute('aria-sort',dir===1?'ascending':'descending');
      var kind=th.getAttribute('data-sort');
      var rows=$$('tr',tb);
      rows.sort(function(a,b){
        var x=a.children[idx].getAttribute('data-v'),y=b.children[idx].getAttribute('data-v');
        if(kind==='num'){x=parseFloat(x);y=parseFloat(y);if(isNaN(x))x=-1e9;if(isNaN(y))y=-1e9;return dir*(x-y);}
        return dir*String(x).localeCompare(String(y));
      });
      rows.forEach(function(r){tb.appendChild(r);});
    });
  });
  function setAll(open){$$('details.pick-card').forEach(function(d){if(!d.hidden)d.open=open;});}
  var ex=$('#c-expand'),co=$('#c-collapse');
  if(ex)ex.addEventListener('click',function(){setAll(true);});
  if(co)co.addEventListener('click',function(){setAll(false);});
  function openHash(){
    var id=location.hash.slice(1);
    if(!id)return;
    var el=document.getElementById(id);
    if(el&&el.tagName==='DETAILS'){el.hidden=false;el.open=true;}
  }
  window.addEventListener('hashchange',openHash);
  $$('a[data-open]').forEach(function(a){a.addEventListener('click',function(){
    var el=document.getElementById(a.getAttribute('href').slice(1));
    if(el){el.hidden=false;el.open=true;}
  });});
  openHash();apply();
})();
"""


def _chip(text, kind="", data=False) -> str:
    """A small badge. `data=True` marks a technical name (STRONG, PASS), not prose."""
    return f'<span class="chip {kind}{" badge" if data else ""}">{esc(text)}</span>'


# [2026-11-26 board audit] The tier chip used to print the raw field, and the
# field was the constant "STRONG" on every leg. PRICE_ONLY is the honest value
# for a leg boarded on price and probability with no evidence source behind it,
# so it is the one value that needs spelling out: "STRONG" and "SUPPORTED" are
# names a reader already meets in the method, "PRICE_ONLY" is not.
# [2026-11-30 owner] STORY = picked by the story-to-market selector from the combined team data
# (tools/hfpts_story_market); it carries no evidence groups by design, so it must not read as
# "PRICE ONLY, no evidence".
_TIER_TEXT = {"PRICE_ONLY": "PRICE ONLY, no evidence", "STORY": "STORY, team data"}


def _tier_chip(tier) -> str:
    text = _TIER_TEXT.get(str(tier or ""), tier)
    return _chip(text, "good" if tier in ("STRONG", "STORY") else "warn", data=str(tier or "") not in _TIER_TEXT)


def _story(p: dict):
    """The story report of a STORY-tier pick (hfpts_selection_engine.story_info), else None."""
    st = p.get("story")
    return st if p.get("tier") == "STORY" and isinstance(st, dict) else None


def _story_text(st: dict) -> str:
    band = st.get("band") or "Lean"
    s = f'{st.get("label") or st.get("name")} ({band} story'
    s += ", the model's lean)" if st.get("lean") else ")"
    if st.get("pivot_from"):
        s += f', moved to the handicap from {st["pivot_from"]}'
    return s


def _name(rec: dict) -> str:
    return f"{rec.get('home')} v {rec.get('away')}"


def _fx(rec: dict) -> str:
    return f'<span class="fr-fixture-name">{esc(_name(rec))}</span>'


def _vote_cell(vote) -> str:
    glyph = {"green": "✓ green", "opposing": "✗ against"}.get(vote, "– neutral")
    return f'<span class="vote {esc(vote if vote in ("green", "opposing") else "neutral")}">{glyph}</span>'


def _league_badges(rec: dict) -> str:
    lab = rec.get("labels") or {}
    out = [_chip("Senior", "", data=True) if lab.get("senior") else _chip("Thin", "warn", data=True)]
    if lab.get("goal_rich"):
        tier = lab.get("goal_rich_tier")
        out.append(_chip("Goal-rich" + (f" (tier {tier})" if tier else ""), "good", data=True))
    return "".join(out)


def _kpi(value, label_html: str) -> str:
    return f'<div class="kpi"><b class="num">{esc(value)}</b><span>{label_html}</span></div>'


def _facts(rows) -> str:
    return (
        '<table class="facts"><tbody>'
        + "".join(f'<tr><th scope="row">{esc(lbl)}</th><td>{val}</td></tr>' for lbl, val in rows)
        + "</tbody></table>"
    )


def _badge(text) -> str:
    return f'<span class="badge">{esc(text)}</span>'


#: NO BET reasons given before any analysis (kickoff gate, hard data minimums,
#: an entity mismatch). [2026-10-22 owner audit] DATA_ENTITY_MISMATCH belongs
#: here: the engine counts it as its own pre-analysis bucket, never as NO_BET.
_NOT_ANALYSED = ("BETTING_CLOSED", "INSUFFICIENT_DATA", "DATA_ENTITY_MISMATCH")


def _delivered_slips(m: dict) -> list:
    """The kinds the page actually draws — those carrying at least one leg.

    [2026-10-24 close-out] The title counted the CATALOGUE (`slip_order`), so the
    10-24 card claimed "12 slips" while the page rendered 9: MORNING_KO and
    SPECIALS had no qualifying legs and XG_BACKED is information-only. A count
    that disagrees with its own page is not a summary, it is a defect — and it is
    the same class of error as reporting `booked_slips` from the plan instead of
    from the booking. The empty kinds are named, with a reason, in
    `booking_<date>.json` (`omissions`); this count agrees with what is drawn."""
    slips = m.get("slips") if isinstance(m.get("slips"), dict) else {}
    return [k for k in (m.get("slip_order") or []) if slips.get(k)]


def _page_title(m: dict) -> str:
    """The page title. A seven-slip board is named by its date, picks and slips; older boards keep their title."""
    if m.get("seven"):
        draws = len(_delivered_slips(m))
        return f"ORACLE picks {m['date']} · {len(m['picks'])} picks · {draws} slips"
    return f"ORACLE Daily Picks ({m['board_count']}/{m['ceiling']})"


def _fx_key(home, away) -> str:
    """`home|away` lowercased: the fixture key the report actually has."""
    return f"{str(home or '').strip().lower()}|{str(away or '').strip().lower()}"


def xg_backed_fixtures(slate: dict) -> set:
    """Keys of fixtures whose scraped detail carries xG for BOTH sides.

    [2026-10-21 owner] The xG slip's membership test. `rawFixtures` carry the
    sidecar events verbatim and their `eventId` is usually null, so the join
    reads the two team names. A half-filled xG block does not count: the card
    must never imply xG where only one side had it.
    """
    keys = set()
    for fx in slate.get("rawFixtures") or []:
        if not isinstance(fx, dict):
            continue
        xg = ((fx.get("detail") or {}).get("stats") or {}).get("xg") or {}
        home = xg.get("home") if isinstance(xg.get("home"), dict) else {}
        away = xg.get("away") if isinstance(xg.get("away"), dict) else {}
        h_ok = home.get("xgf") is not None or home.get("xga") is not None
        a_ok = away.get("xgf") is not None or away.get("xga") is not None
        if h_ok and a_ok:
            keys.add(_fx_key(fx.get("home"), fx.get("away")))
    return keys


def _empty_slip_text(m: dict, key: str) -> str:
    """Why a slip has no leg — named from the data, never a flat "no legs".

    [2026-10-22 owner audit] The Specials row said "no qualifying legs today",
    which reads as "no such market existed". It was false: the engine priced 97
    specials legs on the 2026-10-22 slate and refused all 97 on evidence (a
    count market carries 2 groups, so a specials leg needs both green; none
    had). An empty slip must say what was priced and what refused it.
    """
    if key != "SPECIALS":
        return "no qualifying legs today"
    pref = ("cor_t_u", "cor_h_u", "cor_a_u", "cor_hcp", "cor_1x2", "cor_1h",
            "cards_", "offsides_", "fouls_", "shots_", "sot_", "points_")
    priced = two_green = 0
    for rec in m.get("records") or []:
        for c in rec.get("candidates") or []:
            if not isinstance(c, dict):
                continue
            if str(c.get("market_id") or "").startswith(pref):
                priced += 1
                if len(c.get("green_groups") or []) >= 2:
                    two_green += 1
    if not priced:
        return "the engine priced no specials leg today"
    return (f"the engine priced {priced} specials legs and {two_green} held 2 green groups, "
            f"so no leg passed the slip rule")


def _pall(p, total, stats: bool = False) -> str:
    """`P(all win) x% · combined odds y`, bold so it stands out on the booking line (HFPTS pages only).
    A stats-v1 page says "Stats estimate (all legs)" instead: the number is the model's read, not a promise."""
    lab = "Stats estimate (all legs)" if stats else "P(all win)"
    return f'<span class="pall"><b>{lab} {_chance(p)} · combined odds {_total(total)}</b></span>'


def render_book_now(m: dict) -> str:
    """The booking codes at the top of the page: one line for each slip with legs (name, code, legs, booked
    total odds, first and last kick-off in WAT), and 1 muted line for the slips with no leg."""
    lines, empty = [], []
    for s in m["slip_rows"]:
        k = s["key"]
        if not s["legs"]:
            # §23.13 (WS9-G): a themed slip that waits on a promotion shows its evidence bar
            prom = slip_promotion(m, k) if not s["code"] else None
            what = awaiting_promotion_text(prom) if prom is not None else _empty_slip_text(m, k)
            empty.append(f"{esc(s['label'])}: {esc(what)}")
            continue
        ids = set((m["codes"].get(k) or {}).get("event_ids") or [])
        legs = [l for l in (m["slips"].get(k) or []) if not (s["code"] and ids) or str(l.get("eventId")) in ids]
        kos = sorted(
            d
            for d in (
                parse_iso(l.get("kickoff_utc") or (m["by_event"].get(l.get("eventId")) or {}).get("kickoff_utc"))
                for l in legs
            )
            if d is not None
        )
        ko = ""
        if kos:
            a, b = kos[0] + timedelta(hours=1), kos[-1] + timedelta(hours=1)
            ko = f"<span>kick-off {a:%H:%M} to {b:%H:%M} WAT{' (next day)' if b.date() != a.date() else ''}</span>"
        code = f'<span class="code">{esc(s["code"])}</span>' if s["code"] else '<span class="mut">no code yet</span>'
        n = s["booked_legs"] if s["booked_legs"] is not None else s["legs"]
        total = s["booked_total"] if s["booked_total"] is not None else s["total_odds"]
        # §23.14 (WS10): p_joint and the joint odds on every slip, not just the
        # two slips whose detail block happened to show a chance.
        chance = ""
        if _is_num(s.get("p_model")) and s["p_model"] > 0:
            chance = f'<span>{"Stats estimate (all legs)" if _is_stats_layout(m) else "chance all legs win"}: 1 in {round(1 / s["p_model"]):,}</span>'
        legs_txt = esc(plural(n, "leg")) if isinstance(n, int) else esc(n) + " legs"
        core = s.get("core")
        if m.get("hfpts"):
            # [HFPTS 2026-10-29] Core code first, then Full; P(all win) and combined odds on each.
            if core:
                ctotal = core["booked_total"] if core["booked_total"] is not None else core["total_odds"]
                lines.append(
                    f'<div class="book-line cell" data-bookslip="{esc(k)}{CORE_SUFFIX}"><b class="cell">{esc(s["label"])}</b> '
                    f'<span class="code">{esc(core["code"])}</span> <span>Core — {esc(plural(core["legs"], "leg"))}</span>'
                    f"{_pall(core['p_model'], ctotal, _is_stats_layout(m))}</div>"
                )
            legs_txt = f"Full — {legs_txt}" if core else legs_txt
            chance = _pall(s.get("p_model"), total, _is_stats_layout(m))
            total_txt = ""
        else:
            total_txt = f"<span>total odds {_total(total)}</span>"
        lines.append(
            f'<div class="book-line cell" data-bookslip="{esc(k)}"><b class="cell">{esc(s["label"])}</b> {code} '
            f"<span>{legs_txt}</span>{total_txt}{chance}{ko}</div>"
        )
    if empty:
        lines.append(f'<div class="book-line cell mut">{" · ".join(empty)}</div>')
    if not lines:
        return ""
    return f'<div class="book" id="book-now">{"".join(lines)}</div>'


def render_header(m: dict) -> str:
    meth = m["method"]
    picks, cen = m["picks"], m["census"]
    n_strong = sum(1 for r in picks if r["pick"].get("tier") == "STRONG")
    n_sup = sum(1 for r in picks if r["pick"].get("tier") == "SUPPORTED")
    # [2026-11-26 board audit] The third tier is shown, not hidden: on a
    # stats-story slate every leg is PRICE_ONLY, and leaving it out of the KPI
    # row made "146 selections in all" sit beside "0 STRONG, 0 SUPPORTED" with
    # no line accounting for the gap.
    n_price = sum(1 for r in picks if r["pick"].get("tier") == "PRICE_ONLY")
    n_story = sum(1 for r in picks if r["pick"].get("tier") == "STORY")
    # [audit 2026-10-12] A match that kicked off (or had too little data) was never
    # analysed: counting it as a NO BET made 731 "NO BET" tiles on 10-11 against a
    # census NO_BET of 176. The two populations are shown apart.
    not_analysed = sum(1 for r in m["nobets"] if (r.get("no_bet") or {}).get("reason") in _NOT_ANALYSED)
    kpis = [
        _kpi(len(m["by_event"]), "matches on the list"),
        _kpi(cen.get("analysed", sum(1 for r in m["records"] if r.get("calibration"))), "matches analysed"),
        _kpi(len(picks), "selections in all"),
        _kpi(n_strong, f"{_badge('STRONG')} selections"),
        _kpi(n_sup, f"{_badge('SUPPORTED')} selections"),
        *([_kpi(n_story, f"{_badge('STORY')} selections (picked by the story selector from the team data)")]
          if n_story else []),
        *([] if n_story and not n_price else [_kpi(n_price, f"{_badge('PRICE ONLY')} selections (no evidence source)")]),
        _kpi(len(m["nobets"]) - not_analysed, f"matches with {_badge('NO BET')} after analysis"),
        _kpi(not_analysed, "matches not analysed (started, near the start, or not enough data)"),
    ]
    if not m.get("seven"):  # [§23] the seven-slip method has no Asian Handicap pivot
        kpis.append(_kpi(sum(1 for r in picks if r["pick"].get("pivot")), "moved to Asian Handicap"))
    kp = "".join(kpis)
    title = _page_title(m)
    banner = "" if picks else '<div class="banner warn"><p>No match met all rules today.</p></div>'
    return (
        f"<h1>{esc(title)}</h1>"
        f'<p class="sub cell">{esc(m["date"])} · clock {esc(meth.get("NOW"))} · '
        f'method {esc(meth.get("METHOD_VERSION"))} · profile {esc(meth.get("profile"))} · '
        f'renderer {esc(RENDERER_VERSION)}</p>'
        + v7_counts_line(meth)
        + stats_counts_line(meth)
        + render_book_now(m)
        + "<p>ORACLE gives each match the market with the most support from the data. "
        f"Value is a test. It does not set the rank. The number {m['ceiling']} is a maximum, not a target.</p>"
        f'<div class="kpis">{kp}</div>{banner}'
        '<nav class="toc" aria-label="Sections">'
        + (
            '<a href="#codes">Codes</a><a href="#staking">Stakes</a><a href="#summary">Selections</a><a href="#cards">Cards</a>'
            '<a href="#calibration">Calibration</a><a href="#nobet">No selection</a>'
            if m.get("seven")
            else '<a href="#staking">Stakes</a><a href="#codes">Codes</a><a href="#summary">Selections</a><a href="#odds">Odds</a><a href="#cards">Cards</a>'
            '<a href="#calibration">Calibration</a><a href="#pivots">Pivots</a><a href="#nobet">No selection</a>'
        )
        + '<a href="#audit">Self-audit</a><a href="#verifier">Verifier</a><a href="#glossary">Glossary</a></nav>'
    )


def _total(v) -> str:
    if not _is_num(v):
        return "—"
    return f"{v:,.2f}" if v < 1000 else f"{v:,.0f}"


def _basis_note(s: dict) -> str:
    """Which legs the chance of a slip uses, when that differs from the plan."""
    if not s["legs"] or not s["code"]:
        return ""
    if s["basis"] == "booked" and s["chance_legs"] != s["legs"]:
        return f"These numbers use the {s['chance_legs']} legs in the code, not the {s['legs']} legs of the plan."
    if s["basis"] == "planned":
        return "The code has fewer legs than the plan, so these numbers use the legs of the plan."
    return ""


_ANALYST_REASON_RULES = (
    (r"session limit|rate limit|rate-limit|quota|too many requests|\b429\b", "the review reached its limit"),
    (r"timeout|timed out|etimedout|\b408\b|\b504\b", "the review timed out"),
    (r"api error|\berror\b|\bfailed?\b|unavailable|\b\d{3}\b", "the review returned an error"),
)


def _analyst_reason_words(raw: str) -> str:
    """[2026-10-21] Read the analyst's raw failure text as card copy.

    The adapter reports the provider's own sentence — "You've hit your session
    limit · resets 12:40pm (Africa/Lagos)". On the card that is a contraction
    (STE G3), a word outside the approved dictionary (W1) and a timestamp that
    changes every run; on 2026-10-21 it also stretched the slip note to 7
    sentences (S4) and failed the language gate 3 times. The card states the
    reason in words the card owns; the raw text stays in the run log and the
    slate JSON for the operator.
    """
    text = " ".join(str(raw or "").split())
    if not text:
        return ""
    low = text.lower()
    for pattern, phrase in _ANALYST_REASON_RULES:
        if re.search(pattern, low):
            return phrase
    return "the review stopped"


def _opus_status(m: dict) -> str:
    """[§23] One line on the review of the legs: its status and the number of legs it read.
    [HFPTS 2026-10-29] Named "Sonnet verifier" on HFPTS output; "reviewed" never exceeds the legs."""
    a = m.get("analyst") or {}
    ver = verifier_mode(m)
    who = VERIFIER_NAME if ver else "Opus"
    head_name = VERIFIER_NAME if ver else "Opus 5.5 review"
    check = "verifier" if ver else "Opus"
    status = str(a.get("status") or "off")
    if status == "off":
        return f"<p>The {VERIFIER_NAME if ver else 'Opus review'} is off for this board.</p>"
    warn_text = (
        f'<p class="banner warn"><strong>Warning: {"the " + who if ver else who} did not read every leg. '
        f"The legs it did not read shipped without the {check} check.</strong></p>"
    )
    if status == "unavailable":
        why = _analyst_reason_words(str(a.get("reason") or ""))
        head = f"{head_name}: not available ({esc(why)})." if why else f"{head_name}: not available."
        return f"<p>{head}</p>" + warn_text
    n = a.get("reviewed")
    n = n if isinstance(n, int) and not isinstance(n, bool) else None
    total = a.get("shortlisted")
    if not (isinstance(total, int) and not isinstance(total, bool)):
        # older files: the unique legs across the slips
        total = len({
            (leg.get("eventId"), leg.get("type_key"))
            for legs in (m.get("slips") or {}).values()
            for leg in (legs or [])
            if isinstance(leg, dict)
        })
    if n is not None and total and n > total:
        n = total  # [2026-10-29] reviewed can never exceed the legs (2026-10-28: "198 of 138")
    incomplete = status == "partial" or (
        n is not None and (n < total or (n == 0 and total > 0))
    )
    why = _analyst_reason_words(str(a.get("reason") or "")) if incomplete else ""
    head = (
        f"<p>{head_name}: reviewed {n} of {total} legs{f' ({esc(why)})' if why else ''}.</p>"
        if n is not None
        else f"<p>{head_name}: status {esc(status)}.</p>"
    )
    return head + (warn_text if incomplete else "")


def _planned_note(m: dict, s: dict, booked) -> str:
    """`(planned X)` after the booked total odds when the plan's own total differs by more than 1%."""
    odds = [l["odds"] for l in (m["slips"].get(s["key"]) or []) if _is_num(l.get("odds"))]
    if not odds or not _is_num(booked) or booked <= 0:
        return ""
    planned = math.prod(odds)
    if abs(planned / booked - 1) <= 0.01:
        return ""
    return f' <span class="mut cell">(planned {_total(planned)})</span>'


def _as_at(iso) -> str:
    """[v6 phase 2] "05:49 UTC" from the scrape time, else "scrape time"."""
    t = parse_iso(iso)
    return t.strftime("%H:%M UTC") if t is not None else "scrape time"


def _stats_note(text: str) -> str:
    """[stats-v1 display] The engine's slip note in stats wording: the stats number is an estimate, not a win chance,
    so "ranked by stats chance" becomes "ranked by stats estimate", "wins about 1 day in N" becomes a stats estimate
    and the average-return promise (built from that estimate) is dropped."""
    t = str(text or "").replace("ranked by stats chance", "ranked by stats estimate")
    t = re.sub(r"wins about 1 day in (\d+)", lambda mo: f"Stats estimate (all legs) 1 in {mo.group(1)}", t)
    return " · ".join(x for x in t.split(" · ") if not x.strip().startswith("average return"))


def _ladder_maths_line(s: dict, stats: bool = False) -> str:
    """[v6 phase 2] The engine's slip maths of a ladder-v1 slip: total odds, average return and, when the
    SportyBet multi-bet bonus applies (`bonus_rate` > 0), the bonus and the average return with it."""
    mt = s.get("lmeta") or {}
    parts = []
    if _is_num(mt.get("total_odds")):
        parts.append(f"pays about {mt['total_odds']:,.1f}x")
    if _is_num(mt.get("avg_return")) and not stats:
        parts.append(f"average return {mt['avg_return'] - 1:+.0%} of the stake")
    if _is_num(mt.get("bonus_rate")) and mt["bonus_rate"] > 0:
        parts.append(f"SportyBet bonus +{mt['bonus_rate']:.0%}")
        if _is_num(mt.get("avg_return_with_bonus")) and not stats:
            parts.append(f"with the bonus {mt['avg_return_with_bonus'] - 1:+.0%}")
    if not parts:
        return ""
    return f'<div class="mut cell" data-ladder="{esc(s["key"])}">{esc(" · ".join(parts))}</div>'


def _ladder_code_text(s: dict) -> str:
    """[v6 phase 2] Why a ladder-v1 slip has no code: shown only (book_by_default false), the engine's
    reason, or no legs."""
    mt = s.get("lmeta") or {}
    if mt.get("book_by_default") is False:
        return "shown only, not booked"
    if not s["legs"]:
        return str(mt.get("reason") or "no qualifying legs today")
    return "no code yet"


def render_codes_eleven(m: dict) -> str:
    """[§18.4] One table: name, legs, total odds, market chance, model chance, code. The chances use
    the booked legs when a code exists. A slip with no qualifying legs has no code and says so."""
    rows = []
    for s in m["slip_rows"]:
        prom = slip_promotion(m, s["key"]) if not s["legs"] and not s["code"] else None
        if s["code"]:
            code = f'<span class="code">{esc(s["code"])}</span>'
        elif m.get("ladder"):
            code = f'<span class="mut cell">{esc(_ladder_code_text(s))}</span>'
        elif prom is not None:
            # §23.13 (WS9-G): a themed slip with no promoted member says how far
            # its evidence is, never "no qualifying legs today".
            code = f'<span class="mut cell">not yet: {esc(prom["n"])} of {esc(prom["min_n"])}</span>'
        elif s["legs"]:
            code = '<span class="mut cell">no code yet</span>'
        else:
            code = '<span class="mut cell">no qualifying legs today</span>'
        legs = esc(s["legs"])
        if s["booked_legs"] is not None and s["booked_legs"] != s["legs"]:
            legs += f' <span class="mut cell">(booked {esc(s["booked_legs"])})</span>'
        total = s["booked_total"] if s["booked_total"] is not None else s["total_odds"]
        sent = []
        if _is_num(s["one_in_market"]):
            sent.append(f"The market thinks this slip wins about 1 in {_one_in(s['one_in_market'])}.")
        if _is_num(s["one_in_model"]):
            sent.append(f"{'Stats estimate (all legs) is' if _is_stats_layout(m) else 'Our model thinks'} about 1 in {_one_in(s['one_in_model'])}.")
        note = " ".join([_stats_note(s["note"]) if _is_stats_layout(m) else s["note"], *sent]).strip()
        # [2026-10-21 S4] The plan-vs-code basis note is its own line. On the
        # ELITE slip the note (gate + cap + Opus claim) already carries 6
        # sentences, and appending the basis sentence made 7 — one sentence over
        # the language gate's paragraph limit, which failed the 2026-10-21 board.
        basis = _basis_note(s)
        basis_cell = f'<div class="mut" data-ste="prose">{_prose(basis)}</div>' if basis else ""
        ms = s.get("meta_stats") if m.get("hfpts") else None
        if ms:
            basis_cell += (
                '<div class="mut cell" data-slipmeta="' + esc(s["key"]) + '">'
                f'{esc(plural(ms["n_legs"], "leg"))} · {"Stats estimate (all legs)" if _is_stats_layout(m) else "P(all win)"} {_chance(ms["p_joint"])} · '
                f'mean odds {ms["mean_odds"]:.2f} a leg · combined odds {_total(ms["total_odds"])}</div>'
            )
        full_tag = ""
        rung_attr = ""
        if m.get("ladder"):
            basis_cell += _ladder_maths_line(s, _is_stats_layout(m))
            if s.get("rung_of"):
                rung_attr = f' data-rung-of="{esc(s["rung_of"])}" class="rung"'
                full_tag = ' <span class="cell">↳ cut from ' + esc(m["slip_labels"].get(s["rung_of"], s["rung_of"])) + "</span>"
        if m.get("hfpts"):
            # [HFPTS 2026-10-29] Core code row first (no `data-slip`: the page check counts one
            # `<tr data-slip=` per slip), then the Full row. P(all win) and combined odds on both.
            core = s.get("core")
            if core:
                ctotal = core["booked_total"] if core["booked_total"] is not None else core["total_odds"]
                rows.append(
                    f'<tr data-slipcore="{esc(s["key"])}"><td data-label="Slip"><b>{esc(s["label"])}</b> '
                    f'<span class="cell">Core — {esc(plural(core["legs"], "leg"))}</span></td>'
                    f'<td class="n" data-label="Legs">{esc(core["legs"])}</td>'
                    f'<td class="n" data-label="Total odds (booked)">{_total(ctotal)}</td>'
                    f'<td class="n" data-label="{"Book (all legs)" if _is_stats_layout(m) else "Market chance to win"}" data-v="{esc(core["p_market"])}">{_chance(core["p_market"])}</td>'
                    f'<td class="n" data-label="{"Stats estimate (all legs)" if _is_stats_layout(m) else "Value chance to win"}" data-v="{esc(core["p_model"])}">{_chance(core["p_model"])}</td>'
                    f'<td data-label="Code"><span class="code">{esc(core["code"])}</span></td></tr>'
                )
                full_tag = f' <span class="cell">Full — {esc(plural(s["legs"], "leg"))}</span>'
        rows.append(
            f'<tr data-slip="{esc(s["key"])}" data-slipvalue="{esc(s["key"])}"{rung_attr}>'
            f'<td data-label="Slip"><b>{esc(s["label"])}</b>{full_tag}'
            f'<div class="mut" data-ste="prose">{_prose(note)}</div>{basis_cell}</td>'
            f'<td class="n" data-label="Legs">{legs}</td>'
            f'<td class="n" data-label="Total odds (booked)">{_total(total)}{_planned_note(m, s, s["booked_total"])}</td>'
            f'<td class="n" data-label="{"Book (all legs)" if _is_stats_layout(m) else "Market chance to win"}" data-v="{esc(s["p_market"])}">{_chance(s["p_market"])}</td>'
            f'<td class="n" data-label="{"Stats estimate (all legs)" if _is_stats_layout(m) else "Value chance to win"}" data-v="{esc(s["p_model"])}">{_chance(s["p_model"])}</td>'
            f'<td data-label="Code">{code}</td></tr>'
        )
    if m.get("seven"):
        intro = (
            "<p>Each row is 1 slip. Load its code in SportyBet to place the slip. "
            "Each slip has its own maximum of legs, and 1 leg for each match. "
            "A slip is never filled with weak legs. "
            "The total odds is the product of the odds of all legs. "
            'The main plan is the <a href="#staking">stake plan for singles</a>.</p>'
            + _opus_status(m)
        )
        if m.get("ladder"):
            # [v6 phase 2] booking codes re-price when they are loaded; the evidence rule is named
            ev = m.get("evidence_rule")
            intro += (
                f'<p data-ladder="as-at">Odds as at {esc(m.get("odds_as_at") or "scrape time")} (scrape time) — '
                "booking codes load at current prices.</p>"
                + (
                    f'<p data-ladder="evidence">Evidence rule: <span class="mono">{esc(ev)}</span> '
                    "(checks that data is present, not that it agrees).</p>"
                    if ev
                    else ""
                )
            )
    else:
        intro = (
            "<p>Each row is 1 slip. Load its code in SportyBet to place the slip. "
            "A slip has 39 legs at most, and 1 leg for each match. "
            "The total odds is the product of the odds of all legs. "
            'The main plan is the <a href="#staking">stake plan for singles</a>.</p>'
        )
    return (
        '<section class="panel" id="codes"><h2>Booking codes</h2>'
        + intro
        + (
            "<p>The stats estimate for all legs is the product of the stats estimates of each leg. "
            "Book is the product of the fair book probabilities of each leg. "
            "When a code exists, both use the legs in the code. "
            "The report shows it as 1 in a number, and shows no return.</p>"
            if _is_stats_layout(m)
            else "<p>The chance to win is the product of the chances of all legs. "
            "The market chance uses the fair probability of each leg. The value chance uses our value probability of each leg. "
            "When a code exists, the chances use the legs in the code. "
            "A slip needs all of its legs to win, so a long slip has a very small chance. "
            "The report shows this chance as 1 in a number, and shows no return.</p>"
        )
        + '<div class="tblwrap"><table class="stack" id="codes-table"><thead><tr><th>Slip</th>'
        '<th class="n">Legs</th><th class="n">Total odds (booked)</th>'
        + ('<th class="n">Book (all legs)</th><th class="n">Stats estimate (all legs)</th>' if _is_stats_layout(m)
           else '<th class="n">Market chance to win</th><th class="n">Value chance to win</th>')
        + '<th>Code</th></tr></thead><tbody>'
        + "".join(rows)
        + "</tbody></table></div>"
        + render_slip_legs(m)
        + "</section>"
    )


_DC12_CHECKS = (
    ("C1", "draw odds are high"),
    ("C2", "many goals in the match"),
    ("C3", "few draws in past meetings"),
    ("C4", "few draws in recent matches"),
    ("C5", "1 team is a clear favourite"),
    ("C6", "many goals in recent matches"),
    ("C7", "both teams score and concede regularly"),
    ("C8", "no draws lately and none in past meetings"),
    ("C9", "competitive odds for the draw"),
)


def _dc12_chips(c: dict) -> str:
    """The draw-risk screen of a Double Chance Home or Away leg: C1 to C9, each pass, fail or na."""
    scr = c.get("dc12_screen") if isinstance(c, dict) else None
    if not isinstance(scr, dict):
        return "—"
    checks = scr.get("checks") or {}
    kind = {"pass": "good", "fail": "bad"}
    out = "".join(
        _chip(f"{ck} {checks.get(ck, 'na')}", kind.get(checks.get(ck), ""), data=True) for ck, _ in _DC12_CHECKS
    )
    draw = (c.get("groups") or {}).get("Draw")
    if draw:
        out += f' <span class="mut cell">group Draw: {_vote_cell(draw)}</span>'
    return out


def booked_price(info: dict, leg: dict):
    """[§23] `(booked price, drift)` of a booked leg from the booking file, or `(None, None)`.

    `info` maps an event id to the booked-leg rows of one slip (`oddsAnalysed`, `oddsLive`, `drift`).
    The booked price is the live price SportyBet bound. The drift is the fraction the price moved
    from the analysed price (the file's own `drift`, else live / analysed - 1)."""
    rows = (info or {}).get(str(leg.get("eventId"))) or []
    if not rows:
        return None, None
    row = next((r for r in rows if r.get("typeKey") and r.get("typeKey") == leg.get("type_key")), rows[0])
    bound = row.get("bound") if isinstance(row.get("bound"), dict) else {}
    live = next((x for x in (row.get("oddsLive"), bound.get("odds")) if _is_num(x)), None)
    drift = row.get("drift") if _is_num(row.get("drift")) else None
    ana = row.get("oddsAnalysed")
    if drift is None and _is_num(live) and _is_num(ana) and ana > 0:
        drift = live / ana - 1
    return live, drift


def _v6_field(name, *rows):
    """The first numeric `name` among the rows (slip entry first, then its method candidate), at the top
    level or inside the engine's `v6` sub-object."""
    for r in rows:
        for x in (r, (r or {}).get("v6") if isinstance(r, dict) else None):
            if isinstance(x, dict) and _is_num(x.get(name)):
                return x[name]
    return None


def _flags_text(flags) -> str:
    """[v6 decision 41] `3 for / 1 against: recent rate 0.80 (line 0.62) for, ...` from the leg's `flags`
    list ({name, value, line_breakeven, agrees, red}); a red flag is marked."""
    if not isinstance(flags, list) or not flags:
        return ""
    fs = [f for f in flags if isinstance(f, dict)]
    n_for = sum(1 for f in fs if f.get("agrees") is True)
    n_against = len(fs) - n_for
    items = []
    for f in fs:
        val = f"{f['value']:.2f}" if _is_num(f.get("value")) else "—"
        line = f" (line {f['line_breakeven']:.2f})" if _is_num(f.get("line_breakeven")) else ""
        side = "for" if f.get("agrees") is True else "against"
        items.append(f"{f.get('name') or 'flag'} {val}{line} {side}" + (" RED" if f.get("red") else ""))
    return f"flags {n_for} for / {n_against} against: " + ", ".join(items)


def ladder_leg_line(leg: dict, c: dict) -> str:
    """[v6 phase 2, decision 41] Per leg: price chance q, data chance d, blended chance p, richness r, value,
    fair odds and the flags with their numbers. Empty when the leg carries none of them."""
    parts = []
    # an engine leg's top-level `p` is the legacy win chance; its decision-41 numbers live in `v6`
    v6s = [x["v6"] for x in (leg, c) if isinstance(x, dict) and isinstance(x.get("v6"), dict)]
    if v6s:
        leg, c = v6s[0], (v6s[1] if len(v6s) > 1 else {})
    for name, label in (("q", "price chance"), ("d", "data chance"), ("p", "blended chance")):
        v = _v6_field(name, leg, c)
        if v is not None:
            parts.append(f"{label} {pct(v)}")
    r = _v6_field("r", leg, c)
    if r is not None:
        parts.append(f"richness {r:.2f}")
    v = _v6_field("value", leg, c)
    if v is not None:
        parts.append(f"value {spct(v)}")
    fo = _v6_field("fair_odds", leg, c)
    if fo is not None:
        parts.append(f"fair odds {fo:.2f}")
    na, nr = _v6_field("n_agree", leg, c), _v6_field("n_red", leg, c)
    if na is not None or nr is not None:
        parts.append(f"{int(na or 0)} flags agree, {int(nr or 0)} red")
    flags = next((x.get("flags") for x in (leg, leg.get("v6"), c, (c or {}).get("v6"))
                  if isinstance(x, dict) and isinstance(x.get("flags"), list)), None)
    ft = _flags_text(flags)
    if ft:
        parts.append(ft)
    return f'<div class="mut cell" data-v6leg="1">{esc(" · ".join(parts))}</div>' if parts else ""


def _v7_text(v) -> str:
    """A short plain string for a free-text v7 field; empty for anything that is not text or a number."""
    if isinstance(v, str):
        return v.strip()
    return f"{v:g}" if _is_num(v) else ""


def _v7_leg_lines(v7) -> list:
    """[v7 phase 4] The plain-English fragments of a leg's `v7` report, each already a string (not yet escaped).
    Every field is optional; a missing, None or odd-typed value is skipped, never an error."""
    if not isinstance(v7, dict):
        return []
    out = []
    fc, src = v7.get("fair_chance"), v7.get("fair_source")
    if _is_num(fc):
        how = {"sharp": " (from a sharp bookmaker's price)",
               "grid": " (fitted to SportyBet's own prices for this match)"}.get(src, "") if isinstance(src, str) else ""
        out.append(f"our chance {pct(fc)}{how}")
    edge, req = v7.get("edge"), v7.get("required_edge")
    if _is_num(edge):
        out.append(f"value {spct(edge)}" + (f" (needed {spct(req)})" if _is_num(req) else ""))
    elif _is_num(req):
        out.append(f"value needed {spct(req)}")
    rel = v7.get("reliability")
    if isinstance(rel, dict) and _is_num(rel.get("won")) and _is_num(rel.get("n")) and rel["won"] >= 0:
        won = rel["won"]
        # `won` is a measured win RATE (0-1); a whole number above 1 is read as a count of wins instead
        if 0 <= won <= 1:
            wtxt = f"{won:.0%}"
        elif float(won).is_integer():
            wtxt = str(int(won))
        else:
            wtxt = ""
        if wtxt:
            out.append(f"legs like this won {wtxt} of {int(rel['n'])}"
                       + (" (thin history, borrowed from a nearby market)" if rel.get("flagged") is True else ""))
    ev = v7.get("evidence_lines")
    for e in ev if isinstance(ev, list) else []:
        if not isinstance(e, dict):
            continue
        label, text = _v7_text(e.get("label")), _v7_text(e.get("text"))
        if not (label or text):
            continue
        extra = ", ".join(x for x in (
            f"weight {e['weight']:.2f}" if _is_num(e.get("weight")) else "",
            f"n {e['n']:g}" if _is_num(e.get("n")) else "") if x)
        out.append(": ".join(x for x in (label, text) if x) + (f" ({extra})" if extra else ""))
    mv = v7.get("input_moves")
    moves = [f"{_v7_text(x.get('input'))} {x['pts']:+.1f} pts" for x in (mv if isinstance(mv, list) else [])
             if isinstance(x, dict) and _v7_text(x.get("input")) and _is_num(x.get("pts"))]
    if moves:
        out.append("inputs that moved it: " + ", ".join(moves))
    ns = v7.get("n_searched")
    if _is_num(ns) and ns > 0:
        out.append(f"best of {int(ns)} markets searched for this fixture")
    pc = v7.get("price_check")
    if isinstance(pc, dict):
        bits = [f"{lab} {_v7_text(pc.get(k))}" for k, lab in (("live", "live odds"), ("analysed", "analysed odds"))
                if _v7_text(pc.get(k))]
        if bits:
            out.append("price check: " + ", ".join(bits))
    elif _v7_text(pc):
        out.append("price check: " + _v7_text(pc))
    return out


def v7_leg_block(leg) -> str:
    """[v7 phase 4] A collapsed per-leg report under the leg, from `leg["v7"]`. Empty (so the page is
    unchanged) when the leg has none or none of its fields is usable."""
    lines = _v7_leg_lines(leg.get("v7")) if isinstance(leg, dict) else []
    if not lines:
        return ""
    return (
        '<details class="v7leg" data-v7leg="1"><summary class="mut cell">Why this leg</summary>'
        + "".join(f'<div class="mut cell">{esc(x)}</div>' for x in lines)
        + "</details>"
    )


def v7_counts_line(method) -> str:
    """[v7 phase 4] One muted header line from `method["v7"]["counts"]`; empty when the file has none."""
    v7 = method.get("v7") if isinstance(method, dict) else None
    ct = v7.get("counts") if isinstance(v7, dict) else None
    if not isinstance(ct, dict):
        return ""
    parts = []
    if _is_num(ct.get("priced")):
        parts.append(f"Markets analysed: {int(ct['priced'])}")
    if _is_num(ct.get("skipped")):
        sk = f"skipped: {int(ct['skipped'])}"
        by = ct.get("skipped_by_reason")
        reasons = sorted(((str(r), int(n)) for r, n in by.items() if _is_num(n)), key=lambda x: (-x[1], x[0])) if isinstance(by, dict) else []
        if reasons:
            sk += " (" + ", ".join(f"{r} {n}" for r, n in reasons) + ")"
        parts.append(sk)
    if _is_num(ct.get("unknown_market_names")):
        parts.append(f"unknown names: {int(ct['unknown_market_names'])}")
    return f'<p class="mut cell" data-v7counts="1">{esc(" · ".join(parts))}</p>' if parts else ""


def _stats_of(leg) -> dict:
    """[stats-v1] A leg's story report: `leg["stats"]`, else `leg["v6"]["stats"]`; {} when it has none."""
    if not isinstance(leg, dict):
        return {}
    st = leg.get("stats")
    if not isinstance(st, dict):
        st = (leg.get("v6") or {}).get("stats") if isinstance(leg.get("v6"), dict) else None
    return st if isinstance(st, dict) else {}


def stats_leg_block(leg) -> str:
    """[stats-v1] Under a stats leg: the story tag, the +EV / +VALUE badges, the stats chance against the de-vigged
    book (delta_p, EV) and the one-line statistical story; the other story lines, why this story won and the data
    stamp sit in a collapsed block. Empty (so the page is unchanged) for a leg without a story report."""
    st = _stats_of(leg)
    story = _v7_text(st.get("story"))
    if not story:
        return ""
    tags = [_chip(story.replace("_", " ").title(), "", data=True)]
    if st.get("badge_ev") is True:
        tags.append(_chip("+EV", "good", data=True))
    if st.get("badge_value") is True:
        tags.append(_chip("+VALUE", "good", data=True))
    nums = []
    if _is_num(st.get("p_stats")):
        nums.append(f"Stats estimate {pct(st['p_stats'])}" + (f" vs Book {pct(st['p_fair'])}" if _is_num(st.get("p_fair")) else ""))
    if _is_num(st.get("delta_p")):
        nums.append(f"Δp {pts(st['delta_p'])} pts")
    if _is_num(st.get("ev")):
        nums.append(f"EV {spct(st['ev'])} (model-estimated)")
    lines = [x for x in (st.get("evidence_lines") if isinstance(st.get("evidence_lines"), list) else []) if _v7_text(x)]
    head = " ".join(tags) + (f' <span class="mut cell">{esc(" · ".join(nums))}</span>' if nums else "")
    out = f'<div class="cell" data-statsleg="1">{head}</div>'
    if lines:
        out += f'<div class="mut cell" data-statsline="1">{esc(_v7_text(lines[0]))}</div>'
    more = [_v7_text(x) for x in lines[1:]]
    sc = st.get("story_scores")
    if isinstance(sc, dict):
        top = sorted(((str(k), v) for k, v in sc.items() if _is_num(v)), key=lambda x: -x[1])[:3]
        if top:
            more.append("story scores: " + ", ".join(f"{k.replace('_', ' ').title()} {v:.2f}" for k, v in top)
                        + (f" (lead {st['story_lead']:.2f})" if _is_num(st.get("story_lead")) else ""))
    if _v7_text(st.get("chosen_by")):
        more.append("picked by: " + _v7_text(st["chosen_by"]))
    alt = st.get("alt")
    if isinstance(alt, dict) and _is_num(alt.get("odds")) and _v7_text(alt.get("selection_desc")):
        more.append(f"better price: {_v7_text(alt.get('market_name'))} {_v7_text(alt.get('selection_desc'))} "
                    f"@ {float(alt['odds']):.2f}")
    tier = {0: "full match rows", 1: "season averages (no match rows)", 2: "table goals (no match rows)"}.get(
        st.get("data_tier")) if isinstance(st.get("data_tier"), int) else None
    src = ", ".join(x for x in (_v7_text(st.get("stats_src")), tier) if x)
    if src:
        more.append("stats from: " + src)
    if _v7_text(st.get("data_version")):
        more.append("data: " + _v7_text(st["data_version"]))
    if more:
        out += ('<details class="v7leg" data-statsmore="1"><summary class="mut cell">The statistical story</summary>'
                + "".join(f'<div class="mut cell">{esc(x)}</div>' for x in more) + "</details>")
    return out


def stats_counts_line(method) -> str:
    """[stats-v1] One muted header line from `method["stats"]`: fixtures analysed, picked and NO BET (by reason),
    the story mix, the badges and the market coverage census. Empty when the file has none."""
    st = method.get("stats") if isinstance(method, dict) else None
    ct = st.get("counts") if isinstance(st, dict) else None
    if not isinstance(ct, dict):
        return ""
    parts = []
    if _is_num(ct.get("analysed")):
        parts.append(f"Fixtures analysed: {int(ct['analysed'])}")
    if _is_num(ct.get("chosen")):
        parts.append(f"picked: {int(ct['chosen'])}")
    if _is_num(ct.get("no_bet")):
        nb = f"no bet: {int(ct['no_bet'])}"
        by = ct.get("no_bet_by_reason")
        reasons = sorted(((str(r), int(n)) for r, n in by.items() if _is_num(n)), key=lambda x: (-x[1], x[0])) if isinstance(by, dict) else []
        if reasons:
            nb += " (" + ", ".join(f"{r} {n}" for r, n in reasons) + ")"
        parts.append(nb)
    mix = ct.get("story_mix")
    if isinstance(mix, dict) and mix:
        parts.append("stories: " + ", ".join(f"{str(k).replace('_', ' ').title()} {int(v)}"
                                             for k, v in sorted(mix.items(), key=lambda x: -x[1]) if _is_num(v)))
    for k, lab in (("badge_ev", "+EV"), ("badge_value", "+VALUE")):
        if _is_num(ct.get(k)):
            parts.append(f"{lab} {int(ct[k])}")
    cov = st.get("coverage")
    if isinstance(cov, dict) and _is_num(cov.get("market_ids")):
        parts.append(f"markets {int(cov['market_ids'])}: scored {int(cov.get('scored') or 0)}, "
                     f"logged only {int(cov.get('logged_only') or 0)}")
    return f'<p class="mut cell" data-statscounts="1">{esc(" · ".join(parts))}</p>' if parts else ""


def _ladder_chance(leg: dict, c: dict, val, fair):
    """[v6 phase 2, decisions 32/44] A ladder-v1 leg's "Our chance" is its WIN chance (`p_win`), the same kind
    of number as the market's win-only `fair`, so the edge compares like with like. The refund chance
    (`p_push` > 0) is shown on its own line, never added in. Returns `(cell html, edge or None)`."""
    pw = _v6_field("p_win", leg, c)
    win = pw if pw is not None else val
    pp = _v6_field("p_push", leg, c)
    out = pct(win)
    if pp is not None and pp > 0:
        out += f'<div class="mut cell">refund {pct(pp, 0)}</div>'
    edge = win - fair if _is_num(win) and _is_num(fair) else None
    return out, edge


def render_slip_legs(m: dict) -> str:
    """[§18.4] The legs of each slip, one block for each slip with legs. For a slip with a code the last
    column says if the leg is in the code. The Double Chance Home or Away slip also shows the draw-risk screen.
    The Opus column shows only when the review gave a verdict to at least 1 leg."""
    blocks = []
    opus_col = bool(m.get("seven")) and any(
        opus_verdict(m, l.get("eventId"), l.get("type_key"), l, m["leg_candidate"](l))
        for legs in m["slips"].values()
        for l in legs
    )
    col_name = VERIFIER_NAME if verifier_mode(m) else "Opus review"
    for s in m["slip_rows"]:
        k = s["key"]
        legs = m["slips"].get(k) or []
        if not legs:
            continue
        # [v6 phase 2] a ladder rung is a prefix of its base slip: its legs are the base table's first rows
        if m.get("ladder") and s.get("rung_of"):
            continue
        lad = bool(m.get("ladder"))
        ids = set((m["codes"].get(k) or {}).get("event_ids") or [])
        has_code = bool(s["code"])
        dc = k == "DC12"
        sv = bool(m.get("seven"))
        info = (m["codes"].get(k) or {}).get("leg_info") or {}
        core_ids = s["core"]["event_ids"] or None if s.get("core") else None
        rows = []
        for i, leg in enumerate(legs, 1):
            rec = m["by_event"].get(leg.get("eventId")) or {}
            c = m["leg_candidate"](leg)
            fair = c.get("fair") if _is_num(c.get("fair")) else leg.get("fair")
            # "Our chance" is the vote probability: it picked the leg and it is what the edge column is made from
            val = next((x for x in (leg.get("p_vote"), c.get("p_vote"), c.get("p"), leg.get("p")) if _is_num(x)), None)
            g = leg.get("g") if _is_num(leg.get("g")) else c.get("edge_vote")
            odds = leg.get("odds") if _is_num(leg.get("odds")) else c.get("odds")
            match = _fx(rec) if rec else esc(leg.get("eventId"))
            sub = f"<span class=\"lg cell\">{esc(rec.get('league'))} · </span>{esc(fmt_ko(rec.get('kickoff_utc') or leg.get('kickoff_utc')))}" if rec or leg.get("kickoff_utc") else ""
            st_lay = _is_stats_layout(m)
            sfpt = sfpt_chip(leg, c, stats=st_lay) if m.get("hfpts") else ""
            if lad:
                sfpt += ladder_leg_line(leg, c) + v7_leg_block(leg) + stats_leg_block(leg)
            incode = ""
            if has_code:
                incode = "yes" if (not ids or str(leg.get("eventId")) in ids) else "no"
                if core_ids is not None and incode == "yes":
                    incode = "core + full" if str(leg.get("eventId")) in core_ids else "full"
            booked_cells = ""
            if sv:
                booked, drift = booked_price(info, leg)
                booked_cells = (
                    f'<td class="n" data-label="Booked @">{num(booked)}</td>'
                    f'<td class="n" data-label="Drift %">{spct(drift)}</td>'
                )
            our = pct(val)
            if lad:
                our, g = _ladder_chance(leg, c, val, fair)
            rows.append(
                f'<tr><td class="n" data-label="#">{i}</td>'
                f'<td data-label="Match">{match}<div class="mut cell">{sub}</div></td>'
                f'<td data-label="Selection">{esc(market_label(leg.get("type_key"), sv))}'
                + (f"<div>{sfpt}</div>" if sfpt else "")
                + "</td>"
                f'<td class="n" data-label="Odds">{num(odds)}</td>'
                + booked_cells
                + f'<td class="n" data-label="{"Book" if st_lay else "Market chance"}">{pct(fair)}</td>'
                f'<td class="n" data-label="{"Stats estimate" if st_lay else "Our chance"}">{our}</td>'
                f'<td class="n" data-label="{"Stats estimate − Book" if st_lay else "Edge (our − market)"}">{pts(g)} pts</td>'
                + (f'<td data-label="{col_name}">{opus_chip(m, leg.get("eventId"), leg.get("type_key"), leg, c) or "—"}</td>' if opus_col else "")
                + (f'<td data-label="Draw-risk screen">{_dc12_chips(c)}</td>' if dc else "")
                + (f'<td data-label="In the code">{incode}</td>' if has_code else "")
                + "</tr>"
            )
        head = (
            '<tr><th class="n">#</th><th>Match</th><th>Selection</th><th class="n">Odds</th>'
            + ('<th class="n">Booked @</th><th class="n">Drift %</th>' if sv else "")
            + ('<th class="n">Book</th><th class="n">Stats estimate</th><th class="n">Stats estimate − Book</th>' if _is_stats_layout(m)
               else '<th class="n">Market chance</th><th class="n">Our chance</th><th class="n">Edge (our − market)</th>')
            + (f"<th>{col_name}</th>" if opus_col else "")
            + ("<th>Draw-risk screen</th>" if dc else "")
            + ("<th>In the code</th>" if has_code else "")
            + "</tr>"
        )
        extra = f'<p class="mut cell" data-statsnote="1">{esc(STATS_FOOTNOTE)}</p>' if _is_stats_layout(m) else ""
        lu = (m.get("analyst") or {}).get("lowconf_unreviewed") if isinstance(m.get("analyst"), dict) else None
        if k == "LOWCONF" and _is_num(lu) and lu > 0:
            extra += f"<p>{esc(plural(int(lu), 'leg'))} on this code {'was' if int(lu) == 1 else 'were'} not read by Sonnet.</p>"
        if dc:
            extra += (
                "<p>Each leg has a draw-risk screen of 9 checks. Pass means the check is good. "
                "Fail means a risk of a draw. Na means the data is not there.</p>"
                '<div class="tblwrap"><table><thead><tr><th>Check</th><th>What it tests</th></tr></thead><tbody>'
                + "".join(f"<tr><td>{esc(ck)}</td><td>{esc(txt)}</td></tr>" for ck, txt in _DC12_CHECKS)
                + "</tbody></table></div>"
            )
        blocks.append(
            f'<details class="slip-legs" id="slip-{esc(k)}"><summary><b class="cell">{esc(s["label"])}</b> '
            + (
                f'<span class="cell">Core — {esc(plural(s["core"]["legs"], "leg"))} · Full — {esc(plural(len(legs), "leg"))}</span>'
                if m.get("hfpts") and s.get("core")
                else f'<span class="cell">{len(legs)} legs</span>'
            )
            + "</summary>"
            + extra
            + '<div class="tblwrap"><table class="stack"><thead>'
            + head
            + "</thead><tbody>"
            + "".join(rows)
            + "</tbody></table></div></details>"
        )
    if not blocks:
        return ""
    return "<h3>Legs of each slip</h3>" + "".join(blocks)


def render_codes(m: dict) -> str:
    if m.get("eleven"):
        return render_codes_eleven(m)
    rows = []
    for s in m["slip_rows"]:
        if s["code"]:
            code = f'<span class="code">{esc(s["code"])}</span>'
        elif s["long_shot"] and s["legs"]:
            code = '<span class="mut cell">not booked</span>'
        elif s["legs"]:
            code = '<span class="mut cell">no code yet</span>'
        else:
            code = '<span class="mut cell">no legs</span>'
        legs = esc(s["legs"])
        if s["booked_legs"] is not None and s["booked_legs"] != s["legs"]:
            legs += f' <span class="mut cell">(booked {esc(s["booked_legs"])})</span>'
        total = s["booked_total"] if s["booked_total"] is not None else s["total_odds"]
        rows.append(
            f'<tr data-slip="{esc(s["key"])}"><td data-label="Slip"><b>{esc(s["label"])}</b> '
            f'{_chip("optional long shot", "warn") if s["long_shot"] else ""}'
            f'<div class="mut" data-ste="prose">{_prose(_stats_note(s["note"]) if _is_stats_layout(m) else s["note"])}</div></td>'
            f'<td data-label="Code">{code}</td>'
            f'<td class="n" data-label="Legs">{legs}</td>'
            f'<td class="n" data-label="Total odds">{_total(total)}</td></tr>'
        )
    return (
        '<section class="panel" id="codes"><h2>Booking codes</h2>'
        "<p>Each row is 1 slip. Load its code in SportyBet to place the slip. "
        "The total odds is the product of the odds of all legs. "
        "The 39-acca and the full board are optional long shots: ORACLE books them only when you switch them on. "
        'The main plan is the <a href="#staking">stake plan for singles</a>.</p>'
        '<div class="tblwrap"><table class="stack" id="codes-table"><thead><tr><th>Slip</th><th>Code</th>'
        '<th class="n">Legs</th><th class="n">Total odds</th></tr></thead><tbody>'
        + "".join(rows)
        + "</tbody></table></div>"
        + render_slip_value(m)
        + "</section>"
    )


def _one_in(v) -> str:
    """'1 in N' with a readable N, even for a slip that almost never wins."""
    if not _is_num(v) or v <= 0:
        return "—"
    if v < 10:
        return f"{v:.1f}"
    if v >= 1e15:
        return "more than 1,000,000,000,000,000"
    return f"{v:,.0f}"


def _chance(v) -> str:
    if not _is_num(v):
        return "—"
    return "less than 0.01%" if v < 1e-4 else pct(v, 2)


def render_slip_value(m: dict) -> str:
    """[§17.3] The honest value of each slip: market chance, model chance and total odds.

    No "return if the model is right" figure: a chance times the odds only restates
    the odds, and on a long shot it is a huge number that means nothing."""
    rows = []
    for s in m["slip_rows"]:
        if not s["legs"]:
            continue
        sent = []
        if _is_num(s["one_in_market"]):
            sent.append(f"The market thinks this slip wins about 1 in {_one_in(s['one_in_market'])}.")
        if _is_num(s["one_in_model"]):
            sent.append(f"{'Stats estimate (all legs) is' if _is_stats_layout(m) else 'Our model thinks'} about 1 in {_one_in(s['one_in_model'])}.")
        total = s["booked_total"] if s["booked_total"] is not None else s["total_odds"]
        tag = ' ' + _chip("optional long shot", "warn") if s["long_shot"] else ""
        rows.append(
            f'<tr data-slipvalue="{esc(s["key"])}"><td data-label="Slip"><b>{esc(s["label"])}</b>{tag}'
            f'<div class="mut" data-ste="prose">{esc(" ".join(sent))}</div></td>'
            f'<td class="n" data-label="{"Book (all legs)" if _is_stats_layout(m) else "Market chance to win"}" data-v="{esc(s["p_market"])}">{_chance(s["p_market"])}</td>'
            f'<td class="n" data-label="{"Stats estimate (all legs)" if _is_stats_layout(m) else "Value chance to win"}" data-v="{esc(s["p_model"])}">{_chance(s["p_model"])}</td>'
            f'<td class="n" data-label="Total odds">{_total(total)}</td></tr>'
        )
    if not rows:
        return ""
    return (
        "<h3>Chance of each slip</h3>"
        + (
            "<p>The stats estimate for all legs is the product of the stats estimates of each leg. "
            "Book is the product of the fair book probabilities of each leg. "
            "The report does not show a return for it.</p>"
            if _is_stats_layout(m)
            else "<p>The chance to win is the product of the chances of all legs. "
            "The market chance uses the fair probability of each leg. The value chance uses our value probability of each leg. "
            "A long slip has a very small chance, so the report does not show a return for it.</p>"
        )
        + '<div class="tblwrap"><table class="stack" id="slip-value-table"><thead><tr><th>Slip</th>'
        + ('<th class="n">Book (all legs)</th><th class="n">Stats estimate (all legs)</th>' if _is_stats_layout(m)
           else '<th class="n">Market chance to win</th><th class="n">Value chance to win</th>')
        + '<th class="n">Total odds</th></tr></thead><tbody>'
        + "".join(rows)
        + "</tbody></table></div>"
    )


def _units(v, dp=2) -> str:
    return f"{v:,.{dp}f}" if _is_num(v) else "—"


def _naira(v, dp=0) -> str:
    """[2026-10-22 owner ruling] Stakes are flat naira, so the number is written as naira
    with no decimal places. The currency is named in the label or in the sentence, never
    as a symbol: the language gate approves words, and "5,000" with no unit beside it is
    ambiguous the day the stake currency changes."""
    return f"{v:,.{dp}f}" if _is_num(v) else "—"


#: Why `tools/staking/plan.py` left a selection without a stake: the words after the count,
#: in the singular ("1 has ...") and the plural ("3 have ...") form. Each reason is 1 active sentence.
#: Staking reads the calibrated probability (`c`), so the value test is at the calibrated price.
SKIP_PLAIN = {
    "EV_GATE_NEGATIVE": ("has a value below 0 at the calibrated price", "have a value below 0 at the calibrated price"),
    "NOT_STRONG": ("has the supported grade, not the strong grade", "have the supported grade, not the strong grade"),
    "NO_ODDS": ("has no odds", "have no odds"),
    "NO_EV_GATE": ("has no gate value", "have no gate value"),
    "NO_C": ("has no gate probability", "have no gate probability"),
    "BELOW_MIN_STAKE": ("has a stake below the smallest stake that we allow", "have a stake below the smallest stake that we allow"),
    "DAILY_CAP": ("reaches the daily limit of the balance", "reach the daily limit of the balance"),
}


def _skip_summary(plan: dict) -> str:
    """`<n> selections have no stake.` then 1 sentence for each reason, from the plan's `skipped` list,
    grouped by reason; "" when none. No semicolon, no passive voice: the language gate reads it."""
    skipped = [x for x in (plan.get("skipped") or []) if isinstance(x, dict)]
    if not skipped:
        return ""
    counts: dict = {}
    for x in skipped:
        counts[x.get("reason")] = counts.get(x.get("reason"), 0) + 1
    parts = []
    for r, n in sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0]))):
        one, many = SKIP_PLAIN.get(str(r), ("has no stake", "have no stake"))
        parts.append(f"{n} {one if n == 1 else many}.")
    return f"<p>{plural(len(skipped), 'selection')} {'has' if len(skipped) == 1 else 'have'} no stake. {esc(' '.join(parts))}</p>"


def render_stakes(m: dict) -> str:
    """Stake plan for the single picks, read from `stakes_<date>.json` (tools/staking/plan.py).

    Plain English: the slips are long shots. The real value is in the single STRONG picks,
    so the plan puts a small stake on each one. Nothing here is computed again: every number
    is read from the plan file. The wording uses only words the language gate approves
    ("balance" stands for the bankroll, "gain" for the profit)."""
    head = '<section class="panel" id="staking"><h2>Stake plan for singles</h2>'
    plan = m.get("stakes")
    if not isinstance(plan, dict) or not isinstance(plan.get("totals"), dict):
        return (
            head
            + "<p>The stake plan is not generated for this day, so the report shows no stakes. "
            "The tool makes the plan from the method file.</p>"
            '<p>Command: <span class="badge">python -m tools.staking.plan --method FILE</span></p>'
            "</section>"
        )
    t = plan["totals"]
    stakes = [s for s in (plan.get("stakes") or []) if isinstance(s, dict)]
    p_ = plan.get("params") if isinstance(plan.get("params"), dict) else {}
    flat = p_.get("flat_naira", 1000)
    daily_cap = t.get("max_daily_stakes", p_.get("max_daily_stakes"))
    #: [2026-10-22 owner ruling] ONE sentence, and it says the same thing the numbers say:
    #: every selection gets the same flat stake. The old text promised "a small stake" and
    #: then printed a percentage of a balance that no longer exists in the plan file.
    mode_txt = (
        f"Every selection receives the same stake, {_naira(flat)} naira. "
        "The size of the edge does not change the stake."
    )
    facts = ""
    kp = "".join(
        [
            _kpi(t.get("n_staked", len(stakes)), "singles staked"),
            _kpi(_naira(t.get("total_stake_naira")), "naira staked in all"),
            _kpi(_naira(t.get("expected_gain_naira"), 2), "naira expected gain"),
            _kpi(daily_cap if _is_num(daily_cap) else "—", "is the daily limit on staked singles"),
        ]
    )
    rows = []
    for s in stakes:
        halved = (
            ' <span class="chip warn">half stake: same league</span>'
            if _is_num(s.get("stake_naira")) and _is_num(flat) and s["stake_naira"] < flat
            else ""
        )
        gain = s.get("expected_gain_naira")
        rows.append(
            f'<tr data-stake="{esc(s.get("eventId"))}">'
            f'<td class="n" data-label="Rank">{esc(s.get("rank"))}</td>'
            f'<td data-label="Match"><span class="fr-fixture-name">{esc(s.get("home"))} v {esc(s.get("away"))}</span>'
            f'<div class="mut cell">{esc(s.get("league"))} · {esc(fmt_ko(s.get("kickoff_utc")))}</div></td>'
            f'<td data-label="Selection">{esc(s.get("type_key"))}{halved}</td>'
            f'<td class="n" data-label="Odds">{num(s.get("odds"))}</td>'
            f'<td class="n" data-label="Stake (naira)"><b>{_naira(s.get("stake_naira"))}</b></td>'
            f'<td class="n" data-label="Expected gain (naira)">'
            f'<span class="{"ok" if _is_num(gain) and gain >= 0 else "no"}">{_naira(gain, 2)}</span></td></tr>'
        )
    if rows:
        table = (
            '<div class="tblwrap"><table class="stack" id="stakes-table"><thead><tr><th class="n">Rank</th>'
            "<th>Match</th><th>Selection</th>"
            '<th class="n">Odds</th><th class="n">Stake (naira)</th>'
            '<th class="n">Expected gain (naira)</th></tr></thead><tbody>'
            + "".join(rows)
            + "</tbody></table></div>"
        )
    else:
        table = "<p>No selection qualifies for a stake today.</p>"
    cap = ""
    if t.get("n_skipped_daily_cap"):
        extra = (
            t["uncapped_stake_naira"] - t["total_stake_naira"]
            if _is_num(t.get("uncapped_stake_naira")) and _is_num(t.get("total_stake_naira"))
            else None
        )
        #: [2026-10-22 D4 = A] The limit is a COUNT of stakes, not a share of a balance. A share
        #: of a balance silently changes size whenever the balance does; a count does not.
        cap = (
            f"<p>{plural(t['n_skipped_daily_cap'], 'more selection', 'more selections')} "
            f"qualify, but they break the daily limit of {daily_cap if _is_num(daily_cap) else '—'} staked singles. "
            f"They have no stake. Together they add {_naira(extra)} naira.</p>"
        )
    n_staked = t.get("n_staked", len(stakes))
    if n_staked == 0 and not stakes:
        # nothing is staked: say why, and do not claim a value in the singles
        intro = (
            _prose("A slip needs all of its legs to win, so each slip is a long shot at the market prices.")
            + "</p>"
            + (_skip_summary(plan) or "<p>No selection qualifies for a stake today.</p>")
        )
        table = ""
    else:
        intro = (
            _prose(
                "A slip needs all of its legs to win, so each slip is a long shot at the market prices. "
                "The value is in the singles. "
                f"The plan puts {_naira(flat)} naira on each strong selection. "
                "A supported selection has no stake."
            )
            + "</p>"
        )
    full_max = p_.get("same_league_full_max", 3)
    extra_naira = p_.get("same_league_extra_naira", 500)
    return (
        head
        + "<p>"
        + intro
        #: [2026-10-22 owner ruling] The "a unit is 1% of a balance of 100 units" sentence is
        #: gone with the unit. It was true and unreadable at the same time: on a 100-unit
        #: balance 0.50 units and 0.50 per cent are the same number written twice, which is
        #: how "the stake was halved" survived a review nobody could check.
        + f"<p>{mode_txt} "
        "The expected gain is the stake times the gate value of the selection. "
        "It is only as good as the gate probability.</p>"
        f'<div class="kpis">{kp}</div>{facts}{table}{cap}'
        f"<p>Each league has {full_max} full stakes in 1 day. After that, each stake in the same league is "
        f"{_naira(extra_naira)} naira.</p>"
        "</section>"
    )


def flag_counts(p: dict) -> tuple:
    """(green, opposing, applicable, by_group). Evidence groups when the engine
    wrote them (METHOD section 16.3), else the family lists."""
    gr = p.get("groups")
    if isinstance(gr, dict) and gr:
        g = len(p["green_groups"]) if isinstance(p.get("green_groups"), list) else sum(1 for v in gr.values() if v == "green")
        o = len(p["opposing_groups"]) if isinstance(p.get("opposing_groups"), list) else sum(1 for v in gr.values() if v == "opposing")
        return g, o, len(gr), True
    return len(p.get("green") or []), len(p.get("opposing") or []), len(p.get("applicable") or []), False


def _slips_of(rec) -> list:
    return list((rec.get("pick") or {}).get("slips") or [])


def opus_verdict(m: dict, event_id, type_key, *rows) -> dict | None:
    """[§23] The Opus review verdict of a leg, `{action, reason}`, or None when it was not reviewed.
    The method file's `analyst.verdicts` (key `<eventId>|<type_key>`) is read first, then the
    `analyst` field of the leg or the candidate row."""
    for v in (((m.get("analyst") or {}).get("verdicts") or {}).get(f"{event_id}|{type_key}"),
              *((r or {}).get("analyst") for r in rows)):
        if isinstance(v, dict) and (
            v.get("action") in ("KEEP", "DOWNGRADE", "VETO", "SWITCH", "MODIFY", "REMOVE")
            or v.get("verdict") in ("KEEP", "MODIFY", "REMOVE")
        ):
            return v
    return None


#: [HFPTS 2026-10-29] The reviewer is the "Sonnet verifier" and its words are KEEP / MODIFY / REMOVE.
#: The older engine's `action` still arrives and maps: VETO -> REMOVE, SWITCH -> MODIFY, DOWNGRADE
#: stays DOWNGRADE (Elite only).
VERIFIER_NAME = "Sonnet verifier"
_VERDICT_WORD = {
    "KEEP": "KEEP", "MODIFY": "MODIFY", "REMOVE": "REMOVE",
    "SWITCH": "MODIFY", "VETO": "REMOVE", "DOWNGRADE": "DOWNGRADE (Elite only)",
}


def verdict_word(v: dict) -> str:
    """The display word of a verdict: its own `verdict` when present, else the mapped legacy `action`."""
    key = v.get("verdict") if v.get("verdict") in ("KEEP", "MODIFY", "REMOVE") else v.get("action")
    return _VERDICT_WORD.get(key, str(key))


def verifier_mode(m: dict) -> bool:
    """True when the page names the reviewer "Sonnet verifier": HFPTS output, an `analyst.model` that
    is a Sonnet, `analyst.verifier` set, or any verdict in the new vocabulary. Otherwise the page keeps
    the older "Opus" wording, so an older slate renders exactly as before."""
    a = m.get("analyst") if isinstance(m.get("analyst"), dict) else {}
    if m.get("hfpts") or a.get("verifier") or "sonnet" in str(a.get("model") or "").lower():
        return True
    vs = a.get("verdicts") if isinstance(a.get("verdicts"), dict) else {}
    return any(
        isinstance(v, dict) and (v.get("verdict") in ("MODIFY", "REMOVE") or v.get("action") in ("MODIFY", "REMOVE"))
        for v in vs.values()
    )


#: [2026-10-21 owner ruling] What the Opus review SAYS, in words an owner can
#: act on. The engine's reason codes never reach the card: a code is a label for
#: the engine, not an explanation for the reader ("KEEP — STAT_CONTRADICTION"
#: read as two verdicts at once, so the owner could not tell whether the pick
#: had been kept or quietly downgraded).
#:
#: [2026-10-22 owner audit] Every phrase below is about what the ANALYST read,
#: never about what the data says. "the stats point the other way" asserted a
#: fact the chip could not show; on a card of 30 legs it read as engine
#: commentary against the very numbers printed beside it. A verdict also has to
#: cite evidence before this clause is printed at all (see `opus_chip`): a
#: caution with no citable key is a hunch, and a hunch does not get a sentence.
OPUS_REASON_PLAIN = {
    "STAT_CONTRADICTION": "the analyst read the stats against it",
    "DRAW_HEAVY_PROFILE": "the analyst read a draw-heavy profile",
    "MOTIVATION": "the analyst read a motivation edge",
    "NEWS_CONTEXT": "the analyst read team news against it",
    "DATA_SANITY": "the analyst distrusted the input data",
    "THIN_SAMPLE": "the analyst found too few matches",
    "GAME_STATE": "the analyst expects a strong favourite to sit back",
}


def _reason_plain(raw) -> str:
    """An engine reason code as plain words; "" when it is a code we do not know.

    A code we cannot translate is dropped rather than shown: printing
    `STAT_CONTRADICTION_2027` at the owner is the bug this map exists to fix.
    Free text (the analyst's own words) passes through untouched.
    """
    text = str(raw or "").strip()
    if not text:
        return ""
    mapped = OPUS_REASON_PLAIN.get(text.upper())
    if mapped:
        return mapped
    looks_like_code = text.isupper() or "_" in text
    return "" if looks_like_code else text


def opus_chip(m: dict, event_id, type_key, *rows) -> str:
    """The Opus review of a leg, in plain words; "" for older files or an unreviewed leg.

    [2026-10-21] The chip says what HAPPENED to the pick and why: `Opus kept this pick`,
    `Opus halved the stake — the stats point the other way`, `Opus removed this pick — ...`.
    An unreviewed leg is a plain KEEP upstream, so a missing verdict stays silent.
    """
    if not m.get("seven"):
        return ""
    v = opus_verdict(m, event_id, type_key, *rows)
    if v is None:
        return ""
    word = verdict_word(v)
    action = {"KEEP": "KEEP", "MODIFY": "SWITCH", "REMOVE": "VETO"}.get(word, "DOWNGRADE")
    kind = {"KEEP": "good", "DOWNGRADE": "warn", "VETO": "bad", "SWITCH": "warn"}[action]
    verb = {"KEEP": "kept this pick", "DOWNGRADE": "halved the stake",
            "VETO": "removed this pick", "SWITCH": "moved this pick"}[action]
    # [2026-10-22 owner audit] No evidence, no claim: a DOWNGRADE that cites
    # nothing prints only what happened to the stake.
    cited = v.get("evidence") if isinstance(v.get("evidence"), list) else []
    reason = _reason_plain(v.get("reason")) if cited else ""
    if verifier_mode(m):
        if v.get("source") == "deterministic":
            # A rule verdict is not a Sonnet review: a rule REMOVE is a real removal, anything else is "not reviewed".
            if word == "REMOVE":
                text = "Rules: REMOVE" + (f" — {reason.replace('the analyst', 'the rules')}" if reason else "")
            elif v.get("read_by_sonnet"):
                # [2026-11-09 review P2-7] a hard rule verdict (a live swap) on a leg Sonnet did read: a rule decided it, not "unread"
                text = f"Rules: {word} (read by {VERIFIER_NAME})"
            else:
                text, kind = "Not reviewed by Sonnet", "warn"
        else:
            text = f"{VERIFIER_NAME}: {word}" + (f" — {reason.replace('the analyst', 'the verifier')}" if reason else "")
    else:
        text = f"Opus {verb}" + (f" — {reason}" if reason else "")
    if action == "SWITCH" and v.get("to"):
        text += f" (now: {v['to']})"
    return _chip(text, kind, data=True)


def _flag_text(p: dict) -> str:
    g, o, a, by_group = flag_counts(p)
    st = _story(p)
    if st and not (g or o or a):   # [2026-11-30 owner] a story pick's evidence is its story, not flags
        return f"story: {st.get('band') or 'Lean'}"
    # [2026-11-26 board audit] "0/0 green" is a ratio nobody measured, printed
    # in a column headed Flags. On the 25 Nov slate that was every row, so the
    # column read as a failed check on 146 cards that had no evidence inputs.
    if not (g or o or a):
        return "not measured"
    unit = (" group green" if a == 1 else " groups green") if by_group else " green"
    return f"{g}/{a}{unit}" + (f", {o} against" if o else "")


def _flag_kind(p: dict) -> str:
    """Chip colour for the flag summary: warn when nothing was measured.

    [2026-11-26 board audit] The summary chip was coloured by "no opposing
    groups" alone, so an evidence-free leg got a GREEN chip reading "0/0 green".
    A leg nobody looked at is neither good nor bad; it is unmeasured.
    """
    g, o, a, _by_group = flag_counts(p)
    if not (g or o or a):
        return "good" if _story(p) else "warn"
    return "bad" if o else "good"


_EV_SOURCE_PLAIN = {"p_vote": "vote probability", "c": "calibrated probability"}


def _plain_reason(p: dict) -> str:
    """One sentence, in plain words, that states why this leg is on the board.

    [2026-11-26 board audit] Every card was a wall of technical chips and none of
    the 146 on the 25 Nov board carried a sentence a reader could act on. This
    sentence is built only from numbers the card already prints (our probability,
    the market-implied probability, the edge and the tier), so it can never say
    something the table beside it contradicts.
    """
    st = _story(p)
    if st:   # [2026-11-30 owner] the story selector is the selector: say what the data told, not the price gate
        ev = "; ".join(st.get("evidence") or [])
        return (f"The story selector picked it from the combined team data: {_story_text(st)}."
                + (f" The data: {ev}." if ev else "")
                + " Only the data-integrity guards apply (priced above 1.00 and at most 5.00, at least 5 games"
                  " behind each side's rates, right teams, not kicked off); no value gate is applied to a story pick.")
    ours, fair, edge = p.get("p"), p.get("fair"), p.get("edge")
    if _is_num(ours) and _is_num(fair) and _is_num(edge):
        # pts() is signed on purpose ("+6.0"); here the direction is a word, so
        # the number must not carry a second sign.
        gap = num(abs(edge) * 100, 1)
        if edge > 0:
            price = (f"Our model rates this {pct(ours)} and the price implies {pct(fair)}, "
                     f"so the price is {gap} points better than fair.")
        elif edge < 0:
            price = (f"Our model rates this {pct(ours)} and the price implies {pct(fair)}, "
                     f"so the price is {gap} points worse than fair.")
        else:
            price = (f"Our model rates this {pct(ours)} and the price implies {pct(fair)}, "
                     "so the price is level with fair.")
    else:
        price = "Our model has no probability for this leg, so there is no price comparison here."
    tier = str(p.get("tier") or "")
    # The sentence must agree with the card's own flag chip, so the evidence
    # arrays win over the stored label: a stale artifact that still says
    # "STRONG" beside empty groups must not produce "evidence groups support
    # this leg" on a card that says "not measured".
    g, o, a, _by_group = flag_counts(p)
    if not (g or o or a):
        basis = ("It is on the board because its price and its probability pass the gate. "
                 "No evidence source was measured for this leg.")
    elif tier == "STRONG":
        basis = "Evidence groups support this leg and none oppose it."
    else:
        basis = "Its evidence did not reach the strong rule."
    return f"{price} {basis}"


def _ev_value(p: dict):
    """The EV the page shows and the badge tests: the EV of the pick gate (`ev_pick`, on the source in
    force), else the EV gate while the gate applies to the pick, else EV at our probability."""
    if _is_num(p.get("ev_pick")):
        return p["ev_pick"]
    if _is_num(p.get("ev_gate")) and p.get("ev_gate_applies") is not False:
        return p["ev_gate"]
    return p.get("ev")


def _neg_badge(p: dict, ev_min: float = 0.0) -> str:
    """The badge shows only when the gate applies to the pick and its EV is below the minimum.
    A pick that the gate does not test (`ev_gate_applies` False) never gets it."""
    if p.get("ev_gate_applies") is False:
        return ""
    v = _ev_value(p)
    return _chip("negative value at these odds", "bad", data=True) if _is_num(v) and v < ev_min - _ZERO_TOL else ""


def _ev_cell(p: dict, ev_min: float = 0.0) -> str:
    eg, ev = p.get("ev_gate"), p.get("ev")
    src = _EV_SOURCE_PLAIN.get(str(p.get("ev_gate_source")))
    if _is_num(p.get("ev_pick")):
        line = (
            f'<span class="num">{spct(p["ev_pick"])}</span> <span class="mut cell">{esc(src or "gate")}</span>'
            f'<div class="mut cell">{spct(ev)} at our probability</div>'
        )
    elif _is_num(eg) and p.get("ev_gate_applies") is not False:
        line = f'<span class="num">{spct(eg)}</span> <span class="mut cell">gate</span><div class="mut cell">{spct(ev)} at our probability</div>'
    else:
        line = f'<span class="num">{spct(ev)}</span> <span class="mut cell">at our probability</span>'
    nb = _neg_badge(p, ev_min)
    return line + (f"<div>{nb}</div>" if nb else "")


def render_summary(m: dict) -> str:
    rows = []
    ev_min = _pget(m["P"], "gates.ev_min", 0.0)
    for r in m["picks"]:
        p = r["pick"]
        pos = (p.get("rank") or {}).get("position")
        g, _o, a, _by = flag_counts(p)
        slips = _slips_of(r)
        market = esc(market_label(p.get("type_key"), m.get("seven", False)))
        if m.get("seven"):
            # [§23] no banker badge (no odds band) and no pivot; the Opus verdict instead
            opus = opus_chip(m, r.get("eventId"), p.get("type_key"), p)
            if opus:
                market += " " + opus
            if m.get("hfpts") and sfpt_chip(p):
                market += " " + sfpt_chip(p)
        else:
            bank = banker_chip(p, r, m["P"])
            if bank:
                market += " " + bank
            if p.get("pivot"):
                market += " " + _chip("pivot", "warn", data=True)
        rows.append(
            f'<tr class="pick-row" data-pick="1" data-slips="{esc(" ".join(slips))}" data-tier="{esc(p.get("tier"))}" '
            f'data-gr="{1 if (r.get("labels") or {}).get("goal_rich") else 0}" '
            f'data-name="{esc(_name(r).lower() + " " + str(r.get("league")).lower())}">'
            f'<td data-label="Fixture" data-v="{esc(pos)}"><a href="#pick-{esc(pos)}" data-open="1">#{esc(pos)} {_fx(r)}</a>'
            f'<div class="mut cell">{esc(fmt_ko(r.get("kickoff_utc")))}</div></td>'
            f'<td data-label="League" data-v="{esc(str(r.get("league")).lower())}">{esc(r.get("league"))}<div>{_league_badges(r)}</div></td>'
            f'<td data-label="Market" data-v="{esc(p.get("type_key"))}">{market}</td>'
            f'<td class="n" data-label="Odds" data-v="{esc(p.get("odds"))}">{num(p.get("odds"))}</td>'
            f'<td data-label="Flags" data-v="{g + (g / a if a else 0):.4f}">{esc(_flag_text(p))}</td>'
            f'<td class="n" data-label="Edge" data-v="{esc(p.get("edge"))}">{pts(p.get("edge"))} pts</td>'
            f'<td class="n" data-label="EV" data-v="{esc(_ev_value(p))}">{_ev_cell(p, ev_min)}</td>'
            f'<td data-label="Tier" data-v="{esc(p.get("tier"))}">{_tier_chip(p.get("tier"))}</td></tr>'
        )
    slip_opts = "".join(
        f'<option value="{k}" class="cell">{esc(m["slip_labels"][k])}</option>' for k in m["slip_order"]
    )
    controls = (
        '<div class="controls">'
        f'<label>Slip <select id="f-slip"><option value="">All</option>{slip_opts}</select></label>'
        '<label>Tier <select id="f-tier"><option value="">All</option><option>STRONG</option><option>SUPPORTED</option><option>STORY</option><option>PRICE_ONLY</option></select></label>'
        '<input type="search" id="f-q" placeholder="Find a team or a league" aria-label="Find a team or a league">'
        '<button type="button" id="f-reset">Show all</button>'
        '<span class="mut cell">Showing <b id="f-count"></b></span></div>'
    )
    head = (
        '<tr><th data-sort="num"><button type="button">Fixture</button></th>'
        '<th data-sort="text"><button type="button">League</button></th>'
        '<th data-sort="text"><button type="button">Market</button></th>'
        '<th class="n" data-sort="num"><button type="button">Odds</button></th>'
        '<th data-sort="num"><button type="button">Flags</button></th>'
        '<th class="n" data-sort="num"><button type="button">Edge</button></th>'
        '<th class="n" data-sort="num"><button type="button">EV</button></th>'
        '<th data-sort="text"><button type="button">Tier</button></th></tr>'
    )
    return (
        '<section class="panel" id="summary"><h2>All selections, best first</h2>'
        "<p>Each row is a match with a selection. More green groups of sources rank first. "
        "Edge only decides between selections with the same support. "
        "Each row also shows the value test at the real odds. "
        "Select a column name to sort. Select a match to open its card.</p>"
        + controls
        + '<div class="tblwrap"><table class="stack" id="summary-table"><thead>'
        + head
        + "</thead><tbody>"
        + ("".join(rows) if rows else '<tr><td colspan="8">No selections today.</td></tr>')
        + "</tbody></table></div></section>"
    )


# ───────────────────────── odds profile (audit 2026-10-12) ─────────────────

#: Odds bands of the owner's question "why so many long odds?": (label, low, high).
ODDS_BANDS = (("below 1.60", 0.0, 1.6), ("1.60 to 1.99", 1.6, 2.0), ("2.00 to 2.99", 2.0, 3.0), ("3.00 or more", 3.0, 1e9))
#: Fewer settled rows than this in a band: the hit rate is shown as "too few".
ODDS_BAND_MIN_N = 20


def odds_band(o):
    """Label of the odds band of `o`, or None when `o` is not a number."""
    if not _is_num(o):
        return None
    for label, lo, hi in ODDS_BANDS:
        if lo <= o < hi:
            return label
    return None


def _mean(xs):
    xs = [x for x in xs if _is_num(x)]
    return sum(xs) / len(xs) if xs else None


def odds_profile(m: dict) -> list:
    """One row per odds band: selections, share of the board, mean market (fair)
    and model (p) probability of the selections in that band."""
    picks = [r["pick"] for r in m["picks"]]
    out = []
    for label, _lo, _hi in ODDS_BANDS:
        sel = [p for p in picks if odds_band(p.get("odds")) == label]
        out.append(
            {
                "band": label,
                "n": len(sel),
                "share": len(sel) / len(picks) if picks else None,
                "fair": _mean(p.get("fair") for p in sel),
                "p": _mean(p.get("p") for p in sel),
                "slips": {k: sum(1 for leg in m["slips"].get(k, []) if odds_band(leg.get("odds")) == label) for k in m["slip_order"]},
            }
        )
    return out


def _passes_all_tests(c: dict, P: dict) -> bool:
    """STRONG test (§7.3, §16.3, §16.6) from the numbers the engine wrote."""
    g, o, a, by_group = flag_counts(c)
    if by_group:
        flags = o == 0 and (
            g >= _pget(P, "evidence_groups.strong_min_groups", 3)
            or (g >= _pget(P, "evidence_groups.strong_alt_min_groups", 2) and g == a)
        )
    else:
        flags = o == 0 and g >= _pget(P, "gates.strong_min_flags", 3)
    edge, p, evg = c.get("edge"), _gate_p(c), c.get("ev_gate")
    if not (flags and _is_num(edge) and _is_num(p)):
        return False
    return (
        edge >= _pget(P, "gates.edge_min", 0.03)
        and abs(edge) <= _pget(P, "gates.veto_abs_gap", 0.15)
        and p >= _pget(P, "gates.p_min", 0.5)
        and (not _is_num(evg) or evg >= _pget(P, "gates.ev_min", 0.0))
    )


def lower_odds_alternative(rec: dict, P: dict):
    """The same match's selectable, shippable candidate with LOWER odds than the
    pick, 0 groups against and at least as many green groups as the pick. Most
    green groups first, then the lowest odds. None when there is none."""
    p = rec.get("pick") or {}
    g_pick = flag_counts(p)[0]
    best = None
    for c in rec.get("candidates") or []:
        if c.get("type_key") == p.get("type_key") or not c.get("selectable") or c.get("ah_blocked"):
            continue
        if c.get("restricted") or _restricted(P, c.get("cat"), c.get("side")):
            continue
        if not (_is_num(c.get("odds")) and _is_num(p.get("odds")) and c["odds"] < p["odds"]):
            continue
        g, o, _a, _b = flag_counts(c)
        if o or g < g_pick:
            continue
        if best is None or (g, -c["odds"]) > (flag_counts(best)[0], -best["odds"]):
            best = c
    return best


def outcome_band_rows(rows) -> list:
    """Settled hit rate by odds band for the shipped selections and for every
    candidate, from the learning file. Pushes and voids are left out."""
    out = []
    for label, _lo, _hi in ODDS_BANDS:
        row = {"band": label}
        for key, keep in (("picks", lambda r: r.get("is_pick")), ("all", lambda r: True)):
            dec = [r for r in rows or [] if keep(r) and r.get("outcome") in (0, 1) and odds_band(r.get("odds")) == label]
            n = len(dec)
            row[key] = {
                "n": n,
                "hit": (sum(r["outcome"] for r in dec) / n) if n >= ODDS_BAND_MIN_N else None,
                "fair": _mean(r.get("fair") for r in dec) if n >= ODDS_BAND_MIN_N else None,
            }
        out.append(row)
    return out


def render_odds_profile(m: dict) -> str:
    if m.get("seven"):  # [§23] the seven slips have no odds bands
        return ""
    P = m["P"]
    prof = odds_profile(m)
    n_picks = len(m["picks"])
    long_n = sum(r["n"] for r in prof if r["band"] in ("2.00 to 2.99", "3.00 or more"))
    band_rows = "".join(
        f'<tr data-band="{esc(r["band"])}"><td data-label="Odds">{esc(r["band"])}</td>'
        f'<td class="n" data-label="Selections">{esc(r["n"])}</td>'
        f'<td class="n" data-label="Part of all selections">{pct(r["share"], 0)}</td>'
        f'<td class="n" data-label="Market chance">{pct(r["fair"])}</td>'
        f'<td class="n" data-label="Our chance">{pct(r["p"])}</td>'
        + "".join(f'<td class="n" data-label="{esc(m["slip_labels"][k])}">{esc(r["slips"][k])}</td>' for k in m["slip_order"])
        + "</tr>"
        for r in prof
    )
    alts = []
    for rec in m["picks"]:
        c = lower_odds_alternative(rec, P)
        if c is None:
            continue
        p = rec["pick"]
        g, _o, a, _b = flag_counts(c)
        alts.append(
            f'<tr data-alt="{esc(rec.get("eventId"))}"><td data-label="Match">{_fx(rec)}</td>'
            f'<td data-label="Selection">{esc(p.get("type_key"))} at {num(p.get("odds"))}'
            f'<div class="mut cell">market chance {pct(p.get("fair"))}</div></td>'
            f'<td data-label="Lower odds">{esc(c.get("type_key"))} at {num(c.get("odds"))}'
            f'<div class="mut cell">market chance {pct(c.get("fair"))}, {g} of {a} groups green</div></td>'
            f'<td data-label="All tests">{"yes" if _passes_all_tests(c, P) else "no"}</td></tr>'
        )
    hist = outcome_band_rows(m.get("outcomes"))
    if any(h["picks"]["n"] or h["all"]["n"] for h in hist):

        def cell(x):
            if x["hit"] is None:
                return f'<span class="mut cell">too few ({x["n"]})</span>'
            return f'{pct(x["hit"])} <span class="mut cell">(market {pct(x["fair"])}, {x["n"]} results)</span>'

        hist_html = (
            "<h3>Settled results by odds</h3>"
            "<p>This table shows how often the selections won in each odds band. "
            "It also shows the market chance. "
            f"A band with fewer than {ODDS_BAND_MIN_N} results shows too few.</p>"
            '<div class="tblwrap"><table class="stack" id="odds-history-table"><thead><tr><th>Odds</th>'
            "<th>Our selections</th><th>All markets</th></tr></thead><tbody>"
            + "".join(
                f'<tr data-histband="{esc(h["band"])}"><td data-label="Odds">{esc(h["band"])}</td>'
                f'<td data-label="Our selections">{cell(h["picks"])}</td><td data-label="All markets">{cell(h["all"])}</td></tr>'
                for h in hist
            )
            + "</tbody></table></div>"
        )
    else:
        hist_html = "<p>There are no settled results yet.</p>"
    slip_heads = "".join(f'<th class="n">{esc(m["slip_labels"][k])}</th>' for k in m["slip_order"])
    return (
        '<section class="panel" id="odds"><h2>Odds of the selections</h2>'
        f"<p>{long_n} of {n_picks} selections have odds of 2.00 or more. "
        "A selection with high odds wins less often. "
        "The market chance is the bookmaker chance without its margin. "
        "Our chance is the chance from our model. "
        "The slip columns show the number of legs in each odds band.</p>"
        '<div class="tblwrap"><table class="stack" id="odds-band-table"><thead><tr><th>Odds</th>'
        '<th class="n">Selections</th><th class="n">Part of all selections</th>'
        '<th class="n">Market chance</th><th class="n">Our chance</th>'
        + slip_heads
        + "</tr></thead><tbody>"
        + band_rows
        + "</tbody></table></div>"
        "<h3>Lower odds in the same match</h3>"
        f"<p>{len(alts)} of {n_picks} matches have a market with lower odds, 0 groups against "
        "and the same number of green groups or more. "
        "The last column shows if that market also passes all tests.</p>"
        + (
            '<div class="tblwrap"><table class="stack" id="odds-alt-table"><thead><tr><th>Match</th><th>Selection</th>'
            "<th>Lower odds</th><th>All tests</th></tr></thead><tbody>" + "".join(alts) + "</tbody></table></div>"
            if alts
            else ""
        )
        + hist_html
        + "</section>"
    )


def _family_rows(rec: dict) -> str:
    p = rec["pick"]
    per = p.get("per_family") or {}
    fair = p.get("fair")
    out = []
    # the engine writes `families` as {} on some boards: the votes are then in `pick.per_family`
    for name, f in (rec.get("families") or {n: {} for n in per}).items():
        pf = per.get(name)
        if isinstance(pf, dict):
            gap = (pf["p_debiased"] - fair) if _is_num(pf.get("p_debiased")) and _is_num(fair) else None
            w = (f or {}).get("w")
            out.append(
                f'<tr><td>{esc(name)}<div class="mut cell">{esc(FAMILY_PLAIN.get(name, ""))}{" (no weight in the probability)" if _is_num(w) and w <= 0 else ""}</div></td>'
                f'<td class="n">{pct(pf.get("p_debiased"))}</td><td class="n">{pct(fair)}</td>'
                f'<td class="n">{pts(gap)}</td><td>{_vote_cell(pf.get("vote"))}</td>'
                f'<td class="n">{num(w, 2)}</td></tr>'
            )
        else:
            reason = (f or {}).get("reason_if_not")
            if (f or {}).get("applicable"):
                reason = "does not rate this kind of market"
            out.append(
                f'<tr class="mut cell"><td>{esc(name)}</td><td colspan="3">not used: {esc(reason or "no data")}</td>'
                f'<td>{_vote_cell("neutral")}</td><td class="n">—</td></tr>'
            )
    return "".join(out)


def _seven_rule_rows(p: dict, row) -> list:
    """[§23] The rule checks of a seven-slip pick: the market rule check (goal markets), the game-state
    check (corners) and the goal-total side check, each as the engine wrote it."""
    out = []
    if "sop_ok" in p:
        why = ", ".join(why_plain(c, {}, True) for c in (p.get("sop_reasons") or []))
        out.append(row("Rule check of the market", "no rule fails", esc(why) if why else "all rules pass", bool(p.get("sop_ok"))))
    if "game_state_ok" in p:
        out.append(row("Game state", "no strong favourite behind a team line", "ok" if p.get("game_state_ok") else "fails", bool(p.get("game_state_ok"))))
    if "direction_ok" in p:
        out.append(row("Side of the goal total", "no Over and Under on 1 match", "ok" if p.get("direction_ok") else "fails", bool(p.get("direction_ok"))))
    return out


def _gate_rows(rec: dict, P: dict, seven: bool = False) -> str:
    p = rec["pick"]
    edge_min = _pget(P, "gates.edge_min", 0.03)
    veto = _pget(P, "gates.veto_abs_gap", 0.15)
    p_min = _pget(P, "gates.p_min", 0.5)
    strong_min = _pget(P, "gates.strong_min_flags", 3)
    sup_min = _pget(P, "gates.supported_min_applicable", 2)
    g, o, a, by_group = flag_counts(p)
    grp_min = _pget(P, "evidence_groups.strong_min_groups", strong_min)
    grp_alt = _pget(P, "evidence_groups.strong_alt_min_groups", 2)
    e, pp = p.get("edge"), _gate_p(p)
    vote_gap = (p["p_vote"] - p["fair"]) if _is_num(p.get("p_vote")) and _is_num(p.get("fair")) else e

    def row(label, rule, value, ok, mark=None):
        if mark is None:
            mark = '<span class="ok">✓ met</span>' if ok else '<span class="no">✗ not met</span>'
        return f'<tr><td>{esc(label)}</td><td>{esc(rule)}</td><td class="n">{value}</td><td>{mark}</td></tr>'

    # [2026-11-26 board audit] A row whose evidence inputs are EMPTY is not a
    # failed check — it is an unmeasured one. Before this, every card printed
    # "Flags … 0 green, 0 against … ✗ not met", which reads as "the leg was
    # tested and failed" when the truth is "nobody looked": on the 25 Nov board
    # all 969 candidates carried srcs=[], green/opposing/applicable=[]. The
    # neutral marker states the fact without accusing the leg.
    no_evidence = g == 0 and o == 0 and a == 0
    not_measured = '<span class="na">— not measured</span>'
    st = _story(p)
    if st:
        # [2026-11-30 owner] a story pick passes only the data-integrity guards; the old edge / veto /
        # probability / flags / EV gates are not its rules, so printing them as "not met" contradicts it
        odds = p.get("odds")
        out = [
            row("Story", "the combined team data tells it", esc(_story_text(st)), True),
            row("Price", "above 1.00 and at most 5.00", num(odds), _is_num(odds) and 1.0 < odds <= 5.0 + _ZERO_TOL),
        ]
        if seven:
            out.extend(_seven_rule_rows(p, row))
        return "".join(out)

    rows = [
        row("Edge", f"{edge_min * 100:.0f} points or more", f"{pts(e)} pts", _is_num(e) and e >= edge_min - _ZERO_TOL),
        row("Veto gap |vote p − fair|", f"{veto * 100:.0f} points or less", f"{abs(vote_gap) * 100:.1f} pts" if _is_num(vote_gap) else "—", _is_num(vote_gap) and abs(vote_gap) <= veto + _ZERO_TOL),
        row("Probability p", f"{p_min * 100:.0f}% or more", pct(pp), _is_num(pp) and pp >= p_min - _ZERO_TOL),
    ]
    if no_evidence:
        rows.append(
            row(
                "Groups" if by_group else "Flags",
                f"{grp_min}+ green, or {grp_alt}+ when all agree; 0 against"
                if by_group
                else f"{strong_min}+ green, 0 against",
                "no evidence sources",
                False,
                mark=not_measured,
            )
        )
    elif p.get("tier") == "STRONG" and by_group:
        rows.append(
            row(
                "Groups",
                f"{grp_min}+ green, or {grp_alt}+ when all agree; 0 against",
                f"{g} of {a} green, {o} against",
                o == 0 and (g >= grp_min or (g >= grp_alt and g == a)),
            )
        )
    elif p.get("tier") == "STRONG":
        rows.append(row("Flags", f"{strong_min}+ green, 0 against", f"{g} green, {o} against", g >= strong_min and o == 0))
    else:
        rows.append(row("Groups" if by_group else "Flags", f"all agree, {sup_min}+ rate it", f"{g} of {a} green, {o} against", a >= sup_min and g == a and o == 0))
    evg = p["ev_pick"] if _is_num(p.get("ev_pick")) else p.get("ev_gate")
    if _is_num(evg) and p.get("ev_gate_applies") is not False:
        ev_min = _pget(P, "gates.ev_min", 0.0)
        rows.append(row("EV gate", f"{ev_min * 100:.0f}% or more", spct(evg), evg >= ev_min - _ZERO_TOL))
    if seven:
        rows.extend(_seven_rule_rows(p, row))
    return "".join(rows)


def _lambda_block(rec: dict, coherent: bool = False) -> str:
    """The goal-rate table of a card, or "" when the record has no rates to show."""
    rows = []
    for name, f in (rec.get("families") or {}).items():
        if isinstance(f, dict) and f.get("applicable") and _is_num(f.get("lh")):
            rows.append(
                f'<tr><td>{esc(name)}{" (no weight)" if _is_num(f.get("w")) and f["w"] <= 0 else ""}</td><td class="n">{num(f["lh"])}</td><td class="n">{num(f["la"])}</td>'
                f'<td class="n">{num(f["lh"] + f["la"])}</td></tr>'
            )
    cr = combined_rates(rec)
    if cr:
        rows.append(
            f'<tr><td><b>Combined</b></td><td class="n"><b>{num(cr["lh"])}</b></td><td class="n"><b>{num(cr["la"])}</b></td>'
            f'<td class="n"><b>{num(cr["lh"] + cr["la"])}</b></td></tr>'
        )
    scores = top_scorelines(rec, coherent=coherent)
    sc = ""
    if scores:
        sc = (
            '<table class="facts"><tbody><tr><th scope="row">Top 3 scores</th><td>'
            + " ".join(f'<span class="chip badge">{esc(s["home"])}-{esc(s["away"])} ({pct(s["p"])})</span>' for s in scores)
            + "</td></tr></tbody></table>"
        )
    if not rows:
        return sc
    return (
        '<table><thead><tr><th>Family</th><th class="n">Home goals</th><th class="n">Away goals</th><th class="n">Total</th></tr></thead><tbody>'
        + "".join(rows)
        + "</tbody></table>"
        + sc
    )


def _vote_p(p: dict):
    """The vote probability (what recalibration produced); `p` itself on older files."""
    return p["p_vote"] if _is_num(p.get("p_vote")) else p.get("p")


def _correction_fact(p: dict) -> tuple:
    """How the raw probability became ours: a per-type offset (reference profile)
    or the logit line of the market class (normative profile)."""
    rc = p.get("recal")
    if isinstance(rc, dict) and _is_num(rc.get("a")) and _is_num(rc.get("b")):
        return (
            "Recalibration",
            f'class {esc(CLASS_PLAIN.get(rc.get("cls"), rc.get("cls")))}: a {num(rc["a"], 3)}, b {num(rc["b"], 3)}; '
            f'raw {pct(p.get("p_raw"))} becomes {pct(_vote_p(p))}',
        )
    return ("Correction", f'{pts(p.get("offset"), 2)} pts: raw {pct(p.get("p_raw"))} becomes {pct(_vote_p(p))}')


def _shrink_fact(p: dict) -> list:
    """[§17.2] How far the value probability moved from the market price toward ours."""
    w = p.get("w")
    if not _is_num(w):
        return []
    cls = p.get("shrink_class")
    cls_txt = f" (class {esc(CLASS_PLAIN.get(cls, cls))})" if cls else ""
    return [("Trust in our numbers", f"{num(w, 2)}{cls_txt}: 0 means the market price, 1 means our own number")]


def _group_rows(rec: dict, P: dict) -> str:
    p = rec["pick"]
    gr = p.get("groups")
    if not isinstance(gr, dict) or not gr:
        return ""
    defs = {g.get("name"): g.get("members") or [] for g in (_pget(P, "evidence_groups.groups", None) or [])}
    rows = "".join(
        f'<tr><td>{esc(name)}</td><td>{esc(", ".join(defs.get(name, [])) or "—")}</td><td>{_vote_cell(vote)}</td></tr>'
        for name, vote in gr.items()
    )
    return (
        "<h3>Do the groups of sources agree?</h3>"
        '<div class="tblwrap"><table><thead><tr><th>Group</th><th>Sources</th><th>Rating</th></tr></thead><tbody>'
        + rows
        + "</tbody></table></div>"
    )


def _dc12_card_numbers(scr: dict) -> str:
    """The numbers behind the draw-risk screen (§18.5): the C3/C4/C6/C7/C8
    counts the engine wrote (`recent_goals_combined`, `recent_draws`,
    `h2h_draws` — shown only when the engine wrote at least one of them;
    anything missing shows as —) and the screen's market/model values it
    always writes (`draw_odds` for C1, `lambda_total` and `fair_over25` for
    C2, `fair_draw` for C9)."""
    rd = scr.get("recent_draws")
    if isinstance(rd, (list, tuple)) and len(rd) == 2:
        recent_txt = f"{esc(rd[0])} home / {esc(rd[1])} away"
    else:
        recent_txt = "—"
    counts = (
        '<div class="tblwrap"><table><thead><tr><th>Screen count</th><th class="n">Value</th></tr></thead><tbody>'
        f'<tr><td>Combined recent goals</td><td class="n">{num(scr.get("recent_goals_combined"))}</td></tr>'
        f"<tr><td>Recent draws</td><td>{recent_txt}</td></tr>"
        f'<tr><td>Draws in past meetings</td><td class="n">{num(scr.get("h2h_draws"), 0)}</td></tr>'
        + "</tbody></table></div>"
    )
    vals = (
        ("Draw odds", num(scr.get("draw_odds"))),
        ("Expected total goals", num(scr.get("lambda_total"))),
        ("Fair Over 2.5", pct(scr.get("fair_over25"))),
        ("Fair draw", pct(scr.get("fair_draw"))),
    )
    shown = [(label, txt) for label, txt in vals if txt != "—"]
    values = (
        '<div class="tblwrap"><table><thead><tr><th>Screen value</th><th class="n">Value</th></tr></thead><tbody>'
        + "".join(f"<tr><td>{label}</td><td class=\"n\">{txt}</td></tr>" for label, txt in shown)
        + "</tbody></table></div>"
        if shown
        else ""
    )
    if not any(k in scr for k in ("recent_goals_combined", "recent_draws", "h2h_draws")):
        return values
    return counts + values


def _dc12_card_rows(p: dict) -> str:
    """The draw-risk screen of a Double Chance Home or Away selection (§18.5), when the engine wrote it."""
    scr = p.get("dc12_screen")
    if not isinstance(scr, dict):
        return ""
    checks = scr.get("checks") or {}
    rows = "".join(
        f'<tr><td>{esc(ck)}</td><td>{esc(txt)}</td><td>{_chip(checks.get(ck, "na"), {"pass": "good", "fail": "bad"}.get(checks.get(ck), ""), data=True)}</td></tr>'
        for ck, txt in _DC12_CHECKS
    )
    return (
        "<h3>Draw-risk screen</h3>"
        '<div class="tblwrap"><table><thead><tr><th>Check</th><th>What it tests</th><th>Result</th></tr></thead><tbody>'
        + rows
        + "</tbody></table></div>"
        + _dc12_card_numbers(scr)
    )


def _ah_proof_block(rec: dict) -> str:
    """[WP1] The Asian Handicap price check of a fixture (§5.4 `ah_sign_proof` as the
    engine wrote it): label identity (`label_ok`) and monotone ordering of the
    lines (`monotone_ok`). Shown when the check
    fails, or when the pick itself is an Asian Handicap line — a blocked AH line
    never reaches a slip, so the reason must be readable here."""
    proof = rec.get("ah_sign_proof")
    if not isinstance(proof, dict):
        return ""
    p = rec.get("pick") or {}
    is_ah = p.get("cat") == "Asian Handicap" or str(p.get("market_id") or "").startswith("ah_")
    label_ok, mono = proof.get("label_ok"), proof.get("monotone_ok")
    if label_ok and mono and not is_ah:
        return ""
    rows = "".join(
        f"<tr><td>{esc(label)}</td><td>{_chip('pass' if ok else 'fail', 'good' if ok else 'bad', data=True)}</td></tr>"
        for label, ok in (("Prices match the offered lines", label_ok), ("Lines climb one way", mono))
    )
    detail = proof.get("detail")
    return (
        "<h3>Asian Handicap price check</h3>"
        "<p>The engine checked the bookmaker prices of the Asian Handicap line against the offered lines. "
        "A failed check blocks every Asian Handicap line of the match.</p>"
        '<div class="tblwrap"><table><thead><tr><th>Check</th><th>Result</th></tr></thead><tbody>'
        + rows
        + "</tbody></table></div>"
        + (f'<p class="mut cell">{esc(detail)}</p>' if detail else "")
    )


def _under_evidence_line(rec: dict, p: dict) -> str:
    """WP-6.4: for an Under 3.5 / 4.5 pick, show the numbers the owner judges it on.

    Plain English: expected goals (the Season family's total), the league's
    average total, the total the market price implies, and whether the
    low-scoring-environment screen passed. Display only; it changes no pick.
    """
    mid = str(p.get("market_id") or "")
    if mid not in ("ou_u35", "ou_u45"):
        return ""
    det = (p.get("sop_detail") or {}).get("LOW_ENV")
    det = det if isinstance(det, dict) else {}
    line = 3.5 if mid == "ou_u35" else 4.5
    model = det.get("season_total")
    if not _is_num(model):
        fam = (rec.get("families") or {}).get("Season") or {}
        if _is_num(fam.get("lh")) and _is_num(fam.get("la")):
            model = float(fam["lh"]) + float(fam["la"])
    league = rec.get("mu_league")
    fair = det.get("fair", p.get("fair"))
    market = None
    if _is_num(fair):
        try:
            from tools.oracle_engine.evidence import _implied_mu  # noqa: PLC0415 - display-only helper
            market = _implied_mu(1.0 - float(fair), line)
        except Exception:  # noqa: BLE001 - the evidence line must never break the page
            market = None
    bits = []
    if _is_num(model):
        bits.append(f"The model expects {float(model):.2f} goals.")
    if _is_num(league):
        bits.append(f"The league has an average total of {float(league) * 2:.2f} goals.")
    if _is_num(market):
        bits.append(f"The market price implies a total of {float(market):.2f} goals.")
    failed = det.get("failed_on")
    _why = {"fair": "the market price", "Season": "the season goals",
            "Recent5": "the 5-match form"}
    if isinstance(failed, list):
        low = ("The check for a low score passed." if not failed
               else "The check for a low score failed on "
                    + ", ".join(_why.get(str(x), str(x)) for x in failed) + ".")
    else:
        low = "The check for a low score did not run."
    if not bits and not isinstance(failed, list):
        return ""
    return ('<div class="banner' + (' warn' if (isinstance(failed, list) and failed) else '') + '">'
            f'<p>{esc(" ".join([*bits, low]))}</p></div>')


def render_card(m: dict, rec: dict) -> str:
    P = m["P"]
    p = rec["pick"]
    pos = (p.get("rank") or {}).get("position")
    slips = _slips_of(rec)
    v = m["verdicts"].get(rec.get("eventId"))
    vchip = _chip("Verifier " + str(v.get("verdict")), "good" if v.get("verdict") == "PASS" else "bad", data=True) if v else ""
    # [2026-10-22 audit R3, owner-approved] A pick the verifier could not model
    # is not "safe", it is UNCHECKED — say so on the card, in the chip row,
    # where the owner reads the pick. The full verifier rows for SOT and
    # corners-under are the modelling half of R3; this chip is the honest half
    # and it ships first, as the recommendation itself specified.
    nchip = (_chip("No second check", "warn", data=True)
             if v and str(v.get("verdict")) != "PASS"
             and str(v.get("verdict")) != "PASS_WITH_NOTES" else "")
    # [R1] the claim the unfitted-phi gate withdrew, kept visible instead of
    # silently rewritten.
    capchip = (_chip(f"edge {pts(p.get('edge_capped_from'))} to {pts(p.get('edge'))}, no fit",
                     "warn", data=True) if _is_num(p.get("edge_capped_from")) else "")
    # [R2] the goal-model gap on the pick itself, not only in the panel.
    _gg = p.get("goalGap") or rec.get("goalGap") or {}
    ggchip = (_chip(f"our {num(_gg.get('directive'))} goals, xG {num(_gg.get('xg'))}",
                    "warn" if abs(float(_gg.get("xg_diff") or 0)) >= 0.5 else "", data=True)
              if _is_num(_gg.get("directive")) and _is_num(_gg.get("xg")) else "")
    book = p.get("book_as") or {}
    book_txt = f'{book.get("market_name", "")} | {book.get("specifier") or "no line"} | {book.get("selection_desc", "")}'
    dq = rec.get("dq") or {}
    ded = "".join(
        f'<tr><td>{esc(d.get("code"))}</td><td class="n">−{num(d.get("amount"), 3)}</td><td>{esc(d.get("plain"))}</td></tr>'
        for d in (dq.get("deductions") or [])
    )
    key = (p.get("rank") or {}).get("key") or []
    keytxt = ", ".join(num(x, 3) if isinstance(x, float) else str(x) for x in key)
    # Close-out WP-6.1: a pick that is in NO booked slip gets a compact body.
    # Large boards (402 picks) were 4.2 MB because every shadow pick carried all
    # four audit tables; the owner only bets a booked slip, and the full detail
    # is still in the method file. Older files without slips_meta keep full cards.
    meta = (m.get("method") or {}).get("slips_meta") or m.get("slips_meta") or {}
    booked = {k for k, v in meta.items() if isinstance(v, dict) and v.get("book_by_default") is not False}
    booked_ids = {
        leg.get("eventId")
        for kind in booked
        for leg in (((m.get("method") or {}).get("slips") or {}).get(kind) or [])
        if isinstance(leg, dict)
    }
    # Only a big seven-slip board compacts the shadow picks; smaller boards and
    # the older five/eleven-slip reports keep every card full (golden-frozen).
    full = ((not m.get("compact_shadow_cards")) or (not meta)
            or rec.get("eventId") in booked_ids)
    pn = pivot_note(p)
    kp_items = [
        (num(p.get("odds")), "odds"),
        (pct(p.get("fair")), "fair probability" + (" (Shin method)" if _is_num(p.get("fair_prop")) else "")),
    ]
    if _is_num(p.get("fair_prop")):
        kp_items.append((pct(p.get("fair_prop")), "fair probability (simple method)"))
    if _is_num(p.get("p_vote")) and p.get("gate_on") == "p_vote":
        # §19.7: the edge and the probability test run on the vote probability
        kp_items.append((pct(p.get("p_vote")), f"our {_badge('vote')} probability (sets the green flags, the edge, the probability test and the rank)"))
        kp_items.append((pct(p.get("p")), "our value probability (sets the value edge, the expected value and the slips)"))
    elif _is_num(p.get("p_vote")):
        kp_items.append((pct(p.get("p_vote")), f"our {_badge('vote')} probability (sets the green flags and the rank)"))
        kp_items.append((pct(p.get("p")), "our value probability (sets the edge, the expected value and the slips)"))
    else:
        kp_items.append((pct(p.get("p")), "our probability"))
    kp_items.append((pts(p.get("edge")) + " pts", "edge"))
    if _is_num(p.get("edge_val")):
        kp_items.append((pts(p.get("edge_val")) + " pts", "edge at our value probability"))
    if _is_num(p.get("c")):
        kp_items.append((pct(p.get("c")), f"gate probability {_badge('c')}"))
    kp_items.append((spct(p.get("ev")), f"{_badge('EV')} at our probability"))
    if _is_num(p.get("ev_pick")):
        kp_items.append((spct(p.get("ev_pick")), f"{_badge('EV gate')} on the <span class=\"cell\">{_EV_SOURCE_PLAIN.get(str(p.get('ev_gate_source')), 'gate')}</span>"))
    elif _is_num(p.get("ev_gate")) and p.get("ev_gate_applies") is not False:
        kp_items.append((spct(p.get("ev_gate")), _badge("EV gate")))
    kp = "".join(_kpi(val, lbl) for val, lbl in kp_items)
    fam_rows = _family_rows(rec)
    lam = _lambda_block(rec, bool((m["method"].get("method") or {}).get("halves_coherent")))
    summary = (
        f'<summary><b>#{esc(pos)}</b> {_fx(rec)} {_tier_chip(p.get("tier"))}'
        f'<span class="cell">{esc(market_label(p.get("type_key"), m.get("seven", False)))} @ {num(p.get("odds"))}</span>'
        f'{_chip(_flag_text(p), _flag_kind(p), data=True)}'
        f'{nchip}{capchip}{ggchip}'

        f'{"" if m.get("seven") else banker_chip(p, rec, P)}{_neg_badge(p, _pget(P, "gates.ev_min", 0.0))}'
        f'{opus_chip(m, rec.get("eventId"), p.get("type_key"), p)}{sfpt_chip(p) if m.get("hfpts") else ""}{vchip}</summary>'
    )
    facts = _facts(
        [
            ("Why this pick", esc(_plain_reason(p))),
            ("League", f'{esc(rec.get("league"))} {_league_badges(rec)}'),
            ("Kick-off", esc(fmt_ko(rec.get("kickoff_utc")))),
            ("SportyBet market", f'<span class="mono cell">{esc(book_txt)}</span> @ {num(book.get("odds", p.get("odds")))}'),
            ("Slips", "".join(_chip(m["slip_labels"][s], "", data=True) for s in slips if s in m["slip_labels"]) or "none"),
            (
                "Rank key (tier, green groups, share, edge, probability, priority, data quality, match, order)"
                if m.get("seven")
                else "Rank key (support, share, priority, edge, probability, data quality)",
                f'<span class="mono cell">{esc(keytxt)}</span>',
            ),
            _correction_fact(p),
            *_shrink_fact(p),
            ("Refund chance (push)", pct(p.get("push"))),
            ("Data quality", f'{num(dq.get("score"), 3)} of 1'),
        ]
    )
    dq_tbl = (
        '<table><thead><tr><th>Code</th><th class="n">Taken off</th><th>Why</th></tr></thead><tbody>' + ded + "</tbody></table>"
        if ded
        else ""
    )
    return (
        f'<details class="pick-card" id="pick-{esc(pos)}" data-pick="1" data-slips="{esc(" ".join(slips))}" '
        f'data-tier="{esc(p.get("tier"))}" data-gr="{1 if (rec.get("labels") or {}).get("goal_rich") else 0}" '
        f'data-name="{esc(_name(rec).lower() + " " + str(rec.get("league")).lower())}">'
        + summary
        + '<div class="card-body">'
        + (f'<div class="banner warn"><p>{esc(pn)}</p></div>' if pn else "")
        + _under_evidence_line(rec, p)
        + f'<div class="kpis">{kp}</div>'
        + (
            '<div class="cols"><div>'
            + (
                "<h3>Do the sources agree?</h3>"
                '<div class="tblwrap"><table><thead><tr><th>Family</th><th class="n">Probability</th><th class="n">Fair</th>'
                '<th class="n">Gap (points)</th><th>Rating</th><th class="n">Weight</th></tr></thead><tbody>'
                + fam_rows
                + "</tbody></table></div>"
                if fam_rows
                else ""
            )
            + _group_rows(rec, P)
            + _dc12_card_rows(p)
            + ("" if m.get("seven") else _ah_proof_block(rec))
            + "<h3>Rules</h3>"
            '<div class="tblwrap"><table><thead><tr><th>Rule</th><th>Needed</th><th class="n">Value</th><th>Result</th></tr></thead><tbody>'
            + _gate_rows(rec, P, bool(m.get("seven")))
            + "</tbody></table></div></div><div>"
            + (f'<h3>Goal rates (lambda)</h3><div class="tblwrap">{lam}</div>' if lam else "")
            + "<h3>Booking and data</h3>" + facts + dq_tbl + "</div></div>"
            if full
            else
            # compact body for a pick in no booked slip (WP-6.1)
            "<h3>Rules</h3>"
            '<div class="tblwrap"><table><thead><tr><th>Rule</th><th>Needed</th><th class="n">Value</th><th>Result</th></tr></thead><tbody>'
            + _gate_rows(rec, P, bool(m.get("seven")))
            + "</tbody></table></div>"
            + '<p class="mut cell">Not in a booked slip: the source-by-source tables are in the method file.</p>'
            + "<h3>Booking and data</h3>" + facts
        )
        + "</div></details>"
    )


def render_cards(m: dict) -> str:
    return (
        '<section class="panel" id="cards"><h2>Cards</h2>'
        "<p>Each card shows how a selection was made. The controls above the table also set which cards show.</p>"
        '<div class="controls"><button type="button" id="c-expand">Open all</button>'
        '<button type="button" id="c-collapse">Close all</button></div>'
        + "".join(render_card(m, r) for r in m["picks"])
        + "</section>"
    )


def render_calibration(m: dict) -> str:
    meth = m["method"]
    cal = meth.get("calibration") or {}
    H, rho, S = cal.get("H"), cal.get("rho"), cal.get("S")
    mm, md = cal.get("market_means") or [], cal.get("model_means") or []
    rows = []
    if _is_num(H):
        dirn = ("more", "fewer") if H >= 1 else ("fewer", "more")
        rows.append(("H, home advantage", num(H, 2), f"The model gives home teams {abs(H - 1) * 100:.0f}% {dirn[0]} goals and away teams {abs(H - 1) * 100:.0f}% {dirn[1]} goals."))
    if _is_num(rho):
        rows.append(("rho, low-score correction", num(rho, 2), "It makes the scores 0-0, 1-0, 0-1 and 1-1 more like real matches."))
    if _is_num(S):
        rows.append(("S, goal level", num(S, 2), f"ORACLE changes all goal rates by a factor of {S:.2f} today. A number above 1 means more goals."))
    if cal.get("kind") == "v6":  # [v6 phase 2] the engine's correction curves (no H / rho / S dials)
        rows.append(("Correction curves", str(cal.get("as_of") or "none"),
                     f"Fitted on {cal.get('n_days')} graded days. The price chance is the margin-free price corrected by these curves."
                     if cal.get("fresh") else
                     "Missing or older than 3 days: the price chance is the plain margin-free price today."))
    grows ="".join(f'<tr><td>{esc(a)}</td><td class="n">{esc(b)}</td><td data-ste="prose">{esc(c)}</td></tr>' for a, b, c in rows)
    means = ""
    if len(mm) == 3 and len(md) == 3:
        means = (
            "<h3>Model compared with market</h3>"
            f'<p>The settings were set on {esc(cal.get("target_n"))} matches. The 2 averages must be close.</p>'
            '<div class="tblwrap"><table><thead><tr><th>Average</th><th class="n">Market</th><th class="n">Model</th><th class="n">Gap (points)</th></tr></thead><tbody>'
            + "".join(
                f'<tr><td>{esc(lbl)}</td><td class="n">{pct(a)}</td><td class="n">{pct(b)}</td><td class="n">{pts(b - a, 2)}</td></tr>'
                for lbl, a, b in zip(("Home win", "Draw", "Over 2.5 goals"), mm, md)
                if not (m.get("seven") and lbl != "Over 2.5 goals")  # [§23] allowed markets only
            )
            + "</tbody></table></div>"
        )
    offs = meth.get("offsets") or {}
    if m.get("seven"):  # [§23] a table of market types lists the allowed markets only
        offs = {k: v for k, v in offs.items() if k in (m.get("allowed_type_keys") or ())}
    min_n = _pget(m["P"], "calibration.debias_min_n", 15)
    has_offsets = any(_is_num((v or {}).get("offset")) for v in offs.values())
    orows = []
    for k, v in sorted(offs.items()):
        ok = v.get("selectable")
        corr = f'<td class="n">{pts(v.get("offset"), 2) if ok else chr(0x2014)}</td>' if has_offsets else ""
        orows.append(
            f'<tr><td>{esc(k)}</td>{corr}'
            f'<td class="n">{esc(v.get("n"))}</td><td>{"used" if ok else "too few matches, never selected"}</td></tr>'
        )
    cls = ("G", "C") if m.get("seven") else None  # [§23] the classes of the allowed markets
    recal = render_recalibration(meth, cls) + render_shrink(meth, cls)
    if has_offsets:
        tail = (
            f"<details><summary><b>Corrections for {len(offs)} market types</b></summary>"
            "<p>A correction is the average of the model probability minus the fair probability for 1 market type today. "
            "A plus sign means the model was too high. ORACLE removes it from each probability of that type. "
            f"A type with fewer than {min_n} matches is never selected.</p>"
            '<div class="tblwrap"><table><thead><tr><th>Market type</th><th class="n">Correction (points)</th><th class="n">Matches</th><th>Status</th></tr></thead><tbody>'
            + "".join(orows)
            + "</tbody></table></div></details>"
        )
        lead = "A correction for each market type removes the rest."
    else:
        tail = (
            f"<details><summary><b>Matches for {len(offs)} market types</b></summary>"
            f"<p>A type with fewer than {min_n} matches is never selected.</p>"
            '<div class="tblwrap"><table><thead><tr><th>Market type</th><th class="n">Matches</th><th>Status</th></tr></thead><tbody>'
            + "".join(orows)
            + "</tbody></table></div></details>"
            if offs
            else ""
        )
        lead = "A line for each kind of market removes the rest." if recal else ""
    return (
        '<section class="panel" id="calibration"><h2>Calibration</h2>'
        "<p>All families use the same model, so they share its errors. "
        f"{len(rows)} settings for the whole day remove most of these errors. "
        f"{lead}</p>"
        '<div class="tblwrap"><table><thead><tr><th>Dial</th><th class="n">Value</th><th>Meaning</th></tr></thead><tbody>'
        + grows
        + "</tbody></table></div>"
        + means
        + recal
        + tail
        + "</section>"
    )


CLASS_PLAIN = {"R": "results and handicaps", "G": "goals", "H": "halves", "C": "corners", "A": "Asian Handicap lines"}
SOURCE_PLAIN = {
    "interim": "default limit (not learned yet)",
    "slate": "fitted on today's matches",
    "outcomes": "learned from settled bets",
    "identity": "no change (too few matches)",
    "default": "default (not learned yet)",
}


def render_recalibration(meth: dict, classes=None) -> str:
    """[§16.4, §16.6, §16.9] The recalibration line of each market class, the
    gate weights (alpha, beta) and the stamp of the learned state file."""
    rc = meth.get("recalibration")
    if not isinstance(rc, dict) or not rc:
        return ""
    rows = []
    for k in sorted(rc):
        if classes is not None and k not in classes:
            continue
        v = rc[k] if isinstance(rc[k], dict) else {}
        rows.append(
            f'<tr><td>{esc(k)}<div class="mut cell">{esc(CLASS_PLAIN.get(k, ""))}</div></td>'
            f'<td class="n">{num(v.get("a"), 3)}</td><td class="n">{num(v.get("b"), 3)}</td>'
            f'<td>{esc(SOURCE_PLAIN.get(v.get("source"), v.get("source")))}</td><td class="n">{esc(v.get("n"))}</td></tr>'
        )
    bt = meth.get("benter") if isinstance(meth.get("benter"), dict) else {}
    sha = meth.get("method_state_sha256")
    facts = []
    if bt:
        facts.append(
            (
                "Gate weights",
                f'alpha {num(bt.get("alpha"), 2)}, beta {num(bt.get("beta"), 2)}: {esc(SOURCE_PLAIN.get(bt.get("source"), bt.get("source")))}, {esc(bt.get("n"))} matches',
            )
        )
    facts.append(
        (
            "Learned state file",
            f'<span class="mono cell">{esc(str(sha)[:16])}</span>' if sha else "not learned yet",
        )
    )
    return (
        "<h3>Recalibration for each kind of market</h3>"
        "<p>For each kind of market, ORACLE moves every probability along a line with 2 numbers. "
        f"The line makes no change when {_badge('a')} is 0 and {_badge('b')} is 1. "
        "The state file holds what ORACLE learned from settled matches.</p>"
        f'<div class="tblwrap"><table><thead><tr><th>Kind</th><th class="n">{_badge("a")}</th><th class="n">{_badge("b")}</th><th>Source</th><th class="n">Matches</th></tr></thead><tbody>'
        + "".join(rows)
        + "</tbody></table></div>"
        + _facts(facts)
    )


def render_shrink(meth: dict, classes=None) -> str:
    """[§17.2] The weight on our numbers of each market class: how far the value
    probability moves from the bookmaker's price toward ORACLE's own number."""
    sh = meth.get("shrink")
    if not isinstance(sh, dict) or not sh:
        return ""
    rows = []
    for k in sorted(sh):
        if classes is not None and k not in classes:
            continue
        v = sh[k] if isinstance(sh[k], dict) else {}
        rows.append(
            f'<tr><td>{esc(k)}<div class="mut cell">{esc(CLASS_PLAIN.get(k, ""))}</div></td>'
            f'<td class="n">{num(v.get("w_used"), 2)}</td>'
            f'<td>{esc(SOURCE_PLAIN.get(v.get("source"), v.get("source")))}</td>'
            f'<td class="n">{esc(v.get("n"))}</td></tr>'
        )
    return (
        "<h3>How much ORACLE trusts its own numbers</h3>"
        "<p>This weight shows how much ORACLE trusts its own numbers over the price of the bookmaker: "
        "0 means not at all, 1 means fully. "
        "The value probability sits between the fair probability and our own number, and this weight sets where. "
        "The rank does not use it.</p>"
        '<div class="tblwrap"><table id="shrink-table"><thead><tr><th>Kind</th><th class="n">Weight used</th>'
        '<th>Source</th><th class="n">Matches</th></tr></thead><tbody>'
        + "".join(rows)
        + "</tbody></table></div>"
    )


def green_group_rows(rows):
    """[§17.4] Rows of `tools.settlement.panel.green_group_table`, or None when no
    settled results exist yet (or the panel module cannot be loaded)."""
    if not rows:
        return None
    try:
        import sys

        root = _repo_root()
        if root not in sys.path:
            sys.path.insert(0, root)
        from tools.settlement.panel import green_group_table

        table = green_group_table(rows)
    except Exception:  # noqa: BLE001 - a missing panel must never block the report
        return None
    return table if any(r["n"] for r in table) else None


def load_outcomes(path):
    """Rows of the learning file (`outcomes.jsonl`, one JSON object per line); [] when absent."""
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and not row.get("restricted"):
                    rows.append(row)
    except OSError:
        return []
    return rows


def render_green_groups(m: dict) -> str:
    """[§17.4] Hit rate and realised edge by number of green groups. Display only."""
    table = green_group_rows(m.get("outcomes"))
    head = (
        '<section class="panel" id="green-groups"><h2>Hit rate by number of green groups</h2>'
        "<p>A green group is a set of data sources that all rate a selection above the fair probability. "
        "This table shows how often selections with 0, 1, 2, 3 or 4 or more green groups won. "
        "The realised edge is the win rate minus the fair probability, so a number above 0 means the group count found value. "
        "A row with fewer than 20 settled selections shows too few. "
        "The table does not change the rank.</p>"
    )
    if table is None:
        return head + "<p>There are not enough settled results yet.</p></section>"
    rows = []
    for r in table:
        if r["hit_rate"] is None:
            hit = '<span class="mut cell">too few</span>'
            edge = "—"
        else:
            hit = pct(r["hit_rate"])
            edge = pts(r["realised_edge"]) + " pts" if _is_num(r["realised_edge"]) else "—"
        rows.append(
            f'<tr data-groups="{esc(r["label"])}"><td data-label="Green groups">{esc(r["label"])}</td>'
            f'<td class="n" data-label="Settled">{esc(r["n"])}</td>'
            f'<td class="n" data-label="Hit rate">{hit}</td>'
            f'<td class="n" data-label="Realised edge">{edge}</td></tr>'
        )
    return (
        head
        + '<div class="tblwrap"><table class="stack" id="green-groups-table"><thead><tr><th>Green groups</th>'
        '<th class="n">Settled</th><th class="n">Hit rate</th><th class="n">Realised edge</th></tr></thead><tbody>'
        + "".join(rows)
        + "</tbody></table></div></section>"
    )


def nobet_census(m: dict) -> dict:
    out = {k: [] for k in NO_BET_ORDER}
    for r in m["nobets"]:
        nb = r.get("no_bet") or {}
        out.setdefault(nb.get("reason") or "NO_MARKET_PASSES", []).append(r)
    return out


def render_pivots(m: dict) -> str:
    if m.get("seven"):  # [§23] no Asian Handicap pivot and no restricted markets in a seven-slip file
        return ""
    pivots = [r for r in m["picks"] if r["pick"].get("pivot")]
    fell = nobet_census(m).get("RESTRICTED_NO_PIVOT", [])
    steps: dict = {}
    for r in pivots:
        s = r["pick"]["pivot"].get("step")
        steps[s] = steps.get(s, 0) + 1
    rows = "".join(
        f'<tr><td><a href="#pick-{esc((r["pick"].get("rank") or {}).get("position"))}" data-open="1">{_fx(r)}</a></td>'
        f'<td>{esc(r["pick"]["pivot"].get("from_type_key"))}</td><td>{esc(r["pick"].get("type_key"))}</td>'
        f'<td>{esc(r["pick"]["pivot"].get("step"))}: {esc(PIVOT_STEP_PLAIN.get(r["pick"]["pivot"].get("step"), ""))}</td></tr>'
        for r in pivots
    )
    srows = "".join(
        f'<tr><td>{esc(s)}</td><td>{esc(PIVOT_STEP_PLAIN.get(s, ""))}</td><td class="n">{n}</td></tr>'
        for s, n in sorted(steps.items())
    )
    return (
        '<section class="panel" id="pivots"><h2>Restricted markets and pivots</h2>'
        "<p>The restricted markets are Under, Both Teams To Score No and the Over No markets. The ORACLE engine never places these markets. "
        "When a restricted market has the most support in a match, ORACLE looks for an Asian Handicap line with the same support. "
        "If no line qualifies, the match gets no selection.</p>"
        '<div class="kpis">'
        + _kpi(len(pivots), "matches moved to another market")
        + _kpi(len(fell), "matches with no selection")
        + _kpi(len(pivots) + len(fell), "matches where the best market is restricted")
        + "</div>"
        + (
            '<div class="tblwrap"><table><thead><tr><th>Step</th><th>Rule used</th><th class="n">Matches</th></tr></thead><tbody>'
            + srows
            + "</tbody></table></div>"
            '<div class="tblwrap"><table><thead><tr><th>Match</th><th>Restricted market</th><th>Used instead</th><th>Rule used</th></tr></thead><tbody>'
            + rows
            + "</tbody></table></div>"
            if pivots
            else "<p>No match moved today.</p>"
        )
        + "</section>"
    )


#: [§23] The rule-check codes (market SOP and game state): shown as "rules failed" on a closest market.
SOP_CODES = ("LOW_SCORING", "CONSISTENCY", "SLUMP", "LOW_ENV", "TEAM_BLANKS", "AWAY_FORM", "ROUTE_WEAK", "BTTS_FORM", "EMPIRICAL", "GAME_STATE")


def _closest_allowed(m: dict, rec: dict, cc: dict) -> bool:
    """[§23] The closest market of a seven-slip file is shown only when it is an allowed market: the
    candidate of the same match with that type key must carry an allowed market id."""
    tk = cc.get("type_key")
    for c in [*(rec.get("candidates") or []), *((rec.get("corners") or {}).get("candidates") or [])]:
        if isinstance(c, dict) and c.get("type_key") == tk:
            return bool(m.get("hfpts")) or market_id_allowed(c.get("market_id"), m["P"])
    return False


def _unbookable(cc: dict) -> str:
    """` (not bookable on SportyBet)` when the engine says the closest candidate cannot be booked."""
    return " (not bookable on SportyBet)" if cc.get("bookable") is False else ""


def _floor_cell(cc: dict) -> str:
    """[2026-11-04 coverage floor] The HFPTS engine's best considered market with every number (no dash placeholders)."""
    bits = [f"chance {pct(cc.get('p'))}", f"stats {pct(cc.get('p_stats'))} vs the price's fair {pct(cc.get('fair'))}"]
    if _is_num(cc.get("fair_odds")):
        bits.append(f"fair odds {num(cc.get('fair_odds'))}")
    bits.append(f"edge {pts(cc.get('edge'))} pts")
    if _is_num(cc.get("n_src")):
        bits.append(f"{int(cc['n_src'])} sources")
    if _is_num(cc.get("W")):
        bits.append(f"reliability {num(cc.get('W'))} (needs {num(cc.get('W_floor'))})")
    if _is_num(cc.get("ev")):
        bits.append(f"value {spct(cc.get('ev'))}")
    bm = book_model_text(cc).lstrip(", ")
    if bm:
        bits.append(bm)
    return (
        f'{esc(cc.get("label") or cc.get("type_key"))} @ {num(cc.get("odds"))}{_unbookable(cc)}'
        f'<div class="mut cell">{esc(", ".join(bits))}</div>'
        f'<div class="mut cell">Stopped at: {esc(cc.get("stage_plain") or "")}</div>'
    )


def _closest_cell(cc: dict, m: dict | None = None, rec: dict | None = None) -> str:
    if not cc:
        return '<span class="mut cell">no market could be scored</span>'
    if _is_num(cc.get("odds")) and cc.get("reason_plain"):
        return _floor_cell(cc)
    if not _is_num(cc.get("odds")):
        # never print a "market @ —, p —" row: an old closest candidate without numbers shows its rule codes only
        codes = "; ".join(why_plain(w, (m or {}).get("P") or {}, bool(m and m.get("seven"))) for w in (cc.get("why_rejected") or []))
        return f'<span class="mut cell">{esc(market_label(cc.get("type_key"), True) if m and m.get("seven") else cc.get("type_key"))}: no price recorded{(" (" + esc(codes) + ")") if codes else ""}</span>'
    seven = bool(m and m.get("seven"))
    if seven and not _closest_allowed(m, rec or {}, cc):
        return '<span class="mut cell">no allowed market could be scored</span>'
    g, o, a, by_group = flag_counts(cc)
    unit = "groups green" if by_group else "green"
    sop = ""
    if seven:
        # [§23] the failed rule checks, in plain words
        codes = [w for w in (cc.get("why_rejected") or []) if str(w).split("(")[0] in SOP_CODES]
        if codes:
            sop = '<div class="mut cell">Rule checks failed: ' + esc("; ".join(why_plain(w, m["P"], True) for w in codes)) + "</div>"
    return (
        f'{esc(market_label(cc.get("type_key"), True) if seven else cc.get("type_key"))} @ {num(cc.get("odds"))}{_unbookable(cc)}'
        f'<div class="mut cell">p {pct(cc.get("p"))}, fair {pct(cc.get("fair"))}, edge {pts(cc.get("edge"))} pts, {g}/{a} {unit}, {o} against{esc(book_model_text(cc))}</div>'
        + sop
    )


def _nobet_label(code) -> str:
    """The plain sentence of a NO BET reason code, without its full stop (the code itself is not shown)."""
    return NO_BET_PLAIN.get(code, str(code)).rstrip(".")


def render_nobet(m: dict) -> str:
    P = m["P"]
    sv = bool(m.get("seven"))
    cen = nobet_census(m)
    # [§23] the seven-slip method has no Asian Handicap pivot, so RESTRICTED_NO_PIVOT is never a reason
    kp = "".join(_kpi(len(cen.get(k, [])), _prose(NO_BET_PLAIN[k])) for k in NO_BET_ORDER if not (sv and k == "RESTRICTED_NO_PIVOT"))
    analysed = [k for k in NO_BET_ORDER if k not in _PRE_ANALYSIS and not (sv and k == "RESTRICTED_NO_PIVOT")]
    heads: dict = {}
    detail_rows = []
    for k in analysed:
        for r in cen.get(k, []):
            nb = r.get("no_bet") or {}
            cc = nb.get("closest_candidate") or {}
            wr = cc.get("why_rejected") or []
            floor = bool(cc.get("reason_plain"))       # [2026-11-04] HFPTS coverage floor: the exact stage and its numbers
            if floor:
                first = cc.get("stage_plain") or cc["reason_plain"]
            else:
                first = why_plain(wr[0], P, sv) if wr else (nb.get("detail") or "no market could be scored")
            heads[first] = heads.get(first, 0) + 1
            why_cell = (esc("; ".join(cc.get("reasons_plain") or [cc["reason_plain"]])) if floor
                        else esc("; ".join(why_plain(w, P, sv) for w in wr)) or esc(nb.get("detail")))
            cell = _closest_cell(cc, m, r)
            if not cc and nb.get("detail"):            # no market at all: say why (e.g. every allowed market is outside the band)
                cell = f'<span class="mut cell">{esc(nb.get("detail"))}</span>'
            detail_rows.append(
                f'<tr><td>{_fx(r)}<div class="mut cell">{esc(r.get("league"))}</div></td>'
                f"<td>{esc(first[:1].upper() + first[1:] if floor else _nobet_label(k))}</td><td>{cell}</td>"
                f"<td>{why_cell}</td></tr>"
            )
    hrows = "".join(
        f'<tr><td>{esc(k)}</td><td class="n">{n}</td></tr>' for k, n in sorted(heads.items(), key=lambda kv: (-kv[1], kv[0]))
    )
    other = ""
    for k in _PRE_ANALYSIS:
        items = cen.get(k, [])
        if not items:
            continue
        li = "".join(
            f'<tr><td>{_fx(r)}</td><td>{esc(r.get("league"))}</td><td>{esc((r.get("no_bet") or {}).get("detail"))}</td></tr>'
            for r in items
        )
        other += (
            f"<details><summary><b>{esc(_nobet_label(k))}: {len(items)}</b></summary>"
            '<div class="tblwrap"><table><thead><tr><th>Match</th><th>League</th><th>Detail</th></tr></thead><tbody>'
            + li
            + "</tbody></table></div></details>"
        )
    extra = ""
    slate_nb = m["slate"].get("noBetFixtures")
    if isinstance(slate_nb, list) and slate_nb:
        known = set(m["by_event"])
        more = [x for x in slate_nb if isinstance(x, dict) and x.get("eventId") not in known]
        if more:
            extra = (
                f"<h3>More matches named in the slate: {len(more)}</h3>"
                '<div class="tblwrap"><table><thead><tr><th>Match</th><th>Reason</th></tr></thead><tbody>'
                + "".join(
                    f'<tr><td><span class="fr-fixture-name">{esc(x.get("home"))} v {esc(x.get("away"))}</span></td>'
                    f'<td>{esc(_nobet_label(x["reason"]) if x.get("reason") else (x.get("detail") or ""))}</td></tr>'
                    for x in more
                )
                + "</tbody></table></div>"
            )
    return (
        '<section class="panel" id="nobet"><h2>Matches with no selection</h2>'
        "<p>A match with no selection is a decision with a reason. This table counts the reasons.</p>"
        f'<div class="kpis">{kp}</div>'
        + (
            "<h3>The main reason why it failed</h3>"
            '<div class="tblwrap"><table><thead><tr><th>Reason</th><th class="n">Matches</th></tr></thead><tbody>'
            + hrows
            + "</tbody></table></div>"
            if hrows
            else ""
        )
        + (
            f"<details><summary><b>Analysed matches with no selection: {len(detail_rows)}</b></summary>"
            '<div class="tblwrap"><table><thead><tr><th>Match</th><th>Reason</th><th>Closest market</th><th>Why it failed</th></tr></thead><tbody>'
            + "".join(detail_rows)
            + "</tbody></table></div></details>"
            if detail_rows
            else ""
        )
        + other
        + extra
        + "</section>"
    )


def render_audit(m: dict) -> str:
    items = self_audit(m)
    m["_audit"] = items
    n_ok = sum(1 for i in items if i["ok"])
    banner = (
        f'<div class="banner good"><p>All {len(items)} checks pass.</p></div>'
        if n_ok == len(items)
        else f'<div class="banner bad"><p>{len(items) - n_ok} of {len(items)} checks fail. Do not use this board until the cause is found.</p></div>'
    )
    rows = "".join(
        f'<tr data-audit="{esc(i["id"])}"><td class="{"ok" if i["ok"] else "no"}">{"✓ pass" if i["ok"] else "✗ fail"}</td>'
        f'<td><b data-ste="prose">{esc(i["title"])}</b><div class="mut" data-ste="prose">{esc(i["why"])}</div></td><td>{esc(i["detail"])}</td></tr>'
        for i in items
    )
    return (
        '<section class="panel" id="audit"><h2>Self-audit</h2>'
        "<p>The report checks its own board against the rules. The engine computes each line from the data in this file.</p>"
        + banner
        + '<div class="tblwrap"><table class="stack plain"><thead><tr><th>Result</th><th>Check</th><th>Detail</th></tr></thead><tbody>'
        + rows
        + "</tbody></table></div></section>"
    )


def _web_stats_line(ws) -> str:
    """One plain line on the web evidence pass from `analyst.web_stats`; "" when absent or empty."""
    if not isinstance(ws, dict) or not ws:
        return ""
    g = lambda k: int(ws[k]) if _is_num(ws.get(k)) else 0  # noqa: E731
    not_reached = g("skipped_budget") + g("skipped_max")
    n = sum(g(k) for k in ("ok", "cached", "empty", "timeout", "error")) + not_reached
    of = f" of {n} fixtures"
    secs = f" ({ws['elapsed_s']:.0f}s)" if _is_num(ws.get("elapsed_s")) else ""
    return (
        f"<p>Web evidence: ok {g('ok')}, cached {g('cached')}, empty {g('empty')}, "
        f"timed out {g('timeout')}, not reached {not_reached}{of}{secs}.</p>"
    )


def render_verifier(m: dict) -> str:
    v = m["verify"]
    if not v:
        a = m.get("analyst") if isinstance(m.get("analyst"), dict) else {}
        if verifier_mode(m) and a.get("status") in ("on", "partial", "replay"):
            # The Sonnet review is the verifier on HFPTS boards; the old second-engine cross-check is switched off (D4).
            n, tot = a.get("reviewed"), a.get("shortlisted")
            refills = a.get("unreviewed_refills") or 0
            warn = ""
            if a.get("status") == "partial" or (_is_num(n) and _is_num(tot) and n < tot) or refills:
                left = len(a.get("unreviewed") or []) or refills
                warn = (f'<div class="banner warn"><p>Not every leg was reviewed by Sonnet: {esc(str(left))} shipped on the rule verdict alone'
                        + (f' ({esc(str(refills))} of them refilled after the last review pass)' if refills else "") + ".</p></div>")
            status_line = ""
            if a.get("status") == "partial":
                why = _analyst_reason_words(str(a.get("reason") or ""))
                if not why and _is_num(n) and _is_num(tot) and tot > n:
                    why = f"{int(tot - n)} of {int(tot)} legs not read"
                if why:
                    status_line = f"<p>Why the review is partial: {esc(why)}.</p>"
            return (
                '<section class="panel" id="verifier"><h2>Verifier</h2>' + warn +
                f'<p>Sonnet verifier: reviewed {esc(str(n))} of {esc(str(tot))} legs. '
                "The older second-engine cross-check is switched off for this board.</p>"
                + status_line + _web_stats_line(a.get("web_stats"))
                + "</section>"
            )
        return (
            '<section class="panel" id="verifier"><h2>Verifier</h2>'
            '<div class="banner warn"><p>The Verifier did not run for this board. Do not treat the selections as checked.</p></div>'
            "</section>"
        )
    s = v.get("summary") or {}
    ok = bool(v.get("all_checks_pass"))
    # [2026-10-22 owner audit] The banner must name the reason it is red, or it
    # contradicts its own KPI row: on the 2026-10-22 rebuild 37 of 37 selections
    # passed, nothing was dropped, and the only failing check was the release
    # level RANK_ORDER line — yet the page said "Not all checks pass. Read the
    # warnings below." while every verdict chip beside it read PASS.
    n_bad = sum(1 for p in (v.get("picks") or [])
                if isinstance(p, dict) and p.get("verdict") in ("DROP", "FAIL"))
    dropped = int(s.get("DROP") or 0) + int(s.get("FAIL") or 0) + n_bad
    if ok:
        banner = ('<div class="banner good"><p>All checks pass. The second engine agrees with each selection.</p></div>')
    elif dropped:
        banner = '<div class="banner bad"><p>Not all checks pass. Read the warnings below.</p></div>'
    else:
        banner = (
            '<div class="banner warn"><p>Not all checks pass. Each selection passed its own safety checks. '
            "1 rule for the whole board did not pass. Read it under warnings.</p></div>"
        )
    kp = "".join(
        _kpi(s.get(k, 0), lbl)
        for k, lbl in (
            ("total", "selections checked"),
            ("PASS", _badge("PASS")),
            ("DROP", _badge("DROP")),
            ("SAFETY_ONLY", "safety checks only"),
        )
    )
    alerts = v.get("alerts") or []
    al = (
        '<div class="tblwrap"><table><thead><tr><th>Warning</th></tr></thead><tbody>'
        + "".join(f"<tr><td>{esc(a)}</td></tr>" for a in alerts)
        + "</tbody></table></div>"
        if alerts
        else "<p>There are no warnings.</p>"
    )
    # [2026-10-22 owner audit] Labelled differences: the two engines agree on the
    # fixtures and disagree about which eligible market is best, or the same legs
    # in another order. Printed, and never counted as a failure.
    notes = v.get("notes") or []
    nt = (
        f"<h3>Notes</h3><p>We labelled each of these differences, and the board keeps its selection. "
        "The second engine gave a different answer that the rules allow.</p>"
        '<div class="tblwrap"><table><thead><tr><th>Note</th></tr></thead><tbody>'
        + "".join(f"<tr><td>{esc(a)}</td></tr>" for a in notes)
        + "</tbody></table></div>"
        if notes
        else ""
    )
    rows = []
    # [2026-10-22 owner audit] A verifier row for a row this page HID would name a market the
    # contract does not allow, and it would carry a PASS chip beside a selection the reader
    # cannot find anywhere else. The table keeps the page's own rows; the self-audit names
    # each hidden row, its market and the reason. On a clean board the hidden set is empty,
    # so nothing changes.
    hidden = {(h.get("event_id"), h.get("type_key")) for h in (m.get("hidden_not_allowed") or []) if isinstance(h, dict)}
    for p in v.get("picks") or []:
        if not isinstance(p, dict) or (p.get("eventId"), p.get("market")) in hidden:
            continue
        rec = m["by_event"].get(p.get("eventId")) or {}
        rows.append(
            f'<tr><td><span class="fr-fixture-name">{esc(rec.get("home"))} v {esc(rec.get("away"))}</span></td><td>{esc(p.get("market"))}</td>'
            f'<td>{_chip(p.get("verdict"), "good" if p.get("verdict") == "PASS" else "bad", data=True)}</td>'
            f'<td>{esc(", ".join(str(x) for x in (p.get("reasons") or [])))}</td></tr>'
        )
    return (
        '<section class="panel" id="verifier"><h2>Verifier</h2>'
        "<p>A second engine works out each selection again from the raw data. "
        "The 2 engines share no code. A pass means that the second engine found the same selection and all safety checks passed.</p>"
        + banner
        + f'<p class="mono cell">mode {esc(v.get("mode"))} · method {esc(v.get("METHOD_VERSION"))} · engine method {esc(v.get("engine_METHOD_VERSION"))}</p>'
        f'<div class="kpis">{kp}</div><h3>Warnings</h3>{al}'
        + nt
        + (
            "<details><summary><b>Verdict for each selection</b></summary>"
            '<div class="tblwrap"><table><thead><tr><th>Match</th><th>Market</th><th>Verdict</th><th>Reasons</th></tr></thead><tbody>'
            + "".join(rows)
            + "</tbody></table></div></details>"
            if rows
            else ""
        )
        + "</section>"
    )


_VERIFIER_GLOSSARY = (
    VERIFIER_NAME,
    "The Sonnet verifier is a second reader of the data. It looks at each leg of each slip. "
    "For each leg it says keep, modify or remove, and it states a reason. "
    "A remove verdict takes the leg out. A modify verdict moves the pick to another priced market of the same match. "
    "A downgrade lowers the leg in the Elite / Bankers slip only. The verifier never adds a leg, "
    "and it never overturns a hard remove of the rules.",
)


#: [v6 phase 2] Terms of the ladder-v1 slips. They replace the Elite / Bankers and review terms: no
#: LLM touches the ladder-v1 board, and there is no Elite slip.
_LADDER_GLOSSARY = (
    ("Top best 40", "The 40 legs with the highest chance of winning, 1 leg for each match. "
     "Top 3, Top 5, Top 10 and Top 20 are the first legs of the same list, each with its own code."),
    ("Pattern 40", "The 40 legs that the recent-match patterns support best, 1 leg for each match. It has its own Top 3, 5, 10 and 20 codes."),
    ("Theme slips", "Goals, BTTS/GG, Corners, Halves, Defence & Results, Morning and Evening each rank their own legs the same way. Each has Top 3, 5, 10 and 20 codes."),
    ("Multiscore", "The most likely score group of each match. The full list is shown only. Its Top 2, 3 and 5 codes are booked."),
    ("Lottery", "Up to 40 legs with a long total price. It is shown, and not booked by default."),
    ("3-odds", "3 to 5 legs whose total price is near 3.00."),
    ("Women's, youth & reserve", "Legs from women's, youth, reserve and thin-data matches. The bookmaker margin there is larger. It has Top 5 and Top 10 codes."),
    ("Price chance, data chance and blended chance", "The price chance is the bookmaker's price without its margin. "
     "The data chance is what the recent matches say for the same line. The blended chance mixes the two, with more weight on the data when there is more data."),
    ("Richness", "How much real data stands behind the data chance, from 0 (none) to 1 (full)."),
    ("Flags", "Signals that agree or disagree with a leg, each with its own number. A red flag is a signal far below the break-even rate of the line."),
    ("Refund chance", "Some markets give the stake back on an exact result, for example Over 2 when the match ends with 2 goals. "
     "The report shows this chance on its own line. The win chance does not include it."),
    ("SportyBet bonus", "SportyBet adds a bonus to a winning multi-bet with enough legs at 1.20 or more. The report shows the average return with and without it."),
    ("Evidence rule", "The rule that a leg needs before the Lottery and 3-odds slips can use it. Rule v6-interim-1 checks that the data is present, not that it agrees."),
)


def render_glossary(P: dict, eleven: bool = False, seven: bool = False, verifier: bool = False, ladder: bool = False) -> str:
    items = []
    rows = glossary(P, eleven, seven)
    if ladder:
        # [v6 phase 2] no Elite slip and no reviewer on a ladder-v1 board
        rows = tuple(
            (t, d) for t, d in rows
            if t not in ("Elite / Bankers", "Opus review") and "Elite" not in d and "downgrade" not in d.lower()
        ) + _LADDER_GLOSSARY
    for t, d in rows:
        if verifier and t == "Opus review":
            t, d = _VERIFIER_GLOSSARY
        # A definition with a blank line is one <dd> per paragraph, so a long
        # entry (the 9-check draw-risk screen) stays within the sentence limit
        # of each block. No explicit tags: the language gate classifies each
        # block on its own text, as it does for every other definition.
        dds = "".join(f"<dd>{_prose(part)}</dd>" for part in d.split("\n\n"))
        items.append(f"<dt>{_prose(t)}</dt>{dds}")
    return (
        '<section class="panel" id="glossary"><h2>Glossary</h2><dl class="gloss">'
        + "".join(items)
        + "</dl></section>"
    )


_TD = re.compile(r"<td\b([^>]*)>")


def _mark_cells(doc: str) -> str:
    """Give every table cell the `cell` class, so the language gate reads it as data."""

    def fix(mo):
        attrs = mo.group(1)
        if 'class="' in attrs:
            return "<td" + attrs.replace('class="', 'class="cell ', 1) + ">"
        return '<td class="cell"' + attrs + ">"

    return _TD.sub(fix, doc)


def render_shadow(m: dict) -> str:
    """§23.13 (WS9-F) the Shadow picks section: priced, stake-0 markets.

    Draws nothing when the engine wrote no shadow envelope. The table is by
    CONTRACT FAMILY (``cards``, ``cor_t_o``), the same key the promotion report
    groups on, so the reader sees one row per market, not one per line.

    [2026-10-21] A shadow envelope with ``total: 0`` (the engine DID consider
    shadow markets and priced none) still draws the section and states the
    absence, but no table: a header with an empty ``<tbody>`` is the shape the
    QC gate reads as "the data was not read" and exits 2 on — which deleted the
    canonical card for 2026-10-21. Stated absence, never an empty table."""
    if not has_shadow(m):
        return ""
    rows = shadow_market_rows(m)
    tot = shadow_totals(m)
    labels = slip_labels_of(tuple(THEMED_SLIPS), m.get("P") or {})
    body = []
    for r in rows:
        slips = ", ".join(str(labels.get(k, k)) for k in r["slips"]) or "—"
        body.append(
            f'<tr><td><span class="cell">{esc(r["market"])}</span></td>'
            f'<td>{esc(slips)}</td><td class="n">{esc(r["n"])}</td></tr>'
        )
    npick, nmkt = tot["total"], tot["markets"]
    totals = (f"There {'is' if npick == 1 else 'are'} {npick} "
              f"{'selection' if npick == 1 else 'selections'} in {nmkt} "
              f"{'market' if nmkt == 1 else 'markets'}.")
    table = ""
    if body:
        table = (
            '<div class="tblwrap"><table class="stack" id="shadow-table"><thead><tr>'
            '<th>Market</th><th>Slip</th><th class="n">Number</th></tr></thead><tbody>'
            + "".join(body)
            + "</tbody></table></div>"
        )
    return (
        '<section class="panel" id="shadow"><h2>Shadow picks</h2>'
        "<p>These are the shadow markets: each with a stake of 0, and not in a slip.</p>"
        f"<p>{esc(totals)}</p>"
        + table
        + "</section>"
    )


def render_audit_fixes(m: dict) -> str:
    """[2026-10-22 audit R1/R2/R4/R3] The four checks this board now applies,
    stated on the board itself: what the phi gate withdrew, the goal-model gap
    per fixture, the legs the diversity guard refused, and how much of the
    stake has no second check. A gate nobody can see is a gate nobody can
    audit — this panel is the receipt.
    """
    P = m["P"]
    cap_rows = []
    for rec in m.get("picks") or []:
        p = rec.get("pick") or {}
        if _is_num(p.get("edge_capped_from")):
            cap_rows.append(
                f'<tr><td>{_fx(rec)}</td><td>{esc(market_label(p.get("type_key"), m.get("seven", False)))}</td>'
                f'<td class="n">{pts(p.get("edge_capped_from"))}</td><td class="n">{pts(p.get("edge"))}</td>'
                f'<td>{esc(str(p.get("stat") or ""))}</td></tr>')
    cap_html = (
        '<div class="tblwrap"><table class="stack"><thead><tr><th>Match</th><th>Market</th>'
        '<th class=\"n\">Claimed edge</th><th class=\"n\">Counted edge</th><th>Market group</th></tr></thead><tbody>'
        + "".join(cap_rows) + "</tbody></table></div>" if cap_rows else
        "<p>No count market was above the limit.</p>")
    gap_rows = []
    # [2026-10-22 owner audit] This panel read `m["raw"]`, a key build_model
    # never sets, so the table was always empty and the page said "No xG total
    # was available" on a slate where 87 of 116 records carry a goalGap with an
    # xG total. It now reads the records — the only place the engine writes
    # `goalGap` — and computes the gap itself when the engine did not stamp
    # `xg_diff` (older method files predate that field).
    for rec in m.get("records") or []:
        g = (rec or {}).get("goalGap") or {}
        if not _is_num(g.get("directive")):
            continue
        if not _is_num(g.get("xg")):
            continue
        diff = g.get("xg_diff")
        if not _is_num(diff):
            diff = float(g["xg"]) - float(g["directive"])
        gap_rows.append(
            f'<tr><td>{_fx(rec)}</td><td class="n">{num(g.get("directive"))}</td>'
            f'<td class="n">{num(g.get("xg"))}</td>'
            f'<td class="n">{"%+.2f" % diff}</td></tr>')
    gap_html = (
        '<div class="tblwrap"><table class="stack"><thead><tr><th>Match</th>'
        '<th class="n">Our total goals</th><th class="n">Expected goals total</th><th class="n">Gap</th></tr></thead><tbody>'
        + "".join(gap_rows) + "</tbody></table></div>" if gap_rows else
        "<p>No xG total was available for these matches.</p>")
    div = []
    div_html = ""
    # R8: markets the contract cannot name never reach the board. Before this
    # rule one such selection cost the whole card (the contract validates the
    # slate as a unit), so the receipt names the count and the families.
    un = m.get("unmapped_dropped") or {}
    un_types = un.get("types") or {}
    under = m.get("under_leg_banned") or {}
    under_types = under.get("types") or {}
    if under_types:
        un_types = dict(un_types)
        for t, n in under_types.items():
            un_types[f"{t} (Under)"] = n
    def _sel(n: int) -> str:
        """'1 selection' / '2 selections' — the language gate rejects 'selection(s)'."""
        return f"{n} selection" if n == 1 else f"{n} selections"

    un_html = ("<ul>" + "".join(
        f'<li>{esc(t)} — {esc(_sel(int(n)))}</li>' for t, n in un_types.items()) + "</ul>"
        if un_types else "<p>Every selection carries a market name.</p>")
    # R3: how much of the money on the board has no independent check.
    money = [rec for rec in (m.get("picks") or []) if (rec.get("pick") or {}).get("tier")]
    unchecked = [rec for rec in money
                 if str(((m.get("verdicts") or {}).get(rec.get("eventId")) or {}).get("verdict") or "PASS") != "PASS"]
    share = (100.0 * len(unchecked) / len(money)) if money else 0.0
    return (
        '<section class="panel" id="audit-fixes"><h2>Board rules</h2>'
        '<p><b>Rule 1: a count market has no fitted spread.</b> The edge of that '
        'market stops at 20 points. The board marks that selection as supported and '
        'not strong. The table shows the claim and the counted edge.</p>'
        + cap_html
        + '<p><b>Rule 2: the board shows the goal gap.</b> The table gives 2 numbers '
        'for each match. One number is our total goals. The other number comes from xG. '
        'The board reports the gap and it does not change the model.</p>'
        + gap_html
        + f'<p><b>Rule 8: the board only shows markets with a name.</b> '
        f'The board removed {_sel(int(un.get("count") or 0))} for this reason. '
        f'The Under rule removed {int(under.get("count") or 0)} more. An Under '
        'selection never goes on the board. A market without a name has '
        'no label, no price band and no settlement rule. One such selection used '
        'to stop the whole card.</p>'
        + un_html
        + f'<p><b>Rule 3: the board counts the selections with no check.</b> '
        f'{len(unchecked)} of {len(money)} selections have no second check. The board '
        'cannot price these markets a second time. Each card shows a warning.</p>'
        "</section>"
    )


def render_page(m: dict) -> str:
    body = (
        render_header(m)
        + render_codes(m)
        + render_stakes(m)
        + render_summary(m)
        + render_shadow(m)
        + render_odds_profile(m)
        + render_cards(m)
        + render_calibration(m)
        + render_green_groups(m)
        + render_pivots(m)
        + render_nobet(m)
        + render_audit(m)
        + render_audit_fixes(m)
        + render_verifier(m)
        + (render_glossary(m["P"], m.get("eleven", False), m.get("seven", False), verifier_mode(m), ladder=True)
           if m.get("ladder")
           else render_glossary(m["P"], m.get("eleven", False), m.get("seven", False), verifier_mode(m)))
    )
    title = _page_title(m) if m.get("seven") else f"ORACLE Daily Picks ({m['board_count']}/{m['ceiling']}) {m['date']}"
    doc = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="oracle-renderer-version" content="{esc(RENDERER_VERSION)}">'
        f'<title>{esc(title)}</title><style>{CSS}</style></head><body><div class="wrap">'
        + _mark_cells(body)
        + f'<footer><p class="mono cell">renderer {esc(RENDERER_VERSION)} · method {esc(m["method"].get("METHOD_VERSION"))} · '
        f'{len(m["records"])} match records</p></footer>'
        f"</div><script>{JS}</script></body></html>"
    )
    return doc


# ───────────────────────────── entry point ────────────────────────────────

_PLACEHOLDERS = re.compile(r"\b(TBD|lorem|N/A|undefined|NaN|nan|None|null)\b")


def visible_text(doc: str) -> str:
    doc = re.sub(r"<(script|style|head)\b.*?</\1>", " ", doc, flags=re.S | re.I)
    return _html.unescape(re.sub(r"<[^>]+>", " ", doc))


def run(data: dict, date: str, src: str, out: str, opts: dict, repo_root=None):
    """Render a directive board. Returns the exit code, or None to fall back to legacy."""
    import hashlib

    method_path = find_sibling(f"method_{date}.json", src, opts.get("method"))
    method = _load_json(method_path) if method_path else None
    # a valid method file with `records: []` is a zero-fixture day: it renders a "no selection" board
    directive = bool(is_directive_slate(data) or opts.get("method"))
    if not isinstance(method, dict) or not isinstance(method.get("records"), list) or (not method["records"] and not directive):
        if directive:
            # a directive board drawn by the legacy renderer is a different, wrong report: stop instead
            import sys

            print(
                f"[render] ERROR: directive slate but no method records (method_{date}.json) found. "
                "Nothing was written. For a replay, pass --method PATH_TO_method_<date>.json.",
                file=sys.stderr,
            )
            return 2
        print(
            f"[render] no method records (method_{date}.json) found; "
            "using the legacy renderer."
        )
        return None
    verify_path = find_sibling(f"verify_{date}.json", src, opts.get("verify"))
    verify = _load_json(verify_path) if verify_path else None
    booking_path = opts.get("booking") or find_sibling(f"booking_{date}.json", src)
    booking = _load_json(booking_path) if booking_path else None

    P = load_params(os.path.join(repo_root, "contract", "method_params.json") if repo_root else None)
    model = build_model(data, method, verify, booking, P, date)
    stakes_path = find_stakes(date, src, opts.get("stakes"))
    stakes = _load_json(stakes_path) if stakes_path else None
    model["stakes"] = stakes if isinstance(stakes, dict) else None
    outcomes_path = opts.get("outcomes") or os.path.join(repo_root or _repo_root(), ".tmp", "learning", "outcomes.jsonl")
    model["outcomes"] = load_outcomes(outcomes_path)
    doc = render_page(model)

    # STE: tag every text node, then lint. The gate reports; it never blocks delivery.
    ste = {"errors": None, "warnings": None, "nodesLinted": None, "nodesUntagged": None, "byRule": {}, "skipped": None}
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        import sys

        for p in (here, _repo_root()):
            if p not in sys.path:
                sys.path.insert(0, p)
        from ste_tag import tag_document

        doc = tag_document(doc)
        from tools.ste_lint import lint_html

        rep = lint_html(doc)
        ste.update(
            errors=len(rep.errors),
            warnings=len(rep.warnings),
            nodesLinted=rep.nodes_linted,
            nodesUntagged=rep.nodes_untagged,
            byRule=rep.counts_by_rule(),
        )
        print(f"[ste] errors={ste['errors']} warnings={ste['warnings']} nodes={ste['nodesLinted']} untagged={ste['nodesUntagged']}")
    except Exception as exc:  # noqa: BLE001 - the language gate must never block delivery
        ste["skipped"] = f"{type(exc).__name__}: {exc}"
        print(f"[ste] skipped: {ste['skipped']}")

    # the language gate has run: the tags only served it, so they do not ship (23% of the page)
    doc = re.sub(r' data-ste="(?:prose|label|data|quote)"', "", doc)

    out_dir = os.path.dirname(out) or "."
    os.makedirs(out_dir, exist_ok=True)
    raw = doc.encode("utf-8")
    with open(out, "wb") as fh:
        fh.write(raw)

    n_picks = len(model["picks"])
    text = visible_text(doc)
    audit = model.get("_audit") or []
    def _negative_badge_contradiction(model: dict, ev_min: float = 0.0) -> bool:
        """WP-6.3: True only when a pick the gate EXPLICITLY tests carries the badge.

        A seven-slip file that omits ``ev_gate_applies`` is not a contradiction:
        the absent key means "not applicable", so the QC must not block the board.
        """
        return any(bool(_neg_badge((r.get("pick") or {}), ev_min))
                   for r in (model.get("picks") or [])
                   if isinstance(r, dict) and (r.get("pick") or {}).get("ev_gate_applies") is True)

    qc = {
        "date": date,
        "rendererVersion": RENDERER_VERSION,
        "artifact": os.path.basename(out),
        "artifactBytes": len(raw),
        "artifactSha256": hashlib.sha256(raw).hexdigest(),
        "assertions": {
            "pickRowsMatchPicks": doc.count('class="pick-row"') == n_picks,
            "pickCardsMatchPicks": doc.count('class="pick-card"') == n_picks,
            "codeRowsMatchSlips": doc.count("<tr data-slip=") == len(model["slip_order"]),
            "summaryHasEightColumns": len(re.findall(r"<th[^>]*data-sort=", doc)) == 8,
            "noPlaceholders": not _PLACEHOLDERS.search(text),
            "boardUnderCeiling": model["board_count"] <= model["ceiling"],
            "everyFixtureOnce": len({r["eventId"] for r in model["picks"]}) == n_picks,
            # a card or a table with a header and no rows means the data was not read
            "noEmptyTables": "<tbody></tbody>" not in doc,
            # the engine's own NO BET codes are shown as plain words, never as codes
            "noRawNoBetCodes": not any(c in text for c in NO_BET_ORDER),
            # a seven-slip pick passed the value gate, so no pick may carry the negative-value badge
            "noNegativeBadgeOnPassedPicks": (not model.get("seven"))
            or not _negative_badge_contradiction(model),
        },
        "informational": {
            "selfAuditAllPass": bool(audit) and all(i["ok"] for i in audit),
            "verifierRan": model["verify"] is not None,
            "verifierAllPass": bool((model["verify"] or {}).get("all_checks_pass")),
            "steErrors": ste["errors"],
        },
    }
    qc["qcPass"] = all(qc["assertions"].values())
    qc_path = os.path.join(out_dir, f"oracle-top39-qc-{date}.json")
    with open(qc_path, "w", encoding="utf-8") as fh:
        json.dump(qc, fh, indent=2)
    with open(os.path.join(out_dir, f"ste_{date}.json"), "w", encoding="utf-8") as fh:
        json.dump({"date": date, "report": out, **ste}, fh, indent=2)
    failed = [k for k, v in qc["assertions"].items() if not v]
    if failed:
        print(f"QC FAIL ({qc_path}): {', '.join(failed)}")
        return 2
    print(f"QC pass ({qc_path})")
    print(f"Wrote {out} ({len(raw):,} bytes / {len(raw) / 1024 / 1024:.1f} MB) - directive board, {n_picks} picks, renderer {RENDERER_VERSION}")
    return 0
