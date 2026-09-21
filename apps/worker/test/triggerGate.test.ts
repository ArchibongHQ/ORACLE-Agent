import { describe, expect, it } from "vitest";
import { TriggerGate } from "../src/triggerGate.js";

describe("TriggerGate", () => {
  it("blocks before the slot floor, within the repeat window, and during crash cooldown", () => {
    const gate = new TriggerGate({ slotMinutes: 9 * 60 + 30, repeatMs: 6 * 60 * 60 * 1000 });
    // Slot floor / repeat cap depend on wall-clock WAT time; with a fresh gate
    // the only deterministic rejections are crash-cooldown and post-fire repeat.
    expect(gate.shouldFire(1_000_000, 2_000_000)).toBe(false); // in cooldown
    gate.markFired(10_000_000);
    expect(gate.shouldFire(10_000_000 + 1000)).toBe(false); // inside repeat window
  });

  it("markFired + reset round-trip", () => {
    const gate = new TriggerGate({ slotMinutes: 0, repeatMs: 1000 });
    gate.markFired(Date.now());
    expect(gate.shouldFire(Date.now())).toBe(false);
    gate.reset();
    // After reset, only the slot floor can block — slotMinutes=0 never blocks.
    expect(gate.shouldFire(Date.now(), 0)).toBe(true);
  });

  it("rearm clears the repeat window after a fruitless firing (outage-day recovery)", () => {
    // 2026-09-21: a back-online firing during a network outage acquired zero
    // fixtures; without rearm the 6h repeat cap blocked all retries until the
    // network had been back for hours. rearm() must let the next tick retry.
    const gate = new TriggerGate({ slotMinutes: 0, repeatMs: 6 * 60 * 60 * 1000 });
    gate.markFired(Date.now());
    expect(gate.shouldFire(Date.now(), 0)).toBe(false); // inside 6h repeat window
    gate.rearm();
    expect(gate.shouldFire(Date.now(), 0)).toBe(true); // next hourly tick may retry
  });
});
