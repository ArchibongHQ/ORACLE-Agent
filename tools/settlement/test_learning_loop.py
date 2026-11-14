"""[2026-10-11 L16] Offline tests for the learning data loop: closing-odds capture (mocked HTTP),
all-fixture settlement rows + idempotent upsert, CLV arithmetic, the fitter (recovers known
parameters from synthetic data, respects thresholds, writes a schema-valid file) and the panel's
CLV headline. No network, no repo state: everything lives under tmp_path."""
from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools import settle_daily
from tools.settlement import closing_odds as co
from tools.settlement import fit_method_state as fit
from tools.settlement import learning, panel

NOW = datetime(2026, 10, 9, 18, 50, tzinfo=timezone.utc)
PARAMS = json.loads((Path(__file__).resolve().parents[2] / "contract" / "method_params.json").read_text("utf-8"))


def _cand(type_key, market_name, spec, sel, odds, ctype, *, cls="G", p_raw=0.62, p=0.6, fair=0.55,
          h2h=None, restricted=False):
    pf = {"Season": {"p_raw": 0.6, "p_debiased": 0.58, "vote": "green"}}
    applicable = ["Season"]
    if h2h is not None:
        pf["H2H"] = {"p_raw": h2h, "p_debiased": h2h, "vote": "green"}
        applicable.append("H2H")
    return {
        "type_key": type_key, "cls": cls, "market_name": market_name, "specifier": spec,
        "selection_desc": sel, "book_as": {"market_name": market_name, "specifier": spec,
                                           "selection_desc": sel, "odds": odds},
        "odds": odds, "fair": fair, "fair_prop": fair - 0.01, "c": 0.58, "ev_gate": 0.02,
        "p_raw": p_raw, "p": p, "push": 0.0, "ev": 0.05, "per_family": pf, "applicable": applicable,
        "green": ["Season"], "opposing": [], "selectable": True, "restricted": restricted,
        "contract_market_type": ctype, "side": sel, "ah": None,
    }


def _method(kick="2026-10-09T19:00:00Z"):
    cands = [
        _cand("Over/Under Over 1.5", "Over/Under", "total=1.5", "Over 1.5", 1.40, "over15", h2h=0.66),
        _cand("Over/Under Under 1.5", "Over/Under", "total=1.5", "Under 1.5", 2.90, "under15", cls="G"),
        _cand("GG/NG Yes", "GG/NG", "", "Yes", 1.80, "btts_yes", cls="R"),
    ]
    rec = {"eventId": "sr:match:1", "home": "Alpha FC", "away": "Beta FC", "league": "L",
           "kickoff_utc": kick, "status": "PICK", "candidates": cands,
           "pick": {**cands[0], "tier": "STRONG"}}
    nores = {"eventId": "sr:match:2", "home": "Gamma", "away": "Delta", "league": "L",
             "kickoff_utc": kick, "status": "NO_BET", "candidates": [cands[2]]}
    return {"METHOD_VERSION": "2026-10-11.1", "NOW": "2026-10-09T14:25:00Z", "records": [rec, nores]}


def _payload(over15="1.33", under15="3.30"):
    return {"markets": [
        {"id": "18", "name": "Over/Under", "desc": "Over/Under", "specifier": "total=1.5",
         "outcomes": [{"id": "12", "desc": "Over 1.5", "odds": over15},
                      {"id": "13", "desc": "Under 1.5", "odds": under15}]},
        {"id": "29", "name": "GG/NG", "desc": "GG/NG", "specifier": None,
         "outcomes": [{"id": "74", "desc": "Yes", "odds": "1.75", "isActive": True},
                      {"id": "76", "desc": "No", "odds": "2.00"}]},
    ]}


RESULTS = {"results": [{"event_id": "sr:match:1", "home": "Alpha FC", "away": "Beta FC",
                        "home_goals": 2, "away_goals": 0, "home_goals_ht": 1, "away_goals_ht": 0}]}


# ── closing-odds capture ─────────────────────────────────────────────────────

