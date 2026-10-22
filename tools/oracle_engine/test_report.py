"""[2026-10-04 P5] Tests for report.py -- the slate-level report keys.

Plain English: checks that the paperwork the Python engine writes (verdict
table, veto tallies, fixture cards, data gaps) matches what the TS engine writes
for the same input, never invents a number, validates against the shared
contract, and is byte-for-byte repeatable.
"""

from __future__ import annotations

import copy
import json

import pytest

from tools.oracle_engine import contract, evidence, report
from tools.oracle_engine.test_slate_contract import _valid_slate


# ── R10: the shipped board is checked against the contract table ────────────
def test_contract_safe_rows_drops_unknown_types_and_banned_unders():
    rows = [{"marketType": "corners_over_9_5"},
            {"marketType": "cards_under_3_5"},
            {"marketType": "under35"},          # B12 exception: still ships
            {"marketType": "corners_hcp_minus05"}]
    kept, dropped = report._contract_safe_rows(rows)
    assert [r["marketType"] for r in kept] == ["corners_over_9_5", "under35"]
    assert [r["marketType"] for r in dropped] == ["cards_under_3_5", "corners_hcp_minus05"]


def test_contract_safe_rows_drops_a_row_with_no_type():
    # A type-less row cannot be named by the contract either, so it goes; the
    # schema would refuse it anyway, and this guard must not disagree with it.
    kept, dropped = report._contract_safe_rows([{"marketType": ""}])
    assert kept == [] and len(dropped) == 1


def _row(i: int = 0, **kw) -> dict:
    base = dict(_valid_slate()["top39"][0])
    base.update(
        {
            "home": f"H{i}",
            "away": f"A{i}",
            "eventId": f"ev{i}",
            "dqs": 80,
            "overallScore": 90.0,
            "classification": "STRONGLY Recommended",
            "rationale": f"because {i}",
        }
    )
    base.update(kw)
    return base


def _fx(i: int = 0, **kw) -> dict:
    base = {
        "eventId": f"ev{i}",
        "home": f"H{i}",
        "away": f"A{i}",
        "league": "1st Division",
        "tier": 2,
        "status": "ANALYZED",
        "vetoedBy": [],
        "candidates": [_row(i)],
        "catalogue": {"over25": 1.29},
        "stats": {
            "xg": {"home": 1.4, "away": 1.1},
            "form": {"home": {"last5": "WWDLW"}, "away": {"last5": "LDLWW"}},
            "h2h": {"total": 6},
            "goals": {"home": {"avg_scored": 1.5}},
        },
        "venueSplitUsed": True,
        "newsIntel": {"home": [{"source": "x", "summary": "s", "polarity": "neg"}], "away": []},
    }
    base.update(kw)
    return base


def _result() -> dict:
    sel = [_row(0), _row(1, overallScore=70.0, classification="Viable / Conservative", dqs=40)]
    return {
        "selected": sel,
        "candidates": sel + [_row(1)],  # duplicate home|away|market
        "fixtures": [
            _fx(0, vetoedBy=["under-ban: x", "below min-edge 2pp"]),
            _fx(1, stats={}, venueSplitUsed=None, newsIntel={}, vetoedBy=["below min-edge 3pp"]),
        ],
    }


def _assemble(result: dict) -> dict:
    return report.assemble_slate(
        result,
        schema_version=contract.contract_version(),
        date="2026-10-02",
        now_utc="2026-10-02T08:57:00Z",
        inputs_hash="abc123",
    )


# ── contract ────────────────────────────────────────────────────────────────
def test_assembled_slate_validates_against_the_contract():
    contract.validate_slate(_assemble(_result()))


def test_no_bet_slate_validates_and_states_its_cause():
    slate = _assemble({"selected": [], "candidates": [], "fixtures": [_fx(0)]})
    assert slate["noBet"] is True and slate["noBetCause"]
    contract.validate_slate(slate)


def test_zero_fixtures_validates():
    contract.validate_slate(_assemble({}))


def test_shadow_fields_are_stamped_on_rows_and_valid():
    res = _result()
    res["fixtures"][0]["finishingShadow"] = {"flag": True, "gap": 0.3}
    slate = _assemble(res)
    r0, r1 = slate["selectedTop39"]
    assert r0["finishingShadow"] == {"flag": True, "gap": 0.3}
    assert r0["refereeShadow"] is None and r1["finishingShadow"] is None  # None = not computed
    assert "finishingShadow" not in res["selected"][0]  # input rows are copied, not mutated
    contract.validate_slate(slate)


