"""Fix plan 2026-11-23, PR 3 (issues 1, 2, 5, 6, 9): blend with the fair price, family map flag, leg gate, minimum
games for ranked slips, corner shrink + cap, xG provenance on the leg. No network, no files written.

Run: python -m pytest tools/test_stats_v1_fix_2026_11_23.py -q -p no:cacheprovider --basetemp=.tmp/pt
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_slips_stats as SS
from tools import hfpts_stats_story as S
from tools.hfpts_model_v7 import shrunk_rate
from tools.test_hfpts_stats_story import CONTRACT, block, row, snapshot  # noqa: F401 (fixture)

SC = dict(S.DEFAULT_STATS)


# ------------------------------------------------------------------ issue 1: blend + family map
def test_final_p_is_a_linear_pool_and_needs_a_price(monkeypatch):
    monkeypatch.delenv("ORACLE_STATS_FAMILY_MAPS", raising=False)
    q, pb, mapped = S.final_p(0.8, 0.6, "totals", None, 0.5)
    assert q == pytest.approx(0.7) and pb == pytest.approx(0.7) and not mapped
    assert S.final_p(0.8, None, "totals", None, 0.5) == (0.8, None, False)


def test_family_map_only_when_flag_on_and_fail_open(monkeypatch):
    maps = {"version": 1, "top": 0.99, "pooled": {"kind": "logit", "params": [0.0, 2.0], "source": "own", "top": "own"},
            "families": {}}
    monkeypatch.setenv("ORACLE_STATS_FAMILY_MAPS", "off")
    assert S.final_p(0.8, 0.6, "totals", maps, 0.5)[0] == pytest.approx(0.7)
    monkeypatch.setenv("ORACLE_STATS_FAMILY_MAPS", "on")
    q, pb, mapped = S.final_p(0.8, 0.6, "totals", maps, 0.5)
    assert mapped and pb == pytest.approx(0.7) and q > 0.7               # logit slope 2 pushes 0.7 outward
    q, _, _ = S.final_p(0.8, 0.6, "totals", {"version": 99}, 0.5)        # broken maps pass the blend through
    assert q == pytest.approx(0.7)


def test_blend_weight_env_overrides_config_and_clamps(monkeypatch):
    monkeypatch.delenv("ORACLE_STATS_BLEND_W", raising=False)
    assert S.blend_weight({"blend_w": 0.3}) == 0.3
    monkeypatch.setenv("ORACLE_STATS_BLEND_W", "1.7")
    assert S.blend_weight({"blend_w": 0.3}) == 1.0


def test_analyse_fixture_blends_push_aware_and_keeps_raw(snapshot, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ORACLE_STATS_BLEND", "on")
    monkeypatch.delenv("ORACLE_STATS_BLEND_W", raising=False)
    checked = 0
    for e, legs in snapshot:
        out = S.analyse_fixture(e, legs, row(), CONTRACT)
        for l in out["legs"]:
            if l.get("p_stats") is None:
                continue
            if l.get("p_fair") is None:
                assert l["uncalibrated"] == "no price" and l["p_blend"] is None
                continue
            base = 0.9 if l.get("cap") else l["p_stats_raw"]
            w = S.blend_weight(CONTRACT["slips"]["stats"])
            assert w == 0.2 and l["blend_w"] == w
            assert l["p_stats"] == pytest.approx(w * base + (1 - w) * l["p_fair"], abs=2e-6)
            assert l["p_stats_win"] == pytest.approx(l["p_stats"] * (1 - l["p_stats_push"]), abs=2e-6)
            assert l["ev"] == pytest.approx(float(l["odds"]) * l["p_stats_win"] + l["p_stats_push"] - 1, abs=1e-5 * float(l["odds"]) + 1e-5)
            checked += 1
    assert checked > 50


def test_blend_off_leaves_the_model_chance(snapshot, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ORACLE_STATS_BLEND", "off")
    e, legs = max(snapshot, key=lambda x: len(x[1]))
    out = S.analyse_fixture(e, legs, row(), CONTRACT)
    assert not any("p_blend" in l for l in out["legs"])
    assert all(l.get("cap") for l in out["legs"] if l.get("p_stats_raw") is not None)


# ------------------------------------------------------------------ issue 2: leg gate
@pytest.mark.parametrize("p,raw,fair,ok", [
    (0.600, 0.65, 0.55, True), (0.599, 0.65, 0.55, False),               # 0.60 floor
    (0.70, 0.80, 0.650, True), (0.70, 0.80, 0.649, False),               # edge 0.15 cap (raw - fair)
    (0.33, 0.45, 0.20, False),                                           # Bayern 'Draw or Away' @4.90 shape
    (0.49, 0.49, 0.47, False),                                           # Ferroviario home 49%
    (0.54, 0.58, 0.50, False),                                           # Kibera GG-No 54%
    (0.75, 0.80, None, False),                                           # no fair price: cannot be checked
])
def test_gate_table(p, raw, fair, ok):
    assert S.gate_ok({"p_stats": p, "p_stats_raw": raw, "p_fair": fair}, SC) is ok


def test_correct_score_skips_the_floor_but_keeps_the_edge_cap():
    """Owner 2026-11-23 option B: exact scores win 10-25%, so CORRECT_SCORE is exempt from gate_min_p only."""
    cs = {"story": "CORRECT_SCORE", "p_stats": 0.12, "p_stats_raw": 0.14, "p_fair": 0.09}
    assert S.gate_ok(cs, SC)
    assert not S.gate_ok(dict(cs, p_stats_raw=0.30), SC)                       # edge 0.21 > 0.15
    assert not S.gate_ok(dict(cs, story="GOALS"), SC)                           # other stories keep the floor
    assert not S.gate_ok(cs, dict(SC, gate_floor_exempt_stories=[]))            # rollback: config list empty


def test_chosen_lines_pass_the_gate_and_gate_no_bets_say_so(snapshot, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ORACLE_STATS_BLEND", "on")
    reasons = []
    for e, legs in snapshot:
        out = S.analyse_fixture(e, legs, row(), CONTRACT)
        if out["chosen"]:
            # the invariant is "a chosen line passes the gate OF THE CONFIG THAT CHOSE IT"; the
            # contract's gate was opened on 2026-11-28, so the old default gate no longer applies.
            assert S.gate_ok(out["chosen"], S._cfg(CONTRACT)[0]) and not out["chosen"].get("gate_fail")
        else:
            reasons.append(out["no_bet_reason"])
        assert out["gate_failed_legs"] == sum(1 for l in out["legs"] if l.get("gate_fail"))
    assert all(r.startswith("gate:") for r in reasons if "gate" in r)


def test_gate_falls_back_to_the_next_line():
    good = {"p_stats": 0.72, "p_stats_raw": 0.75, "p_fair": 0.69, "delta_p": 0.03}
    bad = {"p_stats": 0.80, "p_stats_raw": 0.99, "p_fair": 0.61, "delta_p": 0.19}
    cands = [l for l in (bad, good) if S.gate_ok(l, SC)]
    assert S.best_line(cands, 0.03) is good


def test_gate_rollback_values_pass_everything_priced():
    off = dict(SC, gate_min_p=0, gate_max_edge=1)
    assert S.gate_ok({"p_stats": 0.1, "p_stats_raw": 0.9, "p_fair": 0.05}, off)
    # an unpriced leg (player shots, no fair price) fails the live gate, and passes only on the real rollback
    unpriced = {"p_stats": 0.7, "p_stats_raw": 0.7, "p_fair": None}
    assert not S.gate_ok(unpriced, SC) and S.gate_ok(unpriced, off)


def test_value_badge_uses_the_raw_edge_not_the_blended_one():
    """[review P2] delta_p = w * raw edge; the 0.15 gate cap kept it under 0.04 / w, so the badge never fired."""
    leg = {"p_stats": 0.70, "p_stats_raw": 0.76, "p_fair": 0.69}
    raw_edge = leg["p_stats_raw"] - leg["p_fair"]
    assert raw_edge >= SC["badge_value_dp"] and S.gate_ok(leg, SC)


# ------------------------------------------------------------------ issue 6: minimum games
def test_played_min_reads_both_sides():
    assert S.played_min(row(nh=10, na=4)) == 4
    assert S.played_min({"venue_home": {}, "venue_away": {}}) is None


@pytest.mark.parametrize("pm,ok", [(None, False), (0, False), (4, False), (5, True), (20, True)])
def test_ranked_ok_boundary(pm, ok):
    assert SS.ranked_ok({"played_min": pm}, {"min_played": 5}) is ok
    assert SS.ranked_ok({"played_min": pm}, {"min_played": 0})       # rollback


def test_thin_fixture_is_market_only_and_out_of_every_ranked_slip(snapshot, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ORACLE_STATS_BLEND", "on")
    chosen = []
    for i, (e, legs) in enumerate(snapshot):
        out = S.analyse_fixture(e, legs, row(nh=4 if i % 2 else 10), CONTRACT)
        if out["chosen"]:
            chosen.append(out["chosen"])
    thin = [c for c in chosen if c.get("tier") == "market-only"]
    assert thin and all(c["played_min"] == 4 for c in thin)
    live = list(S.STORIES)
    best, _ = SS.build_best(chosen, live, {"max_legs": 40, "min_played": 5})
    assert best and not {c["eventId"] for c in thin} & {r["eventId"] for r in best}
    for s in S.STORIES:
        assert not {c["eventId"] for c in thin} & {r["eventId"] for r in SS.build_story(chosen, s, {"min_played": 5})[0]}


# ------------------------------------------------------------------ issue 9: corners
def test_corner_rates_shrink_with_12_other_counts_with_6():
    r = row()
    avg = {"corners": 5.0, "shots": 12.0}
    for b in (r["venue_home"], r["venue_away"]):
        for k in ("corners_for", "corners_against", "shots_for", "shots_against"):
            b["last10"][k + "_n"] = 5
    mu_c = S.count_means(r, avg, "corners")
    hf = shrunk_rate(5.5, 5, 5.0, 12)
    aa = shrunk_rate(4.2, 5, 5.0, 12)
    from tools.hfpts_model_v7 import count_lambda
    assert mu_c[0] == pytest.approx(count_lambda(hf, aa, 5.0))
    mu_s = S.count_means(r, avg, "shots")
    assert mu_s[0] == pytest.approx(count_lambda(shrunk_rate(13.0, 5, 12.0, 6), shrunk_rate(11.0, 5, 12.0, 6), 12.0))


def test_corner_legs_capped_at_090_and_tagged(snapshot, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ORACLE_STATS_BLEND", "off")
    r = row()
    for b in (r["venue_home"], r["venue_away"]):
        b["last10"].update(corners_for=12.0, corners_against=11.0)
    seen = 0
    for e, legs in snapshot:
        for l in S.analyse_fixture(e, legs, r, CONTRACT)["legs"]:
            if l.get("story") == "CORNERS" and l.get("p_stats") is not None:
                assert l["p_stats"] <= 0.90 + 1e-9
                if l.get("cap"):
                    assert l["cap"] == "corner_0.90" and l["p_stats_raw"] > 0.90 and l["p_stats"] == 0.9
                    seen += 1
    assert seen


# ------------------------------------------------------------------ issue 5: xG provenance on the leg
@pytest.mark.parametrize("kinds,src", [(["real", "real"], "measured"), (["real", "copied"], "derived"),
                                       (["mirrored", "mirrored"], "derived"), (["proxy_shots", "real"], "derived"),
                                       (["none", None], "none"), (["real", "none"], "measured")])
def test_xg_source(kinds, src):
    assert S.xg_source(kinds) == src


def test_leg_report_carries_provenance_and_played_min(snapshot):  # noqa: F811
    r = row()
    r["venue_home"]["last10"].update(xg_kind="copied", xg_w=0.0)
    e, legs = snapshot[0]
    out = S.analyse_fixture(e, legs, r, CONTRACT)
    assert out["xg_source"] == "derived" and out["played_min"] == 10
    leg = next(l for l in out["legs"] if l.get("p_stats") is not None)
    rep = SS.view(dict(leg, eventId="x", key="k"))["stats"]
    assert rep["xg_source"] == "derived" and rep["played_min"] == 10 and rep["xg_kind"]["home"] == "copied"


def test_replay_gate_arms_lin50_map_logit50():
    from tools import stats_v1_calibration_wf as W
    rows = [{"p": 0.95, "p_fair": 0.70, "story": "CORNERS", "fam": "corners"},
            {"p": 0.80, "p_fair": 0.60, "story": "GOALS", "fam": "totals"}]
    assert list(W.predict({}, "lin50", rows)) == pytest.approx([0.80, 0.70])      # corner capped at 0.90 first
    assert list(W.predict({}, "lin20", rows)) == pytest.approx([0.74, 0.64])
    assert list(W.predict({}, "lin50_map", rows)) == pytest.approx([0.80, 0.70])  # no maps: the blend
    maps = {"version": 1, "top": 0.99, "pooled": {"kind": "logit", "params": [0.0, 2.0], "source": "own", "top": "own"},
            "families": {}}
    q = W.predict({}, "lin50_map", rows, maps)
    assert q[0] > 0.80 and q[1] > 0.70
    z = W.predict({}, "logit50", rows)
    assert z[1] == pytest.approx(1 / (1 + ((0.2 / 0.8) * (0.4 / 0.6)) ** 0.5))


def test_mirrored_block_lambda_equals_goals_only():
    from tools import hfpts_cs_model as C
    b = block(1.8, 0.9, 10)
    goals_only = dict(b, last10=dict(b["last10"], xg_src="none"))
    mir = dict(b, last10=dict(b["last10"], xg_src="proxy_shots", xg_kind="mirrored", xg_w=0.0))
    assert C.blended(mir, "gf", "xg_for") == C.blended(goals_only, "gf", "xg_for")
