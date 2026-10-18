"""Daily single-bet staking plan.

Plain English: the 5 accumulator slips are long shots at market prices (the 39-acca wins about
1 time in trillions). The real value is in the single STRONG picks. This tool turns a day's
`method_<date>.json` into a list of small stakes, one per STRONG single, and writes it to
`.tmp/staking/stakes_<date>.json` for the report.

MODES
-----
flat (default, and the only mode until calibration is proven)
    stake = `staking.flat_pct` (0.5%) of bankroll on every STRONG single whose pick-gate EV
    (`ev_pick`, §23.10 D3 / §23.11 D1; `ev_gate` on older method files) is at least
    `gates.ev_min`. SUPPORTED picks get 0.

kelly (auto-enabled by `kelly_status`, never by a flag alone)
    stake = `kelly_fraction` (0.25) x f*, with f* = (c*o - 1) / (o - 1), capped at
    `kelly_cap_pct` (1%) per pick. A stake below `min_stake_pct` (0.1%) is dropped.
    `c` is the Benter gate probability (spec section 16.6) conditional on no push, `o` the
    booked odds. Push-aware: with win chance w = c(1-Q), loss chance l = (1-Q)(1-c) and a
    returned stake on a push (Q), maximising w ln(1 + f(o-1)) + l ln(1-f) gives
    f = (w(o-1) - l) / ((o-1)(w+l)) = (c*o - 1)/(o - 1). The push cancels out, so the
    conditional `c` is the right input. The expected value of a stake is stake x ev_gate,
    where ev_gate = c(1-Q)o + Q - 1 already counts the push.
    Enabled ONLY when contract/method_state.json has a Benter fit with n >= benter.outcomes_min_n
    AND the learning panel (`tools/settlement/panel.py`) shows Brier skill > 0 over >= 300
    settled picks in .tmp/learning/outcomes.jsonl. Otherwise: flat.

BOTH MODES
----------
* Picks are taken best-rank first (`pick.rank.position`).
* Correlation guard: at most `same_league_full_max` (3) full-size stakes per league per day;
  later ones in the same league get `same_league_extra_factor` (0.5) of the stake.
* Daily cap: total stake at most `max_daily_pct` (8%) of bankroll. The first stake that would
  break the cap stops the list (so the best-ranked picks are staked, the rest are listed as
  skipped). Set the param to 1.0 to switch the cap off.

WP1 (METHOD_VERSION 2026-10-13.1)
---------------------------------
No stake logic changes: the `ev_gate >= ev_min` (§19.8) test applies to every STRONG single
whatever its market, including the new WP1 markets (Total Over 0.5 `ou_o05`, 1st Half Over 0.5
`fh_o05`, Under 3.5 `ou_u35`, Under 4.5 `ou_u45`). Stake and skipped records carry the pick's
`market_id` so the new markets are visible downstream.

2026-10-16.1 (§23.11 D1)
------------------------
The staking test and the Kelly probability follow the pick gate: `ev_pick` (EV on
`p_vote` while `benter.ev_gate_source` = `auto` is unfitted/unapproved, `c` once the approved
fit is live) replaced the calibrated-on-`p_val` `ev_gate`, and Kelly runs on `p_gate` (falling
back to `c`). Both the old values are still emitted (`ev_gate_calibrated`) for traceability.

Usage:
    python -m tools.staking.plan --method .tmp/oracle_engine/method_2026-10-11.json \
        --out .tmp/staking/stakes_2026-10-11.json [--bankroll 100] [--mode auto|flat]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.settlement import panel  # noqa: E402  (stdlib-only module)

PARAMS_PATH = ROOT / "contract" / "method_params.json"
STATE_PATH = ROOT / "contract" / "method_state.json"
OUTCOMES_PATH = ROOT / ".tmp" / "learning" / "outcomes.jsonl"

PLAN_VERSION = "staking-1"

#: Used only when contract/method_params.json has no `staking` group (old checkout).
DEFAULTS: dict[str, Any] = {
    "default_bankroll": 100,
    "flat_pct": 0.005,
    "kelly_fraction": 0.25,
    "kelly_cap_pct": 0.01,
    "max_daily_pct": 0.08,
    "min_stake_pct": 0.001,
    "same_league_full_max": 3,
    "same_league_extra_factor": 0.5,
    "kelly_min_settled_picks": 300,
    "kelly_min_brier_skill": 0.0,
}


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _load_json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_params(path: Path = PARAMS_PATH) -> dict:
    """`{staking: {...}, ev_min, benter_min_n}` with defaults filled in."""
    doc = _load_json(path)
    doc = doc if isinstance(doc, dict) else {}
    st = dict(DEFAULTS)
    raw = doc.get("staking")
    if isinstance(raw, dict):
        st.update({k: v for k, v in raw.items() if not k.startswith("_")})
    gates = doc.get("gates") if isinstance(doc.get("gates"), dict) else {}
    benter = doc.get("benter") if isinstance(doc.get("benter"), dict) else {}
    return {
        "staking": st,
        "ev_min": _num(gates.get("ev_min")) if _num(gates.get("ev_min")) is not None else 0.0,
        "benter_min_n": int(_num(benter.get("outcomes_min_n")) or 1500),
        "method_version": doc.get("METHOD_VERSION"),
    }


# ── Kelly ────────────────────────────────────────────────────────────────────

def kelly_full(c: Optional[float], odds: Optional[float]) -> float:
    """Full-Kelly fraction f* = max(0, (c*o - 1)/(o - 1)); 0 for unusable input.

    `c` is the conditional (no-push) win probability, so a pushed stake needs no extra term
    (see the module docstring)."""
    if c is None or odds is None or odds <= 1.0 or not (0.0 < c < 1.0):
        return 0.0
    return max(0.0, (c * odds - 1.0) / (odds - 1.0))


def read_outcomes(path: Path = OUTCOMES_PATH) -> list[dict]:
    rows: list[dict] = []
    try:
        with Path(path).open(encoding="utf-8") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue
                try:
                    d = json.loads(s)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    rows.append(d)
    except OSError:
        return []
    return rows


def pick_panel(rows: list[dict]) -> dict:
    """Learning-panel block (Brier skill vs the de-vigged market) over SETTLED PICKS only.

    A settled pick = an outcomes row with `is_pick` true and outcome exactly 1 or 0 (pushes
    and half results carry no 0/1 outcome and are left out, as in `panel.py`)."""
    letter = {1: "W", 0: "L"}
    led = []
    for r in rows:
        o = r.get("outcome")
        if not r.get("is_pick") or isinstance(o, bool) or o not in (1, 0):
            continue
        led.append({"date": r.get("date"), "result": letter[o], "p": r.get("p"), "fair": r.get("fair")})
    return panel.calibration_block(led)


def kelly_status(state: Optional[dict], outcome_rows: list[dict], params: dict) -> dict:
    """Is Kelly staking proven? Returns `{enabled, reasons, benter_n, benter_min_n,
    settled_picks, brier_skill, min_picks}`; `reasons` lists every unmet condition."""
    st = params["staking"]
    min_n = int(params["benter_min_n"])
    min_picks = int(st["kelly_min_settled_picks"])
    min_skill = float(st["kelly_min_brier_skill"])
    benter = (state or {}).get("benter") if isinstance(state, dict) else None
    b_n = int(_num((benter or {}).get("n")) or 0) if isinstance(benter, dict) else 0
    cal = pick_panel(outcome_rows)
    skill = cal.get("brier_skill")
    n_pick = int(cal.get("n") or 0)
    reasons = []
    if not isinstance(benter, dict):
        reasons.append("no Benter fit in contract/method_state.json")
    elif b_n < min_n:
        reasons.append(f"Benter fit has n={b_n}, needs {min_n}")
    if n_pick < min_picks:
        reasons.append(f"only {n_pick} settled picks, needs {min_picks}")
    if skill is None:
        reasons.append("no Brier skill yet")
    elif not skill > min_skill:
        reasons.append(f"Brier skill {skill:+.3f} is not above {min_skill:g}")
    return {
        "enabled": not reasons,
        "reasons": reasons,
        "benter_n": b_n,
        "benter_min_n": min_n,
        "settled_picks": n_pick,
        "min_picks": min_picks,
        "brier_skill": skill,
    }


# ── plan ─────────────────────────────────────────────────────────────────────

def strong_singles(method: dict) -> list[dict]:
    """Picks of status PICK in rank order (best first), each as `{rec, pick}`."""
    out = []
    for i, rec in enumerate(r for r in (method.get("records") or []) if isinstance(r, dict)):
        pk = rec.get("pick")
        if rec.get("status") != "PICK" or not isinstance(pk, dict):
            continue
        pos = _num((pk.get("rank") or {}).get("position")) if isinstance(pk.get("rank"), dict) else None
        out.append((pos if pos is not None else 1e12, i, rec, pk))
    out.sort(key=lambda t: (t[0], t[1]))
    return [{"rec": rec, "pick": pk} for _, _, rec, pk in out]


def _odds_of(pk: dict) -> Optional[float]:
    ba = pk.get("book_as") if isinstance(pk.get("book_as"), dict) else {}
    o = _num(ba.get("odds"))
    return o if o is not None else _num(pk.get("odds"))


def _r(x: Optional[float], nd: int) -> Optional[float]:
    return None if x is None else round(x, nd)


def build_plan(
    method: dict,
    params: dict,
    bankroll: float,
    *,
    date: Optional[str] = None,
    state: Optional[dict] = None,
    outcome_rows: Optional[list[dict]] = None,
    mode: str = "auto",
) -> dict:
    """The staking plan for one day. Pure: no I/O.

    `mode` is "auto" (Kelly only when `kelly_status` says proven, else flat) or "flat"."""
    st = params["staking"]
    ev_min = params["ev_min"]
    ks = kelly_status(state, outcome_rows or [], params)
    use_kelly = mode != "flat" and ks["enabled"]
    flat_pct = float(st["flat_pct"])
    k_frac, k_cap = float(st["kelly_fraction"]), float(st["kelly_cap_pct"])
    min_pct, day_cap = float(st["min_stake_pct"]), float(st["max_daily_pct"])
    full_max, extra_f = int(st["same_league_full_max"]), float(st["same_league_extra_factor"])

    stakes: list[dict] = []
    skipped: list[dict] = []
    league_n: dict[str, int] = {}
    total_pct = 0.0
    uncapped_pct = 0.0
    capped = False

    def skip(rec: dict, pk: dict, reason: str) -> None:
        skipped.append({
            "eventId": rec.get("eventId"), "home": rec.get("home"), "away": rec.get("away"),
            "league": rec.get("league"), "tier": pk.get("tier"), "market_id": pk.get("market_id"),
            "type_key": pk.get("type_key"), "reason": reason,
        })

    for item in strong_singles(method):
        rec, pk = item["rec"], item["pick"]
        tier = pk.get("tier")
        if tier != "STRONG":
            skip(rec, pk, "NOT_STRONG")          # SUPPORTED (and anything else) = 0
            continue
        odds = _odds_of(pk)
        # §23.11 (D1, 2026-10-16.1): the staking test reads the pick-gate EV
        # (`ev_pick`, §23.10 D3), falling back to the calibrated `ev_gate` for
        # older method files. The Kelly probability is `p_gate` (the probability
        # the gate used) when present, else the calibrated `c`.
        evg, c = _num(pk.get("ev_gate")), _num(pk.get("c"))
        if pk.get("ev_pick") is not None:
            evg = _num(pk.get("ev_pick"))
        p_k = _num(pk.get("p_gate")) if pk.get("p_gate") is not None else c
        if odds is None or odds <= 1.0:
            skip(rec, pk, "NO_ODDS")
            continue
        if evg is None:
            skip(rec, pk, "NO_EV_GATE")
            continue
        if evg < ev_min:
            skip(rec, pk, "EV_GATE_NEGATIVE")
            continue
        f_full = kelly_full(p_k, odds)
        if use_kelly:
            if p_k is None:
                skip(rec, pk, "NO_C")
                continue
            base = min(k_frac * f_full, k_cap)
        else:
            base = flat_pct
        lg = str(rec.get("leagueId") or rec.get("league") or "?")
        n_before = league_n.get(lg, 0)
        factor = 1.0 if n_before < full_max else extra_f
        pct = base * factor
        if pct < min_pct - 1e-12:
            skip(rec, pk, "BELOW_MIN_STAKE")
            continue
        league_n[lg] = n_before + 1          # a qualifying pick counts toward its league even if the cap cuts it
        uncapped_pct += pct
        if capped or total_pct + pct > day_cap + 1e-12:
            capped = True
            skip(rec, pk, "DAILY_CAP")
            continue
        total_pct += pct
        q = _num(pk.get("push"))
        stakes.append({
            "eventId": rec.get("eventId"),
            "home": rec.get("home"),
            "away": rec.get("away"),
            "league": rec.get("league"),
            "kickoff_utc": rec.get("kickoff_utc"),
            "rank": (pk.get("rank") or {}).get("position") if isinstance(pk.get("rank"), dict) else None,
            "tier": tier,
            "market": pk.get("cat"),
            "side": pk.get("side"),
            "market_id": pk.get("market_id"),
            "type_key": pk.get("type_key"),
            "odds": odds,
            "p": _r(_num(pk.get("p")), 6),
            "p_gate": _r(_num(pk.get("p_gate")), 6),
            "fair": _r(_num(pk.get("fair")), 6),
            "c": _r(c, 6),
            "push": _r(q, 6),
            "ev_gate": _r(evg, 6),
            "ev_gate_source": pk.get("ev_gate_source"),
            "ev_gate_calibrated": _r(_num(pk.get("ev_gate")), 6),
            "kelly_full": _r(f_full, 6),
            "factor": factor,
            "factor_reason": None if factor == 1.0 else "SAME_LEAGUE_EXTRA",
            "stake_pct": _r(pct, 6),
            "stake_units": _r(pct * bankroll, 4),
            "expected_value_units": _r(pct * bankroll * evg, 4),
        })

    total_units = sum(s["stake_units"] for s in stakes)
    n_cap = sum(1 for s in skipped if s["reason"] == "DAILY_CAP")
    return {
        "plan_version": PLAN_VERSION,
        "date": date,
        "method_version": method.get("METHOD_VERSION"),
        "mode": "kelly" if use_kelly else "flat",
        "mode_requested": mode,
        "kelly": ks,
        "bankroll": bankroll,
        "params": {k: st[k] for k in DEFAULTS if k in st},
        "stakes": stakes,
        "skipped": skipped,
        "totals": {
            "n_stakes": len(stakes),
            "n_full_size": sum(1 for s in stakes if s["factor"] == 1.0),
            "n_halved": sum(1 for s in stakes if s["factor"] != 1.0),
            "n_skipped": len(skipped),
            "n_skipped_daily_cap": n_cap,
            "total_stake_units": _r(total_units, 4),
            "total_stake_pct": _r(total_pct, 6),
            "uncapped_stake_units": _r(uncapped_pct * bankroll, 4),
            "expected_value_units": _r(sum(s["expected_value_units"] for s in stakes), 4),
            "max_daily_pct": day_cap,
        },
    }


def summary_text(plan: dict) -> str:
    """Short plain-English summary (the CLI prints it)."""
    t, k = plan["totals"], plan["kelly"]
    lines = [
        f"Staking plan {plan.get('date') or ''} - mode {plan['mode']} - bankroll {plan['bankroll']:g} units",
        f"{t['n_stakes']} singles staked ({t['n_full_size']} full size, {t['n_halved']} halved for the same league), "
        f"{t['total_stake_units']:g} units in all = {100 * (t['total_stake_pct'] or 0):.2f}% of bankroll "
        f"(daily cap {100 * t['max_daily_pct']:.0f}%).",
        f"Expected profit if the gate probability is right: {t['expected_value_units']:+.3f} units.",
    ]
    if t["n_skipped_daily_cap"]:
        lines.append(
            f"{t['n_skipped_daily_cap']} more qualifying picks were left out by the daily cap "
            f"(they would have added up to {t['uncapped_stake_units']:g} units)."
        )
    if plan["mode"] == "flat":
        why = "; ".join(k["reasons"]) or "flat requested"
        lines.append(f"Flat stakes because Kelly is not proven yet: {why}.")
    for s in plan["stakes"][:10]:
        lines.append(
            f"  #{s['rank']} {s['home']} v {s['away']} | {s['type_key']} @ {s['odds']:g} | "
            f"{s['stake_units']:g}u | EV {s['expected_value_units']:+.3f}u"
        )
    if len(plan["stakes"]) > 10:
        lines.append(f"  ... and {len(plan['stakes']) - 10} more in the JSON file.")
    return "\n".join(lines)


def _date_of(method_path: Path, method: dict) -> Optional[str]:
    m = re.search(r"(\d{4}-\d{2}-\d{2})", method_path.name)
    if m:
        return m.group(1)
    now = str(method.get("NOW") or "")
    return now[:10] if re.match(r"\d{4}-\d{2}-\d{2}", now) else None


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Daily single-bet staking plan.")
    ap.add_argument("--method", required=True, help="method_<date>.json from the engine")
    ap.add_argument("--out", help="output path (default .tmp/staking/stakes_<date>.json)")
    ap.add_argument("--date", help="override the date (default: from the method file name)")
    ap.add_argument("--bankroll", type=float, help="units (default: env ORACLE_BANKROLL, else params)")
    ap.add_argument("--mode", choices=("auto", "flat"), default="auto",
                    help="auto = Kelly only when proven, else flat (default); flat = always flat")
    ap.add_argument("--params", default=str(PARAMS_PATH))
    ap.add_argument("--state", default=str(STATE_PATH))
    ap.add_argument("--outcomes", default=str(OUTCOMES_PATH))
    args = ap.parse_args(argv)

    mpath = Path(args.method)
    method = _load_json(mpath)
    if not isinstance(method, dict):
        print(f"[staking] cannot read method file {mpath}", file=sys.stderr)
        return 2
    params = load_params(Path(args.params))
    bankroll = args.bankroll
    if bankroll is None:
        env = _num(os.environ.get("ORACLE_BANKROLL"))
        bankroll = env if env is not None and env > 0 else float(params["staking"]["default_bankroll"])
    if bankroll <= 0:
        print("[staking] bankroll must be above 0", file=sys.stderr)
        return 2
    date = args.date or _date_of(mpath, method)
    state = _load_json(Path(args.state))
    plan = build_plan(
        method, params, bankroll, date=date,
        state=state if isinstance(state, dict) else None,
        outcome_rows=read_outcomes(Path(args.outcomes)), mode=args.mode,
    )
    out = Path(args.out) if args.out else ROOT / ".tmp" / "staking" / f"stakes_{date}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    print(summary_text(plan))
    print(f"[staking] wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
