"""[2026-10-11 W7] Settling directive-mode (`method_<date>.json`) boards - offline.

Every result here is SYNTHETIC (written inline, labelled as such); nothing reads
the network or `.tmp/`. The method records are built by `rec()` in the same shape
as spec §12 so the tests lock the translation, not a particular day's picks.

Run: `python -m pytest tools/settlement/test_directive_settlement.py -q`
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tools import settle_daily as sd  # noqa: E402
from tools.settlement import directive, ledger  # noqa: E402
from tools.settlement import families as fam  # noqa: E402

FAMS = ["Season", "Recent5", "xG(real)", "H2H", "Table", "Context"]


def cand(type_key, contract, odds=2.0, p=0.6, fair=0.5, side="", ah=None, green=None,
         opposing=None, tier=None, pivot=None, offset=0.01, **kw):
    green = FAMS[:3] if green is None else green
    c = {
        "type_key": type_key, "contract_market_type": contract, "side": side,
        "odds": odds, "p": p, "fair": fair, "p_raw": p + offset, "offset": offset,
        "edge": round(p - fair, 6), "ev": round(p * odds - 1, 6), "push": 0.0,
        "fair_method": "two_way", "share": 1.0,
        "green": green, "opposing": opposing or [], "applicable": FAMS[:3],
        "per_family": {f: {"p_raw": p, "p_q3": p, "p_debiased": p - offset,
                           "vote": "green" if f in green else "neutral"} for f in FAMS[:3]},
        "ah": ah, "pivot": pivot,
    }
    if tier:
        c["tier"] = tier
    c.update(kw)
    return c


def rec(n, pick, home=None, away=None, candidates=None, booking=None):
    pick = dict(pick)
    if booking:
        pick["booking"] = booking
    return {
        "method_version": "T.1", "eventId": f"sr:match:{n}", "home": home or f"H{n}",
        "away": away or f"A{n}", "league": "L", "kickoff_utc": "2026-10-09T18:00:00Z",
        "labels": {"goal_rich": False}, "status": "PICK",
        "calibration": {"H": 1.04, "rho": -0.1, "S": 1.05, "target_n": 100},
        "dq": {"score": 0.8}, "pick": pick, "candidates": candidates or [pick],
    }


def method(records, slips=None):
    return {"METHOD_VERSION": "T.1", "NOW": "2026-10-09T14:25:00Z",
            "calibration": {"H": 1.04, "rho": -0.1, "S": 1.05}, "records": records,
            "slips": slips or {}}


def results(*rows):
    """rows: (n, ft, ht) -> a recorded results doc (SYNTHETIC)."""
    return {"_note": "SYNTHETIC test scores", "results": [
        {"event_id": f"sr:match:{n}", "home_goals": ft[0], "away_goals": ft[1],
         "home_goals_ht": None if ht is None else ht[0],
         "away_goals_ht": None if ht is None else ht[1], "source": "synthetic"}
        for n, ft, ht in rows]}


def settle(m, res, **kw):
    return sd.settle_method(m, "2026-10-09", recorded=res, **kw)


# ── market-type grading through the method path ────────────────────────────────

AH = lambda h, s: {"ladder_key": str(h), "side": s, "handicap": h, "label": ""}  # noqa: E731

GRADE_CASES = [
    # (type_key, contract, side, ah, FT, HT, expected letter)
    # Asian handicap: whole / half / quarter, both signs
    ("AH Home (-0.5)", "ah_home_minus05", "", AH(-0.5, "home"), (1, 0), (0, 0), "W"),
    ("AH Home (-0.5)", "ah_home_minus05", "", AH(-0.5, "home"), (0, 0), (0, 0), "L"),
    ("AH Home (-1)", "ah_home_minus1", "", AH(-1.0, "home"), (1, 0), (0, 0), "P"),
    ("AH Home (-1)", "ah_home_minus1", "", AH(-1.0, "home"), (2, 0), (0, 0), "W"),
    ("AH Away (+1.5)", "ah_away_plus15", "", AH(1.5, "away"), (2, 1), (0, 0), "W"),
    ("AH Away (+1.5)", "ah_away_plus15", "", AH(1.5, "away"), (3, 1), (0, 0), "L"),
    ("AH Home (-2.5)", "ah_home_minus250", "", AH(-2.5, "home"), (3, 0), (0, 0), "W"),
    ("AH Home (+0.25)", "ah_home_plus025", "", AH(0.25, "home"), (0, 0), (0, 0), "V"),  # half-win
    ("AH Home (-0.25)", "ah_home_minus025", "", AH(-0.25, "home"), (0, 0), (0, 0), "U"),  # half-loss
    ("AH Home (-0.75)", "ah_home_minus075", "", AH(-0.75, "home"), (1, 0), (0, 0), "V"),  # half-win
    # Team totals (the contract types added 2026-10-11)
    ("Home O/U Over 2.5", "team_home_over25", "", None, (3, 0), (0, 0), "W"),
    ("Home O/U Over 2.5", "team_home_over25", "", None, (2, 3), (0, 0), "L"),
    ("Away O/U Over 3.5", "team_away_over35", "", None, (0, 4), (0, 0), "W"),
    ("Away O/U Over 1.5", "team_away_over15", "", None, (3, 1), (0, 0), "L"),
    # Both halves: the line must hold in EACH half on its own
    ("Both Halves Under 1.5 - No", "bh_under15_no", "", None, (2, 1), (1, 1), "W"),   # 1H had 2
    ("Both Halves Under 1.5 - No", "bh_under15_no", "", None, (1, 0), (0, 0), "L"),   # held both
    # Goal bounds: match band open-ended at 5, team band open-ended at 3
    ("Goal Bounds 3-5+", "gb_match_3_5", "", None, (2, 1), (0, 0), "W"),
    ("Goal Bounds 3-5+", "gb_match_3_5", "", None, (1, 1), (0, 0), "L"),
    ("Goal Bounds Away 1-3+", "gb_away_1_3", "", None, (0, 4), (0, 0), "W"),
    ("Goal Bounds Away 1-3+", "gb_away_1_3", "", None, (2, 0), (0, 0), "L"),
    # Whole total pushes; half total cannot
    ("Over 2", "over20", "", None, (1, 1), (0, 0), "P"),
    ("Over 2.5", "over25", "", None, (1, 1), (0, 0), "L"),
    # 1X2 and the side-less contract type
    ("1X2 Home", "match_result", "Home", None, (2, 1), (0, 0), "W"),
    ("1X2 Away", "match_result", "Away", None, (2, 1), (0, 0), "L"),
    ("1X2 Draw", "match_result_draw", "Draw", None, (1, 1), (0, 0), "W"),
    # 2nd-half products grade on the 2H window
    ("2nd Half Draw", "sh_draw", "", None, (2, 2), (1, 1), "W"),
    ("2nd Half Draw", "sh_draw", "", None, (2, 1), (1, 1), "L"),
    ("2nd Half DC Home or Draw", "sh_dc_1x", "", None, (1, 2), (1, 0), "L"),
    # Either half
    # Win Either Half = outscore the opponent in the 1st OR the 2nd half (no push).
    ("Home Win Either Half", "home_either_half", "", None, (1, 3), (1, 0), "W"),  # won 1H
    ("Home Win Either Half", "home_either_half", "", None, (2, 2), (0, 1), "W"),  # won only 2H (2-1)
    ("Home Win Either Half", "home_either_half", "", None, (0, 1), (0, 0), "L"),  # legacy said push
    ("Home Win Either Half", "home_either_half", "", None, (1, 1), (0, 0), "L"),  # level in both... 0-0 / 1-1
    ("Away Win Either Half", "away_either_half", "", None, (1, 2), (0, 1), "W"),
    # Union
    ("Home or Over 2.5", "home_or_over25", "", None, (1, 0), (0, 0), "W"),
    ("Home or Over 2.5", "home_or_over25", "", None, (0, 1), (0, 0), "L"),
    # DNB push
    ("DNB Home", "dnb_home", "", None, (1, 1), (0, 0), "P"),
]


@pytest.mark.parametrize("type_key,contract,side,ah,ft,ht,expected", GRADE_CASES)
def test_market_type_grades_to_the_right_letter(type_key, contract, side, ah, ft, ht, expected):
    m = method([rec(1, cand(type_key, contract, side=side, ah=ah, tier="STRONG"))])
    rep = settle(m, results((1, ft, ht)))
    (row,) = rep["rows"]
    assert row["result"] == expected, row
    assert row["settled"] == (expected in ("W", "L"))
    assert row["unsettleable_reason"] is None


def test_pnl_follows_the_letter():
    m = method([rec(1, cand("AH Home (+0.25)", "ah_home_plus025", odds=2.0, ah=AH(0.25, "home")))])
    (row,) = settle(m, results((1, (0, 0), (0, 0))))["rows"]
    assert row["result"] == "V" and row["pnl"] == pytest.approx(0.5)  # half of (2.0 - 1)


def test_unreadable_match_result_side_is_refused_not_defaulted_to_home():
    m = method([rec(1, cand("1X2 ?", "match_result", side=""))])
    (row,) = settle(m, results((1, (3, 0), (1, 0))))["rows"]
    assert row["result"] is None
    assert "unreadable side" in row["unsettleable_reason"]


def test_ah_sign_mismatch_is_refused():
    # contract says home -0.5, the pick's own ah block says +0.5: never grade it.
    m = method([rec(1, cand("AH Home", "ah_home_minus05", ah=AH(0.5, "home")))])
    (row,) = settle(m, results((1, (1, 0), (0, 0))))["rows"]
    assert row["result"] is None and "mismatch" in row["unsettleable_reason"]


def test_missing_half_time_score_is_unsettleable_with_a_reason():
    m = method([rec(1, cand("BH", "bh_under15_no"))])
    (row,) = settle(m, results((1, (2, 1), None)))["rows"]
    assert row["result"] is None and "half-time" in row["unsettleable_reason"]


def test_corners_without_a_corner_count_are_unsettleable():
    m = method([rec(1, cand("Corners Over 7.5", "corners_over_7_5"))])
    (row,) = settle(m, results((1, (2, 1), (1, 0))))["rows"]
    assert row["result"] is None and "corner" in row["unsettleable_reason"]


def test_no_result_never_fabricates():
    m = method([rec(1, cand("Over 2.5", "over25"))])
    rep = settle(m, {"results": []})
    assert rep["rows"][0]["result"] is None and rep["settled"] == 0
    assert "no result" in rep["rows"][0]["unsettleable_reason"]


def test_eventid_only_result_is_not_flipped_by_a_blank_team_name():
    # The recorded file has no team names; the score is already fixture-oriented.
    m = method([rec(1, cand("1X2 Home", "match_result", side="Home"))])
    (row,) = settle(m, results((1, (2, 0), (1, 0))))["rows"]
    assert row["result"] == "W" and row["score"] == "2-0"


# ── slips ──────────────────────────────────────────────────────────────────────

def three_leg_method(extra_slips=None, booking=None):
    p1 = cand("Over 2.5", "over25", odds=1.5, tier="STRONG")
    p2 = cand("DC 1X", "dc_1x", odds=1.4, tier="STRONG")
    p3 = cand("DNB Home", "dnb_home", odds=1.6, tier="SUPPORTED")
    recs = [rec(1, p1), rec(2, p2), rec(3, p3, booking=booking)]
    ent = lambda n, c: {"eventId": f"sr:match:{n}", "type_key": c["type_key"],  # noqa: E731
                        "tier": c.get("tier", "STRONG"), "odds": c["odds"]}
    slips = {"BANKERS": [ent(2, p2)], "ACCA39": [ent(1, p1), ent(2, p2), ent(3, p3)],
             "FULL": [ent(1, p1), ent(2, p2)]}
    slips.update(extra_slips or {})
    return method(recs, slips)


def slip(rep, kind):
    return next(s for s in rep["slips"] if s["kind"] == kind)


def test_slip_wins_only_if_every_leg_wins():
    rep = settle(three_leg_method(), results((1, (2, 1), (0, 0)), (2, (1, 0), (0, 0)), (3, (1, 0), (0, 0))))
    acca = slip(rep, "ACCA39")
    assert acca["verdict"] == "won" and acca["result"] == "W" and acca["n_won"] == 3
    assert acca["pnl"] == pytest.approx(1.5 * 1.4 * 1.6 - 1, abs=1e-5)
    assert slip(rep, "BANKERS")["verdict"] == "won"


def test_one_lost_leg_loses_the_slip_and_is_counted():
    rep = settle(three_leg_method(), results((1, (0, 0), (0, 0)), (2, (1, 0), (0, 0)), (3, (1, 0), (0, 0))))
    acca, full, bank = slip(rep, "ACCA39"), slip(rep, "FULL"), slip(rep, "BANKERS")
    assert acca["verdict"] == "lost" and acca["n_lost"] == 1 and acca["pnl"] == -1.0
    assert full["verdict"] == "lost" and bank["verdict"] == "won"       # slips are independent
    assert "39-acca lost (1 leg)" in rep["caption"] and "Bankers won" in rep["caption"]


def test_void_leg_drops_out_of_the_product():
    # DNB Home draws -> push (void); the other two legs win.
    rep = settle(three_leg_method(), results((1, (2, 1), (0, 0)), (2, (1, 0), (0, 0)), (3, (1, 1), (0, 0))))
    acca = slip(rep, "ACCA39")
    assert acca["verdict"] == "won" and acca["n_void"] == 1
    assert acca["pnl"] == pytest.approx(1.5 * 1.4 - 1, abs=1e-5)


def test_unsettled_leg_makes_the_slip_unsettled_but_a_lost_leg_still_loses_it():
    only_two = results((1, (2, 1), (0, 0)), (2, (1, 0), (0, 0)))           # leg 3 has no result
    rep = settle(three_leg_method(), only_two)
    assert slip(rep, "ACCA39")["verdict"] == "unsettled" and slip(rep, "ACCA39")["result"] is None
    assert slip(rep, "FULL")["verdict"] == "won"                            # FULL has legs 1,2 only
    lost = settle(three_leg_method(), results((1, (0, 0), (0, 0)), (2, (1, 0), (0, 0))))
    assert slip(lost, "ACCA39")["verdict"] == "lost"                        # L beats an open leg


def test_goals_slip_leg_that_is_not_the_board_pick_is_settled_on_its_own_market():
    pick = cand("1X2 Home", "match_result", side="Home", tier="STRONG")
    alt = cand("Over 1.5", "over15", odds=1.3, tier=None)
    r = rec(1, pick, candidates=[pick, alt])
    m = method([r], {"GOALS": [{"eventId": "sr:match:1", "type_key": "Over 1.5", "tier": "STRONG", "odds": 1.3}],
                     "ACCA39": [{"eventId": "sr:match:1", "type_key": "1X2 Home", "tier": "STRONG", "odds": 2.0}]})
    # Home wins 1-0: the pick wins but Over 1.5 loses -> GOALS lost, board single won.
    rep = settle(m, results((1, (1, 0), (0, 0))))
    assert slip(rep, "GOALS")["verdict"] == "lost"
    assert slip(rep, "ACCA39")["verdict"] == "won"
    alt_row = next(x for x in rep["rows"] if x["contract_market_type"] == "over15")
    assert alt_row["on_board"] is False and alt_row["slips"] == ["GOALS"] and alt_row["result"] == "L"
    assert next(x for x in rep["rows"] if x["on_board"])["slips"] == ["ACCA39"]


def test_slip_leg_missing_from_the_records_is_unsettleable_not_dropped():
    m = three_leg_method({"GOALS": [{"eventId": "sr:match:99", "type_key": "Over 2.5", "tier": "STRONG", "odds": 1.5}]})
    rep = settle(m, results((1, (2, 1), (0, 0)), (2, (1, 0), (0, 0)), (3, (1, 0), (0, 0))))
    g = slip(rep, "GOALS")
    assert g["verdict"] == "unsettled" and g["legs"] == 1
    assert any("neither the record" in x for x in rep["unsettleable_reasons"])


def test_leg_dropped_at_booking_is_dropped_from_that_slip_only():
    booking = {"dropped_from": [{"slip": "ACCA39", "reason": "reprice"}]}
    rep = settle(three_leg_method(booking=booking),
                 results((1, (2, 1), (0, 0)), (2, (1, 0), (0, 0)), (3, (0, 2), (0, 0))))
    acca = slip(rep, "ACCA39")
    assert acca["legs"] == 2 and acca["dropped_legs"] == 1 and acca["verdict"] == "won"
    # the dropped pick is still on the board and still settled (and lost)
    row3 = next(r for r in rep["rows"] if r["eventId"] == "sr:match:3")
    assert row3["result"] == "L" and "ACCA39" not in row3["slips"]


def test_board_is_the_acca39_membership():
    rep = settle(three_leg_method(), results((1, (2, 1), (0, 0)), (2, (1, 0), (0, 0)), (3, (1, 0), (0, 0))))
    assert rep["board_rows"] == 3
    m = three_leg_method()
    m["slips"]["ACCA39"] = m["slips"]["ACCA39"][:2]
    assert settle(m, results((1, (2, 1), (0, 0))))["board_rows"] == 2


# ── ledger rows ────────────────────────────────────────────────────────────────

NEW_FIELDS = (
    "method_version", "tier", "slips", "green", "opposing", "applicable", "per_family",
    "fair", "p", "edge", "push", "offset", "calibration", "pivot", "contract_market_type",
    "type_key",
)


def test_ledger_row_carries_every_new_field_and_every_legacy_one():
    pv = {"from_type_key": "Under 3.5", "step": "a"}
    m = method([rec(1, cand("AH Away (-0.5)", "ah_away_minus05", ah=AH(-0.5, "away"), tier="STRONG",
                            pivot=pv, green=["Season", "Recent5"], opposing=["Table"]))],
               {"FULL": [{"eventId": "sr:match:1", "type_key": "AH Away (-0.5)", "tier": "STRONG", "odds": 2.0}]})
    (row,) = settle(m, results((1, (0, 1), (0, 0))))["rows"]
    for k in NEW_FIELDS:
        assert k in row, k
    assert row["method_version"] == "T.1" and row["tier"] == "STRONG"
    assert row["slips"] == ["FULL"] and row["slipKinds"] == ["FULL"]
    assert row["green"] == ["Season", "Recent5"] and row["opposing"] == ["Table"]
    assert row["calibration"] == {"H": 1.04, "rho": -0.1, "S": 1.05}
    assert row["offset"] == pytest.approx(0.01) and row["pivot"] == pv
    assert row["pivotedFrom"] == "Under 3.5" and row["line"] == -0.5
    assert row["per_family"]["Season"]["vote"] == "green"
    assert row["p"] == row["p_ship"] == row["model_prob"] == 0.6
    assert row["fair"] == row["q"] == row["devig_prob"] == 0.5
    # legacy C1 contract keys are untouched
    for k in ("date", "fixture", "market", "track", "p_ship", "q", "odds", "closing_odds",
              "result", "pnl", "pivotedFrom", "shadowUnder", "family", "marketType", "eventId",
              "profit", "susp_key", "on_board", "slipKinds"):
        assert k in row, k
    assert row["family"] == "ah"


def test_method_supported_tier_is_not_the_legacy_supported_bucket():
    m = method([rec(1, cand("DNB Home", "dnb_home", tier="SUPPORTED"))])
    rep = settle(m, results((1, (1, 0), (0, 0))))
    assert rep["legs_total"] == 1 and rep["supported"]["rows_total"] == 0
    assert rep["by_tier"]["SUPPORTED"]["W"] == 1 and rep["by_tier"]["STRONG"]["W"] == 0


def test_every_contract_type_the_engine_can_ship_lands_in_a_real_family():
    types = ["ah_home_minus05", "ah_away_plus250", "away_either_half", "home_either_half",
             "away_or_over25", "home_or_over25", "bh_under15_no", "corners_over_7_5", "dc_12",
             "dnb_home", "gb_away_1_3", "gb_match_3_5", "home", "away", "draw", "over20",
             "weh_home", "weh_away", "over35", "sh_dc_12", "sh_draw", "team_away_over25", "team_home_over35"]
    assert [t for t in types if fam.family_of(t) == "other"] == []
    assert fam.family_of("home_either_half") == "half"


def test_rows_are_json_serialisable():
    m = three_leg_method()
    rep = settle(m, results((1, (2, 1), (0, 0)), (2, (1, 0), (0, 0)), (3, (1, 0), (0, 0))))
    json.dumps(rep)


# ── legacy compatibility ───────────────────────────────────────────────────────

LEGACY_ROW = {"date": "2026-10-02", "fixture": "A v B", "market": "Over 2.5", "track": "value",
              "p_ship": 0.6, "q": 0.5, "odds": 1.9, "closing_odds": None, "result": "W",
              "pnl": 0.9, "marketType": "over25", "family": "totals", "on_board": True}


def test_legacy_rows_load_and_normalise(tmp_path):
    f = tmp_path / "legacy.json"
    f.write_text(json.dumps([LEGACY_ROW]), encoding="utf-8")
    (row,) = ledger.load_ledger(f)
    n = ledger.normalise_row(row)
    assert n["model_prob"] == 0.6 and n["profit"] == 0.9
    assert ledger.method_view(row)["method_version"] is None
    assert ledger.method_view(row)["slips"] == [] and ledger.method_view(row)["green"] == []


def test_legacy_board_settlement_still_works_and_adds_no_method_fields():
    payload = {"top39": [{"home": "A", "away": "B", "marketType": "over25", "market": "Over 2.5",
                          "bookOdds": 1.9, "modelProb": 0.6, "marketFair": 0.5,
                          "kickoffUtc": "2026-10-02T18:00:00Z", "eventId": "sr:match:5"}]}
    rep = sd.settle_payload(payload, "2026-10-02", recorded=results((5, (3, 0), (1, 0))))
    (row,) = rep["rows"]
    assert row["result"] == "W" and "method_version" not in row and "panel" not in rep


# ── ledger writing + CLI ───────────────────────────────────────────────────────

def _write_files(tmp_path):
    m = three_leg_method()
    mp = tmp_path / "method_2026-10-09.json"
    mp.write_text(json.dumps(m), encoding="utf-8")
    rp = tmp_path / "results.json"
    rp.write_text(json.dumps(results((1, (2, 1), (0, 0)), (2, (1, 0), (0, 0)), (3, (0, 2), (0, 0)))),
                  encoding="utf-8")
    return mp, rp


def test_cli_dry_run_writes_nothing(tmp_path, capsys):
    mp, rp = _write_files(tmp_path)
    out, led = tmp_path / "report.json", tmp_path / "ledger.json"
    rc = sd.main(["--method", str(mp), "--recorded-results", str(rp), "--out", str(out),
                  "--ledger-out", str(led), "--dry-run"])
    text = capsys.readouterr().out
    assert rc == 0 and not out.exists() and not led.exists()
    assert "dry-run" in text and "Yesterday:" in text and "2W-1L-0V on singles" in text


def test_cli_derives_the_date_from_the_method_file_and_writes_when_asked(tmp_path):
    mp, rp = _write_files(tmp_path)
    out, led = tmp_path / "report.json", tmp_path / "ledger.json"
    assert sd.main(["--method", str(mp), "--recorded-results", str(rp), "--out", str(out),
                    "--ledger-out", str(led), "--quiet"]) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    rows = json.loads(led.read_text(encoding="utf-8"))
    assert rep["date"] == "2026-10-09" and len(rows) == 3 and all(r["date"] == "2026-10-09" for r in rows)
    assert rep["caption"].startswith("Yesterday: 2W-1L-0V on singles")


def test_rerunning_a_method_settlement_replaces_rows_instead_of_duplicating(tmp_path):
    mp, rp = _write_files(tmp_path)
    led = tmp_path / "ledger.json"
    led.write_text(json.dumps([LEGACY_ROW]), encoding="utf-8")
    args = ["--method", str(mp), "--recorded-results", str(rp), "--ledger-out", str(led), "--quiet"]
    assert sd.main(args) == 0 and sd.main(args) == 0
    rows = json.loads(led.read_text(encoding="utf-8"))
    assert len(rows) == 4                           # 1 legacy + 3 method, not 7
    assert rows[0] == LEGACY_ROW                    # legacy row untouched


def test_cli_needs_exactly_one_source(tmp_path, capsys):
    assert sd.main(["--date", "2026-10-09"]) == 1
    mp, _ = _write_files(tmp_path)
    assert sd.main(["--method", str(mp), "--board", str(mp)]) == 1


def test_cumulative_panel_reads_history_without_double_counting():
    m = three_leg_method()
    res = results((1, (2, 1), (0, 0)), (2, (1, 0), (0, 0)), (3, (0, 2), (0, 0)))
    first = settle(m, res)
    again = settle(m, res, history_rows=first["rows"] + [LEGACY_ROW])
    assert again["panel_cumulative"]["all"]["n"] == first["panel"]["all"]["n"]   # same keys replace
