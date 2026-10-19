/**
 * Close-out WP-3.9: every WS9 shadow market is either bound to its EXACT real
 * SportyBet name or refused. The fixture is extracted from the archived
 * 2026-10-18 capture (sha256 pinned in the file), so the names are the feed's,
 * not a guess.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { mapMarket } from "../src/marketMap.js";

interface ShadowMarket {
  cat: string;
  side: string;
  id: number;
  specifier: string | null;
  bind: boolean;
  name?: string;
  family?: string;
  why?: string;
}

const here = dirname(fileURLToPath(import.meta.url));
const table = JSON.parse(readFileSync(join(here, "fixtures", "shadowMarkets.json"), "utf8")) as {
  markets: ShadowMarket[];
  source_sha256: string;
};

describe("WP-3.9 — shadow markets bind exactly or not at all", () => {
  it("the fixture names a real captured feed and every entry carries an id", () => {
    expect(table.source_sha256).toMatch(/^[0-9a-f]{64}$/);
    for (const m of table.markets) {
      expect(Number.isInteger(m.id) && m.id > 0).toBe(true);
      expect(typeof m.bind).toBe("boolean");
      if (m.bind) expect(m.name).toBeTruthy();
      else expect(m.why).toBeTruthy();
    }
  });

  for (const m of table.markets) {
    it(`${m.bind ? "binds" : "refuses"} ${m.cat} — ${m.side}`, () => {
      const got = mapMarket(m.cat, m.side);
      if (!m.bind) {
        expect(got).toBeNull();
        return;
      }
      expect(got).not.toBeNull();
      expect(got?.sportyMarket).toBe(m.name);
      expect(got?.family).toBe(m.family);
      // The line is read from the raw side, so the decimal survives normalise().
      expect(got?.line).toBe(Number(m.side.replace(/^\D+/, "")));
    });
  }

  it("a count label never falls through to a goals or 1X2 market", () => {
    for (const cat of ["Bookings 1X2", "Fouls 1X2", "Offsides 1X2", "1st Half Fouls 1X2"]) {
      expect(mapMarket(cat, "Home")).toBeNull();
    }
    for (const cat of ["1st Half - Total Bookings", "1st Half - Total Corners"]) {
      expect(mapMarket(cat, "Over 1.5")).toBeNull();
    }
  });
});
