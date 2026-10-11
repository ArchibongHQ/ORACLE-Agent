"""P4 tests: Selection v3 (selection.py) + S6 staking (staking.py).

Covers the plan §4.6 P4 invariants (<= 39, no Under, one per fixture, stake
caps, Supported never in the money rows, Value precedence) and the §4.3
required test: a vetoed away pick falls through to the fixture's qualifying
home-side leg.
"""
from __future__ import annotations

import inspect

import pytest

from . import selection as S
from . import staking as K


@pytest.fixture(autouse=True)
def _legacy_mode(monkeypatch):
    """[2026-10-08 WS5 §7 item 5] The S1 bands / S6 staking curve asserted here
    are the legacy policy — pinned to ORACLE_SELECTION_MODE=legacy (plus the
    import-time `candidates._MODE` cache). Directive stakes: half-Kelly ≤ 5%,
    test_directive_select.py."""
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    from . import candidates as _cand
    monkeypatch.setattr(_cand, "_MODE", ("legacy",))


def cand(fx="F1", mt="dc_1x", label=None, odds=1.80, p=0.60, q=0.56, ev=None,
         margin=0.05, c=3, x=0, dqs=80, is_under=False, gate_reasons=None, **kw) -> dict:
    d = {"fixture_id": fx, "market_type": mt, "label": label or f"{fx}:{mt}",
         "odds": odds, "p_ship": p, "q_fair": q,
         "ev_ship": p * odds - 1 if ev is None else ev, "margin": margin,
         "edge": p - q, "c": c, "x": x, "dqs": dqs, "is_under": is_under,
         "gate_reasons": gate_reasons or [], "kickoff_utc": "2026-10-04T15:00:00Z"}
    d.update(kw)
    return d


def banker(fx="B1", **kw) -> dict:
    # EV +0.4%: below the Value 1% floor, inside the Banker band -> Banker only
    base = dict(fx=fx, mt="dc_1x", odds=1.255, p=0.80, q=0.785, c=4, margin=0.05,
                sample_n={"home": 8, "away": 8}, data_sources=3)
    base.update(kw)
    return cand(**base)


# --- S1 tracks --------------------------------------------------------------
def test_value_track_passes_and_bars_bite():
    assert S.evaluate(cand())["track"] == "value"
    assert S.evaluate(cand(odds=3.6, p=0.55, q=0.27))["track"] is None      # odds band
    assert S.evaluate(cand(p=0.49, q=0.47))["track"] is None                # p >= 0.50
    assert S.evaluate(cand(p=0.60, q=0.59, edge=0.01))["track"] is None     # edge 1.5pp
    assert S.evaluate(cand(c=1))["track"] is None                           # C' >= 2
    assert S.evaluate(cand(margin=0.13))["track"] is None                   # margin 12%
    assert S.evaluate(cand(p=0.60, q=0.40))["track"] is None                # divergence 15pp
    assert S.evaluate(cand(odds=1.60, p=0.63, q=0.61))["track"] is None     # EV 0.8% < 2% band floor


def test_unknown_margin_flagged_not_vetoed():
    out = S.select_board([cand(margin=None)])
    assert out["rows"][0]["margin_unknown"] is True


def test_banker_track_and_tolerance():
    assert S.evaluate(banker())["track"] == "banker"
    # EV -0.4% is inside the -0.5% tolerance
    assert S.evaluate(banker(odds=1.245, p=0.80, q=0.785))["track"] == "banker"
    assert S.evaluate(banker(odds=1.24, p=0.80, q=0.785))["track"] is None  # EV -0.8%
    assert S.evaluate(banker(c=2))["track"] is None                          # C' >= 3
    assert S.evaluate(banker(margin=0.11))["track"] is None                  # margin 10%
    assert S.evaluate(banker(sample_n={"home": 4, "away": 9}))["track"] is None
    assert not S.passes_track(banker(odds=1.50), "banker")[0]                # odds band


def test_value_outranks_banker_when_both_pass():
    # odds 1.40, p .80 -> value EV 12% > 2% floor; banker also passes
    c = banker(odds=1.40, p=0.80, q=0.785)
    assert S.passes_track(c, "banker")[0] and S.evaluate(c)["track"] == "value"


