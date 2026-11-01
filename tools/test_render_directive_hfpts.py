"""[HFPTS 2026-10-29] The report of an HFPTS board: Top best 40, Core + Full codes, P(all win) and
combined odds on each code, `stats X% vs odds Y%`, and the "Sonnet verifier" with KEEP / MODIFY / REMOVE.
A slate with no `*_CORE` key and no `sfpt` object must render as before (the other render tests pin that).

Run: python -m pytest tools/test_render_directive_hfpts.py -q -p no:cacheprovider
"""
import copy
import sys

import pytest

sys.path.insert(0, __file__.rsplit("tools", 1)[0] + "tools")
import test_render_directive_seven as base  # noqa: E402

rd = base.rd


def _hfpts(m):
    top = m["slips"]["TOP39"]
    for leg in top[:3]:
        leg["sfpt"] = {"p_stats": 0.62, "p_mkt": 0.55}
    m["slips_meta"]["TOP39"]["max_legs"] = 40
    m["slips_meta"]["TOP39_CORE"] = {"n_legs": 2, "p_joint": 0.3, "total_odds": 2.9}
    ev = [m["slips"]["TOP39"][0]["eventId"], m["slips"]["TOP39"][1]["eventId"]]
    m["_core_ids"] = ev
    first = next(iter(m["analyst"]["verdicts"]))
    m["analyst"]["verdicts"][first] = {"verdict": "REMOVE", "action": "VETO", "source": "llm",
                                       "reason": "STAT_CONTRADICTION", "evidence": ["stats.recent5.gf_home"]}


def _booking(m):
    b = base._booking(m)
    legs = [{"eventId": e, "typeKey": next(x["type_key"] for x in m["slips"]["TOP39"] if x["eventId"] == e)}
            for e in m["_core_ids"]]
    b["codes"]["TOP39"] = {"code": "FULL999", "legCount": len(m["slips"]["TOP39"]), "totalOdds": 123.0}
    b["codes"]["TOP39_CORE"] = {"code": "CORE222", "legCount": 2, "totalOdds": 2.9, "legs": legs}
    return b


@pytest.fixture(scope="module")
def hf():
    model, m = base._model(_hfpts, booking=_booking)
    html = rd.render_page(model)
    return {"model": model, "html": html, "text": base._text(html)}


def test_core_key_is_not_folded_into_the_full_slip():
    assert rd.slip_key("TOP39_CORE", True) == "TOP39_CORE"
    assert rd.slip_key("Elite / Bankers Core", True) == "ELITE_BANKERS_CORE"
    assert rd.slip_key("Corners", True) == "CORNERS_OVER" and rd.slip_key("Score", True) is None


def test_top_best_40_label_and_ceiling(hf):
    m = hf["model"]
    assert m["slip_labels"]["TOP39"] == "Top best 40" and "Top best 40" in hf["text"]
    assert m["ceiling"] >= 40 and m["hfpts"] is True
    # another slip keeps its own label and limit
    assert m["slip_labels"]["BTTS_GG"] == "BTTS/GG"


def test_core_then_full_with_p_all_win_and_combined_odds(hf):
    t = hf["text"]
    assert "CORE222" in t and "FULL999" in t and t.index("CORE222") < t.index("FULL999")
    assert "Core — 2 legs" in t and "Full — " in t
    assert t.count("P(all win)") >= 2 and "combined odds" in t
    assert hf["html"].count("<tr data-slip=") == len(hf["model"]["slip_order"])  # QC row count unchanged


def test_sfpt_line_only_when_present(hf):
    assert "stats 62% vs odds 55%" in hf["text"]
    assert rd.sfpt_chip({}, {"sfpt": {"p_stats": 0.5}}) == ""


def test_sonnet_verifier_words(hf):
    t = hf["text"]
    assert "Sonnet verifier: REMOVE" in t and "Sonnet verifier: KEEP" in t
    assert "Sonnet verifier: reviewed" in t and "Opus" not in t
    assert [rd.verdict_word({"action": a}) for a in ("VETO", "SWITCH", "DOWNGRADE", "KEEP")] == [
        "REMOVE", "MODIFY", "DOWNGRADE (Elite only)", "KEEP"]
    assert rd.verdict_word({"verdict": "MODIFY", "action": "SWITCH"}) == "MODIFY"


def test_older_slate_is_unchanged():
    model, _ = base._model(booking=base._booking)
    assert not model["hfpts"] and model["slip_labels"]["TOP39"] == "Top best 39"
    t = base._text(rd.render_page(model))
    assert "Opus halved the stake" in t and "Sonnet" not in t and "P(all win)" not in t


def test_reviewed_never_exceeds_legs():
    model, _ = base._model(lambda m: m["analyst"].update(reviewed=198, shortlisted=138, status="on"))
    assert "reviewed 138 of 138 legs" in base._text(rd._opus_status(model))


def _stray_sfpt(m):
    """HFPTS board whose stray pick (and its slip leg) carries an `sfpt_*` market id the old list lacks."""
    _hfpts(m)
    rec = next(r for r in m["records"] if r["eventId"] == m["_stray"])
    rec["pick"]["market_id"] = "sfpt_31_no"
    for leg in m["slips"]["TOP39"]:
        if leg["eventId"] == m["_stray"]:
            leg["market_id"] = "sfpt_31_no"


def test_hfpts_board_shows_every_pick_record_with_a_new_engine_market_id():
    model, m = base._model(_stray_sfpt, booking=_booking)
    assert model["hfpts"] and model["hidden_not_allowed"] == []
    assert len(model["picks"]) == sum(1 for r in m["records"] if r["status"] == "PICK")
    html = rd.render_page(model)
    rec = next(r for r in m["records"] if r["eventId"] == m["_stray"])
    assert f'{rec["home"]} v {rec["away"]}' in base._text(html) or rec["home"] in base._text(html)


def test_old_engine_board_still_hides_a_not_allowed_market():
    def stray(m):
        rec = next(r for r in m["records"] if r["eventId"] == m["_stray"])
        rec["pick"]["market_id"] = "sfpt_31_no"
    model, m = base._model(stray, booking=base._booking)
    assert not model["hfpts"]
    assert any(h["kind"] == "pick" and h["market_id"] == "sfpt_31_no" for h in model["hidden_not_allowed"])
    assert len(model["picks"]) == sum(1 for r in m["records"] if r["status"] == "PICK") - 1
