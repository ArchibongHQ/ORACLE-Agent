"""[Phase 2.1 — under census, plan FINAL_CLOSEOUT §1b mechanism E] Instrumentation
tests for the Under-leg census and the pivot counters.

WHY THIS FILE EXISTS
--------------------
The board reported one opaque number (`under_leg_banned`) and `pivotLegs: 0`.
The §1b audit measured 2,162 Under legs dropped per day — goals 1,258 · team
totals 774 · halves 598 · corners 120 · cards 10 — each for a different reason,
so the total could not say which rule deleted what, and nobody could tell a dead
pivot from an uncounted one.

These tests pin the instrumentation and, just as importantly, pin that the
instrumentation changed NOTHING: the shipped-leg list, the existing counters and
the reference guard's decisions must be identical to what they were.

What is pinned here:
1. the six-family split is derived from the type's own tokens (no line list);
2. the families always sum to `under_leg_banned`;
3. the per-type breakdown still works;
4. `pivotCandidates` / `pivotAdmitted` reach the board payload next to `pivots`
   and are non-negative;
5. adding the new counters does not move a single shipped leg.
"""
from __future__ import annotations

from . import directive_select as D
from . import recommendations as RC

#: The six family keys the split must always carry (a zero family is a fact).
FAMILIES = ("goals", "team_totals", "halves", "corners", "cards", "other")


def _cand(market_id: str, **extra) -> dict:
    """A minimal candidate in the shape `apply_boundary_guards` reads.

    `contract_market_type` resolves the contract type from `market_id`, so the
    candidate needs nothing else to be named; the extra keys only keep the dict
    honest about the selection shape.
    """
    return {"market_id": market_id, "type_key": market_id, "cat": "Over/Under",
            "side": "Over", "restricted": False, "selectable": True, **extra}


def _census() -> dict:
    """The four counters `apply_boundary_guards` touches, in the pre-existing shape.

    Deliberately WITHOUT `under_leg_banned_by_family`: the split must invent
    itself from nothing, so a caller that predates it cannot KeyError.
    """
    return {"unmapped_market": 0, "unmapped_types": {}, "under_leg_banned": 0,
            "under_leg_types": {}}


def _guard(market_ids: list[str], census: dict | None = None) -> tuple[dict, dict]:
    """Run the real `apply_boundary_guards` over one synthetic record."""
    cen = _census() if census is None else census
    rec = {"_cands": [_cand(m) for m in market_ids]}
    D.apply_boundary_guards(rec, cen)
    return rec, cen


# ── 1-3: the family split ─────────────────────────────────────────────────────
def test_two_goals_one_corners_one_cards_split_into_their_families():
    """The plan's synthetic set: 2 goals Unders, 1 corners Under, 1 cards Under."""
    rec, cen = _guard(["ou_o25",                     # Over 2.5 -- ships, never counted
                       "ou_u15", "ou_u25",           # the two goals Unders
                       "cor_t_u95",                  # corners Under 9.5
                       "cards_ou_u35"])              # cards Under 3.5
    fam = cen["under_leg_banned_by_family"]
    assert cen["under_leg_banned"] == 4, "the pre-existing total must keep its value"
    assert fam == {"goals": 2, "team_totals": 0, "halves": 0, "corners": 1, "cards": 1, "other": 0}
    assert set(fam) == set(FAMILIES), "all six families are always present"
    assert sum(fam.values()) == cen["under_leg_banned"], "the split must sum to the total"

    # per-type breakdown, unchanged in shape and value
    assert cen["under_leg_types"] == {"under15": 1, "under25": 1,
                                      "corners_under_9_5": 1, "cards_under_3_5": 1}

    # the receipt names the contract type, not the market id
    assert sorted(c["under_leg"] for c in rec["_low"]) == [
        "cards_under_3_5", "corners_under_9_5", "under15", "under25"]


