"""CI gate: lint the REAL delivered report, not a synthetic 321-node fixture.

Why this exists
---------------
``tools/test_render_ste.py`` runs in CI (``python -m pytest tools/ -q``) and
asserts zero linter errors, but it builds its own two-candidate fixture. The
report that actually ships has ~39k to ~145k visible nodes. CI was therefore
certifying a document roughly 400x smaller than the delivered one.

The renderer's own gate cannot close the gap either: ``render_top39_html.py``
logs its findings and never raises (non-blocking by design, and correct by
design), and CI cannot run the renderer at all because it has no SportyBet
sidecar and no engine board, so CI cannot produce an 18 MB report.

So the report itself has to be committed as a fixture. This script is the gate
that reads it: tag, lint, compare against a recorded baseline, exit non-zero on
a regression. It is stdlib only, and it takes the report path as an argument so
it lints whatever the caller points it at rather than a path baked into CI.

Why the gate is a RATCHET and not ``== 0``
------------------------------------------
A hard zero gate cannot be adopted honestly on arrival. The real report already
carries thousands of findings against the current rule set (the 39k-node
fixture measures ~6,000 errors across 11 rules, ~63% of them W1 unapproved
words). Wiring ``exit 1 if errors > 0`` to CI would paint the branch red the
first time it ran, and a gate that is red on arrival gets deleted or given
``continue-on-error`` within a week. That is not a hypothetical risk, it is the
standard fate of a debt gate.

So the gate asserts a property that is true today and can only be made truer:
**no rule's error count may increase, and no node may become untagged.** The
baseline is recorded from the current real report, then ratcheted down as the
renderer is fixed. Each PR that removes findings locks the improvement in; each
PR that adds some is blocked and has to pay down the same number elsewhere.
Monotonic per-rule decrease is the only debt gate that survives contact with a
schedule.

Rule counts are compared per rule, not on the total. A total lets one rule be
paid down by another getting worse, which is exactly the trade a debt gate must
refuse to make. ``nodes_untagged`` is gated separately and identically, because
an untagged node is a node no rule runs against, and a ratchet that ignored it
would reward deleting tags.

Usage
-----
    # check (the CI mode): ratchet against the recorded baseline
    python tools/ste_gate.py tools/testdata/ste_golden/report.html

    # record or lower the baseline (deliberate, reviewed; never automatic)
    python tools/ste_gate.py tools/testdata/ste_golden/report.html --baseline

    # also emit the findings JSON that CI uploads as an artifact
    python tools/ste_gate.py report.html --findings out/ste-gate.json

    # triage a candidate baseline before committing it
    python tools/ste_gate.py report.html --baseline-in out/candidate.json

Exit codes
----------
    0  no rule regressed (or ``--baseline`` was written)
    1  RATCHET FAILURE: a rule's error count, or nodes_untagged, increased
    3  ABORT: the report is missing/unreadable, nodes_linted == 0, or the W1
       dictionary is absent.  Distinct from 1 because 1 is a statement about
       the report and 3 is a statement about the gate not having run.

Recording the baseline is itself a policy decision: it lowers the bar. Do it
when the change is a deliberate rule retirement or a fixture swap, and say so in
the PR. Note also that any edit to the rule set or the word lists moves every
number, so the baseline has to be re-recorded on a quiet tree or the next run
reports a regression that nobody caused in their own diff.

Adding or refreshing the fixture
--------------------------------
The fixture is RECORDED, not copied off someone's Downloads folder. It comes from
the golden replay, which is deterministic against a committed sidecar, so anyone
can rebuild it and get the same bytes:

    pnpm replay:golden
    python tools/ste_gate_fixture.py \\
       .tmp/replay/2026-10-02/reports/oracle-top39-bets-2026-10-02.html
    python tools/ste_gate.py \\
       tools/testdata/ste_golden/oracle-top39-bets-2026-10-02.html.gz --baseline
    python -m pytest tools/test_ste_gate_fixture.py -q

``ste_gate_fixture.py`` stores it gzipped (this script reads ``.gz``
transparently) and removes every ``<script>`` body first: about half the rendered
report is the raw JSON scrape payload, which the linter does not read and which
would otherwise be a 2.4 MB blob in git. ``tools/test_ste_gate_fixture.py`` proves
the trim is lossless by linting the whole document too and requiring identical
counts AND identical sentences, so the fixture cannot quietly stop covering the
report it claims to gate.

The missing-fixture abort message repeats these commands, so the fix is always on
screen at the moment it is needed.
"""
from __future__ import annotations

import argparse
import gzip
import importlib.util
import json
import pathlib
import sys
import time
import types

REPO = pathlib.Path(__file__).resolve().parents[1]
TAGGER = REPO / "packages" / "runtime" / "scripts" / "ste_tag.py"
BASELINE_DEFAULT = REPO / "tools" / "testdata" / "ste_golden" / "baseline.json"

