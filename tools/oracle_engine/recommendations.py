"""Audit R1, R2, R4, R5, R7 — the decisions the 2026-10-22 audit left open,
implemented as small, testable functions instead of being argued about again.

Each function is side-effect free so it can be unit-tested without a lake, a
board or a network:

  R1  ``fit_phi``            method-of-moments overdispersion per count stat;
      ``fitted_stats``       which stats a fit actually covers;
      ``cap_unfitted_edges`` the gate: an unfitted stat may not claim more
                             than ``cap`` of edge, and its pick cannot be
                             STRONG. This is why the +84pp shots claims stop
                             being rankable — they were a constant, not
                             information.
  R2  ``goal_gap``           the two numbers that disagreed (directive lambda
                             vs the independent/xG view), on the board, every
                             day, so the gap is visible instead of being
                             rediscovered by an audit.
  R4  ``diversity_guard``    RETIRED 2026-10-22 (owner ruling: the board caps
                             nothing by league or market family; the engine
                             boards every selection that clears the gates).
  R5  ``why_codes``          up to three rejection codes for EVERY candidate,
                             not just the closest one.
  R7  ``normalise_event_id`` reject/repair ids that are not
                             ``sr:match:<digits>`` at the scrape boundary.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Iterable

# ── R1: the overdispersion gate ─────────────────────────────────────────────

#: Cap on the edge an UNFITTED count stat may declare. 20pp is the audit's own
#: number: above it, a negative-binomial tail with a hand-set phi is claiming
#: more about the match than the data behind it can support.
UNFITTED_EDGE_CAP = 0.20

#: Minimum settled observations before a stat's phi counts as fitted.
PHI_MIN_SAMPLES = 30


def stat_of(candidate: dict) -> str | None:
    """The count stat a candidate belongs to, or None for non-count families.

    Read from the market id prefix first (``cor_``, ``sot_``, ``shots_`` …),
    then from the market name — the two spellings the engine/sidecar use.
    """
    mid = str(candidate.get("market_id") or "").lower()
    for prefix, stat in (
        ("cor_1h", "corners_1h"),
        ("cor_", "corners"),
        ("sot_", "sot"),
        ("shots_", "shots"),
        ("cards_", "cards"),
        ("book_", "booking_points"),
        ("fouls_", "fouls"),
        ("off_", "offsides"),
    ):
        if mid.startswith(prefix):
            return stat
    name = str(candidate.get("market_name") or candidate.get("cat") or "").lower()
    for needle, stat in (
        ("shots on target", "sot"),
        ("shot on target", "sot"),
        ("shots", "shots"),
        ("corner", "corners"),
        ("booking", "booking_points"),
        ("card", "cards"),
        ("foul", "fouls"),
        ("offside", "offsides"),
    ):
        if needle in name:
            return stat
    return None



def fit_phi(samples: dict[str, Iterable[float]], min_n: int = PHI_MIN_SAMPLES) -> dict[str, dict]:
    """Method-of-moments overdispersion per stat: ``phi = (var - mean) / mean^2``.

    A negative binomial's variance is ``mean + phi * mean^2``; solving gives
    the expression above. Values <= 0 mean the sample is *under*-dispersed,
    for which the Poisson limit (phi -> 0) is the honest answer, so they are
    clamped to 0 rather than flipped into a thinner tail.

    Returns ``{stat: {phi, n, mean, var}}`` — only stats with ``n >= min_n``.
    """
    out: dict[str, dict] = {}
    for stat, xs in (samples or {}).items():
        vals = [float(x) for x in xs if x is not None and math.isfinite(float(x))]
        n = len(vals)
        if n < min_n:
            continue
        mean = sum(vals) / n
        var = sum((v - mean) ** 2 for v in vals) / max(n - 1, 1)
        phi = (var - mean) / (mean * mean) if mean > 0 else 0.0
        out[str(stat)] = {"phi": round(max(phi, 0.0), 6), "n": n,
                          "mean": round(mean, 4), "var": round(var, 4)}
    return out


def fitted_stats(state: dict | None) -> dict[str, float]:
    """The stat -> phi map a previous fit wrote into method state.

    Accepts both shapes: ``{stat: {phi, n, ...}}`` and a flat ``{stat: phi}``.
    Anything else (absent, null, non-numeric) is not fitted — the gate below is
    fail-closed on purpose: an absent fit must never read as "trusted".
    """
    raw = ((state or {}).get("phi_fit") or {}) if isinstance(state, dict) else {}
    out: dict[str, float] = {}
    for stat, v in (raw.items() if isinstance(raw, dict) else []):
        phi = v.get("phi") if isinstance(v, dict) else v
        try:
            out[str(stat)] = float(phi)
        except (TypeError, ValueError):
            continue
    return out


def load_phi_fit(path: Path | str) -> dict[str, float]:
    """Read a ``phi_fit.json`` artifact; missing/unreadable = nothing fitted."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return fitted_stats({"phi_fit": data.get("phi_fit", data)})


