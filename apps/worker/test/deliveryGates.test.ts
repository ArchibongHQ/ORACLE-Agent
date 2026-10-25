/** [2026-10-03 delivery hardening] Unit tests for the fail-closed send gates:
 *  the QC hash gate (stale-QC blocks the send), the oversize gzip fallback,
 *  and the bounded in-flight lease. The 2026-10-03 card was re-rendered to
 *  14.4MB after its 12:40 QC — these gates are what stop that shape of day
 *  from shipping an uncertified artifact or wedging every retry.
 *
 *  workerContext.js is mocked with ROOT pointed at a fresh tmp dir so
 *  verifyQcMatches reads fixture QC files the test itself writes — never the
 *  live .tmp. @oracle/runtime, @oracle/notify and @oracle/storage are stubbed
 *  purely to satisfy dailyAcquisition.ts's import graph (none of their code
 *  runs on these paths). */
import { createHash } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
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

vi.mock("@oracle/notify", () => ({
  sendTelegramText: vi.fn(),
  sendTelegramDocument: vi.fn(),
  // dailyAcquisition.ts also imports the ledger readers (2026-10-14
  // ledger/heartbeat reconciliation) — stubbed like the senders above since
  // none of their code runs on these paths.
  ledgerPath: vi.fn(),
  readLedger: vi.fn().mockReturnValue({ version: 1, records: [] }),
}));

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

import {
  FIXTURE_REPORT_LEASE_MS,
  gzipOversizeLocal,
  shouldReclaimFixtureReportLease,
  verifyQcMatches,
  WORKER_SEND_CAP_BYTES,
} from "../src/dailyAcquisition.js";

beforeEach(() => {
  ROOT_DIR = mkdtempSync(join(tmpdir(), "gates-"));
});

afterEach(() => {
  vi.restoreAllMocks();
});

function writeReportFiles(date: string, htmlBytes: Buffer, qcSha: string | null): string {
  const dir = join(ROOT_DIR, ".tmp", "reports");
  mkdirSync(dir, { recursive: true });
  const htmlPath = join(dir, `oracle-top39-bets-${date}.html`);
  writeFileSync(htmlPath, htmlBytes);
  if (qcSha !== null) {
    writeFileSync(
      join(dir, `oracle-top39-qc-${date}.json`),
      JSON.stringify({ date, artifactSha256: qcSha, artifactBytes: htmlBytes.length })
    );
  }
  return htmlPath;
}

describe("verifyQcMatches — stale-QC gate", () => {
  it("passes when the QC sha matches the file", () => {
    const html = Buffer.from("<html>today</html>");
    const sha = createHash("sha256").update(html).digest("hex");
    const htmlPath = writeReportFiles("2099-01-01", html, sha);
    expect(verifyQcMatches(htmlPath, "2099-01-01")).toBe(true);
  });

  it("blocks when the file was re-rendered after QC (2026-10-03 shape)", () => {
    const html = Buffer.from("<html>re-rendered-bigger</html>");
    const staleSha = createHash("sha256").update(Buffer.from("<html>old</html>")).digest("hex");
    const htmlPath = writeReportFiles("2099-01-02", html, staleSha);
    expect(verifyQcMatches(htmlPath, "2099-01-02")).toBe(false);
  });

  it("passes through (loud, not blocking) when no QC file exists", () => {
    const htmlPath = writeReportFiles("2099-01-03", Buffer.from("<html>x</html>"), null);
    expect(verifyQcMatches(htmlPath, "2099-01-03")).toBe(true);
  });
});

describe("gzipOversizeLocal — worker-side zip fallback", () => {
  it("passes small files through untouched", () => {
    const htmlPath = writeReportFiles("2099-01-04", Buffer.from("<html>small</html>"), null);
    expect(gzipOversizeLocal(htmlPath)).toBe(htmlPath);
  });

  it("gzips oversize parts and round-trips the bytes", () => {
    const htmlPath = writeReportFiles("2099-01-05", Buffer.alloc(51 * 1024 * 1024, 0x30), null);
    const out = gzipOversizeLocal(htmlPath);
    expect(out).toBe(`${htmlPath}.gz`);
    expect(gunzipSync(readFileSync(out)).length).toBe(51 * 1024 * 1024);
  });
});

describe("in-flight lease", () => {
  it("[2026-10-25] the lease outlives the engine's own budget", () => {
    // The engine budget scales with the card up to ENGINE_PYTHON_TIMEOUT_CEILING_MS
    // (45 min). A lease shorter than that reclaims a report that is legitimately
    // still running the engine and starts a second one on the same sidecar.
    expect(FIXTURE_REPORT_LEASE_MS).toBe(45 * 60 * 1000 + 10 * 60 * 1000);
    expect(FIXTURE_REPORT_LEASE_MS).toBeGreaterThan(45 * 60 * 1000);
  });

  it("reclaims only past the lease", () => {
    const now = 1_000_000_000;
    expect(shouldReclaimFixtureReportLease(now - (FIXTURE_REPORT_LEASE_MS - 60_000), now)).toBe(
      false
    );
    expect(shouldReclaimFixtureReportLease(now - (FIXTURE_REPORT_LEASE_MS + 60_000), now)).toBe(
      true
    );
  });

  it("pins the worker send cap at the 50MB Telegram cap", () => {
    expect(WORKER_SEND_CAP_BYTES).toBe(50 * 1024 * 1024);
  });
});
