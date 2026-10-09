"""P4 tests: Under -> AH pivot over the full ladder (owner rule 2, R4 amended)."""
from __future__ import annotations

import math

import pytest

from . import pivot as P
from .core import devig_power
from .oracle_indep_model import dc_home_lambda


@pytest.fixture(autouse=True)
def _legacy_mode(monkeypatch):
    """[2026-10-08 WS5 §7 item 5] This file encodes RETIRED legacy policy — run
    under ORACLE_SELECTION_MODE=legacy so every assertion stays byte-for-byte
    valid. `candidates._MODE` is resolved once at import (the env is a service
    setting changed by restart), so patch BOTH the env (per-call readers:
    claims.claim_for, pivot, oracle_indep_run, run) and that import-time cache.
    Directive-mode counterparts live in test_directive_select.py."""
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    from . import candidates as _cand
    monkeypatch.setattr(_cand, "_MODE", ("legacy",))


def _rows(venue, pairs):
    return [{"venue": venue, "gf": g, "ga": c} for g, c in pairs]


def la_roche() -> dict:
    """La Roche (1st, 5W3D0L) v Aubagne (16th) — 2026-10-03."""
    return {
        "home": "La Roche", "away": "Aubagne",
        "stats": {
            "standings": {"home": {"played": 8, "points": 18, "gf": 12, "ga": 7, "diff": 5},
                          "away": {"played": 8, "points": 7, "gf": 5, "ga": 9, "diff": -4}},
            "form": {"home": {"last5": "WWDWW"}, "away": {"last5": "LDLLD"}},
            "recentMatchDetails": {
                "home": _rows("home", [(2, 0), (1, 0), (2, 1), (1, 1)]),
                "away": _rows("away", [(0, 2), (0, 1), (1, 1), (0, 2)]),
            },
            "h2h": {"matches": [
                {"home_team": "La Roche", "away_team": "Aubagne", "home_goals": 2, "away_goals": 0},
                {"home_team": "Aubagne", "away_team": "La Roche", "home_goals": 0, "away_goals": 1},
                {"home_team": "La Roche", "away_team": "Aubagne", "home_goals": 1, "away_goals": 1},
            ]},
        },
        "xg": {"home": {"xgf": 1.8, "xga": 0.8, "src": "fotmob"},
               "away": {"xgf": 0.7, "xga": 1.6, "src": "fotmob"}},
    }


def _p_cover(lh: float, la: float):
    """Independent-Poisson goal-difference pricer (test-only; grid lives elsewhere)."""
    pmf = lambda k, l: math.exp(-l) * l ** k / math.factorial(k)  # noqa: E731
    diff: dict[int, float] = {}
    for h in range(12):
        for a in range(12):
            diff[h - a] = diff.get(h - a, 0.0) + pmf(h, lh) * pmf(a, la)

    def cover(line: float, side: str):
        sgn = 1 if side == "home" else -1
        win = sum(p for m, p in diff.items() if sgn * m + line > 1e-9)
        push = sum(p for m, p in diff.items() if abs(sgn * m + line) < 1e-9)
        return win, push
    return cover


HOME_STRONG = [
    {"id": "market-1x2-logit", "raw": 3.0},
    {"id": "season-goal-diff", "raw": 1.1},
    {"id": "recent5-points", "raw": 2.0},
    {"id": "season-points", "raw": 1.4},
]
TRIGGER = {"under_label": "Under 2.5", "under_passes_s1": True}

# La Roche ladder, keyed by HOME handicap. Home +0.5 is 1.12 (< the 1.25 floor).
LA_ROCHE_LADDER = {
    "0.5": {"home": 1.12, "away": 6.0},
    "0": {"home": "1.22", "away": "4.0"},
    "-0.5": {"home": 1.55, "away": 2.55},
    "-1": {"home": 1.95, "away": 1.85},
    "-1.5": {"home": 2.90, "away": 1.40},
}


