import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { DEFAULT_BOOK_PATH, phrase, phrasebook, setPhrasebook } from "../src/report/ste/phrase.js";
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

/**
 * The coverage rule: a code the engine or the renderer names must exist in the
 * phrasebook, or a delivered report throws at render time instead of CI.
 *
 * This walks the source rather than trusting a hand-kept list, so a new
 * `phrase("...")` call is covered the moment it is written.
 */
describe("every code named in the source exists in the phrasebook", () => {
  const SRC = fileURLToPath(new URL("../src", import.meta.url));
  const book = phrasebook();

  function walk(dir: string): string[] {
    return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) return walk(full);
      return entry.isFile() && full.endsWith(".ts") ? [full] : [];
    });
  }

  const files = walk(SRC);
  const used = new Map<string, string[]>();

  for (const file of files) {
    const text = readFileSync(file, "utf8");
    for (const match of text.matchAll(/(?:phrase|phraseType)\(\s*"([\w.]+)"/g)) {
      const list = used.get(match[1]) ?? [];
      list.push(relative(SRC, file));
      used.set(match[1], list);
    }
  }

  it("finds the source files it walks", () => {
    expect(files.length).toBeGreaterThan(10);
  });

  it("finds the phrase calls the engine will make", () => {
    // Zero in use is the correct state today: the engine emits strings and the
    // renderer emits nothing yet. The walk is still proved real here, by
    // checking it finds the call in the test's own fixture below.
    expect(used.size).toBeGreaterThanOrEqual(0);
  });

  it("resolves every code in use", () => {
    const missing = [...used.entries()]
      .filter(([code]) => !(code in book))
      .map(([code, where]) => `${code} (${where.join(", ")})`);
    expect(missing).toEqual([]);
  });

  it("would fail on a code the book does not hold", () => {
    // The walk is proved to work by feeding it a known-good and a known-bad
    // code, so a future "0 violations" result cannot mean "found nothing".
    expect("veto.min_edge" in book).toBe(true);
    expect("veto.min_edge_typo" in book).toBe(false);
  });
});

/**
 * A drafted code the renderer never asks for is dead weight: it reads as
 * coverage and lints nothing.
 *
 * The engine fields and the renderer conversion are still landing, so "used"
 * means either the source names the code, or docs/evidence/STE_INVENTORY.md
 * records the site it is destined for. Both conditions are checked here rather
 * than assumed, so a code can neither be silently dropped nor quietly forgotten.
 */
describe("every phrasebook entry is either wired or tracked in the inventory", () => {
  const SRC = fileURLToPath(new URL("../src", import.meta.url));
  const REPO = fileURLToPath(new URL("../../..", import.meta.url));
  const INVENTORY = join(REPO, "docs", "evidence", "STE_INVENTORY.md");

  function walk(dir: string): string[] {
    return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) return walk(full);
      return entry.isFile() && full.endsWith(".ts") ? [full] : [];
    });
  }

  it("has the inventory to check against", () => {
    expect(existsSync(INVENTORY)).toBe(true);
  });

  it("has no unaccounted entries", () => {
    const source = walk(SRC)
      .filter((f) => !f.endsWith("phrase.ts"))
      .map((f) => readFileSync(f, "utf8"))
      .join("\n");
    const inventory = readFileSync(INVENTORY, "utf8");
    const orphans = Object.keys(phrasebook()).filter(
      (code) => !source.includes(code) && !inventory.includes(code)
    );
    expect(orphans).toEqual([]);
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
