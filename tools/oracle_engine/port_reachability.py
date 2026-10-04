"""[2026-10-03 P0] REACHABILITY PASS over the plan §4.1 "not ported" list.

The plan says those TS modules are unreachable from `runSelectionV3` under
defaults and asks P0 to CONFIRM that and record it. This script resolves each
candidate's real call sites and prints them, so the doc below is a reading of
the code rather than an assumption.

Run: python tools/oracle_engine/port_reachability.py
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "packages" / "engine" / "src"

# symbol -> what the plan claims about it
CANDIDATES = {
    "selectLumpedSlate": "legacy fill + its tally / familyLadder re-seat",
    "buildBoardPolicyCensus": "selectionPolicyV2 (shadow census only)",
    "applySkewShrink": "skewShrink",
    "finishingRegression": "finishingRegression",
    "refereeCardsShadow": "refereeCardsShadow",
    "classifyCompetition": "doctrineLayer (forecastability/competition)",
    "classifyFixture": "manualMethodLayer",
    "EP2_BOARD_N_DEFAULT": "episode2Laws",
    "rankMarket": "patterns trap-ranking",
    "GBMTilt": "ratings tilt / GBM blend",
}

DEF_RE = re.compile(r"(?:function|const)\s+(\w+)")


def call_sites(symbol: str) -> list[str]:
    """Every line that DEFINES or CALLS `symbol`, across the engine src."""
    out: list[str] = []
    word = re.compile(rf"\b{re.escape(symbol)}\b")
    for path in sorted(ENGINE.rglob("*.ts")):
        rel = path.relative_to(ROOT).as_posix()
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not word.search(line):
                continue
            stripped = line.strip()
            kind = "def" if DEF_RE.search(line) else "ref"
            out.append(f"{kind:3} {rel}:{n}  {stripped[:110]}".encode("ascii", "replace").decode())
    return out


def main() -> None:
    for symbol, note in CANDIDATES.items():
        sites = call_sites(symbol)
        print(f"\n=== {symbol}  ({note}) — {len(sites)} site(s)")
        for s in sites:
            print("   ", s)


if __name__ == "__main__":
    main()
