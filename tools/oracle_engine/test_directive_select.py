"""[2026-10-09 W2] Unit tests for the ORACLE method (directive mode).

Covers ORACLE_METHOD.md: §5.3 sum-2 de-vig, §5.4 AH partner + sign proof,
§4.7 push-aware conditional p, §8.1 restricted detection, §8.2 pivot / §8.3
NO BET reasons, §7 gates, §9.3 rank-key order, §6.3 calibration tie-break.
The whole-slate reproduction lives in ``test_reproduce_20261009.py``.
"""
from __future__ import annotations

import numpy as np
import pytest

from . import directive_select as D
from . import market_scorer as MS
from . import slate_calibration as SC
from . import source_families as SF
from .directive import METHOD_PARAMS


# ── §5 de-vig ────────────────────────────────────────────────────────────────
def _am(*markets):
    return MS.market_book({"odds": {"allMarkets": [
        {"name": n, "specifier": sp, "outcomes": [{"desc": d, "odds": o} for d, o in outs]}
        for n, sp, outs in markets]}})


def test_devig_sum2_rostov_example():
    am = _am(("2nd Half - Double Chance", None, [("Home or Draw", "1.23"), ("Home or Away", "1.47"),
                                                 ("Draw or Away", "1.58")]))
    fair, odds, how, _ = MS.fair_of(am, "2nd Half - Double Chance", "", "Home or Away", "DC")
    assert how == "sum2" and odds == 1.47
    # spec §5.3 prints 0.639890; the exact value is 0.6398973 (2*0.680272/2.126191) - spec typo
    assert fair == pytest.approx(0.639897, abs=1e-6)
    tot = sum(MS.fair_of(am, "2nd Half - Double Chance", "", s, "DC")[0]
              for s in ("Home or Draw", "Home or Away", "Draw or Away"))
    assert tot == pytest.approx(2.0, abs=1e-12)


def test_devig_three_way_and_two_way():
    am = _am(("1X2", None, [("Home", "2.0"), ("Draw", "3.4"), ("Away", "3.9")]),
             ("Draw No Bet", None, [("Home", "1.99"), ("Away", "1.83")]))
    f3 = [MS.fair_of(am, "1X2", "", s, "3WAY")[0] for s in ("Home", "Draw", "Away")]
    assert sum(f3) == pytest.approx(1.0, abs=1e-12)
    f2, _, how, _ = MS.fair_of(am, "Draw No Bet", "", "Away", "Home")
    assert how == "two_way" and f2 == pytest.approx(0.52094, abs=1e-5)       # §14.1 step 8
    # partner missing -> fair undefined
    am2 = _am(("Draw No Bet", None, [("Home", "1.99")]))
    assert MS.fair_of(am2, "Draw No Bet", "", "Home", "Away")[0] is None


# ── §5.4 AH sign proof + §4.4 scoring ────────────────────────────────────────
def _ah_event(ladder, hcp_markets):
    return {"odds": {"ahLadder": ladder, "allMarkets": [
        {"name": "Handicap", "specifier": f"hcp={k}", "outcomes": [{"desc": d, "odds": o} for d, o in outs]}
        for k, outs in hcp_markets]}}


def test_ah_sign_proof_label_identity_and_monotonicity():
    ladder = {"-1": {"home": "4.90", "away": "1.18"}, "0": {"home": "2.60", "away": "1.50"},
              "1": {"home": "1.50", "away": "2.60"}}
    good = _ah_event(ladder, [("-1", [("Home (-1.0)", "4.90"), ("Away (+1.0)", "1.18")]),
                              ("1", [("Home (+1.0)", "1.50"), ("Away (-1.0)", "2.60")])])
    assert MS.ah_sign_proof(good) == {"label_ok": True, "monotone_ok": True, "detail": ""}
    swapped = _ah_event(ladder, [("-1", [("Home (-1.0)", "1.18"), ("Away (+1.0)", "4.90")])])
    assert MS.ah_sign_proof(swapped)["label_ok"] is False
    bad = dict(ladder, **{"1": {"home": "5.00", "away": "1.10"}})
    assert MS.ah_sign_proof(_ah_event(bad, []))["monotone_ok"] is False


