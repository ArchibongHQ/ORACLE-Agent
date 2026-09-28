"""TALLY_SLOTS mirror — the bridge that makes the independent audit's
corroboration count COMMENSURABLE with the engine's tally.

WHY THIS FILE EXISTS
--------------------
Before E2 (2026-09-27) the engine's `goalsOver` registry had 8 slots, and the
independent audit counted 6 corroboration sources of which three — recent-MD
hit-rate, SOT volume, venue-split goals — had NO slot. The audit could therefore
publish "6/6 sources" on a pick whose engine tally admitted at most 4, and the
two counters — both answering "how much independent data agrees?" — could never
be reconciled. That is a definitional gap, not a rounding difference.

E2 added the missing slots (`G9/G9b`, `G10`, `G11`, `U5`, `N5`, `T5`) in
`packages/engine/src/marketsV3/marketTally.ts`. This module mirrors that registry
verbatim and maps each audit signal onto its slot id, so:

  * `metSlots / totalSlots` is the SAME arithmetic the engine performs, and
  * audit signals with no engine slot are reported as `slot-registry:UNMAPPED`
    findings rather than silently dropped or silently miscounted.

The mirror is pinned by `test_audit.py::test_slot_registry_matches_engine`,
which parses `marketTally.ts` and fails if this file and the engine drift apart.
That test is the whole point: a mirror that can drift is worse than no mirror.

INDEPENDENCE NOTE
-----------------
This is a READ-ONLY mirror of a registry definition (slot ids and their
groupings). It contains no pricing logic, no probability maths and no thresholds
from the engine — the audit still derives every number itself. Mirroring the
registry is what makes comparison possible; mirroring the MODEL would make the
audit a tautology, and we deliberately do not do that.
"""
from __future__ import annotations

# ---------------------------------------------------------------------------
# THE REGISTRY — verbatim mirror of `TALLY_SLOTS` in marketTally.ts.
# Each inner list is ONE slot; variants of one piece of evidence share a slot so
# they cannot inflate a published ratio. Do not "tidy" these groupings: the
# engine's denominator is computed from them, and test_audit.py pins the match.
# ---------------------------------------------------------------------------
TALLY_SLOTS: dict[str, list[list[str]]] = {
    "goalsOver": [
        ["G1-season-mu"],
        ["G2-lambda-mu"],
        ["G3-ou25", "G3b-ou25"],
        ["G4-ou15"],
        ["G5-ou35"],
        ["G6-xg-mu"],
        ["G7-h2h-overs"],
        ["G8-pattern"],
        ["G9-md-o15", "G9b-md-o25"],
        ["G10-sot-volume"],
        ["G11-venue-goals"],
    ],
    "goalsUnder": [
        ["U1-ou25-low"],
        ["U2-fts"],
        ["U3-lambda-mu"],
        ["U4-xg-mu"],
        ["U5-md-u25"],
    ],
    "bttsYes": [["B1-btts"], ["B2-fts-low"], ["B3-two-condition"], ["B4-xgf"]],
    "bttsNo": [
        ["N1-cs"],
        ["N2-fts"],
        ["N3-two-condition"],
        ["N4-lambda-mu"],
        ["N5-ou25-low"],
    ],
    "homeWin": [
        ["D1-streak"],
        ["D2-last5"],
        ["D3-xgd"],
        ["D4-venue-dom"],
        ["D5-lambda-dom"],
        ["D6-pattern"],
    ],
    "awayWin": [
        ["D1-streak"],
        ["D2-last5"],
        ["D3-xgd"],
        ["D4-venue-dom"],
        ["D5-lambda-dom"],
        ["D6-pattern"],
    ],
    "homeTeamOver": [
        ["T1-home-scored"],
        ["T2-home-lambda"],
        ["T3-home-xgf"],
        ["T4-away-concede"],
        ["T5-recent-scored"],
    ],
    "awayTeamOver": [
        ["T1-away-scored"],
        ["T2-away-lambda"],
        ["T3-away-xgf"],
        ["T4-home-concede"],
        ["T5-recent-scored"],
    ],
    "cornersOver": [["C1-proj-total"], ["C2-both-sides", "C2b-for-only"], ["C3-shot-volume"]],
    "cornersUnder": [["CU1-proj-total"], ["CU2-both-sides"]],
    "cardsOver": [["K1-cards-avg"]],
    "shotsOver": [["S1-sot-total"]],
    "halfShare": [["H1-share"]],
    "halfVerdict": [["H2-share"]],
    "lineOver": [["LX-line-over"]],
    "lineUnder": [["LX-line-under"]],
}

# Slot id -> its own slot index within the family (1-based denominator position).
SLOT_INDEX: dict[str, dict[str, int]] = {
    fam: {sid: i + 1 for i, slot in enumerate(slots) for sid in slot}
    for fam, slots in TALLY_SLOTS.items()
}


