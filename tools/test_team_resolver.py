"""[2026-09-23 Q1] FotMob id-join — alias-aware resolver tests (OFFLINE).

The tiered resolver (32021ba) fixed id RESOLUTION from FotMob's matches and
league payloads, but the join from an ORACLE team name into that id map was a
bare `_norm_name` lookup — a display-name difference across sources
("Man United" vs "Manchester United") missed the map and the team silently
dropped out of `fotmob teams_matched:N/M`. enrich_news also called the batch
WITHOUT `date`/`team_leagues`, leaving tier-1 pinned to today and tier-2 dead
from the news path.

These tests pin the alias-aware join, the enrichment wiring, and the Q1
acceptance criterion (a fixture whose display names differ across sources
still yields a match). No network, no Playwright."""
import re
from pathlib import Path

import pytest

try:
    from fetch_fotmob import _canonical, _norm_name, resolve_team_ids
except ImportError:  # repo root on sys.path instead of tools/
    from tools.fetch_fotmob import _canonical, _norm_name, resolve_team_ids

ROOT = Path(__file__).resolve().parent.parent


class TestCanonical:
    def test_alias_pair_collapses_to_one_key(self):
        # The exact cross-source miss class from the B1 unmatched names.
        assert _canonical("Man United") == _canonical("Manchester United")
        assert _canonical("Wolves") == _canonical("Wolverhampton Wanderers")

    def test_accent_fold_then_alias(self):
        assert _canonical("Atlético Mineiro") == _canonical("Atletico Mineiro")

    def test_idempotent(self):
        k = _canonical("Nott'm Forest")
        assert _canonical(k) == k


class TestResolveTeamIds:
    def test_alias_variant_still_resolves_id(self):
        # FotMob payload says "Manchester United"; the slate says "Man United".
        id_map = {"manchester united": 9987}
        got = resolve_team_ids(["Man United"], id_map)
        assert got["Man United"] == 9987

    def test_exact_key_unchanged_fast_path(self):
        id_map = {"arsenal": 8455}
        assert resolve_team_ids(["Arsenal"], id_map)["Arsenal"] == 8455

    def test_exact_key_wins_over_alias_index(self):
        # Direct _norm_name hits take precedence — behaviour for consistent
        # names must not change.
        id_map = {"man united": 11, "manchester united": 22}
        assert resolve_team_ids(["Manchester United"], id_map)["Manchester United"] == 22
        assert resolve_team_ids(["Man United"], id_map)["Man United"] == 11

    def test_miss_returns_none_never_a_guess(self):
        assert resolve_team_ids(["FC Nowhere"], {"arsenal": 8455})["FC Nowhere"] is None
        assert resolve_team_ids(["Arsenal"], {})["Arsenal"] is None

    def test_differing_display_names_still_yield_matches(self):
        # Q1 acceptance: fixture whose display names differ across sources
        # still yields teams_matched >= 1.
        fotmob_side = {"manchester united": 9987, "arsenal": 8455}
        oracle_slate = ["Man United", "Arsenal"]
        got = resolve_team_ids(oracle_slate, fotmob_side)
        assert sum(1 for v in got.values() if v) >= 1
        assert all(v is not None for v in got.values())  # both, here

    def test_collision_first_wins_deterministic(self):
        # Two payload keys collapsing to one canonical key: first insertion
        # wins, stable across calls.
        id_map = {"wolverhampton wanderers": 2, "wolves": 1}
        first = resolve_team_ids(["Wolves"], id_map)["Wolves"]
        second = resolve_team_ids(["Wolves"], id_map)["Wolves"]
        assert first == second  # direct key still exact-hits: 1
        assert first == 1


class TestEnrichWiring:
    """Source-conformance (ste100 pattern): the enrichment call site must pass
    date + team_leagues into the FotMob batch — the plumbing Q1 exists to fix.
    Functional coverage of resolve_team_ids is above; the browser batch itself
    cannot run offline."""

    @classmethod
    def setup_class(cls):
        cls.src = (ROOT / "tools" / "enrich_news.py").read_text(encoding="utf-8")

    def test_batch_receives_date_and_team_leagues(self):
        assert re.search(
            r"fetch_fotmob_batch\(\s*team_names,\s*date=date_str,\s*team_leagues=",
            self.src,
        ), "fetch_fotmob_batch must receive date + team_leagues (tier-1 pin / tier-2 fuel)"

    def test_call_site_builds_team_leagues(self):
        assert "team_leagues = {name: league for name, league, _mc in teams if league}" in self.src
        assert "_run_browser_bounded(team_names, date_str, quiet, team_leagues)" in self.src

    def test_helper_is_used_for_both_tiers(self):
        fm = (ROOT / "tools" / "fetch_fotmob.py").read_text(encoding="utf-8")
        assert fm.count("resolve_team_ids(") >= 2, (
            "tier-1 AND tier-2 id fills must both go through resolve_team_ids"
        )
