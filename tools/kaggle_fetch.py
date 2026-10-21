"""tools/kaggle_fetch.py — download the Kaggle datasets ORACLE's tools read.

WHY THIS EXISTS (2026-10-21, owner report "Kaggle player-scores not downloaded")
  apps/worker's weekly "kaggle-refresh" job only RAN the tools over
  ``.tmp/kaggle/…``; nothing in this repo ever downloaded the datasets
  themselves. ``.tmp/kaggle/`` did not exist on this box at all, so every run
  logged "9/9 ok" while the tools silently degraded:
    - ``tools/fetch_squad_availability.py`` needs games.csv / game_lineups.csv /
      player_valuations.csv / clubs.csv from ``davidcariboo/player-scores``;
      without them ``.tmp/squad-availability/availability_features.csv`` stayed
      at its 2026-06-10 file (133 days stale — the "availability STALE" entry on
      the daily data-health line);
    - ``tools/gapfill_daily.py`` logged
      "skipped:Kaggle player-scores not downloaded (...)" every morning.
  This tool is the missing download step. It fetches only the FILES each
  consumer needs: player-scores is ~800 MB as a whole, the four CSVs the tools
  actually read are ~450 MB of that (appearances.csv / game_events.csv are
  skipped on purpose).

  [2026-10-21, owner ruling "also add beat-the-bookie … datasets"] Two registry
  shapes exist:
    * per-file (``-f <name>``) — player-scores, xg-ppda, where the file names are
      published and the dataset is far larger than what the tools read;
    * whole-dataset (``whole_dataset=True``) — Beat The Bookie, where the file
      inventory is not exposed by any public metadata endpoint and the consumer
      globs the directory anyway. Presence is proved by ``file_globs``.
  ``optional=True`` marks a dataset that is NOT on the analysis critical path
  (line movement feeds the GBM/research tier, not the daily board): a failed or
  absent download is a named WARNING and never fails the weekly chain, while
  --check still prints ``OPTIONAL-MISSING`` so it stays visible.

  FotMob is deliberately absent: it has no maintained Kaggle mirror (a
  kaggle.com dataset search returns only one-off single-match scrapes), so the
  FotMob xG tier is the daily live scrape — ``tools/fetch_fotmob_xg.py`` →
  ``.tmp/xg/fotmob_xg.json`` → ``tools/build_xg_table.py`` (priority: Understat >
  FotMob > Sofascore > FBref) → the engine's team-xG prior. See
  workflows/kaggle_datasets.md §"FotMob".

[2026-10-21 owner decision] The weekly list is now
``player-scores,xg-ppda,beat-the-bookie``: the Saturday chain already points
``fetch_odds_timeseries.py`` at ``.tmp/kaggle/beat-the-bookie`` and at
``.tmp/kaggle/ah-odds``, but nothing ever downloaded either, so the
line-movement features were silently absent. ``beat-the-bookie`` is now a
registry entry, downloaded WHOLE (88 MB, v2 "flattened files", ~50 per-league
parts) because no public metadata endpoint publishes its file inventory — its
presence is proved by the same ``odds_series*`` globs the consumer uses, and it
is marked ``optional`` (line movement is research/GBM tier, never the daily
board). ``ah-odds`` is NOT an entry: its public download is a 90-match
``sample/`` only (see workflows/kaggle_datasets.md section 3A, dead by design).

There is deliberately **no** ``fotmob`` entry. FotMob is not a Kaggle dataset
in this repo's data tier: ``tools/fetch_fotmob.py`` / ``fetch_fotmob_xg.py`` read
the live ``/api/data/`` JSON, and the nightly chain refreshes it in band
(``runLiveXgRefresh`` -> ``build_xg_table.py``, apps/worker/src/index.ts
``runDailyChain``). A Kaggle search for FotMob returns only one-off single-match
scrapes, so a slug here would create a download with no consumer AND a stale
snapshot competing with the live scrape.

Usage
    python tools/kaggle_fetch.py                      # default: player-scores
    python tools/kaggle_fetch.py --datasets player-scores,xg-ppda,beat-the-bookie
    python tools/kaggle_fetch.py --check             # report only; exit 1 only
                                                     # when a REQUIRED set is stale
    python tools/kaggle_fetch.py --force             # re-download even when fresh
    python tools/kaggle_fetch.py --dry-run           # print the kaggle commands

Auth: KAGGLE_USERNAME/KAGGLE_KEY (or KAGGLE_API_TOKEN) in the environment, or
``~/.kaggle/kaggle.json``. Same contract as the rest of the Kaggle tier — see
workflows/kaggle_datasets.md.

Exit codes: 0 = every requested dataset is present and fresh (or was just
downloaded), 1 = at least one dataset failed or is still stale (``--check``).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Dataset:
    """One Kaggle dataset, narrowed to the files ORACLE's tools actually read."""

    key: str
    slug: str
    #: Path relative to the repo root the tools are pointed at.
    dest: str
    #: The files a consumer needs present before it will run.
    files: tuple[str, ...]
    #: Re-download cadence in hours; the dataset only moves weekly, so 9 days
    #: tolerates one missed Saturday refresh without re-downloading 450 MB.
    max_age_hours: float
    #: Which tool reads this dir (printed in --check so a stale entry is actionable).
    consumer: str
    #: Download the whole dataset zip instead of `-f <file>`. Needed when the
    #: file inventory is large/unnamed (Beat The Bookie ships ~50 flattened
    #: per-league parts) and the consumer globs the directory anyway.
    whole_dataset: bool = False
    #: Globs that must each match at least one file after a download — the
    #: whole-dataset equivalent of ``files`` (name-agnostic but presence-checked).
    file_globs: tuple[str, ...] = ()
    #: Enrichment datasets (never on the analysis critical path): a failed or
    #: absent download is a named WARNING, not a failed weekly chain step. The
    #: critical-path player-scores/xg-ppda pair stays required.
    optional: bool = False