def test_ah_margin_convention_and_push():
    g = np.zeros((MS.N, MS.N))
    g[1, 0] = 0.5          # home wins by 1
    g[0, 1] = 0.3          # away wins by 1
    g[1, 1] = 0.2          # draw
    # Away at ladder key -1 -> away receives +1: wins on draw and away win, push on home-by-1.
    w, q = MS.ah_wq(g, "away", 1.0)
    assert (w, q) == pytest.approx((0.5, 0.5))
    # Home at key -1 -> home gives 1: push on home-by-1, loses otherwise.
    w, q = MS.ah_wq(g, "home", -1.0)
    assert (w, q) == pytest.approx((0.0, 0.5))
    # half line: no push
    assert MS.ah_wq(g, "home", -0.5) == pytest.approx((0.5, 0.0))
    # quarter line splits the stake
    w, q = MS.ah_wq(g, "home", -0.75)
    assert (w, q) == pytest.approx(((0.5 + 0.0) / 2, (0.0 + 0.5) / 2))
    assert MS.fmt_hcp(1.0) == "+1" and MS.fmt_hcp(-0.5) == "-0.5" and MS.fmt_hcp(0.0) == "0"


def test_hcp_label_keeps_quarter_lines_exact_and_feed_spelling_elsewhere():
    assert MS.hcp_label("home", 0.25) == "Home (+0.25)" and MS.hcp_label("away", -0.75) == "Away (-0.75)"
    assert MS.hcp_label("home", -1.25) == "Home (-1.25)"
    # unchanged feed spellings (reference reproduction): one decimal, bare "0"
    assert MS.hcp_label("home", -1.0) == "Home (-1.0)" and MS.hcp_label("away", 0.5) == "Away (+0.5)"
    assert MS.hcp_label("home", 0.0) == "Home (0)" and MS.hcp_label("away", 2.0) == "Away (+2.0)"
    ev = {"odds": {"ahLadder": {"0.25": {"home": 1.9, "away": 1.95}},
                   "allMarkets": [{"name": "Handicap", "specifier": "hcp=0.25", "outcomes": [
                       {"desc": "Home (+0.25)", "odds": "1.9"}, {"desc": "Away (-0.25)", "odds": "1.95"}]}]}}
    assert MS.ah_sign_proof(ev)["label_ok"]


# ── §4.7 push-aware conditional p ────────────────────────────────────────────
def test_push_aware_conditional_p_on_dnb():
    ev = {"eventId": "x", "odds": {"allMarkets": [
        {"name": "Draw No Bet", "specifier": None, "outcomes": [{"desc": "Home", "odds": "1.80"},
                                                                {"desc": "Away", "odds": "2.05"}]}]}}
    fams = {SF.SEASON: dict(lh=1.6, la=1.0, w=0.5), SF.RECENT: dict(lh=1.3, la=1.1, w=0.7)}
    grids = {k: MS.family_grids(v["lh"], v["la"], -0.1, 0.45) for k, v in fams.items()}
    cands = {c["market_id"]: c for c in MS.score_fixture(ev, fams, grids, reference=True)}
    c = cands["dnb_h"]
    for k, (G, _, _) in grids.items():
        win, push = MS.p_side(G, "home"), np.trace(G)
        assert c["per_raw"][k] == pytest.approx(win / (1 - push), abs=1e-15)
    wsum = 0.5 + 0.7
    assert c["push"] == pytest.approx(sum(np.trace(grids[k][0]) * fams[k]["w"] for k in fams) / wsum)
    assert c["p_raw"] == pytest.approx(sum(c["per_raw"][k] * fams[k]["w"] for k in fams) / wsum)


