"""[v7 phase 4] The report of an evidence-v1 method file (hand-built fixture): ladder-style slips with the new
EVIDENCE40 base, the per-leg `v7` report (collapsed block under the leg) and the run-level counts line.
A leg without `v7`, and a ladder-v1 file, render exactly as before (see test_render_directive_ladder.py).

Run: python -m pytest tools/test_render_directive_evidence.py -q -p no:cacheprovider
"""
import math
import pathlib
import re
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "packages" / "runtime" / "scripts"))
sys.path.insert(0, str(REPO))
import render_directive as rd  # noqa: E402
from tools.test_render_directive_ladder import _cand, ladder_method  # noqa: E402

BASES = ["EVIDENCE40", "TOP39", "GOALS_ONLY", "BTTS_GG", "RESULTS", "CORNERS_OVER", "HALVES", "ODDS3", "MORNING_KO",
         "EVENING_KO", "NONSENIOR", "MULTISCORE"]
LABELS = {"EVIDENCE40": "Evidence Top 40", "TOP39": "Top best 40 (price only)", "GOALS_ONLY": "Goals",
          "BTTS_GG": "BTTS/GG", "RESULTS": "Defence & Results", "CORNERS_OVER": "Corners & match stats",
          "HALVES": "Halves", "ODDS3": "3-odds", "MORNING_KO": "Morning kickoffs", "EVENING_KO": "Evening kickoffs",
          "NONSENIOR": "Women's, youth & reserve", "MULTISCORE": "Multiscore"}
RUNGS = {"EVIDENCE40": [5, 10], "TOP39": [10], "MULTISCORE": [3], "ODDS3": []}
FULL_V7 = {
    "fair_chance": 0.72, "fair_source": "grid", "edge": 0.045, "required_edge": 0.02,
    "reliability": {"won": 0.71, "n": 412, "flagged": True},
    "evidence_lines": [{"label": "Recent form", "text": "6 of the last 8 went over 1.5", "weight": 0.4, "n": 8}],
    "input_moves": [{"input": "form", "pts": 1.2}, {"input": "injuries", "pts": -0.5}],
    "n_searched": 37,
    "price_check": {"live": 1.31, "analysed": 1.29},
}
DATE = "2026-11-21"


def evidence_method():
    records = []
    for i in range(1, 41):
        c = _cand(i)
        records.append({"eventId": f"sr:match:{i}", "home": f"Home {i}", "away": f"Away {i}", "league": "Test League",
                        "kickoff_utc": f"2026-11-21T{10 + i % 10:02d}:00:00Z", "status": "PICK",
                        "pick": {**c, "rank": {"position": i}}, "candidates": [c]})
    slips, meta, order = {}, {}, []

    def entry(i):
        return {"eventId": f"sr:match:{i}", "type_key": "Over/Under Over 1.5", "odds": _cand(i)["odds"]}

    def maths(legs):
        total = math.prod(l["odds"] for l in legs)
        pj = 0.74 ** len(legs)
        return {"legs": len(legs), "n_legs": len(legs), "p_joint": pj, "fair_joint": 0.7 ** len(legs),
                "total_odds": total, "avg_return": pj * total, "avg_return_with_bonus": pj * total,
                "bonus_rate": 0.0, "bonus_multiplier": 1.0, "maths_source": "engine-v7",
                "honest_note": f"pays ~{total:.1f}x"}

    for k in BASES:
        full = [entry(j % 40 + 1) for j in range(12 if k != "ODDS3" else 4)]
        slips[k] = full
        booked = k != "MULTISCORE"
        meta[k] = {"label": LABELS[k], "max_legs": 40, **maths(full), "description": f"{LABELS[k]}: test slip",
                   "reason": None, "book_by_default": booked, "booked": booked}
        if k != "MULTISCORE":
            order.append(k)
        for n in RUNGS.get(k, [3, 5]):
            key = f"{k}_TOP{n}"
            slips[key] = full[:n]
            meta[key] = {"label": f"{LABELS[k]} (Top {n})", "max_legs": n, **maths(full[:n]), "book_by_default": True,
                         "booked": True, "derived_of": k, "derived_rule": {"first": n}}
            order.append(key)
    return {
        "METHOD_VERSION": "2026-11-21.v7", "NOW": "2026-11-21T05:49:00.000Z", "engine": "hfpts", "engineId": "hfpts",
        "seven": True, "method": {"seven": True, "slip_layout": "evidence-v1"}, "slip_layout": "evidence-v1",
        "slip_order": order, "analyst": {"status": "off"}, "census": {},
        "records": records, "slips": slips, "slips_meta": meta,
    }


