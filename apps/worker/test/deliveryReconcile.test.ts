/** [2026-10-14 ledger/heartbeat gap] Every ledger delivery record for a date
 *  must have a matching `fixtureReportDelivered` heartbeat stamp (same
 *  date/picks/viable). Live shape that day: the morning board delivery
 *  (09:12Z) stamped both the ledger and the heartbeat (17 picks / 5633
 *  viable), then the afternoon board regeneration (top39_final rewritten
 *  15:06Z, HTML re-sent 15:07Z) wrote a SECOND ledger record via a delivery
 *  path outside sendDailyFixtureReport — no `[fixture-report] start` anywhere
 *  near 15:06-15:08Z in the worker log — which calls the ledger writer
 *  directly and never stamps the heartbeat. The ledger write and the
 *  heartbeat stamp were only ever coupled inside the canonical send path.
 *
 *  The worker cannot own those external senders, so it heals the bookkeeping:
 *  reconcileFixtureDeliveryHeartbeat stamps (or refreshes) the heartbeat from
 *  the ledger + board artifact. These tests pin that invariant through the
 *  reconciler's injected deps (no real ledger/artifact/heartbeat touched),
 *  plus real-filesystem roundtrips for the default artifact reader and the
 *  default ledger reader (LEDGER_ENV override, same isolation precedent as
 *  the notify package's own dedupe suites).
 *
 *  workerContext.js is mocked (import-time .env/config side effects, same as
 *  deliveryGates.test.ts); workerUtils.js is stubbed because every side
 *  effect under test is injected. @oracle/notify is the REAL module minus
 *  the two Telegram senders, so the default ledger reader under test is the
 *  production readLedger/ledgerPath, never a re-implementation. */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

let ROOT_DIR = "";

vi.mock("../src/workerContext.js", () => ({
  config: {},
  env: {},
  MARKET_CATALOG_OVERLAY_PATH: ".tmp/market_catalog_overlay.json",
  PYTHON_BIN: "python",
  get ROOT() {
    return ROOT_DIR;
  },
  STORE_PATH: ".tmp/oracle-store",
}));

vi.mock("../src/workerUtils.js", () => ({
  readFixtureReportState: vi.fn(),
  runPythonScript: vi.fn(),
  watDateString: () => "2026-10-14",
  watYesterdayString: () => "2026-10-13",
  writeHeartbeat: vi.fn(),
}));

vi.mock("@oracle/notify", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@oracle/notify")>();
  return {
    ...actual,
    sendTelegramText: vi.fn(),
    sendTelegramDocument: vi.fn(),
  };
});

vi.mock("@oracle/runtime", () => ({
  // [2026-10-25] FIXTURE_REPORT_LEASE_MS is derived from the engine ceiling.
  ENGINE_PYTHON_TIMEOUT_CEILING_MS: 45 * 60_000,
  buildTopBankers: vi.fn(),
  fetchSharpFairPrice: vi.fn(),
  findSportyBetEventId: vi.fn(),
  formatTopBankers: vi.fn(),
  generateAndWriteFixtureWorkbook: vi.fn(),
  LEAGUE_TO_SPORT: {},
  loadSportyBetIndex: vi.fn(),
  runDisplaySlate: vi.fn(),
  runOracleBetMarketSlate: vi.fn(),
  runTop39Pipeline: vi.fn(),
  SHARP_ODDS_STORAGE_KEY: "sharpOdds",
  sharpOddsRecordId: vi.fn(),
  summarizeTopPicks: vi.fn(),
}));

vi.mock("@oracle/storage", () => ({
  MemoryAdapter: class {},
  STORAGE_KEYS: {},
}));

import { recordDelivery } from "@oracle/notify";
import {
  type ReconcileDeliveryDeps,
  readBoardDeliveryCounts,
  reconcileFixtureDeliveryHeartbeat,
} from "../src/dailyAcquisition.js";

const TODAY = "2026-10-14";
const MORNING_STAMP = "2026-10-14T09:12:09.268Z";
const AFTERNOON_DELIVERY = "2026-10-14T15:07:40.961Z";

/** Deps with a recording `stamp`; every side effect injectable (same pattern
 *  as `isLakeFreshForToday`'s `deps` in workerUtils.ts). */
function makeDeps(over: ReconcileDeliveryDeps = {}): {
  deps: ReconcileDeliveryDeps;
  stamps: Array<Record<string, unknown>>;
} {
  const stamps: Array<Record<string, unknown>> = [];
  return {
    stamps,
    deps: {
      ledgerRecordsForToday: () => [],
      boardCounts: () => null,
      heartbeat: () => ({}),
      stamp: (detail) => {
        stamps.push(detail);
      },
      ...over,
    },
  };
}

