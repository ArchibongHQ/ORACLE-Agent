"""The committed STE gate fixture must still see everything the report shows.

`tools/ste_gate_fixture.py` records the fixture with every `<script>` body
removed, because about half the rendered report is a JSON payload the linter is
not supposed to read and a 2.4 MB blob does not belong in git. That is a claim
about the linter, and this test is what stops it from becoming a stale claim.

If someone teaches the linter to read a script, or moves text inside one, the
trimmed fixture would quietly stop covering it and the gate would pass on less
than it claims to. So the whole report and the trimmed fixture are linted here
and compared on every rule. They must agree exactly, or this fails and the
fixture is rebuilt whole.

The comparison is on counts, because that is what the ratchet gates on, and on
the node count, because that is what says "the same text was examined". The
per-violation sentences are compared too - a count can match while the linter
reads a different sentence in its place.
"""

from __future__ import annotations

import gzip
import importlib.util
import json
import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

FIXTURE_DIR = REPO / "tools" / "testdata" / "ste_golden"
PROVENANCE = FIXTURE_DIR / "ste-fixture-provenance.json"


def _load(name: str, path: pathlib.Path):
    """Load a repo module by path, registering it so @dataclass works."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


fixture_tool = _load("ste_gate_fixture", REPO / "tools" / "ste_gate_fixture.py")
tagger = _load("_ste_tag", REPO / "packages" / "runtime" / "scripts" / "ste_tag.py")

from tools.ste_lint.lint import lint_html, load_wordlists  # noqa: E402


def _fixture() -> pathlib.Path:
    assert PROVENANCE.is_file(), (
        f"missing {PROVENANCE}; rebuild the fixture with tools/ste_gate_fixture.py"
    )
    record = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    path = REPO / record["fixture"]
    assert path.is_file(), f"provenance names {path}, which does not exist"
    return path


def _whole_report() -> pathlib.Path | None:
    """The untrimmed report the fixture came from, when it is still on disk."""
    record = json.loads(PROVENANCE.read_text(encoding="utf-8")) if PROVENANCE.is_file() else {}
    source = record.get("source_report")
    if not source:
        return None
    path = pathlib.Path(source)
    return path if path.is_file() else None


def test_the_fixture_holds_no_script_bodies():
    """The trim actually happened, and left the tags in place.

    Without this, a bug in the recorder would write a whole report and every
    other test here would pass while the repository carried 2.4 MB.
    """
    html = gzip.open(_fixture(), "rt", encoding="utf-8").read()
    assert "<script" in html, "the fixture has no script element at all"
    bodies = fixture_tool.SCRIPT_BODY.findall(html)
    assert bodies, "expected at least one script element in the fixture"
    non_empty = [b for _open, body, _close in bodies if body.strip()]
    assert non_empty == [], (
        f"{len(non_empty)} script body/bodies survived into the fixture; "
        "the trim did not run"
    )


def test_the_fixture_still_lints_the_whole_report():
    """The load-bearing check: trimming the payload must not hide a finding.

    This is the whole reason the trim is allowed. Every rule count, the node
    count and the exact set of violations have to match what the untrimmed
    document produces.
    """
    fixture = _fixture()
    whole = _whole_report()
    if whole is None:
        # `_whole_report()` returns None precisely for this case: the untrimmed
        # report lives under `.tmp/`, which is gitignored, so it exists on a
        # machine that has run `pnpm replay:golden` and nowhere else. Asserting
        # it is present made this fail on every clean checkout - CI included -
        # while `_whole_report`'s own signature already said absence was
        # expected. The cross-check needs both documents, so it is skipped, and
        # the sibling tests above still run because they read only the
        # committed fixture.
        pytest.skip(
            "the untrimmed report is not on disk, so the trim cannot be "
            "cross-checked here; run `pnpm replay:golden` to exercise it"
        )

    wl = load_wordlists()
    trimmed_html = gzip.open(fixture, "rt", encoding="utf-8").read()
    whole_html = whole.read_text(encoding="utf-8")

    # The fixture must be exactly what the recorder would produce, so a fixture
    # edited by hand cannot drift past this test.
    assert trimmed_html == fixture_tool.trim_scripts(whole_html), (
        "the committed fixture is not the trimmed form of the source report"
    )

    a = lint_html(tagger.tag_document(whole_html), wl=wl)
    b = lint_html(tagger.tag_document(trimmed_html), wl=wl)

    assert b.nodes_linted == a.nodes_linted, (
        f"the fixture lints {b.nodes_linted} nodes and the whole report "
        f"{a.nodes_linted}; the trim changed what is examined"
    )
    assert b.nodes_untagged == a.nodes_untagged
    assert len(b.warnings) == len(a.warnings)

    by_rule_a = a.counts_by_rule()
    by_rule_b = b.counts_by_rule()
    assert by_rule_b == by_rule_a, (
        f"rule counts differ.\n whole:   {by_rule_a}\n trimmed: {by_rule_b}"
    )

    sentences_a = sorted((v.rule, v.severity, v.sentence) for v in a.errors)
    sentences_b = sorted((v.rule, v.severity, v.sentence) for v in b.errors)
    assert sentences_b == sentences_a, (
        "the same counts came from different sentences, so the trim changed which "
        "text the linter read, not only how much"
    )


def test_the_provenance_matches_the_fixture_on_disk():
    """The recorded sizes and hash must describe the committed file, not an old one."""
    import hashlib

    record = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    path = REPO / record["fixture"]
    assert path.stat().st_size == record["fixture_bytes"]
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    assert digest.hexdigest() == record["fixture_sha256"], (
        "the fixture's sha256 does not match its provenance record"
    )
    assert record["script_bytes_removed"] > 0, "the recorder removed nothing"