EXIT_OK = 0
EXIT_REGRESSION = 1
EXIT_ABORT = 3

SCHEMA = 1

# The board date of the committed fixture. It names the fixture the abort message
# tells a reader to rebuild, and nothing reads it otherwise - the gate takes its
# report path as an argument on purpose, so it lints whatever it is pointed at
# rather than a path baked into the script.
FIXTURE_DATE = "2026-10-02"
FIXTURE_REL = f"tools/testdata/ste_golden/oracle-top39-bets-{FIXTURE_DATE}.html.gz"
FIXTURE_REPORT = (
    f".tmp/replay/{FIXTURE_DATE}/reports/oracle-top39-bets-{FIXTURE_DATE}.html"
)

# [2026-10-04] The fixture is produced by the replay harness rather than copied
# from a Downloads folder, so the abort message gives the two commands that
# actually work. The previous hint told someone to `cp` a file off their own
# machine, which is how the old fixture ended up unreproducible.
ADD_FIXTURE = f"""pnpm replay:golden
python tools/ste_gate_fixture.py {FIXTURE_REPORT}
python tools/ste_gate.py {FIXTURE_REL} --baseline
python -m pytest tools/test_ste_gate_fixture.py -q"""


# ── loading the two halves of the toolchain ─────────────────────────────────


def _load_tagger() -> types.ModuleType:
    """Import ste_tag.py by file path.

    ``packages/runtime/scripts/`` is not a package and must not become one, so
    the directory is never added to ``sys.path``. importlib loads the single
    module and nothing else becomes importable as a side effect.
    """
    if not TAGGER.is_file():
        raise FileNotFoundError(f"tagger not found: {TAGGER}")
    spec = importlib.util.spec_from_file_location("_ste_gate_tagger", TAGGER)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot build an import spec for {TAGGER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "tag_document"):
        raise ImportError(f"{TAGGER} does not define tag_document()")
    return module