def slot_count(family: str) -> int:
    """Slots examined for a family. Unknown family = 0 — never invents a
    denominator for a market the registry does not define."""
    return len(TALLY_SLOTS.get(family, []))


# ---------------------------------------------------------------------------
# AUDIT FAMILY  ->  REGISTRY FAMILY
# The audit's own family label ("TOTAL GOALS OVER 2.5", "TEAM HOME 1H OVER 1.5",
# …) names what was priced; the registry key names which SLOT SET the engine
# tallies it against. Only families whose slots read the SAME full-match
# evidence are mapped.
#
# Deliberately UNMAPPED (returns None, and the runner reports it):
#   · HALF-SCOPED markets (any "1H"/"2H" label). The registry's half sides are
#     single-slot share readings (`halfShare`/`halfVerdict`), and CONTEXT_SIGNALS
#     already declares those shares non-evidence. Mapping "FH Over 0.5" onto
#     `goalsOver` would claim an 11-slot denominator for a bet the engine never
#     tallies at that granularity, and mapping it onto `halfShare` would let any
#     one signal read "1 of 1" — a ratio that flatters a group rather than
#     informing it.
#   · Draw / DNB / double-chance / combo / clean-sheet / multigoal families: the
#     registry defines no slot set for them at all.
# An UNMAPPED candidate is never silently counted as agreement — the residue is
# reported, which is the honest measure of where the audit's evidence set
# exceeds the engine's registry.
# ---------------------------------------------------------------------------
def registry_family(family_label: str | None) -> str | None:
    """Registry (`TALLY_SLOTS`) key for an audit family label, or None."""
    low = (family_label or "").strip().lower()
    if not low:
        return None
    if "1h" in low or "2h" in low:        # half-scoped — see the note above
        return None
    if low.startswith("total goals over"):
        return "goalsOver"
    if low.startswith("total goals under"):
        return "goalsUnder"
    if low.startswith("btts yes"):
        return "bttsYes"
    if low.startswith("btts no"):
        return "bttsNo"
    # 1X2 must be an EXACT label match. Every other "home/away win" label the
    # audit emits is a harder bet than a straight win — "HOME WIN BOTH HALVES",
    # "HOME WIN EITHER HALF", "HOME WIN TO NIL", and "RESULT HOME/AWAY" (a
    # double chance) — and seating any of those on `homeWin`'s six D-slots would
    # credit them with evidence the engine gathered for a different market.
    if low == "result home":
        return "homeWin"
    if low == "result away":
        return "awayWin"
    if low.startswith("team home") and "over" in low:
        return "homeTeamOver"
    if low.startswith("team away") and "over" in low:
        return "awayTeamOver"
    if low.startswith("corners over"):
        return "cornersOver"
    if low.startswith("corners under"):
        return "cornersUnder"
    if low == "cards":
        return "cardsOver"
    return None


# ---------------------------------------------------------------------------
# AUDIT SIGNAL  ->  ENGINE SLOT
# Substring rules, evaluated in order, so they survive f-string interpolation
# (e.g. "H2H total goals avg (n=5)"). A signal that matches no rule is
# UNMAPPED and is REPORTED — never silently dropped and never silently counted
# as if the engine had a slot for it. That residue is the honest measure of how
# far the audit's own evidence set exceeds the engine's registry.
# ---------------------------------------------------------------------------
_AUDIT_TO_SLOT: list[tuple[str, str]] = [
    # --- goals over/under -------------------------------------------------
    ("venue-split goals scored", "G11-venue-goals"),
    ("venue-split goals conceded", "G11-venue-goals"),
    ("xG for/against total", "G6-xg-mu"),
    ("season O2.5 hit-rate", "G3-ou25"),
    ("recent scoreline O2.5 rate", "G9b-md-o25"),
    ("H2H total goals avg", "G7-h2h-overs"),
    ("standings goals-for per game", "G1-season-mu"),
    ("season goals block avg total", "G1-season-mu"),
    ("season shot volume", "G10-sot-volume"),
    # --- halves -----------------------------------------------------------
    ("season 1H goals avg", "H1-share"),
    ("season 1H over-0.5 hit-rate", "H1-share"),
    ("season 1H over-1.5 hit-rate", "H1-share"),
    ("recent 1H over-0.5 rate", "H1-share"),
    ("recent 1H over-1.5 rate", "H1-share"),
    ("recent 2H over-0.5 rate", "H2-share"),
    # --- BTTS -------------------------------------------------------------
    ("season BTTS rate", "B1-btts"),
    ("recent scoreline BTTS rate", "B1-btts"),
    ("season failed-to-score rate", "N2-fts"),
    ("season clean-sheet rate", "N1-cs"),
    ("min(season goals scored avg)", "B3-two-condition"),
    ("min(xG for)", "B4-xgf"),
    # --- team totals ------------------------------------------------------
    ("season goals scored avg", "T1-home-scored"),
    ("season goals conceded avg", "T4-away-concede"),
    # --- corners / cards --------------------------------------------------
    ("recentCorners total", "C1-proj-total"),
    ("season corners_avg total", "C1-proj-total"),
    ("recentCornersAgainst total", "C2-both-sides"),
    ("disciplinary total yellows avg", "K1-cards-avg"),
    ("disciplinary total reds avg", "K1-cards-avg"),
]

