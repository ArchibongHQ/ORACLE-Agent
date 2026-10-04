/** [2026-10-02 — overhaul P0/G1] Golden replay loader tests.
 *
 *  The loader is the foundation of every acceptance number in
 *  `docs/plans/ORACLE_OVERHAUL_PLAN_2026-10-02.md`, so it is pinned to hard
 *  values from the frozen sidecar rather than "it loaded something".
 */

import { existsSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  buildGoldenIndex,
  GOLDEN_AS_SHIPPED_PATH,
  GOLDEN_DATE,
  GOLDEN_DAYS,
  GOLDEN_NOW_UTC,
  GOLDEN_SIDECAR_PATH,
  goldenDay,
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

  it("reads the RE-DERIVED capture; the as-shipped one is retained as provenance", () => {
    expect(existsSync(GOLDEN_AS_SHIPPED_PATH)).toBe(true);
    expect(GOLDEN_AS_SHIPPED_PATH).toMatch(/trimmed\.json\.gz$/);
    expect(GOLDEN_SIDECAR_PATH).toMatch(/reparsed\.json\.gz$/);
    expect(existsSync(GOLDEN_SIDECAR_PATH)).toBe(true);
  });

  it("the re-derived capture carries the D1-fixed typed odds", () => {
    // A replay measured against the PRE-D1 typed blocks would be measuring a
    // system that no longer ships, and would hide the whole effect of D1.
    const events = loadGoldenSidecar();
    let dnbBoth = 0;
    let btts = 0;
    let ladder = 0;
    for (const e of events) {
      const o = e.detail?.odds;
      if (o?.dnb?.home != null && o?.dnb?.away != null) dnbBoth += 1;
      if (o?.btts?.yes != null && o?.btts?.no != null) btts += 1;
      if (o?.ahLadder && Object.keys(o.ahLadder).length > 0) ladder += 1;
    }
    expect(dnbBoth).toBe(224);
    expect(btts).toBe(185);
    expect(ladder).toBe(219);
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

describe("golden-day registry", () => {
  it("registers the three golden days; 10-02 keeps the legacy constants", () => {
    expect(Object.keys(GOLDEN_DAYS).sort()).toEqual(["2026-10-02", "2026-10-03", "2026-10-04"]);
    expect(goldenDay().sidecarPath).toBe(GOLDEN_SIDECAR_PATH);
    expect(goldenDay("2026-10-02").nowUtc).toBe(GOLDEN_NOW_UTC);
    expect(() => goldenDay("1999-01-01")).toThrow(/unknown golden day/);
  });

  it.each([
    "2026-10-03",
    "2026-10-04",
  ])("%s loads, matches its date and clock is after scrape", (date) => {
    const day = goldenDay(date);
    expect(existsSync(day.sidecarPath)).toBe(true);
    const events = loadGoldenSidecar(day.sidecarPath);
    expect(events.length).toBeGreaterThan(300);
    expect(buildGoldenIndex(day.sidecarPath, date).date).toBe(date);
    expect(Number.isNaN(Date.parse(day.nowUtc))).toBe(false);
    expect(day.nowUtc.startsWith(date)).toBe(true);
  });
});
