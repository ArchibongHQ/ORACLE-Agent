"""[2026-10-11 W7] Directive-mode (green-flag-first) boards -> settlement legs.

WHAT THIS IS
------------
`python -m tools.oracle_engine run` in directive mode writes `method_<date>.json`
beside `slate_<date>.json` (spec `docs/method/ORACLE_METHOD.md` §12). The old
settlement path (`settle_daily.collect_legs`) reads the *slate* board and cannot
see what makes a directive pick learnable: the green / opposing / applicable
source-family lists, the per-family probabilities, the fair price the edge is
measured against, the slate calibration and the de-bias offset. This module reads
the METHOD file and turns it into plain "leg specs" (dicts) that
`settle_daily.py` wraps into its own `Leg` objects, so there is exactly one
grader (`grading.py`) and one result reader and this module owns only the
translation.

THREE THINGS THAT ARE EASY TO GET WRONG (each has a test)
---------------------------------------------------------
1. **A Goals-slip leg is not always the fixture's board pick.** Spec §10.3 picks,
   per fixture, the best class-G candidate by `K_m`, which can be a different
   market from the fixture's board pick. Slip legs are therefore resolved from the
   envelope's `slips` lists by `(eventId, type_key)` against the pick FIRST and the
   record's `candidates` SECOND. A leg that resolves in neither makes the slip
   unsettled (a reason, never a guess).
2. **`match_result` does not say which side.** The contract type is shared by
   Home and Away (`match_result_draw` is the Draw). The grader speaks `home` /
   `away` / `draw`, so the side is read off the pick's own `side` text and an
   unreadable side is refused rather than defaulted to Home.
3. **An AH sign mismatch inverts a settlement.** When the pick carries its
   `ah {handicap, side}` it is cross-checked against what the grader parses out
   of the contract type; a disagreement is refused with a reason.

Pure functions only: no file or network access beyond `load_method`.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from tools.settlement import grading

#: [§18] The daily slips of METHOD_VERSION 2026-10-12.2 (the eleven plus CORNERS), in the order they are
#: reported. WP1 (2026-10-13.1, §18.6) adds the thirteenth slip BHU15_NO after CORNERS, in
#: `slips.kinds` order. A slate from before BHU15_NO simply has no such key.
ELEVEN_SLIP_KINDS: tuple[str, ...] = (
    "ELITE", "GOALS_RICH", "OVER15", "AH", "INSURANCE", "MORNING", "EVENING", "LONGSHOTS",
    "RANDOM", "GOALS_FAV", "DC12", "CORNERS", "BHU15_NO",
)
#: The five directive slips of the reference profile (spec §10).
LEGACY_SLIP_KINDS: tuple[str, ...] = ("BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL")
#: [§23, METHOD_VERSION 2026-10-15.1] The seven slips that replace the thirteen, in the owner's order. The keys are
#: fresh, so the settlement history of the older slips never mixes with these.
SEVEN_SLIP_KINDS: tuple[str, ...] = (
    "ELITE_BANKERS", "TOP39", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER", "MORNING_KO", "EVENING_KO",
)
#: Every directive slip this module knows, in the order they are reported (the eleven first, then the
#: reference five; the seven are keyed apart from both, so a file only ever holds one of the three sets).
METHOD_SLIP_KINDS: tuple[str, ...] = ELEVEN_SLIP_KINDS + LEGACY_SLIP_KINDS + SEVEN_SLIP_KINDS

#: Short names for the one-line caption.
SLIP_LABELS: dict[str, str] = {
    "ELITE": "Elite Gate",
    "GOALS_RICH": "Goals rich",
    "OVER15": "Over 1.5",
    "AH": "Asian Handicap",
    "INSURANCE": "Insurance",
    "MORNING": "Morning",
    "EVENING": "Evening",
    "LONGSHOTS": "Long shots",
    "RANDOM": "Random draw",
    "GOALS_FAV": "Goals favourites",
    "DC12": "Double Chance 12",
    "CORNERS": "Corners Only",
    "BHU15_NO": "Both Halves Under 1.5 No",
    "BANKERS": "Bankers",
    "GOALS": "Goals",
    "GOALRICH": "Goal-rich",
    "ACCA39": "39-acca",
    "FULL": "Full",
    # [§23] the seven slips
    "ELITE_BANKERS": "Elite / Bankers",
    "TOP39": "Top best 39",
    "BTTS_GG": "BTTS/GG",
    "GOALS_ONLY": "Goals",
    "CORNERS_OVER": "Corners",
    "MORNING_KO": "Morning kickoffs",
    "EVENING_KO": "Evening kickoffs",
}

#: The slip whose members ARE the delivered board (spec §10.5: 39 legs max).
BOARD_SLIP_KIND = "ACCA39"
#: [§23] In a seven-slip file the board IS the Top best 39 slip.
BOARD_SLIP_KIND_SEVEN = "TOP39"

TIERS: tuple[str, ...] = ("STRONG", "SUPPORTED")

#: The six data-source families whose votes the panel scores (spec §3).
SOURCE_FAMILIES: tuple[str, ...] = ("Season", "Recent5", "xG(real)", "H2H", "Table", "Context")


def load_method(path: Path) -> dict:
    with Path(path).open(encoding="utf-8") as fh:
        doc = json.load(fh)
    if not isinstance(doc, dict) or not isinstance(doc.get("records"), list):
        raise ValueError(f"{path}: not a method file (no `records` array)")
    return doc


def board_date(method: dict, path: Optional[Path] = None) -> Optional[str]:
    """The board date: `method_YYYY-MM-DD.json` file name first, else NOW's date."""
    if path is not None:
        stem = Path(path).stem
        tail = stem.rsplit("_", 1)[-1]
        if len(tail) == 10 and tail[4] == "-" and tail[7] == "-":
            return tail
    now = str(method.get("NOW") or "")
    return now[:10] if len(now) >= 10 else None


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def grading_type(
    contract_type: Any, side: Any = None, ah: Any = None
) -> tuple[Optional[str], Optional[str]]:
    """`(grader market type, None)` or `(None, reason)`.

    Everything except `match_result*` and the AH family already speaks the
    grader's vocabulary and passes straight through.
    """
    ct = str(contract_type or "").strip().lower()
    if not ct:
        return None, "pick carries no contract_market_type - nothing to grade"
    if ct == "match_result_draw":
        return "draw", None
    if ct == "match_result":
        s = str(side or "").strip().lower()
        if s in ("home", "1"):
            return "home", None
        if s in ("away", "2"):
            return "away", None
        return None, f"match_result with unreadable side {side!r} - refusing to guess Home/Away"
    if ct in ("home_either_half", "away_either_half"):
        # Spec §4.3: wins if the side outscores the opponent in EITHER half. The
        # legacy `*_either_half` grader ("led at HT or FT") mis-grades it - see
        # grading.WIN_EITHER_HALF_TYPES.
        return "weh_" + ct.split("_", 1)[0], None
    if ct.startswith("ah_") and isinstance(ah, dict):
        parsed = grading.parse_ah_line(ct)
        hc, sd = _num(ah.get("handicap")), str(ah.get("side") or "").lower()
        if parsed is None:
            return None, f"unparseable AH contract type {ct!r}"
        if hc is None or sd not in ("home", "away") or abs(parsed[0] - hc) > 1e-9 or parsed[1] != sd:
            return None, (
                f"AH sign/side mismatch: contract {ct!r} parses as {parsed[1]} {parsed[0]:+g} "
                f"but the pick says {sd} {hc} - refusing to grade"
            )
    return ct, None


