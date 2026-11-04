"""[intel §6.3] Claim de-duplication — the rules that decide how many SOURCES a fixture has.

The number `dedupe_claims` returns is what `agent.py` compares against
`intel.min_sources = 10` to call a fixture `complete`, and completeness is what lets a
block reach the analyst packet. So an over-merging rule manufactures completeness out of
an echo chamber (three pages reprinting one sentence), and an under-merging rule grants it
to a single publisher quoted twice. Neither failure is visible from a green run, which is
why each of the three rules is pinned on its own, plus idempotency and non-mutation.

No network and no LLM: `sources.py` is the registry plus pure text rules. The acquisition
half (`search_llm.py`) is exercised through `test_agent.py`, which injects `call_fn`.
"""
from __future__ import annotations

import copy

from tools.fixture_intel import sources as S


def _claim(**kw) -> dict:
    """A complete-enough claim; overrides carry the point of each test."""
    base = {"source": "whoscored_ru", "quote": "a distinct sentence about the fixture",
            "url": "https://example.test/1"}
    base.update(kw)
    return base


# ── the registry the panel is built from ─────────────────────────────────────
def test_the_registry_is_well_formed():
    """Every entry can be used by the acquisition layer without a second opinion.

    A tier outside `TIERS` sorts as 99 (silently last), a kind outside `KINDS` gets the
    prediction TTL, and a weight above 1.0 would let one page outvote a corroborated row —
    so each is a real failure, not a style point.
    """
    ids = [s.id for s in S.SOURCES]
    assert len(ids) == len(set(ids)), "duplicate source id"
    for spec in S.SOURCES:
        assert spec.kind in S.KINDS, spec
        assert spec.tier in S.TIERS, spec
        assert spec.lang in {"ru", "en"}, spec
        assert 0.0 <= spec.weight <= 1.0, spec
        assert spec.ttl_minutes == S._ttl_for(spec.kind), spec
        assert spec.url_template.startswith("https://"), spec
        assert S.by_id(spec.id) is spec
    assert S.by_id("no-such-publisher") is None
    assert S.by_id(None) is None                     # type: ignore[arg-type]


# ── rule 1: an identical ≤6-token shingle is one claim ───────────────────────
def test_identical_quotes_merge_and_the_heavier_keeper_survives():
    """A reprint cannot silence the publisher that said it first.

    The kept copy is the highest-weight one, because dropping the 1.0 page in favour of
    its 0.5 reprint would hand a group cap to the wrong member.
    """
    weak = _claim(source="apwin", weight=0.5)
    strong = _claim(source="whoscored_ru", weight=1.0)
    out = S.dedupe_claims([weak, strong])
    assert len(out) == 1
    assert out[0]["source"] == "whoscored_ru"
    assert S.dedupe_claims([strong, weak])[0]["source"] == "whoscored_ru"


def test_a_quote_of_fewer_than_six_tokens_is_its_own_single_shingle():
    """Five identical words are the same claim, not five lucky ones."""
    a = _claim(source="apwin", quote="Both teams will score")
    b = _claim(source="whoscored_ru", quote="both teams will score!")
    assert len(S.dedupe_claims([a, b])) == 1


def test_an_empty_quote_never_merges():
    """Two pages whose quote could not be extracted are two pages, not one."""
    a = _claim(source="apwin", quote="")
    b = _claim(source="whoscored_ru", quote="   ")
    assert len(S.dedupe_claims([a, b])) == 2


# ── rule 2: one independence group never votes more than 1.0 ─────────────────
def test_one_independence_group_is_capped_at_a_single_vote():
    """whoscored RU prediction + whoscored match centre are ONE publisher.

    Three claims from that group arithmetically outweigh three independent pages unless
    the cap bites, and the cap must preserve the group's internal ranking instead of
    flattening it.
    """
    claims = [_claim(quote=f"whoscored sentence number {i} about the side") for i in range(3)]
    out = S.dedupe_claims(claims)
    assert len(out) == 3, "the cap scales votes, it does not delete claims"
    total = sum(c["weight"] for c in out)
    assert total <= 1.0 + 1e-9, f"group voted {total}"
    assert len({round(c["weight"], 6) for c in out}) == 1, "internal ranking was not kept"


def test_two_different_publishers_are_two_votes():
    """Two 1.0-weight publishers are two votes; the cap is per group, not global."""
    out = S.dedupe_claims([_claim(source="whoscored_ru"),
                           _claim(source="soccer365_ru", quote="another distinct sentence here")])
    assert len(out) == 2
    assert sum(S._claim_weight(c) for c in out) == 2.0


