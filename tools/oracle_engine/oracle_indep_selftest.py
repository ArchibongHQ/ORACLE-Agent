"""Smoke-test the independent model on a few sidecar fixtures (sanity gates)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from . import oracle_indep_markets as mk  # noqa: E402
from . import oracle_indep_run as run  # noqa: E402
from .oracle_indep_model import (  # noqa: E402
    build_grid,
    cards_model,
    corner_model,
    estimate_lambdas,
    tot_ou,
)
from .oracle_indep_markets import corner_grids  # noqa: E402

SIDECAR = HERE.parents[0] / "ORACLE Agent" / ".tmp" / "fixtures" / "sportybet_today.json"


def main() -> int:
    data = json.loads(SIDECAR.read_text(encoding="utf-8"))
    events = data["events"]
    checks = 0
    print(f"events={len(events)} sidecarDate={data.get('date')} scraped={data.get('scraped_at')}")
    for ev in events[:6] + events[100:104] + events[-4:]:
        lams = estimate_lambdas(ev)
        g = build_grid(lams)
        r = mk._result_of(g.ft)
        s = sum(r)
        o2, u2, p2 = tot_ou(g.ft, 2.5)
        o15, u15, p15 = tot_ou(g.ft, 1.5)
        o3, u3, p3 = tot_ou(g.ft, 3.5)
        by, bn = mk.btts(g.ft)
        print(f"\n{ev['home']} v {ev['away']} [{ev['league']}] {ev['kickoff_utc']}")
        print(f"  lambda H {lams['lh']:.2f} / A {lams['la']:.2f} total {lams['mu']:.2f} "
              f"htShare {lams['ht_share']:.2f} agree {lams['agreement']:.2f} "
              f"sources={list(lams['sources'])}")
        print(f"  1X2 sum={s:.4f} H {r[0]:.3f} D {r[1]:.3f} A {r[2]:.3f}")
        print(f"  O/U1.5 {o15:.3f}/{u15:.3f}  O/U2.5 {o2:.3f}/{u2:.3f}  O/U3.5 {o3:.3f}/{u3:.3f}")
        print(f"  BTTS {by:.3f}/{bn:.3f}  half grids: 1H sum {sum(g.h1.values()):.4f} "
              f"2H sum {sum(g.h2.values()):.4f} cells {len(g.cells)}")
        cm = corner_model(ev)
        print(f"  corners H {cm['lh']:.2f} / A {cm['la']:.2f}  cards {cards_model(ev)['lam_total']:.2f}")
        # cross-market consistency probe on a quoted 1X2 market
        ms = (ev.get("odds") or {}).get("allMarkets") or []
        for m in ms:
            if str(m.get("id")) == "1":
                descs = [o["desc"] for o in m["outcomes"]]
                pr = mk.price_market("1", None, descs, g, cm, corner_grids(cm), cards_model(ev), (ev["home"], ev["away"]))
                q = [(o["desc"], o["odds"]) for o in m["outcomes"]]
                print(f"  quoted 1X2 {q}")
                print(f"  priced 1X2 {[(k, round(v[0], 3)) for k, v in pr.items()]}")
                checks += 1
                break
    print(f"\nmodel checks executed: {checks}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