def test_la_roche_strong_favourite_pivots_below_plus_half():
    picks = P.build_under_pivot_candidates(la_roche(), TRIGGER, HOME_STRONG,
                                           LA_ROCHE_LADDER, _p_cover(2.0, 0.55))
    assert len(picks) == 1
    pick = picks[0]
    assert pick["side"] == "home" and pick["line"] in (-0.5, -1.0)
    assert pick["stake_pct"] == 0.25 and pick["track"] == "value"
    assert pick["pivoted_from"] == "Under 2.5"
    assert pick["ev_ship"] > 0 and pick["edge"] >= 0.015 and pick["p_ship"] >= 0.5
    assert pick["c"] >= 2 and pick["x"] == 0

    d = P.plan_under_pivot(la_roche(), TRIGGER, HOME_STRONG, LA_ROCHE_LADDER, _p_cover(2.0, 0.55))
    plus_half = next(r for r in d["ranked"] if r["line"] == 0.5)
    assert any("odds 1.12" in r for r in plus_half["reasons"])
    passers = [r for r in d["ranked"] if not r["reasons"]]
    assert d["winner"]["rank_key"] == max(r["rank_key"] for r in passers)


def test_partner_is_other_side_of_same_line():
    rungs = P.ah_pivot_rungs("away", {"+0.5": {"home": "1.40", "away": 2.90},
                                      "-0.5": {"home": 2.80, "away": 1.42}})
    by_line = {r["line"]: r for r in rungs}
    # away +0.5 lives under home key -0.5; partner = home side of that SAME row
    assert by_line[0.5]["odds"] == 1.42 and by_line[0.5]["partner_odds"] == 2.80
    assert by_line[-0.5]["odds"] == 2.90 and by_line[-0.5]["partner_odds"] == 1.40
    r = P.evaluate_rung(by_line[0.5], la_roche(), _p_cover(1.0, 1.4))
    assert r["fair"] == pytest.approx(devig_power([1.42, 2.80])[0])
    assert r["margin"] == pytest.approx(1 / 1.42 + 1 / 2.80 - 1)


def test_rung_without_partner_is_absent_and_dnb_fallback():
    rungs = P.ah_pivot_rungs("home", {"-0.5": {"home": 1.6}}, dnb={"home": 1.3, "away": 3.5})
    assert [(r["line"], r["odds"]) for r in rungs] == [(0.0, 1.3)]


def test_settlement_fractions():
    assert P.settle(-1.0, 1) == (0.0, 1.0, 0.0)
    assert P.settle(-1.0, 2) == (1.0, 0.0, 0.0)
    assert P.settle(0.5, 0) == (1.0, 0.0, 0.0)
    assert P.settle(-0.75, 1) == (0.5, 0.5, 0.0)      # half win / half push
    assert P.settle(-0.25, 0) == (0.0, 0.5, 0.5)      # half push / half loss
    assert P.settle(0.25, 0) == (0.5, 0.5, 0.0)


def test_push_aware_ev_and_quarter_split():
    assert P.push_aware_ev(0.5, 0.2, 2.0) == pytest.approx(0.2)
    cov = _p_cover(1.6, 1.0)
    q = P.rung_split(-0.75, "home", cov)
    a, b = P.rung_split(-0.5, "home", cov), P.rung_split(-1.0, "home", cov)
    assert q == pytest.approx(tuple((x + y) / 2 for x, y in zip(a, b)))


def test_side_disagreement_means_no_pivot():
    away_strong = [{"id": c["id"], "raw": -c["raw"]} for c in HOME_STRONG]
    d = P.plan_under_pivot(la_roche(), TRIGGER, away_strong, LA_ROCHE_LADDER, _p_cover(2.0, 0.55))
    assert d["winner"] is None and "disagreement" in d["no_pick_reason"]
    assert P.build_under_pivot_candidates(la_roche(), TRIGGER, away_strong,
                                          LA_ROCHE_LADDER, _p_cover(2.0, 0.55)) == []


def test_no_trigger_returns_none():
    t = {"under_label": "Under 2.5", "under_passes_s1": False, "p_under25": 0.60, "mu": 2.6}
    assert P.plan_under_pivot(la_roche(), t, HOME_STRONG, LA_ROCHE_LADDER,
                              _p_cover(2.0, 0.55)) is None
    t["mu"] = 2.2
    assert P.under_pivot_trigger(t) == "low_total"


