"""Offline tests for the plain-HTTP FotMob tier (tools/fetch_fotmob_api.py).

Recorded 2026-09-30 payload shapes live in tools/testdata/fotmob/ — no
network, no Playwright. The live flip against the real host is D1-ONLINE.
"""
import json
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fetch_fotmob_api import (  # noqa: E402
    fetch_fotmob_api_table,
    parse_team_payload,
    resolve_team_ids,
)

TESTDATA = Path(__file__).resolve().parent / "testdata" / "fotmob"


def _recorded_fetch(url: str) -> dict:
    if "matches?date=" in url:
        return json.loads((TESTDATA / "matches_20260930.json").read_text(encoding="utf-8"))
    if "teams?id=6713" in url:
        base = json.loads((TESTDATA / "teams_8456.json").read_text(encoding="utf-8"))
        row = dict(base["teams"][0])
        row["teamId"], row["teamName"] = 6713, "USA"
        return {"teams": [row], "tableFilterTypes": base["tableFilterTypes"]}
    raise AssertionError(f"unexpected live URL in offline test: {url}")


def test_resolve_team_ids_needs_no_search():
    name_to_id, matches = resolve_team_ids("20260930", _recorded_fetch)
    from scrape_fixtures import normalise

    assert name_to_id[normalise("USA")] == 6713
    assert name_to_id[normalise("St. Louis City")] == 1427963
    assert matches[(normalise("USA"), normalise("Chile"))] == 5991874


def test_parse_team_payload_per_match_and_venue_split():
    payload = json.loads((TESTDATA / "teams_8456.json").read_text(encoding="utf-8"))
    parsed = parse_team_payload(payload)
    assert parsed is not None
    assert parsed["per_match"] is True
    assert parsed["n"] == 6
    assert abs(parsed["xgf"] - 10.4988 / 6) < 1e-9
    assert abs(parsed["xga"] - 7.2473 / 6) < 1e-9
    assert parsed["home"] is not None and parsed["away"] is not None
    assert abs(parsed["home"]["xgf"] - 6.2 / 3) < 1e-9


def test_parse_team_payload_absent_xg_is_none_not_fabricated():
    assert parse_team_payload({"teams": [{"teamId": 1, "teamName": "X"}]}) is None
    assert parse_team_payload({}) is None


def test_api_table_shape_matches_fotmob_contract():
    table = fetch_fotmob_api_table(["USA", "Atlantis FC"], "20260930", _recorded_fetch)
    assert set(table) == {"usa"}  # Atlantis FC not on the card — coverage miss, not error
    rec = table["usa"]
    assert rec["src"] == "fotmob"
    assert isinstance(rec["xgf"], float) and isinstance(rec["xga"], float)
    assert rec["n"] == 6 and "totals" not in rec
    assert "home" in rec and "away" in rec


def test_circuit_breaker_aborts_dead_host():
    calls = {"n": 0}

    def flaky(url: str) -> dict:
        calls["n"] += 1
        if "matches?date=" in url:
            return _recorded_fetch(url)
        raise ConnectionError("blackhole")

    teams = ["USA", "Chile", "Red Bull New York", "St. Louis City", "USA"]
    try:
        fetch_fotmob_api_table(teams, "20260930", flaky)
    except ConnectionError:
        pass
    else:
        raise AssertionError("expected the tier to abort, not limp through")
    # resolver (1) + 3 team fetches, then abort — never N x timeout.
    assert calls["n"] == 4
