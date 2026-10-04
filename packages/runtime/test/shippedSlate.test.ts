// [2026-10-04] A caller that DESCRIBES the board must read the board that
// shipped — not re-run the engine and hope it agrees. `loadShippedSlate` is the
// reader; these pin its contract: the artifact wins when present, the reason
// always says which board the caller got, and nothing here ever throws, because
// a display helper must degrade to the existing live run rather than fail the
// delivery around it.

import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  adaptShippedRows,
  formatShippedBankers,
  loadShippedSlate,
  shippedRowToBet,
  shippedSlatePath,
} from "../src/shippedSlate.js";

function root(): string {
  return mkdtempSync(join(tmpdir(), "shipped-slate-"));
}

function writeArtifact(dir: string, date: string, body: unknown): string {
  mkdirSync(join(dir, ".tmp"), { recursive: true });
  const p = shippedSlatePath(dir, date);
  writeFileSync(p, typeof body === "string" ? body : JSON.stringify(body), "utf8");
  return p;
}

const BOARD = {
  date: "2026-10-04",
  generatedAt: "2026-10-04T08:00:00.000Z",
  engine: "python",
  selectedTop39: [
    { home: "A", away: "B", market: "over15", bookOdds: 1.25, ev: 0.05 },
    { home: "C", away: "D", market: "dnb_away", bookOdds: 1.9, ev: 0.03 },
  ],
  gapManifest: [{ fixture: "A v B", missing: ["xg"] }],
};

describe("loadShippedSlate", () => {
  it("reads the decided board, verbatim, with its provenance", () => {
    const dir = root();
    writeArtifact(dir, "2026-10-04", BOARD);
    const s = loadShippedSlate(dir, "2026-10-04");
    expect(s.source).toBe("artifact");
    expect(s.rows).toHaveLength(2);
    expect(s.rows[0]).toMatchObject({ home: "A", market: "over15" });
    expect(s.decidedBy).toBe("python");
    expect(s.generatedAt).toBe("2026-10-04T08:00:00.000Z");
    expect(s.gapManifest).toHaveLength(1);
  });

  it("reads the engine name from engineMeta when `engine` is absent", () => {
    const dir = root();
    writeArtifact(dir, "2026-10-04", {
      ...BOARD,
      engine: undefined,
      engineMeta: { engine: "ts" },
    });
    expect(loadShippedSlate(dir, "2026-10-04").decidedBy).toBe("ts");
  });

  it("an empty board is still the decided board, not a missing one", () => {
    // A NO-BET day (owner ruling R1: 0 allowed) writes an empty selectedTop39.
    // That is a decision with a reason, and a display caller must show it —
    // not silently re-run the engine and show a different board.
    const dir = root();
    writeArtifact(dir, "2026-10-04", { ...BOARD, selectedTop39: [] });
    const s = loadShippedSlate(dir, "2026-10-04");
    expect(s.source).toBe("artifact");
    expect(s.rows).toEqual([]);
  });

  it("a missing artifact degrades to live-ts with the reason", () => {
    const s = loadShippedSlate(root(), "2026-10-04");
    expect(s.source).toBe("live-ts");
    expect(s.rows).toEqual([]);
    expect(s.reason).toContain("no artifact");
  });

  it("a corrupt artifact degrades instead of throwing", () => {
    const dir = root();
    writeArtifact(dir, "2026-10-04", "{not json");
    const s = loadShippedSlate(dir, "2026-10-04");
    expect(s.source).toBe("live-ts");
    expect(s.reason).toContain("not valid JSON");
  });

  it("a misshapen artifact degrades instead of throwing", () => {
    const dir = root();
    writeArtifact(dir, "2026-10-04", { somethingElse: [1, 2] });
    const s = loadShippedSlate(dir, "2026-10-04");
    expect(s.source).toBe("live-ts");
    expect(s.reason).toContain("no selectedTop39");
  });

  it.each([
    ["null", "null"],
    ["a number", "42"],
    ["a string", '"board"'],
    ["an array", "[1, 2]"],
  ])("valid JSON that is %s degrades instead of throwing", (_label, body) => {
    // `JSON.parse("null")` is valid JSON; reading `.selectedTop39` off it threw
    // a TypeError straight through the "never throws" contract.
    const dir = root();
    writeArtifact(dir, "2026-10-04", body);
    const s = loadShippedSlate(dir, "2026-10-04");
    expect(s.source).toBe("live-ts");
    expect(s.rows).toEqual([]);
    expect(s.reason).toContain("not a JSON object");
  });

  it("a missing gapManifest defaults to empty, not undefined", () => {
    const dir = root();
    const { gapManifest: _drop, ...rest } = BOARD;
    writeArtifact(dir, "2026-10-04", rest);
    expect(loadShippedSlate(dir, "2026-10-04").gapManifest).toEqual([]);
  });

  it("the path convention matches the pipeline's write", () => {
    expect(shippedSlatePath("/repo", "2026-10-04")).toBe(
      join("/repo", ".tmp", "top39_final_2026-10-04.json")
    );
  });
});

