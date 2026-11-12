/** fetchEventData: bounded retry with exponential backoff + jitter for the
 *  failures that clear on their own (transport, 408/425/429, 5xx), and an
 *  immediate answer for the ones that cannot (other 4xx, bizCode, no data).
 *  No network and no real waiting: the HTTP call and the sleep are injected. */
import { describe, expect, it, vi } from "vitest";
import { eventFetchDelayMs, fetchEventData, isRetryableFetchReason } from "../src/index.js";

const res = (status: number, body: unknown = {}, headers: Record<string, string> = {}) =>
  ({
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers(headers),
    json: async () => body,
  }) as unknown as Response;
const OK = res(200, { bizCode: 10000, data: { eventId: "sr:match:1", markets: [] } });

function run(
  answers: Array<Response | Error>,
  extra: { maxAttempts?: number; random?: () => number } = {}
) {
  const urls: string[] = [];
  const sleeps: number[] = [];
  const queue = [...answers];
  const fetchImpl = vi.fn(async (url: string) => {
    urls.push(url);
    const a = queue.shift();
    if (a === undefined) throw new Error("no more answers");
    if (a instanceof Error) throw a;
    return a;
  });
  const p = fetchEventData("sr:match:1", {
    fetchImpl,
    sleep: async (ms) => {
      sleeps.push(ms);
    },
    random: extra.random ?? (() => 0.5),
    ...(extra.maxAttempts ? { maxAttempts: extra.maxAttempts } : {}),
  });
  return { p, urls, sleeps, fetchImpl };
}

const dns = Object.assign(new TypeError("fetch failed"), { cause: { code: "ENOTFOUND" } });

describe("fetchEventData retry policy", () => {
  it("transient 429 then success: one backoff, data returned", async () => {
    const t = run([res(429), OK]);
    expect(await t.p).toEqual({ data: { eventId: "sr:match:1", markets: [] }, reason: null });
    expect(t.fetchImpl).toHaveBeenCalledTimes(2);
    expect(t.sleeps).toEqual([1200]); // base delay, jitter midpoint
  });

  it("honours Retry-After on 429 (capped at 30s)", async () => {
    const t = run([
      res(429, {}, { "retry-after": "3" }),
      res(429, {}, { "retry-after": "999" }),
      OK,
    ]);
    await t.p;
    expect(t.sleeps).toEqual([3000, 30_000]);
  });

  it("retries 5xx and 408, with exponential backoff and jitter", async () => {
    const t = run([res(503), res(408), res(500), OK], { random: () => 0 });
    expect((await t.p).data).not.toBeNull();
    // 1200, 2400, 4800 at jitter factor 0.75
    expect(t.sleeps).toEqual([900, 1800, 3600]);
  });

  it("jitter stays within +-25% and the delay is capped at 10s", () => {
    expect(eventFetchDelayMs(1, 1200, 10_000, () => 0)).toBe(900);
    expect(eventFetchDelayMs(1, 1200, 10_000, () => 0.999)).toBeLessThanOrEqual(1500);
    expect(eventFetchDelayMs(6, 1200, 10_000, () => 0.999)).toBeLessThanOrEqual(12_500);
    expect(eventFetchDelayMs(6, 1200, 10_000, () => 0)).toBe(7500);
  });

  it("transport failures (DNS / connect timeout / abort) are retried", async () => {
    const t = run([dns, new DOMException("aborted", "AbortError"), OK]);
    expect((await t.p).data).not.toBeNull();
    expect(t.fetchImpl).toHaveBeenCalledTimes(3);
  });

  it("persistent failure: stops after maxAttempts (default 4) and reports the TRUE last reason", async () => {
    const t = run([res(429), res(503), res(503), res(502), OK]);
    expect(await t.p).toEqual({ data: null, reason: "http_502" });
    expect(t.fetchImpl).toHaveBeenCalledTimes(4);
    expect(t.sleeps).toHaveLength(3); // no sleep after the final attempt
  });

  it("a resolver failure gets the LONGER ladder (6 attempts) and reports the resolver code", async () => {
    // [2026-11-11] A DNS window rides out on 6 spaced attempts instead of 4: on
    // 2026-11-11 the 4.5-minute outage outlived the old ladder and every board slip
    // lost its code. An HTTP 5xx keeps the 4-attempt policy (pinned above).
    const t = run([dns, dns, dns, dns, dns, dns, OK]);
    expect(await t.p).toEqual({ data: null, reason: "TypeError:ENOTFOUND" });
    expect(t.fetchImpl).toHaveBeenCalledTimes(6);
    expect(t.sleeps).toHaveLength(5); // no sleep after the final attempt
  });

  it("maxAttempts: 1 never sleeps", async () => {
    const t = run([res(503)], { maxAttempts: 1 });
    expect((await t.p).reason).toBe("http_503");
    expect(t.sleeps).toEqual([]);
  });

  it("deterministic answers are NOT retried: 404, 403, bizCode, no data", async () => {
    for (const [answer, reason] of [
      [res(404), "http_404"],
      [res(403), "http_403"],
      [res(200, { bizCode: 19999 }), "bizCode_19999"],
      [res(200, { bizCode: 10000 }), "no_data"],
    ] as const) {
      const t = run([answer, OK]);
      expect(await t.p).toEqual({ data: null, reason });
      expect(t.fetchImpl).toHaveBeenCalledTimes(1);
    }
  });

  it("id-format regression: the sr:match: id is sent URL-encoded as eventId, productId=3", async () => {
    const t = run([OK]);
    await t.p;
    const u = new URL(t.urls[0] as string);
    expect(u.pathname).toBe("/api/ng/factsCenter/event");
    expect(u.searchParams.get("eventId")).toBe("sr:match:1");
    expect(u.searchParams.get("productId")).toBe("3");
    expect(t.urls[0]).toContain("eventId=sr%3Amatch%3A1");
  });
});

describe("isRetryableFetchReason", () => {
  it("classifies the reason strings", () => {
    for (const r of [
      "http_429",
      "http_408",
      "http_425",
      "http_500",
      "http_503",
      "TypeError:ENOTFOUND",
      "AbortError:This operation was aborted",
    ]) {
      expect(isRetryableFetchReason(r), r).toBe(true);
    }
    for (const r of ["http_400", "http_401", "http_403", "http_404", "bizCode_19999", "no_data"]) {
      expect(isRetryableFetchReason(r), r).toBe(false);
    }
  });
});