def _load_linter():
    """Import the linter package. ``tools`` is a PEP 420 namespace package."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from tools.ste_lint.lint import lint_html, load_wordlists

    return lint_html, load_wordlists


def read_html(path: pathlib.Path) -> str:
    """Read a report, transparently gunzipping a ``.gz`` fixture."""
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return handle.read()
    return path.read_text(encoding="utf-8")


# ── abort reporting ─────────────────────────────────────────────────────────


def abort(reason: str, hint: str | None = None) -> int:
    """Print an unmistakable failure and return EXIT_ABORT.

    A gate that cannot see the document must never look green, and it must never
    look like an ordinary lint failure either: exit 1 means "the report got
    worse", exit 3 means "the gate did not run". They call for different fixes,
    so they get different banners and different exit codes.
    """
    bar = "!" * 78
    print(bar, file=sys.stderr)
    print("STE GATE ABORTED - THE GATE DID NOT RUN. This is NOT a clean result.", file=sys.stderr)
    print(bar, file=sys.stderr)
    print(f"reason: {reason}", file=sys.stderr)
    if hint:
        print("", file=sys.stderr)
        print("to fix:", file=sys.stderr)
        for line in hint.strip().splitlines():
            print(f"  {line}", file=sys.stderr)
    print(bar, file=sys.stderr)
    print(f"exiting {EXIT_ABORT}; nothing was linted, so nothing was gated.", file=sys.stderr)
    return EXIT_ABORT


# ── the baseline ────────────────────────────────────────────────────────────


def measurements(report_path: pathlib.Path, html: str) -> dict:
    """Tag the document, lint it, and reduce the result to gateable numbers."""
    tagger = _load_tagger()
    lint_html, load_wordlists = _load_linter()

    started = time.perf_counter()
    tagged = tagger.tag_document(html)
    tagged_at = time.perf_counter()
    report = lint_html(tagged, wl=load_wordlists())
    done = time.perf_counter()

    if report.nodes_linted == 0:
        raise RuntimeError(
            "nodes_linted == 0: the linter walked the document and found no "
            "visible text to check. The gate would have passed while inspecting "
            "nothing, which is the exact failure this check exists to catch."
        )

    return {
        "schema": SCHEMA,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "report": report_path.name,
        "report_bytes": report_path.stat().st_size,
        "w1_enabled": report.w1_enabled,
        "warnings": len(report.warnings),
        "notes": list(report.notes),
        "nodes_linted": report.nodes_linted,
        "nodes_untagged": report.nodes_untagged,
        "total_errors": len(report.errors),
        "errors_by_rule": dict(sorted(report.counts_by_rule().items())),
        "seconds": {
            "tag": round(tagged_at - started, 3),
            "lint": round(done - tagged_at, 3),
            "total": round(done - started, 3),
        },
    }


def write_baseline(path: pathlib.Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def read_baseline(path: pathlib.Path) -> dict:
    # utf-8-sig, not utf-8: a baseline edited by PowerShell, Excel or Notepad on
    # this Windows-first repo arrives with a BOM, and a gate that aborts on a
    # BOM reads as "your baseline is corrupt" rather than "strip one byte".
    raw = path.read_text(encoding="utf-8-sig")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("baseline is not a JSON object")
    for key in ("nodes_untagged", "errors_by_rule", "total_errors"):
        if key not in data:
            raise KeyError(f"baseline has no {key!r} field")
    return data


# ── the comparison ──────────────────────────────────────────────────────────


def compare(current: dict, baseline: dict) -> tuple[list[str], int]:
    """Return (regression messages, total improvement). Never raises on a diff."""
    regressions: list[str] = []
    improved = 0

    base_rules: dict[str, int] = dict(baseline.get("errors_by_rule") or {})
    cur_rules: dict[str, int] = dict(current.get("errors_by_rule") or {})

    for rule in sorted(set(base_rules) | set(cur_rules)):
        was = int(base_rules.get(rule, 0))
        now = int(cur_rules.get(rule, 0))
        delta = now - was
        if delta > 0:
            regressions.append(f"rule {rule}: {was} -> {now} errors (+{delta})")
        elif delta < 0:
            improved += -delta

    was_untagged = int(baseline.get("nodes_untagged", 0))
    now_untagged = int(current.get("nodes_untagged", 0))
    if now_untagged > was_untagged:
        regressions.append(
            f"nodes_untagged: {was_untagged} -> {now_untagged} "
            f"(+{now_untagged - was_untagged} nodes are no longer linted by anything)"
        )

    return regressions, improved


def print_table(current: dict, baseline: dict | None) -> None:
    base_rules: dict[str, int] = dict((baseline or {}).get("errors_by_rule") or {})
    cur_rules: dict[str, int] = dict(current.get("errors_by_rule") or {})

    print()
    print(f"report            {current['report']} ({current['report_bytes']:,} bytes)")
    print(
        f"nodes linted      {current['nodes_linted']:,}   untagged {current['nodes_untagged']:,}"
        f"   warnings {current['warnings']:,}   W1 {'on' if current['w1_enabled'] else 'OFF'}"
    )
    secs = current["seconds"]
    print(f"lint time         {secs['total']}s (tag {secs['tag']}s, lint {secs['lint']}s)")
    print()

    header = f"{'rule':<8}{'now':>9}{'baseline':>11}{'delta':>9}  verdict"
    print(header)
    print("-" * len(header))
    if not cur_rules and not base_rules:
        print(f"{'(none)':<8}{0:>9}{'-':>11}{'-':>9}  no rule fired")
    for rule in sorted(set(base_rules) | set(cur_rules)):
        was = base_rules.get(rule)
        now = int(cur_rules.get(rule, 0))
        if baseline is None:
            print(f"{rule:<8}{now:>9}{'-':>11}{'-':>9}  (no baseline)")
        elif was is None:
            print(f"{rule:<8}{now:>9}{'new':>11}{now:>+9}  NEW")
        else:
            delta = now - int(was)
            verdict = "ok" if delta <= 0 else "REGRESSION"
            print(f"{rule:<8}{now:>9}{int(was):>11}{delta:>+9}  {verdict}")

    if baseline is not None:
        was_total = int(baseline.get("total_errors", 0))
        now_total = int(current["total_errors"])
        print("-" * len(header))
        delta = now_total - was_total
        print(f"{'TOTAL':<8}{now_total:>9}{was_total:>11}{delta:>+9}")
        print(
            f"{'untagged':<8}{int(current['nodes_untagged']):>9}"
            f"{int(baseline.get('nodes_untagged', 0)):>11}"
            f"{int(current['nodes_untagged']) - int(baseline.get('nodes_untagged', 0)):>+9}"
        )
    print()


# ── main ────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ste_gate.py",
        description=(
            "ASD-STE100 ratchet gate over a real rendered report. Tags the "
            "document, lints it, and fails when any rule's error count or the "
            "untagged-node count rises above the recorded baseline."
        ),
        epilog="Exit codes: 0 clean, 1 ratchet regression, 3 gate could not run.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "report",
        help="path to the rendered report HTML (.html or .html.gz)",
    )
    parser.add_argument(
        "--baseline",
        nargs="?",
        const=str(BASELINE_DEFAULT),
        default=None,
        metavar="JSON",
        help=(
            "WRITE mode: record the current counts as the new baseline and "
            f"exit 0. Defaults to {BASELINE_DEFAULT.relative_to(REPO).as_posix()} "
            "when the flag is given with no path. Omit the flag to CHECK."
        ),
    )
    parser.add_argument(
        "--baseline-in",
        default=None,
        metavar="JSON",
        help=(
            "CHECK mode only: read this baseline instead of "
            f"{BASELINE_DEFAULT.relative_to(REPO).as_posix()}. For triaging a "
            "candidate baseline before committing it; CI uses the default."
        ),
    )
    parser.add_argument(
        "--findings",
        metavar="JSON",
        help="write the full findings JSON here (written before gating, so CI "
        "can upload it with if: always() even when the gate fails)",
    )
    args = parser.parse_args(argv)

    if args.baseline is not None and args.baseline_in is not None:
        parser.error("--baseline (write) and --baseline-in (read) are exclusive")

    report_path = pathlib.Path(args.report)
    write_mode = args.baseline is not None
    if write_mode:
        baseline_path = pathlib.Path(args.baseline)
    elif args.baseline_in:
        baseline_path = pathlib.Path(args.baseline_in)
    else:
        baseline_path = BASELINE_DEFAULT

    # 1. the document. A gate with nothing to lint is an abort, never a pass.
    if not report_path.is_file():
        return abort(
            f"report not found: {report_path}",
            hint=ADD_FIXTURE,
        )
    try:
        html = read_html(report_path)
    except (OSError, UnicodeDecodeError, EOFError, gzip.BadGzipFile) as exc:
        return abort(
            f"report could not be read: {report_path}: "
            f"{type(exc).__name__}: {exc}"
        )

    # 2. tag and lint.
    try:
        current = measurements(report_path, html)
    except RuntimeError as exc:
        return abort(str(exc))
    except Exception as exc:  # noqa: BLE001 - the gate must not die quietly
        return abort(
            f"linting failed: {type(exc).__name__}: {exc}",
            hint="run with --findings out/ste-gate.json and attach the artifact",
        )

    if not current["w1_enabled"]:
        return abort(
            "the W1 approved-word dictionary is not installed, so the largest "
            "rule was skipped and every W1 count below is meaningless. See "
            "tools/ste_lint/wordlists/README.md."
        )

    # 3. the baseline.
    baseline: dict | None = None
    if not write_mode:
        if not baseline_path.is_file():
            print_table(current, None)
            return abort(
                f"baseline not found: {baseline_path}",
                hint=(
                    f"python tools/ste_gate.py {report_path} --baseline "
                    f"{baseline_path}\n\n"
                    f"or add the fixture first:\n{ADD_FIXTURE}"
                ),
            )
        try:
            baseline = read_baseline(baseline_path)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print_table(current, None)
            return abort(
                f"baseline is unusable: {baseline_path}: "
                f"{type(exc).__name__}: {exc}",
                hint=(
                    f"python tools/ste_gate.py {report_path} --baseline "
                    f"{baseline_path}"
                ),
            )

    # 4. findings first, verdict second. The artifact must exist even on failure.
    if args.findings:
        findings_path = pathlib.Path(args.findings)
        try:
            findings_path.parent.mkdir(parents=True, exist_ok=True)
            payload = dict(current)
            payload["baseline_path"] = str(baseline_path)
            payload["baseline"] = baseline
            findings_path.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            print(f"findings written to {findings_path}")
        except OSError as exc:
            return abort(
                f"could not write findings: {findings_path}: "
                f"{type(exc).__name__}: {exc}"
            )

    # 5. verdict.
    if write_mode:
        print_table(current, baseline)
        write_baseline(baseline_path, current)
        print(
            f"BASELINE WRITTEN: {baseline_path} now records "
            f"{current['total_errors']:,} errors across "
            f"{len(current['errors_by_rule'])} rules and "
            f"{current['nodes_untagged']:,} untagged nodes "
            f"({current['nodes_linted']:,} nodes linted). Exiting "
            f"{EXIT_OK} without gating."
        )
        print(
            "This lowers the bar. Only do it when the change is a deliberate "
            "rule retirement or a fixture swap, and say so in the PR."
        )
        return EXIT_OK

    regressions, improved = compare(current, baseline or {})
    print_table(current, baseline)

    if regressions:
        bar = "=" * 78
        print(bar)
        print(f"STE GATE FAILED - RATCHET REGRESSION ({len(regressions)} finding(s))")
        print(bar)
        for line in regressions:
            print(f"  {line}")
        print()
        print(
            f"baseline: {baseline_path}\n"
            "The ratchet only ever moves down. Fix the text, or pay the same "
            "number of findings down somewhere else in the same report, then "
            "re-run."
        )
        if improved:
            print(f"(note: {improved} finding(s) did improve - they are not enough.)")
        return EXIT_REGRESSION

    verdict = (
        f"STE GATE PASSED - no rule regressed; {improved} finding(s) improved "
        f"vs {baseline_path.name}."
        if improved
        else f"STE GATE PASSED - flat against {baseline_path.name}; nothing improved."
    )
    print(verdict)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