def test_family_is_derived_from_the_type_tokens_for_all_six_buckets():
    """One banned Under per family, each classified by its own type tokens.

    No line list: `team_home_under15` is a team total because it starts
    `team_home_`, `fh_under15` is a halves leg because of its window, and
    `shots_under_19_5` lands in `other` because it is none of the named families.

    [review D3, 2026-10-24] The `other` witness moved from `shots_ou_u95` to
    `shots_ou_u195` on purpose. Since the SOT/shots split, `shots_under_9_5` is a
    RETIRED pre-split name: it is not in the contract, so R8 refuses it as UNMAPPED
    and the Under rule never sees it -- which made this test count five families
    instead of six and look like a family bug. The live total-shots Under 19.5 is
    the type that actually reaches R9 and buckets as `other`; the retired name is
    pinned where it really lands, in
    `test_a_retired_shots_under_is_counted_by_the_earlier_gate_not_lost`.
    """
    ids = ["ou_u15",            # under15                   -> goals
           "tth_u15",           # team_home_under15         -> team_totals
           "ou_1h_u15",         # fh_under15                -> halves
           "cor_t_u95",         # corners_under_9_5         -> corners
           "cards_ou_u35",      # cards_under_3_5           -> cards
           "shots_ou_u195"]     # shots_under_19_5          -> other
    rec, cen = _guard(ids)
    assert cen["under_leg_banned"] == len(ids)
    assert cen["under_leg_banned_by_family"] == {f: 1 for f in FAMILIES}
    assert sorted(c["under_leg"] for c in rec["_low"]) == sorted([
        "under15", "team_home_under15", "fh_under15",
        "corners_under_9_5", "cards_under_3_5", "shots_under_19_5"])


def test_a_retired_shots_under_is_counted_by_the_earlier_gate_not_lost():
    """[review D3] A retired name must be counted SOMEWHERE -- never silently gone.

    `shots_under_9_5` is the pre-split SOT line: the split gave the on-target
    ladder `sot_*` and left `shots_*` to the total count, so this type left the
    contract. That makes it R8's receipt (``unmapped_guard``) rather than R9's
    (``under_leg_guard``), because the leg is refused for not being a shippable
    type at all -- not for being an Under. The distinction is attribution, not
    silence: the census still counts it, under a name an operator can read.

    This is the assertion that would have caught the six-bucket test going quiet:
    a retired name that stops being counted anywhere is the failure mode.
    """
    rec, cen = _guard(["shots_ou_u95", "shots_ou_u195"])

    assert cen["unmapped_market"] == 1
    assert list(cen["unmapped_types"]) == ["shots_under_9_5"]
    # the LIVE total-shots Under is a real Under leg: counted, in `other`
    assert cen["under_leg_banned"] == 1
    assert cen["under_leg_banned_by_family"]["other"] == 1
    assert cen["under_leg_types"] == {"shots_under_19_5": 1}
    assert rec["_cands"] == []


def test_the_exempt_pair_stays_out_of_the_split():
    """Under 3.5/4.5 ship (§23/B12), so they are never counted in any family."""
    cen = _census()
    # seeded the way `_fresh_census` seeds it: nothing is dropped here, so the
    # guard's early return never creates the counter on its own.
    cen["under_leg_banned_by_family"] = {f: 0 for f in FAMILIES}
    rec, cen = _guard(["ou_u35", "ou_u45", "ou_o25"], cen)
    assert [c["market_id"] for c in rec["_cands"]] == ["ou_u35", "ou_u45", "ou_o25"]
    assert cen["under_leg_banned"] == 0
    assert cen["under_leg_banned_by_family"] == {f: 0 for f in FAMILIES}
    assert sum(cen["under_leg_banned_by_family"].values()) == cen["under_leg_banned"]
    assert cen["under_leg_types"] == {}


def test_the_split_accumulates_across_fixtures_like_the_total():
    """Two fixtures' removals add up in the split exactly as they do in the total."""
    cen = _census()
    _guard(["ou_u15", "ou_u25"], cen)
    _guard(["cards_ou_u35", "cor_t_u95"], cen)
    assert cen["under_leg_banned"] == 4
    assert cen["under_leg_banned_by_family"] == {"goals": 2, "team_totals": 0, "halves": 0,
                                                "corners": 1, "cards": 1, "other": 0}
    assert sum(cen["under_leg_banned_by_family"].values()) == cen["under_leg_banned"]


# ── 5: behaviour is unchanged ────────────────────────────────────────────────
def test_the_shipped_leg_list_is_identical_with_and_without_the_new_counters():
    """The instrumentation may add counters; it may not move one shipped leg.

    Two identical records, two censuses -- one in the shape the engine used
    before this change, one already carrying the new counters -- must leave the
    same candidates shippable and the same ones dropped, in the same order.
    """
    ids = ["ou_o25", "ou_u15", "ou_u25", "cor_t_u95", "cards_ou_u35", "ou_u35"]
    plain, cen_plain = _guard(ids)

    seeded = _census()
    seeded["under_leg_banned_by_family"] = {f: 0 for f in FAMILIES}
    seeded["pivot_candidates"] = 0
    instrumented, cen_new = _guard(ids, seeded)

    assert ([c["market_id"] for c in instrumented["_cands"]]
            == [c["market_id"] for c in plain["_cands"]]
            == ["ou_o25", "ou_u35"]), "the shipped legs are untouched"
    assert ([c["market_id"] for c in instrumented["_low"]]
            == [c["market_id"] for c in plain["_low"]])
    assert ([c.get("why_rejected") for c in instrumented["_low"]]
            == [c.get("why_rejected") for c in plain["_low"]])
    assert cen_new["under_leg_banned"] == cen_plain["under_leg_banned"] == 4
    assert cen_new["under_leg_types"] == cen_plain["under_leg_types"]


