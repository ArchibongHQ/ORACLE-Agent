"""§23.15 (METHOD_VERSION 2026-10-19.2): Under 3.5 / Under 4.5 selection fixes.

Plain English: the 10-11..10-18 probe showed ORACLE's Under 3.5/4.5 picks were
games where the model's goal estimate sat furthest BELOW the bookmaker's, not
low-scoring games, and the bookmaker was right. Three rules, engine and
independent verifier alike:

1. ``LOW_ENV`` SOP screen: the leg fails unless the market fair is high enough
   (``sop.under_env.fair_min``) AND both the Season and Recent5 family totals
   are low (``sop.under_env.family_total_max``); a missing family fails.
2. ``gates.under_gap_max``: an Under whose vote gap exceeds the cap ranks at the
   cap (g -> cap, p_vote -> fair + cap).
3. A goal-rich fixture gives an Under leg no extra priority in ``rank_R``.
"""
from __future__ import annotations

import os
import random
from pathlib import Path

import pytest

from tools.oracle_verify import selection_score as VSS
from tools.oracle_verify import slips7 as VS7
from tools.oracle_verify import sop as VS
from tools.oracle_verify.data import load_params

from . import directive_select as DS
from . import market_sop as MS
from .directive import METHOD_PARAMS

P = load_params()


def _ev(rows=((1, 0),) * 5):
    """A sidecar fixture with 5 low-scoring recent rows per side (other screens pass/na)."""
    rm = {"home": [{"gf": f, "ga": a, "venue": "home"} for f, a in rows],
          "away": [{"gf": f, "ga": a, "venue": "away"} for f, a in rows]}
    return {"stats": {"recentMatchDetails": rm}}


def _fams(season=1.1 + 1.0, recent=1.0 + 1.0):
    out = {}
    if season is not None:
        out["Season"] = {"lh": season / 2, "la": season / 2, "w": 1.0, "n": 10}
    if recent is not None:
        out["Recent5"] = {"lh": recent / 2, "la": recent / 2, "w": 1.0, "n": 5}
    return out


def _both(mid, fair, fams, ev=None):
    ev = ev or _ev()
    e = MS.screen({"market_id": mid, "fair": fair}, ev, None, families=fams)
    v = VS.screen({"market_id": mid, "fair": fair}, ev, P, families=fams)
    return e, v


# ── rule 1: LOW_ENV ───────────────────────────────────────────────────────────

def test_contract_block_and_version():
    ue = METHOD_PARAMS["sop"]["under_env"]
    assert ue["enabled"] is True
    assert ue["fair_min"] == {"ou_u35": 0.69, "ou_u45": 0.76}
    assert ue["family_total_max"] == {"ou_u35": 2.6, "ou_u45": 3.0}
    assert "150" in ue["_doc"] and "no rule makes Unders profitable" in ue["_doc"]
    assert METHOD_PARAMS["gates"]["under_gap_max"] == 0.10
    assert METHOD_PARAMS["METHOD_VERSION"] == "2026-10-19.3"


@pytest.mark.parametrize("mid,fair,season,recent", [
    ("ou_u35", 0.72, 2.3, 2.4),
    ("ou_u35", 0.69, 2.6, 2.6),          # boundaries pass
    ("ou_u45", 0.80, 2.9, 3.0),
])
def test_low_env_passes_a_genuinely_low_scoring_case(mid, fair, season, recent):
    e, v = _both(mid, fair, _fams(season, recent))
    assert LOW_ENV_absent(e) and LOW_ENV_absent(v)
    assert e["detail"]["verdicts"]["LOW_ENV"] == "pass"
    assert e["detail"]["LOW_ENV"]["failed_on"] == [] == v["detail"]["under_env"]["failed_on"]


def LOW_ENV_absent(res):
    return MS.LOW_ENV not in res["reasons"]


@pytest.mark.parametrize("mid,fair,season,recent,why", [
    ("ou_u35", 0.6899, 2.0, 2.0, ["fair"]),
    ("ou_u45", 0.75, 2.0, 2.0, ["fair"]),
    ("ou_u35", 0.75, 2.61, 2.0, ["Season"]),
    ("ou_u45", 0.80, 3.2, 2.0, ["Season"]),
    ("ou_u35", 0.75, 2.0, 2.7, ["Recent5"]),
    ("ou_u45", 0.80, 2.5, 3.01, ["Recent5"]),
    ("ou_u35", 0.60, 3.0, 3.0, ["fair", "Season", "Recent5"]),
])
def test_low_env_fails(mid, fair, season, recent, why):
    e, v = _both(mid, fair, _fams(season, recent))
    for res in (e, v):
        assert res["ok"] is False
        assert MS.LOW_ENV in res["reasons"]
    assert e["detail"]["LOW_ENV"]["failed_on"] == why == v["detail"]["under_env"]["failed_on"]


