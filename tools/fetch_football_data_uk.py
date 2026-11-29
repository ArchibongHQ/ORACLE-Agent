"""
fetch_football_data_uk.py - polite, cache-aware downloader for football-data.co.uk.

What it does: downloads the free historical CSVs (results, shots, corners, cards,
closing odds) for main leagues (mmz4281/<season>/<DIV>.csv) and "extra" leagues
(new/<CODE>.csv), then writes ONE compact normalised file for back-tests and
ratings.  Team names are kept exactly as the site writes them; run them through
tools.lib.team_names.normalise_team when joining to other sources.

Inputs : CLI flags (see --help). Season code = start/end year, e.g. 2627 = 2026/27.
Outputs: <data-root>/football_data_uk/
           raw/<season>/<DIV>.csv, raw/new/<CODE>.csv   untouched downloads
           matches.jsonl.gz                             one JSON object per match
           manifest.json                                url, bytes, sha256, Last-Modified,
                                                        ETag, fetched_at, rows per file
Manners: one request at a time, >= 1.5 s apart, generic User-Agent, conditional requests
(If-Modified-Since / If-None-Match) so unchanged files are not re-downloaded, 20 s timeout,
2 retries. A failed file keeps its old cached copy and never aborts the run.

TERMS: data.php says use "is intended for private individuals only, NOT commerical or
data training products using automated bots/scrapers/AI". Owner must accept that risk.

Add a league: append its code to MAIN_LEAGUES (and COUNTRY/LEAGUE_NAMES if wanted) or to
EXTRA_LEAGUES; nothing else changes.
"""
import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://www.football-data.co.uk"
UA = "oracle-data-fetch/1.0"
GAP = 1.5  # minimum seconds between requests
PARSER = 4  # bump when parse_csv output changes: matches.jsonl.gz is rebuilt from cached raw files
MAIN_LEAGUES = ("E0 E1 E2 E3 EC SC0 SC1 SC2 SC3 D1 D2 I1 I2 SP1 SP2 F1 F2 N1 B1 P1 T1 G1").split()
EXTRA_LEAGUES = "ARG AUT BRA CHN DNK FIN IRL JPN MEX NOR POL ROU RUS SWE SWZ USA".split()
COUNTRY = {"E": "England", "EC": "England", "SC": "Scotland", "D": "Germany", "I": "Italy", "SP": "Spain",
           "F": "France", "N": "Netherlands", "B": "Belgium", "P": "Portugal",
           "T": "Turkey", "G": "Greece"}
LEAGUE_NAMES = {"E0": "Premier League", "E1": "Championship", "E2": "League 1", "E3": "League 2",
                "EC": "Conference", "SC0": "Premiership", "SC1": "Championship",
                "SC2": "League One", "SC3": "League Two", "D1": "Bundesliga", "D2": "2. Bundesliga",
                "I1": "Serie A", "I2": "Serie B", "SP1": "La Liga", "SP2": "La Liga 2",
                "F1": "Ligue 1", "F2": "Ligue 2", "N1": "Eredivisie", "B1": "Jupiler League",
                "P1": "Primeira Liga", "T1": "Super Lig", "G1": "Super League"}

# Closing columns first, then pre-closing. (label, home/over/line, draw/under/home, away/away)
# Checked live 2026-11-11 against notes.txt and real files: 2025/26 files carry Pinnacle
# (PSCH, PC>2.5, PCAHH); 2026/27 files dropped Pinnacle and added Betfair Exchange
# (BFECH, BFEC>2.5, BFECAHH). Closing = bookmaker code + "C" (B365CH, AvgC>2.5, AHCh ...).
C1X2 = [("Pinnacle", "PSCH", "PSCD", "PSCA"), ("Betfair-ex-close", "BFECH", "BFECD", "BFECA"),
        ("Avg-close", "AvgCH", "AvgCD", "AvgCA"), ("Bet365-close", "B365CH", "B365CD", "B365CA"),
        ("Pinnacle-pre", "PSH", "PSD", "PSA"), ("Betfair-ex-pre", "BFEH", "BFED", "BFEA"),
        ("Avg-pre", "AvgH", "AvgD", "AvgA"), ("Bet365-pre", "B365H", "B365D", "B365A")]
