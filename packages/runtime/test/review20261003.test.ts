/** [2026-10-03 review R5] Proxy xG (src "gismo-proxy*") is a deterministic
 *  function of the season goals the model already reads — it must not earn
 *  the xG completeness weight or count as a populated xG input. */
import { describe, expect, it, vi } from "vitest";
import type { SportyBetEvent, SportyBetEventDetail } from "../src/selectFixtures.js";

vi.mock("@oracle/llm", () => ({ callClaudeCode: vi.fn() }));
const { scoreCompleteness } = await import("../src/goalsV3/completeness.js");
const { inspectEvent } = await import("../src/marketsV3/completenessInputs.js");

function detail(xgSrc: string | undefined | "none"): SportyBetEventDetail {
  return {
    eventId: "sr:match:1",
    odds: { "1x2": { home: 1.8, draw: 3.6, away: 4.2 }, ou25: { over: 1.9, under: 1.9 } },
    stats: {
      form: { home: { last5: "WWDLW" }, away: { last5: "LLDWW" } },
      goals: {
        home: { avg_scored: 1.5, avg_conceded: 1.0 },
        away: { avg_scored: 1.1, avg_conceded: 1.4 },
      },
      overunder: { home: { over25_pct: 0.6 }, away: { over25_pct: 0.5 } },
      ...(xgSrc === "none"
        ? {}
        : {
            xg: {
              home: { xgf: 1.6, xga: 1.0, ...(xgSrc ? { src: xgSrc } : {}) },
              away: { xgf: 1.2, xga: 1.3, ...(xgSrc ? { src: xgSrc } : {}) },
            },
          }),
    },
    statscoverage: null,
  } as unknown as SportyBetEventDetail;
}
const ev = (d: SportyBetEventDetail): SportyBetEvent =>
  ({ home: "A", away: "B", marketCount: 1, detail: d }) as SportyBetEvent;

describe("[2026-10-03 review R5] proxy xG is not real xG in runtime completeness", () => {
  it("scoreCompleteness: proxy xG scores like no xG and keeps the xgMissing penalty", () => {
    const none = scoreCompleteness(detail("none"));
    for (const src of ["gismo-proxy", "gismo-proxy-recent5"]) {
      const proxy = scoreCompleteness(detail(src));
      expect(proxy.score).toBe(none.score);
      expect(proxy.penaltyFlags.xgMissing).toBe(true);
      expect(proxy.sources.some((s) => /gismo-proxy/.test(s))).toBe(false);
    }
  });

  it("scoreCompleteness: real-sourced (or untagged legacy) xG still earns the weight", () => {
    const none = scoreCompleteness(detail("none"));
    expect(scoreCompleteness(detail("understat")).score).toBe(none.score + 10);
    expect(scoreCompleteness(detail(undefined)).score).toBe(none.score + 10);
  });

  it("inspectEvent: proxy xG is not a populated xG input", () => {
    expect(inspectEvent(ev(detail("gismo-proxy"))).xg).toBe(false);
    expect(inspectEvent(ev(detail("understat"))).xg).toBe(true);
    expect(inspectEvent(ev(detail(undefined))).xg).toBe(true);
  });
});