describe("reconcileFixtureDeliveryHeartbeat — ledger-implies-heartbeat invariant", () => {
  beforeEach(() => {
    ROOT_DIR = mkdtempSync(join(tmpdir(), "reconcile-"));
    vi.spyOn(process.stdout, "write").mockImplementation(() => true);
    vi.spyOn(process.stderr, "write").mockImplementation(() => true);
  });

  afterEach(() => {
    rmSync(ROOT_DIR, { recursive: true, force: true });
    vi.restoreAllMocks();
    delete process.env.ORACLE_DELIVERY_LEDGER_FILE;
  });

  it("stamps a missing heartbeat from the ledger + artifact counts (same date/picks/viable)", () => {
    const { deps, stamps } = makeDeps({
      ledgerRecordsForToday: () => [
        {
          at: "2026-10-14T09:12:09.258Z",
          byteLength: 644639,
          subject: "oracle-top39-bets-2026-10-14.html",
        },
      ],
      boardCounts: () => ({ picks: 17, viable: 5633, htmlBytes: 644639 }),
      heartbeat: () => ({}),
    });

    expect(reconcileFixtureDeliveryHeartbeat(TODAY, deps)).toBe("stamped-missing");
    expect(stamps).toHaveLength(1);
    expect(stamps[0]).toMatchObject({
      date: TODAY,
      path: "top39-pipeline",
      picks: 17,
      viable: 5633,
      reconciled: true,
    });
  });

  it("refreshes a stale morning stamp after the afternoon re-delivery (2026-10-14 replay)", () => {
    const { deps, stamps } = makeDeps({
      ledgerRecordsForToday: () => [
        {
          at: "2026-10-14T09:12:09.258Z",
          byteLength: 644639,
          subject: "oracle-top39-bets-2026-10-14.html",
        },
        {
          at: AFTERNOON_DELIVERY,
          byteLength: 596447,
          subject: "oracle-top39-bets-2026-10-14.html",
        },
      ],
      boardCounts: () => ({ picks: 15, viable: 3389, htmlBytes: 596447 }),
      heartbeat: () => ({
        deliveredDate: TODAY,
        deliveredAt: MORNING_STAMP,
        deliveredPicks: 17,
        deliveredViable: 5633,
      }),
    });

    expect(reconcileFixtureDeliveryHeartbeat(TODAY, deps)).toBe("refreshed-counts");
    expect(stamps).toHaveLength(1);
    expect(stamps[0]).toMatchObject({
      date: TODAY,
      picks: 15,
      viable: 3389,
      reconciled: true,
    });
  });

  it("is a noop when the stamp already covers the latest delivery (normal morning shape)", () => {
    const { deps, stamps } = makeDeps({
      ledgerRecordsForToday: () => [
        {
          at: "2026-10-14T09:12:09.258Z",
          byteLength: 644639,
          subject: "oracle-top39-bets-2026-10-14.html",
        },
      ],
      boardCounts: () => {
        throw new Error("must not read the artifact on a noop tick");
      },
      heartbeat: () => ({
        deliveredDate: TODAY,
        deliveredAt: MORNING_STAMP,
        deliveredPicks: 17,
        deliveredViable: 5633,
      }),
    });

    // The single ledger record predates the stamp: nothing to heal, and the
    // artifact is never even read.
    expect(reconcileFixtureDeliveryHeartbeat(TODAY, deps)).toBe("noop");
    expect(stamps).toHaveLength(0);
  });

  it("is a noop when the counts already match, even with a later ledger record", () => {
    const { deps, stamps } = makeDeps({
      ledgerRecordsForToday: () => [{ at: AFTERNOON_DELIVERY, byteLength: 596447 }],
      boardCounts: () => ({ picks: 17, viable: 5633, htmlBytes: 596447 }),
      heartbeat: () => ({
        deliveredDate: TODAY,
        deliveredAt: AFTERNOON_DELIVERY,
        deliveredPicks: 17,
        deliveredViable: 5633,
      }),
    });

    expect(reconcileFixtureDeliveryHeartbeat(TODAY, deps)).toBe("noop");
    expect(stamps).toHaveLength(0);
  });

  it("is a noop when the ledger has no record for today (nothing delivered)", () => {
    const { deps, stamps } = makeDeps({ heartbeat: () => ({}) });

    expect(reconcileFixtureDeliveryHeartbeat(TODAY, deps)).toBe("noop");
    expect(stamps).toHaveLength(0);
  });

  it("does not rewrite the stamp for bytes that were never delivered (regenerated but not re-sent)", () => {
    const { deps, stamps } = makeDeps({
      ledgerRecordsForToday: () => [
        {
          at: "2026-10-14T09:12:09.258Z",
          byteLength: 644639,
          subject: "oracle-top39-bets-2026-10-14.html",
        },
      ],
      // The board on disk was regenerated AFTER the delivery (different bytes).
      boardCounts: () => ({ picks: 15, viable: 3389, htmlBytes: 596447 }),
      heartbeat: () => ({
        deliveredDate: TODAY,
        deliveredAt: MORNING_STAMP,
        deliveredPicks: 17,
        deliveredViable: 5633,
      }),
    });

    expect(reconcileFixtureDeliveryHeartbeat(TODAY, deps)).toBe("noop");
    expect(stamps).toHaveLength(0);
  });

  it("stamps date-only (never throws) when the artifact is unreadable — the guard matters more than the counts", () => {
    const { deps, stamps } = makeDeps({
      ledgerRecordsForToday: () => [{ at: "2026-10-14T09:12:09.258Z", byteLength: 1 }],
      boardCounts: () => {
        throw new Error("artifact gone");
      },
      heartbeat: () => ({}),
    });

    expect(reconcileFixtureDeliveryHeartbeat(TODAY, deps)).toBe("stamped-missing");
    expect(stamps).toHaveLength(1);
    expect(stamps[0]).toMatchObject({ date: TODAY, reconciled: true });
    expect(stamps[0]).not.toHaveProperty("picks");
    expect(stamps[0]).not.toHaveProperty("viable");
  });

  it("never throws when the ledger reader itself throws (fail-open)", () => {
    const { deps, stamps } = makeDeps({
      ledgerRecordsForToday: () => {
        throw new Error("ledger locked");
      },
    });

    expect(reconcileFixtureDeliveryHeartbeat(TODAY, deps)).toBe("noop");
    expect(stamps).toHaveLength(0);
  });

  it("reads a real ledger file through the default reader (LEDGER_ENV isolation)", () => {
    const ledgerFile = join(ROOT_DIR, "delivery_ledger.json");
    process.env.ORACLE_DELIVERY_LEDGER_FILE = ledgerFile;
    recordDelivery(ledgerFile, {
      date: TODAY,
      kind: "document",
      contentHash: "abc",
      subject: "oracle-top39-bets-2026-10-14.html",
      byteLength: 644639,
      at: "2026-10-14T09:12:09.258Z",
    });

    // No ledgerRecordsForToday override: the production readLedger/ledgerPath
    // default runs against the LEDGER_ENV file above.
    const { deps, stamps } = makeDeps({
      ledgerRecordsForToday: undefined,
      boardCounts: () => ({ picks: 17, viable: 5633, htmlBytes: 644639 }),
      heartbeat: () => ({}),
    });

    expect(reconcileFixtureDeliveryHeartbeat(TODAY, deps)).toBe("stamped-missing");
    expect(stamps).toHaveLength(1);
    expect(stamps[0]).toMatchObject({ date: TODAY, picks: 17, viable: 5633 });
  });
});

