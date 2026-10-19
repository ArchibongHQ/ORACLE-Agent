"""WP4 (away team-total Overs special bar) + WP7 (away DNB + 2H underdog bars).

Test-first for WP4+WP7. Both are normative-only: the reference profile never
calls the gate fns and never sets the stash (see test_reproduce_20261009.py,
which must remain exact). Refused legs stay scored with their reason code
(AWAY_FORM / DNB_HOME_FORM / H2_UNDERDOG) for closest/NO-BET reporting, never
dropped silently.

Evidence: away Over 1.5 at 3.13/3.19/3.14 all lost (sub-30% lottery + away
inefficiency); Marcilio Dias 1.53 and MVV 1.59 lost the same way; away DNBs
died 4x (Lyon, Fratria, Van Spor, Sariyer) into home low-blocks; 2H-DC
underdog legs died when favourites pulled away (Preussen 3-3 flip, Etar 2-0,
Nomme 0-2, Vejle 2-1). Home-side equivalents are unchanged.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from . import market_scorer as MS

REPO = Path(__file__).resolve().parents[2]
P = json.loads((REPO / "contract" / "method_params.json").read_text(encoding="utf-8"))
TG = P["team_gates"]


# ── fixtures ─────────────────────────────────────────────────────────────
def _row(venue, gf, ga):
    return {"venue": venue, "gf": gf, "ga": ga, "htGf": 0, "htGa": 0}


def _ev(eid, home_rows, away_rows):
    return {"eventId": eid, "home": "HomeSide", "away": "AwaySide", "league": "Test League",
            "stats": {"recentMatchDetails": {"home": home_rows, "away": away_rows},
                      "standings": {"home": {"played": 8, "gf": 12, "ga": 10},
                                    "away": {"played": 8, "gf": 12, "ga": 10}}}}


def _sidecar_event(eid):
    with gzip.open(REPO / "docs/evidence/directive/2026-10-09/sportybet_sidecar_2026-10-09.json.gz",
                   "rt", encoding="utf-8") as fh:
        for e in json.load(fh)["events"]:
            if e.get("eventId") == eid:
                return e
    raise AssertionError(f"missing sidecar event {eid}")


# 3.13-style lottery: the away side blanks on the road (0 of its away rows 2+).
LOTTERY = _ev("lottery",
              [_row("home", 1, 1), _row("away", 0, 0), _row("home", 2, 1),
               _row("away", 1, 2), _row("home", 0, 0)],
              [_row("away", 0, 1), _row("home", 1, 0), _row("away", 1, 2),
               _row("home", 2, 2), _row("away", 0, 0)])
# Strong away scorer: 3 of its away-venue rows hit 2+ (boundary passes).
STRONG_AWAY = _ev("strong-away",
                  [_row("home", 1, 1), _row("away", 0, 0), _row("home", 2, 1),
                   _row("away", 1, 2), _row("home", 0, 0)],
                  [_row("away", 2, 0), _row("away", 3, 1), _row("home", 0, 0),
                   _row("away", 2, 2), _row("home", 1, 1)])
# Kashima-style: a strong home side; home legs must keep passing untouched.
KASHIMA = _ev("kashima",
              [_row("home", 3, 0), _row("home", 2, 1), _row("away", 1, 1),
               _row("home", 2, 0), _row("home", 4, 1)],
              [_row("away", 0, 1), _row("home", 1, 0), _row("away", 1, 1),
               _row("home", 0, 0), _row("away", 0, 2)])
# Home winless across the last 3 (D, D, L — any venue/comp).
WINLESS_HOME = _ev("winless-home",
                   [_row("home", 0, 0), _row("away", 1, 1), _row("home", 0, 1),
                    _row("away", 2, 2), _row("home", 1, 1)],
                   [_row("away", 1, 0), _row("home", 0, 0), _row("away", 2, 1),
                    _row("home", 1, 1), _row("away", 0, 0)])
# Home won inside the last 3 (newest row is 2-1).
WON_HOME = _ev("won-home",
               [_row("home", 2, 1), _row("away", 1, 1), _row("home", 0, 1),
                _row("away", 2, 2), _row("home", 1, 1)],
               [_row("away", 1, 0), _row("home", 0, 0), _row("away", 2, 1),
                _row("home", 1, 1), _row("away", 0, 0)])
# Short data: 2 rows a side -> every gate na (pass-through, never fail).
SHORT = _ev("short", [_row("home", 0, 3), _row("away", 0, 2)],
            [_row("away", 0, 1), _row("home", 0, 0)])


# ── params ───────────────────────────────────────────────────────────────
def test_params_block_exact_and_version_untouched():
    assert P["METHOD_VERSION"] == "2026-10-19.3"
    assert TG["away_over_min_scored"] == 3
    assert TG["away_over_min_edge"] == 0.05
    # [2026-10-15.1 §23, plan §6.1 item 5 / §4 step 3] the price bar (rule 3) is dropped: key retired.
    assert "away_over_odds_max" not in TG
    assert TG["dnb_away_table_agree"] is True
    assert TG["dnb_away_home_winless_n"] == 3
    assert TG["h2_underdog_min_edge"] == 0.05


# ── WP4: away Over 1.5/2.5 ──────────────────────────────────────────────
@pytest.mark.parametrize("odds", [3.13, 3.19, 3.14])
def test_lottery_prices_refused(odds):
    # The post-mortem away Over 1.5 losers: weak away form, thin edge, long price.
    assert MS.away_over_form_ok(LOTTERY) is False
    for mid in ("tta_o15", "tta_o25"):
        assert MS.away_over_ok(LOTTERY, mid, 0.02, odds) == (False, MS.AWAY_FORM)
        assert MS.team_gate_ok(LOTTERY, mid, edge_vote=0.02, odds=odds,
                               fair=0.30, table_green=True) == (False, MS.AWAY_FORM)


def test_away_over_sub_gates_fail_independently():
    # Form fails alone (edge + price would pass).
    assert MS.away_over_ok(LOTTERY, "tta_o15", 0.10, 1.90) == (False, MS.AWAY_FORM)
    # Edge fails alone (form passes, price passes).
    assert MS.away_over_ok(STRONG_AWAY, "tta_o15", 0.04, 1.90) == (False, MS.AWAY_FORM)
    # [2026-10-15.1 §23] Price is NOT a sub-gate any more (rule 3 dropped, no odds gates): form + edge pass.
    assert MS.away_over_ok(STRONG_AWAY, "tta_o25", 0.10, 2.21) == (True, None)
    assert MS.away_over_ok(STRONG_AWAY, "tta_o25", 0.10, 9.99) == (True, None)


def test_away_over_boundaries_pass():
    assert MS.away_over_form_ok(STRONG_AWAY) is True
    # edge == 0.05 is an inclusive boundary (odds are ignored since 2026-10-15.1).
    assert MS.away_over_ok(STRONG_AWAY, "tta_o15", 0.05, 2.20) == (True, None)
    assert MS.away_over_ok(STRONG_AWAY, "tta_o25", 0.06, 2.20) == (True, None)


def test_home_and_ungated_ids_unchanged():
    # Home-side equivalents keep passing whatever the form/edge/price.
    for mid in ("tth_o15", "tth_o25", "tth_o35", "tta_o35", "tta_o05",
                "ou_o25", "ou_o35", "dnb_h", "dnb_a", "x12_h", "dc_1x"):
        assert MS.away_over_ok(LOTTERY, mid, 0.0, 9.99) == (True, None)
        assert MS.away_over_ok(KASHIMA, mid, 0.0, 9.99) == (True, None)
    # Kashima-style home legs pass the dispatcher too.
    assert MS.team_gate_ok(KASHIMA, "tth_o15", edge_vote=0.10, odds=1.53,
                           fair=0.62, table_green=True) == (True, None)
    assert MS.team_gate_ok(KASHIMA, "dnb_h", edge_vote=0.10, odds=1.53,
                           fair=0.62, table_green=True) == (True, None)


def test_away_over_short_data_passes_through():
    assert MS.away_over_form_ok(SHORT) is True
    assert MS.away_over_ok(SHORT, "tta_o15", 0.0, 9.99) == (True, None)
    assert MS.away_over_ok(SHORT, "tta_o25", None, None) == (True, None)


# ── WP7: away DNB ────────────────────────────────────────────────────────
def test_dnb_pass_fail_matrix():
    # Table green + home winless -> ships.
    assert MS.dnb_home_winless_ok(WINLESS_HOME) is True
    assert MS.dnb_away_ok(WINLESS_HOME, "dnb_a", True) == (True, None)
    # Table does not agree -> refused even against a winless home side.
    assert MS.dnb_away_ok(WINLESS_HOME, "dnb_a", False) == (False, MS.DNB_HOME_FORM)
    assert MS.dnb_away_ok(WINLESS_HOME, "dnb_a", None) == (False, MS.DNB_HOME_FORM)
    # Home won inside the last 3 -> refused even with Table green.
    assert MS.dnb_home_winless_ok(WON_HOME) is False
    assert MS.dnb_away_ok(WON_HOME, "dnb_a", True) == (False, MS.DNB_HOME_FORM)
    # Dispatcher agrees.
    assert MS.team_gate_ok(WINLESS_HOME, "dnb_a", edge_vote=0.10, odds=1.90,
                            fair=0.50, table_green=True) == (True, None)
    assert MS.team_gate_ok(WON_HOME, "dnb_a", edge_vote=0.10, odds=1.90,
                            fair=0.50, table_green=True) == (False, MS.DNB_HOME_FORM)


def test_dnb_home_and_short_data_untouched():
    assert MS.dnb_away_ok(WON_HOME, "dnb_h", False) == (True, None)
    assert MS.dnb_away_ok(WON_HOME, "x12_h", False) == (True, None)
    assert MS.dnb_home_winless_ok(SHORT) is True
    assert MS.dnb_away_ok(SHORT, "dnb_a", False) == (True, None)


# ── WP7: 2H/DC underdog bar ─────────────────────────────────────────────
H2_IDS = ("shdc_1x", "shdc_x2", "shdc_12", "dc_12", "dc_1x", "dc_x2")


@pytest.mark.parametrize("mid", H2_IDS)
def test_h2_underdog_bar_and_boundaries(mid):
    # Underdog side (fair < 0.5) without the vote edge -> refused.
    assert MS.h2_underdog_ok(mid, 0.40, 0.049) == (False, MS.H2_UNDERDOG)
    assert MS.team_gate_ok(WINLESS_HOME, mid, edge_vote=0.02, odds=1.90,
                            fair=0.40, table_green=True) == (False, MS.H2_UNDERDOG)
    # edge == 0.05 is the inclusive boundary.
    assert MS.h2_underdog_ok(mid, 0.49, 0.05) == (True, None)
    # Favourite-side legs (fair >= 0.5) are unchanged, whatever the edge.
    assert MS.h2_underdog_ok(mid, 0.50, 0.0) == (True, None)
    assert MS.h2_underdog_ok(mid, 0.70, -0.02) == (True, None)
    # Unevaluable fair cannot be an underdog leg -> pass-through.
    assert MS.h2_underdog_ok(mid, None, 0.0) == (True, None)


@pytest.mark.parametrize("mid", ["x12_h", "dnb_a", "dnb_h", "tth_o15", "tta_o15",
                                  "ou_o25", "weh_h", "ah_h_1", "cor75", "bhu15_no"])
def test_h2_ungated_ids_pass_through(mid):
    assert MS.h2_underdog_ok(mid, 0.10, 0.0) == (True, None)


# ── dispatcher: first failing bar wins ───────────────────────────────────
def test_dispatcher_first_failure_wins():
    # tta_o15 is judged by the away-Over bar, not the (passing) H2 bar.
    ok, reason = MS.team_gate_ok(LOTTERY, "tta_o15", edge_vote=0.02, odds=3.13,
                                 fair=0.30, table_green=True)
    assert (ok, reason) == (False, MS.AWAY_FORM)


# ── verifier parity on 6+ fixtures ───────────────────────────────────────
SIX = ("sr:match:72440700",  # Kapfenberger
       "sr:match:72037370",  # Nancy v Guingamp
       "sr:match:72284130")  # Kafr Qasim


def _parity_evs():
    return ([_sidecar_event(e) for e in SIX]
            + [LOTTERY, STRONG_AWAY, KASHIMA, WINLESS_HOME, WON_HOME, SHORT])


@pytest.mark.parametrize("mid", ["tta_o15", "tta_o25", "tth_o15", "dnb_a", "dnb_h",
                                  "dc_1x", "dc_x2", "dc_12", "shdc_1x", "shdc_x2", "shdc_12",
                                  "x12_h", "ou_o25"])
def test_verifier_mirrors_engine(mid):
    from tools.oracle_verify import method as VM
    from tools.oracle_verify import slips18 as VS
    evs = _parity_evs()
    assert len(evs) >= 6
    for ev in evs:
        for edge, odds, fair, tg in ((0.02, 3.13, 0.30, True),
                                     (0.05, 2.20, 0.49, True),
                                     (0.10, 1.90, 0.60, False)):
            assert VM.team_gate_ok(ev, mid, edge, odds, fair, tg, P) == \
                MS.team_gate_ok(ev, mid, edge_vote=edge, odds=odds, fair=fair,
                                table_green=tg), (ev["eventId"], mid, edge, odds, fair, tg)
            assert VS.team_gate_reason(ev, mid, edge, odds, fair, tg, P) == \
                MS.team_gate_ok(ev, mid, edge_vote=edge, odds=odds, fair=fair,
                                table_green=tg)[1], (ev["eventId"], mid)


def test_verifier_helpers_agree_with_engine():
    from tools.oracle_verify import method as VM
    assert VM.away_over_form_ok(STRONG_AWAY, P) is MS.away_over_form_ok(STRONG_AWAY) is True
    assert VM.away_over_form_ok(LOTTERY, P) is MS.away_over_form_ok(LOTTERY) is False
    assert VM.dnb_home_winless_ok(WON_HOME, P) is MS.dnb_home_winless_ok(WON_HOME) is False
    assert VM.dnb_home_winless_ok(WINLESS_HOME, P) is MS.dnb_home_winless_ok(WINLESS_HOME) is True
    assert VM.away_over_form_ok(SHORT, P) is MS.away_over_form_ok(SHORT) is True
    assert VM.dnb_home_winless_ok(SHORT, P) is MS.dnb_home_winless_ok(SHORT) is True


# ── directive_select eligibility ─────────────────────────────────────────
def _cand(mid, **kw):
    base = dict(market_id=mid, cat="1X2", side="Home", type_key="1X2 Home", odds=1.50,
                fair=0.60, p=0.70, p_vote=0.85, edge=0.10, edge_vote=0.10,
                green=["Season", "Recent5", "H2H"], opposing=[],
                applicable=["Season", "Recent5", "H2H"],
                groups={"SeasonTable": "green", "Recent5": "green", "H2H": "green"},
                green_groups=["SeasonTable", "Recent5", "H2H"], opposing_groups=[],
                group_share=1.0,
                restricted=False, selectable=True)
    base.update(kw)
    return base


def test_team_gate_exclusion_dispatcher():
    from . import directive_select as D
    refused = dict(market_id="tta_o15", edge_vote=0.02, odds=3.13, fair=0.30, green=[])
    assert D.team_gate_exclusion(LOTTERY, refused) == MS.AWAY_FORM == "AWAY_FORM"
    passing = dict(market_id="tta_o15", edge_vote=0.10, odds=1.90, fair=0.50, green=[])
    assert D.team_gate_exclusion(STRONG_AWAY, passing) is None
    assert D.team_gate_exclusion(KASHIMA, dict(market_id="tth_o15")) is None
    assert D.team_gate_exclusion(None, refused) is None
    assert D.team_gate_exclusion(LOTTERY, None) is None


def test_slip_wrapper_refuses_gated_legs():
    # [2026-10-15.1 §23.5] the seven slips: qualifies() = is_eligible() first, which refuses
    # team_gate_ok False (item 6). The retired ELITE / RANDOM kinds are replaced by the seven keys.
    from . import directive_select as D
    rec = {"labels": {"goal_rich": False, "senior": True}}
    live = _cand("tta_o15", cat="Away O/U", side="Over 1.5", type_key="Away O/U Over 1.5",
                 team_gate_ok=True, team_gate_reason=None)
    assert D.DS.qualifies("ELITE_BANKERS", live, rec) is True
    assert D.DS.qualifies("TOP39", live, rec) is True
    dead = _cand("tta_o15", cat="Away O/U", side="Over 1.5", type_key="Away O/U Over 1.5",
                 team_gate_ok=False, team_gate_reason="AWAY_FORM")
    assert D.DS.qualifies("ELITE_BANKERS", dead, rec) is False
    assert D.DS.qualifies("TOP39", dead, rec) is False
    assert D.DS.qualifies("GOALS_ONLY", dead, rec) is False


def test_choose_normative_drops_refused_reference_keeps():
    from . import directive_select as D
    labels = {"goal_rich": False, "senior": True}
    refused = [_cand("tta_o15", type_key="Away O/U Over 1.5",
                     team_gate_ok=False, team_gate_reason="AWAY_FORM")]
    norm = D._profile_cfg("normative")
    ch = D.choose(refused, norm, labels)
    assert ch["pick"] is None and ch["reason"] == "NO_MARKET_PASSES"
    ref = D._profile_cfg("reference")
    ch_ref = D.choose(refused, ref, labels)
    assert ch_ref["pick"] is not None  # reference never reads the stash


def test_choose_normative_closest_names_the_team_gate_reason():
    from . import directive_select as D
    labels = {"goal_rich": False, "senior": True}
    refused = [_cand("tta_o15", type_key="Away O/U Over 1.5",
                     team_gate_ok=False, team_gate_reason="AWAY_FORM")]
    ch = D.choose(refused, D._profile_cfg("normative"), labels)
    assert ch["closest"]["why_rejected"][-1] == "AWAY_FORM"


def test_score_fixture_reference_has_no_team_gate_keys():
    from . import source_families as SF
    ev = dict(_sidecar_event("sr:match:72440700"))
    ev["odds"] = {"allMarkets": [
        {"name": "Away O/U", "specifier": "total=1.5",
         "outcomes": [{"desc": "Over 1.5", "odds": "3.13"}, {"desc": "Under 1.5", "odds": "1.36"}]},
        {"name": "Draw No Bet", "specifier": None,
         "outcomes": [{"desc": "Home", "odds": "2.00"}, {"desc": "Away", "odds": "1.80"}]}]}
    fams = {SF.SEASON: dict(lh=1.5, la=1.2, w=0.5, rates={}),
            SF.RECENT: dict(lh=1.4, la=1.1, w=0.7)}
    grids = {k: MS.family_grids(v["lh"], v["la"], -0.1, 0.45) for k, v in fams.items()}
    cands = MS.score_fixture(ev, fams, grids, reference=True)
    assert "tta_o15" not in {c["market_id"] for c in cands}  # reference universe has no team-total rows
    assert all("team_gate_ok" not in c and "team_gate_reason" not in c for c in cands)
