# ASD-STE100 word lists

Four project-authored lists ship with the linter. The fifth does not, on purpose.

## Ships in the repo

| File | Purpose | Licence |
|---|---|---|
| `technical_names.txt` | Domain nouns and phrases. STE rule 3/W3 allows technical names. | ours |
| `technical_verbs.txt` | Domain verbs. STE rule 3/W3 allows technical verbs. | ours |
| `avoid_words.json` | Slang and internal jargon that must never appear in prose, mapped to the approved replacement. | ours |
| `synonyms.json` | Rule W2: one word = one meaning. Non-canonical variant -> canonical term. | ours |

Each `.txt` file is one entry per line. Lines starting with `#` are comments,
including the leading block that documents the category.

## `approved_words.txt` and `alternatives.json` — generated, MIT

Built by `python tools/build_ste_wordlists.py` from the vendored OpenSTE
wordset. See [PROVENANCE.md](PROVENANCE.md) for what that wordset is, what it
is not, and why it is committed rather than fetched.

## The ASD dictionary still overrides

The real ASD-STE100 Issue 9 dictionary is copyrighted by ASD and is not in this
repo. To use it:

1. Download the free Issue 9 PDF from
   <https://www.asd-ste100.org/STE_downloads.html> (request form, free).
2. Extract the word entries, one per line, into a plain text file.
3. Point the linter at it, in this order of precedence:
   - the `ORACLE_STE_WORDLIST` environment variable,
   - `.ste/approved_words.txt` in the repo root (gitignored),
   - `wordlists/approved_words.txt`.

That file wins over the committed baseline, so installing it needs no code
change. If it is missing entirely, the committed baseline still runs W1; the
linter only prints `W1 skipped: no dictionary` when no vocabulary is found at
all, and never silently passes W1.