def _compact_families(per_family: Any) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for name, v in (per_family or {}).items():
        if isinstance(v, dict):
            out[name] = {
                "p_raw": _num(v.get("p_raw")),
                "p_debiased": _num(v.get("p_debiased")),
                "vote": v.get("vote"),
            }
    return out


def _cal(record: dict, method: dict) -> dict:
    c = record.get("calibration") or method.get("calibration") or {}
    return {"H": _num(c.get("H")), "rho": _num(c.get("rho")), "S": _num(c.get("S"))}


def _n_green_groups(cand: dict, green: list) -> int:
    """[§17.4] Green evidence groups of a candidate (the `green_groups` list, else the `groups`
    map, else the green family list of a reference-profile file)."""
    gg = cand.get("green_groups")
    if isinstance(gg, list):
        return len(gg)
    groups = cand.get("groups")
    if isinstance(groups, dict) and groups:
        return sum(1 for v in groups.values() if v == "green")
    return len(green)


def record_candidates(rec: Optional[dict]) -> list[dict]:
    """Every priced row of a record: the pick, its `candidates`, and the CORNERS candidates, which the
    engine writes ONLY under `rec["corners"]["candidates"]` (tools/oracle_engine/corners_slip.py)."""
    if not isinstance(rec, dict):
        return []
    corners = rec.get("corners") if isinstance(rec.get("corners"), dict) else {}
    rows = [rec.get("pick"), *(rec.get("candidates") or []), *(corners.get("candidates") or [])]
    return [c for c in rows if isinstance(c, dict)]


