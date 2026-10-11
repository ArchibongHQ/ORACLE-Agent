"""[2026-10-04 F] Board-quality fixes (plan humming-toasting-owl, Wave-1 item 4).

    python -m pytest tools/oracle_engine/test_board_quality.py -q

Covers: line-aware goals votes (evidence.py), quarter totals priced as two
half-stake legs (oracle_indep_model.tot_ou / team_ou, TS reference
oracleBetMarketEngine.ts marketProbFromLambda), whole/quarter-line legs reaching
the keep_vetoed path with their push (oracle_indep_run), reserves (run.py) and
the Python veto needles (report.py).
"""
from __future__ import annotations

import math

import pytest

from . import evidence as E
from . import oracle_indep_model as M
from . import report


@pytest.fixture(autouse=True)
def _legacy_mode(monkeypatch):
    """[2026-10-08 WS5 §7 item 5] Board-quality expectations written against the
    legacy pipeline — pinned to ORACLE_SELECTION_MODE=legacy (plus the
    import-time `candidates._MODE` cache); never deleted, never re-tuned."""
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    from . import candidates as _cand
    monkeypatch.setattr(_cand, "_MODE", ("legacy",))


# ── (1) line-aware goals votes ───────────────────────────────────────────────
GRID = [x / 4 for x in range(2, 19)]   # 0.5 .. 4.5 in quarter steps


def test_base_rate_is_the_empirical_golden_rate_on_the_rate_lines():
    for line, rate in E.EMP_OVER_RATE.items():
        assert E.base_over_rate(line) == pytest.approx(rate, abs=1e-6)
    assert E.EMP_OVER_RATE == {1.5: 0.7691, 2.5: 0.5759, 3.5: 0.3574}


def test_base_rate_is_continuous_and_monotone_in_the_line():
    vals = [E.base_over_rate(x) for x in GRID]
    assert all(0 < v < 1 for v in vals)
    assert all(a > b for a, b in zip(vals, vals[1:])), vals


def test_whole_and_quarter_lines_use_the_tleg_units():
    mu = 2.8
    leg = lambda ln: E._p_over_poisson(ln, mu)  # noqa: E731
    pk = lambda k: math.exp(-mu) * mu ** k / math.factorial(k)  # noqa: E731
    assert leg(2.0) == pytest.approx(1 - pk(0) - pk(1) - pk(2) + 0.5 * pk(2))
    assert leg(1.75) == pytest.approx(0.5 * leg(1.5) + 0.5 * leg(2.0))
    assert leg(2.25) == pytest.approx(0.5 * leg(2.0) + 0.5 * leg(2.5))


@pytest.mark.parametrize("line", GRID)
def test_no_goals_line_abstains_by_construction(line):
    v, obs = E._b_ou(_ou_ev(over15=0.95, over25=0.85, over35=0.70), E.goals_claim("over", line))
    # (below 1.0 both probabilities crowd 1.0, so +0.10 is out of reach: that is
    # the probability scale, not an abstention -- the block still observes)
    assert obs is not None and (v == 1 or line < 1.0), (line, obs)
    v, obs = E._b_ou(_ou_ev(over15=0.40, over25=0.15, over35=0.05), E.goals_claim("over", line))
    assert obs is not None and v == -1, (line, obs)


def test_rate_line_reads_the_observed_rate_exactly():
    v, obs = E._b_ou(_ou_ev(over15=0.62), E.goals_claim("over", 1.5))
    assert v == -1 and "62%" in obs and "77%" in obs


def _juventude_like() -> dict:
    # sr:match:68823344 (EC Juventude RS v Operario, 10-02): rejected on Over 1.5,
    # shipped as a new Over 1.0 banker because the ou block abstained on 1.0.
    return {"stats": {"overunder": {
        "home": {"over15_pct": 0.5, "over25_pct": 0.267, "over35_pct": 0.067},
        "away": {"over15_pct": 0.733, "over25_pct": 0.633, "over35_pct": 0.233}}}}


