"""One-shot runner for the ORACLE goals scan.

Usage:  python scripts/run_goals_scan.py

Steps
  1. extract  - flatten the HTML payload into one JSON record per fixture
  2. profile  - build the rolling competition profile and the market home share
  3. model    - fit the market ladder, estimate lambda, price O1.5 / O2.5 / AO3.0
  4. report   - write Markdown, HTML and CSV
  5. mustbet  - apply the v4 gates and write the must-bet pack
  6. guard    - fail the run if any pack fixture is not on the slate
  7. validate - check the probability invariants and the calibration
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STEPS = [
    ("extract", "oracle_extract_main.py"),
    ("profile", "oracle_goals_model.py"),
    ("model", "oracle_goals_driver.py"),
    ("report", "oracle_goals_report3.py"),
    ("mustbet", "oracle_goals_mustbet4.py"),
    ("write-pack", "oracle_goals_mustbet_write.py"),
    ("guard", "oracle_goals_pack_guard.py"),
    ("validate", "oracle_goals_validate.py"),
    ("post-mortem", "oracle_goals_postmortem.py"),
]


def main():
    for name, script in STEPS:
        print(f"\n=== {name}: {script} ===", flush=True)
        r = subprocess.run([sys.executable, os.path.join(HERE, script)],
                           cwd=os.path.dirname(HERE), capture_output=True, text=True)
        tail = (r.stdout or "").strip().splitlines()
        for line in tail[-14:]:
            print("   ", line)
        if r.returncode != 0:
            print((r.stderr or "").strip()[-1500:])
            raise SystemExit(f"step {name} failed with code {r.returncode}")
    print("\nAll steps completed.")


if __name__ == "__main__":
    main()