def find_candidate(rec: Optional[dict], type_key: Any) -> Optional[dict]:
    """The record's pick | candidate | corners candidate whose `type_key` equals `type_key` (first match)."""
    return next((c for c in record_candidates(rec) if c.get("type_key") == type_key), None)


#: market_id prefix -> grader market-type stem. Corner candidates carry no `contract_market_type`;
#: the grader keys corner counts off `corners_[home_|away_]over_<line with _ for .>`.
_CORNER_STEMS = {"cor_t_o": "corners_over_", "cor_h_o": "corners_home_over_", "cor_a_o": "corners_away_over_"}


#: DC12 draw-risk screen checks (C1-C9). Settlement never re-derives them; it only
#: preserves the engine's stamp (for the panel) and grades the leg itself.
DC12_CHECKS: tuple[str, ...] = ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9")


def is_dc12_leg(cand: dict) -> bool:
    """True for a Double Chance Home-or-Away leg (contract `dc_12`)."""
    if not isinstance(cand, dict):
        return False
    if str(cand.get("contract_market_type") or "").strip().lower() == "dc_12":
        return True
    return str(cand.get("market_id") or "") == "dc_12" or str(cand.get("type_key") or "") == "Double Chance Home or Away"


def dc12_grade(home_goals: Any, away_goals: Any) -> Optional[str]:
    """Result letter of a `dc_12` leg from the score: a draw is a LOSS, never a push.

    `None` when either score is missing (missing is not zero). Unchanged by the C6-C9
    screen extension: the screen only decides membership, never the grade.
    """
    try:
        h, a = int(home_goals), int(away_goals)
    except (TypeError, ValueError):
        return None
    return "L" if h == a else "W"


def corner_market_type(cand: dict) -> Optional[str]:
    """`corners_over_8_5` / `corners_home_over_3_5` / `corners_away_over_4_5` for a CORNERS candidate
    (market_id `cor_t_o85` / `cor_h_o35` / `cor_a_o45`, line in `line`), else None. Only Overs exist."""
    mid = str(cand.get("market_id") or "")
    stem = next((v for k, v in _CORNER_STEMS.items() if mid.startswith(k)), None)
    ln = _num(cand.get("line"))
    if ln is None and stem is not None:
        # [§23] a candidate row of a seven-slip file carries no `line`: read it off the market id
        # (`cor_t_o95` -> 9.5, `cor_h_o35` -> 3.5, `cor_t_o125` -> 12.5; every corner line is a half line).
        digits = mid[len(next(k for k in _CORNER_STEMS if mid.startswith(k))):]
        if digits.isdigit() and len(digits) >= 2 and digits.endswith("5"):
            ln = int(digits) / 10
    if stem is None or ln is None:
        return None
    txt = f"{ln:g}" if ln != int(ln) else f"{int(ln)}.0"       # whole line -> `8_0` (the grader pushes it)
    return stem + txt.replace(".", "_")


def corner_subject(cand: Optional[dict]) -> Optional[str]:
    """`T` (match total), `H` (home team) or `A` (away team) for a corner candidate, read off its market id
    (`cor_t_o95` / `cor_h_o35` / `cor_a_o45`); None for any other market."""
    mid = str((cand or {}).get("market_id") or "")
    for pre, subj in (("cor_t_o", "T"), ("cor_h_o", "H"), ("cor_a_o", "A")):
        if mid.startswith(pre):
            return subj
    return None


def corner_lambda(record: Optional[dict], cand: Optional[dict]) -> Optional[float]:
    """The model's mean corner count for the subject of a corner leg, from the record's `corners.groups`
    (`{group: {lt, lh, la, w, ...}}`, written by `corners_slip.score_corners`): the weight-averaged
    `lt` (total), `lh` (home) or `la` (away) over the groups, the same weights that mix the group
    probabilities into the leg's `p_raw`. None when the record holds no corner groups or the candidate
    is not a corner leg."""
    subj = corner_subject(cand)
    corners = (record or {}).get("corners") if isinstance((record or {}).get("corners"), dict) else {}
    groups = corners.get("groups") if isinstance(corners.get("groups"), dict) else {}
    key = {"T": "lt", "H": "lh", "A": "la"}.get(subj)
    if key is None:
        return None
    num = den = 0.0
    for g in groups.values():
        if not isinstance(g, dict):
            continue
        lam, w = _num(g.get(key)), _num(g.get("w"))
        if lam is None:
            continue
        w = 1.0 if w is None else w
        num += w * lam
        den += w
    return num / den if den > 0 else None


