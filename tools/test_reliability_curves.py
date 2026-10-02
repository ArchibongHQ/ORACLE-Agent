"""Tests for `tools/reliability_curves.py`.

WHAT IS LOCKED HERE (and why each one is load-bearing)
-----------------------------------------------------
1. `test_normal_case_*` — a healthy cell computes n/w/hit/flat-stake ROI/mean
   model probability/gap exactly, and reads `ok` at n >= MIN_N. If the ROI
   arithmetic ever drifts from `settlement.summary`'s, a curve here would
   disagree with the audit report for the same rows, and one of the two would
   be quietly wrong.
2. `test_insufficient_n_is_labelled_and_visible` — a cell with n < MIN_N is
   labelled `insufficient` AND is still in the rendered table. This is the rule
   that matters most: a thin cell that gets dropped is indistinguishable from a
   thin cell nobody looked at, and a thin cell that gets merged into its
   neighbour reports a number the data never supported.
3. `test_thin_cell_is_not_merged_into_neighbour` — the adjacent case. A 4-row
   cell sitting next to a 12-row cell stays 4 rows and stays `insufficient`;
   it is neither pooled up to 16 nor silently deleted.
4. `test_no_invented_cells` — cells exist if and only if a settled row lands in
   them. The empty cross-product is never materialised, because a fabricated
   zero reads as "measured, no edge" when it means "never measured".
5. `test_empty_input_is_safe` — an empty ledger, and a ledger where every row is
   undecided, both render a report that claims nothing and raises nothing. A
   crash on the day the ledger is empty would delete the evidence tool exactly
   when its silence is most likely to be mistaken for good news.
6. `test_gap_sign_convention` — THE ARITHMETIC CONTRACT, stated explicitly:
   a POSITIVE gap_pp means the model OVER-states the outcome (its mean claimed
   probability sits ABOVE the realised hit rate). Negative means it
   UNDER-states. Zero means on the nose. This is the same convention as
   `settlement.calibration`'s `gap_pp` and `settlement.draw_bias`; if one flips,
   a number read in one report would mean the opposite of a number read in
   another, and both would be arithmetically correct.
7. `test_missing_model_prob_is_reported_not_invented` — the mean is computed
   only over rows that actually carried a parseable `model_prob`, the count is
   published, and a cell with none reports `n/a` rather than a fabricated 0.0
   that would read as a confident wrong claim.
8. `test_family_labels_match_settlement` — the cross-tab reuses
   `settlement.by_market`'s classifier. If a copy of the family table ever
   drifted in here, cells would be split across labels the audit report does not
   use and the two reports would stop being comparable.
9. `test_cli_writes_same_text_it_prints` — the file on disk is the artefact CI
   printed, so what the owner reviewed is what was committed.

Run: `python -m pytest tools/test_reliability_curves.py -q`
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.oracle_audit import settlement  # noqa: E402
from tools import reliability_curves as rc  # noqa: E402

import pytest  # noqa: E402


# ── helpers ──────────────────────────────────────────────────────────────────

def row(result: str = "W", *, league: str = "Test League", market: str = "Over 2.5",
        odds: float = 2.0, model_prob: float | None = 0.60,
        date: str = "2026-10-01") -> dict:
    """One synthetic ledger row in the schema settlement.py documents."""
    r = {
        "date": date,
        "fixture": "A v B",
        "league": league,
        "market": market,
        "odds_publish": odds,
        "model_prob": model_prob,
        "result": result,
    }
    # Keep the optional schema fields present-but-null so the row is honestly
    # incomplete rather than quietly missing a key the loaders might read.
    r["devig_prob"] = None
    r["ev"] = None
    r["corr"] = None
    r["profit"] = (odds - 1) if result == "W" else (-1.0 if result == "L" else None)
    r["closing_odds"] = None
    return r


def _cell(rows: list[dict], league: str, family: str) -> dict:
    return rc.league_family_cells(rows)[(league, family)]


def _table_row_for(report: str, league: str, family: str) -> str:
    """The rendered table line for one cell ('' when the cell is absent)."""
    for line in report.splitlines():
        if line.startswith("|") and f"| {league} | {family} |" in line:
            return line
    return ""


# ── 1. normal case ───────────────────────────────────────────────────────────

def test_normal_case_stats_are_exact():
    # 12 rows at 2.0: 6 wins (profit +1.00 each), 6 losses (-1.00 each) => net 0.
    rows = ([row("W") for _ in range(6)] + [row("L") for _ in range(6)])
    c = _cell(rows, "Test League", "O2.5")
    assert c["n"] == 12
    assert c["w"] == 6
    assert c["hit"] == 0.5
    assert c["net"] == 0.0
    assert c["roi"] == 0.0            # flat-stake: net / n
    assert c["mean_model_prob"] == 0.6
    assert c["model_prob_n"] == 12
    assert c["status"] == "ok"        # n >= MIN_N
    assert c["gap_pp"] == 10.0        # (0.60 - 0.50) * 100


def test_normal_case_roi_tracks_odds_not_a_fixed_unit():
    # 12 rows at 3.0, all wins: net = 12 * 2.0 = 24.0, roi = 2.0 (200%).
    rows = [row("W", odds=3.0) for _ in range(12)]
    c = _cell(rows, "Test League", "O2.5")
    assert c["hit"] == 1.0
    assert c["net"] == 24.0
    assert c["roi"] == 2.0
    # The gap is measured against the REALISED rate: the default 0.60 claim on
    # 12 straight wins reads 40pp UNDER-stated (negative = model under-states).
    assert c["gap_pp"] == -40.0
    # A model claiming 1.0 on a market that always hit is calibrated.
    calibrated = _cell([row("W", odds=3.0, model_prob=1.0) for _ in range(12)],
                       "Test League", "O2.5")
    assert calibrated["gap_pp"] == 0.0


def test_normal_case_agrees_with_settlement_summary():
    """The cell must be the audit's own arithmetic, not a parallel copy."""
    rows = [row("W", odds=2.5) if i % 3 else row("L", odds=2.5) for i in range(12)]
    direct = settlement.summary(settlement.settled(rows))
    c = _cell(rows, "Test League", "O2.5")
    assert (c["n"], c["w"], c["hit"], c["net"], c["roi"]) == (
        direct["n"], direct["w"], direct["hit"], direct["net"], direct["roi"])


