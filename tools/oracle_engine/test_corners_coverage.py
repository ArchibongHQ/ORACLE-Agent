"""[2026-10-24 corners coverage] The three line/id holes, measured and pinned.

WHY THIS FILE EXISTS
    ``docs/evidence/CORNERS_COVERAGE_2026-10-24.md`` measured the largest
    recoverable coverage hole in ``market_map`` and closed exactly as much of it
    as ``contract/market_types.json`` can carry. The contract is GENERATED from
    ``packages/engine/src/marketsV3/marketTypes.ts`` and is not editable from the
    Python side, so the work splits in two.

    RECOVERED (a contract word already existed for every one of these)
      a) ids 900300 / 900301 -- Home / Away Team Total Corners -- had NO mapping
         branch at all. They now name ``corners_{home,away}_over_{1_5..6_5}``,
         the entire team-corner Over set the contract carries.
      b) ``_TEAM_LINES`` was (0.5, 1.5) and refused every team-total line the
         feed quotes above 1.5. 2.5 / 3.5 are now admitted, so ids 19 / 20 can
         name ``team_{home,away}_over{25,35}``.
      c) ``_CORNER_LINES`` was 7.5-11.5 -- the contract's UNDER set -- and so
         refused id 166's 6.5 and 12.5 over legs whose words exist. The line set
         is now 5.5-12.5, the union of the contract's two sides.

    STILL BLOCKED BY THE CONTRACT (measured, listed, pinned below)
      * every team-corner Under (no ``corners_*_under_*`` word) -- 335 outcomes
        on the pinned slate;
      * team-corner Over OUTSIDE 1.5-6.5 -- 37 outcomes (home 7.5-12.5 = 31;
        away 0.5 = 1 and 7.5-8.5 = 5);
      * team-total Under 2.5 / 3.5 (no ``team_*_under25`` / ``_under35``) -- 494;
      * team-total 4.5 / 5.5 on BOTH sides (no ``team_*_over45``/``over55``) -- 60;
      * corner Under 6.5 / 12.5 (no ``corners_under_6_5`` / ``_12_5``) -- 11.
      Total still blocked across these five ids: 937 outcomes.

    The numbers below are MEASURED on the pinned 2026-10-23 sidecar and on both
    committed golden sidecars, never estimated. ``claims.py`` was not touched, so
    it refuses exactly what it refused before; the only types whose SHIPPABLE
    status can move are six words that were already in the claim table -- the four
    team-total Over words plus ``corners_over_6_5`` / ``corners_over_12_5``, whose
    claim existed but which no outcome could reach (they were dead types) -- so
    shippable moves 92 -> 98 while all twelve team-corner words stay
    named-but-unmodelled.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from . import claims
from .contract import load_market_types
from .golden import GOLDEN_DIR, GOLDEN_SIDECAR_PATH, load_golden
from .market_map import map_market

ROOT = Path(__file__).resolve().parents[2]
REPARSED_PATH = GOLDEN_DIR / "sportybet_sidecar_2026-10-02.reparsed.json.gz"
LIVE_SIDECAR = ROOT / ".tmp" / "fixtures" / "sportybet_2026-10-23.json"

HOME_CORNERS_ID, AWAY_CORNERS_ID = "900300", "900301"
TOTAL_CORNERS_ID = "166"
TEAM_TOTALS = {"19": "home", "20": "away"}
WATCHED_IDS = (TOTAL_CORNERS_ID, HOME_CORNERS_ID, AWAY_CORNERS_ID, "19", "20")

TYPES = load_market_types()


def _dot(line: float) -> str:
    """``2.5`` -> ``2_5`` (the contract's corner spelling)."""
    return f"{line:g}".replace(".", "_")


# --------------------------------------------------------------------------- #
# (a) the two ids that had no branch at all
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("mid,team", [(HOME_CORNERS_ID, "home"), (AWAY_CORNERS_ID, "away")])
@pytest.mark.parametrize("line", [1.5, 2.5, 3.5, 4.5, 5.5, 6.5])
def test_team_corner_over_lines_name_the_contracts_team_over_type(mid, team, line):
    mm = map_market(mid, f"total={line:g}", f"Over {line:g}")
    want = f"corners_{team}_over_{_dot(line)}"
    assert (mm.market_type, mm.side, mm.line) == (want, "over", line), mm
    assert mm.unshippable_reason is None
    # and the word really is the contract's, on the team the id claims
    assert TYPES[want]["side"] == team, TYPES[want]
    assert TYPES[want]["underLeg"] is False


def test_the_side_comes_from_the_id_never_from_the_desc():
    """Both books spell their outcomes ``Over 2.5``. The team is in the ID, so two
    ids with the same specifier and desc must produce two different types."""
    h = map_market(HOME_CORNERS_ID, "total=2.5", "Over 2.5")
    a = map_market(AWAY_CORNERS_ID, "total=2.5", "Over 2.5")
    assert h.market_type == "corners_home_over_2_5"
    assert a.market_type == "corners_away_over_2_5"


def test_no_team_corner_word_in_the_contract_is_left_unreachable():
    """Every ``corners_{home,away}_over_N_5`` the contract carries is named by its
    own id at its own line -- the hole was the mapping, not the vocabulary."""
    words = {t for t in TYPES
             if t.startswith(("corners_home_over_", "corners_away_over_"))}
    assert len(words) == 12, sorted(words)
    for mid, team in ((HOME_CORNERS_ID, "home"), (AWAY_CORNERS_ID, "away")):
        for w in sorted(x for x in words if f"_{team}_" in x):
            line = float(w.rsplit("_", 2)[1] + "." + w.rsplit("_", 1)[1])
            mm = map_market(mid, f"total={line:g}", f"Over {line:g}")
            assert mm.market_type == w, (mid, w, mm)


@pytest.mark.parametrize("mid", [HOME_CORNERS_ID, AWAY_CORNERS_ID])
@pytest.mark.parametrize("line", [1.5, 2.5, 3.5, 4.5, 5.5, 6.5])
def test_team_corner_under_is_refused_by_name_not_by_line(mid, line):
    """No ``corners_*_under_*`` word exists at any line, so the refusal must say
    the SIDE is missing rather than pretend the line is the problem."""
    mm = map_market(mid, f"total={line:g}", f"Under {line:g}")
    assert mm.market_type is None
    assert mm.unshippable_reason == f"no_contract_type:{mid}:under_team_corners"


@pytest.mark.parametrize("mid,line", [(HOME_CORNERS_ID, 7.5), (HOME_CORNERS_ID, 9.5),
                                      (HOME_CORNERS_ID, 12.5), (AWAY_CORNERS_ID, 0.5),
                                      (AWAY_CORNERS_ID, 7.5), (AWAY_CORNERS_ID, 8.5)])
def test_team_corner_lines_outside_the_contract_are_refused_not_widened(mid, line):
    mm = map_market(mid, f"total={line:g}", f"Over {line:g}")
    assert mm.market_type is None
    assert mm.unshippable_reason == f"no_contract_type:{mid}:total={line:g}"


@pytest.mark.parametrize("args,reason", [
    ((HOME_CORNERS_ID, "total=2.5", "Over 3.5"), "spec_desc_mismatch:900300"),
    ((HOME_CORNERS_ID, None, "Over 2.5"), "bad_specifier:900300"),
    ((HOME_CORNERS_ID, "total=x", "Over 2.5"), "bad_specifier:900300"),
    ((AWAY_CORNERS_ID, "total=2.5", "banana"), "unresolved_outcome:900301"),
])
def test_malformed_team_corner_input_is_refused_never_guessed(args, reason):
    mm = map_market(*args)
    assert mm.market_type is None and mm.unshippable_reason == reason, mm


# --------------------------------------------------------------------------- #
# (b) _TEAM_LINES widened to 2.5 / 3.5
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("mid,team", sorted(TEAM_TOTALS.items()))
@pytest.mark.parametrize("line,digits", [(2.5, "25"), (3.5, "35")])
def test_team_total_over_25_and_35_name_their_contract_type(mid, team, line, digits):
    mm = map_market(mid, f"total={line:g}", f"Over {line:g}")
    want = f"team_{team}_over{digits}"
    assert (mm.market_type, mm.side, mm.line) == (want, "over", line), mm
    assert TYPES[want]["side"] == team


@pytest.mark.parametrize("mid", sorted(TEAM_TOTALS))
@pytest.mark.parametrize("line,digits", [(2.5, "25"), (3.5, "35")])
def test_team_total_under_25_and_35_keep_the_exact_refusal_they_had(mid, line, digits):
    """Before the widening these legs were refused by the LINE SET with
    ``total=<line>``; they are refused with the same string today, now by the
    vocabulary. Widening a line must never make an unworded bet nameable."""
    team = TEAM_TOTALS[mid]
    assert f"team_{team}_under{digits}" not in TYPES
    mm = map_market(mid, f"total={line:g}", f"Under {line:g}")
    assert mm.market_type is None
    assert mm.unshippable_reason == f"no_contract_type:{mid}:total={line:g}"


@pytest.mark.parametrize("mid", sorted(TEAM_TOTALS))
@pytest.mark.parametrize("line", [4.5, 5.5])
@pytest.mark.parametrize("direction", ["Over", "Under"])
def test_team_total_4_5_and_5_5_stay_refused_on_both_sides(mid, line, direction):
    mm = map_market(mid, f"total={line:g}", f"{direction} {line:g}")
    assert mm.market_type is None
    assert mm.unshippable_reason == f"no_contract_type:{mid}:total={line:g}"


@pytest.mark.parametrize("mid,team", sorted(TEAM_TOTALS.items()))
def test_the_team_total_lines_that_already_mapped_are_untouched(mid, team):
    """Additive-only: 0.5 / 1.5 produce exactly the types they produced before."""
    for line, digits in ((0.5, "05"), (1.5, "15")):
        up = map_market(mid, f"total={line:g}", f"Over {line:g}")
        dn = map_market(mid, f"total={line:g}", f"Under {line:g}")
        assert (up.market_type, up.side, up.line) == (f"team_{team}_over{digits}", "over", line)
        assert (dn.market_type, dn.side, dn.line) == (f"team_{team}_under{digits}", "under", line)


# --------------------------------------------------------------------------- #
# (c) _CORNER_LINES widened to 5.5-12.5
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("line", [6.5, 12.5])
def test_total_corner_over_6_5_and_12_5_name_the_word_that_already_existed(line):
    mm = map_market(TOTAL_CORNERS_ID, f"total={line:g}", f"Over {line:g}")
    want = f"corners_over_{_dot(line)}"
    assert (mm.market_type, mm.side, mm.line) == (want, "over", line), mm
    assert TYPES[want]["underLeg"] is False


@pytest.mark.parametrize("line", [6.5, 12.5])
def test_total_corner_under_6_5_and_12_5_stay_refused_with_their_old_string(line):
    assert f"corners_under_{_dot(line)}" not in TYPES
    mm = map_market(TOTAL_CORNERS_ID, f"total={line:g}", f"Under {line:g}")
    assert mm.market_type is None
    assert mm.unshippable_reason == f"no_contract_type:{TOTAL_CORNERS_ID}:total={line:g}"


def test_corner_over_5_5_is_admitted_although_this_slate_does_not_quote_it():
    """``corners_over_5_5`` is a contract word; the line set is the contract's set,
    not the set this slate happens to quote. Admitting it recovers zero outcomes
    (see the evidence doc) and removes a refusal that would name a gap which does
    not exist."""
    mm = map_market(TOTAL_CORNERS_ID, "total=5.5", "Over 5.5")
    assert mm.market_type == "corners_over_5_5", mm


def test_every_total_corner_word_in_the_contract_is_reachable_at_its_line():
    words = {t for t in TYPES
             if t.startswith("corners_") and not t.startswith(("corners_home_", "corners_away_"))}
    assert len(words) == 13, sorted(words)          # 8 Over + 5 Under
    for w in sorted(words):
        line = float(w.rsplit("_", 2)[1] + "." + w.rsplit("_", 1)[1])
        direction = "Over" if "_over_" in w else "Under"
        mm = map_market(TOTAL_CORNERS_ID, f"total={line:g}", f"{direction} {line:g}")
        assert mm.market_type == w, (w, mm)


# --------------------------------------------------------------------------- #
# the whole still-blocked list, by name (this is the evidence doc's table)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("mid,spec,desc,reason", [
    # corners, total (166): the contract has no Under word at 6.5 / 12.5
    ("166", "total=6.5", "Under 6.5", "no_contract_type:166:total=6.5"),
    ("166", "total=12.5", "Under 12.5", "no_contract_type:166:total=12.5"),
    # team totals (19 / 20): Under 2.5 / 3.5 and every 4.5 / 5.5 line
    ("19", "total=2.5", "Under 2.5", "no_contract_type:19:total=2.5"),
    ("19", "total=3.5", "Under 3.5", "no_contract_type:19:total=3.5"),
    ("19", "total=4.5", "Over 4.5", "no_contract_type:19:total=4.5"),
    ("19", "total=5.5", "Under 5.5", "no_contract_type:19:total=5.5"),
    ("20", "total=2.5", "Under 2.5", "no_contract_type:20:total=2.5"),
    ("20", "total=3.5", "Under 3.5", "no_contract_type:20:total=3.5"),
    ("20", "total=4.5", "Under 4.5", "no_contract_type:20:total=4.5"),
    # team corners: no Under word at any line, no Over word above 6.5
    ("900300", "total=2.5", "Under 2.5", "no_contract_type:900300:under_team_corners"),
    ("900300", "total=7.5", "Over 7.5", "no_contract_type:900300:total=7.5"),
    ("900301", "total=6.5", "Under 6.5", "no_contract_type:900301:under_team_corners"),
    ("900301", "total=0.5", "Over 0.5", "no_contract_type:900301:total=0.5"),
])
def test_every_still_blocked_shape_has_a_named_reason(mid, spec, desc, reason):
    mm = map_market(mid, spec, desc)
    assert mm.market_type is None and mm.unshippable_reason == reason, mm


