"""Per-league Dixon-Coles rho fitter (Phase 1.5) — OUTPUT ONLY.

Fits the per-league rho that `tools/oracle_engine/oracle_indep_model.py`
consumes from `RHO_BY_LEAGUE`, from ORACLE's OWN settled ledger
(`tools/oracle_audit/data/settlement_*.json`, row schema documented in
`tools/oracle_audit/settlement.py`'s header: date, fixture, league, market,
odds_publish, model_prob, devig_prob, ev, corr, result in {W,L,P,V,U},
profit, plus the `score` and `source` keys owner-graded ledgers carry).

HOW
  1. Group settled rows into DISTINCT fixtures (a fixture with three markets
     is one observation of the result, not three).
  2. Only fixtures whose full-time score is known contribute to the draw rate.
     A row is skipped, never guessed at, when the outcome is unknown: an
     unsettled/void row, or a score string carrying a half marker ("0-1 FH"
     is a first-half score — treating it as full-time would invent results).
  3. A league is ELIGIBLE only at >= MIN_FIXTURES_PER_LEAGUE known-outcome
     fixtures. Below that it is reported "insufficient" and NEVER emitted.
  4. The draw rate is converted to rho by inverting the model's own draw
     probability: bisect rho until the Dixon-Coles joint (oracle_indep_model's
     `dc_tau`, renormalised exactly as its `Grid` does) reproduces the observed
     draw rate. Same tau convention, same bracket as Engine A
     (`packages/engine/src/math/index.ts` estimateDynamicRho: lo=-0.3, hi=0.02;
     `packages/engine/src/goalsV3/lambda.ts` resolveRho). The lambdas are the
     league's own mean goals when scores permit, else the model's LEAGUE_MU/HFA
     prior (stamped as `lambdaSource` so a prior-based fit is never mistaken
     for an observed one).
  5. A draw rate no rho in [-0.3, 0.02] can reproduce (usually a lambda prior
     that does not match the league, or a data fault) is reported as
     "draws-above-achievable" / "draws-below-achievable" with the achievable
     range and is NOT emitted either.

THIS TOOL NEVER EDITS `oracle_indep_model.py`. It prints a report and writes a
JSON snippet; pasting that snippet into `RHO_BY_LEAGUE` is a deliberate,
owner-gated manual step (docs/PROMOTION_CHECKLIST.md §Accrual + rho fitting
SOP). Do not wire an auto-write: that table steers the 0-0/1-1 cells behind
Over 1.5 and Team-Over 0.5, and a wrong entry is a silent pricing bias.

Usage:
  python tools/fit_rho_byleague.py
  python tools/fit_rho_byleague.py --min-fixtures 100 --out .tmp/rho_fit.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.oracle_engine.oracle_indep_model import (  # noqa: E402
    HFA,
    LEAGUE_MU,
    RHO,
    dc_tau,
    poisson_pmf,
    rho_for_league,
)

# ---------------------------------------------------------------------------
# constants — every one traceable to an existing precedent
# ---------------------------------------------------------------------------
#: The n>=100 gate oracle_indep_model.py's RHO_BY_LEAGUE header already
#: documents. Below it, a per-league draw rate is noise, so nothing is emitted.
MIN_FIXTURES_PER_LEAGUE = 100
#: Engine A's bisection bracket (math/index.ts estimateDynamicRho lo/hi) —
#: the same bounds rho_for_league() clamps to.
RHO_LO = -0.3
RHO_HI = 0.02
#: Grid half-width for the draw probability. The model's Grid integrates
#: per-half Poisson out to HALF_MAX=8 (so 16 goals), but rho only moves the
#: (0,0)/(0,1)/(1,0)/(1,1) cells — a wider sum is numerically safer here and
#: cannot change which cells are corrected.
KMAX = 10

LEDGER_GLOB = "oracle_audit/data/settlement_*.json"
DEFAULT_OUT = ".tmp/oracle_engine/rho_by_league_fit.json"

#: A settled ledger row: the bet resolved. U (unsettled) and V (void) rows
#: prove nothing about the result and are excluded (same rule as
#: oracle_audit/settlement.py's `settled`, widened to include a push).
SETTLED_RESULTS = ("W", "L", "P", "D")
_UNSETTLED_RESULTS = ("U", "V")


# ---------------------------------------------------------------------------
# ledger reading
# ---------------------------------------------------------------------------
def ledger_paths(root: Path | None = None) -> list[Path]:
    base = root or ROOT
    return sorted((base / "tools").glob(LEDGER_GLOB))


def load_ledger_rows(paths: Iterable[Path]) -> list[dict]:
    """Read ledger rows from settlement files. Tolerates a missing or corrupt
    file (skipped, never fatal) and both shapes: a bare list, or {rows: [...]}."""
    rows: list[dict] = []
    for p in paths:
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items = data if isinstance(data, list) else (data.get("rows") if isinstance(data, dict) else [])
        rows.extend(r for r in items if isinstance(r, dict))
    return rows


# ---------------------------------------------------------------------------
# row → fixture observation
# ---------------------------------------------------------------------------
def _int_or_none(v: Any) -> int | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and float(v).is_integer():
        return int(v)
    if isinstance(v, str):
        s = v.strip()
        if s.isdigit():
            return int(s)
    return None


def is_settled(row: dict) -> bool:
    """True when the bet resolved. Unsettled (U) and void (V) rows are out."""
    res = str(row.get("result") or "").strip().upper()
    if res in _UNSETTLED_RESULTS or not res:
        return False
    return res in SETTLED_RESULTS


def league_key(row: dict) -> str | None:
    """Lowercased league label — the exact key form `rho_for_league()` looks
    up (`str(league or '').strip().lower()`), so an emitted snippet resolves."""
    label = str(row.get("league") or "").strip().lower()
    return label or None


def fixture_key(row: dict) -> str | None:
    """Identity of the MATCH, not the bet: date + fixture (or home+away)."""
    fixture = str(row.get("fixture") or "").strip().lower()
    if not fixture:
        home = str(row.get("home") or "").strip().lower()
        away = str(row.get("away") or "").strip().lower()
        fixture = f"{home} v {away}" if home and away else ""
    if not fixture:
        return None
    return f"{str(row.get('date') or '').strip()}|{fixture}"


def score_outcome(row: dict) -> tuple[int, int] | None:
    """Full-time (home, away) goals, or None when it is not knowable.

    Explicit goal fields win. A bare "H-A" `score` string is accepted; anything
    with extra tokens is NOT ("0-1 FH" is a half-time score — reading it as
    full-time would invent a result, which is the one thing this fitter must
    never do)."""
    for hk, ak in (("hg", "ag"), ("homeGoals", "awayGoals"), ("home_goals", "away_goals")):
        h, a = _int_or_none(row.get(hk)), _int_or_none(row.get(ak))
        if h is not None and a is not None and h >= 0 and a >= 0:
            return h, a
    raw = row.get("score")
    if not isinstance(raw, str):
        return None
    parts = raw.strip().split()
    if len(parts) != 1 or "-" not in parts[0]:
        return None
    hg, _, ag = parts[0].partition("-")
    h, a = _int_or_none(hg), _int_or_none(ag)
    if h is None or a is None or h < 0 or a < 0:
        return None
    return h, a


def draw_flag(row: dict) -> bool | None:
    """True=draw, False=decided, None=unknown (row excluded from the rate)."""
    score = score_outcome(row)
    if score is not None:
        return score[0] == score[1]
    res = str(row.get("result") or "").strip().upper()
    if res in ("D", "DRAW"):
        return True
    return None


# ---------------------------------------------------------------------------
# draw rate → rho (Dixon-Coles, same tau as the model, same bracket as Engine A)
# ---------------------------------------------------------------------------
def dc_draw_prob(lh: float, la: float, rho: float) -> float:
    """P(draw) from the model's joint, renormalised exactly as Grid does."""
    ph, pa = poisson_pmf(lh, KMAX), poisson_pmf(la, KMAX)
    total = draw = 0.0
    for i, pih in enumerate(ph):
        for j, pja in enumerate(pa):
            w = pih * pja * dc_tau(i, j, lh, la, rho)
            if w <= 0:
                continue
            total += w
            if i == j:
                draw += w
    return draw / total if total > 0 else 0.0


