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


# ── the ten-slip HFPTS engine (2026-11-02) ───────────────────────────────────

TEN = ("ELITE_BANKERS", "TOP39", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER", "HALVES", "RESULTS",
       "RANDOM_25", "MORNING_KO", "EVENING_KO")
TEN_LABELS = ["Bankers Core", "Top best 40", "BTTS/GG", "Goals", "Corners", "Halves", "Defence & Results",
              "Random 25", "Morning KO", "Evening KO"]


def _ten(m):
    """Rewrite the seven fixture as the ten-slip engine writes it: no DEFENCE / SPECIALS / XG_BACKED, a
    RANDOM_25 slip, a `<KIND>_CORE` slip and meta for every kind, `sfpt.srcs` on the Top best 40 legs."""
    top = m["slips"]["TOP39"]
    for k in ("DEFENCE", "SPECIALS", "XG_BACKED"):
        m["slips"].pop(k, None)
        m["slips_meta"].pop(k, None)
    m["slips"]["RANDOM_25"] = list(top[:5])
    for i, leg in enumerate(top):
        # leg 0 has a poor source agreement and a thin gap; the others agree and clear the gap
        raws = (0.9, 0.4, 0.4, 0.4) if i == 0 else (0.9, 0.9, 0.9, 0.7)
        leg["sfpt"] = {"fam": "BTTS", "p_stats": 0.62 if i else 0.56, "p_mkt": 0.55,
                       "srcs": [{"name": f"s{j}", "raw": r, "w": 1.0, "n": 5, "kind": "freq"} for j, r in enumerate(raws)]}
    for i, r in enumerate(r for r in m["records"] if r["status"] == "PICK"):
        r["pick"]["sfpt"] = dict(top[0]["sfpt"] if i == 0 else top[1]["sfpt"])
    for k in TEN:
        legs = m["slips"].get(k) or []
        m["slips_meta"][k] = {"max_legs": 40, "n_legs": len(legs), "p_joint": 0.01, "total_odds": 64.0}
        m["slips"][k + "_CORE"] = list(legs[:2])
        m["slips_meta"][k + "_CORE"] = {"n_legs": min(2, len(legs)), "p_joint": 0.2, "total_odds": 3.0}
    m["slips_meta"]["RANDOM_25"]["max_legs"] = 25


def _ten_booking(m):
    b = base._booking(m)
    for k in TEN:
        legs = m["slips"].get(k) or []
        if not legs:
            continue
        b["codes"][k] = {"code": f"FULL_{k}", "legCount": len(legs), "totalOdds": 9.0}
        b["codes"][k + "_CORE"] = {"code": f"CORE_{k}", "legCount": min(2, len(legs)), "totalOdds": 3.0}
    return b


@pytest.fixture(scope="module")
def ten():
    model, m = base._model(_ten, booking=_ten_booking)
    html = rd.render_page(model)
    return {"model": model, "m": m, "html": html, "text": base._text(html)}


def test_ten_slips_in_order_with_labels_and_a_note_each(ten):
    model = ten["model"]
    drawn = [k for k in TEN if ten["m"]["slips"].get(k)]
    assert tuple(k for k in model["slip_order"] if k in drawn) == tuple(drawn)
    assert list(model["slip_order"]) == [k for k in TEN if k in model["slip_order"]]
    assert set(model["slip_order"]) == set(TEN)
    assert [model["slip_labels"][k] for k in TEN] == TEN_LABELS
    assert all(r["note"] for r in model["slip_rows"])
    assert not {"DEFENCE", "SPECIALS", "XG_BACKED"} & set(model["slip_order"])
    assert "full match only" in next(r["note"] for r in model["slip_rows"] if r["key"] == "BTTS_GG")


def test_the_xg_panel_is_gone(ten):
    assert "xg-slip" not in ten["html"] and "xG slip" not in ten["text"]


def test_every_slip_core_code_is_drawn(ten):
    t = ten["text"]
    for k in TEN:
        if ten["m"]["slips"].get(k):
            assert f"CORE_{k}" in t and t.index(f"CORE_{k}") < t.index(f"FULL_{k}"), k
    assert ten["html"].count("<tr data-slip=") == len(ten["model"]["slip_order"])


def test_core_legs_are_read_from_the_core_slip_when_the_booking_names_none(ten):
    row = next(r for r in ten["model"]["slip_rows"] if r["key"] == "BTTS_GG")
    assert row["core"] and row["core"]["event_ids"] == {str(l["eventId"]) for l in ten["m"]["slips"]["BTTS_GG_CORE"]}


