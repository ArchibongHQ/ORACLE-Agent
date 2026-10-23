/** [Phase 5, scrape-triggered batch] unifiedBatch.ts consolidates three
 *  previously-duplicated call sites (09:35 WAT cron, the back-online hourly
 *  check, and the new scrape-complete hook) into one in-flight-guarded,
 *  freshness-gated entry point. These tests prove the two properties that
 *  actually matter for a shared entry point three independent triggers can
 *  all reach: (a) a second concurrent caller never starts a duplicate run
 *  (dedupe), and (b) a caller that arrives once today's batch already
 *  completed is a fast no-op (freshness), never a redundant re-run.
 *
 *  [issue #2] The unified-batch body is now the oracle-bet-candidates flow
 *  (Output A + Output B) — the tests mock runOracleBetCandidatesBatch instead
 *  of the legacy runDailyBatch/runGoalsBatch pair. */
import { beforeEach, describe, expect, it, vi } from "vitest";

let lastBatch: { at?: string } | undefined;

// [2026-10-22 audit R6] The card gate reads the day's partition, so this file
// must not reach the developer's REAL lake: a 116-event lake present on disk
// changed this suite's timing (and would make it pass or fail by machine).
// Knobs, not fixtures: each test states whether a partition exists and how big
// it is, and every other @oracle/runtime export stays real.
let partitionExists = false;
let partitionEvents = 0;
vi.mock("@oracle/runtime", async (importOriginal) => {
  const real = await importOriginal<typeof import("@oracle/runtime")>();
  return {
    ...real,
    fixturesPartitionExists: () => partitionExists,
    loadDailyFixtures: async () => ({
      events: Array.from({ length: partitionEvents }, () => ({})),
    }),
  };
});

// A partial mock: readLastBatch/watDateString are stubbed for determinism, but
// everything else (cardSizeVerdict, writeHeartbeat, runPythonScript) stays the
// REAL implementation. [2026-10-22 audit R6] A hand-written stand-in for
// cardSizeVerdict would duplicate the 100-event threshold here and drift.
vi.mock("../src/workerUtils.js", async (importOriginal) => {
  const real = await importOriginal<typeof import("../src/workerUtils.js")>();
  return {
    ...real,
    readLastBatch: () => lastBatch,
    watDateString: (d: Date = new Date()) => d.toISOString().slice(0, 10),
  };
});

// awaitAcquireDailyJobOrTimeout is a no-op here (no acquire job is ever
// tracked in these tests) — real behavior is covered by acquireChain.test.ts
// and dailyAcquisition.test.ts's own fixture-report@enriched-followup suite;
// this file only needs it to resolve immediately so runUnifiedBatchOnce's
// own sequencing/dedupe/freshness logic is what's under test here.
vi.mock("../src/dailyAcquisition.js", async (importOriginal) => {
  const real = await importOriginal<typeof import("../src/dailyAcquisition.js")>();
  return {
    ...real,
    ACQUIRE_CHAIN_TIMEOUT_MS: 80 * 60 * 1000,
    awaitAcquireDailyJobOrTimeout: () => Promise.resolve(),
  };
});

const runOracleBetCandidatesMock = vi.fn().mockResolvedValue(undefined);
vi.mock("../src/oracleBetCandidates.js", () => ({
  runOracleBetCandidatesBatch: (...args: unknown[]) => runOracleBetCandidatesMock(...args),
}));

const { runUnifiedBatchOnce, isDailyBatchFreshForToday, _resetUnifiedBatch } = await import(
  "../src/unifiedBatch.js"
);

