/** Unit tests for the poll-loop resilience helpers (backoff, jitter bounds,
 *  hourly log aggregation, recovery reset, Servy log-size note).
 *
 *  Regression context ([2026-10-21]): the loop retried every failure on a fixed
 *  3s timer and wrote one line per failure. `.tmp/servy_bot_stderr.log` reached
 *  9.5 MB with 3,068 `getaddrinfo ENOTFOUND api.telegram.org` lines, 750
 *  `request timeout`, 95 empty, 53 ECONNRESET, 21 EAI_AGAIN and 3 ECONNABORTED.
 *  These tests pin the replacement: a bounded, jittered schedule and one counted
 *  line per hour — with the old per-failure WARN kept for the first failure after
 *  a recovery. Pure functions only: no network, no timers, no files. */
import { describe, expect, it } from "vitest";

import {
  BOT_STDERR_LOG_CAP_BYTES,
  classifyPollError,
  POLL_BACKOFF_BASE_MS,
  POLL_BACKOFF_CAP_MS,
  POLL_BACKOFF_JITTER_RATIO,
  POLL_LOG_HOUR_MS,
  PollFailureTracker,
  pollBackoffMs,
  pollBackoffWithJitter,
  stderrLogSizeNote,
} from "../src/pollHealth.js";

/** Controllable clock — the aggregation tests drive whole hours without timers. */
function fakeClock(startIso: string) {
  let now = Date.parse(startIso);
  return {
    now: () => now,
    advance(ms: number) {
      now += ms;
    },
  };
}

/** Deterministic 0..1 generator, so "jitter is random" is still reproducible. */
function lcg(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (s * 1_664_525 + 1_013_904_223) >>> 0;
    return s / 0x1_0000_0000;
  };
}

describe("pollBackoffMs — exponential schedule", () => {
  it("follows 3s → 6s → 12s → 24s → 48s and then holds the 60s cap", () => {
    const schedule = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => pollBackoffMs(n));
    expect(schedule).toEqual([3_000, 6_000, 12_000, 24_000, 48_000, 60_000, 60_000, 60_000]);
  });

  it("starts at the old fixed retry pace (3s), so the first failure is unchanged", () => {
    expect(pollBackoffMs(1)).toBe(POLL_BACKOFF_BASE_MS);
    expect(POLL_BACKOFF_BASE_MS).toBe(3_000);
  });

  it("is non-decreasing and never exceeds the cap for 200 attempts", () => {
    let prev = 0;
    for (let n = 1; n <= 200; n++) {
      const d = pollBackoffMs(n);
      expect(d).toBeGreaterThanOrEqual(prev);
      expect(d).toBeLessThanOrEqual(POLL_BACKOFF_CAP_MS);
      prev = d;
    }
  });

  it("clamps attempts 0 and below to the first step (a drifted counter cannot go negative)", () => {
    expect(pollBackoffMs(0)).toBe(POLL_BACKOFF_BASE_MS);
    expect(pollBackoffMs(-7)).toBe(POLL_BACKOFF_BASE_MS);
    expect(pollBackoffMs(Number.NaN)).toBe(POLL_BACKOFF_BASE_MS);
    expect(pollBackoffMs(Number.POSITIVE_INFINITY)).toBe(POLL_BACKOFF_BASE_MS);
  });

  it("honours custom base/cap/factor (the options are real, not decoration)", () => {
    expect(pollBackoffMs(2, { baseMs: 1_000, capMs: 10_000, factor: 4 })).toBe(4_000);
    expect(pollBackoffMs(3, { baseMs: 1_000, capMs: 10_000, factor: 4 })).toBe(10_000);
  });
});

describe("pollBackoffWithJitter — bounds", () => {
  it("sits exactly on the ±25% floor at rng=0 and the cap-bounded ceiling at rng=1", () => {
    for (let n = 1; n <= 8; n++) {
      const base = pollBackoffMs(n);
      expect(pollBackoffWithJitter(n, () => 0)).toBe(
        Math.round(base * (1 - POLL_BACKOFF_JITTER_RATIO))
      );
      expect(pollBackoffWithJitter(n, () => 1)).toBe(
        Math.min(POLL_BACKOFF_CAP_MS, Math.round(base * (1 + POLL_BACKOFF_JITTER_RATIO)))
      );
    }
  });

  it("returns the unjittered schedule at rng=0.5", () => {
    for (let n = 1; n <= 8; n++) expect(pollBackoffWithJitter(n, () => 0.5)).toBe(pollBackoffMs(n));
  });

  it("never leaves [base·0.75, min(cap, base·1.25)] across 500 samples × 12 attempts", () => {
    const rng = lcg(20_261_021);
    for (let n = 1; n <= 12; n++) {
      const base = pollBackoffMs(n);
      const lo = Math.round(base * (1 - POLL_BACKOFF_JITTER_RATIO));
      const hi = Math.min(POLL_BACKOFF_CAP_MS, Math.round(base * (1 + POLL_BACKOFF_JITTER_RATIO)));
      for (let i = 0; i < 500; i++) {
        const d = pollBackoffWithJitter(n, rng);
        expect(d).toBeGreaterThanOrEqual(lo);
        expect(d).toBeLessThanOrEqual(hi);
      }
    }
  });

  it("actually spreads retries at a fixed attempt (jitter is applied, not ignored)", () => {
    const rng = lcg(7);
    const samples = new Set(Array.from({ length: 50 }, () => pollBackoffWithJitter(1, rng)));
    expect(samples.size).toBeGreaterThan(1);
    for (const d of samples) {
      expect(d).toBeGreaterThanOrEqual(2_250);
      expect(d).toBeLessThanOrEqual(3_750);
    }
  });

  it("never exceeds the cap even at the jitter ceiling", () => {
    for (let n = 5; n <= 40; n++) {
      expect(pollBackoffWithJitter(n, () => 1)).toBeLessThanOrEqual(POLL_BACKOFF_CAP_MS);
    }
  });

  it("treats a broken rng (NaN) as unjittered instead of sleeping for NaN ms", () => {
    expect(pollBackoffWithJitter(3, () => Number.NaN)).toBe(12_000);
  });
});