# ── determinism ─────────────────────────────────────────────────────────────
def test_same_input_twice_is_byte_identical():
    a = json.dumps(_assemble(_result()), sort_keys=True)
    b = json.dumps(_assemble(copy.deepcopy(_result())), sort_keys=True)
    assert a == b


def test_build_report_does_not_mutate_its_input():
    res = _result()
    before = copy.deepcopy(res)
    report.build_report(res)
    assert res == before


# ── verdict table / summary ─────────────────────────────────────────────────
def test_verdict_table_shape_and_cap_of_five():
    rows = [_row(i, modelProb=0.825, edge=0.05) for i in range(7)]
    vt = report.build_verdict_table(rows)
    assert [r["rank"] for r in vt] == [1, 2, 3, 4, 5]
    assert vt[0] == {
        "rank": 1,
        "market": "H0 v A0 | Over 2.5 Goals",
        "probabilityScore": "82.5%",
        "classification": "STRONGLY Recommended",
        "modelMarketDiff": pytest.approx(5.0),
        "why": "because 0",
    }


def test_verdict_table_rounds_half_up_like_js_tofixed():
    # 12.25 is exactly representable: JS toFixed(1) -> "12.3"; Python format -> "12.2".
    vt = report.build_verdict_table([_row(modelProb=0.1225)])
    assert vt[0]["probabilityScore"] == "12.3%"


@pytest.mark.parametrize(
    "score,expected", [(85.01, "High"), (85.0, "Medium"), (60.01, "Medium"), (60.0, "Low"), (10, "Low")]
)
def test_verdict_confidence_reads_top_row_overall_score(score, expected):
    s = report.build_verdict_summary([_row(overallScore=score)])
    assert s["confidence"] == expected


def test_verdict_summary_missing_score_reads_low_not_crash():
    row = _row()
    del row["overallScore"]
    assert report.build_verdict_summary([row])["confidence"] == "Low"


def test_verdict_summary_risk_and_empty_board():
    s = report.build_verdict_summary([_row(0), _row(1, dqs=42), _row(2, dqs=45.5)])
    assert s["biggestRisk"] == "Low data quality (min DQS 42)"
    assert s["bestSupported"] == s["userSelected"] == "H0 v A0 | Over 2.5 Goals"
    ok = report.build_verdict_summary([_row(0)])
    assert ok["biggestRisk"] == "Model-market divergence (G1 proximity)"
    empty = report.build_verdict_summary([])
    assert empty == {
        "bestSupported": "N/A",
        "userSelected": "N/A",
        "biggestRisk": "No qualifying candidates",
        "confidence": "Low",
    }


# ── gap manifest ────────────────────────────────────────────────────────────
def test_gap_manifest_lists_only_fixtures_with_gaps():
    gm = report.build_gap_manifest(_result()["fixtures"])
    # fixture 0 lacks nothing except... it has xg, form, h2h, venue, news -> absent from manifest
    assert gm == [
        {
            "key": "ev1",
            "fixture": "H1 v A1",
            "missing": ["xg", "form", "h2h", "venueSplit", "newsIntel"],
        }
    ]


def test_gap_manifest_skips_ineligible_fixtures_and_falls_back_to_name_key():
    fx = _fx(0, eligible=False, stats={})
    assert report.build_gap_manifest([fx]) == []
    fx2 = {"home": "A", "away": "B"}
    assert report.build_gap_manifest([fx2])[0]["key"] == "A-B"


def test_gap_manifest_venue_split_false_is_present_not_missing():
    # [2026-10-13 venueSplit fix] A real False (lambda ran on season-overall
    # rates) is a computed answer, not an absence — only None reads missing.
    fx = _fx(0, venueSplitUsed=False)
    assert report.build_gap_manifest([fx]) == []
    fx_none = _fx(0, venueSplitUsed=None)
    assert "venueSplit" in report.build_gap_manifest([fx_none])[0]["missing"]