describe("runUnifiedBatchOnce", () => {
  beforeEach(() => {
    lastBatch = undefined;
    partitionExists = false; // R6 gate inert unless a test asks for it
    partitionEvents = 0;
    delete process.env.ORACLE_ALLOW_SMALL_CARD;
    runOracleBetCandidatesMock.mockClear();
    _resetUnifiedBatch();
  });

  it("runs the oracle-bet-candidates flow when nothing has run today", async () => {
    await runUnifiedBatchOnce("cron");
    expect(runOracleBetCandidatesMock).toHaveBeenCalledTimes(1);
  });

  it("dedupes racing triggers — a second caller while the first is still in flight awaits the SAME run, never starts a duplicate", async () => {
    let resolveRun!: () => void;
    runOracleBetCandidatesMock.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          resolveRun = resolve;
        })
    );

    const first = runUnifiedBatchOnce("scrape-complete");
    // [R6] Wait until the run has actually STARTED (the card gate in front of
    // the batch body is async) rather than assuming one microtask is enough.
    while (runOracleBetCandidatesMock.mock.calls.length === 0) await Promise.resolve();
    const second = runUnifiedBatchOnce("cron");

    resolveRun();
    await Promise.all([first, second]);

    // Exactly one real run happened, not two — the racing "cron" trigger
    // observed the "scrape-complete" trigger's in-flight promise instead of
    // starting its own.
    expect(runOracleBetCandidatesMock).toHaveBeenCalledTimes(1);
  });

  it("is a fast no-op when today's batch already completed (freshness check), even for a later trigger", async () => {
    lastBatch = { at: new Date().toISOString() };

    await runUnifiedBatchOnce("back-online");

    expect(runOracleBetCandidatesMock).not.toHaveBeenCalled();
  });

  it("re-reads the heartbeat fresh on every call — a run that completes between two triggers makes the SECOND one a no-op, not the first", async () => {
    // First call: nothing fresh yet, runs for real and (in this fake) never
    // itself updates the heartbeat file (that's the batch's own job in
    // production, not unifiedBatch's) — so this test drives the freshness
    // transition explicitly instead, proving the read genuinely happens
    // per-call rather than being cached from the first invocation.
    await runUnifiedBatchOnce("scrape-complete");
    expect(runOracleBetCandidatesMock).toHaveBeenCalledTimes(1);

    lastBatch = { at: new Date().toISOString() };
    await runUnifiedBatchOnce("cron");

    expect(runOracleBetCandidatesMock).toHaveBeenCalledTimes(1); // still 1, not 2
  });

  it("REFUSES a partial card: the 100-event gate stops the batch before analysis", async () => {
    // [2026-10-22 audit R6] A1's 16-event board was a broken scrape, not a thin
    // card, and nothing downstream said so. Named number, no analysis.
    partitionExists = true;
    partitionEvents = 16;

    await runUnifiedBatchOnce("cron");

    expect(runOracleBetCandidatesMock).not.toHaveBeenCalled();
  });

  it("runs on a full card and honours the ORACLE_ALLOW_SMALL_CARD override", async () => {
    partitionExists = true;
    partitionEvents = 116;
    await runUnifiedBatchOnce("cron");
    expect(runOracleBetCandidatesMock).toHaveBeenCalledTimes(1);

    _resetUnifiedBatch();
    runOracleBetCandidatesMock.mockClear();
    partitionEvents = 16;
    process.env.ORACLE_ALLOW_SMALL_CARD = "1";
    await runUnifiedBatchOnce("cron");
    expect(runOracleBetCandidatesMock).toHaveBeenCalledTimes(1);
  });

  it("does not gate when no partition exists — that is the acquire's own failure", async () => {
    partitionExists = false;
    await runUnifiedBatchOnce("cron");
    expect(runOracleBetCandidatesMock).toHaveBeenCalledTimes(1);
  });

  it("dedupes all THREE real trigger points racing simultaneously — only one real run, whichever arrives first wins", async () => {
    let resolveRun!: () => void;
    runOracleBetCandidatesMock.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          resolveRun = resolve;
        })
    );

    // Mirrors index.ts's real shape: scrape-complete fires first on a normal
    // morning, with cron and back-online racing in behind it.
    const scrapeComplete = runUnifiedBatchOnce("scrape-complete");
    while (runOracleBetCandidatesMock.mock.calls.length === 0) await Promise.resolve();
    const cron = runUnifiedBatchOnce("cron");
    const backOnline = runUnifiedBatchOnce("back-online");

    resolveRun();
    await Promise.all([scrapeComplete, cron, backOnline]);

    expect(runOracleBetCandidatesMock).toHaveBeenCalledTimes(1);
  });

  it("clears the in-flight guard even when the batch throws, so a later trigger can retry — and the rejection propagates to the original caller", async () => {
    const boom = new Error("oracle-bet-candidates exploded");
    runOracleBetCandidatesMock.mockRejectedValueOnce(boom);

    await expect(runUnifiedBatchOnce("scrape-complete")).rejects.toThrow(
      "oracle-bet-candidates exploded"
    );

    // Guard cleared — a later trigger (still same "day", heartbeat never
    // wrote since the mock never calls the real batch) retries for real
    // instead of hanging on a permanently-stuck in-flight promise.
    runOracleBetCandidatesMock.mockResolvedValueOnce(undefined);
    await runUnifiedBatchOnce("cron");
    expect(runOracleBetCandidatesMock).toHaveBeenCalledTimes(2);
  });
});

describe("isDailyBatchFreshForToday", () => {
  it("is false when lastBatchAt is undefined", () => {
    expect(isDailyBatchFreshForToday(undefined)).toBe(false);
  });

  it("is false when lastBatchAt is from a prior WAT date", () => {
    const yesterday = new Date(Date.now() - 25 * 60 * 60 * 1000).toISOString();
    expect(isDailyBatchFreshForToday(yesterday)).toBe(false);
  });

  it("is true for a recent same-day timestamp, false once older than the 20h window", () => {
    expect(isDailyBatchFreshForToday(new Date().toISOString())).toBe(true);
    const staleButSameDay = new Date(Date.now() - 21 * 60 * 60 * 1000).toISOString();
    // 21h ago may or may not be "today" depending on the current WAT clock
    // position — only assert the 20h-window boundary when it genuinely is
    // still today's date, otherwise the date-mismatch branch above already
    // covers the false case.
    if (staleButSameDay.slice(0, 10) === new Date().toISOString().slice(0, 10)) {
      expect(isDailyBatchFreshForToday(staleButSameDay)).toBe(false);
    }
  });
});