@pytest.mark.parametrize("missing", ["Season", "Recent5", "both"])
def test_low_env_fails_on_a_missing_family(missing):
    fams = _fams(None if missing in ("Season", "both") else 2.0,
                 None if missing in ("Recent5", "both") else 2.0)
    e, v = _both("ou_u35", 0.75, fams)
    assert MS.LOW_ENV in e["reasons"] and VS.LOW_ENV in v["reasons"]


def test_low_env_binds_on_short_data_too():
    short = _ev(((1, 0),) * 3)
    e, v = _both("ou_u35", 0.60, _fams(), short)
    assert e["reasons"] == [MS.LOW_ENV] == v["reasons"]
    e, v = _both("ou_u35", 0.75, _fams(), short)
    assert e["ok"] is True and v["ok"] is True


@pytest.mark.parametrize("mid", ["btts_no", "bhu15_no", "ou_o25", "ou_o15", "tth_o05", "btts_yes",
                                 "tth_u15", "ou_1h_u15", "bh_u15", "cs_h"])
def test_low_env_ignores_every_other_market(mid):
    fams = _fams(4.0, 4.0)       # would fail LOW_ENV hard
    e, v = _both(mid, 0.30, fams)
    assert MS.LOW_ENV not in e["reasons"] and VS.LOW_ENV not in v["reasons"]
    assert "LOW_ENV" not in e["detail"].get("verdicts", {})


def test_low_env_off_when_disabled(monkeypatch):
    ue = dict(METHOD_PARAMS["sop"]["under_env"], enabled=False)
    monkeypatch.setitem(METHOD_PARAMS["sop"], "under_env", ue)
    Pv = dict(P, sop=dict(P["sop"], under_env=dict(P["sop"]["under_env"], enabled=False)))
    ev = _ev()
    e = MS.screen({"market_id": "ou_u35", "fair": 0.5}, ev, None, families=_fams(4.0, 4.0))
    v = VS.screen({"market_id": "ou_u35", "fair": 0.5}, ev, Pv, families=_fams(4.0, 4.0))
    assert MS.LOW_ENV not in e["reasons"] and VS.LOW_ENV not in v["reasons"]
    assert e["detail"]["verdicts"]["LOW_ENV"] == "na"


def test_low_env_na_without_a_family_view():
    # Direct callers that pass no families keep the pre-§23.15 verdicts; the live
    # scorer (market_scorer.score_fixture) and the verifier always pass them.
    e = MS.screen({"market_id": "ou_u35", "fair": 0.5}, _ev(), None)
    v = VS.screen({"market_id": "ou_u35", "fair": 0.5}, _ev(), P)
    assert MS.LOW_ENV not in e["reasons"] and VS.LOW_ENV not in v["reasons"]


def test_live_scorer_passes_the_families():
    import inspect

    from . import market_scorer
    assert "families=fams" in inspect.getsource(market_scorer.score_fixture)


def test_engine_equals_verifier_on_random_candidates():
    rng = random.Random(20261019)
    mids = ["ou_u35", "ou_u45", "ou_o25", "btts_no", "bhu15_no"]
    for _ in range(600):
        mid = rng.choice(mids)
        fair = round(rng.uniform(0.4, 0.95), 4)
        n_rows = rng.choice([3, 4, 5])
        rows = tuple((rng.randint(0, 3), rng.randint(0, 3)) for _ in range(n_rows))
        season = rng.choice([None, round(rng.uniform(1.6, 3.8), 3)])
        recent = rng.choice([None, round(rng.uniform(1.6, 3.8), 3)])
        fams = _fams(season, recent)
        ev = _ev(rows)
        e = MS.screen({"market_id": mid, "fair": fair}, ev, None, families=fams)
        v = VS.screen({"market_id": mid, "fair": fair}, ev, P, families=fams)
        assert (MS.LOW_ENV in e["reasons"]) == (VS.LOW_ENV in v["reasons"]), (mid, fair, rows, fams)
        assert e["ok"] == v["ok"], (mid, fair, rows, fams, e["reasons"], v["reasons"])
        assert sorted(e["reasons"]) == sorted(v["reasons"]), (mid, fair, rows, fams)


# ── rules 2 + 3: rank_R ──────────────────────────────────────────────────────

def _cand(mid, g, fair=0.70):
    return dict(market_id=mid, fair=fair, edge_vote=g, edge=g, p_vote=fair + g, p=fair + g,
                green_groups=["SeasonTable", "Recent5"], group_share=1.0, green=["Season", "Recent5"],
                opposing=[], applicable=["Season", "Recent5"], share=1.0,
                vg=2, va=2, strong=False, supported=True, order=0)