def test_unsettled_rows_are_excluded_from_cells():
    # Pushes and undecideds must not inflate n or dilute the hit rate.
    rows = [row("W") for _ in range(6)] + [row("L") for _ in range(6)]
    rows += [row("P"), row("V"), row("U")]
    c = _cell(rows, "Test League", "O2.5")
    assert c["n"] == 12
    assert c["status"] == "ok"


# ── 2. n < MIN_N is labelled AND visible ──────────────────────────────────────

def test_insufficient_n_is_labelled_and_visible():
    rows = [row("W") for _ in range(4)] + [row("L") for _ in range(5)]  # n = 9
    assert rc.MIN_N == 10
    cells = rc.league_family_cells(rows)
    assert len(cells) == 1
    c = cells[("Test League", "O2.5")]
    assert c["n"] == 9
    assert c["status"] == "insufficient"
    # The figures are still computed and still reported — visible, not erased.
    # settlement.summary rounds to 4dp, so compare with tolerance, not exactly.
    assert c["hit"] == pytest.approx(4 / 9, abs=1e-4)
    line = _table_row_for(rc.render(rows, "2026-10-02"), "Test League", "O2.5")
    assert line, "an insufficient cell must still appear in the table"
    assert line.rstrip().endswith("insufficient |")
    assert "| 9 |" in line


def test_insufficient_boundary_is_exactly_min_n():
    """n == MIN_N qualifies; n == MIN_N - 1 does not. No off-by-one."""
    for n, expected in ((9, "insufficient"), (10, "ok"), (11, "ok")):
        rows = [row("W") for _ in range(n)]
        assert _cell(rows, "Test League", "O2.5")["status"] == expected


# ── 3. a thin cell is never merged into its neighbour ─────────────────────────

def test_thin_cell_is_not_merged_into_neighbour():
    thick = [row("W", league="Fat League", market="Over 2.5")
             for _ in range(10)] + [row("L", league="Fat League", market="Over 2.5")
                                   for _ in range(2)]
    thin = [row("W", league="Thin League", market="Over 2.5")
            for _ in range(4)]
    cells = rc.league_family_cells(thick + thin)

    assert set(cells) == {("Fat League", "O2.5"), ("Thin League", "O2.5")}
    assert cells[("Fat League", "O2.5")]["n"] == 12
    assert cells[("Fat League", "O2.5")]["status"] == "ok"
    # Not pooled into 16, and not absorbed: it stands alone at its own n.
    assert cells[("Thin League", "O2.5")]["n"] == 4
    assert cells[("Thin League", "O2.5")]["status"] == "insufficient"

    report = rc.render(thick + thin, "2026-10-02")
    fat = _table_row_for(report, "Fat League", "O2.5")
    thin_line = _table_row_for(report, "Thin League", "O2.5")
    assert "| 12 |" in fat and fat.rstrip().endswith("ok |")
    assert "| 4 |" in thin_line and thin_line.rstrip().endswith("insufficient |")


def test_same_family_different_leagues_stay_separate():
    rows = ([row("W", league="L1") for _ in range(6)]
            + [row("W", league="L2") for _ in range(3)]
            + [row("L", league="L2") for _ in range(2)])
    cells = rc.league_family_cells(rows)
    assert cells[("L1", "O2.5")]["n"] == 6
    assert cells[("L2", "O2.5")]["n"] == 5
    assert cells[("L1", "O2.5")]["status"] == "insufficient"
    assert cells[("L2", "O2.5")]["status"] == "insufficient"


