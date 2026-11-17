"""Regression tests for tools/scrape_match_results.py (2026-11-17 source fixes)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scrape_match_results as smr  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "match_results"


# ── Google parser ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "Arsenal vs Everton 2026-11 preview",
    "Arsenal vs Everton, 2026-10-24: kickoff",
    "Arsenal v Everton kicks off 18:30",
    "Arsenal 1.85 Draw 3.40 Everton 4.50",
    "Arsenal 2026-10-24 Everton",
    "Arsenal 18:30 Everton",
    "Score 2026-11. Arsenal and Everton played at the weekend.",
    "Arsenal vs Everton 1.85 - 2.10 odds",
    "",
])
def test_google_rejects_dates_times_odds(text):
    assert smr.parse_google_score(text, "Arsenal", "Everton") is None


def test_google_accepts_real_score():
    assert smr.parse_google_score("Final: Arsenal 2-0 Everton", "Arsenal", "Everton") == (2, 0)
    assert smr.parse_google_score("Arsenal 3 - 1 Everton (FT)", "Arsenal", "Everton") == (3, 1)
    assert smr.parse_google_score("Arsenal beat Everton 2-0 on 2026-10-24", "Arsenal", "Everton") == (2, 0)
    assert smr.parse_google_score("Rayo Vallecano 0–3 Elche CF", "Rayo Vallecano", "Elche CF") == (0, 3)


def test_google_captcha_page_has_no_score_and_is_flagged():
    text = (FIX / "google_captcha_page.txt").read_text(encoding="utf-8")
    assert smr.parse_google_score(text, "Arsenal", "Everton") is None
    assert any(m in text.lower() for m in smr._GOOGLE_BLOCK_MARKERS)


# ── BetExplorer ───────────────────────────────────────────────────────────────

def _be_rows():
    return smr.parse_betexplorer_day((FIX / "betexplorer_day_2026-10-24.html").read_text(encoding="utf-8"))


def test_betexplorer_day_parser_real_response():
    rows = _be_rows()
    assert len(rows) >= 3
    hit = smr.find_betexplorer_match(rows, "Arsenal Sarandi", "Deportivo Camioneros")
    assert hit and (hit["hg"], hit["ag"], hit["hg_ht"], hit["ag_ht"]) == (2, 1, 0, 0)
    hit = smr.find_betexplorer_match(rows, "Ituzaingo", "Flandria")
    assert hit and (hit["hg"], hit["ag"]) == (1, 3)


def test_betexplorer_unplayed_row_skipped_and_ambiguity_refused():
    html = (
        '<td class="table-main__tt"><a href="/x/"><strong>A FC</strong> - B FC</a></td>'
        '<td class="table-main__result"><a href="/x/">postp.</a></td>'
    )
    assert smr.parse_betexplorer_day(html) == []
    rows = [{"teams": "Arsenal Sarandi - Foo United", "hg": 1, "ag": 0, "hg_ht": None, "ag_ht": None},
            {"teams": "Arsenal Tula - Foo Utd", "hg": 2, "ag": 2, "hg_ht": None, "ag_ht": None}]
    assert smr.find_betexplorer_match(rows, "Arsenal", "Foo") is None


# ── TheSportsDB ───────────────────────────────────────────────────────────────

def test_thesportsdb_parser_real_response():
    payload = json.loads((FIX / "thesportsdb_arsenal_everton.json").read_text(encoding="utf-8"))
    r = smr.parse_thesportsdb(payload, "Arsenal", "Everton", "2026-10-24")
    assert r and (r.home_goals, r.away_goals) == (2, 0)
    assert smr.parse_thesportsdb(payload, "Arsenal", "Everton", "2026-01-01") is None


# ── Disabled sources + consensus unchanged ───────────────────────────────────

def test_disabled_sources_unavailable_with_reason():
    for fn, name in ((smr.scrape_sofascore_result, "sofascore"), (smr.scrape_flashscore_result, "flashscore")):
        r = fn("A", "B", quiet=True)
        assert r.status == "unavailable" and r.source == name
        assert smr.DISABLED_SOURCES[name]


def test_consensus_rule_unchanged():
    ok = lambda s, h, a: smr.ScoreResult(source=s, status="success", home_goals=h, away_goals=a)  # noqa: E731
    assert smr.compute_result_consensus("A", "B", "L", "d", [ok("x", 2, 0), ok("y", 2, 1)]) is None
    c = smr.compute_result_consensus("A", "B", "L", "d", [ok("x", 2, 0), ok("y", 2, 0), ok("z", 1, 0)])
    assert c and (c.home_goals, c.away_goals, c.agreeing_sources) == (2, 0, 2)