def test_value_ahead_of_banker_on_equal_rank_key():
    # Identical legs except the track: the sort tie-break seats Value first.
    rv = {**cand(fx="F"), "track": "value", "rank_key": 0.05}
    rb = {**cand(fx="F"), "track": "banker", "rank_key": 0.05}
    assert sorted([rb, rv], key=S._sort_key)[0]["track"] == "value"


# --- vetoes ----------------------------------------------------------------
def test_tally_contradiction_veto():
    out = S.select_board([cand(c=3, x=2)])
    assert out["status"] == "NO_BET"
    assert out["dropped"][0]["reason"] == "tally_contradiction"
    assert S.select_board([cand(c=1, x=2)])["rows"] == []
    assert S.select_board([cand(c=3, x=1)])["rows"]  # X'=1 <= C' is not a veto


def test_veto_drops_candidate_not_fixture_la_roche():
    """§4.3 required: La Roche away pick vetoed; the home-side leg still ships."""
    away = cand(fx="LaRoche", mt="ah_away_plus05", label="AH Away +0.5", odds=2.00,
                p=0.56, q=0.50, c=1, x=3)            # best raw EV, but vetoed
    home = cand(fx="LaRoche", mt="ah_home_minus05", label="AH Home -0.5", odds=1.75,
                p=0.60, q=0.565, c=4, x=0)
    out = S.select_board([away, home])
    assert [r["label"] for r in out["rows"]] == ["AH Home -0.5"]
    assert any(d["reason"] == "tally_contradiction" and d["label"] == "AH Away +0.5"
               for d in out["dropped"])


def test_gate_reasons_block_candidate():
    out = S.select_board([cand(gate_reasons=["G5 dc12 draw>30%"])])
    assert out["rows"] == [] and out["dropped"][0]["reason"] == "gate"


# --- rule 2: Under never ships ---------------------------------------------
@pytest.mark.parametrize("mt,flag", [("under25", True), ("under25", False), ("fh_under15", False),
                                     ("team_home_under15", False), ("over25", True),
                                     ("bh_under15_yes", False),
                                     ("home_or_under25", False)])
def test_no_under_ever_ships(mt, flag):
    c = cand(mt=mt, is_under=flag, c=6, x=0)
    out = S.select_board([c])
    assert out["rows"] == [] and out["supported"] == []


def test_both_halves_under_no_is_not_an_under():
    """"Both Halves Under 1.5 - No" = one half reaches 2+ goals: an Over-type claim (owner list)."""
    assert not S.is_under_goals(cand(mt="bh_under15_no", is_under=False))


# --- rule 4: 1X2 last resort ------------------------------------------------
def test_one_x_two_needs_dqs_and_model():
    assert S.select_board([cand(mt="match_result", dqs=65)])["rows"] == []
    assert S.select_board([cand(mt="match_result", dqs=75, p_model=0.48)])["rows"] == []
    assert S.select_board([cand(mt="match_result", dqs=75)])["rows"]


def test_one_x_two_is_last_resort_within_fixture():
    x12 = cand(mt="match_result", label="1X2", odds=1.90, p=0.60, q=0.50, c=5)  # huge EV
    dc = cand(mt="dc_1x", label="DC", odds=1.50, p=0.70, q=0.66, c=2)           # small EV
    assert S.select_board([x12, dc])["rows"][0]["label"] == "DC"


# --- S4 ---------------------------------------------------------------------
def test_one_per_fixture_best_rank_with_tally_multiplier():
    a = cand(mt="dc_1x", label="A", odds=1.80, p=0.60, q=0.56, ev=0.080, c=2)    # 0.08*1.10=.088
    b = cand(mt="btts_yes", label="B", odds=1.80, p=0.60, q=0.56, ev=0.075, c=6)  # .075*1.30=.0975
    out = S.select_board([a, b])
    assert [r["label"] for r in out["rows"]] == ["B"]


def test_dnb_edge_is_conditional_not_win_or_push():
    """Regression (finding 3): model win .4464 / draw .28 / lose .2736 -> DNB
    home p_ship = P(win|no push) = .62; market fair (conditional) .625. Edge
    must be -0.5pp, not the +10pp you get from P(win or push)=.7264 - .625.
    A stale unconditional ``edge`` key on the payload is ignored."""
    win, draw, lose = 0.4464, 0.28, 0.2736
    p_ship = win / (win + lose)
    assert p_ship == pytest.approx(0.62)
    # odds 1.70 keeps EV (+3.9%) above the floor so the EDGE bar alone blocks it
    c = cand(fx="D", mt="dnb_home", side="home", odds=1.70, p=p_ship, q=0.625,
             p_push=draw, ev=(1 - draw) * (p_ship * 1.70 - 1), c=4, edge=0.10)
    assert S._edge(c) == pytest.approx(-0.005)
    assert S.ship_ev(c) > 0.02
    v = S.evaluate(c)
    assert v["track"] is None and "edge -0.50pp" in v["detail"]
    assert S.select_board([c])["rows"] == []


