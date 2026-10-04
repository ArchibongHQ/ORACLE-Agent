import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { extname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  DEFAULT_BOOK_PATH,
  loadPhrasebook,
  phrase,
  phrasebook,
  setPhrasebook,
} from "../src/report/ste/phrase.js";
import { codeOf, codesOf, isReasonCode, type ReasonCode } from "../src/report/ste/reasonCodes.js";

/**
 * The reason-code contract.
 *
 * Two things are being protected here. First, the codes the engine emits must
 * exist in the phrasebook, because a typo would throw at render time on a
 * delivered report rather than in CI. Second, the guards must tolerate the
 * malformed shapes a JSON artifact from an earlier worker build can contain,
 * because the renderer must never fail to produce a report over a bad field.
 */

const VALID: ReasonCode = {
  code: "veto.min_edge",
  params: { market: "Double Chance 1X", edge: -2, min: 1.5 },
};
// ORACLE is the subject, per the owner's 2026-10-03 decision, applied on the
// way out by normalise().
const VALID_TEXT =
  "ORACLE did not select Double Chance 1X. The edge is -2.0 percentage points. " +
  "The minimum edge is 1.5 percentage points.";

describe("isReasonCode", () => {
  it("accepts a code with params", () => {
    expect(isReasonCode(VALID)).toBe(true);
  });

  it("accepts a code with no params key", () => {
    expect(isReasonCode({ code: "report.caveat" })).toBe(true);
  });

  it("rejects a missing or empty code", () => {
    expect(isReasonCode({})).toBe(false);
    expect(isReasonCode({ code: "" })).toBe(false);
    expect(isReasonCode({ code: 7 })).toBe(false);
  });

  it("rejects params that are not a plain object", () => {
    expect(isReasonCode({ code: "x", params: [] })).toBe(false);
    expect(isReasonCode({ code: "x", params: "y" })).toBe(false);
    expect(isReasonCode({ code: "x", params: null })).toBe(false);
  });

  it("rejects non-objects", () => {
    for (const value of [null, undefined, 3, "veto.min_edge", true]) {
      expect(isReasonCode(value)).toBe(false);
    }
  });
});

describe("codesOf", () => {
  it("keeps the valid entries and drops the rest", () => {
    const input = [VALID, null, { code: "gate.data_quality" }, { nope: 1 }, "junk"];
    expect(codesOf(input)).toHaveLength(2);
  });

  it("returns an empty list for anything that is not an array", () => {
    expect(codesOf(null)).toEqual([]);
    expect(codesOf({ code: "x" })).toEqual([]);
    expect(codesOf("veto.min_edge")).toEqual([]);
  });

  it("returns an empty list when the field is absent, which is the legacy row case", () => {
    // A board written before the codes existed has no field at all. The
    // renderer then falls back to the legacy strings, so this must not throw.
    expect(codesOf(undefined)).toEqual([]);
  });
});

describe("codeOf", () => {
  it("returns the single code or null", () => {
    expect(codeOf(VALID)).toEqual(VALID);
    expect(codeOf(null)).toBeNull();
    expect(codeOf([VALID])).toBeNull();
  });
});

// ── the coverage walk ──────────────────────────────────────────────────────
//
// A code the engine or the renderer names must exist in the phrasebook, or a
// delivered report throws at render time instead of in CI. An entry nothing
// names is dead weight: it reads as coverage and lints nothing.
//
// The walk therefore has to match how codes are actually written. The first
// version of this test matched only `phrase("...")`, which no caller in the
// engine uses: the engine emits object literals, `{ code: "flag.low_corner",
// params: { rate } }`. An audit measured 21 such sites naming 18 distinct codes
// in engine/src and 0 hits from that regex, so "0 violations" meant "the pattern
// never fired" and the liveness assertion had been reduced to
// `toBeGreaterThanOrEqual(0)`, which is true of every possible walk.
//
// Three shapes are matched now and each one is asserted to find at least one
// site. Measured on this tree: `code:` 18 (file, code) pairs, `phrase(` 2,
// `literal` 46, and 46 of the book's 100 codes wired. The object-literal shape
// is what the engine writes and the bare-literal shape is what the Python
// renderer writes, so the walk now sees both halves of the pipeline.

const REPO = fileURLToPath(new URL("../../..", import.meta.url));
const SRC = fileURLToPath(new URL("../src", import.meta.url));
const INVENTORY = join(REPO, "docs", "evidence", "STE_INVENTORY.md");

