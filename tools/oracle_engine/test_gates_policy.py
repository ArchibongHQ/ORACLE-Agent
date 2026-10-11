"""Unit tests for gates_policy.py: G1-G7, Under ban, S5, O1-O3, news gating, regime/GEM, slate sanity.

Behaviour-keeping ports of packages/engine/test/{selectionV3,underBan,...}.test.ts where noted.
"""

import gzip
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools.oracle_engine import gates_policy as gp


@pytest.fixture(autouse=True)
def _legacy_mode(monkeypatch):
    """[2026-10-08 WS5 §7 item 5] G1-G7/Under-ban/S5/O1-O3 here are the RETIRED
    legacy vocabulary — pinned to ORACLE_SELECTION_MODE=legacy (plus the
    import-time `candidates._MODE` cache) so the expectations stay valid.
    Directive gates G1-G7 live in test_directive_select.py."""
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    from tools.oracle_engine import candidates as _cand
    monkeypatch.setattr(_cand, "_MODE", ("legacy",))

NOW = datetime(2026, 10, 2, 8, 57, tzinfo=timezone.utc)

_GOLDEN = (Path(__file__).resolve().parents[2]
           / "docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.trimmed.json.gz")


@pytest.fixture(scope="module")
def golden_events():
    if not _GOLDEN.exists():
        pytest.skip("golden sidecar not present")
    return json.loads(gzip.open(_GOLDEN, "rt", encoding="utf-8").read())["events"]


def cand(**kw):
    base = {"market_type": "over15", "label": "Over 1.5", "odds": 1.6, "p_model": 0.7,
            "q_fair": 0.65, "probs": {}, "flags": {}}
    base.update(kw)
    return base


# ── G1 ──────────────────────────────────────────────────────────────────────
def test_g1_value_boundary_15pp():
    assert gp.gate_g1(cand(p_model=0.64, q_fair=0.50))["ok"]  # 14pp
    r = gp.gate_g1(cand(p_model=0.65, q_fair=0.50))  # exactly 15pp (float-safe)
    assert not r["ok"] and "G1" in r["reason"]


def test_g1_banker_boundary_10pp_tighter_than_value():
    banker = {"track": "banker"}
    assert gp.gate_g1(cand(p_model=0.88, q_fair=0.79, flags=banker))["ok"]  # 9pp
    assert not gp.gate_g1(cand(p_model=0.89, q_fair=0.79, flags=banker))["ok"]  # 10pp
    assert gp.gate_g1(cand(p_model=0.89, q_fair=0.79))["ok"]  # same gap passes as Value


def test_g1_uses_q_fair_not_home_1x2_price():
    home_1x2_odds = 1.5  # implied 66.7%
    event = {"odds": {"home": home_1x2_odds}}
    # Old TS bug: |0.40 - 1/1.5| = 26.7pp -> would veto. Correct: |0.40 - 0.38| = 2pp -> ok.
    assert gp.gate_g1(cand(market_type="over25", p_model=0.40, q_fair=0.38, fixture=event))["ok"]
    # Old TS bug: |0.70 - 1/1.5| = 3.3pp -> would pass. Correct: |0.70 - 0.50| = 20pp -> veto.
    assert not gp.gate_g1(cand(market_type="over25", p_model=0.70, q_fair=0.50, fixture=event))["ok"]


def test_g1_inert_without_q_fair():
    assert gp.gate_g1(cand(q_fair=None))["ok"]


# ── G2 ──────────────────────────────────────────────────────────────────────
def test_g2_1x2_needs_model_over_50():
    mr = {"market_type": "match_result", "label": "Home"}
    assert not gp.gate_g2(cand(p_model=0.50, **mr))["ok"]  # boundary: exactly 50% fails
    assert gp.gate_g2(cand(p_model=0.5001, **mr))["ok"]
    assert gp.gate_g2(cand(market_type="dc_1x", p_model=0.4))["ok"]  # other markets exempt