def test_s2_never_substitutes_opposite_sides():
    """Finding 4: x2 EV 4% C'2 X'1 (rank .042) vs 1x EV 3.8% C'6 X'0 (rank
    .0494) are different sides — both survive S2; S4 keeps 1x by rank."""
    x2 = cand(fx="F", mt="dc_x2", side="away", label="X2", odds=1.60, p=0.65, q=0.62,
              ev=0.04, c=2, x=1)
    one_x = cand(fx="F", mt="dc_1x", side="home", label="1X", odds=1.60, p=0.649, q=0.62,
                 ev=0.038, c=6, x=0)
    out = S.select_board([x2, one_x])
    assert not any(d["reason"] == "expression_substituted" for d in out["dropped"])
    assert [r["label"] for r in out["rows"]] == ["1X"]
    assert [d["label"] for d in out["dropped"] if d["reason"] == "fixture_cap"] == ["X2"]
    # side inferred from market_type when the payload omits it
    a = {k: v for k, v in x2.items() if k != "side"}
    b = {k: v for k, v in one_x.items() if k != "side"}
    assert S.side_of(a) == "away" and S.side_of(b) == "home"
    assert S.side_of(cand(mt="ah_away_plus1")) == "away"
    assert S.side_of(cand(mt="ah_home_plus1")) == "home"


def test_s2_same_side_winner_by_rank_key_not_raw_ev():
    hi_ev = cand(fx="F", mt="dc_1x", side="home", label="DC1X", odds=1.60, p=0.65, q=0.62,
                 ev=0.04, c=2, x=1)                       # rank .042
    hi_rank = cand(fx="F", mt="ah_home_plus05", side="home", label="AH+0.5", odds=1.60,
                   p=0.649, q=0.62, ev=0.038, c=6, x=0)   # rank .0494
    out = S.select_board([hi_ev, hi_rank])
    assert [r["label"] for r in out["rows"]] == ["AH+0.5"]
    assert any(d["reason"] == "expression_substituted" and d["label"] == "DC1X"
               for d in out["dropped"])
    assert out["rows"][0]["alternative"][0]["label"] == "DC1X"


def test_league_cap_cut_fixture_not_readmitted_as_supported():
    """Finding 12: a fixture that passed S1 but was cut by the family cap must
    not reappear in the Supported tier (all legs here are C'>=5, X'=0)."""
    cs = [cand(fx=f"F{i}", league="X", c=5) for i in range(7)]
    out = S.select_board(cs)
    assert len(out["rows"]) == 6 and out["census"]["league_family_cap"] == 1
    assert out["supported"] == []


def test_output_rows_carry_contract_keys():
    keys = {"fixture_id", "market_type", "label", "side", "odds", "p_ship", "p_push", "q_fair",
            "edge", "ev_ship", "margin", "c", "x", "dqs", "is_under", "is_pivot", "gate_reasons",
            "kickoff_utc", "track", "tier", "rank_key", "ev_used", "margin_unknown", "stake_pct"}
    c = cand()
    del c["edge"]
    out = S.select_board([c, sup(fx="S")])
    for r in out["rows"] + out["supported"]:
        assert keys <= set(r), keys - set(r)
        assert r["p_push"] == 0.0 and r["is_pivot"] is False
        assert isinstance(r["gate_reasons"], list)


def test_ceiling_never_padded_and_no_bet():
    out = S.select_board([cand(fx=f"F{i}") for i in range(50)])
    assert len(out["rows"]) == 39 and out["census"]["slate_full"] == 11
    out = S.select_board([cand(fx=f"F{i}") for i in range(3)])
    assert len(out["rows"]) == 3
    out = S.select_board([])
    assert out == {**out, "rows": [], "status": "NO_BET"} and out["reason"]


