"""[2026-10-02 - ORACLE overhaul D1] Typed odds parsing against the FROZEN
2026-10-02 sidecar.

The live scraper cannot be tested against a live endpoint, so the golden
sidecar's `odds.allMarkets` catalogue is the fixture: every market SportyBet
listed is re-parsed by `_parse_odds` and compared with the catalogue itself.
That is the whole point of D1 - the old parser matched markets by substring of
the DISPLAY NAME, which the half-time variants share, so a 2nd-half DNB
overwrote the full-time one on 221/224 fixtures and DNB/AH/BTTS were
systematically wrong.

Events are selected by `eventId`, never by team name: the golden slate has two
fixtures with home "Belgium".
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from scrape_fixtures import _fmt_line, _parse_odds, _spec_num

ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "docs" / "evidence" / "golden" / "2026-10-02" / "sportybet_sidecar_2026-10-02.trimmed.json.gz"


@pytest.fixture(scope="module")
def events() -> list[dict]:
    with gzip.open(SIDECAR, "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


def markets_of(ev: dict) -> dict:
    """The catalogue re-shaped the way `_parse_odds` receives it."""
    return {"markets": (ev.get("odds") or {}).get("allMarkets") or []}


def by_id(ev: dict, mid: str) -> list[dict]:
    return [m for m in markets_of(ev)["markets"] if str(m.get("id")) == str(mid)]


def outcomes(ev: dict, mid: str, specifier: str | None = None) -> dict[str, str]:
    for m in by_id(ev, mid):
        if m.get("specifier") == specifier:
            return {str(o.get("id")): o.get("odds") for o in m.get("outcomes") or []}
    return {}


def event(events: list[dict], event_id: str) -> dict:
    for e in events:
        if e.get("eventId") == event_id:
            return e
    raise AssertionError(f"event {event_id} not in golden sidecar")


# ── the plan's pinned values (P1 D1 "Tests") ────────────────────────────────


def test_kazakhstan_v_moldova_typed_odds(events: list[dict]) -> None:
    ev = event(events, "sr:match:68932364")
    got = _parse_odds(markets_of(ev))
    assert got["dnb"] == {"home": "1.38", "away": "3.10"}
    assert got["btts"] == {"yes": "2.20", "no": "1.67"}
    assert got["ah"] == {"line": 0, "home": "1.38", "away": "3.10"}
    assert got["ahLadder"]["-0.5"] == {"home": "1.91", "away": "1.90"}
    assert got["ahLadder"]["1"] == {"home": "1.06", "away": "9.50"}
    assert got["ahLadder"]["0.5"] == {"home": "1.23", "away": "4.20"}


def test_belgium_v_turkiye_typed_odds(events: list[dict]) -> None:
    ev = event(events, "sr:match:68931482")
    got = _parse_odds(markets_of(ev))
    assert got["dnb"] == {"home": "1.26", "away": "3.90"}
    assert got["btts"] == {"yes": "1.61", "no": "2.35"}
    assert got["ah"] == {"line": 0, "home": "1.26", "away": "3.90"}
    assert got["ahLadder"]["-1"] == {"home": "1.91", "away": "1.90"}
    assert got["ahLadder"]["0.5"] == {"home": "1.19", "away": "4.80"}


# ── property tests over ALL 224 golden events ────────────────────────────────


def test_dnb_matches_the_catalogue_on_every_event_that_lists_it(events: list[dict]) -> None:
    checked = 0
    for ev in events:
        if not by_id(ev, "11"):
            continue
        got = _parse_odds(markets_of(ev))["dnb"]
        want = outcomes(ev, "11")
        assert got is not None, f"{ev['eventId']} lists DNB but parsed null"
        assert got["home"] == want.get("4"), ev["eventId"]
        assert got["away"] == want.get("5"), ev["eventId"]
        checked += 1
    assert checked == 224, f"expected DNB on all 224 golden events, saw {checked}"


def test_btts_matches_the_catalogue_on_every_event_that_lists_it(events: list[dict]) -> None:
    checked = 0
    for ev in events:
        if not by_id(ev, "29"):
            continue
        got = _parse_odds(markets_of(ev))["btts"]
        want = outcomes(ev, "29")
        assert got is not None, f"{ev['eventId']} lists GG/NG but parsed null"
        assert got["yes"] == want.get("74"), ev["eventId"]
        assert got["no"] == want.get("76"), ev["eventId"]
        checked += 1
    assert checked == 185, f"expected GG/NG on 185 golden events, saw {checked}"


def test_ah_ladder_has_one_entry_per_id16_market(events: list[dict]) -> None:
    listed = 0
    parsed = 0
    for ev in events:
        markets = by_id(ev, "16")
        if not markets:
            continue
        listed += 1
        got = _parse_odds(markets_of(ev))
        assert got.get("ahLadder"), f"{ev['eventId']} lists {len(markets)} AH lines, ladder empty"
        assert len(got["ahLadder"]) == len(markets), (
            f"{ev['eventId']}: {len(markets)} AH markets parsed to {len(got['ahLadder'])} lines"
        )
        for m in markets:
            line = _spec_num(m.get("specifier"), "hcp")
            assert line is not None, f"{ev['eventId']} AH market has no hcp specifier"
            key = _fmt_line(line)
            assert key in got["ahLadder"], f"{ev['eventId']} missing AH line {key}"
            want = {str(o.get("id")): o.get("odds") for o in m.get("outcomes") or []}
            assert got["ahLadder"][key]["home"] == want.get("1714"), ev["eventId"]
            assert got["ahLadder"][key]["away"] == want.get("1715"), ev["eventId"]
        parsed += 1
    assert listed == 219, f"expected AH on 219 golden events, saw {listed}"
    assert parsed == 219


def test_closest_to_zero_ah_line_is_the_back_compat_ah(events: list[dict]) -> None:
    for ev in events[:40]:
        got = _parse_odds(markets_of(ev))
        if not got.get("ahLadder"):
            continue
        want_key = min(got["ahLadder"], key=lambda k: abs(float(k)))
        assert got["ah"]["line"] == float(want_key)
        assert got["ah"]["home"] == got["ahLadder"][want_key]["home"]
        assert got["ah"]["away"] == got["ahLadder"][want_key]["away"]


# ── the helpers themselves ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("spec", "key", "want"),
    [
        ("hcp=-0.5", "hcp", -0.5),
        ("hcp=1", "hcp", 1.0),
        ("total=2.5", "total", 2.5),
        ("hcp=-1.5|total=3.5", "total", 3.5),
        ("total=2.5|hcp=-1", "hcp", -1.0),
        (None, "hcp", None),
        ("", "hcp", None),
        ("hcp=", "hcp", None),
        ("hcp=abc", "hcp", None),
    ],
)
def test_spec_num(spec, key, want) -> None:
    assert _spec_num(spec, key) == want


@pytest.mark.parametrize(
    ("line", "want"),
    [(0.0, "0"), (1.0, "1"), (-0.5, "-0.5"), (1.5, "1.5"), (-2.0, "-2"), (2.5, "2.5")],
)
def test_fmt_line(line, want) -> None:
    assert _fmt_line(line) == want


def test_half_time_variants_never_leak_into_the_typed_fields(events: list[dict]) -> None:
    """Regression for the exact D1 defect: a half-time market sharing the
    display name must not overwrite the full-time typed pair."""
    ev = event(events, "sr:match:68932364")
    got = _parse_odds(markets_of(ev))
    # The catalogue HAS 1st/2nd-half DNB + AH markets for this event; the typed
    # fields must still be the full-time ones.
    assert any("Half" in (m.get("desc") or "") for m in by_id(ev, "88"))
    assert got["dnb"] == {"home": "1.38", "away": "3.10"}
    assert got["ah"]["line"] == 0.0