#: ``(mtime, fit)`` of the last read — the board scores ~1,300 candidates and
#: the fit file changes once a night, so the file is read once per process.
_FIT_CACHE: tuple[float, dict[str, float]] | None = None


def phi_fit_path() -> Path:
    """``<repo>/.tmp/oracle_engine/phi_fit.json`` — the fitter's artifact."""
    return Path(__file__).resolve().parents[2] / ".tmp" / "oracle_engine" / "phi_fit.json"


def phi_fit_cached(path: Path | str | None = None) -> dict[str, float]:
    """``load_phi_fit`` with an mtime cache. Absent file = {} = nothing fitted."""
    global _FIT_CACHE
    p = Path(path) if path is not None else phi_fit_path()
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {}
    if _FIT_CACHE is not None and _FIT_CACHE[0] == mtime:
        return dict(_FIT_CACHE[1])
    fit = load_phi_fit(p)
    _FIT_CACHE = (mtime, fit)
    return dict(fit)



def cap_unfitted_edges(candidates: list[dict], fitted: dict[str, float],
                       cap: float = UNFITTED_EDGE_CAP) -> int:
    """Clamp the declared edge of every UNFITTED count candidate to ``cap``.

    Mutates in place, returns how many candidates were capped. Stamps
    ``edge_capped_from`` (the claim that was withdrawn), ``stat`` and
    ``tier_cap`` so the board can say *why* a pick is SUPPORTED rather than
    STRONG — a silent clamp would be the same defect as a silent deletion.
    """
    capped = 0
    for c in candidates:
        if c.get("cls") != "N":
            continue
        stat = stat_of(c)
        if stat is None or stat in fitted:
            continue
        try:
            e = float(c.get("edge"))
        except (TypeError, ValueError):
            continue
        if abs(e) <= cap:
            c.setdefault("stat", stat)
            c.setdefault("phi_fitted", False)
            continue
        c["edge_capped_from"] = round(e, 6)
        c["edge"] = (1.0 if e > 0 else -1.0) * cap
        try:
            ev = float(c["edge_vote"])
        except (KeyError, TypeError, ValueError):
            ev = None
        if ev is not None:
            c["edge_vote"] = (1.0 if ev > 0 else -1.0) * min(abs(ev), cap)
        c["stat"] = stat
        c["phi_fitted"] = False
        c["tier_cap"] = "SUPPORTED"
        capped += 1
    return capped



# ── R2: the goal model gap, reported not argued ─────────────────────────────

def goal_gap(directive_lambda: float | None, independent_lambda: float | None,
             xg_total: float | None = None) -> dict | None:
    """``{directive, independent, xg, diff, pct}`` for one fixture, or None.

    ``diff`` is independent − directive: positive means the directive model is
    the more conservative of the two. Nothing here decides which is right; the
    point of R2's reporting option is that the owner sees the disagreement on
    the day instead of in the next audit.
    """
    if directive_lambda is None and independent_lambda is None:
        return None
    out: dict[str, Any] = {}
    if directive_lambda is not None:
        out["directive"] = round(float(directive_lambda), 3)
    if independent_lambda is not None:
        out["independent"] = round(float(independent_lambda), 3)
    if xg_total is not None:
        out["xg"] = round(float(xg_total), 3)
    if directive_lambda is not None and independent_lambda is not None:
        d = float(independent_lambda) - float(directive_lambda)
        out["diff"] = round(d, 3)
        if float(directive_lambda) > 0:
            out["pct"] = round(100.0 * d / float(directive_lambda), 1)
    # [R2, review finding] ``diff`` is the *verifier-vs-directive* gap (A3's
    # "+0.8pp vs +19.5pp") and no production caller supplies an independent
    # lambda, so it is absent from every shipped method file. The board's Rule 2
    # panel puts our total beside the xG-implied total and asks for the gap
    # between THOSE two numbers; without a field for it the panel printed an em
    # dash in that column every day and the pick chip never went amber. Named
    # ``xg_diff`` so neither meaning silently replaces the other.
    if directive_lambda is not None and xg_total is not None:
        xd = float(xg_total) - float(directive_lambda)
        out["xg_diff"] = round(xd, 3)
        if float(directive_lambda) > 0:
            out["xg_pct"] = round(100.0 * xd / float(directive_lambda), 1)
    return out


