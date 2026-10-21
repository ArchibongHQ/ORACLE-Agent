"""ORACLE independent slate analysis — runner (2026-09-27).

Reads today's sidecar, prices every supported market off a single per-fixture
joint scoreline model, de-vigs the bookmaker quotes, counts the independent
granular-stat signals that confirm each selection, applies the project's
post-mortem gates (oracle-bet-candidates v2) and writes the ranked Top-39.

Usage:  python -m tools.oracle_engine.oracle_indep_run [YYYY-MM-DD]
  (from the repo root; writes .tmp/oracle_engine/. Direct script execution
  is not supported — package-relative imports require -m.)
"""
from __future__ import annotations

import gzip
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from . import oracle_indep_markets as mk  # noqa: E402
from . import oracle_indep_signals as sg  # noqa: E402
from .oracle_indep_model import (  # noqa: E402
    build_grid,
    cards_model,
    corner_model,
    dc_home_lambda,
    estimate_lambdas,
    ev_of,
    implied,
    mean,
    num,
    rho_for_league,
    stability,
)
from .directive import selection_mode  # noqa: E402
from .directive_model import directive_lambdas  # noqa: E402
from .oracle_indep_markets import corner_grids  # noqa: E402
from .core import (  # noqa: E402  [2026-10-02 E5 / P4-T1] the shared core
    DevigInputError,
    blend_probability,
    devig_power,
    devig_proportional,
    devig_shin,
    margin_of,
)
# [2026-10-22 P1] The single admission policy, plus the one registry of legacy
# gate derogations that selection.py owns. Read-only here: nothing below changes
# a gate value, it only stops this module declaring a second copy of one.
from . import evidence_engine as _shipped_policy  # noqa: E402
from .selection import LEGACY_DEROGATIONS as _SELECTION_DEROGATIONS  # noqa: E402

# [P1 §1.4 bug 8] `oracle_indep_model.devig` (legacy multiplicative) and
# `model.Grid` are NO LONGER used on any production path — de-vigging goes
# through `core` above. They are deliberately still importable from their own
# modules: `oracle_indep_selftest.py` and older parity fixtures reference
# them, and deleting an export is a wider change than this bug warrants. What
# matters is that `analyze_fixture` does not reach for them, and
# `test_fixes_devig.py::test_bug8_*` pins that.

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / ".tmp" / "oracle_engine"
SIDECAR = ROOT / ".tmp" / "fixtures" / "sportybet_today.json"

# --- tunables (v4.1 hardened 2026-09-30 after 21W/15L, ROI -19.2%) --------
#
# [2026-10-22 P1] ONE POLICY, ENUMERATED DEROGATIONS. The full rationale is the
# block at the top of ``selection.py``; the short version: the shipped admission
# policy is ``evidence_engine.admission()`` and the gates below must be
# recognisable as *derogations from it*, not as a rival policy. Every gate gets
# one registry entry recording the policy value it departs from (``shipped``;
# ``None`` = the shipped policy has no such gate) and why. ``test_selection_gates.py``
# pins the set closed and re-checks each entry, so a new divergent gate -- or a
# policy change nobody propagated -- fails the build.
#
# ASYMMETRY, deliberate: ``selection.py`` DERIVES its constants from its
# registry, this module ANNOTATES bare literals with one. Three of these must
# stay literals on this exact line shape because ``tools/test_shared_tunables.py``
# regexes the SOURCE TEXT for them (``MAX_PICKS\s*=\s*(\d+)`` == "39",
# ``MAX_PER_FIXTURE\s*=\s*(\d+)`` == "1", ``MIN_PROB\s*=\s*([\d.]+)`` == "0.55").
# That file is outside this change's ownership, so the registry records the
# relation and the test asserts it instead of forcing a derivation.
SHIPPED_POLICY: dict[str, Any] = _shipped_policy.DEFAULT_PARAMS

LEGACY_DEROGATIONS: dict[str, dict[str, Any]] = {
    "max_picks": {
        "const": "MAX_PICKS", "shipped": int(SHIPPED_POLICY["maxBoard"]),
        "why": "POLICY-EQUAL (39) -- a CEILING, never a quota. Literal only "
               "because of the text pin above.",
    },
    "max_per_fixture": {
        "const": "MAX_PER_FIXTURE", "shipped": 1,
        "why": "POLICY-EQUAL, and correct for the BOARD as well as for a slip: "
               "``evidence_engine.select()`` builds its value board with "
               "``_one_per_fixture(...)``, so one row per fixture is the shipped "
               "board rule too. Only the ANALYSIS row set (``select()``'s "
               "``admitted`` / ``bookable``) may hold several rows per fixture. "
               "NOT changed by this consolidation -- see "
               "``test_max_per_fixture_is_one_for_the_board_too``.",
    },
    "max_per_league": {
        "const": "MAX_PER_LEAGUE", "shipped": int(SHIPPED_POLICY["maxPerLeague"]),
        "why": "v4.1 league-family exposure cap; the shipped board caps at 10",
    },
    "min_market_depth": {
        "const": "MIN_MARKET_DEPTH", "shipped": None,
        "why": "the shipped policy has NO market-depth gate at all -- it never "
               "excludes a fixture for quoting few markets",
    },
    "min_edge": {
        "const": "MIN_EDGE", "shipped": float(SHIPPED_POLICY["minEdge"]),
        "why": "the shipped policy asks only for a positive edge (minEdge = 0.0)",
    },
    "min_ev": {
        "const": "MIN_EV", "shipped": float(SHIPPED_POLICY["minEv"]),
        "why": "the shipped policy asks only for a positive EV (minEv = 0.0)",
    },
    "max_divergence": {
        "const": "MAX_DIVERGENCE", "shipped": None,
        "why": "the shipped policy has no |p-fair| ceiling. Shares the one "
               "declaration with selection.py's value gate (below), because both "
               "trace to post-mortem G1; here it is a score PENALTY, never a veto",
    },
    "min_prob": {
        "const": "MIN_PROB", "shipped": float(SHIPPED_POLICY["minP"]),
        "why": "avoid coin-flips (pre-shrink floor); the shipped policy admits "
               "from 50%. Literal only because of the text pin above.",
    },
}

MAX_PICKS = 39
MAX_PER_FIXTURE = 1            # v4.1: was 2; 1/fixture killed correlated doubles
MAX_PER_LEAGUE = 8             # v4.1: new league-family exposure cap
MIN_MARKET_DEPTH = 60          # scraped markets quoted for the fixture
MIN_EDGE = 0.020               # model minus de-vigged market, in probability points
MIN_EV = 0.020                 # expected value per unit stake (pre-shrink floor)
# De-duplicated: the 15pp "post-mortem G1" divergence rule is declared once, in
# selection.py, and read here. Pinned by test_selection_gates.py.
MAX_DIVERGENCE = _SELECTION_DEROGATIONS["value_max_divergence_pp"]["value"]
MIN_PROB = 0.55                # avoid coin-flips (pre-shrink floor)
MIN_SUPPORTS = 5               # v4.1: was 4; Tier A needs >=5 (>=6 if affected)
MIN_AGREEMENT = 0.55           # supports / applicable signals
MAX_PUSH = 0.10                # integer-line push exposure
MAX_ODDS = 6.00                # no lottery tickets
MIN_ODDS = 1.15
KO_BUFFER_MIN = 10             # v4.1: KO must be > now + 10min, tz-stamped
# [2026-10-02 E5 - overhaul P4] Calibration shrink, toward the MARKET: the
# shrunk probability is `q + SHRINK_ALPHA*(p - q)` where `q` is the DE-VIGGED
# fair for the same market (never 0.5). The constant used to be paired with
# `p_s = 0.5 + (p - 0.5) * 0.40`: that shrinks toward a coin flip, turned a
# true 0.80 into 0.62, capped every reachable shrunk probability at 0.70, and
# therefore made any price below 1.57 structurally unshippable for engine #2
# (its own comment admitted it) - a low-variance market could never be
# championed by the second key, so the T2 dual-key gate would have been a
# rubber stamp. The arithmetic now lives in `core.blend_probability`, the
# shared core parity-tested against the TS side by T1.
#
# SHRINK_ALPHA is an UNCALIBRATED midpoint, not a tuned constant: it moves to
# whatever isotonic calibration proves on n>=200 settled picks (plan section 4,
# "calibrate (isotonic when n>=200 else identity)"). Do NOT raise it to make a
# bar reachable - that is the failure mode this fix exists to remove.
SHRINK_ALPHA = 0.50
SHRINK_REFERENCE = "market"    # stamped on the digest so a reader can see it
TIER_A_MIN_SHRUNK_EV = 0.10    # v4.1: Tier A needs shrunk EV >= +10%
TIER_A_MAX_ODDS = 2.20         # v4.1: Tier A odds band
# v4.1 suspensions (lift each only after n>=50 settled in ledger):
# - UEFA Nations League directionals, SH team totals, sub-1.60 Over 2.5,
# - Conf-C/DQS-1 DC12 mass, 2H-DC singles on divergence alone.
SUSPEND_MIN_N = 50


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_now(raw: str | None) -> datetime:
    """[2026-10-02 overhaul P0/G1] `--now <iso>` freezes the clock so a replay
    reproduces the ship-time kickoff gate. `Z` and `+00:00` are both accepted;
    a naive stamp is read as UTC."""
    if not raw:
        return _now_utc()
    dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def load_events(date: str | None, sidecar: str | Path | None = None) -> tuple[list[dict], dict]:
    """Read the fixture slate. `sidecar` overrides the live daily path (the
    golden replay points it at the frozen capture); defaults unchanged."""
    path = Path(sidecar) if sidecar is not None else SIDECAR
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
    events = data.get("events") or []
    if date:
        day = date
    else:
        day = data.get("date")
    return events, {"date": day, "scrapedAt": data.get("scraped_at"), "raw": len(events)}


