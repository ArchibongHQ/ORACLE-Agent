"""[2026-11-23 fix plan findings E/F] Google-AI-Mode xG slot order and the
`fetched_at` staleness rule. Pure functions, no network, no browser."""
import json
import re

try:
    import build_xg_table as bxt
    from xg_funnel import order_xg_fallback_slots, xg_refresh_need
except ImportError:  # repo root on sys.path instead of tools/
    from tools import build_xg_table as bxt
    from tools.xg_funnel import order_xg_fallback_slots, xg_refresh_need

TODAY = "2026-11-23"
JUNIOR = re.compile(r"\b(u\d{1,2}|women|reserves?)\b", re.IGNORECASE).search
SRL = re.compile(r"\bsrl\b", re.IGNORECASE).search


def test_refresh_need_rules():
    assert xg_refresh_need(None, TODAY) == "missing"
    assert xg_refresh_need({"xgf": 1.0, "src": "gismo-proxy"}, TODAY) == "missing"
    assert xg_refresh_need({"xgf": 1.0, "src": "understat"}, TODAY) is None
    assert xg_refresh_need({"xgf": 1.0, "src": "google_ai"}, TODAY) == "stale"  # undated
    assert xg_refresh_need({"src": "fotmob", "fetched_at": "2026-11-01"}, TODAY) == "stale"
    assert xg_refresh_need({"src": "google_ai", "fetched_at": "2026-11-09"}, TODAY) is None  # 14 d


def test_slot_order_today_missing_then_stale_then_tomorrow_then_rest():
    table = {
        "stale fc": {"xgf": 1.0, "src": "google_ai", "fetched_at": "2026-10-01"},
        "fresh fc": {"xgf": 1.0, "src": "google_ai", "fetched_at": "2026-11-22"},
        "covered rest": {"xgf": 1.0, "src": "understat"},
    }
    today = [
        {"home": "Stale FC", "away": "Missing Poor", "league": "Liga", "marketCount": 10},
        {"home": "Missing Rich", "away": "Fresh FC", "league": "Liga", "marketCount": 900},
        {"home": "Missing Women", "away": "SRL Bot", "league": "Women League", "marketCount": 999},
    ]
    tomorrow = [{"home": "Tomorrow FC", "away": "Missing Poor", "league": "Cup"}]
    rest = ["Zeta Rest", "Alpha Rest", "Covered Rest", "Missing Rich"]

    order, counts = order_xg_fallback_slots(
        table, TODAY, today, tomorrow, rest, skip=SRL, junior=JUNIOR
    )

    assert order == [
        "Missing Rich",  # senior, data-rich
        "Missing Poor",  # senior, thin
        "Missing Women",  # women after seniors, even when data-rich
        "Stale FC",  # bucket 2
        "Tomorrow FC",  # bucket 3 (Missing Poor already queued)
        "Alpha Rest",  # bucket 4, A->Z, covered teams dropped
        "Zeta Rest",
    ]
    assert counts == {"today_missing": 3, "today_stale": 1, "tomorrow": 1, "other": 2}


def test_statscoverage_flags_beat_market_count_for_richness():
    today = [
        {"home": "Few Flags", "away": "x1", "statscoverage": {"a": True}, "marketCount": 999},
        {"home": "Many Flags", "away": "x2", "statscoverage": {"a": True, "b": True, "c": 1}},
    ]
    order, _ = order_xg_fallback_slots({}, TODAY, today)
    assert order.index("Many Flags") < order.index("Few Flags")


def _run_build(tmp_path, monkeypatch, fotmob, ai_mode):
    monkeypatch.setattr(bxt.sys, "argv", ["build_xg_table.py"])
    xg_dir = tmp_path / ".tmp" / "xg"
    xg_dir.mkdir(parents=True)
    monkeypatch.setattr(bxt, "XG_DIR", xg_dir)
    monkeypatch.setattr(bxt, "OUTPUT_PATH", xg_dir / "team_xg_table.json")
    monkeypatch.setattr(bxt, "FBREF_CSV", tmp_path / "no_fbref.csv")
    monkeypatch.setattr(bxt, "build_table", lambda window: {})
    (xg_dir / "fotmob_xg.json").write_text(json.dumps(fotmob), encoding="utf-8")
    (xg_dir / "sofascore_xg.json").write_text("{}", encoding="utf-8")
    (xg_dir / "ai_mode_xg.json").write_text(json.dumps(ai_mode), encoding="utf-8")
    bxt.main()
    return json.loads((xg_dir / "team_xg_table.json").read_text(encoding="utf-8"))


def test_dated_ai_mode_row_replaces_a_stale_fotmob_row_only(tmp_path, monkeypatch):
    from datetime import date

    today = date.today().isoformat()
    table = _run_build(
        tmp_path,
        monkeypatch,
        fotmob={
            "stale fc": {"xgf": 1.0, "src": "fotmob"},  # undated = stale
            "fresh fc": {"xgf": 1.0, "src": "fotmob", "fetched_at": today},
        },
        ai_mode={
            "stale fc": {"xgf": 2.0, "src": "google_ai", "fetched_at": today},
            "fresh fc": {"xgf": 2.0, "src": "google_ai", "fetched_at": today},
        },
    )
    assert table["stale fc"]["src"] == "google_ai"
    assert table["fresh fc"]["src"] == "fotmob"
