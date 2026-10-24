"""[2026-10-24 Q8-A] The anchor path is correct and buys nothing today: ZERO rungs.

THE CLAIM PINNED HERE
    ``market_ladder.ladder_levels`` turns a nested ladder's conditional shares
    into real level probabilities -- but only when a TWO-WAY complement in the
    same book fixes the absolute scale. On the pinned 2026-10-23 feed the books
    that need it do not have one: ids 800054 / 800063 / 800064 / 800065 are
    ONE-SIDED ``N+`` ladders, so every one of their rungs anchors to nothing and
    card settlement may not read them. Corners (id 166) is genuinely two-way,
    but it is quoted one line per book, so it never forms a ladder and never
    needs (or can use) the anchor path at all.

    This file is the "it cannot silently change" half of
    ``docs/evidence/Q8A_ANCHOR_STATUS_2026-10-24.md``: if the feed ever starts
    quoting an Over/Under complement on match cards, or if ``ladder_levels``
    starts anchoring without one, one of these tests fails and names which.

WHY THE SHAPE ASSERTIONS, NOT JUST THE COUNTS
    A count of zero anchors is satisfied by a broken function too. So every book
    is also proved ONE-DIRECTIONAL from the outside: every label is an ``N+``
    threshold, no label is an Over/Under line, and ``ladder_rungs`` returns
    exactly one rung family whose key carries no side word. That is the mechanism
    the anchor needs and does not have -- ``_two_way_anchors`` pairs an ``over``
    with an ``under`` on the same line in the same book, which cannot happen in a
    family that only has ``N+`` labels.

WHAT WOULD UNBLOCK IT (asserted, not assumed)
    ``test_a_complement_on_the_real_book_would_unblock_it`` grafts the missing
    Over/Under pair onto the real 800063 book and requires the anchor to fire, so
    the zero is a fact about the feed rather than a dead branch; the same test
    shows an Over/Under pair at a level the ladder does NOT carry leaves it
    refused. ``test_a_synthetic_two_way_book_anchors`` is the feed-free control.

MEASURED (``.tmp/fixtures/sportybet_2026-10-23.json``, 347 events, 244,729
outcomes) and re-checked on all three committed golden replays:

    id      market name                books  outcomes  label sets  anchors
    800054  Match Shots Outside Box       18        97           9        0
    800063  Match Cards                   29       153           7        0
    800064  Match Cards 1st Half          29       146           3        0
    800065  Match Cards 2nd Half          29       151           4        0
    166     Corners - Over/Under         136       272           7        0 (no ladder)

    800054 is NOT a card book -- it is the shots-outside-box ladder, blocked by
    the identical mechanism. The claim's wording groups it with the card ids;
    this file pins the name so the wording cannot drift unnoticed.
"""
from __future__ import annotations

import gzip
import json
import re
from functools import lru_cache
from pathlib import Path

import pytest

from .market_ladder import (LADDER_ANCHORED_MARGIN_SOURCE, LADDER_MARGIN_SOURCE,
                           PARTITION_BOOKSUM_MAX, detect_ladder, ladder_fair,
                           ladder_levels, ladder_rungs)

ROOT = Path(__file__).resolve().parents[2]

#: The feed the claim was measured on. Same capture under both names (the
#: archive copy is the gzip of this very file), preferred in the faster shape.
PINNED_PATHS = (
    ROOT / ".tmp" / "fixtures" / "sportybet_2026-10-23.json",
    ROOT / ".tmp" / "fixtures" / "archive" / "sportybet_2026-10-23.json.gz",
)
SKIP_REASON = (
    "no pinned 2026-10-23 sidecar on disk: looked for "
    + " and ".join(str(p.relative_to(ROOT)) for p in PINNED_PATHS)
    + " (.tmp/ is gitignored, so this half is local-only)"
)

#: Committed replays: these make the claim testable on a clean checkout.
GOLDEN_DIR = ROOT / "docs" / "evidence" / "golden"
GOLDENS = {
    "2026-10-02": GOLDEN_DIR / "2026-10-02" / "sportybet_sidecar_2026-10-02.trimmed.json.gz",
    "2026-10-03": GOLDEN_DIR / "2026-10-03" / "sportybet_sidecar_2026-10-03.trimmed.json.gz",
    "2026-10-04": GOLDEN_DIR / "2026-10-04" / "sportybet_sidecar_2026-10-04.trimmed.json.gz",
}

