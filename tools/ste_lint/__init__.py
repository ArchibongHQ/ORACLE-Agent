"""ASD-STE100 linter for the ORACLE HTML report.

Zero runtime dependency: Python standard library only.

Public surface:
    lint_text(text, kind="descriptive") -> list[Violation]
    lint_html(html) -> Report
    python -m tools.ste_lint <file.html|-> [--json] [--strict]

The approved-word dictionary (ASD-STE100 Issue 9) is licensed and is NOT
committed here. See ``wordlists/README.md``. Without it, rule W1 is skipped
and the linter says so on stderr rather than silently passing.
"""
from .lint import Report, Violation, lint_html, lint_text

__all__ = ["Report", "Violation", "lint_html", "lint_text"]
