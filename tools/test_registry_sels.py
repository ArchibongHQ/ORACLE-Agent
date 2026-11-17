"""v7 Phase 2: registry selections are OFF by default and, when ORACLE_V7_MARKETS=on, add gradeable markets only."""
from tools import hfpts_pool_v6 as P
from tools.test_hfpts_pool_v6 import BASE, M, NOW, event, legs_of

EXTRA = [
    M("139", "Bookings - Over/Under", [("Over 3.5", 1.80), ("Under 3.5", 1.95)], "total=3.5"),
    M("900396", "Offsides Over/Under", [("Over 2.5", 1.85), ("Under 2.5", 1.90)], "total=2.5"),
    M("26", "Odd/Even", [("Odd", 1.90), ("Even", 1.90)]),
    M("775", "Player Goals", [("Player A", 3.0), ("Player B", 4.0)]),                 # no rule: never selected
    M("45", "Correct Score", [("1:0", 6.0), ("0:0", 9.0), ("Other", 3.0)]),          # 'Other' cannot be settled
]


def keys(e):
    return {s["key"] for s in P.selections_v6(e)}


def test_flag_off_by_default_changes_nothing(monkeypatch):
    monkeypatch.delenv("ORACLE_V7_MARKETS", raising=False)
    assert not any(k.startswith(("139|", "900396|", "26|")) for k in keys(event(BASE + EXTRA)))


def test_flag_on_adds_gradeable_markets_only(monkeypatch):
    monkeypatch.setenv("ORACLE_V7_MARKETS", "on")
    ks = keys(event(BASE + EXTRA))
    assert {"900396|total=2.5|Under 2.5", "26||Odd"} <= ks
    assert not any(k.startswith(("775|", "45|")) for k in ks)


def test_flag_on_legs_carry_registry_family_and_gradeable(monkeypatch):
    monkeypatch.setenv("ORACLE_V7_MARKETS", "on")
    legs, _, _ = legs_of(event(BASE + EXTRA))
    leg = legs["900396|total=2.5|Under 2.5"]
    assert leg["registry_family"] == "offsides" and leg["gradeable"] is True
    assert legs["1|1"]["gradeable"] is True and legs["1|1"]["registry_family"] == "result"


def test_new_settlement_rules_do_not_widen_the_live_pool_while_the_flag_is_off(monkeypatch):
    monkeypatch.delenv("ORACLE_V7_MARKETS", raising=False)
    half = M("60", "1st Half - 1X2", [("Home", 2.6), ("Draw", 2.35), ("Away", 4.0)])
    legs, members, _ = legs_of(event(BASE + [half]))
    assert "60|Home" not in legs and "60|Home" not in members
    monkeypatch.setenv("ORACLE_V7_MARKETS", "on")
    legs, _, _ = legs_of(event(BASE + [half]))
    assert any(k.startswith("60|") for k in legs)


def test_cards_and_booking_points_are_held_until_the_rule_text_is_confirmed(monkeypatch):
    monkeypatch.setenv("ORACLE_V7_MARKETS", "on")
    pts = M("138", "Total Booking Points", [("Over 25.5", 1.9), ("Under 25.5", 1.9)], "total=25.5")
    ks = keys(event(BASE + EXTRA + [pts]))
    assert not any(k.startswith(("139|", "138|")) for k in ks)