def draw_rate_range(lh: float, la: float) -> tuple[float, float]:
    """(rate at RHO_LO, rate at RHO_HI) — the achievable window for reporting."""
    return dc_draw_prob(lh, la, RHO_LO), dc_draw_prob(lh, la, RHO_HI)


def clamp_rho(x: float) -> float:
    return max(RHO_LO, min(RHO_HI, x))


def prior_lambdas() -> tuple[float, float]:
    """The model's own no-data λ prior: LEAGUE_MU total split by HFA."""
    lh = (LEAGUE_MU / 2.0) * HFA
    return lh, (LEAGUE_MU / 2.0) / HFA


def rho_from_draw_rate(
    p_draw: float, lh: float, la: float, tol: float = 1e-9
) -> tuple[float | None, str]:
    """Invert the model's draw probability for rho.

    Returns (rho, status): ("fitted", value) when the observed rate is inside
    the achievable draw-rate window, or (None, "draws-above-achievable" |
    "draws-below-achievable") when no permitted rho reproduces it — reported,
    never silently pinned to an end of the range.

    The status names describe the OBSERVATION, not the rho bound that failed to
    explain it, because negative rho BUYS draws: the rho floor produces the
    HIGHEST achievable draw rate and the rho ceiling the lowest, so naming them
    "low"/"high" read exactly backwards (an earlier draft of this function said
    "outside-bracket-low" for too MANY draws, which is the opposite of what a
    reader would infer)."""
    # rate_at_floor is the MAXIMUM achievable draw rate; rate_at_ceiling the minimum.
    rate_at_floor = dc_draw_prob(lh, la, RHO_LO)
    rate_at_ceiling = dc_draw_prob(lh, la, RHO_HI)
    if p_draw >= rate_at_floor:
        return None, "draws-above-achievable"
    if p_draw <= rate_at_ceiling:
        return None, "draws-below-achievable"
    a, b = RHO_LO, RHO_HI
    for _ in range(80):
        mid = (a + b) / 2.0
        if dc_draw_prob(lh, la, mid) > p_draw:  # decreasing in rho ⇒ move up
            a = mid
        else:
            b = mid
        if b - a <= tol:
            break
    return clamp_rho((a + b) / 2.0), "fitted"