/**
 * Every tree a code can be named in: the engine, the runtime, the renderer.
 *
 * There is no skip list, and that is the change from the version this replaced.
 * The old walk exempted `ste_phrase.py` and `packages/engine/src/report/ste` by
 * path, on the reasoning that a code named in the formatter's own usage
 * docstring is documentation, not a caller. A path exemption is an escape hatch
 * with no way to see it from the failure message, so prose is now removed from
 * every file instead (see `stripProse`), which handles the docstring case
 * directly. Both exempt paths were re-measured with stripping in place and name
 * no code at all, so dropping them costs nothing and leaves the walk with no
 * exceptions to justify.
 */
const WALK_ROOTS = [
  SRC,
  join(REPO, "packages", "runtime", "src"),
  join(REPO, "packages", "runtime", "scripts"),
];
const WALK_EXTENSIONS = [".ts", ".py", ".mjs", ".js"];

/** A phrasebook code: lower case, at least one dot. Rejects "INTERNAL". */
const CODE_SHAPE = /^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$/;

/**
 * The ways a code is written. The label is only for the failure message.
 *
 * `literal` is the table-driven form: `VERDICT_CODES`, the glossary `TERMS` and
 * the commentary `PATTERNS` all name a code as a bare string and hand it to
 * `ste_phrase.phrase`. It is the only shape that needs a filter, so the filter
 * is applied to that shape alone.
 */
