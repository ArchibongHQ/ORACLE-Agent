/** [TODO-15 TLS-EGRESS] Telegram send resilience — retry/backoff policy unit
 *  tests (pure, no I/O) plus two integration passes through the real senders
 *  with both transports stubbed. Regression target: 2026-09-14, when the daily
 *  card was silently lost to a transport failure with no retry at all. */
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  openProxyTunnel,
  sendTelegramDocument,
  telegramProxyUrl,
} from "../src/telegramDocument.js";
import {
  classifyStatusOutcome,
  classifyTransportError,
  isRetriableStatus,
  lastTelegramFailure,
  parseRetryAfter,
  retryDelayMs,
  sendWithRetry,
  TG_BACKOFF_CAP_MS,
  TG_MAX_ATTEMPTS,
  TG_RETRY_AFTER_CAP_MS,
} from "../src/telegramRetryPolicy.js";
import { telegramIntercept, telegramOk, telegramRefusal } from "./telegramMock.js";

const httpsRequestMock = vi.fn();
vi.mock("node:https", () => ({
  request: (...args: unknown[]) => httpsRequestMock(...args),
}));

/** rand() fixed at 0.5 makes the jitter multiplier exactly 1.0, so the
 *  expected delay is the raw exponential value — the assertion is on the
 *  policy, not on Math.random. */
const neutralRand = () => 0.5;

describe("parseRetryAfter", () => {
  it("reads whole seconds as milliseconds", () => {
    expect(parseRetryAfter("3")).toBe(3_000);
    expect(parseRetryAfter(" 12 ")).toBe(12_000);
  });

  it("reads an HTTP-date value relative to now", () => {
    const now = Date.parse("2026-09-15T09:30:00Z");
    expect(parseRetryAfter("Tue, 15 Sep 2026 09:30:30 GMT", now)).toBe(30_000);
  });

  it("returns null for absent, empty or unparseable values", () => {
    expect(parseRetryAfter(null)).toBeNull();
    expect(parseRetryAfter(undefined)).toBeNull();
    expect(parseRetryAfter("   ")).toBeNull();
    expect(parseRetryAfter("soon")).toBeNull();
  });

  it("clamps a past HTTP-date to zero instead of a negative delay", () => {
    const now = Date.parse("2026-09-15T09:30:00Z");
    expect(parseRetryAfter("Tue, 15 Sep 2026 09:00:00 GMT", now)).toBe(0);
  });
});

