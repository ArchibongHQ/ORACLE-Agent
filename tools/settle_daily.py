#!/usr/bin/env python3
"""[2026-10-02 C1] Daily settlement of the WHOLE board and ALL FOUR slips.

WHAT THIS CHANGES
-----------------
The board that shipped on day N is settled on day N+1. Before this module the
settlement path was a *subset* job: `packages/runtime/src/calibrationFeed.ts`
settles the families it can settle from a 1X2 score alone and skips the rest
with a count, so a board carrying a quarter-line Asian total or a second-half DC
leg silently produced no settlement evidence for exactly the markets the overhaul
promoted. Plan §5 C1 requires the opposite: EVERY shipped row and EVERY slip leg,
settled or explained.

THE THREE THINGS THIS DOES NOT DO
---------------------------------
1. It does not fetch. `--results` takes files. Two readers are implemented
   against the shapes the repo already knows (below); the network call that
   produces those files belongs to `tools/scrape_fixtures.py`, which another
   agent owns, and a settlement job that reaches the network on its own is a
   settlement job that can hang the 10:00 slot.
2. It does not write to `settlement.FILES` unless you name the path explicitly
   (`--ledger-out`). Default behaviour prints and writes nothing.
3. It never fabricates a result. A fixture with no score, a market type with no
   grading rule, and a leg with no price all produce `result = None` plus a
   reason string (`grading.unsettled_reason`). "No settled rows yet" is a
   correct, publishable answer; a made-up W is a lie that survives into the
   calibration panel for 30 days.

RESULT SOURCES, IN ORDER (plan §5 C1)
-------------------------------------
1. **`sidecar`** — the next-day sidecar's `stats.recentMatchDetails` block. The
   block is the team's last-5 box list, each box
   `{venue: "home"|"away", gf, ga, htGf, htGa, date}` **oriented relative to the
   queried team** (that orientation is the scraper's contract, documented in
   `tools/scrape_fixtures.py::_parse_recent_match_details`, and inverting it is
   how a settlement gets silently reversed). The fixture's own box is the one
   whose `date` equals the fixture's kickoff date in `DD/MM/YY`.
2. **`gismo`** — the gismo match-result document. Shape taken verbatim from the
   same parser: `matches[]` with `result {home, away, winner}`,
   `periods {ft, p1}`, `time {date, uts}`, `teams {home, away}` carrying `_id`
   AND `uid`. Matching is by (kickoff date, team identity), never by name.
3. **`recorded`** — a normalised results file, the shape both readers emit. This
   is the shape the golden-day test fixture is written in; it exists so the
   settlement test is deterministic and offline, and it is clearly labelled
   synthetic in its own header.

The three are tried in that order and the FIRST hit for a fixture wins; the
report publishes which source settled each row, so a day where 20 fixtures came
from gismo and 7 from the sidecar is legible instead of invisible.

GRADING
-------
`tools/settlement/grading.py` does the arithmetic and is NOT reimplemented
here. That module grades whole / half / quarter Asian handicaps and Asian totals
correctly (`Over 2.25` at exactly 2 goals is a HALF-WIN, which the TS mirror
`calibrationFeed.settlePick` grades as a push), plus DC, DNB, BTTS, goal bounds,
team totals and half-scoped markets on the correct score window.

LEDGER ROWS
-----------
C1's contract, verbatim: `{date, fixture, market, track, p_ship, q, odds,
closing_odds, result, pnl, pivotedFrom, shadowUnder}` — plus `family`,
`marketType`, `eventId`, `league`, `kickoffUtc`, `slipKinds`, `score`, `source`
and `unsettleable_reason`.

The row ALSO carries the aliases `tools/settlement/settlement.py` documents
(`model_prob`, `odds_publish`, `devig_prob`, `profit`, `ev`, `corr`), so a row
written here is readable by `settlement.settled()`, `settlement.summary()`,
`settlement.calibration()` and `tools/reliability_curves.py` with no translation
layer and no second row format to keep in sync.

USAGE
-----
    # print what would settle, from two sources, with no writes at all
    python tools/settle_daily.py --date 2026-10-02 \
        --board .tmp/replay/2026-10-02/top39_final_2026-10-02.json \
        --sidecar-results .tmp/fixtures/sportybet_2026-10-03.json \
        --gismo-results .tmp/results/gismo_2026-10-02.json

    # write the report + append the ledger (explicit opt-in, named path only)
    python tools/settle_daily.py ... --out .tmp/settlement/settle_2026-10-03.json \
        --ledger-out tools/settlement/data/oracle_settlement.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.settlement import book_as_grade  # noqa: E402
from tools.settlement import directive  # noqa: E402
from tools.settlement import families as fam  # noqa: E402
from tools.settlement import grading  # noqa: E402
from tools.settlement import panel  # noqa: E402

#: The four booking codes (owner ruling R2). A slip kind this module does not
#: know about is still settled leg-by-leg — it is named in the report as an
#: unknown kind rather than dropped.
KNOWN_SLIP_KINDS: tuple[str, ...] = (
    "full-board",
    "goals-only",
    "dc-only",
    "acca-builder",
    # [Phase 6] The 6th code (owner decision 2026-10-05). It MUST be listed: an
    # unrecognised kind is reported as `(UNKNOWN KIND)` and trips
    # test_settle_daily.py's `all(s["known_kind"] for s in report["slips"])`.
    # That assertion is the ONLY thing standing between a new booking code and a
    # settlement report that mislabels it, so the tuple is the registry a code
    # has to be added to — see contract/slate.schema.json and
    # tools/test_golden_acceptance.py's EXPECTED_SLIP_KINDS, which carry the
    # same six.
    "lean",
)

#: Plan 4.3a: the "Supported" tier (C' >= 5, X' = 0, no price edge, 0% stake) has its
#: own 5th booking slip and its own settlement bucket. Rows carry `track` or `tier`
#: == "supported". They are NEVER mixed into the Value/Banker totals, the four money
#: slips, or the money board's CLV / hit-rate numbers; they are graded by the SAME
#: grader and reported under the `supported` key of the summary.
SUPPORTED_TIER = "supported"
SUPPORTED_SLIP_KIND = "supported"

#: Where the worker's closing-odds sweep persists (`STORAGE_KEYS.closingOddsSnapshots`
#: in `packages/storage/src/index.ts` = `oracle_v2026_closing_odds`). Read-only,
#: opt-in via `--closing-odds`.
CLOSING_ODDS_STORE = ROOT / ".tmp" / "oracle-store" / "oracle_v2026_closing_odds.json"


# ── normalised result record ────────────────────────────────────────────────────

@dataclass(frozen=True)
class FixtureResult:
    """One fixture's settled numbers, normalised across every result source.

    `source` is the reader that produced it and `matched_by` says how it was
    identified, so a wrong-orientation bug is diagnosable from the report rather
    than from a suspiciously clean 100% hit rate.
    """

    event_id: Optional[str]
    home: str
    away: str
    home_goals: int
    away_goals: int
    home_goals_ht: Optional[int] = None
    away_goals_ht: Optional[int] = None
    corners: Optional[tuple[int, int]] = None
    shots_on_target: Optional[tuple[int, int]] = None
    #: §23.13 (WS9-E) specials counts, read from a recorded `match_details`
    #: block (see `tools/fetch_results.py`). None = missing, never zero; a
    #: result without them settles exactly as before.
    corners_1h: Optional[tuple[int, int]] = None
    cards: Optional[tuple[int, int]] = None          # yellow + red, FT
    cards_1h: Optional[tuple[int, int]] = None       # yellow + red, 1H
    yellow: Optional[tuple[int, int]] = None
    red: Optional[tuple[int, int]] = None
    offsides: Optional[tuple[int, int]] = None
    fouls: Optional[tuple[int, int]] = None
    shots: Optional[tuple[int, int]] = None
    sot: Optional[tuple[int, int]] = None
    player_shots: Optional[dict] = None     # {name: {shots, sot, played}} from tools/fetch_player_shots.py; None = no feed
    source: str = "unknown"
    matched_by: str = ""


def _as_int(v: Any) -> Optional[int]:
    """int(v) or None. `False`/0/"" are NOT goals; NaN and friends are rejected."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int,)):
        return v
    if isinstance(v, float):
        return int(v) if math.isfinite(v) else None
    if isinstance(v, str):
        s = v.strip()
        if s.isdigit():
            return int(s)
    return None


def _pair(v: Any) -> Optional[tuple[int, int]]:
    """`(home, away)` counts from a `{home, away}` dict or a 2-list."""
    if isinstance(v, dict):
        h, a = _as_int(v.get("home")), _as_int(v.get("away"))
    elif isinstance(v, (list, tuple)) and len(v) == 2:
        h, a = _as_int(v[0]), _as_int(v[1])
    else:
        return None
    return (h, a) if h is not None and a is not None else None


