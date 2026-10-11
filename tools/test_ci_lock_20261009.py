"""CI lock (owner decision D20e-4): the analysis engine and the independent
verifier must produce identical picks on the frozen 2026-10-09 fixture.

Both are run through their CLIs so neither imports the other.
"""
import gzip
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
FIX = REPO / "docs/evidence/directive/2026-10-09"
SIDECAR = FIX / "sportybet_sidecar_2026-10-09.json.gz"
NOW = "2026-10-09T14:25:00Z"
TOL = 1e-9


@pytest.fixture(scope="module")
def sidecar_json(tmp_path_factory):
    out = tmp_path_factory.mktemp("sc") / "sportybet_2026-10-09.json"
    with gzip.open(SIDECAR, "rb") as src, open(out, "wb") as dst:
        shutil.copyfileobj(src, dst)
    return out


def _run(args):
    r = subprocess.run([sys.executable, *args], cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]


def _both(profile, sidecar_json, tmp_path):
    eng = tmp_path / "engine"
    _run(["-m", "tools.oracle_engine", "run", "--date", "2026-10-09", "--sidecar", str(sidecar_json),
          "--now", NOW, "--out", str(eng), "--analyst", "off", "--profile", profile])
    ver = tmp_path / "verify.json"
    _run(["-m", "tools.oracle_verify", "derive", "--sidecar", str(sidecar_json), "--now", NOW,
          "--profile", profile, "--out", str(ver)])
    return json.loads((eng / "method_2026-10-09.json").read_text()), json.loads(ver.read_text())


def _picks(o):
    out = {}
    for r in o["records"]:
        p = r.get("pick")
        if p and p.get("tier") in ("STRONG", "SUPPORTED"):
            out[r["eventId"]] = p
    return out


def _diff(e, v):
    lines = []
    E, V = _picks(e), _picks(v)
    for k in sorted(set(E) | set(V)):
        a, b = E.get(k), V.get(k)
        if a is None or b is None:
            lines.append(f"{k}: engine={a and (a['cat'], a['side'])} verifier={b and (b['cat'], b['side'])}")
            continue
        for f in ("cat", "side", "tier"):
            if a[f] != b[f]:
                lines.append(f"{k}: {f} engine={a[f]!r} verifier={b[f]!r}")
        for f in ("green", "opposing", "applicable"):
            if sorted(a[f]) != sorted(b[f]):
                lines.append(f"{k}: {f} engine={sorted(a[f])} verifier={sorted(b[f])}")
        for f in ("odds", "fair", "p", "edge"):
            if abs(a[f] - b[f]) > TOL:
                lines.append(f"{k}: {f} engine={a[f]} verifier={b[f]}")
    for c in ("H", "rho", "S"):
        if e["calibration"][c] != v["calibration"][c]:
            lines.append(f"calibration {c}: engine={e['calibration'][c]} verifier={v['calibration'][c]}")
    return lines


@pytest.mark.parametrize("profile", ["reference", "normative"])
def test_engine_and_verifier_pick_identically(profile, sidecar_json, tmp_path):
    e, v = _both(profile, sidecar_json, tmp_path)
    lines = _diff(e, v)
    assert not lines, "engine vs verifier disagree:\n" + "\n".join(lines)
    if profile == "normative":
        # Slip membership and order are part of the lock (reference GOALRICH is
        # cosmetic: the reference profile's token list exists only in the engine).
        for s, legs in e["slips"].items():
            ids_e = [x["eventId"] for x in legs]
            ids_v = [x["eventId"] for x in v["slips"][s]]
            assert ids_e == ids_v, f"slip {s} differs"
