"""Build the STE word lists from the vendored OpenSTE wordset.

The ASD-STE100 Issue 9 dictionary is copyrighted by ASD and is not in this repo.
OpenSTE is an MIT-licensed community wordset that covers the same ground for the
common English of a Simplified Technical English text. It is what the linter can
actually check against today, so this script turns it into two files the linter
reads at runtime.

Run: python tools/build_ste_wordlists.py

Why the generated files are committed rather than built on the fly: the linter
must stay standard-library only and must work in CI with no network, so the
lists it reads have to be in the tree.

What OpenSTE is not: it is not the ASD dictionary. It is aerospace-domain, so it
is silent on football and betting vocabulary, and it marks some ordinary English
("avoid", "both", "already", "insufficient") unapproved for aerospace reasons
that do not transfer. It also has no entry for "warning" or "caution", the two
alert words the specification itself prescribes. Treat it as a strong baseline,
never as certification. See PROVENANCE.md.
"""
from __future__ import annotations

import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
WORDLISTS = HERE / "ste_lint" / "wordlists"
VENDOR = WORDLISTS / "vendor" / "openste.json"

HEADER = """\
# ASD-STE100 baseline vocabulary — GENERATED, do not edit by hand.
# Built by tools/build_ste_wordlists.py from the vendored OpenSTE wordset.
# Source: https://github.com/openste/openste (MIT, (c) 2026 openSTE.org)
# Set: openste v1.01
#
# This is NOT the ASD-STE100 Issue 9 dictionary, which is copyrighted by ASD and
# is not in this repository. It is an openly licensed community wordset that
# covers the same common English. The ORACLE domain extension lives in
# domain_words.txt; technical names and verbs live in technical_names.txt and
# technical_verbs.txt, which rule 3 of the specification permits.
"""


def main() -> None:
    data = json.loads(VENDOR.read_text(encoding="utf-8"))

    approved: list[str] = []
    for entry in data["words"]:
        if entry.get("wordstatus") != "approved":
            continue
        title = (entry.get("title") or "").strip().lower()
        plural = (entry.get("plural") or "").strip().lower()
        if title:
            approved.append(title)
        if plural:
            approved.append(plural)

    approved = sorted(set(approved))
    (WORDLISTS / "approved_words.txt").write_text(
        HEADER + "\n".join(approved) + "\n", encoding="utf-8"
    )

    # Unapproved word -> the approved word that replaces it. The first
    # alternative wins, so the suggestion a reader sees is the primary one.
    alternatives: dict[str, str] = {}
    for entry in data["alternatives"]:
        title = (entry.get("title") or "").strip().lower()
        replacement = (entry.get("alt_title") or "").strip().lower()
        if title and replacement and title not in alternatives:
            alternatives[title] = replacement

    # biome formats JSON with no indentation, and CI runs biome ci over the
    # tree, so the generated file has to match that or the build fails.
    (WORDLISTS / "alternatives.json").write_text(
        json.dumps(alternatives, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )

    print(f"approved_words.txt : {len(approved)} entries")
    print(f"alternatives.json  : {len(alternatives)} entries")


if __name__ == "__main__":
    main()