def _cards_1h(v: Any) -> Optional[tuple[int, int]]:
    """`(home, away)` FIRST-HALF cards from a recorded `cards` block.

    The block spells the half counts `home_1h` / `away_1h`, so `_pair` (which
    reads `home` / `away`) does not fit it — and reading the FT counts as the
    half counts is exactly the bug §23.13 WS9-E fixes in grading.
    """
    if not isinstance(v, dict):
        return None
    return _pair({"home": v.get("home_1h"), "away": v.get("away_1h")})


def _cards_colour(v: Any, colour: str) -> Optional[tuple[int, int]]:
    """`(home, away)` yellow (or red) split inside a recorded `cards` block."""
    if not isinstance(v, dict):
        return None
    return _pair(v.get(colour))


def kickoff_ddmmyy(iso: str) -> Optional[str]:
    """`2026-10-02T18:30:00Z` -> `02/10/26` — the scraper's box-date format."""
    if not iso or len(iso) < 10:
        return None
    try:
        y, m, d = int(iso[0:4]), int(iso[5:7]), int(iso[8:10])
    except ValueError:
        return None
    return f"{d:02d}/{m:02d}/{y % 100:02d}"


def _norm(s: Any) -> str:
    return " ".join(str(s or "").lower().split())


def _teams_match(*pairs: tuple[Any, Any]) -> bool:
    """Every pair must name the same two teams, in either order."""
    # A missing/blank value in any pair never matches (a None id must not equal anything).
    if not pairs or any(not _norm(x) for p in pairs for x in p):
        return False
    names = [(_norm(a), _norm(b)) for a, b in pairs]
    first = set(names[0])
    return all(set(n) == first for n in names)


# ── reader 1: next-day sidecar `recentMatchDetails` ─────────────────────────────

def read_sidecar_results(
    sidecar: dict, targets: Iterable[dict]
) -> list[FixtureResult]:
    """Resolve targets from a sidecar's own `recentMatchDetails` box lists.

    `targets` are the board rows (anything with `home`/`away`/`kickoffUtc`). For
    each one we look inside the LAST event block that names both teams and pick
    the box dated like the kickoff. Orientation follows the scraper contract:
    `venue`/`gf`/`ga` are relative to the team whose block we are reading, so a
    home-team block with `venue: "away"` had to be SWAPPED.
    """
    events = sidecar.get("events") or []
    out: list[FixtureResult] = []
    for t in targets:
        home, away = str(t.get("home") or ""), str(t.get("away") or "")
        want = kickoff_ddmmyy(str(t.get("kickoffUtc") or ""))
        if not want or not (home and away):
            continue
        for ev in events:
            if not _teams_match((ev.get("home"), ev.get("away")), (home, away)):
                continue
            stats = ev.get("stats") or (ev.get("detail") or {}).get("stats") or {}
            rmd = stats.get("recentMatchDetails") or {}
            for side in ("home", "away"):
                boxes = rmd.get(side)
                if not isinstance(boxes, list):
                    continue
                # The block is the named side's; the box is oriented for THEM.
                # The block key IS the side of the fixture that owns it (`rmd.home` is the
                # event's home team's box list), and the box inside it is oriented
                # for THAT team. So the swap is decided purely by whether the box's
                # `venue` equals the block it sits in.
                for box in boxes:
                    if not isinstance(box, dict) or box.get("date") != want:
                        continue
                    gf, ga = _as_int(box.get("gf")), _as_int(box.get("ga"))
                    if gf is None or ga is None:
                        continue
                    same_venue = _norm(box.get("venue")) == side
                    hg, ag = (gf, ga) if same_venue else (ga, gf)
                    ht_gf, ht_ga = _as_int(box.get("htGf")), _as_int(box.get("htGa"))
                    if ht_gf is not None and ht_ga is not None:
                        hthg, htag = (ht_gf, ht_ga) if same_venue else (ht_ga, ht_gf)
                    else:
                        hthg = htag = None
                    out.append(
                        FixtureResult(
                            event_id=ev.get("eventId"),
                            home=home,
                            away=away,
                            home_goals=hg,
                            away_goals=ag,
                            home_goals_ht=hthg,
                            away_goals_ht=htag,
                            source="sidecar",
                            matched_by=f"recentMatchDetails[{side}] date={want}",
                        )
                    )
                    break
                if out and out[-1].matched_by.startswith("recentMatchDetails"):
                    break
    return out


# ── reader 2: gismo match-result document ───────────────────────────────────────

def read_gismo_results(doc: dict, targets: Iterable[dict]) -> list[FixtureResult]:
    """Resolve targets from a gismo match-result document.

    Shape verbatim from `tools/scrape_fixtures.py::_parse_recent_match_details`:
    `matches[]` with `result {home, away, winner}`, `periods {ft, p1}`,
    `time {date, uts}` and `teams {home: {_id, uid, name}, away: {...}}`.
    Matching is by (kickoff date, team id or name) — never by display name alone,
    because the slate carries two "Belgium" fixtures.
    """
    matches = doc.get("matches") or (doc.get("data") or {}).get("matches") or []
    out: list[FixtureResult] = []
    for t in targets:
        home, away = str(t.get("home") or ""), str(t.get("away") or "")
        want = kickoff_ddmmyy(str(t.get("kickoffUtc") or ""))
        if not want or not (home and away):
            continue
        for m in matches:
            if not isinstance(m, dict):
                continue
            if ((m.get("time") or {}).get("date")) != want:
                continue
            teams = m.get("teams") or {}
            th, ta = teams.get("home") or {}, teams.get("away") or {}
            if not (
                _teams_match((th.get("name"), ta.get("name")), (home, away))
                or _teams_match((th.get("uid"), ta.get("uid")), (home, away))
                or _teams_match((th.get("_id"), ta.get("_id")), (home, away))
            ):
                continue
            res = m.get("result") or {}
            hg, ag = _as_int(res.get("home")), _as_int(res.get("away"))
            if hg is None or ag is None:
                continue
            p1 = (m.get("periods") or {}).get("p1") or {}
            hthg, htag = _as_int(p1.get("home")), _as_int(p1.get("away"))
            corners = _pair({"home": (m.get("corners") or {}).get("home"),
                             "away": (m.get("corners") or {}).get("away")})
            sot = _pair({"home": (m.get("shotsontarget") or {}).get("home"),
                         "away": (m.get("shotsontarget") or {}).get("away")})
            # The event id is taken from the DOCUMENT (the gismo match `_id`),
            # never from the target. Stamping the target's id onto a result we
            # found by name+date would let a low-priority source claim the exact
            # key that `resolve_results` looks up first, and the plan's source
            # ORDER would silently invert: a gismo 9-9 would beat the sidecar's
            # real 2-0 just by carrying the id the caller already knew.
            doc_id = str(m.get("_id") or m.get("id") or "") or None
            out.append(
                FixtureResult(
                    event_id=doc_id,
                    home=home,
                    away=away,
                    home_goals=hg,
                    away_goals=ag,
                    home_goals_ht=hthg,
                    away_goals_ht=htag,
                    corners=corners,
                    shots_on_target=sot,
                    source="gismo",
                    matched_by=f"match-result time.date={want}",
                )
            )
            break
    return out


# ── reader 3: a normalised recorded results file ────────────────────────────────

def read_recorded_results(blob: dict) -> list[FixtureResult]:
    """Read the normalised `{results: [...]}` shape (what both readers emit).

    Deliberately dumb: it trusts `home_goals`/`away_goals` and derives nothing.
    Its job is to make the golden-day test deterministic and offline, and every
    file written in this shape must say in its own header whether the scores are
    recorded or synthetic.
    """
    out: list[FixtureResult] = []
    for r in blob.get("results") or []:
        hg, ag = _as_int(r.get("home_goals")), _as_int(r.get("away_goals"))
        if hg is None or ag is None:
            continue
        out.append(
            FixtureResult(
                event_id=r.get("event_id") or r.get("eventId"),
                home=str(r.get("home") or ""),
                away=str(r.get("away") or ""),
                home_goals=hg,
                away_goals=ag,
                home_goals_ht=_as_int(r.get("home_goals_ht")),
                away_goals_ht=_as_int(r.get("away_goals_ht")),
                corners=_pair(r.get("corners")),
                shots_on_target=_pair(r.get("shots_on_target") or r.get("sot")),
                # §23.13 (WS9-E): `match_details` counts. Every one is absent
                # (None) in an old recorded file, which reads and settles
                # exactly as it did before — no default, no zero-fill.
                corners_1h=_pair(r.get("corners_1h")),
                cards=_pair(r.get("cards")),
                cards_1h=_cards_1h(r.get("cards")),
                yellow=_cards_colour(r.get("cards"), "yellow"),
                red=_cards_colour(r.get("cards"), "red"),
                offsides=_pair(r.get("offsides")),
                fouls=_pair(r.get("fouls")),
                shots=_pair(r.get("shots")),
                sot=_pair(r.get("sot")),
                player_shots=r.get("player_shots") or None,
                source=str(r.get("source") or "recorded"),
                matched_by=str(r.get("matched_by") or "recorded-file"),
            )
        )
    return out


