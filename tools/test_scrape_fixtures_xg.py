"""[2026-10-02 - ORACLE overhaul D5 + D9] xG proxy tier and entity resolution.

D5: both-sides xG was present on 6/224 golden fixtures, so the expected-goals
inputs were effectively absent. The repo already carries FITTED proxy
coefficients (tools/out/xg_proxy_coeffs.json - an anti-leakage OLS of a side's
goals on the pre-match GF/GA averages of itself and its opponent, 19,722 rows,
R^2 0.177/0.158) that were never wired into the sidecar. These tests pin the
wiring: proxy computed where real xG is absent, real xG never overwritten,
`src` always stamped.

D9: a reserve/women/youth listing whose matched stats entity carries no such
marker is a DIFFERENT team - "FC Dinamo Bucuresti 1948 2" resolved to the
first-team "Dinamo 1948". The guard sets stats.entityMismatch, which makes the
engine price market-only and claim no data edge.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from scrape_fixtures import (
    _xg_proxy_for,
    apply_xg_proxy,
    entity_mismatch,
    merge_goals,
    profile_entity_name,
)

ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "docs" / "evidence" / "golden" / "2026-10-02" / "sportybet_sidecar_2026-10-02.trimmed.json.gz"


def _stats(home=(1.8, 0.9), away=(1.1, 1.4)):
    return {
        "goals": {
            "home": {"avg_scored": home[0], "avg_conceded": home[1], "n": 12, "src": "season_goals"},
            "away": {"avg_scored": away[0], "avg_conceded": away[1], "n": 12, "src": "season_goals"},
        }
    }


# ── D5 ───────────────────────────────────────────────────────────────────────


def test_proxy_computes_both_sides_when_inputs_exist() -> None:
    got = _xg_proxy_for(_stats())
    assert set(got) == {"home", "away"}
    assert got["home"]["src"] == "gismo-proxy"
    assert got["home"]["xgf"] > 0 and got["away"]["xgf"] > 0
    assert got["home"]["n"] == 12


def test_proxy_is_absent_when_either_side_is_absent() -> None:
    """The fitted model needs BOTH sides (own GF/GA AND the opponent's) - a
    side whose opponent is missing cannot be modelled at all."""
    stats = _stats()
    stats["goals"]["away"] = None
    assert _xg_proxy_for(stats) == {}


def test_proxy_is_absent_with_no_goals_at_all() -> None:
    assert _xg_proxy_for({"goals": None}) == {}
    assert _xg_proxy_for(None) == {}


def test_apply_never_overwrites_real_xg() -> None:
    event = {
        "stats": _stats(),
        "xg": {"home": {"xgf": 2.31, "xga": 0.8, "src": "understat"}, "away": None},
    }
    apply_xg_proxy(event)
    assert event["xg"]["home"]["xgf"] == 2.31, "real xG must survive untouched"
    assert event["xg"]["home"]["src"] == "understat"
    assert event["xg"]["home"]["xga"] == 0.8, "a real xga must survive too"
    assert event["xg"]["away"]["src"] == "gismo-proxy"
    # The proxy side's xga comes from the opposite side's xgf (the only figure
    # that exists) - here the real home xgf.
    assert event["xg"]["away"]["xga"] == 2.31


def test_apply_fills_a_missing_xga_from_the_opponent() -> None:
    event = {"stats": _stats(), "xg": {"home": {"xgf": 1.9}, "away": None}}
    apply_xg_proxy(event)
    assert event["xg"]["home"]["xga"] == event["xg"]["away"]["xgf"]


def test_apply_is_a_no_op_without_an_xg_block() -> None:
    event = {"stats": _stats()}
    apply_xg_proxy(event)
    assert "xg" not in event


@pytest.mark.parametrize(
    "listing,entity,want",
    [
        ("FC Dinamo Bucuresti 1948 2", "Dinamo 1948", True),
        ("De Red FC", "Dejan FC", False),  # no reserve marker - not D9's business
        ("Atletico Madrid B", "Atletico Madrid", True),
        ("Barcelona U19", "Barcelona", True),
        ("Chelsea Women", "Chelsea", True),
        ("Arsenal (W)", "Arsenal", True),
        ("Real Madrid Castilla", "Real Madrid Castilla", False),
        ("Bayern Munich II", "Bayern Munich II", False),
        ("Ajax", "Ajax", False),
        (None, "Ajax", False),
        ("Ajax U21", None, False),  # unknown stats entity - nothing to contradict
        # [2026-11-16] whole-token markers: a word that merely STARTS with B/2/Res is not a reserve side
        ("AC Bra", "Bra", False),
        ("AS Bisceglie", "Bisceglie", False),
        ("Igea Virtus Barcellona", "Barcellona", False),
        ("Naestved BK", "Naestved", False),
        ("Albacete Balompie", "Albacete", False),
        ("CD Resende", "Resende", False),
        # one-way on purpose: listings routinely omit the level the stats entity carries
        ("Fulham Lfc", "Fulham Lfc Women", False),
        ("France", "France U20", False),
        ("Malmo FF", "Malmo FF Women", False),
        ("FC Lorient U19", "FC Lorient U19", False),
        ("Athletic Bilbao B", "Athletic Bilbao B Women", False),
        ("Korona II Kielce SA", "Korona II", False),
        ("Cultural Deportiva Leonesa B", "Jupiter Leones", True),
        ("Burnley FC Women", "Burnley", True),
    ],
)
def test_entity_mismatch(listing, entity, want) -> None:
    assert entity_mismatch(listing, entity) is want


@pytest.mark.parametrize(
    "profile,want",
    [
        ({"name": "FC Lorient", "suffix": "U19"}, "FC Lorient U19"),
        ({"name": "West Ham", "sex": "f"}, "West Ham Women"),
        ({"name": "Arsenal Women", "sex": "f"}, "Arsenal Women"),
        ({"name": "Croatia", "sex": "m"}, "Croatia"),
        ({"sex": "f"}, None),
        (None, None),
    ],
)
def test_profile_entity_name(profile, want) -> None:
    assert profile_entity_name(profile) == want


# ── coverage on the frozen golden ────────────────────────────────────────────


@pytest.fixture(scope="module")
def events() -> list[dict]:
    with gzip.open(SIDECAR, "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


def test_golden_xg_both_sides_coverage_rises_from_6(events: list[dict]) -> None:
    """The golden stores the PRE-D2 stats, so the trial must apply the D2 merge
    first — otherwise the proxy sees the same thin goals coverage the live
    scraper now has two extra tiers for."""
    before = after = 0
    for e in events:
        xg = e.get("xg") or {}
        stats = e.get("stats") or {}
        if _real_both(xg):
            before += 1
        trial = {
            "stats": {**stats, "goals": merge_goals(stats.get("goals"), stats.get("standings"))},
            "xg": {k: (dict(v) if isinstance(v, dict) else v) for k, v in xg.items()},
        }
        apply_xg_proxy(trial)
        if _real_both(trial["xg"]):
            after += 1
    assert before == 6, f"golden baseline shifted: {before} fixtures with both-sides xG (expected 6)"
    assert after >= 170, (
        f"both-sides xG on {after}/224 after D5; the plan targets >= 170. The proxy "
        f"needs a scoring rate on BOTH sides, so its ceiling is the D2 standings "
        f"tier plus the last-5 tier (recentGoals, 216/224)."
    )


def test_proxy_tags_recent5_inputs_separately(events: list[dict]) -> None:
    """A last-5 form sample is a weaker claim than a season rate; the src tag
    is what lets E3 down-weight it. A single `gismo-proxy` tag would hide that."""
    tagged = 0
    for e in events:
        stats = e.get("stats") or {}
        trial = {**stats, "goals": merge_goals(stats.get("goals"), stats.get("standings"))}
        got = _xg_proxy_for(trial)
        if not got:
            continue
        srcs = {v["src"] for v in got.values()}
        assert srcs <= {"gismo-proxy", "gismo-proxy-recent5"}, srcs
        if "gismo-proxy-recent5" in srcs:
            tagged += 1
    assert tagged > 0, "no fixture exercised the recent5 proxy tier - the tag is untested"


def _real_both(xg: dict) -> bool:
    h, a = xg.get("home"), xg.get("away")
    return bool(
        isinstance(h, dict)
        and isinstance(a, dict)
        and isinstance(h.get("xgf"), (int, float))
        and isinstance(a.get("xgf"), (int, float))
    )


def test_golden_has_real_xg_to_protect(events: list[dict]) -> None:
    """If the golden had no real xG at all, `never overwrite` would be
    untestable here and the guard would be decorative."""
    prot = [
        e
        for e in events
        if isinstance((e.get("xg") or {}).get("home"), dict)
        and (e["xg"]["home"] or {}).get("src") not in (None, "gismo-proxy")
    ]
    assert prot, "golden carries no real xG - the D5 overwrite guard is untestable"