def test_over10_no_longer_escapes_the_ou_block():
    v15 = E._b_ou(_juventude_like(), E.goals_claim("over", 1.5))[0]
    v10, obs = E._b_ou(_juventude_like(), E.goals_claim("over", 1.0))
    assert v15 == -1 and obs is not None and v10 == -1


@pytest.mark.parametrize("line,total,vote", [
    (1.5, 2.00, 0),    # clears the line margin but is BELOW an average fixture
    (1.5, 2.20, 0),    # the 'table total 2.20' that backed Over 1.5
    (1.5, 3.20, 1),
    (2.5, 3.05, 0),    # 0.55 < 0.625
    (2.5, 3.20, 1),
    (3.5, 4.30, 0),    # 0.80 < 0.875
    (3.5, 4.40, 1),
    (1.5, 1.00, -1),   # a clear Under profile contradicts the Over
    (2.5, 2.30, 0),    # below the line but not by the margin
])
def test_over_needs_the_line_margin_and_the_league_mean(line, total, vote):
    assert E._over_vote(total, E.goals_claim("over", line)) == vote


def test_under_is_the_mirror_image():
    assert E._over_vote(1.85, E.goals_claim("under", 2.5)) == 1
    assert E._over_vote(1.90, E.goals_claim("under", 2.5)) == 0   # 0.60 < 0.625
    # a 2.0-goal profile is ABOVE the 1.5 line but below the mean: it no longer
    # contradicts Under 1.5 (it does not support Over 1.5 either)
    assert E._over_vote(2.00, E.goals_claim("under", 1.5)) == 0
    assert E._over_vote(3.20, E.goals_claim("under", 1.5)) == -1
    for line in GRID:
        for tot in (0.8, 1.6, 2.4, 3.1, 3.9, 4.8):
            assert E._over_vote(tot, E.goals_claim("over", line)) ==                 -E._over_vote(tot, E.goals_claim("under", line)), (line, tot)


def test_league_mean_from_the_lake_baseline_when_present():
    # a 3.3-goal league: 3.1 is below ITS average, so no Over support
    assert E._over_vote(3.1, E.goals_claim("over", 1.5)) == 1
    assert E._over_vote(3.1, E.goals_claim("over", 1.5), mu=3.3) == 0
    hi = {**_ou_ev(over15=0.83), "leagueGoalsMu": 3.3}
    assert E._b_ou(_ou_ev(over15=0.83), E.goals_claim("over", 1.5))[0] == 0   # 0.83-0.77 < 0.10
    assert E.base_over_rate(1.5, league_mu=3.3) > E.base_over_rate(1.5)
    assert E.base_over_rate(1.5, league_mu=2.3) < E.base_over_rate(1.5)
    lo = {**_ou_ev(over15=0.83), "leagueGoalsMu": 2.3}
    assert E._b_ou(lo, E.goals_claim("over", 1.5))[0] == 1
    assert E._b_ou(hi, E.goals_claim("over", 1.5))[0] == 0
    # the blocks read it off the event
    ev = {"leagueGoalsMu": 3.3, "xg": {"home": {"xgf": 1.6, "xga": 1.5}, "away": {"xgf": 1.5, "xga": 1.6}}}
    assert E._b_xg(ev, E.goals_claim("over", 1.5))[0] == 0
    assert E._b_xg({**ev, "leagueGoalsMu": 2.6}, E.goals_claim("over", 1.5))[0] == 1


def _ou_ev(over15=None, over25=None, over35=None) -> dict:
    side = {k: v for k, v in (("over15_pct", over15), ("over25_pct", over25), ("over35_pct", over35))
            if v is not None}
    return {"stats": {"overunder": {"home": dict(side), "away": dict(side)}}}


def test_ou_rate_is_read_against_the_lines_base_rate_not_a_coin_flip():
    v, obs = E._b_ou(_ou_ev(over15=0.70), E.goals_claim("over", 1.5))
    assert v == 0 and "base" in obs
    assert E._b_ou(_ou_ev(over15=0.90), E.goals_claim("over", 1.5))[0] == 1
    assert E._b_ou(_ou_ev(over15=0.60), E.goals_claim("over", 1.5))[0] == -1
    assert E._b_ou(_ou_ev(over25=0.62), E.goals_claim("over", 2.5))[0] == 0
    assert E._b_ou(_ou_ev(over25=0.70), E.goals_claim("over", 2.5))[0] == 1


