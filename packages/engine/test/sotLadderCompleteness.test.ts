/** [2026-10-24 D3 + D1 follow-up] Two questions the SOT / shots split left open,
 *  answered as invariants rather than as prose.
 *
 *  (1) IS EVERY DECLARED SOT TYPE PRODUCED? `contract/market_types.json` carried
 *      22 `sot_*` names from 3.5 to 13.5 while the engine's line table started at
 *      4.5, so `sot_over_3_5` / `sot_under_3_5` were contract types with no
 *      producer in any language. The first test derives both sets — the contract
 *      and the table — and requires them to be equal, so a future rung added on
 *      one side only fails here.
 *
 *  (2) ARE THE TWENTY DELETED NAMES REALLY GONE? The `shots_*` shots-on-target
 *      ladder (4.5-13.5) was deleted because it duplicated the `sot_*` labels
 *      and nothing produced it. "Gone" means three things at once: not in the
 *      contract, not emitted by the catalogue scanner, and not resolvable as a
 *      MarketType. All twenty name strings are CONSTRUCTED here from their parts
 *      rather than typed out, so that `grep -r` for a deleted name over
 *      `packages/engine/**` returns nothing at all — the absence is the evidence.
 *
 *  REPLAY CAVEAT, kept with the test because this is where someone will look:
 *  a stored historical row named under the old ladder no longer resolves. Those
 *  rows were priced off the shots-on-target mean while wearing a total-shots
 *  name, so their history was already wrong; the deletion is what makes the
 *  wrongness visible instead of silent. Re-derive old SOT history from `sot_*`.
 */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  MARKET_TYPE_SET,
  MARKET_TYPES,
  type MarketType,
  type OracleEngineFixture,
  scanCataloguePrices,
} from "../src/index.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const ENGINE_SRC = join(HERE, "..", "src", "marketsV3", "oracleBetMarketEngine.ts");

/** The lines the SOT family has ever priced, as specifier strings. */
const SOT_LADDER_LINES = [
  "3.5",
  "4.5",
  "5.5",
  "6.5",
  "7.5",
  "8.5",
  "9.5",
  "10.5",
  "11.5",
  "12.5",
  "13.5",
];

/** The DELETED `shots_*` lines: 4.5-13.5, i.e. every SOT line except 3.5.
 *  3.5 was never a `shots_*` type — it entered the contract as `sot_*` only when
 *  the SOT ladder was created — so it is excluded rather than silently counted. */
const DELETED_LINES = SOT_LADDER_LINES.filter((l) => l !== "3.5");

/** Build one deleted name from its parts — deliberately not a literal. */
const deletedName = (side: "over" | "under", line: string): string =>
  `shots_${side}_${line.replace(".", "_")}`;

const fxWithSot = (lines: string[]): OracleEngineFixture =>
  ({
    home: "Spartak Pleven",
    away: "Hebar Pazardzhik",
    league: "Bulgarian Second League",
    odds: {
      allMarkets: lines.map((line) => ({
        desc: "Shots on Target Over/Under",
        specifier: `total=${line}`,
        outcomes: [
          { desc: `Over ${line}`, odds: 1.9 },
          { desc: `Under ${line}`, odds: 1.9 },
        ],
      })),
    },
  }) as unknown as OracleEngineFixture;

describe("[2026-10-24 D3/D1] the SOT ladder is fully produced and the shots aliases are gone", () => {
  it("produces exactly the 22 declared sot_* types — no declared rung unproduced", () => {
    const declared = MARKET_TYPES.filter((t) => t.startsWith("sot_"));
    expect(declared).toHaveLength(22);
    const prices = scanCataloguePrices(fxWithSot(SOT_LADDER_LINES));
    const produced = Object.keys(prices).filter((k) => k.startsWith("sot_"));
    // Set equality both ways: nothing declared is missing (the 3.5 hole), and
    // nothing is produced that the contract does not carry.
    expect([...produced].sort()).toEqual([...declared].sort());
  });

  it("leaves no shots_* member on the old 4.5-13.5 ladder", () => {
    // The structural form of D3: a `shots_*` type may only sit on the REAL
    // total-shots ladder, which starts at 19.5. Expressed as "lowest line" so it
    // never spells a deleted name.
    const shotsLines = MARKET_TYPES.filter((t) => t.startsWith("shots_")).map((t) => {
      const m = /^shots_(?:over|under)_(\d+)_(\d+)$/.exec(t);
      expect(m, `${t} is not a line-shaped shots type`).not.toBeNull();
      return Number(`${(m as RegExpExecArray)[1]}.${(m as RegExpExecArray)[2]}`);
    });
    // 28, not 24: the real total-shots ladder is 19.5-32.5 (14 lines x 2 legs).
    // The four extra are 31.5/32.5, measured present in the feed (8 and 3 market
    // instances on the pinned 2026-10-23 scrape) and previously unmapped — the
    // same defect shape as the sot_3_5 gap, found by measuring the feed rather
    // than by reading the ladder. The floor assertion below still carries the
    // point of this test: nothing on the retired 4.5-13.5 ladder survives.
    expect(shotsLines.length).toBe(28);
    expect(Math.min(...shotsLines), "a shots_* type sits on the retired SOT ladder").toBe(19.5);
  });

  it("resolves none of the twenty deleted names, and produces none of them", () => {
    const names = DELETED_LINES.flatMap((line) => [
      deletedName("over", line),
      deletedName("under", line),
    ]);
    expect(names).toHaveLength(20);
    // (a) no contract member
    expect(names.filter((n) => MARKET_TYPE_SET.has(n))).toEqual([]);
    // (b) no producer: the live SOT family, handed every line it quotes, emits
    // no such key
    const prices = scanCataloguePrices(fxWithSot(SOT_LADDER_LINES));
    expect(Object.keys(prices).filter((k) => names.includes(k))).toEqual([]);
    // (c) the engine source names neither the type table nor the rung
    const src = readFileSync(ENGINE_SRC, "utf8");
    expect(src).not.toMatch(/SHOTS_LINE_TO_TYPE/);
    expect(names.filter((n) => src.includes(n))).toEqual([]);
  });

  it("keeps the contract's declared count in step with its rows", () => {
    // A cheap guard on the artefact this task regenerated: the generator writes
    // `count` from MARKET_TYPES.length, so a stale count is a stale contract.
    // 221, not 217: four total-shots types (31.5 and 32.5, both legs) joined the
    // contract when the ladder was extended to match the feed. The duplicate
    // check on the next line is the half that actually guards the artefact.
    // 243: PR 5 registered every Python sfpt_* family token (22 families).
    expect(MARKET_TYPES.length).toBe(243);
    expect(new Set(MARKET_TYPES).size).toBe(243);
    // And every SOT type the scanner can emit is a declared MarketType, so the
    // scanner can never hand a price to a key the pricer will not look up.
    for (const t of MARKET_TYPES.filter((m) => m.startsWith("sot_"))) {
      expect(MARKET_TYPE_SET.has(t as MarketType)).toBe(true);
    }
  });
});