REGISTRY: dict[str, Dataset] = {
    "player-scores": Dataset(
        key="player-scores",
        slug="davidcariboo/player-scores",
        dest=".tmp/kaggle/player-scores",
        files=("games.csv", "game_lineups.csv", "player_valuations.csv", "clubs.csv"),
        max_age_hours=24 * 9,
        consumer="tools/fetch_squad_availability.py + tools/fetch_transfermarkt.py",
    ),
    "xg-ppda": Dataset(
        key="xg-ppda",
        slug="slehkyi/extended-football-stats-for-european-leagues-xg",
        dest=".tmp/kaggle/xg-ppda",
        files=("understat_per_game.csv",),
        max_age_hours=24 * 9,
        consumer="tools/fetch_ppda.py + tools/fetch_xg.py",
    ),
    # [2026-10-21] Beat The Bookie — hourly 1X2 odds from up to 32 bookmakers,
    # 72h before kick-off. fetch_odds_timeseries.py reads it as
    # ``odds_series*.csv.gz`` + the matching ``*_matches.csv.gz`` sidecar and
    # derives line_movement_slope / opening_to_close_delta.
    #
    # Downloaded WHOLE (v2 shipped "flattened files": ~50 per-league parts, 88 MB)
    # rather than by `-f <name>`: the published file inventory is not part of any
    # public metadata endpoint (the dataset view returns `"files": []`), so a
    # guessed filename would make this step fail every Saturday. Presence is
    # proved by GLOB instead — the same pattern the consumer itself uses.
    # OPTIONAL because line movement feeds the GBM/research tier, never the daily
    # board: a Kaggle hiccup here must warn, not redden the chain and mask a
    # player-scores failure behind it.
    "beat-the-bookie": Dataset(
        key="beat-the-bookie",
        slug="austro/beat-the-bookie-worldwide-football-dataset",
        dest=".tmp/kaggle/beat-the-bookie",
        files=(),
        max_age_hours=24 * 30,  # frozen dataset (series ends 2016-11-22)
        consumer="tools/fetch_odds_timeseries.py --btb-dir",
        whole_dataset=True,
        file_globs=("odds_series*.csv.gz", "odds_series*matches.csv.gz"),
        optional=True,
    ),
}

DEFAULT_DATASETS = "player-scores"


def parse_datasets(raw: str) -> list[Dataset]:
    """Resolve a comma-separated ``--datasets`` value against ``REGISTRY``.

    Unknown keys raise ValueError (never silently skipped): a typo in the weekly
    cron would otherwise look like a successful download step.
    """
    keys = [k.strip() for k in (raw or "").split(",") if k.strip()]
    if not keys:
        keys = [DEFAULT_DATASETS]
    unknown = [k for k in keys if k not in REGISTRY]
    if unknown:
        raise ValueError(
            f"unknown dataset key(s): {', '.join(unknown)} — known: {', '.join(sorted(REGISTRY))}"
        )
    return [REGISTRY[k] for k in keys]


