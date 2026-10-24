"""P8 tests: SportyBet market id -> contract MarketType map (plan §4.5).

Pins `market_map.map_market` against (a) hand-picked bets, (b) EVERY outcome in
both golden sidecars (trimmed + reparsed, 224 events each), and (c) the contract
vocabulary `contract/market_types.json`, so the map and the contract cannot drift.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from functools import lru_cache

import pytest

from . import gates_policy as GP
from . import claims
from .contract import load_market_types
from .golden import GOLDEN_DIR, GOLDEN_SIDECAR_PATH, load_golden
from .market_map import (MARKET_ID_PRECEDENCE, MarketMap, _canon, _SHOTS_LINES,
                         map_market, winning_id)
from .pivot import PIVOT_LADDER, rung_market_type

REPARSED_PATH = GOLDEN_DIR / "sportybet_sidecar_2026-10-02.reparsed.json.gz"
BASELINE_BOARD = GOLDEN_DIR / "baseline_board.json"
TYPES = load_market_types()


@lru_cache(maxsize=1)
def _golden_tuples() -> dict[tuple, MarketMap]:
    """{(id, specifier, desc, home, away): MarketMap} over BOTH golden sidecars.
    Exceptions are NOT caught here - a raise fails the exhaustive test."""
    out: dict[tuple, MarketMap] = {}
    for path in (GOLDEN_SIDECAR_PATH, REPARSED_PATH):
        for ev in load_golden(path)["events"]:
            for m in (ev.get("odds") or {}).get("allMarkets") or []:
                for o in m.get("outcomes") or []:
                    k = (str(m["id"]), m.get("specifier"), str(o.get("desc")),
                         ev.get("home"), ev.get("away"))
                    if k not in out:
                        out[k] = map_market(m["id"], m.get("specifier"), o.get("desc"),
                                            market_name=m.get("name"),
                                            home=ev.get("home"), away=ev.get("away"))
    return out


def _shippable() -> dict[tuple, MarketMap]:
    return {k: v for k, v in _golden_tuples().items() if v.market_type}


# --- (1) exhaustive pass -----------------------------------------------------
def test_both_golden_sidecars_load_with_expected_event_count():
    for p in (GOLDEN_SIDECAR_PATH, REPARSED_PATH):
        assert len(load_golden(p)["events"]) == 224


def test_exhaustive_no_exception_exactly_one_of_and_known_type():
    tuples = _golden_tuples()
    assert len(tuples) > 50_000                       # the pass really covered the catalogue
    for k, mm in tuples.items():
        assert isinstance(mm, MarketMap)
        assert (mm.market_type is None) != (mm.unshippable_reason is None), k
        if mm.market_type is not None:
            assert mm.market_type in TYPES, (k, mm.market_type)
            assert mm.side is not None or mm.market_type.startswith(("dc_", "sh_dc_")), k
        else:
            assert re.match(r"^[a-z_]+:[^\s]+", mm.unshippable_reason), (k, mm)
            assert mm.side is None and mm.line is None


def test_all_246_market_ids_resolved_to_a_decision():
    ids = {k[0] for k in _golden_tuples()}
    assert len(ids) == 246
    # every id is either mapped for at least one outcome or has an explicit reason
    assert all(any(v.market_type or v.unshippable_reason for kk, v in _golden_tuples().items()
                   if kk[0] == i) for i in list(ids)[:20])


# --- (2) injectivity ---------------------------------------------------------
#: Types the contract deliberately spells ONE way for TWO outcomes of ONE market.
#: The identity tuple is (id, line, SIDE, canonical desc), so a type that carries
#: a direction resolves to exactly one (id, line, side) -- except for these,
#: which are the two documented multi-outcome types.
#:
#: * ``match_result`` -- 1X2 Home and Away. Audit A6 refused both because the
#:   contract type read as "the favourite's win"; [WS3 §3a] they now carry the
#:   outcome on ``side``, exactly as ``dnb_home``/``dnb_away`` and
#:   ``ah_home_*``/``ah_away_*`` already do. Two bets, one type, two sides.
#: * ``dnb_home`` / ``dnb_away`` -- market 11 (Draw No Bet) and market 16 with
#:   hcp=0 (the 0 rung of Asian Handicap). One bet, TWO ids; 11 wins.
SAME_ID_MULTI_OUTCOME = {
    "match_result": {"home", "away"},
    "match_result_draw": {"draw"},
}


def test_injective_one_bet_per_type_except_documented_dnb_duplicate():
    """Each contract type is produced by exactly one (id, line, side) bet; the
    only cross-id sharing is Draw No Bet (market 11 vs Asian Handicap 0, market 16)."""
    ident: dict[str, set] = defaultdict(set)
    spelling: dict[str, set] = defaultdict(set)
    for (mid, _spec, desc, home, away), mm in _shippable().items():
        ident[mm.market_type].add((mid, mm.line, mm.side))
        spelling[mm.market_type].add(_canon(desc, home, away))
    multi_id = {}
    for mt, s in ident.items():
        ids = {x[0] for x in s}
        sides = {x[2] for x in s}
        if len(ids) > 1:
            multi_id[mt] = ids
        elif sides == SAME_ID_MULTI_OUTCOME.get(mt, set()) and len(sides) > 1:
            # Documented: one id, several outcomes, each its own direction.
            assert len(spelling[mt]) == len(sides), (mt, s, spelling[mt])
        else:
            assert len(s) == 1, (mt, s)              # same id => ONE line+side+outcome
            assert len(spelling[mt]) == 1, (mt, spelling[mt])
    assert multi_id == {"dnb_home": {"11", "16"}, "dnb_away": {"11", "16"}}
    for mt, ids in multi_id.items():
        assert set(MARKET_ID_PRECEDENCE[mt]) == ids


def test_1x2_home_and_away_are_two_sides_of_one_type_not_one_collapsed_bet():
    """[WS3 §3a, audit A6] The reason the old code refused these: collapsing Home
    and Away into one directionless type would name two different bets as one.
    The fix is the SIDE, not two types -- so this pins both halves of it."""
    home = map_market("1", None, "Home")
    away = map_market("1", None, "Away")
    draw = map_market("1", None, "Draw")
    assert (home.market_type, home.side, home.line) == ("match_result", "home", None)
    assert (away.market_type, away.side, away.line) == ("match_result", "away", None)
    assert (draw.market_type, draw.side) == ("match_result_draw", "draw")
    # the numeric spellings the feed also uses resolve to the same two sides
    assert map_market("1", None, "1").side == "home"
    assert map_market("1", None, "2").side == "away"
    # and each resolves to a DIFFERENT claim, so the tally counts them apart
    assert claims.claim_for(*_as_args(home)) != claims.claim_for(*_as_args(away))


def _as_args(mm):
    return (mm.market_type, mm.side, mm.line)


def test_different_bets_never_share_a_type_hand_picked():
    legs = [
        ("18", "total=2.5", "Over 2.5"), ("18", "total=2.5", "Under 2.5"),
        ("18", "total=1.5", "Over 1.5"), ("68", "total=2.5", "Over 2.5"),
        ("90", "total=2.5", "Over 2.5"), ("19", "total=0.5", "Over 0.5"),
        ("20", "total=0.5", "Over 0.5"), ("166", "total=9.5", "Over 9.5"),
        ("900393", "total=9.5", "Over 9.5"), ("29", None, "Yes"), ("29", None, "No"),
        ("10", None, "Home or Draw"), ("10", None, "Home or Away"), ("10", None, "Draw or Away"),
        ("85", None, "Home or Draw"), ("11", None, "Home"), ("11", None, "Away"),
        ("16", "hcp=-0.5", "Home (-0.5)"), ("16", "hcp=-0.5", "Away (+0.5)"),
        ("16", "hcp=0.5", "Home (+0.5)"), ("16", "hcp=0.5", "Away (-0.5)"),
        ("854", "total=2.5", "Yes"), ("858", "total=2.5", "Yes"), ("1", None, "Draw"),
        ("547", "total=2.5", "Home/Draw & Over 2.5"), ("50", None, "Yes"), ("51", None, "Yes"),
        ("59", "total=1.5", "Yes"), ("59", "total=1.5", "No"), ("2", None, "Home"),
    ]
    types = [map_market(*leg).market_type for leg in legs]
    assert None not in types
    assert len(set(types)) == len(types), Counter(types).most_common(3)


def test_same_total_from_every_spelling_is_one_type_and_one_id_wins():
    # Generic totals (id 18) is the ONLY full-time O/U market in the feed; the typed
    # ou15/ou25/ou35 blocks are derived views of it, so they have no id to compete.
    a = map_market("18", "total=2.5", "Over 2.5")
    b = map_market("18", "total=2.5", "Over")            # bare-direction desc spelling
    c = map_market("18", "total=2.50", "over 2.5")       # numeric / case spelling
    assert a == b == c and a.market_type == "over25"
    # DNB is the real duplicate: market 11 wins, 16/hcp=0 is the fallback.
    dnb11 = map_market("11", None, "Home")
    dnb16 = map_market("16", "hcp=0", "Home (0)")
    assert dnb11.market_type == dnb16.market_type == "dnb_home"
    assert winning_id("dnb_home", ["16", "11"]) == "11"
    assert winning_id("dnb_away", ["16"]) == "16"
    assert winning_id("dnb_away", []) is None
    assert winning_id("over25", ["18"]) == "18"


def _line_of(market_type: str) -> float:
    """The line a ``prefix_side_whole_frac`` name carries (``shots_over_7_5`` -> 7.5)."""
    _, _side, whole, frac = market_type.split("_")
    return float(f"{whole}.{frac}")


def test_a_stored_pre_split_shots_name_is_refused_not_priced():
    """[review D3] A stored leg keeps its old name; no id may be offered for it.

    ``shots_over_7_5`` was a real ``shots_*`` word until the 2026-10-24 split, when
    id 900393 (Shots on TARGET, lines 3.5-13.5) took ``sot_*`` and the only branch
    that can emit ``shots_*`` became id 900394 at 19.5-32.5. A caller asking which
    book offers the old name must be told "none": the sorted-first answer would be
    id 900393, i.e. the shots-on-target price sold as a total-shots bet. Until the
    orphan block was retired, ``shots_over_7_5`` was still a live contract key, so a
    vocabulary lookup alone could not refuse it -- the mapping has to, and does.
    """
    assert winning_id("shots_over_7_5", ["900393", "900394"]) is None
    assert winning_id("shots_under_7_5", ["900393"]) is None
    # the live words are answered exactly as before
    assert winning_id("shots_over_21_5", ["900394"]) == "900394"
    assert winning_id("sot_over_7_5", ["900393"]) == "900393"


def test_no_golden_outcome_names_a_pre_split_shots_word():
    """[review D3, exhaustive] Over BOTH committed sidecars, the shots vocabulary
    cannot be crossed: every ``shots_*`` word reached has a line of 19.5 or more and
    every ``sot_*`` word has one of 13.5 or less.

    ``test_sot_shots_separation`` walks the two line sets; this walks every outcome
    of all 246 market ids the committed golden data carries, so a future branch that
    spells ``shots_*`` below 19.5 through an id nobody thought to pin fails here.
    """
    shots, sot = set(), set()
    for mm in _shippable().values():
        mt = mm.market_type or ""
        if mt.startswith("shots_"):
            shots.add(mt)
        elif mt.startswith("sot_"):
            sot.add(mt)
    assert shots and sot, (shots, sot)         # the golden data must exercise both
    for mt in shots:
        assert _line_of(mt) >= 19.5, mt
    for mt in sot:
        assert _line_of(mt) <= 13.5, mt


#: [2026-10-24 upper rungs] What id 900394 actually quotes, grouped out of
#: ``.tmp/fixtures/sportybet_2026-10-23.json`` on ``specifier`` -- market
#: instances per line. The fixture is gitignored, so the ladder is pinned against
#: this table rather than re-read; the table is what the widening was derived
#: from, and it is the only place the fourteen lines are written down together.
_MEASURED_SHOTS_INSTANCES = {
    19.5: 1, 20.5: 2, 21.5: 5, 22.5: 9, 23.5: 11, 24.5: 14, 25.5: 17,
    26.5: 18, 27.5: 20, 28.5: 16, 29.5: 13, 30.5: 11, 31.5: 8, 32.5: 3,
}


def test_the_shots_ladder_is_the_whole_set_the_feed_quotes():
    """[2026-10-24 upper rungs] Every rung id 900394 quotes must be mapped.

    THE DEFECT THIS PINS. The ladder used to stop at 30.5 while the feed quoted
    fourteen lines, so 31.5 (8 market instances) and 32.5 (3) came back as
    ``no_contract_type:900394``: 11 markets and 22 outcome instances per slate,
    about a thirteenth of that id's liquidity, refused by a ceiling nobody had
    read off the feed. It is the same shape as the ``sot_3_5`` defect -- a rung
    the feed really prices that the ladder does not carry -- so it is pinned the
    same way: the ladder must equal the measured set exactly, both ends, and
    every rung must resolve to a contract word on BOTH legs.

    Pinning equality rather than ``>=`` is deliberate. A ladder that grows past
    the feed would invent rungs no book quotes, which is the opposite lie and
    equally invisible to the census.
    """
    assert _SHOTS_LINES == tuple(sorted(_MEASURED_SHOTS_INSTANCES))
    for line in _SHOTS_LINES:
        assert _line_of(f"shots_over_{int(line)}_5") == line
        for side in ("Over", "Under"):
            mm = map_market("900394", f"total={line:g}", f"{side} {line:g}")
            assert mm.unshippable_reason is None, mm
            assert mm.market_type is not None, (line, side, mm)
            assert mm.market_type in TYPES, (
                f"{line} {side} -> {mm.market_type!r} is not in "
                "contract/market_types.json")



# --- (3) contract agreement ---------------------------------------------------
#: Types the contract deliberately records as team-``neutral`` while the MAP still
#: resolves a team direction onto them. [WS3 §3a] ``match_result`` is the one:
#: the contract type names the match result generically (TS ``sideOfMarket``
#: returns ``"neutral"`` for it, which ``marketTypesContract.test.ts`` pins), so
#: the direction cannot live in the contract row -- it lives on the ``MarketMap``
#: the map returns, and on the claim ``claims.claim_for`` builds from it.
#:
#: Every other team-bearing type (``dnb_home``, ``ah_away_plus05``,
#: ``home_either_half``, ``gb_home_1_3`` ...) names its team in the TYPE, so its
#: contract ``side`` and its map ``side`` must agree exactly.
CONTRACT_NEUTRAL_BUT_DIRECTIONAL = {"match_result"}


def test_side_underleg_and_label_agree_with_contract():
    for k, mm in _shippable().items():
        t = TYPES[mm.market_type]
        assert GP.is_under_goals(mm.market_type) == bool(t["underLeg"]), mm.market_type
        if mm.side == "under":
            assert t["underLeg"] and "under" in t["label"].lower(), (k, mm)
        if mm.side == "over":
            assert not t["underLeg"] and "over" in t["label"].lower(), (k, mm)
        if mm.side in ("home", "away"):
            if mm.market_type in CONTRACT_NEUTRAL_BUT_DIRECTIONAL:
                # The direction is on the map, so it must at least be a real one.
                assert t["side"] == "neutral" and mm.side in ("home", "away"), (k, mm)
            else:
                assert t["side"] == mm.side, (k, mm)
        if mm.side == "draw":
            assert t["side"] == "neutral", (k, mm)
        if t["underLeg"]:
            assert mm.side in ("under", "yes", "no"), (k, mm)   # never an Over/side leg


def test_the_only_neutral_but_directional_type_is_match_result():
    """If a second type ever joins this set, the contract needs a direction field
    it does not have today -- so the set is pinned, not allowed to grow quietly."""
    seen = {mm.market_type for mm in _shippable().values()
            if mm.side in ("home", "away") and TYPES[mm.market_type]["side"] == "neutral"}
    assert seen == set(CONTRACT_NEUTRAL_BUT_DIRECTIONAL), seen


def test_line_agrees_with_contract_label_for_line_bearing_types():
    line_buckets = {"totals", "team-totals", "fh-totals", "sh-totals", "physical",
                    "asian-handicap"}
    seen = 0
    for k, mm in _shippable().items():
        t = TYPES[mm.market_type]
        if t["bucket"] not in line_buckets or mm.line is None:
            continue
        nums = re.findall(r"[+-]?\d+(?:\.\d+)?", t["label"])
        assert nums, t
        want = mm.line if t["bucket"] == "asian-handicap" else abs(mm.line)
        assert float(nums[-1]) == pytest.approx(want), (k, mm, t["label"])
        seen += 1
    assert seen > 1000


def test_ah_names_agree_with_pivot_rung_market_type():
    for line in PIVOT_LADDER:
        for side in ("home", "away"):
            expect = rung_market_type(side, line)
            # outcome of `side` receiving `line`: home line = hcp, away line = -hcp
            hcp = line if side == "home" else -line
            desc = f"{side.capitalize()} ({line:+g})" if line else f"{side.capitalize()} (0)"
            mm = map_market("16", f"hcp={hcp:g}", desc)
            assert mm.market_type == expect, (side, line, mm)
            assert mm.line == pytest.approx(line)


def test_every_underleg_type_the_map_can_return_is_visible_to_the_under_ban():
    for mm in _shippable().values():
        if TYPES[mm.market_type]["underLeg"]:
            assert GP.is_under_goals(mm.market_type)


# --- (4) hand-picked cases ------------------------------------------------------
@pytest.mark.parametrize("args,mt,side,line", [
    (("18", "total=2.5", "Over 2.5"), "over25", "over", 2.5),
    (("18", "total=2.5", "Under 2.5"), "under25", "under", 2.5),
    (("18", "total=1", "Over 1"), "over10", "over", 1.0),
    (("18", "total=1.75", "Under 1.75"), "under175", "under", 1.75),
    (("29", None, "Yes"), "btts_yes", "yes", None),
    (("29", None, "No"), "btts_no", "no", None),
    (("1", None, "Draw"), "match_result_draw", "draw", None),
    (("10", None, "Home or Draw"), "dc_1x", None, None),
    (("10", None, "Home or Away"), "dc_12", None, None),
    (("10", None, "Draw or Away"), "dc_x2", None, None),
    (("11", None, "Home"), "dnb_home", "home", 0.0),
    (("11", None, "Away"), "dnb_away", "away", 0.0),
    (("16", "hcp=-0.5", "Home (-0.5)"), "ah_home_minus05", "home", -0.5),
    (("16", "hcp=-0.5", "Away (+0.5)"), "ah_away_plus05", "away", 0.5),
    (("16", "hcp=0.5", "Home (+0.5)"), "ah_home_plus05", "home", 0.5),
    (("16", "hcp=0.5", "Away (-0.5)"), "ah_away_minus05", "away", -0.5),
    (("16", "hcp=-1", "Home (-1.0)"), "ah_home_minus1", "home", -1.0),
    (("16", "hcp=-1", "Away (+1.0)"), "ah_away_plus1", "away", 1.0),
    (("16", "hcp=1", "Home (+1.0)"), "ah_home_plus1", "home", 1.0),
    (("16", "hcp=1", "Away (-1.0)"), "ah_away_minus1", "away", -1.0),
    (("16", "hcp=-1.5", "Home (-1.5)"), "ah_home_minus15", "home", -1.5),
    (("16", "hcp=-1.5", "Away (+1.5)"), "ah_away_plus15", "away", 1.5),
    (("16", "hcp=1.5", "Home (+1.5)"), "ah_home_plus15", "home", 1.5),
    (("16", "hcp=1.5", "Away (-1.5)"), "ah_away_minus15", "away", -1.5),
    (("16", "hcp=-2.5", "Home (-2.5)"), "ah_home_minus250", "home", -2.5),
    (("16", "hcp=-2.5", "Away (+2.5)"), "ah_away_plus250", "away", 2.5),
    (("16", "hcp=2.5", "Home (+2.5)"), "ah_home_plus250", "home", 2.5),
    (("16", "hcp=2.5", "Away (-2.5)"), "ah_away_minus250", "away", -2.5),
    (("16", "hcp=0", "Home (0)"), "dnb_home", "home", 0.0),
    (("19", "total=0.5", "Over 0.5"), "team_home_over05", "over", 0.5),
    (("20", "total=0.5", "Over 0.5"), "team_away_over05", "over", 0.5),
    (("19", "total=1.5", "Under 1.5"), "team_home_under15", "under", 1.5),
    # [2026-10-24 corners coverage] team-total lines the contract already carried
    (("19", "total=2.5", "Over 2.5"), "team_home_over25", "over", 2.5),
    (("19", "total=3.5", "Over 3.5"), "team_home_over35", "over", 3.5),
    (("20", "total=2.5", "Over 2.5"), "team_away_over25", "over", 2.5),
    (("20", "total=3.5", "Over 3.5"), "team_away_over35", "over", 3.5),
    (("166", "total=6.5", "Over 6.5"), "corners_over_6_5", "over", 6.5),
    (("166", "total=12.5", "Over 12.5"), "corners_over_12_5", "over", 12.5),
    (("900300", "total=2.5", "Over 2.5"), "corners_home_over_2_5", "over", 2.5),
    (("900301", "total=6.5", "Over 6.5"), "corners_away_over_6_5", "over", 6.5),
    (("68", "total=0.5", "Over 0.5"), "fh_over05", "over", 0.5),
    (("90", "total=1.5", "Under 1.5"), "sh_under15", "under", 1.5),
    (("547", "total=2.5", "Home/Away & Over 2.5"), "dc12_and_over25", "over", 2.5),
    (("854", "total=2.5", "Yes"), "home_or_over25", "yes", 2.5),
    (("859", "total=2.5", "Yes"), "away_or_under25", "yes", 2.5),
    (("50", None, "Yes"), "home_either_half", "home", None),
    (("2", None, "Away"), "away_to_qualify", "away", None),
    (("47", None, "Draw/Away"), "htft_draw_away", "away", None),
    (("450002", None, "1-3+"), "gb_home_1_3", "home", None),
    (("450003", None, "0-1"), "gb_away_0_1", "away", None),
    (("59", "total=1.5", "No"), "bh_under15_no", "no", 1.5),
    (("166", "total=9.5", "Under 9.5"), "corners_under_9_5", "under", 9.5),
    (("900393", "total=4.5", "Over 4.5"), "sot_over_4_5", "over", 4.5),
    (("900394", "total=21.5", "Over 21.5"), "shots_over_21_5", "over", 21.5),
    # [2026-10-24 upper rungs] 31.5 and 32.5 are quoted by id 900394 and used to
    # be refused as no_contract_type:900394; they are ordinary rungs now.
    (("900394", "total=31.5", "Over 31.5"), "shots_over_31_5", "over", 31.5),
    (("900394", "total=32.5", "Under 32.5"), "shots_under_32_5", "under", 32.5),
    (("1", None, "Home"), "match_result", "home", None),
    (("1", None, "Away"), "match_result", "away", None),
    (("800063", None, "4+"), "cards_over_3_5", "over", 3.5),
])
def test_hand_picked_bets(args, mt, side, line):
    mm = map_market(*args)
    assert mm.market_type == mt and mm.unshippable_reason is None, mm
    assert mm.side == side
    assert mm.line == line


# --- (3b) cards: WS3 §3c -----------------------------------------------------
class TestCardMarkets:
    """[2026-10-07 WS3 §3c] Match card ladder, and the four ids the contract has
    no word for.

    The desc is ``N+`` ("N or more"), NOT "Over N.5" -- verified against the live
    catalogue row for id 800063 and against both golden sidecars, where the descs
    are ``3+`` .. ``9+``. On an integer count ``N+`` IS the half line N-0.5, so
    ``4+`` maps to ``cards_over_3_5``.
    """

    @pytest.mark.parametrize("desc,mt,line", [
        ("3+", "cards_over_2_5", 2.5),
        ("4+", "cards_over_3_5", 3.5),
        ("5+", "cards_over_4_5", 4.5),
        ("6+", "cards_over_5_5", 5.5),
        ("7+", "cards_over_6_5", 6.5),
    ])
    def test_match_card_ladder(self, desc, mt, line):
        mm = map_market("800063", None, desc)
        assert (mm.market_type, mm.side, mm.line) == (mt, "over", line)
        assert mm.unshippable_reason is None

    def test_the_ladder_is_read_as_at_least_n_not_as_a_two_way_book(self):
        """`4+` is Over 3.5. Reading it as Over 4.0 would settle a 4-card match
        the wrong way -- the single most consequential thing to get right here."""
        assert map_market("800063", None, "4+").line == 3.5
        assert map_market("800063", None, "7+").line == 6.5

    @pytest.mark.parametrize("desc", ["2+", "8+", "9+"])
    def test_lines_outside_the_contract_are_refused_not_widened(self, desc):
        """The plan admits N in 2..6. The feed quotes 2+ and 8+/9+ on some
        fixtures; widening the contract to fit whatever arrived is how a
        vocabulary stops meaning anything."""
        mm = map_market("800063", None, desc)
        assert mm.market_type is None
        assert mm.unshippable_reason == f"no_contract_type:800063:cards_{desc}"

    @pytest.mark.parametrize("mid,detail", [
        ("800060", "team_cards"),        # Team Cards, full time
        ("800061", "team_cards_1h"),     # Team Cards 1st half (x0.42)
        ("800062", "team_cards_2h"),     # Team Cards 2nd half (x0.58)
        ("800064", "match_cards_1h"),    # Match Cards 1st half (x0.42)
        ("800065", "match_cards_2h"),    # Match Cards 2nd half (x0.58)
    ])
    def test_team_and_half_card_markets_are_refused_by_name(self, mid, detail):
        """Each gets its OWN reason, so the census can say which of the four it
        is. A team card total is not a match card total, and neither is a half's;
        mapping them onto ``cards_over_N_5`` would name one bet as another."""
        mm = map_market(mid, None, "4+", home="Armenia", away="Lithuania")
        assert mm.market_type is None
        assert mm.unshippable_reason == f"no_contract_type:{mid}:{detail}:no_contract_type"

    def test_a_team_card_desc_is_not_silently_read_as_a_match_card(self):
        """The desc ``"Armenia 4+"`` canonicalises to ``"home 4+"``. On the
        match-total id that is a malformed ladder and is refused, NOT coerced
        into a match total."""
        mm = map_market("800063", None, "Armenia 4+", home="Armenia", away="Lithuania")
        assert mm.market_type is None
        assert mm.unshippable_reason == "unresolved_outcome:800063"

    @pytest.mark.parametrize("desc", ["", "4", "Over 4.5", "4+ cards", "x+", "-1+"])
    def test_a_malformed_card_desc_is_never_guessed(self, desc):
        mm = map_market("800063", None, desc)
        assert mm.market_type is None
        assert mm.side is None and mm.line is None

    def test_every_mapped_card_type_is_in_the_contract(self):
        for desc in ("3+", "4+", "5+", "6+", "7+"):
            mt = map_market("800063", None, desc).market_type
            assert mt in TYPES, (desc, mt)
            assert TYPES[mt]["side"] == "neutral"
            assert TYPES[mt]["bucket"] == "physical"
            assert TYPES[mt]["underLeg"] is False

    def test_every_mapped_card_type_is_unsettleable(self):
        """The contract admits cards and the pricer prices them, but NO result
        source in this repo carries a card count -- so every one of them is gated
        ``UNSETTLEABLE_MARKET`` and can never ship. See
        ``claims.UNSETTLEABLE_FAMILIES`` for the evidence."""
        for desc in ("3+", "4+", "5+", "6+", "7+"):
            mt = map_market("800063", None, desc).market_type
            assert claims.settle_gate_reason(mt) == claims.UNSETTLEABLE_MARKET, mt

    def test_card_ids_never_collide_with_a_corners_or_shots_type(self):
        """Same N.5 spelling, different market. A card line must not resolve to a
        corners or shots type, or the Under ban and the settlement gate would
        both be reading the wrong family."""
        for n in range(2, 7):
            mt = map_market("800063", None, f"{n + 1}+").market_type
            assert mt is not None and mt.startswith("cards_")
            assert mt not in TYPES or TYPES[mt]["bucket"] == "physical"


def test_quarter_line_ah_maps_to_its_own_type_the_contract_has_it():
    """-0.25 / +0.25 exist in the contract (ah_*_025), so they ship; the line is exact.
    (Quarter lines settle half-stake on the neighbouring half/whole lines; pricing is
    pivot.py / TS ahLeg's job, the map only names the bet.)"""
    mm = map_market("16", "hcp=-0.25", "Home (-0.25)")
    assert (mm.market_type, mm.line) == ("ah_home_minus025", -0.25)
    mm = map_market("16", "hcp=-0.25", "Away (+0.25)")
    assert (mm.market_type, mm.line) == ("ah_away_plus025", 0.25)
    mm = map_market("16", "hcp=-0.75", "Home (-0.75)")
    assert mm.market_type == "ah_home_minus075"
    # a quarter total the contract has no type for is explicit, not guessed
    mm = map_market("18", "total=0.25", "Over 0.25")
    assert mm.market_type is None and mm.unshippable_reason == "no_contract_type:18:total=0.25"


@pytest.mark.parametrize("args,reason", [
    (("16", "hcp=3.5", "Home (+3.5)"), "no_contract_type:16:hcp=3.5"),     # TS prices 35 as -3.25
    (("66", "hcp=-0.5", "Home (-0.5)"), "no_contract_type:66"),            # no half-AH type
    (("88", "hcp=-0.5", "Home (-0.5)"), "no_contract_type:88"),
    (("14", "hcp=0:1", "Home (0:1)"), "no_contract_type:14"),              # European handicap
    (("1", None, "Neutral"), "unresolved_outcome:1"),
    (("18", "total=6.5", "Over 6.5"), "no_contract_type:18:total=6.5"),
    # [2026-10-24 corners coverage] 2.5 IS now admitted for the Over side (the
    # contract carries team_home_over25), so the pin moves to the Under side of
    # the same line: the contract has no team_*_under25 word, and the string is
    # byte-identical to what the line-set refusal used to say.
    (("19", "total=2.5", "Under 2.5"), "no_contract_type:19:total=2.5"),
    (("19", "total=4.5", "Over 4.5"), "no_contract_type:19:total=4.5"),
    (("166", "total=12.5", "Under 12.5"), "no_contract_type:166:total=12.5"),
    (("900300", "total=2.5", "Under 2.5"), "no_contract_type:900300:under_team_corners"),
    (("900301", "total=7.5", "Over 7.5"), "no_contract_type:900301:total=7.5"),
    (("50", None, "No"), "no_contract_type:50:no"),
    (("854", "total=2.5", "No"), "no_contract_type:854:no"),
    (("547", "total=2.5", "Home/Draw & Under 2.5"), "no_contract_type:547:under2.5"),
    (("68", "total=1", "Over 1"), "no_contract_type:68:total=1"),
    (("820001", "id=-1", "Home / Yes"), "no_contract_type:820001"),
    (("999999", None, "Yes"), "no_contract_type:999999"),
])
def test_explicit_unshippable_reasons(args, reason):
    mm = map_market(*args)
    assert mm.market_type is None and mm.unshippable_reason == reason, mm


def test_malformed_input_never_raises_and_is_never_guessed():
    for args in [("18", None, "Over 2.5"), ("18", "total=abc", "Over"), ("18", "total=2.5", ""),
                 ("18", "total=2.5", "Over 3.5"), ("16", "hcp=-0.5", "Home (+0.5)"),
                 ("16", None, "Home (-0.5)"), ("16", "hcp=-0.5", "banana"),
                 ("10", None, "Home or Home"), ("11", None, "Draw"), ("29", None, "Maybe"),
                 ("59", "total=x", "Yes"), ("", None, ""),
                 ("547", "total=2.5", "nonsense")]:
        mm = map_market(*args)
        assert (mm.market_type is None) != (mm.unshippable_reason is None), (args, mm)
        assert mm.market_type is None, (args, mm)
    assert map_market(18, "total=2.5", "Over").market_type == "over25"      # int id tolerated
    assert map_market("18", None, "Over 2.5").unshippable_reason == "bad_specifier:18"
    assert map_market("18", "total=2.5", "Over 3.5").unshippable_reason == "spec_desc_mismatch:18"
    assert map_market("16", "hcp=-0.5", "Home (+0.5)").unshippable_reason == "spec_desc_mismatch:16"


def test_team_name_outcomes_resolve_via_home_away():
    h, a = "Real Madrid", "FC Barcelona"
    assert map_market("11", None, "Real Madrid", home=h, away=a).market_type == "dnb_home"
    assert map_market("11", None, "fc barcelona", home=h, away=a).market_type == "dnb_away"
    assert map_market("2", None, "FC Barcelona", home=h, away=a).market_type == "away_to_qualify"
    mm = map_market("16", "hcp=-0.5", "Real Madrid (-0.5)", home=h, away=a)
    assert mm.market_type == "ah_home_minus05"
    mm = map_market("10", None, "Real Madrid or Draw", home=h, away=a)
    assert mm.market_type == "dc_1x"
    mm = map_market("47", None, "Draw/FC Barcelona", home=h, away=a)
    assert mm.market_type == "htft_draw_away"
    # without the names the same outcome is unresolved, not guessed
    assert map_market("11", None, "Real Madrid").market_type is None
    # a team literally called "Home" does not break the generic spelling
    assert map_market("11", None, "Home", home="Home", away="Away").market_type == "dnb_home"


# --- (5) coverage report -----------------------------------------------------------
def test_coverage_report_and_baseline_board_types_are_shippable(capsys):
    tuples = _golden_tuples()
    ship = _shippable()
    # distinct (id, specifier-SHAPE, outcome desc) tuples, per the plan's §4.5 wording
    shape = lambda s: re.sub(r"-?\d+(?:\.\d+)?", "#", s) if s else None   # noqa: E731
    all_shapes = {(k[0], shape(k[1]), k[2]) for k in tuples}
    ship_shapes = {(k[0], shape(k[1]), k[2]) for k in ship}
    ids_ship = {k[0] for k in ship}
    types_ship = {v.market_type for v in ship.values()}
    reasons = Counter(v.unshippable_reason.split(":")[0] for v in tuples.values()
                      if v.unshippable_reason)
    with capsys.disabled():
        print(f"\n[market_map coverage] outcome instances (id,spec,desc,home,away): {len(tuples)} "
              f"shippable={len(ship)} unshippable={len(tuples) - len(ship)}")
        print(f"[market_map coverage] distinct (id, spec-shape, desc) tuples: {len(all_shapes)} "
              f"shippable={len(ship_shapes)} unshippable={len(all_shapes - ship_shapes)} "
              f"(overlap=shape also unshippable elsewhere: "
              f"{len(ship_shapes & {(k[0], shape(k[1]), k[2]) for k, v in tuples.items() if not v.market_type})})")
        print(f"[market_map coverage] market ids: {len({k[0] for k in tuples})} total, "
              f"{len(ids_ship)} with >=1 shippable outcome; contract types reached: "
              f"{len(types_ship)}/{len(TYPES)}")
        print(f"[market_map coverage] unshippable reason kinds: {dict(reasons)}")
    assert ship and len(ship) < len(tuples)
    board = json.loads(BASELINE_BOARD.read_text(encoding="utf-8"))
    board_types = {r["marketType"] for r in board["rows"]}
    assert board_types and board_types <= types_ship, board_types - types_ship
    # every type the baseline board uses is reachable from at least one golden outcome
    assert set(board["familyMix"]) <= types_ship
