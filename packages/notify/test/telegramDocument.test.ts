import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mimeForFile, sendTelegramDocument, sendTelegramText } from "../src/telegramDocument.js";
import { telegramOk } from "./telegramMock.js";

/** [TODO-15] Both transports are stubbed: fetch via stubGlobal, node:https via
 *  vi.mock (the module-level `import { request as httpsRequest }` binding).
 *  Every send now retries, so a test must be able to see BOTH transports fail
 *  (or not) deterministically — a real https attempt to api.telegram.org from a
 *  unit test would be slow and non-deterministic. */
const httpsRequestMock = vi.fn();
vi.mock("node:https", () => ({
  request: (...args: unknown[]) => httpsRequestMock(...args),
}));

/** Backoff is real in production; instant here so the retry loop costs no wall-clock. */
const noSleep = async () => {};

/** A fake https.request that always fails at the transport level (ECONNREFUSED),
 *  i.e. the 2026-09-14 shape of failure. */
function failingHttpsRequest() {
  const req = {
    on(event: string, handler: (err: Error) => void) {
      if (event === "error") setTimeout(() => handler(new Error("getaddrinfo ENOTFOUND")), 0);
      return req;
    },
    write: () => {},
    end: () => {},
    destroy: () => {},
  };
  return req;
}

/** A fake https.request that answers with a fixed status + Retry-After. */
function respondingHttpsRequest(status: number, body = "", retryAfter?: string) {
  return (_url: string, _opts: unknown, cb: (res: unknown) => void) => {
    const req = {
      on(event: string, handler: (err: Error) => void) {
        if (event === "error" && status === 0) {
          setTimeout(() => handler(new Error("socket hang up")), 0);
        }
        return req;
      },
      write: () => {},
      end: () =>
        setTimeout(() => {
          const res = {
            statusCode: status,
            headers: retryAfter ? { "retry-after": retryAfter } : {},
            on(event: string, handler: (chunk?: Buffer) => void) {
              if (event === "data") handler(Buffer.from(body));
              if (event === "end") setTimeout(() => handler(), 0);
              return res;
            },
          };
          cb(res);
        }, 0),
      destroy: () => {},
    };
    return req;
  };
}

let dir: string;
let filePath: string;
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "oracle-telegram-doc-"));
  filePath = join(dir, "report.html");
  await writeFile(filePath, "<html></html>", "utf8");
  // [v2-P1 F-03] Isolate the persistent delivery ledger per test — otherwise a
  // successful send in one test records (date, hash) and every later test
  // with identical bytes returns a ledger-skip instead of hitting fetch.
  process.env.ORACLE_DELIVERY_LEDGER_FILE = join(dir, "ledger.json");
  fetchMock = vi.fn();
  httpsRequestMock.mockReset();
  httpsRequestMock.mockImplementation(failingHttpsRequest);
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockResolvedValue(telegramOk(7));
});

afterEach(async () => {
  vi.unstubAllGlobals();
  delete process.env.ORACLE_DELIVERY_LEDGER_FILE;
  await rm(dir, { recursive: true, force: true });
});

