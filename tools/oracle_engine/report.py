"""[2026-10-04 P5 - engine-merge report] Slate-level report keys, as pure functions.

Ported from TS ``packages/engine/src/marketsV3/oracleBetMarketEngine.ts``
``runOracleBetMarketEngine`` (:9095-:9462) and its report-block builders, so the
Python engine can write the same slate keys ``runOracleBetMarketSlate`` returns
(plan §4.1 ``report.py`` row, §4.2 seam). Everything here is a pure function of
plain dicts: no clock, no I/O, no env. Same input twice => identical output.

**Plain English:** the engine decides the picks; this module writes the
paperwork that travels with them -- the top-5 verdict table, the "why was X
missing" tallies, the per-fixture cards, and the data-gap list. It decides
nothing and invents nothing: a figure the engine did not supply is ``None``
or absent, never a guess.

INPUT SHAPE (``result`` dict, TS field names, rows are contract rows -- build them
from ``selection.select_board`` output with ``rows_from_selection``):
    selected      list[row]   MONEY rows only (value/banker); drives noBet, top-5, counts
    supported     list[row]   optional Supported (0% stake) rows; shipped after money
                              rows in top39/selectedTop39 with track='supported'
    candidates    list[row]   every priced, gate-surviving candidate (pre-dedup)
    deduped       list[row]   optional; defaults to ``candidates`` deduped on
                              home|away|market (TS ``viableCount`` population)
    fixtures      list[fx]    one per analysed fixture (see below)
    reserves      list[row]   optional
    dropped       list[dict]  optional {key, fixture, league, market, reason}
    ceiling       int         default 39

``fx`` keys (all optional except home/away): eventId, league, tier, status
(default "ANALYZED"), eligible (default True), vetoedBy [str], candidates [row],
catalogue {marketType: odds}, stats (sidecar-style blob), venueSplitUsed,
newsIntel {home:[..], away:[..]}, greenFlags [flag], tally (an
``evidence.score_candidate`` result), regime, dqs, eliteCup, model, odds,
methodVerdict, finishingShadow, refereeShadow, hasGoalsSource, htInferred, and
pass-through blocks (qc, consensusExam, consistency, movement, protocol,
familyLadder).

INPUTS NO PYTHON MODULE PRODUCES YET (accepted as arguments, never recomputed):
    * ``finishingShadow`` / ``refereeShadow`` maths (TS ``shadowFinishingRegression``
      / ``shadowRefereeCards``) -- field-shaped, stay in P5 per the P1 log; the
      maths is NOT ported, only the row fields are stamped (None = not computed).
    * ``mdScreenCensus`` / ``selectionV3Census`` / ``sanityGates`` -- other
      phases own them; not built here. (``divergenceReport`` is built by
      ``build_divergence_report`` from the broad priced pool; ``run.py`` attaches it.)
    * ``analystVerdict`` -- ``analyst.py`` (P7); the fixture card carries ``None``.
"""
from __future__ import annotations

import dataclasses
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable, Optional

from .core import devig_power
from .rank_market import confidence_of

__all__ = [
    "assemble_slate",
    "attach_shadow_fields",
    "build_absolute_selection",
    "build_board_policy_census",
    "build_candidate_census",
    "build_divergence_report",
    "build_fixture_reports",
    "build_gap_manifest",
    "build_green_flags",
    "build_null_map_census",
    "build_null_map_row",
    "build_panel",
    "build_price_integrity_census",
    "build_report",
    "build_veto_census",
    "build_verdict_summary",
    "build_verdict_table",
    "categorize_veto",
    "family_of",
    "green_flag_score_of",
    "is_goals_family",
    "rows_from_selection",
]

CLV_HONESTY_NOTE = "Closing Line Value: Not yet determinable (pre-kickoff)."
PRICE_INTEGRITY_TOL_PP = 5.0
VL4_ELITE_CUP_AH_FLOOR = 2.5  # TS VL_CONSTS.v4EliteCupAhFloor (VL4_AH_FLOOR default)

# TS nullMap.ts NULL_MAP_FIELDS / TYPED_FIELD_ALIASES, verbatim.
NULL_MAP_FIELDS = (
    "xg", "goals", "overunder", "scoringConceding", "recentMatchDetails",
    "recentGoals", "h2h", "standings", "form", "availability", "lineup",
    "possessionValue", "recentCorners", "disciplinary",
)
_NULL_MAP_ALIASES = {
    "recentMatchDetails": ("recentMatches",),
    "recentCorners": ("corners",),
    "disciplinary": ("cards",),
}
_GOALS_SOURCE_FIELDS = ("goals", "recentGoals", "recentMatchDetails", "xg")

_DIRS = ("home", "away", "draw", "over", "under", "yes", "no")


