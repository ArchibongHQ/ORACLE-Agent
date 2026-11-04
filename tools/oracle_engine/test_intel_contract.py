"""Pins the `intel` contract — the single reader of the sidecar block.

Freeze: `docs/plans/FIXTURE_INTEL_INTERFACE_FREEZE.md` § `intel_contract.py`.
Plan: `docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md` §4.2 (the block) and
§4.3 ("`None`, never `50`").

WHAT IS PINNED HERE, and why each one is a defect if it drifts:

A. **No intel and broken intel are the same thing.** key absent, non-dict value,
   ``{"enabled": false}``, unknown ``status`` -> ``None``, and nothing raises. A raise
   turns a data outage into a board outage; a difference between the two cases turns a
   flag into a coin flip.
B. **`support_of` returns ``None``, never 50 and never 0** when the market is unknown or
   the stored value is not a real number (§4.3). An imputed 50 is a fabricated number and
   a fallback 0 reads as total disagreement.
C. **`intel_sha` ignores dict key order and respects list order** — the matrix rows and the
   source panel are ordered records, so a re-ordered panel must re-key the cache.
D. **`is_stale` fails open on an unmeasurable age** and reads a naive stamp as UTC.
E. **`IntelBlock` is frozen and privately copies its derived fields**, so a caller that
   mutates ``ev["intel"]`` afterwards cannot move a number already read out of it.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from .intel_contract import (
    INTEL_STATUSES,
    REQUIRED_KEYS,
    IntelBlock,
    IntelError,
    alignment_status,
    contradicted_of,
    intel_sha,
    intel_summary,
    is_stale,
    parse_intel,
    support_of,
    validate_intel,
)

GEN = "2026-10-25T09:40:11Z"
# generated_at + 360 min = 2026-10-25T15:40:11Z — every staleness case is relative to it.
EXPIRES = "2026-10-25T15:40:11Z"
SUMMARY_KEYS = {
    "status",
    "sha256",
    "coverageN",
    "sources",
    "ruSources",
    "blocked",
    "coverageLine",
    "ageMinutes",
    "stale",
}


def _raw(**over: object) -> dict:
    """A complete, valid block in the shape of plan §4.2 (one RU source, one EN)."""
    raw: dict = {
        "version": 1,
        "status": "complete",
        "generatedAtUtc": GEN,
        "sourceDateUtc": "2026-10-25T09:38:00Z",
        "ttlMinutes": 360,
        "matrix": {
            "coverageN": 2,
            "venueSplit": True,
            "rows": [
                {
                    "key": "goals.scored.pg",
                    "label": "Goals scored / game",
                    "home": 2.21,
                    "away": 1.58,
                    "source": "sidecar.stats.scoringConceding",
                    "weight": 1.0,
                },
                {
                    "key": "corners.taken.pg",
                    "label": "Corners taken / game",
                    "home": 6.8,
                    "away": 5.8,
                    "source": "statof",
                    "weight": 0.7,
                },
            ],
            "missing": ["xg.away.xga"],
        },
        "sources": [
            {"id": "whoscored_ru", "name": "WhoScored (RU)", "lang": "ru",
             "kind": "prediction", "weight": 0.8},
            {"id": "forebet", "name": "Forebet", "lang": "en",
             "kind": "prediction", "weight": 0.6},
        ],
        "alignment": {
            "ou_o25": {"agree": 6, "contradict": 1, "neutral": 4, "killerRows": [],
                       "support": 81.4, "contradicted": False, "status": "complete"},
            "btts_yes": {"agree": 5, "contradict": 2, "neutral": 4, "killerRows": [],
                         "support": None, "contradicted": False, "status": "partial"},
        },
        "blocked": [],
        "coverageLine": "intel complete: sources 2/2 (ru 1) - matrix 2/2 rows - blocked 0",
    }
    raw.update(over)
    return raw


def _ev(**over: object) -> dict:
    return {"fixtureId": "F1", "intel": _raw(**over)}


def _block(**over: object) -> IntelBlock:
    block = parse_intel(_ev(**over))
    assert block is not None, "the fixture builder must produce a parsable block"
    return block


# ── A. no intel and broken intel are the same thing ───────────────────────────
NO_INTEL = [
    {},
    {"fixtureId": "F1"},
    {"intel": None},
    {"intel": []},
    {"intel": ["complete"]},
    {"intel": "complete"},
    {"intel": 1},
    {"intel": True},
    {"intel": {"enabled": False}},
    {"intel": {**_raw(), "enabled": False}},
    {"intel": {**_raw(), "status": "done"}},  # unknown status -> not a block
    {"intel": {**_raw(), "status": None}},
    {"intel": {**_raw(), "status": ["complete"]}},
    {"intel": {**_raw(), "status": ""}},
]


@pytest.mark.parametrize("ev", NO_INTEL)
def test_parse_intel_gives_none_and_never_raises(ev: object) -> None:
    assert parse_intel(ev) is None  # type: ignore[arg-type]


def test_parse_intel_accepts_a_non_dict_event() -> None:
    assert parse_intel(None) is None  # type: ignore[arg-type]
    assert parse_intel("ev") is None  # type: ignore[arg-type]
    assert parse_intel([]) is None  # type: ignore[arg-type]


def test_disabled_block_makes_every_consumer_a_noop() -> None:
    """The licence for the whole feature (freeze, `Flags (default off)`)."""
    ev = {"intel": {**_raw(), "enabled": False}}
    block = parse_intel(ev)
    assert block is None
    assert support_of(block, "ou_o25") is None
    assert contradicted_of(block, "ou_o25") is False
    assert alignment_status(block, "ou_o25") == "na"
    assert is_stale(block, "2030-01-01T00:00:00Z") is False
    assert intel_summary(block)["status"] == "unavailable"


JUNK_BLOCKS = [
    {"status": "complete", "matrix": "nope"},
    {"status": "complete", "matrix": []},
    {"status": "complete", "matrix": {"rows": "nope", "coverageN": "17"}},
    {"status": "partial", "sources": {"id": "x"}},
    {"status": "partial", "alignment": None},
    {"status": "partial", "alignment": {"ou_o25": "nope"}},
    {"status": "unavailable", "blocked": "nope"},
    {"status": "unavailable", "ttlMinutes": "360"},
    {"status": "unavailable", "generatedAtUtc": 5, "coverageLine": 7},
    {"status": "complete", "matrix": {"coverageN": True, "rows": [{}]}},
    {"status": "complete", "sources": [None, 3, "x"]},
    {"status": "complete", "alignment": {"ou_o25": {"support": "high"}}},
]


@pytest.mark.parametrize("junk", JUNK_BLOCKS)
def test_parse_intel_never_raises_on_a_broken_block(junk: dict) -> None:
    block = parse_intel({"intel": junk})
    assert block is None or isinstance(block, IntelBlock)
    if block is not None:  # a parsed block must still answer safely, not well
        assert support_of(block, "ou_o25") is None or isinstance(
            support_of(block, "ou_o25"), float
        )
        contradicted_of(block, "ou_o25")
        assert alignment_status(block, "ou_o25") in {"complete", "partial", "na"}
        is_stale(block, "2026-10-25T16:00:00Z")
        assert set(intel_summary(block)) == SUMMARY_KEYS


def test_a_valid_status_with_a_broken_body_is_parsed_not_swallowed() -> None:
    """Malformed sub-fields normalise to empty containers, so the *reason* survives.

    Returning None here would hide the damage; the block keeps its stated status, an
    empty matrix, and `validate_intel` still names the error.
    """
    block = parse_intel({"intel": {"status": "complete", "matrix": "nope"}})
    assert block is not None
    assert block.status == "complete"
    assert block.matrix == {"rows": [], "missing": []}
    assert block.coverage_n == 0
    assert block.source_count == 0
    assert block.ru_source_count == 0
    assert block.blocked == ()
    assert support_of(block, "ou_o25") is None
    assert is_stale(block, EXPIRES) is False  # no stamp, no TTL -> unmeasurable
    errors, _ = validate_intel({"status": "complete", "matrix": "nope"})
    assert "matrix:not a dict (str)" in errors


def test_parse_intel_reads_a_complete_block() -> None:
    block = _block()
    assert block.status == "complete"
    assert block.is_complete
    assert block.generated_at == GEN
    assert block.ttl_minutes == 360
    assert block.coverage_n == 2
    assert block.source_count == 2
    assert block.ru_source_count == 1
    assert block.coverage_line.startswith("intel complete: sources 2/2")
    assert block.sha256 == intel_sha(_raw())


def test_block_properties_cope_with_odd_types() -> None:
    block = IntelBlock(
        raw={},
        sha256="0" * 16,
        status="partial",
        generated_at=None,
        ttl_minutes=None,
        matrix={"coverageN": True},  # a bool is not a count
        sources=("not-a-dict", {"lang": "RU"}),
        alignment={},
        blocked=(),
        coverage_line="",
    )
    assert block.coverage_n == 0
    assert block.source_count == 2
    assert block.ru_source_count == 1
    assert block.is_complete is False


def test_intel_error_is_a_value_error() -> None:
    """The readers never raise it; the writer side has one named type to catch."""
    assert issubclass(IntelError, ValueError)


# ── B. validate_intel: errors are errors, warnings are facts ──────────────────
def test_a_complete_block_validates_clean() -> None:
    errors, warnings = validate_intel(_raw())
    assert errors == []
    assert warnings == []


def test_missing_required_keys_are_errors() -> None:
    obj = _raw()
    for key in ("version", "ttlMinutes", "sources"):
        obj.pop(key)
    errors, _ = validate_intel(obj)
    for key in ("version", "ttlMinutes", "sources"):
        assert f"missing:{key}" in errors
    assert len([e for e in errors if e.startswith("missing:")]) == 3
    assert set(REQUIRED_KEYS) >= {"version", "status", "generatedAtUtc", "ttlMinutes",
                                  "matrix", "sources", "alignment"}


def test_a_bad_status_is_an_error() -> None:
    errors, _ = validate_intel(_raw(status="done"))
    assert any(e.startswith("status:") and "done" in e for e in errors)
    assert set(INTEL_STATUSES) == {"complete", "partial", "unavailable"}


@pytest.mark.parametrize(
    "over, fragment",
    [
        ({"matrix": {"coverageN": 2, "rows": "nope"}}, "matrix.rows:not a list"),
        ({"matrix": {"rows": []}}, "matrix.coverageN:not an int"),
        ({"matrix": {"coverageN": True, "rows": []}}, "matrix.coverageN:not an int"),
        ({"sources": {"id": "x"}}, "sources:not a list"),
        ({"matrix": "nope"}, "matrix:not a dict"),
        ({"alignment": ["ou_o25"]}, "alignment:not a dict"),
        ({"alignment": {"ou_o25": {"support": 140.0}}}, "outside 0..100"),
        ({"alignment": {"ou_o25": {"support": -0.5}}}, "outside 0..100"),
        ({"alignment": {"ou_o25": {"support": "81.4"}}}, ".support:not a number"),
        ({"alignment": {"ou_o25": {"support": True}}}, ".support:not a number"),
        ({"alignment": {"ou_o25": "nope"}}, ":not a dict"),
    ],
)
def test_structural_errors_are_reported(over: dict, fragment: str) -> None:
    errors, _ = validate_intel(_raw(**over))
    assert any(fragment in error for error in errors), errors


def test_a_none_support_is_legal_not_an_error() -> None:
    """§4.3: `support` is None when a(m) or b(m) is undefined — that is a `na`, not a fault."""
    errors, _ = validate_intel(_raw())
    assert errors == []  # btts_yes carries support None
    assert _block().alignment["btts_yes"]["support"] is None


@pytest.mark.parametrize(
    "over, fragment",
    [
        ({"matrix": {"coverageN": 17, "rows": [{"key": "a"}, {"key": "b"}]}},
         "matrix.coverageN:17 != rows 2"),
        ({"sources": [{"id": "forebet", "lang": "en"}]}, "0 ru-language sources"),
        ({"sources": []}, "0 ru-language sources"),
        ({"blocked": [{"source": "forebet_ru", "reason": "http_403"}]}, "blocked:1"),
        ({"ttlMinutes": 0}, "ttlMinutes:0 is not positive"),
        ({"ttlMinutes": -60}, "ttlMinutes:-60 is not positive"),
        ({"ttlMinutes": None}, "ttlMinutes:not an int"),
    ],
)
def test_warnings_are_reported_and_are_not_errors(over: dict, fragment: str) -> None:
    errors, warnings = validate_intel(_raw(**over))
    assert any(fragment in warning for warning in warnings), warnings
    assert not any(fragment in error for error in errors), errors


@pytest.mark.parametrize(
    "obj",
    [
        None,
        [],
        "intel",
        3,
        {},
        {"matrix": {"rows": [1], "coverageN": "x"}},
        {"alignment": {1: {"support": 5}, "b": {"support": 200}}},
        {"status": ["complete"], "sources": 0},
        {"status": "complete", "alignment": {"m": {"support": float("nan")}}},
    ],
)
def test_validate_intel_never_raises(obj: object) -> None:
    errors, warnings = validate_intel(obj)
    assert isinstance(errors, list) and isinstance(warnings, list)
    assert all(isinstance(item, str) for item in errors + warnings)


# ── C. intel_sha: canonical over keys, order-sensitive over lists ────────────
HEX = set("0123456789abcdef")


def test_intel_sha_is_16_lowercase_hex() -> None:
    sha = intel_sha(_raw())
    assert len(sha) == 16
    assert set(sha) <= HEX
    assert sha == _block().sha256


def test_intel_sha_ignores_dict_key_order() -> None:
    """The same content in a different insertion order is the same block."""
    raw = _raw()
    reordered = {key: raw[key] for key in reversed(list(raw))}
    assert list(raw) != list(reordered)
    assert intel_sha(raw) == intel_sha(reordered)

    nested = {**_raw(), "matrix": dict(reversed(list(_raw()["matrix"].items())))}
    assert intel_sha(_raw()) == intel_sha(nested)


def test_intel_sha_respects_list_order() -> None:
    """Rows and the source panel are ordered records: a permutation is a new artefact."""
    raw = _raw()
    flipped = {**raw, "sources": list(reversed(raw["sources"]))}
    assert intel_sha(raw) != intel_sha(flipped)
    rows = list(reversed(raw["matrix"]["rows"]))
    assert intel_sha(raw) != intel_sha({**raw, "matrix": {**raw["matrix"], "rows": rows}})


def test_intel_sha_changes_when_a_support_moves() -> None:
    raw = _raw()
    moved = {**raw, "alignment": {**raw["alignment"],
                                  "ou_o25": {**raw["alignment"]["ou_o25"], "support": 81.5}}}
    assert intel_sha(raw) != intel_sha(moved)


@pytest.mark.parametrize("obj", [None, [], "x", 1, {"a": object()}, {"a": {1, 2}}])
def test_intel_sha_never_raises(obj: object) -> None:
    sha = intel_sha(obj)
    assert len(sha) == 16 and set(sha) <= HEX


# ── D. the per-market readers, and "None, never 50" ──────────────────────────
def test_support_of_returns_the_stored_float() -> None:
    block = _block()
    assert support_of(block, "ou_o25") == 81.4
    assert isinstance(support_of(block, "ou_o25"), float)


@pytest.mark.parametrize(
    "over, market",
    [
        ({}, None),
        ({}, "unknown_market"),
        ({}, ""),
        ({"alignment": {}}, "ou_o25"),
        ({"alignment": {"ou_o25": {"agree": 3}}}, "ou_o25"),   # support absent
        ({"alignment": {"ou_o25": {"support": None}}}, "ou_o25"),  # §4.3 undefined
        ({"alignment": {"ou_o25": {"support": "81.4"}}}, "ou_o25"),
        ({"alignment": {"ou_o25": {"support": True}}}, "ou_o25"),
        ({"alignment": {"ou_o25": {"support": float("nan")}}}, "ou_o25"),
        ({"alignment": {"ou_o25": "nope"}}, "ou_o25"),
    ],
)
def test_support_of_is_none_and_never_a_default(over: dict, market: str | None) -> None:
    value = support_of(_block(**over), market)
    assert value is None
    assert value != 50  # the fabricated mid-point §4.3 exists to forbid


def test_support_of_without_a_block_is_none() -> None:
    assert support_of(None, "ou_o25") is None
    assert support_of(None, None) is None
    assert support_of(_block(), ["ou_o25"]) is None  # type: ignore[arg-type]


def test_support_of_keeps_a_real_zero() -> None:
    """0 is a *stored* value (total disagreement) and must not be flattened to None."""
    assert support_of(_block(alignment={"m": {"support": 0.0}}), "m") == 0.0


def test_contradicted_of_reads_the_flag_and_defaults_false() -> None:
    assert contradicted_of(_block(alignment={"m": {"contradicted": True}}), "m") is True
    assert contradicted_of(_block(), "ou_o25") is False
    assert contradicted_of(_block(), "unknown_market") is False
    assert contradicted_of(_block(), None) is False
    assert contradicted_of(None, "ou_o25") is False
    assert contradicted_of(_block(alignment={"m": {"support": 81.4}}), "m") is False


def test_alignment_status_returns_only_the_three_allowed_values() -> None:
    assert alignment_status(_block(), "ou_o25") == "complete"
    assert alignment_status(_block(), "btts_yes") == "partial"
    assert alignment_status(_block(), "unknown_market") == "na"
    assert alignment_status(_block(), None) == "na"
    assert alignment_status(None, "ou_o25") == "na"
    assert alignment_status(_block(alignment={"m": {"support": 88.0}}), "m") == "na"
    assert alignment_status(_block(alignment={"m": {"status": "bogus"}}), "m") == "na"
    for market in ("ou_o25", "btts_yes", "unknown_market"):
        assert alignment_status(_block(), market) in {"complete", "partial", "na"}


# ── E. the clock: stale only when the block's own TTL has run out ────────────
@pytest.mark.parametrize(
    "now, stale",
    [
        ("2026-10-25T09:40:11Z", False),   # born
        ("2026-10-25T15:00:00Z", False),   # inside the TTL
        (EXPIRES, False),                  # exactly at expiry: not *before* now
        ("2026-10-25T15:40:12Z", True),    # one second past expiry
        ("2026-10-25T16:00:00Z", True),
        ("2026-10-27T09:40:11Z", True),
    ],
)
def test_is_stale_reads_generated_at_plus_ttl(now: str, stale: bool) -> None:
    assert is_stale(_block(), now) is stale


def test_is_stale_accepts_z_and_offset_spellings_of_the_same_instant() -> None:
    zulu = "2026-10-25T16:00:00Z"
    offset = "2026-10-25T16:00:00+00:00"
    assert is_stale(_block(), zulu) is True
    assert is_stale(_block(), offset) is True
    assert is_stale(_block(), offset) == is_stale(_block(), zulu)
    # the same block stored with the other spelling
    assert is_stale(_block(generatedAtUtc="2026-10-25T09:40:11+00:00"), zulu) is True


def test_is_stale_reads_a_naive_timestamp_as_utc() -> None:
    """A stamp without a zone is a writer bug, not a local time — read it as UTC."""
    assert is_stale(_block(), "2026-10-25T16:00:00") is True
    assert is_stale(_block(), "2026-10-25T15:00:00") is False
    assert is_stale(_block(generatedAtUtc="2026-10-25T09:40:11"), "2026-10-25T16:00:00") is True


@pytest.mark.parametrize("now", [None, "", "not-a-date", "2026-13-45T99:99:99Z", 5])
def test_is_stale_fails_open_on_an_unreadable_now(now: object) -> None:
    assert is_stale(_block(), now) is False  # type: ignore[arg-type]


def test_is_stale_fails_open_when_the_block_has_no_clock() -> None:
    assert is_stale(None, "2026-10-25T16:00:00Z") is False
    assert is_stale(_block(generatedAtUtc=None), "2026-10-25T16:00:00Z") is False
    assert is_stale(_block(generatedAtUtc="not-a-date"), "2026-10-25T16:00:00Z") is False
    assert is_stale(_block(ttlMinutes=None), "2026-10-25T16:00:00Z") is False
    assert is_stale(_block(ttlMinutes="360"), "2026-10-25T16:00:00Z") is False


def test_a_zero_ttl_block_is_born_stale() -> None:
    assert is_stale(_block(ttlMinutes=0), "2026-10-25T09:40:11Z") is False
    assert is_stale(_block(ttlMinutes=0), "2026-10-25T09:40:12Z") is True


def test_is_stale_accepts_a_parsed_datetime() -> None:
    moment = datetime(2026, 10, 25, 16, 0, tzinfo=timezone.utc)
    assert is_stale(_block(), moment) is True  # type: ignore[arg-type]


# ── F. intel_summary: the reviewer's row ─────────────────────────────────────
def test_intel_summary_has_exactly_the_frozen_keys() -> None:
    summary = intel_summary(_block())
    assert set(summary) == SUMMARY_KEYS


def test_intel_summary_reports_the_block() -> None:
    block = _block()
    summary = intel_summary(block)
    assert summary["status"] == "complete"
    assert summary["sha256"] == block.sha256 == intel_sha(_raw())
    assert summary["coverageN"] == 2
    assert summary["sources"] == 2
    assert summary["ruSources"] == 1
    assert summary["blocked"] == []
    assert summary["coverageLine"] == block.coverage_line
    assert summary["ageMinutes"] is None  # no clock given
    assert summary["stale"] is False
    assert isinstance(summary["blocked"], list)


def test_intel_summary_blocked_keeps_the_raw_entries() -> None:
    blocked = [{"source": "forebet_ru", "reason": "http_403"}]
    summary = intel_summary(_block(blocked=blocked))
    assert summary["blocked"] == blocked
    assert summary["blocked"][0]["reason"] == "http_403"


def test_intel_summary_age_is_an_int_once_a_clock_is_given() -> None:
    block = _block()
    summary = intel_summary(block, now="2026-10-25T10:40:11Z")
    assert summary["ageMinutes"] == 60
    assert isinstance(summary["ageMinutes"], int)
    assert summary["stale"] is False
    late = intel_summary(block, now="2026-10-25T16:40:11Z")
    assert late["ageMinutes"] == 420
    assert late["stale"] is True
    assert intel_summary(block, now="not-a-date")["ageMinutes"] is None


def test_intel_summary_of_no_block_is_unavailable() -> None:
    summary = intel_summary(None)
    assert set(summary) == SUMMARY_KEYS
    assert summary["status"] == "unavailable"
    assert summary["sha256"] is None
    assert summary["ageMinutes"] is None
    assert summary["stale"] is False
    assert summary["blocked"] == []
    assert summary["coverageLine"] == ""


# ── G. the block is frozen and copies what it derives ───────────────────────
def test_intel_block_is_frozen() -> None:
    block = _block()
    with pytest.raises(Exception):
        block.status = "partial"  # type: ignore[misc]
    with pytest.raises(Exception):
        block.alignment = {}  # type: ignore[misc]


def test_mutating_the_raw_dict_cannot_move_the_block() -> None:
    ev = _ev()
    raw = ev["intel"]
    block = parse_intel(ev)
    assert block is not None

    raw["alignment"]["ou_o25"]["support"] = 1.0
    raw["alignment"]["new_market"] = {"support": 99.0}
    raw["matrix"]["rows"].append({"key": "invented"})
    raw["matrix"]["coverageN"] = 999
    raw["sources"].append({"id": "invented", "lang": "ru"})
    raw["blocked"].append({"source": "invented"})
    raw["coverageLine"] = "rewritten"

    assert support_of(block, "ou_o25") == 81.4
    assert support_of(block, "new_market") is None
    assert block.coverage_n == 2
    assert len(block.matrix["rows"]) == 2
    assert block.source_count == 2
    assert block.ru_source_count == 1
    assert block.blocked == ()
    assert block.coverage_line.startswith("intel complete: sources 2/2")
    assert block.sha256 == intel_sha(_raw())
    assert block.sha256 == intel_sha(_raw())

    # `raw` is the audit trail, so it is deliberately NOT copied — but nothing
    # derived from it may still be shared with it.
    assert block.raw is raw
    raw["matrix"]["rows"].clear()
    raw["matrix"]["missing"].clear()
    assert len(block.matrix["rows"]) == 2


def test_a_hand_built_block_also_copies_what_it_is_given() -> None:
    """The copy guarantee lives at construction, not only inside `parse_intel`."""
    alignment = {"ou_o25": {"support": 81.4, "contradicted": False}}
    matrix = {"coverageN": 1, "rows": [{"key": "a"}]}
    sources = [{"id": "whoscored_ru", "lang": "ru"}]
    blocked = [{"source": "forebet_ru", "reason": "http_403"}]
    block = IntelBlock(
        raw={},
        sha256="0" * 16,
        status="complete",
        generated_at=GEN,
        ttl_minutes=360,
        matrix=matrix,
        sources=tuple(sources),
        alignment=alignment,
        blocked=tuple(blocked),
        coverage_line="",
    )
    alignment["ou_o25"]["support"] = 1.0
    matrix["rows"].append({"key": "invented"})
    sources.append({"id": "invented", "lang": "ru"})
    blocked.append({"source": "invented"})

    assert support_of(block, "ou_o25") == 81.4
    assert len(block.matrix["rows"]) == 1
    assert block.source_count == 1
    assert len(block.blocked) == 1

