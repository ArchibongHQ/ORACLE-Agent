"""[2026-10-11 L16] Nightly fitter -> `contract/method_state.json` (spec §16.4, §16.6, §16.8, §16.9).

Reads `.tmp/learning/outcomes.jsonl` (`tools/settlement/learning.py`: one row per scored
candidate of every analysed fixture) and fits three components. A component is written ONLY
when its sample size reaches the threshold in `contract/method_params.json`; with no
qualifying component the file is not written (engines treat "absent" as interim behaviour).
Pushes, half results and ungraded rows (outcome not in {1, 0}) never enter a fit; neither do
`restricted` candidates (the slate fit of §16.4 excludes them too).

FORMULAS (y in {0,1}; logit(x) = ln(x/(1-x)); probabilities clipped to `recalibration.p_clip`)
----------------------------------------------------------------------------------------
1. Recalibration, per class k in `recalibration.classes`, n_k >= `recalibration.outcomes_min_n`:
       P(y=1) = sigmoid(a_k + b_k * logit(p_raw))          logistic regression, Newton/IRLS
   written as `recalibration.<k> = {a, b, n}` (b is NOT clamped here; the engine clamps to
   `b_clamp`).
2. Benter, n >= `benter.outcomes_min_n`, over all classes:
       c = sigmoid(alpha * logit(p) + beta * logit(f))      MLE, no intercept
   with p = the engine's combined (no-push conditional) p and f = fair. Written as
   `benter = {alpha, beta, n}`.
3. H2H, n >= `h2h.skill_min_n`, over rows where H2H produced a probability:
       brier_skill = 1 - Brier(h2h_p) / Brier(fair)          > 0: H2H beats the market
   written as `h2h = {brier_skill, n}` (the engine drops H2H when skill <= `h2h.drop_if_brier_skill_le`).

4. Corner dispersion, n >= `corners.slip.var_ratio_fit_min_n` (200), over settled corner legs:
       phi = sum((y - lam)^2) / sum(lam)           variance-to-mean ratio of the corner count
   with y = the real corners for the leg's subject (match total, home team or away team) and lam = the
   model's mean for that subject (`corner_lam`, from the record's corner groups). Clamped to
   `corners.slip.var_ratio_clamp` ([1.0, 2.0]); 1.0 = Poisson. One observation per (date, match,
   subject): the corner lines of one subject share one y and one lam, so repeating them would count one
   match many times. Written as `corners_var_ratio = {phi, n}`; `tools/oracle_engine/corners_slip.py`
   reads it once n reaches the same threshold. Rows carry `corner_y` / `corner_lam` (and `corner_subject`), stamped by learning.py.

5. Selection backtest (WS10), paired settled fixtures: rank_R (baseline) vs
   `selection_score.best_fixture` (challenger), over the same eligible pool. Written as
   `selection_backtest = {approved, n, logloss_gain, roi, ...}`. `approved` is true only when
   n >= `selection.auto_flip_min_n`, logloss_gain >= `auto_flip_min_logloss_gain`, and roi >=
   `auto_flip_min_roi`; the engine re-checks the same floors at read time. No component means no
   selection block at all (missing is not zero).

6. EV-gate flip evidence (§23.14a, `tools/settlement/gate_flip_backtest.py`): chronological split of the
   same settled rows (fit Benter on the earlier part, judge on the later part), out-of-sample log-loss
   / Brier of p_vote vs c vs fair, the share of p_vote-gated picks that still pass EV>=0 on c, and the
   ROI of both gated sets. Written as `ev_gate_flip = {approved, reasons, ..., thresholds, data}`;
   `approved` uses `benter.ev_gate_flip_auto` (stricter to switch ON than to stay ON: the previous
   state's `ev_gate_flip.approved` selects the bars). Both engines re-check it at read time.

7. Market-family promotion (WS9), `auto_gates.build_block`: the shadow CONTRACT families whose
   `promotion_report` verdict qualifies (settled n >= `markets_promotion.min_n`, model log-loss below
   the market's, ROI >= `min_roi`) are written as `market_promotion = {families, bar}`; absent when
   none qualifies. Line-level type_keys are never families. The engine overlays them as `live` after
   re-checking the bar.

Every run also appends the selection-mode and promotion decisions (flip or not, with reason and
numbers) to `.tmp/learning/auto_gates.jsonl` (`auto_gates.evaluate`). Kill switches:
`ORACLE_SELECTION_AUTO_FLIP=off`, `ORACLE_MARKET_AUTO_PROMOTE=off`.

OUTPUT: {version, fitted_at, n_by_class, recalibration, benter, h2h, corners_var_ratio,
selection_backtest, ev_gate_flip, market_promotion}. `version` is the
METHOD_VERSION of `method_params.json` the fit ran under. The file is rewritten atomically and
ONLY when the fit changed (ignoring `fitted_at`), so its sha256 - stamped by both engines - does
not drift nightly for no reason.

Pure-Python Newton (no numpy dependency): the design matrices have 2 columns.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.settlement import auto_gates, gate_flip_backtest, learning, selection_backtest  # noqa: E402

PARAMS_PATH = ROOT / "contract" / "method_params.json"
STATE_PATH = ROOT / "contract" / "method_state.json"


# ── numerics ─────────────────────────────────────────────────────────────────

def logit(p: float) -> float:
    return math.log(p / (1.0 - p))


def sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _solve(a: list[list[float]], b: list[float]) -> Optional[list[float]]:
    """Gauss-Jordan with partial pivoting for a small system; None if singular."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            return None
        m[col], m[piv] = m[piv], m[col]
        d = m[col][col]
        m[col] = [v / d for v in m[col]]
        for r in range(n):
            if r != col and m[r][col] != 0.0:
                f = m[r][col]
                m[r] = [v - f * w for v, w in zip(m[r], m[col])]
    return [m[i][n] for i in range(n)]


