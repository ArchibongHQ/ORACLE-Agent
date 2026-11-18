"""Tests for the v7 market registry CLI (`python -m tools.market_registry --day ...`) on small synthetic archives."""
import gzip
import json
import re

import pytest

from tools import market_registry as R
from tools.test_hfpts_pool_v6 import BASE, M, event

DAY = "2026-11-17"

EXTRA = [
    M("166", "Corners - Over/Under", [("Over 9.5", 1.85), ("Under 9.5", 1.90)], "total=9.5"),   # count market
    M("151", "1st Half - Total Booking Points", [("Over 10.5", 1.8), ("Under 10.5", 1.9)], "total=10.5"),
    M("775", "Player Goals", [("Player A", 3.0), ("Player B", 4.0)]),                           # player prop
    M("60201", "Next Goal", [("Home", 1.9), ("Away", 2.1)]),                                    # order of events
    M("999999", "Zzzz Mystery Wager", [("Yes", 2.0), ("No", 1.8)]),                             # unknown name
]


def write_archive(tmp_path, events, day=DAY):
    d = tmp_path / "archive"
    d.mkdir(exist_ok=True)
    with gzip.open(d / f"sportybet_{day}.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"events": events}, f)
    return str(d)


def run(capsys, tmp_path, events, *extra, day=DAY):
    arc = write_archive(tmp_path, events, day)
    assert R._main(["--day", day, "--archive", arc, *extra]) == 0
    return capsys.readouterr().out


def header_numbers(out):
    m = re.search(r": (\d+) market ids \| priced (\d+) \| gradeable (\d+) \| skipped (\d+)", out)
    assert m, out
    return tuple(int(x) for x in m.groups())


@pytest.fixture(autouse=True)
def _flag_off(monkeypatch):
    monkeypatch.delenv("ORACLE_V7_MARKETS", raising=False)


def test_cli_header_totals_add_up(capsys, tmp_path):
    events = [event(BASE + EXTRA, eid="sr:match:1"), event(BASE, eid="sr:match:2")]
    out = run(capsys, tmp_path, events)
    total, priced, gradeable, skipped = header_numbers(out)
    ids = {m["id"] for e in events for m in e["odds"]["allMarkets"]}
    assert total == len(ids)
    assert priced + skipped == total                  # priced + skipped-with-reason == every market id
    assert 0 < priced < total and gradeable >= priced


def test_cli_skip_reasons_sum_to_skipped(capsys, tmp_path):
    out = run(capsys, tmp_path, [event(BASE + EXTRA)])
    _, _, _, skipped = header_numbers(out)
    block = out.split("skip reasons:\n", 1)[1]
    counts = [int(m.group(1)) for m in re.finditer(r"^\s+(\d+)  ", block, re.M)]
    assert sum(counts) == skipped
    assert "promotion_hold" not in block        # 151 gradeable and the booking-points hold lifted (2026-11-17)
    assert "player market" in block
    assert "event timeline" in block


def test_cli_unknown_market_name_is_counted_and_reported(capsys, tmp_path):
    out = run(capsys, tmp_path, [event(BASE + EXTRA)], "--rows", "50")
    assert re.search(r"^\s+unknown\s+skipped\s+1$", out, re.M)
    assert "unrecognised market name" in out
    assert re.search(r"999999\s+Zzzz Mystery Wager\s+unknown\s+unrecognised market name", out)


def test_cli_family_lines_split_priced_and_skipped(capsys, tmp_path):
    out = run(capsys, tmp_path, [event(BASE + EXTRA)])
    fam_lines = re.findall(r"^  (\S+)\s+(priced|skipped)\s+(\d+)$", out, re.M)
    total, priced, _, skipped = header_numbers(out)
    assert sum(int(n) for _, st, n in fam_lines if st == "priced") == priced
    assert sum(int(n) for _, st, n in fam_lines if st == "skipped") == skipped
    assert sum(int(n) for _, _, n in fam_lines) == total


def test_cli_rows_flag_lists_n_most_common_skipped(capsys, tmp_path):
    events = [event(BASE + EXTRA, eid="sr:match:1"), event(BASE + EXTRA, eid="sr:match:2")]
    base_out = run(capsys, tmp_path, events)
    assert "Zzzz Mystery Wager" not in base_out                          # --rows defaults to 0: no detail lines
    out = run(capsys, tmp_path, events, "--rows", "2")
    detail = [ln for ln in out.splitlines() if re.match(r"^\s+\d{3,}\s", ln)]
    assert len(detail) == 2
    assert {ln.split()[0] for ln in detail} <= {"151", "775", "60201", "999999"}     # skipped ids only, never a priced one


def test_cli_flag_on_never_prices_fewer_ids(capsys, tmp_path, monkeypatch):
    events = [event(BASE + EXTRA)]
    off_priced = header_numbers(run(capsys, tmp_path, events))[1]
    monkeypatch.setenv("ORACLE_V7_MARKETS", "on")
    total, priced, _, skipped = header_numbers(run(capsys, tmp_path, events))
    assert priced + skipped == total
    assert priced >= off_priced


def test_cli_empty_events_reports_zero(capsys, tmp_path):
    out = run(capsys, tmp_path, [])
    assert header_numbers(out) == (0, 0, 0, 0)
    assert "skip reasons:" in out


def test_cli_events_without_markets_do_not_crash(capsys, tmp_path):
    out = run(capsys, tmp_path, [event([])])
    assert header_numbers(out) == (0, 0, 0, 0)


def test_cli_picks_the_archive_file_for_the_day(capsys, tmp_path):
    arc = write_archive(tmp_path, [event(BASE)], day="2026-11-16")
    write_archive(tmp_path, [event(BASE + EXTRA)], day=DAY)
    assert R._main(["--day", "2026-11-16", "--archive", arc]) == 0
    out16 = capsys.readouterr().out
    assert out16.startswith("2026-11-16:")
    assert R._main(["--day", DAY, "--archive", arc]) == 0
    out17 = capsys.readouterr().out
    assert out17.startswith(f"{DAY}:")
    assert header_numbers(out17)[0] > header_numbers(out16)[0]


def test_cli_missing_archive_file_raises_file_not_found(tmp_path):
    arc = tmp_path / "archive"
    arc.mkdir()
    with pytest.raises(FileNotFoundError):
        R._main(["--day", "2030-01-01", "--archive", str(arc)])


def test_cli_missing_day_argument_exits_with_usage_error(capsys):
    with pytest.raises(SystemExit) as ei:
        R._main([])
    assert ei.value.code == 2
    assert "--day" in capsys.readouterr().err


def test_cli_non_integer_rows_exits_with_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as ei:
        R._main(["--day", DAY, "--archive", str(tmp_path), "--rows", "many"])
    assert ei.value.code == 2


def test_cli_corrupt_archive_raises(tmp_path):
    d = tmp_path / "archive"
    d.mkdir()
    (d / f"sportybet_{DAY}.json.gz").write_bytes(b"not gzip")
    with pytest.raises(OSError):
        R._main(["--day", DAY, "--archive", str(d)])


# ---- registry_report (the function behind the CLI): JSON-serialisable, totals add up
def test_registry_report_is_valid_json_and_totals_add_up():
    rep = R.registry_report([event(BASE + EXTRA)], probe_graded=lambda m: m in {"1", "18"}, priced_mids={"1": 3, "18": 2})
    back = json.loads(json.dumps(rep))
    assert back["total"] == len(back["rows"]) == len(BASE) + len(EXTRA)
    assert back["priced"] == 2
    for r in back["rows"]:
        assert r["priced"] or r["skip_reason"]           # every skipped row says why
    unknown = [r for r in back["rows"] if r["mid"] == "999999"][0]
    assert unknown["family"] == "unknown" and unknown["skip_reason"] == "unrecognised market name"


def test_cli_has_no_out_flag():
    with pytest.raises(SystemExit) as ei:
        R._main(["--day", DAY, "--out", "x.json"])
    assert ei.value.code == 2