describe("shippedRowToBet", () => {
  // The artifact's rows carry the pipeline's key names, which differ between
  // the TS path (bookOdds/ev/bookProb) and the Python path (bookOdds/evShip/
  // marketFair). The caption helpers take a strict BetCandidate, so the adapter
  // maps both spellings and DROPS a row it cannot describe honestly.
  const TS_ROW = {
    home: "A",
    away: "B",
    league: "L1",
    kickoffUtc: "2026-10-04T15:00:00Z",
    market: "Over 1.5",
    bookOdds: 1.4,
    modelProb: 0.8,
    bookProb: 0.7,
    ev: 0.12,
    edge: 0.1,
    flagCount: 5,
    flags: ["over15"],
    dqs: 80,
    consensus: 6,
    rationale: "why",
  };

  it("maps a TS-path row verbatim", () => {
    expect(shippedRowToBet(TS_ROW)).toEqual({
      home: "A",
      away: "B",
      league: "L1",
      kickoffUtc: "2026-10-04T15:00:00Z",
      market: "Over 1.5",
      bookOdds: 1.4,
      modelProb: 0.8,
      marketProb: 0.7,
      ev: 0.12,
      edge: 0.1,
      flagCount: 5,
      flags: ["over15"],
      dqs: 80,
      consensus: 6,
      reason: "why",
    });
  });

  it("maps a Python-path row (odds alias, evShip, no flags/consensus)", () => {
    const b = shippedRowToBet({
      home: "C",
      away: "D",
      league: "L2",
      market: "DNB Away",
      odds: 2.0,
      evShip: 0.05,
      modelProb: 0.55,
      track: "banker",
    });
    expect(b).not.toBeNull();
    expect(b?.bookOdds).toBe(2.0);
    expect(b?.ev).toBe(0.05);
    expect(b?.marketProb).toBeCloseTo(0.5, 10); // 1/odds when no fair is carried
    expect(b?.flags).toEqual([]);
    expect(b?.flagCount).toBe(0);
    expect(b?.consensus).toBe(0);
    expect(b?.dqs).toBe(0);
    expect(b?.kickoffUtc).toBe("");
  });

  it("prefers the de-vigged fair over 1/odds for marketProb", () => {
    const { bookProb: _drop, ...rest } = TS_ROW;
    expect(shippedRowToBet({ ...rest, marketFair: 0.66 })?.marketProb).toBe(0.66);
  });

  it.each([
    "home",
    "away",
    "bookOdds",
    "ev",
    "modelProb",
  ])("drops a row missing %s instead of inventing it", (key) => {
    const row: Record<string, unknown> = { ...TS_ROW };
    delete row[key];
    expect(shippedRowToBet(row)).toBeNull();
  });

  it("drops a row whose odds are not a usable price", () => {
    expect(shippedRowToBet({ ...TS_ROW, bookOdds: 1 })).toBeNull();
    expect(shippedRowToBet({ ...TS_ROW, bookOdds: "1.5" })).toBeNull();
  });
});

// A Python board row as report._slate_row writes it: stakePct in PERCENT of
// bank (banker flat 0.5), cPrime = the evidence tally's supporting count, no
// flags / consensus.
function pyRow(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    home: "H",
    away: "A",
    league: "L",
    kickoffUtc: "2026-10-04T15:00:00Z",
    market: "Over 1.5",
    marketType: "over15",
    bookOdds: 1.4,
    modelProb: 0.8,
    marketFair: 0.7,
    evShip: 0.12,
    ev: 0.12,
    track: "banker",
    stakePct: 0.5,
    cPrime: 6,
    xPrime: 0,
    dqs: 82,
    ...over,
  };
}

describe("Python rows carry their own flag count", () => {
  it("flagCount comes from cPrime when the row has no flags", () => {
    expect(shippedRowToBet(pyRow())?.flagCount).toBe(6);
  });
});

describe("adaptShippedRows", () => {
  it("excludes stake-0 Supported rows from the picks, like the pipeline's money count", () => {
    const a = adaptShippedRows([
      pyRow({ track: "value", stakePct: 1.2 }),
      pyRow({ track: "supported", stakePct: 0 }),
      { ...pyRow(), track: undefined, tier: "supported" },
    ]);
    expect(a.bets).toHaveLength(1);
    expect(a.supported).toBe(2);
  });

  it("counts every dropped row by reason — never a silent drop", () => {
    const a = adaptShippedRows([
      pyRow(),
      pyRow({ home: undefined }),
      pyRow({ bookOdds: undefined }),
      pyRow({ bookOdds: 1 }),
      pyRow({ ev: undefined, evShip: undefined }),
    ]);
    expect(a.bets).toHaveLength(1);
    expect(a.dropped).toEqual({ "no home": 1, "no usable odds": 2, "no ev": 1 });
  });
});

describe("formatShippedBankers (Python board)", () => {
  it("quotes the row's own stake and C', not buildTopBankers' L/X classes", () => {
    const text = formatShippedBankers([
      pyRow({ track: "value", home: "V" }),
      pyRow(),
      pyRow({ track: "supported", home: "S" }),
    ]);
    expect(text).toContain("H v A");
    expect(text).toContain("0.5%");
    expect(text).toContain("6 flags");
    expect(text).not.toMatch(/\[L \d+%\]|X 5%/);
    expect(text).not.toContain("V v A");
    expect(text).not.toContain("S v A");
  });

  it("returns empty when the board has no banker rows", () => {
    expect(formatShippedBankers([pyRow({ track: "value" })])).toBe("");
  });

  it("caps at five, in board order", () => {
    const rows = Array.from({ length: 7 }, (_, i) => pyRow({ home: `H${i}` }));
    const text = formatShippedBankers(rows);
    expect(text.split("\n").filter((l) => /^\d+\./.test(l))).toHaveLength(5);
    expect(text).toContain("1. H0 v A");
    expect(text).not.toContain("H5 v A");
  });

  it("says so when a banker row has no stake, instead of inventing one", () => {
    expect(formatShippedBankers([pyRow({ stakePct: undefined })])).toContain("stake n/a");
  });
});