def test_capture_writes_last_prekickoff_price_per_candidate(tmp_path):
    m = _method()
    calls = []

    def fetch(eid):
        calls.append(eid)
        return _payload() if eid == "sr:match:1" else None      # fixture 2 fetch fails

    s = co.capture(m, NOW, date="2026-10-09", out_dir=tmp_path, fetch=fetch, sleep=lambda _: None)
    assert s["due"] == 2 and s["fetched"] == 1 and s["missed"] == 1 and s["rows"] == 3
    rows = co.read_rows(tmp_path / "2026-10-09.jsonl")
    assert {r["type_key"]: r["odds_closing"] for r in rows} == {
        "Over/Under Over 1.5": 1.33, "Over/Under Under 1.5": 3.3, "GG/NG Yes": 1.75}
    # a later tick appends; the closing price is the latest sighting before kickoff
    later = datetime(2026, 10, 9, 18, 55, tzinfo=timezone.utc)
    co.capture(m, later, date="2026-10-09", out_dir=tmp_path, sleep=lambda _: None,
               fetch=lambda e: _payload(over15="1.30") if e == "sr:match:1" else None)
    best = co.latest_closing(co.read_rows(tmp_path / "2026-10-09.jsonl"))
    assert best[("sr:match:1", "Over/Under Over 1.5")]["odds_closing"] == 1.30
    assert len(co.read_rows(tmp_path / "2026-10-09.jsonl")) == 6


def test_capture_window_and_offered_filters(tmp_path):
    m = _method()
    far = datetime(2026, 10, 9, 18, 0, tzinfo=timezone.utc)          # 60 min out: not due
    assert co.capture(m, far, date="d", out_dir=tmp_path, fetch=lambda e: pytest.fail("fetched"))["due"] == 0
    after = datetime(2026, 10, 9, 19, 1, tzinfo=timezone.utc)        # kicked off: not due
    assert co.due_records(m, after) == []
    # an outcome that is off the book (inactive / missing) writes no row
    p = _payload()
    p["markets"][1]["outcomes"][0]["isActive"] = False
    co.capture(m, NOW, date="d", out_dir=tmp_path, fetch=lambda e: p, sleep=lambda _: None)
    assert "GG/NG Yes" not in {r["type_key"] for r in co.read_rows(tmp_path / "d.jsonl")}


def test_latest_closing_drops_inplay_and_undated():
    rows = [
        {"eventId": "e", "type_key": "t", "odds_closing": 2.0, "seen_at": "2026-10-09T18:50:00Z",
         "kickoff_utc": "2026-10-09T19:00:00Z"},
        {"eventId": "e", "type_key": "t", "odds_closing": 1.2, "seen_at": "2026-10-09T19:05:00Z",
         "kickoff_utc": "2026-10-09T19:00:00Z"},                       # in-play
        {"eventId": "e", "type_key": "t", "odds_closing": 1.1, "seen_at": None,
         "kickoff_utc": "2026-10-09T19:00:00Z"},                       # undated
    ]
    assert co.latest_closing(rows)[("e", "t")]["odds_closing"] == 2.0


# ── all-fixture settlement ───────────────────────────────────────────────────

def _closing_rows(tmp_path):
    co.capture(_method(), NOW, date="2026-10-09", out_dir=tmp_path, sleep=lambda _: None,
               fetch=lambda e: _payload() if e == "sr:match:1" else None)
    return co.read_rows(tmp_path / "2026-10-09.jsonl")


def test_every_candidate_of_a_resulted_fixture_is_graded(tmp_path):
    rows, summ = learning.build_rows(_method(), "2026-10-09", recorded=RESULTS,
                                     closing_rows=_closing_rows(tmp_path))
    by = {r["type_key"]: r for r in rows}
    assert set(by) == {"Over/Under Over 1.5", "Over/Under Under 1.5", "GG/NG Yes"}   # pick AND non-picks
    assert summ["skipped_no_result"] == 1 and summ["rows"] == 3                      # fixture 2 has no score
    assert by["Over/Under Over 1.5"]["outcome"] == 1 and by["Over/Under Under 1.5"]["outcome"] == 0
    assert by["GG/NG Yes"]["outcome"] == 0                                           # 2-0: BTTS no
    o = by["Over/Under Over 1.5"]
    assert o["is_pick"] and o["tier"] == "STRONG" and not by["GG/NG Yes"]["is_pick"]
    assert (o["cls"], o["p_raw"], o["p"], o["fair"], o["fair_prop"], o["c"]) == ("G", 0.62, 0.6, 0.55, 0.54, 0.58)
    assert o["p_raw_by_family"] == {"Season": 0.6, "H2H": 0.66}
    assert o["h2h_applied"] and o["h2h_p"] == 0.66 and not by["Over/Under Under 1.5"]["h2h_applied"]
    assert o["closing_odds"] == 1.33 and o["closing_source"] == "capture"
    assert o["clv"] == pytest.approx(1.40 / 1.33 - 1, abs=1e-6)


