import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  alreadyDelivered,
  findDelivery,
  hashContent,
  ledgerKey,
  pruneLedger,
  readLedger,
  recordDelivery,
  type DeliveryRecord,
} from "../src/deliveryLedger.js";

/** [v2-P1 F-03] Persistent, date-scoped delivery ledger — the missing half of
 *  Telegram dedupe. File-backed so a duplicate delivery is refused across
 *  cron ticks and process restarts. */

let dir: string;
let ledger: string;

function rec(overrides: Partial<DeliveryRecord> = {}): DeliveryRecord {
  return {
    date: "2026-09-30",
    kind: "document",
    contentHash: hashContent("<html>same</html>"),
    subject: "oracle-top39-bets-2026-09-30.html",
    byteLength: 100,
    at: new Date().toISOString(),
    ...overrides,
  };
}

beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "oracle-ledger-"));
  ledger = join(dir, "delivery_ledger.json");
});

afterEach(async () => {
  await rm(dir, { recursive: true, force: true });
});

describe("deliveryLedger", () => {
  it("recordDelivery then alreadyDelivered → true", () => {
    recordDelivery(ledger, rec());
    expect(alreadyDelivered(ledger, rec())).toBe(true);
  });

  it("different date → false", () => {
    recordDelivery(ledger, rec());
    expect(alreadyDelivered(ledger, rec({ date: "2026-10-01" }))).toBe(false);
  });

  it("different kind → false", () => {
    recordDelivery(ledger, rec());
    expect(alreadyDelivered(ledger, rec({ kind: "text" }))).toBe(false);
  });

  it("different content (one byte) → false", () => {
    recordDelivery(ledger, rec());
    expect(
      alreadyDelivered(ledger, rec({ contentHash: hashContent("<html>same!</html>") }))
    ).toBe(false);
  });

  it("recordDelivery twice is idempotent (one record, latest wins)", () => {
    recordDelivery(ledger, rec());
    recordDelivery(ledger, rec({ telegramMessageId: 42 }));
    const found = findDelivery(ledger, rec());
    expect(found?.telegramMessageId).toBe(42);
    expect(readLedger(ledger).records).toHaveLength(1);
  });

  it("pruneLedger keeps only named dates", () => {
    recordDelivery(ledger, rec({ date: "2026-09-29" }));
    recordDelivery(ledger, rec({ date: "2026-09-30" }));
    pruneLedger(ledger, ["2026-09-30"]);
    expect(readLedger(ledger).records.map((r) => r.date)).toEqual(["2026-09-30"]);
  });

  it("corrupt ledger file → empty, never throws", () => {
    return writeFile(ledger, "{{{not json", "utf8").then(() => {
      expect(readLedger(ledger)).toEqual({ version: 1, records: [] });
      expect(alreadyDelivered(ledger, rec())).toBe(false);
    });
  });

  it("ledgerKey excludes the file name (byte-identical re-render dedupes)", () => {
    expect(ledgerKey(rec({ subject: "a.html" }))).toBe(ledgerKey(rec({ subject: "b.html" })));
  });
});
