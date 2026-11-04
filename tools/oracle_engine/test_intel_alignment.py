"""Pins `intel_alignment.py` — the §4.4 driver table turned into a verdict.

Freeze: `docs/plans/FIXTURE_INTEL_INTERFACE_FREEZE.md` § `intel_alignment.py`.
Plan §4.3 (`support%`), §4.4 (the normative driver/killer table), §4.5 (who may veto).

WHAT IS PINNED HERE, and why each one is a defect if it drifts:

A. **Neutral is a first-class answer** (§4.4 property 1). A 17-row matrix must not manufacture
   17 votes for Over 2.5; only the rows that speak may count. This is the anti-manufactured-
   votes test — without it `support%` is a function of how many rows a fixture happens to have.
B. **A killer row needs BOTH conditions where the table says "and"** (§4.4 Over: combined xG
   below `line − 0.6` *and* both over-rates below 50%). One half alone must never veto.
C. **`support` is `None`, never 50** (§4.3), and `c` may only default to 0 because `a` and `b`
   exist — the asymmetry is deliberate and is pinned exactly.
D. **A partial alignment can never veto** (§4.4 property 2, §4.5 row 6): fewer than 4 speaking
   rows or fewer than 2 speaking sources ⇒ `status == "partial"` ⇒ `contradicted is False`,
   while the killer row still shows up in `killerRows` for the audit.
E. **Unmodelled markets and unreadable rows fail open**: `family_of` returns None (never
   raises, never prints) for every id in `allowed_markets` that the frozen FAMILIES tuple does
   not carry, so §4.5 row 1 applies and nothing happens to the board.
F. **Determinism**: the same matrix and source set produce the same dict whatever order the
   source list arrives in (§6.3 independence groups are order-free by construction).
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from .intel_alignment import (
    FAMILIES,
    MIN_SCORED_ROWS,
    align_market,
    build_alignment,
    family_of,
    is_killer_row,
    line_of,
    row_score,
    support_from,
)

_ROOT = Path(__file__).resolve().parents[2]
_PARAMS = _ROOT / "contract" / "method_params.json"
FROZEN_KEYS = {"agree", "contradict", "neutral", "killerRows", "support", "contradicted", "status"}
# The families a goals/possession/context row must never vote on (the corner families are the
# one place a "corners taken" row legitimately speaks).
NON_CORNER_FAMILIES = tuple(f for f in FAMILIES if not f.startswith("corners"))


def _row(key, home=None, away=None, **extra):
    row = {"key": key, "source": "sidecar.stats", "weight": 1.0}
    if home is not None:
        row["home"] = home
    if away is not None:
        row["away"] = away
    row.update(extra)
    return row


def _source(sid, group, weight, market, side, quote, *, kind="prediction", lang="en"):
    return {
        "id": sid,
        "name": sid,
        "lang": lang,
        "kind": kind,
        "independenceGroup": group,
        "weight": weight,
        "claims": [{"market": market, "side": side, "quote": quote}],
    }


def _two_over_sources():
    return [
        _source("whoscored_ru", "whoscored", 0.8, "over 2.5", "for", "over 2.5 expected"),
        _source("forebet", "forebet", 0.7, "over_2.5", "for", "3 goals expected"),
    ]


# The 17-row matrix from §4.4 property 1: exactly three rows are Over 2.5 drivers, fourteen are
# context that must score 0 (possession, shots, cards, corners, table, travel, weather, ...).
OVER_DRIVER_ROWS = [
    _row("goals.scored.pg", 1.9, 1.6),
    _row("xg.for.pg", 1.5, 1.6, source="understat", weight=0.7),
    _row("over.rate.25", 0.68, 0.62, source="footystats", weight=0.7),
]
CONTEXT_ROWS = [
    _row("possession.pct", 55.0, 45.0),
    _row("shots.pg", 13.0, 11.0),
    _row("shots.on.target.pg", 5.0, 4.0),
    _row("cards.pg", 2.1, 1.9),
    _row("fouls.pg", 11.0, 12.5),
    _row("offsides.pg", 1.8, 1.6),
    _row("corners.taken.pg", 6.8, 5.8),
    _row("corners.conceded.pg", 5.1, 6.2),
    _row("league.position.home", 4.0, None),
    _row("ppg.home", 1.9, None),
    _row("form.points.pg", 1.7, None),
    _row("weather.temp", 24.0, None),
    _row("travel.distance", 320.0, None),
    _row("referee.cards.pg", 4.2, None),
]
MATRIX_17 = {"coverageN": 17, "rows": OVER_DRIVER_ROWS + CONTEXT_ROWS}


# ── A. family_of: every allowed id, no exceptions, no printing ──────────────────────────────
def _allowed_market_ids() -> list[str]:
    params = json.loads(_PARAMS.read_text(encoding="utf-8"))
    allowed = params["allowed_markets"]
    ids = list(allowed["ids"])
    for prefix in allowed.get("prefixes", []) + allowed.get("corner_prefixes", []):
        ids.append(f"{prefix}95")          # a concrete rung for a prefix family
    return ids


def test_family_of_maps_every_allowed_market_or_says_none(capsys):
    """Every real id resolves to a known family or to None — never an exception, no output."""
    ids = _allowed_market_ids()
    assert len(ids) > 100            # the guard that the contract file was actually read
    for market_id in ids:
        family = family_of(market_id)
        assert family is None or family in FAMILIES, market_id
    assert capsys.readouterr().out == ""


def test_family_of_the_expected_families():
    assert family_of("ou_o05") == "over"
    assert family_of("ou_o15") == "over"
    assert family_of("ou_o2") == "over"
    assert family_of("ou_o25") == "over"
    assert family_of("ou_o3") == "over"
    assert family_of("ou_o35") == "over"
    assert family_of("ou_u35") == "under"
    assert family_of("ou_u45") == "under"
    assert family_of("btts_yes") == "btts"
    assert family_of("bhu15_no") == "both_halves_under_no"
    assert family_of("orh25") == "team_or_over"
    assert family_of("ora25") == "team_or_over"
    for suffix in ("05", "15", "25", "35"):
        assert family_of(f"tth_o{suffix}") == "team_home_over"
        assert family_of(f"tta_o{suffix}") == "team_away_over"
    assert family_of("cor_t_o95") == "corners_total"
    assert family_of("cor_h_o105") == "corners_home"
    assert family_of("cor_a_o85") == "corners_away"


def test_family_of_leaves_complements_halves_and_1x2_unmodelled():
    """Fail-open, named: the complement / half / 1X2 side of a family is NOT the family."""
    for market_id in (
        "btts_no", "bh_u15", "bh_o15", "fh_o05", "ou_1h_o15", "ou_2h_u15", "tth_1h_o05",
        "tth_2h_o15", "orh25_no", "ord25_no", "cs_h", "cs_1h_a", "dc_1x", "dnb_h", "x12_h",
        "shdc_12", "weh_h", "wbh_a", "wtn_h", "hsh_2h", "btts_1h", "tth_u15", "tta_u25",
        "cor_t_u95", "not_a_market_at_all",
    ):
        assert family_of(market_id) is None, market_id
    assert family_of(None) is None
    assert family_of("") is None
    assert family_of(123) is None            # type: ignore[arg-type]


def test_line_of_reads_the_repo_line_convention():
    assert line_of("ou_o05") == 0.5
    assert line_of("ou_o25") == 2.5
    assert line_of("ou_o2") == 2.0
    assert line_of("ou_u45") == 4.5
    assert line_of("cor_t_o95") == 9.5
    assert line_of("cor_a_o115") == 11.5
    assert line_of("bhu15_no") == 1.5
    assert line_of("btts_yes") is None


# ── B. neutral is first class: the anti-manufactured-votes test ─────────────────────────────
def test_only_three_of_seventeen_rows_speak_to_over_25():
    counts = align_market(
        "over", MATRIX_17, _two_over_sources(), coverage_n=17, line=2.5
    )
    assert counts["agree"] + counts["contradict"] == 3
    assert counts["agree"] + counts["contradict"] <= 3
    assert counts["neutral"] == 14
    assert counts["agree"] == 3


@pytest.mark.parametrize("row", CONTEXT_ROWS)
def test_context_rows_score_zero_for_every_goal_market(row):
    """A possession/shot/card/corner/travel row is not a vote on a goals market (§4.4)."""
    for family in NON_CORNER_FAMILIES:
        assert row_score(family, row, 2.5) == 0, (family, row["key"])


def test_row_score_never_leaves_the_ternary():
    rows = list(MATRIX_17["rows"]) + [
        _row("goals.conceded.pg", 0.4, 1.9),
        _row("scored.rate.home", 0.42, None),
        _row("already.relegated", None, None),
    ]
    for family in FAMILIES:
        for row in rows:
            for line in (None, 0.5, 1.5, 2.5, 9.5):
                assert row_score(family, row, line) in (-1, 0, 1)
    assert row_score("not_a_family", rows[0], 2.5) == 0



# ── C. killer rows: the §4.4 killer column, verbatim ───────────────────────────────────────
def test_corners_killer_is_the_backed_sides_own_taken_rate():
    row = _row("corners.taken.pg", 5.5, 6.2)
    # §4.4: "the backed side's own taken-per-game <= the line"
    assert is_killer_row("corners_home", row, 6.5) is True
    assert is_killer_row("corners_away", row, 6.5) is True
    assert is_killer_row("corners_home", row, 5.0) is False
    # a total is judged on the combined rate, not on one side
    assert is_killer_row("corners_total", row, 6.5) is False
    assert is_killer_row("corners_total", row, 12.0) is True
    # the opponent-corners row is a scoring driver, never a killer
    assert is_killer_row("corners_home", _row("corners.conceded.pg", 5.5, 6.2), 6.5) is False
    assert row_score("corners_home", row, 5.0) == 1
    assert row_score("corners_home", row, 7.0) == -1


def test_btts_killer_needs_either_side_scored_rate_below_50():
    assert is_killer_row("btts", _row("scored.rate.home", 0.72, 0.45), None) is True
    assert is_killer_row("btts", _row("scored.rate.home", 0.45, 0.72), None) is True
    assert is_killer_row("btts", _row("scored.rate.home", 0.72, 0.62), None) is False
    # a concede rate is a driver, not the §4.4 killer
    assert is_killer_row("btts", _row("conceded.rate.home", 0.30, 0.30), None) is False


def test_over_killer_requires_both_stated_conditions():
    """§4.4 writes the Over killer with an "and"; one half alone must never veto."""
    low_xg_only = _row("xg.for.pg", 0.6, 0.7)                    # 1.3 < 2.5 − 0.6
    low_rates_only = _row("over.rate.25", 0.30, 0.35)            # both < 50%
    both = _row("xg.for.pg", 0.6, 0.7, overRate={"home": 0.30, "away": 0.35})
    both_but_one_rate = _row("xg.for.pg", 0.6, 0.7, overRate={"home": 0.55, "away": 0.35})
    assert is_killer_row("over", low_xg_only, 2.5) is False
    assert is_killer_row("over", low_rates_only, 2.5) is False
    assert is_killer_row("over", both, 2.5) is True
    assert is_killer_row("over", both_but_one_rate, 2.5) is False


def test_over_killer_assembles_the_and_across_matrix_rows():
    """The two halves live in different rows, so the conjunction is assembled in the matrix."""
    xg = _row("xg.for.pg", 0.6, 0.7)
    rate = _row("over.rate.25", 0.30, 0.35)
    agree = [_row("goals.scored.pg", 1.9, 1.6)] * 2
    matrix = {"coverageN": 5, "rows": agree + [xg, rate, _row("possession.pct", 55.0, 45.0)]}
    out = align_market("over", matrix, _two_over_sources(), coverage_n=5, line=2.5)
    assert out["killerRows"] == ["xg.for.pg+over.rate.25"]
    assert out["contradicted"] is True
    # with the xG row removed there is no conjunction left, so no killer
    matrix_no_xg = {"coverageN": 4, "rows": agree + [rate, _row("possession.pct", 55.0, 45.0)]}
    out2 = align_market("over", matrix_no_xg, _two_over_sources(), coverage_n=4, line=2.5)
    assert out2["killerRows"] == []


def test_under_killer_is_a_recent_total_above_line_plus_one():
    assert is_killer_row("under", _row("goals.total.pg", 5.2, 3.1), 3.5) is True
    assert is_killer_row("under", _row("goals.total.pg", 2.1, 2.4), 3.5) is False
    assert is_killer_row("under", _row("goals.conceded.pg", 5.2, 3.1), 3.5) is False
    assert row_score("under", _row("goals.conceded.pg", 1.1, 0.9), 3.5) == 1
    # §4.4 "conceded rates low" / "recent totals low": low is FOR the under, high is against
    assert row_score("under", _row("conceded.rate.home", 0.30, 0.35), 3.5) == 1
    assert row_score("under", _row("conceded.rate.home", 0.70, 0.66), 3.5) == -1
    assert row_score("under", _row("goals.total.pg", 2.4, 2.2), 3.5) == 1
    assert row_score("under", _row("goals.total.pg", 4.1, 4.0), 3.5) == -1
    assert row_score("under", _row("low_env", 1.0), 3.5) == 1
    assert row_score("under", _row("low_env", 0.0), 3.5) == -1
    # §4.4 "both attacks' scored rate" — the share form of an Over driver
    assert row_score("over", _row("scored.rate.home", 0.75, 0.66), 2.5) == 1
    # Below the FOR threshold (0.61) AND below the AGAINST threshold (0.39) ⇒ against.
    assert row_score("over", _row("scored.rate.home", 0.30, 0.25), 2.5) == -1
    # INSIDE the dead band (0.39..0.61) is neutral: 0.40 is not evidence against an Over 2.5
    # line, and manufacturing a -1 here is the "17 rows vote 17 times" failure §4.4 property 1
    # exists to prevent.
    assert row_score("over", _row("scored.rate.home", 0.40, 0.35), 2.5) == 0
    # §4.4's Over driver is "both attacks' scored rate" read as a COMBINED total, so a lopsided
    # 2.6 + 0.7 = 3.3 does support Over 2.5 — the split is irrelevant, the sum is the evidence.
    assert row_score("over", _row("goals.scored.pg", 2.6, 0.7), 2.5) == 1
    # A combined total inside the dead band (2.1..2.9 for a 2.5 line) is neutral, not a vote.
    assert row_score("over", _row("goals.scored.pg", 1.3, 0.9), 2.5) == 0


def test_team_and_halves_killers():
    assert is_killer_row("team_home_over", _row("scored.rate.home", 0.20), 0.5) is True
    assert is_killer_row("team_home_over", _row("scored.rate.home", 0.60), 0.5) is False
    assert is_killer_row("team_away_over", _row("failed.to.score.rate", None, 0.60), 0.5) is True
    assert is_killer_row("team_away_over", _row("scored.rate.away", None, 0.30), 0.5) is True
    assert is_killer_row("both_halves_under_no", _row("both.halves.under.rate", 0.60), 1.5) is True
    assert is_killer_row("both_halves_under_no", _row("both.halves.under.rate", 0.40), 1.5) is False
    # the team route of `X or Over 2.5` dies on its own row
    assert is_killer_row("team_or_over", _row("goals.scored.pg", 0.15, 0.20), 2.5) is True
    assert is_killer_row("team_or_over", _row("goals.scored.pg", 1.20, 0.90), 2.5) is False
    # an unknown family or an unreadable row is never a killer
    assert is_killer_row("nope", _row("scored.rate.home", 0.0), 2.5) is False
    assert is_killer_row("btts", {"nokey": 1}, None) is False



# ── D. support_from: the exact asymmetry ───────────────────────────────────────────────────
def test_support_from_is_none_when_a_or_b_is_missing():
    """§4.3: "`None`, never `50`" — no matrix evidence or no source consensus means no number."""
    assert support_from(None, 0.8, 0.5, (0.40, 0.40, 0.20)) is None
    assert support_from(0.9, None, 0.5, (0.40, 0.40, 0.20)) is None
    assert support_from(None, None, None, (0.40, 0.40, 0.20)) is None


def test_support_from_treats_c_none_as_zero_only_because_a_and_b_exist():
    """The pinned asymmetry: `c` is the engine's own group share, so "no applicable group" is a
    stated zero, while a missing `a`/`b` is an absent observation and must stay `None`."""
    assert support_from(0.9, 0.8, None, (0.40, 0.40, 0.20)) == pytest.approx(68.0)
    assert support_from(0.9, 0.8, 0.0, (0.40, 0.40, 0.20)) == pytest.approx(68.0)
    assert support_from(0.9, 0.8, 0.5, (0.40, 0.40, 0.20)) == pytest.approx(78.0)
    assert support_from(0.5, 0.5, 1.0, (0.40, 0.40, 0.20)) == pytest.approx(60.0)
    # malformed weights fall back to the §4.3 defaults rather than rescaling silently
    assert support_from(1.0, 1.0, 1.0, ("x", None, 3)) == pytest.approx(100.0)
    assert support_from(1.0, 1.0, 1.0, None) == pytest.approx(100.0)


def test_support_from_honours_custom_weights():
    assert support_from(1.0, 0.0, 0.0, (1.0, 0.0, 0.0)) == pytest.approx(100.0)
    assert support_from(0.0, 1.0, 0.0, (0.0, 1.0, 0.0)) == pytest.approx(100.0)


# ── E. align_market: frozen keys, statuses, and the veto rules ─────────────────────────────
def test_align_market_returns_exactly_the_frozen_keys():
    out = align_market("over", MATRIX_17, _two_over_sources(), coverage_n=17, line=2.5)
    assert set(out) == FROZEN_KEYS
    assert isinstance(out["agree"], int)
    assert isinstance(out["killerRows"], list)
    assert out["status"] in ("complete", "partial")
    assert out["contradicted"] is False


def _complete_over_matrix():
    """Four rows that speak to Over 2.5, all FOR, so `a == 1.0` with two sources for."""
    return {
        "coverageN": 6,
        "rows": [
            _row("goals.scored.pg", 2.0, 1.8),
            _row("xg.for.pg", 1.7, 1.6, source="understat", weight=0.7),
            _row("over.rate.25", 0.70, 0.66, source="footystats", weight=0.7),
            _row("h2h.over.rate", None, None, value=0.75),
            _row("possession.pct", 55.0, 45.0),
            _row("cards.pg", 2.1, 1.9),
        ],
    }


def test_complete_alignment_needs_four_rows_and_two_sources():
    out = align_market("over", _complete_over_matrix(), _two_over_sources(),
                       coverage_n=6, line=2.5)
    assert out["status"] == "complete"
    assert out["agree"] == 4
    assert out["neutral"] == 2
    # a = 1.0 (all weighted votes FOR), b = 1.0 (two sources FOR), c undefined -> 0.0
    assert out["support"] == pytest.approx(80.0)

    thin = align_market("over", MATRIX_17, _two_over_sources(), coverage_n=17, line=2.5)
    assert thin["agree"] == 3
    assert thin["status"] == "partial"                 # MIN_SCORED_ROWS is 4

    one_source = [_source("whoscored_ru", "whoscored", 0.8, "over 2.5", "for", "over 2.5")]
    lonely = align_market("over", _complete_over_matrix(), one_source,
                          coverage_n=6, line=2.5)
    assert lonely["status"] == "partial"               # fewer than two speaking sources
    assert MIN_SCORED_ROWS == 4                        # pinned to the plan's 4



def test_a_stats_only_source_feeds_a_never_b():
    """§4.4 weighs evidence by class: a stats page is matrix material, not a second opinion."""
    stats_source = {
        "id": "footystats",
        "kind": "stats",
        "independenceGroup": "footystats",
        "weight": 0.7,
        "claims": [{"market": "over 2.5", "side": "for", "quote": "over 2.5 in 8/10"}],
    }
    out = align_market("over", _complete_over_matrix(), [stats_source],
                       coverage_n=6, line=2.5)
    assert out["support"] is None                      # b undefined -> support None
    assert out["status"] == "partial"


def test_partial_can_never_veto():
    """§4.4 property 2 / §4.5 row 6: thin data is recorded, never decisive."""
    rows = [
        _row("scored.rate.home", 0.40),                 # §4.4 BTTS killer
        _row("goals.scored.pg", 1.4, 1.1),
        _row("possession.pct", 55.0, 45.0),
    ]
    one_source = [_source("a", "grp-a", 0.8, "btts_yes", "for", "both score")]
    out = align_market("btts", {"coverageN": 3, "rows": rows}, one_source, coverage_n=3)
    assert out["killerRows"] == ["scored.rate.home"]    # visible for the audit
    assert out["status"] == "partial"
    assert out["contradicted"] is False                 # but it cannot veto


def test_a_killer_row_contradicts_regardless_of_support():
    """§4.3: "contradicted outranks the score" — one killer row, and the support stays high."""
    rows = [
        _row("scored.rate.home", 0.75),
        _row("scored.rate.away", 0.72),
        _row("conceded.rate.home", 0.68),
        _row("conceded.rate.away", 0.66),
        _row("scored.rate.h2h.home", 0.42),             # the killer
    ]
    sources = [
        _source("a", "grp-a", 0.8, "btts_yes", "for", "both score"),
        _source("b", "grp-b", 0.7, "btts yes", "for", "GG expected"),
    ]
    out = align_market("btts", {"coverageN": 5, "rows": rows}, sources, coverage_n=5)
    assert out["status"] == "complete"
    assert out["agree"] == 4 and out["contradict"] == 1
    assert out["support"] is not None and out["support"] >= 60.0
    assert out["killerRows"] == ["scored.rate.h2h.home"]
    assert out["contradicted"] is True


def test_align_market_without_evidence_is_none_and_partial():
    out = align_market("over", {"coverageN": 0, "rows": []}, [], coverage_n=0, line=2.5)
    assert out["support"] is None
    assert out["status"] == "partial"
    assert out["contradicted"] is False
    assert out["agree"] == out["contradict"] == out["neutral"] == 0
    # junk in, no exception out
    assert align_market("over", {}, None, coverage_n=0)["status"] == "partial"
    assert align_market("nope", MATRIX_17, _two_over_sources(), coverage_n=17)["agree"] == 0


def test_independence_groups_cap_b_and_agreeing_pages_do_not_stuff_the_ballot():
    """§6.3 rule 2: one group totals weight 1.0, so four pages of one site are one voice."""
    same_group = [
        _source("whoscored_en", "whoscored", 0.7, "over 2.5", "for", "over 2.5 a"),
        _source("whoscored_ru", "whoscored", 0.8, "over 2.5", "for", "over 2.5 b"),
        _source("whoscored_es", "whoscored", 0.9, "over 2.5", "for", "over 2.5 c"),
        _source("forebet", "forebet", 0.7, "over 2.5", "against", "2 goals max"),
    ]
    out = align_market("over", _complete_over_matrix(), same_group, coverage_n=6, line=2.5)
    # for: min(1.0, 0.7+0.8+0.9) = 1.0 ; against: 0.7  ->  b = 0.5 + 0.5*(0.3/1.7)
    expected_b = 0.5 + 0.5 * (1.0 - 0.7) / (1.0 + 0.7)
    assert out["support"] == pytest.approx(round(100.0 * (0.40 * 1.0 + 0.40 * expected_b), 1))


def test_the_group_cap_reads_both_spellings_and_claim_level_groups():
    """`sources.py` carries ``independence_group``; §4.2 writes ``independenceGroup``."""
    snake = [
        {"id": "whoscored_en", "kind": "prediction", "independence_group": "whoscored",
         "weight": 0.8, "claims": [{"market": "over 2.5", "side": "for", "quote": "a"}]},
        {"id": "whoscored_ru", "kind": "prediction", "independence_group": "whoscored",
         "weight": 0.8, "claims": [{"market": "over 2.5", "side": "for", "quote": "b"}]},
        {"id": "forebet", "kind": "prediction", "independence_group": "forebet",
         "weight": 0.7, "claims": [{"market": "over 2.5", "side": "against", "quote": "c"}]},
    ]
    capped = align_market("over", _complete_over_matrix(), snake, coverage_n=6, line=2.5)
    # for: min(1.0, 0.8 + 0.8) = 1.0 ; against 0.7 -> the two pages are one voice
    assert capped["support"] == pytest.approx(
        round(100.0 * (0.40 + 0.40 * (0.5 + 0.5 * 0.3 / 1.7)), 1)
    )
    # a claim that carries its own group is capped on ITS group
    split = [
        {"id": "aggregator", "kind": "model", "independenceGroup": "agg", "weight": 0.9,
         "claims": [
             {"market": "over 2.5", "side": "for", "quote": "q1", "independence_group": "g1"},
             {"market": "over 2.5", "side": "for", "quote": "q2", "independence_group": "g2"},
             {"market": "over 2.5", "side": "for", "quote": "q3", "independence_group": "g1"},
         ]},
        {"id": "forebet", "kind": "prediction", "independenceGroup": "forebet", "weight": 0.5,
         "claims": [{"market": "over 2.5", "side": "against", "quote": "z"}]},
    ]
    out = align_market("over", _complete_over_matrix(), split, coverage_n=6, line=2.5)
    # for: g1 -> min(1.0, 0.9+0.9)=1.0 ; g2 -> 0.9  => 1.9 ; against 0.5
    expected = 0.5 + 0.5 * (1.9 - 0.5) / (1.9 + 0.5)
    assert out["support"] == pytest.approx(round(100.0 * (0.40 + 0.40 * expected), 1))



# ── F. build_alignment: skip unmapped, deterministic, per-market overrides ─────────────────
def test_build_alignment_skips_unmapped_ids():
    ids = ["ou_o25", "btts_no", "cs_h", "btts_yes", "ou_o25", "cor_h_o95"]
    out = build_alignment(MATRIX_17, _two_over_sources(), ids)
    assert set(out) == {"ou_o25", "btts_yes", "cor_h_o95"}
    for entry in out.values():
        assert set(entry) == FROZEN_KEYS
    # the line came from the id, so the corner row is judged against 9.5
    assert out["cor_h_o95"]["killerRows"] == ["corners.taken.pg"]


def test_build_alignment_is_deterministic_whatever_the_source_order():
    ids = ["ou_o25", "btts_yes", "ou_u35"]
    sources = _two_over_sources() + [
        _source("sportsru", "sportsru", 0.7, "under 3.5", "for", "low-scoring"),
        _source("championat", "championat", 0.6, "under 3.5", "for", "1-1 likely"),
    ]
    first = build_alignment(MATRIX_17, sources, ids)
    assert first == build_alignment(MATRIX_17, list(reversed(sources)), ids)
    assert first == build_alignment(MATRIX_17, sources, ids)
    # a re-ordered matrix is the same evidence: counts identical, `a` unmoved (math.fsum)
    shuffled = dict(MATRIX_17, rows=list(reversed(MATRIX_17["rows"])))
    assert first == build_alignment(shuffled, sources, ids)
    assert first["ou_u35"]["status"] in ("complete", "partial")


def test_build_alignment_accepts_per_market_scalars_and_overrides():
    baseline = build_alignment(MATRIX_17, _two_over_sources(), ["ou_o25"])
    assert baseline["ou_o25"]["support"] == pytest.approx(80.0)
    with_groups = build_alignment(
        MATRIX_17, _two_over_sources(), ["ou_o25"],
        green={"ou_o25": 2}, applicable={"ou_o25": 4},
    )
    assert with_groups["ou_o25"]["support"] == pytest.approx(90.0)   # c = 0.5
    assert build_alignment(MATRIX_17, _two_over_sources(), []) == {}
    assert build_alignment({}, [], ["ou_o25"])["ou_o25"]["support"] is None


# ── G. properties: bounds, accounting, and total behaviour on junk ─────────────────────────
def test_support_is_none_or_within_0_100_and_the_row_accounting_closes():
    rng = random.Random(20261025)
    keys = [row["key"] for row in MATRIX_17["rows"]] + [
        "goals.conceded.pg", "goals.total.pg", "scored.rate.home", "conceded.rate.away",
        "both.halves.under.rate", "never.heard.of.it",
    ]
    sources = _two_over_sources() + [
        _source("sportsru", "sportsru", 0.7, "under 3.5", "for", "low-scoring"),
        _source("totalcorner", "totalcorner", 0.7, "away corners over 9.5", "against", "only 8"),
    ]
    for _ in range(80):
        rows = [
            {
                "key": rng.choice(keys),
                "home": rng.choice([None, round(rng.uniform(0.0, 4.0), 2)]),
                "away": rng.choice([None, round(rng.uniform(0.0, 4.0), 2)]),
                "weight": rng.choice([None, 0.25, 0.7, 1.0]),
            }
            for _ in range(rng.randint(0, 20))
        ]
        family = rng.choice(FAMILIES)
        line = rng.choice([None, 0.5, 1.5, 2.5, 3.5, 9.5])
        out = align_market(
            family, {"coverageN": len(rows), "rows": rows}, sources,
            coverage_n=len(rows), line=line,
        )
        assert set(out) == FROZEN_KEYS
        assert out["support"] is None or 0.0 <= out["support"] <= 100.0
        assert out["agree"] + out["contradict"] + out["neutral"] == len(rows)
        assert out["agree"] + out["contradict"] <= len(rows)
        if out["status"] == "partial":
            assert out["contradicted"] is False


@pytest.mark.parametrize(
    "row",
    [
        {},
        {"key": None, "home": "1.5", "away": True},
        {"key": "goals.scored.pg", "home": None, "away": None},
        {"key": "", "home": 1.0},
        {"key": "over.rate.25", "home": 0.9, "line": "x"},
        {"label": "some label", "value": 3.0},
    ],
)
def test_unreadable_rows_never_raise(row):
    for family in FAMILIES:
        assert row_score(family, row, 2.5) in (-1, 0, 1)
        assert isinstance(is_killer_row(family, row, 2.5), bool)