# ---------------------------------------------------------------------------
# fit
# ---------------------------------------------------------------------------
def _blank_league(key: str, label: str) -> dict:
    return {
        "league": key,
        "label": label,
        "n": 0,
        "draws": 0,
        "scorelines": 0,
        "homeGoals": 0,
        "awayGoals": 0,
    }


def league_observations(rows: Iterable[dict]) -> dict[str, dict]:
    """Per-league distinct-fixture census over settled, known-outcome rows.

    One fixture is one observation no matter how many markets it carried —
    counting three DNB/Over picks on the same 1-1 as three draws would inflate
    every league's rate."""
    leagues: dict[str, dict] = {}
    seen: dict[str, set[str]] = {}
    for row in rows:
        if not is_settled(row):
            continue
        key = league_key(row)
        if key is None:
            continue
        is_draw = draw_flag(row)
        if is_draw is None:
            continue
        fk = fixture_key(row)
        if fk is None:
            continue
        bucket = leagues.setdefault(key, _blank_league(key, str(row.get("league") or key).strip()))
        seen.setdefault(key, set())
        if fk in seen[key]:
            continue
        seen[key].add(fk)
        bucket["n"] += 1
        bucket["draws"] += 1 if is_draw else 0
        score = score_outcome(row)
        if score is not None:
            bucket["scorelines"] += 1
            bucket["homeGoals"] += score[0]
            bucket["awayGoals"] += score[1]
    return leagues


