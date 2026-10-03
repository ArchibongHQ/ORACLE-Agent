"""Command line for the STE linter.

    python -m tools.ste_lint <file.html|-> [--tag] [--json] [--strict] [--quiet]

--tag applies packages/runtime/scripts/ste_tag.py before linting, which is what
the renderer does. Pass it for any report produced before the tagger existed:
without it an untagged document lints as 0 nodes linted and a wall of TAG
findings, which reads as a catastrophic language regression and is in fact
zero language checked. A gate built on the untagged run is a gate on tagging,
not on language. The summary line warns when untagged nodes went unchecked.

Exit codes:
    0  no errors (warnings may exist)
    1  at least one error, or an untagged visible text node
    2  the file could not be read, or --tag was given and the tagger not found

Output is Vale-compatible JSON so an editor can show the findings inline.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import pathlib
import sys

from .lint import lint_html, load_wordlists

# The tagger is loaded by file path, not by package import. The linter is
# stdlib-only and has to keep working from any working directory, so
# packages/runtime/scripts is never added to sys.path.
TAGGER = pathlib.Path(__file__).resolve().parents[2] / "packages" / "runtime" / "scripts" / "ste_tag.py"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ste_lint", description=__doc__)
    parser.add_argument("path", help="HTML file to lint, or - for stdin")
    parser.add_argument(
        "--tag",
        action="store_true",
        help="apply the STE tagger before linting; required for any report "
        "produced before the tagger existed, or the document lints as "
        "0 nodes linted",
    )
    parser.add_argument("--json", action="store_true", help="emit Vale-style JSON")
    parser.add_argument(
        "--strict", action="store_true", help="treat warnings as errors"
    )
    parser.add_argument(
        "--quiet", action="store_true", help="suppress the human-readable summary"
    )
    args = parser.parse_args(argv)

    try:
        html = (
            sys.stdin.read()
            if args.path == "-"
            else open(args.path, encoding="utf-8").read()
        )
    except OSError as exc:
        print(f"ste_lint: cannot read {args.path}: {exc}", file=sys.stderr)
        return 2

    if args.tag:
        try:
            html = _load_tagger()(html)
        except Exception as exc:
            print(f"ste_lint: cannot load the tagger {TAGGER}: {exc}", file=sys.stderr)
            return 2

    wl = load_wordlists()
    report = lint_html(html, wl=wl)
    warning = _untagged_warning(report)

    if args.json:
        print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
    elif not args.quiet:
        _print_human(report, args.path, warning)
    elif warning:
        # --quiet and --json both suppress the summary line, so send the warning
        # to stderr rather than let a gate run with nothing linted look clean.
        print(warning, file=sys.stderr)
    if not report.w1_enabled:
        print("W1 skipped: no dictionary", file=sys.stderr)

    failed = bool(report.errors) or bool(report.nodes_untagged)
    if args.strict:
        failed = failed or bool(report.warnings)
    return 1 if failed else 0


def _load_tagger():
    """Return ``ste_tag.tag_document``, loaded by file path.

    Importing by path keeps the linter free of any dependency on the runtime
    package layout and lets it run from any working directory. The module is
    stdlib-only itself, so nothing else has to be on sys.path.
    """
    spec = importlib.util.spec_from_file_location("ste_tag", TAGGER)
    if spec is None or spec.loader is None:
        raise ImportError(f"no loader for {TAGGER}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ste_tag"] = mod
    spec.loader.exec_module(mod)
    return mod.tag_document


def _untagged_warning(report) -> str | None:
    """The one line that keeps a zero-language run from reading as a clean run.

    An untagged node is a node no rule ever looked at, so a report full of them
    has been linted for nothing. ``nodes_linted == 0`` is the degenerate case:
    every visible word in the document went unchecked.
    """
    if report.nodes_linted == 0 or report.nodes_untagged > 0:
        return (
            f"WARNING: {report.nodes_untagged} untagged nodes were not linted "
            f"({report.nodes_linted} nodes checked) - rerun with --tag to lint "
            f"this document's language"
        )
    return None


def _print_human(report, path: str, warning: str | None = None) -> None:
    for note in report.notes:
        print(f"ste_lint: {note}")
    for v in report.violations:
        marker = "error" if v.severity == "error" else "warn "
        print(f"{path}:{v.rule} {marker} {v.sentence[:90]!r}")
        print(f"    {v.message}")
        if v.suggestion:
            print(f"    -> {v.suggestion}")
    print(
        f"ste_lint: {len(report.errors)} errors, {len(report.warnings)} warnings, "
        f"{report.nodes_linted} nodes linted, {report.nodes_untagged} untagged"
    )
    if warning:
        print(warning)


if __name__ == "__main__":
    raise SystemExit(main())