def xg_total_from_sidecar(event: dict) -> float | None:
    """A match total implied by the sidecar's own xG for/against numbers.

    ``(xgf_h + xga_a + xgf_a + xga_h) / 2`` — a *description* of the sidecar,
    not a lambda the engine uses. It is the third opinion on the panel; the
    blend into the goal model is the other half of R2 and needs a backtest.
    """
    x = (event or {}).get("xg") or {}

    def pair(side: Any) -> tuple[float, float] | None:
        if not isinstance(side, dict):
            return None
        try:
            if side.get("xgf") is None or side.get("xga") is None:
                return None
            return float(side["xgf"]), float(side["xga"])
        except (TypeError, ValueError):
            return None

    h, a = pair(x.get("home")), pair(x.get("away"))
    if not h or not a:
        return None
    return round((h[0] + a[1] + a[0] + h[1]) / 2.0, 3)


# ── R4: the diversity guard (RETIRED 2026-10-22) ────────────────────────────
#
# [2026-10-22 owner ruling] Rule 4 is gone: the board no longer caps selections
# per league or per market family. The engine's contract with the owner is to
# analyze every scraped fixture and board every selection that clears the gates;
# a per-league cap contradicts that. `diversity_guard` and its `_family` helper
# were removed rather than left unused, so no caller can quietly re-enable the
# cap. The 2026-10-22 measurement that settled it: 17 money rows refused, 5 of
# them Europa League corners, on a board of 20 rows (well under the 39 ceiling).


# ── R5: every candidate's rejection codes ───────────────────────────────────

WHY_MAX = 3


def why_codes(candidate: dict, fn=None) -> list[str]:
    """Up to ``WHY_MAX`` rejection codes for one candidate.

    ``fn`` is the engine's own ``why_rejected`` (injected to avoid an import
    cycle). Codes are truncated, never summarised: the owner's question is
    "why was this one not picked", and three codes answer it.
    """
    if fn is None:
        return []
    try:
        codes = list(fn(candidate) or [])
    except Exception:  # noqa: BLE001 - a diagnostic must never break selection
        return []
    return [str(c).split("(")[0].strip() for c in codes if str(c).strip()][:WHY_MAX]


#: Owner rule 2 exceptions: §23/B12 lets Under 3.5 and Under 4.5 ship.
UNDER_SHIP_EXEMPT = ("under35", "under45")


def under_leg_guard(candidates: list[dict], type_of, is_under,
                    exempt: tuple[str, ...] = UNDER_SHIP_EXEMPT) -> tuple[list[dict], list[dict]]:
    """Split candidates whose market carries a banned Under leg. [R9]

    Owner rule 2 ("an Under leg never ships") is enforced on the TS side by
    `engineSlate.validateSlate`, which reads `underLeg` from the same
    `contract/market_types.json` this guard reads. The selector had no matching
    filter for the *derived count* families, so on the 12:26 re-run
    `cards_under_3_5` (id `cards_ou_u35`) took a money slot and the contract
    threw the card away.

    Removing the candidate BEFORE `choose` lets the next eligible candidate take
    the slot; if none can, the fixture reports NO_BET for a reason the owner can
    read. Under 3.5 / Under 4.5 are the two contract exceptions and still ship.
    """
    kept: list[dict] = []
    dropped: list[dict] = []
    for c in candidates:
        try:
            t = type_of(c)
            banned = bool(t) and str(t) not in exempt and bool(is_under(str(t)))
        except Exception:  # noqa: BLE001 - unknown type is R8's job, not this guard's
            banned = False
        if not banned:
            kept.append(c)
            continue
        codes = ["UNDER_LEG"]
        codes.extend(str(x) for x in (c.get("why_rejected") or []))
        c["why_rejected"] = codes[:WHY_MAX]
        c["under_leg"] = str(t)
        dropped.append(c)
    return kept, dropped


