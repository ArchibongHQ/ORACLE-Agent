"""[Phase 8] Tests for the write-back path: ledger contract, CLV, write-back.

The load-bearing test in this file is `test_write_back_reproduces_golden_rows`:
it re-derives `result` and `pnl` for all 138 golden rows from the REAL results
files and asserts it matches the recorded golden values exactly. That is the
proof the writer grades correctly — not a self-consistency check against itself,
but a comparison against 138 independently-produced real settlements.

Run: `python -m pytest tools/settlement/test_settlement_writeback.py -q`
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tools.settlement import clv, grading, ledger as ledger_mod, writeback

ROOT = ledger_mod.REPO_ROOT
GOLDEN = ROOT / "docs" / "evidence" / "golden" / "settled_rows_2026-10.json"
RESULTS_GLOB = "2026-10-*/results_*.json"

NOW = datetime(2026, 10, 6, 12, 0, tzinfo=timezone.utc)


# ── helpers ────────────────────────────────────────────────────────────────────

def _load_golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def _all_real_results() -> list:
    """Every fixture from the three real results files, as FixtureResults."""
    from tools import settle_daily as sd

    out = []
    base = GOLDEN.parent
    for p in sorted(base.glob(RESULTS_GLOB)):
        out.extend(sd.read_recorded_results(json.loads(p.read_text(encoding="utf-8"))))
    return out


def _row(**kw) -> dict:
    base = {
        "date": "2026-10-02", "eventId": "sr:match:1", "home": "Alpha", "away": "Beta",
        "league": "Test", "kickoffUtc": "2026-10-02T18:00:00Z", "marketId": "18",
        "marketName": "Over/Under", "specifier": "total=2.5", "selection": "Over 2.5",
        "odds_publish": 1.9, "model_prob": 0.6, "devig_prob": 0.55, "ev": 0.05,
        "corr": 5, "tier": "A", "susp_key": "", "closing_odds": None,
        "result": None, "profit": None,
    }
    base.update(kw)
    return base


# ── ledger contract ────────────────────────────────────────────────────────────

class TestLedgerContract:
    @pytest.mark.parametrize("mid,spec,sel,expect", [
        ("1", None, "Draw", "draw"),
        ("1", None, "Home", "home"),
        ("10", None, "Home or Draw", "dc_1x"),
        ("10", None, "Home or Away", "dc_12"),
        ("10", None, "Draw or Away", "dc_x2"),
        ("11", None, "Home", "dnb_home"),
        ("11", None, "Away", "dnb_away"),
        ("18", "total=1.5", "Over 1.5", "over15"),
        ("18", "total=2", "Over 2", "over20"),
        ("18", "total=2.5", "Under 2.5", "under25"),
        ("19", "total=0.5", "Over 0.5", "team_home_over05"),
        ("19", "total=1.5", "Over 1.5", "team_home_over15"),
        ("20", "total=0.5", "Over 0.5", "team_away_over05"),
        ("29", None, "Yes", "btts_yes"),
        ("68", "total=1.5", "Over 1.5", "fh_over15"),
        ("69", "total=0.5", "Over 0.5", "fh_team_home_over05"),
        ("70", "total=0.5", "Over 0.5", "fh_team_away_over05"),
    ])
    def test_maps_real_ledger_vocabulary(self, mid, spec, sel, expect):
        c = ledger_mod.contract_for_row(_row(marketId=mid, specifier=spec, selection=sel))
        assert c.ok, c.reason
        assert c.market_type == expect

    @pytest.mark.parametrize("spec,sel,expect_line", [
        ("hcp=1:0", "Home (1:0)", -1.0),
        ("hcp=0:1", "Away (0:1)", 1.0),
        ("hcp=2:0", "Home (2:0)", -2.0),
        ("hcp=0:3", "Away (0:3)", 3.0),
        ("hcp=4:0", "Home (4:0)", -4.0),   # [2026-10-12] live-ledger rung, settlement-only ladder
        ("hcp=0:5", "Away (0:5)", 5.0),    # [2026-10-12] symmetric whole-line pin for "5"
    ])
    def test_handicap_colon_form(self, spec, sel, expect_line):
        c = ledger_mod.contract_for_row(_row(marketId="14", specifier=spec, selection=sel))
        assert c.ok, c.reason
        assert c.line == pytest.approx(expect_line)
        # And the emitted type must parse back to the SAME line.
        parsed = grading.parse_ah_line(c.market_type)
        assert parsed is not None and parsed[0] == pytest.approx(expect_line)

    def test_passes_through_existing_market_type(self):
        """A row that already speaks the contract vocabulary is not re-derived."""
        c = ledger_mod.contract_for_row({"marketType": "ah_home_minus1", "line": -1.0})
        assert c.ok and c.market_type == "ah_home_minus1" and c.line == -1.0

    def test_refuses_unknown_market_id(self):
        c = ledger_mod.contract_for_row(_row(marketId="9999", selection="Over 2.5"))
        assert c.refused and "9999" in c.reason

    def test_refuses_handicap_whose_label_contradicts_specifier(self):
        """`hcp=1:0` + `Home (0:1)` is a feed bug, not a line to guess."""
        c = ledger_mod.contract_for_row(
            _row(marketId="14", specifier="hcp=1:0", selection="Home (0:1)"))
        assert c.refused and "disagree" in c.reason

    def test_refuses_totals_whose_selection_contradicts_specifier(self):
        c = ledger_mod.contract_for_row(
            _row(marketId="18", specifier="total=2.5", selection="Over 1.5"))
        assert c.refused and "refusing to guess" in c.reason

    def test_refuses_row_with_neither_market_type_nor_id(self):
        c = ledger_mod.contract_for_row({"selection": "Over 2.5"})
        assert c.refused and "marketId" in c.reason

    def test_every_emitted_type_is_gradeable(self):
        """No emitted market type may be one the grader refuses to grade.

        This is the property that makes the adapter safe to run unattended: a
        spelling that the grader cannot parse is caught HERE, at translation
        time, rather than 3 hours after kickoff as a silent unsettleable row.
        """
        mr = grading.MatchResult(1, 1, 0, 0)
        cases = [
            ("1", None, "Draw"), ("10", None, "Home or Draw"), ("11", None, "Home"),
            ("18", "total=2.5", "Over 2.5"), ("19", "total=1.5", "Over 1.5"),
            ("20", "total=0.5", "Under 0.5"), ("29", None, "Yes"),
            ("68", "total=1.5", "Over 1.5"), ("69", "total=0.5", "Over 0.5"),
            ("70", "total=0.5", "Over 0.5"), ("14", "hcp=1:0", "Home (1:0)"),
            ("16", "hcp=2.5", "Home (+2.5)"), ("16", "hcp=-2.5", "Away (+2.5)"),
        ]
        for mid, spec, sel in cases:
            c = ledger_mod.contract_for_row(_row(marketId=mid, specifier=spec, selection=sel))
            assert c.ok, f"{mid}/{sel}: {c.reason}"
            reason = grading.unsettled_reason(c.market_type, mr, c.line)
            assert reason is None, f"{mid}/{sel} -> {c.market_type}: {reason}"

    def test_the_second_half_1x2_is_graded_on_the_second_half_score(self):
        """[2026-10-23] marketId 83 ("2nd Half - 1X2") was refused by the market table
        while the engine was already shipping it (one live ledger row on 2026-10-23).

        The contract it must resolve to is the half-scoped 1X2, and that scoping is
        the whole point: the leg settles on the SECOND-half score, so a fixture won
        2-1 after leading 2-1 at the break is a LOSS on the 2nd-half home leg.
        """
        c = ledger_mod.contract_for_row(
            _row(marketId="83", marketName="2nd Half - 1X2", specifier=None, selection="Home"))
        assert c.ok, c.reason
        assert c.market_type == "sh_home"
        # FT 2-1 with HT 1-1 -> second half 1-0: the home leg wins.
        won = grading.grade_leg(c.market_type, grading.MatchResult(2, 1, 1, 1), 1.46)
        assert won is not None and won.outcome == "win"
        # FT 2-1 with HT 2-1 -> second half 0-0: the same leg LOSES on the 2H score
        # though it won on the FT score. This is the assertion that proves the scoping.
        lost = grading.grade_leg(c.market_type, grading.MatchResult(2, 1, 2, 1), 1.46)
        assert lost is not None and lost.outcome == "loss"
        for sel, mt in (("Draw", "sh_draw"), ("Away", "sh_away")):
            row = ledger_mod.contract_for_row(
                _row(marketId="83", marketName="2nd Half - 1X2", specifier=None, selection=sel))
            assert row.ok and row.market_type == mt, row.reason

    def test_a_half_scoped_1x2_whose_name_disagrees_is_refused(self):
        """The marketName cross-checks the half; it never supplies the contract."""
        c = ledger_mod.contract_for_row(
            _row(marketId="83", marketName="1X2", specifier=None, selection="Home"))
        assert c.refused and "2nd half" in c.reason

    def test_an_unknown_market_id_is_refused(self):
        c = ledger_mod.contract_for_row(_row(marketId="999", selection="Home"))
        assert c.refused and "999" in c.reason

    def test_resolves_every_row_of_the_real_185_row_ledger(self):
        """The whole point: 185/185, where before this module 185/185 were null."""
        src = ROOT.parent / "wt-mae"  # placeholder, replaced below
        rows = _real_ledger_rows()
        if rows is None:
            pytest.skip("the live .tmp engine ledger is not present in this environment")
        bad = [(r.get("marketId"), r.get("selection"), ledger_mod.contract_for_row(r).reason)
               for r in rows if ledger_mod.contract_for_row(r).refused]
        assert bad == [], f"{len(bad)} of {len(rows)} rows unresolvable: {bad[:5]}"


def _real_ledger_rows() -> list | None:
    """The live engine ledger if it exists here, else None.

    It lives in gitignored `.tmp/`, so it is absent on a fresh clone and in CI.
    The test SKIPS rather than failing: its absence is a property of the
    environment, not a defect in the adapter. The 11-case table above covers the
    same vocabulary deterministically and always runs.
    """
    p = ledger_mod.ENGINE_LEDGER
    if not p.exists():
        return None
    try:
        rows = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rows if isinstance(rows, list) and rows else None


# ── CLV ────────────────────────────────────────────────────────────────────────

class TestClv:
    def test_log_form_matches_definition(self):
        assert clv.clv_log(2.0, 1.8) == pytest.approx(math.log(2.0 / 1.8))
        assert clv.clv_log(1.8, 2.0) == pytest.approx(math.log(1.8 / 2.0))

    def test_sign_convention(self):
        """Positive = took a better price than the close. This is the whole
        interpretation; if it ever flips, every CLV claim inverts."""
        assert clv.clv_log(2.0, 1.5) > 0
        assert clv.clv_log(1.5, 2.0) < 0
        assert clv.clv_log(1.9, 1.9) == pytest.approx(0.0)

    def test_linear_and_log_are_exact_transforms(self):
        for taken, close in [(2.0, 1.8), (1.4, 1.9), (3.0, 2.2), (1.25, 1.25)]:
            assert math.expm1(clv.clv_log(taken, close)) == pytest.approx(
                clv.clv_linear(taken, close))

    def test_all_three_clv_forms_are_one_transform(self):
        """`clv_pct` is the third member of the CLV surface. It had no caller
        AND no test, so it could have drifted from `clv_log` unnoticed."""
        for taken, close in [(2.0, 1.8), (1.4, 1.9), (3.0, 2.2), (1.25, 1.25)]:
            assert clv.clv_pct(taken, close) == pytest.approx(
                math.log(taken / close) * 100.0)
        assert clv.clv_pct(1.9, 1.9) == pytest.approx(0.0)
        # missing stays missing — never 0.0, which is a real CLV claim
        assert clv.clv_pct(None, 1.9) is None
        assert clv.clv_pct(1.9, None) is None

    @pytest.mark.parametrize("bad", [None, 0, 1.0, -2.0, "", "abc", float("nan"), float("inf"), True])
    def test_missing_price_is_none_never_zero(self, bad):
        """0.0 CLV is a real claim. Using it for 'no price' would make an
        unmeasured fleet look perfectly efficient."""
        assert clv.clv_log(bad, 1.9) is None
        assert clv.clv_log(1.9, bad) is None
        assert clv.clv_linear(bad, 1.9) is None

    def test_mean_publishes_its_denominator(self):
        rows = [
            {"result": "W", "odds": 2.0, "closing_odds": 1.8},
            {"result": "L", "odds": 1.9, "closing_odds": 2.0},
            {"result": "W", "odds": 1.5, "closing_odds": None},   # no close
            {"result": None, "odds": 3.0, "closing_odds": 2.0},   # unsettled
        ]
        m = clv.mean_clv(rows)
        assert m["rows"] == 3 and m["n"] == 2
        assert m["mean"] == pytest.approx(
            (math.log(2.0 / 1.8) + math.log(1.9 / 2.0)) / 2, abs=1e-6)

    def test_mean_is_none_on_empty_not_zero(self):
        assert clv.mean_clv([])["mean"] is None
        assert clv.mean_clv([{"result": "W", "odds": 2.0}])["mean"] is None

    def test_log_is_additive_so_no_single_longshot_dominates(self):
        """Why the plan asks for the log form: a geometric mean, not an arithmetic
        one. One 20.0 longshot cannot swamp the mean the way it does linearly."""
        base = [{"result": "W", "odds": 1.5, "closing_odds": 1.5}] * 9
        spike = base + [{"result": "W", "odds": 20.0, "closing_odds": 1.5}]
        # Log form: the spike is one 12.3x ratio among ten picks, so the mean
        # stays modest.
        assert clv.mean_clv(spike)["mean_pct"] < 30.0
        # The linear form reports +123% for the same ten rows, i.e. it claims a
        # fleet-wide edge that nine flat picks cannot support.
        lin = [r["odds"] / r["closing_odds"] - 1.0 for r in spike]
        assert sum(lin) / len(lin) > 1.0

    def test_suspect_rows_excluded_by_default(self):
        rows = [
            {"result": "W", "odds": 2.0, "closing_odds": 1.8, "clv_suspect": True},
            {"result": "W", "odds": 2.0, "closing_odds": 1.8},
        ]
        assert clv.mean_clv(rows)["n"] == 1
        assert clv.mean_clv(rows, require_usable=False)["n"] == 2

    def test_snapshot_window_drops_in_play_and_undated(self):
        """An in-play price pasted into `closing_odds` manufactures CLV."""
        snapshots = [
            {"snapshotAt": "2026-10-02T17:00:00Z", "odds": {"ou25": {"over": "1.90"}}},
            {"snapshotAt": "2026-10-02T17:55:00Z", "odds": {"ou25": {"over": "1.88"}}},
            {"snapshotAt": "2026-10-02T18:30:00Z", "odds": {"ou25": {"over": "1.20"}}},  # in play
            {"odds": {"ou25": {"over": "9.99"}}},                                       # undated
        ]
        window = clv.snapshots_before_kickoff(snapshots, "2026-10-02T18:00:00Z")
        assert len(window) == 2
        assert window[-1]["snapshotAt"] == "2026-10-02T17:55:00Z"

    def test_closing_price_takes_the_last_pre_kickoff_quote(self):
        from tools import settle_daily as sd

        row = {"marketType": "over25", "kickoffUtc": "2026-10-02T18:00:00Z", "odds": 1.9}
        snapshots = [
            {"eventId": "e1", "snapshotAt": "2026-10-02T17:00:00Z",
             "odds": {"ou25": {"over": "2.00", "under": "1.75"}}},
            {"eventId": "e1", "snapshotAt": "2026-10-02T17:58:00Z",
             "odds": {"ou25": {"over": "1.95", "under": "1.80"}}},
            {"eventId": "e1", "snapshotAt": "2026-10-02T18:10:00Z",
             "odds": {"ou25": {"over": "1.10", "under": "8.00"}}},
        ]
        odds, usable, _why = clv.closing_price(row, snapshots, quote_for=sd.closing_quote_for)
        assert odds == pytest.approx(1.95) and usable is True

    def test_closing_price_absent_when_only_in_play(self):
        from tools import settle_daily as sd

        row = {"marketType": "over25", "kickoffUtc": "2026-10-02T18:00:00Z", "odds": 1.9}
        odds, usable, why = clv.closing_price(row, [
            {"eventId": "e1", "snapshotAt": "2026-10-02T18:10:00Z", "odds": {}},
        ], quote_for=sd.closing_quote_for)
        assert odds is None and usable is False and why

    def test_clv_by_groups_and_keeps_empty_groups(self):
        rows = [
            {"result": "W", "family": "total", "odds": 2.0, "closing_odds": 1.8},
            {"result": "W", "family": "ah", "odds": 2.0, "closing_odds": None},
        ]
        got = clv.clv_by(rows, "family")
        assert got["total"]["n"] == 1
        assert got["ah"]["n"] == 0 and got["ah"]["mean"] is None


# ── is_due ─────────────────────────────────────────────────────────────────────

class TestIsDue:
    def test_holds_a_row_until_horizon_passes(self):
        row = {"kickoffUtc": "2026-10-02T18:00:00Z"}
        assert not writeback.is_due(row, datetime(2026, 10, 2, 20, 0, tzinfo=timezone.utc))[0]
        assert writeback.is_due(row, datetime(2026, 10, 2, 21, 1, tzinfo=timezone.utc))[0]

    def test_zero_horizon_settles_at_kickoff(self):
        row = {"kickoffUtc": "2026-10-02T18:00:00Z"}
        assert writeback.is_due(row, datetime(2026, 10, 2, 18, 0, tzinfo=timezone.utc), 0.0)[0]

    def test_undated_row_is_due_and_says_why(self):
        """Undated cannot be shown premature; holding it back would leave the
        oldest, worst-provenance rows permanently ungraded."""
        due, why = writeback.is_due({}, NOW)
        assert due and "kickoffUtc" in why


# ── write-back ─────────────────────────────────────────────────────────────────

class TestWriteBack:
    def test_fills_result_pnl_and_closing_odds(self, tmp_path):
        from tools import settle_daily as sd

        rows = [_row(odds_publish=1.9)]
        results = [sd.FixtureResult(
            event_id="sr:match:1", home="Alpha", away="Beta",
            home_goals=3, away_goals=1, source="test", matched_by="event_id")]
        snapshots = [{"eventId": "sr:match:1", "snapshotAt": "2026-10-02T17:00:00Z",
                      "odds": {"ou25": {"over": "2.00", "under": "1.75"}}}]
        out, rep = writeback.write_back(rows, results=results, closing_snapshots=snapshots, now=NOW)
        assert out[0]["result"] == "W"
        assert out[0]["pnl"] == pytest.approx(0.9)
        assert out[0]["profit"] == pytest.approx(0.9)
        assert out[0]["closing_odds"] == pytest.approx(2.00)
        assert out[0]["clv"] == pytest.approx(-0.05, abs=1e-6)
        assert out[0]["clv_log"] == pytest.approx(math.log(1.9 / 2.0), abs=1e-6)
        assert rep["graded"] == 1 and rep["by_result"]["W"] == 1

    def test_quarter_line_splits_into_two_half_stakes(self):
        """A quarter line is two half-stakes, so it settles on the AVERAGE of the
        two verdicts. The case that proves it: Over 2.25 at exactly 2 goals is
        half-on-Over-2.0 (PUSH) + half-on-Over-2.5 (LOSS) = a HALF-LOSS.

        The naive readings both fail here, in opposite directions: treating the
        push as "no result" reports a clean loss, and treating the line as 2.0
        reports a push. Only the split gives -0.5 units.
        """
        from tools import settle_daily as sd

        rows = [_row(marketId="18", specifier="total=2.25", selection="Over 2.25",
                     odds_publish=2.0)]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 1, 1, source="t", matched_by="m")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] == "U"
        assert out[0]["pnl"] == pytest.approx(-0.5)   # half of -1.0

    def test_quarter_line_half_win_at_three_goals(self):
        """Over 2.25 at 3 goals: half on 2.0 WINS, half on 2.5 WINS = a full win."""
        from tools import settle_daily as sd

        rows = [_row(marketId="18", specifier="total=2.25", selection="Over 2.25",
                     odds_publish=2.0)]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 2, 1, source="t", matched_by="m")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] == "W" and out[0]["pnl"] == pytest.approx(1.0)

    def test_275_half_win_at_three_goals(self):
        """The mirror image: Over 2.75 at 3 goals is half-on-2.5 (WIN) +
        half-on-3.0 (PUSH) = HALF-WIN. Getting 2.75 and 2.25 the same way is
        the bug `grading.quarter_split`'s docstring documents."""
        from tools import settle_daily as sd

        rows = [_row(marketId="18", specifier="total=2.75", selection="Over 2.75",
                     odds_publish=2.0)]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 2, 1, source="t", matched_by="m")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] == "V"
        assert out[0]["pnl"] == pytest.approx(0.5)

    def test_whole_line_exact_hit_pushes_with_zero_pnl(self):
        from tools import settle_daily as sd

        rows = [_row(marketId="18", specifier="total=2", selection="Over 2", odds_publish=2.0)]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 1, 1, source="t", matched_by="m")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] == "P" and out[0]["pnl"] == 0.0

    def test_missing_half_time_score_stays_null_with_a_reason(self):
        """A 1st-half row with no HT score must NOT be graded from the FT score.
        A settled-looking row built on a defaulted 0 is the fabrication §0.6
        forbids."""
        from tools import settle_daily as sd

        rows = [_row(marketId="68", specifier="total=0.5", selection="Over 0.5")]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 2, 0, source="t", matched_by="m")]
        out, rep = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] is None
        assert out[0]["pnl"] is None
        assert "half-time" in out[0]["unsettleable_reason"]
        assert rep["graded"] == 0 and len(rep["unsettleable"]) == 1

    def test_half_time_score_when_present_grades_it(self):
        """Same 1st-half row, now WITH the HT score: 1-0 at the break, so
        Over 0.5 in the first half wins."""
        from tools import settle_daily as sd

        rows = [_row(marketId="68", specifier="total=0.5", selection="Over 0.5")]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 2, 0, 1, 0, source="t", matched_by="m")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] == "W" and out[0]["pnl"] == pytest.approx(0.9)

    def test_half_time_graded_on_the_half_not_the_full_time(self):
        """FT 2-0 but HT 0-0: the first-half Over 0.5 LOSES. Grading on the FT
        score would report a win — this is the row that makes the HT field
        load-bearing rather than decorative."""
        from tools import settle_daily as sd

        rows = [_row(marketId="68", specifier="total=0.5", selection="Over 0.5")]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 2, 0, 0, 0, source="t", matched_by="m")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] == "L" and out[0]["pnl"] == pytest.approx(-1.0)

    def test_unknown_market_id_is_refused_not_guessed(self):
        from tools import settle_daily as sd

        rows = [_row(marketId="4242", selection="Mystery")]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 1, 0, source="t", matched_by="m")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] is None and "4242" in out[0]["unsettleable_reason"]

    def test_absent_result_leaves_null_and_records_a_reason(self):
        out, rep = writeback.write_back([_row()], results=[], now=NOW)
        assert out[0]["result"] is None
        assert "no result" in out[0]["unsettleable_reason"]
        assert rep["no_result"] == 1

    def test_is_idempotent_by_default(self):
        """Re-running must not rewrite a settled row from a worse source."""
        from tools import settle_daily as sd

        rows = [_row()]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 3, 1, source="t", matched_by="m")]
        first, _ = writeback.write_back(rows, results=results, now=NOW)
        second, rep = writeback.write_back(first, results=results, now=NOW)
        assert second[0]["result"] == "W"
        assert rep["graded"] == 0 and rep["already_settled"] == 1

    def test_overwrite_regrades(self):
        """A corrected source must not silently rewrite a settled row — and
        `--overwrite` must actually be able to.

        The two fixtures differ in the SCORE, not just the direction: 3-0 and 0-3
        are the same total, so an Over market would settle the same either way
        and the test would pass without the overwrite ever taking effect. The
        line is therefore chosen so the two scores differ in total.
        """
        from tools import settle_daily as sd

        rows = [_row(marketId="18", specifier="total=2.5", selection="Over 2.5")]
        win = [sd.FixtureResult("e", "Alpha", "Beta", 3, 0, source="t", matched_by="m")]        # 3 goals
        loss = [sd.FixtureResult("e", "Alpha", "Beta", 1, 1, source="corrected", matched_by="m")]  # 2 goals

        settled, _ = writeback.write_back(rows, results=win, now=NOW)
        assert settled[0]["result"] == "W"

        # Without --overwrite the corrected source is ignored.
        held, rep = writeback.write_back(settled, results=loss, now=NOW)
        assert held[0]["result"] == "W" and rep["already_settled"] == 1
        assert held[0]["result_source"] == "t"

        redone, rep = writeback.write_back(settled, results=loss, now=NOW, overwrite=True)
        assert redone[0]["result"] == "L" and rep["graded"] == 1
        assert redone[0]["result_source"] == "corrected"
        assert redone[0]["pnl"] == pytest.approx(-1.0)

    def test_row_not_yet_due_is_left_alone(self):
        from tools import settle_daily as sd

        rows = [_row(kickoffUtc="2026-10-10T18:00:00Z")]
        results = [sd.FixtureResult("e", "Alpha", "Beta", 3, 1, source="t", matched_by="m")]
        out, rep = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] is None and rep["not_due"] == 1 and rep["graded"] == 0

    def test_does_not_mutate_the_input(self):
        from tools import settle_daily as sd

        rows = [_row()]
        snapshot = json.dumps(rows, sort_keys=True)
        writeback.write_back(rows, results=[
            sd.FixtureResult("e", "Alpha", "Beta", 3, 1, source="t", matched_by="m")], now=NOW)
        assert json.dumps(rows, sort_keys=True) == snapshot

    def test_pair_key_match_flips_swapped_source(self):
        """A source that lists the teams the other way round must be re-oriented.

        The source reports `home=Beta away=Alpha, 0-2`, i.e. Beta scored 0 and
        Alpha scored 2. The row wants `home=Alpha`. Grading the raw source
        against the row would read "Home" as Beta and call it a loss; after the
        flip Alpha is the home side with 2 goals, so the Home market WON. The
        assertion is the whole point: an un-flipped source inverts this row.
        """
        from tools import settle_daily as sd

        rows = [_row(marketId="1", selection="Home", home="Alpha", away="Beta")]
        results = [sd.FixtureResult("e", "Beta", "Alpha", 0, 2, source="t", matched_by="pair")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] == "W"
        assert "swapped" in out[0]["matched_by"]

    def test_pair_key_without_flip_would_invert_a_side_specific_market(self):
        """The sharper version of the case above, on a market where the two
        readings are not even the same bet."""
        from tools import settle_daily as sd

        rows = [_row(marketId="1", selection="Away", home="Alpha", away="Beta")]
        # Source: home=Alpha away=Beta, 1-0 -> Alpha home won, so Away LOSES.
        results = [sd.FixtureResult("e", "Alpha", "Beta", 1, 0, source="t", matched_by="m")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] == "L"

    def test_row_with_only_fixture_string_still_orients_correctly(self):
        """A `settle_daily` row carries `fixture: "Home v Away"` and no home/away
        fields. If the pair is not recovered from it, the orientation flip
        "corrects" an already-correct source and grades the WRONG TEAM — which
        inverts every side-specific market rather than nudging one."""
        from tools import settle_daily as sd

        rows = [{
            "date": "2026-10-02", "fixture": "Alpha v Beta", "eventId": "sr:match:9",
            "marketType": "dnb_away", "market": "DNB Away", "odds": 2.0,
            "kickoffUtc": "2026-10-02T18:00:00Z",
        }]
        # Alpha (home) beat Beta 2-0, so Beta away lost -> DNB away is a LOSS.
        results = [sd.FixtureResult("e", "Alpha", "Beta", 2, 0, source="t", matched_by="m")]
        out, _ = writeback.write_back(rows, results=results, now=NOW)
        assert out[0]["result"] == "L"
        assert out[0]["home"] == "Alpha" and out[0]["away"] == "Beta"

    def test_teams_of_recovers_the_pair(self):
        assert writeback.teams_of({"home": "A", "away": "B"}) == ("A", "B")
        assert writeback.teams_of({"fixture": "A v B"}) == ("A", "B")
        assert writeback.teams_of({}) == ("", "")
        # An explicit field wins over the parsed one.
        assert writeback.teams_of({"home": "X", "fixture": "A v B"}) == ("X", "B")

    def test_output_is_loadable_by_backtest_loader(self):
        """The write-back report must be in one of the two shapes
        `backtest.load_rows` auto-detects, or Phase 1's harness cannot read it."""
        from tools.oracle_engine.backtest import load_rows

        from tools import settle_daily as sd

        out, _ = writeback.write_back([_row()], results=[
            sd.FixtureResult("e", "Alpha", "Beta", 3, 1, source="t", matched_by="m")], now=NOW)
        assert len(load_rows_from(out)) == 1

    def test_aliases_present_for_settlement_report(self):
        from tools import settle_daily as sd

        out, _ = writeback.write_back([_row()], results=[
            sd.FixtureResult("e", "Alpha", "Beta", 3, 1, source="t", matched_by="m")], now=NOW)
        r = out[0]
        for key in ("odds", "odds_publish", "model_prob", "devig_prob", "profit", "pnl"):
            assert r.get(key) is not None, key

    def test_save_rows_is_atomic_and_round_trips(self, tmp_path):
        p = tmp_path / "led.json"
        writeback.save_rows(p, [_row(), _row(eventId="sr:match:2")])
        assert len(ledger_mod.load_ledger(p)) == 2
        assert not list(tmp_path.glob("*.tmp"))


