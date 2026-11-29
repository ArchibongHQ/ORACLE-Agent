import { describe, expect, it } from "vitest";
import {
  shouldRetryUnreachableScrape,
  UNREACHABLE_RETRY_CUTOFF_MINUTES,
  UNREACHABLE_RETRY_INTERVAL_MS,
  type UnreachableRetryState,
} from "../src/unreachableRetry.js";

const TODAY = "2026-11-26";

/** Baseline = the 06:01Z state of 2026-11-26: unreachable scrape, nothing
 *  delivered yet, no lane attempt in this process. */
function state(over: Partial<UnreachableRetryState> = {}): UnreachableRetryState {
  return {
    today: TODAY,
    deliveredDate: "2026-11-25",
    placeholderDate: TODAY,
    placeholderReason: "scrape-unreachable",
    minutesSinceMidnight: 420, // 07:00 WAT — the tick that found the network back
    msSinceLastAttempt: Infinity,
    ...over,
  };
}

describe("shouldRetryUnreachableScrape", () => {
  it("fires after an unreachable scrape on today's undelivered board", () => {
    expect(shouldRetryUnreachableScrape(state())).toBe(true);
  });

  it("stops once today's board is delivered", () => {
    expect(shouldRetryUnreachableScrape(state({ deliveredDate: TODAY }))).toBe(false);
  });

  it("never retries on a legitimate empty match day", () => {
    expect(shouldRetryUnreachableScrape(state({ placeholderReason: "no-fixtures" }))).toBe(false);
  });

  it("never retries on the other blocked states", () => {
    for (const reason of ["markets-empty", "qc-mismatch", "caption-missing", "delivery-failed"]) {
      expect(shouldRetryUnreachableScrape(state({ placeholderReason: reason }))).toBe(false);
    }
  });

  it("ignores yesterday's placeholder", () => {
    expect(shouldRetryUnreachableScrape(state({ placeholderDate: "2026-11-25" }))).toBe(false);
  });

  it("ignores a day with no placeholder at all", () => {
    expect(
      shouldRetryUnreachableScrape(
        state({ placeholderDate: undefined, placeholderReason: undefined })
      )
    ).toBe(false);
  });

  it("respects the 15-minute spacing", () => {
    expect(
      shouldRetryUnreachableScrape(state({ msSinceLastAttempt: UNREACHABLE_RETRY_INTERVAL_MS - 1 }))
    ).toBe(false);
    expect(
      shouldRetryUnreachableScrape(state({ msSinceLastAttempt: UNREACHABLE_RETRY_INTERVAL_MS }))
    ).toBe(true);
  });

  it("does not fire before the 06:00 slot unless a placeholder exists", () => {
    // The placeholder can only exist after the chain ran, but pin the cutoff
    // anyway: a pre-dawn state with the stamp present must still be spaced.
    expect(shouldRetryUnreachableScrape(state({ minutesSinceMidnight: 0 }))).toBe(true);
  });

  it("stops at the 12:00 WAT cutoff", () => {
    const justBefore = UNREACHABLE_RETRY_CUTOFF_MINUTES - 1;
    expect(shouldRetryUnreachableScrape(state({ minutesSinceMidnight: justBefore }))).toBe(true);
    expect(
      shouldRetryUnreachableScrape(
        state({ minutesSinceMidnight: UNREACHABLE_RETRY_CUTOFF_MINUTES })
      )
    ).toBe(false);
  });
});
