"""[2026-10-15.2] METHOD_VERSION 2026-10-15.2 - owner decisions D1-D4 (spec §23.10).

D1 Season/Table group votes only when BOTH teams have played >= 5 games; a
   thin / missing table makes the group not applicable (the fixture is still
   analysed on its other groups); Recent5 is the only hard requirement.
D2 SUPPORTED = >= 2 green groups, 0 opposing, neutral groups allowed (STRONG
   unchanged, ranks first).
D3 EV gate on the Benter probability c at the book_as odds is a pick test
   (board + every slip, goals and corners); why_rejected code ``EV``.
D4 recent rows older than 120 days ignored (removed before the last-5 cut; a
   row exactly 120 days old is kept; undated rows kept + counted); a fixture
   whose sidecar stats carry ``entityMismatch`` is NO BET DATA_ENTITY_MISMATCH.
Every change is live-only: the reference profile is untouched.

Hand-built fixtures (small dict candidates / events) plus ONE module-scoped
replay of the frozen 2026-10-09 sidecar with three edited events.
"""
from __future__ import annotations

import copy
import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from . import directive_audit as DA
from . import directive_select as D
from . import source_families as SF
from .directive import METHOD_PARAMS as P, METHOD_VERSION
from .test_method_amendments_23 import _cand, _rec

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
NOW = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)
DATE = "2026-10-09"


def test_version_and_contract_keys():
    assert METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-19.3"
    assert P["minimums"]["season_games_min"] == 5 and P["minimums"]["season_required"] is False
    assert P["gates"]["supported_min_green"] == 2
    assert P["benter"]["ev_gate_picks"] is True
    assert P["data_hygiene"] == {**P["data_hygiene"], "recent_max_age_days": 120, "block_entity_mismatch": True,
                                 "entity_mismatch_rule": "level_or_no_overlap"}
    assert P["benter"]["ev_gate_source"] == "auto"


def test_reference_profile_untouched():
    ref, live = D._profile_cfg("reference"), D._profile_cfg("normative")
    assert ref["season_min"] == 5 and ref["season_required"] is True
    assert ref["recent_max_age"] is None and ref["block_entity"] is False
    assert live["season_required"] is False and live["recent_max_age"] == 120 and live["block_entity"] is True
    evs = [{"eventId": 1, "stats": {"recentMatchDetails": {"home": [{"date": "01/01/20"}]}}}]
    out, info = D.live_events(evs, NOW, "reference")
    assert out is evs and info["recent_rows_dropped_age"] == 0


# ── D1 ───────────────────────────────────────────────────────────────────────
def _rows(n=5, date="2026-10-01"):
    return [{"venue": "home", "gf": 2, "ga": 1, "htGf": 1, "htGa": 0, "date": date} for _ in range(n)]


def _season_ev(ph, pa):
    return {"home": "A FC", "away": "B FC", "league": "Test League",
            "stats": {"standings": {"home": {"points": 7, "played": ph, "gf": 8, "ga": 4},
                                    "away": {"points": 4, "played": pa, "gf": 5, "ga": 6}},
                      "recentMatchDetails": {"home": _rows(), "away": _rows()},
                      "form": {"home": {"last5": "WWDLW", "w": 3, "d": 1},
                               "away": {"last5": "LDWLW", "w": 2, "d": 1}}}}


@pytest.mark.parametrize("ph,pa,applicable", [(5, 5, True), (4, 9, False), (9, 4, False), (0, 0, False)])
def test_d1_season_table_group_needs_both_teams_played_5(ph, pa, applicable):
    fams, why = SF.build_families(_season_ev(ph, pa), 1.4, NOW, season_min=D._profile_cfg("normative")["season_min"])
    assert (SF.SEASON in fams) is applicable and (SF.TABLE in fams) is applicable
    assert SF.RECENT in fams
    if not applicable:
        assert why[SF.SEASON] == "played < 5 or standings missing"


def test_d1_group_votes_without_season_table():
    # SeasonTable absent: Recent5 alone (1 group) can never be a tier; Recent5 + H2H can.
    assert D.group_votes(["Recent5"], ["Recent5"], []) == {"Recent5": "green"}
    lone = _cand(groups={"Recent5": "green"})
    assert not D.is_strong(lone) and not D.is_supported(lone) and not D.is_eligible(lone, _rec("e", []))
    pair = _cand(groups={"Recent5": "green", "H2H": "green"})
    assert D.is_strong(pair) and D.is_eligible(pair, _rec("e", []))