# ── censuses ────────────────────────────────────────────────────────────────
def test_veto_census_categories_samples_and_other():
    fixtures = [
        {"home": "a", "away": "b", "vetoedBy": ["under-ban x", "below min-edge 1", "below min-edge 1", "weird"]},
        {"home": "c", "away": "d", "vetoedBy": ["below min-edge 2", "below min-edge 3", "below min-edge 4"]},
    ]
    vc = report.build_veto_census(fixtures)
    assert vc["total"] == 7
    assert vc["byCategory"] == {"under-ban (owner rule)": 1, "min-edge bar": 5, "other": 1}
    # samples: bounded to 3, deduped, in first-seen order
    assert vc["samples"]["min-edge bar"] == ["below min-edge 1", "below min-edge 2", "below min-edge 3"]


def test_candidate_census_reconciles():
    res = _result()
    rep = report.build_report(res)
    cc = rep["candidateCensus"]
    assert cc["enumerated"] == rep["vetoCensus"]["total"] + cc["pricedEligible"]
    assert cc["enumerated"] >= cc["pricedEligible"] >= cc["viableDeduped"] >= cc["shipped"]
    assert (cc["pricedEligible"], cc["viableDeduped"], cc["shipped"]) == (3, 2, 2)


def test_null_map_row_and_census():
    full = _fx(0, stats={f: {"x": 1} for f in report.NULL_MAP_FIELDS})
    thin = _fx(1, stats={"xg": {}, "goals": {"home": {"avg_scored": 1.2}}, "recentMatches": [1], "cards": {"y": 2}})
    r_full, r_thin = report.build_null_map_row(full), report.build_null_map_row(thin)
    assert r_full["missing"] == [] and r_full["coverageShare"] == 1.0
    # empty {} is NOT present; typed aliases (recentMatches/cards) DO count
    assert "xg" in r_thin["missing"] and "recentMatchDetails" not in r_thin["missing"]
    assert "disciplinary" not in r_thin["missing"] and r_thin["noGoalsSource"] is False
    bare = report.build_null_map_row(_fx(2, stats={}))
    assert bare["noGoalsSource"] is True and bare["presentCount"] == 0
    census = report.build_null_map_census([r_full, r_thin, bare])
    assert census["fixturesAudited"] == 3 and census["noGoalsSource"] == ["ev2"]
    assert census["missingByField"]["xg"] == 2
    assert [r["key"] for r in census["fixtures"]] == ["ev2", "ev1"]  # thinnest first; full omitted
    assert report.build_null_map_census([r_full], mode="off") is None


def test_price_integrity_census_match_mismatch_unmirrored():
    ok = _fx(0, candidates=[_row(0, bookOdds=1.29)], catalogue={"over25": 1.29})
    bad = _fx(1, candidates=[_row(1, bookOdds=1.60)], catalogue={"over25": 1.29})  # ~14.6pp apart
    gap = _fx(2, candidates=[_row(2, bookOdds="1.5")], catalogue={})
    pic = report.build_price_integrity_census([ok, bad, gap])
    assert (pic["matched"], pic["mismatched"], pic["unmirrored"]) == (1, 1, 1)
    assert pic["fixturesChecked"] == 3 and pic["candidateLegsChecked"] == 3
    assert pic["fixedKeyLegsChecked"] == 0 and pic["candidateCoverageAbsent"] is False
    assert pic["mismatchByMarketType"] == {"over25": 1}
    assert pic["quarantined"] == []  # shadow: reports, never quarantines
    assert [f["key"] for f in pic["fixtures"]][0] == "ev1"  # worst first
    on = report.build_price_integrity_census([ok, bad], mode="on")
    assert on["quarantined"] == ["ev1"]
    assert report.build_price_integrity_census([ok], mode="off") is None


def test_price_integrity_flags_when_no_candidate_has_a_catalogue_twin():
    pic = report.build_price_integrity_census([_fx(0, catalogue={})])
    assert pic["candidateCoverageAbsent"] is True and pic["matched"] == 0


def test_board_policy_census_counts():
    sel = [_row(0, track="value"), _row(1, track="banker", marketType="ah_away_plus05", market="AH Away +0.5")]
    cen = report.build_board_policy_census(
        sel, sel, ceiling=39, dropped=[{"key": "k", "fixture": "f", "league": "l", "market": "m", "reason": "fixture_cap"}]
    )
    assert cen["boarded"] == 2 and cen["byTier"] == {"value": 1, "banker": 1}
    assert cen["goalsShare"] == 0.5 and cen["droppedByReason"] == {"fixture_cap": 1}