describe("retryDelayMs", () => {
  it("uses exponential backoff with neutral jitter (1s, 2s, 4s …)", () => {
    expect(retryDelayMs(0, undefined, neutralRand)).toBe(1_000);
    expect(retryDelayMs(1, undefined, neutralRand)).toBe(2_000);
    expect(retryDelayMs(2, undefined, neutralRand)).toBe(4_000);
  });

  it("never exceeds the backoff cap on a long outage", () => {
    expect(retryDelayMs(20, undefined, neutralRand)).toBe(TG_BACKOFF_CAP_MS);
  });

  it("keeps jitter inside ±20% of the base delay", () => {
    expect(retryDelayMs(0, undefined, () => 0)).toBe(800);
    expect(retryDelayMs(0, undefined, () => 1)).toBe(1_200);
  });

  it("honours a server-supplied Retry-After over the exponential value", () => {
    expect(retryDelayMs(0, 7_000, () => 0)).toBe(7_000);
    // …but a hostile/bogus value cannot stall the run indefinitely.
    expect(retryDelayMs(0, 10 * 60_000, () => 0)).toBe(TG_RETRY_AFTER_CAP_MS);
    // Jitter is positive-only here (+0–10%), so two senders throttled together
    // don't all return at the same instant.
    expect(retryDelayMs(0, 7_000, () => 1)).toBe(7_700);
  });

  describe("status classification", () => {
    it("treats 429, 408 and 5xx as retriable", () => {
      expect(isRetriableStatus(429)).toBe(true);
      expect(isRetriableStatus(408)).toBe(true);
      expect(isRetriableStatus(500)).toBe(true);
      expect(isRetriableStatus(502)).toBe(true);
    });

    it("treats auth/validation rejections as terminal (no wasted retries)", () => {
      expect(isRetriableStatus(400)).toBe(false);
      expect(isRetriableStatus(401)).toBe(false);
      expect(isRetriableStatus(403)).toBe(false);
      expect(isRetriableStatus(404)).toBe(false);
    });

    it("classifies a 2xx whose body is Telegram's ok:true as success, with the message id", () => {
      const outcome = classifyStatusOutcome(200, '{"ok":true,"result":{"message_id":42}}');
      expect(outcome).toMatchObject({ ok: true, retriable: false, messageId: 42 });
    });

    // [2026-11-14] Regression target: the 2026-11-12 card has a ledger record and
    // never reached the chat. Any 2xx used to count as delivered without the body
    // being read, so a captive portal / interception page could stand in for
    // Telegram. A 2xx is only a delivery when the body says so.
    it("refuses a 2xx whose body is not Telegram (interception page)", () => {
      const outcome = classifyStatusOutcome(200, "<html>Sign in to continue</html>");
      expect(outcome.ok).toBe(false);
      expect(outcome.retriable).toBe(true);
      expect(outcome.error).toMatch(/not Telegram JSON/);
    });

    it("refuses an empty 200 body", () => {
      const outcome = classifyStatusOutcome(200, "");
      expect(outcome.ok).toBe(false);
      expect(outcome.error).toMatch(/empty body/);
    });

    it("treats Telegram's own ok:false refusal as terminal, not retriable", () => {
      const outcome = classifyStatusOutcome(
        200,
        '{"ok":false,"error_code":400,"description":"Bad Request: chat not found"}'
      );
      expect(outcome).toMatchObject({ ok: false, retriable: false });
      expect(outcome.error).toMatch(/chat not found/);
    });

    it("classifies a 2xx JSON body with no boolean ok as unproven", () => {
      const outcome = classifyStatusOutcome(200, '{"result":{"message_id":9}}');
      expect(outcome.ok).toBe(false);
      expect(outcome.error).toMatch(/no Telegram verdict/);
    });

    it("captures Retry-After from a 429 so the loop can wait exactly as told", () => {
      const outcome = classifyStatusOutcome(429, "Too Many Requests: retry after 5", "5");
      expect(outcome).toMatchObject({
        ok: false,
        retriable: true,
        status: 429,
        retryAfterMs: 5_000,
      });
    });

    it("classifies a 429 with no Retry-After as retriable with no delay hint", () => {
      const outcome = classifyStatusOutcome(429, "Too Many Requests", null);
      expect(outcome.retriable).toBe(true);
      expect(outcome.retryAfterMs).toBeUndefined();
    });

    it("classifies a transport throw (ENOTFOUND — the 09-14 shape) as retriable", () => {
      const outcome = classifyTransportError(new Error("getaddrinfo ENOTFOUND api.telegram.org"));
      expect(outcome.retriable).toBe(true);
      expect(outcome.error).toContain("ENOTFOUND");
    });
  });

  describe("sendWithRetry", () => {
    it("retries a transient transport failure and succeeds on a later attempt", async () => {
      const delays: number[] = [];
      let calls = 0;
      const sent = await sendWithRetry({
        method: "sendMessage",
        attempt: async () => {
          calls++;
          if (calls < 3) return { ok: false, retriable: true, error: "fetch failed" };
          return { ok: true, retriable: false, status: 200, error: "" };
        },
        sleep: async (ms) => {
          delays.push(ms);
        },
      });
      expect(sent).toBe(true);
      expect(calls).toBe(3);
      expect(delays).toHaveLength(2); // one backoff per failed attempt, none after success
      expect(delays[0]).toBeGreaterThanOrEqual(800);
      expect(delays[0]).toBeLessThanOrEqual(1_200);
      expect(lastTelegramFailure()).toBeNull(); // a recovered send clears the record
    });

    it("waits the server's Retry-After before the retry attempt", async () => {
      const delays: number[] = [];
      let calls = 0;
      const sent = await sendWithRetry({
        method: "sendDocument",
        attempt: async () => {
          calls++;
          if (calls === 1)
            return {
              ok: false,
              retriable: true,
              status: 429,
              retryAfterMs: 3_000,
              error: "HTTP 429",
            };
          return { ok: true, retriable: false, status: 200, error: "" };
        },
        sleep: async (ms) => {
          delays.push(ms);
        },
      });
      expect(sent).toBe(true);
      expect(delays).toHaveLength(1);
      // Retry-After wins over exponential backoff; the small positive-only
      // jitter (+0–10%) keeps two throttled senders from returning in lockstep.
      expect(delays[0]).toBeGreaterThanOrEqual(3_000);
      expect(delays[0]).toBeLessThanOrEqual(3_300);
    });

    it("stops immediately on a non-retriable failure", async () => {
      let calls = 0;
      let slept = false;
      const sent = await sendWithRetry({
        method: "sendDocument",
        attempt: async () => {
          calls++;
          return { ok: false, retriable: false, status: 400, error: "HTTP 400" };
        },
        sleep: async () => {
          slept = true;
        },
      });
      expect(sent).toBe(false);
      expect(calls).toBe(1);
      expect(slept).toBe(false);
    });

    it("gives up after the bounded attempt count and records the failure explicitly", async () => {
      const seen: unknown[] = [];
      const sent = await sendWithRetry({
        method: "sendDocument",
        attempt: async () => ({ ok: false, retriable: true, error: "fetch failed" }),
        sleep: async () => {},
        onFailure: (failure) => seen.push(failure),
      });
      expect(sent).toBe(false);
      expect(seen).toHaveLength(1);
      const failure = lastTelegramFailure();
      expect(failure).toMatchObject({ method: "sendDocument", attempts: TG_MAX_ATTEMPTS });
      expect(failure?.error).toContain("fetch failed");
      expect(failure?.at).toMatch(/^\d{4}-\d{2}-\d{2}T/);
    });
  });

  describe("sendTelegramDocument egress integration", () => {
    let dir: string;
    let filePath: string;
    let fetchMock: ReturnType<typeof vi.fn>;

    beforeEach(async () => {
      dir = await mkdtemp(join(tmpdir(), "oracle-egress-"));
      filePath = join(dir, "report.html");
      await writeFile(filePath, "<html></html>", "utf8");
      // [v2-P1 F-03] Isolate the persistent delivery ledger per test (see
      // telegramDocument.test.ts — identical bytes + same date would
      // ledger-skip instead of exercising the transports).
      process.env.ORACLE_DELIVERY_LEDGER_FILE = join(dir, "ledger.json");
      fetchMock = vi.fn();
      httpsRequestMock.mockReset();
      httpsRequestMock.mockImplementation(() => {
        throw new Error("https path not expected in this test");
      });
      vi.stubGlobal("fetch", fetchMock);
    });

    afterEach(async () => {
      vi.unstubAllGlobals();
      delete process.env.ORACLE_DELIVERY_LEDGER_FILE;
      await rm(dir, { recursive: true, force: true });
    });

    it("retries a 429 with the server's Retry-After, then delivers", async () => {
      const delays: number[] = [];
      let calls = 0;
      fetchMock.mockImplementation(async () => {
        calls++;
        if (calls === 1) {
          return {
            ok: false,
            status: 429,
            headers: { get: (name: string) => (name === "retry-after" ? "2" : null) },
            text: async () => "Too Many Requests: retry after 2",
          };
        }
        return telegramOk(21);
      });

      const sent = await sendTelegramDocument("TOKEN", "CHAT", filePath, "caption", {
        sleep: async (ms) => {
          delays.push(ms);
        },
      });

      expect(sent).toBe(true);
      expect(calls).toBe(2);
      expect(delays).toHaveLength(1);
      expect(delays[0]).toBeGreaterThanOrEqual(2_000);
      expect(delays[0]).toBeLessThanOrEqual(2_200);
      expect(lastTelegramFailure()).toBeNull();
    });

    // [2026-11-14] The 2026-11-12 shape: a 2xx that is not Telegram. The card
    // must NOT be recorded as delivered, and the owner must be able to see why.
    it("refuses a 200 interception page — false, no ledger record, explicit failure", async () => {
      fetchMock.mockResolvedValue(telegramIntercept());
      const sent = await sendTelegramDocument("TOKEN", "CHAT", filePath, "caption", {
        sleep: async () => {},
      });
      expect(sent).toBe(false);
      expect(fetchMock).toHaveBeenCalledTimes(TG_MAX_ATTEMPTS);
      expect(lastTelegramFailure()?.error).toMatch(/not Telegram JSON/);
      const { readLedger } = await import("../src/deliveryLedger.js");
      expect(readLedger(process.env.ORACLE_DELIVERY_LEDGER_FILE as string).records).toHaveLength(0);
    });

    it("stops immediately when Telegram answers 2xx ok:false (chat not found)", async () => {
      fetchMock.mockResolvedValue(telegramRefusal("Bad Request: chat not found"));
      const sent = await sendTelegramDocument("TOKEN", "CHAT", filePath, "caption", {
        sleep: async () => {},
      });
      expect(sent).toBe(false);
      expect(fetchMock).toHaveBeenCalledTimes(1); // terminal, not retriable
      expect(lastTelegramFailure()?.error).toMatch(/chat not found/);
    });

    it("survives a full transport outage across fetch AND https, returning false without throwing", async () => {
      fetchMock.mockRejectedValue(new Error("getaddrinfo ENOTFOUND api.telegram.org"));
      httpsRequestMock.mockImplementation(() => {
        const req = {
          on(event: string, handler: (err: Error) => void) {
            if (event === "error") {
              setTimeout(() => handler(new Error("getaddrinfo ENOTFOUND api.telegram.org")), 0);
            }
            return req;
          },
          write: () => {},
          end: () => {},
          destroy: () => {},
        };
        return req;
      });

      const sent = await sendTelegramDocument("TOKEN", "CHAT", filePath, "caption", {
        sleep: async () => {},
      });

      expect(sent).toBe(false);
      expect(fetchMock).toHaveBeenCalledTimes(TG_MAX_ATTEMPTS);
      expect(httpsRequestMock).toHaveBeenCalledTimes(TG_MAX_ATTEMPTS);
      // The failure is recorded, not swallowed — this is what makes the
      // 09-14 non-delivery visible instead of a bare "fetch failed" in a log.
      expect(lastTelegramFailure()).toMatchObject({
        method: "sendDocument",
        attempts: TG_MAX_ATTEMPTS,
      });
    });

    it("routes through the https transport only when a proxy is configured", async () => {
      let sent: boolean | undefined;
      await expect(
        sendTelegramDocument("TOKEN", "CHAT", filePath, "caption", {
          // Port 9 (discard) on loopback refuses instantly — no external network.
          proxyUrl: "http://127.0.0.1:9",
          sleep: async () => {},
        }).then((r) => {
          sent = r;
        })
      ).resolves.toBeUndefined();

      expect(sent).toBe(false);
      // undici's global fetch ignores proxy env vars, so a proxy must never
      // silently fall back to a direct fetch.
      expect(fetchMock).not.toHaveBeenCalled();
      expect(lastTelegramFailure()?.error).toMatch(/ECONNREFUSED|refused|connect/i);
    });
  });

  describe("telegramProxyUrl", () => {
    it("reads ORACLE_TG_PROXY, trimming whitespace", () => {
      expect(telegramProxyUrl({ ORACLE_TG_PROXY: "  http://proxy.local:8080 " })).toBe(
        "http://proxy.local:8080"
      );
    });

    it("treats unset and blank values as no proxy (direct egress)", () => {
      expect(telegramProxyUrl({})).toBeNull();
      expect(telegramProxyUrl({ ORACLE_TG_PROXY: "   " })).toBeNull();
    });
  });

  describe("openProxyTunnel", () => {
    it("rejects a malformed proxy URL instead of hanging", async () => {
      await expect(openProxyTunnel("not a url", "api.telegram.org", 443, 1_000)).rejects.toThrow(
        /invalid proxy URL/
      );
    });

    it("rejects an unsupported proxy scheme", async () => {
      await expect(
        openProxyTunnel("socks5://proxy.local:1080", "api.telegram.org", 443, 1_000)
      ).rejects.toThrow(/unsupported proxy protocol/);
    });
  });
  it("falls back to exponential backoff when Retry-After is zero", () => {
    expect(retryDelayMs(0, 0, neutralRand)).toBe(1_000);
  });
});
