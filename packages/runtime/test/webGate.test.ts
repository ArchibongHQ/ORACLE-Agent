/** [2026-09-14 E8 — v3 W] Web-gate status + deviation-risk list.
 *
 *  The audit header must read a computed state, never a narrative: an empty
 *  platform sidecar (the concrete all-providers-failed fetch) ⇒ BLOCKED with
 *  the deviation-risk rows (away handicaps, AH-pivots, corner-overs,
 *  integer-line overs) for the owner's manual check; predictions are never
 *  synthesised and web opinion never overrides captured data.
 */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { loadPlatformByFixture } from "../src/oracleBetMarketSlate.js";
import { deviationRiskRows, webGateStatus } from "../src/webGate.js";

describe("[E8] webGateStatus — the v3 W state machine", () => {
  it("empty sidecar ⇒ BLOCKED (all providers failed — the 402/403/off state)", () => {
    const g = webGateStatus(0, 5);
    expect(g.status).toBe("BLOCKED");
    expect(g.label).toBe("BLOCKED");
    // [2026-10-03 STE] Was /never synthes/i. The reason is now controlled
    // English, and the point of the line is unchanged: ORACLE states the
    // absence and does not fill it in.
    expect(g.reason).toContain("ORACLE does not create data.");
  });

  it("full selection coverage ⇒ VERIFIED", () => {
    const g = webGateStatus(5, 5);
    expect(g.status).toBe("VERIFIED");
    expect(g.label).toBe("VERIFIED");
  });

  it("partial coverage ⇒ PARTIAL(n/m)", () => {
    const g = webGateStatus(3, 6);
    expect(g.status).toBe("PARTIAL");
    expect(g.label).toBe("PARTIAL(3/6)");
  });

  it("no selected rows ⇒ BLOCKED (nothing to verify)", () => {
    expect(webGateStatus(2, 0).status).toBe("BLOCKED");
  });
});

describe("[2026-10-18] webGate reason is truthful about WHY it is blocked", () => {
  it("absent cache (the 10-18 live state: 904 analysed, no .tmp/platform_preds) says so, not 'sidecar empty'", () => {
    const root = mkdtempSync(join(tmpdir(), "wg-"));
    try {
      const map = loadPlatformByFixture(root, "2026-10-18");
      expect(map.size).toBe(0);
      const g = webGateStatus(0, 39, map.size);
      expect(g.status).toBe("BLOCKED");
      expect(g.reason).toContain(".tmp/platform_preds/<date>.json is absent or empty");
      expect(g.reason).not.toContain("sidecar is empty");
      expect(g.reason).not.toMatch(/sources failed/);
      expect(g.reason).toContain("ORACLE does not create data.");
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });

  it("a populated cache that matches no selected fixture is a key mismatch, still BLOCKED", () => {
    const root = mkdtempSync(join(tmpdir(), "wg-"));
    try {
      mkdirSync(join(root, ".tmp", "platform_preds"), { recursive: true });
      writeFileSync(
        join(root, ".tmp", "platform_preds", "2026-10-18.json"),
        JSON.stringify({ "a_fc|b_fc": [{ platform: "Forebet", pred1x2: "H" }] })
      );
      const map = loadPlatformByFixture(root, "2026-10-18");
      expect(map.size).toBe(1);
      const g = webGateStatus(0, 39, map.size);
      expect(g.status).toBe("BLOCKED");
      expect(g.reason).toContain("holds 1 fixture(s) but none matches the 39 selected");
      // and coverage still flips it: the gate is not weakened, only worded honestly
      expect(webGateStatus(39, 39, map.size).status).toBe("VERIFIED");
      expect(webGateStatus(3, 39, map.size).status).toBe("PARTIAL");
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });
});

describe("[E8] deviationRiskRows — the v3 W-3 risk families", () => {
  const row = (
    over: Partial<{ marketType: string; market: string; side: string; pivotedFrom: string }>
  ) => ({ home: "A FC", away: "B FC", marketType: "over25", market: "Over 2.5", ...over });

  it("BLOCKED risk list carries the corner-over + away-handicap + AH-pivot + integer-line rows", () => {
    const risks = deviationRiskRows([
      row({ marketType: "corners_over95", market: "Over 9.5 Corners" }),
      row({ marketType: "ah_away_plus1", market: "AH Away +1.0" }),
      row({ marketType: "ah_away_plus15", market: "AH +1.5", pivotedFrom: "Under 2.5" }),
      row({ marketType: "over2", market: "Over 2 Goals" }),
    ]);
    expect(risks.map((r) => r.risk)).toEqual(
      expect.arrayContaining(["corner-over", "away-handicap", "ah-pivot", "integer-line-over"])
    );
  });

  it("the plain home over is NOT listed (not a v3 W-3 family)", () => {
    const risks = deviationRiskRows([
      row({ marketType: "over25", market: "Over 2.5" }),
      row({ marketType: "over35", market: "Over 3.5" }),
    ]);
    expect(risks).toEqual([]);
  });

  it("home-side handicaps are NOT away-handicaps (only received away legs)", () => {
    const risks = deviationRiskRows([
      row({ marketType: "ah_home_minus1", market: "AH Home -1.0" }),
    ]);
    const away = risks.filter((r) => r.risk === "away-handicap");
    expect(away).toEqual([]);
  });
});
