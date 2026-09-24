"""Tests for the Q4/B5 xG-funnel slice (tools/xg_funnel.py + its wiring).

Three defect classes are pinned here, each with a real-data regression corpus
committed under tools/testdata/xg_funnel/ (captured 2026-09-24 — see the `_note`
in each file for provenance):

1. **Tier-artifact destruction** — a 0-match fetch run used to overwrite the
   tier JSON with `{}`, so one bad pass wiped every prior team prior and the
   merged table regressed (live log: 181 fotmob records -> fotmob-added=0).
2. **Silent cwd degradation** — the five data tables scrape_fixtures.py
   enriches from were bare relative paths, so any cwd other than the repo root
   silently produced a card with NO xG / availability / injuries / referee
   (measured: 214 table teams from the repo root vs 0 from tools/).
3. **Single-fold lookup** — the xG table is legacy-fold-keyed while the
   canonical fold differs on real names in BOTH directions, so only the union
   resolves everything (`Getafe CF` -> legacy `getafe`; `Saarbrücken` ->
   canonical `saarbrucken`).

Plus the coverage telemetry the PR-24 gate waits on. No network, no browser, no
subprocess: the fetchers are checked at source level (the same conformance-guard
pattern used for R3's call-site forwarding), everything else is pure functions
over the frozen corpus.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

try:
    import xg_funnel as xf
except ImportError:  # repo root on sys.path instead of tools/
    from tools import xg_funnel as xf

try:
    import scrape_fixtures as sf
except ImportError:  # repo root on sys.path instead of tools/
    from tools import scrape_fixtures as sf

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
CORPUS = TOOLS_DIR / "testdata" / "xg_funnel"

#: The single fold that keyed every xG table written before this slice.
legacy_fold = sf.normalise


def _load_corpus(name: str):
    return json.loads((CORPUS / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def card() -> list[dict]:
    return _load_corpus("card_2026-09-23.json")["events"]


@pytest.fixture(scope="module")
def table() -> dict:
    return _load_corpus("table_2026-09-23.json")


# ── Lookup-key widening ──────────────────────────────────────────────────────

class TestLookupWidening:
    def test_union_is_canonical_first_then_legacy(self):
        assert xf.xg_lookup_keys("Getafe CF") == ("getafe cf", "getafe")

    def test_blank_and_non_string_names_yield_no_keys(self):
        assert xf.xg_lookup_keys("") == ()
        assert xf.xg_lookup_keys("   ") == ()
        assert xf.xg_lookup_keys(None) == ()  # type: ignore[arg-type]
        assert xf.xg_lookup_keys(12) == ()  # type: ignore[arg-type]

    def test_legacy_keyed_record_is_reachable_only_via_the_union(self, table):
        """`Getafe CF` must resolve. The canonical fold gives `getafe cf`, which
        is NOT a key in the live table — dropping the legacy candidate would
        lose a team the table covers (and did: switching folds outright
        regressed the live card from 7 covered teams to 2)."""
        found = xf.find_record(table, "Getafe CF")
        assert found is not None
        assert found[0] == "getafe"
        assert xf._canonical_key("Getafe CF") == "getafe cf"

    def test_canonical_keyed_record_is_reachable_only_via_the_union(self, table):
        """`Saarbrücken` must resolve against a table keyed `saarbrucken` — the
        legacy fold deletes the umlaut to `saarbrcken` and would miss it (the
        exact B1/B2 defect class Q2 fixed for the news join)."""
        found = xf.find_record(table, "Saarbrücken")
        assert found is not None
        assert found[0] == "saarbrucken"
        assert legacy_fold("Saarbrücken") == "saarbrcken"

    def test_union_never_loses_a_legacy_hit_on_the_frozen_card(self, card, table):
        """Property over real data: every card team the legacy fold finds is
        still found (widening is a superset, never a swap)."""
        lost = []
        for event in card:
            for side in ("home", "away"):
                team = event[side]
                if legacy_fold(team) in table and xf.find_record(table, team) is None:
                    lost.append(team)
        assert lost == []

    def test_malformed_table_and_rows_never_raise(self):
        assert xf.find_record(None, "Arsenal") is None  # type: ignore[arg-type]
        assert xf.find_record({"arsenal": "not-a-mapping"}, "Arsenal") is None
        assert xf.find_record({}, "Arsenal") is None


# ── Frozen-card coverage (the review's "xG null" regression pin) ─────────────

class TestFrozenCardCoverage:
    def test_coverage_math_matches_the_measured_live_shape(self, card, table):
        coverage = xf.compute_slate_coverage(card, table)
        assert coverage["total"] == 22
        assert coverage["covered"] == 1
        assert coverage["oneSide"] == 4
        assert coverage["bySrc"] == {"understat": 1}
        assert coverage["venueBoth"] == 1
        assert coverage["slateTeams"] == 44
        assert coverage["teamsInTable"] == 6
        assert coverage["missingCount"] == 38

    def test_covered_fixture_is_the_real_one(self, card, table):
        """The one covered fixture is Real Madrid v Getafe CF — the same single
        fixture the live 2026-09-23 card covered, resolved through the union
        (Getafe CF lives under the `getafe` legacy key)."""
        covered = [
            f"{e['home']} v {e['away']}"
            for e in card
            if sf._xg_for(table, e["home"], venue="home")
            and sf._xg_for(table, e["away"], venue="away")
        ]
        assert covered == ["Real Madrid v Getafe CF"]

    def test_venue_split_is_counted_separately_from_coverage(self, card, table):
        """venueBoth mirrors the `venueSplitUsed` gate in oracleBetMarketSlate.ts
        (both sides venueN > 0), which is not the same as 'covered'."""
        coverage = xf.compute_slate_coverage(card, table)
        assert coverage["venueBoth"] == 1
        assert coverage["venueOne"] == 3

    def test_mixed_and_unknown_src_branches(self):
        """Synthetic branch cases (the frozen card only carries understat): the
        counter must mirror computeXgCoverage's src rules exactly."""
        events = [
            {
                "home": "A",
                "away": "B",
                "xg": {
                    "home": {"xgf": 1.0, "src": "understat"},
                    "away": {"xgf": 1.1, "src": "fotmob"},
                },
            },
            {"home": "C", "away": "D", "xg": {"home": {"xgf": 1.0}, "away": {"xgf": 1.1}}},
            {
                "home": "E",
                "away": "F",
                "xg": {
                    "home": {"xgf": 1.0, "src": "fotmob"},
                    "away": {"xgf": 1.1, "src": "fotmob"},
                },
            },
        ]
        assert xf.compute_slate_coverage(events)["bySrc"] == {
            "mixed": 1,
            "unknown": 1,
            "fotmob": 1,
        }

    def test_ts_shaped_detail_blocks_are_accepted(self):
        """selectFixtures.parseSidecarEvent exposes the block as
        detail.stats.xg — the same measurement must work on both shapes."""
        events = [
            {
                "home": "A",
                "away": "B",
                "detail": {"stats": {"xg": {"home": {"xgf": 1.2}, "away": {"xgf": 0.9}}}},
            }
        ]
        assert xf.compute_slate_coverage(events)["covered"] == 1

    def test_one_sided_and_junk_events_never_raise(self):
        junk = [
            None,
            {},
            "nope",
            {"home": 7, "away": None},
            {"home": "A", "away": "B", "xg": "not-a-mapping"},
            {"home": "A", "away": "B", "xg": {"home": "nope", "away": None}},
        ]
        coverage = xf.compute_slate_coverage(junk, None)  # type: ignore[arg-type]
        assert coverage["covered"] == 0
        assert coverage["total"] == len(junk)
        assert xf.compute_slate_coverage(None)["total"] == 0  # type: ignore[arg-type]