COU = [("Pinnacle", "PC>2.5", "PC<2.5"), ("Betfair-ex-close", "BFEC>2.5", "BFEC<2.5"),
       ("Avg-close", "AvgC>2.5", "AvgC<2.5"), ("Bet365-close", "B365C>2.5", "B365C<2.5"),
       ("Pinnacle-pre", "P>2.5", "P<2.5"), ("Betfair-ex-pre", "BFE>2.5", "BFE<2.5"),
       ("Avg-pre", "Avg>2.5", "Avg<2.5")]
CAH = [("Pinnacle", "AHCh", "PCAHH", "PCAHA"), ("Betfair-ex-close", "AHCh", "BFECAHH", "BFECAHA"),
       ("Avg-close", "AHCh", "AvgCAHH", "AvgCAHA"), ("Pinnacle-pre", "AHh", "PAHH", "PAHA"),
       ("Avg-pre", "AHh", "AvgAHH", "AvgAHA")]
AVG = [("AvgCH", "AvgCD", "AvgCA"), ("AvgH", "AvgD", "AvgA")]
MAX = [("MaxCH", "MaxCD", "MaxCA"), ("MaxH", "MaxD", "MaxA")]
STATS = {"hs": "HS", "as_": "AS", "hst": "HST", "ast": "AST", "hc": "HC", "ac": "AC",
         "hy": "HY", "ay": "AY", "hr": "HR", "ar": "AR", "hf": "HF", "af": "AF"}


def num(v):
    try:
        return float(v) if v not in (None, "") and str(v).strip() != "" else None
    except ValueError:
        return None


def whole(v):
    f = num(v)
    return None if f is None else int(f)


def first(row, cands):
    """First candidate whose columns are ALL numeric: returns (label, values) or (None, None)."""
    for label, *cols in cands:
        vals = [num(row.get(c)) for c in cols]
        if all(v is not None for v in vals):
            return label, vals
    return None, None


