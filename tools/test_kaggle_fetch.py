"""kaggle_fetch: registry, freshness, one-file argv shape, failure honesty.

No network and no real `kaggle` calls — subprocess is monkeypatched.
"""
import time

import pytest

try:
    import kaggle_fetch as kf
except ImportError:  # repo root on sys.path instead of tools/
    from tools import kaggle_fetch as kf


def _fake_ds(tmp_path, files=("a.csv",), max_age_hours=24):
    return kf.Dataset(key="fake", slug="owner/fake", dest="dl", files=files,
                      max_age_hours=max_age_hours, consumer="tools/fake.py")


def _write(root, ds, name, age_hours=0.0):
    p = root / ds.dest / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x\n", encoding="utf-8")
    if age_hours:
        ts = time.time() - age_hours * 3600
        import os
        os.utime(p, (ts, ts))
    return p


def test_registry_covers_the_gapfill_consumer():
    """gapfill_daily + fetch_squad_availability both read davidcariboo/player-scores."""
    ds = kf.REGISTRY["player-scores"]
    assert ds.slug == "davidcariboo/player-scores"
    assert {"games.csv", "game_lineups.csv", "player_valuations.csv", "clubs.csv"} == set(ds.files)


def test_parse_datasets_default_is_player_scores():
    assert [d.key for d in kf.parse_datasets("")] == ["player-scores"]
    assert [d.key for d in kf.parse_datasets("xg-ppda, player-scores")] == ["xg-ppda", "player-scores"]


def test_parse_datasets_rejects_unknown_key():
    """A typo in the cron must fail loudly, not silently download nothing."""
    with pytest.raises(ValueError, match="unknown dataset key"):
        kf.parse_datasets("player-score")  # missing trailing s


def test_missing_files_and_freshness(tmp_path):
    ds = _fake_ds(tmp_path, files=("a.csv", "b.csv"))
    assert kf.missing_files(ds, tmp_path) == ["a.csv", "b.csv"]
    assert kf.newest_mtime(ds, tmp_path) is None
    assert kf.is_fresh(ds, tmp_path) is False
    _write(tmp_path, ds, "a.csv")
    assert kf.missing_files(ds, tmp_path) == ["b.csv"]
    _write(tmp_path, ds, "b.csv")
    assert kf.is_fresh(ds, tmp_path, max_age_hours=24) is True


def test_is_fresh_respects_cadence(tmp_path):
    ds = _fake_ds(tmp_path, max_age_hours=24)
    _write(tmp_path, ds, "a.csv", age_hours=48)
    assert kf.is_fresh(ds, tmp_path) is False
    assert kf.is_fresh(ds, tmp_path, max_age_hours=72) is True


def test_download_command_fetches_one_file(tmp_path, monkeypatch):
    """-f (not the whole ~800 MB dataset) and -p pinned to the tool's dir."""
    # [2026-10-23] The entry point is environment-dependent: a box with the `kaggle`
    # script on PATH gets `[kaggle, datasets, ...]`, CI has none and gets
    # `[python, -m, kaggle, datasets, ...]`. These tests are about the ARGUMENT SHAPE,
    # so pin the resolver (`test_kaggle_cli_*` below owns the branch itself).
    monkeypatch.setattr(kf, "kaggle_cli", lambda: ["kaggle"])
    ds = kf.REGISTRY["player-scores"]
    cmd = kf.download_command(ds, "games.csv", tmp_path)
    assert cmd[1:4] == ["datasets", "download", "-d"]
    assert ds.slug in cmd
    assert cmd[cmd.index("-f") + 1] == "games.csv"
    assert cmd[cmd.index("-p") + 1] == str(tmp_path / ds.dest)
    # kaggle 2.2.1's --unzip trips its own zip-vs-csv size check (rc=1 on a
    # perfectly good game_lineups.csv), so the CLI must NOT be asked to unzip.
    assert "--unzip" not in cmd


def test_extract_download_unzips_and_removes_the_zip(tmp_path):
    """The size-check workaround: we extract the zip ourselves."""
    import zipfile

    ds = _fake_ds(tmp_path)
    dest = tmp_path / ds.dest
    dest.mkdir(parents=True)
    with zipfile.ZipFile(dest / "a.csv.zip", "w") as zf:
        zf.writestr("a.csv", "col\n1\n")
    assert kf._extract_download(ds, "a.csv", dest) is True
    assert (dest / "a.csv").exists()
    assert not (dest / "a.csv.zip").exists()


