"""[v6 phase 2, Set 4] Settlement labels for a ladder-v1 method file: the four new kinds are known kinds with
plain labels, and their rungs (`NONSENIOR_TOP5`, `MULTISCORE_TOP2`) resolve to their base. Older kinds and the
core-v1 order are unchanged.

Run: python -m pytest tools/settlement/test_directive_ladder.py -q -p no:cacheprovider
"""
from tools.settlement import directive
from tools.test_render_directive_ladder import ladder_method


def test_v6_kinds_are_known_and_last_in_report_order_only_in_a_ladder_file():
    assert directive.V6_SLIP_KINDS == ("PATTERN40", "MULTISCORE", "LOTTERY", "ODDS3", "NONSENIOR")
    assert directive.SLIP_LABELS["PATTERN40"] == "Pattern 40"
    ladder = directive.method_slip_kinds(ladder_method())
    assert ladder == directive.METHOD_SLIP_KINDS + directive.V6_SLIP_KINDS
    assert directive.method_slip_kinds({"slip_layout": "core-v1"}) == directive.METHOD_SLIP_KINDS
    assert directive.method_slip_kinds({}) == directive.METHOD_SLIP_KINDS
    assert not set(directive.V6_SLIP_KINDS) & set(directive.METHOD_SLIP_KINDS)
    assert directive.SLIP_LABELS["LOTTERY"] == "Lottery — 40 legs"
    assert directive.SLIP_LABELS["NONSENIOR"] == "Women's, youth & reserve"


def test_ladder_slips_settle_with_labels_and_known_kinds():
    m = ladder_method()
    _specs, slips = directive.collect_method_legs(m)
    by = {s["kind"]: s for s in slips}
    for k in m["slips"]:
        assert by[k]["known_kind"] is True, k
    assert by["LOTTERY"]["label"] == "Lottery — 40 legs"
    assert by["ODDS3"]["label"] == "3-odds"
    assert by["NONSENIOR_TOP5"]["label"] == "Women's, youth & reserve (Top 5)"
    assert by["MULTISCORE_TOP2"]["label"] == "Multiscore (Top 2)"
    assert by["TOP39_TOP3"]["label"] == "Top best 40 (Top 3)"
    assert directive._base_kind("MULTISCORE_TOP3", m) == "MULTISCORE"
    for k in ("ELITE_BANKERS", "RANDOM_25", "LOWCONF"):
        assert k not in by


def test_a_rung_equal_to_its_full_slip_is_not_settled_twice():
    m = ladder_method()
    m["slips"]["ODDS3_TOP3"] = list(m["slips"]["ODDS3"])  # same legs as the full slip
    m["slips_meta"]["ODDS3_TOP3"] = {"derived_of": "ODDS3", "derived_rule": {"first": 3}}
    m["slips"]["NONSENIOR_TOP5"] = m["slips"]["NONSENIOR"][:5]  # a real cut stays
    kinds = [s["kind"] for s in directive.collect_method_legs(m)[1]]
    assert "ODDS3" in kinds and "ODDS3_TOP3" not in kinds and "NONSENIOR_TOP5" in kinds
    # core-v1 is unchanged: an identical Core is still listed as before
    core = ladder_method()
    core["slip_layout"] = "core-v1"
    core["method"]["slip_layout"] = "core-v1"
    core["slips"]["ODDS3_TOP3"] = list(core["slips"]["ODDS3"])
    core["slips_meta"]["ODDS3_TOP3"] = {"derived_of": "ODDS3"}
    assert "ODDS3_TOP3" in [s["kind"] for s in directive.collect_method_legs(core)[1]]
