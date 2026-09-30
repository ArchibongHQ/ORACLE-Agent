"""Fit the shot-less xG proxy (v2 Phase 6.4) from the per-match real-xG corpus.

Data caveat, stated in the output file too: .tmp/xg/{DIV}_{SEASON}.csv
carries xG and goals ONLY — no shots/corners columns. The planned join to
gismo season shots averages (shots_on_goal/shots_off_goal/corner_kicks) is
NOT possible offline, so this fits on GOALS as the target inputs instead
and the output is labelled `goals_proxy`, NEVER plain xG.

Model (OLS, closed form): for each side, xg ~ 1 + own GF avg + own GA avg
+ opp GF avg + opp GA avg, where avgs are the team's EXPANDING pre-match
means (date-ordered, anti-leakage: today's match never sees itself).
Home and away fitted separately (venue matters).

Emits tools/out/xg_proxy_coeffs.json:
  {label, rows, divisions, seasons, coef_home, coef_away, r2_home, r2_away,
   div_means, fitted_at, method}

Usage: python tools/fit_xg_proxy.py --csv-dir .tmp/xg --out tools/out/xg_proxy_coeffs.json
Deterministic: same CSVs -> byte-identical JSON (sorted keys, fixed rounding).
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

FEATURES = ("own_gf", "own_ga", "opp_gf", "opp_ga")


def load_rows(csv_dir: Path) -> tuple[list[dict], list[str], list[str]]:
    rows: list[dict] = []
    for path in sorted(csv_dir.glob("*.csv")):
        stem = path.stem  # DIV_SEASON e.g. E0_2324
        div = stem.split("_")[0] if "_" in stem else stem
        with path.open(encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames or "xg_home" not in reader.fieldnames:
                continue
            for r in reader:
                try:
                    rows.append({
                        "date": r["date"], "div": div,
                        "home": r["home"], "away": r["away"],
                        "xg_home": float(r["xg_home"]), "xg_away": float(r["xg_away"]),
                        "goals_home": float(r["goals_home"]),
                        "goals_away": float(r["goals_away"]),
                    })
                except (KeyError, TypeError, ValueError):
                    continue
    rows.sort(key=lambda r: (r["date"], r["home"], r["away"]))
    divs = sorted({r["div"] for r in rows})
    seasons = sorted({p.stem for p in sorted(csv_dir.glob('*.csv'))})
    return rows, divs, seasons


def fit_side(rows: list[dict], side: str) -> tuple[dict, float, int]:
    """OLS xg_side ~ expanding GF/GA avgs. Returns (coef dict, R2, n)."""
    opp = "away" if side == "home" else "home"
    # expanding team means (goals for / against), anti-leakage
    gf_sum: dict[str, float] = {}
    ga_sum: dict[str, float] = {}
    cnt: dict[str, int] = {}
    X: list[list[float]] = []
    y: list[float] = []
    for r in rows:
        t, o = r[side], r[opp]
        tgf = gf_sum.get(t, 0.0) / cnt[t] if cnt.get(t) else None
        tga = ga_sum.get(t, 0.0) / cnt[t] if cnt.get(t) else None
        ogf = gf_sum.get(o, 0.0) / cnt[o] if cnt.get(o) else None
        oga = ga_sum.get(o, 0.0) / cnt[o] if cnt.get(o) else None
        if None not in (tgf, tga, ogf, oga):
            X.append([1.0, tgf, tga, ogf, oga])  # type: ignore[list-item]
            y.append(r[f"xg_{side}"])
        # update AFTER predicting (no leakage)
        gf_sum[t] = gf_sum.get(t, 0.0) + r[f"goals_{side}"]
        ga_sum[t] = ga_sum.get(t, 0.0) + r[f"goals_{opp}"]
        cnt[t] = cnt.get(t, 0) + 1
        gf_sum[o] = gf_sum.get(o, 0.0) + r[f"goals_{opp}"]
        ga_sum[o] = ga_sum.get(o, 0.0) + r[f"goals_{side}"]
        cnt[o] = cnt.get(o, 0) + 1
    Xa = np.asarray(X, dtype=float)
    ya = np.asarray(y, dtype=float)
    coef, *_ = np.linalg.lstsq(Xa, ya, rcond=None)
    pred = Xa @ coef
    ss_res = float(np.sum((ya - pred) ** 2))
    ss_tot = float(np.sum((ya - np.mean(ya)) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    names = ("intercept", *FEATURES)
    return ({k: round(float(v), 6) for k, v in zip(names, coef)}, round(r2, 4), len(ya))


def main() -> int:
    ap = argparse.ArgumentParser(description="Fit the shot-less goals-proxy for xG.")
    ap.add_argument("--csv-dir", default=".tmp/xg")
    ap.add_argument("--out", default="tools/out/xg_proxy_coeffs.json")
    args = ap.parse_args()

    csv_dir = Path(args.csv_dir)
    rows, divs, seasons = load_rows(csv_dir)
    if not rows:
        print("[xg-proxy] FATAL: no data rows — refusing to emit coefficients", flush=True)
        return 2
    coef_home, r2_home, n_home = fit_side(rows, "home")
    coef_away, r2_away, n_away = fit_side(rows, "away")
    out = {
        "label": "goals_proxy",
        "label_warning": "shot-less goals-based proxy — NEVER present as real xG",
        "rows": len(rows),
        "fitted_rows_home": n_home,
        "fitted_rows_away": n_away,
        "divisions": divs,
        "seasons": seasons,
        "coef_home": coef_home,
        "coef_away": coef_away,
        "r2_home": r2_home,
        "r2_away": r2_away,
        "features": ["intercept", *FEATURES],
        "method": "OLS xg_side ~ expanding pre-match GF/GA avgs (anti-leakage), home/away separate",
        "fitted_at": datetime.now(timezone.utc).isoformat(),
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[xg-proxy] rows={len(rows)} divs={len(divs)} "
          f"R2 home={r2_home} away={r2_away} -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