# ── D2 ───────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("groups,strong,supported", [
    ({"SeasonTable": "green", "Recent5": "green", "H2H": "neutral"}, False, True),
    ({"SeasonTable": "green", "Recent5": "green", "H2H": "neutral", "xG": "neutral"}, False, True),
    ({"Recent5": "green", "H2H": "green", "xG": "neutral"}, False, True),
    ({"SeasonTable": "green", "Recent5": "green", "H2H": "opposing"}, False, False),
    ({"SeasonTable": "green", "Recent5": "neutral", "H2H": "neutral"}, False, False),
    ({"SeasonTable": "green", "Recent5": "green", "H2H": "green"}, True, False),
    ({"SeasonTable": "green", "Recent5": "green"}, True, False),
])
def test_d2_supported_two_green_neutral_allowed(groups, strong, supported):
    c = _cand(groups=groups)
    assert D.is_strong(c) is strong and D.is_supported(c) is supported
    assert D.is_eligible(c, _rec("e", [])) is (strong or supported)


def test_d2_strong_ranks_before_supported_and_choose_names_the_tier():
    rec = _rec("e", [])
    sup = _cand("ou_o3", p_vote=0.76, fair=0.62, groups={"SeasonTable": "green", "Recent5": "green", "H2H": "neutral"})
    strong = _cand("ou_o25", p_vote=0.66, fair=0.62)
    assert D.rank_R(rec, strong, 1) < D.rank_R(rec, sup, 0)
    cfg = D._profile_cfg("normative")
    assert D.choose([sup, strong], cfg, rec["labels"], rec)["pick"] is strong
    ch = D.choose([sup], cfg, rec["labels"], rec)
    assert ch["pick"] is sup and ch["tier"] == "SUPPORTED"


def test_d2_family_level_supported_unchanged():
    # reference / family level: all applicable green still required
    c = dict(green=["Season", "Recent5"], applicable=["Season", "Recent5", "H2H"], opposing=[], share=2 / 3)
    assert not D._flags_supported(c)
    assert D._flags_supported(dict(c, applicable=["Season", "Recent5"], share=1.0))


# ── D3 ───────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("mid", ["ou_o25", "cor_t_o85"])
def test_d3_ev_gate_is_a_pick_test_goals_and_corners(mid):
    rec = _rec("e", [])
    ok = _cand(mid, c=0.56, ev_gate=0.0, ev_gate_applies=True)
    bad = _cand(mid, c=0.55, ev_gate=-0.001, ev_gate_applies=True)
    assert D.is_eligible(ok, rec) and not D.is_eligible(bad, rec)
    assert "EV" in D.why_rejected(bad, banker=False)
    # supported legs too
    sup_bad = dict(bad, groups={"SeasonTable": "green", "Recent5": "green", "H2H": "neutral"},
                   green_groups=["SeasonTable", "Recent5"], group_share=2 / 3)
    assert not D.is_supported(sup_bad) and not D.is_eligible(sup_bad, rec)


def test_d3_ev_gate_source_auto_is_p_vote_until_benter_is_fitted():
    live, ref = D._profile_cfg("normative"), D._profile_cfg("reference")
    big = P["benter"]["outcomes_min_n"]
    assert D.ev_gate_source_used(live, D.benter_params(None)) == "p_vote"
    fitted = D.benter_params({"benter": {"alpha": 0.9, "beta": 0.2, "n": big}})
    # §23.11 D2: fitted but unapproved -> p_vote; fitted + approved -> c; unfitted + approved -> p_vote
    assert fitted["source"] == "outcomes" and live["ev_gate_flip_approved"] is False
    assert D.ev_gate_source_used(live, fitted) == "p_vote"
    assert D.ev_gate_source_used(dict(live, ev_gate_flip_approved=True), fitted) == "c"
    assert D.ev_gate_source_used(dict(live, ev_gate_flip_approved=True), D.benter_params(None)) == "p_vote"
    assert D.ev_gate_source_used(live, D.benter_params({"benter": {"alpha": 0.9, "beta": 0.2, "n": big - 1}})) \
        == "p_vote"
    assert D.ev_gate_source_used(ref, None) is None


