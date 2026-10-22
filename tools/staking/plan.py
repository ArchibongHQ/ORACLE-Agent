"""Daily single-bet staking plan.

Plain English: the 5 accumulator slips are long shots at market prices (the 39-acca wins about
1 time in trillions). The real value is in the single STRONG picks. This tool turns a day's
`method_<date>.json` into a list of stakes, one per STRONG single, and writes it to
`.tmp/staking/stakes_<date>.json` for the report.

MONEY (owner ruling 2026-10-22, WP-5)
-------------------------------------
Every STRONG single whose pick-gate EV (`ev_pick`, §23.10 D3 / §23.11 D1; `ev_gate` on older
method files) is at least `gates.ev_min` receives a FLAT `staking.flat_naira` (N1,000).
SUPPORTED picks get 0.

There are no units and no percent of a balance. The 100-unit balance is deleted, and with it
`default_bankroll`, `flat_pct`, `min_stake_pct`, `max_daily_pct` and the whole Kelly block.
Reason: 1 unit was DEFINED as 1 percent of 100 units, so "0.50 units" and "0.50%" were the
same number printed twice; and the Kelly auto-enable gate never fired (it needed a Benter fit
with n >= 1500 plus 300 settled picks with positive Brier skill).

GUARDRAILS (both are counts, not money caps; owner decision D4 = A)
------------------------------------------------------------------
* Picks are taken best-rank first (`pick.rank.position`).
* Correlation guard: at most `same_league_full_max` (3) full-size stakes per league per day;
  a later pick in the same league gets `same_league_extra_naira` (N500) instead of N1,000.
* Daily cap: at most `max_daily_stakes` (16) stakes per day. The first pick that would exceed
  the count stops the list: the best-ranked picks are staked and the rest are listed as
  skipped with reason `DAILY_CAP`.

OUTPUT KEYS (pinned by test_plan.py; do not add a `_pct` or `_units` key)
------------------------------------------------------------------------
Per row: `stake_naira`, `expected_gain_naira` = stake_naira x ev_pick.
Totals: `n_staked`, `n_full_size`, `n_halved`, `n_skipped`, `n_skipped_daily_cap`,
`total_stake_naira`, `uncapped_stake_naira`, `expected_gain_naira`, `max_daily_stakes`.
`expected_gain_naira` is summed from the unrounded per-row products, then rounded once.

WP1 (METHOD_VERSION 2026-10-13.1)
---------------------------------
No stake logic changes: the `ev_gate >= ev_min` (§19.8) test applies to every STRONG single
whatever its market, including the new WP1 markets (Total Over 0.5 `ou_o05`, 1st Half Over 0.5
`fh_o05`, Under 3.5 `ou_u35`, Under 4.5 `ou_u45`). Stake and skipped records carry the pick's
`market_id` so the new markets are visible downstream.

2026-10-16.1 (§23.11 D1)
------------------------
The staking test follows the pick gate: `ev_pick` (EV on `p_vote` while
`benter.ev_gate_source` = `auto` is unfitted/unapproved, `c` once the approved fit is live)
replaced the calibrated-on-`p_val` `ev_gate`. Both values are still emitted
(`ev_gate_calibrated` for traceability).

Usage:
    python -m tools.staking.plan --method .tmp/oracle_engine/method_2026-10-11.json \
        --out .tmp/staking/stakes_2026-10-11.json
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

PARAMS_PATH = ROOT / "contract" / "method_params.json"

#: 2026-10-22 (WP-5): schema 2 = naira only. `staking-1` was units + percent of a balance.
PLAN_VERSION = "staking-2"

#: Used only when contract/method_params.json has no `staking` group (old checkout).
#: 2026-10-22 (WP-5, owner ruling): flat naira per selection and COUNTED guardrails.
#: `default_bankroll`, `flat_pct`, `max_daily_pct`, `min_stake_pct` and every `kelly_*`
#: key are deleted on purpose: a balance no longer exists, so a percent of it cannot.
DEFAULTS: dict[str, Any] = {
    "flat_naira": 1000,
    "max_daily_stakes": 16,
    "same_league_full_max": 3,
    "same_league_extra_naira": 500,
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
    """`{staking: {...}, ev_min, method_version}` with defaults filled in.

    2026-10-22 (WP-5): `benter_min_n` is gone with the Kelly block; nothing reads it."""
    doc = _load_json(path)
    doc = doc if isinstance(doc, dict) else {}
    st = dict(DEFAULTS)
    raw = doc.get("staking")
    if isinstance(raw, dict):
        st.update({k: v for k, v in raw.items() if not k.startswith("_")})
    gates = doc.get("gates") if isinstance(doc.get("gates"), dict) else {}
    return {
        "staking": st,
        "ev_min": _num(gates.get("ev_min")) if _num(gates.get("ev_min")) is not None else 0.0,
        "method_version": doc.get("METHOD_VERSION"),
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


def _naira(v: Any) -> Optional[int]:
    """Whole naira. 2026-10-22 (WP-5): money is an integer count of naira, never a
    fraction of a balance, so every stake on the board is a number a punter can hand over."""
    n = _num(v)
    return None if n is None else int(round(n))


def build_plan(
    method: dict,
    params: dict,
    *,
    date: Optional[str] = None,
) -> dict:
    """The staking plan for one day. Pure: no I/O.

    2026-10-22 (WP-5, owner ruling): a flat `flat_naira` per STRONG selection. There is no
    `bankroll` argument because no balance exists, no `mode` because Kelly is deleted, and no
    percent anywhere in the output. Both guardrails are counts, not money caps: at most
    `same_league_full_max` full-size stakes per league (then `same_league_extra_naira`), and
    at most `max_daily_stakes` stakes in the day."""
    st = params["staking"]
    ev_min = params["ev_min"]
    flat_naira = int(_naira(st["flat_naira"]) or 0)
    extra_naira = int(_naira(st["same_league_extra_naira"]) or 0)
    full_max = int(st["same_league_full_max"])
    max_stakes = int(st["max_daily_stakes"])

    stakes: list[dict] = []
    skipped: list[dict] = []
    league_n: dict[str, int] = {}
    total_naira = 0
    uncapped_naira = 0
    expected_gain = 0.0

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
        # older method files. 2026-10-22 (WP-5): no Kelly probability any more -
        # the stake is a flat amount of naira, so no probability enters the size.
        evg, c = _num(pk.get("ev_gate")), _num(pk.get("c"))
        if pk.get("ev_pick") is not None:
            evg = _num(pk.get("ev_pick"))
        if odds is None or odds <= 1.0:
            skip(rec, pk, "NO_ODDS")
            continue
        if evg is None:
            skip(rec, pk, "NO_EV_GATE")
            continue
        if evg < ev_min:
            skip(rec, pk, "EV_GATE_NEGATIVE")
            continue
        lg = str(rec.get("leagueId") or rec.get("league") or "?")
        n_before = league_n.get(lg, 0)
        # 2026-10-22 (WP-5): the league guardrail is a COUNT of full-size stakes, and the
        # reduced stake is its own naira amount (500), not a 0.5 multiplier on a percent.
        factor = 1.0 if n_before < full_max else 0.5
        stake_naira = flat_naira if factor == 1.0 else extra_naira
        league_n[lg] = n_before + 1          # a qualifying pick counts toward its league even if the cap cuts it
        uncapped_naira += stake_naira
        if len(stakes) >= max_stakes:        # counted daily cap: the best-ranked picks hold the places
            skip(rec, pk, "DAILY_CAP")
            continue
        total_naira += stake_naira
        gain = stake_naira * evg
        expected_gain += gain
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
            "factor": factor,
            "factor_reason": None if factor == 1.0 else "SAME_LEAGUE_EXTRA",
            "stake_naira": stake_naira,
            "expected_gain_naira": _r(gain, 2),
        })

    n_cap = sum(1 for s in skipped if s["reason"] == "DAILY_CAP")
    return {
        "plan_version": PLAN_VERSION,
        "date": date,
        "method_version": method.get("METHOD_VERSION"),
        "params": {k: st[k] for k in DEFAULTS if k in st},
        "stakes": stakes,
        "skipped": skipped,
        "totals": {
            "n_staked": len(stakes),
            "n_full_size": sum(1 for s in stakes if s["factor"] == 1.0),
            "n_halved": sum(1 for s in stakes if s["factor"] != 1.0),
            "n_skipped": len(skipped),
            "n_skipped_daily_cap": n_cap,
            "total_stake_naira": total_naira,
            "uncapped_stake_naira": uncapped_naira,
            # summed from the unrounded products, rounded once (1000 * 0.708256 = 708.26)
            "expected_gain_naira": _r(expected_gain, 2),
            "max_daily_stakes": max_stakes,
        },
    }


def _flat_of(plan: dict) -> int:
    """The flat per-selection amount echoed back into the summary line."""
    return int(_naira(plan.get("params", {}).get("flat_naira")) or 0)


def summary_text(plan: dict) -> str:
    """Short plain-English summary (the CLI prints it). 2026-10-22 (WP-5): naira, no units,
    no balance. "N" for naira rather than the symbol so a Windows console cannot choke on it."""
    t = plan["totals"]
    lines = [
        f"Staking plan {plan.get('date') or ''} - flat N{_flat_of(plan):,} per selection",
        f"{t['n_staked']} singles staked ({t['n_full_size']} full size, {t['n_halved']} reduced for the same league), "
        f"N{t['total_stake_naira']:,} in all (daily limit {t['max_daily_stakes']} stakes).",
        f"Expected gain if the gate probability is right: N{t['expected_gain_naira']:+,.2f}.",
    ]
    if t["n_skipped_daily_cap"]:
        lines.append(
            f"{t['n_skipped_daily_cap']} more qualifying picks were left out by the daily stake count "
            f"(they would have added up to N{t['uncapped_stake_naira']:,})."
        )
    for s in plan["stakes"][:10]:
        lines.append(
            f"  #{s['rank']} {s['home']} v {s['away']} | {s['type_key']} @ {s['odds']:g} | "
            f"N{s['stake_naira']:,} | expected gain N{s['expected_gain_naira']:+,.2f}"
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
    """2026-10-22 (WP-5): `--bankroll`, `--mode`, `--state` and `--outcomes` are deleted with
    the balance and the Kelly block. Nothing to size, so nothing to configure."""
    ap = argparse.ArgumentParser(description="Daily single-bet staking plan.")
    ap.add_argument("--method", required=True, help="method_<date>.json from the engine")
    ap.add_argument("--out", help="output path (default .tmp/staking/stakes_<date>.json)")
    ap.add_argument("--date", help="override the date (default: from the method file name)")
    ap.add_argument("--params", default=str(PARAMS_PATH))
    args = ap.parse_args(argv)

    mpath = Path(args.method)
    method = _load_json(mpath)
    if not isinstance(method, dict):
        print(f"[staking] cannot read method file {mpath}", file=sys.stderr)
        return 2
    params = load_params(Path(args.params))
    date = args.date or _date_of(mpath, method)
    plan = build_plan(method, params, date=date)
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
