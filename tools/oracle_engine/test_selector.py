"""The single engine crowns per fixture the market with the most
green-flag/datapoint support (weightedSupport), full stop."""

from tools.oracle_engine import crown_fixture


def _cand(family, ws, edge=-1.0, score=70.0):
    return {
        "familyGroup": family,
        "weightedSupport": ws,
        "edgePpShrunk": edge,
        "score": score,
    }


def test_crown_picks_highest_weighted_support(monkeypatch):
    # [2026-10-01 flip-on] support is now the explicit rollback mode, not
    # the default — pin the legacy behavior with the flag set.
    monkeypatch.setenv("ORACLE_CROWN_OBJECTIVE", "support")
    cands = [
        _cand("GOALS", 9.5, edge=4.0),
        _cand("DC12", 12.0, edge=1.0),
        _cand("1X2", 15.0, edge=0.5),
    ]
    champ, members = crown_fixture(cands)
    assert champ == "1X2"
    assert all(m["familyGroup"] == "1X2" for m in members)


def test_crown_tiebreak_is_shrunk_edge_then_score(monkeypatch):
    monkeypatch.setenv("ORACLE_CROWN_OBJECTIVE", "support")
    cands = [
        _cand("GOALS", 10.0, edge=1.0, score=90.0),
        _cand("DC12", 10.0, edge=5.0, score=60.0),
    ]
    champ, _ = crown_fixture(cands)
    assert champ == "DC12"


def test_crown_stamps_votes_on_every_candidate(monkeypatch):
    monkeypatch.setenv("ORACLE_CROWN_OBJECTIVE", "support")
    cands = [_cand("GOALS", 9.0), _cand("DC12", 11.0)]
    champ, _ = crown_fixture(cands)
    for c in cands:
        assert c["familyChampion"] == champ
        assert set(c["familyVote"]) == {"GOALS", "DC12"}


def test_crown_default_is_ev(monkeypatch):
    # Unset ⇒ ev (the live default since the flip-on).
    monkeypatch.delenv("ORACLE_CROWN_OBJECTIVE", raising=False)
    cands = [
        _ev_cand("GOALS", 14.0, 1.0, odds=1.25),
        _ev_cand("DC12", 6.0, 6.0, odds=2.2),
    ]
    champ, _ = crown_fixture(cands)
    assert champ == "DC12"


def test_crown_empty_is_honest():
    assert crown_fixture([]) == ("", [])


def _ev_cand(family, ws, edge, odds=2.0, mid="30"):
    c = _cand(family, ws, edge)
    c.update({"bookOdds": odds, "marketId": mid, "edgePpShrunk": edge})
    return c


def test_ev_mode_crowns_edge_over_support(monkeypatch):
    monkeypatch.setenv("ORACLE_CROWN_OBJECTIVE", "ev")
    cands = [
        _ev_cand("GOALS", 14.0, 1.0, odds=1.25),
        _ev_cand("DC12", 6.0, 6.0, odds=2.2),
    ]
    champ, members = crown_fixture(cands)
    assert champ == "DC12"
    assert all(m["crownObjective"] == "ev" for m in cands)


def test_ev_mode_hard_floor_refuses_negative_board(monkeypatch):
    monkeypatch.setenv("ORACLE_CROWN_OBJECTIVE", "ev")
    cands = [_ev_cand("GOALS", 14.0, -1.0), _ev_cand("DC12", 9.0, -0.5)]
    champ, members = crown_fixture(cands)
    assert (champ, members) == ("", [])


def test_ev_mode_ah_own_championship(monkeypatch):
    monkeypatch.setenv("ORACLE_CROWN_OBJECTIVE", "ev")
    cands = [
        _ev_cand("DIRECTIONAL", 5.0, 4.0, odds=2.0, mid="1"),
        _ev_cand("DIRECTIONAL", 5.0, 7.0, odds=2.0, mid="16"),
    ]
    champ, members = crown_fixture(cands)
    assert champ == "AH"
    assert all(m["familyGroup"] == "DIRECTIONAL" for m in members)  # label kept; seat split


def test_ev_mode_band_discounts_short_odds(monkeypatch):
    monkeypatch.setenv("ORACLE_CROWN_OBJECTIVE", "ev")
    from tools.oracle_engine.oracle_indep_run import effective_support

    short = _ev_cand("GOALS", 10.0, 8.0, odds=1.2)
    long = _ev_cand("GOALS", 10.0, 8.0, odds=3.0)
    assert effective_support(short) < effective_support(long)


