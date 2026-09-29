import { describe, expect, it } from "vitest";
import {
  buildCandidateCensus,
  corroborationStamp,
} from "../src/marketsV3/oracleBetMarketEngine.js";

describe("corroborationStamp — EP2-5a", () => {
  it("unions goal notes + anchored split + stat backing, deduped", () => {
    const s = corroborationStamp(["H2H overs trend", "O/U hit-rates >60%"], true, [
      "O/U hit-rates",
      "venue scoring rates",
      "H2H overs trend",
    ]);
    expect(s.corroborationReasons).toEqual([
      "H2H overs trend",
      "O/U hit-rates >60%",
      "market-anchored λ split",
      "O/U hit-rates",
      "venue scoring rates",
    ]);
    expect(s.corroborationCount).toBe(5);
    // Total = every evaluated check: 2 goal notes + 3 backing + 1 anchored.
    expect(s.corroborationTotal).toBe(6);
  });

  it("without the anchored split the string is absent and the total drops it", () => {
    const s = corroborationStamp(["league ≥2.8 gpg"], false, ["real xG data"]);
    expect(s.corroborationReasons).toEqual(["league ≥2.8 gpg", "real xG data"]);
    expect(s.corroborationCount).toBe(2);
    expect(s.corroborationTotal).toBe(3);
  });

  it("count never exceeds total (fail-closed arithmetic)", () => {
    const s = corroborationStamp(["a", "a"], true, ["a"]);
    expect(s.corroborationCount).toBeLessThanOrEqual(s.corroborationTotal);
    expect(s.corroborationCount).toBe(2); // "a" + anchored split
    expect(s.corroborationTotal).toBe(4);
  });

  it("an empty inventory stamps 0/1 — the ≥2 floor vetoes it upstream, never here", () => {
    const s = corroborationStamp([], false, []);
    expect(s.corroborationCount).toBe(0);
    expect(s.corroborationTotal).toBe(1);
  });
});

describe("buildCandidateCensus — EP2-5b", () => {
  it("reconciles arithmetically on the live 2026-09-28 shape", () => {
    const c = buildCandidateCensus({
      vetoTotal: 3066,
      vetoByCategory: { "min-edge bar": 748, "EV floor": 654 },
      pricedEligible: 89,
      viableDeduped: 84,
      shipped: 28,
    });
    expect(c.enumerated).toBe(3155);
    expect(c.enumerated).toBeGreaterThanOrEqual(c.pricedEligible);
    expect(c.pricedEligible).toBeGreaterThanOrEqual(c.viableDeduped);
    expect(c.viableDeduped).toBeGreaterThanOrEqual(c.shipped);
    expect(c.vetoedByCategory).toEqual({ "min-edge bar": 748, "EV floor": 654 });
  });

  it("holds the chain on degenerate inputs (never negative, never inverted)", () => {
    const c = buildCandidateCensus({
      vetoTotal: 0,
      vetoByCategory: {},
      pricedEligible: 0,
      viableDeduped: 0,
      shipped: 0,
    });
    expect(c.enumerated).toBe(0);
    expect(c.shipped).toBe(0);
  });
});
