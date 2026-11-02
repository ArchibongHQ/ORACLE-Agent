/** [2026-11-02] HFPTS engine -> booking resolver, end to end on a REAL feed.
 *  Every distinct `book_as` the engine emitted for the 2026-11-01 slate (10
 *  slips, plus the rest of the engine's output that also carries a book_as) is
 *  run through the real resolveSelection bookAs path against the real
 *  `odds.allMarkets` of an event that offers it (fixture generated from the
 *  archived sidecar feed by .tmp/e2e/gen.py). The expected market/outcome ids
 *  come from the feed itself, not from the resolver. No network, no browser. */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  type BookAs,
  resolveSelection,
  type SportyBetEventData,
  type SportyBetMarket,
} from "../src/resolveSelection.js";

interface Entry {
  book_as: BookAs;
  bookedOdds: number | null;
  fromSlips: number;
  fromOther: number;
  eventId: string;
  expected: { marketId: string; outcomeId: string; marketName: string };
  markets: SportyBetMarket[];
}

const here = dirname(fileURLToPath(import.meta.url));
const fx = JSON.parse(
  readFileSync(join(here, "fixtures", "directive_e2e_2026-11-01.json"), "utf8")
) as { slipLegCount: number; entries: Entry[] };

const resolve = (e: Entry) => {
  const data: SportyBetEventData = {
    eventId: e.eventId,
    gameId: "1",
    markets: e.markets,
  };
  return resolveSelection(data, {
    mapping: { sportyMarket: e.book_as.market_name, sportySelection: e.book_as.selection_desc },
    bookAs: e.book_as,
    odds: e.bookedOdds ?? 1.5,
  });
};

const label = (e: Entry) =>
  `${e.book_as.market_name} | ${e.book_as.specifier} | ${e.book_as.selection_desc}`;

describe("HFPTS directive -> booking resolver (real 2026-11-01 feed)", () => {
  it("fixture covers the slips' legs", () => {
    expect(fx.slipLegCount).toBeGreaterThanOrEqual(
      fx.entries.filter((e) => e.fromSlips > 0).length
    );
    expect(fx.entries.length).toBeGreaterThan(0);
    expect(fx.entries.filter((e) => e.fromSlips > 0).length).toBeGreaterThan(0);
  });

  it.each(
    fx.entries.map((e) => [label(e), e] as const)
  )("binds %s to the exact feed market and outcome id", (_l, e) => {
    const r = resolve(e);
    expect(r.matched).toBe(true);
    if (!r.matched) return;
    expect(r.selection.marketId).toBe(e.expected.marketId);
    expect(r.selection.outcomeId).toBe(e.expected.outcomeId);
    expect(r.selection.marketName).toBe(e.expected.marketName);
    expect(r.selection.specifier.replace(/\s/g, "")).toBe(e.book_as.specifier.replace(/\s/g, ""));
  });

  it("never binds a decoy market sharing a name prefix", () => {
    const up = fx.entries.filter((e) => e.book_as.market_name === "1X2 - 1UP");
    expect(up.length).toBeGreaterThan(0);
    for (const e of up) {
      const r = resolve(e);
      expect(r.matched && r.selection.marketId).toBe("60200");
      expect(r.matched && r.selection.marketId).not.toBe("1");
    }
    const whole = fx.entries.find(
      (e) => e.book_as.market_name === "Over/Under" && e.book_as.specifier === "total=2"
    );
    expect(whole).toBeDefined();
    const r = whole ? resolve(whole) : undefined;
    expect(r?.matched && r.selection.specifier).toBe("total=2");
    expect(r?.matched && r.selection.outcomeDesc).toBe("Over 2");
  });

  it("covers every market family the directive can emit", () => {
    const names = new Set(fx.entries.map((e) => e.book_as.market_name));
    for (const n of [
      "Goal Bounds",
      "Goal Bounds - Home",
      "Goal Bounds - Away",
      "Excluded Goals",
      "1X2 - 1UP",
      "Next Goal",
      "Both Halves Under X.5",
      "Handicap",
      "Double Chance",
      "Draw No Bet",
      "Corners - Over/Under",
      "Home Team Total Corners",
      "Away Team Total Corners",
      "1st Half - Over/Under",
      "2nd Half - Total",
      "Home To Win Either Half",
      "Away To Win Either Half",
      "GG/NG",
      "Home Team Or Over X.5",
      "Away Team Or Over X.5",
    ]) {
      expect(names.has(n), n).toBe(true);
    }
    const bh = fx.entries.find((e) => e.book_as.market_name === "Both Halves Under X.5");
    expect(bh?.book_as.selection_desc).toBe("No");
    expect(bh?.book_as.specifier).toBe("total=1.5");
  });

  it("a book_as absent from the book is refused, not approximated", () => {
    const e = fx.entries[0] as Entry;
    const r = resolveSelection(
      { eventId: e.eventId, gameId: "1", markets: [] },
      { mapping: { sportyMarket: "x", sportySelection: "y" }, bookAs: e.book_as, odds: 1.5 }
    );
    expect(r.matched).toBe(false);
  });
});
