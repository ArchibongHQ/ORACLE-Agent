"""CLI (spec §11).

  python -m tools.oracle_verify --slate S.json --sidecar SC.json[.gz] --now ISO [--profile normative|reference] [--out V.json]
  python -m tools.oracle_verify derive --sidecar SC.json[.gz] --now ISO [--profile ...] [--out picks.json] [--no-candidates]

Exit code: verify -> 0 when ALL CHECKS PASS, 1 otherwise; derive -> 0.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from . import checks, method
from .data import PROFILES, load_json_any, load_params


def _dump(obj, path):
    text = json.dumps(obj, indent=1, default=float)
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text + "\n")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = "verify"
    if argv and argv[0] in ("derive", "verify"):
        cmd = argv.pop(0)
    ap = argparse.ArgumentParser(prog="python -m tools.oracle_verify " + cmd)
    if cmd == "verify":
        ap.add_argument("--slate", required=True)
    ap.add_argument("--sidecar", required=True)
    ap.add_argument("--now", required=True, help="pinned analysis clock, ISO-8601 UTC")
    ap.add_argument("--profile", choices=PROFILES, default="normative")
    ap.add_argument("--params", default=None)
    ap.add_argument("--out", default=None)
    if cmd == "derive":
        ap.add_argument("--no-candidates", action="store_true")
    a = ap.parse_args(argv)

    t0 = time.perf_counter()
    P = load_params(a.params)
    sidecar = load_json_any(a.sidecar)
    if cmd == "derive":
        d = method.derive(sidecar, P, a.profile, a.now)
        _dump(method.to_output(d, P, include_candidates=not a.no_candidates), a.out)
        c = d["calibration"]
        print(f"derive[{a.profile}] cal=({c['H']}, {c['rho']}, {c['S']}) census={d['census']} "
              f"in {time.perf_counter() - t0:.2f}s", file=sys.stderr)
        return 0
    slate = load_json_any(a.slate)
    v = checks.verify(slate, sidecar, P, a.now, a.profile)
    _dump(v, a.out)
    s = v["summary"]
    for al in v["alerts"]:
        print("ALERT " + al, file=sys.stderr)
    print(f"verify[{a.profile}] mode={v['mode']} PASS={s['PASS']} DROP={s['DROP']} SAFETY_ONLY={s['SAFETY_ONLY']} "
          f"in {time.perf_counter() - t0:.2f}s", file=sys.stderr)
    if v["all_checks_pass"]:
        print("ALL CHECKS PASS")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