def test_download_file_failure_is_false_and_logged(tmp_path, monkeypatch, capsys):
    ds = _fake_ds(tmp_path)
    monkeypatch.setattr(kf.subprocess, "run",
                        lambda *a, **k: type("P", (), {"returncode": 1, "stdout": "",
                                                       "stderr": "403 Forbidden"})())
    assert kf.download_file(ds, "a.csv", tmp_path) is False
    out = capsys.readouterr().out
    assert "FAILED" in out and "403 Forbidden" in out


def test_download_file_success_requires_the_file_on_disk(tmp_path, monkeypatch):
    ds = _fake_ds(tmp_path)

    def _run(cmd, **kwargs):
        (tmp_path / ds.dest).mkdir(parents=True, exist_ok=True)
        (tmp_path / ds.dest / "a.csv").write_text("x\n", encoding="utf-8")
        return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(kf.subprocess, "run", _run)
    assert kf.download_file(ds, "a.csv", tmp_path) is True
    assert kf.is_fresh(ds, tmp_path) is True


def test_freshness_stamp_beats_the_datasets_own_file_dates(tmp_path):
    """A fresh download of a 2026-09-05 dataset must not read as 46 days stale."""
    ds = _fake_ds(tmp_path)
    _write(tmp_path, ds, "a.csv", age_hours=24 * 46)  # zip entry keeps its own date
    assert kf.is_fresh(ds, tmp_path, max_age_hours=24) is False
    kf._write_stamp(ds, tmp_path)
    assert kf.is_fresh(ds, tmp_path, max_age_hours=24) is True


def test_check_mode_exit_codes(tmp_path, capsys):
    """--check is the signal the weekly chain and the health line can trust."""
    assert kf.main(["--check", "--datasets", "player-scores", "--dir", str(tmp_path)]) == 1
    assert "MISSING" in capsys.readouterr().out
    ds = kf.REGISTRY["player-scores"]
    for name in ds.files:
        _write(tmp_path, ds, name)
    assert kf.main(["--check", "--datasets", "player-scores", "--dir", str(tmp_path)]) == 0
    assert "OK" in capsys.readouterr().out


def test_ensure_dataset_skips_fresh(tmp_path, capsys, monkeypatch):
    ds = _fake_ds(tmp_path)
    _write(tmp_path, ds, "a.csv")
    monkeypatch.setattr(kf, "download_file",
                        lambda *a, **k: pytest.fail("a fresh dataset must not be re-downloaded"))
    assert kf.ensure_dataset(ds, tmp_path) is True
    assert "skipped" in capsys.readouterr().out


def test_auth_configured_env(monkeypatch, tmp_path):
    for var in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert kf.auth_configured() is False
    monkeypatch.setenv("KAGGLE_USERNAME", "u")
    monkeypatch.setenv("KAGGLE_KEY", "k")
    assert kf.auth_configured() is True
    monkeypatch.delenv("KAGGLE_USERNAME")
    monkeypatch.delenv("KAGGLE_KEY")
    (tmp_path / ".kaggle").mkdir()
    (tmp_path / ".kaggle" / "kaggle.json").write_text("{}", encoding="utf-8")
    assert kf.auth_configured() is True


# ── [2026-10-21] beat-the-bookie: whole-dataset + optional semantics ──────────
# The registry cannot name Beat The Bookie's per-league parts (no public file
# inventory), so it downloads the archive and proves presence with the SAME glob
# the consumer uses. It is also OPTIONAL: a Kaggle hiccup there must warn, not
# redden the weekly chain — the critical-path player-scores pair is what the
# chain's exit code is supposed to describe.


def test_beat_the_bookie_is_whole_dataset_and_optional():
    ds = kf.REGISTRY["beat-the-bookie"]
    assert ds.slug == "austro/beat-the-bookie-worldwide-football-dataset"
    assert ds.whole_dataset is True
    assert ds.files == ()
    assert ds.optional is True
    # The globs are the ones fetch_odds_timeseries.py itself globs.
    assert "odds_series*.csv.gz" in ds.file_globs


