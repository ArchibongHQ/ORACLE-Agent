"""ORACLE INDEPENDENT AUDIT — runner (2026-09-27).

Reads today's sidecar, prices every supported market off a single per-fixture
joint scoreline model, de-vigs the bookmaker quotes, counts the independent
granular-stat signals that confirm each selection, applies the project's
post-mortem gates (oracle-bet-candidates v2) and writes the ranked board.

C1: this is the promotion of `scripts/oracle_indep_*.py` into `tools/oracle_audit/`
— Python on purpose, because a TS port importing the engine's own `devig.ts` /
`buildV3Grid` could never disagree with the engine, which would turn the audit
into a tautology. The pricing maths is unchanged. What is new is the
reconciliation the audit programme asked for:

  · `engine_ref` — STEP 0: every candidate carries the ENGINE's own published
                   verdict / tallyScore / indicators / grade beside the audit's
                   count, so agreement is stated and disagreement is a NAMED
                   finding instead of a mystery.
  · `slots`      — the audit's corroboration count reduced to the engine's own
                   slot arithmetic, so the two counters are commensurable.
  · `divergence` — the Mispricing Report, built from the BROAD priced set (not
                   from the gated board), written as its own artifact.

Usage:  python tools/oracle_audit/audit_run.py [YYYY-MM-DD]

Env:    ORACLE_AUDIT_STEP0 = off | shadow | on   (default shadow)
          off    — the engine artifact is not read at all: no `step0` and no
                   `step0Census` key appears anywhere. (`engineSlots` still
                   runs, because it mirrors a registry DEFINITION rather than
                   consulting the engine — without it the two counters stay
                   incommensurable.)
          shadow — the engine is quoted beside every candidate and nothing is
                   gated by it (the audit must never inherit the engine's seat).
          on     — today identical to shadow; reserved as the seat any future
                   gate would live behind, tri-state on purpose.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import audit_markets as mk  # noqa: E402
import audit_signals as sg  # noqa: E402
import divergence  # noqa: E402
import engine_ref  # noqa: E402
import slots as slot_registry  # noqa: E402
from audit_model import (  # noqa: E402
    build_grid,
    cards_model,
    corner_model,
    devig,
    estimate_lambdas,
    ev_of,
    implied,
    mean,
    num,
    stability,
)
from audit_markets import corner_grids  # noqa: E402

# repo root: tools/oracle_audit/audit_run.py -> tools/ -> <repo>
ROOT = Path(__file__).resolve().parents[2]
SIDECAR = ROOT / ".tmp" / "fixtures" / "sportybet_today.json"
# gitignored, and the same place the engine keeps its own slate artifact
OUTDIR = ROOT / ".tmp" / "audit"

STEP0_MODE = (os.environ.get("ORACLE_AUDIT_STEP0") or "shadow").strip().lower()
if STEP0_MODE not in ("off", "shadow", "on"):
    STEP0_MODE = "shadow"


def engine_artifact_path(date: str) -> Path:
    """The engine's shipped slate artifact — CROSS-REFERENCE ONLY (never input)."""
    return ROOT / ".tmp" / f"top39_final_{date}.json"

# --- tunables --------------------------------------------------------------
MAX_PICKS = 39
MAX_PER_FIXTURE = 2
MIN_MARKET_DEPTH = 60          # scraped markets quoted for the fixture
MIN_EDGE = 0.020               # model minus de-vigged market, in probability points
MIN_EV = 0.020                 # expected value per unit stake
MAX_DIVERGENCE = 0.15          # post-mortem G1
MIN_PROB = 0.55                # avoid coin-flips
MIN_SUPPORTS = 4               # independent raw-stat confirmations required
MIN_AGREEMENT = 0.55           # supports / applicable signals
MAX_PUSH = 0.10                # integer-line push exposure
MAX_ODDS = 6.00                # no lottery tickets
MIN_ODDS = 1.15


