"""[v6 phase 2, Set 4] The report of a ladder-v1 method file (hand-written fixture, spec sections C and I).

13 base slips in `slip_order`, each base followed by its rungs; labels, the honest note, the slip maths and the
SportyBet bonus come from `slips_meta`; MULTISCORE (shown, not booked) draws its full list as a table; the
dropped kinds (Elite / Random 25 / Lower confidence) are never drawn; each leg shows its chance of not losing
with the refund chance and the decision-41 numbers. A core-v1 file renders byte-identically (checked against
the HEAD renderer on the real 2026-11-08 file, outside this test).

Run: python -m pytest tools/test_render_directive_ladder.py -q -p no:cacheprovider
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

LADDER = ["TOP39", "PATTERN40", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER", "MORNING_KO", "EVENING_KO", "HALVES", "RESULTS",
          "MULTISCORE", "LOTTERY", "ODDS3", "NONSENIOR"]
LABELS = {"TOP39": "Top best 40", "PATTERN40": "Pattern 40", "BTTS_GG": "BTTS/GG", "GOALS_ONLY": "Goals", "CORNERS_OVER": "Corners",
          "MORNING_KO": "Morning kickoffs", "EVENING_KO": "Evening kickoffs", "HALVES": "Halves",
          "RESULTS": "Defence & Results", "MULTISCORE": "Multiscore", "LOTTERY": "Lottery — 40 legs",
          "ODDS3": "3-odds", "NONSENIOR": "Women's, youth & reserve"}
SIZE = {"TOP39": 40, "PATTERN40": 35, "BTTS_GG": 25, "GOALS_ONLY": 30, "CORNERS_OVER": 22, "MORNING_KO": 21, "EVENING_KO": 23,
        "HALVES": 24, "RESULTS": 21, "MULTISCORE": 10, "LOTTERY": 30, "ODDS3": 4, "NONSENIOR": 12}
RUNGS = {"MULTISCORE": [2, 3, 5], "LOTTERY": [], "ODDS3": [], "NONSENIOR": [5, 10]}
DATE = "2026-11-20"


def _cand(i):
    odds = round(1.2 + (i % 7) * 0.05, 2)
    return {
        "type_key": "Over/Under Over 1.5", "cat": "Over/Under", "side": "Over 1.5", "market_id": "ou_o15",
        "odds": odds, "fair": 0.7, "p": 0.74, "p_win": 0.74,
        "p_push": 0.08 if i % 5 == 0 else 0.0, "p_notlose": 0.82 if i % 5 == 0 else 0.74,
        "q": 0.71, "d": 0.78, "r": 0.8, "n_agree": 1, "n_red": 1, "value": 0.03, "fair_odds": 1.35,
        "flags": [{"name": "recent rate", "value": 0.8, "line_breakeven": 0.7, "agrees": True, "red": False},
                  {"name": "h2h", "value": 0.4, "line_breakeven": 0.7, "agrees": False, "red": True}],
        "book_as": {"market_name": "Over/Under", "specifier": "total=1.5", "selection_desc": "Over 1.5", "odds": odds},
    }


def ladder_method():
    records = []
    for i in range(1, 41):
        c = _cand(i)
        records.append({"eventId": f"sr:match:{i}", "home": f"Home {i}", "away": f"Away {i}", "league": "Test League",
                        "kickoff_utc": f"2026-11-20T{10 + i % 10:02d}:00:00Z", "status": "PICK",
                        "pick": {**c, "rank": {"position": i}}, "candidates": [c]})
    slips, meta, order = {}, {}, []

    def entry(i):
        return {"eventId": f"sr:match:{i}", "type_key": "Over/Under Over 1.5", "odds": _cand(i)["odds"]}

    def maths(legs):
        total = math.prod(l["odds"] for l in legs)
        pj = 0.74 ** len(legs)
        return {"legs": len(legs), "n_legs": len(legs), "p_joint": pj, "fair_joint": 0.7 ** len(legs),
                "total_odds": total, "avg_return": pj * total, "avg_return_with_bonus": pj * total * 1.1,
                "bonus_rate": 0.1 if len(legs) >= 3 else 0.0, "bonus_multiplier": 1.1 if len(legs) >= 3 else 1.0,
                "maths_source": "engine-v6",
                "honest_note": f"pays ~{total:.1f}x · wins about 1 day in {round(1 / pj)}"}

    for k in LADDER:
        off = 20 if k == "NONSENIOR" else 0
        full = [entry((j + off) % 40 + 1) for j in range(SIZE[k])]
        slips[k] = full
        booked = k not in ("MULTISCORE", "LOTTERY")
        meta[k] = {"label": LABELS[k], "max_legs": 5 if k == "ODDS3" else 40, **maths(full),
                   "description": f"{LABELS[k]}: test slip", "reason": None, "book_by_default": booked, "booked": booked}
        if k != "MULTISCORE":
            order.append(k)
        for n in RUNGS.get(k, [3, 5, 10, 20]):
            key = f"{k}_TOP{n}"
            slips[key] = full[:n]
            meta[key] = {"label": f"{LABELS[k]} (Top {n})", "max_legs": n, **maths(full[:n]),
                         "book_by_default": True, "booked": True, "derived_of": k, "derived_rule": {"first": n}}
            order.append(key)
    return {
        "METHOD_VERSION": "2026-11-20.v6", "NOW": "2026-11-20T05:49:00.000Z", "engine": "hfpts", "engineId": "hfpts",
        "seven": True, "method": {"seven": True, "slip_layout": "ladder-v1"}, "slip_layout": "ladder-v1",
        "slip_order": order, "slip_policy": {"extra_kinds": ["PATTERN40", "MULTISCORE", "LOTTERY", "ODDS3", "NONSENIOR"]},
        "v6": {"evidence_rule": "v6-interim-1"}, "analyst": {"status": "off"}, "census": {},
        "records": records, "slips": slips, "slips_meta": meta,
    }


def _booking(m):
    tickets = []
    for i, k in enumerate(m["slip_order"]):
        if k == "LOTTERY":  # decision 38: shown, not booked by default
            tickets.append({"kind": k, "label": LABELS[k], "code": None, "legCount": 0, "totalOdds": 0,
                            "error": "the method sets book_by_default to false"})
            continue
        legs = m["slips"][k]
        tickets.append({"kind": k, "label": m["slips_meta"][k]["label"], "code": f"C{i:04d}X", "legCount": len(legs),
                        "totalOdds": math.prod(l["odds"] for l in legs),
                        "legs": [{"eventId": l["eventId"], "typeKey": l["type_key"]} for l in legs]})
    return {"date": DATE, "codes": {}, "tickets": tickets, "slipLayout": "ladder-v1", "slipOrder": m["slip_order"]}


def _text(html):
    return re.sub(r"\s+", " ", rd.visible_text(html))


@pytest.fixture(scope="module")
def page():
    m = ladder_method()
    model = rd.build_model({}, m, None, _booking(m), rd.load_params(), DATE)
    model["stakes"] = None
    model["outcomes"] = []
    html = rd.render_page(model)
    return {"m": m, "model": model, "html": html, "text": _text(html)}


def test_ladder_self_audit_skips_the_directive_source_and_gap_checks(page):
    """v7 18 Nov: a v6/v7 board ranks on price, so 'sources agree' and the 2-point gap always failed (false alarm)."""
    assert page["model"]["ladder"]
    ids = {i["id"] for i in rd.self_audit(page["model"])}
    assert "flags" not in ids and "value_gates" not in ids


def test_slip_keys_are_bases_with_rungs_grouped_in_slip_order(page):
    m, model = page["m"], page["model"]
    kinds = list(model["slip_order"])
    bases = [k for k in kinds if not re.search(r"_TOP\d+$", k)]
    assert bases == LADDER  # 13 base slips, MULTISCORE (shown, not in slip_order) at its own place
    for b in bases:  # every rung right after its base, in slip_order order
        i = kinds.index(b)
        rungs = [k for k in m["slip_order"] if k.startswith(b + "_TOP")]
        assert kinds[i + 1:i + 1 + len(rungs)] == rungs
    assert len(kinds) == 54  # 53 codes + the MULTISCORE full list
    for k in ("ELITE_BANKERS", "RANDOM_25", "LOWCONF"):
        assert k not in kinds


def test_code_rows_labels_from_meta_and_rungs_marked(page):
    html, model = page["html"], page["model"]
    assert html.count("<tr data-slip=") == len(model["slip_order"])  # the page's own QC check
    assert len(re.findall(r'<tr data-slip="[^"]+" data-slipvalue="[^"]+">', html)) == 13  # base rows
    assert html.count('data-rung-of="TOP39"') == 4 and html.count('data-rung-of="NONSENIOR"') == 2
    assert html.count('data-rung-of="MULTISCORE"') == 3
    assert model["slip_labels"]["LOTTERY"] == "Lottery — 40 legs"
    assert model["slip_labels"]["TOP39_TOP3"] == "Top best 40 (Top 3)"
    codes = _text(re.search(r'<section class="panel" id="codes">.*?</section>', html, re.S).group(0))
    for name in ("Elite / Bankers", "Random 25", "Lower confidence", "Bankers Core"):
        assert name not in codes  # (the static glossary still defines the old slip names)
    assert "C0000X" in codes and "C0001X" in codes


def test_honest_note_maths_bonus_as_at_and_evidence_rule(page):
    t, m = page["text"], page["m"]
    assert m["slips_meta"]["TOP39"]["honest_note"] in t
    assert "SportyBet bonus +10%" in t and "with the bonus" in t and "average return" in t
    assert "Odds as at 05:49 UTC (scrape time) — booking codes load at current prices." in t
    assert "Evidence rule: v6-interim-1" in t
    assert "shown only, not booked" in t  # Lottery and the Multiscore full list
    assert "Lottery — 40 legs" in t and "10,000" not in t


def test_multiscore_full_list_is_a_table_and_rungs_have_no_own_leg_table(page):
    html = page["html"]
    block = re.search(r'<details class="slip-legs" id="slip-MULTISCORE">.*?</details>', html, re.S)
    assert block and block.group(0).count("<tr><td") == 10
    assert 'id="slip-TOP39_TOP3"' not in html and 'id="slip-MULTISCORE_TOP2"' not in html
    assert html.count('<details class="slip-legs"') == 13


def test_each_leg_shows_not_lose_chance_refund_and_decision_41_numbers(page):
    html, t = page["html"], page["text"]
    top = re.search(r'<details class="slip-legs" id="slip-TOP39">.*?</details>', html, re.S).group(0)
    # leg 5: p_win 0.74, p_push 0.08, p_notlose 0.82, fair 0.70. "Our chance" is the WIN chance (like the
    # market's win-only fair), the refund chance is its own line, and the edge is 74 - 70 = +4.0 points.
    row5 = re.search(r'<tr><td[^>]*data-label="#"[^>]*>5</td>.*?</tr>', top, re.S).group(0)
    assert re.search(r'data-label="Market chance"[^>]*>70\.0%<', row5)
    assert re.search(r'data-label="Our chance"[^>]*>74\.0%<div class="mut cell">refund 8%</div><', row5)
    assert "+4.0 pts" in row5 and "82.0%" not in row5
    assert "price chance 71.0% · data chance 78.0% · blended chance 74.0% · richness 0.80" in t
    assert "1 flags agree, 1 red" in t
    assert "value +3.0% · fair odds 1.35" in t
    assert "flags 1 for / 1 against: recent rate 0.80 (line 0.70) for, h2h 0.40 (line 0.70) against RED" in t


def test_ladder_glossary_has_no_elite_or_downgrade_and_names_the_ladder_slips(page):
    gl = _text(re.search(r'<section class="panel" id="glossary">.*?</section>', page["html"], re.S).group(0))
    assert "Elite" not in gl and "downgrade" not in gl.lower() and "Opus" not in gl
    for term in ("Top best 40", "Pattern 40", "Multiscore", "Refund chance", "Evidence rule", "SportyBet bonus"):
        assert term in gl


def test_core_v1_glossary_unchanged():
    P = rd.load_params()
    assert rd.render_glossary(P, True, True, False) == rd.render_glossary(P, True, True, False, ladder=False)
    assert "Elite / Bankers" in rd.render_glossary(P, True, True, False)


def test_rung_codes_are_not_folded_into_their_base(page):
    codes = page["model"]["codes"]
    assert codes["TOP39"]["code"] == "C0000X" and codes["TOP39_TOP3"]["code"] == "C0001X"
    assert codes["MULTISCORE_TOP2"]["code"] != codes["TOP39"]["code"]


def test_a_core_v1_file_never_takes_the_ladder_branch():
    m = ladder_method()
    m["slip_layout"] = "core-v1"
    m["method"]["slip_layout"] = "core-v1"
    assert rd._meta_maths(m) is False
    assert rd.collect_codes({}, {"tickets": [{"kind": "TOP39_TOP3", "code": "X1"}]}, True) == {
        "TOP39": rd._code_entry({"kind": "TOP39_TOP3", "code": "X1"})}  # today's fuzzy fold, unchanged