def test_league_average_profile_no_longer_backs_any_over_from_the_ou_block():
    ev = _ou_ev(**{f"over{k}": E.EMP_OVER_RATE[v] for k, v in (("15", 1.5), ("25", 2.5), ("35", 3.5))})
    for line in GRID:
        assert E._b_ou(ev, E.goals_claim("over", line))[0] == 0, line


# ── (2) quarter totals = ½·leg + ½·leg ─────────────────────────────────────────
def _grid():
    return M.build_grid({"lh": 1.45, "la": 1.05, "ht_share": 0.45}).ft


def _ts_leg(g, line):
    """TS `tLeg` (oracleBetMarketEngine.ts marketProbFromLambda): P(over) with the
    integer boundary weighted 1/2."""
    return sum(p for (i, j), p in g.items() if i + j > line) + 0.5 * sum(
        p for (i, j), p in g.items() if i + j == line)


@pytest.mark.parametrize("line,lo,hi", [(1.75, 1.5, 2.0), (2.25, 2.0, 2.5), (2.75, 2.5, 3.0),
                                        (3.25, 3.0, 3.5)])
def test_quarter_total_matches_the_ts_two_leg_split(line, lo, hi):
    g = _grid()
    over, under, push = M.tot_ou(g, line)
    assert over + under + push == pytest.approx(1.0)
    # effective P(over) with the refund weighted 1/2 == TS 0.5*tLeg(lo) + 0.5*tLeg(hi)
    assert over + 0.5 * push == pytest.approx(0.5 * _ts_leg(g, lo) + 0.5 * _ts_leg(g, hi), abs=1e-12)
    # the under is the exact complement in the same units
    assert under + 0.5 * push == pytest.approx(1 - (0.5 * _ts_leg(g, lo) + 0.5 * _ts_leg(g, hi)), abs=1e-12)
    # the whole-line leg is the ONLY source of push, at half stake
    whole = lo if lo == int(lo) else hi
    assert push == pytest.approx(0.5 * sum(p for (i, j), p in g.items() if i + j == whole))


def test_quarter_total_ev_is_the_half_stake_settlement():
    """Over 1.75 at 2.00: total 2 = half won + half refunded; 3+ = won; <=1 = lost."""
    g, odds = _grid(), 2.00
    p = {k: sum(v for (i, j), v in g.items() if i + j == k) for k in range(0, 30)}
    exact = sum(v for k, v in p.items() if k >= 3) * (odds - 1) + p[2] * 0.5 * (odds - 1) \
        - (p[0] + p[1])
    over, _under, push = M.tot_ou(g, 1.75)
    assert M.ev_of(over, push, odds) == pytest.approx(exact, abs=1e-12)


def test_half_and_whole_lines_unchanged():
    g = _grid()
    o, u, p = M.tot_ou(g, 2.5)
    assert p == 0 and o == pytest.approx(sum(v for (i, j), v in g.items() if i + j >= 3))
    o, u, p = M.tot_ou(g, 2.0)
    assert p == pytest.approx(sum(v for (i, j), v in g.items() if i + j == 2))


def test_quarter_team_total_uses_the_same_split():
    g = _grid()
    o, u, p = M.team_ou(g, 0, 1.25)
    o1, u1, _ = M.team_ou(g, 0, 1.0)
    o2, u2, _ = M.team_ou(g, 0, 1.5)
    assert o == pytest.approx(0.5 * (o1 + o2)) and u == pytest.approx(0.5 * (u1 + u2))
    assert o + u + p == pytest.approx(1.0)


