"""Replay one day's board from its ARCHIVED sidecar, in two arms (plan L1b, 2026-10-17).

  python tools/replay_board.py --date 2026-10-18 --arm A
  python tools/replay_board.py --date 2026-10-18 --arm B --state .tmp/learning_staging/method_state.json

Why this exists: the daily scrape overwrites ``.tmp/fixtures/sportybet_today.json``, so before
2026-10-17 a past board could not be rebuilt (10-13..10-15 sidecars are gone). The pipeline now
keeps ``.tmp/fixtures/archive/sportybet_<date>.json.gz`` + ``.sha256`` (``archiveSidecar`` in
packages/runtime/src/engineSeam.ts). This tool refuses to replay unless the archived bytes hash to
the ``sidecarSha256`` recorded in ``.tmp/oracle_engine/inputs_<date>.json`` (override only with
``--allow-sha-mismatch``, and the output then says so).

Arms
  A  shipped behaviour (the contract as it is; ``ev_gate_flip_approved`` false).
  B  the staged ``method_state.json`` (``--state``) with ``ev_gate_flip_approved`` forced true
     IN MEMORY, for this process only. Nothing is written to ``contract/`` and the live
     ``.tmp/learning`` is never touched.

The analyst (Opus veto review) is always ``off`` so the two arms are deterministic and comparable.
Output goes to ``--out-dir`` (default: a scratch dir under .tmp/replay_board/), never to
``.tmp/oracle_engine/``. One markdown row (and ``--json``) is printed: picks, legs per slip,
display-stake total, ``ev_gate_source_used``, and verifier parity (exact / list of diffs).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.oracle_engine import directive_select, run as engine_run  # noqa: E402


class ReplayError(Exception):
    pass


def _sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def load_archived_sidecar(root: Path, date: str, inputs: dict, allow_mismatch: bool) -> tuple[bytes, list[str]]:
    """Archived sidecar bytes + warnings. Raises ReplayError if missing or not the bytes the
    engine originally read."""
    arch = root / ".tmp" / "fixtures" / "archive"
    gz = arch / f"sportybet_{date}.json.gz"
    if not gz.exists():
        raise ReplayError(f"no archived sidecar for {date}: {gz} (archiving starts 2026-10-17; "
                          "earlier days cannot be replayed exactly)")
    data = gzip.decompress(gz.read_bytes())
    got = _sha256(data)
    warns: list[str] = []
    side = arch / f"sportybet_{date}.sha256"
    if side.exists() and side.read_text(encoding="utf-8").strip() != got:
        raise ReplayError(f"{gz.name} is corrupt: bytes hash {got[:12]} != recorded {side.name}")
    want = inputs.get("sidecarSha256")
    if want and want != got:
        msg = f"archived sidecar sha {got[:12]} != inputs sidecarSha256 {str(want)[:12]}"
        if not allow_mismatch:
            raise ReplayError(msg + " (pass --allow-sha-mismatch to replay anyway)")
        warns.append("SHA MISMATCH ALLOWED: " + msg)
    elif not want:
        warns.append("inputs file records no sidecarSha256; identity not proven")
    return data, warns


def summarize(method: dict) -> dict:
    slips = method.get("slips") or {}
    stake = 0.0
    picks = 0
    for rec in method.get("records") or []:
        pk = rec.get("pick") if isinstance(rec, dict) else None
        if isinstance(pk, dict):
            picks += 1
            s = pk.get("stake_pct")
            if isinstance(s, (int, float)) and not isinstance(s, bool):
                stake += float(s)
    census = method.get("census") or {}
    return {
        "picks": picks,
        "legs": {k: len(v) for k, v in slips.items() if isinstance(v, list)},
        "stake_pct_total": round(stake, 3),
        "ev_gate_source_used": (method.get("method") or {}).get("ev_gate_source_used")
        or census.get("ev_gate_source_used"),
        "benter": method.get("benter"),
    }


def run_arm(root: Path, date: str, arm: str, state: Path | None, out_dir: Path,
            allow_mismatch: bool, inputs_path: Path | None = None) -> dict:
    inputs_path = inputs_path or root / ".tmp" / "oracle_engine" / f"inputs_{date}.json"
    if not inputs_path.exists():
        raise ReplayError(f"missing {inputs_path}")
    inputs = json.loads(inputs_path.read_text(encoding="utf-8"))
    data, warns = load_archived_sidecar(root, date, inputs, allow_mismatch)
    now = inputs.get("nowUtc")
    if not now:
        raise ReplayError("inputs file has no nowUtc (the pinned analysis clock)")
    arm_dir = out_dir / f"arm_{arm}"
    arm_dir.mkdir(parents=True, exist_ok=True)
    # the engine/verifier pick the reader by suffix: keep a gzip payload as .gz
    gzipped = data[:2] == bytes([0x1F, 0x8B])
    sidecar = arm_dir / ("sidecar.json.gz" if gzipped else "sidecar.json")
    sidecar.write_bytes(data)

    saved_path = directive_select.METHOD_STATE_PATH
    saved_flag = directive_select._BENTER.get("ev_gate_flip_approved")
    try:
        if arm == "B":
            if state is None or not state.exists():
                raise ReplayError("arm B needs --state <staged method_state.json>")
            directive_select.METHOD_STATE_PATH = state
            directive_select._BENTER["ev_gate_flip_approved"] = True   # in memory only
        res = engine_run.run(date, inputs_path, sidecar, now, arm_dir, analyst="off")
    finally:
        directive_select.METHOD_STATE_PATH = saved_path
        if saved_flag is None:
            directive_select._BENTER.pop("ev_gate_flip_approved", None)
        else:
            directive_select._BENTER["ev_gate_flip_approved"] = saved_flag
    if res.get("exit") != 0:
        raise ReplayError(f"engine exit {res.get('exit')} for arm {arm}")
    method_path = arm_dir / f"method_{date}.json"
    if not method_path.exists():
        raise ReplayError(f"engine wrote no {method_path.name}")
    method = json.loads(method_path.read_text(encoding="utf-8"))
    out = summarize(method)
    out.update({"date": date, "arm": arm, "warnings": warns, "method_path": str(method_path),
                "parity": verifier_parity(method_path, sidecar, now, arm_dir / "verify.json")})
    return out


def verifier_parity(method_path: Path, sidecar: Path, now: str, out: Path) -> str:
    """Run the independent verifier on the arm's method file.

    Returns one of:
      * ``"exact"`` — every pick PASSED (``ALL CHECKS PASS``),
      * ``"labelled: SAFETY_ONLY=n"`` — zero alerts and zero drops, but ``n`` legs
        ship labelled because the second pricer cannot price them (on the
        2026-10-18 replay: three AH rungs at ±1.0/±1.5, past the money-line
        equivalence the verifier does implement). [2026-10-23] This used to read
        as ``DIFF``: `all_checks_pass` requires PASS == total, so a labelled leg
        — which is the *documented* answer for a family the verifier cannot
        price — made the replay look like a disagreement when the verifier had
        raised no alert at all.
      * ``"DIFF: <first lines>"`` — anything else.
    """
    import re
    import subprocess
    cp = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tools.oracle_verify", "--slate", str(method_path),
         "--sidecar", str(sidecar), "--now", now, "--out", str(out)],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    text = cp.stdout + cp.stderr
    if cp.returncode == 0 and "ALL CHECKS PASS" in cp.stdout:
        return "exact"
    summary = re.search(r"PASS=(\d+) DROP=(\d+) SAFETY_ONLY=(\d+)", text)
    if "ALERT " not in text and summary and int(summary.group(2)) == 0:
        return f"labelled: SAFETY_ONLY={summary.group(3)}"
    tail = [ln for ln in text.splitlines() if ln.strip()][-3:]
    return "DIFF: " + " | ".join(tail)


def to_markdown(r: dict) -> str:
    legs = ", ".join(f"{k}={v}" for k, v in r["legs"].items())
    return (f"| {r['date']} | {r['arm']} | {r['picks']} | {legs} | {r['stake_pct_total']} | "
            f"{r['ev_gate_source_used']} | {r['parity']} |")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--date", required=True)
    ap.add_argument("--arm", choices=("A", "B"), required=True)
    ap.add_argument("--state", type=Path, default=None, help="staged method_state.json (arm B)")
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--inputs", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--allow-sha-mismatch", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    out_dir = a.out_dir or a.root / ".tmp" / "replay_board" / a.date
    try:
        r = run_arm(a.root, a.date, a.arm, a.state, out_dir, a.allow_sha_mismatch, a.inputs)
    except ReplayError as e:
        print(f"replay_board: {e}", file=sys.stderr)
        return 2
    print(json.dumps(r, indent=1) if a.json else to_markdown(r))
    for w in r["warnings"]:
        print("WARNING:", w, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