def _booking(m):
    tickets = []
    for i, k in enumerate(m["slip_order"]):
        legs = m["slips"][k]
        tickets.append({"kind": k, "label": m["slips_meta"][k].get("label") or k, "code": f"E{i:04d}X", "legCount": len(legs),
                        "totalOdds": math.prod(l["odds"] for l in legs),
                        "legs": [{"eventId": l["eventId"], "typeKey": l["type_key"]} for l in legs]})
    return {"date": DATE, "codes": {}, "tickets": tickets, "slipLayout": "evidence-v1", "slipOrder": m["slip_order"]}


def _render(m):
    model = rd.build_model({}, m, None, _booking(m), rd.load_params(), DATE)
    model["stakes"] = None
    model["outcomes"] = []
    html = rd.render_page(model)
    return model, html, re.sub(r"\s+", " ", rd.visible_text(html))


def _leg_block(html, kind="EVIDENCE40"):
    return re.search(rf'<details class="slip-legs" id="slip-{kind}">.*?</details>\s*(?=<details class="slip-legs"|</div>|<h|<section|$)', html, re.S)


@pytest.fixture(scope="module")
def page():
    m = evidence_method()
    m["slips"]["EVIDENCE40"][0]["v7"] = dict(FULL_V7)
    m["method"]["v7"] = m["v7"] = {"counts": {"priced": 812, "searched": 900, "skipped": 88,
                                              "skipped_by_reason": {"no price": 60, "thin line": 28},
                                              "unknown_market_names": 3}}
    model, html, text = _render(m)
    return {"m": m, "model": model, "html": html, "text": text}


def test_layout_is_treated_as_ladder_mode():
    m = evidence_method()
    assert rd._meta_maths(m) is True
    m["slip_layout"] = m["method"]["slip_layout"] = "evidence-v2"
    assert rd._meta_maths(m) is True
    m["slip_layout"] = m["method"]["slip_layout"] = "other-v1"
    assert rd._meta_maths(m) is False


def test_twelve_base_slips_with_rungs_and_fallback_labels(page):
    model, html = page["model"], page["html"]
    kinds = list(model["slip_order"])
    bases = [k for k in kinds if not re.search(r"_TOP\d+$", k)]
    assert bases == BASES and model.get("ladder") is True
    for b in bases:
        rungs = [k for k in page["m"]["slip_order"] if k.startswith(b + "_TOP")]
        i = kinds.index(b)
        assert kinds[i + 1:i + 1 + len(rungs)] == rungs
    assert html.count("<tr data-slip=") == len(kinds)
    assert len(re.findall(r'<tr data-slip="[^"]+" data-slipvalue="[^"]+">', html)) == 12
    assert html.count('data-rung-of="EVIDENCE40"') == 2
    assert model["slip_labels"]["EVIDENCE40_TOP10"] == "Evidence Top 40 (Top 10)"
    assert model["slip_labels"]["TOP39"] == "Top best 40 (price only)"
    for k in ("PATTERN40", "LOTTERY", "ELITE_BANKERS", "RANDOM_25", "LOWCONF"):
        assert k not in kinds


def test_fallback_labels_when_the_file_has_no_meta_label():
    m = evidence_method()
    for k in ("EVIDENCE40", "TOP39", "CORNERS_OVER"):
        del m["slips_meta"][k]["label"]
    model, _html, _t = _render(m)
    assert model["slip_labels"]["EVIDENCE40"] == "Evidence Top 40"
    assert model["slip_labels"]["TOP39"] == "Top best 40 (price only)"
    assert model["slip_labels"]["CORNERS_OVER"] == "Corners & match stats"


def test_a_full_v7_leg_shows_every_fragment(page):
    block = re.search(r'<details class="slip-legs" id="slip-EVIDENCE40">.*?</details></div></details>|'
                      r'<details class="slip-legs" id="slip-EVIDENCE40">.*?</tbody></table></div></details>',
                      page["html"], re.S).group(0)
    assert block.count('data-v7leg="1"') == 1  # only the one leg that carries v7
    t = re.sub(r"\s+", " ", rd.visible_text(block))
    for frag in (
        "Why this leg",
        "our chance 72.0% (fitted to SportyBet's own prices for this match)",
        "value +4.5% (needed +2.0%)",
        "legs like this won 71% of 412 (thin history, borrowed from a nearby market)",
        "Recent form: 6 of the last 8 went over 1.5 (weight 0.40, n 8)",
        "inputs that moved it: form +1.2 pts, injuries -0.5 pts",
        "best of 37 markets searched for this fixture",
        "price check: live odds 1.31, analysed odds 1.29",
    ):
        assert frag in t, frag


