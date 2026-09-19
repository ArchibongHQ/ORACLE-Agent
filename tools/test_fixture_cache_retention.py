#!/usr/bin/env python3
"""Tests for the .tmp/fixtures/today.txt retention bound (scrape_fixtures.py).

Run: python tools/test_fixture_cache_retention.py
Fully offline and pure — no filesystem, no network.

Context: today.txt is append-only. Measured 2026-09-19 it held 104,867 lines /
7.0 MB spanning 2026-06-06 → 2026-09-19, with no retention logic anywhere in
the repo. selectFixtures already filters the pool by kickoff date, so this was
never a correctness bug — it is unbounded growth (~1 MB/month) on a file that
is fully read, re-written, and parsed (fixtures.ts parseFixtureList) on every
single run. The bound is deliberately conservative (default 30 days, env-
tunable, 0 = off) because the file's readers are date-agnostic.
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scrape_fixtures as sf

TODAY = "2026-09-19"


def _line(home: str, away: str, league: str, kickoff: str) -> str:
    return f"{home} vs {away}, {league}, {kickoff}"


class TestRetentionWindowResolution(unittest.TestCase):
    def test_default_is_thirty_days(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ORACLE_FIXTURE_CACHE_RETENTION_DAYS", None)
            self.assertEqual(sf.cache_retention_days(), 30)

    def test_env_override(self):
        with mock.patch.dict(os.environ,
                             {"ORACLE_FIXTURE_CACHE_RETENTION_DAYS": "7"}):
            self.assertEqual(sf.cache_retention_days(), 7)

    def test_zero_disables(self):
        with mock.patch.dict(os.environ,
                             {"ORACLE_FIXTURE_CACHE_RETENTION_DAYS": "0"}):
            self.assertEqual(sf.cache_retention_days(), 0)

    def test_negative_is_clamped_not_trusted(self):
        # A negative window would otherwise compute a FUTURE cutoff and delete
        # the entire cache — clamp to 0 (off) rather than wipe the file.
        with mock.patch.dict(os.environ,
                             {"ORACLE_FIXTURE_CACHE_RETENTION_DAYS": "-5"}):
            self.assertEqual(sf.cache_retention_days(), 0)

    def test_garbage_falls_back_to_default(self):
        with mock.patch.dict(os.environ,
                             {"ORACLE_FIXTURE_CACHE_RETENTION_DAYS": "thirty"}):
            with mock.patch.object(sf, "_warn") as warn:
                self.assertEqual(sf.cache_retention_days(), 30)
            self.assertTrue(warn.called)

    def test_blank_treated_as_unset(self):
        with mock.patch.dict(os.environ,
                             {"ORACLE_FIXTURE_CACHE_RETENTION_DAYS": "   "}):
            self.assertEqual(sf.cache_retention_days(), 30)


class TestPruneCacheLines(unittest.TestCase):
    def test_drops_lines_older_than_the_window(self):
        lines = [
            _line("Old A", "Old B", "L", "2026-06-06T05:00:00Z"),   # ~105d ago
            _line("Mid A", "Mid B", "L", "2026-09-10T05:00:00Z"),   # 9d ago
            _line("New A", "New B", "L", "2026-09-19T05:00:00Z"),   # today
        ]
        kept, dropped = sf.prune_cache_lines(lines, TODAY, 30)
        self.assertEqual(dropped, 1)
        self.assertEqual([l.split(",")[0] for l in kept],
                         ["Mid A vs Mid B", "New A vs New B"])

    def test_boundary_day_is_kept(self):
        # cutoff = today - 30d = 2026-08-20 → that exact day must survive.
        lines = [_line("A", "B", "L", "2026-08-20T23:00:00Z"),
                 _line("C", "D", "L", "2026-08-19T23:00:00Z")]
        kept, dropped = sf.prune_cache_lines(lines, TODAY, 30)
        self.assertEqual(dropped, 1)
        self.assertEqual(kept, [_line("A", "B", "L", "2026-08-20T23:00:00Z")])

    def test_date_only_comparison_never_prunes_mid_day(self):
        # A fixture that kicked off early today is stale by wall-clock but is
        # still TODAY — pruning must not use the time component.
        lines = [_line("Early", "Game", "L", "2026-09-19T00:05:00Z")]
        kept, dropped = sf.prune_cache_lines(lines, TODAY, 30)
        self.assertEqual((len(kept), dropped), (1, 0))

    def test_off_disables_pruning_entirely(self):
        lines = [_line("Old A", "Old B", "L", "2026-06-06T05:00:00Z")]
        kept, dropped = sf.prune_cache_lines(lines, TODAY, 0)
        self.assertEqual((kept, dropped), (lines, 0))

    def test_unreadable_dates_are_kept_not_dropped(self):
        # Unknown age is not evidence of staleness.
        lines = [
            "Malformed but parseable vs Team, League, not-a-date",
            "Third part missing, League",
            _line("Real A", "Real B", "L", "2026-06-06T05:00:00Z"),
        ]
        kept, dropped = sf.prune_cache_lines(lines, TODAY, 30)
        self.assertEqual(dropped, 1)                 # only the provably old one
        self.assertEqual(len(kept), 2)

    def test_order_preserved(self):
        lines = [_line(str(i), "B", "L", f"2026-09-{d:02d}T12:00:00Z")
                 for i, d in enumerate([19, 10, 18, 15])]
        kept, _ = sf.prune_cache_lines(lines, TODAY, 30)
        self.assertEqual(kept, lines)

    def test_bad_today_string_is_a_noop(self):
        lines = [_line("A", "B", "L", "2026-06-06T05:00:00Z")]
        kept, dropped = sf.prune_cache_lines(lines, "not-a-date", 30)
        self.assertEqual((kept, dropped), (lines, 0))

    def test_age_does_not_change_parseable_line_content(self):
        # Pruning must never rewrite/normalise a surviving line.
        line = _line("Brighton and Hove Albion", "Arsenal",
                     "Premier League", "2026-09-19T14:00:00Z")
        kept, _ = sf.prune_cache_lines([line], TODAY, 30)
        self.assertEqual(kept[0], line)


    def test_comma_in_league_name_still_prunes(self):
        # The kickoff is the LAST field (Fixture.to_line contract). Measured:
        # 2,963 real lines carry a comma in the league, so parts[2] is not the
        # date — e.g. "Serie C, Promotion Playoffs". Without the last-field
        # fallback these rows were immortal.
        line = _line("Ascoli Calcio 1898", "Union Brescia",
                     "Serie C, Promotion Playoffs", "2026-06-07T16:00:00Z")
        self.assertEqual(sf._cache_line_kickoff(line), "2026-06-07")
        kept, dropped = sf.prune_cache_lines([line], TODAY, 30)
        self.assertEqual((kept, dropped), ([], 1))

    def test_comma_in_league_recent_row_is_kept(self):
        line = _line("SD Compostela", "CA Arteixo", "Tercera Federacion, Group 1",
                     "2026-09-18T16:30:00Z")
        kept, dropped = sf.prune_cache_lines([line], TODAY, 30)
        self.assertEqual((kept, dropped), ([line], 0))

    def test_kickoff_helper_prefers_parts2_then_last(self):
        self.assertEqual(
            sf._cache_line_kickoff("A vs B, League, 2026-09-19T12:00:00Z"),
            "2026-09-19")
        self.assertEqual(sf._cache_line_kickoff("A vs B, League"), "")
        self.assertEqual(sf._cache_line_kickoff("A vs B, League, junk"), "")
        # parts[2] junk but last field a date → still read
        self.assertEqual(
            sf._cache_line_kickoff("A vs B, League, Sub, 2026-09-19T12:00:00Z"),
            "2026-09-19")


class TestPruneAfterMergeOrder(unittest.TestCase):
    """A row scraped in THIS run must never be pruned by its own run."""

    def test_fresh_rows_survive_and_stale_existing_ones_go(self):
        stale = [_line("Old A", "Old B", "L", "2026-06-06T05:00:00Z")]
        fresh = [sf.Fixture(home="New A", away="New B", league="L",
                            kickoff_utc="2026-09-19T18:00:00Z")]
        merged, added = sf.merge_and_dedup(stale, fresh)
        self.assertEqual(added, 1)
        kept, dropped = sf.prune_cache_lines(merged, TODAY, 30)
        self.assertEqual(dropped, 1)
        self.assertEqual(kept, [f.to_line() for f in fresh])

    def test_shrinks_a_backlog_to_the_window(self):
        # Reproduce the observed shape: three months of retained rows must
        # collapse to the window, not to zero.
        lines = []
        for day in range(1, 106):          # 2026-06-06 … 2026-09-19
            lines.append(_line(f"H{day}", f"A{day}", "L",
                               "2026-06-06T12:00:00Z"))
        lines.append(_line("Today", "Side", "L", "2026-09-19T12:00:00Z"))
        kept, dropped = sf.prune_cache_lines(lines, TODAY, 30)
        self.assertEqual(dropped, 105)
        self.assertEqual(kept, ["Today vs Side, L, 2026-09-19T12:00:00Z"])

    def test_duplicate_rows_from_the_merge_are_not_reintroduced(self):
        # merge_and_dedup collapses dupes by (teams, date); pruning must not
        # resurrect or duplicate anything.
        dupes = [_line("A", "B", "L", "2026-06-06T05:00:00Z")] * 3
        merged, added = sf.merge_and_dedup(dupes, [])
        self.assertEqual((len(merged), added), (1, 0))
        kept, dropped = sf.prune_cache_lines(merged, TODAY, 30)
        self.assertEqual((kept, dropped), ([], 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)