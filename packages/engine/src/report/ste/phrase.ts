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

/**
 * The rounding rule, written out rather than delegated to a built-in.
 *
 * The two halves of this pair used four different rules between them. In
 * JavaScript `toFixed` rounds half away from zero and `Math.round` rounds half
 * toward +infinity; in Python `:.1f` rounds half to even and `round()` rounds
 * half to even. So a value on a boundary rendered two ways in the same report:
 * `+3.3` from the engine and `+3.2` from the renderer, 45 percent against 44
 * percent. Every number in a sentence now goes through the same arithmetic in
 * both files:
 *
 *     floor(|x| + 0.5) on the scaled magnitude, then the sign put back
 *
 * which is half away from zero. It is the rule a reader already expects (44.5
 * percent reads as 45 percent) and it keeps the signed formats symmetric, so
 * +44.5 and -44.5 both move away from zero.
 *
 * The digits are then built from that integer instead of from a float format,
 * so no second formatter can reintroduce a tie rule, and MAX_DECIMALS keeps a
 * count out of exponential notation. `1.23457e+06 matches` is the one output
 * from this pair that could not be defended, because a reader has to see it.
 */

/** A count in a sentence never carries more decimals than this. */
const MAX_DECIMALS = 6;

/** `value` scaled by 10^places and rounded half away from zero. */
function roundHalfAway(value: number, places: number): number {
  const scaled = value * 10 ** places;
  const magnitude = Math.floor(Math.abs(scaled) + 0.5);
  // A tie cannot land on 0 from a negative value, so -0 is never returned here
  // and the sign test below cannot see one.
  return scaled < 0 ? -magnitude : magnitude;
}

/** A non-negative integer in digits, with `places` decimals: 33 -> "3.3". */
function digits(magnitude: number, places: number): string {
  const text = BigInt(magnitude)
    .toString()
    .padStart(places + 1, "0");
  if (places === 0) return text;
  return `${text.slice(0, text.length - places)}.${text.slice(-places)}`;
}

/** `value` with exactly `places` decimals. fixed(3.25, 1) is "3.3". */
function fixed(value: number, places: number): string {
  const rounded = roundHalfAway(value, places);
  // rounded < 0, not a sign check on -rounded: -0 compares false in both this
  // language and Python, so -0.04 prints "0.0" and not "-0.0".
  return rounded < 0 ? `-${digits(-rounded, places)}` : digits(rounded, places);
}

/** A count as written in a sentence: 17, not 17.0, and never 1.23457e+06. */
function plainNumber(value: number): string {
  // Rounding to six decimals multiplies by a million, and past about 9e9 that
  // product can no longer hold an integer: 1234567890123 * 1e6 lands on
  // 1234567890123000064, so the sentence would read "1234567890123.000064
  // matches" and blame the number for the formatter's arithmetic. Above that
  // magnitude the value is a whole number, so it is written whole.
  if (Math.abs(value * 10 ** MAX_DECIMALS) > Number.MAX_SAFE_INTEGER) {
    return digits(roundHalfAway(value, 0), 0);
  }
  const text = fixed(value, MAX_DECIMALS);
  return text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
}

/**
 * A numeric slot value. A value that is not a finite number is a caller bug.
 *
 * `null` and `undefined` are rejected on purpose rather than coerced. JavaScript
 * says `Number(null) === 0`, so the obvious one-line version of this function
 * renders "The edge is +0.0 percentage points" for a JSON artifact whose edge is
 * null, while `ste_phrase.py` raises on the same input. A wrong number that reads
 * as a measurement is the worst output this module can produce, so both halves
 * refuse it. A boolean is refused for the same reason: `true` is not a rate.
 */
function numeric(value: string | number): number {
  if (typeof value === "boolean" || value === null || value === undefined) {
    throw new Error(`phrasebook: '${value}' is not a number`);
  }
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) {
    throw new Error(`phrasebook: '${value}' is not a number`);
  }
  return n;
}

/**
 * A slot value as written, or as a plain count when it is a number.
 *
 * Only a string or a number is a word. `null`, `undefined` and a boolean used to
 * fall through to the template as "undefined", "null" and "true", where Python
 * wrote "None", "None" and "True" — a divergence in the one slot format that
 * carries free text, which `verbatim` uses 49 times in the book.
 */
function written(value: string | number): string {
  if (typeof value === "number") return plainNumber(value);
  if (typeof value !== "string") throw new Error(`phrasebook: '${value}' is not a word`);
  return value;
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
    const n = numeric(value);
    const word = n === 1 ? forms[0] : forms[1];
    return `${plainNumber(n)} ${word}`;
  }
  if (spec === "digits") return written(value);
  if (spec === "words" || spec === "verbatim") return written(value);
  const n = numeric(value);
  switch (spec) {
    case "1dp":
      return fixed(n, 1);
    case "signed_1dp":
      return `${n > 0 ? "+" : ""}${fixed(n, 1)}`;
    case "pct0":
      return `${fixed(n, 0)} percent`;
    case "pct1":
      return `${fixed(n, 1)} percent`;
    case "signed_pct0":
      return `${n > 0 ? "+" : ""}${fixed(n, 0)} percent`;
    case "signed_pct1":
      return `${n > 0 ? "+" : ""}${fixed(n * 100, 1)} percent`;
    case "odds2":
      return fixed(n, 2);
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
    if (!(name in params)) {
      // A slot in the template that the caller did not supply. The slot may
      // carry its own format (`{market|verbatim}`), so this check cannot wait for
      // the format lookup below to fail: without it the value reaches the
      // sentence as "undefined" here and raises in `ste_phrase.py`.
      throw new Error(`phrasebook: '${code}' has no format for slot '${name}'`);
    }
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