# ── (5) Python veto reasons get real needles ─────────────────────────────────
@pytest.mark.parametrize("veto,cat", [
    ("Under 0.5 Goals: Under ban: an Under never ships as itself (pivot to AH ladder)", "under-ban (owner rule)"),
    ("FH Over 1.5: G1 divergence 16.8pp vs market fair >= 15pp (value)", "G1 market divergence"),
    ("Match Result — Draw: G2 1X2 model <= 50%", "G2 1X2 model floor"),
    ("BTTS Yes: G3 BTTS Yes vs Heavy Superior", "G3 BTTS vs heavy superior"),
    ("BTTS No: G4 BTTS No vs O2.5 > 45%", "G4 BTTS No vs Over 2.5"),
    ("Double Chance 12: G5 DC12 draw 31.0%", "G5 DC12 draw"),
    ("Away: G6 Away Win long price needs model > 40%", "G6 away long price"),
    ("Over 2.5 Goals: G7 strong 1X2 lean 64% preferred over Over 2.5", "G7 1X2 lean over Over 2.5"),
    ("Over 3.5 Goals: v4.1 tail BLOCKED without real xG", "tail market without real xG"),
    ("Double Chance 1X: v4.1 half-DC/DNB own-normalized overlapping outcomes: never ship", "half-DC/DNB artifact"),
    ("Over 2.5 Goals: SUSPENDED sub-1.60 Over 2.5 0-0-prone on 09-29 (0/50 settled)", "suspended pattern"),
    ("BTTS Yes: VL-7 BTTS banned (protocol)", "VL-7 BTTS ban (protocol)"),
    ("Home or Over 2.5: VL-1 combo banned (elite cup)", "VL-1 combo ban (protocol)"),
    ("Match Result — Draw: S5 late window (33 min < 60): not shippable", "S5 kickoff lead"),
    ("Over 1.5: S5 kickoff in 80 min < 90", "S5 kickoff lead"),
    ("Over 1.5: kickoff inside 10-min hard buffer", "kickoff hard buffer"),
    ("Double Chance 12: DC12 rejected: side bet dominates (DC12 -9.8% vs best alt 33.8%)", "DC12 case"),
    # the TS spellings still win where they already matched
    ("AH Away -1.5: O1 handicap risk — downgrade -1.5 to -1.25/-1.0", "O1 handicap risk (-1.5 downgrade)"),
    ("under-ban x", "under-ban (owner rule)"),
])
def test_python_veto_reasons_are_categorised(veto, cat):
    assert report.categorize_veto(veto) == cat


def test_unknown_veto_still_other():
    assert report.categorize_veto("weird") == "other"


# ── (3) whole/quarter-line legs reach the keep_vetoed path with their push ─────
@pytest.fixture(scope="module")
def golden_events():
    from . import golden, run as R
    return R.load_sidecar(str(golden.GOLDEN_SIDECAR_PATH)), R._parse_now(golden.GOLDEN_NOW_UTC)


def test_high_push_legs_reach_keep_vetoed_with_push_and_stay_out_of_legacy(golden_events):
    from . import oracle_indep_run as legacy
    events, now = golden_events
    seen = 0
    for ev in events:
        kept = legacy.analyze_fixture(ev, now, keep_vetoed=True)
        if not kept or kept.get("status") != "ANALYZED":
            continue
        plain = legacy.analyze_fixture(ev, now)
        assert all(e["pPush"] <= legacy.MAX_PUSH for e in plain["candidates"])
        hi = [e for e in kept["vetoed_entries"] if e.get("legacyPushSkip")]
        for e in hi:
            assert e["pPush"] > legacy.MAX_PUSH
            # push-aware: modelProb is P(win) EXCLUDING the push, never win+push
            assert e["modelProb"] + e["pPush"] <= 1.0 + 1e-9
            assert any(g.startswith("legacy MAX_PUSH") for g in e["gates"])
        # the legacy shape is unchanged: same candidates, same veto count
        assert kept["candidates"] == plain["candidates"] and kept["vetoes"] == plain["vetoes"]
        assert len(kept["vetoed_entries"]) - len(hi) == plain["vetoes"]
        seen += len(hi)
        if seen >= 5:
            break
    assert seen > 0, "no whole/quarter-line leg reached keep_vetoed on the golden day"


