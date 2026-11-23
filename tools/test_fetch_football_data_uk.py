"""Offline tests for tools.fetch_football_data_uk (no sockets)."""
import gzip
import json
import urllib.error

from tools import fetch_football_data_uk as f

MAIN = (
    "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HTHG,HTAG,HS,AS,HST,AST,HC,AC,HY,AY,HR,AR,"
    "B365H,B365D,B365A,PSH,PSD,PSA,PSCH,PSCD,PSCA,AvgCH,AvgCD,AvgCA,MaxCH,MaxCD,MaxCA,"
    "PC>2.5,PC<2.5,AHCh,PCAHH,PCAHA,,\n"
    "E0,15/08/2025,20:00,Liverpool,Bournemouth,4,2,H,1,0,15,9,6,3,7,2,1,2,0,0,"
    "1.4,5,8,1.41,5.1,8.2,1.35,5.5,9,1.36,5.4,8.9,1.4,5.6,9.5,1.8,2.0,-1.5,1.95,1.95,,\n"
    "E0,16/08/25,15:00,Villa,Newcastle,0,0,D,,,,,,,,,,,,,"
    "2,3,3,,,,,,,2.1,3.3,3.4,,,,,,,,,,,\n"
    ",,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,,\n"
)
FUTURE = "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,AvgH,AvgD,AvgA\nE0,01/05/2027,A,B,,,2,3,4\nE0,02/05/2027,C,D,,,,,\n"
EXTRA = ("Country,League,Season,Date,Time,Home,Away,HG,AG,Res,PSCH,PSCD,PSCA,MaxCH,MaxCD,MaxCA,AvgCH,AvgCD,AvgCA,,\n"
         "Argentina,Liga Profesional,2012/2013,03/08/2012,23:00,Arsenal Sarandi,Union,1,0,H,,,,,,,,,,,\n"
         "Argentina,Liga Profesional,2025,10/02/2025,23:00,Boca,River,2,1,H,2.1,3.2,3.5,2.2,3.3,3.6,2.15,3.25,3.55,,\n")


def one(raw, name="raw/2526/E0.csv", season="2526"):
    return f.parse_csv(raw if isinstance(raw, bytes) else raw.encode(), name, season)


def test_main_parse_and_trailing_columns():
    rows = one(MAIN)
    assert len(rows) == 2  # blank trailing row skipped
    m = rows[0]
    assert (m["date"], m["home"], m["fthg"], m["hs"], m["hc"], m["ar"]) == ("2025-08-15", "Liverpool", 4, 15, 7, 0)
    assert m["country"] == "England" and m["league"] == "Premier League" and m["season"] == "2526"
    assert m["played"] is True and m["as_"] == 9


def test_two_digit_year_and_missing_stats_null():
    m = one(MAIN)[1]
    assert m["date"] == "2025-08-16"
    assert m["hs"] is None and m["hthg"] is None and m["fthg"] == 0


def test_closing_odds_preference_order():
    a, b = one(MAIN)
    assert a["odds"]["close_1x2"] == {"h": 1.35, "d": 5.5, "a": 9.0, "book": "Pinnacle"}
    assert a["odds"]["close_ou25"]["book"] == "Pinnacle" and a["odds"]["close_ou25"]["over"] == 1.8
    assert a["odds"]["close_ah"] == {"line": -1.5, "home": 1.95, "away": 1.95, "book": "Pinnacle"}
    assert a["odds"]["avg_close_1x2"]["h"] == 1.36 and a["odds"]["max_close_1x2"]["a"] == 9.5
    # second row has no Pinnacle: market-average closing wins over Bet365 pre-closing
    assert b["odds"]["close_1x2"]["book"] == "Avg-close" and b["odds"]["close_ou25"]["over"] is None


