"""Step-6 parity locks for the endpoint-coverage matrix.

The matrix answers, for each of the 93 captured SportyBet endpoint templates,
"is it SCRAPED, FORWARDED into the sidecar, and CONSUMED by the engine?" — and
since the 2026-09-18 closure, every non-CONSUMED row must carry an explicit
Step-6 decision (consumed-via-lake-key / shell / acquisition /
deliberate-unused / external-config). These tests prevent the two drift modes
that would silently re-open the gap:

  1. a scraper rename breaks the fragment → lake-key wiring evidence;
  2. the engine manifest changes a tier and a "consumed" row goes stale.

The engine manifest is parsed LIVE from statsConsumption.ts — the TS module
stays the single source of truth (mirrored on the vitest side by
packages/engine/test/step6EndpointMatrixParity.test.ts, which reads the
committed docs/step6_endpoint_matrix.json snapshot).
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import endpoint_matrix as em  # noqa: E402

ROOT = em.ROOT
SCRAPER = os.path.join(ROOT, "tools", "scrape_fixtures.py")
SNAPSHOT = os.path.join(ROOT, "docs", "step6_endpoint_matrix.json")
ENDPOINT_MAP = os.path.join(ROOT, ".tmp", "api_discovery", "sportybet_endpoint_map.json")


def _scraper_source() -> str:
    with open(SCRAPER, encoding="utf-8") as fh:
        return fh.read()


def test_engine_manifest_parses_from_ts_source() -> None:
    tiers, universe = em.parse_engine_manifest()
    assert len(tiers) >= 30, f"manifest parse found only {len(tiers)} keys"
    assert set(tiers.values()) <= {"price", "gate", "report", "none"}
    assert tiers.get("goalMinutes") == "none"  # P8 shell — the honest state
    assert tiers.get("injuries") == "none"  # P8 shell
    assert len(universe) >= 30
    # The universe is the sidecar payload key list; the manifest legitimately
    # covers one alias beyond it (`recentMatches`, consumed via the
    # recentMatchDetails sidecar source). Everything else must be 1:1.
    assert set(universe) <= set(tiers)
    assert set(tiers) - set(universe) == {"recentMatches"}


def test_every_lake_key_exists_in_engine_manifest() -> None:
    tiers, universe = em.parse_engine_manifest()
    seen: set[str] = set()
    for fr, entry in em.LAKE_KEY_MAP.items():
        for key in entry["lakeKeys"]:
            assert key in tiers, f"{fr}: lake key {key!r} missing from the engine manifest"
            assert key in universe, f"{fr}: lake key {key!r} missing from SPORTYBET_STATS_UNIVERSE"
            assert tiers[key] in ("price", "gate", "report", "none")
            seen.add(key)
    # The P8 shells are the ONLY tier-none keys the map may claim.
    none_keys = sorted(k for k in seen if tiers[k] == "none")
    assert none_keys == ["goalMinutes", "injuries"], f"unexpected tier-none keys: {none_keys}"


def test_lake_map_fragments_are_actually_fetched_by_the_scraper() -> None:
    """The wiring evidence cannot silently rot: each mapped fragment must
    still be fetch-called in the scraper (the `f"<fragment>/` f-string form
    or a plain literal)."""
    src = _scraper_source()
    for fr in em.LAKE_KEY_MAP:
        assert f"{fr}/" in src, f"fragment {fr!r} no longer fetched by tools/scrape_fixtures.py"


def test_reasons_are_substantive() -> None:
    for fr, reason in em.DELIBERATE_UNUSED.items():
        assert len(reason) >= 30, f"DELIBERATE_UNUSED[{fr!r}]: reason too thin"
    for needle, reason in em.ACQUISITION_URL_REASONS.items():
        assert len(reason) >= 30, f"ACQUISITION_URL_REASONS[{needle!r}]: reason too thin"
    for needle, reason in em.UNUSED_URL_REASONS.items():
        assert len(reason) >= 30, f"UNUSED_URL_REASONS[{needle!r}]: reason too thin"


def test_snapshot_decisions_match_the_tool() -> None:
    """The committed snapshot is the cross-language record the vitest parity
    test reads: it must be decision-complete and internally consistent."""
    with open(SNAPSHOT, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc["rows"]
    assert doc["templates"] == len(rows) == 93
    counts: dict[str, int] = {}
    for r in rows:
        assert r["decision"] != "unexplained", f"row #{r['i']} unexplained: {r['urlTemplate']}"
        counts[r["decision"]] = counts.get(r["decision"], 0) + 1
    assert counts == doc["decisionSummary"], "decisionSummary disagrees with the rows"
    assert doc["decisionSummary"].get("unexplained", 0) == 0
    # consumed rows must all carry lake-key details
    for r in rows:
        if r["decision"] == "consumed":
            assert r["lakeKeys"], f"row #{r['i']} consumed without lakeKeys"
        if r["decision"] in ("deliberate-unused", "acquisition", "external-config"):
            assert r["decisionReason"], f"row #{r['i']} decided without a reason"


def test_full_classification_zero_unexplained() -> None:
    """Run the REAL classification over the REAL captured endpoint map.
    Skip-with-message when the capture map is absent (fresh checkout) — the
    committed-snapshot test above still guards the frozen record."""
    if not os.path.exists(ENDPOINT_MAP):
        print(f"skip: capture map absent ({ENDPOINT_MAP}) — snapshot test covers the record")
        return
    with open(ENDPOINT_MAP, encoding="utf-8") as fh:
        doc = json.load(fh)
    files = em.source_files()
    cache: dict[str, str] = {}
    for _layer, p in files:
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                cache[p] = fh.read()
        except OSError:
            cache[p] = ""
    rows = em.classify_rows(doc.get("endpoints") or [], files, cache)
    unexplained = [r for r in rows if r["decision"] == "unexplained"]
    assert not unexplained, f"unexplained endpoints: {[r['urlTemplate'] for r in unexplained]}"