STAMP_NAME = ".oracle_fetch.json"


def _stamp_path(ds: Dataset, root: Path = ROOT) -> Path:
    return root / ds.dest / STAMP_NAME


def missing_files(ds: Dataset, root: Path = ROOT) -> list[str]:
    """Required files absent from the dataset's destination directory.

    ``file_globs`` are checked the same way (each pattern must match at least one
    file) so a whole-dataset download — whose file names are not knowable up
    front — is still validated against what the consumer actually reads.
    """
    base = root / ds.dest
    missing = [f for f in ds.files if not (base / f).exists()]
    missing += [f"{g} (no match)" for g in ds.file_globs if not list(base.glob(g))]
    return missing


def newest_mtime(ds: Dataset, root: Path = ROOT) -> float | None:
    """Newest mtime across the dataset's required files (None when none exist).

    A successful download also writes STAMP_NAME, and the stamp counts: the
    zip entries carry the DATASET's own timestamps (a 2026-09-05 file downloaded
    on 2026-10-21 still extracts with a 2026-09-05 mtime), so file mtimes alone
    reported a fresh download as 46 days stale — the exact false STALE this
    stamp exists to prevent.
    """
    base = root / ds.dest
    paths = [base / f for f in ds.files if (base / f).exists()]
    paths.append(_stamp_path(ds, root))
    mtimes = [p.stat().st_mtime for p in paths if p.exists()]
    return max(mtimes) if mtimes else None


def is_fresh(ds: Dataset, root: Path = ROOT, now: float | None = None,
             max_age_hours: float | None = None) -> bool:
    """True when every required file exists and the newest is within cadence."""
    if missing_files(ds, root):
        return False
    age_hours = ((now if now is not None else time.time()) - (newest_mtime(ds, root) or 0)) / 3600
    limit = ds.max_age_hours if max_age_hours is None else max_age_hours
    return age_hours <= limit


def kaggle_cli() -> list[str]:
    """The kaggle entry point: PATH script when present, else ``python -m kaggle``."""
    exe = shutil.which("kaggle")
    if exe:
        return [exe]
    return [sys.executable, "-m", "kaggle"]


def download_command(ds: Dataset, file_name: str, root: Path = ROOT) -> list[str]:
    """The exact argv for one file (``-f`` avoids the dataset's unused 600 MB).

    NOTE: no ``--unzip``. kaggle 2.2.1 compares the size of the UNZIPPED file
    against the announced ZIP size and exits 1 ("Downloaded file size
    (496719236) does not match expected size (415978884)") even though the CSV
    is complete — observed live on davidcariboo/player-scores' game_lineups.csv
    on 2026-10-21. We download the zip and extract it in download_file().
    """
    return [
        *kaggle_cli(),
        "datasets",
        "download",
        "-d",
        ds.slug,
        "-f",
        file_name,
        "-p",
        str(root / ds.dest),
    ]


def _extract_download(ds: Dataset, file_name: str, dest: Path) -> bool:
    """Extract ``<file>.zip`` (module-level so the tests can hit it directly)."""
    zip_path = dest / f"{file_name}.zip"
    if zip_path.exists():
        try:
            with zipfile.ZipFile(zip_path) as zf:
                zf.extractall(dest)
        except (zipfile.BadZipFile, OSError) as exc:
            print(f"[kaggle] {ds.key}: {file_name} unzip FAILED — {exc}", flush=True)
            return False
        zip_path.unlink(missing_ok=True)
    return (dest / file_name).exists()


def download_file(ds: Dataset, file_name: str, root: Path = ROOT,
                  dry_run: bool = False, timeout: float = 3600) -> bool:
    """Download one file into the dataset dir. Returns False on any failure."""
    dest = root / ds.dest
    dest.mkdir(parents=True, exist_ok=True)
    cmd = download_command(ds, file_name, root)
    if dry_run:
        print(f"[kaggle] {ds.key}: would run {' '.join(cmd)}", flush=True)
        return True
    print(f"[kaggle] {ds.key}: downloading {file_name} ...", flush=True)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[kaggle] {ds.key}: {file_name} FAILED — {exc}", flush=True)
        return False
    if proc.returncode != 0:
        tail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()
        note = tail[-1] if tail else f"exit={proc.returncode}"
        print(f"[kaggle] {ds.key}: {file_name} FAILED — {note}", flush=True)
        return False
    if not _extract_download(ds, file_name, dest):
        print(f"[kaggle] {ds.key}: {file_name} reported ok but is not on disk", flush=True)
        return False
    return True