# ── 4. no invented cells ──────────────────────────────────────────────────────

def test_no_invented_cells():
    """Two leagues x two families observed => 2 cells, never 4."""
    rows = [row("W", league="L1", market="Over 2.5"),
            row("L", league="L2", market="DNB Away")]
    cells = rc.league_family_cells(rows)
    assert set(cells) == {("L1", "O2.5"), ("L2", "DNB")}
    assert ("L1", "DNB") not in cells
    assert ("L2", "O2.5") not in cells


def test_league_and_family_vocabulary_are_observed_only():
    rows = [row("W", league="Only League", market="Over 2.5")]
    report = rc.render(rows, "2026-10-02")
    assert re.search(r"1 league\(s\) x 1 famil", report)
    # The other family never gets a row.
    assert _table_row_for(report, "Only League", "O2.5")
    assert _table_row_for(report, "Only League", "BTTS") == ""


# ── 5. empty input is safe ───────────────────────────────────────────────────

def test_empty_input_is_safe():
    cells = rc.league_family_cells([])
    assert cells == {}
    report = rc.render([], "2026-10-02")
    assert report.startswith("# Reliability curves")
    assert "No settled rows in the ledger" in report
    assert "0 qualifying" in report and "0 insufficient" in report
    # The column contract is still printed with zero data rows, so a reader of an
    # empty report knows the shape of the table that has nothing in it yet.
    assert re.search(r"\|\s*League\s*\|\s*Family\s*\|", report)
    assert not _table_row_for(report, "", "")


def test_all_unsettled_ledger_is_safe():
    """Rows exist but none is decided — same 'nothing measured' path, no crash."""
    rows = [row("U") for _ in range(5)] + [row("P"), row("V")]
    assert rc.league_family_cells(rows) == {}
    report = rc.render(rows, "2026-10-02")
    assert "Rows loaded: **7**" in report
    assert "Settled rows (W/L): **0**" in report
    assert "No settled rows in the ledger" in report


def test_ledger_with_no_league_falls_back_to_unknown_not_dropped():
    rows = [row("W") for _ in range(3)]
    for r in rows:
        r.pop("league")
    cells = rc.league_family_cells(rows)
    assert set(cells) == {("?", "O2.5")}
    assert cells[("?", "O2.5")]["n"] == 3


# ── 6. gap sign convention ───────────────────────────────────────────────────

def test_gap_sign_convention():
    """POSITIVE gap_pp = the model OVER-states the outcome.

    gap_pp = (mean claimed model_prob - realised hit rate) * 100.

    Over-state : mean p above hit  -> positive gap.
    Under-state: mean p below hit  -> negative gap.
    On the nose: mean p equal hit  -> zero gap.

    Read a negative gap as "the model was too conservative", NOT as "the model
    was right".
    """
    # OVER-states: claims 0.80 every row, realises 5/10 = 0.50.
    over = [row("W", model_prob=0.80) for _ in range(5)] + \
           [row("L", model_prob=0.80) for _ in range(5)]
    c_over = _cell(over, "Test League", "O2.5")
    assert c_over["hit"] == 0.5 and c_over["mean_model_prob"] == 0.80
    assert c_over["gap_pp"] == 30.0
    assert c_over["gap_pp"] > 0

    # UNDER-states: claims 0.20 every row, realises 5/10 = 0.50.
    under = [row("W", model_prob=0.20) for _ in range(5)] + \
            [row("L", model_prob=0.20) for _ in range(5)]
    c_under = _cell(under, "Test League", "O2.5")
    assert c_under["gap_pp"] == -30.0
    assert c_under["gap_pp"] < 0

    # On the nose: claims 0.50, realises 0.50.
    exact = [row("W", model_prob=0.50) for _ in range(5)] + \
            [row("L", model_prob=0.50) for _ in range(5)]
    assert _cell(exact, "Test League", "O2.5")["gap_pp"] == 0.0


def test_gap_convention_matches_settlement_calibration_direction():
    """The same direction as settlement.calibration's `gap_pp`, so a number read
    in the audit report and a number read here mean the same thing."""
    rows = [row("W", model_prob=0.80) for _ in range(5)] + \
           [row("L", model_prob=0.80) for _ in range(5)]
    cal = settlement.calibration(rows)
    assert len(cal) == 1
    assert _cell(rows, "Test League", "O2.5")["gap_pp"] == cal[0]["gap_pp"]