def test_whole_line_ah_reaches_the_candidate_pool_push_aware(golden_events):
    from . import candidates as C
    from . import oracle_indep_run as legacy
    events, now = golden_events
    for ev in events:
        a = legacy.analyze_fixture(ev, now, keep_vetoed=True)
        if not a or a.get("status") != "ANALYZED":
            continue
        if not any(e.get("legacyPushSkip") and e["marketId"] == "16" for e in a["vetoed_entries"]):
            continue
        out = C.build_fixture(ev, a, now=now)
        whole = [c for c in out["candidates"] if c["market_id"] == "16" and c["p_push"] > legacy.MAX_PUSH]
        if not whole:
            continue
        for c in whole:
            assert c["ev_ship"] == pytest.approx((1 - c["p_push"]) * (c["p_ship"] * c["odds"] - 1))
        return
    pytest.fail("no whole-line AH candidate reached build_fixture on the golden day")


# ── (4) reserves = next-best non-shipped rows (<= 10) ────────────────────────
@pytest.fixture(scope="module")
def golden_slate(tmp_path_factory):
    import io

    from . import golden, run as R
    out = tmp_path_factory.mktemp("bq_golden")
    res = R.run(golden.GOLDEN_DATE, out / "absent.json", str(golden.GOLDEN_SIDECAR_PATH),
                golden.GOLDEN_NOW_UTC, out, analyst="off", stdout=io.StringIO())
    assert res["exit"] == 0
    return res["slate"]


def test_golden_reserves_never_overlap_the_board(golden_slate):
    """On 10-02 every eligible fixture already ships, so reserves may be empty
    (never padded); whatever is there must not duplicate a board fixture."""
    from . import contract
    on_board = {r["eventId"] for r in golden_slate["selectedTop39"]}
    assert len(golden_slate["reserves"]) <= 10
    assert all(r["eventId"] not in on_board for r in golden_slate["reserves"])
    contract.validate_slate(golden_slate)


def test_reserves_are_next_best_unshipped_rows():
    from . import golden, run as R, selection
    evs = R.load_sidecar(str(golden.GOLDEN_SIDECAR_PATH))
    res = R.analyze_all(evs, golden.GOLDEN_NOW_UTC, None, 1)
    pool = [c for r in res for c in r["candidates"]]
    fx = {r["fixture"]["eventId"]: r["fixture"] for r in res}
    s1_fx = {str(c["fixture_id"]) for c in pool if selection.evaluate(c)["track"]}
    # [Phase 4] An empty S1 is a VALID outcome, not a test failure: the weight
    # caps (0.25 market / 0.15 stats) plus totals damping collapsed the phantom
    # edges the old 0.40 blend manufactured. On this day the old engine's own
    # S1 passers included Suriname v Guatemala over15 @1.28 at "EV +3.0%" — a
    # leg the settled ledger records as a 0-0 LOSS (-1.0u). The tightening did
    # exactly what it was built to do. Owner rule 1: 0 picks is valid.
    #
    # The reserves contract is therefore stated conditionally: WITH S1 passers
    # they lead the reserves in board order; WITHOUT them the reserves are the
    # supported-eligible overflow (possibly empty), and every structural
    # invariant below still holds.
    rows = R._reserves(pool, set(), fx, 0)
    assert len(rows) <= 10
    assert len({r["eventId"] for r in rows}) == len(rows)
    if s1_fx:
        # S1 passers lead, in board order; supported overflow follows
        assert 0 < len(rows) <= 10
        assert {r["eventId"] for r in rows[:len(s1_fx)]} == s1_fx
        assert all(r["track"] in ("value", "banker") for r in rows[:len(s1_fx)])
        assert all(r["track"] == "supported" and r["stakePct"] == 0 for r in rows[len(s1_fx):])
    else:
        # no S1 passer: every reserve is supported-eligible overflow at zero stake
        assert all(r["track"] == "supported" for r in rows)
    assert all(not r["marketType"].startswith("under") for r in rows)
    # a reserve is an alternative, never a bet: nothing may book it
    assert all(r["stakePct"] == 0 for r in rows)
    # a fixture on the board is never its own reserve
    assert not {r["eventId"] for r in R._reserves(pool, s1_fx, fx, 0)} & s1_fx
    if rows:
        assert len(R._reserves(pool, set(), fx, 0, limit=2)) == min(2, len(rows))

    # [Review fix] Exercise the ORDERING contract on a day with no natural S1
    # passer. The block above only asserts "S1 passers lead, in board order"
    # when `s1_fx` is non-empty — and on the golden day it is EMPTY (that is
    # the whole Phase-4 finding), so the branch that actually tests the ordering
    # never ran.
    #
    # `_reserves` decides a pass with `selection.evaluate(c)`, so filtering the
    # pool with that same predicate cannot help: it is EMPTY for the same reason
    # `s1_fx` is. The order has to be driven by STUBBING the gate so a pool with
    # a guaranteed passer exists — otherwise this whole block is a branch that
    # never executes, which is the defect it was added to fix.
    real_evaluate = selection.evaluate
    forced = next(
        (c for c in pool if not c.get("is_under") and selection.rule_block(c) is None), None
    )
    assert forced is not None, "the golden pool offered no non-blocked candidate at all"
    forced_pool = [forced]
    try:
        selection.evaluate = lambda c, _f=forced: (
            {"track": "value", "ev": 0.10, "c": 3, "x": 0}
            if c is _f
            else {"track": None, "ev": 0.0, "c": 0, "x": 0}
        )
        ordered = R._reserves(forced_pool, set(), fx, 0)
    finally:
        selection.evaluate = real_evaluate
    assert ordered, "a pool with a forced S1 passer must yield a reserve"
    # the S1 passer leads, on a money track, at zero stake
    assert ordered[0]["track"] in ("value", "banker")
    assert ordered[0]["stakePct"] == 0
    assert not any(r["marketType"].startswith("under") for r in ordered)


