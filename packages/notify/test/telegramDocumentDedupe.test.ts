import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ledgerPath, readLedger } from "../src/deliveryLedger.js";
import { sendTelegramDocument } from "../src/telegramDocument.js";

/** [v2-P1 F-03] The document path consults the persistent ledger: the second
 *  send of identical bytes for the same date never touches the network. */

const httpsRequestMock = vi.fn();
vi.mock("node:https", () => ({
  request: (...args: unknown[]) => httpsRequestMock(...args),
}));

const noSleep = async () => {};

let dir: string;
let filePath: string;
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "oracle-doc-dedupe-"));
  filePath = join(dir, "oracle-top39-bets-2026-09-30.html");
  await writeFile(filePath, "<html>canonical</html>", "utf8");
  process.env.ORACLE_DELIVERY_LEDGER_FILE = join(dir, "ledger.json");
  fetchMock = vi.fn();
  httpsRequestMock.mockReset();
  httpsRequestMock.mockImplementation(() => {
    throw new Error("https path not expected in this test");
  });
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockResolvedValue({
    ok: true,
    status: 200,
    headers: { get: () => null },
  });
});

afterEach(async () => {
  vi.unstubAllGlobals();
  delete process.env.ORACLE_DELIVERY_LEDGER_FILE;
  await rm(dir, { recursive: true, force: true });
});

describe("sendTelegramDocument ledger dedupe", () => {
  it("second identical send is a ledger-skip (fetch called once)", async () => {
    const opts = { sleep: noSleep, deliveryDate: "2026-09-30", ledgerRoot: dir };
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", opts)).toBe(true);
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", opts)).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  // [2026-10-21 owner ruling #3] A date is write-once. This test used to assert
  // that different bytes for the same date sailed through — that is exactly how
  // 2026-10-21 shipped two boards (164 KB at 10:34, 513 KB at 16:49) with no
  // record of why. A re-render is now a second delivery: refused unless the
  // caller says --force-redeliver AND writes a reason.
  it("a different board for an already-delivered date is refused (fetch called once)", async () => {
    const opts = { sleep: noSleep, deliveryDate: "2026-09-30", ledgerRoot: dir };
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", opts)).toBe(true);
    await writeFile(filePath, "<html>canonical changed</html>", "utf8");
    // true, not false: the date IS delivered. The refusal is not a delivery
    // failure, so hourly retries must not treat it as one.
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", opts)).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("--force-redeliver alone is refused: a reason is required", async () => {
    const opts = { sleep: noSleep, deliveryDate: "2026-09-30", ledgerRoot: dir };
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", opts)).toBe(true);
    await writeFile(filePath, "<html>canonical changed</html>", "utf8");
    expect(
      await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", {
        ...opts,
        forceRedelivery: true,
        redeliveryReason: "too short",
      })
    ).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("a forced re-delivery with a written reason sends the second board and records why", async () => {
    const opts = { sleep: noSleep, deliveryDate: "2026-09-30", ledgerRoot: dir };
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", opts)).toBe(true);
    const first = readLedger(ledgerPath(dir)).records.at(-1);
    await writeFile(filePath, "<html>canonical changed</html>", "utf8");
    expect(
      await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", {
        ...opts,
        forceRedelivery: true,
        redeliveryReason: "engine rerun after the corner audit fix",
      })
    ).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    // The ledger must answer "who re-sent this, and why" a month later.
    const records = readLedger(ledgerPath(dir)).records.filter((r) => r.date === "2026-09-30");
    expect(records).toHaveLength(2);
    expect(records.at(-1)?.reason).toBe("engine rerun after the corner audit fix");
    expect(records.at(-1)?.redeliveredFrom).toBe(first?.contentHash);
  });

  // [2026-10-25] A harness-blocked board ships as a `notice`: the owner gets a
  // document, and the day's single `document` slot stays free for a later retry
  // that produces a real board. Without the separate slot the notice would
  // permanently occupy the date and a healthy re-run could never deliver.
  it("a notice does not consume the date's document slot", async () => {
    const notice = {
      sleep: noSleep,
      deliveryDate: "2026-09-30",
      ledgerRoot: dir,
      ledgerKind: "notice" as const,
    };
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "withheld", notice)).toBe(true);
    // The canonical board for the same date still goes out...
    expect(
      await sendTelegramDocument("TOKEN", "CHAT", filePath, "board", {
        sleep: noSleep,
        deliveryDate: "2026-09-30",
        ledgerRoot: dir,
      })
    ).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    // ...and a second notice is deduped, not re-sent.
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "withheld again", notice)).toBe(
      true
    );
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const kinds = readLedger(ledgerPath(dir)).records.map((r) => r.kind);
    expect(kinds).toContain("notice");
    expect(kinds).toContain("document");
  });

  it("same bytes on a different date send again", async () => {
    expect(
      await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", {
        sleep: noSleep,
        deliveryDate: "2026-09-30",
        ledgerRoot: dir,
      })
    ).toBe(true);
    expect(
      await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", {
        sleep: noSleep,
        deliveryDate: "2026-10-01",
        ledgerRoot: dir,
      })
    ).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("non-canonical fixtures-markets files are refused without network and report NON-delivery", async () => {
    const legacy = join(dir, "oracle-fixtures-markets-2026-09-30.html");
    await writeFile(legacy, "<html>legacy</html>", "utf8");
    // Returns false (NOT true): nothing was sent, so the caller must not count
    // this file as a delivered leg of the day (2026-10-01 silent-non-delivery
    // trap — a refusal that returned true falsely stamped the day delivered and
    // suppressed every hourly retry).
    expect(
      await sendTelegramDocument("TOKEN", "CHAT", legacy, "cap", {
        sleep: noSleep,
        deliveryDate: "2026-09-30",
        ledgerRoot: dir,
      })
    ).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
