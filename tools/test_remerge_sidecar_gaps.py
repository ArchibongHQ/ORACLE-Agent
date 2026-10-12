"""remerge_sidecar_gaps: fill-only, idempotent, tolerant of bad store files.
No network; store paths are redirected into tmp_path."""
import json

import pytest

try:
    import remerge_sidecar_gaps as rm
except ImportError:  # repo root on sys.path instead of tools/
    from tools import remerge_sidecar_gaps as rm

sf = rm.sf


@pytest.fixture
def env(tmp_path, monkeypatch):
    inj = tmp_path / "injuries.json"
    ref = tmp_path / "referee_assignments.json"
    cards = tmp_path / "referee_cards.json"
    monkeypatch.setattr(sf, "_INJURIES_PATH", inj)
    monkeypatch.setattr(sf, "_REFEREE_ASSIGNMENTS_PATH", ref)
    monkeypatch.setattr(sf, "_REFEREE_CARDS_PATH", cards)
    inj.write_text(json.dumps({"injuries": [
        {"home": "Alpha FC", "away": "Beta FC", "home_injuries": [{"name": "P1"}],
         "away_injuries": [], "home_count": 1, "away_count": 0},
        {"home": "Gamma", "away": "Delta", "home_injuries": [{"name": "NEW"}],
         "away_injuries": [], "home_count": 1, "away_count": 0},
    ]}), encoding="utf-8")
    ref.write_text(json.dumps({"assignments": [
        {"home": "Alpha FC", "away": "Beta FC", "referee": "R. Ref"},
        {"home": "Gamma", "away": "Delta", "referee": "NEW REF"},
    ]}), encoding="utf-8")
    side = tmp_path / "sportybet_today.json"
    return side


def _write_side(side, events):
    side.write_text(json.dumps({"date": "2026-10-12", "events": events, "coverage": {"k": 1}}), encoding="utf-8")


def _read(side):
    return json.loads(side.read_text(encoding="utf-8"))


def test_fills_missing_blocks_and_keeps_other_payload_keys(env):
    _write_side(env, [{"home": "Alpha FC", "away": "Beta FC", "league": "L", "liveInjuries": None, "referee": None}])
    r = rm.remerge_sidecar(env)
    assert r["status"] == "ok:updated" and r["injuries_filled"] == 1 and r["referee_filled"] == 1
    d = _read(env)
    ev = d["events"][0]
    assert ev["liveInjuries"]["home"] == {"count": 1, "players": [{"name": "P1"}]}
    assert ev["referee"]["name"] == "R. Ref"
    assert d["coverage"] == {"k": 1} and d["date"] == "2026-10-12"


def test_keeps_existing_non_empty_entries(env):
    keep_inj = {"home": {"count": 2, "players": [{"name": "KEEP"}]}, "away": {"count": 0, "players": []}}
    keep_ref = {"name": "Existing Ref", "cardsRate": 4.1, "cardsRateSrc": "empirical"}
    _write_side(env, [{"home": "Gamma", "away": "Delta", "league": "L", "liveInjuries": keep_inj, "referee": keep_ref}])
    before = env.read_bytes()
    r = rm.remerge_sidecar(env)
    assert r["status"] == "ok:no changes"
    assert env.read_bytes() == before


def test_replaces_empty_existing_injuries_block_but_never_with_empty(env):
    empty = {"home": {"count": 0, "players": []}, "away": {"count": 0, "players": []}}
    _write_side(env, [{"home": "Gamma", "away": "Delta", "league": "L", "liveInjuries": empty, "referee": None}])
    rm.remerge_sidecar(env)
    assert _read(env)["events"][0]["liveInjuries"]["home"]["count"] == 1
    # an unmatched fixture stays untouched (unknown never written)
    _write_side(env, [{"home": "Nobody", "away": "Else", "league": "L", "liveInjuries": None, "referee": None}])
    r = rm.remerge_sidecar(env)
    assert r["status"] == "ok:no changes"
    assert _read(env)["events"][0]["liveInjuries"] is None


def test_idempotent_second_run_does_not_touch_file(env):
    _write_side(env, [{"home": "Alpha FC", "away": "Beta FC", "league": "L"}])
    assert rm.remerge_sidecar(env)["status"] == "ok:updated"
    after_first = env.read_bytes()
    mtime = env.stat().st_mtime_ns
    r = rm.remerge_sidecar(env)
    assert r["status"] == "ok:no changes" and r["injuries_filled"] == 0 and r["referee_filled"] == 0
    assert env.read_bytes() == after_first and env.stat().st_mtime_ns == mtime
    assert not list(env.parent.glob("*.tmp"))