def test_d3_ev_pick_formula_and_gate_reads_it():
    c = _cand("ou_o2", odds=1.90, fair=0.48, p_vote=0.56, c=0.50, push=0.2)
    D._ev_pick(c, "p_vote")
    assert c["ev_gate_source"] == "p_vote"
    assert c["ev_pick"] == pytest.approx(0.56 * 0.8 * 1.90 + 0.2 - 1, abs=1e-15)
    D._ev_pick(c, "c")
    assert c["ev_pick"] == pytest.approx(0.50 * 0.8 * 1.90 + 0.2 - 1, abs=1e-15)
    rec = _rec("e", [])
    # EV on c negative but EV on p_vote positive: the p_vote source passes, the c source fails
    leg = _cand("ou_o25", odds=1.70, fair=0.56, p_vote=0.63, c=0.575, ev_gate=0.575 * 1.70 - 1,
                ev_gate_applies=True)
    D._ev_pick(leg, "p_vote")
    assert leg["ev_gate"] < 0 <= leg["ev_pick"] and D.is_eligible(leg, rec)
    D._ev_pick(leg, "c")
    assert leg["ev_pick"] < 0 and not D.is_eligible(leg, rec) and "EV" in D.why_rejected(leg, banker=False)
    D._ev_pick(leg, None)                                  # no source: nothing stamped / changed
    assert leg["ev_gate_source"] == "c"


def test_d3_choose_closest_names_ev():
    rec = _rec("e", [])
    bad = _cand("ou_o25", c=0.55, ev_gate=-0.02, ev_gate_applies=True)
    ch = D.choose([bad], D._profile_cfg("normative"), rec["labels"], rec)
    assert ch["pick"] is None and ch["reason"] == "NO_MARKET_PASSES"
    assert ch["closest"]["why_rejected"] == ["EV"]


def test_d3_audit_ev_rederivation():
    b = dict(alpha=0.5, beta=0.5)
    p, f, odds = 0.70, 0.60, 1.60
    c = D.benter_c(p, f, 0.5, 0.5)
    evg = c * odds - 1
    pk = dict(p=p, fair=f, push=0, c=c, ev_gate=evg, ev_gate_applies=True, book_as=dict(odds=odds))
    assert evg >= 0 and not DA._ev_fails(pk, b)
    lo = dict(pk, book_as=dict(odds=1.50))
    lo["ev_gate"] = c * 1.50 - 1
    assert lo["ev_gate"] < 0 and DA._ev_fails(lo, b)
    assert not DA._ev_fails(dict(lo, ev_gate_applies=False), b)
    # push-aware formula c(1-Q)odds + Q - 1
    q = dict(pk, push=0.2, ev_gate=c * 0.8 * odds + 0.2 - 1)
    assert not DA._ev_fails(dict(q, ev_gate_applies=False), b)
    # ev_pick on its stated source: p_vote passes where c fails; a wrong value fails
    pv = dict(lo, p_vote=0.70, ev_gate_source="p_vote", ev_pick=0.70 * 1.50 - 1)
    assert pv["ev_pick"] >= 0 and not DA._ev_fails(pv, b)
    assert DA._ev_fails(dict(pv, ev_pick=0.0), b)
    assert DA._ev_fails(dict(pv, ev_gate_source="c", ev_pick=lo["ev_gate"]), b)          # c source < 0
    assert DA._ev_fails(dict(pv, ev_gate_source=None), b)


# ── D4 ───────────────────────────────────────────────────────────────────────
def _d(days):
    return (NOW - timedelta(days=days)).strftime("%d/%m/%y")


