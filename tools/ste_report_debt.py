"""Lint the real rendered report and print the debt by rule.

The acceptance test asserts the target. This prints the distance to it, by rule,
so the remaining work is a number rather than an impression.

Run: python tools/ste_report_debt.py [--html PATH]
"""
from __future__ import annotations

import collections
import os
import pathlib
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

from tools.ste_lint import lint_html  # noqa: E402
from tools.ste_lint.lint import _Walker  # noqa: E402

from test_render_ste import BANNED, DATE, RENDERER, _payload  # noqa: E402

RULE_ORDER = ("W1", "G4", "N1", "W4", "S5", "S2", "J1", "G3", "N3", "W2", "TAG")


def render(html_path: str | None) -> str:
    if html_path:
        return pathlib.Path(html_path).read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        base = tmp / ".tmp"
        base.mkdir(parents=True)
        (base / f"top39_final_{DATE}.json").write_text(
            json_dumps(_payload()), encoding="utf-8"
        )
        proc = subprocess.run(
            [sys.executable, str(RENDERER), DATE],
            cwd=tmp,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            timeout=120,
        )
        if proc.returncode != 0:
            raise SystemExit(f"renderer failed:\n{proc.stdout}\n{proc.stderr}")
        return (base / "reports" / f"oracle-top39-bets-{DATE}.html").read_text(
            encoding="utf-8"
        )


def json_dumps(value) -> str:
    import json

    return json.dumps(value)


def main() -> int:
    args = sys.argv[1:]
    html_path = args[args.index("--html") + 1] if "--html" in args else None
    html = render(html_path)

    strict = lint_html(html)
    debt = lint_html(html, treat_untagged_as="prose")
    tagged = debt.nodes_linted - strict.nodes_untagged
    # The debt pass is the same document as the strict one, so their rule counts
    # must match; a difference would mean the untagged-as mode changes what a
    # rule reports, which would make the number here meaningless.

    print(f"report            : {len(html) / 1e6:.1f} MB")
    print(f"visible text nodes: {tagged + strict.nodes_untagged}")
    print(f"tagged            : {tagged}")
    print(f"untagged          : {strict.nodes_untagged}")
    print()
    counts = debt.counts_by_rule()
    print("errors by rule, worst first:")
    for rule in RULE_ORDER:
        n = counts.get(rule, 0)
        if n:
            bar = "#" * min(60, n // 3)
            print(f"  {rule:4s} {n:5d}  {bar}")

    walker = _Walker()
    walker.feed(html)
    banned: collections.Counter = collections.Counter()
    samples: dict[str, str] = {}
    for _kind, text, _offset in walker.nodes:
        for token in BANNED:
            if token in text:
                banned[token] += 1
                samples.setdefault(token, text[:90])
    print()
    if banned:
        print("banned tokens in visible text:")
        for token, n in banned.most_common():
            print(f"  {token!r:20s} x{n}   e.g. {samples[token]!r}")
    else:
        print("no banned token in visible text")

    print()
    strict_counts = collections.Counter(v.rule for v in strict.errors)
    print(
        f"TOTAL: {len(debt.errors)} errors, {len(debt.warnings)} warnings "
        f"(strict mode: {len(strict.errors)} errors, identical by rule: "
        f"{dict(strict_counts) == dict(counts)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
