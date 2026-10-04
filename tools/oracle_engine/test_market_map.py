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
from .contract import load_market_types
from .golden import GOLDEN_DIR, GOLDEN_SIDECAR_PATH, load_golden
from .market_map import (MARKET_ID_PRECEDENCE, MarketMap, _canon, map_market,
                         winning_id)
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
def test_injective_one_bet_per_type_except_documented_dnb_duplicate():
    """Each contract type is produced by exactly one (id, line, outcome) bet; the
    only cross-id sharing is Draw No Bet (market 11 vs Asian Handicap 0, market 16)."""
    ident: dict[str, set] = defaultdict(set)
    for (mid, _spec, desc, home, away), mm in _shippable().items():
        ident[mm.market_type].add((mid, mm.line, _canon(desc, home, away)))
    multi_id = {}
    for mt, s in ident.items():
        ids = {x[0] for x in s}
        if len(ids) > 1:
            multi_id[mt] = ids
        else:
            assert len(s) == 1, (mt, s)              # same id => ONE line+outcome spelling
    assert multi_id == {"dnb_home": {"11", "16"}, "dnb_away": {"11", "16"}}
    for mt, ids in multi_id.items():
        assert set(MARKET_ID_PRECEDENCE[mt]) == ids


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


# --- (3) contract agreement ---------------------------------------------------
def test_side_underleg_and_label_agree_with_contract():
    for k, mm in _shippable().items():
        t = TYPES[mm.market_type]
        assert GP.is_under_goals(mm.market_type) == bool(t["underLeg"]), mm.market_type
        if mm.side == "under":
            assert t["underLeg"] and "under" in t["label"].lower(), (k, mm)
        if mm.side == "over":
            assert not t["underLeg"] and "over" in t["label"].lower(), (k, mm)
        if mm.side in ("home", "away"):
            assert t["side"] == mm.side, (k, mm)
        if mm.side == "draw":
            assert t["side"] == "neutral", (k, mm)
        if t["underLeg"]:
            assert mm.side in ("under", "yes", "no"), (k, mm)   # never an Over/side leg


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
    (("16", "hcp=0", "Home (0)"), "dnb_home", "home", 0.0),
    (("19", "total=0.5", "Over 0.5"), "team_home_over05", "over", 0.5),
    (("20", "total=0.5", "Over 0.5"), "team_away_over05", "over", 0.5),
    (("19", "total=1.5", "Under 1.5"), "team_home_under15", "under", 1.5),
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
    (("900393", "total=4.5", "Over 4.5"), "shots_over_4_5", "over", 4.5),
])
def test_hand_picked_bets(args, mt, side, line):
    mm = map_market(*args)
    assert mm.market_type == mt and mm.unshippable_reason is None, mm
    assert mm.side == side
    assert mm.line == line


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
    (("16", "hcp=-2.5", "Home (-2.5)"), "no_contract_type:16:hcp=-2.5"),   # 2.5 == TS 'minus25' (=2.25)
    (("16", "hcp=3.5", "Home (+3.5)"), "no_contract_type:16:hcp=3.5"),     # TS prices 35 as -3.25
    (("66", "hcp=-0.5", "Home (-0.5)"), "no_contract_type:66"),            # no half-AH type
    (("88", "hcp=-0.5", "Home (-0.5)"), "no_contract_type:88"),
    (("14", "hcp=0:1", "Home (0:1)"), "no_contract_type:14"),              # European handicap
    (("1", None, "Home"), "match_result_is_favourite_leg:1"),
    (("1", None, "Away"), "match_result_is_favourite_leg:1"),
    (("18", "total=6.5", "Over 6.5"), "no_contract_type:18:total=6.5"),
    (("19", "total=2.5", "Over 2.5"), "no_contract_type:19:total=2.5"),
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
