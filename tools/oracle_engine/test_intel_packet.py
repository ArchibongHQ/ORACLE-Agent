"""[intel §7 Phase 2] The analyst packet carries the evidence — or carries nothing.

The analyst stays veto-only (plan §9.1 R3): giving it `intel.*` keys makes its verdicts
*citable* against the new evidence; it must not make new keys citable when the evidence
is absent. The mechanism is the existing one — `flatten_keys` decides which keys a verdict
may name, and `validate_verdict` drops the rest (:667-669) — so these tests pin that the
intel keys enter and leave with the block, not that a new validator was written.
"""
from __future__ import annotations

import copy

from . import analyst as A

BLOCK_SUMMARY = {
    "status": "complete",
    "coverageN": 17,
    "stale": False,
    "sources": [{"name": "WhoScored (RU)", "url": "https://ru.whoscored.com/x", "lang": "ru"}],
    "alignment": {
        "ou_o25": {"support": 81.4, "contradicted": False},
        "btts_yes": {"support": 22.0, "contradicted": True},
    },
    "blocked": [{"source": "forebet_ru", "reason": "http_403"}],
    "coverageLine": "intel complete",
}


def _fx(with_block: bool) -> dict:
    fx = {"eventId": "e1", "home": "A", "away": "B", "stats": {},
          "newsIntel": {"home": [], "away": []}}
    if with_block:
        fx["intel"] = copy.deepcopy(BLOCK_SUMMARY)
    return fx


def test_a_blockless_fixture_packet_is_unchanged():
    pkt = A.build_stats_packet(_fx(False))
    assert "intel" not in pkt
    assert not any(k.startswith("intel") for k in A.flatten_keys(pkt))


def test_a_block_puts_its_support_on_the_citable_keyspace():
    pkt = A.build_stats_packet(_fx(True))
    keys = A.flatten_keys(pkt)
    assert "intel.status" in keys
    assert "intel.coverageN" in keys
    assert "intel.support.ou_o25" in keys
    assert "intel.support.btts_yes" in keys


def test_the_packet_keeps_the_edge_visible_without_turning_it_into_a_probability():
    """The analyst may see that intel contradicts a market; it is never handed a fake p."""
    pkt = A.build_stats_packet(_fx(True))
    intel = pkt["intel"]
    assert intel["contradicted"] == ["btts_yes"]
    assert intel["support"]["ou_o25"] == 81.4
    assert intel["support"]["btts_yes"] == 22.0
    assert "p" not in intel and "fair" not in intel
    assert set(intel).isdisjoint({"odds", "ev", "stakePct"})


def test_an_absent_market_is_absent_not_zero():
    pkt = A.build_stats_packet({"eventId": "e1", "stats": {},
                                "intel": {"status": "complete", "alignment": {}}})
    assert "intel" in pkt
    # `_prune` drops the empty mapping, so the key is ABSENT — never a 0 or a 50.
    assert "support" not in pkt["intel"]
