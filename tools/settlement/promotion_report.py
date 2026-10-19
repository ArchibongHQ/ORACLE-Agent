"""§23.13 (2026-10-18.1, PR D WS9-F) — the market promotion report.

WHY THIS MODULE EXISTS
----------------------
§23.13 ships every new or re-enabled market as a SHADOW pick (stake 0, never in a real
slip) and makes promotion a manual act: a PR flips `markets.<id>.status` to `live` only
after this report shows the market has earned it. Without one reader that applies the
contract's own bar to the contract's own rows, "we will promote when it looks good" is
the failure mode both `docs/PROMOTION_CHECKLIST.md` and §23.13 exist to forbid.

THE BAR (read from `contract/method_params.json`, never hard-coded)
-----------------------------------------------------------------
    markets_promotion.min_n                        settled n                          (150)
    markets_promotion.require_logloss_beats_market model log-loss below the market's  (true)
    markets_promotion.min_roi                      ROI                                (0.0)

A market QUALIFIES when all three hold; the report only says so. It never writes
`markets.<id>.status`. `markets.<id>.status` (`shadow` / `live` / `excluded`) and
`excluded_reason` are read from the same contract block and printed beside the numbers,
so the reader sees the current rollout state and the evidence in one place.

THE ROWS
--------
`.tmp/learning/outcomes.jsonl` — one row per graded candidate, written by
`tools/settlement/learning.py` (see its module docstring for the schema). Grouped by
`market_id` when a row carries one, else by `type_key` (the engine's market id, e.g.
`ou_o25`, `cards_ou`, `cor_t_u` — the same spelling the contract's `markets` block uses).

MISSING IS NOT ZERO (the rule the rest of the ledger follows)
-----------------------------------------------------------
* A row is SETTLED when it carries an outcome of any kind (1 / 0 / push / half_win /
  half_loss). `n` is that count — the "settled n" §23.13 compares with `min_n`.
* Pushes and half results are settled but have no 0/1 outcome, so they are excluded from
  the probability scores and the hit rate exactly as `panel.py` does (a quarter-line
  half-loss is not a loss for Brier purposes). `n_decisive` reports how many rows the
  scores were computed over.
* The MODEL probability of a row is `p_vote` when the row carries it, else `p` (the
  combined probability the engine used; the field the learning rows actually carry),
  else `c` (the Benter gate probability). `fair` (Shin de-vigged) is the market side;
  `fair_prop` is the fallback. `c` is scored separately when rows carry it.
* ROI is the flat 1-unit P&L through `grading.pnl_units` (the ONE P&L convention in this
  repo: win +odds-1, half-win half of it, push 0, half-loss -0.5, loss -1). A row with no
  usable price is counted in `n` but NOT averaged into ROI (missing is not zero).
* CLV uses `panel.clv_block`: the row's own `clv`, else `odds / closing_odds - 1`. Rows
  with no closing price are counted but not averaged, so a market whose sweep never
  captured a close reports `clv n=0` / `mean_clv=None` instead of a fabricated 0.0.

This module is read-only by default: pure functions over rows plus one CLI. It fits
nothing, writes nothing, and changes no weight, gate or threshold. The optional
``--write-reliability`` flag is the one exception: it copies the already-computed
Brier skill of markets past ``selection.reliability_min_n`` into
``method_state.market_reliability`` (the block ``selection_score.reliability``
reads); it still never flips a market status.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.settlement import grading  # noqa: E402  (pnl_units: the one P&L convention)
from tools.settlement import learning  # noqa: E402  (row schema + store path)
from tools.settlement import panel  # noqa: E402  (Brier / log-loss / CLV maths)

PARAMS_PATH = ROOT / "contract" / "method_params.json"
STORE_PATH = learning.OUTCOMES_PATH

#: Lazily loaded contract market keys (longest first) for `contract_market_key`.
_MARKET_KEYS: Optional[list[str]] = None

#: The bar, used ONLY when the contract lacks a key (the contract pins all three).
DEFAULT_PROMOTION: dict[str, Any] = {
    "min_n": 150,
    "require_logloss_beats_market": True,
    "min_roi": 0.0,
}

#: Learning-row outcome -> the word `grading.pnl_units` speaks. Ledger letters are accepted
#: too, so the report can be pointed at a ledger file without a translation layer.
_WORD: dict[str, str] = {
    "1": "win", "0": "loss",
    "push": "push", "half_win": "half-win", "half_loss": "half-loss",
    "w": "win", "l": "loss", "p": "push", "v": "half-win", "u": "half-loss",
}

#: The five settled outcomes, in reading order.
_SETTLED_STATES: tuple[str, ...] = ("win", "loss", "push", "half-win", "half-loss")


# ── small numerics ───────────────────────────────────────────────────────────

def _f(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _mean(xs: list[float]) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def _r(x: Optional[float], nd: int = 6) -> Optional[float]:
    return None if x is None else round(x, nd)


def outcome_word(o: Any) -> Optional[str]:
    """One row's settled outcome as a word, or None when the row is not settled."""
    if isinstance(o, bool) or o is None:
        return None
    if isinstance(o, int) and o in (1, 0):
        return "win" if o == 1 else "loss"
    return _WORD.get(str(o).strip().lower())


