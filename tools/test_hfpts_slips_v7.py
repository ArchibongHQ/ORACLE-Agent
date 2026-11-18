"""Tests for tools/hfpts_slips_v7.py on synthetic legs (no engine, no files)."""
from tools import hfpts_slips_v7 as S7


def leg(eid, key="a", odds=1.5, fc=0.75, edge=0.05, unc=0.02, *, fam="Goals O/U", reg=None, senior=True, w=1.0,
        ko="2026-11-11T15:00:00Z", dog=False, gradeable=None, mid=None, push=0.0):
    d = {"eventId": str(eid), "key": key, "fam": fam, "theme_fam": fam, "odds": odds, "senior": senior, "ko": ko,
         "p_hat": 0.6, "p_win": 0.6, "p_notlose": 0.6 + push, "p_push": push, "p_mkt": 0.6, "dog_or_draw": dog,
         "mid": mid or "18", "fair_chance": fc, "edge": edge, "uncertainty": unc, "evidence_weight": w,
         "fair_source": "grid", "evidence_ok": True,
         "reliability": {"won": 71, "n": 100, "flagged": False}}
    if reg:
        d["registry_family"] = reg
    if gradeable is not None:
        d["gradeable"] = gradeable
    return d


def keys(legs):
    return [(r["eventId"], r["key"]) for r in legs]


# ------------------------------------------------------------------ value test
def test_no_price_floor_or_ceiling():
    legs = [leg(1, odds=1.05, fc=0.97, edge=0.02, unc=0.01), leg(2, odds=5.0, fc=0.25, edge=0.25, unc=0.10)]
    out, _ = S7.build_evidence40(legs)
    assert {r["eventId"] for r in out} == {"1", "2"}


def test_edge_must_clear_k_times_uncertainty():
    assert S7.qualifies(leg(1, edge=0.05, unc=0.05))
    assert not S7.qualifies(leg(1, edge=0.049, unc=0.05))
    assert not S7.qualifies(leg(1, edge=0.049, unc=0.05), {"k_required": 1.0})
    assert S7.qualifies(leg(1, edge=0.049, unc=0.05), {"k_required": 0.9})
    assert not S7.qualifies(leg(1, edge=-0.01, unc=0.0))       # negative value never qualifies


def test_value_gate_off_ranks_instead_of_gating():
    """Owner 18 Nov: value_gate false = no edge test; any gradeable, priced, modelled leg qualifies."""
    off = {"value_gate": False}
    assert S7.qualifies(leg(1, edge=-0.20, unc=0.05), off)
    assert not S7.qualifies(leg(1, edge=0.5, gradeable=False), off)      # ungradeable still out
    assert not S7.qualifies(leg(1, odds=1.0), off)                       # unpriced still out
    legs = [leg(i, edge=-0.05 * i, w=1.0) for i in range(1, 46)]
    out, _ = S7.build_evidence40(legs, dict(off, family_cap_share=1.0))
    assert len(out) == 40                                                 # max, one leg per fixture


def test_missing_model_fields_never_fall_back_to_the_price():
    plain = {"eventId": "1", "key": "a", "odds": 1.5, "senior": True, "p_hat": 0.9, "p_win": 0.9, "p_notlose": 0.9,
             "ko": "2026-11-11T15:00:00Z", "fam": "BTTS", "theme_fam": "BTTS"}
    out, why = S7.build_evidence40([plain])
    assert out == [] and "never filled from the price" in why
    assert S7.build_theme([plain], "BTTS_GG")[0] == []
    assert S7.build_odds3([plain])[0] == []


def test_bad_numbers_never_crash_a_slip_or_the_method_file():
    """Regression: odds None / text crashed the whole builder, NaN odds qualified, and a NaN or inf in a pass-through
    report field would make write_method (allow_nan=False) fail the run."""
    import json
    assert S7.build_evidence40([leg(1, odds=None)])[0] == []
    assert S7.build_evidence40([leg(1, odds=float("nan"))])[0] == []
    assert S7.build_evidence40([leg(1, odds=float("inf"))])[0] == []
    assert S7.build_evidence40([leg(1, unc=float("inf"))])[0] == []          # an infinite uncertainty is missing
    out, _ = S7.build_evidence40([leg(1, odds="1.5")])
    assert out[0]["odds"] == 1.5 and isinstance(out[0]["odds"], float)
    bad = leg(2, w=float("inf"))
    bad.update(reliability={"won": float("nan"), "n": 10}, input_moves=[{"input": "form", "pts": float("-inf")}],
               evidence_lines=[{"label": "x", "weight": float("nan"), "n": (1, 2)}], n_searched=float("nan"))
    out, _ = S7.build_evidence40([bad])
    json.dumps(out[0]["v7"], allow_nan=False)
    assert out[0]["v7"]["reliability"] == {"won": None, "n": 10} and out[0]["v7"]["evidence_weight"] is None


