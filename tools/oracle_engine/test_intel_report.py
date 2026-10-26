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


def test_the_card_says_the_support_number_is_uncalibrated(enabled):
    """D-6: the number may be shown before Phase 7, but never without its status.

    `support%` is a ranking quantity until ≥150 picks score it. A card that printed 81.4
    with no label would let the owner read it as a calibrated probability, which is the one
    thing the measurement in §4.3 has not yet earned.
    """
    fx = {"eventId": "e1"}
    C._attach_intel(_ev(True), [], fx)
    card = R.intel_section(fx)
    assert card["supportCalibration"] == "uncalibrated"
    assert not any(ch.isdigit() for ch in card["supportCalibration"]), \
        "a digit would collide with the never-invent-a-number pin below"


def test_no_block_means_no_calibration_label_either(enabled):
    """The label is part of the card; no card, no label — the pre-intel report is untouched."""
    assert R.intel_section({"eventId": "e1"}) is None
    fx = {}
    C._attach_intel(_ev(False), [], fx)
    assert fx == {}


def test_the_analyst_packet_carries_the_same_warning():
    """The reviewer cites `intel.support.*`; the packet must say the same thing the card does."""
    from . import analyst as AN

    pkt = AN.build_stats_packet({"eventId": "e1", "home": "A", "away": "B",
                                 "intel": dict(BLOCK)})
    assert pkt["intel"]["supportCalibration"] == "uncalibrated"
    assert pkt["intel"]["support"]["ou_o25"] == pytest.approx(81.4)


def test_the_card_never_recomputes_a_number_it_was_not_given():
    """A report that derived its own support would be a second, unauditable opinion."""
    fx = {"intel": {"status": "complete", "coverageN": 4,
                    "alignment": {"ou_o25": {"support": None, "contradicted": False}}}}
    card = R.intel_section(fx)
    assert card["support"][0]["support"] is None
    assert json.dumps(card).count("50") == 0


# ── 3. §7 Phase 2: the quotes the plan asks for ─────────────────────────────
def test_the_card_carries_each_source_quote(enabled):
    """"source list with URLs **and quotes**" is the plan's sentence (§7 Phase 2).

    A card that names the publisher and hides the sentence asks the owner to believe a
    support number. The quote is the only part of it a human can check without leaving
    the card, so its absence is a Phase 2 shortfall rather than a formatting choice.
    """
    fx = {"eventId": "e1"}
    C._attach_intel(_ev(True), [], fx)
    card = R.intel_section(fx)
    assert card["sources"][0]["claims"] == [
        {"market": "ou_o25", "side": "for", "quote": "Тотал больше 2.5"}]
    assert card["sources"][1]["claims"] == [
        {"market": "btts_yes", "side": "against", "quote": "No both teams to score"}]


def test_a_source_that_carries_no_claims_renders_an_empty_list():
    """A blocked or quote-less publisher is still a source: `[]`, not a missing key."""
    fx = {"intel": {"status": "partial", "sources": [{"name": "forebet_ru", "url": "u"}]}}
    assert R.intel_section(fx)["sources"][0]["claims"] == []
    assert R.intel_section(fx)["sources"][0]["url"] == "u"


# ── 4. §7 Phase 5: one KEEP/MODIFY line, and the price comparison ────────────
def test_a_block_without_a_record_verdict_carries_no_verdict(enabled):
    """Evidence is not a decision: no record ⇒ no verdict, and never a default KEEP."""
    fx = {"eventId": "e1"}
    C._attach_intel(_ev(True), [], fx)
    assert R.intel_section(fx)["verdict"] is None
    assert R.intel_verdict({"eventId": "e1"}) is None
    assert R.intel_verdict({"intelVerdict": ""}) is None


@pytest.mark.parametrize("rec,line", [
    ({"intelVerdict": "KEEP", "intelVerdictSource": None,
      "intelPrice": {"pick": {"label": "Away Corners Over 3.5"}}},
     "KEEP: Away Corners Over 3.5"),
    ({"intelVerdict": "DOWNGRADE", "intelVerdictSource": "INTEL_WEAK",
      "intelPrice": {"pick": {"label": "Over 2.5"}}},
     "MODIFY (downgrade): Over 2.5"),
    ({"intelVerdict": "SWITCH", "intelVerdictSource": "INTEL_SWITCH", "intelTo": "dc_home",
      "intelPrice": {"pick": {"label": "AH -0.5"}}},
     "MODIFY: AH -0.5 → dc_home"),
    ({"intelVerdict": "VETO", "intelVerdictSource": "INTEL_CONTRADICTION"},
     "MODIFY: NO BET (intel contradiction)"),
    ({"intelVerdict": "KEEP"}, "KEEP"),          # no price block: a shorter line, not an invented one
])
def test_the_verdict_renders_one_keep_or_modify_line(rec, line):
    """§7 Phase 5: "the KEEP/MODIFY line the attachment's analyses end with" (I6)."""
    assert R.intel_verdict(rec)["line"] == line


def test_the_price_comparison_is_carried_through_never_recomputed():
    """The numbers are computed where the pool is; the renderer copies them (I7)."""
    price = {"pick": {"market": "ou_o25", "label": "Over 2.5", "odds": 1.85},
             "topSupported": {"market": "btts_yes", "label": "BTTS Yes", "support": 81.4,
                              "odds": 1.92},
             "impliedPp": {"pick": 54.05, "topSupported": 52.08, "delta": 1.97}}
    out = R.intel_verdict({"intelVerdict": "KEEP", "intelPrice": dict(price)})
    assert out["price"] == price
    assert out["verdict"] == "KEEP" and out["source"] is None


# ── 5. the card stamp: the record is where the verdict lives ────────────────
def test_the_card_stamp_is_a_noop_while_the_master_flag_is_down(monkeypatch):
    """Byte-identical output is the licence: no flag, no stamped key."""
    from . import directive_select as D
    from . import run as RUN

    monkeypatch.setattr(D, "_P", {"intel": {"enabled": False, "gate": "off", "rank": "off"}})
    slate = {"fixtureReports": [{"key": "e1", "intel": {"status": "complete"}}]}
    RUN._stamp_intel_cards(slate, [{"eventId": "e1", "intelVerdict": "KEEP"}])
    assert "verdict" not in slate["fixtureReports"][0]["intel"]


def test_the_card_stamp_writes_the_records_verdict_when_the_flag_is_up(monkeypatch):
    from . import directive_select as D
    from . import run as RUN

    monkeypatch.setattr(D, "_P", {"intel": {"enabled": True, "gate": "on", "rank": "off"}})
    slate = {"fixtureReports": [{"key": "e1", "intel": {"status": "complete"}},
                                {"key": "e2", "intel": None}]}
    RUN._stamp_intel_cards(slate, [
        {"eventId": "e1", "intelVerdict": "SWITCH", "intelVerdictSource": "INTEL_SWITCH",
         "intelTo": "dc_home", "intelPrice": {"pick": {"label": "AH -0.5"}}},
        {"eventId": "e2", "intelVerdict": "KEEP"},
    ])
    assert slate["fixtureReports"][0]["intel"]["verdict"]["line"] == "MODIFY: AH -0.5 → dc_home"
    assert slate["fixtureReports"][1]["intel"] is None