describe("classifyPollError — the 2026-10-21 evidence, bucket by bucket", () => {
  it.each([
    ["getaddrinfo ENOTFOUND api.telegram.org", "dns"],
    ["getaddrinfo EAI_AGAIN api.telegram.org", "dns"],
    ["request timeout", "timeout"],
    ["connect ETIMEDOUT 149.154.167.220:443", "timeout"],
    ["read ECONNRESET", "reset"],
    ["ECONNABORTED", "reset"],
    ["socket hang up", "reset"],
    ["", "empty"],
    ["   ", "empty"],
    ["unexpected end of JSON input", "other"],
  ])("buckets %j as %s", (message, expected) => {
    expect(classifyPollError(message)).toBe(expected);
  });

  it("treats a missing message as empty rather than throwing", () => {
    expect(classifyPollError(undefined)).toBe("empty");
    expect(classifyPollError(null)).toBe("empty");
  });

  it("counts the evidence log's transport shapes in four buckets", () => {
    const counts: Record<string, number> = {};
    const evidence = [
      ...Array(3_068).fill("getaddrinfo ENOTFOUND api.telegram.org"),
      ...Array(750).fill("request timeout"),
      ...Array(95).fill(""),
      ...Array(53).fill("read ECONNRESET"),
      ...Array(21).fill("getaddrinfo EAI_AGAIN api.telegram.org"),
      ...Array(3).fill("ECONNABORTED"),
    ];
    for (const m of evidence) {
      const cls = classifyPollError(m);
      counts[cls] = (counts[cls] ?? 0) + 1;
    }
    expect(counts).toEqual({ dns: 3_089, timeout: 750, empty: 95, reset: 56 });
  });
});

describe("PollFailureTracker — one line per hour, not one per failed poll", () => {
  it("keeps the existing single-line WARN on the first failure", () => {
    const clock = fakeClock("2026-10-21T18:05:00.000Z");
    const tracker = new PollFailureTracker({ now: clock.now });
    expect(tracker.record("getaddrinfo ENOTFOUND api.telegram.org")).toEqual([
      "[oracle-bot] poll error (retrying): getaddrinfo ENOTFOUND api.telegram.org",
    ]);
  });

  it("writes nothing more for the rest of the hour", () => {
    const clock = fakeClock("2026-10-21T18:05:00.000Z");
    const tracker = new PollFailureTracker({ now: clock.now });
    const lines: string[] = [];
    for (let i = 0; i < 1_000; i++) {
      clock.advance(3_000);
      lines.push(...tracker.record("request timeout"));
    }
    expect(lines).toHaveLength(1); // the WARN above, and not 999 more
    expect(tracker.streak).toBe(1_000);
  });

  it("collapses a full failing hour into one counted line when the hour rolls", () => {
    const clock = fakeClock("2026-10-21T18:05:00.000Z");
    const tracker = new PollFailureTracker({ now: clock.now });
    const lines: string[] = [];
    const hourOne = [
      ...Array(3_068).fill("getaddrinfo ENOTFOUND api.telegram.org"),
      ...Array(750).fill("request timeout"),
      ...Array(95).fill(""),
      ...Array(53).fill("read ECONNRESET"),
    ];
    for (const m of hourOne) lines.push(...tracker.record(m));
    expect(lines).toHaveLength(1); // just the first-failure WARN for 3,966 polls

    clock.advance(POLL_LOG_HOUR_MS); // 19:05 — the 18:00 bucket closes
    const rolled = tracker.record("request timeout");
    expect(rolled).toHaveLength(1);
    const [line] = rolled;
    expect(line.startsWith("[oracle-bot] poll errors 2026-10-21T18:00Z: ")).toBe(true);
    expect(line).toContain("3966 failed polls");
    expect(line).toContain("dns=3068");
    expect(line).toContain("timeout=750");
    expect(line).toContain("reset=53");
    expect(line).toContain("empty=95");
    expect(line).toContain("streak 3966"); // the streak as the closed hour ended
    expect(line).toContain("last: read ECONNRESET");
    expect(line).not.toContain("poll error (retrying)");
    expect(line.split("\n")).toHaveLength(1); // one physical line, always
  });

  it("emits at most one aggregate line per hour across a multi-hour outage", () => {
    const clock = fakeClock("2026-10-21T18:05:00.000Z");
    const tracker = new PollFailureTracker({ now: clock.now });
    const lines: string[] = [];
    for (let hour = 0; hour < 3; hour++) {
      for (let i = 0; i < 10; i++) lines.push(...tracker.record("getaddrinfo ENOTFOUND x"));
      clock.advance(POLL_LOG_HOUR_MS);
    }
    const hourly = lines.filter((l) => l.startsWith("[oracle-bot] poll errors "));
    expect(hourly).toHaveLength(2); // the 18:00 and 19:00 buckets; 20:00 is still open
    expect(hourly[0]).toContain("2026-10-21T18:00Z");
    expect(hourly[1]).toContain("2026-10-21T19:00Z");
    for (const line of hourly) expect(line).toContain("10 failed polls; dns=10");
    expect(lines.filter((l) => l.includes("poll error (retrying)"))).toHaveLength(1);
  });
});