def load_rows_from(rows: list[dict]) -> list[dict]:
    """Round-trip `rows` through the shape `backtest.load_rows` accepts."""
    import tempfile

    from tools.oracle_engine.backtest import load_rows

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump({"rows": rows}, fh)
        path = fh.name
    try:
        return load_rows(path)
    finally:
        Path(path).unlink(missing_ok=True)


# ── THE PROOF: re-derive all 138 golden rows from the real results files ───────

def _golden_key(r: dict) -> str:
    """Identity of a golden row. The `market` label is part of it because one
    event carries several rows (a board row and a slip leg, or a DC and a DC&total)
    that share an `eventId` and a `marketType`."""
    return (f"{r.get('eventId')}|{r.get('marketType')}|{r.get('market')}|"
            f"{r.get('board')}|{r.get('on_board')}")


def test_write_back_reproduces_golden_rows():
    """Re-grade all 138 golden rows from the REAL results files and require an
    exact match on `result` and `pnl`.

    This is the load-bearing test of the phase. The golden rows were produced by
    `settle_daily.py` in a separate investigation
    (`docs/evidence/GOLDEN_SETTLED_2026-10.md`); the results files hold real
    Sportradar / ESPN / Google-AI-Mode scores. Reproducing all 138 from scratch
    means the write-back path agrees with an INDEPENDENTLY produced settlement,
    not merely with itself.
    """
    golden = _load_golden()["rows"]
    results = _all_real_results()
    assert results, "no real results loaded"

    # Un-settle the golden rows: the write-back must re-derive every field.
    stripped = [{k: v for k, v in r.items()
                 if k not in ("result", "pnl", "profit", "outcome", "settled",
                              "unsettleable_reason")}
                for r in golden]

    out, rep = writeback.write_back(
        stripped, results=results, now=NOW, horizon_hours=0.0)

    by_key: dict[str, dict] = {}
    for r in out:
        by_key.setdefault(_golden_key(r), r)

    mismatches: list[str] = []
    for g in golden:
        key = _golden_key(g)
        got = by_key.get(key)
        if got is None:
            mismatches.append(f"{key}: row missing from write-back output")
            continue
        if str(got.get("result") or "") != str(g.get("result") or ""):
            mismatches.append(
                f"{key}: result {got.get('result')!r} != golden {g.get('result')!r}")
            continue
        gp, np_ = g.get("pnl"), got.get("pnl")
        if gp is None and np_ is None:
            continue
        if gp is None or np_ is None or abs(float(gp) - float(np_)) > 1e-6:
            mismatches.append(f"{key}: pnl {np_!r} != golden {gp!r}")

    assert not mismatches, (
        f"{len(mismatches)} of {len(golden)} golden rows disagree:\n  "
        + "\n  ".join(mismatches[:15])
    )
    # And the tally should look like the documented headline.
    settled = [r for r in out if r.get("result") in ("W", "L")]
    assert len(settled) >= 120, f"only {len(settled)} decisive rows re-derived"
    assert rep["graded"] >= 120


