"""[§18.4] Settling the daily slips (the ELEVEN plus CORNERS plus BHU15_NO) of METHOD_VERSION 2026-10-13.1 - offline, synthetic.

A slip wins when all its legs win; a void / push leg drops out of the product (the existing
rule); one lost leg loses the slip. Ledger rows carry the list of slips a row was a leg of, and
the results panel gains the table `slip -> n days, hit rate, average legs, market-fair joint
chance` (a hit rate is "too few" below 20 days).

Run: `python -m pytest tools/settlement/test_eleven_slips.py -q`
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tools import settle_daily as sd  # noqa: E402
from tools.settlement import directive, panel  # noqa: E402
from tools.settlement.test_directive_settlement import cand, method, rec, results  # noqa: E402

ELEVEN = directive.ELEVEN_SLIP_KINDS


def ent(n, c):
    return {"eventId": f"sr:match:{n}", "type_key": c["type_key"], "tier": c.get("tier") or "STRONG",
            "odds": c["odds"]}


def eleven_method():
    """Four fixtures. Over 1.5 wins (1), 1X2 Home wins (2), DNB Home pushes (3), Over 2.5 loses (4)."""
    c1 = cand("Over 1.5", "over15", odds=1.2, fair=0.8, p=0.85, tier="STRONG")
    c2 = cand("1X2 Home", "match_result", side="Home", odds=1.5, fair=0.62, p=0.7, tier="STRONG")
    c3 = cand("DNB Home", "dnb_home", odds=1.6, fair=0.6, p=0.7, tier="STRONG")
    c4 = cand("Over 2.5", "over25", odds=1.9, fair=0.5, p=0.58, tier="STRONG")
    recs = [rec(1, c1), rec(2, c2), rec(3, c3), rec(4, c4)]
    slips = {k: [] for k in ELEVEN}
    slips["ELITE"] = [ent(2, c2)]
    slips["OVER15"] = [ent(1, c1)]
    slips["INSURANCE"] = [ent(2, c2), ent(3, c3)]
    slips["EVENING"] = [ent(1, c1), ent(2, c2), ent(3, c3), ent(4, c4)]
    slips["RANDOM"] = [ent(1, c1), ent(4, c4)]
    slips["LONGSHOTS"] = [ent(3, c3), ent(4, c4)]
    m = method(recs, slips)
    m["METHOD_VERSION"] = "2026-10-12.2"
    m["slips_meta"] = {k: {"max_legs": 39, "legs": len(v), "book_by_default": True} for k, v in slips.items()}
    m["board"] = [ent(1, c1), ent(2, c2), ent(3, c3)]
    return m


RES = results((1, (2, 1), (0, 0)), (2, (2, 0), (1, 0)), (3, (1, 1), (0, 0)), (4, (1, 0), (0, 0)))


def settle(m, res=RES, **kw):
    return sd.settle_method(m, "2026-10-09", recorded=res, **kw)


def slip(rep, kind):
    return next(s for s in rep["slips"] if s["kind"] == kind)


def test_all_eleven_slips_are_reported_in_order_and_are_known_kinds():
    rep = settle(eleven_method())
    assert [s["kind"] for s in rep["slips"]] == list(ELEVEN)
    assert all(s["known_kind"] for s in rep["slips"])
    assert len(ELEVEN) == 13 and ELEVEN[-2:] == ("CORNERS", "BHU15_NO")
    assert directive.METHOD_SLIP_KINDS[: len(ELEVEN)] == ELEVEN
    # the older five are still known to the reference profile
    assert set(directive.LEGACY_SLIP_KINDS) <= set(directive.METHOD_SLIP_KINDS)


def test_an_old_slate_without_the_corners_key_reports_no_corners_slip():
    m = eleven_method()
    del m["slips"]["CORNERS"]
    rep = settle(m)
    assert "CORNERS" not in [s["kind"] for s in rep["slips"]]
    assert [s["kind"] for s in rep["slips"]] == [k for k in ELEVEN if k != "CORNERS"]


def test_a_corners_slip_is_a_known_kind_and_a_corner_leg_without_a_count_stays_open():
    c = cand("Corners Over 7.5", "corners_over_7_5", odds=1.5, fair=0.6, p=0.7, tier="STRONG")
    m = eleven_method()
    m["records"].append(rec(5, c))
    m["slips"]["CORNERS"] = [ent(5, c)]
    rep = settle(m, results((1, (2, 1), (0, 0)), (2, (2, 0), (1, 0)), (3, (1, 1), (0, 0)),
                            (4, (1, 0), (0, 0)), (5, (1, 1), (0, 0))))
    cs = slip(rep, "CORNERS")
    assert cs["known_kind"] is True and cs["label"] == "Corners Only" and cs["legs"] == 1
    assert cs["verdict"] == "unsettled"          # the score carries no corner count
    assert directive.SLIP_LABELS["CORNERS"] == "Corners Only"


def test_a_slip_wins_when_all_its_legs_win():
    rep = settle(eleven_method())
    assert slip(rep, "ELITE")["verdict"] == "won" and slip(rep, "ELITE")["pnl"] == pytest.approx(0.5)
    assert slip(rep, "OVER15")["verdict"] == "won"
    over = slip(rep, "OVER15")
    assert over["n_won"] == 1 and over["legs"] == 1 and over["result"] == "W"


def test_a_void_leg_drops_out_and_the_rest_decide():
    rep = settle(eleven_method())
    ins = slip(rep, "INSURANCE")           # 1X2 Home wins (1.5), DNB Home pushes
    assert ins["verdict"] == "won" and ins["n_void"] == 1 and ins["n_won"] == 1
    assert ins["pnl"] == pytest.approx(0.5)


def test_one_lost_leg_loses_the_slip_and_slips_are_independent():
    rep = settle(eleven_method())
    ev = slip(rep, "EVENING")              # Over 2.5 lost
    assert ev["verdict"] == "lost" and ev["n_lost"] == 1 and ev["pnl"] == -1.0
    assert slip(rep, "RANDOM")["verdict"] == "lost"
    assert slip(rep, "LONGSHOTS")["verdict"] == "lost"
    assert slip(rep, "ELITE")["verdict"] == "won"


def test_a_slip_with_no_legs_has_no_verdict_to_report():
    rep = settle(eleven_method())
    empty = slip(rep, "DC12")
    assert empty["legs"] == 0 and empty["pnl"] is None
    assert "DC12" not in " ".join(s["kind"] for s in rep["slips"] if s["legs"])


def test_an_open_leg_leaves_the_slip_unsettled_but_a_lost_leg_still_loses_it():
    open_res = results((1, (2, 1), (0, 0)), (2, (2, 0), (1, 0)), (3, (1, 1), (0, 0)))   # fixture 4 open
    rep = settle(eleven_method(), open_res)
    assert slip(rep, "RANDOM")["verdict"] == "unsettled"
    lost_res = results((1, (0, 0), (0, 0)), (2, (2, 0), (1, 0)), (3, (1, 1), (0, 0)))   # fixture 1 loses
    rep = settle(eleven_method(), lost_res)
    assert slip(rep, "RANDOM")["verdict"] == "lost"          # a lost leg beats an open one


def test_ledger_rows_carry_the_list_of_slips_each_leg_belongs_to():
    rep = settle(eleven_method())
    by_event = {r["eventId"]: r for r in rep["rows"]}
    # `slips` follows the report order of the eleven; `slipKinds` is the sorted set (ledger contract)
    assert by_event["sr:match:2"]["slips"] == ["ELITE", "INSURANCE", "EVENING"]
    assert by_event["sr:match:2"]["slipKinds"] == sorted(["ELITE", "INSURANCE", "EVENING"])
    assert by_event["sr:match:1"]["slips"] == ["OVER15", "EVENING", "RANDOM"]
    assert by_event["sr:match:4"]["slips"] == ["EVENING", "LONGSHOTS", "RANDOM"]
    assert by_event["sr:match:4"]["slipKinds"] == ["EVENING", "LONGSHOTS", "RANDOM"]


def test_the_board_of_an_eleven_slip_file_is_the_methods_board_list():
    rep = settle(eleven_method())
    on_board = {r["eventId"] for r in rep["rows"] if r["on_board"]}
    assert on_board == {"sr:match:1", "sr:match:2", "sr:match:3"}      # fixture 4 is not on the board
    assert rep["board_singles"]["W"] == 2 and rep["board_singles"]["P"] == 1


def test_booked_tickets_replace_the_method_membership_for_the_eleven():
    m = eleven_method()
    # EVENING booked without the losing leg (4): the slip that was bet wins
    booking = {"tickets": [{"kind": "EVENING", "code": "EV123", "totalOdds": 2.5, "legCount": 3, "legs": [
        {"slip": "EVENING", "eventId": f"sr:match:{n}", "type_key": t, "odds": o}
        for n, t, o in ((1, "Over 1.5", 1.2), (2, "1X2 Home", 1.5), (3, "DNB Home", 1.6))]}]}
    rep = settle(m, booking=booking)
    ev = slip(rep, "EVENING")
    assert ev["booked"] is True and ev["booking_code"] == "EV123"
    assert ev["legs"] == 3 and ev["dropped_legs"] == 1 and ev["verdict"] == "won"
    assert ev["pnl"] == pytest.approx(1.2 * 1.5 - 1, abs=1e-5)        # the push drops out
    assert slip(rep, "RANDOM")["booked"] is False                      # no ticket: not booked
    assert rep["slip_money"]["booked_slips"] == 1
    assert "Evening won" in rep["caption"] and "Random draw not booked" in rep["caption"]


def test_the_panel_of_a_day_has_the_slip_table():
    rep = settle(eleven_method())
    table = {t["kind"]: t for t in rep["panel"]["by_slip"]}
    assert list(table) == [k for k in ELEVEN if k != "DC12" and k != "GOALS_RICH" and k != "AH"
                           and k != "MORNING" and k != "GOALS_FAV" and k != "CORNERS"
                           and k != "BHU15_NO"]
    assert table["EVENING"]["days"] == 1 and table["EVENING"]["avg_legs"] == 4
    assert table["EVENING"]["hit_rate"] is None and table["EVENING"]["hit_label"] == "too few (n=1)"
    assert table["EVENING"]["fair_joint"] == pytest.approx(0.8 * 0.62 * 0.6 * 0.5, abs=1e-8)


# ── the table over many days (pure panel function) ────────────────────────────

def day_rows(date, kind, results_, fairs):
    """One slip on one day: the rows that name it in `slipKinds`."""
    return [{"date": date, "result": r, "fair": f, "q": f, "pnl": {"W": 0.5, "L": -1.0, "P": 0.0}[r],
             "slipKinds": [kind]} for r, f in zip(results_, fairs)]


def test_hit_rate_is_too_few_under_20_days_and_a_rate_from_20():
    rows = []
    for d in range(19):
        rows += day_rows(f"2026-09-{d + 1:02d}", "ELITE", ["W", "W"], [0.8, 0.75])
    (t,) = panel.slip_table(rows)
    assert t["days"] == 19 and t["decided_days"] == 19 and t["wins"] == 19
    assert t["hit_rate"] is None and t["hit_label"] == "too few (n=19)"
    rows += day_rows("2026-09-20", "ELITE", ["W", "L"], [0.8, 0.75])
    (t,) = panel.slip_table(rows)
    assert t["decided_days"] == 20 and t["wins"] == 19
    assert t["hit_rate"] == pytest.approx(0.95) and t["hit_label"] == "95% (n=20)"
    assert t["avg_legs"] == 2.0
    assert t["fair_joint"] == pytest.approx(0.6)             # 0.8 * 0.75 on every day


def test_days_with_open_or_void_only_legs_are_not_decided():
    rows = (
        day_rows("2026-10-01", "AH", ["W", "W"], [0.7, 0.7])          # won
        + day_rows("2026-10-02", "AH", ["P", "P"], [0.7, 0.7])        # void
        + day_rows("2026-10-03", "AH", ["W", "L"], [0.7, 0.7])        # lost
        + [{"date": "2026-10-04", "result": None, "fair": 0.7, "slipKinds": ["AH"]}]   # open
        + day_rows("2026-10-05", "AH", ["W", "P"], [0.7, 0.7])        # void leg drops out -> won
    )
    (t,) = panel.slip_table(rows)
    assert t["days"] == 5 and t["decided_days"] == 3 and t["wins"] == 2


def test_a_row_in_several_slips_counts_once_in_each_and_kinds_keep_the_report_order():
    rows = day_rows("2026-10-01", "DC12", ["W"], [0.74])
    rows[0]["slipKinds"] = ["DC12", "ELITE"]
    rows += day_rows("2026-10-01", "OVER15", ["L"], [0.8])
    out = panel.slip_table(rows)
    assert [t["kind"] for t in out] == ["ELITE", "OVER15", "DC12"]       # METHOD_SLIP_KINDS order
    assert out[0]["days"] == 1 and out[2]["days"] == 1


def test_the_green_group_table_is_untouched():
    # the existing table is still built, next to the new one
    p = panel.build_panel([{"result": "W", "fair": 0.5, "p": 0.6, "n_green_groups": 2, "date": "2026-10-01",
                            "slipKinds": ["ELITE"]}])
    assert [g["label"] for g in p["by_green_groups"]] == ["0", "1", "2", "3", "4+"]
    assert p["by_slip"][0]["kind"] == "ELITE"