def _nll(xs: Sequence[Sequence[float]], ys: Sequence[int], beta: Sequence[float], ridge: float) -> float:
    tot = 0.0
    for x, y in zip(xs, ys):
        z = sum(b * v for b, v in zip(beta, x))
        tot += math.log1p(math.exp(-abs(z))) + max(z, 0.0) - y * z   # stable -log-lik
    return tot + 0.5 * ridge * sum(b * b for b in beta)


def logistic_fit(
    xs: Sequence[Sequence[float]], ys: Sequence[int], *, ridge: float = 1e-8, max_iter: int = 50,
    tol: float = 1e-10,
) -> Optional[list[float]]:
    """Maximum-likelihood logistic regression by Newton-Raphson with step halving.

    `xs` rows are full design rows (include a constant 1.0 column for an intercept). A tiny ridge
    keeps the Hessian invertible under (near-)separation. Returns the coefficients, or None when
    the problem is degenerate (no rows, or a singular Hessian)."""
    if not xs:
        return None
    k = len(xs[0])
    beta = [0.0] * k
    cur = _nll(xs, ys, beta, ridge)
    for _ in range(max_iter):
        grad = [ridge * b for b in beta]
        hess = [[ridge if i == j else 0.0 for j in range(k)] for i in range(k)]
        for x, y in zip(xs, ys):
            mu = sigmoid(sum(b * v for b, v in zip(beta, x)))
            w = max(mu * (1.0 - mu), 1e-12)
            for i in range(k):
                grad[i] += (mu - y) * x[i]
                for j in range(k):
                    hess[i][j] += w * x[i] * x[j]
        step = _solve(hess, grad)
        if step is None:
            return None
        t = 1.0
        while t > 1e-6:
            cand = [b - t * s for b, s in zip(beta, step)]
            new = _nll(xs, ys, cand, ridge)
            if new <= cur + 1e-12:
                break
            t /= 2.0
        else:
            return beta            # no improving step: converged to numerical precision
        beta, delta, cur = cand, abs(cur - new), new
        if delta < tol:
            break
    return beta


# ── data selection ───────────────────────────────────────────────────────────

