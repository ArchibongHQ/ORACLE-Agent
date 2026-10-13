"""Tests for the gap-manifest enrichment invariant (tools/gap_manifest_watch.py).

The 2026-10-13 venueSplit defect (a hardcoded None on every fixture) is the
regression these tests pin: a field absent from EVERY analysed fixture must
raise a loud alert once it was present the day before, and history must
survive corrupt lines without ever blocking the check.
"""
from __future__ import annotations

import json

from tools import gap_manifest_watch as gm


def _board(tmp_path, analysed=4, manifest=None):
    """Write the board where the tool reads it: <root>/.tmp/top39_final_<date>.json."""
    doc = {"fixturesAnalyzed": analysed, "gapManifest": manifest if manifest is not None else []}
    p = tmp_path / ".tmp" / "top39_final_2026-10-14.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def test_tally_counts_and_percentages():
    manifest = [
        {"missing": ["h2h", "venueSplit"]},
        {"missing": ["venueSplit"]},
    ]
    t = gm.tally_gap_manifest(manifest, 4)
    assert t["venueSplit"] == {"missing": 2, "pct": 50.0}
    assert t["h2h"] == {"missing": 1, "pct": 25.0}
    assert t["form"] == {"missing": 0, "pct": 0.0}
    assert set(t) == set(gm.TRACKED)


def test_tally_zero_analysed_never_divides_by_zero():
    t = gm.tally_gap_manifest([], 0)
    assert all(v["pct"] == 0.0 for v in t.values())


def test_systematic_absence_alerts_only_against_a_cleaner_yesterday():
    prev = {"date": "2026-10-13", "tally": {"venueSplit": {"missing": 1, "pct": 25.0},
                                            "h2h": {"missing": 4, "pct": 100.0}}}
    cur = {"venueSplit": {"missing": 4, "pct": 100.0},  # NEW systematic
           "h2h": {"missing": 4, "pct": 100.0}}          # already systematic: no alert
    assert gm.new_systematic_absences(prev, cur) == ["venueSplit"]
    # No baseline day -> no alert (never cry wolf without a comparison point).
    assert gm.new_systematic_absences(None, cur) == []


def test_history_upsert_replaces_same_date_and_caps_depth():
    from datetime import date, timedelta
    base = date(2026, 6, 1)
    # 45 distinct valid dates, all older than the upserted one.
    rows = [{"date": (base + timedelta(days=i)).isoformat()} for i in range(45)]

    # Newer date appends; depth is capped and nothing is duplicated.
    out = gm.upsert_history(rows, {"date": "2026-10-13", "analysed": 4, "tally": {}})
    assert len(out) == gm.HISTORY_CAP
    assert out[-1]["date"] == "2026-10-13"
    assert sum(1 for r in out if r["date"] == "2026-10-13") == 1

    # An already-recorded date is replaced in place, never appended twice.
    # (Index 20 sits inside the 30-day cap; rows[10] would fall off it, which is
    # the cap doing its job rather than a dedupe failure.)
    dup = {"date": rows[20]["date"], "analysed": 9, "tally": {}}
    out2 = gm.upsert_history(rows, dup)
    assert sum(1 for r in out2 if r["date"] == dup["date"]) == 1
    assert [r for r in out2 if r["date"] == dup["date"]][0]["analysed"] == 9
    # ...and the dedupe holds before capping is even applied.
    out3 = gm.upsert_history(rows[:5], dup)
    assert sum(1 for r in out3 if r["date"] == dup["date"]) == 1


def test_load_history_skips_corrupt_lines(tmp_path):
    p = tmp_path / "gap_tally_history.jsonl"
    p.write_text('{"date": "2026-10-12", "tally": {}}\nnot json\n\n{"date": "2026-10-13"}\n',
                 encoding="utf-8")
    rows = gm.load_history(p)
    assert [r["date"] for r in rows] == ["2026-10-12", "2026-10-13"]


def test_main_alerts_on_new_systematic_absence_and_writes_history(tmp_path):
    hist = tmp_path / ".tmp" / "gap_tally_history.jsonl"
    hist.parent.mkdir(parents=True)
    hist.write_text(json.dumps({"date": "2026-10-13", "analysed": 4,
                                "tally": {"venueSplit": {"missing": 0, "pct": 0.0},
                                          "h2h": {"missing": 0, "pct": 0.0},
                                          "newsIntel": {"missing": 0, "pct": 0.0},
                                          "xg": {"missing": 0, "pct": 0.0},
                                          "form": {"missing": 0, "pct": 0.0}}}) + "\n",
                    encoding="utf-8")
    _board(tmp_path, analysed=4,
           manifest=[{"missing": ["venueSplit"]} for _ in range(4)])
    rc = gm.main(["--root", str(tmp_path), "--date", "2026-10-14"])
    assert rc == 2
    rows = gm.load_history(hist)
    assert rows[-1]["date"] == "2026-10-14"
    assert rows[-1]["tally"]["venueSplit"]["pct"] == 100.0


def test_main_clean_day_is_quiet_and_fail_opens_on_missing_board(tmp_path):
    assert gm.main(["--root", str(tmp_path), "--date", "2026-10-14"]) == 0  # no board
    _board(tmp_path, analysed=4, manifest=[])
    assert gm.main(["--root", str(tmp_path), "--date", "2026-10-14"]) == 0
    # Corrupt board is a tool error (1), never a fake systematic alert.
    (tmp_path / ".tmp" / "top39_final_2026-10-14.json").write_text("{oops", encoding="utf-8")
    assert gm.main(["--root", str(tmp_path), "--date", "2026-10-14"]) == 1


def test_main_zero_analysed_is_a_silent_outage_alert(tmp_path):
    _board(tmp_path, analysed=0, manifest=[])
    assert gm.main(["--root", str(tmp_path), "--date", "2026-10-14"]) == 2