def test_goal_rich_bonus_removed_for_unders_only():
    rec = {"labels": {"goal_rich": True}, "eventId": "e1", "dq": None}
    assert DS.rank_R(rec, _cand("ou_u35", 0.05))[5] == -1
    assert DS.rank_R(rec, _cand("ou_u45", 0.05))[5] == -1
    assert DS.rank_R(rec, _cand("ou_o25", 0.05))[5] == -2
    assert DS.rank_R(rec, _cand("btts_no", 0.05))[5] == -2
    calm = {"labels": {"goal_rich": False}, "eventId": "e1", "dq": None}
    assert DS.rank_R(calm, _cand("ou_u35", 0.05))[5] == -1
    # verifier twin
    r = {"priority": 2, "senior": True, "eventId": "e1"}
    assert VS7.rank_key(r, _cand("ou_u35", 0.05))[5] == -1
    assert VS7.rank_key(r, _cand("ou_o25", 0.05))[5] == -2
    assert VSS.leg_priority(r, _cand("ou_u45", 0.05)) == 1
    assert VSS.leg_priority({"priority": 2, "senior": False}, _cand("ou_u45", 0.05)) == 0


def test_gap_cap_ranks_big_disagreement_at_the_cap():
    rec = {"labels": {}, "eventId": "e1", "dq": None}
    big, at_cap = _cand("ou_u35", 0.14), _cand("ou_u35", 0.10)
    kb, kc = DS.rank_R(rec, big), DS.rank_R(rec, at_cap)
    assert kb[3] == pytest.approx(-0.10) and kb[4] == pytest.approx(-0.80)
    assert kb[:5] == pytest.approx(kc[:5])
    # below the cap and non-Under markets are untouched
    assert DS.rank_R(rec, _cand("ou_u35", 0.08))[3] == pytest.approx(-0.08)
    assert DS.rank_R(rec, _cand("ou_o25", 0.14))[3] == pytest.approx(-0.14)
    # among capped Unders the higher market fair ranks first (market-anchored)
    hi, lo = _cand("ou_u45", 0.13, fair=0.80), _cand("ou_u45", 0.14, fair=0.72)
    assert DS.rank_R(rec, hi) < DS.rank_R(rec, lo)
    # verifier twin
    r = {"priority": 1, "senior": True, "eventId": "e1"}
    vb = VS7.rank_key(r, big)
    assert vb[3] == pytest.approx(-0.10) and vb[4] == pytest.approx(-0.80)
    assert VS7.rank_key(r, hi) < VS7.rank_key(r, lo)


def test_rank_engine_equals_verifier_random():
    rng = random.Random(7)
    for _ in range(300):
        mid = rng.choice(["ou_u35", "ou_u45", "ou_o25", "ou_o15"])
        c = _cand(mid, round(rng.uniform(0.03, 0.15), 4), fair=round(rng.uniform(0.5, 0.85), 4))
        gr = rng.random() < 0.5
        rec = {"labels": {"goal_rich": gr}, "eventId": "e9", "dq": None}
        r = {"priority": 2 if gr else 1, "senior": True, "eventId": "e9"}
        ek, vk = DS.rank_R(rec, c), VS7.rank_key(r, c)
        assert ek[3:6] == pytest.approx(vk[3:6]), (mid, c, gr)


# ── replay on an archived live day (skipped unless the archive is reachable) ─

_REPLAY_ROOT = Path(os.environ.get("ORACLE_REPLAY_ROOT", Path(__file__).resolve().parents[2]))
_DAY = os.environ.get("ORACLE_REPLAY_DATE", "2026-10-18")


@pytest.mark.skipif(not (_REPLAY_ROOT / ".tmp" / "fixtures" / "archive" / f"sportybet_{_DAY}.json.gz").exists()
                    or not (_REPLAY_ROOT / ".tmp" / "oracle_engine" / f"inputs_{_DAY}.json").exists(),
                    reason="no archived sidecar + inputs for the replay day (set ORACLE_REPLAY_ROOT)")
def test_replay_every_shipped_under_is_low_env(tmp_path):
    import json

    from tools import replay_board as RB
    res = RB.run_arm(_REPLAY_ROOT, _DAY, "A", None, tmp_path, False)
    method = json.loads(Path(res["method_path"]).read_text(encoding="utf-8"))
    ue = METHOD_PARAMS["sop"]["under_env"]
    shipped = []
    for rec in method["records"]:
        fam = rec.get("families") or {}
        cands = {c.get("market_id"): c for c in rec.get("candidates") or []}
        pk = rec.get("pick") or {}
        for mid in ("ou_u35", "ou_u45"):
            if pk.get("market_id") == mid:
                shipped.append((rec, cands.get(mid), fam))
    for rec, c, fam in shipped:
        assert c["fair"] >= ue["fair_min"][c["market_id"]]
        for k in ("Season", "Recent5"):
            f = fam.get(k) or {}
            assert f.get("applicable") and f["lh"] + f["la"] <= ue["family_total_max"][c["market_id"]]
    # [2026-10-23] The parity verdict is "no alerts, no drops". It is not
    # "exact": the verifier cannot price AH beyond the money line (R3), so the
    # three rungs at ±1.0/±1.5 ship LABELLED (`METHOD_UNMODELLED` /
    # `METHOD_DISAGREE` -> SAFETY_ONLY), which is the documented behaviour, not a
    # disagreement. `verifier_parity` now reports that as `labelled: ...`.
    assert not res["parity"].startswith("DIFF"), res["parity"]
