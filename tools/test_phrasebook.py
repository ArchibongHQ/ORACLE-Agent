"""Every phrasebook entry renders its sample, and every sample passes the linter.

This is the contract that makes the phrasebook safe to extend: a new entry that
breaks a rule, or that names a slot the linter cannot fill, fails here rather
than in a delivered report.

It also checks the two formatters agree. TypeScript and Python read the same
JSON, so a disagreement is a bug in one of them, not a wording choice.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
RUNTIME_SCRIPTS = REPO / "packages" / "runtime" / "scripts"
ENGINE_STE = REPO / "packages" / "engine" / "src" / "report" / "ste"
BOOK = ENGINE_STE / "phrasebook.json"

sys.path.insert(0, str(REPO))
from tools.ste_lint.lint import load_wordlists  # noqa: E402

spec = importlib.util.spec_from_file_location("ste_phrase", RUNTIME_SCRIPTS / "ste_phrase.py")
ste_phrase = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ste_phrase)

WL = load_wordlists()
ENTRIES = {
    code: entry
    for code, entry in json.loads(BOOK.read_text(encoding="utf-8")).items()
    if not code.startswith("$") and isinstance(entry, dict) and "text" in entry
}
SLOT = re.compile(r"\{(\w+)(?:\|([^}]+))?\}")


def rendered(code: str) -> str:
    return ste_phrase.phrase(code, ENTRIES[code]["sample"])


# ── shape ───────────────────────────────────────────────────────────────────


def test_the_book_is_not_empty():
    assert len(ENTRIES) > 50, "the phrasebook lost its entries"


def test_every_entry_declares_the_slots_its_text_uses():
    for code, entry in ENTRIES.items():
        used = {m.group(1) for m in SLOT.finditer(entry["text"])}
        declared = set(entry["params"])
        assert used == declared, f"{code}: text uses {used - declared}, declares {declared - used}"


def test_every_entry_has_a_sample():
    for code, entry in ENTRIES.items():
        assert "sample" in entry, f"{code} has no sample, so no test renders it"
        missing = set(entry["params"]) - set(entry["sample"])
        assert not missing, f"{code}: the sample omits {missing}, so no test fills them"


def test_every_entry_has_a_ste_sentence_type():
    for code, entry in ENTRIES.items():
        assert entry["type"] in ("descriptive", "procedural"), code


def test_no_code_collides_after_normalisation():
    assert len(set(c.lower() for c in ENTRIES)) == len(ENTRIES)


# ── the promise: every sample is STE-clean ──────────────────────────────────


@pytest.mark.parametrize("code", sorted(ENTRIES))
def test_every_sample_passes_the_linter(code):
    from tools.ste_lint import lint_text

    text = rendered(code)
    errors = [v for v in lint_text(text, kind=ENTRIES[code]["type"], wl=WL) if v.severity == "error"]
    assert errors == [], f"{code}: {text!r} -> {[v.as_dict() for v in errors]}"


@pytest.mark.parametrize("code", sorted(ENTRIES))
def test_every_sample_has_no_truncation_or_plural_bracket(code):
    text = rendered(code)
    assert "\u2026" not in text, code
    assert "(s)" not in text, code
    assert ";" not in text, code


def test_the_book_carries_no_banned_prose():
    banned = ("de-vig", "\u03bb", "\u03bc", "corroboration(s)", "tally-supremacy", "SEAT-CARRY")
    for code, entry in ENTRIES.items():
        text = entry["text"]
        for token in banned:
            assert token not in text, f"{code} still says {token}"


def test_the_book_uses_one_term_for_each_thing():
    """Rule W2, enforced on the templates themselves."""
    banned = {
        r"\bpicks?\b": "selection",
        r"\btips?\b": "selection",
        r"\bbets?\b": "selection",
        r"\bgames?\b": "match",
        r"\bfixtures?\b": "match",
        r"\btrue probability\b": "model probability",
        r"\bbook probability\b": "fair probability",
    }
    for code, entry in ENTRIES.items():
        text = entry["text"].lower()
        for pattern, right in banned.items():
            # "SportyBet before" contains "bet"; the word boundary is the point.
            assert not re.search(pattern, text), f"{code} uses {pattern}, not '{right}'"


# ── the formatter itself ────────────────────────────────────────────────────


def test_oracle_is_the_subject_of_every_decision_sentence():
    """The owner's 2026-10-03 decision, enforced on the output.

    The book was written from the plan, which said "The engine did not select".
    The decision is applied on the way out so a template can never reintroduce
    the other subject, which is why this asserts the rendered text rather than
    the template text.
    """
    for code, entry in ENTRIES.items():
        text = rendered(code)
        assert "The engine" not in text, f"{code}: {text!r}"
        assert "the engine" not in text, f"{code}: {text!r}"


def test_the_subject_rewrite_covers_the_possessive():
    # "the engine's" must not become "ORACLE's" plus a stranded apostrophe.
    assert ste_phrase.normalise("The engine did not run. The engine's own rule.") == (
        "ORACLE did not run. ORACLE's own rule."
    )
    assert ste_phrase.normalise("the engine did not run") == "ORACLE did not run"


def test_a_missing_code_raises():
    with pytest.raises(KeyError):
        ste_phrase.phrase("veto.does_not_exist", {})


def test_a_missing_slot_raises():
    with pytest.raises(KeyError):
        ste_phrase.phrase("veto.min_edge", {"market": "Over 2.5 Goals"})


def test_number_formats():
    assert ste_phrase.phrase("veto.min_edge", {"market": "M", "edge": -2.0, "min": 1.5}).endswith(
        "The edge is -2.0 percentage points. The minimum edge is 1.5 percentage points."
    )
    text = ste_phrase.phrase("veto.min_edge", {"market": "M", "edge": 3.25, "min": 1.5})
    assert "+3.2" in text or "+3.3" in text  # toFixed rounds half away from zero in JS
    assert "2 decimal places" not in text


def test_plural_form():
    one = ste_phrase.phrase("rationale.corroboration", {"market": "M", "n": 1})
    many = ste_phrase.phrase("rationale.corroboration", {"market": "M", "n": 4})
    assert "1 data source agrees" in one
    assert "4 data sources agree" in many

def test_an_unknown_format_raises():
    with pytest.raises(ValueError):
        ste_phrase._format(1, "furlongs")


def test_cli_renders_one_code():
    proc = subprocess.run(
        [sys.executable, str(RUNTIME_SCRIPTS / "ste_phrase.py"), "veto.deep_total_no_xg",
         "market=Over 3.5 Goals"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    # ORACLE is the subject, per the owner's 2026-10-03 decision.
    assert proc.stdout.strip().startswith("ORACLE did not select Over 3.5 Goals.")


# ── both formatters agree ───────────────────────────────────────────────────


def test_the_python_formatter_reads_the_same_json_as_typescript():
    src = (ENGINE_STE / "phrase.ts").read_text(encoding="utf-8")
    for fmt in ("1dp", "signed_1dp", "pct0", "pct1", "odds2", "plural:"):
        assert fmt in src, f"the TS formatter does not implement '{fmt}'"
        assert fmt in (RUNTIME_SCRIPTS / "ste_phrase.py").read_text(encoding="utf-8")


def test_the_typescript_formatter_builds_and_agrees_with_python(tmp_path):
    """Run the TS formatter through node and compare, entry by entry."""
    ts = REPO / "packages" / "engine" / "dist"
    if not (ts / "report" / "ste" / "phrase.js").exists():
        pytest.skip("the engine is not built; run pnpm --filter @oracle/engine build")
    runner = tmp_path / "run.mjs"
    # Node's ESM loader needs a file:// URL for an import specifier, and a real
    # path for readFileSync.
    phrase_js = (ts / "report" / "ste" / "phrase.js").as_uri()
    book_path = str(BOOK).replace("\\", "/")
    runner.write_text(
        "import { loadPhrasebook, phrase } from "
        f"{phrase_js!r};\n"
        f"const book = loadPhrasebook({book_path!r});\n"
        "const code = process.argv[2];\n"
        "console.log(phrase(code, book[code].sample, "
        f"{book_path!r}));\n",
        encoding="utf-8",
    )
    for code in sorted(ENTRIES):
        proc = subprocess.run(
            ["node", str(runner), code], capture_output=True, text=True, encoding="utf-8"
        )
        assert proc.returncode == 0, f"{code}: {proc.stderr}"
        assert proc.stdout.strip() == rendered(code), code
