/** Daily heartbeat decision (owner rulings 2026-10-21, slots moved 2026-10-22).
 *  Pure: no files, no clock.
 *
 *  The cron-slot assertions that used to live here moved to
 *  dailySchedule.test.ts, where the whole daily schedule is parsed from
 *  index.ts in one place (chain, fallback, heartbeat slots and the slot floor). */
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

  // [2026-11-03 zero-fixture outage] An EMPTY lake only means "nothing to
  // deliver" when the scrape actually looked. On 2026-11-03 06:12 WAT every
  // source was unreachable, the run wrote an empty partition, and this verdict
  // said "night run confirmed" at 09:00 — so nothing re-ran and no card shipped
  // until a manual one-shot at 09:07. A retryable failure must not confirm.
  it("re-runs when the empty lake came from a scrape that could not reach the source", () => {
    const v = dailyHeartbeatVerdict({
      ...base,
      lakePopulated: false,
      acquisitionStatus: "unreachable",
      batchOk: false,
      reportDeliveredDate: undefined,
      reportPlaceholderDate: "2026-10-21",
      reportPlaceholderReason: "scrape-unreachable",
    });
    expect(v.confirmed).toBe(false);
    expect(v.reason).toContain("never analysed");
    expect(v.line).toContain("report=MISSING");
    expect(v.warnings.join(" ")).toContain("could not reach SportyBet");
  });

  it("still confirms a genuinely empty day (scrape looked, 0 fixtures)", () => {
    const v = dailyHeartbeatVerdict({
      ...base,
      lakePopulated: false,
      acquisitionStatus: "empty",
      batchOk: false,
      reportDeliveredDate: undefined,
      reportPlaceholderDate: "2026-10-21",
      reportPlaceholderReason: "no-fixtures",
    });
    expect(v.confirmed).toBe(true);
    expect(v.line).toContain("withheld (no-fixtures)");
  });

  it("keeps the pre-2026-11-03 reading when no acquisition verdict is supplied", () => {
    const v = dailyHeartbeatVerdict({
      ...base,
      lakePopulated: false,
      batchOk: false,
      reportDeliveredDate: undefined,
    });
    expect(v.confirmed).toBe(true);
  });

  // [review catch, 2026-11-03] `unknown` must not read as proof either: a
  // scrape that died before writing a sidecar leaves exactly that, and the
  // recovery net (shouldRecoverLake) already re-fires on it. Treating it as
  // "fine" here was the two nets disagreeing about the same input.
  it("does not confirm an empty lake when the sidecar proves nothing (unknown)", () => {
    const v = dailyHeartbeatVerdict({
      ...base,
      lakePopulated: false,
      acquisitionStatus: "unknown",
      batchOk: false,
      reportDeliveredDate: undefined,
    });
    expect(v.confirmed).toBe(false);
    expect(v.warnings.join(" ")).toContain("no acquisition verdict");
  });

  it("does not settle an empty lake on a sidecar that claims fixtures (contradiction)", () => {
    const v = dailyHeartbeatVerdict({
      ...base,
      lakePopulated: false,
      acquisitionStatus: "ok",
      batchOk: false,
      reportDeliveredDate: undefined,
    });
    expect(v.confirmed).toBe(false);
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

  // [2026-10-23] The gap-fill is on the line and in warnings, and still never
  // escalates: on 2026-10-23 the checkpoint said "confirmed" for a night whose
  // gap-fill had never run (injuries/referee 14/347). Re-running after delivery
  // would ship a second card, so the fix is visibility here plus
  // planChainPreamble doing the work before the scrape.
  it("reports a gap-fill that never ran without re-running a delivered card", () => {
    const v = dailyHeartbeatVerdict({ ...base, gapFillOk: false, gapFillPartial: false });
    expect(v.confirmed).toBe(true);
    expect(v.line).toContain("gapfill=MISSING");
    expect(v.warnings.join(" ")).toContain("did not run today");
  });

  it("separates a PARTIAL gap-fill from a missing one", () => {
    const v = dailyHeartbeatVerdict({ ...base, gapFillOk: false, gapFillPartial: true });
    expect(v.line).toContain("gapfill=partial");
    expect(v.warnings.join(" ")).toContain("PARTIAL");
  });

  it("prints gapfill=ok and no warnings on a complete night", () => {
    const v = dailyHeartbeatVerdict({ ...base, gapFillOk: true, gapFillPartial: false });
    expect(v.line).toContain("gapfill=ok");
    expect(v.warnings).toEqual([]);
  });

  it("stays quiet about the gap-fill when the caller does not measure it", () => {
    const v = dailyHeartbeatVerdict(base);
    expect(v.line).not.toContain("gapfill=");
    expect(v.warnings.join(" ")).not.toContain("gap-fill");
  });
});

// [2026-10-22] The cron-slot assertions that used to sit here (00:05 chain,
// 00:10 fallback, 09:00/09:30 heartbeats) moved to dailySchedule.test.ts, which
// parses every daily cron literal out of index.ts and asserts the whole set at
// once — chain 06:00, fallback 06:10, heartbeats 09:00 + 11:00, and a slot floor
// that cannot let a back-online acquire fire before the chain.
