/** [Audit 2026] backoff.ts — full-jitter bounds, Retry-After parsing, and
 *  ProviderCooldown skip/hit/expiry semantics. */
import { describe, expect, it } from "vitest";
import { jitteredBackoffMs, ProviderCooldown, parseRetryAfterMs } from "../src/backoff.js";

describe("jitteredBackoffMs", () => {
  it("stays within [0, min(cap, base * 2^attempt)]", () => {
    for (let attempt = 0; attempt < 8; attempt++) {
      const ms = jitteredBackoffMs(attempt, 500, 8_000);
      const cap = Math.min(8_000, 500 * 2 ** attempt);
      expect(ms).toBeGreaterThanOrEqual(0);
      expect(ms).toBeLessThan(cap);
    }
  });

  it("caps at capMs regardless of attempt count", () => {
    for (let i = 0; i < 20; i++) {
      expect(jitteredBackoffMs(20, 500, 8_000)).toBeLessThan(8_000);
    }
  });
});

describe("parseRetryAfterMs", () => {
  const NOW = Date.parse("2026-08-22T09:00:00Z");

  it("parses delay-seconds", () => {
    expect(parseRetryAfterMs("30", NOW)).toBe(30_000);
  });

  it("returns null for absent or garbage values", () => {
    expect(parseRetryAfterMs(null, NOW)).toBeNull();
    expect(parseRetryAfterMs(undefined, NOW)).toBeNull();
    expect(parseRetryAfterMs("soon-ish", NOW)).toBeNull();
  });

  it("parses a future HTTP-date and returns null for a past one", () => {
    const future = "Fri, 21 Aug 2026 23:59:59 GMT"; // relative to NOW this is past
    expect(parseRetryAfterMs(future, NOW)).toBeNull();
    const later = new Date(NOW + 60_000).toUTCString();
    expect(parseRetryAfterMs(later, NOW)).toBeGreaterThan(0);
  });
});

describe("ProviderCooldown", () => {
  it("is not cooling before any hit", () => {
    const c = new ProviderCooldown(30_000);
    expect(c.isCooling("m1")).toBe(false);
  });

  it("cools after a hit and expires after the window", () => {
    const c = new ProviderCooldown(30_000);
    const t0 = Date.now();
    c.hit("m1", { now: t0 });
    expect(c.isCooling("m1", t0 + 1_000)).toBe(true);
    expect(c.isCooling("m1", t0 + 31_000)).toBe(false);
  });

  it("honors a longer Retry-After hint but caps at 5 minutes", () => {
    const c = new ProviderCooldown(30_000);
    const t0 = Date.now();
    c.hit("m1", { now: t0, retryAfterMs: 120_000 });
    expect(c.isCooling("m1", t0 + 60_000)).toBe(true);
    c.hit("m2", { now: t0, retryAfterMs: 10 * 60_000 });
    expect(c.isCooling("m2", t0 + 5 * 60_000 - 1_000)).toBe(true);
    expect(c.isCooling("m2", t0 + 5 * 60_000 + 1_000)).toBe(false);
  });
});
