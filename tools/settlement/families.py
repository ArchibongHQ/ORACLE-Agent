"""[2026-10-02 C2/C4] The canonical market-family map — ONE derivation, every consumer.

WHY THIS MODULE EXISTS
----------------------
Plan §5 C2 asks for a claimed-vs-realised hit-rate table "per family"; C4 asks
for a "DC-family share" alert; C3 gates a Selection-v3 parameter change on "its
family". All three need the same partition of `marketType` strings, and the
plan does not name one. Without a single canonical map, the calibration panel
would bucket `sh_dc_1x` as "half", the DC-share alert would bucket it as
"double chance", and the promotion gate would count the same rows under two
different names — three numbers on one day that cannot be reconciled, and a
threshold promoted against whichever number happened to be smallest.

So the map lives here, in the settlement package, because the ledger is where a
family label has to be durable: `settle_daily.py` STAMPS `family` onto every row
it writes, and both `calibrationPanel.ts` (C2) and `pipelineAlerts.ts` (C4)
consume that stamped label. The TypeScript mirror in
`packages/runtime/src/calibrationPanel.ts` exists only for rows that predate the
stamp, and `tools/test_settle_daily.py` pins both against this table.

THE FAMILY SET — and why each member is here
-------------------------------------------
`dc`          Double Chance, full time AND half time. `sh_dc_*` is a DC leg; the
              DC-Only slip excludes it (owner ruling OD-2) but it is still the
              same football claim, and the C4 DC-share alert must count it or the
              board's DC share reads low exactly when 2H-DC floods.
`dnb`         Draw No Bet — a push-capable two-way market, never a totals line.
`ah`          Asian Handicap, every rung (whole / half / quarter, ±). Includes
              the R4 Under→AH pivots, which are `ah_*` legs.
`btts`        Both Teams To Score, either direction.
`totals`      Every goals-count market: `over*` / `under*`, team totals
              (`team_{home,away}_{over,under}*`) and the disjunctive
              `home_or_over25` / `away_or_over25` expressions.
`half`        Both-Halves products (`bh_*`) plus any half-scoped market with no
              other family: "under 1.5 in BOTH halves" has no full-time analogue,
              so the half-scope is what defines the family. NOTE that a
              half-scoped TOTALS line (`sh_over05`) is family `totals`, not
              `half` — see the branch note in `family_of`.
`corners`     Corner markets (total, per-team, over/under).
`sot`         Shots-on-target markets.
`goal-bounds` `gb_*` — "Goal Bounds - n within [lo, hi]". Named so it can never
              be confused with `totals`: a GB leg is graded on ONE side's goal
              count inside a band, not on the match total against a line.
`match`       1X2 (`home` / `away` / `draw`).
`other`       Anything unrecognised. It is a REAL bucket, not a fallback that
              silently swallows rows: `family_census` publishes the count of rows
              that landed here so an unmapped market type is visible instead of
              being quietly averaged into a family whose numbers it has nothing
              to do with.

ORDER IS PART OF THE CONTRACT
-----------------------------
The tests below are as important as the map: `corners_over_8_5` starts with
`corners`, `sot_over_4_5` contains `sot`, `gb_away_1_3` starts with `gb_`, and
`sh_dc_1x` must reach the `dc` branch BEFORE the half branch ever sees it.
Reordering these branches silently moves rows between families, which is the
failure this module exists to make impossible.
"""
from __future__ import annotations

#: Every family the ledger can carry. `other` is a real bucket (see header).
FAMILIES: tuple[str, ...] = (
    "dc",
    "dnb",
    "ah",
    "btts",
    "totals",
    "half",
    "corners",
    "sot",
    "goal-bounds",
    "match",
    "other",
)

#: Families that count as "Double Chance" for C4's DC-share alert. Full time and
#: both halves — the split is reported, never collapsed silently.
DC_FAMILY = "dc"

#: Families whose grading needs a score only (no corner / SOT / HT count).
SCORE_ONLY_FAMILIES: frozenset[str] = frozenset(
    {"dc", "dnb", "ah", "btts", "totals", "half", "goal-bounds", "match"}
)