CARDS = ("800054", "800063", "800064", "800065")
CORNERS = "166"
PINNED_EVENTS = 347
CARD_NAMES = {
    "800054": "Match Shots Outside Box",
    "800063": "Match Cards",
    "800064": "Match Cards 1st Half",
    "800065": "Match Cards 2nd Half",
}
CORNERS_NAME = "Corners - Over/Under"

#: id -> (books, outcomes, distinct label sets, shares tagged ladder-cumulative,
#:        rungs refused). Refusals == books: the deepest rung of every book.
MEASURED = {
    "800054": (18, 97, 9, 79, 18),
    "800063": (29, 153, 7, 124, 29),
    "800064": (29, 146, 3, 117, 29),
    "800065": (29, 151, 4, 122, 29),
}
MEASURED_CORNERS = (136, 272, 7)   # books, outcomes, distinct label sets
CORNERS_BOOKSUM = (1.054, 1.094)   # measured range, well under the ratio guard

#: ``3+`` / ``12+``: the cumulative shape, and the only shape these books carry.
_PLUS = re.compile(r"\d+\+")
#: ``Over 3.5`` / ``Under 3.5``: the two-way shape an anchor needs.
_LINE_LABEL = re.compile(r"(over|under)\s*(\d+(?:\.\d+)?)")

requires_pinned = pytest.mark.skipif(
    not any(p.is_file() for p in PINNED_PATHS), reason=SKIP_REASON)


# --------------------------------------------------------------------------- #
# loaders and helpers
# --------------------------------------------------------------------------- #
def _load(path: Path) -> dict:
    """A sidecar into the live JSON shape, gzipped or not (the rule
    ``golden.load_golden`` uses, without dragging the replay clock in here)."""
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    return json.loads(path.read_text(encoding="utf-8"))


def _path() -> Path:
    for p in PINNED_PATHS:
        if p.is_file():
            return p
    raise AssertionError(SKIP_REASON)     # only reachable if a skipif is dropped


@lru_cache(maxsize=None)
def _pinned_events() -> tuple:
    return tuple(_load(_path())["events"])


def _label(o: dict) -> str:
    return " ".join(str(o.get("desc") or "").lower().split())


def _books(events, mid: str):
    """Every market instance of ``mid`` in the feed, as ``(market, outcomes)``."""
    for ev in events:
        for m in (ev.get("odds") or {}).get("allMarkets") or []:
            if str(m.get("id") or "").strip() == mid:
                yield m, m.get("outcomes") or []


def _complement_pairs(outcomes) -> dict:
    """Line keys quoting BOTH sides -- the anchor's own precondition, restated.

    Deliberately re-derived here from the labels rather than imported from
    ``market_ladder._two_way_anchors``: if that rule is ever widened (say to
    pair two DIFFERENT lines), this helper does not widen with it, so the
    "nothing to anchor from" claim keeps being measured against the rule the
    evidence doc states.
    """
    seen: dict[tuple, set] = {}
    for o in outcomes:
        if not isinstance(o, dict):
            continue
        m = _LINE_LABEL.fullmatch(_label(o))
        if m is None:
            continue
        key = (str(o.get("marketId") or o.get("market_id") or ""),
               str(o.get("specifier") or ""), float(m.group(2)))
        seen.setdefault(key, set()).add(m.group(1))
    return {k: v for k, v in seen.items() if v == {"over", "under"}}


def _one_sided_plus(mid: str, books) -> None:
    """Require every book of ``mid`` to be a single one-directional ``N+`` ladder."""
    seen = 0
    for market, outs in books:
        seen += 1
        where = f"id {mid} in {market.get('name')!r} spec={market.get('specifier')!r}"
        assert len(outs) >= 2, where
        verdict = detect_ladder(outs)
        assert verdict["kind"] == "cumulative", (where, verdict["reason"])

        descs = [_label(o) for o in outs]
        assert all(_PLUS.fullmatch(d) for d in descs), where
        assert not any(_LINE_LABEL.fullmatch(d) for d in descs), where
        assert _complement_pairs(outs) == {}, where

        rungs = ladder_rungs(outs, str(outs[0].get("desc")))
        assert rungs is not None, where
        assert len(rungs) == len(outs), where
        assert {r.desc for r in rungs} == {o.get("desc") for o in outs}, where
        keys = {r.key for r in rungs}
        assert len(keys) == 1, (where, keys)
        (mkt_id, side, style) = next(iter(keys))
        # The id component is "" on a real feed (outcomes do not repeat their
        # market's id; hand-built fixtures do), so both shapes are acceptable.
        # What matters is the other two: no per-team side word, and the ``N+``
        # label style -- one direction, which is the direction an anchor would
        # have to complement and cannot.
        assert (mkt_id, side, style) in (("", "", "plus"), (mid, "", "plus")), where
    assert seen, f"no book of id {mid} in this feed"