def test_d4_age_boundary_and_undated():
    rows = [{"gf": 1, "ga": 0, "date": _d(1)}, {"gf": 1, "ga": 0, "date": _d(120)},
            {"gf": 1, "ga": 0, "date": _d(121)}, {"gf": 1, "ga": 0}, {"gf": 1, "ga": 0, "date": "junk"}]
    ev = {"stats": {"recentMatchDetails": {"home": rows, "away": []}}}
    ev2, dropped, undated = SF.drop_stale_recent(ev, NOW, 120)
    kept = ev2["stats"]["recentMatchDetails"]["home"]
    assert dropped == 1 and undated == 2 and len(kept) == 4
    assert _d(121) not in [r.get("date") for r in kept] and _d(120) in [r.get("date") for r in kept]
    assert ev["stats"]["recentMatchDetails"]["home"] is rows and len(rows) == 5          # input untouched
    assert SF.row_date({"date": "2026-06-11"}) == SF.row_date({"date": "11/06/26"})


def test_d4_stale_rows_removed_before_the_last5_cut():
    fresh = [{"venue": "home", "gf": 3, "ga": 0, "date": _d(d)} for d in (3, 10, 17)]
    stale = [{"venue": "home", "gf": 0, "ga": 0, "date": _d(d)} for d in (200, 210)]
    later = [{"venue": "home", "gf": 3, "ga": 0, "date": _d(d)} for d in (24, 31)]
    ev = {"stats": {"recentMatchDetails": {"home": fresh + stale + later, "away": fresh + later}}}
    out, info = D.live_events([ev], NOW, "normative")
    win = SF.recent_rows(out[0], "home")
    assert len(win) == 5 and all(r["gf"] == 3 for r in win)
    assert info == dict(recent_rows_dropped_age=2, recent_undated=0, fixtures_with_stale_rows=1)


#: Every flagged (listed, stats-profile) pair of the 2026-10-15 sidecar (12) + the 2026-10-14 ones;
#: True = a REAL mismatch (level marker on one side only, or no overlap).
ENTITY_PAIRS_1015 = [
    ("Hapoel Be`er Sheva FC", "Be`er Sheva", False),
    ("Ferencvarosi Budapest", "Ferencvarosi", False),
    ("Jagiellonia Bialystok", "Jagiellonia", False),
    ("FK Borac Banja Luka", "Banja Luka", False),
    ("SK Brann", "Brann", False),
    ("FC Torpedo Belaz Zhodino", "Belaz Zhodino", False),
    ("San Lorenzo de Almagro Res.", "S. L. de Almagro R.", False),
    ("Racing Club Reserve", "Racing Club Avellaneda", True),
    ("CA Belgrano", "Belgrano", False),
    ("Tartu JK Tammeka U21", "Tartu Tammeka", True),
    ("FK Berane", "Berane", False),
    ("FK Jedinstvo Bijelo Polje", "FK Jedinstvo", False),
]
ENTITY_PAIRS_1014 = [
    ("Como 1907 U20", "Como 1907", True), ("New York Red Bulls", "New York", False),
    ("Odds BK", "Odd", False), ("Atalanta BC U23", "Atalanta", True),
    ("Dinamo Moscow Res.", "Dinamo Moscow R.", False), ("Crystal Palace U21", "Crystal Palace", True),
    ("POFC Botev Vratsa", "Vratsa", False),
]


@pytest.mark.parametrize("listed,profile,real", ENTITY_PAIRS_1015 + ENTITY_PAIRS_1014)
def test_d4_real_entity_mismatch_pairs(listed, profile, real):
    assert SF.real_entity_mismatch(listed, profile) is real


def test_d4_real_entity_mismatch_rules():
    assert SF.real_entity_mismatch("Arsenal", "Chelsea")                       # no shared token
    assert SF.real_entity_mismatch("Arsenal Women", "Arsenal")                 # women marker one side
    assert not SF.real_entity_mismatch("Arsenal Ladies", "Arsenal Women")      # both women
    assert SF.real_entity_mismatch("Ajax U-19", "Ajax")                        # U-nn spelled with a dash
    # "Juniors" is a club name, not a youth marker; a leading "R." is an initial, not a reserve marker
    assert not SF.real_entity_mismatch("CD Independiente Juniors", "Independiente")
    assert SF.entity_level("Boca Juniors") == frozenset()
    assert not SF.real_entity_mismatch("R. Charleroi", "Royal Charleroi SC")
    assert SF.entity_level("R. Charleroi") == frozenset() and SF.entity_level("Dinamo Moscow R.") == {"reserve"}
    assert SF.real_entity_mismatch("R. Charleroi", "Charleroi R.")              # trailing R. = reserves
    assert not SF.real_entity_mismatch("Ajax", None) and not SF.real_entity_mismatch(None, "Ajax")
    assert not SF.real_entity_mismatch("Atlético Madrid", "Atletico Madrid")   # accents