def corner_actual(corners: Any, cand: Optional[dict]) -> Optional[float]:
    """The real corner count for the subject of a corner leg from the match's `(home, away)` corners:
    their sum (`T`), the home count (`H`) or the away count (`A`). None when the count or the leg's
    subject is unknown (missing is not zero)."""
    subj = corner_subject(cand)
    try:
        h, a = float(corners[0]), float(corners[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if subj is None or not (h == h and a == a):
        return None
    return h + a if subj == "T" else (h if subj == "H" else a)


def leg_spec(record: dict, cand: dict, tier: Optional[str], method: dict) -> dict:
    """One settleable leg from a record + (its pick | one of its candidates).

    A `dc_12` leg keeps its `dc12_screen` stamp in `row_extra` (for the panel's
    C1-C9 counts); its grade is unchanged (draw = loss, never a push).
    """
    ah = cand.get("ah") if isinstance(cand.get("ah"), dict) else None
    gtype, err = grading_type(cand.get("contract_market_type"), cand.get("side"), ah)
    if not cand.get("contract_market_type") and corner_market_type(cand):
        gtype, err = corner_market_type(cand), None
    pivot = cand.get("pivot") if isinstance(cand.get("pivot"), dict) else None
    green = list(cand.get("green") or [])
    cal = _cal(record, method)
    dq = record.get("dq") or {}
    labels = record.get("labels") or {}
    scr = cand.get("dc12_screen") if isinstance(cand.get("dc12_screen"), dict) else None
    extra = {
        "method_version": method.get("METHOD_VERSION") or record.get("method_version"),
        "tier": tier,
        "green": green,
        "n_green_groups": _n_green_groups(cand, green),
        "opposing": list(cand.get("opposing") or []),
        "applicable": list(cand.get("applicable") or []),
        "per_family": _compact_families(cand.get("per_family")),
        "p": _num(cand.get("p")),
        "p_raw": _num(cand.get("p_raw")),
        "fair": _num(cand.get("fair")),
        "fair_method": cand.get("fair_method"),
        "edge": _num(cand.get("edge")),
        "push": _num(cand.get("push")),
        "share": _num(cand.get("share")),
        "offset": _num(cand.get("offset")),
        "calibration": cal,
        "pivot": pivot,
        "type_key": cand.get("type_key"),
        "contract_market_type": cand.get("contract_market_type"),
        "dq_score": _num(dq.get("score")),
        "goal_rich": bool(labels.get("goal_rich")),
    }
    if scr is not None:
        # Preserve the C1-C9 stamp verbatim (panel counts it; settlement never recomputes it).
        extra["dc12_screen"] = {"checks": dict(scr.get("checks") or {}), "passed": bool(scr.get("passed")),
                                "score": scr.get("score")}
    return {
        "key": f"{record.get('eventId')}|{cand.get('type_key')}",
        "event_id": record.get("eventId"),
        "home": str(record.get("home") or ""),
        "away": str(record.get("away") or ""),
        "league": record.get("league"),
        "kickoff_utc": record.get("kickoff_utc"),
        "market": str(cand.get("type_key") or ""),
        "market_type": gtype or str(cand.get("contract_market_type") or ""),
        "grade_error": err,
        "odds": _num(cand.get("odds")),
        "p": _num(cand.get("p")),
        "fair": _num(cand.get("fair")),
        "ev": _num(cand.get("ev")),
        "corr": len(green),
        "line": _num(ah.get("handicap")) if ah else None,
        "pivoted_from": (str(pivot.get("from_type_key")) if pivot and pivot.get("from_type_key") else None),
        "row_extra": extra,
    }


def _booked_tickets(booking: Any) -> dict[str, dict]:
    """`{KIND: {code, legs: [leg dict], total_odds}}` from a `booking_<date>.json`.

    Accepts the producer's shape (`packages/runtime/src/top39Pipeline.ts`
    `directiveBookingArtifact`: `tickets: [{kind, code, totalOdds, legs: [{eventId, bookAs, odds,
    ...}]}]` plus `codes: {KIND: {code, ...}}`), the older `{codes: {KIND: code}, slips: {KIND: {code,
    legs, dropped}}}` shape, and a flat top-level `legs` list carrying `slip`. A kind with no code is
    returned with `code: None` (nothing was bet)."""
    out: dict[str, dict] = {}
    if not isinstance(booking, dict):
        return out

    def code_of(v: Any) -> Optional[str]:
        if isinstance(v, dict):
            v = v.get("code")
        return str(v) if isinstance(v, (str, int)) and str(v).strip() else None

    codes = booking.get("codes") if isinstance(booking.get("codes"), dict) else {}
    for t in booking.get("tickets") or []:
        if isinstance(t, dict) and t.get("kind"):
            out[str(t["kind"])] = {
                "code": code_of(t), "legs": [x for x in t.get("legs") or [] if isinstance(x, dict)],
                "total_odds": _num(t.get("totalOdds")),
            }
    sl = booking.get("slips") if isinstance(booking.get("slips"), dict) else {}
    for kind, t in sl.items():
        if kind in out or not isinstance(t, dict):
            continue
        out[str(kind)] = {
            "code": code_of(t) or code_of(codes.get(kind)),
            "legs": [x for x in t.get("legs") or [] if isinstance(x, dict)],
            "total_odds": _num(t.get("totalOdds")),
        }
    flat = [x for x in booking.get("legs") or [] if isinstance(x, dict)]
    for kind, c in codes.items():
        if kind in out:
            continue
        out[str(kind)] = {
            "code": code_of(c),
            "legs": [x for x in flat if x.get("slip") == kind],
            "total_odds": _num(c.get("totalOdds")) if isinstance(c, dict) else None,
        }
    return out


def _booked_type_key(leg: dict, rec: Optional[dict], prefer: Any = ()) -> Optional[str]:
    """The method `type_key` of a booked leg. The producer (top39Pipeline `directiveBookingArtifact`)
    writes `typeKey` (null when unknown); `type_key` is the older spelling. Failing both, the record's
    pick / candidate / CORNERS candidate whose `book_as` equals the leg's `bookAs` (market_name,
    specifier, selection_desc); when several rows match, one of the `prefer` type_keys (the method's own
    slip entries for that event) wins, then the pick, then the first."""
    for k in ("typeKey", "type_key"):
        if leg.get(k):
            return str(leg[k])
    ba = leg.get("bookAs") or leg.get("book_as")
    if not isinstance(ba, dict) or rec is None:
        return None
    want = (ba.get("market_name"), str(ba.get("specifier") or ""), ba.get("selection_desc"))
    hits = []
    for c in record_candidates(rec):
        b = c.get("book_as")
        if isinstance(b, dict) and (
            b.get("market_name"), str(b.get("specifier") or ""), b.get("selection_desc")
        ) == want and c.get("type_key"):
            hits.append(c)
    if not hits:
        return None
    pref = set(prefer or ())
    for c in hits:
        if c["type_key"] in pref:
            return c["type_key"]
    pick = rec.get("pick")
    for c in hits:
        if c is pick:
            return c["type_key"]
    return hits[0]["type_key"]


def collect_method_legs(method: dict, booking: Any = None) -> tuple[list[dict], list[dict]]:
    """`(leg specs, slips)` for the whole directive board and all slips.

    Specs: every PICK record's pick (the delivered picks) plus any slip leg that is
    NOT a pick (a Goals-slip alternative market), each exactly once. `slips`:
    `[{kind, label, legs: [spec keys], dropped, combined_odds, known_kind}]` in
    `METHOD_SLIP_KINDS` order, unknown kinds after.
    """
    records = {r.get("eventId"): r for r in method.get("records") or [] if isinstance(r, dict)}
    envelope = method.get("slips") if isinstance(method.get("slips"), dict) else {}

    specs: dict[str, dict] = {}
    order: list[str] = []
    for r in records.values():
        pick = r.get("pick")
        if r.get("status") == "NO_BET" or not isinstance(pick, dict):
            continue
        s = leg_spec(r, pick, pick.get("tier"), method)
        s["row_extra"]["is_pick"] = True
        specs[s["key"]] = s
        order.append(s["key"])

    # Board = the ACCA39 members; with no ACCA39 in the file, every pick is "board".
    # [§18] An eleven-slip file has no ACCA39 slip: its delivered board is `method["board"]`.
    if BOARD_SLIP_KIND_SEVEN in envelope:                  # [§23] a seven-slip file: the board is TOP39
        acca = envelope.get(BOARD_SLIP_KIND_SEVEN)
    else:
        acca = envelope.get(BOARD_SLIP_KIND) if BOARD_SLIP_KIND in envelope else method.get("board")
    board_keys = (
        {f"{e.get('eventId')}|{e.get('type_key')}" for e in acca if isinstance(e, dict)}
        if isinstance(acca, list)
        else set(order)
    )

    slips: list[dict] = []
    kinds = [k for k in METHOD_SLIP_KINDS if k in envelope] + [
        k for k in envelope if k not in METHOD_SLIP_KINDS
    ]
    membership: dict[str, list[str]] = {}
    tickets = _booked_tickets(booking)
    for kind in kinds:
        members: list[str] = []
        dropped = 0
        odds_product: Optional[float] = 1.0
        # Settle what was ACTUALLY BET: booking drops/refills legs after the method cut the slip, so the
        # booked ticket (when it has a code and legs) replaces the method's pre-booking membership.
        tk = tickets.get(kind)
        booked = bool(tk and tk["code"] and tk["legs"])
        method_keys = [f"{e.get('eventId')}|{e.get('type_key')}" for e in envelope.get(kind) or []
                       if isinstance(e, dict)]
        leg_odds_override: dict[str, float] = {}
        if booked:
            entries = []
            for bl in tk["legs"]:
                eid = bl.get("eventId")
                pref = {e.get("type_key") for e in envelope.get(kind) or []
                        if isinstance(e, dict) and e.get("eventId") == eid}
                entries.append({"eventId": eid, "type_key": _booked_type_key(bl, records.get(eid), pref),
                                "tier": bl.get("tier"), "odds": _num(bl.get("odds"))})
        else:
            entries = envelope.get(kind) or []
        for e in entries:
            if not isinstance(e, dict):
                continue
            key = f"{e.get('eventId')}|{e.get('type_key')}"
            rec = records.get(e.get("eventId"))
            if key not in specs:
                cand = None
                if rec is not None:
                    cand = find_candidate(rec, e.get("type_key"))
                if cand is not None:
                    s = leg_spec(rec, cand, e.get("tier"), method)
                else:
                    s = {
                        "key": key, "event_id": e.get("eventId"), "home": "", "away": "",
                        "league": None, "kickoff_utc": None, "market": str(e.get("type_key") or ""),
                        "market_type": "", "odds": _num(e.get("odds")), "p": None, "fair": None,
                        "ev": None, "corr": 0, "line": None, "pivoted_from": None,
                        "grade_error": (
                            f"slip leg {key!r} is in neither the record's pick nor its candidates"
                        ),
                        "row_extra": {"method_version": method.get("METHOD_VERSION"),
                                      "tier": e.get("tier")},
                    }
                s["row_extra"]["is_pick"] = False     # a slip-only alternative: never a delivered single
                specs[key] = s
                order.append(key)
            # Spec §10.7.5: a leg dropped at booking is dropped from THAT slip only.
            drops = (((rec or {}).get("pick") or {}).get("booking") or {}).get("dropped_from") or []
            if not booked and any(isinstance(d, dict) and d.get("slip") == kind for d in drops):
                dropped += 1
                continue
            members.append(key)
            if booked and _num(e.get("odds")):
                leg_odds_override[key] = _num(e.get("odds"))
            leg_odds = leg_odds_override.get(key) or specs[key].get("odds")
            odds_product = None if (odds_product is None or leg_odds is None) else odds_product * leg_odds
            membership.setdefault(key, []).append(kind)
        if booked:
            dropped = len([k for k in method_keys if k not in members])
        entry = {
            "kind": kind,
            "label": SLIP_LABELS.get(kind, kind),
            "legs": members,
            "dropped": dropped,
            "combined_odds": round(odds_product, 4) if (odds_product is not None and members) else None,
            "known_kind": kind in METHOD_SLIP_KINDS,
            "booked": booked,
        }
        if booked:
            entry["booking_code"] = tk["code"]
            entry["leg_odds"] = leg_odds_override
        slips.append(entry)

    out: list[dict] = []
    for key in order:
        s = specs[key]
        s["slips"] = [k for k in kinds if k in membership.get(key, [])]
        s["on_board"] = key in board_keys
        s["row_extra"]["slips"] = list(s["slips"])
        out.append(s)
    return out, slips