def test_league_family_cap():
    out = S.select_board([cand(fx=f"F{i}", league="X") for i in range(8)])
    assert len(out["rows"]) == 6 and out["census"]["league_family_cap"] == 2


def test_order_independent():
    cs = [cand(fx=f"F{i}", odds=1.6 + i / 20, p=0.70, q=0.62) for i in range(10)]
    a = [r["label"] for r in S.select_board(cs)["rows"]]
    b = [r["label"] for r in S.select_board(list(reversed(cs)))["rows"]]
    assert a == b


# --- §4.3a Supported tier ---------------------------------------------------
def sup(fx="S1", **kw):
    base = dict(fx=fx, mt="dc_1x", odds=1.50, p=0.66, q=0.66, ev=-0.01, c=5, x=0)
    base.update(kw)
    return cand(**base)


def test_supported_tier_basic():
    out = S.select_board([sup()])
    assert out["status"] == "NO_BET" and out["rows"] == []
    assert len(out["supported"]) == 1
    r = out["supported"][0]
    assert r["track"] == r["tier"] == "supported" and r["stake_pct"] == 0.0
    assert r["ev_used"] < 0  # real EV shown, not hidden


def test_supported_excluded_by_any_contradiction_or_low_c():
    assert S.select_board([sup(x=1)])["supported"] == []
    assert S.select_board([sup(c=4)])["supported"] == []
    assert S.select_board([sup(gate_reasons=["S5 kickoff"])])["supported"] == []


def test_supported_respects_min_shippable_odds():
    # [P8 review] 24/28 golden Supported rows were Over 1.5, some at 1.08: the
    # 1.15 shippable floor is a rule gate, so it binds the Supported tier too.
    assert S.select_board([sup(odds=1.08)])["supported"] == []
    assert S.select_board([sup(odds=1.14)])["supported"] == []
    assert len(S.select_board([sup(odds=S.MIN_SHIPPABLE_ODDS)])["supported"]) == 1
    # a sub-floor leg yields to the fixture's next Supported leg at/above it
    out = S.select_board([sup(label="lo", odds=1.08, margin=0.01), sup(label="ok", mt="btts_yes", odds=1.50)])
    assert [r["label"] for r in out["supported"]] == ["ok"]


def test_supported_only_on_fixtures_without_value_pick():
    out = S.select_board([cand(fx="F1"), sup(fx="F1", mt="btts_yes")])
    assert len(out["rows"]) == 1 and out["supported"] == []


def test_supported_one_per_fixture_ranked_c_margin_ev():
    a = sup(label="a", c=6, margin=0.08)
    b = sup(label="b", mt="btts_yes", c=6, margin=0.04)
    d = sup(label="d", mt="over15", c=5, margin=0.01)
    out = S.select_board([a, b, d])
    assert [r["label"] for r in out["supported"]] == ["b"]


def test_value_precedence_and_combined_ceiling():
    money = [cand(fx=f"V{i}") for i in range(37)]
    sups = [sup(fx=f"S{i}") for i in range(5)]
    out = S.select_board(sups + money)
    assert len(out["rows"]) == 37 and len(out["supported"]) == 2
    assert out["census"]["supported_cut_by_ceiling"] == 3
    money = [cand(fx=f"V{i}") for i in range(45)]
    out = S.select_board(money + sups)
    assert len(out["rows"]) == 39 and out["supported"] == []


# --- invariants over a mixed slate -----------------------------------------
def test_invariants_mixed_slate():
    cs = []
    for i in range(30):
        cs += [cand(fx=f"F{i}", odds=1.7 + (i % 5) / 10, p=0.66, q=0.60, c=2 + i % 4),
               cand(fx=f"F{i}", mt="under25", is_under=True, c=6),
               banker(fx=f"F{i}"),
               sup(fx=f"G{i}", c=5 + i % 3)]
    out = S.select_board(cs)
    rows, sups = out["rows"], out["supported"]
    assert len(rows) + len(sups) <= 39
    fx = [r["fixture_id"] for r in rows + sups]
    assert len(fx) == len(set(fx))
    assert not any(S.is_under_goals(r) for r in rows + sups)
    assert all(r["track"] in ("value", "banker") for r in rows)
    assert all(r["track"] == "supported" and r["stake_pct"] == 0 for r in sups)
    for r in rows:
        cap = K.S6_VALUE_STAKE_CAP_PCT if r["track"] == "value" else K.S6_BANKER_STAKE_PCT
        assert 0 <= r["stake_pct"] <= cap