def test_the_map_never_invents_a_type_outside_the_contract():
    """Sweep every line these ids could plausibly quote, both sides."""
    for mid in WATCHED_IDS:
        for half in range(1, 30):
            line = half / 2
            for direction in ("Over", "Under"):
                mm = map_market(mid, f"total={line:g}", f"{direction} {line:g}")
                assert (mm.market_type is None) != (mm.unshippable_reason is None), mm
                if mm.market_type:
                    assert mm.market_type in TYPES, (mid, line, mm)


# --------------------------------------------------------------------------- #
# claims.py was NOT edited: it refuses exactly what it refused before
# --------------------------------------------------------------------------- #
def test_the_corner_words_this_change_adds_are_still_refused_a_claim():
    """The 12 team-corner types become NAMED. They must stay UNMODELLED, because
    ``claims.py``'s count table has no team-corner pattern -- so naming them cannot
    create a leg any tally would vote on."""
    words = sorted(t for t in TYPES
                   if t.startswith(("corners_home_over_", "corners_away_over_")))
    assert len(words) == 12, words
    for t in words:
        assert claims.uncomputable_reason(t) == "unknown_market_type", t


def test_the_types_this_change_makes_shippable_are_exactly_six():
    """Shippable = modelled AND gradeable, and the census measured 92 -> 98.

    Six words, in two classes, and both were ALREADY in the claim table -- this
    change moves what the MAP can reach, not what the model can say:
      * ``team_{home,away}_over{25,35}`` -- 4, named for the first time;
      * ``corners_over_6_5`` / ``corners_over_12_5`` -- 2, contract words with a
        claim that no outcome could reach before (they were DEAD types).
    """
    for t in ("team_home_over25", "team_away_over25", "team_home_over35", "team_away_over35"):
        assert claims.uncomputable_reason(t) is None, t
        assert claims.settle_gate_reason(t) is None, t
        assert TYPES[t]["underLeg"] is False, t
    for t in ("corners_over_6_5", "corners_over_12_5"):
        assert claims.uncomputable_reason(t) is None, t
        assert claims.settle_gate_reason(t) is None, t
        assert TYPES[t]["underLeg"] is False, t
    # and the team-corner words are graded but never modelled, so they stay out
    for t in ("corners_home_over_2_5", "corners_away_over_6_5"):
        assert claims.settle_gate_reason(t) is None
        assert claims.uncomputable_reason(t) is not None