# ---------------------------------------------------------------------------
# signal routing
# ---------------------------------------------------------------------------
def signals_for(ev: dict, ctx: dict, lams: dict, cm: dict, cards: dict,
                mid: str, spec: str | None, desc: str) -> tuple[str, list[dict]]:
    """Return (family label, signal list) for one candidate selection."""
    d = mk.spec_map(spec)
    line = mk._f(d.get("total")) if "total" in d else None
    dl = (desc or "").strip().lower()

    if mid == "18":
        side = "over" if dl.startswith("over") else "under"
        return (f"TOTAL GOALS {side.upper()} {line}", sg.goals_signals(ctx, lams, side, line))
    if mid in ("68", "90"):
        half = "1H" if mid == "68" else "2H"
        side = "over" if dl.startswith("over") else "under"
        sigs = sg.half_total_signals(ctx, lams, half, line, side == "over")
        return (f"{half} TOTAL {side.upper()} {line}", sigs)
    if mid in ("19", "20", "69", "70", "91", "92"):
        own = "home" if mid in ("19", "69", "91") else "away"
        side = "over" if dl.startswith("over") else "under"
        half = {"69": "1H", "70": "1H", "91": "2H", "92": "2H"}.get(mid, "FT")
        share = 1.0
        if half == "1H":
            share = lams["ht_share"]
        elif half == "2H":
            share = 1 - lams["ht_share"]
        return (f"TEAM {own.upper()} {half} {side.upper()} {line}",
                sg.team_total_signals(ctx, lams, own, line, side == "over", share=share, half=half))
    if mid == "29":
        side = "yes" if dl.startswith("y") else "no"
        return (f"BTTS {side.upper()}", sg.btts_signals(ctx, lams, side))
    if mid in ("31", "76"):
        share = 1.0 if mid == "31" else (1 - lams["ht_share"])
        half = "FT" if mid == "31" else "2H"
        return ("HOME CLEAN SHEET",
                sg.team_total_signals(ctx, lams, "away", 0.5, False, share=share, half=half))
    if mid in ("32", "77"):
        share = 1.0 if mid == "32" else (1 - lams["ht_share"])
        half = "FT" if mid == "32" else "2H"
        return ("AWAY CLEAN SHEET",
                sg.team_total_signals(ctx, lams, "home", 0.5, False, share=share, half=half))
    if mid in ("56", "57"):
        own = "home" if mid == "56" else "away"
        want_both = dl.startswith("y")
        return (f"{own.upper()} SCORE BOTH HALVES {dl.upper()}",
                sg.half_scoring_signals(ctx, lams, own, want_both))
    if mid == "48":
        return ("HOME WIN BOTH HALVES", sg.result_signals(ctx, lams, "home"))
    if mid in ("50", "51"):
        own = "home" if mid == "50" else "away"
        return (f"{own.upper()} WIN EITHER HALF", sg.result_signals(ctx, lams, own))
    if mid in ("33", "34"):
        own = "home" if mid == "33" else "away"
        return (f"{own.upper()} WIN TO NIL", sg.result_signals(ctx, lams, own))
    if mid in ("1", "10", "11", "12", "13"):
        parts = [p.strip().lower() for p in dl.replace("home team", "home").split(" or ")]
        merged = _merge_signal_sets([sg.result_signals(ctx, lams, p) for p in parts if p])
        return (f"RESULT {'/'.join(p.upper() for p in parts)}", merged)
    if mid in ("16", "14", "15"):
        parts = [p.strip().lower() for p in dl.split() if p.strip().lower() in ("home", "away", "draw")]
        target = parts[0] if parts else ("home" if dl.startswith("home") else "away")
        return (f"HANDICAP {target.upper()}", sg.result_signals(ctx, lams, target))
    if mid in ("47", "60", "63", "64", "78", "79", "83", "85", "86"):
        target = "home" if "home" in dl else ("away" if "away" in dl else "draw")
        return (f"HALF/RESULT {mid}", sg.result_signals(ctx, lams, target))
    if mid == "52":
        return ("HIGHEST SCORING HALF",
                _merge_signal_sets([sg.half_total_signals(ctx, lams, "1H", 0.5, True),
                                    sg.half_total_signals(ctx, lams, "2H", 0.5, True)]))
    if mid == "55":
        return ("1H/2H BTTS COMBO",
                _merge_signal_sets([sg.half_total_signals(ctx, lams, "1H", 1.5, True),
                                    sg.half_total_signals(ctx, lams, "2H", 1.5, True)]))
    if mid in mk.CORNER_IDS:
        if dl.startswith("over"):
            return (f"CORNERS OVER {line}", sg.corners_signals(ctx, cm, "over", line))
        if dl.startswith("under"):
            return (f"CORNERS UNDER {line}", sg.corners_signals(ctx, cm, "under", line))
        side = "home" if dl.startswith("home") else ("away" if dl.startswith("away") else "home")
        return (f"CORNERS {side.upper()}", sg.corners_signals(ctx, cm, side, line))
    if mid in mk.CARD_IDS:
        side = "over" if not dl.endswith("no") else "under"
        return ("CARDS", [s for s in sg.cards_signals(ctx, cards, "over", 3.5) if s["supports"] is not None])
    if mid in mk.COMBO_UNION:
        side, cond = mk.COMBO_UNION[mid]
        sets = [sg.result_signals(ctx, lams, side)]
        if cond in ("over", "under") and line is not None:
            sets.append(sg.goals_signals(ctx, lams, cond, line))
        elif cond == "gg":
            sets.append(sg.btts_signals(ctx, lams, "yes"))
        return (f"COMBO {side.upper()} OR {cond.upper()}", _merge_signal_sets(sets))
    if mid in ("548", "549", "550", "552", "553"):
        rng = mk.parse_range(desc)
        if rng is None:
            return ("", [])
        lo = rng[0]
        own = {"549": "home", "550": "away"}.get(mid)
        if own:
            return ("TEAM MULTIGOALS",
                    sg.team_total_signals(ctx, lams, own, lo - 0.5, True,
                                          share=1.0 if mid in ("549", "550") else 1.0))
        half = {"552": "1H", "553": "2H"}.get(mid)
        if half:
            share = lams["ht_share"] if half == "1H" else 1 - lams["ht_share"]
            sigs = [dict(s, label=s["label"] + f" (line scaled x{share:.2f})")
                    for s in sg.half_total_signals(ctx, lams, half, lo - 0.5, True)]
            return (f"{half} MULTIGOALS", sigs)
        return ("MULTIGOALS", sg.goals_signals(ctx, lams, "over", lo - 0.5))
    return ("", [])


def _merge_signal_sets(sets: list[list[dict]]) -> list[dict]:
    """Union several signal lists by label; supports = any component supports."""
    by_label: dict[str, dict] = {}
    for sigs in sets:
        for s in sigs:
            cur = by_label.get(s["label"])
            if cur is None:
                by_label[s["label"]] = dict(s)
            else:
                if s["supports"] is True:
                    cur["supports"] = True
                elif cur["supports"] is None and s["supports"] is False:
                    cur["supports"] = False
    return list(by_label.values())


BANNED_FAMILIES = ("TOTAL GOALS UNDER", "TEAM HOME UNDER", "TEAM AWAY UNDER",
                   "1H TOTAL UNDER", "2H TOTAL UNDER")


def is_shippable_family(family: str | None) -> bool:
    """Phase 1.7 ship-time predicate (owner-approved): Under-family rows are
    priced for analysis but can never enter the shipped board."""
    u = (family or "").upper()
    return not (("UNDER" in u and not u.startswith("COMBO"))
                or any(u.startswith(b) for b in BANNED_FAMILIES))


def _field_count(ev: dict) -> int:
    n = 0
    for key in ("teamProfiles", "recentGoals", "recentMatchDetails", "form", "congestion",
                "squadAverages", "overunder", "recentCorners", "recentCornersAgainst",
                "scoringConceding", "possessionValue", "disciplinary", "standings", "h2h",
                "venue", "goals", "topGoals", "lineup", "matchStats", "topAssists"):
        if (ev.get("stats") or {}).get(key):
            n += 1
    for key in ("xg", "availability", "weather", "referee", "liveInjuries"):
        if ev.get(key):
            n += 1
    return n


def derived_fair(
    mid: str, keys: list[str], fair: dict[str, float], devig1: dict[str, float]
) -> dict[str, float]:
    """Fairs for markets 10-13, derived from the de-vigged 1X2 rather than
    their own (skinny, heavily margined) two/three-way book.

    EXTRACTED 2026-10-04 (P1 §1.4 bug 2) so tests call the production logic
    directly instead of restating the formulas — the bug these tests cover was
    invisible to a test that recomputed the arithmetic rather than calling it.
    The maths is unchanged from the original inline block apart from the fix.

    [P1 §1.4 bug 2 — "HNB/ANB fairs are wrong".] The no-bet legs (markets
    11/12/13) used `h + a` as the denominator for BOTH sides. That prices a
    no-bet market as though the draw and the loss were the same outcome. They
    are not: a no-bet bet PUSHES on the draw, so the home leg's fair is
    conditioned on the two outcomes that actually settle it — win or lose —
    which is h / (h + d). The draw is the push weight, and putting it in the
    denominator under-prices the side.

    The bug pushed value in OPPOSITE directions on the two legs (home
    under-priced ~8pp, away over-priced ~12pp on a 40/25/35 grid), so it could
    invent edge on either side rather than being a consistent downstream bias.
    `price_goal_market` already computes these correctly from the model grid
    (markets.py :204-212); this block was overriding that correct value.

    [P1 follow-up 2026-10-04] That fix applied h/(h+d), a/(d+a) to ALL of
    11/12/13, which is wrong for 11. The push outcome differs per market (names
    verified on the 10-02 sidecar): 11 "Draw No Bet" (Home/Away) pushes on the
    DRAW -> h/(h+a), a/(h+a); 12 "Home No Bet" (Draw/Away) pushes on the HOME
    win -> d/(d+a), a/(d+a); 13 "Away No Bet" (Home/Draw) pushes on the AWAY
    win -> h/(h+d), d/(h+d). Each leg = its outcome over the two that settle.
    """
    h, dr, a = devig1["home"], devig1["draw"], devig1["away"]
    push_of = {"11": "draw", "12": "home", "13": "away"}
    derived: dict[str, float] = {}
    for k in keys:
        dl = k.strip().lower()
        if "home or draw" in dl:
            derived[k] = h + dr
        elif "home or away" in dl:
            derived[k] = h + a
        elif "draw or away" in dl:
            derived[k] = dr + a
        elif mid in push_of:
            leg = next((o for o in ("home", "draw", "away") if dl.startswith(o)), None)
            if leg is None or leg == push_of[mid]:
                derived[k] = fair[k]
            else:
                denom = sum(v for o, v in devig1.items() if o != push_of[mid])
                derived[k] = devig1[leg] / denom if denom > 0 else fair[k]
        else:
            derived[k] = fair[k]
    return {k: derived.get(k, fair[k]) for k in keys}


