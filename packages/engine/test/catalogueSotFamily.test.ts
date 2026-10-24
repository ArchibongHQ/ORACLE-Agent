/** [2026-10-24 D1 — SOT / shots separation] Pins the quantity behind the
 *  "Shots on Target Over/Under" catalogue family (SportyBet id 900393).
 *
 *  WHAT THIS TEST IS FOR. Until D1 the TS scanner bound that family onto the
 *  `shots_*` names while the Python mapping and the contract had already moved
 *  the SOT ladder to `sot_*` — the same MarketType therefore meant one quantity
 *  in TS and another in Python, and `shots_*` (SportyBet id 900394, the real
 *  total-shots count) had no producer in either language. This test fails the
 *  moment the family is pointed back at `shots_*`, and it also pins the honest
 *  refusal: the total-shots family has no mean in possessionValue, so it must
 *  stay unproduced rather than be priced off the shots-on-target mean.
 *
 *  Plain English: id 900393 is "how many of the shots hit the target". That is
 *  `sot_*`. It is not, and must never again be, `shots_*`. */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  MARKET_TYPE_SET,
  type MarketType,
  type OracleEngineFixture,
  scanCataloguePrices,
} from "../src/index.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const ENGINE_SRC = join(HERE, "..", "src", "marketsV3", "oracleBetMarketEngine.ts");

/** A fixture whose ONLY book entry is the SOT match-total family, so every key
 *  the scanner returns was produced by that family. */
const fxWith = (
  allMarkets: Array<{
    desc: string;
    specifier?: string;
    outcomes: Array<{ desc: string; odds: number }>;
  }>
): OracleEngineFixture =>
  ({
    home: "Spartak Pleven",
    away: "Hebar Pazardzhik",
    league: "Bulgarian Second League",
    odds: { allMarkets },
  }) as unknown as OracleEngineFixture;

const sotEntry = (line: string) => ({
  desc: "Shots on Target Over/Under",
  specifier: `total=${line}`,
  outcomes: [
    { desc: `Over ${line}`, odds: 1.9 },
    { desc: `Under ${line}`, odds: 1.9 },
  ],
});

describe("[2026-10-24 D1 — the SOT catalogue family emits sot_* only]", () => {
  it("binds 900393 onto the sot_ ladder, both legs, and never onto shots_", () => {
    const prices = scanCataloguePrices(fxWith([sotEntry("8.5")]));
    // Both legs land on the SOT names — these are what the adapter's
    // possessionValue.shots_on_target_avg mean may price.
    expect(prices["sot_over_8_5" as MarketType]).toBe(1.9);
    expect(prices["sot_under_8_5" as MarketType]).toBe(1.9);
    // [2026-10-24 D3] The pre-split `shots_*` 4.5-13.5 names were DELETED, so
    // there is nothing left to assert "stays empty" about — the strong form is
    // that this one catalogue entry produces EXACTLY this pair and nothing else.
    // Before D1 it produced `shots_over_8_5`/`shots_under_8_5`; that name pair
    // no longer exists to catch it, so the key set is the pin.
    expect(Object.keys(prices).sort()).toEqual(["sot_over_8_5", "sot_under_8_5"]);
  });

  it("produces NO shots_* key at all, for any line the family carries", () => {
    // 3.5 is included: the pinned 2026-10-23 scrape quotes it (2 market
    // instances), so it is part of the family's live ladder.
    const lines = ["3.5", "4.5", "5.5", "6.5", "7.5", "8.5", "9.5", "10.5", "11.5", "12.5", "13.5"];
    const prices = scanCataloguePrices(fxWith(lines.map(sotEntry)));
    const keys = Object.keys(prices);
    // The family is live: every line produced its SOT pair.
    for (const line of lines) {
      const digits = line.replace(".", "_");
      expect(keys).toContain(`sot_over_${digits}`);
      expect(keys).toContain(`sot_under_${digits}`);
    }
    // Not one shots_* key may come out of the SOT family.
    expect(keys.filter((k) => k.startsWith("shots_"))).toEqual([]);
  });

  it("leaves the total-shots family (900394) unproduced rather than mispriced", () => {
    // "Shots Over/Under" is the real total-shots family. possessionValue carries
    // no total-shots mean (only shots_on_target_avg), so there is nothing honest
    // to price it from: no producer, and no borrowed SOT mean.
    const prices = scanCataloguePrices(
      fxWith([
        {
          desc: "Shots Over/Under",
          specifier: "total=21.5",
          outcomes: [
            { desc: "Over 21.5", odds: 1.9 },
            { desc: "Under 21.5", odds: 1.9 },
          ],
        },
      ])
    );
    expect(prices["shots_over_21_5" as MarketType]).toBeUndefined();
    expect(prices["shots_under_21_5" as MarketType]).toBeUndefined();
    expect(Object.keys(prices)).toEqual([]);
  });

  it("the SOT line table's every target is a sot_* name (source pin)", () => {
    // The catalogue paths above can only catch this at one line each; the table
    // itself is the thing that carried the defect, so read it whole. A future
    // edit that re-points any rung at shots_* fails here.
    const src = readFileSync(ENGINE_SRC, "utf8");
    const table = /const SOT_LINE_TO_TYPE[^=]*=\s*\{([\s\S]*?)\n\};/.exec(src);
    expect(table, "SOT_LINE_TO_TYPE table not found in the engine source").not.toBeNull();
    // Each row is `"over_4.5": "sot_over_4_5",`, so the quoted token after the
    // colon is the MarketType target.
    const values = [...(table as RegExpExecArray)[1].matchAll(/:\s*"([a-z0-9_]+)"/g)].map(
      (m) => m[1] as string
    );
    // [2026-10-24 D1 follow-up] 11 lines x over/under. This pinned 20 (10 lines)
    // while the contract carried the 3.5 rung, i.e. `sot_over_3_5` and
    // `sot_under_3_5` were declared and unproduced; the feed does quote 3.5, so
    // the table was extended rather than the pair retired.
    expect(values.length).toBe(22);
    expect(values.filter((v) => !v.startsWith("sot_"))).toEqual([]);
    // Every target must be a real contract member: a table entry naming a type
    // the contract lacks would scan prices onto a key nothing can price.
    for (const v of values) expect(MARKET_TYPE_SET.has(v), `no contract type ${v}`).toBe(true);
    // And the renamed symbols must exist: the old names are gone.
    expect(src).not.toMatch(/SHOTS_LINE_TO_TYPE/);
    expect(src).not.toMatch(/function shotsLineOf\(/);
    expect(src).not.toMatch(/function fixtureShotsMeans\(/);
  });
});