def test_g2_draw_needs_admission_flag():
    d = cand(market_type="match_result_draw", label="Draw", p_model=0.30)
    assert not gp.gate_g2(d)["ok"]
    d["flags"] = {"draw_admitted": True}
    assert gp.gate_g2(d)["ok"]


# ── G3 ──────────────────────────────────────────────────────────────────────
def test_g3_btts_yes_vetoed_on_heavy_superior():
    assert not gp.gate_g3(cand(market_type="btts_yes", flags={"heavy_superior": True}))["ok"]
    assert gp.gate_g3(cand(market_type="btts_yes", flags={"heavy_superior": False}))["ok"]
    assert gp.gate_g3(cand(market_type="btts_no", flags={"heavy_superior": True}))["ok"]


# ── G4 ──────────────────────────────────────────────────────────────────────
def test_g4_btts_no_vs_over25_boundary():
    mk = lambda o: cand(market_type="btts_no", probs={"over25": o})  # noqa: E731
    assert gp.gate_g4(mk(0.45))["ok"]  # exactly 45% passes
    assert not gp.gate_g4(mk(0.4501))["ok"]
    assert gp.gate_g4(cand(market_type="btts_no", probs={}))["ok"]  # unpriceable -> inert


# ── G5 ──────────────────────────────────────────────────────────────────────
def test_g5_dc12_draw_boundary():
    mk = lambda d: cand(market_type="dc_12", probs={"draw": d})  # noqa: E731
    assert gp.gate_g5(mk(0.30))["ok"]
    assert not gp.gate_g5(mk(0.3001))["ok"]
    assert gp.gate_g5(cand(market_type="dc_1x", probs={"draw": 0.4}))["ok"]


# ── G6 ──────────────────────────────────────────────────────────────────────
def test_g6_away_long_price_boundaries():
    mk = lambda odds, p: cand(market_type="match_result", label="Away", odds=odds, p_model=p)  # noqa: E731
    assert gp.gate_g6(mk(2.5, 0.30))["ok"]  # odds exactly 2.5 is not "> 2.5"
    assert not gp.gate_g6(mk(2.51, 0.40))["ok"]  # model exactly 40% fails
    assert gp.gate_g6(mk(2.51, 0.41))["ok"]
    assert gp.gate_g6(cand(market_type="match_result", label="Home", odds=3.0, p_model=0.2))["ok"]


# ── G7 ──────────────────────────────────────────────────────────────────────
def test_g7_prefers_strong_lean_over_over25():
    mk = lambda h, **f: cand(market_type="over25", probs={"home": h, "away": 0.1}, flags=f)  # noqa: E731
    assert gp.gate_g7(mk(0.549))["ok"]
    assert not gp.gate_g7(mk(0.55))["ok"]  # boundary
    assert gp.gate_g7(mk(0.60, lean_1x2_available=False))["ok"]
    assert gp.gate_g7(cand(market_type="over15", probs={"home": 0.9}))["ok"]  # only O2.5


def test_post_mortem_gates_aggregate_reasons():
    c = cand(market_type="dc_12", p_model=0.9, q_fair=0.5, probs={"draw": 0.35})
    r = gp.post_mortem_gates(c)
    assert not r["ok"] and "G1" in r["reason"] and "G5" in r["reason"]
    assert gp.post_mortem_gates(cand())["ok"]


# ── Under ban (ports test/underBan.test.ts semantics) ───────────────────────
def test_is_under_goals():
    for t in ("under25", "under175", "fh_under05", "sh_under15", "home_or_under25",
              "team_home_under15", "bh_under15_yes", "corners_under_7_5", "shots_under_4_5"):
        assert gp.is_under_goals(t), t
    for t in ("over25", "btts_no", "dc_12", "ah_away_plus05", "sunderland_win", "", None):
        assert not gp.is_under_goals(t), t