def parse_date(s):
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime((s or "").strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def decode(raw):
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def odds_block(r):
    lab, x = first(r, C1X2)
    ou_l, ou = first(r, COU)
    ah_l, ah = first(r, CAH)
    _, av = first(r, [("a",) + t for t in AVG])
    _, mx = first(r, [("m",) + t for t in MAX])
    return {
        "close_1x2": {"h": x and x[0], "d": x and x[1], "a": x and x[2], "book": lab},
        "close_ou25": {"over": ou and ou[0], "under": ou and ou[1], "book": ou_l},
        "close_ah": {"line": ah and ah[0], "home": ah and ah[1], "away": ah and ah[2], "book": ah_l},
        "avg_close_1x2": {"h": av and av[0], "d": av and av[1], "a": av and av[2]},
        "max_close_1x2": {"h": mx and mx[0], "d": mx and mx[1], "a": mx and mx[2]},
    }


def bfe_block(r):
    """Betfair-exchange closing prices only (no fallback to another book); None values when absent."""
    h, d, a = (num(r.get(c)) for c in ("BFECH", "BFECD", "BFECA"))
    ov, un = num(r.get("BFEC>2.5")), num(r.get("BFEC<2.5"))
    ln, ah_h, ah_a = num(r.get("AHCh")), num(r.get("BFECAHH")), num(r.get("BFECAHA"))
    ok_ah = None not in (ln, ah_h, ah_a)
    return {
        "bfe_close_1x2": {"h": h, "d": d, "a": a} if None not in (h, d, a) else None,
        "bfe_close_ou25": {"over": ov, "under": un} if None not in (ov, un) else None,
        "bfe_close_ah": {"line": ln, "home": ah_h, "away": ah_a} if ok_ah else None,
    }


def parse_csv(raw, source_file, season_hint=None, skipped=None):
    """Normalise one raw CSV (bytes) into a list of match dicts.

    Pass a dict as skipped to count the rows left out: no_team, no_date, no_result (unplayed, no odds).
    """
    rows = csv.DictReader(io.StringIO(decode(raw)))
    out = []
    for r in rows:
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items() if k and k.strip()}
        home = r.get("HomeTeam") or r.get("Home")
        away = r.get("AwayTeam") or r.get("Away")
        date = parse_date(r.get("Date"))
        if not (home and away and date):
            if skipped is not None:
                k = "no_team" if not (home and away) else "no_date"
                skipped[k] = skipped.get(k, 0) + 1
            continue
        fthg = whole(r.get("FTHG", r.get("HG")))
        ftag = whole(r.get("FTAG", r.get("AG")))
        played = fthg is not None and ftag is not None
        odds = odds_block(r)
        if not played and odds["close_1x2"]["h"] is None:
            if skipped is not None:
                skipped["no_result"] = skipped.get("no_result", 0) + 1
            continue
        div = r.get("Div") or source_file.rsplit("/", 1)[-1][:-4]
        m = {"source_file": source_file, "div": div,
             "country": r.get("Country") or COUNTRY.get(div) or COUNTRY.get(div.rstrip("0123456789")),
             "league": r.get("League") or LEAGUE_NAMES.get(div),
             "season": r.get("Season") or season_hint, "date": date, "time": r.get("Time") or None,
             "home": home, "away": away, "played": played, "fthg": fthg, "ftag": ftag,
             "hthg": whole(r.get("HTHG")), "htag": whole(r.get("HTAG"))}
        for key, col in STATS.items():
            m[key] = whole(r.get(col))
        m["hxg"], m["axg"] = num(r.get("HxG")), num(r.get("AxG"))  # new in 2026/27 files
        m["referee"] = r.get("Referee") or None
        m["odds"] = odds
        m.update(bfe_block(r))
        out.append(m)
    return out