def test_shippable_predicate():
    from tools.oracle_engine.oracle_indep_run import is_shippable_family

    assert is_shippable_family("Total Goals Over 2.5") is True
    assert is_shippable_family("Total Goals Under 2.5") is False
    assert is_shippable_family("Team Away FT Under 1.5") is False
    assert is_shippable_family(None) is True


def test_draw_regime_reusable():
    from tools.oracle_engine.oracle_indep_run import draw_regime

    ctx = {"form": {"home": {"last5": "WWDWL"}, "away": {"last5": "WWWWW"}},
           "h2h": {"n": 4, "draws": 0}}
    reg = draw_regime(ctx, 0.20)
    assert reg["decisive"] is True and reg["low_draw"] is True
    assert reg["form_draws_10"] == 1 and reg["h2h_n"] == 4
    drawy = draw_regime({"form": {"home": {"last5": "DDDWD"}, "away": {"last5": "WDDDW"}},
                         "h2h": {"n": 4, "draws": 3}}, 0.20)
    assert drawy["decisive"] is False  # same draw_p, draw-prone history
    assert draw_regime({}, None)["low_draw"] is False


def test_rho_for_league_fallback_and_clamp():
    from tools.oracle_engine.oracle_indep_model import RHO, rho_for_league

    assert rho_for_league("Premier League") == RHO
    assert rho_for_league(None) == RHO
    assert rho_for_league("X", dynamic=99.0) == 0.02
    assert rho_for_league("X", dynamic=-99.0) == -0.3
    assert rho_for_league("X", dynamic=-0.2) == -0.2


def test_draw_value_assess():
    from tools.oracle_engine.oracle_indep_run import draw_value_assess

    q = draw_value_assess(0.30, 0.24)
    assert q["qualifies"] is True  # +4pp vs base, +6pp vs market
    thin = draw_value_assess(0.27, 0.26)
    assert thin["qualifies"] is False  # no edge either way
    out_of_band = draw_value_assess(0.10, 0.05)
    assert out_of_band["qualifies"] is False  # outside livable band
    no_fair = draw_value_assess(0.30, None)
    assert no_fair["qualifies"] is True  # league-base edge alone suffices
    assert no_fair["edgePp"] == round((0.30 - 0.259) * 100, 2)


def test_draw_value_mode_default_is_on(monkeypatch):
    from tools.oracle_engine.oracle_indep_run import draw_value_mode

    monkeypatch.delenv("ORACLE_DRAW_VALUE", raising=False)
    assert draw_value_mode() == "on"
    monkeypatch.setenv("ORACLE_DRAW_VALUE", "shadow")
    assert draw_value_mode() == "shadow"
    monkeypatch.setenv("ORACLE_DRAW_VALUE", "off")
    assert draw_value_mode() == "off"
    monkeypatch.setenv("ORACLE_DRAW_VALUE", "banana")
    assert draw_value_mode() == "on"  # unknown ⇒ live default, never silent off


def _draw_gate_kwargs(**over):
    kw = dict(
        mid="1", desc="Draw", family="RESULT DRAW",
        cond=0.30, cond_s=0.42, fair=0.24, edge=0.06, edge_s=0.18,
        ev_=0.02, ev_s=0.428, odds=3.4, supp=6, appl=8, agree=0.75,
        heavy_superior=False, o25=0.50, draw_p=0.30,
        ev={"league": "Premier League"}, lams={"lh": 1.4, "la": 1.2},
        devig_method="own-market", ctx={}, markets=[],
        res_ft=(0.35, 0.30, 0.35),
    )
    kw.update(over)
    return kw


def test_draw_gate_admits_qualifying_draw_when_on():
    from tools.oracle_engine.oracle_indep_run import _gate_notes

    notes = _gate_notes(**_draw_gate_kwargs(draw_value_selected=True))
    vetoes = [x for x in notes if not x.startswith("INFO ")]
    assert vetoes == []
    assert any("draw-value selection" in x for x in notes)


def test_draw_gate_still_vetoes_when_off_or_shadow():
    from tools.oracle_engine.oracle_indep_run import _gate_notes

    notes = _gate_notes(**_draw_gate_kwargs(draw_value_selected=False))
    vetoes = [x for x in notes if not x.startswith("INFO ")]
    assert any("G2 1X2 needs model > 50%" in x for x in vetoes)


def test_draw_gate_bypass_is_draw_only():
    from tools.oracle_engine.oracle_indep_run import _gate_notes

    # A Home leg on the same qualifying fixture keeps every Tier-A bar.
    notes = _gate_notes(**_draw_gate_kwargs(
        desc="Home", family="RESULT HOME", draw_value_selected=True))
    vetoes = [x for x in notes if not x.startswith("INFO ")]
    assert any("G2 1X2 needs model > 50%" in x for x in vetoes)