def test_2627_layout_betfair_exchange_close_xg_and_conference_country():
    # real 2026/27 header (checked live): no Pinnacle, Betfair Exchange closing + HxG/AxG
    hdr = "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,HxG,AxG,AvgCH,AvgCD,AvgCA,BFECH,BFECD,BFECA,AvgC>2.5,AvgC<2.5,BFEC>2.5,BFEC<2.5,AHCh,AvgCAHH,AvgCAHA,BFECAHH,BFECAHA\n"
    r = one(hdr + "EC,21/08/2026,A,B,3,0,1.88,0.2,1.2,6.7,14,1.23,7.4,18,1.55,2.37,1.63,2.56,-2,2.02,1.74,2.14,1.86\n")[0]
    assert r["odds"]["close_1x2"] == {"h": 1.23, "d": 7.4, "a": 18.0, "book": "Betfair-ex-close"}
    assert r["odds"]["close_ou25"] == {"over": 1.63, "under": 2.56, "book": "Betfair-ex-close"}
    assert r["odds"]["close_ah"] == {"line": -2.0, "home": 2.14, "away": 1.86, "book": "Betfair-ex-close"}
    assert (r["hxg"], r["axg"]) == (1.88, 0.2) and r["country"] == "England"
    assert one(MAIN)[0]["hxg"] is None


def test_pre_closing_fallback():
    r = one("Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,B365H,B365D,B365A,PSH,PSD,PSA\nE0,01/01/2025,A,B,1,1,2,3,4,2.5,3.5,4.5\n")[0]
    assert r["odds"]["close_1x2"]["book"] == "Pinnacle-pre" and r["odds"]["close_1x2"]["h"] == 2.5


def test_cp1252_bytes():
    r = one(b"Div,Date,HomeTeam,AwayTeam,FTHG,FTAG\nT1,01/01/2025,Caf\xe9,B,1,0\n")[0]
    assert r["home"] == "Café"


def test_utf8_bom_header():
    r = one(b"\xef\xbb\xbfDiv,Date,HomeTeam,AwayTeam,FTHG,FTAG\nE0,01/01/2025,A,B,1,0\n")
    assert r[0]["div"] == "E0"


def test_unplayed_rows():
    rows = one(FUTURE)
    assert len(rows) == 1 and rows[0]["played"] is False and rows[0]["fthg"] is None
    assert rows[0]["odds"]["avg_close_1x2"]["h"] == 2.0


def test_extra_parse_and_bad_rows_skipped():
    rows = one(EXTRA, "raw/new/ARG.csv", None)
    assert len(rows) == 2
    assert rows[0]["country"] == "Argentina" and rows[0]["season"] == "2012/2013" and rows[0]["date"] == "2012-08-03"
    assert rows[0]["odds"]["close_1x2"]["h"] is None
    assert rows[1]["home"] == "Boca" and rows[1]["odds"]["close_1x2"]["book"] == "Pinnacle"
    assert rows[1]["hs"] is None
    assert one("Div,Date,HomeTeam,AwayTeam,FTHG,FTAG\nE0,notadate,A,B,1,0\nE0,01/01/2025,,B,1,0\n") == []


class Fake:
    """Scripted fetch: url -> list of responses (tuple or Exception); records headers sent."""
    def __init__(self, script):
        self.script, self.calls = script, []

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        r = self.script[url].pop(0) if len(self.script[url]) > 1 else self.script[url][0]
        if isinstance(r, Exception):
            raise r
        return r


def go(tmp, fake, **kw):
    return f.run(tmp, ["2526"], kw.pop("leagues", ["E0"]), kw.pop("extra", []), fetch=fake, sleep=lambda s: None, **kw)


U = f"{f.BASE}/mmz4281/2526/E0.csv"