def decisive_y(o: Any) -> Optional[int]:
    """1 / 0 for a decisive outcome, else None (push, half result, ungraded)."""
    w = outcome_word(o)
    return None if w not in ("win", "loss") else (1 if w == "win" else 0)


def _market_keys() -> list[str]:
    """The contract's market keys, longest first (exact ids and family prefixes).

    Loaded once from ``contract/method_params.json``; a missing/unreadable
    contract degrades to no resolution (the raw id is reported)."""
    global _MARKET_KEYS
    if _MARKET_KEYS is None:
        try:
            with open(PARAMS_PATH, encoding="utf-8") as fh:
                blk = (json.load(fh).get("markets") or {})
        except (OSError, ValueError, TypeError):
            blk = {}
        _MARKET_KEYS = sorted(
            (str(k) for k, v in blk.items()
             if not str(k).startswith("_") and isinstance(v, dict)),
            key=len, reverse=True)
    return _MARKET_KEYS


def contract_market_key(market_id: Any) -> Optional[str]:
    """The contract family a concrete market id belongs to: exact key first, then
    the longest matching prefix (``cards_ou_o35`` -> ``cards``, ``cor_t_o95`` ->
    ``cor_t_o``). Unknown ids pass through unchanged."""
    mid = str(market_id or "")
    for k in _market_keys():
        if mid.startswith(k):
            return k
    return mid or None


def market_key(row: dict) -> Optional[str]:
    """The market a row belongs to: `market_id` (resolved to its contract family)
    when present, else `type_key`."""
    if row.get("market_id"):
        return contract_market_key(row["market_id"])
    v = row.get("type_key")
    return str(v) if v else None


def model_prob(row: dict) -> Optional[float]:
    """The model's probability for the row: `p_vote`, else `p`, else `c` (§23.13 fields)."""
    for k in ("p_vote", "p", "c"):
        v = _f(row.get(k))
        if v is not None:
            return v
    return None


def fair_prob(row: dict) -> Optional[float]:
    """The market's de-vigged probability: Shin `fair`, else the proportional `fair_prop`."""
    for k in ("fair", "fair_prop"):
        v = _f(row.get(k))
        if v is not None:
            return v
    return None


def row_pnl(row: dict) -> Optional[float]:
    """Flat 1-unit P&L of one settled row, or None when the row has no usable price."""
    v = _f(row.get("pnl"))
    if v is not None:
        return v
    w = outcome_word(row.get("outcome"))
    if w is None:
        return None
    return grading.pnl_units(w, _f(row.get("odds")))


