"""[v7 phase 4] Settlement of an evidence-v1 method file: the layout is ladder-style, EVIDENCE40 is a known kind
(reported after the v6 kinds, only in an evidence file) with a plain label, and its rungs group under it.
A ladder-v1 file settles exactly as before.

Run: python -m pytest tools/settlement/test_directive_evidence.py -q -p no:cacheprovider
"""
from tools.settlement import directive
from tools.test_render_directive_evidence import evidence_method
from tools.test_render_directive_ladder import ladder_method


def test_evidence_layout_is_ladder_style_and_evidence40_is_known_only_there():
    ev, ld = evidence_method(), ladder_method()
    assert directive._is_ladder(ev) and directive._is_ladder(ld)
    assert directive._is_ladder({"slip_layout": "evidence-v2"})
    assert not directive._is_ladder({"slip_layout": "core-v1"}) and not directive._is_ladder({})
    assert directive._is_ladder({"method": {"slip_layout": "evidence-v1"}})
    assert directive.method_slip_kinds(ev) == directive.METHOD_SLIP_KINDS + directive.V6_SLIP_KINDS + ("EVIDENCE40",)
    # ladder-v1 and core-v1 are unchanged
    assert directive.V6_SLIP_KINDS == ("PATTERN40", "MULTISCORE", "LOTTERY", "ODDS3", "NONSENIOR")
    assert directive.method_slip_kinds(ld) == directive.METHOD_SLIP_KINDS + directive.V6_SLIP_KINDS
    assert directive.method_slip_kinds({"slip_layout": "core-v1"}) == directive.METHOD_SLIP_KINDS
    assert "EVIDENCE40" not in directive.method_slip_kinds(ld)
    assert directive.SLIP_LABELS["EVIDENCE40"] == "Evidence Top 40"


def test_evidence_slips_and_rungs_settle_and_group_under_their_base():
    m = evidence_method()
    _specs, slips = directive.collect_method_legs(m)
    by = {s["kind"]: s for s in slips}
    for k in m["slips"]:
        assert by[k]["known_kind"] is True, k
    assert by["EVIDENCE40"]["label"] == "Evidence Top 40"
    assert by["EVIDENCE40_TOP10"]["label"] == "Evidence Top 40 (Top 10)"
    assert directive._base_kind("EVIDENCE40_TOP10", m) == "EVIDENCE40"
    assert directive._base_kind("MULTISCORE_TOP3", m) == "MULTISCORE"
    assert directive._derived_parts("EVIDENCE40_TOP5", m) == ("EVIDENCE40", "Top 5")
    for k in ("ELITE_BANKERS", "RANDOM_25", "LOWCONF"):
        assert k not in by


def test_a_rung_equal_to_its_full_slip_is_not_settled_twice_in_an_evidence_file():
    m = evidence_method()
    m["slips"]["ODDS3_TOP3"] = list(m["slips"]["ODDS3"])
    m["slips_meta"]["ODDS3_TOP3"] = {"derived_of": "ODDS3", "derived_rule": {"first": 3}}
    kinds = [s["kind"] for s in directive.collect_method_legs(m)[1]]
    assert "ODDS3" in kinds and "ODDS3_TOP3" not in kinds and "EVIDENCE40_TOP5" in kinds


def test_evidence40_in_a_ladder_file_is_unknown_so_ladder_behaviour_is_byte_identical():
    ld = ladder_method()
    ld["slips"]["EVIDENCE40"] = ld["slips"]["TOP39"][:5]
    by = {s["kind"]: s for s in directive.collect_method_legs(ld)[1]}
    assert by["EVIDENCE40"]["known_kind"] is False