def test_ungradeable_markets_are_never_picked():
    out, _ = S7.build_evidence40([leg(1, gradeable=False, reg="player_prop")])
    assert out == []
    assert S7.build_evidence40([leg(1, gradeable=True)])[0]


def test_non_senior_stay_out_of_evidence40_and_go_to_nonsenior():
    legs = [leg(1, senior=False), leg(2)]
    assert keys(S7.build_evidence40(legs)[0]) == [("2", "a")]
    assert keys(S7.build_nonsenior(legs)[0]) == [("1", "a")]


# ------------------------------------------------------------------ per-fixture choice, ordering, cap
def test_one_leg_per_fixture_strongest_evidence_wins_but_slip_is_ordered_by_win_chance():
    legs = [leg(1, "weak", fc=0.90, w=0.2), leg(1, "strong", fc=0.55, w=2.0),
            leg(2, "x", fc=0.80, w=1.0), leg(3, "y", fc=0.60, w=1.0)]
    out, _ = S7.build_evidence40(legs)
    assert [r["key"] for r in out] == ["x", "y", "strong"]     # fixture 1 picked by evidence, slip ordered by chance
    assert len({r["eventId"] for r in out}) == len(out)
    assert out[0]["v7"]["fair_chance"] == 0.80 and out[0]["p_win"] == 0.80


def test_family_cap_is_on_the_final_size_and_falls_through():
    legs = []
    for i in range(10):                    # every fixture prefers Goals, then offers one of three other families
        legs.append(leg(i, "g", fam="Goals O/U", w=2.0 - i * 0.01))
        legs.append(leg(i, "c", fam="Other%d" % (i % 3), reg="fam%d" % (i % 3), w=1.0))
    out, _ = S7.build_evidence40(legs)
    from collections import Counter
    n = Counter(S7.family_of(r) for r in out)
    assert len(out) == 10
    assert max(n.values()) <= max(3, int(0.30 * len(out)))      # 3 of 10 at most
    assert n["Goals O/U"] == 3


def test_cap_drops_fixtures_that_have_nowhere_to_fall():
    legs = [leg(i, "g", fam="Goals O/U", w=2.0) for i in range(10)]    # one family only
    out, why = S7.build_evidence40(legs)
    assert len(out) == 3 and "never padded" in why          # one family holds at most 3 of a short slip
    assert "10 fixtures pass the value test, 7 left out by the 30% family cap" in why   # regression: says why


def test_cap_is_30_percent_on_a_full_slip():
    legs = []
    for i in range(40):
        legs.append(leg(i, "g", fam="Goals O/U", w=3.0))
        legs.append(leg(i, "o%d" % (i % 8), fam="Other%d" % (i % 8), w=1.0))
    out, _ = S7.build_evidence40(legs)
    assert len(out) == 40 and sum(1 for r in out if r["fam"] == "Goals O/U") == 12


def test_max_40_and_never_padded():
    legs = [leg(i, "g%d" % i, fam="F%d" % (i % 9), w=1.0 + i * 0.001) for i in range(60)]
    out, _ = S7.build_evidence40(legs)
    assert len(out) == 40
    out2, why = S7.build_evidence40(legs[:5])
    assert len(out2) == 5 and "5 of max 40" in why


def test_rungs_are_prefixes_of_the_win_chance_order():
    legs = [leg(i, "k", fam="F%d" % i, fc=0.5 + i * 0.01) for i in range(12)]
    out, _ = S7.build_evidence40(legs)
    chances = [r["p_win"] for r in out]
    assert chances == sorted(chances, reverse=True)