def test_slip_meta_figures_are_shown(ten):
    row = next(r for r in ten["model"]["slip_rows"] if r["key"] == "RANDOM_25")
    ms = row["meta_stats"]
    assert ms["n_legs"] == 5 and ms["total_odds"] == 64.0 and abs(ms["mean_odds"] - 64.0 ** (1 / 5)) < 1e-9
    assert "mean odds" in ten["text"] and "P(all win) 1.00%" in ten["text"]


def test_slip_key_maps_the_new_labels():
    assert rd.slip_key("Defence & Results", True) == "RESULTS"
    assert rd.slip_key("Random 25", True) == "RANDOM_25"
    assert rd.slip_key("RANDOM_25_CORE", True) == "RANDOM_25_CORE"
    assert rd.slip_key("Morning KO Core", True) == "MORNING_KO_CORE"
    assert rd.slip_key("Defence", True) == "DEFENCE"  # the legacy slip still resolves


def test_older_hfpts_layout_keeps_its_twelve_kinds():
    model, _ = base._model(_hfpts, booking=_booking)
    assert not rd.is_ten_slip(model["method"]) and "DEFENCE" in model["slip_order"]


def _audit(model):
    return {i["id"]: i for i in rd.self_audit(model)}


def test_source_agreement_replaces_no_group_against(ten):
    a = _audit(ten["model"])["flags"]
    assert "sources agree" in a["title"] and "against" not in a["title"]
    assert a["violations"] == 1 and "25% of the sources agree" in a["detail"]


def test_two_point_gap_rule_in_value_gates(ten):
    a = _audit(ten["model"])["value_gates"]
    assert "2 points or more" in a["title"]
    # the first leg's gap is 1 point (0.56 - 0.55): the only failure among the legs that carry sfpt
    assert a["violations"] >= 1 and "gap +1.0" in a["detail"]


def test_btts_slip_holds_full_time_btts_only():
    def half(m):
        _ten(m)
        m["slips"]["BTTS_GG"][0]["sfpt"]["fam"] = "BTTS_H1"
    model, _ = base._model(half, booking=_ten_booking)
    d = _audit(model)["slip_rules"]["detail"]
    assert "not BTTS" in d and d.count("not BTTS") == 1
    assert rd.is_full_time_btts({"sfpt": {"fam": "BTTS"}}, "x") and not rd.is_full_time_btts({"sfpt": {"fam": "BTTS_H1"}}, "btts_yes")
    assert rd.is_full_time_btts({}, "btts_yes") and not rd.is_full_time_btts({}, "ou_o25")


def _split(m, swap=False):
    """Morning = the earlier two Top best 40 legs, Evening = the next two (swap=True reverses the order)."""
    _ten(m)
    top = m["slips"]["TOP39"]
    for i, leg in enumerate(top[:4]):
        leg["kickoff_utc"] = f"2026-10-09T{8 + 3 * i:02d}:00:00Z"
    a, b = [dict(l) for l in top[:2]], [dict(l) for l in top[2:4]]
    m["slips"]["MORNING_KO"], m["slips"]["EVENING_KO"] = (b, a) if swap else (a, b)


def test_morning_evening_audit_is_median_split_not_fixed_window_on_hfpts():
    # 08:00 and 11:00 are outside the old 10:00-14:00 window, yet an earlier-half Morning slip passes
    model, _ = base._model(_split, booking=_ten_booking)
    ok = _audit(model)["slip_rules"]
    assert "kickoff" not in ok["detail"] and "Top best 40" not in ok["detail"]
    notes = {r["key"]: r["note"] for r in model["slip_rows"]}
    assert "earlier half" in notes["MORNING_KO"] and "later half" in notes["EVENING_KO"]
    assert "10:00" not in notes["MORNING_KO"] and "14:00" not in notes["EVENING_KO"]
    bad, _ = base._model(lambda m: _split(m, swap=True), booking=_ten_booking)
    assert "kickoff order" in _audit(bad)["slip_rules"]["detail"]


def test_rule_only_verdicts_are_not_sonnet_reviews_and_a_partial_review_warns():
    keys = ["e1|k1", "e2|k2"]
    an = {"verdicts": {"e1|k1": {"verdict": "KEEP", "action": "KEEP", "source": "deterministic"},
                       "e2|k2": {"verdict": "KEEP", "action": "KEEP", "source": "llm"}}}
    note = None
    m = {"hfpts": True, "verify": None, "seven": True, "analyst": {"status": "partial", "reviewed": 8, "shortlisted": 10,
                                                                   "unreviewed": ["x", "y"], "unreviewed_refills": 2}}
    html = rd.render_verifier(m)
    assert "Not every leg was reviewed by Sonnet" in html and "2 of them refilled" in html and "reviewed 8 of 10" in html
    on = dict(m, analyst={"status": "on", "reviewed": 10, "shortlisted": 10})
    assert "Not every leg" not in rd.render_verifier(on)
    assert "The Verifier did not run" not in rd.render_verifier(dict(m, analyst={"status": "replay", "reviewed": 3, "shortlisted": 3}))


