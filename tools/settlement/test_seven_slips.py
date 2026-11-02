"""[§23] Settling the seven slips of METHOD_VERSION 2026-10-15.1, and the corner dispersion fit - offline, synthetic.

The seven keys are fresh, so the history of the older slips never mixes with them. The thirteen older
kinds stay known so old reports still settle. Corner lines 5.5-12.5 (match total) and 1.5-6.5 (one team)
grade on the recorded corner counts. `fit_method_state` writes `corners_var_ratio = {phi, n}` with
phi = sum((y - lam)^2) / sum(lam) clamped to [1, 2].

Run: `python -m pytest tools/settlement/test_seven_slips.py -q`
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tools import settle_daily as sd  # noqa: E402
from tools.settlement import directive, fit_method_state as fms, grading, panel  # noqa: E402
from tools.settlement.test_directive_settlement import cand, method, rec  # noqa: E402

SEVEN = directive.SEVEN_SLIP_KINDS
LABELS = ["Elite / Bankers", "Top best 40", "BTTS/GG", "Goals", "Corners", "Morning kickoffs", "Evening kickoffs"]


def ent(n, c):
    return {"eventId": f"sr:match:{n}", "type_key": c["type_key"], "tier": "STRONG", "odds": c["odds"]}


def corner(subj, line, odds=1.5):
    """A corner candidate as the seven-slip method file lists it in `candidates`: a contract type, no `line`."""
    name = {"T": "Corners - Over/Under", "H": "Home Team Total Corners", "A": "Away Team Total Corners"}[subj]
    stem = {"T": "corners_over_", "H": "corners_home_over_", "A": "corners_away_over_"}[subj]
    pre = {"T": "cor_t_o", "H": "cor_h_o", "A": "cor_a_o"}[subj]
    c = cand(f"{name} Over {line:g}", stem + f"{line:g}".replace(".", "_"), odds=odds, fair=0.6, p=0.7, tier="STRONG")
    c["market_id"] = pre + f"{line:g}".replace(".", "")
    return c


def results(*rows):
    """rows: (n, ft, ht, corners) -> recorded results (SYNTHETIC)."""
    out = []
    for n, ft, ht, cor in rows:
        r = {"event_id": f"sr:match:{n}", "home_goals": ft[0], "away_goals": ft[1], "home_goals_ht": ht[0],
             "away_goals_ht": ht[1], "source": "synthetic"}
        if cor is not None:
            r["corners"] = {"home": cor[0], "away": cor[1]}
        out.append(r)
    return {"_note": "SYNTHETIC", "results": out}


def seven_method():
    """Five fixtures. 1: Over 1.5 wins. 2: BTTS Yes wins. 3: Under 3.5 loses. 4: Home corners Over 3.5 wins.
    5: total corners Over 9.5 loses."""
    c1 = cand("Over/Under Over 1.5", "over15", odds=1.3, fair=0.74, p=0.8, tier="STRONG", market_id="ou_o15")
    c2 = cand("GG/NG Yes", "btts_yes", odds=1.8, fair=0.55, p=0.62, tier="STRONG", market_id="btts_yes")
    c3 = cand("Over/Under Under 3.5", "under35", odds=1.4, fair=0.7, p=0.76, tier="STRONG", market_id="ou_u35")
    c4 = corner("H", 3.5)
    c5 = corner("T", 9.5)
    recs = [rec(i + 1, c) for i, c in enumerate((c1, c2, c3, c4, c5))]
    slips = {k: [] for k in SEVEN}
    slips["ELITE_BANKERS"] = [ent(1, c1)]
    slips["TOP39"] = [ent(1, c1), ent(2, c2), ent(3, c3), ent(4, c4), ent(5, c5)]
    slips["BTTS_GG"] = [ent(2, c2)]
    slips["GOALS_ONLY"] = [ent(1, c1), ent(3, c3)]
    slips["CORNERS_OVER"] = [ent(4, c4), ent(5, c5)]
    slips["EVENING_KO"] = [ent(1, c1), ent(2, c2)]
    m = method(recs, slips)
    m["METHOD_VERSION"] = "2026-10-15.1"
    m["seven"] = True
    m["slips_meta"] = {k: {"max_legs": 15 if k == "ELITE_BANKERS" else 39, "legs": len(v), "book_by_default": True}
                       for k, v in slips.items()}
    m["board"] = list(slips["TOP39"])
    return m


RES = results(
    (1, (2, 1), (1, 0), None),
    (2, (1, 1), (0, 0), None),
    (3, (3, 1), (1, 1), None),          # 4 goals: Under 3.5 loses
    (4, (1, 0), (0, 0), (5, 3)),        # home corners 5 > 3.5
    (5, (0, 0), (0, 0), (4, 4)),        # 8 corners < 9.5
)


def settle(m, res=RES, **kw):
    return sd.settle_method(m, "2026-10-15", recorded=res, **kw)


def slip(rep, kind):
    return next(s for s in rep["slips"] if s["kind"] == kind)


# ── kinds and labels ─────────────────────────────────────────────────────────

def test_the_seven_kinds_and_labels_are_known_in_the_owners_order():
    assert SEVEN == ("ELITE_BANKERS", "TOP39", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER", "MORNING_KO", "EVENING_KO")
    assert [directive.SLIP_LABELS[k] for k in SEVEN] == LABELS
    assert set(SEVEN) <= set(directive.METHOD_SLIP_KINDS)
    # the older kinds stay known, in their old order, so old reports still settle
    assert directive.METHOD_SLIP_KINDS[: len(directive.ELEVEN_SLIP_KINDS)] == directive.ELEVEN_SLIP_KINDS
    assert set(directive.LEGACY_SLIP_KINDS) <= set(directive.METHOD_SLIP_KINDS)
    assert directive.SLIP_LABELS["CORNERS"] == "Corners Only" and directive.SLIP_LABELS["ELITE"] == "Elite Gate"
    # no seven key collides with an older key
    assert not set(SEVEN) & (set(directive.ELEVEN_SLIP_KINDS) | set(directive.LEGACY_SLIP_KINDS))


def test_a_seven_slip_file_reports_its_slips_in_order_as_known_kinds():
    rep = settle(seven_method())
    kinds = [s["kind"] for s in rep["slips"]]
    assert kinds == list(SEVEN)
    assert slip(rep, "MORNING_KO")["legs"] == 0                    # an empty slip has a row with no legs
    assert all(s["known_kind"] for s in rep["slips"])
    assert [s["label"] for s in rep["slips"]] == [directive.SLIP_LABELS[k] for k in kinds]


def test_the_board_of_a_seven_slip_file_is_the_top_best_39_slip():
    m = seven_method()
    m["board"] = []                       # the slip decides, not a stale board list
    rep = settle(m)
    on_board = {r["eventId"] for r in rep["rows"] if r["on_board"]}
    assert on_board == {f"sr:match:{n}" for n in range(1, 6)}
    m["slips"]["TOP39"] = m["slips"]["TOP39"][:2]
    rep = settle(m)
    assert {r["eventId"] for r in rep["rows"] if r["on_board"]} == {"sr:match:1", "sr:match:2"}


def test_each_seven_slip_settles_on_its_legs():
    rep = settle(seven_method())
    assert slip(rep, "ELITE_BANKERS")["verdict"] == "won"
    assert slip(rep, "BTTS_GG")["verdict"] == "won"                   # 1-1
    assert slip(rep, "GOALS_ONLY")["verdict"] == "lost"               # Under 3.5 lost on 4 goals
    cor = slip(rep, "CORNERS_OVER")
    assert cor["verdict"] == "lost" and cor["n_won"] == 1 and cor["n_lost"] == 1
    assert slip(rep, "TOP39")["verdict"] == "lost"
    assert slip(rep, "EVENING_KO")["verdict"] == "won"


def test_ledger_rows_carry_the_seven_slip_names():
    rep = settle(seven_method())
    by_event = {r["eventId"]: r for r in rep["rows"]}
    assert by_event["sr:match:1"]["slips"] == ["ELITE_BANKERS", "TOP39", "GOALS_ONLY", "EVENING_KO"]
    assert by_event["sr:match:2"]["slipKinds"] == sorted(["TOP39", "BTTS_GG", "EVENING_KO"])
    assert by_event["sr:match:4"]["slips"] == ["TOP39", "CORNERS_OVER"]


def test_a_booked_seven_ticket_replaces_the_method_membership():
    m = seven_method()
    booking = {"tickets": [{"kind": "CORNERS_OVER", "code": "COR1", "totalOdds": 1.5, "legCount": 1, "legs": [
        {"slip": "CORNERS_OVER", "eventId": "sr:match:4", "typeKey": m["slips"]["CORNERS_OVER"][0]["type_key"],
         "odds": 1.5, "oddsAnalysed": 1.5, "oddsLive": 1.5, "drift": 0.0}]}]}
    rep = settle(m, booking=booking)
    cor = slip(rep, "CORNERS_OVER")
    assert cor["booked"] is True and cor["booking_code"] == "COR1" and cor["legs"] == 1 and cor["verdict"] == "won"
    assert cor["dropped_legs"] == 1
    assert slip(rep, "TOP39")["booked"] is False


def test_the_panel_slip_table_lists_the_seven_with_their_names():
    rows = []
    for i, k in enumerate(("EVENING_KO", "ELITE_BANKERS", "TOP39", "CORNERS_OVER")):
        rows.append({"date": "2026-10-15", "result": "W", "fair": 0.7, "q": 0.7, "pnl": 0.5, "slipKinds": [k]})
    out = panel.slip_table(rows)
    assert [t["kind"] for t in out] == ["ELITE_BANKERS", "TOP39", "CORNERS_OVER", "EVENING_KO"]   # owner order
    assert [t["label"] for t in out] == ["Elite / Bankers", "Top best 40", "Corners", "Evening kickoffs"]
    # an old kind keeps its own order and name
    old = panel.slip_table([{"date": "d", "result": "W", "fair": 0.5, "slipKinds": ["ELITE"]}])
    assert old[0]["kind"] == "ELITE" and old[0]["label"] == "Elite Gate"


# ── corners ──────────────────────────────────────────────────────────────────

TOTAL_LINES = [5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5]
TEAM_LINES = [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]


@pytest.mark.parametrize("line", TOTAL_LINES)
def test_total_corner_lines_grade_on_the_sum(line):
    c = corner("T", line)
    assert directive.grading_type(c["contract_market_type"]) == (f"corners_over_{line:g}".replace(".", "_"), None)
    mr = grading.MatchResult(home_goals=0, away_goals=0, corners=(int(line) + 1, 0))
    assert grading.grade_leg(c["contract_market_type"], mr, odds=1.5).result_letter == "W"
    mr = grading.MatchResult(home_goals=0, away_goals=0, corners=(int(line), 0))
    assert grading.grade_leg(c["contract_market_type"], mr, odds=1.5).result_letter == "L"


@pytest.mark.parametrize("subj", ["H", "A"])
@pytest.mark.parametrize("line", TEAM_LINES)
def test_team_corner_lines_grade_on_that_teams_count(subj, line):
    c = corner(subj, line)
    win = (int(line) + 1, 0) if subj == "H" else (0, int(line) + 1)
    lose = (int(line), 20) if subj == "H" else (20, int(line))
    assert grading.grade_leg(c["contract_market_type"], grading.MatchResult(home_goals=0, away_goals=0, corners=win), odds=1.5).result_letter == "W"
    assert grading.grade_leg(c["contract_market_type"], grading.MatchResult(home_goals=0, away_goals=0, corners=lose), odds=1.5).result_letter == "L"


def test_a_corner_row_with_no_contract_type_and_no_line_reads_the_line_off_its_market_id():
    for mid, want in (("cor_t_o95", "corners_over_9_5"), ("cor_t_o125", "corners_over_12_5"), ("cor_t_o55", "corners_over_5_5"),
                      ("cor_h_o15", "corners_home_over_1_5"), ("cor_h_o65", "corners_home_over_6_5"),
                      ("cor_a_o35", "corners_away_over_3_5")):
        assert directive.corner_market_type({"market_id": mid}) == want
    assert directive.corner_market_type({"market_id": "cor_t_o"}) is None           # no digits
    assert directive.corner_market_type({"market_id": "ou_o25"}) is None            # not a corner
    # an explicit `line` still wins
    assert directive.corner_market_type({"market_id": "cor_t_o95", "line": 8.5}) == "corners_over_8_5"


def test_every_contract_type_the_seven_slip_engine_writes_can_be_graded():
    mr = grading.MatchResult(home_goals=2, away_goals=1, home_goals_ht=1, away_goals_ht=0, corners=(7, 4))
    types = ["over15", "over20", "over25", "over30", "under35", "under45", "team_home_over05", "team_away_over05",
             "team_home_over15", "team_away_over15", "home_or_over25", "away_or_over25", "bh_under15_no", "btts_yes",
             "gb_match_2_5", "gb_match_3_5", "gb_home_1_3", "gb_away_1_3", "gb_home_2_3", "gb_away_2_3"]
    types += [f"corners_over_{l:g}".replace(".", "_") for l in TOTAL_LINES]
    for stem in ("corners_home_over_", "corners_away_over_"):
        types += [stem + f"{l:g}".replace(".", "_") for l in TEAM_LINES]
    for ct in types:
        gt, err = directive.grading_type(ct)
        assert err is None, ct
        assert grading.grade_leg(gt, mr, odds=1.5) is not None, ct


def test_btts_yes_grades_on_both_teams_scoring():
    mr = lambda h, a: grading.MatchResult(home_goals=h, away_goals=a)  # noqa: E731
    assert grading.grade_leg("btts_yes", mr(1, 1), odds=1.8).result_letter == "W"
    assert grading.grade_leg("btts_yes", mr(2, 0), odds=1.8).result_letter == "L"
    assert grading.grade_leg("btts_yes", mr(0, 0), odds=1.8).result_letter == "L"


def test_a_corner_leg_with_no_count_stays_open_never_lost():
    rep = settle(seven_method(), results((1, (2, 1), (1, 0), None), (2, (1, 1), (0, 0), None), (3, (1, 0), (0, 0), None),
                                         (4, (1, 0), (0, 0), None), (5, (0, 0), (0, 0), None)))
    cor = slip(rep, "CORNERS_OVER")
    assert cor["verdict"] == "unsettled" and cor["n_lost"] == 0 and "corner count absent" in cor["reason"]


# ── corner leg lambda / actual (the stamps for the dispersion fit) ───────────

def test_corner_subject_lambda_and_actual():
    r = {"corners": {"groups": {"Recent5": {"lt": 10.0, "lh": 6.0, "la": 4.0, "w": 0.7},
                                "SeasonTable": {"lt": 12.0, "lh": 7.0, "la": 5.0, "w": 1.0}}}}
    assert directive.corner_subject({"market_id": "cor_t_o95"}) == "T"
    assert directive.corner_subject({"market_id": "cor_h_o35"}) == "H"
    assert directive.corner_subject({"market_id": "cor_a_o45"}) == "A"
    assert directive.corner_subject({"market_id": "ou_o25"}) is None
    w = 0.7 + 1.0
    assert directive.corner_lambda(r, {"market_id": "cor_t_o95"}) == pytest.approx((0.7 * 10 + 12) / w)
    assert directive.corner_lambda(r, {"market_id": "cor_h_o35"}) == pytest.approx((0.7 * 6 + 7) / w)
    assert directive.corner_lambda(r, {"market_id": "cor_a_o45"}) == pytest.approx((0.7 * 4 + 5) / w)
    assert directive.corner_lambda(r, {"market_id": "ou_o25"}) is None
    assert directive.corner_lambda({}, {"market_id": "cor_t_o95"}) is None
    assert directive.corner_actual((7, 4), {"market_id": "cor_t_o95"}) == 11
    assert directive.corner_actual((7, 4), {"market_id": "cor_h_o35"}) == 7
    assert directive.corner_actual((7, 4), {"market_id": "cor_a_o45"}) == 4
    assert directive.corner_actual(None, {"market_id": "cor_t_o95"}) is None
    assert directive.corner_actual((7, 4), {"market_id": "ou_o25"}) is None


# ── the dispersion fit ───────────────────────────────────────────────────────

def obs(pairs, subject="T"):
    """Corner rows, one match each: (y, lam)."""
    return [{"date": "2026-10-15", "eventId": f"sr:match:{i}", "type_key": "Corners - Over/Under Over 9.5",
             "market_type": "corners_over_9_5", "corner_y": y, "corner_lam": lam, "corner_subject": subject, "outcome": 1}
            for i, (y, lam) in enumerate(pairs)]


def test_phi_is_the_sum_of_squared_errors_over_the_sum_of_lambda():
    # (14,10) (6,10) (13,9) (5,9): squares 16 each = 64; sum lambda = 38; phi = 64/38
    rows = obs([(14, 10), (6, 10), (13, 9), (5, 9)])
    got = fms.fit_corners_var_ratio(rows, min_n=4)
    assert got == {"phi": round(64 / 38, 6), "n": 4}
    assert got["phi"] == pytest.approx(1.684211, abs=1e-6)


def test_phi_is_clamped_to_one_and_two():
    low = fms.fit_corners_var_ratio(obs([(10, 9), (12, 11), (7, 8)]), min_n=3)       # 3 / 28 = 0.107 -> 1.0
    assert low == {"phi": 1.0, "n": 3}
    high = fms.fit_corners_var_ratio(obs([(20, 10), (0, 10)]), min_n=2)              # 200 / 20 = 10 -> 2.0
    assert high == {"phi": 2.0, "n": 2}


def test_phi_needs_the_minimum_count_and_a_positive_lambda():
    assert fms.fit_corners_var_ratio(obs([(14, 10)] * 3), min_n=200) is None
    rows = obs([(14, 10), (6, 10)]) + obs([(5, 0.0), (5, None)])
    assert fms.fit_corners_var_ratio(rows, min_n=2)["n"] == 2                       # lam <= 0 / missing never count
    assert fms.fit_corners_var_ratio([], min_n=1) is None


def test_phi_counts_one_observation_per_match_and_subject():
    # the lines of one subject share one y and one lam: three lines of the same match are ONE observation
    base = obs([(14, 10)])[0]
    rows = [dict(base, type_key=f"Corners - Over/Under Over {l}", market_type=f"corners_over_{l}".replace(".", "_"))
            for l in (8.5, 9.5, 10.5)]
    rows.append(dict(base, type_key="Home Team Total Corners Over 3.5", market_type="corners_home_over_3_5",
                     corner_subject="H", corner_y=6, corner_lam=5))
    got = fms.fit_corners_var_ratio(rows, min_n=1)
    assert got["n"] == 2                                                           # total + home, not 4
    assert got["phi"] == pytest.approx(max(1.0, (16 + 1) / (10 + 5)))


def test_a_push_or_half_result_row_still_carries_its_count():
    rows = obs([(14, 10), (6, 10)])
    rows[0]["outcome"] = "push"
    rows[1]["outcome"] = None
    assert fms.fit_corners_var_ratio(rows, min_n=2)["n"] == 2


PARAMS = {
    "METHOD_VERSION": "2026-10-15.1",
    "recalibration": {"classes": ["G"], "p_clip": [0.02, 0.98], "outcomes_min_n": 10**6},
    "benter": {"outcomes_min_n": 10**6},
    "h2h": {"skill_min_n": 10**6},
    "corners": {"slip": {"var_ratio_fit_min_n": 4, "var_ratio_clamp": [1.0, 2.0]}},
}


def test_the_state_document_carries_corners_var_ratio_as_phi_and_n():
    state = fms.fit_state(obs([(14, 10), (6, 10), (13, 9), (5, 9)]), PARAMS, fitted_at="t")
    assert state["corners_var_ratio"] == {"phi": 1.684211, "n": 4}
    assert "recalibration" not in state and "benter" not in state and "h2h" not in state
    assert state["version"] == "2026-10-15.1"


def test_no_corner_fit_below_the_threshold_leaves_no_state():
    assert fms.fit_state(obs([(14, 10)] * 3), PARAMS) is None
    # the default threshold is 200 when the params file names none
    bare = {k: v for k, v in PARAMS.items() if k != "corners"}
    assert fms.fit_state(obs([(14, 10)] * 4), bare) is None


def test_the_written_state_is_what_the_corner_consumer_reads(tmp_path):
    import json

    state = fms.fit_state(obs([(14, 10), (6, 10), (13, 9), (5, 9)]), PARAMS, fitted_at="t")
    path = tmp_path / "method_state.json"
    assert fms.write_state(state, path) is True
    cv = json.loads(path.read_text(encoding="utf-8"))["corners_var_ratio"]
    assert set(cv) == {"phi", "n"} and cv["n"] >= 4 and 1.0 <= cv["phi"] <= 2.0
    # an unchanged refit is not rewritten (the file's sha does not drift)
    assert fms.write_state(fms.fit_state(obs([(14, 10), (6, 10), (13, 9), (5, 9)]), PARAMS, fitted_at="later"), path) is False


def test_core_slips_are_known_kinds_with_a_core_label():
    """[2026-10-29 HFPTS] `<KIND>_CORE` is the Core code of `<KIND>`: a real booked slip, not an unknown extra."""
    from tools.settlement import directive as D
    assert D._base_kind("TOP39_CORE") == "TOP39"
    assert D._base_kind("TOP39") == "TOP39"
    assert D._slip_label("TOP39_CORE") == "Top best 40 (Core)"
    assert D._slip_label("ELITE_BANKERS_CORE") == "Elite / Bankers (Core)"
    assert D._slip_label("TOP39") == "Top best 40"
    assert D._slip_label("MYSTERY") == "MYSTERY"