def test_both_halves_under_no_exemption_is_pinned_to_the_1_5_line():
    # only "Both Halves Under 1.5 - No" is on the owner's list; other lines stay Under
    assert not gp.is_under_goals("bh_under15_no")
    assert gp.is_under_goals("bh_under05_no") and gp.is_under_goals("bh_under25_no")
    assert gp.gate_under_ban(cand(market_type="bh_under15_no", label="Both Halves Under 1.5 - No"))["ok"]
    for ln in ("0.5", "2.5"):
        assert not gp.gate_under_ban(cand(market_type="x", label=f"Both Halves Under {ln} - No"))["ok"]
    assert not gp.gate_under_ban(cand(market_type="bh_under05_no", label=""))["ok"]


def test_gate_under_ban_label_and_type():
    assert not gp.gate_under_ban(cand(market_type="under25"))["ok"]
    assert not gp.gate_under_ban(cand(market_type="x", label="Home & Under 2.5"))["ok"]
    assert gp.gate_under_ban(cand(market_type="x", label="Sunderland To Win"))["ok"]
    assert gp.gate_under_ban(cand(market_type="x", label="Manchester United Under Pressure"))["ok"]


# ── S5 / hard buffer (ports selectionV3.test.ts S5 block, NOW = 08:57Z) ─────
def test_kickoff_lead_state_boundaries():
    s = lambda t: gp.kickoff_lead_state(t, NOW)  # noqa: E731
    assert s("2026-10-02T20:00:00Z") == "ship"
    assert s("2026-10-02T09:57:00Z") == "ship"  # exactly +60
    assert s("2026-10-02T09:56:59Z") == "late"
    assert s("2026-10-02T09:12:00Z") == "late"  # exactly +15
    assert s("2026-10-02T09:11:59Z") == "exclude"
    assert s("2026-10-02T08:00:00Z") == "exclude"  # started
    assert s("") == "exclude" and s("not a date") == "exclude"


def test_hard_buffer_10min_beats_late_window():
    # Even with a (mis)configured late window of 5 min, <10 min before kickoff is excluded.
    assert gp.kickoff_lead_state("2026-10-02T09:06:59Z", NOW, late_min=5) == "exclude"
    assert gp.kickoff_lead_state("2026-10-02T09:07:00Z", NOW, late_min=5) == "late"
    r = gp.gate_kickoff(cand(kickoff_utc="2026-10-02T09:06:00Z"), NOW, allow_late=True)
    assert not r["ok"] and "hard buffer" in r["reason"]


def test_gate_kickoff_late_only_when_allowed():
    c = cand(kickoff_utc="2026-10-02T09:30:00Z")
    assert not gp.gate_kickoff(c, NOW)["ok"]
    assert gp.gate_kickoff(c, NOW, allow_late=True)["ok"]
    assert gp.gate_kickoff(cand(kickoff_utc="2026-10-02T09:57:00Z"), NOW)["ok"]
    assert not gp.gate_kickoff(cand(kickoff_utc="2026-10-02T08:00:00Z"), NOW)["ok"]
    assert not gp.gate_kickoff(cand(), NOW)["ok"]  # missing kickoff fails closed
    # kickoff may come from the sidecar event
    assert gp.gate_kickoff(cand(fixture={"kickoffUtc": "2026-10-02T12:00:00Z"}), NOW)["ok"]


def test_gate_kickoff_naive_datetime_now_is_utc():
    assert gp.gate_kickoff(cand(kickoff_utc="2026-10-02T12:00:00Z"), datetime(2026, 10, 2, 8, 57))["ok"]


# ── O1 ──────────────────────────────────────────────────────────────────────
def test_o1_handicap_risk_boundaries():
    f = lambda **k: gp.handicap_risk_veto_reason("ah_home_minus15", **k)  # noqa: E731
    assert f(fav_prob=0.5, opp_conceded=1.49, opp_scored=2.0) is not None  # low block
    assert f(fav_prob=0.5, opp_conceded=1.5, opp_scored=2.0) is None  # boundary: 1.5 ok
    assert f(fav_prob=0.65, opp_conceded=2.0, opp_scored=0.99) is not None  # control-not-blowout
    assert f(fav_prob=0.65, opp_conceded=2.0, opp_scored=1.0) is None
    assert f(fav_prob=0.64, opp_conceded=2.0, opp_scored=0.5) is None
    assert gp.handicap_risk_veto_reason("ah_home_minus1", 0.9, 0.5, 0.1) is None  # only -1.5