def test_self_audit_exempts_corner_totals_from_the_gap_and_coverage_legs_from_the_80_percent_bar():
    def corner(m):
        _ten(m)
        next(r for r in m["records"] if r["status"] == "PICK")["pick"]["sfpt"]["fam"] = "Corners Total"      # gap +1.0 fails the 2-point rule for any other family
    model, _ = base._model(corner, booking=_ten_booking)
    assert "gap +1.0" not in _audit(model)["value_gates"]["detail"]

    def cov(m):
        _ten(m)
        sf = [r for r in m["records"] if r["status"] == "PICK"][1]["pick"]["sfpt"]
        sf["fam"] = "1UP"
        sf["srcs"] = [{"name": "home last games", "p": 0.7, "raw": 0.7, "n": 5, "w": 1.0, "kind": "freq"},
                      {"name": "away last games", "p": 0.7, "raw": 0.7, "n": 5, "w": 1.0, "kind": "freq"},
                      {"name": "form-goals model", "p": 0.4, "raw": 0.4, "n": 5, "w": 0.8, "kind": "model"}]      # 67% agree
    model2, _ = base._model(cov, booking=_ten_booking)
    assert "PSV" not in _audit(model2)["flags"]["detail"] or _audit(model2)["flags"]["violations"] == 1      # only leg 0 (25% agree) fails; the 67% 1UP leg passes
    assert _audit(model2)["flags"]["violations"] == 1


# ── 2026-11-09 renderer fixes: LOWCONF wording, book model, partial reason, web evidence, unbookable ──

def _lowconf_fix(m):
    _hfpts(m)
    top = m["slips"]["TOP39"]
    top[0]["sfpt"].update(p_mm=0.58, ev_mm=-0.031)
    vs = m["analyst"]["verdicts"]
    k1, k2, k3 = (f'{l["eventId"]}|{l["type_key"]}' for l in top[1:4])
    vs[k1] = {"verdict": "KEEP", "action": "KEEP", "source": "deterministic"}
    vs[k2] = {"verdict": "KEEP", "action": "KEEP", "source": "llm"}
    vs[k3] = {"verdict": "REMOVE", "action": "VETO", "source": "deterministic"}
    m["analyst"].update(status="partial", reason="session limit hit", lowconf_unreviewed=3,
                        web_stats={"cached": 2, "ok": 5, "empty": 1, "timeout": 1, "error": 0,
                                   "skipped_budget": 1, "skipped_max": 0, "elapsed_s": 41.6})


def test_lowconf_wording_book_model_partial_reason_web_stats():
    model, _ = base._model(_lowconf_fix, booking=_booking)
    t = base._text(rd.render_page(model))
    assert "Not reviewed by Sonnet" in t and "Rules only" not in t
    assert "Rules: REMOVE" in t and "Sonnet verifier: KEEP" in t
    assert "stats 62% vs odds 55%, book model 58% (EV -3.1%)" in t
    model["verify"] = None
    v = base._text(rd.render_verifier(model))
    assert "Web evidence: ok 5, cached 2, empty 1, timed out 1, not reached 1 of 10 fixtures (42s)" in v
    assert "Why the review is partial: the review reached its limit" in v
    assert not rd._PLACEHOLDERS.search(t)


def test_lowconf_note_and_absent_fields_print_nothing():
    legs = [{"eventId": "e1", "type_key": "k"}]
    assert rd.book_model_text({"p_mm": 0.6}) == ", book model 60%"
    assert rd.book_model_text({}) == "" and rd.book_model_text({"ev_mm": 0.1}) == ""
    assert rd._web_stats_line(None) == "" and rd._web_stats_line({}) == ""
    cc = {"label": "X", "type_key": "x", "odds": 1.5, "p": 0.6, "fair": 0.5, "edge": 0.1, "bookable": False,
          "p_mm": 0.55, "ev_mm": 0.02, "reason_plain": "r", "stage_plain": "s"}
    cell = base._text(rd._closest_cell(cc))
    assert "(not bookable on SportyBet)" in cell and "book model 55% (EV +2.0%)" in cell
    assert "not bookable" not in base._text(rd._closest_cell(dict(cc, bookable=True)))
    assert "not bookable" not in base._text(rd._closest_cell({k: v for k, v in cc.items() if k != "bookable"}))
    m = {"hfpts": True, "verify": None, "seven": True, "analyst": {"status": "partial", "reviewed": 8, "shortlisted": 10}}
    assert "2 of 10 legs not read" in base._text(rd.render_verifier(m))
    m["analyst"]["reason"] = "rate limit"
    assert "the review reached its limit" in base._text(rd.render_verifier(m))


