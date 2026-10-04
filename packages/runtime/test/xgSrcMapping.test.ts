/** [2026-10-03 B4] The sidecar → engine mapping must carry the xG provenance
 *  tag. Without `src` a `gismo-proxy` row (OLS on the same season goals) was
 *  indistinguishable from event-level xG and the engine credited it as real. */
import { buildEnsembleLambda } from "@oracle/engine";
import { describe, expect, it } from "vitest";
import { toOracleEngineFixture } from "../src/oracleBetMarketSlate.js";
import type { SportyBetEvent } from "../src/selectFixtures.js";

function ev(src: string): SportyBetEvent {
  return {
    home: "Proxy Home",
    away: "Proxy Away",
    marketCount: 10,
    league: "Test League",
    kickoff_utc: "2026-10-03T18:00:00Z",
    detail: {
      odds: { "1x2": { home: 2.1, draw: 3.4, away: 3.4 } },
      stats: {
        goals: {
          home: { avg_scored: 1.6, avg_conceded: 1.1 },
          away: { avg_scored: 1.2, avg_conceded: 1.4 },
        },
        xg: {
          home: { xgf: 2.083, xga: 1.421, src },
          away: { xgf: 0.9, xga: 1.7, src },
        },
      },
    } as SportyBetEvent["detail"],
  };
}

describe("[2026-10-03 B4] xG src survives toOracleEngineFixture", () => {
  it("keeps src on both sides", () => {
    const fx = toOracleEngineFixture(ev("gismo-proxy"));
    expect(fx.stats?.xg?.home?.src).toBe("gismo-proxy");
    expect(fx.stats?.xg?.away?.src).toBe("gismo-proxy");
  });

  it("a mapped proxy fixture is not real xG in the engine; a real one is", () => {
    expect(buildEnsembleLambda(toOracleEngineFixture(ev("gismo-proxy"))).info.hasRealXg).toBe(
      false
    );
    expect(buildEnsembleLambda(toOracleEngineFixture(ev("understat"))).info.hasRealXg).toBe(true);
  });
});
