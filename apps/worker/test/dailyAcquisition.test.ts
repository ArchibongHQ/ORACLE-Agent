/** [regression test] sendDailyFixtureReport's blocked-state Telegram alert used
 *  to fire unconditionally on every cron invocation whenever fixtures were
 *  unavailable — 3+ Telegram spam sends/day in production. The fix suppresses
 *  the alert to once per (date, blocked-reason) via a heartbeat file, read
 *  through workerUtils.js's readFixtureReportState/writeHeartbeat. This test
 *  proves the suppression actually holds: calling sendDailyFixtureReport()
 *  twice for the same blocked reason on the same day must only send once.
 *
 *  ./workerContext.js is mocked wholesale — importing the real module runs
 *  loadEnv()/buildConfig()/resolvePythonBin() at import time (real .env +
 *  filesystem reads), which this unit test must not depend on. ./workerUtils.js
 *  is mocked with an in-memory fake heartbeat store standing in for the real
 *  .tmp/worker_heartbeat.json file, so the suppression behavior is observed
 *  through the same (date, reason) keying the real code uses, without ever
 *  touching disk. watDateString is pinned to a fixed date so "today" cannot
 *  drift between the two calls in a single test. */
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { _resetAcquireChain, trackAcquireJob } from "../src/acquireChain.js";

const sendTelegramTextMock = vi.fn().mockResolvedValue(undefined);
const sendTelegramDocumentMock = vi.fn().mockResolvedValue(undefined);
const ledgerPathMock = vi.fn().mockReturnValue("mock-ledger.json");
const readLedgerMock = vi.fn().mockReturnValue({ version: 1, records: [] });
vi.mock("@oracle/notify", () => ({
  sendTelegramText: (...args: unknown[]) => sendTelegramTextMock(...args),
  sendTelegramDocument: (...args: unknown[]) => sendTelegramDocumentMock(...args),
  // dailyAcquisition.ts also reads the delivery ledger (2026-10-14
  // ledger/heartbeat reconciliation). Default: empty ledger, so the existing
  // sendDailyFixtureReport suites observe "nothing to reconcile" (noop) and
  // their flows are unchanged.
  ledgerPath: (...args: unknown[]) => ledgerPathMock(...args),
  readLedger: (...args: unknown[]) => readLedgerMock(...args),
  // [2026-10-21 owner ruling #3] the write-once guard's reason check. Real
  // behaviour (>= 12 chars, trimmed) — the mock must not soften the rule the
  // production path enforces.
  redeliveryReasonOk: (reason: string | null | undefined) =>
    typeof reason === "string" && reason.trim().length >= 12,
}));

// generateAndWriteFixtureWorkbook is the true source of `result` in
// sendDailyFixtureReport (packages/runtime/src/fixtureWorkbook.ts) — it
// resolves null when SportyBet listed no fixtures for the date, which is
// exactly the "no-fixtures" blocked branch under test. The other
// @oracle/runtime exports dailyAcquisition.ts imports are not reached on this
// code path but must still exist on the mock or the ESM import itself fails.
const generateAndWriteFixtureWorkbookMock = vi.fn();
const runTop39PipelineMock = vi.fn();
vi.mock("@oracle/runtime", () => ({
  // [2026-10-25] FIXTURE_REPORT_LEASE_MS is derived from the engine ceiling and
  // dailyAcquisition.ts reads it at module load.
  ENGINE_PYTHON_TIMEOUT_CEILING_MS: 45 * 60_000,
  fetchSharpFairPrice: vi.fn(),
  findSportyBetEventId: vi.fn(),
  generateAndWriteFixtureWorkbook: (...args: unknown[]) =>
    generateAndWriteFixtureWorkbookMock(...args),
  LEAGUE_TO_SPORT: {},
  loadSportyBetIndex: vi.fn(),
  runTop39Pipeline: (...args: unknown[]) => runTop39PipelineMock(...args),
  SHARP_ODDS_STORAGE_KEY: "sharpOdds",
  sharpOddsRecordId: vi.fn(),
  // [2026-11-03 zero-fixture outage] sendDailyFixtureReport now reads the
  // acquisition verdict from this sidecar at call time. Point it at a path that
  // does not exist, so the default is `unknown` (pre-fix behaviour) and every
  // suite stays hermetic; tests that need a verdict inject `deps.acquisitionStatus`.
  SPORTYBET_SIDECAR_PATH: "mock-does-not-exist/sportybet_today.json",
}));

vi.mock("@oracle/storage", () => ({
  MemoryAdapter: class {},
  STORAGE_KEYS: {},
}));

// Fully inert replacement — the real module has import-time side effects
// (loadEnv/buildConfig/resolvePythonBin touching the real .env/filesystem)
// that a unit test must not trigger. Plain literals only.
//
// NOTE: the path here is written relative to THIS test file
// (apps/worker/test/), not to src/dailyAcquisition.ts's own "./workerContext.js"
// specifier — Vitest resolves a relative vi.mock() path against the file that
// calls vi.mock, so "../src/workerContext.js" is required for this to resolve
// to the same absolute module dailyAcquisition.ts imports. Both this and the
// SUT's own specifier resolve to the same file on disk, which is what makes
// the mock registry (keyed by resolved absolute path) intercept it correctly.
vi.mock("../src/workerContext.js", () => ({
  config: {},
  env: { TELEGRAM_BOT_TOKEN: "test-token", TELEGRAM_CHAT_ID: "test-chat" },
  MARKET_CATALOG_OVERLAY_PATH: ".tmp/market_catalog_overlay.json",
  PYTHON_BIN: "python",
  ROOT: ".",
  STORE_PATH: ".tmp/oracle-store",
}));

// In-memory stand-in for the real heartbeat file (.tmp/worker_heartbeat.json)
// — mirrors the shape readFixtureReportState/writeHeartbeat share in
// workerUtils.ts, so the (date, reason) suppression logic under test runs
// unmodified against this fake store instead of the real filesystem.
let heartbeat: {
  fixtureReportPlaceholder?: { date: string; reason: string };
  // [2026-10-21] Added for the --force-redeliver tests: the real
  // readFixtureReportState reports fixtureReportDelivered's date, which is the
  // daily-delivered guard those tests exercise.
  fixtureReportDelivered?: { date: string };
} = {};
// [Phase 5, scrape-triggered batch] Call-order log shared with the
// onAcquired hook tests below — proves onAcquired fires AFTER the
// lastAcquire heartbeat write, not before (a consumer of the hook may
// reasonably assume the heartbeat is already visible once it runs).
let writeHeartbeatCallOrder: string[] = [];