def resolve_results(
    targets: list[dict],
    *,
    sidecar: Optional[dict] = None,
    gismo: Optional[dict] = None,
    recorded: Optional[dict] = None,
) -> dict[str, FixtureResult]:
    """First source to resolve a fixture wins, in the plan's order.

    Two keys per result, in lookup order: `eventId` (exact) and the normalised
    sorted team pair (fallback, exactly the fallback `clvLedger.ts` uses so the
    two agree on what "the same fixture" means). The pair key deliberately does
    NOT carry the kickoff date: a settled result document carries team names and
    a scoreline, not the original fixture's kickoff string, so a date in the key
    would make every fallback miss. A single settle run covers one board date,
    and no two fixtures on a board share a team pair, so the collision cannot
    occur inside a run.
    """
    idx: dict[str, FixtureResult] = {}

    def absorb(results: Iterable[FixtureResult]) -> None:
        for r in results:
            if r.event_id:
                idx.setdefault(f"e:{r.event_id}", r)
            if r.home or r.away:
                idx.setdefault(f"p:{_pair_key(r.home, r.away)}", r)

    if sidecar is not None:
        absorb(read_sidecar_results(sidecar, targets))
    if gismo is not None:
        absorb(read_gismo_results(gismo, targets))
    if recorded is not None:
        absorb(read_recorded_results(recorded))

    resolved: dict[str, FixtureResult] = {}
    for t in targets:
        out_key = str(t.get("eventId")) if t.get("eventId") else f"p:{_pair_key(t.get('home'), t.get('away'))}"
        hit = idx.get(f"e:{t['eventId']}") if t.get("eventId") else None
        if hit is None:
            hit = idx.get(f"p:{_pair_key(t.get('home'), t.get('away'))}")
        if hit is not None:
            resolved[out_key] = hit
    return resolved


def _pair_key(home: Any, away: Any) -> str:
    """Normalised "sorted team pair" identity — the same shape `clvLedger.ts`
    builds, so the CLV ledger and the settlement ledger index fixtures the same
    way."""
    return "|".join(sorted([_norm(home), _norm(away)]))


# ── closing odds (C1's `closing_odds`, C2's CLV numerator/denominator) ─────────

def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        return f if math.isfinite(f) and f > 1.0 else None
    if isinstance(v, str):
        try:
            f = float(v.strip())
        except ValueError:
            return None
        return f if math.isfinite(f) and f > 1.0 else None
    return None


@dataclass(frozen=True)
class ClosingQuote:
    """A closing price AND the evidence that it is the same selection we took.

    `usable` is False whenever the quote cannot be corroborated. The CLV number is
    still published on an unusable quote — it stays auditable — but the
    calibration panel excludes it from the mean and counts it, so a feed bug
    shows up as a counted defect instead of as edge.
    """

    odds: Optional[float]
    partner: Optional[float]
    usable: bool
    why: str


def _side(v: Any, key: str) -> Optional[float]:
    """Snapshot blocks are sometimes `{1x: "1.36"}` and sometimes
    `{1x: {home: "1.36"}}` depending on the block; accept both."""
    if isinstance(v, dict):
        return _num(v.get(key) or v.get("home") or v.get("yes") or v.get("no"))
    return _num(v)


def closing_quote_for(market_type: str, odds: dict) -> ClosingQuote:
    """Resolve OUR closing price plus the partner price that proves it is ours.

    WHY THE PARTNER IS REQUIRED
    ---------------------------
    The closing sweep captures both sides of every two-way market, and that pair
    is the only free, threshold-free evidence that a price belongs to the market
    we think it does. The observed corruption on the golden day is exactly this:
    `closing_odds_snapshot.py` snapshots the typed `dnb/ah/btts` fields, and
    plan §5 D1 documents that `dnb.home` carried a SECOND-HALF DNB AWAY price on
    221/224 fixtures. On the golden day that field reads **3.40** for
    Gladbach II v Bochum II, whose 1X2 home price is 1.39 — a DNB Home price
    LONGER than the 1X2 home price is arithmetically impossible, because
    removing the draw can only shorten it. Published blindly it reads as -65%
    CLV on one row and drags the family's mean by tens of points.

    Two checks, neither of them a tuned threshold:
      1. the partner leg must be present — an incomplete block cannot corroborate
         anything, and `dnb.away` being null on 224/224 IS the signature;
      2. the implied pair must carry a positive overround, `1/ours + 1/theirs > 1`.
         A pair that does not is not one market.
    A price may still drift between delivery and close — `Over 1.5` taken at 1.39
    and closing at 1.46 is ordinary — and neither check touches that, because
    drift is legal and a feed swap is not.

    Families with no captured closing key return `usable: false` with the reason,
    never a substituted price: the sweep captures `1x2 / ou15 / ou25 / ou35 /
    tt_*_05 / btts / dc / dnb`, all FULL time, so integer totals, quarter
    totals, corners, SOT, goal-bounds and non-zero AH lines have no key at all.
    """
    mt = (market_type or "").lower()
    if mt.startswith(("sh_", "fh_")):
        # A half-scoped leg has no closing key: comparing "2nd Half DC Home or
        # Draw" against the FULL-TIME `dc["1x"]` price would report a large
        # negative CLV for every second-half leg — a number about a different
        # market. `clvLedger.ts` already returns null here for the same reason.
        return ClosingQuote(
            None, None, False,
            "half-scoped market: the T-30m sweep captures no half-time ladder",
        )
    dc = odds.get("dc") or {}
    dnb = odds.get("dnb") or {}
    btts = odds.get("btts") or {}

    if mt in ("dc_1x", "dc_12", "dc_x2"):
        key = mt.split("_", 1)[1]
        vals = {k: _side(dc.get(k), "home") for k in ("1x", "12", "x2")}
        if any(v is None for v in vals.values()):
            missing = [k for k, v in vals.items() if v is None]
            return ClosingQuote(None, None, False, f"dc trio incomplete in the snapshot (missing {missing})")
        implied = sum(1.0 / v for v in vals.values() if v is not None)
        if implied <= 1.0:
            return ClosingQuote(None, None, False, f"dc trio implies {implied:.3f} - not one market")
        return ClosingQuote(vals[key], None, True, f"dc.{key} complete, implied overround {implied:.3f}")

    if mt in ("home", "away", "draw"):
        blk = odds.get("1x2") or {}
        vals = {k: _num(blk.get(k)) for k in ("home", "draw", "away")}
        if any(v is None for v in vals.values()):
            missing = [k for k, v in vals.items() if v is None]
            return ClosingQuote(None, None, False, f"1x2 incomplete in the snapshot (missing {missing})")
        implied = sum(1.0 / v for v in vals.values() if v is not None)
        if implied <= 1.0:
            return ClosingQuote(None, None, False, f"1x2 implies {implied:.3f} - not one market")
        return ClosingQuote(vals[mt], None, True, f"1x2 complete, implied overround {implied:.3f}")

    if mt in ("dnb_home", "dnb_away"):
        side = "home" if mt.endswith("home") else "away"
        ours, partner = _num(dnb.get(side)), _num(dnb.get("away" if side == "home" else "home"))
    elif mt in ("btts_yes", "btts_no"):
        side = "yes" if mt.endswith("yes") else "no"
        ours, partner = _num(btts.get(side)), _num(btts.get("no" if side == "yes" else "yes"))
    elif mt.startswith(("over", "under")):
        parsed = grading.parse_total_line(mt)
        if parsed is None:
            return ClosingQuote(None, None, False, f"no parseable goal line in {mt}")
        line, side = parsed
        key = {1.5: "ou15", 2.5: "ou25", 3.5: "ou35"}.get(line)
        if key is None:
            return ClosingQuote(
                None, None, False,
                f"line {line} has no closing key - the sweep captures 1.5/2.5/3.5 totals only",
            )
        blk = odds.get(key) or {}
        ours = _num(blk.get("over" if side == "over" else "under"))
        partner = _num(blk.get("under" if side == "over" else "over"))
    elif mt.startswith(("team_home_over", "team_away_over", "team_home_under", "team_away_under")):
        parts = mt.split("_")
        side = parts[1]
        direction = "over" if "over" in mt else "under"
        digits = "".join(ch for ch in parts[-1] if ch.isdigit())
        if digits != "05":
            return ClosingQuote(
                None, None, False,
                f"team-total line {digits} has no closing key - the sweep captures 0.5 only",
            )
        blk = odds.get(f"tt_{side}_05") or {}
        ours = _num(blk.get(direction))
        partner = _num(blk.get("under" if direction == "over" else "over"))
    else:
        return ClosingQuote(
            None, None, False,
            f"no closing key is captured for {mt or '(empty market type)'}",
        )

    if ours is None:
        return ClosingQuote(None, partner, False, f"{mt} side absent from the closing snapshot")
    if partner is None:
        return ClosingQuote(
            ours, None, False,
            f"{mt} partner price absent from the closing snapshot - the quote cannot be "
            f"verified as this selection (the typed-field corruption signature)",
        )
    implied = 1.0 / ours + 1.0 / partner
    if implied <= 1.0:
        return ClosingQuote(
            ours, partner, False,
            f"{mt} pair implies {implied:.3f} (no overround) - not one market",
        )
    return ClosingQuote(ours, partner, True, f"{mt} pair complete, implied overround {implied:.3f}")


