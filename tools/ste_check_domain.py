"""One-off audit: which words does the new baseline reject across the phrasebook?

Run: python tools/ste_check_domain.py
"""
import collections
import importlib.util
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.ste_lint.lint import lint_text, load_wordlists  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "sp", ROOT / "packages" / "runtime" / "scripts" / "ste_phrase.py"
)
sp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sp)

BOOK = json.loads(
    (ROOT / "packages" / "engine" / "src" / "report" / "ste" / "phrasebook.json").read_text(
        encoding="utf-8"
    )
)
entries = {
    k: v
    for k, v in BOOK.items()
    if not k.startswith("$") and isinstance(v, dict) and "text" in v
}

wl = load_wordlists()
print(f"baseline loaded: {wl.approved is not None} ({len(wl.approved or [])} words)")
print(f"alternatives   : {len(wl.alternatives)}")
print()

counts = collections.Counter()
examples = collections.defaultdict(list)
for code, entry in entries.items():
    text = sp.phrase(code, entry["sample"])
    for v in lint_text(text, kind=entry["type"], wl=wl):
        if v.rule == "W1" and v.severity == "error":
            word = v.message.split("'")[1]
            counts[word.lower()] += 1
            if len(examples[word.lower()]) < 2:
                examples[word.lower()].append((code, v.suggestion))

print(f"W1 rejections: {sum(counts.values())} across {len(entries)} entries")
print()
for word, n in counts.most_common():
    sug = examples[word][0][1] or "-"
    codes = ", ".join(c for c, _ in examples[word])
    print(f"  {n:3d}  {word:22s} -> {sug:22s} {codes}")