const CODE_SHAPES = [
  ["code:", /\bcode\s*:\s*["']([\w.]+)["']/g],
  ["phrase(", /\b(?:phrase|phraseType|phrase_type)\(\s*["']([\w.]+)["']/g],
  ["literal", /["']([\w]+(?:\.[\w]+)+)["']/g],
] as const;

const BOOK = phrasebook();

/** A bare literal counts as a code only under a namespace the book already uses. */
const NAMESPACES = new RegExp(
  `^(?:${[...new Set(Object.keys(BOOK).map((code) => code.split(".")[0]))].sort().join("|")})\\.`
);

/** Blank a span in place, keeping newlines so a line number stays meaningful. */
function blank(out: string[], from: number, to: number): void {
  for (let at = from; at < to; at += 1) {
    if (out[at] !== "\n") out[at] = " ";
  }
}

/**
 * Comments and docstrings removed, so prose cannot keep a code alive.
 *
 * "A call site names it" has to mean a call site. Without this, the string
 * `code: "flag.low_corner"` inside a commented-out block still reads as wiring,
 * and the cheapest way to retire a verdict table becomes a comment rather than a
 * deletion. The docstring of `ste_phrase.py` quotes `phrase("veto.min_edge", …)`
 * and the docstring of `phrase.ts` names nothing, so both are exactly the
 * evidence that must not count.
 *
 * Strings are stepped over, never blanked, because the literals being looked for
 * ARE strings; only comments and docstrings are blanked, so nothing else moves.
 * A `#` or `//` inside a string literal is therefore still read as text.
 */
function stripProse(text: string, ext: string): string {
  const out = text.split("");
  const python = ext === ".py";
  let at = 0;
  while (at < text.length) {
    const triple = text.slice(at, at + 3);
    if (python && (triple === '"""' || triple === "'''")) {
      const end = text.indexOf(triple, at + 3);
      const stop = end === -1 ? text.length : end + 3;
      blank(out, at, stop);
      at = stop;
      continue;
    }
    const two = text.slice(at, at + 2);
    if (python ? text[at] === "#" : two === "//") {
      const end = text.indexOf("\n", at);
      const stop = end === -1 ? text.length : end;
      blank(out, at, stop);
      at = stop;
      continue;
    }
    if (!python && two === "/*") {
      const end = text.indexOf("*/", at + 2);
      const stop = end === -1 ? text.length : end + 2;
      blank(out, at, stop);
      at = stop;
      continue;
    }
    if (text[at] === '"' || text[at] === "'" || (!python && text[at] === "`")) {
      // Step over the whole string rather than blanking it. A regex literal such
      // as /["']/ can look like an unterminated quote here; stepping over it
      // leaves the text intact, so the only cost is a missed comment.
      const quote = text[at];
      let cursor = at + 1;
      while (cursor < text.length) {
        if (text[cursor] === "\\") {
          cursor += 2;
          continue;
        }
        if (text[cursor] === quote) break;
        // An apostrophe in prose is only possible inside a comment or a string,
        // both handled above, so a newline ends a Python string: a plain quote.
        if (python && text[cursor] === "\n") break;
        cursor += 1;
      }
      at = Math.min(cursor + 1, text.length);
      continue;
    }
    at += 1;
  }
  return out.join("");
}

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (WALK_EXTENSIONS.some((ext) => full.endsWith(ext))) out.push(full);
  }
  return out;
}

/**
 * Every (code, shape) pair `text` names, one per shape that matched it.
 *
 * A pair list rather than a map on purpose: `flag.corner_heavy` is written as
 * an object literal and also matched by the bare-literal shape in the same file,
 * and a code is evidence of wiring whichever shape found it, so no shape may be
 * allowed to hide behind another.
 */
function namedCodes(text: string): Array<[string, string]> {
  const seen = new Set<string>();
  const found: Array<[string, string]> = [];
  for (const [shape, pattern] of CODE_SHAPES) {
    for (const match of text.matchAll(pattern)) {
      const code = match[1];
      if (!CODE_SHAPE.test(code)) continue;
      if (shape === "literal" && !NAMESPACES.test(code)) continue;
      const key = `${shape} ${code}`;
      if (seen.has(key)) continue;
      seen.add(key);
      found.push([code, shape]);
    }
  }
  return found;
}

const WALKED = WALK_ROOTS.flatMap((root) => walk(root)).map((file) => relative(REPO, file));

/** code -> the shapes and files that named it. */
const WIRED = new Map<string, Set<string>>();
/** shape -> how many distinct (file, code) sites that shape found. */
const SHAPE_HITS = new Map<string, number>();

for (const rel of WALKED) {
  const text = stripProse(readFileSync(join(REPO, rel), "utf8"), extname(rel));
  for (const [code, shape] of namedCodes(text)) {
    const where = WIRED.get(code) ?? new Set<string>();
    where.add(`${shape} ${rel}`);
    WIRED.set(code, where);
    SHAPE_HITS.set(shape, (SHAPE_HITS.get(shape) ?? 0) + 1);
  }
}

/** Just the distinct codes, for the shape assertions below. */
function namedOnly(text: string): string[] {
  return [...new Set(namedCodes(text).map(([code]) => code))];
}

describe("every code named in the source exists in the phrasebook", () => {
  it("finds the source files it walks", () => {
    expect(WALKED.length).toBeGreaterThan(100);
    // The renderer is Python, so a walk that only reads TypeScript is not the
    // walk the rule describes.
    expect(WALKED.some((rel) => rel.endsWith(".py"))).toBe(true);
    expect(WALKED.some((rel) => rel.endsWith(".ts"))).toBe(true);
  });

  it("finds a call site in every shape the callers write", () => {
    // The liveness assertion, and the one the audit found had been hollowed out
    // to `toBeGreaterThanOrEqual(0)`. A shape that stops matching takes its
    // count to 0 and fails here, so a clean run can no longer mean "the walk
    // found nothing".
    for (const [shape] of CODE_SHAPES) {
      expect(SHAPE_HITS.get(shape) ?? 0, `no ${shape} site was found anywhere`).toBeGreaterThan(0);
    }
    // 46 of the book's 100 codes are wired today. The floor is well under that,
    // so a walk that quietly stops finding most of them still fails.
    expect(WIRED.size).toBeGreaterThan(20);
  });

  it("resolves every code it found", () => {
    const missing = [...WIRED.entries()]
      .filter(([code]) => !(code in BOOK))
      .map(([code, where]) => `${code} (${[...where].join(", ")})`);
    expect(missing).toEqual([]);
  });
});

describe("the walk reads the shapes the engine and the renderer write", () => {
  it("reads a code out of the object literal the engine pushes", () => {
    // The engine never calls phrase(). It pushes { code, params }, which is why
    // the first version of this test found nothing.
    expect(namedOnly('{ code: "flag.low_home_goal_env", params: { rate: 0.4 } }')).toEqual([
      "flag.low_home_goal_env",
    ]);
    expect("flag.low_home_goal_env" in BOOK).toBe(true);
  });

  it("reads a code out of a phrase call in either language", () => {
    expect(namedOnly('phrase("veto.min_edge", { edge: 1 })')).toEqual(["veto.min_edge"]);
    expect(namedOnly("ste_phrase.phrase('commentary.quote', {})")).toEqual(["commentary.quote"]);
  });

  it("reads a code out of a table entry, and leaves a market name alone", () => {
    expect(namedOnly('("EV", "glossary.ev"),')).toEqual(["glossary.ev"]);
    // Without the namespace filter these read as codes the book cannot hold, and
    // the run fails on a label rather than on a real defect.
    expect(namedOnly('"Over 2.5 Goals", "under_1.5", "engine.state"')).toEqual([]);
  });

  it("would reject a code the book does not hold", () => {
    // The whole point of the walk, proved on its own: a typo at a real call site
    // is read as a code, and the resolve test above turns it into a failure.
    const found = namedOnly('{ code: "flag.low_corner_typo", params: { rate: 3 } }');
    expect(found.filter((code) => !(code in BOOK))).toEqual(["flag.low_corner_typo"]);
  });

  it("would reject an unknown phrase call", () => {
    const found = namedOnly('phrase("veto.men_edge", { market: "M" })');
    expect(found.filter((code) => !(code in BOOK))).toEqual(["veto.men_edge"]);
  });

  it("does not count a code that only survives in a comment or a docstring", () => {
    // The reason the walk strips prose. A commented-out block is the cheapest
    // way to retire a table, and without this it would keep the entry alive.
    const ts = [
      '// code: "flag.low_corner" - retired, wording kept for the glossary',
      "/* labelCode: { code: 'flag.corner_heavy' } */",
      '/* ("PASS", "verdict.pass"), */',
    ].join("\n");
    expect(namedOnly(stripProse(ts, ".ts")), ".ts").toEqual([]);
    // The Python half of the same hole: `#` and a docstring, which is where
    // ste_phrase.py quotes a working phrase() call in its own usage example.
    const py = [
      '# code: "flag.low_corner" - retired, wording kept for the glossary',
      '"""Call phrase("commentary.quote", {"provider": "x"}) to render a row."""',
      "phrase('verdict.pass')",
    ].join("\n");
    expect(namedOnly(stripProse(py, ".py")), ".py").toEqual(["verdict.pass"]);
    // A comment marker inside a string is text, not a comment, so a real code
    // sitting next to a URL is still found.
    expect(
      namedOnly(stripProse('const url = "http://x/y"; phrase("verdict.pass")', ".ts"))
    ).toEqual(["verdict.pass"]);
    expect(namedOnly(stripProse("# see http://x/y\nphrase('verdict.pass')", ".py"))).toEqual([
      "verdict.pass",
    ]);
  });

  it("keeps every code the tree really wires when prose is stripped", () => {
    // Measured, not assumed: stripping the source tree removed 0 of the wired
    // codes, so the filter costs no genuine wiring. If a future refactor moves a
    // code into a comment or a docstring, this fails here, and the dead-entry
    // test below fails too, naming it.
    //
    // The count rose 46 -> 47 on 2026-10-04: `veto.half_total_no_basis` gained a
    // real call site in the engine, so the renderer now reads that code instead
    // of the legacy string, which is what closed the last W2 finding on the
    // shipped report. A count that only ever goes down would have made that
    // improvement impossible to record, which is why this is an equality on the
    // measured number rather than a ceiling.
    // The count rose 47 -> 48 on 2026-10-04: `glossary.kickoff` gained a real call
    // site in ste_glossary.py, because the pick table's kickoff column is headed
    // "KO (WAT)" and KO is a domain abbreviation the reader has to learn. WAT is
    // a clock and stays exempt beside UTC; KO needed a definition, not a waiver.
    expect(WIRED.size).toBe(48);
  });
});

/**
 * Codes that exist in the book and that no call site names yet.
 *
 * This list is the only exemption the dead-entry rule allows, and it lives here,
 * in a reviewed source file, rather than in docs/evidence/STE_INVENTORY.md.
 *
 * Why not the inventory: `tools/build_ste_inventory.py` prints every drafted
 * code in its "Drafted codes not yet wired to a site" section, so a substring
 * check against that file matches all 100 of them. The exemption therefore
 * recorded non-wiring as satisfying the rule, and the test below pins that fact
 * rather than asking the reader to know it.
 *
 * It is checked in both directions, so it cannot quietly become the same escape
 * hatch. A code that is neither wired nor listed fails, and a code that IS wired
 * and is still listed here also fails, which is the signal to delete the line.
 * Whoever wires one of these must remove it from this list in the same change.
 */
const PENDING_WIRING = [
  "baserate.chain",
  "caption.booking_code",
  "caption.header",
  "caption.warning",
  "corroboration.market_anchored",
  "gate.audit_flagged",
  "gate.btts_no_conflict",
  "gate.btts_yes_conflict",
  "gate.data_quality",
  "gate.divergence",
  "gate.draw_probability",
  "gate.draw_value_shadow",
  "gate.long_price",
  "gate.model_below_half",
  "gate.no_consensus_edge",
  "pattern.anomaly",
  "pattern.btts_banker",
  "pattern.corner_kings",
  "pattern.goal_machine",
  "pattern.h2h_dominance",
  "pattern.half_share",
  "pattern.heavy_superior",
  "pattern.trap.t1",
  "pattern.trap.t2",
  "pattern.trap.t3",
  "pattern.trap.t4",
  "pattern.trap.t5",
  "rationale.corroboration",
  "rationale.single_lambda",
  "report.caveat",
  "report.census_absence",
  "report.evidence_absence",
  "report.kickoff_gate",
  "report.raw_absence",
  "report.variance_absence",
  "veto.archetype_chaotic",
  "veto.archetype_defensive",
  "veto.base_rate_divergence",
  "veto.base_rate_early_season",
  "veto.combo_decoupled",
  "veto.deep_total_guard_waived",
  "veto.deep_total_no_xg",
  "veto.goals_down_profile",
  "veto.half_total_basis_waived",
  // Removed from this list 2026-10-04: the engine now pushes this code at its
  // call site, so it is wired rather than pending, and the stale-line test below
  // is what forced the deletion. That closure is what cleared the last W2
  // finding on the shipped report - the legacy string said "fixture".
  "veto.implausible_edge",
  "veto.insufficient_backing",
  "veto.min_edge",
  "veto.min_edge_waived",
  "veto.negative_ev",
  "veto.no_corroborating_signal",
  "veto.travelling_favourite",
  "veto.under_ban",
  "veto.youth_league_pivot",
] as const;

/**
 * The debt may shrink and it may not grow without a deliberate edit on the line
 * below. 54 is the count when the rule was first enforced, with 46 of the book's
 * 100 codes already wired; it drops by one each time a code above is wired.
 */
const MAX_PENDING_WIRING = 54;

describe("every phrasebook entry is named by a call site", () => {
  it("has the inventory, and the inventory cannot stand in for a call site", () => {
    expect(existsSync(INVENTORY)).toBe(true);
    // Asserted rather than assumed: the generator prints the whole drafted book,
    // which is why "mentioned in the inventory" is not evidence of anything. If
    // the generator ever stops printing a code, this fails and says so, and the
    // list above can be retired.
    const inventory = readFileSync(INVENTORY, "utf8");
    expect(Object.keys(BOOK).filter((code) => inventory.includes(code))).toEqual(Object.keys(BOOK));
  });

  it("names every code that no call site names", () => {
    const unaccounted = Object.keys(BOOK).filter(
      (code) => !WIRED.has(code) && !PENDING_WIRING.includes(code)
    );
    expect(unaccounted).toEqual([]);
  });

  it("has no stale line left in the list", () => {
    // A code wired today and still listed is a line nobody deleted, which is how
    // an exemption becomes permanent. This is the failure that forces the list
    // to shrink as the renderer conversion lands.
    expect(PENDING_WIRING.filter((code) => WIRED.has(code))).toEqual([]);
  });

  it("names no code the book does not hold", () => {
    expect(PENDING_WIRING.filter((code) => !(code in BOOK))).toEqual([]);
  });

  it("does not let the list grow", () => {
    expect(PENDING_WIRING.length).toBeLessThanOrEqual(MAX_PENDING_WIRING);
  });
});

describe("every code the reason-code tests name exists in the phrasebook", () => {
  it("resolves against the real book", () => {
    expect(phrase(VALID.code, VALID.params)).toBe(VALID_TEXT);
  });

  it("throws on a code the book does not hold", () => {
    // This is the failure the coverage test exists to prevent across the whole
    // engine: a typo in a code must surface in CI, not in a delivered report.
    expect(() => phrase("veto.does_not_exist", {})).toThrow(/no entry for code/);
  });

  it("throws when a declared slot is missing", () => {
    expect(() => phrase("veto.min_edge", { market: "Over 2.5 Goals" })).toThrow(
      /needs the parameter/
    );
  });

  it("reports the sentence type of a code", () => {
    expect(phrasebook()["rationale.corroboration"].type).toBe("procedural");
    expect(phrasebook()["veto.min_edge"].type).toBe("descriptive");
  });

  it("does not leak an injected book into a later test", () => {
    const fake = {
      "veto.min_edge": { type: "descriptive" as const, text: "fake", params: {}, sample: {} },
    };
    setPhrasebook(fake);
    expect(phrase("veto.min_edge")).toBe("fake");
    // An explicit path reloads from disk, so an injected book cannot make a
    // later assertion in the same process pass for the wrong reason.
    expect(phrase("veto.min_edge", VALID.params, DEFAULT_BOOK_PATH)).toBe(VALID_TEXT);
  });
});

// ── the two formatters, one rounding rule ──────────────────────────────────
//
// The all-samples parity test in tools/test_phrasebook.py cannot see this, and
// that is why it stayed green: only 2 of the book's 100 samples land on a
// rounding boundary, so the 96 that agree outvote the ones that do not.
//
// An audit probed the formats directly and found 5 of 8 cases divergent, because
// `toFixed`, `Math.round`, Python's `round()` and Python's `%.1f` are four
// different rules:
//
//   edge 3.25        -> "+3.3" in TypeScript, "+3.2" in Python
//   edge -3.25       -> "-3.3" in TypeScript, "-3.2" in Python
//   p 44.5           -> "45 percent" in TypeScript, "44 percent" in Python
//   share 62.5       -> "63" in TypeScript, "62" in Python
//   n 1234567.5      -> "1234567.5 matches" vs "1.23457e+06 matches"
//
// So both halves now compute floor(|x| + 0.5) on the scaled magnitude and build
// the digits from that integer: half away from zero, and no exponent. These
// tests hold that rule from both ends, against the real Python module, over a
// sweep of every tie shape rather than over the book's samples.

const PYTHON = process.env.PYTHON ?? "python";
const PY_SCRIPTS = join(REPO, "packages", "runtime", "scripts");
// Every format the book uses. "verbatim" is here because it is the format that
// carries free text, so it is the one that reaches `written()` in both halves,
// and the sweeps below would otherwise never cross that path.
const PROBE_FORMATS = [
  "1dp",
  "signed_1dp",
  "pct0",
  "pct1",
  "signed_pct0",
  "signed_pct1",
  "odds2",
  "digits",
  "verbatim",
  "plural",
] as const;

type Case = { code: string; params: Record<string, unknown> };

/** One code per format, so a probe reads one slot and nothing else. */
function probeBookPath(): string {
  const path = join(mkdtempSync(join(tmpdir(), "ste-probe-")), "probe-book.json");
  const book: Record<string, unknown> = {};
  // A slot that carries its own format and is not declared in `params`, which is
  // the one shape where the two halves used to disagree about a missing value:
  // TypeScript looked the format up first and printed "undefined", Python raised.
  book["probe.inline_only"] = {
    type: "descriptive",
    text: "{v|verbatim}",
    params: {},
    sample: { v: "x" },
  };
  for (const spec of PROBE_FORMATS) {
    const text = spec === "plural" ? "{v|plural:match|matches}" : `{v|${spec}}`;
    book[`probe.${spec}`] = { type: "descriptive", text, params: { v: spec }, sample: { v: 1 } };
  }
  writeFileSync(path, JSON.stringify(book), "utf8");
  return path;
}

/** (format, value) pairs as renderable cases against the probe book. */
function probes(pairs: Array<[string, string | number]>): Case[] {
  return pairs.map(([spec, value]) => ({ code: `probe.${spec}`, params: { v: value } }));
}

/**
 * Render every case twice: once through `phrase.ts` in this process, once
 * through the real `ste_phrase.py` in one subprocess. A case that raises is
 * returned as `RAISED <class>: <message>` on both sides, so a disagreement
 * about *whether* to fail is visible as a disagreement rather than as a crash
 * that hides the comparison.
 */
function render(bookPath: string, cases: Case[]): { ts: string[]; py: string[] } {
  const ts = cases.map((one) => {
    try {
      // The cast is the point of the probe: a case may carry a value the types
      // forbid, because the JSON an older build wrote can hold one.
      return phrase(one.code, one.params as Record<string, string | number>, bookPath);
    } catch (err) {
      const error = err as Error;
      return `RAISED ${error.constructor.name}: ${error.message}`;
    }
  });
  const script = [
    "import importlib.util, json, sys",
    `spec = importlib.util.spec_from_file_location("ste_phrase", ${JSON.stringify(
      join(PY_SCRIPTS, "ste_phrase.py")
    )})`,
    "ste_phrase = importlib.util.module_from_spec(spec)",
    "spec.loader.exec_module(ste_phrase)",
    "book, out = sys.argv[1], []",
    "for case in json.loads(sys.stdin.read()):",
    "    try:",
    "        out.append(ste_phrase.phrase(case['code'], case['params'], book))",
    "    except Exception as exc:",
    "        # exc.args[0], not str(exc): str(KeyError) wraps the message in",
    "        # quotes, so the shape comparison below would see a quoting",
    "        # difference that no caller ever sees (callers read args[0]).",
    "        out.append('RAISED ' + type(exc).__name__ + ': ' + str(exc.args[0] if exc.args else exc))",
    "print(json.dumps(out))",
  ].join("\n");
  const stdout = execFileSync(PYTHON, ["-c", script, bookPath], {
    input: JSON.stringify(cases),
    encoding: "utf8",
  });
  return { ts, py: JSON.parse(stdout) as string[] };
}

/** Which cases the two halves rendered differently, for a failure message. */
function drift(cases: Case[], rendered: { ts: string[]; py: string[] }): unknown[] {
  return cases
    .map((one, index) => ({
      code: one.code,
      params: one.params,
      ts: rendered.ts[index],
      py: rendered.py[index],
    }))
    .filter((row) => row.ts !== row.py);
}

/**
 * A failure message with the class name and the offending value masked out.
 *
 * The class genuinely differs (Error against KeyError/ValueError) and so does the
 * rendering of one value (`null` against `None`), so the two sides are compared
 * on the shape of the message: same reason, same slot, same code.
 */
function messageShape(text: string): string {
  return text.replace(/^RAISED \w+: /, "").replace(/'[^']*'/g, "'…'");
}

/** Every boundary where the four built-ins disagreed, plus the shapes either side. */
const TIE_VALUES = [
  0.05, -0.05, 0.15, -0.15, 0.25, -0.25, 0.75, -0.75, 0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 3.25, -3.25,
  3.75, -3.75, 44.5, -44.5, 62.5, -62.5, 44.49999999999999, -44.49999999999999, 1.005, 2.675,
  -2.675, 0.086, 0.005, -0.005, 0.04, -0.04,
];

/** Magnitudes, including the one that used to reach a reader as an exponent. */
const MAGNITUDE_VALUES = [
  0, 1, 2, 17, 62, 1000, 999999, 1234567.5, -1234567.5, 1234567890123, -1234567890123, 1e-7, 1e21,
];

describe("the two formatters round alike", () => {
  const probe = probeBookPath();

  it("renders the five cases the audit found divergent identically", () => {
    // Pinned on both halves, not only compared, so a rule change in one language
    // alone cannot be absorbed by the other moving with it.
    const expected: Array<[string, string | number, string]> = [
      // signed_1dp: toFixed is half away from zero, %.1f is half to even.
      ["signed_1dp", 3.25, "+3.3"],
      ["signed_1dp", -3.25, "-3.3"],
      // pct0: Math.round is half up, Python round() is banker's.
      ["pct0", 44.5, "45 percent"],
      ["pct0", 62.5, "63 percent"],
      // plural: String(n) is plain, %g switched to an exponent at 1e6.
      ["plural", 1234567.5, "1234567.5 matches"],
    ];
    const { ts, py } = render(probe, probes(expected.map(([spec, value]) => [spec, value])));
    for (const [index, [spec, value, want]] of expected.entries()) {
      expect(ts[index], `TypeScript ${spec} ${value}`).toBe(want);
      expect(py[index], `Python ${spec} ${value}`).toBe(want);
    }
  });

  it("rounds a signed percentage away from zero on both sides", () => {
    // Math.round rounds half toward +infinity, so it gave -44 for -44.5. Half
    // away from zero keeps the signed formats symmetric, which is the whole
    // reason this rule was chosen over Math.round's.
    const cases = probes([
      ["signed_pct0", 44.5],
      ["signed_pct0", -44.5],
      ["pct0", -62.5],
      ["signed_1dp", -44.5],
    ]);
    const rendered = render(probe, cases);
    expect(rendered.ts).toEqual(["+45 percent", "-45 percent", "-63 percent", "-44.5"]);
    expect(rendered.py).toEqual(rendered.ts);
  });

  it("writes a number without an exponent in either language", () => {
    // The one output from this pair that could not be defended, because a reader
    // has to see it: "%g" reached scientific notation at 1e6.
    const cases = probes([
      ["plural", 1234567.5],
      ["plural", 999999],
      ["plural", 1234567890123],
      ["digits", 1e21],
      ["digits", 1e-7],
      ["plural", -1234567.5],
    ]);
    const rendered = render(probe, cases);
    for (const text of [...rendered.ts, ...rendered.py]) {
      expect(text, "a reader must never see an exponent").not.toMatch(/[eE][+-]?\d/);
    }
    expect(rendered.ts).toEqual([
      "1234567.5 matches",
      "999999 matches",
      "1234567890123 matches",
      "1000000000000000000000",
      "0",
      "-1234567.5 matches",
    ]);
    expect(rendered.py).toEqual(rendered.ts);
  });

  it("agrees on every boundary value, in every format", () => {
    const cases = probes(PROBE_FORMATS.flatMap((spec) => TIE_VALUES.map((v) => [spec, v])));
    expect(drift(cases, render(probe, cases))).toEqual([]);
  });

  it("agrees across magnitudes, in every format", () => {
    const cases = probes(PROBE_FORMATS.flatMap((spec) => MAGNITUDE_VALUES.map((v) => [spec, v])));
    expect(drift(cases, render(probe, cases))).toEqual([]);
  });

  it("agrees on every sample the book itself ships", () => {
    // The narrow parity check, kept as well, so a change that breaks a real
    // sentence is still caught if the sweep above is one day narrowed by mistake.
    // loadPhrasebook, not phrasebook(), because the test above injects a fake
    // book and this must not read the fake.
    const book = loadPhrasebook(DEFAULT_BOOK_PATH);
    const cases: Case[] = Object.keys(book).map((code) => ({
      code,
      params: book[code].sample as Record<string, string | number>,
    }));
    expect(cases.length).toBeGreaterThan(50);
    expect(drift(cases, render(DEFAULT_BOOK_PATH, cases))).toEqual([]);
  });

  it("rejects a slot value that is not a number, in both languages", () => {
    // TypeScript used to print "NaN" into a sentence for an unparseable value
    // while Python raised, so the two halves disagreed on the worst output a
    // reader could be shown.
    const cases = probes([["1dp", "not a number"]]);
    const rendered = render(probe, cases);
    for (const text of [rendered.ts[0], rendered.py[0]]) {
      expect(text).toMatch(/^RAISED \w+: phrasebook: '.*' is not a number$/);
    }
  });

  it("refuses a null in a slot, in both languages", () => {
    // `Number(null)` is 0 in JavaScript, so the empty half of this printed
    // "The edge is +0.0 percentage points" for an artifact whose edge is null,
    // while Python raised. A null is not a zero, and a zero reads as a
    // measurement, so this is the worst output the pair can produce.
    const cases: Case[] = [
      { code: "probe.pct0", params: { v: null } },
      { code: "probe.signed_1dp", params: { v: null } },
      { code: "probe.verbatim", params: { v: null } },
      { code: "probe.plural", params: { v: null } },
    ];
    const rendered = render(probe, cases);
    for (const text of [...rendered.ts, ...rendered.py]) {
      expect(text).toMatch(/^RAISED \w+: phrasebook: '.*' is not a (number|word)$/);
    }
    expect(rendered.ts.map(messageShape)).toEqual(rendered.py.map(messageShape));
  });

  it("refuses a boolean in a slot, in both languages", () => {
    // `float(True)` is 1.0 and `Number(true)` is 1, so both halves printed
    // "1 percent" for a boolean in a rate slot, and the written formats
    // disagreed outright: "true" against "True". A boolean is not a rate.
    const cases: Case[] = [
      { code: "probe.pct0", params: { v: true } },
      { code: "probe.verbatim", params: { v: false } },
    ];
    const rendered = render(probe, cases);
    for (const text of [...rendered.ts, ...rendered.py]) {
      expect(text).toMatch(/^RAISED \w+: phrasebook: '.*' is not a (number|word)$/);
    }
    expect(rendered.ts.map(messageShape)).toEqual(rendered.py.map(messageShape));
  });

  it("refuses a slot the caller did not supply, in both languages", () => {
    // The inline shape is the one that used to leak: TypeScript resolved the
    // format from the template, found it, and printed "undefined", while Python
    // checked for the value first and raised.
    const cases: Case[] = [
      { code: "probe.inline_only", params: {} },
      { code: "probe.pct0", params: {} },
      { code: "probe.verbatim", params: {} },
    ];
    const rendered = render(probe, cases);
    for (const text of [...rendered.ts, ...rendered.py]) {
      expect(text).toMatch(/needs the parameter|has no format for slot/);
    }
    expect(rendered.ts.map(messageShape)).toEqual(rendered.py.map(messageShape));
    // And the inline shape names the slot, so the failure points at the cause.
    expect(rendered.ts[0]).toMatch(/probe\.inline_only' has no format for slot 'v'/);
    expect(rendered.py[0]).toMatch(/probe\.inline_only' has no format for slot 'v'/);
  });
});