def fit_rho_by_league(
    rows: Iterable[dict], min_fixtures: int = MIN_FIXTURES_PER_LEAGUE
) -> dict:
    """Full report + the pasteable table. The table contains ONLY leagues that
    cleared the n gate AND whose draw rate a permitted rho can reproduce."""
    rows = list(rows)
    leagues = league_observations(rows)
    entries: list[dict] = []
    table: dict[str, float] = {}
    for key in sorted(leagues):
        b = leagues[key]
        n = int(b["n"])
        entry: dict[str, Any] = {
            "league": key,
            "label": b["label"],
            "n": n,
            "draws": b["draws"],
            "drawRate": round(b["draws"] / n, 4) if n else None,
            "minFixtures": min_fixtures,
        }
        if n < min_fixtures:
            entry.update({"status": "insufficient", "rho": None,
                          "reason": f"n={n} < {min_fixtures} settled fixtures"})
            entries.append(entry)
            continue
        if b["scorelines"] >= min_fixtures:
            lh = b["homeGoals"] / b["scorelines"]
            la = b["awayGoals"] / b["scorelines"]
            entry["lambdaSource"] = "observed"
        else:
            lh, la = prior_lambdas()
            entry["lambdaSource"] = "prior"
        entry["lh"] = round(lh, 4)
        entry["la"] = round(la, 4)
        lo_rate, hi_rate = draw_rate_range(lh, la)
        entry["achievableDrawRate"] = [round(lo_rate, 4), round(hi_rate, 4)]
        rho, status = rho_from_draw_rate(float(entry["drawRate"]), lh, la)
        entry["status"] = status
        if rho is None:
            entry["rho"] = None
            entry["reason"] = (
                f"observed draw rate {entry['drawRate']:.4f} outside the "
                f"[{lo_rate:.4f}, {hi_rate:.4f}] the model reaches on "
                f"[{RHO_LO}, {RHO_HI}] at lh/la={lh:.2f}/{la:.2f} - no rho fits; "
                f"check the lambda prior or the ledger before fitting anything"
            )
        else:
            entry["rho"] = round(rho, 4)
            entry["reason"] = f"draw rate {entry['drawRate']:.4f} reproduced at rho={rho:.4f}"
            table[key] = entry["rho"]
        entries.append(entry)
    return {
        "tool": "tools/fit_rho_byleague.py",
        "readOnly": True,
        "note": (
            "OUTPUT ONLY — this file never edits oracle_indep_model.py. Paste "
            "snippet.rhoByLeaguePaste into RHO_BY_LEAGUE by hand, keeping the "
            "table empty for every league listed as insufficient."
        ),
        "gates": {
            "minFixtures": min_fixtures,
            "rhoClamp": [RHO_LO, RHO_HI],
            "engineDefaultRho": RHO,
            "clampPrecedent": (
                "packages/engine/src/math/index.ts estimateDynamicRho lo/hi + "
                "oracle_indep_model.rho_for_league; keys are lowercased because "
                "rho_for_league lowercases its lookup"
            ),
        },
        "totals": {
            "rows": len(rows),
            "settledRows": sum(1 for r in rows if is_settled(r)),
            "knownOutcomeFixtures": sum(int(b["n"]) for b in leagues.values()),
            "leagues": len(leagues),
            "qualified": len(table),
        },
        "leagues": entries,
        "rhoByLeague": table,
    }


# ---------------------------------------------------------------------------
# report / snippet output
# ---------------------------------------------------------------------------
def render_snippet(report: dict) -> str:
    """The exact text to paste into `RHO_BY_LEAGUE` (a dict literal)."""
    table = report.get("rhoByLeague") or {}
    gate = report["gates"]["minFixtures"]
    if not table:
        return f"RHO_BY_LEAGUE = {{}}  # unchanged - 0 leagues cleared the n>={gate} gate"
    lines = ["RHO_BY_LEAGUE = {"]
    for k in sorted(table):
        lines.append(f'    "{k}": {table[k]},')
    lines.append("}")
    return "\n".join(lines)


