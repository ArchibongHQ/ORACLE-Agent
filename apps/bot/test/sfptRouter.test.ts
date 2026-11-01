/** Router rules for the natural-English agent: which bare messages are booking codes,
 *  and how a pasted /adjudicate body is read. Imports the pure module by relative path
 *  (the bot's index.ts has start-up side effects and cannot be imported in a unit test). */
import { describe, expect, it } from "vitest";
import {
  isBareBookingCode,
  keywordFallback,
  parsePastedPicks,
} from "../../../packages/runtime/src/sfptChat.js";

describe("bare booking code vs free text", () => {
  it.each(["picks", "acca", "value", "today", "status"])("%s goes to the agent", (w) => {
    expect(isBareBookingCode(w)).toBe(false);
    expect(keywordFallback(w, false)).not.toBeNull();
  });
  it.each(["A1B2C3D4", "ABCDEFGH"])("%s is punted as a code", (c) => {
    expect(isBareBookingCode(c)).toBe(true);
  });
});

describe("/adjudicate body", () => {
  it("reads multi-line pasted picks after the command is stripped", () => {
    const msg =
      "/adjudicate@OracleBot\nYes / Man City v Brighton / Home Team to Win Either Half / 1.38\nAway (-1.0) / Venezia v Inter / Asian Handicap / 1.56";
    const body = msg.replace(/^\/adjudicate(?:@\w+)?\s*/i, "");
    const { picks, unparsed } = parsePastedPicks(body);
    expect(picks).toHaveLength(2);
    expect(unparsed).toEqual([]);
  });
});
