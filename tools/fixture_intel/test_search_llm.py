"""[intel §5.3-§5.4] The panel call and its parser — the one place third-party text enters.

`search_llm` had no test module of its own: it was reached only through `test_agent.py`,
which injects a whole fixture-level `call_fn`. That covers the happy path and nothing else,
and the paths that matter here are the refusals — an unparseable reply, a source with no
URL, a market the engine cannot book, a quote longer than the §5.4 cap. Each of those
either drops a claim or admits one, and a wrong answer in either direction is invisible in a
green run.

No network: every call goes through the injected `call_fn`, which is the same seam the
agent uses.
"""
from __future__ import annotations

import json

import pytest

from tools.fixture_intel import search_llm as L


def _panel(**over) -> str:
    src = {"name": "WhoScored RU", "url": "https://ru.whoscored.com/x", "lang": "ru",
           "market": "ou_o25", "side": "for", "quote": "Тотал больше 2.5", "facts": ["avg 2.9"]}
    src.update(over)
    return json.dumps({"sources": [src]})


# ── refusals: a bad reply loses the claim, never the run ─────────────────────
def test_empty_content_is_reported_not_raised():
    assert L.parse_panel("") == {"sources": [], "blocked": [{"source": "panel", "reason": "empty"}]}
    assert L.parse_panel(None)["blocked"][0]["reason"] == "empty"      # type: ignore[arg-type]


def test_unparseable_content_is_reported():
    out = L.parse_panel("Sure! Here are the predictions: {\"sources\": [ ...")
    assert out["sources"] == [] and out["blocked"][0]["reason"] == "unparseable"


def test_a_reply_without_a_sources_key_is_reported():
    assert L.parse_panel('{"fixtures": []}')["blocked"][0]["reason"] == "no_sources_key"


def test_a_source_without_a_url_is_blocked():
    out = L.parse_panel(_panel(url=""))
    assert out["sources"] == []
    assert out["blocked"] == [{"source": "WhoScored RU", "reason": "no_url"}]


def test_a_market_the_engine_cannot_book_is_blocked():
    """A claim about a market the engine never prices is evidence for nothing."""
    out = L.parse_panel(_panel(market="definitely_not_allowed_x9"))
    assert out["sources"] == []
    assert out["blocked"][0]["reason"] == "market_not_allowed:definitely_not_allowed_x9"


def test_a_non_dict_source_is_skipped_silently():
    out = L.parse_panel(json.dumps({"sources": ["junk", 7, None]}))
    assert out["sources"] == [] and out["blocked"] == []


# ── the accepted shape ─────────────────────────────────────────────────────
def test_a_valid_source_keeps_its_fields_and_stamps_a_kind():
    out = L.parse_panel(_panel())
    assert out["blocked"] == []
    src = out["sources"][0]
    assert src["id"] == "whoscored_ru", "the id is a slug of the name"
    assert src["lang"] == "ru" and src["kind"] == "prediction"
    assert src["market"] == "ou_o25" and src["side"] == "for"
    assert src["quote"] == "Тотал больше 2.5" and "quoteTruncated" not in src


def test_fences_are_stripped():
    body = _panel()
    out = L.parse_panel(f"```json\n{body}\n```")
    assert len(out["sources"]) == 1


def test_a_missing_language_defaults_to_en():
    out = L.parse_panel(_panel(lang=""))
    assert out["sources"][0]["lang"] == "en"


# ── §5.4: the quote cap ────────────────────────────────────────────────────
def test_a_quote_under_the_cap_is_stored_verbatim():
    quote = "  Over 2.5 goals, both halves  "          # whitespace is NOT normalised
    out = L.parse_panel(_panel(quote=quote))
    assert out["sources"][0]["quote"] == quote
    assert "quoteTruncated" not in out["sources"][0]


def test_a_quote_over_the_cap_is_cut_at_a_word_boundary_and_marked():
    """The plan says "capped (≤280 chars) and stored verbatim" — both, somehow.

    Cutting (never rewriting) plus an explicit `quoteTruncated` marker is the only reading
    that keeps a usable claim without a paraphrase that would be indistinguishable from
    invention afterwards.
    """
    quote = " ".join(["corner"] * 100)
    out = L.parse_panel(_panel(quote=quote))
    src = out["sources"][0]
    assert src["quoteTruncated"] is True
    assert len(src["quote"]) <= L.QUOTE_MAX + 1, "the ellipsis is the only extra character"
    assert src["quote"].endswith("…")
    assert not src["quote"].endswith(" …"), "the cut lands ON a word boundary, not before one"
    assert quote.startswith(src["quote"].rstrip("…")), "the kept text is a prefix, not a rewrite"


# ── the call seam ──────────────────────────────────────────────────────────
def test_a_missing_api_key_is_a_named_blocked_entry_not_a_crash():
    out = L.panel_claims({"eventId": "x"}, call_fn=lambda _p: None)
    assert out["sources"] == [] and out["calls"] == 0
    assert out["blocked"] == [{"source": "panel", "reason": "no_api_key"}]


def test_panel_claims_counts_one_call_and_respects_the_source_limit():
    out = L.panel_claims({"eventId": "x", "home": "A", "away": "B"},
                         call_fn=lambda _p: _panel(), limit_sources=0)
    assert out["calls"] == 1 and out["sources"] == []


def test_the_prompt_asks_for_strict_json_and_forbids_invention():
    prompt = L.build_prompt({"home": "A", "away": "B", "league": "L", "kickoff_utc": "2026-10-26T18:00:00Z"})
    assert "STRICT JSON" in prompt
    assert "Never invent a site, a URL or a number" in prompt


@pytest.mark.parametrize("bad", ["", "   ", "{}"])
def test_quotes_are_only_marked_when_actually_cut(bad):
    out = L.parse_panel(_panel(quote=bad))
    assert out["sources"][0]["quote"] == bad
    assert "quoteTruncated" not in out["sources"][0]