describe("readBoardDeliveryCounts — artifact count reader", () => {
  beforeEach(() => {
    ROOT_DIR = mkdtempSync(join(tmpdir(), "boardcounts-"));
  });

  afterEach(() => {
    rmSync(ROOT_DIR, { recursive: true, force: true });
  });

  function writeBoard(date: string, body: unknown, htmlBytes: number | null): void {
    mkdirSync(join(ROOT_DIR, ".tmp", "reports"), { recursive: true });
    writeFileSync(join(ROOT_DIR, ".tmp", `top39_final_${date}.json`), JSON.stringify(body), "utf8");
    if (htmlBytes !== null) {
      writeFileSync(
        join(ROOT_DIR, ".tmp", "reports", `oracle-top39-bets-${date}.html`),
        Buffer.alloc(htmlBytes, 0x41),
        "utf8"
      );
    }
  }

  it("reads picks/viable/htmlBytes off the decided artifact", () => {
    writeBoard(
      "2099-02-01",
      { selectedTop39: [{}, {}, {}], viableCount: 120, fixturesAnalyzed: 99 },
      42
    );
    expect(readBoardDeliveryCounts(ROOT_DIR, "2099-02-01")).toEqual({
      picks: 3,
      viable: 120,
      htmlBytes: 42,
    });
  });

  it("falls back to fixturesAnalyzed when viableCount is absent, tolerates missing HTML", () => {
    writeBoard("2099-02-02", { selectedTop39: [{}], fixturesAnalyzed: 55 }, null);
    expect(readBoardDeliveryCounts(ROOT_DIR, "2099-02-02")).toEqual({ picks: 1, viable: 55 });
  });

  it("returns null for a missing/corrupt artifact (never throws)", () => {
    expect(readBoardDeliveryCounts(ROOT_DIR, "2099-02-03")).toBeNull();
    mkdirSync(join(ROOT_DIR, ".tmp"), { recursive: true });
    writeFileSync(join(ROOT_DIR, ".tmp", "top39_final_2099-02-04.json"), "not json", "utf8");
    expect(readBoardDeliveryCounts(ROOT_DIR, "2099-02-04")).toBeNull();
  });
});
