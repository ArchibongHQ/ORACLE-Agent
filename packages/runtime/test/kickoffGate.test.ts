import { describe, expect, it } from "vitest";
import {
  KICKOFF_BETTABLE_BUFFER_MIN,
  kickoffGateCensus,
  stampKickoffGateRow,
} from "../src/kickoffGate.js";

const NOW = new Date("2026-09-28T08:55:00.000Z");

describe("kickoffGate — EP2-7", () => {
  it("stamps bettable-by = kickoff − 45 min and still-to-play from the pipeline clock", () => {
    const s = stampKickoffGateRow("2026-09-28T10:00:00.000Z", NOW);
    expect(s.bettableByUtc).toBe("2026-09-28T09:15:00.000Z");
    expect(s.stillToPlay).toBe(true);
    expect(KICKOFF_BETTABLE_BUFFER_MIN).toBe(45);
  });

  it("a fixture past the pipeline clock is dead (still-to-play false)", () => {
    const s = stampKickoffGateRow("2026-09-28T08:00:00.000Z", NOW);
    expect(s.stillToPlay).toBe(false);
    // The deadline is still stamped (audit trail), just in the past.
    expect(s.bettableByUtc).toBe("2026-09-28T07:15:00.000Z");
  });

  it("the 45-minute boundary is exact: kickoff == now is dead, kickoff 1s later lives", () => {
    expect(stampKickoffGateRow("2026-09-28T08:55:00.000Z", NOW).stillToPlay).toBe(false);
    expect(stampKickoffGateRow("2026-09-28T08:55:01.000Z", NOW).stillToPlay).toBe(true);
  });

  it("missing/unparseable kickoff renders stated nulls, never a guessed deadline", () => {
    expect(stampKickoffGateRow(null, NOW)).toEqual({ bettableByUtc: null, stillToPlay: null });
    expect(stampKickoffGateRow("", NOW)).toEqual({ bettableByUtc: null, stillToPlay: null });
    expect(stampKickoffGateRow("not-a-date", NOW)).toEqual({
      bettableByUtc: null,
      stillToPlay: null,
    });
  });

  it("census counts the still-to-play split and the skipped-started fixtures", () => {
    const c = kickoffGateCensus(
      [{ stillToPlay: true }, { stillToPlay: false }, { stillToPlay: null }],
      ["ANALYZED", "SKIPPED_STARTED", "SKIPPED_STARTED", "GATE_VETOED"],
      NOW
    );
    expect(c).toEqual({
      nowUtc: "2026-09-28T08:55:00.000Z",
      bufferMin: 45,
      boarded: 3,
      stillToPlay: 1,
      skippedStarted: 2,
    });
  });
});