def _now_utc() -> datetime:
    """Analysis clock.

    `ORACLE_NOW_UTC` is the project-wide replay convention (same variable the
    runtime's pipeline reads): pinned, the audit re-runs a past slate and
    produces the same board it would have produced then, which is what makes a
    before/after comparison on ONE date possible at all. Unset (the production
    case) it is simply now.
    """
    pinned = (os.environ.get("ORACLE_NOW_UTC") or "").strip()
    if pinned:
        try:
            return datetime.fromisoformat(pinned.replace("Z", "+00:00"))
        except ValueError:
            print(f"warning: ORACLE_NOW_UTC={pinned!r} is not ISO-8601 — using now()",
                  file=sys.stderr)
    return datetime.now(timezone.utc)


def load_events(date: str | None) -> tuple[list[dict], dict]:
    data = json.loads(SIDECAR.read_text(encoding="utf-8"))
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


def analyze_fixture(ev: dict, now: datetime) -> dict | None:
    ko_raw = ev.get("kickoff_utc")
    try:
        ko = datetime.fromisoformat(str(ko_raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if ko <= now:
        return {"status": "SKIPPED_STARTED", "home": ev.get("home"), "away": ev.get("away")}

    markets = (ev.get("odds") or {}).get("allMarkets") or []
    if not markets:
        return {"status": "INSUFFICIENT_DATA", "home": ev.get("home"), "away": ev.get("away")}

    lams = estimate_lambdas(ev)
    grid = build_grid(lams)
    cm = corner_model(ev)
    cgrids = corner_grids(cm)
    cards = cards_model(ev)
    ctx = sg.context(ev)
    stab = stability(build_grid, lams)
    fields = _field_count(ev)
    teams = (str(ev.get("home") or ""), str(ev.get("away") or ""))

    res_ft = mk._result_of(grid.ft)
    o25 = mk.tot_ou(grid.ft, 2.5)[0]
    draw_p = res_ft[1]
    lam_ratio = max(lams["lh"], lams["la"]) / max(0.2, min(lams["lh"], lams["la"]))
    heavy_superior = lam_ratio >= 2.2

    candidates: list[dict] = []
    # Every PRICED selection (kept OR vetoed), in slim form. The Mispricing
    # Report is explicitly about the markets the board declines to ship, so
    # filtering to the gated pool first would delete the finding. Slim on
    # purpose — divergence.build aggregates groups and never re-publishes
    # candidates, so carrying signals here would only bloat the artifact.
    priced_rows: list[dict] = []
    vetoes = 0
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
        fair_list, overround = devig([odds_map[k] for k in keys])
        # [C8 2026-09-27] devig returns overround 0 when a leg is invalid (<=1),
        # which is the engine's own `undefined` case. Refuse to price the market
        # rather than divide a real model probability by a fair price that was
        # never derived — a fabricated 100pp "edge" is the worst possible output.
        if overround <= 0:
            continue
        fair = dict(zip(keys, fair_list))

        for desc in keys:
            p_win, push = priced[desc]
            odds = odds_map[desc]
            if push > MAX_PUSH:
                continue
            cond = p_win / max(1e-9, p_win + max(0.0, 1 - p_win - push)) if push > 0 else p_win
            f = fair[desc]
            edge = cond - f
            ev_ = ev_of(p_win, push, odds)
            family, sigs = signals_for(ev, ctx, lams, cm, cards, mid, spec, desc)
            supp = sum(1 for s in sigs if s["supports"] is True)
            appl = sum(1 for s in sigs if s["supports"] is not None)
            agree = (supp / appl) if appl else 0.0
            notes = _gate_notes(mid, desc, family, cond, f, edge, ev_, odds, supp, appl,
                                agree, heavy_superior, o25, draw_p)
            entry = {
                "eventId": ev.get("eventId"),
                "home": teams[0], "away": teams[1], "league": ev.get("league"),
                "kickoffUtc": ko_raw,
                "marketId": mid, "marketName": m.get("name") or m.get("desc"),
                "specifier": spec, "selection": desc, "family": family,
                "bookOdds": round(odds, 3),
                "modelProb": round(p_win, 4),
                "pPush": round(push, 4),
                "bookImplied": round(implied(odds), 4),
                "marketFair": round(f, 4),
                "edgePp": round(edge, 4),
                "ev": round(ev_, 4),
                "overround": round(overround, 4),
                "signalsSupported": supp,
                "signalsApplicable": appl,
                "signalAgreement": round(agree, 3),
                "signals": sigs,
                "gates": notes,
                "lambda": {"lh": round(lams["lh"], 3), "la": round(lams["la"], 3),
                           "total": round(lams["mu"], 3), "htShare": round(lams["ht_share"], 3)},
                "sources": sorted(lams["sources"].keys()),
                "scoreParts": {"A": round(min(1.0, cond / 0.85), 4), "B": round(lams["agreement"], 4),
                               "C": round(min(1.0, fields / 18), 4), "D": round(1 - min(1.0, stab / 0.12), 4),
                               "E": round(min(1.0, max(0.0, edge) / 0.08), 4),
                               "S": round(min(1.0, supp / 10), 4)},
                "meta": {"venueSplit": lams["venue_split_used"], "realXg": lams["has_real_xg"],
                         "stability": round(stab, 4), "fields": fields,
                         "modelO25": round(o25, 4), "heavySuperior": heavy_superior},
            }
            priced_rows.append({
                "eventId": ev.get("eventId"),
                "home": teams[0], "away": teams[1], "league": ev.get("league"),
                "kickoffUtc": ko_raw, "marketId": mid,
                "selection": desc, "family": family,
                "modelProb": round(p_win, 4), "marketFair": round(f, 4),
                "bookOdds": round(odds, 3), "vetoed": bool(notes),
            })
            if notes:
                vetoes += 1
            else:
                candidates.append(entry)

    return {"status": "ANALYZED", "home": teams[0], "away": teams[1], "league": ev.get("league"),
            "kickoffUtc": ko_raw, "markets": len(markets), "fields": fields,
            "lambda": {"lh": round(lams["lh"], 3), "la": round(lams["la"], 3)},
            "sources": sorted(lams["sources"].keys()), "stability": round(stab, 4),
            "candidates": candidates, "vetoes": vetoes, "priced": priced_rows}


def _gate_notes(mid, desc, family, cond, fair, edge, ev_, odds, supp, appl, agree,
                heavy_superior, o25, draw_p) -> list[str]:
    n: list[str] = []
    if odds < MIN_ODDS or odds > MAX_ODDS:
        n.append("odds outside tradable band")
    if edge < MIN_EDGE:
        n.append(f"edge {edge * 100:.1f}pp below {MIN_EDGE * 100:.0f}pp")
    if ev_ < MIN_EV:
        n.append(f"EV {ev_ * 100:.1f}% below {MIN_EV * 100:.0f}%")
    if cond < MIN_PROB:
        n.append(f"model prob {cond * 100:.1f}% below {MIN_PROB * 100:.0f}%")
    if abs(cond - fair) >= MAX_DIVERGENCE:
        n.append("G1 model-vs-market divergence >= 15pp")
    if supp < MIN_SUPPORTS:
        n.append(f"only {supp} corroborating granular signals")
    if appl and agree < MIN_AGREEMENT:
        n.append(f"signal agreement {agree * 100:.0f}% below {MIN_AGREEMENT * 100:.0f}%")
    up = family.upper()
    if any(up.startswith(b) for b in BANNED_FAMILIES):
        n.append("owner rule: Under-goals not recommended")
    if mid == "1" and cond <= 0.50:
        n.append("G2 1X2 needs model > 50%")
    if mid == "29" and up.endswith("YES") and heavy_superior:
        n.append("G3 BTTS Yes vetoed (heavy-superior profile)")
    if mid == "29" and up.endswith("NO") and o25 > 0.45:
        n.append("G4 BTTS No vetoed (model O2.5 > 45%)")
    if mid == "10" and "home or away" in desc.lower() and draw_p > 0.30:
        n.append("G5 DC 1-2 vetoed (draw > 30%)")
    if mid == "1" and desc.strip().lower() == "away" and odds > 2.5 and cond <= 0.40:
        n.append("G6 away win > 2.50 needs model > 40%")
    return n


W = {"A": 0.30, "B": 0.20, "C": 0.15, "D": 0.10, "E": 0.10, "S": 0.15}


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
    return round(score, 2)


def classify(score: float) -> str:
    if score >= 85:
        return "STRONGLY RECOMMENDED"
    if score >= 75:
        return "RECOMMENDED"
    if score >= 65:
        return "VIABLE"
    return "WATCH"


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
    if out.get("step0Census"):
        sc = out["step0Census"]
        eng = sc["engine"]
        L.append("")
        L.append(f"## STEP 0 — engine cross-reference (mode {sc['mode']})")
        L.append(f"- Verdicts across {sc['slotMapped'] + sc['slotUnmapped']} qualified candidates: "
                 f"{sc['verdicts']}")
        if sc["reasons"]:
            L.append(f"- Divergence reasons: {sc['reasons']}")
        L.append(f"- Slot-commensurable: {sc['slotMapped']} mapped · {sc['slotUnmapped']} unmapped "
                 f"(no engine registry family — reported, never counted as agreement)")
        L.append(f"- Engine artifact: available={eng['available']} · reason={eng['reason']} · "
                 f"analysisVersion={eng['analysisVersion']} · boardRows={eng['boardRows']} · "
                 f"vetoCensusTotal={eng['vetoCensusTotal']}")
        L.append("- The engine is quoted, never consumed: a divergence above is a FINDING, not a failure, "
                 "and an `unknown` verdict means there was nothing to compare against.")
    L.append("")
    L.append("| # | Kick-off (UTC) | Fixture | League | Market | Selection | Odds | Model % | "
             "De-vig % | Edge pp | EV % | Signals | Agree | Score | Class |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for i, c in enumerate(out["top39"], 1):
        L.append(
            f"| {i} | {c['kickoffUtc'][11:16]} | {c['home']} v {c['away']} | {c['league']} | "
            f"{c['marketName']} {c['specifier'] or ''} | **{c['selection']}** | {c['bookOdds']} | "
            f"{c['modelProb'] * 100:.1f}% | {c['marketFair'] * 100:.1f}% | +{c['edgePp'] * 100:.1f} | "
            f"{c['ev'] * 100:.1f}% | {c['signalsSupported']}/{c['signalsApplicable']} | "
            f"{c['signalAgreement'] * 100:.0f}% | {c['score']} | {c['classification']} |")
    L.append("")
    L.append("## Evidence detail")
    for i, c in enumerate(out["top39"], 1):
        L.append("")
        L.append(f"### {i}. {c['home']} v {c['away']} — {c['selection']} "
                 f"({c['marketName']} {c['specifier'] or ''} @ {c['bookOdds']})")
        L.append(f"- League {c['league']} · kick-off {c['kickoffUtc']} · eventId {c['eventId']} "
                 f"· market depth {c['marketDepth']} · data fields {c['meta']['fields']}")
        L.append(f"- Ensemble lambda: home {c['lambda']['lh']} / away {c['lambda']['la']} "
                 f"(total {c['lambda']['total']}, 1H share {c['lambda']['htShare']}) · "
                 f"stability {c['meta']['stability']} · de-vig overround {c['overround']}")
        L.append(f"- Sources: {', '.join(c['sources'])}")
        es = c.get("engineSlots") or {}
        if es.get("totalSlots"):
            L.append(f"- Engine tally slots: {es['metSlots']}/{es['totalSlots']} met "
                     f"(audit raw {es['rawSupported']}/{es['rawApplicable']} · "
                     f"unmapped {len(es['unmapped'])})")
        elif es:
            L.append("- Engine tally slots: n/a — no registry family for this selection "
                     f"(unmapped supporting signals: {len(es.get('unmapped') or [])})")
        s0 = c.get("step0")
        if s0:
            e = s0.get("engine") or {}
            tail = (f" · engine: {e.get('market')} @ {e.get('odds')} · tallyScore {e.get('tallyScore')} · "
                    f"{e.get('indicatorCount')} indicators · grade {e.get('grade')}" if e else "")
            L.append(f"- STEP 0: **{s0['verdict']}** "
                     f"({s0.get('reason') or 'engine seated the same selection'}){tail}")
        L.append(f"- Model {c['modelProb'] * 100:.2f}% vs de-vigged market {c['marketFair'] * 100:.2f}% "
                 f"(edge +{c['edgePp'] * 100:.2f}pp, EV {c['ev'] * 100:.2f}%, "
                 f"raw implied {c['bookImplied'] * 100:.2f}%)")
        L.append(f"- Confirming granular signals ({c['signalsSupported']}/{c['signalsApplicable']} agree):")
        for s in c["signals"]:
            if s["supports"] is True:
                L.append(f"    - {s['label']}: {s['value']}")
    if out.get("divergenceSummary"):
        ds = out["divergenceSummary"]
        mean_abs = ds["meanAbsEdgePp"]
        L.append("")
        L.append(f"## Mispricing Report — {ds['artifact']} (book-side, its own product)")
        if mean_abs is None:
            L.append(f"- Examined {ds['candidatesExamined']} priced selections across "
                     f"{ds['marketGroups']} market groups · no comparable de-vig quotes today")
        else:
            L.append(f"- Examined {ds['candidatesExamined']} priced selections across "
                     f"{ds['marketGroups']} market groups · blind spots {ds['blindSpotCount']} "
                     f"(strong {ds['strongBlindSpotCount']}) · mean |edge| {mean_abs:.2f}pp")
        L.append(f"- Bars: {ds['bars']}")
        L.append("- Divergence is evidence about the BOOK, never about the fixture: it does not enter "
                 "the tally and does not choose the seat.")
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


def _step0_census(pool: list[dict], ref: engine_ref.EngineRef) -> dict:
    """A11 governance panel — how the audit and the engine related today.

    `unknown` is not a soft failure to be buried: it means the engine artifact
    was missing or unreadable and the audit is reporting WITHOUT a
    cross-reference. Saying so here is what stops a reader from assuming the two
    sides agreed because no disagreement was printed.
    """
    counts: dict[str, int] = {}
    reasons: dict[str, int] = {}
    for c in pool:
        s = c.get("step0") or {}
        v = s.get("verdict") or "not-checked"
        counts[v] = counts.get(v, 0) + 1
        if s.get("reason"):
            reasons[s["reason"]] = reasons.get(s["reason"], 0) + 1
    mapped = sum(1 for c in pool if (c.get("engineSlots") or {}).get("registryFamily"))
    return {
        "mode": STEP0_MODE,
        "verdicts": counts,
        "reasons": reasons,
        "slotMapped": mapped,
        "slotUnmapped": len(pool) - mapped,
        "engine": ref.census(),
    }


def main(argv: list[str]) -> int:
    date = argv[1] if len(argv) > 1 else None
    now = _now_utc()
    events, meta = load_events(date)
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

    # candidates with score
    pool: list[dict] = []
    for r in results:
        for c in r["candidates"]:
            if r["markets"] < MIN_MARKET_DEPTH:
                continue
            c["score"] = score_candidate(c)
            c["classification"] = classify(c["score"])
            c["marketDepth"] = r["markets"]
            pool.append(c)
    pool.sort(key=lambda c: -c["score"])

    # ------------------------------------------------------------- step 0 (A11)
    # The engine is CROSS-REFERENCED, never consulted. Nothing below this block
    # reads `step0` or `engineSlots`, so the audit's seat cannot inherit the
    # engine's — that would end the independence which justifies the audit.
    ref = (engine_ref.EngineRef(None, None, "step0-off") if STEP0_MODE == "off"
           else engine_ref.EngineRef.load(engine_artifact_path(date)))
    for c in pool:
        # C9: the audit's corroboration count reduced to the ENGINE's slot
        # arithmetic, so "N of M" means the same thing on both sides. An
        # UNMAPPED family is reported as such, never silently counted.
        reg = slot_registry.registry_family(c.get("family"))
        c["engineSlots"] = dict(slot_registry.slot_ratio(c.get("signals") or [], reg or ""),
                                auditFamily=c.get("family"), registryFamily=reg)
        if STEP0_MODE != "off":
            c["step0"] = ref.cross_reference(c["home"], c["away"], c["selection"])

    step0_census = _step0_census(pool, ref) if STEP0_MODE != "off" else None

    selected: list[dict] = []
    per_fixture: dict[str, int] = {}
    for c in pool:
        if len(selected) >= MAX_PICKS:
            break
        key = c["eventId"]
        if per_fixture.get(key, 0) >= MAX_PER_FIXTURE:
            continue
        per_fixture[key] = per_fixture.get(key, 0) + 1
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
        },
        "qualifiedCandidates": len(pool),
        "top39": selected,
        "reserves": [c for c in pool if c not in selected][:15],
        "fixtureDigest": [
            {"home": r["home"], "away": r["away"], "league": r["league"],
             "kickoffUtc": r["kickoffUtc"], "markets": r["markets"], "fields": r["fields"],
             "lambda": r["lambda"], "sources": r["sources"], "stability": r["stability"],
             "candidates": len(r["candidates"]), "vetoes": r["vetoes"]}
            for r in results
        ],
    }
    if step0_census is not None:
        out["step0Census"] = step0_census

    # E5 — the Mispricing Report, built from EVERY priced selection (kept and
    # vetoed) and published as its own artifact, because "this book's 2nd-Half
    # Double Chance sits 20-57pp from a Poisson grid" outlives any single pick.
    # It has its own ranking key and never enters the tally or the seat.
    divergence_report = divergence.build(
        [row for r in results for row in r["priced"]],
        {"date": date, "generatedAt": out["generatedAt"]})
    out["divergenceSummary"] = {
        "candidatesExamined": divergence_report["candidatesExamined"],
        "marketGroups": divergence_report["marketGroups"],
        "blindSpotCount": divergence_report["blindSpotCount"],
        "strongBlindSpotCount": divergence_report["strongBlindSpotCount"],
        "meanAbsEdgePp": divergence_report["summary"]["meanAbsEdgePp"],
        "bars": divergence_report["bars"],
        "artifact": f"oracle-market-divergence-{date}.json",
    }

    OUTDIR.mkdir(parents=True, exist_ok=True)
    json_path = OUTDIR / f"oracle-audit-{date}.json"
    json_path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    md_path = OUTDIR / f"oracle-audit-{date}.md"
    md_path.write_text(render_markdown(out), encoding="utf-8")
    div_path = OUTDIR / f"oracle-market-divergence-{date}.json"
    div_path.write_text(json.dumps(divergence_report, indent=1), encoding="utf-8")
    # C3 — the named-reason diff: audit-vs-engine verdicts × reason codes plus
    # every disagree/unmapped row as a finding. Small by design: the full rows
    # stay in oracle-audit-{date}.json; this file answers "where do we differ
    # and why" at a glance.
    diff = {
        "date": date,
        "generatedAt": out["generatedAt"],
        "step0Mode": STEP0_MODE,
        "verdicts": (out.get("step0Census") or {}).get("verdicts", {}),
        "reasons": (out.get("step0Census") or {}).get("reasons", {}),
        "findings": [
            {
                "fixture": f"{c['home']} v {c['away']}",
                "selection": c["selection"],
                "market": c.get("marketName"),
                "auditScore": c.get("score"),
                "verdict": (c.get("step0") or {}).get("verdict"),
                "reason": (c.get("step0") or {}).get("reason"),
                "engine": (c.get("step0") or {}).get("engine"),
            }
            for c in pool
            if (c.get("step0") or {}).get("verdict") in ("disagree", "unknown")
            or not (c.get("engineSlots") or {}).get("registryFamily")
        ],
    }
    diff_path = OUTDIR / f"oracle-audit-{date}-diff.json"
    diff_path.write_text(json.dumps(diff, indent=1), encoding="utf-8")
    print(f"sidecar events: {meta['raw']}  analyzed: {len(results)}  statusMix: {statuses}")
    print(f"qualified candidates: {len(pool)}  selected: {len(selected)}")
    if step0_census is None:
        print("STEP 0 [off]: engine artifact not read")
    else:
        print(f"STEP 0 [{step0_census['mode']}]: {step0_census['verdicts']} · "
              f"slot-map {step0_census['slotMapped']} of {len(pool)} · "
              f"engine artifact available={step0_census['engine']['available']}"
              f" ({step0_census['engine']['reason']})")
    print(f"divergence: {divergence_report['candidatesExamined']} priced selections · "
          f"{divergence_report['blindSpotCount']} blind spots "
          f"({divergence_report['strongBlindSpotCount']} strong)")
    print(f"wrote {json_path}")
    print(f"wrote {md_path}")
    print(f"wrote {div_path}")
    print(f"wrote {diff_path} ({len(diff['findings'])} findings)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