def test_upsert_is_idempotent_and_keeps_earlier_closing(tmp_path):
    dest = tmp_path / "outcomes.jsonl"
    rows, _ = learning.build_rows(_method(), "2026-10-09", recorded=RESULTS,
                                  closing_rows=_closing_rows(tmp_path))
    assert learning.upsert_rows(rows, dest) == (3, 0)
    assert learning.upsert_rows(rows, dest) == (0, 3)
    assert len(learning.load_outcomes(dest)) == 3
    # rerun with no closing capture: the earlier closing price/CLV survive
    rows2, _ = learning.build_rows(_method(), "2026-10-09", recorded=RESULTS, closing_rows=[])
    assert all(r["closing_odds"] is None for r in rows2)
    learning.upsert_rows(rows2, dest)
    kept = {r["type_key"]: r for r in learning.load_outcomes(dest)}
    assert len(kept) == 3 and kept["Over/Under Over 1.5"]["closing_odds"] == 1.33
    assert kept["Over/Under Over 1.5"]["clv"] is not None
    # a new date is a new key
    other = [dict(r, date="2026-10-10") for r in rows]
    assert learning.upsert_rows(other, dest) == (3, 0)


def test_legacy_snapshot_is_a_labelled_fallback(tmp_path):
    snaps = [{"eventId": "sr:match:1", "fixtureId": "Alpha FC|Beta FC", "kickoff": "2026-10-09T19:00:00Z",
              "snapshotAt": "2026-10-09T18:30:00Z", "odds": {"ou15": {"over": "1.36", "under": "3.10"}}}]
    rows, _ = learning.build_rows(_method(), "2026-10-09", recorded=RESULTS, closing_rows=[],
                                  legacy_snapshots=snaps)
    o = next(r for r in rows if r["type_key"] == "Over/Under Over 1.5")
    assert o["closing_source"] == "legacy_snapshot" and o["closing_odds"] == 1.36


def test_clv_arithmetic():
    assert learning.clv_ratio(2.0, 1.6) == pytest.approx(0.25)
    assert learning.clv_ratio(1.5, 1.5) == 0.0
    assert learning.clv_ratio(1.4, 1.5) == pytest.approx(-0.066667, abs=1e-6)
    assert learning.clv_ratio(1.4, None) is None and learning.clv_ratio(None, 1.4) is None
    assert learning.clv_ratio(1.4, 1.0) is None            # 1.0 is a missing price, not a close


def test_cli_learning_flag_end_to_end(tmp_path, capsys):
    mp = tmp_path / "method_2026-10-09.json"
    mp.write_text(json.dumps(_method()), encoding="utf-8")
    rp = tmp_path / "res.json"
    rp.write_text(json.dumps(RESULTS), encoding="utf-8")
    cdir = tmp_path / "closing"
    co.capture(_method(), NOW, date="2026-10-09", out_dir=cdir, sleep=lambda _: None,
               fetch=lambda e: _payload() if e == "sr:match:1" else None)
    out = tmp_path / "learn" / "outcomes.jsonl"
    argv = ["--method", str(mp), "--recorded-results", str(rp), "--learning", "--outcomes-out", str(out),
            "--closing-dir", str(cdir), "--closing-odds", str(tmp_path / "none.json")]
    assert settle_daily.main(argv + ["--dry-run"]) == 0
    assert not out.exists()                                   # dry run writes nothing
    assert settle_daily.main(argv) == 0
    assert len(learning.load_outcomes(out)) == 3
    assert "CLV all candidates" in capsys.readouterr().out
    assert settle_daily.main(["--board", str(mp), "--learning"]) == 1       # --learning needs --method