describe("PollFailureTracker — recovery resets the backoff", () => {
  it("clears the streak and restarts the schedule at base on the first success", () => {
    const clock = fakeClock("2026-10-21T18:05:00.000Z");
    const tracker = new PollFailureTracker({ now: clock.now });
    for (let i = 0; i < 5; i++) tracker.record("request timeout");
    expect(tracker.streak).toBe(5);
    expect(pollBackoffWithJitter(tracker.streak, () => 0.5)).toBe(48_000); // 5th step

    tracker.recovery();
    expect(tracker.streak).toBe(0);
    // First failure after the recovery is attempt 1 again → base pace, and the
    // per-outage WARN comes back instead of silence.
    expect(tracker.record("ECONNRESET")).toEqual([
      "[oracle-bot] poll error (retrying): ECONNRESET",
    ]);
    expect(pollBackoffWithJitter(tracker.streak, () => 0.5)).toBe(POLL_BACKOFF_BASE_MS);
  });

  it("summarises an incident that starts and ends inside one hour (never dropped)", () => {
    const clock = fakeClock("2026-10-21T18:05:00.000Z");
    const tracker = new PollFailureTracker({ now: clock.now });
    for (let i = 0; i < 40; i++) tracker.record("getaddrinfo ENOTFOUND api.telegram.org");
    clock.advance(60_000);
    const [summary] = tracker.recovery();
    expect(summary).toContain("40 failed polls");
    expect(summary).toContain("dns=40");
    expect(summary).toContain("2026-10-21T18:00Z");
    expect(tracker.streak).toBe(0);
  });

  it("returns nothing at all when a success follows a success", () => {
    const clock = fakeClock("2026-10-21T18:05:00.000Z");
    const tracker = new PollFailureTracker({ now: clock.now });
    expect(tracker.recovery()).toEqual([]);
    expect(tracker.recovery()).toEqual([]);
    expect(tracker.streak).toBe(0);
  });

  it("does not double-report a multi-hour outage when it finally recovers", () => {
    const clock = fakeClock("2026-10-21T18:05:00.000Z");
    const tracker = new PollFailureTracker({ now: clock.now });
    tracker.record("request timeout");
    clock.advance(POLL_LOG_HOUR_MS); // rolls the 18:00 bucket
    tracker.record("request timeout");
    clock.advance(POLL_LOG_HOUR_MS); // rolls the 19:00 bucket
    const recoveryLines = tracker.recovery();
    expect(recoveryLines).toHaveLength(1); // only the still-open 19:00 bucket
    expect(recoveryLines[0]).toContain("2026-10-21T19:00Z");
    expect(recoveryLines[0]).toContain("1 failed poll;"); // singular, not "polls"
  });
});

describe("stderrLogSizeNote — Servy owns the writer, the bot only reports", () => {
  const PATH = "C:\\repo\\.tmp\\servy_bot_stderr.log";

  it("stays quiet while the log is inside its cap", () => {
    expect(stderrLogSizeNote(PATH, 1_000)).toBeNull();
    expect(stderrLogSizeNote(PATH, BOT_STDERR_LOG_CAP_BYTES)).toBeNull();
  });

  it("reports size, cap and the exact clear command once the log is oversized", () => {
    const note = stderrLogSizeNote(PATH, 9_966_152); // the real 2026-10-21 file
    expect(note).toBeTruthy();
    expect(note).toContain(PATH);
    expect(note).toContain("9.5 MB");
    expect(note).toContain("cap 8.0 MB");
    expect(note).toContain("Servy owns this writer");
    expect(note).toContain("cannot rotate it");
    expect(note).toContain("Stop-Service OracleBot");
    expect(note?.split("\n")).toHaveLength(1); // one physical line
  });

  it("stays quiet on a non-finite size (a failed stat must not log nonsense)", () => {
    expect(stderrLogSizeNote(PATH, Number.NaN)).toBeNull();
  });
});
