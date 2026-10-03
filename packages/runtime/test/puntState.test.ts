import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  markFulfilled,
  markPrompted,
  readPuntState,
  SLIP_LABELS,
  shouldReprompt,
} from "../src/puntState.js";

let root: string;
const DATE = "2026-07-01";

beforeEach(async () => {
  root = await mkdtemp(join(tmpdir(), "oracle-punt-state-"));
});

afterEach(async () => {
  await rm(root, { recursive: true, force: true });
});

describe("puntState", () => {
  it("defaults to four unprompted, unfulfilled slips (full/goals/dc/acca)", () => {
    // [2026-10-03] This asserted THREE slips and the label "DC12 Only". Both
    // encoded the pre-R2 state. Owner ruling R2 fixes exactly FOUR booking codes,
    // and the slip policy builds four while this list had three — so the ACCA
    // Builder code was delivered in the caption and never asked for. Updated to
    // the truth rather than the other way round.
    const state = readPuntState(root, DATE);
    expect(state.slips).toHaveLength(4);
    expect(SLIP_LABELS).toEqual(["Full Board", "Goals Only", "DC Only", "ACCA Builder"]);
    for (const slip of state.slips) {
      expect(slip).toEqual({ promptedAt: null, fulfilled: false });
    }
  });

  it("markPrompted stamps only the targeted slip and is idempotent", () => {
    markPrompted(root, 0, DATE);
    const first = readPuntState(root, DATE).slips[0]!.promptedAt;
    expect(first).not.toBeNull();
    expect(readPuntState(root, DATE).slips[1]!.promptedAt).toBeNull();

    markPrompted(root, 0, DATE); // second call must not overwrite the timestamp
    expect(readPuntState(root, DATE).slips[0]!.promptedAt).toBe(first);
  });

  it("markFulfilled closes slips in order, ignores extra codes once all four are done", () => {
    // [2026-10-03] Extended from three to four slips (R2). The order-based
    // matching is unchanged: a code reply carries no slip identifier, so each
    // reply closes the next pending slip. The fourth case is the one that used
    // to be unreachable — it was the ACCA Builder code with nothing to close it.
    expect(markFulfilled(root, "CODE-A", DATE)).toBe(0);
    let state = readPuntState(root, DATE);
    expect(state.slips[0]).toMatchObject({ fulfilled: true, lastCode: "CODE-A" });
    expect(state.slips[1]!.fulfilled).toBe(false);

    expect(markFulfilled(root, "CODE-B", DATE)).toBe(1);
    state = readPuntState(root, DATE);
    expect(state.slips[1]).toMatchObject({ fulfilled: true, lastCode: "CODE-B" });

    expect(markFulfilled(root, "CODE-C", DATE)).toBe(2);
    state = readPuntState(root, DATE);
    expect(state.slips[2]).toMatchObject({ fulfilled: true, lastCode: "CODE-C" });

    expect(markFulfilled(root, "CODE-D", DATE)).toBe(3);
    state = readPuntState(root, DATE);
    expect(state.slips[3]).toMatchObject({ fulfilled: true, lastCode: "CODE-D" });

    expect(markFulfilled(root, "CODE-E", DATE)).toBeNull(); // all four slips already closed
  });

  it("shouldReprompt is true only for slips not yet fulfilled", () => {
    expect(shouldReprompt(root, 0, DATE)).toBe(true);
    expect(shouldReprompt(root, 1, DATE)).toBe(true);

    markFulfilled(root, "CODE-A", DATE);
    expect(shouldReprompt(root, 0, DATE)).toBe(false);
    expect(shouldReprompt(root, 1, DATE)).toBe(true);
  });

  it("scopes state by date — different dates don't share slips", () => {
    markFulfilled(root, "CODE-A", DATE);
    const otherDate = readPuntState(root, "2026-07-02");
    expect(otherDate.slips.every((s) => !s.fulfilled)).toBe(true);
  });
});