# ── §8.1 restricted detection ────────────────────────────────────────────────
@pytest.mark.parametrize("cat,side,want", [
    ("Over/Under", "Under 2.5", True), ("Home O/U", "Under 0.5", False), ("Away O/U", "Under 1.5", True),
    ("GG/NG", "No", True), ("Home Team Or Over", "Home or Over 2.5 - No", True),
    ("Away Team Or Over", "Away or Over 2.5 - No", True), ("Draw Or Over", "Draw or Over 2.5 - No", True),
    ("Over/Under", "Over 2.5", False), ("Both Halves Under 1.5", "No", False),
    ("Home Team Or Over", "Home or Over 2.5", False), ("Draw No Bet", "Home", False),
    ("Asian Handicap", "Away (+1)", False),
])
def test_restricted_detection(cat, side, want):
    assert D.is_restricted(cat, side) is want


# ── §7 gates, §8 choice ──────────────────────────────────────────────────────
def _c(tk, green, app, opp=(), edge=0.05, p=0.6, restricted=False, cat=None, selectable=True, banker=False):
    cat = cat or tk.split(" ")[0]
    c = dict(type_key=tk, cat=cat, side=tk, green=list(green), applicable=list(app), opposing=list(opp),
             edge=edge, p=p, restricted=restricted, selectable=selectable, odds=1.8, fair=p - edge)
    c["share"] = len(c["green"]) / len(c["applicable"])
    if banker:
        # WP1: the normative pools hold only banker-eligible candidates
        # (odds 1.25-1.65, p_vote >= 0.80, vote edge >= edge_min, 0 opposing).
        c.update(odds=1.50, p_vote=0.85, edge_vote=0.05)
    return c


A4 = ["Season", "Recent5", "H2H", "Table"]


# [2026-10-15.1 §23] The legacy single-pick choice (best_of / K_m, banker pool, AH pivot
# steps a-d, RESTRICTED_NO_PIVOT) survives ONLY in the reference profile (plan B1/B8);
# the live (seven) choice is `_choose_seven` (eligible pool, min by R, no pivot).
# These tests therefore pin the REFERENCE profile; the live primitives are pinned below
# and in test_method_amendments_23.py.
def test_strong_beats_edge_and_canonical_tie_break():
    hi_edge = _c("DNB Away", A4[:3], A4, edge=0.14, banker=True)
    more_flags = _c("DC X2", A4, A4, edge=0.04, banker=True)
    ch = D.choose([hi_edge, more_flags], D._profile_cfg("reference"))
    assert ch["pick"] is more_flags and ch["tier"] == "STRONG"
    a, b = _c("A x", A4[:3], A4, edge=0.05, banker=True), _c("B x", A4[:3], A4, edge=0.05, banker=True)
    assert D.choose([a, b], D._profile_cfg("reference"))["pick"] is a          # earlier wins


def test_supported_only_when_no_strong():
    s = _c("O 2.5", ["Season", "Recent5"], ["Season", "Recent5"], banker=True)
    ch = D.choose([s], D._profile_cfg("reference"))
    assert ch["tier"] == "SUPPORTED"
    assert not D.is_supported(_c("x", A4[:3], A4))               # STRONG, not SUPPORTED


def test_pivot_to_ah_then_restricted_no_pivot():
    under = _c("Over/Under Under 2.5", A4, A4, edge=0.08, restricted=True, cat="Over/Under", banker=True)
    ah = _c("Asian Handicap Away (+1)", A4[:3], A4, edge=0.04, cat="Asian Handicap", banker=True)
    dc = _c("Double Chance Draw or Away", A4, A4, edge=0.05, cat="Double Chance", banker=True)
    cfg = D._profile_cfg("reference")
    ch = D.choose([under, dc, ah], cfg)
    assert ch["pick"] is ah and ch["pivot"] == {"from_type_key": "Over/Under Under 2.5", "step": "a"}
    ch = D.choose([under, dc], cfg)
    assert ch["pick"] is dc and ch["pivot"]["step"] == "b"
    ch = D.choose([under], cfg)
    assert ch["pick"] is None and ch["reason"] == "RESTRICTED_NO_PIVOT"


