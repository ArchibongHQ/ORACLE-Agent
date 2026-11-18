"""v7 Multiscore model (tools/hfpts_multiscore_v7.py) and its wiring into hfpts_slips_v7.build_multiscore.

Run: python -m pytest tools/test_hfpts_multiscore_v7.py -q --basetemp=.tmp/pt_m
"""
import gzip
import json
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_multiscore_v7 as MS  # noqa: E402
from tools import hfpts_slips_v7 as S7  # noqa: E402
from tools.settlement.grading import MULTISCORE_LABELS, grade_multiscore  # noqa: E402

SNAP = Path(__file__).resolve().parent / "testdata" / "v6_engine_2026-11-12.json.gz"


@pytest.fixture(scope="module")
def slate():
    from tools.hfpts_pool_v6 import pool_event_v6
    with gzip.open(SNAP, "rt", encoding="utf-8") as f:
        events = json.load(f)["events"]
    out = {}
    for e in events:
        legs, _, _ = pool_event_v6(e)
        out[f"{e['home']} v {e['away']}"] = [dict(r, senior=True) for r in legs]
    return out


def _ms_only(legs):
    return [r for r in legs if r["mid"] == "551"]


def _max_move(fm):
    return max(abs(g["chance"] - g["p_price"]) for g in fm["groups"])


# ------------------------------------------------------------------ grid
def test_score_grid_sums_to_one_and_every_score_is_in_exactly_one_group():
    for lh, la, rho in ((0.4, 3.2, 0.0), (1.5, 1.1, -0.1), (2.6, 0.7, -0.15)):
        g = MS.grid(lh, la, rho)
        assert abs(sum(g) - 1) < 1e-12 and min(g) >= 0
        assert abs(sum(MS.group_sums(g)) - 1) < 1e-12
    for i, (h, a) in enumerate(MS.CELLS):
        assert grade_multiscore(h, a, MULTISCORE_LABELS[MS.CELL_GROUP[i]]) == "win"


def test_fit_recovers_known_rates():
    g = MS.grid(1.8, 0.9, -0.1)
    targets = [(MS._mask(p), sum(g[i] for i in MS._mask(p))) for p in
               (lambda h, a: h > a, lambda h, a: h == a, lambda h, a: h + a > 2.5, lambda h, a: h + a > 1.5,
                lambda h, a: h > 0 and a > 0, lambda h, a: h > 1.5)]
    lh, la, rho, rmse = MS.fit(targets)
    assert abs(lh - 1.8) < 0.05 and abs(la - 0.9) < 0.05 and rho in MS.RHOS and rmse < 2e-3


# ------------------------------------------------------------------ fixture model on the real 12 Nov slate
def test_worked_example_england_czechia(slate):
    fm = MS.fixture_model(slate["England v Czechia"])
    assert fm["source"] == "grid+goals" and fm["n_targets"] >= 10 and fm["fit_rmse"] < 0.02
    assert fm["lam_home"] > 2 * fm["lam_away"]                     # England are strong favourites
    assert abs(sum(g["chance"] for g in fm["groups"]) - 1) < 1e-9
    assert abs(sum(g["p_price"] for g in fm["groups"]) - 1) < 1e-9
    assert 0.25 < fm["margin_551"] < 0.40                           # the measured Multiscore margin
    best = max(fm["groups"], key=lambda g: g["chance"])
    assert best["label"] == "1:0, 2:0 or 3:0" and fm["scores"][0]["score"] == "2-0"
    assert not any(g["value_ok"] for g in fm["groups"])             # no value at this margin, reported as such
    assert _max_move(fm) <= MS.CAP + 1e-12


def test_every_slate_fixture_sums_to_one_and_respects_the_cap(slate):
    n = 0
    for legs in slate.values():
        fm = MS.fixture_model(legs)
        if fm is None:
            continue
        n += 1
        assert abs(sum(g["chance"] for g in fm["groups"]) - 1) < 1e-9
        assert _max_move(fm) <= MS.CAP + 1e-12
        assert all(g["uncertainty"] > 0 and math.isfinite(g["edge"]) for g in fm["groups"])
    assert n >= 10