def _count_anchors(books) -> int:
    """Rungs for which ``ladder_levels`` recovers a distribution -- must be 0."""
    return sum(ladder_levels(outs, str(o.get("desc"))) is not None
               for _, outs in books for o in outs)


# --------------------------------------------------------------------------- #
# (a) the pinned feed: the claim, measured
# --------------------------------------------------------------------------- #
def test_the_skip_reason_names_every_place_we_look():
    """``skip cleanly with an explicit reason`` -- the reason has to say WHERE.

    A skip that says "fixture missing" makes a reader guess; this one names both
    candidate paths and the reason they are not in the repo.
    """
    for p in PINNED_PATHS:
        assert str(p.relative_to(ROOT)) in SKIP_REASON
    assert ".tmp/" in SKIP_REASON and "gitignored" in SKIP_REASON


@requires_pinned
def test_the_pinned_feed_is_the_one_the_claim_was_measured_on():
    """Guards the numbers below: a re-scrape into the same filename must fail
    here rather than quietly re-baseline the claim."""
    assert _path() in PINNED_PATHS
    assert len(_pinned_events()) == PINNED_EVENTS

    for mid, (books, outcomes, *_rest) in MEASURED.items():
        got = list(_books(_pinned_events(), mid))
        assert len(got) == books, mid
        assert sum(len(o) for _, o in got) == outcomes, mid
        assert {m.get("name") for m, _ in got} == {CARD_NAMES[mid]}, mid

    corners = list(_books(_pinned_events(), CORNERS))
    assert len(corners) == MEASURED_CORNERS[0]
    assert sum(len(o) for _, o in corners) == MEASURED_CORNERS[1]
    assert {m.get("name") for m, _ in corners} == {CORNERS_NAME}


@pytest.mark.parametrize("mid", CARDS, ids=CARDS)
@requires_pinned
def test_every_book_is_a_one_sided_plus_ladder(mid):
    """The mechanism: one rung family, one direction, no complement to be had.

    This is what makes the zero anchors a property of the feed. A book carrying
    ``3+ 4+ 5+`` AND ``Over 3.5 / Under 3.5`` would pass the arithmetic in
    ``ladder_levels`` -- it fails the shape assertions here instead.
    """
    _one_sided_plus(mid, list(_books(_pinned_events(), mid)))


@pytest.mark.parametrize("mid", CARDS, ids=CARDS)
@requires_pinned
def test_the_book_contributes_zero_anchors(mid):
    """``ladder_levels`` recovers nothing for any rung of any real book."""
    books = list(_books(_pinned_events(), mid))
    assert _count_anchors(books) == 0

    for _market, outs in books:
        for o in outs:
            assert ladder_levels(outs, str(o.get("desc"))) is None, (
                f"{mid} {o.get('desc')!r} anchored: the feed gained a complement "
                "and card settlement may have been unblocked -- re-measure "
                "docs/evidence/Q8A_ANCHOR_STATUS_2026-10-24.md"
            )


@pytest.mark.parametrize("mid", CARDS, ids=CARDS)
@requires_pinned
def test_no_card_ladder_value_can_be_mistaken_for_a_probability(mid):
    """Every returned share is tagged ``ladder-cumulative``; the deepest rung is
    refused. Neither is ``ladder-anchored``, and neither is a two-way de-vig."""
    tagged = refused = 0
    for _market, outs in _books(_pinned_events(), mid):
        descs = [str(o.get("desc")) for o in outs]
        assert len(descs) > 1
        for d in descs:
            fair = ladder_fair(outs, d)
            if fair is None:
                refused += 1
                # only the deepest rung may be refused: its share is 1.0 by
                # construction and is not a probability of anything
                assert d == descs[-1], (mid, d, "a non-anchor rung was refused")
                continue
            tagged += 1
            assert fair["marginSource"] == LADDER_MARGIN_SOURCE, (mid, d, fair)
            assert fair["marginSource"] != LADDER_ANCHORED_MARGIN_SOURCE
            assert fair["marginSource"] not in ("de-vig", "dc-trio")
            assert 0.0 < fair["q"] < 1.0, (mid, d, fair["q"])
    books, _outcomes, _sets, want_tagged, want_refused = MEASURED[mid]
    assert (tagged, refused) == (want_tagged, want_refused)
    assert refused == books