describe("sendTelegramDocument", () => {
  it("posts the file to the Telegram sendDocument endpoint", async () => {
    const sent = await sendTelegramDocument("TOKEN", "CHAT", filePath, "caption text", {
      sleep: noSleep,
    });
    expect(sent).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, opts] = fetchMock.mock.calls[0] as [string, { method: string; body: FormData }];
    expect(url).toContain("/botTOKEN/sendDocument");
    expect(opts.method).toBe("POST");
    expect(opts.body.get("chat_id")).toBe("CHAT");
    expect(opts.body.get("caption")).toBe("caption text");
  });

  it("no-ops silently when botToken is empty", async () => {
    await sendTelegramDocument("", "CHAT", filePath, "caption");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("no-ops silently when chatId is empty", async () => {
    await sendTelegramDocument("TOKEN", "", filePath, "caption");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("no-ops silently when the file does not exist", async () => {
    await sendTelegramDocument("TOKEN", "CHAT", join(dir, "nope.html"), "caption");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("never throws when fetch rejects", async () => {
    fetchMock.mockRejectedValue(new Error("network down"));
    await expect(
      sendTelegramDocument("TOKEN", "CHAT", filePath, "caption", { sleep: noSleep })
    ).resolves.toBe(false);
  });

  it("never throws when fetch resolves with a non-2xx status", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 403,
      headers: { get: () => null },
      text: async () => "Forbidden",
    });
    // 403 is a hard failure — no retry, no https fallback.
    httpsRequestMock.mockImplementation(respondingHttpsRequest(403));
    const sent = await sendTelegramDocument("TOKEN", "CHAT", filePath, "caption", {
      sleep: noSleep,
    });
    expect(sent).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(httpsRequestMock).not.toHaveBeenCalled();
  });

  it("scales the fetch timeout with file size for large attachments", async () => {
    const bigPath = join(dir, "big.html");
    const twoMb = 2 * 1024 * 1024;
    await writeFile(bigPath, Buffer.alloc(twoMb, "a"));
    const timeoutSpy = vi.spyOn(AbortSignal, "timeout");
    const sent = await sendTelegramDocument("TOKEN", "CHAT", bigPath, "caption", {
      sleep: noSleep,
    });
    expect(sent).toBe(true);
    // 30s base + ~10s/MB — a flat 30s floor would have timed out this upload.
    expect(timeoutSpy).toHaveBeenCalledWith(30_000 + Math.round((twoMb / (1024 * 1024)) * 10_000));
    expect(timeoutSpy.mock.calls[0]?.[0]).toBeGreaterThan(30_000);
    timeoutSpy.mockRestore();
  });
});

describe("mimeForFile", () => {
  it("maps known extensions and falls back to octet-stream", () => {
    expect(mimeForFile("oracle-markets-2026-07-05-part1of2.xlsx")).toBe(
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    );
    expect(mimeForFile("report.HTML")).toBe("text/html");
    expect(mimeForFile("blob.weird")).toBe("application/octet-stream");
  });

  it("maps .gz to gzip ([2026-10-03] oversize-part zip delivery)", () => {
    expect(mimeForFile("oracle-top39-bets-2026-10-03-part1of2.html.gz")).toBe("application/gzip");
  });
});

describe("sendTelegramText", () => {
  it("posts JSON to the Telegram sendMessage endpoint", async () => {
    await sendTelegramText("TOKEN", "CHAT", "hello", { sleep: noSleep });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, opts] = fetchMock.mock.calls[0] as [string, { method: string; body: string }];
    expect(url).toContain("/botTOKEN/sendMessage");
    expect(opts.method).toBe("POST");
    expect(JSON.parse(opts.body)).toMatchObject({ chat_id: "CHAT", text: "hello" });
  });

  it("returns Telegram's message id when the send is blessed", async () => {
    await expect(sendTelegramText("TOKEN", "CHAT", "hello", { sleep: noSleep })).resolves.toBe(7);
  });

  it("treats a non-Telegram 200 (interception page) as a failure, not a delivery", async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      headers: { get: () => null },
      text: async () => "<html>Sign in to continue</html>",
    });
    await expect(
      sendTelegramText("TOKEN", "CHAT", "hello", { sleep: noSleep })
    ).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledTimes(3); // TG_MAX_ATTEMPTS, all refused
  });

  it("no-ops silently when botToken is empty", async () => {
    await sendTelegramText("", "CHAT", "hello");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("no-ops silently when chatId is empty", async () => {
    await sendTelegramText("TOKEN", "", "hello");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("no-ops silently when text is empty", async () => {
    await sendTelegramText("TOKEN", "CHAT", "");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("never throws when fetch rejects", async () => {
    fetchMock.mockRejectedValue(new Error("network down"));
    await expect(
      sendTelegramText("TOKEN", "CHAT", "hello", { sleep: noSleep })
    ).resolves.toBeUndefined();
  });

  it("never throws when fetch resolves with a non-2xx status", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 403,
      headers: { get: () => null },
      text: async () => "Forbidden",
    });
    await expect(
      sendTelegramText("TOKEN", "CHAT", "hello", { sleep: noSleep })
    ).resolves.toBeUndefined();
  });
});