def test_o1_via_gate():
    c = cand(market_type="ah_away_minus15", flags={"fav_prob": 0.7, "opp_conceded": 1.0})
    assert not gp.gate_owner_overrides(c)["ok"]


# ── O2 ──────────────────────────────────────────────────────────────────────
def test_o2_rivalry_and_top4_clash():
    assert gp.detect_high_stakes("Arsenal FC", "Tottenham Hotspur")["high_stakes"]
    assert gp.detect_high_stakes("Besiktas JK", "Galatasaray")["high_stakes"]
    assert not gp.detect_high_stakes("Foo", "Bar")["high_stakes"]
    st = lambda gap: {"home": {"pos": 1, "points": 15, "played": 6},  # noqa: E731
                      "away": {"pos": 4, "points": 15 - gap * 6, "played": 6}}
    assert gp.detect_high_stakes("A", "B", st(0.5))["high_stakes"]  # PPG gap exactly 0.5
    assert not gp.detect_high_stakes("A", "B", st(0.6))["high_stakes"]


def test_o2_over_btts_vetoed_unless_goals_rich():
    f = {"high_stakes": True, "high_stakes_reason": "rivalry pair", "method_tag": "BALANCED"}
    assert not gp.gate_owner_overrides(cand(market_type="over25", flags=f))["ok"]
    assert not gp.gate_owner_overrides(cand(market_type="btts_yes", flags=f))["ok"]
    assert gp.gate_owner_overrides(cand(market_type="over25", flags={**f, "method_tag": "GOALS-RICH"}))["ok"]
    assert gp.gate_owner_overrides(cand(market_type="dnb_home", flags=f))["ok"]


# ── O3 ──────────────────────────────────────────────────────────────────────
def _fx_cs(n_cs, n=5):
    return {"stats": {"recentMatchDetails": {"away": [
        {"venue": "away", "ga": 0 if i < n_cs else 2} for i in range(n)]}}}


def test_o3_travelling_favourite_clean_sheet_boundary():
    base = {"league_tier": 3, "fair_away": 0.5}
    mk = lambda n_cs, **f: cand(market_type="ah_away_minus05", flags={**base, **f}, fixture=_fx_cs(n_cs))  # noqa: E731
    assert not gp.gate_owner_overrides(mk(2))["ok"]  # 40% -> needs strictly >40%
    assert gp.gate_owner_overrides(mk(3))["ok"]  # 60%
    assert not gp.gate_owner_overrides(cand(market_type="ah_away_minus05", flags=base))["ok"]  # no sample
    assert gp.gate_owner_overrides(mk(0, league_tier=2))["ok"]  # low-variance league exempt
    assert gp.gate_owner_overrides(mk(0, fair_away=0.49))["ok"]


def test_o3_variance_and_confidence_folding():
    assert gp.is_high_variance_league(3) and not gp.is_high_variance_league(2)
    assert gp.variance_penalty(3, True) == 0.85
    assert gp.variance_penalty(3, False) == 1.0 and gp.variance_penalty(1, True) == 1.0
    assert abs(gp.fold_confidence(0.8, [0.85, 0.8]) - 0.544) < 1e-9
    assert gp.fold_confidence(2.0, [1.0]) == 1.0 and gp.fold_confidence(0.5, [-1]) == 0.0
    assert gp.away_clean_sheet_rate(_fx_cs(2, n=3)) is None  # <4 sample


# ── News gating ─────────────────────────────────────────────────────────────
KO = "2026-10-03T15:00:00Z"