def test_no_bet_reasons_and_why_rejected_order():
    cfg = D._profile_cfg("reference")
    veto = _c("AH Away (+1)", A4, A4, edge=0.32)
    ch = D.choose([veto], cfg)
    assert ch["reason"] == "DATA_DISAGREEMENT"
    assert ch["closest"]["why_rejected"] == ["VETO(|edge|>0.15)"]
    bad = _c("x", ["Season"], A4, opp=["H2H"], edge=0.01, p=0.4)
    assert D.why_rejected(bad) == ["OPPOSING(1)", "FLAGS(1 of 4)", "EDGE(<0.03)", "P(<0.50)"]
    ch = D.choose([bad], cfg)
    assert ch["reason"] == "NO_MARKET_PASSES" and ch["closest"]["why_rejected"][0] == "OPPOSING(1)"
    ch = D.choose([_c("y", A4, A4, selectable=False)], cfg)
    assert ch["reason"] == "NO_MARKET_PASSES" and ch["closest"] is None
    assert set(D.NO_BET_REASONS) == {"BETTING_CLOSED", "INSUFFICIENT_DATA", "RESTRICTED_NO_PIVOT",
                                     "DATA_DISAGREEMENT", "NO_MARKET_PASSES",
                                     "DATA_ENTITY_MISMATCH"}       # §23.10 (2026-10-15.2, D4)


# [2026-10-15.1 §7.4] live choice: eligible pool, min by R, never a pivot or RESTRICTED_NO_PIVOT.
def _live(market_id, tk, green, app, edge=0.05, p=0.6, cat=None, odds=1.8):
    c = _c(tk, green, app, edge=edge, p=p, cat=cat, banker=False)
    c.update(market_id=market_id, odds=odds, p_vote=p, edge_vote=edge, fair=p - edge,
             green_groups=list(green), group_share=len(green) / len(app), floor_ok=True,
             sop_ok=True, direction_ok=True, team_gate_ok=True)
    return c


def test_live_choice_ranks_by_flags_then_edge_not_odds_and_never_pivots():
    cfg = D._profile_cfg("normative")
    assert cfg["seven"] and not cfg["reference"]
    rec = _rec(1)
    cheap = _live("ou_o25", "Over/Under Over 2.5", A4[:3], A4, edge=0.14, odds=1.30)
    flags = _live("ou_o15", "Over/Under Over 1.5", A4, A4, edge=0.04, odds=2.50)
    ch = D.choose([cheap, flags], cfg, rec=rec)
    assert ch["pick"] is flags and ch["tier"] == "STRONG" and ch["pivot"] is None
    # A market outside `allowed_markets.ids` is never eligible and never pivots
    # to anything. Correct Score is such a market. [2026-10-22 CP-1] `dnb_h`
    # stood in this slot and made the test red on main: the 2026-10-21 owner
    # activation put dnb_h inside `allowed_markets.ids`
    # (contract/method_params.json, `allowed_markets._doc`), so the "retired /
    # banned" premise asserted the opposite of the contract. The example is
    # replaced, and the contract itself is now asserted below so it cannot
    # drift silently again.
    cs = _live("cs_2_1", "Correct Score 2-1", A4, A4)
    ah = _live("ah_a1", "Asian Handicap Away (+1)", A4, A4, cat="Asian Handicap")
    ch = D.choose([cs, ah], cfg, rec=rec)
    assert ch["pick"] is None and ch["reason"] == "NO_MARKET_PASSES" and ch["closest"] is None
    assert D._is_allowed_id("dnb_h") and not D._is_allowed_id("cs_2_1")


def test_live_under_35_is_pickable_and_veto_gap_reports_data_disagreement():
    cfg = D._profile_cfg("normative")
    rec = _rec(1)
    u35 = _live("ou_u35", "Over/Under Under 3.5", A4, A4)           # plan B12: Under 3.5 ships
    assert D.choose([u35], cfg, rec=rec)["pick"] is u35
    wide = _live("ou_o25", "Over/Under Over 2.5", A4, A4, edge=0.32, p=0.9)
    ch = D.choose([wide], cfg, rec=rec)
    assert ch["pick"] is None and ch["reason"] == "DATA_DISAGREEMENT"
    assert ch["closest"]["why_rejected"] == ["VETO(|edge|>0.15)"]


# ── §9.3 rank key ────────────────────────────────────────────────────────────
def _rec(i, goal_rich=False, senior=True, dq=1.0):
    return dict(eventId=str(i), labels=dict(goal_rich=goal_rich, senior=senior), dq=dict(score=dq))


