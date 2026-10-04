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

## Does NOT ship: `approved_words.txt`

The ASD-STE100 Issue 9 dictionary is copyrighted by ASD. Until the licence is
checked, it stays out of git.

To enable rule W1 locally:

1. Download the official Issue 9 PDF from <https://www.asd-ste100.org/> (free
   on request).
2. Extract the word + part-of-speech entries into a plain text file, one per
   line.
3. Point the linter at it, in this order of precedence:
   - the `ORACLE_STE_WORDLIST` environment variable,
   - `.ste/approved_words.txt` in the repo root (gitignored),
   - `wordlists/approved_words.txt` in this directory (only if the licence
     later turns out to allow redistribution).

Without the file the linter still runs every other rule and prints
`W1 skipped: no dictionary` to stderr. It never silently passes W1.