def row(**kw):
    base = {"source": "BBC", "summary": "Striker ruled out for the match", "category": "injury",
            "sourceDateUtc": "2026-10-03T09:00:00Z"}
    base.update(kw)
    return base


def test_news_fresh_vs_stale_48h_boundary():
    fresh = {"kickoffUtc": KO, "newsIntel": {"home": [row(sourceDateUtc="2026-10-01T15:00:00Z")]}}
    stale = {"kickoffUtc": KO, "newsIntel": {"home": [row(sourceDateUtc="2026-10-01T14:59:59Z")]}}
    assert gp.evaluate_news_intel(fresh)["stale"] == []  # exactly 48h ok
    assert len(gp.evaluate_news_intel(stale)["stale"]) == 1
    nosrc = {"kickoffUtc": KO, "newsIntel": {"home": [row(source="")]}}
    assert len(gp.evaluate_news_intel(nosrc)["stale"]) == 1


def test_news_unparseable_kickoff_fails_closed():
    fx = {"kickoffUtc": "", "newsIntel": {"home": [row()]}}
    assert len(gp.evaluate_news_intel(fx)["stale"]) == 1


def test_news_conflict_polarity_and_no_bet():
    fx = {"kickoffUtc": KO, "newsIntel": {
        "home": [row(player="Smith", polarity="negative"), row(player="smith", polarity="positive",
                                                              summary="Smith available again today")]}}
    ev = gp.evaluate_news_intel(fx)
    assert any(c.startswith("v2-smith") for c in ev["conflicting"])
    r = gp.gate_news(cand(fixture=fx))
    assert not r["ok"] and "NO BET (news)" in r["reason"]
    assert gp.gate_news(cand())["ok"]


def test_news_dqs_credit_and_penalties_and_clamp():
    assert gp.apply_news_dqs({}, 70) == 70  # no news: neutral
    ok_rows = [row(category="note", summary="Coach confirms squad news today") for _ in range(2)]
    fx = {"kickoffUtc": KO, "newsIntel": {"home": ok_rows}}
    assert gp.apply_news_dqs(fx, 70) == 74  # +2 per row
    assert gp.apply_news_dqs(fx, 99) == 100  # clamp
    bad = {"kickoffUtc": KO, "newsIntel": {"home": [row(source="")]}}  # +2 credit, -4 stale
    assert gp.apply_news_dqs(bad, 70) == 68
    assert gp.apply_news_dqs(bad, 1) == 0  # floor at 0


def test_news_tier_shift():
    bad = {"kickoffUtc": KO, "newsIntel": {"home": [row(source="")]}}
    clean = {"kickoffUtc": KO, "newsIntel": {"home": [row(category="note", summary="Coach confirms squad")]}}
    assert gp.news_tier_shift(bad, "A") == "B" and gp.news_tier_shift(bad, "B") == "C"
    assert gp.news_tier_shift(bad, "C") == "C"
    assert gp.news_tier_shift(clean, "A") == "A"


def test_news_supports_recommendation_needs_two_concrete_rows():
    rows = [row(category="note", summary="Coach confirms squad news") for _ in range(2)]
    fx = {"kickoffUtc": KO, "newsIntel": {"home": rows[:1], "away": rows[1:]}}
    assert gp.evaluate_news_intel(fx)["supportsRecommendation"]
    fx1 = {"kickoffUtc": KO, "newsIntel": {"home": rows[:1]}}
    assert not gp.evaluate_news_intel(fx1)["supportsRecommendation"]


# ── Regime / GEM ────────────────────────────────────────────────────────────
def test_regime_low_needs_two_signals():
    fx = {"stats": {"overunder": {"home": {"o15": 30, "o25": 20}},
                    "h2h": {"total": 4, "matches": [{"homeGoals": 0, "awayGoals": 1}] * 3
                            + [{"homeGoals": 2, "awayGoals": 2}]}}}
    r = gp.detect_regime(0.9, 0.8, fx, None, league_gpg=2.7)  # mu 1.7 < 2.2 + low hit rates + h2h
    assert r["lowScoring"] and not r["highScoring"]
    one = gp.detect_regime(0.9, 0.8, {}, None, league_gpg=2.7)
    assert not one["lowScoring"]  # only the mu signal