# ── 2026-11-09 review fixes: LOWCONF band / youth from method.cfg (P1-4), a hard live swap Sonnet read (P2-7) ──

def test_lowconf_note_reads_the_engine_band_and_youth_rule():
    old = rd.slip_notes_hfpts({}, {}, None, None)["LOWCONF"]
    assert "odds 1.25 to 2.50, no women's or youth matches" in old                 # no cfg recorded: the old text
    new = rd.slip_notes_hfpts({}, {}, None, None, {"min_odds": 1.16, "max_odds": 2.5, "lowconf_nonsenior": True})["LOWCONF"]
    assert "odds 1.16 to 2.50" in new and "youth and reserve matches only here, labelled" in new and "1.25" not in new
    off = rd.slip_notes_hfpts({}, {}, None, None, {"min_odds": 1.25, "max_odds": 2.5, "lowconf_nonsenior": False})["LOWCONF"]
    assert off == old


def _hard_swap(m):
    _hfpts(m)
    top = m["slips"]["TOP39"]
    k = f'{top[1]["eventId"]}|{top[1]["type_key"]}'
    m["analyst"]["verdicts"][k] = {"verdict": "MODIFY", "action": "SWITCH", "source": "deterministic", "hard": True,
                                   "read_by_sonnet": True, "to": "Over/Under Over 1.5", "evidence": ["live.odds_now"],
                                   "note": "live re-check: odds now 2.71 outside 1.16-2.5; swapped"}


def test_hard_live_swap_read_by_sonnet_is_not_called_unreviewed():
    model, _ = base._model(_hard_swap, booking=_booking)
    t = base._text(rd.render_page(model))
    assert "Rules: MODIFY (read by Sonnet verifier)" in t


# ── v6 phase 1: slip_layout marker and derived keys ──────────────────────────


def test_slip_layout_marker_wins_and_the_sniff_is_the_fallback():
    assert rd._slip_layout({"slip_layout": "ladder-v1", "slips": {"RANDOM_25": []}}) == "ladder-v1"
    assert rd._slip_layout({"method": {"slip_layout": "core-v1"}, "slips": {}}) == "core-v1"
    assert rd._slip_layout({"slips": {"RANDOM_25": []}}) == "core-v1"
    assert rd._slip_layout({"slips": {"TOP39": []}}) == ""
    assert rd._meta_maths({"slip_layout": "ladder-v1"}) and not rd._meta_maths({"slip_layout": "core-v1"})


def test_core_v1_marker_without_random_25_keeps_the_current_layout():
    def no_random(m):
        _ten(m)
        for k in ("RANDOM_25", "RANDOM_25_CORE"):
            m["slips"].pop(k, None)
            m["slips_meta"].pop(k, None)
        m["slip_layout"] = "core-v1"
    model, _ = base._model(no_random, booking=_ten_booking)
    assert "RANDOM_25" not in model["slip_order"]
    assert model["slip_labels"]["TOP39"] == "Top best 40" and model["slip_labels"]["ELITE_BANKERS"] == "Bankers Core"
    assert not any(k.endswith("_CORE") for k in model["slip_order"])


def test_unknown_derived_key_is_named_by_its_meta_label():
    def rung(m):
        _ten(m)
        m["slip_layout"] = "ladder-v1"
        m["slips"]["TOP39_TOP3"] = list(m["slips"]["TOP39"][:3])
        m["slips_meta"]["TOP39_TOP3"] = {"derived_of": "TOP39", "derived_rule": {"first": 3}, "n_legs": 3,
                                         "label": "Top best 40 (Top 3)", "p_joint": 0.2, "total_odds": 3.0}
    model, _ = base._model(rung, booking=_ten_booking)
    t = base._text(rd.render_page(model))
    assert model["slip_labels"]["TOP39_TOP3"] == "Top best 40 (Top 3)" and "Top best 40 (Top 3)" in t
    assert "TOP39_TOP3" not in t and "undefined" not in t


def test_derived_key_without_meta_label_falls_back_to_its_base_name():
    assert rd._derived_base("TOP39_TOP5", {}, ("TOP39",)) == "TOP39"
    assert rd._derived_base("NOPE_TOP5", {}, ("TOP39",)) is None
    assert rd._derived_base("X", {"X": {"derived_of": "TOP39"}}, ("TOP39",)) == "TOP39"


def test_derived_key_without_meta_label_is_named_like_settlement():
    def rung(m):
        _ten(m)
        m["slip_layout"] = "ladder-v1"
        m["slips"]["TOP39_TOP3"] = list(m["slips"]["TOP39"][:3])
        m["slips_meta"].pop("TOP39_TOP3", None)
    model, _ = base._model(rung, booking=_ten_booking)
    assert model["slip_labels"]["TOP39_TOP3"] == "Top best 40 (Top 3)"
