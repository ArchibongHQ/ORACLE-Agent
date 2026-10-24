"""[Phase 2.1 — the Under audit artefact, plan FINAL_CLOSEOUT_PLAN_2026_10_24 §2.1]

Tests for ``tools/oracle_engine/under_audit.py`` and its CLI wiring.

WHY THIS FILE EXISTS
--------------------
The 2.1 counters say how many Under legs are dropped and per family. They cannot
say anything about the Unders we PRICED, which is the 2.2 question: per fixture,
is ``p_model(Under) - p_stats_only(Under)`` beyond 7pp? The artefact answers it,
so these tests pin the three ways such an artefact can lie:

1. **a family rule of its own** — it must import the census's precedence, not
   restate it, or 2.2 would diagnose a family the counters never counted (§ a);
2. **a fabricated zero** — an input we do not have must be ``None`` and named,
   because a zeroed ``p_stats_only`` makes the 7pp flag fire on every record and
   reports a 100 % divergence that is the writer's fault, not the model's (§ b);
3. **a boundary that fires on float noise** — ``0.50 - 0.43`` is
   ``0.07000000000000006``, so exactly-7pp must not be flagged (§ c).

And, the load-bearing one: the flag must change NOTHING. A run with
``--under-audit off`` writes no artefact, and a run with it ON produces a
BYTE-IDENTICAL slate and method artefact (§ d) — compared as bytes on disk, not
as dicts this file built.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from . import directive_select as D
from . import golden
from . import run as R
from . import under_audit as UA

#: A complete candidate in the shape `candidates.build_fixture` emits, for a
#: fixture whose model and the stats ensemble disagree by 7.11pp on the Under.
FULL = {"fixture_id": "ev-1", "market_type": "under25", "is_under": True,
        "p_model": 0.4112, "q_fair": 0.44, "p_stats_only": 0.3401,
        "lamStats": [1.31, 1.09], "lamMarket": [1.44, 1.18], "model_weight": 0.15}


# ── (a) the family rule is the census's, imported rather than copied ─────────
#: One sample per family, deliberately including the precedence collisions: a
#: `bh_` line is a HALVES leg (not goals), `fh_corners_` is corners (not halves),
#: and a union type is goals. A hand table would get at least one of these wrong.
SAMPLES = (("under25", "goals"),
           ("over05", "goals"),
           ("home_or_under25_no", "goals"),
           ("team_home_under25", "team_totals"),
           ("team_away_over15", "team_totals"),
           ("fh_under15_yes", "halves"),
           ("sh_over05", "halves"),
           ("bh_under15_no", "halves"),
           ("corners_under_9_5", "corners"),
           ("fh_corners_over_4_5", "corners"),
           ("cards_under_3_5", "cards"),
           ("btts_no", "other"),
           ("dc_12", "other"),
           ("sot_under_2_5", "other"))


@pytest.mark.parametrize("market_type,family", SAMPLES)
def test_family_of_routes_a_type_off_its_own_tokens(market_type, family):
    assert UA.family_of(market_type) == family
    assert UA.family_of(market_type.upper()) == family, "the rule lower-cases, so case never splits a family"


def test_family_of_is_the_census_rule_and_not_a_second_copy():
    """The 2.1 counters and these records must bucket a leg identically.

    Pinned as object identity plus agreement on the awkward inputs: if a future
    edit pastes the rule into `under_audit`, the two readers can drift and 2.2
    would be diagnosing a family nothing else counts.
    """
    assert UA.family_of_under is D.family_of_under, "reused by import, never restated"
    for bare in (None, "", "   ", "mystery", "(no type)"):
        assert UA.family_of(bare) == D.family_of_under(bare) == "other"
    assert set(UA.FAMILIES) == {"goals", "team_totals", "halves", "corners", "cards", "other"}


# ── (b) exactly nine fields, and a missing input is None, never 0.0 ──────────
def test_record_carries_exactly_the_nine_planned_fields():
    rec = UA.record(FULL, "goals")
    assert tuple(UA.RECORD_KEYS) == ("fixture", "family", "line", "p_model", "q_fair",
                                     "p_stats_only", "mu_stats", "mu_market", "blend_weight")
    assert set(rec) == set(UA.RECORD_KEYS) | {UA.MISSING_KEY}
    assert rec[UA.MISSING_KEY] == []
    assert rec["fixture"] == "ev-1" and rec["family"] == "goals"
    assert rec["line"] == 2.5, "decoded from the type through claims, not guessed"
    assert rec["mu_stats"] == pytest.approx(1.31 + 1.09)
    assert rec["mu_market"] == pytest.approx(1.44 + 1.18)
    assert rec["blend_weight"] == pytest.approx(0.15)


def test_record_marks_a_missing_input_instead_of_zeroing_it():
    """A candidate that carries nothing but its own type.

    `family` and `line` ARE derivable from the type, so they must be present;
    everything else must be ``None`` and named. A 0.0 here would be
    indistinguishable from a real measurement of zero.
    """
    bare = UA.record({"market_type": "under25", "is_under": True}, "goals")
    assert set(bare) == set(UA.RECORD_KEYS) | {UA.MISSING_KEY}
    assert bare[UA.MISSING_KEY] == ["fixture", "p_model", "q_fair", "p_stats_only",
                                    "mu_stats", "mu_market", "blend_weight"]
    for key in bare[UA.MISSING_KEY]:
        assert bare[key] is None, f"{key} must be None, never 0.0"
    assert bare["family"] == "goals" and bare["line"] == 2.5


def test_record_treats_nan_bool_and_ragged_lambdas_as_missing():
    rec = UA.record({"market_type": "under25", "fixture_id": "e", "p_model": float("nan"),
                     "q_fair": True, "lamStats": [1.2], "lamMarket": "n/a",
                     "model_weight": "0.15"}, "goals")
    assert rec["p_model"] is None and "p_model" in rec[UA.MISSING_KEY]
    assert rec["q_fair"] is None, "a bool is not a price"
    assert rec["mu_stats"] is None and rec["mu_market"] is None, "a ragged/absent pair is not 0.0"
    assert rec["blend_weight"] == pytest.approx(0.15), "a numeric string still reads as a number"
    # a type whose claim has no line at all is missing, not 0.0
    no_line = UA.record({"market_type": "btts_no", "is_under": True}, "other")
    assert no_line["line"] is None and "line" in no_line[UA.MISSING_KEY]


# ── (c) the 2.2 flag: > 7pp, and NOT at the boundary ─────────────────────────
def _pair(p_model, p_stats_only) -> dict:
    return {"p_model": p_model, "p_stats_only": p_stats_only}


def test_the_flag_fires_past_seven_points_both_ways():
    assert UA.delta(_pair(0.4112, 0.3401)) == pytest.approx(0.0711)
    assert UA.flagged(_pair(0.4112, 0.3401)) is True            # +7.11pp
    assert UA.flagged(_pair(0.3401, 0.4112)) is True            # -7.11pp: |Δ| is symmetric
    assert UA.flagged(_pair(0.50, 0.429)) is True               # +7.1pp, just outside


def test_the_flag_does_not_fire_at_the_boundary():
    """Exactly 7pp is NOT flagged, float noise included.

    ``0.77 - 0.70`` is ``0.07000000000000006`` in binary floating point, so an
    unrounded ``> 0.07`` would fire on the boundary the plan says must not fire.
    The first assertion states the noise this test exists for; if CPython ever made
    that subtraction exact the assertion (not the behaviour) would need
    revisiting, which is the point of pinning it.

    ``0.50 - 0.43`` happens to land exactly on 0.07, so both spellings of the
    boundary are covered: one that is exact, one that is not.
    """
    assert (0.77 - 0.70) > UA.FLAG_THRESHOLD, "the float noise the rounded delta exists for"
    assert UA.flagged(_pair(0.77, 0.70)) is False               # +7.0pp, with float noise
    assert UA.flagged(_pair(0.50, 0.43)) is False               # +7.0pp exactly
    assert UA.flagged(_pair(0.43, 0.50)) is False               # -7.0pp exactly
    assert UA.flagged(_pair(0.50, 0.431)) is False              # +6.9pp, inside


def test_the_flag_is_undefined_not_false_when_stats_only_p_is_missing():
    """A record with no Δ is `unmeasurable`, and it is counted as such."""
    assert UA.delta(_pair(0.41, None)) is None
    assert UA.flagged(_pair(0.41, None)) is False
    summary = UA.summarize([UA.record({"market_type": "under25", "is_under": True}, "goals")])
    assert summary["records"] == 1 and summary["unmeasurable"] == 1
    assert summary["flaggedOver7pp"] == 0
    assert summary["missingByField"]["p_stats_only"] == 1


# ── the summary block and the document ──────────────────────────────────────
def test_summary_always_prints_all_six_families_and_counts_the_flag():
    recs = [UA.record({**FULL, "fixture_id": "a"}, "goals"),
            UA.record({**FULL, "fixture_id": "b", "p_stats_only": 0.4112}, "corners")]
    summary = UA.summarize(recs)
    assert summary["records"] == 2
    assert set(summary["byFamily"]) == set(UA.FAMILIES)
    assert summary["byFamily"]["goals"] == 1 and summary["byFamily"]["corners"] == 1
    assert summary["byFamily"]["cards"] == 0, "a zero family is a fact, not an omission"
    assert sum(summary["byFamily"].values()) == summary["records"]
    assert summary["flaggedOver7pp"] == 1, "only the +7.11pp goals leg"
    assert summary["flagThreshold"] == UA.FLAG_THRESHOLD == 0.07


def test_build_records_only_the_unders_and_keeps_pool_order():
    pool = [dict(FULL, fixture_id="a"),
            {"market_type": "over25", "is_under": False, "p_model": 0.5},
            dict(FULL, fixture_id="b")]
    doc = UA.build(pool, "2026-10-23")
    assert [r["fixture"] for r in doc["records"]] == ["a", "b"]
    assert doc["audit"] == "under_audit" and doc["version"] == UA.VERSION
    assert doc["date"] == "2026-10-23" and doc["recordKeys"] == list(UA.RECORD_KEYS)
    assert doc["summary"]["records"] == 2


def test_write_audit_writes_lf_json_where_it_is_told(tmp_path):
    recs = UA.records_for([dict(FULL)])
    target = tmp_path / "nested" / "under_audit_2026-10-23.json"
    path = UA.write_audit(recs, "2026-10-23", path=target)
    raw = path.read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"\n"), "LF endings, trailing newline (run.dumps shape)"
    doc = json.loads(raw.decode("utf-8"))
    assert doc["records"] == recs, "the document round-trips the records unchanged"
    assert doc["summary"]["records"] == 1
    assert list(path.parent.glob(".*.tmp")) == [], "the temp file is consumed by os.replace"


def test_the_default_path_is_the_plan_path():
    assert UA.path_for("2026-10-23").as_posix() == ".tmp/under_audit_2026-10-23.json"
    assert UA.path_for("2026-10-23", Path("out")).as_posix() == "out/under_audit_2026-10-23.json"


# ── (d) the wiring: OFF writes nothing, ON changes nothing ───────────────────
DATE = "2026-10-02"
NOW = golden.GOLDEN_NOW_UTC
#: Only events still to come at the golden clock; the three earliest of those.
CUTOFF = "2026-10-02T12:00:00Z"


def _normalised(run: dict) -> list[str]:
    """A run's non-blank stdout lines with its own ``--out`` path folded to ``<out>``.

    The two runs write to different directories, so the only fair comparison of
    their output is path-blind; everything else must match line for line.
    """
    prefix = run["out"]
    # `print` renders the native separator (backslashes on Windows) while
    # `as_posix()` uses forward slashes, so both spellings are folded.
    forms = (prefix.as_posix(), str(prefix))
    lines = []
    for line in run["stdout"].splitlines():
        if not line.strip():
            continue
        for form in forms:
            line = line.replace(form, "<out>")
        lines.append(line)
    return lines



@pytest.fixture(scope="module")
def two_runs(tmp_path_factory) -> dict:
    """The same three-fixture sidecar run twice: ``--under-audit off`` then ``on``.

    Three fixtures carved out of the frozen golden capture, not the whole 224: the
    full day is the right input for a board assertion and the wrong one for a
    two-run A/B — three events already price 76 Under legs into the pool, and the
    comparison needs the same bytes twice rather than a bigger corpus.

    Both runs use ``workers=1`` so the analysis runs in-process (no spawn), and
    the second run is served from `run._MEMO` — which is deliberate: the ON run
    then shares the very dict objects the OFF run's slate was built from, so any
    mutation of the pool by the audit would change the second slate rather than
    hiding behind a fresh recomputation.
    """
    root = tmp_path_factory.mktemp("under_audit")
    events = R.load_sidecar(str(golden.GOLDEN_SIDECAR_PATH))
    keep = [e for e in events if str(e.get("kickoff_utc") or "") >= CUTOFF][:3]
    assert len(keep) == 3, "the golden capture must carry three upcoming events at its own clock"
    sidecar = root / "sidecar.json"
    sidecar.write_text(json.dumps({"date": DATE, "events": keep}), encoding="utf-8")
    runs: dict[str, dict] = {}
    for flag, name in ((False, "off"), (True, "on")):
        out = root / name
        buf = io.StringIO()
        res = R.run(DATE, root / "absent_inputs.json", sidecar, NOW, out, analyst="off",
                    stdout=buf, workers=1, under_audit=flag)
        assert res["exit"] == 0, f"the {name} run must succeed"
        runs[name] = {"out": out, "res": res, "stdout": buf.getvalue()}
    return runs


def test_the_flag_off_writes_no_under_audit_file(two_runs):
    off = two_runs["off"]
    assert list(off["out"].glob("under_audit_*")) == []
    assert not (off["out"] / f"under_audit_{DATE}.json").exists()
    assert off["res"]["underAudit"] is None
    assert "under-audit:" not in off["stdout"], "OFF computes nothing, so it prints nothing"


def test_the_slate_is_byte_identical_with_the_flag_on(two_runs):
    """The load-bearing proof: the artefact cannot reach selection, pricing or the slate.

    Bytes on disk, not dicts built here — a re-serialisation would hide a change
    in key order or number formatting, which is exactly what a downstream
    consumer reads.
    """
    off_out, on_out = two_runs["off"]["out"], two_runs["on"]["out"]
    assert (off_out / f"slate_{DATE}.json").read_bytes() == (on_out / f"slate_{DATE}.json").read_bytes(), \
        "the audit must never touch selection, pricing or the slate"
    assert (off_out / f"method_{DATE}.json").read_bytes() == \
        (on_out / f"method_{DATE}.json").read_bytes(), "nor the §12 method records"


def test_the_flag_on_records_one_leg_per_under_the_census_counted(two_runs):
    on = two_runs["on"]
    path = on["out"] / f"under_audit_{DATE}.json"
    assert path.is_file() and on["res"]["underAudit"] == path
    doc = json.loads(path.read_text(encoding="utf-8"))
    recs = doc["records"]
    assert recs, "the three-fixture sidecar prices Under legs"
    assert doc["summary"]["records"] == len(recs)
    # the artefact covers exactly the Unders the run-level census counted, in a
    # run that did not write it too: the collector and the counter agree.
    assert len(recs) == on["res"]["census"]["underLegs"]
    assert len(recs) == two_runs["off"]["res"]["census"]["underLegs"]
    assert set(doc["summary"]["byFamily"]) == set(UA.FAMILIES)
    assert sum(doc["summary"]["byFamily"].values()) == len(recs)
    assert all(set(r) == set(UA.RECORD_KEYS) | {UA.MISSING_KEY} for r in recs)
    assert all(r["family"] in UA.FAMILIES for r in recs)
    assert all(r["p_model"] is not None for r in recs), "a priced Under has a model p"
    assert all(r["fixture"] for r in recs)
    # whatever the engine stamps today, nothing is half-invented: a record either
    # has a stats-only p or NAMES it missing, never a silent 0.0
    assert all((r["p_stats_only"] is None) == ("p_stats_only" in r[UA.MISSING_KEY]) for r in recs)
    measurable = [r for r in recs if r["p_stats_only"] is not None]
    assert doc["summary"]["unmeasurable"] == len(recs) - len(measurable)
    assert doc["summary"]["flaggedOver7pp"] == sum(1 for r in measurable if UA.flagged(r))


def test_the_audit_line_never_displaces_the_closing_wrote_line(two_runs):
    """`wrote <path>` stays the last stdout line, and OFF's output is unchanged.

    Filtering the one new line out of the ON run must reproduce the OFF run's
    output exactly — the additive-only claim, at the level an operator sees.
    """
    on_lines = _normalised(two_runs["on"])
    off_lines = _normalised(two_runs["off"])
    assert "under-audit:" in two_runs["on"]["stdout"]
    assert on_lines[-1].startswith("wrote "), "the documented last line is still last"
    assert [ln for ln in on_lines if not ln.startswith("under-audit:")] == off_lines
    audit_line = next(ln for ln in on_lines if ln.startswith("under-audit:"))
    assert f"under_audit_{DATE}.json" in audit_line


def test_a_failed_artefact_write_does_not_lose_the_board(tmp_path):
    """A diagnostic that cannot be written reports on stderr and returns None.

    `run._write_under_audit` is called between a written slate and the closing
    `wrote` line, so raising here would turn a delivered board into a crashed run.
    """
    blocker = tmp_path / "notadir"
    blocker.write_text("a file where a directory is wanted", encoding="utf-8")
    stdout, stderr = io.StringIO(), io.StringIO()
    got = R._write_under_audit([dict(FULL)], "2026-10-23", blocker, stdout, stderr)
    assert got is None
    assert "under-audit: not written" in stderr.getvalue()
    assert stdout.getvalue() == "", "nothing is announced as written when nothing was"


def test_the_cli_rejects_an_unknown_under_audit_value():
    """The flag is `on|off` only, and OFF is the default — `main` exits 2 on a typo."""
    assert R.main(["--date", DATE, "--sidecar", "unused.json", "--now", NOW,
                   "--out", "unused", "--under-audit", "maybe"]) == 2