def test_regime_draw_heavy_boundary_and_dominance():
    assert gp.detect_regime(1.2, 1.2, {}, (0.34, 0.32, 0.34), 2.4)["drawHeavy"]
    assert not gp.detect_regime(1.2, 1.2, {}, (0.35, 0.3199, 0.33), 2.4)["drawHeavy"]
    r = gp.detect_regime(2.0, 1.0, {}, None, 2.4)
    assert r["homeDominant"] and not r["awayDominant"] and not r["balanced"]
    assert gp.detect_regime(1.2, 1.0, {}, None, 2.4)["balanced"]


def test_is_gem():
    high = {"lowScoring": False, "highScoring": True}
    assert gp.is_gem("over25", 0.05, 60, high, True)
    assert not gp.is_gem("over25", 0.05, 59, high, True)  # DQS boundary
    assert not gp.is_gem("over25", 0.05, 80, high, False)  # needs 2 evidence classes
    assert not gp.is_gem("over25", 0.0, 80, high, True)  # needs +EV
    assert not gp.is_gem("dc_12", 0.05, 80, high, True)  # obvious family
    assert not gp.is_gem("btts_no", 0.05, 80, high, True)  # direction mismatch


# ── Slate sanity ────────────────────────────────────────────────────────────
def test_slate_sanity_cap_rate_boundary():
    cs = [cand(market_type="over25") if i % 2 else cand(market_type="dc_1x") for i in range(20)]
    assert not gp.slate_sanity(cs, 5)["capRateTripped"]  # exactly 25%
    r = gp.slate_sanity(cs, 6)
    assert r["capRateTripped"] and r["notes"]


def test_slate_sanity_direction_skew_boundary():
    mk = lambda n_over: [cand(market_type="over25")] * n_over + [cand(market_type="dc_1x")] * (10 - n_over)  # noqa: E731
    assert not gp.slate_sanity(mk(7), 0)["directionSkewTripped"]  # exactly 70%
    assert gp.slate_sanity(mk(8), 0)["directionSkewTripped"]
    assert gp.slate_sanity(mk(2), 0)["directionSkewTripped"]  # 80% unders-side is also one-sided
    e = gp.slate_sanity([], 0)
    assert e["capRate"] == 0 and not e["directionSkewTripped"]


# ── Aggregate ───────────────────────────────────────────────────────────────
def test_policy_gates_pass_and_fail():
    good = cand(kickoff_utc="2026-10-02T14:00:00Z")
    assert gp.policy_gates(good, NOW) == {"ok": True, "reason": None}
    bad = cand(market_type="under25", label="Under 2.5", kickoff_utc="2026-10-02T09:00:00Z")
    r = gp.policy_gates(bad, NOW)
    assert not r["ok"] and "Under ban" in r["reason"] and "hard buffer" in r["reason"]


# ── Review fixes (6)-(9) ────────────────────────────────────────────────────
def test_policy_gate_reasons_list_and_track_arg():
    good = cand(kickoff_utc="2026-10-02T14:00:00Z")
    assert gp.policy_gate_reasons(good, NOW) == []
    bad = cand(market_type="under25", label="Under 2.5", kickoff_utc="2026-10-02T09:00:00Z")
    r = gp.policy_gate_reasons(bad, NOW)
    assert isinstance(r, list) and len(r) == 2
    assert any("Under ban" in x for x in r) and any("hard buffer" in x for x in r)
    assert "; ".join(r) == gp.policy_gates(bad, NOW)["reason"]


