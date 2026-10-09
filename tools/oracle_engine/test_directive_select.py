"""[2026-10-08 WS5] Directive selection tests — the plan §11 checklist.

G2-G7 boundaries (inclusive/exclusive), the D7 pattern-first key + senior
boost, the D4 union gate, the §8 tie and opposite-side conflict rules, every
NO BET enum with ``closest_candidate.why_rejected``, half-Kelly stake ≤ 5%,
the 39-ceiling-never-padded rule, the four hard rules (no Under ships) and the
one-pick-per-fixture-or-NO-BET coverage guarantee.

These tests run under the DEFAULT mode (directive). The legacy counterparts
live in the parametrised legacy files (§7 item 5).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from . import claims
from . import directive_select as D

NOW = datetime(2026, 10, 6, 7, 0, tzinfo=timezone.utc)
KO = datetime(2026, 10, 6, 15, 0, tzinfo=timezone.utc)      # 480 min away
KO_ISO = KO.isoformat().replace("+00:00", "Z")


def cand(**kw) -> dict:
    """A G1-G7-passing default candidate (odds 2.10, p .55, C'=4, X'=1, DQ .82)."""
    base = dict(fixture_id="F1", market_type="match_result", label="Match Result Home",
                side="home", odds=2.10, q_fair=0.46, p_ship=0.55, p_push=0.0,
                c=4, x=1, dqs=82.0, market_id="1", specifier=None,
                kickoff_utc=KO_ISO, league="Premier League", home="Arsenal", away="Chelsea",
                is_under=False, margin=0.05, tally={"families": []},
                probs={"home": 0.62, "draw": 0.20, "away": 0.18, "over25": 0.66})
    base.update(kw)
    return base


def fx(fid: str = "F1", **kw) -> dict:
    base = {"eventId": fid, "status": "ANALYZED", "home": "Arsenal", "away": "Chelsea",
            "league": "Premier League", "kickoffUtc": KO_ISO}
    base.update(kw)
    return base


def board(cands, fixtures=None, **kw) -> dict:
    fixtures = [fx()] if fixtures is None else fixtures
    return D.select_board(cands, fixtures=fixtures, now=NOW, **kw)


def ok(c: dict) -> dict:
    return D.gate_candidate(c)


# --- §11: gates G2-G7 boundaries ----------------------------------------------------
def test_g2_odds_is_exclusive_at_119():
    assert not ok(cand(odds=1.19))["G2"]["ok"]
    assert ok(cand(odds=1.190001))["G2"]["ok"]


def test_g3_edge_inclusive_at_exactly_3pp():
    # implied = 1/2.0 = 0.50; p 0.53 -> edge exactly 0.03 (>= passes).
    assert ok(cand(odds=2.0, p_ship=0.53, q_fair=0.50))["G3"]["ok"]
    assert not ok(cand(odds=2.0, p_ship=0.5299, q_fair=0.50))["G3"]["ok"]


def test_g4_ev_is_strictly_above_2pct_and_push_aware():
    # A push shrinks EV: (1 - pPush)*(p*odds - 1). p .60 @2.0 has edge 10pp but
    # a 96% push share drags EV to 0.8% -> G4 fails ALONE (G3 keeps passing).
    g = ok(cand(odds=2.0, p_ship=0.60, q_fair=0.50, p_push=0.96))
    assert g["G3"]["ok"] and not g["G4"]["ok"]
    # No push: EV must be STRICTLY > 2%. p 0.5099 @2.0 -> EV 1.98% -> fails.
    assert not ok(cand(odds=2.0, p_ship=0.5099, q_fair=0.50))["G4"]["ok"]
    assert ok(cand(odds=2.0, p_ship=0.515, q_fair=0.50))["G4"]["ok"]


def test_g5_three_families_and_f7_cannot_be_one_of_them():
    assert ok(cand(c=2, x=0))["G5"]["ok"] is False
    assert ok(cand(c=3, x=0))["G5"]["ok"] is True
    # S7/§7: F7 votes but cannot COUNT toward the required three.
    f7 = {"families": [{"family": "F7", "vote": 1}]}
    assert ok(cand(c=3, x=0, tally=f7))["G5"]["ok"] is True    # 2 non-F7 + F7
    assert ok(cand(c=2, x=0, tally=f7))["G5"]["ok"] is False   # only 1 non-F7


def test_g6_dq_floor_070_on_either_scale():
    assert not ok(cand(dqs=69.0))["G6"]["ok"]
    assert ok(cand(dqs=70.0))["G6"]["ok"]
    assert not ok(cand(dqs=0.69))["G6"]["ok"]
    assert ok(cand(dqs=0.70))["G6"]["ok"]


def test_g7_contradiction_is_x_ge_2_or_x_gt_c():
    assert not ok(cand(c=4, x=2))["G7"]["ok"]     # X' >= 2
    assert not ok(cand(c=2, x=3))["G7"]["ok"]     # X' > C'
    assert ok(cand(c=4, x=1))["G7"]["ok"]
    assert ok(cand(c=4, x=0))["G7"]["ok"]


# --- §11: D7 pattern-first key + senior boost --------------------------------------
def test_g1_needs_market_id_partner_fair_and_usable_odds():
    assert not ok(cand(market_id=None))["G1"]["ok"]
    assert not ok(cand(q_fair=0.0))["G1"]["ok"]
    assert not ok(cand(odds=1.0))["G1"]["ok"]
    assert ok(cand())["G1"]["ok"]


def test_pattern_key_c_leads_even_against_an_ev_giant():
    a = cand(market_type="over25", label="Over 2.5", side="over", market_id="16",
             c=3, x=0, p_ship=0.99, odds=1.30, q_fair=0.70)
    b = cand(market_type="match_result", label="Match Result Home", c=4, x=1,
             p_ship=0.55, odds=2.10, q_fair=0.46)
    # EV(a) ~0.29 >> EV(b) ~0.155, but c LEADS: b must rank first.
    assert D.pattern_key(b) < D.pattern_key(a)


def test_pattern_key_tiebreaks_by_p_ship_then_edge_then_odds_then_dq():
    lo = cand(p_ship=0.55)
    hi = cand(p_ship=0.56)
    assert D.pattern_key(hi) < D.pattern_key(lo)
    dq = cand(dqs=70.0)
    assert D.pattern_key(cand(dqs=82.0)) < D.pattern_key(dq)


def test_senior_boost_ranks_only_never_gates():
    senior = cand(league="Premier League", home="Arsenal", away="Chelsea")
    womens = cand(league="Women's Super League", home="Arsenal Women", away="Chelsea Women")
    youth = cand(league="Premier League 2", home="Arsenal U21", away="Chelsea U21")
    assert D.is_senior_mens("Premier League", "Arsenal", "Chelsea")
    assert not D.is_senior_mens("Women's Super League", "Arsenal", "Chelsea")
    assert not D.is_senior_mens("Premier League", "Arsenal U21", "Chelsea")
    assert not D.is_senior_mens("U18 Premier League", "Arsenal", "Chelsea")
    assert not D.is_senior_mens("Regional Under 19", "Arsenal", "Chelsea")
    # Equal C' -> the senior men's fixture ranks first (boost in the KEY)...
    assert D.pattern_key(senior) < D.pattern_key(womens)
    assert D.senior_mens_boost(senior) == D.SENIOR_PRIORITY_BOOST
    assert D.senior_mens_boost(youth) == 0
    # ...and the boost NEVER gates: both legs still pass G1-G7 identically.
    assert ok(senior) == ok(womens)


# --- §11: union gate (D4) ------------------------------------------------------------
def _union(**probs) -> dict:
    p = {"home": 0.62, "draw": 0.20, "away": 0.18, "over25": 0.66}
    p.update(probs)
    return cand(market_type="home_or_over25", label="Home or Over 2.5", side="home",
                probs=p)


def test_union_gate_requires_all_three_conditions():
    assert D.union_gate(_union()) == (True, None)
    ok_side, why = D.union_gate(_union(home=0.58))
    assert not ok_side and "0.6" in why                     # P(team) < 0.60
    ok_over, why = D.union_gate(_union(over25=0.60))
    assert not ok_over and "0.62" in why                    # P(O2.5) < 0.62
    ok_opp, why = D.union_gate(_union(home=0.62, away=0.63, over25=0.66))
    assert not ok_opp and "other" in why                    # not strictly > other
    ok_missing, why = D.union_gate(cand(market_type="home_or_over25", side="home", probs=None))
    assert not ok_missing and "missing" in why
    # Non-union legs are untouched by the union rule.
    assert D.union_gate(cand()) == (True, None)


# --- §11: stake, confidence, track ---------------------------------------------------
def test_stake_is_half_kelly_capped_at_5pct_and_never_negative():
    big = D.stake_pct_of(cand(p_ship=0.90, odds=1.50))      # raw half-Kelly 35%
    assert big == pytest.approx(5.0)                        # KELLY_CAP binds
    mid = D.stake_pct_of(cand(p_ship=0.55, odds=1.90))      # half-Kelly 2.5%
    assert mid == pytest.approx(2.5, abs=1e-6)
    dead = D.stake_pct_of(cand(p_ship=0.30, odds=2.10))     # negative Kelly -> 0
    assert dead == 0.0
    assert all(0.0 <= D.stake_pct_of(cand(p_ship=p, odds=o)) <= 5.0
               for p in (0.2, 0.5, 0.8, 0.99) for o in (1.2, 2.0, 5.0))


def test_confidence_formula_and_bounds():
    # 0.5*0.55 + 0.3*min(1, 4/6) + 0.2*0.82 = 0.639
    assert D.confidence_of(cand()) == pytest.approx(0.639)
    assert D.confidence_of(cand(p_ship=0.0, c=0, x=0, dqs=0.0)) == pytest.approx(0.0)
    assert D.confidence_of(cand(p_ship=1.5, c=99, dqs=100.0)) <= 1.0


def test_track_label_is_presentation_only():
    assert D.track_of(cand(odds=1.40, p_ship=0.80)) == "banker"
    assert D.track_of(cand()) == "value"


# --- §11: §8 tie + opposite-side conflict --------------------------------------------
def test_tie_within_tolerance_is_no_bet_conflicting_signals():
    a = cand(market_type="match_result", label="Home", side="home", market_id="1")
    b = cand(market_type="match_result_draw", label="Draw-ish twin", side="draw",
             market_id="9")                                  # identical numbers
    out = board([a, b])
    assert out["status"] == "NO_BET"
    assert out["no_bet"][0]["reason"] == "CONFLICTING_SIGNALS"
    assert "tied within" in out["no_bet"][0]["detail"]
    assert out["census"]["flags"].get("TIE") == 1


def test_opposite_sides_same_line_needs_two_family_gap_else_no_bet():
    home = cand(market_id="16", specifier="hcp=-0.5", side="home",
                label="AH Home -0.5", market_type="ah_home_minus05", c=4, x=1)
    away = cand(market_id="16", specifier="hcp=-0.5", side="away",
                label="AH Away +0.5", market_type="ah_away_plus05", c=3, x=0,
                p_ship=0.60, odds=2.30, q_fair=0.50)
    # |4 - 3| = 1 < 2 -> no defensible side -> NO BET.
    out = board([home, away])
    assert out["status"] == "NO_BET"
    assert out["no_bet"][0]["reason"] == "CONFLICTING_SIGNALS"
    assert "neither leads by 2+ families" in out["no_bet"][0]["detail"]
    # C' 5 v 3 -> the side with the 2-family gap wins and ships.
    home2 = {**home, "c": 5, "x": 0}
    out2 = board([home2, away])
    assert out2["status"] == "OK"
    assert len(out2["rows"]) == 1 and out2["rows"][0]["side"] == "home"


# --- §11: NO BET enum per fixture ------------------------------------------------------
def test_no_bet_betting_closed_by_status_clock_and_ban():
    out = board([], fixtures=[fx("F1", status="SKIPPED_STARTED")])
    assert out["no_bet"][0]["reason"] == "BETTING_CLOSED"
    # clock: kickoff 5 minutes away while the status still says ANALYZED
    soon = (NOW + timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
    out2 = board([], fixtures=[fx("F1", kickoffUtc=soon)])
    assert out2["no_bet"][0]["reason"] == "BETTING_CLOSED"
    assert "10" in out2["no_bet"][0]["detail"]
    # owner-banned ids are listed, never silently dropped
    out3 = D.select_board([], fixtures=[], banned=["F9"], now=NOW)
    assert out3["no_bet"][0]["reason"] == "BETTING_CLOSED"
    assert "banned by owner" in out3["no_bet"][0]["detail"]


def test_s5_window_is_a_risk_not_a_veto_between_10_and_60_min():
    soon = (NOW + timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    out = board([cand()], fixtures=[fx("F1", kickoffUtc=soon)])
    assert out["status"] == "OK" and len(out["rows"]) == 1


def test_no_bet_insufficient_data_for_empty_and_thin_feeds():
    for status in ("INSUFFICIENT_DATA", "NO_GRANULAR"):
        out = board([], fixtures=[fx("F1", status=status)])
        assert out["no_bet"][0]["reason"] == "INSUFFICIENT_DATA", status
    out2 = board([cand(dqs=60.0)])                       # G6 alone fails
    assert out2["no_bet"][0]["reason"] == "INSUFFICIENT_DATA"


def test_no_bet_odds_too_low_vs_no_positive_ev():
    # only G2 fails: p clears edge and EV even at 1.15 -> ODDS_TOO_LOW
    out = board([cand(odds=1.15, p_ship=0.92, q_fair=0.90)])
    assert out["no_bet"][0]["reason"] == "ODDS_TOO_LOW"
    # G3 fails (no edge vs implied) -> NO_POSITIVE_EV
    out2 = board([cand(p_ship=0.50, q_fair=0.50)])
    assert out2["no_bet"][0]["reason"] == "NO_POSITIVE_EV"
    # closest candidate = best by key ignoring value gates, explained with numbers
    why = out["no_bet"][0]["closest_candidate"]["why_rejected"]
    assert "1.15" in why and "1.19" in why and "G2" in why


def test_no_bet_conflicting_signals_from_g7_alone():
    out = board([cand(c=4, x=2)])
    assert out["no_bet"][0]["reason"] == "CONFLICTING_SIGNALS"
    assert "G7" in out["no_bet"][0]["closest_candidate"]["why_rejected"]


def test_no_bet_no_market_passed_gates_for_a_bare_fixture():
    out = board([], fixtures=[fx("F1")])
    assert out["status"] == "NO_BET"
    assert out["no_bet"][0]["reason"] == "NO_MARKET_PASSED_GATES"
    assert out["reason"].startswith("NO_MARKET_PASSED_GATES")


# --- §11: board shape ----------------------------------------------------------------
def test_ceiling_39_is_never_padded_and_cut_picks_show_as_reserves():
    cands, fxs = [], []
    for i in range(45):
        fid = f"F{i:02d}"
        fxs.append(fx(fid, home=f"Home{i}", away=f"Away{i}"))
        cands.append(cand(fixture_id=fid, home=f"Home{i}", away=f"Away{i}"))
    out = D.select_board(cands, fixtures=fxs, now=NOW, ceiling=39)
    assert out["status"] == "OK"
    assert len(out["rows"]) == 39
    assert out["census"]["ceiling_cut"] == 6
    assert len(out["no_bet"]) == 6
    e = out["no_bet"][0]
    assert e["reason"] == "NO_MARKET_PASSED_GATES" and "ceiling" in e["detail"]
    assert e["reserve"]["fixture_id"] not in {r["fixture_id"] for r in out["rows"]}
    assert {d["reason"] for d in out["dropped"]} == {"slate_full"}


def test_board_orders_by_pattern_key_across_fixtures():
    weak = cand(fixture_id="F1", home="A", away="B", c=4, x=1)
    strong = cand(fixture_id="F2", home="C", away="D", c=6, x=0)
    out = D.select_board([weak, strong],
                         fixtures=[fx("F1", home="A", away="B"), fx("F2", home="C", away="D")],
                         now=NOW)
    assert [r["fixture_id"] for r in out["rows"]] == ["F2", "F1"]


def test_hard_rules_never_ship_and_land_in_the_gated_census():
    under = cand(market_type="under25", label="Under 2.5", side="under", is_under=True)
    out = board([under])
    assert out["rows"] == []
    assert out["census"]["gated"].get("under_never_ships") == 1
    assert "Under never ships" in out["no_bet"][0]["closest_candidate"]["why_rejected"]
    un = cand(tally={"uncomputable": True})
    out2 = board([un])
    assert out2["rows"] == []
    assert out2["census"]["gated"].get(claims.UNCOMPUTABLE_SIGNALS) == 1
    cards = cand(market_type="cards_over_3_5", label="Cards Over 3.5")
    out3 = board([cards])
    assert out3["rows"] == []
    assert out3["census"]["gated"].get(claims.UNSETTLEABLE_MARKET) == 1


def test_every_fixture_gets_exactly_one_pick_or_no_bet():
    fxs = [fx("F1"), fx("F2", status="SKIPPED_STARTED"), fx("F3", status="INSUFFICIENT_DATA"),
           fx("F4"), fx("F5", status="NO_GRANULAR")]
    cands = [cand(fixture_id="F1"), cand(fixture_id="F4", p_ship=0.50, q_fair=0.50)]
    out = D.select_board(cands, fixtures=fxs, banned=["F6"], now=NOW)
    picked = {r["fixture_id"] for r in out["rows"]}
    nobet = {e["fixture_id"] for e in out["no_bet"]}
    assert picked | nobet == {"F1", "F2", "F3", "F4", "F5", "F6"}
    assert not (picked & nobet)
    assert len(picked) == 1 and len(nobet) == 5


def test_supported_tier_row_when_no_money_pick():
    c = cand(c=5, x=0, p_ship=0.50, q_fair=0.50)      # fails G3 only -> no money pick
    out = board([c])
    assert out["status"] == "NO_BET"
    assert len(out["supported"]) == 1
    s = out["supported"][0]
    assert s["track"] == "supported" and s["tier"] == "supported"
    assert s["stake_pct"] == 0.0 and s["c"] == 5 and s["x"] == 0
    # C'=4 (below 5) or X'>0 never becomes a supported row.
    out2 = board([cand(c=4, x=0, p_ship=0.50, q_fair=0.50)])
    assert out2["supported"] == []
    out3 = board([cand(c=5, x=1, p_ship=0.50, q_fair=0.50)])
    assert out3["supported"] == []


def test_row_carries_directive_evidence_and_propagates_risks():
    out = board([cand(risks=["policy: G1 divergence 15.2pp vs market fair >= 15pp (value)"])])
    r = out["rows"][0]
    for k in ("pattern_key", "gates", "confidence", "kelly_fraction", "stake_pct",
              "edge_implied", "implied", "risks", "ev_used"):
        assert k in r, k
    assert all(r["gates"][g]["ok"] for g in D.GATE_ORDER)
    assert r["risks"][0].startswith("policy:")
    assert r["stake_pct"] <= 5.0 and r["confidence"] <= 1.0