def test_whole_download_command_has_no_file_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(kf, "kaggle_cli", lambda: ["kaggle"])  # never assert on the box
    ds = kf.REGISTRY["beat-the-bookie"]
    cmd = kf.whole_download_command(ds, tmp_path)
    assert cmd[1:4] == ["datasets", "download", "-d"]
    assert ds.slug in cmd
    assert "-f" not in cmd
    assert cmd[cmd.index("-p") + 1] == str(tmp_path / ds.dest)


def test_kaggle_cli_prefers_the_path_script_and_falls_back_to_the_module(monkeypatch):
    """[2026-10-23] Both branches of `kaggle_cli()`, pinned: the PATH script when there
    is one, `python -m kaggle` when there is not (CI, fresh containers). The argv tests
    above used to assert `cmd[1:4]`, which silently encoded "this box has kaggle on PATH"
    and went red on the runner."""
    monkeypatch.setattr(kf.shutil, "which", lambda _name: "/usr/local/bin/kaggle")
    assert kf.kaggle_cli() == ["/usr/local/bin/kaggle"]
    monkeypatch.setattr(kf.shutil, "which", lambda _name: None)
    assert kf.kaggle_cli() == [kf.sys.executable, "-m", "kaggle"]


def test_missing_files_reports_unmatched_globs(tmp_path):
    ds = kf.REGISTRY["beat-the-bookie"]
    missing = kf.missing_files(ds, tmp_path)
    assert len(missing) == len(ds.file_globs)
    assert all("(no match)" in m for m in missing)
    (tmp_path / ds.dest).mkdir(parents=True)
    (tmp_path / ds.dest / "odds_series_a.csv.gz").write_text("x", encoding="utf-8")
    assert [m for m in kf.missing_files(ds, tmp_path) if m.startswith("odds_series*.csv.gz")] == []


def test_download_dataset_extracts_any_zip_and_validates_globs(tmp_path, monkeypatch):
    import zipfile

    ds = kf.REGISTRY["beat-the-bookie"]
    dest = tmp_path / ds.dest

    def _run(cmd, **kwargs):
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest / "beat-the-bookie-worldwide-football-dataset.zip", "w") as zf:
            zf.writestr("odds_series.csv.gz", "x")
            zf.writestr("odds_series_b_matches.csv.gz", "x")
        return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(kf.subprocess, "run", _run)
    assert kf.download_dataset(ds, tmp_path) is True
    assert (dest / "odds_series.csv.gz").exists()
    assert not list(dest.glob("*.zip"))


def test_download_dataset_fails_when_extraction_holds_no_consumer_file(tmp_path, monkeypatch):
    """A zip that unzips to something the consumer cannot read must NOT pass."""
    import zipfile

    ds = kf.REGISTRY["beat-the-bookie"]
    dest = tmp_path / ds.dest

    def _run(cmd, **kwargs):
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest / "whatever.zip", "w") as zf:
            zf.writestr("readme.txt", "not odds data")
        return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(kf.subprocess, "run", _run)
    assert kf.download_dataset(ds, tmp_path) is False


def test_optional_failure_warns_without_failing_the_chain(tmp_path, monkeypatch, capsys):
    for name in kf.REGISTRY["player-scores"].files:
        _write(tmp_path, kf.REGISTRY["player-scores"], name)
    monkeypatch.setattr(kf, "auth_configured", lambda: True)
    monkeypatch.setattr(kf, "download_dataset", lambda *a, **k: False)
    rc = kf.main(["--datasets", "player-scores,beat-the-bookie", "--dir", str(tmp_path)])
    assert rc == 0
    assert "WARNING: optional dataset beat-the-bookie" in capsys.readouterr().err


def test_required_failure_still_fails_the_chain(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(kf, "auth_configured", lambda: True)
    monkeypatch.setattr(kf, "download_file", lambda *a, **k: False)
    rc = kf.main(["--datasets", "player-scores", "--dir", str(tmp_path)])
    assert rc == 1
    assert "FAILED: player-scores" in capsys.readouterr().err


def test_check_mode_does_not_fail_on_a_missing_optional_dataset(tmp_path, capsys):
    ds = kf.REGISTRY["player-scores"]
    for name in ds.files:
        _write(tmp_path, ds, name)
    assert kf.main(["--check", "--datasets", "player-scores,beat-the-bookie",
                    "--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "OPTIONAL-MISSING" in out
    assert "beat-the-bookie" in out