def test_rank_key_order_normative_and_reference():
    cfg = D._profile_cfg("normative")
    items = [
        (_rec(0, senior=False), _c("t", A4[:3], A4, edge=0.14)),          # thin, 3 flags
        (_rec(1), _c("s", A4[:3], A4, edge=0.04)),                         # senior, 3 flags
        (_rec(2, goal_rich=True), _c("g", A4[:3], A4, edge=0.031)),        # goal-rich, 3 flags
        (_rec(3), _c("f", A4, A4, edge=0.031)),                            # 4 flags
        (_rec(4, dq=0.9), _c("s2", A4[:3], A4, edge=0.04)),                # equal but DQ lower
        (_rec(5), _c("s3", A4[:3], A4, edge=0.04)),                        # exact tie with #1
    ]
    order = [r["eventId"] for r, _ in D._rank(items, cfg)]
    assert order == ["3", "2", "1", "5", "4", "0"]
    ref = [r["eventId"] for r, _ in D._rank(items, D._profile_cfg("reference"))]
    assert ref == ["3", "0", "1", "4", "5", "2"]


def test_cap_walk_skips_thirteenth_of_a_type():
    cfg = D._profile_cfg("normative")
    items = [(_rec(i), dict(cap_type="Double Chance|")) for i in range(14)] + [(_rec(99), dict(cap_type="AH"))]
    out = D.cap_walk(items, 39, cfg)
    assert len(out) == 13 and out[-1][0]["eventId"] == "99"
    assert len(D.cap_walk(items, None, D._profile_cfg("reference"))) == 15


# ── §6.3 calibration tie-break / §6.5 quantisation ───────────────────────────
def test_calibration_first_minimum_wins(monkeypatch):
    monkeypatch.setattr(SC, "_comb", lambda fams, P, fn: 0.5)      # every triple has the same err
    cal = SC.calibrate([({}, 0.4, 0.25, 0.55)])
    c = METHOD_PARAMS["calibration"]
    assert (cal["H"], cal["rho"], cal["S"]) == (c["H_grid"][0], c["rho_grid"][0], c["S_grid"][0])


def test_q3_is_numpy_round_half_even_before_offset():
    assert SC.q3(0.1235) == float(np.round(0.1235, 3))
    assert SC.q3(0.0005) == 0.0 and SC.q3(0.0015) == 0.002
    c = dict(per_raw={"Season": 0.68789}, p_raw=0.63367, fair=0.52)
    SC.apply_debias(c, 0.005)
    assert c["per"]["Season"] == 0.688 - 0.005 and c["p"] == 0.63367 - 0.005


def test_universe_restricted_flag_is_not_overwritten_by_the_regex(monkeypatch):
    # [fix 11] a candidate whose universe row is restricted keeps that flag even when
    # is_restricted(cat, side) does not match its cat/side.
    import gzip
    import json
    from datetime import datetime, timezone
    from pathlib import Path
    fx = (Path(__file__).resolve().parents[2] / "docs" / "evidence" / "directive" / "2026-10-09"
          / "sportybet_sidecar_2026-10-09.json.gz")
    if not fx.exists():
        pytest.skip("frozen 2026-10-09 sidecar not present")
    with gzip.open(fx, "rt", encoding="utf-8") as fh:
        events = json.load(fh)["events"][:40]
    real = MS.score_fixture

    def flagged(ev, fams, grids, reference=False, **kw):
        out = real(ev, fams, grids, reference=reference, **kw)
        for c in out:
            if c["cat"] == "Over/Under" and c["side"].startswith("Over"):
                c["restricted"] = True
        return out

    monkeypatch.setattr(MS, "score_fixture", flagged)
    now = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)
    cands = [c for r in D.run_method(events, now, profile="normative")["records"] for c in r["candidates"]]
    over = [c for c in cands if c["cat"] == "Over/Under" and c["side"].startswith("Over")]
    assert over and not D.is_restricted("Over/Under", over[0]["side"])
    assert all(c["restricted"] for c in over)