# ── (3b) per-league lake baselines reach the goals votes ─────────────────────
def test_lake_baselines_stamp_the_league_mean_on_matching_events():
    from . import run as R
    evs = [{"eventId": "1", "league": "Serie A"}, {"eventId": "2", "league": "Ligue X"}]
    out = R._with_league_mu(evs, {"Serie A": 2.648, "Bad": "x"})
    assert out[0]["leagueGoalsMu"] == 2.648 and "leagueGoalsMu" not in out[1]
    assert "leagueGoalsMu" not in evs[0]                      # input not mutated
    assert R._with_league_mu(evs, None) == evs
    assert R._with_league_mu(evs, {"Serie A": -1.0})[0].get("leagueGoalsMu") is None


def test_run_hands_the_lake_baselines_to_the_analysis(tmp_path, monkeypatch):
    import json

    from . import contract, golden, run as R

    seen = {}

    class Stop(Exception):
        pass

    def fake(events, now_iso, news, workers, memo_key=None, league_baselines=None):
        seen["events"], seen["key"] = events, memo_key
        seen["baselines"] = league_baselines
        raise Stop

    monkeypatch.setattr(R, "analyze_all", fake)
    inp = tmp_path / "inputs.json"
    inp.write_text(json.dumps({"contractVersion": contract.contract_version(), "date": golden.GOLDEN_DATE,
                               "lakeBaselines": {"Championship": 2.507}}), encoding="utf-8")
    with pytest.raises(Stop):
        R.run(golden.GOLDEN_DATE, inp, str(golden.GOLDEN_SIDECAR_PATH), golden.GOLDEN_NOW_UTC, tmp_path)
    champ = [e for e in seen["events"] if e.get("league") == "Championship"]
    assert champ and all(e["leagueGoalsMu"] == 2.507 for e in champ)
    assert all("leagueGoalsMu" not in e for e in seen["events"] if e.get("league") != "Championship")
    assert "lake" in seen["key"]          # a different baseline is a different memo entry
    # [2026-10-07 WS2 review fix 1] The baselines are not only stamped onto events
    # (`leagueGoalsMu`, for the goals votes); the SAME dict is now forwarded to the
    # analysis stage, which is what §4.1's per-league lambda rate reads. Without
    # this the directive model saw no baselines in production and `muSource` was
    # unconditionally "global".
    assert seen["baselines"] == {"Championship": 2.507}