def test_the_shipped_legs_are_exactly_the_reference_guards_decision():
    """`apply_boundary_guards` still ships what R8+R9 decide -- no more, no less.

    The neutrality proof at unit level: the reference composition
    (`unmapped_guard` then `under_leg_guard` -- the two calls the instrumentation
    sits inside) must select the identical legs.
    """
    ids = ["ou_o25", "ou_u15", "cor_t_u95", "cards_ou_u35", "ou_u45", "unmapped_thing"]
    rec, cen = _guard(ids)
    ref, _unmapped = RC.unmapped_guard([_cand(m) for m in ids], D.contract_market_type,
                                       D._KNOWN_TYPES)
    ref, _under = RC.under_leg_guard(ref, D.contract_market_type, D._is_under_market)
    assert [c["market_id"] for c in rec["_cands"]] == [c["market_id"] for c in ref]
    assert [c["market_id"] for c in rec["_cands"]] == ["ou_o25", "ou_u45"]
    # the unmapped leg is R8's receipt, not R9's: it is in no family
    assert cen["unmapped_market"] == 1
    assert sum(cen["under_leg_banned_by_family"].values()) == cen["under_leg_banned"] == 3


# ── 4: the board payload ─────────────────────────────────────────────────────
def _result(**census_over) -> dict:
    """A `run_method` result shaped for `select_board` (no picks, one census)."""
    cen = {"analysed": 2, "STRONG": 0, "SUPPORTED": 0, "pivots": 0, "unmapped_market": 0,
           "unmapped_types": {}, "under_leg_banned": 0, "under_leg_types": {},
           "no_bet_reasons": {}}
    cen.update(census_over)
    return {"records": [], "slips": {"BANKERS": [], "ACCA39": []}, "census": cen}


def test_board_payload_keeps_the_old_counters_and_adds_the_split_beside_them():
    fam = {"goals": 1258, "team_totals": 774, "halves": 598, "corners": 120,
           "cards": 10, "other": 0}
    board = D.select_board(_result(under_leg_banned=sum(fam.values()),
                                   under_leg_types={"under15": 212, "cards_under_3_5": 10},
                                   under_leg_banned_by_family=fam))
    cen = board["census"]
    # existing readers (report.py, the slate) keep working
    assert cen["under_leg_banned"] == 2760
    assert cen["under_leg_types"] == {"under15": 212, "cards_under_3_5": 10}
    # the split rides beside the total and sums to it
    assert cen["under_leg_banned_by_family"] == fam
    assert sum(cen["under_leg_banned_by_family"].values()) == cen["under_leg_banned"]


def test_board_payload_prints_all_six_families_even_at_zero():
    board = D.select_board(_result())          # census carries no split at all
    assert board["census"]["under_leg_banned_by_family"] == {f: 0 for f in FAMILIES}


def test_board_payload_carries_pivot_counters_next_to_pivot_legs():
    """`pivotLegs: 0` becomes explainable: candidates beside admissions."""
    live = D.select_board(_result(pivot_candidates=17, pivots=0))["census"]
    assert live["pivots"] == 0                      # the key the slate already reads
    assert live["pivotCandidates"] == 17            # legs on the pivot's landing zone
    assert live["pivotAdmitted"] == 0               # none admitted: no pivot step
    assert live["pivotCandidates"] >= 0 and live["pivotAdmitted"] >= 0

    admitted = D.select_board(_result(pivot_candidates=17, pivots=3))["census"]
    assert admitted["pivotAdmitted"] == 3 == admitted["pivots"], "admission mirrors `pivots`"
    assert admitted["pivotCandidates"] == 17

    empty = D.select_board(_result())["census"]     # counter absent -> 0, never a KeyError
    assert empty["pivotCandidates"] == 0 and empty["pivotAdmitted"] == 0