def _base(market_type: str) -> str:
    """Strip the half-scope prefix so `sh_dc_1x` and `fh_over05` are classified
    on the market they actually express, then judged separately as half-scoped."""
    mt = (market_type or "").strip().lower()
    for prefix in ("sh_", "fh_"):
        if mt.startswith(prefix):
            return mt[len(prefix):], prefix[:-1]
    return mt, None


def family_of(market_type: str) -> str:
    """Canonical family for one `marketType`.

    Total function: an unrecognised token returns `"other"`, never `None` and
    never a guess. A family label is a grouping key for a threshold decision, so
    a row that cannot be placed must say so rather than inherit a neighbour's
    statistics.
    """
    mt = (market_type or "").strip().lower()
    base, scope = _base(mt)
    # ── count families: the block markers are the most specific tokens ────────
    if base.startswith("corners") or "_corners_" in base or base.endswith("_corners"):
        return "corners"
    if "sot" in base or base.startswith("shots_"):
        return "sot"
    if mt.startswith("bh_"):
        # `bh_*` (Both Halves) has NO full-time analogue — "under 1.5 in both
        # halves" is not an Over/Under line at 90 minutes — so the half-scope is
        # what defines its family rather than merely qualifying it.
        return "half"
    # ── DC, checked BEFORE the half-scope rule so `sh_dc_1x` is DC ────────────
    if base.startswith("dc_") or base == "dc" or base.startswith("dc12_"):
        return "dc"
    if base.startswith("dnb"):
        return "dnb"
    if base.startswith("ah_") or base == "ah":
        return "ah"
    if base.startswith("btts") or base.startswith("gg"):
        return "btts"
    if base.startswith("gb_"):
        return "goal-bounds"
    # [W7] "Win Either Half" (`home_either_half`): a two-window product with no
    # full-time analogue, so the half-scope defines its family (like `bh_*`).
    if base.endswith("either_half") or base.startswith("weh_"):
        return "half"
    if base in ("home", "away", "draw"):
        return "match"
    # ── goals counts ─────────────────────────────────────────────────────────
    # A HALF-SCOPED totals line (`sh_over05`, `fh_over25`) is family `totals`, NOT
    # `half`: owner ruling R2's Goals-Only slip bucket explicitly lists "1H/2H
    # overs and team overs" alongside the full-time totals, so the slip policy
    # and this map agree on which rows travel together. It grades on a different
    # SCORE WINDOW (2H goals rather than FT goals) but it makes the same kind of
    # claim about the world — this line goes over — and a calibration table that
    # split 1H/2H totals away from FT totals would compare like with unlike.
    if base.startswith(("over", "under")):
        return "totals"
    if base.startswith(("team_home_over", "team_away_over", "team_home_under", "team_away_under")):
        return "totals"
    if base in ("home_or_over25", "away_or_over25"):
        return "totals"
    # Any other half-scoped market (`sh_btts_*`, an unrecognised half product).
    if scope is not None:
        return "half"
    return "other"


def is_double_chance(market_type: str) -> bool:
    """True for any DC leg, full time or half time (C4's DC-share numerator)."""
    return family_of(market_type) == DC_FAMILY


def is_full_time_dc(market_type: str) -> bool:
    """True only for full-time DC — the DC-Only slip's membership (OD-2)."""
    return is_double_chance(market_type) and not (market_type or "").lower().startswith(
        ("sh_", "fh_")
    )


def family_census(market_types: list[str]) -> dict[str, int]:
    """Count per family, INCLUDING every family with zero rows.

    Zero-valued families are included deliberately: a report that omits the
    empty families reads as "we ship this family" when it means "we have never
    settled one", which is the same confusion the calibration panel's
    `insufficient` flag exists to prevent. `other` is the bucket to watch.
    """
    counts = {f: 0 for f in FAMILIES}
    for mt in market_types:
        counts[family_of(mt)] += 1
    return counts