# --- staking -----------------------------------------------------------------
def test_stake_value_quarter_kelly_capped():
    # p .60 @ 2.0: full Kelly .20 -> quarter 5% -> capped 2%
    assert K.stake_pct_v3("value", 0.60, 2.0) == 2.0
    # p .55 @ 1.90: f* = (1.045-1)/.9 = .05 -> quarter 1.25%
    assert K.stake_pct_v3("value", 0.55, 1.90) == pytest.approx(1.25)
    assert K.stake_pct_v3("value", 0.40, 2.0) == 0.0


def test_stake_banker_pivot_supported():
    assert K.stake_pct_v3("banker", 0.9, 1.3) == 0.5
    assert K.stake_pct_v3("value", 0.6, 2.0, is_pivot=True, ledger_n=10) == 0.25
    assert K.stake_pct_v3("value", 0.6, 2.0, is_pivot=True, ledger_n=50) == 2.0
    assert K.stake_pct_v3("supported", 0.9, 2.0) == 0.0
    with pytest.raises(ValueError):
        K.stake_pct_v3("bogus", 0.5, 2.0)


def test_push_aware_kelly_and_dnb_stake():
    assert K.push_aware_kelly(0.5, 0.0, 2.2) == pytest.approx(K.full_kelly(0.5, 2.2))
    # Updated for the canonical contract (p_ship = P(win | no push)); the old
    # test passed the unconditional P(win or push)=.509. Capljina-style: win
    # .259, push .25 -> p_ship = .259/.75 = .3453 at 2.20 is -EV -> 0 stake.
    p_cond = 0.259 / 0.75
    assert K.stake_pct_v3("value", p_cond, 2.20, p_push=0.25) == 0.0
    ev = (1 - 0.25) * (p_cond * 2.20 - 1)            # == .259*2.20 + .25 - 1
    assert ev == pytest.approx(0.259 * 2.20 + 0.25 - 1)
    assert K.push_prob_from_ev("dnb_away", p_cond, 2.20, ev) == pytest.approx(0.25)
    assert K.push_prob_from_ev("over25", 0.6, 2.0, 0.1) == 0.0


def test_stake_uses_conditional_p_ship_and_explicit_push():
    # win .45 / draw .28 / lose .27 -> DNB home p_ship = .45/.72 = .625, push .28
    p_ship, pp, odds = 0.45 / 0.72, 0.28, 1.80
    p_win = p_ship * (1 - pp)
    assert p_win == pytest.approx(0.45)
    expected = min(2.0, K.push_aware_kelly(p_win, pp, odds) * 0.25 * 100)
    assert expected > 0
    assert K.stake_pct_v3("value", p_ship, odds, p_push=pp) == pytest.approx(expected)


def test_pivot_stake_never_zero_on_p_semantics():
    # A pivot leg (whole-line AH, conditional p_ship) stakes 0.25% flat while
    # the ledger is thin, and a +EV one still stakes > 0 once n >= 50.
    assert K.stake_pct_v3("value", 0.62, 1.75, is_pivot=True, ledger_n=0, p_push=0.28) == 0.25
    assert K.stake_pct_v3("banker", 0.85, 1.30, is_pivot=True, ledger_n=49, p_push=0.2) == 0.25
    assert K.stake_pct_v3("value", 0.62, 1.75, is_pivot=True, ledger_n=50, p_push=0.28) > 0
    piv = cand(fx="P", mt="ah_home_minus1", side="home", odds=1.75, p=0.62, q=0.595,
               p_push=0.28, ev=(1 - 0.28) * (0.62 * 1.75 - 1), c=3, is_pivot=True)
    out = S.select_board([piv])
    assert out["rows"] and out["rows"][0]["stake_pct"] == 0.25


def test_push_capable_market():
    assert K.is_push_capable_market("dnb_home")
    assert K.is_push_capable_market("ah_away_plus1")
    assert K.is_push_capable_market("ah_home_minus2")
    assert not K.is_push_capable_market("ah_away_plus05")
    assert not K.is_push_capable_market("ah_home_minus15")


