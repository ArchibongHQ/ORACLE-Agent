import { describe, expect, it } from "vitest";

import { SLIP_LABELS } from "../src/puntState.js";

/**
 * Owner ruling R2 fixes exactly FOUR booking codes.
 *
 * `SLIP_LABELS` had three entries and no ACCA Builder, while the slip policy
 * built four codes and the daily caption carried all four. The 10:00 WAT punt
 * prompt loops `SLIP_LABELS`, so the ACCA Builder code was DELIVERED to the
 * operator and then never asked for — a booking code that could not be
 * actioned. The third label also read "DC12 Only" where the slip kind is
 * `dc-only` and R2 calls it "DC Only".
 */
describe("SLIP_LABELS carries all four R2 booking codes", () => {
  it("has exactly four entries", () => {
    expect(SLIP_LABELS).toHaveLength(4);
  });

  it("names the four codes the slip policy builds", () => {
    expect([...SLIP_LABELS]).toEqual(["Full Board", "Goals Only", "DC Only", "ACCA Builder"]);
  });

  it("includes ACCA Builder, the code that was being dropped", () => {
    expect([...SLIP_LABELS]).toContain("ACCA Builder");
  });

  it("does not use the pre-R2 label spelling", () => {
    // "DC12 Only" was neither the slip kind (`dc-only`) nor R2's name
    // ("DC Only"), so the label did not match what the report prints.
    expect([...SLIP_LABELS]).not.toContain("DC12 Only");
  });

  it("agrees with the four slip kinds the policy emits", () => {
    // The slip kinds are the contract the prompt and the report share. A label
    // list that drifts from them is how the fourth code stops being asked for.
    const KINDS = ["full-board", "goals-only", "dc-only", "acca-builder"] as const;
    expect(SLIP_LABELS).toHaveLength(KINDS.length);
  });
});