# ------------------------------------------------------------------ themes, clock, report
def test_themes_use_evidence_rule_any_price_and_do_not_inherit_the_v6_band():
    legs = [leg(1, "o", odds=1.05, fc=0.97, edge=0.03, unc=0.01, fam="BTTS"),
            leg(2, "p", odds=4.0, fc=0.30, edge=0.2, unc=0.05, fam="BTTS")]
    out, _ = S7.build_theme(legs, "BTTS_GG")
    assert [r["eventId"] for r in out] == ["1", "2"]


def test_corners_theme_takes_cards_shots_fouls_offsides_by_registry_family():
    legs = [leg(i, "k", fam="Cards Total", reg=r) for i, r in enumerate(["cards", "shots", "fouls", "offsides", "goals"])]
    out, _ = S7.build_theme(legs, "CORNERS_OVER")
    assert {r["registry_family"] for r in out} == {"cards", "shots", "fouls", "offsides"}


def test_morning_evening_split_on_the_median():
    legs = [leg(1, ko="2026-11-11T10:00:00Z"), leg(2, ko="2026-11-11T12:00:00Z"), leg(3, ko="2026-11-11T19:00:00Z")]
    med = "2026-11-11T12:00:00Z"
    assert [r["eventId"] for r in S7.build_ko(legs, "MORNING_KO", med)[0]] == ["1", "2"] or \
        sorted(r["eventId"] for r in S7.build_ko(legs, "MORNING_KO", med)[0]) == ["1", "2"]
    assert [r["eventId"] for r in S7.build_ko(legs, "EVENING_KO", med)[0]] == ["3"]
    assert S7.build_ko(legs, "EVENING_KO", None)[0] == []


def test_view_carries_the_report_fields_and_does_not_mutate_the_input():
    src = leg(1, push=0.1)
    before = dict(src)
    out, _ = S7.build_evidence40([src])
    v = out[0]["v7"]
    assert src == before
    assert v["fair_source"] == "grid" and v["reliability"]["n"] == 100 and v["required_edge"] == 0.02
    assert abs(out[0]["p_notlose"] - 0.85) < 1e-9 and v["family"] == "Goals O/U"


def test_odds3_multiplies_to_about_three_from_qualified_legs():
    legs = [leg(1, odds=1.5, fc=0.70, edge=0.05), leg(2, odds=1.4, fc=0.74, edge=0.04),
            leg(3, odds=1.43, fc=0.73, edge=0.045), leg(4, odds=2.0, fc=0.52, edge=0.04)]
    out, _ = S7.build_odds3(legs)
    prod = 1.0
    for r in out:
        prod *= r["odds"]
    assert 3 <= len(out) <= 5 and 2.85 <= prod <= 3.15


def test_multiscore_full_list_falls_back_to_price_chance_when_no_model():
    legs = []
    for e in range(5):
        for i in range(11):
            legs.append({"eventId": str(e), "key": f"551|{i}", "mid": "551", "senior": True, "odds": 5.0 + i,
                         "p_hat": 0.05 + 0.01 * (i == 0) + 0.001 * e, "p_win": 0.05 + 0.01 * (i == 0) + 0.001 * e,
                         "p_notlose": 0.05 + 0.01 * (i == 0) + 0.001 * e})
    out, _ = S7.build_multiscore(legs)
    assert len(out) == 5 and out[0]["eventId"] == "4"        # ranked by chance; the booked Top 3 is a rung of this list


def test_themed_slip_keeps_the_strongest_evidence_fixtures_then_orders_by_win_chance():
    legs = [leg(i, "k", fam="BTTS", fc=0.50 + i * 0.01, w=1.0 + i) for i in range(6)]    # higher i = stronger and likelier
    legs += [leg(10 + i, "k", fam="BTTS", fc=0.95, w=0.1) for i in range(3)]               # very likely but weak evidence
    out, _ = S7.build_theme(legs, "BTTS_GG", {"max_legs": 6})
    assert sorted(r["eventId"] for r in out) == ["0", "1", "2", "3", "4", "5"]              # the weak-evidence 0.95s are cut
    assert [round(r["p_win"], 3) for r in out] == sorted((round(r["p_win"], 3) for r in out), reverse=True)


def test_empty_reason_reads_naturally():
    plain = leg(1, edge=-0.1)                       # has the model fields but fails the value test
    why = S7.build_theme([plain], "BTTS_GG")[1]
    assert "no a " not in why and "no leg in this theme that passes the value test" in why
