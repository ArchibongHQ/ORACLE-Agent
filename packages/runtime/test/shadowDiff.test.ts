import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { diffSlates, shadowDiffPath, writeShadowDiff } from "../src/shadowDiff.js";

/** [2026-10-04 P8] The shadow diff is evidence for the cutover: it must be
 *  right on a hand-built pair, deterministic, and impossible to crash. */

const row = (o: Record<string, unknown>): Record<string, unknown> => ({
  league: "L1",
  market: String(o.marketType ?? "m"),
  bookOdds: 2,
  ev: 0.05,
  track: "value",
  stakePct: 1,
  ...o,
});

const ctx = { date: "2026-10-02", nowUtc: "2026-10-02T08:57:00Z", inputsHash: "h1" };

function pair(): { ts: Record<string, unknown>; py: Record<string, unknown> } {
  const ts = {
    selectedTop39: [
      // agreed: same fixture, same market (TS has the eventId, Python not)
      row({ home: "Ranheim", away: "Egersunds IK", eventId: "e1", marketType: "over25" }),
      // same fixture, different market
      row({ home: "Brann", away: "Molde", marketType: "dc_1x", stakePct: 0.5 }),
      // TS only
      row({ home: "Lyn", away: "Start", marketType: "btts_yes" }),
    ],
  };
  const py = {
    engineMeta: { engine: "python", analystStatus: "partial", inputsHash: "h1" },
    vetoCensus: { byCategory: { tally_contradiction: 4, price_drift: 4, kickoff: 9 } },
    selectedTop39: [
      row({ home: "RANHEIM", away: "Egersunds  IK", marketType: "over25", cPrime: 3, xPrime: 0 }),
      row({ home: "Brann", away: "Molde", marketType: "ah_home_minus05", stakePct: 0.25 }),
      row({ home: "Viking", away: "Bodo", marketType: "under25", stakePct: 0 }),
      row({ home: "Tromso", away: "HamKam", marketType: "over15", bookOdds: "1.40" }),
    ],
  };
  return { ts, py };
}

describe("diffSlates", () => {
  it("classifies a hand-built pair", () => {
    const { ts, py } = pair();
    const d = diffSlates(ts, py, ctx);
    expect(d.counts).toEqual({
      tsRows: 3,
      pyRows: 4,
      tsFixtures: 3,
      pyFixtures: 4,
      both: 1,
      sameFixtureDifferentMarket: 1,
      tsOnly: 1,
      pyOnly: 2,
      pyUnderLegs: 1,
      pySupportedRows: 0,
      bothMoney: 1,
    });
    expect(d.both[0].fixtureKey).toBe("id:e1");
    expect(d.both[0].py.cPrime).toBe(3);
    expect(d.both[0].py.xPrime).toBe(0);
    expect(d.both[0].ts.cPrime).toBeNull();
    expect(d.sameFixtureDifferentMarket[0].ts[0].marketType).toBe("dc_1x");
    expect(d.sameFixtureDifferentMarket[0].py[0].marketType).toBe("ah_home_minus05");
    expect(d.tsOnly.map((r) => r.marketType)).toEqual(["btts_yes"]);
    expect(d.pyOnly.map((r) => r.fixture).sort()).toEqual(["Tromso v HamKam", "Viking v Bodo"]);
    expect(d.pyOnly.find((r) => r.marketType === "over15")?.odds).toBe(1.4);
    expect(d.pyUnderLegs[0].marketType).toBe("under25");
    expect(d.boardSizeDelta).toBe(1);
    expect(d.stakeTotals).toEqual({ tsPct: 2.5, pyPct: 2.25 });
    expect(d.analystStatus).toBe("partial");
    expect(d.pyVetoReasons).toEqual([
      { reason: "kickoff", count: 9 },
      { reason: "price_drift", count: 4 },
      { reason: "tally_contradiction", count: 4 },
    ]);
    expect(d.engineMeta).toMatchObject({ engine: "python" });
    expect(d.generatedFrom).toEqual(ctx);
  });

  it("is deterministic — same inputs (in any row order) give identical JSON", () => {
    const a = pair();
    const b = pair();
    (b.ts.selectedTop39 as unknown[]).reverse();
    (b.py.selectedTop39 as unknown[]).reverse();
    const j1 = JSON.stringify(diffSlates(a.ts, a.py, ctx));
    const j2 = JSON.stringify(diffSlates(a.ts, a.py, ctx));
    const j3 = JSON.stringify(diffSlates(b.ts, b.py, ctx));
    expect(j1).toBe(j2);
    expect(j1).toBe(j3);
  });

  it("never throws on missing or malformed input; absent ⇒ null", () => {
    expect(() => diffSlates(null, undefined, ctx)).not.toThrow();
    const d = diffSlates({ selectedTop39: [42, null, { home: "A" }] }, "garbage", ctx);
    expect(d.counts.tsRows).toBe(1);
    expect(d.counts.pyRows).toBe(0);
    expect(d.tsOnly[0]).toMatchObject({ marketType: null, odds: null, ev: null, league: null });
    expect(d.analystStatus).toBeNull();
    expect(d.engineMeta).toBeNull();
    expect(d.python).toBeNull();
  });

  it("counts stake-0 Supported rows apart from Python's money rows", () => {
    // [P8 review] a real golden Python slate is 4 money + 24 Supported rows; the
    // dual-key receipt must not present the Supported tier as Python picks.
    const ts = { selectedTop39: [row({ home: "A", away: "B", marketType: "over15" })] };
    const py = {
      selectedTop39: [
        row({ home: "A", away: "B", marketType: "over15", track: "supported", tier: "supported" }),
        row({ home: "C", away: "D", marketType: "over25" }),
        row({ home: "E", away: "F", marketType: "btts_yes", track: "supported", stakePct: 0 }),
      ],
    };
    const d = diffSlates(ts, py, ctx);
    expect(d.counts).toMatchObject({ pyRows: 3, pySupportedRows: 2, both: 1, bothMoney: 0 });
  });

  it("falls back to top39 when selectedTop39 is empty", () => {
    const d = diffSlates({ selectedTop39: [], top39: [row({ home: "A", away: "B" })] }, {}, ctx);
    expect(d.counts.tsRows).toBe(1);
  });
});

describe("writeShadowDiff", () => {
  it("writes under <tmpRoot>/oracle_engine and returns null instead of throwing", () => {
    const tmp = mkdtempSync(join(tmpdir(), "shadowDiff-"));
    try {
      const d = diffSlates(pair().ts, pair().py, ctx);
      const p = writeShadowDiff(tmp, "2026-10-02", d);
      expect(p).toBe(shadowDiffPath(tmp, "2026-10-02"));
      expect(JSON.parse(readFileSync(p as string, "utf8")).counts.both).toBe(1);
      expect(writeShadowDiff(tmp, "../x", d)).toBeNull();
      expect(
        writeShadowDiff(tmp, "2026-10-02", d, () => {
          throw new Error("EACCES");
        })
      ).toBeNull();
    } finally {
      rmSync(tmp, { recursive: true, force: true });
    }
  });
});
