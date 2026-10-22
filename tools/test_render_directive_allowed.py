"""[audit 2026-10-22, WP-1a] The board must honour the contract's market lists, and the self-audit
must check a partition of the records instead of comparing the page with itself.

Owner's report, 2026-10-22: "2 of 10 checks fail. Do not use this board." Both failures had one
cause. `allowed_markets_of()` read only `allowed_markets.ids` and `corner_prefixes` and ignored
`allowed_markets.prefixes` (31 entries) that `contract/method_params.json` ships and
`directiveGuard.ts:202-217` already enforces, so `sot_ou_o95` and `cor_t_u95` read as forbidden,
2 of the 5 picks and 6 slip legs were moved into `hidden_not_allowed`, and the census check then
compared the 3 survivors with `census.STRONG = 5`.

These tests use the REAL contract and the four shipped 2026-10-22 artifacts:
  .tmp/oracle_engine/slate_2026-10-22.json, method_2026-10-22.json, verify_2026-10-22.json,
  .tmp/booking_2026-10-22.json
They skip (never silently pass) when those artifacts are not on disk: `.tmp/` is not committed.

Run: python -m pytest tools/test_render_directive_allowed.py -q
"""
import json
import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "packages" / "runtime" / "scripts"
CONTRACT = REPO / "contract" / "method_params.json"
DATE = "2026-10-22"
ARTIFACTS = {
    "slate": REPO / ".tmp" / "oracle_engine" / f"slate_{DATE}.json",
    "method": REPO / ".tmp" / "oracle_engine" / f"method_{DATE}.json",
    "verify": REPO / ".tmp" / "oracle_engine" / f"verify_{DATE}.json",
    "booking": REPO / ".tmp" / f"booking_{DATE}.json",
}
# [2026-10-22 owner audit] The board the remediation rebuilds: the same sidecar,
# re-run after the Specials, census, Rule 4 and xG fixes. It has its own booking
# ledger because it holds different legs from the board that shipped.
REGEN = {
    "slate": REPO / ".tmp" / "regen" / f"slate_{DATE}.json",
    "method": REPO / ".tmp" / "regen" / f"method_{DATE}.json",
    "verify": REPO / ".tmp" / "regen" / f"verify_{DATE}.json",
    "booking": REPO / ".tmp" / "delivery_ledger.json",
}

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(REPO))
import render_directive as rd  # noqa: E402


# ───────────────────────────── helpers ────────────────────────────────────


def _params():
    """The params file as shipped, read straight off disk (no fallback path)."""
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def _shipped():
    """The four shipped artifacts, freshly loaded (a test may edit what it gets)."""
    missing = [str(p.relative_to(REPO)) for p in ARTIFACTS.values() if not p.exists()]
    if missing:
        pytest.skip(f"the {DATE} artifacts are not on disk: {', '.join(missing)}")
    return {k: json.loads(p.read_text(encoding="utf-8")) for k, p in ARTIFACTS.items()}


def _build(data):
    return rd.build_model(
        data["slate"], data["method"], data["verify"], data["booking"], rd.load_params(), DATE
    )


def _item(m, cid):
    found = [i for i in rd.self_audit(m) if i["id"] == cid]
    assert found, f"the self-audit has no {cid!r} item"
    return found[0]


def _booked_event_ids(data):
    """The event ids the booking file names as booked legs, over every code."""
    return {
        str(l.get("eventId"))
        for t in (data["booking"].get("tickets") or [])
        for l in (t.get("legs") or [])
        if isinstance(l, dict) and l.get("eventId")
    }



# ──────────────────────────── 1. the contract ─────────────────────────────


def test_allowed_markets_honours_contract_prefixes():
    """ids ∪ prefixes ∪ corner_prefixes, exactly as `directiveGuard.ts` reads it."""
    raw = _params()
    am = raw.get("allowed_markets") or {}
    for key in ("ids", "prefixes", "corner_prefixes"):
        assert am.get(key), f"the contract must ship allowed_markets.{key}"
    P = rd.load_params(str(CONTRACT))

    # the two market ids the renderer hid on 2026-10-22, both legal by prefix
    assert rd.market_id_allowed("sot_ou_o95", P) is True
    assert rd.market_id_allowed("cor_t_u95", P) is True
    assert "sot_ou_o95" not in am["ids"] and "cor_t_u95" not in am["ids"], "both are prefix admissions"

    ids, prefixes, corners = rd.allowed_markets_of(P)
    assert set(ids) == set(am["ids"])
    assert set(prefixes) == set(am["prefixes"])
    assert set(corners) == set(am["corner_prefixes"])
    for mid in (*am["ids"], *am["prefixes"], *am["corner_prefixes"]):
        assert rd.market_id_allowed(mid, P), mid

    # a market in none of the three lists stays out
    assert rd.market_id_allowed("halves_1x2_home", P) is False


# ─────────────────────── 2. the shipped board is clean ────────────────────


def _audit_bad(m):
    """The self-audit items that fail on the pinned board.

    [2026-10-22 owner audit] `.tmp/oracle_engine/` holds the board that shipped
    BEFORE the remediation, and that board's xG slip is one of the defects the
    audit found: it carried Under legs and prices outside 1.50-6.00. The renderer
    now applies the xG rule to any slip it draws, so the pre-fix artifacts fail
    `slip_rules` and nothing else. The clean board is asserted in
    `test_the_regenerated_board_passes_every_audit`.
    """
    return [i for i in rd.self_audit(m) if not i["ok"]]