const runPythonScriptMock = vi.fn().mockResolvedValue({ err: null, stdout: "", stderr: "" });

/** [2026-10-22 00:05-WAT incident] Today's fixtures partition presence, as the
 *  report sees it. Default `true` keeps every pre-existing suite on the old
 *  semantics (partition on disk ⇒ a `!result` genuinely means zero fixtures);
 *  the midnight-race test below flips it to `false` to model the state the 00:10
 *  fallback actually observed on 2026-10-22. */
let lakeFreshForToday = true;

// Same test-file-relative resolution note as workerContext.js above.
vi.mock("../src/workerUtils.js", () => ({
  readFixtureReportState: () => ({
    placeholderDate: heartbeat.fixtureReportPlaceholder?.date,
    placeholderReason: heartbeat.fixtureReportPlaceholder?.reason,
    // [2026-10-21] the daily-delivered guard; absent by default so the older
    // suites keep observing an undelivered day.
    deliveredDate: heartbeat.fixtureReportDelivered?.date,
  }),
  writeHeartbeat: (event: string, detail: Record<string, unknown>) => {
    writeHeartbeatCallOrder.push(event);
    if (event === "fixtureReportPlaceholder") {
      heartbeat.fixtureReportPlaceholder = detail as { date: string; reason: string };
    }
  },
  runPythonScript: (...args: unknown[]) => runPythonScriptMock(...args),
  isLakeFreshForToday: () => lakeFreshForToday,
  // [2026-10-25] healLastBatchFromLedger reads the current freshness stamp.
  readLastBatch: () => undefined,
  // Pinned so "today" cannot drift between the two sendDailyFixtureReport()
  // calls each test makes. "Now" (a Date within a few minutes of the real clock)
  // is the pinned day; any other instant keeps its own date, which is what
  // healLastBatchFromLedger's "is this stamp today?" question needs.
  watDateString: (d?: Date) => {
    if (!d) return "2026-07-15";
    return Math.abs(d.getTime() - Date.now()) < 5 * 60_000
      ? "2026-07-15"
      : d.toISOString().slice(0, 10);
  },
  watYesterdayString: () => "2026-07-14",
}));

const {
  sendDailyFixtureReport,
  awaitAcquireDailyJobOrTimeout,
  runWeeklyKaggleRefresh,
  acquireDaily,
  acquireDailyJob,
  runEnrichTopUp,
  readAcquisitionStatus,
  readSidecarEnrichedPct,
  truncateCaption,
  preservedCaptionHead,
  healLastBatchFromLedger,
} = await import("../src/dailyAcquisition.js");

describe("sendDailyFixtureReport — blocked-state Telegram alert suppression", () => {
  beforeEach(() => {
    heartbeat = {};
    lakeFreshForToday = true;
    writeHeartbeatCallOrder = [];
    sendTelegramTextMock.mockClear();
    sendTelegramDocumentMock.mockClear();
    runPythonScriptMock.mockClear();
    generateAndWriteFixtureWorkbookMock.mockReset();
  });

  it("does NOT stamp the no-fixtures placeholder when today's partition is absent (2026-10-22 midnight race)", async () => {
    // Live evidence from 2026-10-22 00:10:22 WAT: the 00:10 fallback ran the
    // report while the 00:05 chain was still in live-xG (208s gap-fill + 135s
    // xG > the 300s slot gap), so the pipeline read an EMPTY dt=2026-10-22 —
    // a day nobody had acquired yet — and stamped `no-fixtures`. That
    // placeholder then suppressed the day's real delivery narrative.
    // No partition ⇒ "not acquired yet", never "zero fixtures".
    lakeFreshForToday = false;
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);
    const errWriteSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);

    await sendDailyFixtureReport();

    expect(sendTelegramTextMock).not.toHaveBeenCalled();
    expect(writeHeartbeatCallOrder).not.toContain("fixtureReportPlaceholder");
    expect(heartbeat.fixtureReportPlaceholder).toBeUndefined();
    expect(errWriteSpy.mock.calls.map((c) => String(c[0])).join("")).toContain(
      "the acquisition has not landed yet"
    );
    errWriteSpy.mockRestore();
  });

  it("still stamps the placeholder when the partition exists and is genuinely empty", async () => {
    lakeFreshForToday = true;
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);
    const errWriteSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);

    await sendDailyFixtureReport();

    expect(sendTelegramTextMock).toHaveBeenCalledTimes(1);
    expect(heartbeat.fixtureReportPlaceholder).toEqual({
      date: "2026-07-15",
      reason: "no-fixtures",
    });
    errWriteSpy.mockRestore();
  });

  it("sends the no-fixtures alert only once across two calls on the same day (regression: was 3+/day spam)", async () => {
    // null => the "no SportyBet fixtures available" branch (!result).
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);

    await sendDailyFixtureReport();
    await sendDailyFixtureReport();

    expect(sendTelegramTextMock).toHaveBeenCalledTimes(1);
    expect(sendTelegramTextMock).toHaveBeenCalledWith(
      "test-token",
      "test-chat",
      expect.stringContaining("no SportyBet fixtures found for 2026-07-15")
    );
  });

  it("gives each distinct blocked reason its own one-time send (no-fixtures, then markets-empty)", async () => {
    generateAndWriteFixtureWorkbookMock.mockResolvedValueOnce(null);
    await sendDailyFixtureReport(); // 1st send: no-fixtures

    generateAndWriteFixtureWorkbookMock.mockResolvedValueOnce(null);
    await sendDailyFixtureReport(); // suppressed repeat of no-fixtures

    generateAndWriteFixtureWorkbookMock.mockResolvedValue({
      fixturesPath: "fixtures.xlsx",
      marketsPaths: [],
      htmlPagePath: "page.html",
      htmlPartPaths: ["page.html"],
      fixtureCount: 3,
      marketsEmpty: true,
      xgCoverage: { covered: 0, total: 3, bySrc: {} },
    });
    await sendDailyFixtureReport(); // 2nd send: markets-empty (new reason, same day)
    await sendDailyFixtureReport(); // suppressed repeat of markets-empty

    expect(sendTelegramTextMock).toHaveBeenCalledTimes(2);
    expect(sendTelegramTextMock).toHaveBeenNthCalledWith(
      1,
      "test-token",
      "test-chat",
      expect.stringContaining("no SportyBet fixtures found for 2026-07-15")
    );
    expect(sendTelegramTextMock).toHaveBeenNthCalledWith(
      2,
      "test-token",
      "test-chat",
      expect.stringContaining("markets depth not yet enriched")
    );
  });
});