def test_g1_banker_via_explicit_track_argument():
    c = cand(p_model=0.89, q_fair=0.79, kickoff_utc="2026-10-02T14:00:00Z")  # 10pp, no track on c
    assert gp.gate_g1(c)["ok"]
    assert not gp.gate_g1(c, track="banker")["ok"]
    assert gp.policy_gate_reasons(c, NOW) == []
    assert any("G1" in x for x in gp.policy_gate_reasons(c, NOW, track="banker"))
    assert any("G1" in x for x in gp.policy_gate_reasons({**c, "track": "banker"}, NOW))  # fallback
    assert gp.gate_g1(cand(p_ship=0.89, p_model=None, q_fair=0.79), "banker")["ok"] is False  # p_ship fallback


def test_g6_uses_side_field_with_shared_label():
    mk = lambda side, odds, p: cand(market_type="match_result", label="Match Result",  # noqa: E731
                                     side=side, odds=odds, p_model=p)
    assert not gp.gate_g6(mk("away", 3.0, 0.30))["ok"]
    assert gp.gate_g6(mk("home", 3.0, 0.30))["ok"]
    assert gp.gate_g6(mk(None, 3.0, 0.30))["ok"]  # no side, uninformative label -> inert


def test_g2_draw_side_on_match_result():
    d = cand(market_type="match_result", label="Match Result", side="draw", p_model=0.30)
    assert not gp.gate_g2(d)["ok"]
    assert gp.gate_g2({**d, "flags": {"draw_admitted": True}})["ok"]


def test_detect_regime_real_h2h_snake_case(golden_events):
    ev = next(e for e in golden_events if (e["stats"].get("h2h") or {}).get("total", 0) >= 3
              and e["stats"]["h2h"].get("matches"))
    assert "home_goals" in ev["stats"]["h2h"]["matches"][0]
    r = gp.detect_regime(1.2, 1.1, ev, None, league_gpg=2.5)  # must not raise KeyError
    assert set(r) >= {"lowScoring", "highScoring"}
    camel = {"stats": {"h2h": {"total": 3, "matches": [{"homeGoals": 0, "awayGoals": 0}] * 3}}}
    assert "H2H unders trend" in gp.detect_regime(1.0, 1.0, camel, None, 2.5)["signals"]


def test_kickoff_snake_case_on_real_event(golden_events):
    ev = golden_events[0]
    assert "kickoff_utc" in ev and "kickoffUtc" not in ev
    assert gp.gate_kickoff(cand(fixture=ev), datetime(2026, 10, 2, 8, 0, tzinfo=timezone.utc))["ok"]
    row_ = row(sourceDateUtc="2026-10-02T09:00:00Z")
    fx = {"kickoff_utc": ev["kickoff_utc"], "newsIntel": {"home": [row_]}}
    assert gp.evaluate_news_intel(fx)["stale"] == []  # fresh, not stale by lost kickoff


def test_o3_sample_uses_real_recent_match_details(golden_events):
    ev = next(e for e in golden_events
              if len([m for m in (e["stats"].get("recentMatchDetails") or {}).get("away", [])
                      if m["venue"] == "away"]) >= 4)
    away = [m for m in ev["stats"]["recentMatchDetails"]["away"] if m["venue"] == "away"]
    expect = sum(1 for m in away if m["ga"] == 0) / len(away)
    assert gp.away_clean_sheet_rate(ev) == expect
    assert gp.away_clean_sheet_rate({"stats": {"recentMatches": {"away": away}}}) is None  # old key is dead


def test_both_halves_under_no_label_accepts_dashless_board_spelling():
    """The board writes "Both Halves Under 1.5 No" (no dash); it must not count as an Under."""
    from tools.oracle_engine.gates_policy import _BH_UNDER_NO_LABEL
    assert _BH_UNDER_NO_LABEL.search("Both Halves Under 1.5 No")
    assert _BH_UNDER_NO_LABEL.search("Both Halves Under 1.5 - No")
    assert not _BH_UNDER_NO_LABEL.search("Both Halves Under 2.5 No")
    assert not _BH_UNDER_NO_LABEL.search("Both Halves Under 1.5 Yes")