# ── rule 3: same number, three independent groups, one row ───────────────────
def test_three_groups_stating_the_same_fact_collapse_into_one_corroborated_row():
    """Corroboration starts at THREE groups — that bar keeps the rule from swallowing
    ordinary agreement, and the surviving row must count GROUPS, not pages."""
    claims = [
        _claim(source="whoscored_ru", quote="over 2.5 looks likely here",
               fact={"key": "ou_o25", "value": 70}),
        _claim(source="footystats", quote="a high scoring game is expected",
               fact={"key": "ou_o25", "value": 70}),
        _claim(source="windrawwin", quote="goals should flow in this one",
               fact={"key": "ou_o25", "value": 70}),
    ]
    out = S.dedupe_claims(claims)
    assert len(out) == 1
    row = out[0]
    assert row["source"] == "3 sources", "the count must be independent groups, not pages"
    assert row["independence_group"] == "corroborated:ou_o25"
    assert row["fact_key"] == "ou_o25" and row["fact_value"] == 70.0
    assert len(row["sources"]) == 3
    assert row["weight"] <= S.CORROBORATION_CAP


def test_two_groups_stating_the_same_fact_stay_two_rows():
    """Ordinary agreement is not corroboration."""
    claims = [
        _claim(source="whoscored_ru", quote="over 2.5 looks likely here",
               fact={"key": "ou_o25", "value": 70}),
        _claim(source="footystats", quote="a high scoring game is expected",
               fact={"key": "ou_o25", "value": 70}),
    ]
    assert len(S.dedupe_claims(claims)) == 2


def test_a_claim_with_no_structured_fact_never_takes_part_in_rule_three():
    """The fact has to be data. A number guessed out of prose is a fabricated row — the
    exact failure §9.1 R7 exists to prevent."""
    prose_only = _claim(source="whoscored_ru", quote="the model says 70 percent over 2.5")
    claims = [prose_only] + [
        _claim(source=s, quote=f"{s} expects a high scoring game",
               fact={"key": "ou_o25", "value": 70})
        for s in ("footystats", "windrawwin")]
    assert len(S.dedupe_claims(claims)) == 3


# ── the properties the caller relies on ─────────────────────────────────────
def test_dedupe_is_idempotent():
    """The merge may re-run on the same block; a second pass must change nothing."""
    claims = [
        _claim(source="whoscored_ru", quote="Both teams will score tonight",
               fact={"key": "btts_yes", "value": 62}),
        _claim(source="apwin", quote="both teams will score tonight",
               fact={"key": "btts_yes", "value": 62}),
        _claim(source="footystats", quote="goals at both ends expected",
               fact={"key": "btts_yes", "value": 62}),
        _claim(source="windrawwin", quote="another page, another sentence",
               fact={"key": "btts_yes", "value": 62}),
    ]
    once = S.dedupe_claims(claims)
    assert S.dedupe_claims(once) == once


def test_dedupe_never_mutates_its_input():
    """The caller's list is evidence; a text rule may not edit it in place."""
    claims = [_claim(quote=f"whoscored sentence number {i} here") for i in range(3)]
    before = copy.deepcopy(claims)
    S.dedupe_claims(claims)
    assert claims == before


def test_non_dict_entries_are_ignored_not_crashed_on():
    """Parsed panel output is third-party text; a junk item must not take the run down."""
    assert S.dedupe_claims([None, "junk", 7]) == []           # type: ignore[list-item]
    assert len(S.dedupe_claims([_claim(), None])) == 1        # type: ignore[list-item]




def test_the_panel_puts_russian_language_first_and_keeps_blocked_entries():
    """§6.2 coverage is `returned / attempted`, so a refusal stays in the denominator.

    Order matters twice: RU entries first so a truncated budget cannot drop the coverage
    §6.2/§6.4 demand, and tier-then-id inside a language class so "truncated" degrades
    predictably rather than randomly.
    """
    ru_first = S.panel(require_ru=True)
    assert ru_first and ru_first[0].lang == "ru"
    n_ru = sum(1 for s in S.SOURCES if s.lang == "ru")
    assert [s.lang for s in ru_first] == ["ru"] * n_ru + ["en"] * (len(ru_first) - n_ru), \
        "RU entries are not all ahead of the EN entries"
    tiers = [S._TIER_RANK[s.tier] for s in ru_first]
    assert tiers == sorted(tiers), "tier order broken inside the panel"

    by_tier = S.panel(require_ru=False)
    keys = [(S._TIER_RANK[s.tier], s.id) for s in by_tier]
    assert keys == sorted(keys)

    blocked_ids = {s.id for s in S.SOURCES if s.blocked_reason}
    assert blocked_ids, "no measured refusal in the registry — §6.4's census would be empty"
    assert blocked_ids <= {s.id for s in ru_first}
    assert blocked_ids <= {s.id for s in by_tier}


def test_the_blocked_census_names_the_measured_refusal():
    """`forebet.com/ru` answered HTTP 403 on 2026-10-25 and again on 2026-10-26.

    The census is what stops the intake from reporting a page's absence as a page's
    silence: `blocked[]` says "attempted and refused", which is a different fact.
    """
    census = S.blocked_entries()
    assert {"source": "forebet_ru", "reason": "http_403"} in census
    assert all(set(row) == {"source", "reason"} for row in census)
    assert S.by_id("forebet_ru").blocked_reason == "http_403"