def test_quarter_ah_is_push_capable_and_digits_use_the_ladder_table():
    """[2026-10-04] Quarter rungs refund half the stake on one leg, so they are
    push-capable. "25" is the 2.25 quarter line (not 2.5, which never pushes)."""
    for mt in ("ah_home_minus025", "ah_away_plus025", "ah_home_plus075",
               "ah_away_minus075", "ah_home_minus25", "ah_away_plus25"):
        assert K.is_push_capable_market(mt), mt
    assert not K.is_push_capable_market("ah_home_minus35")   # 3.5 half line
    assert not K.is_push_capable_market("ah_home_plus4")     # not a ladder rung
    assert K.ah_line_of("ah_away_minus25") == ("away", -2.25)
    assert K.ah_line_of("ah_home_plus35") == ("home", 3.5)
    assert K.ah_line_of("ah_home_plus075") == ("home", 0.75)


def test_ah_digit_table_matches_ts_source_and_contract_labels():
    """The Python table is the TS ``AH_ABS_LINE_BY_DIGITS`` and agrees with every
    contract AH label ("AH Home -2.25") -- parity read from source, not copied."""
    import json
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    ts = (root / "packages/engine/src/marketsV3/oracleBetMarketEngine.ts").read_text("utf-8")
    block = re.search(r"AH_ABS_LINE_BY_DIGITS: Record<string, number> = \{(.*?)\};", ts, re.S)
    assert block is not None
    ts_table = {k: float(v) for k, v in re.findall(r'"(\d+)":\s*([\d.]+)', block.group(1))}
    assert ts_table == K.AH_ABS_LINE_BY_DIGITS
    contract = json.loads((root / "contract/market_types.json").read_text("utf-8"))
    rows = contract if isinstance(contract, list) else next(
        v for v in contract.values() if isinstance(v, list))
    seen = 0
    for row in rows:
        mt = row.get("type", "")
        if not mt.startswith("ah_"):
            continue
        m = re.fullmatch(r"AH (Home|Away) ([+-]\d+(?:\.\d+)?)", row["label"])
        assert m is not None, row
        assert K.ah_line_of(mt) == (m.group(1).lower(), float(m.group(2))), mt
        seen += 1
    # 36 pre-2026-10-07 + the four AH ±2.5 types ("250" digit code).
    assert seen == 40


def test_push_capable_ev_never_loosened():
    c = cand(mt="dnb_away", odds=2.20, p=0.509, q=0.45, ev=0.12)  # payload claims +12%
    assert S.ship_ev(c) == pytest.approx(0.509 * 2.2 - 1)
    c = cand(mt="dnb_away", odds=2.20, p=0.509, q=0.45, ev=-0.10)
    assert S.select_board([c])["rows"] == []


def test_no_calibration_factor_anywhere():
    for fn in (K.stake_pct_v3, S.select_board):
        assert not any("calib" in p for p in inspect.signature(fn).parameters)


def test_grade_row_and_strength_index():
    assert K.grade_row(5, 4, 4, "A", price_vs_fair=0.05) == "A"
    assert K.grade_row(5, 2, 4, "A") == "B"
    assert K.grade_row(6, 1, 6, "A") == "C"
    assert K.grade_row(4, 3, 3, "C") == "B"
    assert K.grade_row(4, 3, 3, "D") == "C"
    assert K.grade_row(3, None, None, "A") == "C"
    assert K.grade_row(6, 6, 6, "A", negative_modifier="key player out") == "C"
    assert K.grade_row(6, 6, 6, "A", is_corners=True) == "C"
    assert K.bind_stake_grade("A", 1.9, False) == 1.5
    assert K.bind_stake_grade("C", 1.0, True) == 0.25
    assert K.tally_score_to_count(2.5) == 3 and K.tally_score_to_count(None) == 0
    rows = [{"grade": "B", "indicator_count": 5, "stake_pct": 1, "book_odds": 1.8},
            {"grade": "A", "indicator_count": 5, "stake_pct": 1, "book_odds": 1.9},
            {"grade": "B", "indicator_count": 5, "stake_pct": 1, "book_odds": 1.6}]
    out = K.strength_index(rows)
    assert [r["book_odds"] for r in out] == [1.9, 1.6, 1.8] and rows[0]["book_odds"] == 1.8