def test_tail_guarded_rows_counts_the_board_not_the_pool():
    res = _result()
    res["selected"][0]["tailGuard"] = {"reason": "x"}
    assert report.build_report(res)["tailGuardedRows"] == 1


def test_off_modes_omit_their_keys():
    rep = report.build_report({**_result(), "nullMapMode": "off", "priceIntegrityMode": "off"})
    assert "nullMapCensus" not in rep and "priceIntegrityCensus" not in rep


# ── fixture reports ─────────────────────────────────────────────────────────
def test_absolute_selection_slots_and_verdict():
    cands = [
        _row(0, market="Over 2.5", marketType="over25", ev=0.06, bookOdds=1.9, modelProb=0.6),
        _row(0, market="Over 1.5", marketType="over15", ev=0.04, bookOdds=1.3, modelProb=0.8),
        _row(0, market="Home -0.5", marketType="ah_home_minus05", ev=0.05, bookOdds=1.8, modelProb=0.55),
        _row(0, market="BTTS Yes", marketType="btts_yes", ev=-0.02, bookOdds=1.7, modelProb=0.7),
        _row(0, market="Away +1.5", marketType="ah_away_plus15", ev=0.2, bookOdds=1.2, modelProb=0.9, gatePass=False),
    ]
    ab = report.build_absolute_selection(cands)
    assert ab["bestBet"]["market"] == "Over 2.5"
    # alternative must differ in market AND family from the best bet -> the AH row
    assert ab["bestAlternative"]["market"] == "Home -0.5"
    assert ab["bestAsianHandicap"]["market"] == "Home -0.5"
    assert ab["bestAsianTotal"]["market"] == "Over 2.5"
    # avoid = highest modelProb among non-qualifying (gate-failed 0.9 beats -EV 0.7)
    assert ab["avoid"]["market"] == "Away +1.5"
    assert ab["verdict"] == "BEST BET: Over 2.5 @ 1.90 (EV +6.0%)." and ab["noBet"] is False
    assert set(ab["bestBet"]) == {"market", "odds", "ev", "modelProb", "family", "reason"}


def test_absolute_selection_no_bet_when_nothing_qualifies():
    ab = report.build_absolute_selection([_row(0, ev=-0.1)])
    assert ab["noBet"] is True and ab["bestBet"] is None and ab["verdict"].startswith("NO BET")


def test_elite_cup_ah_floor_drops_small_lines():
    cands = [_row(0, market="Home -0.5", marketType="ah_home_minus05", ev=0.05)]
    assert report.build_absolute_selection(cands)["bestAsianHandicap"] is not None
    assert report.build_absolute_selection(cands, elite_cup=True)["bestAsianHandicap"] is None


def test_green_flags_carry_dir_and_tally_votes():
    ev = {
        "xg": {"home": {"xgf": 2.0, "xga": 0.8, "src": "fotmob"}, "away": {"xgf": 0.8, "xga": 1.8, "src": "fotmob"}},
        "stats": {},
    }
    tally = evidence.score_candidate(ev, evidence.result_claim("home"))
    fx = _fx(
        0,
        tally=tally,
        dqs=77,
        regime="home-dominant",
        greenFlags=[
            {"kind": "regime", "label": "Home-dominant", "basis": "model", "strength": "signal", "dir": "home"},
            {"kind": "stats", "label": "odd", "basis": "stats", "strength": "data", "dir": "bogus"},
            {"kind": "xg", "label": "Real xG", "basis": "xg", "strength": "data"},
        ],
    )
    # The card's candidate passes its gates, so it is the recommended leg.
    fx["candidates"] = [{**fx["candidates"][0], "gatePass": True}]
    gf = report.build_green_flags(fx)
    assert [f["dir"] for f in gf["flags"][:3]] == ["home", "neutral", "neutral"]
    tally_flags = [f for f in gf["flags"] if f["kind"] == "tally"]
    assert tally_flags and all(f["dir"] == "home" for f in tally_flags)  # xG block votes for home
    assert gf["flagCount"] == len(gf["flags"]) and gf["dqs"] == 77 and gf["regime"] == "home-dominant"
    assert gf["recommended"] == "Over 2.5 Goals @ 1.29"
    # greenFlagScore: data 1.0 each, signal 0.5 each, /6, capped at 1
    assert gf["greenFlagScore"] == report.green_flag_score_of(gf)
    assert report.green_flag_score_of({"flags": [{"strength": "data"}] * 9}) == 1.0
    assert report.green_flag_score_of({"flags": [{"strength": "signal"}, {"strength": "?"}]}) == pytest.approx(0.5 / 6)


