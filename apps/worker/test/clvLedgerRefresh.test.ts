/**
 * [2026-09-20 CLV revival — A1/A2] Worker-side tests: the persisted-slate pick
 * reader + the refresh helper. The 27-day matched=0 streak was caused by the
 * ledger being written once, at report time (before any T-30m window opened),
 * from an in-memory slate; these pin the artifact-driven path instead.
 */
import { existsSync, mkdtempSync, readFileSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  readTodayClvPicks,
  refreshClvLedgerFromArtifacts,
  refreshClvLedgerIfBoardChanged,
  top39JsonPath,
} from "../src/oracleBetCandidates.js";

const TODAY = "2026-09-20";

function slateFixture(dir: string, rows: unknown[]): string {
  writeFileSync(
    top39JsonPath(TODAY, dir),
    JSON.stringify({ selectedTop39: rows }, null, 2),
    "utf8"
  );
  return dir;
}

describe("readTodayClvPicks", () => {
  it("reads normalized selectedTop39 rows (odds mirror of bookOdds) into ClvPickInput", () => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-clv-"));
    slateFixture(dir, [
      {
        home: "Broendby IF",
        away: "Copenhagen",
        kickoffUtc: "2026-09-20T12:00:00Z",
        kickoff: "2026-09-20T12:00:00Z",
        market: "Over 1.5 Goals",
        bookOdds: 1.19,
        odds: 1.19,
      },
      {
        home: "H",
        away: "A",
        kickoffUtc: "2026-09-20T12:30:00Z",
        kickoff: "2026-09-20T12:30:00Z",
        market: "Home Over 0.5",
        odds: 1.25,
      },
    ]);
    const picks = readTodayClvPicks(TODAY, dir);
    expect(picks).toHaveLength(2);
    expect(picks[0]).toMatchObject({
      home: "Broendby IF",
      away: "Copenhagen",
      market: "Over 1.5 Goals",
      bookOdds: 1.19,
    });
    expect(picks[1]?.bookOdds).toBe(1.25);
  });

  it("drops malformed rows and returns [] for a missing artifact (never throws)", () => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-clv-"));
    expect(readTodayClvPicks(TODAY, dir)).toEqual([]);
    slateFixture(dir, [
      { home: "H", away: "A", kickoffUtc: "2026-09-20T12:00:00Z", market: "Over 1.5" },
      { home: "", away: "A", kickoffUtc: "2026-09-20T12:00:00Z", market: "Over 1.5", odds: 2 },
    ]);
    expect(readTodayClvPicks(TODAY, dir)).toEqual([]);
  });
});

describe("refreshClvLedgerFromArtifacts", () => {
  it("rebuilds the ledger from the artifact + snapshot store and writes it next to the slate", async () => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-clv-"));
    const storeDir = mkdtempSync(join(tmpdir(), "oracle-clv-store-"));
    slateFixture(dir, [
      {
        home: "Feyenoord",
        away: "FC Utrecht",
        kickoffUtc: "2026-09-20T10:15:00Z",
        // NOTE: closingOddsFor resolves ONLY the 0.5 team-total ladder
        // (snapshot fields tt_home_05/tt_away_05) — "Home Over 1.5" is
        // intentionally unresolvable (unresolvable_market), so the fixture
        // uses the resolvable 0.5 label.
        market: "Home Over 0.5",
        odds: 1.1,
      },
    ]);
    // Closing snapshot for the SAME fixture under the pair-key grammar the
    // ledger's byPair join expects ("Home|Away" fixtureId + kickoff date).
    writeFileSync(
      join(storeDir, "oracle_v2026_closing_odds.json"),
      JSON.stringify([
        {
          fixtureId: "FC Utrecht|Feyenoord",
          eventId: "sr:match:1",
          kickoff: "2026-09-20T10:15:00Z",
          snapshotAt: "2026-09-20T09:45:00Z",
          odds: {
            ou15: { over: 1.1, under: 6.0 },
            tt_home_05: { over: 1.1, under: 5.4 },
          },
        },
      ]),
      "utf8"
    );
    const ledger = (await refreshClvLedgerFromArtifacts(TODAY, {
      tmpDir: dir,
      storeDir,
    })) as { matchedCount: number; meanClvPct: number } | null;
    expect(ledger).not.toBeNull();
    expect(ledger?.matchedCount).toBe(1);
    // Taken 1.1 vs close 1.1 → CLV exactly 0 (the point of the test is the
    // JOIN (pair grammar), not the CLV arithmetic — pinned in clvLedger.test).
    expect(ledger?.meanClvPct).toBeCloseTo((1.1 / 1.1 - 1) * 100, 2);
    const written = join(dir, `clv_ledger_${TODAY}.json`);
    expect(existsSync(written)).toBe(true);
  });

  it("returns null (no write, no throw) when the slate artifact is absent", async () => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-clv-"));
    const storeDir = mkdtempSync(join(tmpdir(), "oracle-clv-store-"));
    const ledger = await refreshClvLedgerFromArtifacts(TODAY, { tmpDir: dir, storeDir });
    expect(ledger).toBeNull();
    expect(existsSync(join(dir, `clv_ledger_${TODAY}.json`))).toBe(false);
  });
});