def test_model_equals_price_without_goals_data(slate):
    fm = MS.fixture_model(_ms_only(slate["England v Czechia"]))
    assert fm["source"] == "price" and fm["w_grid"] == 0.0
    assert all(abs(g["chance"] - g["p_price"]) < 1e-12 for g in fm["groups"])
    assert fm["scores"][0]["chance"] == pytest.approx(fm["scores"][0]["price"])


def test_cap_binds_when_the_goals_data_disagrees(slate):
    legs = _ms_only(slate["England v Czechia"]) + [r for r in slate["Bonaire v Cuba"] if r["mid"] != "551"]
    fm = MS.fixture_model(legs)                                     # England's prices, an away-favourite goals fit
    assert fm["source"] == "grid+goals" and fm["t_cap"] < 1
    assert _max_move(fm) == pytest.approx(MS.CAP)
    tight = MS.fixture_model(legs, {"cap": 0.01})
    assert _max_move(tight) == pytest.approx(0.01)


def test_model_fair_chance_on_goals_legs_moves_the_grid(slate):
    legs = slate["England v Czechia"]
    base = MS.fixture_model(legs)
    bumped = [dict(r, fair_chance=min(0.95, r["p_mkt"] + 0.08)) if r["key"] == "18|O|2.5" else r for r in legs]
    fm = MS.fixture_model(bumped)
    assert fm["n_model_targets"] == 1 and fm["lam_home"] + fm["lam_away"] > base["lam_home"] + base["lam_away"]


def test_deterministic(slate):
    legs = slate["Montenegro v Latvia"]
    assert MS.fixture_model(legs) == MS.fixture_model(list(legs))
    assert MS.annotate(legs) == MS.annotate(list(legs))


def test_missing_inputs_fall_back(slate):
    ms = _ms_only(slate["England v Czechia"])
    assert MS.fixture_model(ms[:10]) is None                        # one outcome missing
    renamed = [dict(r, key=f"551|{i}", book_as={}) for i, r in enumerate(ms)]
    assert MS.fixture_model(renamed) is None                        # labels not recognised
    assert MS.fixture_model([dict(ms[0], odds=float("nan"))] + ms[1:]) is None
    same = MS.annotate(renamed)
    assert all(a is b for a, b in zip(same, renamed))


# ------------------------------------------------------------------ slip wiring
def test_build_multiscore_uses_the_grid_and_says_no_value(slate):
    legs = [r for legs in slate.values() for r in legs]
    out, reason = S7.build_multiscore(legs)
    assert len(out) >= 10 and all(r["mid"] == "551" for r in out)
    assert len({r["eventId"] for r in out}) == len(out)
    assert [round(r["p_win"], 3) for r in out] == sorted((round(r["p_win"], 3) for r in out), reverse=True)
    v = out[0]["v7"]
    assert v["fair_source"] == "grid" and v["reliability"] is None and v["edge"] is not None
    assert any(line["text"].startswith("proposed score ") for line in v["evidence_lines"])
    assert "not a value bet" in reason and "price-only" in reason
    json.dumps(out, allow_nan=False)                                # the method writer's setting
    ann = MS.annotate(legs)
    for r in out:                                                   # each pick is its fixture's likeliest group
        group = [x for x in ann if x["mid"] == "551" and x["eventId"] == r["eventId"]]
        assert r["p_win"] == pytest.approx(max(x["fair_chance"] for x in group))


def test_build_multiscore_falls_back_to_the_price_rule_when_the_module_raises(slate, monkeypatch):
    legs = [r for legs in slate.values() for r in legs]

    def boom(*a, **k):
        raise RuntimeError("model down")

    monkeypatch.setattr(MS, "annotate", boom)
    out, reason = S7.build_multiscore(legs)
    assert len(out) >= 10 and all("v7" not in r for r in out)       # v6 price chance, no model fields
    assert "not a value bet" not in reason


def test_slip_reason_names_value_when_present():
    assert MS.slip_reason([], "x") == "x"
    r = MS.slip_reason([{"ms_value_ok": True, "fair_source": "grid", "ms_report": {}}, {"ms_value_ok": False}])
    assert r.startswith("Multiscore: 1 of 2 listed groups show value")