def load_closing_odds(path: Optional[Path]) -> list[dict]:
    if path is None or not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def closing_quote_for_target(target: dict, snapshots: list[dict]) -> ClosingQuote:
    """Best (latest) snapshot's quote for a target, matched on eventId then pair."""
    eid = target.get("eventId")
    home, away = _norm(target.get("home")), _norm(target.get("away"))
    day = str(target.get("kickoffUtc") or "")[:10]
    pair = "|".join(sorted([home, away]))
    hits = [
        s
        for s in snapshots
        if (eid and s.get("eventId") == eid)
        or (
            str(s.get("kickoff") or "")[:10] == day
            and "|".join(sorted([_norm((s.get("fixtureId") or "|").split("|")[0]),
                                 _norm((s.get("fixtureId") or "|").split("|")[-1])])) == pair
        )
    ]
    if not hits:
        return ClosingQuote(None, None, False, "no closing snapshot captured for this fixture")
    hits.sort(key=lambda s: str(s.get("snapshotAt") or ""))
    return closing_quote_for(str(target.get("marketType") or ""), hits[-1].get("odds") or {})


# ── board + slip extraction ────────────────────────────────────────────────────

@dataclass
class Leg:
    """One settleable thing: a board row, or a slip leg (usually the same row)."""

    fixture: str
    home: str
    away: str
    market: str
    market_type: str
    odds: Optional[float]
    track: Optional[str]
    p_ship: Optional[float]
    q: Optional[float]
    ev: Optional[float]
    corr: Optional[int]
    league: Optional[str]
    league_family: Optional[str]
    kickoff_utc: Optional[str]
    event_id: Optional[str]
    pivoted_from: Optional[str]
    shadow_under: bool
    line: Optional[float]
    stake_pct: Optional[float]
    on_board: bool
    slip_kinds: list[str] = field(default_factory=list)
    #: Plan 4.3a Supported tier (`track`/`tier` == "supported"): settled and reported
    #: separately from the money board.
    supported: bool = False
    #: [W7] Directive-mode (method file) legs only. `key` is the leg's identity
    #: (`eventId|type_key`, unique even when two legs share teams/odds);
    #: `extra` is merged verbatim into the ledger row (method_version, tier,
    #: slips, green/opposing/applicable, per_family, p, fair, edge, calibration,
    #: offset, pivot); `grade_error` is a refusal reason - the leg is reported
    #: unsettleable instead of being graded on a guess.
    key: Optional[str] = None
    extra: dict = field(default_factory=dict)
    grade_error: Optional[str] = None


def _is_supported(r: dict) -> bool:
    return SUPPORTED_TIER in (
        str(r.get("track") or "").strip().lower(),
        str(r.get("tier") or "").strip().lower(),
    )


