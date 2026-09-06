/** [2026-09-05 Phase 3 — data-consumption audit manifest parity test]
 *  Locks the §3/§13 audit invariant: every acquired SportyBetStats key in the
 *  canonical universe MUST be accounted for by ENGINE_STATS_CONSUMPTION with a
 *  valid consumption tier, and every "none" entry is an honest documented
 *  dormant state (never silently dropped from the report — the renderer still
 *  shows it via the catch-all/raw-JSON blocks). */
import { describe, expect, it } from "vitest";
import {
  ENGINE_STATS_CONSUMPTION,
  SPORTYBET_STATS_UNIVERSE,
  manifestCoversUniverse,
  type StatsConsumption,
} from "../src/marketsV3/statsConsumption.js";

describe("[Phase 3] data-consumption manifest parity", () => {
  it("covers every key in the canonical SportyBetStats universe", () => {
    const { ok, missing } = manifestCoversUniverse();
    expect(missing).toEqual([]);
    expect(ok).toBe(true);
  });

  it("every manifest entry is a valid consumption tier", () => {
    const valid: StatsConsumption[] = ["price", "gate", "report", "none"];
    for (const [key, tier] of Object.entries(ENGINE_STATS_CONSUMPTION)) {
      expect(valid, `key ${key} has invalid tier ${tier}`).toContain(tier);
    }
  });

  it("the core pricing inputs are never demoted from `price` (regression pin)", () => {
    for (const key of ["goals", "xg", "overunder", "h2h", "recentMatchDetails", "recentMatches", "form"]) {
      expect(ENGINE_STATS_CONSUMPTION[key]).toBe("price");
    }
    for (const key of ["standings", "corners", "cards", "congestion", "availability"]) {
      expect(ENGINE_STATS_CONSUMPTION[key]).toBe("gate");
    }
  });

  it("corners/cards are consumed as gates (the Phase 2/3 activation)", () => {
    // Phase 2 consumes corner/card means for flags + archetype/P_adj; Phase 3
    // gates candidate activation on the same data. Either way: NOT "none".
    expect(["gate", "price"]).toContain(ENGINE_STATS_CONSUMPTION.corners);
    expect(["gate", "price"]).toContain(ENGINE_STATS_CONSUMPTION.cards);
  });
});