def _f(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _clip(x: float, lo: float, hi: float) -> float:
    return min(max(x, lo), hi)


def fit_rows(rows: list[dict]) -> list[dict]:
    """Rows eligible for any fit: outcome exactly 1 or 0 and not restricted."""
    out = []
    for r in rows:
        o = r.get("outcome")
        if isinstance(o, bool) or o not in (1, 0):
            continue
        if r.get("restricted"):
            continue
        out.append(r)
    return out


def _class_of(r: dict) -> Optional[str]:
    c = r.get("cls")
    return str(c) if c else None


def n_by_class(rows: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in fit_rows(rows):
        k = _class_of(r) or "?"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def fit_recalibration(rows: list[dict], classes: Sequence[str], p_clip: Sequence[float],
                      min_n: int) -> dict[str, dict]:
    lo, hi = float(p_clip[0]), float(p_clip[1])
    out: dict[str, dict] = {}
    for k in classes:
        xs, ys = [], []
        for r in rows:
            if _class_of(r) != k:
                continue
            p = _f(r.get("p_raw"))
            if p is None:
                continue
            x = logit(_clip(p, lo, hi))
            y = int(r["outcome"])
            # Symmetric fit (spec §16.4): pair each row with its complement and
            # fit through the origin, so recalibrated complements sum to 1.
            xs += [[x], [-x]]
            ys += [y, 1 - y]
        n = len(ys) // 2
        if n < min_n:
            continue
        beta = logistic_fit(xs, ys)
        if beta is None:
            continue
        out[k] = {"a": 0.0, "b": round(beta[0], 6), "n": n}
    return out


def fit_benter(rows: list[dict], p_clip: Sequence[float], min_n: int) -> Optional[dict]:
    lo, hi = float(p_clip[0]), float(p_clip[1])
    xs, ys = [], []
    for r in rows:
        p, f = _f(r.get("p")), _f(r.get("fair"))
        if p is None or f is None:
            continue
        xs.append([logit(_clip(p, lo, hi)), logit(_clip(f, lo, hi))])
        ys.append(int(r["outcome"]))
    if len(ys) < min_n:
        return None
    beta = logistic_fit(xs, ys)
    if beta is None:
        return None
    return {"alpha": round(beta[0], 6), "beta": round(beta[1], 6), "n": len(ys)}


def fit_h2h(rows: list[dict], min_n: int) -> Optional[dict]:
    se_h = se_f = 0.0
    n = 0
    for r in rows:
        if not r.get("h2h_applied"):
            continue
        h, f = _f(r.get("h2h_p")), _f(r.get("fair"))
        if h is None or f is None:
            continue
        y = int(r["outcome"])
        se_h += (h - y) ** 2
        se_f += (f - y) ** 2
        n += 1
    if n < min_n or se_f <= 0.0:
        return None
    return {"brier_skill": round(1.0 - se_h / se_f, 6), "n": n}


def _corner_cfg(params: dict) -> tuple[int, float, float]:
    """`(min_n, lo, hi)` for the corner dispersion fit (defaults 200, [1.0, 2.0])."""
    slip = ((params.get("corners") or {}).get("slip") or {}) if isinstance(params, dict) else {}
    try:
        min_n = int(slip.get("var_ratio_fit_min_n", 200))
    except (TypeError, ValueError):
        min_n = 200
    clamp = slip.get("var_ratio_clamp") or [1.0, 2.0]
    try:
        lo, hi = float(clamp[0]), float(clamp[1])
    except (TypeError, ValueError, IndexError):
        lo, hi = 1.0, 2.0
    return min_n, lo, hi


def corner_observations(rows: list[dict]) -> list[tuple[float, float]]:
    """`[(y, lam)]`, one per (date, match, subject), from rows that carry `corner_y` (the real corners of
    the leg's subject) and `corner_lam` (the model's mean for it, > 0). Pushes and half results stay in:
    the count is known whatever the leg's result."""
    seen: dict[tuple, tuple[float, float]] = {}
    for r in rows:
        if r.get("restricted"):
            continue
        y, lam = _f(r.get("corner_y")), _f(r.get("corner_lam"))
        if y is None or lam is None or lam <= 0.0 or y < 0.0:
            continue
        mt, tk = str(r.get("market_type") or ""), str(r.get("type_key") or "")
        subj = r.get("corner_subject") or (
            "H" if mt.startswith("corners_home") or tk.startswith("Home Team Total Corners")
            else "A" if mt.startswith("corners_away") or tk.startswith("Away Team Total Corners")
            else "T"
        )
        seen.setdefault((r.get("date"), r.get("eventId"), subj), (y, lam))
    return list(seen.values())


def fit_corners_var_ratio(rows: list[dict], min_n: int = 200, lo: float = 1.0, hi: float = 2.0) -> Optional[dict]:
    """`{phi, n}` with phi = sum((y - lam)^2) / sum(lam), clamped to [lo, hi]; None below `min_n`
    observations (the engine then keeps its default `corners.slip.var_ratio`)."""
    obs = corner_observations(rows)
    den = sum(lam for _y, lam in obs)
    if len(obs) < min_n or den <= 0.0:
        return None
    phi = sum((y - lam) ** 2 for y, lam in obs) / den
    return {"phi": round(_clip(phi, lo, hi), 6), "n": len(obs)}


def _prev_flip_approved(prev_state: Optional[dict]) -> bool:
    """§23.14a hysteresis input: was the previous fit's EV-gate flip approved?"""
    blk = prev_state.get("ev_gate_flip") if isinstance(prev_state, dict) else None
    return bool(isinstance(blk, dict) and blk.get("approved") is True)


def fit_state(rows: list[dict], params: dict, *, fitted_at: Optional[str] = None,
              prev_state: Optional[dict] = None) -> Optional[dict]:
    """The `method_state.json` document, or None when no component reaches its threshold.
    `prev_state` (the state on disk before this fit) only feeds the §23.14a hysteresis."""
    rc, bt, hh = params["recalibration"], params["benter"], params["h2h"]
    use = fit_rows(rows)
    recal = fit_recalibration(use, rc["classes"], rc["p_clip"], int(rc["outcomes_min_n"]))
    benter = fit_benter(use, rc["p_clip"], int(bt["outcomes_min_n"]))
    h2h = fit_h2h(use, int(hh["skill_min_n"]))
    cmin, clo, chi = _corner_cfg(params)
    corners = fit_corners_var_ratio(rows, cmin, clo, chi)
    selection = selection_backtest.backtest(rows, params, state=prev_state,
                                            source_sha256=selection_backtest.rows_sha256(rows))
    flip = gate_flip_backtest.backtest(rows, params, _prev_flip_approved(prev_state))
    promotion = auto_gates.build_block(rows, params)
    if (not recal and benter is None and h2h is None and corners is None and selection is None
            and flip is None and promotion is None):
        return None
    state: dict[str, Any] = {
        "version": params.get("METHOD_VERSION"),
        "fitted_at": fitted_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "n_by_class": n_by_class(rows),
    }
    if recal:
        state["recalibration"] = recal
    if benter is not None:
        state["benter"] = benter
    if h2h is not None:
        state["h2h"] = h2h
    if corners is not None:
        state["corners_var_ratio"] = corners
    if selection is not None:
        state["selection_backtest"] = selection
    if flip is not None:
        state["ev_gate_flip"] = flip
    if promotion is not None:
        state["market_promotion"] = promotion
    return state


def write_state(state: dict, path: Path = STATE_PATH) -> bool:
    """Atomic write; skipped (returns False) when the fit is unchanged except `fitted_at`."""
    path = Path(path)
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = None
        if isinstance(old, dict):
            strip = lambda d: {k: v for k, v in d.items() if k != "fitted_at"}  # noqa: E731
            if strip(old) == strip(state):
                return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return True


def _read_state(path: Path) -> Optional[dict]:
    """The state file as the engine sees it (None when absent or unreadable)."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Fit contract/method_state.json from settled outcomes")
    ap.add_argument("--outcomes", "--learning-store", default=str(learning.OUTCOMES_PATH), dest="outcomes")
    ap.add_argument("--params", default=str(PARAMS_PATH))
    ap.add_argument("--state", "--state-out", default=str(STATE_PATH), dest="state")
    ap.add_argument("--audit-log", default=str(auto_gates.AUDIT_PATH),
                    help="append-only JSONL of every auto-gate evaluation")
    ap.add_argument("--dry-run", action="store_true", help="fit and print, write nothing")
    args = ap.parse_args(argv)

    params = json.loads(Path(args.params).read_text(encoding="utf-8"))
    rows = learning.load_outcomes(Path(args.outcomes))
    use = fit_rows(rows)
    print(f"[fit] {len(rows)} outcome rows, {len(use)} usable (outcome 1/0, non-restricted); "
          f"n_by_class={n_by_class(rows)}")
    old_state = _read_state(Path(args.state))
    state = fit_state(rows, params, prev_state=old_state)
    if not args.dry_run:      # audit the engine-visible decision (an unwritten fit leaves the old state in force)
        for rec in auto_gates.evaluate(old_state, state if state is not None else old_state, rows, params,
                                       path=Path(args.audit_log)):
            print(f"[auto-gates] {rec['gate']}: {json.dumps(rec['decision'])} "
                  f"({'TRANSITION from ' + json.dumps(rec['previous']) + ' - ' if rec['transition'] else ''}{rec['reason']})")
    if state is None:
        rc = params["recalibration"]["outcomes_min_n"]
        print(f"[fit] no component reaches its threshold (recalibration n>={rc} per class, "
              f"benter n>={params['benter']['outcomes_min_n']}, h2h n>={params['h2h']['skill_min_n']}, "
              f"corners n>={_corner_cfg(params)[0]}) "
              "- nothing written; engines stay on interim behaviour")
        return 0
    print("[fit] " + json.dumps({k: v for k, v in state.items() if k not in ("fitted_at", "ev_gate_flip")}))
    print(gate_flip_backtest.summary_line(state.get("ev_gate_flip")))
    if args.dry_run:
        print("[fit] dry-run: not written")
        return 0
    wrote = write_state(state, Path(args.state))
    print(f"[fit] {'wrote' if wrote else 'unchanged, kept'} {args.state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