@requires_pinned
def test_corners_is_two_way_but_never_forms_a_ladder():
    """id 166 IS a partition -- one line per book, two outcomes, booksum ~1.06.

    It therefore de-vigs on the existing path already, and there is no ladder in
    it for an anchor to lift: ``ladder_rungs`` has nothing to group because a
    book carries a single line. Both halves of the claim, measured.
    """
    books = list(_books(_pinned_events(), CORNERS))
    assert len(books) == MEASURED_CORNERS[0]
    sums: list[float] = []
    labels: set[tuple] = set()
    for market, outs in books:
        where = f"166 spec={market.get('specifier')!r}"
        assert len(outs) == 2, where
        sides = [_LINE_LABEL.fullmatch(_label(o)) for o in outs]
        assert all(sides), where
        assert {s.group(1) for s in sides} == {"over", "under"}, where
        assert len({float(s.group(2)) for s in sides}) == 1, where   # ONE line
        assert _complement_pairs(outs), where                        # it IS two-way

        booksum = sum(1.0 / float(o["odds"]) for o in outs)
        sums.append(booksum)
        assert booksum <= PARTITION_BOOKSUM_MAX, where
        assert detect_ladder(outs)["kind"] == "partition", where
        assert ladder_rungs(outs) is None, where
        assert ladder_rungs(outs, str(outs[0].get("desc"))) is None, where
        for o in outs:
            assert ladder_fair(outs, str(o.get("desc"))) is None, where
        labels.add(tuple(sorted(_label(o) for o in outs)))

    assert (min(sums), max(sums)) == pytest.approx(CORNERS_BOOKSUM, abs=1e-3)
    assert len(labels) == MEASURED_CORNERS[2]


@requires_pinned
def test_no_over_under_book_in_the_feed_can_be_a_ladder():
    """Why 166 never ladders is a rule of the feed, not a reading of today's file:
    every book that quotes both sides quotes exactly ONE line (2 outcomes). A
    ladder needs >= 2 rising rungs in the same book, so no two-way book in this
    feed can ever be one -- and the four N+ books quote no Over/Under at all."""
    two_way = 0
    card_two_way = 0
    for event in _pinned_events():
        for m in (event.get("odds") or {}).get("allMarkets") or []:
            outs = m.get("outcomes") or []
            sides = {mm.group(1) for o in outs
                     if (mm := _LINE_LABEL.fullmatch(_label(o))) is not None}
            if sides != {"over", "under"}:
                continue
            two_way += 1
            card_two_way += int(str(m.get("id") or "").strip() in CARDS)
            assert len(outs) == 2, (m.get("id"), m.get("specifier"))
            assert ladder_rungs(outs) is None, (m.get("id"), m.get("specifier"))
    assert two_way == 12174
    assert card_two_way == 0, "a card id started quoting an Over/Under book"


# --------------------------------------------------------------------------- #
# (b) the controls: the zero is the feed's, not the function's
# --------------------------------------------------------------------------- #
LEVELS = [3, 4, 5, 6, 7, 8]
P = [0.62, 0.42, 0.25, 0.13, 0.06, 0.02]
LADDER_MARGIN = 1.10
ANCHOR_MARGIN = 1.05


def _synthetic_book(with_complement: bool = True, line: float = 2.5) -> list[dict]:
    """The real 800063 shape (``3+``..``8+``) plus the complement it lacks."""
    out = [{"marketId": "800063", "desc": f"{n}+", "odds": 1.0 / (LADDER_MARGIN * p)}
           for n, p in zip(LEVELS, P)]
    if with_complement:
        p = P[LEVELS.index(int(line) + 1)]      # "Over 2.5" means "3 or more"
        out += [{"marketId": "800063x", "specifier": f"total={line:g}",
                 "desc": f"Over {line:g}", "odds": 1.0 / (ANCHOR_MARGIN * p)},
                {"marketId": "800063x", "specifier": f"total={line:g}",
                 "desc": f"Under {line:g}", "odds": 1.0 / (ANCHOR_MARGIN * (1 - p))}]
    return out


