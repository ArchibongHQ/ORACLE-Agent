/** [2026-09-13 E2 — v3 A-13] Token-validation guard tests.
 *
 * v3 A-13: numeric parse only after the token is a real, in-domain number;
 * failures fall to the NEXT documented fallback — never cast, never silent 0.
 * The pre-E2 defect: `a ?? b` only falls through on null/undefined, so a
 * hostile FIRST operand ("—", NaN, -1, Infinity, BOM-prefixed strings from
 * `Season goals —/—`-style rows) propagated straight into λ math. These tests
 * pin the shared guards (validPer90/validRate), the guarded-chain semantics,
 * and the partial-placeholder case (valid side used, other NA).
 */
import { describe, expect, it } from "vitest";
import { normaliseScoringSide, validPer90, validRate } from "../src/marketsV3/dataConsumption.js";

const HOSTILE: unknown[] = [
  "—",
  "",
  "—/1.667",
  "\uFEFF1.5", // BOM-prefixed numeric string (real feed condition, evid/ corpus)
  "1.5", // numeric STRING, not a number
  NaN,
  -1,
  Infinity,
  null,
  undefined,
];

describe("[E2 / v3 A-13] validPer90 / validRate token guards", () => {
  it("rejects every hostile token: em-dash, empty, partial placeholder, BOM string, NaN, -1, Infinity", () => {
    // Value-returning guards: a hostile token yields undefined (the ?? chain
    // falls through) — never false, which `false ?? next` would not fall on.
    for (const v of HOSTILE) expect(validPer90(v)).toBeUndefined();
  });

  it("accepts legitimate per-match values including 0 and >1 (returns the value itself)", () => {
    for (const v of [0, 0.4, 1, 1.5, 2.5, 6]) expect(validPer90(v)).toBe(v);
  });

  it("validRate additionally rejects >1 (rate domain) while accepting [0,1]", () => {
    expect(validRate(0)).toBe(0);
    expect(validRate(0.5)).toBe(0.5);
    expect(validRate(1)).toBe(1);
    expect(validRate(1.4)).toBeUndefined();
    expect(validRate(2.5)).toBeUndefined();
    for (const v of HOSTILE) expect(validRate(v)).toBeUndefined();
  });

  it("chain semantics: a hostile first operand falls through to the next source (?? alone would not)", () => {
    const pick = (a: unknown, b: unknown): number | undefined => validPer90(a) ?? validPer90(b);
    expect(pick("—", 1.2)).toBe(1.2); // the pre-E2 bug: "—" ?? 1.2 === "—"
    expect(pick(NaN, 0.9)).toBe(0.9);
    expect(pick(-1, 1.1)).toBe(1.1);
    expect(pick(Infinity, 1.3)).toBe(1.3);
    expect(pick(1.6, 1.2)).toBe(1.6); // valid first operand wins
    expect(pick("—", "—")).toBeUndefined(); // both hostile ⇒ no value ⇒ engine fallback
  });

  it("partial placeholder (—/1.667-style row): the valid side is used, the other is NA — never a cast", () => {
    const norm = normaliseScoringSide(
      {
        matches: 5,
        scored_avg: "—",
        conceded_avg: 0.4,
        btts_rate: 0.4,
        failed_to_score_rate: 0.2,
        clean_sheet_rate: 0.6,
        scoring_1h_rate: 0.44,
      },
      5
    );
    expect(norm.scored).toBeNull(); // NA — not 0, not NaN, never a cast
    expect(norm.conceded).toBe(0.4); // the valid side is used
    expect(norm.btts).toBe(0.4);
    expect(norm.fh).toBe(0.44);
  });
});