def test_recommended_is_the_best_gate_passing_leg_never_cands_zero():
    """R9: `cands[0]` is rank order INCLUDING gated rows. A card that shows a
    gated "Over 4.0 @ 3.90" while the board ships another leg is the defect."""
    gated = {
        "market": "Over 4.0 Goals", "marketType": "over40", "bookOdds": 3.90,
        "ev": 0.30, "modelProb": 0.30, "gatePass": False,
    }
    passing = {
        "market": "Over 2.5 Goals", "marketType": "over25", "bookOdds": 1.29,
        "ev": 0.03, "modelProb": 0.78, "gatePass": True,
    }
    fx = _fx(0, candidates=[gated, passing])
    gf = report.build_green_flags(fx)
    assert gf["recommended"] == "Over 2.5 Goals @ 1.29"
    # ...and with NOTHING passing, the card says NO BET rather than a gated leg.
    gf2 = report.build_green_flags(_fx(0, candidates=[gated]))
    assert gf2["recommended"] == "NO BET"


def test_strength_is_the_tally_score_never_a_constant_zero():
    """R10: `overallScore` is never set by the Python candidates, so strength
    read 0 on every fixture. It is the tally's own C-minus-X score now."""
    tally = {"claim": {"side": "home"}, "c": 4, "x": 1, "greenFlagScore": 3, "blocks": []}
    gf = report.build_green_flags(_fx(0, tally=tally, candidates=[]))
    assert gf["strength"] == 3
    gf2 = report.build_green_flags(_fx(0, tally={}, candidates=[]))
    assert gf2["strength"] == 0


def test_display_name_disambiguates_only_on_collision():
    """R13: senior and U21 'Montenegro v Armenia' on one slate."""
    senior = {"eventId": "sr:1", "home": "Montenegro", "away": "Armenia",
              "league": "Nations League", "kickoffUtc": "2026-10-05T18:00:00Z"}
    u21 = {"eventId": "sr:2", "home": "Montenegro", "away": "Armenia",
           "league": "U21 EURO qual.", "kickoffUtc": "2026-10-05T14:30:00Z"}
    assert report.display_name(senior, all_fixtures=[senior, u21]) != \
        report.display_name(u21, all_fixtures=[senior, u21])
    assert "14:30Z" in report.display_name(u21, all_fixtures=[senior, u21])
    # No collision: byte-identical plain name.
    solo = {"eventId": "sr:3", "home": "France", "away": "Belgium"}
    assert report.display_name(solo, all_fixtures=[solo]) == "France v Belgium"


def test_against_votes_are_tagged_against():
    ev = {
        "xg": {"home": {"xgf": 0.6, "xga": 2.0, "src": "fotmob"}, "away": {"xgf": 2.0, "xga": 0.6, "src": "fotmob"}},
        "stats": {},
    }
    tally = evidence.score_candidate(ev, evidence.result_claim("home"))
    gf = report.build_green_flags(_fx(0, tally=tally))
    assert any(f["dir"] == "against:home" for f in gf["flags"] if f["kind"] == "tally")


def test_unanalyzed_fixture_card_is_empty_not_invented():
    card = report.build_fixture_reports([_fx(0, status="SKIPPED")])[0]
    assert card["greenFlags"]["flagCount"] == 0 and card["greenFlags"]["regime"] == "unknown"
    assert card["absoluteSelection"]["verdict"] == "NO BET — fixture not analyzed."
    assert "panel" not in card and card["h2hRecord"] is None


def test_fixture_card_shape_and_analyst_placeholder():
    fx = _fx(
        0,
        vetoedBy=["protocol VL-1 x", "a", "b", "c", "d", "e", "f"],
        methodVerdict={"tag": "GOALS-RICH", "pick": "Over 2.5", "confidence": 0.625, "environment": 3.1, "strengthEdge": 0.4},
        qc=[{"check": "c", "ok": True, "evidence": "e"}],
    )
    card = report.build_fixture_reports([fx])[0]
    assert card["analystVerdict"] is None  # analyst.py (P7) fills it; contract: KEEP/DOWNGRADE/VETO only
    assert card["suppressions"] == ["protocol VL-1 x"] and len(card["topVetoes"]) == 5
    assert card["h2hRecord"] == "GOALS-RICH: Over 2.5 (conf 63%, env 3.10)"
    assert card["qc"] == fx["qc"] and "consensusExam" not in card  # passthrough only when supplied
    assert card["newsIntel"]["home"][0] == {"source": "x", "date": "", "summary": "s", "polarity": "neg"}
    assert card["clvNote"] == report.CLV_HONESTY_NOTE and card["key"] == "ev0"