def test_download_then_idempotent_304(tmp_path):
    hdrs = {"Last-Modified": "Sat, 01 Nov 2025 10:00:00 GMT", "ETag": '"abc"'}
    fake = Fake({U: [(200, MAIN.encode(), hdrs), (304, b"", {})]})
    st, ok = go(tmp_path, fake)
    assert ok and st["downloaded"] == 1 and st["matches"] == 2
    root = tmp_path / "football_data_uk"
    man = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["files"]["raw/2526/E0.csv"]
    assert man["rows"] == 2 and man["etag"] == '"abc"' and len(man["sha256"]) == 64
    stamp = (root / "matches.jsonl.gz").stat().st_mtime_ns, (root / "manifest.json").read_text(encoding="utf-8")
    st2, _ = go(tmp_path, fake)
    assert st2["unchanged"] == 1 and st2["downloaded"] == 0 and st2["matches"] == 2
    assert fake.calls[1][1] == {"If-None-Match": '"abc"', "If-Modified-Since": hdrs["Last-Modified"]}
    assert stamp == ((root / "matches.jsonl.gz").stat().st_mtime_ns, (root / "manifest.json").read_text(encoding="utf-8"))
    with gzip.open(root / "matches.jsonl.gz", "rt") as fh:
        assert len([json.loads(x) for x in fh]) == 2


def test_parser_bump_rebuilds_from_cache_without_download(tmp_path, monkeypatch):
    fake = Fake({U: [(200, MAIN.encode(), {"ETag": '"x"'}), (304, b"", {})]})
    go(tmp_path, fake)
    monkeypatch.setattr(f, "PARSER", f.PARSER + 1)
    st, _ = go(tmp_path, fake)
    man = json.loads((tmp_path / "football_data_uk/manifest.json").read_text(encoding="utf-8"))
    assert st["downloaded"] == 0 and man["parser"] == f.PARSER and st["matches"] == 2


def test_200_replaces_file(tmp_path):
    fake = Fake({U: [(200, MAIN.encode(), {}), (200, (MAIN + FUTURE.split("\n", 1)[1].replace("E0,", "E0,")).encode(), {})]})
    go(tmp_path, fake)
    st, _ = go(tmp_path, fake)
    assert st["downloaded"] == 1
    assert b"2027" in (tmp_path / "football_data_uk/raw/2526/E0.csv").read_bytes()


def test_error_keeps_old_copy_and_run_continues(tmp_path):
    U2 = f"{f.BASE}/mmz4281/2526/SP1.csv"
    fake = Fake({U: [(200, MAIN.encode(), {}), OSError("boom")], U2: [(200, MAIN.encode(), {})]})
    go(tmp_path, fake)
    st, ok = go(tmp_path, fake, leagues=["E0", "SP1"])
    assert st["failed"] == 1 and st["downloaded"] == 1 and ok
    assert (tmp_path / "football_data_uk/raw/2526/E0.csv").read_bytes() == MAIN.encode()


def test_html_or_truncated_200_keeps_good_copy_and_league(tmp_path):
    fake = Fake({U: [(200, MAIN.encode(), {}), (200, b"<html><body>Service busy</body></html>", {}),
                     (200, MAIN.split("\n")[0].encode() + b"\n", {})]})
    go(tmp_path, fake)
    for _ in range(2):
        st, ok = go(tmp_path, fake)
        assert st["failed"] == 1 and st["downloaded"] == 0 and ok and st["matches"] == 2
    root = tmp_path / "football_data_uk"
    assert (root / "raw/2526/E0.csv").read_bytes() == MAIN.encode()
    assert json.loads((root / "manifest.json").read_text(encoding="utf-8"))["files"]["raw/2526/E0.csv"]["rows"] == 2


def test_body_with_under_half_the_recorded_rows_is_rejected(tmp_path):
    big = MAIN.split("\n")[0] + "\n" + "\n".join(MAIN.split("\n")[1:3] * 3) + "\n"  # 6 rows
    small = MAIN.split("\n")[0] + "\n" + MAIN.split("\n")[1] + "\n"  # 1 row < 3
    fake = Fake({U: [(200, big.encode(), {}), (200, small.encode(), {})]})
    go(tmp_path, fake)
    st, _ = go(tmp_path, fake)
    assert st["failed"] == 1 and (tmp_path / "football_data_uk/raw/2526/E0.csv").read_bytes() == big.encode()


