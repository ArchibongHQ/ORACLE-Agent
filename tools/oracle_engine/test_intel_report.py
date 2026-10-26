"""[intel §7 Phase 2] The block must be VISIBLE to the reviewer and INVISIBLE to the board.

Two claims, and both are tested here rather than asserted:
  1. a fixture with no ``intel`` key produces a report card and a candidate list that are
     byte-identical to the pre-intel engine (no new keys, no ``None`` stubs);
  2. a fixture WITH a block renders its support table and its sources, and a market the
     evidence does not speak to shows ``None`` — never 50 (§4.3).

Phase 2 is presentation only: nothing in this file may change a pick.
"""
from __future__ import annotations

import json

import pytest

from . import candidates as C
from . import intel_contract as IC
from . import report as R

BLOCK = {
    "version": 1,
    "status": "complete",
    "generatedAtUtc": "2026-10-25T09:40:11Z",
    "sourceDateUtc": "2026-10-25T09:38:00Z",
    "ttlMinutes": 360,
    "matrix": {"coverageN": 17, "venueSplit": True, "rows": [], "missing": ["xg.away.xga"]},
    "sources": [
        {"id": "whoscored_ru", "name": "WhoScored (RU)", "lang": "ru", "kind": "prediction",
         "url": "https://ru.whoscored.com/x", "weight": 0.8, "independenceGroup": "whoscored",
         "claims": [{"market": "ou_o25", "side": "for", "quote": "Тотал больше 2.5"}]},
        {"id": "forebet", "name": "ForeBet", "lang": "en", "kind": "prediction",
         "url": "https://forebet.com/x", "weight": 0.6, "independenceGroup": "forebet",
         "claims": [{"market": "btts_yes", "side": "against", "quote": "No both teams to score"}]},
    ],
    "alignment": {
        "ou_o25": {"agree": 6, "contradict": 1, "neutral": 4, "killerRows": [],
                   "support": 81.4, "contradicted": False, "status": "complete"},
        "btts_yes": {"agree": 1, "contradict": 7, "neutral": 3, "killerRows": ["goals.scored.pg"],
                     "support": 22.0, "contradicted": True, "status": "complete"},
    },
    "blocked": [{"source": "forebet_ru", "reason": "http_403"}],
    "coverageLine": "intel complete: sources 2/2 (ru 1) · matrix 17/19 rows · blocked 1",
}


def _ev(with_block: bool) -> dict:
    ev = {"eventId": "e1", "home": "A", "away": "B"}
    if with_block:
        ev["intel"] = dict(BLOCK)
    return ev


@pytest.fixture
def enabled(monkeypatch):
    """§7: publishing requires the master flag. The flag itself is pinned in
    ``test_method_params``; here we only need the consumer's half of the licence."""
    monkeypatch.setattr(C, "_intel_enabled", lambda: True)


# ── the block itself is contract-valid (otherwise every assertion below is about nothing) ──
def test_the_fixture_block_passes_the_contract_validator():
    errors, _warnings = IC.validate_intel(dict(BLOCK))
    assert errors == [], errors


# ── 1. no block ⇒ byte-identical ────────────────────────────────────────────────────────────
def test_no_block_adds_no_fixture_key_and_no_candidate_key():
    fx, cands = {}, [{"market_id": "ou_o25"}, {"market_id": "btts_yes"}]
    C._attach_intel(_ev(False), cands, fx)
    assert fx == {}
    assert all("intelSupport" not in c and "intelContradicted" not in c for c in cands)


def test_a_block_publishes_nothing_while_the_master_flag_is_down():
    """The freeze's hardest line: every consumer is a no-op when ``enabled`` is false.

    Not decoration — the analyst packet is built from this fixture dict, so a block
    published here would hand the reviewer an ``intel.support.*`` key to cite and a
    VETO to land, i.e. a selection change with every switch off.
    """
    fx, cands = {}, [{"market_id": "ou_o25"}, {"market_id": "btts_yes"}]
    C._attach_intel(_ev(True), cands, fx)                 # flag left at the shipped value
    assert fx == {}, "no card, and no value to cite"
    assert all(not any(k.startswith("intel") for k in c) for c in cands)


def test_no_block_means_no_intel_card():
    assert R.intel_section({"eventId": "e1"}) is None
    assert R.intel_section({"intel": None}) is None
    assert R.intel_section({"intel": {}}) is None


# ── 2. a block is published, and only what it says ─────────────────────────────────────────
def test_block_publishes_support_per_market_and_never_a_default(enabled):
    fx, cands = {}, [{"market_id": "ou_o25"}, {"market_id": "ou_o15"}]
    C._attach_intel(_ev(True), cands, fx)
    assert cands[0]["intelSupport"] == pytest.approx(81.4)
    assert "intelSupport" not in cands[1], "unknown market stays unknown — never 50"
    # Only a TRUE contradiction is stamped: `False` and `unknown` are the same to every consumer,
    # and writing False would put a key on the slate that no evidence produced.
    assert "intelContradicted" not in cands[1]
    assert "intelContradicted" not in cands[0], "ou_o25 is not contradicted in this block"


def test_the_card_carries_the_matrix_count_sources_and_support_table(enabled):
    fx = {"eventId": "e1"}
    C._attach_intel(_ev(True), [], fx)
    card = R.intel_section(fx)
    assert card is not None
    assert card["status"] == "complete" and card["coverageN"] == 17
    assert [s["name"] for s in card["sources"]] == ["WhoScored (RU)", "ForeBet"]
    assert card["sources"][0]["url"].startswith("https://ru.whoscored.com")
    table = {row["market"]: row for row in card["support"]}
    assert table["ou_o25"]["support"] == pytest.approx(81.4)
    assert table["btts_yes"]["contradicted"] is True
    assert table["btts_yes"]["killerRows"] == ["goals.scored.pg"]
    assert card["blocked"] == [{"source": "forebet_ru", "reason": "http_403"}]
    assert "blocked 1" in card["coverageLine"]


def test_a_malformed_block_is_treated_exactly_like_no_block():
    fx = {}
    C._attach_intel({"intel": {"status": "nonsense"}}, [{"market_id": "ou_o25"}], fx)
    assert fx == {}


def test_the_card_never_recomputes_a_number_it_was_not_given():
    """A report that derived its own support would be a second, unauditable opinion."""
    fx = {"intel": {"status": "complete", "coverageN": 4,
                    "alignment": {"ou_o25": {"support": None, "contradicted": False}}}}
    card = R.intel_section(fx)
    assert card["support"][0]["support"] is None
    assert json.dumps(card).count("50") == 0