def test_a_synthetic_two_way_book_anchors():
    """Feed-free control: the same ladder DOES anchor when a complement exists."""
    assert ladder_levels(_synthetic_book(with_complement=False), "3+") is None

    got = ladder_levels(_synthetic_book(), "3+")
    assert got is not None
    assert got["levels"] == LEVELS
    for value, want in zip(got["q"], P):
        assert abs(value - want) < 1e-9
    assert got["marginSource"] == LADDER_ANCHORED_MARGIN_SOURCE
    deepest = ladder_fair(_synthetic_book(), "8+")
    assert deepest["marginSource"] == LADDER_ANCHORED_MARGIN_SOURCE
    assert abs(deepest["q"] - P[-1]) < 1e-9


@requires_pinned
def test_a_complement_on_the_real_book_would_unblock_it():
    """Graft the missing pair onto the real 800063 book. At a level the ladder
    carries it anchors; at one it does not carry, it still refuses. So the zero
    is "the feed quotes no complement" -- a settlement blocker with a name, not
    a bug in the anchor."""
    market, outs = max(_books(_pinned_events(), "800063"), key=lambda b: len(b[1]))
    descs = [str(o.get("desc")) for o in outs]
    levels = [int(d.strip().rstrip("+")) for d in descs]
    assert levels == list(range(levels[0], levels[0] + len(levels)))
    assert _count_anchors([(market, outs)]) == 0
    assert ladder_fair(outs, descs[-1]) is None

    line = levels[0] - 0.5                        # the shallowest rung's own level
    p = 0.5
    carried = list(outs) + [
        {"desc": f"Over {line:g}", "odds": 1.0 / (ANCHOR_MARGIN * p)},
        {"desc": f"Under {line:g}", "odds": 1.0 / (ANCHOR_MARGIN * (1.0 - p))},
    ]
    got = ladder_levels(carried, descs[0])
    assert got is not None, "a two-way complement on a carried level must anchor"
    assert got["levels"] == levels
    assert got["anchor"]["level"] == levels[0]
    assert got["marginSource"] == LADDER_ANCHORED_MARGIN_SOURCE
    q = got["q"]
    assert all(0.0 < v <= 1.0 for v in q)
    assert all(a >= b for a, b in zip(q, q[1:])), "P(>=n+1) > P(>=n) is impossible"
    deepest = ladder_fair(carried, descs[-1])
    assert deepest is not None and 0.0 < deepest["q"] < 1.0
    assert deepest["marginSource"] == LADDER_ANCHORED_MARGIN_SOURCE

    above = levels[-1] + 1.5                      # a line ABOVE the ladder's top
    uncarried = list(outs) + [
        {"desc": f"Over {above:g}", "odds": 1.0 / (ANCHOR_MARGIN * p)},
        {"desc": f"Under {above:g}", "odds": 1.0 / (ANCHOR_MARGIN * (1.0 - p))},
    ]
    assert ladder_levels(uncarried, descs[0]) is None


# --------------------------------------------------------------------------- #
# clean-checkout coverage: the shape holds on every committed replay too
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("day", sorted(GOLDENS))
def test_the_one_sidedness_holds_on_the_committed_replays(day):
    """``.tmp/`` is gitignored, so the same claim is re-checked over the frozen
    replays that ship with the repo. No counts here on purpose -- those files
    pin the golden board elsewhere and their book counts are not this claim.
    What must hold on every one of them is the SHAPE, and zero anchors."""
    path = GOLDENS[day]
    if not path.is_file():
        pytest.skip(f"committed golden replay {path.name} is not present")
    events = _load(path)["events"]
    for mid in CARDS:
        books = list(_books(events, mid))
        _one_sided_plus(mid, books)
        assert _count_anchors(books) == 0, (day, mid)
        tagged = set()
        for _market, outs in books:
            for o in outs:
                fair = ladder_fair(outs, str(o.get("desc")))
                if fair is not None:
                    tagged.add(fair["marginSource"])
        assert tagged == {LADDER_MARGIN_SOURCE}, (day, mid, tagged)
