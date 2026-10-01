"""Tests for compute_league_comparison_averages.py — lake-computed league-wide
BTTS%/Over2.5%/cards/corners comparison averages (10-category SportyBet
data-coverage audit, final open item)."""

from __future__ import annotations

import csv
from pathlib import Path

import compute_league_comparison_averages as clca
import pytest


def _write_csv(path: Path, rows: list[dict[str, str]], div: str = "E0") -> None:
    """Write a minimal football-data.co.uk-shaped CSV (BOM header) with goals
    (FTHG/FTAG), cards (HY/AY/HR/AR) and corners (HC/AC) columns. Each row dict
    may omit any column (simulating a thin/older season) — omitted values are
    written blank so the tolerant per-metric skip can be exercised."""
    cols = ["Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "HC", "AC", "HY", "AY", "HR", "AR"]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(cols)
        for row in rows:
            writer.writerow(
                [
                    div,
                    "01/01/2025",
                    "H",
                    "A",
                    row.get("fthg", ""),
                    row.get("ftag", ""),
                    row.get("hc", ""),
                    row.get("ac", ""),
                    row.get("hy", ""),
                    row.get("ay", ""),
                    row.get("hr", "0"),
                    row.get("ar", "0"),
                ]
            )


def test_read_season_extra_btts_and_over25(tmp_path: Path) -> None:
    p = tmp_path / "2425_E0.csv"
    _write_csv(
        p,
        [
            {"fthg": "2", "ftag": "1"},  # BTTS yes, total 3 -> over2.5
            {"fthg": "1", "ftag": "0"},  # BTTS no, total 1 -> not over2.5
            {"fthg": "0", "ftag": "0"},  # BTTS no, total 0 -> not over2.5
        ],
    )
    stats = clca._read_season_extra(p)
    assert stats["btts"] == (1.0, 3)
    assert stats["over25"] == (1.0, 3)


def test_read_season_extra_cards_and_corners(tmp_path: Path) -> None:
    p = tmp_path / "2425_E0.csv"
    _write_csv(
        p,
        [
            {"fthg": "1", "ftag": "1", "hy": "2", "ay": "3", "hc": "6", "ac": "4"},
            {"fthg": "2", "ftag": "0", "hy": "1", "ay": "1", "hr": "1", "hc": "5", "ac": "5"},
        ],
    )
    stats = clca._read_season_extra(p)
    assert stats["cards"] == (2 + 3 + 1 + 1 + 1, 2)  # row2 HR=1 counted
    assert stats["corners"] == (10.0 + 10.0, 2)


def test_read_season_extra_tolerant_skip_per_metric(tmp_path: Path) -> None:
    # Row 2 has valid goals but blank corners columns — BTTS/O2.5/cards still
    # count it, corners sits it out (per-metric tolerant skip, not a whole-row drop).
    p = tmp_path / "2425_E0.csv"
    _write_csv(
        p,
        [
            {"fthg": "1", "ftag": "1", "hy": "1", "ay": "1", "hc": "5", "ac": "5"},
            {"fthg": "2", "ftag": "0", "hy": "0", "ay": "0"},  # no HC/AC
        ],
    )
    stats = clca._read_season_extra(p)
    assert stats["btts"] == (1.0, 2)
    assert stats["over25"] == (0.0, 2)
    assert stats["cards"] == (2.0, 2)
    assert stats["corners"] == (10.0, 1)  # only row 1 counted


def test_read_season_extra_skips_blank_goals_rows(tmp_path: Path) -> None:
    p = tmp_path / "2425_E0.csv"
    _write_csv(p, [{"fthg": "1", "ftag": "1"}, {"fthg": "", "ftag": ""}, {"fthg": "x", "ftag": "1"}])
    stats = clca._read_season_extra(p)
    assert stats["btts"] == (1.0, 1)
    assert stats["over25"] == (0.0, 1)


def test_compute_comparison_averages_reuses_goals_from_league_baselines(tmp_path: Path) -> None:
    _write_csv(tmp_path / "2425_E0.csv", [{"fthg": "2", "ftag": "1"}] * 3)
    by_name, _detail, seasons = clca.compute_comparison_averages(tmp_path, seasons=5)
    import compute_league_baselines as clb

    goals_by_name, _hfa, _d, _s = clb.compute_baselines(tmp_path, seasons=5)
    assert by_name["Premier League"]["goalsPerGame"] == goals_by_name["Premier League"]
    assert seasons == ["2425"]


def test_compute_comparison_averages_btts_and_over25(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "2425_E0.csv",
        [
            {"fthg": "2", "ftag": "1"},  # btts, over2.5
            {"fthg": "0", "ftag": "0"},  # not btts, not over2.5
        ],
    )
    by_name, _detail, _seasons = clca.compute_comparison_averages(tmp_path, seasons=5)
    assert by_name["Premier League"]["bttsPct"] == pytest.approx(0.5)
    assert by_name["Premier League"]["over25Pct"] == pytest.approx(0.5)


def test_compute_comparison_averages_recency_weighting(tmp_path: Path) -> None:
    # Older season: 0% BTTS. Newer season: 100% BTTS. Linear recency weights
    # [1 (old), 2 (new)] -> weighted mean = (0*1 + 1*2) / 3 = 0.667.
    _write_csv(tmp_path / "2324_E0.csv", [{"fthg": "1", "ftag": "0"}, {"fthg": "2", "ftag": "0"}])
    _write_csv(tmp_path / "2425_E0.csv", [{"fthg": "1", "ftag": "1"}, {"fthg": "2", "ftag": "3"}])
    by_name, _detail, seasons = clca.compute_comparison_averages(tmp_path, seasons=5)
    assert by_name["Premier League"]["bttsPct"] == round(2 / 3, 3)
    assert seasons == ["2324", "2425"]


def test_compute_comparison_averages_missing_corners_season_falls_back(tmp_path: Path) -> None:
    # One season has corners data, one doesn't -> cornersPerGame computed only
    # from the season(s) that have it, cardsPerGame/goals/btts unaffected.
    _write_csv(
        tmp_path / "2324_E0.csv",
        [{"fthg": "1", "ftag": "1", "hy": "1", "ay": "1"}],  # no HC/AC
    )
    _write_csv(
        tmp_path / "2425_E0.csv",
        [{"fthg": "1", "ftag": "1", "hy": "1", "ay": "1", "hc": "6", "ac": "4"}],
    )
    by_name, _detail, _seasons = clca.compute_comparison_averages(tmp_path, seasons=5)
    entry = by_name["Premier League"]
    assert entry["cornersPerGame"] == pytest.approx(10.0)
    assert "cardsPerGame" in entry
    assert "goalsPerGame" in entry


def test_compute_comparison_averages_no_usable_metric_omitted(tmp_path: Path) -> None:
    # A CSV with only goals columns (no HY/AY/HC/AC at all) -> cards/corners
    # keys absent from the entry rather than a fabricated 0.
    p = tmp_path / "2425_E0.csv"
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"])
        writer.writerow(["E0", "01/01/2025", "H", "A", "1", "1"])
    by_name, _detail, _seasons = clca.compute_comparison_averages(p.parent, seasons=5)
    entry = by_name["Premier League"]
    assert "cardsPerGame" not in entry
    assert "cornersPerGame" not in entry
    assert "bttsPct" in entry


def test_compute_comparison_averages_unknown_fdco_ignored(tmp_path: Path) -> None:
    _write_csv(tmp_path / "2425_E0.csv", [{"fthg": "1", "ftag": "1"}])
    _write_csv(tmp_path / "2425_XX9.csv", [{"fthg": "5", "ftag": "5"}], div="XX9")
    by_name, _detail, _seasons = clca.compute_comparison_averages(tmp_path, seasons=5)
    assert set(by_name.keys()) == {"Premier League"}


def test_compute_comparison_averages_missing_dir_returns_empty(tmp_path: Path) -> None:
    by_name, detail, seasons = clca.compute_comparison_averages(tmp_path / "nope", seasons=5)
    assert by_name == {} and detail == {} and seasons == []


def test_compute_comparison_averages_seasons_window_caps_to_most_recent(tmp_path: Path) -> None:
    _write_csv(tmp_path / "2223_E0.csv", [{"fthg": "0", "ftag": "0"}])
    _write_csv(tmp_path / "2324_E0.csv", [{"fthg": "1", "ftag": "1"}])
    _write_csv(tmp_path / "2425_E0.csv", [{"fthg": "3", "ftag": "3"}])
    _by_name, detail, seasons = clca.compute_comparison_averages(tmp_path, seasons=2)
    assert seasons == ["2324", "2425"]
    assert "2223" not in detail["Premier League"]