# ── fitter ────────────────────────────────────────────────────────────────────

def _synth_recal(n, a, b, cls="G", seed=1):
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        p_raw = rnd.uniform(0.3, 0.9)
        pr = fit.sigmoid(a + b * fit.logit(p_raw))
        rows.append({"cls": cls, "p_raw": p_raw, "p": pr, "fair": pr, "outcome": 1 if rnd.random() < pr else 0})
    return rows


def test_logistic_fit_recovers_a_and_b():
    # Symmetric fit (§16.4): no intercept, rows paired with their complements.
    rows = _synth_recal(20000, a=0.0, b=0.7)
    st = fit.fit_recalibration(rows, ["G"], [0.01, 0.99], 1500)
    assert st["G"]["n"] == 20000
    assert st["G"]["a"] == 0.0
    assert st["G"]["b"] == pytest.approx(0.7, abs=0.08)


def test_benter_mle_recovers_alpha_beta():
    rnd = random.Random(7)
    al, be = 0.6, 0.45
    rows = []
    for _ in range(20000):
        p, f = rnd.uniform(0.3, 0.85), rnd.uniform(0.3, 0.85)
        c = fit.sigmoid(al * fit.logit(p) + be * fit.logit(f))
        rows.append({"p": p, "fair": f, "outcome": 1 if rnd.random() < c else 0})
    b = fit.fit_benter(rows, [0.01, 0.99], 1500)
    assert b["n"] == 20000
    assert b["alpha"] == pytest.approx(al, abs=0.07) and b["beta"] == pytest.approx(be, abs=0.07)


def test_h2h_brier_skill_formula():
    rows = ([{"h2h_applied": True, "h2h_p": 0.8, "fair": 0.5, "outcome": 1}] * 3
            + [{"h2h_applied": True, "h2h_p": 0.8, "fair": 0.5, "outcome": 0}]
            + [{"h2h_applied": False, "h2h_p": 0.99, "fair": 0.5, "outcome": 0}])    # not applied: ignored
    r = fit.fit_h2h(rows, 4)
    bh = (3 * 0.2 ** 2 + 0.8 ** 2) / 4
    assert r == {"brier_skill": round(1 - bh / 0.25, 6), "n": 4}
    assert fit.fit_h2h(rows, 5) is None                                              # below threshold


def test_thresholds_gate_each_component_and_file_schema(tmp_path):
    params = json.loads(json.dumps(PARAMS))
    rows = _synth_recal(1600, 0.0, 1.0, "G") + _synth_recal(1499, 0.0, 1.0, "R", seed=2)
    st = fit.fit_state(rows, params, fitted_at="2026-10-11T03:00:00Z")
    assert set(st["recalibration"]) == {"G"}                       # R has 1499 < 1500
    assert "benter" in st and st["benter"]["n"] == 3099
    assert "h2h" not in st                                         # no H2H rows at all
    assert st["n_by_class"] == {"G": 1600, "R": 1499}
    # §23.14a: the EV-gate flip evidence rides along once the Benter fit is live (n >= 1500).
    assert set(st) == {"version", "fitted_at", "n_by_class", "recalibration", "benter", "ev_gate_flip"}
    assert isinstance(st["ev_gate_flip"]["approved"], bool)
    assert st["version"] == PARAMS["METHOD_VERSION"]
    assert set(st["recalibration"]["G"]) == {"a", "b", "n"} and set(st["benter"]) == {"alpha", "beta", "n"}
    # too little data -> no document at all
    assert fit.fit_state(_synth_recal(100, 0, 1), params) is None
    # restricted / push / ungraded rows never count
    junk = [dict(r, restricted=True) for r in rows] + [dict(r, outcome="push") for r in rows]
    assert fit.fit_state(junk, params) is None


