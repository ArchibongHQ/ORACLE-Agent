"""WP3 goals consistency screen (normative-only): scored/concede rates + false-unders guard.

Test-first for WP3. The reference profile stays byte-identical (see
test_reproduce_20261009.py, which must remain exact): the engine applies these
gates only when ``reference=False``, and the verifier mirrors them as pure
functions that read ``P`` (no behaviour change until integration wires the
reasons into choose/why_rejected/slips).

Evidence: post-mortem losers all backed teams to score that routinely blank
(Kapfenberger, Kafr Qasim, Guingamp kept out by Nancy, Gerasdorf/Schladming
0-0s); winners pass consistency. Raw averages lie (one 6-0 hides four blanks).
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from . import market_scorer as MS
from . import source_families as SF

REPO = Path(__file__).resolve().parents[2]
P = json.loads((REPO / "contract" / "method_params.json").read_text(encoding="utf-8"))
GC = P["goals_consistency"]


# ── fixtures ─────────────────────────────────────────────────────────────
def _row(venue, gf, ga, htGf=0, htGa=0):
    return {"venue": venue, "gf": gf, "ga": ga, "htGf": htGf, "htGa": htGa}


def _ev(eid, home_rows, away_rows, season=((8, 12, 10), (8, 12, 10))):
    (ph, gfh, gah), (pa, gfa, gaa) = season
    return {"eventId": eid, "home": "HomeSide", "away": "AwaySide", "league": "Test League",
            "stats": {"recentMatchDetails": {"home": home_rows, "away": away_rows},
                      "standings": {"home": {"played": ph, "gf": gfh, "ga": gah},
                                    "away": {"played": pa, "gf": gfa, "ga": gaa}}}}


def _sidecar_event(eid):
    with gzip.open(REPO / "docs/evidence/directive/2026-10-09/sportybet_sidecar_2026-10-09.json.gz",
                   "rt", encoding="utf-8") as fh:
        for e in json.load(fh)["events"]:
            if e.get("eventId") == eid:
                return e
    raise AssertionError(f"missing sidecar event {eid}")


# Kapfenberger SV (home): home-venue gf = [3, 0, 2] -> 2 with 2+, blanks routinely.
KAPFENBERGER = "sr:match:72440700"
# Rakow-style winner (synthetic): scores in bunches at its venue, concedes too.
RAKOW_STYLE = _ev("rakow-style",
                  [_row("home", 2, 1, 1, 0), _row("away", 1, 1, 0, 1), _row("home", 3, 2, 2, 1),
                   _row("away", 0, 1, 0, 0), _row("home", 2, 0, 1, 0)],
                  [_row("away", 1, 2, 0, 1), _row("home", 2, 1, 1, 1), _row("away", 3, 1, 1, 0),
                   _row("home", 0, 0, 0, 0), _row("away", 1, 3, 1, 2)],
                  season=((9, 14, 12), (8, 15, 11)))
# Miserabilists: both score, neither concedes (twin 5-game clean-sheet runs).
MISERS = _ev("misers",
             [_row("home", 1, 0, 1, 0), _row("away", 2, 0, 0, 0), _row("home", 1, 0, 0, 0),
              _row("away", 0, 0, 0, 0), _row("home", 2, 0, 1, 0)],
             [_row("away", 1, 0, 0, 0), _row("home", 2, 0, 1, 0), _row("away", 1, 0, 1, 0),
              _row("home", 1, 0, 0, 0), _row("away", 0, 0, 0, 0)],
             season=((8, 10, 2), (8, 11, 3)))
# Slump: hot season (2.875 pooled gpg), ice-cold last-5 (1.4 pooled gpg).
SLUMP = _ev("slump",
            [_row("home", 1, 0, 0, 0), _row("away", 0, 1, 0, 1), _row("home", 1, 1, 1, 0),
             _row("away", 0, 0, 0, 0), _row("home", 1, 2, 0, 1)],
            [_row("away", 0, 1, 0, 0), _row("home", 1, 0, 1, 0), _row("away", 1, 1, 0, 1),
             _row("home", 0, 2, 0, 1), _row("away", 1, 0, 0, 0)],
            season=((8, 14, 10), (8, 12, 10)))
# Short data: 2 rows a side -> every gate na (pass-through, never fail).
SHORT = _ev("short", [_row("home", 0, 3), _row("away", 0, 2)],
            [_row("away", 0, 1), _row("home", 0, 0)])


# ── params ───────────────────────────────────────────────────────────────
def test_params_block_exact_and_version_untouched():
    assert P["METHOD_VERSION"] == "2026-10-19.3"
    assert GC["scored_min"] == 3
    assert GC["concede_min"] == 3
    assert GC["window_n"] == 5
    assert GC["slump_gap"] == 0.8


# ── source_families rate matrices ────────────────────────────────────────
@pytest.mark.parametrize("gfs,gas,want_scored,want_concede,want_cs", [
    ([2, 0, 1, 0, 3], [1, 0, 2, 0, 1], 0.6, 0.6, 0.4),   # one 3-0 hides two blanks, rate sees them
    ([0, 0, 0, 0, 0], [0, 0, 0, 0, 0], 0.0, 0.0, 1.0),   # Gerasdorf/Schladming 0-0 style
    ([1, 1, 1, 1, 1], [1, 1, 1, 1, 1], 1.0, 1.0, 0.0),
    ([2, 2], [0, 1], 1.0, 0.5, 0.5),                      # short window still rates
])
def test_rate_matrix(gfs, gas, want_scored, want_concede, want_cs):
    rows = [_row("home", f, a) for f, a in zip(gfs, gas)]
    assert SF.scored_rate(rows, 5) == pytest.approx(want_scored)
    assert SF.concede_rate(rows, 5) == pytest.approx(want_concede)
    assert SF.clean_sheet_rate(rows, 5) == pytest.approx(want_cs)


def test_rates_none_when_no_rows():
    assert SF.scored_rate([], 5) is None
    assert SF.concede_rate([], 5) is None
    assert SF.clean_sheet_rate([], 5) is None
    assert SF.fh_scored_rate([], 5) is None
    assert SF.fh_concede_rate([], 5) is None


def test_missing_scores_count_as_miss_never_fail():
    rows = [{"venue": "home"}, _row("home", 1, 0)]
    assert SF.scored_rate(rows, 5) == pytest.approx(0.5)
    assert SF.concede_rate(rows, 5) == pytest.approx(0.0)
    assert SF.clean_sheet_rate(rows, 5) == pytest.approx(0.5)


def test_fh_equivalents():
    rows = [_row("home", 2, 1, htGf=1, htGa=0), _row("away", 0, 0, htGf=0, htGa=0),
            _row("home", 1, 2, htGf=0, htGa=2), _row("away", 3, 1, htGf=2, htGa=0),
            _row("home", 0, 1, htGf=0, htGa=1)]
    assert SF.fh_scored_rate(rows, 5) == pytest.approx(0.4)
    assert SF.fh_concede_rate(rows, 5) == pytest.approx(0.4)


def test_season_recent_gap_slump_vs_normal():
    assert SF.season_recent_gap(SLUMP, 5) == pytest.approx(1.475, abs=1e-9)
    assert SF.season_recent_gap(SLUMP, 5) > GC["slump_gap"]
    assert abs(SF.season_recent_gap(RAKOW_STYLE, 5)) < GC["slump_gap"]
    # short rows still return a number here; the <4 na gate lives in the caller ...
    assert MS.slump_fires(SHORT) is False  # ... which never vetoes on short data
    no_standings = {"eventId": "x", "stats": {"recentMatchDetails": {
        "home": [_row("home", 1, 1)] * 5, "away": [_row("away", 1, 1)] * 5}}}
    assert SF.season_recent_gap(no_standings, 5) is None


# ── rule 1: team Over 1.5, venue-split strictly ──────────────────────────
def test_kapfenberger_style_blank_home_refused():
    ev = _sidecar_event(KAPFENBERGER)
    assert MS.team_o15_ok(ev, "home") is False
    ok, reason = MS.goals_consistency_ok(ev, "tth_o15")
    assert (ok, reason) == (False, MS.CONSISTENCY)


def test_rakow_style_winner_passes():
    assert MS.team_o15_ok(RAKOW_STYLE, "home") is True
    assert MS.goals_consistency_ok(RAKOW_STYLE, "tth_o15") == (True, None)


def test_team_o15_away_venue_split():
    # Guingamp-style: backed away side blanks on the road (1 of 2 away rows 2+).
    ev = _sidecar_event("sr:match:72037370")  # Nancy v Guingamp
    assert MS.team_o15_ok(ev, "away") is False
    assert MS.goals_consistency_ok(ev, "tta_o15") == (False, MS.CONSISTENCY)


def test_team_o15_short_data_passes_through():
    assert MS.team_o15_ok(SHORT, "home") is True
    assert MS.team_o15_ok(SHORT, "away") is True


# ── rules 2+3: match Over 2.5/3.5 ──────────────────────────────────────
def test_match_over_both_scoring_and_conceding_passes():
    assert MS.match_over_ok(RAKOW_STYLE) is True
    assert MS.goals_consistency_ok(RAKOW_STYLE, "ou_o25") == (True, None)
    assert MS.goals_consistency_ok(RAKOW_STYLE, "ou_o35") == (True, None)


def test_match_over_blank_side_refused():
    blanks = _ev("blanks",
                 [_row("home", 0, 1), _row("away", 1, 0), _row("home", 0, 2),
                  _row("away", 0, 0), _row("home", 2, 1)],
                 [_row("away", 1, 1), _row("home", 2, 2), _row("away", 0, 3),
                  _row("home", 1, 0), _row("away", 3, 2)])
    assert MS.match_scored_ok(blanks) is False  # home scored-rate 2/5 < 60%
    assert MS.goals_consistency_ok(blanks, "ou_o25") == (False, MS.CONSISTENCY)


def test_match_over_twin_misers_refused():
    assert MS.match_scored_ok(MISERS) is True  # both score ...
    assert MS.match_concede_ok(MISERS) is False  # ... but neither concedes (0/5 each)
    assert MS.goals_consistency_ok(MISERS, "ou_o25") == (False, MS.CONSISTENCY)


def test_match_over_concede_boundary():
    # Both sides concede in exactly 2/5 (rate 40%): still not "regularly" (needs 3).
    edge = _ev("edge",
               [_row("home", 2, 1), _row("away", 1, 1), _row("home", 3, 0),
                _row("away", 1, 0), _row("home", 2, 0)],
               [_row("away", 1, 1), _row("home", 2, 0), _row("away", 3, 1),
                _row("home", 1, 0), _row("away", 2, 0)])
    assert MS.match_scored_ok(edge) is True
    assert MS.match_concede_ok(edge) is False
    # One side conceding in 3/5 re-opens the Over.
    rows = list(edge["stats"]["recentMatchDetails"]["home"])
    rows[4] = _row("home", 2, 3)
    edge["stats"]["recentMatchDetails"]["home"] = rows
    assert MS.match_concede_ok(edge) is True


def test_match_over_short_data_passes_through():
    assert MS.match_over_ok(SHORT) is True


# ── rule 4: false-unders guard ───────────────────────────────────────────
def test_slump_veto_fires_and_overs_unaffected():
    assert MS.slump_fires(SLUMP) is True
    assert MS.goals_consistency_ok(SLUMP, "ou_u35") == (False, MS.SLUMP)
    assert MS.goals_consistency_ok(SLUMP, "ou_u45") == (False, MS.SLUMP)
    ok, _ = MS.goals_consistency_ok(SLUMP, "ou_o25")
    assert ok is True  # the Over ranks first instead


def test_slump_boundary_and_short_data():
    assert MS.slump_fires(RAKOW_STYLE) is False
    assert MS.slump_fires(SHORT) is False  # short data -> na, never vetoes


# ── non-gated goals candidates pass through ─────────────────────────────
@pytest.mark.parametrize("mid", ["ou_o15", "ou_o2", "ou_o3", "tth_o25", "tta_o35",
                                 "tth_o05", "tta_o05", "orh25", "ora25", "bhu15_no",
                                 "dnb_h", "x12_h"])
def test_ungated_markets_pass_through(mid):
    assert MS.goals_consistency_ok(_sidecar_event(KAPFENBERGER), mid) == (True, None)


# ── verifier parity on 6+ fixtures ───────────────────────────────────────
SIX = ("sr:match:72440700",  # Kapfenberger (blank-home refused)
       "sr:match:72037370",  # Nancy v Guingamp (backed away side blanks)
       "sr:match:72284130")  # Kafr Qasim


@pytest.mark.parametrize("mid", ["tth_o15", "tta_o15", "ou_o25", "ou_o35", "ou_u35", "ou_u45"])
def test_verifier_mirrors_engine(mid):
    from tools.oracle_verify import method as VM
    evs = [_sidecar_event(e) for e in SIX] + [RAKOW_STYLE, MISERS, SLUMP, SHORT]
    assert len(evs) >= 6
    for ev in evs:
        assert VM.goals_consistency_ok(ev, mid, P) == MS.goals_consistency_ok(ev, mid), ev["eventId"]


def test_verifier_helpers_agree_with_engine_rates():
    from tools.oracle_verify import method as VM
    ev = _sidecar_event(KAPFENBERGER)
    assert VM.team_o15_ok(ev, "home", P) is MS.team_o15_ok(ev, "home") is False
    assert VM.slump_fires(SLUMP, P) is MS.slump_fires(SLUMP) is True
    assert VM.slump_fires(SHORT, P) is MS.slump_fires(SHORT) is False


# ── score_fixture call site: annotate, never drop, reference untouched ──
def _odds_ev(base):
    ev = dict(base)
    ev["odds"] = {"allMarkets": [
        {"name": "Home O/U", "specifier": "total=1.5",
         "outcomes": [{"desc": "Over 1.5", "odds": "1.40"}, {"desc": "Under 1.5", "odds": "2.90"}]},
        {"name": "Over/Under", "specifier": "total=2.5",
         "outcomes": [{"desc": "Over 2.5", "odds": "2.00"}, {"desc": "Under 2.5", "odds": "1.90"}]},
        {"name": "Over/Under", "specifier": "total=3.5",
         "outcomes": [{"desc": "Over 3.5", "odds": "2.80"}, {"desc": "Under 3.5", "odds": "1.40"}]},
        {"name": "Draw No Bet", "specifier": None,
         "outcomes": [{"desc": "Home", "odds": "2.00"}, {"desc": "Away", "odds": "1.80"}]}]}
    return ev


def _fams_grids():
    fams = {SF.SEASON: dict(lh=1.5, la=1.2, w=0.5, rates={}),
            SF.RECENT: dict(lh=1.4, la=1.1, w=0.7)}
    grids = {k: MS.family_grids(v["lh"], v["la"], -0.1, 0.45) for k, v in fams.items()}
    return fams, grids


def test_score_fixture_reference_has_no_consistency_keys():
    ev = _odds_ev(_sidecar_event(KAPFENBERGER))
    fams, grids = _fams_grids()
    cands = MS.score_fixture(ev, fams, grids, reference=True)
    # the reference universe has no team-total rows (§4.8 rows 1-18 only), but the
    # judged match Over (ou_o25) is there -- scored, with no consistency keys ...
    assert "ou_o25" in {c["market_id"] for c in cands}
    assert all("consistency_ok" not in c and "consistency_reason" not in c for c in cands)


def test_score_fixture_normative_annotates_and_keeps_refused():
    # [2026-10-15.1 §23.6 / plan §6.2] the live (seven) path no longer sets consistency_ok /
    # consistency_reason / goal_slip_exclusion: the same §4.10 rules run inside market_sop.screen and ride
    # the candidate as sop_ok / sop_reasons / sop_detail. A refused candidate stays scored (never dropped).
    ev = _odds_ev(_sidecar_event(KAPFENBERGER))
    fams, grids = _fams_grids()
    by_id = {c["market_id"]: c for c in MS.score_fixture(ev, fams, grids, reference=False)}
    tth = by_id["tth_o15"]
    assert tth["sop_ok"] is False
    assert MS.CONSISTENCY == "CONSISTENCY" and "CONSISTENCY" in tth["sop_reasons"]
    assert "sop_detail" in tth
    assert all("consistency_ok" not in c and "goal_slip_exclusion" not in c for c in by_id.values())
    assert by_id["dnb_h"]["track"] == "live"        # owner activation 2026-10-21: result markets are live
    assert MS.market_is_live("dnb_h") is True