def unmapped_guard(candidates: list[dict], type_of, known) -> tuple[list[dict], list[dict]]:
    """Split candidates whose booked market the contract cannot name. [R8]

    `type_of` maps one candidate to its contract MarketType (the engine's
    `directive_select.contract_market_type`, injected to avoid an import cycle);
    `known` is the vocabulary in `contract/market_types.json`.

    A type outside that vocabulary has no label, no variance band and no
    settlement rule on the other side of the contract, so the board must not
    carry it: the contract rejects the whole slate and the owner gets a NO-BET
    card. That is exactly what happened to the 2026-10-22 re-scrape — eight
    corner selections (`corners_hcp_minus05`, `corners_1x2_a`,
    `corners_home_under_4_5`) took the card down. Dropping them here keeps the
    rest of the board, and `unmapped_type` + the `UNMAPPED_MARKET` code keep
    them visible in the candidate log rather than silently gone.
    """
    kept: list[dict] = []
    dropped: list[dict] = []
    for c in candidates:
        try:
            t = type_of(c)
        except Exception:  # noqa: BLE001 - naming is diagnostic, never fatal
            t = None
        if t and str(t) in known:
            kept.append(c)
            continue
        codes = ["UNMAPPED_MARKET"]
        codes.extend(str(x) for x in (c.get("why_rejected") or []))
        c["why_rejected"] = codes[:WHY_MAX]
        c["unmapped_type"] = t
        dropped.append(c)
    return kept, dropped


#: Counters R8/R9 keep, and the per-type tables beside them.
GUARD_COUNTERS = (("unmapped_market", "unmapped_types"), ("under_leg_banned", "under_leg_types"))


def carry_guard_counts(dst: dict, src: dict) -> None:
    """Add `src`'s guard counters into `dst`. [R8/R9]

    The engine settles every fixture twice (a provisional pass that feeds the
    analyst hook, then the real one) and deliberately starts the second pass
    from a fresh census. That reset silently zeroed the two counters this work
    added — the 12:36 board removed 22 Under selections and reported "0
    selection(s) were removed". A receipt that under-counts is worse than none,
    so the guard counters are carried across the reset explicitly.
    """
    for scalar, table in GUARD_COUNTERS:
        dst[scalar] = int(dst.get(scalar) or 0) + int(src.get(scalar) or 0)
        into = dst.setdefault(table, {})
        for k, v in (src.get(table) or {}).items():
            into[k] = into.get(k, 0) + int(v)


# ── R7: event ids at the boundary ───────────────────────────────────────────

EVENT_ID_RE = re.compile(r"^sr:match:\d{6,12}$")
#: Characters that look like ASCII in a scraped id but are not (the 2026-10-22
#: record carried a Cyrillic "р"). Repaired, then re-validated.
_LOOKALIKES = str.maketrans({"р": "p", "Р": "P", "о": "o", "О": "O",
                             "с": "c", "С": "C", "е": "e", "Е": "E",
                             "а": "a", "А": "A", "і": "i", "І": "I"})


def normalise_event_id(raw: Any) -> tuple[str | None, str | None]:
    """``(id, note)`` for one scraped id. ``id`` is None when it is unusable.

    ``note`` names what happened — ``None`` for a clean id, ``"repaired"`` when
    a lookalike character was corrected, ``"rejected"`` when the shape is
    wrong. The caller counts the notes, so the scraper inventing ids becomes a
    number in the run log instead of a permanently unsettled fixture.
    """
    s = str(raw or "").strip()
    if not s:
        return None, "rejected"
    if EVENT_ID_RE.match(s):
        return s, None
    fixed = s.translate(_LOOKALIKES)
    if EVENT_ID_RE.match(fixed):
        return fixed, "repaired"
    # A mangled PREFIX is still repairable when the tail is a real id: the
    # 2026-10-22 record read `sр:match:…` (Cyrillic er for "r"). The digits
    # must pass the same shape test, so a placeholder like 111111114530623
    # (15 digits) stays rejected — it can never settle, which is the point.
    m = re.match(r"^s\w?:match:(\d{6,12})$", fixed)
    if m:
        return f"sr:match:{m.group(1)}", "repaired"
    return None, "rejected"