def whole_download_command(ds: Dataset, root: Path = ROOT) -> list[str]:
    """argv for the entire dataset zip (no ``-f``) — used by ``whole_dataset``."""
    return [
        *kaggle_cli(),
        "datasets",
        "download",
        "-d",
        ds.slug,
        "-p",
        str(root / ds.dest),
    ]


def _extract_any_zip(ds: Dataset, dest: Path) -> bool:
    """Extract every ``*.zip`` in ``dest`` and delete it (whole-dataset mode).

    The archive name is the dataset slug's tail, which kaggle derives itself, so
    we cannot address one file: glob it, extract, remove. Extracting the whole
    zip is the point here — a whole-dataset download exists precisely because the
    consumer wants the per-league parts.
    """
    zips = sorted(dest.glob("*.zip"))
    if not zips:
        return True  # nothing downloaded (already extracted by an earlier run)
    for zip_path in zips:
        try:
            with zipfile.ZipFile(zip_path) as zf:
                zf.extractall(dest)
        except (zipfile.BadZipFile, OSError) as exc:
            print(f"[kaggle] {ds.key}: {zip_path.name} unzip FAILED — {exc}", flush=True)
            return False
        zip_path.unlink(missing_ok=True)
    return True


def download_dataset(ds: Dataset, root: Path = ROOT, dry_run: bool = False,
                     timeout: float = 3600) -> bool:
    """Download + extract a whole dataset. Returns False on any failure."""
    dest = root / ds.dest
    dest.mkdir(parents=True, exist_ok=True)
    cmd = whole_download_command(ds, root)
    if dry_run:
        print(f"[kaggle] {ds.key}: would run {' '.join(cmd)}", flush=True)
        return True
    print(f"[kaggle] {ds.key}: downloading entire dataset {ds.slug} ...", flush=True)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[kaggle] {ds.key}: whole-dataset download FAILED — {exc}", flush=True)
        return False
    if proc.returncode != 0:
        tail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()
        note = tail[-1] if tail else f"exit={proc.returncode}"
        print(f"[kaggle] {ds.key}: whole-dataset download FAILED — {note}", flush=True)
        return False
    if not _extract_any_zip(ds, dest):
        return False
    still = missing_files(ds, root)
    if still:
        print(f"[kaggle] {ds.key}: nothing matching {', '.join(still)} after extraction", flush=True)
        return False
    return True


def auth_configured() -> bool:
    """True when the kaggle CLI has credentials from env or kaggle.json.

    Mirrors apps/worker/src/dailyAcquisition.ts's hasEnvAuth check so a missing
    credential surfaces here as one clear line instead of one failure per file.
    """
    if os.environ.get("KAGGLE_USERNAME") and os.environ.get("KAGGLE_KEY"):
        return True
    if os.environ.get("KAGGLE_API_TOKEN"):
        return True
    home = os.environ.get("USERPROFILE") or os.environ.get("HOME") or ""
    return bool(home) and (Path(home) / ".kaggle" / "kaggle.json").exists()


def ensure_dataset(ds: Dataset, root: Path = ROOT, now: float | None = None,
                   max_age_hours: float | None = None, force: bool = False,
                   dry_run: bool = False) -> bool:
    """Make ``ds`` present and fresh. Returns True when it ended up that way."""
    missing = missing_files(ds, root)
    if not force and not missing and is_fresh(ds, root, now, max_age_hours):
        age_h = ((now if now is not None else time.time()) - (newest_mtime(ds, root) or 0)) / 3600
        print(f"[kaggle] {ds.key}: fresh ({age_h:.1f}h old) — skipped", flush=True)
        return True
    if ds.whole_dataset:
        # One archive, one pass: the per-league parts arrive together, so there is
        # nothing to narrow to "only the missing ones".
        print(f"[kaggle] {ds.key}: whole-dataset refresh ({len(missing) or 'stale'} requirement(s))",
              flush=True)
        ok = download_dataset(ds, root, dry_run=dry_run)
        if dry_run:
            return ok
        if not ok:
            return False
        _write_stamp(ds, root)
        return True
    if force:
        # --force re-pulls every required file, not just the missing ones.
        todo = list(ds.files)
    else:
        todo = missing
        print(
            f"[kaggle] {ds.key}: stale/missing — {len(todo)}/{len(ds.files)} file(s) to fetch"
            f" ({', '.join(todo)})",
            flush=True,
        )
    ok = all(download_file(ds, f, root, dry_run=dry_run) for f in todo)
    if dry_run:
        return ok
    still = missing_files(ds, root)
    if still:
        print(f"[kaggle] {ds.key}: still missing {', '.join(still)}", flush=True)
        return False
    _write_stamp(ds, root)
    return ok


