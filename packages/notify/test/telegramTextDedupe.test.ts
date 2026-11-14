/** [audit F-G + improvement 5] Restart semantics for the booking-code text:
 *  a code-carrying summary delivered by one notifier instance ("process 1")
 *  must be refused by a FRESH instance ("process 2", empty in-memory dedupe)
 *  sharing only the ledger file. Summaries without codes always send. */
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BatchSummary } from "../src/index.js";
import { telegramOk } from "./telegramMock.js";

const { TelegramNotifier } = await import("../src/index.js");

const coded: BatchSummary = {
  date: "2026-09-30",
  analysed: 3,
  actionableCount: 3,
  errors: 0,
  actionable: [],
  bookingCodes: [{ label: "Full board (3 legs)", code: "ABC123", combinedOdds: 4.5 }],
};

const plain: BatchSummary = {
  date: "2026-09-30",
  analysed: 0,
  actionableCount: 0,
  errors: 0,
  actionable: [],
  alertText: "worker daemon silent",
};

describe("booking-code text ledger (restart-safe)", () => {
  let dir: string;
  const fetchMock = vi.fn();
  beforeEach(async () => {
    dir = await mkdtemp(join(tmpdir(), "oracle-text-ledger-"));
    process.env.ORACLE_DELIVERY_LEDGER_FILE = join(dir, "ledger.json");
    fetchMock.mockReset().mockResolvedValue(telegramOk(3));
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(async () => {
    vi.unstubAllGlobals();
    delete process.env.ORACLE_DELIVERY_LEDGER_FILE;
    await rm(dir, { recursive: true, force: true });
  });

  it("a fresh instance refuses today's already-delivered codes (fetch x1)", async () => {
    await new TelegramNotifier("tok", "chat1").notify(coded); // process 1
    await new TelegramNotifier("tok", "chat1").notify(coded); // process 2 (restart)
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("different date sends again", async () => {
    await new TelegramNotifier("tok", "chat1").notify(coded);
    await new TelegramNotifier("tok", "chat1").notify({ ...coded, date: "2026-10-01" });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("codeless summaries (alerts/replies) always send, never consult the ledger", async () => {
    const n = new TelegramNotifier("tok", "chat1");
    await n.notify(plain);
    await new TelegramNotifier("tok", "chat1").notify(plain);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