class TestSettlementModuleIntegration:
    """`settlement.py` is the reporting module over the ledger — the fix is only
    real if the reporter can now SEE the engine ledger and price the halves."""

    def test_engine_ledger_is_in_the_reported_file_list(self):
        from tools.settlement import settlement as st

        assert st.ENGINE_LEDGER in st.FILES, (
            "the engine ledger is written to .tmp/oracle_engine/ and read from "
            "tools/settlement/data/ — no reader and writer ever named one file")

    def test_summary_prices_a_half_loss_as_minus_half_not_minus_one(self):
        """A half-loss `U` is -0.5 units. The old flat formula scored it -1.0,
        halving the loss on every quarter-line row."""
        from tools.settlement import settlement as st

        rows = [
            {"result": "U", "odds_publish": 3.0, "pnl": -0.5, "profit": -0.5, "corr": 5},
            {"result": "V", "odds_publish": 3.0, "pnl": 1.0, "profit": 1.0, "corr": 5},
        ]
        assert st._row_pnl(rows[0]) == pytest.approx(-0.5)
        assert st._row_pnl(rows[1]) == pytest.approx(1.0)

    def test_summary_excludes_unpriced_rows_and_counts_them(self):
        from tools.settlement import settlement as st

        rows = [
            {"result": "W", "odds_publish": 2.0, "pnl": 1.0, "corr": 5},
            {"result": "W", "odds_publish": None, "pnl": None, "corr": 5},
        ]
        s = st.summary(rows)
        assert s["n"] == 2 and s["pnl_known"] == 1 and s["pnl_missing"] == 1
        assert s["net"] == pytest.approx(1.0)
        assert s["roi"] == pytest.approx(1.0)     # denominator is the KNOWN rows

    def test_clv_summary_is_reachable_from_the_report_module(self):
        from tools.settlement import settlement as st

        rows = [
            {"result": "W", "odds": 2.0, "closing_odds": 1.8, "corr": 5},
            {"result": "L", "odds": 1.9, "closing_odds": 2.0, "corr": 5},
        ]
        assert st.clv_summary(rows)["n"] == 2

    def test_report_renders_a_clv_section(self):
        from tools.settlement import settlement as st

        text = st.report()
        assert "Closing-line value" in text

    def test_load_rows_accepts_both_ledger_shapes(self, tmp_path):
        from tools.settlement import settlement as st

        bare = tmp_path / "bare.json"
        bare.write_text(json.dumps([{"result": "W", "odds_publish": 2.0}]), encoding="utf-8")
        obj = tmp_path / "obj.json"
        obj.write_text(json.dumps({"rows": [{"result": "L", "odds_publish": 2.0}],
                                   "summary": {}}), encoding="utf-8")
        assert len(st._rows_from(json.loads(bare.read_text(encoding="utf-8")))) == 1
        assert len(st._rows_from(json.loads(obj.read_text(encoding="utf-8")))) == 1
        assert st._rows_from("nonsense") == []

    def test_a_missing_ledger_is_empty_not_an_error(self, tmp_path):
        """`.tmp/` is gitignored, so on a fresh clone the engine ledger does not
        exist. A reporter that raises there is a reporter nobody runs."""
        from tools.settlement import settlement as st

        assert st._rows_from(json.loads("[]")) == []
        assert ledger_mod.load_ledger(tmp_path / "absent.json") == []


def test_golden_rows_carry_no_closing_odds_so_clv_is_unavailable_honestly():
    """The golden file records NO closing price on any of its 138 rows.

    So mean CLV over it is None, not 0.0. This test exists to pin that honesty:
    if a future change starts writing a closing price, this test should be
    updated deliberately rather than the zero quietly appearing.
    """
    rows = _load_golden()["rows"]
    assert all(r.get("closing_odds") is None for r in rows)
    assert clv.mean_clv(rows)["mean"] is None
