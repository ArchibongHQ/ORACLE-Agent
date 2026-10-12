"""[PR #184 F2/F12] CORNERS legs resolve and settle; booking `typeKey` is read.

The engine writes CORNERS candidates ONLY under `rec["corners"]["candidates"]` and they carry no
`contract_market_type`. These tests lock: (a) the settlement reader and the report renderer find them;
(b) the leg is graded on the recorded corner counts (`corners_over_8_5` etc.); (c) a missing corner
count is a clear `unsettled` (never an error, never a loss); (d) the producer's `typeKey` spelling.

Shapes are copied from a real engine day (`.tmp/e20_1009/method_2026-10-09.json`); one extra test slices
the real file when it exists on this machine and is skipped otherwise.

Run: python -m pytest tools/settlement/test_corners_settlement.py -q --basetemp=.tmp/pytest_tmp -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "packages" / "runtime" / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import json  # noqa: E402

import pytest  # noqa: E402

import render_directive as rd  # noqa: E402
from tools import settle_daily as sd  # noqa: E402
from tools.settlement import directive  # noqa: E402

REAL = ROOT / ".tmp" / "e20_1009" / "method_2026-10-09.json"
NAMES = {"T": "Corners - Over/Under", "H": "Home Team Total Corners", "A": "Away Team Total Corners"}
PRE = {"T": "cor_t_o", "H": "cor_h_o", "A": "cor_a_o"}


def corner_cand(subj, line, odds=1.4):
    """A corners candidate in the exact shape of corners_slip.score_corners (minus per_group)."""
    name, ls = NAMES[subj], f"{line:g}"
    return {
        "market_id": f"{PRE[subj]}{ls.replace('.', '')}", "cat": name, "side": f"Over {ls}", "subject": subj,
        "line": float(line), "type_key": f"{name} Over {ls}", "cap_type": f"{name}|total={ls}",
        "market_name": name, "specifier": f"total={ls}", "selection_desc": f"Over {ls}",
        "book_as": {"market_name": name, "specifier": f"total={ls}", "selection_desc": f"Over {ls}", "odds": odds},
        "odds": odds, "fair": 0.70, "p_raw": 0.8, "p_vote": 0.8, "p": 0.75, "g": 0.06, "ev": 0.05,
        "groups": {"Recent5": "green", "SeasonTable": "green"}, "green_groups": ["Recent5", "SeasonTable"],
        "opposing_groups": [], "group_share": 1.0, "why_not": None, "qualifies": True,
    }


def slip_entry(rec, c):
    return {"eventId": rec["eventId"], "type_key": c["type_key"], "market_id": c["market_id"],
            "cap_type": c["cap_type"], "tier": "STRONG", "odds": c["odds"], "fair": c["fair"], "p": c["p"],
            "p_vote": c["p_vote"], "g": c["g"], "kickoff_utc": rec["kickoff_utc"], "book_as": c["book_as"],
            "green_groups": c["green_groups"]}


def corners_method(specs):
    """specs: [(n, subj, line)] -> a CORNERS-only method file whose records hold NO pick/candidates."""
    recs, entries = [], []
    for n, subj, line in specs:
        c = corner_cand(subj, line)
        r = {"method_version": "T.1", "eventId": f"sr:match:{n}", "home": f"H{n}", "away": f"A{n}",
             "league": "L", "kickoff_utc": "2026-10-09T17:00:00Z", "labels": {}, "status": "NO_BET",
             "calibration": {"H": 1.04, "rho": -0.1, "S": 1.05}, "dq": {"score": 0.8}, "pick": None,
             "candidates": [], "corners": {"eligible": True, "reason": None, "expected_total": 11.5,
                                           "groups": {}, "candidates": [c]}}
        recs.append(r)
        entries.append(slip_entry(r, c))
    return {"METHOD_VERSION": "T.1", "NOW": "2026-10-09T14:25:00Z", "records": recs,
            "calibration": {"H": 1.04, "rho": -0.1, "S": 1.05},
            "slips": {"CORNERS": entries}, "slips_meta": {"CORNERS": {"n_legs": len(entries)}}}


def results(*rows):
    """rows: (n, (home_corners, away_corners) | None) -> recorded results (SYNTHETIC)."""
    out = []
    for n, cor in rows:
        r = {"event_id": f"sr:match:{n}", "home_goals": 1, "away_goals": 0, "home_goals_ht": 0,
             "away_goals_ht": 0, "source": "synthetic"}
        if cor is not None:
            r["corners"] = {"home": cor[0], "away": cor[1]}
        out.append(r)
    return {"_note": "SYNTHETIC", "results": out}


def settle(m, res, **kw):
    return sd.settle_method(m, "2026-10-09", recorded=res, **kw)


def slip(rep, kind):
    return next(s for s in rep["slips"] if s["kind"] == kind)


# ── market type derivation ───────────────────────────────────────────────────────


@pytest.mark.parametrize("subj,line,want", [
    ("T", 8.5, "corners_over_8_5"), ("H", 3.5, "corners_home_over_3_5"),
    ("A", 4.5, "corners_away_over_4_5"), ("T", 8, "corners_over_8_0"),
])
def test_corner_market_type(subj, line, want):
    assert directive.corner_market_type(corner_cand(subj, line)) == want


def test_non_corner_candidate_has_no_corner_type():
    assert directive.corner_market_type({"market_id": "ou_o25", "line": 2.5}) is None


# ── settlement ──────────────────────────────────────────────────────────────────


def test_corners_slip_legs_resolve_and_settle_on_the_recorded_counts():
    m = corners_method([(1, "T", 8.5), (2, "H", 3.5), (3, "A", 4.5)])
    rep = settle(m, results((1, (6, 4)), (2, (4, 2)), (3, (5, 1))))     # 10 > 8.5, 4 > 3.5, 1 < 4.5 (loss)
    s = slip(rep, "CORNERS")
    assert s["n_won"] == 2 and s["n_lost"] == 1 and s["verdict"] == "lost" and s["n_unsettled"] == 0
    assert "neither the record" not in json.dumps(rep)


def test_all_corner_overs_win():
    m = corners_method([(1, "T", 8.5), (2, "H", 3.5), (3, "A", 4.5)])
    rep = settle(m, results((1, (6, 4)), (2, (4, 2)), (3, (1, 5))))
    s = slip(rep, "CORNERS")
    assert s["verdict"] == "won" and s["n_won"] == 3 and s["n_unsettled"] == 0


def test_whole_corner_line_pushes_when_the_count_equals_it():
    m = corners_method([(1, "T", 8)])
    rep = settle(m, results((1, (5, 3))))
    assert slip(rep, "CORNERS")["verdict"] == "void" and slip(rep, "CORNERS")["n_void"] == 1


def test_missing_corner_counts_is_unsettled_not_an_error_not_a_loss():
    m = corners_method([(1, "T", 8.5), (2, "T", 9.5)])
    rep = settle(m, results((1, None), (2, (7, 6))))
    s = slip(rep, "CORNERS")
    assert s["verdict"] == "unsettled" and s["n_unsettled"] == 1 and s["n_lost"] == 0 and s["n_won"] == 1
    assert "corner count absent" in s["reason"]
    assert "no contract_market_type" not in s["reason"]


# ── F12: booking `typeKey` ───────────────────────────────────────────────────────


def booking_for(m, leg_extra):
    legs = []
    for e in m["slips"]["CORNERS"]:
        legs.append({"slip": "CORNERS", "eventId": e["eventId"], "bookAs": e["book_as"], "odds": e["odds"],
                     **leg_extra(e)})
    return {"tickets": [{"kind": "CORNERS", "code": "CORN1", "totalOdds": 3.0, "legs": legs}],
            "codes": {"CORNERS": {"code": "CORN1"}}}


@pytest.mark.parametrize("extra", [
    lambda e: {"typeKey": e["type_key"]},         # the producer's spelling
    lambda e: {"typeKey": None},                  # producer could not resolve it -> bookAs fallback
    lambda e: {},                                 # no key at all -> bookAs fallback
])
def test_booked_corners_slip_resolves_for_every_leg_spelling(extra):
    m = corners_method([(1, "T", 8.5), (2, "H", 3.5)])
    rep = settle(m, results((1, (6, 4)), (2, (4, 2))), booking=booking_for(m, extra))
    s = slip(rep, "CORNERS")
    assert s["booked"] is True and s["verdict"] == "won" and s["n_won"] == 2 and s["n_unsettled"] == 0


def test_type_key_camel_case_wins_and_book_as_prefers_the_methods_own_entry():
    same = {"market_name": "M", "specifier": "", "selection_desc": "S"}
    rec = {"eventId": "e", "pick": {"type_key": "P", "book_as": dict(same)},
           "candidates": [{"type_key": "C", "book_as": dict(same)}],
           "corners": {"candidates": [{"type_key": "K", "book_as": dict(same)}]}}
    ba = {"market_name": "M", "specifier": None, "selection_desc": "S"}
    assert directive._booked_type_key({"typeKey": "X", "type_key": "Y"}, rec) == "X"
    assert directive._booked_type_key({"type_key": "Y"}, rec) == "Y"
    assert directive._booked_type_key({"bookAs": ba}, rec) == "P"                    # pick before first-match
    assert directive._booked_type_key({"bookAs": ba}, rec, {"K"}) == "K"             # the slip's own entry wins
    assert directive._booked_type_key({"bookAs": ba}, rec, {"C", "K"}) == "C"
    assert directive._booked_type_key({"bookAs": {"market_name": "Z"}}, rec) is None


# ── the report renderer ──────────────────────────────────────────────────────────


def test_renderer_leg_candidate_finds_corner_candidates():
    m = corners_method([(1, "T", 8.5)])
    model = rd.build_model({"picks": []}, m, None, None, rd.load_params(), "2026-10-09")
    c = model["leg_candidate"](m["slips"]["CORNERS"][0])
    assert c.get("market_id") == "cor_t_o85" and c["p"] == pytest.approx(0.75)


# ── real engine shapes (skipped where the day's file is absent) ──────────────────


@pytest.mark.skipif(not REAL.exists(), reason="real engine output .tmp/e20_1009 not on this machine")
def test_real_corners_slice_settles():
    full = json.loads(REAL.read_text(encoding="utf-8"))
    ents = full["slips"]["CORNERS"][:3]
    by = {r["eventId"]: r for r in full["records"]}
    m = {"METHOD_VERSION": full["METHOD_VERSION"], "NOW": full["NOW"], "calibration": full["calibration"],
         "records": [by[e["eventId"]] for e in ents], "slips": {"CORNERS": ents}}
    rep = settle(m, {"results": [{"event_id": e["eventId"], "home_goals": 1, "away_goals": 0,
                                  "corners": {"home": 20, "away": 20}, "source": "synthetic"} for e in ents]})
    s = slip(rep, "CORNERS")
    assert s["legs"] == 3 and s["n_won"] == 3 and s["n_unsettled"] == 0 and s["verdict"] == "won"