def test_d4_entity_mismatch_fixture_predicate():
    def ev(listed, prof, sides=("away",), flag=True):
        return {"home": "Home FC", "away": listed,
                "stats": {"entityMismatch": flag, "entityMismatchSides": list(sides),
                          "teamProfiles": {"home": {"name": "Home"}, "away": {"name": prof}}}}
    assert D._entity_mismatch(ev("Racing Club Reserve", "Racing Club Avellaneda"))
    assert not D._entity_mismatch(ev("SK Brann", "Brann"))
    assert not D._entity_mismatch(ev("Racing Club Reserve", "Racing Club Avellaneda", flag=False))
    assert D._entity_mismatch(ev("Racing Club Reserve", "Racing Club Avellaneda", sides=()))   # both sides read
    assert D._entity_mismatch(ev("SK Brann", "Brann"), rule="any")             # other rule: any flag blocks
    assert not D._entity_mismatch({})


# ── one replay over the frozen 2026-10-09 sidecar (three edited events) ─────
def _events():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


def _analysable(events):
    """Event ids that reach the analysed set live (kickoff open, no mismatch, Recent5 after D4)."""
    cut = NOW + timedelta(minutes=P["kickoff"]["analysis_min_minutes"])
    live, _ = D.live_events(events, NOW, "normative")
    out = []
    for e in live:
        ko = D._parse_utc(e.get("kickoff_utc"))
        if ko and ko > cut and not D._entity_mismatch(e) and SF.fam_recent(e, 1.4) is not None:
            out.append(str(e["eventId"]))
    return out


@pytest.fixture(scope="module")
def replay():
    events = copy.deepcopy(_events())
    ids = _analysable(events)
    a, b, c, d = ids[0], ids[1], ids[2], ids[3]
    by = {str(e["eventId"]): e for e in events}
    by[a]["stats"]["standings"] = {}                              # D1: no table -> analysed anyway
    by[b]["stats"]["entityMismatch"] = True                       # D4: a REAL wrong-team flag
    by[b]["stats"]["entityMismatchSides"] = ["away"]
    by[b]["stats"]["teamProfiles"] = {"away": {"name": by[b]["away"] + " Women"}}
    by[d]["stats"]["entityMismatch"] = True                       # D4: a cosmetic flag (affix only)
    by[d]["stats"]["entityMismatchSides"] = ["home"]
    by[d]["stats"]["teamProfiles"] = {"home": {"name": "FC " + by[d]["home"]}}
    for side in ("home", "away"):                                 # D4: every recent row stale
        for r in by[c]["stats"]["recentMatchDetails"][side]:
            r["date"] = "01/01/25"
    res = D.run_method(events, NOW, profile="normative", method_state=None, date=DATE)
    return res, events, (a, b, c, d)


def test_replay_d1_d4_records_and_census(replay):
    res, events, (a, b, c, d) = replay
    by = {r["eventId"]: r for r in res["records"]}
    assert (by[d].get("no_bet") or {}).get("reason") not in ("DATA_ENTITY_MISMATCH", "INSUFFICIENT_DATA")
    cen = res["census"]
    assert by[a]["no_bet"] is None or by[a]["no_bet"]["reason"] not in ("INSUFFICIENT_DATA", "BETTING_CLOSED")
    assert by[a].get("season_applicable") is False
    assert not by[a]["families"]["Season"]["applicable"]
    assert by[b]["no_bet"]["reason"] == "DATA_ENTITY_MISMATCH" and "away" in by[b]["no_bet"]["detail"]
    assert by[c]["no_bet"]["reason"] == "INSUFFICIENT_DATA" and "older than 120 days" in by[c]["no_bet"]["detail"]
    # INSUFFICIENT_DATA is now only a Recent5 failure
    for r in res["records"]:
        if (r.get("no_bet") or {}).get("reason") == "INSUFFICIENT_DATA":
            assert r["no_bet"]["detail"].startswith("Recent5")
    hyg = cen["data_hygiene"]
    assert cen["DATA_ENTITY_MISMATCH"] == sum(1 for r in res["records"]
                                              if (r.get("no_bet") or {}).get("reason") == "DATA_ENTITY_MISMATCH")
    assert hyg["entity_mismatch_blocked"] == cen["DATA_ENTITY_MISMATCH"] >= 1
    assert hyg["recent_rows_dropped_age"] >= 10 and hyg["recent5_lost_by_age"] >= 1
    assert cen["season_not_applicable"] >= 1
    assert cen["events"] == (cen["BETTING_CLOSED"] + cen["INSUFFICIENT_DATA"] + cen["DATA_ENTITY_MISMATCH"]
                             + cen["analysed"])
    assert res["method"]["season_required"] is False and res["method"]["recent_max_age_days"] == 120