/** [regression test, 2026-07-16 silent-failure-logging fix] Production logs
 *  showed a weekly kaggle-refresh step (squad-availability) start, log its
 *  own internal error, then never produce a completion line — the
 *  sequential await chain just stalled on that one hung/failed step with no
 *  chain-level signal, and availability_features.csv sat 36 days stale
 *  before this was ever noticed. This proves (a) a failed/timed-out step no
 *  longer blocks the steps after it, and (b) the final summary line always
 *  reports an accurate pass/fail tally instead of requiring a multi-log
 *  forensic search to find a silent partial failure. */
describe("runWeeklyKaggleRefresh — per-step tally (2026-07-16 silent-failure-logging fix)", () => {
  beforeEach(() => {
    runPythonScriptMock.mockClear();
  });

  it("runs every step even after failures mid-chain, and tallies pass/fail in the final summary line", async () => {
    const writeSpy = vi.spyOn(process.stdout, "write").mockImplementation(() => true);
    const errWriteSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);

    // 10 steps, strictly sequential, in call order: kaggle-download,
    // odds_timeseries, spi, fbref, transfermarkt, squad-availability, xg,
    // xg-table, travel, catalog-diff — mockResolvedValueOnce queue order lines
    // up 1:1 with the real await order since there is no concurrency in this
    // chain. (kaggle-download joined the head of the chain on 2026-10-21; see
    // the "THE MISSING DOWNLOAD STEP" comment in dailyAcquisition.ts.)
    runPythonScriptMock
      .mockResolvedValueOnce({ err: null, stdout: "", stderr: "" }) // kaggle-download
      .mockResolvedValueOnce({ err: null, stdout: "", stderr: "" }) // odds_timeseries
      .mockResolvedValueOnce({ err: null, stdout: "", stderr: "" }) // spi
      .mockResolvedValueOnce({ err: null, stdout: "", stderr: "" }) // fbref
      .mockResolvedValueOnce({
        err: new Error("no squad value data found"),
        stdout: "",
        stderr: "",
      }) // transfermarkt: FAILED (real production failure mode)
      .mockResolvedValueOnce({
        // Simulates the timeout error runPythonScript now synthesizes on a
        // hang, rather than the pre-fix behavior of never resolving at all.
        err: Object.assign(new Error("fetch_squad_availability.py timed out after 900000ms"), {
          killed: true,
        }),
        stdout: "",
        stderr: "",
      }) // squad-availability: simulated hang/timeout
      .mockResolvedValueOnce({ err: null, stdout: "", stderr: "" }) // xg
      .mockResolvedValueOnce({ err: null, stdout: "", stderr: "" }) // xg-table
      .mockResolvedValueOnce({ err: null, stdout: "", stderr: "" }) // travel
      .mockResolvedValueOnce({ err: null, stdout: "", stderr: "" }); // catalog-diff

    await runWeeklyKaggleRefresh();

    // All 10 steps must still have been invoked despite 2 failures mid-chain —
    // proves a hang/failure can no longer silently strand the rest.
    expect(runPythonScriptMock).toHaveBeenCalledTimes(10);

    const summaryLine = writeSpy.mock.calls
      .map((call) => String(call[0]))
      .find((line) => line.includes("weekly refresh complete"));
    expect(summaryLine).toContain("8/10 ok");
    expect(summaryLine).toContain("FAILED: transfermarkt, squad-availability");

    writeSpy.mockRestore();
    errWriteSpy.mockRestore();
  });

  it("reports a clean tally with no FAILED clause when every step succeeds", async () => {
    const writeSpy = vi.spyOn(process.stdout, "write").mockImplementation(() => true);
    runPythonScriptMock.mockResolvedValue({ err: null, stdout: "", stderr: "" });

    await runWeeklyKaggleRefresh();

    const summaryLine = writeSpy.mock.calls
      .map((call) => String(call[0]))
      .find((line) => line.includes("weekly refresh complete"));
    expect(summaryLine).toContain("10/10 ok");
    expect(summaryLine).not.toContain("FAILED");

    writeSpy.mockRestore();
  });
});

/** [regression test, 2026-07-17] runWeeklyKaggleRefresh's credential
 *  pre-flight check previously only recognized the legacy KAGGLE_USERNAME/
 *  KAGGLE_KEY pair — it printed a false "no credentials found" warning even
 *  when the modern KAGGLE_API_TOKEN env var (verified working against a real
 *  `kaggle datasets list` call) was correctly configured. */
describe("runWeeklyKaggleRefresh — KAGGLE_API_TOKEN credential recognition (2026-07-17)", () => {
  const originalUsername = process.env.KAGGLE_USERNAME;
  const originalKey = process.env.KAGGLE_KEY;
  const originalToken = process.env.KAGGLE_API_TOKEN;

  beforeEach(() => {
    runPythonScriptMock.mockClear();
    runPythonScriptMock.mockResolvedValue({ err: null, stdout: "", stderr: "" });
    delete process.env.KAGGLE_USERNAME;
    delete process.env.KAGGLE_KEY;
    delete process.env.KAGGLE_API_TOKEN;
  });

  afterEach(() => {
    if (originalUsername === undefined) delete process.env.KAGGLE_USERNAME;
    else process.env.KAGGLE_USERNAME = originalUsername;
    if (originalKey === undefined) delete process.env.KAGGLE_KEY;
    else process.env.KAGGLE_KEY = originalKey;
    if (originalToken === undefined) delete process.env.KAGGLE_API_TOKEN;
    else process.env.KAGGLE_API_TOKEN = originalToken;
  });

  it("does not warn when only KAGGLE_API_TOKEN is set (no legacy pair)", async () => {
    process.env.KAGGLE_API_TOKEN = "KGAT_test-token";
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);

    await runWeeklyKaggleRefresh();

    const warned = errSpy.mock.calls.some((call) =>
      String(call[0]).includes("no Kaggle credentials found")
    );
    expect(warned).toBe(false);
    errSpy.mockRestore();
  });

  it("still warns when neither the legacy pair nor the token is set", async () => {
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);

    await runWeeklyKaggleRefresh();

    const warned = errSpy.mock.calls.some((call) =>
      String(call[0]).includes("no Kaggle credentials found")
    );
    expect(warned).toBe(true);
    errSpy.mockRestore();
  });
});

