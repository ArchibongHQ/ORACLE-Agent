"""Tests for tools/hfpts_calibration.py on synthetic data only (fast, no live files)."""
import json
from datetime import date, timedelta

import numpy as np
import pytest

from tools import hfpts_calibration as hc

try:
    import sklearn  # noqa: F401
    HAS_SKLEARN = True
except ImportError:  # optional: only the isotonic option needs it
    HAS_SKLEARN = False
needs_sklearn = pytest.mark.skipif(not HAS_SKLEARN, reason="scikit-learn not installed (isotonic option)")
ISO = pytest.param("isotonic", marks=needs_sklearn)

GRID = np.linspace(0.0005, 0.9995, 4001)


def _sim(n, a, b, seed=0, lo=0.05, hi=0.99):
    rng = np.random.default_rng(seed)
    p = rng.uniform(lo, hi, n)
    q = hc._expit(a + b * hc._logit(p))
    return p, (rng.random(n) < q).astype(float)


def _rows(fam, p, y, eid0=0, per_fix=4):
    return [(fam, float(pi), bool(yi), eid0 + i // per_fix) for i, (pi, yi) in enumerate(zip(p, y))]


def _monotone(maps, fam):
    out = hc.apply_vec(maps, fam, GRID)
    assert np.all(np.diff(out) >= -1e-15), fam
    assert out.min() >= hc.LO and out.max() <= hc.HI
    for x in (0.3, 0.9, 0.97):
        assert hc.apply_map(maps, fam, x) == pytest.approx(float(hc.apply_vec(maps, fam, [x])[0]))
    return out


def test_logit_recovers_known_params():
    p, y = _sim(60000, 0.3, 1.25, seed=1)
    m = hc._fit_logit(p, y)
    assert m["params"][0] == pytest.approx(0.3, abs=0.06)
    assert m["params"][1] == pytest.approx(1.25, abs=0.06)
    p, y = _sim(60000, 0.0, 1.0, seed=2)
    a, b = hc._fit_logit(p, y)["params"]
    assert abs(a) < 0.05 and b == pytest.approx(1.0, abs=0.05)


def test_logit_rejects_non_positive_slope():
    rng = np.random.default_rng(3)
    p = rng.uniform(0.1, 0.9, 5000)
    y = (rng.random(5000) < 1 - p).astype(float)
    assert hc._fit_logit(p, y) == {"kind": "identity"}


@pytest.mark.parametrize("kind", ["identity", "logit", ISO])
def test_monotone_own_pooled_and_passthrough(kind):
    big_p, big_y = _sim(20000, 0.4, 1.3, seed=4)
    thin_p, thin_y = _sim(12000, -0.2, 0.8, seed=5, hi=0.85)  # no rows at p >= 0.90
    small_p, small_y = _sim(400, 1.0, 1.0, seed=6)
    rows = (_rows("big", big_p, big_y) + _rows("thin", thin_p, thin_y, eid0=10**6)
            + _rows("small", small_p, small_y, eid0=2 * 10**6))
    maps = hc.fit_maps(rows, kind=kind, min_fixtures=2000, min_top_rows=500)
    assert maps["families"]["big"]["source"] == "own" and maps["families"]["big"]["top"] == "own"
    assert maps["families"]["thin"]["top"] == "pooled"
    assert maps["families"]["small"]["source"] == "pooled"
    for fam in ("big", "thin", "small", "unknown"):
        _monotone(maps, fam)
    # pass-through case: nothing anywhere at p >= 0.90
    rows2 = _rows("a", thin_p, thin_y) + _rows("b", *_sim(12000, 0.5, 1.0, seed=7, hi=0.85), eid0=10**6)
    maps2 = hc.fit_maps(rows2, kind=kind, min_fixtures=2000, min_top_rows=500)
    assert maps2["pooled"]["top"] == "identity" and maps2["families"]["a"]["top"] == "identity"
    for fam in ("a", "b", "zzz"):
        out = _monotone(maps2, fam)
        hi = GRID[GRID >= 0.95]
        assert np.all(out[GRID >= 0.95] >= np.minimum(hi, hc.HI) - 1e-12)
    json.dumps(maps), json.dumps(maps2)


def test_small_family_uses_pooled_and_thin_top_uses_pooled():
    big_p, big_y = _sim(20000, 0.4, 1.3, seed=8)
    thin_p, thin_y = _sim(12000, -1.0, 0.6, seed=9, hi=0.85)
    rows = _rows("big", big_p, big_y) + _rows("thin", thin_p, thin_y, eid0=10**6) + [("tiny", 0.5, True, -1)]
    maps = hc.fit_maps(rows, kind="logit")
    assert hc.apply_map(maps, "tiny", 0.6) == hc.apply_map(maps, hc.POOLED, 0.6)
    assert hc.apply_map(maps, "nope", 0.6) == hc.apply_map(maps, hc.POOLED, 0.6)
    # above the join, the thin family follows pooled unless its own value at the join is higher
    own_at_top = hc._eval_base(maps["families"]["thin"], np.array([0.90]))[0]
    for x in (0.91, 0.95, 0.98):
        assert hc.apply_map(maps, "thin", x) == pytest.approx(
            min(max(hc.apply_map(maps, hc.POOLED, x), own_at_top) + hc.TIE * (x - 0.90), hc.HI))


def test_clamp():
    maps = hc.fit_maps(_rows("f", *_sim(20000, 3.0, 1.5, seed=10)), kind="logit", min_fixtures=10)
    assert hc.apply_map(maps, "f", 0.999) == hc.HI
    maps = hc.fit_maps(_rows("f", *_sim(20000, -3.0, 1.5, seed=11, lo=0.01)), kind="logit", min_fixtures=10)
    assert hc.apply_map(maps, "f", 1e-6) == hc.LO


def _days(n_days=12, n_fix=60, seed=0, start=date(2026, 10, 1)):
    rng = np.random.default_rng(seed)
    days = {}
    for i in range(n_days):
        d = (start + timedelta(days=i)).isoformat()
        legs = []
        for j in range(n_fix):
            for mid in ("1", "18", "29"):
                p = float(rng.uniform(0.3, 0.98))
                won = bool(rng.random() < hc._expit(0.3 + 1.2 * hc._logit(p)))
                legs.append({"eid": f"{d}-{j}", "mid": mid, "spec": None, "desc": "x",
                             "odds": round(1 / p, 2), "p": p, "won": won})
        days[d] = legs
    return days


@pytest.mark.parametrize("kind", ["logit", ISO])
def test_fit_from_days_ignores_as_of_and_later(kind):
    days = _days()
    as_of = "2026-10-08"
    base = hc.fit_from_days(days, as_of, kind=kind, min_fixtures=50)
    poisoned = {d: [dict(g, won=not g["won"], p=0.5) for g in legs] if d >= as_of else legs
                for d, legs in days.items()}
    again = hc.fit_from_days(poisoned, as_of, kind=kind, min_fixtures=50)
    assert again == base
    assert base["n_days"] == 7 and base["as_of"] == as_of


def test_save_load_round_trip_and_fail_open(tmp_path):
    maps = hc.fit_from_days(_days(), "2026-10-10", min_fixtures=50)
    path = tmp_path / "sub" / "maps.json"
    hc.save_maps(maps, str(path))
    assert hc.load_maps(str(path), today="2026-10-12") == maps
    assert hc.load_maps(str(path), today="2026-10-14") is None  # 4 days old > 3
    assert hc.load_maps(str(tmp_path / "missing.json")) is None
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert hc.load_maps(str(bad)) is None
    bad.write_text(json.dumps(dict(maps, version=99)), encoding="utf-8")
    assert hc.load_maps(str(bad), today="2026-10-10") is None
    for m in (None, {}, {"version": 1}, dict(maps, pooled={"kind": "logit", "params": [0, -1]})):
        assert hc.apply_map(m, "unmapped", 0.77) == 0.77


def test_compact_as_of_does_not_leak_test_day_into_training():
    days = _days()
    base = hc.fit_from_days(days, "2026-10-08", min_fixtures=50)
    compact = hc.fit_from_days(days, "20261008", min_fixtures=50)
    assert compact["n_days"] == 7 and compact["as_of"] == "2026-10-08" and compact == base
    assert hc._train_dates(sorted(days), "20261008", 120) == hc._train_dates(sorted(days), "2026-10-08", 120)


def test_load_maps_compact_today_and_future_fitted_map(tmp_path):
    maps = hc.fit_from_days(_days(), "2026-10-10", min_fixtures=50)
    path = tmp_path / "maps.json"
    hc.save_maps(maps, str(path))
    assert hc.load_maps(str(path), today="20261012") == maps
    assert hc.load_maps(str(path), today="2026-10-09") is None  # fitted after today: negative age
    assert hc.load_maps(str(path), today="20261009") is None


def test_logit_non_converged_fit_is_identity():
    p = np.linspace(0.1, 0.9, 400)
    y = (p > 0.5).astype(float)  # perfectly separable: slope diverges, Newton never settles
    assert hc._fit_logit(p, y) == {"kind": "identity"}


def test_top_band_stays_strictly_ordered_when_maps_flatten():
    own = {"kind": "logit", "params": [0.6, 1.2], "source": "own", "top": hc.POOLED}
    maps = {"version": hc.VERSION, "top": 0.90, "families": {"f": own},
            "pooled": {"kind": "identity", "source": "own", "top": "own"}}
    grid = np.linspace(0.90, 0.98, 33)
    out = hc.apply_vec(maps, "f", grid)
    assert np.all(np.diff(out) > 0) and out.max() <= hc.HI and out.min() >= hc.LO
    full = hc.apply_vec(maps, "f", GRID)
    assert np.all(np.diff(full) >= -1e-15)  # still monotone across the join


@needs_sklearn
def test_evaluate_deterministic_and_no_test_day_training(monkeypatch):
    days = _days(n_days=10, n_fix=40)
    a = hc.evaluate(days, min_train_days=7, n_boot=200, seed=3, min_fixtures=50)
    b = hc.evaluate(days, min_train_days=7, n_boot=200, seed=3, min_fixtures=50)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert a["test_dates"] == ["2026-10-08", "2026-10-09", "2026-10-10"]
    seen = []
    real = hc.fit_maps

    def spy(rows, **kw):
        seen.append((kw["as_of"], set(rows["eid"].tolist())))
        return real(rows, **kw)

    monkeypatch.setattr(hc, "fit_maps", spy)
    hc.evaluate(days, min_train_days=7, n_boot=50, seed=3, min_fixtures=50)
    codes = sorted({str(g["eid"]) for legs in days.values() for g in legs})
    for as_of, eids in seen:
        names = {codes[i] for i in eids}
        assert all(n[:10] < as_of for n in names)
    tc = a["top_check"]["logit"]
    assert tc["n_days"] == 3 and tc["ci95"][0] <= tc["won_minus_pred"] <= tc["ci95"][1]
    assert set(a["overall"]["paired_logloss_vs_identity"]) == {"logit", "isotonic"}
