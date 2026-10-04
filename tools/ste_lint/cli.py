"""Command line for the STE linter.

    python -m tools.ste_lint <file.html|-> [--json] [--strict] [--quiet]

Exit codes:
    0  no errors (warnings may exist)
    1  at least one error, or an untagged visible text node
    2  the file could not be read

Output is Vale-compatible JSON so an editor can show the findings inline.
"""
from __future__ import annotations

import argparse
import json
import sys

from .lint import lint_html, load_wordlists


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ste_lint", description=__doc__)
    parser.add_argument("path", help="HTML file to lint, or - for stdin")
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

    wl = load_wordlists()
    report = lint_html(html, wl=wl)

    if args.json:
        print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
    elif not args.quiet:
        _print_human(report, args.path)
    if not report.w1_enabled:
        print("W1 skipped: no dictionary", file=sys.stderr)

    failed = bool(report.errors) or bool(report.nodes_untagged)
    if args.strict:
        failed = failed or bool(report.warnings)
    return 1 if failed else 0


def _print_human(report, path: str) -> None:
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


if __name__ == "__main__":
    raise SystemExit(main())