def _f(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else None
    if isinstance(v, str):
        try:
            f = float(v.strip())
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _leg_from_board_row(r: dict) -> Leg:
    """Map a board row onto the settlement contract.

    `p_ship` prefers `pAdj` (the probability the engine actually shipped, after
    E1's damping) over `modelProb`, and is None — never the market fair — when
    neither is present. `q` is `marketFair`, the de-vigged price the edge is
    measured against; falling back to raw implied `bookProb` would silently
    reintroduce defect 8 (the report showing raw implied as "market").
    """
    home, away = str(r.get("home") or ""), str(r.get("away") or "")
    odds = _f(r.get("bookOdds")) if r.get("bookOdds") is not None else _f(r.get("odds"))
    return Leg(
        fixture=f"{home} v {away}".strip(" v") or str(r.get("fixture") or ""),
        home=home,
        away=away,
        market=str(r.get("market") or ""),
        market_type=str(r.get("marketType") or ""),
        odds=odds,
        track=(str(r.get("track")) if r.get("track") else None),
        p_ship=_f(r.get("pAdj")) if r.get("pAdj") is not None else _f(r.get("modelProb")),
        q=_f(r.get("marketFair")) if r.get("marketFair") is not None else None,
        ev=_f(r.get("ev")),
        corr=int(r["corroborationCount"]) if isinstance(r.get("corroborationCount"), (int, float)) else None,
        league=(str(r.get("league")) if r.get("league") else None),
        league_family=(str(r.get("leagueFamily")) if r.get("leagueFamily") else None),
        kickoff_utc=(str(r.get("kickoffUtc")) if r.get("kickoffUtc") else None),
        event_id=(str(r.get("eventId")) if r.get("eventId") else None),
        pivoted_from=(str(r.get("pivotedFrom")) if r.get("pivotedFrom") else None),
        shadow_under=bool(r.get("shadowUnder")),
        line=_f(r.get("hcpLine")) if r.get("hcpLine") is not None else None,
        stake_pct=_f(r.get("stakePct")),
        on_board=True,
        supported=_is_supported(r),
    )


def _leg_from_slip_leg(l: dict) -> Leg:
    odds = _f(l.get("odds"))
    return Leg(
        fixture=str(l.get("fixture") or ""),
        home=str(l.get("home") or ""),
        away=str(l.get("away") or ""),
        market=str(l.get("market") or ""),
        market_type=str(l.get("marketType") or ""),
        odds=odds,
        track=(str(l.get("track")) if l.get("track") else None),
        p_ship=_f(l.get("modelProb")) if l.get("modelProb") is not None else _f(l.get("p_ship")),
        q=_f(l.get("marketFair")) if l.get("marketFair") is not None else _f(l.get("q")),
        ev=_f(l.get("ev")),
        corr=None,
        league=(str(l.get("league")) if l.get("league") else None),
        league_family=(str(l.get("leagueFamily")) if l.get("leagueFamily") else None),
        kickoff_utc=(str(l.get("kickoffUtc")) if l.get("kickoffUtc") else None),
        event_id=(str(l.get("eventId")) if l.get("eventId") else None),
        pivoted_from=(str(l.get("pivotedFrom")) if l.get("pivotedFrom") else None),
        shadow_under=bool(l.get("shadowUnder")),
        line=_f(l.get("hcpLine")) if l.get("hcpLine") is not None else None,
        stake_pct=_f(l.get("stakePct")),
        on_board=False,
        supported=_is_supported(l),
    )


def _leg_key(l: Leg) -> str:
    if l.key:
        return l.key
    return "|".join([l.home, l.away, l.market_type, _numstr(l.odds)])


def _numstr(v: Optional[float]) -> str:
    return "" if v is None else f"{v:.4f}"


def collect_legs(payload: dict) -> tuple[list[Leg], list[dict]]:
    """Every board row AND every slip leg, de-duplicated into one leg list.

    The board array is read from `top39` (the live pipeline payload) or `rows`
    (the committed `docs/evidence/golden/2026-10-02/baseline_board.json` snapshot
    from plan G2), so the settlement path can be exercised against a board that
    is actually committed rather than only against a `.tmp` replay artifact.

    Slip legs carry the same `marketType`/`odds` as their board row, so settling
    them separately would double-count the P&L; they are merged onto the board
    leg and the slip membership is recorded in `slip_kinds`. A slip leg that is
    NOT on the board still becomes its own leg (an unsettled board row must not
    hide an unsettled slip leg) and is marked `on_board: false`.
    """
    legs: dict[str, Leg] = {}
    order: list[str] = []

    def add(leg: Leg) -> None:
        k = _leg_key(leg)
        existing = legs.get(k)
        if existing is None:
            legs[k] = leg
            order.append(k)
            return
        # Merge: board fields win for the shared keys, slip membership accumulates.
        existing.slip_kinds.extend(leg.slip_kinds)
        for attr in ("p_ship", "q", "ev", "corr", "league", "league_family",
                     "kickoff_utc", "event_id", "line", "stake_pct"):
            if getattr(existing, attr) is None and getattr(leg, attr) is not None:
                setattr(existing, attr, getattr(leg, attr))

    for r in payload.get("top39") or payload.get("rows") or []:
        add(_leg_from_board_row(r))

    slip_policy = payload.get("slipPolicy") or {}
    codes = slip_policy.get("codes")
    if codes is None:
        delivery = payload.get("delivery") or {}
        codes = (delivery.get("slipPolicy") or {}).get("codes")
    slips: list[dict] = []
    for code in codes or []:
        kind = str(code.get("kind") or "unknown")
        is_sup_slip = kind == SUPPORTED_SLIP_KIND
        members: list[str] = []
        excluded = 0
        for sl in code.get("legs") or []:
            leg = _leg_from_slip_leg(sl)
            leg.slip_kinds = [kind]
            if not leg.home and not leg.away:
                parts = [p.strip() for p in str(sl.get("fixture") or "").split(" v ")]
                if len(parts) == 2:
                    leg.home, leg.away = parts[0], parts[1]
            on_board = legs.get(_leg_key(leg))
            leg_is_sup = leg.supported or (on_board is not None and on_board.supported)
            if is_sup_slip:
                if leg_is_sup:
                    leg.supported = True
                elif leg.track is None and on_board is None:
                    # A trackless leg in the Supported code that matches no board row is
                    # the slip builder's own contract: it is a Supported leg.
                    leg.supported = True
                else:
                    excluded += 1  # a Value/Banker row never joins the Supported slip
                    continue
            elif leg_is_sup:
                excluded += 1  # a Supported row never joins one of the money slips
                continue
            add(leg)
            members.append(_leg_key(leg))
        if is_sup_slip and not members:
            continue
        entry = {
            "kind": kind,
            "label": str(code.get("label") or kind),
            "legs": members,
            "combined_odds": _f(code.get("combinedOdds")),
            "known_kind": kind in KNOWN_SLIP_KINDS or is_sup_slip,
        }
        if excluded:
            entry["excluded_legs"] = excluded
        slips.append(entry)
    return [legs[k] for k in order], slips


# ── settlement ─────────────────────────────────────────────────────────────────

@dataclass
class SettledLeg:
    leg: Leg
    result_letter: Optional[str]
    outcome: Optional[str]
    pnl: Optional[float]
    reason: str
    source: Optional[str]
    matched_by: str
    closing_odds: Optional[float]
    clv: Optional[float]
    score: Optional[str]
    #: Why the CLV number is (or is not) usable — see `clv_is_plausible`.
    clv_suspect: bool = False
    clv_note: str = ""


#: Kept for the promotion gate / report readers that want the raw number. A quote
#: is usable only when `ClosingQuote.usable` says the PARTNER price corroborates
#: it — see `closing_quote_for`, which carries the full argument and the observed
#: D1 corruption that motivates it.
def clv_is_plausible(q: Optional[float], closing_odds: Optional[float]) -> tuple[bool, str]:
    """Deprecated shim: takes only (fair, price) and cannot verify a selection.

    Retained because "is this price the same selection" is NOT a question about
    the fair — a price legitimately drifts against its own fair between delivery
    and close (`Over 1.5` at 1.39 taken, 1.46 at close is ordinary), so any test
    that compares the two will either wave a real mismatch through or cry wolf at
    a real move. Callers must use `closing_quote_for` instead; this returns
    "unverifiable" rather than a verdict so it can never be mistaken for one.
    """
    return False, (
        "unverifiable from (fair, price) alone - use closing_quote_for, which "
        "checks the partner leg and the overround"
    )


def settle_leg(
    leg: Leg,
    result: Optional[FixtureResult],
    quote: ClosingQuote,
) -> SettledLeg:
    """Grade one leg. Never raises; never invents a result.

    CLV is computed BEFORE the result is consulted, because CLV does not depend
    on the score: `odds_taken / closing_odds - 1` is known the moment the T-30m
    sweep lands. Making CLV wait on settlement would throw away the earliest
    honest edge signal (plan §5 C2: mean CLV > 0 over 100 picks) on exactly the
    rows a postponed or abandoned fixture would otherwise have supplied.
    """
    clv = None
    if quote.odds is not None and leg.odds is not None:
        clv = round(leg.odds / quote.odds - 1.0, 6)
    note = quote.why
    suspect = quote.odds is not None and not quote.usable
    if leg.grade_error:
        return SettledLeg(
            leg, None, None, None, leg.grade_error,
            result.source if result else None, result.matched_by if result else "",
            quote.odds, clv,
            f"{result.home_goals}-{result.away_goals}" if result else None, suspect, note,
        )
    if result is None:
        return SettledLeg(
            leg, None, None, None,
            "no result from any configured source (sidecar recentMatchDetails, gismo match-result)",
            None, "", quote.odds, clv, None, suspect, note,
        )
    mr = grading.MatchResult(
        home_goals=result.home_goals,
        away_goals=result.away_goals,
        home_goals_ht=result.home_goals_ht,
        away_goals_ht=result.away_goals_ht,
        corners=result.corners,
        shots_on_target=result.shots_on_target,
        # §23.13 (WS9-E): the specials counts a recorded `match_details` block
        # supplies, so `grade_leg` can settle the new markets. All default to
        # None when the source carried none (every pre-WS9-E file).
        corners_1h=result.corners_1h,
        cards=result.cards,
        cards_1h=result.cards_1h,
        yellow=result.yellow,
        red=result.red,
        offsides=result.offsides,
        fouls=result.fouls,
        shots=result.shots,
        sot=result.sot,
        player_shots=result.player_shots,
        source=result.source,
    )
    grade = grading.grade_leg(leg.market_type, mr, odds=leg.odds, line=leg.line)
    book_why = None
    if grade is None and leg.market_type.startswith("sfpt_"):
        # HFPTS engine legs with no exact contract type: settle from the booked market text (never guessed).
        grade, book_why = book_as_grade.grade_book_as((leg.extra or {}).get("book_as"), mr, odds=leg.odds)
    if grade is None:
        return SettledLeg(
            leg, None, None, None,
            book_why or grading.unsettled_reason(leg.market_type, mr, leg.line) or "unsettleable",
            result.source, result.matched_by, quote.odds, clv,
            f"{result.home_goals}-{result.away_goals}", suspect, note,
        )
    return SettledLeg(
        leg=leg,
        result_letter=grade.result_letter,
        outcome=grade.outcome,
        pnl=grade.pnl,
        reason=grade.reason,
        source=result.source,
        matched_by=result.matched_by,
        closing_odds=quote.odds,
        clv=clv,
        score=f"{result.home_goals}-{result.away_goals}",
        clv_suspect=suspect,
        clv_note=note,
    )


def settle_slip(slip: dict, by_key: dict[str, SettledLeg]) -> dict:
    """Slip-level verdict: the product of per-leg stake fractions.

    A slip with an unlegged member is UNSETTLED as a whole — it is not "half
    settled", because the combined odds are only meaningful when every leg
    resolved. An unsettleable slip lists which legs and why.
    """
    legs = [by_key.get(k) for k in slip["legs"]]
    missing = [s.leg.fixture for s in legs if s is None]
    unsettled = [s for s in legs if s is not None and s.outcome is None]
    frac = {"win": 1.0, "half-win": 0.5, "push": 0.0, "half-loss": -0.5, "loss": -1.0}
    pnl: Optional[float] = None
    if legs and not missing and not unsettled:
        product = 1.0
        override = slip.get("leg_odds") or {}
        for k, s in zip(slip["legs"], legs):  # type: ignore[arg-type]
            assert s is not None
            leg_pnl = s.pnl
            if override.get(k) and s.outcome is not None:
                # the odds actually bet on this booked slip, not the analysis-time price
                booked_pnl = grading.pnl_units(s.outcome, override[k])
                leg_pnl = booked_pnl if booked_pnl is not None else leg_pnl
            product *= 1.0 + (leg_pnl if leg_pnl is not None else 0.0)
        pnl = round(product - 1.0, 6)
    if missing:
        result_letter, reason = None, f"{len(missing)} leg(s) absent from the leg list"
    elif unsettled:
        result_letter = None
        reason = "; ".join(s.reason for s in unsettled if s is not None)[:400]
    else:
        letters = {s.result_letter for s in legs if s is not None}
        result_letter = "L" if "L" in letters else ("W" if letters == {"W"} else "P")
        reason = f"{len(legs)} leg(s) resolved"
    present = [s for s in legs if s is not None]
    n_lost = sum(1 for s in present if s.result_letter == "L")
    n_won = sum(1 for s in present if s.result_letter == "W")
    n_void = sum(1 for s in present if s.result_letter == "P")
    n_half = sum(1 for s in present if s.result_letter in ("V", "U"))
    n_unsettled = len(unsettled) + len(missing)
    # [W7] `verdict` is the money outcome: ONE lost leg loses the slip even when
    # another leg is still unsettled; voids drop out of the product (existing
    # convention); a half-result nets through `pnl`. `result` above is unchanged.
    if n_lost:
        verdict = "lost"
    elif n_unsettled:
        verdict = "unsettled"
    elif n_half and pnl is not None:
        verdict = "won" if pnl > 0 else ("void" if pnl == 0 else "lost")
    elif n_won:
        verdict = "won"
    else:
        verdict = "void"
    out = {
        "kind": slip["kind"],
        "label": slip["label"],
        "legs": len(slip["legs"]),
        "known_kind": slip["known_kind"],
        "result": result_letter,
        "pnl": pnl,
        "reason": reason,
        "verdict": verdict,
        "n_won": n_won,
        "n_lost": n_lost,
        "n_void": n_void,
        "n_half": n_half,
        "n_unsettled": n_unsettled,
        "combined_odds": slip.get("combined_odds"),
    }
    if "booked" in slip:
        out["booked"] = bool(slip["booked"])
        if slip.get("booking_code"):
            out["booking_code"] = slip["booking_code"]
    if slip.get("dropped"):
        out["dropped_legs"] = slip["dropped"]
    if slip.get("excluded_legs"):
        out["excluded_legs"] = slip["excluded_legs"]
    return out


def to_ledger_row(sl: SettledLeg, date: str) -> dict:
    """The row written to the ledger: C1's contract + settlement.py's aliases.

    `pnl` is rounded to 6dp here rather than in `grading.pnl_units` because the
    unrounded float is `(odds - 1) * 1.0`, which lands on `1.0499999999999998`
    for odds 2.05. A ledger full of `1.0499999999999998` is unreadable in a diff
    and makes a flat-stake ROI look noisy when it is not.
    """
    leg = sl.leg
    pnl = None if sl.pnl is None else round(sl.pnl, 6)
    row = {
        # ── C1 contract ──
        "date": date,
        "fixture": leg.fixture,
        "market": leg.market,
        "track": leg.track,
        "p_ship": leg.p_ship,
        "q": leg.q,
        "odds": leg.odds,
        "closing_odds": sl.closing_odds,
        "result": sl.result_letter,
        "pnl": pnl,
        "pivotedFrom": leg.pivoted_from,
        "shadowUnder": leg.shadow_under,
        # ── grouping / provenance ──
        "family": fam.family_of(leg.market_type),
        "marketType": leg.market_type,
        "eventId": leg.event_id,
        "league": leg.league,
        "leagueFamily": leg.league_family,
        "kickoffUtc": leg.kickoff_utc,
        "on_board": leg.on_board,
        "slipKinds": sorted(set(leg.slip_kinds)),
        "line": leg.line,
        "stake_pct": leg.stake_pct,
        "clv": sl.clv,
        "clv_suspect": sl.clv_suspect,
        "clv_note": sl.clv_note,
        "score": sl.score,
        "result_source": sl.source,
        "matched_by": sl.matched_by,
        "settled": sl.result_letter in ("W", "L"),
        "unsettleable_reason": None if sl.outcome else sl.reason,
        # ── settlement.py vocabulary aliases (documented in that module's header) ──
        "model_prob": leg.p_ship,
        "odds_publish": leg.odds,
        "devig_prob": leg.q,
        "ev": leg.ev,
        "corr": leg.corr,
        "profit": pnl,
        "susp_key": f"{leg.fixture}|{leg.market_type}",
    }
    if leg.extra:
        # [W7] Directive-mode fields. Additive: every legacy key above is intact.
        row.update(leg.extra)
    if leg.supported:
        # The CLV log / ledger tags the tier so its hit rate is tracked on its own.
        row["tier"] = SUPPORTED_TIER
    return row


# ── orchestration ──────────────────────────────────────────────────────────────

def _orient_to_leg(res: Optional[FixtureResult], leg: Leg) -> Optional[FixtureResult]:
    """A pair-key hit ignores home/away order; flip the numbers when the source lists
    the teams the other way round so a "Home" market is never graded on away goals."""
    if res is None or _norm(res.home) == _norm(leg.home):
        return res
    if not (res.home and res.away):
        # A result keyed by eventId alone carries no team names to compare; it is
        # already in the fixture's own orientation, so never flip it on a blank.
        return res
    return replace(
        res,
        home=res.away,
        away=res.home,
        home_goals=res.away_goals,
        away_goals=res.home_goals,
        home_goals_ht=res.away_goals_ht,
        away_goals_ht=res.home_goals_ht,
        corners=res.corners[::-1] if res.corners else None,
        shots_on_target=res.shots_on_target[::-1] if res.shots_on_target else None,
        # §23.13 (WS9-E): the side-scoped counts must flip with the teams, or a
        # "Home cards Over" leg is graded on the away team's cards.
        corners_1h=res.corners_1h[::-1] if res.corners_1h else None,
        cards=res.cards[::-1] if res.cards else None,
        cards_1h=res.cards_1h[::-1] if res.cards_1h else None,
        yellow=res.yellow[::-1] if res.yellow else None,
        red=res.red[::-1] if res.red else None,
        offsides=res.offsides[::-1] if res.offsides else None,
        fouls=res.fouls[::-1] if res.fouls else None,
        shots=res.shots[::-1] if res.shots else None,
        sot=res.sot[::-1] if res.sot else None,
        player_shots=res.player_shots,
        matched_by=res.matched_by + "+swapped",
    )


def settle_payload(
    payload: dict,
    date: str,
    *,
    sidecar: Optional[dict] = None,
    gismo: Optional[dict] = None,
    recorded: Optional[dict] = None,
    closing_snapshots: Optional[list[dict]] = None,
) -> dict:
    """Settle a board payload. Pure — takes documents, returns a report."""
    legs, slips = collect_legs(payload)
    return _settle_collected(
        legs, slips, date,
        sidecar=sidecar, gismo=gismo, recorded=recorded, closing_snapshots=closing_snapshots,
    )


def _is_supported_row(r: dict) -> bool:
    return str(r.get("tier") or "").lower() == SUPPORTED_TIER


def _settle_collected(
    legs: list[Leg],
    slips: list[dict],
    date: str,
    *,
    sidecar: Optional[dict] = None,
    gismo: Optional[dict] = None,
    recorded: Optional[dict] = None,
    closing_snapshots: Optional[list[dict]] = None,
) -> dict:
    """Settle already-collected legs + slips (shared by board and method modes)."""
    targets = [
        {
            "home": l.home,
            "away": l.away,
            "kickoffUtc": l.kickoff_utc,
            "eventId": l.event_id,
        }
        for l in legs
    ]
    results = resolve_results(targets, sidecar=sidecar, gismo=gismo, recorded=recorded)
    snapshots = closing_snapshots or []

    settled: list[SettledLeg] = []
    for l in legs:
        res = None
        if l.event_id:
            res = results.get(str(l.event_id))
        if res is None:
            res = results.get(f"p:{_pair_key(l.home, l.away)}")
        res = _orient_to_leg(res, l)
        quote = closing_quote_for_target(
            {"eventId": l.event_id, "home": l.home, "away": l.away,
             "kickoffUtc": l.kickoff_utc, "marketType": l.market_type},
            snapshots,
        )
        settled.append(settle_leg(l, res, quote))

    by_key = {_leg_key(sl.leg): sl for sl in settled}
    all_slip_reports = [settle_slip(s, by_key) for s in slips]
    slip_reports = [s for s in all_slip_reports if s["kind"] != SUPPORTED_SLIP_KIND]
    supported_slip = next((s for s in all_slip_reports if s["kind"] == SUPPORTED_SLIP_KIND), None)
    # Supported rows are settled by the same grader above but tallied apart: every
    # money-board number below is computed from the non-supported rows only.
    all_rows = [to_ledger_row(sl, date) for sl in settled]
    # Directive rows carry the tier upper-case ("SUPPORTED"), board rows lower-case ("supported"):
    # compare case-insensitively. A slip-only alternative (`is_pick` False, e.g. a Goals-slip leg
    # that is not the fixture's pick) was never a delivered single, so it joins no money total.
    non_pick_rows = [r for r in all_rows if r.get("is_pick") is False]
    rows = [r for r in all_rows if not _is_supported_row(r) and r.get("is_pick") is not False]
    sup_rows = [r for r in all_rows if _is_supported_row(r) and r.get("is_pick") is not False]

    graded = [r for r in rows if r["result"] in ("W", "L", "P", "V", "U")]
    unsettleable = [r for r in rows if r["result"] is None]
    by_source: dict[str, int] = {}
    for r in rows:
        by_source[str(r["result_source"] or "none")] = by_source.get(str(r["result_source"] or "none"), 0) + 1
    report = {
        "date": date,
        "board_rows": sum(1 for r in rows if r["on_board"]),
        "slip_legs": sum(len(s["legs"]) for s in slips if s["kind"] != SUPPORTED_SLIP_KIND),
        "legs_total": len(rows),
        # The Supported slip (5th code) rides last; `slip_legs` above and every other
        # money-board number exclude it, `supported.slip_legs` carries its tally.
        "slips": slip_reports + ([supported_slip] if supported_slip else []),
        "settled": len(graded),
        "wins": sum(1 for r in rows if r["result"] == "W"),
        "losses": sum(1 for r in rows if r["result"] == "L"),
        "half_win": sum(1 for r in rows if r["result"] == "V"),
        "half_loss": sum(1 for r in rows if r["result"] == "U"),
        "pushes": sum(1 for r in rows if r["result"] == "P"),
        "unsettleable": len(unsettleable),
        "closing_odds_found": sum(1 for r in rows if r["closing_odds"] is not None),
        "clv_known": sum(1 for r in rows if r["clv"] is not None),
        "clv_usable": sum(1 for r in rows if r["clv"] is not None and not r["clv_suspect"]),
        "clv_suspect": sum(1 for r in rows if r["clv_suspect"]),
        "by_family": fam.family_census([r["marketType"] for r in rows]),
        "by_result_source": by_source,
        "unsettleable_reasons": sorted({
            r["unsettleable_reason"] for r in unsettleable + [x for x in non_pick_rows if x["result"] is None]
            if r["unsettleable_reason"]
        }),
        "rows": rows,
        "supported": _supported_summary(
            sup_rows,
            supported_slip,
            sum(len(s["legs"]) for s in slips if s["kind"] == SUPPORTED_SLIP_KIND),
        ),
    }
    if non_pick_rows:
        report["non_pick_rows"] = non_pick_rows     # settled for information; in no total, never ledgered
    return report


# ── directive mode (method file) ───────────────────────────────────────────────

def legs_from_method(method: dict, booking: Optional[dict] = None) -> tuple[list[Leg], list[dict]]:
    """Wrap `directive.collect_method_legs` specs in this module's `Leg`."""
    specs, slips = directive.collect_method_legs(method, booking)
    legs: list[Leg] = []
    for sp in specs:
        home, away = sp["home"], sp["away"]
        legs.append(
            Leg(
                fixture=f"{home} v {away}".strip(" v"),
                home=home,
                away=away,
                market=sp["market"],
                market_type=sp["market_type"],
                odds=sp["odds"],
                track="directive",
                p_ship=sp["p"],
                q=sp["fair"],
                ev=sp["ev"],
                corr=sp["corr"],
                league=sp["league"],
                league_family=None,
                kickoff_utc=sp["kickoff_utc"],
                event_id=sp["event_id"],
                pivoted_from=sp["pivoted_from"],
                shadow_under=False,
                line=sp["line"],
                stake_pct=None,
                on_board=sp["on_board"],
                slip_kinds=list(sp["slips"]),
                supported=False,
                key=sp["key"],
                extra=sp["row_extra"],
                grade_error=sp["grade_error"],
            )
        )
    return legs, slips


def settle_method(
    method: dict,
    date: str,
    *,
    sidecar: Optional[dict] = None,
    gismo: Optional[dict] = None,
    recorded: Optional[dict] = None,
    closing_snapshots: Optional[list[dict]] = None,
    history_rows: Optional[list[dict]] = None,
    caption_label: str = "Yesterday",
    booking: Optional[dict] = None,
) -> dict:
    """Settle a directive-mode `method_<date>.json`: the delivered board, every
    other pick, and all five slips. Pure - takes documents, returns a report.

    On top of the board-mode report this adds `method_version`, `calibration`,
    `by_tier`, `panel` (Brier / log-loss of p vs fair, claimed vs realised edge,
    per-family hit rates - display only), `caption` (one line) and, when
    `history_rows` (an existing ledger) is given, `panel_cumulative`.

    Slips are the ones ACTUALLY BOOKED (`booking` = the parsed `booking_<date>.json`): booking drops and
    refills legs, so the method's pre-booking slips are not what was bet. A slip with no booked ticket
    falls back to the method's membership, is flagged `booked: False` and is excluded from the slip
    money totals (`slip_money`) and rendered "not booked" in the caption.
    """
    legs, slips = legs_from_method(method, booking)
    report = _settle_collected(
        legs, slips, date,
        sidecar=sidecar, gismo=gismo, recorded=recorded, closing_snapshots=closing_snapshots,
    )
    rows = report["rows"]
    board = [r for r in rows if r["on_board"]]
    report["method_version"] = method.get("METHOD_VERSION")
    report["calibration"] = method.get("calibration")
    report["board_singles"] = panel.counts(board)
    pick_rows = rows + report["supported"]["rows"]       # delivered picks of both tiers (no slip-only legs)
    report["by_tier"] = {
        t: panel.counts([r for r in pick_rows if r.get("tier") == t]) for t in directive.TIERS
    }
    booked_slips = [x for x in report["slips"] if x.get("booked")]
    report["slip_money"] = {
        "booked_slips": len(booked_slips),
        "not_booked": [x["kind"] for x in report["slips"] if not x.get("booked")],
        "settled": sum(1 for x in booked_slips if x["pnl"] is not None),
        "pnl": round(sum(x["pnl"] for x in booked_slips if x["pnl"] is not None), 6),
    }
    report["panel"] = panel.build_panel(rows, board)
    report["caption"] = panel.caption_line(board, report["slips"], caption_label)
    if history_rows is not None:
        fresh = {(r["date"], r.get("eventId"), r.get("marketType")) for r in rows}
        old = [
            r for r in history_rows
            if r.get("method_version") and (r.get("date"), r.get("eventId"), r.get("marketType")) not in fresh
            and not _is_supported_row(r)
        ]
        report["panel_cumulative"] = panel.build_panel(old + rows)
    return report


def _supported_summary(sup_rows: list[dict], slip: Optional[dict], slip_legs: int) -> dict:
    """Plan 4.3a: the Supported tier's own tally. All zero/empty when there are none.

    `hit_rate` is wins / (wins + losses) over decisive rows only (None when there
    are none), so half-results, voids and unsettleable rows cannot inflate it.
    """
    wins = sum(1 for r in sup_rows if r["result"] == "W")
    losses = sum(1 for r in sup_rows if r["result"] == "L")
    return {
        "tier": SUPPORTED_TIER,
        "rows_total": len(sup_rows),
        "settled": sum(1 for r in sup_rows if r["result"] in ("W", "L", "P", "V", "U")),
        "wins": wins,
        "losses": losses,
        "half_win": sum(1 for r in sup_rows if r["result"] == "V"),
        "half_loss": sum(1 for r in sup_rows if r["result"] == "U"),
        "voids": sum(1 for r in sup_rows if r["result"] == "P"),
        "unsettleable": sum(1 for r in sup_rows if r["result"] is None),
        "hit_rate": round(wins / (wins + losses), 6) if (wins + losses) else None,
        "clv_known": sum(1 for r in sup_rows if r["clv"] is not None),
        "clv_usable": sum(1 for r in sup_rows if r["clv"] is not None and not r["clv_suspect"]),
        "slip": slip,
        "slip_legs": slip_legs,
        "rows": sup_rows,
    }


def _load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _append_ledger(led: Path, new_rows: list[dict]) -> tuple[int, int]:
    """Append rows to a JSON-list ledger -> `(written, replaced)`.

    [W7] Directive rows (those carrying `method_version`) are an UPSERT on
    `(date, eventId, marketType, method_version)`: re-running a settlement after
    late results arrive replaces the earlier (possibly unsettled) row instead of
    duplicating it. Legacy rows keep the old append-only behaviour.
    """
    existing: list[dict] = []
    if led.exists():
        existing = json.loads(led.read_text(encoding="utf-8"))
        if not isinstance(existing, list):
            raise ValueError(f"{led} is not a list")

    def ident(r: dict) -> tuple:
        return (r.get("date"), r.get("eventId"), r.get("marketType"), r.get("method_version"))

    fresh = {ident(r) for r in new_rows if r.get("method_version")}
    kept = [
        r for r in existing
        if not (isinstance(r, dict) and r.get("method_version") and ident(r) in fresh)
    ]
    replaced = len(existing) - len(kept)
    kept.extend(new_rows)
    led.parent.mkdir(parents=True, exist_ok=True)
    led.write_text(json.dumps(kept, indent=2, ensure_ascii=False), encoding="utf-8")
    return len(new_rows), replaced


def _run_learning(args: Any, method: dict, date: str, srcs: dict) -> int:
    """[L16] All-fixture outcome rows -> learning dataset (see tools/settlement/learning.py)."""
    from tools.settlement import closing_odds as co  # noqa: PLC0415
    from tools.settlement import learning  # noqa: PLC0415

    cdir = Path(args.closing_dir) if args.closing_dir else co.DEFAULT_OUT_DIR
    rows, summ = learning.build_rows(
        method, date,
        sidecar=srcs["sidecar"], gismo=srcs["gismo"], recorded=srcs["recorded"],
        closing_rows=co.read_rows(cdir / f"{date}.jsonl"),
        legacy_snapshots=srcs["closing_snapshots"],
    )
    dest = Path(args.outcomes_out) if args.outcomes_out else learning.OUTCOMES_PATH
    prob_differs = 0
    if args.dry_run:
        print(f"[settle] dry-run: would upsert {len(rows)} outcome rows -> {dest}")
    else:
        st = learning.upsert_rows_stats(rows, dest)
        ins, rep, prob_differs = st["inserted"], st["replaced"], st["prob_differs"]
        if not args.quiet:
            print(f"[settle] learning -> {dest} (+{ins} new, {rep} replaced, "
                  f"prob_differs={prob_differs})")
    if args.quiet:
        # [WS2b] One line per run, so a silently empty result source is visible to the worker.
        print(f"[settle] {date} graded={summ['rows']} candidates={summ['candidates']} "
              f"no_result={summ['fixtures_no_result']} usable={summ['graded']} "
              f"prob_differs={prob_differs}")
    else:
        print(f"[settle] learning {date}: {summ['fixtures']} fixtures, {summ['candidates']} candidates, "
              f"{summ['rows']} rows ({summ['graded']} graded 1/0), no-result skipped "
              f"{summ['skipped_no_result']}, closing odds on {summ['closing']}, CLV on {summ['clv']}")
        allrows = rows if args.dry_run else learning.load_outcomes(dest)
        print("[settle] " + panel.weekly_headline(learning.panel_rows(allrows))["line"])
        print("[settle] CLV all candidates: " + json.dumps(panel.clv_block(allrows)))
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", default=None,
                    help="the BOARD date (YYYY-MM-DD); with --method defaults to the file's date")
    ap.add_argument("--board", default=None, help="board payload JSON (top39_final_{date}.json)")
    ap.add_argument("--method", default=None,
                    help="[W7] directive-mode method_{date}.json (settles the board, every pick "
                         "and all 5 slips, with the method ledger fields and the panel)")
    ap.add_argument("--booking", default=None,
                    help="[--method only] booking_{date}.json of the slips actually booked; default: "
                         "booking_{date}.json beside the method file. Without one every slip is "
                         "reported 'not booked' and kept out of the slip money totals")
    ap.add_argument("--dry-run", action="store_true",
                    help="[W7] settle and print only: --out / --ledger-out are reported, never written")
    ap.add_argument("--history-ledger", default=None,
                    help="[W7] read-only: an existing ledger, for the cumulative panel")
    ap.add_argument("--sidecar-results", default=None, help="next-day sidecar JSON")
    ap.add_argument("--gismo-results", default=None, help="gismo match-result document JSON")
    ap.add_argument("--recorded-results", default=None,
                    help="normalised results JSON {results:[{event_id,home,away,home_goals,"
                         "away_goals,home_goals_ht,away_goals_ht,corners}]} - a local fixture, no network")
    ap.add_argument("--closing-odds", default=None,
                    help=f"closing-odds snapshots (default {CLOSING_ODDS_STORE} when it exists)")
    ap.add_argument("--out", default=None, help="write the report JSON here (opt-in)")
    ap.add_argument("--ledger-out", default=None,
                    help="append the ledger rows here (opt-in, named path only)")
    ap.add_argument("--learning", action="store_true",
                    help="[L16, --method only] ALSO grade EVERY scored candidate of EVERY analysed "
                         "fixture (not just picks) and upsert them into the learning dataset "
                         "(.tmp/learning/outcomes.jsonl) with closing odds + CLV; --dry-run writes nothing")
    ap.add_argument("--outcomes-out", "--learning-store", default=None, dest="outcomes_out",
                    help="[--learning] dataset path (default .tmp/learning/outcomes.jsonl)")
    ap.add_argument("--closing-dir", default=None,
                    help="[--learning] closing-odds capture dir (default .tmp/closing_odds)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    if bool(args.board) == bool(args.method):
        print("[settle] give exactly one of --board or --method", file=sys.stderr)
        return 1
    src_path = Path(args.method or args.board)
    if not src_path.exists():
        print(f"[settle] no {'method file' if args.method else 'board payload'} at {src_path}",
              file=sys.stderr)
        return 1
    try:
        payload = _load_json(src_path)
    except (OSError, ValueError) as e:
        print(f"[settle] cannot read {src_path}: {e}", file=sys.stderr)
        return 1
    date = args.date
    if args.method and not date:
        date = directive.board_date(payload, src_path)
    if not date:
        print("[settle] --date is required (could not derive it from the method file)", file=sys.stderr)
        return 1

    def maybe(path: Optional[str]) -> Optional[dict]:
        if not path:
            return None
        p = Path(path)
        if not p.exists():
            print(f"[settle] source not found: {p}", file=sys.stderr)
            return None
        return _load_json(p)

    clos_path = Path(args.closing_odds) if args.closing_odds else (
        CLOSING_ODDS_STORE if CLOSING_ODDS_STORE.exists() else None
    )
    srcs = dict(
        sidecar=maybe(args.sidecar_results),
        gismo=maybe(args.gismo_results),
        recorded=maybe(args.recorded_results),
        closing_snapshots=load_closing_odds(clos_path),
    )
    if args.method:
        history = None
        if args.history_ledger:
            from tools.settlement.ledger import load_ledger  # noqa: PLC0415

            history = load_ledger(Path(args.history_ledger))
        booking = None
        if args.booking:
            bp = Path(args.booking)
            if not bp.exists():
                print(f"[settle] no booking file at {bp}", file=sys.stderr)
                return 1
        else:
            bp = src_path.parent / f"booking_{date}.json"
        if bp.exists():
            try:
                booking = _load_json(bp)
            except (OSError, ValueError) as e:
                print(f"[settle] cannot read booking file {bp}: {e}", file=sys.stderr)
                if args.booking:
                    return 1
        elif not args.quiet:
            print(f"[settle] no booking file ({bp.name}): slips reported as not booked", file=sys.stderr)
        report = settle_method(payload, date, history_rows=history, booking=booking, **srcs)
    else:
        report = settle_payload(payload, date, **srcs)

    if args.learning:
        if not args.method:
            print("[settle] --learning needs --method", file=sys.stderr)
            return 1
        rc = _run_learning(args, payload, date, srcs)
        if rc:
            return rc

    if args.out:
        out = Path(args.out)
        if args.dry_run:
            print(f"[settle] dry-run: would write report -> {out}")
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"[settle] report -> {out}")
    if args.ledger_out:
        led = Path(args.ledger_out)
        new_rows = report["rows"] + report["supported"]["rows"]
        if args.dry_run:
            print(f"[settle] dry-run: would append {len(new_rows)} rows -> {led}")
        else:
            try:
                written, replaced = _append_ledger(led, new_rows)
            except (OSError, ValueError):
                print(f"[settle] refusing to append: {led} is not a JSON list", file=sys.stderr)
                return 2
            print(f"[settle] ledger -> {led} (+{written} rows"
                  + (f", {replaced} earlier row(s) replaced" if replaced else "") + ")")

    if not args.quiet:
        print(
            f"[settle] {report['date']}: {report['board_rows']} board rows + "
            f"{report['slip_legs']} slip legs -> {report['legs_total']} unique legs"
        )
        print(
            f"[settle] settled {report['settled']} "
            f"(W{report['wins']} L{report['losses']} V{report['half_win']} "
            f"U{report['half_loss']} P{report['pushes']}), "
            f"unsettleable {report['unsettleable']}"
        )
        print(
            f"[settle] result sources: {report['by_result_source']}; "
            f"closing odds on {report['closing_odds_found']}, CLV on {report['clv_known']} "
            f"({report['clv_usable']} corroborated)"
            + (
                f", {report['clv_suspect']} flagged as an uncorroborated quote"
                if report["clv_suspect"]
                else ""
            )
        )
        for s in report["slips"]:
            flag = "" if s["known_kind"] else "  (UNKNOWN KIND)"
            extra = f" [{s['verdict']}]" if s.get("verdict") else ""
            if s.get("booked") is False:
                extra += " (not booked)"
            print(f"[settle]   {s['kind']:>13} {s['legs']:>3} leg(s) -> {s['result']} pnl={s['pnl']}{extra}{flag}")
        sup = report["supported"]
        if sup["rows_total"] or sup["slip"]:
            print(
                f"[settle] supported (separate): {sup['rows_total']} rows, settled {sup['settled']} "
                f"(W{sup['wins']} L{sup['losses']} voids {sup['voids']}), "
                f"unsettleable {sup['unsettleable']}, hit rate {sup['hit_rate']}"
            )
        if report.get("panel"):
            print(f"[settle] {report['caption']}")
            print(f"[settle] {report['panel']['summary_line']}")
            for name, f in report["panel"]["families"].items():
                print(f"[settle]   family {name:<8} n={f['n']:<3} green {f['green_label']:<18} "
                      f"opposing {f['opposing_label']:<18} [{f['status']}]")
        for reason in report["unsettleable_reasons"]:
            print(f"[settle]   unsettleable: {reason}")
        for r in report["rows"]:
            if r["clv_suspect"]:
                print(f"[settle]   CLV UNUSABLE {r['marketType']} {r['fixture']}: {r['clv_note']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())