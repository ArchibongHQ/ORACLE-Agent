import { describe, expect, it } from "vitest";
import { varianceBandFor } from "../src/marketsV3/outputs.js";

describe("varianceBandFor — EP2-9", () => {
  it("class path: S+lowVariance+short+deep = low; X+long = high", () => {
    expect(varianceBandFor({ cls: "S", lowVariance: true, odds: 1.25, sampleN: 5 })).toBe("low");
    expect(varianceBandFor({ cls: "X", odds: 9.0, sampleN: 5 })).toBe("high");
  });

  it("class path: M plain = med; L thin-sample = high", () => {
    expect(varianceBandFor({ cls: "M", odds: 2.0, sampleN: 5 })).toBe("med");
    // L base 2 + thin sample +1 = 3 → high.
    expect(varianceBandFor({ cls: "L", odds: 3.0, sampleN: 2 })).toBe("high");
  });

  it("no-cls path: matrix member = low; longshot = high; mid = med", () => {
    expect(varianceBandFor({ lowVariance: true, odds: 1.3, sampleN: 5 })).toBe("low");
    expect(varianceBandFor({ lowVariance: false, odds: 9.0, sampleN: 5 })).toBe("high");
    expect(varianceBandFor({ odds: 2.0, sampleN: 5 })).toBe("med");
  });

  it("thin or unknown sample adds one step (never silently ignored)", () => {
    // No-cls mid base 1 + unknown sample +1 = 2 → med (boundary held).
    expect(varianceBandFor({ odds: 2.0, sampleN: null })).toBe("med");
    // No-cls 2.5–3.99 base 2 + thin +1 = 3 → high.
    expect(varianceBandFor({ odds: 3.0, sampleN: 1 })).toBe("high");
  });

  it("invalid odds ⇒ null (stated absence, never a guessed band)", () => {
    expect(varianceBandFor({ cls: "S", lowVariance: true, odds: 0, sampleN: 5 })).toBeNull();
    expect(varianceBandFor({ cls: "S", lowVariance: true, odds: 1, sampleN: 5 })).toBeNull();
    expect(varianceBandFor({ cls: "S", lowVariance: true, odds: NaN, sampleN: 5 })).toBeNull();
  });

  it("is deterministic: same inputs ⇒ same band", () => {
    const a = varianceBandFor({ cls: "M", lowVariance: false, odds: 2.4, sampleN: 4 });
    const b = varianceBandFor({ cls: "M", lowVariance: false, odds: 2.4, sampleN: 4 });
    expect(a).toBe(b);
  });
});
