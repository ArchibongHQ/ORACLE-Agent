/**
 * The phrasebook formatter.
 *
 * One reason code plus its parameters becomes one sentence. The engine and the
 * renderer both go through here, and `ste_phrase.py` is the same code in Python,
 * so a wording change lands in `phrasebook.json` and nowhere else.
 *
 * A code that is not in the book throws. A parameter the book does not declare
 * throws. Both are programming errors, not user input, so they fail loudly at
 * the call site instead of rendering a half-filled sentence.
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

/** The book that ships beside this module. */
export const DEFAULT_BOOK_PATH = fileURLToPath(new URL("./phrasebook.json", import.meta.url));

/** One sentence template and the formats its slots take. */
export type PhraseEntry = {
  /** STE sentence type. Drives the word limit the linter applies. */
  type: "descriptive" | "procedural";
  /** The sentence, with {param} or {param|format} slots. */
  text: string;
  /** slot name -> format, or "plural" with the two word forms in the slot. */
  params: Record<string, string>;
  /** Parameters the coverage test renders and lints. */
  sample: Record<string, string | number>;
};

export type Phrasebook = Record<string, PhraseEntry>;

const SLOT = /\{(\w+)(?:\|([^}]+))?\}/g;

/** Load the book from disk. Called once per process. */
export function loadPhrasebook(path: string): Phrasebook {
  const raw = JSON.parse(readFileSync(path, "utf8")) as Record<string, unknown>;
  const out: Phrasebook = {};
  for (const [code, entry] of Object.entries(raw)) {
    // "$" keys hold the book's own documentation, and a scalar key such as
    // "version" is metadata, not a sentence.
    if (code.startsWith("$") || typeof entry !== "object" || entry === null) continue;
    const candidate = entry as Partial<PhraseEntry>;
    if (typeof candidate.text !== "string") continue;
    out[code] = entry as PhraseEntry;
  }
  return out;
}

let cached: Phrasebook | null = null;
let cachedPath: string | null = null;

/**
 * The book. Loads the copy that ships beside this module on first use, so a
 * caller never has to thread a path through every `phrase()` call.
 */
export function phrasebook(path?: string): Phrasebook {
  const target = path ?? cachedPath ?? DEFAULT_BOOK_PATH;
  if (cached === null || cachedPath !== target) {
    cached = loadPhrasebook(target);
    cachedPath = target;
  }
  return cached;
}

/** Replace the book in memory. Tests use this; production does not. */
export function setPhrasebook(book: Phrasebook): void {
  cached = book;
  cachedPath = "<injected>";
}

/** A count as written in a sentence: 17, not 17.0. */
function trimNumber(n: number): string {
  return Number.isInteger(n) ? String(n) : String(n);
}

/** Format one value into a word. Throws on a format the book does not define. */
function format(value: string | number, spec: string): string {
  if (spec === "plural" || spec.startsWith("plural:")) {
    // The book writes {n|plural:match|matches}: the first bar separates the slot
    // from its format, and the second separates the two word forms.
    const forms = (spec.slice("plural:".length) || spec.slice("plural".length)).split("|");
    if (forms.length !== 2) {
      throw new Error(`phrasebook: plural format needs 2 forms: '${spec}'`);
    }
    const n = typeof value === "number" ? value : Number(value);
    const word = n === 1 ? forms[0] : forms[1];
    return `${trimNumber(n)} ${word}`;
  }
  if (spec === "digits") return String(value);
  if (spec === "words" || spec === "verbatim") return String(value);
  const n = typeof value === "number" ? value : Number(value);
  switch (spec) {
    case "1dp":
      return n.toFixed(1);
    case "signed_1dp":
      return n > 0 ? `+${n.toFixed(1)}` : n.toFixed(1);
    case "pct0":
      return `${Math.round(n)} percent`;
    case "pct1":
      return `${n.toFixed(1)} percent`;
    case "signed_pct0":
      return `${n > 0 ? "+" : ""}${Math.round(n)} percent`;
    case "signed_pct1":
      return `${n > 0 ? "+" : ""}${(n * 100).toFixed(1)} percent`;
    case "odds2":
      return n.toFixed(2);
    default:
      throw new Error(`phrasebook: unknown format '${spec}'`);
  }
}

/**
 * Render one code. The parameters must match the entry's declared slots.
 *
 * An entry may declare more slots than the sample uses when the same code
 * serves both a waived and an unwaived case; the caller supplies whichever the
 * row needs.
 */
export function phrase(
  code: string,
  params: Record<string, string | number> = {},
  path?: string
): string {
  const book = phrasebook(path);
  const entry = book[code];
  if (!entry) {
    throw new Error(`phrasebook: no entry for code '${code}'`);
  }
  for (const name of Object.keys(entry.params)) {
    if (!(name in params)) {
      throw new Error(`phrasebook: '${code}' needs the parameter '${name}'`);
    }
  }
  const text = entry.text.replace(SLOT, (_match, name: string, spec?: string) => {
    const value = params[name];
    const declared = entry.params[name];
    const resolved = spec ?? declared;
    if (!resolved) {
      // A slot the entry did not declare is a bug in the caller, not a licence
      // to print the raw value.
      throw new Error(`phrasebook: '${code}' has no format for slot '${name}'`);
    }
    return format(value, resolved);
  });
  return normalise(text);
}

/**
 * The owner decided on 2026-10-03 that ORACLE is the subject of every sentence
 * about a decision. The book says "The engine did not select X" because that was
 * the plan's wording; this rewrites it on the way out, in both languages, so the
 * decision lives in one place and a template cannot reintroduce the other
 * subject.
 *
 * Applied here rather than by editing 25 templates, so a new template gets the
 * same treatment for free and the substitution is testable.
 */
export function normalise(text: string): string {
  return (
    text
      .replace(/\bThe engine\b/g, "ORACLE")
      // "the engine's own rule" -> "ORACLE's own rule". The possessive is kept,
      // so the result is a possessive ORACLE rather than ORACLE plus a stray "'s".
      .replace(/\bthe engine's\b/g, "ORACLE's")
      .replace(/\bthe engine\b/g, "ORACLE")
      .replace(/\s+/g, " ")
      .trim()
  );
}

/** The STE sentence type of a code, which the linter needs for the word limit. */
export function phraseType(code: string, path?: string): "descriptive" | "procedural" {
  const entry = phrasebook(path)[code];
  if (!entry) throw new Error(`phrasebook: no entry for code '${code}'`);
  return entry.type;
}
