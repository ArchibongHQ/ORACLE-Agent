/** Gap-manifest provenance (2026-10-23).
 *
 *  The bug these tests pin, verbatim from disk: the engine board for 2026-10-23
 *  carried a 285-entry `gapManifest`, while the worker heartbeat for the same
 *  day said `{fixturesWithGaps: 0, tally: {}}` — because the manifest was read
 *  from a FAILURE slate that was written before the engine produced anything. */
import { describe, expect, it } from "vitest";
import { engineSlatePath, gapManifestFromSlate, persistGapManifest } from "../src/gapManifest.js";

const realBoard = {
  schemaVersion: "oracle-bet-slate/1",
  engine: "python",
  date: "2026-10-23",
  noBet: false,
  gapManifest: [
    { key: "sr:match:1", fixture: "A v B", missing: ["newsIntel"] },
    { key: "sr:match:2", fixture: "C v D", missing: ["newsIntel", "h2h"] },
    { key: "sr:match:3", fixture: "E v F", missing: [] },
  ],
};

describe("gapManifestFromSlate", () => {
  it("counts and tallies the real board's gaps", () => {
    const m = gapManifestFromSlate(realBoard, "2026-10-23", "report-pipeline");
    expect(m).not.toBeNull();
    expect(m?.fixturesWithGaps).toBe(2); // the all-complete fixture is not a gap
    expect(m?.tally).toEqual({ newsIntel: 2, h2h: 1 });
    expect(m?.source).toBe("report-pipeline");
    expect(m?.gaps.map((g) => g.key)).toEqual(["sr:match:1", "sr:match:2"]);
  });

  it("refuses the engine-failure card (engineFailure marker)", () => {
    const failure = { ...realBoard, gapManifest: undefined, engineFailure: { cause: "contract" } };
    expect(gapManifestFromSlate(failure, "2026-10-23", "display-slate")).toBeNull();
  });

  it("refuses the engine-failure card (ENGINE_FAILURE noBetCause)", () => {
    const failure = {
      ...realBoard,
      gapManifest: undefined,
      noBet: true,
      noBetCause: "ENGINE_FAILURE schema: no readable board",
    };
    expect(gapManifestFromSlate(failure, "2026-10-23", "display-slate")).toBeNull();
  });

  it("refuses a slate with no gapManifest key at all", () => {
    expect(gapManifestFromSlate({ date: "2026-10-23" }, "2026-10-23", "x")).toBeNull();
    expect(gapManifestFromSlate(null, "2026-10-23", "x")).toBeNull();
    expect(gapManifestFromSlate([], "2026-10-23", "x")).toBeNull();
  });

  it("keeps a genuinely complete board as a real zero-gap manifest", () => {
    const m = gapManifestFromSlate({ gapManifest: [] }, "2026-10-23", "report-pipeline");
    expect(m).not.toBeNull();
    expect(m?.fixturesWithGaps).toBe(0);
    expect(m?.tally).toEqual({});
  });

  it("ignores malformed entries rather than throwing", () => {
    const m = gapManifestFromSlate(
      { gapManifest: [null, "x", { missing: ["xg", 7] }, { missing: [] }] },
      "2026-10-23",
      "x"
    );
    expect(m?.fixturesWithGaps).toBe(1);
    expect(m?.tally).toEqual({ xg: 1 });
  });
});

describe("persistGapManifest", () => {
  it("writes nothing when there is no trustworthy board", () => {
    expect(persistGapManifest(null, { reason: "test" })).toBe(false);
  });
});

describe("engineSlatePath", () => {
  it("points at the artifact the engine actually writes", () => {
    expect(engineSlatePath("2026-10-23").replace(/\\/g, "/")).toMatch(
      /\.tmp\/oracle_engine\/slate_2026-10-23\.json$/
    );
  });
});