# ── tiny helpers ─────────────────────────────────────────────────────────────
def _num(v: Any) -> Optional[float]:
    """Finite float or None. Numeric strings are accepted (SportyBet ships prices
    as JSON strings); bools and non-finite values are not numbers."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _fixed(x: float, nd: int) -> str:
    """JS ``Number.prototype.toFixed``: round-half-up on the exact binary value
    (Python's ``format`` rounds half-even, which differs on exact ties)."""
    q = Decimal(1).scaleb(-nd)
    return str(Decimal(x).quantize(q, rounding=ROUND_HALF_UP))


def _js_num(x: float) -> str:
    """JS ``String(number)`` for the integer/short-decimal values DQS takes."""
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def _js_round(x: float) -> int:
    """JS ``Math.round`` (half toward +inf)."""
    return int(math.floor(x + 0.5))


def _present(v: Any) -> bool:
    """nullMap.ts ``present``: non-empty own value; ``{}`` means 'nothing acquired'."""
    if v is None or isinstance(v, bool):
        return False
    if isinstance(v, (list, tuple)):
        return len(v) > 0
    if isinstance(v, str):
        return v.strip() != ""
    if isinstance(v, (int, float)):
        return math.isfinite(v)
    if isinstance(v, dict):
        return any(_present(x) for x in v.values())
    return False


def _key_of(fx: dict) -> str:
    return str(fx.get("eventId") or f"{fx.get('home')}-{fx.get('away')}")


def _name_of(fx: dict) -> str:
    """The fixture's plain display name, ``home v away``.

    NOT unique. [R13] Two fixtures on one slate share this string routinely —
    a senior and a U21 "Montenegro v Armenia" on 2026-10-05, for instance — so
    anything that KEYED on this name read the wrong fixture's stats, flags and
    gaps. Every key in this module is ``eventId`` (via :func:`_key_of`) or the
    row's ``eventId``; :func:`display_name` is for prose only, and it
    disambiguates a duplicate by appending league and kickoff.
    """
    return f"{fx.get('home')} v {fx.get('away')}"


def display_name(fx: dict, *, all_fixtures: Optional[Iterable[dict]] = None) -> str:
    """``home v away``, disambiguated when a sibling fixture carries the same name.

    [R13] "Montenegro v Armenia — U21, 14:30Z" rather than two indistinguishable
    "Montenegro v Armenia" lines on the same page. Only fires on a genuine
    collision, so the ordinary single-fixture case is byte-for-byte unchanged.
    """
    name = _name_of(fx)
    others = [
        o for o in (all_fixtures or ())
        if _name_of(o) == name and str(_key_of(o)) != str(_key_of(fx))
    ]
    if not others:
        return name
    league = str(fx.get("league") or "").strip()
    ko = str(fx.get("kickoffUtc") or fx.get("kickoff_utc") or "").strip()
    ko_short = f"{ko[11:16]}Z" if len(ko) >= 16 and ko[10:11] in ("T", " ") else ko
    tail = ", ".join(p for p in (league, ko_short) if p)
    return f"{name} — {tail}" if tail else name


def _is_analyzed(fx: dict) -> bool:
    return fx.get("status", "ANALYZED") == "ANALYZED"


# ── market families (TS engineFamilyOf / isGoalsFamilyMarket) ────────────────
def family_of(market_type: str) -> str:
    s = market_type
    if s.startswith("ah_"):
        return "asian-handicap"
    if s.startswith("gb_"):
        return "goal-bounds"
    if s in ("bh_under15_yes", "bh_under15_no"):
        return "both-halves"
    if s in ("dc1x_and_over25", "dc12_and_over25", "dcx2_and_over25"):
        return "dc-combo"
    if s.startswith("sh_dc"):
        return "sh-double-chance"
    if s.startswith(("dc_", "dnb_")):
        return "insurance"
    if s.startswith("btts_"):
        return "btts"
    if s.startswith("team_"):
        return "team-totals"
    if s.startswith("fh_"):
        return "fh-totals"
    if s.startswith("sh_"):
        return "sh-totals"
    if s in ("home_or_over25", "away_or_over25"):
        return "or-side"
    if s.startswith("corners_"):
        return "corners"
    if s.startswith(("over", "under")):
        return "goals-ou"
    return "result"


_GOALS_FAMILY_A = re.compile(
    r"^(over\d|team_(home|away)_over\d|btts_yes|fh_over\d|sh_over\d|sh_dc_\d"
    r"|home_either_half|away_either_half)"
)
_GOALS_FAMILY_B = re.compile(r"^(home|away)_or_over\d")


def is_goals_family(market_type: str) -> bool:
    return bool(_GOALS_FAMILY_A.match(market_type) or _GOALS_FAMILY_B.match(market_type))


# ── verdict table / summary (TS :9095-:9130) ─────────────────────────────────
def build_verdict_table(selected: list[dict]) -> list[dict]:
    """Top-5 of the board. ``classification``/``why`` are None/"" on a row that
    carries no rank_market output rather than a guessed label."""
    out = []
    for i, c in enumerate(selected[:5]):
        mp, edge = _num(c.get("modelProb")), _num(c.get("edge"))
        out.append(
            {
                "rank": i + 1,
                "market": f"{c.get('home')} v {c.get('away')} | {c.get('market')}",
                "probabilityScore": f"{_fixed(mp * 100, 1)}%" if mp is not None else "n/a",
                "classification": c.get("classification"),
                "modelMarketDiff": edge * 100 if edge is not None else None,
                "why": c.get("rationale") or "",
            }
        )
    return out


def build_verdict_summary(selected: list[dict]) -> dict:
    """``confidence`` is read from the top row's rank_market ``overallScore``
    (:9414-:9418, via ``rank_market.confidence_of``); a row with no score reads
    as 0 => "Low", exactly as the TS comparison on ``undefined`` does."""
    top = selected[0] if selected else None
    label = f"{top.get('home')} v {top.get('away')} | {top.get('market')}" if top else "N/A"
    thin = [d for d in (_num(c.get("dqs")) for c in selected) if d is not None and d < 50]
    if thin:
        risk = f"Low data quality (min DQS {_js_num(min(thin))})"
    elif top:
        risk = "Model-market divergence (G1 proximity)"
    else:
        risk = "No qualifying candidates"
    score = _num(top.get("overallScore")) if top else None
    return {
        "bestSupported": label,
        "userSelected": label,
        "biggestRisk": risk,
        "confidence": confidence_of(score if score is not None else 0.0),
    }


# ── gap manifest (TS :9143-:9158) ────────────────────────────────────────────
def _stat(fx: dict, name: str) -> Any:
    st = fx.get("stats") or {}
    return st.get(name) if st.get(name) is not None else fx.get(name)


def build_gap_manifest(fixtures: Iterable[dict]) -> list[dict]:
    """Which inputs each eligible fixture lacks (never fabricated).

    [R13] Fixture NAMES go through `display_name(..., all_fixtures=fixtures)`, so
    two same-named fixtures (a senior and a U21 "Montenegro v Armenia") are
    distinguishable in the manifest instead of appearing as two identical rows.
    This site used the bare `_name_of`, which is why `display_name` shipped with
    no production caller and the R13 guarantee was not actually delivered here.
    """
    fixtures = list(fixtures)
    out = []
    for fx in fixtures:
        if not fx.get("eligible", True):
            continue
        missing = []
        xg = _stat(fx, "xg") or {}
        if xg.get("home") is None or xg.get("away") is None:
            missing.append("xg")
        form = _stat(fx, "form") or {}
        if (form.get("home") or {}).get("last5") is None or (form.get("away") or {}).get("last5") is None:
            missing.append("form")
        h2h = _stat(fx, "h2h") or {}
        if (_num(h2h.get("total")) or 0) <= 0:
            missing.append("h2h")
        if fx.get("venueSplitUsed") is None:
            missing.append("venueSplit")
        news = fx.get("newsIntel") or {}
        if not news.get("home") and not news.get("away"):
            missing.append("newsIntel")
        if missing:
            out.append({"key": _key_of(fx), "fixture": display_name(fx, all_fixtures=fixtures), "missing": missing})
    return out


# ── veto census (TS :9259-:9296) ─────────────────────────────────────────────
_VETO_CATEGORIES = (  # order matters: first substring hit wins (TS if-chain)
    ("under-ban", "under-ban (owner rule)"),
    ("handicap risk", "O1 handicap risk (-1.5 downgrade)"),
    ("high-stakes deflator", "O2 derby deflator pivot"),
    ("travelling favourite", "O3 travelling-favourite guard"),
    ("cross-market inconsistent", "gate5 book-internal check"),
    ("stale/error bar", "totals stale-quote detector"),
    ("below min-edge", "min-edge bar"),
    ("negative true EV", "EV floor"),
    ("insufficient data backing", "data-backing (≥2 corroboration)"),
    ("archetype filter", "league archetype"),
    ("combo decoupled", "combo leg edge"),
    ("deep total", "deep-total λ guard"),
    ("DRI veto", "defensive resilience"),
    ("goals-down profile", "goals-down profile"),
    ("no corroborating scraped signal", "zero corroboration"),
    ("capped", "implausible-edge cap"),
    ("NO BET (news)", "news conflict"),
    ("youth/reserve/women league pivot", "youth/women goals-pivot"),
    ("side-data gate", "side-data support"),
    ("or-side re-rank", "or-side re-rank"),
    # [2026-10-04 F] The Python engine's own reason spellings (gates_policy.py,
    # candidates.py, oracle_indep_run._gate_notes). Without these every Python
    # veto -- 3,900+ on the 10-02 golden day -- landed in "other". Checked AFTER
    # the TS needles, so a TS string is categorised exactly as before.
    ("Under ban:", "under-ban (owner rule)"),
    ("G1 divergence", "G1 market divergence"),
    ("G2 1X2 model", "G2 1X2 model floor"),
    ("G3 BTTS Yes vs Heavy Superior", "G3 BTTS vs heavy superior"),
    ("G4 BTTS No vs O2.5", "G4 BTTS No vs Over 2.5"),
    ("G5 DC12 draw", "G5 DC12 draw"),
    ("G6 Away Win long price", "G6 away long price"),
    ("G7 strong 1X2 lean", "G7 1X2 lean over Over 2.5"),
    ("v4.1 tail BLOCKED", "tail market without real xG"),
    ("v4.1 half-DC/DNB", "half-DC/DNB artifact"),
    ("SUSPENDED ", "suspended pattern"),
    ("VL-7 BTTS banned", "VL-7 BTTS ban (protocol)"),
    ("VL-1 combo banned", "VL-1 combo ban (protocol)"),
    ("S5 late window", "S5 kickoff lead"),
    ("S5 kickoff in", "S5 kickoff lead"),
    ("kickoff inside", "kickoff hard buffer"),
    ("kickoff passed", "kickoff hard buffer"),
    ("kickoff unparseable", "kickoff hard buffer"),
    ("DC12 rejected", "DC12 case"),
)


def categorize_veto(v: str) -> str:
    for needle, cat in _VETO_CATEGORIES:
        if needle in v:
            return cat
    return "other"


def build_veto_census(fixtures: Iterable[dict]) -> dict:
    by_cat: dict[str, int] = {}
    samples: dict[str, list[str]] = {}
    total = 0
    for fx in fixtures:
        for v in fx.get("vetoedBy") or []:
            total += 1
            cat = categorize_veto(v)
            by_cat[cat] = by_cat.get(cat, 0) + 1
            bucket = samples.setdefault(cat, [])
            if len(bucket) < 3 and v not in bucket:
                bucket.append(v)
    return {"total": total, "byCategory": by_cat, "samples": samples}


def build_candidate_census(
    *, veto_total: int, veto_by_category: dict, priced_eligible: int, viable_deduped: int, shipped: int
) -> dict:
    """Enumeration funnel (TS ``buildCandidateCensus``): enumerated >= pricedEligible
    >= viableDeduped >= shipped."""
    return {
        "enumerated": veto_total + priced_eligible,
        "pricedEligible": priced_eligible,
        "viableDeduped": viable_deduped,
        "vetoedByCategory": dict(veto_by_category),
        "shipped": shipped,
    }


# ── null map (TS nullMap.ts) ─────────────────────────────────────────────────
def _blocks(stats: Any) -> list[dict]:
    if not isinstance(stats, dict):
        return []
    inner = stats.get("stats")
    return [stats, inner] if isinstance(inner, dict) else [stats]


def _field_present(field: str, blocks: list[dict]) -> bool:
    if any(_present(b.get(field)) for b in blocks):
        return True
    return any(_present(b.get(a)) for a in _NULL_MAP_ALIASES.get(field, ()) for b in blocks)


def build_null_map_row(fx: dict, *, all_fixtures: Optional[Iterable[dict]] = None) -> dict:
    """One fixture's coverage row, from its sidecar-style ``stats`` blob.
    ``hasGoalsSource`` defaults to 'any of goals/recentGoals/recentMatchDetails/xg
    present' when the caller does not state it."""
    blocks = _blocks(fx.get("stats"))
    missing = [f for f in NULL_MAP_FIELDS if not _field_present(f, blocks)]
    has_goals = fx.get("hasGoalsSource")
    if has_goals is None:
        has_goals = any(_field_present(f, blocks) for f in _GOALS_SOURCE_FIELDS)
    present_count = len(NULL_MAP_FIELDS) - len(missing)
    return {
        "key": _key_of(fx),
        # [R13] Pass the sibling set when the caller has it, so a shared name is
        # disambiguated here as well as on the card and the gap manifest.
        "fixture": display_name(fx, all_fixtures=all_fixtures),
        "league": fx.get("league") or "",
        "missing": missing,
        "presentCount": present_count,
        "fieldCount": len(NULL_MAP_FIELDS),
        "coverageShare": present_count / len(NULL_MAP_FIELDS),
        "noGoalsSource": has_goals is False,
        "htInferred": int(fx.get("htInferred") or 0),
    }


def build_null_map_census(rows: list[dict], mode: str = "shadow") -> Optional[dict]:
    if mode == "off":
        return None
    missing_by_field = {f: 0 for f in NULL_MAP_FIELDS}
    no_goals: list[str] = []
    for r in rows:
        for f in r["missing"]:
            if f in missing_by_field:
                missing_by_field[f] += 1
        if r["noGoalsSource"]:
            no_goals.append(r["key"])
    ordered = sorted(rows, key=lambda r: (r["coverageShare"], r["fixture"]))
    mean = sum(r["coverageShare"] for r in ordered) / len(ordered) if ordered else 0
    return {
        "mode": mode,
        "fixturesAudited": len(ordered),
        "fieldCount": len(NULL_MAP_FIELDS),
        "missingByField": missing_by_field,
        "meanCoverageShare": mean,
        "noGoalsSourceCount": len(no_goals),
        "noGoalsSource": no_goals,
        "fixtures": [r for r in ordered if r["missing"] or r["noGoalsSource"]],
        "note": (
            "The null map records which granular fields are ABSENT. Absence is neither "
            "corruption (matchPlausibility) nor a board gap (the data-backing veto) -- it "
            "is the coverage statement, and `missingByField` describes the FEED rather "
            "than any one fixture."
        ),
    }


# ── divergence report (TS divergenceReport.ts, verbatim port) ────────────────
# [2026-10-05 C] Model-vs-de-vigged-market edge over the BROAD priced set, grouped
# by (market class, league family, label). Evidence about the BOOK: report-only,
# never read by any pricing/gating/selection path (same law as TS).
DIV_BLIND_SPOT_PP = 10
DIV_STRONG_BLIND_SPOT_PP = 15
DIV_MIN_N_FOR_PATTERN = 3
DIV_MIN_BLIND_SHARE = 0.5
_WOMEN_YOUTH = re.compile(r"\b(women'?s?|ladies|female|girls|youth|juniors?|academy|reserves?)\b",
                          re.I)
_LEAGUE_SUBGROUP = re.compile(r"\s*[,—-]\s*(group|grp|division|div)\b[^,]*$", re.I)


def league_family(league: Any) -> str:
    """TS ``leagueFamily``: strip a league's sub-group so one competition is one
    family; a women's/youth marker the strip would erase keeps the original."""
    name = str(league or "").strip()
    if name == "":
        return "Unknown"
    trimmed = _LEAGUE_SUBGROUP.sub("", name, count=1).strip()
    if "," in trimmed:
        trimmed = trimmed.split(",")[0].strip()
    if trimmed == "":
        trimmed = name
    if _WOMEN_YOUTH.search(name) and not _WOMEN_YOUTH.search(trimmed):
        return name
    return trimmed


def market_class(market_type: Any, market: Any = None) -> str:
    """TS ``marketClass``: half prefix, then family, then "Other"."""
    mt = str(market_type or "").lower()
    low = str(market or "").lower()
    is_sh = "2nd half" in low or low.startswith("2h") or mt.startswith("sh_")
    is_fh = "1st half" in low or low.startswith("1h") or mt.startswith("fh_")
    prefix = "2H " if is_sh else "1H " if is_fh else ""

    def has(*needles: str) -> bool:
        return any(mt.startswith(n) or n in low for n in needles)

    if has("dc1x_and", "dc12_and", "dcx2_and") or "& over" in low or "& over/under" in low:
        return f"{prefix}Combo"
    if mt.startswith("bh_") or "both halves" in low:
        return f"{prefix}Both Halves"
    if mt.startswith("gb_") or "goal bounds" in low:
        return f"{prefix}Goal Bounds"
    if has("corner"):
        return f"{prefix}Corners"
    if has("shots_"):
        return f"{prefix}Shots"
    if mt.startswith("team_") or ("team" in low and ("over" in low or "under" in low)):
        return f"{prefix}Team Total"
    if mt.startswith("dc_") or "double chance" in low:
        return f"{prefix}DC"
    if mt.startswith("dnb_") or "draw no bet" in low:
        return f"{prefix}DNB"
    if mt.startswith("btts_") or "gg/ng" in low or "both teams" in low:
        return f"{prefix}BTTS"
    if mt.startswith("ah_") or "asian handicap" in low:
        return f"{prefix}AH"
    if mt.startswith("home_or_") or mt.startswith("away_or_") or " or over" in low:
        return f"{prefix}Side-or-Over"
    if mt.startswith("over") or mt.startswith("under") or "over/under" in low:
        return f"{prefix}Total O/U"
    if mt.startswith("match_result"):
        return "1X2"
    return "Other"


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _jsum(xs: Iterable[float]) -> float:
    """Left-to-right float sum, as JS ``reduce((a, b) => a + b, 0)``. Python
    3.12+ ``sum`` of floats is compensated (Neumaier) and rounds differently,
    which reorders exploitability ties against the TS report."""
    t = 0.0
    for x in xs:
        t += x
    return t


def _mean(xs: list[float]) -> Optional[float]:
    return None if not xs else _jsum(xs) / len(xs)


def _div_group(key: tuple, bucket: list[dict]) -> dict:
    edges = [(c["modelProb"] - c["marketFair"]) * 100 for c in bucket]
    abss = [abs(e) for e in edges]
    n = len(bucket)
    m_abs = _mean(abss)
    return {
        "group": list(key), "marketClass": key[0], "leagueFamily": key[1],
        "fixtures": len({f"{c.get('home')}|{c.get('away')}" for c in bucket}),
        "n": n, "meanEdgePp": _mean(edges), "meanAbsEdgePp": m_abs,
        "shareOver10pp": 0 if n == 0 else sum(1 for a in abss if a > DIV_BLIND_SPOT_PP) / n,
        "shareOver15pp": 0 if n == 0 else sum(1 for a in abss if a > DIV_STRONG_BLIND_SPOT_PP) / n,
        "maxAbsEdgePp": max(abss) if abss else None,
        "exploitability": n * (m_abs or 0),
    }


def _div_rollup(rows: list[dict], pick) -> list[dict]:
    acc: dict[str, dict] = {}
    for r in rows:
        a = acc.setdefault(pick(r), {"n": 0, "edge": [], "abs": []})
        a["n"] += r["n"]
        if _finite(r["meanEdgePp"]):
            a["edge"].append(r["meanEdgePp"] * r["n"])
        if _finite(r["meanAbsEdgePp"]):
            a["abs"].append(r["meanAbsEdgePp"] * r["n"])
    out = []
    for k, a in acc.items():
        me = None if a["n"] == 0 else _jsum(a["edge"]) / a["n"]
        ma = None if a["n"] == 0 else _jsum(a["abs"]) / a["n"]
        out.append({"key": k, "n": a["n"], "meanEdgePp": me, "meanAbsEdgePp": ma,
                    "exploitability": a["n"] * (ma or 0)})
    return sorted(out, key=lambda e: -e["exploitability"])


def build_divergence_report(candidates: Iterable[dict], *, generated_at: str,
                            mode: str = "shadow") -> Optional[dict]:
    """TS ``buildDivergenceReport``. ``candidates`` carry home, away, league,
    market (label), marketType, modelProb and marketFair; a row without a finite
    pair is counted in ``candidatesSkippedNoMarketFair``, never guessed. Mode
    "off" -> None (the caller omits the key). The Python caller feeds the whole
    priced pool while the TS caller feeds each fixture's top candidates, so
    ``candidatesExamined`` is deliberately not comparable across engines."""
    if mode == "off":
        return None
    examined, skipped = [], 0
    for c in candidates or []:
        if _finite(c.get("modelProb")) and _finite(c.get("marketFair")):
            examined.append(c)
        else:
            skipped += 1
    groups: dict[tuple, list[dict]] = {}
    for c in examined:
        label = str(c.get("market") or "").strip() or (c.get("marketType") if c.get("marketType") is not None else "unknown")
        key = (market_class(c.get("marketType"), c.get("market")), league_family(c.get("league")), label)
        groups.setdefault(key, []).append(c)
    all_g = [_div_group(k, rows) for k, rows in groups.items()]
    ranked = sorted(all_g, key=lambda g: -g["exploitability"])
    blind = [r for r in ranked if r["n"] >= DIV_MIN_N_FOR_PATTERN and r["shareOver10pp"] >= DIV_MIN_BLIND_SHARE
             and (r["meanAbsEdgePp"] or 0) > DIV_BLIND_SPOT_PP]
    strong = [r for r in blind if (r["meanAbsEdgePp"] or 0) > DIV_STRONG_BLIND_SPOT_PP]
    abs_edges = [abs((c["modelProb"] - c["marketFair"]) * 100) for c in examined]
    matrix = []
    for e in _div_rollup(all_g, lambda r: f"{r['leagueFamily']}\u0000{r['marketClass']}")[:40]:
        fam, _, cls = e["key"].partition("\u0000")
        matrix.append({"leagueFamily": fam, "marketClass": cls, "n": e["n"],
                       "meanAbsEdgePp": e["meanAbsEdgePp"], "exploitability": e["exploitability"]})
    return {
        "mode": mode,
        "generatedAt": generated_at,
        "bars": {"blindSpotPp": DIV_BLIND_SPOT_PP, "strongPp": DIV_STRONG_BLIND_SPOT_PP,
                 "minN": DIV_MIN_N_FOR_PATTERN, "minBlindShare": DIV_MIN_BLIND_SHARE},
        "candidatesExamined": len(examined),
        "candidatesSkippedNoMarketFair": skipped,
        "marketGroups": len(all_g),
        "summary": {
            "meanAbsEdgePp": _mean(abs_edges),
            "shareOver10pp": 0 if not abs_edges else sum(1 for a in abs_edges if a > DIV_BLIND_SPOT_PP) / len(abs_edges),
            "shareOver15pp": 0 if not abs_edges else
            sum(1 for a in abs_edges if a > DIV_STRONG_BLIND_SPOT_PP) / len(abs_edges),
        },
        "blindSpotCount": len(blind),
        "strongBlindSpotCount": len(strong),
        "marketGroupsRanked": ranked[:80],
        "blindSpots": blind[:60],
        "strongBlindSpots": strong[:30],
        "byMarketClass": _div_rollup(all_g, lambda r: r["marketClass"]),
        "byLeagueFamily": _div_rollup(all_g, lambda r: r["leagueFamily"])[:40],
        "byFamilyMatrix": matrix,
        "note": ("Divergence is evidence about the BOOK, never about the fixture. It does not enter the "
                 "tally and does not select the seat — it has its own ranking key (exploitability). "
                 f"Groups with n < {DIV_MIN_N_FOR_PATTERN} are reported but never tagged a pattern."),
    }


# ── price integrity (TS priceIntegrity.ts, candidate-leg half) ───────────────
def _compare_candidate(c: dict, odds: float, catalogue: dict, tol_pp: float) -> dict:
    mt = str(c.get("marketType"))
    base = {
        "key": f"candidate:{mt}",
        "label": f"{c.get('market')} (shipped)",
        "marketType": mt,
        "fixedOdds": odds,
        "fixedImplied": 1 / odds,
    }
    cat = _num(catalogue.get(mt))
    if cat is None or cat <= 1:
        return {**base, "catalogueOdds": None, "catalogueImplied": None, "deltaPp": None, "verdict": "unmirrored"}
    delta = abs(base["fixedImplied"] - 1 / cat) * 100
    return {
        **base,
        "catalogueOdds": cat,
        "catalogueImplied": 1 / cat,
        "deltaPp": delta,
        "verdict": "mismatch" if delta > tol_pp else "match",
    }


def build_price_integrity_census(
    fixtures: Iterable[dict], tol_pp: float = PRICE_INTEGRITY_TOL_PP, mode: str = "shadow"
) -> Optional[dict]:
    """Shipped price vs the same market's catalogue price, on |delta implied| pp.

    Only the CANDIDATE-leg population is built: the TS "fixed-key" half read typed
    odds blocks that arrive as empty placeholders on the delivered feed, so it is
    reported as ``fixedKeyLegsChecked: 0`` (a visible fact, not a silent gap).
    ``fx.catalogue`` is {marketType: decimal odds}, injected by the caller.
    """
    if mode == "off":
        return None
    rows: list[dict] = []
    mismatch_by_mt: dict[str, int] = {}
    unmirrored_types: set[str] = set()
    quarantined: list[str] = []
    checked = matched = mismatched = unmirrored = cand_legs = with_twin = 0
    # [R13] Same disambiguation as the gap manifest and the fixture cards: a
    # name shared by two fixtures must not produce two identical report rows.
    fixtures = list(fixtures)
    for fx in fixtures:
        catalogue = fx.get("catalogue") or {}
        findings = []
        for c in fx.get("candidates") or []:
            odds = _num(c.get("bookOdds"))
            if odds is None or odds <= 1:
                continue
            findings.append(_compare_candidate(c, odds, catalogue, tol_pp))
        if not findings:
            continue
        checked += 1
        cand_legs += len(findings)
        with_twin += sum(1 for f in findings if f["verdict"] != "unmirrored")
        f_match = f_mis = f_unm = 0
        worst: Optional[float] = None
        for f in findings:
            if f["verdict"] == "match":
                matched += 1
                f_match += 1
            elif f["verdict"] == "mismatch":
                mismatched += 1
                f_mis += 1
                mismatch_by_mt[f["marketType"]] = mismatch_by_mt.get(f["marketType"], 0) + 1
            else:
                unmirrored += 1
                f_unm += 1
                unmirrored_types.add(f["marketType"])
            if f["deltaPp"] is not None and (worst is None or f["deltaPp"] > worst):
                worst = f["deltaPp"]
        is_q = mode == "on" and f_mis > 0
        if is_q:
            quarantined.append(_key_of(fx))
        if f_mis or f_unm:
            rows.append(
                {
                    "key": _key_of(fx),
                    "fixture": display_name(fx, all_fixtures=fixtures),
                    "league": fx.get("league") or "",
                    "fixedKeyLegs": 0,
                    "candidateLegs": len(findings),
                    "legsChecked": len(findings),
                    "matched": f_match,
                    "mismatched": f_mis,
                    "unmirrored": f_unm,
                    "worstDeltaPp": worst,
                    "quarantined": is_q,
                    "findings": findings,
                }
            )
    rows.sort(key=lambda r: (-r["mismatched"], -(r["worstDeltaPp"] or 0)))
    return {
        "mode": mode,
        "tolPp": tol_pp,
        "fixturesChecked": checked,
        "legsChecked": cand_legs,
        "fixedKeyLegsChecked": 0,
        "candidateLegsChecked": cand_legs,
        "matched": matched,
        "mismatched": mismatched,
        "unmirrored": unmirrored,
        "mismatchByMarketType": mismatch_by_mt,
        "quarantined": quarantined if mode == "on" else [],
        "fixtures": rows,
        "unmirroredMarketTypes": sorted(unmirrored_types),
        "candidateCoverageAbsent": cand_legs > 0 and with_twin == 0,
        "note": (
            "Price integrity compares the price each SHIPPED row carries against the same "
            f"market's price inside allMarkets, on |delta implied probability| in pp (tol {_js_num(tol_pp)}pp). "
            "A mismatch means the shipped price does not appear in the book the owner is "
            "betting into. Absence of a catalogue twin is a GAP, reported as unmirrored, "
            "never as a mismatch."
        ),
    }


# ── board policy census ──────────────────────────────────────────────────────
def build_board_policy_census(
    selected: list[dict], deduped: list[dict], *, ceiling: int = 39, dropped: Optional[list[dict]] = None
) -> dict:
    """Python-native replacement for the TS shadow-only ``boardPolicyCensus``
    (``selectionPolicyV2`` is NOT ported; v3 selection owns the real policy).
    Same family of fields -- what was seen, what boarded, by tier, by league, how
    goals-heavy, and why rows dropped -- but tiers are the v3 tracks
    (value/banker/supported), not the v2 A/B/C. ``dropped`` is supplied by
    ``selection.py`` ({key, fixture, league, market, reason}); never invented."""
    by_tier: dict[str, int] = {}
    by_league: dict[str, int] = {}
    goals = 0
    for r in selected:
        by_tier[str(r.get("track"))] = by_tier.get(str(r.get("track")), 0) + 1
        lg = str(r.get("league") or "unknown")
        by_league[lg] = by_league.get(lg, 0) + 1
        if is_goals_family(str(r.get("marketType") or "")):
            goals += 1
    by_reason: dict[str, int] = {}
    for d in dropped or []:
        by_reason[str(d.get("reason"))] = by_reason.get(str(d.get("reason")), 0) + 1
    return {
        "mode": "on",
        "n": ceiling,
        "seen": len(deduped),
        "boarded": len(selected),
        "byTier": by_tier,
        "byLeagueFamily": by_league,
        "droppedByReason": by_reason,
        "goalsShare": goals / len(selected) if selected else 0,
        "dropped": [
            {k: d.get(k) for k in ("key", "fixture", "league", "market", "reason")} for d in (dropped or [])
        ],
    }


# ── per-fixture blocks ───────────────────────────────────────────────────────
def green_flag_score_of(green_flags: dict) -> float:
    """TS ``greenFlagScoreOf``: data flags weigh 1, signal flags 0.5, /6, capped
    at 1. Unknown strengths weigh 0 -- never fabricated weight."""
    score = 0.0
    for f in green_flags.get("flags") or []:
        s = f.get("strength")
        score += 1.0 if s == "data" else 0.5 if s == "signal" else 0.0
    return min(1.0, score / 6)


def _norm_dir(d: Any) -> str:
    """A flag's direction tag: which claim side it supports. ``against:<side>``
    marks a contradicting vote; anything unrecognised is "neutral"."""
    if isinstance(d, str):
        base = d[8:] if d.startswith("against:") else d
        if base in _DIRS:
            return d
    return "neutral"


def build_green_flags(fx: dict) -> dict:
    """Flags (with ``dir``) + roll-up. Flags come from ``fx.greenFlags`` (the
    regime/stats flags the evidence stage produced) and, when ``fx.tally`` is an
    ``evidence.score_candidate`` result, one flag per non-neutral block vote --
    so the report shows the SAME votes the C'/X' gate counted, never a second
    opinion. A non-analysed fixture gets the empty block (TS ``buildEmptyGreenFlags``)."""
    cands = fx.get("candidates") or []
    if not _is_analyzed(fx):
        return {"flags": [], "flagCount": 0, "strength": 0, "completeness": 0, "regime": "unknown",
                "dqs": 0, "recommended": None, "greenFlagScore": 0.0}
    flags = []
    for f in fx.get("greenFlags") or []:
        out = {
            "kind": f.get("kind", "stats"),
            "label": f.get("label", ""),
            "basis": f.get("basis", ""),
            "strength": f.get("strength", ""),
            "dir": _norm_dir(f.get("dir")),
        }
        if f.get("sampleSize") is not None:
            out["sampleSize"] = f["sampleSize"]
        flags.append(out)
    tally = fx.get("tally") or {}
    side = (tally.get("claim") or {}).get("side")
    for b in tally.get("blocks") or []:
        v = b.get("vote", 0)
        if not v:
            continue
        flags.append(
            {
                "kind": "tally",
                "label": f"{b.get('block')}: {b.get('observed')}",
                "basis": str(b.get("block")),
                "strength": "data",
                "dir": _norm_dir(side if v > 0 else f"against:{side}"),
            }
        )
    # [Phase 7 R9] The "recommended" leg is the best GATE-PASSING candidate —
    # never `cands[0]`, which is rank order INCLUDING gated rows. A card that
    # shows "Over 4.0 @ 3.90" while the board ships a different leg is the
    # defect this fixes. No gate-passer => "NO BET", never a gated leg.
    passing = [c for c in cands if c.get("gatePass")]
    top = passing[0] if passing else None
    tally = fx.get("tally") or {}
    gf = {
        "flags": flags,
        "flagCount": len(flags),
        # [Phase 7 R10] `overallScore` is never set by the Python candidates, so
        # this read 0 on every fixture. Strength is the tally's own
        # C-minus-X score, which is what the gate actually counted.
        "strength": tally.get("greenFlagScore", tally.get("c", 0) - tally.get("x", 0))
        if tally.get("claim") else 0,
        "completeness": fx.get("dqs") or 0,
        "regime": fx.get("regime") or "balanced",
        "dqs": fx.get("dqs") or 0,
        "recommended": (
            f"{top.get('market')} @ {_fixed(_num(top.get('bookOdds')) or 0, 2)}" if top else "NO BET"
        ),
    }
    gf["greenFlagScore"] = green_flag_score_of(gf)
    return gf


def _ah_meets_floor(market: str, elite_cup: bool) -> bool:
    if not elite_cup:
        return True
    m = re.search(r"([+-]?\d+(?:\.\d+)?)", market)
    return bool(m) and abs(float(m.group(1))) >= VL4_ELITE_CUP_AH_FLOOR


def build_absolute_selection(candidates: list[dict], *, elite_cup: bool = False) -> dict:
    """BTB §26 seven-slot block (TS ``buildEngineAbsoluteSelection`` :3803).
    ``candidates`` are the fixture's priced rows in engine rank order; a row
    qualifies iff ``gatePass`` and ``ev > 0``. Ties break by input order (stable
    sort), matching the TS ``Array.sort``."""
    rows = []
    for c in candidates:
        ev, odds, prob = _num(c.get("ev")), _num(c.get("bookOdds")), _num(c.get("modelProb"))
        rows.append(
            {
                "market": c.get("market"),
                "odds": odds if odds is not None else 0.0,
                "ev": ev if ev is not None else 0.0,
                "modelProb": prob if prob is not None else 0.0,
                "family": family_of(str(c.get("marketType") or "")),
                "reason": c.get("rationale") or "",
                "gatePass": bool(c.get("gatePass", True)),
                "marketType": str(c.get("marketType") or ""),
                "gem": bool(c.get("gem")),
            }
        )

    def slot(r: Optional[dict]) -> Optional[dict]:
        if r is None:
            return None
        return {k: r[k] for k in ("market", "odds", "ev", "modelProb", "family", "reason")}

    def by_ev(rs: list[dict]) -> list[dict]:
        return sorted(rs, key=lambda r: -r["ev"])

    qualifying = [r for r in rows if r["gatePass"] and r["ev"] > 0]
    rejected = [r for r in rows if not (r["gatePass"] and r["ev"] > 0)]
    best = by_ev(qualifying)[0] if qualifying else None
    alt_pool = [r for r in qualifying if best is None or (r["market"] != best["market"] and r["family"] != best["family"])]
    best_alt = by_ev(alt_pool)[0] if alt_pool else None
    ah = by_ev([r for r in qualifying if r["family"] == "asian-handicap" and _ah_meets_floor(str(r["market"]), elite_cup)])
    best_ah = ah[0] if ah else None
    # DELIBERATE FIX vs TS (:3862 region): TS filters family === "goals-total", a family
    # engineFamilyOf stopped emitting at RC2 (now "goals-ou"), so TS's bestAsianTotal is
    # always null. Here it reads "goals-ou" and can actually fill.
    totals = by_ev([r for r in qualifying if r["family"] == "goals-ou"])
    gems = by_ev([r for r in rows if r["gem"] and r["gatePass"] and r["ev"] > 0])
    avoid = sorted(rejected, key=lambda r: -r["modelProb"])[0] if rejected else None
    if qualifying:
        verdict = f"BEST BET: {best['market']} @ {_fixed(best['odds'], 2)} (EV +{_fixed(best['ev'] * 100, 1)}%)."
    else:
        verdict = "NO BET — no market meets the evidence/EV threshold (BTB §31)."
    return {
        "bestBet": slot(best),
        "bestAlternative": slot(best_alt),
        "bestAsianHandicap": slot(best_ah),
        "bestAsianTotal": slot(totals[0] if totals else None),
        "bestGem": slot(gems[0] if gems else None),
        "avoid": slot(avoid),
        "verdict": verdict,
        "noBet": not qualifying,
    }


def _empty_absolute_selection() -> dict:
    return {"bestBet": None, "bestAlternative": None, "bestAsianHandicap": None, "bestAsianTotal": None,
            "bestGem": None, "avoid": None, "verdict": "NO BET — fixture not analyzed.", "noBet": True}


def build_panel(fx: dict) -> Optional[dict]:
    """Model-vs-market panel (TS ``buildEnginePanel`` :4029). Needs ``fx.model``
    ({pHome,pDraw,pAway,pBttsYes,pOver:{"1.5":p,...}} from the grid) -- without it
    there is nothing honest to show, so ``None`` (key omitted). Market side is
    DE-VIGGED with ``core.devig_power`` (the TS panel used raw 1/odds for BTTS)."""
    m = fx.get("model")
    if not m:
        return None
    odds = fx.get("odds") or {}

    def pct(x: float) -> float:
        return _js_round(x * 1000) / 10

    def row(label: str, model: float, market: Optional[float]) -> dict:
        return {
            "label": label,
            "modelPct": pct(model),
            "marketPct": pct(market) if market is not None else None,
            "deltaPct": pct(model - market) if market is not None else None,
        }

    def fair(*xs: Any) -> Optional[list[float]]:
        vals = [_num(x) for x in xs]
        return devig_power([v for v in vals if v is not None]) if all(v is not None and v > 1 for v in vals) else None

    o1 = odds.get("1x2") or {}
    f3 = fair(o1.get("home"), o1.get("draw"), o1.get("away"))
    ob = odds.get("btts") or {}
    f2 = fair(ob.get("yes"), ob.get("no"))
    btts = float(m.get("pBttsYes", 0))
    ou = []
    for line in (1.5, 2.5, 3.5, 4.5):
        over = float((m.get("pOver") or {}).get(str(line), 0))
        ou.append({"line": line, "overPct": pct(over), "underPct": pct(1 - over)})
    h2h = _stat(fx, "h2h") or {}
    total = _num(h2h.get("total")) or 0
    news = fx.get("newsIntel") or {}
    return {
        "result1x2": [
            row("Home", float(m["pHome"]), f3[0] if f3 else None),
            row("Draw", float(m["pDraw"]), f3[1] if f3 else None),
            row("Away", float(m["pAway"]), f3[2] if f3 else None),
        ],
        "btts": [row("Yes", btts, f2[0] if f2 else None), row("No", 1 - btts, f2[1] if f2 else None)],
        "goalsOU": ou,
        "h2hSummary": f"{int(total)} previous meetings" if total > 0 else "No H2H data",
        "newsIntel": {"home": len(news.get("home") or []), "away": len(news.get("away") or [])},
    }


def _method_verdict(mv: Any) -> Optional[dict]:
    """Accept a ``manual_method_layer.ManualMethodVerdict`` or an already
    camelCased dict; emit the TS ``ManualMethodVerdict`` shape."""
    if mv is None:
        return None
    if dataclasses.is_dataclass(mv) and not isinstance(mv, type):
        mv = dataclasses.asdict(mv)
    return {
        "tag": mv.get("tag"),
        "pick": mv.get("pick"),
        "confidence": mv.get("confidence"),
        "strengthEdge": mv.get("strengthEdge", mv.get("strength_edge")),
        "environment": mv.get("environment"),
        "h2hOversRate": mv.get("h2hOversRate", mv.get("h2h_overs_rate")),
    }


def _news_rows(rows: Optional[list[dict]]) -> list[dict]:
    return [
        {
            "source": r.get("source") or "",
            "date": r.get("sourceDateUtc") or r.get("claimedAtUtc") or "",
            "summary": r.get("summary") or "",
            "polarity": r.get("polarity") or "",
        }
        for r in (rows or [])[:8]
    ]


def intel_verdict(src: dict) -> Optional[dict]:
    """[§7 Phase 5] KEEP / MODIFY / VETO as ONE line, plus the §4.5/I7 price comparison.

    Phase 5's acceptance is that the analyses end with a KEEP/MODIFY line and a price
    comparison against the top-supported market — presentation and provenance for a
    decision Phase 4 already took. So this formats, and never decides: ``verdict``,
    ``source``, ``to`` and ``price`` are copied from the record
    (``directive_select._intel_rule``), and the only arithmetic is the implied
    probability of two prices that were already on the board.

    ``None`` when the record carries no verdict — with ``intel.enabled=false`` that is
    every fixture, and a key holding ``None`` would be a claim the engine never made.
    A partial line is still honest: a MISSING market label shortens the text rather
    than inventing one.
    """
    verdict = src.get("intelVerdict")
    if not isinstance(verdict, str) or not verdict:
        return None
    to = src.get("intelTo")
    price = src.get("intelPrice") if isinstance(src.get("intelPrice"), dict) else None
    pick_label = ""
    if price:
        pick = price.get("pick") if isinstance(price.get("pick"), dict) else {}
        pick_label = str(pick.get("label") or "")
    if verdict == "KEEP":
        line = f"KEEP: {pick_label}" if pick_label else "KEEP"
    elif verdict == "DOWNGRADE":
        line = f"MODIFY (downgrade): {pick_label}" if pick_label else "MODIFY (downgrade)"
    elif verdict == "SWITCH":
        frm = pick_label or "the pick"
        line = f"MODIFY: {frm} → {to}" if to else f"MODIFY: {frm} → alternative"
    elif verdict == "VETO":
        line = "MODIFY: NO BET (intel contradiction)"
    else:                                   # an engine spelling this renderer did not expect
        line = verdict
    return {"verdict": verdict, "source": src.get("intelVerdictSource"),
            "to": to, "line": line, "price": price}


def intel_section(fx: dict) -> Optional[dict]:
    """[Phase 2 intel] The reviewer-facing ``intel`` card for one fixture, or ``None``.

    It reads what the sidecar block says and never recomputes, re-ranks or re-vetoes
    anything: the decision was taken in selection (plan §4.5), and a report that
    derived its own support number would be a second, unauditable opinion. ``None``
    (no key on the card) whenever the fixture carries no block, which keeps the
    pre-intel report byte-identical.
    """
    raw = fx.get("intel")
    if not isinstance(raw, dict) or not raw:
        return None
    alignment = raw.get("alignment") if isinstance(raw.get("alignment"), dict) else {}
    support = [
        {
            "market": mid,
            "support": (entry or {}).get("support"),
            "contradicted": bool((entry or {}).get("contradicted")),
            "killerRows": list((entry or {}).get("killerRows") or []),
            "status": (entry or {}).get("status"),
        }
        for mid, entry in sorted(alignment.items())
        if isinstance(entry, dict)
    ]
    sources = [
        {
            "name": s.get("name") or s.get("id") or "",
            "url": s.get("url") or "",
            "lang": s.get("lang") or "",
            "weight": s.get("weight"),
            # [§7 Phase 2] "source list with URLs AND QUOTES" — the plan's words. The
            # quote is what makes a support number auditable by a human; without it the
            # card names a publisher and asks to be believed.
            "claims": [
                {"market": c.get("market"), "side": c.get("side"), "quote": c.get("quote")}
                for c in (s.get("claims") or [])
                if isinstance(c, dict)
            ],
        }
        for s in (raw.get("sources") or [])
        if isinstance(s, dict)
    ]
    return {
        "status": raw.get("status"),
        "sha256": raw.get("sha256"),
        "coverageN": raw.get("coverageN"),
        "sources": sources,
        "support": support,
        # [D-6] `support%` is shown to the owner only with its calibration status beside it.
        # The label is a string and not a number on purpose: the value is uncalibrated until
        # Phase 7 scores ≥150 picks, and a reader who sees "81.4" alone will treat it as a
        # probability. It also contains no digit, so `test_the_card_never_recomputes_a_number
        # _it_was_not_given` keeps meaning what it says.
        "supportCalibration": "uncalibrated",
        "blocked": list(raw.get("blocked") or []),
        "coverageLine": raw.get("coverageLine") or "",
        "stale": bool(raw.get("stale")),
        # [§7 Phase 5] The verdict, when the record one was stamped from carries it.
        "verdict": intel_verdict(fx),
    }


_PASSTHROUGH = ("qc", "consensusExam", "consistency", "movement", "protocol", "familyLadder")


def build_fixture_reports(fixtures: list[dict]) -> list[dict]:
    """One card per fixture: green flags (with ``dir``), absolute selection, panel,
    method verdict, vetoes, news, plus the analyst slot (``analystVerdict: None``
    until ``analyst.py``, P7, fills it -- the contract allows only KEEP/DOWNGRADE/VETO)."""
    out = []
    for fx in fixtures:
        analyzed = _is_analyzed(fx)
        mv = _method_verdict(fx.get("methodVerdict"))
        card = {
            "key": _key_of(fx),
            # [R13] Disambiguated on a genuine name collision, so two
            # same-named fixtures are two distinguishable cards.
            "fixture": display_name(fx, all_fixtures=fixtures),
            "tier": fx.get("tier"),
            "league": fx.get("league") or "",
            "status": fx.get("status", "ANALYZED"),
            "suppressions": [v for v in fx.get("vetoedBy") or [] if v.startswith("protocol")],
            "greenFlags": build_green_flags(fx),
            "absoluteSelection": (
                build_absolute_selection(fx.get("candidates") or [], elite_cup=bool(fx.get("eliteCup")))
                if analyzed
                else _empty_absolute_selection()
            ),
            "newsIntel": {
                "home": _news_rows((fx.get("newsIntel") or {}).get("home")),
                "away": _news_rows((fx.get("newsIntel") or {}).get("away")),
            },
            "topVetoes": list(fx.get("vetoedBy") or [])[:5],
            "methodVerdict": mv,
            "h2hRecord": (
                f"{mv['tag']}: {mv['pick']} (conf {_js_round((mv['confidence'] or 0) * 100)}%, "
                f"env {_fixed(mv['environment'] or 0, 2)})"
                if analyzed and mv
                else None
            ),
            "clvNote": CLV_HONESTY_NOTE,
            "analystVerdict": None,
        }
        panel = build_panel(fx) if analyzed else None
        if panel is not None:
            card["panel"] = panel
        # [Phase 2 intel] Only when the fixture carries a block, so a pre-intel slate
        # keeps exactly the keys it had.
        intel_card = intel_section(fx)
        if intel_card is not None:
            card["intel"] = intel_card
        for k in _PASSTHROUGH:
            if fx.get(k) is not None:
                card[k] = fx[k]
        out.append(card)
    return out


# ── field-shaped shadow fields (P1 log: stay in P5) ──────────────────────────
def attach_shadow_fields(rows: list[dict], fixtures: Iterable[dict]) -> list[dict]:
    """Stamp ``finishingShadow`` / ``refereeShadow`` on every row from the fixture
    that owns it (by eventId, else home|away). Returns COPIES. The maths is not
    ported (TS reads it on no pricing/gating/selection path): a fixture that
    supplies no shadow dict yields ``None`` = 'not computed', never a made-up flag."""
    by_key: dict[str, dict] = {}
    for fx in fixtures:
        if fx.get("eventId"):
            by_key[str(fx["eventId"])] = fx
        by_key[f"{fx.get('home')}|{fx.get('away')}"] = fx
    out = []
    for r in rows:
        fx = by_key.get(str(r.get("eventId"))) or by_key.get(f"{r.get('home')}|{r.get('away')}") or {}
        out.append({**r, "finishingShadow": fx.get("finishingShadow"), "refereeShadow": fx.get("refereeShadow")})
    return out


# ── selection -> slate row adapter ───────────────────────────────────────────
def _slate_row(r: dict, fx: dict, *, supported: bool) -> dict:
    home = fx.get("home") if fx.get("home") is not None else r.get("home")
    away = fx.get("away") if fx.get("away") is not None else r.get("away")
    if not home or not away:
        raise ValueError(f"selection row {r.get('fixture_id')!r}/{r.get('label')!r}: fixture has no home/away")
    p_ship, q_fair = _num(r.get("p_ship")), _num(r.get("q_fair"))
    ev = _num(r.get("ev_ship"))
    stake = 0.0 if supported else _num(r.get("stake_pct"))
    kickoff = r.get("kickoff_utc") or fx.get("kickoffUtc") or fx.get("kickoff_utc")
    out = {
        "home": home,
        "away": away,
        "league": fx.get("league"),
        "kickoffUtc": kickoff,
        "eventId": str(fx["eventId"]) if fx.get("eventId") is not None else (
            str(r["fixture_id"]) if r.get("fixture_id") is not None else None),
        "market": r.get("label") or r.get("market_type"),
        "marketType": r.get("market_type"),
        "bookOdds": r.get("odds"),
        "modelProb": p_ship,
        "marketFair": q_fair,
        "pShip": p_ship,
        "evShip": ev,
        "ev": ev,
        "edge": p_ship - q_fair if p_ship is not None and q_fair is not None else None,
        "track": "supported" if supported else r.get("track"),
        "stakePct": stake,
        "pPush": _num(r.get("p_push")),
        "cPrime": r.get("c"),
        "xPrime": r.get("x"),
        "isPivot": bool(r.get("is_pivot")),
        "margin": _num(r.get("margin")),
        "dqs": _num(r.get("dqs")),
        # [Phase 7 §1/§4] The evidence and calibration trail, per row. `tally`
        # is the `evidence.score_candidate` result for THIS row's claim (every
        # block's vote + observed value), so the card's evidence strip shows
        # what the C'/X' gate counted. `pBlend` vs `pShip` IS the calibration
        # gap (Phase 4); the lambda keys say where the lambdas came from.
        # All additive and None-tolerant: older producers omit them.
        "pBlend": _num(r.get("p_blend")),
        "calibrationK": _num(r.get("calibration_k")),
        "calibrationSource": r.get("calibration_source"),
        "modelWeight": _num(r.get("model_weight")),
        "tally": r.get("tally"),
        "lambdaBase": r.get("lambdaBase"),
        # Live re-price fields ride through untouched when present (TS pipeline
        # stamps them; the Python engine leaves them None).
        "liveOdds": _num(r.get("liveOdds")),
        "evLive": _num(r.get("evLive")),
    }
    # Lambda diagnostics (Phase 2) are read off the CANDIDATE, which is where
    # candidates.build_fixture stamps them. They used to be read off `fxm`
    # (`r["fixture"]`) — the raw sidecar event — which carries none of them, so
    # every one of these keys was unconditionally None and the Phase 7 price
    # panel's lambda branch was dead code. Never guessed: an absent key stays
    # None and the renderer says "not stamped".
    out["lamMarket"] = r.get("lamMarket")
    out["lamStats"] = r.get("lamStats")
    out["tiltPct"] = r.get("tiltPct")
    out["fitResidual"] = _num(r.get("fitResidual"))
    # The recorded fit failure, if any. Absent on the overwhelming majority of
    # rows; present when `core.fit_market_lambdas` raised, so a bug in the fit
    # is visible on the row rather than indistinguishable from a thin book.
    out["lambdaFitError"] = r.get("lambdaFitError")
    return out


def rows_from_selection(select_result: dict, fixtures_by_id: dict) -> tuple[list[dict], list[dict]]:
    """Adapt ``selection.select_board`` contract rows (snake_case: fixture_id,
    market_type, label, odds, p_ship, ev_ship, stake_pct, ...) into slate-schema rows
    (camelCase: home, away, market, marketType, bookOdds, ev, modelProb, stakePct,
    eventId, ...). Returns ``(money_rows, supported_rows)``: ``rows`` whose track is
    value/banker go to money; ``supported`` rows come from ``select_result['supported']``
    (and any ``rows`` entry whose track is 'supported') with ``track='supported'`` and
    ``stakePct=0``. Home/away/league come from ``fixtures_by_id[fixture_id]``; a row whose
    fixture cannot be resolved raises rather than shipping a nameless pick."""
    money: list[dict] = []
    supp: list[dict] = []
    for r in select_result.get("rows") or []:
        fx = fixtures_by_id.get(r.get("fixture_id")) or fixtures_by_id.get(str(r.get("fixture_id"))) or {}
        (supp if r.get("track") == "supported" else money).append(
            _slate_row(r, fx, supported=r.get("track") == "supported")
        )
    for r in select_result.get("supported") or []:
        fx = fixtures_by_id.get(r.get("fixture_id")) or fixtures_by_id.get(str(r.get("fixture_id"))) or {}
        supp.append(_slate_row(r, fx, supported=True))
    return money, supp


# ── assembly ─────────────────────────────────────────────────────────────────
def _contract_safe_rows(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """``(kept, dropped)`` for the shipped board, against the contract table. [R10]

    Mirrors the two content rules of `packages/runtime/src/engineSlate.ts`
    ``contractViolations`` that the schema cannot express — unknown
    ``marketType`` and a banned Under leg (Under 3.5 / 4.5 excepted) — because
    one offending row makes the contract refuse the ENTIRE slate, which the
    owner then receives as a NO-BET card. Fail-open on an unreadable table:
    the contract validator downstream still holds the real line.
    """
    try:
        from .contract import load_market_types, is_under_market      # noqa: PLC0415
        known = load_market_types()
    except Exception:  # noqa: BLE001 - no table, no opinion
        return list(rows), []
    kept: list[dict] = []
    dropped: list[dict] = []
    for r in rows:
        mt = str(r.get("marketType") or "")
        bad = mt not in known
        if not bad and mt not in ("under35", "under45"):
            try:
                bad = is_under_market(mt)
            except Exception:  # noqa: BLE001
                bad = False
        (dropped if bad else kept).append(r)
    return kept, dropped


def _dedupe(rows: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    out = []
    for r in rows:
        k = (r.get("home"), r.get("away"), r.get("market") or r.get("marketType"))
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def build_report(result: dict) -> dict:
    """Every report key the TS slate carries that this module owns (see module
    docstring for the input shape). ``nullMapCensus`` / ``priceIntegrityCensus``
    are omitted when their mode is "off" (``result["nullMapMode"]``,
    ``result["priceIntegrityMode"]``; default "shadow"), as in TS."""
    selected = list(result.get("selected") or [])
    candidates = list(result.get("candidates") or [])
    deduped = list(result["deduped"]) if "deduped" in result else _dedupe(candidates)
    fixtures = list(result.get("fixtures") or [])
    veto = build_veto_census(fixtures)
    rep: dict[str, Any] = {
        "verdictTable": build_verdict_table(selected),
        "verdictSummary": build_verdict_summary(selected),
        "gapManifest": build_gap_manifest(fixtures),
        "fixtureReports": build_fixture_reports(fixtures),
        "vetoCensus": veto,
        "candidateCensus": build_candidate_census(
            veto_total=veto["total"],
            veto_by_category=veto["byCategory"],
            priced_eligible=len(candidates),
            viable_deduped=len(deduped),
            shipped=len(selected),
        ),
        "boardPolicyCensus": build_board_policy_census(
            selected, deduped, ceiling=int(result.get("ceiling", 39)), dropped=result.get("dropped")
        ),
        "tailGuardedRows": sum(1 for r in selected if r.get("tailGuard") is not None),
    }
    rep["boardPolicyCensus"]["supportedBoarded"] = len(result.get("supported") or [])
    null_map = build_null_map_census(
        [build_null_map_row(fx, all_fixtures=fixtures) for fx in fixtures if _is_analyzed(fx)], result.get("nullMapMode", "shadow")
    )
    if null_map is not None:
        rep["nullMapCensus"] = null_map
    pic = build_price_integrity_census(
        [fx for fx in fixtures if _is_analyzed(fx)],
        mode=result.get("priceIntegrityMode", "shadow"),
    )
    if pic is not None:
        rep["priceIntegrityCensus"] = pic
    return rep


def assemble_slate(
    result: dict,
    *,
    schema_version: str,
    date: str,
    now_utc: str,
    inputs_hash: str,
    analyst_status: str = "off",
    analyst_unreviewed: int = 0,
    engine: str = "python",
    guard_census: dict | None = None,
) -> dict:
    """The full contract slate: envelope + board + report keys. The caller passes
    ``schema_version`` (``contract.contract_version()``), the injected ``now_utc``
    and ``inputs_hash`` -- this module never reads a clock. Board size is NOT
    trimmed here (selection owns the <= 39 invariant; the schema rejects 40+)."""
    selected = attach_shadow_fields(list(result.get("selected") or []), result.get("fixtures") or [])
    supported_all = attach_shadow_fields(list(result.get("supported") or []), result.get("fixtures") or [])
    reserves = attach_shadow_fields(list(result.get("reserves") or []), result.get("fixtures") or [])
    # [2026-10-22 owner ruling — RULE 4 RETIRED] The diversity guard is gone.
    # It kept at most 2 rows per league and 2 per market family, which capped
    # exactly what this engine exists to do: analyze every scraped fixture and
    # board every selection that clears the gates. On the 2026-10-22 slate it
    # removed 17 money rows, 5 of them Europa League corners (< 39 rows, so the
    # cap was not protecting the ceiling — it was overriding the analysis).
    # `boardCounts.diversityDropped` stays in the envelope at 0 so the contract
    # (and any reader pinned to it) keeps its shape, but nothing fills it.
    diversity_dropped: list[dict] = []
    deduped = list(result["deduped"]) if "deduped" in result else _dedupe(list(result.get("candidates") or []))
    fixtures = list(result.get("fixtures") or [])
    ceiling = int(result.get("ceiling", 39))
    # Supported rows ride the board AFTER every money row, in the leftover room under
    # the schema's 39-row cap (the schema has no separate list key; track='supported'
    # marks them). Money rows are never trimmed here (selection owns that invariant).
    supported = supported_all[: max(0, min(ceiling, 39) - len(selected))]
    # [2026-10-22 R10] The last line before the contract. `engineSlate.
    # contractViolations` refuses the WHOLE slate when one row's marketType is
    # unknown or carries a banned Under leg, and both failures were measured
    # today (12:03 and 12:26). The selector now filters both, but a third path
    # to a row must not be able to cost a card, so the shipped lists are
    # checked against the same table here. Rows are removed, counted, and named.
    board_all = selected + supported
    board, contract_dropped = _contract_safe_rows(board_all)
    _kept_rows = {id(r) for r in board}
    selected = [r for r in selected if id(r) in _kept_rows]
    supported = [r for r in supported if id(r) in _kept_rows]
    # noBet is a statement about MONEY rows: a Supported-only day is still a no-bet day.
    no_bet = len(selected) == 0
    slate: dict[str, Any] = {
        "schemaVersion": schema_version,
        "engine": engine,
        "date": date,
        "nowUtc": now_utc,
        "engineMeta": {
            "engine": engine,
            "schemaVersion": schema_version,
            "analystStatus": analyst_status,
            # [2026-10-23 gate] Shipped slip legs the review never answered (§7.6:
            # step 10 rebuilds the slips AFTER the review). `engineMeta` is
            # additionalProperties:true, so this is additive for both validators;
            # 0 means every shipped leg carries a verdict.
            "analystUnreviewed": analyst_unreviewed,
            "inputsHash": inputs_hash,
        },
        "boardCounts": {
            "ceiling": ceiling,
            "selectedRows": len(board),
            "moneyRows": len(selected),
            "supportedRows": len(supported),
            "supportedTrimmed": len(supported_all) - len(supported),
            "fixtureReports": len(fixtures),
            # RETIRED 2026-10-22: Rule 4's diversity guard is gone, so this is
            # always 0. Kept in the envelope so contract/slate.schema.json and
            # every reader pinned to boardCounts keep their shape.
            "diversityDropped": len(diversity_dropped),
        },
        "fixturesAnalyzed": sum(1 for fx in fixtures if _is_analyzed(fx)),
        "viableCount": len(deduped),
        "fixtureCount": len({(r.get("home"), r.get("away")) for r in board}),
        "top39": board,
        "selectedTop39": board,
        "reserves": reserves,
        "noBet": no_bet,
        **build_report({**result, "selected": selected, "supported": supported}),
    }
    # [R8] Markets the contract cannot name are dropped before selection, so the
    # slate can never carry a MarketType outside contract/market_types.json. The
    # count lives here for the same reason as R4's: the slate sets
    # additionalProperties:false, so a new envelope key costs the whole card.
    _unmapped = {
        "count": int((guard_census or result.get("census") or {}).get("unmapped_market") or 0),
        "types": dict((guard_census or result.get("census") or {}).get("unmapped_types") or {}),
    }
    if _unmapped["count"]:
        slate["boardPolicyCensus"]["unmappedDropped"] = _unmapped
    # [R9] Owner rule 2 applied inside the selector: Under legs (except Under
    # 3.5/4.5) are removed before the pick, so the fixture can still board a
    # legal market instead of losing the whole card.
    _under = {
        "count": int((guard_census or result.get("census") or {}).get("under_leg_banned") or 0),
        "types": dict((guard_census or result.get("census") or {}).get("under_leg_types") or {}),
    }
    if _under["count"]:
        slate["boardPolicyCensus"]["underLegBanned"] = _under
    if contract_dropped:
        slate["boardPolicyCensus"]["contractDropped"] = {
            "count": len(contract_dropped),
            "rows": [{"home": r.get("home"), "away": r.get("away"),
                      "marketType": r.get("marketType")} for r in contract_dropped],
        }

    if no_bet:
        slate["noBetCause"] = result.get("noBetCause") or (
            "no money-track picks (Supported 0%-stake rows only)" if supported else "no qualifying candidates"
        )
    return slate