def test_v7_fragments_vary_by_field():
    lines = rd._v7_leg_lines({"fair_chance": 0.6, "fair_source": "sharp", "reliability": {"won": 3, "n": 4},
                              "price_check": "live 1.50 vs analysed 1.48"})
    assert lines == ["our chance 60.0% (from a sharp bookmaker's price)", "legs like this won 3 of 4",
                     "price check: live 1.50 vs analysed 1.48"]
    assert "thin history" not in " ".join(lines)


def test_reliability_accepts_a_win_rate_or_a_win_count():
    rate = rd._v7_leg_lines({"reliability": {"won": 0.713, "n": 412, "flagged": False}})
    assert rate == ["legs like this won 71% of 412"]
    flagged = rd._v7_leg_lines({"reliability": {"won": 0.5, "n": 8, "flagged": True}})
    assert flagged == ["legs like this won 50% of 8 (thin history, borrowed from a nearby market)"]
    assert rd._v7_leg_lines({"reliability": {"won": 14, "n": 20}}) == ["legs like this won 14 of 20"]
    assert rd._v7_leg_lines({"reliability": {"won": 0, "n": 20}}) == ["legs like this won 0% of 20"]
    assert rd._v7_leg_lines({"reliability": {"won": 1.0, "n": 3}}) == ["legs like this won 100% of 3"]
    assert rd._v7_leg_lines({"reliability": {"won": -0.2, "n": 3}}) == []
    assert rd._v7_leg_lines({"reliability": {"won": 3.7, "n": 9}}) == []


def test_v7_text_is_html_escaped():
    html = rd.v7_leg_block({"v7": {"evidence_lines": [{"label": "<b>x</b>", "text": "a & <script>"}],
                                   "price_check": "<i>1.2</i>"}})
    assert "<b>" not in html and "<script>" not in html and "<i>" not in html
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "&amp;" in html


@pytest.mark.parametrize("v7", [
    {}, None, "text", 5, [], {"fair_chance": None, "edge": "x", "required_edge": [], "reliability": "bad",
                              "evidence_lines": "nope", "input_moves": {"a": 1}, "n_searched": "many",
                              "price_check": ["x"], "fair_source": 3},
    {"reliability": {"won": None, "n": "2"}, "evidence_lines": [None, 3, {"label": None}, {"weight": "w"}],
     "input_moves": [None, {"input": None, "pts": 1}, {"input": "form", "pts": "up"}], "n_searched": float("nan"),
     "fair_chance": float("inf"), "price_check": {"live": None}},
])
def test_garbage_v7_renders_nothing_and_does_not_crash(v7):
    assert rd.v7_leg_block({"v7": v7}) == ""
    m = evidence_method()
    m["slips"]["EVIDENCE40"][0]["v7"] = v7
    _model, html, text = _render(m)
    assert 'data-v7leg' not in html
    for bad in ("None", "NaN", "nan", "undefined"):
        assert not re.search(rf"\b{bad}\b", text), bad


def test_garbage_v7_next_to_good_fragments_keeps_the_good_ones():
    lines = rd._v7_leg_lines({"fair_chance": 0.5, "edge": "x", "input_moves": [None, {"input": "form", "pts": 2}],
                              "reliability": {"won": None, "n": 3}})
    assert lines == ["our chance 50.0%", "inputs that moved it: form +2.0 pts"]


def test_run_level_counts_line(page):
    t = page["text"]
    assert "Markets analysed: 812 · skipped: 88 (no price 60, thin line 28) · unknown names: 3" in t
    assert page["html"].count('data-v7counts="1"') == 1


def test_no_counts_line_and_no_v7_block_without_the_keys():
    m = evidence_method()
    _model, html, _t = _render(m)
    assert "data-v7counts" not in html and "data-v7leg" not in html and "Why this leg" not in html


def test_counts_line_edge_cases():
    assert rd.v7_counts_line({}) == "" and rd.v7_counts_line({"v7": {"counts": "x"}}) == ""
    assert rd.v7_counts_line({"v7": {"counts": {}}}) == ""
    only = rd.v7_counts_line({"v7": {"counts": {"priced": 5, "skipped": 0, "skipped_by_reason": {"<a>": 1}}}})
    assert "Markets analysed: 5 · skipped: 0 (&lt;a&gt; 1)" in only


def test_ladder_v1_output_is_unaffected_by_the_v7_additions():
    m = ladder_method()
    model = rd.build_model({}, m, None, None, rd.load_params(), "2026-11-20")
    model["stakes"], model["outcomes"] = None, []
    html = rd.render_page(model)
    assert "data-v7" not in html and "Why this leg" not in html and "Evidence Top 40" not in html
    # a ladder leg that happens to carry v7 still renders, a ladder leg without it renders nothing extra
    assert rd.v7_leg_block(m["slips"]["TOP39"][0]) == ""