def render_report(report: dict) -> str:
    """Plain ASCII on purpose: this is console output on a Windows worker."""
    g = report["gates"]
    t = report["totals"]
    out = [
        "# Per-league rho fit (Phase 1.5) - OUTPUT ONLY",
        "",
        f"- Ledger rows read: {t['rows']} ({t['settledRows']} settled) -> "
        f"{t['knownOutcomeFixtures']} distinct known-outcome fixtures across "
        f"{t['leagues']} league(s)",
        f"- Gate: n >= {g['minFixtures']} settled fixtures per league; rho clamp "
        f"[{g['rhoClamp'][0]}, {g['rhoClamp'][1]}]; engine default {g['engineDefaultRho']}",
        "",
        "| league | n | draws | draw rate | lh/la | lam source | status | rho |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for e in report["leagues"]:
        out.append(
            f"| {e['label']} | {e['n']} | {e['draws']} | "
            f"{e['drawRate'] if e['drawRate'] is not None else '-'} | "
            f"{e.get('lh', '-')}/{e.get('la', '-')} | {e.get('lambdaSource', '-')} | "
            f"{e['status']} | {e['rho'] if e['rho'] is not None else '-'} |"
        )
    notes = [e for e in report["leagues"] if e["status"] != "fitted"]
    if notes:
        out += ["", "## Why each league is not emitted", ""]
        out += [f"- {e['label']}: {e.get('reason', e['status'])}" for e in notes]
    out += [
        "",
        f"Qualified: {t['qualified']} league(s).",
        "",
        "## Paste into tools/oracle_engine/oracle_indep_model.py RHO_BY_LEAGUE",
        "```python",
        render_snippet(report),
        "```",
        "",
        "This tool did NOT edit the engine. Verify the pasted keys resolve: "
        "`rho_for_league(key)` must return the value above.",
    ]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fit per-league Dixon-Coles rho (output only).")
    ap.add_argument("--min-fixtures", type=int, default=MIN_FIXTURES_PER_LEAGUE,
                    help=f"per-league settled-fixture gate (default {MIN_FIXTURES_PER_LEAGUE})")
    ap.add_argument("--out", default=DEFAULT_OUT, help="where to write the JSON snippet")
    ap.add_argument("--root", default=str(ROOT), help="repo root (ledger lookup)")
    args = ap.parse_args(argv)

    root = Path(args.root)
    paths = ledger_paths(root)
    rows = load_ledger_rows(paths)
    report = fit_rho_by_league(rows, min_fixtures=max(0, int(args.min_fixtures)))
    report["sources"] = [str(p.relative_to(root)) if p.is_relative_to(root) else str(p) for p in paths]
    report["snippet"] = render_snippet(report)
    # Self-check that the emitted KEYS are the form rho_for_league() looks up.
    # Before the owner pastes, every key resolves to the default fallback
    # (RHO_BY_LEAGUE is empty by design); after pasting, each must return its
    # fitted value. A key that resolves to RHO here while the snippet claims
    # otherwise means the casing/normalisation drifted - do not paste.
    report["keyResolvesToNow"] = {k: round(rho_for_league(k), 6) for k in report["rhoByLeague"]}
    print(render_report(report))
    if report["totals"]["qualified"] == 0:
        print(
            f"[fit-rho] 0 leagues cleared n>={report['gates']['minFixtures']} - "
            f"RHO_BY_LEAGUE stays EMPTY and rho_for_league falls back to "
            f"{RHO}. No values fabricated."
        )
    out = Path(args.out)
    if not out.is_absolute():
        out = root / out
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"[fit-rho] snippet written -> {out}")
    except OSError as err:
        print(f"[fit-rho] snippet write failed (report above stands): {err}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())