def test_contradicted_rung_is_vetoed():
    rung = {"side": "away", "line": 0.5, "odds": 2.0, "partner_odds": 1.8}
    r = P.evaluate_rung(rung, la_roche(), _p_cover(0.5, 2.0))
    assert r["claim"]["cover"] == "not_lose"
    assert any("tally_contradiction" in s for s in r["reasons"])


def test_insufficient_strength_means_no_pivot():
    d = P.plan_under_pivot(la_roche(), TRIGGER, HOME_STRONG[:2], LA_ROCHE_LADDER,
                           _p_cover(2.0, 0.55))
    assert d["winner"] is None and "unusable" in d["no_pick_reason"]


# --- canonical candidate contract + selection hand-off (2026-10-04 fixes) -------
CONTRACT_KEYS = ("fixture_id", "market_type", "label", "side", "odds", "q_fair", "p_ship",
                 "p_push", "ev_ship", "margin", "c", "x", "dqs", "is_under", "is_pivot",
                 "gate_reasons", "kickoff_utc", "track")


def _with_id(ev: dict, event_id: str, **extra) -> dict:
    return {**ev, "eventId": event_id, **extra}


def test_pick_emits_contract_keys_and_real_market_types():
    from .contract import load_market_types
    ev = _with_id(la_roche(), "sr:match:1", kickoff_utc="2026-10-03T18:00:00Z", dqs=82.0)
    pick = P.build_under_pivot_candidates(ev, TRIGGER, HOME_STRONG, LA_ROCHE_LADDER,
                                          _p_cover(2.0, 0.55))[0]
    assert all(k in pick for k in CONTRACT_KEYS)
    assert pick["fixture_id"] == "sr:match:1" and pick["is_pivot"] is True
    assert pick["is_under"] is False and pick["gate_reasons"] == []
    assert pick["kickoff_utc"] == "2026-10-03T18:00:00Z" and pick["dqs"] == 82.0
    assert pick["market_type"] == "ah_home_minus1" and pick["label"] == "AH Home -1.0"
    assert load_market_types()[pick["market_type"]]["label"] == pick["label"]
    # aliases kept; p_ship is P(win | no push) on the q_fair basis, push separate
    assert pick["market"] == pick["label"] and pick["fair"] == pick["q_fair"]
    assert pick["p_push"] > 0
    assert pick["ev_ship"] == pytest.approx(P.push_aware_ev(
        pick["p_ship"] * (1 - pick["p_push"]), pick["p_push"], pick["odds"]))
    # fixture_id falls back to home|away
    no_id = P.build_under_pivot_candidates(la_roche(), TRIGGER, HOME_STRONG,
                                           LA_ROCHE_LADDER, _p_cover(2.0, 0.55))[0]
    assert no_id["fixture_id"] == "La Roche|Aubagne"


def test_market_type_spelling():
    assert P.rung_market_type("home", -1.0) == "ah_home_minus1"
    assert P.rung_market_type("away", 0.5) == "ah_away_plus05"
    assert P.rung_market_type("home", -1.5) == "ah_home_minus15"
    assert P.rung_market_type("away", 0.0) == "dnb_away"
    assert P.rung_market_type("home", 0.25) == "ah_home_plus025"


def _cover_for(targets: dict[float, float]):
    """Model P(cover) per HOME line, backed out so the 0.4-blend lands p_ship
    exactly on the target (half lines only: no push)."""
    def cover(line: float, side: str):
        odds, partner, p_target = targets[line]
        q = devig_power([odds, partner])[0]
        return q + (p_target - q) / P.PIVOT_MAX_MODEL_WEIGHT, 0.0
    return cover