/**
 * [2026-10-21] The ledger's `picks` denominator must follow the board that was
 * DELIVERED. A re-price re-render rewrites `top39_final_<date>.json` without a
 * closing-odds snapshot, so the snapshot-triggered refresh never fired and the
 * ledger (plus the F1 coverage clock) kept the 10:00 board's 6 picks on a 5-pick
 * delivered board.
 */
describe("refreshClvLedgerIfBoardChanged", () => {
  const row = (home: string, market: string, odds: number) => ({
    home,
    away: "Away",
    kickoffUtc: "2026-09-20T12:00:00Z",
    market,
    bookOdds: odds,
  });

  it("rebuilds the ledger when a re-price rewrote the board after it", async () => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-clv-"));
    const storeDir = mkdtempSync(join(tmpdir(), "oracle-clv-store-"));
    slateFixture(dir, [row("A", "Over 1.5", 1.2), row("B", "Over 2.5", 1.9)]);
    const ledgerPath = join(dir, `clv_ledger_${TODAY}.json`);
    writeFileSync(
      ledgerPath,
      JSON.stringify({ entries: [], matchedCount: 0, meanClvPct: null }),
      "utf8"
    );
    const old = new Date(Date.now() - 60_000);
    utimesSync(ledgerPath, old, old); // ledger predates the board
    const ledger = (await refreshClvLedgerIfBoardChanged(TODAY, { tmpDir: dir, storeDir })) as {
      entries: unknown[];
    } | null;
    expect(ledger).not.toBeNull();
    expect(ledger?.entries).toHaveLength(2);
    const written = JSON.parse(readFileSync(ledgerPath, "utf8")) as { entries: unknown[] };
    expect(written.entries).toHaveLength(2);
  });

  it("does nothing when the ledger is already newer than the board", async () => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-clv-"));
    const storeDir = mkdtempSync(join(tmpdir(), "oracle-clv-store-"));
    slateFixture(dir, [row("A", "Over 1.5", 1.2)]);
    const boardPath = top39JsonPath(TODAY, dir);
    const old = new Date(Date.now() - 60_000);
    utimesSync(boardPath, old, old); // board predates the ledger
    const ledgerPath = join(dir, `clv_ledger_${TODAY}.json`);
    const sentinel = JSON.stringify({
      entries: [{ home: "kept" }],
      matchedCount: 1,
      meanClvPct: 1.5,
    });
    writeFileSync(ledgerPath, sentinel, "utf8");
    const ledger = await refreshClvLedgerIfBoardChanged(TODAY, { tmpDir: dir, storeDir });
    expect(ledger).toBeNull();
    expect(readFileSync(ledgerPath, "utf8")).toBe(sentinel);
  });

  it("is a fail-open no-op when there is no board artifact yet", async () => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-clv-"));
    const ledger = await refreshClvLedgerIfBoardChanged(TODAY, { tmpDir: dir });
    expect(ledger).toBeNull();
    expect(existsSync(join(dir, `clv_ledger_${TODAY}.json`))).toBe(false);
  });
});
