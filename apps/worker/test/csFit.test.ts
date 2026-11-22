import { describe, expect, it } from "vitest";
import { csFitMaxAgeDays, shouldRefitCsModel } from "../src/csFit.js";

const DAY = 86_400_000;
const now = Date.UTC(2026, 10, 22, 4, 30);

describe("shouldRefitCsModel", () => {
  it("fits when the file is missing", () => {
    expect(shouldRefitCsModel(null, now, 7)).toBe(true);
  });
  it("skips a fresh file", () => {
    expect(shouldRefitCsModel(now - 2 * DAY, now, 7)).toBe(false);
    expect(shouldRefitCsModel(now - 6.9 * DAY, now, 7)).toBe(false);
  });
  it("fits at or past the max age", () => {
    expect(shouldRefitCsModel(now - 7 * DAY, now, 7)).toBe(true);
    expect(shouldRefitCsModel(now - 30 * DAY, now, 7)).toBe(true);
  });
  it("fits when the mtime is in the future (clock skew)", () => {
    expect(shouldRefitCsModel(now + DAY, now, 7)).toBe(true);
  });
});

describe("csFitMaxAgeDays", () => {
  it("defaults to 7 and ignores junk", () => {
    expect(csFitMaxAgeDays(undefined)).toBe(7);
    expect(csFitMaxAgeDays("")).toBe(7);
    expect(csFitMaxAgeDays("abc")).toBe(7);
    expect(csFitMaxAgeDays("-1")).toBe(7);
  });
  it("accepts a valid override", () => {
    expect(csFitMaxAgeDays("14")).toBe(14);
    expect(csFitMaxAgeDays("0")).toBe(0);
  });
});
