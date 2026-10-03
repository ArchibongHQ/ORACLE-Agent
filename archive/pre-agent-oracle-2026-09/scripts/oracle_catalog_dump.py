"""Dump the full market catalog (id -> name/specifier/outcomes) from today's sidecar.

Independent analysis helper for the 2026-09-27 slate. Read-only.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "ORACLE Agent" / ".tmp" / "fixtures" / "sportybet_today.json"
OUT = ROOT / "scripts" / "oracle_catalog_20260927.txt"


def main() -> int:
    data = json.loads(SIDECAR.read_text(encoding="utf-8"))
    events = data["events"]
    cat: dict[tuple, dict] = {}
    for ev in events:
        for m in (ev.get("odds") or {}).get("allMarkets") or []:
            key = (m.get("id"), m.get("name"), m.get("group"))
            entry = cat.setdefault(
                key,
                {
                    "n": 0,
                    "specs": collections.Counter(),
                    "oc": collections.Counter(),
                },
            )
            entry["n"] += 1
            entry["specs"][m.get("specifier")] += 1
            entry["oc"][tuple(sorted((o.get("desc") or "") for o in (m.get("outcomes") or [])))] += 1

    lines = []
    for (mid, name, grp), entry in sorted(cat.items(), key=lambda kv: -kv[1]["n"]):
        specs = [s for s, _ in entry["specs"].most_common(10)]
        ocs = [(list(o), n) for o, n in entry["oc"].most_common(2)]
        lines.append(f"{entry['n']}|{mid}|{name}|{grp}|specs={specs}|oc={ocs}")
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"market rows: {len(lines)} -> {OUT}")
    print(f"events: {len(events)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