# ── Tier-artifact preservation (the destructive-overwrite fix) ───────────────

class TestTierPreservation:
    def _seed(self, tmp_path, name="fotmob_xg.json") -> Path:
        path = tmp_path / name
        path.write_text(
            (CORPUS / "tier_prior_fotmob.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        return path

    def test_zero_match_run_preserves_the_tier(self, tmp_path):
        """The exact live failure: `0/180 teams matched` must NOT wipe the file.
        Before this slice the fetchers wrote unconditionally, so one bad run
        replaced 181 records with `{}` and the next build reported
        fotmob-added=0."""
        path = self._seed(tmp_path)
        before = json.loads(path.read_text(encoding="utf-8"))
        # The _provenance key is corpus metadata, not a team record — the
        # writer treats it as a non-mapping row and never propagates it.
        assert {k for k in before if not k.startswith("_")} == {
            "accrington stanley",
            "barnsley",
            "bradford city",
            "bromley",
        }

        stats = xf.write_tier_table(path, {}, label="fetch-fotmob-xg")
        after = json.loads(path.read_text(encoding="utf-8"))

        assert stats["written"] is True
        assert stats["fresh"] == 0
        assert stats["kept"] == 4
        assert stats["added"] == 0
        assert stats["newly_empty"] is False
        # Provenance metadata is informational, not knowledge — one bad run
        # must preserve every team row, not the corpus comment.
        assert {k for k in after if not k.startswith("_")} == {
            k for k in before if not k.startswith("_")
        }
        assert after == {k: v for k, v in before.items() if not k.startswith("_")}

    def test_partial_run_merges_and_fresh_wins_on_overlap(self, tmp_path):
        path = self._seed(tmp_path)
        fresh = _load_corpus("tier_fresh_partial.json")
        stats = xf.write_tier_table(path, fresh, label="fetch-fotmob-xg")
        merged = json.loads(path.read_text(encoding="utf-8"))

        assert stats["fresh"] == 2
        assert stats["added"] == 1  # acv assen is new
        assert stats["kept"] == 3  # accrington/bradford/bromley survive
        assert stats["replaced"] == 1  # barnsley is this run's observation
        assert merged["barnsley"]["xgf"] == fresh["barnsley"]["xgf"]
        assert merged["bradford city"] == json.loads(
            (CORPUS / "tier_prior_fotmob.json").read_text(encoding="utf-8")
        )["bradford city"]
        assert len(merged) == 5

    def test_no_preserve_is_the_explicit_destructive_escape_hatch(self, tmp_path):
        path = self._seed(tmp_path)
        stats = xf.write_tier_table(
            path, {"only-team": {"xgf": 1.0}}, preserve=False, label="tier"
        )
        assert json.loads(path.read_text(encoding="utf-8")) == {"only-team": {"xgf": 1.0}}
        assert stats["preserved"] is False
        assert stats["kept"] == 0

    def test_no_preserve_on_a_zero_match_run_reports_newly_empty(self, tmp_path):
        """The escape hatch is deliberately still destructive — but it says so."""
        path = self._seed(tmp_path)
        stats = xf.write_tier_table(path, {}, preserve=False, label="tier")
        assert json.loads(path.read_text(encoding="utf-8")) == {}
        assert stats["newly_empty"] is True

    def test_absent_and_corrupt_prior_are_not_errors(self, tmp_path):
        absent = tmp_path / "nope.json"
        stats = xf.write_tier_table(absent, {"a": {"xgf": 1.0}}, label="tier")
        assert stats["written"] is True
        assert stats["prior"] == 0
        assert json.loads(absent.read_text(encoding="utf-8")) == {"a": {"xgf": 1.0}}

        corrupt = tmp_path / "corrupt.json"
        corrupt.write_text("{not json", encoding="utf-8")
        stats = xf.write_tier_table(corrupt, {"b": {"xgf": 2.0}}, label="tier")
        assert stats["written"] is True
        assert stats["prior"] == 0
        assert json.loads(corrupt.read_text(encoding="utf-8")) == {"b": {"xgf": 2.0}}

    def test_non_mapping_rows_are_dropped_never_propagated(self):
        merged = xf.merge_tier_table(
            {"good": {"xgf": 1.0}, "bad": "nope"}, {"also-bad": 3, "good2": {"xgf": 2.0}}
        )
        assert merged["table"] == {"good": {"xgf": 1.0}, "good2": {"xgf": 2.0}}
        assert merged["prior"] == 1
        assert merged["fresh"] == 1

    def test_write_failure_is_reported_not_raised(self, tmp_path):
        """Best-effort contract: an unwritable target must leave the caller
        running (a directory can never be replaced by a file write)."""
        target = tmp_path / "as-a-directory"
        target.mkdir()
        stats = xf.write_tier_table(target, {"a": {"xgf": 1.0}}, label="tier")
        assert stats["written"] is False
        assert stats["error"]

    def test_format_tier_write_surfaces_the_counts(self):
        note = xf.format_tier_write(
            {"label": "fetch-fotmob-xg", "written": True, "fresh": 2, "added": 1,
             "kept": 3, "replaced": 1, "total": 5, "preserved": True}
        )
        assert "fetch-fotmob-xg" in note
        assert "fresh=2" in note and "added=1" in note and "kept=3" in note
        assert "preserve off" not in note



# ── Fetcher conformance (source-level, mirrors the R3 call-site guard) ───────

class TestFetcherConformance:
    """Both tier fetchers must write through xg_funnel.write_tier_table.

    Source-level rather than behavioural: importing the fetchers pulls Playwright
    and scrape_google_ai, and their write path is only reachable through a live
    browser run — so the same conformance-guard approach R3 used for its
    call-site forwarding is used here. It pins the one thing that regressed: the
    destructive unconditional write.
    """

    @pytest.mark.parametrize("filename", ["fetch_fotmob_xg.py", "fetch_xg_fallback.py"])
    def test_fetcher_writes_through_the_preserving_writer(self, filename):
        src = (TOOLS_DIR / filename).read_text(encoding="utf-8")
        assert "write_tier_table(" in src
        assert "--no-preserve" in src
        # The old destructive form must be gone entirely.
        assert "out_path.write_text(json.dumps(table" not in src

    @pytest.mark.parametrize("filename", ["fetch_fotmob_xg.py", "fetch_xg_fallback.py"])
    def test_fetcher_logs_the_merge_counts(self, filename):
        src = (TOOLS_DIR / filename).read_text(encoding="utf-8")
        assert "format_tier_write(stats)" in src

    def test_scanner_reads_its_table_paths_from_the_repo_root(self):
        """cwd-independence: every enrichment table the scraper reads must be an
        absolute ROOT-anchored path. Measured 2026-09-24: the same five tables
        resolved to 214 teams from the repo root and 0 teams from tools/, so any
        other cwd silently stripped xG + availability + injuries + referee from
        the card."""
        for attr in (
            "_XG_TABLE_PATH",
            "_AVAILABILITY_TABLE_PATH",
            "_INJURIES_PATH",
            "_REFEREE_ASSIGNMENTS_PATH",
            "_REFEREE_CARDS_PATH",
        ):
            path = getattr(sf, attr)
            assert path.is_absolute(), f"{attr} must be absolute: {path!r}"
            assert str(path).startswith(str(REPO_ROOT)), f"{attr} must live under ROOT"

    def test_scanner_table_loaders_are_cwd_independent(self, tmp_path, monkeypatch):
        """Functional check of the same property: with the process cwd moved
        into a temp dir, the loaders still find their real files."""
        real_table = REPO_ROOT / ".tmp" / "xg" / "team_xg_table.json"
        if not real_table.exists():
            pytest.skip("live xG table absent on this box")
        expected = len(sf._load_xg_table())
        monkeypatch.chdir(tmp_path)
        assert len(sf._load_xg_table()) == expected