def test_corrupt_manifest_falls_back_and_writes_leave_no_temp_files(tmp_path):
    root = tmp_path / "football_data_uk"
    root.mkdir()
    (root / "manifest.json").write_text("{not json", encoding="utf-8")
    st, ok = go(tmp_path, Fake({U: [(200, MAIN.encode(), {})]}))
    assert ok and st["downloaded"] == 1
    assert json.loads((root / "manifest.json").read_text(encoding="utf-8"))["files"]
    assert not list(root.rglob("*.tmp"))


def test_404_not_retried_and_nothing_readable_exit_code(tmp_path):
    err = urllib.error.HTTPError(U, 404, "nf", {}, None)
    fake = Fake({U: [err]})
    st, ok = go(tmp_path, fake)
    assert st["failed"] == 1 and len(fake.calls) == 1 and not ok


def test_extra_league_url_and_force(tmp_path):
    ua = f"{f.BASE}/new/ARG.csv"
    fake = Fake({ua: [(200, EXTRA.encode(), {})]})
    st, _ = f.run(tmp_path, [], [], ["ARG"], fetch=fake, sleep=lambda s: None)
    assert st["matches"] == 2 and (tmp_path / "football_data_uk/raw/new/ARG.csv").exists()
    f.run(tmp_path, [], [], ["ARG"], force=True, fetch=fake, sleep=lambda s: None)
    assert fake.calls[1][1] == {}  # force sends no conditional headers


def test_bfe_close_fields_explicit_even_when_pinnacle_preferred():
    hdr = "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,PSCH,PSCD,PSCA,BFECH,BFECD,BFECA,BFEC>2.5,BFEC<2.5,AHCh,BFECAHH,BFECAHA\n"
    r = one(hdr + "E0,21/08/2026,A,B,1,0,1.5,4,6,1.6,3.9,5.8,1.7,2.2,-1,2.0,1.9\n"
                  "E0,22/08/2026,C,D,1,0,1.5,4,6,,,,,,,,\n")
    assert r[0]["odds"]["close_1x2"]["book"] == "Pinnacle"
    assert r[0]["bfe_close_1x2"] == {"h": 1.6, "d": 3.9, "a": 5.8}
    assert r[0]["bfe_close_ou25"] == {"over": 1.7, "under": 2.2}
    assert r[0]["bfe_close_ah"] == {"line": -1.0, "home": 2.0, "away": 1.9}
    assert r[1]["bfe_close_1x2"] is None and r[1]["bfe_close_ou25"] is None and r[1]["bfe_close_ah"] is None
    assert f.PARSER == 4


def test_budget_stops_new_requests_and_keeps_cache(tmp_path):
    fake = Fake({U: [(200, MAIN.encode(), {})]})
    go(tmp_path, fake)
    n = len(fake.calls)
    st, ok = go(tmp_path, fake, budget_s=0)
    assert len(fake.calls) == n and st["checked"] == 0 and ok


def test_parse_csv_counts_skipped_rows():
    sk = {}
    raw = ("Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,AvgH,AvgD,AvgA\n"
           "E0,,A,B,1,0,,,\nE0,01/05/2027,,B,1,0,,,\nE0,01/05/2027,C,D,,,,,\nE0,01/05/2025,E,F,1,1,,,\n")
    assert len(f.parse_csv(raw.encode(), "raw/2526/E0.csv", "2526", sk)) == 1
    assert sk == {"no_date": 1, "no_team": 1, "no_result": 1}


def test_fouls_and_referee_parsed_and_missing_are_none():
    raw = ("Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,Referee,HF,AF\n"
           "E0,15/08/2025,20:00,Liverpool,Bournemouth,4,2,A Taylor,11,9\n"
           "E0,16/08/2025,15:00,Villa,Newcastle,0,0,,,\n")
    a, b = one(raw)
    assert (a["hf"], a["af"], a["referee"]) == (11, 9, "A Taylor")
    assert (b["hf"], b["af"], b["referee"]) == (None, None, None)
    assert one(FUTURE)[0]["hf"] is None and one(FUTURE)[0]["referee"] is None  # columns absent altogether