@pytest.mark.parametrize("body", ["{not json", "[1, 2]", '{"injuries": [1, "x", null]}', '{"assignments": "oops"}'])
def test_malformed_store_files_are_tolerated(env, body):
    (env.parent / "injuries.json").write_text(body, encoding="utf-8")
    (env.parent / "referee_assignments.json").write_text(body, encoding="utf-8")
    _write_side(env, [{"home": "Alpha FC", "away": "Beta FC", "league": "L"}])
    before = env.read_bytes()
    r = rm.remerge_sidecar(env)
    assert r["status"] == "ok:no changes"
    assert env.read_bytes() == before


def test_missing_store_files_and_missing_or_bad_sidecar(env):
    (env.parent / "injuries.json").unlink()
    (env.parent / "referee_assignments.json").unlink()
    _write_side(env, [{"home": "Alpha FC", "away": "Beta FC"}])
    assert rm.remerge_sidecar(env)["status"] == "ok:no changes"
    assert rm.remerge_sidecar(env.parent / "absent.json")["status"].startswith("skipped:no readable sidecar")
    env.write_text("{broken", encoding="utf-8")
    assert rm.remerge_sidecar(env)["status"].startswith("skipped:no readable sidecar")
    env.write_text(json.dumps({"events": []}), encoding="utf-8")
    assert rm.remerge_sidecar(env)["status"] == "skipped:sidecar has no events"


def test_cli_exit_zero_and_prints_status(env, capsys):
    _write_side(env, [{"home": "Alpha FC", "away": "Beta FC", "league": "L"}])
    assert rm.main(["--sidecar", str(env)]) == 0
    assert "ok:updated" in capsys.readouterr().out


def test_unknown_side_stays_null_in_the_sidecar_not_zero(env):
    """The legacy loader drops *_status and coerces null counts to 0; remerge must re-mark the side."""
    (env.parent / "injuries.json").write_text(json.dumps({"injuries": [
        {"home": "Alpha FC", "away": "Beta FC", "home_injuries": [{"name": "P1"}], "away_injuries": None,
         "home_count": 1, "away_count": None, "home_status": "listed", "away_status": "unknown",
         "source": "google_ai_mode"}]}), encoding="utf-8")
    _write_side(env, [{"home": "Alpha FC", "away": "Beta FC", "league": "L", "liveInjuries": None}])
    assert rm.remerge_sidecar(env)["status"] == "ok:updated"
    li = _read(env)["events"][0]["liveInjuries"]
    assert li["home"] == {"count": 1, "players": [{"name": "P1"}]} and li["away"] is None
    before = env.read_bytes()
    assert rm.remerge_sidecar(env)["status"] == "ok:no changes"  # idempotent with a null side
    assert env.read_bytes() == before


def test_sidecar_changed_right_before_replace_is_not_clobbered(env, monkeypatch):
    """A scrape rewriting the sidecar between our read and our replace must win."""
    _write_side(env, [{"home": "Alpha FC", "away": "Beta FC", "league": "L"}])
    original_replace = rm.atomic_replace_with_retry
    replaced = []
    monkeypatch.setattr(rm, "atomic_replace_with_retry", lambda s, d: replaced.append((s, d)) or original_replace(s, d))
    real_loader = sf._load_referee_assignments_table

    def loader_then_scrape_writes():  # runs after our read, before our write
        _write_side(env, [{"home": "Alpha FC", "away": "Beta FC", "league": "L", "scraped": "NEW"}])
        return real_loader()

    monkeypatch.setattr(sf, "_load_referee_assignments_table", loader_then_scrape_writes)
    r = rm.remerge_sidecar(env)
    assert r["status"] == "skipped:sidecar changed during remerge" and replaced == []
    assert _read(env)["events"][0].get("scraped") == "NEW"
    assert not list(env.parent.glob("*.tmp"))


def test_temp_file_name_is_unique_per_run(env, monkeypatch):
    """Two overlapping runs (acquire hook + 07:00 job) must not share one temp file."""
    names = []
    original = rm.atomic_replace_with_retry
    monkeypatch.setattr(rm, "atomic_replace_with_retry", lambda s, d: names.append(s.name) or original(s, d))
    for _ in range(2):
        _write_side(env, [{"home": "Alpha FC", "away": "Beta FC", "league": "L"}])
        rm.remerge_sidecar(env)
    assert len(names) == 2 and names[0] != names[1] and all(n.endswith(".remerge.tmp") for n in names)