def test_write_state_is_atomic_and_stable(tmp_path):
    params = PARAMS
    st = fit.fit_state(_synth_recal(1600, 0.0, 1.0), params, fitted_at="2026-10-11T03:00:00Z")
    path = tmp_path / "method_state.json"
    assert fit.write_state(st, path) is True
    sha = path.read_bytes()
    assert json.loads(sha)["fitted_at"] == "2026-10-11T03:00:00Z"
    # same fit, new timestamp: file (and its sha256) untouched
    assert fit.write_state(dict(st, fitted_at="2026-10-12T03:00:00Z"), path) is False
    assert path.read_bytes() == sha
    assert not list(tmp_path.glob("*.tmp"))


def test_fitter_cli_dry_run_and_absent_file(tmp_path, capsys):
    out = tmp_path / "outcomes.jsonl"
    out.write_text("\n".join(json.dumps(dict(r, date="d", eventId=str(i), type_key="t"))
                             for i, r in enumerate(_synth_recal(50, 0, 1))) + "\n", encoding="utf-8")
    st = tmp_path / "method_state.json"
    assert fit.main(["--outcomes", str(out), "--state", str(st)]) == 0
    assert not st.exists()                                   # below threshold: no file ("absent" = interim)
    assert "nothing written" in capsys.readouterr().out
    params = tmp_path / "params.json"
    p = json.loads(json.dumps(PARAMS))
    p["recalibration"]["outcomes_min_n"] = 40
    params.write_text(json.dumps(p), encoding="utf-8")
    assert fit.main(["--outcomes", str(out), "--state", str(st), "--params", str(params), "--dry-run"]) == 0
    assert not st.exists()
    assert fit.main(["--outcomes", str(out), "--state", str(st), "--params", str(params)]) == 0
    assert json.loads(st.read_text("utf-8"))["recalibration"]["G"]["n"] == 50


# ── panel: CLV headline ──────────────────────────────────────────────────────

def test_panel_clv_block_and_weekly_headline():
    rows = [
        {"date": "2026-10-09", "result": "W", "p": 0.7, "fair": 0.6, "odds": 2.0, "closing_odds": 1.6},   # +25%
        {"date": "2026-10-08", "result": "L", "p": 0.6, "fair": 0.5, "odds": 1.5, "closing_odds": 1.5},   # 0
        {"date": "2026-10-07", "result": None, "odds": 1.4, "closing_odds": 1.5},                          # -6.7%
        {"date": "2026-10-06", "result": "W", "p": 0.6, "fair": 0.5, "odds": 1.9},                         # no close
        {"date": "2026-09-01", "result": "W", "p": 0.6, "fair": 0.5, "odds": 9.0, "closing_odds": 3.0},   # out of week
        {"date": "2026-10-09", "result": "W", "odds": 2.0, "closing_odds": 1.0, "clv_suspect": True},
    ]
    b = panel.clv_block(rows[:4])
    assert b["rows"] == 4 and b["n"] == 3
    assert b["mean_clv"] == pytest.approx((0.25 + 0.0 - 1 / 15) / 3, abs=1e-5)
    assert b["pct_beating_close"] == pytest.approx(100 / 3, abs=0.01)
    w = panel.weekly_headline(rows)
    assert w["from"] == "2026-10-03" and w["to"] == "2026-10-09"
    assert w["clv"]["n"] == 3 and w["brier_n"] == 3 and w["brier_skill"] is not None
    assert "CLV" in w["line"] and "Brier skill" in w["line"]
    assert panel.build_panel(rows)["weekly"]["window_days"] == 7
    assert panel.clv_block([])["mean_clv"] is None