def test_method_verdict_accepts_the_port_dataclass():
    from tools.oracle_engine.manual_method_layer import ManualMethodVerdict

    mv = ManualMethodVerdict(tag="LEAN", pick="Home", confidence=0.5, strength_edge=0.2, environment=2.0, h2h_overs_rate=None)
    card = report.build_fixture_reports([_fx(0, methodVerdict=mv)])[0]
    assert card["methodVerdict"] == {
        "tag": "LEAN", "pick": "Home", "confidence": 0.5, "strengthEdge": 0.2, "environment": 2.0, "h2hOversRate": None,
    }


def test_panel_is_none_without_a_model_and_devigged_with_one():
    assert report.build_panel(_fx(0)) is None
    fx = _fx(
        0,
        model={"pHome": 0.5, "pDraw": 0.27, "pAway": 0.23, "pBttsYes": 0.55, "pOver": {"1.5": 0.8, "2.5": 0.55, "3.5": 0.3, "4.5": 0.12}},
        odds={"1x2": {"home": 2.0, "draw": 3.6, "away": 4.2}, "btts": {"yes": 1.8, "no": 2.0}},
    )
    p = report.build_panel(fx)
    home = p["result1x2"][0]
    assert home["modelPct"] == 50.0
    assert 0 < home["marketPct"] < 50.0  # de-vigged, below raw 1/2.0 = 50
    assert home["deltaPct"] == pytest.approx(home["modelPct"] - home["marketPct"], abs=0.11)
    assert [r["line"] for r in p["goalsOU"]] == [1.5, 2.5, 3.5, 4.5]
    assert p["goalsOU"][1] == {"line": 2.5, "overPct": 55.0, "underPct": 45.0}
    assert p["h2hSummary"] == "6 previous meetings" and p["newsIntel"] == {"home": 1, "away": 0}
    # a missing price leaves the market side None -- never 0
    no_odds = report.build_panel({**fx, "odds": {}})
    assert no_odds["result1x2"][0]["marketPct"] is None and no_odds["btts"][0]["deltaPct"] is None


def test_family_and_goals_family_match_ts():
    assert report.family_of("ah_home_minus05") == "asian-handicap"
    assert report.family_of("dnb_home") == "insurance"
    assert report.family_of("over25") == "goals-ou"
    assert report.family_of("home_or_over25") == "or-side"
    assert report.family_of("dc_1x") == "insurance"
    assert report.family_of("home_win") == "result"
    assert report.is_goals_family("over25") and report.is_goals_family("away_or_over25")
    assert not report.is_goals_family("ah_home_minus05") and not report.is_goals_family("dc_1x")


# ── selection adapter / supported rows ──────────────────────────────────────
def _sel_row(fid: str, mt: str, label: str, track: str = "value", **kw) -> dict:
    base = {
        "fixture_id": fid, "market_type": mt, "label": label, "side": "over", "odds": 1.9,
        "q_fair": 0.50, "p_ship": 0.56, "p_push": 0.0, "ev_ship": 0.064, "stake_pct": 1.0,
        "track": track, "c": 2, "x": 0, "is_pivot": False, "margin": 0.05, "dqs": 70,
        "kickoff_utc": "2026-10-04T15:00:00Z",
    }
    base.update(kw)
    return base


_FX_BY_ID = {
    "f1": {"eventId": "e1", "home": "Alpha", "away": "Beta", "league": "L1"},
    "f2": {"eventId": "e2", "home": "Gamma", "away": "Delta", "league": "L2"},
}