def test_replay_d3_every_shipped_leg_clears_ev_on_c(replay):
    res, events, _ = replay
    ev_min = P["gates"]["ev_min"]
    by = {r["eventId"]: r for r in res["records"]}
    for r in res["records"]:
        if r["pick"]:
            assert r["pick"]["ev_gate_applies"] is True and r["pick"]["ev_pick"] >= ev_min
            assert r["pick"]["ev_gate_source"] == "p_vote"          # auto, no fitted Benter state
    assert res["census"]["ev_gate_source_used"] == res["method"]["ev_gate_source_used"] == "p_vote"
    # §23.14a: the census says why (no fitted Benter state in this replay).
    assert res["census"]["ev_gate_source_reasons"] == res["method"]["ev_gate_source_reasons"]
    assert any("not fitted" in r for r in res["census"]["ev_gate_source_reasons"])
    for legs in res["slips"].values():
        for leg in legs:
            assert by[leg["eventId"]]["pick"] is not None
    # census: EV-gate kills counted, headline code is EV
    assert res["census"]["ev_gate_killed_fixtures"] >= 1
    assert "EV_NEGATIVE" not in res["census"]["closest_headline"]
    # the self-audit agrees with the selector (no AUDIT_FAIL on a clean run)
    live, _ = D.live_events(events, NOW, "normative")
    aud = DA.audit_method(copy.deepcopy(res), live, "normative")
    assert aud["failed"] == []


@pytest.fixture(scope="module")
def noev():
    """Diagnostic run with the D3 switch off (the frozen 10-09 slate has picks only then)."""
    D._BENTER["ev_gate_picks"] = False
    try:
        return D.run_method(_events(), NOW, profile="normative", method_state=None, date=DATE)
    finally:
        D._BENTER["ev_gate_picks"] = True


def test_d3_gate_kills_only_negative_ev_legs(replay, noev):
    """Switch off (diagnostic): some picks have EV < ev_min on the gate source; switch on: none do,
    and no live pick is a (fixture, market) the switch-off run shipped with a negative gate EV."""
    picks = [r for r in noev["records"] if r["pick"]]
    assert picks
    neg = {(r["eventId"], r["pick"]["type_key"]) for r in picks if r["pick"]["ev_pick"] < P["gates"]["ev_min"]}
    live = {(r["eventId"], r["pick"]["type_key"]) for r in replay[0]["records"] if r["pick"]}
    assert neg and not (neg & live)


def test_audit_fails_a_pick_on_an_entity_mismatch_fixture(noev):
    live, _ = D.live_events(_events(), NOW, "normative")
    assert DA.audit_method(copy.deepcopy(noev), live, "normative")["failed"] == []
    res = copy.deepcopy(noev)
    eid = next(r["eventId"] for r in res["records"] if r["pick"])
    flagged = [dict(e, stats={**(e.get("stats") or {}), "entityMismatch": True, "entityMismatchSides": ["home"],
                              "teamProfiles": {"home": {"name": str(e.get("home")) + " U19"}}})
               if str(e["eventId"]) == eid else e
               for e in live]
    aud = DA.audit_method(res, flagged, "normative")
    assert [f["eventId"] for f in aud["failed"]] == [eid]
    assert "DATA_ENTITY_MISMATCH" in aud["failed"][0]["checks"]
    rec = next(r for r in res["records"] if r["eventId"] == eid)
    assert rec["no_bet"]["reason"] == "AUDIT_FAIL(DATA_ENTITY_MISMATCH)"