# ── grouping + per-market stats ──────────────────────────────────────────────

def group_by_market(rows: list[dict]) -> dict[str, list[dict]]:
    """`{market_id: [row, ...]}`. A row with no market key is dropped — it is never
    guessed into a neighbour's statistics."""
    out: dict[str, list[dict]] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        k = market_key(r)
        if k is None:
            continue
        out.setdefault(k, []).append(r)
    return out


def market_stats(rows: list[dict]) -> dict:
    """The settled record of ONE market: n, hit rate, Brier / log-loss of the model beside
    the market's, ROI at the booked odds, and CLV. Pure; every absent input stays None."""
    counts: dict[str, int] = dict.fromkeys(_SETTLED_STATES, 0)
    n_settled = n_unsettled = 0
    pairs_model: list[tuple[float, int]] = []
    pairs_market: list[tuple[float, int]] = []
    pairs_c: list[tuple[float, int]] = []
    pnls: list[float] = []
    for r in rows:
        w = outcome_word(r.get("outcome"))
        if w is None:
            n_unsettled += 1
        else:
            counts[w] += 1
            n_settled += 1
        y = decisive_y(r.get("outcome"))
        if y is not None:
            p, q = model_prob(r), fair_prob(r)
            if p is not None and q is not None:
                pairs_model.append((p, y))
                pairs_market.append((q, y))
            c = _f(r.get("c"))
            if c is not None:
                pairs_c.append((c, y))
        pnl = row_pnl(r)
        if pnl is not None:
            pnls.append(pnl)

    wins, losses = counts["win"], counts["loss"]
    n_decisive = wins + losses
    b_model, b_market = panel.brier(pairs_model), panel.brier(pairs_market)
    l_model, l_market = panel.log_loss(pairs_model), panel.log_loss(pairs_market)
    skill = None
    if b_model is not None and b_market:
        skill = _r(1.0 - b_model / b_market)
    margin = None
    if l_model is not None and l_market is not None:
        margin = _r(l_market - l_model)     # > 0: the model's log-loss is the lower (better) one
    return {
        "n": n_settled,
        "n_decisive": n_decisive,
        "n_unsettled": n_unsettled,
        "wins": wins,
        "losses": losses,
        "pushes": counts["push"],
        "half_wins": counts["half-win"],
        "half_losses": counts["half-loss"],
        "hit_rate": _r(wins / n_decisive) if n_decisive else None,
        "n_scored": len(pairs_model),
        "brier_model": _r(b_model),
        "brier_market": _r(b_market),
        "logloss_model": _r(l_model),
        "logloss_market": _r(l_market),
        "logloss_margin": margin,
        "brier_skill": skill,
        "n_c_scored": len(pairs_c),
        "brier_c": _r(panel.brier(pairs_c)),
        "logloss_c": _r(panel.log_loss(pairs_c)),
        "roi": _r(_mean(pnls)),
        "roi_n": len(pnls),
        "profit": _r(sum(pnls)),
        "clv": panel.clv_block(rows),
    }


# ── the contract: the bar and the rollout status ─────────────────────────────

def promotion_cfg(params: Optional[dict]) -> dict[str, Any]:
    """`{min_n, require_logloss_beats_market, min_roi}` from `markets_promotion`, falling
    back to DEFAULT_PROMOTION per missing/junk key (the contract pins all three)."""
    src = (params or {}).get("markets_promotion")
    src = src if isinstance(src, dict) else {}
    out = dict(DEFAULT_PROMOTION)
    try:
        out["min_n"] = int(src["min_n"])
    except (KeyError, TypeError, ValueError):
        pass
    if "require_logloss_beats_market" in src:
        out["require_logloss_beats_market"] = bool(src["require_logloss_beats_market"])
    try:
        out["min_roi"] = float(src["min_roi"])
    except (KeyError, TypeError, ValueError):
        pass
    return out