# Signals that are deliberately CONTEXT, not evidence: they restate the model's
# own λ or an intermediate. Counting them as corroboration would be circular —
# they are excluded from the ratio and declared here so the exclusion is
# explicit and reviewable rather than accidental.
CONTEXT_SIGNALS: tuple[str, ...] = (
    "(context)",
    "ensemble lambda",
    "model corner lambda",
    "model cards lambda",
    "model 1H lambda total",
    "model 2H lambda total",
    "model 1H share of expected goals",
    "rest days",
    "squad availability index",
    "total_avg cards",
)


def is_context_signal(label: str) -> bool:
    """True when the label is the audit's own restatement of its model — a λ, a
    share, a derived intermediate — rather than independent evidence. Counting
    those as corroboration would be circular: the audit would be confirming
    itself with its own output.

    [BUGFIX 2026-09-27] The markers are compared CASE-INSENSITIVELY. The haystack
    was lowercased but the markers were not, so every marker containing an
    uppercase letter could never match: `model 1H lambda total`,
    `model 2H lambda total` and `model 1H share of expected goals` were silently
    dead, and those three signals — the audit's own half-λs — were therefore
    counted as independent EVIDENCE. That is exactly the circularity this
    function exists to prevent, and it was invisible: nothing errored, the
    corroboration count simply inflated.
    """
    low = (label or "").lower()
    return any(marker.lower() in low for marker in CONTEXT_SIGNALS)


def slot_for_label(label: str) -> str | None:
    """Engine slot id for an audit signal label, or None when UNMAPPED."""
    if is_context_signal(label):
        return None
    low = (label or "").lower()
    for needle, sid in _AUDIT_TO_SLOT:
        if needle.lower() in low:
            return sid
    return None


def slot_ratio(signals: list[dict], family: str) -> dict:
    """Reduce an audit signal list to the engine's slot arithmetic.

    Returns the engine-shaped view — `metSlots` of `totalSlots` — beside the
    audit's own raw ratio, plus the mapped / unmapped / context split. The
    engine's slot set is the DENOMINATOR (a slot with no scraped data still
    counts as examined), so a thin fixture reads "0 of 11" — honest — rather
    than "0 of 0".

    Three separate residues, never one lump:
      * `unmapped` — evidence the audit counted that the engine's registry has
        no slot for. This is the honest measure of how far the audit's evidence
        set exceeds the engine's, and it is what a registry gap looks like.
      * `context`  — signals the audit itself declares non-evidence (CONTEXT_SIGNALS).
        Excluded from the ratio on purpose, and NOT filed as unmapped evidence,
        because "no slot exists" and "this was never evidence" are different
        findings and lumping them would misreport both.
      * a signal mapped to an id this FAMILY does not define is a real finding
        too: the audit is counting evidence the engine's registry cannot seat.
    """
    slots = TALLY_SLOTS.get(family, [])
    met: set[int] = set()
    mapped: list[dict] = []
    unmapped: list[dict] = []
    context: list[dict] = []
    for s in signals or []:
        label = s.get("label") or ""
        if is_context_signal(label):
            context.append({"label": label, "value": s.get("value")})
            continue
        sid = slot_for_label(label)
        if sid is None:
            if s.get("supports") is not None:
                unmapped.append({"label": label, "value": s.get("value")})
            continue
        idx = SLOT_INDEX.get(family, {}).get(sid)
        if idx is None:
            # Mapped to an id this family does not define → a real finding:
            # the audit is counting evidence the engine's registry cannot seat.
            unmapped.append({"label": label, "value": s.get("value"), "slot": sid})
            continue
        mapped.append({"label": label, "value": s.get("value"),
                       "slot": sid, "supports": s.get("supports")})
        if s.get("supports") is True:
            met.add(idx)
    applicable = [s for s in signals or [] if s.get("supports") is not None]
    supported = [s for s in applicable if s.get("supports")]
    return {
        "family": family,
        "metSlots": len(met),
        "totalSlots": len(slots),
        "rawSupported": len(supported),
        "rawApplicable": len(applicable),
        "unmapped": unmapped,
        "context": context,
    }
