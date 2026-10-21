import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { countReportedFixtures } from "../src/engineSeam.js";

/** [2026-10-21 V2-STATUS] V2-STATUS reconciles the engine's report count against
 *  the fixtures the engine was HANDED. It used to reconcile against the lake
 *  index, which mid-day still holds the morning's fixtures for matches that have
 *  kicked off: 2026-10-21 re-analysed a healthy 161-fixture card and the gate
 *  withheld it as "fixtureReports (161) ≠ scraped fixtures (189)". These cases
 *  pin the census to the sidecar population, banned ids excluded. */

let root: string;
beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "reportedFixtureCensus-"));
});
afterEach(() => {
  rmSync(root, { recursive: true, force: true });
});

function writeSidecar(name: string, events: unknown): string {
  const p = join(root, name);
  writeFileSync(p, JSON.stringify({ date: "2026-10-21", events }));
  return p;
}

describe("countReportedFixtures", () => {
  it("counts the sidecar's events — the population the engine reports on", () => {
    const p = writeSidecar("sidecar.json", [{ eventId: "1" }, { eventId: "2" }, { eventId: "3" }]);
    expect(countReportedFixtures(p, root)).toBe(3);
  });

  it("excludes owner-banned ids, which Python drops before it writes a report", () => {
    const p = writeSidecar("sidecar.json", [{ eventId: "1" }, { eventId: "2" }, { eventId: "3" }]);
    expect(countReportedFixtures(p, root, ["2"])).toBe(2);
    // A banned id that is not on the card must not shrink the census.
    expect(countReportedFixtures(p, root, ["99"])).toBe(3);
  });

  it("resolves a relative path against root", () => {
    writeSidecar("sidecar.json", [{ eventId: "1" }, { eventId: "2" }]);
    expect(countReportedFixtures("sidecar.json", root)).toBe(2);
  });

  it("fails open to 0 — the harness skips a census it cannot read", () => {
    expect(countReportedFixtures(join(root, "missing.json"), root)).toBe(0);
    const bad = join(root, "bad.json");
    writeFileSync(bad, "{not json");
    expect(countReportedFixtures(bad, root)).toBe(0);
    const noEvents = join(root, "no-events.json");
    writeFileSync(noEvents, JSON.stringify({ date: "2026-10-21" }));
    expect(countReportedFixtures(noEvents, root)).toBe(0);
  });
});