def _write_stamp(ds: Dataset, root: Path = ROOT) -> None:
    """Record that every required file is on disk as of now (see newest_mtime)."""
    stamp = _stamp_path(ds, root)
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(
            json.dumps(
                {
                    "dataset": ds.slug,
                    "files": list(ds.files),
                    "consumer": ds.consumer,
                    "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"[kaggle] {ds.key}: stamp write failed — {exc}", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Download the Kaggle datasets ORACLE's tools read")
    ap.add_argument("--datasets", default=DEFAULT_DATASETS,
                    help=f"comma-separated keys (default {DEFAULT_DATASETS}); known: "
                         + ", ".join(sorted(REGISTRY)))
    ap.add_argument("--dir", default=str(ROOT), help="repo root (default: the one above tools/)")
    ap.add_argument("--max-age-hours", type=float, default=None,
                    help="override the per-dataset cadence")
    ap.add_argument("--force", action="store_true", help="re-download even when fresh")
    ap.add_argument("--check", action="store_true",
                    help="report status only, download nothing; exit 1 when stale/missing")
    ap.add_argument("--dry-run", action="store_true", help="print the kaggle commands only")
    args = ap.parse_args(argv)

    try:
        datasets = parse_datasets(args.datasets)
    except ValueError as exc:
        print(f"[kaggle] {exc}", file=sys.stderr, flush=True)
        return 1

    root = Path(args.dir).resolve()
    if args.check:
        bad = 0
        optional_bad = 0
        for ds in datasets:
            missing = missing_files(ds, root)
            mt = newest_mtime(ds, root)
            if missing:
                # An optional dataset that is absent must be VISIBLE (someone has
                # to know line movement is not being refreshed) but must not turn
                # the critical-path check red — that is what `optional` means.
                tag = "OPTIONAL-MISSING" if ds.optional else "MISSING"
                print(f"[kaggle] {ds.key}: {tag} {', '.join(missing)} in {ds.dest}"
                      f" — read by {ds.consumer}", flush=True)
                if ds.optional:
                    optional_bad += 1
                else:
                    bad += 1
                continue
            age_h = (time.time() - (mt or 0)) / 3600
            limit = ds.max_age_hours if args.max_age_hours is None else args.max_age_hours
            state = "OK" if age_h <= limit else "STALE"
            print(f"[kaggle] {ds.key}: {state} ({age_h:.1f}h old, limit {limit:.0f}h)"
                  f" — read by {ds.consumer}", flush=True)
            if state != "OK":
                if ds.optional:
                    optional_bad += 1
                else:
                    bad += 1
        return 1 if bad else 0

    if not auth_configured() and not args.dry_run:
        print(
            "[kaggle] no credentials: set KAGGLE_USERNAME/KAGGLE_KEY (or KAGGLE_API_TOKEN) "
            "or write ~/.kaggle/kaggle.json — see workflows/kaggle_datasets.md",
            file=sys.stderr,
            flush=True,
        )
        return 1

    failed: list[str] = []
    optional_missed: list[str] = []
    for ds in datasets:
        ok = ensure_dataset(ds, root, max_age_hours=args.max_age_hours,
                            force=args.force, dry_run=args.dry_run)
        if ok:
            continue
        if ds.optional:
            optional_missed.append(ds.key)
            print(f"[kaggle] WARNING: optional dataset {ds.key} unavailable — "
                  f"{ds.consumer} keeps its last snapshot", file=sys.stderr, flush=True)
        else:
            failed.append(ds.key)
    if failed:
        # A failing download must mark the weekly chain step failed (the pre-fix
        # behaviour: every tool exited 0 over a missing dataset and the chain
        # logged "9/9 ok").
        print(f"[kaggle] FAILED: {', '.join(failed)}", file=sys.stderr, flush=True)
        return 1
    skip_note = f" ({', '.join(optional_missed)} optional/unavailable)" if optional_missed else ""
    print(f"[kaggle] ok: {len(datasets)} dataset(s) present and fresh{skip_note}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