# --------------------------------------------------------------------------- #
# "the total named count moved by exactly the number claimed"
# --------------------------------------------------------------------------- #
#: Measured on BOTH committed golden sidecars (identical numbers on each).
#: id -> (outcomes, named_before, named_now). The no-branch ids go 0 -> 56/67;
#: the widened line sets recover 125 + 98 + 9; total 355.
GOLDEN_EXPECT = {
    "19":     (712, 450, 575),
    "20":     (696, 488, 586),
    "166":    (142, 124, 133),
    "900300": (134, 0, 56),
    "900301": (138, 0, 67),
}
#: Measured on the pinned 2026-10-23 live sidecar (244,729 outcomes).
LIVE_EXPECT = {
    "19":     (1464, 890, 1153),
    "20":     (1392, 918, 1149),
    "166":    (272, 250, 261),
    "900300": (340, 0, 139),
    "900301": (330, 0, 159),
}
GOLDEN_RECOVERED = 355
LIVE_RECOVERED = 803


def _newly_recoverable(mid: str, side: str | None, line: float | None) -> bool:
    """The shapes this change newly names -- restated from the rule, not from the
    implementation, so a later widening cannot ride on these pins unnoticed."""
    if line is None:
        return False
    if mid in (HOME_CORNERS_ID, AWAY_CORNERS_ID):
        return side == "over" and 1.5 - 1e-9 <= line <= 6.5 + 1e-9
    if mid in TEAM_TOTALS:
        return side == "over" and any(abs(line - x) < 1e-9 for x in (2.5, 3.5))
    if mid == TOTAL_CORNERS_ID:
        return side == "over" and any(abs(line - x) < 1e-9 for x in (5.5, 6.5, 12.5))
    return False