def test_unshippable_candidates_without_contract_type_are_still_graded():
    """Unders / BTTS-No / `Or Over - No` carry no contract_market_type; skipping them would fit
    the Over side only."""
    def bare(type_key, market_id, sel, spec=""):
        c = _cand(type_key, "X", spec, sel, 1.9, None)
        c.pop("contract_market_type")
        c["market_id"] = market_id
        return c

    m = _method()
    m["records"][0]["candidates"] = [
        bare("Over/Under Under 2.5", "ou_u25", "Under 2.5"),         # 2-0 -> under 2.5 wins
        bare("Over/Under Under 3", "ou_u3", "Under 3"),
        bare("GG/NG No", "btts_no", "No"),                            # 2-0 -> BTTS no wins
        bare("Home O/U Under 1.5", "tth_u15", "Under 1.5"),           # home scored 2 -> loses
        bare("Home Team Or Over - No", "orh25_no", "No"),             # home won -> "No" loses
        bare("Mystery", "zzz_unknown", "Mystery"),
    ]
    rows, _ = learning.build_rows(m, "2026-10-09", recorded=RESULTS)
    by = {r["type_key"]: r for r in rows if r["eventId"] == "sr:match:1"}
    assert [by[k]["outcome"] for k in ("Over/Under Under 2.5", "Over/Under Under 3", "GG/NG No",
                                       "Home O/U Under 1.5", "Home Team Or Over - No")] == [1, 1, 1, 0, 0]
    assert by["Mystery"]["outcome"] is None and by["Mystery"]["unsettleable_reason"]


def test_quiet_prints_one_summary_line_and_store_aliases(tmp_path, capsys):
    """[WS2b/WS2d] --quiet = exactly one `[settle] <date> graded= candidates= no_result=` line;
    --learning-store / --state-out are aliases of --outcomes-out / --state."""
    mp = tmp_path / "method_2026-10-09.json"
    mp.write_text(json.dumps(_method()), encoding="utf-8")
    rp = tmp_path / "res.json"
    rp.write_text(json.dumps(RESULTS), encoding="utf-8")
    out = tmp_path / "stage" / "outcomes.jsonl"
    argv = ["--method", str(mp), "--date", "2026-10-09", "--recorded-results", str(rp), "--learning",
            "--learning-store", str(out), "--closing-dir", str(tmp_path / "closing"),
            "--closing-odds", str(tmp_path / "none.json"), "--quiet"]
    assert settle_daily.main(argv) == 0
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert len(lines) == 1
    assert lines[0].startswith("[settle] 2026-10-09 graded=3 candidates=") and lines[0].endswith("no_result=1 usable=3 prob_differs=0")
    assert len(learning.load_outcomes(out)) == 3
    st = tmp_path / "stage" / "method_state.json"
    assert fit.main(["--learning-store", str(out), "--state-out", str(st)]) == 0
    assert not st.exists()                                   # below thresholds: nothing written


def test_movement_needs_an_engine_stamped_opening_price(tmp_path):
    """WS6 D9: movement = (odds_open - close) / odds_open, only from the engine-stamped first-scrape price.
    Without a stamp it is null: the board price against the same close would make movement a pure
    function of clv (movement = 1 - 1 / (1 + clv))."""
    closing = _closing_rows(tmp_path)                       # captured close for Over 1.5 = 1.33
    plain, _ = learning.build_rows(_method(), "2026-10-09", recorded=RESULTS, closing_rows=closing)
    o = next(r for r in plain if r["type_key"] == "Over/Under Over 1.5")
    assert o["odds_open"] is None and o["movement"] is None
    assert o["clv"] == pytest.approx(1.40 / 1.33 - 1, abs=1e-6)     # CLV is unaffected
    stamped = _method()
    stamped["records"][0]["candidates"][0]["odds_open"] = 1.50     # opened at 1.50, board price now 1.40
    rows, _ = learning.build_rows(stamped, "2026-10-09", recorded=RESULTS, closing_rows=closing)
    o = next(r for r in rows if r["type_key"] == "Over/Under Over 1.5")
    assert o["odds"] == 1.40 and o["odds_open"] == 1.50
    assert o["movement"] == pytest.approx(0.113333, abs=1e-6)       # (1.50 - 1.33) / 1.50
    assert o["clv"] == pytest.approx(1.40 / 1.33 - 1, abs=1e-6)     # CLV still prices the board odds
    nocl = next(r for r in learning.build_rows(stamped, "2026-10-09", recorded=RESULTS, closing_rows=[])[0]
                if r["type_key"] == "Over/Under Over 1.5")
    assert nocl["movement"] is None and nocl["odds_open"] == 1.50
