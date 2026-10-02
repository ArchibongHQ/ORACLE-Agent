/** [2026-10-02 — overhaul P0/G1] Golden replay loader tests.
 *
 *  The loader is the foundation of every acceptance number in
 *  `docs/plans/ORACLE_OVERHAUL_PLAN_2026-10-02.md`, so it is pinned to hard
 *  values from the frozen sidecar rather than "it loaded something".
 */
import { describe, expect, it } from "vitest";
import {
  buildGoldenIndex,
  GOLDEN_DATE,
  GOLDEN_NOW_UTC,
  GOLDEN_SIDECAR_PATH,
  loadGoldenRecords,
  loadGoldenSidecar,
} from "../src/goldenReplay.js";
import { findSidecarDetail, sidecarKey } from "../src/selectFixtures.js";

describe("golden replay loader", () => {
  it("pins the golden identity constants", () => {
    expect(GOLDEN_DATE).toBe("2026-10-02");
    expect(GOLDEN_NOW_UTC).toBe("2026-10-02T08:57:00Z");
    expect(GOLDEN_SIDECAR_PATH.replace(/\\/g, "/")).toContain("docs/evidence/golden/2026-10-02/");
  });

  it("reads the 224-event 2026-10-02 sidecar", () => {
    const records = loadGoldenRecords();
    expect(records).toHaveLength(224);
    expect(records[0]?.["eventId"]).toBe("sr:match:68932364");
  });

  it("parses the first event to Kazakhstan v Moldova", () => {
    const events = loadGoldenSidecar();
    expect(events).toHaveLength(224);
    const first = events[0]!;
    expect(first.eventId).toBe("sr:match:68932364");
    expect(first.home).toBe("Kazakhstan");
    expect(first.away).toBe("Moldova");
  });

  it("carries the typed odds + stats blocks into the canonical detail", () => {
    const index = buildGoldenIndex();
    const detail = findSidecarDetail(index.detailByKey, "Kazakhstan", "Moldova");
    expect(detail).toBeDefined();
    expect(detail!.odds?.allMarkets?.length ?? 0).toBeGreaterThan(100);
    expect(detail!.stats).not.toBeNull();
  });

  it("indexes every event by its canonical sidecarKey", () => {
    const index = buildGoldenIndex();
    expect(index.date).toBe(GOLDEN_DATE);
    expect(index.byKey.size).toBe(index.events.length);
    expect(index.detailByKey.size).toBe(index.events.length);
    for (const ev of index.events) {
      expect(index.byKey.has(sidecarKey(ev.home, ev.away))).toBe(true);
    }
  });
});