/** [2026-10-22 audit R6, review finding] The scrape is now forwarded live, so
 *  the buffered copy must NOT be written again at exit: every stage line would
 *  appear twice in the worker log for the whole 25-minute run, which is the
 *  opposite of the "a silent scrape is a defect" fix R6 asked for. */
describe("acquireDaily — live stdout forwarding is not re-printed at exit (R6)", () => {
  beforeEach(() => {
    runPythonScriptMock.mockClear();
  });

  it("writes each streamed scrape line once, and still parses the count", async () => {
    runPythonScriptMock.mockImplementation((...args: unknown[]) => {
      const opts = args[3] as { onStdout?: (chunk: string) => void } | undefined;
      opts?.onStdout?.("[acquire_daily] fixtures 116\n");
      return Promise.resolve({
        err: null,
        stdout: "[acquire_daily] fixtures 116\nacquired:116",
        stderr: "",
      });
    });
    const writeSpy = vi.spyOn(process.stdout, "write").mockImplementation(() => true);
    try {
      const count = await acquireDaily();

      expect(count).toBe(116);
      const printed = writeSpy.mock.calls.map((c) => String(c[0])).join("");
      expect(printed.match(/fixtures 116/g) ?? []).toHaveLength(1);
    } finally {
      writeSpy.mockRestore();
    }
  });
});

/** [regression test, 2026-07-16 silent-failure-logging fix, review finding]
 *  acquireDaily() is one of the two "real network-scrape entry points" that
 *  must NOT inherit runPythonScript's shorter 15-minute default timeout (that
 *  default was calibrated against the weekly kaggle-refresh tools, which
 *  normally complete in well under a second) — a legitimately slow-but-alive
 *  scrape on a bad day should still get to finish. Proves the explicit 40-min
 *  override is actually passed through. */
describe("acquireDaily — explicit timeoutMs override (2026-07-16 silent-failure-logging fix)", () => {
  beforeEach(() => {
    runPythonScriptMock.mockClear();
  });

  it("passes the 30-minute acquire timeout, not the runPythonScript default", async () => {
    // [2026-10-22 audit R6] 40 -> 30 min. The audit's own §5b run took about
    // 25 min for a 116-event card, so a 25-min kill would have killed a
    // healthy run; 30 keeps 10 min of headroom over the scraper's own
    // 20-min enrich budget (pinned by timeoutLadder.test.ts).
    runPythonScriptMock.mockResolvedValue({ err: null, stdout: "acquired:12", stderr: "" });

    const count = await acquireDaily();

    expect(count).toBe(12);
    expect(runPythonScriptMock).toHaveBeenCalledWith(
      expect.any(String),
      expect.any(String),
      [],
      expect.objectContaining({ timeoutMs: 30 * 60 * 1000 })
    );
  });
});

/** [Phase 5, scrape-triggered batch] acquireDailyJob's new onAcquired hook is
 *  what lets the unified daily->goals batch start the moment a scrape lands,
 *  instead of only ever on the next clock tick — but only when fixtures were
 *  actually acquired. A hook that fired unconditionally (including on a
 *  0-fixture run, e.g. every SportyBet fixture already kicked off) would
 *  kick off a real batch run against an empty/stale slate for no reason. */
describe("acquireDailyJob — onAcquired hook (Phase 5, scrape-triggered batch)", () => {
  beforeEach(() => {
    runPythonScriptMock.mockClear();
    writeHeartbeatCallOrder = [];
  });

  it("fires onAcquired with the real count when fixtures were acquired", async () => {
    runPythonScriptMock.mockResolvedValue({ err: null, stdout: "acquired:12", stderr: "" });
    const onAcquired = vi.fn();

    await acquireDailyJob(onAcquired);

    expect(onAcquired).toHaveBeenCalledTimes(1);
    expect(onAcquired).toHaveBeenCalledWith(12);
  });

  it("fires onAcquired AFTER the lastAcquire heartbeat write, not before", async () => {
    runPythonScriptMock.mockResolvedValue({ err: null, stdout: "acquired:12", stderr: "" });

    await acquireDailyJob(() => writeHeartbeatCallOrder.push("onAcquired"));

    expect(writeHeartbeatCallOrder).toEqual(["lastAcquire", "onAcquired"]);
  });

  it("does NOT fire onAcquired when the scrape acquired zero fixtures", async () => {
    runPythonScriptMock.mockResolvedValue({ err: null, stdout: "acquired:0", stderr: "" });
    const onAcquired = vi.fn();

    await acquireDailyJob(onAcquired);

    expect(onAcquired).not.toHaveBeenCalled();
  });

  it("does not require onAcquired at all — omitting it behaves exactly as before", async () => {
    runPythonScriptMock.mockResolvedValue({ err: null, stdout: "acquired:5", stderr: "" });

    await expect(acquireDailyJob()).resolves.toBeUndefined();
  });
});

/** [regression test, 2026-07-19 under-ban-delivery-choke fix] index.ts's
 *  fixture-report@enriched-followup cron job used to call sendDailyFixtureReport
 *  directly with no gate on acquire-daily still being in flight — confirmed in
 *  production 2026-07-19: the follow-up fired at 09:06:45 while acquire-daily
 *  (finishing at 09:08:25) was still streaming [lineups] fetches in, so the
 *  Telegram report shipped built from partially-updated on-disk state (report
 *  HTML shrank 13.1MB -> 11.3MB day-over-day despite an equal-or-higher fixture
 *  count). The fix wraps the job in the same
 *  `await awaitAcquireDailyJobOrTimeout(...); await sendDailyFixtureReport();`
 *  sequence the sibling unified-batch@back-online block in index.ts already
 *  uses. index.ts itself registers real cron jobs/timers at module load and is
 *  deliberately not imported directly by any test (see acquireChain.ts's own
 *  header comment) — so this proves the composed closure's ordering contract
 *  directly against the real acquireChain primitives, with sendDailyFixtureReport's
 *  own dependencies mocked exactly as the rest of this file already does. */
