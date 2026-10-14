"""[2026-10-14 G-live] Proof that wiring ORACLE_PRICE_INTEGRITY /
ORACLE_TAIL_XG_GUARD into the Python slate is board-neutral.

``run.py`` stamps ``result["priceIntegrityMode"]`` / ``result["nullMapMode"]``
from env (house tri-state law; default shadow). Nothing on the Python path
consumes those modes for selection (the census only lists fixture keys; the
pre-ship audit enforces its own stale-price rules), so shadow-vs-on replays
must ship identical boards. The only allowed delta is the census ``mode``
field itself. ORACLE_DIVERGENCE (G2) is intentionally untouched: shadow by
design, never a pricer.
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest

from tools.oracle_engine import golden
from tools.oracle_engine import run as R

DATE = golden.GOLDEN_DATE
NOW = golden.GOLDEN_NOW_UTC
SIDECAR = str(golden.GOLDEN_SIDECAR_PATH)


@pytest.mark.parametrize(("raw", "want"), [
    ("on", "on"), ("ON", "on"), (" on ", "on"),
    ("shadow", "shadow"), ("off", "off"),
    ("", "shadow"), ("live", "shadow"), ("yes", "shadow"),
])
def test_tri_state_env_law(monkeypatch: pytest.MonkeyPatch, raw: str, want: str) -> None:
    monkeypatch.setenv("ORACLE_PRICE_INTEGRITY", raw)
    assert R._tri_state("ORACLE_PRICE_INTEGRITY") == want


def _run(out: Path) -> dict:
    buf = io.StringIO()
    res = R.run(DATE, out / "absent_inputs.json", SIDECAR, NOW, out,
                analyst="off", stdout=buf)
    assert res["exit"] == 0, buf.getvalue()[-2000:]
    return res["slate"]


def _boards(slate: dict) -> list:
    return [slate["selectedTop39"], slate["top39"]]


def test_golden_shadow_vs_on_boards_identical(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORACLE_PRICE_INTEGRITY", "shadow")
    monkeypatch.setenv("ORACLE_TAIL_XG_GUARD", "shadow")
    shadow = _run(tmp_path / "shadow")
    monkeypatch.setenv("ORACLE_PRICE_INTEGRITY", "on")
    monkeypatch.setenv("ORACLE_TAIL_XG_GUARD", "on")
    live = _run(tmp_path / "live")
    assert _boards(live) == _boards(shadow)
    assert live["priceIntegrityCensus"]["mode"] == "on"
    assert live["nullMapCensus"]["mode"] == "on"
    assert shadow["priceIntegrityCensus"]["mode"] == "shadow"
    assert shadow["nullMapCensus"]["mode"] == "shadow"
