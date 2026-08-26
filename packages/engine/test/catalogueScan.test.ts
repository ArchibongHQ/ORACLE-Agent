/** BTB v3 T1 — catalogue scanner: proves the engine now SEES the full
 *  specifier-keyed book (the monoculture root-cause fix). Uses a REAL scraped
 *  fixture (Real Madrid v Real Sociedad, 1449 markets) committed verbatim. */

import { describe, expect, it } from "vitest";
import { scanCataloguePrices } from "../src/marketsV3/oracleBetMarketEngine.js";
import type { OracleEngineFixture } from "../src/types.js";
import raw from "./fixtures/catalogueFixture.json";

const fx = {
  ...(raw as object),
} as unknown as OracleEngineFixture;

describe("BTB v3 §12 — catalogue scanner sees the FULL book", () => {
  const prices = scanCataloguePrices(fx);
  const keys = Object.keys(prices);

  it("maps ≥25 distinct priced MarketTypes from one rich fixture", () => {
    expect(keys.length).toBeGreaterThanOrEqual(25);
  });

  it("covers every required market family (doctrine §12)", () => {
    const has = (k: string) => keys.includes(k) && typeof prices[k as never] === "number";
    // Totals ladder incl. integer Asian lines with push boundaries
    expect(has("over15")).toBe(true);
    expect(has("under15")).toBe(true);
    expect(has("over20")).toBe(true);
    expect(has("under20")).toBe(true);
    expect(has("over25")).toBe(true);
    expect(has("over30")).toBe(true);
    expect(has("over35")).toBe(true);
    // AH ladder incl. deep lines
    expect(has("ah_home_minus05")).toBe(true);
    expect(has("ah_home_minus1")).toBe(true);
    expect(has("ah_home_minus2")).toBe(true);
    expect(has("ah_away_plus2")).toBe(true);
    // Team totals BOTH directions both sides
    expect(has("team_home_over05")).toBe(true);
    expect(has("team_home_under05")).toBe(true);
    expect(has("team_away_over05")).toBe(true);
    expect(has("team_away_under15")).toBe(true);
    // Insurance / BTTS / DC / DNB / FH
    expect(has("btts_yes")).toBe(true);
    expect(has("dc_1x")).toBe(true);
    expect(has("dnb_home")).toBe(true);
    expect(has("fh_over05")).toBe(true);
  });

  it("prices are honest decimals > 1", () => {
    for (const k of keys) {
      const v = prices[k as never] as number;
      expect(Number.isFinite(v)).toBe(true);
      expect(v).toBeGreaterThan(1);
    }
  });

  it("unsupported catalogue lines are honestly skipped", () => {
    // The sidecar lists total=5/5.5/6 and hcp=±3.75 etc. — no MarketType exists.
    expect(keys.includes("over55")).toBe(false);
  });
});