def market_status(params: Optional[dict]) -> dict[str, dict]:
    """`{market_id: {status, slip_eligible, excluded_reason, promotion_hold}}` from `markets`, skipping the
    contract's own `_doc` keys. A market absent from the block reports status None."""
    out: dict[str, dict] = {}
    src = (params or {}).get("markets")
    if not isinstance(src, dict):
        return out
    for mid, v in src.items():
        if str(mid).startswith("_"):
            continue
        d = v if isinstance(v, dict) else {}
        out[str(mid)] = {
            "status": d.get("status"),
            "slip_eligible": list(d.get("slip_eligible") or []),
            "excluded_reason": d.get("excluded_reason"),
            "promotion_hold": d.get("promotion_hold"),
        }
    return out


def reliability_blocks(rep: dict, params: Optional[dict]) -> dict[str, dict]:
    """`{market: {n, brier_skill}}` for markets past the selection reliability floor.

    The report already computes the Brier skill (model vs de-vigged fair) on the
    same settled rows. ``selection_score.reliability`` consumes it only when the
    market reaches ``selection.reliability_min_n`` (150), so smaller samples are
    omitted rather than written as a noisy 1.0.
    """
    sel = (params or {}).get("selection") or {}
    try:
        min_n = int(sel.get("reliability_min_n", 150))
    except (TypeError, ValueError):
        min_n = 150
    out: dict[str, dict] = {}
    for b in rep.get("blocks") or []:
        n, skill = b.get("n"), b.get("brier_skill")
        if isinstance(n, int) and n >= min_n and skill is not None:
            out[str(b["market"])] = {"n": n, "brier_skill": skill}
    return out


