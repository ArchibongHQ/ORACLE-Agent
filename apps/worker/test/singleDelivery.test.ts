/** [2026-09-13 — SINGLE-DELIVERY LAW regression]
 *  The goals supplement (sendGoalsSlip) previously pushed its picks to Telegram
 *  as TEXT via notifyAll → TelegramNotifier → sendMessage on every run, the
 *  second (unwanted) delivery on the daily path — the owner directive is that
 *  the ONE daily picks delivery is the HTML report document. This test pins the
 *  gate: sendGoalsSlip must NOT call notifyAll/buildNotifiers by default, and
 *  ONLY restore the text when ORACLE_ALLOW_PICKS_TEXT=on (debug/opt-in).
 *
 *  workerContext / goalsV3Pipeline / runtime / storage / notify are mocked
 *  (import-time side effects + heavy deps); workerUtils is imported REAL so the
 *  gate under test is the true allowPicksText() implementation, driven by
 *  process.env exactly as production reads it. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const notifyAllMock = vi.fn().mockResolvedValue(undefined);
const buildNotifiersMock = vi.fn().mockReturnValue([{ name: "telegram" }]);
vi.mock("@oracle/notify", () => ({
  buildAnalysisModelNote: vi.fn().mockReturnValue(null),
  buildNotifiers: (...args: unknown[]) => buildNotifiersMock(...args),
  GOALS_V3_RG_NOTE: "rg",
  notifyAll: (...args: unknown[]) => notifyAllMock(...args),
}));

// Type-only import in the SUT — erased at runtime, empty shape is enough.
vi.mock("@oracle/engine", () => ({}));

vi.mock("@oracle/runtime", () => ({
  enrichWithH2H: vi.fn(),
  enrichWithLineups: vi.fn(),
  enrichWithNewsIntelReport: vi.fn(),
  loadSportyBetIndex: vi.fn(),
  ORACLE_PRIORITY_LEAGUES: {},
  runAnalysis: vi.fn(),
  runGoalsFunnel: vi.fn(),
  selectGoalsAccumulator: vi.fn(),
  sidecarKey: vi.fn(),
  writeGoalsArtifact: vi.fn(),
}));

vi.mock("@oracle/storage", () => ({
  MemoryAdapter: class {},
}));

vi.mock("../src/workerContext.js", () => ({
  ANALYSIS_CHUNK_SIZE: 20,
  config: { goalsMinConfidence: 0.5, goalsMinImplied: 0.5, goalsTargetLegs: 5 },
  env: {},
  goalsV3Config: { enabled: false },
  PYTHON_BIN: "python",
  ROOT: ".",
  STORE_PATH: ".tmp/oracle-store",
}));

// Mutual import — goalsAccumulator ↔ goalsV3Pipeline. Stub the v3 entry so the
// module graph loads without pulling the real goals pipeline in.
vi.mock("../src/goalsV3Pipeline.js", () => ({
  runGoalsBatchV3: vi.fn(),
}));

// workerUtils imported REAL (allowPicksText is the code under verification) but
// the subprocess/heartbeat/file helpers are stubbed — unit test, no side effects.
vi.mock("../src/workerUtils.js", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    mergeBatchChunks: vi.fn(),
    runPythonScript: vi.fn(),
    writeHeartbeat: vi.fn(),
  };
});

const { sendGoalsSlip } = await import("../src/goalsAccumulator.js");

describe("SINGLE-DELIVERY LAW — sendGoalsSlip picks text", () => {
  const OLD_ENV = process.env;

  beforeEach(() => {
    process.env = { ...OLD_ENV };
    delete process.env.ORACLE_ALLOW_PICKS_TEXT;
    notifyAllMock.mockClear();
    buildNotifiersMock.mockClear();
  });

  afterEach(() => {
    process.env = OLD_ENV;
  });

  it("does NOT push picks to Telegram as text by default (HTML report is the one daily delivery)", async () => {
    const summary = await sendGoalsSlip([], "GOALS — test", "2026-09-13", 0, 0, 0, 0, "goals-test");

    expect(notifyAllMock).not.toHaveBeenCalled();
    expect(buildNotifiersMock).not.toHaveBeenCalled();
    expect(summary.actionable).toEqual([]);
  });

  it("restores the legacy Telegram text ONLY when ORACLE_ALLOW_PICKS_TEXT=on", async () => {
    process.env.ORACLE_ALLOW_PICKS_TEXT = "on";

    await sendGoalsSlip([], "GOALS — test", "2026-09-13", 0, 0, 0, 0, "goals-test");

    expect(buildNotifiersMock).toHaveBeenCalledTimes(1);
    expect(notifyAllMock).toHaveBeenCalledTimes(1);
  });
});
