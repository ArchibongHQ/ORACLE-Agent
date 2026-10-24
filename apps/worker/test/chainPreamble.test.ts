/** Chain-preamble reachability (2026-10-23).
 *
 *  The defect this pins: `runStatsGapFill` / `runLiveXgRefresh` had exactly one
 *  caller (runDailyChain, `0 6 * * *` WAT), so a daemon that started after 06:00
 *  skipped both for the whole day while every downstream output still reported
 *  "confirmed". The rules below are the fix, expressed as a pure decision so a
 *  future refactor cannot quietly drop one of them. */
import { describe, expect, it, vi } from "vitest";
import {
  DEFAULT_PREAMBLE_BUDGET_MS,
  planChainPreamble,
  runChainPreambleCatchUp,
  type PreambleState,
} from "../src/chainPreamble.js";

const base: PreambleState = {
  gapFillFresh: false,
  xgFresh: false,
  minutesSinceMidnight: 420, // 07:00 WAT, past the 06:00 slot
  slotMinutes: 360,
  reportDeliveredToday: false,
  noFixturesToday: false,
  chainInFlight: false,
};

describe("planChainPreamble", () => {
  it("runs both missing steps after the slot, before the card ships", () => {
    const p = planChainPreamble(base);
    expect(p.runGapFill).toBe(true);
    expect(p.runXg).toBe(true);
    expect(p.reason).toContain("stats gap-fill");
    expect(p.reason).toContain("live-xG");
  });

  it("runs only the step that is actually missing", () => {
    expect(planChainPreamble({ ...base, xgFresh: true })).toMatchObject({
      runGapFill: true,
      runXg: false,
    });
    expect(planChainPreamble({ ...base, gapFillFresh: true })).toMatchObject({
      runGapFill: false,
      runXg: true,
    });
  });

  it("does nothing when both are fresh (the ordinary morning)", () => {
    const p = planChainPreamble({ ...base, gapFillFresh: true, xgFresh: true });
    expect(p.runGapFill).toBe(false);
    expect(p.runXg).toBe(false);
  });

  it("never fires before the chain slot — 'missing' at 02:00 is 'not due yet'", () => {
    const p = planChainPreamble({ ...base, minutesSinceMidnight: 120 });
    expect(p.runGapFill).toBe(false);
    expect(p.runXg).toBe(false);
    expect(p.reason).toContain("pre-slot");
  });

  it("never races the chain, which runs both steps itself", () => {
    const p = planChainPreamble({ ...base, chainInFlight: true });
    expect(p.runGapFill).toBe(false);
    expect(p.runXg).toBe(false);
    expect(p.reason).toContain("chain in flight");
  });

  it("does not enrich a card that already shipped", () => {
    const p = planChainPreamble({ ...base, reportDeliveredToday: true });
    expect(p.runGapFill).toBe(false);
    expect(p.runXg).toBe(false);
    expect(p.reason).toContain("already delivered");
  });

  it("does not enrich a day with no fixtures", () => {
    const p = planChainPreamble({ ...base, noFixturesToday: true });
    expect(p.runGapFill).toBe(false);
    expect(p.runXg).toBe(false);
    expect(p.reason).toContain("no-fixtures");
  });
});

describe("runChainPreambleCatchUp", () => {
  it("runs the planned steps in order and logs completion", async () => {
    const order: string[] = [];
    const log = vi.fn();
    const out = await runChainPreambleCatchUp(base, {
      runGapFill: async () => void order.push("gapfill"),
      runXg: async () => void order.push("xg"),
      log,
    });
    expect(order).toEqual(["gapfill", "xg"]);
    expect(out.ran).toBe(true);
    expect(out.timedOut).toBe(false);
    expect(log.mock.calls.join("\n")).toContain("[chain-preamble]");
  });

  it("does not call either step when the plan says skip", async () => {
    const runGapFill = vi.fn(async () => {});
    const runXg = vi.fn(async () => {});
    const out = await runChainPreambleCatchUp(
      { ...base, reportDeliveredToday: true },
      { runGapFill, runXg }
    );
    expect(out.ran).toBe(false);
    expect(runGapFill).not.toHaveBeenCalled();
    expect(runXg).not.toHaveBeenCalled();
  });

  it("returns after the budget while the work continues in the background", async () => {
    let release: () => void = () => {};
    const err = vi.fn();
    const out = await runChainPreambleCatchUp(base, {
      // Never settles until the test releases it — the exact shape of a hung
      // browser pass.
      runGapFill: () => new Promise<void>((resolve) => (release = resolve)),
      runXg: async () => {},
      budgetMs: 20,
      err,
    });
    expect(out.timedOut).toBe(true);
    expect(err.mock.calls.join("\n")).toContain("still running after");
    release();
  });

  it("never throws when a step rejects", async () => {
    const err = vi.fn();
    const out = await runChainPreambleCatchUp(
      { ...base, xgFresh: true },
      {
        runGapFill: async () => {
          throw new Error("python missing");
        },
        runXg: async () => {},
        err,
      }
    );
    expect(out.ran).toBe(true);
    expect(err.mock.calls.join("\n")).toContain("threw");
  });

  it("uses a 10-minute default budget", () => {
    expect(DEFAULT_PREAMBLE_BUDGET_MS).toBe(600_000);
  });
});