def write_reliability(path: Path | str, blocks: dict[str, dict], params: dict) -> bool:
    """Merge ONLY ``market_reliability`` into a state file; no status is changed."""
    if not blocks:
        return False
    from datetime import datetime, timezone

    from tools.settlement import fit_method_state as F  # lazy: avoids an import cycle

    p = Path(path)
    state = None
    if p.exists():
        try:
            state = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = None
    if not isinstance(state, dict):
        state = {}
    state.setdefault("version", (params or {}).get("METHOD_VERSION"))
    state.setdefault("fitted_at", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    state["market_reliability"] = blocks
    return F.write_state(state, p)


def promotion_verdict(market: str, stats: dict, state: dict, cfg: dict[str, Any]) -> dict:
    """Apply the §23.13 bar to one market's stats.

    Qualifies when `n >= min_n` AND (when `require_logloss_beats_market`) the model's
    log-loss is strictly below the market's AND `ROI >= min_roi`. A condition whose input is
    missing FAILS (a market with no decisive rows or no captured price cannot claim to have
    beaten anything). An `excluded` market never qualifies, whatever its numbers say.
    """
    status = state.get("status")
    if status == "excluded":
        reason = state.get("excluded_reason") or "excluded by the contract"
        return {"qualifies": False, "reasons": ["excluded market"],
                "verdict": f"excluded: {reason}"}
    reasons: list[str] = []
    if stats["n"] < cfg["min_n"]:
        reasons.append(f"settled n={stats['n']} < min_n={cfg['min_n']}")
    if cfg["require_logloss_beats_market"]:
        lm, lk = stats["logloss_model"], stats["logloss_market"]
        if lm is None or lk is None:
            reasons.append("no decisive rows to score the model's log-loss")
        elif not lm < lk:
            reasons.append(f"model log-loss {lm:.4f} not below the market's {lk:.4f}")
    roi = stats["roi"]
    if roi is None:
        reasons.append("no priced rows for ROI")
    elif roi < cfg["min_roi"]:
        reasons.append(f"ROI {100 * roi:+.2f}% < min_roi {100 * cfg['min_roi']:+.2f}%")
    hold = state.get("promotion_hold")
    if hold and status != "live":
        # [2026-10-18 audit] a held market never qualifies, whatever its numbers:
        # its settlement rule is not confirmed against the bookmaker's text yet.
        reasons.append(f"promotion hold: {hold}")
    if reasons:
        verdict = ("live but below the bar: " if status == "live" else "does not qualify: ") + "; ".join(reasons)
        return {"qualifies": False, "reasons": reasons, "verdict": verdict}
    if status == "live":
        return {"qualifies": True, "reasons": [], "verdict": "qualifies (already live)"}
    return {"qualifies": True, "reasons": [],
            "verdict": f"qualifies - flip markets.{market}.status to live in a PR"}


# ── the report ───────────────────────────────────────────────────────────────

def build_report(rows: list[dict], params: Optional[dict] = None, *,
                 date: Optional[str] = None, store: Optional[str] = None) -> dict:
    """The whole report: one block per market (contract markets ∪ markets seen in the rows),
    the bar, and the counts. Pure — no file I/O, so a test can hand it a list of rows.

    Market blocks are ordered by settled n (descending), then by id, so the samples worth
    reading come first."""
    cfg = promotion_cfg(params)
    states = market_status(params)
    groups = group_by_market(rows)
    blocks: list[dict] = []
    for mid in sorted(set(states) | set(groups)):
        st = states.get(mid) or {"status": None, "slip_eligible": [], "excluded_reason": None,
                                 "promotion_hold": None}
        stats = market_stats(groups.get(mid, []))
        block = {"market": mid, **st, **stats}
        block.update(promotion_verdict(mid, stats, st, cfg))
        blocks.append(block)
    blocks.sort(key=lambda b: (-b["n"], b["market"]))
    n_live = sum(1 for b in blocks if b.get("status") == "live")
    return {
        "date": date,
        "store": store,
        "dates": sorted({str(r.get("date"))[:10] for r in rows
                         if isinstance(r, dict) and r.get("date")}),
        "rows": sum(1 for r in rows if isinstance(r, dict)),
        "rows_unkeyed": sum(1 for r in rows if isinstance(r, dict) and market_key(r) is None),
        "settled": sum(b["n"] for b in blocks),
        "markets": len(blocks),
        "markets_with_rows": sum(1 for b in blocks if b["n"] > 0),
        "n_qualifying": sum(1 for b in blocks if b["qualifies"]),
        "n_live": n_live,
        "n_shadow": sum(1 for b in blocks if b.get("status") == "shadow"),
        "promotion": cfg,
        "bar": _bar_line(cfg),
        "blocks": blocks,
    }


def slip_promotion(rep: dict, params: Optional[dict]) -> dict:
    """Owner decision D3 automation: which themed slips may be booked tonight.

    A slip is ready only when **every** market that declares it slip-eligible
    qualifies on the §23.13 bar (>= ``markets_promotion.min_n`` settled rows,
    model log-loss below the market's, ROI >= ``min_roi``, no promotion hold).
    An empty member list is **not** ready: a slip with no declared markets has
    nothing to prove it with. Pure - no file I/O.
    """
    flags = ((params or {}).get("slips") or {}).get("booked")
    flags = flags if isinstance(flags, dict) else {}
    kinds = [str(k) for k in flags if not str(k).startswith("_") and not bool(flags[k])]
    states = market_status(params)
    blocks = {str(b.get("market")): b for b in (rep.get("blocks") or [])}
    out: dict[str, dict] = {}
    for kind in kinds:
        members = sorted(mid for mid, st in states.items()
                         if kind in [str(x) for x in (st.get("slip_eligible") or [])])
        ready: list[str] = []
        reasons: list[str] = []
        for mid in members:
            b = blocks.get(mid) or {}
            if b.get("qualifies") is True:
                ready.append(mid)
                continue
            why = b.get("reasons") or [b.get("verdict") or "no promotion verdict"]
            reasons.append(f"{mid}: {why[0]}")
        n_members, n_ready = len(members), len(ready)
        if not members:
            reasons.append("no market in contract/method_params.json declares this slip in slip_eligible")
        out[kind] = {
            "ready": bool(n_members) and n_ready == n_members,
            "n_members": n_members,
            "n_ready": n_ready,
            "members": members,
            "members_ready": ready,
            "reasons": reasons[:8] + ([f"... and {len(reasons) - 8} more"] if len(reasons) > 8 else []),
        }
    return out


def write_slip_promotion(path: Path | str, slips: dict[str, dict], params: dict,
                         rep: Optional[dict] = None) -> bool:
    """Merge ONLY ``slip_promotion`` into a state file; no market status changes.

    Stamped with the data window and a sha256 of the decision block so the engine
    and the verifier can tell a real stamp from a hand-written one. Returns False
    when there is nothing to write (no currently-unbooked slip).
    """
    if not slips:
        return False
    import hashlib
    from datetime import datetime, timezone

    from tools.settlement import fit_method_state as F  # lazy: avoids an import cycle

    rows = (rep or {}).get("dates")
    dates = sorted({str(d)[:10] for d in rows if d}) if isinstance(rows, list) else []
    block = {
        "as_of": (rep or {}).get("date") or (dates[-1] if dates else None),
        "data_window": {"from": dates[0] if dates else None, "to": dates[-1] if dates else None},
        "rows": (rep or {}).get("rows"),
        "slips": slips,
    }
    canon = json.dumps(block, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    block["sha256"] = hashlib.sha256(canon.encode("utf-8")).hexdigest()

    p = Path(path)
    state = None
    if p.exists():
        try:
            state = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = None
    if not isinstance(state, dict):
        state = {}
    state.setdefault("version", (params or {}).get("METHOD_VERSION"))
    state.setdefault("fitted_at", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    state["slip_promotion"] = block
    return F.write_state(state, p)


def _bar_line(cfg: dict[str, Any]) -> str:
    ll = "model log-loss < the market's de-vigged fair" if cfg["require_logloss_beats_market"] \
        else "log-loss check OFF (markets_promotion.require_logloss_beats_market=false)"
    return f"n >= {cfg['min_n']} AND {ll} AND ROI >= {100 * cfg['min_roi']:+.2f}%"


def _pct(x: Optional[float], nd: int = 2) -> str:
    return "n/a" if x is None else f"{100 * x:+.{nd}f}%"


def _score6(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x:.4f}"


def market_line(b: dict) -> str:
    """One metrics line: `cards_ou  shadow  n=12  hit 58.3% (n=12)  logloss 0.6812<0.6907  ...`."""
    hit = "n/a" if b["hit_rate"] is None else f"{100 * b['hit_rate']:.1f}% (n={b['n_decisive']})"
    clv = b["clv"]
    clv_txt = (f"{_pct(clv['mean_clv'])} mean, {clv['pct_beating_close']:.0f}% beat the close (n={clv['n']})"
               if clv.get("n") else "n/a (no closing prices)")
    return (
        f"{b['market']:<16} {str(b.get('status') or '-'):<9} n={b['n']:<5} hit {hit:<14} "
        f"logloss {_score6(b['logloss_model'])} vs {_score6(b['logloss_market'])} "
        f"Brier {_score6(b['brier_model'])} vs {_score6(b['brier_market'])} "
        f"ROI {_pct(b['roi'])} (n={b['roi_n']}) CLV {clv_txt}"
    )


def format_report(rep: dict) -> str:
    """The text the nightly log carries: the bar, one block per market that has settled
    rows, then the markets still waiting for their first row and the excluded ones."""
    where = rep.get("date") or "all dates"
    lines = [
        f"[promotion] {where} - store={rep.get('store') or STORE_PATH}",
        f"[promotion] bar: {rep['bar']}",
        f"[promotion] {rep['rows']} outcome rows, {rep['settled']} settled in "
        f"{rep['markets_with_rows']} of {rep['markets']} markets; "
        f"{rep['n_qualifying']} qualify (of which {sum(1 for b in rep['blocks'] if b['qualifies'] and b.get('status') == 'live')} already live), "
        f"{rep['n_shadow']} shadow"
        + (f", {rep['rows_unkeyed']} rows with no market key (skipped)" if rep["rows_unkeyed"] else ""),
    ]
    waiting: list[str] = []
    excluded: list[str] = []
    for b in rep["blocks"]:
        if b["n"] == 0:
            if b.get("status") == "excluded":
                excluded.append(f"{b['market']} ({b.get('excluded_reason') or 'no reason given'})")
            else:
                waiting.append(f"{b['market']} [{b.get('status') or 'not in the contract'}]")
            continue
        lines.append("[promotion] " + market_line(b))
        lines.append(f"[promotion]   -> {b['verdict']}")
    if waiting:
        lines.append(f"[promotion] no settled rows yet (cannot qualify, n=0 < {rep['promotion']['min_n']}): "
                     + ", ".join(waiting))
    if excluded:
        lines.append("[promotion] excluded: " + ", ".join(excluded))
    if not rep["settled"]:
        lines.append("[promotion] no settled rows anywhere - nothing can be promoted yet")
    return "\n".join(lines)


# ── CLI ──────────────────────────────────────────────────────────────────────

def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Per-market promotion report (settled n / hit rate / Brier / log-loss / ROI / CLV) "
                    "against markets_promotion - spec §23.13")
    ap.add_argument("--store", "--outcomes", "--learning-store", default=str(STORE_PATH), dest="store",
                    help=f"outcome rows written by learning.py (default: {STORE_PATH})")
    ap.add_argument("--params", default=str(PARAMS_PATH),
                    help=f"contract params (markets + markets_promotion; default: {PARAMS_PATH})")
    ap.add_argument("--date", default=None,
                    help="only this board date's rows (default: every date in the store)")
    ap.add_argument("--json", action="store_true", help="print the report as JSON instead of text")
    ap.add_argument("--write-state", default=None,
                    help="method_state.json to receive market_reliability")
    ap.add_argument("--write-reliability", action="store_true",
                    help="write market_reliability for markets past selection.reliability_min_n")
    ap.add_argument("--write-slip-promotion", action="store_true",
                    help="write slip_promotion (D3: which themed slips may be booked) to --write-state")
    args = ap.parse_args(argv)

    try:
        params = json.loads(Path(args.params).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"[promotion] cannot read {args.params}: {e}", file=sys.stderr)
        return 1
    rows = learning.load_outcomes(Path(args.store))
    if args.date:
        d = str(args.date)[:10]
        rows = [r for r in rows if str(r.get("date") or "")[:10] == d]
    rep = build_report(rows, params, date=args.date, store=args.store)
    print(json.dumps(rep, indent=2, ensure_ascii=False) if args.json else format_report(rep))
    if args.write_reliability:
        if not args.write_state:
            print("[promotion] --write-reliability needs --write-state", file=sys.stderr)
            return 2
        blocks = reliability_blocks(rep, params)
        wrote = write_reliability(args.write_state, blocks, params)
        print(f"[promotion] reliability: {len(blocks)} market(s), "
              f"{'wrote' if wrote else 'nothing written'} {args.write_state}")
    if args.write_slip_promotion:
        if not args.write_state:
            print("[promotion] --write-slip-promotion needs --write-state", file=sys.stderr)
            return 2
        slips = slip_promotion(rep, params)
        wrote = write_slip_promotion(args.write_state, slips, params, rep)
        ready = [k for k, v in slips.items() if v.get("ready")]
        print(f"[promotion] slips: {len(slips)} unbooked, ready={ready or 'none'}, "
              f"{'wrote' if wrote else 'nothing written'} {args.write_state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