def http_fetch(url, headers, timeout=20):
    """Returns (status, body, response_headers); 304 is a normal answer, other errors raise."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return 304, b"", dict(e.headers)
        raise


def targets(seasons, leagues, extra):
    for s in seasons:
        for d in leagues:
            yield f"{BASE}/mmz4281/{s}/{d}.csv", f"raw/{s}/{d}.csv", s
    for c in extra:
        yield f"{BASE}/new/{c}.csv", f"raw/new/{c}.csv", None


def _atomic(path, write):
    """write(tmp_path) into a temp file beside `path`, then os.replace; no partial file on failure."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    os.close(fd)
    try:
        write(tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _atomic_bytes(path, data):
    _atomic(path, lambda t: Path(t).write_bytes(data))


def _read_manifest(mpath):
    try:
        man = json.loads(mpath.read_text(encoding="utf-8"))
        if isinstance(man, dict) and isinstance(man.get("files", {}), dict):
            return man
    except (OSError, ValueError):
        pass
    return {"files": {}}


def run(root, seasons, leagues, extra, force=False, fetch=http_fetch, sleep=time.sleep, budget_s=None):
    root = Path(root) / "football_data_uk"
    root.mkdir(parents=True, exist_ok=True)
    mpath = root / "manifest.json"
    man = _read_manifest(mpath)
    files, st = man.setdefault("files", {}), dict(checked=0, downloaded=0, unchanged=0, failed=0)
    last = 0.0
    budget_stopped = False
    t0 = time.monotonic()
    for url, rel, _season in targets(seasons, leagues, extra):
        if budget_s is not None and time.monotonic() - t0 >= budget_s:
            budget_stopped = True
            break  # budget spent: no new requests, cached files stay
        st["checked"] += 1
        meta, path, hdr = files.get(rel, {}), root / rel, {}
        if not force and path.exists():
            if meta.get("etag"):
                hdr["If-None-Match"] = meta["etag"]
            if meta.get("last_modified"):
                hdr["If-Modified-Since"] = meta["last_modified"]
        res = None
        for attempt in range(3):
            sleep(max(0.0, GAP - (time.monotonic() - last)) if attempt == 0 else 2.0 * attempt)
            last = time.monotonic()
            try:
                res = fetch(url, hdr)
                break
            except urllib.error.HTTPError as e:
                if e.code in (403, 404, 429):  # not transient; do not hammer
                    break
            except Exception:
                pass
        if res is None:
            st["failed"] += 1
            continue
        status, body, rh = res
        if status == 304:
            st["unchanged"] += 1
            continue
        if not body:
            st["failed"] += 1
            continue
        sha = hashlib.sha256(body).hexdigest()
        if path.exists() and meta.get("sha256") == sha:
            st["unchanged"] += 1
            continue
        nrows = len(parse_csv(body, rel))
        if nrows == 0 or nrows < meta.get("rows", 0) / 2:  # HTML error page or truncated file: keep the cached copy
            st["failed"] += 1
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_bytes(path, body)
        rh = {k.lower(): v for k, v in rh.items()}
        files[rel] = {"url": url, "bytes": len(body), "sha256": sha,
                      "last_modified": rh.get("last-modified"), "etag": rh.get("etag"),
                      "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "rows": nrows}
        st["downloaded"] += 1
    out = root / "matches.jsonl.gz"
    if st["downloaded"] or not out.exists() or man.get("parser") != PARSER:
        man["parser"] = PARSER
        rows, skipped = [], {}
        for rel in sorted(files):
            if (root / rel).exists():
                season = rel.split("/")[1] if not rel.startswith("raw/new/") else None
                rows += parse_csv((root / rel).read_bytes(), rel, season, skipped)
        man["rows_skipped"] = skipped  # rows with no team/date, or unplayed without odds
        def _write_gz(tmp):
            with gzip.open(tmp, "wt", encoding="utf-8") as f:
                f.writelines(json.dumps(r, separators=(",", ":")) + "\n" for r in rows)
        _atomic(out, _write_gz)
        man["matches_written"] = len(rows)
    new = json.dumps(man, indent=1, sort_keys=True)
    if not mpath.exists() or mpath.read_text(encoding="utf-8") != new:
        _atomic_bytes(mpath, new.encode("utf-8"))
    st["matches"] = man.get("matches_written", 0)
    st["complete"] = not budget_stopped
    _write_last_run(root, st)
    return st, out.exists() and bool(files)


def _write_last_run(root, st):
    """Freshness stamp the worker reads (apps/worker/src/footballDataFresh.ts). The manifest is rewritten only when a
    file changed, so a healthy all-304 run left no trace and a skipped run looked the same (2026-11-29: the box was
    off at 05:30 WAT for 3 mornings and nothing could tell). Best effort: never fails a fetch."""
    try:
        doc = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **{k: st[k] for k in st}}
        _atomic_bytes(Path(root) / "last_run.json", json.dumps(doc, indent=1, sort_keys=True).encode("utf-8"))
    except Exception:  # noqa: BLE001
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--data-root", default=str(Path(__file__).resolve().parent.parent / ".tmp"))
    ap.add_argument("--seasons", default="2526,2627")
    ap.add_argument("--leagues", default="all")
    ap.add_argument("--extra", default="all")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--budget-s", type=float, default=None, help="stop issuing new requests after this many seconds")
    a = ap.parse_args(argv)
    leagues = MAIN_LEAGUES if a.leagues == "all" else [x for x in a.leagues.split(",") if x]
    extra = EXTRA_LEAGUES if a.extra == "all" else [] if a.extra == "none" else a.extra.split(",")
    st, ok = run(a.data_root, [s for s in a.seasons.split(",") if s], leagues, extra, a.force, budget_s=a.budget_s)
    if not a.quiet:
        print(f"files checked={st['checked']} downloaded={st['downloaded']} "
              f"unchanged={st['unchanged']} failed={st['failed']} matches written={st['matches']}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
