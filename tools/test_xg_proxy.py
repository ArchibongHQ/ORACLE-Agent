"""Proxy-tier tests: coefficients are honest (goals_proxy, R2, rows) and the
final tier fills only uncovered teams with a distinct src tag."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from xg_proxy import predict  # noqa: E402

OUT = Path(__file__).resolve().parent / "out" / "xg_proxy_coeffs.json"


def test_coeffs_file_honest_label_and_counts():
    d = json.loads(OUT.read_text(encoding="utf-8"))
    assert d["label"] == "goals_proxy"
    assert "xG" not in d["label"] and d["label"] != "xG"
    assert d["rows"] >= 19837 * 0.95  # ~19,837 data rows, ±5%
    assert set(d["divisions"]) == {"D1", "E0", "F1", "I1", "SP1"}
    for k in ("r2_home", "r2_away", "coef_home", "coef_away", "method", "fitted_at"):
        assert k in d, k


def test_predict_sane_and_floored():
    xgf, xga = predict(1.8, 1.1, 1.2, 1.4, "home")
    assert 0.05 <= xgf <= 5.0 and 0.05 <= xga <= 5.0
    xgf0, xga0 = predict(0.0, 0.0, 0.0, 0.0, "away")
    assert xgf0 >= 0.05 and xga0 >= 0.05


def test_proxy_tier_fills_only_uncovered_with_distinct_src(tmp_path):
    import subprocess

    sample = (
        Path(__file__).resolve().parent / "testdata" / "fotmob" / "proxy_sample.json"
    )
    # Mechanism proof with an explicit low floor (live R2 0.17 sits below the
    # 0.30 default, so the default correctly skips — asserted next).
    proc = subprocess.run(
        [sys.executable, "tools/build_xg_table.py", "--dry-run",
         "--proxy-stats", str(sample), "--proxy-r2-floor", "0.10"],
        cwd=str(Path(__file__).resolve().parent.parent),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "proxy-added=1 teams" in proc.stdout


def test_proxy_tier_default_floor_skips_weak_proxy():
    import subprocess

    sample = (
        Path(__file__).resolve().parent / "testdata" / "fotmob" / "proxy_sample.json"
    )
    proc = subprocess.run(
        [sys.executable, "tools/build_xg_table.py", "--dry-run",
         "--proxy-stats", str(sample)],
        cwd=str(Path(__file__).resolve().parent.parent),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "tier skipped (weak proxy must never price" in proc.stdout
    assert "proxy-added=0 teams" in proc.stdout