def analyze_fixture(ev: dict, now: datetime, keep_vetoed: bool = False,
                    league_baselines: dict | None = None) -> dict | None:
    """[2026-10-04 P8] ``keep_vetoed=True`` (used by ``run.py``, the one-engine
    orchestrator) ALSO returns the priced entries ``_gate_notes`` vetoed, under
    ``vetoed_entries`` (each keeps its ``gates`` list), plus the fixture's model
    (``model``: FT score grid, 1X2, O2.5, lambdas) so the new gates re-judge
    them. Default False: output is byte-for-byte the legacy shape.

    [2026-10-07 WS2 §2a] ``league_baselines`` is the ``lake_baselines`` artifact
    from the engine inputs, used ONLY by the directive lambda path to resolve
    ``mu_team`` by tournament id. It defaults to None so every existing call site
    (and every legacy test) is untouched, and so a caller that has no baselines
    cannot accidentally pass the wrong dict. It is a keyword because it is
    genuinely optional: with None, ``mu_team`` resolves to the global prior and
    ``muSource`` says so."""
    ko_raw = ev.get("kickoff_utc")
    # [2026-10-08 WS5 D6] Resolved ONCE here (not at the lambda block below):
    # the fixture pre-gates are mode-gated too. Directive mode NEVER returns
    # NO_GRANULAR — thin data is priced (λ falls back to the league prior per
    # WS2a) and shows up as DQ deductions, so the fixture is analysed AND listed
    # (usually as NO BET INSUFFICIENT_DATA), instead of vanishing.
    mode, mode_warning = selection_mode()
    try:
        ko = datetime.fromisoformat(str(ko_raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    # v4.1 KO gate: must be > now + buffer (was: merely unstarted)
    if ko <= now + timedelta(minutes=KO_BUFFER_MIN):
        return {"status": "SKIPPED_STARTED", "home": ev.get("home"), "away": ev.get("away")}

    markets = (ev.get("odds") or {}).get("allMarkets") or []
    if not markets:
        return {"status": "INSUFFICIENT_DATA", "home": ev.get("home"), "away": ev.get("away")}

    # v4.1: >=1 granular goals source or NO BET (never synthesize priors).
    # Directive mode (D6): analyse anyway — see WS5 note above.
    _st = ev.get("stats") or {}
    _rmd = _st.get("recentMatchDetails") or {}
    if mode != "directive" and not ((_st.get("recentGoals") and (_st["recentGoals"].get("home") or _st["recentGoals"].get("away")))
            or (_st.get("goals") and (_st["goals"].get("home") or _st["goals"].get("away")))
            or (_rmd.get("home") or _rmd.get("away"))):
        return {"status": "NO_GRANULAR", "home": ev.get("home"), "away": ev.get("away")}

    # [2026-10-05 plan Phase 2] `markets` is the list already read at :355 and
    # re-walked at :435. It is passed so `ORACLE_LAMBDA_BASE=market` can fit the
    # lambdas to the book. Passing the list this function already holds (rather
    # than re-reading `ev["odds"]` inside `estimate_lambdas`) keeps the ONE
    # definition of "this fixture's markets" at the top of the function, next to
    # the `if not markets` gate that already returns INSUFFICIENT_DATA for an
    # empty book - so a market lambda fit can never run on a book this runner
    # would have refused.
    lams = estimate_lambdas(ev, now=now, markets=markets)
    # Phase 1.5: per-league rho (falls back to default until fitted).
    lams["rho"] = rho_for_league(ev.get("league"))
    # [2026-10-07 WS2 §2a] Directive lambdas, GATED ON THE ROLLBACK FLAG.
    #
    # The `estimate_lambdas` above is NOT skipped in directive mode: the plan
    # keeps it as the diagnostic `lamEnsemble`, and it is what computes
    # `ht_share`, `source_count`, the trim flags and the market-base diagnostics
    # that everything downstream reads. Only `lh`/`la` — the numbers the Grid is
    # built from — are replaced. So a directive run can always be compared
    # against the legacy number for the same fixture, which is the only way to
    # tell a directive improvement from a directive accident.
    #
    # The flag is read HERE, at the one place the lambdas are chosen, rather than
    # inside `directive_model`: a mode branch buried in the model would apply to
    # the ensemble fallback tier too, and the fallback tier must stay
    # byte-identical to legacy in both modes. In legacy mode this block is not
    # entered and `lams` is the dict `estimate_lambdas` returned, untouched.
    lam_directive: dict | None = None
    lam_ensemble_h, lam_ensemble_la = lams["lh"], lams["la"]
    if mode == "directive":
        try:
            lam_directive = directive_lambdas(
                ev, lake_baselines=league_baselines, now=now, markets=markets)
        except Exception as exc:  # noqa: BLE001 - a pricing fallback must not abort a run
            # NEVER A CRASH AND NEVER A SILENT LEGACY PRICE. A fixture that cannot
            # be priced by the directive model still gets analysed, priced by the
            # ensemble, and carries this reason where the report can show it.
            lam_directive = {
                "error": f"{type(exc).__name__}: {exc}",
                "lh": lams["lh"], "la": lams["la"],
                "lambdaPoissonSource": "ensemble_fallback",
            }
        lams["lh"], lams["la"] = lam_directive["lh"], lam_directive["la"]
        lams["mu"] = lams["lh"] + lams["la"]
        if mode_warning:
            # An unrecognised ORACLE_SELECTION_MODE resolves to "directive" (see
            # directive.selection_mode) and the reason travels with the fixture
            # rather than being printed once and lost, so a typo'd service env is
            # visible in the artifact instead of only in someone's terminal.
            lam_directive["modeWarning"] = mode_warning
    # v4.1: zero granular sources = NO BET (never price off the league prior
    # alone; Fakenham-style fallbacks priced 1X2 off MU/2 otherwise).
    # [WS5 D6] Directive mode prices it ANYWAY: the prior-based lambda IS the
    # documented WS2a fallback chain, and the thinness lands in DQ — the fixture
    # gets analysed and listed (usually NO BET INSUFFICIENT_DATA) instead of
    # silently missing from the output.
    if mode != "directive" and not lams.get("source_count"):
        return {"status": "NO_GRANULAR", "home": ev.get("home"), "away": ev.get("away")}
    grid = build_grid(lams)
    cm = corner_model(ev)
    cgrids = corner_grids(cm)
    cards = cards_model(ev)
    ctx = sg.context(ev, now=now)
    stab = stability(build_grid, lams)
    fields = _field_count(ev)
    teams = (str(ev.get("home") or ""), str(ev.get("away") or ""))

    res_ft = mk._result_of(grid.ft)
    o25 = mk.tot_ou(grid.ft, 2.5)[0]
    draw_p = res_ft[1]
    lam_ratio = max(lams["lh"], lams["la"]) / max(0.2, min(lams["lh"], lams["la"]))
    heavy_superior = lam_ratio >= 2.2

    candidates: list[dict] = []
    vetoed_entries: list[dict] = []
    vetoes = 0
    # v4.1 Phase 2: 1X2 reference for derived DC/DNB fairs. DC outcomes
    # overlap (1X/12/X2 share results) so own-market normalization invents
    # ~20pp of fake edge (33.6pp measured 09-29). Derive from de-vigged 1X2.
    devig1: dict[str, float] = {}
    for m1 in markets:
        if str(m1.get("id")) != "1":
            continue
        o1 = [num(o.get("odds")) for o in (m1.get("outcomes") or [])]
        d1 = [str(o.get("desc")) for o in (m1.get("outcomes") or [])]
        if len(o1) == 3 and all(o and o > 1.0 for o in o1):
            # [P1 §1.4 bug 8 -- was :382] The 1X2 reference was built with the
            # LEGACY multiplicative `devig`. It now uses the shared core's
            # `devig_shin`, which is the 1X2 default the TS core uses and the
            # method `parity_cases.json` records for every three-way book.
            #
            # This dictionary feeds `derived_fair`, so the error propagated into
            # every DC-1X and no-bet fair on the board -- and none of it was
            # covered by the parity suite, which only ever exercised `core.py`.
            try:
                fl = devig_shin([float(o) for o in o1])
            except DevigInputError:
                fl = None
            if fl is None:
                # An unusable 1X2 book: leave `devig1` empty so those markets
                # fall back to their own-market fair rather than a fabricated
                # reference.
                devig1 = {}
                break
            for dd, ff in zip(d1, fl):
                dl = dd.strip().lower()
                if dl.startswith("home"):
                    devig1["home"] = ff
                elif dl.startswith("draw"):
                    devig1["draw"] = ff
                elif dl.startswith("away"):
                    devig1["away"] = ff
            break
    # Phase 4.1 live selection (ORACLE_DRAW_VALUE=on, the default): the
    # fixture-level draw assessment is computed ONCE here so _gate_notes can
    # admit a qualifying Draw past the short-odds Tier-A bars per outcome.
    # Computed regardless of mode (digest parity); only selection is gated.
    draw_value = draw_value_assess(draw_p, devig1.get("draw"))
    draw_selected = draw_value_mode() == "on" and bool(draw_value.get("qualifies"))
    for m in markets:
        mid = str(m.get("id"))
        if mid not in mk.SUPPORTED_IDS:
            continue
        spec = m.get("specifier")
        outcomes = m.get("outcomes") or []
        descs = [str(o.get("desc")) for o in outcomes]
        priced = mk.price_market(mid, spec, descs, grid, cm, cgrids, cards, teams)
        if not priced:
            continue
        odds_map = {}
        for o in outcomes:
            od = num(o.get("odds"))
            if od and od > 1.0:
                odds_map[str(o.get("desc"))] = od
        keys = [k for k in priced if k in odds_map]
        if len(keys) < 2:
            continue
        # [P1 §1.4 bug 8 -- "production bypasses core.py", was :416]
        #
        # Was `fair_list, overround = devig(...)` -- the LEGACY multiplicative
        # de-vig from `oracle_indep_model`, which this module imports in the
        # block above while also importing `core`'s methods.
        #
        # That made two things true at once, and the second is the serious one:
        #   (a) the shipped fair came from a method TS does not use. The frozen
        #       parity contract records 270 `power` and 90 `shin` cases and ZERO
        #       multiplicative ones.
        #   (b) `test_core_parity.py` asserts `core.py` reproduces TS across all
        #       360 cases -- but production never called `core.py`. Every one of
        #       those assertions was passing against code that never ran. The
        #       tests were checking the maths in a drawer nobody opened.
        #
        # Now routed through the shared core, with the SAME per-shape rule the
        # TS core uses (recorded in `parity_cases.json`): a three-way book is
        # Shin-de-vigged, anything else power. A `DevigInputError` means the
        # book is unusable, so the market is DROPPED rather than normalised from
        # garbage -- consistent with how `_shrink` already treats a bad book.
        own_odds = [float(odds_map[k]) for k in keys]
        try:
            if len(own_odds) == 3:
                fair_list = devig_shin(own_odds)
                own_method = "shin"
            else:
                fair_list = devig_power(own_odds)
                own_method = "power"
        except DevigInputError:
            continue
        overround = margin_of(own_odds)
        fair = dict(zip(keys, fair_list))
        if mid in ("10", "11", "12", "13") and len(devig1) == 3:
            fair = derived_fair(mid, keys, fair, devig1)
            devig_method = "derived-1X2"
        else:
            devig_method = f"own-market:{own_method}"

        for desc in keys:
            p_win, push = priced[desc]
            odds = odds_map[desc]
            # [2026-10-04 F] The legacy path still drops a leg with push > 10%
            # (whole-line AH / totals, quarter totals). The one-engine path
            # (keep_vetoed) keeps it as a vetoed entry carrying pPush, so the
            # new push-aware gates (candidates.py ev_ship = (1-pPush)*(p*odds-1))
            # re-judge it instead of it never being seen.
            push_skip = push > MAX_PUSH
            if push_skip and not keep_vetoed:
                continue
            cond = p_win / max(1e-9, p_win + max(0.0, 1 - p_win - push)) if push > 0 else p_win
            f = fair[desc]
            # v4.1 calibration shrink (09-29: claimed 80-95%, delivered 58.3%).
            # [2026-10-02 E5] the reference point is the MARKET (the de-vigged
            # fair `f`), not 0.5: `p_s = q + alpha*(p - q)`. Monotone in the
            # edge and able to move p only toward q, so it can never inflate a
            # price the model merely likes.
            cond_s = blend_probability(f, cond, SHRINK_ALPHA)
            edge = cond - f
            edge_s = cond_s - f
            ev_ = ev_of(p_win, push, odds)
            ev_s = ev_of(cond_s, 0.0, odds)
            family, sigs = signals_for(ev, ctx, lams, cm, cards, mid, spec, desc)
            supp = sum(1 for s in sigs if s["supports"] is True)
            appl = sum(1 for s in sigs if s["supports"] is not None)
            agree = (supp / appl) if appl else 0.0
            wsupp = weighted_support(sigs)
            gmods, gcap = granular_modifiers(ctx, family, mid)
            gfmods, gfnote = green_flag_modifiers(ev)
            notes = _gate_notes(mid, desc, family, cond, cond_s, f, edge, edge_s,
                                ev_, ev_s, odds, supp, appl,
                                agree, heavy_superior, o25, draw_p, ev,
                                lams, devig_method, ctx, markets, res_ft,
                                draw_value_selected=draw_selected)
            info = [x for x in notes if x.startswith("INFO ")]
            veto_notes = [x for x in notes if not x.startswith("INFO ")]
            notes = veto_notes
            entry = {
                "eventId": ev.get("eventId"),
                "home": teams[0], "away": teams[1], "league": ev.get("league"),
                "kickoffUtc": ko_raw,
                "marketId": mid, "marketName": m.get("name") or m.get("desc"),
                "specifier": spec, "selection": desc, "family": family,
                "bookOdds": round(odds, 3),
                "modelProb": round(p_win, 4),
                "modelProbShrunk": round(cond_s, 4),
                "pPush": round(push, 4),
                "bookImplied": round(implied(odds), 4),
                "marketFair": round(f, 4),
                "devigMethod": devig_method,
                "edgePp": round(edge, 4),
                "edgePpShrunk": round(edge_s, 4),
                "ev": round(ev_, 4),
                "evShrunk": round(ev_s, 4),
                "overround": round(overround, 4),
                "signalsSupported": supp,
                "signalsApplicable": appl,
                "signalAgreement": round(agree, 3),
                "weightedSupport": wsupp,
                "familyGroup": family_group(family, mid),
                "modifiers": gmods + gfmods,
                "gradeCap": "C" if gcap else None,
                "greenFlags": gfnote,
                "signals": sigs,
                "gates": notes,
                "info": info,
                "lambda": {"lh": round(lams["lh"], 3), "la": round(lams["la"], 3),
                           "total": round(lams["mu"], 3), "htShare": round(lams["ht_share"], 3)},
                "sources": sorted(lams["sources"].keys()),
                "scoreParts": {"A": round(min(1.0, cond / 0.85), 4), "B": round(lams["agreement"], 4),
                               "C": round(min(1.0, fields / 18), 4), "D": round(1 - min(1.0, stab / 0.12), 4),
                               "E": round(min(1.0, max(0.0, edge) / 0.08), 4),
                               "S": round(min(1.0, supp / 10), 4)},
                "meta": {"venueSplit": lams["venue_split_used"], "realXg": lams["has_real_xg"],
                         "stability": round(stab, 4), "fields": fields,
                         "modelO25": round(o25, 4), "heavySuperior": heavy_superior,
                         "outlierAffected": bool(lams.get("outlier_affected")),
                         "outlierReason": lams.get("outlier_reason"),
                         "trimExcluded": lams.get("trim_excluded", 0)},
                # Phase 1.7 (owner-approved): the model PRICES the short side
                # (this entry is fully priced above) but never ships it.
                # shippable=False is enforced again at selection time below —
                # belt-and-braces behind the gate-note veto. Known opportunity
                # cost: on high-probability Overs the opposing edge is Under,
                # which we deliberately leave on the table (owner policy).
                "shippable": is_shippable_family(family),
            }
            if push_skip:
                # Not counted in `vetoes`: the legacy digest never saw this leg.
                entry["gates"] = notes + [f"legacy MAX_PUSH: push {push:.2f} > {MAX_PUSH:.2f}"]
                entry["legacyPushSkip"] = True
                vetoed_entries.append(entry)
            elif notes:
                vetoes += 1
                if keep_vetoed:
                    vetoed_entries.append(entry)
            else:
                candidates.append(entry)

    out = {"status": "ANALYZED", "home": teams[0], "away": teams[1], "league": ev.get("league"),
            "kickoffUtc": ko_raw, "markets": len(markets), "fields": fields,
            "lambda": {"lh": round(lams["lh"], 3), "la": round(lams["la"], 3)},
            "sources": sorted(lams["sources"].keys()), "stability": round(stab, 4),
            "candidates": candidates, "vetoes": vetoes,
            # Phase 4.1 selection wiring: the SAME assessment computed above
            # for _gate_notes rides the digest so pool filtering/selection can
            # quote it (and the audit can replay which mode admitted a Draw).
            "drawValue": draw_value,
            "drawValueMode": draw_value_mode()}
    if keep_vetoed:
        out["vetoed_entries"] = vetoed_entries
        out["model"] = {"ft": dict(grid.ft), "res": tuple(res_ft), "o25": o25,
                        "heavySuperior": heavy_superior, "drawSelected": draw_selected,
                        "lh": lams["lh"], "la": lams["la"], "mu": lams["mu"],
                        # [Phase 4] The per-fixture lambda base, which is what
                        # decides the blend-weight inner cap in candidates.py.
                        # Forwarded (not re-derived) so a thin-book fallback in
                        # market mode reports "stats" and gets the 0.15 cap,
                        # not the requested mode's 0.25.
                        "lambdaBase": lams.get("lambdaBase"),
                        # [Review fix] The other four Phase-2 diagnostics ride
                        # here too (see SOURCE_MANIFEST.md Phase 2 entry).
                        "lamMarket": lams.get("lamMarket"),
                        "lamStats": lams.get("lamStats"),
                        "tiltPct": lams.get("tiltPct"),
                        "fitResidual": lams.get("fitResidual"),
                        "lambdaFitError": lams.get("lambdaFitError"),
                        "lam_dc_h": dc_home_lambda(dict(grid.ft)),
                        "hasRealXg": bool(lams["has_real_xg"]),
                        # [2026-10-13 venueSplit fix] The gap manifest
                        # (report.build_gap_manifest) reads
                        # ``fixture.venueSplitUsed is None`` as "missing" — but
                        # build_fixture stamped None unconditionally, so all 239
                        # fixtures reported venueSplit missing. Forward the real
                        # per-fixture lambda flag (same source as hasRealXg).
                        "venueSplitUsed": bool(lams["venue_split_used"]),
                        # [2026-10-07 WS2 §2a] The legacy ensemble lambdas,
                        # captured BEFORE the directive path replaced lh/la. §4.1
                        # keeps `estimate_lambdas` as the diagnostic `lamEnsemble`,
                        # and a directive row that cannot say what the legacy
                        # number was cannot be compared with it.
                        "lamEnsemble": (lam_ensemble_h, lam_ensemble_la)}
        if lam_directive is not None:
            # Every number the directive lambda model produced, verbatim. Stamped
            # as a unit (not spliced into the flat model dict) so a consumer can
            # tell "the directive said 1.42 and here is why" from a set of scalars
            # that were assembled from two different models.
            out["model"]["directiveLambda"] = lam_directive
    return out


def _suspension_counts() -> dict:
    """Settled counts per suspension key from the ledgers (if present).

    Suspensions lift only after SUSPEND_MIN_N settled. Missing ledger =
    zero settled = suspensions active. Never synthesized.
    """
    try:
        from oracle_settlement import susp_counts as _agg
        return _agg()
    except (ImportError, OSError, ValueError):
        return {}


# --- DC12 looseness parameterization (python-evidence-ports plan Phase 1) ---
# Base admission bars for `_dc12_case` (v4.3 uncalibrated constants; the
# `off` relax mode reproduces the legacy byte-identical verdicts off these).
DC12_DRAW_P_MAX = 0.25
DC12_GAP_MIN = 0.30
DC12_FORM_DIFF_MIN = 4
# Relax deltas applied on top of the EFFECTIVE (env-overridden) base bars:
# DRAW_P_MAX + 0.05, GAP_MIN - 0.10, FORM_DIFF_MIN - 1.
DC12_RELAX_DRAW_BUMP = 0.05
DC12_RELAX_GAP_RELIEF = 0.10
DC12_RELAX_FORM_RELIEF = 1
DC12_SHADOW_TAG = "[shadow-would-pass]"


def _dc12_float_env(name: str, default: float) -> float:
    """Read a float env override; missing/blank/unparseable/non-finite
    falls back to `default` (never raises, never ships NaN)."""
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        v = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def dc12_thresholds() -> tuple[float, float, float]:
    """Effective (DRAW_P_MAX, GAP_MIN, FORM_DIFF_MIN): module constants
    overridden by ORACLE_DC12_DRAW_P_MAX / ORACLE_DC12_GAP_MIN /
    ORACLE_DC12_FORM_DIFF_MIN. Read per call so tests and replays can
    flip env without a restart."""
    return (
        _dc12_float_env("ORACLE_DC12_DRAW_P_MAX", DC12_DRAW_P_MAX),
        _dc12_float_env("ORACLE_DC12_GAP_MIN", DC12_GAP_MIN),
        _dc12_float_env("ORACLE_DC12_FORM_DIFF_MIN", DC12_FORM_DIFF_MIN),
    )


def dc12_relax_mode() -> str:
    """ORACLE_DC12_RELAX tri-state: `off` (default; legacy verdicts
    byte-identical), `shadow` (verdict unchanged, rejection notes gain a
    `[shadow-would-pass]` tag when the relaxed bars would admit), `on`
    (admit under the relaxed bars). Unrecognised values fall back to
    `off`, never to silent admission.

    No caller change is required in `candidates.py`: the mode is honored
    inside `_dc12_case`, whose signature is unchanged, so the
    `candidates.py:523` call keeps working as-is in all three modes
    (shadow still returns not-ok so the row stays dropped but tagged;
    on returns ok so the row ships)."""
    v = (os.environ.get("ORACLE_DC12_RELAX", "off") or "off").strip().lower()
    return v if v in ("off", "shadow", "on") else "off"


def draw_regime(ctx: dict, draw_p: float | None) -> dict:
    """Phase 4.4: reusable draw-regime feature, generalized from _dc12_case's
    decisive tests. Consumed by DC12 (below), and available to DNB, AH ±0.0/±0.5
    and any future Draw market — one definition of "decisive vs draw-prone",
    not a copy per family. Thresholds are the uncalibrated v4.3 constants;
    per-league fitting is future work once draw segments accrue."""
    form = ctx.get("form") or {}
    fd = 0
    for s in ("home", "away"):
        s5 = ((form.get(s) or {}).get("last5") or "")
        fd += sum(1 for ch in s5 if ch == "D")
    h2h = ctx.get("h2h") or {}
    hn = h2h.get("n", 0) or 0
    hdr = 0.0
    if hn >= 3:
        # h2h_rates returns `n_draw`; raw sidecar blocks use `draws`.
        hd = h2h.get("n_draw", h2h.get("draws", 0))
        hdr = (hd or 0) / hn if hn else 0.0
    try:
        dp = float(draw_p) if draw_p is not None else None
    except (TypeError, ValueError):
        dp = None
    return {
        "draw_p": dp,
        "form_draws_10": fd,
        "h2h_draw_rate": round(hdr, 3),
        "h2h_n": hn,
        "decisive": fd <= 2 and (hn < 3 or hdr <= 0.25),
        "low_draw": dp is not None and dp <= 0.25,
    }


def _dc12_eval(ctx: dict, markets: list[dict], res_ft: dict,
               dc_odds: float, lams: dict,
               draw_p_max: float, gap_min: float, form_diff_min: float,
               dc_fair: float | None = None) -> tuple[bool, str]:
    """v4.3 conditioned DC12 core under EXPLICIT thresholds (no env reads).

    Ships only via:
    (a) fade-the-draw: model draw_p <= draw_p_max AND both sides decisive
        (combined last-5 draws <= 2 AND H2H draw rate <= 25% when n>=3).
    (b) strong-side cover: one side superior (lambda gap > gap_min or form
        points diff >= form_diff_min) AND DC12 shrunk EV beats the 1X2-side and DNB-side
        alternatives head-to-head. Without price dominance the side bet
        (1X2/DNB) dominates the cover on EV, so the cover must not ship.

    `dc_fair` is the de-vigged fair probability of the DC12 quote being
    judged; it is the MARKET reference the E5 shrink pulls toward. When the
    caller cannot supply it (null), the raw implied is used and said so, never
    a silent 0.5.
    """
    try:
        from .oracle_indep_model import ev_of as _ev
    except ImportError:  # standalone use
        from oracle_indep_model import ev_of as _ev
    if isinstance(res_ft, dict):
        draw_p, p_h, p_a = res_ft.get(1, 0.0), res_ft.get(0, 0.0), res_ft.get(2, 0.0)
    else:  # tuple (home, draw, away) from _result_of
        p_h, draw_p, p_a = (list(res_ft) + [0.0, 0.0, 0.0])[:3]
    form = ctx.get("form") or {}
    reg = draw_regime(ctx, draw_p)
    fd, hn, hdr, decisive = reg["form_draws_10"], reg["h2h_n"], reg["h2h_draw_rate"], reg["decisive"]
    dp = reg["draw_p"] if reg["draw_p"] is not None else 0.0
    if reg["draw_p"] is not None and reg["draw_p"] <= draw_p_max and decisive:
        return True, (f"DC12 fade-the-draw: draw_p {dp * 100:.0f}%<=25%, "
                      f"form draws {fd}/10, H2H draws {hdr * 100:.0f}% (n={hn})")
    # (b) superiority + price dominance over side alternatives
    gap = abs((lams.get("lh") or 0.0) - (lams.get("la") or 0.0))

    def _pts(s: str) -> int:
        s5 = ((form.get(s) or {}).get("last5") or "")
        return sum(3 if ch == "W" else (1 if ch == "D" else 0) for ch in s5)
    fdiff = abs(_pts("home") - _pts("away"))
    if gap <= gap_min and fdiff < form_diff_min:
        return False, (f"DC12 rejected: no fade (draw_p {draw_p * 100:.0f}%) and "
                       f"no superiority (gap {gap:.2f}, form diff {fdiff})")
    # price dominance vs 1X2-side and DNB-side alternatives
    # (p_h/p_a/draw_p already unpacked above for dict and tuple grids)
    tot = p_h + p_a
    o1 = [None, None, None]
    dnb_h = dnb_a = None
    for m in markets or []:
        _mid = str(m.get("id"))
        if _mid == "1":
            for o in m.get("outcomes") or []:
                _dl = str(o.get("desc") or "").strip().lower()
                try:
                    _od = float(o.get("odds"))
                except (TypeError, ValueError):
                    continue
                if _dl.startswith("home"):
                    o1[0] = _od
                elif _dl.startswith("draw"):
                    o1[1] = _od
                elif _dl.startswith("away"):
                    o1[2] = _od
        elif _mid in ("11", "12", "13"):
            for o in m.get("outcomes") or []:
                _dl = str(o.get("desc") or "").strip().lower()
                try:
                    _od = float(o.get("odds"))
                except (TypeError, ValueError):
                    continue
                if _dl.startswith("home") and dnb_h is None:
                    dnb_h = _od
                elif _dl.startswith("away") and dnb_a is None:
                    dnb_a = _od
    # [2026-10-02 E5] Every shrink below is toward the MARKET, computed with
    # the shared core's `blend_probability` (q + alpha*(p - q)). An alternative
    # whose book is incomplete cannot be de-vigged, so it is DROPPED from the
    # comparison rather than shrunk toward a fabricated reference - a comparison
    # against an unknowable market is not a comparison.
    def _shrink(model_p: float, market_fair: float) -> float | None:
        try:
            return blend_probability(market_fair, model_p, SHRINK_ALPHA)
        except DevigInputError:
            return None

    q_dc12 = dc_fair if dc_fair is not None else 1.0 / dc_odds
    ev_dc_s = _shrink(p_h + p_a, q_dc12)
    try:
        ev_dc = (ev_dc_s if ev_dc_s is not None else 0.0) * float(dc_odds) - 1.0
    except (TypeError, ValueError):
        return False, "DC12 rejected: bad odds"
    alts = []
    q1: list[float] | None = None
    if o1[0] and o1[1] and o1[2]:
        # The 1X2 reference is Shin-de-vigged (the 1X2 default in the shared
        # core) and must be a COMPLETE book - three legs or nothing.
        try:
            q1 = devig_shin([float(o1[0]), float(o1[1]), float(o1[2])])
        except DevigInputError:
            q1 = None
        if q1 is not None:
            _s = _shrink(p_h, q1[0])
            if _s is not None:
                alts.append((_s * o1[0] - 1.0, f"1X2-Home @{o1[0]}"))
    if q1 is not None:
        _s = _shrink(p_a, q1[2])
        if _s is not None:
            alts.append((_s * o1[2] - 1.0, f"1X2-Away @{o1[2]}"))
    if dnb_h and dnb_a and tot > 0:
        try:
            qd = devig_power([float(dnb_h), float(dnb_a)])
        except DevigInputError:
            qd = None
        if qd is not None:
            _s = _shrink(p_h / tot, qd[0])
            if _s is not None:
                alts.append((_s * dnb_h - 1.0, f"DNB-Home @{dnb_h}"))
            _s = _shrink(p_a / tot, qd[1])
            if _s is not None:
                alts.append((_s * dnb_a - 1.0, f"DNB-Away @{dnb_a}"))
    if alts and ev_dc >= max(a[0] for a in alts):
        return True, (f"DC12 strong-side cover: gap {gap:.2f}/form diff {fdiff}, "
                      f"shrunk EV {ev_dc * 100:.1f}% beats "
                      + ", ".join(f"{n} {v * 100:.1f}%" for v, n in alts))
    if alts:
        return False, (f"DC12 rejected: side bet dominates "
                       f"(DC12 {ev_dc * 100:.1f}% vs best alt "
                       f"{max(a[0] for a in alts) * 100:.1f}%)")
    return False, "DC12 rejected: no side-alternative prices to dominate"


def _dc12_case(ctx: dict, markets: list[dict], res_ft: dict,
               dc_odds: float, lams: dict,
               dc_fair: float | None = None) -> tuple[bool, str]:
    """v4.3 conditioned DC12 entry point (signature unchanged for
    `candidates.py:523`): resolves `dc12_thresholds()` +
    `dc12_relax_mode()` and dispatches to `_dc12_eval`.

    `off` evaluates the effective base bars (legacy byte-identical at
    default env); `on` evaluates the relaxed bars (DRAW_P_MAX + 0.05,
    GAP_MIN - 0.10, FORM_DIFF_MIN - 1); `shadow` returns the base
    verdict but tags a rejection with `[shadow-would-pass]` when the
    relaxed bars would admit.
    """
    draw_p_max, gap_min, form_diff_min = dc12_thresholds()
    mode = dc12_relax_mode()
    if mode == "off":
        return _dc12_eval(ctx, markets, res_ft, dc_odds, lams,
                          draw_p_max, gap_min, form_diff_min, dc_fair=dc_fair)
    relaxed = (draw_p_max + DC12_RELAX_DRAW_BUMP,
               gap_min - DC12_RELAX_GAP_RELIEF,
               form_diff_min - DC12_RELAX_FORM_RELIEF)
    if mode == "on":
        return _dc12_eval(ctx, markets, res_ft, dc_odds, lams,
                          *relaxed, dc_fair=dc_fair)
    ok, note = _dc12_eval(ctx, markets, res_ft, dc_odds, lams,
                          draw_p_max, gap_min, form_diff_min, dc_fair=dc_fair)
    if not ok:
        rok, _ = _dc12_eval(ctx, markets, res_ft, dc_odds, lams,
                            *relaxed, dc_fair=dc_fair)
        if rok:
            note = f"{note} {DC12_SHADOW_TAG}"
    return ok, note


def _gate_notes(mid, desc, family, cond, cond_s, fair, edge, edge_s,
                ev_, ev_s, odds, supp, appl, agree,
                heavy_superior, o25, draw_p, ev, lams, devig_method,
                ctx, markets, res_ft, draw_value_selected=False) -> list[str]:
    n: list[str] = []
    # Phase 4.1 live selection: a qualifying drawValue (fixture-level, mode
    # on) admits THIS Draw outcome past the bars calibrated for short-odds
    # Tier-A shipping (MIN_PROB 55%, the 80% model-prob bar, the +15% EV
    # floor, the 2.20 odds cap, G2's >50% rule — all definitionally
    # unreachable for a 20–35% draw). Qualification itself IS the bar
    # (livable band + edge vs base AND market). Every other gate — tradable
    # odds band, MIN_EDGE/MIN_EV, G1 absurdity, signal support/agreement,
    # suspensions, exotic map-only — still applies untouched.
    _is_draw_pick = mid == "1" and str(desc or "").strip().lower().startswith("draw")
    _draw_live = bool(draw_value_selected) and _is_draw_pick
    if odds < MIN_ODDS or odds > MAX_ODDS:
        n.append("odds outside tradable band")
    if odds > TIER_A_MAX_ODDS and not _draw_live:
        n.append(f"v4.1 Tier A odds cap {TIER_A_MAX_ODDS} (tail/lottery guard)")
    if edge < MIN_EDGE:
        n.append(f"edge {edge * 100:.1f}pp below {MIN_EDGE * 100:.0f}pp")
    if ev_ < MIN_EV:
        n.append(f"EV {ev_ * 100:.1f}% below {MIN_EV * 100:.0f}%")
    if cond < MIN_PROB and not _draw_live:
        n.append(f"model prob {cond * 100:.1f}% below {MIN_PROB * 100:.0f}%")
    # v4.1 Tier A calibration bars (09-29: 39/39 shipped at EV>+0%/+3%,
    # ROI -19.2%). Ship bars use UNSHRUNK model/EV with a raised +15% EV
    # floor; shrunk columns are reported, scored, and ledger-monitored.
    # [2026-10-02 E5] The old note here read: "gating on shrunk EV>=+10% at
    # alpha=0.40 proved unreachable: max shrunk prob is 0.70, so odds<1.57
    # could never pass". That ceiling was an ARTEFACT of shrinking toward 0.5,
    # not a property of the markets. Shrinking toward the market removes it, so
    # the Tier-A bar is now judged on the UNSHRUNK probability it always was:
    # honesty via reporting + the calibration block, not via an impossible bar.
    if cond < 0.80 and not _draw_live:
        n.append(f"v4.1 Tier A needs model prob >= 80% (got {cond * 100:.1f}%)")
    # v4.3: DC12 carries its own +5% EV floor (short-odds cover can never
    # reach +15%: model 92%+ required at 1.25). All else needs +15%.
    _ev_floor = 0.05 if (mid == "10" and "home or away" in desc.lower()) else 0.15
    if ev_ < _ev_floor and not _draw_live:
        n.append(f"v4.1 Tier A needs EV >= +{_ev_floor * 100:.0f}% (got {ev_ * 100:.1f}%)")
    if abs(cond - fair) >= 0.30:
        n.append("G1 model-vs-market divergence >= 30pp (absurdity veto)")
    # Note: 15-30pp divergence is a score penalty + report flag, NOT a veto:
    # on 09-29 every prob>=80%/EV>=15% pick diverged >=15pp, so a 15pp veto
    # guarantees an empty board. Divergence is distrusted via scoring.
    min_supp = 6 if lams.get("outlier_affected") else MIN_SUPPORTS
    if supp < min_supp:
        n.append(f"only {supp} corroborating signals (need {min_supp}"
                 f"{' incl. outlier-affected>=6' if lams.get('outlier_affected') else ''})")
    if appl and agree < MIN_AGREEMENT:
        n.append(f"signal agreement {agree * 100:.0f}% below {MIN_AGREEMENT * 100:.0f}%")
    # v4.1 null-xG tail block (was surcharge; settlement: tails unproven)
    up = family.upper()
    if not lams.get("has_real_xg") and ("3.5" in family or "4.5" in family) and "OVER" in up:
        n.append("v4.1 tail BLOCKED without real xG")
    # v4.1 half-DC/DNB artifact gate (own-normalized overlapping outcomes;
    # 2H/1H totals like "2H TOTAL OVER" are NOT affected and stay shippable)
    if mid in ("63", "64", "85", "86"):
        n.append("v4.1 half-DC/DNB own-normalized overlapping outcomes: never ship on divergence alone")
    # v4.1 under-ban by meaning (old prefix list missed "TEAM AWAY FT UNDER").
    if "UNDER" in up and not up.startswith("COMBO"):
        n.append("owner rule: Under-goals not recommended")
    elif any(up.startswith(b) for b in BANNED_FAMILIES):
        n.append("owner rule: Under-goals not recommended")
    # v4.1 exotic map-only gate (settlement covers goals/team/BTTS/result
    # only; corners/cards/scores/HTFT/halves-win/to-nil/multis/odd-even/
    # clean-sheets are priced for the map, never shipped).
    if (mid in mk.CORNER_IDS or mid in mk.CARD_IDS or mid in mk.COMBO_UNION
            or mid in {"26", "27", "28", "30", "31", "32", "33", "34",
                       "45", "47", "48", "50", "51", "52", "55", "56", "57",
                       "74", "75", "76", "77", "78", "79", "94", "95",
                       "548", "549", "550", "551", "552", "553"}):
        n.append("v4.1 exotic family map-only (no settlement coverage)")
    if mid == "1" and cond <= 0.50 and not _draw_live:
        n.append("G2 1X2 needs model > 50%")
    if mid == "29" and up.endswith("YES") and heavy_superior:
        n.append("G3 BTTS Yes vetoed (heavy-superior profile)")
    if mid == "29" and up.endswith("NO") and o25 > 0.45:
        n.append("G4 BTTS No vetoed (model O2.5 > 45%)")
    if mid == "10" and "home or away" in desc.lower() and draw_p > 0.30:
        n.append("G5 DC 1-2 vetoed (draw > 30%)")
    if mid == "1" and desc.strip().lower() == "away" and odds > 2.5 and cond <= 0.40:
        n.append("G6 away win > 2.50 needs model > 40%")
    # v4.3 conditioned DC12 (mass guard REMOVED per owner; no per-board cap).
    # Ships only on fade-the-draw or superiority + price dominance (see
    # _dc12_case). Strong granular floor stays: supp>=6.
    if mid == "10" and "home or away" in desc.lower():
        if supp < 6:
            n.append("DC12 needs supp>=6 (strong granular floor)")
        else:
            _ok, _note = _dc12_case(ctx, markets, res_ft, odds, lams, dc_fair=fair)
            if _ok:
                n.append(f"INFO {_note}")
            else:
                n.append(_note)
    # v4.1 suspensions from 09-29 settlement (lift at SUSPEND_MIN_N settled):
    _sc = _suspension_counts()
    _lg = str((ev.get("league") or ""))
    def _susp(key: str, active: bool, reason: str):
        if active and _sc.get(key, 0) < SUSPEND_MIN_N:
            n.append(f"SUSPENDED {reason} ({_sc.get(key, 0)}/{SUSPEND_MIN_N} settled)")
    _susp("uefa-nations-directional",
          ("NATIONS" in _lg.upper()) and mid in ("1", "10", "11", "12", "13", "16"),
          "UEFA-Nations directionals 1/5 on 09-29")
    _susp("sh-team-totals", mid in ("91", "92"),
          "SH team totals 0-0 losses on 09-29")
    _susp("sub160-o25",
          up.startswith("TOTAL GOALS OVER 2.5") and odds < 1.60,
          "sub-1.60 Over 2.5 0-0-prone on 09-29")
    if _draw_live:
        n.append("INFO draw-value selection (ORACLE_DRAW_VALUE=on): "
                 "short-odds Tier-A bars replaced by drawValue qualification")
    return n


W = {"A": 0.30, "B": 0.20, "C": 0.15, "D": 0.10, "E": 0.10, "S": 0.15}

# v4.2 item 4: signal quality weights (ledger-tunable). Rate-based evidence
# with samples outranks volume/context. Binary `supp` still gates (stability);
# `wsupp` ranks and crowns the family champion.
SIG_W_RATE = 1.0
SIG_W_COUNT = 0.5
SIG_W_CONTEXT = 0.0


def signal_weight(label: str) -> float:
    """Quality weight from label discipline (rate/hit-rate/n games = 1.0,
    volume/proxy/rest/availability/possession = 0.5, context = 0.0)."""
    l = (label or "").lower()
    if "(context)" in l:
        return SIG_W_CONTEXT
    if ("hit-rate" in l or "hit rate" in l or " per game" in l or " avg" in l
            or "scoring (" in l or "matches scoring" in l or "goals avg" in l
            or "rate" in l and ("recent" in l or "season" in l or "h2h" in l)):
        return SIG_W_RATE
    if ("shot volume" in l or "rest days" in l or "availability" in l
            or "possession" in l or "standing" in l or "clean-sheet" in l
            or " stretches" in l or "commentary" in l):
        return SIG_W_COUNT
    return SIG_W_COUNT


def weighted_support(sigs: list[dict]) -> float:
    return round(sum(signal_weight(s["label"]) for s in sigs if s["supports"] is True), 2)


# Phase 4.1: bounded draw-value detector (shadow diagnostic — computed
# always; selection behind ORACLE_DRAW_VALUE). Ground truth: draws are
# ~25.9% of matches yet mildly under-bet; this engine historically only
# avoided draws (drawHeavy regime, G5 veto, DNB strip) and never priced
# them for value.
LEAGUE_DRAW_BASE = 0.259


def draw_value_mode() -> str:
    """ORACLE_DRAW_VALUE tri-state (default `on` since the 2026-10-01
    owner flip-on; explicit `support`-style rollback is `off`).
    `on` = a qualifying drawValue admits the Draw selection past the
    short-odds Tier-A bars (see _gate_notes); `shadow` = assess only
    (pre-flip behavior, digest without selection); `off` = never select
    (the digest is still computed — assessment parity, selection gated).
    Unknown values fall back to the live default, never to silent off."""
    v = (os.environ.get("ORACLE_DRAW_VALUE", "on") or "on").strip().lower()
    if v in ("on", "shadow", "off"):
        return v
    return "on"


def draw_value_assess(model_draw: float | None, fair_draw: float | None) -> dict:
    """edgePp vs BOTH the de-vigged draw (when available) and the league base
    rate; qualifies only on agreement (bias-robust: Shin/power de-vig
    over-corrects draws downward, so a single-method edge is distrusted) with
    model draw inside the livable 0.20–0.35 band. Pure assessment — the
    caller decides use: the fixture digest always carries it, and selection
    admits a qualifying Draw past the short-odds bars only when
    draw_value_mode() is `on` (see _gate_notes)."""
    out = {"modelDrawP": model_draw, "fairDrawP": fair_draw,
           "leagueDraw": LEAGUE_DRAW_BASE, "edgePp": None, "qualifies": False,
           "reasons": []}
    try:
        md = float(model_draw) if model_draw is not None else None
    except (TypeError, ValueError):
        md = None
    if md is None or not (0.20 <= md <= 0.35):
        out["reasons"].append("model draw outside 0.20-0.35 livable band")
        return out
    try:
        fd = float(fair_draw) if fair_draw is not None else None
    except (TypeError, ValueError):
        fd = None
    e_league = (md - LEAGUE_DRAW_BASE) * 100.0
    e_market = (md - fd) * 100.0 if fd is not None else None
    out["edgePp"] = round(e_market if e_market is not None else e_league, 2)
    if e_league < 3.0:
        out["reasons"].append("no edge vs league base rate")
        return out
    if e_market is not None and e_market < 4.0:
        out["reasons"].append("no edge vs de-vigged draw (bias-robust floor)")
        return out
    out["qualifies"] = True
    out["reasons"].append("draw value: edge vs base and market agree")
    return out


# v4.2 item 1: family groups for the per-fixture championship.
def family_group(family: str, mid: str) -> str:
    u = (family or "").upper()
    if u.startswith("TOTAL GOALS OVER") or "1H TOTAL" in u or "2H TOTAL" in u:
        return "GOALS"
    if u.startswith("TEAM") and "OVER" in u:
        return "TEAM"
    if u.startswith("BTTS"):
        return "BTTS"
    if u.startswith("RESULT") or u.startswith("HANDICAP") or u.startswith("HALF/RESULT"):
        return "DIRECTIONAL"
    return "OTHER"


def _num2(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# v4.2 item 2: green-flag hook. The live sidecar carries no engine flags
# (they exist only in the HTML extractor path), so this reports ABSENT and
# applies nothing — but the modifier contract is live for enriched feeds.
def green_flag_modifiers(ev: dict) -> tuple[list[dict], str]:
    flags = (ev.get("engine") or {}).get("flags") or []
    if not flags:
        return [], "green-flags absent (sidecar has no engine block)"
    mods: list[dict] = []
    joined = " ".join(str(f) for f in flags).lower()
    if "derby" in joined or "rival" in joined:
        mods.append({"label": "green-flag: derby/rivalry", "delta": -6.0,
                     "note": "derby veto (D-3 class)"})
    if "cup" in joined and "knockout" in joined:
        mods.append({"label": "green-flag: cup knockout", "delta": -3.0,
                     "note": "cup suppression (R3)"})
    return mods, f"{len(flags)} engine flags read"


# v4.2 item 3: capped modifiers from previously-unmined granular blocks.
# Each is worth at most +/-1.5 score, never decisive alone; negatives can
# cap the grade at C. Mined-but-unused rows adjust confidence, not counts.
def granular_modifiers(ctx: dict, family: str, mid: str) -> tuple[list[dict], bool]:
    u = (family or "").upper()
    mods: list[dict] = []
    cap_c = False
    tg = ctx.get("topGoals") or {}
    for side in ("home", "away"):
        g = _num2((tg.get(side) or {}).get("top_scorer_goals"))
        if g is not None and g >= 3 and ("TEAM" in u or "TOTAL" in u):
            mods.append({"label": f"top-scorer {side} {g} goals", "delta": 1.0,
                         "note": "prolific scorer supports goals side"})
    avail = ctx.get("avail") or {}
    for side in ("home", "away"):
        idx = _num2((avail.get(side) or {}).get("idx"))
        if idx is not None and idx < 0.5 and ("RESULT" in u or "HANDICAP" in u):
            mods.append({"label": f"squad availability {side} idx {idx}",
                         "delta": -1.5, "note": "key players out"})
            cap_c = True
    cong = ctx.get("cong") or {}
    rests = [_num2((cong.get(s) or {}).get("rest_days")) for s in ("home", "away")]
    rests = [r for r in rests if r is not None]
    if rests and min(rests) < 3.0 and "OVER" in u:
        mods.append({"label": f"congestion min-rest {min(rests):.1}d", "delta": -1.0,
                     "note": "fatigue suppresses goals"})
    comm = " ".join(str(c) for c in (ctx.get("commentary") or [])).lower()
    if comm and ("unbeaten" in comm or "haven't lost" in comm or "havenot lost" in comm
                 or "not lost" in comm) and ("RESULT" in u or "HANDICAP" in u):
        mods.append({"label": "commentary unbeaten streak", "delta": 0.5,
                     "note": "streak corroboration (modifier only)"})
    if comm and ("clean sheet" in comm or "shutout" in comm) and "BTTS" in u:
        mods.append({"label": "commentary clean-sheet note", "delta": -1.0,
                     "note": "supports BTTS-No direction (informational)"})
    return mods, cap_c


def score_candidate(c: dict) -> float:
    sp = c["scoreParts"]
    core = sum(W[k] * sp[k] for k in W)
    score = 100.0 * core
    if c["marketId"] == "1":
        score -= 6.0                      # owner rule: 1X2 last resort
    if c["bookOdds"] > 3.5:
        score -= 4.0
    if c["signalsSupported"] >= 8:
        score += 3.0
    if c["meta"]["venueSplit"]:
        score += 2.0
    if c["meta"]["realXg"]:
        score += 2.0
    if c["meta"]["stability"] > 0.05:
        score -= 3.0
    # v4.1 settlement penalties (09-29 lessons)
    if c["meta"].get("outlierAffected") and c["signalsSupported"] < 6:
        score -= 6.0
    # [2026-10-02 E8] The `-8.0` "half-DC/DNB artifact" penalty on market ids
    # 63/64/85/86 is DELETED. It existed to compensate for DNB data that was
    # mis-mapped by substring market matching (half-time DNB overwriting full
    # time, `dnb.away` null 224/224, the wrong outcome ids). D1 fixed that data
    # at the source; keeping the penalty would now tax a correct market for a
    # bug that no longer exists, and the veto in `_gate_notes` already refuses
    # those ids outright - so the penalty was never even load-bearing for
    # shipping, only for ranking among rows that were already being vetoed.
    # v4.3: DC12 mass-guard penalty REMOVED per owner (conditioned rule above
    # governs instead; no per-board cap).
    # [P1 §1.4 bug 8] The predicate was `== "own-market"`. Bug 8 changed the tag to
    # `own-market:<method>` so the shipped record names the de-vig actually used
    # ("power" / "shin"), and an exact match would have silently stopped firing
    # — quietly deleting this penalty rather than failing. A prefix test keeps the
    # rule intact across both tag shapes.
    if str(c.get("devigMethod") or "").startswith("own-market") and c["marketId"] in ("10", "11", "12", "13"):
        score -= 4.0                      # 1X2 reference missing: distrust
    try:
        if abs(c["modelProb"] - c["marketFair"]) >= MAX_DIVERGENCE:
            score -= 4.0                  # G1: 15-30pp divergence distrusted, not vetoed
    except (KeyError, TypeError):
        pass
    # v4.2 items 3+4: capped granular/green-flag modifiers + quality weight.
    for m in c.get("modifiers") or []:
        try:
            score += max(-1.5, min(1.5, float(m.get("delta") or 0.0)))
        except (TypeError, ValueError):
            pass
    try:
        score += min(3.0, max(0.0, float(c.get("weightedSupport") or 0.0)) * 0.5)
    except (TypeError, ValueError):
        pass
    return round(score, 2)


def classify(score: float, cap: str | None = None) -> str:
    if cap == "C":
        return "VIABLE" if score >= 65 else "WATCH"
    if score >= 85:
        return "STRONGLY RECOMMENDED"
    if score >= 75:
        return "RECOMMENDED"
    if score >= 65:
        return "VIABLE"
    return "WATCH"


def crown_fixture(cands: list[dict]) -> tuple[str, list[dict]]:
    """v4.2 item 1: per-fixture family championship.

    support mode (explicit `ORACLE_CROWN_OBJECTIVE=support` rollback): groups
    the fixture's gated candidates, crowns the group whose best has the most
    weighted support (tiebreak: headroom = max shrunk edge, then max score).
    Only the champion group's candidates enter the global pool, so the slot
    expresses the family's direction — tally supremacy port.

    ev mode (DEFAULT since the 2026-10-01 owner flip-on; unset or `ev`): EV leads, support
    is the tiebreak. AH runs its own championship (1.4); support is
    band-discounted (1.2) and information-gain scaled (1.3); a group whose
    best shrunk edge is not positive cannot champion (hard +EV floor — NO
    BET is a first-class outcome). Explicit `support` keeps the legacy
    behavior byte-identical for rollback.
    """
    # [2026-10-01 flip-on] Owner override: EV-primary is the live default
    # (unset ⇒ ev). Explicit `support` restores the legacy byte-identical
    # mode for rollback.
    mode = (os.environ.get("ORACLE_CROWN_OBJECTIVE", "ev") or "ev").strip().lower()
    if mode == "ev":
        return _crown_ev(cands)
    groups: dict[str, list[dict]] = {}
    for c in cands:
        groups.setdefault(c.get("familyGroup") or "OTHER", []).append(c)
    if not groups:
        return "", []
    def best_of(cs: list[dict]) -> dict:
        return max(cs, key=lambda c: (c.get("weightedSupport") or 0.0,
                                      c.get("edgePpShrunk") or -99.0,
                                      c.get("score") or 0.0))
    ranked = sorted(groups.items(),
                    key=lambda kv: (best_of(kv[1]).get("weightedSupport") or 0.0,
                                    best_of(kv[1]).get("edgePpShrunk") or -99.0,
                                    best_of(kv[1]).get("score") or 0.0),
                    reverse=True)
    champ = ranked[0][0]
    for c in cands:
        c["familyChampion"] = champ
        c["crownObjective"] = "support"
        c["familyVote"] = {g: round(best_of(cs).get("weightedSupport") or 0.0, 2)
                           for g, cs in groups.items()}
    return champ, groups[champ]


# --- Phase 1.1-1.4: EV-primary crown ---------------------------------------
AH_MARKET_IDS = {"14", "15", "16"}


def _implied_prob(c: dict) -> float | None:
    """Raw book-implied probability as a band proxy (pre-vig is fine: bands,
    not prices, are decided here)."""
    try:
        o = float(c.get("bookOdds") or 0)
        return 1.0 / o if o > 1 else None
    except (TypeError, ValueError):
        return None


def band_support_scale(c: dict) -> float:
    """1.2: mirror the favourite-longshot bias — support for short-odds
    lines is worth a fraction (the book is sharpest there)."""
    ip = _implied_prob(c)
    if ip is None:
        return 1.0
    if ip >= 0.80:
        return 0.4
    if ip >= 0.65:
        return 0.7
    if ip >= 0.50:
        return 0.9
    return 1.0


def info_gain_scale(c: dict) -> float:
    """1.3: deviation vs coincidence — support counts fully only when the
    candidate's shrunk edge shows the flags explain a mispricing, not a
    market consensus. Floored so thin-edge families are discounted, never zeroed."""
    edge = abs(c.get("edgePpShrunk") or 0.0)
    return min(1.0, max(0.25, edge / 8.0))


def effective_support(c: dict) -> float:
    return round((c.get("weightedSupport") or 0.0) * band_support_scale(c) * info_gain_scale(c), 2)


def _ev_group_key(c: dict) -> str:
    if str(c.get("marketId") or "") in AH_MARKET_IDS:
        return "AH"
    return c.get("familyGroup") or "OTHER"


def _crown_ev(cands: list[dict]) -> tuple[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for c in cands:
        c["effectiveSupport"] = effective_support(c)
        groups.setdefault(_ev_group_key(c), []).append(c)
    if not groups:
        return "", []

    def best_of(cs: list[dict]) -> dict:
        return max(cs, key=lambda c: (c.get("edgePpShrunk") or -99.0,
                                      c.get("effectiveSupport") or 0.0,
                                      c.get("score") or 0.0))

    eligible = [(g, cs) for g, cs in groups.items() if (best_of(cs).get("edgePpShrunk") or 0.0) > 0]
    if not eligible:
        for c in cands:
            c["familyChampion"] = ""
            c["crownObjective"] = "ev"
        return "", []
    ranked = sorted(eligible,
                    key=lambda kv: (best_of(kv[1]).get("edgePpShrunk") or -99.0,
                                    best_of(kv[1]).get("effectiveSupport") or 0.0,
                                    best_of(kv[1]).get("score") or 0.0),
                    reverse=True)
    champ = ranked[0][0]
    for c in cands:
        c["familyChampion"] = champ
        c["crownObjective"] = "ev"
        c["familyVote"] = {g: round(best_of(cs).get("effectiveSupport") or 0.0, 2)
                           for g, cs in groups.items()}
    return champ, groups[champ]


def render_markdown(out: dict) -> str:
    L: list[str] = []
    L.append(f"# ORACLE independent Top-{len(out['top39'])} — {out['date']}")
    L.append("")
    L.append(f"- Generated: {out['generatedAt']} (sidecar scraped {out['sidecarScrapedAt']})")
    L.append(f"- Sidecar events: {out['sidecarEvents']} · analyzed pre-kickoff fixtures: {out['fixturesAnalyzed']}")
    L.append(f"- Status mix: {out['statusMix']}")
    L.append(f"- Qualified candidates: {out['qualifiedCandidates']} · selected: {len(out['top39'])}"
             f" (max {MAX_PER_FIXTURE}/fixture, market depth >= {out['minMarketDepth']})")
    L.append(f"- Gates: {out['gateThresholds']}")
    L.append("")
    L.append("| # | Kick-off (UTC) | Fixture | League | Market | Selection | Odds | Model % (shr) | "
             "De-vig % [m] | Edge pp (shr) | EV % (shr) | Signals | Agree | Score | Class |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for i, c in enumerate(out["top39"], 1):
        L.append(
            f"| {i} | {c['kickoffUtc'][11:16]} | {c['home']} v {c['away']} | {c['league']} | "
            f"{c['marketName']} {c['specifier'] or ''} | **{c['selection']}** | {c['bookOdds']} | "
            f"{c['modelProb'] * 100:.1f}% ({c.get('modelProbShrunk', c['modelProb']) * 100:.1f}%) | "
            f"{c['marketFair'] * 100:.1f}% [{c.get('devigMethod', '?')[0]}] | +{c['edgePp'] * 100:.1f} "
            f"(+{c.get('edgePpShrunk', c['edgePp']) * 100:.1f}) | "
            f"{c['ev'] * 100:.1f}% ({c.get('evShrunk', c['ev']) * 100:.1f}%) | {c['signalsSupported']}/{c['signalsApplicable']} | "
            f"{c['signalAgreement'] * 100:.0f}% | {c['score']} | {c['classification']} |")
    L.append("")
    L.append("## Evidence detail — Top 10 full (Telegram dual view; rest one-line)")
    for i, c in enumerate(out["top39"][:10], 1):
        L.append("")
        L.append(f"### {i}. {c['home']} v {c['away']} — {c['selection']} "
                 f"({c['marketName']} {c['specifier'] or ''} @ {c['bookOdds']})")
        L.append(f"- League {c['league']} · kick-off {c['kickoffUtc']} · eventId {c['eventId']} "
                 f"· market depth {c['marketDepth']} · data fields {c['meta']['fields']}")
        L.append(f"- Ensemble lambda: home {c['lambda']['lh']} / away {c['lambda']['la']} "
                 f"(total {c['lambda']['total']}, 1H share {c['lambda']['htShare']}) · "
                 f"stability {c['meta']['stability']} · de-vig {c.get('devigMethod', '?')} "
                 f"overround {c['overround']}")
        L.append(f"- Sources: {', '.join(c['sources'])}")
        L.append(f"- Model {c['modelProb'] * 100:.2f}% (shrunk {c.get('modelProbShrunk', 0) * 100:.2f}%) vs "
                 f"de-vigged market {c['marketFair'] * 100:.2f}% "
                 f"(edge +{c['edgePp'] * 100:.2f}pp / shrunk +{c.get('edgePpShrunk', 0) * 100:.2f}pp, "
                 f"EV {c['ev'] * 100:.2f}% / shrunk {c.get('evShrunk', 0) * 100:.2f}%, "
                 f"raw implied {c['bookImplied'] * 100:.2f}%)")
        _aff = " · OUTLIER-AFFECTED" if c["meta"].get("outlierAffected") else ""
        L.append(f"- Confirming granular signals ({c['signalsSupported']}/{c['signalsApplicable']} agree){_aff}:")
        for s in c["signals"]:
            if s["supports"] is True:
                L.append(f"    - {s['label']}: {s['value']}")
    if len(out["top39"]) > 10:
        L.append("")
        L.append("## Board rows 11+ (one-line audit)")
        for i, c in enumerate(out["top39"][10:], 11):
            _aff = " OUTLIER" if c["meta"].get("outlierAffected") else ""
            L.append(f"- {i}. {c['home']} v {c['away']} {c['selection']} @ {c['bookOdds']} "
                     f"model {c['modelProb'] * 100:.1f}%/shr {c.get('modelProbShrunk', 0) * 100:.1f}% "
                     f"sig {c['signalsSupported']}/{c['signalsApplicable']}{_aff}")
    if out.get("reserves"):
        L.append("")
        L.append("## Reserves (qualified, ranked below the board)")
        L.append("| Fixture | Selection | Odds | Model % | Edge pp | Signals | Score |")
        L.append("|---|---|---|---|---|---|---|")
        for c in out["reserves"]:
            L.append(f"| {c['home']} v {c['away']} | {c['selection']} | {c['bookOdds']} | "
                     f"{c['modelProb'] * 100:.1f}% | +{c['edgePp'] * 100:.1f} | "
                     f"{c['signalsSupported']}/{c['signalsApplicable']} | {c['score']} |")
    return "\n".join(L) + "\n"


def _parse_argv(argv: list[str]) -> tuple[str | None, str | None, str | None]:
    """[2026-10-02 overhaul P0/G1] Positional `date` plus optional
    `--sidecar <path>` (frozen capture) and `--now <iso>` (frozen clock).
    Backwards-compatible: `python -m tools.oracle_engine.oracle_indep_run` and
    `… <date>` behave exactly as before."""
    date: str | None = None
    sidecar: str | None = None
    now: str | None = None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--sidecar" and i + 1 < len(argv):
            sidecar = argv[i + 1]
            i += 2
        elif a == "--now" and i + 1 < len(argv):
            now = argv[i + 1]
            i += 2
        elif date is None:
            date = a
            i += 1
        else:
            raise SystemExit(f"unexpected argument: {a}")
    return date, sidecar, now


def main(argv: list[str]) -> int:
    date, sidecar, now_raw = _parse_argv(argv)
    now = _parse_now(now_raw)
    events, meta = load_events(date, sidecar)
    date = meta["date"]

    statuses: dict[str, int] = {}
    results: list[dict] = []
    for ev in events:
        r = analyze_fixture(ev, now)
        if r is None:
            statuses["UNPARSEABLE"] = statuses.get("UNPARSEABLE", 0) + 1
            continue
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
        if r["status"] == "ANALYZED":
            results.append(r)

    # candidates with score; v4.2 item 1: per-fixture family championship
    # runs BEFORE global ranking so each slot expresses one direction.
    pool: list[dict] = []
    for r in results:
        if not r["candidates"]:
            continue
        for c in r["candidates"]:
            if r["markets"] < MIN_MARKET_DEPTH:
                continue
            c["score"] = score_candidate(c)
            c["classification"] = classify(c["score"], c.get("gradeCap"))
            c["marketDepth"] = r["markets"]
        _champ, _champs = crown_fixture([c for c in r["candidates"]
                                         if r["markets"] >= MIN_MARKET_DEPTH
                                         and "marketDepth" in c])
        pool.extend(_champs)
    pool.sort(key=lambda c: -c["score"])

    selected: list[dict] = []
    per_fixture: dict[str, int] = {}
    per_league: dict[str, int] = {}
    unshippable = 0
    for c in pool:
        if len(selected) >= MAX_PICKS:
            break
        # Phase 1.7 ship-time enforcement: Under-family rows are priced for
        # analysis but can never enter the shipped board (owner policy).
        if c.get("shippable", True) is False:
            unshippable += 1
            continue
        key = c["eventId"]
        if per_fixture.get(key, 0) >= MAX_PER_FIXTURE:
            continue
        if per_league.get(c["league"] or "", 0) >= MAX_PER_LEAGUE:
            continue
        per_fixture[key] = per_fixture.get(key, 0) + 1
        per_league[c["league"] or ""] = per_league.get(c["league"] or "", 0) + 1
        selected.append(c)

    out = {
        "date": date,
        "generatedAt": now.isoformat().replace("+00:00", "Z"),
        "sidecarScrapedAt": meta["scrapedAt"],
        "sidecarEvents": meta["raw"],
        "fixturesAnalyzed": len(results),
        "statusMix": statuses,
        "minMarketDepth": MIN_MARKET_DEPTH,
        "gateThresholds": {
            "minEdgePp": MIN_EDGE, "minEv": MIN_EV, "maxDivergence": MAX_DIVERGENCE,
            "minModelProb": MIN_PROB, "minSignals": MIN_SUPPORTS,
            "minSignalAgreement": MIN_AGREEMENT, "maxOdds": MAX_ODDS,
            "shrinkAlpha": SHRINK_ALPHA, "shrinkReference": SHRINK_REFERENCE,
            "tierAShrunkEv": TIER_A_MIN_SHRUNK_EV,
            "tierAMaxOdds": TIER_A_MAX_ODDS, "maxPerFixture": MAX_PER_FIXTURE,
            "maxPerLeague": MAX_PER_LEAGUE, "koBufferMin": KO_BUFFER_MIN,
            "suspendMinN": SUSPEND_MIN_N,
        },
        "qualifiedCandidates": len(pool),
        "top39": selected,
        "reserves": [c for c in pool if c not in selected][:15],
        "fixtureDigest": [
            {"home": r["home"], "away": r["away"], "league": r["league"],
             "kickoffUtc": r["kickoffUtc"], "markets": r["markets"], "fields": r["fields"],
             "lambda": r["lambda"], "sources": r["sources"], "stability": r["stability"],
             "candidates": len(r["candidates"]), "vetoes": r["vetoes"],
             # Phase 4.1 pool filtering: the digest carries the draw
             # assessment so selection (and any consumer of this board)
             # reads the same qualification the gates applied.
             "drawValue": r.get("drawValue"), "drawValueMode": r.get("drawValueMode")}
            for r in results
        ],
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUT_DIR / f"oracle_indep_top39_{date}.json"
    json_path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    md_path = OUT_DIR / f"oracle_indep_top39_{date}.md"
    md_path.write_text(render_markdown(out), encoding="utf-8")
    # v4.1 Phase 6: settlement ledger template (publish fields; result/closing
    # filled post-match from official sources — never from memory).
    led_path = OUT_DIR / "oracle_settlement.json"
    try:
        _existing = json.loads(led_path.read_text(encoding="utf-8"))
        _seen = {(r.get("date"), r.get("eventId"), r.get("marketId"), r.get("selection"))
                 for r in _existing}
    except (OSError, ValueError):
        _existing, _seen = [], set()
    _new = 0
    for c in selected:
        _key = (date, c["eventId"], c["marketId"], c["selection"])
        if _key in _seen:
            continue
        _lg = str(c.get("league") or "")
        _susp = ""
        if "NATIONS" in _lg.upper() and c["marketId"] in ("1", "10", "11", "12", "13", "16"):
            _susp = "uefa-nations-directional"
        elif c["marketId"] in ("91", "92"):
            _susp = "sh-team-totals"
        _existing.append({
            "date": date, "eventId": c["eventId"], "home": c["home"], "away": c["away"],
            "league": c["league"], "kickoffUtc": c["kickoffUtc"],
            "marketId": c["marketId"], "marketName": c["marketName"],
            "specifier": c["specifier"], "selection": c["selection"],
            "odds_publish": c["bookOdds"], "model_prob": c["modelProb"],
            "model_prob_shrunk": c.get("modelProbShrunk"), "devig_prob": c["marketFair"],
            "devig_method": c.get("devigMethod"), "ev": c["ev"], "ev_shrunk": c.get("evShrunk"),
            "corr": c["signalsSupported"], "tier": "A", "susp_key": _susp,
            # [audit-6] Persist the overall score so the STRONGLY bar's overall
            # half can be calibrated once n>=100 (today's ledger rows carry no
            # overallScore — the reason overall_gt is held at fallback).
            "overall_score": c.get("score"),
            "closing_odds": None, "result": None, "profit": None,
        })
        _new += 1
    led_path.write_text(json.dumps(_existing, indent=1), encoding="utf-8")
    print(f"sidecar events: {meta['raw']}  analyzed: {len(results)}  statusMix: {statuses}")
    print(f"qualified candidates: {len(pool)}  selected: {len(selected)}  unshippable-skipped: {unshippable}")
    print(f"wrote {json_path}")
    print(f"wrote {md_path}")
    print(f"ledger: +{_new} rows -> {led_path} (total {len(_existing)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