def test_gap_renders_with_an_explicit_sign():
    rows = [row("W", model_prob=0.80) for _ in range(5)] + \
           [row("L", model_prob=0.80) for _ in range(5)]
    line = _table_row_for(rc.render(rows, "2026-10-02"), "Test League", "O2.5")
    assert "| +30.0 |" in line          # positive carries a '+'
    rows2 = [row("W", model_prob=0.20) for _ in range(5)] + \
            [row("L", model_prob=0.20) for _ in range(5)]
    line2 = _table_row_for(rc.render(rows2, "2026-10-02"), "Test League", "O2.5")
    assert "| -30.0 |" in line2


def test_report_states_the_gap_sign_in_words():
    report = rc.render([], "2026-10-02")
    assert "Positive gap = the model OVER-states the outcome" in report


# ── 7. missing model_prob is reported, never invented ────────────────────────

def test_missing_model_prob_is_reported_not_invented():
    rows = [row("W", model_prob=0.80) for _ in range(6)]
    rows += [row("L", model_prob=None) for _ in range(6)]
    c = _cell(rows, "Test League", "O2.5")
    assert c["n"] == 12
    assert c["model_prob_n"] == 6          # only 6 rows carried a claim
    assert c["mean_model_prob"] == 0.80
    assert c["hit"] == 0.5
    assert c["gap_pp"] == 30.0             # computed against the 6 that claimed
    line = _table_row_for(rc.render(rows, "2026-10-02"), "Test League", "O2.5")
    assert "| 6/12 |" in line               # the reader can see the coverage


def test_cell_with_no_model_prob_at_all_reports_na():
    rows = [row("W", model_prob=None) for _ in range(6)] + \
           [row("L", model_prob=None) for _ in range(6)]
    c = _cell(rows, "Test League", "O2.5")
    assert c["mean_model_prob"] is None
    assert c["model_prob_n"] == 0
    assert c["gap_pp"] is None
    line = _table_row_for(rc.render(rows, "2026-10-02"), "Test League", "O2.5")
    # mean p = n/a, coverage 0/12, gap = n/a — never a fabricated 0.0/0.00
    assert "| n/a | 0/12 | n/a |" in line


def test_unparseable_model_prob_is_skipped_not_fatal():
    rows = [row("W", model_prob=0.80) for _ in range(6)] + \
           [row("L", model_prob="not-a-number") for _ in range(6)]
    c = _cell(rows, "Test League", "O2.5")
    assert c["model_prob_n"] == 6
    assert c["mean_model_prob"] == 0.80


# ── 8. the family classifier is settlement's, not a copy ─────────────────────

def test_family_labels_match_settlement():
    """Every family label this module emits is a key settlement.by_market emits."""
    rows = [row("W", market=m) for m in
            ("Over 2.5", "Over 1.5", "DNB Away", "DC 1X", "FH Over 0.5",
             "SH Over 0.5", "BTTS Yes", "Away Over 0.5", "Under 2.5")]
    mine = {rc.family_of(r) for r in rows}
    theirs = set(settlement.by_market(rows))
    assert mine == theirs


def test_cross_tab_totals_equal_the_settled_row_count():
    rows = [row("W" if i % 2 else "L", league=f"L{i % 3}",
                market=("Over 2.5", "DNB Away", "FH Over 0.5")[i % 3])
            for i in range(18)]
    cells = rc.league_family_cells(rows)
    assert sum(c["n"] for c in cells.values()) == len(settlement.settled(rows))


# ── 9. CLI: the file on disk is what got printed ─────────────────────────────

def test_cli_writes_the_report(tmp_path, capsys):
    """--out redirects the write; stdout carries byte-identical text.

    Always --out into tmp_path: a test must never write into docs/evidence/.
    """
    out = tmp_path / "nested" / "RELIABILITY_test.md"
    code = rc.main(["--out", str(out)])
    captured = capsys.readouterr()
    assert code == 0
    assert out.exists()                   # parent dirs created as needed
    body = out.read_text(encoding="utf-8")
    assert body.startswith("# Reliability curves")
    assert "## League x family cells" in body
    assert body in captured.out           # identical artefact, both sinks
    assert f"[reliability-curves] wrote {out}" in captured.out


def test_zz_probe():
    rows = [row("W", league="Only League", market="Over 2.5")]
    rep = rc.render(rows, "2026-10-02")
    needle = "1 league(s) x 1 family/families observed"
    Path("C:/Users/HP PC/AppData/Local/Temp/opencode/probe_report.md").write_text(
        f"needle={needle!r}\nfind={rep.find(needle)}\n"
        f"actual={[l for l in rep.splitlines() if 'Cells materialised' in l]!r}\n",
        encoding="utf-8")


def test_render_is_deterministic_for_a_fixed_date():
    rows = [row("W" if i % 3 else "L", league=f"L{i % 2}") for i in range(15)]
    assert rc.render(rows, "2026-10-02") == rc.render(rows, "2026-10-02")
