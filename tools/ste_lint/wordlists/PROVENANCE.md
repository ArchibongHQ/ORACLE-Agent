# Provenance of the STE word lists

## What ships

| File | What it is | Licence |
|---|---|---|
| `vendor/openste.json` | OpenSTE v1.01 wordset, vendored verbatim | MIT, (c) 2026 openSTE.org |
| `vendor/LICENSE.openste` | The upstream licence, verbatim | MIT |
| `approved_words.txt` | **Generated** from the wordset: the 891 approved entries | MIT, via the above |
| `alternatives.json` | **Generated**: unapproved word to its approved replacement | MIT, via the above |
| `domain_words.txt` | Hand-written. The ORACLE extension to the baseline | ours |
| `technical_names.txt` | Hand-written. Rule 3 technical names | ours |
| `technical_verbs.txt` | Hand-written. Rule 3 technical verbs | ours |
| `avoid_words.json` | Hand-written. ORACLE internal jargon | ours |
| `synonyms.json` | Hand-written. Rule 2 one word, one meaning | ours |

Regenerate the two generated files with `python tools/build_ste_wordlists.py`.

## What OpenSTE is

An openly licensed community wordset for Simplified Technical English, built for
validation tooling. It carries 1,951 entries: 909 approved and 1,042 not
approved, with 1,589 mappings from a rejected word to an approved one. Source:
<https://github.com/openste/openste>, fetched 2026-10-02.

## What OpenSTE is not

**It is not the ASD-STE100 Issue 9 dictionary.** That dictionary is a copyright
and a trademark of ASD, Brussels. It is not in this repository and cannot be,
without checking the licence first. Its presence is the single largest caveat on
this work, and it is why no artifact in this repo claims certified STE
compliance.

The baseline is good enough to police W1, and it is measurably better than
nothing: it caught 136 rejected words across the 88 phrasebook samples, which
found real wording problems. But it is an aerospace list, and it carries three
properties that mean it cannot stand alone:

1. **It is silent on this domain.** It has no entry for `team`, `odds`, `goal`,
   `market`, `scoreline` or `fixture`. Rule 3 of the specification is what covers
   those, so `technical_names.txt` and `domain_words.txt` exist for that reason,
   not as a workaround.

2. **It rejects ordinary English for aerospace reasons.** It marks `avoid`,
   `already`, `both`, `any`, `insufficient`, `sufficient`, `absent`, `poor` and
   `rest` unapproved. A betting report uses all of them in their ordinary sense
   and cannot route around them, so they are in `domain_words.txt`.

3. **It disagrees with the specification itself.** Rule 16 requires an alert
   statement to begin with "Warning:" or "Caution:". The baseline contains
   neither word. Without `domain_words.txt` the linter would fail the report for
   following the specification, which is the failure mode this project must never
   have.

A second consequence worth recording: the `alternatives.json` suggestions are
advisory and sometimes wrong out of context. It maps `last` to `continue`,
`capture` to `lock on`, and `analyze` to `analysis`, which is a noun. The linter
treats every suggestion as a hint for a human, never as an automatic rewrite.

## Why this is committed rather than downloaded at runtime

The linter must run in CI with no network and no licensed files, so what it
reads has to be in the tree. Committing an MIT-licensed wordset with its licence
and this note is the cleanest way to make W1 enforceable everywhere. If the ASD
licence later turns out to permit redistribution of the official dictionary, it
drops in at `.ste/approved_words.txt`, which the loader already prefers over the
committed baseline.

## The honest summary

This is a strong, openly licensed approximation that catches real problems. It is
not certification. The owner requesting the free Issue 9 PDF from
<https://www.asd-ste100.org/STE_downloads.html> and pointing
`ORACLE_STE_WORDLIST` at the extracted words is what turns W1 from "good signal"
into "the actual standard" — no code change needed, the loader already reads it.
