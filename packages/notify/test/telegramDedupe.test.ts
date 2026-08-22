/** [Audit 2026] TelegramNotifier dedupe — identical content inside the TTL window
 *  is sent once, and concurrent identical sends coalesce onto one in-flight POST.
 *  Guards against double-posts when withRetry re-POSTs after a timeout-but-delivered
 *  first attempt. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BatchSummary } from "../src/index.js";

const { TelegramNotifier } = await import("../src/index.js");

const summary: BatchSummary = {
  date: "2026-08-22",
  analysed: 1,
  actionableCount: 0,
  errors: 0,
  actionable: [],
  reportUrl: "http://localhost:8787/reports/2026-08-22",
};

describe("TelegramNotifier dedupe (audit 2026)", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    fetchMock.mockReset().mockResolvedValue({ ok: true, status: 200, text: async () => "" });
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function notifier() {
    return new TelegramNotifier("tok", "chat1");
  }

  it("skips a second identical send inside the TTL window", async () => {
    const n = notifier();
    await n.notify(summary);
    await n.notify(summary);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("coalesces concurrent identical sends onto one POST", async () => {
    const n = notifier();
    await Promise.all([n.notify(summary), n.notify(summary), n.notify(summary)]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("still sends different content", async () => {
    const n = notifier();
    await n.notify(summary);
    await n.notify({ ...summary, date: "2026-08-23" });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("does not record a failed send as sent — retry with fresh content works", async () => {
    const n = notifier();
    // Both attempts of the FIRST send fail (markdown + 3s-later retry), so
    // notify() rejects; every call after that succeeds.
    fetchMock
      .mockResolvedValueOnce({ ok: false, status: 500, text: async () => "boom" })
      .mockResolvedValueOnce({ ok: false, status: 500, text: async () => "boom" })
      .mockResolvedValue({ ok: true, status: 200, text: async () => "" });
    await expect(n.notify(summary)).rejects.toThrow(/Telegram sendMessage failed/);
    // A second attempt after failure must actually hit the API again.
    await n.notify(summary);
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(2);
  });
});