def _measure(events) -> dict[str, tuple[int, int, int]]:
    """{id: (outcomes, named_before, named_now)} over the watched ids."""
    per: dict[str, list[int]] = {}
    for ev in events:
        home, away = ev.get("home"), ev.get("away")
        for m in (ev.get("odds") or {}).get("allMarkets") or []:
            mid = str(m.get("id") or "").strip()
            if mid not in GOLDEN_EXPECT:
                continue
            row = per.setdefault(mid, [0, 0, 0])
            for o in m.get("outcomes") or []:
                mm = map_market(mid, m.get("specifier"), o.get("desc") or "",
                                market_name=m.get("name"), home=home, away=away)
                row[0] += 1
                if mm.market_type:
                    row[2] += 1
                    if not _newly_recoverable(mid, mm.side, mm.line):
                        row[1] += 1
    return {k: tuple(v) for k, v in per.items()}


@pytest.mark.parametrize("path", [GOLDEN_SIDECAR_PATH, REPARSED_PATH],
                         ids=["trimmed", "reparsed"])
def test_the_named_count_moved_by_exactly_355_on_a_golden_sidecar(path):
    got = _measure(load_golden(path)["events"])
    assert got == GOLDEN_EXPECT, {k: (got.get(k), v) for k, v in GOLDEN_EXPECT.items()
                                  if got.get(k) != v}
    before = sum(v[1] for v in got.values())
    now = sum(v[2] for v in got.values())
    assert (before, now, now - before) == (1062, 1417, GOLDEN_RECOVERED)


@pytest.mark.skipif(not LIVE_SIDECAR.is_file(),
                    reason="no pinned 2026-10-23 sidecar in .tmp/ (gitignored)")
def test_the_named_count_moved_by_exactly_803_on_the_pinned_slate():
    """The claim the evidence doc makes, re-measured. The change is local to these
    five ids -- no other id's branch and no other line set moved -- so the
    whole-slate named total moves by exactly the sum of these deltas:
    20,390 -> 21,193."""
    doc = json.loads(LIVE_SIDECAR.read_text(encoding="utf-8"))
    got = _measure(doc["events"])
    assert got == LIVE_EXPECT, {k: (got.get(k), v) for k, v in LIVE_EXPECT.items()
                                if got.get(k) != v}
    before = sum(v[1] for v in got.values())
    now = sum(v[2] for v in got.values())
    assert (before, now, now - before) == (2058, 2861, LIVE_RECOVERED)
    assert 20390 + LIVE_RECOVERED == 21193

