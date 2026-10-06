"""DC12 looseness parameterization (python-evidence-ports plan Phase 1).

Unit matrix for `_dc12_case` + `dc12_thresholds()` + `dc12_relax_mode()`:
fade pass / fade fail (high draw, indecisive) / superiority pass-fail /
price-dominance fail / shadow tags-but-drops / on admits / env override /
invalid env fallback. Env is scrubbed per test so the matrix is hermetic.
"""

import pytest

from tools.oracle_engine.oracle_indep_run import (
    DC12_FORM_DIFF_MIN,
    DC12_GAP_MIN,
    DC12_DRAW_P_MAX,
    _dc12_case,
    dc12_relax_mode,
    dc12_thresholds,
)

DC12_VARS = ("ORACLE_DC12_DRAW_P_MAX", "ORACLE_DC12_GAP_MIN",
             "ORACLE_DC12_FORM_DIFF_MIN", "ORACLE_DC12_RELAX")


@pytest.fixture(autouse=True)
def _clean_dc12_env(monkeypatch):
    for v in DC12_VARS:
        monkeypatch.delenv(v, raising=False)


def _ctx(home5, away5, h2h=None):
    return {"form": {"home": {"last5": home5}, "away": {"last5": away5}},
            "h2h": dict(h2h) if h2h is not None else {"n": 0}}


# Decisive, low-form-diff ctx: fade-eligible on draw alone, no superiority
# (WWWLW=12pts vs WLWWL=9pts -> diff 3 < 4; gap 0.10 <= 0.30; 0 draws/10).
DECISIVE = _ctx("WWWLW", "WLWWL", {"n": 5, "n_draw": 0})
WEAK_LAMS = {"lh": 1.5, "la": 1.4}

M1 = {"id": "1", "outcomes": [{"desc": "Home", "odds": 1.8},
                              {"desc": "Draw", "odds": 3.4},
                              {"desc": "Away", "odds": 5.5}]}
# Indecisive ctx (4 draws/10, H2H 60% draws) with a real lambda gap.
INDECISIVE_GAP = _ctx("WDDLW", "LDDWL", {"n": 5, "n_draw": 3})
STRONG_LAMS = {"lh": 2.2, "la": 1.0}


def test_threshold_defaults():
    assert dc12_thresholds() == (DC12_DRAW_P_MAX, DC12_GAP_MIN, DC12_FORM_DIFF_MIN)
    assert (DC12_DRAW_P_MAX, DC12_GAP_MIN, DC12_FORM_DIFF_MIN) == (0.25, 0.30, 4)


def test_relax_mode_defaults_to_off_on_unknown(monkeypatch):
    assert dc12_relax_mode() == "off"
    monkeypatch.setenv("ORACLE_DC12_RELAX", "shadow")
    assert dc12_relax_mode() == "shadow"
    monkeypatch.setenv("ORACLE_DC12_RELAX", "ON")
    assert dc12_relax_mode() == "on"
    monkeypatch.setenv("ORACLE_DC12_RELAX", "bogus")
    assert dc12_relax_mode() == "off"


def test_fade_pass():
    ok, note = _dc12_case(DECISIVE, [], {0: 0.40, 1: 0.20, 2: 0.40},
                          1.5, WEAK_LAMS)
    assert ok is True
    assert note.startswith("DC12 fade-the-draw")


def test_fade_fail_high_draw():
    ok, note = _dc12_case(DECISIVE, [], {0: 0.325, 1: 0.35, 2: 0.325},
                          1.5, WEAK_LAMS)
    assert ok is False
    assert "no fade" in note and "no superiority" in note


def test_fade_fail_indecisive():
    ctx = _ctx("DDDDD", "DDDDD", {"n": 5, "n_draw": 3})
    ok, note = _dc12_case(ctx, [], {0: 0.40, 1: 0.20, 2: 0.40},
                          1.5, WEAK_LAMS)
    assert ok is False
    assert "no superiority" in note


def test_superiority_pass():
    ok, note = _dc12_case(INDECISIVE_GAP, [M1], {0: 0.55, 1: 0.35, 2: 0.10},
                          1.6, STRONG_LAMS, dc_fair=0.62)
    assert ok is True
    assert note.startswith("DC12 strong-side cover")


def test_superiority_fail():
    ok, note = _dc12_case(DECISIVE, [], {0: 0.325, 1: 0.35, 2: 0.325},
                          1.6, WEAK_LAMS, dc_fair=0.62)
    assert ok is False
    assert "no superiority" in note


def test_price_dominance_fail():
    ok, note = _dc12_case(INDECISIVE_GAP, [M1], {0: 0.55, 1: 0.35, 2: 0.10},
                          1.3, STRONG_LAMS, dc_fair=0.68)
    assert ok is False
    assert "side bet dominates" in note


def test_shadow_tags_but_does_not_admit(monkeypatch):
    # draw 28%: base fade bar 25% rejects, relaxed 30% would fade-pass.
    monkeypatch.setenv("ORACLE_DC12_RELAX", "shadow")
    ok, note = _dc12_case(DECISIVE, [], {0: 0.36, 1: 0.28, 2: 0.36},
                          1.5, WEAK_LAMS)
    assert ok is False
    assert note.endswith("[shadow-would-pass]")


def test_shadow_no_tag_when_base_passes(monkeypatch):
    monkeypatch.setenv("ORACLE_DC12_RELAX", "shadow")
    ok, note = _dc12_case(DECISIVE, [], {0: 0.40, 1: 0.20, 2: 0.40},
                          1.5, WEAK_LAMS)
    assert ok is True
    assert "[shadow-would-pass]" not in note


def test_on_admits(monkeypatch):
    monkeypatch.setenv("ORACLE_DC12_RELAX", "on")
    ok, note = _dc12_case(DECISIVE, [], {0: 0.36, 1: 0.28, 2: 0.36},
                          1.5, WEAK_LAMS)
    assert ok is True
    assert note.startswith("DC12 fade-the-draw")


def test_env_override_respected(monkeypatch):
    # draw 35% decisive: default bar rejects; raised bar admits.
    monkeypatch.setenv("ORACLE_DC12_DRAW_P_MAX", "0.40")
    assert dc12_thresholds()[0] == pytest.approx(0.40)
    ok, _ = _dc12_case(DECISIVE, [], {0: 0.325, 1: 0.35, 2: 0.325},
                       1.5, WEAK_LAMS)
    assert ok is True


def test_invalid_env_falls_back_safely(monkeypatch):
    monkeypatch.setenv("ORACLE_DC12_DRAW_P_MAX", "bogus")
    monkeypatch.setenv("ORACLE_DC12_GAP_MIN", "NaN")
    monkeypatch.setenv("ORACLE_DC12_FORM_DIFF_MIN", "")
    assert dc12_thresholds() == (0.25, 0.30, 4)
    ok, note = _dc12_case(DECISIVE, [], {0: 0.325, 1: 0.35, 2: 0.325},
                          1.5, WEAK_LAMS)
    assert ok is False
    assert "no superiority" in note