# --- Phase 5: selection integrity (R6, R12) ----------------------------------
def test_same_claim_dedupe_dnb_and_ah05_style_pairs_keep_one_row():
    """R12: two expressions of one bet never both rank.

    AH +0.5 home and DC 1X are the same claim (home not to lose); the higher
    push-aware EV survives as `expression_substituted`, the worse price never
    wins. (DNB ≡ AH 0 needs no dedupe: AH 0 already maps to the `dnb_*` token
    upstream in `market_map`, so the pair cannot co-occur — asserted here.)
    """
    from .market_map import map_market
    assert map_market("16", "hcp=0", "Home (0)", market_name="Asian Handicap").market_type == "dnb_home"
    from . import gates_policy as G
    assert G.is_overish("over25") and not G.is_overish("dc_1x")
    pool = [
        cand(fx="F1", mt="ah_home_plus05", odds=1.90, p=0.60, q=0.55, ev=0.05),
        cand(fx="F1", mt="dc_1x", odds=1.40, p=0.72, q=0.68, ev=0.03),
    ]
    out = S.select_board(pool)
    assert [r["market_type"] for r in out["rows"]] == ["ah_home_plus05"]
    reasons = [d["reason"] for d in out["dropped"]]
    assert "expression_substituted" in reasons


def test_same_claim_dedupe_is_side_aware():
    """`ah_home_plus05` and `ah_away_plus05` are opposite sides of different
    claims and must NEVER substitute for each other."""
    pool = [
        cand(fx="F1", mt="ah_home_plus05", odds=1.90, p=0.60, q=0.55, ev=0.05),
        cand(fx="F2", mt="ah_away_plus05", odds=1.90, p=0.60, q=0.55, ev=0.05),
    ]
    out = S.select_board(pool)
    assert sorted(r["market_type"] for r in out["rows"]) == ["ah_away_plus05", "ah_home_plus05"]


def test_old_over_heavy_board_trips_direction_skew():
    """R6: the 2026-10-05 shape — 7 of 9 Overs (78%) — trips
    `directionSkewTripped`, which is what gates the C>=3 tighten."""
    from . import gates_policy as G
    rows = ([{"market_type": "over25"}] * 7 + [{"market_type": "dc_1x"}] * 2)
    r = G.slate_sanity(rows, 0)
    assert r["directionSkewTripped"] is True
    assert r["majoritySide"] == "over"
    assert r["action"] == "flag"
    # ...while a balanced board does not trip.
    even = [{"market_type": "over25"}] * 5 + [{"market_type": "dc_1x"}] * 5
    r2 = G.slate_sanity(even, 0)
    assert r2["directionSkewTripped"] is False
    assert r2["action"] == "ok"


def test_skew_tighten_drops_thin_majority_rows_and_nothing_else():
    """§5.3: on a tripped board, majority-side rows need C >= 3. The minority
    side is untouched at any C, majority rows at C >= 3 stay, and drops carry
    the `skew_tighten` reason. A non-tripped board passes through whole."""
    from . import gates_policy as G
    rows = ([{"fixture_id": f"O{i}", "label": f"O{i}", "market_type": "over25", "c": 2}
             for i in range(8)] +
            [{"fixture_id": "S1", "label": "S1", "market_type": "dc_1x", "c": 2}])
    sanity = G.slate_sanity(rows, 0)
    assert sanity["directionSkewTripped"] is True  # 8/9 overs
    kept, drops = G.tighten_skewed_board(rows, sanity)
    assert len(kept) == 1 and kept[0]["fixture_id"] == "S1"  # minority survives at C=2
    assert len(drops) == 8 and all(d["reason"] == "skew_tighten" for d in drops)

    strong = ([{"fixture_id": f"O{i}", "label": f"O{i}", "market_type": "over25", "c": 4}
               for i in range(8)] +
              [{"fixture_id": "S1", "label": "S1", "market_type": "dc_1x", "c": 2}])
    kept2, drops2 = G.tighten_skewed_board(strong, G.slate_sanity(strong, 0))
    assert len(kept2) == 9 and drops2 == []  # corroborated majority stays

    calm = ([{"fixture_id": f"O{i}", "label": f"O{i}", "market_type": "over25", "c": 1}
             for i in range(5)] +
            [{"fixture_id": f"S{i}", "label": f"S{i}", "market_type": "dc_1x", "c": 1}
             for i in range(5)])
    assert G.slate_sanity(calm, 0)["directionSkewTripped"] is False
    kept3, drops3 = G.tighten_skewed_board(calm, G.slate_sanity(calm, 0))
    assert kept3 == calm and drops3 == []  # untripped: flagging never removes
