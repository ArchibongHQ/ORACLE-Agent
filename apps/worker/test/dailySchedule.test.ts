/** Daily schedule invariants — WP-8a, owner ruling 2026-10-22.
 *
 *  Chain 06:00 WAT, batch fallback 06:10 WAT, heartbeats 09:00 (confirm) and
 *  11:00 (final word + catch-up). The 00:05/00:10/09:30 layout is gone.
 *
 *  Everything here is parsed out of src/index.ts as TEXT rather than imported.
 *  index.ts cannot be imported safely: its cron registration and startup
 *  freshness checks run at module load (see the `if (!IS_ONE_SHOT)` block), so
 *  an import would register live schedules and fire network callbacks inside
 *  the test process. Reading the source is the pattern dailyHeartbeat.test.ts
 *  already used for these same literals, and it fails loudly on exactly the
 *  edit class this file exists to prevent: one slot moving without the other.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const INDEX_SRC = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), "..", "src", "index.ts"),
  "utf8"
);

/** `cron.schedule("<expr>", () => logJob("<label>" ...)` pairs, in file order. */
function labelledSchedules(source: string): { expr: string; label: string }[] {
  const re = /cron\.schedule\(\s*"([^"]+)"\s*,\s*\(\)\s*=>\s*logJob\("([^"]+)"/g;
  return [...source.matchAll(re)].map((m) => ({ expr: m[1], label: m[2] }));
}

/** Minute-of-day (WAT) for a fixed-minute, fixed-hour expression; `null` for
 *  `*`/`a-b`/step forms, which carry no single slot. */
function minuteOfDay(expr: string): number | null {
  const [min, hour] = expr.split(/\s+/);
  if (!/^\d+$/.test(min ?? "") || !/^\d+$/.test(hour ?? "")) return null;
  return Number(hour) * 60 + Number(min);
}

/** `const NAME = <int>;` from the source. */
function intConstant(source: string, name: string): number {
  const m = source.match(new RegExp(`const ${name} = (\\d+);`));
  if (!m) throw new Error(`${name} not found in index.ts`);
  return Number(m[1]);
}

const schedules = labelledSchedules(INDEX_SRC);
const slotOf = (label: string): { expr: string; minute: number } => {
  const hit = schedules.find((s) => s.label === label);
  if (!hit) throw new Error(`no cron.schedule with label "${label}"`);
  const minute = minuteOfDay(hit.expr);
  if (minute === null) throw new Error(`"${label}" is not a fixed slot: ${hit.expr}`);
  return { expr: hit.expr, minute };
};

const CHAIN = "daily-run@06:00-WAT";
const FALLBACK = "unified-batch@06:10-WAT";

describe("daily chain slot (owner ruling 2026-10-22)", () => {
  it("is 06:00 WAT, and the old 00:05 slot is gone", () => {
    const chain = slotOf(CHAIN);
    expect(chain.expr).toBe("0 6 * * *");
    expect(chain.minute).toBe(6 * 60);
    // Nothing may still be registered on the superseded slots.
    expect(INDEX_SRC).not.toContain('"5 0 * * *"');
    expect(INDEX_SRC).not.toContain('"10 0 * * *"');
    expect(INDEX_SRC).not.toContain("daily-run@00:05-WAT");
  });

  it("keeps the batch fallback exactly 10 minutes after the chain, so ordering stays structural", () => {
    const chain = slotOf(CHAIN);
    const fallback = slotOf(FALLBACK);
    expect(fallback.expr).toBe("10 6 * * *");
    expect(fallback.minute - chain.minute).toBe(10);
    // Fallback-first would re-create the 2026-10-22 `no-fixtures` stamp.
    expect(fallback.minute).toBeGreaterThan(chain.minute);
    expect(INDEX_SRC).not.toContain("unified-batch@00:10-WAT");
  });

  it("pins both slots to WAT rather than the host clock", () => {
    for (const label of [CHAIN, FALLBACK]) {
      const at = INDEX_SRC.indexOf(`logJob("${label}"`);
      expect(at).toBeGreaterThan(-1);
      // The registration's `{ timezone: WAT_TZ }` options object closes the
      // cron.schedule call, so it must appear before the next registration.
      const nextRegistration = INDEX_SRC.indexOf("cron.schedule(", at);
      const registration = INDEX_SRC.slice(
        at,
        nextRegistration === -1 ? undefined : nextRegistration
      );
      expect(registration).toContain("WAT_TZ");
    }
  });
});

describe("acquire slot floor (the safety rail for the 06:00 move)", () => {
  const acquireSlot = intConstant(INDEX_SRC, "ACQUIRE_SLOT_MINUTES");
  const batchSlot = intConstant(INDEX_SRC, "DAILY_BATCH_SLOT_MINUTES");
  const chainMinute = slotOf(CHAIN).minute;
  const heartbeats = schedules
    .filter((s) => s.label.startsWith("daily-heartbeat@"))
    .map((s) => minuteOfDay(s.expr))
    .filter((m): m is number => m !== null);
  const firstHeartbeat = Math.min(...heartbeats);

  it("is at least the chain-to-first-heartbeat interval", () => {
    // No back-online acquire may fire between the chain slot and the first
    // heartbeat: with a shorter floor the hourly checkHeartbeatFreshness tick
    // runs a full acquisition at 07:00 and 08:00 WAT *after* the chain already
    // did, against the same not-yet-fresh lake.
    expect(acquireSlot).toBeGreaterThanOrEqual(firstHeartbeat - chainMinute);
  });

  it("blocks the whole 00:00-06:00 WAT window, i.e. is at least 360", () => {
    // 360 = 06:00 WAT. At the old value of 5 the hourly freshness tick fired a
    // full acquire + report at 01:00, 02:00, ... 05:00 WAT for a WAT date the
    // lake could not legitimately cover yet (isLakeFreshForToday is false from
    // the date rollover until the chain runs).
    expect(acquireSlot).toBeGreaterThanOrEqual(360);
    expect(acquireSlot).toBeGreaterThanOrEqual(chainMinute);
  });

  it("cannot drift from the batch floor without re-opening half the bug", () => {
    // ACQUIRE_SLOT_MINUTES feeds lakeTriggerGate; DAILY_BATCH_SLOT_MINUTES feeds
    // dailyBatchTriggerGate. Both read per-WAT-date freshness, so both have to
    // clear the same midnight-to-chain window.
    expect(batchSlot).toBe(acquireSlot);
  });
});

describe("daily heartbeat slots (owner ruling 2026-10-22)", () => {
  const heartbeatSlots = schedules
    .filter((s) => s.label.startsWith("daily-heartbeat@"))
    .map((s) => ({ label: s.label, expr: s.expr, minute: minuteOfDay(s.expr) }))
    .sort((a, b) => (a.minute ?? 0) - (b.minute ?? 0));

  it("are exactly 09:00 and 11:00 WAT", () => {
    expect(heartbeatSlots.map((s) => s.minute)).toEqual([9 * 60, 11 * 60]);
    expect(heartbeatSlots.map((s) => s.label)).toEqual([
      "daily-heartbeat@09:00-WAT",
      "daily-heartbeat@11:00-WAT",
    ]);
  });

  it("keeps no 09:30 slot anywhere in the worker schedule", () => {
    expect(INDEX_SRC).not.toContain('"30 9 * * *"');
    expect(INDEX_SRC).not.toContain("daily-heartbeat@09:30-WAT");
    expect(schedules.some((s) => minuteOfDay(s.expr) === 9 * 60 + 30)).toBe(false);
  });

  it("puts both slots after the chain, with the final word last", () => {
    const chainMinute = slotOf(CHAIN).minute;
    for (const slot of heartbeatSlots) expect(slot.minute ?? -1).toBeGreaterThan(chainMinute);
    expect(Math.max(...heartbeatSlots.map((s) => s.minute ?? -1))).toBe(11 * 60);
  });
});