describe("fixture-report@enriched-followup ordering (2026-07-19 under-ban-delivery-choke fix)", () => {
  beforeEach(() => {
    heartbeat = {};
    sendTelegramTextMock.mockClear();
    sendTelegramDocumentMock.mockClear();
    generateAndWriteFixtureWorkbookMock.mockReset();
    _resetAcquireChain();
  });

  afterEach(() => {
    _resetAcquireChain();
  });

  // Mirrors the exact closure index.ts now passes to logJob for
  // fixture-report@enriched-followup.
  async function runFollowUpJob(): Promise<void> {
    await awaitAcquireDailyJobOrTimeout(20 * 60 * 1000);
    await sendDailyFixtureReport();
  }

  it("waits for an in-flight acquire job to settle before calling sendDailyFixtureReport", async () => {
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);

    let acquireResolved = false;
    let reportCalledBeforeAcquireResolved = false;
    let resolveAcquire!: () => void;
    const acquirePromise = new Promise<void>((resolve) => {
      resolveAcquire = () => {
        acquireResolved = true;
        resolve();
      };
    });
    trackAcquireJob(acquirePromise);

    generateAndWriteFixtureWorkbookMock.mockImplementationOnce(() => {
      reportCalledBeforeAcquireResolved = !acquireResolved;
      return Promise.resolve(null);
    });

    const jobPromise = runFollowUpJob();
    // Give the job a couple of microtask turns to prove it is NOT proceeding
    // straight to sendDailyFixtureReport while acquisition is still tracked.
    await Promise.resolve();
    await Promise.resolve();
    expect(generateAndWriteFixtureWorkbookMock).not.toHaveBeenCalled();

    resolveAcquire();
    await jobPromise;

    expect(generateAndWriteFixtureWorkbookMock).toHaveBeenCalledTimes(1);
    expect(reportCalledBeforeAcquireResolved).toBe(false);
  });

  it("proceeds to sendDailyFixtureReport once the timeout bound is hit, if acquisition never settles", async () => {
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);
    const neverResolves = new Promise<void>(() => {});
    trackAcquireJob(neverResolves);

    await awaitAcquireDailyJobOrTimeout(20);
    await sendDailyFixtureReport();

    expect(generateAndWriteFixtureWorkbookMock).toHaveBeenCalledTimes(1);
  });

  it("runs immediately with no wait when no acquire job is tracked (normal same-day retry case)", async () => {
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);

    const start = Date.now();
    await runFollowUpJob();

    expect(Date.now() - start).toBeLessThan(200);
    expect(generateAndWriteFixtureWorkbookMock).toHaveBeenCalledTimes(1);
  });
});

