"""[2026-11-23 Issue 4] Google AI Mode last tier for platform predictions: the
answer parser and the no-key / --via routing. No browser: the scrape is faked."""
import json
import sys

try:
    import scrape_platform_predictions as spp
except ImportError:  # repo root on sys.path instead of tools/
    from tools import scrape_platform_predictions as spp

PROSE = (
    "Here is what the sites say. Forebet predicts an Arsenal win with over 2.5 goals "
    "and both teams to score. PredictZ: draw 1-1, under 2.5. Sports Mole expects an "
    "Arsenal win, BTTS: no. WhoScored has no preview yet."
)


def test_prose_answer_yields_only_platforms_with_a_lean():
    rows = spp.parse_aimode_predictions(PROSE, "Arsenal", "Chelsea")
    by = {r["platform"]: r for r in rows}
    assert set(by) == {"Forebet", "PredictZ", "Sports Mole"}  # WhoScored: no lean, dropped
    assert by["Forebet"] == {
        "platform": "Forebet", "pred1x2": "H", "ou25Lean": "over", "bttsLean": "yes",
        "via": "google_ai_mode",
    }
    assert by["PredictZ"]["pred1x2"] == "D" and by["PredictZ"]["ou25Lean"] == "under"
    assert by["Sports Mole"]["bttsLean"] == "no"


def test_echoed_query_is_never_read_as_an_answer():
    query = spp._aimode_query("Arsenal", "Chelsea", "Premier League", "2026-11-23")
    assert spp.parse_aimode_predictions(query, "Arsenal", "Chelsea") == []  # query alone: nothing invented
    rows = spp.parse_aimode_predictions(f"AI Mode\n{query}\nSearch results\n{PROSE}", "Arsenal", "Chelsea")
    by = {r["platform"]: r for r in rows}
    assert set(by) == {"Forebet", "PredictZ", "Sports Mole"}  # the real answer rows, not query windows
    assert by["Forebet"]["ou25Lean"] == "over" and by["PredictZ"]["pred1x2"] == "D"
    assert by["Sports Mole"] == {"platform": "Sports Mole", "pred1x2": "H", "bttsLean": "no", "via": "google_ai_mode"}


def test_json_answer_is_read_strictly_first():
    text = 'x {"predictions": [{"platform": "Forebet", "pred1x2": "A"}]} y'
    assert spp.parse_aimode_predictions(text, "A", "B") == [{"platform": "Forebet", "pred1x2": "A"}]


def test_empty_answer_is_empty_never_invented():
    assert spp.parse_aimode_predictions("", "A", "B") == []
    assert spp.parse_aimode_predictions("No predictions found.", "A", "B") == []


def _sidecar(tmp_path, monkeypatch):
    monkeypatch.setattr(spp, "ROOT", tmp_path)
    p = tmp_path / ".tmp" / "fixtures" / "sportybet_today.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"events": [{"home": "Arsenal", "away": "Chelsea", "league": "EPL"}]}),
                 encoding="utf-8")


def test_missing_key_falls_to_ai_mode_and_writes_the_cache(tmp_path, monkeypatch):
    _sidecar(tmp_path, monkeypatch)
    monkeypatch.setattr(spp, "_load_env", lambda: {})
    seen = {}

    def fake(events, cache, date_str, budget_s):
        seen["budget"] = budget_s
        return {"arsenal|chelsea": [{"platform": "Forebet", "pred1x2": "H"}] * 2}

    monkeypatch.setattr(spp, "scrape_via_google_ai_mode", fake)
    monkeypatch.setattr(sys, "argv", ["x", "2026-11-23", "--budget-s", "90"])
    spp.main()
    out = json.loads((tmp_path / ".tmp" / "platform_preds" / "2026-11-23.json").read_text(encoding="utf-8"))
    assert list(out) == ["arsenal|chelsea"]
    assert seen["budget"] == 90.0


def test_ai_mode_with_nothing_found_writes_no_file(tmp_path, monkeypatch):
    _sidecar(tmp_path, monkeypatch)
    monkeypatch.setattr(spp, "_load_env", lambda: {"PERPLEXITY_API_KEY": "k"})
    monkeypatch.setattr(spp, "scrape_via_google_ai_mode", lambda *a: {})
    monkeypatch.setattr(sys, "argv", ["x", "2026-11-23", "--via", "google-ai-mode"])
    spp.main()
    assert not (tmp_path / ".tmp" / "platform_preds" / "2026-11-23.json").exists()
