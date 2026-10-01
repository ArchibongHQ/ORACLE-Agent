import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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

  it("different bytes send again (fetch called twice)", async () => {
    const opts = { sleep: noSleep, deliveryDate: "2026-09-30", ledgerRoot: dir };
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", opts)).toBe(true);
    await writeFile(filePath, "<html>canonical changed</html>", "utf8");
    expect(await sendTelegramDocument("TOKEN", "CHAT", filePath, "cap", opts)).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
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
