"""xg_funnel.py — shared, side-effect-free helpers for the xG funnel.

The funnel, end to end:

    fetch_*_xg tiers  ->  build_xg_table.py  ->  scrape_fixtures._xg_for()
    (per-team JSON)      (fill-only merge)      (per-fixture sidecar block)
                              |
                              v
                 packages/runtime/src/selectFixtures.ts
                 (parseSidecarEvent -> detail.stats.xg)  ->  engine prior

This module owns the three things every tier and every consumer must agree on,
each extracted because the same defect class kept recurring in the pipeline:

1. **Tier-artifact preservation** (`merge_tier_table` / `write_tier_table`) —
   the tier fetchers used to write their output file unconditionally, so a run
   that matched nothing wrote `{}` over a table holding dozens of valid team
   priors. Live evidence (`.tmp/servy_worker_stdout.log`, 2026-09-24):
   `[fetch-fotmob-xg] 31/212 teams matched` (181 teams) was followed by
   `[fetch-fotmob-xg] 0/180 teams matched`, and the next
   `[xg-table] ... fotmob-added=0` shows the merged table regressing 196 -> 165
   teams. A failed run is never a deletion signal — tiers are append-only
   knowledge, and `build_xg_table.py` already shadows a team's `fotmob` record
   the moment Understat covers it (fill-only-if-absent), so keeping a stale tier
   row is harmless while losing a fresh one is not.

2. **Slate coverage measurement** (`compute_slate_coverage`,
   `format_coverage_note`, `coverage_warnings`) — the PR-24 gate ("do NOT flip
   per-match xG harvest until coverage is measured") and the 2026-09-23
   external review both need the one number the acquisition log never printed:
   how many of the card's fixtures actually carry an xG pair. Measured
   2026-09-24 on the 2026-09-23 card: **1/122 fixtures covered**, 5 one-side
   only, 1 venue-split, and only 7 of the card's 244 teams present in the
   214-team table — i.e. the binding constraint is table-vs-slate coverage on a
   49-league fragmented card, not the join.

3. **Lookup-key widening** (`xg_lookup_keys` / `find_record`) — one team has two
   folded spellings in this repo: `lib.team_names.normalise_team`
   (transliterating fold + alias expansion, the B2/B3 fix used by the news /
   resolver tier) and `scrape_fixtures.normalise` (the older fold, which
   DELETES characters outside `[a-z0-9\\s]`). The xG table is keyed by whichever
   one the writing tier used, so a single-key lookup loses real matches in both
   directions — verified 2026-09-24 against the live table:
     * ``Getafe CF``  -> legacy ``getafe`` (present) vs canonical ``getafe cf``
       (absent): a canonical-only lookup MISSES a team the table covers;
     * ``Saarbrücken`` -> legacy ``saarbrcken`` vs canonical ``saarbrucken``: a
       table carrying the other source's spelling is missed by the legacy fold.
   The candidate set is therefore the **union**, tried in order. Trying more
   keys can only ADD matches, never lose one, which is what makes this widening
   regression-proof — and why the fold itself must NOT be switched outright
   (doing so would have regressed the live card from 7 to 2 matches, since every
   table written to date is legacy-keyed).

Pure functions plus one atomic writer. No network, no browser, no `.env`, and no
module-scope import from scrape_fixtures (scrape_fixtures imports THIS module, so
the legacy fold is resolved lazily inside the call).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

# Canonical fold (Q2/B3 fix). lib.team_names has no repo-internal imports, so a
# top-level import cannot create a cycle.
try:
    from lib.team_names import normalise_team as _canonical_key
except ImportError:  # repo root on sys.path instead of tools/
    try:
        from tools.lib.team_names import normalise_team as _canonical_key
    except ImportError:  # defensive: never make the funnel un-importable

        def _canonical_key(name: str) -> str:
            return (name or "").strip().lower()


def _warn(msg: str) -> None:
    import sys

    print(f"[xg-funnel] WARN: {msg}", file=sys.stderr)


def _legacy_key(name: str) -> str:
    """`scrape_fixtures.normalise`, imported lazily — scrape_fixtures imports
    this module, so a module-scope import here would be circular."""
    try:
        from scrape_fixtures import normalise
    except ImportError:
        from tools.scrape_fixtures import normalise
    return normalise(name)


# ── Conservative club-affix fold (appended keys only) ────────────────────────
# Live miss 2026-10-12: the xG table holds `como`, `auxerre`, `la coruna` while
# the sidecar says `Como 1907`, `AJ Auxerre`, `RC Deportivo`, so those sides got
# the goals proxy instead of real xG. Only ever tried AFTER the exact folds.
_AFFIX_TOKENS = frozenset({"aj", "rc", "fc", "cf", "sc"})
_ALIAS_AFTER_STRIP = {
    "rc deportivo": "la coruna",
    "rc deportivo la coruna": "la coruna",
}


def _strip_club_affixes(key: str) -> str:
    """Drop leading/trailing generic club tokens (AJ/RC/FC/CF/SC) and a
    leading/trailing founding year (1800-2099) from an already-folded key, then
    apply a tiny alias table. Returns "" when nothing would be left or nothing
    changed. Deliberately small: wrong matches are worse than misses."""
    toks = key.split()

    def _is_year(t: str) -> bool:
        return len(t) == 4 and t.isdigit() and 1800 <= int(t) <= 2099

    full = " ".join(toks)
    if full in _ALIAS_AFTER_STRIP:
        return _ALIAS_AFTER_STRIP[full]
    while len(toks) > 1 and (toks[0] in _AFFIX_TOKENS or _is_year(toks[0])):
        toks = toks[1:]
    while len(toks) > 1 and (toks[-1] in _AFFIX_TOKENS or _is_year(toks[-1])):
        toks = toks[:-1]
    out = " ".join(toks)
    return "" if out == key else out


# ── Lookup-key widening ──────────────────────────────────────────────────────

def xg_lookup_keys(team: str) -> tuple[str, ...]:
    """Ordered, de-duplicated candidate table keys for one team name.

    Canonical fold first (the one new tables should be written with), then the
    legacy fold (every table written before this slice). Empty keys are dropped
    so a nonsense/mojibake name can never match an empty-string entry.
    """
    if not isinstance(team, str) or not team.strip():
        return ()
    keys: list[str] = []
    for fn in (_canonical_key, _legacy_key):
        try:
            key = fn(team)
        except Exception:  # noqa: BLE001 — a broken fold must not break the join
            continue
        if isinstance(key, str) and key and key not in keys:
            keys.append(key)
    # Lowest priority, appended AFTER every exact fold (so an exact match always
    # wins and a previously-resolving team never changes): club-affix stripped.
    for base in tuple(keys):
        stripped = _strip_club_affixes(base)
        if stripped and stripped not in keys:
            keys.append(stripped)
    return tuple(keys)


def find_record(table: Mapping[str, Any], team: str) -> Optional[tuple[str, Any]]:
    """(key, record) for the first candidate key present in `table`, else None.

    Widening only: the legacy key is still tried, so a table keyed either way
    resolves. Never raises on a malformed table or team name.
    """
    if not isinstance(table, Mapping):
        return None
    for key in xg_lookup_keys(team):
        rec = table.get(key)
        if isinstance(rec, Mapping):
            return key, rec
    return None


# ── Tier-artifact preservation ───────────────────────────────────────────────

def merge_tier_table(
    prior: Mapping[str, Any], fresh: Mapping[str, Any]
) -> dict[str, Any]:
    """Union of a tier artifact's previous and freshly-fetched tables.

    Fresh records win on key collisions (they are this run's observation);
    records only present in `prior` are kept verbatim. Non-mapping rows are
    dropped rather than propagated — a malformed row is not a team prior.
    """
    prior_ok = {k: v for k, v in (prior or {}).items() if isinstance(v, Mapping)}
    fresh_ok = {k: v for k, v in (fresh or {}).items() if isinstance(v, Mapping)}
    merged: dict[str, Any] = dict(prior_ok)
    merged.update(fresh_ok)
    return {
        "table": merged,
        "prior": len(prior_ok),
        "fresh": len(fresh_ok),
        "added": len(set(fresh_ok) - set(prior_ok)),
        "kept": len(set(prior_ok) - set(fresh_ok)),
        "replaced": len(set(fresh_ok) & set(prior_ok)),
    }


def write_tier_table(
    path: Path,
    fresh: Mapping[str, Any],
    *,
    preserve: bool = True,
    label: str = "xg-tier",
) -> dict[str, Any]:
    """Atomically write a tier artifact, preserving previously-fetched records.

    Best-effort and never-raising: a write failure returns ``written=False`` with
    the reason instead of breaking the caller's run, the same contract as every
    other optional tier in this pipeline. Returns the merge counts for logging.
    """
    path = Path(path)
    # Prior is ALWAYS read (when present) so the stats can report what was
    # already there — even when preserve=False deliberately discards it. The
    # live failure this guards (0-match run wiping 181 records) went unnoticed
    # precisely because the old code never compared against the prior.
    prior: dict[str, Any] = {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        prior = loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        prior = {}  # absent/corrupt prior is not an error — start fresh

    fresh_ok = {k: v for k, v in (fresh or {}).items() if isinstance(v, Mapping)}
    if preserve:
        stats = merge_tier_table(prior, fresh_ok)
    else:
        stats = {
            "table": dict(fresh_ok),
            "prior": len(prior),
            "fresh": len(fresh_ok),
            "added": len(fresh_ok),
            "kept": 0,
            "replaced": 0,
        }
    table = stats["table"]
    stats.update(
        {
            "label": label,
            "preserved": preserve,
            "prior": len(prior),
            "total": len(table),
            "newly_empty": bool(prior and not table),
            "written": False,
            "error": None,
        }
    )
    if stats["newly_empty"]:
        _warn(
            f"{label}: merged table would be EMPTY while {len(prior)} prior "
            f"records existed ({path.name})"
        )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(table, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        stats["written"] = True
    except (OSError, TypeError, ValueError) as exc:
        stats["error"] = str(exc)
        _warn(f"{label}: cannot write {path} ({exc}) — tier left unchanged")
    return stats


def format_tier_write(stats: Mapping[str, Any]) -> str:
    """One log line per tier write: `label: fresh=F kept=K added=A total=T`."""
    stats = stats if isinstance(stats, Mapping) else {}
    label = stats.get("label") or "xg-tier"
    status = "ok" if stats.get("written") else f"FAILED ({stats.get('error')})"
    return (
        f"{label}: {status} — fresh={stats.get('fresh', 0)} "
        f"added={stats.get('added', 0)} kept={stats.get('kept', 0)} "
        f"replaced={stats.get('replaced', 0)} total={stats.get('total', 0)}"
        f"{' [preserve off]' if stats.get('preserved') is False else ''}"
    )


# ── Google-AI-Mode slot order (2026-11-23 owner rule, fix plan findings E/F) ──

#: Tiers whose records carry a `fetched_at` stamp; undated or older than
#: XG_STALE_DAYS counts as stale. Understat/FBref rows are rebuilt from files.
XG_DATED_SRCS = ("google_ai", "fotmob")
XG_STALE_DAYS = 14


def xg_refresh_need(rec: Any, today: str, stale_days: int = XG_STALE_DAYS) -> Optional[str]:
    """'missing' (no row, or only a goals proxy), 'stale' (dated tier older than
    `stale_days`, or undated) or None (fresh enough). `today` is YYYY-MM-DD."""
    if not isinstance(rec, Mapping) or str(rec.get("src") or "").startswith("gismo-proxy"):
        return "missing"
    if rec.get("src") not in XG_DATED_SRCS:
        return None
    try:
        from datetime import date as _date
        age = (_date.fromisoformat(today[:10]) - _date.fromisoformat(str(rec.get("fetched_at"))[:10])).days
    except (TypeError, ValueError):
        return "stale"
    return "stale" if age > stale_days else None


def _richness(event: Mapping[str, Any]) -> int:
    """Data-rich first: count of truthy `statscoverage` flags when the event
    carries them (enriched sidecar), else the listing's `marketCount`."""
    cov = event.get("statscoverage")
    if isinstance(cov, Mapping) and cov:
        return sum(1 for v in cov.values() if v)
    try:
        return int(event.get("marketCount") or 0)
    except (TypeError, ValueError):
        return 0


def order_xg_fallback_slots(
    table: Mapping[str, Any],
    today: str,
    today_events: Sequence[Mapping[str, Any]] = (),
    tomorrow_events: Sequence[Mapping[str, Any]] = (),
    other_teams: Sequence[str] = (),
    *,
    skip: Any = None,
    junior: Any = None,
    stale_days: int = XG_STALE_DAYS,
) -> tuple[list[str], dict[str, int]]:
    """The capped Google-AI-Mode xG queue, in the owner-approved order:
    1. today's slate teams missing from the table, 2. today's slate teams whose
    dated row is stale, 3. tomorrow's slate teams (missing or stale),
    4. everyone else still missing, A->Z. Inside 1-3: senior before
    women/youth/reserve (`junior(text)` true), then data-rich first, then name.
    `skip(text)` drops SRL/virtual names. Returns (teams, bucket counts)."""
    seen: set[str] = set()

    def _slate(events: Sequence[Mapping[str, Any]], needs: tuple[str, ...]) -> list[str]:
        rows: list[tuple[int, int, str]] = []
        for ev in events or ():
            if not isinstance(ev, Mapping):
                continue
            league = str(ev.get("league") or "")
            for side in ("home", "away"):
                team = str(ev.get(side) or "").strip()
                if not team or team in seen or (skip and (skip(team) or skip(league))):
                    continue
                found = find_record(table, team)
                if xg_refresh_need(found[1] if found else None, today, stale_days) not in needs:
                    continue
                seen.add(team)
                is_junior = bool(junior and (junior(team) or junior(league)))
                rows.append((1 if is_junior else 0, -_richness(ev), team))
        return [t for _, _, t in sorted(rows)]

    b1 = _slate(today_events, ("missing",))
    b2 = _slate(today_events, ("stale",))
    b3 = _slate(tomorrow_events, ("missing", "stale"))
    b4: list[str] = []
    for team in sorted({str(t).strip() for t in other_teams or () if str(t).strip()}):
        if team in seen or (skip and skip(team)) or find_record(table, team) is not None:
            continue
        seen.add(team)
        b4.append(team)
    counts = {"today_missing": len(b1), "today_stale": len(b2), "tomorrow": len(b3), "other": len(b4)}
    return b1 + b2 + b3 + b4, counts

# ── Slate coverage measurement ───────────────────────────────────────────────

def _xg_block_of(event: Mapping[str, Any]) -> Mapping[str, Any]:
    """The per-fixture xG block from either artifact shape.

    The python sidecar carries it flat (`event["xg"]`), while TS's
    `parseSidecarEvent` exposes it as `event.detail.stats.xg` — accept both so
    this measurement runs against the scrape artifact AND against an assembled
    fixture object without a conversion step.
    """
    if not isinstance(event, Mapping):
        return {}
    flat = event.get("xg")
    if isinstance(flat, Mapping):
        return flat
    detail = event.get("detail")
    if isinstance(detail, Mapping):
        stats = detail.get("stats")
        if isinstance(stats, Mapping):
            nested = stats.get("xg")
            if isinstance(nested, Mapping):
                return nested
    return {}


def _side_block(block: Mapping[str, Any], side: str) -> Mapping[str, Any]:
    value = block.get(side) if isinstance(block, Mapping) else None
    return value if isinstance(value, Mapping) else {}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _positive_number(value: Any) -> bool:
    return _is_number(value) and value > 0


def compute_slate_coverage(
    events: Sequence[Any], table: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """How much of a fixture card the xG funnel actually covers.

    Mirrors `computeXgCoverage` in packages/runtime/src/selectFixtures.ts exactly
    so the python log and the TS report caption can never disagree: a fixture
    counts as covered only when BOTH sides carry a numeric `xgf`, and `bySrc`
    keys on the home side's `src` (falling back to the away side's, "mixed" when
    the two disagree, "unknown" when covered but untagged).

    Adds the two things the TS line cannot see: the venue-split count (both sides
    `venueN > 0` — the gate `venueSplitUsed` depends on) and how many of the
    card's own teams exist in the tier table at all, which is the
    coverage-vs-join discriminator `coverage_warnings` uses. Never raises.
    """
    events = events if isinstance(events, (list, tuple)) else []
    total = len(events)
    covered = 0
    one_side = 0
    by_src: dict[str, int] = {}
    venue_both = 0
    venue_one = 0
    teams: set[str] = set()
    # [2026-11-30] Split "no xG" into its two causes so the log can tell a
    # league with no xG source apart from a failed enrichment step.
    with_block = 0
    join_gap = 0
    source_gap = 0

    for event in events:
        if not isinstance(event, Mapping):
            continue
        for side in ("home", "away"):
            name = event.get(side)
            if isinstance(name, str) and name.strip():
                teams.add(name.strip())
        block = _xg_block_of(event)
        if block:
            with_block += 1
        home = _side_block(block, "home")
        away = _side_block(block, "away")
        home_ok = _is_number(home.get("xgf"))
        away_ok = _is_number(away.get("xgf"))
        if not (home_ok and away_ok):
            names = [event.get(s) for s in ("home", "away")]
            if all(
                isinstance(n, str) and n.strip() and find_record(table, n) is not None
                for n in names
            ):
                join_gap += 1
            else:
                source_gap += 1
        if home_ok and away_ok:
            covered += 1
            home_src = home.get("src")
            away_src = away.get("src")
            if home_src and away_src and home_src != away_src:
                src = "mixed"
            else:
                src = home_src or away_src or "unknown"
            by_src[str(src)] = by_src.get(str(src), 0) + 1
        elif home_ok or away_ok:
            one_side += 1
        home_venue = _positive_number(home.get("venueN"))
        away_venue = _positive_number(away.get("venueN"))
        if home_venue and away_venue:
            venue_both += 1
        elif home_venue or away_venue:
            venue_one += 1

    in_table = 0
    missing: list[str] = []
    for team in sorted(teams):
        if find_record(table, team) is not None:
            in_table += 1
        elif len(missing) < 25:
            missing.append(team)

    return {
        "covered": covered,
        "total": total,
        "bySrc": by_src,
        "oneSide": one_side,
        "venueBoth": venue_both,
        "venueOne": venue_one,
        "slateTeams": len(teams),
        "teamsInTable": in_table,
        "missingTeams": missing,
        "missingCount": max(0, len(teams) - in_table),
        "withBlock": with_block,
        "joinGap": join_gap,
        "sourceGap": source_gap,
    }



def format_coverage_note(coverage: Mapping[str, Any]) -> str:
    """One greppable coverage line for the daily log.

    Leads with the exact TS wording (`xG coverage: N/M fixtures (...)`) so the
    acquisition log and the report caption are searchable with the same pattern,
    then appends the two discriminators: venue-split and table share. `fotmob`
    always prints (even at 0) — a silent-zero FotMob tier is the failure mode
    this line exists to surface, the same convention as xgCoverageNote.ts.
    """
    coverage = coverage if isinstance(coverage, Mapping) else {}
    covered = int(coverage.get("covered") or 0)
    total = int(coverage.get("total") or 0)
    by_src = dict(coverage.get("bySrc") or {})
    by_src.setdefault("fotmob", 0)
    parts = [
        f"{src} {n}"
        for src, n in sorted(by_src.items(), key=lambda kv: (-kv[1], str(kv[0])))
        if n or src == "fotmob"
    ]
    slate = int(coverage.get("slateTeams") or 0)
    in_table = int(coverage.get("teamsInTable") or 0)
    note = (
        f"xG coverage: {covered}/{total} fixtures ({', '.join(parts)}) | "
        f"venue-split {int(coverage.get('venueBoth') or 0)}/{total} | "
        f"slate teams in table {in_table}/{slate}"
    )
    # [2026-11-30] Name the two causes of an uncovered fixture: no xG source
    # for a team (source-gap) vs both teams known but nothing injected
    # (join-gap = enrichment/join failure).
    if "withBlock" in coverage and covered < total:
        note += (
            f" | uncovered: no-xG-source {int(coverage.get('sourceGap') or 0)}, "
            f"enrichment-gap {int(coverage.get('joinGap') or 0)} | "
            f"xg blocks {int(coverage.get('withBlock') or 0)}/{total}"
        )
    return note


#: Below this share of covered fixtures the funnel is not yet a real signal —
#: PR-24's per-match harvest gate is calibrated against exactly this number.
LOW_COVERAGE_FRACTION = 0.05


def coverage_warnings(
    coverage: Mapping[str, Any],
    *,
    table_size: Optional[int] = None,
    low_fraction: float = LOW_COVERAGE_FRACTION,
    uncovered_leagues=None,
    pre_enrichment: bool = False,
) -> list[str]:
    """Human-readable warnings describing WHY coverage is what it is.

    Deliberately separates the two causes so the log never again leaves a reader
    guessing between "the join is broken" and "the table does not know these
    teams": `teamsInTable == 0` points at the table/target, while `teamsInTable >
    0` with `covered == 0` points at the join/injection step.

    [v2-P6] `uncovered_leagues` (league names from teams_today.txt's league
    column) names the actual uncovered competitions instead of only counts
    — the long tail is a source-coverage limit, not a matcher failure.
    """
    coverage = coverage if isinstance(coverage, Mapping) else {}
    total = int(coverage.get("total") or 0)
    covered = int(coverage.get("covered") or 0)
    in_table = int(coverage.get("teamsInTable") or 0)
    slate = int(coverage.get("slateTeams") or 0)
    out: list[str] = []
    if total <= 0:
        return out
    # [2026-11-30] The 05:06 live-xG refresh measures today's browserless
    # SportyBet LISTING, whose events never carry xg blocks (the scrape has not
    # run yet). Reporting that as "0/N — suspect enrichment" was a false alarm:
    # the shipping sidecar that morning had 115/122. Say what it really is.
    if pre_enrichment:
        out.append(
            f"pre-scrape listing card ({total} fixtures, no xg blocks by design) — "
            f"table readiness only: {in_table}/{slate} card teams are in the xG "
            "table; shipping coverage is measured on the scraped sidecar"
        )
        return out
    with_block = coverage.get("withBlock")
    if covered == 0 and isinstance(with_block, int) and with_block == 0:
        out.append(
            f"none of the {total} sidecar events carry an xg block — the "
            "enrichment step did not write xG (enrichment FAILED or was skipped)"
        )
        return out
    share = covered / total
    if covered == 0:
        out.append(f"xG covers 0/{total} fixtures — no shipping pick has a model xG prior")
    elif share < low_fraction:
        out.append(
            f"xG covers only {covered}/{total} fixtures "
            f"({share * 100:.1f}% < {low_fraction * 100:.0f}% bar)"
        )
    known_table = table_size if table_size is not None else "?"
    if slate and in_table == 0:
        out.append(
            f"none of the card's {slate} teams are in the xG table "
            f"({known_table} teams) — the table's leagues and this card's leagues "
            "are disjoint (the live refresh enriches the card that was on disk "
            "when it ran, not the one shipping now)"
        )
    elif slate and in_table * 4 < slate:
        out.append(
            f"only {in_table}/{slate} of the card's teams are in the xG table — "
            "coverage is a table-provenance gap (top-5-heavy priors vs a "
            "fragmented slate), not a broken join"
        )
    elif covered == 0 and in_table > 0:
        out.append(
            f"{in_table}/{slate} card teams ARE in the xG table but 0 fixtures "
            "were injected — suspect the sidecar enrichment step, not the table"
        )
    if uncovered_leagues:
        names = sorted({str(l).strip() for l in uncovered_leagues if str(l).strip()})
        shown = ", ".join(names[:8])
        tail = f" (+{len(names) - 8} more)" if len(names) > 8 else ""
        out.append(f"uncovered leagues ({len(names)}): {shown}{tail}")
    return out