def test_rows_from_selection_maps_contract_keys_and_splits_supported():
    sel = {
        "status": "OK",
        "rows": [_sel_row("f1", "over25", "Over 2.5 Goals"), _sel_row("f1", "btts_yes", "BTTS Yes", track="banker")],
        "supported": [_sel_row("f2", "dc_1x", "Double Chance 1X", track="supported", stake_pct=None)],
    }
    money, supp = report.rows_from_selection(sel, _FX_BY_ID)
    assert [r["marketType"] for r in money] == ["over25", "btts_yes"]
    m = money[0]
    assert (m["home"], m["away"], m["eventId"], m["league"], m["bookOdds"], m["stakePct"]) == ("Alpha", "Beta", "e1", "L1", 1.9, 1.0)
    assert m["ev"] == m["evShip"] == 0.064 and m["modelProb"] == 0.56 and m["marketFair"] == 0.5
    assert m["edge"] == pytest.approx(0.06) and m["kickoffUtc"] == "2026-10-04T15:00:00Z"
    assert supp[0]["track"] == "supported" and supp[0]["stakePct"] == 0 and supp[0]["home"] == "Gamma"


def test_rows_from_selection_unresolvable_fixture_raises():
    with pytest.raises(ValueError):
        report.rows_from_selection({"rows": [_sel_row("nope", "over25", "Over 2.5 Goals")]}, {})


def _sel_result() -> tuple[dict, dict]:
    sel = {
        "rows": [_sel_row("f1", "over25", "Over 2.5 Goals"), _sel_row("f1", "ah_home_minus05", "AH Home -0.5", track="banker")],
        "supported": [_sel_row("f2", "dc_1x", "Double Chance 1X", track="supported")],
    }
    money, supp = report.rows_from_selection(sel, _FX_BY_ID)
    return {"selected": money, "supported": supp, "candidates": money + supp, "fixtures": []}, sel


def test_goals_share_is_computed_from_adapted_rows():
    res, _ = _sel_result()
    cen = report.build_report(res)["boardPolicyCensus"]
    assert cen["goalsShare"] == 0.5 and cen["boarded"] == 2 and cen["supportedBoarded"] == 1


def test_dedupe_keeps_distinct_markets_on_one_fixture():
    res, _ = _sel_result()
    assert len(report._dedupe(res["selected"])) == 2
    assert report.build_report(res)["candidateCensus"]["viableDeduped"] == 3


def test_supported_only_day_is_no_bet_and_validates():
    _, sel = _sel_result()
    money, supp = report.rows_from_selection({"rows": [], "supported": sel["supported"]}, _FX_BY_ID)
    slate = _assemble({"selected": money, "supported": supp, "candidates": supp, "fixtures": []})
    assert slate["noBet"] is True and slate["noBetCause"]
    assert slate["verdictTable"] == [] and slate["verdictSummary"]["bestSupported"] == "N/A"
    assert [r["track"] for r in slate["selectedTop39"]] == ["supported"]
    assert slate["boardCounts"]["moneyRows"] == 0 and slate["boardCounts"]["supportedRows"] == 1
    contract.validate_slate(slate)


def test_mixed_day_money_first_supported_after_and_validates():
    res, _ = _sel_result()
    slate = _assemble(res)
    assert slate["noBet"] is False
    assert [r["track"] for r in slate["selectedTop39"]] == ["value", "banker", "supported"]
    assert len(slate["verdictTable"]) == 2  # top-5 uses money rows only
    assert slate["fixtureCount"] == 2 and slate["boardCounts"]["selectedRows"] == 3
    contract.validate_slate(slate)


def test_money_plus_supported_never_exceeds_39_money_first():
    # [2026-10-22 audit R4] This fixture used to be 37 clones in ONE league and
    # ONE market family, which the diversity guard now caps at 2 — the old
    # assertion only held because no such rule existed. A real card spreads
    # across leagues, so the fixture does too (one league per row, one family
    # per two rows) and the assertion tests the ceiling again, not the guard.
    money = [_row(i, league=f"L{i}", market=f"Family{i // 2}") for i in range(37)]
    supp = [_row(100 + i, track="supported", stakePct=0, league=f"S{i}", market=f"Supp{i // 2}")
            for i in range(5)]
    slate = _assemble({"selected": money, "supported": supp, "candidates": money, "fixtures": []})
    assert len(slate["selectedTop39"]) == 39
    assert all(r["track"] != "supported" for r in slate["selectedTop39"][:37])
    assert slate["boardCounts"]["supportedRows"] == 2 and slate["boardCounts"]["supportedTrimmed"] == 3
    contract.validate_slate(slate)