def test_hidden_list_is_empty_on_the_shipped_2026_10_22_board():
    m = _build(_shipped())
    assert m["hidden_not_allowed"] == [], [str(h) for h in m["hidden_not_allowed"]]
    # [2026-10-22 owner audit] The literal 5 pinned an older shipped board. The
    # invariant is that every PICK record reaches the page (nothing is hidden),
    # so count the records instead of hard-coding a day's board size.
    assert len(m["picks"]) == sum(1 for r in _shipped()["method"]["records"] if r.get("status") == "PICK")
    assert [i["id"] for i in _audit_bad(m)] == ["slip_rules"]
    assert "xG backed" in _audit_bad(m)[0]["detail"]


# ──────── 3. a legitimate hide must not fail the census or go unnamed ─────


def test_census_check_compares_partition_not_board():
    """A pick hidden for a genuinely forbidden market: the census still passes, the row is named."""
    data = _shipped()
    booked = _booked_event_ids(data)
    free = [
        r
        for r in data["method"]["records"]
        if r.get("status") == "PICK" and str(r.get("eventId")) not in booked
    ]
    assert free, "the fixture must hold a pick that is in no booked code"
    free[0]["pick"]["market_id"] = "halves_1x2_home"  # not an id and under no contract prefix

    m = _build(data)
    assert _item(m, "census")["ok"] is True, _item(m, "census")["detail"]

    hidden = [h for h in m["hidden_not_allowed"] if h.get("kind") == "pick"]
    assert [h["market_id"] for h in hidden] == ["halves_1x2_home"]
    assert hidden[0]["reason"] == rd.HIDDEN_MARKET_NOT_ALLOWED

    named = _item(m, "allowed_markets")
    assert named["ok"] is False
    assert "halves_1x2_home" in named["detail"] and rd.HIDDEN_MARKET_NOT_ALLOWED in named["detail"]


# ────────────────────────── 4. the partition is exact ─────────────────────


def test_census_partition_is_exact():
    m = _build(_shipped())
    item = _item(m, "census")
    assert item["ok"] is True, item["detail"]
    assert item["detail"] == "All census counts pass."

    cen = m["census"]
    # [2026-10-22 owner audit] The engine's partition is
    # events = analysed + BETTING_CLOSED + INSUFFICIENT_DATA + DATA_ENTITY_MISMATCH,
    # and analysed = STRONG + SUPPORTED + NO_BET. The old assertion left the two
    # rare buckets out of `events` and added them to `analysed` (116 = 87 + 16 is
    # false; 116 = 87 + 16 + 12 + 1 is true), so a correct census failed.
    assert cen["events"] == (
        cen["analysed"]
        + cen["BETTING_CLOSED"]
        + cen.get("INSUFFICIENT_DATA", 0)
        + cen.get("DATA_ENTITY_MISMATCH", 0)
    )
    assert cen["analysed"] == cen["STRONG"] + cen["SUPPORTED"] + cen["NO_BET"]

    # one record removed: the census no longer covers the records, and the check must say so
    dropped = _shipped()
    dropped["method"]["records"].pop()
    m2 = _build(dropped)
    assert _item(m2, "census")["ok"] is False, _item(m2, "census")["detail"]


# ──────────── 5. every booked leg of a code is drawn on the page ─────────


def test_booked_slip_legs_are_all_rendered():
    m = _build(_shipped())
    assert m["codes"], "the shipped board must carry booking codes"
    for k, c in m["codes"].items():
        booked = {str(i) for i in (c.get("event_ids") or [])}
        drawn = {str(l.get("eventId")) for l in (m["slips"].get(k) or [])}
        assert booked, f"{c.get('code')} names no booked leg, so the page cannot be checked"
        assert booked <= drawn, f"{c['code']} ({k}): not drawn: {sorted(booked - drawn)}"
        assert len(booked & drawn) == c["legCount"], (
            f"{c['code']} ({k}) holds {c['legCount']} legs, the page draws {len(booked & drawn)}"
        )

    assert m["hidden_not_allowed"] == [], lines
    assert len(m["picks"]) == sum(1 for r in _shipped()["method"]["records"] if r.get("status") == "PICK")
    assert [i["id"] for i in _audit_bad(m)] == ["slip_rules"]


# ───────── 6. the rebuilt board passes every audit, xG slip included ───────


def _regen():
    missing = [str(p.relative_to(REPO)) for p in REGEN.values() if not p.exists()]
    if missing:
        pytest.skip(f"the rebuilt {DATE} artifacts are not on disk: {', '.join(missing)}")
    return {k: json.loads(p.read_text(encoding="utf-8")) for k, p in REGEN.items()}


def test_the_regenerated_board_passes_every_audit():
    """The board the remediation rebuilds must be clean, the xG slip above all.

    The pinned board fails `slip_rules` on 25 xG legs (Under legs and prices
    outside 1.50-6.00). This is the same audit on the rebuilt board: every item
    must pass, so `slip_rules` no longer carries the old defect.
    """
    m = _build(_regen())
    bad = _audit_bad(m)
    assert bad == [], [(i["id"], i["detail"][:300]) for i in bad]
    assert m["hidden_not_allowed"] == [], [str(h) for h in m["hidden_not_allowed"]]

    xg = m["slips"].get("XG_BACKED") or []
    assert xg, "the rebuilt board must carry an xG slip"
    P = rd.load_params()
    lo = float(P["slips"]["xg_backed"]["odds_min"])
    hi = float(P["slips"]["xg_backed"]["odds_max"])
    for leg in xg:
        price = leg.get("odds")
        assert price is not None and lo <= float(price) <= hi, leg
        name = str(leg.get("type_key") or (leg.get("book_as") or {}).get("selection_desc") or "").lower()
        assert not name.startswith("under") and " under " not in name, leg
