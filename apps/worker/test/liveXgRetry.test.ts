/** [2026-11-23 owner decision] No-network boot: a failed live-xG run is retried once, then the
 *  day is closed (bounded, never a loop). Pure decision; no files, no Python. */
import { describe, expect, it } from "vitest";
import { LIVE_XG_MAX_ATTEMPTS, liveXgDoneForToday } from "../src/liveXgRefresh.js";

const TODAY = "2026-11-23";

describe("liveXgDoneForToday", () => {
  it("success today = done; yesterday's success = not done", () => {
    expect(liveXgDoneForToday({ date: TODAY, ok: true, attempts: 1 }, TODAY)).toBe(true);
    expect(liveXgDoneForToday({ date: "2026-11-22", ok: true }, TODAY)).toBe(false);
    expect(liveXgDoneForToday(undefined, TODAY)).toBe(false);
  });

  it("first failure retries on a later tick; the second failure closes the day", () => {
    expect(LIVE_XG_MAX_ATTEMPTS).toBe(2);
    expect(liveXgDoneForToday({ date: TODAY, ok: false, attempts: 1 }, TODAY)).toBe(false);
    expect(liveXgDoneForToday({ date: TODAY, ok: false, attempts: 2 }, TODAY)).toBe(true);
  });

  it("a pre-change failed heartbeat (no attempts field) counts as one attempt", () => {
    expect(liveXgDoneForToday({ date: TODAY, ok: false }, TODAY)).toBe(false);
  });
});