describe("runEnrichTopUp / readSidecarEnrichedPct [2026-10-03 review F8]", () => {
  beforeEach(() => {
    runPythonScriptMock.mockReset();
    runPythonScriptMock.mockResolvedValue({ err: null, stdout: "", stderr: "" });
  });

  it("spawns --enrich-missing when coverage is below 95%", async () => {
    await runEnrichTopUp(60);
    expect(runPythonScriptMock).toHaveBeenCalledTimes(1);
    expect(runPythonScriptMock.mock.calls[0][2]).toEqual(["--enrich-missing"]);
  });

  it("skips at >= 95% and on unknown (null)", async () => {
    await runEnrichTopUp(95);
    await runEnrichTopUp(99.4);
    await runEnrichTopUp(null);
    expect(runPythonScriptMock).not.toHaveBeenCalled();
  });

  it("never throws when the spawn fails or rejects", async () => {
    runPythonScriptMock.mockResolvedValueOnce({ err: new Error("boom"), stdout: "", stderr: "" });
    await expect(runEnrichTopUp(10)).resolves.toBeUndefined();
    runPythonScriptMock.mockRejectedValueOnce(new Error("spawn failed"));
    await expect(runEnrichTopUp(10)).resolves.toBeUndefined();
  });

  it("reads enrichedPct from the tail of a large sidecar, null when absent/unreadable", () => {
    const dir = mkdtempSync(join(tmpdir(), "sidecar-"));
    try {
      const big = join(dir, "big.json");
      const filler = JSON.stringify({ x: "y".repeat(200) });
      const events = Array.from({ length: 2000 }, () => filler).join(",");
      writeFileSync(
        big,
        `{"date":"d","scraped_at":"t","events":[${events}],"coverage":{"enriched":3,"enrichedPct":41.5}}`
      );
      expect(readSidecarEnrichedPct(big)).toBe(41.5);
      const none = join(dir, "none.json");
      writeFileSync(none, '{"date":"d","events":[]}');
      expect(readSidecarEnrichedPct(none)).toBeNull();
      expect(readSidecarEnrichedPct(join(dir, "missing.json"))).toBeNull();
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});

/** [2026-10-05] PR #153 follow-up: the worker must CONSUME `boardPreserved`. */
describe("sendDailyFixtureReport — preserved board (empty re-run kept the good slate)", () => {
  const NOTE =
    "Board preserved (2026-07-15): a later re-run produced 0 rows, so the earlier board is kept.";
  const SLIP_LINES = [
    "🎟 Full Board (39) — not booked yet",
    "⚽ Goals Only — ABC123 · @4.00",
    "🛡 DC Only (1X/12/X2) — DEF456",
    "🎯 ACCA Builder (5) — GHI789",
  ];

  // A successful top39 delivery returns from sendDailyFixtureReport's pipeline
  // path; the in-flight flag is released by the function-wide finally, so no
  // lease-stepping is needed between tests. Step the clock past the 30-minute
  // lease anyway so each test starts from a clean module state regardless.
  let clockMs = Date.now();
  beforeEach(() => {
    clockMs += 31 * 60 * 1000;
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(clockMs);
    heartbeat = {};
    writeHeartbeatCallOrder = [];
    sendTelegramTextMock.mockClear();
    sendTelegramDocumentMock.mockReset();
    sendTelegramDocumentMock.mockResolvedValue(true);
    runTop39PipelineMock.mockReset();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  const pipelineResult = (caption: string, preserved: boolean) => ({
    htmlPath: "does-not-exist.html",
    caption,
    boardPreserved: preserved,
    selectedCount: 39,
    viableCount: 61,
    harnessFailed: false,
  });

  it("delivers the preserved board with its labelled caption, no NO-BET text, and stamps boardPreserved", async () => {
    runTop39PipelineMock.mockResolvedValue(
      pipelineResult(`${NOTE}\n\n39 picks today\n${SLIP_LINES.join("\n")}`, true)
    );
    await sendDailyFixtureReport();

    expect(sendTelegramDocumentMock).toHaveBeenCalledTimes(1);
    const caption = sendTelegramDocumentMock.mock.calls[0]?.[3] as string;
    expect(caption.startsWith(NOTE)).toBe(true);
    expect(caption).not.toMatch(/NO[- ]BET/i);
    // No separate "new board" text message is sent.
    expect(sendTelegramTextMock).not.toHaveBeenCalled();
    expect(writeHeartbeatCallOrder).toContain("boardPreserved");
    expect(writeHeartbeatCallOrder).toContain("fixtureReportDelivered");
  });

  it("does not stamp boardPreserved on a normal board", async () => {
    runTop39PipelineMock.mockResolvedValue(
      pipelineResult(`39 picks today\n${SLIP_LINES.join("\n")}`, false)
    );
    await sendDailyFixtureReport();
    expect(sendTelegramDocumentMock).toHaveBeenCalledTimes(1);
    expect(writeHeartbeatCallOrder).not.toContain("boardPreserved");
    expect(writeHeartbeatCallOrder).toContain("fixtureReportDelivered");
  });

  it("keeps the note intact and every slip line when the preserved caption is over 1024 chars", async () => {
    const filler = Array.from({ length: 30 }, (_, i) => `detail line ${i} ${"x".repeat(30)}`);
    const body = `39 picks today\n${filler.join("\n")}\n${SLIP_LINES.join("\n")}`;
    runTop39PipelineMock.mockResolvedValue(pipelineResult(`${NOTE}\n\n${body}`, true));
    await sendDailyFixtureReport();

    const caption = sendTelegramDocumentMock.mock.calls[0]?.[3] as string;
    expect(caption.length).toBeLessThanOrEqual(1024);
    expect(caption.startsWith(NOTE)).toBe(true);
    for (const line of SLIP_LINES) expect(caption).toContain(line);
    expect(caption.endsWith("… (caption truncated)")).toBe(true);
  });

  it("releases the in-flight flag on early return: a retry after harness-fail re-runs the pipeline", async () => {
    runTop39PipelineMock.mockResolvedValue({
      harnessFailed: true,
      harness: { checks: [{ code: "V-X", ok: false }], quarantine: [] },
    });
    const writeSpy = vi.spyOn(process.stdout, "write").mockImplementation(() => true);
    try {
      await sendDailyFixtureReport();
      await sendDailyFixtureReport();
      expect(runTop39PipelineMock).toHaveBeenCalledTimes(2);
      expect(writeSpy.mock.calls.map((c) => String(c[0])).join("")).not.toContain(
        "already running"
      );
    } finally {
      writeSpy.mockRestore();
    }
  });
});

/** [2026-11-22 harness-fail leak] A harness FAIL used to ship the rendered
 *  "withheld card" as a document, and that page still carried every slip and
 *  booking code (message 2700). A FAIL now sends ONE short text notice and no
 *  document, whatever the pipeline result carries. */
describe("[2026-11-22] a harness FAIL sends no board document", () => {
  beforeEach(() => {
    heartbeat = {};
    lakeFreshForToday = true;
    writeHeartbeatCallOrder = [];
    sendTelegramTextMock.mockClear();
    sendTelegramDocumentMock.mockReset();
    sendTelegramDocumentMock.mockResolvedValue(true);
    runPythonScriptMock.mockClear();
    generateAndWriteFixtureWorkbookMock.mockReset();
    runTop39PipelineMock.mockReset();
  });

  const CODES = ["Y780P4", "KQKFZB", "G3L2VY"];
  const failingResult = (htmlPath: string | null) => ({
    harnessFailed: true,
    htmlPath,
    htmlPartPaths: htmlPath ? [htmlPath] : [],
    // what a booked day's caption looks like — must never reach the notice
    caption: `40 picks today\n${CODES.map((c) => `🎟 Stats Best 40 — ${c}`).join("\n")}`,
    harness: {
      checks: [
        {
          code: "V-1-HFPTS",
          ok: false,
          scope: "board",
          detail: "v6 p_comb 0.778 is not the row's corrected chance p_cal 0.986 for A|B",
        },
        { code: "V-1-HFPTS", ok: false, scope: "board", detail: "second row" },
        { code: "V1-TALLY", ok: false, scope: "board", detail: "0/40 exact-matched" },
        { code: "V2-STATUS", ok: true, scope: "board" },
      ],
      quarantine: [],
    },
  });

  it("FAIL with a rendered page on disk: no document, one text notice naming codes + count", async () => {
    runTop39PipelineMock.mockResolvedValue(
      failingResult(".tmp/reports/oracle-top39-bets-2026-07-15.html")
    );
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      await sendDailyFixtureReport();
    } finally {
      errSpy.mockRestore();
    }
    expect(sendTelegramDocumentMock).not.toHaveBeenCalled();
    expect(sendTelegramTextMock).toHaveBeenCalledTimes(1);
    const text = String(sendTelegramTextMock.mock.calls[0]?.[2]);
    expect(text).toContain("V-HARNESS FAIL");
    expect(text).toContain("WITHHELD");
    expect(text).toContain("3 failing check(s)");
    expect(text).toContain("V-1-HFPTS ×2, V1-TALLY");
    expect(text).toMatch(/\.tmp\/top39_withheld_\d{4}-\d{2}-\d{2}\.json/);
    expect(writeHeartbeatCallOrder).not.toContain("fixtureReportWithheldDelivered");
    expect(writeHeartbeatCallOrder).not.toContain("fixtureReportDelivered");
    // Still retryable: the placeholder keeps the hourly back-online trigger alive.
    expect(heartbeat.fixtureReportPlaceholder).toMatchObject({ reason: "harness-fail" });
  });

  it("the notice never leaks a booking code or slip line", async () => {
    runTop39PipelineMock.mockResolvedValue(
      failingResult(".tmp/reports/oracle-top39-bets-2026-07-15.html")
    );
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      await sendDailyFixtureReport();
    } finally {
      errSpy.mockRestore();
    }
    const text = String(sendTelegramTextMock.mock.calls[0]?.[2]);
    for (const code of CODES) expect(text).not.toContain(code);
    expect(text).not.toContain("🎟");
    expect(text.length).toBeLessThan(4096);
  });

  it("a retry of the same failed day sends no second notice (placeholder dedupe)", async () => {
    runTop39PipelineMock.mockResolvedValue(
      failingResult(".tmp/reports/oracle-top39-bets-2026-07-15.html")
    );
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      await sendDailyFixtureReport();
      await sendDailyFixtureReport();
    } finally {
      errSpy.mockRestore();
    }
    expect(runTop39PipelineMock).toHaveBeenCalledTimes(2);
    expect(sendTelegramTextMock).toHaveBeenCalledTimes(1);
    expect(sendTelegramDocumentMock).not.toHaveBeenCalled();
  });

  it("PASS still delivers the board document", async () => {
    runTop39PipelineMock.mockResolvedValue({
      htmlPath: "does-not-exist.html",
      caption: "39 picks today",
      boardPreserved: false,
      selectedCount: 39,
      viableCount: 61,
      harnessFailed: false,
    });
    await sendDailyFixtureReport();
    expect(sendTelegramDocumentMock).toHaveBeenCalledTimes(1);
    expect(String(sendTelegramTextMock.mock.calls[0]?.[2] ?? "")).not.toContain("V-HARNESS FAIL");
  });

  it("sends the text alert when no page was rendered either", async () => {
    runTop39PipelineMock.mockResolvedValue({
      harnessFailed: true,
      htmlPath: null,
      harness: { checks: [{ code: "V2-STATUS", ok: false, scope: "board" }], quarantine: [] },
    });
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      await sendDailyFixtureReport();
    } finally {
      errSpy.mockRestore();
    }
    expect(sendTelegramDocumentMock).not.toHaveBeenCalled();
    expect(sendTelegramTextMock).toHaveBeenCalledTimes(1);
    expect(String(sendTelegramTextMock.mock.calls[0]?.[2])).toContain("V-HARNESS FAIL");
  });
});

describe("[2026-10-25] lastBatch has one author (healLastBatchFromLedger)", () => {
  const delivery = [{ at: "2026-07-15T06:40:00Z", subject: "oracle-top39-bets-2026-07-15.html" }];

  it("stamps nothing when the ledger holds no delivery for the day", () => {
    const stamps: Array<Record<string, unknown>> = [];
    expect(
      healLastBatchFromLedger("2026-07-15", {
        ledgerRecordsForToday: () => [],
        lastBatchAt: () => undefined,
        stamp: (d) => stamps.push(d),
      })
    ).toBe(false);
    expect(stamps).toEqual([]);
  });

  it("heals a stale stamp (the frozen 2026-10-23 value) from a ledger delivery", () => {
    const stamps: Array<Record<string, unknown>> = [];
    expect(
      healLastBatchFromLedger("2026-07-15", {
        ledgerRecordsForToday: () => delivery,
        lastBatchAt: () => "2026-10-23T06:51:42Z",
        stamp: (d) => stamps.push(d),
      })
    ).toBe(true);
    expect(stamps).toHaveLength(1);
    expect(stamps[0]).toMatchObject({ trigger: "reconcile", date: "2026-07-15", records: 1 });
  });

  it("never rewrites a stamp that already covers today", () => {
    const stamps: Array<Record<string, unknown>> = [];
    expect(
      healLastBatchFromLedger("2026-07-15", {
        ledgerRecordsForToday: () => delivery,
        lastBatchAt: () => "2026-07-15T06:51:42Z",
        stamp: (d) => stamps.push(d),
      })
    ).toBe(false);
    expect(stamps).toEqual([]);
  });
});

describe("truncateCaption / preservedCaptionHead (Telegram 1024-char caption limit)", () => {
  it("passes a short caption through untouched", () => {
    expect(truncateCaption("short")).toBe("short");
  });

  it("is always within 1024 chars (the old marker pushed it past the limit)", () => {
    const out = truncateCaption("a".repeat(5000));
    expect(out.length).toBeLessThanOrEqual(1024);
    expect(out.endsWith("… (caption truncated)")).toBe(true);
  });

  it("never splits a surrogate pair (emoji) at the cut point", () => {
    // ASCII pad + emoji pairs: depending on pad, the naive cut lands inside a pair.
    for (const pad of [0, 1]) {
      const out = truncateCaption(`${"a".repeat(1000 + pad)}${"🎟".repeat(40)}`);
      expect(out.length).toBeLessThanOrEqual(1024);
      // A lone surrogate would make encodeURIComponent throw.
      expect(() => encodeURIComponent(out)).not.toThrow();
    }
  });

  it("with keepHead, truncates the body and never the note", () => {
    const note = "Board preserved (2026-07-15): kept.";
    const caption = `${note}\n\n${"body line\n".repeat(200)}🎟 Full Board — CODE1`;
    const out = truncateCaption(caption, preservedCaptionHead(caption));
    expect(out.length).toBeLessThanOrEqual(1024);
    expect(out.startsWith(note)).toBe(true);
    expect(out).toContain("🎟 Full Board — CODE1");
    expect(() => encodeURIComponent(out)).not.toThrow();
  });

  it("preservedCaptionHead returns the first paragraph (the note)", () => {
    expect(preservedCaptionHead("NOTE\n\nbody\nmore")).toBe("NOTE");
    expect(preservedCaptionHead("NOTE only")).toBe("NOTE only");
  });
});

/** [2026-10-21 owner-approved re-delivery] The daily-delivered guard is what
 *  stopped the 10x duplicate-send incident, so the override must be explicit,
 *  once, and loud: `--force-redeliver` is the ONLY caller that passes
 *  `{ forceRedeliver: true }`, and the cron path can never reach it. These two
 *  tests pin both halves — a delivered day still short-circuits without the
 *  option, and re-runs the pipeline exactly once with it. */
describe("sendDailyFixtureReport — --force-redeliver override", () => {
  let clockMs = Date.now();
  beforeEach(() => {
    clockMs += 31 * 60 * 1000;
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(clockMs);
    heartbeat = { fixtureReportDelivered: { date: "2026-07-15" } };
    writeHeartbeatCallOrder = [];
    sendTelegramTextMock.mockClear();
    sendTelegramDocumentMock.mockReset();
    sendTelegramDocumentMock.mockResolvedValue(true);
    runTop39PipelineMock.mockReset();
    runTop39PipelineMock.mockResolvedValue({
      htmlPath: "does-not-exist.html",
      caption: "🎟 Full Board (12) — ABC123",
      boardPreserved: false,
      selectedCount: 12,
      viableCount: 61,
      harnessFailed: false,
    });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("still short-circuits a day that already delivered when the flag is absent", async () => {
    await sendDailyFixtureReport();
    expect(runTop39PipelineMock).not.toHaveBeenCalled();
    expect(sendTelegramDocumentMock).not.toHaveBeenCalled();
  });

  it("refuses the forced override when no reason is given", async () => {
    await sendDailyFixtureReport({ forceRedeliver: true });
    expect(runTop39PipelineMock).not.toHaveBeenCalled();
    expect(sendTelegramDocumentMock).not.toHaveBeenCalled();
  });

  it("refuses a stub reason — a reason is a sentence, not a keypress", async () => {
    await sendDailyFixtureReport({ forceRedeliver: true, redeliveryReason: "fix" });
    expect(runTop39PipelineMock).not.toHaveBeenCalled();
  });

  it("re-runs the pipeline and re-delivers when the owner forces it with a reason", async () => {
    await sendDailyFixtureReport({
      forceRedeliver: true,
      redeliveryReason: "corrected board after the evidence engine came back",
    });
    expect(runTop39PipelineMock).toHaveBeenCalledTimes(1);
    expect(sendTelegramDocumentMock).toHaveBeenCalledTimes(1);
    // the reason rides into the ledger call, so the record says WHY
    const opts = sendTelegramDocumentMock.mock.calls[0]?.[4] as {
      forceRedelivery?: boolean;
      redeliveryReason?: string | null;
    };
    expect(opts.forceRedelivery).toBe(true);
    expect(opts.redeliveryReason).toContain("corrected board");
  });
});

describe("sendDailyFixtureReport — scrape-unreachable (2026-11-03 zero-fixture outage)", () => {
  /** Live evidence: 06:12 WAT 2026-11-03, every source unreachable
   *  (ERR_INTERNET_DISCONNECTED + getaddrinfo failed), 0 listing pages walked.
   *  The report read an empty sidecar as "zero fixtures", stamped the
   *  legitimate `no-fixtures` placeholder and told the owner "no SportyBet
   *  fixtures found" — which switched off the hourly follow-up, the 09:00
   *  heartbeat and the back-online acquisition for the rest of the day. The
   *  same scrape at 09:05 WAT returned 172 events. */
  beforeEach(() => {
    heartbeat = {};
    lakeFreshForToday = true;
    writeHeartbeatCallOrder = [];
    sendTelegramTextMock.mockClear();
    sendTelegramDocumentMock.mockClear();
    generateAndWriteFixtureWorkbookMock.mockReset();
    // The --force-redeliver suite above leaves a resolved pipeline + a ledger
    // that says "delivered"; neither may leak into these cases.
    runTop39PipelineMock.mockReset();
    readLedgerMock.mockReturnValue({ version: 1, records: [] });
  });

  it("does NOT stamp no-fixtures when the scrape could not reach the source", async () => {
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);
    const errWriteSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);

    await sendDailyFixtureReport({}, { acquisitionStatus: () => "unreachable" });

    expect(heartbeat.fixtureReportPlaceholder).toEqual({
      date: "2026-07-15",
      reason: "scrape-unreachable",
    });
    // The owner is told the truth: retrying, NOT an empty match day.
    expect(sendTelegramTextMock).toHaveBeenCalledTimes(1);
    const text = String(sendTelegramTextMock.mock.calls[0]?.[2]);
    expect(text).toContain("could not reach the source");
    expect(text).toContain("NOT an empty match day");
    expect(text).not.toContain("no SportyBet fixtures found");
    expect(errWriteSpy.mock.calls.map((c) => String(c[0])).join("")).toContain(
      "NOT stamping no-fixtures"
    );
    errWriteSpy.mockRestore();
  });

  it("still stamps no-fixtures when the scrape looked and the day is genuinely empty", async () => {
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);

    await sendDailyFixtureReport({}, { acquisitionStatus: () => "empty" });

    expect(heartbeat.fixtureReportPlaceholder).toEqual({
      date: "2026-07-15",
      reason: "no-fixtures",
    });
    expect(String(sendTelegramTextMock.mock.calls[0]?.[2])).toContain(
      "no SportyBet fixtures found for 2026-07-15"
    );
  });

  it("keeps the old behaviour when the sidecar carries no verdict (unknown)", async () => {
    // A producer older than 2026-11-03 does not stamp acquisitionStatus; it must
    // not be able to block delivery, so `unknown` falls through to no-fixtures.
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);

    await sendDailyFixtureReport({}, { acquisitionStatus: () => "unknown" });

    expect(heartbeat.fixtureReportPlaceholder?.reason).toBe("no-fixtures");
  });

  it("notices the unreachable state only once per day, but never marks the day settled", async () => {
    generateAndWriteFixtureWorkbookMock.mockResolvedValue(null);

    await sendDailyFixtureReport({}, { acquisitionStatus: () => "unreachable" });
    await sendDailyFixtureReport({}, { acquisitionStatus: () => "unreachable" });

    expect(sendTelegramTextMock).toHaveBeenCalledTimes(1); // no spam
    // ...and the reason is the retryable one, so index.ts's `suppressedToday`
    // (which only honours "no-fixtures") still retries the report all day.
    expect(heartbeat.fixtureReportPlaceholder?.reason).toBe("scrape-unreachable");
  });
});