def test_rung_must_clear_selection_ev_floor_inside_pivot():
    from .selection import select_board
    # A: home -0.5 @1.45, EV +1.5% (band floor 2%) -> higher rank_key, never ships.
    # B: home +0.5 @1.30, EV +1.2% (band floor 1%) -> ships.
    targets = {-0.5: (1.45, 2.90, 1.015 / 1.45), 0.5: (1.30, 3.90, 1.012 / 1.30)}
    ladder = {"-0.5": {"home": 1.45, "away": 2.90}, "0.5": {"home": 1.30, "away": 3.90}}
    ev = _with_id(la_roche(), "fx-floor")
    d = P.plan_under_pivot(ev, TRIGGER, HOME_STRONG, ladder, _cover_for(targets))
    by_line = {r["line"]: r for r in d["ranked"]}
    a, b = by_line[-0.5], by_line[0.5]
    assert a["ev_ship"] == pytest.approx(0.015) and b["ev_ship"] == pytest.approx(0.012)
    assert a["rank_key"] > b["rank_key"]                 # old EV>0 logic picked A
    assert any("floor" in r for r in a["reasons"]) and b["reasons"] == []
    assert d["winner"]["line"] == 0.5

    # Old behaviour: A shipped as the pivot -> selection drops it -> fixture lost.
    old = {k: v for k, v in a.items() if k != "reasons"}
    old.update(fixture_id="fx-floor", is_pivot=True, is_under=False, gate_reasons=[])
    assert select_board([old])["status"] == "NO_BET"
    # New behaviour: B ships.
    picks = P.build_under_pivot_candidates(ev, TRIGGER, HOME_STRONG, ladder, _cover_for(targets))
    board = select_board(picks)
    assert board["status"] == "OK" and [r["label"] for r in board["rows"]] == ["AH Home +0.5"]


def test_pivot_output_ships_through_select_board_end_to_end():
    from .selection import select_board
    cover = _p_cover(2.0, 0.55)
    p1 = P.build_under_pivot_candidates(_with_id(la_roche(), "fx-1"), TRIGGER, HOME_STRONG,
                                        LA_ROCHE_LADDER, cover)
    p2 = P.build_under_pivot_candidates(_with_id(la_roche(), "fx-2"), TRIGGER, HOME_STRONG,
                                        LA_ROCHE_LADDER, cover)
    board = select_board(p1)
    assert board["status"] == "OK", board["dropped"]
    row = board["rows"][0]
    assert row["fixture_id"] == "fx-1" and row["market_type"] == "ah_home_minus1"
    assert row["is_pivot"] is True and row["track"] == "value"
    both = select_board(p1 + p2)
    assert both["status"] == "OK", both["dropped"]
    assert sorted(r["fixture_id"] for r in both["rows"]) == ["fx-1", "fx-2"]


def test_rung_market_type_uses_the_contract_digit_table():
    """2.25 is the contract's ah_*_25 (not "225"); 2.5 is ah_*_250 (x100 — "25" is
    taken by the 2.25 quarter line, so 2.5 gets its own code rather than
    colliding); 2.75 has no contract type and must raise."""
    assert P.rung_market_type("home", 2.25) == "ah_home_plus25"
    assert P.rung_market_type("away", -2.25) == "ah_away_minus25"
    assert P.rung_market_type("home", 2.5) == "ah_home_plus250"
    assert P.rung_market_type("away", -2.5) == "ah_away_minus250"
    with pytest.raises(ValueError):
        P.rung_market_type("home", 2.75)


# --- lam_dc_h (A12 pure Dixon-Coles home lambda) -------------------------------
def test_dc_home_lambda_is_the_grid_home_mean():
    ft = {(2, 1): 0.5, (1, 1): 0.5}
    assert dc_home_lambda(ft) == pytest.approx(1.5)
    assert dc_home_lambda({}) == 0.0

def test_disagreement_sees_the_dc_member():
    """A12: with lam_dc_h wired, disagreement measures 2 members; without, it
    collapses to a single-member 0.0 (the unwired state)."""
    from .doctrine import signal_disagreement
    ev = {"league": "Premier League"}
    claim = {"kind": "goals", "side": "over", "line": 2.5}
    wired = signal_disagreement(ev, claim, lam_h=1.8, lam_dc_h=1.5)
    assert wired["value"] == pytest.approx(0.15)
    bare = signal_disagreement(ev, claim, lam_h=1.8)
    assert bare["value"] == 0.0
