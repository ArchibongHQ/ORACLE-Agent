/** 09:30 WAT heartbeat decision (owner ruling 2026-10-21). Pure: no files, no clock. */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { dailyHeartbeatVerdict } from "../src/dailyHeartbeat.js";

const base = {
  date: "2026-10-21",
  xgOk: true,
  lakeOk: true,
  lakePopulated: true,
  batchOk: true,
  reportDeliveredDate: "2026-10-21",
};

describe("dailyHeartbeatVerdict", () => {
  it("confirms a night that scraped, analysed and delivered", () => {
    const v = dailyHeartbeatVerdict(base);
    expect(v.confirmed).toBe(true);
    expect(v.line).toContain("scrape=ok");
    expect(v.line).toContain("report=ok");
  });

  it("re-runs when the machine was off across midnight (no partition)", () => {
    const v = dailyHeartbeatVerdict({
      ...base,
      lakeOk: false,
      lakePopulated: false,
      batchOk: false,
      reportDeliveredDate: undefined,
    });
    expect(v.confirmed).toBe(false);
    expect(v.reason).toContain("no fixtures partition");
    expect(v.line).toContain("scrape=MISSING");
  });

  it("re-runs when the scrape landed but the analysis never ran", () => {
    const v = dailyHeartbeatVerdict({ ...base, batchOk: false, reportDeliveredDate: undefined });
    expect(v.confirmed).toBe(false);
    expect(v.reason).toContain("never analysed");
  });

  it("re-runs when the analysis ran but the report never delivered", () => {
    const v = dailyHeartbeatVerdict({ ...base, reportDeliveredDate: undefined });
    expect(v.confirmed).toBe(false);
    expect(v.reason).toContain("never delivered");
    expect(v.line).toContain("report=MISSING");
  });

  it("accepts a legitimately empty slate (fresh partition, no fixtures)", () => {
    const v = dailyHeartbeatVerdict({
      ...base,
      lakePopulated: false,
      batchOk: false,
      reportDeliveredDate: undefined,
      reportPlaceholderDate: "2026-10-21",
      reportPlaceholderReason: "no-fixtures",
    });
    expect(v.confirmed).toBe(true);
    expect(v.line).toContain("withheld (no-fixtures)");
  });

  it("does not re-run a delivered card just because yesterday's stamp is stale", () => {
    const v = dailyHeartbeatVerdict({ ...base, reportDeliveredDate: "2026-10-20" });
    expect(v.confirmed).toBe(false); // today's card is what matters
    const v2 = dailyHeartbeatVerdict({ ...base, batchOk: false }); // manual re-render wins
    expect(v2.confirmed).toBe(true);
  });

  it("treats a stale xG prior as advisory, never as a miss", () => {
    const v = dailyHeartbeatVerdict({ ...base, xgOk: false });
    expect(v.confirmed).toBe(true);
    expect(v.line).toContain("xg=MISSING");
  });
});

describe("daily chain schedule (owner ruling 2026-10-21 #2)", () => {
  const index = readFileSync(
    join(dirname(fileURLToPath(import.meta.url)), "..", "src", "index.ts"),
    "utf8"
  );

  it("starts the chain at 00:05 WAT, not at midnight", () => {
    expect(index).toContain('cron.schedule("5 0 * * *", () => logJob("daily-run@00:05-WAT"');
    expect(index).not.toContain('cron.schedule("0 0 * * *"');
  });

  it("keeps the batch fallback one slot BEHIND the chain, so ordering stays structural", () => {
    expect(index).toContain('"10 0 * * *"');
    expect(index).toContain("unified-batch@00:10-WAT");
    // the acquire slot floor is the 00:05 minute itself
    expect(index).toMatch(/const ACQUIRE_SLOT_MINUTES = 5;/);
  });

  it("fires the heartbeat twice — 09:00 and 09:30 WAT", () => {
    expect(index).toContain('cron.schedule("0 9 * * *", () => logJob("daily-heartbeat@09:00-WAT"');
    expect(index).toContain('cron.schedule("30 9 * * *", () => logJob("daily-heartbeat@09:30-WAT"');
  });
});