describe("readAcquisitionStatus — sidecar verdict (2026-11-03)", () => {
  let dir = "";
  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), "acq-status-"));
  });
  afterEach(() => rmSync(dir, { recursive: true, force: true }));

  const write = (name: string, payload: unknown): string => {
    const p = join(dir, name);
    writeFileSync(p, JSON.stringify(payload));
    return p;
  };

  const sidecar = (date: string, coverage: Record<string, unknown>) => ({
    date,
    scraped_at: "2026-11-03T05:12:50Z",
    events: [],
    coverage,
  });

  it("reads the verdict the producer stamped", () => {
    const p = write("a.json", sidecar("2026-11-03", { acquisitionStatus: "unreachable" }));
    expect(readAcquisitionStatus(p, "2026-11-03")).toBe("unreachable");
    const q = write("b.json", sidecar("2026-11-03", { acquisitionStatus: "ok" }));
    expect(readAcquisitionStatus(q, "2026-11-03")).toBe("ok");
  });

  it("refuses to let a stale sidecar speak for today", () => {
    const p = write("c.json", sidecar("2026-11-02", { acquisitionStatus: "unreachable" }));
    expect(readAcquisitionStatus(p, "2026-11-03")).toBe("unknown");
  });

  it("returns unknown for a missing sidecar, no coverage block, or an old producer", () => {
    expect(readAcquisitionStatus(join(dir, "missing.json"), "2026-11-03")).toBe("unknown");
    const noCov = write("d.json", { date: "2026-11-03", events: [] });
    expect(readAcquisitionStatus(noCov, "2026-11-03")).toBe("unknown");
    const oldProducer = write("e.json", sidecar("2026-11-03", { eventsForDate: 0 }));
    expect(readAcquisitionStatus(oldProducer, "2026-11-03")).toBe("unknown");
  });
});
