"""Learning-loop health checker (unattended daily cron, read-only, no network, no Telegram).

Plain English: every night ORACLE records the last price before kickoff ("closing odds") for
every candidate it scored, grades each candidate against the final score, and refits its
correction numbers (`contract/method_state.json`). If any link of that chain silently breaks,
the model stops learning and nobody notices. This script runs once a day AFTER the 10:20 WAT
learning job and checks every link from the files on disk.

Run:
    python tools/learning_health_check.py [--root PATH] [--date YYYY-MM-DD] [--json]
                                           [--now ISO] [--out-dir DIR | --no-write]

`--date` is the board date being checked (default: yesterday in WAT, the day the 10:20 job just
learned). Exit code: 0 = OK, 1 = WARN, 2 = FAIL. The verdict is also written to
`<out-dir>/learning_<date>.json` (default `<root>/.tmp/health`) as
`{date, status, checks: [{name, status, detail, suggested_fix}], ...}`.

CHECKS
------
closing_odds_capture   .tmp/closing_odds/<date>.jsonl has rows for >= 80% of the analysed
                       fixtures (a pick or scored candidates in method_<date>.json) that have
                       kicked off. 50-80% = WARN, < 50% = FAIL.
outcomes_rows          .tmp/learning/outcomes.jsonl has rows dated <date> for >= 80% of the
                       analysed fixtures that should have finished (kickoff + 150 min passed),
                       with per-class (R/G/H/C) row counts. Not yet due (before D+1 10:20 WAT) = OK.
method_state           contract/method_state.json: presence, age, components, and every market
                       class's graded n against `recalibration.outcomes_min_n`. A class that has
                       enough rows but no fit = FAIL; no file while every class is below the
                       threshold = OK (the engines run their interim defaults).
panel_values           Latest 7-day CLV mean, % beating the close, Brier skill vs the market and
                       n, from outcomes.jsonl. CLV outside -30%..+30% or Brier skill outside
                       -0.5..+0.5 = WARN "suspicious" (almost always a data bug, not luck).
worker_log             .tmp/servy_worker_stdout.log: `learning-loop@10:20-WAT` start/ok/FAILED
                       and `closing-odds-sweep` ok/failed counts and capture misses for <date>.
sidecar_fresh          .tmp/fixtures/sportybet_today.json scraped_at/date is recent enough to
                       carry the final scores the learning job reads.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import date as _date
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools.settlement import panel  # noqa: E402  (stdlib-only)

DEFAULT_ROOT = Path(r"C:\Users\HP PC\Documents\ORACLE\ORACLE Agent")
LEARNING_JOB = "learning-loop@10:20-WAT"
SWEEP_JOB = "closing-odds-sweep"

COVERAGE_OK = 0.80
COVERAGE_FAIL = 0.50
FINISH_AFTER_MIN = 150          # kickoff + this many minutes = the match is over
CLV_BOUND = 0.30                # |mean CLV| above 30% is suspicious
SKILL_BOUND = 0.50              # |Brier skill| above 0.5 is suspicious
SIDECAR_WARN_H = 30
SIDECAR_FAIL_H = 54
STATE_STALE_DAYS = 14
LEARNING_GRACE_MIN = 20         # job is "due" this long after 10:20 WAT
SWEEP_FAIL_SHARE = 0.20

WAT = timedelta(hours=1)
SEV = {"OK": 0, "WARN": 1, "FAIL": 2}


# ── small helpers ────────────────────────────────────────────────────────────

def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def parse_iso(s: Any) -> Optional[datetime]:
    if not isinstance(s, str) or not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _iter_jsonl(path: Path) -> Iterable[dict]:
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue
                try:
                    d = json.loads(s)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    yield d
    except OSError:
        return


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def check(name: str, status: str, detail: str, fix: str = "") -> dict:
    return {"name": name, "status": status, "detail": detail, "suggested_fix": fix}


def wat_window(day: str) -> tuple[datetime, datetime]:
    """[00:00 WAT of `day`, 00:00 WAT of the next day) in UTC."""
    d = _date.fromisoformat(day)
    start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc) - WAT
    return start, start + timedelta(days=1)


def default_date(now: datetime) -> str:
    """Yesterday in WAT."""
    return ((now + WAT).date() - timedelta(days=1)).isoformat()


def learning_due_at(day: str) -> datetime:
    """When the 10:20 WAT job that learns board `day` is due: D+1 10:20 WAT (+ grace)."""
    start, end = wat_window(day)
    return end + timedelta(hours=10, minutes=20) + timedelta(minutes=LEARNING_GRACE_MIN)


def load_thresholds(root: Path) -> dict:
    doc = _read_json(root / "contract" / "method_params.json")
    if not isinstance(doc, dict):
        doc = _read_json(REPO / "contract" / "method_params.json")
    doc = doc if isinstance(doc, dict) else {}
    rc = doc.get("recalibration") if isinstance(doc.get("recalibration"), dict) else {}
    bt = doc.get("benter") if isinstance(doc.get("benter"), dict) else {}
    hh = doc.get("h2h") if isinstance(doc.get("h2h"), dict) else {}
    return {
        "recal_min_n": int(_num(rc.get("outcomes_min_n")) or 1500),
        "classes": list(rc.get("classes") or ["R", "G", "H", "C"]),
        "benter_min_n": int(_num(bt.get("outcomes_min_n")) or 1500),
        "h2h_min_n": int(_num(hh.get("skill_min_n")) or 300),
    }


def analysed_fixtures(method: dict) -> dict[str, datetime]:
    """`{eventId: kickoff}` for records with a pick or scored candidates."""
    out: dict[str, datetime] = {}
    for r in method.get("records") or []:
        if not isinstance(r, dict):
            continue
        if not (isinstance(r.get("pick"), dict) or r.get("candidates")):
            continue
        ko = parse_iso(r.get("kickoff_utc"))
        if r.get("eventId") and ko:
            out[str(r["eventId"])] = ko
    return out


# ── individual checks ────────────────────────────────────────────────────────

def _coverage_status(cov: float) -> str:
    return "OK" if cov >= COVERAGE_OK else ("WARN" if cov >= COVERAGE_FAIL else "FAIL")


def check_closing_odds(root: Path, day: str, now: datetime, fixtures: Optional[dict]) -> dict:
    name = "closing_odds_capture"
    path = root / ".tmp" / "closing_odds" / f"{day}.jsonl"
    if fixtures is None:
        return check(
            name, "WARN",
            f"No method_{day}.json in .tmp/oracle_engine, so there is no list of analysed fixtures to compare with.",
            "Check that the Python engine ran for this date (daily_run.md step 2).",
        )
    due = {e for e, ko in fixtures.items() if ko <= now}
    if not due:
        return check(name, "OK", "No analysed fixture has kicked off yet.")
    if not path.exists():
        return check(
            name, "FAIL",
            f"{path.name} is missing; {len(due)} analysed fixtures kicked off and none has a closing price.",
            "Check the closing-odds-sweep job in the worker log; it runs every 5 minutes and "
            "writes this file. Check ORACLE_CLOSING_ODDS is not off.",
        )
    seen = {str(r.get("eventId")) for r in _iter_jsonl(path) if r.get("eventId")}
    rows = sum(1 for _ in _iter_jsonl(path))
    got = len(due & seen)
    cov = got / len(due)
    st = _coverage_status(cov)
    detail = (f"{got} of {len(due)} analysed fixtures that kicked off have a closing price "
              f"({pct(cov)}; need {pct(COVERAGE_OK)}); {rows} rows in the file.")
    fix = ""
    if st != "OK":
        missing = sorted(due - seen)[:3]
        fix = ("Fixtures with no closing row were missed by the sweep (suspended market, fetch error or "
               "worker down at that minute). Check the closing-odds-sweep lines in the worker log. "
               f"Examples: {', '.join(missing)}.")
    return check(name, st, detail, fix)


def load_outcome_rows(root: Path) -> Optional[list[dict]]:
    path = root / ".tmp" / "learning" / "outcomes.jsonl"
    if not path.exists():
        return None
    keep = ("date", "eventId", "cls", "outcome", "p", "fair", "odds", "closing_odds", "clv",
            "clv_suspect", "restricted", "is_pick")
    return [{k: r.get(k) for k in keep} for r in _iter_jsonl(path)]


def check_outcomes(day: str, now: datetime, fixtures: Optional[dict], rows: Optional[list[dict]]) -> dict:
    name = "outcomes_rows"
    due_at = learning_due_at(day)
    if rows is None:
        if now < due_at:
            return check(name, "OK", f"The learning job for {day} is not due yet (due the next day at 10:20 WAT); "
                                     "outcomes.jsonl does not exist yet.")
        return check(
            name, "FAIL",
            ".tmp/learning/outcomes.jsonl does not exist: the learning job has never written an outcome row.",
            "Check the learning-loop@10:20-WAT line in the worker log. If the worker build is old, rebuild and "
            "restart it. One-off run: python tools/settle_daily.py --method .tmp/oracle_engine/method_<date>.json "
            "--date <date> --learning",
        )
    mine = [r for r in rows if r.get("date") == day]
    by_cls: dict[str, list[int]] = {}
    for r in mine:
        k = str(r.get("cls") or "?")
        c = by_cls.setdefault(k, [0, 0])
        c[0] += 1
        if r.get("outcome") in (1, 0) and not isinstance(r.get("outcome"), bool):
            c[1] += 1
    cls_txt = ", ".join(f"{k} {v[0]} rows ({v[1]} graded)" for k, v in sorted(by_cls.items())) or "no rows"
    if fixtures is None:
        return check(name, "WARN", f"{len(mine)} rows dated {day} ({cls_txt}); no method file to compare with.",
                     "Check that the Python engine ran for this date.")
    finished = {e for e, ko in fixtures.items() if ko + timedelta(minutes=FINISH_AFTER_MIN) <= now}
    if not finished:
        return check(name, "OK", f"No analysed fixture should have finished yet. Rows dated {day}: {cls_txt}.")
    if now < due_at and not mine:
        return check(name, "OK", f"The learning job for {day} is not due yet; no rows dated {day} yet.")
    got = len(finished & {str(r.get("eventId")) for r in mine})
    cov = got / len(finished)
    st = _coverage_status(cov)
    detail = (f"{got} of {len(finished)} finished analysed fixtures have outcome rows ({pct(cov)}; need "
              f"{pct(COVERAGE_OK)}). Rows by market class: {cls_txt}.")
    fix = ""
    if st != "OK":
        fix = ("Missing fixtures have no final score yet in the sidecar (recentMatchDetails) or the settle step "
               "failed. Re-run: python tools/settle_daily.py --method .tmp/oracle_engine/method_<date>.json "
               "--date <date> --learning --sidecar-results .tmp/fixtures/sportybet_today.json")
    return check(name, st, detail, fix)


def check_method_state(root: Path, now: datetime, rows: Optional[list[dict]], th: dict) -> dict:
    name = "method_state"
    path = root / "contract" / "method_state.json"
    n_by: dict[str, int] = {}
    for r in rows or []:
        if r.get("outcome") in (1, 0) and not isinstance(r.get("outcome"), bool) and not r.get("restricted"):
            k = str(r.get("cls") or "?")
            n_by[k] = n_by.get(k, 0) + 1
    need = th["recal_min_n"]
    ready = [k for k in th["classes"] if n_by.get(k, 0) >= need]
    n_txt = ", ".join(f"{k} {n_by.get(k, 0)}/{need}" for k in th["classes"])
    if not path.exists():
        if ready:
            return check(
                name, "FAIL",
                f"contract/method_state.json is missing but class(es) {', '.join(ready)} have enough graded rows "
                f"({n_txt}).",
                "Run the fitter: python -m tools.settlement.fit_method_state . Check the fit step of the learning job.",
            )
        return check(
            name, "OK",
            f"No method_state.json yet; every class is below the fit threshold ({n_txt}). "
            "The engines use their interim defaults, which is correct.",
        )
    st = _read_json(path)
    if not isinstance(st, dict):
        return check(name, "FAIL", "contract/method_state.json exists but is not valid JSON.",
                     "Re-run the fitter; delete the file first if it stays corrupt (the engines then use interim defaults).")
    fitted = parse_iso(st.get("fitted_at"))
    age_d = (now - fitted).total_seconds() / 86400 if fitted else None
    comps = []
    recal = st.get("recalibration") if isinstance(st.get("recalibration"), dict) else {}
    if recal:
        comps.append("recalibration " + ", ".join(f"{k} (n={v.get('n')})" for k, v in sorted(recal.items())
                                                  if isinstance(v, dict)))
    for key, label, mn in (("benter", "benter", th["benter_min_n"]), ("h2h", "h2h", th["h2h_min_n"])):
        v = st.get(key)
        if isinstance(v, dict):
            comps.append(f"{label} (n={v.get('n')} of {mn})")
    detail = (f"Fitted {fitted:%Y-%m-%d %H:%M} UTC ({age_d:.1f} days old). " if fitted else "No fitted_at stamp. ")
    detail += "Components: " + ("; ".join(comps) or "none") + f". Graded rows per class: {n_txt}."
    missing = [k for k in ready if k not in recal]
    if missing:
        return check(name, "FAIL", detail + f" Class(es) {', '.join(missing)} have enough rows but no fit.",
                     "Run: python -m tools.settlement.fit_method_state")
    if age_d is None or age_d > STATE_STALE_DAYS:
        return check(name, "WARN", detail + f" The file is older than {STATE_STALE_DAYS} days.",
                     "The fitter only rewrites the file when the fit changes. Check the fit step in the learning job.")
    return check(name, "OK", detail)


def check_panel(rows: Optional[list[dict]]) -> dict:
    name = "panel_values"
    if not rows:
        return check(name, "WARN", "No outcome rows yet, so there is no CLV or Brier skill to read.",
                     "This clears after the first learning job writes outcomes.")
    led = panel_rows(rows)
    wk = panel.weekly_headline(led)
    cal = panel.calibration_block([r for r in led if r["date"] and wk["from"] and wk["from"] <= r["date"] <= wk["to"]])
    cb = wk["clv"]
    skill, n_brier = cal.get("brier_skill"), cal.get("n", 0)
    parts = [f"window {wk['from']}..{wk['to']}"]
    parts.append(f"CLV mean {cb['mean_clv_pct']:+.2f}% and {cb['pct_beating_close']:.0f}% beat the close (n={cb['n']})"
                 if cb["n"] else "CLV n/a (no closing prices in the window)")
    parts.append(f"Brier skill vs market {skill:+.3f} (n={n_brier})" if skill is not None else "Brier skill n/a (no graded rows)")
    parts.append(f"{len(rows)} outcome rows in all")
    problems = []
    if cb["mean_clv"] is not None and abs(cb["mean_clv"]) > CLV_BOUND:
        problems.append(f"CLV mean {cb['mean_clv_pct']:+.1f}% is outside +-{CLV_BOUND * 100:.0f}%")
    if skill is not None and abs(skill) > SKILL_BOUND:
        problems.append(f"Brier skill {skill:+.2f} is outside +-{SKILL_BOUND}")
    detail = "; ".join(parts) + "."
    if problems:
        return check(name, "WARN", detail + " SUSPICIOUS: " + "; ".join(problems) + ".",
                     "Numbers this extreme are almost always a data bug (a wrong closing price, a mislabelled outcome "
                     "or a duplicated row), not luck. Inspect the newest rows in .tmp/learning/outcomes.jsonl.")
    return check(name, "OK", detail)


def panel_rows(rows: list[dict]) -> list[dict]:
    """Outcome rows in the ledger vocabulary `panel.py` reads (same mapping as learning.panel_rows)."""
    letter = {1: "W", 0: "L", "push": "P", "half_win": "V", "half_loss": "U"}
    out = []
    for r in rows:
        o = r.get("outcome")
        res = None if isinstance(o, bool) else letter.get(o)
        out.append({"date": r.get("date"), "result": res, "p": r.get("p"), "fair": r.get("fair"),
                    "odds": r.get("odds"), "closing_odds": r.get("closing_odds"), "clv": r.get("clv"),
                    "clv_suspect": r.get("clv_suspect")})
    return out


_WORKER_LINE = re.compile(
    r"^\[worker\] (\d{4}-\d{2}-\d{2}T[\d:.]+Z) (\S+): (start|ok in ([\d.]+)s|FAILED after ([\d.]+)s)")
_CLOSING_JSON = re.compile(r"^\[closing-odds\] (\{.*\})\s*$")


def scan_worker_log(paths: list[Path], lo: datetime, hi: datetime) -> dict:
    """Counts for the jobs we care about with timestamps in [lo, hi)."""
    out = {"sweep_start": 0, "sweep_ok": 0, "sweep_failed": 0, "due": 0, "fetched": 0, "missed": 0,
           "method_capture_failed": 0, "learning": [], "learning_lines": []}
    cur: Optional[datetime] = None
    for p in paths:
        try:
            fh = p.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                m = _WORKER_LINE.match(line)
                if m:
                    ts, job, what = parse_iso(m.group(1)), m.group(2), m.group(3)
                    cur = ts
                    if ts is None or not (lo <= ts < hi):
                        continue
                    kind = "start" if what == "start" else ("ok" if what.startswith("ok") else "failed")
                    if job == SWEEP_JOB:
                        out["sweep_" + kind] += 1
                    elif job == LEARNING_JOB:
                        out["learning"].append((ts, kind))
                    continue
                if line.startswith("[closing-odds]"):
                    if cur is not None and lo <= cur < hi:
                        j = _CLOSING_JSON.match(line)
                        if j:
                            try:
                                d = json.loads(j.group(1))
                            except ValueError:
                                d = {}
                            for k in ("due", "fetched", "missed"):
                                out[k] += int(_num(d.get(k)) or 0)
                        elif "FAILED" in line:
                            out["method_capture_failed"] += 1
                elif line.startswith("[learning]") and cur is not None and lo <= cur < hi:
                    out["learning_lines"].append(line.strip())
    return out


def check_worker_log(root: Path, day: str, now: datetime, fixtures: Optional[dict]) -> list[dict]:
    log = root / ".tmp" / "servy_worker_stdout.log"
    errlog = root / ".tmp" / "servy_worker_stderr.log"
    if not log.exists():
        return [check("worker_log", "WARN", "No .tmp/servy_worker_stdout.log, so the worker log cannot be read.",
                      "Check that the OracleWorker service is running and logging to .tmp.")]
    lo, hi = wat_window(day)
    # 2026-11-08: Servy rotates a full log to servy_worker_stdout.<YYYYMMDD_HHMMSS>.log. The 11-07 check ran one second
    # after a rotation (the learning job's own output filled the log) and read 0 sweep lines from the fresh file:
    # a false FAIL. Rotated copies written since the window opened are read too, oldest first.
    rot = lambda stem: sorted(p for p in (root / ".tmp").glob(f"{stem}.*.log")    # noqa: E731
                              if p.stat().st_mtime >= lo.timestamp())
    log_set = rot("servy_worker_stdout") + [log]
    err_set = rot("servy_worker_stderr") + [errlog]
    sw = scan_worker_log(log_set + err_set, lo, hi)
    out = []
    # closing-odds-sweep
    if sw["sweep_start"] == 0 and fixtures:
        st, det, fix = ("FAIL", f"The closing-odds-sweep never ran on {day} (0 starts in the worker log).",
                        "Check the OracleWorker service and the */5 cron; restart the service if it is stopped.")
    elif sw["sweep_start"] == 0:
        st, det, fix = "OK", f"No closing-odds-sweep lines on {day} (and no analysed fixtures).", ""
    else:
        share = sw["sweep_failed"] / sw["sweep_start"]
        st = "OK" if sw["sweep_failed"] == 0 else ("WARN" if share < SWEEP_FAIL_SHARE else "FAIL")
        miss = f"; {sw['missed']} of {sw['due']} due fixtures were not fetched" if sw["due"] else ""
        det = (f"closing-odds-sweep on {day}: {sw['sweep_start']} runs, {sw['sweep_ok']} ok, "
               f"{sw['sweep_failed']} failed{miss}.")
        fix = "" if st == "OK" else "Read the FAILED lines in .tmp/servy_worker_stderr.log for the cause."
        if st == "OK" and sw["due"] and sw["missed"] / sw["due"] > 0.2:
            st, fix = "WARN", "Many due fixtures could not be fetched; the SportyBet event endpoint may be rate-limiting."
    out.append(check("closing_odds_sweep_log", st, det, fix))
    # learning-loop
    due_at = learning_due_at(day)
    ls, le = lo + timedelta(days=1), hi + timedelta(days=1)       # the run that learns `day`: D+1 (D+2 re-settles it)
    ev = scan_worker_log(log_set + err_set, ls, le + timedelta(days=1))["learning"]
    lines = scan_worker_log(log_set, ls, le + timedelta(days=1))["learning_lines"]
    if not ev:
        if now < due_at:
            out.append(check("learning_job_log", "OK",
                             f"{LEARNING_JOB} for {day} is not due yet (due D+1 10:20 WAT)."))
        else:
            out.append(check(
                "learning_job_log", "FAIL",
                f"No {LEARNING_JOB} line in the worker log after {day} ended: the nightly learning job did not run.",
                "Check that the worker was rebuilt with the learning loop (apps/worker/src/learningLoop.ts) and that "
                "ORACLE_LEARNING_LOOP is not off. Restart the OracleWorker service."))
    else:
        oks = sum(1 for _, k in ev if k == "ok")
        bad = sum(1 for _, k in ev if k == "failed")
        bad_lines = [ln for ln in lines if "FAILED" in ln]
        if oks and not bad and not bad_lines:
            out.append(check("learning_job_log", "OK", f"{LEARNING_JOB}: {oks} ok, 0 failed after {day}."))
        elif oks:
            out.append(check("learning_job_log", "WARN",
                             f"{LEARNING_JOB}: {oks} ok, {bad} failed; step errors: {'; '.join(bad_lines[:2]) or 'none'}.",
                             "Read the [learning] lines in the worker log; a settle or fit step failed."))
        else:
            # [2026-10-13 self-race fix] The health check runs INSIDE the nightly job
            # (dailyAcquisition.ts learningLoopJob), before the wrapper logs the job's
            # own `ok` line — so a start with no ok yet is usually the current run
            # still in flight, not an abandoned job. Only call it FAIL when the
            # latest start is long past (or a FAILED line exists).
            starts = [ts for ts, k in ev if k == "start" and ts is not None]
            in_flight = (
                not bad and not bad_lines and bool(starts)
                and now - max(starts) < timedelta(minutes=15)
            )
            if in_flight:
                out.append(check(
                    "learning_job_log", "WARN",
                    f"{LEARNING_JOB} started {max(starts):%H:%M} UTC and has not logged ok yet; "
                    "the health check runs inside the job so this is usually the current run still in flight.",
                    "No action unless this persists 15+ min after 10:20 WAT; then read the FAILED line "
                    "in .tmp/servy_worker_stderr.log and re-run the job by hand."))
            else:
                out.append(check("learning_job_log", "FAIL",
                                 f"{LEARNING_JOB} started but never finished ok ({bad} failed).",
                                 "Read the FAILED line in .tmp/servy_worker_stderr.log and re-run the job by hand."))
    return out


def check_sidecar(root: Path, day: str, now: datetime) -> dict:
    name = "sidecar_fresh"
    path = root / ".tmp" / "fixtures" / "sportybet_today.json"
    if not path.exists():
        return check(name, "FAIL", "sportybet_today.json is missing; the learning job reads final scores from it.",
                     "Run the 09:30 WAT acquire-daily job (tools/acquire_daily.py).")
    try:
        with path.open("rb") as fh:
            head = fh.read(4096).decode("utf-8", errors="replace")
    except OSError as exc:
        return check(name, "FAIL", f"Cannot read sportybet_today.json ({exc}).", "Check file permissions.")
    sa = re.search(r'"scraped_at"\s*:\s*"([^"]+)"', head)
    dd = re.search(r'"date"\s*:\s*"(\d{4}-\d{2}-\d{2})"', head)
    scraped = parse_iso(sa.group(1)) if sa else None
    if scraped is None:
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        scraped, src = mtime, "file time"
    else:
        src = "scraped_at"
    age_h = (now - scraped).total_seconds() / 3600
    sdate = dd.group(1) if dd else None
    # the file that carries board D's final scores is the one scraped on D+1
    need = (_date.fromisoformat(day) + timedelta(days=1)).isoformat() if now >= learning_due_at(day) - timedelta(hours=1) else day
    detail = f"Scraped {scraped:%Y-%m-%d %H:%M} UTC ({age_h:.1f} h old, from {src}); file date {sdate or 'unknown'}."
    if age_h > SIDECAR_FAIL_H or (sdate and sdate < day):
        return check(name, "FAIL", detail + f" It is too old to hold the scores for {day}.",
                     "Run the 09:30 WAT acquire-daily job; check the scrape in the worker log.")
    if age_h > SIDECAR_WARN_H or (sdate and sdate < need):
        return check(name, "WARN", detail + f" Expected file date {need} or newer; yesterday's scores may be missing.",
                     "Check that the 09:30 WAT acquire-daily job ran today.")
    return check(name, "OK", detail)


def check_sidecar_archive(root: Path, day: str) -> Optional[dict]:
    """[2026-10-17 L1a] Is board ``day`` replayable? ``.tmp/fixtures/archive/sportybet_<day>.json.gz``
    must exist and hash to the ``sidecarSha256`` the engine recorded in ``inputs_<day>.json``.
    ``None`` (no check) until the archive folder exists, i.e. before the archiver is deployed.
    WARN only: a missing archive costs a future replay, never a board."""
    name = "sidecar_archive"
    arch = root / ".tmp" / "fixtures" / "archive"
    if not arch.is_dir():
        return None
    gz = arch / f"sportybet_{day}.json.gz"
    if not gz.exists():
        return check(name, "WARN", f"No archived sidecar for {day}; that board cannot be replayed exactly.",
                     "Check the worker log for '[pipeline] sidecar archive FAILED'.")
    side = arch / f"sportybet_{day}.sha256"
    want = _read_json(root / ".tmp" / "oracle_engine" / f"inputs_{day}.json")
    want = want.get("sidecarSha256") if isinstance(want, dict) else None
    try:
        got = side.read_text(encoding="utf-8").strip()
    except OSError:
        return check(name, "WARN", f"{gz.name} has no .sha256 beside it.", "Re-run the pipeline for that date.")
    if want and want != got:
        return check(name, "WARN", f"Archived sidecar hash {got[:12]} differs from the engine's recorded {str(want)[:12]}.",
                     "The sidecar changed between the engine read and the archive; do not trust a replay of this day.")
    return check(name, "OK", f"Archived sidecar for {day} present" + (" and matches the engine's hash." if want else "."))


# ── assembly ─────────────────────────────────────────────────────────────────

def run_checks(root: Path, day: str, now: datetime) -> dict:
    root = Path(root)
    th = load_thresholds(root)
    mdoc = _read_json(root / ".tmp" / "oracle_engine" / f"method_{day}.json")
    fixtures = analysed_fixtures(mdoc) if isinstance(mdoc, dict) else None
    rows = load_outcome_rows(root)
    checks = [check_closing_odds(root, day, now, fixtures),
              check_outcomes(day, now, fixtures, rows),
              check_method_state(root, now, rows, th),
              check_panel(rows)]
    checks += check_worker_log(root, day, now, fixtures)
    checks.append(check_sidecar(root, day, now))
    arch = check_sidecar_archive(root, day)
    if arch is not None:
        checks.append(arch)
    worst = max(SEV[c["status"]] for c in checks)
    status = {0: "OK", 1: "WARN", 2: "FAIL"}[worst]
    return {
        "date": day,
        "status": status,
        "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "root": str(root),
        "analysed_fixtures": len(fixtures) if fixtures is not None else None,
        "checks": checks,
    }


def summary_text(v: dict) -> str:
    n_w = sum(1 for c in v["checks"] if c["status"] == "WARN")
    n_f = sum(1 for c in v["checks"] if c["status"] == "FAIL")
    head = {
        "OK": "The learning loop is healthy.",
        "WARN": "The learning loop works but needs a look.",
        "FAIL": "The learning loop is broken or not running.",
    }[v["status"]]
    lines = [f"Learning-loop health for {v['date']}: {v['status']} ({n_f} failed, {n_w} warnings). {head}"]
    for c in v["checks"]:
        lines.append(f"[{c['status']}] {c['name']}: {c['detail']}")
        if c["status"] != "OK" and c["suggested_fix"]:
            lines.append(f"      Fix: {c['suggested_fix']}")
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Learning-loop health check (read-only, no network).")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help="live checkout to inspect")
    ap.add_argument("--date", help="board date to check (default: yesterday, WAT)")
    ap.add_argument("--now", help="ISO time to treat as now (tests, replays)")
    ap.add_argument("--json", action="store_true", help="print the JSON verdict instead of the text")
    ap.add_argument("--out-dir", help="where to write learning_<date>.json (default <root>/.tmp/health)")
    ap.add_argument("--no-write", action="store_true", help="do not write the verdict file")
    args = ap.parse_args(argv)

    now = parse_iso(args.now) if args.now else datetime.now(timezone.utc)
    if now is None:
        print("bad --now value", file=sys.stderr)
        return 2
    day = args.date or default_date(now)
    try:
        _date.fromisoformat(day)
    except ValueError:
        print(f"bad --date {day!r}", file=sys.stderr)
        return 2
    root = Path(args.root)
    if not root.is_dir():
        print(f"--root {root} is not a directory", file=sys.stderr)
        return 2
    verdict = run_checks(root, day, now)
    if not args.no_write:
        out_dir = Path(args.out_dir) if args.out_dir else root / ".tmp" / "health"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"learning_{day}.json").write_text(json.dumps(verdict, indent=2, ensure_ascii=False) + "\n",
                                                      encoding="utf-8")
    print(json.dumps(verdict, indent=2, ensure_ascii=False) if args.json else summary_text(verdict))
    return SEV[verdict["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
