"""Fixture Intelligence source registry — the panel as DATA, not as prompt text.

WHY this module exists. The engine's only prediction intake today is a hard-coded
platform string inside one prompt (`tools/scrape_platform_predictions.py:43-47`
names 12 platforms), so nothing about a source can be inspected: not its
language, not what it contributes, not whether it answers politely, and above
all not *which publisher it belongs to*. Plan §6.1 fixes that by tiering the
panel by what a source contributes (a stats-only site cannot vote on a market),
and §6.3 fixes the echo-chamber problem by giving every entry an
``independence_group``: ten pages that all reprint one model must count once.
That rule is the difference between "ten sources agree" (evidence) and "ten
pages repeat one forecast" (a false consensus), so the group is a first-class
field here, never a heuristic applied later at the counting site.

Tiers (plan §6.1, transcribed):
  P1  prediction, RU-language   — a stated pick + quote + odds      (weight 1.0)
  P2  stats, RU-language        — match-centre numbers              (weight 0.7)
  P3  stats, global             — corner rates, xG                  (weight 0.7)
  P4  model / aggregator        — probability vectors, claims only  (weight 0.5)

A weight is a *panel* weight: it multiplies the source's vote in ``b(m)``
(plan §4.3). A stats-only source builds matrix rows and never votes on a market,
which is why ``kind`` is carried separately from ``weight``.

Measured negative results are data too: `forebet.com/ru` answered **HTTP 403**
to a plain fetch on 2026-10-25 (plan §10 [A8], §6.4), so the entry keeps
`blocked_reason="http_403"` rather than being deleted — the panel's coverage
denominator is the registry (§6.2: "attempted is the registry, not the result"),
and a silently absent site is exactly the failure the coverage line exists to
catch.

Zero network, stdlib only, no import-time I/O. Frozen shape:
`docs/plans/FIXTURE_INTEL_INTERFACE_FREEZE.md:96-101`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

#: freeze:152 `ttl_minutes={predictions:360,news:120,matrix:10080}`. A prediction
#: is a same-day claim; a season rate does not decay hourly (plan §5.2), so a
#: stats entry may be reused for a week.
TTL_PREDICTIONS_MIN = 360
TTL_STATS_MIN = 10080

#: What a source contributes. A `stats` source can never vote on a market.
KINDS = ("prediction", "stats", "model")
#: Plan §6.1 panel tiers, strongest evidence class first.
TIERS = ("P1", "P2", "P3", "P4")
#: §6.2: ≥6 of the panel must be prediction sources with a stated pick.
MIN_PREDICTION_SOURCES = 6

#: Rule 3 of §6.3: three or more independent groups stating the same numeric
#: fact collapse into ONE row whose weight is capped here (corroboration raises
#: confidence, it does not triple the vote).
CORROBORATION_CAP = 0.85
CORROBORATION_MIN_GROUPS = 3
#: Rule 2 of §6.3: one publisher's total vote is capped at one source's worth.
GROUP_WEIGHT_CAP = 1.0
#: Rule 1 of §6.3: duplicate quotes are detected on ≤6-token shingles.
SHINGLE_TOKENS = 6


@dataclass(frozen=True)
class SourceSpec:
    """One registry entry (freeze:96-101).

    ``blocked_reason`` is the one additive field the freeze allows: a measured
    refusal (HTTP status / "no_key" / "terms") is recorded next to the entry
    instead of deleting it, so the panel's denominator stays honest. Every other
    field is frozen as written in the interface freeze.
    """

    id: str
    name: str
    lang: str
    kind: str
    independence_group: str
    weight: float
    tier: str
    url_template: str
    ttl_minutes: int
    blocked_reason: str | None = None


#: (id, name, lang, kind, independence_group, weight, tier, url_template).
#: URLs are the plan's measured/confirmed base URLs (§10 group A, §6.1) verbatim —
#: no unverified deep-link pattern is invented here; the acquisition layer builds
#: the per-fixture query (`search_llm.py`), this table only names the publisher.
#: Entry 25 (`betimate`) is not in §6.1's tier table but IS in the repo's existing
#: panel (`tools/scrape_platform_predictions.py:43-47`), which plan §2.1 cites as
#: the 60%-built thing this registry replaces — dropping it would be a regression.
_TABLE: tuple[tuple[str, str, str, str, str, float, str, str], ...] = (
    # ── P1 — prediction, RU-language (plan §6.1; §10 A1-A3, A5-A9) ────────────
    ("whoscored_ru", "WhoScored RU", "ru", "prediction", "whoscored", 1.0, "P1",
     "https://ru.whoscored.com/"),
    ("soccer365_ru", "Soccer365 RU", "ru", "prediction", "soccer365", 1.0, "P1",
     "https://soccer365.ru/predictions/"),
    ("forebet_ru", "Forebet RU", "ru", "prediction", "forebet", 1.0, "P1",
     "https://www.forebet.com/ru/"),
    ("championat", "Championat", "ru", "prediction", "championat", 1.0, "P1",
     "https://www.championat.com/"),
    ("sports_ru", "Sports.ru", "ru", "prediction", "sportsru", 1.0, "P1",
     "https://www.sports.ru/"),
    ("sportsdaily", "Sportsdaily", "ru", "prediction", "sportsdaily", 1.0, "P1",
     "https://www.sportsdaily.ru/"),
    ("metaratings", "Metaratings", "ru", "prediction", "metaratings", 1.0, "P1",
     "https://metaratings.ru/prognozy/futbol/"),
    ("bookmaker_ratings", "Bookmaker Ratings", "ru", "prediction", "bookmaker-ratings", 1.0,
     "P1", "https://bookmaker-ratings.ru/tip/sport-types/tip-footbal-tips-betting/"),
    # ── P2 — stats, RU-language (plan §6.1; §10 A4, A5, A9) ───────────────────
    ("bombardir", "Bombardir", "ru", "stats", "bombardir", 0.7, "P2",
     "https://bombardir.ru/online/"),
    ("championat_match_centre", "Championat match centre", "ru", "stats", "championat", 0.7,
     "P2", "https://www.championat.com/"),
    ("sportsdaily_match_centre", "Sportsdaily match centre", "ru", "stats", "sportsdaily", 0.7,
     "P2", "https://www.sportsdaily.ru/"),
    # ── P3 — stats, global (plan §6.1; §10 A10-A12) ───────────────────────────
    ("footystats", "FootyStats", "en", "stats", "footystats", 0.7, "P3",
     "https://footystats.org/"),
    ("soccerstats", "Soccerstats", "en", "stats", "soccerstats", 0.7, "P3",
     "https://www.soccerstats.com/"),
    ("totalcorner", "TotalCorner", "en", "stats", "totalcorner", 0.7, "P3",
     "https://www.totalcorner.com/"),
    ("xfoot", "xfoot", "ru", "stats", "xfoot", 0.7, "P3",
     "https://xfoot.ru/"),
    ("statof", "Statof", "en", "stats", "statof", 0.7, "P3",
     "https://statof.com/"),
    ("fbref", "FBref", "en", "stats", "fbref", 0.7, "P3",
     "https://fbref.com/"),
    ("understat", "Understat", "en", "stats", "understat", 0.7, "P3",
     "https://understat.com/"),
    ("fotmob", "FotMob", "en", "stats", "fotmob", 0.7, "P3",
     "https://www.fotmob.com/"),
    # ── P4 — model / aggregator: probability vectors used only as claims ──────
    ("predictz", "PredictZ", "en", "model", "predictz", 0.5, "P4",
     "https://www.predictz.com/"),
    ("windrawwin", "WinDrawWin", "en", "model", "windrawwin", 0.5, "P4",
     "https://www.windrawwin.com/"),
    ("soccervista", "Soccervista", "en", "model", "soccervista", 0.5, "P4",
     "https://www.soccervista.com/"),
    ("apwin", "APWin", "en", "model", "apwin", 0.5, "P4",
     "https://www.apwin.com/"),
    ("sportytrader", "SportyTrader", "en", "model", "sportytrader", 0.5, "P4",
     "https://www.sportytrader.com/"),
    ("betimate", "Betimate", "en", "model", "betimate", 0.5, "P4",
     "https://www.betimate.com/"),
)

#: Measured refusals (plan §10 [A8], §6.4). A blocked entry stays in the
#: registry: it is *attempted and refused*, which is a coverage fact.
_BLOCKED: dict[str, str] = {"forebet_ru": "http_403"}


def _ttl_for(kind: str) -> int:
    """Stats stay usable for a week; a pick is a same-day claim (plan §5.2)."""
    return TTL_STATS_MIN if kind == "stats" else TTL_PREDICTIONS_MIN


SOURCES: tuple[SourceSpec, ...] = tuple(
    SourceSpec(
        id=row[0], name=row[1], lang=row[2], kind=row[3], independence_group=row[4],
        weight=row[5], tier=row[6], url_template=row[7], ttl_minutes=_ttl_for(row[3]),
        blocked_reason=_BLOCKED.get(row[0]),
    )
    for row in _TABLE
)

_BY_ID: dict[str, SourceSpec] = {s.id: s for s in SOURCES}
_TIER_RANK: dict[str, int] = {tier: i for i, tier in enumerate(TIERS)}


def by_id(source_id: str) -> SourceSpec | None:
    """Registry entry for ``source_id``, or None — an unknown id is not invented."""
    return _BY_ID.get(source_id) if isinstance(source_id, str) else None


def blocked_entries() -> list[dict]:
    """The `blocked[]` census: `[{source, reason}]` for every measured refusal."""
    return [{"source": s.id, "reason": s.blocked_reason} for s in SOURCES if s.blocked_reason]


def panel(*, require_ru: bool = True) -> list[SourceSpec]:
    """The attempt list for one fixture: deterministic, blocked entries included.

    WHY blocked entries are included: §6.2 makes coverage `returned / attempted`
    with "attempted = the registry, not the result", so an entry a host refuses
    must stay in the denominator (acquisition reports it via `blocked_entries()`
    and does not spend a call on it).

    `require_ru=True` puts the RU-language entries FIRST so a truncated budget
    can never silently drop the Russian-language coverage §6.2/§6.4 demands;
    inside a language class the order is tier then id, which is the order the
    acquisition chain truncates (§5.3 "a truncated budget degrades predictably").
    """
    def by_tier(spec: SourceSpec) -> tuple[int, str]:
        return (_TIER_RANK.get(spec.tier, 99), spec.id)

    def ru_first(spec: SourceSpec) -> tuple[int, int, str]:
        return (0 if spec.lang == "ru" else 1, _TIER_RANK.get(spec.tier, 99), spec.id)

    return sorted(SOURCES, key=ru_first if require_ru else by_tier)


# ── §6.3 claim de-duplication ────────────────────────────────────────────────
def _num(x: object) -> float | None:
    """A finite number, or None (mirrors `source_families.num:79`)."""
    if x is None or isinstance(x, bool):
        return None
    try:
        value = float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _tokens(text: object) -> list[str]:
    """Lower-cased word tokens with punctuation folded to spaces."""
    cleaned = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in str(text or ""))
    return cleaned.lower().split()


def _shingles(quote: object) -> frozenset[str]:
    """Every ≤6-token consecutive shingle of a normalised quote (§6.3 rule 1).

    A short quote is its own single shingle, so two claims quoting the same four
    words are duplicates; a long quote is chopped at 6 tokens so an echoed run
    inside otherwise different text is still caught. An empty quote has no
    shingles and can therefore never merge.
    """
    toks = _tokens(quote)
    if not toks:
        return frozenset()
    n = min(SHINGLE_TOKENS, len(toks))
    return frozenset(" ".join(toks[i:i + n]) for i in range(len(toks) - n + 1))


def _claim_weight(claim: dict) -> float:
    """The claim's panel weight, clamped to 0..1.

    An explicit `weight` wins, else the registry entry for its `source`. A claim
    whose publisher is unknown weighs 0.0: it still appears in the output (so
    coverage counts it) but casts no weighted vote — the conservative direction,
    because the alternative is an invented weight.
    """
    candidates: list[object] = [claim.get("weight")]
    spec = by_id(str(claim.get("source") or ""))
    if spec is not None:
        candidates.append(spec.weight)
    for cand in candidates:
        value = _num(cand)
        if value is not None:
            return min(1.0, max(0.0, value))
    return 0.0


def _claim_group(claim: dict, index: int) -> str:
    """The claim's independence group (§6.3); unmergeable when unknown.

    A nameless claim gets a group of its own (`_unknown#<index>`) rather than a
    shared bucket: over-merging manufactures a consensus, while under-merging
    only over-counts one unnamed page in a census that already reports its
    sources.
    """
    raw = claim.get("independence_group")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    spec = by_id(str(claim.get("source") or ""))
    if spec is not None:
        return spec.independence_group
    name = " ".join(str(claim.get("name") or claim.get("source") or "").lower().split())
    return f"_unknown:{name}" if name else f"_unknown#{index}"


def _numeric_facts(claim: dict) -> list[tuple[str, float]]:
    """`[(fact_key, value)]` stated by a claim — as data, never parsed from prose.

    Accepted shapes: `fact={"key","value"}`, top-level `fact_key`/`fact_value`,
    or dict entries of `facts`. A claim carrying no structured fact simply does
    not take part in rule 3: guessing a fact out of a sentence is exactly how a
    fabricated row enters a matrix.
    """
    out: list[tuple[str, float]] = []
    cands: list[object] = [claim.get("fact")]
    if claim.get("fact_key") is not None or claim.get("fact_value") is not None:
        cands.append({"key": claim.get("fact_key"), "value": claim.get("fact_value")})
    facts = claim.get("facts")
    if isinstance(facts, list):
        cands.extend(facts)
    for cand in cands:
        if not isinstance(cand, dict):
            continue
        key = str(cand.get("key") or "").strip()
        value = _num(cand.get("value"))
        if key and value is not None and (key, value) not in out:
            out.append((key, value))
    return out


def _rule_identical_quotes(claims: list[dict]) -> list[dict]:
    """§6.3 rule 1: an identical ≤6-token shingle ⇒ one claim.

    The highest-weight copy survives (a reprint by a weaker page cannot silence
    the publisher that said it first); ties keep the first in input order, so the
    result is deterministic. Input dicts are never mutated.
    """
    kept: list[dict] = []
    kept_shingles: list[frozenset[str]] = []
    for claim in claims:
        sh = _shingles(claim.get("quote"))
        hit = -1
        if sh:
            for i, other in enumerate(kept_shingles):
                if other and sh & other:
                    hit = i
                    break
        if hit < 0:
            kept.append(dict(claim))
            kept_shingles.append(sh)
            continue
        if _claim_weight(claim) > _claim_weight(kept[hit]):
            kept[hit] = dict(claim)
            kept_shingles[hit] = sh
    return kept


def _rule_group_cap(claims: list[dict], groups: list[str]) -> None:
    """§6.3 rule 2: one independence group never votes more than 1.0 in total.

    Proportional scaling keeps the group's internal ranking (a 1.0 prediction page
    still outweighs its own 0.7 match-centre sibling), with the rounding dust
    trimmed off the largest claim, so the group total is ≤ 1.0 by construction and
    a second pass over the output is a no-op.
    """
    members: dict[str, list[int]] = {}
    for i, group in enumerate(groups):
        members.setdefault(group, []).append(i)
    for idxs in members.values():
        total = sum(_claim_weight(claims[i]) for i in idxs)
        if total <= GROUP_WEIGHT_CAP + 1e-12:
            continue
        scale = GROUP_WEIGHT_CAP / total
        scaled = [round(_claim_weight(claims[i]) * scale, 6) for i in idxs]
        over = round(sum(scaled) - GROUP_WEIGHT_CAP, 6)
        if over > 0:
            j = scaled.index(max(scaled))
            scaled[j] = round(scaled[j] - over, 6)
        for i, weight in zip(idxs, scaled):
            claims[i] = {**claims[i], "weight": weight}


def _corroborated(members: list[dict], key: str, value: float, n_groups: int) -> dict:
    """The single row three or more independent groups earn (§6.3 rule 3)."""
    langs = {str(m.get("lang") or "") for m in members}
    markets = {m.get("market") for m in members}
    sides = {m.get("side") for m in members}
    return {
        # the count is INDEPENDENT GROUPS, not pages: printing "4 sources" when
        # two of them are one publisher is the echo chamber this rule exists for.
        "source": f"{n_groups} sources",
        "name": f"{n_groups} sources",
        "sources": [m.get("source") or m.get("name") for m in members],
        "urls": [m.get("url") for m in members if m.get("url")],
        "fact_key": key,
        "fact_value": value,
        "weight": min(CORROBORATION_CAP, round(sum(_claim_weight(m) for m in members), 6)),
        "independence_group": f"corroborated:{key}",
        "lang": langs.pop() if len(langs) == 1 else "multi",
        "market": markets.pop() if len(markets) == 1 else None,
        "side": sides.pop() if len(sides) == 1 else None,
        "quotes": [m["quote"] for m in members if m.get("quote")],
    }


def _rule_corroboration(claims: list[dict], groups: list[str]) -> list[dict]:
    """§6.3 rule 3: same numeric fact + same value from 3+ groups ⇒ one row.

    Two groups stating the same number stay TWO rows — corroboration starts at
    three, and that bar is what keeps the rule from swallowing ordinary
    agreement. Facts are consumed once, in sorted order, so a claim stating two
    corroborated facts cannot be counted twice.
    """
    by_fact: dict[tuple[str, float], list[int]] = {}
    for i, claim in enumerate(claims):
        for fact in _numeric_facts(claim):
            by_fact.setdefault(fact, []).append(i)
    merged: dict[int, dict] = {}
    consumed: set[int] = set()
    for (key, value), idxs in sorted(by_fact.items()):
        live = [i for i in idxs if i not in consumed]
        fact_groups = {groups[i] for i in live}
        if len(fact_groups) < CORROBORATION_MIN_GROUPS:
            continue
        merged[live[0]] = _corroborated([claims[i] for i in live], key, value, len(fact_groups))
        consumed.update(live)
    if not merged:
        return claims
    out: list[dict] = []
    for i, claim in enumerate(claims):
        if i in merged:
            out.append(merged[i])
        elif i not in consumed:
            out.append(claim)
    return out


def dedupe_claims(claims: list[dict]) -> list[dict]:
    """Apply plan §6.3 rules 1-3 in order; return the countable claim list.

    Rule order is the plan's and it matters: identical text merges first (one
    reprinted sentence cannot become three "independent" votes), then each
    publisher is capped at one vote's worth, and only then may three publishers
    stating the same number collapse into one corroborated row.

    Idempotent: the output has no duplicate quotes, no group above 1.0, and a
    `corroborated:<key>` row is a single group of its own, so a second pass
    changes nothing. Input dicts are never mutated.
    """
    rows = _rule_identical_quotes([c for c in claims if isinstance(c, dict)])
    if not rows:
        return []
    groups = [_claim_group(claim, i) for i, claim in enumerate(rows)]
    _rule_group_cap(rows, groups)
    return _rule_corroboration(rows, groups)

    ttl_minutes: int
    blocked_reason: str | None = None
