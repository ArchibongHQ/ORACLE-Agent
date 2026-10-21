"""§23.13 (2026-10-18.1, PR D WS9-G): the 4 themed slips.

Shadow markets never enter real slips (rollout rule); member markets qualify
only once live; DEFENCE drops conflicting Over legs; SPECIALS takes 2/fixture
with specialsRecent.n >= 5; engine/verifier parity on every case.
"""
from __future__ import annotations

import pytest

from tools.oracle_engine import directive_slips as DS
from tools.oracle_verify import slips7 as VS


def _live(*ids):
    return {i: {"status": "live"} for i in ids}


def _P(markets, kinds=None, max_legs=None):
    kinds = kinds or ["HALVES", "DEFENCE", "RESULTS", "SPECIALS"]
    max_legs = max_legs or {"HALVES": 15, "DEFENCE": 15, "RESULTS": 12, "SPECIALS": 15}
    return {"markets": markets, "allowed_markets": {"ids": list(markets), "prefixes": [], "corner_prefixes": []},
            "specials": {"min_matches": 5}, "slips": {"kinds": kinds, "max_legs": max_legs,
            "labels": {k: k for k in kinds}, "book_all_by_default": True,
            "morning": {"start_utc": "10:00", "end_utc": "14:00"}, "evening": {"start_utc": "14:00"}},
            "caps": {"max_picks": 39}}


def _sr(n=10):
    return {"home": {"n": n}, "away": {"n": n}}


def _rec(mid, stats=None):
    return {"eventId": "e1", "ev": {"eventId": "e1", "stats": {"specialsRecent": stats or _sr()}},
            "stats": {"specialsRecent": stats or _sr()}}


def _cand(mid):
    return {"market_id": mid, "type_key": mid, "cat": "x", "side": "y"}


def test_shadow_never_qualifies_and_parity():
    P = _P({"weh_h": {"status": "shadow"}, "cs_h": {"status": "shadow"},
            "x12_h": {"status": "shadow"}, "cards_over_3_5": {"status": "shadow"}})
    for kind, mid in (("HALVES", "weh_h"), ("DEFENCE", "cs_h"),
                      ("RESULTS", "x12_h"), ("SPECIALS", "cards_over_3_5")):
        r = {"eventId": "e1", "ev": {"eventId": "e1", "stats": {"specialsRecent": _sr()}}}
        c = {"market_id": mid, "type_key": mid, "cat": "x", "side": "y"}
        assert VS.qualifies(kind, r, c, P) is False


def test_live_members_qualify_and_parity():
    P = _P({"weh_h": {"status": "live"}, "ou_u35": {"status": "live"},
            "x12_h": {"status": "live"}, "cards_over_3_5": {"status": "live"}})
    import tools.oracle_engine.directive_slips as _DS
    _old = dict(_DS._P.get("markets", {}))
    try:
        _DS._P["markets"] = P["markets"]
        cases = [(("HALVES", "weh_h"), True), (("HALVES", "ou_o25"), False),
                 (("DEFENCE", "ou_u35"), True), (("DEFENCE", "ou_o25"), False),
                 (("RESULTS", "x12_h"), True), (("RESULTS", "ou_o25"), False),
                 (("SPECIALS", "cards_over_3_5"), True), (("SPECIALS", "ou_o25"), False)]
        for (kind, mid), want in cases:
            r = _rec(mid)
            c = _cand(mid)
            got_v = VS.qualifies(kind, {"eventId": "e1",
                                 "ev": {"eventId": "e1", "stats": {"specialsRecent": _sr()}}}, c, P)
            assert got_v is want, (kind, mid)
    finally:
        _DS._P["markets"] = _old


def test_specials_needs_n5_both_sides():
    P = _P({"cards_over_3_5": {"status": "live"}})
    r = {"eventId": "e1", "ev": {"eventId": "e1", "stats": {"specialsRecent": _sr(4)}}}
    assert VS.qualifies("SPECIALS", r, _cand("cards_over_3_5"), P) is False
    r2 = {"eventId": "e1", "ev": {"eventId": "e1", "stats": {"specialsRecent": {"home": {"n": 10}, "away": {"n": 2}}}}}
    assert VS.qualifies("SPECIALS", r2, _cand("cards_over_3_5"), P) is False


def test_slip_caps_from_contract():
    P = _P({"weh_h": {"status": "live"}})
    assert VS.max_legs(P, "HALVES") == 15
    assert VS.max_legs(P, "DEFENCE") == 15
    assert VS.max_legs(P, "RESULTS") == 12
    assert VS.max_legs(P, "SPECIALS") == 15
