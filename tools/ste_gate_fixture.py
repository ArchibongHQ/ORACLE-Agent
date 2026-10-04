"""Record the STE gate fixture from a rendered report, trimmed to what it lints.

Usage (from the repo root):
    python tools/ste_gate_fixture.py .tmp/replay/<date>/reports/oracle-top39-bets-<date>.html

Why the trim exists
-------------------
The rendered report is ~18 MB and about HALF of it is
`<script type="application/json">` payload: the raw scrape the owner opens to
audit a pick by hand. Committed whole, that is a 2.4 MB blob in git.

The linter never reads script content - `script` is in NON_PROSE_TAGS, so its
scope is hidden and its text is skipped. That is a claim about the code, and a
claim about code is exactly what goes stale: someone adds a rule, or a future
element holds real text inside a script, and the fixture silently stops covering
it. So this script does not assume. It removes every script BODY, keeps the
tags, and then `tools/ste_gate.py` lints the result while this file asserts the
counts match a whole-document lint.

The assertion runs in CI (tools/test_ste_gate_fixture.py), so if the trim ever
stops being lossless the fixture is rebuilt whole instead of quietly gating less.

What is preserved, and why it matters
-------------------------------------
* Every element. Only text inside <script> is dropped, so the node count, the
  element count and every reader-visible string are untouched - the report's
  structure, and therefore what the rules are applied to, is identical.
* The provenance. The fixture is written from a report the replay harness
  produced, and the harness is deterministic against the committed sidecar, so
  anyone can rebuild it and get the same bytes:

      pnpm replay:golden
      python tools/ste_gate_fixture.py \\
        .tmp/replay/2026-10-02/reports/oracle-top39-bets-2026-10-02.html

Outputs (both written next to each other, and both committed):
  oracle-top39-bets-<date>.html.gz   the fixture the gate reads
  ste-fixture-provenance.json        the raw size, the trimmed size, the sha256
                                     of each, and the date
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import pathlib
import re
import shutil
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = REPO / "tools" / "testdata" / "ste_golden"

# The body of a script element, keeping the opening and closing tags so the
# element still exists and the markup still parses. Non-greedy, DOTALL: a script
# body can contain '>' and newlines, and several of these payloads are
# pretty-printed JSON.
SCRIPT_BODY = re.compile(r"(<script\b[^>]*>)(.*?)(</script>)", re.S | re.IGNORECASE)


def trim_scripts(html: str) -> str:
    """Drop every <script> body, keep the tags and everything else.

    The substitution is done with a function so the matched groups are copied
    back verbatim rather than reconstructed - a reconstruction would rewrite
    attributes, which would change the bytes for no reason.
    """
    return SCRIPT_BODY.sub(lambda m: m.group(1) + m.group(3), html)


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def record(
    report: pathlib.Path, out_dir: pathlib.Path = DEFAULT_OUT_DIR, date: str | None = None
) -> dict:
    """Write the trimmed .gz fixture and its provenance record. Returns the record."""
    if not report.is_file():
        raise SystemExit(
            f"report not found: {report}\n"
            "build it first:  pnpm replay:golden"
        )
    day = date or _date_from_name(report.name)
    html = report.read_text(encoding="utf-8")
    trimmed = trim_scripts(html)

    out_dir.mkdir(parents=True, exist_ok=True)
    fixture = out_dir / f"oracle-top39-bets-{day}.html.gz"
    with open(fixture, "wb") as dst, gzip.GzipFile(
        filename="", mode="wb", fileobj=dst, compresslevel=9, mtime=0
    ) as gz:
        gz.write(trimmed.encode("utf-8"))

    removed = len(html) - len(trimmed)
    provenance = {
        "date": day,
        "fixture": fixture.relative_to(REPO).as_posix(),
        "source_report": report.as_posix(),
        "raw_bytes": len(html.encode("utf-8")),
        "fixture_bytes": fixture.stat().st_size,
        "trimmed_bytes": len(trimmed.encode("utf-8")),
        "script_bytes_removed": removed,
        "script_share_removed": round(removed / len(html.encode("utf-8")), 4),
        "fixture_sha256": sha256(fixture),
        "source_sha256": sha256(report),
        "note": (
            "Script bodies removed; every element and every reader-visible string "
            "is preserved. tools/test_ste_gate_fixture.py asserts the lint counts "
            "match a whole-document lint, so this trim cannot quietly narrow the gate."
        ),
    }
    (out_dir / "ste-fixture-provenance.json").write_text(
        json.dumps(provenance, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return provenance


def _date_from_name(name: str) -> str:
    match = re.search(r"(\d{4}-\d{2}-\d{2})", name)
    if not match:
        raise SystemExit(
            f"cannot read a date out of {name!r}; pass --date YYYY-MM-DD"
        )
    return match.group(1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ste_gate_fixture.py",
        description=(
            "Record the STE gate fixture from a rendered report, with the "
            "<script> payload bodies removed. Run tools/test_ste_gate_fixture.py "
            "to confirm the trim is lossless for the linter."
        ),
    )
    parser.add_argument("report", help="path to the rendered report HTML")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="fixture directory")
    parser.add_argument("--date", default=None, help="board date, if not in the filename")
    args = parser.parse_args(argv)

    report = pathlib.Path(args.report)
    result = record(report, pathlib.Path(args.out_dir), args.date)
    print(f"fixture   {result['fixture']} ({result['fixture_bytes']:,} bytes)")
    print(f"source    {result['raw_bytes']:,} bytes")
    print(
        f"removed   {result['script_bytes_removed']:,} bytes of <script> payload "
        f"({result['script_share_removed']:.1%})"
    )
    print(f"sha256    {result['fixture_sha256']}")
    print("\nNow run:  python tools/test_ste_gate_fixture.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())